#! /usr/bin/env python
# -*- coding: utf-8 -*-


from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
import json

from timeio.parser import CsvParser, ParserContext, get_parser
from timeio.errors import ParsingError, EmptyDataError

RAWDATA = (Path(__file__).parent / "fixtures" / "hydroinnova.csv").read_text(
    encoding="utf-8"
)


@pytest.mark.parametrize(
    "settings, columns",
    [
        ({"skiprows": 4, "header": None}, [2, 4, 8]),
        ({"skiprows": 3, "header": 0}, ["P1_mb", "P4_mb", "T4_C"]),
        ({"skiprows": 3, "header": 0, "comment": "//"}, ["P1_mb", "P4_mb", "T4_C"]),
        (
            {
                "headlines_to_exclude": 4,
                "footlines_to_exclude": 0,
                "header": None,
                "timestamp_columns": [{"column": 1, "format": "%Y/%m/%d %H:%M:%S"}],
            },
            [2, 4, 8],
        ),
    ],
)
def test_parsing(settings, columns):
    base_settings = {
        "decimal": ".",
        "delimiter": ",",
        "skipfooter": 0,
        "timestamp_columns": [{"column": 1, "format": "%Y/%m/%d %H:%M:%S"}],
    }
    parser = CsvParser({**base_settings, **settings})
    df = parser.do_parse(RAWDATA.strip(), "thing")

    assert df.columns[[1, 3, 7]].equals(pd.Index(columns))
    assert df.iloc[:, 2].tolist() == [989.7, 989.74, 989.76]
    assert df.iloc[:, 14].tolist() == [122, 111, 103]

    tframe = df.iloc[:, 3].to_frame()
    obs = parser.to_observations(tframe, origin="test")

    assert set([d["datastream_pos"] for d in obs]) == set(map(str, tframe.columns))
    assert set([d["result_number"] for d in obs]) == set(tframe.squeeze().tolist())


DIRTYDATA = (Path(__file__).parent / "fixtures" / "hydroinnova_dirty.csv").read_text(
    encoding="utf-8"
)


def test_dirty_data_parsing():
    settings = {
        "decimal": ".",
        "delimiter": ",",
        "skiprows": 6,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 1, "format": "%Y/%m/%d %H:%M:%S"}],
    }

    parser = CsvParser(settings)
    df = parser.do_parse(DIRTYDATA, "thing")

    assert pd.api.types.is_numeric_dtype(df[2])
    assert pd.api.types.is_string_dtype(df[3])

    obs = parser.to_observations(df[[3]], origin="test")
    assert len(obs) == 3
    assert obs[0]["result_time"] == "2021-09-09T06:00:00"
    assert obs[0]["result_string"] == "xW8"
    params = json.loads(obs[0]["parameters"])
    assert params["origin"] == "test"
    assert params["column_header"] == "3"
    assert params["parser_id"] is None

    assert obs[1]["result_time"] == "2021-09-09T05:45:00"
    assert obs[1]["result_number"] == 989.7
    params = json.loads(obs[1]["parameters"])
    assert params["origin"] == "test"
    assert params["column_header"] == "3"
    assert params["parser_id"] is None


MULTIDATECOLUMDATA = """
============================================================================
   Datum     Zeit  Temp spezLeitf   Tiefe   Chl   Chl    ODO ODOsat Batterie
   t/m/j hh:mm:ss     C     uS/cm   Meter  ug/l   RFU   mg/l %Lokal     Volt
----------------------------------------------------------------------------
02/11/22 14:00:51 20.52         3   0.151   9.1   2.2   9.10  100.5     12.5
02/11/22 15:00:51 20.38         3   0.158 -23.5  -5.6   9.11  100.3     12.5
02/11/22 16:00:51 20.19         3   0.161  -0.5  -0.1   9.15  100.3     12.4
02/11/22 17:00:51 20.02         3   0.164   0.0   0.0   9.18  100.3     12.5
"""


