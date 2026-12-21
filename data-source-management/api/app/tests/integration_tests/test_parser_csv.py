"""
Integration tests for the parser/csv router.

Unlike the unit tests, these tests use a real database connection.
Each test creates data via the API, verifies it, and cleans up after
itself. This tests the full stack: router -> repository -> database.
"""

import io
import json
import warnings
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlmodel import Session
from starlette.datastructures import UploadFile
from timeio.errors import ParsingWarning
from main import app
from dependencies import engine, get_current_user
from models import User
from ..utils.upload_files import make_csv_upload_file, as_multipart_file
from ..utils.user_proxy import UserProxy

BASE_PATH = "/parser/csv"


def _upload_file(content: str, filename: str = "test.csv") -> UploadFile:
    return UploadFile(file=io.BytesIO(content.encode("utf-8")), filename=filename)


@pytest.fixture(autouse=True)
def _cleanup(cleanup_parser):
    yield


def _csv_payload(base_data, **overrides):
    payload = {
        "name": "Integration Test Csv Parser",
        "permission_group_id": base_data["permission_group_id"],
        "delimiter": ",",
        "timezone": "UTC",
        "encoding": "utf_8",
        "timestamp_columns": [{"column": 0, "timestamp_format": "%Y-%m-%d %H:%M:%S"}],
    }
    payload.update(overrides)
    return payload


def test_create_and_read(client, base_data):
    payload = _csv_payload(base_data)
    response = client.post(f"{BASE_PATH}/", json=payload)
    assert response.status_code == 200
    created = response.json()
    assert created["name"] == "Integration Test Csv Parser"
    assert created["delimiter"] == ","
    assert len(created["timestamp_columns"]) == 1
    parser_id = created["id"]

    # read back
    response = client.get(f"{BASE_PATH}/{parser_id}")
    assert response.status_code == 200
    assert response.json()["id"] == parser_id


def test_create_and_update(client, base_data):
    payload = _csv_payload(base_data, name="Csv Parser To Update")
    response = client.post(f"{BASE_PATH}/", json=payload)
    assert response.status_code == 200
    parser_id = response.json()["id"]

    response = client.patch(f"{BASE_PATH}/{parser_id}", json={"delimiter": ";"})
    assert response.status_code == 200
    assert response.json()["delimiter"] == ";"


def test_create_and_delete(client, base_data):
    payload = _csv_payload(base_data, name="Csv Parser To Delete")
    response = client.post(f"{BASE_PATH}/", json=payload)
    assert response.status_code == 200
    parser_id = response.json()["id"]

    response = client.delete(f"{BASE_PATH}/{parser_id}")
    assert response.status_code == 200
    assert response.json() == {"ok": True}

    response = client.get(f"{BASE_PATH}/{parser_id}")
    assert response.status_code == 404


def test_read_list(client, base_data):
    for name in ["Csv Parser List A", "Csv Parser List B"]:
        client.post(f"{BASE_PATH}/", json=_csv_payload(base_data, name=name))

    response = client.get(f"{BASE_PATH}/")
    assert response.status_code == 200
    assert response.json()["total"] == 2


def test_read_not_found(client):
    response = client.get(f"{BASE_PATH}/99999")
    assert response.status_code == 404


