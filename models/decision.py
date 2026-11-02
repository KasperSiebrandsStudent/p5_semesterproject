"""
Base class for decision‑model logic.

A user should subclass :class:`DecisionModel` and override ``decide``.

The default implementation simply passes the data through unchanged – this satisfies the requirement that the rest of the pipeline be ready out of the box.
"""


class DecisionModel:
    """Decision‑model interface.

    The ``decide`` method receives the raw search results – either the
    per‑source mapping produced by :func:`retrieval.bm25.BM25Search.search`
    or the flattened list of entries returned by the fuse step.  The
    method must return the data that should be fed to the LLM.
    """

    def decide(self, data):  # pragma: no cover – simple pass‑through
        """Return ``data`` unchanged.

        Subclasses should override this method.
        """
        return data


__all__ = ["DecisionModel"]
