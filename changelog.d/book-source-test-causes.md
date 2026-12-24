### Fixed

- **A requested book no longer stays on "Importing" forever.** The finished download was placed in the ingest folder, but the ingest service could miss it, and the book only arrived after a restart.
- **Testing a download client or indexer now says what to fix.** Under **Admin → Book sources**, a missing category, a folder CWNG can't open or a wrong address all ended in "The connection did not answer with a response we can read". Each now has its own message, and an indexer whose download client fails says so.
- **Find books no longer calls an indexer empty before you search.** An indexer has no list to browse, so the page now asks for a title or author.

### Changed

- **Adding a download client is easier to fill in.** Name and address come first, the address field shows what each client's address looks like, and **This connection is on my home or local network** starts switched on for download clients.
