"""Offline tests: every network call is replaced by a fake."""
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from firmaradar import brreg, contact, mcp_server, output, website  # noqa: E402
from firmaradar.net import Page  # noqa: E402
from firmaradar.pipeline import Options, established_window, run  # noqa: E402
from firmaradar.scoring import Profile, draft_message, mark_chains, score  # noqa: E402

TODAY = dt.date(2026, 11, 25)
PROFILE = Profile.load("web-agency")
TEXT = "<p>Velkommen til oss. Vi har holdt på lenge og hjelper kundene våre hver dag.</p>"


def unit(orgnr, name, form="AS", code="47.710", site=None, email=None, reg="2026-11-01", phone="22000000", **kw):
    e = {"organisasjonsnummer": orgnr, "navn": name, "organisasjonsform": {"kode": form},
         "naeringskode1": {"kode": code, "beskrivelse": "Butikkhandel med klær"},
         "forretningsadresse": {"kommune": "OSLO", "kommunenummer": "0301", "postnummer": "0150",
                                "poststed": "OSLO", "adresse": ["Storgata 1"]},
         "registreringsdatoEnhetsregisteret": reg, "telefon": phone, **kw}
    if site:
        e["hjemmeside"] = site
    if email:
        e["epostadresse"] = email
    return e


OLD = Page(True, "http://old.no", False, "<html><body>" + TEXT + "© 2019 Old AS</body></html>", "", 1.0)
SHOPIFY = Page(True, "https://shop.no", True, '<meta name="viewport" content="x"><script src="https://cdn.shopify.com/x.js">'
               '</script><a href="/cart">Handlekurv</a>' + TEXT + " © 2026", "", 0.5)
WIX = Page(True, "https://wix.no", True, '<meta name="viewport" content="x"><img src="https://static.wixstatic.com/a.png">'
           + TEXT + ' © 2025 <a href="mailto:post@wix.no">post@wix.no</a>'
           ' <a href="https://www.instagram.com/wixbutikk/">IG</a>', "", 0.5)
PARKED = Page(True, "https://parked.no", True, "<html><body>This domain is for sale</body></html>", "", 0.3)


def fake_fetch(address):
    key = address.replace("https://", "").replace("http://", "").replace("www.", "")
    return {"old.no": OLD, "shop.no": SHOPIFY, "wix.no": WIX, "parked.no": PARKED}.get(key, Page(False, error="timeout"))


def lead_for(e, check=True):
    c = brreg.company_from_unit(e)
    site = website.audit(c.website, fetch=fake_fetch) if check else None
    return score(c, PROFILE, TODAY, None, site)


class OrgnrTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(brreg.normalize_orgnr("923 609 016"), "923609016")
        with self.assertRaises(ValueError):
            brreg.normalize_orgnr("123")

    def test_mod11(self):
        self.assertTrue(brreg.valid_orgnr("923609016"))   # Equinor ASA
        self.assertFalse(brreg.valid_orgnr("923609017"))


