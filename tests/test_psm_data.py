"""
Offline tests for the broadcaster data in data/psm (no network).

The raw records are small hand-written copies of what fetch_3cat and
fetch_ard return, and the field paths are the real ones in config/psm.yaml.

Run from the repo root:
    python -m pytest -q tests/test_psm_data.py
"""

from data.psm import normalize
from data.psm.fetch import PSM
from data.psm.mapping import clean, map_record, mark_missing, publication_region

# one programme as fetch_3cat flattens it (DVB-I XML + media API)
RAW_3CAT = {
    "programId": "crid://crid.3cat.cat/id/asset/6004201-1-8205",
    "Title": ["T1xC1 - Operacio sortida", "Episodi 1"],
    "Synopsis": "El Ricard i el Roger son...",
    "PublishedDuration": "PT28M12S",
    "ProgramURL": "https://dvbi-api.3cat.cat/crid.3cat.cat/id/asset/ait.aitx?pid=1",
    "EndOfAvailability": "2099-01-01T00:00:00Z",
    "category": "series",
    "media": {
        "informacio": {
            "descripcio": "El Ricard i el Roger son pare i fill.",
            "permalink": "https://www.3cat.cat/3cat/operacio-sortida/video/4213590/",
            "codi_etic": {"text": "Per a tots els publics", "id": "CE_TP"},
        },
        "idiomes": [{"id": "PU_CATALA", "desc": "Catala", "main": True}],
        "subtitols": [{"text": "Catala (SPS)", "iso": "ca", "format": "ebuttd"}],
    },
}

# one player_ondemand widget as fetch_ard returns it
RAW_ARD = {
    "id": "Y3JpZDovL2FyZC5kZS9wbGFuQVJE",
    "title": "Dream Scenario",
    "synopsis": "Spielfilm 2023\n\nPaul <b>(Nicolas Cage)</b> &amp; Familie.",
    "maturityContentRating": "FSK12",
    "availableTo": "2026-12-13T04:30:00Z",
    "category": "Filme",
    "mediaCollection": {
        "embedded": {
            "meta": {"durationSeconds": 5639},
            "subtitles": [{"kind": "normal", "languageCode": "deu"}],
            "streams": [
                {"kind": "main", "media": [
                    {"audios": [{"kind": "standard", "languageCode": "deu"}]},
                    {"audios": [{"kind": "standard", "languageCode": "deu"},
                                {"kind": "standard", "languageCode": "eng"}]},
                ]},
            ],
        }
    },
}


def test_source_geographic_signals_remain_distinct_from_missing():
    cat = dict(RAW_3CAT, media={**RAW_3CAT["media"], "media": {"geo": "TOTS"}})
    assert map_record(cat, PSM["3cat"]["fields"])["source_geo"] == "TOTS"
    ard = mark_missing(map_record(dict(RAW_ARD, geoblocked=False), PSM["ard"]["fields"]))
    assert ard["source_geoblocked"] is False
    absent = mark_missing(map_record(RAW_ARD, PSM["ard"]["fields"]))
    assert absent["source_geoblocked"] is None
    assert publication_region("3cat", {"source_geo": "TOTS"}) == "world"
    assert publication_region("3cat", {"source_geo": "ESPANYA"}) == "ES"
    assert publication_region("3cat", {"source_geo": "OTHER"}) is None
    assert publication_region("ard", {"source_geoblocked": True}) == "DE"
    assert publication_region("ard", ard) == "world"
    assert publication_region("ard", absent) is None


def test_map_3cat():
    record = clean(map_record(RAW_3CAT, PSM["3cat"]["fields"]))
    assert record["id"] == "crid://crid.3cat.cat/id/asset/6004201-1-8205"
    # the episode code is metadata, not part of the title (data/psm/mapping.py)
    assert record["title"] == "Operacio sortida"
    assert (record["season_number"], record["episode_number"]) == (1, 1)
    assert record["description"] == "El Ricard i el Roger son pare i fill."
    assert record["duration"] == 28 * 60 + 12
    assert record["genres"] == ["series"]
    assert record["audio_languages"] == ["ca"]
    assert record["subtitle_languages"] == ["ca"]
    assert record["age_rating"] == "CE_TP"
    assert record["programme_url"].startswith("https://www.3cat.cat/")
    assert record["available_until"] == "2099-01-01T00:00:00Z"


