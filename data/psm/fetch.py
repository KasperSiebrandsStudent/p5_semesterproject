"""Harvest raw programme records from 3Cat and ARD Mediathek.

Each fetcher yields one plain dict per programme, with the field names the
source uses. data/psm/mapping.py turns them into our records.
"""

from concurrent.futures import ThreadPoolExecutor
import inspect
from itertools import islice
import time
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

import requests
from requests.adapters import HTTPAdapter

from config import load_yaml

_psm_config = load_yaml("psm.yaml")
PSM = _psm_config["sources"]
FETCH_WORKERS = _psm_config.get("fetch_workers", 8)
if type(FETCH_WORKERS) is not int or FETCH_WORKERS < 1:
    raise ValueError("fetch_workers in config/psm.yaml must be a positive integer")

# only the hosts in config/psm.yaml are asked, also when a response links somewhere else
HOSTS = {
    urlsplit(source[key]).hostname
    for source in PSM.values()
    for key in ("url", "media_url", "epg_url", "live_page_url")
    if key in source
}
HEADERS = {"User-Agent": "AAU-P5-student-project/1.0 (programme metadata)"}
PAUSE = 0.0
RETRIES = 3

SESSION = requests.Session()
_adapter = HTTPAdapter(pool_connections=25, pool_maxsize=25, max_retries=0)
SESSION.mount("https://", _adapter)
SESSION.mount("http://", _adapter)


# HTTP
def get(url, params=None, raise_server_errors=False):
    """GET with connection pooling, retries on 429/5xx, and returns None on 404 or persistent 5xx."""
    if urlsplit(url).hostname not in HOSTS:
        raise ValueError(f"{url} is not one of the broadcasters in config/psm.yaml")
    response = None
    for attempt in range(RETRIES):
        if PAUSE:
            time.sleep(PAUSE)
        try:
            response = SESSION.get(url, params=params, headers=HEADERS, timeout=30, allow_redirects=False)
            if response.status_code == 429:
                wait_s = 2 * (attempt + 1)
                print(f"HTTP 429 on {url}, retry {attempt + 1} in {wait_s}s", flush=True)
                time.sleep(wait_s)
                continue
            if response.status_code >= 500:
                wait_s = 3 * (attempt + 1)
                print(f"HTTP {response.status_code} on {url}, retry {attempt + 1} in {wait_s}s", flush=True)
                time.sleep(wait_s)
                continue
            break
        except requests.RequestException as exc:
            if attempt + 1 == RETRIES:
                print(f"Request failed for {url} after {RETRIES} attempts: {exc}", flush=True)
                return None
            time.sleep(2 * (attempt + 1))

    if response is None:
        return None
    if response.status_code in (404, 410):
        print(f"Not found: {response.url}", flush=True)
        return None
    if response.status_code >= 500:
        print(f"Server error {response.status_code} on {response.url} after {RETRIES} attempts, skipping.", flush=True)
        if raise_server_errors:
            response.raise_for_status()
        return None
    response.raise_for_status()
    return response


# 3Cat (DVB-I XML)
class CatalogueUnavailable(RuntimeError):
    """A catalogue endpoint did not respond after its retries."""


def xml(url, params):
    response = get(url, params)
    if response is None:
        raise CatalogueUnavailable(
            f"3Cat catalogue request failed after retries: {url} "
            f"(groupId={params.get('groupId', 'root')}). "
            "The catalogue is incomplete; retry the database build."
        )
    return ET.fromstring(response.content)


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
    candidates = []
    for location in contents.findall(".//{*}OnDemandProgram"):
        crid = location.find("{*}Program").get("crid")
        if crid not in info or crid in seen:
            continue
        seen.add(crid)
        if crid in known:
            yield crid, None
            continue
        record = flatten(info[crid], location)
        candidates.append((crid, record))

    if not candidates:
        return

    # Fetch media metadata concurrently for the new items in this group
    with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(candidates))) as pool:
        futures = {pool.submit(media_3cat, config, rec.get("ProgramURL")): (crid, rec) for crid, rec in candidates}
        for future, (crid, record) in futures.items():
            try:
                record["media"] = future.result() or {}
            except Exception as e:
                print(f"Error fetching media for {crid}: {e}", flush=True)
                record["media"] = {}
            yield crid, record


def fetch_3cat(config, known, limit=None, skipped_groups=None):
    """3Cat: categories -> their content groups -> the programmes of each group."""
    url, sid = config["url"], config["sid"]
    seen = set()
    yielded = 0
    categories = xml(url + "/categories", {"sid": sid})
    for category in members(categories):
        page = xml(url, {"groupId": category.get("groupId"), "sid": sid})
        category_title = category.findtext(".//{*}Title")
        for group in members(page, category.get("groupId")):
            group_id = group.get("groupId")
            try:
                for crid, record in group_3cat(config, group_id, seen, known):
                    if record:
                        record["category"] = category_title
                    yield crid, record
                    yielded += 1
                    if limit is not None and yielded >= limit:
                        return
            except CatalogueUnavailable as error:
                if skipped_groups is not None:
                    skipped_groups.append(group_id)
                print(f"WARNING: Skipping 3Cat group {group_id}: {error}", flush=True)


