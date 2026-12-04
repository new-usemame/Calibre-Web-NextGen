### Added

- **Large catalog searches can run in a background worker.** On local Linux libraries, an opt-in gevent worker lets other API requests continue while SQLite finds matching books.
