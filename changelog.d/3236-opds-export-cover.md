### Fixed

- **Downloads with metadata embedding include the current library cover.** Changing a book's cover left the previous image inside OPDS and other embedded downloads, even though the catalog already showed the new one. The export now writes the updated cover into the delivered file and removes the leftover cover image from the temp directory. (#3236)
