import json
from unittest.mock import patch

import pytest

from timeio.common import ObservationResultType
from timeio.errors import ParsingError
from timeio.parser import ParserContext, ParserResult, get_parser

FILE = ParserContext("thing", "bucket/file", "schema", "parser-id")
MESSAGE = ParserContext("thing", "broker/topic")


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
    parser = get_parser(name, settings)
    result = parser.parse(raw, FILE)
    assert isinstance(result, ParserResult)
    assert result.row_count == 1
    assert result.observation_count == (60 if name == "truelog100" else 1)
    assert result.has_time_range
    assert result.start_date == result.end_date
    for ob in result.observations:
        assert ob["result_time"] == result.start_date
        assert ob["result_number"] == 2.5
        parameters = json.loads(ob["parameters"])
        assert parameters["origin"] == FILE.origin
        assert parameters["parser_id"] == FILE.parser_uuid


def test_binary_file_contract():
    parser = get_parser("soilcan", {"type": "sensor-data", "header": True})
    assert parser.is_binary
    decoded = "\n".join(f"time,value\n2025/01/01 01:00:00.000,{n}" for n in range(3))
    with patch.object(parser, "_dump_data", return_value=decoded) as dump:
        result = parser.parse(b"binary-input", FILE)
    dump.assert_called_once_with(b"binary-input")
    assert result.row_count == result.observation_count == 1
    assert result.observations[0]["result_number"] == 1
    assert result.start_date == result.end_date == "2025-01-01T01:00:00+01:00"


def test_json_range_uses_only_emitted_values_and_is_independent_of_order():
    parser = get_parser("json", {"timezone": "UTC"})
    raw = json.dumps(
        [
            {"Datetime": f"2025-01-0{day}T00:00:00", "value": value}
            for day, value in [(3, 3), (4, None), (1, 1), (2, 2)]
        ]
    )
    result = parser.parse(raw, FILE)
    assert result.row_count == 4
    assert result.observation_count == 3
    assert result.start_date == "2025-01-01T00:00:00+00:00"
    assert result.end_date == "2025-01-03T00:00:00+00:00"


def test_json_boolean_uses_observation_boolean_field():
    result = get_parser("json").parse(
        '{"Datetime":"2025-01-01T00:00:00","flag":false}', FILE
    )
    (ob,) = result.observations
    assert ob["result_type"] == ObservationResultType.Bool
    assert ob["result_boolean"] is False
    assert "result_number" not in ob


def test_reused_parser_diagnostics_are_independent_after_failures_and_ignored_messages():
    parser = get_parser("campbell_cr6")
    first = parser.parse(
        {
            "properties": {
                "observationNames": ["a", "b"],
                "observations": {"2025-01-01": [1, None]},
            }
        },
        MESSAGE,
    )
    with pytest.raises(ParsingError):
        parser.parse({"properties": {}}, MESSAGE)
    ignored = parser.parse({}, MESSAGE)
    last = parser.parse(
        {
            "properties": {
                "observationNames": ["a"],
                "observations": {"2025-01-02": [2]},
            }
        },
        MESSAGE,
    )
    assert first.skipped == {"empty values": 1}
    assert first.start_date == "2025-01-01T00:00:00"
    assert ignored.ignored_reason and not ignored.skipped
    assert not ignored.has_time_range
    assert last.ignored_reason is None and not last.skipped
    assert last.start_date == "2025-01-02T00:00:00"


@pytest.mark.parametrize(
    "name", ["campbell_cr6", "chirpstack_generic", "quaesta", "ydoc_ml417"]
)
def test_predefined_device_rejects_settings(name):
    with pytest.raises(TypeError, match="fixed settings"):
        get_parser(name, {"timezone": "UTC"})
