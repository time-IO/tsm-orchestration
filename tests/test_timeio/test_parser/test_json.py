#! /usr/bin/env python
# -*- coding: utf-8 -*-


import json
from pathlib import Path

import pandas as pd
import pytest

from timeio.common import ObservationResultType
from timeio.errors import ParsingError
from timeio.parser import JsonParser, ParserContext, get_parser

RAWDATA = """
{
"Datetime": "2025-08-12T13:01:23", // Messzeitpunkt (UTC, ISO 8601)
"Frame_count": 123, // Nachrichten-Sequenznummer, 0..65535
"Voltage": 3.6, // Batteriespannung [V]
"Firmware_version_ANALOG": 0, // Firmware-Version, 0..15
"Air_temperature": 25.51, // Umgebungstemperatur [°C]
"Relative_humidity": 45.23, // rel. Luftfeuchtigkeit [%rH]
"Electrical_voltage_1": 317, // Analogspannung Eingang #1 [μV]
"Electrical_voltage_2": 20, // Analogspannung Eingang #2 [μV]
"Electrical_voltage_3": 0, // Analogspannung Eingang #3 [μV]
// fehlt, da im Beispiel inaktiv: "Electrical_voltage_4": 0, // Analogspannung Eingang #4 [μV]
"Analog_input_voltage_range_1": 1, // Spannungsbereich Eingang #1
"Analog_input_voltage_range_2": 2, // Spannungsbereich Eingang #2
"Analog_input_voltage_range_3": 3, // Spannungsbereich Eingang #3
"Analog_input_voltage_range_4": 0 // Spannungsbereich Eingang #4
}
"""


def test_parsing():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "comment": "//",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(RAWDATA.strip(), "thing")

    assert df.columns.tolist() == [
        "Frame_count",
        "Voltage",
        "Firmware_version_ANALOG",
        "Air_temperature",
        "Relative_humidity",
        "Electrical_voltage_1",
        "Electrical_voltage_2",
        "Electrical_voltage_3",
        "Analog_input_voltage_range_1",
        "Analog_input_voltage_range_2",
        "Analog_input_voltage_range_3",
        "Analog_input_voltage_range_4",
    ]
    assert df.index.equals(pd.to_datetime(["2025-08-12 13:01:23"]))
    assert df["Frame_count"].tolist() == [123]
    assert df["Analog_input_voltage_range_4"].tolist() == [0]


MULTIDATECOLUMDATA = """
{
"Date": "2025-08-09",
"Time": "06:15:00",
"Frame_count": 123, ? Nachrichten-Sequenznummer, 0..65535
"Voltage": 3.6, ? Batteriespannung [V]
"Firmware_version_RAIN": 0, ? Firmware-Version, 0..15
"Air_temperature": 25.51, ? Umgebungstemperatur [°C]
"Relative_humidity": 45.23, ? rel. Luftfeuchtigkeit [%rH]
"Electrical_pulse_count_1": 0, ? Impulszählerwert Eingang #1
"Electrical_pulse_count_2": 10, ? Impulszählerwert Eingang #2
"Electrical_pulse_count_3": 3, ? Impulszählerwert Eingang #3
? fehlt, da im Beispiel inaktiv: "Electrical_pulse_count_4": 0, ? Impulszählerwert Eingang #4
"Pulse_count_active_status_1": 1, ? Impulszähler Eingang #1 aktiv?
"Pulse_count_active_status_2": 1, ? Impulszähler Eingang #2 aktiv?
"Pulse_count_active_status_3": 1, ? Impulszähler Eingang #3 aktiv?
"Pulse_count_active_status_4": 0 ? Impulszähler Eingang #4 aktiv?
}
"""


