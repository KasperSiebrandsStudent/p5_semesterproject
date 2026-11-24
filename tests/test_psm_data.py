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


def test_3cat_uses_explicit_media_season_without_title_code():
    raw = dict(RAW_3CAT, Title=["Example"], media={"informacio": {
        "temporada": {"idName": "PUTEMP_3", "id": 50954}, "capitol": "2",
    }})
    record = clean(map_record(raw, PSM["3cat"]["fields"]))
    assert (record["season_number"], record["episode_number"]) == (3, 2)


def test_map_ard():
    record = clean(map_record(RAW_ARD, PSM["ard"]["fields"]))
    assert record["title"] == "Dream Scenario"
    assert record["description"] == "Spielfilm 2023 Paul (Nicolas Cage) & Familie."
    assert record["duration"] == 5639
    assert record["genres"] == ["Filme"]
    assert record["audio_languages"] == ["de", "en"]
    assert record["subtitle_languages"] == ["de"]
    assert record["age_rating"] == "FSK12"
    assert record["programme_url"] is None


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
    PSM["ard"]["fields"]["not_a_field"] = "director"
    try:
        check("ard")
        assert False, "a field outside config/fields.yaml was accepted"
    except ValueError as error:
        assert "not_a_field" in str(error)
    finally:
        del PSM["ard"]["fields"]["not_a_field"]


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
        monkeypatch.setitem(fetch.FETCHERS, "zdf", lambda config, known: iter([]))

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
    assert results[0][1]['web_url'] == 'https://www.ardmediathek.de/video/123'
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


def test_zdf_dvbi_schedule_maps_programmes_and_audio(monkeypatch):
    from datetime import datetime, timezone
    from data.psm import live

    class Response:
        content = b"""<TVAMain xmlns="urn:tva:metadata:2024"><ProgramDescription>
          <ProgramInformationTable><ProgramInformation programId="crid://zdf.de/1">
          <BasicDescription><Title>Test programme</Title><Synopsis>Story</Synopsis><SeasonNumber>2</SeasonNumber><EpisodeNumber>7</EpisodeNumber><ParentalGuidance><MinimumAge>12</MinimumAge></ParentalGuidance></BasicDescription>
          </ProgramInformation></ProgramInformationTable><ProgramLocationTable><Schedule>
          <ScheduleEvent><Program crid="crid://zdf.de/1"/><InstanceDescription><AVAttributes>
          <AudioAttributes><AudioLanguage>de</AudioLanguage></AudioAttributes><SubtitleLanguage>de</SubtitleLanguage></AVAttributes></InstanceDescription>
          <PublishedStartTime>2026-11-24T20:15:00Z</PublishedStartTime><PublishedDuration>PT45M</PublishedDuration>
          </ScheduleEvent></Schedule></ProgramLocationTable></ProgramDescription></TVAMain>"""

    calls = []
    monkeypatch.setattr(live, "get", lambda url, params: calls.append((url, params)) or Response())
    start = datetime(2026, 11, 24, tzinfo=timezone.utc)
    records = live.dvbi_channel("zdf", "ZDF", "tag:zdf.de,2020:zdf", start, start)
    assert calls[0][1]["sid"] == "tag:zdf.de,2020:zdf"
    assert len(records) == 1
    assert (records[0]["source"], records[0]["title"], records[0]["duration"], records[0]["audio_languages"]) == (
        "zdf", "Test programme", 2700, ["de"])
    assert records[0]["subtitle_languages"] == ["de"]
    assert records[0]["age_rating"] == "12"
    assert (records[0]["season_number"], records[0]["episode_number"]) == (2, 7)
    assert records[0]["publication_region"] is None and records[0]["content_type"] is None


