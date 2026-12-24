### Changed

- **Books already waiting when the server starts are imported sooner.** The importer used to watch each one for 2.5 seconds to see whether it was still being copied. It now does that only for files that changed in the last minute (#2907).
