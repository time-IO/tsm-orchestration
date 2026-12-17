from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Column, DateTime, Integer, MetaData, Table, create_engine, select

from access_scope import AccessScope
from models import ParserDetailed
from models.filters.base_filters import BaseFilter, IngestFilter, ParserDetailedFilter
from repositories.parser_detailed import ParserDetailedRepository


@pytest.mark.parametrize(
    "filter_type", [BaseFilter, IngestFilter, ParserDetailedFilter]
)
@pytest.mark.parametrize("operator", ["ge", "le"])
def test_datetime_filter_requires_timezone(filter_type, operator):
    app = FastAPI()

    @app.get("/")
    def read_list(filters=Depends(filter_type)):
        return {"ok": True}

    client = TestClient(app)
    key = f"created_at[{operator}]"
    response = client.get("/", params={key: "2026-12-08 00:00:00"})
    assert response.status_code == 422
    assert any(error["type"] == "timezone_aware" for error in response.json()["detail"])

    for timestamp in ["2026-12-08T00:00:00Z", "2026-12-08T00:00:00+01:00"]:
        assert client.get("/", params={key: timestamp}).status_code == 200


@pytest.mark.parametrize(
    "cutoff, expected_ids",
    [
        ("2026-12-03T00:00:00Z", [1, 2]),
        ("2026-12-04T00:00:00Z", [1, 2]),
        ("2026-12-05T00:00:00Z", []),
        ("2026-12-08T00:00:00Z", []),
    ],
)
def test_parser_created_from_applies_database_predicate(cutoff, expected_ids):
    # Execute the repository's WHERE clause against two December 4 records.
    # An isolated SQLite table avoids touching the provisioned application DB.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    table = Table(
        "parser_detailed",
        MetaData(),
        Column("parser_id", Integer, primary_key=True),
        Column("permission_group_id", Integer),
        Column("created_at", DateTime),
    )
    table.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(
            table.insert(),
            [
                {
                    "parser_id": parser_id,
                    "permission_group_id": 1,
                    "created_at": datetime(2026, 12, 4, hour, tzinfo=timezone.utc),
                }
                for parser_id, hour in [(1, 10), (2, 15)]
            ],
        )

        session = MagicMock()
        session.exec.return_value.unique.return_value.scalars.return_value.all.return_value = (
            []
        )
        repo = ParserDetailedRepository(session)
        app = FastAPI()

        @app.get("/")
        def read_list(filters: ParserDetailedFilter = Depends()):
            repo.find_all(AccessScope(permission_group_ids=[1]), filters=filters)
            statement = session.exec.call_args.args[0]
            query = select(ParserDetailed.parser_id).where(statement.whereclause)
            return connection.execute(query).scalars().all()

        with TestClient(app) as client:
            response = client.get("/", params={"created_at[ge]": cutoff})
        assert response.status_code == 200
        assert response.json() == expected_ids