def test_3cat_title_without_episode_code_gets_no_numbers():
    raw = dict(RAW_3CAT, Title="Operacio sortida")
    record = clean(map_record(raw, PSM["3cat"]["fields"]))
    assert record["title"] == "Operacio sortida"
    # missing, like any metadata the broadcaster does not give, not the title list
    assert record["season_number"] is None and record["episode_number"] is None


def test_3cat_episode_numbering_is_separate_metadata():
    raw = dict(RAW_3CAT, Title=["T2xC5 – Plaer sense etiquetes", "Episodi 5"])
    record = clean(map_record(raw, PSM["3cat"]["fields"]))
    assert record["title"] == "Plaer sense etiquetes"
    assert record["season_number"] == 2
    assert record["episode_number"] == 5


def test_map_ard():
    record = clean(map_record(RAW_ARD, PSM["ard"]["fields"]))
    assert record["title"] == "Dream Scenario"
    assert record["description"] == "Spielfilm 2023 Paul (Nicolas Cage) & Familie."
    assert record["duration"] == 5639
    assert record["genres"] == ["Filme"]
    assert record["audio_languages"] == ["de", "en"]
    assert record["subtitle_languages"] == ["de"]
    assert record["age_rating"] == "FSK12"
    assert "programme_url" not in record


def test_ard_trailers_are_excluded_and_identified():
    from data.psm.mapping import is_promotional_clip

    teaser = clean(map_record({"title": "Trailer: Tatort - Narrentanz", "type": "trailer"},
                              PSM["ard"]["fields"]))
    programme = clean(map_record({"title": "Tatort - Narrentanz", "type": "ondemand"},
                                 PSM["ard"]["fields"]))
    assert teaser["content_type"] == "trailer"
    assert is_promotional_clip(teaser)
    assert not is_promotional_clip(programme)


def test_ebucoreplus_represents_catalogue_metadata():
    from data.psm.ebucoreplus import editorial_object

    record = clean(map_record(RAW_3CAT, PSM["3cat"]["fields"]))
    metadata = editorial_object(record)
    assert metadata["@type"] == "ec:EditorialObject"
    assert metadata["ec:hasIdentifier"]["ec:identifierValue"] == record["id"]
    assert metadata["ec:title"] == record["title"]
    assert metadata["ec:contentDescription"] == record["description"]
    assert metadata["ec:hasDuration"] == {"@type": "ec:TimelinePoint", "ec:equivalentTime": 1692}
    assert metadata["ec:hasGenre"] == [{"@type": "skos:Concept", "skos:prefLabel": "series"}]
    audio = metadata["ec:isInstantiatedBy"]["ec:hasAudioTrack"][0]
    subtitles = metadata["ec:hasSubtitling"][0]
    assert audio["@type"] == "ec:AudioTrack" and subtitles["@type"] == "ec:Subtitling"
    assert audio["ec:hasLanguage"] == subtitles["ec:hasLanguage"] == {
        "@type": "ec:Language", "skos:notation": "ca",
    }
    assert metadata["ec:hasRating"]["ec:ratingValue"] == "CE_TP"
    assert metadata["rdfs:seeAlso"] == {"@id": record["programme_url"]}
    event = metadata["ec:hasPublicationHistory"]["ec:hasPublicationEvent"]
    assert event["time:hasEnd"]["time:inXSDDateTimeStamp"] == "2099-01-01T00:00:00+00:00"


def test_ebucoreplus_omits_missing_values_and_keeps_zero_duration():
    from data.psm.ebucoreplus import editorial_object
    from data.psm.mapping import mark_missing

    metadata = editorial_object(mark_missing({
        "id": "a", "title": "A", "duration": 0, "available_until": "unknown",
    }))
    assert set(metadata) == {"@context", "@type", "ec:hasIdentifier", "ec:title", "ec:hasDuration"}
    assert metadata["ec:hasDuration"]["ec:equivalentTime"] == 0


def test_missing_path_gives_none():
    record = map_record({"title": "x"}, {"title": "title", "duration": "a.b.c"})
    assert record == {"title": "x", "duration": None}


