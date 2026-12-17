from __future__ import annotations

import re
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Json

MIGRATIONS_DIR = Path(__file__).parents[2] / "flyway/migrations/public"


def render_migration(filename: str, placeholders: dict[str, str] | None = None) -> str:
    """Return the SQL of a migration with its Flyway placeholders filled in.

    :param filename: Name of a file in ``flyway/migrations/public``.
    :param placeholders: Values by placeholder name (case-insensitive), e.g.
        ``{"sms_access_type": "db"}`` for ``${sms_access_type}``.
    :raises ValueError: If the migration uses a placeholder without a value.
    """
    values = {k.lower(): v for k, v in (placeholders or {}).items()}

    def resolve(match: re.Match) -> str:
        name = match[1].lower()
        if name not in values:
            raise ValueError(f"no value for placeholder '{match[1]}' in {filename}")
        return values[name]

    script = (MIGRATIONS_DIR / filename).read_text()
    return re.sub(r"\$\{([^}]+)\}", resolve, script)


def run_migration(
    conn: psycopg.Connection,
    filename: str,
    placeholders: dict[str, str] | None = None,
) -> list[str]:
    """Run a single migration in one transaction and return its warnings.

    Earlier migrations are not applied and the Flyway history is not written, so
    the tables the migration needs must already exist. If the migration fails, its
    changes are rolled back and the database error is raised.

    :param conn: Connection to the test database.
    :param filename: Name of a file in ``flyway/migrations/public``.
    :param placeholders: Values for Flyway placeholders, see `render_migration`.
    :return: Messages raised with ``RAISE WARNING``, in order.
    """
    script = render_migration(filename, placeholders)
    warnings = []

    def collect(diagnostic):
        if diagnostic.severity_nonlocalized == "WARNING":
            warnings.append(diagnostic.message_primary)

    conn.add_notice_handler(collect)
    try:
        with conn.transaction():
            conn.execute("SET LOCAL client_min_messages = warning")
            conn.execute(script)
    finally:
        conn.remove_notice_handler(collect)
    return warnings


def insert_row(conn: psycopg.Connection, table: str, **values) -> dict:
    """Insert a row into any table and return it, including generated columns.

    :param table: Table name with schema, e.g. ``"public.sms_datastream_link"``.
    :param values: Values by column name. Dicts are stored as JSON.
    """
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
        sql.Identifier(*table.split(".")),
        sql.SQL(", ").join(map(sql.Identifier, values)),
        sql.SQL(", ").join(sql.Placeholder() * len(values)),
    )
    params = [Json(v) if isinstance(v, dict) else v for v in values.values()]
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchone()
