"""Explicit model failures; reasoning text is never substituted for an answer."""


class ModelOutputError(RuntimeError):
    def __init__(self, code, model, message, **details):
        self.code = code
        self.model = model
        self.details = details
        super().__init__(f"{code}: {model}: {message}")

    def as_dict(self):
        return {"type": type(self).__name__, "code": self.code,
                "model": self.model, "message": str(self), **self.details}


def record_failure(trace, error):
    """Keep failure metadata on the same trace as the route and source evidence."""
    details = error.as_dict() if isinstance(error, ModelOutputError) else {
        "type": type(error).__name__, "code": "pipeline_error", "message": str(error)}
    trace.record["error"] = details
    if trace.record.get("steps"):
        trace.add(error_code=details["code"], error_message=details["message"])
