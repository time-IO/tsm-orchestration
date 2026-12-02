from __future__ import annotations

import logging
import atexit
import warnings
from collections import defaultdict
from typing import Any, TypedDict

try:
    from typing import Self
except ImportError:
    from typing_extensions import Self

import psycopg
from psycopg import Connection, sql
from psycopg.rows import dict_row
import pandas as pd

from timeio.errors import DataNotFoundError
from timeio.typehints import JsonObjectT, TimestampT

logger = logging.getLogger("feta")

"""
FETA - Front End Thing Abstraction

This file provide a convenient way to access the (meta-) data
from the frontend (Thing, Project, QC-Settings, etc.) Currently
this is a simple wrapper around the configDB, but also a (nearly
complete[1]) drop-in replacement for classes in thing.py.

[1]
- `thing.ExternalSFTP.private_key_path` is not supported,
    because now we store the private ssh key directly in
    the DB. One should use `feta.ExtSFTP.ssh_priv_key`
    instead.
- `thing.Thing.properties` iso not supported, because we
    don't use/need it anymore.
"""

SCHEMA = "dsm_db"


class QcStreamT(TypedDict):
    arg_name: str
    sta_thing_id: int
    mutable: bool
    position: str
    schema: str
    thing_uuid: str
    context_window: str
    sta_stream_id: int | None
    datastream_id: int | None
    begin_date: TimestampT | None
    end_date: TimestampT | None


class ObjectNotFound(DataNotFoundError):
    """
    No object matches the lookup, e.g. a thing that was deleted in the DSM.
    A DataNotFoundError, so the MQTT handlers log it and drop the message
    instead of exiting.
    """


def _prop(f):
    # this is a simple wrapper that allow the typehints from
    # the class to be recognized
    return property(f)


def _fetch(query, id_attr: str, column: str):
    """
    Return a property, with a getter that returns a single value (str, int, float, etc.)

    :param id_attr: The attr on the `cls` to put in the query
    :param column: key to unpack the result from dict-row where the
                   keys are the columns of the table.
    """

    def fetch(self: Base) -> None | Base:
        id_value = getattr(self, id_attr)
        if id_value is None:
            return None
        # use the query, which fetch a value for cacheing, because
        # we don't have an instance of feta.Base as result.
        key = (query, id_value)
        if cached := self._cache_get(key):
            return cached
        res = self._fetchall(self._conn, query, id_value)
        if not res:
            return None
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {query} with {id_attr}={id_value}"
                f"Using the first result only.\n"
                f"First 5 results: {res[:5]}",
                UserWarning,
                stacklevel=2,
            )
        try:
            return res[0][column]
        except KeyError as e:
            e.add_note(
                f"Key not found in result {res[0]!r} of "
                f"query {query!r} with {id_attr}={id_value}"
            )
            raise e

    return property(fetch)


def _create(cls: type[Base], query: str, id_attr: str, optional: bool = False):
    """
    Return a property, with a getter that returns another Model

    :param query: The query to execute on request of the property
    :param id_attr: The attr on the `cls` to put in the query
    :param cls: The final class to create from the result of the query
    """

    def fetch(self: Base) -> None | Base:
        id_value = getattr(self, id_attr)
        if id_value is None:
            return None
        key = (cls, id_value)
        if cached := self._cache_get(key):
            return cached
        res = self._fetchall(self._conn, query, id_value)
        if not res:
            if optional:
                return None
            raise ObjectNotFound(
                f"Could not create {cls.__qualname__}"
                f"(table={cls._schema}.{cls._table_name}) "
                f"with {id_attr}={id_value} from {self}"
            )
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {cls._schema}.{cls._table_name} "
                f"with {id_attr}={id_value}. Creating {cls.__qualname__} "
                f"from the first result only.",
                UserWarning,
                stacklevel=2,
            )
        inst = cls._from_parent(res[0], self)
        self._cache_set(key, inst)
        return inst

    return property(fetch)


def connect(dsn: str, **kwargs):
    """
    Globally connect feta with a DB.

    The connection will be valid for the whole python session.
    To create just a temporary connection, one can pass the dsn
    argument to the different constructors.
    For example `Thing.from_id(1, dsn=...)`

    :param dsn: connection string
    :param kwargs: kwargs are directly passed to psycopg.connect()
    """
    Base._set_global_connection(dsn, **kwargs)


