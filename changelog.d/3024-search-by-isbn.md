### Changed

- **Fetch metadata finds the right book more often.** It used to search for the title alone, so "The Crusades" could bring up everyone's book but yours. It now looks up the book's ISBN first on Open Library, Google Books, Apple Books, Amazon, Hardcover, Douban, Databáze knih and the German National Library, then searches for the title with the author, and falls back to the title alone. A result for your exact edition is listed first. Change the search text and only what you type is searched, as before. Requested by @Rol3333. (#3024)
- **Open Library results describe one edition.** The publisher, ISBN and language could come from any edition or translation of the book; they now come from the one that matches your search. (#3024)
