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
    template = load_template()
    properties = {
        "query": {
            "type": "string",
            "description": (
                "Optional broad free-text search query. It is one BM25 query searched "
                "across all indexed text fields (such as title, director, cast, "
                "genres, keywords, and description), not a value copied into each "
                "field. Keep the broad request here, and use structured fields for "
                "explicit constraints. Use title for a named movie, cast for named "
                "actors, genres for genres, and keywords for additional topics. "
                "The broad query may overlap with a structured constraint when that "
                "helps describe the user's request. The query may be omitted when "
                "structured fields fully describe the request."
            ),
        }
    }

    for field, spec in template.items():
        description = spec.get("hint", "")
        value_format = spec.get("format")
        if value_format:
            description = f"{description}. Expected format: {value_format}."

        schema = {
            "type": spec.get("type", "string"),
            "description": description,
        }
        for attribute, schema_key in (("minimum", "minimum"), ("maximum", "maximum")):
            value = spec.get(attribute)
            if value is not None and schema["type"] in ("number", "integer"):
                schema[schema_key] = float(value)
                if schema["type"] == "integer":
                    schema[schema_key] = int(value)
        properties[field] = schema

    return properties


_TEMPLATE = load_template()
_METADATA_FIELDS = ", ".join(_TEMPLATE)

SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": SEARCH_DB,
        "description": (
            "Search the movie database for movies matching the user's request. "
            f"Available metadata fields: {_METADATA_FIELDS}. "
            "Use only fields provided in this schema. Keep optional metadata fields "
            "omitted unless the user explicitly specifies the corresponding constraint."
        ),
        "parameters": {
            "type": "object",
            "properties": _search_properties(),
            "required": [],
        },
    },
}

LLM_TOOL = {
    "type": "function",
    "function": {
        "name": LLM_ANSWER,
        "description": "Answer the user directly without searching the movie database, also when "
                       "the user asks why earlier results were ranked, shown or left out.",
        "parameters": {"type": "object", "properties": {}},
    },
}

TOOLS = [SEARCH_TOOL, LLM_TOOL]
TOOL_NAMES = {SEARCH_DB, LLM_ANSWER}

# The system prompt of the fine-tuned FunctionGemma: the one Google trained it
# with. finetune/ trains with exactly this prompt and TOOLS above, and the chat
# routes with them, so the model sees the same input in training and in use.
FINETUNED_PROMPT = "You are a model that can do function calling with the following functions"

__all__ = ["SEARCH_DB", "LLM_ANSWER", "TOOLS", "TOOL_NAMES", "FINETUNED_PROMPT"]