def test_multi_date_column_parsing():
    settings = {
        "timestamp_keys": [
            {"key": "Date", "format": "%Y-%m-%d"},
            {"key": "Time", "format": "%H:%M:%S"},
        ],
        "comment": "?",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(MULTIDATECOLUMDATA.strip(), "thing")

    assert df.columns.tolist() == [
        "Frame_count",
        "Voltage",
        "Firmware_version_RAIN",
        "Air_temperature",
        "Relative_humidity",
        "Electrical_pulse_count_1",
        "Electrical_pulse_count_2",
        "Electrical_pulse_count_3",
        "Pulse_count_active_status_1",
        "Pulse_count_active_status_2",
        "Pulse_count_active_status_3",
        "Pulse_count_active_status_4",
    ]
    assert df.index.equals(pd.to_datetime(["2025-08-09 06:15:00"]))
    assert df["Frame_count"].tolist() == [123]
    assert df["Pulse_count_active_status_4"].tolist() == [0]


NESTEDDATA = """
{
"Timestamp": { # UTC, date and time in separate fields
    "Date": "20240701",
    "Time": "123456"
    },
"Parameters": { # Nested Objekt with sensor data
    "Frame_count": 123, # Nachrichten-Sequenznummer, 0..65535
    "Voltage": 3.6, # Batteriespannung [V]
    "Firmware_version_SOIL": 0, # Firmware-Version, 0..15
    "Air_temperature": 25.51, # Umgebungstemperatur [°C]
    "Relative_humidity": 45.23, # rel. Luftfeuchtigkeit [%rH]
    "Soil_temperature_1": 15.5, # Bodentemperatur Sensor #1 [°C]
    "Soil_temperature_2": 14.7, # Bodentemperatur Sensor #2 [°C]
    "Soil_temperature_3": 13.1, # Bodentemperatur Sensor #3 [°C]
    "Soil_moisture_1": 12.3, # vol. Bodenwassergehalt Sensor #1 [Vol%]
    "Soil_moisture_2": 17.5, # vol. Bodenwassergehalt Sensor #2 [Vol%]
    "Soil_moisture_3": 18.1, # vol. Bodenwassergehalt Sensor #3 [Vol%]
    "Soil_permittivity_1": 2.3, # Permittivity Sensor #1
    "Soil_permittivity_2": 3.1, # Permittivity Sensor #2
    "Soil_permittivity_3": 4.0 # Permittivity Sensor #3
    }
}
"""


def test_nested_json_parsing():
    settings = {
        "timestamp_keys": [
            {"key": "Timestamp.Date", "format": "%Y%m%d"},
            {"key": "Timestamp.Time", "format": "%H%M%S"},
        ],
        "comment": "#",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(NESTEDDATA.strip(), "thing")

    assert df.columns.tolist() == [
        "Parameters.Frame_count",
        "Parameters.Voltage",
        "Parameters.Firmware_version_SOIL",
        "Parameters.Air_temperature",
        "Parameters.Relative_humidity",
        "Parameters.Soil_temperature_1",
        "Parameters.Soil_temperature_2",
        "Parameters.Soil_temperature_3",
        "Parameters.Soil_moisture_1",
        "Parameters.Soil_moisture_2",
        "Parameters.Soil_moisture_3",
        "Parameters.Soil_permittivity_1",
        "Parameters.Soil_permittivity_2",
        "Parameters.Soil_permittivity_3",
    ]
    assert df.index.equals(pd.to_datetime(["2024-07-01 12:34:56"]))
    assert df["Parameters.Frame_count"].tolist() == [123]
    assert df["Parameters.Soil_permittivity_3"].tolist() == [4.0]


# Note: the array data must be an array of objects (not an object with an array property)
# see also https://pandas.pydata.org/docs/reference/api/pandas.json_normalize.html
ARRAYDATA = """
[
    {
        "Datetime": "2025-01-01T00:00:00",
        "Frame_count": 123,
        "Voltage": 3.6,
        "Firmware_version_THL": 0,
        "Air_temperature": 25.51,
        "Relative_humidity": 45.23,
        "Illuminance": 123
    },
    {
        "Datetime": "2025-01-01T01:00:00",
        "Frame_count": 124,
        "Voltage": 3.55,
        "Firmware_version_THL": 0,
        "Air_temperature": 25.45,
        "Relative_humidity": 45.31,
        "Illuminance": 130
    },
    {
        "Datetime": "2025-01-01T02:00:00",
        "Frame_count": 125,
        "Voltage": 3.5,
        "Firmware_version_THL": 0,
        "Air_temperature": 25.37,
        "Relative_humidity": 45.27,
        "Illuminance": 128
    }
]
"""


def test_array_json_parsing():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
    }
    parser = JsonParser(settings)
    df = parser.do_parse(ARRAYDATA.strip(), "thing")

    assert df.columns.tolist() == [
        "Frame_count",
        "Voltage",
        "Firmware_version_THL",
        "Air_temperature",
        "Relative_humidity",
        "Illuminance",
    ]
    assert df.index.equals(
        pd.to_datetime(
            ["2025-01-01 00:00:00", "2025-01-01 01:00:00", "2025-01-01 02:00:00"]
        )
    )
    assert df["Frame_count"].tolist() == [123, 124, 125]
    assert df["Illuminance"].tolist() == [123, 130, 128]


UNIX_S_DATA = """
[
    {
        "Datetime": 1782856800,
        "value": 1
    },
    {
        "Datetime": 1782943200,
        "value": 2
    },
    {
        "Datetime": 1783029600,
        "value": 3
    }
]
"""


def test_unix_seconds_timestamp():
    settings = {
        "timestamp_keys": [
            {"key": "Datetime", "format": "UNIX_S"},
        ]
    }

    parser = JsonParser(settings)
    df = parser.do_parse(UNIX_S_DATA, "thing")

    expected_index = pd.DatetimeIndex(
        [
            "2026-06-30 22:00:00+00:00",
            "2026-07-01 22:00:00+00:00",
            "2026-07-02 22:00:00+00:00",
        ],
        tz="UTC",
    )

    assert df.index.equals(expected_index)
    assert df["value"].tolist() == [1, 2, 3]


UNIX_MS_DATA = """
[
    {
        "Datetime": 1782856800000,
        "value": 1
    },
    {
        "Datetime": 1782943200000,
        "value": 2
    },
    {
        "Datetime": 1783029600000,
        "value": 3
    }
]
"""


def test_unix_milliseconds_timestamp():
    settings = {
        "timestamp_keys": [
            {"key": "Datetime", "format": "UNIX_MS"},
        ]
    }

    parser = JsonParser(settings)
    df = parser.do_parse(UNIX_MS_DATA, "thing")

    expected_index = pd.DatetimeIndex(
        [
            "2026-06-30 22:00:00+00:00",
            "2026-07-01 22:00:00+00:00",
            "2026-07-02 22:00:00+00:00",
        ],
        tz="UTC",
    )

    assert df.index.equals(expected_index)
    assert df["value"].tolist() == [1, 2, 3]


LORAWAN_DATA = (Path(__file__).parent / "fixtures" / "lorawan.json").read_text(
    encoding="utf-8"
)


def test_measurement_key_extracts_nested_object():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "measurement_key": "object",
        "timezone": "UTC",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(LORAWAN_DATA.strip(), "thing")

    assert df.columns.tolist() == [
        "Firmware_version_THL",
        "Voltage",
        "Frame_count",
        "Illuminance",
        "Air_temperature",
        "Relative_humidity",
        "Datetime_valid",
        "Datetime_timezone",
    ]
    assert df["Voltage"].tolist() == [3.03]
    assert df["Frame_count"].tolist() == [1245]


def test_measurement_key_localizes_timezone():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "measurement_key": "object",
        "timezone": "UTC",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(LORAWAN_DATA.strip(), "thing")

    expected_index = pd.DatetimeIndex(["2025-01-13 23:15:11"], tz="UTC")
    assert df.index.equals(expected_index)


def test_missing_measurement_key_raises_parsing_error():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "measurement_key": "does_not_exist",
        "timezone": "UTC",
    }
    parser = JsonParser(settings)

    with pytest.raises(ParsingError, match="Measurement key"):
        parser.do_parse(LORAWAN_DATA.strip(), "thing")


