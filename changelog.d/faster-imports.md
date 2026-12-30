### Changed

- **Importing many books is about two and a half times faster.** The importer loaded the whole app again for every single book, and that took longer than the import. Now it loads once for a batch, and each book still gets a process of its own. In a test with 60 small EPUBs, a book took 1.5 seconds instead of 3.9. The start uses some memory until 30 seconds after the last book. Suggested by @raphaelbahat (#3425).
