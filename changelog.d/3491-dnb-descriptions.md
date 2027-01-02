### Fixed
- **The German National Library fills in descriptions again.** Its links to the publishers' texts have a new address, so fetched books came without one (#3491). Thanks to @fit4purpose for finding the cause.
- **The German National Library finds many more books by title.** A title with a dash, or a title together with its author, found nothing, so books without an ISBN stayed empty on import. The book itself now also comes before the study guides about it, and its title no longer ends in ": Roman" (#3491).

### Changed
- **The German National Library gives the publisher without its city**, so a book gets "FISCHER E-Books" like from every other source, not "Frankfurt am Main ; FISCHER E-Books".
