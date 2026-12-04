import re
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from app.models import SiteCheck

USER_AGENT = "Mozilla/5.0 (compatible; LeadPilot/0.1)"
ROBOTS_AGENT = "LeadPilot"
TIMEOUT = 15

BOOKING_MARKERS = {
    "altegio": "Altegio",
    "alteg.io": "Altegio",
    "yclients": "YCLIENTS",
    "booksy": "Booksy",
    "easyweek": "EasyWeek",
    "fresha": "Fresha",
    "beautypro": "BeautyPro",
    "dikidi": "DIKIDI",
}
BOOKING_PHRASES = (
    "онлайн-запис",
    "онлайн запис",
    "записатися онлайн",
    "записаться онлайн",
    "online booking",
    "book online",
)
BOOKING_LINK = re.compile(r'href="[^"]*/(?:booking|online-booking|zapys|zapis)[^"]*"')
OWN_BOOKING = "форма запису на сайті"

CHAT_MARKERS = {
    "jivo": "Jivo",
    "tawk.to": "Tawk.to",
    "livechatinc": "LiveChat",
    "crisp.chat": "Crisp",
    "tidio": "Tidio",
    "helpcrunch": "HelpCrunch",
    "chatra": "Chatra",
    "smartsupp": "Smartsupp",
    "bitrix24": "Bitrix24",
}

CONTACT_WORDS = ("contact", "kontakt", "контакт")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
IGNORED_EMAIL_PARTS = ("sentry", "wixpress", "example.", "domain.", "email.com", "yourmail", "@2x", "@3x")
IMAGE_ENDINGS = (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif")


class SiteUnavailable(Exception):
    pass


class ConnectionFailed(SiteUnavailable):
    pass


def make_client() -> httpx.Client:
    return httpx.Client(follow_redirects=True, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})


def host_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host.removeprefix("www.")


def find_markers(html: str, markers: dict[str, str]) -> list[str]:
    found = []
    for marker, label in markers.items():
        if marker in html and label not in found:
            found.append(label)
    return found


def has_own_booking(html: str) -> bool:
    for phrase in BOOKING_PHRASES:
        if phrase in html:
            return True
    if BOOKING_LINK.search(html):
        return True
    return False


def find_emails(html: str) -> list[str]:
    emails = []
    for email in EMAIL_RE.findall(html):
        email = email.lower()
        if email.endswith(IMAGE_ENDINGS):
            continue
        ignored = False
        for part in IGNORED_EMAIL_PARTS:
            if part in email:
                ignored = True
        if not ignored and email not in emails:
            emails.append(email)
    return emails


def pick_email(emails: list[str], domain: str) -> str | None:
    for email in emails:
        if email.endswith("@" + domain) or email.endswith("." + domain):
            return email
    if emails:
        return emails[0]
    return None


def find_hrefs(html: str) -> list[str]:
    hrefs = []
    for anchor in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        hrefs.append(anchor["href"].strip())
    return hrefs


def find_contact_url(html: str, base_url: str, domain: str) -> str | None:
    for anchor in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        href = anchor["href"].strip()
        text = anchor.get_text(" ", strip=True).lower()
        looks_like_contacts = False
        for word in CONTACT_WORDS:
            if word in href.lower() or word in text:
                looks_like_contacts = True
        if not looks_like_contacts or href.startswith(("mailto:", "tel:", "#")):
            continue
        url = urljoin(base_url, href)
        if host_of(url) == domain and url.rstrip("/") != base_url.rstrip("/"):
            return url
    return None


def apply_links(check: SiteCheck, hrefs: list[str]) -> None:
    for href in hrefs:
        low = href.lower()
        if low.startswith("tel:"):
            if not check.phone:
                check.phone = href[4:].strip()[:64]
        elif "instagram.com/" in low:
            if not check.instagram and "/p/" not in low and "/reel" not in low:
                check.instagram = href[:255]
        elif "t.me/" in low or "telegram.me/" in low:
            if not check.telegram and "share" not in low:
                check.telegram = href[:255]
        elif low.startswith("viber:"):
            if not check.viber:
                check.viber = href[:255]
        elif "wa.me/" in low or "api.whatsapp.com" in low:
            check.whatsapp = True


