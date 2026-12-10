from __future__ import annotations

import logging
import json

from requests.exceptions import HTTPError

from timeio.mqtt import AbstractHandler, MQTTMessage
from timeio.common import get_envvar, get_envvar_as_list, setup_logging
from timeio.feta import Thing
from timeio.typehints import MqttPayload
from timeio.journaling import Journal
from timeio.databases import DBapi
from timeio.ext_api import (
    ExtApiSyncer,
    BoschApiSyncer,
    TsystemsApiSyncer,
    UbaApiSyncer,
    DwdApiSyncer,
    TtnApiSyncer,
    NmApiSyncer,
    SensotoApiSyncer,
    ZentraApiSyncer,
    MyAtmosphereApiSyncer,
    ExtApiRequestError,
    ExtApiPartialResult,
    NoHttpsError,
)

logger = logging.getLogger("sync-extapi-manager")
journal = Journal("sync_ext_apis")


class SyncExtApiManager(AbstractHandler):

    def __init__(self):
        super().__init__(
            topics=get_envvar_as_list("TOPIC"),
            mqtt_broker=get_envvar("MQTT_BROKER"),
            mqtt_user=get_envvar("MQTT_USER"),
            mqtt_password=get_envvar("MQTT_PASSWORD"),
            mqtt_client_id=get_envvar("MQTT_CLIENT_ID"),
            mqtt_qos=get_envvar("MQTT_QOS", cast_to=int),
            mqtt_clean_session=get_envvar("MQTT_CLEAN_SESSION", cast_to=bool),
        )
        self.dbapi = DBapi(
            get_envvar("DB_API_BASE_URL"), get_envvar("DB_API_AUTH_TOKEN")
        )
        self.dsmdb_dsn = get_envvar("DSMDB_DSN")
        self.pub_topic = get_envvar("TOPIC_DATA_PARSED")
        self.sync_handlers: dict[str, ExtApiSyncer] = {
            "tsystems": TsystemsApiSyncer(),
            "bosch": BoschApiSyncer(),
            "uba": UbaApiSyncer(),
            "dwd": DwdApiSyncer(),
            "ttn": TtnApiSyncer(),
            "nm": NmApiSyncer(),
            "sensoto": SensotoApiSyncer(),
            "zentra": ZentraApiSyncer(),
            "myatmosphere": MyAtmosphereApiSyncer(),
        }

    def act(self, content: MqttPayload.SyncExtApiT, message: MQTTMessage):
        thing = Thing.from_uuid(content["thing"], dsn=self.dsmdb_dsn)
        ext_api_name = thing.ext_api.api_type_name
        syncer = self.sync_handlers[ext_api_name]
        try:
            data = syncer.fetch_api_data(thing, content)
        except ExtApiPartialResult as e:
            journal.warning(e.msg, thing.uuid)
            data = e.data
        except (ExtApiRequestError, NoHttpsError) as e:
            journal.error(e.msg, thing.uuid)
            return
        except Exception as e:
            journal.error(
                f"Unknown error in fetching data. Please check URL.", thing.uuid
            )
            logger.exception(e)
            return
        try:
            obs = syncer.do_parse(data)
            self.dbapi.upsert_observations_and_datastreams(
                thing.uuid, obs, mutable=False
            )
        except HTTPError as e:
            journal.error(
                f"Insert/upsert into timeioDB for thing '{thing.name}' failed",
                thing.uuid,
            )
            raise e
        except Exception as e:
            journal.error(
                f"Error in processing data for thing '{thing.name}'", thing.uuid
            )
            raise e

        self.mqtt_client.publish(
            topic=self.pub_topic,
            payload=json.dumps(
                {
                    "thing_uuid": thing.uuid,
                    "start_date": content["datetime_from"],
                    "end_date": content["datetime_to"],
                }
            ),
            qos=self.mqtt_qos,
        )
        journal.info(
            f"Successfully inserted {len(obs)} "
            f"observations from API '{ext_api_name}' "
            f"for thing '{thing.name}' into timeIO DB",
            thing.uuid,
        )


if __name__ == "__main__":
    setup_logging(get_envvar("LOG_LEVEL", "INFO"))
    SyncExtApiManager().run_loop()
