### Added

- **Sort authors by their name as written.** An admin setting files Jane Austen under J instead of "Austen, Jane". It applies when a book is added or edited, and that author's other books follow. A sort name you chose yourself stays. (#3062)
- **Ignore sort names in imported files.** With this setting on, new books always use your library's sorting, even if the file has its own sort title or author. (#3062)

### Fixed

- **An empty title-sorting rule works for imports too.** Clearing the rule sorted titles as written, but imported books still got "Hobbit, The". (#3062)
