### Fixed

- **A server stopped during its very first start now sets itself up again.** Until now it stayed broken: every later start ended with "no such table: settings", and you had to delete `app.db` by hand. The incomplete file is kept next to the new one as `app.db.unfinished-` and the time. A database with settings, shelves or added accounts is never touched.
