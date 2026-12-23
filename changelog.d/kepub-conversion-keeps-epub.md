### Fixed

- **Converting a book to KEPUB can no longer delete its EPUB.** With **Embed Metadata to Ebook File** on, which is the default, the conversion works on a temporary copy and removes it afterwards. When Calibre couldn't make that copy, because it was busy, timed out or failed, the EPUB in your library was removed instead. This could happen since v4.1.5. A book it happened to still lists EPUB, but the download fails: restore the file from a backup or upload it again.
