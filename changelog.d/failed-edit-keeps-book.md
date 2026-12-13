### Fixed

- **A failed edit no longer leaves a book half changed.** In the classic editor, an error after the book's files had moved could make the book unreadable; the files now go back. In the new UI, a title or author edit that reported an error was saved anyway; it no longer is.
- **Moving a book keeps a different file already in the new folder.** A file left there by an interrupted move was overwritten. It now stays beside the book with "(kept)" in its name.
- **"Reconnect Calibre Database" no longer undoes a sync.** If another program was still reading the old library, reconnecting could put it back over the copy a sync tool had just delivered. CWNG now says the library is in use and waits. Books converted in the background can't overwrite a later sync either.