# ARD Mediathek (JSON page gateway)
def target(teaser):
    return ((teaser.get("links") or {}).get("target") or {}).get("href", "")


def _ard_skipped(skipped_groups, label, error):
    """Record a missing ARD page so the build does not delete unseen records."""
    if skipped_groups is not None:
        skipped_groups.append(f"ARD {label}")
    print(f"WARNING: Skipping ARD {label}: {error}", flush=True)


def _ard_page(url, skipped_groups, label, params=None):
    try:
        response = get(url, params)
        if response is None:
            raise CatalogueUnavailable("page unavailable after retries")
        return response.json()
    except (requests.RequestException, ValueError, CatalogueUnavailable) as error:
        _ard_skipped(skipped_groups, label, error)
        return None


def widget_teasers(widget, skipped_groups=None):
    """All teasers of a list widget, including accessible later pages."""
    yield from widget.get("teasers", [])
    paging = widget.get("pagination") or {}
    size, total = paging.get("pageSize"), paging.get("totalElements") or 0
    url = ((widget.get("links") or {}).get("self") or {}).get("href", "")
    page = 0
    while url and size and (page + 1) * size < total:
        page += 1
        params = {"pageNumber": page, "pageSize": size, "embedded": "true"}
        data = _ard_page(url.split("?")[0], skipped_groups, f"list {url} page {page}", params)
        if data is not None:
            yield from data.get("teasers", [])


def item_ard(url):
    """The player widget of one programme page, or None for live streams and missing pages."""
    response = get(url, raise_server_errors=True)
    if response is None:
        raise CatalogueUnavailable(f"detail page unavailable: {url}")
    widgets = response.json().get("widgets", [])
    return next((widget for widget in widgets if widget.get("type") == "player_ondemand"), None)


def fetch_ard(config, known, limit=None, skipped_groups=None):
    """ARD: rubrics -> their list widgets (all pages) -> the page of each programme."""
    seen = set()
    root = _ard_page(config["url"], skipped_groups, f"catalogue {config['url']}")
    if root is None:
        return
    teasers = (root.get("widgets") or [{}])[0].get("teasers", [])
    yielded = 0
    for rubric in teasers:
        rubric_url = target(rubric)
        rubric_data = _ard_page(rubric_url, skipped_groups, f"category {rubric_url}")
        if rubric_data is None:
            continue
        category = rubric.get("longTitle", "").strip()
        for widget in rubric_data.get("widgets", []):
            batch = []
            for teaser in widget_teasers(widget, skipped_groups):
                url = target(teaser)
                # the last part of the link is the id of the programme
                item_id = url.split("?")[0].rsplit("/", 1)[-1]
                if "/item/" not in url or item_id in seen:
                    continue
                seen.add(item_id)
                if item_id in known:
                    yield item_id, None
                    yielded += 1
                    if limit is not None and yielded >= limit:
                        return
                    continue
                batch.append((item_id, url, teaser))

            if not batch:
                continue

            with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(batch))) as pool:
                futures = {
                    pool.submit(item_ard, url): (item_id, url, teaser)
                    for item_id, url, teaser in batch
                }
                for future, (item_id, url, teaser) in futures.items():
                    try:
                        record = future.result()
                    except Exception as exc:
                        _ard_skipped(skipped_groups, f"item {url}", exc)
                        # A failed detail page can still have useful, source-provided
                        # catalogue metadata in the teaser. Do not invent missing fields.
                        is_server_error = (
                            isinstance(exc, requests.HTTPError)
                            and exc.response is not None
                            and exc.response.status_code >= 500
                        )
                        record = dict(teaser) if is_server_error else None
                        if record and (record.get("title") or record.get("clipTitle") or record.get("synopsis")):
                            record["id"] = item_id
                            record.setdefault("title", record.get("clipTitle"))
                            print(f"Using ARD teaser metadata for {item_id} after detail-page failure.", flush=True)
                        else:
                            record = None
                    if record:
                        record["category"] = category
                        yield item_id, record
                        yielded += 1
                        if limit is not None and yielded >= limit:
                            return


FETCHERS = {"3cat": fetch_3cat, "ard": fetch_ard}


def fetch(source, limit=None, known=(), skipped_groups=None):
    """(id, raw record) of the first limit programmes of one source (None = all).

    The programmes with an id in known are not fetched again, their record is None.
    Yields items lazily so progress bars (e.g. tqdm) can track extraction in real time.
    """
    fetcher = FETCHERS[source]
    signature = None
    try:
        signature = inspect.signature(fetcher)
        accepts_limit = "limit" in signature.parameters or any(
            parameter.kind == inspect.Parameter.VAR_KEYWORD
            for parameter in signature.parameters.values()
        )
    except (TypeError, ValueError):
        accepts_limit = True
    kwargs = {"limit": limit} if accepts_limit else {}
    if skipped_groups is not None and signature is not None and "skipped_groups" in signature.parameters:
        kwargs["skipped_groups"] = skipped_groups
    gen = fetcher(PSM[source], set(known), **kwargs)
    return islice(gen, limit)
