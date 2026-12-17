#!/usr/bin/env python3

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

import setup_user_database as sud
from timeio.feta import QAQC

MIGRATION = (
    Path(__file__).parents[2]
    / "flyway/migrations/public/V2_34__qc_settings_use_datastream_link_ids.sql"
)

SMS_TABLES = """
CREATE TABLE public.sms_device_mount_action (
    id int PRIMARY KEY, configuration_id int, device_id int, label text,
    begin_description text, begin_date timestamptz, end_date timestamptz,
    offset_x float, offset_y float, offset_z float
);
CREATE TABLE public.sms_datastream_link (
    id int PRIMARY KEY, thing_id uuid, device_property_id int,
    device_mount_action_id int, datasource_id varchar(256), datastream_id int,
    begin_date timestamptz, end_date timestamptz, aggregation_period float,
    license_uri text
);
INSERT INTO public.sms_device_mount_action (id, configuration_id, device_id)
VALUES (10, 1, 1), (11, 1, 1), (20, 2, 1);
"""

DSM_TABLES = """
CREATE SCHEMA dsm_db;
CREATE TABLE dsm_db.database (
    id serial PRIMARY KEY, permission_group_id int UNIQUE, username varchar
);
CREATE TABLE dsm_db.quality_control_setting (
    id serial PRIMARY KEY, permission_group_id int, name varchar,
    context_window varchar
);
CREATE TABLE dsm_db.quality_control_function (
    id serial PRIMARY KEY, quality_control_setting_id int, name varchar,
    position int DEFAULT 0
);
CREATE TABLE dsm_db.quality_control_function_argument (
    id serial PRIMARY KEY, quality_control_function_id int, name varchar,
    type varchar, input json
);
INSERT INTO dsm_db.database (permission_group_id, username)
VALUES (1, 'vo_one'), (2, 'vo_two');
"""

VIEW_TABLES = """
CREATE FUNCTION public.ST_GeomFromText(text) RETURNS text
    LANGUAGE sql AS 'SELECT $1';
CREATE TABLE public.sms_configuration (
    id int PRIMARY KEY, label text, is_public bool, is_internal bool
);
CREATE TABLE public.sms_device (
    id int PRIMARY KEY, short_name text, is_public bool, is_internal bool
);
CREATE TABLE public.sms_device_property (
    id int PRIMARY KEY, property_name text, label text, property_uri text,
    aggregation_type_name text, aggregation_type_uri text, unit_name text,
    unit_uri text, resolution float, resolution_unit_name text,
    resolution_unit_uri text, accuracy float, accuracy_unit_name text,
    accuracy_unit_uri text, measuring_range_min float, measuring_range_max float
);
CREATE TABLE public.sms_cv_aggregation_type (id int PRIMARY KEY, definition text);
CREATE TABLE public.sms_cv_unit (id int PRIMARY KEY, provenance text, term text);
CREATE TABLE public.sms_cv_license (
    id int PRIMARY KEY, term text, provenance_uri text, definition text
);
CREATE TABLE public.sms_configuration_static_location_begin_action (
    id int PRIMARY KEY, configuration_id int, x float, y float, z float,
    begin_date timestamptz, end_date timestamptz
);
CREATE TABLE public.sms_configuration_dynamic_location_begin_action (
    id int PRIMARY KEY, configuration_id int, x_property_id int,
    y_property_id int, z_property_id int, begin_date timestamptz,
    end_date timestamptz
);
CREATE SCHEMA vo_one;
CREATE TABLE vo_one.thing (id int PRIMARY KEY, uuid uuid);
CREATE TABLE vo_one.observation (
    id serial PRIMARY KEY, datastream_id int, result_time timestamptz,
    result_type int, result_number float, result_string text, result_json jsonb,
    result_boolean bool, result_quality jsonb, valid_time_start timestamptz,
    valid_time_end timestamptz
);
INSERT INTO public.sms_configuration VALUES (1, 'site', true, false);
INSERT INTO public.sms_device VALUES (1, 'logger', true, false);
INSERT INTO public.sms_device_property (id, property_name, label, property_uri)
VALUES (5, 'temperature', 't', ''), (6, 'longitude', 'x', ''),
       (7, 'latitude', 'y', '');
"""


@pytest.fixture
def db():
    dsn = os.environ.get("TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("TEST_POSTGRES_DSN is not set")
    name = sql.Identifier(f"test_{uuid.uuid4().hex}")
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        try:
            with psycopg.connect(
                make_conninfo(dsn, dbname=name.as_string().strip('"')),
                autocommit=True,
            ) as conn:
                conn.execute(SMS_TABLES)
                yield conn
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(name))


@pytest.fixture
def dsm(db):
    db.execute(DSM_TABLES)
    return db


