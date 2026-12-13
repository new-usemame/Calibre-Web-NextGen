### Fixed

- **ISBN-10 values are now detected alongside ISBN-13 when scanning a book's stored files.** The scan requires an explicit `ISBN` / `ISBN-10` label for the 10-digit form (an unlabelled 10-digit number passes the checksum about one time in eleven), validates both checksums, and reports the form as `isbn10` or `isbn13` so the editor can show which one was found. Both forms of the same book are kept as separate suggestions (#3092).
- **ISBN extraction now works on Windows servers.** The parser runs in a suspended child assigned to a Job Object that bounds committed memory, user-mode CPU time and child processes and kills the tree when the job closes. macOS and other platforms still fail closed with the existing "platform" message (#3092).
