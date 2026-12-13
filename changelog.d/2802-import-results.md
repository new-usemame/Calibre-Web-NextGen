### Added

- **See what happened to each imported file.** The Tasks page now lists recent uploads and files from the ingest folder: whether each one was added, why not, and, for admins, where a copy is. (#2802)

### Fixed

- **A file no longer disappears when the library already has that book.** With duplicates set to "ignore", a newer edition was dropped without a word, the log said it had been added, and the existing book got a new "date added". It is now reported as not added, a copy goes to `processed_books/not_added` while import backups are on, and the existing book is left alone. The same file can also be imported again after you change that setting. (#2802)
- **"Ignore" no longer replaces the original format of a book you already have.** With a format selected under "Retained Formats", the turned-away file could overwrite the one in the library. (#2802)
- **A file that cannot be imported is no longer deleted when no copy of it could be saved**, or when its format is not supported. (#2802)
- **Uploads no longer leave `.cwa.json` files behind in the ingest folder.** (#2802)
