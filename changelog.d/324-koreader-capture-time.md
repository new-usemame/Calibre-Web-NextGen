### Fixed

- **KOReader’s Sync now can keep the newer reading position from your Kobo (#324).** Queued progress keeps the time KOReader first observed that position. Opening Sync now later no longer gives the same page a fresh timestamp. A deliberate Push still lets you send your current page. Sync now also fetches the newest position when the book was opened or synced only seconds before; it used to skip that.
