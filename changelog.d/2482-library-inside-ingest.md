### Fixed

- **A library inside the ingest folder no longer fills the disk with copies.** When the two folders overlapped, every imported book was picked up again as a new one, over and over, and the library's own files were deleted along the way. Files in the library and in the processed-books backups are now left alone, and the log says which folder overlaps. (#2482)
