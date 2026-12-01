### Fixed

- **The container starts when `CWA_PROCESSED_BOOKS_DIR` is on an NFS share with root squash.** Start-up now creates the backup folders as the app user when root is refused, instead of stopping with "could not prepare required runtime directories". Reported by @sgreadly.
