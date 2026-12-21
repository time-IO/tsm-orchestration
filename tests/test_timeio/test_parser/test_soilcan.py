from pathlib import Path
from unittest.mock import patch

import pytest

from timeio.parser import ParserContext, get_parser
from timeio.parser.soilcan_parser import SoilcanParser


@pytest.fixture(scope="module")
def soilcan_data():
    return (Path(__file__).parent / "fixtures" / "000_20230824T000020.DBD").read_bytes()


@pytest.mark.parametrize(
    "type,expected",
    [
        ("operating-parameters", [0.0, 0.0, 1.0, 24.0, 6.71]),
        ("sensor-data", [-72.9, -67.1, -413.0, 999.8, -123.5]),
        ("weighing-data", [11.2, 2956.3, 28.6, 3059.8, 0.8]),
    ],
)
def test_parse_soilcan_data(type, expected, soilcan_data):
    parser = SoilcanParser({"type": type, "header": False})
    df = parser.do_parse(soilcan_data, "project", "thing")
    assert df.iloc[0, :5].astype(float).to_list() == expected


@pytest.mark.parametrize(
    "type,expected",
    [
        (
            "operating-parameters",
            ["WasserUnten (State)", "WasserOben (State)", "Spg-12V (State)"],
        ),
        (
            "sensor-data",
            ["L_1_TS1_M_030 (hPa)", "L_1_TS1_M_050 (hPa)", "L_1_TS1_M_140 (hPa)"],
        ),
        (
            "weighing-data",
            ["L_1_WAG_D_000 (Kg)", "L_1_WAG_L_000 (Kg)", "L_2_WAG_D_000 (Kg)"],
        ),
    ],
)
def test_parse_soilcan_header(type, expected, soilcan_data):
    parser = SoilcanParser({"type": type, "header": True})
    df = parser.do_parse(soilcan_data, "project", "thing")
    assert df.columns[:3].to_list() == expected


def test_binary_file_contract():
    parser = get_parser("soilcan", {"type": "sensor-data", "header": True})
    assert parser.is_binary
    decoded = "\n".join(f"time,value\n2025/01/01 01:00:00.000,{n}" for n in range(3))
    with patch.object(parser, "_dump_data", return_value=decoded) as dump:
        result = parser.parse(
            b"binary-input",
            ParserContext("thing", "bucket/file", "schema", "parser-id"),
        )
    dump.assert_called_once_with(b"binary-input")
    assert result.row_count == result.observation_count == 1
    assert result.observations[0]["result_number"] == 1
    assert result.start_date == result.end_date == "2025-01-01T01:00:00+01:00"
