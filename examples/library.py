"""Use firmaradar as a Python library."""
from firmaradar import brreg, website

company = brreg.get_company("923609016")
print(company.name, company.org_form, company.industry, company.municipality)

accounts = brreg.get_accounts(company.orgnr)
if accounts:
    print(f"{accounts.year}: revenue {accounts.revenue:,} {accounts.currency} ({accounts.kind})")

# Newest bakeries (NACE 10.71) in Bergen (4601)
for c in brreg.search_companies(municipalities=["4601"], industries=["10.71"], limit=10):
    print(c.registered, c.name, c.website or "-")

audit = website.audit("example.com")
print(audit.status, audit.platform, audit.https, audit.mobile_viewport)
