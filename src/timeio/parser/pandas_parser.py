#! /usr/bin/env python
# -*- coding: utf-8 -*-
from __future__ import annotations


import json
import logging
import warnings


from abc import abstractmethod
from typing import Any, cast
from datetime import datetime

import numpy as np
import pandas as pd

from timeio.parser.abc_parser import AbcParser, ParserContext, ParserResult
from timeio.parser.typehints import ObservationPayloadT
from timeio.common import ObservationResultType
from timeio.errors import ParsingError


class PandasParser(AbcParser):
    def __init__(self, settings: dict[str, Any] | None = None):
        self.logger = logging.getLogger(self.__class__.__qualname__)
        self.settings = settings or {}
        self.logger.debug(
            f"parser settings in use with {self.__class__.__name__}: {self.settings}"
        )

    @staticmethod
    def normalize_unix_timestamps(
        df: pd.DataFrame,
        timestamps: list[dict[str, Any]],
        parser_type: str,
    ) -> tuple[pd.DataFrame, list[dict[str, Any]]]:

        timestamps = [ts.copy() for ts in timestamps]
        unit_map = {
            "UNIX_S": ("s", "%Y-%m-%dT%H:%M:%S%z"),
            "UNIX_MS": ("ms", "%Y-%m-%dT%H:%M:%S.%f%z"),
        }
        for ts in timestamps:
            timestamp_format = ts["format"]
            if timestamp_format not in unit_map.keys():
                continue

            if parser_type == "csv":
                field = df.columns[ts["column"]]
            elif parser_type == "json":
                field = ts["key"]

            unit, new_format = unit_map[timestamp_format]

            df[field] = pd.to_datetime(
                df[field],
                unit=unit,
                utc=True,
            ).dt.strftime(new_format)

            ts["format"] = new_format

        return df, timestamps

    def parse(self, rawdata: Any, context: ParserContext) -> ParserResult:
        df = self.do_parse(rawdata, context.thing_uuid)
        observations, emitted = self._convert(df, context.origin, context.parser_uuid)
        result = ParserResult(observations, row_count=len(df))
        if not observations:
            return result

        # Use the native index without reparsing serialized observation times.
        times = df.index if emitted.all() else df.index[emitted]
        if times.hasnans:
            self.logger.warning(
                "Could not determine time range of thing %s: empty timestamp",
                context.thing_uuid,
            )
            return result
        result.start_date = times.min().isoformat()
        result.end_date = times.max().isoformat()
        return result

    @abstractmethod
    def do_parse(self, rawdata: Any, thing_uuid: str) -> pd.DataFrame:
        raise NotImplementedError

    def to_observations(
        self, data: pd.DataFrame, origin: str, parser_uuid: str | None = None
    ) -> list[ObservationPayloadT]:
        observations, _ = self._convert(data, origin, parser_uuid)
        return observations

    def _convert(
        self, data: pd.DataFrame, origin: str, parser_uuid: str | None
    ) -> tuple[list[ObservationPayloadT], np.ndarray]:
        """Keep original row positions through mixed-type splits and missing-value removal."""
        observations = []
        emitted = np.zeros(len(data), dtype=bool)
        times = data.index.map(lambda ts: ts.isoformat()).rename("result_time")
        to_process = [val for _, val in data.reset_index(drop=True).items()]

        while to_process:
            chunk = to_process.pop()
            col = str(chunk.name)
            # Missing values can give a boolean column object dtype.
            if pd.api.types.is_bool_dtype(chunk) or (
                pd.api.types.is_object_dtype(chunk)
                and pd.api.types.infer_dtype(chunk, skipna=True) == "boolean"
            ):
                chunk.name = "result_boolean"
                result_type = ObservationResultType.Bool
            elif pd.api.types.is_numeric_dtype(chunk):
                chunk.name = "result_number"
                result_type = ObservationResultType.Number
            elif pd.api.types.is_object_dtype(chunk) or pd.api.types.is_string_dtype(
                chunk
            ):
                # we need to handle object columns with special care

                # try to seperate out numerical values to account for data (transmission) errors
                numeric_chunk = cast(pd.Series, pd.to_numeric(chunk, errors="coerce"))
                if numeric_chunk.isna().all():
                    # no numerical values found, we have a string only column
                    chunk.name = "result_string"
                    result_type = ObservationResultType.String
                else:
                    # numerical values found -> the column consists of mixed data types, currently
                    # we only distinguish between numerical and string values, this could be
                    # improved in the future
                    str_chunk = cast(
                        pd.Series, chunk.loc[numeric_chunk.isna()].str.strip()
                    )
                    to_process.extend((numeric_chunk, str_chunk))
                    continue
            else:
                raise ParsingError(
                    f"Data of type {chunk.dtype} is not supported. "
                    f"In {origin or 'datafile'}, column {col}"
                )

            # we don't want to write NaN
            chunk = chunk.dropna()
            if len(chunk) == len(data):
                emitted[:] = True
                chunk.index = times
            else:
                emitted[chunk.index] = True
                chunk.index = times.take(chunk.index)
            # add metadata
            chunk = chunk.reset_index()
            chunk["result_type"] = result_type
            chunk["datastream_pos"] = str(col)
            chunk["parameters"] = json.dumps(
                {
                    "origin": origin,
                    "column_header": col,
                    "parsed_at": datetime.now().isoformat(),
                    "parser_id": parser_uuid,
                }
            )

            observations.extend(chunk.to_dict(orient="records"))
        return observations, emitted
