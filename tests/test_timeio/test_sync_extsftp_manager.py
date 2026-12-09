#! /usr/bin/env python
# -*- coding: utf-8 -*-

import os
import sys
from unittest.mock import MagicMock

import pytest
from cryptography.fernet import Fernet

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

import sync_extsftp_manager as mod
from timeio.crypto import encrypt

KEY = Fernet.generate_key().decode()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("FERNET_ENCRYPTION_SECRET", KEY)
    monkeypatch.setenv("MINIO_SECURE", "false")
    monkeypatch.setenv("MINIO_URL", "object-storage:9000")
    monkeypatch.setenv("MINIO_USER", "user")
    monkeypatch.setenv("MINIO_PASSWORD", "secret")
    mocks = MagicMock()
    monkeypatch.setattr(mod, "Thing", mocks.Thing)
    monkeypatch.setattr(mod, "MinioFS", mocks.MinioFS)
    monkeypatch.setattr(mod, "SftpFS", mocks.SftpFS)
    monkeypatch.setattr(mod, "sync", mocks.sync)
    monkeypatch.setattr(mod, "journal", mocks.journal)
    return mocks


def _thing(mocks, password="", ssh_priv_key=""):
    thing = mocks.Thing.from_uuid.return_value
    thing.uuid = "00000000-0000-0000-0000-000000000000"
    thing.s3_store.bucket = "bucket"
    thing.ext_sftp.uri = "sftp://example.com"
    thing.ext_sftp.user = "user"
    thing.ext_sftp.path = "/data"
    thing.ext_sftp.password = encrypt(password, KEY) if password else password
    thing.ext_sftp.ssh_priv_key = (
        encrypt(ssh_priv_key, KEY) if ssh_priv_key else ssh_priv_key
    )
    return thing


def _act(mocks):
    manager = mod.SyncExtSftpManager.__new__(mod.SyncExtSftpManager)
    manager.dsmdb_dsn = "postgresql://unused"
    manager.act({"thing": "00000000-0000-0000-0000-000000000000"}, MagicMock())


def test_password_only_thing_skips_empty_key(env):
    _thing(env, password="pw")
    _act(env)
    kwargs = env.SftpFS.from_credentials.call_args.kwargs
    assert kwargs["password"] == "pw"
    assert kwargs["keyfile_path"] is None
    env.sync.assert_called_once()
    env.journal.error.assert_not_called()


def test_key_only_thing_skips_empty_password(env):
    _thing(env, ssh_priv_key="KEY")
    _act(env)
    kwargs = env.SftpFS.from_credentials.call_args.kwargs
    assert kwargs["password"] is None
    assert kwargs["keyfile_path"].read() == "KEY"
    env.sync.assert_called_once()


def test_missing_bucket_is_journaled_not_raised(env):
    _thing(env, password="pw")
    env.MinioFS.from_credentials.side_effect = RuntimeError("NoSuchBucket")
    _act(env)
    env.journal.error.assert_called_once()
    env.SftpFS.from_credentials.assert_not_called()
    env.sync.assert_not_called()
