"""
Tool definitions for the movie assistant.

FunctionGemma picks one of these tools per query. decision.py imports the
schemas from here, and the orchestrator runs the matching action.

search_db takes a free-text query (ranked by BM25) plus optional typed
filters that map to the field modes in movie_query_template.xml.
"""

SEARCH_DB = "search_db"
LLM_ANSWER = "llm_answer"

SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": SEARCH_DB,
        "description": "Search the movie database for movies matching the user's request.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Main topic or keywords describing the movie the user wants, "
                        "such as a plot, theme, or type of film."
                    ),
                },
                "genres": {
                    "type": "string",
                    "description": "Genre the user asked for, e.g. documentary, thriller.",
                },
                "director": {
                    "type": "string",
                    "description": "Director's name, if the user names one.",
                },
                "cast": {
                    "type": "string",
                    "description": "Actor's name, if the user names one.",
                },
                "releaseDate": {
                    "type": "string",
                    "description": "Earliest release year the user asked for, e.g. 2010.",
                },
                "rating": {
                    "type": "string",
                    "description": (
                        "Rating limit the user asked for, on a 0.5 to 5 scale, "
                        "e.g. '>3' for above 3 or '3.5' for at least 3.5."
                    ),
                },
            },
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
        "properties": {
            "query": {"type": "string", "description": "Exact title or topic terms in Catalan and German; empty for filters only."},
            "source": {"type": "string", "enum": ["3cat", "ard"]},
            "max_duration_minutes": {"type": "string", "description": "Explicit maximum duration in minutes, as a number."},
            "audio_language": {"type": "string", "description": "Explicit requested audio language code, e.g. ca, de, en or da."},
            "subtitle_language": {"type": "string", "description": "Explicit requested subtitle language code."},
            "category": {"type": "string", "description": "Exact source category if known; do not invent a genre mapping."},
            "max_age_rating": {"type": "string", "description": "Maximum declared minimum age explicitly requested by user."},
        }, "required": ["query"],
    }
    LLM_TOOL["function"]["description"] = "Answer greetings or general questions that need no programme search."

TOOLS = [SEARCH_TOOL, LLM_TOOL]
TOOL_NAMES = {SEARCH_DB, LLM_ANSWER}

__all__ = ["SEARCH_DB", "LLM_ANSWER", "TOOLS", "TOOL_NAMES"]
