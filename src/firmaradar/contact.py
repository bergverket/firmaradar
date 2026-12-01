"""Which contact routes are lawful to use for B2B outreach in Norway.

Norwegian Marketing Control Act (markedsføringsloven) § 15: unsolicited marketing e-mail to a
*named person* requires prior consent, also at a work address. Role addresses such as post@ or
hei@ are generally OK for B2B. Sole proprietorships (ENK) are treated as persons.
This is a conservative heuristic, not legal advice.
"""
from __future__ import annotations

import re

GENERIC_LOCAL_PARTS = {
    "post", "postmottak", "firmapost", "hei", "hallo", "kontakt", "info", "mail",
    "epost", "e-post", "salg", "ordre", "bestilling", "butikk", "shop", "booking",
    "kundeservice", "service", "support", "hello", "contact", "office", "kontor",
    "admin", "resepsjon", "regnskap", "faktura", "nettbutikk", "web",
}
FREE_MAIL_DOMAINS = {
    "gmail.com", "hotmail.com", "hotmail.no", "outlook.com", "live.com", "live.no",
    "icloud.com", "me.com", "yahoo.com", "yahoo.no", "online.no", "msn.com",
    "protonmail.com", "proton.me", "getmail.no", "start.no",
}

EMAIL_OK = "email"          # generic address, OK to e-mail
CALL = "call"
CONTACT_FORM = "contact_form"
SOCIAL_MESSAGE = "social_message"
NONE = "none"


def is_generic_email(address: str) -> bool:
    local, _, domain = (address or "").lower().partition("@")
    return bool(domain) and local in GENERIC_LOCAL_PARTS and domain not in FREE_MAIL_DOMAINS


def normalize_phone(value: str) -> str:
    """Return an 8-digit Norwegian number or ''."""
    d = re.sub(r"\D", "", value or "")
    if d.startswith("0047"):
        d = d[4:]
    elif d.startswith("47") and len(d) == 10:
        d = d[2:]
    return d if len(d) == 8 and d[0] in "23456789" else ""


def contact_route(org_form: str, email: str, phone: str, has_website: bool, has_socials: bool) -> tuple[str, str]:
    """(route, explanation). E-mail only when the address is a generic role address."""
    if org_form == "ENK":
        if phone:
            return CALL, "Sole proprietorship: call (the e-mail is likely the owner's personal address)"
        if has_website:
            return CONTACT_FORM, "Sole proprietorship: use the contact form on the website"
    elif email and is_generic_email(email):
        return EMAIL_OK, "Generic address, e-mail is OK"
    elif phone:
        if email:
            return CALL, "Call (personal e-mail address, needs consent)"
        return CALL, "Call"
    elif has_website:
        return CONTACT_FORM, "Use the contact form on the website"
    if has_socials:
        return SOCIAL_MESSAGE, "Send a message on social media"
    return NONE, "No contact route found"
