from models.query_builder import load_template
from models.tool import SEARCH_TOOL


def test_search_tool_metadata_schema_comes_from_template():
    properties = SEARCH_TOOL["function"]["parameters"]["properties"]
    template = load_template()

    assert properties["query"]["type"] == "string"
    assert set(properties) - {"query"} == set(template)
    assert properties["releaseDate"]["type"] == "integer"
    assert properties["releaseDate"]["minimum"] == 1000
    assert properties["releaseDate"]["maximum"] == 9999
    assert "4-digit year, e.g. 2010" in properties["releaseDate"]["description"]
    assert properties["rating"]["type"] == "number"
    assert properties["rating"]["minimum"] == 0.5
    assert properties["rating"]["maximum"] == 5.0
    assert "numeric value from 0.5 to 5.0, e.g. 3.5" in properties["rating"]["description"]


def test_search_tool_description_explains_metadata_usage():
    description = SEARCH_TOOL["function"]["description"]

    assert "title" in description
    assert "releaseDate" in description
    assert "only fields provided in this schema" in description
    assert "optional metadata fields" in description
    assert "omitted unless the user explicitly specifies" in description


def test_search_query_description_explains_field_scope():
    description = SEARCH_TOOL["function"]["parameters"]["properties"]["query"]["description"]

    assert "one BM25 query" in description
    assert "across all indexed text fields" in description
    assert "not a value copied into each field" in description