def test_seconds():
    assert normalize.seconds("PT1H2M3S") == 3723
    assert normalize.seconds("PT45M") == 2700
    assert normalize.seconds("P1DT1S") == 86401
    assert normalize.seconds(90) == 90
    assert normalize.seconds("90.7") == 90
    assert normalize.seconds("") is None
    assert normalize.seconds("soon") is None


def test_languages():
    codes = ["deu", "ger", "cat", "spa", "en"]
    assert normalize.languages(codes) == ["de", "ca", "es", "en"]
    assert normalize.languages("PU_CASTELLA") == ["es"]
    assert normalize.languages(None) == []


def test_text_and_lists():
    assert normalize.text("  a<br/>b \n c ") == "a b c"
    assert normalize.text(["main", "secondary"]) == "main"
    assert normalize.text(None) is None
    assert normalize.as_list("x") == ["x"]
    assert normalize.as_list(["x"]) == ["x"]
    assert normalize.as_list(None) == []


def test_programmes_in_the_database_are_read_like_any_source(monkeypatch):
    import numpy as np
    from qdrant_client import QdrantClient
    from data.psm import database
    from eval import sources

    client = QdrantClient(":memory:")
    monkeypatch.setattr(database, "connect", lambda: client)
    monkeypatch.setattr(client, "close", lambda: None)
    programmes = [{"id": "a", "title": "Tatort", "description": "Krimi", "genres": ["Krimi"], "source": "ard"},
                  {"id": "b", "title": "Polonia", "description": "Humor", "genres": [], "source": "3cat"}]
    database.update(client, programmes, np.ones((2, 4)), gone=[])

    ard = sources.load_source("ARD")
    assert [(p["uid"], p["title"], p["genres"]) for p in ard] == [("ARD:1", "Tatort", "Krimi")]
    assert "Tatort" in ard[0]["text"] and ard[0]["castList"] == []


def test_every_mapping_uses_only_our_standard_fields():
    from data.psm.mapping import check

    for source in PSM:
        check(source)
    PSM["ard"]["fields"]["director"] = "director"
    try:
        check("ard")
        assert False, "a field outside config/fields.yaml was accepted"
    except ValueError as error:
        assert "director" in str(error)
    finally:
        del PSM["ard"]["fields"]["director"]


def test_an_update_only_fetches_new_programmes_and_keeps_the_numbers(monkeypatch, tmp_path):
    import sys
    import numpy as np
    from qdrant_client import QdrantClient
    from data.psm import build_database, database, fetch
    from eval import sources

    client = QdrantClient(":memory:")
    monkeypatch.setattr(client, "close", lambda: None)
    monkeypatch.setattr(database, "connect", lambda: client)
    monkeypatch.setattr(build_database, "connect", lambda: client)
    monkeypatch.setattr(build_database, "project_path", lambda path: tmp_path / path)
    monkeypatch.setattr(sys, "argv", ["build_database", "--unlimited"])
    vectors = {"A": [1, 0, 0, 0], "B": [0, 1, 0, 0], "C": [0, 0, 1, 0]}
    embedded = []
    monkeypatch.setattr(build_database, "embed", lambda new: embedded.extend(p["title"] for p in new)
                        or np.array([vectors[p["title"]] for p in new], dtype=np.float32))

    def catalogue(*titles):
        """ARD has these programmes, the id of each is its title. 3Cat has none."""
        def fetch_ard(config, known):
            for title in titles:
                yield title, None if title in known else dict(RAW_ARD, id=title, title=title)
        monkeypatch.setitem(fetch.FETCHERS, "ard", fetch_ard)
        monkeypatch.setitem(fetch.FETCHERS, "3cat", lambda config, known: iter([]))

    catalogue("A", "B")
    build_database.main()
    client.delete_payload(database.CONFIG["collection"], ["ebucoreplus", "ebucoreplus_version"], points=[2])
    catalogue("B", "C")
    embedded.clear()
    build_database.main()

    assert embedded == ["C"]
    assert [(point.id, point.payload["ebucoreplus"]["ec:title"]) for point in database.read(client)] == [
        (2, "B"), (3, "C"),
    ]
    ard = sources.load_source("ARD")
    assert [(p["uid"], p["title"]) for p in ard] == [("ARD:2", "B"), ("ARD:3", "C")]
    # the dense index of the chat is the vectors in the database, in the same order
    dense = np.load(tmp_path / "data/indexes/dense/ARD.npz")["embeddings"]
    assert dense.tolist() == [vectors["B"], vectors["C"]]


