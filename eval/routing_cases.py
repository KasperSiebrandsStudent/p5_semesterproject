"""
Test requests for query understanding and routing on the PSM catalogue.

Each case has the request, the tool that should handle it, and the filters
the search should get. The search text is not checked, since several search
texts can be right. Used by eval/routing_eval.py and tests/test_psm_rules.py.
"""

CASES = [
    # direct answers
    {"query": "hi", "tool": "llm_answer"},
    {"query": "hej", "tool": "llm_answer"},
    {"query": "who are you?", "tool": "llm_answer"},
    {"query": "hvad kan du hjælpe mig med?", "tool": "llm_answer"},
    {"query": "thank you", "tool": "llm_answer"},
    {"query": "tak for hjælpen", "tool": "llm_answer"},

    # searches without constraints
    {"query": "find Gottesgarten", "tool": "search_db", "filters": {}},
    {"query": "a documentary about sunsets", "tool": "search_db", "filters": {}},
    {"query": "jeg vil gerne se en dokumentar om natur", "tool": "search_db", "filters": {}},
    {"query": "something in English about cooking", "tool": "search_db", "filters": {}},
    {"query": "en serie om politik", "tool": "search_db", "filters": {}},

    # source
    {"query": "find Albert Sàbat from 3Cat", "tool": "search_db", "filters": {"source": "3cat"}},
    {"query": "vis nyheder fra ARD", "tool": "search_db", "filters": {"source": "ard"}},

    # duration
    {"query": "a documentary about sunsets under an hour", "tool": "search_db",
     "filters": {"max_duration_minutes": "60"}},
    {"query": "noget om historie under en halv time", "tool": "search_db",
     "filters": {"max_duration_minutes": "30"}},
    {"query": "programmer på højst 20 minutter", "tool": "search_db",
     "filters": {"max_duration_minutes": "20"}},
    {"query": "a film about music, less than 2 hours", "tool": "search_db",
     "filters": {"max_duration_minutes": "120"}},

    # language
    {"query": "find programmes with German audio", "tool": "search_db",
     "filters": {"audio_language": "de"}},
    {"query": "en dokumentar med danske undertekster", "tool": "search_db",
     "filters": {"subtitle_language": "da"}},
    {"query": "a series with English subtitles", "tool": "search_db",
     "filters": {"subtitle_language": "en"}},

    # age
    {"query": "something for a 10-year-old about animals", "tool": "search_db",
     "filters": {"max_age_rating": "10"}},
    {"query": "en film til en 8-årig", "tool": "search_db",
     "filters": {"max_age_rating": "8"}},
    {"query": "find 3Cat programmes with an age rating no higher than 6", "tool": "search_db",
     "filters": {"source": "3cat", "max_age_rating": "6"}},
    {"query": "programmer med en aldersgrænse på højst 12 år", "tool": "search_db",
     "filters": {"max_age_rating": "12"}},

    # several constraints
    {"query": "vis programmer fra ARD med tysk tale under 30 minutter", "tool": "search_db",
     "filters": {"source": "ard", "audio_language": "de", "max_duration_minutes": "30"}},
    {"query": "a 3Cat documentary for a 12-year-old with Catalan audio", "tool": "search_db",
     "filters": {"source": "3cat", "max_age_rating": "12", "audio_language": "ca"}},
    {"query": "Find programmer fra 3Cat, som højst varer 20 minutter.", "tool": "search_db",
     "filters": {"source": "3cat", "max_duration_minutes": "20"}},
    {"query": "Find the programme Gottesgarten, but only if it lasts no longer than 30 minutes.", "tool": "search_db",
     "filters": {"max_duration_minutes": "30"}},
]

__all__ = ["CASES"]
