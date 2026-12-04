import pytest
from sqlalchemy import select

from app.db import Lead, LeadStatus, SessionLocal, add_new_leads
from app.models import OsmSalon


def salon(osm_id: str, domain: str) -> OsmSalon:
    return OsmSalon(osm_id=osm_id, city="Київ", website=f"https://{domain}", domain=domain)


@pytest.fixture
def session():
    with SessionLocal() as session:
        yield session
        session.rollback()


def test_new_salons_are_added_with_found_status(session):
    added, duplicates = add_new_leads(session, [salon("node/t1", "t1.test"), salon("node/t2", "t2.test")])
    assert (added, duplicates) == (2, 0)
    statuses = session.scalars(select(Lead.status).where(Lead.osm_id.in_(["node/t1", "node/t2"]))).all()
    assert statuses == [LeadStatus.FOUND, LeadStatus.FOUND]


def test_same_osm_id_is_not_added_twice(session):
    add_new_leads(session, [salon("node/t1", "t1.test")])
    assert add_new_leads(session, [salon("node/t1", "t1.test")]) == (0, 1)


def test_chain_with_same_domain_is_one_lead(session):
    added, duplicates = add_new_leads(
        session, [salon("node/t1", "chain.test"), salon("node/t2", "chain.test")]
    )
    assert (added, duplicates) == (1, 1)


def test_empty_list(session):
    assert add_new_leads(session, []) == (0, 0)