class Base:
    __cls_connection: Connection | None = None
    _table_name: str = "<not set>"
    _schema: str = "<not set>"
    _protected_values = frozenset()

    def __init__(self, attrs, conn: Connection, caching: bool):
        """Constructor for creating a new Base instance from scratch.

        See also Base._from_parent(), which create a new instance
        from and existing Base instance, in other words, from within
        an instance-method you should call _from_parent.
        """
        self._attrs = attrs
        self._conn = conn
        self._cache = {} if caching else None
        self._root = True

    @classmethod
    def _from_parent(cls, res, parent: Base) -> Base:
        """Constructor for creating an instance from an existing Base instance.

        For creating a new instance from scratch, in other words,
        from within a classmethod call __init__, but from within
        an instance-method call this.
        """
        # Only the root class
        instance = cls(res, parent._conn, False)
        instance._cache = parent._cache
        instance._root = False
        return instance

    def __repr__(self):
        attrs = self._attrs.copy()
        attrs.update({k: "*****" for k in self._protected_values})
        return f"{self.__class__.__name__}({str(attrs)[1:-1]})"

    def __del__(self):
        if self._root:
            # The class connection is registered with atexit
            # and will be closed on program exit.
            if self._conn == self.__cls_connection:
                return
            # On connection creation we set the owner attribute
            # mark the connection as ours (see Base._get_connection).
            if getattr(self._conn, "owner", None) == "feta":
                logger.debug(f"Closing instance connection {self._conn}")
                self._conn.close()

    @classmethod
    def _set_global_connection(cls, dsn, **kwargs):
        """See also feta.connect"""
        cls.__cls_connection = conn = psycopg.connect(dsn, **kwargs)
        logger.debug(f"Opened global DB connection {conn}")

        def close_global_connection():
            conn.close()
            logger.debug(f"Closed global DB connection {conn}")

        atexit.register(close_global_connection)

    @classmethod
    def _get_connection(
        cls, dsn: str | Connection | None = None, **kwargs
    ) -> Connection:
        # The user passed a connection or a dsn
        if dsn is not None:
            if isinstance(dsn, Connection):
                return dsn
            conn = psycopg.connect(dsn, **kwargs)
            logger.debug(f"Opened instance connection {conn}")
            # We mark the connection as ours, to differentiate it
            # from a user given connection. On __del__ we just want
            # to close a connections if it is under our care.
            conn.owner = "feta"
            return conn
        # Check for an existing class connection
        if cls.__cls_connection is not None:
            return cls.__cls_connection
        raise ValueError(
            f"Either pass the keyword argument 'dsn', or use the "
            f"function feta.connect() to set a global connection "
            f"for all FETA classes."
        )

    @staticmethod
    def _fetchall(conn: Connection, query, *params) -> list[dict[str, Any]]:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return cur.fetchall()  # type: ignore

    @staticmethod
    def _fetchone(conn: Connection, query, *params):
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(query, params)
            return cur.fetchone()

    def _cache_get(self, key):
        if self._cache:
            return self._cache.get(key, None)
        return None

    def _cache_set(self, key, value):
        if self._cache is not None:
            self._cache[key] = value

    def clear_cache(self):
        if self._cache:
            self._cache.clear()

    def to_dict(self) -> dict[str, Any]:
        return self._attrs.copy()

    # Each table has a PK column, that is named 'id'. That
    # is why we can safely add this to EVERY subclass.
    @classmethod
    def from_id(
        cls: type[Self],
        id_: int,
        dsn: str | Connection | None = None,
        caching: bool = True,
        **kwargs,
    ) -> Self:
        """
        Fetch a new object by its ID.

        :param id_: The id of the object.
        :param dsn: Postgres connection or connection string to make a DB
            connection with `psycopg.connect()`
        :param caching: If `True` (default) the object is cached and
            subsequently lookups will use the cached object. If `False`,
            the object is always fetched from its source (DB table).
        :param kwargs: All kwargs are passed on to the function `psycopg.connection`.
        :return: Returns an instance of a subclass of `feta.Base`
        """
        tab = sql.Identifier(cls._schema, cls._table_name)
        query = sql.SQL("select * from {tab} where id = %s").format(tab=tab)
        conn = cls._get_connection(dsn, **kwargs)
        if not (res := cls._fetchall(conn, query, id_)):
            raise ObjectNotFound(f"No {cls.__name__} found for id={id_}")
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {cls._schema}.{cls._table_name} "
                f"for id={id_}. The returned object will be created from "
                f"the first result."
            )
        return cls(res[0], conn, caching)


