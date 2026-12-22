### Fixed

- **Fetching metadata from Goodreads finds books again.** Goodreads changed its
  site, so searches came back with no results and the books it did find had no
  description, tags, publisher, date or series. Those are filled in again. A
  book with an ISBN is looked up by it first. When Goodreads turns the server
  away, the search now says so instead of "No results". Goodreads is still off
  until you turn it on. Reported by @briffaantoine. (#303)
