from pathlib import Path

import pandas as pd
import pytest

from timeio.errors import EmptyDataError
from timeio.parser import ParserContext, CsvParser, TrueLog100Parser, get_parser

SETTINGS = {
    "timezone": "Etc/GMT-1",
    "timestamp_columns": [{"column": 0, "format": "%d.%m.%Y %H:%M:%S"}],
}
TIMESTAMP = "13.09.2025 03:54:37"


def test_parsing_output():
    rawdata = (
        "13.09.2025 03:54:37,"
        "1.5,2.5,3.5,4.5,5.5,6.5,7.5,8.5,9.5,10.5,"
        "11.5,12.5,13.5,14.5,15.5,16.5,17.5,18.5,19.5,20.5,"
        "21.5,22.5,23.5,24.5,25.5,26.5,27.5,28.5,29.5,30.5,"
        "31.5,32.5,33.5,34.5,35.5,36.5,37.5,38.5,39.5,40.5,"
        "41.5,42.5,43.5,44.5,45.5,46.5,47.5,48.5,49.5,50.5,"
        "51.5,52.5,53.5,54.5,55.5,56.5,57.5,58.5,59.5,60.5\n"
        "\n"
        "13.09.2025 04:04:37,"
        "101.5,102.5,103.5,104.5,105.5,,,"
        "116.5,117.5,118.5,119.5,120.5,"
        "121.5,122.5,123.5,124.5,125.5,126.5,127.5,128.5,129.5,130.5,"
        "131.5,132.5,133.5,134.5,135.5,136.5,137.5,138.5,139.5,140.5,"
        "141.5,142.5,143.5,144.5,145.5,146.5,147.5,148.5,149.5,150.5,"
        "151.5,152.5,153.5,154.5,155.5,\n"
    )
    # Independently specify every expected value, without using CsvParser or
    # the cleanup helper to construct the expected frame. Sensors 2, 3 and 12
    # are missing in the second row (columns 6–15 and 56–60).
    expected = pd.DataFrame(
        [
            [column + 0.5 for column in range(1, 61)],
            [
                float("nan") if 6 <= column <= 15 or column >= 56 else column + 100.5
                for column in range(1, 61)
            ],
        ],
        columns=list(range(1, 61)),
        index=pd.DatetimeIndex(
            ["2025-09-13 03:54:37", "2025-09-13 04:04:37"], tz="Etc/GMT-1", name=0
        ),
    )

    actual = TrueLog100Parser().do_parse(rawdata, "project", "thing")

    pd.testing.assert_frame_equal(actual, expected, check_exact=True)


def test_fixed_settings_reject_factory_parameters():
    with pytest.raises(TypeError, match="fixed settings"):
        get_parser("truelog100", {"timezone": "UTC"})


def test_constructor_accepts_no_user_settings():
    with pytest.raises(TypeError):
        TrueLog100Parser({"timezone": "UTC"})


def test_settings_are_independent():
    parser = TrueLog100Parser()
    parser.settings["timestamp_columns"][0]["format"] = "changed"
    assert (
        TrueLog100Parser().settings["timestamp_columns"]
        == SETTINGS["timestamp_columns"]
    )


@pytest.mark.parametrize(
    "missing", [{0}, {5}, {11}, {3, 4, 5}, {0, 5, 11}, {10, 11}, set(range(12))]
)
def test_missing_sensor_groups(missing):
    raw_fields = [TIMESTAMP]
    expected_fields = [TIMESTAMP]
    for group in range(12):
        values = [str(group * 5 + i) for i in range(1, 6)]
        raw_fields.extend([""] if group in missing else values)
        expected_fields.extend([""] * 5 if group in missing else values)
    rawdata = ",".join(raw_fields)
    expected = ",".join(expected_fields)

    assert TrueLog100Parser._cleanup(rawdata) == expected
    assert TrueLog100Parser._cleanup(expected) == expected
    parser = get_parser("truelog100", None)
    actual = parser.do_parse(rawdata, "project", "thing")
    pd.testing.assert_frame_equal(
        actual, CsvParser(SETTINGS).do_parse(expected, "project", "thing")
    )
    result = parser.parse(rawdata, ParserContext("thing", "file", "project"))
    assert result.row_count == 1
    assert result.observation_count == 5 * (12 - len(missing))
    if len(missing) == 12:
        assert result.start_date is result.end_date is None
    else:
        assert result.start_date == result.end_date == "2025-09-13T03:54:37+01:00"