class FromNameMixin:
    @classmethod
    def from_name(
        cls: type[Self],
        name: str,
        dsn: str | Connection | None = None,
        caching: bool = True,
        **kwargs,
    ) -> Self:
        """
        Create a new object from its name.

        :param name: The name of the object.
        :param dsn: Postgres connection or connection string to make a DB
            connection with `psycopg.connect()`
        :param caching: If `True` (default) the object is cached and
            subsequently lookups will use the cached object. If `False`,
            the object is always fetched from its source (DB table).
        :param kwargs: All kwargs are passed on to the function `psycopg.connection`.
        :return: Returns an instance of a subclass of `feta.Base`
        """
        tab = sql.Identifier(cls._schema, cls._table_name)
        query = sql.SQL("select * from {tab} where name = %s").format(tab=tab)
        conn = cls._get_connection(dsn, **kwargs)
        if not (res := cls._fetchall(conn, query, name)):
            raise ObjectNotFound(f"No {cls.__name__} found with {name=}")
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {cls._schema}.{cls._table_name} "
                f"for {name=}. The returned object will be created from "
                f"the first result."
            )
        return cls(res[0], conn, caching)


class FromUUIDMixin:
    @classmethod
    def from_uuid(
        cls: type[Self],
        uuid: str,
        dsn: str | Connection | None = None,
        caching: bool = True,
        **kwargs,
    ) -> Self:
        """
        Create a new object by its UUID.

        :param uuid: The UUID of the object.
        :param dsn: Postgres connection or connection string to make a DB
            connection with `psycopg.connect()`
        :param caching: If `True` (default) the object is cached and
            subsequently lookups will use the cached object. If `False`,
            the object is always fetched from its source (DB table).
        :param kwargs: All kwargs are passed on to the function `psycopg.connection`.
        :return: Returns an instance of a subclass of `feta.Base`
        """
        uuid = str(uuid)  # prevent UUID object
        tab = sql.Identifier(cls._schema, cls._table_name)
        query = sql.SQL("select * from {tab} where uuid::text = %s").format(tab=tab)
        conn = cls._get_connection(dsn, **kwargs)
        if not (res := cls._fetchall(conn, query, uuid)):
            raise ObjectNotFound(f"No {cls.__name__} found for {uuid=}")
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {cls._schema}.{cls._table_name} "
                f"for {uuid=}. The returned object will be created from "
                f"the first result."
            )
        return cls(res[0], conn, caching)


class IngestType:
    def __init__(self, name: str):
        self.name = name


class FileParserType:
    def __init__(self, name: str):
        self.name = name


class MQTTDeviceType:
    def __init__(self, name: str):
        self.name = name


class ExtAPIType:
    def __init__(self, name: str):
        self.name = name


class Database(Base):
    _schema = SCHEMA
    _table_name = "database"
    _protected_values = frozenset({"password", "ro_password"})
    id: int = _prop(lambda self: self._attrs["id"])
    schema: str = _prop(lambda self: self._attrs["username"])
    user: str = _prop(lambda self: self._attrs["username"])
    password: str = _prop(lambda self: self._attrs["password"])
    ro_user: str = _prop(lambda self: self._attrs["read_only_username"])
    ro_password: str = _prop(lambda self: self._attrs["read_only_password"])
    url: str | None = _prop(lambda self: self._attrs["url"])
    ro_url: str | None = _prop(lambda self: self._attrs["read_only_url"])

    # thing.Datebase interface
    # password url, ro_password, ro_url
    # are already defined above
    username = user
    ro_username = ro_user


class Project(Base, FromNameMixin, FromUUIDMixin):
    _schema = SCHEMA
    _table_name = "permission_group"
    id: int = _prop(lambda self: self._attrs["id"])
    name: str = _prop(lambda self: self._attrs["name"])
    uuid: str = _prop(lambda self: str(self._attrs["uuid"]))
    entitlement: str = _prop(lambda self: str(self._attrs["entitlement"]))
    database: Database = _create(
        Database,
        f"SELECT * FROM {_schema}.database WHERE permission_group_id = %s",
        "id",
    )

    # thing.Project interface
    # uuid and name are already defined above

    def get_things(self) -> list[Thing]:
        query = f"select * from {self._schema}.ingest where permission_group_id = %s"
        conn = self._conn
        return [
            Thing._from_parent(attr, self)
            for attr in self._fetchall(conn, query, self.id)
        ]

    def get_default_qaqcs(self) -> list[QAQC] | None:
        query = (
            f"select * from {self._schema}.quality_control_setting q "
            f"where q.permission_group_id = %s and q.is_active = true "
            f"order by q.id asc"
        )
        if _ := self._fetchall(self._conn, query, self.id):
            return [
                QAQC._from_parent(attr, self)
                for attr in self._fetchall(self._conn, query, self.id)
            ]
        return None

    def get_qaqcs(self, id: int | None = None, name: str | None = None) -> list[QAQC]:
        params = [self.id]
        query = f"select * from {self._schema}.quality_control_setting where permission_group_id = %s "
        if id is not None:
            query += "and id = %s "
            params += [id]
        if name is not None:
            query += "and name = %s "
            params += [name]
        return [
            QAQC._from_parent(attr, self)
            for attr in self._fetchall(self._conn, query, *params)
        ]


