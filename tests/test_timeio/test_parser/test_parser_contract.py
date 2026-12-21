import pytest

from timeio.parser import get_parser


@pytest.mark.parametrize(
    "name", ["campbell_cr6", "chirpstack_generic", "quaesta", "ydoc_ml417"]
)
def test_predefined_device_rejects_settings(name):
    with pytest.raises(TypeError, match="fixed settings"):
        get_parser(name, {"timezone": "UTC"})
