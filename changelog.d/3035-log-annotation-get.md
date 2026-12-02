### Added

- **Kobo annotation GETs are now traced at DEBUG (#3035).** Each authenticated owned-book request logs an `arrived` line before CWNG looks up who holds the book's annotations, and an `answered` line with the HTTP status, whether CWNG already holds the book (`sticky`) and whether CWNG attempted an upstream request (`proxied`). `proxied=False` means CWNG did not attempt to contact Kobo; it does not say whether the body came from live rows or a saved snapshot. A request with an `arrived` line and no `answered` line failed before a response was chosen.
