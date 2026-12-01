# Contributing

Thanks for helping! Issues and pull requests are welcome in English or Norwegian.

- Keep it dependency-free (standard library only, Python 3.10+).
- Tests must not touch the network: pass a fake `fetch` function, like the existing tests do.
- Run `python3 -m unittest discover -s tests -v` before opening a PR.
- New data sources must be open and allow automated access in their terms. No scraping of sites that forbid it.
- Never commit real lead lists, personal data or API keys.

Good first ideas: more platform fingerprints in `website.py`, more profiles in `src/firmaradar/profiles/`,
an English/Norwegian switch for the reasons text, and support for Enhetsregisteret's sub-units (underenheter).
