### Fixed

- **Restarting from the Admin page no longer loses track of a running Convert Library, EPUB Fixer or Cover & Metadata Enforcement.** The job kept running, but its page could not cancel it, and Start wiped its log. It is now picked up again after the restart. If the job did stop, its log says so.
