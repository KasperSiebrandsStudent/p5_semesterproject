"""The moment the pipeline treats as "now".

Live TV, "available until" and "what is on tonight" all depend on the time. A
benchmark freezes it for the whole run (eval/benchmark/freeze.py), so every
setup answers about the same moment and the same programme guide. Outside a
benchmark this is simply the current time.
"""

from datetime import datetime, timezone

FROZEN = None  # a datetime while a benchmark runs, else None


def now():
    return FROZEN or datetime.now(timezone.utc)
