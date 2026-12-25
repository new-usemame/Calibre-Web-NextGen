### Added

- **CWA settings and Scheduled tasks are part of the new interface.** They are now one page, Admin ▸ Import and automation: what happens to new books, conversion, metadata providers, duplicates, Hardcover, backups and scheduled tasks. Settings that don't apply stay out of the way until you turn on what they belong to, and only what you change is saved. (#584)

### Fixed

- **Scheduled duplicate scans run when their schedule contains a comma.** A schedule such as `0 3 * * 1,3`, for Mondays and Wednesdays, was accepted but the scan never ran.
- **Weekdays in the duplicate scan schedule mean what they do in cron.** `0 3 * * 1` now runs on Monday; it used to run on Tuesday, and 0 ran on Monday instead of Sunday. If you had shifted your days to make up for it, shift them back.
- **A new schedule for duplicate scans or the clean-up of archived books applies at once.** It used to wait for a restart of the server.
- **Ignoring one format no longer ticks others on the settings page.** With only KEPUB ignored, EPUB was shown as ignored too, and saving the page then really ignored it.
- **Books waiting to be sent to an e-reader are still sent after you change the scheduled tasks.** Saving that page used to drop them until the next restart.
- **The settings page names the server's real time zone.** It always said UTC, while schedules follow the time zone the server is set to.
