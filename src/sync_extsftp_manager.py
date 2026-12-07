#!/usr/bin/env python3
from __future__ import annotations

import io
import logging

from urllib.parse import urlparse
from paramiko import WarningPolicy
from timeio.mqtt import AbstractHandler, MQTTMessage
from timeio.common import get_envvar, get_envvar_as_list, setup_logging
from timeio.crypto import decrypt, get_crypt_key
from timeio.remote_fs import MinioFS, SftpFS, sync, FtpFS
from timeio.feta import Thing
from timeio.typehints import MqttPayload
from timeio.journaling import Journal

logger = logging.getLogger("sync-ext-sftp")
journal = Journal("sync_ext_sftp")

USAGE = """
Usage: sftp_sync.py THING_UUID
Sync external SFTP files to minio storage.

Arguments
  THING_UUID        UUID of the thing.

Additional set the following environment variables:

  MINIO_URL         Minio URL to sync to.
  MINIO_USER        Minio user with r/w privileges
  MINIO_PASSWORD    Password for minio user above.
  MINIO_SECURE      Use minio secure connection; [true, false, 1, 0]
  DSMDB_DSN         DB which stores the credentials for the external sftp server
                    (source of sync) and also the (existing) bucket-name for the
                    target S3 storage. See also DSN format below.

  LOG_LEVEL         Set the verbosity, defaults to INFO.
                    [DEBUG, INFO, WARNING, ERROR, CRITICAL]
  FERNET_ENCRYPTION_SECRET  Secret used to decrypt sensitive information from
                    the Config-DB.

DSN format:
  postgresql://[user[:password]@][netloc][:port][/dbname]
"""


def _decrypt_optional(value: str | None) -> str | None:
    """Decrypt a stored secret; an unset secret stays None (decrypt("") raises)."""
    return decrypt(value, get_crypt_key()) if value else None


class SyncExtSftpManager(AbstractHandler):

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
        self.dsmdb_dsn = get_envvar("DSMDB_DSN")

    def act(self, content: MqttPayload.SyncExtSftpT, message: MQTTMessage):
        thing = Thing.from_uuid(content["thing"], dsn=self.dsmdb_dsn)
        minio_secure = get_envvar("MINIO_SECURE").lower() not in ["false", "0"]
        try:
            target = MinioFS.from_credentials(
                endpoint=get_envvar("MINIO_URL"),
                access_key=get_envvar("MINIO_USER"),
                secret_key=get_envvar("MINIO_PASSWORD"),
                bucket_name=thing.s3_store.bucket,
                secure=minio_secure,
            )
        except Exception as e:
            # details stay in the log, they may contain internal information
            journal.error(
                f"Failed to open the raw data storage ({type(e).__name__}).",
                thing.uuid,
            )
            logger.error(f"Failed to open bucket {thing.s3_store.bucket}: {e}")
            return
        uri = urlparse(thing.ext_sftp.uri)
        scheme = uri.scheme.lower()
        if scheme != "ftp":
            scheme = "sftp"
        fs_class = {
            "ftp": FtpFS,
            "sftp": SftpFS,
        }.get(scheme)
        try:
            # A thing uses either a password or a key; the other one is empty.
            priv_key = _decrypt_optional(thing.ext_sftp.ssh_priv_key)
            password = _decrypt_optional(thing.ext_sftp.password)
            source = fs_class.from_credentials(
                uri=thing.ext_sftp.uri,
                username=thing.ext_sftp.user,
                password=password,
                path=thing.ext_sftp.path,
                keyfile_path=io.StringIO(priv_key) if priv_key else None,
                missing_host_key_policy=WarningPolicy(),
            )
        except Exception as e:
            msg = f"Failed to create {scheme} client. Reason: {e}"
            journal.error(msg, thing.uuid)
            logger.error(msg)
            return
        sync(
            source,
            target,
            thing.uuid,
            scheme,
            datetime_from=content.get("datetime_from"),
            datetime_to=content.get("datetime_to"),
        )
        source.close()


if __name__ == "__main__":
    setup_logging(get_envvar("LOG_LEVEL", "INFO"))
    SyncExtSftpManager().run_loop()