def test_channel_aliases_come_from_the_config():
    from data.psm.live import resolve_channels

    assert resolve_channels("TV3") == {("3cat", "TV3")}
    assert resolve_channels("das  erste") == {("ard", "Das Erste")}
    assert resolve_channels("daserste") == {("ard", "Das Erste")}
    assert resolve_channels("3/24") == {("3cat", "3CatInfo")}
    # one name for two broadcasters gives both; the source filter picks one
    assert resolve_channels("channel 1") == {("3cat", "TV3"), ("ard", "Das Erste")}
    assert resolve_channels("someone") == set()


def test_get_graceful_on_http_500(monkeypatch):
    from data.psm import fetch

    class DummyResponse:
        status_code = 500
        url = "https://api.ardmediathek.de/test"

    monkeypatch.setattr(fetch.SESSION, "get", lambda *args, **kwargs: DummyResponse())
    # Should not raise requests.exceptions.HTTPError, but return None gracefully
    result = fetch.get("https://api.ardmediathek.de/test")
    assert result is None


DVBI_SCHEDULE = b"""<TVAMain xmlns="urn:tva:metadata:2024"><ProgramDescription>
<ProgramInformationTable>
  <ProgramInformation programId="crid://3cat/1"><BasicDescription>
    <Title type="main">Telenoticies migdia</Title><Synopsis>Les noticies del dia</Synopsis>
  </BasicDescription></ProgramInformation>
  <ProgramInformation programId="crid://3cat/2"><BasicDescription>
    <Title type="main">Cuines</Title><Synopsis>Informaci\xc3\xb3 no disponible</Synopsis>
  </BasicDescription></ProgramInformation>
</ProgramInformationTable>
<ProgramLocationTable><Schedule serviceIDRef="tag:dvb.org,2023:cgsid_tv3">
  <ScheduleEvent><Program crid="crid://3cat/1"/>
    <InstanceDescription><AVAttributes><AudioAttributes><AudioLanguage>ca</AudioLanguage></AudioAttributes></AVAttributes></InstanceDescription>
    <PublishedStartTime>2026-11-18T13:30:00Z</PublishedStartTime><PublishedDuration>PT1H</PublishedDuration>
  </ScheduleEvent>
  <ScheduleEvent><Program crid="crid://3cat/2"/>
    <PublishedStartTime>2026-11-18T14:30:00Z</PublishedStartTime><PublishedDuration>PT30M</PublishedDuration>
  </ScheduleEvent>
</Schedule></ProgramLocationTable></ProgramDescription></TVAMain>"""


def test_dvbi_guide_gives_start_end_and_description(monkeypatch):
    from datetime import datetime, timezone
    from data.psm import live

    class Response:
        content = DVBI_SCHEDULE

    asked = []
    monkeypatch.setattr(live, "get", lambda url, params=None: asked.append(params) or Response())
    start = datetime(2026, 11, 18, tzinfo=timezone.utc)
    records = live.dvbi_channel("3cat", "TV3", "cgsid_tv3", start, start.replace(day=19))

    assert asked[0]["sid"] == "cgsid_tv3" and asked[0]["start"] < asked[0]["end"]
    assert [r["title"] for r in records] == ["Telenoticies migdia", "Cuines"]
    assert records[0]["start_time"] == "2026-11-18T13:30:00Z"
    assert records[0]["end_time"] == "2026-11-18T14:30:00Z"  # start + duration
    assert records[0]["channel"] == "TV3" and records[0]["live"] is True
    assert records[0]["audio_languages"] == ["ca"]
    assert records[1]["description"] is None  # "not available" is not a description


