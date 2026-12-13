# Find an ISBN inside a book

Open **Edit metadata** and choose **Find ISBN in book files** below Identifiers. The scan reads the book’s stored EPUB, KEPUB, PDF or plain-text files and offers checksum-valid ISBN-10 and ISBN-13 candidates with nearby text, the detected form (`ISBN-10` or `ISBN-13`) and the source format. ISBN-13 candidates are recognized anywhere. An ISBN-10 must be labelled `ISBN`, `ISBN-10` or `ISBN10`; an unlabelled 10-digit number is too easy to mistake for an order number or phone number. The scan prioritizes the beginning and end of a book before the middle, within its scan limits.

Check the edition before choosing **Use ISBN**. A copyright page may list several editions or quote another book’s ISBN. Both forms of the same book are kept as separate suggestions. The detected form is shown so you can tell a 10-digit and a 13-digit suggestion apart; the chosen value is saved under the usual ISBN identifier. Choosing one replaces ISBN entries in the current form while preserving other identifiers, such as DOI or provider IDs. Choose **Save changes** to persist it. Scanning and choosing alone do not write metadata.

The scan reports formats it could not read and when it reached a limit. No result means no valid ISBN-10 or ISBN-13 was found in the scanned text; it does not prove the book has none. Image-only PDF pages require OCR and are not read by this feature. MOBI/AZW3 and Google Drive storage are not supported. An editor can still enter an identifier manually.

## Server support and limits

The bounded parser runs on Linux and Windows servers. The Windows path targets Windows 10/11 and Windows Server 2016 or later. macOS and other platforms report that extraction is unavailable and make no attempt to parse the book. The supported platforms need no extra Python package beyond the application's normal dependencies.

The parser receives only an already-validated file handle, not a path it can reopen, and runs with these limits:

- Linux: 768 MiB address space, 6 seconds of CPU time, and a 10 second wall-clock timeout in the parent.
- Windows: a Job Object limiting committed memory to 768 MiB per process and user-mode CPU time to 6 seconds, with the same 10 second parent timeout. The job also kills the process tree when it closes and leaves the parser no process slot for children. A virtual-environment launcher uses one slot and the parser uses the other, so the parser still cannot spawn a child.

The Windows Job Object is a resource boundary, not a security sandbox. It does not isolate the filesystem, registry or network. Its limits are enforced by Windows and the worker refuses to parse if it cannot verify that the expected job is active.
