### Fixed

- **A Kobo that downloads a book after a KOReader sync now opens at the KOReader place.** CWNG converts a KOReader position to a Kobo location only when the library has a KEPUB. If the KEPUB was made later, on the first Kobo download, the Kobo got only a percentage and opened at the start. CWNG prepares the waiting shared position for the KEPUB so the Kobo can get it as soon as CWNG confirms the complete download.
