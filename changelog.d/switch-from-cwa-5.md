### Fixed
- **Reviews work in a library that Calibre-Web-Automated 5.0 has opened.** Both apps used the same table name for different things, so after switching, reviews failed with an error. 5.0's own list is kept under another name.
- **Reading progress without a device ID no longer trips up apps that sync like KOReader.** The ID is now left out of the answer when there is none.
