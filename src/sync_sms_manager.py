from __future__ import annotations

import logging


from timeio.mqtt import AbstractHandler, mqtt_settings_from_env, MQTTMessage
from timeio.common import get_envvar
from timeio.typehints import MqttPayload
from timeio.sms import SmsMaterializedViewsSyncer, SmsCVSyncer

logger = logging.getLogger("sync-sms-manager")


class SyncSmsManager(AbstractHandler):

    def __init__(self):
        super().__init__(**mqtt_settings_from_env())
        self.cv_api_url = get_envvar("CV_API_URL")
        self.db_conn_str = get_envvar("DATABASE_DSN")

    def act(self, content: MqttPayload.SyncSmsT, message: MQTTMessage):
        origin = content["origin"]

        if origin == "sms_backend":
            syncer = SmsMaterializedViewsSyncer(self.db_conn_str)
            syncer.collect_materialized_views()
            syncer.update_materialized_views()

        elif origin == "sms_cv":
            syncer = SmsCVSyncer(self.cv_api_url, self.db_conn_str)
            syncer.sync()


if __name__ == "__main__":
    SyncSmsManager.main()
