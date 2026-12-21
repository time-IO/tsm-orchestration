from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar

from timeio.parser.typehints import ObservationPayloadT
from timeio.typehints import JsonT


@dataclass(frozen=True, slots=True)
class ParserContext:
    """Source and identity of a single input, independent of format settings."""

    thing_uuid: str
    origin: str
    project_name: str | None = None
    parser_uuid: str | None = None


@dataclass(slots=True)
class ParserResult:
    observations: list[ObservationPayloadT]
    start_date: str | None = None
    end_date: str | None = None
    row_count: int | None = None
    ignored_reason: str | None = None
    skipped: dict[str, int] = field(default_factory=dict)

    @property
    def observation_count(self) -> int:
        return len(self.observations)

    @property
    def has_time_range(self) -> bool:
        return self.start_date is not None and self.end_date is not None

    def skipped_summary(self) -> str:
        return ", ".join(f"{n} {what}" for what, n in self.skipped.items())


class AbcParser(ABC):
    is_binary: ClassVar[bool] = False

    @abstractmethod
    def __init__(self, settings: dict[str, Any] | None = None):
        """Configure the parser once, independently of any input."""

    @abstractmethod
    def parse(self, rawdata: bytes | JsonT, context: ParserContext) -> ParserResult:
        """Parse one input and determine the QA/QC range of its observations."""
        raise NotImplementedError
