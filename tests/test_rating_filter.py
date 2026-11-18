"""
Regression test: a rating limit in the query must become a database filter.

Bug: "I want to watch a movie about nature with rating above 3" was searched
as the BM25 text "nature rating above 3" with no filters, so movies rated 3
or lower could come back.

Expected: text query "nature" and the filter rating > 3 on the dataset's
rating field (0.5 to 5), enforced by matches()/run_query(), not by the LLM.

Run from the repo root (no cluster needed, the router model is not called):
    python -m tests.test_rating_filter
"""

from models.decision import DecisionModel, _clean
from models.query_builder import load_template, matches, run_query
from models.tool import SEARCH_DB

QUERY = "I want to watch a movie about nature with rating above 3"

# ratings at, below and just above the limit, plus a movie with no rating
MOVIES = [
    {"title": "Nature Low", "rating": "2.5"},
    {"title": "Nature Exactly Three", "rating": "3"},
    {"title": "Nature Three Point Zero", "rating": "3.0"},
    {"title": "Nature Just Above", "rating": "3.0001"},
    {"title": "Nature High", "rating": "4.2"},
    {"title": "Nature No Rating", "rating": ""},
]
EXPECTED_TITLES = {"Nature Just Above", "Nature High"}


class FakeIndex:
    """Stands in for a BM25 index: every movie matches the text equally."""

    def __init__(self, movies):
        self.movies = movies

    def search(self, text, limit=5):
        return [(1.0, movie) for movie in self.movies][:limit]


def make_router(model_output):
    """A DecisionModel that returns a fixed model output instead of calling Ollama."""
    router = DecisionModel.__new__(DecisionModel)
    router.template = load_template()
    router._generate = lambda query: model_output
    return router


def test_route_moves_rating_to_filter():
    # the bug: the model puts the whole request in query and fills no rating
    router = make_router("call:search_db{query:<escape>nature rating above 3<escape>}")
    route = router.route(QUERY)
    assert route["tool"] == SEARCH_DB
    assert route["query"] == "nature", route
    assert route["filters"] == {"rating": ">3"}, route


def test_route_turns_broadcaster_mention_into_source_constraint():
    router = make_router("call:search_db{query:<escape>3cat standup comedy<escape>}")
    route = router.route("okay, i want to watch 3cat standup comedy, where?")

    assert route["tool"] == SEARCH_DB
    assert route["filters"]["source"] == "3cat"


def test_source_constraint_is_not_used_as_a_programme_row_filter(monkeypatch):
    from retrieval.bm25 import BM25Search

    router = make_router("")
    search = BM25Search.__new__(BM25Search)
    search.indexes = {"3CAT": object(), "ARD": object()}
    search.dense = False
    called = []

    def run_query(index, filled, limit):
        called.append((index, filled))
        return []

    monkeypatch.setattr("retrieval.bm25.run_query", run_query)
    filled = router.build_filled("standup comedy", {"source": "3cat"})
    search.search(filled, source_constraints="3cat")

    assert [index for index, _ in called] == [search.indexes["3CAT"]]
    assert all(spec.get("mode") != "source" for _, pairs in called for spec, _ in pairs)


def test_route_rating_when_model_picks_llm_answer():
    # the movie-word override searches anyway and must still keep the filter
    router = make_router("call:llm_answer{}")
    route = router.route(QUERY)
    assert route["query"] == "nature", route
    assert route["filters"] == {"rating": ">3"}, route


def test_route_overrides_model_rating_without_operator():
    # "3" alone would mean at least 3; the user asked for above 3
    router = make_router("call:search_db{query:<escape>nature<escape>, rating:<escape>3<escape>}")
    route = router.route(QUERY)
    assert route["filters"] == {"rating": ">3"}, route


def test_matches_rating_is_numeric_and_strict():
    spec = load_template()["rating"]
    assert spec.get("field") == "rating"
    kept = {movie["title"] for movie in MOVIES if matches(movie, spec, ">3")}
    assert kept == EXPECTED_TITLES, kept


def test_bare_rating_is_still_a_minimum():
    spec = load_template()["rating"]
    kept = {movie["title"] for movie in MOVIES if matches(movie, spec, "3")}
    assert kept == {"Nature Exactly Three", "Nature Three Point Zero"} | EXPECTED_TITLES, kept


