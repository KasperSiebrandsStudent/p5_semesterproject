"""
Decision model for the movie assistant.

FunctionGemma reads the user query and picks one of the tools in
models/tool.py: search_db (search the catalogue) or llm_answer (answer
directly). For search_db it also fills in the search text and filters.

JevDecisionModel does the same routing with Jev (TypeSafe AI). Jev can only
choose between the tools, so the search text is the user query as it is.
It needs TYPESAFE_API_KEY in .env (copy .env.example).

The orchestrator calls route() for every query and build_filled() before
the BM25 search. decide() is the hook between the raw hits and the fusion.
Which router is used is set with DECISION_MODEL in .env
(functiongemma or jev), and load_decision_model() returns that one.
"""

import os
from xml.etree import ElementTree as ET

from dotenv import load_dotenv
from typesafe_sdk import Choice, TypeSafeClient

from models.llm import client
from models.query_builder import load_template
from models.tool import TOOLS, SEARCH_DB, LLM_ANSWER, TOOL_NAMES, SEARCH_TOOL, LLM_TOOL

load_dotenv()

# Ollama adds FunctionGemma's own system message when tools are passed
MODEL = "functiongemma"


class DecisionModel:
    """FunctionGemma router and search builder."""

    def __init__(self):
        self.template = load_template()
        # the free-text query has no tag of its own in the template,
        # so it gets a spec with mode "search" like the title field
        self.search_spec = ET.Element("query", {"mode": "search", "field": "query"})

    def route(self, query, trace):
        """Ask FunctionGemma which tool should handle the query.

        Returns a dict with the tool name, the search text and the filters.
        If the model does not call a known tool, the query is searched as it is.
        """
        trace.step("Route query")

        response = client.chat(
            model=MODEL,
            messages=[{"role": "user", "content": query}],
            tools=TOOLS,
            options={"temperature": 0},
        )

        calls = response.message.tool_calls or []
        if not calls or calls[0].function.name not in TOOL_NAMES:
            trace.add(tool=SEARCH_DB, fallback=True, model_output=response.message.content)
            return {"tool": SEARCH_DB, "query": query, "filters": {}}

        name = calls[0].function.name
        arguments = dict(calls[0].function.arguments or {})
        trace.add(tool=name, arguments=dict(arguments))

        if name == LLM_ANSWER:
            return {"tool": LLM_ANSWER}

        keywords = str(arguments.pop("query", "") or query)
        filters = {tag: str(value) for tag, value in arguments.items() if value}
        return {"tool": SEARCH_DB, "query": keywords, "filters": filters}

    def build_filled(self, keywords, filters):
        """Turn the tool arguments into the (spec, value) pairs BM25 uses."""
        filled = [(self.search_spec, keywords)]
        for tag, value in filters.items():
            spec = self.template.get(tag)
            if spec is not None:
                filled.append((spec, value))
        return filled

    def decide(self, data):
        """Return the search results unchanged (hook for later)."""
        return data


class JevDecisionModel(DecisionModel):
    """Jev router. Uses the same search builder and hook as DecisionModel."""

    def __init__(self):
        super().__init__()
        # reads TYPESAFE_API_KEY and TYPESAFE_DEFAULT_MODEL from the environment
        self.jev = TypeSafeClient()

    def route(self, query, trace):
        """Ask Jev which tool should handle the query."""
        trace.step("Route query (Jev)")

        response = self.jev.system_one(
            state={"query": query},
            questions={
                "tool": Choice(
                    instructions="Which tool should handle the user's query?",
                    criteria={
                        SEARCH_DB: SEARCH_TOOL["function"]["description"],
                        LLM_ANSWER: LLM_TOOL["function"]["description"],
                    },
                ),
            },
        )

        answer = response.answers["tool"]
        trace.add(tool=answer.choice, confidence=answer.confidence, probabilities=answer.probabilities)

        if answer.choice == LLM_ANSWER:
            return {"tool": LLM_ANSWER}
        return {"tool": SEARCH_DB, "query": query, "filters": {}}


DECISION_MODELS = {
    "functiongemma": DecisionModel,
    "jev": JevDecisionModel,
}


def load_decision_model():
    """Return the router named by DECISION_MODEL in .env (functiongemma by default)."""
    name = os.getenv("DECISION_MODEL", "functiongemma").lower()
    if name not in DECISION_MODELS:
        raise ValueError(f"DECISION_MODEL must be one of {list(DECISION_MODELS)}, not '{name}'")
    print(f"Decision model: {name}")
    return DECISION_MODELS[name]()


__all__ = ["DecisionModel", "JevDecisionModel", "load_decision_model"]
