"""
Offline tests for the broadcaster data in data/psm (no network).

The raw records are small hand-written copies of what fetch_3cat and
fetch_ard return, and the field paths are the real ones in config/psm.yaml.

Run from the repo root:
    python -m pytest -q tests/test_psm_data.py
"""

from data.psm import normalize
from data.psm.fetch import PSM
from data.psm.mapping import clean, map_record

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


def test_map_3cat():
    record = clean(map_record(RAW_3CAT, PSM["3cat"]["fields"]))
    assert record["id"] == "crid://crid.3cat.cat/id/asset/6004201-1-8205"
    assert record["title"] == "T1xC1 - Operacio sortida"
    assert record["description"] == "El Ricard i el Roger son pare i fill."
    assert record["duration"] == 28 * 60 + 12
    assert record["genres"] == ["series"]
    assert record["audio_languages"] == ["ca"]
    assert record["subtitle_languages"] == ["ca"]
    assert record["age_rating"] == "CE_TP"
    assert record["programme_url"].startswith("https://www.3cat.cat/")
    assert record["available_until"] == "2099-01-01T00:00:00Z"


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
    monkeypatch.setattr(sys, "argv", ["build_database", "--unlimited", "--live-limit", "0"])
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
    catalogue("B", "C")
    embedded.clear()
    build_database.main()

    assert embedded == ["C"]
    ard = sources.load_source("ARD")
    assert [(p["uid"], p["title"]) for p in ard] == [("ARD:2", "B"), ("ARD:3", "C")]
    # the dense index of the chat is the vectors in the database, in the same order
    dense = np.load(tmp_path / "data/indexes/dense/ARD.npz")["embeddings"]
    assert dense.tolist() == [vectors["B"], vectors["C"]]


def test_live_data_channels_and_queries(monkeypatch):
    from data.psm import live
    from data.psm.live import (
        resolve_channel_3cat,
        resolve_channel_ard,
        is_live_query,
        parse_live_request,
        get_live_now,
        get_live_answer,
    )

    assert resolve_channel_3cat("1")["name"] == "TV3"
    assert resolve_channel_3cat("tv3")["name"] == "TV3"
    assert resolve_channel_ard("1")["name"] == "Das Erste"
    assert resolve_channel_ard("daserste")["name"] == "Das Erste"
    assert resolve_channel_ard("someone") is None

    assert is_live_query("what is on 3cat's channel 1 now?") is True
    assert is_live_query("what is playing on ARD right now?") is True
    assert is_live_query("what is live on sx3?") is True
    assert is_live_query("what's on ONE right now?") is True
    query = "i want to watch the live stuff on ard channel"
    assert is_live_query(query) is True
    assert parse_live_request(query) == ("ard", "Das Erste")
    assert is_live_query("find a crime film with Tom Cruise") is False

    def sample(channel, **kwargs):
        return [{"title": "Verified programme", "description": "Live API result", "channel": channel, "source": "3cat", "running_state": "now"}]

    monkeypatch.setattr(live, "extract_3cat_channel_schedule", sample)
    monkeypatch.setattr(live, "extract_ard_channel_schedule", sample)
    res_3cat = get_live_now(broadcaster="3cat", channel="1")
    assert len(res_3cat) == 1
    assert res_3cat[0]["channel"] == "TV3"
    assert "title" in res_3cat[0]

    answer = get_live_answer("what is on 3cat's channel 1 now?")
    assert "TV3" in answer and "on air" in answer

    answer_sx3 = get_live_answer("what is live on sx3?")
    assert "SX3" in answer_sx3 and "on air" in answer_sx3


def test_get_graceful_on_http_500(monkeypatch):
    from data.psm import fetch

    class DummyResponse:
        status_code = 500
        url = "https://api.ardmediathek.de/test"

    monkeypatch.setattr(fetch.SESSION, "get", lambda *args, **kwargs: DummyResponse())
    # Should not raise requests.exceptions.HTTPError, but return None gracefully
    result = fetch.get("https://api.ardmediathek.de/test")
    assert result is None


def test_live_extraction_returns_no_fabricated_data_when_api_unavailable(monkeypatch):
    from data.psm import live

    monkeypatch.setattr(live, "get", lambda *args, **kwargs: None)
    assert live.extract_3cat_channel_schedule("1") == []
    assert live.extract_ard_channel_schedule("1") == []
    assert live.extract_all_live(limit_per_channel=10) == []


def test_ard_live_schedule_uses_now_next_feed(monkeypatch):
    from data.psm import live

    class Response:
        def json(self):
            return {"channels": {"channel-id": {
                "mediathekName": "daserste",
                "events": [{
                    "id": "event-1",
                    "runningState": "now",
                    "title": {"short": "Current show"},
                    "synopsis": "Current description",
                    "startDate": "2026-11-17T11:15:00+01:00",
                    "endDate": "2026-11-17T12:00:00+01:00",
                }],
            }}}

    monkeypatch.setattr(live, "get", lambda *args, **kwargs: Response())
    items = live.extract_ard_channel_schedule("1", limit=1)
    assert len(items) == 1
    assert items[0]["title"] == "Current show"
    assert items[0]["duration"] is None
    assert items[0]["end_time"] == "2026-11-17T12:00:00+01:00"
    assert items[0]["id"] == "event-1"
    assert items[0]["uid"] == "ard:live:daserste:now"
    assert "duration" in items[0]["metadata_missing"]
