### Fixed

- **Books in folders moved into the ingest folder are discovered without a restart.** The inotify watcher scans the moved subtree using the existing ingest and file-stability checks, with NUL-delimited native events so newline-containing filenames stay intact. If processing a newline-containing path needs a retry, its source is retained and a warning explains how to retry it without creating an ambiguous queue entry.