def test_validate_content_size_valid(client, base_data):
    settings = _csv_payload(base_data)
    byte_size_slightly_less_than_ten_megabyte = 1024 * 1024 * 10 - 100
    upload_file = make_csv_upload_file(byte_size_slightly_less_than_ten_megabyte)
    response = client.post(
        f"{BASE_PATH}/validate",
        data={"settings": json.dumps(settings)},
        files={"file": as_multipart_file(upload_file, content_type="text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["is_valid"] is True


def test_validate_content_too_large(client, base_data):
    settings = _csv_payload(base_data)
    byte_size_slightly_more_than_ten_megabyte = 1024 * 1024 * 10 + 100
    upload_file = make_csv_upload_file(byte_size_slightly_more_than_ten_megabyte)
    response = client.post(
        f"{BASE_PATH}/validate",
        data={"settings": json.dumps(settings)},
        files={"file": as_multipart_file(upload_file, content_type="text/csv")},
    )
    assert response.status_code == 413


def test_validate_passes_translated_settings_and_data_to_parser(client, base_data):
    settings = _csv_payload(
        base_data,
        delimiter=";",
        timezone="Europe/Berlin",
        headlines_to_exclude="1",
        footlines_to_exclude=2,
        comment=["#"],
        header=0,
        pandas_read_csv={"na_values": ["-999"]},
        timestamp_columns=[{"column": 1, "timestamp_format": "%Y-%m-%d"}],
    )
    file_content = "col_a;col_b\nfoo;2024-01-01"
    upload_file = _upload_file(f"\n{file_content}\n\n")

    with patch("services.parse_data.CsvParser") as MockCsvParser:
        MockCsvParser.return_value.do_parse.return_value = pd.DataFrame({"a": [1]})
        response = client.post(
            f"{BASE_PATH}/validate",
            data={"settings": json.dumps(settings)},
            files={"file": as_multipart_file(upload_file, content_type="text/csv")},
        )

    assert response.status_code == 200
    MockCsvParser.assert_called_once_with(
        {
            "decimal": ".",
            "delimiter": ";",
            "skipfooter": 2,
            "timestamp_columns": [{"column": 1, "format": "%Y-%m-%d"}],
            "headlines_to_exclude": "1",
            "footlines_to_exclude": 2,
            "timezone": "Europe/Berlin",
            "comment": ["#"],
            "header": 0,
            "pandas_read_csv": {"na_values": ["-999"]},
        }
    )
    do_parse = MockCsvParser.return_value.do_parse
    do_parse.assert_called_once_with(file_content, "thing")


def test_validate_returns_parsed_data_from_parser_as_response(client, base_data):
    settings = _csv_payload(base_data)
    upload_file = make_csv_upload_file(50)
    fake_df = pd.DataFrame({"value": [10, 20]})

    with patch("services.parse_data.CsvParser") as MockCsvParser:
        MockCsvParser.return_value.do_parse.return_value = fake_df
        response = client.post(
            f"{BASE_PATH}/validate",
            data={"settings": json.dumps(settings)},
            files={"file": as_multipart_file(upload_file, content_type="text/csv")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["is_valid"] is True
    assert body["error"] == ""
    assert body["warnings"] == []
    assert body["data"] == fake_df.reset_index().to_dict(orient="records")


def test_validate_returns_parser_exception_as_response(client, base_data):
    settings = _csv_payload(base_data)
    upload_file = make_csv_upload_file(50)

    with patch("services.parse_data.CsvParser") as MockCsvParser:
        MockCsvParser.return_value.do_parse.side_effect = ValueError(
            "something went wrong in the parser"
        )
        response = client.post(
            f"{BASE_PATH}/validate",
            data={"settings": json.dumps(settings)},
            files={"file": as_multipart_file(upload_file, content_type="text/csv")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["is_valid"] is False
    assert body["error"] == "something went wrong in the parser"
    assert body["data"] == []


def test_validate_returns_parser_warnings_as_response(client, base_data):
    settings = _csv_payload(base_data)
    upload_file = make_csv_upload_file(50)
    fake_df = pd.DataFrame({"value": [1]})

    def fake_do_parse(*_args, **_kwargs):
        warnings.warn("something looked fishy", ParsingWarning)
        return fake_df

    with patch("services.parse_data.CsvParser") as MockCsvParser:
        MockCsvParser.return_value.do_parse.side_effect = fake_do_parse
        response = client.post(
            f"{BASE_PATH}/validate",
            data={"settings": json.dumps(settings)},
            files={"file": as_multipart_file(upload_file, content_type="text/csv")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["is_valid"] is True
    assert body["warnings"] == ["something looked fishy"]


def test_read_list_unauthenticated(client_no_auth):
    response = client_no_auth.get(f"{BASE_PATH}/")
    assert response.status_code == 401


def test_read_one_unauthenticated(client_no_auth):
    response = client_no_auth.get(f"{BASE_PATH}/1")
    assert response.status_code == 401


def test_create_unauthenticated(client_no_auth, base_data):
    response = client_no_auth.post(f"{BASE_PATH}/", json=_csv_payload(base_data))
    assert response.status_code == 401


def test_read_list_wrong_group_returns_empty(client, client_other_group, base_data):
    client.post(f"{BASE_PATH}/", json=_csv_payload(base_data))

    response = client_other_group.get(f"{BASE_PATH}/")
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_read_one_wrong_group_returns_404(client, base_data, other_group_data):
    created_response = client.post(f"{BASE_PATH}/", json=_csv_payload(base_data))
    assert created_response.status_code == 200
    parser_id = created_response.json()["id"]

    with Session(engine) as s:
        other_user = s.get(User, other_group_data["user_id"])
        proxy = UserProxy(other_user, [other_group_data["permission_group_id"]])
    app.dependency_overrides[get_current_user] = lambda: proxy

    response = client.get(f"{BASE_PATH}/{parser_id}")
    assert response.status_code == 404


def test_migration_removes_only_legacy_duplicate_setting():
    scripts = ScriptDirectory(str(Path(__file__).parents[2] / "alembic"))
    migration = scripts.get_revision("efaabc6bafe9").module
    with engine.begin() as conn:
        # Shadow the real table for this connection only.
        conn.exec_driver_sql(
            "CREATE TEMP TABLE parser_csv (id int PRIMARY KEY, pandas_read_csv json) ON COMMIT DROP"
        )
        conn.exec_driver_sql("""
            INSERT INTO parser_csv VALUES
                (1, '{"duplicate": true, "na_values": ["-999"], "dtype": {"duplicate": "str"}}'),
                (2, '{"duplicate": false}'),
                (3, '{"duplicate": null, "decimal": ","}'),
                (4, '{"skiprows": 2}'),
                (5, NULL),
                (6, 'null'),
                (7, '["duplicate"]')
            """)
        expected = [
            (1, {"na_values": ["-999"], "dtype": {"duplicate": "str"}}, False),
            (2, {}, False),
            (3, {"decimal": ","}, False),
            (4, {"skiprows": 2}, False),
            (5, None, True),
            (6, None, False),
            (7, ["duplicate"], False),
        ]
        query = "SELECT id, pandas_read_csv, pandas_read_csv IS NULL FROM parser_csv ORDER BY id"
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert conn.exec_driver_sql(query).all() == expected
            migration.downgrade()
            assert conn.exec_driver_sql(query).all() == expected
            migration.upgrade()
            assert conn.exec_driver_sql(query).all() == expected
