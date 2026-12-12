### Fixed

- **Keep a shared KOReader position when CWNG makes the KEPUB at download time.** If CWNG had only an EPUB when KOReader saved the position, it can prepare the matching Kobo location when the KEPUB becomes available and send it after confirming the download. Older positions whose source cannot be confirmed may need a fresh KOReader sync.
