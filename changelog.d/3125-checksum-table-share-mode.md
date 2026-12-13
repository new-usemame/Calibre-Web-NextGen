### Fixed

- **KOReader progress shows in the web library with `NETWORK_SHARE_MODE` or `DESKTOP_COMPAT_MODE` on.** Devices could sync with each other while the library page stayed at an old percentage, because CWNG never created the table that matches a KOReader file to its book in those modes. It is now created at startup when KOReader sync is on, and existing books are scanned in the background. Reported by @daBigR--. (#3125)
