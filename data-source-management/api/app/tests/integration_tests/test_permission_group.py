import pytest
from fastapi_filters import FilterOperator
from sqlmodel import Session

from access_scope import AccessScope
from dependencies import engine
from models import PermissionGroup, PermissionGroupRepository
from models.filters import PermissionGroupFilter

GROUP_NAMES = ["VO:Alpha", "VO:Beta:Gamma"]


@pytest.fixture(scope="module", autouse=True)
def groups():
    with Session(engine) as session:
        groups = [
            PermissionGroup(name=name, entitlement=f"urn:test:group:{name}")
            for name in GROUP_NAMES
        ]
        session.add_all(groups)
        session.commit()
        yield
        for group in groups:
            session.delete(group)
        session.commit()


@pytest.mark.parametrize(
    "search, expected_names",
    [
        ("%alpha%", ["VO:Alpha"]),
        ("%vo%", []),
        ("%beta%", ["VO:Beta:Gamma"]),
        ("%gamma%", ["VO:Beta:Gamma"]),
    ],
)
def test_name_filter_excludes_the_vo_prefix(search, expected_names):
    with Session(engine) as session:
        groups = PermissionGroupRepository(session).find_allowed_all(
            access_scope=AccessScope([], is_superuser=True),
            filters=PermissionGroupFilter(name={FilterOperator.ilike: search}),
        )

    assert [group.name for group in groups] == expected_names
