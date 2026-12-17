import pytest

from .testdata import DSM_DATA, DSM_TABLES, SMS_DATA, SMS_TABLES


@pytest.fixture
def sms(db):
    """Database with the SMS tables and three device mounts on two things."""
    db.execute(SMS_TABLES)
    db.execute(SMS_DATA)
    return db


@pytest.fixture
def dsm(sms):
    """Database with the SMS tables, the DSM QC tables and two projects."""
    sms.execute(DSM_TABLES)
    sms.execute(DSM_DATA)
    return sms
