### Added

- **Metadata search in the new interface shows what each source did.** After a search you see how many sources answered, and any that refused or failed stay listed with the reason and what to do about it. Admins can also set the Hardcover, Google Books and ComicVine keys right there, without opening the classic page. (#3023)

### Fixed

- **A metadata source that is down or refusing requests no longer looks like "no results".** Most sources reported a timeout, a block or a captcha as an empty answer. They now say so in both interfaces, on the edit page and in the cover picker. If a source stops answering partway through a search, the books it already found are kept. (#3025)
- **Douban finds books by titles of more than one word.** It was asked for the words with plus signs between them, which matched nothing. (#3025)
- **The cover picker says when an API key could not be saved.** It used to stay silent. (#3023)
