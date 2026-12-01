"""Clients for the open APIs of Brønnøysundregistrene (data.brreg.no).

Data is published under the Norwegian Licence for Open Government Data (NLOD 2.0).
No API key is needed.
"""
from __future__ import annotations

import re
import time
import urllib.error
import urllib.parse
from dataclasses import asdict, dataclass, field
from typing import Callable, Iterable

from .net import NETWORK_ERRORS, fetch_json

UNITS_URL = "https://data.brreg.no/enhetsregisteret/api/enheter"
ACCOUNTS_URL = "https://data.brreg.no/regnskapsregisteret/regnskap/"
BRREG_PAGE_URL = "https://virksomhet.brreg.no/oppslag/enheter/"
MAX_RESULTS = 10_000  # the API refuses page * size beyond this

Fetcher = Callable[[str], "dict | list"]


@dataclass
class Company:
    orgnr: str
    name: str
    org_form: str = ""
    industry_code: str = ""
    industry: str = ""
    municipality: str = ""
    municipality_number: str = ""
    address: str = ""
    registered: str = ""
    founded: str = ""
    employees: int | None = None
    website: str = ""
    email: str = ""
    phone: str = ""
    bankrupt: bool = False
    winding_up: bool = False

    @property
    def brreg_url(self) -> str:
        return BRREG_PAGE_URL + self.orgnr

    def to_dict(self) -> dict:
        d = asdict(self)
        d["brreg_url"] = self.brreg_url
        return d


@dataclass
class Accounts:
    year: str
    revenue: int | None = None
    operating_result: int | None = None
    net_result: int | None = None
    equity: int | None = None
    currency: str = "NOK"
    kind: str = ""  # SELSKAP (company) or KONSERN (group)
    raw: dict = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("raw")
        return d


def normalize_orgnr(value: str) -> str:
    """'923 609 016' -> '923609016'. Raises ValueError if it is not 9 digits."""
    digits = re.sub(r"\D", "", str(value))
    if len(digits) != 9:
        raise ValueError(f"Not a Norwegian organisation number: {value!r}")
    return digits


def valid_orgnr(value: str) -> bool:
    """Check the MOD11 control digit of an organisation number."""
    try:
        d = normalize_orgnr(value)
    except ValueError:
        return False
    weights = [3, 2, 7, 6, 5, 4, 3, 2]
    rest = sum(int(a) * w for a, w in zip(d[:8], weights)) % 11
    control = 0 if rest == 0 else 11 - rest
    return control != 10 and control == int(d[8])


def company_from_unit(e: dict) -> Company:
    adr = e.get("forretningsadresse") or e.get("postadresse") or {}
    nk = e.get("naeringskode1") or {}
    street = " ".join(adr.get("adresse") or [])
    return Company(
        orgnr=e.get("organisasjonsnummer", ""),
        name=e.get("navn", ""),
        org_form=(e.get("organisasjonsform") or {}).get("kode", ""),
        industry_code=nk.get("kode", ""),
        industry=nk.get("beskrivelse", ""),
        municipality=adr.get("kommune", "") or adr.get("poststed", ""),
        municipality_number=adr.get("kommunenummer", ""),
        address=", ".join(filter(None, [street, adr.get("postnummer", ""), adr.get("poststed", "")])),
        registered=e.get("registreringsdatoEnhetsregisteret", "") or "",
        founded=e.get("stiftelsesdato", "") or "",
        employees=e.get("antallAnsatte"),
        website=(e.get("hjemmeside") or "").strip(),
        email=(e.get("epostadresse") or "").strip().lower(),
        phone=(e.get("mobil") or e.get("telefon") or "").strip(),
        bankrupt=bool(e.get("konkurs")),
        winding_up=bool(e.get("underAvvikling") or e.get("underTvangsavviklingEllerTvangsopplosning")),
    )


def get_company(orgnr: str, fetch: Fetcher = fetch_json) -> Company | None:
    """Look up one company. Returns None if it does not exist (or was deleted)."""
    try:
        data = fetch(f"{UNITS_URL}/{normalize_orgnr(orgnr)}")
    except urllib.error.HTTPError as ex:
        if ex.code in (404, 410):
            return None
        raise
    return company_from_unit(data) if isinstance(data, dict) else None


def _code_matches(code: str, prefixes: Iterable[str]) -> bool:
    return bool(code) and any(code.startswith(p) for p in prefixes)