def test_multi_date_column_parsing():
    settings = {
        "decimal": ".",
        "delimiter": "\\s+",
        "skiprows": 4,
        "skipfooter": 0,
        "header": None,
        "timestamp_columns": [
            {"column": 0, "format": "%d/%m/%y"},
            {"column": 1, "format": "%H:%M:%S"},
        ],
    }
    parser = CsvParser(settings)
    df = parser.do_parse(MULTIDATECOLUMDATA.strip(), "thing")

    assert df.index.equals(
        pd.to_datetime(
            [
                "2022-11-02 14:00:51",
                "2022-11-02 15:00:51",
                "2022-11-02 16:00:51",
                "2022-11-02 17:00:51",
            ]
        )
    )
    assert df.columns.equals(pd.RangeIndex(2, 10))
    assert (df[2] == [20.52, 20.38, 20.19, 20.02]).all()
    assert (df[9] == [12.5, 12.5, 12.4, 12.5]).all()


RAWDATA_EMPTY_COLS = """time;var1;var2;var3;var4;var5;var6
2025-08-28 17:00:00;1;1;;;;1
2025-08-28 17:10:00;1;1;;;;1
2025-08-28 17:20:00;1;1;;;;1
"""


def test_empty_col_csv():
    settings = {
        "decimal": ".",
        "delimiter": ";",
        "skiprows": 0,
        "header": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}],
    }
    parser = CsvParser(settings)
    df = parser.do_parse(RAWDATA_EMPTY_COLS, "thing")
    assert df.shape == (3, 6)


RAWDATA_WITH_MS = """time;dachnummer;Temp_degC_1;Temp_degC_2
2025-09-04 15:32:32.064000;2;24.66;26.18
2025-09-04 15:32:32.065000;2;24.66;26.18
"""


def test_with_ms():
    settings = {
        "decimal": ".",
        "delimiter": ";",
        "skiprows": 0,
        "header": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S.%f"}],
    }

    parser = CsvParser(settings)
    df = parser.do_parse(RAWDATA_WITH_MS, "thing")
    obs = parser.to_observations(df, origin="test")
    expected_df_index = pd.DatetimeIndex(
        [
            "2025-09-04 15:32:32.064000",
            "2025-09-04 15:32:32.065000",
        ],
        name="time",
    )
    expected_obs_timestamps = [
        "2025-09-04T15:32:32.064000",
        "2025-09-04T15:32:32.065000",
        "2025-09-04T15:32:32.064000",
        "2025-09-04T15:32:32.065000",
        "2025-09-04T15:32:32.064000",
        "2025-09-04T15:32:32.065000",
    ]
    assert df.index.equals(expected_df_index)
    assert [i["result_time"] for i in obs] == expected_obs_timestamps


RAWDATA_WITHOUT_HEADER = """2025-09-04 15:32:32.064000;2;24.66;26.18
2025-09-04 15:32:32.065000;2;24.66;26.18
"""


@pytest.mark.parametrize(
    "settings, expected_columns, expected_index_name",
    [
        [
            {"names": ["time", "dachnummer", "Temp_degC_1", "Temp_degC_2"]},
            ["dachnummer", "Temp_degC_1", "Temp_degC_2"],
            "time",
        ],
        [{}, [1, 2, 3], 0],
    ],
)
def test_custom_names(settings, expected_columns, expected_index_name):
    base_settings = {
        "decimal": ".",
        "delimiter": ";",
        "skiprows": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S.%f"}],
    }
    parser = CsvParser({**base_settings, **settings})
    df = parser.do_parse(RAWDATA_WITHOUT_HEADER, "thing")
    assert list(df.columns) == expected_columns
    assert df.index.name == expected_index_name


def test_custom_names_error():
    settings = {
        "decimal": ".",
        "delimiter": ";",
        "skiprows": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S.%f"}],
        "names": ["time", "dachnummer", "Temp_degC_1", "Temp_degC_2", "count"],
    }
    paser = CsvParser(settings)
    with pytest.raises(
        ParsingError,
        match="Number of custom column names does not match number of columns in CSV.",
    ):
        paser.do_parse(RAWDATA_WITHOUT_HEADER, "thing")


RAWDATA_WITHOUT_TZ = """time,var1,var2,var3
2025-01-01 00:00:00,1,2,3
2025-01-01 00:10:00,1,2,3
2025-01-01 00:20:00,1,2,3
"""