def test_without_measurement_key_and_timezone_keeps_root_and_naive_index():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "comment": "//",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(RAWDATA.strip(), "thing")

    # unchanged behavior: no timezone configured -> naive index
    assert df.index.tz is None
    assert df.index.equals(pd.to_datetime(["2025-08-12 13:01:23"]))


def test_excluded_keys_removes_keys_from_root():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "comment": "//",
        "excluded_keys": ["Illuminance"],
    }
    parser = JsonParser(settings)
    df = parser.do_parse(RAWDATA.strip(), "thing")

    assert "Illuminance" not in df.columns


def test_excluded_keys_removes_keys_from_measurement_key_object():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "measurement_key": "object",
        "timezone": "UTC",
        "excluded_keys": ["Illuminance", "Datetime_valid"],
    }
    parser = JsonParser(settings)
    df = parser.do_parse(LORAWAN_DATA.strip(), "thing")

    assert "Illuminance" not in df.columns
    assert "Datetime_valid" not in df.columns
    assert "Voltage" in df.columns


def test_excluded_keys_on_array_data():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "excluded_keys": ["Illuminance"],
    }
    parser = JsonParser(settings)
    df = parser.do_parse(ARRAYDATA.strip(), "thing")

    assert "Illuminance" not in df.columns
    assert df["Frame_count"].tolist() == [123, 124, 125]