class ExtAPI(Base):
    _table_mapping = {
        "bosch": "ingest_external_api_bosch",
        "dwd": "ingest_external_api_dwd",
        "nm": "ingest_external_api_neutron_monitor",
        "ttn": "ingest_external_api_the_things_network",
        "tsystems": "ingest_external_api_tsystems",
        "uba": "ingest_external_api_uba",
        "zentra": "ingest_external_api_zentra",
        "sensoto": "ingest_external_api_sensoto",
        "myatmosphere": "ingest_external_api_myatmosphere",
    }
    _schema = SCHEMA
    _table_name = "ingest_external_api"
    id: int = _prop(lambda self: self._attrs["ingest_id"])
    sync_interval: int = _prop(lambda self: self._attrs["sync_interval_in_minutes"])
    sync_enabled: bool = _prop(lambda self: self._attrs["sync_enabled"])

    @property
    def settings(self) -> JsonT | None:
        return self._get_settings()

    @property
    def api_type(self) -> ExtAPIType:
        return ExtAPIType(self._attrs["api_type"])

    # thing.ExternalApi interface
    # sync_interval, settings
    # are already defined above
    enabled = sync_enabled
    api_type_name: str = _prop(lambda self: self.api_type.name)

    def _get_settings(self) -> dict[str, object] | None:
        table = self._table_mapping[self.api_type.name]
        query = f"select * from {self._schema}.{table} where ingest_id = %s"
        row = self._fetchone(self._conn, query, self.id)
        if row is None:
            return None
        return {k: v for k, v in row.items() if k != "ingest_id"}


class ExtSFTP(Base):
    _schema = SCHEMA
    _table_name = "ingest_external_sftp"
    _protected_values = frozenset({"password", "ssh_priv_key"})
    id: int = _prop(lambda self: self._attrs["ingest_id"])
    uri: str = _prop(lambda self: self._attrs["uri"])
    path: str = _prop(lambda self: self._attrs["path"])
    user: str = _prop(lambda self: self._attrs["username"])
    password: str | None = _prop(lambda self: self._attrs["password"])
    ssh_priv_key: str = _prop(lambda self: self._attrs["ssh_private_key"])
    ssh_pub_key: str = _prop(lambda self: self._attrs["ssh_public_key"])
    sync_interval: int = _prop(lambda self: self._attrs["sync_interval_in_minutes"])
    sync_enabled: bool = _prop(lambda self: self._attrs["sync_enabled"])

    # thing.ExternalSFTP interface
    # uri, path, password, sync_interval
    # are already defined above
    # Note that `private_key_path` from thing.py is not supported,
    # see also the module description.
    enabled = sync_enabled
    username = user
    public_key = ssh_pub_key