RAWDATA_WITH_TZ = """time,var1,var2,var3
2025-01-01 00:00:00+01:00,1,2,3
2025-01-01 00:10:00+01:00,1,2,3
2025-01-01 00:20:00+01:00,1,2,3
"""


@pytest.mark.parametrize(
    "settings, rawdata, expected_index",
    [
        (
            {
                "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}],
                "timezone": "Europe/Berlin",
            },
            RAWDATA_WITHOUT_TZ,
            pd.DatetimeIndex(
                [
                    "2025-01-01 00:00:00+01:00",
                    "2025-01-01 00:10:00+01:00",
                    "2025-01-01 00:20:00+01:00",
                ],
                name="time",
                tz="Europe/Berlin",
            ),
        ),
        (
            {"timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S%z"}]},
            RAWDATA_WITH_TZ,
            pd.DatetimeIndex(
                [
                    "2025-01-01 00:00:00+01:00",
                    "2025-01-01 00:10:00+01:00",
                    "2025-01-01 00:20:00+01:00",
                ],
                name="time",
                tz="UTC+01:00",
            ),
        ),
    ],
)
def test_tz(settings, rawdata, expected_index):
    base_settings = {
        "decimal": ".",
        "delimiter": ",",
        "skiprows": 0,
        "header": 0,
        "skipfooter": 0,
    }
    parser = CsvParser({**base_settings, **settings})
    df = parser.do_parse(rawdata, "thing")
    assert df.index.equals(expected_index)


def test_tz_conversion():
    settings = {
        "decimal": ".",
        "delimiter": ",",
        "skiprows": 0,
        "header": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S%z"}],
        "timezone": "Europe/Berlin",
    }
    parser = CsvParser(settings)
    df = parser.do_parse(RAWDATA_WITH_TZ, "thing")
    assert str(df.index.tz) == "Europe/Berlin"


@pytest.mark.parametrize("header", [None, 0])
@pytest.mark.parametrize("split_timestamp", [False, True])
def test_dst_fallback_preserves_repeated_hour(header, split_timestamp):
    timestamps = [
        "2025-10-26 01:30:00",
        "2025-10-26 02:00:00",
        "2025-10-26 02:30:00",
        "2025-10-26 02:00:00",
        "2025-10-26 02:30:00",
        "2025-10-26 03:00:00",
    ]
    if split_timestamp:
        timestamp_columns = [
            {"column": 0, "format": "%Y-%m-%d"},
            {"column": 1, "format": "%H:%M:%S"},
        ]
        timestamps = [timestamp.replace(" ", ",") for timestamp in timestamps]
        column_names = "date,time,value\n"
    else:
        timestamp_columns = [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}]
        column_names = "time,value\n"
    rawdata = "\n".join(
        f"{timestamp},{value}" for value, timestamp in enumerate(timestamps)
    )
    if header is not None:
        rawdata = column_names + rawdata
    parser = CsvParser(
        {
            "header": header,
            "timestamp_columns": timestamp_columns,
            "timezone": "Europe/Berlin",
        }
    )

    df = parser.do_parse(rawdata, "thing")

    expected_utc = pd.to_datetime(
        [
            "2025-10-25 23:30:00",
            "2025-10-26 00:00:00",
            "2025-10-26 00:30:00",
            "2025-10-26 01:00:00",
            "2025-10-26 01:30:00",
            "2025-10-26 02:00:00",
        ],
        utc=True,
    )
    assert str(df.index.tz) == "Europe/Berlin"
    assert df.index.tz_convert("UTC").equals(expected_utc)
    assert df.iloc[:, 0].tolist() == list(range(6))

    observations = parser.to_observations(df, origin="test")
    assert [obs["result_time"] for obs in observations] == [
        "2025-10-26T01:30:00+02:00",
        "2025-10-26T02:00:00+02:00",
        "2025-10-26T02:30:00+02:00",
        "2025-10-26T02:00:00+01:00",
        "2025-10-26T02:30:00+01:00",
        "2025-10-26T03:00:00+01:00",
    ]
    assert [obs["result_number"] for obs in observations] == list(range(6))


