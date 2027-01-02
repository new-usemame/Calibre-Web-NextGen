### Fixed

- **Changing a book's cover no longer unloads the book from your Kobo.** At the next sync the new cover appears, and the book keeps its download, your page and your highlights. Before, the Kobo unloaded the book and still showed the old cover.
- **Renaming or merging tags, authors, series, publishers and custom columns no longer unloads the affected books from your Kobo** either.
- **Changed titles and covers on a Kobo also show without Wi-Fi.** The Kobo now stores the new cover during the sync.
- **All of this works for libraries on a network share too** (`NETWORK_SHARE_MODE`), where every edit used to unload the book. With Kobo sync on, a small table is added to the library for it.
