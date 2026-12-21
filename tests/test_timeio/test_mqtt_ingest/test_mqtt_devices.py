#! /usr/bin/env python

from copy import deepcopy

import pytest
from datetime import datetime
from timeio.parser.mqtt_devices.campbell_cr6 import CampbellCr6Parser
from timeio.parser.mqtt_devices.chirpstack_generic import ChirpStackGenericParser
from timeio.parser.mqtt_devices.ydoc_ml_417 import YdocMl417Parser
from timeio.errors import ParsingError
from timeio.parser import ParserContext, get_parser


def test_campbell_parser_basic():
    parser = CampbellCr6Parser()
    raw = {
        "properties": {
            "loggerID": "CR6_18341",
            "observationNames": ["Batt_volt_Min", "PTemp"],
            "observations": {"2022-05-24T08:53:00Z": [11.9, 26.91]},
        }
    }
    obs = parser.do_parse(raw, origin="device/topic")
    assert len(obs) == 2
    assert obs[0].header == "Batt_volt_Min"
    assert obs[1].header == "PTemp"


def test_chirpstack_parser_basic():
    parser = ChirpStackGenericParser()
    raw = {
        "time": "2025-01-01T00:00:00Z",
        "object": {"temp": 20, "humidity": 50, "Data_time": "ignore_me"},
    }
    obs = parser.do_parse(raw, origin="chirp/test")
    assert len(obs) == 2
    assert all(o.header in ["temp", "humidity"] for o in obs)


def test_ydoc_ml417_parser_only_data_jsn():
    parser = YdocMl417Parser()
    assert parser.do_parse({"data": []}, origin="something") == []


def test_ydoc_ml417_parser_valid():
    parser = YdocMl417Parser()
    raw = {
        "data": [
            {
                "$ts": 250101000000,
                "MINVi": 1.0,
                "AVGVi": 3,
                "AVGCi": 100,
                "P1*": "0*T",
                "P2": "0*T",
                "P3": "0*T",
                "P4": "0*T",
            }
        ]
    }
    obs = parser.do_parse(raw, origin="data/jsn")
    assert len(obs) == 7
    assert isinstance(obs[0].timestamp, datetime)
    assert [o.header for o in obs] == list(YdocMl417Parser.HEADERS)
    assert obs[1].value == 3 and obs[1].header == "AVGVi"


def test_ydoc_ml417_parser_skips_null_values():
    parser = YdocMl417Parser()
    row = {"$ts": 250101000000, "MINVi": 1.0, "AVGVi": None, "AVGCi": 100}
    row.update({"P1*": "a", "P2": "b", "P3": float("nan"), "P4": "d"})
    obs = parser.do_parse({"data": [row]}, origin="data/jsn")
    assert [o.position for o in obs] == [0, 2, 3, 4, 6]


def test_campbell_parser_skips_null_values():
    parser = CampbellCr6Parser()
    raw = {
        "properties": {
            "observationNames": ["a", "b", "c"],
            "observations": {"2022-05-24T08:53:00Z": [11.9, None, float("nan")]},
        }
    }
    obs = parser.do_parse(raw, origin="device/topic")
    assert [(o.position, o.value) for o in obs] == [(0, 11.9)]


@pytest.mark.parametrize(
    "parser_type, raw, start, end",
    [
        (
            "campbell_cr6",
            {
                "properties": {
                    "loggerID": "CR6_18341",
                    "observationNames": ["Batt_volt_Min", "PTemp"],
                    "observations": {
                        "2022-05-24T08:54:00Z": [11.8, 26.95],
                        "2022-05-24T08:53:00Z": [11.9, 26.91],
                    },
                }
            },
            "2022-05-24T08:53:00+00:00",
            "2022-05-24T08:54:00+00:00",
        ),
        (
            "chirpstack_generic",
            {"time": "2025-01-01T00:00:00Z", "object": {"temp": 20}},
            "2025-01-01T00:00:00+00:00",
            "2025-01-01T00:00:00+00:00",
        ),
        (
            "ydoc_ml417",
            {
                "data": [
                    {
                        "$ts": 250101000000,
                        "MINVi": 1.0,
                        "AVGVi": 3,
                        "AVGCi": 100,
                        "P1*": "0*T",
                        "P2": "0*T",
                        "P3": "0*T",
                        "P4": "0*T",
                    },
                    {
                        "$ts": 250101001000,
                        "MINVi": 1.1,
                        "AVGVi": 3,
                        "AVGCi": 100,
                        "P1*": "0*T",
                        "P2": "0*T",
                        "P3": "0*T",
                        "P4": "0*T",
                    },
                ]
            },
            "2025-01-01T00:00:00",
            "2025-01-01T00:10:00",
        ),
        (
            "quaesta",
            {
                "stationID": "Site118",
                "loggerID": "QI-DL2200-SN-25100118",
                "type": "dataCRNS",
                "timestampISO8601": "2026-05-20T16:00:00Z",
                "timestampEpoch": 1779292800,
                "dataSelect": "p3t3h3n1e1s1w1w2",
                "recordNum": 4,
                "P1_mb": 929.2,
                "T1_degC": 26.6,
            },
            "2026-05-20T16:00:00+00:00",
            "2026-05-20T16:00:00+00:00",
        ),
    ],
)
def test_device_parsers_report_date_range(parser_type, raw, start, end):
    parser = get_parser(parser_type, None)
    origin = "mqtt_ingest/user/logger/data/jsn"
    original = deepcopy(raw)
    result = parser.parse(raw, ParserContext("thing-uuid", origin))
    assert raw == original
    assert result.observations
    assert result.start_date == start
    assert result.end_date == end


