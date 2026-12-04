import time
from functools import lru_cache
from pathlib import Path

from openai import APIConnectionError, APITimeoutError, InternalServerError, OpenAI, RateLimitError

from app.config import get_settings
from app.db import Lead
from app.models import QualifyAnswer

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
RETRY_DELAYS = (10, 30, 60)
TEMPORARY_ERRORS = (APIConnectionError, APITimeoutError, InternalServerError)


class AiError(Exception):
    pass


class AiUnavailable(AiError):
    pass


class AiRateLimited(AiUnavailable):
    pass


@lru_cache
def get_client() -> OpenAI:
    settings = get_settings()
    return OpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url, timeout=180, max_retries=0)


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def system_prompt() -> str:
    return load_prompt("score") + "\n\n" + load_prompt("message")


def describe_lead(lead: Lead) -> str:
    name = lead.name
    if not name:
        name = "назва невідома"
    notes = lead.site_notes
    if not notes:
        notes = "немає даних"
    lines = [
        f"Салон: {name}",
        f"Місто: {lead.city}",
        f"Сайт: {lead.website}",
        "Результати перевірки сайту:",
        notes,
    ]
    return "\n".join(lines)


def ask(lead: Lead) -> QualifyAnswer:
    messages = [
        {"role": "system", "content": system_prompt()},
        {"role": "user", "content": describe_lead(lead)},
    ]
    last_error = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            response = get_client().chat.completions.parse(
                model=get_settings().llm_model,
                messages=messages,
                response_format=QualifyAnswer,
            )
        except RateLimitError as exc:
            last_error = AiRateLimited("ліміт запитів до AI вичерпано")
            last_error.__cause__ = exc
        except TEMPORARY_ERRORS as exc:
            last_error = AiUnavailable(f"AI тимчасово недоступний ({exc.__class__.__name__})")
            last_error.__cause__ = exc
        else:
            answer = response.choices[0].message.parsed
            if answer is None:
                raise AiError("AI повернув відповідь не за схемою")
            return answer
        if attempt < len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt])
    raise last_error


def clamp_score(score: int) -> int:
    if score < 0:
        return 0
    if score > 100:
        return 100
    return score


def qualify_lead(lead: Lead) -> QualifyAnswer:
    answer = ask(lead)
    answer.score = clamp_score(answer.score)
    answer.reason = answer.reason.strip()
    answer.message = answer.message.strip()
    return answer
