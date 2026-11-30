"""Live TV from the broadcasters' programme guides (EPG).

The chat answers "what is on ARD now?" and "what is on TV3 tonight?" from the
programme guide of each broadcaster in config/psm.yaml. The guide is not stored
in the database: it changes every hour, so it is fetched when the chat needs it
and kept in a cache (in memory and in epg_cache on disk). The chat starts a
background thread (GUIDE.start()) that fetches the guides again every
epg_refresh_hours, so a question never waits for the broadcasters. A guide
covers epg_days days, so a cache that is a few hours old still knows what is on.

The broadcasters and their channels are configuration, not code. Each
broadcaster names an epg_adapter:
    dvbi   the DVB-I schedule endpoint (one call per channel and time window);
           any broadcaster that publishes DVB-I can use it
    ard    ARD's programme guide (one call per day gives every channel)
A channel without a DVB-I service id but with a page_slug (3Cat's 33) gets its
now/next from the broadcaster's live page instead.

Usage:
    python -m data.psm.live                       # what is on now on every channel
    python -m data.psm.live --when tonight --channel TV3
    python -m data.psm.live --refresh             # fetch the guides again
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import html
import json
import re
import threading
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from config import load_yaml, project_path
from data.psm import normalize
from data.psm.fetch import PSM, get
from data.psm.fetch import flatten
from data.psm.mapping import map_record, clean, mark_missing
from data import clock

CONFIG = load_yaml("psm.yaml")
EPG_DAYS = int(CONFIG.get("epg_days", 7))
REFRESH = timedelta(hours=float(CONFIG.get("epg_refresh_hours", 6)))
RETRY = timedelta(minutes=float(CONFIG.get("epg_retry_minutes", 10)))
LOCAL = ZoneInfo(CONFIG.get("epg_timezone", "Europe/Berlin"))
CACHE_DIR = project_path(CONFIG.get("epg_cache", "data/epg"))
WORKERS = 8


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------

def channels(source):
    """The configured channels of a broadcaster: {name: {sid|id|page_slug, aliases}}."""
    return PSM[source].get("channels") or {}


def _names(name, channel):
    """Every way a user may write a channel: its name, id, page slug and aliases."""
    names = {name, channel.get("id"), channel.get("page_slug"), *channel.get("aliases", [])}
    return {re.sub(r"\s+", " ", str(n)).strip().casefold() for n in names if n}


def resolve_channels(value):
    """The channels a user's channel text names, as {(source, channel name)}.

    "Das Erste", "daserste" and "ard 1" all give Das Erste. A text that fits
    several channels ("channel 1" is TV3 and Das Erste) gives all of them; the
    source filter then picks the broadcaster. An unknown name gives an empty set.
    """
    values = value if isinstance(value, (list, tuple)) else [value]
    wanted = {re.sub(r"\s+", " ", str(v)).strip().casefold() for v in values if v}
    found = set()
    for source in PSM:
        for name, channel in channels(source).items():
            if wanted & _names(name, channel):
                found.add((source, name))
    return found


def channel_mentioned(value, question):
    """Check that a proposed channel resolves and an alias occurs in the question."""
    text = " ".join(question.casefold().split())
    return any(
        re.search(
            rf"(?<!\w){re.escape(alias)}(?!\w)" if len(alias) > 2
            else rf"(?<!\w)(?:on|auf|på|sur|en|a|channel|canal)\s+{re.escape(alias)}(?!\w)",
            text,
        )
        for source, name in resolve_channels(value)
        for alias in _names(name, channels(source)[name])
    )


def channel_in_question(question, *, source_only=None):
    """Find a uniquely named channel without relying on the question's language.

    Short names and ordinary words still need a channel cue to avoid treating
    words such as "one" or "sport" as channel requests. A name already used
    solely as a broadcaster needs an explicit channel cue too.
    """
    text = re.sub(r"\s+", " ", question).casefold()
    ambiguous = {"one", "sport", "esport", "alpha", "phoenix", "arte"}

    def mentioned(alias):
        if alias == source_only:
            return re.search(rf"(?<!\w)(?:channel|kanal|canal)\s+{re.escape(alias)}(?!\w)", text)
        if len(alias) > 2 and alias not in ambiguous:
            return re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text)
        return re.search(rf"(?<!\w)(?:on|at|auf|på|sur|en|a|channel|canal)\s+{re.escape(alias)}(?!\w)", text)

    named = {
        name
        for source in PSM
        for name, channel in channels(source).items()
        if any(mentioned(alias) for alias in _names(name, channel))
    }
    return next(iter(named)) if len(named) == 1 else None


# ---------------------------------------------------------------------------
# Adapters: each returns programme records of one broadcaster
# ---------------------------------------------------------------------------

def _record(source, channel, event_id, title, start, end, description=None,
            duration=None, audio_languages=None, age_rating=None, subtitle_languages=None, metadata=None):
    record = {
        "id": str(event_id),
        "title": title,
        "description": description or None,
        "duration": duration,
        "genres": ["Live TV"],
        "audio_languages": audio_languages or [],
        "subtitle_languages": subtitle_languages or [],
        "age_rating": age_rating,
        "programme_url": None,
        "available_until": None,
        "channel": channel,
        "start_time": start,
        "end_time": end,
        "source": source,
        "live": True,
    }
    if metadata:
        record.update(metadata)
    record = mark_missing(record)
    record["metadata_missing"] = [
        field for field in ("description", "duration", "audio_languages", "subtitle_languages", "subtitles_available", "content_type",
                            "age_rating", "season_number", "episode_number", "publication_region", "end_time")
        if record.get(field) in (None, "", [])
    ]
    return record


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(text):
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def live_watch_url(record, now=None):
    """Return a broadcaster's live link for a scheduled or ongoing airing."""
    start = _parse_time(record.get("start_time"))
    if not record.get("live") or not start:
        return None
    end = _parse_time(record.get("end_time")) or start + timedelta(hours=1)
    if end <= (now or clock.now()):
        return None
    source = record.get("source")
    if source not in PSM:
        return None
    channel = channels(source).get(record.get("channel"), {})
    return channel.get("watch_url") or PSM[source].get("live_page_url")