def test_zdf_catalogue_pagination_joins_on_demand_and_deduplicates(monkeypatch):
    from data.psm import fetch

    base = 'https://int-dvbi.zdf.de/contentguide/groups/zdf/'
    category = 'crid://category'
    group = 'crid://group'
    next_url = base + 'contents?page=1'
    def document(body):
        return ('<TVAMain><ProgramDescription>' + body + '</ProgramDescription></TVAMain>').encode()
    def item(crid, title):
        return (f'<ProgramInformation programId="{crid}"><Title>{title}</Title></ProgramInformation>'
                f'<OnDemandProgram><Program crid="{crid}"/><PublishedDuration>PT30M</PublishedDuration>'
                '<InstanceDescription><AudioLanguage>de</AudioLanguage></InstanceDescription></OnDemandProgram>')
    responses = {
        base + 'categories': document(f'<GroupInformation groupId="{category}"><Title>News</Title><MemberOf crid="root"/></GroupInformation>'),
        base: document(f'<GroupInformation groupId="{group}"><MemberOf crid="{category}"/></GroupInformation>'),
        base + 'contents': document(item('crid://one', 'One') + '<ProgramInformation programId="crid://linear"><Title>Linear</Title></ProgramInformation>'
            + f'<GroupInformation><BasicDescription><RelatedMaterial><HowRelated href="urn:fvc:pagination:next"/><MediaUri>{next_url}</MediaUri></RelatedMaterial></BasicDescription></GroupInformation>'),
        next_url: document(item('crid://one', 'One') + item('crid://two', 'Two')),
    }
    class Response:
        def __init__(self, content): self.content = content
    monkeypatch.setattr(fetch, 'get', lambda url, params=None: Response(responses[url]))
    monkeypatch.setattr(fetch, 'zdf_detail', lambda config, crid, raw: raw)
    skipped = []
    records = list(fetch.fetch_zdf({'group_urls': [base]}, {'crid://one'}, skipped_groups=skipped))
    assert [row[0] for row in records] == ['crid://one', 'crid://two']
    assert records[0][1] is None
    assert records[1][1]['category'] == 'News'
    assert records[1][1]['AudioLanguage'] == 'de'
    assert not skipped


def test_zdf_pagination_failure_is_reported_as_incomplete(monkeypatch):
    from data.psm import fetch
    base = 'https://int-dvbi.zdf.de/contentguide/groups/zdf/'
    class Response:
        content = b'<TVAMain><ProgramDescription><GroupInformation groupId="c"><MemberOf crid="root"/></GroupInformation></ProgramDescription></TVAMain>'
    monkeypatch.setattr(fetch, 'get', lambda url, params=None: Response() if url.endswith('categories') else None)
    skipped = []
    assert list(fetch.fetch_zdf({'group_urls': [base]}, set(), skipped_groups=skipped)) == []
    assert skipped == ['ZDF c']


def test_zdf_detail_extracts_metadata_and_explicit_public_link(monkeypatch):
    from data.psm import fetch
    crid = "crid://zdf.de/test"
    detail = b'''<TVAMain><ProgramDescription><ProgramInformation programId="crid://zdf.de/test">
      <BasicDescription><ParentalGuidance><MinimumAge>12</MinimumAge></ParentalGuidance></BasicDescription>
      </ProgramInformation><OnDemandProgram><Program crid="crid://zdf.de/test"/>
      <ProgramURL contentType="application/vnd.dvb.ait+xml">https://int-dvbi.zdf.de/ait</ProgramURL>
      <AudioLanguage>de</AudioLanguage><SubtitleLanguage>de</SubtitleLanguage><PublishedDuration>PT45M</PublishedDuration>
      </OnDemandProgram></ProgramDescription></TVAMain>'''
    ait = b'''<ServiceDiscovery><Application><OtherApp>application/vnd.hbbtv.xhtml+xml</OtherApp>
      <URLBase>https://new-hbbtv.zdf.de/</URLBase><applicationLocation>video/tv</applicationLocation></Application>
      <Application><OtherApp>application/xhtml+xml</OtherApp><URLBase>https://www.zdf.de/</URLBase>
      <applicationLocation>video/series/example</applicationLocation></Application></ServiceDiscovery>'''
    class Response:
        def __init__(self, content): self.content, self.text = content, ''
    monkeypatch.setattr(fetch, 'get', lambda url, params=None: Response(detail if params else ait))
    raw = fetch.zdf_detail({'program_url': 'https://int-dvbi.zdf.de/contentguide/program/'}, crid, {})
    assert raw['web_url'] == 'https://www.zdf.de/video/series/example'
    assert raw['MinimumAge'] == '12' and raw['SubtitleLanguage'] == 'de'
    mapped = clean(map_record(dict(raw, programId=crid, Title='Example'), PSM['zdf']['fields']))
    assert mapped['programme_url'] == raw['web_url']
    assert mapped['audio_languages'] == ['de'] and mapped['subtitle_languages'] == ['de']
    assert mapped['duration'] == 2700
    assert publication_region('zdf', mapped) is None


