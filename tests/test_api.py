import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import Lead, LeadStatus, engine, get_session
from app.main import app

TEST_CITY = "Тестове місто"


@pytest.fixture
def session():
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
    app.dependency_overrides[get_session] = lambda: session
    yield session
    app.dependency_overrides.clear()
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(session) -> TestClient:
    return TestClient(app, headers={"X-API-Key": get_settings().api_token})


def add_lead(session: Session, number: int, status: LeadStatus, score: int | None = None) -> Lead:
    lead = Lead(
        osm_id=f"node/api-test-{number}",
        city=TEST_CITY,
        name=f"Салон {number}",
        website=f"https://api-test-{number}.test",
        domain=f"api-test-{number}.test",
        status=status,
        score=score,
    )
    session.add(lead)
    session.flush()
    return lead


def test_health_is_public():
    assert TestClient(app).get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("method, path", [("get", "/leads"), ("get", "/stats"), ("patch", "/leads/1")])
def test_endpoints_require_api_key(session, method, path):
    assert getattr(TestClient(app), method)(path).status_code == 401


def test_list_filters_and_sorts_by_score(session, client):
    add_lead(session, 1, LeadStatus.QUALIFIED, 70)
    add_lead(session, 2, LeadStatus.QUALIFIED, 90)
    add_lead(session, 3, LeadStatus.NOT_FIT, 40)
    data = client.get("/leads", params={"city": TEST_CITY, "status": "Кваліфіковано"}).json()
    names = []
    for item in data["items"]:
        names.append(item["name"])
    assert data["total"] == 2
    assert names == ["Салон 2", "Салон 1"]


def test_list_min_score_and_pagination(session, client):
    for number in range(1, 6):
        add_lead(session, number, LeadStatus.QUALIFIED, 50 + number * 10)
    data = client.get("/leads", params={"city": TEST_CITY, "min_score": 80, "limit": 2}).json()
    assert data["total"] == 3
    assert len(data["items"]) == 2


def test_get_lead_and_404(session, client):
    lead = add_lead(session, 1, LeadStatus.QUALIFIED, 80)
    assert client.get(f"/leads/{lead.id}").json()["domain"] == "api-test-1.test"
    assert client.get("/leads/999999999").status_code == 404


def test_patch_manual_status(session, client):
    lead = add_lead(session, 1, LeadStatus.QUALIFIED, 80)
    response = client.patch(f"/leads/{lead.id}", json={"status": "Зв'язалися"})
    assert response.status_code == 200
    assert response.json()["status"] == "Зв'язалися"
    back = client.patch(f"/leads/{lead.id}", json={"status": "Кваліфіковано"})
    assert back.json()["status"] == "Кваліфіковано"


def test_patch_rejects_system_status(session, client):
    lead = add_lead(session, 1, LeadStatus.QUALIFIED, 80)
    assert client.patch(f"/leads/{lead.id}", json={"status": "Перевірено"}).status_code == 422


def test_patch_rejects_not_qualified_lead(session, client):
    lead = add_lead(session, 1, LeadStatus.NOT_FIT, 30)
    assert client.patch(f"/leads/{lead.id}", json={"status": "Цікаво"}).status_code == 409


def test_patch_rejects_unknown_status(session, client):
    lead = add_lead(session, 1, LeadStatus.QUALIFIED, 80)
    assert client.patch(f"/leads/{lead.id}", json={"status": "Щось"}).status_code == 422


def test_stats_counts_city_and_statuses(session, client):
    add_lead(session, 1, LeadStatus.QUALIFIED, 80)
    add_lead(session, 2, LeadStatus.CONTACTED, 85)
    add_lead(session, 3, LeadStatus.NO_CONTACT)
    data = client.get("/stats").json()
    city = None
    for row in data["by_city"]:
        if row["city"] == TEST_CITY:
            city = row
    assert city == {"city": TEST_CITY, "total": 3, "qualified": 2}
    assert data["by_status"]["Кваліфіковано"] >= 1
    assert data["funnel"]["total"] >= 3


def test_cors_allows_dashboard_origin(session):
    origin = get_settings().dashboard_origin
    response = TestClient(app).options(
        "/leads",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "X-API-Key"},
    )
    assert response.headers["access-control-allow-origin"] == origin


def test_qualify_keeps_lead_in_queue_when_ai_is_unavailable(session, client, monkeypatch):
    from app import ai
    from app import main

    lead = add_lead(session, 1, LeadStatus.CHECKED)

    def unavailable(_lead):
        raise ai.AiUnavailable("AI тимчасово недоступний (InternalServerError)")

    monkeypatch.setattr(main.ai, "qualify_lead", unavailable)
    monkeypatch.setattr(main, "leads_to_qualify", lambda _session, _limit: [lead])
    data = client.post("/qualify").json()
    assert data["stopped"] == "AI тимчасово недоступний (InternalServerError)"
    assert data["processed"] == 0
    assert lead.status == LeadStatus.CHECKED
