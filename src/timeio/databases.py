#!/usr/bin/env python3
from __future__ import annotations

import json
import logging
import time
import urllib.request
from functools import partial
from typing import Any, Callable, Literal
from datetime import datetime, timezone

import psycopg
import requests
from psycopg import Connection, conninfo

from timeio.typehints import TimestampT

logger = logging.getLogger(__name__)


class Database:
    name = "database"

    def __init__(self, dsn: str):
        self.info = conninfo.conninfo_to_dict(dsn)
        self.info.pop("password")
        self.__dsn = dsn
        self.ping()

    @property
    def connection(self) -> Callable[[], psycopg.Connection]:
        return partial(psycopg.connect, self.__dsn)

    def ping(self, conn: Connection | None = None) -> None:
        try:
            if conn is not None:
                conn.execute("")
            else:
                with self.connection() as conn:
                    conn.execute("")
        except psycopg.errors.DatabaseError as e:
            raise ConnectionError(f"Ping to {self.name} failed. ({self.info})") from e


class DBapi:
    # writes are upserts/updates, so resending a request is safe
    retry_attempts = 3
    retry_backoff = 5  # seconds, multiplied by the attempt number
    retry_status = frozenset({502, 503, 504})
    timeout = (10, 600)  # connect, read
    chunk_size = 50_000

    def __init__(self, base_url, auth_token):
        self.base_url = base_url
        self.auth_token = auth_token
        self.ping_dbapi()

    def ping_dbapi(self) -> None:
        """
        Test the health endpoint of the given url.

        Added in version 0.4.0
        """
        with urllib.request.urlopen(f"{self.base_url}/health") as resp:
            if not resp.status == 200:
                raise ConnectionError(
                    f"Failed to ping. HTTP status code: {resp.status}"
                )

    def _request(
        self, method: str, url: str, retry: bool = True, **kwargs
    ) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        kwargs["headers"] = {
            "Authorization": f"Bearer {self.auth_token}",
            **kwargs.get("headers", {}),
        }
        attempts = self.retry_attempts if retry else 1
        for attempt in range(1, attempts + 1):
            try:
                resp = requests.request(method, url, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as e:
                if attempt == attempts:
                    raise
                reason = repr(e)
            else:
                if resp.status_code not in self.retry_status or attempt == attempts:
                    resp.raise_for_status()
                    return resp
                reason = f"HTTP {resp.status_code}"
            wait = self.retry_backoff * attempt
            logger.warning(
                f"{method} {url} failed ({reason}), "
                f"retry {attempt}/{attempts - 1} in {wait}s"
            )
            time.sleep(wait)
        raise AssertionError("unreachable")

    def _chunks(self, items: list) -> list[list]:
        return [
            items[i : i + self.chunk_size]
            for i in range(0, len(items), self.chunk_size)
        ] or [items]

    def delete_observations(
        self, thing_uuid: str, pos: str, start_date=TimestampT, end_date=TimestampT
    ):
        url = f"{self.base_url}/things/{thing_uuid}/datastreams/{pos}/observations"
        self._request(
            "DELETE", url, params={"datetime_from": start_date, "datetime_to": end_date}
        )

    def upsert_observations(self, thing_uuid: str, observations: list[dict[str, Any]]):
        url = f"{self.base_url}/things/{thing_uuid}/datastreams/observations/upsert"
        for chunk in self._chunks(observations):
            self._request("POST", url, json={"observations": chunk})

    def upsert_qc_labels(self, thing_uuid: str, qc_labels: list[dict[str, Any]]):
        url = f"{self.base_url}/things/{thing_uuid}/observations/qaqc"
        for chunk in self._chunks(qc_labels):
            self._request("POST", url, json={"qaqc_labels": chunk})

    def insert_datastreams(
        self, thing_uuid: str, datastreams: list[dict[str, Any]], mutable: bool
    ) -> list[dict[Literal["position", "id", "status"], str]]:
        unique_pos = list(set([obs["datastream_pos"] for obs in datastreams]))
        datastreams = [{"position": pos, "mutable": mutable} for pos in unique_pos]
        url = f"{self.base_url}/things/{thing_uuid}/datastreams"
        resp = self._request(
            "POST",
            url,
            json={"datastreams": datastreams},
            headers={"Content-Type": "application/json"},
        )
        return [s | {"thing_uuid": thing_uuid} for s in resp.json()]

    def get_datastream(self, thing_uuid: str, pos: str):
        url = f"{self.base_url}/things/{thing_uuid}/datastreams/{pos}"
        return self._request("GET", url).json()

    def get_datastream_observations(
        self,
        thing_uuid: str,
        pos: str,
        start_date: TimestampT | None = None,
        end_date: TimestampT | None = None,
        include_qc: bool = True,
    ):
        url = f"{self.base_url}/things/{thing_uuid}/datastreams/{pos}/observations"
        params = {"show_qc": include_qc}
        if start_date is not None:
            params["datetime_from"] = start_date
        if end_date is not None:
            params["datetime_to"] = end_date
        return self._request("GET", url, params=params).json()

    def upsert_observations_and_datastreams(
        self, thing_uuid: str, observations: list[dict[str, Any]], mutable: bool
    ):
        self.insert_datastreams(thing_uuid, observations, mutable)
        self.upsert_observations(thing_uuid, observations)

    def insert_mqtt_message(self, thing_uuid: str, message: Any) -> None:
        url = f"{self.base_url}/things/{thing_uuid}/mqtt_message/insert"
        # plain insert: a retry after a lost response would store the message twice
        self._request(
            "POST",
            url,
            retry=False,
            json={
                "message": (
                    json.dumps(message) if isinstance(message, dict) else str(message)
                ),
                "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            },
        )