@pytest.mark.parametrize(
    "parser_type, raw, match",
    [
        ("campbell_cr6", {"properties": {"observations": {}}}, "observationNames"),
        ("chirpstack_generic", {"object": {"temp": 1}}, "'time' and 'object'"),
        ("chirpstack_generic", {"time": "t", "object": None}, "payload codec"),
        ("ydoc_ml417", {"foo": 1}, "'data'"),
        ("ydoc_ml417", {"data": None}, "'data' must be a list"),
        ("quaesta", [1, 2], "JSON object"),
        ("quaesta", {"type": "dataCRNS", "P1_mb": 1.0}, "timestampISO8601"),
        (
            "quaesta",
            {"type": "dataCRNS", "timestampISO8601": "yesterday"},
            "Invalid 'timestampISO8601'",
        ),
    ],
)
def test_device_parsers_raise_meaningful_error(parser_type, raw, match):
    parser = get_parser(parser_type, None)
    with pytest.raises(ParsingError, match=match):
        parser.do_parse(raw, "data/jsn")


@pytest.mark.parametrize(
    "parser_type, raw, origin, reason",
    [
        ("campbell_cr6", {"type": "Feature"}, "x", "'properties'"),
        ("ydoc_ml417", {"data": []}, "status", "'data/jsn'"),
        ("quaesta", {"type": "status"}, "x", "'status'"),
    ],
)
def test_device_parsers_report_ignored_reason(parser_type, raw, origin, reason):
    parser = get_parser(parser_type, None)
    result = parser.parse(raw, ParserContext("thing-uuid", origin))
    assert result.observations == []
    assert reason in result.ignored_reason


def test_parsers_count_skipped_parts():
    cr6 = CampbellCr6Parser()
    raw = {"properties": {"observationNames": ["a", "b"], "observations": {}}}
    raw["properties"]["observations"] = {"t1": [1, None, 3], "t2": [4]}
    result = cr6.parse(raw, ParserContext("thing", "x"))
    assert result.skipped_summary() == (
        "1 values without name, 1 empty values, 1 missing values"
    )

    ydoc = YdocMl417Parser()
    rows = [{"$ts": 230116110002, "$msg": "WDT;pr2_1"}, {}]
    result = ydoc.parse({"data": rows}, ParserContext("thing", "data/jsn"))
    assert result.skipped_summary() == "2 incomplete rows"
    assert result.ignored_reason is None


@pytest.mark.parametrize(
    "parser_type, raw, match",
    [
        ("campbell_cr6", [1], "JSON object"),
        (
            "campbell_cr6",
            {"properties": {"observationNames": "a", "observations": {}}},
            "must be a list",
        ),
        (
            "campbell_cr6",
            {"properties": {"observationNames": ["a"], "observations": {"t": 5}}},
            "list of values",
        ),
        (
            "ydoc_ml417",
            {"data": [{"$ts": "now", **{h: 1 for h in YdocMl417Parser.HEADERS}}]},
            "Invalid '\\$ts'",
        ),
        ("chirpstack_generic", {"time": None, "object": {"a": 1}}, "Invalid 'time'"),
        ("chirpstack_generic", {"time": "today", "object": {"a": 1}}, "ISO 8601"),
    ],
)
def test_device_parsers_raise_on_invalid_values(parser_type, raw, match):
    parser = get_parser(parser_type, None)
    with pytest.raises(ParsingError, match=match):
        parser.do_parse(raw, "data/jsn")


def test_reused_parser_diagnostics_are_independent_after_failures_and_ignored_messages():
    context = ParserContext("thing", "broker/topic")
    parser = get_parser("campbell_cr6")
    first = parser.parse(
        {
            "properties": {
                "observationNames": ["a", "b"],
                "observations": {"2025-01-01": [1, None]},
            }
        },
        context,
    )
    with pytest.raises(ParsingError):
        parser.parse({"properties": {}}, context)
    ignored = parser.parse({}, context)
    last = parser.parse(
        {
            "properties": {
                "observationNames": ["a"],
                "observations": {"2025-01-02": [2]},
            }
        },
        context,
    )
    assert first.skipped == {"empty values": 1}
    assert first.start_date == "2025-01-01T00:00:00"
    assert ignored.ignored_reason and not ignored.skipped
    assert not ignored.has_time_range
    assert last.ignored_reason is None and not last.skipped
    assert last.start_date == "2025-01-02T00:00:00"