def test_without_excluded_keys_keeps_all_columns():
    settings = {
        "timestamp_keys": [{"key": "Datetime", "format": "%Y-%m-%dT%H:%M:%S"}],
        "comment": "//",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(RAWDATA.strip(), "thing")

    assert "Frame_count" in df.columns


LINA13_SENSOR_DATA = (
    Path(__file__).parent / "fixtures" / "lina13_sensor.json"
).read_text(encoding="utf-8")


def test_lina13_measurement_key_with_unix_ms_timestamp_per_row():
    settings = {
        "measurement_key": "data",
        "timestamp_keys": [{"key": "ts", "format": "UNIX_MS"}],
        "timezone": "UTC",
    }
    parser = JsonParser(settings)
    df = parser.do_parse(LINA13_SENSOR_DATA.strip(), "thing")

    # root-level metadata (proband-id, sensor-id, calib-*) must be gone
    assert "proband-id" not in df.columns
    assert "sensor-id" not in df.columns
    assert "calib-no2" not in df.columns

    # nested "values" object flattened into separate columns
    assert "values.accel_x" in df.columns
    assert "values.ambient_light" in df.columns

    # each of the 10 rows keeps its own individual, millisecond-precise timestamp
    assert len(df) == 10
    assert df.index.tz is not None
    assert str(df.index.tz) == "UTC"
    assert df.index[0] == pd.Timestamp("2022-07-18 08:39:40.721", tz="UTC")
    assert df.index[-1] == pd.Timestamp("2022-07-18 08:39:37.616", tz="UTC")

    # spot-check values: accel rows keep their values, ambient_light rows are NaN there
    assert df["values.accel_x"].iloc[0] == -0.337
    assert pd.isna(df["values.accel_x"].iloc[2])
    assert df["values.ambient_light"].iloc[2] == 138.9


def test_json_range_uses_only_emitted_values_and_is_independent_of_order():
    parser = get_parser("json", {"timezone": "UTC"})
    raw = json.dumps(
        [
            {"Datetime": f"2025-01-0{day}T00:00:00", "value": value}
            for day, value in [(3, 3), (4, None), (1, 1), (2, 2)]
        ]
    )
    result = parser.parse(raw, ParserContext("thing", "bucket/file"))
    assert result.row_count == 4
    assert result.observation_count == 3
    assert result.start_date == "2025-01-01T00:00:00+00:00"
    assert result.end_date == "2025-01-03T00:00:00+00:00"


def test_json_boolean_uses_observation_boolean_field():
    result = get_parser("json").parse(
        '{"Datetime":"2025-01-01T00:00:00","flag":false}',
        ParserContext("thing", "bucket/file"),
    )
    (ob,) = result.observations
    assert ob["result_type"] == ObservationResultType.Bool
    assert ob["result_boolean"] is False
    assert "result_number" not in ob


def test_json_nullable_boolean_preserves_type_and_skips_null():
    raw = json.dumps(
        [
            {"Datetime": f"2025-01-0{day}T00:00:00", "flag": flag}
            for day, flag in enumerate([True, None, False], start=1)
        ]
    )
    result = get_parser("json").parse(raw, ParserContext("thing", "bucket/file"))

    first, last = result.observations
    for ob in result.observations:
        assert ob["result_type"] == ObservationResultType.Bool
        assert "result_number" not in ob
    assert first["result_boolean"] is True
    assert first["result_time"] == "2025-01-01T00:00:00"
    assert last["result_boolean"] is False
    assert last["result_time"] == "2025-01-03T00:00:00"
