#!/usr/bin/env python3

import logging

import numpy as np
import pandas as pd

import saqc
from saqc.funcs.generic import compileGeneric

from timeio.qc.qcfunction import QcFunction, QcFunctionStream

logger = logging.getLogger("run-quality-control")

try:
    import tsm_user_code  # noqa, this registers user functions on SaQC
except ImportError:
    logger.warning("could not import module 'tsm_user_code'")

QUALITY_COLUMNS = ["annotationType", "annotation", "measure", "userLabel", "version"]
#                  "saqc"             flag         func       label        saqc.version

# used to identify which function calls are allowed to overwrite a `target`,
# TODO: use the new SaQC function mode variable to infer programmatically
PROCESSING_FUNCTIONS = {"processGeneric", "rolling"}

saqc.options.field_target = "append"


class STAMPLATEScheme(saqc.FloatScheme):

    @staticmethod
    def toSTAannotations(row: pd.Series) -> dict[str, str | dict[str, str]]:
        """Create a dict that can be translated to a structured json according to
        the STAMPLATE specs."""
        return {
            "annotationType": row["annotationType"],
            "annotation": str(row["annotation"]),
            "properties": {
                "measure": row["measure"],
                "userLabel": row["userLabel"],
                "version": row["version"],
            },
        }

    @staticmethod
    def fromSTAannotations(s: pd.Series) -> pd.DataFrame:
        """Make a pandas.Dataframe with QUALITY_COLUMNS from a pandas.Series with
        timeIO/STA standard quality labels (dicts parsed from a structured JSON).
        """
        df = pd.json_normalize(list(s))
        df.index = s.index
        if df.empty:
            df = df.reindex(columns=QUALITY_COLUMNS)
        df.columns = df.columns.str.removeprefix("properties.")
        return df[QUALITY_COLUMNS]

    def toInternal(self, flags: saqc.DictOfSeries) -> saqc.Flags:
        """Translate a dict of pandas.Series of json quality annotations
        to a Flags object with a History (with metadata) for each series.
        """

        data = {}
        for key, series in flags.items():  # type: str, pd.Series
            df: pd.DataFrame = self.fromSTAannotations(series)
            history = saqc.core.History(index=df.index)
            for (anno, measure, user_label), values in df.groupby(
                ["annotation", "measure", "userLabel"]
            ):
                column = pd.Series(np.nan, index=df.index)
                column.loc[values.index] = self(anno)
                kwargs = {"label": user_label}
                history.append(column, meta={"func": measure, "kwargs": kwargs})
            data[key] = history
        return saqc.Flags(data)

    def toExternal(
        self, flags: saqc.Flags, attrs: dict | None = None
    ) -> saqc.DictOfSeries:
        """
        Translate from internal Flags object with multiple Histories (with metadata)
        to a dict of pandas.Dataframes, each with QUALITY_COLUMNS.
        """
        UNFLAGGED = saqc.UNFLAGGED  # noqa
        out = saqc.DictOfSeries()

        tflags = super().toExternal(flags, attrs=attrs)
        for field in tflags.columns:
            series: pd.Series = tflags[field]
            # The df has the index from series.
            df = pd.DataFrame(
                {
                    "annotationType": "SaQC",
                    "annotation": series,
                    "version": saqc.__version__,
                    "measure": "",  # filled below
                    "userLabel": "",  # filled below
                }
            )

            assert set(df.columns) == set(QUALITY_COLUMNS)

            history = flags.history[field]
            for col in history.columns:
                # We map the meta entries (func and label) to the respective rows
                valid = (history.hist[col] != UNFLAGGED) & history.hist[col].notna()
                meta = history.meta[col]
                df.loc[valid, "measure"] = meta["func"]
                df.loc[valid, "userLabel"] = meta["kwargs"].get("label") or ""
            # build annotations once per field; streams without history stay absent
            if len(history.columns):
                series = pd.Series(index=df.index, dtype=object)
                if not df.empty:
                    series = df.apply(self.toSTAannotations, axis=1)
                out[field] = series

        return out


