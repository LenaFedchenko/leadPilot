from pydantic import BaseModel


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