def search_companies(
    *,
    name: str = "",
    municipalities: Iterable[str] = (),
    industries: Iterable[str] = (),
    exclude_industries: Iterable[str] = (),
    org_forms: Iterable[str] = (),
    registered_from: str = "",
    founded_from: str = "",
    founded_to: str = "",
    min_employees: int | None = None,
    include_inactive: bool = False,
    limit: int = 100,
    fetch: Fetcher = fetch_json,
    pause: float = 0.2,
) -> list[Company]:
    """Search Enhetsregisteret, newest registrations first, page by page.

    `industries` are NACE code prefixes (e.g. "47" retail, "96.02" hairdressing).
    Brreg filters on whole codes, so prefixes are also checked locally.
    """
    industries, exclude = list(industries), list(exclude_industries)
    params: dict[str, str] = {"size": "100", "sort": "registreringsdatoEnhetsregisteret,DESC"}
    if not include_inactive:
        params.update(konkurs="false", underAvvikling="false",
                      underTvangsavviklingEllerTvangsopplosning="false")
    if name:
        params["navn"] = name
    if municipalities:
        params["kommunenummer"] = ",".join(municipalities)
    if industries:
        params["naeringskode"] = ",".join(industries)
    if org_forms:
        params["organisasjonsform"] = ",".join(org_forms)
    if registered_from:
        params["fraRegistreringsdatoEnhetsregisteret"] = registered_from
    if founded_from:
        params["fraStiftelsesdato"] = founded_from
    if founded_to:
        params["tilStiftelsesdato"] = founded_to
    if min_employees is not None:
        params["fraAntallAnsatte"] = str(min_employees)

    out: list[Company] = []
    seen: set[str] = set()
    page = 0
    while len(out) < limit:
        params["page"] = str(page)
        data = fetch(UNITS_URL + "?" + urllib.parse.urlencode(params))
        units = (data or {}).get("_embedded", {}).get("enheter", [])
        if not units:
            break
        for e in units:
            nr = e.get("organisasjonsnummer")
            code = (e.get("naeringskode1") or {}).get("kode", "")
            # The same unit can appear on two pages when many share a registration date.
            if nr in seen or _code_matches(code, exclude):
                continue
            # Bankruptcy estates (KBO) are separate units that the konkurs filter does not catch.
            if not include_inactive and (e.get("organisasjonsform") or {}).get("kode") == "KBO":
                continue
            if industries and not _code_matches(code, industries):
                continue
            seen.add(nr)
            out.append(company_from_unit(e))
        total_pages = data.get("page", {}).get("totalPages", 1)
        page += 1
        if page >= total_pages or (page + 1) * 100 > MAX_RESULTS:
            break
        if pause:
            time.sleep(pause)
    return out[:limit]


def _find_number(d, key):
    """Depth-first search for the first numeric value called `key`."""
    if isinstance(d, dict):
        if isinstance(d.get(key), (int, float)):
            return d[key]
        values = d.values()
    elif isinstance(d, list):
        values = d
    else:
        return None
    for v in values:
        n = _find_number(v, key)
        if n is not None:
            return n
    return None


def get_accounts(orgnr: str, fetch: Fetcher = fetch_json) -> Accounts | None:
    """Latest annual accounts from Regnskapsregisteret, or None.

    Only some organisation forms file accounts (AS, ASA, SA, ...). Sole proprietorships (ENK) do not.
    """
    try:
        data = fetch(ACCOUNTS_URL + normalize_orgnr(orgnr))
    except NETWORK_ERRORS:
        return None
    rows = [r for r in (data if isinstance(data, list) else [data]) if isinstance(r, dict)]
    if not rows:
        return None
    # One filing per year, sometimes both a company (SELSKAP) and a group (KONSERN) version.
    latest = max(rows, key=lambda r: ((r.get("regnskapsperiode") or {}).get("tilDato", ""),
                                      r.get("regnskapstype") == "SELSKAP"))
    as_int = lambda v: None if v is None else int(v)  # noqa: E731
    return Accounts(
        year=((latest.get("regnskapsperiode") or {}).get("tilDato") or "")[:4],
        revenue=as_int(_find_number(latest, "sumDriftsinntekter")),
        operating_result=as_int(_find_number(latest, "driftsresultat")),
        net_result=as_int(_find_number(latest, "aarsresultat")),
        equity=as_int(_find_number(latest, "sumEgenkapital")),
        currency=latest.get("valuta") or "NOK",
        kind=latest.get("regnskapstype", ""),
        raw=latest,
    )
