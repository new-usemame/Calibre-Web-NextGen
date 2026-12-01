### Fixed

- **A Kobo that downloads a book after a KOReader sync now opens at the KOReader place.** CWNG converts a KOReader position to a Kobo location only when the library has a KEPUB. If the KEPUB was made later, on the first Kobo download, the Kobo got only a percentage and opened at the start. A finished download now converts the waiting KOReader position for the downloaded KEPUB, if it is still the shared place.
