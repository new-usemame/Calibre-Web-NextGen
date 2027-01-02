/* ============================================================================
   "What's New" — the in-app feature log the SPA renders on /whats-new.

   This is the SINGLE SOURCE for the reader-facing feature log. It is the
   humanized, deep-linked projection of CHANGELOG.md, grouped by published
   release (newest first). Keeping it as data — not hand-written JSX per
   release — is what makes it AI-iterable: the `whats-new-populate` skill
   (~/.claude/skills/whats-new-populate/) prepends a new WHATS_NEW[0] block on
   every public release, one WhatsNewItem per user-facing change.

   COPY STANDARD (see notes/WHATS-NEW-FEATURE-DESIGN.md — obey it on every add):
     - Lead with the reader benefit, not the mechanism.
     - Name the problem it solves in plain words, then how to use it.
     - 1–3 sentences. If it needs more, it's two items.
     - No AI tells, no marketing fluff, no exclamation storms. Smart-reader
       register: warm, precise, concise. English-authored (chrome is localized,
       entries are not — the page says so).
     - Credit no contributors here (that's release notes / outreach).

   DEEP LINKS: `link.to` is an in-app SPA path (resolved under the /app router
   base by wouter). It MUST be a route that exists in App.tsx. Omit `link`
   entirely when no navigable surface fits (a per-book screen with no universal
   entry point, a logged-out page, or a pure backend fix) — never fake one.
   ============================================================================ */

export type WhatsNewCategory =
  | 'Reading'
  | 'Library'
  | 'Sync'
  | 'Account'
  | 'Admin'
  | 'Under the hood';

export interface WhatsNewItem {
  /** Human, benefit-led headline ("Find something to read tonight"). */
  title: string;
  /** 1–3 sentences: what it is + why it exists (the problem) + how to use it. */
  body: string;
  category: WhatsNewCategory;
  /** In-app deep link. `to` is an App.tsx route path; omit if none fits. */
  link?: { to: string; label: string };
}

export interface WhatsNewRelease {
  /** Release tag, e.g. "v4.1.5". */
  version: string;
  /** ISO date of the release (YYYY-MM-DD); rendered humanized. */
  date: string;
  /** Optional one-line framing for the release as a whole (rare — a launch or a
   *  corrective release). Kept short; most releases don't need it. */
  summary?: string;
  /** Newest-first is enforced by array order; items in reader-priority order. */
  items: WhatsNewItem[];
}

