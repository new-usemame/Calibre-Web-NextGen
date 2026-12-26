### Added

- **Import your highlights and notes from a Kindle.** On your account page, choose "Import highlights and notes" and then the file My Clippings.txt from the Kindle. Each highlight goes to its book and its place in the text, with the note you wrote to it, in any language the Kindle was set to. If a book isn't recognised, you can choose it yourself. The same file from KOReader or an Xteink reader works too. (#883, asked for by @iroQuai)

### Changed

- **Importing highlights stays in the new interface.** The Import button on a book's highlights no longer opens the old one. The page says where on your Kobo the file is, and afterwards lists only what actually happened. Administrators can also import from Calibre's own viewer there. (#584)

- **Writing to all accounts is part of the new interface.** Admin ▸ Email your users sends an email to everyone or to the people you tick, with a test to yourself first. Paragraphs and line breaks now arrive as you typed them, without writing HTML. (#584)

- **Uncertain Hardcover matches are part of the new interface.** Admin ▸ Tools ▸ "Check uncertain matches" shows your book beside the ones it might be. Choose one, or none of them, which you can undo. Below it are the books without a Hardcover ID. (#584)

- **The KOReader plugin downloads straight from the Devices page.** "Set up by hand" used to send you to the old interface for it. (#584)

### Fixed

- **Choosing a Hardcover match keeps the book's own ISBN.** The ISBN of the book on Hardcover replaced it, even when that was another edition.

- **Accented letters arrive intact in plain-text emails.** Every email CWNG sent left out which character set its text uses, so some mail apps showed "Ã©" instead of "é".
