from copy import deepcopy
import re
import logging
from typing import Any

import pandas as pd

from timeio.parser.csv_parser import CsvParser

logger = logging.getLogger(__name__)

VALUES_PER_SENSOR = 5
EXPECTED_FIELD_COUNT = 1 + 12 * VALUES_PER_SENSOR

DEFAULT_SETTINGS = {
    "delimiter": ",",
    "decimal": ".",
    "encoding": "utf-8",
    # Header/footer removal happens during cleanup; retain every prepared row.
    # Keep zero-based positions, including appended metadata at 61–63.
    "header": None,
    "names": None,
    "duplicate": False,
    "skiprows": 0,
    "skipfooter": 0,
    "comment": None,
    "na_values": [""],
    "timestamp_columns": [{"column": 0, "format": "%d.%m.%Y %H:%M:%S"}],
    # IANA Etc/GMT signs are reversed: GMT-1 is fixed UTC+01:00, without DST.
    "timezone": "Etc/GMT-1",
}


class TrueLog100Parser(CsvParser):
    """Repair TrueLog100 rows and parse them with fixed CSV settings.

    Rows contain a timestamp and twelve five-value sensor groups (60 commas).
    A missing group may be written as just one empty field. On short rows,
    expand those fields from left to right by four fields, including at the
    end of a row. Blank lines are removed before CSV header/skip settings are
    applied. An optional three-field metadata header is appended to each
    repaired measurement as columns 61–63. Checksum lines are discarded,
    without validating the checksum. Headerless exports remain supported.
    Unrepairable short rows are skipped with a warning and original line number.
    """

    def __init__(self, settings: dict[str, Any] | None = None):
        if settings:
            raise TypeError("TrueLog100Parser has fixed settings")
        super().__init__(deepcopy(DEFAULT_SETTINGS))

    @staticmethod
    def _cleanup(rawdata: str) -> str:
        lines = []
        header = None
        first_content_line = True
        for line_number, line in enumerate(rawdata.splitlines(), start=1):
            line = line.rstrip()
            if not line:
                continue

            fields = line.split(",")
            if first_content_line:
                first_content_line = False
                if len(fields) == 3 and not re.match(
                    r"^\d{2}\.\d{2}\.\d{4}\s", fields[0]
                ):
                    header = line.strip()
                    continue

            if line.strip().startswith("Checksum="):
                continue

            missing_fields = EXPECTED_FIELD_COUNT - len(fields)
            if missing_fields <= 0:
                lines.append(f"{line},{header}" if header is not None else line)
                continue

            # Preserve the timestamp; each empty measurement field can stand
            # for one missing sensor, including adjacent and trailing sensors.
            repaired = fields[:1]
            for field in fields[1:]:
                repaired.append(field)
                if field == "" and missing_fields >= VALUES_PER_SENSOR - 1:
                    repaired.extend([""] * (VALUES_PER_SENSOR - 1))
                    missing_fields -= VALUES_PER_SENSOR - 1

            if missing_fields:
                logger.warning(
                    "TrueLog100 line %s: skipping unrepairable row; cannot repair "
                    "row to %s fields (found %s after cleanup)",
                    line_number,
                    EXPECTED_FIELD_COUNT,
                    len(repaired),
                )
                continue
            if header is not None:
                repaired.extend(header.split(","))
            lines.append(",".join(repaired))

        return "\n".join(lines)

    def do_parse(
        self, rawdata: str, project_name: str | None, thing_uuid: str
    ) -> pd.DataFrame:
        return super().do_parse(self._cleanup(rawdata), project_name, thing_uuid)
