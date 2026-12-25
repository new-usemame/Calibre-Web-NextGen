### Fixed

- **Kobo metadata searches use the bookstore for the book's language.** French
  and other non-English books now match their local Kobo storefront instead of
  the US English one, with the US store kept as the fallback, and Kobo can
  answer ISBN lookups. Reported in #3342.
