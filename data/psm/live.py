"""Fetch and query live TV channel schedules and currently airing programmes for 3Cat and ARD.

Extracts live programmes from each channel (configurable via `live_limit_per_channel`).

Usage:
    python -m data.psm.live                      # Show what is on now across all channels
    python -m data.psm.live --source 3cat --channel 1
    python -m data.psm.live --source ard --channel 1
    python -m data.psm.live --extract --limit-per-channel 10
"""
import argparse
from datetime import datetime, timezone, timedelta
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

from config import load_yaml
from data.psm.fetch import get, xml, flatten

# Channel mappings: numbers, aliases and identifiers
CHANNELS_3CAT = {
    "1": {"id": "cgsid_tv3", "name": "TV3", "aliases": ["1", "tv3", "channel 1", "canal 1"]},
    "2": {"id": "cgsid_sx3", "name": "SX3", "aliases": ["2", "sx3", "super3", "33", "channel 2"]},
    "3": {"id": "cgsid_324", "name": "3/24", "aliases": ["3", "324", "3/24", "3catinfo", "channel 3"]},
    "4": {"id": "cgsid_esport3", "name": "Esport3", "aliases": ["4", "esport3", "channel 4"]},
}

CHANNELS_ARD = {
    "1": {
        "id": "Y3JpZDovL2Rhc2Vyc3RlLmRlL0xpdmVzdHJlYW0tRGFzRXJzdGU",
        "name": "Das Erste",
        "aliases": ["1", "ard", "daserste", "das erste", "channel 1", "ard 1"],
    },
    "2": {
        "id": "Y3JpZDovL2FyZG1lZGlhdGhlay5kZS9saXZlc3RyZWFtL3RhZ2Vzc2NoYXUyNA",
        "name": "tagesschau24",
        "aliases": ["tagesschau24", "tagesschau", "news", "channel 2"],
    },
    "3": {
        "id": "Y3JpZDovL2FyZG1lZGlhdGhlay5kZS9saXZlc3RyZWFtL29uZXR2",
        "name": "ONE",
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
    """Extract up to limit schedule items for a 3Cat channel."""
    if limit <= 0:
        return []
    ch = CHANNELS_3CAT.get(str(channel_key)) or resolve_channel_3cat(channel_key)
    if not ch:
        return []
    ch_name = ch["name"]
    items = []

    # 1. Try DVB-I live endpoint
    try:
        config = load_yaml("psm.yaml")["sources"]["3cat"]
        params = {"sid": ch["id"], "type": "linear"}
        contents = xml(config["url"] + "/contents", params)
        info = {p.get("programId"): p for p in contents.findall(".//{*}ProgramInformation")}
        for location in contents.findall(".//{*}OnDemandProgram"):
            crid = location.find("{*}Program").get("crid")
            if crid not in info:
                continue
            rec = flatten(info[crid], location)
            title = rec.get("Title") or "Live Programme"
            if isinstance(title, list):
                title = title[0]
            items.append({
                "id": crid,
                "title": title,
                "description": rec.get("Synopsis") or "",
                "duration": 1800,
                "channel": ch_name,
                "start_time": datetime.now(timezone.utc).isoformat(),
                "genres": ["Live", ch_name, rec.get("category", "")],
                "audio_languages": ["ca"],
                "subtitle_languages": ["ca"],
                "programme_url": f"https://www.3cat.cat/directes/{ch_name.lower()}/",
                "available_until": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                "source": "3cat",
                "uid": f"3cat:{crid}",
                "live": True,
            })
            if len(items) >= limit:
                return items
    except Exception as exc:
        print(f"Could not extract 3Cat live schedule for {ch_name}: {exc}", flush=True)
    return items


def extract_ard_channel_schedule(channel_key, limit=10):
    """Extract up to limit schedule items for an ARD channel."""
    if limit <= 0:
        return []
    ch = CHANNELS_ARD.get(str(channel_key)) or resolve_channel_ard(channel_key)
    if not ch:
        return []
    ch_name = ch["name"]
    items = []

    # 1. Try ARD live gateway endpoint
    try:
        url = f"https://api.ardmediathek.de/page-gateway/pages/ard/item/{ch['id']}?devicetype=pc"
        resp = get(url)
        if resp:
            data = resp.json()
            for widget in data.get("widgets", []):
                for teaser in widget.get("teasers", []):
                    title = teaser.get("title") or teaser.get("clipTitle") or ""
                    if not title:
                        continue
                    t_id = teaser.get("id") or f"crid://ard.de/live/{ch_name}/{len(items) + 1}"
                    items.append({
                        "id": t_id,
                        "title": title,
                        "description": teaser.get("synopsis") or "",
                        "duration": 1800,
                        "channel": ch_name,
                        "start_time": datetime.now(timezone.utc).isoformat(),
                        "genres": ["Live", ch_name],
                        "audio_languages": ["de"],
                        "subtitle_languages": ["de"],
                        "programme_url": f"https://www.ardmediathek.de/live/{ch['id']}",
                        "available_until": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
                        "source": "ard",
                        "uid": f"ard:{t_id}",
                        "live": True,
                    })
                    if len(items) >= limit:
                        return items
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
        items = extract_ard_channel_schedule(ch["name"], limit=1) if ch else []
        if items:
            item = dict(items[0])
            item["channel_number"] = "1" if "Erste" in ch["name"] else "2"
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