def test_search_excludes_ratings_at_or_below_three():
    router = make_router("call:search_db{query:<escape>nature rating above 3<escape>}")
    route = router.route(QUERY)
    filled = router.build_filled(route["query"], route["filters"])

    hits = run_query(FakeIndex(MOVIES), filled, limit=len(MOVIES))
    titles = {movie["title"] for _, movie in hits}

    assert titles == EXPECTED_TITLES, titles
    assert all(float(movie["rating"]) > 3 for _, movie in hits)


def test_route_moves_multiword_actor_to_cast_filter():
    router = make_router("call:search_db{query:<escape>Tom Hanks<escape>}")
    route = router.route("Find movies with Tom Hanks")

    assert route["query"] == "", route
    assert route["filters"] == {"cast": "Tom Hanks"}, route


def test_query_cleanup_is_language_agnostic():
    assert _clean("Jeg vil gerne se en film om natur") == "jeg vil gerne se en film om natur"


def test_build_filled_searches_keywords_and_description():
    # keywords and description are searched (mode "search"), not used as
    # exact-text filters, so a plot in another language than the catalogue
    # does not remove every programme.
    router = make_router("")
    filled = router.build_filled(
        "nature documentary",
        {"keywords": "wildlife", "description": "animals in the arctic"},
    )

    assert len(filled) == 1
    assert filled[0][0].get("mode") == "search"
    assert filled[0][1] == "nature documentary wildlife animals in the arctic"


def test_search_plan_fields_are_structured_separately():
    from orchestrator.printing import split_search

    router = make_router("")
    filled = router.build_filled(
        "nature documentary",
        {
            "cast": "David Attenborough",
            "genres": "documentary",
            "keywords": "nature",
        },
    )
    text, filters = split_search(filled)

    # keywords is searched, so it joins the text instead of the filters
    assert text == "nature documentary nature"
    assert {
        spec.tag: value
        for spec, value in filters
    } == {
        "cast": "David Attenborough",
        "genres": "documentary",
    }


def test_route_rejects_unrelated_tool_arguments():
    router = make_router(
        "call:search_db{keywords:<escape>movies with Tom Hanks<escape>, "
        "query:<escape>who are you?<escape>}"
    )
    route = router.route("I would like to watch a movie called 101 dalmatians")

    assert route["tool"] == SEARCH_DB
    assert route["query"] == ""
    assert route["filters"] == {"title": "101 dalmatians"}


def test_route_keeps_multiple_actors_out_of_keywords():
    router = make_router(
        "call:search_db{keywords:<escape>tom hanks leonardo dicaprio<escape>, "
        "query:<escape>movie tom hanks leonardo dicaprio<escape>}"
    )
    route = router.route("I would like to watch a movie with Tom Hanks and Leonardo DiCaprio")

    assert route["filters"]["cast"] == ["Tom Hanks", "Leonardo DiCaprio"], route
    assert "keywords" not in route["filters"], route


def test_short_title_or_actor_lookup_uses_database():
    router = make_router("")

    title_route = router.route("mission impossible")
    actor_route = router.route("tom cruise")

    assert title_route["tool"] == SEARCH_DB
    assert title_route["query"] == "mission impossible"
    assert actor_route["tool"] == SEARCH_DB
    assert actor_route["query"] == "tom cruise"


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} tests passed")


def test_live_question_is_routed_by_functiongemma_to_search():
    # No regex shortcut: the model's call decides, and live is a constraint.
    router = make_router(
        "call:search_db{source:<escape>ARD<escape>, live:<escape>now<escape>}"
    )
    route = router.route("what is on ARD right now?")

    assert route["tool"] == SEARCH_DB, route
    assert route["filters"]["live"] == "now"
    assert route["mode"] == "live"

    filled = router.build_filled(route["query"], route["filters"])
    assert any(spec.get("mode") == "live" for spec, _ in filled)


def test_live_filter_keeps_only_what_is_on_air():
    from datetime import datetime, timezone
    from models.query_builder import on_air

    now = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)
    on = {"live": True, "start_time": "2026-11-18T11:30:00Z", "end_time": "2026-11-18T12:15:00Z"}
    past = {"live": True, "start_time": "2026-11-17T11:30:00Z", "end_time": "2026-11-17T12:15:00Z"}
    later = {"live": True, "start_time": "2026-11-18T12:15:00Z", "end_time": "2026-11-18T13:00:00Z"}
    catalogue = {"start_time": "2026-11-18T11:30:00Z", "end_time": "2026-11-18T12:15:00Z"}

    assert on_air(on, "now", now)
    assert not on_air(past, "now", now)  # a stale record from an old build
    assert not on_air(later, "now", now)
    assert on_air(later, "next", now)
    assert not on_air(catalogue, "now", now)  # catalogue programmes are never live


