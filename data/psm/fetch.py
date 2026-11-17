"""Harvest raw programme records from 3Cat and ARD Mediathek.

Each fetcher yields one plain dict per programme, with the field names the
source uses. data/psm/mapping.py turns them into our records.
"""

from itertools import islice
import time
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

import requests

from config import load_yaml

PSM = load_yaml("psm.yaml")["sources"]

# only the hosts in config/psm.yaml are asked, also when a response links somewhere else
HOSTS = {urlsplit(source[key]).hostname for source in PSM.values() for key in ("url", "media_url") if key in source}
HEADERS = {"User-Agent": "AAU-P5-student-project/1.0 (programme metadata)"}
PAUSE = 0.5
RETRIES = 3


# HTTP
def get(url, params=None):
    """GET with a short pause and a retry on 429/5xx. Returns None on 404."""
    if urlsplit(url).hostname not in HOSTS:
        raise ValueError(f"{url} is not one of the broadcasters in config/psm.yaml")
    for attempt in range(RETRIES):
        time.sleep(PAUSE)
        response = requests.get(url, params=params, headers=HEADERS, timeout=30, allow_redirects=False)
        if response.status_code != 429 and response.status_code < 500:
            break
        print(f"HTTP {response.status_code} on {url}, retry {attempt + 1}")
        time.sleep(5 * (attempt + 1))
    if response.status_code == 404:
        print(f"Not found: {response.url}")
        return None
    response.raise_for_status()
    return response


# 3Cat (DVB-I XML)
def xml(url, params):
    return ET.fromstring(get(url, params).content)


def flatten(*nodes):
    """XML elements to {tag: text}, a list of texts when a tag repeats."""
    record = {}
    for node in nodes:
        record.update(node.attrib)
        for child in node.iter():
            text = (child.text or "").strip()
            if not text:
                continue
            tag = child.tag.split("}")[-1]
            if tag not in record:
                record[tag] = text
            elif isinstance(record[tag], list):
                record[tag].append(text)
            else:
                record[tag] = [record[tag], text]
    return record


def members(root, parent=None):
    """GroupInformation elements that are a member of parent (or of anything)."""
    for group in root.findall(".//{*}GroupInformation"):
        parents = [member.get("crid") for member in group.findall("{*}MemberOf")]
        if parents and (parent is None or parent in parents):
            yield group


def media_3cat(config, program_url):
    """The 3Cat media API has the languages, subtitles and age rating."""
    pid = parse_qs(urlsplit(program_url or "").query).get("pid")
    if not pid:
        return {}
    params = {"media": "video", "idint": pid[0], "profile": "apptv_hbbtv-html5_tv3"}
    response = get(config["media_url"], params)
    return response.json() if response else {}


def group_3cat(config, group_id, seen, known):
    """(id, record) of the programmes of one content group not seen before. Known ones have no record."""
    params = {"groupId": group_id, "sid": config["sid"], "type": "ondemand"}
    contents = xml(config["url"] + "/contents", params)
    info = {p.get("programId"): p for p in contents.findall(".//{*}ProgramInformation")}
    for location in contents.findall(".//{*}OnDemandProgram"):
        crid = location.find("{*}Program").get("crid")
        if crid not in info or crid in seen:
            continue
        seen.add(crid)
        if crid in known:
            yield crid, None
            continue
        record = flatten(info[crid], location)
        record["media"] = media_3cat(config, record.get("ProgramURL"))
        yield crid, record


def fetch_3cat(config, known):
    """3Cat: categories -> their content groups -> the programmes of each group."""
    url, sid = config["url"], config["sid"]
    seen = set()
    for category in members(xml(url + "/categories", {"sid": sid})):
        page = xml(url, {"groupId": category.get("groupId"), "sid": sid})
        for group in members(page, category.get("groupId")):
            for crid, record in group_3cat(config, group.get("groupId"), seen, known):
                if record:
                    record["category"] = category.findtext(".//{*}Title")
                yield crid, record


# ARD Mediathek (JSON page gateway)
def target(teaser):
    return ((teaser.get("links") or {}).get("target") or {}).get("href", "")


def widget_teasers(widget):
    """All teasers of a list widget, also the ones on later pages."""
    yield from widget.get("teasers", [])
    paging = widget.get("pagination") or {}
    size, total = paging.get("pageSize"), paging.get("totalElements") or 0
    url = ((widget.get("links") or {}).get("self") or {}).get("href", "")
    page = 0
    while url and size and (page + 1) * size < total:
        page += 1
        params = {"pageNumber": page, "pageSize": size, "embedded": "true"}
        response = get(url.split("?")[0], params)
        yield from response.json().get("teasers", []) if response else []


def item_ard(url):
    """The player widget of one programme page, or None for live streams and missing pages."""
    response = get(url)
    widgets = response.json().get("widgets", []) if response else []
    return next((widget for widget in widgets if widget.get("type") == "player_ondemand"), None)


def fetch_ard(config, known):
    """ARD: rubrics -> their list widgets (all pages) -> the page of each programme."""
    seen = set()
    for rubric in get(config["url"]).json()["widgets"][0]["teasers"]:
        for widget in get(target(rubric)).json().get("widgets", []):
            for teaser in widget_teasers(widget):
                url = target(teaser)
                # the last part of the link is the id of the programme
                item_id = url.split("?")[0].rsplit("/", 1)[-1]
                if "/item/" not in url or item_id in seen:
                    continue
                seen.add(item_id)
                if item_id in known:
                    yield item_id, None
                    continue
                record = item_ard(url)
                if record:
                    record["category"] = rubric.get("longTitle", "").strip()
                    yield item_id, record


FETCHERS = {"3cat": fetch_3cat, "ard": fetch_ard}


def fetch(source, limit=None, known=()):
    """(id, raw record) of the first limit programmes of one source (None = all).

    The programmes with an id in known are not fetched again, their record is None.
    """
    return list(islice(FETCHERS[source](PSM[source], set(known)), limit))
