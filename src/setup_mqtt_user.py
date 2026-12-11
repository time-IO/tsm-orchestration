from __future__ import annotations

import json
import logging

import psycopg

from timeio.mqtt import AbstractHandler, mqtt_settings_from_env, MQTTMessage
from timeio.feta import Thing
from timeio.common import get_envvar
from timeio.journaling import Journal
from timeio.typehints import MqttPayload
from timeio.databases import Database

logger = logging.getLogger("mqtt-user-setup")
journal = Journal("System")


class CreateMqttUserHandler(AbstractHandler):
    def __init__(self):
        super().__init__(**mqtt_settings_from_env())
        self.db = Database(get_envvar("DATABASE_URL"))
        self.dsmdb_dsn = get_envvar("DSMDB_DSN")

    def act(self, content: MqttPayload.UpdateThing, message: MQTTMessage):
        thing = Thing.from_uuid(content["thing"], dsn=self.dsmdb_dsn)

        if not thing.mqtt:
            logger.info(f"Thing {thing.name} has no MQTT configuration. Skipping.")
            return

        user = thing.mqtt.user
        pw = thing.mqtt.password_hashed

        logger.info(f"create user. {user=}")
        created = self.create_user(thing, user, pw)
        action = "Created" if created else "Updated"
        journal.info(f"{action} MQTT user {user}", thing.uuid)

    def create_user(self, thing, user, pw) -> bool:
        """Returns True for insert and False for update"""
        sql = (
            "INSERT INTO mqtt_auth.mqtt_user (project_uuid, thing_uuid, username, "
            "password, description, db_schema) "
            "VALUES (%s, %s, %s, %s ,%s ,%s) "
            "ON CONFLICT (thing_uuid) "
            "DO UPDATE SET"
            " project_uuid = EXCLUDED.project_uuid,"
            " username = EXCLUDED.username,"
            " password=EXCLUDED.password,"
            " description = EXCLUDED.description,"
            " db_schema = EXCLUDED.db_schema "
            "RETURNING (xmax = 0)"
        )
        with self.db.connection() as conn:
            with conn.cursor() as c:
                c.execute(
                    sql,
                    (
                        thing.project.uuid,
                        thing.uuid,
                        user,
                        pw,
                        thing.description,
                        thing.database.username,
                    ),
                )
                return c.fetchone()[0]


if __name__ == "__main__":
    CreateMqttUserHandler.main()
