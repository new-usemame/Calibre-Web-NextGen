### Fixed

- **A rejected file no longer replaces an earlier one of the same name.** Files that cannot be imported are kept in `processed_books/failed`. A second, different file with the same name overwrote the first copy there; it now gets a number, and the Tasks page shows the name it was saved under. (#3177)
- **A file name without a proper extension gets a clear reason**, such as "The file name has no extension" for `Titlepdf`. The log no longer calls a rejected file "successfully processed". (#3177)