def add_link(conn, link_id, property_id, mount=10, schema="vo_one", **values):
    values = {
        "id": link_id,
        "thing_id": uuid.UUID(int=link_id),
        "device_property_id": property_id,
        "device_mount_action_id": mount,
        "datasource_id": schema,
        "datastream_id": link_id + 1000,
        **values,
    }
    conn.execute(
        sql.SQL("INSERT INTO public.sms_datastream_link ({}) VALUES ({})").format(
            sql.SQL(", ").join(map(sql.Identifier, values)),
            sql.SQL(", ").join(sql.Placeholder() * len(values)),
        ),
        list(values.values()),
    )


def ds(stream_id, thing=1, alias=None):
    url = f"https://example.com/sta/vo_one/v1.1/Datastreams({stream_id})"
    return {
        "@iot.id": stream_id,
        "@iot.selfLink": url,
        "Thing@iot.navigationLink": f"{url}/Thing",
        "name": f"site:logger:temperature:{stream_id}",
        "Thing": {"@iot.id": thing, "name": "site"},
        "Sensor": {"@iot.id": stream_id, "name": "logger"},
        "alias": alias or f"T{thing}S{stream_id}",
    }


def new_ds(name, thing=1):
    return {
        "@iot.id": None,
        "@iot.selfLink": None,
        "name": name,
        "Thing": {"@iot.id": thing, "name": "site"},
        "alias": f"T{thing}S{name}",
    }


def moved(stream, link_id, alias=None):
    old_id, thing = stream["@iot.id"], stream["Thing"]["@iot.id"]
    out = {
        k: (
            v.replace(f"Datastreams({old_id})", f"Datastreams({link_id})")
            if k.endswith("Link")
            else v
        )
        for k, v in stream.items()
    }
    return out | {"@iot.id": link_id, "alias": alias or f"T{thing}S{link_id}"}


def add_function(conn, field, target=None, expression=None, group=1):
    setting_id = conn.execute(
        "INSERT INTO dsm_db.quality_control_setting "
        "(permission_group_id, name, context_window) VALUES (%s, 'qc', '1D') "
        "RETURNING id",
        [group],
    ).fetchone()[0]
    function_id = conn.execute(
        "INSERT INTO dsm_db.quality_control_function "
        "(quality_control_setting_id, name) VALUES (%s, 'flagGeneric') RETURNING id",
        [setting_id],
    ).fetchone()[0]
    args = [("field", "datastream", field), ("flag", "float", 12)]
    if target is not None:
        args.append(("target", "datastream", target))
    if expression is not None:
        args.append(("function", "function", expression))
    for name, type_, value in args:
        conn.execute(
            "INSERT INTO dsm_db.quality_control_function_argument "
            "(quality_control_function_id, name, type, input) VALUES (%s, %s, %s, %s)",
            [function_id, name, type_, json.dumps({"value": value})],
        )
    return function_id


def read_args(conn, function_id):
    rows = conn.execute(
        "SELECT name, input FROM dsm_db.quality_control_function_argument "
        "WHERE quality_control_function_id = %s",
        [function_id],
    ).fetchall()
    return {name: input_["value"] for name, input_ in rows}


def migrate(conn):
    warnings = []

    def collect(diagnostic):
        if diagnostic.severity_nonlocalized == "WARNING":
            warnings.append(diagnostic.message_primary)

    conn.add_notice_handler(collect)
    try:
        with conn.transaction():
            conn.execute(MIGRATION.read_text())
    finally:
        conn.remove_notice_handler(collect)
    return warnings


def test_single_link_replaces_id_and_alias(dsm):
    add_link(dsm, 90, 12)
    func = add_function(dsm, [ds(12)], [ds(12)], "T1S12 > 3")
    assert migrate(dsm) == []
    assert read_args(dsm, func) == {
        "field": [moved(ds(12), 90)],
        "target": [moved(ds(12), 90)],
        "function": "T1S90 > 3",
        "flag": 12,
    }


@pytest.mark.parametrize("mounts", [(10, 10), (10, 11), (10, 20)])
def test_split_stream_is_kept_and_reported(dsm, mounts):
    add_link(dsm, 90, 12, mount=mounts[0])
    add_link(dsm, 91, 12, mount=mounts[1])
    func = add_function(dsm, [ds(12)], expression="T1S12 > 3")
    before = read_args(dsm, func)
    (warning,) = migrate(dsm)
    assert "datastream 12 on thing 1" in warning
    assert "split into datastream links 90, 91" in warning
    assert read_args(dsm, func) == before


