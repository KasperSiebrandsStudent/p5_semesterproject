"""
Tool definitions for the movie assistant.

FunctionGemma picks one of these tools per query. decision.py imports the
schemas from here, and the orchestrator runs the matching action.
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
                        "Keywords describing the movie the user wants, "
                        "such as genre, plot, actor, or director."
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

TOOLS = [SEARCH_TOOL, LLM_TOOL]
TOOL_NAMES = {SEARCH_DB, LLM_ANSWER}

__all__ = ["SEARCH_DB", "LLM_ANSWER", "TOOLS", "TOOL_NAMES"]