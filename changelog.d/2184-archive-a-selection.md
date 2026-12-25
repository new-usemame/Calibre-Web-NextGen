### Added

- **Archive several books at once in the new interface.** Select books in your library or on a shelf and choose **Archive**. On the Archived page the same button takes them back out. (#2184, asked for by cammarata.m on Discord)
- **Take several books off a shelf at once in the new interface.** Select them on the shelf and choose **Remove from shelf**. The books stay in your library.

### Fixed

- **`NETWORK_SHARE_MODE` and `DESKTOP_COMPAT_MODE` no longer fill the log.** What they do is logged once, when the server starts. It used to come back as a warning with every imported book. (#2082, reported by @magdalar)
- **"Convert missing KEPUBs now" says what happened.** It now tells you that the conversion started, or that one is already running, and where to follow it. Before, it only said the configuration was updated, and a conversion that was already running looked like a wrong setting. (#1674)
- **Two messages after saving a settings page no longer cover each other.** With the dark classic theme, "configuration updated" and a warning were drawn on top of one another, so neither could be read. They now appear one under the other.
