import httpx

from app.db import Lead, LeadStatus, apply_site_check
from app.models import SiteCheck
from app.site_check import analyze, build_notes, check_site, find_contact_url, find_emails, pick_email

PLAIN_SITE = """
<html><body>
<h1>Салон краси</h1>
<a href="tel:+380671234567">+38 067 123 45 67</a>
<a href="https://www.instagram.com/salon_kyiv/">Instagram</a>
<a href="https://t.me/salon_kyiv">Telegram</a>
<a href="viber://chat?number=%2B380671234567">Viber</a>
<a href="https://wa.me/380671234567">WhatsApp</a>
<a href="/kontakty/">Контакти</a>
<img src="logo@2x.png">
</body></html>
"""


def test_plain_site_has_no_booking_and_finds_messengers():
    check = analyze([PLAIN_SITE], "salon.ua")
    assert check.booking == []
    assert check.chat == []
    assert check.phone == "+380671234567"
    assert check.instagram == "https://www.instagram.com/salon_kyiv/"
    assert check.telegram == "https://t.me/salon_kyiv"
    assert check.viber.startswith("viber://")
    assert check.whatsapp is True


def test_booking_widgets_and_own_form_are_detected():
    check = analyze(
        [
            '<script src="https://w123.alteg.io/widgetJS"></script>',
            '<a href="/online-booking/">Записатися</a>',
        ],
        "salon.ua",
    )
    assert check.booking == ["Altegio", "форма запису на сайті"]


def test_booking_phrase_is_detected():
    assert analyze(["<button>Онлайн-запис 24/7</button>"], "salon.ua").booking == ["форма запису на сайті"]


def test_chat_widget_is_detected():
    assert analyze(['<script src="//code.jivo.ru/widget/abc"></script>'], "salon.ua").chat == ["Jivo"]


def test_emails_skip_images_and_technical_addresses():
    html = 'logo@2x.png info@salon.ua a1b2@sentry.io <a href="mailto:Owner@Gmail.com">x</a>'
    assert find_emails(html) == ["info@salon.ua", "owner@gmail.com"]


def test_pick_email_prefers_salon_domain():
    assert pick_email(["owner@gmail.com", "hello@salon.ua"], "salon.ua") == "hello@salon.ua"
    assert pick_email(["owner@gmail.com"], "salon.ua") == "owner@gmail.com"
    assert pick_email([], "salon.ua") is None


def test_contact_url_only_on_same_domain():
    html = '<a href="https://other.ua/contacts">x</a><a href="/kontakty/">Контакти</a>'
    assert find_contact_url(html, "https://salon.ua/", "salon.ua") == "https://salon.ua/kontakty/"


def mock_client(routes: dict[str, tuple[int, str, str]]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        key = str(request.url)
        if key not in routes:
            return httpx.Response(404, text="not found")
        status, content_type, body = routes[key]
        return httpx.Response(status, headers={"content-type": content_type}, text=body)

    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)


def test_check_site_reads_home_and_contact_pages():
    client = mock_client(
        {
            "https://salon.ua/": (200, "text/html", PLAIN_SITE),
            "https://salon.ua/kontakty/": (200, "text/html", "<p>Пишіть: info@salon.ua</p>"),
        }
    )
    check = check_site(client, "https://salon.ua/", "salon.ua")
    assert check.reachable is True
    assert check.pages_checked == 2
    assert check.email == "info@salon.ua"


def test_check_site_respects_robots_txt():
    client = mock_client({"https://salon.ua/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /")})
    check = check_site(client, "https://salon.ua/", "salon.ua")
    assert check.reachable is False
    assert "robots.txt" in check.error


def test_check_site_blocked_site_is_unreachable():
    client = mock_client({"https://salon.ua/": (403, "text/html", "Just a moment...")})
    check = check_site(client, "https://salon.ua/", "salon.ua")
    assert check.reachable is False
    assert check.error == "HTTP 403"


def test_build_notes_for_unreachable_site():
    assert build_notes(SiteCheck(reachable=False, error="HTTP 403")) == "Сайт не відкривається: HTTP 403"


def lead() -> Lead:
    return Lead(osm_id="node/1", city="Київ", website="https://salon.ua", domain="salon.ua", phone="+380 OSM")


def test_apply_check_without_booking_marks_checked_and_keeps_osm_phone():
    item = lead()
    apply_site_check(item, SiteCheck(reachable=True, phone="+380 site", email="info@salon.ua"), "notes")
    assert item.status == LeadStatus.CHECKED
    assert item.phone == "+380 OSM"
    assert item.email == "info@salon.ua"
    assert item.has_online_booking is False


def test_apply_check_with_booking_marks_not_fit():
    item = lead()
    apply_site_check(item, SiteCheck(reachable=True, booking=["Booksy"]), "notes")
    assert item.status == LeadStatus.NOT_FIT
    assert "Booksy" in item.score_reason


def test_apply_check_unreachable_marks_no_contact():
    item = lead()
    apply_site_check(item, SiteCheck(reachable=False, error="HTTP 403"), "Сайт не відкривається: HTTP 403")
    assert item.status == LeadStatus.NO_CONTACT
    assert item.site_notes == "Сайт не відкривається: HTTP 403"


def test_check_site_falls_back_to_http_on_connection_error():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.scheme == "https":
            raise httpx.ConnectError("certificate verify failed")
        if request.url.path == "/":
            return httpx.Response(200, headers={"content-type": "text/html"}, text="<p>info@salon.ua</p>")
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    check = check_site(client, "https://salon.ua/", "salon.ua")
    assert check.reachable is True
    assert check.email == "info@salon.ua"