def test_zdf_website_metadata_matches_identifier_and_resolves_media():
    import json
    from data.psm.fetch import zdf_web_metadata
    from models.query_builder import availability_status
    uid = '25996b37-92a0-4c96-a5be-b4a79bff74d1'
    crid = f'crid://zdf.de/metadata/broadcast_item/1/SCMS_{uid}/'
    url = 'https://www.zdf.de/video/show/example'
    media = {'nodes': [{'vodMediaType': 'DGS', 'geoLocation': 'NONE'},
                       {'vodMediaType': 'DEFAULT', 'geoLocation': 'DACH'}]}
    video = {'__typename': 'Video', 'id': uid, 'sharingUrl': url,
             'contentType': 'EPISODE', 'episodeInfo': {'seasonNumber': 3, 'episodeNumber': 7},
             'currentMedia': '$e5:props:children:0:props:video:currentMedia'}
    component = ['$', 'x', None, {'children': [['$', 'x', None, {'video': {'currentMedia': media}}]]}]
    payload = 'e5:' + json.dumps(component) + '\ne9:' + json.dumps(video) + '\n'
    html = '<script>self.__next_f.push(' + json.dumps([1, payload]) + ')</script>'
    raw = zdf_web_metadata(html, crid, url)
    assert raw['episodeInfo'] == {'seasonNumber': 3, 'episodeNumber': 7}
    assert raw['contentType'] == 'EPISODE' and raw['geoLocation'] == 'DACH'
    assert zdf_web_metadata(html, crid.replace(uid, '00000000-0000-0000-0000-000000000000'), url) == {}
    mapped = clean(map_record({'web_metadata': raw}, PSM['zdf']['fields']))
    mapped['publication_region'] = publication_region('zdf', mapped)
    assert (mapped['season_number'], mapped['episode_number'], mapped['publication_region']) == (3, 7, 'DACH')
    mapped['available_until'] = '2099-01-01T00:00:00Z'
    assert availability_status(mapped, 'AT') == 'available'
    assert availability_status(mapped, 'DK') == 'unavailable'


def test_zdf_movie_page_enriches_only_exact_match(monkeypatch):
    import json
    from types import SimpleNamespace
    from data.psm import fetch

    uid = '50695fe7-0719-45fd-847d-5cd17070dad5'
    crid = f'crid://zdf.de/metadata/broadcast_item/1/SCMS_{uid}/'
    url = 'https://www.zdf.de/video/filme/example/movie'
    movie = {
        'collectionType': 'MOVIE',
        'heroVideo': {'__typename': 'Video', 'id': uid, 'tracking': {
            'piano': {'click': {'target_url': url}},
        }, 'streamingOptions': {'fskMetaCollection': {'title': 'FSK 6'}}},
        'video': {'currentMedia': {'nodes': [
            {'vodMediaType': 'DEFAULT', 'geoLocation': 'DACH'},
        ]}},
        'longInfoText': {'items': [{'paragraph': [
            {'style': 'h2', 'text': 'Darsteller'},
            {'text': '<ul><li>Lead - Ada &amp; Co</li><li>und andere - </li></ul>'},
            {'style': 'h2', 'text': 'Stab'},
            {'text': '<ul><li>Regie - Bea Director</li><li>Autor - Other Name</li></ul>'},
        ]}]},
    }
    payload = '1:' + json.dumps({'collection': movie}) + '\n'
    html = '<script>self.__next_f.push(' + json.dumps([1, payload]) + ')</script>'
    assert fetch.zdf_web_metadata(html, crid, url + '-other') == {}
    assert fetch.zdf_web_metadata(html, crid.replace(uid, '0' * 36), url) == {}

    detail = f'<root><ProgramInformation programId="{crid}"/><OnDemandProgram><Program crid="{crid}"/></OnDemandProgram></root>'
    monkeypatch.setattr(fetch, 'get', lambda url, params=None: SimpleNamespace(
        content=detail.encode(), text=html))
    raw = fetch.zdf_detail({'program_url': 'https://int-dvbi.zdf.de/program'}, crid, {'web_url': url})
    record = clean(map_record(raw, PSM['zdf']['fields']))
    assert record['content_type'] == 'MOVIE'
    assert record['cast'] == ['Ada & Co']
    assert record['director'] == ['Bea Director']
    assert record['age_rating'] == 'FSK 6'
    assert publication_region('zdf', record) == 'DACH'


def test_3cat_content_type_is_preserved_as_broadcaster_code():
    raw = dict(RAW_3CAT, media={**RAW_3CAT['media'],
                                'informacio': {**RAW_3CAT['media']['informacio'], 'tipus_contingut': 'PPD'}})
    assert map_record(raw, PSM['3cat']['fields'])['content_type'] == 'PPD'


