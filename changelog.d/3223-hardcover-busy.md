### Fixed

- **Highlights are no longer lost on the way to Hardcover when it is busy.** Hardcover refuses requests when many come at once, for example after syncing a book full of highlights. CWNG now waits and tries again. Highlights that were refused earlier, or that were still waiting when the server stopped, are sent the next time you sync a highlight, with their page. (#3223, reported by @nioc)
- **Editing a note no longer shows as a failed Hardcover sync.** The change did arrive, but CWNG recorded it as an error.
