### Fixed

- **Google Scholar searches can no longer damage a database.** When two
  metadata or cover searches overlapped and one of them retried, Google
  Scholar's connection data could be written over a file the server had just
  opened. The usual sign was "file is not a database" and error 500 on book
  pages. Each search now uses its own connection. If your server already shows
  that error for `cwa.db`, stop it and restore that file from a backup, or
  delete the file to start again with default CWNG settings.
