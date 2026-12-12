### Fixed

- **A library replaced by a sync tool is no longer overwritten with old data.**
  When Syncthing, rsync or a NAS sync app put a new `metadata.db` in place
  while the server was running, the server's leftover write-ahead log could
  replay older pages over the new library when it reconnected or restarted.
  The server now empties that log into its own copy before letting go of the
  file, on reconnect, restart and container stop.