def test_live_mappings_name_all_broadcasters():
    from config import load_yaml
    mappings = load_yaml('psm_live_mappings.yaml')['sources']
    assert set(mappings) == {'3cat', 'ard', 'zdf'}
    assert mappings['3cat']['audio_languages'] == mappings['zdf']['audio_languages']


def test_ard_live_subtitle_presence_does_not_guess_language(monkeypatch):
    from datetime import date
    from data.psm import live
    class Response:
        def json(self):
            return {'channels': [{'id': 'daserste', 'timeSlots': [[{
                'id': '1', 'title': 'Programme', 'broadcastedOn': '2026-11-24T20:00:00Z',
                'broadcastEnd': '2026-11-24T21:00:00Z', 'binaryFeatures': ['UT'],
            }]]}]}
    monkeypatch.setattr(live, 'get', lambda *args, **kwargs: Response())
    programme = live.ard_day('ard', date(2026, 11, 24))[0]
    assert programme['subtitles_available'] is True
    assert programme['subtitle_languages'] == []
    assert programme['publication_region'] is None


def test_3cat_and_zdf_live_use_shared_dvbi_fields(monkeypatch):
    from datetime import datetime, timezone
    from data.psm import live
    class Response:
        content = b'''<TVAMain><ProgramInformation programId="item"><Title>Example</Title>
        <MinimumAge>12</MinimumAge></ProgramInformation><ScheduleEvent><Program crid="item"/>
        <AudioLanguage>de</AudioLanguage><SubtitleAttributes><SubtitleLanguage>de</SubtitleLanguage>
        </SubtitleAttributes><PublishedStartTime>2026-11-24T20:00:00Z</PublishedStartTime>
        <PublishedDuration>PT30M</PublishedDuration></ScheduleEvent></TVAMain>'''
    monkeypatch.setattr(live, 'get', lambda *args, **kwargs: Response())
    start = datetime(2026, 11, 24, tzinfo=timezone.utc)
    for source in ('3cat', 'zdf'):
        programme = live.dvbi_channel(source, 'channel', 'sid', start, start)[0]
        assert programme['audio_languages'] == ['de']
        assert programme['subtitle_languages'] == ['de']
        assert programme['subtitles_available'] is True
        assert programme['age_rating'] == '12'


def test_3cat_channel_33_maps_now_next_metadata(monkeypatch):
    import json
    from data.psm import live
    event = {'codi_canal': 'c33', 'id_programa': '9', 'titol_programa': 'Example',
             'start_time': '2026-11-24T08:00:00Z', 'end_time': '2026-11-24T08:40:00Z',
             'sinopsi': 'A description', 'capitol': '9', 'codi_etic': 'TP', 'subtitulat_catala': 'yes'}
    page = {'props': {'pageProps': {'layout': {'ara_fem': event}}}}
    class Response:
        text = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(page) + '</script>'
    monkeypatch.setattr(live, 'get', lambda *args, **kwargs: Response())
    record = live.page_now_next('3cat', '33', 'c33')[0]
    assert record['description'] == 'A description' and record['episode_number'] == 9
    assert record['duration'] == 2400 and record['age_rating'] == 'TP'
    assert record['subtitle_languages'] == ['ca'] and record['subtitles_available'] is True
    assert record['publication_region'] is None


def test_mapping_tables_use_the_same_field_order_and_null_means_unmapped():
    from config import load_yaml
    from data.psm.mapping import map_record
    on_demand = load_yaml('psm_ondemand_mappings.yaml')['sources']
    live = load_yaml('psm_live_mappings.yaml')
    expected = list(on_demand['3cat'])
    assert expected[:2] == ['title', 'id']
    assert set(expected) == set(load_yaml('fields.yaml')['fields'])
    for mapping in [*on_demand.values(), *live['sources'].values(), *live['now_next'].values()]:
        assert list(mapping) == expected
    assert map_record({'title': 'Example'}, {'title': 'title', 'content_type': None}) == {'title': 'Example'}


