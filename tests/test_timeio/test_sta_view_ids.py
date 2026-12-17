#!/usr/bin/env python3

import uuid
from datetime import datetime, timezone

import pytest

import setup_user_database as sud

from ..test_migrations.utils import insert_row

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
"""

SMS_DATA = """
INSERT INTO public.sms_device_mount_action (id, configuration_id, device_id)
VALUES (10, 1, 1), (11, 1, 1), (20, 2, 1);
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


def add_link(conn, link_id, property_id, mount=10, schema="vo_one", **values):
    defaults = {
        "id": link_id,
        "thing_id": uuid.UUID(int=link_id),
        "device_property_id": property_id,
        "device_mount_action_id": mount,
        "datasource_id": schema,
        "datastream_id": link_id + 1000,
    }
    insert_row(conn, "public.sms_datastream_link", **(defaults | values))


def day(n):
    return datetime(2026, 1, n, tzinfo=timezone.utc)


@pytest.fixture
def views(db):
    db.execute(SMS_TABLES)
    db.execute(SMS_DATA)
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
