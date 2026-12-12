### Fixed

- **A library replaced by a sync tool is no longer overwritten with old data.**
  When Syncthing, rsync or a NAS sync app put a new `metadata.db` in place
  while the server was running, the server's leftover write-ahead log could
  replay older pages over the new library. The server now empties that log into
  its own copy after each edit, and before it reconnects, restarts or stops. If
  another program is still reading the old library, it switches to the new one
  as soon as that program is done.