def test_new_database_timestamp_is_preserved_across_replacement():
    import numpy as np
    from qdrant_client import QdrantClient
    from data.psm import database
    client = QdrantClient(':memory:')
    record = {'id': '1', 'source': 'zdf', 'title': 'Programme'}
    database.update(client, [record], np.ones((1, 4)), [])
    first = database.read(client)[0]
    timestamp = first.payload['added_to_db']
    assert timestamp and timestamp.endswith('+00:00')
    database.update(client, [dict(record, title='Updated')], np.ones((1, 4)), [first.id])
    replacement = database.read(client)[0]
    assert replacement.payload['added_to_db'] == timestamp
    client.delete_payload(database.CONFIG['collection'], ['added_to_db'], points=[replacement.id])
    database.update(client, [record], np.ones((1, 4)), [replacement.id])
    assert database.read(client)[0].payload['added_to_db'] is None
    client.close()


def test_records_capture_source_values_and_observation_time(monkeypatch):
    from data.psm import mapping
    raw = dict(RAW_3CAT, StartOfAvailability='2026-01-01T00:00:00Z')
    monkeypatch.setattr(mapping, 'fetch', lambda *args, **kwargs: iter([('a', raw)]))
    _, rows = mapping.records('3cat')
    record = rows[0]
    assert record['available_from'] == '2026-01-01T00:00:00Z'
    assert record['source_values']['title'] == RAW_3CAT['Title']
    assert record['source_values']['available_from'] == raw['StartOfAvailability']
    assert record['observed_at'].endswith('+00:00') and record['generated_text'] is False


def test_stored_credits_and_keywords_reach_both_search_paths(monkeypatch):
    import numpy as np
    from qdrant_client import QdrantClient
    from data.psm import database
    from eval import sources
    from retrieval.bm25_core import BM25
    from retrieval.dense import movie_text
    client = QdrantClient(':memory:')
    monkeypatch.setattr(database, 'connect', lambda: client)
    monkeypatch.setattr(client, 'close', lambda: None)
    programme = {'id': '1', 'source': 'ard', 'title': 'Example', 'genres': [],
                 'cast': ['Ada Actor'], 'director': ['Bea Director'], 'keywords': ['harbour'],
                 'content_type': 'episode'}
    database.update(client, [programme], np.ones((1, 4)), [])
    rows = sources.load_source('ARD')
    assert rows[0]['castList'] == ['Ada Actor']
    index = BM25(rows)
    for term in ('Ada', 'Bea', 'harbour', 'episode'):
        assert index.search(term)[0][1]['title'] == 'Example'
        assert term.casefold() in movie_text(rows[0]).casefold()


def test_ebucoreplus_includes_both_availability_boundaries():
    from data.psm.ebucoreplus import editorial_object
    result = editorial_object({'title': 'Example', 'available_from': '2026-11-24T00:00:00Z',
                               'available_until': '2026-12-24T00:00:00Z'})
    event = result['ec:hasPublicationHistory']['ec:hasPublicationEvent']
    assert event['time:hasBeginning']['time:inXSDDateTimeStamp'].startswith('2026-11-24')
    assert event['time:hasEnd']['time:inXSDDateTimeStamp'].startswith('2026-12-24')


def test_ard_and_3cat_source_labels_are_searchable_keywords():
    from retrieval.bm25_core import BM25
    from retrieval.dense import movie_text
    cat = dict(RAW_3CAT, media={**RAW_3CAT['media'], 'informacio': {
        **RAW_3CAT['media']['informacio'], 'tematica': {'text': 'Entreteniment', 'id': '50588'}}})
    ard = dict(RAW_ARD, show={'title': 'Mordach Blutiger Schnee'})
    rows = [clean(map_record(cat, PSM['3cat']['fields'])), clean(map_record(ard, PSM['ard']['fields']))]
    assert rows[0]['keywords'] == ['Entreteniment']
    assert rows[1]['keywords'] == ['Mordach Blutiger Schnee']
    index = BM25(rows)
    for word, row in [('Entreteniment', rows[0]), ('Mordach', rows[1])]:
        assert any(hit is row for _, hit in index.search(word, limit=2))
        assert word in movie_text(row)


def test_ard_broadcast_date_is_not_assumed_to_be_availability_start():
    raw = dict(RAW_ARD, broadcastedOn='2026-11-21T19:15:00Z')
    raw['mediaCollection'] = {'embedded': {**RAW_ARD['mediaCollection']['embedded'], 'meta': {
        **RAW_ARD['mediaCollection']['embedded']['meta'], 'broadcastedOnDateTime': '2026-11-20T04:30:00Z'}}}
    record = mark_missing(clean(map_record(raw, PSM['ard']['fields'])))
    assert record['available_from'] is None
    assert 'available_from' in record['metadata_missing']
