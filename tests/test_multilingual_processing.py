from models.query_builder import load_template, matches, parse_limit


def test_language_filters_use_exact_canonical_codes():
    template = load_template()
    assert matches({"audio_languages": ["da", "en"]}, template["audio_language"], "DA")
    assert not matches({"subtitle_languages": ["de"]}, template["subtitle_language"], "da")
    assert not matches({"audio_languages": ["dan"]}, template["audio_language"], "da")


def test_numeric_filters_require_canonical_operators():
    assert parse_limit("<3,5") == ("<", 3.5)
    assert parse_limit(">=3.5") == (">=", 3.5)
    assert parse_limit("<=3") == ("<=", 3.0)
    assert parse_limit("mindre end 3") == (None, None)
    assert parse_limit("less than 3") == (None, None)
