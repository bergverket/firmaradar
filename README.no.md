# firmaradar

**Slå opp, sjekk og ranger norske bedrifter med åpne offentlige data.**
Kommandolinjeverktøy, Python-bibliotek og MCP-server. Ren Python 3.10+, ingen pakker å installere, ingen API-nøkler.

[English version](README.md)

## Hva det gjør

| Kommando | Hva du får |
|---|---|
| `firmaradar lookup <orgnr>` | Et firma fra **Enhetsregisteret**: navn, organisasjonsform, næringskode, adresse, ansatte, nettside, stiftelsesdato. `--accounts` legger til siste tall fra **Regnskapsregisteret** (driftsinntekter, driftsresultat, årsresultat, egenkapital). |
| `firmaradar search` | Søk i Enhetsregisteret på navn, kommune, næringskode, organisasjonsform og registreringsdato. Nyeste først. |
| `firmaradar audit <url>` | Rask sjekk av forsiden til en nettside: oppe, nede eller parkert, plattform (Shopify, Wix, WordPress, WooCommerce ...), https, mobil, nettbutikk, ©-år, lenker til sosiale medier og generell kontaktinfo. |
| `firmaradar prospect` | Hele løpet: finn firma, hent regnskap, sjekk nettsiden, gi en score 0–100 med begrunnelse, og skriv en rangert liste som CSV, JSON eller Markdown. |
| `firmaradar-mcp` | En MCP-server (stdio) med verktøyene `lookup_company`, `search_companies`, `get_accounts` og `audit_website`, så AI-assistenter og agenter kan bruke registrene direkte. |

Vi lagde dette til vårt eget lille nettbyrå i Stavanger, for å finne lokale bedrifter som kan trenge ny nettside eller nettbutikk. Scoren styres av en JSON-**profil**, så du kan stille den inn for noe helt annet: et regnskapsbyrå som ser etter nye AS, en forsker som følger nye firma i en kommune, eller et salgsteam som kvalifiserer emner.

## Installer

```bash
pip install git+https://github.com/bergverket/firmaradar
```

## Eksempler

```bash
firmaradar lookup 923609016 --accounts
firmaradar search --municipality 0301 --industry 96.02 --limit 20 --json   # nye frisører i Oslo
firmaradar audit eksempel.no
firmaradar prospect --municipality 1103 --days 14 --established 200 --markdown emner.md
firmaradar prospect --municipality 1103 --sender "Eksempel Web, et lite nettbyrå i Stavanger"   # med utkast til første melding
firmaradar prospect --profile examples/accountant-profile.json --days 30
```

Kommunenummer: `0301` Oslo, `4601` Bergen, `5001` Trondheim, `1103` Stavanger ([hele lista hos SSB](https://www.ssb.no/klass/klassifikasjoner/131)). Næringskoder: [SSB SN2007](https://www.ssb.no/klass/klassifikasjoner/6). Flere eksempler i [`examples/`](examples/).

## Ryddig fra start

- **Bare åpne kilder.** Brønnøysundregistrenes åpne API-er, firmaets egen forside (og én kontaktside), og eventuelt Google PageSpeed med din egen nøkkel. Vi henter med vilje **ikke** fra 1881, Gule Sider, Proff, Facebook eller Instagram, fordi vilkårene deres forbyr det.
- **Ingenting blir sendt.** Verktøyet lager en liste. Du bestemmer hvem du kontakter, og du skriver meldingen selv.
- **Markedsføringsloven § 15.** E-post med markedsføring til en navngitt person krever samtykke, også på jobbadressen. firmaradar tar bare vare på generelle adresser (`post@`, `hei@`, `kontakt@` ...) og foreslår å ringe enkeltpersonforetak. Dette er en forsiktig tommelfingerregel, ikke juridisk rådgivning. Sjekk også [Reservasjonsregisteret](https://www.brreg.no/om-oss/registrene-vare/om-reservasjonsregisteret/) før telefonsalg.
- **GDPR.** Lagre bare det du trenger, og slett emner du ikke skal kontakte. `--merge` og `--keep-days` rydder gamle oppføringer automatisk.

## Data og lisens

Data om firma og regnskap kommer fra [Brønnøysundregistrene](https://data.brreg.no/) under [Norsk lisens for offentlige data (NLOD 2.0)](https://data.norge.no/nlod/no/2.0). Koden har MIT-lisens, se [LICENSE](LICENSE). firmaradar er ikke tilknyttet Brønnøysundregistrene.

## Utvikling

```bash
python3 -m unittest discover -s tests -v
```

Issues og pull requests er velkomne, gjerne på norsk. Se [CONTRIBUTING.md](CONTRIBUTING.md).

Laget av [Bergverket](https://bergverket.no), Stavanger.
