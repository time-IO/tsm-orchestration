#! /usr/bin/env python

import pytest
from timeio.parser import get_parser
from timeio.parser.mqtt_devices.campbell_cr6 import CampbellCr6Parser


def test_get_parser_mqtt_specific():
    parser = get_parser("campbell_cr6", None)
    assert isinstance(parser, CampbellCr6Parser)


def test_get_parser_invalid():
    with pytest.raises(NotImplementedError):
        get_parser("unknown_parser", None)


@pytest.mark.parametrize(
    "name", ["campbell_cr6", "chirpstack_generic", "quaesta", "ydoc_ml417"]
)
def test_predefined_device_rejects_settings(name):
    with pytest.raises(TypeError, match="fixed settings"):
        get_parser(name, {"timezone": "UTC"})