class FileParser(Base, FromUUIDMixin):
    _schema = SCHEMA
    _table_name = "parser"
    id: int = _prop(lambda self: self._attrs["id"])
    uuid: int = _prop(lambda self: self._attrs["uuid"])

    @property
    def file_parser_type(self) -> FileParserType:
        # Fixed parsers resolve by implementation key; configurable parsers
        # continue to resolve by their settings subtype.
        parser_type = self._attrs["parser_type"]
        return FileParserType(self.name if parser_type == "predefined" else parser_type)

    @property
    def name(self) -> str:
        return self._get_name()

    @property
    def params(self) -> JsonT | None:
        return self._get_params()

    def _get_name(self):
        query = f"""
                SELECT
                    CASE
                        WHEN p.parser_type = 'predefined' THEN pm."name"
                        ELSE pd."name"
                    END AS name
                FROM {self._schema}."parser" p
                left join {self._schema}.parser_predefined pm on pm.parser_id = p.id
                left join {self._schema}.parser_detailed pd on pd.parser_id = p.id 
                where p.id = %s
            """
        row = self._fetchone(self._conn, query, self.id)
        return row["name"]

    def _get_params(self) -> dict:
        if self._attrs["parser_type"] == "predefined":
            return {}
        if self.file_parser_type.name == "csv":
            return self._get_csv_params()
        if self.file_parser_type.name == "json":
            return self._get_json_params()
        if self.file_parser_type.name == "soilcan":
            return self._get_soilcan_params()

    def _get_csv_params(self):
        ts_cols = self._get_csv_ts_cols()
        query = f"select * from {self._schema}.parser_csv where parser_id = %s"
        row = self._fetchone(self._conn, query, self.id)
        if not row:
            return {}
        params = {k: v for k, v in row.items() if k != "parser_id"}
        params["timestamp_columns"] = ts_cols
        return params

    def _get_json_params(self):
        ts_cols = self._get_json_ts_cols()
        query = f"select * from {self._schema}.parser_json where parser_id = %s"
        row = self._fetchone(self._conn, query, self.id)
        if not row:
            return {}
        params = {k: v for k, v in row.items() if k != "parser_id"}
        params["timestamp_keys"] = ts_cols
        return params

    def _get_soilcan_params(self):
        query = f"select * from {self._schema}.parser_soilcan where parser_id = %s"
        row = self._fetchone(self._conn, query, self.id)
        if not row:
            return {}
        return {k: v for k, v in row.items() if k != "parser_id"}

    def _get_csv_ts_cols(self):
        query = f"""select "column", timestamp_format as "format" from {self._schema}.parser_csv_timestamp_column where parser_csv_id = %s"""
        return self._fetchall(self._conn, query, self.id)

    def _get_json_ts_cols(self):
        query = f"""select "key", "format" from {self._schema}.parser_json_timestamp_key where parser_json_id = %s"""
        return self._fetchall(self._conn, query, self.id)


class MQTT(Base):
    _schema = SCHEMA
    _table_name = "ingest_mqtt"
    _protected_values = frozenset({"password", "password_hashed"})
    id: int = _prop(lambda self: self._attrs["ingest_id"])
    user = _prop(lambda self: self._attrs["username"])
    password = _prop(lambda self: self._attrs["password"])
    password_hashed = _prop(lambda self: self._attrs["password_hashed"])
    topic: str | None = _prop(lambda self: self._attrs["topic"])

    @property
    def mqtt_device_type(self) -> MQTTDeviceType | None:
        return self._get_mqtt_device_type()

    def _get_mqtt_device_type(self):
        query = f"""
            select pm."name" from {self._schema}.parser_predefined pm
            join {self._schema}.ingest i on pm.parser_id = i.parser_id
            where i.id = %s
        """
        row = self._fetchone(self._conn, query, self.id)
        if row is None:
            return None
        return MQTTDeviceType(row["name"])


class QAQC(Base):
    _schema = SCHEMA
    _table_name = "quality_control_setting"
    id: int = _prop(lambda self: self._attrs["id"])
    uuid: int = _prop(lambda self: self._attrs["uuid"])
    name: str = _prop(lambda self: self._attrs["name"])
    project_id: int | None = _prop(lambda self: self._attrs["permission_group_id"])
    context_window: str = _prop(lambda self: self._attrs["context_window"])
    project: Project | None = _create(
        Project, f"select * from {_schema}.permission_group where id = %s", "project_id"
    )

    def get_functions(self) -> list[QAQCTest]:
        query = f"select * from {self._schema}.quality_control_function where quality_control_setting_id = %s order by position"
        conn = self._conn
        return [
            QAQCTest._from_parent(attr, self)
            for attr in self._fetchall(conn, query, self.id)
        ]