def dvbi_channel(source, name, sid, start, end):
    """One channel's guide from a DVB-I schedule endpoint, for [start, end)."""
    response = get(PSM[source]["epg_url"], {
        "sid": sid,
        "start": int(start.timestamp()),
        "end": int(end.timestamp()),
    })
    if not response:
        return []
    root = ET.fromstring(response.content)
    live_fields = load_yaml("psm_live_mappings.yaml")["sources"][source]
    information = {node.get("programId"): node for node in root.findall(".//{*}ProgramInformation")}
    records = []
    for event in root.findall(".//{*}ScheduleEvent"):
        program = event.find("{*}Program")
        crid = program.get("crid") if program is not None else None
        info = information.get(crid)
        begin = _parse_time(event.findtext("{*}PublishedStartTime"))
        title = info.findtext(".//{*}Title") if info is not None else None
        if not crid or not title or begin is None:
            continue
        duration = normalize.seconds(event.findtext("{*}PublishedDuration"))
        finish = begin + timedelta(seconds=duration) if duration else None
        synopsis = info.findtext(".//{*}Synopsis")
        if synopsis and synopsis.strip().casefold() == "informació no disponible":
            synopsis = None
        metadata = clean(map_record({"info": flatten(info), "event": flatten(event)}, live_fields))
        if event.find(".//{*}SubtitleAttributes") is not None:
            metadata["subtitles_available"] = True
        records.append(_record(
            source, name, crid, title, _iso(begin), _iso(finish) if finish else None,
            description=synopsis, duration=duration,
            metadata=metadata,
        ))
    return records


def page_now_next(source, name, slug):
    """Now and next of a channel from the broadcaster's live page (3Cat's 33)."""
    response = get(PSM[source]["live_page_url"])
    if not response:
        return []
    match = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', response.text, re.DOTALL)
    if not match:
        return []
    page = json.loads(html.unescape(match.group(1)))
    found = {}

    def visit(value):
        if isinstance(value, dict):
            for state, key in (("now", "ara_fem"), ("next", "despres_fem")):
                event = value.get(key)
                if isinstance(event, dict) and event.get("codi_canal") == slug:
                    if event.get("titol_programa") and event.get("start_time"):
                        found[state] = event
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(page.get("props", {}).get("pageProps", {}).get("layout", {}))
    records = []
    mapping = load_yaml("psm_live_mappings.yaml")
    for state in ("now", "next"):
        event = found.get(state)
        if not event:
            continue
        begin = _parse_time(event["start_time"])
        if begin is None:
            continue
        # Prefer the broadcaster's end; otherwise "now" ends when "next" starts.
        following = found.get("next") if state == "now" else None
        finish = _parse_time(event.get("end_time"))
        if finish is None and following:
            finish = _parse_time(following["start_time"])
        duration = int((finish - begin).total_seconds()) if finish and finish > begin else None
        metadata = clean(map_record(event, mapping["now_next"][source]))
        subtitles = [language for key, language in mapping["subtitle_language_flags"].get(source, {}).items()
                     if str(event.get(key) or "").casefold() == "yes"]
        if subtitles:
            metadata["subtitle_languages"] = subtitles
            metadata["subtitles_available"] = True
        records.append(_record(
            source, name, event.get("id_programa") or f"{slug}:{event['start_time']}",
            event["titol_programa"], _iso(begin), _iso(finish) if finish else None,
            duration=duration, metadata=metadata,
        ))
    return records


