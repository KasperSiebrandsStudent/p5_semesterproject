"""Harvest raw programme records from 3Cat, ARD and ZDF.

Each fetcher yields one plain dict per programme, with the field names the
source uses. data/psm/mapping.py turns them into our records.
"""

from concurrent.futures import ThreadPoolExecutor
import inspect
from itertools import islice
import json
import re
import time
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree import ElementTree as ET

import requests
from requests.adapters import HTTPAdapter

from config import load_yaml
from data.psm.normalize import text as clean_text

_psm_config = load_yaml("psm.yaml")
PSM = _psm_config["sources"]
for _name, _fields in load_yaml("psm_ondemand_mappings.yaml")["sources"].items():
    PSM[_name]["fields"] = _fields
FETCH_WORKERS = _psm_config.get("fetch_workers", 8)
if type(FETCH_WORKERS) is not int or FETCH_WORKERS < 1:
    raise ValueError("fetch_workers in config/psm.yaml must be a positive integer")

# only the hosts in config/psm.yaml are asked, also when a response links somewhere else
HOSTS = {
    urlsplit(source[key]).hostname
    for source in PSM.values()
    for key in ("url", "media_url", "epg_url", "live_page_url", "web_page_url")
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
                        # ARD's public /video/<id> route accepts its URL-safe item IDs.
                        if re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", item_id):
                            record["web_url"] = f"https://www.ardmediathek.de/video/{item_id}"
                        yield item_id, record
                        yielded += 1
                        if limit is not None and yielded >= limit:
                            return


def zdf_pages(url, params=None):
    """Follow the DVB-I pagination links, rejecting loops and foreign hosts."""
    origin = urlsplit(url).hostname
    visited = set()
    while url:
        if url in visited or urlsplit(url).hostname != origin:
            raise CatalogueUnavailable(f"Invalid ZDF pagination link: {url}")
        visited.add(url)
        response = get(url, params)
        if response is None:
            raise CatalogueUnavailable(f"ZDF request failed: {url}")
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise CatalogueUnavailable(f"Invalid ZDF XML: {url}") from exc
        if root.find("{*}ProgramDescription") is None:
            raise CatalogueUnavailable(f"Missing ZDF programme description: {url}")
        yield root
        next_urls = [material.findtext(".//{*}MediaUri")
                     for material in root.findall(".//{*}GroupInformation/{*}BasicDescription/{*}RelatedMaterial")
                     if (material.find("{*}HowRelated") is not None and
                         (material.find("{*}HowRelated").get("href") or "").endswith(":pagination:next"))]
        if len(next_urls) > 1 or (next_urls and not next_urls[0]):
            raise CatalogueUnavailable(f"Invalid ZDF pagination: {url}")
        url, params = (next_urls[0] if next_urls else None), None


def zdf_credits(info):
    """Read the labelled cast and crew lists from a matched movie page."""
    if not isinstance(info, dict):
        return {}
    credits = {}
    for item in info.get("items") or []:
        section = None
        for paragraph in item.get("paragraph") or []:
            value = paragraph.get("text")
            if not isinstance(value, str):
                continue
            if re.fullmatch(r"h[1-6]", paragraph.get("style") or ""):
                section = {"darsteller": "cast", "stab": "director"}.get(value.casefold().strip())
                continue
            if section is None:
                continue
            for entry in re.findall(r"<li(?:\s[^>]*)?>(.*?)</li>", value, re.I | re.S):
                role, separator, name = (clean_text(entry) or "").partition(" - ")
                if separator and name and (section == "cast" or role.casefold() == "regie"):
                    names = credits.setdefault(section, [])
                    if name not in names:
                        names.append(name)
    return credits


def zdf_web_metadata(text, crid, url):
    """Read matching video metadata from ZDF's public Next.js page, if present."""
    match = re.search(r"/SCMS_([0-9a-fA-F-]{36})/", crid)
    if not match:
        return {}
    chunks = {}
    for script in re.findall(r"self\.__next_f\.push\((.*?)\)</script>", text, re.S):
        try:
            data = json.loads(script)
            payload = data[1] if isinstance(data, list) and len(data) > 1 else None
            if not isinstance(payload, str):
                continue
            for line in payload.splitlines():
                key, separator, value = line.partition(":")
                if separator:
                    try:
                        chunks[key] = json.loads(value)
                    except (ValueError, TypeError):
                        pass
        except (ValueError, TypeError):
            continue

    def walk(value):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from walk(child)
        elif isinstance(value, list):
            for child in value:
                yield from walk(child)

    def resolve(value):
        if not isinstance(value, str) or not re.fullmatch(r"\$[0-9a-f]+(?::[A-Za-z0-9_]+)*", value):
            return value
        parts = value[1:].split(":")
        result = chunks.get(parts[0])
        try:
            for part in parts[1:]:
                if isinstance(result, list):
                    result = result[3] if part == "props" else result[int(part)]
                else:
                    result = result[part]
            return result
        except (KeyError, IndexError, TypeError, ValueError):
            return None

    def matches(video, link):
        return (isinstance(video, dict) and video.get("__typename") == "Video"
                and isinstance(video.get("id"), str) and video["id"].lower() == match.group(1).lower()
                and isinstance(link, str) and link.rstrip("/") == url.rstrip("/"))

    candidates = []
    for chunk in chunks.values():
        for item in walk(chunk):
            if matches(item, item.get("sharingUrl")):
                candidates.append((item, None))
            if item.get("collectionType") == "MOVIE":
                hero = resolve(item.get("heroVideo"))
                tracking = resolve(hero.get("tracking")) if isinstance(hero, dict) else None
                if isinstance(tracking, dict) and matches(
                    hero, ((tracking.get("piano") or {}).get("click") or {}).get("target_url")
                ):
                    candidates.append((hero, item))
    if len(candidates) != 1:
        return {}
    video, movie = candidates[0]
    result = {key: resolve(video[key]) for key in ("contentType", "episodeInfo", "seo") if key in video}
    media_video = video
    if movie is not None:
        result["contentType"] = movie["collectionType"]
        if "seo" in movie:
            result["seo"] = resolve(movie["seo"])
        result.update(zdf_credits(resolve(movie.get("longInfoText"))))
        player_video = resolve(movie.get("video"))
        if isinstance(player_video, dict):
            media_video = player_video
    options = resolve(video.get("streamingOptions"))
    rating = resolve(options.get("fskMetaCollection")) if isinstance(options, dict) else None
    label = rating.get("title") if isinstance(rating, dict) else None
    if isinstance(label, str) and re.fullmatch(r"FSK\s*(?:0|6|12|16|18)", label.strip(), re.I):
        result["ageRating"] = label.strip()
    media = resolve(media_video.get("currentMedia"))
    nodes = (media.get("nodes") or []) if isinstance(media, dict) else []
    defaults = [node for node in nodes if isinstance(node, dict) and node.get("vodMediaType") == "DEFAULT"]
    if len(defaults) == 1:
        code = defaults[0].get("geoLocation")
        if isinstance(code, str) and code:
            result["geoLocation"] = code
    return result


def zdf_detail(config, crid, raw):
    """Enrich a box-set item with programme detail and its public website link."""
    response = get(config["program_url"], {"pid": crid})
    if response is None:
        raise CatalogueUnavailable(f"programme detail unavailable: {crid}")
    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise CatalogueUnavailable(f"invalid programme detail: {crid}") from exc
    info = next((n for n in root.findall(".//{*}ProgramInformation") if n.get("programId") == crid), None)
    locations = [n for n in root.findall(".//{*}OnDemandProgram")
                 if n.find("{*}Program") is not None and n.find("{*}Program").get("crid") == crid]
    if info is None or not locations:
        raise CatalogueUnavailable(f"programme detail missing on-demand metadata: {crid}")
    detail = flatten(info, locations[0])
    # Keep group fields when the detail endpoint does not supply a value.
    for key in ("MinimumAge", "AudioLanguage", "SubtitleLanguage", "PublishedDuration", "StartOfAvailability", "EndOfAvailability"):
        if detail.get(key):
            raw[key] = detail[key]
    ait = locations[0].find("{*}ProgramURL")
    ait_url = (ait.text or "").strip() if ait is not None else ""
    if ait_url and ait.get("contentType") == "application/vnd.dvb.ait+xml":
        if urlsplit(ait_url).hostname != urlsplit(config["program_url"]).hostname:
            raise CatalogueUnavailable(f"unexpected ZDF application descriptor host: {ait_url}")
        response = get(ait_url)
        if response is None:
            raise CatalogueUnavailable(f"application descriptor unavailable: {crid}")
        try:
            descriptor = ET.fromstring(response.content)
        except ET.ParseError as exc:
            raise CatalogueUnavailable(f"invalid application descriptor: {crid}") from exc
        for app in descriptor.findall(".//{*}Application"):
            if app.findtext(".//{*}OtherApp") != "application/xhtml+xml":
                continue
            base, location = app.findtext(".//{*}URLBase"), app.findtext("{*}applicationLocation")
            candidate = urljoin(base or "", location or "")
            parsed = urlsplit(candidate)
            if location and parsed.scheme == "https" and parsed.hostname == "www.zdf.de":
                raw["web_url"] = candidate
                break
    if raw.get("web_url"):
        try:
            page = get(raw["web_url"])
            if page is not None:
                raw["web_metadata"] = zdf_web_metadata(page.text, crid, raw["web_url"])
                if not raw.get("MinimumAge") and raw["web_metadata"].get("ageRating"):
                    raw["MinimumAge"] = raw["web_metadata"]["ageRating"]
        except (requests.RequestException, ValueError):
            # Website metadata is optional; the DVB-I record remains useful.
            pass
    return raw


def fetch_zdf(config, known, limit=None, skipped_groups=None):
    """Collect available on-demand programmes from ZDF DVB-I box sets."""
    seen, yielded = set(), 0

    def incomplete(label, exc):
        if skipped_groups is not None:
            skipped_groups.append(f"ZDF {label}")
        print(f"WARNING: Skipping ZDF {label}: {exc}", flush=True)

    for base in config["group_urls"]:
        try:
            categories = list(zdf_pages(base + "categories"))
            category_nodes = [node for page in categories for node in members(page)]
            if not category_nodes:
                raise CatalogueUnavailable("no category groups returned")
        except (CatalogueUnavailable, ValueError, requests.RequestException) as exc:
            incomplete(base, exc)
            continue
        for category in category_nodes:
            category_id = category.get("groupId")
            category_name = category.findtext(".//{*}Title")
            try:
                if not category_id:
                    raise CatalogueUnavailable("category has no group ID")
                pages = list(zdf_pages(base, {"groupId": category_id}))
                groups = [g.get("groupId") for page in pages for g in members(page, category_id)]
                if any(not group for group in groups):
                    raise CatalogueUnavailable("box set has no group ID")
            except (CatalogueUnavailable, ValueError, requests.RequestException) as exc:
                incomplete(category_id or base, exc)
                continue
            for group in groups:
                try:
                    for page in zdf_pages(base + "contents", {"groupId": group, "type": "ondemand"}):
                        information = {p.get("programId"): p for p in page.findall(".//{*}ProgramInformation")}
                        candidates = []
                        for location in page.findall(".//{*}OnDemandProgram"):
                            program = location.find("{*}Program")
                            crid = program.get("crid") if program is not None else None
                            if not crid or crid not in information:
                                raise CatalogueUnavailable("on-demand location has no matching programme")
                            if crid in seen:
                                continue
                            seen.add(crid)
                            if crid in known:
                                candidates.append((crid, None))
                            else:
                                record = flatten(information[crid], location)
                                record["category"] = category_name
                                candidates.append((crid, record))
                            if limit is not None and yielded + len(candidates) >= limit:
                                break
                        with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, max(1, len(candidates)))) as pool:
                            futures = [(crid, pool.submit(zdf_detail, config, crid, raw) if raw else None)
                                       for crid, raw in candidates]
                            for crid, future in futures:
                                try:
                                    record = future.result() if future else None
                                except (CatalogueUnavailable, ValueError, requests.RequestException) as exc:
                                    incomplete(crid, exc)
                                    continue
                                yield crid, record
                                yielded += 1
                                if limit is not None and yielded >= limit:
                                    return
                except (CatalogueUnavailable, ValueError, requests.RequestException) as exc:
                    incomplete(group, exc)


FETCHERS = {"3cat": fetch_3cat, "ard": fetch_ard, "zdf": fetch_zdf}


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
