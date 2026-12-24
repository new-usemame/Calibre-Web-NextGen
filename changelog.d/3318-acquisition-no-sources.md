### Fixed

- **Turning on Book sources before adding a source no longer fills the log with warnings.** The background worker tried to open an encryption key that is only created with the first source, and warned every 5 seconds. The warning for other failures now names the exception type and where it was raised, without its message. (#3318)
