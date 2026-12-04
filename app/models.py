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
