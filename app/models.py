import enum
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class LeadStatus(str, enum.Enum):
    FOUND = "Знайдено"
    CHECKED = "Перевірено"
    NO_CONTACT = "Немає контакту"
    NOT_FIT = "Не підходить"
    QUALIFIED = "Кваліфіковано"
    ERROR = "Помилка"
    CONTACTED = "Зв'язалися"
    INTERESTED = "Цікаво"
    REJECTED = "Відмова"


class OsmSalon(BaseModel):
    osm_id: str
    city: str
    name: str | None = None
    address: str | None = None
    website: str
    domain: str
    email: str | None = None
    phone: str | None = None
    instagram: str | None = None
    telegram: str | None = None
    viber: str | None = None


class CityDiscoverResult(BaseModel):
    city: str
    with_website: int = 0
    skipped_not_site: int = 0
    duplicates: int = 0
    added: int = 0
    error: str | None = None


class DiscoverResult(BaseModel):
    added: int
    cities: list[CityDiscoverResult]


class SiteCheck(BaseModel):
    reachable: bool
    error: str | None = None
    pages_checked: int = 0
    booking: list[str] = []
    chat: list[str] = []
    email: str | None = None
    phone: str | None = None
    instagram: str | None = None
    telegram: str | None = None
    viber: str | None = None
    whatsapp: bool = False


class CheckSitesResult(BaseModel):
    checked: int = 0
    passed: int = 0
    not_fit: int = 0
    no_contact: int = 0
    errors: int = 0
    remaining: int = 0


class QualifyAnswer(BaseModel):
    score: int
    reason: str
    message: str


class QualifyResult(BaseModel):
    processed: int = 0
    qualified: int = 0
    not_fit: int = 0
    errors: int = 0
    remaining: int = 0
    stopped: str | None = None


class DigestResult(BaseModel):
    new_leads: int
    sent: int


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    osm_id: str
    city: str
    name: str | None
    address: str | None
    website: str | None
    domain: str | None
    email: str | None
    phone: str | None
    instagram: str | None
    telegram: str | None
    viber: str | None
    has_online_booking: bool | None
    has_chat: bool | None
    site_notes: str | None
    score: int | None
    score_reason: str | None
    message_draft: str | None
    status: LeadStatus
    found_at: datetime
    qualified_at: datetime | None
    digest_sent_at: datetime | None
    updated_at: datetime
    error: str | None


class LeadList(BaseModel):
    total: int
    items: list[LeadOut]


class LeadUpdate(BaseModel):
    status: LeadStatus


class Funnel(BaseModel):
    total: int
    site_ok: int
    no_booking: int
    qualified: int
    waiting_check: int
    waiting_ai: int


class CityStats(BaseModel):
    city: str
    total: int
    qualified: int


class Stats(BaseModel):
    funnel: Funnel
    by_status: dict[LeadStatus, int]
    by_city: list[CityStats]
