from datetime import UTC, datetime

import pytest

from app import telegram
from app.db import Lead, LeadStatus

FUNNEL = {"total": 253, "site_ok": 144, "no_booking": 70, "qualified": 22, "waiting_check": 0, "waiting_ai": 40}


def lead(**fields) -> Lead:
    data = {
        "osm_id": "node/1",
        "city": "Київ",
        "name": "Салон <Краса> & Co",
        "website": "https://krasa.ua",
        "domain": "krasa.ua",
        "email": "info@krasa.ua",
        "instagram": "https://instagram.com/krasa",
        "score": 85,
        "score_reason": "Немає онлайн-запису",
        "message_draft": "Вітаємо!\n\nОлена, LeadPilot",
        "status": LeadStatus.QUALIFIED,
    }
    data.update(fields)
    return Lead(**data)


def test_ukrainian_date_uses_kyiv_time():
    assert telegram.ukrainian_date(datetime(2026, 12, 4, 23, 30, tzinfo=UTC)) == "5 грудня"


def test_summary_with_new_leads():
    text = telegram.format_summary(FUNNEL, 3, datetime(2026, 12, 4, 7, 0, tzinfo=UTC))
    assert "LeadPilot · 4 грудня" in text
    assert "Кваліфіковано: 22" in text
    assert "AI-оцінка 40" in text
    assert "Нових лідів: 3" in text


def test_summary_without_new_leads_and_queue():
    funnel = dict(FUNNEL, waiting_ai=0)
    text = telegram.format_summary(funnel, 0, datetime(2026, 12, 4, 7, 0, tzinfo=UTC))
    assert "Нових лідів немає" in text
    assert "У черзі" not in text


def test_lead_card_escapes_html_and_shows_contacts():
    text = telegram.format_lead(lead())
    assert "Салон &lt;Краса&gt; &amp; Co" in text
    assert "✉️ info@krasa.ua" in text
    assert "📷 https://instagram.com/krasa" in text
    assert "📞" not in text
    assert "<pre>Вітаємо!\n\nОлена, LeadPilot</pre>" in text


def test_lead_card_without_name_uses_domain():
    assert "<b>krasa.ua</b>" in telegram.format_lead(lead(name=None))


class FakeResponse:
    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text


def test_send_message_posts_html(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append((url, json))
        return FakeResponse(200)

    monkeypatch.setattr(telegram.httpx, "post", fake_post)
    telegram.send_message("<b>hi</b>")
    url, payload = calls[0]
    assert url.endswith("/sendMessage")
    assert payload["parse_mode"] == "HTML"
    assert payload["text"] == "<b>hi</b>"


def test_send_message_raises_on_telegram_error(monkeypatch):
    monkeypatch.setattr(telegram.httpx, "post", lambda url, json, timeout: FakeResponse(400, "Bad Request"))
    with pytest.raises(telegram.TelegramError, match="HTTP 400"):
        telegram.send_message("x")