def analyze(pages: list[str], domain: str) -> SiteCheck:
    check = SiteCheck(reachable=True, pages_checked=len(pages))
    emails = []
    for html in pages:
        low = html.lower()
        for label in find_markers(low, BOOKING_MARKERS):
            if label not in check.booking:
                check.booking.append(label)
        if has_own_booking(low) and OWN_BOOKING not in check.booking:
            check.booking.append(OWN_BOOKING)
        for label in find_markers(low, CHAT_MARKERS):
            if label not in check.chat:
                check.chat.append(label)
        for email in find_emails(html):
            if email not in emails:
                emails.append(email)
        apply_links(check, find_hrefs(html))
    check.email = pick_email(emails, domain)
    return check


def fetch_page(client: httpx.Client, url: str) -> tuple[str, str]:
    try:
        response = client.get(url)
    except httpx.HTTPError as exc:
        raise ConnectionFailed(exc.__class__.__name__) from exc
    if response.status_code >= 400:
        raise SiteUnavailable(f"HTTP {response.status_code}")
    if "html" not in response.headers.get("content-type", ""):
        raise SiteUnavailable("не HTML-сторінка")
    return str(response.url), response.text


def fetch_home(client: httpx.Client, website: str) -> tuple[str, str]:
    try:
        return fetch_page(client, website)
    except ConnectionFailed:
        if not website.startswith("https://"):
            raise
    return fetch_page(client, "http://" + website.removeprefix("https://"))


def load_robots(client: httpx.Client, url: str) -> RobotFileParser | None:
    parsed = urlparse(url)
    try:
        response = client.get(f"{parsed.scheme}://{parsed.netloc}/robots.txt")
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    parser = RobotFileParser()
    parser.parse(response.text.splitlines())
    return parser


def robots_allow(robots: RobotFileParser | None, url: str) -> bool:
    if robots is None:
        return True
    return robots.can_fetch(ROBOTS_AGENT, url)


def check_site(client: httpx.Client, website: str, domain: str) -> SiteCheck:
    robots = load_robots(client, website)
    if not robots_allow(robots, website):
        return SiteCheck(reachable=False, error="robots.txt забороняє перевірку")
    try:
        home_url, home_html = fetch_home(client, website)
    except SiteUnavailable as exc:
        return SiteCheck(reachable=False, error=str(exc))
    pages = [home_html]
    contact_url = find_contact_url(home_html, home_url, domain)
    if contact_url and robots_allow(robots, contact_url):
        try:
            pages.append(fetch_page(client, contact_url)[1])
        except SiteUnavailable:
            pass
    return analyze(pages, domain)


def build_notes(check: SiteCheck) -> str:
    if not check.reachable:
        return f"Сайт не відкривається: {check.error}"
    booking = "немає"
    if check.booking:
        booking = ", ".join(check.booking)
    chat = "немає"
    if check.chat:
        chat = ", ".join(check.chat)
    messengers = []
    if check.instagram:
        messengers.append("Instagram")
    if check.telegram:
        messengers.append("Telegram")
    if check.viber:
        messengers.append("Viber")
    if check.whatsapp:
        messengers.append("WhatsApp")
    messengers_text = "немає"
    if messengers:
        messengers_text = ", ".join(messengers)
    email = "не знайдено"
    if check.email:
        email = "знайдено"
    lines = [
        f"Онлайн-запис: {booking}",
        f"Чат на сайті: {chat}",
        f"Месенджери: {messengers_text}",
        f"Email: {email}",
        f"Перевірено сторінок: {check.pages_checked}",
    ]
    return "\n".join(lines)