RAWDATA_SKIP_WITH_HEADER = """Skipline
#Commentline
time,var1,var2,var3
#A second commentline
2025-01-01 00:00:00,1,2,3
2025-01-01 00:10:00,1,2,3
2025-01-01 00:20:00,1,2,3
#Third Commentline
Skipfooter1
Skipfooter2
"""


@pytest.mark.parametrize(
    "settings",
    [
        {"skiprows": 2, "header": 0},
        {"header": 2},
    ],
)
def test_skipping_and_comments_with_header(settings):
    base_settings = {
        "comment": "#",
        "skipfooter": 2,
        "delimiter": ",",
        "decimal": ".",
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}],
    }
    parser = CsvParser({**base_settings, **settings})
    df = parser.do_parse(RAWDATA_SKIP_WITH_HEADER, "thing")
    expected_index = pd.DatetimeIndex(
        ["2025-01-01 00:00:00", "2025-01-01 00:10:00", "2025-01-01 00:20:00"],
        name="time",
    )
    expected_col_names = ["var1", "var2", "var3"]
    assert df.shape == (3, 3)
    assert df.index.equals(expected_index)
    assert list(df.columns) == expected_col_names


RAWDATA_SKIP_WITHOUT_HEADER = """Skipline
#Commentline
#A second commentline
2025-01-01 00:00:00,1,2,3
2025-01-01 00:10:00,1,2,3
2025-01-01 00:20:00,1,2,3
#Third Commentline
Skipfooter1
Skipfooter2
"""


@pytest.mark.parametrize(
    "settings",
    [
        {"skiprows": 1},
        {"skiprows": 2},
    ],
)
def test_skipping_and_comments_without_header(settings):
    base_settings = {
        "comment": "#",
        "skipfooter": 2,
        "delimiter": ",",
        "decimal": ".",
        "header": None,
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}],
    }
    parser = CsvParser({**base_settings, **settings})
    df = parser.do_parse(RAWDATA_SKIP_WITHOUT_HEADER, "thing")
    expected_index = pd.DatetimeIndex(
        ["2025-01-01 00:00:00", "2025-01-01 00:10:00", "2025-01-01 00:20:00"],
        name="time",
    )
    expected_col_names = [1, 2, 3]
    assert df.shape == (3, 3)
    assert df.index.equals(expected_index)
    assert list(df.columns) == expected_col_names


RAWDATA_SKIP_ROWS = """Skipline_0
datetime,val1,val2,val3
Skipline_2
Skiptline_3
2025-01-01 00:00:00,1,2,3
2025-01-01 00:10:00,1,2,3
2025-01-01 00:20:00,1,2,3
"""


def test_skiprows():
    settings = {
        "delimiter": ",",
        "decimal": ".",
        "header": 0,
        "skiprows": [0, 2, 3],
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}],
    }
    parser = CsvParser({**settings})
    df = parser.do_parse(RAWDATA_SKIP_ROWS, "thing")
    expected_index = pd.DatetimeIndex(
        ["2025-01-01 00:00:00", "2025-01-01 00:10:00", "2025-01-01 00:20:00"],
        name="datetime",
    )
    expected_col_names = ["val1", "val2", "val3"]
    assert df.shape == (3, 3)
    assert df.index.equals(expected_index)
    assert list(df.columns) == expected_col_names


def test_empty_file():
    settings = {
        "delimiter": ",",
        "decimal": ".",
        "header": 0,
        "skiprows": [0, 2, 3],
        "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d %H:%M:%S"}],
    }
    parser = CsvParser({**settings})
    with pytest.raises(EmptyDataError):
        parser.do_parse("", "thing")


RAWDATA_WITH_UNIX_S = """time,var1,var2,var3
1782856800,1,2,3
1782943200,1,2,3
1783029600,1,2,3
"""


