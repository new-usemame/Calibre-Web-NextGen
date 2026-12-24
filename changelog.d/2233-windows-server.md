### Fixed

- **Running the server directly on Windows: folders work, and a timed-out export leaves nothing behind.** Uploads, library refresh and conversion refused every folder, including valid ones such as `C:\Books\ingest`. And when an export took too long, Calibre's worker process kept running after the export was stopped. (#2233, #2601)
