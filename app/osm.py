import time
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.models import OsmSalon

USER_AGENT = "LeadPilot/0.1"
RETRY_DELAYS = (5, 15, 45)

NOT_SITE_DOMAINS = {
    "instagram.com",
    "facebook.com",
    "fb.com",
    "t.me",
    "telegram.me",
    "tiktok.com",
    "youtube.com",
    "linktr.ee",
    "taplink.cc",
    "taplink.ws",
    "wa.me",
    "viber.com",
    "google.com",
    "goo.gl",
    "g.page",
    "booksy.com",
    "altegio.com",
    "alteg.io",
    "yclients.com",
    "easyweek.com.ua",
    "easyweek.io",
    "fresha.com",
    "dikidi.net",
    "dikidi.app",
}


class OverpassError(Exception):
    pass


def build_query(city: str) -> str:
    return (
        "[out:json][timeout:120];"
        f'area["name"="{city}"]["place"="city"]->.a;'
        'nwr["shop"~"^(beauty|hairdresser)$"](area.a)[~"^(contact:)?website$"~"."];'
        "out tags;"
    )


def first_value(value: str | None) -> str | None:
    if not value:
        return None
    first = value.split(";")[0].strip()
    return first or None


def normalize_url(raw: str) -> str:
    raw = raw.strip()
    if "://" not in raw:
        raw = "https://" + raw
    return raw


def extract_domain(url: str) -> str | None:
    host = (urlparse(url).hostname or "").lower()
    for prefix in ("www.", "m."):
        host = host.removeprefix(prefix)
    return host or None


def is_not_site(domain: str) -> bool:
    for not_site in NOT_SITE_DOMAINS:
        if domain == not_site or domain.endswith("." + not_site):
            return True
    return False


def contact(tags: dict, key: str) -> str | None:
    return first_value(tags.get(key) or tags.get(f"contact:{key}"))


def parse_element(element: dict, city: str) -> OsmSalon | None:
    tags = element.get("tags", {})
    raw_website = contact(tags, "website")
    if not raw_website:
        return None
    website = normalize_url(raw_website)
    domain = extract_domain(website)
    if not domain or is_not_site(domain):
        return None

    address_parts = []
    for key in ("addr:street", "addr:housenumber"):
        if tags.get(key):
            address_parts.append(tags[key])
    address = None
    if address_parts:
        address = ", ".join(address_parts)

    phone = contact(tags, "phone")
    if phone:
        phone = phone[:64]

    return OsmSalon(
        osm_id=f"{element['type']}/{element['id']}",
        city=city,
        name=tags.get("name") or tags.get("name:uk"),
        address=address,
        website=website[:500],
        domain=domain,
        email=contact(tags, "email"),
        phone=phone,
        instagram=contact(tags, "instagram"),
        telegram=contact(tags, "telegram"),
        viber=contact(tags, "viber"),
    )


def parse_elements(elements: list[dict], city: str) -> tuple[list[OsmSalon], int]:
    salons = []
    skipped = 0
    for element in elements:
        salon = parse_element(element, city)
        if salon is None:
            skipped += 1
        else:
            salons.append(salon)
    return salons, skipped


def fetch_elements(city: str) -> list[dict]:
    urls = get_settings().overpass_url_list
    query = build_query(city)
    last_error = "no Overpass URLs configured"
    for attempt in range(len(RETRY_DELAYS) + 1):
        for url in urls:
            try:
                response = httpx.post(
                    url,
                    data={"data": query},
                    headers={"User-Agent": USER_AGENT},
                    timeout=150,
                )
                if response.status_code != 200:
                    last_error = f"{url}: HTTP {response.status_code}"
                    continue
                payload = response.json()
                if payload.get("remark"):
                    last_error = f"{url}: {payload['remark'][:200]}"
                elif not payload["elements"]:
                    last_error = f"{url}: empty result"
                else:
                    return payload["elements"]
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                last_error = f"{url}: {exc.__class__.__name__}"
        if attempt < len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt])
    raise OverpassError(last_error)


def fetch_salons(city: str) -> tuple[list[OsmSalon], int, int]:
    elements = fetch_elements(city)
    salons, skipped = parse_elements(elements, city)
    return salons, len(elements), skipped
