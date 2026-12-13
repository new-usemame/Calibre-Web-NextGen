### Added
- **Keep a book's reading off Hardcover from the new UI.** The edit page has the two Hardcover switches the classic editor has: one for highlights and notes, one for reading progress. They show when the matching sync is on. (#1307)

### Fixed
- **The classic editor's Hardcover switches now save right away.** A ticked box was only stored once something else on the server happened to be saved, so a restart could lose it. With only highlight sync on it was never stored. The boxes also show with Kobo sync off, because KOReader and the web reader report to Hardcover too. (#1307)
