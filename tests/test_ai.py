import httpx
import pytest
from openai import InternalServerError, RateLimitError

from app import ai
from app.config import Settings
from app.db import Lead, LeadStatus, apply_qualification
from app.models import QualifyAnswer


def lead(**fields) -> Lead:
    data = {
        "osm_id": "node/1",
        "city": "Київ",
        "name": "Beauty Room",
        "website": "https://beautyroom.ua",
        "domain": "beautyroom.ua",
        "site_notes": "Онлайн-запис: немає\nЧат на сайті: немає",
        "status": LeadStatus.CHECKED,
    }
    data.update(fields)
    return Lead(**data)


class FakeCompletions:
    def __init__(self, outcomes: list):
        self.outcomes = outcomes
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        message = type("Message", (), {"parsed": outcome})()
        choice = type("Choice", (), {"message": message})()
        return type("Response", (), {"choices": [choice]})()


def install_fake(monkeypatch, outcomes: list) -> FakeCompletions:
    completions = FakeCompletions(outcomes)
    client = type("Client", (), {"chat": type("Chat", (), {"completions": completions})()})()
    monkeypatch.setattr(ai, "get_client", lambda: client)
    monkeypatch.setattr(ai, "RETRY_DELAYS", (0, 0))
    return completions


def rate_limit_error() -> RateLimitError:
    response = httpx.Response(429, request=httpx.Request("POST", "https://llm.test"))
    return RateLimitError("quota", response=response, body=None)


def test_describe_lead_contains_salon_data():
    text = ai.describe_lead(lead())
    assert "Салон: Beauty Room" in text
    assert "Місто: Київ" in text
    assert "Онлайн-запис: немає" in text


def test_describe_lead_without_name():
    assert "Салон: назва невідома" in ai.describe_lead(lead(name=None))


def test_system_prompt_joins_both_prompts():
    prompt = ai.system_prompt()
    assert "score" in prompt
    assert "message" in prompt


@pytest.mark.parametrize("raw, expected", [(-5, 0), (55, 55), (140, 100)])
def test_clamp_score(raw, expected):
    assert ai.clamp_score(raw) == expected


def test_qualify_lead_returns_clean_answer(monkeypatch):
    completions = install_fake(monkeypatch, [QualifyAnswer(score=120, reason=" Добре ", message=" Вітаю! ")])
    answer = ai.qualify_lead(lead())
    assert (answer.score, answer.reason, answer.message) == (100, "Добре", "Вітаю!")
    assert completions.calls[0]["response_format"] is QualifyAnswer


def test_broken_answer_raises_ai_error(monkeypatch):
    install_fake(monkeypatch, [None])
    with pytest.raises(ai.AiError, match="не за схемою"):
        ai.qualify_lead(lead())


def test_rate_limit_is_retried_then_succeeds(monkeypatch):
    completions = install_fake(monkeypatch, [rate_limit_error(), QualifyAnswer(score=70, reason="r", message="m")])
    assert ai.qualify_lead(lead()).score == 70
    assert len(completions.calls) == 2


def test_rate_limit_after_all_retries(monkeypatch):
    install_fake(monkeypatch, [rate_limit_error(), rate_limit_error(), rate_limit_error()])
    with pytest.raises(ai.AiRateLimited):
        ai.qualify_lead(lead())


def test_high_score_is_qualified_with_signature():
    item = lead()
    apply_qualification(item, QualifyAnswer(score=80, reason="Підходить", message="Вітаю!"), 60, "Олена, LeadPilot")
    assert item.status == LeadStatus.QUALIFIED
    assert item.message_draft == "Вітаю!\n\nОлена, LeadPilot"
    assert item.qualified_at is not None


def test_low_score_is_not_fit_without_draft():
    item = lead()
    apply_qualification(item, QualifyAnswer(score=40, reason="Слабкий", message="Вітаю!"), 60, "")
    assert item.status == LeadStatus.NOT_FIT
    assert item.message_draft is None
    assert item.score == 40


def test_signature_from_settings():
    base = {
        "cities": "Київ",
        "overpass_urls": "x",
        "llm_api_key": "k",
        "llm_base_url": "u",
        "llm_model": "m",
        "database_url": "d",
        "telegram_bot_token": "t",
        "telegram_chat_id": "c",
        "api_token": "a",
        "_env_file": None,
    }
    assert Settings(**base, sender_name="Олена", sender_company="LeadPilot").signature == "Олена, LeadPilot"
    assert Settings(**base, sender_name="Олена", sender_company=" ").signature == "Олена"
    assert Settings(**base).signature == ""


def server_error() -> InternalServerError:
    response = httpx.Response(503, request=httpx.Request("POST", "https://llm.test"))
    return InternalServerError("overloaded", response=response, body=None)


def test_server_overload_after_all_retries_pauses_instead_of_failing(monkeypatch):
    install_fake(monkeypatch, [server_error(), server_error(), server_error()])
    with pytest.raises(ai.AiUnavailable, match="тимчасово недоступний"):
        ai.qualify_lead(lead())


def test_rate_limit_is_also_unavailable():
    assert issubclass(ai.AiRateLimited, ai.AiUnavailable)
