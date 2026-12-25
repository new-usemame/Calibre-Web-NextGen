### Fixed

- **A jump from the table of contents in KOReader now reaches the Kobo and the web reader.** KOReader then names the whole chapter as its place, which CWNG couldn't look up, so the Kobo stayed on its old page until you turned a page in KOReader. (#324, thanks @xVolta)
- **The debug log says why a Kobo keeps its own page.** When CWNG doesn't recognise the copy of a book in KOReader, it now says so and names the file, instead of only "never converted". (#324, thanks @xVolta)
