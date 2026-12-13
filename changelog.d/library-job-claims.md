### Security

- **Convert Library and EPUB Fixer no longer start or stop from a plain link.** Start, Cancel and Schedule now use a protected request, as Cover & Metadata Enforcement already did. An old bookmarked link opens the tool's page instead.

### Fixed

- **A second Start no longer breaks the run in progress.** Convert Library, EPUB Fixer and Cover & Metadata Enforcement each run once at a time. A second Start, or a scheduled run that fires during one, is refused with a message, and the running job keeps its log and can still be cancelled.
- **Scheduled Convert Library and EPUB Fixer runs start again.** They now start, follow and cancel the job directly instead of calling an admin page over HTTP, and cancelling a scheduled task stops only the run that task started.
- **Schedule buttons work from any browser.** They posted to an endpoint that only accepts calls from the server itself.
