"""Write leads as CSV (Excel/Numbers friendly), JSON or Markdown."""
from __future__ import annotations

import csv
import datetime as dt
import json

from .scoring import Lead

COLUMNS = [
    "score", "name", "reasons", "contact_route_text", "phone", "email", "website", "website_status",
    "platform", "socials", "pagespeed_mobile", "employees", "revenue", "accounts_year", "industry",
    "segment", "industry_code", "org_form", "municipality", "address", "registered", "founded",
    "orgnr", "sources", "brreg_url", "draft",
]


def _cell(v):
    if isinstance(v, list):
        return "; ".join(map(str, v))
    return "" if v is None else v


def write_csv(leads: list[Lead], path: str, delimiter: str = ";") -> None:
    """Semicolon + BOM by default, so Norwegian Excel/Numbers open it correctly."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=delimiter)
        w.writerow(COLUMNS + ["status", "note"])
        for l in leads:
            d = l.to_dict()
            w.writerow([_cell(d.get(k)) for k in COLUMNS] + ["", ""])


def write_json(leads: list[Lead], path: str, meta: dict | None = None, previous: str = "", keep_days: int = 0,
               today: dt.date | None = None) -> list[dict]:
    """Write all leads. With `previous`, merge with an earlier file so the list grows week by week;
    `first_seen` keeps the date we first saw each company, and entries older than `keep_days` drop out."""
    today = today or dt.date.today()
    old: dict[str, dict] = {}
    if previous:
        try:
            with open(previous, encoding="utf-8") as f:
                old = {e["orgnr"]: e for e in json.load(f).get("leads", [])}
        except (OSError, ValueError, KeyError):
            old = {}
    if keep_days:
        cutoff = (today - dt.timedelta(days=keep_days)).isoformat()
        old = {k: v for k, v in old.items() if v.get("first_seen", "") >= cutoff}
    for l in leads:
        d = l.to_dict()
        d["first_seen"] = old.get(l.company.orgnr, {}).get("first_seen", today.isoformat())
        old[l.company.orgnr] = d
    rows = sorted(old.values(), key=lambda d: (d["first_seen"], d["score"]), reverse=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                   **(meta or {}), "count": len(rows), "leads": rows}, f, ensure_ascii=False, indent=1)
    return rows


def write_markdown(leads: list[Lead], path: str, title: str, top: int = 25) -> None:
    def c(s):
        return str(s or "").replace("|", "/").replace("\n", " ")
    lines = [f"# {title}", "", f"{len(leads)} leads, showing the top {min(top, len(leads))}.", "",
             "| Score | Name | Industry | Why | Contact | Phone | E-mail | Website |",
             "|---:|---|---|---|---|---|---|---|"]
    for l in leads[:top]:
        d = l.to_dict()
        lines.append(f"| {l.score} | [{c(d['name'])}]({d['brreg_url']}) | {c(d['industry'])} ({d['industry_code']}) | "
                     f"{c('; '.join(l.reasons))} | {c(l.route_text)} | {c(l.phone)} | {c(l.email) or '–'} | "
                     f"{c(d['website']) or '–'} |")
    lines += ["", "Sources: Enhetsregisteret and Regnskapsregisteret (data.brreg.no, NLOD 2.0), the companies' own "
              "websites and optionally Google PageSpeed. Nothing has been sent to anyone."]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