def test_contains_filter_ignores_case():
    from models.query_builder import matches

    spec = {"mode": "contains", "field": "channel"}
    assert matches({"channel": "Das Erste"}, spec, "das erste")


def test_live_windows_for_tonight_tomorrow_and_a_clock_time():
    from datetime import datetime, timezone
    from models.query_builder import on_air

    now = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)  # 11:00 in Berlin
    evening = {"live": True, "start_time": "2026-11-18T19:00:00Z", "end_time": "2026-11-18T19:15:00Z"}
    morning = {"live": True, "start_time": "2026-11-18T09:30:00Z", "end_time": "2026-11-18T10:30:00Z"}
    next_day = {"live": True, "start_time": "2026-11-19T19:00:00Z", "end_time": "2026-11-19T20:00:00Z"}

    assert on_air(morning, "now", now) and not on_air(evening, "now", now)
    assert on_air(evening, "tonight", now) and not on_air(morning, "tonight", now)
    assert on_air(evening, "today", now) and on_air(morning, "today", now)
    assert not on_air(next_day, "today", now) and on_air(next_day, "tomorrow", now)
    assert on_air(evening, "20:00", now)  # 20:00 Berlin is 19:00 UTC
    assert on_air(evening, "8pm", now)
    assert not on_air(evening, "21:00", now)


def _guide_search(monkeypatch, filled):
    from data.psm import live
    from retrieval.bm25 import BM25Search
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc).replace(microsecond=0)
    iso = lambda moment: moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def show(channel, title, start, minutes, description=""):
        return {"title": title, "description": description, "channel": channel, "genres": ["Live TV"],
                "start_time": iso(now + timedelta(minutes=start)),
                "end_time": iso(now + timedelta(minutes=start + minutes)), "source": "ard", "live": True}

    guide = {
        "ard": [
            show("Das Erste", "Tagesschau", -10, 30, "Nachrichten"),
            show("tagesschau24", "Reportage", -5, 60, "Natur im Norden"),
            show("Das Erste", "Tatort", 20, 90, "Krimi"),
            show("Das Erste", "Tagesthemen", 110, 30, "Nachrichten"),
        ],
        "3cat": [show("TV3", "Telenoticies", -15, 60, "Noticies")],
    }
    monkeypatch.setattr(live.GUIDE, "records", lambda source, **kwargs: guide[source])
    search = object.__new__(BM25Search)
    search.indexes = {"3CAT": None, "ARD": None}
    return search.search(filled, limit_per_source=10)


def test_live_search_reads_the_guide_for_now_and_next(monkeypatch):
    router = make_router("")
    now = _guide_search(monkeypatch, router.build_filled("", {"live": "now"}))
    assert [m["title"] for _, m in now["ARD"]] == ["Tagesschau", "Reportage"]  # channel order
    assert [m["title"] for _, m in now["3CAT"]] == ["Telenoticies"]
    assert now["ARD"][0][1]["uid"].startswith("ARD:live-")

    following = _guide_search(monkeypatch, router.build_filled("", {"live": "next", "channel": "das erste"}))
    assert [m["title"] for _, m in following["ARD"]] == ["Tatort"]  # only the first one
    assert following["3CAT"] == []


def test_live_search_ranks_by_text_and_keeps_the_source(monkeypatch):
    router = make_router("")
    hits = _guide_search(monkeypatch, router.build_filled("natur", {"live": "now", "source": "ard"}))
    assert [m["title"] for _, m in hits["ARD"]] == ["Reportage", "Tagesschau"]  # the match first
    assert hits["3CAT"] == []


def test_live_clock_times_in_several_languages():
    from datetime import datetime, timezone
    from models.query_builder import live_window

    now = datetime(2026, 11, 18, 10, 0, tzinfo=timezone.utc)
    eight = live_window("20:00", now)
    for text in ("kl. 20.00", "kl 20", "klokken 20", "um 20 Uhr", "at 8pm", "20h", "a les 20h"):
        assert live_window(text, now) == eight, text


def test_live_search_text_ranks_but_keeps_everything_on_air(monkeypatch):
    router = make_router("")
    hits = _guide_search(monkeypatch, router.build_filled("something", {"live": "now", "source": "ard"}))
    assert [m["title"] for _, m in hits["ARD"]] == ["Tagesschau", "Reportage"]