def test_blank_lines_and_complete_rows():
    complete = TIMESTAMP + ",1" * 60
    rawdata = f"\n\n \t\n{complete}\r\n\r\n{complete}  \n\n"
    assert TrueLog100Parser._cleanup(rawdata) == f"{complete}\n{complete}"


@pytest.mark.parametrize("rawdata", ["", "\n\n \t\n"])
def test_empty_data(rawdata):
    with pytest.raises(EmptyDataError):
        TrueLog100Parser().do_parse(rawdata, "project", "thing")


@pytest.mark.parametrize(
    "row",
    [
        TIMESTAMP + ",1" * 55,  # No missing-group marker.
        TIMESTAMP + ",1" * 51 + ",",  # Trailing group can only expand once.
        TIMESTAMP + ",1" * 57 + ",,",  # Four fields would overshoot the width.
    ],
)
def test_unrepairable_rows_are_skipped_with_warning(row, caplog):
    before = "13.09.2025 03:44:37" + ",1.25" * 60
    after = "13.09.2025 04:04:37" + ",2.5" * 60
    rawdata = "\n".join(["1234,7,6.38", before, "", row, after, "Checksum=5254"])
    parser = TrueLog100Parser()

    with caplog.at_level("WARNING", logger="timeio.parser.truelog100_parser"):
        result = parser.parse(rawdata, ParserContext("thing", "file", "project"))

    assert result.row_count == 2
    assert result.observation_count == 126
    assert result.start_date == "2025-09-13T03:44:37+01:00"
    assert result.end_date == "2025-09-13T04:04:37+01:00"
    for timestamp, value in [(result.start_date, 1.25), (result.end_date, 2.5)]:
        row = {
            int(ob["datastream_pos"]): ob["result_number"]
            for ob in result.observations
            if ob["result_time"] == timestamp
        }
        assert [row[i] for i in range(1, 64)] == [value] * 60 + [1234, 7, 6.38]
    warnings = [
        record
        for record in caplog.records
        if record.name == "timeio.parser.truelog100_parser"
    ]
    assert len(warnings) == 1
    assert warnings[0].levelname == "WARNING"
    assert "TrueLog100 line 4: skipping unrepairable row" in warnings[0].getMessage()


def test_all_unrepairable_rows_report_empty_data(caplog):
    with caplog.at_level("WARNING", logger="timeio.parser.truelog100_parser"):
        with pytest.raises(EmptyDataError):
            TrueLog100Parser().do_parse(TIMESTAMP + ",1" * 55, "project", "thing")
    assert "TrueLog100 line 1: skipping unrepairable row" in caplog.text


def test_attached_sample():
    rawdata = (
        Path(__file__).parent / "fixtures" / "B7P4IF_example_columnshifts.txt"
    ).read_text()
    cleaned = TrueLog100Parser._cleanup(rawdata)
    assert len(cleaned.splitlines()) == 69
    assert all(line.count(",") == 60 for line in cleaned.splitlines())
    assert TrueLog100Parser._cleanup(cleaned) == cleaned

    parser = TrueLog100Parser()
    df = parser.do_parse(rawdata, "project", "thing")
    assert df.shape == (69, 60)
    assert list(df.columns) == list(range(1, 61))
    # The eighth row lost sensors 4–6; sensor 7 must remain in columns 31–35.
    row = df.loc[pd.Timestamp("2025-09-13 03:54:37", tz="Etc/GMT-1")]
    assert row.loc[16:30].isna().all()
    assert row.loc[31:35].tolist() == [12189, 13.23, 24.69, 17.438, 5.33]
    assert row[60] == 5.36
    result = parser.parse(rawdata, ParserContext("thing", "file", "project"))
    assert result.start_date == "2025-09-13T02:44:37+01:00"
    assert result.end_date == "2025-09-13T14:04:37+01:00"


