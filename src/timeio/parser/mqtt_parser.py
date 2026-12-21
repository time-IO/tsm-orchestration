from __future__ import annotations

import json
import logging
import math

from abc import abstractmethod
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from timeio.parser.abc_parser import AbcParser, ParserContext, ParserResult
from timeio.journaling import Journal
from timeio.common import ObservationResultType
from timeio.parser.typehints import ObservationPayloadT

logger = logging.getLogger(__name__)
journal = Journal("MqttParser", errors="warn")


@dataclass
class Observation:
    # This is a legacy class of the datastore_lib
    # see tsm_datastore_lib.Observation
    timestamp: datetime | str
    value: float | int | str | bool
    origin: str
    position: int
    header: str = ""

    def __post_init__(self):
        if self.value is None:
            raise ValueError("None is not allowed as observation value.")
        if isinstance(self.value, float) and math.isnan(self.value):
            raise ValueError("NaN is not allowed as observation value.")


def _date_range(
    observations: list[ObservationPayloadT],
) -> tuple[str | None, str | None]:
    """Compare only emitted times, parsing each distinct timestamp once."""
    if not observations:
        return None, None
    times = dict.fromkeys(ob["result_time"] for ob in observations)
    start = end = None
    for value in times:
        timestamp = pd.Timestamp(value)
        if pd.isna(timestamp):
            raise ValueError("empty timestamp")
        if start is None or timestamp < start:
            start = timestamp
        if end is None or timestamp > end:
            end = timestamp
    assert start is not None and end is not None
    return start.isoformat(), end.isoformat()


class MqttParser(AbcParser):
    def __init__(self, settings: dict[str, Any] | None = None):
        if settings:
            raise TypeError(f"{type(self).__name__} has fixed settings")
        self.ignored_reason: str | None = None
        self.skipped: Counter[str] = Counter()

    def parse(self, rawdata: Any, context: ParserContext) -> ParserResult:
        self.ignored_reason = None
        self.skipped.clear()
        data = self.do_parse(rawdata, context.origin)
        observations = self.to_observations(data, context.thing_uuid)
        result = ParserResult(
            observations, ignored_reason=self.ignored_reason, skipped=dict(self.skipped)
        )

        try:
            result.start_date, result.end_date = _date_range(result.observations)
        except (ValueError, TypeError, OverflowError) as exc:
            # Invalid or mixed naive/aware times cannot define a reliable range.
            logger.warning(
                "Could not determine time range of thing %s: %s",
                context.thing_uuid,
                exc,
            )
        return result

    @abstractmethod
    def do_parse(self, rawdata: Any, origin: str) -> list[Observation]:
        raise NotImplementedError

    def ignore(self, reason: str) -> list[Observation]:
        """Mark the whole message as intentionally ignored."""
        self.ignored_reason = reason
        return []

    def skip(self, what: str, count: int = 1) -> None:
        """Count dropped parts of a message, e.g. 'empty values'."""
        self.skipped[what] += count

    def to_observations(
        self, data: list[Observation], thing_uuid: str
    ) -> list[ObservationPayloadT]:
        result = []
        for ob in data:
            if isinstance(ts := ob.timestamp, datetime):
                ts = ts.isoformat()
            obpay: ObservationPayloadT = {
                "result_type": -99999,  # dummy value
                "result_time": str(ts),
                "datastream_pos": str(ob.position),
                "parameters": json.dumps(
                    {
                        "origin": ob.origin,
                        "column_header": ob.header,
                    }
                ),
            }
            if isinstance(ob.value, bool):
                obpay["result_boolean"] = ob.value  # noqa
                obpay["result_type"] = ObservationResultType.Bool
            elif isinstance(ob.value, (float, int)):
                obpay["result_number"] = ob.value
                obpay["result_type"] = ObservationResultType.Number
            elif isinstance(ob.value, str):
                obpay["result_string"] = ob.value
                obpay["result_type"] = ObservationResultType.String
            elif isinstance(ob.value, dict):
                obpay["result_json"] = json.dumps(ob.value)
                obpay["result_type"] = ObservationResultType.Json
            else:
                journal.warning(
                    f"Data of type {type(ob.value).__name__} is "
                    f"not supported. Failing Observation: {ob}",
                    thing_uuid,
                )
                continue
            result.append(obpay)

        return result
