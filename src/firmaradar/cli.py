"""Command line interface: `firmaradar <command> ...`."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

from . import __version__, brreg, website
from .net import NETWORK_ERRORS
from .output import write_csv, write_json, write_markdown
from .pipeline import Options, run
from .scoring import Profile


def _split(s: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (s or "").split(",") if x.strip())


def _print_json(obj) -> None:
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=2)
    print()


def cmd_lookup(a) -> int:
    c = brreg.get_company(a.orgnr)
    if c is None:
        print(f"Not found: {a.orgnr}", file=sys.stderr)
        return 1
    out = c.to_dict()
    if a.accounts:
        acc = brreg.get_accounts(c.orgnr)
        out["accounts"] = acc.to_dict() if acc else None
    _print_json(out)
    return 0


def cmd_search(a) -> int:
    cs = brreg.search_companies(
        name=a.name, municipalities=_split(a.municipality), industries=_split(a.industry),
        exclude_industries=_split(a.exclude), org_forms=_split(a.org_form),
        registered_from=a.registered_from, limit=a.limit)
    if a.json:
        _print_json([c.to_dict() for c in cs])
    else:
        for c in cs:
            print(f"{c.orgnr}  {c.registered or '----------'}  {c.org_form:<4} {c.industry_code:<7} "
                  f"{c.name}  ({c.municipality})")
    return 0


def cmd_audit(a) -> int:
    _print_json(website.audit(a.url).to_dict())
    return 0


def cmd_prospect(a) -> int:
    profile = Profile.load(a.profile)
    opts = Options(
        municipalities=_split(a.municipality), industries=_split(a.industry),
        all_industries=a.industry.strip().lower() == "all", exclude=_split(a.exclude),
        org_forms=_split(a.org_form), new_days=a.days, new_limit=a.limit, established=a.established,
        check_websites=not a.no_websites, check_accounts=not a.no_accounts,
        pagespeed_key=os.environ.get("PAGESPEED_API_KEY", "").strip(), pagespeed_top=a.pagespeed_top,
        min_score=a.min_score, reachable_only=not a.include_unreachable, sender=a.sender)
    if opts.all_industries:
        opts.industries = ()
    leads = run(profile, opts)
    today = dt.date.today().isoformat()
    out = a.out or f"leads-{today}.csv"
    write_csv(leads, out)
    print(f"CSV -> {out}", file=sys.stderr)
    if a.markdown:
        write_markdown(leads, a.markdown, f"Leads {today}")
        print(f"Markdown -> {a.markdown}", file=sys.stderr)
    if a.json:
        meta = {"profile": profile.name, "municipalities": list(opts.municipalities),
                "industries": list(opts.industries) or ("all" if opts.all_industries else "profile")}
        rows = write_json(leads, a.json, meta, previous=a.merge, keep_days=a.keep_days)
        print(f"JSON -> {a.json} ({len(rows)} leads)", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="firmaradar",
                                 description="Look up, audit and rank Norwegian businesses using open data.")
    ap.add_argument("--version", action="version", version=f"firmaradar {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("lookup", help="Look up one company by organisation number")
    p.add_argument("orgnr")
    p.add_argument("--accounts", action="store_true", help="Also fetch the latest annual accounts")
    p.set_defaults(func=cmd_lookup)

    p = sub.add_parser("search", help="Search Enhetsregisteret")
    p.add_argument("--name", default="")
    p.add_argument("--municipality", default="", help="Municipality numbers, e.g. 0301 (Oslo), 1103 (Stavanger)")
    p.add_argument("--industry", default="", help="NACE code prefixes, e.g. 47,96.02")
    p.add_argument("--exclude", default="", help="NACE prefixes to skip")
    p.add_argument("--org-form", default="", help="e.g. AS,ENK")
    p.add_argument("--registered-from", default="", help="YYYY-MM-DD")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("audit", help="Audit one website")
    p.add_argument("url")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("prospect", help="Find, audit and rank companies as leads")
    p.add_argument("--profile", default="web-agency", help="Bundled profile name or path to a .json profile")
    p.add_argument("--municipality", default="")
    p.add_argument("--industry", default="", help="NACE prefixes. Empty = the profile's industries. 'all' = all")
    p.add_argument("--exclude", default="")
    p.add_argument("--org-form", default="AS,ENK,ANS,DA")
    p.add_argument("--days", type=int, default=30, help="New companies registered in the last N days (0 = skip)")
    p.add_argument("--limit", type=int, default=200, help="Max new companies")
    p.add_argument("--established", type=int, default=0,
                   help="Also fetch up to N established companies (1-10 years old, >=1 employee)")
    p.add_argument("--min-score", type=int, default=30)
    p.add_argument("--include-unreachable", action="store_true", help="Keep companies with no contact route")
    p.add_argument("--no-websites", action="store_true", help="Skip website checks (fast)")
    p.add_argument("--no-accounts", action="store_true", help="Skip Regnskapsregisteret")
    p.add_argument("--pagespeed-top", type=int, default=40,
                   help="Mobile PageSpeed for the top N (needs PAGESPEED_API_KEY)")
    p.add_argument("--sender", default="", help="Your name/company, used in the draft first message. Empty = no drafts")
    p.add_argument("--out", default="", help="CSV file (default leads-YYYY-MM-DD.csv)")
    p.add_argument("--markdown", default="")
    p.add_argument("--json", default="")
    p.add_argument("--merge", default="", help="Previous JSON file to merge with")
    p.add_argument("--keep-days", type=int, default=90, help="Drop merged leads first seen more than N days ago")
    p.set_defaults(func=cmd_prospect)
    return ap


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return a.func(a)
    except ValueError as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
    except NETWORK_ERRORS as ex:
        print(f"network error: {getattr(ex, 'reason', ex)}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