def test_ard_guide_reads_every_configured_channel(monkeypatch):
    from datetime import date
    from data.psm import live

    class Response:
        def json(self):
            return {"channels": [
                {"id": "daserste", "timeSlots": [[{
                    "id": "event-1", "title": "Tagesschau", "synopsis": "Nachrichten",
                    "broadcastedOn": "2026-11-18T20:00:00+01:00",
                    "broadcastEnd": "2026-11-18T20:15:00+01:00",
                }]]},
                {"id": "not-configured", "timeSlots": [[{
                    "id": "event-2", "title": "Other", "broadcastedOn": "2026-11-18T20:00:00+01:00",
                }]]},
            ]}

    monkeypatch.setattr(live, "get", lambda url, params=None: Response())
    records = live.ard_day("ard", date(2026, 11, 18))

    assert len(records) == 1
    assert records[0]["channel"] == "Das Erste"
    assert records[0]["start_time"] == "2026-11-18T19:00:00Z"
    assert records[0]["end_time"] == "2026-11-18T19:15:00Z"
    assert records[0]["duration"] == 15 * 60


def test_guide_cache_fetches_again_only_when_old(tmp_path):
    from datetime import datetime, timedelta, timezone
    from data.psm.live import Guide

    calls = []

    def fetch(source, now):
        calls.append(now)
        return [] if len(calls) == 3 else [{"title": f"fetch {len(calls)}"}]

    guide = Guide(cache_dir=tmp_path, refresh=timedelta(hours=6), fetch=fetch)
    t0 = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)

    assert guide.records("ard", now=t0)[0]["title"] == "fetch 1"
    assert guide.records("ard", now=t0 + timedelta(hours=5))[0]["title"] == "fetch 1"
    assert len(calls) == 1
    assert guide.records("ard", now=t0 + timedelta(hours=7))[0]["title"] == "fetch 2"
    # a failed fetch keeps the last guide instead of answering from nothing
    assert guide.records("ard", now=t0 + timedelta(hours=14))[0]["title"] == "fetch 2"
    assert len(calls) == 3

    # a new chat reads the guide from disk and does not fetch while it is fresh
    restarted = Guide(cache_dir=tmp_path, refresh=timedelta(hours=6), fetch=fetch)
    assert restarted.records("ard", now=t0 + timedelta(hours=8))[0]["title"] == "fetch 2"
    assert len(calls) == 3  # fetched at +7h, so still fresh at +8h


def test_live_extraction_returns_no_fabricated_data_when_api_unavailable(monkeypatch):
    from datetime import datetime, timezone
    from data.psm import live

    monkeypatch.setattr(live, "get", lambda *args, **kwargs: None)
    start = datetime(2026, 11, 18, tzinfo=timezone.utc)
    assert live.dvbi_channel("3cat", "TV3", "cgsid_tv3", start, start) == []
    assert live.ard_day("ard", start.date()) == []
    assert live.fetch_guide("3cat", now=start) == []
    assert live.fetch_guide("ard", now=start) == []


def test_background_refresh_fetches_when_due_and_questions_never_wait(tmp_path):
    from datetime import datetime, timedelta, timezone
    from data.psm.live import Guide

    calls = []

    def fetch(source, now):
        calls.append((source, now))
        return [{"title": f"{source} {len(calls)}"}]

    guide = Guide(cache_dir=tmp_path, refresh=timedelta(hours=6), retry=timedelta(minutes=10), fetch=fetch)
    t0 = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)

    # the first round fetches both guides and waits until they are 6 hours old
    wait = guide.refresh_all(["ard", "3cat"], now=t0)
    assert [source for source, _ in calls] == ["ard", "3cat"]
    assert wait == timedelta(hours=6).total_seconds()

    # nothing is due an hour later
    guide.refresh_all(["ard", "3cat"], now=t0 + timedelta(hours=1))
    assert len(calls) == 2

    # while the thread runs, a question gets the cached guide even when it is old
    guide.thread = type("Alive", (), {"is_alive": lambda self: True})()
    assert guide.records("ard", now=t0 + timedelta(hours=9))[0]["title"] == "ard 1"
    assert len(calls) == 2

    # the next round after 6 hours fetches again
    guide.refresh_all(["ard", "3cat"], now=t0 + timedelta(hours=6))
    assert len(calls) == 4


def test_background_refresh_retries_a_failed_guide_sooner(tmp_path):
    from datetime import datetime, timedelta, timezone
    from data.psm.live import Guide

    results = {"ard": [[], [{"title": "ok"}]]}
    guide = Guide(cache_dir=tmp_path, refresh=timedelta(hours=6), retry=timedelta(minutes=10),
                  fetch=lambda source, now: results[source].pop(0))
    t0 = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)

    wait = guide.refresh_all(["ard"], now=t0)
    assert wait == timedelta(minutes=10).total_seconds()
    guide.refresh_all(["ard"], now=t0 + timedelta(minutes=10))
    assert guide.records("ard", now=t0 + timedelta(minutes=11))[0]["title"] == "ok"


