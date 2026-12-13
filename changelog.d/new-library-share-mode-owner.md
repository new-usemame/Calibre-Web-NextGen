### Fixed

- **A new library can be used when `NETWORK_SHARE_MODE` is on from the first start.** CWNG created `metadata.db` as root and left it that way, so every import failed with "attempt to write a readonly database". The new file now belongs to the app's user. Libraries you already have are not changed.
