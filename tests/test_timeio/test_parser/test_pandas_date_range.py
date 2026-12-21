from unittest.mock import patch

import pandas as pd
import pytest

from timeio.parser import ParserContext, get_parser

CONTEXT = ParserContext("thing", "bucket/file", "schema")


def parse_frame(frame):
    parser = get_parser("csv")
    with patch.object(parser, "do_parse", return_value=frame):
        return parser.parse("input", CONTEXT)


def test_native_index_handles_dst_fold_unsorted_rows_and_missing_extremes():
    # Both emitted rows are 02:30 local time, one hour apart.
    index = pd.to_datetime(
        [
            "2025-10-26T01:30Z",
            "2025-10-25T00:00Z",
            "2025-10-26T00:30Z",
            "2025-10-27T00:00Z",
        ]
    ).tz_convert("Europe/Berlin")
    frame = pd.DataFrame(
        {"a": [0, None, None, None], "b": [None, None, False, None]}, index=index
    ).astype({"b": "boolean"})
    result = parse_frame(frame)
    assert result.row_count == 4
    assert result.observation_count == 2
    assert result.start_date == "2025-10-26T02:30:00+02:00"
    assert result.end_date == "2025-10-26T02:30:00+01:00"
    assert {ob["result_time"] for ob in result.observations} == {
        result.start_date,
        result.end_date,
    }
    pd.testing.assert_index_equal(frame.index, index)


def test_mixed_column_preserves_positions_with_duplicate_unsorted_times():
    index = pd.DatetimeIndex(
        ["2025-01-03", "2025-01-02", "2025-01-01", "2025-01-02", "2025-01-04"]
    )
    frame = pd.DataFrame({"value": ["2.5", "warning", None, "3", None]}, index=index)
    result = parse_frame(frame)
    assert result.start_date == "2025-01-02T00:00:00"
    assert result.end_date == "2025-01-03T00:00:00"
    assert result.observation_count == 3
    assert {
        ob.get("result_string", ob.get("result_number")): ob["result_time"]
        for ob in result.observations
    } == {
        "warning": result.start_date,
        3: result.start_date,
        2.5: result.end_date,
    }


@pytest.mark.parametrize("values", [[], [None, None]])
def test_empty_or_all_missing_frame_has_no_range(values):
    index = pd.date_range("2025-01-01", periods=len(values))
    result = parse_frame(pd.DataFrame({"a": values}, index=index))
    assert not result.observations
    assert result.start_date is result.end_date is None


@pytest.mark.parametrize("invalid_value", [None, 42])
def test_nat_only_invalidates_range_when_its_row_is_emitted(invalid_value, caplog):
    index = pd.DatetimeIndex([pd.NaT, "2025-01-01"])
    frame = pd.DataFrame({"a": [invalid_value, 1]}, index=index)
    result = parse_frame(frame)
    if invalid_value is None:
        assert result.start_date == result.end_date == "2025-01-01T00:00:00"
        assert result.observation_count == 1
    else:
        assert result.start_date is result.end_date is None
        assert result.observation_count == 2
        assert "Could not determine time range of thing thing" in caplog.text


def test_pandas_range_does_not_read_back_serialized_observations():
    parser = get_parser("csv")
    frame = pd.DataFrame({"a": [1, 2]}, index=pd.date_range("2025-01-01", periods=2))
    with patch.object(parser, "do_parse", return_value=frame), patch(
        "timeio.parser.mqtt_parser._date_range",
        side_effect=AssertionError("unexpected timestamp reparse"),
    ):
        result = parser.parse("input", CONTEXT)
    assert result.start_date == "2025-01-01T00:00:00"
    assert result.end_date == "2025-01-02T00:00:00"