def test_date_only_3cat_episode_title_uses_verified_url_hint():
    movie = {"source": "3cat", "title": "06/03/1984",
             "programme_url": "https://www.3cat.cat/3cat/angel-casas-show-06031984/video/5739300/"}
    assert normalize.programme_display_title(movie) == "Angel Casas Show (name from link) — 06/03/1984"
    assert movie["title"] == "06/03/1984"
    assert normalize.programme_display_title(dict(movie, programme_url="https://www.3cat.cat/3cat/06031984/video/1/")) == "Programme name unavailable — 06/03/1984"
    assert normalize.programme_display_title(dict(movie, programme_url="https://example.com/3cat/fake-06031984/video/1/")) == "Programme name unavailable — 06/03/1984"
    assert normalize.programme_display_title(dict(movie, source="ard")) == "06/03/1984"
    assert normalize.programme_display_title(dict(movie, title="Dream Scenario")) == "Dream Scenario"


def test_3cat_missing_xml_response_explains_failure(monkeypatch):
    from data.psm import fetch
    import pytest

    monkeypatch.setattr(fetch, "get", lambda *_args, **_kwargs: None)
    with pytest.raises(RuntimeError, match="catalogue is incomplete"):
        fetch.xml("https://dvbi-api.3cat.cat/group_info/contents", {"groupId": "example"})


