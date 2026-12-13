### Added

- **Send many books to a KOReader device at once.** Select books in the library
  and choose "Send to device"; everything you picked downloads at the reader's
  next sync, up to the whole library. A book's "…" menu on its card now has the
  same action, with the reader you used last on top. Requested by @magdalar,
  with support from @hestepige123 and @Gauva1n. (#2530)

### Fixed

- **A book you deleted from KOReader can be sent to it again.** CWNG kept
  saying it was already on the device.

- **"Send to device" no longer offers a Kobo that doesn't run KOReader.**
  Books sent there never arrived, because a Kobo's own software gets its books
  through Kobo sync.

- **Results of actions on selected books now show on the page.** The outcome,
  including which books failed and why, was only read out by screen readers.

- **One book that can't be downloaded no longer stops the rest in KOReader.**
  The CWNG plugin carries on with the next queued book. While no book is open,
  it also collects the whole queue in one go instead of 20 books at a time.
