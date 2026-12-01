"""Audit a company's public website: is it up, which platform, https, mobile, shop, age, contact info.

Only the front page (and, if needed, one contact page) is fetched. Nothing is crawled.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import socket
import unicodedata
import urllib.parse
from dataclasses import asdict, dataclass, field
from typing import Callable

from .contact import GENERIC_LOCAL_PARTS, FREE_MAIL_DOMAINS, normalize_phone
from .net import Page, fetch_page

PageFetcher = Callable[[str], Page]

PLATFORMS = [
    # (name, patterns in HTML or headers). Order matters: WooCommerce before WordPress.
    ("Shopify", [r"cdn\.shopify\.com", r"Shopify\.theme", r"myshopify\.com"]),
    ("Wix", [r"static\.wixstatic\.com", r"wix-code", r"_wixCssImports", r"X-Wix-"]),
    ("Squarespace", [r"static1\.squarespace\.com", r"squarespace-cdn"]),
    ("WooCommerce", [r"woocommerce", r"wc-ajax"]),
    ("WordPress", [r"wp-content/", r"wp-includes/"]),
    ("Webflow", [r"assets\.website-files\.com", r"data-wf-page"]),
    ("Webnode", [r"webnode\."]),
    ("Jimdo", [r"jimdo"]),
    ("One.com builder", [r"onecom-wp", r"webbuilder\.one\.com"]),
    ("Mystore", [r"mystore\.no"]),
    ("Weebly", [r"weebly\.com"]),
]
SITE_BUILDERS = {"Wix", "Squarespace", "Webnode", "Jimdo", "One.com builder", "Weebly"}
SOCIAL_HOSTS = ("facebook.com", "fb.com", "instagram.com", "tiktok.com", "linktr.ee")
SHOP_SIGNS = re.compile(
    r"(handlekurv|legg i kurv|add to cart|/cart\b|/checkout|kasse\b|nettbutikk|/products?/)", re.I)
PARKED = re.compile(
    r"(reconnect your domain|this domain (is|may be) for sale|buy this domain|domain is parked|parked domain|"
    r"domenet er parkert|dette domenet er registrert|domenet er til salgs|under construction|kommer snart|"
    r"coming soon|account suspended|default web site page|welcome to nginx|it works!|index of /)", re.I)
SOCIAL_LINK = re.compile(
    r"https?://(?:www\.|m\.)?(instagram\.com|facebook\.com|tiktok\.com)/"
    r"(?!sharer|share|tr\?|plugins|dialog|intent)[A-Za-z0-9_.\-/]+", re.I)
PHONE_LINK = re.compile(r"href=[\"']tel:([+\d\s().-]{8,20})[\"']", re.I)
PHONE_TEXT = re.compile(
    r"(?:tlf|telefon|tel|mobil|ring oss|phone)\.?\s*:?\s*"
    r"((?:\+47\s?)?(?:\d{2}\s?\d{2}\s?\d{2}\s?\d{2}|\d{3}\s?\d{2}\s?\d{3}))", re.I)
EMAIL = re.compile(r"([a-z0-9._%+-]+)@([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})", re.I)
COPYRIGHT = re.compile(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(20\d{2})", re.I)
CONTACT_PATHS = ("kontakt", "kontakt-oss", "contact")


@dataclass
class WebsiteAudit:
    url: str
    status: str                  # ok | down | parked | social_only | none
    final_url: str = ""
    https: bool = False
    platform: str = ""
    mobile_viewport: bool = False
    has_shop: bool = False
    copyright_year: int | None = None
    seconds: float = 0.0
    socials: list[str] = field(default_factory=list)
    phone: str = ""
    generic_email: str = ""
    error: str = ""
    guessed: bool = False

    @property
    def is_up(self) -> bool:
        return self.status == "ok"

    def to_dict(self) -> dict:
        return asdict(self)


def visible_text(source: str) -> str:
    """Text a visitor sees, without <head>, scripts and styles."""
    t = re.sub(r"(?is)<(script|style|noscript|title|head)\b.*?</\1>", " ", source)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\s+", " ", t).strip()


def is_parked(page: Page) -> bool:
    """Empty, parked or disconnected page (e.g. Wix 'Reconnect your domain')."""
    text = visible_text(page.html[:300_000])
    return len(text) < 40 or bool(PARKED.search(text[:3000] + " " + page.html[:2000]))


def detect_platform(page: Page) -> str:
    text = page.html + "\n" + page.headers
    for name, patterns in PLATFORMS:
        if any(re.search(p, text, re.I) for p in patterns):
            return name
    return ""


def find_socials(source: str, limit: int = 3) -> list[str]:
    out: list[str] = []
    for m in SOCIAL_LINK.finditer(source):
        url = m.group(0).rstrip("/").split("?")[0]
        if url.lower() not in (s.lower() for s in out):
            out.append(url)
    return out[:limit]


def find_contact(source: str, domain: str) -> tuple[str, str]:
    """(phone, generic e-mail on the company's own domain). Personal addresses are ignored."""
    text = html.unescape(source)
    phone = next((p for p in (normalize_phone(m) for m in PHONE_LINK.findall(text) + PHONE_TEXT.findall(text)) if p), "")
    email = ""
    for local, dom in EMAIL.findall(text):
        local, dom = local.lower(), dom.lower()
        if (local in GENERIC_LOCAL_PARTS and dom not in FREE_MAIL_DOMAINS and domain
                and (dom == domain or dom.endswith("." + domain))):
            email = f"{local}@{dom}"
            break
    return phone, email


def slug(name: str) -> str:
    """'Blå Bakeri AS' -> 'blabakeri' (for guessing a domain)."""
    name = re.sub(r"\b(AS|ASA|ENK|DA|ANS|SA|NUF)\b", "", name, flags=re.I)
    for a, b in (("æ", "ae"), ("ø", "o"), ("å", "a"), ("Æ", "ae"), ("Ø", "o"), ("Å", "a")):
        name = name.replace(a, b)
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def guess_website(company_name: str, fetch: PageFetcher = fetch_page, resolve=socket.getaddrinfo) -> Page | None:
    """Try <name>.no. Accept it only if it has real content and mentions the company name in the
    visible text (not just the title). Lesson learned: a parked page with the domain in its title
    is not the company's site."""
    s = slug(company_name)
    if len(s) < 4:
        return None
    domain = s + ".no"
    try:
        resolve(domain, 443)
    except OSError:
        return None
    page = fetch(domain)
    if not page.ok or is_parked(page):
        return None
    text = slug(visible_text(page.html[:300_000]))
    words = [w for w in (slug(o) for o in company_name.split()) if len(w) >= 3]
    if not words:
        return None
    if s in text or sum(w in text for w in words) >= min(2, len(words)):
        return page
    return None


def audit_page(page: Page, requested: str = "", fetch: PageFetcher = fetch_page, guessed: bool = False) -> WebsiteAudit:
    a = WebsiteAudit(url=requested or page.url, status="ok", final_url=page.url, https=page.https,
                     seconds=round(page.seconds, 2), guessed=guessed)
    if is_parked(page):
        a.status = "parked"
        return a
    a.platform = detect_platform(page)
    a.mobile_viewport = bool(re.search(r"<meta[^>]+name=[\"']viewport", page.html, re.I))
    a.has_shop = a.platform in ("Shopify", "WooCommerce") or bool(SHOP_SIGNS.search(page.html))
    years = [int(y) for y in COPYRIGHT.findall(page.html)]
    a.copyright_year = max(years) if years else None
    a.socials = find_socials(page.html)

    host = (urllib.parse.urlsplit(page.url).hostname or "").lower()
    domain = host[4:] if host.startswith("www.") else host
    a.phone, a.generic_email = find_contact(page.html, domain)
    if domain and not (a.phone and a.generic_email):
        for path in CONTACT_PATHS:
            p2 = fetch(f"{host}/{path}")
            if p2.ok and domain in (urllib.parse.urlsplit(p2.url).hostname or ""):
                ph, em = find_contact(p2.html, domain)
                a.phone, a.generic_email = a.phone or ph, a.generic_email or em
                break
    return a


def audit(url: str, fetch: PageFetcher = fetch_page) -> WebsiteAudit:
    """Audit one URL. A Facebook/Instagram link counts as 'social_only'."""
    url = (url or "").strip()
    if not url:
        return WebsiteAudit(url="", status="none")
    if any(s in url.lower() for s in SOCIAL_HOSTS):
        return WebsiteAudit(url=url, status="social_only",
                            socials=[url if url.startswith("http") else "https://" + url])
    page = fetch(url)
    if not page.ok:
        return WebsiteAudit(url=url, status="down", error=page.error)
    return audit_page(page, url, fetch)


def looks_outdated(a: WebsiteAudit, today: dt.date | None = None, years: int = 3) -> bool:
    today = today or dt.date.today()
    return a.copyright_year is not None and a.copyright_year <= today.year - years
