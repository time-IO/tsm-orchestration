from __future__ import annotations

import uuid

import psycopg

from ..utils import insert_row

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
"""

DSM_DATA = """
INSERT INTO dsm_db.database (permission_group_id, username)
VALUES (1, 'vo_one'), (2, 'vo_two');
"""


def add_link(
    conn: psycopg.Connection,
    link_id: int,
    property_id: int,
    mount: int = 10,
    schema: str = "vo_one",
    **values,
) -> dict:
    """Add an SMS datastream link and return its row.

    :param property_id: Device property id of the link.
    :param mount: Id of the device mount action, which determines the STA thing.
    :param schema: Database schema of the project.
    :param values: Further columns, or other values for the default columns.
    """
    defaults = {
        "id": link_id,
        "thing_id": uuid.UUID(int=link_id),
        "device_property_id": property_id,
        "device_mount_action_id": mount,
        "datasource_id": schema,
        "datastream_id": link_id + 1000,
    }
    return insert_row(conn, "public.sms_datastream_link", **(defaults | values))


def sta_datastream(stream_id: int, thing: int = 1, alias: str | None = None) -> dict:
    """Return an existing STA datastream as the frontend saves it in QC settings."""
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


def new_sta_datastream(name: str, thing: int = 1) -> dict:
    """Return a datastream that a QC function creates and that has no STA id yet."""
    return {
        "@iot.id": None,
        "@iot.selfLink": None,
        "name": name,
        "Thing": {"@iot.id": thing, "name": "site"},
        "alias": f"T{thing}S{name}",
    }


def add_qc_function(
    conn: psycopg.Connection,
    arguments: list[tuple[str, str, object]],
    name: str = "flagGeneric",
    group: int = 1,
) -> int:
    """Add a QC setting with one function and return the id of the function.

    :param arguments: Function arguments as ``(name, type, value)``.
    :param group: Permission group id of the setting.
    """
    setting = insert_row(
        conn,
        "dsm_db.quality_control_setting",
        permission_group_id=group,
        name="qc",
        context_window="1D",
    )
    function = insert_row(
        conn,
        "dsm_db.quality_control_function",
        quality_control_setting_id=setting["id"],
        name=name,
    )
    for arg_name, arg_type, value in arguments:
        insert_row(
            conn,
            "dsm_db.quality_control_function_argument",
            quality_control_function_id=function["id"],
            name=arg_name,
            type=arg_type,
            input={"value": value},
        )
    return function["id"]


def read_qc_arguments(conn: psycopg.Connection, function_id: int) -> dict:
    """Return the argument values of a QC function by argument name."""
    rows = conn.execute(
        "SELECT name, input FROM dsm_db.quality_control_function_argument "
        "WHERE quality_control_function_id = %s",
        [function_id],
    ).fetchall()
    return {name: input_["value"] for name, input_ in rows}
