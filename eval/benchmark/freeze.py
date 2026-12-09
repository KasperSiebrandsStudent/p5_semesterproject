"""Freezing the catalogue while a benchmark runs.

Every setup and experiment of a run must answer from the same programmes, or a
difference between them could come from the catalogue instead of the pipeline.
While frozen():

  catalogue      the indexes are read once at the start and kept in memory; a lock
                 file (data/.catalogue_frozen) makes python -m data.psm.build_database
                 refuse to change the database until the run is over
  programme guide every live guide is fetched once at the start and then never again
                 (data/psm/live.py Guide.frozen)
  now            the time the pipeline treats as now is the start of the run
                 (data/clock.py), so "what is on tonight" means the same in every setup

A fingerprint of the catalogue (programmes per broadcaster, a hash of their ids,
the newest file of the database and indexes) is taken at the start and the end.
If they differ, the run says so in its results.
"""

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import load_yaml, project_path

LOCK = project_path("data/.catalogue_frozen")


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    return True


def lock_holder():
    """The run that froze the catalogue ({pid, run, since}), or None when nothing holds it."""
    try:
        holder = json.loads(LOCK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return holder if alive(holder.get("pid")) else None


def _newest(folder):
    folder = Path(folder)
    stamps = [path.stat().st_mtime for path in folder.rglob("*") if path.is_file()] if folder.is_dir() else []
    return datetime.fromtimestamp(max(stamps), timezone.utc).isoformat(timespec="seconds") if stamps else None


def fingerprint(search):
    """What the catalogue looks like now: enough to tell whether it changed."""
    programmes, ids = {}, hashlib.sha256()
    for name, index in sorted((getattr(search, "indexes", None) or {}).items()):
        movies = getattr(index, "movies", []) or []
        programmes[name] = len(movies)
        for uid in sorted(str(movie.get("uid")) for movie in movies):
            ids.update(uid.encode())
    return {
        "programmes": programmes,
        "ids_sha256": ids.hexdigest(),
        "database_modified": _newest(project_path(load_yaml("psm.yaml").get("database", "data/qdrant"))),
        "indexes_modified": _newest(project_path(load_yaml("index_method_settings.yaml")["index_dir"])),
    }


def live_sources():
    """The broadcasters that have a programme guide (config/psm.yaml)."""
    sources = load_yaml("psm.yaml").get("sources", {})
    return [name for name, config in sources.items() if config.get("channels") or config.get("live_page_url")]


@contextmanager
def frozen(search, run_name, guide_snapshot=None, *, replay=None):
    """Freeze catalogue, guide and clock for the run; yields the freeze record, filled in at the end."""
    from data import clock
    from data.psm import live

    holder = lock_holder()
    if holder:
        raise RuntimeError(f"The catalogue is already frozen by run {holder.get('run')} (pid {holder.get('pid')}).")

    started = datetime.now(timezone.utc).replace(microsecond=0)
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    LOCK.write_text(json.dumps({"pid": os.getpid(), "run": run_name, "since": started.isoformat()}), encoding="utf-8")
    saved_clock = clock.FROZEN
    with live.GUIDE.lock:
        saved_frozen, saved_guides = live.GUIDE.frozen, live.GUIDE.guides
    record = None
    try:
        record = {"frozen_at": started.isoformat(), "before": fingerprint(search), "guides": {}}
        if replay:
            baseline, guide_data = replay
            if record["before"] != baseline["before"]:
                raise ValueError(f"Loaded catalogue differs from the baseline. Loaded fingerprint: {record['before']}")
            started = datetime.fromisoformat(guide_data["fetched_at"])
            clock.FROZEN = started
            snapshots = guide_data["guides"]
            with live.GUIDE.lock:
                live.GUIDE.guides = {source: (started, rows) for source, rows in snapshots.items()}
                live.GUIDE.frozen = True
            record.update(frozen_at=started.isoformat(), guides={key: len(rows) for key, rows in snapshots.items()})
            yield record
            return
        clock.FROZEN = started
        snapshots = {}
        for source in live_sources():
            try:
                records = live.GUIDE.records(source, now=started, force=True) or []
                if guide_snapshot and (not records or source in live.GUIDE.failed):
                    raise RuntimeError(f"Could not refresh the {source} programme guide")
                record["guides"][source] = len(records)
                snapshots[source] = records
            except Exception as error:  # a broadcaster that does not answer must not stop the run
                if guide_snapshot:
                    raise RuntimeError(f"Could not refresh the {source} programme guide") from error
                record["guides"][source] = f"not fetched: {error!r}"
        with live.GUIDE.lock:
            live.GUIDE.frozen = True
            # Capture the same in-memory records that queries will read.
            snapshots = {source: list(live.GUIDE.guides[source][1]) for source in snapshots}
            record["guides"].update({source: len(records) for source, records in snapshots.items()})
        if guide_snapshot:
            path = Path(guide_snapshot)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"fetched_at": started.isoformat(), "guides": snapshots},
                                       ensure_ascii=False, indent=2), encoding="utf-8")
        yield record
    finally:
        clock.FROZEN = saved_clock
        with live.GUIDE.lock:
            live.GUIDE.frozen = saved_frozen
            if replay:
                live.GUIDE.guides = saved_guides
        try:
            if record is not None:
                record["after"] = fingerprint(search)
                record["released_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                record["changed_during_run"] = record["before"] != record["after"]
                if replay and record["changed_during_run"]:
                    raise RuntimeError("The catalogue changed during the Gemini replay.")
        finally:
            LOCK.unlink(missing_ok=True)
