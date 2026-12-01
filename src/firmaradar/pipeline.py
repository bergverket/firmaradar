"""The full prospecting run: search -> accounts -> website audit -> score -> rank."""
from __future__ import annotations

import datetime as dt
import sys
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from . import brreg, website
from .net import NETWORK_ERRORS, fetch_json
from .scoring import Lead, Profile, add_pagespeed, draft_message, mark_chains, score

PSI_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
FILES_ACCOUNTS = ("AS", "ASA", "SA")


@dataclass
class Options:
    municipalities: tuple[str, ...] = ()
    industries: tuple[str, ...] = ()        # empty = the profile's industries
    all_industries: bool = False
    exclude: tuple[str, ...] = ()
    org_forms: tuple[str, ...] = ("AS", "ENK", "ANS", "DA")
    new_days: int = 30
    new_limit: int = 200
    established: int = 0                    # also fetch N established companies (1-10 years, >=1 employee)
    established_from: str = ""
    established_to: str = ""
    check_websites: bool = True
    check_accounts: bool = True
    pagespeed_key: str = ""
    pagespeed_top: int = 40
    min_score: int = 30
    reachable_only: bool = True
    sender: str = ""
    workers: int = 16


def established_window(today: dt.date) -> tuple[str, str]:
    """One calendar month of founding dates, 1-10 years back, rotating weekly. Run it every week
    and you cover all cohorts over ~2 years without fetching thousands of companies at once."""
    week = today.toordinal() // 7
    back = 12 + week % 108
    m = today.year * 12 + today.month - 1 - back
    year, month = divmod(m, 12)
    start = dt.date(year, month + 1, 1)
    end = dt.date(year + (month + 1) // 12, (month + 1) % 12 + 1, 1) - dt.timedelta(days=1)
    return start.isoformat(), end.isoformat()


def pagespeed_mobile(url: str, key: str, fetch=fetch_json) -> int | None:
    q = urllib.parse.urlencode({"url": url, "strategy": "mobile", "category": "performance", "key": key})
    try:
        data = fetch(f"{PSI_URL}?{q}")
        return round(data["lighthouseResult"]["categories"]["performance"]["score"] * 100)
    except (*NETWORK_ERRORS, KeyError, TypeError):
        return None


def audit_company(c: brreg.Company, fetch_page=None, guess=None) -> website.WebsiteAudit:
    kw = {"fetch": fetch_page} if fetch_page else {}
    if c.website:
        return website.audit(c.website, **kw)
    page = (guess or website.guess_website)(c.name, **kw)
    if page is None:
        return website.WebsiteAudit(url="", status="none")
    return website.audit_page(page, page.url, guessed=True, **kw)


def evaluate(c: brreg.Company, profile: Profile, today: dt.date, opts: Options,
             accounts_fn=brreg.get_accounts, audit_fn=audit_company) -> Lead:
    acc = accounts_fn(c.orgnr) if (opts.check_accounts and c.org_form in FILES_ACCOUNTS) else None
    site = audit_fn(c) if opts.check_websites else None
    return score(c, profile, today, acc, site)


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def run(profile: Profile, opts: Options, today: dt.date | None = None, search=brreg.search_companies,
        evaluate_fn=evaluate) -> list[Lead]:
    today = today or dt.date.today()
    industries = [] if opts.all_industries else list(opts.industries or profile.wanted_industries())
    exclude = list(opts.exclude) + profile.excluded_industries()
    base = dict(municipalities=opts.municipalities, industries=industries, exclude_industries=exclude,
                org_forms=opts.org_forms)

    companies: dict[str, brreg.Company] = {}
    if opts.new_days > 0:
        since = (today - dt.timedelta(days=opts.new_days)).isoformat()
        log(f"Brreg: companies registered since {since} ...")
        for c in search(registered_from=since, limit=opts.new_limit, **base):
            companies[c.orgnr] = c
    if opts.established > 0:
        start, end = (opts.established_from, opts.established_to) if opts.established_from else established_window(today)
        log(f"Brreg: established companies founded {start}..{end} with employees ...")
        for c in search(founded_from=start, founded_to=end, min_employees=1, limit=opts.established, **base):
            companies.setdefault(c.orgnr, c)

    log(f"Checking {len(companies)} companies ...")
    with ThreadPoolExecutor(max_workers=opts.workers) as pool:
        leads = list(pool.map(lambda c: evaluate_fn(c, profile, today, opts), companies.values()))
    mark_chains(leads, profile)
    checked = len(leads)
    if opts.reachable_only:
        leads = [l for l in leads if l.reachable]
    reachable = len(leads)
    leads = sorted((l for l in leads if l.score >= opts.min_score), key=lambda l: -l.score)

    if opts.pagespeed_key and opts.pagespeed_top > 0:
        with_site = [l for l in leads if l.website and l.website.is_up][: opts.pagespeed_top]
        log(f"PageSpeed: {len(with_site)} websites ...")
        with ThreadPoolExecutor(max_workers=4) as pool:
            scores = list(pool.map(lambda l: pagespeed_mobile(l.website.final_url, opts.pagespeed_key), with_site))
        for l, s in zip(with_site, scores):
            add_pagespeed(l, s, profile)
        leads.sort(key=lambda l: -l.score)

    for l in leads:
        l.draft = draft_message(l, profile, opts.sender)
    log(f"{checked} checked, {reachable} reachable, {len(leads)} with score >= {opts.min_score}")
    return leads
