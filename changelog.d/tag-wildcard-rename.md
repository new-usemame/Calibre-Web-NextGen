### Fixed

- **Adding a tag such as `to_read` no longer renames another tag.** `_` and `%` in a new tag, author, series, publisher or custom column value worked as wildcards, so `to_read` could match the existing `to-read` and rename it on every book. They are now ordinary characters.
