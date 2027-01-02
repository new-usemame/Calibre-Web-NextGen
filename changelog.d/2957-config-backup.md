### Added

- **Back up your configuration from the new UI.** Admin → Backups makes a zip of the databases (`app.db`, `cwa.db`, `metadata.db`) and the small settings files beside them, lists every backup with Download and Delete, and leaves the books out. A passphrase is optional: with one, the encryption keys (including the one for Book sources), Google files and Calibre plugins are included, locked with it; without one they are left out (#2957).