class QAQCTest(Base):
    _schema = SCHEMA
    _table_name = "quality_control_function"
    id: int = _prop(lambda self: self._attrs["id"])
    qaqc_id: int = _prop(lambda self: self._attrs["quality_control_setting_id"])
    function: str = _prop(lambda self: self._attrs["name"])
    position: int | None = _prop(lambda self: self._attrs["position"])
    name: str | None = _prop(lambda self: self._attrs["name"])
    qaqc: QAQC = _create(
        QAQC,
        f"select * from {_schema}.quality_control_setting where id = %s",
        "qaqc_id",
    )

    @property
    def args(self) -> JsonObjectT | None:
        query = f"""select "name", input from {self._schema}.quality_control_function_argument 
                where quality_control_function_id = %s and "type" <> 'datastream'"""
        rows = self._fetchall(self._conn, query, self.id)
        if not rows:
            return None
        res = {i["name"]: i["input"]["value"] for i in rows}
        return res

    @property
    def streams(self):
        query = f"""select "name", input from {self._schema}.quality_control_function_argument 
                where quality_control_function_id = %s and "type" = 'datastream'"""
        rows = self._fetchall(self._conn, query, self.id)
        return rows

    @staticmethod
    def _parse_context_window(window: str | None) -> pd.Timedelta:
        if window is not None:
            if isinstance(window, str):
                window = pd.Timedelta(window)
                if window.days < 0:
                    raise ValueError("context window must not be negative.")
                return window
            # we used to support integer windows
            raise ValueError("context window must be a timedelta string")
        return pd.Timedelta(0)

    def _get_existing_stream(self, stream):
        links = self._fetchall(
            self._conn,
            """
            SELECT
                l.datasource_id as schema,
                l.thing_id as thing_uuid,
                l.datastream_id,
                l.begin_date,
                l.end_date
            FROM public.sms_datastream_link l
            JOIN public.sms_device_mount_action m ON m.id = l.device_mount_action_id
            WHERE l.device_property_id = %s AND m.configuration_id = %s
            """,
            stream["sta_stream_id"],
            stream["sta_thing_id"],
        )

        if not links:
            raise ValueError(
                f"STA Datastream with id {stream['sta_stream_id']} does not exist "
                f"on STA Thing {stream['sta_thing_id']}"
            )
        if len(links) != 1:
            raise ValueError(
                f"STA Datastream {stream['sta_stream_id']} on STA Thing "
                f"{stream['sta_thing_id']} has multiple deployment links; "
                "cannot unambiguously select data for QC"
            )
        deployment_link = links[0]

        datastream_metadata = self._fetchone(
            self._conn,
            f"""
            SELECT position, mutable FROM {deployment_link["schema"]}.datastream where id = %s
            """,
            deployment_link["datastream_id"],
        )
        if datastream_metadata is None:
            raise ValueError(
                f"Failed to query STA datastream {stream['sta_stream_id']}"
            )

        return deployment_link | datastream_metadata

    def _get_new_stream(self, stream, known_things: list[dict]):
        # STA Things (SMS configurations) can be linked to several time.IO things
        things = self._fetchall(
            self._conn,
            """
            SELECT
                l.datasource_id as schema,
                l.thing_id as thing_uuid
            FROM public.sms_datastream_link l
            JOIN public.sms_device_mount_action m ON m.id = l.device_mount_action_id
            WHERE m.configuration_id = %s
            GROUP BY l.datasource_id, l.thing_id
            ORDER BY min(l.id)
            """,
            stream["sta_thing_id"],
        )
        if not things:
            raise ValueError(
                f"STA Thing with id {stream['sta_thing_id']} does not exist"
            )
        if known_things:
            things = [t for t in things if t in known_things]
        if len(things) > 1:
            # first linked thing until targets can select their thing explicitly
            uuids = ", ".join(str(t["thing_uuid"]) for t in things)
            logger.warning(
                f"New datastream '{stream['alias']}' is ambiguous: STA Thing "
                f"{stream['sta_thing_id']} links to multiple things ({uuids}); "
                f"using {things[0]['thing_uuid']}"
            )
        return things[0] | {
            "position": stream["alias"],
            "mutable": True,
            "begin_date": None,
            "end_date": None,
            "datastream_id": None,
        }

    def get_streams(self) -> list[QcStreamT]:
        streams = []
        for stream_info in self.streams:
            for i in stream_info["input"]["value"]:
                stream = {
                    "sta_stream_id": i["@iot.id"],
                    "sta_thing_id": i["Thing"]["@iot.id"],
                    "alias": i["alias"],
                    "arg_name": stream_info["name"],
                }
                meta = None
                if stream["sta_stream_id"] is not None:
                    meta = self._get_existing_stream(stream)
                streams.append((stream, meta))
        if not streams:
            return []

        # new datastreams go to the thing their function's existing datastreams use
        known_things = defaultdict(list)
        for stream, meta in streams:
            if meta is None:
                continue
            thing = {"schema": meta["schema"], "thing_uuid": meta["thing_uuid"]}
            if thing not in known_things[stream["sta_thing_id"]]:
                known_things[stream["sta_thing_id"]].append(thing)

        context_window = self._parse_context_window(self.qaqc.context_window)
        out = []
        for stream, meta in streams:
            if meta is None:
                meta = self._get_new_stream(
                    stream, known_things[stream["sta_thing_id"]]
                )
            out.append(stream | meta | {"context_window": context_window})
        return out


