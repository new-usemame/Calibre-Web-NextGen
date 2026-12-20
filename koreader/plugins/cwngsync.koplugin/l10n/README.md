# Translating cwngsync

Run `python3 scripts/update_cwngsync_pot.py` from the repository root to
extract the current Lua strings with GNU gettext. The rest of these commands
run from `koreader/plugins/cwngsync.koplugin/l10n`.

To add a locale, use the locale code shown by KOReader and initialize its catalog.
These commands initialize French.

```sh
mkdir -p fr
msginit --locale=fr --input=templates/cwngsync.pot --output-file=fr/cwngsync.po
```

Use `msgmerge` to refresh an existing catalog and `msgfmt` to validate it.

```sh
msgmerge --update --backup=none --no-fuzzy-matching sk/cwngsync.po templates/cwngsync.pot
msgfmt --check --output-file=/dev/null sk/cwngsync.po
```

Keep placeholders such as `%1` and `%2` in the appropriate forms. KOReader
selects the plural index, so keep the number and order of forms consistent
with its catalog for the locale. Empty and fuzzy translations fall back to
English when KOReader has no translation for the string. The plugin reads the
`.po` files directly, so the compiled catalog is only needed for validation.
