### Fixed

- **KOReader: a sync that ends while you open a book finishes properly.** The plugin tried to refresh the file browser you had just left, and that error stopped the sync before its last step. A book sent from the website could then stay in the queue although it had arrived.