def test_fixed_timezone_in_winter_and_summer():
    rawdata = "\n".join(
        timestamp + ",1" * 60
        for timestamp in ("15.01.2025 12:00:00", "15.07.2025 12:00:00")
    )
    df = TrueLog100Parser().do_parse(rawdata, "project", "thing")
    assert [timestamp.isoformat() for timestamp in df.index] == [
        "2025-01-15T12:00:00+01:00",
        "2025-07-15T12:00:00+01:00",
    ]
    assert df.index.tz_convert("UTC").hour.tolist() == [11, 11]


@pytest.mark.parametrize("linebreak", ["\n", "\r\n"])
@pytest.mark.parametrize("trailing_newline", [False, True])
def test_header_metadata_is_appended_after_sensor_repair(linebreak, trailing_newline):
    complete = TIMESTAMP + ",1.25" * 60
    missing = "13.09.2025 04:04:37" + "," * 12
    rawdata = linebreak.join(["1234,7,6.38", complete, "", missing, "Checksum=5254"])
    if trailing_newline:
        rawdata += linebreak

    df = TrueLog100Parser().do_parse(rawdata, "project", "thing")

    assert df.shape == (2, 63)
    assert list(df.columns) == list(range(1, 64))
    assert (df.iloc[0].loc[1:60] == 1.25).all()
    assert df.iloc[1].loc[1:60].isna().all()
    assert df[61].tolist() == [1234, 1234]
    assert df[62].tolist() == [7, 7]
    assert df[63].tolist() == [6.38, 6.38]
    assert df.index[-1] == pd.Timestamp("2025-09-13 04:04:37", tz="Etc/GMT-1")


def test_header_metadata_does_not_leak_between_files():
    parser = TrueLog100Parser()
    row = TIMESTAMP + ",1" * 60
    first = parser.do_parse("1234,7,6.38\n" + row, "project", "thing")
    second = parser.do_parse("5678,8,6.40\n" + row, "project", "thing")
    headerless = parser.do_parse(row, "project", "thing")
    assert first.iloc[0].loc[61:63].tolist() == [1234, 7, 6.38]
    assert second.iloc[0].loc[61:63].tolist() == [5678, 8, 6.40]
    assert headerless.shape == (1, 60)


def test_header_and_footer_without_measurements():
    with pytest.raises(EmptyDataError):
        TrueLog100Parser().do_parse("1234,7,6.38\nChecksum=5254", "project", "thing")


def test_actual_tru_file():
    fixture = Path(__file__).parent / "fixtures" / "20210510160435_4_191123204347.tru"
    # Decode bytes directly to exercise the original Windows line endings.
    rawdata = fixture.read_bytes().decode("utf-8")
    parser = get_parser("truelog100", None)
    df = parser.do_parse(rawdata, "project", "thing")

    assert df.shape == (40, 63)
    assert list(df.columns) == list(range(1, 64))
    pd.testing.assert_index_equal(
        df.index,
        pd.date_range(
            "2021-05-10 09:34:35", periods=40, freq="10min", tz="Etc/GMT-1", name=0
        ),
    )
    assert not df.isna().any().any()
    assert df.iloc[0].loc[1:5].tolist() == [11437, 16.53, 29.88, 13.266, 6.40]
    assert df.iloc[-1].loc[56:60].tolist() == [11289, 17.04, 30.61, 9.281, 6.40]
    # Header metadata is repeated on all measurements, after the 60 sensor values.
    assert df[61].tolist() == [4] * 40
    assert df[62].tolist() == [20] * 40
    assert df[63].tolist() == [6.52] * 40
    result = parser.parse(rawdata, ParserContext("thing", "file", "project"))
    assert result.start_date == "2021-05-10T09:34:35+01:00"
    assert result.end_date == "2021-05-10T16:04:35+01:00"
