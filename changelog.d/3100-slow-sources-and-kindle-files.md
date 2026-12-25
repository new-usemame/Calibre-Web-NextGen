### Fixed

- **Searching slow book sources no longer stops after 15 seconds.** Prowlarr and
  Jackett often need longer, so a search now waits up to 50 seconds, and says so
  when that wasn't enough. Reported by @guindous (discussion #3100).
- **Send to Kindle: two more kinds of broken books are repaired.** A chapter that
  is listed but isn't in the file, which Amazon refuses with E999, is taken out of
  the reading order. Letters that would show as � because the book claims the
  wrong encoding are put right. The Kindle EPUB Fixer does this, and it is on
  unless you turned it off. Found by @sjoblom, with test files (discussion #3224).