def ard_day(source, day):
    """Every configured ARD channel for one day of ARD's programme guide."""
    by_id = {channel["id"]: name for name, channel in channels(source).items() if channel.get("id")}
    response = get(PSM[source]["epg_url"], {"day": day.isoformat()})
    if not response:
        return []
    records = []
    live_fields = load_yaml("psm_live_mappings.yaml")["sources"][source]
    for channel in response.json().get("channels", []):
        name = by_id.get(channel.get("id"))
        if not name:
            continue
        for slot in channel.get("timeSlots", []):
            for event in slot if isinstance(slot, list) else [slot]:
                begin, finish = _parse_time(event.get("broadcastedOn")), _parse_time(event.get("broadcastEnd"))
                if not event.get("title") or begin is None:
                    continue
                duration = int((finish - begin).total_seconds()) if finish else None
                metadata = clean(map_record(event, live_fields))
                if "UT" in (event.get("binaryFeatures") or []):
                    metadata["subtitles_available"] = True
                records.append(_record(
                    source, name, event.get("id") or f"{channel['id']}:{event['broadcastedOn']}",
                    event["title"], _iso(begin), _iso(finish) if finish else None,
                    duration=duration,
                    metadata=metadata,
                ))
    return records


def fetch_guide(source, now=None):
    """The programme guide of one broadcaster, from yesterday to epg_days ahead.

    Calls run in parallel; a channel or day that fails is left out, and the
    others are still returned.
    """
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(LOCAL).date()
    start = datetime.combine(today - timedelta(days=1), datetime.min.time(), LOCAL)
    end = start + timedelta(days=EPG_DAYS + 1)
    adapter = PSM[source].get("epg_adapter")

    jobs = []
    if adapter == "dvbi":
        for name, channel in channels(source).items():
            if channel.get("sid"):
                jobs.append((dvbi_channel, (source, name, channel["sid"], start, end)))
            elif channel.get("page_slug"):
                jobs.append((page_now_next, (source, name, channel["page_slug"])))
    elif adapter == "ard":
        for offset in range(EPG_DAYS + 1):
            jobs.append((ard_day, (source, start.date() + timedelta(days=offset))))
    else:
        return []

    def run(job):
        function, args = job
        try:
            return function(*args)
        except Exception as exc:  # one channel must not stop the others
            print(f"Could not read the {source} guide ({function.__name__} {args[1]}): {exc}", flush=True)
            return []

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        parts = list(pool.map(run, jobs))

    unique = {}
    for record in (record for part in parts for record in part):
        unique[(record["channel"], record["start_time"], record["title"])] = record
    return sorted(unique.values(), key=lambda r: (r["start_time"], r["channel"]))


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------