class SaQCWrapper:
    def __init__(self, data: dict[QcFunctionStream, pd.DataFrame]):
        values = {}
        flags = {}

        for k, df in data.items():
            values[k.alias] = df["data"]
            flags[k.alias] = df.get("quality", pd.Series(None, index=df["data"].index))

        self._qc = saqc.SaQC(
            data=saqc.DictOfSeries(values),
            flags=saqc.DictOfSeries(flags),
            scheme=STAMPLATEScheme(),
        )
        # we keep the original data to check for modifications later
        self._input_data = data
        self._streams = {s.alias: s for s in data.keys()}

    @property
    def data(self) -> dict[QcFunctionStream, pd.DataFrame]:
        out = {}
        flags = self._qc.flags  # toExternal converts all columns, so call it once
        for col in self._qc.columns:
            out[self._streams[col]] = pd.DataFrame(
                {"data": self._qc.data[col], "quality": flags.get(col, None)}
            )
        return out

    def execute(self, func: QcFunction):
        # NOTE:
        # This is a (temporary) safeguard as SaQC is currently failing hard when
        # appending to an empty Datastream. If this issue is solved in SaQC we
        # should remove this block.
        # https://git.ufz.de/rdm-software/saqc/-/work_items/546
        empty_targets = [
            t
            for t in func.target_names
            if t in self._qc.columns and self._qc.data[t].empty
        ]
        if empty_targets:
            logger.warning(
                f"skipping '{func.func_name}' as it is targeting the empty datastream(s) {empty_targets}"
            )
            return

        # add targets
        for stream in func.targets:
            self._streams.setdefault(stream.alias, stream)

        saqc_func = getattr(self._qc, func.func_name)

        if func.func_name.endswith("Generic"):
            func.params["func"] = compileGeneric(func.params.pop("function"))

        if func.func_name == "flagRange" and func.field_names != func.target_names:
            # saqc 2.10 flagRange with field!=target is O(n^2) (concatFlags/groupby-transform)
            params = dict(func.params)
            lo, hi = params.pop("min", None), params.pop("max", None)
            for src, trg in zip(func.field_names, func.target_names):
                # match saqc append mode: never override existing target flags
                unflagged = (
                    self._qc._flags[trg] == saqc.UNFLAGGED
                    if trg in self._qc.columns
                    else None
                )

                def out_of_range(x, unflagged=unflagged):
                    mask = pd.Series(False, index=x.index)
                    if lo is not None:
                        mask |= x < lo
                    if hi is not None:
                        mask |= x > hi
                    if unflagged is not None:
                        mask &= unflagged.reindex(x.index, fill_value=False)
                    return mask

                self._qc = self._qc.flagGeneric(
                    field=[src], target=[trg], func=out_of_range, **params
                )
                self._qc._flags.history[trg].meta[-1]["func"] = "flagRange"
            return

        self._qc = saqc_func(
            field=func.field_names, target=func.target_names, **func.params
        )

    def data_is_modified(self, stream: QcFunctionStream) -> bool:
        if stream not in self._input_data:
            return False
        called_qc_funcs = [e["func"] for e in self._qc._history[stream.alias].meta]
        if not PROCESSING_FUNCTIONS.intersection(called_qc_funcs):
            return False
        # NOTE:
        # SaQC also records processing functions in the history of their
        # `field`, even if the results are written to a different `target`.
        # So we need to check, if the data actually changed.
        if self.index_is_modified(stream):
            return True
        return not self._qc.data[stream.alias].equals(self._input_data[stream]["data"])

    def index_is_modified(self, stream: QcFunctionStream) -> bool:
        return not self._qc._data[stream.alias].index.equals(
            self._input_data[stream]["data"].index
        )
