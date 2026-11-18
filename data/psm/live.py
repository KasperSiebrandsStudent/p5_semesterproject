"""Query ARD now/next data and route live-TV queries for ARD and 3Cat.

ARD schedule entries are read from its now/next endpoint. 3Cat has no configured
schedule endpoint yet, so this module does not fabricate 3Cat programme data.

Usage:
    python -m data.psm.live                      # Show what is on now across all channels
    python -m data.psm.live --source 3cat --channel 1
    python -m data.psm.live --source ard --channel 1
    python -m data.psm.live --extract --limit-per-channel 10
"""
import argparse
from datetime import datetime
import re

try:
    from tqdm import tqdm
except ImportError:
    def tqdm(iterable, total=None, desc="", unit="items", **kwargs):
        count = 0
        for item in iterable:
            yield item
            count += 1
            if total and (count % max(1, total // 10) == 0 or count == total):
                print(f"{desc}: {count}/{total} {unit}", flush=True)
            elif not total and count % 50 == 0:
                print(f"{desc}: {count} {unit}", flush=True)

from data.psm.fetch import PSM, get

# Channel names and aliases used to resolve user queries.
CHANNELS_3CAT = {
    "1": {"name": "TV3", "aliases": ["1", "tv3", "channel 1", "canal 1"]},
    "2": {"name": "SX3", "aliases": ["2", "sx3", "super3", "33", "channel 2"]},
    "3": {"name": "3/24", "aliases": ["3", "324", "3/24", "3catinfo", "channel 3"]},
    "4": {"name": "Esport3", "aliases": ["4", "esport3", "channel 4"]},
}

CHANNELS_ARD = {
    "1": {
        "name": "Das Erste",
        "mediathek_name": "daserste",
        "aliases": ["1", "ard", "daserste", "das erste", "channel 1", "ard 1"],
    },
    "2": {
        "name": "tagesschau24",
        "mediathek_name": "tagesschau24",
        "aliases": ["tagesschau24", "tagesschau", "news", "channel 2"],
    },
    "3": {
        "name": "ONE",
        "mediathek_name": "one",
        "aliases": ["one", "ard one", "channel 3"],
    },
}

def resolve_channel_3cat(query_channel):
    if not query_channel:
        return CHANNELS_3CAT["1"]
    normalized = str(query_channel).strip().lower()
    for key, ch in CHANNELS_3CAT.items():
        if normalized == key or normalized == ch["name"].lower() or normalized in ch["aliases"]:
            return ch
    return None


def resolve_channel_ard(query_channel):
    if not query_channel:
        return CHANNELS_ARD["1"]
    normalized = str(query_channel).strip().lower()
    for key, ch in CHANNELS_ARD.items():
        if normalized == key or normalized == ch["name"].lower() or normalized in ch["aliases"]:
            return ch
    return None


def extract_3cat_channel_schedule(channel_key, limit=10):
    """Return no 3Cat schedule until a valid schedule endpoint is configured."""
    return []


def extract_ard_channel_schedule(channel_key, limit=10):
    """Extract current and next schedule entries from ARD's now/next feed."""
    if limit <= 0:
        return []
    ch = CHANNELS_ARD.get(str(channel_key)) or resolve_channel_ard(channel_key)
    if not ch:
        return []
    ch_name = ch["name"]
    items = []
    try:
        response = get(PSM["ard"]["live_url"])
        data = response.json() if response else {}
        channel_data = next(
            (
                entry for entry in data.get("channels", {}).values()
                if entry.get("mediathekName") == ch["mediathek_name"]
            ),
            None,
        )
        if not channel_data:
            return []
        events = channel_data.get("events", [])
        events.sort(key=lambda event: event.get("runningState") != "now")
        for event in events:
            state = event.get("runningState")
            if state not in ("now", "next"):
                continue
            title_data = event.get("title") or {}
            title = (title_data.get("short") or title_data.get("long")) if isinstance(title_data, dict) else title_data
            if not title:
                continue
            start = event.get("startDate")
            end = event.get("endDate")
            try:
                duration = int((datetime.fromisoformat(end.replace("Z", "+00:00")) - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds())
            except (AttributeError, TypeError, ValueError):
                duration = None
            # One id per broadcast, not per now/next slot: build_database only
            # adds ids it has not stored, so a slot id would keep the first
            # programme it ever saw. The search filters on start_time and
            # available_until, so past broadcasts are never shown as on air.
            stable_id = f"live:{ch['mediathek_name']}:{event.get('id') or start or state}"
            item = {
                "id": stable_id,
                "title": title,
                "description": event.get("synopsis") or "",
                "duration": duration,
                "channel": ch_name,
                "start_time": start,
                "available_until": end,
                "running_state": state,
                "genres": ["Live", ch_name],
                "audio_languages": ["de"],
                "programme_url": f"https://www.ardmediathek.de/live/{ch['mediathek_name']}",
                "source": "ard",
                "uid": f"ard:{stable_id}",
                "live": True,
            }
            items.append(item)
            if len(items) >= limit:
                break
    except Exception as exc:
        print(f"Could not extract ARD live schedule for {ch_name}: {exc}", flush=True)
    return items


def extract_all_live(limit_per_channel=10):
    """Extract live schedule items across all channels of all broadcasters."""
    all_items = []
    channels = [(ch, "3cat") for ch in CHANNELS_3CAT] + [(ch, "ard") for ch in CHANNELS_ARD]
    for ch_key, source in tqdm(channels, desc="Extracting live schedules", unit="channel"):
        if source == "3cat":
            items = extract_3cat_channel_schedule(ch_key, limit=limit_per_channel)
        else:
            items = extract_ard_channel_schedule(ch_key, limit=limit_per_channel)
        all_items.extend(items)
    return all_items


def get_live_now(broadcaster=None, channel=None):
    """Return the currently airing programme for the given broadcaster and channel."""
    b = (broadcaster or "").strip().lower()
    results = []
    if not b or "3cat" in b or "tv3" in b or "catalan" in b:
        ch = resolve_channel_3cat(channel)
        items = extract_3cat_channel_schedule(ch["name"], limit=1) if ch else []
        if items:
            item = dict(items[0])
            item["channel_number"] = "1" if ch["name"] == "TV3" else ch.get("aliases", [""])[0]
            item["broadcaster"] = "3Cat"
            results.append(item)
    if not b or "ard" in b or "german" in b or "daserste" in b:
        ch = resolve_channel_ard(channel)
        items = extract_ard_channel_schedule(ch["name"], limit=10) if ch else []
        current = next((item for item in items if item.get("running_state") == "now"), None)
        items = [current] if current else []
        if items:
            item = dict(items[0])
            item["channel_number"] = next(
                key for key, channel_info in CHANNELS_ARD.items()
                if channel_info["name"] == ch["name"]
            )
            item["broadcaster"] = "ARD"
            results.append(item)
    return results


CHANNEL_KEYWORDS = (
    "3cat", "tv3", "sx3", "super3", "33", "3/24", "324", "esport3", "esport",
    "ard", "das erste", "daserste", "tagesschau24", "tagesschau", "one",
    "channel 1", "channel 2", "channel 3", "channel 4",
    "canal 1", "canal 2", "canal 3", "canal 4",
)

LIVE_QUERY_RE = re.compile(
    r"\b(what('?s| is)? (on|airing|playing)|right now|now|live|schedule|currently airing)\b",
    re.IGNORECASE,
)


def is_live_query(text):
    """Check if a query is asking for live / currently broadcasting content."""
    t = text.lower()
    has_live_indicator = bool(LIVE_QUERY_RE.search(t))
    has_source = any(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", t) for k in CHANNEL_KEYWORDS)
    return has_live_indicator and has_source


def parse_live_request(query):
    """Identify the target broadcaster and channel from user query text."""
    q = query.lower()

    # 3Cat channels
    contains = lambda *phrases: any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", q) for p in phrases)
    if contains("sx3", "super3", "channel 2", "canal 2"):
        return "3cat", "SX3"
    if contains("3/24", "324", "channel 3", "canal 3"):
        return "3cat", "3/24"
    if contains("esport3", "esport", "channel 4", "canal 4"):
        return "3cat", "Esport3"
    if contains("tv3", "channel 1", "canal 1", "3cat"):
        return "3cat", "TV3"

    # ARD channels
    if contains("tagesschau24", "tagesschau 24"):
        return "ard", "tagesschau24"
    if contains("one", "ard one"):
        return "ard", "ONE"
    if contains("ard", "das erste", "daserste"):
        return "ard", "Das Erste"

    return None, None


def get_live_answer(query):
    """Format a response string describing what is on live TV right now."""
    broadcaster, channel = parse_live_request(query)
    results = get_live_now(broadcaster=broadcaster, channel=channel)

    parts = []
    for item in results:
        b_name = item.get("broadcaster", item.get("source", "").upper())
        c_name = item.get("channel", "")
        title = item.get("title")
        desc = item.get("description")
        ch_num_str = item.get("channel_number") or ("1" if c_name in ("TV3", "Das Erste") else "")
        ch_num_part = f" (Channel {ch_num_str})" if ch_num_str else ""
        parts.append(
            f"On {b_name}'s {c_name}{ch_num_part}, **{title}** is currently on air: {desc}"
        )
    return "\n\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description="Query live broadcaster schedules")
    parser.add_argument("--source", choices=["3cat", "ard", "all"], default="all")
    parser.add_argument("--channel", default="1", help="Channel number or name (e.g. 1, TV3, Das Erste)")
    parser.add_argument("--extract", action="store_true", help="Extract schedule items for all channels")
    parser.add_argument("--limit-per-channel", type=int, default=10, help="Number of items to extract per channel")
    args = parser.parse_args()

    if args.extract:
        items = extract_all_live(limit_per_channel=args.limit_per_channel)
        print(f"Extracted {len(items)} live schedule items across all channels:")
        for it in items:
            print(f"[{it['source']}] {it['channel']}: {it['title']} ({it.get('duration')}s) - {it.get('start_time')}")
        return

    results = get_live_now(broadcaster=None if args.source == "all" else args.source, channel=args.channel)
    for res in results:
        b_name = res.get("broadcaster", res.get("source", "").upper())
        print(f"[{b_name}] {res['channel']}: {res['title']}")
        if res.get("description"):
            print(f"   {res['description']}")
        if res.get("programme_url"):
            print(f"   Watch: {res['programme_url']}")


if __name__ == "__main__":
    main()
