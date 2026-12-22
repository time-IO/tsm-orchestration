#! /usr/bin/env python
# -*- coding: utf-8 -*-

import json
import pytest
from unittest.mock import patch
from .conf import CONTENT, mock_thing, mock_response

from timeio import ext_api


def test_no_https_error(mock_thing):
    settings = {"endpoint_uri": "http://endpoint_uri", "api_key": "enc_api_key"}
    thing = mock_thing(settings)
    syncer = ext_api.TtnApiSyncer()
    with pytest.raises(ext_api.NoHttpsError) as r:
        syncer.fetch_api_data(thing, CONTENT)


@pytest.mark.parametrize(
    "value, expected", [(1, 0), (1.1, 0), ("string", 1), ({"key": "val"}, 2), (True, 3)]
)
def test_ttn_dynamic_parameter_mapping(value, expected):
    assert ext_api.dynamic_parameter_mapping(value) == expected


def test_ttn_dynamic_parameter_mapping_invalid():
    with pytest.raises(ext_api.ExtApiRequestError):
        ext_api.dynamic_parameter_mapping([1, 2])


@patch("timeio.ext_api.request_with_handling")
@patch("timeio.ext_api.decrypt", return_value="dec_api_key")
@patch("timeio.ext_api.get_crypt_key", return_value="secret")
@patch("timeio.ext_api.json.loads", side_effect=json.loads)
def test_ttn_fetch_api_data(
    mock_json_loads, mock_get_key, mock_decrypt, mock_request, mock_thing, mock_response
):
    raw_json = "\n".join(
        [
            json.dumps(
                {
                    "result": {
                        "uplink_message": {
                            "received_at": "2025-01-01T00:00:00.000000000Z",
                            "decoded_payload": {
                                "param1": 1.1,
                                "param2": "result",
                            },
                        }
                    }
                }
            )
        ]
    )

    mock_request.return_value = mock_response(text=raw_json)
    settings = {"endpoint_uri": "https://endpoint_uri", "api_key": "enc_api_key"}
    thing = mock_thing(settings)
    data = ext_api.TtnApiSyncer().fetch_api_data(thing, CONTENT)
    mock_decrypt.assert_called_once_with("enc_api_key", "secret")
    mock_request.assert_called_once()
    mock_request.assert_called_once_with(
        "GET",
        "https://endpoint_uri",
        headers={"Authorization": "Bearer dec_api_key", "Accept": "text/event-stream"},
    )
    assert "response" in data
    assert isinstance(data["response"], list)
    assert data["url"] == "https://endpoint_uri"


def test_ttn_do_parse():
    api_response = {
        "response": [
            {
                "result": {
                    "uplink_message": {
                        "received_at": "2025-01-01T00:00:00.000000000Z",
                        "decoded_payload": {
                            "param1": 1.1,
                            "param2": "result",
                        },
                    }
                }
            },
            {
                "result": {
                    "uplink_message": {
                        "received_at": "2025-01-01T01:00:00.000000000Z",
                        "decoded_payload": {
                            "param1": 1,
                            "param2": "result",
                        },
                    }
                }
            },
        ],
        "url": "https://api.ttn.test",
    }
    parsed = ext_api.TtnApiSyncer().do_parse(api_response)
    assert len(parsed) == 4
    obs = parsed[0]
    assert json.loads(obs["parameters"])["origin"] == api_response["url"]
    assert "result_number" in obs


def test_ttn_cleanup_json():
    raw = '{"a":1}\n{"b":2}\n'
    expected = '[{"a":1},{"b":2}]'
    result = ext_api.TtnApiSyncer.cleanup_json(raw)
    assert result == expected


def test_ttn_cleanup_json_skips_empty_lines():
    raw = '\n{"a":1}\n\n{"b":2}\n'
    expected = '[{"a":1},{"b":2}]'
    result = ext_api.TtnApiSyncer.cleanup_json(raw)
    assert result == expected


def test_ttn_cleanup_json_empty_input():
    result = ext_api.TtnApiSyncer.cleanup_json("")
    assert result == "[]"


@pytest.fixture
def fetch_ttn(mock_thing, mock_response):
    thing = mock_thing({"endpoint_uri": "https://ttn.test", "api_key": "encrypted"})

    def fetch(text, redirected=False):
        response = mock_response(text=text)
        response.history = []
        response.request.url = thing.ext_api.settings["endpoint_uri"]
        if redirected:
            initial = mock_response(status_code=302)
            initial.request.url = "https://ttn.test/?token=secret"
            response.history = [initial]
            response.request.url = "https://ttn.test/console/"
        with (
            patch("timeio.ext_api.get_crypt_key"),
            patch("timeio.ext_api.decrypt", return_value="key"),
            patch(
                "timeio.ext_api.request_with_handling",
                return_value=response,
            ),
        ):
            return ext_api.TtnApiSyncer().fetch_api_data(thing, CONTENT)

    return fetch


def test_ttn_console_response(fetch_ttn):
    with pytest.raises(ext_api.ExtApiRequestError, match="Storage Integration") as exc:
        fetch_ttn("<!doctype html><title>Console</title>", redirected=True)
    assert "/ (302) -> /console/ (200)" in exc.value.msg
    assert "secret" not in exc.value.msg


def test_ttn_partial_decode(fetch_ttn):
    raw = '{"result":{"uplink_message":{"frm_payload":"AQ=="}}}'
    decoded = '{"result":{"uplink_message":{"received_at":"2026-12-22T11:24:10Z","decoded_payload":{"Temp_C":5.04}}}}'
    with pytest.raises(ext_api.ExtApiPartialResult, match="Skipped 1 of 2") as exc:
        fetch_ttn(f"{raw}\r\n\r\n{decoded}\r\n")
    observations = ext_api.TtnApiSyncer().do_parse(exc.value.data)
    assert [obs["result_number"] for obs in observations] == [5.04]


def test_ttn_no_decoded_uplinks(fetch_ttn):
    with pytest.raises(ext_api.ExtApiRequestError, match="decoded_payload"):
        fetch_ttn('{"result":{"uplink_message":{"decoded_payload":null}}}')
