"""
Tool definitions for the movie assistant.

FunctionGemma picks one of these tools per query. decision.py imports the
schemas from here, and the orchestrator runs the matching action.

The search fields and their descriptions are defined in
``models/movie_query_template.xml``. Their modes are applied by
``models/query_builder.py``.
"""

from models.query_builder import load_template

SEARCH_DB = "search_db"
LLM_ANSWER = "llm_answer"


def _search_properties():
    """Build the tool schema from the shared search template."""
    properties = {
        "query": {
            "type": "string",
            "description": (
                "Main topic or keywords describing the movie the user wants, "
                "such as a plot, theme, or type of film."
            ),
        }
    }

    for field, spec in load_template().items():
        properties[field] = {
            "type": "string",
            "description": spec.get("hint", ""),
        }

    return properties


SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": SEARCH_DB,
        "description": "Search the movie database for movies matching the user's request.",
        "parameters": {
            "type": "object",
            "properties": _search_properties(),
            "required": ["query"],
        },
    },
}

LLM_TOOL = {
    "type": "function",
    "function": {
        "name": LLM_ANSWER,
        "description": "Answer the user directly without searching the movie database.",
        "parameters": {"type": "object", "properties": {}},
    },
}

from data.catalogs import catalog_format

if catalog_format() == "psm-jsonl":
    SEARCH_TOOL["function"]["description"] = "Search 3Cat and ARD on-demand programme metadata."
    SEARCH_TOOL["function"]["parameters"] = {
        "type": "object", "additionalProperties": False,
        "properties": _search_properties(), "required": ["query"],
    }
    SEARCH_TOOL["function"]["parameters"]["properties"]["source"]["enum"] = ["3cat", "ard"]
    LLM_TOOL["function"]["description"] = "Answer greetings or general questions that need no programme search."

TOOLS = [SEARCH_TOOL, LLM_TOOL]
TOOL_NAMES = {SEARCH_DB, LLM_ANSWER}

__all__ = ["SEARCH_DB", "LLM_ANSWER", "TOOLS", "TOOL_NAMES"]
