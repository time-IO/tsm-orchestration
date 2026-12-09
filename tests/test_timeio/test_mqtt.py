#!/usr/bin/env python3

import pytest
from paho.mqtt.client import MQTTMessage
from unittest.mock import MagicMock

from timeio.mqtt import AbstractHandler, get_topic_filter


class RecordingHandler(AbstractHandler):
    def __init__(self, topics=None):
        super().__init__(
            topics=["test/topic"] if topics is None else topics,
            mqtt_broker="broker:1883",
            mqtt_user="user",
            mqtt_password="pw",
            mqtt_client_id="cid",
            mqtt_qos=1,
            mqtt_clean_session=True,
        )
        self.received = []

    def act(self, content, message):
        self.received.append(content)


def make_message(payload: bytes) -> MQTTMessage:
    msg = MQTTMessage(topic=b"test/topic")
    msg.payload = payload
    return msg


def test_on_message_passes_decoded_json_to_act():
    handler = RecordingHandler()
    handler.on_message(None, None, make_message(b'{"thing": "abc"}'))
    assert handler.received == [{"thing": "abc"}]


def test_on_message_drops_non_utf8_payload_without_exiting():
    handler = RecordingHandler()
    handler.on_message(None, None, make_message(b"\xff\xfe\x00binary"))
    assert handler.received == []


def test_on_message_keeps_running_after_non_utf8_payload():
    handler = RecordingHandler()
    handler.on_message(None, None, make_message(b"\xff\xfe"))
    handler.on_message(None, None, make_message(b'"next"'))
    assert handler.received == ["next"]


def test_on_message_exits_on_unhandled_error_in_act():
    class FailingHandler(RecordingHandler):
        def act(self, content, message):
            raise RuntimeError("boom")

    handler = FailingHandler()
    with pytest.raises(SystemExit):
        handler.on_message(None, None, make_message(b"{}"))


def make_handler(topics):
    class H(RecordingHandler):
        def __init__(self):
            AbstractHandler.__init__(
                self,
                topics=topics,
                mqtt_broker="broker:1883",
                mqtt_user="user",
                mqtt_password="pw",
                mqtt_client_id="cid",
                mqtt_qos=1,
                mqtt_clean_session=True,
            )
            self.received = []

    handler = H()
    handler.mqtt_client = MagicMock()
    handler.mqtt_client.subscribe.side_effect = [
        (0, i) for i in range(1, 10)
    ]  # (result, mid), one per call
    return handler


def test_single_topic_as_text_is_subscribed_as_before():
    handler = make_handler(["a/b"])

    handler.on_connect(handler.mqtt_client, None, None, 0)

    calls = [c.args for c in handler.mqtt_client.subscribe.call_args_list]
    assert calls[0] == ("a/b", 1)


def test_all_topics_of_a_list_are_subscribed_with_the_handler_qos():
    handler = make_handler(["a/b", "c/d"])

    handler.on_connect(handler.mqtt_client, None, None, 0)

    calls = [c.args for c in handler.mqtt_client.subscribe.call_args_list]
    assert ("a/b", 1) in calls
    assert ("c/d", 1) in calls


def test_each_subscription_is_registered_for_logging():
    handler = make_handler(["a/b", "c/d"])

    handler.on_connect(handler.mqtt_client, None, None, 0)

    assert set(handler._mid_to_topic.values()) >= {"a/b", "c/d"}


@pytest.mark.parametrize("topics", ["a/b", [], ["a/b", ""]])
def test_invalid_topics_are_rejected(topics):
    with pytest.raises(ValueError):
        make_handler(topics)


def test_healthcheck_topic_is_still_subscribed():
    handler = make_handler(["a/b", "c/d"])

    handler.on_connect(handler.mqtt_client, None, None, 0)

    calls = [c.args for c in handler.mqtt_client.subscribe.call_args_list]
    assert (handler._healthcheck_topic, 0) in calls


def test_shared_subscriptions_are_used_verbatim_but_healthchecks_stay_individual():
    topics = [
        "$share/file-ingest-triggered/object_storage_notification_triggered",
        "$share/file-ingest-triggered/reparse_files_triggered",
    ]
    handler = make_handler(topics)

    # Reconnects must restore the same shared subscriptions.
    for _ in range(2):
        handler.mqtt_client.subscribe.reset_mock()
        handler.on_connect(handler.mqtt_client, None, None, 0)
        calls = [c.args for c in handler.mqtt_client.subscribe.call_args_list]
        assert calls == [(t, 1) for t in topics] + [(handler._healthcheck_topic, 0)]
        assert set(handler._mid_to_topic.values()) >= set(topics)


def test_shared_replicas_have_distinct_client_and_healthcheck_ids(monkeypatch):
    topics = ["$share/ingest/test/topic"]
    monkeypatch.setattr("timeio.mqtt.socket.gethostname", lambda: "replica-1")
    first = RecordingHandler(topics)
    monkeypatch.setattr("timeio.mqtt.socket.gethostname", lambda: "replica-2")
    second = RecordingHandler(topics)

    assert first.mqtt_client_id == "cid-replica-1"
    assert second.mqtt_client_id == "cid-replica-2"
    assert first.mqtt_client._client_id == b"cid-replica-1"
    assert second.mqtt_client._client_id == b"cid-replica-2"
    assert first._healthcheck_topic != second._healthcheck_topic


def test_without_shared_topics_client_identity_is_unchanged():
    handler = RecordingHandler()
    assert handler.mqtt_client_id == "cid"
    assert handler.mqtt_client._client_id == b"cid"


def test_shared_topic_does_not_enable_manual_ack_by_default():
    handler = RecordingHandler(["$share/workers/test/topic"])
    assert handler.manual_ack is False
    assert handler.mqtt_client._manual_ack is False


def test_mixed_topics_detect_shared_subscription_and_preserve_ordinary_topic(
    monkeypatch,
):
    monkeypatch.setattr("timeio.mqtt.socket.gethostname", lambda: "replica")
    handler = make_handler(["ordinary/topic", "$share/workers/test/topic"])
    handler.on_connect(handler.mqtt_client, None, None, 0)

    assert handler.mqtt_client_id == "cid-replica"
    calls = [c.args for c in handler.mqtt_client.subscribe.call_args_list]
    assert calls[:2] == [("ordinary/topic", 1), ("$share/workers/test/topic", 1)]


def test_shared_subscription_preserves_original_message_topic():
    handler = RecordingHandler(["$share/ingest/test/topic"])
    handler.act = MagicMock()
    message = make_message(b'{"thing": "abc"}')

    handler.on_message(None, None, message)

    handler.act.assert_called_once_with({"thing": "abc"}, message)
    assert message.topic == "test/topic"


@pytest.mark.parametrize(
    "subscription, topic_filter",
    [
        ("ordinary/topic", "ordinary/topic"),
        ("$share/group/a/b", "a/b"),
        ("$share/group/a/+/c/#", "a/+/c/#"),
    ],
)
def test_topic_filter_removes_only_the_shared_prefix(subscription, topic_filter):
    assert get_topic_filter(subscription) == topic_filter