def test_only_unambiguous_streams_of_an_argument_are_migrated(dsm):
    add_link(dsm, 90, 12)
    add_link(dsm, 91, 13)
    add_link(dsm, 92, 13, mount=11)
    add_link(dsm, 93, 14)
    func = add_function(dsm, [ds(14), ds(13), ds(12)], expression="T1S14 + T1S13")
    assert len(migrate(dsm)) == 1
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(14), 93), ds(13), moved(ds(12), 90)]
    assert args["function"] == "T1S93 + T1S13"


def test_expression_is_kept_if_new_alias_collides_with_split_stream(dsm):
    add_link(dsm, 13, 14)
    add_link(dsm, 91, 13)
    add_link(dsm, 92, 13, mount=11)
    func = add_function(dsm, [ds(14), ds(13)], expression="T1S14 + T1S13")
    assert len(migrate(dsm)) == 1
    assert read_args(dsm, func)["function"] == "T1S14 + T1S13"


def test_expression_with_split_stream_on_other_thing(dsm):
    add_link(dsm, 76, 73, mount=20)
    add_link(dsm, 2, 2, mount=10)
    add_link(dsm, 71, 2, mount=20)
    func = add_function(dsm, [ds(73, thing=2), ds(2)], expression="(T1S2 + T2S73)")
    assert len(migrate(dsm)) == 1
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(73, thing=2), 76), ds(2)]
    assert args["function"] == "(T1S2 + T2S76)"


def test_same_property_in_other_project_is_no_split(dsm):
    add_link(dsm, 90, 12, schema="vo_one")
    add_link(dsm, 91, 12, schema="vo_two")
    one = add_function(dsm, [ds(12)], group=1)
    two = add_function(dsm, [ds(12)], group=2)
    assert migrate(dsm) == []
    assert read_args(dsm, one)["field"] == [moved(ds(12), 90)]
    assert read_args(dsm, two)["field"] == [moved(ds(12), 91)]


def test_overlapping_old_and_new_ids_are_not_migrated_twice(dsm):
    add_link(dsm, 13, 12)
    add_link(dsm, 12, 13)
    add_link(dsm, 130, 1)
    func = add_function(
        dsm, [ds(12), ds(13), ds(1)], expression="(T1S12 - T1S13) / T1S1 + T1S12"
    )
    assert migrate(dsm) == []
    args = read_args(dsm, func)
    assert [s["@iot.id"] for s in args["field"]] == [13, 12, 130]
    assert [s["alias"] for s in args["field"]] == ["T1S13", "T1S12", "T1S130"]
    assert args["function"] == "(T1S13 - T1S12) / T1S130 + T1S13"


def test_unchanged_id_is_valid(dsm):
    add_link(dsm, 12, 12)
    func = add_function(dsm, [ds(12)], expression="T1S12 > 3")
    before = read_args(dsm, func)
    assert migrate(dsm) == []
    assert read_args(dsm, func) == before


def test_new_datastreams_and_positional_names_are_kept(dsm):
    add_link(dsm, 90, 12)
    func = add_function(dsm, [ds(12)], [new_ds("12b")], "x.mean() + T1S12b")
    assert migrate(dsm) == []
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(12), 90)]
    assert args["target"] == [new_ds("12b")]
    assert args["function"] == "x.mean() + T1S12b"


def test_custom_alias_is_kept(dsm):
    add_link(dsm, 90, 12)
    func = add_function(dsm, [ds(12, alias="temperature")], expression="temperature")
    assert migrate(dsm) == []
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(12), 90, alias="temperature")]
    assert args["function"] == "temperature"


def test_unlinked_stream_is_kept_and_reported(dsm):
    add_link(dsm, 90, 13)
    add_link(dsm, 91, 12, mount=20)
    func = add_function(dsm, [ds(12)])
    (warning,) = migrate(dsm)
    assert "no matching datastream link" in warning
    assert read_args(dsm, func)["field"] == [ds(12)]


@pytest.mark.parametrize("value", [None, [], "12"])
def test_arguments_without_datastream_list_are_kept(dsm, value):
    add_link(dsm, 90, 12)
    func = add_function(dsm, value)
    assert migrate(dsm) == []
    assert read_args(dsm, func)["field"] == value


def test_missing_sms_data_aborts_migration(dsm):
    func = add_function(dsm, [ds(12)])
    with pytest.raises(psycopg.errors.RaiseException, match="is empty"):
        migrate(dsm)
    assert read_args(dsm, func)["field"] == [ds(12)]


def test_fresh_installation_without_qc_settings(db):
    assert migrate(db) == []
    db.execute(DSM_TABLES)
    assert migrate(db) == []


