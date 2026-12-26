### Fixed

- **Kobo finds books that aren't in English.** Fetching details from Kobo always searched the US store, which leaves out other languages. New books are now looked up in the store for their own language, and a search by hand uses the language of your interface: French, German, Spanish, Italian, Dutch, Portuguese and Japanese, and the US store for the rest. Kobo can also look a book up by its ISBN. (#3342, thanks @iceyy-y, reported by @mchainey97)
