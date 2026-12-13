### Fixed

- **Your KOReader position reaches a Kobo even if CWNG had no KEPUB when you synced.** CWNG used to drop the exact paragraph when the library only had an EPUB at that moment. It now converts the position once the KEPUB exists. This works with the CWNG plugin and with KOReader's built-in sync. Positions saved before this release may need one more sync from KOReader. Thanks to @wolffshots. (#3064)
