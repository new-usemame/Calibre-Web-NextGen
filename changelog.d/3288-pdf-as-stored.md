### Fixed

- **A PDF downloads exactly as it is in your library.** With **Embed Metadata to Ebook File** on, which is the default, Calibre rewrote every PDF to add its title and author. That was slow and could make the file many times larger: one 3 MB PDF arrived as 81 MB. Downloads and email now send the stored file. EPUB and the other formats still get the current metadata. (#3288)
