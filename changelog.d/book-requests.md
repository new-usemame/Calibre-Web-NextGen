### Added
- **Ask for a book without choosing a file.** Under a search on **Find books**, **Not in the list?** asks for a book by title and author. CWNG looks for it in all book sources every day and shows it under **Your requests** when one has it, or when the book came into the library another way (#3495). Thanks to @manpreetsnehra for the idea.
- **People request a book, the administrator chooses the file.** A new setting under **Admin → Book sources**, off by default: people who need approval see **Request this book** instead of a list of files. Their requests stand at the top of that page, with the number of files found, and **Choose a file** opens the search for that book. The book then goes to the person who asked (#1785). Thanks to @mrdynamo for the idea.
- **See which books of an author you don't have.** An author's page ends with **Not in your library**: press **Show missing books** and Open Library's list appears with covers, without what you already own. Request one of them, or all at once (#3495). Only the author's name is sent, and only when you press the button.

### Changed
- **An administrator's own requests no longer wait for approval.** On **Find books**, a file an administrator requests is fetched right away.

### Fixed
- **Error lines on Find books and Book sources are easier to read.** They were dark red on dark grey in some themes.
