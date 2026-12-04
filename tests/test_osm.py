import pytest

from app.osm import build_query, extract_domain, normalize_url, parse_element, parse_elements


def element(tags: dict, osm_type: str = "node", osm_id: int = 1) -> dict:
    return {"type": osm_type, "id": osm_id, "tags": tags}


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("salon.com.ua", "https://salon.com.ua"),
        ("http://salon.com.ua/", "http://salon.com.ua/"),
        ("  https://salon.ua  ", "https://salon.ua"),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://www.Salon.com.ua/uk/", "salon.com.ua"),
        ("https://m.facebook.com/salon", "facebook.com"),
        ("https://studio.tilda.ws", "studio.tilda.ws"),
    ],
)
def test_extract_domain(url, expected):
    assert extract_domain(url) == expected


def test_parse_full_salon():
    salon = parse_element(
        element(
            {
                "name": "Beauty Room",
                "website": "www.beautyroom.ua",
                "contact:phone": "+380 67 123 45 67;+380 50 000 00 00",
                "email": "info@beautyroom.ua",
                "contact:instagram": "https://instagram.com/beautyroom",
                "addr:street": "вулиця Хрещатик",
                "addr:housenumber": "1",
            },
            osm_type="way",
            osm_id=42,
        ),
        "Київ",
    )
    assert salon.osm_id == "way/42"
    assert salon.city == "Київ"
    assert salon.website == "https://www.beautyroom.ua"
    assert salon.domain == "beautyroom.ua"
    assert salon.phone == "+380 67 123 45 67"
    assert salon.email == "info@beautyroom.ua"
    assert salon.instagram == "https://instagram.com/beautyroom"
    assert salon.address == "вулиця Хрещатик, 1"


@pytest.mark.parametrize(
    "website",
    [
        "https://www.instagram.com/salon",
        "https://booksy.com/uk-ua/123_salon",
        "https://n123.yclients.com/company/1",
        "https://linktr.ee/salon",
    ],
)
def test_social_and_booking_links_are_not_sites(website):
    assert parse_element(element({"name": "X", "website": website}), "Київ") is None


def test_salon_without_website_is_skipped():
    assert parse_element(element({"name": "X", "phone": "+380"}), "Київ") is None


def test_parse_elements_counts_skipped():
    salons, skipped = parse_elements(
        [
            element({"website": "salon1.ua"}, osm_id=1),
            element({"website": "https://instagram.com/x"}, osm_id=2),
            element({"website": "salon2.ua"}, osm_id=3),
        ],
        "Львів",
    )
    domains = []
    for salon in salons:
        domains.append(salon.domain)
    assert domains == ["salon1.ua", "salon2.ua"]
    assert skipped == 1


def test_build_query_uses_city_area():
    query = build_query("Одеса")
    assert 'area["name"="Одеса"]["place"="city"]' in query
    assert "beauty|hairdresser" in query


class FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


def test_fetch_retries_on_empty_and_bad_responses(monkeypatch):
    from app import osm

    responses = iter(
        [
            FakeResponse(502),
            FakeResponse(200),
            FakeResponse(200, {"elements": []}),
            FakeResponse(200, {"elements": [], "remark": "runtime error: Query timed out"}),
            FakeResponse(200, {"elements": [element({"website": "salon.ua"})]}),
        ]
    )
    monkeypatch.setattr(osm, "RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(osm.httpx, "post", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(osm, "get_settings", lambda: type("S", (), {"overpass_url_list": ["a", "b"]})())
    assert len(osm.fetch_elements("Київ")) == 1


def test_fetch_raises_after_all_retries(monkeypatch):
    from app import osm

    monkeypatch.setattr(osm, "RETRY_DELAYS", (0,))
    monkeypatch.setattr(osm.httpx, "post", lambda *_args, **_kwargs: FakeResponse(502))
    monkeypatch.setattr(osm, "get_settings", lambda: type("S", (), {"overpass_url_list": ["a"]})())
    with pytest.raises(osm.OverpassError, match="HTTP 502"):
        osm.fetch_elements("Київ")