def test_worker_resolves_migrated_stream_to_same_source(dsm):
    add_link(dsm, 90, 12, datastream_id=7)
    add_link(dsm, 91, 12, schema="vo_two", datastream_id=8)
    add_link(dsm, 12, 55, datastream_id=9)
    dsm.execute("CREATE SCHEMA vo_one")
    dsm.execute("CREATE TABLE vo_one.datastream (id int, position text, mutable bool)")
    dsm.execute("INSERT INTO vo_one.datastream VALUES (7, 'right', false)")
    dsm.execute("INSERT INTO vo_one.datastream VALUES (9, 'wrong', false)")
    add_function(dsm, [ds(12)])
    migrate(dsm)
    (func,) = QAQC.from_id(1, dsn=dsm).get_functions()
    (stream,) = func.get_streams()
    assert stream["datastream_id"] == 7
    assert stream["position"] == "right"
    assert stream["thing_uuid"] == uuid.UUID(int=90)
    assert stream["alias"] == "T1S90"


def day(n):
    return datetime(2026, 1, n, tzinfo=timezone.utc)


@pytest.fixture
def views(db):
    db.execute(VIEW_TABLES)
    add_link(db, 90, 5, mount=10, datastream_id=7, begin_date=day(1), end_date=day(3))
    add_link(db, 91, 5, mount=11, datastream_id=7, begin_date=day(4))
    add_link(db, 92, 5, mount=10, datastream_id=7, schema="vo_two", begin_date=day(1))
    for n in (90, 91, 92):
        db.execute("INSERT INTO vo_one.thing VALUES (%s, %s)", [n, uuid.UUID(int=n)])
    db.execute("DELETE FROM vo_one.thing WHERE id = 92")
    for n in range(1, 7):
        db.execute(
            "INSERT INTO vo_one.observation "
            "(datastream_id, result_time, result_number) VALUES (7, %s, %s)",
            [day(n), n],
        )

    def deploy():
        values = {
            "{tsm_schema}": "vo_one",
            "{sms_url}": "https://sms/",
            "{cv_url}": "https://cv/",
            **sud.VIEW_VISIBILITY["sta"],
        }
        db.execute("SET search_path TO vo_one")
        for name in (
            "sta_views/schema_context.sql",
            "sta_views/datastream.sql",
            "sta_views/helper_views/obs_ts_action_type_coord.sql",
            "sta_views/observation.sql",
            "grafana_views/sta_datastream_links.sql",
        ):
            db.execute(sud.render_view_sql((sud.SQL_DIR / name).read_text(), values))
        return db

    return deploy


OBSERVATIONS = (
    'SELECT "DATASTREAM_ID", array_agg("RESULT_NUMBER" ORDER BY "RESULT_TIME") '
    'FROM "OBSERVATIONS" GROUP BY 1 ORDER BY 1'
)


def test_views_expose_one_datastream_per_link(views, db):
    db.execute(
        "INSERT INTO public.sms_configuration_static_location_begin_action VALUES "
        "(1, 1, 1, 1, 1, %s, %s), (2, 1, 2, 2, 2, %s, NULL)",
        [day(1), day(3), day(4)],
    )
    conn = views()
    rows = conn.execute(
        'SELECT "ID", "RESULT_TIME_START", "RESULT_TIME_END", '
        """"PROPERTIES" ->> 'jsonld.id', "PROPERTIES" -> 'legacyId' """
        'FROM "DATASTREAMS" ORDER BY "ID"'
    ).fetchall()
    assert rows == [
        (90, day(1), day(3), "https://sms/datastream-links/90", 5),
        (91, day(4), day(6), "https://sms/datastream-links/91", 5),
    ]
    assert conn.execute(OBSERVATIONS).fetchall() == [
        (90, [1.0, 2.0, 3.0]),
        (91, [4.0, 5.0, 6.0]),
    ]
    links = "SELECT * FROM sta_datastream_links ORDER BY 2"
    assert conn.execute(links).fetchall() == [
        (uuid.UUID(int=90), 90),
        (uuid.UUID(int=91), 91),
    ]


def test_observations_of_dynamic_location_use_link_ids(views, db):
    db.execute(
        "INSERT INTO public.sms_configuration_dynamic_location_begin_action "
        "VALUES (1, 1, 6, 7, NULL, %s, NULL)",
        [day(1)],
    )
    for link_id, property_id in ((93, 6), (94, 7)):
        add_link(db, link_id, property_id, datastream_id=link_id, begin_date=day(1))
        db.execute(
            "INSERT INTO vo_one.observation (datastream_id, result_time, "
            "result_number) VALUES (%s, %s, 50)",
            [link_id, day(2)],
        )
    conn = views()
    assert conn.execute(OBSERVATIONS).fetchall() == [
        (90, [2.0]),
        (93, [50.0]),
        (94, [50.0]),
    ]
