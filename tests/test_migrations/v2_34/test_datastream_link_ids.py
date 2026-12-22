import uuid

import psycopg
import pytest

from timeio.feta import QAQC

from ..utils import run_migration
from .testdata import DSM_TABLES, add_link, add_qc_function
from .testdata import new_sta_datastream as new_ds
from .testdata import read_qc_arguments as read_args
from .testdata import sta_datastream as ds

MIGRATION = "V2_34__qc_settings_use_datastream_link_ids.sql"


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
    args = [("field", "datastream", field), ("flag", "float", 12)]
    if target is not None:
        args.append(("target", "datastream", target))
    if expression is not None:
        args.append(("function", "function", expression))
    return add_qc_function(conn, args, group=group)


def migrate(conn):
    return run_migration(conn, MIGRATION)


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


@pytest.mark.parametrize("mounts", [(10, 10), (10, 11)])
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


def test_aliases_are_kept_if_new_alias_collides_with_split_stream(dsm):
    add_link(dsm, 13, 14)
    add_link(dsm, 95, 15)
    add_link(dsm, 91, 13)
    add_link(dsm, 92, 13, mount=11)
    func = add_function(
        dsm, [ds(14), ds(15), ds(13)], expression="T1S14 + T1S15 + T1S13"
    )
    split, collision = migrate(dsm)
    assert "datastream 13 on thing 1 not migrated" in split
    assert f"function {func}: aliases kept, new alias T1S13" in collision
    args = read_args(dsm, func)
    assert args["field"] == [
        moved(ds(14), 13, alias="T1S14"),
        moved(ds(15), 95, alias="T1S15"),
        ds(13),
    ]
    assert args["function"] == "T1S14 + T1S15 + T1S13"


def test_aliases_are_kept_on_collision_across_arguments(dsm):
    add_link(dsm, 13, 14)
    add_link(dsm, 91, 13)
    add_link(dsm, 92, 13, mount=11)
    func = add_function(dsm, [ds(14)], [ds(13)])
    assert len(migrate(dsm)) == 2
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(14), 13, alias="T1S14")]
    assert args["target"] == [ds(13)]


def test_alias_collision_only_affects_its_function(dsm):
    add_link(dsm, 13, 14)
    add_link(dsm, 91, 13)
    add_link(dsm, 92, 13, mount=11)
    colliding = add_function(dsm, [ds(14), ds(13)], expression="T1S14 + T1S13")
    other = add_function(dsm, [ds(14)], expression="T1S14 > 3")
    assert len(migrate(dsm)) == 2
    assert read_args(dsm, colliding)["function"] == "T1S14 + T1S13"
    assert read_args(dsm, other) == {
        "field": [moved(ds(14), 13)],
        "function": "T1S13 > 3",
        "flag": 12,
    }


def test_no_alias_collision_with_unmigrated_stream_of_other_thing(dsm):
    add_link(dsm, 13, 12)
    func = add_function(dsm, [ds(12), ds(13, thing=2)], expression="T1S12 + T2S13")
    (warning,) = migrate(dsm)
    assert "datastream 13 on thing 2" in warning
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(12), 13), ds(13, thing=2)]
    assert args["function"] == "T1S13 + T2S13"


def test_same_property_on_other_thing_is_no_split(dsm):
    add_link(dsm, 90, 12, mount=10)
    add_link(dsm, 91, 12, mount=20)
    func = add_function(dsm, [ds(12), ds(12, thing=2)], expression="T1S12 - T2S12")
    assert migrate(dsm) == []
    args = read_args(dsm, func)
    assert args["field"] == [moved(ds(12), 90), moved(ds(12, thing=2), 91)]
    assert args["function"] == "T1S90 - T2S91"


def test_expression_with_same_property_on_other_thing(dsm):
    add_link(dsm, 76, 73, mount=20)
    add_link(dsm, 2, 2, mount=10)
    add_link(dsm, 71, 2, mount=20)
    func = add_function(dsm, [ds(73, thing=2), ds(2)], expression="(T1S2 + T2S73)")
    assert migrate(dsm) == []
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
    assert (
        "datastream 12 on thing 1 not migrated, no matching datastream link" in warning
    )
    assert read_args(dsm, func)["field"] == [ds(12)]


def test_setting_without_project_is_kept_and_reported(dsm):
    add_link(dsm, 90, 12)
    func = add_function(dsm, [ds(12)], group=3)
    (warning,) = migrate(dsm)
    assert (
        "datastream 12 on thing 1 not migrated, no matching datastream link" in warning
    )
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


def test_fresh_installation_without_qc_settings(sms):
    assert migrate(sms) == []
    sms.execute(DSM_TABLES)
    assert migrate(sms) == []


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
