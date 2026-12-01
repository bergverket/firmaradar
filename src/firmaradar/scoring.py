"""Turn a company + its accounts + its website audit into a 0-100 score with reasons.

All weights live in a profile (JSON). The bundled profile `web-agency` is tuned for finding
small businesses that may need a website or online store; write your own for other use cases.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from . import contact
from .brreg import Accounts, Company
from .website import WebsiteAudit, looks_outdated, slug


@dataclass
class Profile:
    name: str
    industries: list[dict]
    signals: dict[str, int]
    platforms: dict[str, int] = field(default_factory=dict)
    pitch: str = ""
    description: str = ""

    @classmethod
    def load(cls, name_or_path: str = "web-agency") -> "Profile":
        p = Path(name_or_path)
        if p.suffix == ".json" and p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
        else:
            text = resources.files("firmaradar.profiles").joinpath(f"{name_or_path}.json").read_text(encoding="utf-8")
            data = json.loads(text)
        return cls(name=data.get("name", p.stem), industries=data.get("industries", []),
                   signals=data.get("signals", {}), platforms=data.get("platforms", {}),
                   pitch=data.get("pitch", ""), description=data.get("description", ""))

    def industry(self, code: str) -> tuple[str, int]:
        """(label, points). The longest matching prefix wins."""
        hits = [i for i in self.industries if code.startswith(i["prefix"])]
        if not hits:
            return "", 0
        best = max(hits, key=lambda i: len(i["prefix"]))
        return best["label"], int(best["points"])

    def wanted_industries(self) -> list[str]:
        """Prefixes with positive points, without those already covered by a shorter positive prefix."""
        pos = [i["prefix"] for i in self.industries if i["points"] > 0]
        return [k for k in pos if not any(j != k and k.startswith(j) for j in pos)]

    def excluded_industries(self) -> list[str]:
        return [i["prefix"] for i in self.industries if i["points"] < 0]

    def s(self, key: str) -> int:
        return int(self.signals.get(key, 0))


@dataclass
class Lead:
    company: Company
    score: int = 0
    reasons: list[str] = field(default_factory=list)
    segment: str = ""
    accounts: Accounts | None = None
    website: WebsiteAudit | None = None
    route: str = contact.NONE
    route_text: str = ""
    email: str = ""
    phone: str = ""
    socials: list[str] = field(default_factory=list)
    pagespeed_mobile: int | None = None
    draft: str = ""
    sources: list[str] = field(default_factory=list)

    @property
    def reachable(self) -> bool:
        return self.route != contact.NONE

    def to_dict(self) -> dict:
        c = self.company
        w = self.website
        return {
            "orgnr": c.orgnr, "name": c.name, "score": self.score, "reasons": self.reasons,
            "segment": self.segment, "contact_route": self.route, "contact_route_text": self.route_text,
            "phone": self.phone, "email": self.email,
            "website": (w.final_url or w.url) if w else c.website,
            "website_status": w.status if w else "not_checked",
            "platform": w.platform if w else "", "socials": self.socials,
            "pagespeed_mobile": self.pagespeed_mobile, "employees": c.employees,
            "revenue": self.accounts.revenue if self.accounts else None,
            "accounts_year": self.accounts.year if self.accounts else "",
            "industry": c.industry, "industry_code": c.industry_code, "org_form": c.org_form,
            "municipality": c.municipality, "address": c.address, "registered": c.registered,
            "founded": c.founded, "sources": self.sources, "draft": self.draft, "brreg_url": c.brreg_url,
        }


def _money(nok: int) -> str:
    if nok >= 1_000_000:
        return f"NOK {nok / 1_000_000:.1f}m"
    return f"NOK {round(nok / 1000)}k"


def score(company: Company, profile: Profile, today: dt.date, accounts: Accounts | None = None,
          website: WebsiteAudit | None = None) -> Lead:
    """Pure function: no network. Pass `website=None` when the website was not checked."""
    lead = Lead(company=company, accounts=accounts, website=website, sources=["Enhetsregisteret"])
    pts, why = 0, []
    sig = profile.s

    lead.segment, ip = profile.industry(company.industry_code)
    pts += ip
    if ip > 0:
        why.append(f"Industry: {lead.segment}")

    is_new = False
    try:
        is_new = (today - dt.date.fromisoformat(company.registered)).days <= 90
    except ValueError:
        pass
    try:
        age = (today - dt.date.fromisoformat(company.founded)).days / 365.25
    except ValueError:
        age = None
    if is_new:
        pts += sig("new_company")
        why.append(f"Newly registered {company.registered}")
    elif age is not None and 1 <= age <= 12:
        pts += sig("established_1_12_years")
        why.append(f"Established {company.founded[:4]}")
    if company.employees:
        if 2 <= company.employees <= 50:
            pts += sig("employees_2_50")
            why.append(f"{company.employees} employees")
        elif company.employees == 1:
            pts += sig("employees_1")

    if accounts and accounts.revenue is not None and accounts.currency == "NOK":
        lead.sources.append("Regnskapsregisteret")
        r = accounts.revenue
        label = f"Revenue {_money(r)} ({accounts.year})"
        if 1_000_000 <= r <= 50_000_000:
            pts += sig("revenue_1m_50m")
            why.append(label)
        elif 300_000 <= r < 1_000_000:
            pts += sig("revenue_300k_1m")
            why.append(label)
        elif r > 100_000_000:
            pts += sig("revenue_over_100m")
            why.append(f"Large ({_money(r)}), likely has an agency already")

    retail = company.industry_code.startswith("47")
    has_site = False
    if website is None:
        if not company.website:
            pts += sig("no_website_new")
            why.append("No website listed in Brreg")
    else:
        if website.status != "none":
            lead.sources.append("Website")
        if website.status == "social_only":
            pts += sig("social_media_only")
            why.append("Uses only Facebook/Instagram as website")
        elif website.status == "none":
            pts += sig("no_website_new") if is_new else sig("no_website_established")
            why.append("No website found" if is_new else "Established, but no website found")
            if retail:
                pts += sig("retail_without_shop")
                why.append("Retail without online store")
        elif website.status in ("down", "parked"):
            pts += sig("website_down")
            why.append("Website does not respond" if website.status == "down" else "Website is empty or parked")
        else:
            has_site = True
            if website.guessed:
                why.append(f"Website guessed from the name ({website.final_url}), check it")
            pp = int(profile.platforms.get(website.platform, 0))
            if pp:
                pts += pp
                why.append(f"Already on {website.platform}" if pp < 0 else f"Built with {website.platform}")
            if not website.https:
                pts += sig("no_https")
                why.append("No https")
            if not website.mobile_viewport:
                pts += sig("not_mobile_friendly")
                why.append("Not mobile friendly")
            if looks_outdated(website, today):
                pts += sig("outdated")
                why.append(f"Looks outdated (© {website.copyright_year})")
            if website.seconds > 4:
                pts += sig("slow")
                why.append(f"Slow ({website.seconds:.1f} s)")
            if retail and not website.has_shop:
                pts += sig("retail_without_shop")
                why.append("Retail without online store")
        if website.socials and website.status != "social_only":
            why.append("Active on social media")

    # Contact info: Brreg first, then what the company published on its own website.
    lead.phone = contact.normalize_phone(company.phone) or (website.phone if website else "")
    email = company.email if contact.is_generic_email(company.email) else ""
    lead.email = email or (website.generic_email if website else "")
    lead.socials = list(website.socials) if website else []
    lead.route, lead.route_text = contact.contact_route(
        company.org_form, lead.email or company.email, lead.phone, has_site, bool(lead.socials))
    if lead.route != contact.EMAIL_OK:
        lead.email = ""  # never store personal addresses we may not use

    lead.score = max(0, min(100, pts))
    lead.reasons = why
    return lead


def add_pagespeed(lead: Lead, mobile_score: int | None, profile: Profile) -> Lead:
    if mobile_score is None:
        return lead
    lead.pagespeed_mobile = mobile_score
    lead.sources.append("PageSpeed")
    if mobile_score < 50:
        lead.score = min(100, lead.score + profile.s("slow_on_mobile_pagespeed"))
        lead.reasons.append(f"Slow on mobile (PageSpeed {mobile_score}/100)")
    return lead


def mark_chains(leads: list[Lead], profile: Profile) -> list[Lead]:
    """Several companies sharing the first word of their name are usually one chain/franchise."""
    first = lambda l: slug(l.company.name.split()[0]) if l.company.name.split() else ""  # noqa: E731
    counts: dict[str, int] = {}
    for l in leads:
        counts[first(l)] = counts.get(first(l), 0) + 1
    for l in leads:
        if len(first(l)) >= 3 and counts[first(l)] >= 2:
            l.score = max(0, l.score + profile.s("likely_chain"))
            l.reasons.append("Likely part of a chain (several companies with the same name)")
    return leads


OBSERVATIONS = [
    # (reason substring, Norwegian opening). First match wins.
    ("Facebook/Instagram", "jeg så at {name} er aktiv på sosiale medier, men ikke har egen nettside ennå"),
    ("Established, but no website", "jeg lette etter nettsiden til {name}, men fant den ikke"),
    ("No website", "gratulerer med oppstarten av {name}! Jeg fant ingen nettside for dere ennå"),
    ("Retail without online store", "jeg kikket på nettsiden til {name} og så at dere ikke selger på nett ennå"),
    ("Not mobile friendly", "jeg kikket på nettsiden til {name} og så at den ikke fungerer helt optimalt på mobil"),
    ("No https", "jeg kikket på nettsiden til {name} og så at den mangler sikker tilkobling (https)"),
    ("Slow on mobile", "jeg kikket på nettsiden til {name} og så at den laster tregt på mobil"),
    ("Built with", "jeg så at {name} bruker {platform} i dag"),
]


def draft_message(lead: Lead, profile: Profile, sender: str) -> str:
    """A short first message in Norwegian. Only a starting point: read their site and rewrite it."""
    if not sender or not profile.pitch:
        return ""
    name = re.sub(r"\s+(AS|ASA|ENK|DA|ANS)$", "", lead.company.name.strip(), flags=re.I).title()
    joined = " ".join(lead.reasons)
    platform = lead.website.platform if lead.website else ""
    obs = next((t for k, t in OBSERVATIONS if k in joined), "jeg kom over {name} og ville bare hilse på")
    obs = obs.format(name=name, platform=platform)
    return profile.pitch.format(observation=obs[0].upper() + obs[1:], sender=sender, name=name)
