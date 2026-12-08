#!/usr/bin/env python3
"""Exercise real container hostnames and shared subscriptions in mqtt-service-test."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
from queue import Empty, Queue
import socket
import subprocess
import threading
import time
import uuid

import paho.mqtt.client as mqtt

SERVICES = (
    "worker-file-ingest",
    "worker-file-ingest-triggered",
    "worker-run-qaqc",
    "worker-run-qc-triggered",
)
TIMEOUT = 30


def run_probe():
    """Run inside a disposable worker container, using the real MQTT handler."""
    from timeio.mqtt import AbstractHandler

    class Probe(AbstractHandler):
        def __init__(self):
            super().__init__(
                topics=json.loads(os.environ["MQTT_TEST_TOPICS"]),
                mqtt_broker=os.environ["MQTT_BROKER"],
                mqtt_user=os.environ["MQTT_USER"],
                mqtt_password=os.environ["MQTT_PASSWORD"],
                mqtt_client_id=os.environ["MQTT_CLIENT_ID"],
                mqtt_qos=int(os.environ["MQTT_QOS"]),
                mqtt_clean_session=os.environ["MQTT_CLEAN_SESSION"].lower() == "true",
            )
            self.pending_subscriptions = len(self.topics) + 1

        def report(self, event, **data):
            self.mqtt_client.publish(
                os.environ["MQTT_TEST_RESULTS"],
                json.dumps(
                    dict(
                        event=event,
                        client_id=self.mqtt_client_id,
                        hostname=socket.gethostname(),
                        **data,
                    )
                ),
                qos=1,
            )

        def on_subscribe(self, client, userdata, mid, granted_qos):
            super().on_subscribe(client, userdata, mid, granted_qos)
            if any(qos >= 128 for qos in granted_qos):
                self.report("error", reason="Subscription rejected")
                return
            self.pending_subscriptions -= 1
            if self.pending_subscriptions == 0:
                self.report("ready")

        def on_message(self, client, userdata, message):
            super().on_message(client, userdata, message)
            if message.topic == self._healthcheck_topic:
                self.report("health", topic=message.topic)

        def act(self, content, message):
            self.report("processed", topic=message.topic, job=content["job"])

    probe = Probe()
    # The coordinator sends health pings explicitly, so no background ping
    # threads can introduce unrelated reports while a batch is being checked.
    probe.mqtt_client.connect(probe.mqtt_host, probe.mqtt_port)
    probe.mqtt_client.loop_forever()


def compose(*args):
    root = Path(__file__).resolve().parents[3]
    return subprocess.run(
        ["bash", str(root / "dc.sh"), *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    ).stdout


def receive(events, count):
    deadline = time.monotonic() + TIMEOUT
    received = []
    while len(received) < count:
        try:
            event = events.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            raise AssertionError(f"Expected {count} reports, received {received}")
        assert event["event"] != "error", event
        received.append(event)
    return received


def assert_no_extra_reports(events):
    try:
        event = events.get(timeout=1)
    except Empty:
        return
    raise AssertionError(f"Unexpected duplicate or late report: {event}")


def publish(client, topic, payload):
    info = client.publish(topic, json.dumps(payload), qos=1)
    info.wait_for_publish(timeout=TIMEOUT)
    assert info.is_published(), f"Publish to {topic} timed out"


def check_batch(client, events, topics, client_ids, label):
    expected = Counter()
    for topic in topics:
        for i in range(10):
            job = f"{label}-{i}"
            expected[topic, job] += 1
            publish(client, topic, {"job": job})
    reports = receive(events, sum(expected.values()))
    assert all(r["event"] == "processed" for r in reports), reports
    assert Counter((r["topic"], r["job"]) for r in reports) == expected, reports
    assert {r["client_id"] for r in reports} == client_ids, reports
    assert_no_extra_reports(events)


def check_service(service, environment):
    namespace = f"ci/shared-subscriptions/{uuid.uuid4().hex}"
    configured_topics = [environment["TOPIC"]]
    if service == "worker-file-ingest-triggered":
        configured_topics.append(environment["TOPIC_REPARSE_FILES"])
    topics = [f"{namespace}/topic-{i}" for i in range(len(configured_topics))]
    subscriptions = []
    for configured, topic in zip(configured_topics, topics):
        # Compose config retains $$ escaping; containers receive a single $.
        configured = configured.replace("$$", "$")
        marker, group, _ = configured.split("/", 2)
        assert marker == "$share" and group, (service, configured)
        subscriptions.append(f"$share/{group}/{topic}")
    result_topic = f"{namespace}/results"
    events = Queue()
    subscribed = threading.Event()
    subscription_failed = threading.Event()
    client = mqtt.Client(client_id=f"shared-test-{uuid.uuid4().hex}")
    client.username_pw_set(environment["MQTT_USER"], environment["MQTT_PASSWORD"])

    def on_connect(client, userdata, flags, rc):
        if rc != 0:
            subscription_failed.set()
            subscribed.set()
            return
        client.subscribe(result_topic, qos=1)

    def on_subscribe(client, userdata, mid, granted_qos):
        if any(qos >= 128 for qos in granted_qos):
            subscription_failed.set()
        subscribed.set()

    def on_message(client, userdata, message):
        events.put(json.loads(message.payload))

    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    containers = []
    try:
        client.connect(os.environ.get("MQTT_SERVICE_TEST_HOST", "docker"), 1883)
        client.loop_start()
        assert subscribed.wait(TIMEOUT), "Results subscription timed out"
        assert not subscription_failed.is_set(), "Results subscription rejected"
        ready = []
        for i in range(2):
            name = f"mqtt-shared-test-{uuid.uuid4().hex}"
            containers.append(name)
            compose(
                "run",
                "--detach",
                "--rm",
                "--no-deps",
                "--name",
                name,
                "-T",
                "-e",
                f"MQTT_TEST_TOPICS={json.dumps(subscriptions)}",
                "-e",
                f"MQTT_TEST_RESULTS={result_topic}",
                "--entrypoint",
                "python3",
                service,
                "-u",
                "-c",
                Path(__file__).read_text(),
                "--probe",
            )
            report = receive(events, 1)[0]
            assert report["event"] == "ready", report
            ready.append(report)
            if i == 0:
                # The same shared topic also works before adding a second replica.
                check_batch(client, events, topics, {report["client_id"]}, "single")
        assert all(r["event"] == "ready" for r in ready), ready
        ids = {r["client_id"] for r in ready}
        assert len(ids) == 2, f"Replicas have colliding client IDs: {ready}"
        assert len({r["hostname"] for r in ready}) == 2, ready
        for report in ready:
            assert report["client_id"] == (
                f"{environment['MQTT_CLIENT_ID']}-{report['hostname']}"
            ), report

        check_batch(client, events, topics, ids, "initial")

        # Health checks must reach their own replica, never the shared work group.
        for client_id in ids:
            publish(client, f"health/{client_id}/ping", {"ping": "integration"})
        health = receive(events, 2)
        assert all(r["event"] == "health" for r in health), health
        assert {r["client_id"] for r in health} == ids, health
        assert all(r["topic"] == f"health/{r['client_id']}/ping" for r in health)
        assert_no_extra_reports(events)

        # Restart the same container: hostname/ID and shared subscriptions persist.
        subprocess.run(
            ["docker", "restart", containers[0]],
            check=True,
            capture_output=True,
            timeout=60,
        )
        restarted = receive(events, 1)[0]
        assert restarted["event"] == "ready", restarted
        assert restarted in ready, (restarted, ready)
        check_batch(client, events, topics, ids, "restarted")
        print(f"{service}: distinct IDs, shared work, health checks and restart OK")
    finally:
        client.disconnect()
        client.loop_stop()
        for name in containers:
            # Only remove the disposable probe containers created by this test.
            subprocess.run(
                ["docker", "rm", "--force", name],
                capture_output=True,
                timeout=30,
            )


def main():
    services = json.loads(compose("config", "--format", "json"))["services"]
    for service in SERVICES:
        environment = services[service]["environment"]
        check_service(service, environment)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--probe", action="store_true", help="Run inside a worker container"
    )
    args = parser.parse_args()
    if args.probe:
        run_probe()
    else:
        main()
