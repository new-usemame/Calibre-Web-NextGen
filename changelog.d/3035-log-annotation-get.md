### Added

- **Kobo annotation GETs now appear in the DEBUG log (#3035).** Each owned-book request logs the user, book, device, whether CWNG is already that book's annotation authority, and whether the page carries a cursor, mirroring the existing PATCH line. A GET with no "Proxying GET" line after it was answered by CWNG.