class S3Store(Base):
    _schema = SCHEMA
    _table_name = "ingest"
    _protected_values = frozenset({"password"})
    id: int = _prop(lambda self: self._attrs["id"])
    ingest_type = _prop(lambda self: self._attrs["ingest_type"])
    file_parser_id: int = _prop(lambda self: self._attrs["parser_id"])
    file_parser: FileParser = _create(
        FileParser,
        f"select * from {_schema}.parser where id = %s",
        "file_parser_id",
    )

    @property
    def user(self):
        return self._get_s3_value("username")

    @property
    def password(self):
        return self._get_s3_value("password")

    @property
    def bucket(self):
        return self._get_s3_value("bucket_name")

    @property
    def filename_pattern(self):
        return self._get_s3_value("filename_pattern")

    def _get_s3_value(self, key):
        row = self._get_s3_row()
        return row.get(key) if row else None

    def _get_s3_row(self):
        if self.ingest_type == "sftp":
            return self._s3_from_sftp()
        if self.ingest_type == "external_sftp":
            return self._s3_from_extsftp()
        if self.ingest_type == "http":
            return self._s3_from_http()

    def _s3_from_sftp(self):
        query = f"""
            SELECT
                filename_pattern,
                username,
                password,
                bucket_name
            FROM {self._schema}.ingest_sftp
            WHERE ingest_id = %s
        """
        return self._fetchone(self._conn, query, self.id)

    def _s3_from_extsftp(self):
        query = f"""
                SELECT
                    filename_pattern,
                    bucket_username as username,
                    bucket_password as password,
                    bucket_name
                FROM {self._schema}.ingest_external_sftp
                WHERE ingest_id = %s
            """

        return self._fetchone(self._conn, query, self.id)

    def _s3_from_http(self):
        query = f"""
                SELECT
                    bucket_username as username,
                    bucket_password as password,
                    bucket_name,
                    '*' as filename_pattern
                FROM {self._schema}.ingest_http
                WHERE ingest_id = %s
            """

        return self._fetchone(self._conn, query, self.id)

    # thing.RawDataStorage interface
    # password, filename_pattern
    # are already defined above
    username = user
    bucket_name = bucket


class ExtMQTT(Base):
    _schema = SCHEMA
    _table_name = "ingest_external_mqtt"
    id: int = _prop(lambda self: self._attrs["ingest_id"])
    external_mqtt_address: str = _prop(
        lambda self: self._attrs["external_mqtt_address"]
    )
    external_mqtt_port: int = _prop(lambda self: self._attrs["external_mqtt_port"])
    external_mqtt_username: str = _prop(
        lambda self: self._attrs["external_mqtt_username"]
    )
    external_mqtt_password: str = _prop(
        lambda self: self._attrs["external_mqtt_password"]
    )
    external_mqtt_ca_cert: str = _prop(
        lambda self: self._attrs["external_mqtt_ca_cert"]
    )
    external_mqtt_client_cert: str = _prop(
        lambda self: self._attrs["external_mqtt_client_cert"]
    )
    external_mqtt_client_key: str = _prop(
        lambda self: self._attrs["external_mqtt_client_key"]
    )
    external_mqtt_topic: str = _prop(lambda self: self._attrs["external_mqtt_topic"])
    enabled: bool = _prop(lambda self: self._attrs["enabled"])


class HTTP(Base):
    _schema = SCHEMA
    _table_name = "ingest_http"
    id: int = _prop(lambda self: self._attrs["ingest_id"])
    path_for_posts: str = _prop(lambda self: self._attrs["path_for_posts"])
    file_type: str = _prop(lambda self: self._attrs["file_type"])
    api_key: str = _prop(lambda self: self._attrs["api_key"])
    enabled: bool = _prop(lambda self: self._attrs["enabled"])


