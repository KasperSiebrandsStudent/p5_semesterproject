"""
Tool module for the project.

Provides simple helper functions that can be used by other parts of the
project.  It intentionally stays minimal – just enough to satisfy the
user’s request to have a ``tool.py``.
"""


def echo(message: str) -> str:
    """Return the message unchanged.

    Parameters
    ----------
    message: str
        Input string.

    Returns
    -------
    str
        The same string that was passed in.
    """
    return message


__all__ = ["echo"]