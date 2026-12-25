### Fixed

- **With "Automatic Metadata enforcement" off, automatically fetched details now reach the `metadata.opf` file beside the book** at the next metadata backup. That file kept the details from the import for good, so apps that read it, such as Audiobookshelf, never saw the new ones.
