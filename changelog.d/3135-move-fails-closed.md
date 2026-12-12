### Fixed

- **A book move that fails partway no longer strands the book.** If a file
  can't be moved during an edit, the whole book stays where it was. If the
  edit can't be saved after the files moved, the files move back, so the book
  still opens from where the library says it is. On Google Drive, a file that
  can't be found keeps its old name in the library.