class Thing(Base, FromNameMixin, FromUUIDMixin):
    _schema = SCHEMA
    _table_name = "ingest"
    id: int = _prop(lambda self: self._attrs["id"])
    uuid = _prop(lambda self: str(self._attrs["uuid"]))
    name = _prop(lambda self: self._attrs["name"])
    project_id: int = _prop(lambda self: self._attrs["permission_group_id"])
    description: str | None = _prop(lambda self: self._attrs["description"])
    project: Project = _create(Project, f"select * from {_schema}.permission_group where id = %s", "project_id")  # fmt: skip
    s3_store: S3Store | None = _create(S3Store, f"select * from {_schema}.ingest where id = %s", "id", optional=True)  # fmt: skip
    mqtt: MQTT | None = _create(MQTT, f"select * from {_schema}.ingest_mqtt where ingest_id = %s", "id", optional=True)  # fmt: skip
    ext_sftp: ExtSFTP | None = _create(ExtSFTP, f"select * from {_schema}.ingest_external_sftp where ingest_id = %s","id", optional=True)  # fmt: skip
    ext_api: ExtAPI | None = _create(ExtAPI, f"select * from {_schema}.ingest_external_api where ingest_id = %s", "id", optional=True)  # fmt: skip
    ext_mqtt: ExtMQTT | None = _create(ExtMQTT, f"select * from {_schema}.ingest_external_mqtt where ingest_id = %s", "id", optional=True)  # fmt: skip
    http: HTTP | None = _create(HTTP, f"select * from {_schema}.ingest_http where ingest_id = %s", "id", optional=True)  # fmt: skip

    @property
    def ingest_type(self) -> IngestType:
        return IngestType(self._attrs["ingest_type"])

    database: Database = _prop(lambda self: self.project.database)
    raw_data_storage = s3_store
    external_sftp = ext_sftp
    external_api = ext_api
    properties = None
    legacy_qaqc_id = None

    # def get_legacy_qaqc(self) -> QAQC | None:
    #     if self.legacy_qaqc_id is None:
    #         return None
    #     query = f"select * from {self._schema}.qaqc where id = %s"
    #     res = self._fetchone(self._conn, query, self.legacy_qaqc_id)
    #     return QAQC._from_parent(res, self)
    #
    @classmethod
    def from_s3_bucket_name(
        cls: type[Self],
        bucket_name: str,
        dsn: str | Connection | None = None,
        caching: bool = True,
        **kwargs,
    ) -> Self:
        """
        Create a new Thing instance from an existing S3-bucket name.

        :param bucket_name: The S3 bucket_name.
        :param dsn: Postgres connection or connection string to make a DB
            connection with `psycopg.connect()`
        :param caching: If `True` (default) the object is cached and
            subsequently lookups will use the cached object. If `False`,
            the object is always fetched from its source (DB table).
        :param kwargs: All kwargs are passed on to the function
            `psycopg.connection`.
        :return: Returns a feta.Thing instance.
        """
        query = f"""select i.* from {cls._schema}.ingest i
                left join {cls._schema}.ingest_sftp s on i.id = s.ingest_id
                left join {cls._schema}.ingest_external_sftp es on i.id = es.ingest_id
                left join {cls._schema}.ingest_http h on i.id = h.ingest_id
                where es.bucket_name = %s or s.bucket_name = %s or h.bucket_name = %s"""
        conn = cls._get_connection(dsn, **kwargs)
        if not (
            res := cls._fetchall(conn, query, bucket_name, bucket_name, bucket_name)
        ):
            raise ObjectNotFound(f"No {cls.__name__} found for {bucket_name=}")
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {cls._schema}.thing for "
                f"{bucket_name=}. The returned Thing will be created "
                f"from the first result."
            )
        return cls(res[0], conn, caching)

    @classmethod
    def from_mqtt_user_name(
        cls: type[Self],
        mqtt_user_name: str,
        dsn: str | Connection | None = None,
        caching: bool = True,
        **kwargs,
    ) -> Self:
        """
        Create a new Thing instance from an existing mqtt username.

        :param mqtt_user_name: a MQTT username.
        :param dsn: Postgres connection or connection string to make a DB
            connection with `psycopg.connect()`
        :param caching: If `True` (default) the object is cached and
            subsequently lookups will use the cached object. If `False`,
            the object is always fetched from its source (DB table).
        :param kwargs: All kwargs are passed on to the function
            `psycopg.connection`.
        :return: Returns a feta.Thing instance.
        """
        query = (
            f"select i.* from {cls._schema}.ingest i join ingest_mqtt m on "
            "i.id = m.ingest_id where m.username = %s"
        )
        conn = cls._get_connection(dsn, **kwargs)
        if not (res := cls._fetchall(conn, query, mqtt_user_name)):
            raise ObjectNotFound(f"No {cls.__name__} found for {mqtt_user_name=}")
        if len(res) > 1:
            warnings.warn(
                f"Got multiple results from {cls._schema}.thing for "
                f"{mqtt_user_name=}. The returned Thing will be created "
                f"from the first result."
            )
        return cls(res[0], conn, caching)
