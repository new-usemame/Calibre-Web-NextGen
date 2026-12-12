### Fixed

- **Editing an author's name keeps other books readable.** A shared author
  spelling still updates the catalog, while other books keep their existing
  files and folders. Reported by @kanjieater.
- **Moving a book's folder after an edit is safer.** An author or title made
  only of dots and spaces can no longer point a book's folder outside the
  library, and removing an emptied author folder never deletes a book that
  was added to it at the same moment.
