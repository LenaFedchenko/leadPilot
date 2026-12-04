from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

import httpx

from app.config import get_settings
from app.db import Lead

API_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LENGTH = 4000
KYIV = ZoneInfo("Europe/Kyiv")
MONTHS = (
    "січня",
    "лютого",
    "березня",
    "квітня",
    "травня",
    "червня",
    "липня",
    "серпня",
    "вересня",
    "жовтня",
    "листопада",
    "грудня",
)


class TelegramError(Exception):
    pass


def send_message(text: str) -> None:
    settings = get_settings()
    try:
        response = httpx.post(
            API_URL.format(token=settings.telegram_bot_token),
            json={
                "chat_id": settings.telegram_chat_id,
                "text": text,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            },
            timeout=20,
        )
    except httpx.HTTPError as exc:
        raise TelegramError(exc.__class__.__name__) from exc
    if response.status_code != 200:
        raise TelegramError(f"HTTP {response.status_code}: {response.text[:200]}")


def ukrainian_date(moment: datetime) -> str:
    local = moment.astimezone(KYIV)
    return f"{local.day} {MONTHS[local.month - 1]}"


def format_summary(funnel: dict[str, int], new_leads: int, moment: datetime) -> str:
    lines = [
        f"📊 <b>LeadPilot · {ukrainian_date(moment)}</b>",
        "",
        f"Знайдено салонів із сайтом: {funnel['total']}",
        f"Сайт працює: {funnel['site_ok']}",
        f"Без онлайн-запису: {funnel['no_booking']}",
        f"Кваліфіковано: {funnel['qualified']}",
    ]
    queue = funnel["waiting_check"] + funnel["waiting_ai"]
    if queue:
        lines.append(f"У черзі: перевірка сайтів {funnel['waiting_check']}, AI-оцінка {funnel['waiting_ai']}")
    lines.append("")
    if new_leads:
        lines.append(f"🔥 <b>Нових лідів: {new_leads}</b>")
    else:
        lines.append("Нових лідів немає")
    return "\n".join(lines)


def format_lead(lead: Lead) -> str:
    name = lead.name
    if not name:
        name = lead.domain
    lines = [f"⭐ <b>{lead.score}</b> · <b>{escape(name)}</b> · {escape(lead.city)}"]
    if lead.score_reason:
        lines.append(escape(lead.score_reason))
    lines.append("")
    contacts = [
        ("🌐", lead.website),
        ("✉️", lead.email),
        ("📷", lead.instagram),
        ("✈️", lead.telegram),
        ("📞", lead.phone),
    ]
    for icon, value in contacts:
        if value:
            lines.append(f"{icon} {escape(value)}")
    if lead.message_draft:
        lines.append("")
        lines.append("<b>Чернетка:</b>")
        lines.append(f"<pre>{escape(lead.message_draft)}</pre>")
    text = "\n".join(lines)
    if len(text) > MAX_LENGTH:
        text = text[:MAX_LENGTH]
    return text