class BrregTests(unittest.TestCase):
    def test_pagination_dedup_and_prefix_filter(self):
        pages = [
            {"_embedded": {"enheter": [unit(str(i), f"F{i}") for i in range(100)]}, "page": {"totalPages": 2}},
            {"_embedded": {"enheter": [unit("5", "dup"), unit("999", "X AS KONKURSBO", form="KBO")] + [unit(str(i), f"F{i}", code="68.100" if i == 120 else "47.710")
                                                             for i in range(100, 150)]}, "page": {"totalPages": 2}},
        ]
        urls = []

        def fetch(url):
            urls.append(url)
            return pages[len(urls) - 1]
        res = brreg.search_companies(municipalities=["0301"], industries=["47"], limit=500, fetch=fetch, pause=0)
        self.assertEqual(len(res), 149)  # duplicate and 68.100 dropped
        self.assertIn("kommunenummer=0301", urls[0])
        self.assertIn("konkurs=false", urls[0])

    def test_get_company_not_found(self):
        def fetch(url):
            raise urllib.error.HTTPError(url, 404, "nf", None, None)
        self.assertIsNone(brreg.get_company("923609016", fetch=fetch))

    def test_accounts_picks_latest(self):
        data = [
            {"regnskapsperiode": {"tilDato": "2023-12-31"},
             "resultatregnskapResultat": {"driftsresultat": {"driftsinntekter": {"sumDriftsinntekter": 100}}}},
            {"regnskapsperiode": {"tilDato": "2024-12-31"},
             "resultatregnskapResultat": {"aarsresultat": 50, "driftsresultat": {
                 "driftsresultat": 80, "driftsinntekter": {"sumDriftsinntekter": 2_500_000}}},
             "egenkapitalGjeld": {"egenkapital": {"sumEgenkapital": 300}}, "regnskapstype": "SELSKAP"},
            {"regnskapsperiode": {"tilDato": "2024-12-31"}, "regnskapstype": "KONSERN", "valuta": "USD",
             "resultatregnskapResultat": {"driftsresultat": {"driftsinntekter": {"sumDriftsinntekter": 9}}}},
        ]
        acc = brreg.get_accounts("923609016", fetch=lambda u: data)
        self.assertEqual((acc.year, acc.revenue, acc.operating_result, acc.net_result, acc.equity),
                         ("2024", 2_500_000, 80, 50, 300))
        self.assertEqual((acc.kind, acc.currency), ("SELSKAP", "NOK"))

    def test_accounts_network_error(self):
        def fetch(url):
            raise OSError("down")
        self.assertIsNone(brreg.get_accounts("923609016", fetch=fetch))


class ContactTests(unittest.TestCase):
    def test_generic_email(self):
        self.assertTrue(contact.is_generic_email("post@firma.no"))
        self.assertFalse(contact.is_generic_email("ola@firma.no"))
        self.assertFalse(contact.is_generic_email("post@gmail.com"))

    def test_phone(self):
        self.assertEqual(contact.normalize_phone("+47 22 00 00 00"), "22000000")
        self.assertEqual(contact.normalize_phone("123"), "")

    def test_enk_is_called_not_emailed(self):
        route, _ = contact.contact_route("ENK", "post@firma.no", "91234567", True, False)
        self.assertEqual(route, contact.CALL)

    def test_personal_email_not_used(self):
        l = lead_for(unit("1", "Kari Klær AS", email="kari@kariklaer.no", phone=""), check=False)
        self.assertEqual(l.route, contact.NONE)
        self.assertEqual(l.email, "")


class WebsiteTests(unittest.TestCase):
    def test_platforms_and_signals(self):
        a = website.audit("wix.no", fetch=fake_fetch)
        self.assertEqual((a.status, a.platform, a.https, a.mobile_viewport), ("ok", "Wix", True, True))
        self.assertEqual(a.generic_email, "post@wix.no")
        self.assertEqual(a.socials, ["https://www.instagram.com/wixbutikk"])
        self.assertEqual(website.audit("shop.no", fetch=fake_fetch).platform, "Shopify")

    def test_parked_down_social(self):
        self.assertEqual(website.audit("parked.no", fetch=fake_fetch).status, "parked")
        self.assertEqual(website.audit("nope.no", fetch=fake_fetch).status, "down")
        self.assertEqual(website.audit("facebook.com/firma", fetch=fake_fetch).status, "social_only")

    def test_guess_requires_name_in_visible_text(self):
        title_only = Page(True, "https://blanc.no", True, "<title>blanc.no</title><body>" + TEXT + "</body>", "", 0.2)
        real = Page(True, "https://blanc.no", True, "<body>" + TEXT + " Blanc butikk</body>", "", 0.2)
        ok = lambda *a: None  # noqa: E731
        self.assertIsNone(website.guess_website("Blanc AS", fetch=lambda d: title_only, resolve=ok))
        self.assertIsNotNone(website.guess_website("Blanc AS", fetch=lambda d: real, resolve=ok))