class Guide:
    """The programme guides of all broadcasters, fetched again when they get old.

    start() runs a background thread that fetches each guide when the chat
    starts (unless the cache on disk is fresh) and again every
    epg_refresh_hours, so no question waits for the broadcasters. While it
    runs, records(source) always answers from the cache, also from a guide that
    is being fetched again. Without the thread (tests, the command line),
    records() fetches an old guide itself.

    A failed fetch keeps the old guide, so the chat answers from the last known
    schedule instead of from nothing, and is tried again after epg_retry_minutes.
    """

    def __init__(self, cache_dir=CACHE_DIR, refresh=REFRESH, fetch=fetch_guide, retry=RETRY):
        self.cache_dir = cache_dir
        self.refresh = refresh
        self.retry = retry
        self.fetch = fetch
        self.guides = {}  # source -> (fetched_at, records)
        self.failed = {}  # source -> time of the last failed fetch
        self.lock = threading.Lock()
        self.fetching = {}  # source -> lock, so one guide is fetched once at a time
        self.thread = None
        self.stop_event = threading.Event()
        # a benchmark freezes the guides (eval/benchmark/freeze.py): every question
        # of the run answers from the same guide, which is never fetched again
        self.frozen = False

    def _path(self, source):
        return self.cache_dir / f"{source}.json"

    def _load(self, source):
        try:
            data = json.loads(self._path(source).read_text(encoding="utf-8"))
            return _parse_time(data["fetched_at"]), data["records"]
        except (OSError, ValueError, KeyError):
            return None

    def _save(self, source, fetched_at, records):
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._path(source).write_text(
                json.dumps({"fetched_at": _iso(fetched_at), "records": records}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"Could not save the {source} guide: {exc}", flush=True)

    def fresh(self, source, now=None):
        now = now or datetime.now(timezone.utc)
        cached = self.guides.get(source)
        return bool(cached and cached[0] and now - cached[0] < self.refresh)

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def _cached(self, source):
        """The guide in memory, read from disk the first time."""
        if source not in self.guides:
            loaded = self._load(source)
            if loaded:
                self.guides[source] = loaded
        return self.guides.get(source)

    def records(self, source, now=None, force=False):
        """The guide of one broadcaster.

        With the background thread running, this never waits for the
        broadcasters once a guide is cached. Otherwise an old guide is fetched
        here. Only the very first guide of a broadcaster, with nothing on
        disk, is always fetched here.
        """
        now = now or datetime.now(timezone.utc)
        with self.lock:
            cached = self._cached(source)
            have = bool(cached and cached[1])
            if self.frozen and have:
                return cached[1]
            if not force and have and (self.running or self.fresh(source, now)):
                return cached[1]
        return self.update(source, now, force=force)

    def update(self, source, now=None, force=False):
        """Fetch one guide again if it is old (or force), and return it."""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            fetching = self.fetching.setdefault(source, threading.Lock())
        with fetching:
            with self.lock:
                self._cached(source)
                if not force and self.fresh(source, now):
                    return self.guides[source][1]
            records = self.fetch(source, now)
            with self.lock:
                # A background refresh may have started before a benchmark
                # froze the guides. Do not replace its snapshot afterwards.
                if self.frozen:
                    return (self.guides.get(source) or (None, []))[1]
                if records:
                    self.guides[source] = (now, records)
                    self.failed.pop(source, None)
                else:
                    self.failed[source] = now
                    self.guides.setdefault(source, (None, []))
                result = self.guides[source][1]
            if records:
                self._save(source, now, records)
            return result

    def due(self, source, now=None):
        """When a guide should be fetched next: when it gets old, or a retry after a failure."""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            cached = self._cached(source)
            failed = self.failed.get(source)
        if failed:
            return failed + self.retry
        if not cached or not cached[0] or not cached[1]:
            return now
        return cached[0] + self.refresh

    def refresh_all(self, sources, now=None):
        """One round of the background thread: fetch the guides that are due.

        Returns how many seconds to wait until the next guide is due.
        """
        now = now or datetime.now(timezone.utc)
        for source in sources:
            if self.due(source, now) <= now:
                try:
                    count = len(self.update(source, now))
                    print(f"Programme guide of {source}: {count} programmes.", flush=True)
                except Exception as exc:  # the thread must keep running
                    with self.lock:
                        self.failed[source] = now
                    print(f"Could not refresh the {source} guide: {exc}", flush=True)
        next_due = min(self.due(source, now) for source in sources)
        return max(60.0, (next_due - now).total_seconds())

    def start(self, sources=None):
        """Keep the guides fresh in a background thread (once per process)."""
        if self.running:
            return
        sources = list(sources or PSM)
        self.stop_event.clear()

        def run():
            while not self.stop_event.is_set():
                wait = self.refresh_all(sources)
                self.stop_event.wait(wait)

        self.thread = threading.Thread(target=run, name="epg-refresh", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()


GUIDE = Guide()


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def main():
    from models.query_builder import on_air

    parser = argparse.ArgumentParser(description="Show what is on live TV from the programme guides")
    parser.add_argument("--source", choices=[*PSM, "all"], default="all")
    parser.add_argument("--channel", help="channel name or alias, e.g. TV3 or 'das erste'")
    parser.add_argument("--when", default="now", help="now, next, today, tonight, tomorrow, 20:00 ...")
    parser.add_argument("--refresh", action="store_true", help="fetch the guides again")
    args = parser.parse_args()

    sources = list(PSM) if args.source == "all" else [args.source]
    wanted = resolve_channels(args.channel) if args.channel else None
    for source in sources:
        records = GUIDE.records(source, force=args.refresh)
        print(f"{source}: {len(records)} programmes in the guide")
        for record in records:
            if wanted is not None and (source, record["channel"]) not in wanted:
                continue
            if on_air(record, args.when):
                print(f"  [{record['channel']}] {record['start_time']} - {record['end_time']}: {record['title']}")


if __name__ == "__main__":
    main()
