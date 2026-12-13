### Fixed

- **KOReader’s Sync now keeps the newer reading position from your Kobo (#324).** If you read on a Kobo while a book stayed open in KOReader, Sync now could send KOReader’s old page as if you had just read it and move the Kobo back. The plugin now sends the time you actually reached a page, also when you scroll. Sync now always fetches the newest position, opening a book no longer replaces reading that has not been sent yet, and Push tells you when another device’s newer place was kept instead.