class ScoringTests(unittest.TestCase):
    def test_shopify_scores_low_old_site_high(self):
        shop = lead_for(unit("1", "Ny AS", site="shop.no"))
        old = lead_for(unit("2", "Gammel AS", site="old.no"))
        self.assertGreater(old.score, shop.score)
        self.assertIn("Already on Shopify", shop.reasons)
        self.assertIn("No https", old.reasons)
        self.assertIn("Not mobile friendly", old.reasons)
        self.assertIn("Looks outdated (© 2019)", old.reasons)

    def test_negative_industry_excluded(self):
        self.assertIn("47.3", PROFILE.excluded_industries())
        self.assertNotIn("47.9", PROFILE.wanted_industries())  # covered by "47"
        self.assertIn("47", PROFILE.wanted_industries())

    def test_chain(self):
        leads = [lead_for(unit(str(i), f"Kjede {n} AS"), check=False) for i, n in enumerate(["Sola", "Sandnes"])]
        before = leads[0].score
        mark_chains(leads, PROFILE)
        self.assertLess(leads[0].score, before)

    def test_draft_only_with_sender(self):
        l = lead_for(unit("1", "Gammel AS", site="old.no"))
        self.assertEqual(draft_message(l, PROFILE, ""), "")
        d = draft_message(l, PROFILE, "Eksempel Web")
        self.assertIn("Eksempel Web", d)
        self.assertIn("Gammel", d)

    def test_custom_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "x.json")
            with open(p, "w") as f:
                json.dump({"name": "x", "industries": [{"prefix": "62", "label": "IT", "points": 40}], "signals": {}}, f)
            prof = Profile.load(p)
            self.assertEqual(prof.industry("62.010"), ("IT", 40))


class PipelineTests(unittest.TestCase):
    def test_run_filters_and_sorts(self):
        companies = [brreg.company_from_unit(unit("1", "Gammel AS", site="old.no")),
                     brreg.company_from_unit(unit("2", "Ny AS", site="shop.no")),
                     brreg.company_from_unit(unit("3", "Ingen AS", phone="", form="AS"))]
        seen = {}

        def search(**kw):
            seen.update(kw)
            return companies

        def evaluate(c, profile, today, opts):
            site = website.audit(c.website, fetch=fake_fetch) if c.website else website.WebsiteAudit("", "none")
            return score(c, profile, today, None, site)
        leads = run(PROFILE, Options(new_days=30, min_score=0, sender="Test"), TODAY, search, evaluate)
        self.assertEqual([l.company.orgnr for l in leads], ["1", "2"])  # 3 has no contact route
        self.assertIn("47.3", seen["exclude_industries"])
        self.assertTrue(leads[0].draft)

    def test_established_window_is_a_month(self):
        start, end = established_window(TODAY)
        s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
        self.assertEqual(s.day, 1)
        self.assertEqual(s.month, e.month)
        self.assertGreaterEqual((TODAY - s).days, 365)


class OutputTests(unittest.TestCase):
    def test_json_merge_keeps_first_seen(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1, p2 = os.path.join(tmp, "a.json"), os.path.join(tmp, "b.json")
            output.write_json([lead_for(unit("1", "A AS"), check=False)], p1, today=dt.date(2026, 11, 1))
            rows = output.write_json([lead_for(unit("2", "B AS"), check=False)], p2, previous=p1,
                                     keep_days=90, today=TODAY)
            self.assertEqual({r["orgnr"]: r["first_seen"] for r in rows}, {"1": "2026-11-01", "2": "2026-11-25"})

    def test_csv_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            leads = [lead_for(unit("1", "A AS", site="old.no"))]
            output.write_csv(leads, os.path.join(tmp, "a.csv"))
            output.write_markdown(leads, os.path.join(tmp, "a.md"), "T")
            with open(os.path.join(tmp, "a.csv"), encoding="utf-8-sig") as f:
                self.assertTrue(f.readline().startswith("score;name"))


class McpTests(unittest.TestCase):
    def test_protocol(self):
        init = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "firmaradar")
        self.assertIsNone(mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        tools = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertEqual({t["name"] for t in tools},
                         {"lookup_company", "search_companies", "get_accounts", "audit_website"})
        err = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "nope"})
        self.assertEqual(err["error"]["code"], -32601)

    def test_stdio_loop(self):
        stdin, stdout = sys.stdin, sys.stdout
        try:
            sys.stdin = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
            sys.stdout = io.StringIO()
            mcp_server.main()
            self.assertEqual(json.loads(sys.stdout.getvalue())["result"], {})
        finally:
            sys.stdin, sys.stdout = stdin, stdout


if __name__ == "__main__":
    unittest.main()
