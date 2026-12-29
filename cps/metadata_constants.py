# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# SPDX-License-Identifier: GPL-3.0-or-later
"""Single source of truth for metadata auto-fetch defaults (fork #405).

Before this module the default provider order was hard-coded in four places that
disagreed (cps/metadata_helper.py, the now-deleted cps/auto_metadata.py,
cps/cwa_functions.py, and scripts/cwa_schema.sql + cps/templates/cwa_settings.html),
so the order a user configured was not reliably the order that ran, and Open Library
— a strong general provider that ships in this fork — was in none of them. Every
Python fallback now imports these constants; the SQL schema default and the template
fallback are kept byte-identical to DEFAULT_METADATA_PROVIDER_HIERARCHY_JSON (a unit
test pins the agreement).
"""

# Ordered strongest-general-first. Open Library sits right after Google because it
# resolves clean editions + cross-identifiers for a wide catalogue; ibdb/dnb/douban
# are the regional/fallback providers. Keep this list and the JSON form in sync.
DEFAULT_METADATA_PROVIDER_HIERARCHY = ["google", "openlibrary", "ibdb", "dnb", "douban"]

# Compact JSON form (no spaces) so it matches the SQL schema default and the Jinja
# template fallback literally — the agreement is asserted in
# tests/unit/test_metadata_autofetch_safety.py.
DEFAULT_METADATA_PROVIDER_HIERARCHY_JSON = '["google","openlibrary","ibdb","dnb","douban"]'

# Scraper integrations whose upstream markup/anti-bot posture makes them unsuitable
# as surprise defaults. Users must explicitly opt in through an existing provider
# toggle; an explicit saved True/False always wins.
# Databáze knih, the BnF and Wikidata need an explicit opt-in: selecting the provider in the ingest
# order or turning it on in manual search is required before contacting it.
ORDER_OPT_IN_METADATA_PROVIDERS = frozenset({"bnf", "databazeknih", "wikidata"})
DEFAULT_OFF_METADATA_PROVIDERS = frozenset({"goodreads", "bolcom"}) | ORDER_OPT_IN_METADATA_PROVIDERS


def metadata_provider_enabled(provider_id, enabled_map, configured_order=()):
    """Honor explicit toggles; ingest may also opt in through its saved order."""
    default = (provider_id not in DEFAULT_OFF_METADATA_PROVIDERS or
               (provider_id in ORDER_OPT_IN_METADATA_PROVIDERS and provider_id in configured_order))
    return bool(enabled_map.get(
        provider_id, default
    ))