def test_fresh_build_preserves_existing_catalogue_when_fetch_fails(monkeypatch):
    import sys
    import pytest
    from qdrant_client import QdrantClient, models
    from data.psm import build_database, database

    client = QdrantClient(":memory:")
    client.create_collection(database.CONFIG["collection"], vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
    client.upsert(database.CONFIG["collection"], [models.PointStruct(id=1, vector=[1, 0], payload={"source": "ard", "id": "old"})])
    monkeypatch.setattr(build_database, "connect", lambda: client)
    monkeypatch.setattr(sys, "argv", ["build_database", "--fresh"])
    def fail(*args, **kwargs):
        raise RuntimeError("upstream unavailable")
    monkeypatch.setattr(build_database, "records", fail)
    with pytest.raises(RuntimeError, match="upstream unavailable"):
        build_database.main()
    assert [point.payload["id"] for point in database.read(client)] == ["old"]


def test_3cat_skips_unavailable_group_and_continues(monkeypatch):
    from xml.etree import ElementTree as ET
    from data.psm import fetch

    groups = ET.fromstring('''<root><GroupInformation groupId="category"><MemberOf crid="root"/></GroupInformation></root>''')
    page = ET.fromstring('''<root><GroupInformation groupId="bad"><MemberOf crid="category"/></GroupInformation><GroupInformation groupId="good"><MemberOf crid="category"/></GroupInformation></root>''')
    monkeypatch.setattr(fetch, 'xml', lambda url, params: groups if url.endswith('/categories') else page)
    def group(config, group_id, seen, known):
        if group_id == 'bad':
            raise fetch.CatalogueUnavailable('timeout')
        yield 'programme', {'Title': 'A programme'}
    monkeypatch.setattr(fetch, 'group_3cat', group)
    skipped = []
    result = list(fetch.fetch_3cat(fetch.PSM['3cat'], set(), skipped_groups=skipped))
    assert [item[0] for item in result] == ['programme']
    assert skipped == ['bad']


def test_incomplete_fresh_build_keeps_existing_records(monkeypatch, tmp_path):
    import sys
    import numpy as np
    from qdrant_client import QdrantClient, models
    from data.psm import build_database, database

    client = QdrantClient(':memory:')
    client.create_collection(database.CONFIG['collection'], vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
    client.upsert(database.CONFIG['collection'], [models.PointStruct(id=1, vector=[1, 0], payload={'source': '3cat', 'id': 'old', 'title': 'Old'})])
    monkeypatch.setattr(build_database, 'connect', lambda: client)
    monkeypatch.setattr(client, 'close', lambda: None)
    monkeypatch.setattr(build_database, 'project_path', lambda path: tmp_path / path)
    monkeypatch.setattr(build_database, 'embed', lambda rows: np.asarray([[0, 1] for _ in rows], dtype=np.float32))
    monkeypatch.setattr(sys, 'argv', ['build_database', '--fresh'])
    def records(source, limit, known, skipped_groups=None):
        if source == '3cat':
            skipped_groups.append('bad')
            return ['old', 'new'], [{'source': '3cat', 'id': 'old', 'title': 'Old'}, {'source': '3cat', 'id': 'new', 'title': 'New'}]
        return [], []
    monkeypatch.setattr(build_database, 'records', records)
    build_database.main()
    assert {p.payload['id'] for p in database.read(client)} == {'old', 'new'}
    assert len(database.read(client)) == 2


def test_ard_skips_failed_category_and_continues(monkeypatch):
    from data.psm import fetch
    class Response:
        def __init__(self, data): self.data = data
        def json(self): return self.data
    root = fetch.PSM['ard']['url']
    bad = 'https://api.ardmediathek.de/bad'
    good = 'https://api.ardmediathek.de/good'
    item = 'https://api.ardmediathek.de/item/123'
    teaser = lambda url: {'links': {'target': {'href': url}}}
    pages = {root: {'widgets': [{'teasers': [teaser(bad), teaser(good)]}]},
             good: {'widgets': [{'teasers': [teaser(item)]}]}}
    monkeypatch.setattr(fetch, 'get', lambda url, *args, **kwargs: Response(pages[url]) if url in pages else None)
    monkeypatch.setattr(fetch, 'item_ard', lambda url: {'id': '123', 'title': 'Programme'})
    skipped = []
    results = list(fetch.fetch_ard(fetch.PSM['ard'], set(), skipped_groups=skipped))
    assert [item_id for item_id, _ in results] == ['123']
    assert len(skipped) == 1 and bad in skipped[0]


def test_ard_skipped_pagination_is_reported(monkeypatch):
    from data.psm import fetch
    monkeypatch.setattr(fetch, 'get', lambda *args, **kwargs: None)
    skipped = []
    widget = {'teasers': [{'title': 'first'}], 'pagination': {'pageSize': 1, 'totalElements': 2},
              'links': {'self': {'href': 'https://api.ardmediathek.de/list'}}}
    assert list(fetch.widget_teasers(widget, skipped)) == [{'title': 'first'}]
    assert len(skipped) == 1 and 'page 1' in skipped[0]


def test_source_update_and_fresh_preserve_other_broadcasters(monkeypatch, tmp_path):
    import sys
    import numpy as np
    from qdrant_client import QdrantClient, models
    from data.psm import build_database, database

    client = QdrantClient(':memory:')
    client.create_collection(database.CONFIG['collection'], vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE))
    client.upsert(database.CONFIG['collection'], [
        models.PointStruct(id=1, vector=[1, 0], payload={'source': '3cat', 'id': 'old', 'title': 'Old'}),
        models.PointStruct(id=2, vector=[1, 0], payload={'source': 'ard', 'id': 'keep', 'title': 'Keep'}),
    ])
    monkeypatch.setattr(build_database, 'connect', lambda: client)
    monkeypatch.setattr(client, 'close', lambda: None)
    monkeypatch.setattr(build_database, 'project_path', lambda path: tmp_path / path)
    monkeypatch.setattr(build_database, 'embed', lambda rows: np.asarray([[0, 1] for _ in rows], dtype=np.float32))
    def records(source, limit, known, skipped_groups=None):
        assert source == '3cat'
        return ['new'], [{'source': '3cat', 'id': 'new', 'title': 'New'}]
    monkeypatch.setattr(build_database, 'records', records)
    monkeypatch.setattr(sys, 'argv', ['build_database', '--source', '3cat', '--unlimited'])
    build_database.main()
    assert {(p.payload['source'], p.payload['id']) for p in database.read(client)} == {('3cat', 'new'), ('ard', 'keep')}
    monkeypatch.setattr(sys, 'argv', ['build_database', '--source', '3cat', '--fresh', '--unlimited'])
    build_database.main()
    assert {(p.payload['source'], p.payload['id']) for p in database.read(client)} == {('3cat', 'new'), ('ard', 'keep')}