/** Newest release first. The `whats-new-populate` skill prepends here. */
export const WHATS_NEW: WhatsNewRelease[] = [
  {
    version: 'v4.1.136',
    date: '2027-01-02',
    items: [
      {
        title: 'Show every cover at the same size',
        body: 'A new choice under View settings stretches covers of other shapes to fill their frame, so the rows look even. It belongs to your account, and your files stay as they are. Thanks to @rpgdev for the idea.',
        category: 'Account',
      },
      {
        title: 'A new upload on an indexer reaches a requested book within about an hour',
        body: ', instead of at the next daily search. This works with Newznab and Torznab indexers.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.135',
    date: '2027-01-02',
    items: [
      {
        title: 'Ask for a book without choosing a file',
        body: 'Under a search on Find books, Not in the list? asks for a book by title and author. CWNG looks for it in all book sources every day and shows it under Your requests when one has it, or when the book came into the library another way. Thanks to @manpreetsnehra for the idea.',
        category: 'Library',
      },
      {
        title: 'People request a book, the administrator chooses the file',
        body: 'A new setting under Admin → Book sources, off by default: people who need approval see Request this book instead of a list of files. Their requests stand at the top of that page, with the number of files found, and Choose a file opens the search for that book. The book then goes to the person who asked. Thanks to @mrdynamo for the idea.',
        category: 'Admin',
      },
      {
        title: 'See which books of an author you don\'t have',
        body: 'An author\'s page ends with Not in your library: press Show missing books and Open Library\'s list appears with covers, without what you already own. Request one of them, or all at once. Only the author\'s name is sent, and only when you press the button.',
        category: 'Library',
      },
      {
        title: 'An administrator\'s own requests no longer wait for approval',
        body: 'On Find books, a file an administrator requests is fetched right away.',
        category: 'Library',
      },
      {
        title: 'Error lines on Find books and Book sources are easier to read',
        body: 'They were dark red on dark grey in some themes.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.134',
    date: '2027-01-02',
    items: [
      {
        title: 'Deleting a highlight tells you where it stays',
        body: 'The question names the e-reader that keeps it, or says that the e-readers sharing your highlights delete it too. It always told you to delete it on the e-reader yourself, also when you didn\'t have to. Thanks to @nioc for pointing it out.',
        category: 'Reading',
      },
      {
        title: 'The German National Library fills in descriptions again',
        body: 'Its links to the publishers\' texts have a new address, so fetched books came without one. Thanks to @fit4purpose for finding the cause.',
        category: 'Library',
      },
      {
        title: 'The German National Library finds many more books by title',
        body: 'A title with a dash, or a title together with its author, found nothing, so books without an ISBN stayed empty on import. The book itself now also comes before the study guides about it, and its title no longer ends in ": Roman".',
        category: 'Library',
      },
      {
        title: 'The German National Library gives the publisher without its city',
        body: ', so a book gets "FISCHER E-Books" like from every other source, not "Frankfurt am Main ; FISCHER E-Books".',
        category: 'Library',
      },
      {
        title: 'CrossPoint and CrossInk readers show highlights from your other devices',
        body: 'Tick Share my highlights under Account → Devices for the reader and for the device the highlight was made on (web reader, Kobo or KOReader). They arrive with the reader\'s next clipping sync, and deleting one removes it on both sides. The reader has to send the custom header X-CWNG-Device-ID, and its book has to be the one from your library. Thanks to @iroQuai for asking and testing.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.133',
    date: '2027-01-02',
    items: [
      {
        title: 'Choose what stands under the title on a Kobo',
        body: 'Under Admin → Basic settings → Kobo, pick one of your custom columns and the words around it, so a book shows "320 pages", for example. Books already on the Kobo get it at their next sync and stay downloaded.',
        category: 'Admin',
      },
      {
        title: 'Switching from Calibre-Web-Automated 5 brings your highlights along',
        body: ', with notes, bookmarks, ratings, reviews and the sync passwords of your KOReader devices. It happens by itself at the first start. Nothing of the old data is changed, so you can go back, and if you return here later, what you added there comes along too.',
        category: 'Sync',
      },
      {
        title: 'Coming back after trying Calibre-Web-Automated no longer stops the server from starting',
        body: 'If you had highlights here, tried the other one on the same data and switched back, the log said "manual investigation required" and nothing came up. Now it starts, with your highlights and reviews in place. A server stuck like that mends itself with this update.',
        category: 'Admin',
      },
      {
        title: 'Quick edits to many books all reach the book files',
        body: 'Some of them used to wait, without an error, until you saved another book (#3500, and probably #1375). Thanks to @comnam90 for finding the cause.',
        category: 'Library',
      },
      {
        title: 'Your own rating shows in the library',
        body: 'Books you have rated carry your stars beside the library rating, on cards, in list rows and as a column in the table.',
        category: 'Library',
      },
      {
        title: 'Choose what stands on a book card',
        body: 'View settings can now also show or hide the series, the library rating and your own rating. The choice belongs to your account.',
        category: 'Account',
      },
      {
        title: 'Comics with chapter folders keep their page order when they are converted',
        body: 'When pages lie in folders of different depth, such as a cover beside the chapter folders, they used to be mixed up by file name. This works for CBZ, CBR and CB7.',
        category: 'Library',
      },
      {
        title: 'A converted comic gets its first page as its cover',
        body: 'instead of a made-up one.',
        category: 'Library',
      },
      {
        title: 'Books with many authors get their metadata and cover written into their files',
        body: 'The export gave up on file names that were too long. Save an affected book once more to bring its file up to date. Reported by @comnam90, fixed by @lurui1997.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.132',
    date: '2027-01-01',
    items: [
      {
        title: 'Back up your configuration from the new UI',
        body: 'Admin → Backups makes a zip of the databases (app.db, cwa.db, metadata.db) and the small settings files beside them, lists every backup with Download and Delete, and leaves the books out. A passphrase is optional: with one, the encryption keys (including the one for Book sources), Google files and Calibre plugins are included, locked with it; without one they are left out.',
        category: 'Admin',
      },
      {
        title: 'Fetch metadata remembers which fields you want',
        body: 'Untick everything except the description once, and every result in this browser opens that way. "Select all" ticks or unticks them all.',
        category: 'Library',
      },
      {
        title: 'Books in a folder you copy into the ingest folder are no longer left lying there',
        body: 'Small folders were often complete before anything looked inside, and their books waited for the next restart. Now every new folder gets a second look after a minute.',
        category: 'Library',
      },
      {
        title: 'Books in a folder you move into the ingest folder are imported right away',
        body: 'Before, they waited there until the next restart.',
        category: 'Library',
      },
      {
        title: 'Books rated 3 stars or more get their new title, author and cover in the KEPUB too',
        body: 'The rating stopped the whole update of the file, and books with fewer stars got double the stars in it. A book that was skipped is brought up to date the next time you save a change to it. Files that can\'t be updated now show as failed in the history.',
        category: 'Library',
      },
      {
        title: 'Changing a book\'s cover no longer unloads the book from your Kobo',
        body: 'At the next sync the new cover appears, and the book keeps its download, your page and your highlights. Before, the Kobo unloaded the book and still showed the old cover.',
        category: 'Sync',
      },
      {
        title: 'Renaming or merging tags, authors, series, publishers and custom columns no longer unloads the affected books from your Kobo',
        body: 'either.',
        category: 'Sync',
      },
      {
        title: 'Changed titles and covers on a Kobo also show without Wi-Fi',
        body: 'The Kobo now stores the new cover during the sync.',
        category: 'Sync',
      },
      {
        title: 'All of this works for libraries on a network share too',
        body: '(NETWORK_SHARE_MODE), where every edit used to unload the book. With Kobo sync on, a small table is added to the library for it.',
        category: 'Sync',
      },
      {
        title: 'Publisher clean-up rules also run on new books and fetched metadata',
        body: 'A book that arrives with "Penguin Books Ltd" gets the name your rule gives it, whether it is imported, fetched, picked in the editor or read from the file again. Publishers have their own "New books and fetched metadata" choice in Metadata clean-up. It is on for everyone who has publisher rules, and "Do nothing" switches it off.',
        category: 'Library',
      },
      {
        title: 'Publishers in Metadata clean-up, and rename on the Publishers page',
        body: 'Publishers get their own tab in Metadata clean-up: a rule renames a publisher or drops it (one name or none, since a book has one publisher), with the same preview, apply and undo as tags. The Publishers page can now rename a publisher, and merge it into an existing one on a name clash, for every book at once. There is no delete there, since that would leave books with no publisher. Admins get the same "Also add a rule in Metadata clean-up" box as on the Tags page, and every edit there is listed in the clean-up page\'s History with Undo.',
        category: 'Admin',
      },
      {
        title: 'Undo in Metadata clean-up is much faster on large changes',
        body: 'Undoing a rename that touched about 5,000 books took four minutes and now takes under half a minute. Applying the clean-up rules is faster in the same way.',
        category: 'Library',
      },
      {
        title: 'Renaming a tag to one that exists with an accent offers the merge',
        body: 'Renaming to "Éditions" when "Éditions" was already there was refused without a way to merge the two.',
        category: 'Library',
      },
      {
        title: '"Reload metadata from disk" finds the series of EPUB 3 books',
        body: 'Calibre and other editors write it differently in EPUB 3, and the series and its number were left as they were in the library.',
        category: 'Library',
      },
      {
        title: 'Renaming, merging or deleting a tag or publisher is quicker when many books have it',
        body: 'The books were read back one by one afterwards. They are now read a hundred at a time.',
        category: 'Library',
      },
      {
        title: 'Reviews work in a library that Calibre-Web-Automated 5.0 has opened',
        body: 'Both apps used the same table name for different things, so after switching, reviews failed with an error. 5.0\'s own list is kept under another name.',
        category: 'Library',
      },
      {
        title: 'Reading progress without a device ID no longer trips up apps that sync like KOReader',
        body: 'The ID is now left out of the answer when there is none.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.131',
    date: '2026-12-31',
    items: [
      {
        title: 'Bookmarks from readers with CrossPoint-based firmware open in the web reader',
        body: 'They also travel between your readers. Removing one here removes it from them at their next sync.',
        category: 'Sync',
      },
      {
        title: 'Your year in books shows the time you read on CrossPoint, beside Kobo\'s',
        body: 'Resetting the reader doesn\'t lose what it sent before. CrossInk 2.1.0 now lets you turn on Clippings too.',
        category: 'Sync',
        link: { to: '/my-year', label: 'Your year in books' },
      },
    ],
  },
  {
    version: 'v4.1.130',
    date: '2026-12-31',
    items: [
      {
        title: 'The new UI shows library ratings on book cards, in list rows and in the table',
        body: 'You can hide the stars in your account settings.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Find books shows Shelfmark\'s books first, with covers, and then the files of the one you choose',
        body: 'You can still search the files directly, and that happens by itself when Shelfmark finds no books.',
        category: 'Library',
        link: { to: '/find-books', label: 'Open Find books' },
      },
      {
        title: 'Admins can change “Share my place” for one device or all of a person’s devices from Admin → Devices',
        body: 'Existing choices stay the same until someone changes them. Devices that always share are marked and skipped.',
        category: 'Admin',
        link: { to: '/admin/devices', label: 'Open device administration' },
      },
      {
        title: 'Book sources can come from a config file',
        body: 'Name it in BOOK_SOURCES_FILE, and the sources, their keys and the switch are set up at every start, also on a new or restored server.',
        category: 'Admin',
        link: { to: '/admin/acquisition', label: 'Open Book sources' },
      },
      {
        title: 'You can set notification addresses for each account in a configuration file',
        body: 'The server waits for accounts that have yet to sign in. Readers can send a test from their account page.',
        category: 'Account',
      },
      {
        title: 'You can now list newly added books first on OPDS shelves',
        body: 'Turn this on in your account settings so KOReader finds new books when it syncs. Shelves keep their usual order by default.',
        category: 'Account',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'Admins can stretch new covers to 2:3 and set a minimum width for covers fetched with metadata',
        body: 'Import tries the next provider if a cover is too small. The width limit never applies to uploads or covers chosen in the picker.',
        category: 'Admin',
        link: { to: '/admin/server', label: 'Open Admin' },
      },
      {
        title: 'A book\'s highlights page scrolls as one page',
        body: 'On a phone, a swipe that began on a highlight moved only the list inside the page.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.129',
    date: '2026-12-31',
    items: [
      {
        title: 'Books that Shelfmark finds through Prowlarr now show in Find books',
        body: 'Until now CWNG threw these results away, so the page stayed empty. Reported by @manpreetsnehra.',
        category: 'Library',
        link: { to: '/find-books', label: 'Open Find books' },
      },
    ],
  },
  {
    version: 'v4.1.128',
    date: '2026-12-31',
    items: [
      {
        title: 'An e-reader you removed works again after you pair it again',
        body: 'It stayed switched off, so every KOReader sync was refused although pairing said it worked. It also keeps the name you gave it.',
        category: 'Sync',
      },
      {
        title: '"Sync now" in KOReader works with a slow server',
        body: 'When you tap Sync now, Push or Pull, the plugin waits up to 30 seconds for an answer, not 5. Syncs that happen by themselves stay short, so page turns and sleep are never held up.',
        category: 'Sync',
      },
      {
        title: 'Books downloaded in KOReader say what your library says',
        body: 'Title, authors, series, tags and cover you changed in CWNG are now in the file the KOReader plugin downloads and in books you send to it, as they already were over OPDS. Reading places and highlights stay where they are.',
        category: 'Sync',
      },
      {
        title: 'Choose your date and time region',
        body: 'Account in the new UI has a "Date and time region" setting, for browsers left on US English or anyone who wants another region\'s order and clock. It starts on Automatic, which keeps following your browser (#3462, by @sgreadly).',
        category: 'Account',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'Move or hide Highlights and Find books in the sidebar',
        body: 'Under Customize navigation they can be dragged and hidden like the rest. Table view, Duplicates, Tasks and About now stand apart below a line.',
        category: 'Reading',
      },
      {
        title: 'Delete a single highlight on a book\'s own page',
        body: 'Every highlight has the same two icons there as on the Highlights page: open it in the book, or delete it.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.127',
    date: '2026-12-31',
    items: [
      {
        title: 'Let every new reader request books',
        body: 'The book source permissions can be part of the defaults for new accounts, also for those made at their first OAuth sign-in. Both stay off until you tick them, or list acquisition and acquisition_auto_approve in GENERIC_OAUTH_DEFAULT_ROLE.',
        category: 'Admin',
        link: { to: '/admin/library', label: 'Open Admin' },
      },
      {
        title: 'A slow Shelfmark source no longer holds up the others',
        body: 'Each source is searched on its own, and its books appear as soon as it answers. Find books names the ones that are still searching, for up to five minutes instead of 50 seconds, and the ones that gave no answer.',
        category: 'Library',
        link: { to: '/find-books', label: 'Open Find books' },
      },
    ],
  },
  {
    version: 'v4.1.126',
    date: '2026-12-30',
    items: [
      {
        title: 'KOReader: covers that line up',
        body: 'Covers come in all shapes, so the rows on your e-reader could look uneven. The library screen in KOReader can now show every cover at the same size. Turn it on in the CWNG menu, under Advanced. Your files stay as they are.',
        category: 'Reading',
      },
      {
        title: 'KOReader bookmarks in a PDF',
        body: 'A page you bookmarked in a PDF looked like a highlight. It now shows as a bookmark. The ones you already have change the next time that book syncs.',
        category: 'Reading',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
    ],
  },
  {
    version: 'v4.1.125',
    date: '2026-12-30',
    items: [
      {
        title: 'Dates the way you write them',
        body: 'In English, dates were often shown the American way: Dec 5, 2026. They now follow the region your browser is set to, so most of the world sees 5 Dec 2026, and every page writes them the same way. There is nothing to set.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.124',
    date: '2026-12-30',
    items: [
      {
        title: 'Bookmarks from KOReader look like bookmarks too',
        body: 'A page you bookmarked in KOReader showed up as a highlight that said "in Chapter 6". It now has the bookmark icon, with the chapter under it. The ones you already have change too.',
        category: 'Reading',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
      {
        title: 'New books show their own cover',
        body: 'Under "New by authors in your library", a book could show the cover of a translation. It now shows the cover that goes with the title.',
        category: 'Library',
        link: { to: '/find-books', label: 'Find books' },
      },
    ],
  },
  {
    version: 'v4.1.123',
    date: '2026-12-30',
    items: [
      {
        title: 'Hear from your library when something happens',
        body: 'Get a message on your phone through ntfy, in Discord, or in a program of your own when you start, finish or rate a book, or when a book you asked for arrives. Admins can also hear about new books, failed imports and waiting requests. Readers can set it up once an admin allows it in the server settings.',
        category: 'Account',
        link: { to: '/account/notifications', label: 'Set up notifications' },
      },
      {
        title: 'New books by authors you already have',
        body: 'Find books can now show what is new by the authors in your library. Press a book to look for it in your book sources. An admin turns it on at the top of that page. It is off at first, because it sends the names of your authors to openlibrary.org once a week.',
        category: 'Library',
        link: { to: '/find-books', label: 'Find books' },
      },
      {
        title: 'Marking a book keeps your place',
        body: 'After you marked a book as read, rated it or made it a favorite, the library jumped back to the top. Now only that book changes and you stay where you were.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Smart shelf rules suggest names',
        body: 'Start typing an author, series, publisher or tag in a rule and pick it from your own library. Author rules also match names written with a comma, such as "Sanderson, Brandon".',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Page bookmarks look like bookmarks',
        body: 'A page you bookmarked on a Kobo showed up among your highlights as an empty one. It now has a bookmark icon and says so, also in the Markdown download.',
        category: 'Reading',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
      {
        title: 'You can see that you asked for a book',
        body: 'After you request a book on Find books, it says "Requested" and takes you to your list of requests.',
        category: 'Library',
        link: { to: '/find-books', label: 'Find books' },
      },
      {
        title: 'Edits reach book files on network shares',
        body: 'On a share where some files belong to another user, a changed title or cover was saved in the library but not in the book file. Now it is written to both.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.121',
    date: '2026-12-30',
    items: [
      {
        title: 'Adding many books at once is faster',
        body: 'The importer now starts once for a whole batch instead of once per book. In our test, 60 small EPUBs took under two minutes instead of four and a half.',
        category: 'Library',
      },
      {
        title: 'Clearer reason when a cover can’t be saved',
        body: 'If your server can’t fetch a cover because a DNS filter or your network sends it to a local address, the message now names the site, and the log shows the address it found.',
        category: 'Library',
      },
      {
        title: 'Simplified Chinese is complete',
        body: 'Almost a thousand texts that still showed in English are translated, thanks to @systemannounce.',
        category: 'Account',
      },
    ],
  },
  {
    version: 'v4.1.120',
    date: '2026-12-29',
    items: [
      {
        title: 'Shelfmark in Find books',
        body: 'Add your Shelfmark under Book sources and its results show up in Find books. Pick one, and Shelfmark downloads it and it lands in your library. Find books also tells you when someone else here has already asked for the same book.',
        category: 'Library',
        link: { to: '/admin/acquisition', label: 'Open Book sources' },
      },
    ],
  },
  {
    version: 'v4.1.119',
    date: '2026-12-29',
    items: [
      {
        title: 'Your library on e-readers without a touch screen',
        body: 'On a Kindle with buttons, the library in KOReader showed your books but the tabs, menu and search were out of reach. Go up from the first row to get to them; the Menu and Home keys work too. Update the plugin on the e-reader to get it.',
        category: 'Sync',
      },
      {
        title: 'Highlights from your own library only',
        body: 'If you keep your own library, the Highlights page also listed books that aren’t in it and wouldn’t open. They are left out now, and a line at the end shows them if you want to read or delete those highlights.',
        category: 'Library',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
    ],
  },
  {
    version: 'v4.1.118',
    date: '2026-12-29',
    items: [
      {
        title: 'Clear out highlights you no longer want',
        body: 'Every highlight on the Highlights page has a delete button now. To remove many, press Select and pick them one by one or a whole book at a time. One made on an e-reader can stay on that e-reader until you delete it there too.',
        category: 'Library',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
      {
        title: 'Let only your proxy sign people in',
        body: 'If a reverse proxy signs people in to your library, you can now turn off the password form. The setting is with the header login under Authentication & security, and it only switches on when your proxy signs you in as an admin, so a typo can’t lock you out. If the proxy breaks later, starting the server with CWNG_ALLOW_PASSWORD_SIGN_IN=1 brings the form back.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
    ],
  },
  {
    version: 'v4.1.117',
    date: '2026-12-29',
    items: [
      {
        title: 'See which books you marked up',
        body: 'The Highlights page can show covers now, each with the number of highlights in that book. Tap one to read them. Choose the view at the top right.',
        category: 'Reading',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
      {
        title: 'Large libraries start faster',
        body: 'Every restart and update first went over the owner of every file in the library, which could take minutes. Now the app starts while that is checked, and only wrong ones are changed.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.116',
    date: '2026-12-29',
    items: [
      {
        title: 'All your highlights on one page',
        body: 'Highlights and notes were only listed per book. Now one page shows them from every book, and you can search them and open each one where it is in the book. It is in the sidebar once you have a highlight.',
        category: 'Reading',
        link: { to: '/highlights', label: 'Open Highlights' },
      },
      {
        title: 'Free books in one press',
        body: 'Setting up a book source took many steps. Now an administrator can add Project Gutenberg in one press, and any other source is tested and switched on when you save it. Find books shows covers too.',
        category: 'Admin',
        link: { to: '/admin/acquisition', label: 'Open Book sources' },
      },
      {
        title: 'Author names open the author',
        body: 'Under a cover, only the series was a link. Now the author is one too. In the Global Library it lists every book of theirs on the server, so you can add the ones you miss.',
        category: 'Library',
      },
      {
        title: 'Number a whole series at once',
        body: 'The books of a series had to be numbered one by one. Select them, choose Edit metadata, and drag them into order. A single book you add to a series now gets the next number by itself.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.115',
    date: '2026-12-29',
    items: [
      {
        title: 'Books you change here are updated in KOReader',
        body: 'KOReader kept the old title and cover of a book you had already downloaded. The next library sync now replaces it, and your place, highlights and notes stay. Update the KOReader plugin to 4.1.115 first.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.114',
    date: '2026-12-29',
    items: [
      {
        title: 'Book details from the French national library',
        body: 'French books, comics and manga often came back without details. The Bibliothèque nationale de France now fills in the summary, series, page count and often the cover. Switch it on under Fetch metadata from web when you edit a book.',
        category: 'Library',
      },
      {
        title: 'Your devices open from your Account page',
        body: 'Pick a device under Devices and browsers to see its page. The list also shows when each one was last seen.',
        category: 'Account',
      },
      {
        title: 'Report a problem with a detailed log',
        body: 'Start reproduce mode under Tools, repeat the problem and download the support pack. The detailed log stops by itself after 15 minutes.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.113',
    date: '2026-12-28',
    items: [
      {
        title: 'Safer sign-in behind a proxy or single sign-on',
        body: 'If a proxy or an identity provider signs people in here, e-reader addresses now ask for a password, and an administrator has to link their account before using it that way. Other servers notice nothing.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.112',
    date: '2026-12-28',
    items: [
      {
        title: 'Import a whole series from one ZIP file',
        body: 'The import folder can now open ZIP, RAR and 7Z files and add every book inside by itself. It is off until you switch it on under New books.',
        category: 'Admin',
        link: { to: '/admin/automation', label: 'Import and automation' },
      },
      {
        title: 'Know what a library tool does before it starts',
        body: 'Converting, repairing or updating the files of the whole library now asks first, and says which files change and whether a copy is kept.',
        category: 'Admin',
        link: { to: '/admin/tools', label: 'Open Admin' },
      },
      {
        title: 'Let the file name say what the book is',
        body: 'PDFs often carry a wrong title, and then the metadata search finds the wrong book. You can now choose formats whose title, author and ISBN come from the file name instead. Look under New books.',
        category: 'Admin',
        link: { to: '/admin/automation', label: 'Import and automation' },
      },
    ],
  },
  {
    version: 'v4.1.111',
    date: '2026-12-28',
    items: [
      {
        title: 'Open a highlight where it stands in the book',
        body: 'Each highlight in your lists now has "Open in book". It takes you to that passage in the web reader, and your own reading place stays where it was.',
        category: 'Reading',
        link: { to: '/account/devices', label: 'See your devices' },
      },
      {
        title: 'Highlights from your e-readers find their place again',
        body: 'If you replaced a book\'s file, highlights from KOReader or a Kindle could be missing from the page. The web reader now looks for the words themselves. Tap a highlight to see which device it came from.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.110',
    date: '2026-12-28',
    items: [
      {
        title: 'See what you are reading on each device',
        body: 'Devices and browsers now shows the book you are in on every e-reader, with its cover and how far you are. Open a device to read on from its spot, choose what it shares and keeps, and see its highlights and books.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'See your devices' },
      },
      {
        title: 'Keep your page when a book file changes',
        body: "If a book's file is replaced with another copy, the web reader now opens about as far in as you were. It used to go back to the start of a chapter when the exact spot was gone.",
        category: 'Reading',
      },
      {
        title: 'Look something up, then read on in peace',
        body: 'After a jump, "Back to where you were" now hides with the reader\'s bar instead of covering the last line. Tap the middle of the page to bring both back.',
        category: 'Reading',
      },
      {
        title: 'Support packs leave out more',
        body: 'A database error in the log could show what was being saved, such as a shelf name. The support pack you share now leaves those values out.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.109',
    date: '2026-12-27',
    items: [
      {
        title: 'Series labels in a straight line',
        body: "In KOReader, the series name now sits at the same height on every cover in your CWNG library. It used to be higher on books you hadn't downloaded. Update the plugin on your e-reader to get this.",
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.108',
    date: '2026-12-27',
    items: [
      {
        title: 'See how long each chapter is',
        body: "The contents in the web reader now say how far into the book every chapter begins, so you can tell whether there's time for one more.",
        category: 'Reading',
      },
      {
        title: 'Your highlights, chapter by chapter',
        body: 'The highlights panel in the web reader follows the order of the book, under the name of each chapter. Tap the pencil beside one to edit it.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.107',
    date: '2026-12-27',
    items: [
      {
        title: 'Reading status in one tap',
        body: "A book's page shows its reading status as one small pill under the title. Tap it to pick another status; it no longer pushes the description down.",
        category: 'Library',
      },
      {
        title: 'Books in rare languages keep their language',
        body: 'A language missing from our list showed as "Unknown", and editing the book could remove it. It now shows its name and stays when you change something else.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.106',
    date: '2026-12-27',
    items: [
      {
        title: 'Read long highlights to the end',
        body: "A book's highlights page now shows every highlight and note in full. Long ones used to be cut off after a line or two.",
        category: 'Reading',
      },
      {
        title: 'KOReader in five more languages',
        body: 'The CWNG plugin for KOReader now speaks Dutch, French, German, Italian and Spanish. If you use ZenOS, the series labels are back on their own covers too.',
        category: 'Sync',
      },
      {
        title: "Your server's name on your year in books",
        body: "The picture you can share now carries your own server's title at the foot.",
        category: 'Library',
        link: { to: '/my-year', label: 'Your year in books' },
      },
    ],
  },
  {
    version: 'v4.1.105',
    date: '2026-12-27',
    items: [
      {
        title: 'Drag your way through a book',
        body: 'The line under the page now has a handle. Drag it to leaf through the whole book: you see the chapter you would land in, and one tap brings you back to where you were.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.104',
    date: '2026-12-27',
    items: [
      {
        title: 'Links to a book survive signing in',
        body: 'Follow a link to a book while signed out, sign in, and you are at that book. You used to end up in the library and had to look for it.',
        category: 'Account',
      },
      {
        title: 'The page reaches the edges of your iPhone',
        body: 'Safari used to keep dark blue bars around a light, sepia or black page. They now take the colour of the page you read.',
        category: 'Reading',
      },
      {
        title: 'A smaller menu when you highlight',
        body: 'On a phone, the colours, Add note, Look up and Copy now sit in one row, so more of the text stays in view.',
        category: 'Reading',
      },
      {
        title: 'Your descriptions stay',
        body: 'Reloading metadata from disk no longer empties a book’s description when the file has none of its own.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.103',
    date: '2026-12-27',
    items: [
      {
        title: 'The reader wears one set of colours',
        body: 'Contents, search and Reading appearance now match the page you read, light or dark. On a computer the page stays in full light while you change its look.',
        category: 'Reading',
      },
      {
        title: 'See where you are in the contents',
        body: 'Open the contents of a book and the chapter you are reading is marked, with the list already at the right spot.',
        category: 'Reading',
      },
      {
        title: 'Books in a better letter',
        body: 'A book that sets its own font now keeps it, and one that names none is set in Literata. If you chose a font under Reading appearance, nothing changes.',
        category: 'Reading',
      },
      {
        title: 'Coloured text on dark pages',
        body: 'Titles and notes a book prints in dark blue or black no longer disappear on the dark and black pages.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.102',
    date: '2026-12-27',
    items: [
      {
        title: 'Four more fonts to read in',
        body: 'Bitter and EB Garamond look like a printed book, Atkinson Hyperlegible Next has letters that are easy to tell apart, and OpenDyslexic is there for readers who prefer it. Choose one under Reading appearance while a book is open.',
        category: 'Reading',
      },
      {
        title: 'Two pages on a wide screen',
        body: 'On a computer, a book now opens like a book: two pages next to each other. Prefer one? Choose One column under Reading appearance. If you had already chosen, nothing changes.',
        category: 'Reading',
      },
      {
        title: 'Nothing but the page',
        body: 'On a computer, the bar above the book leaves when you turn a page, as it already did on a phone. Move the mouse to the top of the window and it is back.',
        category: 'Reading',
      },
      {
        title: "Put a book in someone's library from its page",
        body: 'When you look at a book and know who would like it, open the menu with more actions and choose "Add to a user\'s library". For administrators, on servers where people have their own library.',
        category: 'Admin',
      },
      {
        title: 'Texts that had turned English again',
        body: 'In the last version, some texts were in English whatever language you use, such as those for a Kindle on the cable. They are translated again.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.101',
    date: '2026-12-26',
    items: [
      {
        title: 'Continue reading',
        body: 'A book you have begun in the browser shows how far you are, on its cover and on its page.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Back to where you were',
        body: 'Open a search result, a chapter or a link in the web reader, and one tap returns you to the page you left. The word you searched for is marked.',
        category: 'Reading',
      },
      {
        title: 'Scroll through a book',
        body: 'In the web reader, open Reading appearance and choose Scroll under "Moving through the book". The chapters follow each other, and your place, highlights and reading aloud work as before.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Tidier text on a small screen',
        body: 'Long words are split at the end of a line, and you choose how the text lines up: as in the book, left, or justified.',
        category: 'Reading',
      },
      {
        title: 'Highlighting on an iPhone shows what you picked',
        body: 'Hold a word and it is marked right away. Highlights also stay on their words when the font takes a moment to load.',
        category: 'Reading',
      },
      {
        title: 'Series and volume in KOReader',
        body: 'With the CWNGsync plugin, covers in the library say which book of a series they are, such as "Dune #2".',
        category: 'Sync',
      },
      {
        title: 'Marking several books asks first',
        body: 'Mark read and Mark unread on more than one selected book now ask, since the opposite button cannot bring back which ones were read.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.100',
    date: '2026-12-26',
    items: [
      {
        title: 'On an iPhone, the page keeps its size',
        body: 'Tapping a field, already when signing in, made Safari zoom in and stay there, with the edges of every page cut off. That is gone.',
        category: 'Under the hood',
      },
      {
        title: 'Reading aloud shows where it is, on iPhone and iPad too',
        body: 'Safari left earlier sentences marked and marked only part of the current one. Now it is always the one sentence being read.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
    ],
  },
  {
    version: 'v4.1.99',
    date: '2026-12-26',
    items: [
      {
        title: 'Your highlights, one tap away',
        body: 'When a book has highlights, its page shows a square with their number beside the other buttons. It opens all of them, with your notes. Before, they were only in the menu.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Change one permission for everyone',
        body: 'On the page with your accounts, “By permission” shows who may download, upload or edit, and gives it to everyone or takes it away at once. With many accounts there is a search too.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Move your library without surprises',
        body: 'Admin ▸ Library location says what is in a folder before you switch to it: your own library in a new place, or another one. Another library would delete the places, highlights and ratings your readers stored, so it now asks first.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Smaller pictures for more small e-readers',
        body: 'Readers running CrossInk, InkPoint X, CrossMux, CrossPlay or Witch(hunt) Reader now get picture books sized for their screen from the OPDS catalog, as CrossPoint readers already did. They download faster, and pictures that were missing appear.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.98',
    date: '2026-12-26',
    items: [
      {
        title: 'Let the web reader read to you',
        body: 'Press the headphones in the reader, or “Read aloud” under Reading appearance on a phone. It uses the voices of your own device, marks the sentence it is on and turns the page as it goes. You can change the voice and the speed, and have it stop after 15, 30 or 60 minutes.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Read on the train, or while your server is off',
        body: 'Choose “Keep on this device” under Files on a book’s page, and the web reader opens that book without a connection. It remembers your place and sends it to your account afterwards. It works for EPUB books, and your library needs an https address.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your year in books',
        body: 'Every book you finished this year, month by month. “Make a picture to share” turns the covers into one picture for your friends. If a date is wrong, tap it to change it. Only you can see the page.',
        category: 'Reading',
        link: { to: '/my-year', label: 'Your year in books' },
      },
      {
        title: 'Bring your highlights over from a Kindle',
        body: 'Choose the file My Clippings.txt from your Kindle, and every highlight and note goes to its book and its place in the text. Highlights from a Kobo can be imported there as well.',
        category: 'Reading',
        link: { to: '/import-highlights', label: 'Import highlights and notes' },
      },
      {
        title: 'Look up a word without leaving the page',
        body: 'Select a word in the web reader and choose “Look up” to see what it means. The meanings come from Wiktionary, in English, and it knows that “went” belongs to “go”.',
        category: 'Reading',
      },
      {
        title: 'Bookmarks in the web reader',
        body: 'Mark as many pages as you like with the bookmark button. They are listed under Contents ▸ Bookmarks, with the chapter and the first words. Looking one up doesn’t lose your place in the book.',
        category: 'Reading',
      },
      {
        title: 'Books reopen on the page you left',
        body: 'In some books, such as those from Project Gutenberg, the web reader opened one page too early every time. Search results and highlights could be a page off as well.',
        category: 'Reading',
      },
      {
        title: 'Jump to a chapter in KOReader, and your Kobo follows',
        body: 'After a jump from the table of contents, the Kobo and the web reader stayed on the old page until you turned a page in KOReader. They now go to the chapter you chose.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'The library in KOReader: quieter, and easier to leave',
        body: 'It has an X that takes you back where you came from. Automatic syncs no longer count books on your screen. Lists by series show your whole library, and the library fills on KOReader 2025.04 as well. Update the CWNG plugin to get this.',
        category: 'Sync',
      },
      {
        title: 'KOReader tells you when it has to sign in again',
        body: 'After a changed password or a replaced plugin, every sync used to fail without a word. The plugin now says so and helps you connect again, but never while a book is open.',
        category: 'Sync',
      },
      {
        title: 'Highlights reach Hardcover, even when it is busy',
        body: 'After syncing a book full of highlights, some could be refused and lost on the way. They are now tried again, and the ones refused earlier go out with your next highlight.',
        category: 'Sync',
      },
      {
        title: 'See where you’re signed in',
        body: 'Devices and browsers lists every browser that is signed in to your account, and signs any of them out from there. You now stay signed in as long as you use the app, and a new password signs out every other browser.',
        category: 'Account',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'A library that fills itself',
        body: 'Under Library contents, choose “Add books that match a rule”, for example “Collections is Kids”. Books join when they start to match, even if you set the value later in Calibre, and a book you take out stays out. Administrators can set a rule for an account they manage.',
        category: 'Library',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Smart shelves keep the order you give them',
        body: 'Choose under Edit how a smart shelf is sorted, for example by series or date. It opens that way in every browser and in reading apps that use OPDS.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'More to do with several books at once',
        body: 'Select books to archive them together or take them off a shelf. On a phone, “Show names” turns the row of icons into a list that says what each one does.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Kobo finds books in other languages',
        body: 'Details from Kobo used to come from the US store only, which leaves out most books that aren’t in English. CWNG now asks the store for the book’s own language, and can look a book up by its ISBN.',
        category: 'Library',
      },
      {
        title: 'Two more kinds of broken books arrive on your Kindle',
        body: 'Books that list a chapter which isn’t there, and books that show � instead of letters, are repaired before they are sent.',
        category: 'Library',
      },
      {
        title: 'The server’s settings, in one place you can search',
        body: 'Basic settings, Library and display, Import and automation, duplicates and scheduled tasks are now part of the new interface. Type a word to find a setting. Only what you change is saved, and the page says so when something needs a restart.',
        category: 'Admin',
        link: { to: '/admin/server', label: 'Open Admin' },
      },
      {
        title: 'See how your library is used',
        body: 'Admin ▸ Statistics shows who uses your server, which books they open, what the server did by itself, and failed sign-ins. Pick a period or one person, or save it all as a spreadsheet. Reading and searching in this interface now count as well.',
        category: 'Admin',
        link: { to: '/admin/statistics', label: 'Statistics' },
      },
      {
        title: 'Write to everyone who uses your library',
        body: 'Admin ▸ Email your users sends an email to all accounts or to the ones you tick. You can send yourself a test first.',
        category: 'Admin',
        link: { to: '/admin/email-users', label: 'Email your users' },
      },
      {
        title: 'Choose what each account sees',
        body: 'Under Admin ▸ Users, “Edit” opens an account’s own page: its name, email, password and e-reader addresses, and which books it can see, for example only those with a certain tag. With anonymous browsing on, the Guest is on the list as well.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Something went wrong? Read the log here',
        body: 'Admin ▸ Logs shows the newest entries first, with a search and a filter for warnings and errors. “For a bug report” takes out account names, addresses and sign-in tokens, so you can post the text.',
        category: 'Admin',
        link: { to: '/admin/logs', label: 'Logs' },
      },
      {
        title: 'Tools for the whole library',
        body: 'Convert the library, repair its EPUB files or restart the server under Admin ▸ Tools, and see how far each job is. To repair a single book, use Repair under Files on its page.',
        category: 'Admin',
        link: { to: '/admin/tools', label: 'Open Admin' },
      },
      {
        title: 'Check your schedule for duplicate scans',
        body: 'Weekdays now mean what they do in cron: 1 is Monday and 0 is Sunday. They used to run a day late, so if you had shifted them, shift them back. Schedules with a comma, such as 1,3, never ran and now do. A new schedule applies at once.',
        category: 'Admin',
        link: { to: '/admin/automation', label: 'Open Admin' },
      },
      {
        title: 'Keep a tag tidy after you rename or delete it',
        body: 'Tick “Also add a rule in Metadata clean-up” on the Tags page, and books you add later get the same treatment. You can undo both in the clean-up page’s History.',
        category: 'Admin',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'Hide personal ratings if nobody uses them',
        body: 'An administrator can take them off every book’s page, which leaves more room for the description. Anyone who does rate their books can turn them back on in their own account.',
        category: 'Admin',
        link: { to: '/admin/library', label: 'Open Admin' },
      },
      {
        title: 'Slow book sources get the time they need',
        body: 'A search through Prowlarr or Jackett stopped after 15 seconds. It now waits up to 50, and tells you when that wasn’t enough.',
        category: 'Admin',
        link: { to: '/admin/acquisition', label: 'Book sources' },
      },
      {
        title: 'Smaller things',
        body: 'Dutch and French are complete again. “Convert missing KEPUBs now” says whether it started, two messages after saving no longer cover each other, and running on a network share no longer fills the log.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.97',
    date: '2026-12-25',
    items: [
      {
        title: 'See how far you are in the chapter',
        body: 'The web reader now shows the chapter, how many pages are left in it and how far through the book you are, in a line under the page.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Easier lines to read on a big screen',
        body: 'Text in the web reader no longer runs across the whole window, and clicking beside the page turns it. Prefer the old layout? Choose "Full width" under Reading appearance.',
        category: 'Reading',
      },
      {
        title: 'Replaced a book’s file? It still opens',
        body: 'If the new file was shorter, your saved place could stop the book from opening in the web reader. It now opens at the beginning. The Black theme is also black across the whole window.',
        category: 'Reading',
      },
      {
        title: 'Your Kobo stops getting the same collection again',
        body: 'After you added a book to a shelf, a Kobo could be sent that collection on every sync until the shelf changed again.',
        category: 'Sync',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: '“Next” works when you search for C# in a reading app',
        body: 'In apps that browse your library over OPDS, the next page of a search with characters such as # or + showed the wrong results.',
        category: 'Sync',
      },
      {
        title: 'Choose who can use Book sources',
        body: 'With Book sources on, each account’s card in User administration has its two switches, next to the other permissions.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Let Wizarr manage people who upload or edit',
        body: 'A service token used to reach plain reader accounts only. Tick Upload books, Edit metadata or Delete books on a token, and it can manage accounts with those rights too. Admins always stay out of reach.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Smaller things for administrators',
        body: '“Tags for uploaded books” suggests the tags you already have. “Send to e-reader” is hidden when no mail server is set up. With metadata enforcement off, automatically fetched details now reach the metadata.opf file beside the book.',
        category: 'Admin',
      },
      {
        title: 'Running the container as an ordinary user',
        body: 'With rootless Podman or --user, the log no longer fills with false errors about file owners and the time zone. Time zones such as America/Indiana/Knox are recognised too.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.96',
    date: '2026-12-24',
    items: [
      {
        title: 'The magic link asks before it lets a device in',
        body: 'Opening the link or QR code now shows which device wants to sign in and the code on its screen. It gets in only after you choose Yes. No camera? Open /pair on a signed-in device and type the code. An administrator has to switch the magic link on first.',
        category: 'Account',
      },
      {
        title: 'Leave out languages and series in a search',
        body: 'Advanced search can now exclude languages and series, as well as tags and formats. Excluding a language also works properly now: it used to hide books that belong to a series instead.',
        category: 'Library',
        link: { to: '/search', label: 'Advanced search' },
      },
      {
        title: 'Guests can no longer mark books as read',
        body: 'All guests share one account, so one person’s mark showed up for everyone. Marks that guests had already set are gone too.',
        category: 'Library',
      },
      {
        title: 'Downloads carry your current cover',
        body: 'After you changed a cover, a downloaded copy could still contain the old one. It now has the cover you see in your library.',
        category: 'Library',
      },
      {
        title: 'Smoother imports',
        body: 'A pile of books waiting when the server starts is imported sooner, and messages about Adobe .acsm files name the plugin you need today.',
        category: 'Under the hood',
      },
      {
        title: 'Works better directly on Windows',
        body: 'Uploads, library refresh and conversion accept folders such as C:\\Books, and an export that takes too long is stopped completely.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.95',
    date: '2026-12-24',
    items: [
      {
        title: 'Share highlights between your own devices',
        body: 'Your KOReader devices, Kobos and the web reader can now show each other’s highlights and notes. It’s off until you tick Share my highlights on each device you want to include. Update the NextGen Sync plugin in KOReader first.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Browse your library page by page',
        body: 'Prefer pages to endless scrolling? Choose it under View settings, Long lists. Back, a reload and a bookmark return you to the same page. Shelves follow the same choice.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'More ways to sort a smart shelf',
        body: 'Sort by author, series, publication date or your own rating. Each shelf remembers what you picked.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Comics, PDFs and audiobooks keep your place',
        body: 'They used to open at the start, or remember your page in one browser only. Your place is now saved in your account, so you can carry on from another computer or phone.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your old read marks reach a new Kobo',
        body: 'Books you marked as read long ago came back as unread on a new or reset Kobo. They now arrive as read when Share my place is on for that Kobo.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Marking a book unread sticks',
        body: 'In the classic reader, a finished book you had marked unread jumped back to the last page and became read again. It now opens at the beginning.',
        category: 'Reading',
      },
      {
        title: 'Book sources are easier to set up',
        body: 'SABnzbd and NZBGet now work from request to finished book. A failed connection test says what to fix, and the admin who switches the feature on can use it straight away.',
        category: 'Admin',
        link: { to: '/admin/acquisition', label: 'Book sources' },
      },
      {
        title: 'Extra protection behind Cloudflare Access',
        body: 'If Cloudflare Access signs people in for you, CWNG can now check its signed token as well as the name in the header. Fill in the two new fields under Admin, Security.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Edits survive a restored library file',
        body: 'After you replaced metadata.db with an identical copy, new edits could fail or quietly get lost. The server now notices the new file by itself.',
        category: 'Under the hood',
      },
      {
        title: 'An interrupted first start fixes itself',
        body: 'A new server that was stopped while setting itself up never started again. Now it simply sets up again.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.94',
    date: '2026-12-23',
    items: [
      {
        title: 'Your smart shelves, in your order',
        body: 'Drag a card on the Smart shelves page and the sidebar follows. The whole section can also move in the sidebar, or be hidden: choose Customize navigation.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Find free books, and hear about requests',
        body: 'Find books opens faster and can search Project Gutenberg again. When someone asks for a book, admins get a dot on their account button. To start, add a catalog under Admin, Book sources.',
        category: 'Library',
        link: { to: '/admin/acquisition', label: 'Book sources' },
      },
      {
        title: 'Every page is laid out the same way',
        body: 'The title stays in the same spot and at the same size as you move around, while a page loads and when something goes wrong.',
        category: 'Library',
      },
      {
        title: 'Books without a cover can stay that way',
        body: 'Importing a book with no cover used to give it a made-up one, so you couldn’t find the books still missing a cover. In Basic Configuration, turn on “Leave a new book without a cover if its file has none”.',
        category: 'Admin',
      },
      {
        title: 'KOReader and Kobo agree at the start of a chapter',
        body: 'When you stopped at a chapter that opens with an image, the Kobo got the new percentage but opened at the old page. Now it opens at that chapter.',
        category: 'Sync',
      },
      {
        title: 'Adding a tag no longer renames another one',
        body: 'A new tag such as to_read could rename an existing to-read on every book. The same went for authors, series, publishers and custom columns.',
        category: 'Library',
      },
      {
        title: 'Sign in with a password behind a proxy',
        body: 'If your reverse proxy signs you in, you can now switch to a username and password. Choose Sign in with a password in the account menu.',
        category: 'Account',
      },
      {
        title: 'PDFs download exactly as you stored them',
        body: 'Every PDF used to be rewritten on the way out, which was slow and could make it many times larger.',
        category: 'Library',
      },
      {
        title: 'Better matches for books without an author',
        body: 'Automatic metadata fetch no longer searches for the word “Unknown”, and authors it finds are filed by last name.',
        category: 'Library',
      },
      {
        title: 'Metadata search follows your provider list',
        body: 'The search screen now has the same providers in the same order as the settings page. If you haven’t changed that list yet, change something in it once and save.',
        category: 'Admin',
      },
      {
        title: 'See why a scanned PDF wasn’t converted',
        body: 'The Tasks page now says when a PDF was added as it is because its pages are too large to convert.',
        category: 'Admin',
      },
      {
        title: 'Kobo two-way sync is now called highlight restore',
        body: 'The old name sounded as if it shared highlights between e-readers. It gives a Kobo its own highlights back, for example after you download a book again. Highlights from all your devices still show together on the book’s highlights page.',
        category: 'Sync',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Discover follows your cover size',
        body: 'Its covers now change with Book density, like the rest of the library. Small stand-in covers are easier to read too.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Small fixes on phones',
        body: 'View settings no longer misses a tap after you use a keyboard, and choosing books for an account no longer scrolls sideways.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.93',
    date: '2026-12-23',
    items: [
      {
        title: 'Converting to KEPUB keeps your EPUB',
        body: 'When Calibre was busy or too slow, making a KEPUB could delete the EPUB it came from. That can’t happen any more. If an EPUB in your library no longer downloads, restore it from a backup or upload it again.',
        category: 'Library',
      },
      {
        title: 'Book sources tell you what to fix',
        body: 'When a connection test fails, it now says whether the other server wants a sign-in, the address isn’t allowed yet, nothing answered, or it isn’t a catalog. A sign-in you add later is used too.',
        category: 'Admin',
      },
      {
        title: 'Smart shelves by file format',
        body: 'Collect every PDF, or find books with no files at all. Pick Format when you add a rule to a smart shelf.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Goodreads finds books again',
        body: 'Goodreads changed its site, so searches came back empty and book details were missing. Both work again, and when Goodreads turns your server away the search says so. Turn Goodreads on in your metadata sources to use it.',
        category: 'Library',
      },
      {
        title: 'Descriptions in KOReader, even offline',
        body: 'When a book’s file has no description, the CWNGsync plugin keeps your library’s one beside it. Open Book description in KOReader’s file browser or inside the book.',
        category: 'Sync',
      },
      {
        title: 'The first pages you read reach Hardcover',
        body: 'Progress was lost when a book was new to your Hardcover library or on Want to Read, and a book finished before its first sync stayed on Reading. Both now update.',
        category: 'Sync',
      },
      {
        title: 'Less waiting while you scroll',
        body: 'Long lists fetch the next books before you reach the end.',
        category: 'Library',
      },
      {
        title: 'Your account page starts with you',
        body: 'Your name, picture and profile settings come first, followed by your devices and library settings.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Fixes for more languages',
        body: 'The Tasks page opens again in Chinese, What’s New dates follow your language, and Arabic, Hebrew and Farsi titles read the right way on classic theme cards.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.92',
    date: '2026-12-22',
    items: [
      {
        title: 'Search suggests as you type',
        body: 'Type two letters or more in the search bar to see matching titles and authors. Pick one, or press Enter to search for exactly what you typed.',
        category: 'Library',
      },
      {
        title: 'Collections come back to your Kobo',
        body: 'Some shelves never appeared on a Kobo after a full sync, or after it was moved to another account. They now arrive the next time you run Force full sync.',
        category: 'Sync',
      },
      {
        title: 'A tidier library on your phone',
        body: 'Buttons no longer overlap, Upload stays beside the title, and Advanced search opens from the search bar.',
        category: 'Library',
      },
      {
        title: 'The same settings on every book page',
        body: 'Shelves, author pages and search results now have the library’s settings gear. Export CSV and Export TXT are inside it.',
        category: 'Library',
      },
      {
        title: 'Faster imports on large libraries',
        body: 'Importing a book no longer checks every file in your library afterwards. On one library of 87,000 books, that check took 53 seconds each time.',
        category: 'Admin',
      },
      {
        title: 'Import other file types',
        body: 'List extra extensions under Extra File Extensions in the NextGen settings, and the ingest folder imports those files without converting them.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.91',
    date: '2026-12-21',
    items: [
      {
        title: 'Highlights stay on your Kobo',
        body: 'With requests to the Kobo Store turned off, some books lost their highlights on the Kobo when you closed or reopened them, though they were still saved here. They now stay, and saved ones that disappeared come back when you sync.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.90',
    date: '2026-12-21',
    items: [
      {
        title: 'Shared smart shelves show every book on them',
        body: 'Someone else\u2019s shared smart shelf used to list only the books you already had. If your account can browse the global library, you now see all the books you\u2019re allowed to see, with an Add button on the ones missing from your library. Ordinary shared shelves have the button too.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Your exact page, however the book got to KOReader',
        body: 'KOReader, Kobo and the web reader now agree on the page after a title or cover change, and for books downloaded over OPDS or from the website. Matching books by file name works too. Update the KOReader plugin, and download copies you got over OPDS or the website again.',
        category: 'Sync',
      },
      {
        title: 'Read the description before you download',
        body: 'In the CWNG library on KOReader, long-press a book and choose Book description. It works for books that aren\u2019t on the reader yet. Update the KOReader plugin to get it.',
        category: 'Sync',
      },
      {
        title: 'Kobo sync carries on when the Kobo Store refuses',
        body: 'With requests forwarded to the Kobo Store, an error from the store could stop the sync before any of your own books arrived. Your library now syncs anyway.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.89',
    date: '2026-12-21',
    items: [
      {
        title: 'Download a whole shelf, series or author to KOReader',
        body: 'In the CWNG library on your reader, open a list such as a shelf, an author or a series, tap the menu at the top left and choose \u201cDownload N books from this list\u201d. Every book not on the reader yet downloads, one after another. To pick books yourself, select files in Browse files and choose \u201cDownload N books\u201d from the + menu (KOReader 2025.10 or later). Update the KOReader plugin to get it.',
        category: 'Sync',
      },
      {
        title: 'Fixing a title\u2019s capitals keeps the book on network shares',
        body: 'On a library stored on some SMB or NAS shares, changing only the capitals of a title (\u201cWHITE AS SNOW\u201d to \u201cWhite as Snow\u201d) could delete the book file. The folder and file are now renamed in place.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.88',
    date: '2026-12-20',
    items: [
      {
        title: 'PocketBook sends your place when you switch it off',
        body: 'Pressing the power button on a PocketBook now sends your reading place, so it is waiting on your other devices. Turn on \u201cTurn on Wi-Fi to send my place\u201d in the CWNG plugin menu, since a PocketBook switches Wi-Fi off while you read, and update the KOReader plugin.',
        category: 'Sync',
      },
      {
        title: 'Safer book imports',
        body: 'The bundled Calibre is now 9.21.0, which fixes two ways a specially made EPUB or DOCX file could read files on the server during import or conversion.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.87',
    date: '2026-12-20',
    items: [
      {
        title: 'Show books as a list on any page',
        body: 'The grid and list buttons that only series had are now on the library, authors, tags and every other book page. Rows show the cover, title, authors, series number and your Read and Reading labels, and Select works in the list. Each kind of page remembers your choice.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Download a book from its cover',
        body: 'On a computer, pointing at a book shows a Download button under Read now; with several formats you pick one. On phones, each book\u2019s \u22ef menu lists Download for every format.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Bring in the highlights you made in Calibre',
        body: 'If you read in Calibre\u2019s own viewer, an admin can copy those highlights and notes into their account from a book\u2019s highlights page, under Import. Running it again adds only what is new.',
        category: 'Reading',
      },
      {
        title: 'Kobo highlights stay put with the store proxy off',
        body: 'Highlights made on a Kobo in a book downloaded through this server could disappear from the device. The server now answers the Kobo\u2019s highlight requests itself, so they stay.',
        category: 'Sync',
      },
      {
        title: 'Let Wizarr and similar services manage reader accounts',
        body: 'Admin \u2192 Service tokens makes a token an invitation service can use to create, update and remove reader accounts, and nothing else. Admins and the Guest account are out of its reach, and a token can be revoked at any time.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Find books whose files moved',
        body: 'If the server stopped in the middle of renaming a book, the book stayed listed but would not open. Admin \u2192 Find moved book files finds such books and repairs the library without touching any file.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Set a first password from Account',
        body: 'Accounts created by a reverse-proxy login start with no password. They can now set one from Account, to sign in from KOReader and OPDS apps.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'One list for metadata providers, and other fixes',
        body: 'Each metadata provider now has its checkbox in the ordered list, and saving the settings no longer turns on Goodreads and Bol.com. The app also recovers on its own after a \u201cdatabase is locked\u201d error, and Book sources settings no longer vanish after a restart.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.86',
    date: '2026-12-19',
    items: [
      {
        title: 'Single sign-on opens the account it was linked to',
        body: 'Generic OAuth now follows the stored link instead of the user name or email address. If single sign-on manages administrators on your server, an existing account has to be linked from its profile page before it can become one.',
        category: 'Account',
      },
      {
        title: 'New books land in their sorted place',
        body: 'After an upload or “Refresh library”, a new book could show up at the end of the list until you reloaded the page. It now appears where your sort order puts it.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
    ],
  },
  {
    version: 'v4.1.85',
    date: '2026-12-19',
    items: [
      {
        title: 'KOReader no longer freezes when your server is out of reach',
        body: 'With the server off or the VPN down, KOReader could hang for half a minute at startup or after waking. The CWNG plugin now stops at the first request that gets no answer and tries again later. “Sync now” still tries right away. Update the plugin in KOReader to get this.',
        category: 'Sync',
      },
      {
        title: 'Pick up your place even when Wi-Fi comes back late',
        body: 'The KOReader plugin asked the server for your latest place only once, so a slow Wi-Fi connection meant pulling it by hand. It now keeps asking for the first 45 seconds, and asks you before moving if you have already started reading.',
        category: 'Sync',
      },
      {
        title: 'Your library opens on your books on a phone',
        body: 'The first screen used to be buttons and random picks. Upload now sits beside the title, the filters stay on one row you can swipe, and Discover comes after the first rows of books.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Send many books to KOReader at once',
        body: 'Select books in the library and choose “Send to device”. They download at the reader’s next sync, and one book that fails no longer stops the rest. A book you deleted from KOReader can be sent again.',
        category: 'Sync',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Choose where KOReader keeps your books',
        body: '“Folder for downloaded books” in the CWNG plugin puts them in a folder of your choice, such as one you sync to other devices. You can also open your library with a gesture or a home-screen button.',
        category: 'Sync',
      },
      {
        title: 'A book you download again in KOReader opens where you left off',
        body: 'A new copy used to open on page 1, and a few page turns then replaced your saved place. It now starts at the saved place.',
        category: 'Sync',
      },
      {
        title: 'Finished books arrive on your Kobo as finished',
        body: 'A book you marked as read and sent to your Kobo later showed up as unread. It now arrives finished when “Share my place” is on for that Kobo.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Use reading apps made for KOReader’s sync server',
        body: 'Reading trackers such as Floppy can connect with your user name and an app password. Use your server address with /kosync at the end.',
        category: 'Sync',
        link: { to: '/account', label: 'Create an app password' },
      },
      {
        title: 'Picture books suit Xteink and CrossPoint readers',
        body: 'EPUBs these readers download from the OPDS catalog now carry grayscale pictures sized for their screen, so they download faster and no picture is missing. Your library files stay as they are.',
        category: 'Sync',
      },
      {
        title: 'Books reopen where you stopped at any text size',
        body: 'In the classic reader, a text size other than 100% could reopen a book pages too early. Footnotes and other links in a book now work in Safari too.',
        category: 'Reading',
      },
      {
        title: 'Export all your highlights and notes',
        body: 'Your account page has a Markdown and a JSON download with the highlights and notes from every book.',
        category: 'Reading',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'Fetch metadata for many books in a row',
        body: 'Select books and choose “Fetch metadata”. Each one opens with its search already done, so you pick a result, save and go on to the next, or skip it.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Metadata search tells you more',
        body: 'You see which sources answered and why one did not, and how big each cover is. You can choose which fetched tags to take, and they are added to the book’s own tags. Kobo results have their covers and full descriptions back.',
        category: 'Library',
      },
      {
        title: 'Drop books on the library to upload them',
        body: 'Drop files on any page of the New UI and they start uploading, with a small panel showing the import. You can have every upload tagged with a word of your choice or with the uploader’s name.',
        category: 'Library',
        link: { to: '/upload', label: 'Upload books' },
      },
      {
        title: 'See what became of every imported file',
        body: 'The Tasks page lists recent uploads and files from the ingest folder: whether each was added, and if not, why. A file that could not be added is kept instead of disappearing.',
        category: 'Library',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Sort your library by series',
        body: '“Series A–Z” and “Series Z–A” keep each series together in reading order. The sort box and Select also stay in reach as you scroll down.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Add new books to My Library automatically',
        body: 'Turn on “Add every new book automatically” under Library contents and each book added to the server from then on joins your library. Books you remove stay removed.',
        category: 'Account',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'Search and select across the Global Library',
        body: 'Advanced search can cover your own library, the Global Library, or only the books you don’t have yet. You can select several results to add or edit together.',
        category: 'Library',
        link: { to: '/search', label: 'Advanced search' },
      },
      {
        title: 'Book pages put the description first',
        body: 'The description now comes right under the title, then the tags, your rating and review, and the details. If you don’t use ratings and reviews, you can hide them in your account.',
        category: 'Library',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'Book cards take less room',
        body: 'The button for adding to a shelf moved into each book’s ⋯ menu, with a drag handle on the cover on a computer. “On hold” and “Did not finish” fit on small covers.',
        category: 'Library',
      },
      {
        title: 'Install Calibre-Web NextGen as an app',
        body: 'Choose Install app in Chrome or Edge, or Add to Home Screen in Safari on an iPhone or iPad. It opens in its own window with its own icon. Chrome and Edge need an HTTPS address for this.',
        category: 'Account',
      },
      {
        title: 'Set your own Hardcover key and email address',
        body: 'Both are on the Account page. Your Hardcover key is checked when you save it, and a new email address is used once you enter the code we send to it. You can also keep one book’s reading off Hardcover from its edit page.',
        category: 'Account',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'Manage the books in someone’s My Library',
        body: 'Open a user in Admin to see their library, add books or take some out, instead of typing one book ID at a time.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Add your own links to the sidebar',
        body: 'Point everyone to Shelfmark or another service you run. The setting is under Library settings, and the links open in a new tab.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Tag clean-up rules run on new books too',
        body: 'Your metadata clean-up rules now also tidy the tags of new books and fetched metadata. You can turn that off, or go further and leave out tags your library doesn’t use.',
        category: 'Admin',
        link: { to: '/admin/metadata-cleanup', label: 'Metadata clean-up' },
      },
      {
        title: 'More choices for how books are filed',
        body: 'Sort authors by their name as written, ignore sort names that come with imported files, and save fetched page counts in a column of your own.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Find what went wrong sooner',
        body: 'Admins can read the log lines of a single metadata search in the browser, and the server’s logs can go to a folder of their own.',
        category: 'Admin',
      },
      {
        title: 'Safer, faster imports',
        body: 'A library inside the ingest folder no longer fills the disk with copies. Very large scanned PDFs no longer hold up the books behind them, and importing into a large library is faster.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.84',
    date: '2026-12-13',
    items: [
      {
        title: 'Let KOReader turn Wi-Fi on to send your place',
        body: 'Some e-readers, like PocketBook, switch Wi-Fi off while you read. Choose “Turn on Wi-Fi to send my place” in the CWNG plugin menu, and your place is sent when you close a book or turn the e-reader off. It is off by default.',
        category: 'Sync',
      },
      {
        title: 'KOReader no longer reports a sync error for a saved place',
        body: 'On a small server or a network drive, the first sync after a restart could show “Something went wrong when syncing progress” even though your place was saved. The server now answers in time.',
        category: 'Sync',
      },
      {
        title: 'Fetch metadata finds the right book more often',
        body: 'It now looks up the book’s ISBN first, then the title with the author. A result for your exact edition is listed first.',
        category: 'Library',
      },
      {
        title: 'Book lists start with your books',
        body: 'Export is now one button at the end of the toolbar. On a phone, table view shows several books at once instead of one very tall row.',
        category: 'Library',
      },
      {
        title: 'The Kindle EPUB Fixer keeps older books readable',
        body: 'In some EPUB 2 books it could leave chapters that no longer opened. Run the fixer again to repair them.',
        category: 'Library',
      },
      {
        title: 'Series arrows move by one',
        body: 'In both book editors, the arrows beside the series number now go from 1 to 2. You can still type 2.5.',
        category: 'Library',
      },
      {
        title: 'Library jobs keep their place',
        body: 'A second Start no longer disturbs a running Convert Library or EPUB Fixer job, scheduled runs start again, and a job survives a restart from the Admin page.',
        category: 'Admin',
      },
      {
        title: 'Uploads work on Windows servers',
        body: 'The upload check refused every file there. Finding an ISBN in your files now works on Windows too, including older 10-digit ISBNs.',
        category: 'Under the hood',
      },
      {
        title: 'Stricter display of metadata search results',
        body: 'Both book editors are stricter about what they show from outside book sources. We recommend updating.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.83',
    date: '2026-12-13',
    items: [
      {
        title: 'Open a new book on your Kobo where you left off in KOReader',
        body: 'New Kobo downloads can now open at your KOReader position after one sync. If the book is still converting, your position follows on the next sync. This works with the CWNG plugin and with KOReader’s built-in sync, for Kobos that share their place.',
        category: 'Sync',
      },
      {
        title: 'Sync now no longer sends your Kobo backwards',
        body: 'If a book stayed open in KOReader while you read on your Kobo, Sync now could bring the old page back. It now keeps the newest place. Update the CWNG plugin in KOReader to get this.',
        category: 'Sync',
      },
      {
        title: 'See KOReader progress with a library on a network share',
        body: 'With network share or Calibre desktop mode on, your devices synced with each other but the library page kept an old percentage. It now keeps up. The first scan of a large library can take a while.',
        category: 'Sync',
      },
      {
        title: 'Open Libby on a Kobo that syncs with CWNG',
        body: 'The Libby section showed “Network Error” on Kobos with linked library cards. It needs “Proxy unknown requests to Kobo Store” turned on.',
        category: 'Sync',
      },
      {
        title: 'Copy books to a Kindle over USB',
        body: 'Plug your Kindle into your computer and send books to it from the book page, or see what is already on it. An administrator first turns on Kindle USB in the admin settings. It is experimental, and needs Chrome or Edge over https.',
        category: 'Library',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Edit an author without losing other books',
        body: 'Changing the spelling of a shared author name used to leave that author’s other books unreadable. They now stay where they are, and a move that fails partway is undone.',
        category: 'Library',
      },
      {
        title: 'A failed edit leaves your book as it was',
        body: 'An error while saving could leave a book that no longer opened, or keep a new title although the page said it failed. The book now goes back to how it was.',
        category: 'Library',
      },
      {
        title: 'Use a sync tool with your library more safely',
        body: 'When Syncthing, rsync or a NAS app replaced your library file, CWNG could write older data over it. It now clears its leftover log first.',
        category: 'Under the hood',
      },
      {
        title: 'Safer book imports',
        body: 'The bundled Calibre is now 9.20, which fixes bugs that a specially made book file could use to run code or write files outside your library.',
        category: 'Under the hood',
      },
      {
        title: 'Google Scholar searches can no longer damage a database',
        body: 'Overlapping searches could overwrite a database file, which showed up as error 500 on book pages. Each search now uses its own connection.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.82',
    date: '2026-12-12',
    items: [
      {
        title: 'Keep syncing while CWNG finds your place',
        body: 'When a connected KOReader shares its place, CWNG can handle another sync while it finds the matching spot. If your Kobo saves a newer spot during that work, CWNG keeps it.',
        category: 'Sync',
      },
      {
        title: 'Clearer European Portuguese messages',
        body: 'Shelf errors describe the action that failed. Catalog links and duplicate cleanup also use clearer wording.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.81',
    date: '2026-12-11',
    items: [
      {
        title: 'Sign out without being sent back to the library',
        body: 'Signing out no longer starts a new OAuth sign-in immediately when automatic forwarding is on and you have one provider.',
        category: 'Account',
      },
      {
        title: 'Edit custom columns with room to read',
        body: 'The new editor puts each custom field on its own row. Fields for multiple values and hierarchies wrap in both editors. A flat field with one value uses a single line.',
        category: 'Library',
      },
      {
        title: 'Browse hierarchies from book details',
        body: 'Each custom hierarchy value gets its own row. When the column supports browsing, you can follow any level to see the books there.',
        category: 'Library',
      },
      {
        title: 'Reuse custom categories in Classic',
        body: 'Picking an existing category reuses it even when the list was saved with Windows line endings.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.80',
    date: '2026-12-09',
    items: [
      {
        title: 'Open Classic from the Help menu',
        body: 'Choose Switch to Classic in the Help menu to open your Classic library. In Classic, choose Back to New UI to return.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Updated Hungarian translations',
        body: 'More text is available in Hungarian, including Kobo setup, shelf filters, and download pack messages.',
        category: 'Under the hood',
      },
      {
        title: 'Updated European Portuguese translations',
        body: 'More text is available in Portuguese, from the shelf filters to the KEPUB repair messages.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.79',
    date: '2026-12-08',
    items: [
      {
        title: 'Find your next unread volume in Discover',
        body: 'Discover suggests the first unread book you can see in a series, even if your library is missing earlier volumes.',
        category: 'Library',
        link: { to: '/discover', label: 'Browse Discover' },
      },
      {
        title: 'Choose which file to read',
        body: 'On a book’s details page, open the Read now menu to choose an available EPUB, PDF or comic file.',
        category: 'Reading',
      },
      {
        title: 'Open the library from the Classic sidebar',
        body: 'The Library link in Classic now opens the Classic book listing.',
        category: 'Library',
      },
      {
        title: 'Updated Hungarian translations',
        body: 'The update covers library management, device setup and annotation import.',
        category: 'Under the hood',
      },
      {
        title: 'Find setup instructions on the project homepage',
        body: 'The homepage has a Docker Compose example and links to the setup guides.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.78',
    date: '2026-12-07',
    items: [
      {
        title: 'Find books you haven’t shelved',
        body: 'In Advanced search, set Regular shelf count to Exactly 0. Use At least or At most to find books on a range of regular shelves you can see.',
        category: 'Library',
        link: { to: '/search', label: 'Open search' },
      },
      {
        title: 'Save downloaded covers on Windows',
        body: 'Downloading a cover from the book editor now saves it on Windows.',
        category: 'Library',
      },
      {
        title: 'Switch servers safely in KOReader',
        body: 'CWNGsync asks you to sign in again when you change its server. Reading progress waiting to sync stays with the original server and account.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.77',
    date: '2026-12-04',
    items: [
      {
        title: 'Turn web reader pages with a tap or swipe',
        body: 'In the EPUB reader on your phone, swipe or tap either edge to turn a page. Tap the middle for the toolbar or hold a word to start a highlight.',
        category: 'Reading',
      },
      {
        title: 'Open the web reader from a book cover',
        body: 'Hover over a cover or focus it with the keyboard to get Read now. On a touchscreen, open the cover’s actions menu.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Sync new OPDS shelf books in KOReader',
        body: 'Add ?sort=new to your regular shelf’s OPDS URL. Newly added or re-added books appear first, so KOReader can pick them up in a normal sync.',
        category: 'Sync',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'See your series covers in the grid',
        body: 'The Series grid uses the first book with a cover in each series that you can see.',
        category: 'Library',
      },
      {
        title: 'Find the Kobo sync setting during pairing',
        body: 'If Kobo sync is off, administrators can open Basic settings from the pairing screen. Other readers see who can enable it.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Copy a book’s UUID',
        body: 'Open the book’s details and select Copy next to the UUID when the book has one.',
        category: 'Library',
      },
      {
        title: 'Apply custom CSS to the new interface',
        body: 'Custom CSS from Admin → Display now applies in the new interface. The release notes list the selectors for the page layout.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Give new OAuth users access to the Global Library',
        body: 'Turn on Browse global library in Generic OAuth default permissions. If you configure OAuth through environment variables, add browse_global to GENERIC_OAUTH_DEFAULT_ROLE and restart. The default applies when a new account is created.',
        category: 'Admin',
      },
      {
        title: 'Keep a way back to Calibre-Web-Automated',
        body: 'The install guides explain what to back up before switching. To return to CWA, start the original image with restored copies of the pre-switch volumes.',
        category: 'Admin',
      },
      {
        title: 'Keep folders that label incoming books',
        body: 'After ingest uses a folder to apply a tag or custom-column value, the folder stays ready for the next book.',
        category: 'Library',
      },
      {
        title: 'See when a support pack is ready to download',
        body: 'Open Get Support Pack from the Help menu in the new interface or from Classic Admin. Both show a message while the pack builds and when the download starts.',
        category: 'Admin',
      },
      {
        title: 'Pause syncing when KOReader sleeps',
        body: 'CWNGsync pauses when the reader sleeps or Wi-Fi drops. With auto-sync on, it tries to send your current place while still connected. The plugin also has Slovak and Czech menus.',
        category: 'Sync',
      },
      {
        title: 'Trace Kobo annotation requests in the debug log',
        body: 'When NextGen finds the book in your library, the debug log records the Kobo’s annotation request and its HTTP status once a response is chosen.',
        category: 'Admin',
      },
      {
        title: 'Connect an older Kobo over TLS',
        body: 'The Kobo sync FAQ explains how to check the minimum TLS version if an older device cannot connect.',
        category: 'Sync',
      },
      {
        title: 'Start with processed-book folders on NFS',
        body: 'On an NFS share with root squash, the container creates the processed-book backup folders as the app user when needed.',
        category: 'Admin',
      },
      {
        title: 'Keep routine scheduler lines out of the normal log',
        body: 'Scheduled-job start and success messages now appear at DEBUG level. Errors and missed runs still show at their usual level.',
        category: 'Under the hood',
      },
      {
        title: 'Keep using the library while a support pack builds',
        body: 'Support pack downloads build in the background. If a pack is already being prepared, try again after it finishes. Download names include the date and time.',
        category: 'Admin',
      },
      {
        title: 'See what happened in a support pack',
        body: 'Sanitized packs include an error summary and activity for Kobo, KOReader and send-to-reader email. They flag unavailable data and include the recent log tail when a log exceeds the size limit.',
        category: 'Admin',
      },
      {
        title: 'Use more of Calibre-Web NextGen in Slovak',
        body: 'More screens and messages are available in Slovak.',
        category: 'Account',
      },
      {
        title: 'Search for covers with fewer repeated errors in the log',
        body: 'When a metadata source refuses a search, the cover picker still shows the source status and the log keeps the refusal without a gevent traceback.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.76',
    date: '2026-11-28',
    items: [
      {
        title: 'Read Kobo table highlights in the web reader',
        body: 'Highlights in or across tables now line up with the text. Select one from the annotations list to jump to that passage.',
        category: 'Reading',
      },
      {
        title: 'Know what Force Full Sync does on Kobo',
        body: 'A large library can take several syncs to catch up. The confirmation explains that forcing another full sync restarts that work.',
        category: 'Sync',
      },
      {
        title: 'Share support packs with fewer private details',
        body: 'Sanitized support packs now hide mail server identifiers, configured paths and older KOReader progress payloads. Packs include only the configured logs and their rotations.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.75',
    date: '2026-11-27',
    items: [
      {
        title: 'Pick up where you left off after a Kobo download',
        body: 'When a Kobo download needs an on-demand KEPUB conversion, the next sync can restore the shared reading position for that book.',
        category: 'Sync',
      },
      {
        title: 'Open books in KOReader with fewer library scans',
        body: 'Automatic delivery shares an inventory check across the reader and file browser for five minutes. You can still collect books immediately with a manual check.',
        category: 'Sync',
      },
      {
        title: 'Keep Kobo Store requests working with the proxy on',
        body: 'Store requests that Calibre-Web NextGen does not recognise are forwarded to the Kobo Store when the proxy is enabled.',
        category: 'Sync',
      },
      {
        title: 'Keep shared metadata when deleting books',
        body: 'Deleting a book preserves single-value text and choice fields that other books still use. Removing metadata also takes less work on large libraries.',
        category: 'Library',
      },
      {
        title: 'See when a metadata source is unavailable',
        body: 'Google Books, Open Library and Deutsche Nationalbibliothek now show a source error when a lookup fails.',
        category: 'Library',
      },
      {
        title: 'Watch the admin log with fewer routine messages',
        body: 'Successful thumbnail jobs for individual books now log at DEBUG. Batch summaries and failures are still visible at the default level.',
        category: 'Admin',
      },
      {
        title: 'Avoid extra ownership updates during ingest',
        body: 'Ingest and library conversion skip permission writes for files and directories that already have the right owner and group.',
        category: 'Under the hood',
      },
      {
        title: 'Use more of the app in Portuguese and Chinese',
        body: 'European Portuguese now covers more of Hardcover review, shelves and annotations. Simplified Chinese adds wording for cover recovery and custom-value controls.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.74',
    date: '2026-11-23',
    items: [
      {
        title: 'Read a series in order on a shelf',
        body: 'Open a shelf in the new interface and choose Series order or Series order (reverse) to sort its books by their volume number.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Use the publication date you find',
        body: 'When you fetch metadata in the new book editor, choose Published to apply the source’s date or year, then save the book.',
        category: 'Library',
      },
      {
        title: 'Keep background tasks running after a cancellation',
        body: 'Cancelling a task before it starts leaves the background queue ready to work through the remaining jobs.',
        category: 'Under the hood',
      },
      {
        title: 'Use more of Calibre-Web NextGen in German',
        body: 'The German catalog fills 289 translations across areas including library settings, device controls and metadata cleanup.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.73',
    date: '2026-11-22',
    items: [
      {
        title: 'Start with the newest books every time',
        body: 'Switching from Recent back to Newest in Your Library puts the latest additions first, even after you have loaded more rows in both sorts.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Keep Kobo sync working with the store proxy off',
        body: 'Calibre-Web NextGen now answers the Kobo’s UserStorage metadata check locally. The device can finish syncing after it renews its token.',
        category: 'Sync',
      },
      {
        title: 'Renew Kobo tokens on a custom port',
        body: 'If your Kobo connects directly to a custom port with store proxying off, it now uses that port to renew its token too.',
        category: 'Sync',
      },
      {
        title: 'Find the reason for a failed KOReader book match',
        body: 'The server log now names the affected book when a lookup suggests the library’s checksum index might be damaged.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.72',
    date: '2026-11-20',
    items: [
      {
        title: 'Find books you finished recently',
        body: 'Open the Read list and choose Date read to put recently finished books at the top, even if you added them years ago. The date-added sorts are still there.',
        category: 'Reading',
      },
      {
        title: 'Clean up tags across your library',
        body: 'In Admin, open Metadata clean-up to set rules that rename, split, or remove tags. Preview the affected books before you apply and use History to undo an applied run.',
        category: 'Admin',
        link: { to: '/admin/metadata-cleanup', label: 'Metadata clean-up' },
      },
      {
        title: 'Choose existing custom values when editing a book',
        body: 'Use the list button beside a supported custom field to choose a value already in your library. Hierarchical columns show a tree, so you can see where a value belongs before applying it.',
        category: 'Library',
      },
      {
        title: 'Edit custom column categories in one place',
        body: 'Rename, combine, move, or reorder browsable custom values. UI Configuration also lets you choose which columns display as a hierarchy.',
        category: 'Library',
      },
      {
        title: 'Restore covers that are already on disk',
        body: 'In Admin, open Restore missing covers to find books whose cover file exists but is hidden by a missing-cover flag. Choose which covers to restore before you confirm.',
        category: 'Admin',
      },
      {
        title: 'Check mail settings and send yourself a test',
        body: 'The mail settings show whether email is configured and let you send a test to your own address. If you are moving away from Gmail sign-in, choose Use standard SMTP instead.',
        category: 'Admin',
        link: { to: '/admin', label: 'Admin' },
      },
      {
        title: 'Kobo reading changes are checked locally when the Store proxy is off',
        body: 'When the Store proxy is off, CWNG handles the Kobo reading-changes check locally. This avoids the unauthorized response that interrupted the device check while preserving on-device highlights.',
        category: 'Sync',
      },
      {
        title: 'Share a Kobo percentage that matches CrossPoint',
        body: "On the Devices page, opt in for an individual Kobo to share CrossPoint's percentage for the same spot. If the two percentages differ by more than five points, the Kobo's own percentage is shared.",
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Find metadata for Czech and Slovak editions',
        body: 'Enable Databáze knih in metadata search or add it to your automatic provider order. When a title search misses and the book has an ISBN, automatic fetch can retry by ISBN.',
        category: 'Library',
      },
      {
        title: 'Fill in series and series order with Wikidata',
        body: 'Enable Wikidata in metadata search or add it to the automatic provider order. It can supply series names and positions, including fractional positions.',
        category: 'Library',
      },
      {
        title: 'Find better Hardcover matches',
        body: 'Matching uses ISBNs, subtitles, and alternate titles to find the right book. Admins can review unmatched books, and reading progress can sync when Hardcover has a suitable edition with a page count.',
        category: 'Library',
      },
      {
        title: 'Keep the intended copy when imports share a timestamp',
        body: 'When two copies were added at the same time, duplicate cleanup now uses the order they were added to distinguish the oldest and newest copies.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.71',
    date: '2026-11-19',
    items: [
      {
        title: 'New uploads show up in the library on their own',
        body: 'The library used to refresh the moment an upload finished, before the import had run, so a new book only appeared after reloading the page. The app now follows the import and adds books to the library as they arrive, whether you uploaded one file or a few hundred.',
        category: 'Library',
        link: { to: '/upload', label: 'Upload books' },
      },
      {
        title: 'Pick which e-reader addresses to send to',
        body: 'With several e-reader addresses saved, Send to e-reader put them all in one field, so sending to just one meant deleting the rest by hand. Each saved address now has its own tickbox, all ticked to start, and the free-text field is still there for one-off recipients.',
        category: 'Reading',
      },
      {
        title: 'A Kobo shelf shows the right percentage for a shared place',
        body: 'The web reader and a Kobo measure a book differently, so the same place could read 26% in one and 16% on the Kobo shelf. A place sent to a Kobo now carries the percentage the Kobo itself would show for that page.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'KOReader: one swipe turns one library page',
        body: 'With a plugin such as Simple UI installed, every swipe in the CWNG Sync library skipped two pages. It now turns one. A KOReader setup copied onto a different kind of e-reader also shows up as its own device instead of sharing the first one\'s place. Update the plugin from KOReader\'s Updates Manager to get both.',
        category: 'Sync',
      },
      {
        title: 'CrossPoint readers can sync clippings',
        body: 'A CrossPoint reader such as an Xteink with Sync Clippings turned on got an error from CWNG and stopped syncing progress too. CWNG now accepts those clippings, keeps each one as a highlight on the book, shows it in the web reader, and gives it back to the same reader after a fresh download. It needs a CrossPoint build that sends its login on clipping requests.',
        category: 'Sync',
      },
      {
        title: 'The Devices page says when smart shelves add nothing',
        body: 'When the server\'s smart-shelf sync setting is off, a smart shelf picked for an e-reader added no books, and nothing said so. Those choices are now disabled with a note explaining the setting.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'See your password as you type it',
        body: 'Password fields now have a show and hide button, and the new-user, profile and change-password forms list the password rules before you type instead of after a rejected save.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Start a new user\'s My Library empty',
        body: 'Switching an account to My Library used to fill it with every book it could see. An administrator can now choose "Start My Library empty" so the user builds their own shelf from the global library.',
        category: 'Admin',
        link: { to: '/admin', label: 'Admin' },
      },
      {
        title: 'Better metadata matches by ISBN',
        body: 'Automatic metadata fetch now checks an ISBN\'s check digit before using it, matches an ISBN-10 to the same edition\'s ISBN-13, and no longer writes a provider\'s invalid ISBN to your book. The Google Scholar source also loads again on fresh installs.',
        category: 'Library',
      },
      {
        title: 'Security updates and more ways to run it',
        body: 'Images are now read with Pillow 13, which fixes critical decoder advisories, and the web reader\'s bundled XML parser is updated. NextGen can also run on NixOS without Docker, retained originals can live on another disk with CWA_PROCESSED_BOOKS_DIR, and Windows installs start cleanly.',
        category: 'Under the hood',
      },
      {
        title: 'Resolve duplicates automatically in the new UI',
        body: 'The Duplicates page now has a Resolve automatically panel for administrators, as the classic view does. Pick a strategy such as newest, best format or most complete metadata, preview which books are kept and deleted, then confirm. Nothing is deleted until you confirm.',
        category: 'Library',
      },
      {
        title: 'Metadata edits reach a Kobo without a new download',
        body: 'When only a book\'s metadata changed since the Kobo last synced it, the next sync updates its entry in My Books in place instead of downloading the book again. Publication-date-only edits in the classic editor now reach the next sync too.',
        category: 'Sync',
      },
      {
        title: 'Hardcover journal entries name the right reader and page',
        body: 'Every highlight sent to the Hardcover journal was tagged Kobo, and many showed page 0 or a page near the start of the book. Entries now name the reader they came from, and Hardcover shows the page where you made the highlight.',
        category: 'Sync',
      },
      {
        title: 'Account changes made elsewhere apply right away',
        body: 'A password or role changed by an admin script or another process used to wait for a restart. It now takes effect on the next request, including for OPDS and reverse-proxy logins.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.70',
    date: '2026-11-15',
    items: [
      {
        title: 'KOReader Library mode saves only what changed',
        body: 'CWNGSync used to rewrite the record of every book in your library each time it saved, which could freeze a large library for a moment on the device. It now keeps records in small files and writes only the ones that changed. Update the plugin from KOReader\'s Updates Manager to get it.',
        category: 'Sync',
      },
      {
        title: 'A Kobo no longer undoes a newer place from another reader',
        body: 'A Kobo that had been sent your newer place from the web reader or KOReader could send an older report it had queued, and the server took that as a move back. A report the Kobo made before it received the newer place now keeps the newer one.',
        category: 'Sync',
      },
      {
        title: 'Uploads work again with NETWORK_SHARE_MODE on',
        body: 'With NETWORK_SHARE_MODE on and no ingest folder mounted, uploads failed with "Ingest directory not writable" after an update. The container now fixes that folder\'s owner on start when it is local and the app cannot write it. Folders on a network share are still left alone.',
        category: 'Library',
      },
      {
        title: 'Clearer sync logs',
        body: '"No book found for checksum" now says which of three reasons caused the miss, and the "Session protection triggered" debug line is written once instead of on every request.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.69',
    date: '2026-11-14',
    items: [
      {
        title: 'Start a finished book over without marking it unread',
        body: 'Choose "Clear reading position" in a book\'s More actions menu to remove your place in the web reader, on your Kobo and in KOReader at once. The book stays marked as read, so you can re-read it from the start.',
        category: 'Reading',
      },
      {
        title: 'Mark as unread now resets KOReader too',
        body: 'A KOReader that had reported a place got that place handed straight back after you marked the book unread. Marking a book unread now also clears the place each KOReader and Kobo device saved for you.',
        category: 'Sync',
      },
      {
        title: 'Smart shelves load the rows you choose',
        body: 'Smart shelves now ask for whole rows at a time, following the Library\'s "Rows per load" setting the same way the Library and regular shelves do.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Calibre\'s .fb2.zip exports upload again',
        body: 'Uploading a .fb2.zip book from Calibre was refused as "File type not allowed". It is now accepted as FB2 in a zip (.fbz). In the Docker image, .docx, .odt and .flac uploads are also no longer refused when the file-content check is on.',
        category: 'Library',
        link: { to: '/upload', label: 'Upload a book' },
      },
      {
        title: 'Uploads without a built-in title get a sensible name',
        body: 'A plain .txt, .docx, .rtf or untitled PDF you uploaded used to be titled with an internal name like "new 1 20261113 112627 Rig Doc". It is now titled from the file name you uploaded. Books already imported keep their titles, so edit them if needed.',
        category: 'Library',
      },
      {
        title: 'Libraries on NFSv4 shares can edit and import books',
        body: 'Changing a book\'s author or title, or importing a book, failed with "[Errno 524]" on an NFSv4 share because the share refuses one of its own file attributes. Moves now rename the folder in place, and copies skip any attribute the destination refuses.',
        category: 'Under the hood',
      },
      {
        title: 'The translation banner counts the right strings',
        body: 'The "strings still need translating" banner counted translated plural entries as missing and skipped fuzzy ones. It now matches what you actually see in English.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.68',
    date: '2026-11-13',
    items: [
      {
        title: 'Your Kobo no longer undoes a newer place when it wakes',
        body: 'A Kobo that woke with a book open reported its old place with a fresh time, which replaced a place you had just saved in the web reader or KOReader. With Share my place on, that repeat report now leaves the newer place alone, and the Kobo picks it up at its next sync.',
        category: 'Sync',
      },
      {
        title: 'KOSync apps move your Kobo to the exact place',
        body: 'A save from an app such as JustRead used to move only the Kobo\'s percentage, so the book opened where the Kobo last was. When the place converts exactly into your Kobo\'s copy, the Kobo now opens there.',
        category: 'Sync',
      },
      {
        title: 'A quick read in the web reader reaches your other devices',
        body: 'Turning a page in the first few seconds after opening a book saved your place without a percentage, so your Kobo and KOReader never heard about it. The reader now saves it again with the percentage as soon as it has one.',
        category: 'Reading',
      },
      {
        title: 'Shelves follow your Library view settings',
        body: 'Shelves and Smart shelves now use the book density and Rows per load you pick on the Library page, instead of a fixed layout that fetched 24 books at a time.',
        category: 'Library',
      },
      {
        title: 'The Library no longer gets stuck on Loading',
        body: 'At some window widths with Rows per load set to 1, a scrollbar appearing could cost a column and restart the list over and over. The page size now holds once you are past the first page.',
        category: 'Library',
      },
      {
        title: 'Books with a built-in font open straight away',
        body: 'The web reader waited for the list of reader fonts before showing the first page, so a slow list meant a blank reader for several seconds. Built-in fonts no longer wait for it.',
        category: 'Reading',
      },
      {
        title: 'Keep a new cover\'s proportions in your EPUBs',
        body: 'Changing a cover rewrote the EPUB with a cover page stretched to the screen, which looked distorted on some readers. Turn on "Preserve cover aspect ratio in EPUBs" in NextGen Settings to keep the cover\'s shape. It applies to covers written after you turn it on.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.67',
    date: '2026-11-12',
    items: [
      {
        title: 'Search is much faster on large libraries',
        body: 'The top search box now matches each tag, author, series and publisher name once per search, not once for every book that uses it. On a 270,000-book library a one-word search dropped from several seconds to under one. Results are unchanged, accents included.',
        category: 'Library',
      },
      {
        title: 'Publishers load a page at a time',
        body: 'The Publishers list now loads as you scroll and filters by name on the server, like Authors and Series, so it no longer stalls on a library with many publishers.',
        category: 'Library',
        link: { to: '/publishers', label: 'Publishers' },
      },
      {
        title: 'A second Kobo picks up the place you reached on the first',
        body: 'With several Kobos and Share my place on, a Kobo that had read a book before kept its own old page. Each Kobo\'s download link now names that Kobo, so it moves to the shared place. This covers books downloaded after the update.',
        category: 'Sync',
      },
      {
        title: 'Smart shelves follow the order you chose',
        body: 'The sidebar in the new UI listed Smart shelves A to Z whatever Order Mode you had set. It now uses the same order as the classic profile page.',
        category: 'Library',
      },
      {
        title: 'Saved PDFs keep the book\'s name',
        body: 'The PDF reader\'s Save button always wrote document.pdf. It now saves the file as "Title - Author", the same name the Download link uses.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.66',
    date: '2026-11-11',
    items: [
      {
        title: 'OPDS apps can show your place and a read mark in any list',
        body: 'Each book in an OPDS feed now carries its book id and, when you are signed in, your read status and your shared reading place. A reading app can mark finished and in-progress books in any list without opening the read-list feeds. A device with Share my place off keeps its place to itself.',
        category: 'Sync',
      },
      {
        title: 'Reading apps can ask for a missing format',
        body: 'An app signed in with your app password can now queue a conversion, for example AZW3 to EPUB, and follow it until the new format appears on the book. Converting still needs your account\'s edit permission, as it does in the web UI.',
        category: 'Sync',
      },
      {
        title: 'The web reader opens at the Kobo\'s exact place for more books',
        body: 'Some EPUBs mark their files with a ZIP flag the exact-place check refused, so the web reader fell back to the Kobo\'s percentage. Those books now open at the exact spot the Kobo left off.',
        category: 'Reading',
      },
      {
        title: 'Book languages have names in Catalan and Arabic',
        body: 'With the interface in Catalan or Arabic, every book\'s language read "Unknown" on the book page and in the Languages list. The names now show, translated where a translation exists.',
        category: 'Library',
      },
      {
        title: 'KOReader setup: a working plugin store link and Updates Manager steps',
        body: 'The appstore.koplugin link on the KOReader setup page opened a missing page and now goes to the plugin\'s real repository. The README also explains how to point Updates Manager at the sync plugin.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.65',
    date: '2026-11-10',
    items: [
      {
        title: 'Signing in works behind a proxy that asks every request to upgrade',
        body: 'A common nginx and Nginx Proxy Manager WebSocket snippet marks every request as a connection upgrade. Behind it, signing in and creating app passwords hung until the proxy gave up with a 504. Requests are now read normally whatever that header says.',
        category: 'Account',
      },
      {
        title: 'Reading apps see your own library with an app password',
        body: 'An app that signs in with your username and an app password now reads the library, your shelves and your read status as you, instead of getting the guest view or a refusal. Account settings and admin pages still need you signed in.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'OPDS apps hear about a wrong password',
        body: 'With anonymous browsing on, an OPDS app with the wrong password used to get the guest catalog, so its connection test passed while your shelves and read status were missing. It now gets a clear sign-in failure. Apps that send no login still get the guest catalog.',
        category: 'Sync',
      },
      {
        title: 'OPDS apps load covers faster',
        body: 'Reader apps that browse over OPDS now get small thumbnails for their grids instead of every full-size cover, and can keep them until a book\'s cover changes, so returning to a shelf no longer downloads every cover again.',
        category: 'Sync',
      },
      {
        title: 'OPDS search finds "C++" and comes in pages',
        body: 'A search containing a plus sign lost it, so "C++" ran as "C". Search results also arrived as one long feed. Both are fixed: the plus comes through, and results page at your Books per page setting like every other OPDS list.',
        category: 'Sync',
      },
      {
        title: 'Desktop compatibility mode is quicker on large libraries',
        body: 'With desktop compatibility mode on, every request recounted every Magic Shelf, which could hold pages for tens of seconds. The counts are now kept until the library file changes, so a book added in Calibre still shows up on the next request.',
        category: 'Under the hood',
      },
      {
        title: 'Support packs hide Kobo tokens, emails and account names',
        body: 'The logs in a sanitised support pack now replace Kobo sync tokens, email addresses and account names with consistent labels, so you can share the pack without exposing them and the same account can still be followed through it.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.64',
    date: '2026-11-09',
    items: [
      {
        title: 'Kobo sync works with the store proxy on, on current firmware',
        body: 'With Proxy unknown requests to Kobo Store turned on, a Kobo on firmware 6 stopped at the first store call the server redirected, so its library never synced and the Store and Libby pages stayed empty. The server now fetches every store call itself and passes the answer back to your Kobo.',
        category: 'Sync',
      },
      {
        title: 'Kobo setup says when your account cannot download books',
        body: 'The server refuses a Kobo library sync for an account without download permission, and the Kobo only says the sync failed. The Kobo pairing section now says so up front and points to the Allow Downloads permission.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Reading apps can mark books read with an app password',
        body: 'A reading app that signs in with an app password can now set a book\'s reading status, mark it read and archive it, the same way it already reads your library over OPDS and syncs your place over KOSync.',
        category: 'Sync',
      },
      {
        title: 'KOSync apps can tell a private place from no place',
        body: 'When another device keeps its place to itself because Share my place is off for it, a KOSync app now learns that a private place exists instead of hearing that nobody has opened the book. When it saves your place, it also learns whether the place was kept or an earlier one stayed. KOReader works as before.',
        category: 'Sync',
      },
      {
        title: 'A clearer log line when a Kobo keeps its own place',
        body: 'With DEBUG logging on, a Kobo holding its own place because the book was downloaded before the server tracked finished downloads now says that, and says to download the book again.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.63',
    date: '2026-11-08',
    items: [
      {
        title: 'The web reader tells you when highlights fail to load',
        body: 'If a book\'s highlights and notes could not be loaded, the panel used to say "No highlights yet" as if there were none. It now says they failed to load and offers Try again. Reading the book works either way.',
        category: 'Reading',
      },
      {
        title: 'Kobo sync with the store proxy on handles a store refusal',
        body: 'With Proxy unknown requests to Kobo Store turned on, the server now makes the profile, subscriptions and deals calls to the Kobo store itself. If the store refuses one just before a sync, your Kobo gets the same empty answer it gets with the setting off, and the log says what the store answered.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.62',
    date: '2026-11-03',
    items: [
      {
        title: 'A new Kobo finishes its first sync',
        body: 'Current Kobo firmware asks the server to add the device before its first library sync. The server used to answer "not found", and the Kobo stopped right after connecting. It now answers, so a Kobo being set up syncs your library.',
        category: 'Sync',
      },
      {
        title: 'Your Kobo opens at the right page in more books',
        body: 'In books where kepubify added a blank title page, your Kobo showed the new percentage from the web reader or KOReader but opened at its own older page. That blank page is now left out when the server matches places between the two copies, so the Kobo opens where you left off.',
        category: 'Sync',
      },
      {
        title: 'JustRead and similar KOSync apps get your place again',
        body: 'Apps that sync with KOSync but do not ask for percentage positions were never sent a place saved on your Kobo or in the web reader. They now get the exact position whenever the server can work it out for their copy of the book.',
        category: 'Sync',
      },
      {
        title: 'Cloud books on KOReader show their tags',
        body: 'A book you have not downloaded to a KOReader device yet now carries its Calibre tags, so Book information and anything that groups books by tag see them. Changing a tag updates the device on its next sync.',
        category: 'Sync',
      },
      {
        title: 'Calibre user plugins load again',
        body: 'With Calibre user plugins turned on, plugins added since v4.1.44 were saved where book import does not look, so a plugin like DeACSM never ran. They are registered in the right place on the next start.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.61',
    date: '2026-11-02',
    items: [
      {
        title: 'Your Kobo gets your newest place again',
        body: 'Some libraries had stored two saved places for the same book, and the server picked one at random when your Kobo synced, so a place saved on another device could be held back. The server now keeps the place it received last and removes the extra copy when it starts.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.60',
    date: '2026-10-31',
    items: [
      {
        title: 'Authors and Series open faster in big libraries',
        body: 'The Authors and Series lists now load a page at a time as you scroll, and the name and minimum book filters run on the server, so a large library no longer loads every entry before showing the list.',
        category: 'Library',
        link: { to: '/authors', label: 'Browse authors' },
      },
      {
        title: 'KOReader saves your place without timing out when Hardcover is on',
        body: 'With Hardcover sync turned on, each reading from KOReader or a Kobo waited on several Hardcover requests before the server answered, long enough on a Raspberry Pi for the plugin to report that the server took too long. The reading is now saved and answered first, and Hardcover gets it a moment later. Found and measured by @sgreadly.',
        category: 'Sync',
      },
      {
        title: 'A failed note or highlight change in the web reader can be retried',
        body: 'When editing or removing a note, or removing or recolouring a highlight, failed to save, the reader closed the box and said nothing. Now it tells you the change was not saved and keeps the note box or highlight menu open, so trying again sends the same change.',
        category: 'Reading',
      },
      {
        title: 'Colons stay in Send to eReader attachment names',
        body: 'With an attachment filename template set, a title like "Dune: Messiah" arrived as "Dune_ Messiah". The emailed name now keeps the colon, and other unsafe characters are still replaced. Reported by @LightSBM, fixed by @sgreadly.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.59',
    date: '2026-10-30',
    items: [
      {
        title: 'A removed KOReader device stops syncing, and you can bring it back',
        body: 'Removing a KOReader device used to leave it syncing your reading progress, and its storage reports failed with a server error. A removed device is now told it no longer syncs. To use it again, restore it from the Removed devices section, even after the Undo notice has gone.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Reading apps can tell EPUB and KEPUB downloads apart',
        body: 'A book with both formats showed two download links in apps like KOReader, and both read "epub". Each link in the catalog now names its format, so you can pick the one you want.',
        category: 'Sync',
      },
      {
        title: 'An Adobe .acsm ticket that did not import says what to check',
        body: 'When no plugin turned an .acsm ticket into a book, the ingest log told you to add a plugin you had already added. It now names the two usual causes: a plugin zip that was copied but never registered, and DeACSM without a finished Adobe activation.',
        category: 'Admin',
      },
      {
        title: 'UMASK now covers imported books',
        body: 'Setting UMASK only changed files the web app wrote, so books added by ingest still got open folder permissions. It now applies to ingest and the other background services too, and an invalid value is named in the service log.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.58',
    date: '2026-10-29',
    items: [
      {
        title: 'Merge duplicate copies from the new Duplicates page',
        body: 'The new Duplicates page could only dismiss a group. Now you pick the copy to keep, untick anything that is not really a duplicate, and merge the rest into it: formats the kept copy lacks are copied over and the other copies are deleted, after you confirm.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'Star ratings from your Kobo become your own rating',
        body: 'Rating a book on your Kobo used to go only to the Kobo Store, so it never reached your library. The stars you give on the device are now saved as your personal rating here. It works one way: a rating you set in the browser is not sent to the Kobo.',
        category: 'Sync',
      },
      {
        title: 'Deleting books no longer stalls a large library',
        body: 'Each delete used to rebuild the whole duplicate list, and a bulk delete did it once per book, which could leave the server unresponsive. A delete now refreshes only the duplicate groups the deleted books were in.',
        category: 'Library',
      },
      {
        title: 'The new reader counts a book as opened, like the classic reader',
        body: 'Opening a book in the new reader now records the open: it counts one reading session, and on a browser that shares its place an unfinished book shows as Currently Reading straight away instead of after the first page turn.',
        category: 'Reading',
      },
    ],
  },
  {
    version: 'v4.1.57',
    date: '2026-10-28',
    items: [
      {
        title: 'KOReader: a book you reset or deleted leaves the Reading tab',
        body: 'Opening a book once in KOReader kept it in the Reading tab for good, because KOReader still listed it in its history after Reset or Delete. A book with no progress left on the device now follows the server, so it drops out of Reading when the server has it as unread.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.56',
    date: '2026-10-27',
    items: [
      {
        title: 'Opening a book in the web reader keeps the place your Kobo or KOReader shared',
        body: 'Just opening a book in the browser used to save its first page as the newest place, so a further position from your e-reader was skipped and the book reopened near the start. The web reader now saves your place only once you turn a page, follow a link or pick a chapter.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.55',
    date: '2026-10-25',
    items: [
      {
        title: 'KOReader stays responsive when the library syncs on a weak network',
        body: 'An automatic library sync could hold KOReader\'s screen for up to 30 seconds per page on a slow connection, long enough for Android to say the app was not responding. Automatic syncs now give each request a few seconds, stop at the first slow one and try again about five minutes later. Sync now keeps the long limits. Needs the CWNG Sync plugin 4.1.55.',
        category: 'Sync',
      },
      {
        title: 'Arabic is translated across the new interface',
        body: 'About 600 Arabic strings were added or corrected, so far fewer screens fall back to English. Thanks to @sgreadly.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.54',
    date: '2026-10-24',
    items: [
      {
        title: 'Covers, the reader and library pages are fast on very large libraries',
        body: 'Looking up a book used one query that made the database read whole tables of authors, tags and series first. On a library of about 270,000 books a cover took around 4 seconds and opening the reader 20 seconds or more. Each part of a book is now loaded with its own indexed query: one book went from about 2.7 seconds to under 10 milliseconds, and a page of 60 books from about 3.5 seconds to about 90 milliseconds.',
        category: 'Library',
      },
      {
        title: 'The Save button in the PDF reader works in Firefox',
        body: 'Firefox blocked the download, so pressing Save in the PDF reader did nothing. It downloads the book again, from both Read now and Open without saving progress.',
        category: 'Reading',
      },
      {
        title: 'Shelf names keep their apostrophes on the classic shelf page',
        body: 'A shelf called "Children\'s Fiction" was shown as "Childrens Fiction" on the classic theme\'s shelf page. The name was always stored correctly, and now shows correctly too.',
        category: 'Library',
      },
      {
        title: 'Scheduled maintenance handles clock-change nights',
        body: 'A restart inside the scheduled-task window starts the tasks straight away. On the nights the clocks change, a window in the skipped hour never opened and the repeated hour counted twice. The window now opens once a day at the chosen hour in the server\'s time zone.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.53',
    date: '2026-10-23',
    items: [
      {
        title: 'Automatic metadata fetch fills in a missing series',
        body: 'When the source that matched a book has no series, a few of the series sources in your provider order are asked next, and only the series and its number are taken from a result that is the same book. Another source\'s spelling of a series you already have, such as "Dune Chronicles", now joins your existing "Dune" instead of starting a second series, and numbers such as 24.5 are no longer rounded down.',
        category: 'Library',
      },
      {
        title: 'Books with non-ASCII filenames upload again',
        body: 'A file named only in Chinese, Cyrillic or another non-Latin script, such as 龙蛋.epub, was reported as queued and then dropped before import. It now imports normally.',
        category: 'Library',
      },
      {
        title: 'Long series names wrap on book cards',
        body: 'A series name too long for one line under a book now takes up to two lines before it is shortened, with the series number still visible. Cards in a row stay aligned.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.52',
    date: '2026-10-22',
    items: [
      {
        title: 'A book downloaded to your Kobo opens where you left off',
        body: 'A book downloaded or re-downloaded to a Kobo used to open at the cover, showing 1%, even when you had read further in the web reader. Once the Kobo finishes downloading it, the next sync now sends your place, as long as Share my place is on for that Kobo and it has no newer place of its own.',
        category: 'Sync',
      },
      {
        title: 'A highlight or note that fails to save can be saved again',
        body: 'When saving a new highlight or note failed, the web reader said nothing and cleared your selection, so a typed note was lost. It now tells you the save failed and keeps the selection and the note, so you can try again.',
        category: 'Reading',
      },
      {
        title: 'Smart metadata mode keeps your title and description',
        body: 'Smart mode used to replace a title or description with a longer one from a metadata source, which often put a summary or study guide\'s details on the real book. It now only fills a title or description that is missing, the same way it already treats series, publisher, date, rating and cover.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.51',
    date: '2026-10-21',
    items: [
      {
        title: 'More than one account can skip the email address',
        body: 'The first user created without an email worked, but the second was refused as if the address were already taken. A blank email is now stored as no email, and existing installs are corrected at startup.',
        category: 'Admin',
      },
      {
        title: 'A quieter log with book sources on',
        body: 'With book sources enabled, the import queue job wrote two lines to the log every 5 seconds. Successful scheduled runs are now quiet at the default log level; failed or missed runs are still logged, and the DEBUG level shows every run.',
        category: 'Admin',
      },
      {
        title: 'Reporting a bug asks the right questions',
        body: 'A new bug report on GitHub walks you through a short form for your version, setup, device and logs. The report link in the Help menu still fills in your version, page and browser for you.',
        category: 'Under the hood',
      },
      {
        title: 'The docs site is current again',
        body: 'wiki.calibrewebnextgen.com now updates alongside the GitHub wiki whenever the guides change, and is linked from the README.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.50',
    date: '2026-10-20',
    items: [
      {
        title: 'Publication dates show the day you saved',
        body: 'In time zones west of UTC the book page showed the day before, and a year-only date showed as 31 December of the year before. The page now shows the date as you entered it.',
        category: 'Library',
      },
      {
        title: 'Fetched metadata reaches the book file',
        body: 'When fetch on ingest filled in only text, such as a description or publisher, the change stayed in the library and never reached the file or a Kobo that had already synced the book. It now does, like a fetched cover already did.',
        category: 'Library',
      },
      {
        title: 'Settings survive a version switch',
        body: 'Moving to an older version, or trying a newer one and coming back, used to erase settings that version did not know about. They are now kept and come back when you return.',
        category: 'Admin',
      },
      {
        title: 'Simplified Chinese is complete',
        body: 'Nearly 3,000 missing or unconfirmed Simplified Chinese entries are now translated, including reading states, account settings and book-source messages.',
        category: 'Under the hood',
      },
      {
        title: 'A square app icon for dashboards',
        body: 'Homepage, Heimdall and similar dashboards can use /static/CalibreWebNextgen-square.svg, which loads without signing in.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.49',
    date: '2026-10-19',
    items: [
      {
        title: 'Choose how a sleep-screen picture fits each reader',
        body: 'Image fit offers Automatic, Fill the screen and Show the whole image for each KOReader device. Automatic fills the screen when only a thin edge would be cropped. A change shows in the preview at once and applies on the next sync, with no re-upload.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'No more thin white bands on sleep screens',
        body: 'A picture that is nearly the screen\'s shape is now zoomed just enough to fill it, cropped evenly and never stretched. Pictures you already set are redone on the device\'s next sync.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Kobo sync no longer stalls with "database is locked"',
        body: 'Books with a reading position saved by the Kobo itself could fail every sync until the server restarted. Those positions are now recognised and left as they are.',
        category: 'Sync',
      },
      {
        title: 'KOReader sync data is cleaned up with deleted accounts and books',
        body: 'On older installs, saved KOReader progress could outlive the account or book it belonged to. The first start after updating repairs those tables and clears the leftovers.',
        category: 'Under the hood',
      },
      {
        title: 'Faster Kobo annotation sync',
        body: 'Highlight and note requests from a Kobo no longer re-check the database layout every time, so busy syncs do less work.',
        category: 'Under the hood',
      },
      {
        title: 'Installs from source on Windows',
        body: 'A source checkout now installs on Windows without a C compiler. LDAP login stays off there, as before.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.48',
    date: '2026-10-18',
    summary: 'Each device now keeps its own reading place unless you choose to share it. To keep your devices in step as before, tick Share my place for each one under Account → Devices.',
    items: [
      {
        title: 'Choose which devices share your reading place',
        body: 'Every Kobo, KOReader device and the web reader now has its own Share my place box, and it starts unticked, including for devices you already use. An unticked device keeps its own place and read status; ticked devices share the latest place with each other, including a move back.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Each e-reader gets back only its own highlights',
        body: 'When CWNG sends highlights to a device, it now sends only the ones made on that device. The web reader still shows every device\'s highlights and notes together, labelled by device. KOReader needs the updated CWNG plugin for this.',
        category: 'Sync',
      },
      {
        title: 'Pick the books each device keeps',
        body: 'On the Devices page, each KOReader device and each Kobo can follow your account setting, all visible books, My Library or chosen shelves. A device removes only its own delivered books when they leave its choice, and keeps its saved place, highlights and notes if the book comes back.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Set a sleep-screen picture for each KOReader reader',
        body: 'From Devices, set, preview, replace or remove a JPEG or PNG for a KOReader device on Kindle or Kobo. CWNG fits it to the reader\'s screen in grayscale, and the plugin applies it on the next sync. Removing it restores your earlier KOReader settings.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Select and edit many books in Table view',
        body: 'Press Select, tick rows or Shift-click a range, or use Select all to include every matching book. You get the same actions as the library grid, such as metadata editing, and books that fail stay selected so you can retry.',
        category: 'Library',
        link: { to: '/table', label: 'Open Table view' },
      },
      {
        title: 'Browse tags as a hierarchy',
        body: 'If Calibre is set to treat tags as a hierarchy, the New UI, Classic tags and OPDS now group them that way. A parent tag includes the books in its child tags, and All tags still lists each tag on its own.',
        category: 'Library',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'Send a book to your e-reader from its page',
        body: 'The book page now has a Send to e-reader button next to Read now. It opens the usual format and recipient form; the gear menu still has it too.',
        category: 'Reading',
      },
      {
        title: 'Open a PDF at a linked page',
        body: 'A reader link ending in #page=12 now opens the PDF on page 12 instead of page 1, so bookmarked pages work again. Other PDF viewer options such as #zoom=page-width and #search=word work too.',
        category: 'Reading',
      },
      {
        title: 'Name the files you email to an e-reader',
        body: 'Administrators can set a filename pattern, built from the book\'s metadata, for books emailed to a Kindle or other e-reader. Leave it blank to keep the current filename.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Catalan interface',
        body: 'Both interfaces are now available in Catalan. Choose it in your account settings.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Discover\'s source picker moved behind a gear',
        body: 'The Discover strip no longer shows its source menu every time. Click the gear next to Shuffle to change it. It still opens by itself if your saved source is gone.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'New covers show up when you go back to the library',
        body: 'After you change a cover, lists you already loaded now show the new one, and your scroll position and loaded pages are kept.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Changing only a title\'s capitals keeps the book file',
        body: 'On disks that ignore letter case (common on macOS, Windows and network shares), changing "trilogy" to "Trilogy" in a title deleted the book\'s file, so downloads failed. The file is now kept.',
        category: 'Library',
      },
      {
        title: 'Kobo sync no longer fails with "database is locked"',
        body: 'While a library maintenance task was running, a Kobo sync could fail at its last step and show Sync Failed. The sync now delivers its books anyway and records what it could not on the next sync.',
        category: 'Sync',
      },
      {
        title: 'KOReader shows your books while the first sync runs',
        body: 'The KOReader Library page now fills in batches as books are added during a first sync, instead of all at once at the end.',
        category: 'Sync',
      },
      {
        title: 'Volumes of a series stay separate on KOReader',
        body: 'Books with long titles that differ only near the end, such as Volume I and Volume II, got the same file name on the device and looked like one book. File names now carry more of the title, and renamed books keep their reading position and notes.',
        category: 'Sync',
      },
      {
        title: 'Kobo keeps your first reading report',
        body: 'The first time a Kobo synced a book, a Finished status or its reading time could be lost. Recently read now also orders Kobo books by when they synced, so a Kobo with a wrong clock no longer moves them out of order.',
        category: 'Sync',
      },
      {
        title: 'Faster Kobo downloads for large books',
        body: 'Books with updated metadata or a personal cover start downloading to a Kobo right away, because the rest of the file is no longer recompressed.',
        category: 'Sync',
      },
      {
        title: 'Imports never change the wrong book',
        body: 'If Calibre does not report which book an import added, the import now stops and keeps its file, instead of applying the new metadata and cover to the most recently changed book.',
        category: 'Admin',
      },
      {
        title: 'Convert Library sends EPUBs straight to kepubify',
        body: 'Converting to KEPUB no longer runs every EPUB through an extra conversion first, so it is faster and books keep their original look. When a conversion fails, the log now includes the converter\'s own output.',
        category: 'Admin',
      },
      {
        title: 'Interface fixes',
        body: 'Shelves show their first letters again in the collapsed sidebar, French settings fit phone screens, translated font selectors fit their columns in Safari, and shelf names with symbols in Classic display exactly as typed.',
        category: 'Under the hood',
      },
      {
        title: 'Leftover data from deleted accounts is cleared',
        body: 'Users deleted before v4.1.45 left their devices, KOReader positions and smart shelves in the database. The server now removes those on startup without touching other accounts. Source installs now need Flask 3.1 or newer; the Docker image already has it.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.47',
    date: '2026-10-09',
    items: [
      {
        title: 'Look something up in a book without losing your place',
        body: 'The book page now has a button with a glasses icon next to Read now. It opens the book without saving your position, moving it to Reading or sending progress to Hardcover, and the reader no longer shows a notice that covers its controls.',
        category: 'Reading',
      },
      {
        title: 'Know when a format conversion is done',
        body: 'When you convert a book from the Files section of its page, the page now says when the new format is ready, or shows the converter\'s error, and adds the file to the list without a refresh.',
        category: 'Library',
      },
      {
        title: 'Covers load from your browser cache on return visits',
        body: 'With Remember me on, covers were downloaded again on every visit because the login cookie kept changing. The cookie now stays the same while your session does, so the library opens faster.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Buttons work again in French and Italian',
        body: 'An apostrophe in a translation stopped some pages\' scripts from running, which broke the Hardcover match review buttons, the EPUB Fixer, cancelling scheduled tasks and saving a shelf\'s order. Translated text in page scripts is now handled safely.',
        category: 'Under the hood',
      },
      {
        title: 'Metadata edits reach the book file on network shares',
        body: 'On an NFS share with root squash, edits were saved to the library but not written into the book files a Kobo downloads. The metadata enforcer now runs as the app user, and if it still fails the log shows the real error.',
        category: 'Admin',
      },
      {
        title: 'Slovak is fully translated again',
        body: 'More than 700 strings added since the last Slovak update, from book sources to the statistics dashboards, now appear in Slovak.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
    ],
  },
  {
    version: 'v4.1.46',
    date: '2026-10-08',
    items: [
      {
        title: 'Pause a book without losing your place',
        body: 'Mark a book Did not finish or On hold from its page in either interface; your position, highlights, notes and reading history are kept. You can filter by these states in the library, Advanced Search, smart shelves and OPDS, and automatic device progress leaves a paused book paused until you resume it yourself.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Keep your own book ratings',
        body: 'Every signed-in reader can now give books their own half-star ratings in both interfaces, and those ratings drive Top Rated, rating filters and rating sorts without changing the Calibre metadata. In your account you choose whether to keep the library score visible, and household averages count only readers who choose to share.',
        category: 'Reading',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Write a private review of a book',
        body: 'Add, edit or delete a private review or note on any book\'s detail page, in the new interface and in Classic. Only your account sees it, and it stays separate from the library\'s shared description.',
        category: 'Reading',
      },
      {
        title: 'Find books from online catalogs without re-uploading them',
        body: 'Administrators can connect OPDS catalogs such as Project Gutenberg or Standard Ebooks under Admin → Book sources and choose who may use them. Those accounts get a Find books page to browse or search, pick an EPUB or PDF, and import it straight into the library with its metadata, with a receipt naming the book it created. It is off by default and changes nothing until an administrator turns it on.',
        category: 'Library',
        link: { to: '/find-books', label: 'Find books' },
      },
      {
        title: 'Search all your book catalogs at once',
        body: 'In Find books, choose All catalogs and type a keyword; results stay grouped by source so editions, languages and formats remain clear, and a source that fails gets its own retry. You can also open a catalog\'s book detail pages, in OPDS 1 and OPDS 2, before requesting the book, and OPDS 2 titles and authors follow your account language.',
        category: 'Library',
        link: { to: '/find-books', label: 'Find books' },
      },
      {
        title: 'Request books through your Usenet or torrent client',
        body: 'Book sources can now search a Newznab or Torznab indexer (with Prowlarr and Jackett presets) and import through SABnzbd, NZBGet, qBittorrent or Transmission. NextGen waits for the whole download, imports the finished EPUB or PDF through normal ingest, and leaves the client\'s files and seeding alone. Requests stay off by default and need an administrator\'s grant.',
        category: 'Admin',
        link: { to: '/admin/acquisition', label: 'Book sources' },
      },
      {
        title: 'Pick individual books from a multi-book download',
        body: 'When a finished download holds several EPUB or PDF books, it now waits for you to choose which ones to import, and you can request more from it later. Each pick gets its own receipt and follows the current approval rules, while the original download and its seeding are untouched.',
        category: 'Library',
        link: { to: '/find-books', label: 'Find books' },
      },
      {
        title: 'More download formats for book sources',
        body: 'Administrators can allow DRM-free MOBI books from individual download clients and shared OPDS catalogs; both settings start off. Torrent support now also covers v2 and hybrid torrent files and magnets through qBittorrent with libtorrent 2.0, hybrid files through Transmission, and v1 torrents with optional per-file hints that used to fail.',
        category: 'Admin',
        link: { to: '/admin/acquisition', label: 'Book sources' },
      },
      {
        title: 'Book requests keep the right edition and recover from busy clients',
        body: 'A requested book with the same title and author as one you own is now compared by its file, so a different edition imports separately instead of being skipped. An identical EPUB that was only repackaged opens the existing book with its highlights and reading position. Busy download clients, tracker errors and slow final-folder moves no longer leave requests stranded.',
        category: 'Admin',
      },
      {
        title: 'Drag books onto a shelf',
        body: 'In the new interface you can drag a book, or your whole selection, onto a shelf in the sidebar, which opens while you drag. Phones get a touch handle that also opens a shelf picker by tap or keyboard, and only the books that failed are retried. View settings has a switch to hide the handle if you never use it.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Select many books faster',
        body: 'In selection mode on the library, a shelf or a smart shelf, click one book and Shift+click another to select everything between them. Select all now applies your bulk actions to every matching book, including ones not yet loaded into the grid, for views up to 100,000 books.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Remove tags in bulk',
        body: 'Bulk Edit gains a Remove these mode: the selected books lose only the tags, authors, publishers or languages you name. On a tag\'s page the selection bar offers Remove tag directly, and a field the server rejects is now reported as failed instead of applied.',
        category: 'Library',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'Add many books to a shelf from the shelf itself',
        body: 'A shelf\'s page now has an Add books button that opens a searchable picker. Tick books across several searches and add them all at once; books already on the shelf are shown but disabled, and any that fail stay selected so you can retry.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Manage shelves and smart shelves from their own pages',
        body: 'The new interface has matching overview and settings pages for ordinary and smart shelves, with sharing, owner-only device sync and per-account OPDS visibility. Hidden built-in and shared smart shelves can be restored from the overview, and each sidebar list collapses on its own. Sharing your own shelves no longer needs permission to edit everyone\'s public shelves.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Book cards do more',
        body: 'A compact Actions button on each cover holds Read now, Edit, favorite and read status, without adding a row under the card. It shows on hover or focus on a desktop, stays reachable on touch screens, and opens as a sheet on a phone. The series line under a book now opens its series page, and a long series name is shortened on its own so the book\'s number stays visible.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Choose what feeds Discover',
        body: 'Pick a shelf or smart shelf as the source of your Discover picks; the choice is per account and applies to the new interface, Classic random previews and OPDS. If the source is empty or unavailable, the chooser stays reachable instead of falling back to the whole library.',
        category: 'Library',
        link: { to: '/discover', label: 'Browse Discover' },
      },
      {
        title: 'Export a filtered book list',
        body: 'Download every book matching your current view as a CSV or a one-book-per-line TXT list, from the View settings menu on the library page. Exports follow the same visibility and filter rules as the view, guard spreadsheet cells against formula-like text, and tell you when a list is too large instead of quietly cutting it short.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Browse your custom columns',
        body: 'The new interface can browse custom columns: tree-shaped columns show categories with book counts, and flat values such as Dewey classifications stay whole. Choose which columns are visible on your profile, shared by Classic, the new interface and OPDS, and choose whether a category\'s books appear after the list or inside it.',
        category: 'Library',
        link: { to: '/cc', label: 'Custom columns' },
      },
      {
        title: 'Show and sort by your custom columns',
        body: 'Choose which enabled custom fields appear on cards and in the table, with your own labels saved to your account. Administrators can let numeric and date columns sort the catalog, search and table, with empty values kept at the end. Custom dates now show their stored calendar day and leave empty dates blank.',
        category: 'Library',
        link: { to: '/table', label: 'Open Table view' },
      },
      {
        title: 'Filter authors and series by number of books',
        body: 'Set a minimum book count, together with name search, to hide single-book entries or find your larger collections on the Authors and Series pages.',
        category: 'Library',
        link: { to: '/authors', label: 'Browse authors' },
      },
      {
        title: 'Find a book\'s ISBN inside its file',
        body: 'The metadata editor in both interfaces can scan a book\'s stored EPUB, PDF or text file and suggest ISBN-13s with the surrounding text. Pick one to add it to the form, then save. Changing the value of an identifier a book already has, such as a mistyped ISBN, now saves too; before, a reload brought the old value back.',
        category: 'Library',
      },
      {
        title: 'Better automatic metadata on import',
        body: 'Fetching metadata no longer fails for every provider when a book\'s rating value is already in use, and it no longer applies the next volume of a numbered series, such as Vol. 13 for Vol. 12. Books with an "Unknown" author receive metadata again, and the cover picker tries a higher-resolution Kindle cover first.',
        category: 'Library',
      },
      {
        title: 'Recently Added and Recent Publications keep moving',
        body: 'These built-in smart shelves stopped at the date the server started; they now show the last 30 days and the last two years as time passes. A date you set yourself is kept, and a built-in shelf that syncs to a Kobo keeps its date so books don\'t vanish from the device. Rules the new interface can\'t edit are now shown and kept instead of lost.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Nordic alphabets sort correctly',
        body: 'Swedish and Finnish Å, Ä and Ö, and Danish and Norwegian Æ, Ø and Å, now come after Z in catalog sorts and letter filters across the new interface, Classic and OPDS, following each reader\'s language.',
        category: 'Library',
      },
      {
        title: 'More fonts in the EPUB readers',
        body: 'Both EPUB readers now offer Literata. Administrators can also upload TTF, OTF, WOFF or WOFF2 fonts once under Reader fonts for everyone on the server; each reader\'s choice is remembered and uploaded fonts survive upgrades. Administrators can also set the starting body and display fonts for new accounts in Admin → Configuration.',
        category: 'Reading',
      },
      {
        title: 'Footnotes behave as the publisher intended',
        body: 'EPUB footnotes in the new interface now follow the book\'s own hide and reveal styles, and Go to note shows the note even in another chapter or at a large text size. Long note popups can be scrolled with the keyboard.',
        category: 'Reading',
      },
      {
        title: 'Look something up without moving your place',
        body: 'Lookup mode opens a book without changing your saved position or reading status. Separately, you can remove a book from Currently Reading, which keeps its positions, history and annotations.',
        category: 'Reading',
      },
      {
        title: 'Selecting text as a synced book opens no longer jumps away',
        body: 'When a book\'s latest position came from KOReader or a Kobo, selecting text or tapping a highlight on the first page now keeps you there, and the synced position is offered as Resume at N% from another device.',
        category: 'Reading',
      },
      {
        title: 'Speed readers and text-to-speech apps sync with your other devices',
        body: 'KOSync apps that track your place as words, rather than a KOReader or web-reader position, now sync positions to the exact sentence and exchange highlights, notes and bookmarks with KOReader, the web reader and Kobo. A passage that can\'t be found is kept rather than guessed, and words are shared only with accounts allowed to read the book. A client that kept no copy of an OPDS download can also sync it by its Calibre book id.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Pair a Kobo or KOReader' },
      },
      {
        title: 'KOReader stays responsive in Library mode',
        body: 'Turning on Library mode with a large library used to freeze KOReader until Android called it unresponsive. The list now loads in small pages with a progress notice; update the plugin from your server after upgrading.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Pair a Kobo or KOReader' },
      },
      {
        title: 'KOReader can pull back its own saved position',
        body: 'After clearing KOReader\'s history and reinstalling the plugin, Pull progress left the book at the start. It now restores the saved position whenever the book has none on the device, and asks first before replacing a different local position.',
        category: 'Sync',
      },
      {
        title: 'Match KOReader books by filename',
        body: 'An optional Advanced setting lets converted or metadata-edited sideloaded copies sync progress and highlights when they keep the library or download filename. Matching by file contents remains the default.',
        category: 'Sync',
      },
      {
        title: 'Kobo sync works again for positions with a time zone',
        body: 'Since v4.1.45 some libraries hit a server error on every Kobo sync; it is fixed. New accounts now sync only selected shelves by default, with guidance on the account page, while existing accounts keep their setting.',
        category: 'Sync',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Calibre Web Companion signs in again',
        body: 'Apps that sign in by reading the login page, such as Calibre Web Companion 2.3.1 and the current F-Droid build, failed with "CSRF token not found" after the new interface became the default. They work again.',
        category: 'Sync',
      },
      {
        title: 'Calibre desktop can connect to your server',
        body: 'An optional, managed Calibre content server can run alongside the web interface, with its own credentials or an explicit anonymous mode. It is off by default, pauses while conversion or restore owns the library, and does not yet support split libraries.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Tag imported books by their folder',
        body: 'Administrators can have ingest add a book\'s subfolder name to its tags or to a compatible custom column, keeping existing values. The first folder is used by default; all nested folders is optional.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Conversion offers only what your Calibre can do',
        body: 'The convert options now list only formats your installed Calibre plugins support, including user-installed ones such as KFX, and both interfaces check requests against the same list. Large PDFs get conversion time in proportion to their page count, and ACSM tickets now run your installed Calibre import plugins before ingest.',
        category: 'Admin',
      },
      {
        title: 'Convert Library and the EPUB Fixer are more dependable',
        body: 'Convert Library and ingest no longer delete each other\'s files, cancelling stops the running conversion, and a killed run no longer blocks later ones until a restart; the EPUB Fixer gets the same lock fix. The fixer also removes Amazon conversion markers without deleting content, keeps stylesheet encoding correct, and repairs commented-out XML declarations that left blank pages on a Kobo.',
        category: 'Admin',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Point readers to your own support page',
        body: 'Administrators can replace the project\'s reporting and donation links with a library support address, or hide them. Documentation and What\'s New stay available, and existing installs keep their current links.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Name OPDS downloads your way',
        body: 'A filename template for OPDS downloads, set in either admin interface, can use metadata, custom columns and conditional separators so one template fits both series and standalone books. Clearing it restores the old names; web downloads and Kobo sync keep theirs.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Sign-in and access controls',
        body: 'View restrictions can now use yes-no and fixed-list custom columns, with yes-no rules telling Yes, No and empty apart. OPDS search now applies the signed-in reader\'s own restrictions. A generic OIDC provider can be configured from GENERIC_OAUTH_* environment variables, so its secret never goes into the database.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Safer admin pages',
        body: 'Usernames, book titles and other text shown on the Tasks page, and smart-shelf names in Classic headings, now display as plain text and can no longer run as code. Single-book EPUB repairs now require an administrator.',
        category: 'Admin',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Faster library pages and restarts',
        body: 'Covers are cached by the browser again instead of downloading on every visit. A large library no longer delays startup while old half-written covers are cleaned up; that now happens in the background after the server is up.',
        category: 'Under the hood',
      },
      {
        title: 'Account and display touches',
        body: 'You can rename your account to a different letter case. Book details can hide the original imported filename, a per-account setting, and Stats & Activity now follows your account language.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Container and install fixes',
        body: 'Containers started with a non-root user now finish setup, and Docker\'s general cache now lives in /config/cache. Bare-metal installs no longer log every line twice, and Windows and macOS processor names no longer trigger a false architecture warning.',
        category: 'Under the hood',
      },
      {
        title: 'Consistent names and clearer labels',
        body: 'Classic now says Smart shelves and Tags, matching the new interface, in every language. Count badges are readable in the light theme, and Classic metadata and search controls have clear names for screen readers.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.45',
    date: '2026-09-29',
    items: [
      {
        title: 'See which shelves a book is on from its cover',
        body: 'Book covers in the new interface now carry up to two shelf names in the corner, with a "+N" tag for the rest, so you no longer have to open Add to shelf to find where a book is filed. You see only your own shelves and public ones, and a shelf\'s own page leaves its tag out. View settings → Show shelf tags turns them off, and it is the same setting as the classic grid\'s, so both views agree.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Search by your custom columns',
        body: 'Advanced search in the new interface now has a field for every custom column you can see: a range for numbers and dates, Yes/No/Empty for yes-no columns, the column\'s own values for fixed lists, a star count for ratings and "contains" for text. Your criteria stay in the page address and in a saved default library view.',
        category: 'Library',
        link: { to: '/search', label: 'Open search' },
      },
      {
        title: 'Magic shelves can follow recently updated books',
        body: 'Last Modified now sits next to Date Added and Publication Date in the magic shelf rule builder, including "in the last N days". A shelf of books updated in the last 30 days keeps itself current, which suits web serials re-fetched as new chapters arrive. Any change to a book\'s metadata, cover or files counts, so a bulk edit moves every book it touches into such a shelf.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Reading in the browser updates Hardcover',
        body: 'With Hardcover sync on and your own API key set, your place in the web reader now reaches Hardcover as you read, just as a Kobo or KOReader\'s does. A book you finish at 99% or more is now marked Read there instead of staying on Currently Reading.',
        category: 'Reading',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'A page turn while a book opens no longer loses your synced place',
        body: 'When a book had a Kobo or KOReader position, turning a page in the first seconds after opening it in the web reader used to save the start of the book as your place. Early page turns now wait for the jump to your synced position. If you pick a chapter, link, highlight or search result in that time, the reader keeps your choice and offers the synced position instead.',
        category: 'Reading',
      },
      {
        title: '"Recent" puts what you are reading first again',
        body: 'The Library\'s Recent order was treating finished books as "reading", so a long reading history pushed everything unread far down. A finished book now takes its date-added place with the rest, and starting it over brings it back to the top. If you keep read status in a Calibre Yes/No column, that column decides what counts as finished.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Edit metadata is one click away on the book page',
        body: 'The new interface\'s book page showed Edit cover in its button row and hid Edit metadata in the gear menu. Anyone who can edit a book now gets Edit metadata in the row, with Edit cover in the gear menu and the metadata editor. A reader who can only change their own cover still sees Edit cover in the row.',
        category: 'Library',
      },
      {
        title: '"Edit default view" opens on your saved view',
        body: 'It used to open an empty search form, so changing one thing meant rebuilding the whole view.',
        category: 'Library',
      },
      {
        title: 'Force a full Kobo sync from the new interface',
        body: 'The button that makes your Kobo receive your whole library again was left behind on the classic profile page when Kobo pairing moved. It now sits under the Stock Kobo sync URL on the devices page, asks before it does anything, and your Kobo gets every book on its next sync.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Moving your library no longer makes Kobos download their books again',
        body: 'Copying a library to a new disk without keeping file times, or moving the server to a new address, used to mark every book on a Kobo as changed, so the Kobo downloaded each one again. Books you have really edited, a new cover included, still update on the device.',
        category: 'Sync',
      },
      {
        title: 'Books without a publication date stay put on your Kobo after a server move',
        body: 'Undated books were described to Kobo slightly differently depending on the server\'s Python version and operating system, so moving an install (say, from a source install to the Docker image) made every Kobo re-download them and lose its place. Dates are now written the same way everywhere, and a Kobo that synced with the older form keeps its books.',
        category: 'Sync',
      },
      {
        title: 'KOReader stays responsive while books download',
        body: 'Collecting several books sent from the website, or turning on Library mode, used to download one file after another while KOReader ignored taps, which on Android looked like "KOReader isn\'t responding". KOReader now reads taps between downloads, and Library mode saves its progress every few books so a restart does not start over. Turning Library mode on leaves your home folder alone, and turning it off restores the settings setup changed.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Remove several files from a KOReader device in one sync',
        body: 'Marking multiple files for removal on the devices page used to take one sync per file. The sync plugin now works through the whole queue at once, up to 50 files per sync, and a file the device declines to remove no longer holds up the others.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'E-readers set up by copying the KOReader folder count as separate devices',
        body: 'Copying KOReader\'s settings from one e-reader to another also copied its sync ID, so the server merged the two and each skipped the other\'s reading progress. The sync plugin now notices when its settings came from another e-reader and gives it its own ID. Readers copied before this update still share one: delete the ["device_id"] line from koreader/settings.reader.lua on one of them.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'An e-reader moved to another account works there',
        body: 'A Kobo or KOReader device used with one account and then paired to another on the same server was refused by the new account, so Send to device, its device page and removing books from it all failed. Each account now gets its own entry for the reader, and switching back finds the first account\'s entry with its name and history intact.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Tidier devices pages',
        body: 'The top bar no longer scrolls away on the devices pages, and Pin sidebar now sits at the foot of the sidebar instead of leaving an empty slot in the collapsed desktop view. Paging through a device\'s library keeps your place, landing you at the top of the device card.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'KOReader and OPDS sign-ins slow password guessing without locking out your devices',
        body: 'A device or app that keeps sending different wrong passwords is refused for a minute after three, while a device stuck on an old password just gets "wrong password", never a lockout. Your other devices, app-password sign-ins and a right password from your home network keep working straight away, and one misconfigured OPDS app no longer holds up the account\'s others.',
        category: 'Sync',
      },
      {
        title: 'Slovak is complete, and Russian reads further',
        body: 'Every remaining Slovak string is translated, including the new interface, My Library, smart shelves, Kobo and KOReader pairing, the cover designer and the admin pages, and existing Slovak wording now matches Calibre-Web-Automated\'s, fixing typos and missing diacritics. Russian gained more translations too.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Local accounts can sign in to the new interface when LDAP is down',
        body: 'The new interface\'s sign-in now falls back to the stored local password when the directory rejects the account or cannot be reached, as the classic sign-in page already did, so an administrator is not locked out during a directory outage.',
        category: 'Account',
      },
      {
        title: 'Sign-in and Kobo sync survive a rate-limiter outage',
        body: 'With the rate limiter using Redis or Memcached, an outage of that store made every Kobo sync fail with "too many requests" and refused web sign-ins. The limits now carry on in the server\'s own memory until the store comes back, so everyone can still sign in and repeated wrong passwords are still slowed down.',
        category: 'Under the hood',
      },
      {
        title: 'Deleting a user removes everything kept for that account',
        body: 'An account\'s e-readers and browsers, KOReader reading positions, magic shelves, favourites, personal covers, cover designs, linked sign-in providers and notices used to stay behind after the user was deleted. They now go with it, as do public shelves the user owned. Deleting a book also removes the delivery records for its highlights on each e-reader.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Adding a book to a user\'s library confirms it where you clicked',
        body: 'On User administration the confirmation used to appear at the top of the page, off-screen by the time you had scrolled to that user\'s card, so the add looked silent. It now shows next to the "Add book to this library" button in that card.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Point a non-Docker install at its Calibre library again',
        body: 'On Windows or bare-metal installs, the library location on the Database Configuration page was read-only and its folder button did nothing, so a first run could not be set up. You can now type or browse to the path everywhere except inside the container, where the startup scan picks the library, unless DISABLE_LIBRARY_AUTOMOUNT=true is set.',
        category: 'Admin',
      },
      {
        title: 'Admin settings saves behave after an error',
        body: 'A settings page that fails validation no longer schedules a finished KEPUB repair or backfill to run again. And after the server recovers from a database error, saving settings works again without a restart.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Choose which proxies the server trusts',
        body: 'The server now believes forwarded client addresses and schemes only from this host, private networks and Tailscale; most setups need no change. If your proxy reaches the server from a public address, such as Cloudflare forwarding straight to the container, add it to the new TRUSTED_PROXY_NETWORKS setting, or set it to * to trust every peer as before. The log names any peer whose proxy headers are ignored.',
        category: 'Under the hood',
      },
      {
        title: 'Books replaced by a sync tool appear on their own',
        body: 'Tools such as rsync, Syncthing and NAS sync apps replace the library database with a new file, and the server kept reading the old one until someone chose "Reconnect Calibre Database". The server now notices the new file within a few seconds and switches to it.',
        category: 'Under the hood',
      },
      {
        title: 'No more garbled dashes and accents in imported titles',
        body: 'With the Kindle EPUB fixer on, a book whose metadata held a lone em dash or copyright sign could be saved as "Ghostâ€”Spectres", and aggressive mode could turn "Café" into "Caf√©". This text is now read correctly. Books already imported this way keep the damaged text until you fix the title or import them again.',
        category: 'Under the hood',
      },
      {
        title: 'Split libraries import cleanly',
        body: 'With book files stored apart from the library database and KOReader sync on, importing a book logged a "no such table: books" error, left an empty metadata.db in the book folder and skipped KOReader sync checksums until the next restart. Imports now find the right database, and the empty metadata.db left by earlier imports is safe to delete.',
        category: 'Under the hood',
      },
      {
        title: 'Long-running servers stop creeping towards "too many open files"',
        body: 'Each background task (thumbnails, cleanup, KEPUB repair, annotation backup and sync, conversions) opened database connections that stayed open until a restart. Each task\'s connections now close when it finishes.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.44',
    date: '2026-09-26',
    summary: 'Your own selection inside a shared library, a page for every reading device, and Kobo and KOReader sync that keeps your books, places and highlights.',
    items: [
      {
        title: 'Updating the server no longer re-sends your whole library to a Kobo',
        body: 'The first sync after an update used to announce every book as new, so each Kobo downloaded its library again and lost its place in every book. Each Kobo now keeps the books it already has, including after it loses its sync token, when a magic shelf changes, and with several Kobos on one account. Only books added, edited or deleted since the last sync arrive, plus any an older version announced but never delivered.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Large Kobo libraries finish syncing',
        body: 'Kobo libraries no longer stop adding books after the first sync page, and a reader already missing books gets them on its next sync without a reset. A Kobo that was unplugged from a computer or offline for more than a week keeps its downloaded books, and a factory-reset Kobo receives every saved reading position. A failed KEPUB conversion, a busy database or an interrupted response now stays retryable instead of stopping later books or sending unchanged ones again.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Pick up on the same page between KOReader and the web reader',
        body: 'When your Kindle or other KOReader device holds the same EPUB the web reader shows, each now opens at the exact place you stopped on the other, not just the same percentage. Moving from a Kobo to KOReader lands on the sentence where you stopped when the server can prove the match, and Project Gutenberg books now convert too. Otherwise the hand-off stays a percentage, and the furthest position still wins.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'KOReader keeps reporting your place after another device saves one',
        body: 'On a server with a time zone set, a position a device pulled carried a time several hours in the future, so a Kindle or other KOReader device stopped reporting its place for hours after the web reader or a Kobo had saved one. The time is now the moment the position was saved.',
        category: 'Sync',
      },
      {
        title: 'Keep your own selection inside a shared library',
        body: 'Each account can now keep its own selection of books while the server still holds one copy of every file. Upgrading changes nothing: accounts stay on the global library until someone switches, and switching starts with every book that account can already see. Shelves, search, OPDS and Kobo sync follow the selection; it decides what an account sees by default, so use allowed and denied tags to actually keep books away from someone.',
        category: 'Library',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Browse everything on the server from Global Library',
        body: 'Accounts allowed to browse the whole archive get a Global Library section, including recent additions you don\'t have yet. Every card opens the full book details with its real cover and an Add to my library action, without showing personal reading state for books you removed.',
        category: 'Library',
        link: { to: '/global', label: 'Browse the Global Library' },
      },
      {
        title: 'Remove books from your library without deleting them',
        body: 'In My Library mode, Remove from my library is now the main bulk action, including on shelves, and it deletes nothing from the global library. Your highlights, notes, bookmarks and progress stay, so adding the book back picks up where you left off. The confirmation says what happens on each reader: a Kobo removes the book on its next sync, while KOReader and OPDS keep copies already on the device.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'See what each of your reading devices knows',
        body: 'Every Kobo and KOReader device, and the browser you read in, now has its own page for highlights, notes, dog-ears, reading positions and the books it last reported. Large inventories load 200 books at a time, the pages are easier to scan on phones, and a failed rename or removal explains itself and can be retried. All your browsers share one Browser source, kept apart from physical e-readers.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Try My Library for every account, with a real Undo',
        body: 'A card on User administration switches every account except Guest to My Library in one step, after explaining that each starts with every book it can already see. Undo restores the previous modes exactly, and an interrupted setup can be resumed, retried or undone. Administrators can also switch one account at a time or add a specific book to a managed account\'s selection.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Share books through a public shelf',
        body: 'A public shelf now shows its books to everyone who can see it, in the web view and over OPDS, whether or not they have those books in their own library. Readers can open, read and download shared books without adding them first, while content restrictions and reading and download permissions still apply. Adding a book to someone else\'s public shelf puts it in the shelf owner\'s library, not yours.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Pair a Kobo or KOReader from the new interface',
        body: 'The devices page can generate, copy, check and revoke your private Kobo sync address, walk you through setting up each kind of device, and show when it last checked in. A KOReader e-reader connects with a short code or QR link you approve on the website, or with a plugin download already set up for your account, so nobody types a password on the e-reader. Both setup guides are linked from there.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Pair a Kobo or KOReader' },
      },
      {
        title: 'Browse your whole library on KOReader',
        body: 'With KOReader sync on, the e-reader gets a CWNG library home made for big libraries: Reading, Recent, Shelves, Authors by surname and Series, with search that ignores accents. Every book appears in KOReader\'s cover grid and downloads when you open it, read status follows the book both ways, and a book sent from the website waits first in Recent. Shelves marked for e-reader sync become KOReader collections, kept separate for each account.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Pair a Kobo or KOReader' },
      },
      {
        title: 'Send books to, and remove them from, a specific e-reader',
        body: 'Queue a book to a KOReader device from its detail page and it arrives on the next sync in the best format that reader can open, without leaving a duplicate; a book it cannot open is refused when you queue it. Devices running the sync plugin report the books they hold and their free space, so the devices page can list them, refuse a book that will not fit and ask for an exact file to be deleted. A book missing from a report is never treated as a deletion.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage devices and browsers' },
      },
      {
        title: 'Highlights travel between the web reader and KOReader',
        body: 'A highlight or note made in the web reader or on another e-reader is drawn on the same words in KOReader, and one made in KOReader appears in the web reader. Edited notes arrive without being overwritten, a highlight deleted on the e-reader stays deleted, and one whose text no longer matches is left unplaced rather than landing on the wrong words. This now works in many more calibre-converted and retail EPUBs.',
        category: 'Sync',
      },
      {
        title: 'Replace the old KOReader plugin with cwngsync',
        body: 'The KOReader companion plugin is now cwngsync.koplugin. It copies your existing settings on first start and refuses to run while the old cwasync.koplugin folder is still there, so remove that folder and restart KOReader. Devices that only push reading progress now appear on the devices page too.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Pair a Kobo or KOReader' },
      },
      {
        title: 'KOReader pairing and account switching behave',
        body: 'Pairing now waits out a slow server for as long as the code is valid, explains a failure in plain words, shows an https server\'s address correctly and ends on the library. Moving an e-reader to another account sets the first account\'s books aside with their positions and notes, and brings them back if you reconnect. Messages on the library home fit a Kindle screen, and a rejected sign-in now tells the device to sign in again.',
        category: 'Sync',
      },
      {
        title: 'Choose where to resume',
        body: 'When a book has several saved places, the web reader lists each browser, Kobo, KOReader device and configured Storyteller source with its position and how recent it is. It can open at a Kobo\'s or KOReader device\'s exact spot when it can verify the book, falling back to the synced percentage, and previewing another source never moves that device. Books still open promptly when that check is slow, including on plain-HTTP home servers.',
        category: 'Reading',
      },
      {
        title: 'Your furthest place wins on every device',
        body: 'Reading positions are kept for each Kobo, KOReader device and browser, and simultaneous syncs keep the furthest real position instead of letting a delayed lower percentage win. KOReader no longer moves a Kobo back to an earlier page, a fresh download no longer resets a real position to the cover, and opening a book and closing it without reading sends nothing.',
        category: 'Sync',
      },
      {
        title: 'Kobo highlights survive re-downloads and re-conversions',
        body: 'Re-downloading a book on a Kobo no longer wipes its highlights, and a book is no longer sent again just because it was downloaded. When a book is re-converted, its highlights and your reading position follow the text into the new file. Older highlights without a saved type or text no longer stop a book from finishing its sync, and highlights from a Kobo or KOReader are credited to that device instead of Unknown device.',
        category: 'Sync',
      },
      {
        title: 'Keep Kobo highlights complete when CWNG takes charge',
        body: 'CWNG can now capture a Kobo\'s complete annotation set and become the safe source for that book without a manual database edit. Incomplete, oversized, malformed or conflicting sets stay retryable or continue through Kobo, instead of being acknowledged as saved, replaced with an empty set or allowed to overwrite newer highlights.',
        category: 'Sync',
      },
      {
        title: 'More control over what reaches a Kobo',
        body: 'Kobo owners can resend one book to their own device from the classic account page, and doing so no longer makes every other account\'s Kobo download it again. Books marked read through a configured Calibre custom column arrive on the Kobo as Finished, and finishing one on the Kobo updates that column. Changing your personal cover no longer makes a Kobo download the book again.',
        category: 'Sync',
      },
      {
        title: 'Marking a book read updates Hardcover',
        body: 'With Hardcover sync on and your own API key set, marking a book read from the book page, bulk edit or the KOReader plugin marks it Read on Hardcover, and books with only a Hardcover ID now move to Read when a Kobo or KOReader finishes them. Administrators can turn off the automatic Hardcover ID crawler on its own, and it no longer piles up duplicate match reviews for the same book.',
        category: 'Sync',
      },
      {
        title: 'Footnotes open in place',
        body: 'On iPhone and iPad, tapping a footnote marker in the web reader used to replace the book with the library page. Footnotes now open in a panel you can dismiss, with a Go to note action; other in-book links move to their target, and external links open in a new tab.',
        category: 'Reading',
      },
      {
        title: 'The table of contents shows every level',
        body: 'Books with parts, chapters and sections now list every level, indented under its parent, and a section entry opens that section rather than the start of its chapter. Entries in converted Project Gutenberg books now respond to clicks.',
        category: 'Reading',
      },
      {
        title: 'Reading settings stay put from chapter to chapter',
        body: 'Font size, line height, margins and theme chosen while reading no longer snap back at the next chapter, and changing them keeps you on the same passage. Opening a saved highlight or synced position lands on the right page straight away, and appearance sliders no longer turn pages when you use the arrow keys.',
        category: 'Reading',
      },
      {
        title: 'Highlighting works better in both web readers',
        body: 'Selecting text opens the highlight controls in Safari, every saved highlight and note has an Edit action in the drawer, and highlights from different devices on the same passage stay separate. Clearing a note works the same way in both readers, and Kobo highlights open at their saved place or say Location unavailable when it cannot be found.',
        category: 'Reading',
      },
      {
        title: 'Spot books with saved highlights at a glance',
        body: 'A book\'s Highlights button now shows how many highlights and notes you have there. Books with none keep the same quiet button, without a distracting zero.',
        category: 'Reading',
      },
      {
        title: 'Your library opens on what you have been reading',
        body: 'The library now opens on Recent: books you have been reading, newest first, then everything unread in the order it was added. Reading in the web reader, on a Kobo or in KOReader counts, so a book you pick up on one device moves to the top on the others. Recent is also offered on shelves, author and tag pages and in Global Library, and a sort you choose yourself is remembered and still wins.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Design a cover for books that arrive without one',
        body: 'The cover picker has a Design a cover panel that builds a typographic cover from the book\'s title, series and author, with every arrangement, colour and lettering Calibre\'s own generator offers and a preview of each choice. Save your own designs under a name, rename, reorder or delete them, hide shipped or shared ones, and administrators can publish a design to the whole library. An opt-in admin setting gives newly imported books without a cover a designed one automatically.',
        category: 'Library',
      },
      {
        title: 'Choose your own cover without changing everyone else\'s',
        body: 'Each reader can upload a cover, paste an image link or pick one in the cover picker as their own, and it appears only in their views and e-reader deliveries. The cover editor has a Library cover / My own cover switch, and administrators still control the cover everyone else sees.',
        category: 'Library',
      },
      {
        title: 'The cover picker finds more covers and says why a source failed',
        body: 'Every source is now asked by title and author rather than ISBN alone, and a source that rejected its key, ran out of quota or blocked the request says so instead of showing No results. Image links from hosts such as Wikimedia and Google Images now work, and setting a cover no longer fails with "not a valid image file" when the book\'s folder belongs to another user.',
        category: 'Library',
      },
      {
        title: 'A book page that leads with its actions',
        body: 'Read now, Favorite, Add to shelf and a More actions menu now sit at the top of the book page, long descriptions show five lines with Show more, and formats live in a Files section at the bottom. On phones the description comes before the controls, and book cards are just the cover and title again. Read now opens the EPUB when a book has one.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Write polished book descriptions without raw HTML',
        body: 'The new interface\'s description editor has formatting controls for emphasis, headings, lists, quotes, code and links, plus an HTML source toggle with a live preview. Pasting a blurb from the web keeps its paragraphs and lists while dropping the styling clutter.',
        category: 'Library',
      },
      {
        title: 'Add bulk metadata without erasing what is already there',
        body: 'Bulk editing Tags, Authors, Publishers or Languages now defaults to Add to existing, keeping each selected book\'s current values. Replace existing is still available and warns how many books will lose values before it goes ahead, and a bulk edit that only partly succeeds now names the books that failed.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Sort and select on shelves',
        body: 'Shelves in the new interface have a sort menu for title, author or date, and Manual order stays the default without ever rewriting your arrangement. Select mode brings the catalog\'s bulk actions to regular and smart shelves, and shelf counts in the sidebar stay in step when books are archived, hidden, merged or deleted elsewhere.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Smart shelves sort by custom columns and keep their rule groups',
        body: 'Smart shelves can be sorted by the numeric and date custom columns an administrator chooses. A smart shelf built with rule groups in the classic editor now opens and saves correctly in the new editor, which can add and remove groups itself, and smart shelves update as soon as your library selection changes.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Advanced searches survive going back',
        body: 'Advanced Search keeps its criteria in the page address, so opening a result, going back or reloading runs the same search, and you can bookmark it. A Yes/No custom column you did not touch no longer hides books from every search, and adding classic search results to a shelf now includes matches beyond the first page.',
        category: 'Library',
        link: { to: '/search', label: 'Open search' },
      },
      {
        title: 'Browse hierarchical custom columns as a tree',
        body: 'In the classic interface and over OPDS, a custom column value like Computers.DB.Oracle now appears under Computers, then DB, then Oracle, and opening a level lists everything filed beneath it. Each such column gets its own sidebar entry, which you can switch off on your profile page; values that merely contain a dot, like Dewey 778.3, stay flat.',
        category: 'Library',
      },
      {
        title: 'Remove a book\'s last file without losing the book',
        body: 'Both interfaces can now delete a book\'s final format while keeping its metadata, shelves and reading state, ready for a replacement file later. Deleting books now reports what actually happened, leaving only the books that failed selected so you can retry them.',
        category: 'Library',
      },
      {
        title: 'Pin the sidebar, and scroll large libraries smoothly',
        body: 'Pin the desktop sidebar to keep it expanded across pages and reloads, or unpin it to expand on hover. Newly loaded pages appear at once, off-screen rows and covers cost nothing, and loading icons and the Help notice no longer keep the browser busy on every page. Long annotation lists, the author and tag browser and the reader\'s progress bar are smoother too.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'The library grid keeps full rows',
        body: 'The catalog no longer gets stuck showing one oversized book per row in Safari or after a hard refresh. On phones and tablets, a cover you only touched while scrolling no longer stays lit or flashes grey.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your view choices follow your account',
        body: 'Reading-status badges can be hidden with Show Reading tags in the library\'s View settings. Discover visibility, hidden-book visibility and the Read/edit row on each card now follow your account across browsers, while guest browsing keeps them in the browser.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'My Library stays consistent',
        body: 'A refused bulk removal now says why, removed books no longer reappear when you return to a saved catalog page, and simultaneous removals cannot empty an administrator-managed account. Adding a book to a shelf or uploading it adds it to your library first, and the two library modes are called The global library and My Library everywhere. Scripts can add or remove up to 200 books from My Library in one request.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Hot Books no longer erases download history',
        body: 'Opening Hot Books as an account that could not see every book deleted other accounts\' download records for those books. The page and its OPDS feed now leave those records alone, show full pages with the right page count, and the OPDS feed pages correctly.',
        category: 'Library',
      },
      {
        title: 'Imports handle more files correctly',
        body: 'Supported formats with uppercase extensions such as Book.EPUB are imported, and a title sort that only repeats the title now follows your sorting rule, so The Donkey files under D. Polling ingest finds new books on Docker Desktop and network mounts, and failed ACSM and LCPL fulfilments reach the recovery backup with guidance on what to do next.',
        category: 'Library',
        link: { to: '/upload', label: 'Go to Upload' },
      },
      {
        title: 'Controls match what you are allowed to do',
        body: 'Viewer-only and download-only accounts now behave the same in both interfaces, and the new interface hides download, edit and delete controls from accounts that cannot use them. Deleting books or formats requires both Delete books and Edit books, the Duplicates link appears for the people who can use it, and a locked cover can no longer be replaced from the new interface.',
        category: 'Library',
      },
      {
        title: 'Library polish on phones and keyboards',
        body: 'The selection bar no longer hides the last books or the metadata form on phones, short tag lists stay fully visible, long identifiers wrap instead of scrolling the page sideways, and Unarchive selected only unarchives. Book pages offer only shelf changes you can make, the shelf picker no longer covers download links, and text files scroll with the keyboard again.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'The new interface opens by default',
        body: 'Every browser session and sign-in now opens the new interface, including reverse-proxy single sign-on setups, and a login link carries you to the page you asked for. Classic is now a fallback for the current session only: the permanent switch has left the account menu and old saved Classic choices are cleared. Browsers that cannot run the new interface still fall back to Classic.',
        category: 'Account',
      },
      {
        title: 'Sign-in works in more setups',
        body: 'LDAP accounts can sign into the new interface, including on their first visit, and sign-in checks credentials more strictly. Turning single sign-on off no longer hides the password form and locks everyone out, and the new interface works behind proxy chains and TLS-terminating proxies that used to break sign-in or saving.',
        category: 'Account',
      },
      {
        title: 'Protect sign-in without locking out the right reader',
        body: 'New interface login, registration, magic-link and password-reset requests now enforce their rate limits without revealing whether an account exists. Limits are scoped to both the client address and the username, successful sign-ins clear earlier attempts, and OPDS sign-in is paced the same way for every login type.',
        category: 'Account',
      },
      {
        title: 'Your language, even as a guest',
        body: 'Guests browsing the new interface now see it in their browser\'s language when the server has it. A broken language setting on an account falls back to one you can read instead of locking you out of the page that fixes it, and regional tags such as pt-BR are understood.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'More of the interface in your language',
        body: 'Swedish, Traditional Chinese (Taiwan), German, Italian and Spanish gained many translations, including the My Library and device screens. Dutch now tells Compact from Dense and names permanent deletion clearly, and French names the personal-selection setting correctly.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Account pages fit phones, and menus behave',
        body: 'Account forms stack on narrow screens so Safari no longer scrolls sideways, and the devices card has one clear Manage devices and browsers action. Account and Help menus opened on hover stay open when clicked, Sign out stays readable in dark and sepia themes, and switching accounts never shows the previous account\'s library.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Administration has its own navigation',
        body: 'Admin pages now have an always-expanded panel for users, devices, configuration sections and server tools, with a Back to library link and room to scroll all the way to Logs on short screens. User administration\'s library settings use clearer cards and a tidier header.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Inspect the device fleet without exposing private identifiers',
        body: 'Administrators get a board across all accounts with device status, annotation and position totals, Kobo coverage, storage and inventories, several to a screen. Every view applies the owner\'s current library restrictions when it loads and recovers cleanly when the last item on a page disappears.',
        category: 'Admin',
        link: { to: '/admin/devices', label: 'Open device administration' },
      },
      {
        title: 'Send a book to another reader\'s e-reader again',
        body: 'In the new interface\'s send panel, admins can once more tick another user\'s e-reader address, for example to email a book to someone who does not use the app. A book an admin sends only to someone else no longer shows up in the admin\'s own download history.',
        category: 'Admin',
      },
      {
        title: 'Reset CWA settings only when you mean to',
        body: 'Reset All CWA Settings no longer sits where a primary Save action belongs, and it asks for confirmation that names the full loss before changing anything.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Convert Library and maintenance jobs report honestly',
        body: 'Convert Library converts again after an ingest, reports a failed conversion as failed, and no longer says No books found when Calibre prints a warning. The Convert Library and EPUB Fixer pages show that nothing has run yet instead of erroring, and cover-thumbnail generation carries on past damaged images and finishes with honest totals.',
        category: 'Admin',
      },
      {
        title: 'Start and run cleanly across more installations',
        body: 'EPUB repair and conversion in Docker no longer need a manual ownership fix, bare-metal installs keep backups, logs and locks under their own data directory, and Windows source checkouts start again. Upgrades no longer print alarming missing-column warnings, and pages no longer fail for a moment right after the server starts.',
        category: 'Admin',
      },
      {
        title: 'Diagnose Kobo sync from the server log',
        body: 'Kobo sync now writes one log line per library response explaining what was sent and why, without exposing the device identifier. It also warns when response headers grow large enough to need the nginx buffer increase described in the README.',
        category: 'Admin',
      },
      {
        title: 'Security fixes',
        body: 'Device-scoped annotation and position reads now re-check the device owner\'s current filtered library, and device inventory and deletion requests fail closed when that owner is unavailable. Queued device downloads recheck the user\'s current library before sending. Text from inside a book is shown as text on the Convert Library and EPUB Fixer pages.',
        category: 'Under the hood',
      },
      {
        title: 'Reliability fixes across the server',
        body: 'Cover changes are saved safely even if the server stops mid-write, simultaneous book downloads no longer fail, and looking up a saved reading position no longer scans the whole table. Books with long non-Latin titles can be sent to an e-reader, signing in with an app password stays fast, and large batches of notices dismiss reliably.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.43',
    date: '2026-08-28',
    items: [
      {
        title: 'Kobo books no longer flip back to "Download" after a sync',
        body: 'When a reader has to re-sync from scratch, unchanged books now arrive exactly as they did before, so Kobo keeps the copy it already has. Your place in the book is kept either way: if a book ever shows "Download" again, tap it and just open the book.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.42',
    date: '2026-08-28',
    items: [
      {
        title: 'Choose runtime data folders without rewriting installation files',
        body: 'Packagers can now set the ingest, Calibre library and temporary conversion folders through environment variables. Existing dirs.json settings still work as fallbacks, and unsafe paths are rejected before services start.',
        category: 'Admin',
      },
      {
        title: 'Recover comic metadata packaged one folder too deep',
        body: 'A new, opt-in CWA setting repairs CBZ archives whose ComicInfo.xml sits beside the pages instead of at the archive root, where readers expect it. Ingest moves the file in the imported copy without touching your original download.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Find every supported environment setting in one place',
        body: 'The example environment file now documents every application, service and test setting. Automated checks keep that reference aligned with the settings the software actually accepts.',
        category: 'Admin',
      },
      {
        title: 'Book deletion stays clear without dominating the page',
        body: 'The Delete book control now sits in a quiet, clearly labelled area instead of looking like a page-wide emergency warning. Permissions and the confirmation step are unchanged.',
        category: 'Library',
      },
      {
        title: 'More of the interface is available in Russian',
        body: 'Russian readers now have translations for 31 additional strings, including Kobo two-way sync settings, bulk-action results and annotation import summaries.',
        category: 'Account',
      },
      {
        title: 'Local accounts can still sign in when LDAP says no',
        body: 'If LDAP rejects the credentials, the classic login form now safely tries a real local password for local-only accounts. Imported LDAP accounts remain passwordless locally, and directory errors no longer produce a second misleading password message.',
        category: 'Account',
      },
      {
        title: 'Read tag names without squeezing them into tiny columns',
        body: 'The tag browser now uses a wider minimum column size, leaving room for names instead of cramming five or six narrow columns onto the page.',
        category: 'Library',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'Fulfil ACSM downloads even when Auto-Convert is off',
        body: 'Adobe fulfilment tickets now always reach the Calibre plugin that turns them into books, even when Auto-Convert is disabled or ACSM is on its ignore list. Ordinary books still keep their original format when Auto-Convert is off.',
        category: 'Library',
      },
      {
        title: 'Bare-metal installs recover from unusable local settings',
        body: 'Read-only profile storage and invalid PUID or PGID values now produce a warning and safe fallback instead of stopping startup or uploads.',
        category: 'Admin',
      },
      {
        title: 'Failed annotation saves no longer create phantom sync work',
        body: 'When an annotation cannot be saved to the local database, CWNG no longer queues a remote update for a change that never landed.',
        category: 'Reading',
      },
      {
        title: 'Ingest jobs can no longer overlap',
        body: 'CWNG now prevents two ingest runs from processing the library at the same time, avoiding conflicts between batches.',
        category: 'Admin',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Ingest continues after its post-batch follow-up',
        body: 'Finishing the work that follows an ingest batch no longer leaves later imports unable to run.',
        category: 'Admin',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Database restores avoid active library maintenance',
        body: 'Restore now recovers from stale locks but refuses to start while ingest or cover enforcement is actively changing the library, keeping the restored database consistent.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Duplicate cleanup keeps books whose reading data could not move',
        body: 'Automatic duplicate resolution no longer deletes a copy when its reading progress or annotations fail to transfer. The group stays unresolved and available to retry.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'Imported Kobo annotations keep their original dates',
        body: 'Kobo annotations without an explicit timezone now use the device\'s paired UTC timestamp instead of appearing to have been created at import time.',
        category: 'Sync',
      },
      {
        title: 'Health checks stay responsive while the library database is busy',
        body: 'Container health probes no longer freeze the app behind a short database writer lock or wedged filesystem call. Bounded recent results cover normal brief locks, while missing, corrupt, stale or explicitly down services still become unhealthy promptly.',
        category: 'Under the hood',
      },
      {
        title: 'Settings saves and live backups stay transaction-safe',
        body: 'Settings-database writes keep their rollback boundaries without blocking unrelated reads or startup work, and live backups now include committed write-ahead-log data. Network Share Mode retains its established behaviour.',
        category: 'Under the hood',
      },
      {
        title: 'Bare-metal profiles use the configured service identity',
        body: 'The application now creates user_profiles.json itself, and ownership changes use your configured PUID and PGID instead of assuming 1000:1000.',
        category: 'Admin',
      },
      {
        title: 'Shelf sharing appears only when you can use it',
        body: 'The New UI now hides Make public when you own a shelf but lack permission to edit public shelves, instead of offering a button that can only fail. Making an existing public shelf private is unchanged.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
    ],
  },
  {
    version: 'v4.1.41',
    date: '2026-08-25',
    items: [
      {
        title: 'A failed highlight save now tells you it failed',
        body: 'The web reader no longer leaves a highlight on the page after the database rejects it, and deleting an unsaved highlight no longer reports success. KOReader is likewise told when its change did not land so it can retry instead of quietly losing it.',
        category: 'Reading',
      },
      {
        title: 'Updated series details reach the Kobo copy of a book',
        body: 'Downloading a KEPUB could remove the EPUB 3 series metadata Kobo firmware reads, even after the stored book had been corrected. Served books now keep the current series name and index alongside their other metadata.',
        category: 'Sync',
      },
      {
        title: 'Kobo backup restores bring back annotations from every book layout',
        body: 'The importer previously understood only books whose EPUB package file sat at the top level, so most restored books silently lost their annotations. It now recognizes the common subdirectory layout too.',
        category: 'Sync',
      },
      {
        title: 'Bulk actions report exactly what succeeded',
        body: 'Delete, read and unread, add-to-shelf, and metadata actions now count each book separately. Failed books remain visible and are reported instead of being included in a false success total.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Book covers arrive with less waiting and less database work',
        body: 'Cover requests now go straight to the thumbnail they need, and the book grid no longer asks for both WebP and JPEG versions of every cover. The improvement grows with the size of your library.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'The book-card edit pencil fits every theme',
        body: 'On light, sepia and high-contrast themes, the pencil under a cover no longer appears as a dark sticker meant for controls drawn over artwork. It now uses the same quiet surface colours as the rest of the card.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Auto-ingested comics keep their embedded details',
        body: 'A CBZ or CBR dropped into the ingest folder now brings along the title, series, issue number, author and language stored in ComicInfo.xml instead of falling back to its filename and Unknown. Comics without embedded tags continue through the usual lookup.',
        category: 'Library',
      },
      {
        title: 'Kobo keeps annotation uploads that CWNG cannot safely read',
        body: 'Malformed non-empty uploads now receive a temporary failure instead of a false acknowledgement, so the device retains the change for retry. Repeated attempts share one protected recovery record rather than crowding out uploads from other readers.',
        category: 'Sync',
      },
      {
        title: 'Kobo annotation recovery withstands slow storage and interrupted maintenance',
        body: 'Recovery copies now finish safely in the background when storage exceeds the request deadline, keep the folder and retention rules they started with, and are not committed unless cleanup can be scheduled. An early processing failure can still leave one bounded local copy for recovery.',
        category: 'Sync',
      },
      {
        title: 'Kobo diagnostics can capture the exchange that access logs miss',
        body: 'Operators investigating Kobo hardware can enable an explicit private-data gate to record the device request, the filtered request sent upstream, Kobo\'s response and the final bytes returned to the reader. Credentials are redacted, ordinary logs and support bundles stay clean, and local retention is capped.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.40',
    date: '2026-08-23',
    items: [
      {
        title: 'A slimmer desktop sidebar leaves more room for your books',
        body: 'On mouse-and-keyboard desktops, navigation now rests as a narrow icon rail and expands over the page when you hover over it or focus it with the keyboard. Touch devices and smaller screens keep the familiar menu drawer.',
        category: 'Library',
      },
      {
        title: 'The desktop sidebar gets out of the way after navigation',
        body: 'Opening a destination from the expanded sidebar now keeps the rail collapsed while you move into the page, so it cannot cover the controls you just opened. Returning to the rail or focusing it with the keyboard still expands it normally.',
        category: 'Library',
      },
      {
        title: 'Return to the list you opened a book from',
        body: 'The book-page back link now returns to the same author, series, tag, shelf, discovery view or library search instead of dropping you at the library root. A destination survives reloading the book page, although the list then opens at the top; advanced-search criteria are not restored.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Discover picks stay put when you return to the tab',
        body: 'The broader focus-refresh fix did not cover the random Discover strip, so switching away and back could still replace its books and spend bandwidth. Its picks now remain until you shuffle them or reload the page.',
        category: 'Library',
        link: { to: '/discover', label: 'Browse Discover' },
      },
      {
        title: 'A Kobo cannot erase local highlights during a sync transition',
        body: 'An expired Calibre-Web session, newly disabled Kobo sync, or an alternate spelling of the change-check request could make a Kobo replace its local highlights with an empty cloud response. Every equivalent request now keeps owned books out of that destructive path while Kobo-store content continues to sync normally.',
        category: 'Sync',
      },
      {
        title: 'Duplicate-book merges keep your newest highlight or note',
        body: 'When both copies of a duplicate book held the same annotation, the merge could discard the newer edit simply because it belonged to the book being removed. It now keeps the newest complete version and its sync state.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'Deleting KOReader highlights stays fast on heavily annotated books',
        body: 'Removing a handful of highlights made the server inspect every KOReader highlight in that book first, so the work grew with the size of your collection rather than with the number of deletions. It now looks up only the highlights being removed. Which highlights get deleted is unchanged, and unrelated highlights are untouched.',
        category: 'Sync',
      },
      {
        title: 'Book deletion is easy to find where you expect it',
        body: 'The edit page now places Delete book beside Edit metadata, and the book page gives deletion its own clearly labelled destructive section. The controls remain permission-gated and always ask for confirmation.',
        category: 'Library',
      },
      {
        title: 'Manage shared smart shelves with the permissions you already have',
        body: 'Edit, Duplicate and Delete now appear independently when the server allows each action, even when someone else owns the public smart shelf. Kobo sync remains available only to the shelf owner.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Library activity keeps reaching your statistics',
        body: 'Source-tree and container installs launched outside the application directory no longer lose activity records for smart shelves, searches, shelves, OPDS, Kobo sync and related actions.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Profile pictures and update reminders follow your data directory',
        body: 'Source and bare-metal installs no longer assume those files live under the container-only /config path. Profile pictures stay visible and editable, and the once-a-day update reminder retains its state wherever the configured data directory lives.',
        category: 'Account',
      },
      {
        title: 'Reverse proxies and pooled clients keep a reliable connection',
        body: 'The server now clearly tells HTTP/1.1 clients when it will close a connection, preventing an already-closing socket from being reused for the next page or API request.',
        category: 'Under the hood',
      },
      {
        title: 'The Statistics page reports genuinely missing packages',
        body: 'Dependencies that do not apply to your system are now left out, while a package that is truly missing is visible again. This helps source installs catch an incomplete upgrade before it causes an import failure.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
    ],
  },
  {
    version: 'v4.1.39',
    date: '2026-08-21',
    items: [
      {
        title: 'A KOReader sync cannot delete highlights made elsewhere',
        body: 'KOReader could take ownership of a highlight made on a Kobo or in the web reader and later remove it. It can still update those highlights, but now deletes only highlights that originated in KOReader.',
        category: 'Sync',
      },
      {
        title: 'See which books you have started in every New UI list',
        body: 'Books in progress now carry an amber Reading badge across the library, shelves, magic shelves and search results. It uses the same reading state already shared with Kobo and KOReader.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Highlights work in more chapters of newly processed books',
        body: 'Books that pack many chapters into one file, including most Project Gutenberg editions, are now stored one file per chapter when uploaded, converted or auto-ingested. Books you have already highlighted are left unchanged unless they already use that safe chapter-by-chapter structure.',
        category: 'Reading',
        link: { to: '/upload', label: 'Upload a book' },
      },
      {
        title: 'Kobo repair notices tell you what to do next',
        body: 'After CWNG repairs a Kobo book, the notice now asks you to sync and try highlighting again, then explains when to remove and redownload the book. The book page also covers readers other than Kobo.',
        category: 'Sync',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'KOReader highlight colours match the device',
        body: 'Blue and green no longer arrive swapped, Kobo pink is named correctly, and greyscale-reader highlights no longer fall back to yellow. The plugin and server now share the same device-measured colour mapping.',
        category: 'Sync',
      },
      {
        title: 'Reduce Motion now stops every loading spinner',
        body: 'All seven loading indicators in the New UI now respect your system Reduce Motion setting. Nothing changes when reduced motion is not enabled.',
        category: 'Account',
      },
      {
        title: 'Container updates and restarts shut down cleanly',
        body: 'The ingest watcher no longer blocks the service until Docker forcibly kills it at the end of the shutdown grace period. It now stops its watcher and cleanup helpers promptly so in-flight requests can finish normally.',
        category: 'Admin',
      },
      {
        title: 'Book covers load with less repeated network traffic',
        body: 'The New UI now reuses versioned covers while scrolling and requests a book-page image sized for the screen instead of the full original. Existing open pages keep their current cover until refreshed, and servers without resized-cover support retain the previous fallback.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'A replacement cover reaches every place that uses it',
        body: 'Replacing a cover in the New UI or through automatic metadata now records the book as changed. Other pages refresh correctly, Kobo is told to sync it, and a background job is requested to write it into the downloadable book file.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Imported Kobo highlights keep their real colours',
        body: 'Highlights from a KoboReader.sqlite upload now appear as yellow, pink, blue, green or grey across the reader, Highlights page and exports. Unknown colours stay visibly unknown, and notes can again be saved on imported pink or grey highlights.',
        category: 'Sync',
      },
      {
        title: 'Active imports no longer trigger a false duplicate warning',
        body: 'Bare-metal installs and servers with customized ingest marker paths could ask for a manual duplicate scan while an import was still running. The importer and duplicate index now use the same configured marker location.',
        category: 'Library',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Returning to the tab no longer refreshes the whole app',
        body: 'Focusing the browser tab no longer launches a burst of requests for every cached part of the New UI. Live polling such as the task queue continues normally.',
        category: 'Under the hood',
      },
      {
        title: 'Opening the library avoids a useless page download',
        body: 'The unfiltered library no longer requests an unnamed entity list that the server answered with a full HTML page the app could not use. That removes a failed request and retry each time the main library loads.',
        category: 'Under the hood',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Kobo highlights return in books with anchored chapter links',
        body: 'CWNG now repairs table-of-contents links that point to an unnecessary anchor at the top of a chapter, including safe repairs to existing converted books after upgrade. Sync and open the repaired book on your Kobo to download it and make existing highlights appear again.',
        category: 'Sync',
      },
      {
        title: 'Highlight compatibility warnings report a real chapter count',
        body: 'The Kobo compatibility warning no longer counts page-number anchors as broken chapters. Logs now count only table-of-contents entries that actually determine where a Kobo can show highlights.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.38',
    date: '2026-08-17',
    items: [
      {
        title: 'Kobo two-way annotation sync begins with a safe opt-in',
        body: 'Settings now include separate server-wide and per-user opt-ins for future two-way Kobo highlight sync, both switched off by default. This first stage only stores recovery evidence: turning the controls on does not change anything sent to a Kobo yet.',
        category: 'Sync',
        link: { to: '/admin', label: 'Open administration' },
      },
      {
        title: 'An unsupported KEPUB no longer restarts the whole repair scan',
        body: 'A KEPUB that is too large to repair or has an older unsupported structure could make every server restart scan the entire library again, causing high CPU, database lock errors, and repeated crashes. The repair task now records that refusal once, reports the book as unsupported, and finishes normally; genuine read failures are still retried.',
        category: 'Library',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
    ],
  },
  {
    version: 'v4.1.37',
    date: '2026-08-17',
    items: [
      {
        title: 'Older Kobo books are repaired, and you are told which ones',
        body: 'Books converted before the recent KEPUB packaging fix could still be unable to hold highlights. The library now repairs those existing files itself and shows a notice naming every affected book, including the honest warning that highlights already made against the broken structure cannot be recovered.',
        category: 'Library',
      },
      {
        title: 'Clear books left behind by older deletions',
        body: 'Books deleted before Kobo archival tracking existed could remain on a reader through every sync and full resync. An administrator can now upload that device\'s KoboReader.sqlite file, review only the library-absent books CWNG can identify, and choose each one to archive on the next sync; samples are excluded and nothing starts selected.',
        category: 'Sync',
      },
      {
        title: 'Kobo highlights stay put when the device syncs',
        body: 'The v4.1.36 safeguard still let a Kobo begin a download that replaced its local highlights and notes with an empty answer. Books served by NextGen are now kept out of the earlier changed-books response, so that destructive download never starts while new annotations continue to upload normally.',
        category: 'Sync',
      },
      {
        title: 'Upload Readium licence files directly',
        body: 'A Readium .lcpl licence used to be rejected as a forbidden file type or left stranded in the ingest folder. Servers that already accept Adobe .acsm tickets now accept LCPL once as well without disturbing a deliberately restricted allowlist; with Auto-Convert off, ACSM tickets are kept with failed ingests instead of being imported as books.',
        category: 'Library',
        link: { to: '/upload', label: 'Upload a book' },
      },
      {
        title: 'The book you are reading stops downloading again and again',
        body: 'The most recently changed book on a Kobo could be marked as new on every sync, making the device discard and fetch it repeatedly. Sync cursors now compare Calibre timestamps consistently, so stored timezone and fractional-second formats cannot trap or skip a book.',
        category: 'Sync',
      },
      {
        title: 'Basic Configuration saves instead of opening a 405 error',
        body: 'Pressing Enter in a setting or choosing Convert missing KEPUBs now could discard the page and lead to a Method Not Allowed error. Both actions now use the normal save path, keep you on Settings, and show the usual confirmation.',
        category: 'Admin',
        link: { to: '/admin', label: 'Open administration' },
      },
      {
        title: 'The log identifies books whose Kobo highlights will be invisible',
        body: 'Some tables of contents point into the middle of a chapter, so a Kobo stores each highlight but never draws it and gives no error. After conversion, the log now names the affected book and counts its problematic navigation targets so you can see the issue; this diagnoses the file but does not rewrite existing highlight locations.',
        category: 'Sync',
      },
      {
        title: 'The delete warning now matches what your Kobo will do',
        body: 'The dialog still said a deleted book would stay on a paired Kobo and had to be archived first, even after automatic archival was added. It now explains that the reader is told on its next sync and that a failure to record the instruction can still leave the copy behind.',
        category: 'Library',
      },
      {
        title: 'Each Kobo gets covers shaped for its own screen',
        body: 'A household with different Kobo models previously had one cover-padding shape for every device, so at least one reader received covers sized for somebody else\'s screen. Each authenticated request now uses the model that made it, while an unrecognised model keeps the administrator\'s configured fallback.',
        category: 'Sync',
      },
      {
        title: 'Full-library sync counts books once',
        body: 'Libraries that keep both EPUB and KEPUB formats reported roughly twice as many changed entries and sent only about half a page of books per request. Sync now counts distinct books, which restores accurate logs and avoids the extra round trips without changing what is delivered.',
        category: 'Sync',
      },
      {
        title: 'Large Kobo libraries finish their first full sync',
        body: 'With more than about 100 books pending, a Kobo could receive the first page repeatedly until thousands of duplicate entitlements made the server fail. Each completed page now advances the saved cursor, so the remaining library drains normally.',
        category: 'Sync',
      },
      {
        title: 'A newly paired Kobo gets the converted books it needs',
        body: 'Background KEPUB conversion could remain marked complete after pairing added a new device\'s books, leaving most of them as plain EPUBs that could not reliably hold highlights. The progress marker now grows with the work set, so those new books are converted while the device waits.',
        category: 'Sync',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Removing a series removes it from the Kobo copy too',
        body: 'Clearing a book\'s series updated its EPUB but left the old series visible in the KEPUB on a Kobo. The KEPUB metadata is now cleared safely without recutting the internal position markers that hold the reader\'s saved place.',
        category: 'Library',
      },
      {
        title: 'Highlight edits survive a malformed device timestamp',
        body: 'When a Kobo sent an unreadable clock value, an edit to an existing highlight could silently lose its changed text, note, colour and location. An unreadable timestamp is now handled separately from a missing one, so the edit is applied.',
        category: 'Sync',
      },
      {
        title: 'KOReader clients can distinguish an unknown book from an empty one',
        body: 'The sync API returned the same empty list for a book the server did not know and for a known book with no highlights, leaving other clients unable to tell whether empty was authoritative. Those states now have distinct responses; the bundled plugin was already safe.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.36',
    date: '2026-08-15',
    items: [
      {
        title: 'Your Kobo keeps the highlights you make on it',
        body: 'Highlights and notes made on a Kobo could disappear after a sync. Each time you opened a book the device asked us what annotations it should have, and we passed the question to Kobo\u2019s own cloud, which has never heard of a book from your own library \u2014 so it said "none" and the device deleted what it had. We no longer forward that question for books we serve, so the device keeps what it holds.',
        category: 'Sync',
      },
      {
        title: 'Highlights from a Kobo are never thrown away',
        body: 'Since v4.1.34 a highlight arriving from a Kobo was discarded outright whenever the chapter location attached to it looked unfamiliar, which on some libraries meant every single one. The highlighted text is now always kept; only the location pointer is set aside if it cannot be read, and it can be worked out again later.',
        category: 'Sync',
      },
      {
        title: 'The one book that would not keep a highlight',
        body: 'Some books quietly refused to hold highlights on a Kobo while every other book behaved, because of how the file points at its own table of contents \u2014 the device ended up filing your highlight under one name for a chapter and looking for it under another. Converting a book for Kobo now tidies that up, leaving the text and page positions exactly as they were.',
        category: 'Sync',
      },
    ],
  },
  {
    version: 'v4.1.35',
    date: '2026-08-15',
    items: [
      {
        title: 'A stuck conversion no longer holds up everything behind it',
        body: 'Converting a book, a PDF most often, could start and then sit there forever, with every job queued behind it waiting too. The converter writes to two output streams and we kept reading only one of them while it ran, so as soon as the other filled up it stopped and waited for us while we waited for it. Conversions now run to the end, and a KEPUB conversion that fails finally shows the error text it had been swallowing.',
        category: 'Library',
        link: { to: '/tasks', label: 'Open Tasks' },
      },
      {
        title: 'Books you just imported are at the top of Newest',
        body: 'Drop several books into the ingest folder at once and most of them landed somewhere in the middle of your library, filed under the publication date stored inside the file rather than the day they arrived. Only the last book of each batch was being stamped with the time it was imported; all of them are now. Books already in your library keep the dates they have.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Newest opens on your newest book, and lists stay put',
        body: 'Books added in the same batch share a date, and with nothing to break the tie the library handed them back in whatever order the database happened to walk — so a group could come out backwards, and paging through could repeat or skip a book. Every sort now has a definite order all the way down, in the new interface, the classic one, the OPDS feeds your e-reader pulls, shelves and the duplicate finder. Sorting by publication date, last modified, series position and downloads was fixed the same way.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Reading on a Kobo now moves KOReader too',
        body: 'Read a few chapters on a Kobo and KOReader stayed wherever that device last was, even though the book page showed the Kobo\'s progress — so it looked like the sync had worked while nothing ever reached the other device. The Kobo\'s position is now written to the place KOReader reads from. The two sides share a percentage rather than an exact spot, so it lands near where you stopped; it needs the NextGen Progress Sync plugin on the device.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Manage sync & app passwords' },
      },
      {
        title: 'Typing a tag that already exists offers that tag first',
        body: 'Typing "Romance" pre-selected "Paranormal Romance" and pressing Enter applied it, because suggestions arrived in no particular order and the menu always highlighted its first row. Suggestions are now ordered exact match first, then values starting with what you typed, and nothing is highlighted until you arrow into the list — so Enter adds your text, and ArrowDown then Enter takes a suggestion. This also makes it possible again to add a value that sits inside a longer one, and it applies to tags, authors, series and publishers in both editors.',
        category: 'Library',
      },
      {
        title: 'Metadata enforcement picks itself back up after a killed run',
        body: 'The enforcer takes a lock so two copies cannot run over each other, and released it only on a clean exit — so an out-of-memory kill, or a `docker stop` that ran out of patience, left the lock behind and every later run cancelled itself. Edits you made in the web interface kept appearing on screen but stopped being written into the book files, and nothing on screen said so. A run now checks whether the process that left the lock is still alive and takes over if it is not.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'A failed first start no longer locks you out',
        body: 'If creating the settings database failed on the very first run, startup went on to create an empty one anyway. On the next boot that empty file looked like an existing install, so the step that creates your admin account was skipped — leaving no way in, and no way to retry, because the file now existed. The failure is reported now and the empty file is never created.',
        category: 'Under the hood',
      },
      {
        title: 'Start it the ordinary Python way',
        body: 'If you install Calibre-Web NextGen as a Python package — packaging it for a distribution, running it under systemd, or just off a checkout — you can now start it with `python -m cps`. Starting it by the path to `cps.py` works exactly as before, so nothing you already have set up needs touching.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.34',
    date: '2026-08-13',
    items: [
      {
        title: 'Search inside the book you are reading',
        body: 'Open a book, click the search button in the reader toolbar and type. Results show the sentence around each match with your term marked, grouped by chapter, and clicking one takes you there without moving the place you were reading — so you can look something up and still come back. Neither reader could do this before.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your highlights and notes now live inside the reader',
        body: 'Seeing what you had marked meant leaving the book for the Highlights page and losing your place. The reader now has a highlighter button in the top bar with a count, opening a list of every highlight in the book with its note; picking one takes you to that passage. Highlights made on a Kobo or in KOReader are listed too, and now say which device they came from.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Write a note on a highlight, in the browser',
        body: 'Highlighting text in the new reader only ever saved the colour, with nowhere to record why you highlighted it — even though notes made on a Kobo or in KOReader always showed up on the Highlights page. Select a passage and the popup now offers Add note alongside the colours, and tapping a highlight lets you add, edit or remove its note. Highlights carrying a note are drawn with a dashed outline.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Write a note about a book without highlighting anything',
        body: 'Notes could only ever be attached to a passage, so a thought about the book as a whole had to be pinned to a sentence that was not really the point. Write a note at the top of the reader\'s Highlights and notes panel opens a blank note, and it appears alongside your highlights on the book\'s Highlights page.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'PDFs open past page one on an iPad',
        body: 'In the new interface a PDF showed its first page and nothing else on iPadOS, in Safari and Firefox, while the same book was fine on a Mac and on Android. PDFs now open in the same viewer the classic interface has always used, which draws every page on every browser — and brings PDF text search, thumbnails and annotations to the new reader with it.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Opening a highlight no longer loses your place, or marks the book read',
        body: 'Tapping a highlight jumped the book to that passage and then saved that as your reading position, so closing the book reopened at the highlight instead of where you had actually read to. The same save reports how far through you are, and the server treats 99% as finished — so glancing at a highlight near the end could mark the whole book read and pass that on to a connected Kobo or Hardcover account. Jumping to a highlight is now treated as looking, not reading.',
        category: 'Reading',
      },
      {
        title: 'The reader can go full screen, in black, in one column or two',
        body: 'Three things the classic reader had and the new one did not. There is now a full-screen control in the top bar, hidden on devices that cannot do it rather than shown as a button that does nothing. Black is its own page theme again with a true black page, which is what an OLED screen wants at night — anyone who had chosen it was quietly given the warm dark theme instead. And a single-column preference is honoured rather than saved and ignored.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Reload metadata from disk asks before it overwrites your edits',
        body: 'It sits in the same row as the download buttons on a book\'s page, so reaching for a download and landing one button over rewrote the title, author and series from whatever the file said — with no undo and no warning. It now asks first and names the book. Revoking an app password asks too: those buttons render as a column of identical trash icons, and a misclick cut off whichever device was using it.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Kindle books get their high-resolution cover',
        body: 'The high-resolution Amazon cover lookup was keyed only on a book\'s ISBN, and a Kindle edition usually has no ISBN — it has an ASIN. So the books most likely to need a better cover were the ones the lookup could never reach. A stored Amazon identifier now works as a key too, which also covers 979-prefixed ISBNs that were previously a dead end.',
        category: 'Library',
      },
      {
        title: 'The cover picker says where a picture actually came from',
        body: 'Covers offered by Hardcover, Google and the rest get swapped for a higher-resolution copy when one exists, and that copy often comes from Amazon or Apple Books — but the card kept the name of the source that supplied the metadata. A card reading "Hardcover" could be showing you an Amazon image with nothing saying so. Cards now name the image\'s real source when it differs.',
        category: 'Library',
      },
      {
        title: 'A metadata source that is throttling you now says so',
        body: 'Searching Get Metadata for the same book twice could find it on the first click and not on the second, with nothing changed in between. Goodreads and bol.com answer a real no-match with an ordinary empty page, so a refusal was being read as "this book does not exist" and reported as "No results for this query". A refusal now says what it is and to try again in a minute.',
        category: 'Library',
      },
      {
        title: 'Two new cover fill styles that fill the frame instead of adding a border',
        body: 'Every existing style pads the cover out to your device\'s shape, leaving a mirrored, blurred or coloured band down the sides. Stretch to fill scales the cover to the frame and accepts a little distortion; Crop to fill keeps the proportions honest and trims a strip off the two long edges. The six original styles are untouched and Edge mirror is still the default.',
        category: 'Sync',
        link: { to: '/account/devices', label: 'Check your e-reader address' },
      },
      {
        title: 'Send everyone to your single sign-on without giving up the password form',
        body: 'If you run exactly one OAuth provider, the login page can take people to it immediately — but that jump used to be welded to "Disable Standard Login", so switching it on switched off password login for everyone, including you if the provider went down. They are now separate settings: turn on Start the only OAuth provider automatically under Admin → Security, and the password form stays reachable at /login?local=1 as a way back in. Off by default.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Reporting a problem fills the report in for you',
        body: 'Reporting a bug meant landing on a blank form asking for your version, your browser and which page you were on — and if the app had just crashed, the error was gone from the screen by the time you got there. Report Issue on GitHub now opens a report with all of that already filled in. Nothing is sent by your library: the report is written in your browser and handed to you as a link, and your address, library name, file paths and book titles are never included.',
        category: 'Under the hood',
      },
      {
        title: 'Errors explain themselves instead of turning into a blank 500',
        body: 'Some failures replaced their own explanation with a crash and took down the page handling them. Uploading a book with an unwritable ingest folder was the clearest case: the app had the right sentence ready — check your /cwa-book-ingest volume permissions — but crashed while writing the log line, so nobody ever saw it. The same fault sat on the reload-metadata and ingest-folder-creation paths.',
        category: 'Under the hood',
      },
      {
        title: 'Dutch, Russian and German all read further',
        body: 'Russian went from 2,618 to 2,719 translated phrases, German from 1,891 to 2,071, and eight more settings now read in Dutch. Many of these were entries gettext had guessed from a similar English sentence and marked provisional — a provisional entry is dropped when the catalogue is compiled, so they had been showing in English while a translation sat unused. One had guessed "Import" as "Wichtig:" ("Important:").',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Smaller controls are easier to hit, and the notice bar follows your theme',
        body: 'The ☰ menu button on phones, Delete format, Revoke on an app password and the Kobo/OPDS shelf checkboxes all keep their appearance but respond over a larger area — the shelf rows respond in full rather than just the small square. The notice bar was one fixed dark-teal band whichever theme you picked, sitting on Light and Sepia as a near-black slab; it now comes in a version made for each theme. In the reader, the five toolbar buttons went from 34 to 44 pixels, and typing in a reader panel no longer loses the cursor.',
        category: 'Under the hood',
      },
      {
        title: 'Two smaller corrections',
        body: 'The Highlights page called everything a highlight — a book with three highlights and two notes reported "5 highlights" — and now reads Highlights and notes throughout, with counts that say what they are counting. In an OPDS reading app, Discover was labelled "Random Books" and stayed in English on a translated server; it now reads Discover, translated, in all 28 languages.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.33',
    date: '2026-08-08',
    items: [
      {
        title: 'Tag names are readable again',
        body: 'The Tags page was showing columns of "…" where the names should be: the grid had been sized before the rename and delete buttons existed, so once those arrived they took their space out of the name itself. Rows with those buttons now get a wider column and a long name wraps to a second line before it gets cut. On a 152-tag library, names cut off went from 87% to 9% on desktop and 32% to 8% on a phone. Authors, Series and Publishers keep their layout and gain the same second line.',
        category: 'Library',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'Signing in with your provider skips the extra click',
        body: 'If your server has standard login switched off and exactly one sign-in provider configured, the login page existed only to be clicked through — it now starts that provider straight away. Adding ?local=1 to the login URL brings the plain page back, which is how an admin gets in if the provider itself is down. Cancelling at the provider used to bounce you straight back to it in a loop; that is fixed too.',
        category: 'Account',
      },
      {
        title: 'Spanish is complete, and Traditional Chinese is much further along',
        body: 'Spanish now covers all 2,645 phrases in the interface, up from 1,378 — the most complete translation the project ships. Traditional Chinese went from 619 to 919. Both catalogues also had entries that gettext had guessed from a similar English sentence and marked provisional; a provisional entry is dropped when the catalogue is compiled, so those had been rendering in English while a translation sat in the file unused. In Spanish, 196 of them were confirmed or corrected, and a few had reversed the meaning of the original.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'A sync client is told when a position is being held back',
        body: 'Reading positions that exist only as a percentage — the ones the web reader and a Kobo produce — are deliberately withheld from KOReader clients that have not said they can use them, because older plugins would try to jump to a position they cannot resolve and lose your place. From the client\'s side that looked identical to never having synced at all. The server now says what it is holding and how to ask for it, and the sync protocol documentation covers both position formats. Nothing changes for the bundled plugin.',
        category: 'Sync',
      },
      {
        title: 'Your library folder stops collecting a stray metadata.db',
        body: 'Something during startup checked for a database at the top of your library folder, and the act of checking created an empty one there. That stray file is what made versions 4.1.20 to 4.1.31 refuse to start for some people. It is no longer created at all, and two things that had been reading it instead of your real library now find the right one: the KOReader checksum job, which had been failing with "no such table: books" on every restart, and your reading statistics, which had been reporting nothing.',
        category: 'Under the hood',
      },
      {
        title: 'The "help translate this" notice stops coming back',
        body: 'The app remembered it had shown you that notice by writing a small file into its own program folder — which gets replaced every time you update, so the reminder returned with each new version. It is now kept alongside your settings, where it survives updates.',
        category: 'Under the hood',
      },
      {
        title: 'Installing from source keeps your database where the app reads it',
        body: 'If you run NextGen from a checkout or a distro package rather than the Docker image, setup used to write app.db, dirs.json and your CWA settings into a /config folder it created at the top of the filesystem, while the app read from the folder you installed into — so you got a first-run screen and an empty library. All of them now resolve the same way. An install upgrading from one of those builds is told which database it found instead of being handed an empty one, first run no longer prints a chown error that was not an error, and the version no longer reports one release behind. Docker installs are unaffected.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.32',
    date: '2026-08-07',
    items: [
      {
        title: 'Where you stopped in the browser carries over to KOReader',
        body: 'Read a few chapters in the web reader, then open the same book on a KOReader device and it moves to roughly where you stopped, instead of resuming wherever the device itself last was. It lands near the spot rather than exactly on it — the browser records a position KOReader\'s engine cannot resolve, so the two share a percentage — and it applies when you open the book, not during a bulk library sync. This needs the updated NextGen Progress Sync plugin on the device; until you update it, nothing about its behaviour changes.',
        category: 'Sync',
      },
      {
        title: 'A stray metadata.db no longer stops the container from starting',
        body: 'Every release since v4.1.20 could refuse to come up if an empty or leftover metadata.db was sitting at the top of your library folder: the log filled with "no such table: custom_columns" over and over, and rolling back was the only way out. NextGen finds your library by looking for that filename, and it had started trusting the first file with that name — hiding the real library in the folder below. It now checks that a file is genuinely a Calibre database before mounting it, says in the log which one it skipped and why, and keeps looking.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.31',
    date: '2026-08-06',
    items: [
      {
        title: 'Your Kobo gets books in its own format, automatically',
        body: 'Kobo devices read two kinds of EPUB, and the "kepub" one is what the device is actually built for — faster page turns, working chapter progress, and highlights that stay put. That file used to be made only the first time a device asked for a particular book, so most of a library sat in the plain format. A new switch in Settings → Kobo, on by default, prepares it ahead of time for everything you have already sent to a Kobo; your EPUB stays as the source and nothing is replaced, so those books take roughly twice the disk they did before.',
        category: 'Sync',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Re-apply covers and metadata across the whole library',
        body: 'Edits are written into the book files themselves, but only for the book you just edited — so anything changed before a fix, or imported with bad metadata, kept the old values inside the file even though the web page looked right. Sweeping the whole library used to mean a docker exec command that is not in the docs. There is now a Cover & Metadata Enforcement page in Admin with a Start button, live progress and log, Cancel, and an archive of past runs.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Turn off the Read now and edit buttons on covers',
        body: 'If you read on an ereader, the "Read now" link on every cover is just noise, and on a touchscreen it and the edit pencil stayed visible all the time instead of appearing on hover. A new Show Read now and edit buttons switch in the library View settings takes them off every cover everywhere — library, shelves, search, Discover and More by this author. Both actions are still on the book\'s own page, which is what the cover has always linked to.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'The library stays usable while a book is being imported',
        body: 'Saving a metadata edit, renaming or merging a tag, or uploading during an import could stop the server answering anyone at all — not just you — until the import finished, with nothing in the log to explain it. The edit still queues behind the import, which is correct, but everyone else\'s pages now keep loading while it waits. On a test instance an unrelated page load during that wait went from 6.5 seconds to 36 milliseconds.',
        category: 'Under the hood',
      },
      {
        title: 'Kobo activity no longer freezes the site for everyone else',
        body: 'Several parts of a Kobo sync did their work in a way that held up every other page for every user: padding covers to the device screen shape, converting a book on first download, rebuilding a large book to embed metadata, and waiting on the Kobo store when store proxying is on. All of that now happens out of the way. On a 24 MB book an unrelated page load went from 754 ms back to 21 ms.',
        category: 'Under the hood',
      },
      {
        title: 'Kobo syncs are much faster on big libraries',
        body: 'Every sync re-opened and re-parsed each book from disk to check one rarely-used property, and recorded each delivered book in its own separate database write. The answer to that check never changes unless the file does, so it is now remembered, and the writes are batched into one. On a 215-book library the per-100-book cost dropped from 400 ms to 11 ms; the memory holds 4,096 books, so a full sync of a larger library sees less of the benefit.',
        category: 'Sync',
      },
      {
        title: 'Preparing books for Kobo can no longer damage your library',
        body: 'A converted book was written straight into place, so stopping the container mid-write left a half-written file that the next run accepted as finished — after which the device was handed a book it could not open, permanently. Converted books are now written aside and swapped in only once complete and verified as a readable archive. A single unreadable book also no longer halts the whole run, and downloads during that background work go through immediately instead of timing out.',
        category: 'Sync',
      },
      {
        title: 'The container starts when you run it as a non-root user',
        body: 'Starting NextGen with --user, or under rootless Podman with --userns=keep-id, left every service dying the moment it tried to switch to its own app user. The supervisor restarted them forever, so the container showed as Up while nothing was listening on the port. It now checks whether it can switch users before trying and stays as whoever you started it as when it cannot; running normally is unchanged.',
        category: 'Under the hood',
      },
      {
        title: 'Metadata working files survive an upgrade',
        body: 'The change logs and scratch space the cover and metadata enforcer uses lived inside the application folder, which is replaced wholesale every time you pull a new image. They now sit on your /config volume with the rest of your per-install state, so an edit saved moments before an upgrade still gets applied to the book file after it. Anything left in the old location moves across on first start.',
        category: 'Under the hood',
      },
      {
        title: 'The Tags page speaks Russian again',
        body: 'The tag merge and delete tools added in v4.1.30 arrived without Russian text, so the page switched to English at exactly the point it asked you to confirm something destructive. Two upload and reading-position messages had the same gap. All thirteen phrases are translated and Russian is complete again at 2,622 of 2,622.',
        category: 'Account',
        link: { to: '/tags', label: 'Browse tags' },
      },
    ],
  },
  {
    version: 'v4.1.30',
    date: '2026-08-04',
    items: [
      {
        title: 'Merge and delete tags from the Tags page',
        body: 'Near-duplicate tags like "Sci-Fi" and "SciFi" could not be consolidated — renaming one onto the other was refused because the name was already taken — and there was no way to delete a tag at all. Renaming onto an existing tag now tells you which one it clashed with and how many books that one holds, then offers to merge into it; delete removes a tag from every book that carries it and keeps the books themselves. Both sit on the Tags list so you can spot near-duplicates side by side, and both ask before they change anything.',
        category: 'Library',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'Series and other metadata edits now reach your Kobo',
        body: 'Setting a series name and number saved fine in the library and showed up in the web interface, but the book on the device still had no series — books converted for Kobo are stored as .kepub files, and those were the one format the metadata writer skipped. Series, tags and covers are now written to .kepub too, so edits turn up on the device after the next sync. Existing books pick this up the next time you edit them, or in one pass if you run the cover and metadata enforcement over the whole library from Admin; clearing a field is not covered yet.',
        category: 'Sync',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Books waiting in the ingest folder at startup are imported',
        body: 'If a book was sitting in the ingest folder the moment the server started — you copied files in while it was stopped, or it rebooted mid-copy — it was never picked up, with no error and nothing in the log, and the only way out was to touch or re-copy every file. The folder is now swept once at startup, so anything waiting there gets imported. Books left in the retry queue by a previous run are picked back up as well.',
        category: 'Library',
      },
      {
        title: 'Requests that change your library are refused when they come from another website',
        body: 'Every change the new interface makes already had to carry a one-time token that a page on another site cannot read, but if one were ever obtained the server would have carried out the write without noticing the request came from somewhere else entirely. It now checks the whole API surface at once, rather than route by route, and refuses anything that says it came from a site other than yours. Ordinary use is unaffected — but if you reach your library through a reverse proxy it has to forward both the address and whether the connection is https, or you can name the address you actually use in the new optional CWNG_TRUSTED_ORIGINS setting.',
        category: 'Under the hood',
      },
      {
        title: 'The Statistics page no longer shows your server version to everyone',
        body: 'It listed the exact release, the host kernel build, the Python build and the version of every library the server uses — around 70 entries — to any visitor who could open the page, including people not signed in at all where guest browsing is turned on. That is enough detail to look up known vulnerabilities for the exact software you are running. Those details now go to admins only, and the server withholds them rather than just hiding them on the page; book, author, series and category counts are unchanged for everyone.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.29',
    date: '2026-08-03',
    items: [
      {
        title: 'Reading in your browser now counts everywhere else',
        body: 'Until now the web reader kept its position to itself: it could show you how far your Kobo or KOReader had got, but reading a few chapters in the browser left no trace, so your device still thought you were where you left it. The place you reach in the browser now travels the other way too — your Kobo picks it up on its next sync, the progress on the book updates, and finishing a book in the browser marks it read. Flipping back to an earlier chapter never costs you anything: your own place follows you, but the furthest point your device knows about stays put. One thing to know if your server has several users and an admin has set a custom column for read status: that column belongs to the book rather than to each reader, so one person finishing a book in the browser shows it as read for everyone. Ordinary libraries keep read status per person and are unaffected.',
        category: 'Sync',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Japanese and Chinese ebooks turn the page the right way',
        body: 'Books that read right to left were paged as if they read left to right, so the button to go forward sat on the right of the screen and tapping the side you actually read towards took you backwards instead of onwards. The arrow keys were reversed in the same way. Forward now sits where it belongs for these books, and the buttons announce what they really do for anyone using a screen reader. This covers epub — comics and manga read as CBZ or CBR still page left to right, since they carry no equivalent marker for reading direction.',
        category: 'Reading',
      },
      {
        title: 'Your place in a book survives a busy database',
        body: 'Both readers save your position constantly, and if a save failed because something else was writing to the database at that moment, the browser was told it had worked. It had not: the position was thrown away, and because the browser believed it was saved, nothing ever went back for it, so you would come back to the book pages behind with nothing in the log to explain it. A save that fails now reports the failure instead of a success, and both readers act on it — this reader retries a few times, and the classic reader keeps your place locally and sends it the next time you open the book. Two limits remain: there is still no on-screen warning when a save fails for good, and closing the tab within a few seconds of turning a page can still lose that last turn.',
        category: 'Reading',
      },
      {
        title: 'Three more actions that reported success without doing anything',
        body: 'The same "said it worked when it did not" answer turned up in three other places, all now fixed. Changing an admin password from the command line could print that it had changed when it had in fact been rolled back; revoking a Kobo sync token could report success while the token stayed valid; and editing an allowed-registration domain could show the new value in the table without saving it.',
        category: 'Admin',
      },
      {
        title: 'The Epub Fixer stops reporting fixes it never made',
        body: 'Running it over the same library kept announcing conversions like "Converted page_styles.css from ascii to utf-8" on every run, for books it had already been through — a stylesheet that is plain ASCII is already valid UTF-8, so nothing was being changed. Every book was also rewritten and copied to the backup folder whether or not anything changed, which pushed your whole library back through Kobo, KOReader and any file sync you have, and grew the backup folder each time. Books that genuinely need fixing are still fixed; the rest are left alone, and books you deleted are no longer processed.',
        category: 'Admin',
      },
      {
        title: 'The "update available" banner stops re-appearing every restart',
        body: 'The banner is meant to show at most once a day, and it remembered the date in a file kept in a part of the container that gets wiped whenever the container is recreated — which is exactly what happens when you pull a new image. It now lives in your config folder alongside the logs, so the once-a-day promise holds across restarts and upgrades. You may see it one extra time on the first start after updating, then it settles.',
        category: 'Admin',
      },
    ],
  },
  {
    version: 'v4.1.28',
    date: '2026-08-02',
    items: [
      {
        title: 'Upload stays with you as you browse',
        body: 'In the new interface the Upload button only appeared on the plain Library page, so opening an author, a series, a tag, Discover or a book left you with no way to add one. It now stays in place wherever you are, and it also sits in the account menu next to Admin so you can reach it on a phone.',
        category: 'Library',
        link: { to: '/upload', label: 'Go to Upload' },
      },
      {
        title: 'The button at the bottom of a page is clickable again',
        body: 'The "new interface is ready" notice runs along the bottom of the window and was sitting on top of the last thing on the page, so clicking the middle of a button there did nothing and only a sliver along its top edge responded — and scrolling to the end did not help. Phones had it worse, because the notice wraps onto two lines and hid the last button outright. Pages now keep enough room clear at the bottom at every screen size.',
        category: 'Under the hood',
      },
      {
        title: 'The emergency database restore actually restores',
        body: 'On Admin, "Restore Calibre Database (Last Resort)" did nothing at all when clicked — no message, no error — because it was quietly re-saving the database settings instead. Anyone reaching for it during a real library corruption got a button that looked like it worked. It now rebuilds your Calibre database from the OPF files in your library, as the page describes.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Turning off "Enable Uploads" now turns off uploads',
        body: 'Switching it off in Admin hid the button in the classic view and stopped there — the new interface still offered Upload, and the upload itself went through either way. The setting is now enforced on the server and the button is hidden in both views. Uploading stays on by default, so nothing changes unless you deliberately turned it off.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'An address typed with a slash on the end no longer gives you "404 Not Found"',
        body: 'Reaching /kosync/ failed while /kosync worked, and 156 other pages behaved the same way — admin settings, your profile, statistics, search, shelf and author pages. Links inside the app were always fine, so this only bit you if you typed an address, used a bookmark, or followed one from a forum post. Both spellings now work, including behind a reverse proxy on a subpath.',
        category: 'Under the hood',
      },
      {
        title: 'The last English word on the admin settings page is translated',
        body: 'With the interface in another language, the "Default book language" dropdown still opened on "Show All" while every other label around it was translated. It now reads in your own language. The same dropdown in your account settings was already right; both pages now build it from one place, so they cannot drift apart again.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
    ],
  },
  {
    version: 'v4.1.27',
    date: '2026-08-02',
    items: [
      {
        title: 'The duplicates popup no longer names books you already deleted',
        body: 'If you removed duplicate copies in Calibre itself rather than in the web app, the popup carried on listing them, while the Duplicates page and a fresh scan both correctly said there was nothing left. It now re-checks your library before it appears, so a group whose books are gone drops out and a group that merely lost a copy shows the real remaining count. The sidebar duplicate badge counts the same way, so it was wrong in the same way and is fixed too.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'A duplicate you dismissed stays dismissed',
        body: 'Dismissals were matched against a label built from the title and author of whichever copy happened to sort first, so editing a book\'s metadata — or importing another copy — quietly changed the label and the duplicate came back on its own. Dismissals now hold on to an identity that metadata edits do not move.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'Marking a book unread now clears the dates and the device position too',
        body: 'The percentage reset, but "Started reading" and "Last synced" stayed on the page — and "Last synced" jumped forward to the moment you pressed the button, so a book you had just marked unread looked like it had synced seconds ago. The reading position your e-reader holds was left behind as well, which let a Kobo quietly restore the exact spot you had just cleared on its next sync. Books already left in that state by an earlier version display correctly again, with no migration.',
        category: 'Reading',
      },
      {
        title: 'Editing a book no longer freezes the site for everyone else',
        body: 'Saving from the edit-metadata screen, or switching on a metadata source, stopped the server answering anyone — not just the tab doing the work — for as long as the cover download or the lookup took, which on a slow host is up to 30 seconds. Both now do their network work off the request handler, so the rest of the site keeps responding. Measured during a 1.5 second cover download, other page loads went from 1 served with a 1.25 second worst case to 201 served with an 18 millisecond worst case.',
        category: 'Under the hood',
      },
      {
        title: 'The admin version table reports the Calibre and Kepubify you are actually running',
        body: 'Both rows showed a value stamped into the image when it was built, so if the binaries had been replaced or the converter path pointed somewhere else, the numbers on the page were not the ones in use — and the Statistics page, which read the real binaries, could disagree with no way to tell which was right. Both rows now read the binary itself. One that cannot be found, or cannot be run, now says which of the two it is instead of "Unknown".',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Russian is complete again on the edit-metadata screen',
        body: 'Three phrases in the custom-columns section were still in English on an otherwise fully Russian page: the "Custom columns" heading, the "Not set" placeholder shown for an empty column, and the hint telling you a field takes comma-separated values. Russian is back to every string translated.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
    ],
  },
  {
    version: 'v4.1.26',
    date: '2026-07-31',
    items: [
      {
        title: 'Conversion and metadata now run on a much newer Calibre',
        body: 'The engine behind format conversion, metadata reading and the ingest folder moved from Calibre 9.1 to 9.11, so ten releases of fixes land at once. If a book converted badly, arrived with the wrong details, or never made it out of the ingest folder at all, it is worth adding again.',
        category: 'Library',
      },
      {
        title: 'KOReader finds new versions of the sync plugin again',
        body: 'If you had pointed an update manager at this project to keep the Progress Sync plugin current, it stopped finding anything after v4.1.16 — nine releases in a row published no plugin file for it to see, so it kept reporting you were up to date while three plugin fixes went out without reaching your device. Releases that change the plugin now attach it automatically, and the KOReader page spells out which repository to point an update manager at.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'Settings pages work again behind a reverse proxy on a subpath',
        body: 'If you reach your library through a prefix that starts with the same letters as one of its own pages — /cwa being the obvious one — then CWA settings, duplicate detection, the statistics dashboard and the library-refresh button all came back as Not Found, while the ordinary Admin links beside them worked. All 37 of those pages and actions are reachable again, and a prefix written with a trailing slash is now accepted too.',
        category: 'Under the hood',
      },
      {
        title: 'Polish is now the most complete translation the project ships',
        body: 'With the language set to Polish, the admin screens, metadata editing, upload, shelves, the reader and a long tail of task and error messages still read in English. A further 273 phrases were worse than untranslated: they held unconfirmed guesses, which are dropped when the catalog is built, so English showed while Polish that said something else sat unused in the file. Polish covered 950 of 2,609 phrases and now covers all of them.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'German reads in German across several hundred more labels',
        body: 'With the language set to German, much of the new interface and a long tail of admin, task and error messages still showed in English. German covered 1,584 of 2,609 phrases and now covers 1,891. Two were actively wrong rather than missing — the Email Your Users heading read "edit user", and the warning for sending mail with nobody chosen asked you to select a book rather than a recipient.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
    ],
  },
  {
    version: 'v4.1.25',
    date: '2026-07-30',
    items: [
      {
        title: 'Removing a highlight in KOReader now removes it everywhere',
        body: 'Highlights you created synced fine, but deleting one reported "Server push failed" and the highlight stayed on the server — reopen the book on another device and it was still there. The plugin was refusing its own delete request before it ever reached the network, which is why nothing appeared in the server log either. Update the NextGen Progress Sync plugin to 4.1.25 on each device; updating the container alone will not fix it.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'Edit your own calibre columns in the new interface',
        body: 'Your custom columns — page counts, reading status, notes, shelf location — appeared on a book\'s page but there was nowhere to change them, so setting one meant switching back to the classic view. The edit screen now has a Custom columns section with the right control for each type: a number box, a date picker, a yes/no menu, a star rating, a text area for long notes, and a dropdown for enumerated columns.',
        category: 'Library',
      },
      {
        title: 'A column containing the word "None" no longer erases itself',
        body: 'Type None into a notes or comments column, on its own, and the column came back empty after saving — in both the new and the classic editor, with the save reporting success. Anything already in that column was lost. Number and date columns are deliberately unchanged: there the word still clears the field, as it always has.',
        category: 'Library',
      },
      {
        title: 'Use your own ComicVine key for comic metadata',
        body: 'ComicVine searches have always gone out on a single key shared by every install, so one busy library can use up the allowance for everyone and searches quietly come back empty. You can now enter your own free key in the Keys panel of the metadata search window and get an allowance of your own. Nothing changes if you would rather not — ComicVine keeps working out of the box.',
        category: 'Library',
      },
      {
        title: 'Brazilian Portuguese now covers much more of the interface',
        body: 'With the language set to Brazilian Portuguese, the Hardcover match screens, the announcement email form, backup and restore messages and a long tail of task and error messages still read in English. Worse, 57 phrases held provisional guesses that said something else entirely: "Hardcover ID applied successfully" was carrying the text for "{} user(s) removed successfully". All 57 are corrected and 120 more phrases are now translated.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'The admin page no longer links to a release that does not exist',
        body: 'On a build that was never stamped with a version — running from a source checkout rather than a published Docker image — the version read v0.0.0, and because that looks like an ordinary version it became a link to a release tag of that name, which 404s. It now renders as plain text when there is nothing real to point at, and it agrees with the version the app reports to other services.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'A mistyped API-key file path can no longer hang the server',
        body: 'If you supply a provider token by pointing HARDCOVER_TOKEN_FILE or COMICVINE_API_KEY_FILE at a file, the app reads that file when it needs the token. Point it at something that is not a plain file — a named pipe nothing is writing to, or a device like /dev/zero — and the read never finished: the whole app froze, or memory climbed until it was killed. Both now fail cleanly with a log line naming the file.',
        category: 'Under the hood',
      },
      {
        title: 'Ingest stops blaming a plugin you already installed',
        body: 'When an .acsm fulfillment ticket failed to convert, the log always said no ACSM-capable plugin was installed — even when one had run and had printed the actual reason it gave up. That sent people looking for a missing plugin instead of at the real problem. The log now repeats the plugin\'s own reason, and suggests installing one only when nothing handled the file.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.24',
    date: '2026-07-29',
    items: [
      {
        title: 'KOReader no longer deletes highlights it was unable to read',
        body: 'To work out what you removed, the plugin compares the highlights on your device now against the ones it last sent, and anything missing is reported to the server as a deletion. A read that came back with nothing — a book closed mid-sync, a locked database, an SD card pulled — was indistinguishable from a book you had cleared by hand, so every highlight in it was deleted, permanently. A sync that cannot see your highlights now leaves them alone; update the NextGen Progress Sync plugin to 4.1.24 on each device to pick this up.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'The new interface now reads in French and Dutch throughout',
        body: 'With the interface set to French or Dutch, much of it still showed English: the sidebar, search, upload, book pages, shelves and settings, along with the appearance and theme options and the whole list of search filter conditions. Nothing failed when this happened — a phrase with no translation quietly renders the English one — so it lasted until someone reading the screens noticed. Both languages are now complete across all 821 phrases the interface can translate, with wording matched to the older screens so tags and shelves keep one name everywhere; Russian is complete too.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Your install notices new releases again',
        body: 'The "update available" line on the admin page compared your version against a release list fetched once, when the container started. An install that had been running for a week was still comparing against week-old information, and restarting the container is the one thing someone who does not know an update exists has no reason to do. The latest release is now looked up when you open the page.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'A failed KOReader sync now tells you why',
        body: 'A sync that did not go through reported only "Server push failed". The plugin knew the reason and discarded it into a debug log that is off unless you have turned it on, so a sync that never left the device looked exactly like one the server had rejected. The reason now appears on screen and is recorded in crash.log.',
        category: 'Sync',
      },
      {
        title: 'Adding a book no longer fills the log with permission warnings',
        body: 'Every book that came in printed five warnings about a folder it could not write to. Nothing visible was broken, but because the one-time database upgrades could never record that they had finished, they ran again from scratch on every single import. The background services now agree on where the app keeps its own files, so the upgrades run once and the log stays quiet.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.23',
    date: '2026-07-28',
    items: [
      {
        title: 'A newly imported book keeps its own title and author',
        body: 'With automatic metadata fetching switched on, importing a book could quietly replace its details with those of an entirely different book — often another title by the same author. Whichever result a metadata site happened to list first was accepted, and the only thing checked was an ISBN, which a freshly imported file usually does not carry. Results are now matched on the title\'s identifying words and refused if they name a different author, so a book that cannot be matched is left exactly as it was imported.',
        category: 'Library',
      },
      {
        title: 'A book you just edited stays where it was in your library',
        body: 'Saving a change to a book and heading back to the library left that book missing from the grid until you reloaded the page. Where it did come back it arrived as the very last card of everything loaded, which from the top of a large library is indistinguishable from gone. An edited book now holds its place and shows its new title, author and series straight away.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'KOReader finds your book again after its file changes on the server',
        body: 'Progress sync identifies a book by a fingerprint of its file, and the plugin was reading that fingerprint out of KOReader\'s cache instead of the file on the device. Once a book\'s file changed on the server — a Calibre database rebuild, a metadata write-back, a re-import — the device kept reporting a fingerprint for a copy it no longer held, and progress stopped syncing. The plugin now works it out from the file it actually has; update the NextGen Progress Sync plugin to 4.1.23 on each device to pick this up.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'The edit pencil no longer sits on top of a book\'s series',
        body: 'The pencil on each book card floated over the card rather than sitting in a row of its own, and room for it was reserved by padding the "Read now" label. On a phone in Compact or Dense view there was not enough card to reserve, so the label broke across two lines and the pencil rode up into the author or series beneath the title. The two controls now share one row, and on the narrowest cards the pencil scales down and "Read now" gives way to its icon.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'A very long title or author name no longer breaks the book page on a phone',
        body: 'The header column beside the cover is only about 217 pixels wide on a phone. A word longer than that — a German compound title, a long transliterated name, a lengthy series title — ran past the edge and made the whole book page scroll sideways. Those lines now wrap mid-word when a word cannot fit on a line by itself. Ordinary titles look exactly as they did, because wrapping still prefers to break between words.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.22',
    date: '2026-07-27',
    items: [
      {
        title: 'A book that cannot be converted still lands in your library',
        body: 'If an incoming book could not be converted to your chosen format — a large PDF that ran out of time, a file Calibre chokes on, a format needing a plugin you do not have — it was dropped altogether: no entry in the library and the file gone from the ingest folder, while the log still reported success. The original file is now imported whenever a conversion fails, and a conversion that runs long ends as an ordinary failure instead of killing the import outright. Raising Ingest Timeout in CWA Settings raises the conversion limit along with it.',
        category: 'Library',
      },
      {
        title: 'The "read" mark on a cover now says Read',
        body: 'A finished book was marked with a small unlabelled tick in the corner of its cover, which was easy to miss at a glance — particularly in the light theme. It is now a green "Read" label at the bottom-left, the same place and wording the classic view uses, and it stays large enough to see on a phone or tablet. The label follows the language you read the interface in.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Books recorded as "ger", "fre" or "dut" show their real language',
        body: 'A language can be written two ways in book metadata, and only the form Calibre normally writes was recognised — so a book carrying the other form, common in library-catalogue records and some EPUB files, showed "Unknown" as its language, and importing one could be refused outright. Both forms are now accepted for all twenty languages where they differ. Whether a language counts as valid also no longer depends on the language you happen to read the interface in.',
        category: 'Library',
        link: { to: '/languages', label: 'Browse languages' },
      },
      {
        title: 'Pages no longer fail at random when the server is busy',
        body: 'The server kept one working copy of your library and shared it across everything it was doing at once, so a page being built could lose its data the moment another page finished — or the moment a background job such as a duplicate scan, thumbnail run or metadata backup completed. It surfaced as a different-looking error every time, and grew likelier the busier the server was, which hit big libraries and shared instances hardest. Every page load and every background job now works from its own copy.',
        category: 'Under the hood',
      },
      {
        title: 'Your library keeps working when its extra fields cannot be read',
        body: 'Book pages, the table view and both search screens ask your library for the extra fields you can add to a book in Calibre. If that lookup failed — the library mid-write, its folder moved, the definitions not there yet — those pages returned an error rather than simply leaving the extra fields out, even though the rest of the library was perfectly readable. They now load without them and note the reason in the log.',
        category: 'Under the hood',
      },
      {
        title: 'Opening your library runs one search instead of two',
        body: 'Every visit asked the server for the first page of books, then immediately asked again at a different size and threw the first answer away. Nothing looked wrong, but on a large library that first page is the slowest query there is, and it was running twice on every load for every reader. The grid now waits until it knows how many columns it has before asking.',
        category: 'Under the hood',
      },
      {
        title: 'Book pages stop scrolling sideways on a phone',
        body: 'Libraries catalogued with Library-of-Congress subject headings — "France -- History -- Revolution, 1789-1799 -- Fiction" and the like — carry tags wider than a phone screen, and the tag row would not break one onto a second line, so the whole book page could be dragged sideways. It hit anyone reading without an editor account, guests included, because the editing view already wrapped its tags. Long tags now wrap.',
        category: 'Library',
      },
      {
        title: 'The series line under a cover is easier to read',
        body: 'The small series text on a book cover was given the muted grey the rest of the interface uses and then faded a second time on top of that, which took it below the contrast small text needs to stay legible. The extra fade is gone, so the line is the muted grey it was meant to be.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.21',
    date: '2026-07-25',
    items: [
      {
        title: 'Guests can open and read books again',
        body: 'On a server with anonymous browsing turned on, a visitor who clicked "Read" got an error page in the classic view and was bounced back to the home page in the new one — no book, no explanation. Guests can now open a book and read it with the default appearance, while signed-in readers keep their saved theme, font and position.',
        category: 'Reading',
      },
      {
        title: 'Books you email to your e-reader now keep your place',
        body: 'If you send books with "Send to Reader" rather than downloading them, KOReader had no way to tell that the copy on your device was the one in your library, so your reading position never synced back. Emailed books are now registered the same way downloaded ones are, and progress syncs from the first page you read.',
        category: 'Sync',
      },
      {
        title: 'The quick tag box on a book page suggests tags you already use',
        body: 'Adding a tag from a book page offered no suggestions, so it was easy to type "sci-fi" onto one book and "Sci-Fi" onto the next and end up with two tags where you meant one. The field now completes against the tags already in your library as you type.',
        category: 'Library',
      },
      {
        title: 'On a phone, the Edit button no longer covers "Read now"',
        body: 'On a narrow screen the pencil sat on top of the button beneath it, clipping the label to "Read no…" and making it awkward to hit the one you wanted. The controls on a book cover now lay out so both stay readable and tappable.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your reading-progress export now identifies books properly',
        body: 'The export that external trackers read gave out only title and author, which is ambiguous for reissues, translations and common titles, and it wrote names like "William H. Keith| Jr." with a stray bar where a comma belongs. Each exported book now carries whatever identifiers Calibre holds for it — ISBN, Goodreads, Amazon and any custom types — and author names come out as they are written.',
        category: 'Sync',
      },
      {
        title: 'Search engines are told to stay out of your library',
        body: 'The address crawlers check for a crawling policy pointed at a file that had never existed, so every install answered "not found" and a public instance was free to be indexed, book pages included. Every install now serves a real policy asking well-behaved crawlers to keep out.',
        category: 'Under the hood',
      },
      {
        title: 'Firefox no longer draws permanent scrollbars down the page',
        body: 'Firefox 153 changed how it treats one of the scrollbar rules the app was using, and the effect landed the day people updated: bars that used to fade away became fixed, always on, and squeezed the content beside them. Both interfaces now describe scrollbars the standard way, so Firefox goes back to its own fading bars.',
        category: 'Under the hood',
      },
      {
        title: 'The home-screen icon on iPhone and iPad is the app icon again',
        body: 'Adding the library to an iOS home screen gave you a thumbnail of whichever page you happened to be on, because every page offered iOS an icon file it cannot use there. The correctly sized icon had been sitting unused in the app the whole time; it is now what iOS picks up, on the new interface and behind a reverse proxy on a sub-path alike.',
        category: 'Under the hood',
      },
      {
        title: 'When highlight sync fails, the server now says why',
        body: 'KOReader tells you "Server push failed" and nothing more, and the server was writing nothing at all — a rejected push, a book it could not match and a highlight it declined to store all left the log empty, and two of those even answered "success". Every highlight sync now leaves a line naming the book and what happened to it, so the answer is in your container logs.',
        category: 'Under the hood',
      },
      {
        title: 'Russian is now completely translated',
        body: 'One link added to the user menu in the last release was the only English text left in an otherwise fully Russian interface. Russian is now the one language in the app with every string translated and nothing falling back to English.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
    ],
  },
  {
    version: 'v4.1.20',
    date: '2026-07-24',
    items: [
      {
        title: 'A dropped request no longer signs you out',
        body: 'Clicking between shelves could spin and then land you on the sign-in screen, and signing back in did not hold for long — "remember me" included. Any request that failed to reach the server was taken as proof your session had expired, and the new interface then ended it for real, so one dropped request on a busy or slow server logged you out for good. It now checks whether you are still signed in before acting, and a request that simply did not get through is reported as an error.',
        category: 'Account',
      },
      {
        title: 'Star ratings can be set again on the edit page',
        body: 'Clicking a star did nothing on an unrated book and wiped the rating on a book that already had one, so there was no way to rate a book from the editor at all. Clicking now sets the rating you aimed at, half-stars included, and it saves with the rest of the form. The row no longer shifts sideways as the rating changes, either.',
        category: 'Library',
      },
      {
        title: 'Faster startup on large libraries',
        body: 'On a big library the container could sit for several minutes on boot before the app came up: the startup step that locates your library and settings database walked every file under /config and /calibre-library, book folders included. It now checks the usual location first and only falls back to a full scan when a database is not where it is expected, so most installs boot in seconds.',
        category: 'Under the hood',
      },
      {
        title: 'Russian and Brazilian Portuguese now cover the new interface',
        body: 'Parts of the new interface still fell back to English for both languages — the cover picker, smart shelves, search filters, the sign-in screen and the duplicate-scan controls. Those are now translated: 106 strings for Brazilian Portuguese, plus the duplicate-scan controls and annotation-sync labels for Russian. The Brazilian Portuguese smart-shelf button now reads "estante inteligente" to match the word used for shelves elsewhere. Pick your language in your account settings.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'The classic interface has a way to support the project',
        body: 'There was no link anywhere in the classic interface — only the new one had it — so anyone who wanted to chip in had to go looking. There is now a "Support Calibre-Web NextGen" entry in the user menu, in both the default and caliBlur themes.',
        category: 'Account',
      },
    ],
  },
  {
    version: 'v4.1.19',
    date: '2026-07-21',
    items: [
      {
        title: 'Guests can browse again without signing in',
        body: 'With anonymous browsing switched on, visitors were still met by a sign-in screen in the new interface and could not reach the library at all. Guests now land straight in the library, and the account menu offers them a Sign in link instead of a sign-out and an account page they could not open. Servers without anonymous browsing still require a login, exactly as before.',
        category: 'Account',
      },
      {
        title: 'KOReader highlight sync is fast again, and no longer reports a failure it did not have',
        body: 'If you send Kobo annotations on to Hardcover, every highlight was pushed while your reader waited — around ten seconds each, during which the whole server stopped answering anyone. Books with a few highlights ran past the reader plugin\'s time limit and showed "Server push failed" for a sync that had in fact been saved. Highlights are now saved and confirmed to your device immediately, with the Hardcover half handled in the background.',
        category: 'Sync',
      },
      {
        title: 'Kobo sync no longer un-downloads books from a smart shelf',
        body: 'If you sync only selected shelves and one of them is a smart shelf, a book already on your reader could come back with the download arrow on it, and re-downloading it lost your highlights and annotations. It happened when the library database was mid-rewrite — routine during an automatic ingest — and a few books were misread as no longer being on the shelf. Shelf membership is now read in a way that does not depend on that timing.',
        category: 'Sync',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Smart shelves now have the same Kobo sync controls as ordinary ones',
        body: 'Marking a smart shelf for Kobo sync meant opening the rule editor and re-saving the whole shelf; the "Enable Kobo sync" button that ordinary shelves have was missing. It is now on the smart-shelf page next to Edit and Duplicate, and appears only when your server actually supports it. The page also warns you, as ordinary shelves already did, when your account is still set to sync your whole library — which quietly makes the mark do nothing.',
        category: 'Sync',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'You can start a duplicate scan from the new interface',
        body: 'The Duplicates page had no way to start a scan: the button lived on the classic page, and the "a full scan is needed" notice pointed at a settings page that has no such button. There is now a "Scan for duplicates" button that runs the scan in the background and tells you when it is queued. The Admin panel\'s Duplicate Books row now opens the duplicate-detection settings — matching rules, scan schedule, automatic resolution — instead of repeating the sidebar link.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'Russian, Ukrainian, Greek and Japanese libraries sort correctly again',
        body: 'A recent fix that ignores accents when sorting was applying itself to every alphabet, so Й and И, Ї and І, ά and α, and が and か each collapsed into one letter in the book list, the A–Z filter and OPDS feeds. Accent folding is now limited to Latin text, and the other alphabets keep their own letters.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Open tabs no longer poll the server all day',
        body: 'Any page left open kept asking whether duplicate books had been found — roughly 1,400 requests an hour per tab on a library where nothing was happening, filling reverse-proxy logs for no reason. The check now runs on page load, when you return to a tab, and while a scan is genuinely under way, then stops. The duplicates badge and its notification still appear on their own when a scan finishes.',
        category: 'Under the hood',
      },
      {
        title: 'Faster container startup',
        body: 'Every boot ran a Calibre installation step on a container that already had Calibre in it — about twelve seconds of a one-minute startup on the hardware where this was reported. The binaries were always in the image; the shortcuts the startup check looks for were not, so the check failed and the install ran again. Those are now built in, and the step finishes in well under a second.',
        category: 'Under the hood',
      },
      {
        title: 'Brazilian Portuguese covers the new interface',
        body: 'Around 120 strings added in recent releases had no pt-BR translation yet, so Brazilian Portuguese readers saw them in English — reading progress, the cover picker, the account and profile actions, and most task and error messages. All of them are now translated, along with corrections to some existing wording. Pick your language in your account settings.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
    ],
  },
  {
    version: 'v4.1.18',
    date: '2026-07-20',
    items: [
      {
        title: 'Marking a shelf for Kobo sync now actually syncs that shelf',
        body: 'Marking a shelf for Kobo sync did nothing on its own, and nothing said why: your account also has to be set to sync only selected shelves. The shelf page now says so where you make the mark, with a one-click switch. Turning that setting on also correctly tells the reader to let go of the books that are not on a selected shelf — they leave the device and stay in your library here.',
        category: 'Sync',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Export your KOReader reading progress',
        body: 'A new read-only endpoint returns every book you have reading progress for — title, authors, percentage, and when you started and last read it — so you can feed it into another service such as a media tracker. Call GET /kosync/export with your username and an app password, the same way the other KOReader sync endpoints authenticate. It only ever returns your own progress.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'Book covers keep their edges',
        body: 'A cover whose own artwork happens to match your theme background used to lose its outline and look like it was floating loose on the page. Every cover now carries a thin themed outline — in the library grid, on the book page, in the Discover and author strips, in the table view, and in the duplicate list.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'An error on one page no longer blanks the app',
        body: 'If something went wrong while a page was drawing — a smart shelf that would not open, a reader whose files could not be fetched after an upgrade — the screen went white with no message and no way back. That is now caught and shown as a short "Something went wrong" screen with Reload and Back to library, plus the technical detail if you want it for a bug report. Navigating away clears it.',
        category: 'Under the hood',
      },
      {
        title: 'Changing a Kobo sync setting from the user list takes effect',
        body: 'Admins can switch a user to "sync only selected shelves" from the user table as well as from that user\'s own settings page, but only the settings page told the reader to drop the collections it should no longer sync. Both routes now behave the same, for one user or several at once, and a save that fails says so instead of reporting success.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Russian is complete again',
        body: 'A dozen strings added in recent releases had no Russian yet, so Russian readers saw them in English — the account and Kobo shelf-sync settings, the format picker and converter, and the error screen among them. All of them now read in Russian.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Startup logs account for every second',
        body: 'If your container took a long time to come up, the timestamped logs showed unexplained gaps because two startup steps never announced themselves — you could not tell whether a step was running slowly or had not started. The library-mount step and the web server now both log as they begin, so a slow boot points at a named step.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.17',
    date: '2026-07-19',
    items: [
      {
        title: 'See which series a book belongs to from the shelf',
        body: 'Book cards in the library, in search results, and on shelves now show the series and position under the title and author, so “Dune #2” reads at a glance instead of needing the book opened. Books outside a series look exactly as before.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'The library remembers how you like it sorted',
        body: 'Changing the Library sort or the Unread/Read filter used to snap back to the default on the next page load. Your choice is now kept in the browser and restored when you come back. Series, author, and other scoped views keep their own natural order.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Book card actions are reachable on a tablet',
        body: 'On iPads and other touch devices, removing a book from a shelf and quick edit were hidden behind a hover that never happens, and the Read now buttons sat at different heights depending on title length. The actions are now always visible on touch hardware and line up in a straight bottom row. Desktop keeps the uncluttered hover treatment, with keyboard focus revealing the same actions.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Converting a book offers the formats that actually work',
        body: 'The convert control on the book edit page was a free-text box, so a typo or an unsupported target failed after the job started. It now reads “Convert from EPUB to MOBI” with two dropdowns: sources are limited to what your converter can read, and the target list leaves out the format you are converting from.',
        category: 'Library',
      },
      {
        title: 'The duplicate-scan notice can be dismissed for good',
        body: 'Dismissing the one-time “run a full duplicate scan” notice returned a server error on a standard container and the notice came straight back, because the app recorded the dismissal somewhere it is not allowed to write. It is now stored on your config volume like other per-user settings, so it stays dismissed across restarts and upgrades.',
        category: 'Admin',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'The container starts faster and writes less to disk',
        body: 'Every boot re-set ownership across the whole application tree — about 1,800 files — costing a few seconds to half a minute, and on some storage back-ends copying all of them into the container’s writable layer. Startup now touches only the handful of folders the app actually writes to.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.16',
    date: '2026-07-17',
    items: [
      {
        title: 'Support CWNG without hunting for a link',
        body: 'The app can now show occasional project announcements in its top banner, starting with a Ko-fi support message. Selecting the message opens Ko-fi and dismisses it, the choice is remembered, and a permanent Support on Ko-fi link now lives in the Help menu.',
        category: 'Under the hood',
      },
      {
        title: 'Install the current KOReader sync plugin from the release',
        body: 'GitHub releases stopped including the ready-to-install cwasync.koplugin.zip after v4.1.11, even as highlight and deletion-sync fixes moved forward. The archive is back for v4.1.16 and carries the current plugin version.',
        category: 'Sync',
      },
      {
        title: 'More of the interface speaks Russian and Brazilian Portuguese',
        body: 'Russian now covers its last 48 English fallbacks, including tag renaming, smart-shelf errors, page errors, and the Hardcover token-file notice. Brazilian Portuguese adds about 150 translations across the reader, shelves, and admin screens and corrects four misleading messages.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
    ],
  },
  {
    version: 'v4.1.15',
    date: '2026-07-17',
    items: [
      {
        title: 'Changing a cover no longer freezes the server for everyone',
        body: 'Opening the cover picker on one book used to make every other page hang for as long as the slowest metadata source took to answer — up to about twelve seconds — and the Search metadata button on the edit page did the same. Cover and metadata searches now run without holding up anyone else, and the search itself is no slower.',
        category: 'Library',
      },
      {
        title: 'Books with several authors are readable again',
        body: 'Authors were joined with a comma, but a name can contain a comma itself, so two authors ran together as “Dumas, Alexandre, Maquet, Auguste” with no way to tell where one person ended. Authors are now separated with “&”, matching the classic interface, Calibre, and the edit box. Tags, languages, and publishers still use commas.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your library stays your library after saving a default view',
        body: 'Saving a default view used to replace the library home with the Advanced search form, retitle the page, and hide the library heading and Discover strip. The library now simply shows the books your default view selects, with a note saying so and a link to show all books again.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'New accounts start with the theme you chose',
        body: 'Whichever theme an admin picked under Admin → Theme, some new accounts still started on Dark — self-registered accounts on upgraded servers, and every account created by OAuth, LDAP import, or an external login. All seven ways an account can be created now use the theme you configured.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Automatic duplicate resolution respects your cooldown',
        body: 'Setting a cooldown between automatic resolutions stopped duplicate resolution from running at all, and the log counted the wait upward instead of down. Servers east of UTC saw the opposite — the cooldown was ignored entirely. The cooldown you type is now the one that is used, and your existing resolution history is untouched.',
        category: 'Admin',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'KOReader offers the current sync plugin again',
        body: 'Updating the plugin from inside KOReader kept offering the version from 13 July, so three shipped fixes — highlights and notes syncing into your library, highlight deletions reaching the server, and a guard against a device deleting highlights it never had — never arrived on the device. The current plugin is published again, and publishing it is no longer a manual step. Downloading it from your own server’s KOReader page always gave you the current copy.',
        category: 'Sync',
      },
      {
        title: 'Faster container startup on large libraries',
        body: 'Every start walked your whole Calibre library twice to set permissions, and re-walked a folder inside /config that was already covered. Each folder is now visited once, which shortens startup the most on large libraries.',
        category: 'Under the hood',
      },
      {
        title: 'Russian reading progress reads correctly aloud',
        body: 'Screen readers announced reading progress in Russian as “Прочитано: 45% r”, with a stray letter left over from the English wording. It only ever affected people using a screen reader, since the text is spoken rather than shown. Brazilian Portuguese was already correct.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.14',
    date: '2026-07-16',
    items: [
      {
        title: 'Hide a book without hiding it from everyone',
        body: 'You can now hide a book from your own new-interface library without deleting it or changing what anyone else sees. Use Hide beside Delete on a book, then turn on Show hidden books in View settings whenever you want it back; admins can disable the feature with Allow users to hide books.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Signing in takes you where you meant to go',
        body: 'A sign-in from the new interface now returns to the page you requested instead of ending at a “page doesn’t exist” screen. With no destination, password and magic-link sign-ins open the library, while unsafe links to another site are rejected.',
        category: 'Account',
      },
      {
        title: 'KOReader highlights stay safe across devices',
        body: 'A second KOReader device no longer erases highlights made on the first, and a highlight you deliberately delete now disappears from Calibre-Web NextGen too. The book page also shows KOReader progress when the book already had a read/unread record; update the bundled Progress Sync plugin for device-side highlight deletion.',
        category: 'Sync',
      },
      {
        title: 'One clear switch for Hardcover sync',
        body: 'Hardcover setup now has one server-wide switch for reading progress and scheduled ID fetching, with correct environment-variable and secret-file guidance. Existing enabled setups stay enabled, and startup logs explain the configuration sources without exposing the token.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Choose the theme new accounts start with',
        body: 'The Admin theme picker now really sets the default for new accounts and offers System, Light, Dark, Sepia, High contrast, and Midnight. Your own theme remains a personal choice under Account → Theme.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Moving-date smart shelves work in both interfaces',
        body: 'The classic smart-shelf editor now offers working “in the past N days” rules for Publication Date and Date Added. Both editors share the same field and operator definitions, so their choices can no longer drift apart.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Rename tags where you browse them',
        body: 'Editors can now rename a tag from its new-interface page, and the corrected name updates every linked book. Author, series, tag, publisher, and language pages also put the real entity name in the browser tab instead of leaving a loading placeholder there.',
        category: 'Library',
        link: { to: '/tags', label: 'Browse tags' },
      },
      {
        title: 'The classic and new interfaces agree more often',
        body: 'Classic catalog read checkboxes now match book details, dismissing the “Try the new UI” banner stays dismissed after updates, and advanced settings say up front when they open in the classic view. These small handoffs should now feel intentional instead of surprising.',
        category: 'Account',
      },
      {
        title: 'Signing out respects your interface choice',
        body: 'A browser that prefers the new interface now returns to its new-interface login page after sign-out instead of unexpectedly switching to the classic login. New browsers, disabled-SPA servers, non-browser clients, and reverse-proxy subpaths keep their existing behavior.',
        category: 'Account',
      },
      {
        title: 'More of the interface speaks Russian and Brazilian Portuguese',
        body: 'New book actions, upload feedback, hide/archive states, smart-shelf dates, themes, and accessibility announcements now have broader Russian and Brazilian Portuguese coverage. The translation pipeline also stops unreviewed fuzzy guesses from appearing complete and then falling back to English at runtime.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Translated catalogs stay useful in very large libraries',
        body: 'Entity-page prompts and search labels now follow the signed-in language consistently, rather than leaking route names or the browser’s locale. Most-downloaded lists also keep loading when a library is large enough to exceed SQLite’s single-query parameter limit.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.13',
    date: '2026-07-14',
    items: [
      {
        title: 'Reloading metadata no longer renames your books',
        body: 'Reload metadata now reads PDF, FB2, comic, audio, EPUB, and KEPUB files, not just EPUBs, and applies only the details a file actually contains. A book whose file has no title or author keeps the title and authors you curated instead of being renamed after its filename, and editors can run it from the new book page. Uploading a PDF also picks up the author recorded inside the file.',
        category: 'Library',
      },
      {
        title: 'Your KOReader highlights come back to the library',
        body: 'Highlights and notes you make in KOReader can now sync into Calibre-Web NextGen and appear in the Highlights list on each book’s page. They survive edits from more than one device, so notes made on your phone and your e-reader don’t overwrite each other.',
        category: 'Sync',
      },
      {
        title: 'Two more places to find book metadata',
        body: 'Metadata search can now pull results from Goodreads and bol.com once you turn on their best-effort providers, which helps for English and Dutch books. Both are off by default and need no API key; if either site blocks a request, your other enabled sources keep working.',
        category: 'Library',
      },
      {
        title: 'Set a default view for your library',
        body: 'If you always want the same starting filter — hiding comics by tag, say — you can now save any advanced search as your library’s default view. The choice follows you across devices, with a one-click way to clear it.',
        category: 'Library',
        link: { to: '/search', label: 'Open search' },
      },
      {
        title: 'See when each book was added and last changed',
        body: 'Book details and the sortable table now show when a book was added to your library and when its metadata last changed, restoring information that was only visible in the classic interface.',
        category: 'Library',
        link: { to: '/table', label: 'Open Table view' },
      },
      {
        title: 'Fix a book title without leaving the table',
        body: 'Editors can now correct a book’s title directly in the sortable table, with keyboard-friendly Save and Cancel controls. Viewers still see a read-only table.',
        category: 'Library',
        link: { to: '/table', label: 'Open Table view' },
      },
      {
        title: 'Your reading layout follows you everywhere',
        body: 'The new in-browser reader now keeps your font, text size, margins, line height, and page theme with your account, so your preferred layout carries between browsers and between the classic and new interfaces. Changing one setting no longer wipes the others, and the appearance panel works with touch and keyboard on phones and desktops.',
        category: 'Reading',
      },
      {
        title: 'Load your grid the way you like it',
        body: 'Book grids can now load a set number of complete rows at any cover density, Discover honors the random-book count your server sets, and on touch screens the Read now action lines up along the bottom of each card.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Build moving-date smart shelves in the new interface',
        body: 'The new interface’s smart-shelf rule builder now offers Publication Date and Date Added fields with day-based operators, so a shelf like “added in the last 30 days” keeps itself up to date. This was previously only possible in the classic builder.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Hardcover reports its status correctly',
        body: 'The Fetch Metadata Keys panel now shows Hardcover as Configured when its token comes from an environment variable or a secret file, instead of looking unset. Hardcover auto-fetch also records each run on the Stats & Activity page, which had been staying blank even though the work finished.',
        category: 'Under the hood',
      },
      {
        title: 'The favorite star updates the moment you click',
        body: 'On the classic book page, the favorite star now fills or empties as soon as you click it, instead of waiting for the page to reload.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.12',
    date: '2026-07-13',
    items: [
      {
        title: 'Fit more books on screen, especially on your phone',
        body: 'Library View settings now offer Comfortable, Compact, and Dense layouts, so a phone can show two, three, or four complete covers per row instead of one — and wide desktop screens use their full width. Your choice is remembered in that browser, and covers are never cropped.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Read a series as a list, not just a wall of covers',
        body: 'Series pages now have a grid/list switch, so you can swap the cover grid for a readable, compact list. The toggle is keyboard- and touch-accessible and remembers your choice.',
        category: 'Library',
        link: { to: '/series', label: 'Browse series' },
      },
      {
        title: 'A calmer book page on mobile',
        body: 'On a phone, book details now keep the cover and title together instead of pushing the description off-screen, collapse long tag lists behind a Show all control after the first eight, and show your synced reading position as a progress bar.',
        category: 'Library',
      },
      {
        title: 'Keep high-resolution covers even with Amazon metadata turned off',
        body: 'The cover picker now uses a book’s stored ISBN to offer the high-resolution Amazon cover on its own, so you can leave the sometimes-unreliable Amazon metadata provider disabled without losing that cover source.',
        category: 'Library',
      },
      {
        title: 'Bring back the Table view from Customize navigation',
        body: 'If you hide the Table view, you can now restore it right from Customize navigation in the new interface — no need to switch back to the classic view. Open Customize navigation and use Show Table view.',
        category: 'Library',
        link: { to: '/table', label: 'Open Table view' },
      },
      {
        title: 'Your book page shows the real filename and current file sizes',
        body: 'A browser-uploaded book again shows its real imported filename as “Imported as,” instead of an internal timestamp or staging prefix. And reloading metadata now rechecks each file on disk and updates stale EPUB/PDF sizes, so an obsolete size no longer blocks Send to eReader.',
        category: 'Library',
      },
      {
        title: 'New books sync your KOReader progress right away',
        body: 'A book added while the server is running used to report “No book found” in KOReader until it was downloaded once or the server restarted, leaving your progress detached. Newly imported books now register for filename-matching sync as part of ingest, so progress flows immediately.',
        category: 'Sync',
      },
      {
        title: 'A replaced book leaves your Kobo’s list when you delete it',
        body: 'When you delete a side-loaded book that was replaced, your Kobo’s My Books list no longer keeps a duplicate dead entry. Hard-delete sync now uses the removal response Kobo firmware honors, while official Kobo-store sync keeps working.',
        category: 'Sync',
      },
      {
        title: 'One tidy sign-in row for magic links and SSO',
        body: 'The login page no longer stretches magic-link and single-sign-on choices into separate sections. Every configured method now appears in one compact “Login with” row, under the display names you set.',
        category: 'Account',
      },
      {
        title: 'More of the interface in Russian and French',
        body: 'Data-driven sidebar, filter, and sort labels now translate like the rest of the interface — Russian picks up the remaining menu translations and French gains the library, search, and sort labels. Set your language in Account settings.',
        category: 'Under the hood',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Shelf controls stay inside a phone screen',
        body: 'On a narrow phone, a shelf’s rename, visibility, Kobo, reorder, and delete controls now wrap within the shelf instead of pushing the page wider than the screen.',
        category: 'Library',
      },
    ],
  },
  {
    version: 'v4.1.11',
    date: '2026-07-12',
    items: [
      {
        title: 'Light mode — and five more themes — for the new interface',
        body: 'The most-requested feature is here. The new interface now has a real theme picker in your account settings: choose System (which follows your device’s light/dark setting), Light, Dark, Sepia, High contrast, or Midnight for OLED screens. Your choice is saved to your account and holds across every screen, with readable contrast throughout.',
        category: 'Account',
        link: { to: '/account', label: 'Choose your theme' },
      },
      {
        title: 'Read a book in one click from the grid',
        body: 'Book cards now have a Read now action that opens the book straight in the reader instead of going through the details page first. It works for EPUB, PDF, comics, text and audio, and is fully keyboard- and screen-reader-accessible.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Admins can email a password reset from the new interface',
        body: 'An admin can now reset another user’s password from their user card without switching to the classic view. The new password is generated on the server and emailed to the user — it never appears in the browser, and you can’t reset your own, the Guest, or a user without an email address.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Smart shelves that keep themselves current',
        body: 'Smart shelf date rules can now use moving windows like “in the past 28 days” for Publication Date and Date Added, so a shelf for the last month or six months stays up to date instead of freezing a fixed date into the rule.',
        category: 'Library',
        link: { to: '/magic', label: 'Smart shelves' },
      },
      {
        title: 'Calibre custom columns on the new book page',
        body: 'Custom columns you set up in Calibre — such as a Pages count — now appear on the redesigned book page with the right type and formatting. Zero and “No” values show correctly instead of disappearing.',
        category: 'Library',
      },
      {
        title: 'Accented titles and names sort where you expect',
        body: 'Accented letters like È and É now sort with their base letter across the library, search, the new interface and OPDS, instead of being stranded at the end or in a separate bucket. Spanish Ñ stays a distinct letter after N, and German ß orders as “ss”.',
        category: 'Library',
      },
      {
        title: 'A slow export no longer freezes the whole server',
        body: 'One pathological PDF export used to make every other page hang for up to 90 seconds. Metadata exports now run in a bounded background pool, so health checks and unrelated requests stay responsive while a slow export finishes.',
        category: 'Under the hood',
      },
      {
        title: 'An expired session sends you back to the login page',
        body: 'Behind a reverse proxy (Authelia, OIDC, oauth2-proxy), an expired session used to leave the new interface showing a “Failed to fetch” error instead of the login page. Now it returns you to log in — and Sign out makes the top-level logout request that logs you out of your proxy too.',
        category: 'Account',
      },
      {
        title: 'See your Hardcover token’s status at a glance',
        body: 'Basic Configuration now shows whether your Hardcover token is present, accepted, or rejected/expired — and its expiry date when the token provides one — instead of leaving you to dig through the logs.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Edit the send-to-e-reader message from your Account page',
        body: 'Admins can now edit the server-wide send-to-e-reader email body from the redesigned Account page, which previously exposed only the recipient and subject. Non-admin accounts can’t see or change the shared template.',
        category: 'Account',
        link: { to: '/account', label: 'Open Account' },
      },
      {
        title: 'A tidier sidebar and one search box',
        body: 'Upload is now a clearly labelled button in the Library toolbar instead of another sidebar row; the Customize control moved to a quiet footer spot rather than dominating the top of the rail; and the Library no longer shows two separate search boxes that did the same thing.',
        category: 'Library',
      },
      {
        title: 'Covers show in full again',
        body: 'Covers whose artwork isn’t a standard 2:3 shape are no longer cropped to fill the card — they fit the whole image inside it, and the cover picker shows the complete artwork when you’re choosing between editions.',
        category: 'Library',
      },
      {
        title: 'Uploading books is more reliable and accessible',
        body: 'The new interface’s upload now uses the browser’s native file control, so drag-and-drop and tap-to-choose share one reliable path, repeat uploads are blocked while one is pending, and queued or rejected results are announced to assistive technology.',
        category: 'Library',
      },
      {
        title: 'Shuffling Discover no longer makes the page jump',
        body: 'The Discover picks now stay in place while a fresh random set loads and update in one step, so the library no longer jumps up and down when you shuffle. Screen readers are told when the shuffle starts and finishes.',
        category: 'Library',
      },
      {
        title: 'Edits show up in search right away',
        body: 'After you change a book’s title or author in the new interface, searching now reflects the change immediately instead of still turning up the old value.',
        category: 'Library',
      },
      {
        title: 'Reach your whole library, however you browse',
        body: 'If the grid’s automatic loading didn’t kick in you could be stranded on the first pages. There’s now a keyboard-accessible Load more button that stays available whenever more books remain.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
    ],
  },
  {
    version: 'v4.1.10',
    date: '2026-07-11',
    items: [
      {
        title: 'Your reading position follows you between both readers',
        body: 'Turn pages in the classic reader, then open the same book in the new interface (or the other way around), and it now resumes exactly where you left off. Both readers save your position to your account continuously — not just when you tap the bookmark button — and your last spot still restores when you are offline.',
        category: 'Reading',
      },
      {
        title: 'Delete a book from the new interface',
        body: 'The new book page now has a Delete button, so you no longer have to switch to the classic view to remove a book. It asks for confirmation, removes the book and its files, and returns you to your library. The button only appears if your account has permission to delete books.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Set a rating with a click, half stars included',
        body: 'The new editor now has an inline five-star rating control. Click either half of a star for half-star precision, nudge it with the arrow keys, or clear the rating entirely — no dropdown to open.',
        category: 'Library',
      },
      {
        title: 'A compact list view for authors, series and tags',
        body: 'Browse pages for authors, series, tags, publishers and more now have a grid/list toggle. Switch to full-width rows that show each name and its book count; your choice is remembered in this browser, including on mobile.',
        category: 'Library',
        link: { to: '/authors', label: 'Browse authors' },
      },
      {
        title: 'Turn metadata sources on or off in the new editor',
        body: 'When you fetch metadata in the new editor you can now switch individual sources — like Hardcover — on and off, just as you can in the classic view. The choice is saved to your account, so it is the same in either interface.',
        category: 'Library',
      },
      {
        title: 'The Publication date field is back in the new editor',
        body: 'The redesigned editor has a Published date input again, so you can set or clear a book’s publication date without switching to the classic UI. It is prefilled from the book’s current date and can be cleared to reset it.',
        category: 'Library',
      },
      {
        title: 'KOReader keeps your furthest position across devices',
        body: 'Syncing from a device that was behind no longer overwrites a further position saved from another device, and clock differences between devices no longer make a real forward sync look like a rewind. Marking a finished book unread also clears its KOReader position so you can start it over.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'A “Currently Reading” feed for OPDS apps',
        body: 'The OPDS catalog now offers a feed of exactly the books you have in progress, instead of lumping them into the broad “not finished” group. It respects the same visibility and shelf restrictions as the rest of your OPDS catalog.',
        category: 'Sync',
      },
      {
        title: 'Send-to-e-reader shows your saved address again',
        body: 'The new interface’s Send dialog now prefills the e-reader address saved in your account, instead of a blank field that made it look lost. Type a different address to override it for one send, or clear it to fall back to your saved one.',
        category: 'Library',
        link: { to: '/account', label: 'Check your e-reader address' },
      },
      {
        title: 'Hardcover metadata fetching is more reliable',
        body: 'Several Hardcover issues are fixed: the “Run Hardcover Auto-Fetch” tool no longer stops with an internal error partway through, automatic fetching during ingest works again when a token is set in the environment, and two people on the same server can now share one Hardcover token.',
        category: 'Under the hood',
      },
      {
        title: 'The new login page shows your configured SSO button label',
        body: 'If you sign in with OpenID Connect and set a custom button label, the new interface’s login button now shows that label instead of the internal provider name — matching what the classic login page has always shown.',
        category: 'Account',
      },
      {
        title: 'Clearer server logs around covers and metadata',
        body: 'Saving a cover for a PDF-only book no longer ends with a misleading failure message, editing one book no longer floods the log with repeated “file not found” warnings, and author-sort warnings now name the affected book and point to where you can fix it. These are log-quality fixes with no change to your library.',
        category: 'Under the hood',
      },
      {
        title: 'Smaller fixes and polish',
        body: 'The classic book page’s read checkbox now matches the book’s actual state, the edit pencil on a book card can be opened in a new tab, the Help menu’s “Report Issue” link opens the bug-report form, and four remaining Russian interface strings are now translated.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.9',
    date: '2026-07-11',
    items: [
      {
        title: 'Refresh your library from the new interface',
        body: 'The new interface now has a Refresh button in the library toolbar, so after you add books to your ingest folder you can trigger a scan without switching back to the classic view. It reports progress and reloads the grid when new books appear.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Remove and recolor highlights while reading',
        body: 'In the in-browser reader you can now tap an existing highlight to change its color or remove it — previously highlights could only be created, never cleared. The change is saved, so a removed highlight stays gone after you reload.',
        category: 'Reading',
      },
      {
        title: 'The metadata editor suggests values as you type',
        body: 'Editing a book in the new interface, the Tags, Authors, Series, Publishers and Languages fields now suggest values already in your library, so a small spelling difference no longer creates a near-duplicate tag or series. Pick from the list or keep typing to add a new one.',
        category: 'Library',
      },
      {
        title: 'The new interface stays chosen',
        body: 'The new interface became the default browser experience in this release. The classic interface remained available as a compatibility fallback while the transition continued.',
        category: 'Account',
      },
      {
        title: 'Half-star ratings display correctly',
        body: 'A book rated a half-star (like 3.5) now shows a cleanly half-filled star on its page, instead of a shrunken star floating inside the outline.',
        category: 'Library',
      },
      {
        title: 'Admin configuration pages open in place',
        body: 'On the Admin page, the "More server configuration" buttons now open in the same tab instead of spawning a new one each time — no more piled-up windows when you visit the deeper settings screens.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'OPDS feeds are easier to tell apart',
        body: 'In an OPDS reader, an alphabetical sub-list or a specific author, category, series, rating, format or language now names itself in the feed title — "Authors (V)", "Categories: Fantasy", "Ratings: 4.5 Stars" — so your feed list is no longer a wall of identical names.',
        category: 'Sync',
      },
      {
        title: 'Set the Hardcover token by environment variable',
        body: 'A Hardcover API token set through the HARDCOVER_TOKEN environment variable now works everywhere in the app, and the Admin page notes when an environment token is active. You can also keep the token in a file with the new HARDCOVER_TOKEN_FILE variable.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Cleaner startup logs',
        body: 'The container no longer prints an alarming "desktop integration failed" warning with a traceback on first start — that step is skipped cleanly in a headless server, so a healthy startup now looks healthy.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.8',
    date: '2026-07-10',
    items: [
      {
        title: 'See when you started a book and when it last synced',
        body: "If you read with a Kobo or KOReader, a book's page now shows the date your reading progress first synced and when it last did — so you can tell how long a book has been in progress and whether its saved position is current.",
        category: 'Sync',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Show tags as a column in the table view',
        body: 'The table view can now show each book\'s tags in their own column, next to Series — useful when you\'re skimming or editing metadata and want genres and subjects at a glance. Toggle it with the "Columns" button.',
        category: 'Library',
        link: { to: '/table', label: 'Open the table view' },
      },
      {
        title: 'Book lists load as you scroll',
        body: 'The Library grid, table view, shelves, smart shelves, and search results now load the next page automatically as you near the bottom — one continuous scroll instead of a "Load more" button.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'The duplicates notice respects your archive',
        body: 'If you archived one book of a duplicate pair, the sidebar badge and pop-up notice kept counting it even though the duplicates page showed nothing. The count now honors archived and hidden books, so the badge and the page agree.',
        category: 'Library',
        link: { to: '/duplicates', label: 'Review duplicates' },
      },
      {
        title: 'Reordering the sidebar feels smooth and physical',
        body: 'In the Customize panel, dragging a section now lifts the row and glides the others aside instead of snapping and jittering — the same on mouse, touch, and pen. Keyboard reordering animates through the same motion, and it all falls back to instant when your system prefers reduced motion.',
        category: 'Library',
      },
      {
        title: 'OPDS feeds show their own names',
        body: 'In an OPDS reader app, every feed used to carry the same title — your library\'s name — so the feed list was a wall of identical entries. Each feed now shows its own name (a shelf shows its shelf name, a search shows the query).',
        category: 'Sync',
      },
      {
        title: 'Better automatic Hardcover matches',
        body: 'Automatic Hardcover metadata matching now scores the full set of search results instead of only the first ten, so the right edition is found more often without a manual review.',
        category: 'Library',
      },
      {
        title: 'Author names with commas display correctly',
        body: 'An author like "William H. Keith, Jr." showed a raw "|" where the comma should be on book cards and the book page in the new interface. The stored form is now converted for display everywhere.',
        category: 'Library',
      },
      {
        title: 'Downloads work for apps that skip the browser identifier',
        body: 'Some OPDS readers, download managers, and scripts omit the User-Agent header; those downloads hit a server error instead of the book. They now download normally.',
        category: 'Under the hood',
      },
      {
        title: 'The new interface translates more completely',
        body: 'Many menu items and whole screens — admin settings, the cover picker, advanced search, the book editor — stayed English even in fully translated languages, because their strings were never collected for translation. They are now, and the Russian translation received a round of corrections.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.7',
    date: '2026-07-08',
    items: [
      {
        title: 'Book pages show ratings and more by the author',
        body: 'A book\'s page in the new interface now shows its star rating, and a "More by this author" row underneath, so a book page is a place to keep browsing instead of a dead end. Books without cover art or a description no longer leave the page looking half-empty.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Removing a duplicate clears the old copy from your Kobo',
        body: 'When the duplicate-scanner replaces an older copy of a book with a newer one, the server now tells a synced Kobo that the old copy is gone — a signal it never sent before, so removed duplicates could linger on the device. (Some Kobos may still keep a removed side-loaded book until it\'s archived on the device; we\'re improving that next.)',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'Uploading a format no longer duplicates the book',
        body: 'Adding a new format to a book — especially one with a very long filename — could import it as a separate, duplicate book instead of attaching to the original. New formats now land on the right book.',
        category: 'Library',
      },
      {
        title: 'Converting from plugin formats like KFX works again',
        body: 'Converting a book from a format that needs a Calibre input plugin — KFX and others — failed with "No plugin to handle input format" even with the plugin installed, because the converter wasn\'t reading your plugins folder. It now does.',
        category: 'Library',
      },
      {
        title: 'Changing a cover updates the file, not just the library',
        body: 'Picking a new cover updated it in your library but left the old image embedded in the book file, so downloads and the "currently embedded" preview stayed on the old art. The new cover is now written into the book itself.',
        category: 'Library',
      },
      {
        title: 'Marking a book unread clears "Currently reading" too',
        body: 'Following last release\'s progress reset: marking a book unread now also clears the "Currently reading" marker, which could otherwise stick even after the percentage was gone. Unread reads as untouched everywhere.',
        category: 'Reading',
      },
      {
        title: 'Find the Admin page from the account menu',
        body: 'In the new interface the Admin entry lived only in the sidebar rail, so admins who looked in the account (avatar) menu couldn\'t find it and some switched back to the classic view. Admin accounts now get an Admin link there too.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Downloading on an iPhone no longer strands you',
        body: 'In the new interface, tapping a format to download it could navigate Safari away from the app to a page it couldn\'t show, leaving you stuck until you force-restarted. Downloads now open in a separate tab, so the app stays put and you land right back where you were.',
        category: 'Library',
      },
      {
        title: 'Covers apply during import on split libraries',
        body: 'On setups that keep book files separate from metadata.db (the "split library" option), auto-fetching metadata during import silently failed to save the downloaded cover. Covers now apply correctly during import.',
        category: 'Under the hood',
      },
      {
        title: 'Smaller fixes',
        body: 'The bulk-edit toolbar shows the real book count again instead of a raw "%(n)s" placeholder. And a few Russian interface labels are corrected — the system sans-serif font option no longer reads "Статистика системы".',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.6',
    date: '2026-07-07',
    items: [
      {
        title: 'Reading position keeps up across your devices',
        body: 'If you read the same book on two devices, the one that was behind could refuse to jump forward — a manual sync just said "already synced". This happened when each device held a slightly different copy of the book (after a re-upload, a metadata edit, or a side-load). The server now recognises them as the same book, so the furthest position wins everywhere.',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'Choose the interface font',
        body: 'Account settings now has body- and display-font pickers — a system sans-serif, a bookish serif, or monospace in place of the defaults. Each option previews in its own font, and your choice is saved to your account, so it follows you to every device and browser.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Arrange the sidebar the way you use it',
        body: 'A Customize control at the top of the left rail turns the sidebar into an editable list: drag sections into the order you want — move Shelves to the top so you never scroll for it — and hide the ones you don\'t use. It works with the mouse, on touch, and with the keyboard, and your layout is saved to your account.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Apply the exact Hardcover edition when fetching metadata',
        body: 'A Hardcover search result now has an Editions view, so you can drill into a book\'s individual editions — paperback, e-book, a translation — and apply the one you actually own. That puts the right edition ISBN and id on your book, which is what Hardcover reading-progress sync needs to match the right copy.',
        category: 'Library',
      },
      {
        title: 'A What\'s New page',
        body: 'This page. It lives in the Help ("?") menu and keeps a plain-English log of what changed in each release, newest first, each with a link straight to the thing it describes. A small dot on the Help menu points it out once after an update.',
        category: 'Under the hood',
      },
      {
        title: 'A much fuller Russian translation',
        body: 'Russian coverage roughly doubled this release, so far more of the interface reads in Russian instead of falling back to English. Pick it under interface language in your account settings.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Upgrades no longer crash-loop after Hardcover annotation sync',
        body: 'If your library had ever synced highlights to Hardcover, an upgrade could get stuck restarting over and over and never finish booting. A one-time database step was double-counting your own sync records; it now checks the right thing and completes. No data is lost and no manual steps are needed.',
        category: 'Under the hood',
      },
      {
        title: 'Your profile picture shows in the new interface',
        body: 'A picture set in the classic account settings was ignored by the new interface, which showed a generic silhouette in the top bar and on your account page. Both now use your picture, falling back to the silhouette only when you haven\'t set one.',
        category: 'Account',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'The "Currently reading" marker shows on a book\'s page',
        body: 'A book you\'re partway through on KOReader or Kobo showed the "Currently reading" marker on the classic book page but nothing in the new interface. The new-UI book page now shows it too — with the synced percentage when it\'s known — while unread and finished books stay unmarked.',
        category: 'Reading',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Marking a book unread clears its progress',
        body: 'Opening a book just to look could leave it stuck at something like "0.6% read" with no way to reset it — the switch flipped the status but left the percentage behind. Marking a book unread now also resets its progress and where the in-browser reader would resume, so it reads as untouched everywhere.',
        category: 'Reading',
      },
      {
        title: 'The new interface hides the smart shelves you turned off',
        body: 'Unticking entries under Magic Shelves Visibility only worked in the classic view — the new-UI sidebar still listed every smart shelf. It now honours the setting, so hidden smart shelves stay hidden in both interfaces.',
        category: 'Library',
        link: { to: '/account', label: 'Open account settings' },
      },
      {
        title: 'Fetch Metadata stops reusing one cover across a series',
        body: 'Searching for one volume of a series could return results where every volume carried an identical cover — and applying metadata then saved that wrong cover onto the book. The cover step now refuses artwork whose volume number disagrees with the book, and keeps the ISBN so the exact-edition cover can be found.',
        category: 'Library',
      },
      {
        title: 'Smaller fixes',
        body: 'Your shelves are listed directly under the SHELVES heading in the new-UI sidebar again instead of at the very bottom. The "Contribute here!" link on the partial-translation banner points at a page that exists again. And the browser-tab icon is refreshed to match the app.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.5',
    date: '2026-07-03',
    items: [
      {
        title: 'Your "Currently Reading" shelf shows the right books',
        body: 'If your library links read status to a Calibre column, the Currently Reading shelf used to list everything you\'d ever marked read instead of the book you\'re partway through. In-progress state now comes straight from your KOReader and Kobo sync, finished books drop off, and "Yet to Read" counts books you\'ve never opened.',
        category: 'Reading',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'KOReader sync works when your reader matches by filename',
        body: 'Some readers — and apps like Crossink — identify a book by its filename rather than its contents, which used to mean "no book found" and no synced progress. The server now recognises both, and your existing library is backfilled automatically, so an older or side-loaded copy can rejoin sync by switching KOReader\'s document-matching method to "filename".',
        category: 'Sync',
        link: { to: '/account', label: 'Manage sync & app passwords' },
      },
      {
        title: 'One stubborn PDF can no longer hang the whole server',
        body: 'Downloading certain PDFs could freeze inside the metadata step and leave every request stuck until it timed out. That step is now time-bounded and falls back to serving your original file, so you get your book instead of a wedged server.',
        category: 'Under the hood',
      },
      {
        title: 'The library\'s view-settings menu stays on-screen on phones',
        body: 'On narrow screens the toolbar wraps, and the gear menu could open off the left edge of the display. It now drops neatly below the toolbar and stays fully visible at any width.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
    ],
  },
  {
    version: 'v4.1.4',
    date: '2026-07-02',
    items: [
      {
        title: 'Quick edits are back: a hover pencil and inline tags',
        body: 'Hovering a book in your library or search results now shows a small pencil that drops you straight onto its edit page — no need to open the book first. And on a book\'s page you can add or remove individual tags right there, each with an ×, instead of hand-editing one long comma-separated list. Both appear only if you can edit.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Read a series in order, with each book\'s number shown',
        body: 'Opening a series listed its books newest-first with no way to order them 1, 2, 3. A series now opens in reading order by default, the sort menu gains "Series order" (and its reverse), and every cover shows its position.',
        category: 'Reading',
        link: { to: '/series', label: 'Browse series' },
      },
      {
        title: 'Switching shelves no longer mixes both shelves\' books',
        body: 'Going straight from one shelf to another kept the first shelf\'s books on screen underneath the next one\'s — and removing a leftover book removed it from the shelf you were now on. Each shelf now shows only its own books, and the page counter resets when you switch.',
        category: 'Library',
        link: { to: '/shelves', label: 'Open your shelves' },
      },
      {
        title: 'Table view covers look right again',
        body: 'In Table view, cover thumbnails rendered as narrow slivers with the sides cropped off. They now show at a proper book-cover shape, and a title made of one long unbreakable string wraps in its cell instead of forcing the whole table to scroll sideways.',
        category: 'Library',
        link: { to: '/table', label: 'Open Table view' },
      },
      {
        title: 'App passwords work with the KOReader plugin',
        body: 'KOReader sync only accepted your main password, so OAuth- or LDAP-only accounts (which have none) got "Invalid password". You can now create a per-user app password for KOReader progress and annotation sync, the same as OPDS already allows.',
        category: 'Sync',
        link: { to: '/account', label: 'Create an app password' },
      },
      {
        title: 'Admin\'s "More server configuration" links behave properly',
        body: 'Those deep config cards on the Admin page now open in a new browser tab, so the new interface stays exactly where it was, and they point to the right place when you run behind a reverse-proxy subpath instead of breaking out to a 404.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'The sidebar respects the sections you\'ve turned off',
        body: 'If you or an admin hid sections such as Hot, Discover, Series, Authors or Publishers, the new-UI sidebar now leaves them out instead of always showing everything. Nothing changes if you never hid anything.',
        category: 'Library',
      },
      {
        title: 'Language and mobile polish',
        body: 'The read toggle mistakenly offered "mark as unread" on unread books in French and 16 other languages — all fixed. Logging out on mobile in the classic view works again, and a custom site title now appears in the new UI\'s top bar, login screen and browser tab.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.3',
    date: '2026-07-01',
    summary: 'A corrective release for anyone who saw a stuck popup over the classic view.',
    items: [
      {
        title: 'The classic view\'s feedback popup can no longer get stuck',
        body: 'A "what made you switch back?" prompt was appearing on every classic page with no way to close it, and on phones it didn\'t even fit the screen. It now only shows right after you switch back from the new interface, every button dismisses it, and it fits and scrolls on small screens.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.1',
    date: '2026-07-01',
    items: [
      {
        title: 'Edit identifiers, and choose which fetched values to apply',
        body: 'Editing a book in the new interface now has an Identifiers table — add, change or remove ISBN, ASIN, Google, DOI and the rest — and when you fetch metadata from the web, each result has a "Choose fields" checklist so you apply just the title, cover or identifiers you want instead of overwriting everything.',
        category: 'Library',
        link: { to: '/', label: 'Open your library' },
      },
      {
        title: 'Your KOReader/Kobo progress and identifier links are back',
        body: 'A book\'s page again shows your synced "KOReader progress: X%", and identifiers like Goodreads, StoryGraph, Hardcover and ISBN are clickable links out to the book on those sites rather than plain text.',
        category: 'Sync',
      },
      {
        title: 'Read/unread respects a custom Calibre column',
        body: 'If you link read status to a custom Calibre column, the new interface showed every book as unread and the read/unread filters returned everything. It now reads that column, so finished books get their checkmark and the filters work again.',
        category: 'Library',
      },
      {
        title: 'Works behind a reverse proxy, keeps your place, and shows its icon',
        body: 'Serving NextGen under a subpath (like host/cwa/) used to show a blank white page — every script, style and cover is now requested with the right prefix. Scrolling down, opening a book and pressing Back restores your position and loaded pages, the mobile menu drawer is solid and scrolls on its own, and the browser tab shows the Calibre-Web icon.',
        category: 'Under the hood',
      },
    ],
  },
  {
    version: 'v4.1.0',
    date: '2026-06-30',
    summary: 'The redesigned interface opens up to everyone, plus a set of new tools.',
    items: [
      {
        title: 'The new interface is offered to everyone — opt in when you\'re ready',
        body: 'After updating, a dismissible bar invites you to try the redesigned interface; your classic view stays the default until you choose to switch, and you can switch back any time from the top bar. Dismiss the bar and it stays gone until the next update.',
        category: 'Library',
        link: { to: '/', label: 'Explore your library' },
      },
      {
        title: 'A "Discover" shelf of random picks on your home page',
        body: 'The redesigned library opens with a set-apart Discover box — a row of random books from your collection to help you stumble onto something to read. Hit shuffle for a fresh set, or hide it and bring it back any time from View settings.',
        category: 'Reading',
        link: { to: '/discover', label: 'Browse Discover' },
      },
      {
        title: 'A redesigned "Change cover" screen',
        body: 'Picking a new cover now opens a polished page: your current cover with a one-tap lock so a metadata refresh can\'t overwrite it, a grid of candidates from every source (plus the one embedded in the book), and tabs to paste a URL or upload your own. Kobo users can flip on E-reader preview to see how each looks padded for the device. Reach it from a book\'s cover or its edit page.',
        category: 'Library',
      },
      {
        title: 'Email your users straight from the admin area',
        body: 'A new "Email Your Users" page lets you write a message and send it to everyone — or just the people you pick — handy for announcing new books or server updates. It uses the mail server you already set up, formats with HTML and a plain-text fallback, and has a "Send test to me" button so you can preview before sending.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'A polished sign-in and magic-link experience',
        body: 'The redesigned login page brings back "Remember me" and a show-password toggle, and choosing "Log in with a magic link" now opens a proper screen with the QR code, one-tap link copy, a live "waiting…" indicator and an expiry countdown.',
        category: 'Account',
      },
      {
        title: 'The Admin version number links to its release notes',
        body: 'The Calibre-Web NextGen version in the Admin page\'s Version Information table is now a link to that build\'s release notes, so you can see exactly what changed in what you\'re running.',
        category: 'Admin',
        link: { to: '/admin#security-settings', label: 'Open Admin' },
      },
      {
        title: 'Uploads, sorting and proxy fixes',
        body: 'A book with a very long filename no longer fails to import, editing the title-sort regular expression now re-sorts your whole library immediately, the "Discover (Random Books)" row actually appears when enabled, and bulk actions and drag-to-merge work behind a reverse-proxy subpath.',
        category: 'Under the hood',
        link: { to: '/upload', label: 'Go to Upload' },
      },
    ],
  },
];

/** The newest release in the log — used to key the "unread" dot to the build. */
export const LATEST_WHATS_NEW_VERSION: string = WHATS_NEW[0]?.version ?? '';
