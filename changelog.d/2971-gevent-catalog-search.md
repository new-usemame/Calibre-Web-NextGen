### Added

- **Paginated catalog searches can run in a background worker.** On Linux with persistent local SQLite, an opt-in gevent worker lets other API requests continue while SQLite finds matching books.
