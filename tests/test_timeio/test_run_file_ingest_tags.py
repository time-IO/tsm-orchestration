#!/usr/bin/env python3

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from timeio.feta import ObjectNotFound
from timeio.parser import ParserResult, get_parser
from run_file_ingest import ParserJobHandler

CURRENT = "current-parser-uuid"
OLD = "old-parser-uuid"


def make_pobj(uuid, type_name="csv"):
    return SimpleNamespace(
        uuid=uuid,
        file_parser_type=SimpleNamespace(name=type_name),
        params={"encoding": "utf-8", "delimiter": ","},
    )


def make_message():
    return {"EventName": "s3:ObjectCreated:Put", "Key": "bucket/data.csv"}


class Setup:
    """Handler with everything around `act()` replaced by mocks."""

    def __init__(self):
        self.current = make_pobj(CURRENT)
        self.thing = SimpleNamespace(
            uuid="thing-uuid",
            s3_store=SimpleNamespace(
                file_parser_id=1,
                filename_pattern="*.csv",
                file_parser=self.current,
            ),
            project=SimpleNamespace(database=SimpleNamespace(schema="schema")),
        )
        self.parser = MagicMock()
        self.parser.is_binary = False
        self.parser.parse.return_value = ParserResult(
            [{"result": 1}], start_date="2026-01-01", end_date="2026-01-02", row_count=3
        )

        self.handler = ParserJobHandler.__new__(ParserJobHandler)
        self.handler.dsmdb_dsn = "dsn"
        self.handler.pub_topic = "data_parsed"
        self.handler.mqtt_qos = 1
        self.handler.mqtt_client = MagicMock()
        self.handler.dbapi = MagicMock()
        self.handler.read_file = MagicMock(return_value="a,b")
        self.handler.set_tags = MagicMock()
        self.handler.get_parser_tags = MagicMock(return_value=None)


@pytest.fixture
def setup():
    s = Setup()
    with patch("run_file_ingest.Thing") as thing, patch(
        "run_file_ingest.FileParser"
    ) as file_parser, patch(
        "run_file_ingest.get_parser", return_value=s.parser
    ) as get_parser, patch(
        "run_file_ingest.journal"
    ) as journal:
        thing.from_s3_bucket_name.return_value = s.thing
        s.Thing, s.FileParser, s.get_parser, s.journal = (
            thing,
            file_parser,
            get_parser,
            journal,
        )
        yield s


def test_upload_without_tag_uses_current_parser(setup):
    setup.handler.act(make_message(), MagicMock())

    setup.FileParser.from_uuid.assert_not_called()
    assert setup.parser.parse.call_args.args[1].parser_uuid == CURRENT
    setup.handler.set_tags.assert_called_once_with(
        "bucket", "data.csv", CURRENT, "successful"
    )


def test_upload_with_tag_uses_the_parser_from_the_tag(setup):
    setup.handler.get_parser_tags.return_value = {"parser_id": OLD}
    setup.FileParser.from_uuid.return_value = make_pobj(OLD, "json")

    setup.handler.act(make_message(), MagicMock())

    setup.FileParser.from_uuid.assert_called_once_with(OLD, dsn="dsn")
    assert setup.get_parser.call_args.args[0] == "json"
    assert setup.parser.parse.call_args.args[1].parser_uuid == OLD
    setup.handler.set_tags.assert_called_once_with(
        "bucket", "data.csv", OLD, "successful"
    )


def test_missing_parser_from_the_tag_falls_back_to_current_and_warns(setup):
    setup.handler.get_parser_tags.return_value = {"parser_id": OLD}
    setup.FileParser.from_uuid.side_effect = ObjectNotFound("gone")

    setup.handler.act(make_message(), MagicMock())

    assert setup.get_parser.call_args.args[0] == "csv"
    assert setup.parser.parse.call_args.args[1].parser_uuid == CURRENT
    setup.handler.set_tags.assert_called_once_with(
        "bucket", "data.csv", CURRENT, "successful"
    )
    setup.journal.warning.assert_called_once()
    assert OLD in setup.journal.warning.call_args.args[0]


def test_empty_result_skips_storage_and_publication(setup):
    setup.parser.parse.return_value = ParserResult([], row_count=0)
    setup.handler.act(make_message(), MagicMock())
    setup.handler.dbapi.upsert_observations_and_datastreams.assert_not_called()
    setup.handler.mqtt_client.publish.assert_not_called()
    setup.journal.warning.assert_called_once()


def test_stored_file_without_range_is_tagged_but_not_published(setup):
    setup.parser.parse.return_value = ParserResult([{"result_number": 1}], row_count=1)
    setup.handler.act(make_message(), MagicMock())
    setup.handler.dbapi.upsert_observations_and_datastreams.assert_called_once()
    setup.handler.set_tags.assert_called_once_with(
        "bucket", "data.csv", CURRENT, "successful"
    )
    setup.handler.mqtt_client.publish.assert_not_called()


def test_csv_upload_stores_observations_and_publishes_their_range(setup):
    setup.get_parser.side_effect = get_parser
    setup.current.params.update(
        timestamp_columns=[{"column": 0, "format": "%Y-%m-%d"}], timezone="UTC"
    )
    setup.handler.read_file.return_value = "2026-01-03,3\n2026-01-01,1\n2026-01-04,"
    setup.handler.act(make_message(), MagicMock())

    setup.handler.read_file.assert_called_once_with(
        "bucket", "data.csv", "utf-8", False
    )
    store = setup.handler.dbapi.upsert_observations_and_datastreams
    store.assert_called_once()
    thing, observations = store.call_args.args
    assert thing == "thing-uuid"
    assert [ob["result_number"] for ob in observations] == [3, 1]
    metadata = json.loads(observations[0]["parameters"])
    assert metadata["origin"] == "bucket/data.csv"
    assert metadata["parser_id"] == CURRENT
    assert (
        "Data rows: 3 | Stored observations: 2" in setup.journal.info.call_args.args[0]
    )
    publish = setup.handler.mqtt_client.publish
    publish.assert_called_once()
    assert json.loads(publish.call_args.kwargs["payload"]) == {
        "thing_uuid": thing,
        "file": "bucket/data.csv",
        "start_date": "2026-01-01T00:00:00+00:00",
        "end_date": "2026-01-03T00:00:00+00:00",
    }
