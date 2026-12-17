from datetime import datetime
from pydantic import AwareDatetime
from fastapi_filters import FilterField, FilterSet
from fastapi_filters.operators import get_filter_operators


class BaseFilter(FilterSet):
    """Base filter class for most models."""

    id: FilterField[int]
    permission_group_id: FilterField[int]
    name: FilterField[str]
    uuid: FilterField[str]
    created_by_id: FilterField[int]
    created_at: FilterField[AwareDatetime] = FilterField(
        AwareDatetime, operators=[*get_filter_operators(datetime)]
    )


class IngestFilter(FilterSet):
    """Ingest filter class for ingest models."""

    id: FilterField[int]
    permission_group_id: FilterField[int]
    name: FilterField[str]
    uuid: FilterField[str]
    created_by_id: FilterField[int]
    created_at: FilterField[AwareDatetime] = FilterField(
        AwareDatetime, operators=[*get_filter_operators(datetime)]
    )
    ingest_type: FilterField[str]


class IngestExternalApiFilter(IngestFilter):
    api_type: FilterField[str]


class ParserDetailedFilter(FilterSet):
    id: FilterField[int]
    permission_group_id: FilterField[int]
    name: FilterField[str]
    uuid: FilterField[str]
    created_by_id: FilterField[int]
    created_at: FilterField[AwareDatetime] = FilterField(
        AwareDatetime, operators=[*get_filter_operators(datetime)]
    )
    parser_type: FilterField[str]
