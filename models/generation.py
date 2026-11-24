"""
Convenience wrapper for the LLM calls used by the project.

The underlying implementation lives in ``bm25.llm``.  Importing here
provides a clean public API and isolates the rest of the code from
changes in the low‑level ``bm25.llm`` module.
"""

from models.llm import ask_llm, start_llm


def generate_llm_answer(system_prompt, user_input, db_output=None, trace=None, history=(),
                        history_summary="", response_language=None):
    """Return an LLM answer.

    Parameters
    ----------
    system_prompt:
        The prompt that sets the LLM context.
    user_input:
        The raw query or question.
    db_output:
        Optional text that contains database results.  It is passed to the
        underlying ``ask_llm`` call.
    """
    return ask_llm(
        system_prompt=system_prompt,
        user_input=user_input,
        db_output=db_output,
        trace=trace,
        history=history,
        history_summary=history_summary,
        **({"response_language": response_language} if response_language else {}),
    )


__all__ = ["generate_llm_answer", "start_llm"]