def test_unix_seconds_timestamp():
    settings = {
        "decimal": ".",
        "delimiter": ",",
        "skiprows": 0,
        "header": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "UNIX_S"}],
    }
    parser = CsvParser(settings)
    df = parser.do_parse(RAWDATA_WITH_UNIX_S, "thing")

    expected_index = pd.DatetimeIndex(
        [
            "2026-06-30 22:00:00+00:00",
            "2026-07-01 22:00:00+00:00",
            "2026-07-02 22:00:00+00:00",
        ],
        name="timestamp",
    )
    assert df.index.equals(expected_index)
    assert df.iloc[:, 2].tolist() == [3, 3, 3]

    obs = parser.to_observations(df, origin="test")

    assert obs[0]["result_time"] == "2026-06-30T22:00:00+00:00"
    assert obs[1]["result_time"] == "2026-07-01T22:00:00+00:00"
    assert obs[2]["result_time"] == "2026-07-02T22:00:00+00:00"


RAWDATA_WITH_UNIX_MS = """time,var1,var2,var3
1782856800000,1,2,3
1782943200000,1,2,3
1783029600000,1,2,3
"""


def test_unix_miliseconds_timestamp():
    settings = {
        "decimal": ".",
        "delimiter": ",",
        "skiprows": 0,
        "header": 0,
        "skipfooter": 0,
        "timestamp_columns": [{"column": 0, "format": "UNIX_MS"}],
    }
    parser = CsvParser(settings)
    df = parser.do_parse(RAWDATA_WITH_UNIX_MS, "thing")

    expected_index = pd.DatetimeIndex(
        [
            "2026-06-30 22:00:00+00:00",
            "2026-07-01 22:00:00+00:00",
            "2026-07-02 22:00:00+00:00",
        ],
        name="timestamp",
    )
    assert df.index.equals(expected_index)
    assert df.iloc[:, 2].tolist() == [3, 3, 3]

    obs = parser.to_observations(df, origin="test")

    assert obs[0]["result_time"] == "2026-06-30T22:00:00+00:00"
    assert obs[1]["result_time"] == "2026-07-01T22:00:00+00:00"
    assert obs[2]["result_time"] == "2026-07-02T22:00:00+00:00"


def _parse_frame(frame):
    parser = get_parser("csv")
    with patch.object(parser, "do_parse", return_value=frame):
        return parser.parse("input", ParserContext("thing", "bucket/file"))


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
    result = _parse_frame(frame)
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
    result = _parse_frame(frame)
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
    result = _parse_frame(pd.DataFrame({"a": values}, index=index))
    assert not result.observations
    assert result.start_date is result.end_date is None


@pytest.mark.parametrize("invalid_value", [None, 42])
def test_nat_only_invalidates_range_when_its_row_is_emitted(invalid_value, caplog):
    index = pd.DatetimeIndex([pd.NaT, "2025-01-01"])
    frame = pd.DataFrame({"a": [invalid_value, 1]}, index=index)
    result = _parse_frame(frame)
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
        result = parser.parse("input", ParserContext("thing", "bucket/file"))
    assert result.start_date == "2025-01-01T00:00:00"
    assert result.end_date == "2025-01-02T00:00:00"


@pytest.mark.parametrize(
    "legacy_settings",
    [
        {"duplicate": True},
        {"pandas_read_csv": {"duplicate": True}},
        {"pandas_read_csv": {"duplicate": False}},
    ],
)
def test_retired_duplicate_setting_emits_only_header_datastreams(legacy_settings):
    parser = CsvParser(
        {
            "header": 0,
            "delimiter": ",",
            "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d"}],
            **legacy_settings,
        }
    )
    result = parser.parse(
        "time,temperature,humidity\n2025-01-01,21.5,65",
        ParserContext("thing", "bucket/file.csv"),
    )
    assert result.observation_count == 2
    assert {
        ob["datastream_pos"]: ob["result_number"] for ob in result.observations
    } == {
        "temperature": 21.5,
        "humidity": 65,
    }


def test_headerless_csv_keeps_positional_datastreams_after_column_selection():
    parser = CsvParser(
        {
            "timestamp_columns": [{"column": 0, "format": "%Y-%m-%d"}],
            "pandas_read_csv": {"usecols": [0, 2], "duplicate": True},
        }
    )
    result = parser.parse("2025-01-01,ignored,42", ParserContext("thing", "file"))
    (observation,) = result.observations
    assert observation["datastream_pos"] == "1"
    assert observation["result_number"] == 42
