#!/usr/bin/env python3


import json

import pytest

from timeio.parser import (
    get_parser,
    CsvParser,
    TrueLog100Parser,
    JsonParser,
    CampbellCr6Parser,
    YdocMl417Parser,
    ChirpStackGenericParser,
    AbcParser,
    ParserContext,
    ParserResult,
)
from timeio.parser.csv_parser import DEFAULT_SETTINGS as CSV_DEFAULT_SETTINGS
from timeio.parser.json_parser import DEFAULT_SETTINGS as JSON_DEFAULT_SETTINGS


@pytest.mark.parametrize(
    "parser_type, expected_type, expected_attrs",
    [
        ("csv", CsvParser, {"settings": dict}),
        ("truelog100", TrueLog100Parser, {"settings": dict}),
        ("json", JsonParser, {"settings": dict, "normalize_kws": dict}),
        ("campbell_cr6", CampbellCr6Parser, {}),
        ("ydoc_ml417", YdocMl417Parser, {}),
        ("chirpstack_generic", ChirpStackGenericParser, {}),
    ],
)
def test__get_parser__type(parser_type, expected_type, expected_attrs):
    parser = get_parser(parser_type, {})
    assert isinstance(parser, AbcParser)
    assert isinstance(parser, expected_type)
    for attr_name, typ in expected_attrs.items():
        assert hasattr(parser, attr_name)
        attr = getattr(parser, attr_name)
        assert isinstance(attr, typ)


def test__get_parser__unknown_type():
    with pytest.raises(NotImplementedError, match="parser .* not known$"):
        get_parser("NonExistentType", {})


@pytest.mark.parametrize(
    "parser_type, settings, expected",
    [
        ("csv", {}, CSV_DEFAULT_SETTINGS),
        ("csv", None, CSV_DEFAULT_SETTINGS),
        ("csv", {"newkey": "spam"}, CSV_DEFAULT_SETTINGS | {"newkey": "spam"}),
        ("csv", {"header": "new"}, CSV_DEFAULT_SETTINGS | {"header": "new"}),
        (
            "csv",
            {"pandas_read_csv": {"newkey": "spam"}},
            CSV_DEFAULT_SETTINGS | {"newkey": "spam"},
        ),
        (
            "csv",
            {"pandas_read_csv": {"header": "new"}},
            CSV_DEFAULT_SETTINGS | {"header": "new"},
        ),
        (
            "csv",
            {"header": "b", "pandas_read_csv": {"header": "a"}},
            CSV_DEFAULT_SETTINGS | {"header": "a"},
        ),
        (
            "csv",
            {"header": "b", "pandas_read_csv": None},
            CSV_DEFAULT_SETTINGS | {"header": "b"},
        ),
        # JSON PARSER
        ("json", {}, JSON_DEFAULT_SETTINGS),
        ("json", None, JSON_DEFAULT_SETTINGS),
        ("json", {"newkey": "spam"}, JSON_DEFAULT_SETTINGS | {"newkey": "spam"}),
        ("json", {"header": "new"}, JSON_DEFAULT_SETTINGS | {"header": "new"}),
        (
            # pandas_json_normalize keywords are NOT merged with settings, in contrary
            # to pandas_read_csv with the CSV parser. Instead, the normalisation
            # keywords are stored as attribute within the class (see JsonParser.normalize_kws)
            "json",
            {"pandas_json_normalize": {"newkey": "spam"}},
            JSON_DEFAULT_SETTINGS,
        ),
    ],
)
def test__get_parser__settings(parser_type, settings, expected):
    parser = get_parser(parser_type, settings)
    assert parser.settings == expected


@pytest.mark.parametrize(
    "name, settings, raw",
    [
        (
            "csv",
            {
                "delimiter": ",",
                "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d"}],
                "timezone": "UTC",
            },
            "2025-01-01,2.5",
        ),
        ("json", {"timezone": "UTC"}, '{"Datetime":"2025-01-01T00:00:00","value":2.5}'),
        ("truelog100", None, "01.01.2025 01:00:00" + ",2.5" * 60),
    ],
)
def test_text_file_contract(name, settings, raw):
    context = ParserContext("thing", "bucket/file", parser_uuid="parser-id")
    parser = get_parser(name, settings)
    result = parser.parse(raw, context)
    assert isinstance(result, ParserResult)
    assert result.row_count == 1
    assert result.observation_count == (60 if name == "truelog100" else 1)
    assert result.has_time_range
    assert result.start_date == result.end_date
    for ob in result.observations:
        assert ob["result_time"] == result.start_date
        assert ob["result_number"] == 2.5
        parameters = json.loads(ob["parameters"])
        assert parameters["origin"] == context.origin
        assert parameters["parser_id"] == context.parser_uuid
