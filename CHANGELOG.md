# Changelog

All notable user-facing changes to Calibre-Web NextGen. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

**Docker tags:** `:latest` = newest stable release · `:dev` = every merge to main
(canary channel — what the maintainers run at home) · `:vX.Y.Z` = immutable pins
for rollback.

**Compatibility promise:** patch releases (`vX.Y.Z` → `vX.Y.Z+1`) are safe to
auto-update — no breaking config, database, or API changes without a `BREAKING`
callout at the top of the release notes.

Internal refactors, CI changes, and test-only work don't appear here — this file
is for things you can see or feel when running the app.

## [Unreleased]

## [v4.1.136] - 2027-01-02

### Added

- **Show every cover at the same size.** A new choice under View settings stretches covers of other shapes to fill their frame, so the rows look even. It belongs to your account, and your files stay as they are (#3464). Thanks to @rpgdev for the idea.

### Changed

- **A new upload on an indexer reaches a requested book within about an hour**, instead of at the next daily search. This works with Newznab and Torznab indexers (#3495).

## [v4.1.135] - 2027-01-02

### Added

- **Ask for a book without choosing a file.** Under a search on **Find books**, **Not in the list?** asks for a book by title and author. CWNG looks for it in all book sources every day and shows it under **Your requests** when one has it, or when the book came into the library another way (#3495). Thanks to @manpreetsnehra for the idea.

- **People request a book, the administrator chooses the file.** A new setting under **Admin → Book sources**, off by default: people who need approval see **Request this book** instead of a list of files. Their requests stand at the top of that page, with the number of files found, and **Choose a file** opens the search for that book. The book then goes to the person who asked (#1785). Thanks to @mrdynamo for the idea.

- **See which books of an author you don't have.** An author's page ends with **Not in your library**: press **Show missing books** and Open Library's list appears with covers, without what you already own. Request one of them, or all at once (#3495). Only the author's name is sent, and only when you press the button.

### Changed

- **An administrator's own requests no longer wait for approval.** On **Find books**, a file an administrator requests is fetched right away.

### Fixed

- **Error lines on Find books and Book sources are easier to read.** They were dark red on dark grey in some themes.

## [v4.1.134] - 2027-01-02

### Added

- **CrossPoint and CrossInk readers show highlights from your other devices.** Tick **Share my highlights** under **Account → Devices** for the reader and for the device the highlight was made on (web reader, Kobo or KOReader). They arrive with the reader's next clipping sync, and deleting one removes it on both sides. The reader has to send the custom header `X-CWNG-Device-ID`, and its book has to be the one from your library (#3494). Thanks to @iroQuai for asking and testing.

### Changed

- **Deleting a highlight tells you where it stays.** The question names the e-reader that keeps it, or says that the e-readers sharing your highlights delete it too. It always told you to delete it on the e-reader yourself, also when you didn't have to (#3438). Thanks to @nioc for pointing it out.

- **The German National Library gives the publisher without its city**, so a book gets "FISCHER E-Books" like from every other source, not "Frankfurt am Main ; FISCHER E-Books".

### Fixed

- **The German National Library fills in descriptions again.** Its links to the publishers' texts have a new address, so fetched books came without one (#3491). Thanks to @fit4purpose for finding the cause.

- **The German National Library finds many more books by title.** A title with a dash, or a title together with its author, found nothing, so books without an ISBN stayed empty on import. The book itself now also comes before the study guides about it, and its title no longer ends in ": Roman" (#3491).

## [v4.1.133] - 2027-01-02

### Added

- **Choose what stands under the title on a Kobo.** Under Admin → Basic settings → Kobo, pick one of your custom columns and the words around it, so a book shows "320 pages", for example. Books already on the Kobo get it at their next sync and stay downloaded (#3498).

- **Switching from Calibre-Web-Automated 5 brings your highlights along**, with notes, bookmarks, ratings, reviews and the sync passwords of your KOReader devices. It happens by itself at the first start. Nothing of the old data is changed, so you can go back, and if you return here later, what you added there comes along too (#3499).

- **Your own rating shows in the library.** Books you have rated carry your stars beside the library rating, on cards, in list rows and as a column in the table (#3490).

- **Choose what stands on a book card.** View settings can now also show or hide the series, the library rating and your own rating. The choice belongs to your account (#657, #3490).

### Fixed

- **Coming back after trying Calibre-Web-Automated no longer stops the server from starting.** If you had highlights here, tried the other one on the same data and switched back, the log said "manual investigation required" and nothing came up. Now it starts, with your highlights and reviews in place. A server stuck like that mends itself with this update.

- **Quick edits to many books all reach the book files.** Some of them used to wait, without an error, until you saved another book (#3500, and probably #1375). Thanks to @comnam90 for finding the cause.

- **Comics with chapter folders keep their page order when they are converted.** When pages lie in folders of different depth, such as a cover beside the chapter folders, they used to be mixed up by file name. This works for CBZ, CBR and CB7.

- **A converted comic gets its first page as its cover** instead of a made-up one.

- **Books with many authors get their metadata and cover written into their files.** The export gave up on file names that were too long. Save an affected book once more to bring its file up to date (#3501). Reported by @comnam90, fixed by @lurui1997.

## [v4.1.132] - 2027-01-01

### Added

- **Back up your configuration from the new UI.** Admin → Backups makes a zip of the databases (`app.db`, `cwa.db`, `metadata.db`) and the small settings files beside them, lists every backup with Download and Delete, and leaves the books out. A passphrase is optional: with one, the encryption keys (including the one for Book sources), Google files and Calibre plugins are included, locked with it; without one they are left out (#2957).

- **Fetch metadata remembers which fields you want.** Untick everything except the description once, and every result in this browser opens that way. "Select all" ticks or unticks them all (#3489).

- **Publisher clean-up rules also run on new books and fetched metadata.** A book that arrives with "Penguin Books Ltd" gets the name your rule gives it, whether it is imported, fetched, picked in the editor or read from the file again. Publishers have their own "New books and fetched metadata" choice in Metadata clean-up. It is on for everyone who has publisher rules, and "Do nothing" switches it off (#2438).

- **Publishers in Metadata clean-up, and rename on the Publishers page.** Publishers get their own tab in Metadata clean-up: a rule renames a publisher or drops it (one name or none, since a book has one publisher), with the same preview, apply and undo as tags. The Publishers page can now rename a publisher, and merge it into an existing one on a name clash, for every book at once. There is no delete there, since that would leave books with no publisher. Admins get the same "Also add a rule in Metadata clean-up" box as on the Tags page, and every edit there is listed in the clean-up page's History with Undo.

### Fixed

- **Books in a folder you copy into the ingest folder are no longer left lying there.** Small folders were often complete before anything looked inside, and their books waited for the next restart. Now every new folder gets a second look after a minute (#3492).

- **Books in a folder you move into the ingest folder are imported right away.** Before, they waited there until the next restart (#3492).

- **Books rated 3 stars or more get their new title, author and cover in the KEPUB too.** The rating stopped the whole update of the file, and books with fewer stars got double the stars in it. A book that was skipped is brought up to date the next time you save a change to it. Files that can't be updated now show as failed in the history (#3496).

- **Changing a book's cover no longer unloads the book from your Kobo.** At the next sync the new cover appears, and the book keeps its download, your page and your highlights. Before, the Kobo unloaded the book and still showed the old cover.

- **Renaming or merging tags, authors, series, publishers and custom columns no longer unloads the affected books from your Kobo** either.

- **Changed titles and covers on a Kobo also show without Wi-Fi.** The Kobo now stores the new cover during the sync.

- **All of this works for libraries on a network share too** (`NETWORK_SHARE_MODE`), where every edit used to unload the book. With Kobo sync on, a small table is added to the library for it.

- **Undo in Metadata clean-up is much faster on large changes.** Undoing a rename that touched about 5,000 books took four minutes and now takes under half a minute. Applying the clean-up rules is faster in the same way.

- **Renaming a tag to one that exists with an accent offers the merge.** Renaming to "Éditions" when "Éditions" was already there was refused without a way to merge the two.

- **"Reload metadata from disk" finds the series of EPUB 3 books.** Calibre and
  other editors write it differently in EPUB 3, and the series and its number
  were left as they were in the library.

- **Renaming, merging or deleting a tag or publisher is quicker when many books have it.** The books were read back one by one afterwards. They are now read a hundred at a time.

- **Reviews work in a library that Calibre-Web-Automated 5.0 has opened.** Both apps used the same table name for different things, so after switching, reviews failed with an error. 5.0's own list is kept under another name.

- **Reading progress without a device ID no longer trips up apps that sync like KOReader.** The ID is now left out of the answer when there is none.

## [v4.1.131] - 2026-12-31

### Added

- **Bookmarks from readers with CrossPoint-based firmware open in the web reader.** They also travel between your readers. Removing one here removes it from them at their next sync (#3479).

- **Your year in books shows the time you read on CrossPoint, beside Kobo's.** Resetting the reader doesn't lose what it sent before. CrossInk 2.1.0 now lets you turn on Clippings too (#3479).

## [v4.1.130] - 2026-12-31

### Added

- **The new UI shows library ratings on book cards, in list rows and in the table.** You can hide the stars in your account settings (#1627).

- **Find books shows Shelfmark's books first, with covers, and then the files of the one you choose.** You can still search the files directly, and that happens by itself when Shelfmark finds no books (#1785).

- **Admins can change “Share my place” for one device or all of a person’s devices from Admin → Devices.** Existing choices stay the same until someone changes them. Devices that always share are marked and skipped (#2745).

- **Book sources can come from a config file.** Name it in `BOOK_SOURCES_FILE`, and the sources, their keys and the switch are set up at every start, also on a new or restored server (#2965).

- **You can set notification addresses for each account in a configuration file.** The server waits for accounts that have yet to sign in. Readers can send a test from their account page (#2965).

- **You can now list newly added books first on OPDS shelves.** Turn this on in your account settings so KOReader finds new books when it syncs. Shelves keep their usual order by default (#2986).

- **Admins can stretch new covers to 2:3 and set a minimum width for covers fetched with metadata.** Import tries the next provider if a cover is too small. The width limit never applies to uploads or covers chosen in the picker (#3464).

- **1,043 more texts are in Hungarian.** That covers nearly the whole app. Translated by @droM4X (#3476).

### Fixed

- **A book's highlights page scrolls as one page.** On a phone, a swipe that began on a highlight moved only the list inside the page (#3480).

## [v4.1.129] - 2026-12-31

### Fixed

- **Books that Shelfmark finds through Prowlarr now show in Find books.** Until now CWNG threw these results away, so the page stayed empty. Reported by @manpreetsnehra (#1785).

## [v4.1.128] - 2026-12-31

### Added

- **Choose your date and time region.** Account in the new UI has a "Date and time region" setting, for browsers left on US English or anyone who wants another region's order and clock. It starts on Automatic, which keeps following your browser (#3462, by @sgreadly).

- **Move or hide Highlights and Find books in the sidebar.** Under Customize navigation they can be dragged and hidden like the rest. Table view, Duplicates, Tasks and About now stand apart below a line (#628).

- **Delete a single highlight on a book's own page.** Every highlight has the same two icons there as on the Highlights page: open it in the book, or delete it (#628).

### Changed

- **Books downloaded in KOReader say what your library says.** Title, authors, series, tags and cover you changed in CWNG are now in the file the KOReader plugin downloads and in books you send to it, as they already were over OPDS. Reading places and highlights stay where they are (#3245).

- **Open Library is asked once for the same ISBN.** The answer is used again for a day, so fetching metadata for several copies of a book is faster (#3274).

- **The device of a highlight is a small pill.** Tap it to pick another device, instead of a wide list under every highlight (#628).

- **No scrollbar over the status filter on a phone.** You still swipe it sideways (#628).

### Fixed

- **An e-reader you removed works again after you pair it again.** It stayed switched off, so every KOReader sync was refused although pairing said it worked. It also keeps the name you gave it (#2351).

- **No highlight is sent to Hardcover twice.** When saving failed in the middle of a batch, the ones already sent were forgotten and sent again (#1871).

- **Imports no longer wait with DESKTOP_COMPAT_MODE.** Each import tried for up to 20 seconds to switch a database that was in use, and wrote a warning to the log every time (#2082).

- **"Sync now" in KOReader works with a slow server.** When you tap Sync now, Push or Pull, the plugin waits up to 30 seconds for an answer, not 5. Syncs that happen by themselves stay short, so page turns and sleep are never held up (#2795).

## [v4.1.127] - 2026-12-31

### Added

- **Let every new reader request books.** The book source permissions can be part of the defaults for new accounts, also for those made at their first OAuth sign-in. Both stay off until you tick them, or list `acquisition` and `acquisition_auto_approve` in `GENERIC_OAUTH_DEFAULT_ROLE` (#1785).

### Changed

- **A slow Shelfmark source no longer holds up the others.** Each source is searched on its own, and its books appear as soon as it answers. Find books names the ones that are still searching, for up to five minutes instead of 50 seconds, and the ones that gave no answer (#1785).

## [v4.1.126] - 2026-12-30

### Added

- **KOReader: every cover at the same size.** The library screen in KOReader can show all covers in the shape of a book, so the rows line up. Turn it on under Advanced, "Show every cover at the same size". Only the picture on screen changes, not your files (#3464).

### Fixed

- **KOReader: bookmarks in a PDF are shown as bookmarks.** They looked like a highlight with the text "in Chapter 6". The ones you already have change at the book's next sync (#3438).

## [v4.1.125] - 2026-12-30

### Fixed

- **Dates in the new UI follow your region.** With the interface in English, a browser set to the UK, Australia or New Zealand now shows "5 Dec 2026" instead of the US "Dec 5, 2026", and so does a browser in another language: English in a German or Dutch browser reads "5 Dec 2026, 16:28". Every page writes dates the same way now; before, some followed the interface language and others the browser. There is nothing to set, and your data doesn't change (#3462).

## [v4.1.124] - 2026-12-30

### Fixed

- **Page bookmarks from KOReader are shown as bookmarks too.** They looked like a highlight with the text "in Chapter 6". On the Highlights page and a book's own highlights page they now have the bookmark icon, with the chapter under it, and the Markdown download says Bookmark. This includes the ones you already have. In a PDF they still look like a highlight. Reported by @iroQuai (#3438).

- **A smart shelf rule that finds one book says "1 book matches".**

- **New books show their own cover.** Find books could show the cover of a translation beside the original title.

## [v4.1.123] - 2026-12-30

### Added

- **New books by authors in your library, on Find books.** An admin can turn it on there. Once a week CWNG asks Open Library what is new by the authors you already have, leaves out reprints, translations into other languages and books you own, and shows the rest at the top of the page. Press one to look for it in your book sources. Suggested by @recruiterguy, who also shared how their own page does it (discussion #3423).

- **Hear from your library when something happens.** Under Account → Notifications you can get a message on your phone through ntfy, in Discord, or as JSON in a program of your own. Choose from starting, finishing or rating a book, a book added to your shelf, and a requested book that arrived. Admins can also hear about new books, failed imports and requests that wait for approval. An import of many books is one message on your phone. Readers can use it once an admin allows it. Asked for by @eagene (#2857) and @raphaelbahat (#3425).

- **Smart shelf rules suggest names as you type.** Author, series, publisher and tag fields offer what is in your library. Words match in any order, so "brandon sanderson" also finds "Sanderson, Brandon". Suggested by @budget-coder (#3465).

### Fixed

- **Find books says that you asked for a book.** After you press the button on a book, its card says "Requested" and takes you to your requests, which are at the bottom of the page. Until now only screen readers were told.

- **Smart shelf rules match authors written with a comma.** A rule such as Author is "Sanderson, Brandon" found nothing.

- **Waiting for approval shows an empty queue before the first book source is added.** Enabling Book sources no longer triggers a warning that requests may be waiting unseen.

- **Marking a book keeps your place in the library.** After you marked a book as read, rated it or made it a favorite, the library jumped back to the top, from the menu on a cover and when you came back from the book's page. Now only that card changes. Reported by @jonizzle (#3463).

- **Page bookmarks from an e-reader are shown as bookmarks.** On the Highlights page and a book's own highlights page, a page bookmarked on a Kobo looked like a highlight without text. It now has a bookmark icon and says Bookmark, also in the Markdown download. Reported by @iroQuai (#3438).

- **Edits reach the book files on network shares.** On a share where some files belong to another user, a changed title or cover was saved in the library but never written into the book files. Found and tested by @blahblah57 (#3460).

## [v4.1.121] - 2026-12-30

### Changed

- **Importing many books is about two and a half times faster.** The importer loaded the whole app again for every single book, and that took longer than the import itself. Now it loads once for a batch, and each book still gets a process of its own. In a test, 60 small EPUBs took 1:47 minutes instead of 4:28. The loaded app stays in memory until 30 seconds after the last book. Suggested by @raphaelbahat (#3425).
- **Simplified Chinese is complete.** 980 texts that still showed in English are translated. Contributed by @systemannounce (#3457).

### Fixed

- **A refused cover says which site was the problem.** When the server won't fetch a cover because the site leads to a local address there, the message now names the site and the log shows the address it found. A DNS filter such as Pi-hole can cause this. Reported by @nioc (#3455).

## [v4.1.120] - 2026-12-29

### Added

- **Shelfmark as a book source.** Add your Shelfmark under Admin → Book sources, and its results appear in Find books. Shelfmark downloads the book, CWNG fetches it and links it to whoever asked. Suggested by @bcsteeve and @manpreetsnehra (#1785).

- **See when a book was already requested.** Find books says so when someone else on your server is waiting for the same book, without saying who (#1785).

## [v4.1.119] - 2026-12-29

### Fixed

- **The Highlights page follows your own library.** With a personal library, it also listed books that aren't in it, which can't be opened. They are left out now; a line at the end says how many highlights those books hold and shows them, so you can still read or delete them. (#3438)

- **The library on KOReader works with buttons.** On e-readers without a touch screen, such as the Kindle Keyboard, the directional pad now reaches the tabs, the menu, search and close, the Menu key opens the menu, and Home goes back to the first tab. (#3453)

## [v4.1.118] - 2026-12-29

### Added

- **Delete highlights from the Highlights page.** Each highlight has a delete button, and **Select** lets you pick several, or a whole book's, and delete them together. A book's own highlights page can do it too. A highlight made on an e-reader can stay on that e-reader until you delete it there too. (#3438)

- **Password sign-in can be turned off when your reverse proxy signs people in.** The setting is under Admin → Authentication & security, with the header login. It can only be switched on from a browser your proxy signs in as an admin, and `CWNG_ALLOW_PASSWORD_SIGN_IN=1` brings the form back if the proxy ever breaks. E-readers and apps keep their passwords. Nothing changes until you switch it on. (#3451)

## [v4.1.117] - 2026-12-29

### Added

- **A cover view on the Highlights page (#3438).** It shows every book you marked something in, with the number of highlights on its cover. A tap opens them. You can also sort by author, or by the highlights you made longest ago.

### Fixed

- **Large libraries start faster (#3448).** Every start set the owner of every file in the library again, even when all of them were right, and the web server waited for it. Now only files with the wrong owner are changed, and when the library folder and its database are fine, the app starts while the rest is checked. Reported by @mduijm.

- **A Kobo is told once to remove a collection, not on every sync.** This happened when the shelf you changed last was one you don't send to your Kobo, for accounts that only sync selected shelves.

## [v4.1.116] - 2026-12-29

### Added

- **A Highlights page with everything you marked, from every book (#3438).** You can search your highlights and notes, sort the books, and open a highlight in its book. The page appears in the sidebar once you have a highlight or note.

- **All books by an author, or in a series, in the Global Library (#3442).** Opening an author or series there lists everything the server has, with a button to add each book to your library. The author's page in your own library still shows only your books, with a small line below when there are more.

- **Number several books in a series at once (#3443).** Select the books, choose **Edit metadata** and tick **Number these books in the series**. Drag them into order, or use the arrow keys, and set the first number and the step. You see each book's number before you save.

- **The next number in a series is filled in for you (#3440).** When you put a book into an existing series on its edit page, it gets the number after the highest one there. You can still change it.

- **Author names in the library open the author's page (#3441).** This works under covers and in the list. With several authors, each name has its own link.

- **Covers in Find books.** Search results and book pages show the covers a catalog offers, and Project Gutenberg books show theirs. Your browser never contacts the other site: CWNG fetches a cover when it comes into view and shows a small copy.

### Changed

- **The classic KOReader page also explains syncing without the plugin**, for KOReader's own progress sync and e-readers such as CrossPoint. It names Storefront as a way to keep the plugin up to date, and says when your library appears. Suggested by @iroQuai. (#3437)

- **In Dutch, the Currently Reading shelf is now called "Nu aan het lezen" everywhere (#628).** It is shorter, and the smart shelf already had that name.

- **Adding a book source takes fewer steps.** CWNG tests a new catalog, indexer or download client as soon as you save it, and switches it on when the test passes. Project Gutenberg can be added in one press. An address on your own network is recognised, and rarely needed settings are under **More options**.

- **Find books shows a Project Gutenberg book once.** It now offers the edition with pictures and shows just the summary. Before, the edition without pictures came first and the buttons looked the same.

### Fixed

- **Highlights of a book are listed in the order of the book (#3438).** They were sorted by how far each one was into its chapter, so chapters got mixed. The percentage beside a highlight was the chapter's too, and is now the book's. The downloads of a single book follow the same order.

- **Usenet downloads from Find books work (#3445).** CWNG turned down every NZB file with the standard line at the top that names its format, which nearly all of them have. The download failed with "The transfer did not complete." before SABnzbd or NZBGet heard of it. A failed request now also says why in the log. Reported by @elp3dr0.

## [v4.1.115] - 2026-12-29

### Added

- **A book you change in CWNG is brought up to date on your KOReader device too.** Change a title, series, tags or cover, and the next library sync puts the new file over the copy on the device. Your place, highlights and notes stay where they were, even if the battery runs out halfway. Automatic syncs update up to three books at a time, none larger than 10 MB, and only while no book is open; **Sync now** updates them all.
  - These stay as they are: a copy you changed on the device yourself, and a book you've started when the new file has other text or chapters.
  - On KOReader 2025.04 and older, and when KOReader keeps its book settings in the hash folder, only books you haven't opened are updated. (#2571)

### Fixed

- **The messages on the classic duplicates page can be translated.** Its pop-ups, button labels and scan notices were always shown in English.
- **The classic duplicates page shows a running scan in every language.** Unless you had started the scan from that page, it only noticed one when the interface was in English.

## [v4.1.114] - 2026-12-29

### Added

- **Book details from the French national library (BnF).** It knows nearly every book published in France, with summary, publisher, page count, series and often the cover, and needs no key. Turn it on when you fetch metadata for a book, or add it to the provider order for new books. Asked for by @raphaelbahat. (#3427)
- **Reproduce mode: DEBUG logging that ends by itself.** Start it from the Admin pages, repeat the problem and get the support pack. It lasts 15 minutes and never changes your saved log level. Thanks to @sgreadly. (#3429)

### Changed

- **The devices on your Account page open their own page**, and show when each one was last seen.
- **The classic KOReader page is short and in your language.** It now gives the same setup steps as the new interface. The introductions of the classic EPUB Fixer and Convert Library pages are shorter too. (#3386)

### Fixed

- **The rest of the classic interface's help text can be translated.** The KOReader sync page, the introductions of the EPUB Fixer and Convert Library pages, and the book labels on the duplicates page were always shown in English. Reported by @iroQuai, fixed by @drdixit. (#3386)

### Security

- **Support packs hide sign-in and store tokens in DEBUG logs.** The Kobo store sync token, session identifiers and JWTs are redacted from the shareable pack and the public log copy; the private debug download keeps them. Thanks to @sgreadly. (#3429)
- **DEBUG logs no longer copy the Kobo store's answers.** Only the size is logged, so a shared support pack cannot list the books someone bought. Thanks to @sgreadly. (#3429)

## [v4.1.113] - 2026-12-28

### Security

- **OPDS and KOReader sync no longer accept a reverse proxy's sign-in header by itself.** Many proxies let these addresses through unchecked, because e-readers can't use a sign-in page. Anyone who could reach them could then send the header and be let in as any user. They now ask for the account's password or an app password. This only concerns servers with "Allow Reverse Proxy Authentication" on. If your proxy does check who is calling there, switch on "Accept the header for OPDS and KOReader too" in the classic Basic Configuration. With Cloudflare Access set up there, nothing changes.
- **Signing in through an OpenID Connect provider no longer opens an administrator's account just because the name or email is the same.** An administrator who has not signed in this way before signs in with their password once and links the provider on the profile page, or belongs to the provider's admin group. Accounts that are already linked work as before.
- **The mail server's password no longer appears in debug logs.** With servers that use the LOGIN sign-in method, such as Microsoft 365, it was written there in an easily readable form when the log level was DEBUG. If you shared such a log, change that password. The support pack now also removes it from older logs.
- Setting a password from the command line signs that account out everywhere, as changing it in the app already did.

## [v4.1.112] - 2026-12-28

### Added

- **Imports can take the title and author from the file name.** Choose the formats under Admin, Import and automation, New books, for example only PDF, and say whether your files are named "Title - Author" or "Author - Title". An ISBN in the name is kept too, which helps the metadata search. Off until you choose a format. (#3215)
- **The ingest folder can import the books inside ZIP, RAR and 7Z files.** Every book in the archive is imported by itself, so a series becomes several books. An archive of pictures comes in as a comic. An archive without a book, with a password, cut short or split over several files goes to the failed folder, and the Tasks page says why. Switch it on under Admin, Import and automation, New books. (#3218)

### Changed

- Before a job under Admin, Tools goes through the library, the question says what happens to your files and whether copies are kept. Restore missing covers and Find moved book files are listed there too. (#3098)

### Security

- **Security scanners no longer flag the classic interface for an old underscore.js.** The bundled copy is now 1.13.8, which fixes CVE-2026-27601. No page of the app was found to be open to it. Thanks to @drdixit. (#3402)

## [v4.1.111] - 2026-12-28

### Added

- **Go from a highlight to its place in the book.** Every highlight under a book's "Highlights and notes", and on each device's page, has an "Open in book" link. It opens the web reader at that passage and leaves your own reading place alone.
- **Tap a highlight in the web reader to see which device it came from.**
- **The support pack answers more questions by itself.** It now shows how requests reach the app (which reverse-proxy headers arrived and were trusted, by name only), which OPDS apps connect, when each scheduled job last ran and last failed, and how recent imports went. No filenames, addresses or browser strings are kept. Thanks to @sgreadly. (#2728)

### Changed

- **The docs say plainly what this build adds to Calibre-Web-Automated.** The
  [Differences page](https://wiki.calibrewebnextgen.com/differences-from-upstream/)
  compares the two feature by feature, checked against CWA v4.0.8. The home
  page no longer lists Kobo sync of chosen shelves as an addition, because CWA
  has it too.

### Fixed

- **Highlights from KOReader, Kindle files and other apps show in the web reader after the book's file was replaced.** They are found again by their words, as Kobo highlights already were. Different line breaks and spacing no longer get in the way.

## [v4.1.110] - 2026-12-28

### Changed

- **Your devices show what you're reading on them.** Under Account, Devices and browsers, each e-reader now shows its current book, with the cover and how far you are, instead of a page full of settings. Tap one to open it.
- **Every device has its own page.** What you've read there with a button to read on from that spot, what it shares, which books it keeps, its highlights, and the books on it by title and cover. Renaming and removing it moved there too. Counts that only meant something to us, such as "Quarantined books", are gone; an administrator still finds them under Device administration.
- **Where you're signed in** lists the five you used last, with the rest one tap away.

### Fixed

- **Replacing a book's file no longer loses your page in the web reader.** When the new copy didn't have the exact spot you had reached, the book opened at the start of a chapter, and the next page you turned was saved as your place. It now opens about as far in as you were.
- **"Back to where you were" no longer covers the last line while you read on.** It leaves with the reader's bar, and a tap in the middle of the page brings both back.
- **An update of the KOReader plugin always carries its new version number.** The first plugin file of v4.1.109 still called itself 4.1.106, so KOReader went on offering the update. That file has been replaced.

### Security

- **Support packs no longer include the values from failed database statements.** A database error in the log printed the data it was saving, such as a shelf name. The shareable support pack and the public log copy now show `[parameters: <redacted>]`; the private debug download keeps the values. By @sgreadly. (#2728)

## [v4.1.109] - 2026-12-27

### Fixed

- **Series labels in the KOReader plugin's library all sit at the foot of the cover.** On a book that wasn't downloaded yet the label was higher than on the others. Reported by @iroQuai. (cwngsync.koplugin#4)

## [v4.1.108] - 2026-12-27

### Changed

- **The web reader's contents say how far into the book each chapter begins.**

- **Highlights in the web reader are in the order of the book, under the chapter they are in.** Each has a small pencil for editing.

- **Reading places in the web reader is said in plainer words.**

- **A book you put on hold or didn't finish shows how far you got.** The percentage is in the reading status on the book's page, also for books read in the browser. Asked for by @iroQuai. (#3410)

## [v4.1.107] - 2026-12-27

### Changed

- **The reading status on a book's page takes one line.** It is a single pill now; tap it to choose another status. Asked for by @iroQuai. (#3410)

### Fixed

- **Editing a book no longer removes its language.** A language without a name in the list showed as "Unknown", and saving anything else in the classic editor then took it off the book; the new editor reported an error on every save. Such languages now show their name. In some interface languages this also happened to common ones, such as Greek. (#3403)

## [v4.1.106] - 2026-12-27

### Changed

- **The picture of your year in books carries your server's name.** The line at its foot always said "Calibre-Web NextGen". It now shows the title set in the admin settings. Asked for by @recruiterguy. (#3407)

- **The KOReader plugin speaks Dutch, French, German, Italian and Spanish.** Most of it was in English there. Reported by @iroQuai. (cwngsync.koplugin#4)

### Fixed

- **Long highlights and notes can be read in full on a book's highlights page.** The page in the new interface cut a highlight off after two lines and a note after one. Fixed by @drdixit, reported by @iroQuai. (#3408, #3409)

- **The highlights panel in the web reader shows the whole text when it can't take you to the passage.** It stopped after three lines, with nowhere to read the rest. (#3408)

- **With ZenOS, series labels sit on their own covers.** In the KOReader plugin's library they were all drawn at the left edge of the screen. Reported by @iroQuai. (cwngsync.koplugin#4)

## [v4.1.105] - 2026-12-27

### Added

- **Drag through a book in the web reader.** With the toolbar showing, the line under the page has a handle. While you move it you see the chapter you would land in. Nothing is saved as your reading place until you turn a page there, and "Back to where you were" returns you.

## [v4.1.104] - 2026-12-27

### Changed

- **On an iPhone, Safari's bars take the colour of the book's page.** The areas around the clock and the address stayed dark blue around a light, sepia or black page.

- **Highlighting on a phone takes less of the page.** The colours, Add note, Look up and Copy sit in one row, and the text no longer shines through behind them.

- **Reading appearance on a phone leaves out Columns**, which did nothing there: two pages need a wider screen.

- **The shareable support pack shows only a short list of settings by value.** `settings.txt` now keeps the value of switches, numbers and settings picked from a fixed list, and shows every other setting only as "set" or "unset". A setting added later stays hidden until it is listed. The private debug download is unchanged. Thanks @sgreadly. (#2728)

### Fixed

- **Signing in from a link opens the page behind the link.** If you followed a link to a book and had to sign in first, you ended up in the library.

- **Reloading metadata from disk keeps the book description when the file has none.** An embedded description still updates the library. Thanks @jusbenny0. (#3400)

## [v4.1.103] - 2026-12-27

### Changed

- **The web reader's panels match the page you read.** Contents, search, highlights and Reading appearance opened dark blue over a light page. They now follow the page theme, and on a computer the page stays in full light while you change its look.

- **Contents show where you are.** The chapter you're reading is marked, and the list opens at it.

- **A book that names no font is set in Literata** instead of the browser's plain default. If you chose a font, that stays.

- **More room between two pages side by side.**

### Fixed

- **"Book default" keeps the book's own font.** The new reader replaced the font a book sets for its whole text with the browser's.

- **Nothing from one page runs over the next.** A row of stars or a very long word that didn't fit on a phone's screen was drawn on top of the following page's text.

- **Text a book colours for white paper can be read on the dark and black pages**, where dark blue or black letters used to disappear.

- **Looking something up no longer moves your place when you read by scrolling.** Opening a search result or a highlight was saved as where you are reading. (Since v4.1.101.)

- **Search results in a book start and end with whole words** and name the chapter the match is in, also when one file of the book holds several chapters.

- **On a computer, the button that closes Reading appearance can be seen** on a light page.

## [v4.1.102] - 2026-12-27

### Added

- **Put the book you're looking at in someone's library.** On a book's page, an administrator finds "Add to a user's library" in the menu with more actions, with the accounts that have their own library. It used to take selecting the book in the library first. Thanks @iroQuai. (#3393)

- **The KOReader plugin's own releases say what changed.** Each one lists the entries about KOReader since the plugin's release before it, so you can read them in a plugin store before you update. Thanks @iroQuai. (cwngsync.koplugin#8)

- **Four more fonts in the web reader.** Bitter and EB Garamond for books, Atkinson Hyperlegible Next for letters that are easy to tell apart, and OpenDyslexic. They come with the server, so they work without installing or uploading anything, in the classic reader too.

### Changed

- **On a computer, the reader's bar leaves when you turn a page**, as it already did on a phone. Move the mouse to the top of the window and it's back.

- **A wide window shows two pages side by side**, unless you chose one column under Reading appearance.

- **On a phone, the highlights square sits in the top row of a book's page**, right after the pencil, instead of dropping to the last row. Thanks @iroQuai. (#882)

### Fixed

- **Long words in a book's title stay whole on a phone.** The title beside the cover is a little smaller there.

- **A My Library rule says why it can't set a value.** With a condition such as "contains", the choice to set the value when a book is added by hand was missing without a word. The page now says which condition it needs. Thanks @iroQuai. (#3394)

- **Some texts were back in English in every other language.** Among them "Ejecting…" for a Kindle on the cable, "Set sleep screen" on a device's page and "Your rating (stars)" in the advanced search. Their translations are back.

## [v4.1.101] - 2026-12-26

### Added

- **Continue reading.** A book you've begun in the browser says how far you are, on its cover and on its page. Other devices still only hear about it if you share your place.

- **Back to where you were.** After opening a search result, a chapter, a link, a highlight or a bookmark in the web reader, one tap returns you to the page you left. The word you searched for is marked on the page.

- **See the series and volume when you pick a book in KOReader.** In the plugin's library, covers carry a small label such as "Dune #2"; inside a series it is only the number. The plain list and a book's menu show it too. Asked for by @uschi1. (#3261)

- **Scroll through a book in the web reader.** Under Reading appearance, "Moving through the book" lets you choose between turning pages and scrolling. The chapters follow each other. Highlights, links, search, reading aloud and your reading place work the same in both.

- **Choose how the text lines up in the web reader:** as in the book, left, or justified.

### Changed

- **On a phone, Reading appearance leaves the page in sight**, with the text size at the top, so you see what a change does.

- **On a phone or tablet, the bar and the arrows leave when you turn a page.** Tap the middle of the page to bring them back.

- **With a mouse, the highlight colours appear next to the words you selected.**

- **Marking several books as read or unread asks first**, because the opposite button can't bring back which ones were read before. Asked for by @iroQuai. (#3376)

- **Long words are split at the end of a line in the web reader**, as on an e-reader, so justified text on a phone no longer has wide gaps. It works in the languages your browser knows.

### Fixed

- **Links in a book can be read on a dark page.**

- **A double-click that missed the text no longer saves an empty highlight.**

- **You can see which words you picked on an iPhone.** Holding a word in the web reader brought up the colours but marked nothing in the text.

- **Highlights stay on their words in the web reader.** When the font arrived after the page was laid out, a highlight could sit on the words beside it, and the number of pages left was off.

- **A book file that can't be read says so** in the web reader. It used to keep loading forever.

- **Chapters no longer turn red under the mouse in some books**, among them many from Project Gutenberg.

## [v4.1.100] - 2026-12-26

### Fixed

- **The page stays its size when you type on an iPhone.** Tapping a field, already at sign-in, made Safari zoom in and stay there, with the edges of every page cut off.

- **Reading aloud marks the sentence it is on, on iPhones and iPads too.** Safari left earlier sentences marked and marked only part of the current one.

## [v4.1.99] - 2026-12-26

### Added

- **Change one permission for many accounts.** On Admin ▸ Users, "By permission" shows who has a permission and gives it to everyone, or takes it away, at once. With many accounts there is a search. (#584)

### Changed

- **The library's location is part of the new interface.** Admin ▸ Library location shows which library is in use and how many books it has. If you enter another folder, the page first says what is there. Another library deletes what your readers stored with the old books, so you have to agree to that; before, it happened without a word. (#584)

- **Accounts can be imported from LDAP in the new interface.** When people sign in with LDAP, the button is on Admin ▸ Users. (#584)

- **A book's highlights are one tap away.** When a book has highlights, its page shows a square with their number beside the other buttons, and it opens them. Before, they were only in the menu. Asked for by @iroQuai. (#882)

- **CrossInk and other CrossPoint forks get the smaller pictures too.** Since
  #3170, an EPUB that a CrossPoint reader downloads from the OPDS catalog gets
  grayscale pictures sized for its screen. Forks that send their own name, such
  as CrossInk (and CrumBLE and YACP, which send CrossInk's), InkPoint X,
  CrossMux, CrossPlay and Witch(hunt) Reader, got the original book.
  They now get the same copy. Forks that still send CrossPoint's name, such as
  CPR-vCodex, CrossPet, Matcha Reader and Inx, already got it.

### Fixed

- **"Email Your Users" lines up with the button next to it** in the classic admin page. (#3386)

## [v4.1.98] - 2026-12-26

### Added

- **Read a book in the browser without a connection.** Choose **Keep on this device** under Files on a book's page, and the web reader opens it on the train or while your server is off. Your place is sent to your account once the library can be reached again, unless you read further on another device in the meantime. The books you kept are listed under your account menu, and signing out removes them. New highlights and bookmarks need a connection. It works for EPUB books and needs an https address, because browsers don't allow it without one. (#325)

- **Your year in books.** A page with every book you finished in a year, month by month, with your highlights and hours. You find it under your name at the top right; around New Year the library points to it. "Make a picture to share" turns the covers into one picture for your friends. If a date is wrong, tap it to change it; books you once marked as read all together can be left out in one go. Only you can see your page.

- **Import your highlights and notes from a Kindle.** On your account page, choose "Import highlights and notes" and then the file My Clippings.txt from the Kindle. Each highlight goes to its book and its place in the text, with the note you wrote to it, in any language the Kindle was set to. If a book isn't recognised, you can choose it yourself. The same file from KOReader or an Xteink reader works too. (#883, asked for by @iroQuai)

- **Statistics in the new interface.** Admin → Statistics shows who uses your server, which books they open, download or send, how your library grows, what the server did by itself, and failed sign-ins. Pick a period or one person, and save everything as a spreadsheet. ([#584](https://github.com/new-usemame/Calibre-Web-NextGen/issues/584))

- **My Library can fill itself by a rule.** Under "Library contents" (your account, or an account under Admin) choose "Add books that match a rule" and use the same conditions as a smart shelf, for example "Collections is Kids". Matching books join now and whenever a book starts to match, also when you set the value later in Calibre. A book you take out stays out. If you want, books that stop matching leave again. (#3271)

- **And the other way round: a book added by hand gets the value.** When the rule is one value in a tag or a column that holds several, adding a book to that library can set the value and taking it out can clear it. The column's other values stay. (#3330)

- **Archive several books at once in the new interface.** Select books in your library or on a shelf and choose **Archive**. On the Archived page the same button takes them back out. (#2184, asked for by cammarata.m on Discord)

- **Take several books off a shelf at once in the new interface.** Select them on the shelf and choose **Remove from shelf**. The books stay in your library.

- **A smart shelf can have its own sort order.** Set it under Edit: by title, author, series, date, rating, or a custom field an administrator made sortable. The shelf then opens that way in both interfaces, in every browser, and in OPDS apps. Anyone can still pick another order for themselves, and duplicating the shelf keeps it.

- **An admin can hide personal ratings and reviews on book pages for everyone.** It's in Admin under Library and display, and leaves more room for the description. Readers who do rate their books turn it back on in their own account. (#3219, asked for by @marcbela85)

- **Bookmarks in the web reader.** The bookmark button marks the open page, as many as you like, and shows filled when you are on a marked page. The Contents drawer has a Bookmarks tab with the chapter, the first words and how far in each one is. Going to a bookmark doesn't move your reading place until you turn a page. A bookmark stays with its words when you change the font or switch device, and only you can see yours (#325).

- **The web reader can read a book aloud.** Press the headphones in the reader's bar, or "Read aloud" under Reading appearance on a phone. It uses the voices of your own device, marks the sentence it is reading and turns the page as it goes. You can pick a voice and a speed, skip a sentence, or let it stop after 15, 30 or 60 minutes. (#325)

- **Look up a word while you read.** Select a word in the web reader and choose Look up: its meaning opens over the page, from Wiktionary, in English. A form such as "went" also brings up "go". Your server asks Wiktionary, so Wiktionary never sees who is reading (#325).

- **Basic settings are part of the new interface.** Uploads, Kobo sync, registration, anonymous browsing, covers, Hardcover and Google Books keys, password rules, log files and more are under Admin ▸ Basic settings, with a search to find one quickly. Only what you change is saved, and if a setting needs a restart the page says so first and waits for the server to come back. (#584, asked for by @Glennza1962 and @alva-seal)

- **CWA settings and Scheduled tasks are part of the new interface.** They are now one page, Admin ▸ Import and automation: what happens to new books, conversion, metadata providers, duplicates, Hardcover, backups and scheduled tasks. Settings that don't apply stay out of the way until you turn on what they belong to, and only what you change is saved. (#584)

- **The classic "UI Configuration" page is part of the new interface.** Admin ▸ Library and display holds the site title, announcement, sidebar links, support link and custom CSS, books per page, sorting, custom columns, tags for uploads, the OPDS catalog, and what new accounts start with: permissions, theme, language, fonts, sidebar entries and which tags they see. Only what you change is saved. (#584)

- **Administrators can edit an account in the new interface.** Admin ▸ Users ▸ Edit changes the name, email, password, language, e-reader addresses, Kobo and OPDS shelves, the sidebar, and which books the account may see by tag or custom column. (#584)

- **The Guest account is on the list of accounts while anonymous browsing is on.** There you choose what visitors can do and which books they see. (#584)

- **The server's log is part of the new interface.** Admin ▸ Logs shows the newest entries first, with a search and a filter for warnings and errors. "For a bug report" gives you the entries on screen without account names, addresses and sign-in tokens, ready to copy. (#584)

- **The tools for the whole library and the server are part of the new interface.** Admin ▸ Tools converts the library, repairs its EPUB files, or writes covers and details into the files, and shows how far it is and what it did. You can also make the cover thumbnails again, reconnect the library, restart or shut down the server, and download the support pack. It says so when the import isn't running. To repair a single EPUB, use Repair under Files on the book's page. (#584, thanks @Glennza1962 and @alva-seal)

- **See where you're signed in.** "Devices and browsers" on your account page lists every browser signed in to your account, with when it was last used and how it got in, and signs any of them out from there. App passwords are in the same list. (#3383)

- **A magic link tells your other browsers.** When a link lets a new browser in, the ones you were already using say so once, and one click signs it out again. (#3383)

- **The library in KOReader has an X to close it.** It sits at the top right, beside the search, and takes you back to the screen you came from. (cwngsync.koplugin#6, asked for by @iroQuai)

- **The Tags page can add a clean-up rule.** Renaming, merging or deleting a tag stays a one-off edit, but an admin can tick "Also add a rule in Metadata clean-up" to keep it: a rename stores "old becomes new", a delete stores a drop, and rules that produced the old name follow the change. The page says which rule was added and links to Metadata clean-up, where the rule can be changed or removed. Tags page edits are also listed in the clean-up page's History, where Undo puts the books back and then any rule it added, skipping anything changed since (Discussion #2481, #2438).

### Changed

- **Importing highlights stays in the new interface.** The Import button on a book's highlights no longer opens the old one. The page says where on your Kobo the file is, and afterwards lists only what actually happened. Administrators can also import from Calibre's own viewer there. (#584)

- **Writing to all accounts is part of the new interface.** Admin ▸ Email your users sends an email to everyone or to the people you tick, with a test to yourself first. Paragraphs and line breaks now arrive as you typed them, without writing HTML. (#584)

- **Uncertain Hardcover matches are part of the new interface.** Admin ▸ Tools ▸ "Check uncertain matches" shows your book beside the ones it might be. Choose one, or none of them, which you can undo. Below it are the books without a Hardcover ID. (#584)

- **The KOReader plugin downloads straight from the Devices page.** "Set up by hand" used to send you to the old interface for it. (#584)

- **The Dutch and French translations are complete again.** Every text that can be translated now is, including the help texts on the classic admin pages, and many odd Dutch texts have been rewritten in plain Dutch (#1700, reported by @iroQuai).

- **KOReader no longer interrupts you while your library syncs by itself.** The notices that count the books of a large sync now show only after Sync now and while a device is first set up. To see them every time, turn on Advanced ▸ Show progress of automatic library syncs. (#2708, asked for by @magdalar)

- **On a phone, the bar for selected books can show what its icons mean.** Tap "Show names" to open it into a list with every action's icon and name. The icons are also larger and easier to hit. (#3376, asked for by @iroQuai)

- **A new password signs out every other browser.** Before, a browser that was already signed in stayed signed in. (#3383)

- **The support link offers GitHub Sponsors as well as Ko-fi.** The link in the Help menu and in the classic interface now opens a page on our own site with both.

- **The message that asks for support waits a month and shows once.** Only the administrator sees it, and closing it closes it on every device. If you closed the old one, it stays closed.

### Fixed

- **A server without a library can be set up again.** With the new interface as the default, a new installation outside Docker, or a server whose library folder wasn't mounted, answered every browser with "too many redirects". You now get the sign-in page, and after it the page where you choose the library.

- **The web reader no longer goes back a page after a heading with a very long word.** With large text on a phone such a word reached into the next page, so the reading place and a bookmark made there opened one page too early. (#325)

- **Choosing a Hardcover match keeps the book's own ISBN.** The ISBN of the book on Hardcover replaced it, even when that was another edition.

- **Accented letters arrive intact in plain-text emails.** Every email CWNG sent left out which character set its text uses, so some mail apps showed "Ã©" instead of "é".

- **Statistics count what happens in the new interface.** Opening a book in the web reader, searching and wrong passwords were only counted in the classic interface, so those numbers were too low. "All time" now covers everything; most charts stopped at the last 30 days.

- **You stay signed in as long as you use the app.** A browser had to sign in again every month, even one used every day. (#3383)

- **Signing out no longer ends another browser's sign-in.** Two computers at home with the same browser version shared one, so logging out of the first signed out both. (#3383)

- **A syncing Kobo no longer counts as hundreds of logins.** Every request it made was stored as a new sign-in and counted in the statistics. (#3383)

- **Kobo finds books that aren't in English.** Fetching details from Kobo always searched the US store, which leaves out other languages. New books are now looked up in the store for their own language, and a search by hand uses the language of your interface: French, German, Spanish, Italian, Dutch, Portuguese and Japanese, and the US store for the rest. Kobo can also look a book up by its ISBN. (#3342, thanks @iceyy-y, reported by @mchainey97)

- **Screen readers say who wrote a book in the library's grid.** They announced only the title, so two books with the same title sounded alike. The author and the fields you chose to show now follow it.

- **`NETWORK_SHARE_MODE` and `DESKTOP_COMPAT_MODE` no longer fill the log.** What they do is logged once, when the server starts. It used to come back as a warning with every imported book. (#2082, reported by @magdalar)

- **"Convert missing KEPUBs now" says what happened.** It now tells you that the conversion started, or that one is already running, and where to follow it. Before, it only said the configuration was updated, and a conversion that was already running looked like a wrong setting. (#1674)

- **Two messages after saving a settings page no longer cover each other.** With the dark classic theme, "configuration updated" and a warning were drawn on top of one another, so neither could be read. They now appear one under the other.

- **KOReader says when its sign-in is no longer accepted.** After replacing the old cwasync plugin, or changing or removing a password, every sync failed without a word. The plugin now says so and offers to connect again, with a code or a password. It never asks over an open book (#2693).

- **KOReader: a sync that ends while you open a book finishes properly.** The plugin tried to refresh the file browser you had just left, and that error stopped the sync before its last step. A book sent from the website could then stay in the queue although it had arrived.

- **"Share my place" shows for a KOReader device as soon as it has synced.** Until a reading place had been sent, the Devices page said the device always shares its place (#2693, #2722).

- **Searching slow book sources no longer stops after 15 seconds.** Prowlarr and Jackett often need longer, so a search now waits up to 50 seconds, and says so when that wasn't enough. Reported by @guindous (discussion #3100).

- **Send to Kindle: two more kinds of broken books are repaired.** A chapter that is listed but isn't in the file, which Amazon refuses with E999, is taken out of the reading order. Letters that would show as � because the book claims the wrong encoding are put right. The Kindle EPUB Fixer does this, and it is on unless you turned it off. Found by @sjoblom, with test files (discussion #3224).

- **Highlights are no longer lost on the way to Hardcover when it is busy.** Hardcover refuses requests when many come at once, for example after syncing a book full of highlights. CWNG now waits and tries again. Highlights that were refused earlier, or that were still waiting when the server stopped, are sent the next time you sync a highlight, with their page. (#3223, reported by @nioc)

- **Editing a note no longer shows as a failed Hardcover sync.** The change did arrive, but CWNG recorded it as an error.

- **A jump from the table of contents in KOReader now reaches the Kobo and the web reader.** KOReader then names the whole chapter as its place, which CWNG couldn't look up, so the Kobo stayed on its old page until you turned a page in KOReader. (#324, thanks @xVolta)

- **The debug log says why a Kobo keeps its own page.** When CWNG doesn't recognise the copy of a book in KOReader, it now says so and names the file, instead of only "never converted". (#324, thanks @xVolta)

- **The web reader reopens a book on the page you left.** In books whose text has line breaks in the file, as Project Gutenberg's do, it often opened one page earlier, every time. Search results and highlights in those books could open a page early too. Fixed in the new and the classic reader (#325).

- **The CWNG library fills on KOReader 2025.04.** Every cover was thrown away there, so the library stayed empty and **Sync now** ended with "Your library is updated, except" all your books. On a KOReader older than that, where the plugin can't run, the menu now says to update KOReader instead of showing nothing (#3362).

- **Scheduled duplicate scans run when their schedule contains a comma.** A schedule such as `0 3 * * 1,3`, for Mondays and Wednesdays, was accepted but the scan never ran.

- **Weekdays in the duplicate scan schedule mean what they do in cron.** `0 3 * * 1` now runs on Monday; it used to run on Tuesday, and 0 ran on Monday instead of Sunday. If you had shifted your days to make up for it, shift them back.

- **A new schedule for duplicate scans or the clean-up of archived books applies at once.** It used to wait for a restart of the server.

- **Ignoring one format no longer ticks others on the settings page.** With only KEPUB ignored, EPUB was shown as ignored too, and saving the page then really ignored it.

- **Books waiting to be sent to an e-reader are still sent after you change the scheduled tasks.** Saving that page used to drop them until the next restart.

- **The settings page names the server's real time zone.** It always said UTC, while schedules follow the time zone the server is set to.

- **A mistake in the rule for ignoring custom columns no longer breaks every book page.** The rule was saved as it was and each book then ended in an error. Now a rule that isn't valid is refused, with the reason. The rule for sorting titles is checked too.

- **Saving the classic "UI Configuration" page keeps the default theme for new accounts.** Its theme menu had only one choice left, dark, and replaced whatever you had picked in the new interface.

- **Lists by series in KOReader show your whole library.** KOReader only learned a book's series and authors once its cover had been on screen, so its own series view, or that of plugins such as Bookshelf, missed most books until you had paged through the library. They are now read in the background after a sync. (cwngsync.koplugin#4, reported by @cpp-10)

## [v4.1.97] - 2026-12-25

### Added

- **Choose who can use Book sources on each account's card** in User administration, next to their other permissions. They're the same two switches as on the Book sources page, and they show up while Book sources is on. (#2639)

- **The web reader shows where you are:** the chapter, how many pages are left in it and how far through the book you are, in a line under the page (#325).

- **"Tags for uploaded books" suggests the tags you already have.** It works as in the book editor, also after a comma when you enter several (#3343).

- **Choose which trusted accounts a service token can manage.** Under Admin →
  Service tokens, tick Upload books, Edit metadata or Delete books, and an
  invitation service such as Wizarr can also create, update and remove accounts
  with those rights. You can change this on an existing token without replacing
  it. Nothing is ticked unless you do it, and admins, the Guest account and
  accounts whose book requests are approved automatically stay out of reach.
  Requested and built by @mstewart14. (#3350)

### Changed

- **The plugin docs explain how to move from DeACSM to ACSM Input.** They cover the June 2027 cut-off, signing in with a ByteBooks ID, backing up, merging the new key and rolling back (#3126).

- **Lines in the web reader stay a comfortable length on wide screens** instead of running across the whole window (#325). The space beside the page turns it. "Full width" under Reading appearance brings the old layout back.

### Fixed

- **No more false ownership and time zone errors when the container runs as an ordinary user**, as with rootless Podman and `--user`. CWNG no longer tries to hand your library to another account or to write the system time zone files, which it can't do there and doesn't need. A folder it really can't write to is still reported. (#3212)

- **Time zones such as `America/Indiana/Knox` are recognised at startup.** Only names with two parts were. (#3212)

- **A book opens in the web reader again after its file was replaced by a shorter one.** A saved place in a part that no longer exists stopped it with "No Section Found"; it now opens at the beginning.

- **The web reader's Black theme is black across the whole window.**

- **"Send to e-reader" is hidden when no mail server is set up.** Clearing the server field and saving counted as set up, so the button stayed. The classic book page showed it to anyone with an e-reader address, mail server or not (#3345).

- **Running `python cps.py` from a source checkout no longer leaves cover thumbnails, `user_profiles.json` and other generated files in `git status`** (#3351). The Google sign-in files it can keep there are ignored too, so they can't be committed by accident. Thanks to @Rol3333 for reporting it.

- **With "Automatic Metadata enforcement" off, automatically fetched details now reach the `metadata.opf` file beside the book** at the next metadata backup. That file kept the details from the import for good, so apps that read it, such as Audiobookshelf, never saw the new ones.

- **A Kobo no longer gets the same collection again on every sync.** This could happen after you added a book to a shelf, until the shelf changed again.

- **OPDS paging stays on feeds whose address contains characters such as `#`, `?` or `+`.** For example, following Next in a path-based search for C# or C++ now opens the next results page instead of repeating page one.

## [v4.1.96] - 2026-12-24

### Added

- **Advanced search in the new interface can leave out languages and series.** Only tags and formats could be excluded there; the classic search form already had all four.

- **You can type the magic link's code instead of scanning it.** Open `/pair` on your server from a signed-in device and enter the code the new one shows.

### Changed

- **Books already waiting when the server starts are imported sooner.** The importer used to watch each one for 2.5 seconds to see whether it was still being copied. It now does that only for files that changed in the last minute (#2907).

- **Import messages about Adobe `.acsm` tickets name the current plugin.** They pointed to DeACSM and its folder; the plugin is now called ACSM Input and keeps its account in `plugins/ACSMInput`. They also say that versions before 0.1.1 stop working after June 2027. (#3126)

### Fixed

- **Running the server directly on Windows: folders work, and a timed-out export leaves nothing behind.** Uploads, library refresh and conversion refused every folder, including valid ones such as `C:\Books\ingest`. And when an export took too long, Calibre's worker process kept running after the export was stopped. (#2233, #2601)

- **Downloads with metadata embedding include the current library cover.** Changing a book's cover left the previous image inside OPDS and other embedded downloads, even though the catalog already showed the new one. The export now writes the updated cover into the delivered file and removes the leftover cover image from the temp directory. (#3236)

- **Guests can no longer mark books as read.** All guests share one account, so one person's mark showed up for everyone. The option is gone for guests in the new interface, the server refuses the change, and marks guests had already set are removed (#3337).

- **Excluding languages in Advanced Search now excludes books in those languages instead of books in a series.** Books in the excluded language stayed in the results, and every book that belongs to a series was dropped.

### Security

- **The magic link now asks first.** Opening the link or QR code on a signed-in device shows which kind of device wants to sign in, as whom, and the code it shows. Nothing happens until you choose Yes. The link no longer contains what the new device signs in with, and that isn't written to the log. Only servers with the magic link switched on are affected; it's off by default.

## [v4.1.95] - 2026-12-24

### Added

- **Header login can check the Cloudflare Access token.** Admin > Security (and the classic Configuration page) has two new optional fields under reverse-proxy login, the Cloudflare Access team domain and the application AUD tag. When both are set, a header login is only accepted if the request also carries a valid `Cf-Access-Jwt-Assertion` for that team and application, and its email matches the header. Leave both empty and nothing changes; one without the other can't be saved. The team domain is checked when saved, and a token whose signing keys can't be fetched refuses the login instead of erroring. Adds PyJWT. Offered in #2480.

- **You can share highlights between your own devices.** Tick "Share my highlights" under Account → Devices on each KOReader device and Kobo you want to include, and on the web reader. Those devices then show each other's highlights and notes, and changing or deleting one changes it on all of them. It's off for every device until you tick it. Update the NextGen Sync plugin on each KOReader device first. A Kobo shows the others' highlights when you open a book or sync, once you've made a highlight on that Kobo. Asked for by @nioc in #3310.

- **The Library can show books in pages instead of loading more as you scroll.** Choose it under View settings, Long lists. Each page holds the number of books set as Books per page in the server settings, and you can step through the pages or type the one you want. The page is in the address, so Back, a reload and a bookmark all return to it. Shelves and smart shelves follow the same choice. Reported by @TangentFoxy in #1625.

- **Smart shelves can be sorted by author, series, publication date and your rating.** The sort menu on a smart shelf only had Newest, Oldest and Title. It now has the Library's other choices too, and each shelf remembers the one you picked. Requested by @imagineit83 in #3275.

### Changed

- **Adding a download client is easier to fill in.** Name and address come first, the address field shows what each client's address looks like, and **This connection is on my home or local network** starts switched on for download clients.

- **Book sources work for you as soon as you switch them on.** The admin who turned them on was still told that Find books wasn't available to their account, and then had to approve their own requests. They now get access right away, without needing approval. Everyone else still starts without access, and you can change both in the list on the same page.

- **Force full Kobo sync now says what it does to the books on your Kobo.** The Kobo shows them as not downloaded afterwards, so you have to download the ones you want again. The question you confirm didn't mention that.

### Fixed

- **Books you marked as read long ago show as read on your Kobo.** Read marks from older versions were never sent, so after a reset, or on a new Kobo, those books came back as unread. They now arrive as read when **Share my place** is on for that Kobo (Account → Devices). Reported by @stripeymonkey in #1606.

- **A finished book you mark as unread stays unread in the classic reader.** Opening it again jumped back to the last page and marked it as read once more, because the browser still had the old place. It now starts at the beginning. Reported by @TangentFoxy in #1626.

- **Duplicate scans find a book when only one copy lists a second author.** With the hybrid scan method, a copy by one author and a copy that also names a co-author were kept apart and never compared. (#3238)

- **Edits are saved again after `metadata.db` is replaced by an identical copy.** Restoring or re-copying the library file with its times kept left the server on the old file. With `NETWORK_SHARE_MODE` on, saving a title failed with "attempt to write a readonly database"; with it off, the edit looked saved but never reached the new file. The server now switches to the new file by itself within seconds, without **Reconnect Calibre Database**. Reported by @delightfuldude. (#3302)

- **A note you add in the web reader to a highlight made on a Kobo now shows as a note on the Kobo.** The Kobo got the text but showed no note symbol for it.

- **Comics, PDFs, text files and audiobooks remember where you were.** In the new interface, comics, text files and audiobooks opened at the start every time, and a PDF's page was only remembered in the browser you used. Your place is now kept in your account, so it's there on your other computers and phones too. If you share the web reader's place with your e-readers, these books count as well. Reported by @jaimedomoticaiot-maker in #3315.

- **Turning on Book sources before adding a source no longer fills the log with warnings.** The background worker tried to open an encryption key that is only created with the first source, and warned every 5 seconds. The warning for other failures now names the exception type and where it was raised, without its message. (#3318)

- **A requested book no longer stays on "Importing" forever.** The finished download was placed in the ingest folder, but the ingest service could miss it, and the book only arrived after a restart.

- **Testing a download client or indexer now says what to fix.** Under **Admin → Book sources**, a missing category, a folder CWNG can't open or a wrong address all ended in "The connection did not answer with a response we can read". Each now has its own message, and an indexer whose download client fails says so.

- **Find books no longer calls an indexer empty before you search.** An indexer has no list to browse, so the page now asks for a title or author.

- **A server stopped during its very first start now sets itself up again.** Until now it stayed broken: every later start ended with "no such table: settings", and you had to delete `app.db` by hand. The incomplete file is kept next to the new one as `app.db.unfinished-` and the time. A database with settings, shelves or added accounts is never touched.

- **Pressing Escape while dragging a smart shelf no longer opens it.** After Escape, letting go of the mouse over the same card counted as a click and opened the shelf.

## [v4.1.94] - 2026-12-23

### Added

- **Admins see when someone's book request is waiting.** The account button gets
  a dot and its menu says how many requests to approve. Before, a request showed
  only at the bottom of the Book sources page. It now comes first there.

- **Books without a cover can stay without one.** Importing an EPUB with no
  cover gave it a picture of its first page, and a converted book got a plain
  title card, so a smart shelf could not list the books still missing a cover.
  A new setting, "Leave a new book without a cover if its file has none", stops
  that. It is off unless you turn it on. Asked for by @TangentFoxy.

- **Put your smart shelves in the order you want.** Drag a card on the Smart shelves page, by mouse or by its handle on a phone, and the sidebar follows. The arrow keys move a shelf from its handle too. The order is saved to your account, so it is the same on every device and nobody else's changes. New shelves go last, and **Sort A–Z** puts everything back. Requested by @iroQuai.

- **You can sign in with a password when your reverse proxy signs you in.** Choose **Sign in with a password** in the account menu, or open `/login?local=1`, and that browser asks for a username and password. An admin with a local account no longer has to go around the proxy. **Continue as** on the sign-in page goes back to the proxy's account, and so does signing out.

- **Turning on the proxy sign-in no longer locks you out of the settings.** If the proxy's account isn't an admin, the browser you saved from keeps its sign-in and tells you so.

- **Smart shelves have their own place in the sidebar.** Customize lets you drag
  the Smart shelves section anywhere, apart from Shelves, or hide it. Asked for
  by @alva-seal.

### Changed

- **Every page in the new interface now has the same layout.** The title stays in the same spot and at the same size as you move around, with the icon you clicked in the menu beside it. It also stays put while a page loads, when there is nothing to show and when something goes wrong. Grids and tables share one width, forms and reading pages a narrower one. Reported by @chloeroform.

- **Installing without Docker on Python 3.14 now stops at once and says why.** Before, pip failed partway through compiling a package. Python 3.11 to 3.13 work. On Windows use 3.11 or 3.12, where nothing has to be compiled.

- **The Smart shelves page uses the Order Mode from your profile.** It was always alphabetical, even when your sidebar was not. The smart shelf choices for Discover and for an e-reader's books follow the same order.

- **The Tasks page says when a scanned PDF was not converted, and why.** Under Recent imports such a file now reads "Added as a PDF. It was not converted, because its scanned pages are too large." Before, only the container log said so. Reported by @budget-coder.

- **"Kobo two-way annotation sync" is now called "Kobo highlight restore".** The old name sounded as if it shared highlights between your e-readers. It gives a Kobo its own highlights back, for example after you download a book again. You still see the highlights from all your devices together on the book's highlights page and in the web reader. Reported by @nioc.

### Fixed

- **Find books no longer sits on a spinner on a slow disk.** Opening a catalog
  page saved every link on it separately, which could take over 40 seconds and
  held up other changes meanwhile. It now saves the page once.

- **Searching Project Gutenberg in Find books works.** Gutenberg points apps to
  a search file it no longer has, so every search failed. Its results also name
  the author now, so editions with the same title can be told apart, and a
  book's language is written out instead of shown as a code like "eng".

- **The My Library card no longer pushes the User administration title down the page.** The card now comes below the title, so the page starts where the others do.

- **Choosing books for an account no longer scrolls sideways on a phone.** The **Select all** button gets its own line there.

- **Discover follows the Book density setting.** Its covers stayed the same size
  whichever size you chose for the Library. Reported by @TangentFoxy.

- **The stand-in for a missing cover stays readable when it is small.** In
  Discover and in dense grids the title ran into the author's name.

- **"Design a cover for books that arrive without one" now designs them.** The
  picture made from an EPUB's first page counted as a cover, so many books never
  got the design you had chosen.

- **Searching for metadata follows your provider list.** The search screen
  listed providers alphabetically, whatever order you had saved. Databáze knih
  and Wikidata also stayed on offer there while the settings page showed them
  unticked. Change anything in the list and save, and what you see is what the
  search offers. Reported by @iroQuai.

- **A Kobo opens at the right chapter when KOReader stops at a chapter's title image.** At a chapter that starts with an image, a line or a hidden anchor, the Kobo got the new percentage but opened at the old page. It now opens at that chapter's first words, and a Kobo's title image reaches KOReader the same way. (#324)

- **Authors found by automatic metadata fetch sort by last name.** A new book whose author was fetched kept "Unknown" as its author sort, and a new author was filed under their first name. Libraries set to ASCII file names also kept the old folder, for example `Unknown/`, after a fetch; it now follows the new title and author. (#3287)

- **New books without an author are matched better.** Automatic metadata fetch searched for the title plus the word "Unknown", which found junk records and could file the book under "unknown author". It now searches for the title alone and ignores such names. (#3287)

- **A PDF downloads exactly as it is in your library.** With **Embed Metadata to Ebook File** on, which is the default, Calibre rewrote every PDF to add its title and author. That was slow and could make the file many times larger: one 3 MB PDF arrived as 81 MB. Downloads and email now send the stored file. EPUB and the other formats still get the current metadata. (#3288)

- **Adding a tag such as `to_read` no longer renames another tag.** `_` and `%` in a new tag, author, series, publisher or custom column value worked as wildcards, so `to_read` could match the existing `to-read` and rename it on every book. They are now ordinary characters.

- **View settings on a phone no longer ignores a tap.** After using a keyboard,
  the menu could move as you touched an option, and nothing changed.

## [v4.1.93] - 2026-12-23

### Added

- **Smart shelves can filter on file format.** Pick Format in either rule
  builder to collect, say, every PDF. The picker lists the formats your library
  actually has, and "is empty" finds books with no files at all. In the new
  interface, choosing any field with a picker now uses the option you see
  straight away; before, the rule stayed empty until you
  changed it. ([#1285](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1285))

### Changed

- **The next books load before you reach them.** Long lists in the new interface now fetch more books one screen ahead, instead of when you've already scrolled to the end. (#628)

- **The Account page starts with you.** Your name, picture and profile settings come first in the new interface, followed by your devices and library settings, and the email message box sits with the other email settings. (#628)

### Fixed

- **Converting a book to KEPUB can no longer delete its EPUB.** With **Embed Metadata to Ebook File** on, which is the default, the conversion works on a temporary copy and removes it afterwards. When Calibre couldn't make that copy, because it was busy, timed out or failed, the EPUB in your library was removed instead. This could happen since v4.1.5. A book it happened to still lists EPUB, but the download fails: restore the file from a backup or upload it again.

- **Arabic, Hebrew and Farsi titles read correctly on classic theme book cards.**
  Titles, authors and series now follow their own language's direction on the
  library, search, shelf, author and series pages, so they line up on the right
  and punctuation stays at the correct end. ([#1671](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1671))

- **Fetching metadata from Goodreads finds books again.** Goodreads changed its
  site, so searches came back with no results and the books it did find had no
  description, tags, publisher, date or series. Those are filled in again. A
  book with an ISBN is looked up by it first. When Goodreads turns the server
  away, the search now says so instead of "No results". Goodreads is still off
  until you turn it on. Reported by @briffaantoine. (#303)

- **Books downloaded in KOReader show their description outside the CWNG library too.** When a book's file has no description, the plugin now keeps your library's description beside it, so **Book description** works in KOReader's file browser, inside the book and offline. The book file isn't changed, a description you wrote in KOReader is kept, and books already on the device get theirs the next time you open their description in the CWNG library. (#3232)

- **The first reading progress of a book reaches Hardcover.** Progress was dropped when the book was new to your Hardcover library or on Want to Read, and a book you finished before its first sync stayed on Reading. Both now show the right page and status. (#3237)

- **A contributor's pull request no longer opens with a failed check.** The check
  on who committed the work is only about our own branches, but it failed every
  pull request from a fork until a maintainer added a label. (#3278)

- **The Tasks page opens in Chinese again.** With the language set to Simplified or Traditional Chinese, the new interface showed an error there as soon as a book had been uploaded. Dates in What's New are written in your language too. Reported by @atogumo, who also found the cause. (#3286)

- **The same name in more places.** The page behind **About** is now headed About, and in the classic theme the Discover page and the smart shelf sorting setting no longer use the older names "Random Books" and "Magic Shelves". (#1097)

- **Setting up a book source tells you what to fix.** A failed connection test now says whether the other server wants a sign-in, the address is on your own network and not allowed yet, nothing answered, or the address isn't a catalog. A sign-in added while editing a connection is now sent to the other server; before, it was saved and never used. A new server no longer lists missing parts under **Book sources** before you've switched it on.

- **An empty library says how to add your first books.** Accounts that can upload get a button for it, and administrators are pointed to the ingest folder.

## [v4.1.92] - 2026-12-22

### Added

- **The ingest folder can take extra file extensions.** List them under **Extra File Extensions** in the NextGen settings, and those files are imported exactly as they are, never converted. With a Calibre plugin that reads the format, the title and cover come along. Asked for by @fernando-mesquita, who catalogs printed books beside digital ones. (#3246)

- **Library search suggests matching titles and authors as you type.** Tap a suggestion or use the arrow keys and Enter. Press Enter without choosing one to search for exactly what you typed. Escape closes suggestions, then clears the field on a second press. (#3270)

### Changed

- **View settings is on every page that shows books.** Shelves, smart shelves, author and other filtered pages, search results and the global library now have the same gear as the library, with the options for what covers show. **Export CSV** and **Export TXT** moved into it from their own button. (#2475)

### Fixed

- **The global library's toolbar fits on a phone.** Its buttons are no longer cut off, and covers no longer show through it while you scroll. (#2475)

- **Importing a book no longer checks your whole library afterwards.** After every book, the importer and the bulk converter checked the owner of every file in the library, though they run as a user who can't change it. On an 87,000-book library that took 53 seconds per book. (#3258)

- **A Kobo gets its collections after a full sync or a move to another account.** Shelves that hadn't changed lately were skipped, so their collections never appeared on the Kobo. **Force full sync** now sends them again to every Kobo on the account. Found and diagnosed by @Domoel. (#3265)

- **Select all and Done stay readable on phones.** Grid and list buttons sit beside Sort. Search counts now sit above the books so Upload stays beside the title. Open Advanced search from the search bar and return with Back to library. Refresh shows a brief confirmation or error without moving the books. (#3269)

## [v4.1.91] - 2026-12-21

### Fixed

- **Highlights stay on your Kobo when "Proxy unknown requests to Kobo Store" is off.** Books from a Kobo's first sync, and older books added to a synced shelf later, could lose their highlights when you closed or reopened them, though CWNG had saved them. CWNG now gives the Kobo the highlights it holds for that Kobo. (#3035)

## [v4.1.90] - 2026-12-21

### Changed

- **Shared smart shelves show everything on them.** If your account can browse the global library, someone else's shared smart shelf now lists every book your account may see, not only the ones already in My Library. Books you don't have get an **Add** button, on ordinary shared shelves too. Private shelves and what syncs to your e-reader stay as they were. (#2719)

- **A shared "Currently Reading" shelf shows what its owner is reading.** The New UI showed your own reading there. Classic already worked this way. (#2719)

### Fixed

- **Custom column pages show the category path properly.** The heading above the books reads Fiction › Horror instead of `Fiction.Horror`. (#1809)

- **Kobo sync no longer stops when the Kobo Store refuses a request.** With "Proxy unknown requests to Kobo Store" on, some accounts got an error from the store before the library sync began, and no books arrived. CWNG now carries on with your library. (#3091)

- **Your reverse proxy's headers no longer go to Kobo.** They can hold your IP address, server name and login name. (#3091)

- **KOReader shows your library’s book descriptions before and after download.** Long-press a book in the CWNG library and choose Book description or Book information. Offline, KOReader uses the description in the file when available. (#3232)

- **KOReader, Kobo and the web reader can now share your exact page after a title or cover change.** This also works when an OPDS or web download adds book details to the EPUB. Copies you downloaded that way before this update need downloading again. (#324)

- **KOReader can now share the exact page with Kobo and the web reader when you match books by filename.** With the updated plugin, you can pick up where you left off if your EPUB matches the library copy. (#324)

- **OAuth sign-in can work over plain HTTP.** Secure session cookies were forced on whenever OAuth was the login type, so a browser reaching the app over HTTP (for example inside a VPN) dropped the session cookie and the login never stuck. Setting `SESSION_COOKIE_SECURE=false` now turns that off. Without it, OAuth keeps secure cookies as before, and "Use via HTTPS" still forces them for every login type.

## [v4.1.89] - 2026-12-21

### Added

- **Download a whole shelf, series or author to KOReader in one tap.** In the
  CWNG library on your reader, open a list (Recent, a shelf, an author, a series
  or a search), tap the menu at the top left and choose **Download N books from
  this list**. Every book in it that isn't on the reader yet downloads, one
  after another, and if one fails the rest still come. To pick books yourself,
  use **Browse files**, select them with **+** > **Select files**, then tap
  **+** again and choose **Download N books** (KOReader 2025.10 or later).
  Requested by @magdalar. (#2530)

### Changed

- **Release images are now signed with Cosign 3.1.5.** The signature check for a
  release image works the same way as before. (#3053)

### Fixed

- **Changing only the capitals of a title no longer deletes the book on some network shares.** On a library stored on a share that gives each spelling of a file name its own file number (for example a Windows or NAS share mounted over SMB/CIFS), renaming "WHITE AS SNOW" to "White as Snow" took the book file for a duplicate of itself and removed it. The folder and file are now renamed in place, and a rename never deletes an identical file before moving the book over it. (#3249)

## [v4.1.88] - 2026-12-20

### Fixed

- **A PocketBook now sends your place when you press the power button.** Its
  KOReader puts the device to sleep without telling plugins, so the CWNG plugin
  only sent your place when you closed the book or pushed it by hand. With
  "Turn on Wi-Fi to send my place" on, the plugin now sends it as the device
  goes to sleep, turning Wi-Fi on if needed. If that fails, the plugin turns Wi-Fi
  on to send it when the device wakes and doesn't reconnect by itself. Closing a
  book while Wi-Fi is still connecting from a few pages earlier now waits for
  that connection instead of skipping the send. Update the KOReader plugin to
  get this. Reported by @uschi1. (#2972)

### Security

- **The bundled Calibre is now 9.21.0, up from 9.20.0.** Calibre fixed two bugs
  that a specially made book file could use to read files on the server: an
  EPUB whose cover points outside the book could pull in any JPEG the server can
  read, and a DOCX with linked pictures could copy local files into the
  converted book. A third fix is in the optional Calibre Content Server. If you
  import or convert books from places you don't fully trust, update soon.

## [v4.1.87] - 2026-12-20

### Added

- **List view on every book page.** The grid and list buttons that only a series had are now on the library, authors, tags, publishers, languages, ratings, formats, Hot and Discover too. A row shows the cover, title, authors, and the series with the book's number when it has one. Your choice is remembered for each kind of page, and "Show books as" in the library's View settings sets what the other pages start with. (#1721)

- **Read and Reading labels in list view.** Rows now show the same labels as covers, along with your shelves, chosen custom fields and the ⋯ menu, and Select works in the list instead of switching back to covers. (#1716)

- **Admins can find books whose files moved without the library noticing.** If the server stopped or lost its drive while a book was being renamed, the book stayed in the library but wouldn't open. Admin has a new section, "Find moved book files", that looks for such books and shows where their files are now. Repairing corrects the library and never touches a file. It also lists books whose files are really gone. (#2073)

- **Import the highlights you made in Calibre.** If you read in Calibre's own e-book viewer, your library already holds those highlights and notes. An admin can now copy them into their account from a book's highlights page, under Import. They then show up in the web reader and on synced devices. You can run it again at any time: it adds only what is new, and a highlight you deleted here stays deleted. Bookmarks are not imported. (#2808)

- **Let an invitation service such as Wizarr create and manage reader accounts.** Admins make a service token under Admin → Service tokens in the new UI. A token can list, create, update, delete and reset passwords of reader accounts and nothing else: the Guest account and anyone who can administer the server or upload, edit or delete books are out of its reach, it can't grant those rights, and it can be revoked at any time. Every request made with a token is logged. Admins can now also set another user's password from the new UI's API, as the classic admin page already allowed. See `docs/service-tokens.md`. Requested by @mstewart14. (#548)

- **Download a book from its cover.** On a computer, pointing at a book or
  reaching it with the keyboard now shows a Download button under Read now. A
  book with one file downloads straight away; with several, you pick the
  format. Each book's ⋯ menu lists Download for every format right after Read
  now, on phones too. It shows only for accounts allowed to download, and the
  "Show Read now and edit buttons" setting hides it with the others. Related
  to #757 and #1412.

### Changed

- **One list for metadata providers.** The settings page had one list for their order and another for which ones are on. Each provider now has its checkbox in the ordered list, turns grey when you untick it, and keeps its place. The list also works by touch and with the arrow keys. (#1695)

### Fixed

- **Saving the CWA settings page no longer switches on Goodreads and Bol.com.** They are off until you choose them, but the page showed them as on and saved that with any other change. (#1695)

- **Saving the CWA settings page before the provider list has loaded keeps your provider order.** It could be stored as empty. (#1695)

- **The web UI recovers on its own after a "database is locked" error.** When a write to app.db failed while another process held the database, every later page load could fail with an internal server error until the container was restarted. The request that hit the failed write now cleans it up when it finishes, so the pages after it load normally. Reported by @Glennza1962 in #2562; fix by @theluckystrike (#2584).

- **An account created by reverse-proxy login can now set its first password from Account in the new interface.** These accounts start with no password, and the form refused every attempt with "Current password is incorrect", so they could never set one for OPDS or KOReader sign-in. The form now asks only for the new password until the account has one, as the classic profile page already allowed. Reported by @splitsec2 in #2572.

- **Book sources settings no longer disappear after a restart.** With book sources turned on, the background import job could start loading the web pages' code at the same moment the server was setting them up. When the two overlapped, the book sources admin page and search answered "Not Found" until the next restart, and the log repeated "The setup method 'route' can no longer be called" every five seconds. The background job no longer loads any web page code. #2648.

- **With the Kobo store proxy off, highlights made on a Kobo no longer vanish from it (#3035).** For a book first downloaded through CWNG, the Kobo asked Kobo's own servers for the book's highlights, was refused, and then removed them from the device although CWNG had saved them. CWNG now answers those requests itself when it can tell its saved highlights are that Kobo's own, and waits while a book is still downloading instead of sending highlights early. Books already on the Kobo behave as before. With the store proxy on, only that wait is new. Reported by @sgreadly.

## [v4.1.86] - 2026-12-19

### Changed

- **An existing account has to be linked before single sign-on can make it an administrator.** This matters only if "Manage admin role" is on and the account is not an administrator yet. Sign in to it with its password and link it from your profile page, or have an administrator give it the role first.

### Fixed

- **Newly imported books appear in their sorted positions.** Returning from Upload now reloads from the first page if the library grew while you were away. Refresh library also rebuilds the list after a scan.

### Security

- **Single sign-on now opens the account it was linked to.** Generic OAuth used the user name or email address even when a link already existed. Administrators who use single sign-on should update.

## [v4.1.85] - 2026-12-19

### Added

- **Keep a book's reading off Hardcover from the new UI.** The edit page has the two Hardcover switches the classic editor has: one for highlights and notes, one for reading progress. They show when the matching sync is on. (#1307)

- **The new UI shows how big each cover is.** The cover editor and the metadata search list each cover's size in pixels, with a "Low-res" mark on small ones, as the classic UI does. Before you replace a cover you see the size of both. (#1308)

- **Choose which fetched tags to use.** When you apply a metadata search result in the new interface, its tags are shown in two groups: tags your library already has, and new ones. Take or leave a whole group, or single tags. A tag you already have keeps your spelling. (#1403)

- **The new Account page links to the settings it doesn't have yet.** "More settings" at the bottom opens the classic profile page, for things like automatic sending to your e-reader, linked sign-ins and the order of the OPDS menu. (#1605)

- **Admins can add their own links to the sidebar, for example to Shelfmark.** In the new UI they are under Admin → Library settings → Sidebar links, in the classic UI under Edit UI Configuration. Everyone who is signed in sees them, in both interfaces, and they open in a new tab. (#1785)

- **Apps written for KOReader's own sync server can connect.** Reading trackers such as Floppy can sign in with your user name and an app password, and can list your books with their reading places to match them by title. Use `/kosync` at the end of the server address. (#2258)

- **Administrators can see and change the books in a user's My Library.** In Administration, "View and change this library" on an account that uses My Library lists its books. Search and select the ones to take out, or switch to "Not in this library" to pick books to add. This replaces the form that asked for one book ID at a time. When you select books in the library or on a shelf, the bar at the bottom also has "Add to a user's library". (#2352)

- **Fetch metadata for many books, one after another.** Select books in the new interface and choose **Fetch metadata**. Each book opens in the metadata editor with its search already run: pick the result and the fields you want, or change the search, then **Save and continue** to the next one. **Skip** leaves a book as it was, **Back** returns to the one before, and **Stop** ends the review. The sources you switch on or off stay that way for the rest, and the next book's search runs while you work on the current one. Requested by @JoschD. (#2382)

- **Tag clean-up rules now also run on new books and fetched metadata.** The rules on Admin > Metadata clean-up used to change books only when you applied the preview. They now also tidy a new book's tags as it is imported, the tags an automatic metadata fetch adds, the tags offered by the edit page's metadata search, and tags read again from a book's file. If you already saved rules, this starts with this update. On the same page you can switch it off, or go further and leave out every new tag that no rule names and no book in your library has yet. Books already in the library still only change when you apply the preview. (#2438)

- **Choose where KOReader keeps the books you download.** In the CWNG plugin,
  "Folder for downloaded books" puts downloaded and sent books, with the
  folders that hold your highlights, in a folder of your choice, such as one
  you sync to other devices. Covers of books you haven't downloaded stay out of
  it. Books already on the device move there, and you can change it again later.
  Requested by @alva-seal, with ideas from @magdalar. (#2522)

- **Open your CWNG library in KOReader with a gesture or a button.** "Show my library" is now an action, so you can put it on a gesture or in a home-screen plugin such as SimpleUI. With a book open, it closes the book first. All of the plugin's actions now start with "CWNG:", so they sit together in the list; gestures you already set up keep working. Requested by @magdalar. (#2528)

- **Send many books to a KOReader device at once.** Select books in the library
  and choose "Send to device"; everything you picked downloads at the reader's
  next sync, up to the whole library. A book's "…" menu on its card now has the
  same action, with the reader you used last on top. Requested by @magdalar,
  with support from @hestepige123 and @Gauva1n. (#2530)

- **Export all your highlights and notes at once.** Your account page in the new UI has a Markdown and a JSON download covering every book. A script can fetch the same list with an app password, and ask for only what was added, edited or deleted since last time. See `docs/highlights-export.md`. (#2589)

- **Fetched page counts can go into your own column.** An admin chooses one whole-number custom column under "Save fetched page counts in", in the new Admin page or the classic view settings. "Fetch metadata" then offers the page count next to the other fields, and automatic fetching on import fills it for books that have none. Hardcover, Open Library, Google Books, Goodreads and Lubimyczytac supply one. (#2605)

- **Sort the library by series.** Two new choices in the sort menu, "Series A–Z" and "Series Z–A", group books by series name and keep each series in reading order. Books that aren't in a series come last, by title. They are in the new UI's Library, shelves and Table, and in the classic UI. (#2646)

- **New books can join My Library by themselves.** Each account can turn on "Add every new book automatically" under Library contents; it is off until someone does. Books added to the server from then on join that account's My Library, however they were added, and a book you remove stays removed. An administrator can set it for another account. (#2791)

- **See what happened to each imported file.** The Tasks page now lists recent uploads and files from the ingest folder: whether each one was added, why not, and, for admins, where a copy is. (#2802)

- **Install Calibre-Web NextGen as an app.** Choose Install app in Chrome or Edge, or Add to Home Screen in Safari on an iPhone or iPad. It opens in its own window with its own icon and your server's name. Chrome and Edge need an HTTPS address for this. (#2950)

- **Metadata search in the new interface shows what each source did.** After a search you see how many sources answered, and any that refused or failed stay listed with the reason and what to do about it. Admins can also set the Hardcover, Google Books and ComicVine keys right there, without opening the classic page. (#3023)

- **See what a metadata search logged, without opening the server log.** After a search, admins get a "Search log" with just that search's lines, in both interfaces. The lines carry the same search ID in the server log, so they are easy to find there too. API keys are blanked out. (#3026)

- **Advanced search can cover the whole Global Library.** With My Library on,
  choose whether to search your own library, the Global Library, or only the
  books you don't have yet. Requested by @schoennenbeck. (#3028)

- **Select several books in the Global Library and in advanced search results.**
  Add them all to your library at once, or edit their metadata together, for
  example to give every book tagged "biology" the tag "science". (#3028)

- **Editing several books at once suggests existing names.** Authors, series,
  tags, publishers and languages complete as you type, like on the page for a
  single book. (#3028)

- **Uploads can be tagged with who sent them.** Turn on "Tag uploaded books with
  the uploader's name" in the settings and books uploaded in the browser get the
  tag user/NAME. Books from the ingest folder are left alone. (#3028)

- **Sort authors by their name as written.** An admin setting files Jane Austen under J instead of "Austen, Jane". It applies when a book is added or edited, and that author's other books follow. A sort name you chose yourself stays. (#3062)

- **Ignore sort names in imported files.** With this setting on, new books always use your library's sorting, even if the file has its own sort title or author. (#3062)

- **Set your own Hardcover API key on the new Account page.** It was only in the classic interface. The key is checked with Hardcover when you save it, so a wrong or expired one is refused right away. (#3086)

- **New uploads can get a tag you choose.** Fill in "Tags for uploaded books" in
  the settings, for example "To review", and every new book uploaded in the
  browser gets it. Adding another format to a book you already have leaves its
  tags alone. (#3104)

- **Drop books straight onto the library to upload them.** Files dropped on any page of the new interface start uploading right away, and a small panel shows how the import is going. Pages with their own file picker keep working as before.

- **Keep the logs in a folder of their own.** Set `CWA_LOG_DIR`, for example to a separate Docker mount, and the main log, access log, Convert Library, EPUB Fixer and cover enforcement logs go there instead of `/config`. Useful for config backups and fail2ban. (#3121)

- **Kobo and Amazon results now bring tags.** The categories on a book's store page are offered as tags, as Apple Books' genres already were, in a metadata search and in the automatic lookup for new books. ([#3132](https://github.com/new-usemame/Calibre-Web-NextGen/issues/3132))

- **Books with pictures now suit Xteink and other CrossPoint readers.** When one of these readers downloads an EPUB from the OPDS catalog, it gets grayscale pictures sized for its screen. Picture books download faster, and pictures the reader could not show before, such as WebP or very large ones, now appear. The text, your reading position and the files in your library stay as they are. An admin can turn this off with "Shrink pictures for CrossPoint readers". (#3170)

- **You can hide your rating and review on book pages.** Turn off “Show my rating and review on book pages” in your account. The setting follows you between the New UI and Classic and leaves your saved ratings, reviews, sharing preferences and library rating unchanged. Requested by @iroQuai in #2555.

### Changed

- **The library's toolbar stays in reach while you scroll.** Sort, Select and View settings used to scroll away with the top of the page in the new UI. They now stay under the top bar. On a narrow screen only the row with the sort box stays, so most of the screen is still books. Choosing another order or read filter further down takes you to the start of the new list. (#1486)

- **The book page reads in the same order on every screen.** The description now comes right under the title on a computer too, followed by the tags, your own rating and review, and the details last. On a phone, your rating no longer sits beside the cover, and the Send and Edit buttons show only their icon, so the description is closer to the top. (#1828)

- **The button for adding a book to a shelf no longer takes a row under every book.** On a computer the drag handle now sits on the cover and shows when you point at the book or reach it with the keyboard. On phones and touch screens it is gone, and "Add to shelf" is in each book's ⋯ menu instead, which has it on a computer too. (#2532)

- **Importing into a large library is faster.** Opening the library for each book takes about a quarter less time. If automatic merging is set to overwrite, a new book now opens the library once instead of three times. (#2907)

- **A new email address on your account page has to be confirmed.** We send a code to the new address and keep the old one until you enter the code, so a typo can't lock you out of password resets. Servers without an email server, and admins changing their own address, still save it right away. An admin can also set anyone's address on the user page. Requested by @splitsec2. (#3048)

- **Tags from a metadata search are added to the book's own.** In the new interface they used to replace them. Choose fields offers "Replace existing" when you want that. ([#3132](https://github.com/new-usemame/Calibre-Web-NextGen/issues/3132))

- **The New UI library opens on your books on a phone.** Upload sits beside the title, the sort box and its buttons share one row, and Discover comes after the first rows of books.

### Fixed

- **KOReader now offers the place you reached elsewhere even when Wi-Fi comes back after the book is open.** The plugin asked the server only once. If Wi-Fi was still reconnecting when you woke the device or opened the book, or the first request failed, you had to pull by hand. It now asks again a few times over the next 45 seconds, until the server answers. If you have already started reading by then, it asks before moving you. If it gets no answer, it waits ten minutes before retrying like that again, because each try can pause the screen briefly. (#1114)

- **The classic editor's Hardcover switches now save right away.** A ticked box was only stored once something else on the server happened to be saved, so a restart could lose it. With only highlight sync on it was never stored. The boxes also show with Kobo sync off, because KOReader and the web reader report to Hardcover too. (#1307)

- **A book you already finished shows as finished when it is sent to your Kobo later.** The read mark reached a Kobo only if the book was already there when you finished it. A book marked read first and sent to the Kobo after later syncs arrived as unread. It now arrives marked as finished, when Share my place is on for that Kobo. (#2144)

- **A library inside the ingest folder no longer fills the disk with copies.** When the two folders overlapped, every imported book was picked up again as a new one, over and over, and the library's own files were deleted along the way. Files in the library and in the processed-books backups are now left alone, and the log says which folder overlaps. (#2482)

- **A book you download again in KOReader opens where you left off.** A new copy opened on page 1, and turning a few pages replaced the place saved on the server. Books downloaded from the library, or sent from the website, now start at the saved place, and a copy still on its first page no longer ignores it. Places you reached in a copy already on the device are left alone. (#2501)

- **A book you deleted from KOReader can be sent to it again.** CWNG kept
  saying it was already on the device.

- **"Send to device" no longer offers a Kobo that doesn't run KOReader.**
  Books sent there never arrived, because a Kobo's own software gets its books
  through Kobo sync.

- **Results of actions on selected books now show on the page.** The outcome,
  including which books failed and why, was only read out by screen readers.

- **One book that can't be downloaded no longer stops the rest in KOReader.**
  The CWNG plugin carries on with the next queued book. While no book is open,
  it also collects the whole queue in one go instead of 20 books at a time.

- **Searching for a long title on a phone no longer makes the page slide sideways.** The line that repeats your search now wraps. (#2532)

- **Classic reader: books reopen where you stopped, at any text size.** With a text size other than 100%, a book reopened pages before the saved place and then saved that earlier place. Highlights, contents entries and links into another chapter missed in the same way. They all open on the right page now. (#2607)

- **Classic reader: footnotes and other links work in Safari.** Tapping a footnote number on an iPhone, iPad or Mac did nothing. It now goes to the note, and the note's own link brings you back. (#2607)

- **Sorting a shared shelf you can't edit now only changes your own view.** In the classic UI the shelf's saved order stays as its owner arranged it. (#2646)

- **A file no longer disappears when the library already has that book.** With duplicates set to "ignore", a newer edition was dropped without a word, the log said it had been added, and the existing book got a new "date added". It is now reported as not added, a copy goes to `processed_books/not_added` while import backups are on, and the existing book is left alone. The same file can also be imported again after you change that setting. (#2802)

- **"Ignore" no longer replaces the original format of a book you already have.** With a format selected under "Retained Formats", the turned-away file could overwrite the one in the library. (#2802)

- **A file that cannot be imported is no longer deleted when no copy of it could be saved**, or when its format is not supported. (#2802)

- **Uploads no longer leave `.cwa.json` files behind in the ingest folder.** (#2802)

- **Uploading from the classic interface no longer ends on a page of raw JSON.** When the browser sent the form without the upload window, it showed `{"location": "/tasks"}`. It now goes to the right page and shows any error there. (#3020)

- **A metadata source that is down or refusing requests no longer looks like "no results".** Most sources reported a timeout, a block or a captcha as an empty answer. They now say so in both interfaces, on the edit page and in the cover picker. If a source stops answering partway through a search, the books it already found are kept. (#3025)

- **Douban finds books by titles of more than one word.** It was asked for the words with plus signs between them, which matched nothing. (#3025)

- **The cover picker says when an API key could not be saved.** It used to stay silent. (#3023)

- **A book you add from further up the Global Library list now shows as
  added.** Its card kept offering "Add" until the page was reloaded.

- **Books outside your library can't be dragged to a shelf any more.** The
  handle was there, but a shelf only takes books from your own library.

- **An empty title-sorting rule works for imports too.** Clearing the rule sorted titles as written, but imported books still got "Hobbit, The". (#3062)

- **Very large scanned PDFs no longer block conversion for hours.** A long scan with huge page images kept Calibre at 1% and held up every book behind it. Imports now add such a PDF as it is, and Convert Library skips it. If you convert it yourself, only its text is converted, which takes minutes; a scan without text says so at once. Reported by @budget-coder. (#3070)

- **Kobo results have their cover, full description, release date, ISBN and series again.** Kobo changed its book pages, which left results with a placeholder cover and the shop's one-line blurb. ([#3132](https://github.com/new-usemame/Calibre-Web-NextGen/issues/3132))

- **The first progress sync of a book answers in time for KOReader readers without the CWNG plugin.** On a server with slow book storage KOReader could report a failed sync although the place was saved. The plugin got this in v4.1.84. Thanks @ashishdhillon.

- **A rejected file no longer replaces an earlier one of the same name.** Files that cannot be imported are kept in `processed_books/failed`. A second, different file with the same name overwrote the first copy there; it now gets a number, and the Tasks page shows the name it was saved under. (#3177)

- **A file name without a proper extension gets a clear reason**, such as "The file name has no extension" for `Titlepdf`. The log no longer calls a rejected file "successfully processed". (#3177)

- **KOReader no longer freezes when your server can't be reached.** With the server off or the VPN down, every request of a sync waited for its own timeout, which could hold the screen for half a minute or more at startup and after waking. The CWNG plugin now stops at the first request that gets no answer and waits before trying again: a few seconds at first, up to ten minutes. "Sync now" and other things you tap still try right away. Update the plugin in KOReader to get this. (#3210)

- **On hold and Did not finish now fit on narrow book covers.** The New UI
  shows a pause icon or a book with an X on small cards and shortens long
  labels when space is tight. Reported by @iroQuai.

- **The library’s reading status filters stay on one row on phones.** Swipe or tab across the row to reach all six options, even with long translated labels. Reported by @iroQuai.

- **Importing a newer copy of a book no longer changes the date added of other books.** With duplicates set to overwrite, every book edited since the last import was moved to the top of the newest books and lost its original date.

### Security

- **The bundled Kobo converter (kepubify) is now built with a current Go version and updated libraries.** The old build had known vulnerabilities in code that reads book files. Converted books come out the same.

## [v4.1.84] - 2026-12-13

### Added

- **Let KOReader turn Wi-Fi on to send your place.** Some e-readers, PocketBook among them, switch Wi-Fi off while you read, so your last pages waited on the device until the next start. Choose "Turn on Wi-Fi to send my place" in the CWNG plugin menu and your place is sent when you close a book or turn the e-reader off with a book open, and after the number of pages you set under Advanced. It is off by default. Reported by @uschi1. (#2972)

### Changed

- **Fetch metadata finds the right book more often.** It used to search for the title alone, so "The Crusades" could bring up everyone's book but yours. It now looks up the book's ISBN first on Open Library, Google Books, Apple Books, Amazon, Hardcover, Douban, Databáze knih and the German National Library, then searches for the title with the author, and falls back to the title alone. A result for your exact edition is listed first. Change the search text and only what you type is searched, as before. Requested by @Rol3333. (#3024)

- **Open Library results describe one edition.** The publisher, ISBN and language could come from any edition or translation of the book; they now come from the one that matches your search. (#3024)

- **Book lists start with your books, not with export buttons.** On author, series, publisher, tag, favorites, archived and shelf pages, Export is now one button at the end of the toolbar. Empty lists don't show it.

- **The closed side menu shows each shelf by its initials**, such as "TR" for "To read this winter". It used to show a cut-off name.

- **Create shelf, Shelf settings and the smart shelf form now share one layout**, with the same back link. The shelf lists line up with the rest of the library.

### Fixed

- **Turning the e-reader off with a book open no longer loses that book's last pages when other books are waiting to be sent.** The KOReader plugin sent one book before KOReader quit, and it could be any of them. The open book now goes first. (#2972)

- **The Kindle EPUB Fixer no longer breaks chapters in older EPUBs.** In EPUB 2 books whose chapters are `.html` or `.htm` files, it could add a tag that EPUB 2 doesn't allow, or put one in front of the whole chapter so that it no longer opened. Running the fixer again repairs the chapters it broke that way. Thanks to @kthistlewood for the report, @nfvelten for proposing a fix and @ivanpuhachov for showing the effect on an Xteink X4. (#3018)

- **ISBN-10 values are now detected alongside ISBN-13 when scanning a book's stored files.** The scan requires an explicit `ISBN` / `ISBN-10` label for the 10-digit form (an unlabelled 10-digit number passes the checksum about one time in eleven), validates both checksums, and reports the form as `isbn10` or `isbn13` so the editor can show which one was found. Both forms of the same book are kept as separate suggestions (#3092).

- **ISBN extraction now works on Windows servers.** The parser runs in a suspended child assigned to a Job Object that bounds committed memory, user-mode CPU time and child processes and kills the tree when the job closes. macOS and other platforms still fail closed with the existing "platform" message (#3092).

- **Uploading books works on Windows servers.** The upload check couldn't find the file-type library it ships with, so it refused every file. With Git for Windows on the PATH, the app could hang at startup instead (#3111).

- **Series index arrows now move by one in both book editors.** You can still type and save a fractional index such as 2.5.

- **KOReader no longer shows "Something went wrong when syncing progress" for a place that was saved.** The first sync of a book after a restart read its files before answering, and on a small server or a network drive that took longer than KOReader waits. The answer now comes within about a second, and a Kobo still gets the exact page at its next sync. Reported by @daBigR--. (#3139)

- **A second Start no longer breaks the run in progress.** Convert Library, EPUB Fixer and Cover & Metadata Enforcement each run once at a time. A second Start, or a scheduled run that fires during one, is refused with a message, and the running job keeps its log and can still be cancelled.

- **Scheduled Convert Library and EPUB Fixer runs start again.** They now start, follow and cancel the job directly instead of calling an admin page over HTTP, and cancelling a scheduled task stops only the run that task started.

- **Schedule buttons work from any browser.** They posted to an endpoint that only accepts calls from the server itself.

- **Restarting from the Admin page no longer loses track of a running Convert Library, EPUB Fixer or Cover & Metadata Enforcement.** The job kept running, but its page could not cancel it, and Start wiped its log. It is now picked up again after the restart. If the job did stop, its log says so.

- **Table view on a phone shows several books at once.** A long tag list, off to the side where you couldn't see it, made each row up to a third of a screen tall.

- **Hot and Discover no longer show a sort box that did nothing.**

- **A book, shelf or column that no longer exists says so right away.** The page used to show a spinner for about seven seconds first.

- **Small fixes across the app:** "1 book" instead of "1 books", long titles on text covers are no longer cut off at the edge, checkboxes follow your theme's color, and a page your account can't open gives one clear message.

### Security

- **Convert Library and EPUB Fixer start, stop and schedule only from their own pages.** An old bookmarked link opens the tool's page instead.

- **Metadata search results are displayed more strictly in the book editors.** We recommend updating.

## [v4.1.83] - 2026-12-13

### Added

- **Optional: keep large libraries responsive while someone searches.** Set the environment variable `CWNG_EXPERIMENTAL_SEARCH_WORKER=1` and restart, and a broad search no longer holds up other people's requests. It is experimental and off by default, and it needs Linux with the library on a local disk. Reported by @kanjieater. (#2971)

- **Send a book straight to a Kindle plugged into your computer, and see what is on it.** A "Send to device" button on the book page copies the book into the Kindle's documents folder over USB, converting it to AZW3 first when the book only exists as EPUB; once it is there the button reads "Already on device". A connected Kindle appears under Library in the sidebar with its books on its own device page at `/device/<id>` (several Kindles can be connected at once), and an Eject button releases it before you unplug. The browser talks to the Kindle itself over WebUSB, so this works even when the server runs elsewhere. It needs Chrome or Edge on an `https://` or `localhost` address; on Windows the Kindle needs a WinUSB driver. An administrator can enable experimental Kindle USB in Library settings. It starts off. Thanks to @VoyTechnology (#2599).

### Fixed

- **Libby opens on Kobos that sync with CWNG.** Opening the Libby section on a Kobo with linked library cards showed "Network Error", because CWNG did not pass those requests on to Kobo. It now does when "Proxy unknown requests to Kobo Store" is on. Reported by @Duckbilled, with help from @sgreadly. (#2962)

- **Editing an author's name keeps other books readable.** A shared author
  spelling still updates the catalog, while other books keep their existing
  files and folders. Reported by @kanjieater.

- **Moving a book's folder after an edit is safer.** An author or title made
  only of dots and spaces can no longer point a book's folder outside the
  library, and removing an emptied author folder never deletes a book that
  was added to it at the same moment.

- **KOReader progress shows in the web library with `NETWORK_SHARE_MODE` or `DESKTOP_COMPAT_MODE` on.** Devices could sync with each other while the library page stayed at an old percentage, because CWNG never created the table that matches a KOReader file to its book in those modes. It is now created at startup when KOReader sync is on, and existing books are scanned in the background. Reported by @daBigR--. (#3125)

- **A book move that fails partway no longer strands the book.** If a file
  can't be moved during an edit, the whole book stays where it was. If the
  edit can't be saved after the files moved, the files move back, so the book
  still opens from where the library says it is. On Google Drive, a file that
  can't be found keeps its old name in the library.

- **KOReader’s Sync now keeps the newer reading position from your Kobo (#324).** If you read on a Kobo while a book stayed open in KOReader, Sync now could send KOReader’s old page as if you had just read it and move the Kobo back. The plugin now sends the time you actually reached a page, also when you scroll. Sync now always fetches the newest position, opening a book no longer replaces reading that has not been sent yet, and Push tells you when another device’s newer place was kept instead.

- **A failed edit no longer leaves a book half changed.** In the classic editor, an error after the book's files had moved could make the book unreadable; the files now go back. In the new UI, a title or author edit that reported an error was saved anyway; it no longer is.

- **Moving a book keeps a different file already in the new folder.** A file left there by an interrupted move was overwritten. It now stays beside the book with "(kept)" in its name.

- **"Reconnect Calibre Database" no longer undoes a sync.** If another program was still reading the old library, reconnecting could put it back over the copy a sync tool had just delivered. CWNG now says the library is in use and waits. Books converted in the background can't overwrite a later sync either.

- **Your KOReader position reaches a Kobo even if CWNG had no KEPUB when you synced.** CWNG used to drop the exact paragraph when the library only had an EPUB at that moment. It now converts the position once the KEPUB exists. This works with the CWNG plugin and with KOReader's built-in sync. Positions saved before this release may need one more sync from KOReader. Thanks to @wolffshots. (#3064)

- **New Kobo downloads can now open at your KOReader position after one sync.** The position used to reach the Kobo one sync after the download, so a book opened right away started on page one. CWNG now sends the position with the book, and makes the KEPUB during the sync if the library only has an EPUB. If the book is still converting, your position follows on the next sync.

- **A new library can be used when `NETWORK_SHARE_MODE` is on from the first start.** CWNG created `metadata.db` as root and left it that way, so every import failed with "attempt to write a readonly database". The new file now belongs to the app's user. Libraries you already have are not changed.

- **Google Scholar searches can no longer damage a database.** When two
  metadata or cover searches overlapped and one of them retried, Google
  Scholar's connection data could be written over a file the server had just
  opened. The usual sign was "file is not a database" and error 500 on book
  pages. Each search now uses its own connection. If your server already shows
  that error for `cwa.db`, stop it and restore that file from a backup, or
  delete the file to start again with default CWNG settings.

- **A library replaced by a sync tool is no longer overwritten with old data.**
  When Syncthing, rsync or a NAS sync app put a new `metadata.db` in place
  while the server was running, the server's leftover write-ahead log could
  replay older pages over the new library. The server now empties that log into
  its own copy after each edit, and before it reconnects, restarts or stops. If
  another program is still reading the old library, it switches to the new one
  as soon as that program is done.

### Security

- **The bundled Calibre is now 9.20.0, up from 9.11.0.** Calibre has since fixed
  several security bugs that a specially made book file could trigger when it is
  imported or converted, including one that could run code and one that could
  write files outside the library. Anyone using the optional Calibre Content
  Server also gets several fixes there. If you import books from places you don't
  fully trust, update soon. The first import or edit after updating moves your
  library to Calibre's newer format; Calibre 9.11 can still open it. Thanks to
  @misty-cell for the report and the list of advisories. (#3101)

## [v4.1.82] - 2026-12-12

### Fixed

- **A newer Kobo bookmark survives a KOReader sync that is still processing.** CWNG converts shared KOReader positions before saving and preserves a newer Kobo bookmark that arrives during conversion.

- **European Portuguese shelf messages now identify the action that failed.** Catalog links and duplicate cleanup also use clearer wording.

## [v4.1.81] - 2026-12-11

### Changed

- **Flat custom text columns with one value use a one-line field in the Classic editor, matching the New UI.** Multi-value and hierarchical columns keep the multiline editor, and flat values such as a Dewey or LCC number stay atomic.

### Fixed

- **Signing out no longer starts a new OAuth sign-in immediately.** This fixes the sign-out loop when automatic forwarding is on and there is one provider.

- **Classic now reuses the category you pick.** Selecting an existing Genre or other custom category with Windows line endings no longer creates a duplicate.

- **Hierarchical custom-column values are readable in book details.** Each assigned value gets its own row in book details in both interfaces. Classic puts the rows in a full-width section. For browsable columns, each level links to its path. Flat columns keep their atomic values, so a Dewey number such as `778.3` is not split into invented levels.

- **Custom-column fields are easier to edit.** Fields for multiple values and hierarchies wrap in both editors. The New UI gives each custom column its own row and displays comma-separated choices on separate lines. Flat values such as a Dewey number stay atomic, and the existing value picker now works with the multiline display.

## [v4.1.80] - 2026-12-09

### Added

- **Open Classic from the new interface.** Choose **Switch to Classic** in the Help menu to open the Classic library. Use **Back to New UI** in Classic to switch back. (#3112)

### Changed

- **Updated Hungarian translations.** More Kobo setup, shelf filter, and download pack messages are available in Hungarian. Thanks to @droM4X. (#3118)

- **Updated European Portuguese translations.** More messages for shelf filters, KEPUB repair and library maintenance are available in Portuguese. Thanks to @SLLIM20. (#3119)

## [v4.1.79] - 2026-12-08

### Added

- **The user can now select the format to read:** In the book details page, the user can now select which format to use when selecting "Read Now". (#3072)

### Changed

- **Updated Hungarian translations.** This includes library management, device setup and annotation import. Thanks to @droM4X for the catalog update.

- **Discover starts with the next unread book in a series.** It picks the earliest unread volume you can see in your selected source, even when earlier volumes are missing.

- **calibrewebnextgen.com is now a proper home page.** It explains what this
  build is, how it relates to Calibre-Web and CWA, and who it is for, shows the
  compose file to get started, and links straight into the documentation.

- **Faster checks on pull requests.** The browser suite runs on frontend and
  concurrency-related pull requests, release tags and on demand, with one retry.
  The test lane audit runs outside pull requests.

### Fixed

- **Library stays in the Classic interface when opened from its sidebar.** The link opens the Classic book listing. (#3029)

## [v4.1.78] - 2026-12-07

### Added

- **Find books by how many regular shelves they're on.** In the new interface, open Advanced search and choose Exactly, At least, or At most under Regular shelf count. Exactly 0 finds books on none of the regular shelves you can see. Suggested by @JohanSF.

### Fixed

- **Cover downloads can be saved on Windows.** Cover writes preserve the downloaded bytes and skip the permissions call when Python does not provide it. (#3040)

### Security

- **KOReader keeps sign-ins tied to their server.** Addresses entered without a scheme use HTTPS. Changing the server requires signing in again, and queued reading stays with its original account.

## [v4.1.77] - 2026-12-04

### Added

- **Support pack attachment responses can signal that a download started.** The server returns a short-lived `cwng_pack_token` cookie for a successful GET with a valid download token. The response scopes the cookie to the app’s mount path (#2728).

- **The support pack now shows the reading devices and send-to-eReader path.** `state/devices.json` lists each device by kind, model, platform, firmware, last seen, Share my place and pending-sync counts (devices are short hashes such as `dev_1a2b3c4d`, accounts are `u1`, `u2`), `state/koreader.json` reports KOReader sync counts and the last sync per device, and `state/email.json` reports the SMTP shape (port, encryption, size limit, never the host), how many accounts have an eReader email, and send outcomes since start. No names, addresses, tokens, serials, document hashes or reading positions (#2728).

- **The support pack now has a `tracebacks.txt` digest.** In a long log the tracebacks are a handful of lines among thousands, so the digest lifts them out: one entry per place an exception was raised, with how often and when it was seen and a bounded sample of the most recent traceback, most recently seen first. It is built from the same scrubbed text as the logs, so it holds nothing they do not, and it says so plainly when there are no tracebacks (#2728).

- **The CWNG sync plugin for KOReader now has Slovak and Czech menus.**
  Translations contributed by @misko903.

- **Administrators can download the support pack from the Help menu.** In the new UI, the `?` menu beside the account menu now has a "Get Support Pack" item that saves the sanitised pack straight away. It appears for administrators only, as the pack is admin-only on the server (#2728).

- **Kobo annotation GETs are now traced at DEBUG (#3035).** When an authenticated request finds the book in the live library, CWNG logs that it arrived. When CWNG chooses a response, it logs the HTTP status and whether it tried Kobo Reading Services. The `sticky` field records whether CWNG previously established authority over the annotation set.

- **Put recently added shelf books first in OPDS.** Add `?sort=new` to a regular shelf’s feed URL so KOReader’s incremental sync can pick up new additions. The default feed keeps the shelf’s manual order. Reported by @TheRealBomber. (#2782)

- **Open the web reader directly from a book cover in the new UI (#757).**
  The Read now button appears on hover or keyboard focus. On touch devices,
  Read now is available from the cover's actions menu.

- **Copy a book's UUID from its details in the new UI (#2150).** The action
  appears alongside the identifiers when the book has a UUID.

- **The new UI's Series grid shows cover art (#1765).** Each series uses the
  first book with a cover in the reader's visible library, in series order.

### Changed

- **Support pack and debug pack downloads now carry a date and time in their file name.** For example `20261120-021637Z-Calibre-Web-NextGen-support-pack.zip`, stamped in UTC with the time first so a folder sorts by date, so several packs from the same instance can be told apart in a Downloads folder or an issue (#2728).

- **The sanitised support pack no longer carries routine scheduler lines.** APScheduler's per-run "Running job" and "executed successfully" lines (a job every 5 seconds is 17,280 pairs a day) made up almost all of an older log, so they are now counted in a note at the top of each log file instead, and the size cap is spent on lines worth reading. Building the pack from a log that was 97% those lines went from 8.6 seconds to 0.3. Failures, warnings and missed runs are kept, and the private debug pack retains routine lines within its last 40 MiB per log (#2728).

- **The Kobo sync FAQ covers TLS compatibility.** The troubleshooting steps include checking the minimum TLS version when an older Kobo cannot connect. Contributed by @mmvanheusden.

### Fixed

- **An Amazon search refusal no longer prints a traceback in the debug log (#3038).** When Amazon or Amazon.co.jp answers with an error such as 503, the cover editor and metadata search still show the source as blocked. The cover picker, metadata search, and per-provider preview log one warning with the HTTP status and leave the search URL out of it.

- **A metadata or cover source refusing a search no longer prints a traceback in the log (#3036).** When a source such as bol.com answers 403, the cover editor and metadata search still show it as blocked, but the log now carries only the one-line warning instead of a full gevent traceback.

- **Filled 350 missing Slovak translations.** More screens and messages are available in Slovak.

- **Downloading a support pack no longer freezes the app, and repeated clicks no longer pile up.** The pack was built on the request thread, which on a Raspberry Pi is seconds of work during which no other request is served, and each extra click queued another full build: fifteen clicks meant a reverse-proxy 504 and an app that stayed frozen until restarted. The build now runs off the request thread, and a second request while one is building is answered at once with "already being prepared" (HTTP 429 with `Retry-After`) instead of queueing (#2728).

- **The support pack's download-started cookie is only sent when a download really starts, and stays within the app's own path.** It used to be set on any request that carried a token, including a `HEAD` request (which downloads nothing), and always for the whole site. It is now set only on a `GET` that returns the attachment, and is scoped to the app's mount path, so two instances on one host under different paths no longer share it (#2728).

- **A log rotating while the support pack builds no longer fails the download, and the size cap holds on what is written.** A log that rotated away between the directory listing and the read used to abort the whole pack; it is now skipped and the manifest records each log as included, missing or unreadable. Logs are read from the tail at the file handle instead of whole, the 10 MiB cap now applies to the final bytes after scrubbing and the omission note (scrubbing can lengthen lines), and the traceback digest is built from the same bytes that go into the archive. The sanitized pack skips unframed text at the start of an oversized log tail before it applies the final size cap (#2728).

- **The support pack no longer reports "0" for data it could not read.** A locked or unreadable table used to come out as "0 devices" or "0 pending", so a pack could look healthy having read nothing. Those values are now null with an `unavailable` note giving the reason (database locked, table missing, column missing), the manifest marks the section as not ok, and the device list trims itself to the section size cap while keeping its summary instead of being replaced by a truncation marker (#2728).

- **Ingest keeps reusable label folders.** Folders that supply tags or custom-column values stay in place after their imported book files are removed. (#2718)

- **Routine scheduled-job lines are now labelled DEBUG instead of INFO (#3043).** The "Running job" and "executed successfully" lines only appear when the log level is DEBUG, but they were printed with an INFO label, so filtering the log by level got them wrong. Missed and failed runs keep their WARNING and ERROR labels.

- **The web EPUB reader is easier to use on phones (#3047).** Swipe or tap a page edge to turn pages, and tap the middle to show or hide the toolbar without moving your place. The text uses more of the screen, and you can long-press and drag to highlight or copy a passage.

- **KOReader no longer keeps syncing after your reader sleeps or Wi-Fi drops.** With auto-sync on, CWNGsync tries to send the open book's position and read status while it still has a connection. Highlights and other books now wait for the next connection, instead of running after Wi-Fi is gone and stalling the reader on network timeouts. After wake, the sleep-screen check runs in the background and reuses a recent capability report instead of repeating the full handshake. Reported by @aakashsethi20.

- **The container starts when `CWA_PROCESSED_BOOKS_DIR` is on an NFS share with root squash.** Network share mode creates the backup folders as the app user when it has access, instead of stopping with "could not prepare required runtime directories". Reported by @sgreadly.

- **The classic Admin page now says when a support pack is being prepared, and the Get Support Pack button matches the others.** Clicking Get Support Pack or Download Debug Package showed nothing while the pack built, so people clicked again. The page now shows "Preparing the pack…", locks both buttons until the download starts, then confirms it, and explains if the server is busy or the build fails. The Get Support Pack button was also styled differently from the rest of its row (black until hovered in the caliBlur theme) and now matches (#2728).

- **The Admin page and the Help menu clear the support pack's download-started cookie where the server sets it.** The server now scopes that cookie to the app's mount path instead of the whole site, so when Calibre-Web-NextGen is served under a sub-path (for example `/calibre`) both pages remove it with the same path. Without this the browser would keep a stale cookie for its short lifetime (#2728).

- **The new UI’s Help menu has "Get Support Pack".** While the pack builds, the menu stays open, shows a spinner and "Preparing the pack…", ignores further clicks until the download starts, then confirms it, and explains if the server is busy, the build fails, or it takes too long. The messages are translated (French and Dutch included) and shared with the classic Admin page (#2728).

- **Generic OAuth can grant new accounts access to browse the Global Library (#3073).** Enable **Browse global library** in Generic OAuth default permissions. For an environment-managed provider, add `browse_global` to `GENERIC_OAUTH_DEFAULT_ROLE` and restart. Existing accounts keep their current permissions.

- **Kobo pairing in the new UI explains how to enable disabled Kobo sync (#1040).**
  Administrators get a direct link to the setting in Basic settings, and other
  readers are told to contact an administrator.

- **Custom CSS from Admin → Display applies to the new UI (#2263).** Target the
  layout with `.cwng-app-shell`, `.cwng-app-body`, `.cwng-app-content`, and
  `.cwng-app-top-bar`.

- **Corrected the instructions for switching back to Calibre-Web-Automated.** Back up the CWA volumes before switching so you can restore the original database and library if you return. (#3065)

## [v4.1.76] - 2026-11-28

### Added

- **Force Full Sync now warns that a large Kobo library can take many syncs to catch up.** Both interfaces explain that forcing another full sync during catch-up starts it over. The Kobo sync log also shows `candidates_ahead` for each newly built page. It counts the books selected for the current catch-up, including the current page, books the Kobo already holds and books CWNG needs to check again. Switching between Global Library and My Library can change which books are in scope. (#3003)

### Fixed

- **Kobo highlights inside or ending in a table are now drawn in the web reader (#3045).** Selecting one in the annotations list also jumps to the highlighted passage instead of the start of the chapter. Reported by @sgreadly.

- **Sanitized support packs hide private settings and older KOReader progress payloads.** SMTP identifiers and configured paths are redacted. New KOReader debug logs record the progress route without printing the request or response body. Both pack types collect only configured logs and their rotations.\n

## [v4.1.75] - 2026-11-27

### Fixed

- **More of the app is available in European Portuguese and Simplified Chinese.** European Portuguese covers more of Hardcover review, shelves and annotations. Simplified Chinese covers more of cover recovery and custom-value controls. Thanks to @SLLIM20 in #3034 and @systemannounce in #3042.


- **Opening several books in KOReader no longer scans the device library each time.** Automatic delivery checks share a five-minute interval across the reader and file browser. Manual collection stays immediate, and the server processes large inventory reports in batches.

- **Metadata sources now distinguish empty searches from service failures (#3025).** Google Books, Open Library and Deutsche Nationalbibliothek report failures through the existing source status messages. Reported by @Rol3333.

- **Routine cover thumbnail jobs no longer crowd the INFO log (#3027).** Single-book jobs log their start and successful finish at DEBUG. Batch summaries and cover failures remain visible at the default log level. Reported by @Rol3333.

- **Kobo downloads can restore your shared reading position after on-demand KEPUB conversion.** A completed download now records the converted file so the next sync can send the matching bookmark.

- **Kobo Store calls CWNG has no route for now reach the Kobo Store instead of getting a 404.** With the Kobo Store proxy on, a `/v1/` or `/v2/` store call CWNG doesn't recognise, such as one Kobo adds in a firmware update, is passed to the store and the store's answer comes back. With the proxy off it gets the same empty answer as other store calls. This is one part of the Libby "Network Error" in #2962; the OverDrive calls Libby makes are tracked there separately.

- **Ingest and library conversion avoid redundant ownership writes on large libraries.** Only entries with a different owner or group are handed to chown. Adapted from [CWA #1521](https://github.com/crocodilestick/Calibre-Web-Automated/pull/1521) by @manut999.

- **Deleting books or removing commonly used metadata can finish faster on large libraries.** A lookup for a remaining link replaces loading every book attached to that tag, author, language, series, or publisher. Backported from [CWA #1665](https://github.com/crocodilestick/Calibre-Web-Automated/pull/1665) by @manut999.

- **Deleting a book preserves shared custom-column values on other books.** Single-value text and enumeration entries remain available until their last book is removed. Backported from [CWA #1669](https://github.com/crocodilestick/Calibre-Web-Automated/pull/1669) by @wheezer256.

## [v4.1.74] - 2026-11-23

### Added

- **Sort a shelf by series order in the new UI.** Choose Series order or Series order (reverse) to display books by their series number.

### Fixed

- **Fetched publication dates can now be selected in the new metadata editor.** Choose **Published** to apply a date or year supplied by a metadata provider, then save it with the book.

- **Filled 289 missing German translations.** Thanks to @koddistortion.

- **Background tasks keep running after a queued task is cancelled.** Task history cleanup handles cancelled tasks that never started and have no completion time. Backported from [CWA #1584](https://github.com/crocodilestick/Calibre-Web-Automated/pull/1584) by @meska.

## [v4.1.73] - 2026-11-22

### Fixed

- **Kobo sync could fail after a token refresh with the store proxy turned off.** Calibre-Web-NextGen now answers the device's UserStorage metadata read locally, so Kobo can't reject it with a 401. Thanks to @JohanSF for testing the response on a Kobo Libra Colour. ([#2958](https://github.com/new-usemame/Calibre-Web-NextGen/issues/2958))

- **KOReader sync can now identify a possible damaged checksum index when a book lookup fails.** When an indexed lookup misses a row that a table scan can find, the log names the affected book and suggests running `PRAGMA integrity_check` on a consistent copy of the library database. Thanks to @sgreadly and @FormelLMS (#2960).

- **Kobos on a nondefault port can renew their token with "Proxy unknown requests to Kobo Store" off.** The OAuth URLs (`oauth_host` and the OpenID discovery document) were built from the request's `Host`, so a direct HTTP client that sends no port in `Host` was sent to port 80 for OAuth while its sync URLs used the external port. When port 80 was a reverse proxy it answered 404, and the device gave up with "sync failed" whenever it needed a new token. They now use the external port like the rest (#2975).

- **Your Library** starts with the newest books when you switch back from Recent, even after loading more rows in both views. [#3012](https://github.com/new-usemame/Calibre-Web-NextGen/issues/3012)

## [v4.1.72] - 2026-11-20

### Added

- **Restore covers that exist on disk but never show.** A new admin page, "Restore missing covers", in both the classic and the new interface, finds books with a `cover.jpg` in their folder that the library marks as having no cover, lists them, and restores the cover for the books you select. A select-all control handles large lists. Nothing changes until you confirm, and covers you removed on purpose stay removed unless you select them. Works with split libraries; not available for Google Drive libraries. Reported and contributed by @sgreadly (#2678, #2695).

- **Sort the Read list by when you finished a book.** With the Read filter on, the sort menu now offers "Date read, newest first" and "Date read, oldest first", so a book you finished today appears at the top even if it was added to the library long ago. Books finished before the date was recorded use their last-changed date, preserved at upgrade. On the Read list, "Newest" and "Oldest" are now labelled "Added, newest first" and "Added, oldest first" (#2800, thanks @sgreadly).

- **Edit custom column values in both interfaces.** Rename, merge, delete, move, create and reorder tag-like custom column values in the Classic interface and the New UI. Renaming or moving a branch carries its books and sub-values; merges require confirmation, and deleting a value keeps its books. Curated sibling order survives renames, including implicit parent categories. Enumeration columns keep Calibre's allowed values. Thanks to @Rol3333. (#2600)

- **Choose how a custom column is displayed.** UI Configuration now offers Automatic, Always a hierarchy and Never a hierarchy for each browsable column. Automatic follows Calibre's hierarchy preference, with value-based detection for older libraries. The explicit modes apply consistently to the sidebar, book details, Classic, New UI and OPDS. Thanks to @Rol3333. (#2600)

- **Custom column values can be chosen from a list while editing a book.** Editing
  a text custom column — a genre, a Dewey or LCC number — meant typing the value
  from memory, and a dotted hierarchy meant reproducing its exact spelling or
  quietly creating a new, near-duplicate one. Supported text custom columns have a
  list button beside its field that opens a searchable checklist of the values
  already in the library, and applying it fills the field for you. The list is
  shaped to match how the column is stored and browsed: a hierarchical column
  such as `Genre` is drawn as an indented tree where nesting is dot depth, while
  a flat column is drawn as a plain list, so `778.3` stays one entry rather than
  a `778` with a `3` underneath it. Values already on the book arrive ticked, you
  can add a new dotted value from the same dialog, and typing by hand still works
  exactly as before. Single-value columns allow one choice, filtering keeps your
  selections, and existing spelling is preserved when you apply it. Choices
  respect your access to books, independently of personal browse visibility.
  Available in both the new and the classic interface. Thanks @Rol3333 (#2434).

- **Automatic metadata fetch retries Databáze knih by ISBN.** When a book's
  title does not find it — for example a Czech title stored without
  diacritics — and the book has an ISBN, the fetch searches again by that
  ISBN when Databáze knih is in the automatic provider order. The result
  must still match the book before anything is applied. Contributed by @misko903.

- **Czech and Slovak books can pull metadata from Databáze knih.** A new
  `Databáze knih` (databazeknih.cz) source appears in metadata search and in
  the provider list. It finds editions by ISBN or title, prefers the Slovak or
  Czech edition that matches the query, and fills in the full description,
  series and index, year, publisher, language, genres and tags, rating, cover,
  ISBN, original title, translator and page count. Turn it on in manual
  metadata search or check it in the automatic provider order in NextGen
  settings. Contributed by @misko903.

- **Admins can browse books without a Hardcover ID by review status, allow
  rejected books to be tried again, and re-run matching over pending reviews.**
  The list is paginated and translated into French and Dutch. Thanks @lguerard (#2503).

- **New opt-in setting for each Kobo: align its percentage with CrossPoint.** A Kobo reports only whole percents, measured on its own copy of the book. On the Devices page, each Kobo now has **Align this Kobo's percentage with CrossPoint**. With it on, and the Kobo holding the library's current KEPUB, the server works out the percentage CrossPoint would show at the Kobo's place and shares that instead, so the readers agree and a move within one percent still reaches the other devices. Hardcover gets the same percentage, so the page it shows changes, and the book page shows it while that Kobo's report is the latest place. The Kobo itself keeps the value it reported. The setting is off by default, and with it off nothing changes. Credit: @wolffshots (#2887).

- **Clean up tags across the library from one page.** Admin > Metadata clean-up keeps a map of tag rules: rename a tag, split it into several, or drop it, matched regardless of case and accents. The page lists every book the rules would change, old tags next to new, and changes nothing until you apply. Each book is reported as changed, skipped (left out, or edited since the preview) or failed, the book files are updated when metadata enforcement is on, and an applied run can be undone from History. The map exports to JSON and imports back, so a cleanup can be shared or run again (Discussion #2481, #2438; thanks @splitsec2).

- **Wikidata as an opt-in metadata source, mainly for series and series order.** It needs no key and returns a book's title, authors, first publication date, series and position, including positions like 24.5, from Wikidata's catalogue of works. Turn on Wikidata in manual metadata search, or enable it in the metadata provider settings and save it in the automatic provider order. Only then can it supply missing series metadata; existing installations do not contact this new service by default. Contributed by @splitsec2.

### Changed

- **CI: the E2E browser install step gets 20 minutes, not 10.** When the Ubuntu package mirror is slow, installing the browsers' system packages takes 4 to 14 minutes. On 2026-11-19, 7 of 25 E2E runs failed at the old 10-minute limit while packages were still downloading.

- **Hardcover auto-fetch uses ISBNs, alternative titles, subtitles and accents
  to find translated and subtitled books, and breaks equal scores by popularity.**
  Invalid ISBNs and conflicting subtitles cannot bypass those comparisons.
  Thanks @lguerard (#2503).

### Fixed

- **The new UI's email settings now show whether mail is configured, can switch from Gmail OAuth to standard SMTP, and can send a test email.** A server left on the Gmail (OAuth) type with no token ignored every SMTP field saved in the new UI, so mail stayed off and "Send to e-reader" silently never appeared. The form now shows whether mail is configured, offers "Use standard SMTP instead" when Gmail OAuth is selected, and has a "Save and send test email" button that queues a test to your own address, like the classic page. A working Gmail OAuth setup is not switched unless you choose it; unsupported mail server types are rejected before saving. Thanks @sgreadly (#2771, #2772).

- **Kobo's reading-changes check stops returning unauthorized when "Proxy unknown requests to Kobo Store" is off.** With the proxy off, the device's token is one CWNG issued, and Kobo rejected every forwarded `checkforchanges` call with 401. CWNG now answers that call itself with the "nothing changed" reply that is measured safe for on-device highlights. Reported by @fabdrol, reproduced by @sgreadly.

- **"Keep the oldest copy" no longer keeps the same book as "Keep the newest copy" when two copies were added at the same moment.** Books imported in one batch can share a timestamp; the book added first now counts as the oldest and the one added last as the newest. Follow-up to #2752, thanks @sgreadly.

- **Reading progress can reach Hardcover when a matched book has no edition
  selected.** Sync chooses an edition with pages, preferring the book's own
  identifier, Hardcover's defaults, then popular e-books. Works with more
  than 100 editions. Thanks @lguerard (#2503).

- **Tests check the French Discover subtitle the page actually shows.** The new-UI catalog test now asserts "A few random picks from your Discover source", so main stays green after the translation catalog dropped the old wording.

- **A Kobo with "Align this Kobo's percentage with CrossPoint" on no longer shares a percentage far from its own.** If CrossPoint's percentage at the Kobo's reading place is more than 5 points from the Kobo's own, the Kobo's own value is shared with KOReader, CrossPoint and Hardcover instead, so a wrong match can no longer hold other readers ahead. Follow-up to #2887.

## [v4.1.71] - 2026-11-19

### Added

- **The new UI's Send to e-reader panel now has a tickbox for each saved address.** With several e-reader addresses saved, they arrived as one comma-separated string in the Recipient(s) field, so sending to just one meant deleting the rest by hand every time. Each saved address now gets its own tickbox, all ticked to start so the default is unchanged, and the free-text field stays for one-off recipients. With a single saved address the panel looks as before. Unticking every box disables Send rather than falling back to all saved addresses. Thanks to @sgreadly (#1763, #2770).

- **Retained originals can live on another disk.** Set `CWA_PROCESSED_BOOKS_DIR` to move the `processed_books` tree (imported and converted originals, EPUB fixer originals, failed imports and duplicate resolutions) out of the config dir. Unset, it stays at `processed_books` in the config dir as before. Requested in #1883; contributed by @BeatLink (#2403).

- **Password fields can be revealed, and the password rules are shown up front.** Password and credential fields in the classic account and admin forms and the new interface now have a show/hide button. The new-user, profile and change-password forms list the configured requirements (length, number, upper/lowercase, special character) before you type instead of only after a rejected save. Thanks to @sgreadly and @misko903 (#2632, #2635).

- **An administrator can start a user's My Library empty.** Switching an account to My Library used to fill it with every book it could see, so a new user who was meant to curate their own shelf began with the whole archive and no way to clear it in one step. The user's Library contents section now has a "Start My Library empty" option, shown in both the new and the classic admin pages (and as `start_empty` on the admin user API), that gives the account an empty library to add to from the global library. It is only offered when My Library is first enabled, and is refused for an account without the global-browse role (it could not add anything), an account with an existing selection (including an interrupted first setup), and an account that already syncs books to a Kobo (an empty set would remove them from the device). Part of #2352. Thanks to @sgreadly (#2660).

- **NixOS can run NextGen without Docker.** The repository is now a Nix flake with a package and a NixOS module (`services.calibre-web-nextgen`) that runs the web app, the ingest watcher and the other background services as systemd units, creating `app.db` and an empty library on first start like the container does. The NixOS channel is community-maintained. See the README's NixOS section. Contributed by @BeatLink (#2404, #2411).

- **CrossPoint's Sync Clippings works with CWNG.** An Xteink or other CrossPoint reader with Sync Clippings on asked for `/kosync/api/v1/clippings/...`, got an error, and stopped the whole Sync Progress. CWNG now speaks that API: each clipping is kept as a highlight on the book, placed where the reader made it (a short phrase that repeats in the book too), shown in the web reader with the reader's name, and given back to the same reader after it deletes and downloads the book again. Like Kobo highlights since v4.1.48, a clipping goes back only to the reader that made it. Keep the `X-CWNG-Device-ID` custom header on the reader so CWNG can tell your readers apart. CWNG checks the HTTP Basic login on these requests, as on every KOSync route, and CrossPoint 2.0.0 sends no Basic login on clipping requests, so it needs a CrossPoint build that does. Credit: @wolffshots (#2822).

- **New UI: the Duplicates page can now resolve duplicates automatically, like the classic view.** Admins get a "Resolve automatically" panel: pick a strategy (newest, oldest, merge formats, best format, most complete metadata or largest files), preview exactly which books would be kept and deleted (with each book's publisher and year, so different editions stand out from true copies), then confirm. Nothing is deleted until you confirm, and a changed plan requires a fresh preview. French and Dutch translations are included. Reported anonymously in #1902. Thanks to @sgreadly (#2752).

- **The support pack now includes a manifest and the system state maintainers usually have to ask for.** `manifest.json` records the pack schema version, CWNG version and generation time, and `state/*.json` adds runtime and container limits, free space and mount type per role (config, library, ingest), database health and row counts for `app.db`, `cwa.db` and the Calibre `metadata.db`, and scheduler and ingest queue depth. Counts, sizes and versions only: no paths, IPs, usernames, titles or row contents (#2728). Database table names come from the shipped schemas; unknown format and job-state values are grouped as counts, and failed or timed-out collectors are flagged in the manifest. Thanks @sgreadly (#2742).

### Changed

- **The ingest service can run outside the container.** Its body moved from the s6 `run` file to `scripts/services/cwa-ingest-service.sh`, and the paths it used to hardcode under `/config` (`cwa.db`, the retry queue, status and batch files, the failed-books folder) follow `CALIBRE_DBPATH`. The container sets that to `/config` for this service, as it already does for the web app, so nothing moves there. Part of #2094; contributed by @BeatLink (#2410).

- **Five background services can run outside the container.** The auto-zipper, cover-preview cache sweeper, metadata change detector, KOReader checksum backfill and auto-library bodies moved from their s6 `run` files to `scripts/services/*.sh`, which systemd or a plain shell can start. The container runs them exactly as before. The auto-zipper's error messages for exit codes 2 and 3 now print; they used to re-read `$?` after the first check and never matched. Part of #2094; contributed by @BeatLink (#2410).

- **Exact Kobo resume can be enabled for larger illustrated EPUBs.** Books over 16 MiB (compressed) always fell back to the percentage popup, with no hint why. The limit is now adjustable with `CWA_KOBO_RESUME_MAX_ARCHIVE_MIB` (1-256, default unchanged at 16), and a book skipped for size logs one INFO line naming the limit and the setting. Thanks to @sgreadly. Refs #2591.

### Fixed

- **New UI: a book you upload now appears in the library by itself, without a manual refresh.** The library was refreshed the moment the upload finished, before the import had run, so the new book only showed up after reloading by hand a few times. The app now follows the import and refreshes the library as books arrive, whether you uploaded one file or a few hundred, and the Upload page estimates import progress from the library's book count (#1044). Thanks @sgreadly.

- **Installs outside Docker no longer fall back to the container's folders.**
  Library auto-detect and the admin database page look for `metadata.db` in the
  configured library folder, the duplicate-merge disk-space check measures the
  real config folder, `generate_book_checksums.py` defaults to the configured
  library, and Calibre user plugins load from the config folder named by
  `CALIBRE_DBPATH`. The sanitized debug pack now hides this install's own config
  and library paths, which off Docker often include a username. In network-share
  mode, a relocated ingest, library or config share is no longer chowned by
  uploads or the updater. Contributed by @BeatLink (#2402).

- **The Google Scholar metadata source loads again.** `scholarly` needs the 1.x `bibtexparser`, but nothing capped it, so fresh installs pulled 2.x and the source silently failed to import (`No module named 'bibtexparser.bibdatabase'` in the debug log on every start and upload). `bibtexparser` is now pinned below 2.0. The message was harmless to uploads themselves. (#2579)

- **Windows startup and library maintenance no longer fail on Unix-only APIs.** Kobo startup tolerates the absence of fork hooks, ingest uses the shared cross-platform process lock, and service scripts skip Unix account and ownership operations when unavailable. Library refresh, conversion, EPUB fixing, and cover enforcement use the running Python interpreter, including virtual environments. Thanks to @Rol3333. (#2614)

- **One swipe in the KOReader library turns one page.** With a plugin that keeps its own bar on screen over full-screen views, such as Simple UI, every swipe in the CWNG Sync library skipped two pages (1, 3, 5 ...). The library now tells KOReader it handled the swipe, so the other plugin no longer passes the same swipe on a second time. (#2730)

- **A Kobo library shows a percentage calculated for the exact page shared from the web reader or KOReader.** The web reader counts the book by text and a Kobo by the size of each KEPUB document, so the same place was 26% in one and 16% in the other, and the shelf showed the web's figure until the book was opened and closed. The exact place is now sent with a byte-weighted percentage, including when a sync reply is retried. Thanks to @sgreadly for the fix and device measurements. (#2821, #2825)

- **A KOReader setup restored onto a different kind of e-reader shows up as its own device.** Copying the `koreader` folder from a Kindle onto a Tolino (or another reader running KOReader's Android build) also copied the Kindle's sync ID, so the website listed both as one device and only one of them was updated. The CWNG Sync plugin now also recognises a settings file that arrives on a different model of e-reader and gives that reader its own ID, with a short message saying why. Two readers of the same Android model set up from one copy still share an ID; deleting the `["device_id"]` line in `settings.reader.lua` on one of them separates them. (#2952)

- **The plugin saves its copy check straight away.** It used to be written only when KOReader exited, so a settings file copied while KOReader was running carried the sync ID without the check, and the second Kindle quietly kept the first one's ID. (#2351)

- **The Devices page explains when smart shelves add no books to an e-reader.** When the server's Sync smart shelves setting is off, smart-shelf choices are disabled with an explanation. Saved smart-shelf choices are kept for when an administrator enables syncing, but cannot count toward saving a new shelf-only choice while syncing is off. (#2953)

- **A password or role changed outside the app takes effect on the next request.** Each account lookup for OPDS Basic Auth, the reverse-proxy header login and signed-in sessions now re-reads the account from app.db. Before, an account loaded by an earlier request kept its old values until a restart: a password set by an admin script was refused while the old one kept working, and a reader whose download role was removed could still download over OPDS. Thanks to @splitsec2 (#2568).

- **Completed the translation for German.** 11 fuzzy and 1,730 untranslated texts have now been fully translated to German. In addition, the 2,404 existing texts were reviewed, and the informal “Sie” was consistently adopted throughout all translations.

- **ISBNs are checked by their check digit before they are used.** In automatic metadata fetch, a book's ISBN-10 now finds the provider record carrying the same edition's ISBN-13, an ISBN that fails its check digit no longer picks a record, and a provider's invalid ISBN is no longer written to the book. The cover booster and cover picker no longer look up a cover by an invalid ISBN, Apple Books no longer treats one as an ISBN lookup, and Kobo results drop one. Hardcover matching and Goodreads' list of books you do not own also recognize both forms of a valid ISBN. Thanks to @splitsec2.

- **Proxy-created accounts with an email address as their username get a usable profile email.** When the proxy sends an email address as the username, new accounts use that address if it is valid and available instead of adding a second `@localhost` and blocking profile saves. Separate `Remote-Email` and `X-Remote-Email` headers are ignored. An email already held by another account falls back to a placeholder; proxy login matches existing accounts by username only, never by their editable profile email. Thanks to @splitsec2. (#2426)

- **The classic account form shows Library contents and OPDS Shelf Exposure on every server.** Both sat inside the "OAuth & API Integrations" card, which only appears when Kobo sync, Hardcover or an OAuth login is turned on. On a server with none of them, an administrator could not switch a user to My Library (or start it empty) from the classic user page, a user could not do it from their own profile, and every save of either form turned the account's "Expose only books in selected shelves to OPDS" off, because the form no longer sent the checkbox. They now have their own card.

- **An upload watch that stalls on a failing server stops asking it.** When every check of the library failed, the watch reached its time limit but still retried its last check up to three times afterwards. It now cancels that retry when the watch ends.

- **Metadata edits can update a downloaded book in Kobo’s My Books without downloading it again.** When NextGen can verify that only metadata changed since the Kobo last synced the book, the next sync refreshes its library entry in place. Publication-date-only edits in the classic editor also reach the next sync. (#2520, #2868, thanks @Andxre)

- **A highlight sent to the Hardcover journal is tagged with the reader it came from, and shows its page.** Every journal entry got the tags `#CWA` and `#Kobo`, so a KOReader or web reader highlight also said Kobo. The second tag now names the source as the Annotations page does (`Kobo`, `KOReader`, `Web reader` or `CrossPoint`), and a source with no known reader gets only `#CWA`. A highlight from KOReader or CrossPoint, or any highlight with a KOReader position, went with no position and showed page 0. CWNG now sends its place in the book, and Hardcover shows the page from it. A highlight from the Kobo showed a page near the start of the book, for example page 10 of 1315 for a highlight at 52%. CWNG sent its progress in the chapter, a value from 0 to 1, as a percent of the book. CWNG now converts the chapter progress to a book percent, as it did before the annotation sync targets were split. Invalid or ambiguous positions leave the highlight synced without a page. Credit: @wolffshots (#2823).

### Security

- **The web reader's bundled XML parser is updated.** The EPUB reader library (epubjs) ships with an old copy of `@xmldom/xmldom` (0.7.13) that has several published advisories. Browsers use their own built-in XML parser, so that copy is not normally run, but it is still bundled. CWNG now pins it to 0.8.15, the maintained fix line, so the bundle no longer carries the flagged version and `npm audit` stops reporting it. (#1655)

- **Images are read with Pillow 13.** Pillow 12.3.0, which the image installed, has critical advisories that are fixed only in 13.0.0, among them heap buffer overflows in JPEG and FlashPix decoding (CVE-2026-112403, CVE-2026-112398) and argument injection in the Ghostscript call (CVE-2026-112900). Calibre-Web-NextGen opens covers that readers upload and covers that come with downloaded books, so these were reachable. Covers, the cover designer and KOReader placeholders work the same.

## [v4.1.70] - 2026-11-15

### Changed

- **"No book found for checksum" now says why it missed.** The same log line used to cover a checksum row whose book no longer exists (for example after a Calibre database rebuild), a library with no checksums registered at all, and a checksum the server never registered. The line now names which of the three it is. Each checksum gets that detail at most once every five minutes, and at most 256 checksums get it in that time, so a device that keeps retrying, or reports thousands of unmatched files at once, neither floods the log nor slows the sync. Sync behaviour is unchanged. (#1190)

### Fixed

- **KOReader Library mode no longer rewrites every book's record on each save.** CWNGSync kept one record per library book in `cwngsync_library.lua` and wrote the whole file, on KOReader's main thread, every 10 steps of a sync, at its end, and each time a book was opened or sent. For 2000 books that was about 800 KB per save, even when nothing had changed. The records now live in small files under `koreader/settings/cwngsync_library/`, and a save rewrites only the files holding a record that changed: about 20 KB when one book changes, nothing when none did. Records saved by an earlier version are kept and move on the first save. (#2329)

- **A Kobo's queued report no longer undoes a newer place from the web reader or KOReader.** A Kobo that had been sent another reader's newer place could then send a report it had queued before that, repeating its old place, and the server took it as a deliberate move back. The Kobo then stayed behind, and the web reader reopened at the Kobo's old place. A report the Kobo clocked before it was sent the newer place now keeps that place; going back to an old place after receiving the new one still counts as a move. (#2783)

- **The "Session protection triggered" debug line is logged once instead of on every request.** After a browser update changed the User-Agent, a "Remember me" session kept its old identifier, so each request logged the same mismatch and one page load could print dozens of lines. Each distinct mismatch is now reported once; sign-in and session-protection behaviour are unchanged. (#2882)

- **Uploads no longer fail with "Ingest directory not writable" after an update when `NETWORK_SHARE_MODE` is on and the ingest folder is not mounted.** That switch skipped every ownership fix on `/cwa-book-ingest`, even when the folder was the image's own local volume, which is created owned by uid 911 and comes back that way on each update. With `PUID` set, the app user could not write it until someone ran `chown` by hand. On start, the container now sets that folder's owner to `PUID`/`PGID` when it is on a local filesystem and the app user cannot write it. A folder on a network share is still left alone. (#2936)

## [v4.1.69] - 2026-11-14

### Added

- **You can now clear a book's saved reading position without changing its read status.** The new "Clear reading position" entry in a book's More actions menu removes your place in the web reader, on your Kobo and in KOReader together, so a finished book can be reset for a re-read and stay marked read. A device that still holds its own position can send it back the next time it syncs (#2831).

### Fixed

- **"Mark as unread" now also resets the position KOReader keeps for you.** A KOReader that had reported a place was handed that place straight back after the book was marked unread, because each device's own saved position was never cleared. Marking a book unread now removes those too, for KOReader and Kobo devices (#2831).

- **Smart shelves now load the number of rows you choose in the Library's "Rows per load" setting.** Smart shelves already follow the Library's density, but their paging still used the server's fixed page size. They now measure their own columns and ask for whole rows, like the Library and regular shelves, so 1 row per load loads one row at a time there too. The Smart shelf endpoint also keeps a requested page size between 1 and 200, as the author and series lists do (#980).

- **Uploading a Calibre-exported `.fb2.zip` book no longer fails with "File
  type not allowed".** The upload gate read only the last dotted segment, so
  the double extension was rejected as "zip" even with FB2 uploads enabled.
  It is now normalized to Calibre's canonical `.fbz` before validation and
  ingest staging; allowlists that already accept `fb2` inherit `fbz` once on
  upgrade, and `.fbz` files validate as `application/zip` instead of logging
  an unknown-mimetype error.

- **Uploading a `.docx`, `.odt` or `.flac` file is no longer refused in the
  Docker image when "Check if file extensions match file content" is on.**
  The image's MIME table has no entry for those three default formats, so the
  check had nothing to match the file against. Each upload also logged one
  "Unkown mimetype for Extension" ERROR line per format; those lines are gone.

- **The "strings still need translating" banner counts what users actually see
  in English.** It used to count every entry with plural forms (for example
  zh_Hans_CN "Last %(count)s day") as missing even when translated, and it
  skipped fuzzy entries, which are left out of the compiled translations. It
  now uses the same count as the translation table in the README.

- **Changing a book's author or title no longer fails with "[Errno 524]" on an
  NFSv4 library share (#2921).** Moving a book to an author that had no folder
  yet copied every file instead of renaming the folder, and the copy tried to
  write back the share's `system.nfs4_acl` attribute, which NFSv4 refuses. The
  folder is now renamed in place. When a move really has to copy (another
  filesystem), times, permissions and every extended attribute the destination
  accepts are kept, a refused one is skipped instead of failing the edit, and a
  copy that fails part way is removed so no half-moved folder is left behind.

- **Ingesting a book onto an NFSv4 share no longer fails with "[Errno 524]"
  (#2921).** Staging a book or format for import, and the EPUB fixer's backup of
  the original to `processed_books/fixed_originals`, copied the file and then
  tried to write back the share's `system.nfs4_acl` attribute, which NFSv4
  refuses. The copy was complete, but the book was moved to the failed folder.
  These copies now keep the times, permissions and extended attributes the
  destination accepts and skip a refused one, the same way book folder moves do.

- **An uploaded book whose file has no title of its own is now titled from its
  file name, not from an internal upload name.** Uploads are saved for import
  under a unique name such as `new_1_20261113_112627_417824_Rig Doc.docx`, and
  Calibre titles a file with no embedded title from its name, so a plain
  `.txt`, `.docx`, `.rtf` or untitled PDF uploaded from the web UI came in as
  "new 1 20261113 112627 417824 Rig Doc". Ingest now shows Calibre the name
  you uploaded. Files dropped into the ingest folder keep their own names as
  before. Books already imported keep their titles; edit them to fix.

## [v4.1.68] - 2026-11-13

### Added

- **A new cover no longer has to be stretched to fill your reader's screen.** When you change a book's cover, the enforcement service rewrites the EPUB with a cover page that stretched the image to the screen, so it looked distorted on readers whose screen shape differs from the cover's. A new setting under NextGen Settings, "Preserve cover aspect ratio in EPUBs", keeps the cover's proportions instead, the same as Calibre's own "Preserve cover aspect ratio" option. It is off by default and applies to covers written after you turn it on (#2687, thanks @NeonTink).

### Fixed

- **A place you save in the web reader right after opening a book now reaches your other devices.** The web reader works out a book's percentages a few seconds after it opens. A page turn before then saved your place without a percentage, and the percentage is what CWNG shares with your Kobo and KOReader, so if you read a page and closed the book, your other devices never heard about it. The reader now saves that same place again with its percentage as soon as it can work one out (#2783, thanks @lukerajah).

- **A save from a KOSync app such as JustRead now moves your Kobo to the same place, not only to the same percentage.** Apps that don't send CWNG's device header only moved the Kobo's percentage, so the book showed the new percentage and opened where the Kobo last was. When the app's save is accepted and its place converts exactly into the KEPUB your Kobo holds, the Kobo now gets that place. These saves still only move forward, as before (#2783, thanks @lukerajah).

- **A Kobo that wakes up with a book open no longer undoes a newer place from another reader.** On waking, a Kobo reports the place it closed on with the current time, before it syncs. That fresh time used to beat a place you had just saved in the web reader or KOReader, so the Kobo's old place replaced it everywhere. With Share my place on, a Kobo report that repeats the place that Kobo last sent now leaves the newer place alone, and the Kobo's next sync offers it that place. Reading on the Kobo, forward or back, still wins as before (#2783, thanks @lukerajah).

- **The Library no longer gets stuck on "Loading…" at certain window widths with Rows per load set to 1.** The number of books fetched per page follows the number of columns, and a scrollbar appearing as rows loaded could cost a column, which threw the loaded list away and started it again, repeatedly. The page size now holds once you are past the first page; changing Rows per load or density still starts the list afresh (#2903).

- **Shelves and Smart shelves now follow the book density you pick on the Library page.** Choosing Comfortable, Compact or Dense in the Library's view settings used to apply to the Library alone; a shelf always showed its own fixed layout. Shelves read the same setting, so Dense is dense everywhere, with the Library's 2, 3 or 4 columns on a phone (#980, thanks @sgreadly).

- **Shelves now load the number of rows you choose in the Library's "Rows per load" setting.** A shelf always fetched 24 books at a time, whatever you had picked. It now measures its own columns and asks for whole rows, as the Library does, so Dense with 1 row per load loads one row at a time on a shelf too (#980).

- **A book set to a built-in font opens straight away in the web reader.** The reader used to wait for the list of reader fonts before showing the first page. When that list was slow or failed to load, every book sat on a blank reader for several seconds. Built-in fonts need nothing from that list, so the book now opens without it. A book set to an uploaded font still waits, so that font is there on the first page.

## [v4.1.67] - 2026-11-12

### Fixed

- **The New UI Publishers list loads in pages as you scroll, like Authors and Series.** Its name filter runs on the server, so a library with many publishers no longer stalls on that page (#2720).

- **Searching from the top search box is much faster on large libraries.** Each tag, author, series, publisher and custom-column name is now matched once per search instead of once for every book linked to it. On a 270,000-book test library a one-word search went from 3 to 7 seconds per query to under a second. Results are the same, including accent-insensitive matches such as "cafe" finding "Café" (#2720).

- **With two or more Kobos, one Kobo fetching a book through a link from before the update no longer stops the other Kobo picking up the shared place.** CWNG has to guess which Kobo made such a download, and that guess cleared the record that the other Kobo held the current copy of the book, so it went back to its own old page until it downloaded the book again. A guessed download now leaves that record alone. Found by @teisho while testing #2724.

- **With two or more Kobos and Share my place ticked, a Kobo that had read a book before now moves to the place you reached on another one.** A Kobo's book download doesn't say which Kobo is fetching it, so on an account with several Kobos CWNG could never confirm which copy of the book each one held. Without that, a Kobo was sent the new percentage but kept its own old page location, so the book opened where it was and no sync prompt appeared. Each Kobo's download link now names that Kobo. This covers books a Kobo downloads after the update; a book already on the device before it keeps the old behaviour for now. Reported by @dwerkson (#2724).

- **Saving a PDF from the reader now keeps the book's name.** The PDF reader's Save button always wrote `document.pdf`, because the page it loads the file from has no `.pdf` in its address and the server gave it no filename. The reader now sends the same "Title - Author" name the Download link uses, made safe for file systems (#2729).

- **The new UI sidebar now lists Smart shelves in the order you chose.** It always sorted them A to Z, ignoring the Order Mode set on the classic profile page (Manual drag order, book count, created, modified). Both UIs now follow the same setting. (#2824)

- **With KOReader sync switched off, the sleep-screen device report answers "sync is disabled" (503) like every other sync call.** It returned a server error instead, and logged one on every report.

## [v4.1.66] - 2026-11-11

### Added

- **A reading app can ask for a format a book lacks with its app password.** `POST /api/v1/books/<id>/convert` (body `{"from": "AZW3", "to": "EPUB"}`) now takes HTTP Basic with an app password, so an app that needs an EPUB of an AZW3-only book can queue the conversion without a browser session or CSRF token. It answers with a `task_id`, and `GET /api/v1/tasks` now also takes the app password, so the app can follow that task until the new format appears on the book. Converting still needs the account's edit permission, the same as in the web UI, and a wrong password gets a 401. (#2842)

- **OPDS entries now carry your shared reading place.** For a signed-in account, each book in an OPDS feed has a `<cwng:progress>` with the place as a fraction from 0 to 1 (`0.42` is 42%), the same shared place KOReader sync serves for that book (the furthest one, across every copy of the book). A device with "Share my place" off keeps its place to itself, so it never appears here, and guests get none. Apps that do not know the element ignore it (#2849).

- **OPDS entries now say whether you have read the book, and carry its book id.** Each book in an OPDS feed has a `<calibre:id>` with its numeric id, and for a signed-in account a `<cwng:read_status>` (`finished`, `in_progress`, `unread`, `did_not_finish` or `on_hold`), so a reading app can show a read mark in any list without fetching the read-list feeds one by one. Guests get the id only. Apps that do not know these elements ignore them (#2849).

### Changed

- **A failed KOReader plugin publish is now announced instead of sitting unseen.** When publishing the plugin to its own repository fails after a release, a message goes to the project's release channel with the tag and a link to the run, so devices are not left on an old plugin for several releases. Nothing changes when the publish succeeds or the plugin did not change (#1688).

- **The KOSync reference for third-party apps now covers everything past the stock protocol.** `cps/progress_syncing/README.md` documents the `capabilities` list on `/kosync/users/auth`, the `X-CWNG-Device-ID` and `X-CWNG-Device-Name` headers and how they change which place wins (latest by the app's clock instead of furthest), the 20-device limit and the 409 `device_inactive` reply, pushing a place as a percentage with the words at it, and the highlight sync wire (`text_quote`, named deletions, `book_known` and `matched: false`), each with a working curl example (#2848).

- **The README now says how to point Updates Manager at the KOReader plugin.** Updates Manager has no screen for adding a repository, so the KOReader sync section gives the `updatesmanager_config.json` file to create, how to check it was picked up, and what to do if it is not found or GitHub rate-limits the check. (#2878)

### Fixed

- **Book languages show their names in the Catalan and Arabic interface.** Both interfaces shipped without a table of language names, so every book's language read "Unknown" on the book page and in the Languages list. They now have complete tables, translated wherever iso-codes has a translation (Català, Espanyol, Francès; العربية) and in English otherwise, and a test fails if a new interface language is ever added without one. Thanks @Tofax for finding the cause. (#2652)

- **The web reader opens at the Kobo's exact place for books whose ZIP archive marks its members with the "enhanced deflating" flag.** Such an EPUB was refused as a whole by the exact-place check, so the reader fell back to the percentage and logged "unsupported resume ZIP member encoding" at debug level. Zlib and JSZip both ignore that flag for the compression methods accepted here, so it is now allowed. Thanks @sgreadly for finding the cause and writing the fix. (#2836, #2837)

- **The appstore.koplugin link on the KOReader setup page (`/kosync`) and in the README opened a missing page.** It now points to the plugin's real repository, `omer-faruq/appstore.koplugin`. (#2878)

## [v4.1.65] - 2026-11-10

### Fixed

- **Signing in and creating app passwords no longer hang behind a proxy that sends `Connection: upgrade` on every request.** A common nginx and Nginx Proxy Manager WebSocket snippet sets `proxy_set_header Connection "upgrade"` for all traffic. The web server then treated every request as a protocol switch and waited on the raw connection for the request body, so sign-in, app-password creation and other form or JSON posts sat until the proxy gave up with a 504. Requests are now always read as ordinary HTTP requests, since nothing in CWNG uses a protocol upgrade. (#2838)

- **`/api/v1` reads now honour an app password sent over HTTP Basic.** A reader app that signed in with HTTP Basic got the guest's view of `/api/v1` with anonymous browsing on (your read status, shelves and library missing), and a 401 with it off, whether the password was right or wrong. The right username and app password now read the library, shelves and `/api/v1/auth/me` as that account, so a connection test reports who it signed in as. Account settings and admin pages still need a signed-in session. A wrong password gets 401 instead of the guest view. Browsers are unchanged: the web UI keeps its session, and a reverse proxy that adds its own Basic login in front of CWNG does not sign anonymous visitors out. (#2844)

- **OPDS no longer accepts a wrong password as the guest.** With anonymous browsing on, a reader app that sent a username with the wrong password got the guest catalog with 200, so its connection test passed and your own shelves, read status and download rights were silently missing. Wrong credentials now get 401, as KOSync and the sign-in page already answer them. A client that sends no credentials, or an empty username, still gets the guest catalog. If a reverse proxy in front of CWNG adds its own Basic login and passes it through to `/opds`, either use matching CWNG credentials there or have the proxy drop the `Authorization` header for `/opds`. (#2844)

- **OPDS reader apps get small covers they can keep.** Every OPDS cover address, including the thumbnail one a reader app uses for its browse grid, sent the full-size cover, and none of them could be cached, so each visit to a shelf downloaded every full cover again. The thumbnail addresses (`/opds/thumb_240_240`, `/opds/cover_240_240`, `/opds/cover_90_90`) now send the generated thumbnail as JPEG, and the cover and thumbnail links in the feed carry a version, so an app can keep a cover until the book's cover changes. `/opds/cover` still sends the original. (#2845)

- **OPDS search finds "C++".** The catalog told reader apps to search at `/opds/search/<term>`, where an app leaves a `+` as it is, but the server read that `+` as a space, so a search for "C++" ran as "C". The catalog and its search description now point apps at `/opds/search?query=<term>`, where a plus is sent as `%2B` and comes through intact. `/opds/search/<term>` still works for apps that build it themselves, and no longer fails on servers other than the bundled one. (#2846)

- **OPDS search results come in pages.** Every other OPDS list pages at the "Books per page" setting and links the next page, but a search sent every match in one feed, so a broad search on a large library made a reader app download the whole library before showing anything. Search results now page the same way, with next and previous links that keep the search term and language. (#2847)

- **Desktop compatibility mode no longer recounts every Magic Shelf on every request.** With `DESKTOP_COMPAT_MODE=true`, each page, cover and API request threw away the sidebar's Magic Shelf counts and ran every shelf's count query again, which on a large library held requests for tens of seconds. The counts are now kept until `metadata.db` changes on disk, so a book added in Calibre desktop still shows up in the counts on the next request. (#2862)

### Security

- **The sanitised support pack no longer leaks Kobo sync tokens, email addresses or account names.** Logs in the pack now have `/kobo/<token>/` URL tokens replaced, emails replaced with consistent labels (`<email_1>`), and account names from the user table replaced with `<user_1>`, so the same account can still be followed across the pack. If account names cannot be read, the pack says so in `SANITIZED.txt` instead of staying silent.

## [v4.1.64] - 2026-11-09

### Added

- **A KOSync client can tell a private place from no place.** With Share my place on (the default), a device that isn't sharing keeps its place to itself, and another reader asking for that book used to get the same empty answer as a book nobody had opened. That answer now carries `places_not_shared`, the number of the account's other devices that hold a place for the book without sharing it (a count only: no position and no device name). `/kosync/users/auth` sent with `X-CWNG-Device-ID` also returns `share_place` for that device, so a client can show the setting without opening a book. Stock KOReader ignores both fields. (#2841)

- **An app password can set reading status, mark a book read and archive it over the API.** A reading app that signs in with an app password (the one OPDS and KOSync already take) can now call `POST /api/v1/books/<id>/read-status` (`finished`, `in_progress`, `unread`, `did_not_finish`, `on_hold`), `POST /api/v1/books/<id>/read` and `POST /api/v1/books/<id>/archived` with HTTP Basic, without a browser session or CSRF token. Like OPDS, the account password also works there. A request that carries a CSRF token stays a browser-session write, so a proxy that adds its own Basic sign-in in front of CWNG does not affect the web UI, and explicit Basic credentials win over a reverse-proxy login header. Only those three endpoints take Basic. A wrong password gets a 401 rather than being answered as the guest or as another signed-in account, the guest account cannot write, and a request that says it came from another site is still refused. Browser sessions still need the CSRF token as before. (#2842)

- **A KOSync progress push now hears whether it was kept.** A push behind the stored place, or an older report arriving late, was dropped with the same 200 reply as one that was saved, so a client moving back on purpose could not tell the move did not land. The reply now carries `accepted`, `shared` (false when that device's Share my place is off, so the place stays on the device) and, when the push was not kept, `kept_percentage` with the place kept instead. Stock KOReader ignores the new fields. (#2843)

### Fixed

- **With Proxy unknown requests to Kobo Store on, CWNG now fetches every Kobo Store call itself instead of redirecting the Kobo to Kobo's server.** A Kobo on firmware 6 stopped at the first redirected call, so its library sync never started and the Store and Libby pages stayed empty. The store's answer now comes back through CWNG, and a store that cannot be reached is answered with a gateway error instead of a server error. (#2797, #2807, reported by @Duckbilled and @IceSentry)

- **With DEBUG on, a Kobo held on its own place because its download is from before CWNG recorded finished downloads now says so, and says to download the book again.** It used to say the library KEPUB had been written after the download, even when it was written before it. (#2804, reported by @sgreadly)

- **Kobo setup now says when the account can't download books.** CWNG refuses a Kobo's library sync for an account without download permission, and the Kobo only shows that the sync failed. The pairing section in the New UI and the Kobo Sync Token row in the classic user settings now say so and point to Allow Downloads. (#2807, reported by @noja11)

## [v4.1.63] - 2026-11-08

### Fixed

- **The web reader says when a book's highlights and notes fail to load, and offers Try again.** The Highlights and notes panel used to show "No highlights yet" as if the book had none. Reading the book keeps working either way. (#2780)

- **With Proxy unknown requests to Kobo Store on, a store refusal just before a Kobo syncs gets the same empty answer as with the setting off, and the log says what the store answered.** The profile, subscriptions, deals and next-read calls now go to the store from the server instead of by redirect, so a refusal is visible as a `Kobo Store refused` log line. (#2797)

## [v4.1.62] - 2026-11-03

### Changed

- **The Kobo sync summary line says when Share my place held a reading position back, and why.** A sync could find changed reading positions and still send the Kobo nothing, and the log gave no reason. The `Kobo Sync summary` line now ends with `share_place mode=checked|unchecked|none withheld box_off=N own_newer=N`, and DEBUG logging names each held-back book with `reason=share_place_off` or `reason=own_place_newer`. `box_off` means the Kobo's Share my place box is off on the Devices page. `own_place_newer` means the Kobo's own saved place is newer than the shared one. Reported by @lukerajah (#2783).

- **With logging at DEBUG, a Kobo download that doesn't count as holding the current KEPUB now says why.** CWNG only sends a Kobo the exact shared place once it knows that Kobo finished downloading the library's current KEPUB. Each Kobo download now logs whether its completion was recorded and, when it wasn't, the reason: a partial (Range) request, a transfer that ended short, the KEPUB changing during the download, a file handed to the front-end server, or a server other than the bundled one. When a later sync holds a place back, its log line also says which part is missing, with the times: a download that never finished, a KEPUB replaced or rewritten after the download, or a book sent to the Kobo again. Asked for by @sgreadly (#2804).

- **With logging at DEBUG, the log now says which place each Kobo was sent and why.** When a Kobo shows the web reader's or KOReader's new percentage but opens the book at its own older page, that is CWNG holding back a place the Kobo can't open yet, most often because the Kobo has not finished downloading the library's current KEPUB of that book. Each Kobo sync now logs the `CurrentBookmark` it sent (percentages and Location) and, when the exact place was held back, the reason: no KEPUB in the library, no KEPUB download recorded for that Kobo, an unfinished or older download, or a place that could only be shared as a percentage. Asked for by @sgreadly (#2804).

### Fixed

- **A Kobo being set up for the first time syncs instead of stopping after it connects.** Current Kobo firmware asks the server to add the device before its first library sync. CWNG answered that request with "not found", and the Kobo then cancelled the whole sync. CWNG now answers it, and the device's token refresh, the same way it answers the device login: passed to the Kobo Store when store proxying is on, answered by CWNG otherwise. Reported by @orcofthedarkness (Discussion #2781); the same fix landed in Calibre-Web Automated as 93d5b985d (CWA #1476).

- **KOSync apps that don't ask for percentage positions, such as JustRead, get the Kobo's or web reader's place again.** CWNG held back every place saved by a Kobo or the web reader from an app that did not send `?position_kinds=`, even when it could turn that place into an exact KOReader position in the app's own copy of the book. It now tries that conversion first and sends the exact position; a place it can't convert exactly is still held back, so stock KOReader never gets a position it can't open. Reported by @lukerajah (#2783).

- **A book not yet downloaded to a KOReader device carries its Calibre tags.** The small stand-in EPUB a device gets for a cloud book listed the title, authors, language and series but no tags, so KOReader's Book information showed no Keywords and anything grouping books by tag on the device saw every cloud book as untagged. Each tag is now a `dc:subject` in the stand-in, and a tag change (including a rename that leaves the book's modified time alone) makes devices fetch the stand-in again on their next sync. Reported by @adayag (#2792).

- **A Kobo now opens at the web reader's or KOReader's page in books where kepubify added a blank title page.** For those books the Kobo showed the new percentage but opened at its own older page. The same comparison is used when a Kobo's page is shared with the web reader and KOReader, so those books get the exact place in that direction too. kepubify adds a page reading "Page intentionally left blank by kepubify." to many KEPUBs; that page has no counterpart in the EPUB, so CWNG could never prove a place in the KEPUB matched one in the EPUB. The blank page is now left out of that comparison. @sgreadly found the cause and tested the fix on their Kobo (#2804).

- **Calibre user plugin registration works again.** Since v4.1.44, with `CWA_CALIBRE_USER_PLUGINS=true`, startup saved new plugins where ingest doesn't look, so ingest never loaded them, even though the log said "Registered Calibre plugin". For example, a configured DeACSM plugin left `.acsm` files unconverted. After updating, these plugins are registered correctly on the next start. If you already had plugins registered from before v4.1.44 and added another one since, startup still skips registration because the list isn't empty, so register the newer one once with the `calibre-customize -a` command in the README. Plugins registered before v4.1.44 were not affected. Reported and fixed by @satwell (#2798).

## [v4.1.61] - 2026-11-02

### Fixed

- **A book with two saved Kobo places sends the newest one again.** Some databases held two saved places for one book, and the server then read one of them at random, so a place saved by another device could be held back from the Kobo. On start the server now keeps the place it received last, removes the extra copy and any saved place left without a book, and refuses a second copy from then on. Reported by @lukerajah (#2783).

## [v4.1.60] - 2026-10-31

### Fixed

- **The New UI Authors and Series lists load in pages as you scroll.** Name and minimum book filters run on the server so large libraries open faster (#2720).

- **KOReader no longer reports a stored reading as "the server took too long" when Hardcover sync is on.** Each matched reading from KOReader or a Kobo waited for several Hardcover requests before the server answered, 2.7 to 5 seconds on a Raspberry Pi, past the plugin's 2 second limit, and the rest of the app waited with it. The reading is now saved and answered first, and Hardcover gets it a moment later. If you turn pages while Hardcover is slow, it gets your latest place rather than every step. Found and measured by @sgreadly (#2775).

- **A failed note edit or removal in the web reader can be retried.** Before, when saving an edited note, removing a note that has no passage, or writing a note about the whole book failed, the reader closed the note box and said nothing, and the old note came back next time. Now the box stays open with your text, the reader says the save failed, and pressing Save or Remove again sends the same change (#2778).

- **A failed highlight removal or colour change in the web reader can be retried.** Before, when removing a highlight or changing its colour failed, the reader closed the highlight menu and said nothing, so the highlight looked handled while it was still there or still the old colour. Now the reader says the change was not saved and reopens the menu on that highlight, and tapping Remove or the colour again sends the same change (#2779).

- **A colon in a title now survives in the Send to eReader attachment name.** With the eReader attachment filename template set, `Dune: Messiah` arrived as `Dune_ Messiah` because the name went through the same cleaner as files written to disk. An emailed attachment is never a file on the server, so its name now keeps the colon; every other unsafe character is still replaced, and OPDS download names and KOReader filename matching are unchanged. Reported by @LightSBM (#2442, #2650), fixed by @sgreadly.

## [v4.1.59] - 2026-10-30

### Fixed

- **OPDS apps that show link titles, such as KOReader, can now tell EPUB and KEPUB downloads apart.** A book with both formats listed two download links that differed only in their URL, so apps showed both as "epub". Each link now carries a `title` of EPUB or KEPUB. The MIME type is unchanged. Thanks @sgreadly for the fix (#1100).

- **Removed KOReader devices no longer sync reading progress.** Removed devices can now be restored from the Removed devices section in Account > Devices, even after the Undo notice is gone (#2765).

- **An `.acsm` ticket that no plugin fulfilled now says what to check.** When the Calibre import plugins hand the ticket back unchanged, the ingest log names the two causes seen on a real Adobe setup: a plugin zip that was copied but never registered, and DeACSM without a completed Adobe activation. It no longer tells you to place a plugin zip you already placed. Reported by @sgreadly (#1228).

- **A removed KOReader device no longer causes a 500 on every inventory report.** The reader still resolved to its soft-deleted device row, so storage reporting raised an unhandled "Device was not found for this account" error. The server now answers 409 `device_inactive`, saying the device was removed and no longer syncs, and logs one warning line instead of a traceback (#2765).

- **`UMASK` now applies to the books ingest adds and the other library writes the background services make as the app user, not only to the web app.** With `UMASK=027`, imported books still got 755 folders, because the base image applies `UMASK` only to services named `svc-*`. An invalid value is now named once in the service log instead of being ignored silently. Thanks @sgreadly for the fix and @JohanSF for the diagnosis (#2670).

## [v4.1.58] - 2026-10-29

### Added

- **The new UI's Duplicates page can merge copies again.** The classic page let you select copies and merge them, and the new one could only dismiss a group. Each group now lets you choose the copy to keep (its metadata stays), untick any copy that is not really a duplicate, and merge the rest into it: formats the kept copy lacks are copied over, then the other copies are deleted. You are asked to confirm first, and the group leaves the list once the merge is done. Requested by @chaosblog (#2747).

- **A star rating you give a book on your Kobo is now saved as your own rating in CWNG.** The Kobo was sending its ratings straight to the Kobo Store, so they never arrived. CWNG now receives them and stores them as that account's personal rating (the Kobo's 1 to 5 stars become the matching half-star score, and clearing the stars clears it), for the same books you could rate in the browser, and never for the shared Guest account. A rating for a Store book is passed on to the Store when the Kobo Store proxy is on; with the proxy off it is not kept, since there is nowhere to send it. This is one way, Kobo to CWNG: a rating set in CWNG is not sent back to the device. Reported by @eagene (#2248, #2637).

### Fixed

- **Deleting a book no longer stalls a large library.** Every whole-book delete rebuilt the entire duplicate list inside the request, and a bulk delete did that once per book, which could leave the server unresponsive until a restart. A delete now recomputes only the duplicate groups the deleted books belonged to, once per delete or once per bulk selection, and the Duplicates page still drops the deleted copies right away. Reported by @kanjieater (#2751).

- **Opening a book in the new UI reader is recorded the way the classic reader records it.** The new reader saved your position but never told the server you had opened the book, so the reading-session count and last-opened time did not move, and a browser that shares its place (Devices, "Share my place") only showed the book as Currently Reading after the first saved page. Opening a book now does what the classic reader does: a book you have not finished is marked Currently Reading for a browser that shares its place, one reading session is counted, a refresh is not a new session, and a finished book stays finished. A browser that does not share its place still keeps its reading status to itself, as with the classic reader. Reported by @ubikq (#2750).

## [v4.1.57] - 2026-10-28

### Changed

- **The README explains the two Hardcover tokens and the scopes each needs.** The server token only reads (metadata search and Hardcover ID fetching), each reader's own profile token is the one sync writes with, and a scoped token needs `read:catalog` and `read:me`, plus `read:library` and `write:library` for a reader's token. Asked for by @DBendit in #1605 and #2189.

- **Five error handlers no longer swallow shutdown and interrupt signals.** Handlers in the DNB metadata provider, the OAuth debug log, the stats device detection and the ingest lock caught everything, including `KeyboardInterrupt`, `SystemExit` and gevent's `GreenletExit`. Each now catches only the errors it expects, and a new check stops a bare `except: pass` from coming back (#2644).

### Fixed

- **KOReader: a book you reset or deleted on the device leaves the Reading tab when the server says it is unread.** Opening a book once kept it in Reading for good, because KOReader's history still listed it after Reset or Delete. A history entry with no progress on the device now follows the server. Reported by @magdalar in #2732.

## [v4.1.56] - 2026-10-27

### Fixed

- **Opening a book in the web reader no longer replaces the place a Kobo or KOReader shared.** The reader saved the page it opened on a second after every open, stamped with the current time, so just opening a book made the browser the newest place. The Kobo's further position was then neither used nor offered, and the book showed the browser's page (often 1%) instead. The reader now saves only once you turn a page, follow a link or pick a chapter. Reported by @jrodrigoferreira (#324).

## [v4.1.55] - 2026-10-25

### Fixed

- **KOReader no longer freezes for long stretches when the CWNG Sync plugin syncs the library over a weak network.** Without Turbo mode each request holds KOReader's screen until it finishes, and each page of the book list was allowed up to 30 seconds, so on a slow connection an automatic sync could leave KOReader unresponsive long enough for Android to show "not responding". Automatic syncs (on wake, when the network comes up, when the file browser opens) now give each request a few seconds, stop at the first one that runs out, and try again at the next automatic sync about five minutes later instead of on the very next trigger. Sync now and the first sync after connecting keep the long limits. The plugin is now version 4.1.55. Reported by @magdalar (#2329).

- **Arabic is translated across the new interface.** 379 strings that showed in English are now translated, and 221 fuzzy entries, which the app skips because they had been matched to the wrong English text, are replaced with correct translations. Contributed by @sgreadly in #2707.

## [v4.1.54] - 2026-10-24

### Fixed

- **Shelf names keep their apostrophes on the classic shelf page.** A shelf called "Children's Fiction" was shown as "Childrens Fiction" on the shelf page in the classic theme; the name was always stored correctly. Reported in #1704, fixed by @sgreadly (#2685).

- **Covers, the reader and library pages load quickly on very large libraries.** Looking up books joined their authors, tags, series, publishers and languages into one query that SQLite answered by reading those whole tables first. On a library of about 270,000 books every cover took around 4 seconds, opening the reader could take 20 seconds or more, and each page of the library list took seconds too. Each relationship is now loaded with its own indexed query. On a generated 270,000-book library one book's lookup went from about 2.7 seconds to under 10 milliseconds, and a 60-book page from about 3.5 seconds to about 90 milliseconds. Reported by @victor910 in #2699.

- **The Save button in the PDF reader downloads the book again.** In Firefox the download was blocked by the page's security policy ("blocked the loading of a resource (frame-src) at blob:"), so nothing happened when you pressed it, from both "Read now" and "Open without saving progress". Reported by @darkmatterpelican in #2710.

- **The automatic revert job no longer reports success when it reverted nothing.** When reverting a commit that broke `main` conflicted with later work, the job printed "Revert failed" and still finished green, so nobody learned that `main` was still red. It now fails with an error. A commit that `main` has already reverted is still a quiet no-op, with a log line saying so. (#2553)

- **Scheduled maintenance starts on a restart inside its window on clock-change days too.** When the server starts while the scheduled-task window is open, the tasks start straight away. On the nights the clocks change that check used wall-clock arithmetic: a window set for the skipped hour was never treated as open, and after the clocks went back the repeated hour counted as a second window. The window now opens at the chosen hour in the server's time zone (`TZ`) and lasts its set number of real minutes, so it is open exactly once a day, including a restart at the very minute it opens (#2551).

## [v4.1.53] - 2026-10-23

### Fixed

- **A long series name under a book in the new UI now wraps to a second line instead of being cut off.** Before, the series line on a book card was limited to one line, so a name that didn't fit ended in an ellipsis where the classic view showed it in full. The name now takes up to two lines before it is shortened, and the series number stays visible beside it. The series line keeps the same height whether the name needs one line or two, so cards with a series stay aligned in a row. The full name is still shown on hover (#2147).

- **Automatic metadata fetch fills in a missing series from another source.** When the source that matched a book gives no series (Google Books, Open Library and IBDb never do), up to three of the series sources in your provider order are asked next, then Hardcover and Kobo if your order leaves them out, and only the series and position are taken from a result that is the same book. Amazon, Goodreads and the other page scrapers are asked only when you put them in the order.

- **A source's other spelling of a series you already have no longer creates a second series.** "Dune Chronicles" or "Red Rising Saga" join the library's "Dune" and "Red Rising". Names with two different notes, such as "Star Wars (Legends)" and "Star Wars (Canon)", stay separate.

- **Series positions such as 24.5 are no longer rounded down** from Kobo and Amazon, and Goodreads books whose page only names the series in the title, as in "Cross Kill (Alex Cross, #23.5)", now get that series. The "(Series, #N)" suffix is no longer kept in the Goodreads title.

- **Uploading a book whose filename is all non-ASCII no longer loses it.** A file such as `龙蛋.epub` was staged for import without its extension, so the import step deleted it even though the upload had been reported as queued. The staged copy now keeps the extension, so CJK, Cyrillic and other non-ASCII filenames import normally. The original filename is still recorded as before (#2701, thanks @HernandoR).

## [v4.1.52] - 2026-10-22

### Fixed

- **A Kobo that downloads a book now opens at the place you were reading in the web reader.** Before, a book downloaded (or re-downloaded) to a Kobo opened at the cover showing 1%, and stayed there until the web reader saved a new position, even though the Kobo had already synced that place. After a Kobo finishes downloading the book as a KEPUB, the next sync sends the shared place once, if Share my place is on for that Kobo and the Kobo has no newer place of its own. Reported by @sgreadly (#2688).

- **A failed highlight or note save in the web reader can be retried.** Before, when saving a new highlight or note failed, the reader said nothing and cleared the selection, so a typed note was lost. Now it says the save failed and keeps the selection and the note, and saving again sends the same highlight. Thanks @jay23606 (#2550, #2554).

- **Smart metadata mode no longer replaces an existing title or description with a longer one.** It only fills a title or description that is missing (empty, or Calibre's "Unknown" for the title), the way it already treated series, publisher, date, rating and cover. A summary or study guide's title and blurb are nearly always longer than the real book's, so "longer wins" put another product's metadata on the book. The setting's description on the settings page now says what smart mode does. Thanks to @splitsec2 (#2669).

## [v4.1.51] - 2026-10-21

### Changed

- **The docs site at [wiki.calibrewebnextgen.com](https://wiki.calibrewebnextgen.com) is current again and linked from the README.** It now updates alongside the GitHub wiki whenever the guides change, and the progress charts on its home page load from the site itself and follow its light and dark theme switch.

- **Filing a bug on GitHub now walks you through a short form.** It asks for your version, how you run Calibre-Web-NextGen, where the problem happens, your browser or device and the logs, and only the description and the version are required. The Help menu's report link still opens an issue with your version, page and browser already filled in. The new issue page also links to Q&A, Discord and private security reporting, and the project now has a code of conduct.

- **The README opens with a progress tracker and reads faster.** Two charts above the table of contents show pull requests open and closed over time, and how each fix delivered to someone landed: happy, not fixed, or no reply. Every verdict, the rule it follows and the quote behind it are in `docs/progress-tracker/`. The rest of the README is shorter and leads each section with what to do; runtime path overrides and Calibre plugin internals moved to their own pages under `docs/`.

### Fixed

- **More than one user can now be created without an email address.** Previously the first account without an email worked and the second failed with "An account already exists for this email or name", because a blank email was stored as an empty value that the unique constraint treated as taken. A blank email is now stored as "no email", and existing installs are corrected automatically at startup. Reported by @bcsteeve, fixed by @sgreadly in #2672.

- **Scheduled jobs no longer log two lines every 5 seconds.** With book sources (acquisition) enabled, every run of the import queue job was logged as "Running job" and "executed successfully", burying real messages and growing the log files. Successful scheduled runs are now quiet at the default log level; failed or missed runs are still logged, and the DEBUG log level shows every run. Reported and fixed by @sgreadly in #2673 and #2674.

## [v4.1.50] - 2026-10-20

### Added

- **A square SVG of the app icon for dashboards.** Homepage, Heimdall and similar dashboards can use `/static/CalibreWebNextgen-square.svg`, which loads without signing in. Contributed by @Retrograde-i486 in #2616.

### Fixed

- **Switching versions no longer deletes settings.** On every start the app removed any setting it didn't recognise from its settings database, so moving to an older version (or trying a newer one and coming back) erased whatever you had set for options that version doesn't have. Those settings are now left alone and come back when you return to a version that uses them. #2549.

- **The book page shows the publication date you saved.** In time zones west of UTC (the Americas) it showed the day before, and a year-only date showed as 31 December of the previous year. Reported by @gueland in #2634.

- **Metadata filled in by automatic fetch is now written into the book file.** When fetch on ingest changed only text fields (description, publisher, published date, rating and the others it can set), the change was saved to the library but never queued for the file, so with enforcement on the file kept its old metadata, and the book was not marked as changed for a Kobo that had already synced it. A fetched cover already did both. Text changes now do the same. Contributed by @splitsec2 in #2612.

- **Simplified Chinese stays translated across the interface.** Complete 2,934 previously empty or fuzzy entries, including reading states, account settings, and book-source messages, and incorporate the first proofreading pass. Existing confirmed translations remain unchanged. Contributed by @jkluiopopop in #2604.

## [v4.1.49] - 2026-10-19

### Added

- **Choose how each KOReader sleep-screen image fits its device.** Image fit offers Automatic, Fill the screen and Show the whole image. Automatic fills the screen when only a thin edge would be cropped; the other choices always fill with an even crop or show the whole image on white. Changing the choice shows it at once, updates the preview and applies on the next sync, without uploading the image again.

### Changed

- **Kobo annotation requests no longer re-inspect the database schema every time.** The Stage 0 capability check now remembers its answer per database and re-checks only when SQLite reports a schema change (a migration, or a dropped trigger or index), so busy Kobo sync paths skip dozens of introspection queries per request while still failing closed if the schema regresses. Closes #2547.

### Fixed

- **A checkout installs on Windows without a C compiler.** `pip install .` failed on Windows because python-ldap has no Windows wheels and has to be built from source. python-ldap and Flask-SimpleLDAP are now skipped on Windows, where the app already runs with LDAP login turned off; Linux, macOS and the Docker image install them as before, so LDAP login keeps working there. Reported by @Rol3333 in #2342, with the platform-marker approach; tests from @theluckystrike's #2583.

- **The KOReader sync tables get their cleanup rule even when an older install created them without one.** At startup the server checks that `kosync_progress` and `book_format_checksums` delete their rows along with the account or book they belong to. A table created with no such link at all was reported as fine, so progress and checksums for deleted accounts and books stayed behind for good. Those tables are now rebuilt with the link on the first start after updating, which also clears rows whose account or book no longer exists. If the check cannot read the schema, it now logs the reason and leaves the table alone instead of calling it healthy, and a rebuild that fails part-way is rolled back rather than left for the next write to save. (#2548)

- **Kobo sync no longer fails with "database is locked" on books with a Kobo-reported position.** A position the device reports as `<id>!OEBPS!chapter.xhtml` was treated as a vanished chapter and re-placed by fraction on every sync; the uncommitted rewrite failed the sync and left every request erroring until restart. Positions in that form are now matched against the book's chapters and left alone. Reported by @johan-autohome in #2602, with the fix from their #2603.

- **KOReader sleep screens no longer show thin white bands when the image is nearly the screen's shape.** An image that would leave a thin band above and below (or at the sides) is now zoomed just enough to fill the screen, cropping evenly and never stretching. An image far from the screen's shape, where a zoom would cut off more than a tenth of it, is still shown whole on white. Sleep screens set before this update are redone on the device's next sync, with no re-upload; a device whose image comes out the same downloads nothing new.

## [v4.1.48] - 2026-10-18

### Added

- **Browse built-in tags as a hierarchy.** The New UI, Classic Tags and OPDS honor Calibre’s Tags hierarchy preference. Parent tag groups include their descendants, with distinct counts and the reader’s normal visibility restrictions. Exact tag maintenance remains available through All tags; OPDS parents offer an explicit entry for all books in the tag group.

- **Table view supports selecting books and bulk editing.** Enter **Select**, use row checkboxes or Shift-click a range, and use **Select all** to include matching books beyond the loaded rows. The same permission-aware actions as the library grid are available, including metadata editing and personal-library removal. Failed books remain selected for retry; sorting, changing readers, library mode or permissions clears selection. Requested in #2266, with the Shift-click suggestion from @JoschD.

- **Configurable filenames for books emailed to an eReader.** Administrators can set a metadata-based filename template for books emailed to an eReader, including Kindle. Both email settings forms support series numbers, safe names and a blank option that keeps the existing filename; conversion and filename-based sync use the same outgoing name. (#2442)

- **Choose a sleep-screen image for each KOReader reader from Devices.** Set, preview, replace or remove a JPEG or PNG, with French and Dutch controls. CWNG prepares a clean grayscale image fitted to the reader's reported screen size, and the updated CWNG plugin applies it on the next online or manual sync. Removal restores the exact KOReader preferences saved before the first image. Supported readers are KOReader on Kindle and Kobo; the native Kindle lock screen remains unchanged.

- **Catalan is available as an interface language.** Adds a complete Catalan translation for the classic and new interfaces.

- **Choose which books each KOReader device keeps.** On the Devices page, use the account setting, all visible books, My Library, or selected shelves. A shelf selected for one device does not change another device's books. If a selected shelf disappears, remaining selected shelves stay in use; when none remains, the device uses the account setting and the page explains why. Kobo sync continues to use its account setting in this release.

- **Choose the books each Kobo keeps from Devices.** Kobo rows now offer the same account, library and shelf choices as KOReader. Each Kobo removes only its own delivered books when they leave its scope, including archived, hidden and no-longer-visible books.

### Changed

- **Send books to an e-reader from the book page.** The New UI shows a labelled Send to e-reader button beside Read now for eligible readers. It opens the existing format and recipient form, and the gear menu still works. Drafts and delivery feedback stay with the book that opened the form; recipient suggestions follow current permissions. (#2367)

- **The Discover source picker now sits behind a gear button (#2531).** The library's Discover strip no longer shows the source dropdown every time you open it. Click the gear next to Shuffle to change the source; the picker closes once you save. It still opens by itself when your saved source is gone or can't be loaded, so you can pick another. Thanks @magdalar.

- **Examples and comments use neutral placeholders.** Sample names, hostnames
  and private addresses in code comments and fixtures now use generic names and
  documentation addresses. Nothing changes in how the app behaves.

- **Source installs need Flask 3.1 or newer.** Upload size limits for reader fonts and sleep-screen images rely on per-request limits added in Flask 3.1. The Docker image already ships Flask 3.1.

- **Removed unused duplicate stats-dashboard queries.** `scripts/cwa_db.py` had a
  second, never-run copy of the activity heatmap, reading-pace and format queries.
  Only that copy is gone. The dashboard shows the same numbers as before (#2545).

- **Kobo devices can be given their own place and read status.** With **Share my place** off, each Kobo keeps its own reading. Tick the box in **Account → Devices** to share the latest place and status with your other checked devices.

- **Checked Kobos can open at KOReader's exact place**, including a move back, when they hold the current KEPUB and the books align. Otherwise they retain their existing Location with the shared percentage; opening and closing there does not rewind other devices or undo Finished status. Real Kobo reading, including backward moves, reaches KOReader. These behaviours apply to devices with **Share my place** on.

- **Exact Kobo places require download proof for the current KEPUB.** A queued restore is not proof that the book was downloaded. Missing or unreadable books use the guarded fallback; a Kobo with no held Location receives no shared bookmark, and its first opening does not rewind other devices. Unresolved Kobo requests retain the native Kobo Location. These behaviours apply to devices with **Share my place** on.

- **Kobo download proof requires gevent to send a complete, non-empty full GET body matching its declared byte count.** Tornado, empty files, HEAD requests, byte ranges, interrupted or short downloads, streams without Content-Length, and delegated file transfers leave exact delivery unproven, while annotation restoration keeps its existing behaviour. Download proof is recorded for every full KEPUB download, whatever the switch says; exact delivery requires **Share my place** on.

- **KOReader devices can keep their own place and read status.** With **Share my place** off, a paired device resumes its own reading. Tick the box in **Account → Devices** to share the latest place and status with your other checked devices.

- **Place sharing is now a choice for each device.** Every device starts with **Share my place** off, including your existing devices and the web reader. Each keeps its own place and read status. To share again, open **Account → Devices** and tick **Share my place** on each device you want to sync.

- **Each device gets back only its own highlights from CWNG.** When CWNG sends highlights to an e-reader, it now sends only the ones made on that device, not ones from the web reader or your other devices. Every device's highlights and notes still show together in the web reader, labelled by device. Older highlights without a recorded device remain available to readers of their original kind.

- **Kobo's own cloud sync can still share highlights between Kobos for a while.** Until CWNG has fully imported a book's highlights from your Kobo, CWNG passes that book's highlights through from Kobo's cloud, so a highlight made on another Kobo signed in to the same Kobo account can still appear.

- **KOReader needs the paired CWNG plugin for per-device control and device-only highlights.** A Kobo synced to CWNG also supports per-device control. E-readers that CWNG cannot identify keep their existing sync behaviour.

- **Administrators can temporarily restore the previous place and read-status sync behaviour with `CWNG_SHARE_PLACE_GATES=0`.** This emergency switch leaves device-only highlights in effect.

- **The web reader joins Share my place.** An unchecked web reader keeps its own place and read status; a checked web reader shares the latest place, including a move back, and resumes at a newer exact shared place. Web-reader EPUB places can reach a Kobo exactly when the books align and the Kobo has proven its current KEPUB download. The Devices page lists the account's web reader and shows a sharing control for each device.

- **Each device has its own Share my place choice and read status.** The setting starts off for every device, including existing ones. The Devices page lets you choose which readers share their latest place and status.

### Fixed

- **Updated covers appear when returning to the library.** Shared or private cover changes now refresh cached lists, including custom-column pages and books on earlier loaded catalogue pages. Successful refreshes preserve the loaded pages, card order and scroll position, while respecting the reader's private cover choice. If the cover cannot be reread, only its affected saved catalogue resets so it can load again. Completes the client refresh portion of #1126, requested by @chloeroform in #989.

- **The KOReader Library page fills in while the first sync adds your books (#2329).** During a first fill it said "Your books appear here after the first sync" until the very end, even though covers were being added the whole time, and then filled in all at once. Books now appear in batches as they are added. Thanks @magdalar.

- **French settings fit phone screens.** The ingest folder settings save button wraps long translated labels without widening the administrator page or clipping its text.

- **Translated administrator fields fit their columns.** Native font selectors shrink to their settings-grid width in Safari and WebKit, including French options with long names.

- **Shelves show their first letters again on the collapsed sidebar (#2536).** Since v4.1.44 the narrow desktop sidebar showed an empty slot for each shelf. Each shelf now shows the start of its name there again, and the full name when the sidebar opens. Thanks @darkmatterpelican.

- **PDF links to a page open on that page (#2537).** A reader URL like `/app/view/<id>/pdf#page=12` opened the book on page 1, because the new UI dropped the `#…` part before starting the PDF viewer. The viewer now gets it, so bookmarked pages work, along with the other PDF.js options such as `#zoom=page-width` and `#search=word`. Changing the `#page=` in the address bar while the book is open also moves the viewer. Thanks @darkmatterpelican.

- **An import that can't tell which book it added now fails instead of changing a different book.** When Calibre reported no id for a newly added book, the importer picked the most recently changed book in the library, which could be one someone had just edited, and gave it this import's fetched metadata, generated cover, auto-send to Kindle and "Recently Added" date. It now stops, logs why, and keeps the source file. A kept original format is also no longer attached to the newest book when an import was skipped. ([#2544](https://github.com/new-usemame/Calibre-Web-NextGen/issues/2544))

- **Changing only the letter case of a title no longer deletes the book file.** On a case-insensitive library disk (default macOS APFS bind-mounted into the container, NTFS, exFAT, SMB), editing "The Folk of the Air trilogy" to "The Folk of the Air Trilogy" (by hand or by applying fetched metadata) treated the book's own file as a stale copy in the way and removed it, so the book kept its format listed but downloads returned 404. The book now keeps its file and downloads keep working; the folder and file take the new case where the disk allows a case-only rename (through a Docker Desktop bind mount the names on disk can keep the old case, which that disk treats as the same name). A genuinely different file at the destination is still replaced as before. Thanks to @jg120a for the report and the diagnosis.

- **A Kobo sync no longer fails with "database is locked" when a library task is holding `app.db` (#2562, #2606).** While the KEPUB backfill or package repair sweep was running, a sync could build its whole response and then fail on its last write, so the Kobo showed "Sync Failed" and nothing arrived. That write is now best-effort: the sync waits a few seconds, then delivers the response anyway, and the next sync delivers again whatever could not be recorded. Waiting no longer pauses other people's requests. Thanks to @eeksock for the diagnosis and the fix, and to @branpg for the report.

- **Volumes of one work no longer look like the same book in the KOReader library.** Books whose titles are the same for their first 42 characters and differ only later, such as "Main Title: Subtitle, Volume I: ..." and "... Volume II: ...", were given the same file name on the device, apart from the book number at the end, so a device that lists a file by its name showed both as one title. The device file name now carries the title past that point (a very long title is still cut, at about 180 bytes), with the author as before. Books whose titles are not that long keep the file name they already have, and a book whose name does change is renamed in place on the device with its reading position and notes kept, including on a device set to match books by file name. Fixes #2565.

- **Large Kobo downloads with embedded metadata now start right away.** Updating metadata or a personal cover copies the rest of the book without recompressing it.

- **Convert Library sends an epub straight to kepubify.** With kepub as the target format, every epub was first run through ebook-convert epub to epub because the format check compared ".epub" to "epub". That was slower, was one more step that could fail, and gave books without a cover a generated cover and title page. Epubs now go straight to kepubify, as they already did on ingest, so the kepub keeps the original book as it is. When converting another format to epub first does fail, the Convert Library log now includes the tool's own output.

- **Previously imported highlights from another device are cleaned up on KOReader.** A successful annotation sync removes a local imported highlight only when its saved server origin proves it came from another device. Locally created or unproven highlights stay, and server notes, highlights and reading positions are kept.

- **Keep each Kobo’s saved place, highlights and notes through removal.** Removal acknowledgements keep other devices’ deliveries and reading journals. A known re-download restores the device’s own saved place, unless a newer shared place wins. Reading activity without a later annotation upload holds removal for three eligible syncs, then logs a warning and removes it on the fourth. Permanent deletion retains only minimal UUID-bound capture evidence until acknowledgement; its existing content purge still applies.

- **A Kobo's first report for a book is kept whole.** A Kobo's first sync of a book no longer loses a Finished. Opening a book on a Kobo for the first time no longer loses its read status or its clock: the server's empty reading-state rows used to be stamped with the server's own time, which counted as newer than the Kobo's report, so a "Finished" from that first sync was dropped, the Kobo was sent the server's clock instead of its own, and a second device's later update could be rejected. Empty rows now count as holding nothing until a device reports. Recently read now orders Kobo books by when they synced, the same as KOReader and the web reader, so a Kobo with a wrong clock no longer sinks or pins them.

- **Kobo exact resume allows time for cold alignment.** With Share my place on, a proven Kobo place can open the web reader exactly even when the alignment cache is cold. This conversion has a bounded 250 ms default wait; stalled conversions still return the percentage offer. An explicit `CWA_KOBO_RESUME_TIMEOUT_SECONDS` overrides the default.

- **The web reader now opens at a Kobo's exact place with Share my place on.** A newer Kobo place uses the book proven to have been downloaded to that Kobo; when an exact match cannot be established, the percentage offer remains available.

  Books downloaded to a Kobo before this kind of download record existed keep getting the percentage offer until they're downloaded again.

- **Data left behind by users deleted before v4.1.45 is now cleaned up.** Before v4.1.45, deleting a user left the account's e-readers and browsers (names, identities, storage snapshots), KOReader reading positions and magic shelves in the server's database. Since v4.1.45, deleting a user removes them, and now the server also clears what earlier deletions left behind each time it starts. Other accounts' data is not touched (#2563).

- **An identified KOReader device cannot change or remove another device's highlights.** Copies left on the device from earlier syncs leave their owner's highlights and notes unchanged.

- **Open without saving progress keeps your reading status unchanged**, including when the web reader has Share my place turned on.

- **The web reader keeps your place private if CWNG cannot register it.** If CWNG temporarily cannot register the web reader, its reading place stays private while Hardcover progress updates continue as they do for an unchecked web reader.

- **A web-reader place kept private no longer reaches KOReader.** After "Read from here", a later save from the web reader at the same percentage as the place it last shared could give KOReader that private spot as its exact place. Leaving the reader within a second of "Read from here" could also share the place. KOReader now gets an exact place only for the web reader's place that was actually shared, and the reader keeps the choice when it closes.

- **With Share my place on, the web reader resumes from the account's own web reader.** An account with old web-reader entries could reopen a book at the web reader's older place instead of a newer place shared from another device.

### Security

- **Classic shelf names and rule-preview values remain literal text.** Ordinary shelf page titles and ordering headings preserve names containing markup-looking characters. Rule previews display matching book titles and error messages as text while retaining the same counts, controls and saved data.

## [v4.1.47] - 2026-10-09

### Changed

- **Opening a book without saving progress is one tap from the book page.**
  In the New UI it is now a button (glasses icon) next to **Read now** instead
  of an entry in the settings menu. The "Progress is not being saved" notice is
  gone from every reader, so it no longer covers the reader controls. Thanks
  to @darkmatterpelican and @Zackssmith (#2223).

- **The Slovak interface is fully translated again.** The 703 strings added
  since the last Slovak update — book sources and download clients, reading
  status, private reviews and ratings, reader fonts, ingest folder labels,
  the content server settings and the statistics dashboards — now appear in
  Slovak instead of English. Contributed by @misko903.

### Fixed

- **A finished conversion now says it finished.** Converting a format from the
  book page's Files section shows "EPUB is ready" (or the converter's error)
  when the task ends and adds the new format to the file list, without a page
  refresh. The server log also records each successful conversion, so it no
  longer stops at "starting conversion" and looks stalled.

- **Covers now actually stay in the browser cache between library visits (#2386).** v4.1.46 stopped sending covers as "don't store", but with "Remember me" on, the login cookie was rewritten on every response, and the classic sidebar's shelf counts were stored in that cookie too. A browser only reuses a cached cover while the cookie it was saved with still matches, so each new visit downloaded every cover again. The login cookie now changes only when the session itself changes, or when it is past half its lifetime, so staying signed in works as before. Shelf counts are cached on the server instead. Thanks @Dirk71 for testing v4.1.46 and reporting that it hadn't helped.

- **Buttons work again on pages whose translation contains an apostrophe.**
  A quote in a translated message ended the JavaScript string it was written
  into, so the browser skipped the page's whole script. In French and Italian
  this left the Hardcover match review buttons (Select, Reject, Skip) and the
  EPUB Fixer doing nothing, and broke cancelling scheduled tasks (French) and
  saving a shelf's order (Italian). Every translated string in page scripts is
  now encoded safely. Thanks to @lguerard (#2503).

- **Metadata edits are embedded into book files again when the library is on a network share with root squash.** After an edit, the metadata enforcer ran as root, which an NFS export typically maps to an unprivileged user, so calibredb could not open the library and every edit logged `Failed to enforce metadata ... exit status 1`. The enforcer now runs as the app user, like the ingest service and the web app, and when calibredb fails the log line now ends with calibredb's own error (for example the `PermissionError`) instead of only the exit status. Edits were always saved to the database; only the copy embedded in the book file (and so in the KEPUB served to a Kobo) was missing. Books edited while this was failing are only repaired by saving them again, or by running "Enforce All" from the admin page. Reported and fixed by @sgreadly.

- **Log lines are no longer lost when a log rotation fails partway on newer
  Python.** If the log directory stops being writable in the middle of a
  rotation, the line being written still reaches the log through the shared
  output, as it already did on older Python releases. Python 3.13.16 changed
  where that error is handled, which silently dropped the line.

## [v4.1.46] - 2026-10-08

### Added

- **Open a series from a book card.** The series name and position below a book now link directly to its series page, while the book cover and title continue to open the book. Selection mode keeps its single select button. Reported in #1007.

- **Export filtered book lists:** Download all matching books as CSV or a one-book-per-line TXT list, with the same account visibility and filter rules. Spreadsheet exports protect formula-like text and report oversized lists instead of silently truncating them. Implements #1059.

- **Pause a book without losing your position.** Choose Did not finish or On hold on book pages in the New UI and Classic,
  preserving positions, highlights, notes, and reading history. Filter these
  personal states in the catalog, Advanced Search, magic shelves, and OPDS;
  automatic device progress keeps the paused choice until an explicit resume.
  Calibre boolean read columns retain their shared value when a book is paused.
  See [Reading status](docs/reading-status.md) for custom-column and device
  compatibility details. Closes #1081.

- **Large PDF conversion budgets.** Ingest allows time proportional to page count, with bounded counting and a 12-hour automatic ceiling. File-stability waits and original-file recovery retain their existing behavior.

- **Choose a shelf or smart shelf for Discover picks.** An account-specific source now applies to the New UI, Classic random previews and OPDS. Empty or unavailable sources keep the chooser accessible without reverting to the whole library. Requested by @chloeroform. (#1229)

- **Send readers to your own support destination.** Administrators can replace project reporting and donation links with a library support URL, or hide them without a replacement. Documentation and What's New remain available; admins retain project links. The setting covers Help, the Ko-fi prompt, and classic navigation. Existing installs retain their current links by default.

- **Match KOReader reading by filename.** An optional Advanced setting lets
  converted or metadata-edited sideloaded copies sync their progress and
  highlights when they keep the library or download filename. Binary matching
  remains the default, and downloaded-file verification still checks contents.
  Requested in #1444.

- **Tag imported books by folder.** Administrators can add ingest subfolder names to existing book tags or a compatible custom column, preserving current values. The first folder is used by default; including all nested folders is optional. (#1495)

- **Find ISBNs inside book files:** Metadata editors in the New UI and Classic can scan stored EPUB, PDF and text files, review ISBN-13 suggestions with context, and add a chosen ISBN to the form before saving. Suggested by @briffaantoine in #303; tracked in #1523.

- **Create and manage ordinary and smart shelves through matching overview and settings pages in the New UI.** Both editors offer sharing, owner-only device sync and account-specific OPDS visibility. Hidden built-in and shared smart shelves can be restored from the overview, and both sidebar lists can be collapsed independently.

- **Configured numeric and date custom columns can sort compatible catalog, search, and table views.** Administrators choose the supported columns once, and unavailable values remain at the end of each list.

- **New UI readers can choose which enabled custom fields appear on cards and in the table, with personal display labels saved to their account.**

- **Open a book without saving progress.** Lookup mode keeps the current reading
  position and status unchanged while you inspect a book.

- **Remove a book from Currently Reading.** This clears only the active marker
  and keeps saved positions, history, and annotations. A later device sync can
  restore the marker because the device remains authoritative for its position.

- **Choose whether book details show the original imported filename.** The per-account setting defaults on to preserve today's display and syncs across the classic profile and New UI account page. Metadata editing keeps the filename visible for diagnosis.

- **Readers can keep personal book ratings.** Give every signed-in reader their own half-star book ratings in Classic and New UI. Your ratings drive Top Rated, rating filters and rating sorting without changing Calibre metadata. Keep a clearly labelled library score visible or hide it in your account; household averages include only readers who explicitly choose to share. Catalog and book details remain readable if the supplemental ratings lookup fails; rating controls report load and save errors.

- **Shift+click selects a run of books in the new UI.** In selection mode on the library, a shelf or a smart shelf, click one book and Shift+click another to select every book between them, as the classic book table allowed. Shift+clicking a book that is already selected deselects the run instead. Requested in #2266.

- **Select every book in the current library or shelf view.** The new UI can
  apply its existing bulk actions to all matching results, including books that
  have not been loaded into the grid yet. Views larger than 100,000 books must
  be narrowed before using Select all. Requested in #2268.

- **Choose the Literata reading font in either EPUB reader.** Contributed by @sgreadly.

- **Choose the starting body and display fonts for new accounts.** Administrators can set both presets in Admin → Configuration; accounts created afterward start with those choices, and each person can still change their fonts in Account settings. Existing profiles are left alone. The first-run Guest/admin records are created before saved configuration is loaded, so they keep the neutral built-in defaults. (#751)

- **Upload your own EPUB reading fonts once for everyone on your server.** Administrators can add TTF, OTF, WOFF or WOFF2 files in Reader fonts; both EPUB readers offer the new choices and remember each reader’s selection. Uploaded fonts survive upgrades in the configuration volume.

- **Private book reviews.** Readers can add, edit and delete a private review or note on a book’s detail page in both the New UI and Classic UI. Each account sees its own text, separate from the library’s shared Description. (#917)

- **Drag books from the New UI grid to sidebar shelves.** New UI grids let you drag a book, or the whole current selection, onto a writable sidebar shelf. The sidebar opens during the drag, phones have a dedicated touch handle, and the same handle opens an accessible shelf picker by tap or keyboard. Adds preserve existing memberships, report individual failures, and retry only failed books. The existing bulk shelf action also stops treating unrelated HTTP 409 errors as successful additions. Requested by @KucharczykL in #946.

- **Filter Authors and Series by book count:** Use an inclusive minimum together with name search to hide single-book entries or find larger collections. Filters reset when changing browse lists.

- **Bulk Edit metadata can remove tags.** It gains a third mode, **Remove these**: each selected book loses only the tags, authors, publishers or languages you name, and books without them are left untouched. On a tag's own page the selection bar also offers **Remove tag "…"** so you don't retype it. A bulk edit that the server rejects for a field (for example removing a book's only author) is now reported as failed instead of applied. (#1703, requested by @magdalar)

- **Calibre clients can use an optional managed content server alongside the web UI.**
  Disabled by default, with separate authenticated credentials or an explicit
  anonymous mode. NextGen routes supported Calibre operations through the
  service, pauses it while conversion/restore owns the library, reloads after
  quiet database changes, and stops repeated startup failures. Split libraries
  are refused for now. Based on @benjitobz’s contribution in #2210, with
  maintainer fixes for authentication, process ownership and lifecycle handling.

- **Browse custom columns in the New UI.** Calibre-configured trees show categories and descendant book counts; flat values such as Dewey classifications stay whole. Choose visible columns on your profile, shared by Classic, New UI and OPDS. Saved choices and previously visible Classic columns survive upgrades. Tree mode follows Calibre’s tag-browser hierarchy preference. Thanks to @Rol3333 for the original implementation in #2363.

- **Choose where a category’s books appear.** Place books after the complete list or inside the selected category. Picking another category starts on page one. Failed requests show an error with Try again; loading another category hides the previous category’s books until its response arrives.

- **Highlights, notes and bookmarks from word-based reading apps now sync with KOReader, the web reader and Kobo.** A KOSync client that keeps no KOReader or epub.js locator can send a highlight as its words plus the few words around them. The server finds the passage in the library EPUB, so KOReader on the same file and the web reader show it on the same words. Highlights made in KOReader, the web reader or on a Kobo come back to that client as words. A passage that cannot be found is kept, not guessed or dropped. Each app can delete only its own highlights. Words are exchanged only for accounts that may read or download the book. A Calibre book id works as the document key on these routes too.

- **Reading apps that keep your place as words now sync to the exact sentence.** A KOSync client that has no KOReader or epub.js locator, such as a speed reader or a text-to-speech player, can report its position as a percentage plus the words around it. The server finds those words in the library EPUB. KOReader on the same file and the web reader then open at that sentence. In the other direction, a Kobo, KOReader or web-reader position is returned to such a client as words. Words are exchanged only for accounts that may read or download the book. The client checks `GET /kosync/users/auth`, which now lists these server capabilities.

- **A Calibre book id works as a KOSync document key.** A client that downloaded a book over OPDS but kept no copy of the file can sync it by its book id. Only books the account may open are resolved. The progress then reaches the Kobo bookmark and the read status, as it does for a checksum-keyed push.

- **Generic OIDC can be deployed without writing provider secrets to the database.** Configure the `GENERIC_OAUTH_*` environment variables (or mount `GENERIC_OAUTH_CLIENT_SECRET_FILE`) to activate the provider, set endpoint and group/default-role policy, and keep the admin page read-only. Restart after rotating a mounted client-secret file.

- **Custom OPDS filenames:** OPDS downloads can use a configurable metadata filename template in both admin interfaces. Conditional separators let one template serve series and standalone books, and custom columns, stored author order and bounded string formatting are supported. Clearing the preference restores the existing filename behavior; web downloads and native Kobo sync retain their filenames. Thanks to @trallen for the original contribution in #2373.

- **Bulk "Add books" on shelves in the new UI:** The shelf page now has an "Add books" button that opens a searchable picker. Tick books across several searches, then add them all at once. Books already on the shelf are shown but disabled, and any that fail stay selected for retry. Matches the classic UI's shelf modal, backed by a new `GET /api/v1/shelves/<id>/available-books` endpoint.

- **You can now pull a book straight into your library from an online catalog, instead of downloading it and re-uploading it yourself.** An administrator adds an OPDS catalog — Project Gutenberg, Standard Ebooks, anything that speaks OPDS — under Admin → Book sources, tests it, and chooses who may use it. Those accounts get a **Find books** page: browse or search the catalog, pick an EPUB or PDF, and the book goes into the library here through the normal ingest path, with its metadata, credited to the account that asked for it. Downloading to your own device and importing are not the same thing, and this is the second one: the request finishes with a receipt naming the real book it created, and "Also add the book to My Library" puts it on your own shelf at the same moment. Requests wait for an administrator to approve them unless that account has been given auto-approve, and the page keeps showing you where each one has got to — waiting, downloading, imported, or failed with a reason you can act on. This is **off by default and changes nothing until an administrator turns it on**: no existing permission moves, no catalog is contacted, and accounts that have not been given access see no new page.

- **Choose individual books from completed downloads.** Downloads containing several EPUB/PDF books wait for an explicit choice. Request more books later; each follows the current approval policy and gets its own import receipt while the original client download and seeding remain untouched. Private candidate lists show filenames, formats and sizes, and changed files fail without importing a different book. (#2459)

- **Import completed MOBI books through your download client.** Administrators can opt each SABnzbd, NZBGet, qBittorrent or Transmission connection into completed ordinary DRM-free MOBI 6 books. The separate client and server format settings default closed; mixed bundles keep explicit selection, normal conversion and truthful actual-format receipts, with download-only retained MOBI when appropriate.

- **Book sources can use more existing download clients.** Connect NZBGet for Usenet, or qBittorrent and Transmission for torrent files and magnets. CWNG waits for the whole download to finish, copies the completed EPUB/PDF through normal ingest, and leaves the client’s files and seeding policy intact. Setup checks credentials, category/label, mapped folders and trusted tracker origins. Requests remain off by default and require administrator grants.

- **Busy download clients and final-directory moves no longer strand requests.** Polling uses scoped response limits; completed peer downloads survive tracker errors, successful NZBGet PAR repair and script warnings can import, and final-directory moves wait without resubmitting. Prowlarr-style descriptor redirects to magnets are validated before client submission.

- **Request direct DRM-free MOBI 6 books from explicitly enabled shared OPDS catalogs.** Administrators can allow the format on individual catalogs; existing catalogs keep the option off. Requests use normal conversion and import settings, preserve actual source/stored hashes and return the resulting library record. Without conversion, MOBI can be downloaded but is not opened by the web reader. Download-client bundles remain EPUB/PDF.

- **Direct paired-topic hybrid magnets can import books through qualified qBittorrent with libtorrent 2.0.** CWNG preserves the exact original URI and checks usable client metadata plus both full original v1 and v2 hashes before inspecting completed files. Restart, uncertain acknowledgement and shared-request recovery retain the same attempt and pair. Existing torrents under either original identity refuse before submission. Incompatible clients refuse before submission and can be retried after an upgrade. Repeated/extra topics and HTTP links redirecting to this new form remain unsupported.

- **Import reviewed hybrid torrent books.** Self-consistent v1/v2 torrent files can use connected qBittorrent or Transmission clients and the normal EPUB/PDF import flow. Safe file views, padding and piece-layer roots are checked before submission; qBittorrent uses its engine-selected identity and unknown engines fail before upload with safe manual retry.

- **Pure-v2 torrent files can import books through qBittorrent with libtorrent 2.0.** Original metainfo and engine-selected IDs are preserved after bounded BEP52 path and piece-layer validation. Unsupported clients refuse before submission; qBittorrent requests can be retried after compatibility is restored. V1/hybrid files and v1 magnets keep their existing behavior. Pure-v2 magnets remain unsupported.

- **Search connected book catalogs together.** In Find books, choose All catalogs and enter a keyword. Results stay grouped by source so editions, languages and formats remain visible. Searches cover four catalogs at a time, with an explicit option to search the rest. A failed source has its own retry; catalogs without search remain available for browsing. Requests and pagination keep the selected source's identity.

- **Search your existing Usenet indexer and import a release through SABnzbd.** Book sources now supports Newznab/Torznab endpoints, with Prowlarr and Jackett presets, verified completed-folder mappings, durable download tracking, restart recovery, and normal ingest receipts. Administrators can edit or delete connections and reject pending requests. The feature remains off by default.

- **Direct pure-v2 magnet releases can import books through qBittorrent with libtorrent 2.0.** CWNG preserves the original single SHA-256 btmh URI, waits for usable client metadata, and compares the full reported digest before inspecting completed files. Restart, uncertain acknowledgement and shared-request recovery keep the original identity and submission attempt. Unsupported clients refuse before submission and can be retried after compatibility is restored. Dual-topic magnets and HTTP links redirecting to pure-v2 magnets remain unsupported; v1 magnets, v1 redirects and existing torrent files keep their behavior.

### Changed

- **View restrictions can use Boolean and enumeration custom columns.** Boolean restrictions distinguish Yes, No, and Undefined, and incompatible saved restrictions must be corrected before switching a column to Boolean.

- **OPDS search honors the authenticated reader’s restrictions.** Search no longer applies a different browser account’s policy or exposes denied custom-column values.

- **Book-card actions sit on the cover.** A compact Actions button reveals Read now, Edit, per-user favorite and read-status controls without adding a row below the metadata. It appears on hover or focus on desktop and remains reachable on touch screens, with a phone action sheet. Favorites, read filters and saved default views refresh after changes. Requested by @chloeroform and @darkmatterpelican in #1412.

- **Use exclusive library access with native Mac Calibre and Docker Desktop.** Stop the NextGen container before opening its host-bind-mounted library in Mac Calibre or native `calibredb`, then fully quit Calibre before restarting the container. The desktop compatibility flags do not protect simultaneous writes across this boundary. Clarifies the setup advice while the exact ingest crash reported in #1572 remains under investigation.

- **Custom date fields use their stored calendar day.** List and book-detail APIs return date-only values and `null` for Calibre's empty-date sentinel, including custom dates outside the sort allowlist. Cards and book detail omit empty dates; New UI and Classic tables leave the value empty. The shared resolver applies calendar-day ordering to Magic Shelves too: hidden clock components do not reorder equal days, and empty dates stay last in both directions.

- **Classic custom fields leave NULL relationship values blank across datatypes.** Non-null zero, false and literal text `None` remain; stock Calibre custom-date storage rejects a literal NULL row.

- **The library's View settings menu now holds Export and a switch for the shelf drag handles** (#2475, asked for by @kanjieater). Export CSV / Export TXT moved from the toolbar into the gear menu on the library page; filtered views without the gear keep it in the toolbar. "Show shelf drag handles" hides the grip under each card; cards still drag onto a shelf, and selecting books plus "Add to shelf" still works. The grip stays on by default because it is the drag path on touch screens and the keyboard route to the shelf picker. The choice follows your account.

- **Keep writable cache with persistent configuration.** The general cache
  defaults to `/config/cache` in Docker instead of the application tree.
  Explicit `CACHE_DIR` settings and existing thumbnail storage stay unchanged;
  disposable general cache entries regenerate without deleting the old cache.
  Completes the remaining cache part of #995.

- **Safer first Kobo sync:** New accounts sync only selected shelves by default, with account-page guidance for choosing books or enabling whole-library sync. Existing accounts retain their previous sync setting.

### Fixed

- **Nordic readers see their own alphabet in catalog sorts and letter filters.** Swedish/Finnish Å, Ä and Ö and Danish/Norwegian Æ, Ø and Å appear after Z across the New UI, Classic catalog/table and OPDS. Sorting follows each reader's language even on reused database connections. OPDS letter pages also stop repeating their boundary entry. Other languages keep the existing accent and non-Latin policies. Requested by @chloeroform in #521 and tracked in #1050.

- **ACSM fulfillment uses Calibre import hooks.** Tickets now run installed Calibre import plugins before EPUB/PDF ingest,
  preserving the original ticket and guarded source receipts. Auto-Convert
  applies to the fulfilled book; missing or failed plugins keep the ticket in
  failed books and do not create a raw ACSM library entry. Requires an enabled,
  configured ACSM input plugin supplied by the administrator. Addresses #1228.

- **Conversion choices now match the Calibre installation that will run the job.** The editor lists only formats its installed input and output plugins report, including explicitly enabled user-installed formats such as KFX. Classic and SPA conversion requests both validate against that same capability list; if the local capability probe is unavailable, Calibre formats are hidden instead of being guessed. The separate EPUB-to-KEPUB option remains available when `kepubify` is configured.

- **Smart shelves keep the same name across both interfaces, OPDS, statistics and sync settings.** Classic uses the existing localized Smart shelves term, matching the New UI. A short note explains the older Magic Shelves name; saved rules, API routes, statistics event keys and sync settings retain their identifiers. Updated labels and help ship with all 28 translations. Reported by Aoife in #1498. Classic rule selectors have accessible names, and quick-pick icons work with the keyboard. Password-strength messages fall back to a shipped locale without requesting missing language files.

- **Tags keep the same name when you move between editing, browsing and OPDS.** Classic navigation, book tables, tag pages (including the theme’s painted desktop heading) and library counts now use the existing Tags terminology, matching the New UI and metadata editor. Each locale keeps its translated field name, including Dutch Labels; OPDS and the New UI statistics count use it too. Reported by @chloeroform in #1511.

- **Kindle EPUB Fixer removes Amazon conversion markers without deleting book content.** The invalid `data-AmznRemoved` attribute is removed from parsed markup while its element, text, formatting and other attributes stay intact. XML charset tags and BOM declarations are preserved during the same fixer run. Thanks to @sltvtr for reporting #1528.

- **Single-book EPUB repairs enforce administrator and CSRF permissions.** The manual repair endpoint now uses the same administrator boundary as the EPUB Fixer service and accepts the token sent by its existing page.

- **Manual EPUB Fixer runs save their repair history successfully.** Single-book runs no longer stop with a SQLite path error after rewriting the book, and repeat runs record that no repairs were needed.

- **Go to note keeps the revealed footnote text on screen with enlarged reader text.** The web reader expands a publisher-hidden note before measuring its destination, so the later pagination update does not return the reader to an earlier page. This adjacent #2255 regression was found while verifying the Kindle repair integration.

- **Bare-metal services no longer write each application log record twice when stdout is redirected to the configured log file.** Shared file sinks use one rotating writer, including symlink, hardlink and fallback paths. Separate stdout and file outputs retain both Docker logs and the administrator log viewer. (#1613, reported by @Thovi98)

- **Unsupported smart-shelf rules remain visible in the New UI.** See their saved field, operator and value, keep them on name-only saves, or remove individual rules without losing surrounding groups. Shelves containing only unavailable rules retain their saved tree when opened. JSON values keep their original types, and removal stays beside the field heading on phones. Reported by @alva-seal in #1617.

- **Sharing your own shelves no longer requires permission to edit everyone’s public shelves.** Administrators can disable the new, default-on sharing permission per account. Newly created smart shelves appear in navigation immediately, and another user’s shelf editor cannot change the owner’s device-sync mark.

- **A long series name no longer hides which book in the series it is.** On the library grid, a series name too long for the card was cut off together with the book's number, so a card read "The Stormlight Archive Chroni…" and you had to open it to see it was book 4. Now only the name is shortened and the number stays beside it ("The Stormlight Arch… #4"), in every language's wording. Hovering the line shows the full name. Reported by @magdalar in #2051.

- **Windows and macOS processor names no longer cause a false architecture warning.** Recognize AMD64/ARM64 and arm64 as the existing supported 64-bit CPU families, while retaining warnings for other architectures. (#2232, reported by @Rol3333)

- **New UI EPUB footnotes follow their publisher's hiding and reveal styles.** Declared namespace selectors now work in linked and inline book styles, and **Go to note** reveals the destination in the same or another chapter. Long note popups can also be reached and scrolled with the keyboard. Link targets also follow the visible page at larger text sizes instead of creating invisible keyboard stops in later columns. Ordinary asides retain the book's styling. Reported by @futsiang76 in #2255.

- **Author, series, tag and publisher book-count badges remain readable in the light theme.** Small tinted badges use the palette’s accessible text color.

- **KOReader stays responsive while Library mode loads your book list.** Turning Library mode on with a large library fetched the whole book list, and worked out what to add, without letting KOReader read a tap, so Android showed "KOReader isn't responding" and switching tabs during the first fill did the same. The list now comes in small pages with a pause for input between each, and a notice shows how far the list and the first fill have got ("Adding books to your library: 120 of 800"). Update the plugin from your server after upgrading. Reported in #2329.

- **KOReader can pull back a position it saved itself.** After you clear KOReader's history on a device and reinstall the CWNG plugin, "Pull progress" answered "Latest progress is coming from this device" and left the book at the start, because that device was the last to save the position. Now a pull restores that position whenever the book has no position of its own on the device. That applies to a manual pull, to automatic sync when the book opens, and to pulling the whole library. If the book already has a different position on the device, a manual pull asks before going back to the one on the server, and automatic sync still leaves your local reading alone. Reported in #2380.

- **Covers load from the browser cache again instead of re-downloading on every visit (#2386).** Since the per-user library change, every cover was sent with `Cache-Control: private, no-store`, so opening the library fetched every thumbnail again. Covers whose URL carries their current version are cached by the browser again; covers that are still being generated, placeholder covers and catalog data keep revalidating. Thanks @Dirk71 for the network capture that pinned it down.

- **Automatic metadata fetch on ingest no longer fails on books whose rating your library already uses (#2435, @Godferdom).** When a provider returned a rating, the fetch tried to add a second copy of that rating value, the save failed with `UNIQUE constraint failed: ratings.rating`, and every provider after it failed too, so the new book got no metadata at all. The fetch now reuses the existing rating, and one provider's failed save no longer breaks the ones after it. With Smart Metadata Application off, changing one book's rating also no longer changes the rating of every other book that had the same value.

- **Renaming an account to a different letter case works.** Changing a username from `myname` to `MyName` (or an email address only in case) no longer fails with "This username is already taken", and a rejected user edit now shows its message on the page instead of a server error. Thanks @Godferdom (#2437).

- **Kobo sync no longer fails with a server error when a reading position carries a time zone.** Since v4.1.45 some libraries hit `can't compare offset-naive and offset-aware datetimes` on every sync. The sync now puts every reading-state, shelf and archive time on the same UTC basis before advancing its cursor. ([#2457](https://github.com/new-usemame/Calibre-Web-NextGen/issues/2457))

- **Automatic metadata no longer applies the next volume of a numbered series, and books with an "Unknown" author get filled in again (#2479, reported and designed by @splitsec2).** The title check counted "One Piece, Vol. 12" and "Vol. 13" as the same book (0.94 similar, same author), so a fetch could apply the neighbouring volume's title, description and cover. Titles whose volume numbers or years differ now never match, while "Vol. 12", "Volume 12" and "ONE PIECE 12" still do. Separately, Calibre's "Unknown" placeholder was treated as a real author that disagreed with every result, so a freshly added book with no author never received metadata unless its ISBN matched.

- **Books whose chapters open with a commented-out XML declaration no longer show blank pages on a Kobo.** Some EPUBs start a chapter with `<!--?xml version="1.0" encoding="utf-8"?-->`. The Kindle EPUB Fixer didn't recognise that as a declaration, added a real one and left the comment in place; kepubify then rewrote the comment into a second declaration, so the KEPUB wasn't valid XML. kepubify turns every such comment into a declaration, wherever it sits in the chapter, so the fixer now removes all of them. Running the EPUB Fixer again on a book stored by an earlier version repairs its EPUB; convert that book to KEPUB again (or re-ingest it) to replace the broken KEPUB. Reported and fixed by @sgreadly in #2506 / #2507.

- **A large library no longer delays startup while CWNG looks for half-written covers (#2509).** The crash-recovery cleanup for interrupted cover saves used to read every book folder before the web server started; on a 129,000-book library on ZFS that kept the server down for about 36 minutes after a restart. Each cover save now records where its temporary file is, so startup removes only the ones a crash actually left behind. Leftovers from earlier versions are cleaned once, in the background, after the server is up, and that sweep never touches a cover being saved.

- **Non-root container startup:** Fresh containers started with an explicit non-root UID now complete setup for the default library mount. Runtime directories use the running user, and the image provides its intended ImageMagick policy before startup.

- **Classic metadata and search controls have clear accessible names.** The Author field, icon actions, bulk-edit fields and custom date ranges have associated or contextual labels. Localized date displays stay out of keyboard navigation and reveal the editable value while typing. Rich-text breadcrumb buttons retain block selection with supported ARIA.

  Classic rich-text comments also initialize and reinitialize without unload-policy errors when Chromium denies the deprecated unload event. The iframe selector cache now resets on pagehide, while form submission and the separate unsaved-edit lifecycle remain unchanged.

- **Classic page verification:** browser checks now run for Classic template and static-file changes, and those changes are tested in a complete current image instead of an older backend with a partial overlay.

- **Calibre Web Companion 2.3.1 and other apps that sign in by reading the login page can sign in again.** Since the new web app became the default, opening `/login` the way these apps do landed on the new app's page, which had no CSRF token, so they stopped with "CSRF token not found". The page now carries the token in the standard `<meta name="csrf-token">` tag. Companion 2.3.3 already works around this on its side; this fixes it for builds that haven't updated yet, such as the current F-Droid release.

- **Convert Library and ingest no longer delete each other's files.** Both worked in the same temp conversion directory, which ingest cleared after every book and Convert Library emptied after every book, so a Convert Library run during an ingest could delete the book the other was converting. Convert Library now works in its own folder inside that directory, ingest leaves that folder alone, and cancelling Convert Library removes only its own folder. Thanks @splitsec2 (#2425).

- **Convert Library starts again after a run was killed.** A run stopped by the OOM killer or a SIGKILL left its lock behind, and every later run said it was already running until the container restarted. The lock now records the run's PID, and a lock whose run is gone is cleared. Thanks @splitsec2 (#2424).

- **Cancelling Convert Library stops the conversion that was running.** Cancel stopped the script but left the current ebook-convert or kepubify going in the background. It is now stopped too.

- **The EPUB Fixer starts again after a run was killed.** Its lock had the same problem; it now records the PID too, and a lock whose run is gone is cleared.

- **Higher-resolution Kindle covers:** The cover picker and cover-resolution upgrade now try Amazon's original `MAIN._SCRM_` image before the existing `SL2000` variant. This matches the higher-resolution image used by Calibre's Kindle High-res Covers plugin while keeping the prior image available as a fallback and preserving the Amazon-CDN kill switch.

- **EPUB stylesheet text keeps the correct encoding after Kindle repair.** When the fixer writes a stylesheet in UTF-8, its leading CSS encoding declaration now agrees with those bytes. Accented generated text stays readable; repeated repairs leave an already-correct book unchanged.

- **Changing the value of an identifier a book already has is saved now.** Correcting an ISBN or a hardcover-id in the book editor used to look successful and show the new value, but reloading the book brought the old one back. Adding and removing identifiers already worked; only changing the value of one that was already there was lost. It now saves. (#2387, reported with the root cause by @garionjb)

- **An edit to a highlight from a KOReader device now advances its revision.** Before this, an edit pushed through the KOReader plugin left the highlight's revision unchanged, so another device comparing revisions could miss the edit.

- **Selecting text while a synced book opens no longer loses the selection.** When a book has a KOReader or Kobo position and no web-reader position, the New UI reader shows the start while it works out where that position is, then jumps there. If you selected text (or tapped a highlight) on that first page before the jump, the jump still happened and the highlight popup vanished under your finger. Now selecting text or tapping a highlight keeps you on that page, and the synced position is offered as "Resume at N% from another device" instead.

- **"Recently Added" and "Recent Publications" keep moving.** The built-in smart shelves stored the date the server started, so they stopped dropping older books. They now show the last 30 days and the last two years as time passes. Existing built-in shelves are upgraded once on startup; a date you set yourself is kept. A built-in shelf that syncs to a Kobo also keeps its date, so books don't disappear from the device; to switch it, edit the shelf and choose "In the past N days". Thanks @trallen (#2370).

- **Stats & Activity follows your account language.** Activity, Library, API and System tabs now translate charts, empty states, demo controls and history headings. Russian, French and Dutch draft text is included, and new messages are available to other translators. Chart totals, filters and CSV exports retain their existing meaning. Thanks to @standhaftsohnsergius for reporting #1173.

- **Requesting a book could silently retain a different edition with the same title and author.** Book sources now compare prepared file bytes before reusing an existing library record. Different files import separately, preserving the old book, annotations and reading position. New imports and in-progress recovery reinspect older metadata-only retention results; historical completed receipts stay unchanged.

- **Book sources could create a duplicate of an unchanged EPUB when only its ordinary package locator was serialized differently.** Requests now retain the original record, archive and reading state when the single-rootfile locator is equivalent and every publication resource is unchanged. Receipts preserve the new source hash and actual retained hash; ambiguous locators and changed editions stay separate.

- **Keep your original EPUB when only its ZIP packaging changes.** Requesting the same EPUB resources with different compression, order or timestamps now opens the existing book and preserves its files, highlights and reading position. Changed content still imports separately, and receipts record both the downloaded source and the bytes actually kept.

- **Browse localized OPDS 2 books and open publication details.** Standards-conformant title and author language maps now use your saved account locale. Open an advertised detail page explicitly before requesting its direct EPUB/PDF; summary cards keep that path available, and keyboard focus follows the selected results. Original edition bytes, languages, approvals and normal import receipts are preserved. Purchase and loan actions remain excluded. [#2463](https://github.com/new-usemame/Calibre-Web-NextGen/pull/2463)

- **Open OPDS 1 complete-entry details.** Choose an advertised book detail document to see its metadata and request its supported direct EPUB/PDF. The valid standalone Atom entry no longer fails as an unsupported feed or loops through its own self-link. Original edition bytes, account boundaries, approvals and normal import receipts are preserved.

- **Import supported v1 torrents with reviewed file metadata.** Valid EPUB/PDF torrents containing optional per-file SHA1 hints or single-file hidden/executable flags no longer fail before submission. Original torrent hashes are preserved; malformed piece totals, private flags and padding-only payloads are refused. [#2462](https://github.com/new-usemame/Calibre-Web-NextGen/pull/2462)

- **Find books links for accounts without access lead back to the library.** The missing classic-page fallback is no longer offered for this New UI tool.

### Security

- **Text someone else typed can no longer run as code on an admin's Tasks page.** With public registration on, a stranger could pick a username containing HTML and script; the queued registration email showed it on the admin's /tasks page as live markup. Converter error output, scheduled auto-send book titles and Hardcover shelf names reached the same table unescaped, and the "upcoming scheduled sends" tables on that page drew book titles and usernames as markup. All of them now show as plain text, and the deliberate link to the book in a task still works. The New UI's Tasks page now shows task names as readable text instead of raw `<a href=…>` and `&amp;` codes. Reported in #1076; first fix by @aguspatur22 (#2209).

- **Smart-shelf names and icons display as text in Classic headings and profile ordering.** Escape stored heading values and create profile display nodes as text, preventing shelf content from creating HTML elements. Activity history retains the shared statistics escaping helper already on main.

## [v4.1.45] - 2026-09-29

### Added

- **Magic Shelves can filter on when a book was last modified.** "Last
  Modified" now sits next to Date Added and Publication Date in the rule
  builder, in both the classic and the New UI, with the same options, including
  "in the last N days". A shelf of books updated in the last 30 days keeps
  moving on its own, which suits web serials and other books that are re-fetched
  as new chapters come out. Last Modified changes whenever a book's metadata,
  cover or files change, so a bulk edit or metadata fetch moves every book it
  touches into such a shelf. Custom date columns in the classic builder now get
  the same date-format hint and check as the built-in date fields. Thanks to
  @trallen. (#2364)

- **The New UI's Advanced search can filter on custom columns.** Every
  custom column you can see gets a field, the same ones the classic search
  has: a From/To range for numbers and dates, Yes/No/Empty for Yes/No
  columns, the column's own values for fixed lists, a star count for ratings,
  and "contains" for text. The criteria stay in the page address and in a
  saved default library view. Reported in #2365.

- **Book covers in the new UI show which shelves each book is on.** The
  classic library grid put a shelf tag on each cover, and the new UI never
  did, so the only way to see where a book was filed was to open "Add to
  shelf" on it. Covers now carry up to two shelf names in the top corner, with
  a "+N" tag naming any others. You only see your own shelves and public ones;
  another reader's private shelf is never shown. On a shelf's own page that
  shelf's tag is left out. **View settings → Show shelf tags** turns them off,
  and it is the same setting as the classic grid's "Hide shelf badges on
  covers", so both views agree. Requested by @lguerard (#1254) and through the
  feedback form (#2261).

- **Calibre-Web NextGen is now fully translated into Slovak.** Every remaining
  string in the Slovak catalog — the new interface, My Library, magic and
  smart shelves, Kobo and KOReader pairing, cover designer, duplicates manager,
  annotations and the NextGen admin pages — is translated. Existing Slovak
  strings were aligned with the Calibre-Web-Automated Slovak translation, which
  also fixes a number of typos and missing diacritics.

### Changed

- **Reverse-proxy headers are believed only from where a proxy sits.** CWNG
  reads the client's address, scheme and host from `X-Forwarded-For`,
  `X-Forwarded-Proto` and the other proxy headers. It now does so only when the
  connection comes from this host, a private network (the docker network, your
  LAN) or a Tailscale tailnet. Anything else is taken at its own address. Most
  setups need no change. If your proxy reaches CWNG from a public address, add
  it to the new `TRUSTED_PROXY_NETWORKS` setting. The common case is
  Cloudflare's proxy forwarding straight to the container, with no proxy of
  your own in between. Set it to `*` to trust every peer as before. The log
  names any peer whose proxy headers are ignored. Write `private` in the list
  to keep the default networks alongside your proxy.

### Fixed

- **Reading in the web reader now updates your progress on Hardcover.** Before, only a Kobo or KOReader reached Hardcover; reading in the browser moved your place on your devices but not there. With Hardcover sync on and your own API key set, your place goes to Hardcover in the background as you read, with the same limits as your devices: a book needs a `hardcover-id`, page progress needs an edition, and a place behind one your devices already reported isn't sent. Also, a book you finish at 99% or more (where CWNG already counts it as finished) is now marked Read on Hardcover. Before, it stayed on "Currently Reading". Thanks to @ashtakom (#2289).

- **"Force full kobo sync" is back, now in the new UI.** When Kobo pairing moved to Account → E-readers, the button that makes your Kobo receive your whole library again stayed behind on the classic profile page. It's now under the Stock Kobo sync URL on the e-reader page. It asks before it does anything, and your Kobo gets every book again on its next sync. Admins still use the classic user page to do this for another user. Thanks to @Glennza1962 (#2334).

- **The top bar no longer scrolls away on the Devices pages.** On
  Account → Devices and browsers (and each device's page) the top bar scrolled
  off with the page while the sidebar stayed put, leaving an empty band above
  it. The bar now stays at the top like everywhere else, and keyboard focus
  still stops below it on long device lists. (#2341)

- **"Pin sidebar" moved to the foot of the sidebar.** In the collapsed desktop
  sidebar it left an empty slot above Library; it now sits at the bottom and
  stays in reach while a long sidebar scrolls. (#2341)

- **Paging a device's library keeps your place.** Next and Previous in a
  device's library list used to drop keyboard focus and leave the page
  scrolled to wherever the pager had been. Now you land on the new page's
  status line, at the top of the device card. (#2341)

- **"Recent" no longer lists every book you have finished first.** The Library's
  Recent order is meant to put the books you are reading on top, then everything
  else newest added. It was also counting finished books as "reading", so anyone
  with a long reading history had to scroll past all of them to reach anything
  unread. A finished book now takes its date-added place with the rest, and
  starting it over brings it back to the top. When read status is kept in a
  Calibre Yes/No column, that column decides what counts as finished. (#2360)

- **"Edit default view" opens the form on your saved view.** It used to open
  an empty search form.

- **Split libraries: importing a book no longer logs "Error generating book checksums: no such table: books" or leaves an empty `metadata.db` in your book folder.** With KOReader sync on and book files stored separately from the library database, the post-import step looked for the database in the book folder, so new books had no KOReader sync checksums until the next container restart filled them in. The empty (0-byte) `metadata.db` that earlier imports left in the book folder is safe to delete. Reported and first fixed by @sgreadly (#2371, #2372).

- **Adding a book to a user's library from User administration now confirms it
  where you added it.** The confirmation used to appear at the top of the page,
  off-screen by the time you had scrolled to that user's card, so the add looked
  silent. It now shows next to the "Add book to this library" button in that
  user's card. Reported by @vinxa.

- **Edit metadata is back on the book page's button row.** In the new UI the
  row showed Edit cover and hid Edit metadata inside the gear menu, so the
  more common edit took two clicks. Anyone who can edit a book now gets Edit
  metadata in the row; Edit cover stays in the gear menu and on the metadata
  editor. A reader who can only change their own cover still sees Edit cover
  in the row. Reported by @magdalar (#2338).

- **Installs outside Docker can set their Calibre library from the Database
  Configuration page again.** On a native Windows or bare-metal install the
  "Location of Calibre Database" field was read-only and its folder button did
  nothing, so a first run had no way to point the app at a library short of
  editing `app.db` by hand. The field is now locked only inside the container,
  where the startup library scan picks the library on every boot; elsewhere,
  and in the container when `DISABLE_LIBRARY_AUTOMOUNT=true`, you can type the
  path or browse to it. Reported by @Rol3333 (#2343).

- **Deleting a user now removes everything the server kept for that
  account.** The account's e-readers and browsers (with their names and
  sync records), KOReader reading positions, magic shelves, favourites,
  personal covers, cover-design presets, linked sign-in providers and
  notices used to stay behind after an admin deleted the user. They are now
  deleted with it. A public shelf or magic shelf the user owned is deleted
  too, as public shelves always were, along with other readers' hidden or
  cached copies of it. Deleting a book now also removes the delivery records
  that belonged to its highlights on each e-reader.

- **Removing several files from a KOReader device now takes one sync, not one sync per file.** Marking multiple files for removal on the Devices page and then running "Sync now" in the CWNGSync plugin removed only one of them; each later sync removed one more. The plugin now works through the whole removal queue in a single sync (up to 50 files at a time, with the rest picked up on the next sync). A file the device declines to remove is reported back and no longer holds up the others. Reported in [#2328](https://github.com/new-usemame/Calibre-Web-NextGen/issues/2328) by @magdalar.

- **Books with a lone "—" or "©" in their metadata no longer come out of import with garbled text like "Ghostâ€”Spectres".** With the Kindle EPUB fixer on, a book whose metadata file (or stylesheet) had no encoding declaration and contained just one character like an em dash or a copyright sign could be misread, so a title such as "Ghost—Spectres" was saved as "Ghostâ€”Spectres" in your library and in the book's folder name. With the fixer's aggressive mode on, accented titles such as "Café" could be damaged the same way ("Caf√©"). Text like this is now read as the UTF-8 it is. Books already imported this way keep the damaged text until you fix the title or import them again from the original file. Thanks to @sgreadly for the report and the fix.

- **Moving your library no longer makes Kobos download their books again.**
  Copying a library to a new disk without keeping file times, or moving the
  server to a new address, used to mark every book on a Kobo as changed the
  next time it synced after an interrupted sync or a shelf edit, and the Kobo
  then downloaded each one again. Books you have really edited, a new cover
  included, still update on the device.

- **Undated books are no longer re-sent to Kobo when the server's Python version or operating system changes.**
  Books with no publication date were described to Kobo slightly differently
  depending on the Python version and operating system running the server, so
  moving an install (for example from a Mac source install to the Docker image)
  made every Kobo re-download those books and lose its place in them. The dates
  are now written the same way everywhere, and a Kobo that last synced with the
  other form keeps its books.

- **Two e-readers set up by copying the koreader folder no longer show up as
  one device.** Copying KOReader's settings from one Kindle or Kobo to another
  also copied its sync ID, so the server merged both e-readers into one device
  and each skipped the other's reading progress as its own. The CWNG Sync
  plugin now notices when its settings came from a different e-reader, gives
  that e-reader its own ID, and says so once. Other KOReader devices keep
  their ID unchanged. E-readers set up by copying before this update still
  share an ID: delete the `["device_id"]` line from `koreader/settings.reader.lua`
  on one of them, as described in #2351. (#2351, reported by @befeil)

- **KOReader no longer freezes while it collects books sent from the website.**
  When several books were waiting, KOReader downloaded them back to back and
  ignored taps until the last one arrived. It now reads taps between books
  (#2329).

- **KOReader no longer freezes when you turn on Library mode.** Library mode
  downloaded a placeholder for every book one after another, and KOReader
  read no taps until the last one arrived. On Android that looked like
  "KOReader isn't responding". KOReader now reads taps between downloads.
  Progress is saved every few books, so restarting KOReader no longer starts
  the download over. Placeholders are no longer counted as books on the
  device's page, even after a restart. Turning Library mode on from the menu
  now leaves your home folder alone, and turning it off restores the home
  folder settings that setup changed. Reported by @magdalar (#2329).

- **Sign-in and Kobo sync keep working when the rate limiter's external store goes down.**
  With the limiter pointed at Redis or Memcached, an outage of that store made
  every Kobo sync fail with "too many requests", refused web sign-ins with
  "contact your administrator", and could answer a right password with a server
  error. The limits now carry on in the server's own memory until the store
  comes back, so everyone can still sign in and repeated wrong passwords are
  still slowed down.

- **An e-reader moved to another account now registers there.** A KOReader
  device or Kobo that was used with one account and then paired to another on
  the same server was refused as a device for the new account, so Send to
  device, its device page, the book list it reports and removing books from it
  all failed. Each account now gets its own entry for the reader. Switching
  back finds the first account's entry again with its name and history, and
  neither account can see or change the other's.

- **Turning a page while a book opens no longer loses your place from your
  e-reader.** When a book had a KOReader or Kobo position and the New UI reader
  opened it at the start while it worked out where that position was, a page
  turn in those first seconds saved the start of the book as your place, and
  the reader never took you to the synced position again. Those early page
  turns now wait for the jump, which still happens. If you pick a chapter,
  link, highlight or search result in that time, the reader keeps your choice
  and offers the synced position instead.

- **A settings page that fails validation no longer undoes a background
  task's progress.** Reloading settings after a rejected change now reads
  what is stored, so a finished KEPUB repair or backfill is not scheduled to
  run again in the same session.

- **Saving settings works again after the server recovers from a database
  error.** Once the web session had to be reset after a failed rollback, every
  admin settings save failed until the server was restarted.

- **A local-only account can sign in to the New UI when LDAP cannot.** The
  `/app/` sign-in endpoint now falls back to the stored local password after
  the directory rejects the account or cannot be reached, matching the classic
  `/login` form, so an administrator of an LDAP instance is not locked out
  during a directory outage. Reported by @justemu.

- **KOReader sync and OPDS sign-ins now slow down password guessing without
  locking out your devices.** A device or app that keeps sending *different*
  wrong passwords for an account is refused for a minute after three. A device
  stuck on an old or revoked password is sending the same wrong password each
  time, so it gets "wrong password", never a lockout. Your other devices, and a
  right password on the same home network, keep signing in straight away.
  Devices that sign in with an app password are never slowed. A sign-in your
  LDAP directory could not answer because it was down is not counted, so the
  right password works as soon as the directory is back; the same goes for a
  directory user's first OPDS sign-in when creating their account fails.
  Before, KOReader sync did not slow wrong passwords at all. OPDS paced every
  sign-in to an account together, so one misconfigured reader app could keep
  the account's other OPDS apps waiting.

- **Books copied onto the server by a sync tool now appear without "Reconnect
  Calibre Database".** Tools such as rsync, Syncthing and NAS sync apps replace
  `metadata.db` with a new file, and the server kept reading the old one until
  someone reconnected by hand. The server now notices the replaced file within
  a few seconds and switches to it on its own (#2291, thanks @Dirk71).

- **Long-running servers no longer creep towards "too many open files".**
  Each run of a background task (thumbnails, temp-folder cleanup, KEPUB
  repair, annotation backup and sync, conversions) opened a fresh connection
  pool to the app database, and many of those connections stayed open until the
  server restarted. Each task's connection now closes when the task finishes.

## [v4.1.44] - 2026-09-26

### Added

- **Book details now show how many saved highlights and notes the current user has, without an extra page request.** The Highlights button stays unchanged when the count is zero. Thanks to @iroQuai for the suggestion and for clarifying the intended behavior.

- **The desktop New-UI sidebar can stay expanded.** Pin the rail in one click to
  reserve its full width across navigation and reloads, then unpin it to restore
  hover expansion. Reported by @xVolta and @iroQuai.

- **Kobo sync now warns when a fresh response or stored pending-page replay has
  at least 4096 bytes of application response headers.** The warning reports only
  header/token byte counts and store-proxy enablement, and points to the existing
  README nginx buffer-size remedy. Diagnostic failures leave delivery unchanged.

- **Bulk metadata can add to a book's existing values instead of wiping them.**
  Selecting books in the New UI and applying Tags, Authors, Publishers or
  Languages now offers an explicit **Add to existing** / **Replace existing**
  choice, and Add is the default. Adding `sci-fi` across twenty books keeps the
  tags each of them already had. Replacing still works, but it now says how many
  books will lose their values and asks first. Single-value fields — Series —
  are unaffected by the choice. Requested by @neontapir.

- **Each account can now keep its own selection of books, out of one shared library.** Useful on a
  server holding a big archive where one person only reads a few dozen of them. There is still one copy
  of each file on disk and one set of metadata — only *which books you keep* is per-account, so two
  readers can both have a book without there being two copies of it.

  **Upgrading changes nothing.** Every existing and new account stays in *the whole library* mode, which
  is exactly how the server behaved before. Nothing switches on by itself and no book moves.

  When you do switch an account to *my selection*, it starts out holding everything that account can
  already see, so the change is invisible on day one — including on an e-reader, which keeps every book
  it already had. Pruning afterwards is a book-at-a-time decision. Switching back and forth loses
  nothing: your selection is restored exactly, even if you had deliberately emptied it.

  **Removing a book from your library deletes nothing** — not the file, not the metadata, not your
  highlights, notes or reading position. Add it back later and your notes and your place in the book are
  where you left them. It does drop the book from your own shelves, and re-adding does not put it back
  on them. If you have an e-reader, the book leaves the device on its next update, and the confirmation
  says so before you commit. Deleting a book *from the global library* is a separate, clearly separated
  action that still erases it for everyone.

  Accounts allowed to browse the whole archive get a **Global Library** section — everything on the
  server, with a *recently added that you don't have* view — and can switch their own mode; for other
  accounts an administrator manages it. Administrators can move one account or every account at once
  (safe to re-run, never re-seeds), and can put a specific book into a managed account's selection.
  Shelves, search, facet counts, OPDS and Kobo sync all follow the account's selection. Adding a book to
  a shelf, or uploading one, adds it to your library first — you cannot shelve or upload into a library
  you cannot see. Both the new and classic interfaces have the whole feature.

  ⚠️ **My Library is a curation tool, not a privacy boundary.** It decides what an account sees by
  default, not what it is permitted to reach. To actually keep books away from an account, use the
  existing allowed/denied tags or the restricted custom column, which are enforced separately and still
  apply.

  Two notes for people running a proxy or a bare-metal install: responses whose contents depend on who
  asked now send `Cache-Control: private, no-store` and identity-aware `Vary` headers, so a reverse proxy
  must not reuse cached OPDS or library responses across accounts; and a SQLite build without JSON
  support uses a slower but correct fallback rather than failing. The classic library's saved
  newest-sort key is renamed internally, which resets an existing saved *newest* selection once.

  Implements [#1939](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1939).

- **Regular and smart shelves in the New UI now have Select mode and the same
  bulk actions as the catalog.** Personal Library users can remove several
  shelved books from their library at once. Selection survives loading more
  books, successful changes refresh the grid, and failed books stay selected for
  retry. Shelf reordering and the individual Remove from shelf action remain
  available. Long shelf names wrap on narrow screens so the floating bulk actions
  stay visible and reachable on phones. Addresses iroQuai’s feedback on fork
  issue #1939.

- **Owned Kobo annotations can become safely server-authoritative without a
  manual database edit.** CWNG captures the complete upstream annotation set
  per active Kobo, preserves its exact pages, and keeps unsafe or oversized
  sets proxied instead of serving a destructive subset.

- **Reading positions are now retained per Kobo and browser device.** A
  re-downloaded Kobo book receives its resolved reading state on a subsequent,
  bounded sync page even when the normal reading-state cursor is already
  ahead. The response which offers replacement bytes only arms the repair;
  byte-identical entitlement replays remain suppressed without re-arming it.

- **Every registered Kobo, KOReader, and browser now has its own data page.**
  The page separates highlights, standalone notes, dog-ears, reading positions,
  and the device's reported library, with an explicit switch between origin and
  current assignment.

- **Administrators can inspect the cross-account device fleet.** The board shows
  privacy-safe device metadata, per-class annotation counts, and Kobo authority
  coverage without exposing installation identifiers or identity fingerprints.

- **A shelf in the new UI now has a sort dropdown, matching the classic UI.** Sort by title, author or date, or keep the shelf's hand-arranged **Manual order** — which stays the default. Unlike the classic UI's sorter, choosing a sort here only changes what you see: your manual arrangement is never rewritten, and the Reorder control is hidden while a sorted view is active so a drag can't overwrite it. Your choice is remembered per shelf. Thanks to @Zenloth for the report.

- **Kobo sync now sends books marked read through a configured Calibre custom
  column as `Finished`.** Kobo completions update that same column.

- **Custom columns that use Calibre's dotted sub-groups can be browsed as a tree in the classic UI
  and over OPDS.** A value like `Computers.DB.Oracle` now shows under Computers › DB › Oracle, and
  opening a level lists its books together with everything filed beneath it. Each such column
  gets its own sidebar entry, which you can switch off per column on your profile page, and appears
  in the OPDS catalog root. Columns whose values merely contain a dot (Dewey `778.3`) stay flat.
  Contributed by @Rol3333.

- **More administration screens translated into Swedish.** Swedish speakers now
  see translated administration settings and messages in more places, with 39
  reviewed translations contributed by @yeager.

- **More screens translated into Traditional Chinese (Taiwan).** Traditional
  Chinese (Taiwan) speakers now see translated settings, library actions, and
  device messages in more places, with 1,298 translations contributed by @hug0-l
  in PR #2187. This update also translates the latest original-device actions and
  corrects a Simplified Chinese character and placeholders in draft translations.

- **More of the interface translated into German, Italian, Spanish and Swedish.**
  German translations contributed by @tbnobody in #2246 (wording follow-up in
  #2274), Italian by @luke-70it in #2096 and #2159, Spanish for My Library,
  device management and the admin menu by @HaruIjima-kun in #2109, and Swedish
  device attribution strings by @yeager in #2212.

- **Choose where to resume when a book has several saved reading places.** The
  web reader shows each named browser, Kobo, and configured Storyteller source
  with its own position, freshness, and edition confidence. Previewing another
  source is read-only; choosing “Read from here” starts a new browser position
  without moving the source device.

- **Admins can send a book to another user's eReader from the New UI again.** The classic book page has long let an admin tick another user's eReader in the send dialog, for example to email a book to a friend who doesn't use the app. The New UI's send panel had no way to reach those addresses. It now lists every other user who has an eReader address, as checkboxes under the recipients. Ticking one adds their address to the recipients, and only admins see the list. A book an admin sends only to someone else no longer shows up in the admin's own download history, matching the classic page. Reported by @Glennza1962 (#2296).

- **Administration now has its own always-expanded navigation panel.** Admins
  can move between users, devices, native configuration sections, and classic
  server tools without the library browsing rail getting in the way, while a
  persistent Back to library link returns to the catalog in one step.

- **Scripts and clients can now add or remove up to 200 books from My Library
  in one request.** The batch API applies the same visibility and account
  rules as the existing one-book actions and reports every book separately,
  so allowed books can succeed without hiding which selections were refused.

- **Personal Library accounts can remove several books from their own library at
  once.** Selecting books previously offered only *Delete*, which erases them
  from the global library for every user on the server — one click away from a
  person whose intent was simply to tidy their own shelf. *Remove from my
  library* is now the primary bulk action in Personal Library mode, and the two
  are named for their scope rather than distinguished by colour alone: removal
  takes the books out of your library, your OPDS feed and any regular shelves
  you put them on, keeps your highlights, notes, bookmarks and reading progress,
  and deletes nothing from the global library.

- **Cover designer v2 UI.** The "Design a cover" panel is rebuilt around the v2 design contract: presets move to a proper dropdown (with colour dots and Built-in / Library / My presets groups) plus a Manage-presets dialog (rename, delete, hide and restore built-ins), and a Save-as-preset button sits beside "Use this design"; editing after picking a preset shows an honest "Custom (based on X)" state. Arrangements are selectable thumbnail buttons in a horizontal strip, colour schemes are diagonal split swatches with a "+" rainbow swatch opening a custom four-colour picker, lettering is a row of font-sample cards, and an Advanced disclosure exposes per-slot fonts, sizes and alignment, text templates, and a 2:3-locked cover size. (The matching v2 backend API ships separately; the panel appears once the server serves the v2 catalogue.)

- **Designing a cover now reaches every setting Calibre's own cover generator
  has, instead of three dropdowns.** All five arrangements are offered (Blocks,
  Banner, Ornamental, The Cross and Half and Half, up from three), together with
  Calibre's own four colour themes and ten more; every one of the four colours
  on the cover can be set by hand; and the lettering, its size, its alignment
  and the text of each of the three lines are all yours to choose, with a live
  preview of the result. A stock Calibre cover can now be reproduced exactly.

- **Saved cover designs are yours to add to and remove from.** Save the design
  you are looking at under a name, rename it, reorder your list, and delete what
  you will not use again. An administrator can publish a design to the whole
  library; the designs that ship with Calibre-Web and anybody else's published
  ones can be hidden from your own list and brought back later, so tidying up
  never takes a design away from somebody else.

- **The designer shows you what each choice looks like before you pick it.** The
  catalogue now carries a small rendered sample of every arrangement and of
  every lettering the server can actually draw with, cached on disk so a panel
  with a hundred fonts in it opens at once. Icon and dingbat fonts installed on
  the machine are left out of the lettering list: every typeface offered can
  actually set a title, rather than turning one into a row of little pictures.

- **Design a cover.** Books that arrive without one no longer have to stay a grey placeholder. The
  cover picker gains a "Design a cover" panel that builds a typographic cover from the book's own
  title, series and author: five colour schemes, two lettering styles and three arrangements, with
  named presets and a live preview. Covers are rendered on the server — by Calibre's own cover
  generator where Calibre is installed, and by a built-in renderer otherwise — so the preview and
  the cover that gets saved are the same picture. Personal covers offer the same designs.

- **Automatic covers for coverless imports.** Admin → Basic Configuration gains a default cover
  design, and an opt-in "Design a cover for books that arrive without one" that gives newly imported
  coverless books a real cover during ingest and enforcement. Books that already have a cover are
  never touched.

- **Magic Shelves can now be sorted by the numeric and date custom columns an administrator chooses.** Empty values stay last, tied books keep a stable order across pages, and removed or incompatible columns fall back safely. Credit: @kanjieater (#2086).

- **CWNG shelves now appear as account-scoped KOReader collections.** Shelf
  membership is refreshed on sync without one account or reader overwriting
  another reader's organisation.

- **Your e-readers can now tell the server which books they actually hold.** A device running the NextGen Sync plugin reports its library, and the Devices page shows how many books were in each device's latest report and lets you open the list — with anything the server recognises linked straight to the book, and anything it doesn't marked as not matched to this library. Reports are observations, never instructions: a book missing from a later report is treated as "not seen this time", never as a deletion, so a device that syncs mid-copy or with a card unmounted can't quietly remove anything.

- **Books can be queued to a specific KOReader device from their detail page.**
  The reader collects it on its next sync, in the best format that reader can
  actually open, retries an interrupted transfer without leaving a duplicate
  behind, and skips a book already present in that device's library. A book with
  no format the device can read is refused at the point you queue it, naming the
  formats that were available, rather than failing later on the device.

- **E-readers now report their available storage and can carry out an exact
  “Delete from device” request from the device-library view.** Oversized sends
  are refused cleanly before download, and a missing inventory row never acts
  as a deletion request.

- **Every Global Library card now opens the full book details.** Books outside
  My Library show shared metadata and an Add to my library action without
  exposing reading progress or other membership-only controls. Editors can
  manage the same global metadata from this view under the existing edit and
  delete permission rules.

- **Contributors can ask what a change under `cps/` could affect, and get an
  answer that admits what it cannot see.** A static impact map joins the Python
  call graph to the reconciled Flask route surface, so a file, symbol, or route
  query returns what reaches it and what it reaches, with a confidence on every
  hop. Edges resolved through an import binding are never merged with ones
  guessed from an attribute name, and every call site the analysis could not
  resolve is emitted as data with its location and reason — so the answer to
  "how blind is this about module M?" is a number rather than a shrug. The map
  states its own limits in the same breath: it stops at Python, and roughly a
  third of real changes also touch a template or the frontend, where it has no
  nodes at all.

- **Highlights move between the web reader and KOReader.** A highlight made in
  the web reader reaches KOReader on the words it was made on, and a highlight
  made in KOReader is drawn in the web reader. When the book's text does not match
  where a highlight points, it is left unplaced instead of landing on the wrong
  words (#324).

- **KOReader opens to a CWNG home made for big libraries.** Reading, Recent,
  Shelves, Authors (by surname) and Series, with search that ignores accents; tap
  a cover and the book downloads and opens. A one-page guide covers setting it up
  on a Kindle or any KOReader e-reader.

- **Highlights and notes made on the website or another e-reader appear in the
  book on KOReader.** They are drawn on the words they were made on, a note edited
  elsewhere arrives without being overwritten, and a highlight deleted on the
  e-reader stays deleted.

- **A book sent from the website waits first in Recent** the next time the
  e-reader wakes.

- **A KOReader e-reader shows your whole library as covers and opens any book
  with one tap.** With KOReader sync on, a connected e-reader gets a CWNG
  library folder: every book in its e-reader scope appears in KOReader's cover
  grid, a book that is not on the device yet downloads when it is opened, read
  status follows the book both ways, and shelves marked for e-reader sync become
  KOReader collections.

- **Connect a KOReader e-reader with a short code or a ready-made plugin.** The
  E-readers page shows a code to type on the device (or a link to open from its
  QR code) and approves the device from the website, or offers the plugin as a
  download already set up for your account. Nobody types a password on the
  e-reader.

- **Your Library now opens on Recent: the books you have been reading, newest first, then everything you have not read in the order it was added.** Recency comes from every reader that reports progress — the web reader, a Kobo's sync, KOReader — so picking a book up on one device moves it to the top on the others. It is the first entry in the sort menu, and it is offered on shelves, on author and tag pages and in the Global Library too — all of which keep opening on the order they already did. A sort you have chosen yourself still wins.

- **A "Try My Library" card now welcomes admins on User administration.** One
  click switches every non-Guest account to My Library (each account keeps a
  seeded copy of everything it can see and gains global-library browsing), with
  the previous roles and modes snapshotted first — the **Undo** button is a
  true restore, and each account's selection lies dormant, ready to come back
  exactly as it was. Once enabled, the card can be closed permanently; before
  that it has no close control. The card's state is stored on the server, so it
  is shared by all administrators and survives sessions.

- **Choose a private cover without changing the shared library.** Each user can
  upload a cover, paste a cover URL, or choose one from the cover picker. The
  personal cover appears only in that user's views and e-reader deliveries;
  administrators still control the library cover seen by everyone else.

- **The Highlights button on a book now tells you how many you have.** A book
  you have highlighted shows the count on the button itself, so you can see at a
  glance which books you have notes in without opening each one. A book with no
  highlights looks exactly as it did before — no badge, no zero — and the count
  rides along in the page the book detail view already loads, so opening a book
  is no slower than it was. Thanks to @iroQuai for the suggestion and for
  working through the behaviour of the empty case.

- **The New UI's description box has formatting buttons and a preview again.**
  Editing a book's description in the new interface meant typing raw HTML into a
  plain text box: `<p>` and `<br>` showed through as literal tags, there was no
  way to see how it would look without saving and navigating back, and pasting a
  blurb from Goodreads or Amazon arrived as one unformatted run of text with its
  paragraphs and bullet points gone. The classic interface has had a formatting
  editor there all along, which is why several people said this was the one thing
  keeping them on it. The description field now has bold, italic, headings,
  bulleted and numbered lists, quote, code and links, pasting from a web page
  keeps its structure while dropping the styling junk that comes with it, and an
  "Edit HTML" toggle gives a source view with a live preview underneath for
  anyone who prefers writing the tags. Thanks @mrdynamo for the report, and
  @jsparrowio and @Gauva1n for detailing what each of you was losing (#919).

- **Kobo and KOReader pairing can now be completed from the new E-readers page.** Each account can generate, copy, check, and revoke its private stock-Kobo sync URL; follow device-specific setup steps; and see when a Kobo or KOReader has successfully checked in. The Account page links directly to the pairing flow, so the classic account page is no longer required.

### Changed

- **Whole-book deletion no longer has a redundant heading on book details.**
  “Delete from the global library” now appears directly on the button, while
  the destructive action keeps its quiet separation and accessible context.
  Reported by @chloeroform.

- **Device pages got a visual pass**: the devices list, device detail, admin device board, and device inventory now use grouped rollups, styled status lines, and the shared tab idiom, with relative timestamps and fully translated French/Dutch strings (#1942 M4 follow-up).

- **Every device collection is now server-paged with a capped limit and an exact
  total.** The administrator board computes annotations, positions, authority,
  seed coverage, inventory, and storage in a fixed set of grouped SQL queries;
  its query count no longer grows with the number of users, books, or devices.

- **Inactive Kobo devices report zero current seeded and unseeded books.** Mixed
  seed coverage remains calculated and surfaced across active Kobo devices,
  rather than presenting retired devices as currently unseeded.

- **Device pages recover when their current page disappears.** Removing the
  last item on a page now returns annotations, positions, inventories, user
  devices, and the administrator board to the last page that still exists.

- **Filtered-library outages are explicit.** Missing owners or invalid
  restriction configuration now return a retryable 503 response before any
  device mutation, instead of presenting a successful but misleading empty
  result.

- **Administrator visibility work is candidate-scoped.** The live owner policy
  is evaluated only for books represented by the bounded device page's
  annotations, positions, authority state, or latest inventory report.

- **The "New: My Library" announcement banner is redesigned for readability.** Instead of one long centered line with the icon floating at the screen edge, the notice is now a left-aligned block that lines up with the rest of the page: a small library icon in a tinted chip, the bold title on its own line, and a shorter explanation capped at a comfortable reading width. The message itself is clearer — the shared library still holds every book once, My Library is your own selection, nothing is gone, and every book including new arrivals remains under Global Library in the menu — and the dismiss button stays keyboard-reachable with its server-side "don't show again" behavior unchanged. The same clearer wording now appears in the classic interface, with updated translations for the locales that already had them.

- **Signing in with GitHub, Google or a generic OAuth provider no longer depends on the order the
  server happened to build its login routes in.** Provider sign-in routes are now created fresh for
  each application the server constructs, instead of being reused from a single shared set. On a
  normal single-instance install nothing about signing in looks or behaves differently; the fix
  removes a duplicate-registration failure that appeared as soon as the server built its application
  more than once in one process.

- **"Read now" on a book's detail page opens the EPUB when the book has one.** For a book with both a PDF and an EPUB, it used to open whichever format was added to the library first. It now opens the EPUB, which is also what the caliBlur read icon opens.

- **Reading-status badges can now be hidden from book cards.** Use **Show Reading tags** in Library → View settings; the choice follows your account, while existing accounts keep the badges visible unless you switch them off.

- **Selected View settings radios now use the active theme accent.** Density and row-count choices match the orange controls in the default theme while retaining native keyboard and screen-reader behavior.

- **Classic is now a temporary compatibility fallback instead of a saved browser preference.** The new interface is restored after login, logout, or a new browser session. Existing year-long Classic cookies are removed automatically, and Classic’s “Back to New UI” control still returns immediately.

- **Device administration now fits several useful summaries on one screen.** Each card keeps the device identity, status, last-seen time, reading activity, latest inventory size, and seed progress visible while moving the full diagnostic rollup behind a labelled, accessible details control.

- **The KOReader companion plugin is now `cwngsync.koplugin`, renamed from `cwasync.koplugin`.** KOReader identifies a plugin by its directory name, so this is a real identity change rather than a label: on first start the new plugin copies your existing sync settings over, and your server-side device registration is untouched. Because two copies would both push position and highlight updates for the same book, `cwngsync` refuses to start while a `cwasync.koplugin` is still present — installed, enabled or disabled — and says so, rather than syncing twice. Remove the old directory and restart KOReader.

- **Kobo sync logs now explain every entitlement response without exposing a
  device identifier.** One structured INFO line records the short device hash,
  incoming and outgoing cursors, new, changed, removed, and replay-suppressed
  counts, and why any book already in the device ledger was re-emitted. This
  makes an unexpected download loss diagnosable without a raw traffic capture.
  When the existing private Kobo exchange capture is explicitly enabled,
  library-sync requests now use the same bounded, rotating store as annotation
  exchanges to retain the exact response body and opaque cursors, a hashed
  device label, and a link to those INFO counters.

- **The Library's remembered sort is now saved when you pick one, instead of on every visit.** The old key recorded whatever the page happened to be showing, so it could not tell "I sort by Author" apart from "I have never opened this menu" — which is why a sort you never chose used to be remembered as though you had.

- **The administrator's “Try My Library” card now explains and confirms the
  starting selection before changing every account.** Each account initially
  receives every book it is allowed to see—not only books it has shelved, read,
  or downloaded—and can then curate that complete starting set.

- **The library-mode pair is now named "The global library" vs "My Library"**
  everywhere it appears — the admin user editor, the Account page, the classic
  user pages, confirmation dialogs, and the intro banners — matching the menu
  names the app already uses. French and Dutch translations are complete for
  all new and renamed strings.

- **The Library contents section of User administration is redesigned.** The
  two modes are now selectable cards (the same checked-tint idiom as the
  Account page), and the longer explanation of how switching works sits one tap
  behind an info toggle instead of always occupying the card.

- **The "Set up My Library for all users" header button is removed.** The intro
  card's Try/Undo flow is the one place that bulk action lives.

- **The new interface now opens by default for every browser session and login.** Browsers that cannot run it fall back to Classic for the rest of that session, while command-line, OPDS, Kobo, API, and device clients keep their existing non-redirect behavior. Login deep links are carried through the new login screen, and redirecting there no longer leaves Classic-only login or architecture messages queued to appear later on an unrelated page (#1959).

- **Catalog visibility choices now follow your account.** Discover visibility, hidden-book visibility, and the per-card Read/edit row carry across browsers and devices for signed-in users, while guest browsing keeps the existing browser-local settings.

- **Classic and New UI now both allow deleting a book's final format without
  deleting the book record.** Metadata, shelves, and reading state remain, the
  metadata-only book stays searchable, and a replacement format can be added
  later. Classic no longer silently hides its format-delete controls for a
  single-format book, and both editors explain what the action preserves (#1705).

- **Shelfmark setup now explains personal-library behavior.** Shared-folder imports enter the global library without automatically adding the external requester's My Library selection. The built-in Store / Discover and Anna's Archive acquisition work is not included in this release.

- **The book page keeps four visible buttons; everything else moved into a
  "More actions" menu or the new Files section.** Read now stays the primary
  button beside Favorite and Add to shelf, while read/archive/hide state, both
  send-to routes, Reload metadata from disk, library membership, highlights,
  Edit metadata and Edit cover sit in one accessible dropdown (admins also get
  the "Delete from the global library" section there). Per-format downloads,
  delete, convert and "Add a format" moved from Edit metadata into a Files
  section at the bottom of the book page, and cover changes now happen only in
  the cover editor — opened from the new "Edit cover" pill on the cover itself
  — which gained a "Library cover" / "My own cover" scope switch that absorbed
  the book page's personal-cover controls.

- **The book page leads with its actions, and long descriptions clamp.** Read
  now, Favorite, Add to shelf and the More actions gear moved from below the
  description to the top of the book page — directly under the back link on
  both desktop and mobile — so the primary controls are never buried. A
  description longer than five lines now shows its first five with a soft fade
  and a quiet "Show more" / "Show less" toggle; shorter descriptions render
  whole, with no control at all.

- **Book cards on phones and tablets are just the cover and the title again.**
  The per-card "More actions" (…) button is gone on touch devices: it added a
  control to every cover for three things you can already do by tapping into the
  book — Read now, Edit, and removing it from your library or a shelf (through
  the book page's "Add to shelf" list). Mouse users keep the hover controls
  exactly as they were.

- **Cover editing is clearer and easier to use on phones.** Font previews now show real lettering in a horizontally scrollable row, shared and private cover choices explain who sees each image, and book actions put cover editing, shelves, favorites, personal-library removal, and settings in a predictable order.

- **The browser regression harness now catches six high-value pixel changes on reproducible bytes.** An opt-in Chromium visual lane runs only in an isolated Docker rig, pins its browser and rendering inputs, includes a fully translated French view, and keeps a hard six-snapshot ceiling so visual failures remain actionable. The same update moves Playwright to 1.62.1 and records intermittent E2E failures in a durable flake ledger instead of retrying them away.

### Removed

- **The new interface’s account menu no longer includes a permanent switch to Classic.** Its account, administration, upload, sign-in, and sign-out actions are unchanged.

### Fixed

- **CWA Settings no longer lets one misplaced click erase every CWA setting.**
  Reset All CWA Settings has moved out of Save's primary, rightmost position,
  no longer looks like the main action, and now asks for confirmation that
  names the full loss before changing anything. Both controls can now be
  translated without breaking what the server does. Reported by @iroQuai in
  #1694.

- **Large Kobo libraries no longer stop adding books after the first sync
  page.** New-versus-changed entitlement classification now follows each
  physical Kobo's delivery record instead of comparing unrelated library
  timestamps, and confirmed earlier deliveries remain changes rather than
  being announced as new again. A reader already missing books this way gets
  them on its next sync as new entitlements, without a factory reset or token
  reset. The exception is a book the same account downloaded some other way,
  in a browser or on another Kobo: for that book use **Resend one book to
  this Kobo** or **Force full kobo sync** (#1735).

- **Books with uppercase file extensions are ingested.** The startup scan and
  live watcher now recognize supported formats such as `Book.EPUB` without
  changing case sensitivity for unrelated watcher rules.

- **The multi-select action bar no longer hides books or the metadata form on
  mobile.** While a selection is active, the book list now reserves bottom
  space matching the bar's real height, so the last cover row always scrolls
  clear of it, and the Edit Metadata panel's fields can never be painted over
  by the control that opened them. Reported by @magdalar in #1756.

- **EPUB repair and conversion no longer require manually changing ownership
  under `/root/.config/calibre` in Docker.** Every s6 service that can launch a
  Calibre tool now supplies a writable config directory for the uid that runs
  it. Normal `abc` work uses a plugin-free directory prepared during container
  initialization, root-run maintenance uses a private temporary directory, and
  the existing user-plugin directory remains active only when its explicit
  opt-in is enabled.

- **Kobo users can resend one book to their own device.** The classic account
  page now exposes the existing per-book resend action for the signed-in user,
  while cross-user resend and entitlement-ledger changes remain admin-only.

- **Scrolling large libraries is noticeably smoother.** Newly loaded catalog pages appear immediately instead of staying invisible for most of a second, off-screen covers no longer cost rendering work, and selecting books in a big grid no longer re-renders every card.

- **Smoother scrolling in long annotation lists, faster typing in the author/tag browser, and page turns no longer stutter the reader's progress bar.** Scroll handling re-renders only when the visible window actually moves, large browse pages defer filtering off the keystroke path and skip off-screen render work, and the progress bar animates on the compositor.

- **Hovering the sidebar no longer causes page-wide layout work.** The rail's expand animation is contained to the rail itself while a full transform-based redesign is pending.

- **Large libraries stay responsive while scrolling and opening the sidebar.**
  The catalog now keeps only nearby book rows mounted, and the desktop sidebar
  reveals over a fixed-width rail without shifting or relaying out the library.

- **Login and OIDC callbacks now support reverse-proxy headers with different hop counts.**
  Deployments can configure trusted `X-Forwarded-For`, `X-Forwarded-Proto`,
  and `X-Forwarded-Host` depths independently while existing single-count and
  single-proxy configurations keep their current behavior.

- **Book details on mobile put the description first again.** On narrow
  screens the page now reads title, author, description — then the action
  chips, tags and attributes, instead of burying the book's description under
  two screens of controls. Whole-book deletion shrank from a heavy red block
  to a quiet trash icon at the end of the action row (the confirmation dialog
  still guards it), and the action chips themselves are slimmer. The desktop
  layout is unchanged. Reported by @iroQuai in #1828.

- **Highlights made on a Kobo are attributed to that Kobo again, instead of "Unknown device".** When the e-reader uploaded a highlight over its login session without repeating its hardware identifier, the server could not tell which device the highlight came from and stored it unattributed — so the Highlights page labelled it "Unknown device" and it never appeared under the reader that made it. The device's identity is now retained for the length of its login session, and is only ever resolved to an active Kobo belonging to the signed-in user.

- **One failed Kobo KEPUB conversion no longer prevents every later synced book
  from being converted.** The startup backfill now rolls back and replaces a
  failed database session between books, validates rebuilt sessions against the
  real Calibre metadata schema, and stops after three repeated database or
  recovery failures instead of flooding the log for the rest of the library.
  Failed/aborted runs now preserve exact processed/failed counts and remain
  marked incomplete. Reported by @MKos75 and @Tobi.

- **Kobo annotation regressions are now tested against the shapes a real Clara
  writes.** Recovery fixtures use device ContentIDs, typed bookmark rows,
  millisecond creation clocks, selector sentinels, and the matching OEBPS spine
  instead of a server-shaped database that could let incompatible changes pass.

- **The parallel unit suite now tears down Kobo recovery-retention workers
  deterministically.** A retention timer or startup sweep that had already
  begun could outlive its test, contend on shared locks, and reschedule itself
  after the test fixture only cancelled its registered timer. Teardown now
  invalidates that maintenance generation and joins every timer and startup
  thread before the next test starts. Translation-context tests also compile
  into test-owned temporary storage, so a clean run no longer changes how many
  tests execute on the following run (#1868).

- **The Kindle EPUB Fixer's backup of an original file no longer collapses into a single overwritten file** when its `processed_books/fixed_originals` folder does not exist yet. The destination directory is created before the copy, so every retained original is kept under its own name.

- **Bare-metal installs now keep processed-book backups, conversion logs and the metadata write lock under their configured data directory.** Full-library conversion, ingest recovery, EPUB fixing, auto-zipping and duplicate resolution all follow `CALIBRE_DBPATH` instead of trying to read or create Docker's `/config` paths; the affected admin pages show the effective locations too.

- **Importing a Kobo database no longer reports unchanged cloud-delivered
  highlights as newer server conflicts.** Equivalent `NULL` and `-99` KoboSpan
  selector markers are matched before deciding whether recovery data differs,
  while real server edits still report a conflict. Newer device edits preserve
  an existing wire-written `NULL` instead of flipping it to the equivalent
  `-99` representation.

- **Kobo annotation batches no longer acknowledge id-less highlights as stored.**
  A malformed member now makes the batch incomplete while valid highlights in
  the same upload are still preserved, allowing the device to retry safely.

- **LDAP users can log into the new UI.** The SPA login endpoint now authenticates against the configured directory service first, mirroring the classic login flow, including auto-creating directory users on their first sign-in.

- **Generating cover thumbnails for a large library can no longer disappear
  partway through the run.** Each cover now has a bounded processing window, so
  a damaged image or stuck filesystem operation cannot hold the only background
  worker forever. The task continues past isolated cover failures, stops after
  three consecutive timeouts indicate a system-wide problem, and its task
  status and logs now finish with honest generated, skipped, and failed cover
  counts.

- **Large notice banners can be dismissed reliably.** Dismissing hundreds of
  notices now uses bounded batches, and any failure is shown visibly so it can
  be retried instead of appearing to do nothing.

- **Backend concurrency changes can no longer merge behind a frontend-only test gate.** CI now runs the
  full browser suite against the triggering commit's immutable container digest when database-engine or
  concurrent request-handling code changes, instead of accidentally testing the previous `:dev` image.

- **Reverse-proxy SSO no longer opens the Classic login instead of the New UI.**
  The existing app-wide request hook already identifies configured proxy-header
  users on `/app/` and `/api/v1/auth/me`; these deployments now use that working
  SPA path by default. (#1931, reported by @justemu)

- **Adding a book to somebody else's public shelf no longer quietly adds it
  to the curator's own My Library.** The book now joins the shelf owner's My
  Library instead, while smart shelves and shelves without an owner do not
  grant membership to anyone. Refused and already-complete shelf additions no
  longer leave a new My Library membership behind.

- **Server-authoritative Kobo books no longer fall back to a stale cloud
  replacement set.** Seed promotion now proves captured annotation IDs, keeps
  newer server edits and tombstones, serializes reconciliation per book,
  expires abandoned captures, isolates later-device failures, and provides an
  authenticated retry for an initial quarantined seed.

- **New/reset Kobo devices now establish routing evidence before their first
  local annotation response.** Authority lookup failures remain tri-state,
  corrupt capture proof is rebuilt from the complete live set, reconciliation
  uses server-owned row revisions, and post-authority sets over 100 are flagged
  while remaining losslessly available in one complete response.

- **Authoritative annotation GET failures can no longer become destructive
  empty sets or stale Kobo replacements.** CWNG always answers a prior CWNG
  ETag locally, durably snapshots each complete response for exact replay when
  live reads fail, and blocks initial authority while same-ID reconciliation
  conflicts remain unresolved.

- **Fallback snapshots now belong to one exact authority revision.** A local
  Kobo PATCH advances and invalidates the rendered-set digest before its 204;
  stale snapshots are rejected, while a current complete live render is never
  replaced by older bytes if snapshot persistence fails.

- **Owned Kobo PATCHes now commit annotation changes and their authority
  watermark atomically.** Create, edit, delete, and mixed batches roll back as
  one request on failure, remain retryable in the recovery spool, and cannot
  leave an older snapshot eligible after partial persistence.

- **A fresh-download cover reset can no longer overwrite a real cross-device
  position.** Device observations remain independently inspectable, resolved
  progress suppresses only an armed near-cover reset, intentional newer
  backward jumps still reach the resolved row and external progress carriers,
  and status and reading statistics use the newest valid device timestamp.

- **Kobo sync response state is committed atomically.** Shelf tombstones,
  entitlement fingerprints, synced-book markers, and position repair latches
  now share the request's one checked commit, so a failed response remains
  fully retryable.

- **Upgrading no longer prints two alarming `no such column: user.has_own_library`
  warnings on the first start.** On a database created before the per-user library
  feature, the migrations that enable the Duplicates and Favorites sidebar entries
  ran before the column they now load was added, so both were skipped with a
  warning that looks like corruption and is not. They applied correctly on the next
  restart, and on a server that already had those sidebar entries there was nothing
  to apply — but on a server old enough to predate them, the two entries stayed off
  until the next restart. Additive column migrations now run before anything reads
  the user table, which also covers the older cover-preview and interface-font
  columns that were exposed to the same ordering hazard.

- **Dutch: the button that permanently deletes a book for everyone now says so.**
  Dutch used *verwijderen* for both removing a book from your own library
  (reversible, deletes nothing) and deleting it from the shared library
  (irreversible, for every member) — the two differed only by "mijn" versus "de
  globale". The destructive one now reads *Definitief uit de globale bibliotheek
  verwijderen*, restoring the distinction English and French already carry.

- **French: the account setting for keeping your own selection is no longer
  labelled "Sélection propre"**, which reads as "clean selection". It is now
  *Sélection personnelle*.

- **Declared Kobo entitlement payload-schema transitions no longer re-deliver unchanged books or removals.** Replay protection preserves the separate book and archive change clocks, always suppresses byte-identical replays, and delivers same-schema or unproven mismatches; manual merges now advance the Kobo book cursor after adding or replacing a Kobo-visible format, while automatic duplicate merges and conversion recovery advance it after adding one.

- **The new UI now honors the viewer and download roles.** Accounts restricted to viewing no longer see download or edit affordances the server would reject, matching the classic UI's role enforcement.

- **Replacing a cover from the new interface works on your own hidden or
  archived books.** The edit page opened for them, but saving a new cover
  answered "Book not found" — the cover endpoint resolved the book more
  strictly than the page that linked to it.

- **A locked cover can no longer be replaced from the new interface.** Locking
  a cover already stopped the cover picker, the classic editor and the
  automatic metadata fetch from touching it; the new interface's edit page
  overwrote it anyway. It now refuses, the same way the picker does.

- **Kobo library sync no longer closes the shared library database connection
  underneath other requests.** Sync still refreshes its view of books written
  by Calibre desktop or a network-share workflow, but now uses the existing
  non-disposing refresh path. If that refresh cannot complete, the request
  returns a defined service-unavailable response and writes a Kobo-specific
  error to the server log instead of disappearing mid-sync (#1977, #1857).

- **Every commit that lands on the main branch is verified by CI again.** A new push used to cancel the still-queued test run of the previous commit, so under a busy merge rate most main commits were never tested while development images still published from them.

- **Screen readers no longer encounter a nameless hidden delete control on desktop book pages.** The narrow-screen delete button is now only rendered on narrow screens instead of being present but invisible everywhere.

- **Skipped tests are named in CI instead of disappearing into a count.** Fast
  and Docker test logs now list every skipped test and reason, and regressions
  that break first-party modules fail instead of being mistaken for missing
  optional dependencies.

- **Fresh bare-metal installs now create the complete `app.db` settings schema
  before configuring the Calibre library.**

- **The device actions menu closes when you click, tap or press Escape away
  from it.** On the Devices page the "⋮" menu could only be closed by pressing
  the same button again or by choosing "Remove device". Escape now closes it and
  returns focus to the button, and a tap outside dismisses it without activating
  whatever sits underneath. Reported by @iroQuai.

- **A highlight synced from KOReader is now attributed to the device it came
  from.** The Highlights page read only the manual override, never the origin
  the sync recorded, so a freshly synced highlight said "Unknown device" even
  though the server knew better. Assigning one by hand then answered "Assigned
  to Deleted device" — over a write that had succeeded — because the page's
  name lookup was built per book while the dropdown offers every device you
  own. The assignment message can also be dismissed now, instead of leaving
  Undo as the only way out of it. Reported by @iroQuai in #2075.

- **A public shelf now shows its books to everyone who can see it in the classic web view, shelves API, and OPDS.** With per-user libraries (My Library) turned on, a shared shelf listed only the books a viewer already owned, so sharing a shelf with someone surfaced nothing new to them. Its books are now listed regardless of membership, and nothing joins anyone's library just by appearing on a shelf. Language, content, archived, and hidden-book filters still apply, and private shelves are unchanged. Reported by @iroQuai.

- **Hardcover auto-fetch no longer repeats ambiguous work indefinitely.** Each book now has at
  most one pending match-review item, refreshed with the newest candidates instead of duplicated.
  Books whose match was rejected are excluded before Hardcover is searched again, and upgrades
  collapse existing duplicate pending items while preserving reviewed history. Reported by
  @magdalar in #2103.

- **Hardcover's automatic ID crawler can now be turned off on its own.** The Run Schedule on the
  CWA settings page has a `Never (auto-fetch off)` option, so the crawler stops without disabling
  Hardcover reading-progress or annotation sync — previously the only off switch was Enable
  Hardcover Sync, which turned off all three. Reported by @magdalar.

- **An unrecognized Hardcover auto-fetch schedule is now diagnosed instead of silently doing
  nothing.** A stored value the scheduler does not recognize is logged and falls back to the weekly
  default, the Run Schedule control displays that effective weekly fallback, and the settings page
  refuses to persist an unrecognized value in place of the one you already had.

- **A Kobo reader that was plugged into a computer and then unplugged no
  longer loses its downloaded-book state on the next sync.** The server now
  recognizes books it already sent to that same reader even when the reader
  returns an incomplete or reset sync token after the USB connection.

- **Book pages no longer scroll sideways after books are imported.** Internal
  retry-safety data stays out of displayed and editable book identifiers, while
  legitimate long custom identifiers wrap within the page on phones and other
  narrow screens.

- **Native Windows source checkouts no longer fail at startup because `fcntl` is
  unavailable.** Restore, Kobo exchange capture, and Kobo PATCH spool locks share
  a platform helper using POSIX `flock` or Windows `msvcrt` byte-range locks.
  Restore still refuses a lock held by another process. If neither backend is
  available, locking explicitly degrades to a logged no-op; use one app process
  and avoid concurrent restore/service writers on such platforms. Thanks to
  Rol3333 for the Windows 11 / Python 3.11 report (#2168).

- **Adding advanced-search results to a shelf now includes every matching book.** The classic interface keeps results paged while adding books from all pages, including matches beyond the first 60.

- **New UI writes no longer fail with 403 behind upstream TLS termination (#2180).**
  The API Origin guard accepts same-host HTTPS origins when the proxy-derived
  URL is HTTP, while continuing to reject the reverse scheme downgrade and
  foreign hosts. Rejection logs now point to `TRUSTED_PROXY_COUNT` and
  `CWNG_TRUSTED_ORIGINS`, with bounded request values. Proxy documentation
  explains the hop count for HAProxy → traefik → container deployments.

- **Highlights made before Calibre-Web recorded what kind of highlight they were no longer stop a book from finishing its sync to your Kobo.** Those older highlights have no saved type, and Calibre-Web was reading that missing information as a disagreement with your Kobo rather than as something it simply did not know yet — so the book was held back for safety and could never finish. Calibre-Web now takes the missing detail from your Kobo, which is the only place it was ever recorded, and the book syncs. A real disagreement, where the two sides genuinely say different things, is still held back.

- **A Kobo highlight follows its text after the book is re-converted.** When a
  book's file changes and the highlight is moved to the new chapter, the device
  is now sent the new location instead of the span the highlight was made on,
  so it appears on the right page after the re-download (#2224).

- **The read icon on a caliBlur book cover no longer opens a reader that cannot show the book.** On a book whose only format is MOBI or AZW3, it opened a new tab with a "Not Found" error, even though the file was fine. Those covers no longer show the read icon, and clicking the middle of the cover opens the book's details like the rest of the cover does. On readable books the icon opens the same format as the detail page's "Read now", and audiobooks still open the player. Reported and first fixed by @splitsec2 (#2249, #2250).

- **Marking a book as read now marks it Read on Hardcover.** With Hardcover sync turned on and your own Hardcover API key set, marking a book read from the book page, the new UI, bulk edit, or the KOReader library plugin adds it to your Hardcover library as Read, or moves it to Read if it's already there. Marking a book unread doesn't change anything on Hardcover. Books that only have a `hardcover-id` (no edition) now also turn Read on Hardcover when a Kobo or KOReader finishes them; before, they stayed on "Currently Reading". Thanks to @ashtakom for the report (#2289).

- **Books open even when checking a synced reading position stalls.** Exact-position validation now has a short deadline and falls back to the synced percentage. Slow location indexing no longer blocks the first page, and a late result respects any page turn you have already made.

- **Books can reopen at the exact saved reading position on plain-HTTP home servers.** Archive validation now works without HTTPS, while keeping the reader responsive and falling back to percentage resume when validation takes too long or the book has changed.

- **Resume at your Kobo reading position in the web reader.** When the synced Kobo location can be matched to the EPUB being opened, the web reader now continues at that exact span instead of approximating it from a percentage. Saved browser positions still receive a resume offer; unavailable locations keep the existing percentage fallback.

- **Continue in the web reader from your other device.** The new web reader opens at the exact synced Kobo span when it can verify the book and resolve the position, with the synced percentage as a fallback. When a device has since superseded a known browser position, a dismissible resume button lets you choose when to continue there. Existing browser bookmarks are preserved. Thanks to @uschi1 for reporting the missing inbound sync in #324.

- **Dutch readers can tell the Compact and Dense library layouts apart.** The
  Library View density picker offers Comfortable, Compact and Dense, but Dutch
  translated both Compact and Dense as "Compact" — so two of the three choices
  were the same word, and picking between them was guesswork. Dense now reads
  "Zeer compact".

- **Failed fulfilment tickets are preserved with useful recovery guidance.** ACSM and LCPL uploads
  now reach the failed backup even when Calibre does not recognize the input format, browser-upload
  sidecars are cleaned up after failed kepub fulfilment, and raw licence files are never retained as
  book formats. Reported by @jakejoh.

- **Image-neutral maintenance commits no longer trigger needless dev container
  rebuilds.** CI now derives image relevance from the Docker build-context
  policy while retaining explicit checks for out-of-context build inputs.

- **“Set up My Library for all users” leaves the public Guest account unchanged.**
  The bulk setup action now migrates only non-anonymous accounts, reports that
  Guest was skipped, and keeps the per-user control available when an
  administrator deliberately wants a curated public library.

- **The Account page's Devices and browsers card is easier to scan and act on.**
  Reading sources now appear as clear rows with a browser or e-reader icon, and
  the three identical links are replaced by one primary "Manage devices and
  browsers" action plus a quieter "Pair a Kobo or KOReader" link, so the
  redundant jump to the browser section is gone. The card also no longer claims
  there is no reading data while it is still loading, and the empty state
  explains when devices and the browser source appear.

  Single annotations use the singular count label.

- **Devices and browsers page** — The Devices and browsers page now matches Account, with clearer e-reader and Browser sections, consistent spacing and actions, readable pairing settings, and correctly singular annotation counts. Long source names fit narrow screens, and pairing steps are numbered. Loading and failed-list states keep the page heading and offer a retry; slow rename and removal requests cannot start overlapping changes, and keyboard focus returns correctly when actions finish or are canceled.

- **Account forms fit on phones.** Paired profile, font and password fields now stack below 600px wide, so dropdowns show their whole value and Safari no longer scrolls the Account page sideways.

- **Clicks just below the one-line Help notice reach the page.** The dismiss button's enlarged target now stays inside the notice.

- **The User administration page lines up again.** "New user" and "Set up My
  Library for all users" now sit together as one right-aligned action group
  instead of scattering across the header (on phones the second button was
  crushed into a one-word-per-line column); the explanatory notes under Library
  contents now align with the option text they describe; and the section's
  separator rule spans the full card width like its neighbors instead of
  starting after the heading. Device administration's header now matches the
  same idiom, and the per-user action buttons share one size.

- **Admin navigation is compact and fully scrollable.** Shorter, single-line
  labels and denser spacing keep the 240px context sidebar easy to scan, while
  short desktop viewports can now scroll all the way to Logs even when a notice
  banner is visible above the page.

- **Keep highlight device selectors reachable.** Highlights and notes now size
  their virtualized rows to the rendered content, including notes, device group
  headers, and selection controls on desktop and touch screens. Long highlights
  no longer overlap the following row or hide their device selector beneath it.
  Large lists still unmount off-screen rows and preserve the visible passage
  when row measurements change.

- **Highlights, notes, bookmarks, and reading progress survive removing a book
  from My Library.** They stay intact and readable from the annotation archive,
  including when the personal library becomes empty and when viewing data by
  e-reader. Re-adding the book resumes from the same retained reading state.

- **Pages no longer fail with a server error for a moment right after the
  server starts.** At startup, the Kobo KEPUB check (on by default) saved its
  progress through the database session that web pages were using at that
  moment. A page, OPDS feed or Kobo sync request that arrived during the save
  could fail with a 500, logged as "This session is in 'prepared' state".
  Background tasks now save through a session of their own. The same fix
  covers the Kobo KEPUB repair, the download record written by auto-send, and
  Send to eReader, which could e-mail the library cover instead of your
  personal cover if a page was saving at the same moment. The KEPUB repair now
  reports a completion marker it could not save as a failure and runs again on
  the next start, instead of claiming success.

- **Catalogue sign-in applies the same pacing to every login type.** Repeated wrong passwords from an OPDS client now slow down the same way whether the server signs people in locally or through LDAP.

- **Concurrent My Library removals can no longer empty an administrator-managed
  account.** The last-book rule is now enforced by the same database statement
  that removes membership, including when app.db uses rollback journaling on a
  network share. Batch removal results also disclose the next-sync Kobo removal
  and preservation of reading data, matching the one-book action.

- **Book pages offer only the shelf changes you can make.** The classic book page's "Remove from shelf" menu listed public shelves to readers without the "Edit public shelves" role, whose removal the server then refused, and it appeared with nothing in it when only another reader's private shelf held the book. It now lists the shelves you can change and is hidden when there are none. In the new UI, the Add to shelf menu and the bulk bar no longer offer a public shelf you made before an admin took that role away, which the server also refuses.

- **A refused bulk removal now says why.** Accounts that cannot browse the
  global library are not allowed to empty their library completely, so
  selecting everything left one book behind and reported only that it "failed".
  The reason is now shown, once, however many books it applies to — and an
  oversized batch reports its limit instead of failing silently.

- **The catalog no longer gets stuck showing one oversized book per row in
  Safari.** A transient browser layout could report one full-width grid column
  even when the available space fit a complete row, causing the catalog to load
  only two books and preserve that incorrect layout. Column measurements now
  have to agree with the grid width, card minimum, and gap before they can
  control pagination.

- **The library grid no longer collapses to one card per row after a hard refresh.** A first-layout race could measure the catalog grid while it had no width; the single resolved track that comes back was accepted as a real one-column layout and stuck. Measurements are now rejected until the grid's own width can actually fit its minimum card, and the grid self-heals within a frame if an early read slipped through.

- **Catalog first-load column regressions are now caught before release.** A
  continuous browser watchdog checks that the rendered grid and the column count
  accepted by virtualization converge on the available-width formula, including
  opt-in Chromium and WebKit runs with deliberately staggered stylesheet and
  JavaScript responses. Grid mutations and resizes timestamp actual healthy/bad
  transitions. Synchronous DOM, CSSOM, declaration, class/dataset, and Typed OM
  hooks evaluate the same healthy/bad invariant predicate immediately before
  and after the browser write; only a truth flip licenses measured time, so
  irrelevant properties and truth-preserving geometry changes cannot turn a
  coincident layout state into a false failure. Bad-to-differently-bad writes
  update diagnostics without splitting the episode. Nested hooks share the
  outer measurement and do no work until the grid exists.
  Asynchronous stylesheet/font/observer notifications remain diagnostic unless
  an exact synchronous state-changing surface brackets them. Measured bad
  durations accumulate across brief flaps without turning healthy stalls into
  failures. Safety-only
  observations remain visible diagnostics but deliberately contribute no
  duration: the small named gap is preferable to inferred or coincident timing
  that can produce both false reds and false greens. Any violation still active
  at settle fails unconditionally.

- **The catalog grid no longer collapses to one book per row in Safari.** The
  windowed catalog now gives each virtual row an explicit copy of the measured
  column layout instead of relying on WebKit to propagate `auto-fill` tracks
  through a CSS subgrid. Chromium and Safari-engine checks now verify the cards'
  rendered row and column positions, not only the healthy parent grid.

- **Back-to-back main updates no longer leave the release train blocked by a
  cancelled image build.** When an unchanged commit cannot alias its required
  ancestor image because that producer was cancelled or failed, CI now builds
  the exact commit and publishes its immutable image tag automatically. Because
  that is a real build rather than a tag copy, it also advances `:dev`, so a
  dev-channel deployment restarts on a commit that would previously have been
  skipped. The image content is unchanged — such a commit touches nothing the
  image is built from.

- **Concurrent book downloads no longer fail during metadata embedding.** Calibre exports coordinate with other library operations, and a failed export serves the original file instead of advertising a missing temporary file. Each download keeps its own unique staged filename so another reader cannot overwrite or delete it. KOReader filename matching uses the filename delivered to the client.

- **Container startup now treats persisted settings and Python import paths as
  explicit trust boundaries.** Ingest timing values read from `cwa.db` are
  validated as non-negative decimal integers before the shell uses them, with
  malformed values falling back to their documented defaults. The web and
  first-run units also ignore `PYTHONPATH` and user-site hooks while retaining
  the image's editable application install, so mounted configuration cannot
  unexpectedly replace the `cps` package that starts.

- **Convert Library actually converts again after an ingest, and a failed conversion is reported as failed.** The ingest processor removes the shared temp conversion directory when it finishes, and Convert Library never recreated it, so every run after the first ingest wrote conversions into a path that did not exist and added nothing to the library. The run still reported each book as converted and imported, because the conversion and import commands could not raise the error their handlers were written to catch. Convert Library now creates that directory itself, recreates it if an ingest removes it mid-run, and reports a non-zero exit from ebook-convert, calibredb or kepubify as a failure, with the tool's own error in the log. (#2251, thanks @splitsec2 for the diagnosis and fix in #2252)

- **Convert Library no longer reports "No books found" on a full library when Calibre prints a warning.** When Calibre's config directory is not writable it prints "No write access to … using a temporary dir instead" into the same output as the book list, and Convert Library gave up on the whole list. It now reads the book list around that warning and keeps the warning in the log, where it points at the config directory to fix. (#1954, thanks @AliceTCrowe for the log that showed it)

- **The cover picker now asks every source for the book's title and author, and tells you when a source refused instead of "No results".**
  It used to search all sources with the book's ISBN alone, which most catalogues and shops cannot resolve for an
  edition they do not stock; on one household library that turned a well-known novel into "1 of 15 sources
  answered". A source that rejects the configured key (Hardcover), runs out of shared quota (Google Books,
  ComicVine) or blocks the request (Amazon) is now labelled as such, with the remedy, in both the cover picker
  and the metadata search. You can also re-run the sources with your own words from the picker's toolbar, and
  the server log carries one line per search naming each source's outcome. Kobo searches with non-ASCII titles
  or authors no longer fail with HTTP 400.

- **Setting a cover no longer fails with "not a valid image file" when the server cannot create files in the book's folder.**
  A folder owned by another user (for example one created by a root process on a network share) blocked every cover
  change since v4.1.43 because the new cover was staged as a sibling file first. When the existing cover itself is
  writable, the server now replaces it in place instead of refusing; when it is not, the error names the folder and
  the user ids involved instead of blaming the image.

- **Pasting an image link into the cover picker no longer fails with "Server returned HTTP 403" on hosts such as Wikimedia, and links copied from Google Images now work.** The
  server identifies itself when it checks and downloads a cover, retries with a normal download when a host refuses the
  quick check, and uses the image behind a Google Images results link instead of the results page. When the check itself
  fails, the reason is shown under the field instead of a silently disabled button.

- **Queued device downloads now recheck the user's current library and content
  restrictions before sending the book.** Removing a book from a user's view
  now revokes an older queued delivery instead of leaving a stale download
  available.

- **Book deletion now reports what actually happened.** Bulk actions count and
  list failed books, leave only those books selected for an immediate retry,
  and distinguish a completed database deletion with incomplete file cleanup
  from a clean success.

- **Device action recovery** — Device management now explains failed rename, removal, and undo requests and keeps the action available to retry. Canceling a removal returns keyboard focus to the device's action button, and the page uses one main landmark for screen readers.

- **Large e-reader libraries no longer load thousands of books into the Devices page at once.**
  Device inventories now load a bounded 200-book window and show how many books are displayed out
  of the complete latest inventory.

- **Fully verified pull requests no longer get blocked by a short SPA test
  dependency-install timeout.** The E2E lane now gives cached frontend and
  Playwright setup enough time to survive registry stalls, avoids optional npm
  network passes, and reuses its installed dependency tree for the SPA overlay.

- **KOReader sync no longer moves a Kobo back to an earlier page.** Progress
  shared between the two readers now preserves the furthest portable position,
  including on a KOReader device's deliberate rewind.

- **Adding a globally visible book to a shelf now adds it to My Library first,
  even outside the new web interface.** The API and classic shelf actions now
  enforce the documented server-side rule. Administrator-managed accounts get
  an actionable permission message instead of an invalid-book error, while a
  genuinely missing book remains a 404.

- **Cover writes are staged and decoded before publication.** A failed write,
  image validation, or metadata commit never touches the existing local or
  Google Drive cover. After a successful metadata commit, local covers publish
  with an atomic rename and existing Drive covers update on the same file ID;
  publication failures trigger metadata compensation.

- **An interrupted cover publication is cleaned up on the next startup.** A
  process death between the metadata commit and cover publication can still
  leave metadata claiming a cover that was not published. On the next startup,
  the orphan stage is logged and removed without guessing whether to publish it.

- **Kobo sync confirmations survive long periods offline.** Returning after
  more than seven days now records the final page as delivered instead of
  sending its books again and risking a Nickel re-download.

- **Factory-reset Kobo devices receive every saved reading position in large
  libraries.** Reading progress and read status now drain through one ordered
  page instead of letting a recently read book skip older pending states.

- **One Browser source per account:** Reading in different browsers or computers now uses the same source. Upgrades consolidate existing browser sources while preserving annotations, notes, shared bookmarks, device assignments, and old source links. Physical e-readers remain separate.

- **Simultaneous reading-position syncs now preserve the furthest real
  bookmark.** KOReader, Kobo, and browser writers now arbitrate each position
  update inside the database, so a delayed lower percentage cannot replace
  newer progress or discard a KOReader locator.

- **Global book details:** Removed books opened through the whole-library catalog no longer show retained reading progress or personal flags. Books still in My Library or actively shared on a public shelf retain their saved state.

- **Global Library books keep their real covers before you add them.** Cover
  images are global metadata, so browsing the archive no longer replaces a
  non-member book's cover with the generic Calibre-Web NextGen card.

- **The New UI now uses your browser's language when you browse as a guest.** With anonymous browsing on, the classic pages already followed the browser's language, but the New UI always showed English. It now follows the browser's language too, falling back to English when the browser asks for a language the server doesn't have. Signed-in accounts still use the language saved in their settings. Reported by @tbnobody (#2247).

- **Opening Hot Books no longer erases other people's download history.**
  The Hot Books page and the OPDS Hot Books feed deleted every account's
  download records for any book the viewer could not see: a book they had
  archived or hidden, or one outside their allowed tags, language, own
  library or OPDS shelves. One look by a restricted account could empty the
  download history of most of the library. The lists now leave those
  records alone and remove only the records of books deleted from the
  library.

- **Hot Books shows full pages and the right page count for accounts that
  cannot see every book, and the OPDS Hot Books feed now has more than one
  page.**

- **Impact-map currency and recall misses are visible in CI.** CI publishes a fresh map, recall report, and currency summary. Stale snapshots and misses caused by source relocation or removal remain advisory. Missing history and generation errors fail the required test summary, but Impact Map failures never authorize an automatic revert. Publication guards protect repository inputs and linked targets, and repeated refreshes invalidate obsolete currency metadata. The committed snapshot retains an eight-hit recall floor while accepting improvements; call accounting is also checked on freshly generated graphs.

- **Automatic ingest protects retries, startup copies, and destructive automerge overwrites.** CWNG hashes a staged snapshot of the persistent source separately from any converted output, then commits the database row and identifier in one Calibre database transaction so nondeterministic conversions cannot duplicate on retry. Calibre's format-file writes are not transactional and may survive a database rollback; before an actual same-format overwrite, the incoming file must pass a bounded sanity check and every at-risk prior format is digest-verified into the bounded `processed_books/overwritten` recovery area. If the helper fails without committing the source marker, CWNG atomically replaces each affected format with its verified recovery copy before retrying. Books imported externally are recognized only when they carry the corresponding CWNG source identifier. Startup candidates require exactly 2.5 s of unchanged size at production defaults.

- **Imported books whose title sort is just their title now file under the right letter.** Many EPUBs carry a "title sort" that repeats the title word for word, and the import kept it as it was, so "The Donkey" sorted under T while "The Barn Door", which carried no title sort at all, sorted under B. When an imported book's title sort is identical to its title and your title-sorting rule would change it, the import now applies the rule. A title sort that differs from the title (a deliberate "Tolkien 01", say) is still kept exactly as the file has it. Books already in your library keep their stored title sort. Reported by @bcsteeve (#2219).

- **The Docker integration suite no longer reports success while skipping 48 of its tests.** The shared API-client fixture signed in without a CSRF token, which the login form rejects, and it treated that rejection as "no test environment available" — so every test needing an authenticated session was quietly skipped while the lane still passed, including the whole KOSync authentication and validation set. The fixture now signs in properly, verifies the session really is authenticated rather than trusting a redirect, and fails loudly when a reachable server refuses the test credentials.

- **Highlights on a book from your Calibre-Web library are no longer lost when your Kobo re-downloads it before that book has finished syncing to Calibre-Web.** Calibre-Web was passing your reader's cached Kobo tag along when it fetched the book's annotations, so Kobo replied "nothing changed" with an empty answer — and your Kobo, which clears a book's highlights during a download and refills them from that answer, was left with none. The same empty answer also stopped the book from ever finishing its sync, so it stayed exposed to the same loss on every later re-download.

- **Kobo annotation uploads and downloads are answered locally only for books whose annotation set Calibre-Web has fully seeded; other books continue through Kobo so partial server data cannot replace device highlights.**

- **Bulk edits now warn when only some selected books were updated instead of
  reporting that everything succeeded.** The warning identifies failed books.
  A book which failed after its files were renamed may now be inconsistent with
  its library database entry.

- **KOReader devices that only push reading progress now appear on the Devices page.** Progress pushes register a device when they include a stable `device_id`; pushes without one still save progress without inventing an identity. Repeat pushes from a device already on the page no longer write to the database every time, and a KOReader device you renamed keeps the name you gave it. As with Kobo, a single account holds at most 20 KOReader identities.

- **Book pages now keep short tag lists fully visible instead of replacing one
  or two tags with a wider Show all button.** Long lists still collapse on
  phones after 8 tags and on wider screens after 20. Reported by @magdalar.

- **Highlights on library-owned books can no longer be replaced by Kobo's
  stale copy when the library lookup fails mid-sync.** Calibre-Web replays its
  current complete snapshot or asks the device to retry instead of forwarding
  a cloud response that may be missing newer highlights and notes.

- **Kobo sync now preserves deletion progress when no archive changes are
  pending.** Empty archive passes no longer reset the reader's deletion cursor
  and make previously consumed tombstones eligible again on alternate syncs.
  A deletion missing from that physical reader's acknowledgment ledger is
  still announced even when its timestamp is behind the reader's cursor.

- **Kobo collection changes are retried when the database is temporarily busy.**
  Creating, renaming, deleting, or changing the books in a collection no longer
  tells the device that the change succeeded after its database write was
  rolled back. Book removals use the same fail-closed acknowledgement rule.

- **Kobo exact resume recovers after a slow conversion.** Completed positions are retained for five minutes, so reopening a book can resume at the exact span even when the first request fell back to a percentage. Requests keep their short deadline and bounded worker admission. Operators can adjust the budget with `CWA_KOBO_RESUME_TIMEOUT_SECONDS` (default: `0.05` seconds).

- **Kobo reading-position confirmations interrupted by a partial or store sync
  token are now retried.** Books that remain entitled are retried, while an
  entitlement removal cancels the device's pending repair state.

- **Kobo readers keep the server's furthest reading position when a book
  finishes downloading after its reading-state sync.**

- **A Kobo reading position survives the book being re-converted.** A re-converted book renames its chapter files and renumbers the kobo spans, so the reader's saved place pointed at bytes that no longer existed and the device opened the book at the start. The position's prose is now read from the previous book file and found again in the new one (a chapter that merely kept its old file name is not trusted); a position whose previous file is already gone is re-placed at the same fraction of the book. Device latches that moved are re-armed so the Kobo receives the new place after its download.

- **A Kobo keeps the right reading position after its book is re-converted.**
  When the server has moved a reader's position into the new file, the device
  restating its old spot at the same progress no longer overwrites that repair,
  so the next sync sends the reader back to the same prose instead of the old
  anchor.

- **Re-downloading a book on a Kobo no longer wipes its highlights, and a book is no longer re-sent just because the reader downloaded it.** When the KEPUB was built on demand from the stored EPUB, the book's clock advanced and the next sync told the device the book had changed, so it removed and re-fetched the book seconds after the reader had found her place. That materialisation now leaves the clock alone. After any download, the first annotation request from that device is answered from the highlights the server already holds instead of being forwarded to Kobo's empty cloud set, and highlights whose chapter no longer exists in the new file are re-anchored by their text so they still render.

- **The post-download highlight restore on a Kobo now actually engages.** The device fetches the book file without identifying itself, so the download alone could not tell the server which Kobo had just emptied its highlights. The restore is now armed by the sync that re-sends a book the device already holds, the download is attributed to the Kobo that just synced, and an annotation request made while the restore is armed is answered from the server's own highlights whether it arrives before or after the file download.

- **Resending one book to a Kobo no longer disturbs anyone else's Kobo.**
  **Resend one book to this Kobo** marked the book itself as edited, so
  every other account's Kobo that held it received it again as changed
  and downloaded it again. The resend now reaches only the Kobos of the
  account it was made for.

- **Kobo sync summaries now distinguish held books from removal replays.**
  `suppressed_replay` reports every same-reader fingerprint replay kept off the
  wire, while `suppressed_unchanged` reports only the unchanged held-book
  subset. The E2E gate also caches its version-matched Playwright browsers and
  stops a stalled browser installation after three minutes so it can be rerun
  promptly.

- **Picking up a book on your KOReader device after reading it on a Kobo opens at the sentence where you stopped.** Until now the hand-off went by percentage, which in a long book can be several pages away. The server now finds the Kobo's sentence in the EPUB your KOReader device holds, matching it through the book's text because the Kobo's copy is a converted KEPUB with its own file layout. This happens only when the server can prove the match: the Kobo downloaded the library's current KEPUB, the position is the Kobo's latest report, and your KOReader device holds the library's EPUB. Otherwise the hand-off stays a percentage, as before. Which position wins is unchanged: the furthest one.

- **Updating the server no longer tells an existing Kobo that its whole
  library is new.** The first sync after the update used to announce every
  book again, so each reader downloaded its library again and lost its place
  in every book. Each Kobo now keeps the books it already has: on the first
  sync after the update, on the syncs after it, on a sync after the reader
  lost its sync token (as after a USB eject), and when a magic shelf changes.
  This holds for a single Kobo, for several Kobos sharing one account, and
  whichever Kobo syncs first, including one paired after the update. It holds
  for servers updating from v4.1.43 and from older releases, which kept one
  delivery history per account rather than per Kobo.

- **What still arrives, once:** a book added or edited since the reader last
  synced; a book deleted from the library while the reader was away, as a
  removal; and a book an older version sent that nothing ever downloaded.
  That last case covers the books after the first hundred that older
  versions announced in a way an empty Kobo ignores (#1735), and a sync
  whose reply never reached the reader. Those books now arrive as new books.

- **Known limits:**
  - The server records that an account downloaded a book, not which Kobo
    downloaded it. If one Kobo is missing a book that another Kobo on the
    same account, or a browser, downloaded, the update does not send it
    again. Use **Resend one book to this Kobo** on the account page, which
    sends that book again to every Kobo on the account, or **Force full kobo
    sync**, which sends each of them its whole library again.
  - A book is also sent again once if its download records are gone and no
    Kobo ever reported reading it. Until this release, opening **Hot Books**
    deleted every account's download records of the books its viewer could
    not see; the server cannot tell those books from ones a Kobo never
    received, so it sends them rather than risk one never arriving.
  - Three more cases apply only to a server updating from a release older
    than v4.1.43, which kept no delivery record per Kobo. A Kobo whose first
    sync after the update carries no sync position, for example after a
    factory reset or an automatic sync right after a USB eject, receives its
    library again once: the server cannot tell a reader that was reset from
    one that still holds everything. From v4.1.33 or older, the server had
    not recorded its Kobos yet, so a second Kobo on the same account is
    treated as new and receives its library again once. With **only sync
    selected shelves** and more than one Kobo on the account, a book that
    only a magic shelf selects is sent again once.

- **KOReader: books come back when their account does.** An e-reader connected to the wrong CWNG account and then back to the right one used to leave the right account's downloaded and sent books in the folder they were set aside in, so its home showed them only as covers to download again. They now return to the library, with their positions and notes. A folder set aside for someone with the same username on another server is left alone.

- **KOReader: the library home's messages are shown in full.** "No downloaded books here. Choose Show all books in the menu." was cut off after "in the me…" on a Kindle; a message now shrinks to fit instead.

- **KOReader: a failed pairing says what went wrong in plain words.** A Kindle pairing with a slow plain-http server showed "common/Spore/Protocols.lua:85: wantread": the https retry's error, in KOReader's internal terms. It now reports the first attempt's cause ("the server took too long to answer"), calls an https request to a plain http port by that name, and never shows where in KOReader's code an error was raised.

- **KOReader: pairing waits out a slow server for as long as the code lives.** A Kindle gave up after a dozen slow answers ("Lost contact … while waiting for approval") although the code had minutes left, and the approval then arrived for no one. It now keeps asking until the code expires, polls less often when the server asks it to, and says it lost contact only if the server was silent at the end.

- **Switching between KOReader and the web reader opens the same page, not just the same percentage.** When your e-reader holds the same EPUB file the web reader shows, the web reader now opens at the exact place you stopped on the Kindle or other KOReader device, and KOReader opens at the exact place you stopped in the browser. Before, each hand-off went by percentage and could land several pages away. When the device holds a different copy of the book, the hand-off stays a percentage, as before. Which position wins is unchanged: the furthest one.

- **Highlights convert between KOReader and the web reader in many more books.** Chapters whose HTML head leaves tags such as `<meta charset="utf-8">` unclosed, common in calibre-converted and retail EPUBs, no longer stop their highlights from appearing on the other reader.

- **The web reader's reading sources list your KOReader e-readers.** A Kindle or other KOReader device shows where it last was in each book, and can be opened at that exact place when it holds the same file.

- **KOReader: a device moved to another account no longer shows the first account's books.** Connecting an e-reader to a different CWNG account now moves the previous account's downloaded and sent books out of the library folder, with their positions and notes, into a folder named after that account, and says where they went. Their names, which carry the other server's book numbers, can no longer block the new account's books.

- **KOReader: connecting from the menu ends on the library.** The menu the connection started from used to stay on screen, still offering "Connect this device", after the device had connected.

- **KOReader: the pairing screen gives an https server's address with https.** An address shown without it sends a browser to plain http, which an https-only server refuses.

- **Highlights and exact positions now carry between KOReader and the web reader in Project Gutenberg books.** Gutenberg EPUBs, and other books whose chapters are `.html` files with tags written like `<a id="…"/>` or `<div/>`, are read differently by the browser than by KOReader. Until now the server refused to convert positions in those chapters, so highlights did not cross over and hand-offs fell back to a percentage. The server now works out the browser's reading of each such chapter as well, and converts a position when every piece of text lines up between the two readings. If anything is moved or hidden, for example text a table pushes out of place, that chapter keeps falling back as before. This adds the `html5lib` package (MIT license) as a dependency.

- **Opening a book and closing it without reading no longer sends a reading
  position.**

- **Signing in with an app password no longer gets slower as more app passwords
  exist.**

- **A book with a long title in Russian, Chinese or another non-Latin script
  can be sent to an e-reader.** Its file name was cut to 180 letters, which in
  those scripts is more than the 255 bytes an e-reader's file system allows, so
  the device could not save it.

- **The server log no longer says KOReader highlights were lost when they were
  only sent again.** KOReader sends a book's highlights each time it syncs, and
  the ones the server already had were logged as "NOT stored", a warning on
  every book opened. They are now counted as unchanged, and the warning is kept
  for highlights the server really did not store.

- **The fast test lane no longer starts a Docker container for tests that don't need one.** Enabling KOReader sync for the integration suite was applied to a whole module, including a class of pure helper tests, so the quick lane quietly booted a container to run three tests that never touch it. The fast lane now refuses, by name, any quick test that depends on a container.

- **KOReader: an e-reader keeps sending its reading position after another device has saved one.** On a server with a time zone set (for example `TZ=America/New_York`), the position a device pulled carried a time several hours in the future. The KOReader plugin then took that position for a newer one from another device and kept its own to itself, so a Kindle stopped reporting its place for hours after the web reader or a Kobo had saved one. The time is now the moment the position was saved.

- **The KOReader sync setup page is reachable from the new UI.** Its only link
  lived on the classic admin screen, so with the new UI as the default surface a
  KOReader user could reach the e-reader manager — which shows the inventory and
  free-space figures that plugin reports — with no route to the plugin download
  or the install steps. The e-reader page now links to both the KOReader and the
  Kobo setup pages.

- **An unauthenticated sync request now answers "Unauthorized" instead of "Bad Request".** Every KOSync error was reported with HTTP 400, so a request with missing or wrong credentials came back as a malformed request even though its own body said `Unauthorized` — leaving a reader unable to tell "sign in again" from "that request was broken". Authentication failures now use 401, matching what the rest of the sync endpoints already did; every other error is unchanged.

- **LDAP sign-in checks credentials more strictly.** Every sign-in path now applies the same password check before contacting the directory.

- **Reading recorded before this build knew how to timestamp it no longer disappears from Recent.** Positions saved before `bookmark.updated_at` and `kobo_bookmark.created_at` were added carry no clock; they now rank below reading that does, rather than counting as never having read the book.

- **The two reading-position tables are now indexed by how they are read.** `bookmark` carried no index at all and `kobo_bookmark` none on its parent, so every lookup of a saved position scanned the whole table — including the ones the reader makes each time you open a book.

- **Local development state under `local-dev/` can no longer be staged accidentally.** Every new rig directory is ignored by default, while the checked-in compose and emulator source files remain committable.

- **A broken interface language can no longer lock you out of your own
  settings.** The language stored on your account is used on every page, but
  nothing checked it was one the server actually ships — and if a bad value got
  in, the profile page you would use to fix it was the page that stopped
  working. Pages now fall back to a language you can read, and every place the
  setting can be saved checks it first. Regional tags like `pt-BR` are
  understood rather than refused.

- **Smart shelves with rule groups open in the new UI's editor.** A smart shelf built in the classic editor with "Add group" (for example "tag is not X, and tag is A or B") crashed the new UI's edit page with `can't access property "includes"`. The editor now shows each group with its own "all rules / any rule" choice, keeps every group when you save, and can add and remove groups itself. Reported by @vinxa (#2257).

- **Switching accounts in the new interface can no longer show My Library data
  cached for the previous account.** In-place password and magic-link logins now
  hold the new identity back until all account-specific queries and saved
  catalogue pages from the prior session have been cancelled and removed.

- **My Library navigation** — Removed books and the previous whole-library view no longer reappear when returning to a cached catalog. Loaded pages reset coherently after membership changes, including uncertain batch outcomes.

- **Interrupted account setup** — Administrators can see accounts still awaiting setup, retry them, or undo the original operation. Incomplete setup cannot be dismissed as finished.

- **Public-shelf reading** — Shared books offer browser reading, downloads, and the reader's own notes without requiring personal-library membership; reader and download permissions remain enforced.

- **Shelf picker accessibility** — The open picker expands the book actions instead of covering active download links or tags, preserving usable touch targets and Escape focus restoration.

- **Setting up My Library for every account now keeps its original Undo snapshot before changing any account.** Interrupted setup can resume safely after a restart, failed accounts can be retried without reseeding completed selections, and Undo also restores a partially completed setup. Concurrent administrator requests cannot replace or undo a running setup.

- **My Library:** Saved catalog views refresh after a single-book add or removal loses its server response, preventing a committed removal from reappearing when you return to the library.

- **Bookmarks and highlights saved before Calibre-Web recorded their text no longer stop a book from finishing its sync to your Kobo.** Those older entries have no saved text, and Calibre-Web was reading that missing text as a disagreement with your Kobo rather than as something it simply did not have yet — so the book was held back for safety and could never finish. Calibre-Web now takes the text from your Kobo, which is where it was recorded, and the book syncs. If the two genuinely hold different text, the book is still held back and your copy is left untouched.

- **Cover writes are now crash-safe.** Global covers publish only after their
  metadata transaction succeeds. Personal covers publish under an immutable
  version name before the preference transaction points at them, so a failed
  database commit cannot make a committed preference serve different bytes.

- **Personal covers no longer re-download held Kobo books.** Changing the image
  leaves the entitlement fingerprint and device ledger alone, while the
  authenticated cover endpoint and EPUB/KEPUB delivery use the current user's
  image without exposing it to another account.

- **Removing a book from My Library now says what happens on each reader.**
  The confirmation distinguishes Kobo's built-in sync, which removes the book
  on its next sync, from OPDS and KOReader, which keep copies already on the
  device while the book leaves their library and OPDS feed.

- **Polling ingest:** New or replaced books are discovered even when Docker Desktop or a network mount caches directory timestamps. A bounded reconciliation scan prevents files from waiting indefinitely while keeping the lightweight polling optimization between scans.

- **On every page of the new UI, for as long as the "Try the new Help menu"
  notice was on show, an animation was running on the browser's main thread —
  whether or not anything was moving on screen.** The
  small arrow in the "Try the new Help menu" notice at the top of the app is
  nudged back and forth on a loop. Because that nudge was applied to the icon
  drawing itself rather than to a box around it, Chrome cannot hand it to the
  graphics card and has to redraw it in the same place it runs the page — so
  the app recalculated styles about sixty times a second on every screen, for as
  long as the notice was on show. On a phone that is the difference between a
  scroll that stutters and one that does not: measured on a book page at 390px
  with the processor slowed 20x, one 20-second scroll spent 3,251ms of main-thread
  work, 1,169 style recalculations, 22 dropped frames and 125ms of input delay;
  with that one animation switched off it was 399ms, 0 recalculations, 1 dropped
  frame and 12ms. The animation now runs on a wrapper around the icon, where the
  graphics card can take it — it looks exactly the same. The same mistake was
  found and fixed on thirteen more spinning icons (library refresh, Discover
  shuffle, duplicate scan, cover picker, reader, upload), so a page that is
  loading no longer competes with itself for the main thread. The app's shared
  loading spinner already animated a box rather than an icon, so it needed no
  change. Reduced motion is honoured exactly as before, wherever it was
  honoured before. Measurements are from Chrome; the fix
  costs nothing on any other browser.

- **Book and format deletion no longer reports success when cleanup fails.** A
  failed delete now produces an error, while a book whose database row was
  removed but whose files remain returns and displays an explicit warning
  instead of an empty success response.

- **Deleting books in the new interface now follows the same permissions as
  classic Calibre-Web.** Whole-book deletion now requires both “Delete books”
  and “Edit books”. Accounts that have delete permission without edit
  permission will no longer see or be able to use the new interface's single
  or bulk delete controls.

- **The Duplicates sidebar link now appears for the people who can actually use
  it.** Editors can discover the page, while upload-only accounts no longer see
  a link that leads to a permission error. Administrators remain unchanged.

- **Text files can be scrolled with the keyboard again.** The plain-text reader
  puts its content in a scrolling panel, and that panel could not be reached by
  the Tab key — so on Safari, which includes every browser on iPhone and iPad,
  a reader using a keyboard could not move through a long text file at all.
  The panel now takes keyboard focus and shows a focus ring when it does.

- **Font size, line height, margins and theme chosen while reading now stay put at the next chapter in the new UI's reader.** A change applied to the page you were on, but as soon as the reader moved into the next chapter (or back into the previous one) it snapped back to what the book opened with, while the appearance panel still showed your new value. Reported by @futsiang76 (#2254).

- **Footnote markers and other in-book links now stay in the book.** On iPhone
  and iPad Safari, tapping a footnote marker in the browser reader replaced the
  book with the library home page inside the reader. Footnote and endnote
  markers — in either the EPUB 3 (`epub:type="noteref"`) or the DPUB-ARIA
  (`role="doc-noteref"`) vocabulary, and whether the note lives in the same
  document or another one — now open the note in a dismissible panel with a
  "Go to note" action, other in-book links move the reader to their target, and
  external links open in a new tab. Link targets are at least 24 px, so a
  footnote marker is reachable with a thumb. A reader window can no longer be
  handed a page of the app: a format the reader cannot open answers 404 instead
  of redirecting to the library.

- **The new UI reader's table of contents now shows every level of a book's outline, and every entry takes you where it says.** Books with parts, chapters and sections only listed the top level, so a long book could be navigated by part alone. Entries are now indented under their parent, a section entry opens that section's own page rather than the start of its chapter, and books whose contents file sits in a different folder from the rest of the book (common in converted Project Gutenberg books) no longer ignore a click on any entry. Reported by @futsiang76 (#2253).

- **Clear notes consistently in either reader.** Erasing a note in the classic
  reader now saves the same empty note as removing it in the new reader. Your
  highlight stays in place, and the cleared note stays out of displayed notes and
  text exports.

- **Kobo highlights can open in the web reader without changing your book format.** Native chapter paths now resolve correctly for nested EPUB packages and escaped filenames. The reader verifies the saved native location in the file it opened, or uses a unique exact passage when the original EPUB lacks Kobo spans. Existing EPUB reading positions and original Kobo annotation data are preserved. Uncertain locations keep their saved text and show “Location unavailable”.

- **Highlights from different devices remain separate when they cover the same passage.** Choose an entry in the highlights drawer to edit that annotation. Deleting one redraws any remaining highlight at the same location.

- **Browser reading sources are clearly separated from physical e-readers.** Source totals and assigned annotation totals are labeled separately, historical untyped annotations remain accessible, and an unidentified browser source is identified explicitly. A device that has never reported its inventory no longer looks like a device that reported zero books.

- **The classic web reader opens its Annotations tab and jumps to the selected passage on the first click.** Both web interfaces reuse the same browser identity for highlights and reading progress, preventing an extra unidentified source merely from switching interfaces.

- **Selecting text opens highlight controls in Safari in both web readers.** A shared parent-side selection observer handles sandboxed books while keeping embedded book scripts disabled and avoiding duplicate controls in other browsers. Canceling and immediately selecting the same passage again also reopens the controls.

- **Opening a saved highlight or synced reading position lands on the correct page immediately.** Font and spacing are applied before the destination is measured, and selected margins remain consistent when opening chapters or resizing the reader.

- **Every saved highlight and book note has an Edit action in the reader drawer.** Editing works with keyboard and touch even when the passage cannot be located or Safari cannot forward clicks from the book. Removing a standalone note removes its empty row; removing a note attached to a highlight keeps the highlight.

- **Keep your reading passage while changing appearance.** Font, margin, line-height and column changes preserve the passage; appearance sliders no longer turn book pages when used with arrow keys.

- **The Convert Library and EPUB Fixer pages no longer error before their first run.** On an install where either service had never been started, every status poll returned a server error and wrote a traceback to the log. The pages now show that nothing has run yet. If a poll fails, the page says it lost contact and retries instead of silently freezing. The status poll also reads only the end of the run log instead of the whole file, as the cover and metadata enforcement page already did. Reported and first fixed by @TheFactor1 (#2227).

- **Books shared through a public shelf can now be opened, read and downloaded without first adding them to My Library, including managed accounts and OPDS readers using selected shelves.** Public sharing still respects content restrictions and reading/download permissions; private shelves, sending to an e-reader and native device sync remain scoped as before, and the book page keeps library actions such as favorites, shelves and a private cover for books in your library. Someone who edits another account's public shelf can add only books they can open themselves, so a managed account cannot share itself books outside its library.

- **Smart shelves now reflect personal-library additions, removals, mode changes and content restrictions immediately.** Unchanged selections retain their Kobo synchronization timestamp so refreshing a shelf does not resend its books.

- **Shelf counts in the new UI's sidebar stay in step with the shelf.** Archiving, hiding or merging a book left its shelf's count at the old number until the page was reloaded; the count now updates straight away. On v4.1.43 a shelf could also count books that had been deleted outside the app (for example in Calibre desktop), so the badge sat one or more above what the shelf showed until the shelf was opened in the classic UI; the count now includes only books that still exist. Reported by @theSeanO (#2235).

- **New UI Advanced Search no longer hides books on libraries with a Yes/No custom column.** The search sent no value for those columns and the server read the missing value as "No", so every search, even an empty one, only returned books with that flag cleared. An untouched Yes/No column now places no constraint on the results. (#2211)

- **An Advanced Search now survives opening a result, going back, and reloading.** The criteria are kept in the page address, so returning from a book or refreshing the tab re-runs the same search, and the address can be bookmarked. Pressing Search again with the same criteria now asks the server again, so edits made in another tab show up. (#2211)

- **Book covers no longer stay lit after a tap on phones and tablets.** On
  iPhone and iPad, a cover the reader had touched while scrolling, but never
  opened, kept its raised, ring-lit state until the next tap landed elsewhere.
  The cover lift now appears only for a pointer that can hover and for
  keyboard focus.

- **LDAP users can sign into the new interface on their first visit.** Directory accounts are created with the instance's configured defaults, and successful LDAP sign-ins reset the failed-login limits. Incorrect credentials remain rate-limited, and administrators can still disable account creation or password sign-in.

- **Library tiles no longer flash a grey highlight behind a cover you only touched while scrolling on a phone or tablet.** iOS
  paints its tap highlight on every touch that starts on a book tile — including touches that turn into a scroll and never
  open the book — so the grid flickered while browsing. Tiles now opt out of the tap highlight; tapping a tile still opens
  the book, and the keyboard focus ring is unchanged.

- **Turning single sign-on off no longer locks everyone out.** "Disable Standard Login" used to stay in force after the login type was switched back from OAuth, or after the last OAuth provider was turned off, which hid the username/password form and left no way to sign in. The password login is now withheld only while there is an OAuth provider on the login page to use instead, on both the classic and the new login pages. Reported in [discussion #2272](https://github.com/new-usemame/Calibre-Web-NextGen/discussions/2272) by @lgwapnitsky.

- **Clicking an Account or Help menu that opened on hover now keeps it open.** Clicking again closes it; touch, keyboard, Escape and outside-click dismissal remain supported.

- **Sign out text remains readable in dark and sepia account menus**, including keyboard focus.

- **"Unarchive selected" in the books table only unarchives.** Selected books that were not archived used to become archived; they now stay as they were. The table's archive column had the same problem when set to off.

### Security

- **SPA login, registration, magic-link, and password-reset requests now enforce their declared rate limits.** They were decorated with limits that nothing ever evaluated, so the new UI's auth endpoints accepted unlimited attempts. Successful password logins clear the caller's login buckets so legitimate users are not locked out by earlier attempts, and a breached limit returns a JSON 429 that reveals nothing about whether the account exists.

- **A login bucket is now scoped to one client address plus one normalized username.** Keying on the username alone let anyone lock a named account out of the instance from any address; a malformed username (for example a JSON list) previously raised inside the key function, fell into the fail-open path, and left the endpoint unmetered entirely.

- **Magic-link polling is sized for four full 10-minute sessions per shared address**, and the browser stops with a visible error instead of silently retrying a fatal response — while still retrying genuinely transient ones (network failures, 408, 425, and 5xx).

- **Device-scoped annotation and position reads now re-check the device owner's
  current filtered library at response time.** A later account-library or
  content restriction therefore removes the affected book from device and admin
  views instead of relying on older sync or queue state.

- **Inventory, removal counts, restore counts, and named deletion requests use
  that same live owner view and fail closed when its owner is unavailable.**
  Matched books that become excluded cannot be exposed or queued through these
  endpoints. Unmatched device files remain visible for explicit named deletion
  without being treated as books in the owner's library.

- **Text from inside a book is shown as text on the Convert Library and EPUB Fixer pages.** Both pages inserted the live run log into the page as HTML. The log echoes text from inside the library's books, such as EPUB metadata and converter output, so a crafted book could run script in the admin's session while a run was on screen. The pages now render the log as plain text, and the two status endpoints return JSON rather than HTML.

- **Browser reading and book deletion now follow the same roles in both interfaces.** Viewer-only accounts can read in the new interface without download permission, while download-only accounts can no longer open the browser reader. Permanently deleting a book, deleting one format, or bulk-deleting books now requires both “Delete books” and “Edit books”.

## [v4.1.43] - 2026-08-28

### Fixed

- Kobo no longer shows Download again for books you already have after a sync hiccup.

## [v4.1.42] - 2026-08-28

### Added

- **Runtime data paths can be configured without editing the installation.**
  Packagers can set `CWA_INGEST_FOLDER`, `CWA_CALIBRE_LIBRARY_DIR`, and
  `CWA_TMP_CONVERSION_DIR` from the process environment while existing
  `dirs.json` values remain supported as fallbacks. Requested with
  @chloeroform and @Thovi98 in #1611. Runtime values are normalized and
  validated as non-root, absolute, traversal-free paths before startup services
  use them.

- **New ingest setting: move a misplaced `ComicInfo.xml` to the archive root.**
  The ComicInfo.xml standard requires the file at the root of a `.cbz`; some
  real scan-group releases package it one folder down instead, alongside the
  pages, and every reader we checked (including ComicTagger and Komga) then
  silently gets no metadata from it. Off by default — turn it on in CWA
  Settings and ingest repackages a copy with the file moved to root before
  import, only when it's present but misplaced. Your original download is
  never touched.

### Changed

- **Environment settings now have one complete, drift-checked reference.**
  `examples/.env.example` documents every supported application, service, and test
  variable, and automated tests keep it synchronized with the code. Initiated by
  @Thovi98.

- **The "Delete book" control no longer looks like a page-wide warning.** It
  remains visible to users with delete permission and separate from everyday
  book actions, but now sits in a quiet, clearly labelled region instead of a
  filled danger banner. The existing confirmation is unchanged. Reported via
  the in-app feedback form.

- **Russian translation updated.** 31 previously untranslated strings now have
  Russian text — Kobo two-way sync settings, bulk-action results, and the
  annotations import summary. Contributed by @standhaftsohnsergius.

### Fixed

- **Local-only accounts can now sign in through the classic login form when
  an LDAP directory rejects their credentials.** The fallback accepts only a
  non-empty stored local password hash, so LDAP-imported accounts remain
  passwordless locally. LDAP outages, account-creation failures, and successful
  directory authentication also no longer show a misleading extra "Wrong
  Username or Password" message. Reported by @justemu
  ([#1903](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1903)).

- **Tag view no longer crams 5–6 columns.** The tags browse list now uses the same 300px column floor as the editor view (~4 columns), so tag names have room instead of ellipsis. Contributed by @0x5t4l1n (#1693).

- **An `.acsm` is fulfilled even when Auto-Convert is off.** An Adobe fulfilment ticket only
  reached its Calibre plugin when Auto-Convert was enabled; with the setting off — or with `acsm`
  on the Auto-Convert ignore list — ingest stopped short and printed guidance telling you to
  install a plugin you already had. A ticket is not a book, so the plugin is the only path to one;
  it now runs on every path. Books are unaffected: with Auto-Convert off, a book still imports in
  its original format. Reported by @jakejoh, following @auspex's original report.

- **Bare-metal startup and uploads survive unusable local configuration.** Read-only profile storage and invalid `PUID` or `PGID` values now warn and fall back instead of interrupting use.

- **Remote annotation updates are no longer queued when the matching local database change could not be saved.**

- **Two ingest runs can no longer run at once.**

- **Ingest keeps working after the post-batch follow-up.**

- **Database restores now recover from stale locks and refuse to run while ingest or cover enforcement is active.**

- **Automatic duplicate resolution no longer deletes a book when its reading data could not be moved.** The duplicate remains available and the group is reported as unresolved so it can be retried safely.

- **Annotations imported from a Kobo now retain their original creation time.** Kobo creation timestamps without an explicit offset are interpreted consistently with the device's paired UTC modification timestamps instead of being replaced by the import time.

- **The container healthcheck can no longer freeze the app it is measuring.**
  Database and service probes now run away from gevent's request thread, and a
  normal short-lived `metadata.db` writer lock uses a strictly bounded recent
  known-good result for that database object instead of parking every request;
  using that fallback emits an operator-visible warning. A lock-free corrupt or
  missing DB is degraded immediately; corruption behind a qualifying lock is
  only detected once the lock clears. Stale health can be reused for at most a
  five-minute grace; after that, the lock itself degrades the probe even though
  the database contents remain unknown.
  Longruns explicitly reported `down` are degraded, while the pre-existing
  `unknown` state (no `s6-rc`, timeout, error, or nonzero exit) remains
  non-degrading. Repeated checks retain at most one DB worker and one service
  worker even if filesystem I/O wedges. On slow ARM and virtual-machine hosts,
  HTTPS detection now has a one-second cap before curl's five-second cap, all
  inside Docker's seven-second outer cap, so a dead app still fails fast.
  Reported by
  [@hayvan96](https://github.com/hayvan96) and corroborated by
  [@chloeroform](https://github.com/chloeroform)
  ([#1799](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1799)).

- **Settings-database saves now keep their rollback boundaries without blocking
  unrelated reads or startup work.** Live backups include committed WAL data, and
  `NETWORK_SHARE_MODE=true` safely retains legacy behavior.

- **Fix issues occurring on bare metal setups.** The `user_profiles.json` file
  is now created by the Python application instead of rc script, and a `chown`
  operation uses the environment variables `PUID` and `PGID` instead of
  `1000:1000`.

- **"Make public" is no longer offered on a shelf you are not allowed to
  share.** Sharing a shelf needs the "Edit public shelves" permission, and the
  server has always refused without it, but the New UI's shelf page showed the
  button to every owner — so clicking it only ever produced *"you are not
  allowed to edit shelves"*. The control is now hidden when the permission is
  absent, matching the classic UI. "Make private" is unaffected. Reported by
  @iroQuai.

## [v4.1.41] - 2026-08-25

### Added

- **Kobo hardware experiments can now record the complete Reading Services
  exchange instead of relying on request-line access logs.** Operators can use
  a deliberately explicit private-data environment gate to capture the device
  request, the actual filtered request sent to Kobo, Kobo's raw response, and
  the final byte stream returned to the device for `checkforchanges` and
  annotation GET/PATCH calls. Credentials are redacted, records never enter
  ordinary logs or support bundles, and local retention is capped.

### Changed

- **Contributors no longer have to edit the same changelog insertion point in
  every pull request.** Each change now carries an isolated `changelog.d`
  fragment, and release preparation assembles the fragments deterministically.

### Fixed

- **A series added or changed in the library now reaches the Kobo copy of the
  book.** Download-time metadata embedding was removing the EPUB 3 collection
  metadata Kobo firmware reads, even when the stored KEPUB had already been
  corrected. The served KEPUB now carries the current series and index while
  retaining its cover marker, modified timestamp, refinements, and unrelated
  collections. Reported by @bjekel
  ([#1372](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1372)).

- **The small edit pencil under each book cover no longer looks like a dark
  sticker on the light, sepia and high-contrast themes.** It was drawn with the
  palette reserved for controls that sit *on top of* cover artwork — deliberately
  opaque and the same colour whatever theme you use, so it stays readable over any
  image. Since it moved out from over the cover and onto the card itself, that made
  it a near-black disc with a white outline on a pale card. It now uses the same
  quiet surface colours as every other control on the card, in every theme.

- **Pull requests opened before a release no longer fail their changelog CI
  check after that release is tagged.** The guard now considers only releases
  contained in the branch under test, while retaining the committed release
  ledger as a strict fallback when Git tag reachability is unavailable.

- **Cover thumbnails load faster, and the gap widens the bigger your library
  gets.** Every cover request searched the whole thumbnail table instead of
  going straight to the row it wanted, and the book grid asked for each cover
  twice — once for the WebP version and once for the JPEG. Both are fixed, so a
  page of covers now costs a fraction of the database work it used to. Reported
  by @ericsilberberg on Discord, who was running NextGen and stock Calibre-Web
  side by side and noticed pages populating more slowly here
  ([#1571](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1571)).

- **A comic dropped into the ingest folder now keeps the title, series, issue
  number, author and language its `ComicInfo.xml` already carries.** Auto-ingest
  ran a bare `calibredb add` for comic files, which does not read that embedded
  metadata, so a `.cbz`/`.cbr` tagged by ComicTagger, Kapowarr, Mylar3 or a
  well-tagged scene release landed as `<filename>` by `Unknown` — the same
  guesswork an untagged file gets. Uploading the identical file by hand through
  the web UI already read it correctly; ingest now does too. A comic with no
  embedded tags is unaffected. Contributed by
  [@rfsbraz](https://github.com/rfsbraz)
  ([#1690](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1690),
  [#1691](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1691)).

- **Kobo annotation uploads are no longer acknowledged when their JSON shape
  prevents CWNG from addressing the uploaded annotations.** Non-empty
  non-object bodies and non-empty non-list annotation batches now receive a
  temporary failure so the device retains the delta for retry, while legitimate
  empty sync and delete-carrying batches continue normally. Operators running
  the explicit private
  Reading Services diagnostic can also capture the body of a pre-authentication
  401 refusal in a separate, tightly bounded unauthenticated store. Repeated
  attempts for the same unresolved upload now share one protected recovery
  record, preventing one retrying device from exhausting the instance-wide
  spool and denying recovery staging to other users.

- **Kobo annotation recovery copies could be deleted by maintenance meant for a
  different folder.** The background job that expires old recovery records
  looked up which folder to clean when it eventually ran, rather than when it
  was scheduled, so a change in between could point it somewhere else. It now
  carries its target with it.

- **A highlight that fails to save no longer looks saved.** If the database
  rejected the write, the web reader still showed the highlight as created and
  a delete still reported success — the change was gone but nothing said so.
  Those paths now report the failure, and KOReader is told its push did not
  land instead of being acknowledged.

- **Slow storage no longer discards Kobo annotation recovery bodies.** If a
  durable spool write outlasts the request deadline, it now finishes in the
  background, and one following PATCH can also be admitted instead of being
  rejected merely because the first write is still completing.

- **A Kobo annotation upload now has a bounded local recovery record even if
  local processing throws before it can persist the delta.** Before parsing or
  dispatch, CWNG fsyncs the exact raw PATCH body and its new directory entries.
  Blocking storage work runs off the gevent hub behind a 100 ms request
  deadline; on timeout or any storage failure, the PATCH continues without a
  new record. Unresolved records are never evicted to admit a newer body, and
  transactional replacement restores the previous record set if a new write
  fails. Private retention remains bounded even when no new PATCH arrives. The
  device still receives the same explicit failure it does today when nothing
  was stored — recovery is in addition to that refusal, not a replacement for
  it.

- **Bulk actions now report partial failures truthfully.** Delete, read/unread,
  add-to-shelf, and metadata updates count each request separately; failed books
  are reported instead of being included in a false success total, and only
  confirmed deletions are removed from the library cache.

- **Restoring a Kobo backup no longer drops the annotations from most of your
  books.** The recovery importer only understood the chapter identifier that a
  Kobo writes for books whose EPUB keeps its package file at the top level. For
  every other book — the common case — it counted the annotations as
  unreadable and skipped them, so a restore that reported success could bring
  back a fraction of what the backup held. Those annotations now import.

- **Kobo PATCH recovery no longer commits a record after retention scheduling
  has already failed.** Timer admission now happens before the durable spool
  transaction, so a maintenance setup failure leaves the established recovery
  record set unchanged and the annotation PATCH still fails open.

- **Test-suite reliability: concurrent test processes no longer fight over the
  same lock file.** Several maintenance scripts guard themselves with a
  one-at-a-time lock in the system temp directory, which is correct when the app
  runs but meant any second process on the machine — a parallel test worker, a
  second test run, or the app itself — could make unrelated tests report
  failures. Each test process now gets its own temp directory.

## [v4.1.40] - 2026-08-23

### Added

- **The desktop sidebar now leaves more room for books without taking navigation
  away.** On mouse-and-keyboard desktops it stays as a narrow icon rail, then
  expands over the page when you hover over it or focus it with the keyboard.
  Touch devices and smaller screens keep the existing menu drawer. Proposed and
  contributed by @chloeroform ([#1019](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1019),
  [#1652](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1652)).

### Fixed

- **After opening a sidebar destination, the expanded desktop navigation could
  stay over the new page and block its left-side controls simply because the
  pointer was still resting over the item that was clicked.** The rail now
  stays collapsed while the pointer travels out toward the page; deliberately
  returning to the rail or focusing it with the keyboard still expands it
  without shifting the page content.

- **The Discover strip no longer changes its books when you return to the
  browser tab.** The earlier app-wide fix stopped most cached pages from
  refreshing on focus, but Discover's random-book request had its own rule and
  still fetched a fresh set. It now keeps the same picks until you deliberately
  shuffle or reload them. Reported by
  [@TangentFoxy](https://github.com/TangentFoxy) and fixed by
  [@chloeroform](https://github.com/chloeroform) ([#1628](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1628),
  [#1653](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1653)).

- **A book now takes you back to the list you opened it from instead of
  dropping you at the library root.** The back link returns to the same author,
  series, tag, publisher, language, rating, format, shelf, magic shelf, or
  discovery view (Hot, Discover, Top rated, Favourites, or Archived), so a
  filtered view no longer has to be rebuilt by hand. A library search also
  returns with its `?q=` query intact. Advanced search is an honest exception:
  `/search` returns to the search page with an empty form, not the previous
  criteria or results, because that page keeps its criteria in component state
  and puts nothing in the URL. The destination survives a reload of the book
  page, but the list's loaded pages and scroll position do not, so it returns at
  the top; a book opened from a deep link with no recorded origin still falls
  back to the library root as before. Opening a book from somewhere that is not
  a list — a notice banner on another page, for example — or going straight
  from one book to another shows “← Library”, because there is no list behind
  it. Reported by @Arjan61 in #666.

- **Smart shelves and other library activity now keep recording statistics when
  source-tree and container installs launch outside the application directory.**
  Those launches could not find the CWA settings database module, which filled
  the log with `No module named 'scripts'` errors and silently dropped activity
  records for smart shelves, searches, shelves, OPDS, Kobo sync, and related
  actions. Reported in
  [#1755](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1755).

- **Profile pictures and update reminders now follow the configured data
  directory instead of assuming every install uses `/config`.** Source and
  bare-metal installs could otherwise read or write the container paths, making
  a saved profile picture disappear from one interface or preventing it from
  updating, and making the once-a-day update reminder forget its state. Both
  files now live wherever the installation's configuration actually lives.
  Reported by [@Thovi98](https://github.com/Thovi98) and fixed by
  [@chloeroform](https://github.com/chloeroform) ([#1556](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1556),
  [#1678](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1678)).

- **A Kobo can no longer erase a book's local highlights when its Calibre-Web
  session expires or an admin has just disabled Kobo sync.** Those transition
  windows, plus alternate spellings of Kobo's `checkforchanges` request, could
  bypass the owned-book filter and tell the device to replace its complete
  local highlight set from the cloud response. Every equivalent request now
  reaches the same ownership containment; owned books receive an empty change
  list, while Kobo-store content continues to proxy normally.

- **Merging duplicate books no longer discards the newest copy of a highlight
  or note when both books carry the same annotation.** The merge always dropped
  the annotation attached to the book being removed, even when that copy held a
  later edit than the one on the book being kept. It now compares the available
  edit times and revision, then preserves the newest complete version and its
  sync state.

- **Deleting KOReader highlights from a heavily annotated book is no longer
  slower the more highlights that book holds.** Removing a handful of
  highlights made the server load every live KOReader highlight in that book
  first, so the work grew with the size of your collection rather than with the
  number of deletions. The server now looks up only the highlights actually
  being removed, in bounded groups. Which highlights get deleted is unchanged,
  and unrelated highlights are untouched.

- **Two people could not find how to delete a book in the new UI and switched
  back to the classic view over it.** Deletion worked, but the edit page had no
  whole-book delete control and the book page buried Delete at the end of a
  wrapping row of ordinary actions. The edit page now puts Delete book beside
  Edit metadata, and the book page gives it its own clearly labelled
  destructive section — the two places people actually look. Both remain
  permission-gated and confirm before deleting. Reported through anonymous
  feedback ([#1046](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1046),
  duplicate [#1037](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1037)).

- **People who had permission to manage someone else's public smart shelf could
  not do so in the new UI.** Its Edit, Duplicate, and Delete controls were all
  hidden unless you owned the shelf, even though the server allows admins to
  edit it, shelf editors to delete it, and any signed-in viewer to duplicate it.
  Each control now follows its own server-provided permission, matching ordinary
  shelves; Kobo sync remains available only to the shelf owner. Reported by
  [@iroQuai](https://github.com/iroQuai) ([#1734](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1734),
  umbrella [#867](https://github.com/new-usemame/Calibre-Web-NextGen/issues/867)).

- **Pages and API requests no longer fail sporadically with a dropped
  connection or `socket hang up` behind a reverse proxy or in a client that
  pools connections.** The server deliberately closes every HTTP connection
  after its response; it now sends `Connection: close` so HTTP/1.1 clients do
  not return that closing socket to their pool and try to reuse it.

- **The dependency list on the Statistics page now tells you when something is
  actually missing.** The list is built from the packages Calibre-Web NextGen
  declares it needs, but a few of those only apply to certain systems — one is
  Windows-only, another is for older Python versions. On everything else they
  were reported as "not installed", so the page hid every "not installed" row to
  keep them out of sight, and a dependency that was genuinely absent got hidden
  along with them. That only matters if you run from source rather than the
  Docker image, where it is possible to end up short a package after an upgrade:
  the page showed nothing wrong and the app failed later with an import error
  instead. Entries that do not apply to your system are now left out at the
  source, and anything genuinely missing is listed again. Docker users see the
  same list as before, minus two rows that never applied. Packaging work by
  @chloeroform (#1442).

## [v4.1.39] - 2026-08-21

### Fixed

- **A highlight made on a Kobo or in the web reader no longer disappears after
  a KOReader sync.** A KOReader sync could previously either take ownership of
  an existing highlight or mark it deleted directly, so a later sync — or that
  same request — could remove a highlight it did not create. Every KOReader
  delete path now respects where the highlight came from: KOReader can update
  the contents of Kobo and web-reader highlights, but can delete only
  highlights created in KOReader.

- **The New UI shows a "Reading" badge on books you have started, the way the
  classic UI always did.** The green "Read" pill was there, but a book you were
  part-way through looked identical to one you had never opened, so the only way
  to tell was to open its detail page. Every list the New UI serves — the
  library grid, shelves, magic shelves (including the built-in Currently
  Reading shelf), and search results — now carries the same amber "Reading"
  marker the old cover badge used, driven by the same sync state your Kobo and
  KOReader already write. Reported by @magdalar and @JamesHACS (#1702).

- **Highlights now work in the chapters of a book that keeps many chapters in
  one file — the shape almost every Project Gutenberg book has.** A Kobo
  recognises a chapter by the file it lives in, not by a link into the middle of
  a file, so in these books only the first chapter of each file could hold a
  highlight. Everything you highlighted in the rest of the file was saved on the
  device and simply never shown, with the Annotations panel reporting nothing
  there. Books converted, uploaded, or auto-ingested from now on are stored with
  one file per chapter, so highlights attach where you make them. Measured on a
  41-book library, counting the chapters a Kobo could actually attach a highlight
  to: 13 of 1653 before any of this work, 1192 once the existing repair had run,
  and 1584 with chapter splitting on top — so this change is worth about 392 more
  chapters, and 96% of chapters in that library can now hold a highlight. **A book you have already
  highlighted is deliberately left alone** — changing its chapter files would
  stop those highlights showing on your device — unless it was already stored
  chapter-by-chapter, in which case re-uploading or re-converting it keeps the
  same chapter files and your highlights keep working.
- **The notice you get after CWNG repairs a Kobo book now tells you what to do
  about it, in a way that works whichever way your device behaves.** It used to say the app had "repaired a book previously sent to your
  Kobo" and that "older highlights may still need to be recreated" — accurate, but
  it never said the thing that actually helps: sync, then try highlighting again.
  It now leads with that, and adds the fallback for the case where syncing alone
  is not enough — remove the book from the Kobo and let it download again — so the
  advice holds whether or not your device re-downloads a repaired book on its own.
  The version shown on a book's own page also tells you to download the book again
  if you read it somewhere other than a Kobo.
- **Highlight colours synced through the KOReader plugin were wrong, and on a
  black-and-white Kobo every highlight came back yellow.** The plugin used a
  colour table that had blue and green the wrong way round, called Kobo's pink
  "red" (a Kobo cannot store red at all), and had no entry for grey — which is
  the colour a greyscale reader like the Clara BW records for *every* highlight
  you make, so all of them arrived as yellow. The table now matches what the
  device actually stores, measured on hardware, and the server and plugin are
  checked against each other so they cannot drift apart again.
- **Asking your system to reduce motion now stops every spinning icon in the new
  UI, not just some of them.** The app has seven loading spinners; four stopped
  when you turned on "reduce motion" and three kept spinning — including the
  shared one used on more screens than any other, so the same page could show a
  still spinner in one place and a spinning one in another. All seven now follow
  the same rule. Nothing changes if you have not asked for reduced motion.
- **Container updates and restarts no longer spend the entire shutdown grace
  period frozen before being killed.** The ingest watcher installed a graceful
  shutdown handler but then blocked in a foreground polling or filesystem-watch
  pipeline, which prevents Bash from running that handler. This affected both
  network-share installations and the default native-Linux watcher: every stop
  waited for Docker's final forced kill, severing any requests still in flight.
  The watcher now runs as a managed background process group, so the service can
  receive the signal immediately, stop its watcher and cleanup helpers, and let
  the rest of the application finish shutting down normally. Signals arriving
  during the instant a background process is started are held until its process
  group ID has been recorded, so that startup edge cannot leave a watcher behind.
- **The new UI no longer checks with the server for every book cover as you
  scroll, and the book page no longer fetches a 280KB cover to show it at
  postcard size.** Every cover was sent with instructions never to reuse it, so
  scrolling a library asked the server about images the browser already had —
  one round trip per cover, every time, on every page. Covers now carry their
  own version in the address, so your browser reuses the copy it has and fetches
  again once the cover changes. The book page also asks for the resized cover it
  actually displays instead of the full-size original from your library — the
  same picture at as little as a fifth of the bytes — choosing the size that
  matches your screen rather than always sending the biggest one. The app's own
  program files, whose names already change whenever their contents do, are
  cached the same way instead of being re-checked on every load. On a slow or
  metered connection this is the difference between a scroll that stutters and
  one that does not. Two limits worth knowing: the cover savings apply once a
  book's resized covers have been generated — until then, and on a server
  without the image tools to make them, the app keeps checking with the server
  exactly as it did before — and a page that is already open still shows the
  cover it loaded with until it is reopened or refreshed.
- **Replacing a cover now counts as a change to the book, from the new UI and
  from an automatic metadata fetch.** Both updated the image on disk without
  recording that the book had changed, so the classic interface and any page
  already open kept showing the old cover, Kobo devices were never told to
  re-sync it, and nothing asked for the new cover to be written into the
  downloaded book file. Both now queue that last step; it is a background job,
  so it is requested rather than guaranteed.
- **Highlights imported from a Kobo are the colour you actually made them.**
  Every highlight pulled in from a `KoboReader.sqlite` upload arrived yellow on
  a black-and-white reader such as a Clara BW, and on a colour reader the
  greens came in blue and the blues came in green. The device records a
  highlight's colour as a number, and the number-to-colour table this app was
  using did not match what the hardware actually writes: it had no entry at all
  for the shade every greyscale reader uses, so those all fell through to
  yellow, and two of the four it did know were swapped. Highlights now import
  as yellow, pink, blue, green or grey to match the device, and the reader,
  the highlights page, and the Markdown, CSV and JSON exports all show and
  name them correctly, including the pink and grey a Kobo can make but the web
  reader's own palette does not offer. Existing highlights are read correctly
  as they are — nothing in your library is rewritten. One visible change comes
  with that: the classic EPUB reader used to paint a highlight synced from a
  device in the Kobo's own pale ink, because that raw value reached it
  untouched while every other screen showed it yellow. It now paints the shade
  this app uses for that colour everywhere else, so the same highlight looks
  the same wherever you open it. A highlight whose colour the app cannot work
  out is no longer labelled and drawn as yellow: it is shown in a neutral shade
  and, on the highlights page, named as unknown — so a highlight you really did
  make yellow is no longer indistinguishable from one whose colour was lost.
  Adding a note to an imported highlight also works again — saving one on
  a pink or grey highlight used to fail silently, because the note editor sent
  the highlight's colour back with it and the server does not accept those as a
  choice.
- **Active imports no longer incorrectly ask for a manual duplicate scan on
  bare-metal installs or when ingest marker paths are customized.** Both the
  importer and the duplicate index now look for the batch markers in the same
  configured location.
- **Returning to the browser tab no longer refreshes every cached part of the
  app.** Window focus no longer triggers an app-wide burst of server requests,
  reducing unnecessary traffic for low-bandwidth connections while leaving
  live polling, such as the task queue, running normally.
- **Opening the main library no longer downloads a page-sized response it
  cannot use.** The unfiltered catalog asked the API for an entity list it had
  not been given a name for, which the server answered with the full HTML
  library page (~58KB). The app could not parse that as data, so it failed and
  retried. Nothing on screen depended on it. That was unnecessary traffic
  whenever the unfiltered library view loaded, and it is the second half of the
  same bandwidth complaint as the focus-refetch fix above.
- **Highlights made on a Kobo now appear in more books.** When a book's table of
  contents points *into* a chapter file rather than at the file itself —
  `chapter.xhtml#ch1` rather than `chapter.xhtml` — a Kobo files every highlight
  you make in that chapter under a name nothing on the device answers to, so the
  marks are saved and drawn nowhere. Nothing looks wrong and no error appears;
  the highlights simply never show up. On one 212-book library this affected 57
  books. (Those two figures were counted on the library's source EPUBs; a Kobo is
  served the converted copy. The two carry the same table of contents, so the
  counts match, but the repair itself was measured directly and is reported at
  the end of this entry.) Where the anchor sits at the very top of the chapter it points at it
  says nothing the file path does not already say, so conversion now drops it:
  517 such targets across 25 of those books, with every table-of-contents entry
  kept exactly as it was. Books already in your library are repaired on the first
  restart after upgrading, not only newly converted ones — each one is copied and
  hash-checked before it is touched. Measured on the reference instance after this
  shipped: 37 books repaired, every one completed, and no converted copy left
  needing work. Chapter files themselves are left byte-for-byte
  alone, so highlights you already hold keep their positions. In a few books the
  contents page is part of the reading order and so is rewritten too — five of
  the twenty-five here — but only its links change, and it carries none of the
  markers a highlight attaches to. **Highlights you already made in an affected
  book come back, too** — once your reader downloads the repaired book it files
  them under the corrected name and draws them again. Measured on a Kobo Clara BW
  (firmware 4.45.23792): a highlight that matched no chapter on the device before
  the repair matched exactly one after it, and appears on the page. Your reader
  picks the repaired book up the next time it syncs and you open it. One honest
  limit remains: a table of contents that points genuinely into the middle of a
  file — several chapters packed into one document, common in Project Gutenberg
  editions — still needs those files split, which is not part of this change.
- **The log no longer overstates how many books cannot show highlights.** The
  warning added in v4.1.37 counted page-number anchors alongside real chapter
  entries, reporting 12,862 affected targets on a library whose true count is
  1,821, and 516 for one book whose table of contents has 63 chapters. It now
  counts only the entries a Kobo actually derives chapter identity from.

## [v4.1.38] - 2026-08-17

### Added

- **A Kobo two-way annotation sync opt-in appears in settings, switched off, and
  deliberately does nothing yet.** Work has started on letting the server hold the
  authoritative copy of your Kobo highlights, so an edit made in the browser could
  reach the device. That is a replace protocol — whatever the server answers becomes
  the reader's entire set for that book — so it is being built in stages behind two
  opt-ins that both default to off. This release adds only the storage and the
  controls: nothing your Kobo receives changes, whether the opt-ins are on or off.
  The setting explains the same thing where it appears, so a new checkbox in your
  settings is not a feature you have missed.

### Fixed

- **A KEPUB the server cannot repair no longer makes every restart scan the
  whole library again.** After upgrading to v4.1.37, a library containing an
  older kepubify file with a missing `kobo.js`, or a book too large for the
  repair safety limit, could leave the server at high CPU with `database is
  locked` errors and a container that kept crashing. The repair pass treated
  “I cannot repair this book” as “the whole job failed”, never recorded that it
  had finished, and started the complete scan again on every restart, forever.
  It now records a book it explicitly refuses once, reports it as
  “unsupported” in the task list rather than as a failed repair, and lets the
  scan finish so it does not return on the next restart. The book itself is
  still not repaired — this does not widen what the server rewrites — and a
  genuine read error, including a flaky network share, is still retried rather
  than permanently skipping a temporarily unreadable book. If the server cannot
  save the completion marker, the task now reports that failure instead of
  silently claiming success before the scan runs again. Reported by @iroQuai in
  #1696, whose workaround was deleting every `.kepub`.

## [v4.1.37] - 2026-08-17

### Added

- **Your library now tells you when it has repaired a book, and which books were
  affected.** Some KEPUB files were produced with a packaging defect that stops a
  Kobo from holding highlights in them. The defect was fixed for new conversions
  in the last release, but books converted before that stayed broken until
  something happened to re-convert them. The server now repairs those files
  itself and raises a notice naming the books, because there is one part it
  cannot repair: highlights already made in an affected book are stored against
  the broken structure on the device, and no server-side fix can put those back.
  You should know that rather than discover it later. Dismissing a notice
  dismisses that occurrence only — if the same book is affected again, you are
  told again.
- **Clear books off a Kobo that were deleted before the fix for it existed.**
  Hard-deleting a book now tells paired Kobos to archive their copy, but books
  deleted before that shipped are stranded on the device permanently — no amount
  of syncing, re-pairing or a full resync clears them. Upload your device's
  `KoboReader.sqlite` and CWNG lists what is on the reader but no longer in your
  library, so you can pick which to clear. Nothing is sent until you tick it: the
  list starts unchecked, Kobo store samples are excluded outright, and anything
  the server cannot resolve with certainty is left alone. Purchased Kobo books
  can still appear in the list, so read it before you confirm — that is why it
  asks per book rather than deciding for you.

### Fixed

- **Kobo highlights now stay on the device when it syncs — the v4.1.36 fix did
  not work.** A Kobo first asks which books have changed; if that answer names a
  book, the reader downloads its annotation list and replaces every local
  highlight and note with exactly what came back. v4.1.36 refused that download,
  but the Kobo treats a refusal just like an empty list and still deletes
  everything. This release keeps books served by NextGen out of the earlier
  changed-books answer, so the destructive download never starts. New highlights
  and notes still upload normally.
- **Uploading a Readium `.lcpl` licence file no longer fails with “File type
  isn't allowed to be uploaded to this server”.** Installations that already
  accept Adobe `.acsm` tickets inherit `lcpl` in their Upload Format Allowlist
  once, without losing or reordering their current choices; an allowlist that
  does not accept `.acsm` is left exactly as the administrator set it, and
  removing `lcpl` afterward is respected. The ingest watcher now dispatches LCPL
  files for processing without leaving upload sidecars behind. With Auto-Convert
  disabled, ACSM tickets are no longer imported and checksummed as books; they
  are preserved in `processed_books/failed` instead.
- **A book you are reading no longer un-downloads itself from your Kobo over and
  over.** Whichever book in your synced set was modified most recently could be
  re-sent to the reader as "changed" on every single sync, so the Kobo threw away
  the copy it had and downloaded it again — indefinitely, and usually to the book
  you were in the middle of. One household reader fetched the same title six times
  in three days while every other book on the same shelf was fetched once. The
  cause was a comparison between the sync cursor and Calibre's own
  `last_modified` column: Calibre stores that value as text with a `+00:00`
  timezone suffix, the cursor was compared without one, and SQLite compares text
  character by character — so the newest book always looked newer than the marker
  meant to say "already sent". Books whose timestamp had no fractional seconds hit
  the same bug in reverse and could be skipped instead. A book joined the affected
  set whenever metadata or cover enforcement rewrote it, so this got more likely
  the more you used the library. Both comparisons and the ordering they depend on
  are now normalised, so the timestamp's stored format can no longer decide what
  your reader receives.
- **Basic Configuration now saves when you press Enter in a single-line field,
  and "Convert missing KEPUBs now" works again.** Both did the same thing: that
  page was the one settings screen that refused the save it was trying to make,
  so it answered `405 Method Not Allowed` and dropped you on an error page whose
  only link is back to the home page — taking every unsaved edit on the page with
  it. Pressing Enter in a single-line field was enough to trigger it; so was the
  KEPUB button, which meant the conversion never ran. That is awkward on both
  counts, because converting to KEPUB is the usual first suggestion when a Kobo
  is not showing books or holding highlights properly. Both now save through the
  same path as the rest of the page, so you stay on Settings and get the normal
  confirmation.
  Reported by @pahamrick and @roquemore92.
- **The log now warns when a book cannot show highlights on a Kobo.** Some books
  have a table of contents that points partway into a chapter file rather than at
  the file itself. On a Kobo, every highlight made in such a book is stored
  correctly and drawn nowhere — there is no error and nothing looks wrong, the
  marks simply never appear. On one real library this affects 42% of books. After
  a KEPUB is produced, the log now names the book and how many of its navigation
  targets are affected, so the problem is at least visible. This does not fix the
  rendering; that needs a conversion change with a migration story for highlights
  people already hold.
- **The delete warning no longer tells you the wrong thing about your Kobo.**
  It said deleted books would stay on any paired Kobo and that you had to
  archive and sync first. That stopped being true when deletions started sending
  the device an instruction to archive its copy. The warning now describes what
  actually happens, including the honest caveat: the device is told on its next
  sync, and if that instruction cannot be recorded the book may still remain.

- **Covers are now shaped for the Kobo that is actually asking.** The server-side
  cover padding had one aspect setting for the whole instance, so a household with
  two different Kobos had to pick a winner — the other device got covers padded to
  someone else's screen. Every authenticated Kobo request already announces its
  model, and the server already records it, so the padding now follows the device.
  An unrecognised model keeps the configured setting exactly as before.
- **Kobo sync stopped counting formats as books.** With "Produce and prefer KEPUB"
  on, most books hold both an EPUB and a KEPUB, and the full-library sync was
  counting each one separately. Two visible effects: the log line reported a number
  roughly double your library ("changed entries: 3481" on a much smaller shelf), and
  each sync page carried only about half as many books as it should, so the device
  needed twice the round trips to finish. Books were never sent twice — this was
  throughput and reporting, not duplication.

- **Kobo full-library sync now completes for libraries with more than about
  100 pending books.** Large syncs could repeat the same first page forever,
  adding thousands of duplicate entitlements to the reader until the server
  failed. Each completed page now advances the device to the next one, so the
  library drains normally instead of flooding the Kobo.
- **A new Kobo no longer arrives with most of its books unable to hold
  highlights.** The library converts books to Kobo's own format in the
  background, and it tracked that work with a single "done" flag. Pairing a
  device is exactly what adds more books to convert, so the flag said finished
  while the newly-synced books had never been converted at all. On one real
  library, 216 books were synced to a newly-paired Clara and 182 of them had no
  converted copy. Those convert while the device waits, and if a conversion
  fails the Kobo gets a plain EPUB, which cannot reliably hold highlights — so
  this reached people as "highlighting doesn't work on my new Kobo". The
  progress marker now moves with the library instead of latching once.
- **Clearing a series now clears it on the Kobo too.** Setting or changing a
  series already updated both copies of the book; removing one updated only the
  EPUB. The Kobo kept displaying a series you had deleted, with nothing anywhere
  to explain it. (The obvious shortcut — sending Kobo files through the same
  polishing step as EPUBs — is deliberately not used, because it would re-cut
  the internal position markers and move every Kobo reader's saved place in the
  book.)
- **An edit to a highlight is no longer thrown away when the device sends a
  malformed timestamp.** A highlight arriving with an unreadable clock was kept
  if it was new, but an edit to one you already had was silently ignored — the
  changed text, note, colour and location were all discarded with no error. A
  timestamp that is present but unreadable is now treated differently from one
  that is genuinely absent, and the change is applied.
- **A KOReader client can now tell "this book is unknown here" apart from "this
  book has no highlights".** The server answered both with an empty list, which
  is the same ambiguity that has twice destroyed highlights in this project —
  once in each direction. Our own plugin was never at risk, but any other client
  reading that answer had no way to distinguish them.

## [v4.1.36] - 2026-08-15

### Added

- **The book page tells you which shelves the book is on again.** The classic
  page has always shown a pill for each one; the new UI only knew about shelf
  membership inside the "Add to shelf" menu, so answering "what shelves is this
  book on?" meant opening a menu and reading it off the checkmarks. The shelves
  are now listed on the page itself, next to the publisher and language, and
  each one links through to that shelf. Adding or removing the book from the
  menu updates the list straight away. Reported by @lguerard.

### Fixed

- **Clearing a series now removes it from Kobo book files (#1372).** Deleting
  a book's series in the library now removes the old series name and index from
  its KEPUB too, including KEPUBs whose navigation document or another asset
  sits above the package directory, where clearing previously failed silently,
  so a Kobo no longer keeps displaying metadata that was cleared.

- **Deleted tags no longer stay behind in the Kobo copy.** Removing one tag
  from a book updated the EPUB, but the KEPUB merged the shorter list with its
  old tags and kept every deleted value. Tags are now replaced from the library
  metadata instead, and clearing a publisher, description or publication date
  now reaches the KEPUB too.

- **Arabic, Hebrew and Farsi titles now read the right way round.** Book titles,
  authors, series names, descriptions and custom column values written in a
  right-to-left script were rendered left-to-right on the book page and on the
  grid and shelf cards, so the text started from the wrong edge and punctuation
  landed on the wrong side. Direction is now detected per field from the text
  itself, so a library with no language metadata set gets it right too, and a
  right-to-left title above a Latin author renders each correctly. The classic
  book page is fixed as well. Reported by @raphaelbahat.

- **Your Kobo no longer loses its highlights when it syncs.** Highlights and
  notes made on a Kobo could vanish after a sync — a problem reporters have been
  chasing upstream since 2022 without a root cause. Every time you open a book
  the Kobo asks the server what annotations exist for it, and we forwarded that
  question to Kobo's own cloud, which has never heard of a book you sideloaded.
  It answered "none", the device believed it, and deleted the highlights it had.
  For a sideloaded book the Kobo is usually the only copy, so they were gone. We
  now decline to answer that question for books we serve rather than passing on
  an answer that isn't true. Measured on real hardware: 88 highlights before a
  sync, 1 uploaded and 87 deleted after it. This also explains the long-standing
  workaround of removing a book from its shelf once synced — that stops the
  sync, so the question is never asked.

- **Highlights made on a Kobo are no longer discarded by the server.** A change
  in v4.1.34 began validating the chapter location that arrives with each
  highlight, and threw the whole highlight away when that location looked
  unfamiliar — losing the text, the note and the colour over a field that is
  only a pointer and can be recomputed. Some Kobo books legitimately report a
  location the check didn't recognise, so on an affected library *every* Kobo
  highlight was dropped. **If you are on v4.1.34 or v4.1.35 and highlight on a
  Kobo, please update.** Highlights are now always kept; only the pointer is set
  aside when it can't be understood, and the same is true of a malformed
  timestamp.

- **Books that silently refused to keep Kobo highlights now work.** Some EPUBs,
  commonly from free ebook sites, point at their table of contents with a path
  that steps outside its own folder. A Kobo doesn't tidy that path up, so it
  ends up with two different names for the same chapter: it saves your highlight
  under one and looks for it under the other. The highlight stays on the device
  forever and is simply never drawn, which is why highlighting appears not to
  work for one particular book while every other book is fine. Conversion to
  Kobo format now tidies those paths, leaving the book's text and its Kobo page
  markers untouched. On the library this was found in, 5 books of 216 were
  affected — and none had ever managed to store a single highlight.

- **Chapter locations containing a redundant `..` are understood rather than
  rejected.** A Kobo can report a chapter as `OPS/../OPS/chapter-17.xml`, which
  plainly means `OPS/chapter-17.xml`. That is now normalised, so those
  highlights land in the right place and appear in the web reader instead of
  being stored without a location.

## [v4.1.35] - 2026-08-15

### Changed

- **Running it outside Docker no longer means hunting down `cps.py`.** If you
  install Calibre-Web NextGen as a Python package — packaging it for a distro,
  running it under systemd, or just off a checkout — you can now start it with
  `python -m cps`, the ordinary way to start a Python application. Starting it
  by the path to `cps.py` still works and is unchanged, so nothing you have set
  up needs touching. Thanks to @chloeroform.

### Fixed

- **A conversion that never finished no longer blocks the queue.** Converting
  some books, PDFs most often, started and then sat there forever with nothing
  in the log but a line saying the target format did not exist yet. The
  converter writes to two output streams and we only kept reading one of them
  while it ran, so as soon as the other filled up the converter stopped and
  waited for us while we waited for it. Both are now read together. The same
  fault was in the KEPUB conversion path, where a failure also had no error
  text to show, and in the check that reads Calibre's version. Reported by
  @auspex.

- **Typing a tag that already exists now offers that tag first, and Enter adds
  what you actually typed.** Typing "Romance" pre-selected "Paranormal Romance",
  and pressing Enter applied it, because suggestions came back in no particular
  order and the menu always highlighted its first row. On a large library the
  exact match could be missing altogether, since only the first 25 matches are
  shown and nothing put the best one among them. Suggestions are now ordered
  exact match, then values starting with what you typed, then the rest, and no
  suggestion is highlighted until you arrow into the list — so Enter adds your
  text and ArrowDown then Enter takes a suggestion. This also makes it possible
  again to type a value that sits inside an existing one, like adding "foo" when
  "Fools and Jesters" exists. Applies to tags, authors, series and publishers in
  both the new and the classic editor. Reported by @magdalar.

- **Books you just imported now show up at the top of "Newest".** Drop several
  books into the ingest folder at once and most of them landed somewhere in the
  middle of the library instead of at the front, sorted as if they had been
  added years ago. `calibredb` takes a book's "date added" from the file's own
  metadata, which for most EPUBs is its publication date, so a 1998 novel
  imported today was filed under 1998. That was already corrected on the way
  in, but only for the last book of each batch — every other book in the same
  run kept its publication date. All of them are stamped now. Existing books
  keep the dates they have; this applies to imports from here on. Reported by
  @jdaybell, and @Oakwhisper caught that the earlier tie-break fix, while real,
  was not the whole cause.

- **Reading on a Kobo now moves KOReader too.** Read a few chapters on the
  Kobo, open the same book in KOReader or a KOReader-based device, and it
  stayed wherever that device last was. The book page showed the Kobo's
  progress, so it looked like the sync had worked — but nothing ever reached
  the other device, because the Kobo's position was never written to the place
  KOReader pulls from. It is now. As with the web reader, the two sides share a
  percentage rather than an exact spot: a Kobo describes a position inside the
  copy of the file that device holds, which KOReader's engine cannot resolve,
  so it lands near where you stopped. Needs the NextGen Progress Sync plugin on
  the device; older plugins are served nothing rather than a position they
  would mis-seek on. Reported by @IceSentry, and kept honest by @sroebert's
  testing.

- **"Newest" now actually opens on your newest book.** Books that arrived in the
  same batch — an ingest run, a folder import, anything that adds more than one
  book at once — all carry the same "date added", and the library had nothing to
  break that tie with, so it handed them back in whatever order the database
  happened to walk. A shelf of twenty books added together could come out
  backwards, and switching sort and back could reorder them again. Every sort
  now has a definite order all the way down, so a list stays put, pages line up
  instead of repeating or skipping a book, and the newest thing you added is at
  the top. The same fault was in the classic interface, in the OPDS feeds your
  e-reader pulls, in shelves and magic shelves, and in the duplicate finder, and
  it also affected sorting by publication date (where every book with no date
  set ties), by last modified, by series position, and by downloads — all fixed
  together. Reported by @jdaybell.

- **A first start that fails no longer leaves you with a server you can't log
  in to.** If creating the settings database failed on first run, startup went
  on to create an empty one anyway. That empty file looked like an existing
  install on the next boot, so the step that creates your admin account was
  skipped and there was no way in — and no way to retry, because the file now
  existed. The failure is now reported and the empty file is never created, so
  the next start tries again properly.

- **Metadata and cover enforcement no longer stops until the next restart if the
  enforcer is killed.** The enforcer takes a lock so two copies can't run over
  each other, and released it only on a clean exit. If it was killed instead —
  an out-of-memory kill, a `docker stop` that ran out of patience — the lock
  stayed behind and every later run cancelled itself, so edits you made in the
  web interface kept appearing on screen but stopped being written into the book
  files. Nothing said so; the message went to a log. A run now checks whether
  the process that left the lock is still alive and takes over if it isn't, so
  enforcement resumes on its own instead of waiting for a container restart.

## [v4.1.34] - 2026-08-13

### Fixed
- **PDFs open past page one on iPad.** In the new interface a PDF showed its
  first page and nothing else on iPadOS, in both Safari and Firefox, while the
  same book was fine on a Mac, on Android and in the classic interface. The
  reader was handing the file to whatever PDF viewer the browser ships, and on
  iPhone and iPad that viewer only ever draws one page inside an embedded frame.
  PDFs now open in the same viewer the classic interface has always used, which
  draws every page the same way on every browser, and brings PDF text search,
  thumbnails and annotations to the new reader with it. Reported by
  [@chloeroform](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1584)
  ([#1584](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1584)).
- **Errors explain themselves again instead of turning into a blank 500.** Some
  failures replaced their own explanation with `TypeError: '>' not supported
  between instances of ... and 'int'` and took down the page that was handling
  them. Uploading a book with an unwritable ingest folder was the clearest case:
  the app already had the right sentence ready — "Ingest folder is not writable.
  Check your /cwa-book-ingest volume permissions." — but the crash happened while
  writing the log line, so nobody ever saw it and the upload returned a 500. The
  same fault sat on the "reload metadata from disk" failure path and on ingest
  folder creation. Reported by
  [@Thovi98](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1556)
  ([#1556](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1556)).
- **"No results" no longer covers for a metadata source that is throttling you.**
  Searching Get Metadata for the same book twice could find it on the first click
  and not on the second, with nothing changed in between. Goodreads and bol.com
  answer a real no-match with an ordinary empty page, so when they instead refuse
  a repeated request the app was reading that refusal as "this book does not
  exist" and printing "No results for this query" — the two were impossible to
  tell apart. A refused search now says so, and says to wait a minute and try
  again. Two related pieces of bad advice went with it: a refusal from Goodreads
  or bol.com used to suggest setting an API key, which neither one has (Goodreads
  closed its API in 2020, which is exactly why it is scraped), and an ordinary
  "page not found" from a Goodreads book whose id happened to contain 403 was
  misreported as a refusal. Reported by
  [@briffaantoine](https://github.com/new-usemame/Calibre-Web-NextGen/issues/303)
  ([#303](https://github.com/new-usemame/Calibre-Web-NextGen/issues/303)).
- **Eight more settings read in Dutch.** Hiding books from a personal library,
  "Convert missing KEPUBs now", syncing Kobo annotations to Hardcover,
  auto-creating users from LDAP, "Important:", "Use a URL" in the cover picker,
  "Starting..." in the cover enforcer, and the EPUB fixer's search box were all
  showing in English on a Dutch interface. Contributed by
  [@VHE1987](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1553)
  ([#1553](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1553)).
- **More of the interface reads in Russian.** Coverage went from 2,618 to 2,719
  translated phrases: 101 phrases that had no Russian at all now have it,
  including the cover and metadata enforcement screens, the notes and highlights
  panel in the reader, assigning books to an e-reader, and the message you get
  when a KEPUB conversion cannot be queued. Contributed by
  [@standhaftsohnsergius](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1554)
  ([#1554](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1554)).
- **Opening one of your highlights no longer loses your place — or marks the book
  finished.** Tapping a highlight in the "Highlights and notes" list jumped the
  book to that passage and then saved *that* as your reading position, so closing
  the book afterwards reopened at the highlight instead of where you had actually
  read to. Worse, the same save reports how far through the book you are, and the
  server treats 99% as finished — so glancing at a highlight near the end of a
  book could mark the whole book read and pass that on to a connected Kobo or
  Hardcover account. Jumping to a highlight is now treated as looking, not
  reading: your place stays put until you turn a page yourself.
- **More of the interface reads in German.** Coverage went from 1,891 to 2,071
  translated phrases: 121 phrases that had no German at all now have it, and 59
  entries that gettext had guessed and marked provisional — provisional entries
  are dropped when the catalogue is compiled, so they were showing in English
  regardless — are now confirmed translations. One of them was **Import**, which
  had been guessed as "Wichtig:" ("Important:"). Contributed by
  [@chaosblog](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1549)
  ([#1549](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1549)).
- **The highlights page admits it holds your notes too.** Notes you write about a
  book — the ones not attached to any particular sentence — have been showing up
  in the highlights list for a while, but the page still called everything a
  highlight: the heading, the empty state, the per-device counts, and what a
  screen reader announced. A book with three highlights and two notes reported
  "5 highlights". It now reads **Highlights and notes** throughout, matching what
  the reader already called it, and the counts say what they are counting.
- **The reader's Black page theme is back, and it is actually black.** The
  classic reader has four page themes; the new UI's reader only ever showed
  three, and anyone who had chosen **Black** was quietly given the dark theme
  instead — a warm near-black — with no way to get back to it. Black is now its
  own choice with a true black page, which is what an OLED screen wants at
  night (#325).
- **The reader remembers whether you want one column or two.** The new UI's
  reader always laid pages out in two columns on a wide screen, even if you had
  chosen a single column in the classic view — the preference was being saved
  and then ignored. Reading appearance now offers **One column** and **Two
  columns**, the page re-flows as soon as you pick, and the choice follows you
  to your next book and your next device (#325).
- **The reader's buttons are big enough to hit on a phone.** Close, contents,
  appearance, highlights and full screen were 34 pixels square in the new UI's
  reader — reachable with a mouse, fiddly with a thumb while turning pages. They
  are now 44, the size Apple and Google both recommend, and the book title
  shortens to make room instead of the buttons shrinking (#325).
- **Typing in the reader no longer loses your place in the box.** Opening a
  panel in the new UI's reader — the contents list, the appearance controls, the
  highlight popover or the note box — put the cursor back at the top of that
  panel every time anything else on the page updated. In the note box the top is
  the close button, so a note you were part-way through writing could quietly
  stop receiving what you typed. The cursor now stays where you put it (#325).

- **Kindle books get their high-resolution cover now, not just print editions.**
  The high-resolution Amazon cover lookup was keyed only on a book's ISBN, and a
  Kindle edition usually has no ISBN at all — it has an ASIN. So the books most
  likely to need a better cover were the ones the lookup could never reach, in
  both places it runs: the upgrade applied to metadata-search results, and the
  standalone "Amazon (high-res)" card in the cover picker, which simply never
  appeared for those books. A stored Amazon identifier is now used as a lookup
  key too, tried after the ISBN so nothing about the existing path changes. This
  also covers books whose ISBN is a 979-prefixed one, which has no ISBN-10 form
  and was previously a dead end. Reported by @briffaantoine with two worked
  examples (#304).
- **The cover picker now tells you where a picture actually came from.** Covers
  offered by Hardcover, Google and the rest get swapped for a higher-resolution
  copy when one exists, and that copy often comes from Amazon or Apple Books —
  but the card kept the name of the provider that supplied the *metadata*, so a
  card reading "Hardcover" could be showing you an Amazon image with nothing on
  screen saying so. Cards now carry a second line naming the image's actual
  source when it differs. Asked by @briffaantoine (#304).
- **Looking at a book's other editions no longer sends a meaningless search to
  every other source.** The editions list is a Hardcover feature and searches by
  a Hardcover id, but that id was being handed to every enabled provider, which
  each searched for it as plain text and came back with nothing — Goodreads in
  particular looked broken because of it. The editions lookup now asks only the
  source that understands it. Reported by @briffaantoine (#303).
- **The reading app's catalog now calls "Discover" by the same name the website
  does — and shows it in your language.** In an OPDS reader the entry was
  labelled "Random Books", while the sidebar, the new interface and the link
  itself all said Discover. Worse, on a German, Khmer or Norwegian server that
  one entry stayed in English while everything around it was translated, because
  the old wording had never been signed off by a translator. It now reads
  Discover, translated, in all 28 languages. Reported by @chloeroform (#1097).
- **"Reload metadata from disk" no longer wipes out details you edited without
  asking first.** It sits in the same row as the download buttons on a book's
  page, so reaching for a download and landing one button over rewrote the
  book's title, author and series from whatever the file itself said — with no
  undo and no warning. It now asks first, naming the book, and does nothing if
  you say no. Reported by @JamesHACS (#1496).
- **Revoking an app password now asks first too.** Found while fixing the
  above: the revoke buttons render as a column of identical trash icons, and a
  misclick cut off whichever device still used that password with no way to get
  it back. It now names the password you are about to revoke.

- **Four small controls are easier to hit**, most noticeably the ☰ menu button
  on phones — the main way you open navigation there, and narrower than the
  minimum size accessibility guidance asks for. They all look exactly the same;
  the area that responds to your finger or pointer around them is bigger. The
  others are **Delete format** on the edit-book page, **Revoke** on an app
  password, and the Kobo/OPDS shelf checkboxes, where the whole row now responds
  rather than just the small square.
- **The notice bar across the top of the page follows your theme.** It was one
  fixed dark-teal band whichever theme you picked, so on **Light** and **Sepia**
  it sat on the page as a near-black slab, and on **High contrast** it ignored
  that theme's stronger borders entirely. It keeps its own teal identity — it is
  meant to look distinct from the rest of the UI — but now comes in a version
  made for each theme. The Ko-fi bar gets the same treatment, and the × that
  dismisses either one is easier to hit.

### Added
- **Sending everyone straight to your single sign-on no longer means giving up
  the password form.** If you run exactly one OAuth provider, Calibre-Web NextGen
  can take people to it the moment they hit the login page. Until now that
  automatic jump was welded to "Disable Standard Login", so switching it on also
  switched off password login for everyone — including you, if the provider ever
  went down. The two are now separate settings: turn on **Start the only OAuth
  provider automatically** under Admin → Security, and the password form stays
  available at `/login?local=1` as a way back in. Off by default, so nothing
  changes until you ask for it. The setting appears on both the classic and the
  new admin pages. Contributed by
  [@lduesing](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1488)
  ([#1488](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1488)).
- **You can search inside a book you're reading.** Open a book, click the new
  search button in the reader toolbar, and type — results show the surrounding
  sentence with your term marked, grouped so you can tell which chapter each one
  is in, and clicking one takes you straight there — without moving the place you
  were reading, so you can look something up and still come back. Neither the old
  reader nor the new one has ever been able to do this. Long books are searched a chapter at
  a time so the page stays responsive, and if a very common word turns up more
  matches than are useful, the list says so rather than quietly showing you part
  of the answer.
- **Highlights made on a Kobo now say which device they came from.** The
  reader's Highlights and notes panel showed a bare internal word like "kobo";
  it now shows the name you gave the device. Highlights with no device recorded
  — everything made before this was tracked — are listed exactly as before, just
  without a label (#325).
- **You can now write a note about a book without highlighting anything first.**
  Notes could only ever be attached to a passage, so there was nowhere to put a
  thought about the book as a whole — "the argument in chapter 3 never lands"
  had to be pinned to a sentence that was not really the point. **Write a note**
  at the top of the reader's Highlights and notes panel opens a blank note, and
  it appears alongside your highlights on the book's Highlights page (#325).

- **The new UI's reader can go full screen.** The classic reader has always had
  a full-screen button; the new one didn't, so on a laptop or tablet you read
  with the browser's chrome eating the top of the page. There's now a
  full-screen control in the reader's top bar. It's hidden on devices that
  can't do it (an iPhone can only full-screen video, not a page) rather than
  shown as a button that does nothing (#325).

- **Your highlights and notes are now listed inside the reader, and you can jump
  straight back to one.** Seeing what you had marked up meant leaving the book
  for the Highlights page and losing your place — the classic reader has had an
  in-reader panel for this all along. The new UI's reader now has a highlighter
  button in the top bar, with a count, opening a drawer that lists every
  highlight in the book with its note. Picking one takes you to that passage.
  Highlights that came from a Kobo or KOReader are listed and labelled too,
  though a few of those have no saved position to jump to (#325).
- **Reporting a problem now fills the report in for you.** Reporting a bug meant
  landing on a blank GitHub form that asked you to type out your version, your
  browser and which page you were on — and if the app had just crashed, the
  error message was gone from the screen by the time you got there. The "Report
  Issue on GitHub" item in the Help menu, and the link on an error page, now
  open a report that already has all of that filled in, including the error
  itself when there is one. Nothing is sent by your library: it writes the
  report in your browser and hands you a link, so you see the whole thing and
  can edit or delete any of it before deciding whether to post it. Your address,
  your library's name, your file paths and your book titles are never included.

- **You can now write a note on a highlight while reading in the browser.**
  Highlighting text in the new UI's reader only ever saved the colour — there
  was nowhere to record *why* you highlighted it, even though notes made on a
  Kobo or in KOReader have always shown up on the book's Highlights page. Select
  a passage and the popup now offers **Add note** alongside the colours; tap a
  highlight you have already made and you can add, edit or remove its note.
  Highlights carrying a note are drawn with a dashed outline so you can pick
  them out at a glance, and tapping one shows the note without opening the
  editor. Notes sync into the same place as everything else, so they appear on
  the Highlights page and in Markdown/CSV/JSON exports (#325).

- **Two new cover fill styles that fill the e-reader frame instead of adding a
  border.** Every existing style pads the cover out to your device's shape,
  which leaves a mirrored, blurred or coloured band down the sides. If you would
  rather see the artwork itself edge to edge, there are now two more options in
  the fill-style dropdown: **Stretch to fill**, which scales the cover to the
  frame and accepts a little distortion, and **Crop to fill**, which keeps the
  proportions honest and trims a strip off the two long edges instead. The six
  original styles are untouched and Edge mirror is still the default, so nothing
  changes unless you pick one. Requested by @mgrimace (#1280).

## [v4.1.33] - 2026-08-08

### Changed

- **On a sign-in-with-your-provider-only server, the login page stops asking
  you to click one button.** If standard login is switched off and exactly one
  OAuth provider is configured, the login page existed only to be clicked
  through — it now starts that provider straight away. Add `?local=1` to the
  login URL if you ever need the plain page back, which is how an admin gets in
  when the provider itself is down. Cancelling at the provider's consent screen
  used to hand your browser straight back to it, over and over; that loop is
  gone too, and it predates this feature. Servers with standard login enabled,
  or with more than one provider, are unchanged. Contributed by
  [@lduesing](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1411)
  ([#1411](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1411)).

### Fixed

- **More of the interface reads in Traditional Chinese.** Coverage went from
  619 to 919 translated phrases, and 130 entries that gettext had guessed and
  marked provisional — provisional entries are dropped when the catalogue is
  compiled, so they were showing in English — are now confirmed translations.
  Contributed by
  [@siuwai1999](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1424)
  ([#1424](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1424)).

- **Installing outside Docker still lost your settings database, and imports
  died without saying why.** The previous fix moved `app.db` and `dirs.json`
  to the folder you installed into, but `cwa.db` — the one holding your CWA
  settings, import history and enforcement records — kept looking for a
  `/config` folder at the top of your filesystem. If it could write there you
  got a second config directory nothing else reads; if it could not, importing
  a book stopped partway through and the process exited reporting success, so
  nothing in the logs said anything had gone wrong. All three files now resolve
  the same way, a failure to open the database says which path it tried and
  exits non-zero, and adding a missing settings column no longer depends on
  `/config` being writable — that step used to be skipped silently on exactly
  these installs. Docker sets `CALIBRE_DBPATH=/config` explicitly and is
  byte-for-byte unaffected. Follows on from the packaging work reported by
  @Thovi98.

- **Installing outside Docker put your database somewhere the app never
  looks.** On a source install, the setup script wrote `app.db` into a
  `/config` folder it created at the top of your filesystem, while the app
  itself reads its database from the folder you installed into. Nothing said
  anything was wrong; you just got a first-run setup screen and an empty
  library, with the seeded database sitting in a directory nothing opens. The
  two halves now resolve the config folder the same way, so a source install
  keeps its database where the app reads it. `CWA_DIRS_JSON` had the matching
  problem — it moved `dirs.json` for the scripts but not for the app, which
  would have pointed your ingest and your library at two different places —
  and is now honoured by both. Docker installs set these explicitly and are
  byte-for-byte unaffected. Reported by @Thovi98, packaging for YunoHost.

- **First run printed a chown error that was not an error.** Outside the
  container there is no `abc` service account to hand files to, so setup
  reported `chown: invalid user: 'abc:abc'` and a failed-command traceback on
  every run. The files were already owned by the right user. Setup now says it
  is skipping the step and why, and only reports a genuine permission problem.
  Reported by @Thovi98.

- **Installing outside Docker failed on the first setup script.** If you install
  from source rather than pulling the image — a distro package, a systemd unit,
  anything not living at `/app/calibre-web-automated` — `auto_library.py` quit
  with `FileNotFoundError` looking for a starter database under `/app`, a
  directory that only exists inside the container. The file was in your install
  the whole time; the scripts just weren't looking where the code actually was.
  They now work out their own location, so a source install sets itself up
  without patching. The same run then reached a second copy of the problem and
  tried to create your library at `/calibre-library` no matter what
  `dirs.json` said; it now uses the folder you configured. Docker installs
  resolve to exactly the same paths as before and are unaffected. Reported by
  @Thovi98, who packages Calibre-Web NextGen for YunoHost, and follows the
  `cps/` cleanup @chloeroform did in #1438.

- **Upgrading a source install no longer looks like it lost your settings.**
  Earlier builds put the database in a `/config` folder at the very top of the
  filesystem, whatever directory you installed into. Now that setup uses your
  install directory, a machine upgrading from one of those builds has a real
  database in the old place and none in the new one — and setting up a fresh
  empty one there would have left you looking at an empty library with your
  users and books apparently gone. Setup now stops before that happens, tells
  you which database it found, and gives you the one setting that keeps it.
  Nothing is moved or deleted for you, because only you know which copy is the
  one you want. Fresh installs and Docker are unaffected.

- **The container reported itself unhealthy, and the library count showed 0
  books.** A path cleanup landed a reference to a setting the file never
  imported, so the lookup that finds your Calibre library raised an error the
  moment anything called it. Two places call it, and both quietly treat any
  error as "no library": the `/health` endpoint every Docker, Compose and
  Kubernetes setup polls started answering "degraded" forever even though the
  app was serving pages normally, and the book count on the instance rendered
  0. If your orchestration restarts or refuses to roll out on a failing
  healthcheck, that is why. Affects the `:dev` channel only — no published
  release shipped it.

- **The log no longer opens with a warning about rate-limit storage on every
  startup.** Calibre-Web-NextGen serves from a single process, so the
  rate limiter's in-memory counters are shared by everything that reads them
  and are the correct choice here. The limiter library could not tell that
  the choice was deliberate, because the setting was simply left at its
  default, so it warned that the setup was unsuitable for production on each
  boot. The setting is now stated explicitly. Nothing about rate limiting
  changes — login attempts are still capped the same way — the log just stops
  raising a concern that did not apply. Reported by @chloeroform (#1443).

- **The Tags page showed columns of "…" instead of tag names.** The grid was
  sized before the per-row rename and delete buttons existed, so once those
  arrived they took their space out of the tag name itself: in a 1280px-wide
  window the name had 86px of a 244px cell, and 87% of tags were cut off. Rows
  carrying those buttons now get a wider column — three across instead of four
  on a typical desktop — and a long name uses a second line before it
  ellipsizes. Measured on a 152-tag library, names cut off went from 87% to 9%
  on desktop, 41% to 9% at the 720px width in the report, and 32% to 8% on a
  phone. The Authors, Series and Publishers lists keep their current column
  count and gain the same second line; the compact list view is unchanged.

- **A third-party KOReader sync client is no longer left guessing why a book
  looks unsynced.** Positions that exist only as a percentage — the ones the
  web reader and a Kobo produce — are deliberately held back from clients that
  haven't said they can use them, because older plugins would try to jump to a
  position they can't understand and lose your place. The problem was that
  "held back" and "never synced" looked identical from the client's side: an
  empty answer, with nothing naming the setting that would reveal the position.
  The server now says what it is holding and how to ask for it, logs the same
  thing for anyone reading the server log, and the sync protocol documentation
  now covers the parameter and both position formats. Nothing changes for the
  bundled plugin or for anyone syncing today. Reported by @sroebert (#1445),
  who hit this building Crossink and had to read our source to find it.

- **The "help translate this" notice no longer reappears after every update, and
  now works outside Docker.** The app remembered that it had already shown you
  the notice by writing a small file into its own program folder, which gets
  replaced whenever you update — so the reminder came back each time. Outside
  Docker that folder doesn't exist at all, so the note was never saved and the
  reminder never appeared for anyone running from source. It's now kept
  alongside your settings, where it survives updates. Reported by @chloeroform
  (#1447).

- **If your library lives in a sub-folder, NextGen stopped leaving a stray
  `metadata.db` at the top of it.** Something in the startup checked for a
  database at the top level of your library folder, and the act of checking
  created an empty one there. That stray file is what made versions 4.1.20 to
  4.1.31 refuse to start for some people — 4.1.32 already stopped it breaking
  startup, and now it isn't created in the first place. Two other things were
  looking in the same wrong place and now find your real library: the KOReader
  sync checksum job, which had been failing with "no such table: books" on every
  restart, and the reading statistics, which had been reading an empty database
  and reporting nothing. If you already have a stray file, it's safe to delete
  once you're on this version.

- **Installing from source no longer reports the previous version.** A checkout
  or pip install made from the v4.1.31 or v4.1.32 tag identified itself as one
  release older than it was, so the update check kept offering an update that
  was already installed. Docker users were never affected — those images take
  their version from the build, not from this file. Reported by @chloeroform
  (#1437).

- **The interface now reads in Spanish throughout, instead of leaving about
  half of its labels in English.** With the language set to Spanish, the admin
  screens, metadata editing, upload, shelves, the reader and a long tail of task
  and error messages still showed in English. Another 196 phrases were worse
  than untranslated: gettext had guessed them from a similar English sentence and
  marked the guess provisional, and a provisional entry is dropped when the
  catalog is compiled — so those rendered in English while Spanish that said
  something else, sometimes the text of an entirely different string, sat in the
  file waiting for somebody to confirm it. A few outright reversed the meaning of
  the English. Spanish was covering 1,378 of 2,645 phrases and now covers all
  2,645, which makes it the most complete translation the project ships. Wording
  for add, delete, edit, file, email and eReader is now consistent across the
  interface. Contributed by
  [@HaruIjima-kun](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1469)
  ([#1469](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1469)).

## [v4.1.32] - 2026-08-07

### Added

- **Reading in the browser now carries over to KOReader.** Read a few chapters
  in the web reader, then open the same book on your KOReader device and it
  moves to roughly where you stopped, instead of resuming where the device
  itself last was. It lands near the spot rather than exactly on it — the
  browser records a position KOReader's engine cannot resolve, so the two share
  a percentage — and it applies when you open the book, not during a bulk
  library sync. This needs the updated NextGen Progress Sync plugin on the
  device; until you update it, nothing about its behaviour changes. Reported by
  @jrodrigoferreira and kept current by @iroQuai (#1366, #324).

### Changed

- **A sign-in page whose only button is your one provider now just takes you
  there.** If your server runs in OAuth-only mode with standard login switched
  off and exactly one provider switched on, opening the login page showed you a
  page whose sole purpose was to click through to that provider. NextGen now
  starts it for you. Servers that still allow username-and-password sign-in keep
  the normal login page. If the provider is unreachable, or you want the plain
  page back for any reason, add `?local=1` to the login URL. Contributed by
  @lduesing.
  ([#1411](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1411))
- **Cancelling a sign-in at your provider now returns you to the login page
  instead of bouncing you back to the provider forever.** Backing out of the
  provider's consent screen used to hand you straight back to it, with no way
  off the merry-go-round short of clearing cookies. This affected OAuth servers
  before this release too, including ones that never turned on the automatic
  start above.
  ([#1411](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1411))

### Fixed

- **Fixed: the container refused to start on every release since v4.1.20 if a
  leftover `metadata.db` was sitting at the top of your library folder.** The
  log filled up with `no such table: custom_columns` over and over and the app
  never came up; rolling back to v4.1.19 was the only way out. NextGen picks
  your library by looking for `metadata.db`, and it had started trusting the
  first file with that name — so an empty or leftover one at the root of
  `/calibre-library` was mounted as your library and hid the real one in the
  folder below it. It now checks that a file is genuinely a Calibre database
  before mounting it, says in the log which file it skipped and why, and keeps
  looking. If nothing usable turns up at all it stops with an explanation
  instead of looping, and never writes over the files it found. Reported by
  @sammiq.
  ([#1428](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1428))

## [v4.1.31] - 2026-08-06

### Added

- **You can now re-apply covers and metadata to your whole library from the
  admin page, instead of a shell.** NextGen writes your edits into the ebook
  files themselves, but only for the book you just edited — so anything changed
  before a fix, or imported with bad metadata, kept the old values inside the
  file even though the web page looked right. The only way to sweep the whole
  library was a `docker exec` command that isn't in the docs. There's now a
  **NextGen Cover & Metadata Enforcement** page, linked from the admin page next
  to the EPUB Fixer, with a Start button, a live progress bar and log, a Cancel
  button, and an archive of previous runs — the same shape as the convert and
  EPUB-fixer pages. This is what you want after updating to v4.1.30, which
  taught NextGen to write `.kepub` files: a single pass backfills every book you
  sent to a Kobo before that release, so your series and tags finally show up on
  the device. Reported by @stripeymonkey.
  ([#1408](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1408))

- **Your Kobo now gets books in Kobo's own format, automatically.** Kobo devices
  read two kinds of EPUB: a plain one, and a "kepub" that Kobo's own store always
  sends. The kepub is the one the device is built for — faster page turns,
  working chapter progress, and highlights and annotations that actually stick.
  Until now NextGen only made a kepub the first time a device asked for a
  particular book, so most of your library sat in the plain format. There's now a
  **Produce and prefer KEPUB for Kobo delivery** switch in Settings → Kobo, **on
  by default** — on a fresh install and when you update to this version — and it
  makes the kepub ahead of time for every book you've already sent to a Kobo, so
  it's ready before the device asks. EPUB stays the source format and nothing is
  replaced; the kepub is an extra file about the same size, so expect the books
  you sync to your Kobo to take roughly twice the disk they do now. Turn the
  switch off and you get the old behaviour. If kepubify isn't installed the
  switch tells you so instead of silently doing nothing.

- **You can turn off the "Read now" and edit buttons on book covers.** If you
  read on an ereader, the "Read now" link on every cover is just noise, and on a
  touchscreen both it and the edit pencil stay visible all the time rather than
  appearing on hover — which made the library look busy. There's now a **Show
  Read now and edit buttons** switch in the library's View settings (the gear
  next to the sort control). Turn it off and the buttons come off every book
  cover, everywhere they appear: the library, shelves, smart shelves, search
  results, Discover and "More by this author". Both actions are still on the
  book's own page, which is what the cover has always linked to. The setting is
  remembered in your browser and is on by default, so nothing changes unless you
  ask it to. Thanks to @Glennza1962 for the request and @chloeroform for the
  detail about how the classic view handled this.

### Changed

- **Metadata working files moved onto your `/config` volume.** The change logs
  and scratch space the cover/metadata enforcer uses used to live inside the
  application folder, which is replaced wholesale every time you pull a new
  image. They now sit alongside the rest of your per-install state, so an edit
  saved moments before an upgrade still gets applied to the book file after it.
  Anything left in the old location is moved across automatically on first
  start; there is nothing to do. Thanks to @chloeroform for the patch.

### Fixed

- **Running the container as a non-root user gave you a container that said it
  was fine and served nothing.** If you start NextGen with `--user`, or under
  rootless Podman with `--userns=keep-id`, every service died the moment it
  tried to switch to its own app user — something an unprivileged process isn't
  allowed to do. The supervisor restarted them forever, so `docker ps` showed
  the container **Up** while nothing was listening on the port and the log
  filled with `Operation not permitted`. NextGen now checks whether it can
  switch users before trying, and stays as whoever you started it as when it
  can't. It also stops trying to take ownership of your files in that mode,
  which produced most of those errors, and says once in the log why. Running
  normally is unchanged. Diagnosed down to the call sites by @KucharczykL, from
  nine days of running it under rootless Podman.
  ([#947](https://github.com/new-usemame/Calibre-Web-NextGen/issues/947))

- **"Source Code" in the package details opened a list of downloads instead of
  the code.** If you inspect the installed package — `pip show`, a package
  index, the dependency view — its Source Code link pointed at the releases
  page, which is already what the Release Management link is for. It now opens
  the repository. The same details block used to send you to the upstream
  tracker for bugs in this build; that was repointed here by @chloeroform in
  [#1298](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1298), and
  this finishes the last link that was still wrong.
  ([#1361](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1361))

- **Kobo syncs wrote to the database once per book instead of once per batch.**
  Each book a Kobo received was recorded in its own separate save, so a sync
  carrying a hundred books did a hundred separate writes — and everyone else's
  pages waited behind them. It's now one write per batch. You'll notice it most
  on a device's first sync and on libraries kept on a NAS, where each write is
  slow.

- **Kobo book covers froze the site while they were being prepared.** Covers are
  padded to your Kobo's screen shape the first time each one is needed, which is
  a fraction of a second of image work — but it was holding up every other page
  while it ran, and it happens once per cover, so a device catching up on a
  shelf-full stacked those pauses back to back. The padding now happens out of
  the way. This affects anyone with Kobo sync on, since cover padding is on by
  default; nothing about the covers themselves changes.

- **With "proxy unknown requests to Kobo Store" turned on, your Kobo could stall
  the site for seconds at a time.** Some of what a Kobo asks for is passed
  through to Kobo's own servers, and the site sat still waiting for their reply —
  up to 12 seconds if they were slow to answer, with everyone else's pages
  waiting too. Measured against the real store, individual calls took anywhere
  from 0.1 to 1.1 seconds. The waiting now happens out of the way. Only affects
  you if you turned that setting on; it's off by default.

- **Sending a large book to a Kobo briefly froze the site for everyone else.**
  If you have "embed metadata" turned on, every book sent to a Kobo is rebuilt
  on the way out so its details are up to date — and that rebuild was holding up
  every other page in the meantime. On a 24 MB book, an unrelated page load went
  from about 10 ms to 493 ms; it now stays at 21 ms, and the book still arrives
  just as fast.

- **A book could end up permanently broken on your Kobo if the server was
  restarted at the wrong moment.** While converting a book for Kobo, the new file
  was written straight into place, so stopping the container mid-write left a
  half-written book behind — and the next run would accept that half-written file
  as finished and record it in the library. From then on your Kobo was handed a
  file it couldn't finish opening, and nothing would ever repair it. Converted
  books are now written aside and only swapped in once complete and verified as a
  readable archive, and a damaged file is never accepted as finished.

- **One unreadable or unwritable book could stop every other book being prepared
  for Kobo — on every restart, forever.** If a single book failed to convert, for
  instance because the library is mounted read-only, the whole preparation run
  stopped at that book and started over from scratch at the next restart, getting
  no further. It now skips what it can't do, reports how many failed, and finishes
  the rest.

- **Right after updating, books sent to a Kobo could arrive in the wrong format
  and take 25 seconds each.** The first run after the update prepares your Kobo
  books in the background, and a download arriving during that window queued up
  behind the whole job, timed out, and fell back to the plain format. Downloads
  now go through immediately while that background work is still running.

- **Kobo syncs were slow on big libraries, and froze everything else while they
  ran.** Every sync re-opened and re-parsed each book's EPUB from disk just to
  check one rarely-used property, every single time — and because that reading
  happened inside the sync request, nobody else could load a page until it
  finished. That answer never changes unless the file itself does, so it's now
  remembered. Measured on a 215-book library on local disk, the per-100-book cost
  dropped from 400 ms to 11 ms; on a first sync after a restart it dropped from
  about 6 seconds to the same 11 ms. Two honest caveats: the memory holds 4,096
  books, and a sync walks the library in order, so libraries larger than that see
  little benefit on a full sync; and on a NAS or network share each book still
  costs one small filesystem check, so the saving is real but smaller than the
  local-disk numbers above.

- **The whole server paused whenever a Kobo asked for a book it hadn't converted
  yet.** The first time a Kobo downloaded any book that didn't already have a
  kepub, the conversion ran inside that request and froze every other page for
  everyone until it finished — and because it queued behind whatever else the
  server was doing, a download landing behind a long import or conversion held
  the freeze for that job's whole duration too. Measured on a 24 MB book, an
  unrelated page load went from 9 ms to 754 ms; it now stays at 21 ms.

- **The whole library stops responding while a book is being imported.** Saving
  a metadata edit, renaming or merging a tag, or uploading while an import was
  running could stop the server answering *anyone* — not just the person who
  saved, but every page for every user, until the import finished. Nothing was
  logged and it recovered on its own, so it read as "the server is randomly
  slow" rather than as one action blocking the rest. Both jobs need the same
  library lock, and the web side waited for it in a way that also parked the
  thread every other request is served from. It now waits without holding
  everyone else up: the edit still queues behind the import, which is correct
  and unchanged, but the rest of the library stays usable while it does.
  Measured on a test instance, an unrelated page load during that wait went
  from 6.5 seconds to 36 milliseconds.

- **The new tag tools read in English on an otherwise Russian interface.**
  Merging a tag, deleting one, and the confirmation prompts that tell you how
  many books are affected all arrived in v4.1.30 without Russian text, so the
  Tags page switched to English at exactly the point it was asking you to
  confirm something destructive. Two upload and reading-position messages had
  the same gap. The new interface falls back to its English text when a phrase
  is missing rather than reporting anything, so the page still worked and
  simply stopped being translated. All thirteen phrases are now translated and
  Russian is complete again at 2,622 of 2,622. Contributed by
  [@standhaftsohnsergius](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1392)
  ([#1392](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1392)),
  translation by ZIZA.

## [v4.1.30] - 2026-08-04

### Added

- **Tags can be merged and deleted from the Tags page.** Tidying up a library
  meant living with whatever tags had accumulated. Renaming a tag onto a
  near-duplicate — "Sci-Fi" onto "SciFi", which is how you merge two tags into
  one — was refused with "A tag with that name already exists", so consolidating
  them was impossible, and there was no way to delete a tag at all, not from the
  Tags list and not from a tag's own page. Now the rename tells you which tag it
  clashed with and how many books that one has, and offers to merge into it; the
  books move across and the leftover tag disappears. Delete removes a tag from
  every book that carries it, and the books themselves are kept. Both are on the
  Tags list itself, so you can spot near-duplicates side by side and fix them
  without opening each tag first, and both ask before they change anything.
  Editing metadata is required, so read-only accounts and guests see the plain
  list as before. Reported by @magdalar.

### Fixed

- **Series and other metadata edits now reach your Kobo.** Setting a series name
  and number on a book saved fine in the library, and the change showed up in the
  web interface, but the book on a Kobo still had no series — and downloading the
  file back confirmed the series was missing from it. Books converted for Kobo are
  stored as `.kepub` files, and those were the one format the metadata writer
  skipped, so every edit reached the `.epub` and the library while the file your
  reader actually opens was left untouched. Re-saving did not help, because
  nothing was wrong with the edit. `.kepub` files are now written too, so setting
  or changing a series, adding tags and updating the cover turn up on the device
  after the next sync. Clearing a field is not covered yet — remove a series or a
  tag and the `.kepub` keeps the old value, tracked in #1376. Existing books pick
  up their metadata the next time you edit them, or in one pass from Settings if
  you run the cover and metadata enforcement over the whole library. Reading
  positions and bookmarks already on your reader are preserved. Reported by
  @bjekel.

- **Books already sitting in the ingest folder when the container starts are
  now imported.** If a book was waiting in the ingest folder at the moment
  Calibre-Web NextGen started — you copied files in while it was stopped, the
  server rebooted mid-copy, or an import was still pending when the container
  restarted — it was never picked up. No error appeared, nothing showed in the
  log, and the book simply never arrived in the library. Restarting did not
  help; the only way out was to touch or re-copy every file. The ingest folder
  is now swept once at startup, so anything waiting there gets imported. Books
  left in the retry queue by a previous run are also picked back up instead of
  waiting for an unrelated file to arrive.

### Security

- **Requests that change your library are now refused when they come from
  another website.** Every write the new interface makes already had to carry a
  one-time token, and a page on another site cannot read that token — but if one
  ever obtained it, the server would have carried out the write without noticing
  the request came from somewhere else entirely. It now checks, for the whole
  `/api/v1` surface at once rather than route by route, and refuses anything that
  says it came from a site other than yours. Nothing changes for ordinary use:
  your own browser identifies itself correctly, and tools like `curl` or a script
  that send no such information keep working as before. If you reach your library
  through a reverse proxy, it has to tell the server both the address **and**
  whether the connection is `https` — a proxy that handles TLS but forwards no
  `X-Forwarded-Proto` leaves the server thinking the request arrived over plain
  `http`, and writes are refused even though the address matches. Most proxies do
  this correctly out of the box. If yours does not, either forward
  `X-Forwarded-Host` and `X-Forwarded-Proto`, or set the existing `PROXY_HOST` and
  `PROXY_SCHEME` variables, or name the address you actually use in a new optional
  `CWNG_TRUSTED_ORIGINS` setting, comma-separated. No setting is needed for a
  normal install, and the same symptom already showed up as `http://` links in
  emails and redirects, so a install that works today is very likely unaffected.

- **The Statistics page no longer shows your server's version details to
  everyone.** It listed the exact Calibre-Web NextGen release, the host kernel
  build, the Python build and the version of every library the server uses —
  around 70 entries — to any visitor who could open the page. On an instance
  with guest browsing turned on, that included people who were not signed in at
  all. It is enough detail to look up known vulnerabilities for the exact
  software you are running, which matters if your instance is reachable from
  the internet. Those details now go to admins only, and the server withholds
  them rather than just hiding them on the page, so they are no longer sent to
  anyone else. Book, author, series and category counts are unchanged for
  everyone. Reported by @kabili207; @chloeroform sent the first fix and the
  page-side change.

## [v4.1.29] - 2026-08-03

### Fixed

- **Marking a book unread no longer marks it read instead.** Telling a book you
  had not read it — from the book editor, a bulk edit, or the API — set it to
  *read* whenever that book had never been marked either way before. The
  opposite of what was asked, and the only way to notice was to look at the
  checkmark afterwards. It happened on ordinary libraries and on ones where an
  admin has pointed Calibre-Web at a custom column for read status. Both now
  record what you actually asked for.

  Read status is also kept in step now if you use a custom column for it.
  Calibre-Web tracks reading in two places — your column, and an internal record
  the Kobo and KOReader sync both write to — and only the column was being
  updated when you toggled a book. So the "Currently reading" marker could drift
  away from the checkmark on the book, and a book you had marked Read could
  still be reported to your Kobo as one you were part-way through. Both records
  now follow the toggle.

  One limit worth knowing if you use a custom read column: the toggle reaches
  your Kobo for books it has already synced, but not yet for a book the device
  has never seen. That gap is tracked on
  [#1350](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1350).

- **Japanese and Chinese ebooks now turn the page the right way in the new
  reader.** Books that read right-to-left were paged as if they read
  left-to-right: the button to go forward sat on the right of the screen, so
  tapping the side you actually read towards took you backwards a page instead
  of onwards. The arrow keys were reversed in the same way. Forward now sits on
  the left for these books, where it belongs, and the buttons announce what they
  really do for anyone using a screen reader. Books that read left-to-right are
  unchanged.

  This covers epub. Comics and manga read as CBZ or CBR still page
  left-to-right — they carry no equivalent marker for reading direction, so that
  needs its own detection and is tracked on
  [#1354](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1354).

- **Your reading position survives a busy database instead of being dropped.**
  Both readers save your place constantly — the classic reader on every page
  turn, the new one every second or so — and if that save failed because
  something else was writing to the database at that moment, the browser was
  told it had worked. It hadn't: the position was thrown away, and because the
  browser thought it was saved, nothing ever went back for it. You would come
  back to the book and find yourself pages behind, with nothing in the log to
  explain it. A save that fails now reports the failure instead of a success,
  and both readers act on it: the new reader retries a few times, and the
  classic reader keeps your place locally and sends it the next time you open
  the book.

  Two honest limits. There is still no on-screen warning when a save fails for
  good — the new reader announces it to screen readers only
  ([#1352](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1352)) —
  and if you close the tab within a few seconds of turning a page, the new
  reader can still lose that last page turn. Neither is a step back from the
  previous release; the new reader did not send your position anywhere at all
  before this one.

  The same "said it worked when it didn't" answer turned up in three other
  places, all now fixed: changing an admin password from the command line could
  print "Password for user X changed" and exit successfully when the change had
  in fact been rolled back; revoking a Kobo sync token could report success
  while the token stayed valid; and editing an allowed-registration domain in
  the admin panel could show the new value in the table without it being saved.

- **The Epub Fixer stops reporting the same fixes every time you run it, and
  stops touching books you deleted.** Running it over the same library
  repeatedly kept listing conversions like "Converted page_styles.css from
  ascii to utf-8" — on every run, for books it had already been through. The
  conversion was never real: a stylesheet that is plain ASCII is *already*
  valid UTF-8, so nothing was being changed, but it was counted and announced
  as a fix anyway. Worse, every book was rewritten and copied into the backup
  folder whether or not anything about it changed, so a library-wide run
  restamped every file — which pushes the whole library back through Kobo,
  KOReader and any file-sync you have set up, and grew the backup folder every
  time. Books that genuinely need fixing are still fixed, backed up and
  rewritten exactly as before; books that don't are now left alone, and the log
  says "No issues found" instead of inventing two. A book whose language
  Calibre never set was counted the same way: the fixer left the language
  exactly as it found it and still recorded that as a repair, adding a row to
  the Epub Fixer history on every run. It no longer does. The fixer also no
  longer walks Calibre's hidden `.caltrash` folder, so books you deleted are no
  longer processed and reported alongside the ones in your library.

- **The "update available" banner stops re-appearing every time you restart.**
  The banner is meant to show at most once a day, and it remembered the date it
  last appeared in a file. That file was kept in a part of the container that
  gets wiped whenever the container is recreated, which is exactly what happens
  when you pull a new image. So the reminder forgot itself at the one moment it
  was most likely to be redundant, and admins saw it again on the next page
  load. It now lives in your `/config` folder alongside the logs, so the
  once-a-day promise holds across restarts and upgrades. You may see the banner
  one extra time on the first start after updating, then it settles.
  Thanks to @chloeroform for finding and fixing this.

### Added

- **Reading in your browser now counts towards your reading progress
  everywhere else.** Until now the web reader kept its position to itself: it
  could *show* you how far your Kobo or KOReader had got, but reading a few
  chapters in the browser left no trace. Your Kobo still thought you were where
  you left it, and the book still showed the old percentage in your library.
  Picking a book up on the web during a lunch break and then going back to your
  device meant finding your place by hand. Now the position you reach in the
  browser travels the other way too — your Kobo picks it up on its next sync,
  the progress shown on the book updates, and finishing a book in the browser
  marks it read. Both the classic reader and the new interface do this.

  Reading backwards never costs you anything: if your Kobo is at 80% and you
  flip back to chapter 1 in the browser, your own place in the browser follows
  you, but the furthest point stays 80% so nothing on your device is lost.
  Starting a book over is still "mark as unread", which clears it everywhere as
  it always has.

  One honest limit: this covers the Kobo direction and the progress shown in
  your library. KOReader reads its position from a separate store in a format
  only KOReader understands, so it doesn't pick up browser reading yet — that
  half needs a position translation and is still tracked on
  [#324](https://github.com/new-usemame/Calibre-Web-NextGen/issues/324).

  Worth knowing if your server has several users *and* an admin has pointed
  Calibre-Web at a custom column for read status: that column belongs to the
  book rather than to each reader, so one person finishing a book in the
  browser now shows it as read for everyone. Marking a book read by hand always
  worked that way on those libraries; what is new is that reading to the end
  does it too. Ordinary libraries keep read status per person and are
  unaffected. Discussion of what the right behaviour should be is on
  [#1351](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1351).

## [v4.1.28] - 2026-08-02

### Fixed

- **The button at the bottom of a page works again while the "new interface"
  notice is on screen.** The notice sits along the bottom of the window, and it
  was covering the last thing on the page — so clicking the middle of that
  button did nothing at all, and only a thin sliver along its top edge
  responded. Scrolling all the way down did not help. The clearest case was the
  emergency "Restore Calibre Database (Last Resort)" button on Admin → Database
  Configuration, but it applied to any page ending in a button or a link. On
  phones it was worse: the notice is taller there because it wraps onto two
  lines, and it hid the last button completely rather than just its lower edge.
  Pages now keep enough space clear at the bottom for the notice, at every
  screen size. Dismissing the notice was always a workaround and still is; you
  no longer need it.

- **The emergency "Restore Calibre Database (Last Resort)" button now actually
  restores.** On Admin → Database Configuration, clicking it did nothing at all —
  no message, no error, no restore. It was quietly saving the database settings
  again instead, so anyone reaching for it during a real library corruption got
  a button that looked like it worked and didn't. It now rebuilds your Calibre
  database from the OPF files in your library, as the page describes. The rest of
  the page is unchanged, and the Save button is unaffected. Spotted and diagnosed
  upstream by @luisalduucin.

- **Typing a page address with a slash on the end no longer gives you "404 Not
  Found".** `/kosync/` failed while `/kosync` worked, and the same was true of
  156 other pages — admin settings, your profile, statistics, search, the shelf
  and author pages. Links inside the app were always fine, so this only bit
  people who typed an address, bookmarked one, or followed a link from a forum
  post that happened to end in a slash. Addresses that end in a slash now take
  you to the page instead of an error, including behind a reverse proxy on a
  sub-path. Reported by @iroQuai.
- **The admin settings page no longer leaves one option in English.** With the
  interface in another language, the "Default book language" dropdown still
  opened on "Show All" while every other label on the page was translated. It
  now reads in your own language — "Alle talen" in Dutch, "Montrer tout" in
  French. The same dropdown in your account settings was already correct; both
  pages now build it from one place, so they cannot drift apart again. Reported
  by @iroQuai.
- **The Upload button no longer disappears once you browse anywhere.** In the
  new UI it only ever showed on the plain Library page, so the moment you opened
  an author, a series, a tag, Hot, Discover, Top Rated or a book, there was no
  way to add a book at all — the classic view keeps Upload in the toolbar on
  every page. Upload now stays put while you browse, and it is also in the
  account menu (next to Admin), so it is reachable from anywhere including on a
  phone. Reported through the in-app feedback form.
- **"Enable Uploads" now actually disables uploads.** Switching it off in Admin
  hid the button in the classic view but nothing more — the new UI still offered
  Upload, and the upload request still went through either way. The setting is
  now enforced on the server and the button is hidden in both views. Uploading
  stays on by default, so nothing changes unless you deliberately turned it off.

## [v4.1.27] - 2026-08-02

### Changed

- **The admin "Version Information" table now reports the Calibre you are
  actually running.** It used to show a value stamped into the image at build
  time, so if the Calibre binaries had been replaced, or the converter path
  pointed somewhere else, the number on the page was not the number in use.
  It is now read from the binary itself — the same source the Statistics page
  already used — and formatted as `v9.11.0` to match the rows above it. When
  Calibre can't be found or can't be run, the row now says which of the two it
  is instead of "Unknown". Thanks to @chloeroform for the change.

- **The Kepubify row of that same table now reports the running binary too.**
  It had the same problem for the same reason, and it was the more visible of
  the pair: the Statistics page already read the real binary, so the two pages
  could show different Kepubify versions on the same install with no way to
  tell which one was right. Both now read the same source. As with Calibre, a
  Kepubify that can't be found or can't be run says so rather than showing
  "Unknown". Thanks again to @chloeroform.

- **The Russian interface is complete again — the custom-columns section of the
  edit-metadata screen now reads in Russian.** Three phrases there were still in
  English on an otherwise fully Russian page: the "Custom columns" heading, the
  "Not set" placeholder shown for an empty column, and the hint telling you a
  field takes comma-separated values. Russian is back to every string
  translated. Contributed by
  [@standhaftsohnsergius](https://github.com/standhaftsohnsergius)
  ([#1269](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1269)).

### Fixed

- **The "Duplicates found" popup kept naming books you had already deleted.**
  If you removed duplicate copies in Calibre itself rather than in the web app,
  the popup carried on listing them — while the Duplicates page and a fresh
  scan both correctly reported nothing. The popup was reading a list saved at
  the time of the last scan and never re-checked it against your actual
  library, so it was the one place still remembering the deleted books. It now
  re-checks before it shows, and a group whose books are gone (or archived, or
  hidden from you) drops out. Groups that merely lost one copy now show the
  real remaining count instead of the stale one. The sidebar duplicate badge
  reads the same number, so it was wrong in the same way and is fixed too.

- **A duplicate you dismissed could come back on its own.** Dismissals were
  being matched against a label built from the title and author of whichever
  copy happened to sort first, so editing a book's metadata — or importing
  another copy — quietly changed the label and the dismissal stopped applying.
  Dismissals now hold onto a stable identity that metadata edits don't move.
  Thanks to @blahblah57, whose report on the duplicates popup led here.

- **Marking a book unread left its "Started reading" and "Last synced" dates on
  the page.** The percentage cleared, but the two dates stayed — and "Last
  synced" jumped forward to the moment you pressed the button, so a book you had
  just marked unread looked like it had synced seconds ago. The reading position
  the device holds was also left behind, which meant a Kobo could quietly restore
  the exact spot you had just cleared on its next sync. Marking a book unread now
  clears the whole position: both dates and the device resume point. Books that
  were already left in this state by an earlier version display correctly again
  without any migration. Thanks to @uschi1 for catching it and following up.

- **Saving a book from the edit-metadata screen, or switching on a metadata
  source, made the server stop answering everyone.** Not only the tab doing the
  work — every other person's page load hung for as long as the cover download
  or the metadata lookup took, which on a slow cover host is up to 30 seconds.
  Both actions now do their network work off the request handler, so the rest of
  the site keeps responding while they run. Measured on a real server during a
  1.5s cover download: other page loads went from 1 request served with a
  1254ms worst-case wait, to 201 served with an 18ms worst case.

## [v4.1.26] - 2026-07-31

### Changed

- **Ebook conversion and metadata reading now run on Calibre 9.11.0**, up from
  9.1.0. Ten minor versions of Calibre fixes land in one step, covering format
  conversion, metadata extraction and the ingest path — so books that previously
  converted badly, imported with wrong or missing metadata, or failed to ingest
  at all are worth retrying. Thanks to @chloeroform for the upgrade and
  @darkmatterpelican for reporting it.

### Fixed

- **KOReader's plugin updater kept saying "no new release available" when a newer
  sync plugin existed.** If you had pointed Updates Manager (or
  appstore.koplugin) at the main Calibre-Web NextGen repository, it stopped
  finding updates after v4.1.16 — nine releases in a row shipped no plugin
  download for it to see, so it reported you were current while three plugin
  fixes went out without reaching your device. Plugin-changing releases now
  attach the plugin download automatically, so that setup updates itself again.
  Releases that don't touch the plugin still publish nothing, so you won't be
  prompted to reinstall an identical plugin.

- **The interface now reads in Polish throughout, instead of leaving about two
  thirds of its labels in English.** With the language set to Polish, the admin
  screens, metadata editing, upload, shelves, the reader and a long tail of task
  and error messages still showed in English. A further 273 phrases were worse
  than untranslated: gettext had guessed them from a similar English sentence and
  marked the guess provisional, and a provisional entry is dropped when the
  catalog is compiled — so those rendered in English while Polish that said
  something else sat in the file waiting for somebody to confirm it. Polish was
  covering 950 of 2,609 phrases and now covers all 2,609, which makes it the most
  complete translation the project ships. Contributed by
  [@bywciu](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1249)
  ([#1249](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1249)),
  building on the original Polish translation by Radosław Kierznowski.

- **German now reads in German across several hundred more labels and
  messages.** With the language set to German, a long tail of admin screens,
  task and error messages, and much of the new interface still showed in
  English. German was covering 1,584 of 2,609 phrases and now covers 1,891.
  Two of those were previously worse than untranslated: the *Email Your Users*
  admin heading said "Benutzer bearbeiten" ("edit user") and the warning for
  sending mail with nobody chosen said "select a book" rather than "select a
  recipient". Both are now correct, and both now actually appear — gettext had
  them marked as unconfirmed guesses, and an unconfirmed entry is dropped when
  the catalog is compiled, so the German sat in the file while the screen
  showed English. Contributed by
  [@monimkxl-web](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1264)
  ([#1264](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1264)).

- **Every CWA settings page 404'd when the app was mounted under a subpath.** If
  you run Calibre-Web NextGen behind a reverse proxy on a prefix that starts the
  same way as its own pages — `/cwa` being the obvious one — then "CWA settings
  (ingest/convert)", "Duplicate detection settings", the statistics dashboard,
  and the library-refresh button all came back as Not Found, while the ordinary
  Admin links right beside them worked. That mismatch was the tell: the mount
  prefix was being removed from any address that merely *began* with the same
  letters, so `/cwa-settings` was cut down to `-settings`, which is not a page.
  All 37 CWA pages and actions were affected — settings, duplicate detection,
  library refresh, log viewing and downloads, the EPUB fixer, library conversion,
  scheduled tasks and the statistics screens. The prefix is now only removed at a
  real path boundary, so both styles of proxy setup work: one that strips the
  prefix before passing the request on, and one that leaves it in place. A prefix
  written with a trailing slash (`PROXY_SCRIPT_NAME=/cwa/`) is also accepted now
  — it used to break every page in a second, separate way. Reported by
  [@chloeroform](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1248)
  ([#1248](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1248)).

### Added

- **The KOReader page now explains how to auto-update the sync plugin.** Visiting
  `/kosync` only ever described the manual download-and-copy route, so the
  in-place update path existed but was undiscoverable — the repository to point
  an update manager at was written down nowhere a user would look. That page and
  the README now name it, and spell out why the plugin's version can sit behind
  your server version without anything being wrong.

## [v4.1.25] - 2026-07-30

### Added

- **You can give ComicVine your own API key.** ComicVine searches have always
  gone out on a single key shipped inside the app that every install shares, so
  one busy install can use up the allowance for everyone and searches quietly
  come back empty. You can now put your own free key in the 🔑 Keys panel of the
  metadata search window and get your own allowance. Nothing changes if you
  don't: ComicVine keeps working out of the box on the shared key. If you prefer
  to configure it at the container level, `COMICVINE_API_KEY` and
  `COMICVINE_API_KEY_FILE` work too. When ComicVine does refuse a search, the log
  now says so and tells you which key was used, instead of looking like the book
  simply wasn't found. Reported by
  [@tomaioo](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1242)
  ([#1242](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1242)).

- **Custom columns are editable in the new UI.** Your own calibre columns — page
  counts, reading status, notes, shelf location — showed up on a book's page but
  there was nowhere to change them, so setting one meant switching back to the
  classic view. The edit screen now has a Custom columns section with the right
  control for each column type: a number box for integers, a date picker, a
  yes/no menu, a star rating, a text area for long notes, and a dropdown of the
  allowed values for enumerated columns. Reported by @jasonxbergman (#997) and
  by mx.meredith on Discord.

### Fixed

- **A mistyped API-key file path can no longer hang or crash the whole server.**
  If you supply a provider token by pointing `HARDCOVER_TOKEN_FILE` or
  `COMICVINE_API_KEY_FILE` at a file (the Docker-secrets style), the app reads
  that file when it needs the token. Point it at something that isn't a plain
  file — a named pipe nothing is writing to, or a device like `/dev/zero` — and
  the read never finished: the whole app froze, or memory climbed until it was
  killed. Both now fail cleanly with a log line naming the file, and the read is
  size-limited. A correctly configured secret file behaves exactly as before.

- **A custom column holding just the word "None" no longer erases itself when
  you save.** Type `None` into a notes or comments column — on its own, as the
  whole value — and the column came back empty, in both the new UI and the
  classic editor, with the save reporting success. Anything already in the
  column was lost. `None` is the value the yes/no dropdown uses behind the
  scenes to mean "not set", and that meaning was being applied to every kind
  of column, including free-text ones where it is ordinary writing. Number and
  date columns are deliberately unchanged: there the word still empties the
  field, as it always has
  ([#1233](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1233)).

- **Deleting a highlight in KOReader now actually removes it from the server.**
  Creating highlights synced fine, but deleting one reported "Server push
  failed" and the deletion never went anywhere — reopen the book on another
  device and the highlight was still there. The push was failing inside the
  plugin before it ever became a request, so nothing showed up in the server log
  either, which is why this took several passes to find. The KOReader plugin is
  updated to 4.1.25; open KOReader's Updates Manager to pick it up, or the plugin
  page in its menu will show the new version. Reported by
  [@iroQuai](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920)
  ([#920](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920),
  [#905](https://github.com/new-usemame/Calibre-Web-NextGen/issues/905),
  [#699](https://github.com/new-usemame/Calibre-Web-NextGen/issues/699)).

- **The version number on the admin page no longer links to a release that
  doesn't exist.** On a build that was never stamped with a version — running
  from a source checkout rather than one of the published Docker images — the
  version read `v0.0.0`, and because that looks like an ordinary version it was
  turned into a link to a release tag of that name, which 404s. It now renders
  as plain text when there is nothing real to point at. The same page also
  stopped showing a stray blank line after the version, and now agrees with the
  version the app reports to other services. Contributed by
  [@chloeroform](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1231)
  ([#1231](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1231)).

- **Brazilian Portuguese covers 120 more of the interface, and 57 phrases that
  were holding the wrong text are corrected.** With the language set to
  Brazilian Portuguese, the Hardcover match-review screens, the announcement
  email form, backup and restore messages, the app-password help text and a
  long tail of task and error messages still read in English. Some of those
  were worse than untranslated: gettext had guessed them from a similar English
  sentence and marked the guess provisional, so the file was holding Portuguese
  that said something else entirely — "Hardcover ID applied successfully" was
  carrying the text for "{} user(s) removed successfully", and "Email Your
  Users" was carrying "Edit Users". A provisional entry is dropped when the
  catalog is compiled, so those showed in English while the wrong Portuguese sat
  in the file waiting for somebody to confirm it. All 57 are now written out
  properly, which takes Brazilian Portuguese to 1,409 of 2,609 phrases.
  Contributed by [@pedronora](https://github.com/pedronora)
  ([#1227](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1227)).

- **Ingest told you to install an ACSM plugin you already had.** When an `.acsm`
  fulfillment ticket failed to convert, the log always said no ACSM-capable
  plugin was installed — even when one was installed, had run, and had printed
  the actual reason it gave up, such as `DeACSM v0.0.16: ADE auth is missing or
  broken`. That sent people looking for a missing plugin instead of at the real
  problem. The ingest log now repeats the plugin's own reason when a plugin ran,
  and still suggests installing one only when nothing handled the file. Reported
  by @auspex (#984).

## [v4.1.24] - 2026-07-29

### Fixed

- **The "Browse languages" button on the What's New page now reads in Russian.** Russian is otherwise fully translated, so this one phrase sat in English on a screen that already said "Просмотр авторов" and "Просмотр тегов" right beside it. The new interface uses its English text as the lookup key, so a missing translation quietly renders the English rather than reporting anything — which is how a single gap like this survives until someone reading the page notices it. Russian is now complete at 2,606 of 2,606 phrases. Contributed by [@standhaftsohnsergius](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1220) ([#1220](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1220)).

- **The new interface now speaks Dutch throughout, instead of showing most of its labels in English.** The sidebar, search, upload, book pages, shelves and settings were largely English even with the language set to Dutch, which is what "several labels are still in english, others in Dutch" meant when it was reported. Nothing was broken, which is why it lasted: the new interface uses its English text as the lookup key, so a missing translation quietly shows the English rather than reporting anything, and only someone reading the screens would notice. Of the 821 phrases the new interface can translate, Dutch had 84. It now has all of them — 737 added. Along the way the wording was lined up with the Dutch already used on the older screens, so tags read as "Labels" and shelves as "Boekenplanken" everywhere rather than changing name depending on which page you were looking at. The five built-in shelves ("Currently Reading", "Highly Rated" and the rest) were a separate problem found while checking the fix: they come from a different part of the code, so they sat in English in an otherwise Dutch sidebar even once everything else was translated, and they are now Dutch too. So were the sidebar's Appearance and theme settings, the sort fields, the whole list of search filter conditions ("contains", "is between", "is empty") and the What's New buttons: the check that was meant to catch missing Dutch could only see phrases written out at the point they are displayed, and those are assembled from a list, so 76 of them were never checked and stayed English while the check reported Dutch as complete. The check now works from the full set of phrases the app ships for translation, which is what the two earlier gaps had in common, so a phrase cannot go missing by virtue of how it happens to be written. Release notes stay in English on purpose. Other languages are still mostly untranslated in the new interface and are tracked separately. Reported by [@iroQuai](https://github.com/new-usemame/Calibre-Web-NextGen/issues/886) ([#886](https://github.com/new-usemame/Calibre-Web-NextGen/issues/886), [#1217](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1217)).

- **Most of the new interface now speaks French instead of falling back to English.** Uploading a book, editing its metadata, the Files and convert-format panel, your profile page, the admin screens, the cover picker and the reader were largely in English even with the interface set to French. Nothing was broken, which is why it lasted: the new interface uses its English text as the lookup key, so a missing translation quietly shows the English rather than reporting anything, and only someone reading the screens would notice. Of the 821 phrases the new interface can translate, French had 276. It now has all of them — 545 added — so the pages in the report are covered along with the ones not yet reached, including the Appearance and theme settings, the sort fields and the full list of search filter conditions ("contains", "is between", "is empty"). Two checks were added so this cannot creep back unnoticed: one fails the build if a French phrase goes missing, and one covers all 28 languages, catching a translation that loses a placeholder like the name in "Reset password for {name}" — which would look translated while rendering wrong. Release notes stay in English on purpose. Other languages are still mostly untranslated in the new interface and are tracked separately. Reported by [@hayvan96](https://github.com/new-usemame/Calibre-Web-NextGen/issues/615) ([#615](https://github.com/new-usemame/Calibre-Web-NextGen/issues/615)).

- **A KOReader sync that could not read the device's highlights no longer reports them as deleted.** To work out what you removed, the plugin compares the highlights on the device now against the ones it last sent, and anything missing is named to the server as a deletion. Whether it had actually managed to read the device was decided by a fixed property of the device type rather than by the read itself, so a read that came back with nothing was indistinguishable from a book you had cleared by hand — and every highlight in it was named for deletion. Coming back with nothing is not unusual: the plugin picks the source before asking the server for the book's highlights and reads it afterwards, so closing the book while that request is in flight is enough, as is the reader's own database being locked or an SD card being pulled. The server carries out the deletions it is given and does not bring a deleted highlight back, so the loss was permanent. A read that fails now says so, and a sync that cannot see your highlights leaves them alone; one that genuinely finds none still syncs the deletion, so removing your last highlight works as before. Found while investigating [#920](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920), reported by [@iroQuai](https://github.com/new-usemame/Calibre-Web-NextGen/issues/699). Needs plugin 4.1.24 on the device.

- **Adding a book no longer fills the log with "Permission denied" warnings, and the one-time database upgrades now actually record that they've run.** Every ingest printed five warnings about being unable to write to `/app/calibre-web-automated/.cwa_migrations`, a folder that doesn't exist and isn't writable. The upgrades themselves worked, so nothing was broken in a way you could see — but because they could never write down that they'd finished, they ran again from scratch on every single book that came in. The cause was that the app works out where to keep its own files from a setting that was only being handed to two of the eleven background services. The ingest service wasn't one of them, so it kept its notes in the program folder instead of your config folder, while everything else used the right one. That setting is now applied once for the whole container, so every service agrees on where state lives, including any added later. Reported by [@auspex](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1162) ([#1162](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1162)).

- **When a highlight fails to sync, KOReader now tells you why instead of just "Server push failed".** The plugin knew the reason and threw it away: it was written to the debug log, which is off unless you have turned it on, and the part of the code that shows the message was handed a blank. So a sync that never left the device looked exactly like one the server had rejected, and neither the device nor the server had anything written down about it. The reason is now shown on screen and recorded in `crash.log`. This is a diagnostic change rather than a fix for the underlying failure, and it is what the remaining investigation into highlight deletions ([#920](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920), reported by [@iroQuai](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920)) has been waiting on.

- **A running install is told about new releases again, instead of being stuck on whatever was newest the day its container started.** The admin page's "Update available" line compared your installed version against a value fetched once, at container start, and written to a file — so a container that had been up for a week was still comparing against the release list from a week earlier, and the notice for anything published since never appeared. Restarting the container was the only way to refresh it, which is the one thing someone who doesn't know an update exists has no reason to do. The latest release is now looked up when the page is actually rendered, cached for six hours so it costs at most a handful of requests a day, and run on a background thread so a slow lookup delays only that one page and never holds up anyone else's browsing. Two related mix-ups went with it: `--version` on the command line and the updater's own version report both named the newest *published* release rather than the one you were running, which made the updater tell some installs they were already current when they weren't. Reported by [@chloeroform](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1108) ([#1108](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1108)).

## [v4.1.23] - 2026-07-28

### Fixed

- **A newly imported book no longer has a different book's details written over it.** With automatic metadata fetching switched on, importing a book would sometimes replace its correct title, author and description with those of an entirely different book — often another title by the same author, sometimes one that isn't published yet. Nothing flagged it: the log read `Successfully applied`, and the only way to notice was to spot the wrong book in your library later. The cause was that whichever result a metadata site happened to list first was accepted without checking it was even the same book. A freshly imported file usually carries no ISBN, and the ISBN was the only thing being checked. Results are now matched on the title's identifying words, and one that doesn't match — or that matches the title but names a different author — is refused, leaving the book as it was imported. Books in a series are the case this most needed to get right, since their titles differ by only a word or two. Reported by [@auspex](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1164) ([#1164](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1164)).

- **A book you just edited no longer drops out of your library.** Save a change to a book, head back to the library, and the book you had just edited was missing from the grid until you reloaded the page. The library holds on to the cards it has already loaded so that coming back from a book leaves you where you were, and saving an edit was pulling the edited book straight out of that store — which is the right thing to do when a book is deleted, and the wrong thing here. The book still exists and still belongs in the list, and the only page the library asks for again on the way back is the one you were sitting on, so a book from any earlier page had nothing to bring it back. Where it did return, it returned as the very last card of everything loaded, which from the top of the library is indistinguishable from gone. An edited book now keeps its place in the list and shows its new title, author and series straight away, including on pages you have scrolled past. Reported by [@magdalar](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1169) ([#1169](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1169)).

- **KOReader devices stopped recognising a book once its file changed on the server, and re-downloading it never helped.** Progress sync identifies a book by a fingerprint of the file's contents, and the server only knows the fingerprints of files it has actually served. The plugin was reading that fingerprint out of KOReader's own cache, which is stored per file location and survives the file at that location being replaced. So once a book's file changed on the server (a Calibre database rebuild, a metadata write-back, a re-import), the device kept reporting the fingerprint of a copy it no longer held, and the server logged `No book found for checksum`. Re-downloading the book made things worse rather than better, because each download registered one more fingerprint the device would never produce. The plugin now works the fingerprint out from the file it actually has, and falls back to the cached value only when that file cannot be read. Update the NextGen Progress Sync plugin to 4.1.23 on each device to pick this up. Reported by [@Metamatam](https://github.com/new-usemame/Calibre-Web-NextGen/issues/991) ([#991](https://github.com/new-usemame/Calibre-Web-NextGen/issues/991)).

- **The edit pencil no longer sits on top of a book's series or author line, and "Read now" no longer breaks across two lines on a phone.** The bottom of each book card wasn't a real layout: the pencil floated over the card and room for it was reserved by padding the "Read now" label. That works only while the card is wider than the space being reserved — on a phone in Compact or Dense view the card is around 82–106 pixels and the reservation alone was 60, so the label wrapped, the row grew, and the pencil rode up into the line above it. Books with no readable format had no "Read now" at all, so the pencil landed directly on the series. The two controls now share one row, sized by the browser rather than guessed at, and on the narrowest cards the pencil scales down and the label gives way to its icon instead of being squeezed. Reported by rogovmtlz on Discord, [@iroQuai](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1166) and [@HLRobius](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1166) ([#1166](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1166), [#1112](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1112)).

- **A book whose title, author or series contains one very long word no longer drags the page sideways on a phone.** The header column beside the cover is only about 217 pixels wide on a phone, and a word longer than that — a German compound title, a long transliterated name, a lengthy series title — ran straight past the edge and made the whole book page scroll horizontally. Those three lines now wrap mid-word when a word cannot fit on a line by itself; ordinary titles are unchanged, since wrapping still prefers to break between words ([#1178](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1178)).

## [v4.1.22] - 2026-07-27

### Changed

- **The "read" mark on a book cover is now a green "Read" label at the bottom-left, instead of a small tick in the corner.** It was a 22-pixel checkmark circle in the top-right with no wording, which was easy to miss at a glance — the reporter, who reads in the light theme because of their eyesight, pointed out that the classic view's labelled green badge was far easier to spot. It now says what it means, sits where the classic one sits, and gets larger again on phones and tablets. The wording follows your language, so a German library reads "Gelesen" exactly as the classic view does. Reported by [@uschi1](https://github.com/new-usemame/Calibre-Web-NextGen/issues/351) ([#1117](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1117)).


### Fixed

- **Books whose language is written as `ger`, `fre` or `dut` now show that language instead of "Unknown".** A language can be recorded two ways in book metadata: `deu`/`fra`/`nld`, which is what Calibre normally writes, or `ger`/`fre`/`dut`, which is what library-catalogue records and some EPUB files carry. Only the first form was recognised, so a book using the second showed "Unknown" as its language on the book page and in the language list, and importing one could be rejected outright with "'ger' is not a valid language". Both forms are now accepted for all twenty languages where they differ — German, French, Dutch, Chinese, Czech, Greek, Icelandic, Persian, Welsh and the rest. Relatedly, whether a language counts as valid no longer depends on the language you read the interface in. The list of language names is translated separately for each interface language and is incomplete for most of them, and importing checked a book against that list, so a Greek book could be refused as invalid for someone using the site in Portuguese while importing normally for someone using it in English. Imports are now checked against the full list of languages instead. The log line this produced on every single lookup has also been lowered from an error to a warning, since a language code we don't recognise is a detail of the book's metadata and not a fault in the server ([#1109](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1109)).

- **Two people using the library at once no longer break each other's pages.** The server kept one working copy of your library data and shared it across every request it was handling. As soon as any one page finished, it closed that copy, so any other page still being built lost the books it had already read and failed. In the log it showed up as `Instance ... is not persistent within this Session`, pointing at whatever the unlucky page happened to be doing at the time, which made it look like a different bug on every occurrence. It got likelier the busier the server was, so it hit big libraries, shared instances and anything running during an import hardest. Each request now keeps its own working copy ([#1150](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1150)).
- **A page you are reading no longer breaks because a background job finished.** Duplicate scans, thumbnail generation, metadata backups and Hardcover syncs all share the server's connection to your library, and when one of them finished it could close that connection while a page you had open was still reading from it. The page then failed, usually with `Cannot operate on a closed database` in the log. It was intermittent by nature — it only bit when the timing overlapped, which is why a manual scan could break browsing once and then work fine on the next try. Background jobs and page loads now keep their own handle on the library, so one finishing can no longer interrupt the other ([#1121](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1121), reported downstream of [#1048](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1048) by [@auspex](https://github.com/auspex)).

- **Your library keeps working when its extra fields can't be read.** Book pages, the books table and both search screens all ask the library for its custom-column definitions — the extra fields you can add to a book in Calibre. If that lookup failed because the library was mid-write, its folder had moved, or the definitions table wasn't there yet, those pages returned an error instead of simply leaving the extra fields out, even though the rest of the library was perfectly readable. Custom columns are supplementary, so these pages now load without them and note the reason in the log ([#1153](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1153)).

- **A book that fails to convert now still lands in your library.** If CWA could not convert an incoming book to your target format — a big or image-heavy PDF that ran out of time, a file with internals Calibre chokes on, a format needing a plugin you don't have — the book was dropped altogether: no entry in the library, and the file gone from the ingest folder. The log even said `Successfully processed` on its way past, so nothing suggested a book had gone missing until you noticed it wasn't there. A failed conversion says nothing about whether the file is a readable book, and the two settings that decline to convert — auto-convert switched off, or the format on your do-not-convert list — already import the original, so this was inconsistent as well as lossy. The original is now imported whenever a conversion fails.

  A long conversion needed a second fix to get there. Nothing inside the app limited how long a conversion could run; the only limit was the watchdog wrapped around the whole ingest step, and when that fired it killed the ingest outright, so none of the recovery above could happen — which is exactly what the reported 63MB PDF hit after 45 minutes. Conversions now have their own time limit set just inside the watchdog's, so running long ends as a normal failure and the book is imported in its original format instead of disappearing. Raising **Ingest Timeout** in CWA Settings raises both.

  Two smaller things from the same report. The log now names the folder it keeps the copy in, `/config/processed_books/failed/`, where before it said only "failed backup" — a copy existed, but not where. And when a conversion overran, the service claimed the app "should have timed out internally", which was misleading advice about a limit that did not exist; it now points at the setting that does control it. Reported by [@auspex](https://github.com/auspex) ([#1094](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1094)).

- **Opening your library no longer runs the same search twice.** Every visit to the library asked the server for the first page of books, then immediately asked for it again at a different size and threw the first answer away. Nothing looked wrong — the wasted answer never reached the screen — but on a large library that first page is the slowest query on it, and it was being run twice on every load, for every reader. The grid now waits until it knows how many columns it has before asking, so the page is fetched once ([#1144](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1144)).

- **Book pages no longer scroll sideways on a phone when a book carries long subject tags.** Libraries catalogued with Library-of-Congress subject headings — "France -- History -- Revolution, 1789-1799 -- Fiction" and the like — carry tags wider than a phone screen, and the tag row would not break one onto a second line, so the whole book page could be dragged sideways. It hit anyone reading without an editor account, guests included, because the editing view already wrapped its tags. Long tags now wrap ([#1170](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1170)).

- **The series line on a book cover is dark enough to read again.** The small series text under a title on each cover was styled with the muted grey the rest of the interface uses, and then faded a second time on top of that. The two together took it to a contrast of about 4:1 against the card, below the 4.5:1 that small text needs to stay legible, which made it hard to read for anyone whose eyesight or screen is less than ideal. The second fade is gone, so the line is the muted grey it was meant to be ([#1135](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1135)).

## [v4.1.21] - 2026-07-25

### Added

- **The reading-progress export now includes each book's identifiers, so an external tracker can match on ISBN instead of guessing from the title.** `GET /kosync/export` previously handed out only title and author, which is ambiguous for reissues, translations and common titles, and left the receiving service to guess. Every exported book now carries an `identifiers` map holding whatever Calibre has for it (ISBN, Goodreads, Amazon, and any custom types), or an empty map when the book has none. Contributed by [@Kyraminol](https://github.com/Kyraminol) ([#1092](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1092)).

### Fixed

- **Uploading a new cover now shows the new cover.** Replacing a book's cover from the edit page appeared to do nothing — the image on the left kept showing the old one, so it looked like the upload had failed even though it had worked. The cover lives at a fixed address, so the browser kept serving the copy it already had. The preview now updates the moment the upload finishes. Reported by [@chloeroform](https://github.com/new-usemame/Calibre-Web-NextGen/issues/989) ([#989](https://github.com/new-usemame/Calibre-Web-NextGen/issues/989)).

- **On a phone, the Edit button no longer sits on top of "Read now" on a book cover.** The label was clipped to "Read no…" because the pencil overlapped its tail — 52 pixels of it, on both phone and tablet widths. Both controls are permanently visible on a touch screen, so this was what every phone user saw rather than a hover quirk. The label now keeps clear of the button at every width, and cards you can't edit still centre it as before. Reported by [@Andrew-H2O](https://github.com/Andrew-H2O) ([#1112](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1112)).
- **Search engines are now told not to index your library.** `robots.txt` pointed at a file that had never existed, so every install answered "not found" — inherited from upstream Calibre-Web, where it is also missing. A crawler that gets no answer falls back to its own rules and indexes whatever it can reach, which on a server with guest browsing enabled is your catalogue, and by extension what the people using it read. The server now returns a policy that asks crawlers to stay out. If you deliberately want your library indexed, put your own `robots.txt` next to `app.db` in the config folder and it will be used instead — no rebuild, and it survives upgrades ([#1104](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1104)).

- **Books you email with "Send to Reader" now sync your reading position.** If you send books to your e-reader by email rather than downloading them, KOReader would push your progress and the server would quietly drop it — the position was saved but never attached to the book, so the library showed nothing and the log said `No book found for checksum`. The same book fetched over OPDS synced fine, which made it look like a device problem. The cause was on our side: the server recognises a book by fingerprinting the exact file it hands out, and it fingerprinted downloads but never the copy it emailed — which, with metadata embedding on, is a different file. Emailed books are now registered the same way downloads are, under both content and filename matching. Reported by [@uschi1](https://github.com/new-usemame/Calibre-Web-NextGen/issues/627) ([#627](https://github.com/new-usemame/Calibre-Web-NextGen/issues/627)).
- **The quick tag box on a book page now suggests tags you already use.** Adding a tag from the book page offered no suggestions, so it was easy to type "sci-fi" once and "Sci-Fi" the next time and end up with two tags meaning the same thing — which is exactly what two people asked for after the full editor got suggestions and this field didn't. It now offers matching tags as you type, skips the ones the book already has, and still lets you type something new. Arrow keys move through the list, Enter picks, Escape closes. Reported by [@magdalar](https://github.com/new-usemame/Calibre-Web-NextGen/issues/741) ([#741](https://github.com/new-usemame/Calibre-Web-NextGen/issues/741), [#572](https://github.com/new-usemame/Calibre-Web-NextGen/issues/572)).

- **When KOReader says "Server push failed", the server now records why.** Highlight sync gives the reader one message and no detail, and the server was writing nothing at all about it — a rejected push, a book it couldn't match, and a highlight it declined to store all left the log completely empty, so there was no way to tell them apart from the outside. Two of those cases even answered "success", which meant the reader reported the sync as fine while nothing had been saved. Every highlight sync now leaves a line naming the book and what happened to it — how many highlights were stored, deleted or dropped, and for a refusal, which field was wrong. Anyone chasing a highlight-sync problem can now get the answer from `docker logs`. Reported by [@iroQuai](https://github.com/iroQuai) ([#920](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920)).

- **Guests can open and read books again.** On a server with anonymous browsing enabled, a visitor who clicked "Read" got an error page in the classic view and was bounced back to the home page in the new interface — no book, no explanation. Three separate faults stacked up on that one click: the classic reader crashed before it could render, the new interface mistook "this visitor is a guest" for "this visitor's session expired" and signed them out, and the reader then waited forever for personal settings a guest never has. All three are fixed, and a guest now reads with the default appearance while signed-in readers keep their saved theme, font and position. Reported by [@bentsea](https://github.com/bentsea) ([#1074](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1074)).

- **Author names in the reading-progress export no longer come out with a stray `|` where a comma belongs.** An author stored in Calibre as "William H. Keith, Jr." was exported as "William H. Keith| Jr.", because Calibre escapes a comma inside a single author name and `GET /kosync/export` handed the stored form out unchanged. Any service ingesting the export was matching against a name no catalogue lists. The rest of the app already un-escaped it; the export now does too.

- **Firefox no longer draws permanent scrollbars down the side of the page.** Firefox 153 changed how it treats one of the scrollbar rules the app was using, and the effect landed the day people updated: bars that used to fade away when you stopped scrolling became fixed, always-on, and squeezed the content beside them. In the new interface that hit the sidebar and the Discover row; the classic theme had the same thing on both columns of every page. Both are fixed — the app now describes scrollbars using the standard properties, so Firefox goes back to its own fading scrollbars, and the slim dark styling is unchanged in other browsers. Reported by [@chloeroform](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1089) ([#1089](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1089)).

- **Adding the library to an iPhone or iPad home screen now gives you the app icon instead of a screenshot of the page.** Every page offered iOS an `.ico` file as its home-screen icon, and described it as a size that file does not contain. iOS cannot use an `.ico` there, so it gave up and used a thumbnail of whatever page you happened to be on. The correctly sized icon had been sitting in the app unused the whole time; every page now points at it, and the same fix applies to the new interface and to servers running behind a reverse proxy on a sub-path.

### Removed

- **The two leftover app icons that nothing used are gone.** `cps/static/icon.png` and `icon.svg` were the icons used before `favicon.ico` replaced them, and nothing had pointed at them since. They were still being shipped in every release, so every download carried about 29 KB of files no browser ever asked for. Reported by [@chloeroform](https://github.com/chloeroform) ([#1095](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1095)).

### Changed

- **The Russian interface is now complete — the last two English strings are translated.** The "Support Calibre-Web NextGen" link added to the user menu in v4.1.20 was the only text left untranslated in Russian, so it showed in English next to an otherwise fully Russian menu. Russian is now the only language in the app with every string translated and nothing falling back to English. Contributed by [@standhaftsohnsergius](https://github.com/standhaftsohnsergius) ([#1088](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1088)).

## [v4.1.20] - 2026-07-24

### Added
- **The classic interface now has a way to support the project.** There was no link anywhere in the classic UI — only the new interface had one — so anyone who wanted to chip in had to go looking for it. There is now a "Support Calibre-Web NextGen" entry in the user menu, in both the default and caliBlur themes.

### Fixed

- **The new UI no longer signs you out when a request doesn't make it through.** Clicking between shelves could spin and then drop you on the sign-in page, and signing back in didn't help for long — "remember me" included. The new UI treated any request that failed to reach the server as proof your session had expired, and it responded by ending the session for real, so one dropped request on a busy or slow server logged you out for good. It now checks whether you're actually still signed in before doing anything, and a request that simply didn't get through is reported as an error instead. Sessions that genuinely have expired still return you to the sign-in page as before. Reported by [@mrfearless](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1067) ([#1067](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1067)).
- **The edit page no longer jumps around when you rate a book.** On the new UI's edit page, the Languages field was 8 pixels wider while a book was unrated and snapped back the moment you clicked a star, so the row visibly shifted every time the rating changed. The stars now take the same space in both states. Reported by [@KucharczykL](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1064) ([#1064](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1064)).
- **Star ratings can be set again on the new UI's edit page.** Clicking a star did nothing on an unrated book, and wiped the rating on a book that already had one — so there was no way to rate a book from the editor at all. Clicking now sets the rating you aimed at (half-stars included), and it saves with the rest of the form. Reported by [@KucharczykL](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1061) ([#1061](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1061)).
- **Faster startup on large libraries.** On a big library the container could sit for several minutes on boot before the app came up — the startup step that locates your library and settings database scanned every file under `/config` and `/calibre-library` on each start. It now checks the usual location first and only falls back to a full scan when a database isn't where it's expected, so most installs boot in seconds. Diagnosed and first patched by [@chloeroform](https://github.com/chloeroform) ([#1022](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1022), [#1075](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1075)).

### Changed

- **The new UI now reads fully in Russian.** The duplicate-scan controls added in v4.1.19 and the annotation-sync task labels had no Russian translation yet, so Russian users saw those in English. They are now translated, along with a spelling correction in the Kobo delete warning. Contributed by [@standhaftsohnsergius](https://github.com/standhaftsohnsergius) ([#1058](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1058)).
- **Brazilian Portuguese now covers the new UI.** Large parts of the new interface — the cover picker, smart shelves, search filters and the sign-in screen — had no Brazilian Portuguese translation and fell back to English. 106 of those strings are now translated, and the smart-shelf button reads "Criar estante inteligente" so it matches the word used for shelves everywhere else. Contributed by [@pedronora](https://github.com/pedronora) ([#1072](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1072)).

## [v4.1.19] - 2026-07-21

### Changed

- **The new UI now reads in Brazilian Portuguese.** Around 120 strings added in recent releases had no pt-BR translation yet, so Brazilian Portuguese users saw them in English — reading progress, the cover picker, the account and profile actions, and most of the task and error messages. All of them are now translated, along with a handful of corrections to existing wording. Contributed by [@pedronora](https://github.com/pedronora) ([#1021](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1021)).

- **The container no longer re-installs Calibre on every start.** Each boot ran a Calibre installation step, on a container that already had Calibre in it — about 12 seconds of a one-minute startup on the hardware where this was reported, roughly two on a fast machine. The binaries did ship in the image; what was missing were the shortcuts that let the startup check find them, so the check failed and the install ran again. Those shortcuts are now built into the image, the check passes, and the step finishes in well under a second. Nothing about how Calibre itself works changes, and the step still repairs an image that turns up without them. Reported and originally patched by [@chloeroform](https://github.com/chloeroform) ([#875](https://github.com/new-usemame/Calibre-Web-NextGen/issues/875), [#1014](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1014)).

### Added

- **Smart shelves can be marked for Kobo sync from the new UI.** Ordinary shelves have had an "Enable Kobo sync" button on the shelf page since the new UI arrived; smart shelves did not, so the only way to set it was to open the rule editor and re-save the whole shelf. The button is now on the smart-shelf page too, next to Edit and Duplicate. It appears when your server has Kobo sync on and an admin has enabled "Sync Magic Shelves to Kobo", so it never shows up as a control that cannot do anything. Reported by [@auspex](https://github.com/auspex) ([#867](https://github.com/new-usemame/Calibre-Web-NextGen/issues/867), [#870](https://github.com/new-usemame/Calibre-Web-NextGen/issues/870)).

### Fixed
- **You can run a duplicate scan from the new UI again, and the Admin panel's duplicate entry now opens the settings.** The new interface had no way to start a duplicate scan at all: the button lives on the classic duplicates page, which the new one replaces, and the empty "a full scan is needed" notice told you to run it from CWA settings — a page that has no such button. The Duplicates page now has its own "Scan for duplicates" button that starts the scan in the background and tells you when it's queued. Separately, the Admin panel's "Duplicate Books" row opened the same page as the sidebar link, so it did nothing new; it now opens the duplicate-detection settings, where the matching rules, scan schedule and automatic-resolution options are. Reported by [@auspex](https://github.com/auspex) ([#1048](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1048)).

- **Anonymous browsing works again in the new UI.** With "Enable Anonymous Browsing" turned on, visitors were still stopped by a sign-in screen and could not reach the library at all — the classic view let them straight in, so the only way round it was to switch back. The new UI asked the server who you were, the server refused to answer for a guest, and the UI took that as "not allowed in" even though every other request would have been served. Guests now reach the library, and the account menu offers them a Sign in link instead of a sign-out and an account page they could not open. Sites without anonymous browsing enabled are unaffected and still require a login. Reported by [@bentsea](https://github.com/bentsea) ([#1023](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1023), [#1045](https://github.com/new-usemame/Calibre-Web-NextGen/issues/1045)).

- **Library sorting no longer merges distinct letters in Russian, Ukrainian, Greek and Japanese libraries.** A recent diacritic fix stripped accent marks from every alphabet, so Й and И, Ї and І, ά and α, and が and か each collapsed into a single letter in the book list, the A–Z filter and OPDS feeds. Accent folding now applies only to Latin text. ([#521](https://github.com/new-usemame/Calibre-Web-NextGen/issues/521))

- **Smart-shelf pages now warn you when a Kobo-sync mark isn't doing anything.** Marking a shelf for Kobo sync has no effect while your account is still set to sync your whole library to the device. Ordinary shelves already explained this; smart shelves didn't. The same note, and its one-click "Sync only my selected shelves" button, now appear on the smart-shelf page too. Originally reported by [@auspex](https://github.com/auspex) ([#866](https://github.com/new-usemame/Calibre-Web-NextGen/issues/866)).

- **The web interface no longer checks for duplicate books every 2.5 seconds, all day, on every open tab.** Any page you left open kept asking the server whether duplicates had been found — around 1,400 requests an hour per tab, on a library where nothing was happening. It filled up reverse-proxy logs and did needless work on the server. The check now runs when a page loads, when you come back to a tab, and while a duplicate scan is actually running (backing off as the scan goes on) — and stops as soon as there is nothing left to wait for. The duplicates badge and notification still appear on their own when a scan finishes. Reported by [@blurrycontour](https://github.com/blurrycontour) ([crocodilestick/Calibre-Web-Automated#1288](https://github.com/crocodilestick/Calibre-Web-Automated/issues/1288)), with a patch proposed by [@budget-coder](https://github.com/budget-coder) ([#1018](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1018)).

- **KOReader highlight syncs no longer say "Server push failed", and the whole server no longer freezes while a highlight is sent to Hardcover.** With "Sync Kobo annotations to Hardcover" turned on, every highlight in a book was sent to Hardcover one at a time while your device waited, and the server stopped answering *anything* — other people's page loads included — for about ten seconds per highlight. A book with a few highlights blew past the reader plugin's own time limit, so the device reported a failure for a sync the server had actually saved, and long freezes could make the container's own health check give up and restart it. Highlights are now saved and confirmed to your device immediately, and the Hardcover half runs in the background, where a slow or unreachable Hardcover can't hold anything up. Measured on the same machine: sending three highlights went from 30.2s to 0.13s, and an unrelated page load during that sync from 29.0s to 0.01s. Reported by [@iroQuai](https://github.com/iroQuai) ([#920](https://github.com/new-usemame/Calibre-Web-NextGen/issues/920), [#699](https://github.com/new-usemame/Calibre-Web-NextGen/issues/699)).

- **Kobo sync no longer occasionally un-downloads books from a magic shelf and takes your highlights with them.** If you sync only selected shelves and one of them is a magic shelf, a book you already had on the device could sometimes come back with the download arrow on it; re-downloading it lost the annotations and highlights you had made. The sync was working out which books belong to a magic shelf by loading each book's full record, and if the library database happened to be mid-rewrite at that moment — which the automatic ingest does routinely — a few books quietly failed to load and were treated as "no longer on the shelf", so they were archived off the device. Shelf membership is now read from the shelf's own book list, which does not depend on the library database being readable at that instant. Reported by [@TheDarkSpock](https://github.com/TheDarkSpock) and [@bigbold1023](https://github.com/bigbold1023) ([crocodilestick/Calibre-Web-Automated#1307](https://github.com/crocodilestick/Calibre-Web-Automated/issues/1307)).

## [v4.1.18] - 2026-07-20

### Added

- **Export all your KOReader reading progress as JSON.** A new read-only endpoint, `GET /kosync/export`, returns every book you have reading progress for — Calibre book id, title, authors, percentage, and when you started and last updated it — so you can feed your progress into another service (for example a unified media tracker). It authenticates the same way as the other KOReader sync endpoints (HTTP Basic, app passwords supported) and only ever returns your own progress, limited to books you're allowed to see. Example: `curl -u 'user:APP_PASSWORD' https://your-instance/kosync/export`. Contributed by @Kyraminol (#978).

### Changed

- **The new UI is fully translated into Russian again.** A dozen strings added in recent releases had no Russian yet, so Russian users saw them in English — among them the account and Kobo shelf-sync settings, the format picker and converter, and the "Something went wrong" error screen. All of them now read in Russian. Contributed by [@standhaftsohnsergius](https://github.com/standhaftsohnsergius) ([#1012](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1012)).

- **Startup logs now show where the time goes.** If your container takes a long time to come up, `docker logs --timestamps <container>` used to show long unexplained gaps, because two of the startup steps never said when they began — you couldn't tell whether a step was running slowly or hadn't started yet. The library-mount step and the web server now both announce themselves as they start, so every second of boot is attributable to a named step. Reported and originally patched by [@chloeroform](https://github.com/chloeroform) ([#1002](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1002)), while investigating slow startup for [#868](https://github.com/new-usemame/Calibre-Web-NextGen/issues/868).

### Fixed

- **Marking a shelf for Kobo sync now actually works — and the new UI tells you what else it needs.** Turning on "Kobo sync" for a shelf does nothing until your account is also set to sync only selected shelves; until now nothing said so, so a device would keep paging through the entire library instead of settling on the shelf. The shelf page now says it right where you make the mark, with a one-click switch and a note that books off the shelf leave the device but stay in your library. Separately, turning that account setting on used to leave your reader syncing everything anyway — the new UI skipped the step that tells the device to drop the shelves you are no longer syncing, and the step itself worked against the sync rather than with it: it quietly removed the server-side record of what your device already had, which is the only thing the next sync uses to tell the reader to let those books go. So the books stayed on the device permanently, and were hidden from your library here into the bargain. The next sync after you turn the setting on now removes exactly the books that are not on a shelf you selected, and leaves everything else — on the device and in your library — alone. Reported by [@auspex](https://github.com/auspex) ([#866](https://github.com/new-usemame/Calibre-Web-NextGen/issues/866)).

- **Switching a user to "sync only selected shelves" from the admin user list now takes effect properly.** Admins can flip that Kobo setting from the column in the user table as well as from the user's own settings page, but only the settings page told the reader to drop the shelves it should no longer be syncing — set from the table, the device kept every collection until someone toggled it again from the other screen. Both routes now do the same thing, whether you change one user or select several at once. Saving from the user table also tells you when a save fails instead of reporting success and quietly discarding it. Originally patched by [@Sanjays2402](https://github.com/Sanjays2402) ([#1010](https://github.com/new-usemame/Calibre-Web-NextGen/pull/1010)), following on from [#866](https://github.com/new-usemame/Calibre-Web-NextGen/issues/866).

- **A page that hits an error no longer blanks the whole new UI.** If anything went wrong while a page was drawing — a smart shelf that would not open, or a reader whose files could not be fetched after an upgrade — the new UI went completely blank. There was no message and no way back, so the only escape was to close and reopen the browser. Any such error is now caught and shown as a short "Something went wrong" screen with **Reload** and **Back to library** buttons, plus the technical detail if you want to include it in a bug report. Navigating away clears it. Reported by [@monimkxl-web](https://github.com/monimkxl-web) ([#855](https://github.com/new-usemame/Calibre-Web-NextGen/issues/855)).

- **Book covers no longer blend into the page.** A cover whose own artwork background happens to match your theme's background used to lose its edges and look like it was floating loose on the page. Every cover now has a thin outline in your theme's colour — in the library grid, on the book page, in the Discover and "More by this author" strips, in the table view, and in the duplicate list. Reported and originally patched by [@chloeroform](https://github.com/chloeroform) ([#987](https://github.com/new-usemame/Calibre-Web-NextGen/issues/987)).

## [v4.1.17] - 2026-07-19

### Added

- **Series name and number are back under the book covers in the new UI.** If your library is organized into series, each book card in the library, search results, and shelves now shows its series and position (for example "Dune #2") under the title and author, so you can see at a glance which series a book belongs to without opening it. The series-heavy library view already showed the position badge; this restores the series name that the classic view had. Requested by several users through the in-app feedback form ([#657](https://github.com/new-usemame/Calibre-Web-NextGen/issues/657)).

### Changed

- **Convert on the book edit page now offers a dropdown of valid target formats instead of a free-text box.** The control reads "Convert from [EPUB] to [MOBI]", the source list is limited to formats the configured converter can read, and the target list excludes the already-selected source.
- **Faster container startup, less disk churn.** On every boot the container was re-setting ownership across the entire application tree — around 1,800 files — which took anywhere from a couple of seconds to half a minute depending on your hardware, and on some storage back-ends copied every one of those files into the container's writable layer. The application code is read-only and already readable by everyone, so almost none of that work was needed. Startup now re-owns only the handful of folders the app actually writes to (metadata change logs and export temp), leaving the static code untouched ([#941](https://github.com/new-usemame/Calibre-Web-NextGen/issues/941)). Reported by @auspex and @chloeroform.

### Fixed

- **The Library remembers your sort order and read filter after a refresh.** In the new UI, changing the Library sort (for example to "Author A–Z") or the read-status filter (Unread/Read) no longer resets to the default when you reload the page — your choice is kept per browser and restored on the next visit. Series, author, and other scoped views keep their own natural ordering as before. Reported by @standhaftsohnsergius ([#640](https://github.com/new-usemame/Calibre-Web-NextGen/issues/640)).

- **“Read now” actions now form a straight bottom row across New UI book cards on iPad and other touch devices.** Short titles reserve the same two-line space as long ones, while shelf removal and quick edit are no longer hidden behind hover on touch hardware. Desktop keeps its uncluttered hover treatment, with keyboard focus revealing the actions. Thanks @Andrew-H2O (#863).

- **Dismissing the duplicate-scan setup notice no longer fails silently.** On a standard container, clicking to dismiss the one-time "run a full duplicate scan" notice returned a server error and the notice kept coming back, because the app tried to record the dismissal in a location it isn't allowed to write to. The dismissal is now stored on your config volume like other per-user settings, so it sticks and survives upgrades ([#992](https://github.com/new-usemame/Calibre-Web-NextGen/issues/992)).

## [v4.1.16] - 2026-07-17

### Added

- **You can now support CWNG development from the app** — announcements queue in the top banner, and clicking anywhere on the Ko-fi message opens Ko-fi and dismisses it; dismissals are remembered. A Support on Ko-fi link is also available in the Help menu.

### Fixed

- **GitHub releases include the KOReader sync plugin again.** The
  `cwasync.koplugin.zip` download disappeared after v4.1.11 even as three plugin
  fixes shipped, so people installing from the release page could not get the
  current plugin. v4.1.16 restores the ready-to-install archive and identifies
  the bundled plugin as version 4.1.16. Thanks to @KucharczykL for flagging the
  missing asset in [#400](https://github.com/new-usemame/Calibre-Web-NextGen/issues/400).

- **Brazilian Portuguese now covers ~150 more of the interface.** Strings across the reader, shelves, and admin screens that still showed in English — including the "New" badge — now appear in Portuguese, and four entries that displayed the wrong text are corrected ("Shelf duplicated successfully" had been showing the message for deleting users; "Read Status" now reads "Status de leitura"). Translation work by @pedronora ([#949](https://github.com/new-usemame/Calibre-Web-NextGen/pull/949)).

- **Russian is now fully translated.** The last 48 English strings — renaming a tag and its error messages, smart-shelf rule failures, page-not-found and page-load errors, and the Hardcover token-file notice — now appear in Russian, and a fuzzy entry on the Hardcover notice is confirmed. Translation update by @standhaftsohnsergius ([#970](https://github.com/new-usemame/Calibre-Web-NextGen/pull/970)).

## [v4.1.15] - 2026-07-17

### Fixed

- **KOReader stopped seeing new versions of the sync plugin.** If you update the
  plugin from inside KOReader — through Updates Manager or appstore.koplugin —
  the newest version it offered was the one from 13 July, even though three
  plugin fixes have shipped since: highlights and notes syncing into your
  library, highlight deletions syncing to the server, and a guard that stops a
  device deleting highlights it never had. The plugin releases those tools read
  had quietly stopped being published, so the fixes were in the server but never
  reached the device. The current plugin is published now, and publishing it is
  no longer a manual step that can be missed. If you install the plugin by
  downloading it from your own server's KOReader page, nothing changed for you —
  that copy was always current. Thanks to @KucharczykL for spotting it and to
  @filiporlo for #400.

- **Books with two or more authors were hard to read in the new UI.** Authors were separated
  with a comma — but an author's name can contain a comma itself ("Dumas, Alexandre"), so
  two authors came out as "Dumas, Alexandre, Maquet, Auguste" and you could not tell where
  one person ended and the next began. Authors are now separated with "&", the same way the
  classic interface, Calibre itself, and the new UI's own edit box ("Authors (separate with
  &)") have always done it — so the book page, the library grid and the table view now agree
  with the edit form instead of contradicting it. Tags, languages and publishers are
  unaffected and still use commas. Thanks to @chloeroform for the report.

- **New accounts ignored the default theme you picked in Admin.** Whichever theme an admin
  chose under Admin → Theme, some new accounts still started on Dark. Which accounts
  depended on how they signed up: people who registered themselves through the new UI got
  it wrong only on servers upgraded from an older build, while accounts created by OAuth,
  LDAP import, or an external/proxy login always got Dark no matter what you had set —
  those three still carried a hardcoded default from back when Light was removed, and were
  never updated when the six themes returned. Admin-created accounts were always fine, so
  the same setting could produce two different results on one server. All seven ways an
  account can be created now seed the theme you configured.

- **"Change cover" made the whole server unreachable until it finished.** Opening the
  cover picker on one book froze every other page for everyone using the server — up to
  about 12 seconds, however long the slowest metadata source took to answer. The same
  freeze hit the "Search metadata" button on the edit page. Measured on a test library: a
  book page that normally answers in 30ms took 11.4 seconds while a cover search ran; it
  now answers in well under a quarter second, and the cover search itself is no slower.
  Thanks to @darkmatterpelican for reporting it in #954.

- **Setting a default library view turned your library into the search page.** After saving
  a default view, the library home showed the "Advanced search" form pinned above the books,
  the page was retitled "Advanced search", and the library heading, its actions and the
  Discover strip disappeared. Your library now stays your library — it simply shows the
  books your default view selects, with a note saying so and a "Show all books" link to see
  everything again. Reported by @chloeroform.

- **Automatic duplicate resolution never ran if you set a cooldown.** Turning on the
  cooldown ("wait N minutes between automatic resolutions") stopped automatic duplicate
  resolution from running at all, and the log reported a wait of about four hours
  counting up rather than down. Two separate causes: the cooldown you typed was thrown
  away and replaced with one minute, and the clock comparison mixed your local time with
  UTC, so the wait never elapsed. If your server runs east of UTC the opposite happened —
  the cooldown was ignored and resolution ran on every scan. Both are fixed and your
  existing resolution history stays intact. Thanks to @jdbway, who diagnosed both causes
  and pinpointed the exact lines in #944.

- **Startup no longer sets permissions on your Calibre library twice.** Every container
  start walked the whole library once from a hardcoded list and again from `dirs.json`,
  and re-walked a folder inside `/config` that had already been covered. Each folder is
  now visited once, which shortens startup on large libraries. Thanks to @chloeroform for
  spotting it in the startup log and measuring it.

- **Russian screen readers announced the reader's progress as "Прочитано: 45% r"** — a
  stray letter left over from the English "read". It only ever reached people using a
  screen reader, since the text is spoken rather than drawn on screen. Brazilian
  Portuguese was already correct and is unchanged.

## [v4.1.14] - 2026-07-16

### Added

- **You can now hide books from your personal library in the new interface without deleting them or affecting anyone else.** Hide/Unhide lives beside Delete on book details, and View settings can reveal clearly marked hidden books whenever you want one back. The feature is on by default for new installations; upgrades preserve the admin's existing **Allow users to hide books** switch, which is the kill switch to check if Hide is absent.

### Fixed

- Translated entity pages now say “Show all authors/tags/…” in the signed-in
  user's language instead of leaking the English route segment, and locale-
  sensitive search labels now lowercase using the app language rather than the
  browser's language. Most-downloaded lists also remain usable for libraries
  large enough to exceed SQLite's single-query parameter limit.

- Brazilian Portuguese users now see more of the New UI in Portuguese,
  including book actions, upload feedback, favorites, and hide/archive status;
  stale catalog entries and misleading action/toast wording were corrected
  during adoption. Translation update by @pedronora (#865).

- Russian users now see the newly added New UI controls, smart-shelf date
  filters, theme choices, upload flow, and accessibility announcements in
  Russian instead of English fallback text. Translation update by
  @standhaftsohnsergius (#895), with terminology corrections during adoption.

- New UI translation updates no longer manufacture fuzzy guesses that look
  complete but disappear at runtime. Legacy SPA guesses are now an explicit
  untranslated review queue, an all-locale gate prevents fuzzy entries from
  returning, and reviewed French, Russian, German, and Hungarian navigation,
  shelf, status, error, and accessibility text now renders in those languages.
  Built-in smart-shelf names also follow the signed-in user's language without
  renaming the shelf (#879, #886).

- Hardcover setup no longer hides token status behind a disabled sync switch,
  points secret-file users at the wrong environment variable, or shows two
  conflicting enable checkboxes. One server-wide switch now controls both
  reading-progress sync and scheduled Hardcover ID fetching, existing enabled
  installations are preserved during migration, and compose deployments can
  manage it with `HARDCOVER_SYNC_ENABLED`. Startup logs report enabled/token
  presence and their sources without exposing the token. ([#897](https://github.com/new-usemame/Calibre-Web-NextGen/issues/897), [#898](https://github.com/new-usemame/Calibre-Web-NextGen/issues/898), [#899](https://github.com/new-usemame/Calibre-Web-NextGen/issues/899), [#900](https://github.com/new-usemame/Calibre-Web-NextGen/issues/900))

- **Classic catalog cards now use the same read checkbox state as book details:**
  checked means read and empty means unread, while the tooltip still names the
  action clicking will perform. Thanks @darkmatterpelican for the cache-free,
  list-versus-detail reproduction (#771).

- **Dismissing the classic-view “Try the new UI” banner now keeps it dismissed
  after updates.** It is a one-time adoption cue, not a What's New notice, so a
  previous version-specific dismissal is migrated to one durable browser choice.
  Thanks @darkmatterpelican (#907).

- **Advanced server settings now say before you click that they open in the
  classic view.** Those deep configuration pages intentionally remain in the
  proven server-rendered interface during the hybrid cutover; the New UI no
  longer makes that transition look accidental. Thanks @HLRobius (#909).

- **Series, tag, author, publisher, and language pages now put their real name
  in the browser tab.** Direct links previously captured the `…` loading state
  before the entity query finished and never refreshed it. Thanks
  @chloeroform (#892).

- **Tags can now be renamed from their New UI page.** Editors previously reached
  a read-only tag page with no rename action; the corrected name now updates the
  shared tag in the library and every linked book. Thanks @chloeroform (#914).

- **Signing in through the new interface now opens the requested page instead of showing “This page doesn't exist here.”** Password and magic-link logins honor safe same-site destinations, fall back to the library when no destination was supplied, preserve reverse-proxy subpaths, and reject links that try to send the browser to another site.

- **Syncing highlights from a second KOReader device no longer wipes the
  highlights from your first one.** Opening a book on another device could
  silently delete every highlight the other device had made, permanently and
  with no error — a later sync never brought them back. Deleting a highlight on
  a device still removes it everywhere, which is what this path is for; the
  device now says which highlights the user deleted instead of the server
  guessing from what a sync left out. Caught before release, so no published
  version ever shipped it (#920).

- **Deleting a KOReader highlight now actually syncs.** The fix released for
  this in v4.1.13 never reached the server: the plugin set the field, but its
  request spec did not list it, so it was dropped before the request was sent
  and the deleted highlight stayed in your library. Update the plugin to
  4.1.14 (Highlight sync → the plugin ships with this release) for device
  deletions to sync (#905, #906).
- Admin → Theme no longer says "Settings saved." and then changes nothing. The
  picker stored its choice in an old numbering the theme system stopped reading,
  so "Light" always came back dark. It is now the default theme for **new
  accounts**, it offers every theme (System, Light, Dark, Sepia, High contrast,
  Midnight) instead of just two, and a "Light" you saved earlier is honoured
  rather than discarded. Your own theme stays where it belongs, under Account →
  Theme. Thanks @auspex for reporting it and pushing back when the first fix
  missed the part you filed about.

- KOReader progress now appears on both classic and new book pages even when
  the book already had a read/unread record before its first matched sync. The
  devices could exchange positions while the web page showed no “KOReader
  Progress” entry because that existing-row path never created the separate
  bookmark state the pages display. This is a server-side fix; no device plugin
  update is required. Reported and carefully re-tested by @uschi1 (#627).

- **Signing out no longer drops a browser that prefers the New UI onto the
  classic login page.** The anonymous login state now honors the same durable,
  per-browser interface choice as the signed-in library, while new browsers,
  non-HTML clients, disabled-SPA instances, and reverse-proxy subpaths keep
  their existing behavior. Thanks to @iroQuai for reporting the logout gap
  after the separate #807 login-label fix. ([#908](https://github.com/new-usemame/Calibre-Web-NextGen/issues/908))

- The classic smart-shelf editor now actually offers working “In the past N
  days” and “Not in the past N days” choices for Publication Date and Date
  Added. Both editors now read the same rule schema, preventing fields and
  operators from silently drifting apart again. Reported by @Glennza1962
  ([#467](https://github.com/new-usemame/Calibre-Web-NextGen/issues/467)).
- KOReader: deleting a highlight on your device now removes it from Calibre-Web
  NextGen too. Previously the highlight stayed in the book's highlights list
  forever, however many times you synced. Reported by @iroQuai (#905). Update the
  NextGen Progress Sync plugin on your device to pick this up.

## [v4.1.13] - 2026-07-14

### Added

- **Metadata searches for English and Dutch books can now find Goodreads and bol.com results after you opt in to their clearly labeled best-effort providers.** Both are off by default, require no API key, use hard request timeouts, and leave other enabled sources working if either website blocks a request or changes its pages. ([#303](https://github.com/new-usemame/Calibre-Web-NextGen/issues/303), [#315](https://github.com/new-usemame/Calibre-Web-NextGen/issues/315))

- Platform-specific install and switch guides now cover Synology, Unraid, Portainer, TrueNAS SCALE, QNAP, Dockge, and Docker Compose, with verified first-run screenshots, safer migration guidance, and matching generated-wiki pages. Contributor documentation now also explains the supported local-development workflow and pull-request quality checks. ([#527](https://github.com/new-usemame/Calibre-Web-NextGen/issues/527), [#843](https://github.com/new-usemame/Calibre-Web-NextGen/issues/843), [#765](https://github.com/new-usemame/Calibre-Web-NextGen/issues/765))
- Book details and the sortable table now show when each book was added and last modified, restoring metadata that was only visible in the classic interface. ([#878](https://github.com/new-usemame/Calibre-Web-NextGen/issues/878))
- Libraries that need a standing filter—such as hiding comics by tag—can now save any advanced search as the account's default library view, with the choice following the user across devices and a one-click way to clear it. ([#498](https://github.com/new-usemame/Calibre-Web-NextGen/issues/498))
- KOReader highlights and notes from the open book can now sync into Calibre-Web NextGen, survive concurrent updates from multiple devices, and appear in the existing Highlights list on the book page. ([#699](https://github.com/new-usemame/Calibre-Web-NextGen/issues/699))

### Changed

- Editors can now correct a book title directly in the sortable table with keyboard-friendly Save/Cancel controls, while viewers retain a read-only table. ([#783](https://github.com/new-usemame/Calibre-Web-NextGen/issues/783))
- The new in-browser reader now keeps font family, size, margins, line height, and page theme with your account, so your preferred reading layout follows you between browsers and the classic/new interfaces; its appearance panel is touch- and keyboard-accessible on phones and desktops.
- Book grids can now load a chosen number of complete rows at any card density, Discover respects the server's random-book count, and touch-screen “Read now” actions align along the bottom of each card.

### Fixed

- The Fetch Metadata window's Keys panel now shows Hardcover as "Configured" when the token comes from the `HARDCOVER_TOKEN` environment variable or a `HARDCOVER_TOKEN_FILE` secret, instead of claiming no key was set. Searches worked the whole time — only the badge was wrong, which made a working setup look broken. ([#896](https://github.com/new-usemame/Calibre-Web-NextGen/issues/896))
- Hardcover auto-fetch now records what each run did, so the Stats & Activity page's Hardcover section shows the books processed and matched instead of staying blank. Runs still finished their work before, but every one of them logged "Error saving stats to database" and saved nothing. ([#876](https://github.com/new-usemame/Calibre-Web-NextGen/issues/876))
- Changing one classic-reader appearance control no longer erases the user's other saved reader settings.
- The classic book page's favorite star now changes immediately after a click instead of waiting for a reload, because object-shaped action responses no longer crash the shared flash-message handler. ([#880](https://github.com/new-usemame/Calibre-Web-NextGen/issues/880))
- Smart-shelf moving date windows are now available in the new interface's rule builder—not only the classic builder—with Publication Date and Date Added fields and day-based operators. ([#467](https://github.com/new-usemame/Calibre-Web-NextGen/issues/467))
- Reload metadata now reads PDF, FB2, comic, audio, EPUB, and KEPUB files instead of failing through an EPUB-only path, and applies only the details a file actually contains — a book whose file carries no title or author keeps the title and authors you curated instead of being renamed after its filename. Editors can also run it from the new book page. ([#877](https://github.com/new-usemame/Calibre-Web-NextGen/issues/877))
- Uploading a PDF now picks up the author recorded inside the file. PDFs without an XMP block — most of them — previously imported as "Unknown" even when the file said who wrote it. ([#877](https://github.com/new-usemame/Calibre-Web-NextGen/issues/877))

## [v4.1.12] - 2026-07-13

- **Newly imported books now sync KOReader progress immediately in filename-matching mode.** A book added after server startup could report “No book found” until it was downloaded once or the server restarted, leaving progress detached from the web UI and other devices. Both document identities are now registered as part of ingest. ([#509](https://github.com/new-usemame/Calibre-Web-NextGen/issues/509), [#627](https://github.com/new-usemame/Calibre-Web-NextGen/issues/627))
- **A replaced side-loaded book no longer stays duplicated in a Kobo's My Books list after the old copy is deleted.** Hard-delete sync now uses the full archive/removal response Kobo firmware honors, while preserving official Kobo-store sync responses and hiding the dead entry from Archive. ([#832](https://github.com/new-usemame/Calibre-Web-NextGen/issues/832))

### Added

- **Mobile libraries can show two, three, or four complete covers per row instead of spending the whole screen on one book.** Library View settings now offer Comfortable, Compact, and Dense layouts, remember the choice in that browser, and use more of wide desktop screens without cropping cover art. ([#835](https://github.com/new-usemame/Calibre-Web-NextGen/issues/835), [#764](https://github.com/new-usemame/Calibre-Web-NextGen/issues/764))
- **Series pages no longer force every book into the cover grid.** A keyboard- and touch-accessible grid/list switch provides a more readable alternative and remembers the choice. ([#662](https://github.com/new-usemame/Calibre-Web-NextGen/issues/662))

### Changed

- **Long tag collections no longer push a book's description several screens down on mobile.** Book details now keep the cover and useful title information together, collapse tags after the first eight behind an accessible Show all control, and show synced reading position as a semantic progress bar. ([#836](https://github.com/new-usemame/Calibre-Web-NextGen/issues/836))
- **Magic-link and SSO choices no longer stretch the login page into separate sections.** Every configured method now appears in one compact “Login with” row, including all enabled providers under their configured display names. ([#833](https://github.com/new-usemame/Calibre-Web-NextGen/issues/833))

### Fixed

- **High-resolution Amazon covers remain available when the Amazon metadata provider is turned off.** The cover picker now uses a book's stored ISBN to offer the high-resolution image independently, so unreliable Amazon metadata can stay disabled without losing the cover source. Thanks to @briffaantoine for identifying the missing configuration path. ([#304](https://github.com/new-usemame/Calibre-Web-NextGen/issues/304))
- **Russian and French no longer fall back to English across several new-interface menus.** Data-driven sidebar, Admin, filter, and sort labels now enter the translation catalogs just like directly translated text; Russian gains the remaining menu translations, French gains the library/search/sort translations reported in #615, and the classic database troubleshooting guide is now translatable. Credit: @standhaftsohnsergius (#844). Addresses [#719](https://github.com/new-usemame/Calibre-Web-NextGen/issues/719) and [#615](https://github.com/new-usemame/Calibre-Web-NextGen/issues/615).
- **A hidden Table view can be restored without switching back to the classic interface.** Customize navigation now includes the same server-backed “Show book list” setting that controls the Table link. ([#837](https://github.com/new-usemame/Calibre-Web-NextGen/issues/837))
- **The new book page shows the real imported filename again instead of losing it—or showing an internal timestamp/random staging prefix after a browser upload.** Uploads now carry the browser-selected name explicitly through ingest, and the SPA displays that stored name as “Imported as.” ([#840](https://github.com/new-usemame/Calibre-Web-NextGen/issues/840))
- **Reloading metadata now refreshes stale EPUB/PDF/other format sizes too.** The refresh rechecks every real file on disk and persists changed sizes, so a conversion or external replacement no longer leaves an obsolete size blocking Send to eReader. ([#841](https://github.com/new-usemame/Calibre-Web-NextGen/issues/841))
- **Shelf actions no longer push the page wider than a 375 px phone screen.** Rename, visibility, Kobo, reorder, and delete controls now wrap inside the shelf instead of creating horizontal scrolling.

## [v4.1.11] - 2026-07-12

### Added

- **The most-requested Light design is here, as part of a complete per-account theme system.** Open **Account → Theme** in the new interface to choose **System** (follows `prefers-color-scheme` and switches live with your device), **Light**, **Dark**, **Sepia**, **High contrast**, or **Midnight** (true-black for OLED screens). The choice applies instantly, belongs to your account rather than the whole server, and survives reloads, signing out and back in, and server restarts. Light and Dark hold across the whole SPA — library, book details, editor, Admin, dialogs, status messages, and reader chrome — with WCAG 2.2 AA contrast; High contrast goes further for low-vision reading. Thanks to @uschi1 and @auspex for pushing this to the top of the list ([#351](https://github.com/new-usemame/Calibre-Web-NextGen/issues/351), [#736](https://github.com/new-usemame/Calibre-Web-NextGen/issues/736)).
- **Admins can reset another user's password without leaving the new UI.** Eligible user cards now offer a confirmed, admin-only reset that generates the replacement on the server and emails it to the user's existing address; the browser never receives the password, non-admin/Guest/self targets are rejected, and a mail-queue failure leaves the old password usable. ([#745](https://github.com/new-usemame/Calibre-Web-NextGen/issues/745))
- **Readable books now have a one-click Read now action on their grid card.** It opens EPUB/KEPUB in the new reader and supported PDF, comic, text, and audio formats in their in-browser reader, while the main card still opens book details. The action is always visible on touch screens and fully named for keyboard and screen-reader users. ([#653](https://github.com/new-usemame/Calibre-Web-NextGen/issues/653))
- **Smart shelves can now use moving date windows such as “in the past 28 days.”** Publication Date and Date Added rules support both “In the past N days” and its inverse, so a shelf for the past four weeks or six months keeps itself current instead of freezing a date into the rule. Invalid, empty, negative, and excessively large windows are rejected safely. ([#467](https://github.com/new-usemame/Calibre-Web-NextGen/issues/467))
- **The new book page now shows Calibre custom columns such as Pages.** Every displayable custom field shown on the classic detail page is carried into the redesigned page with its correct type and formatting, while ignored fields and the configured read-status column stay private/unduplicated. Zero and “No” values are preserved instead of disappearing. ([#767](https://github.com/new-usemame/Calibre-Web-NextGen/issues/767))
- **Admins can edit the send-to-eReader email body from the new Account page.** The redesigned page already exposed the recipient and subject but omitted the classic global message-body template. Admin accounts now get the missing localized textarea; non-admin accounts cannot read or change the server-wide template. ([#834](https://github.com/new-usemame/Calibre-Web-NextGen/issues/834))
- **Basic Configuration now shows whether the active Hardcover token is present, accepted, and expiring.** A rejected token no longer requires log archaeology: the admin page distinguishes missing, valid, rejected/expired, and temporarily unverifiable states, and shows the expiry when the token provides one. ([#838](https://github.com/new-usemame/Calibre-Web-NextGen/issues/838))

### Changed

- **Upload is now a distinct Library action instead of another identical sidebar row.** Accounts allowed to add books get a clearly named, touch-sized Upload books button in the Library toolbar on desktop and mobile; direct `/upload` bookmarks still work. Admin also has one conventional home in the account menu instead of a duplicate sidebar link. ([#664](https://github.com/new-usemame/Calibre-Web-NextGen/issues/664), [#722](https://github.com/new-usemame/Calibre-Web-NextGen/issues/722))
- **Customize navigation no longer dominates the top of the sidebar.** The oversized glass capsule has become a quiet, touch-sized footer control beside the navigation it changes, while the existing keyboard/touch reorder flow, focus restoration, reset, and status announcements remain intact. ([#714](https://github.com/new-usemame/Calibre-Web-NextGen/issues/714))
- **The Library no longer shows two search boxes that do the same thing.** Simple search now lives in the top bar on desktop and its focused search row on mobile; the Library still keeps Advanced Search for richer filters, and the top-bar field stays synchronized with deep links and browser back/forward navigation. ([#723](https://github.com/new-usemame/Calibre-Web-NextGen/issues/723))
- **Books without a cover now show a clean Calibre-Web NextGen placeholder instead of the old logo card.** Coverless books used to display a generic dark logo image that looked out of place — especially on the new Light and Sepia themes. In the new interface they now get a tasteful typographic cover (the book's title and author on a card that matches your theme); the classic interface, OPDS, and Kobo get a refreshed NextGen placeholder image. Real covers are unchanged.

### Fixed

- **Expired reverse-proxy sessions now return you to the login page instead of a dead screen, and Sign out logs you out of your proxy too.** With Authelia/OIDC/oauth2-proxy in front of the app, leaving the new UI open until the login session expired showed a "Failed to fetch" error on the next action instead of bouncing you back to the login page. And Sign out only cleared the app's own session, so a reverse proxy that ends its login on a top-level `/logout` request never saw one — you could stay signed in at the proxy. Both are fixed: any expired-session response now returns you to the login page, and Sign out makes the real top-level `/logout` request the proxy can act on (the reverse-proxy sub-path is preserved). Thanks to @auspex for the report ([#824](https://github.com/new-usemame/Calibre-Web-NextGen/issues/824), [#674](https://github.com/new-usemame/Calibre-Web-NextGen/issues/674)).
- **A theme that failed to save no longer looks as though it succeeded.** If the server rejects the change, the picker, live preview, and local reload cache now all return to the account's saved theme instead of leaving an unsaved palette active.
- **Light mode now stays visually consistent in Admin, book-card actions, the cover picker, and the EPUB reader.** Native Admin dropdowns no longer fall back to square browser-default styling, controls layered over cover art use a guaranteed-contrast backing, and the reader's toolbar follows its Light/Sepia/Dark reading surface instead of always remaining dark. Addresses [#351](https://github.com/new-usemame/Calibre-Web-NextGen/issues/351).
- **Shuffling the new UI's Discover picks no longer makes the Library jump up and down.** The existing cards stay in place while a fresh random set loads, then update in one step; screen readers are also told when the shuffle starts and finishes. ([#850](https://github.com/new-usemame/Calibre-Web-NextGen/issues/850))
- **Uploading books in the new UI now uses the browser's native, keyboard-accessible file control.** Drag-and-drop and tap-to-choose share one reliable control, repeat uploads are blocked while one is pending, and queued/rejected results are announced to assistive technology. ([#654](https://github.com/new-usemame/Calibre-Web-NextGen/issues/654))
- **Accented titles and names now sort with their base letters in the library, search results, the new UI, and OPDS.** `È`/`É` entries no longer fall to the end or get stranded in separate letter buckets; composed and decomposed Unicode forms agree, Spanish `Ñ` remains a distinct letter after N, and German `ß` receives `ss` primary ordering — all without adding a native collation dependency. ([#521](https://github.com/new-usemame/Calibre-Web-NextGen/issues/521))
- **One pathological PDF download no longer freezes every other page for up to 90 seconds.** Calibre metadata exports now run in a bounded gevent-aware thread pool, so health checks and unrelated requests remain responsive while a slow export waits; excess exports immediately serve the original file instead of building a queue. Timeout and process-tree cleanup remain intact. ([#561](https://github.com/new-usemame/Calibre-Web-NextGen/issues/561))
- **Book covers show the whole cover again instead of being cropped.** In the new interface, covers whose artwork isn't a standard 2:3 shape had their edges cut off to fill the card. Covers now fit the whole image inside the card (letterboxed on a matching background), and the cover picker shows the complete artwork when you're choosing between editions — the grid layout and density are unchanged. ([#660](https://github.com/new-usemame/Calibre-Web-NextGen/issues/660))
- **Searching after editing a book now shows the corrected details.** After you changed a book's title or author in the new UI, searching could still turn up the old value. The library now refreshes its in-memory view when you save an edit, so search reflects your change right away. ([#744](https://github.com/new-usemame/Calibre-Web-NextGen/issues/744))
- **You can reach your entire library, not just the first screenful.** The new library grid loaded more books only as you scrolled, and if that automatic loading didn't kick in you were stranded on the first pages. There's now a keyboard-accessible **Load more** button that stays available whenever more books remain, so the whole library is reachable however you browse. ([#704](https://github.com/new-usemame/Calibre-Web-NextGen/issues/704))

## [v4.1.10] - 2026-07-11

### Added

- **You can delete a book from the new UI again.** The redesigned book page had no delete control, so removing a book meant switching to the classic interface. The book page now has a Delete button (shown only to accounts with the "Delete books" permission) that asks for confirmation, then removes the book and its files just like the classic view — after which you're taken back to your library with the book gone from the grid. Thanks to @Glalith121 for the report ([#803](https://github.com/new-usemame/Calibre-Web-NextGen/issues/803)).
- **The new UI's metadata-search dialog now has the per-provider on/off toggles.** You can turn individual metadata sources (like Hardcover) off and back on directly from the new editor, just like the classic view — the choice is saved to your account, so it's the same whichever interface you use. ([#677](https://github.com/new-usemame/Calibre-Web-NextGen/issues/677))
- **Book ratings can now be set with an inline five-star control in the new editor.** Click either half of a star for half-star precision, use the arrow keys to adjust in half-star steps, or clear the rating explicitly — no dropdown required. ([#779](https://github.com/new-usemame/Calibre-Web-NextGen/issues/779))
- **Authors, series, tags, publishers, and other browse pages now have a compact list view.** Use the grid/list toggle to switch from cards to full-width name-and-book-count rows; the choice is remembered in this browser, including on mobile. ([#697](https://github.com/new-usemame/Calibre-Web-NextGen/issues/697))
- **The new UI's book editor has a Publication date field again.** The redesigned editor shipped without the publication-date field the classic editor has, so the date could only be set from the classic UI. The editor now has a "Published" date input — prefilled from the book's current date, and clearable to reset it. This completes the #689 report alongside the metadata autocomplete that shipped in v4.1.9. ([#689](https://github.com/new-usemame/Calibre-Web-NextGen/issues/689))

### Fixed

- **The new UI's login page now shows your configured OIDC/SSO button label.** With OpenID Connect login set up, the classic login page showed your admin-set "Button label" (e.g. "Continue with Acme Identity"), but the new interface's login button showed the internal provider name ("generic") instead. The new UI now reads the same configured label the classic page does, so both surfaces show identical SSO button text. Thanks to @thelastblt for the report ([#807](https://github.com/new-usemame/Calibre-Web-NextGen/issues/807)).
- **Editing one book's metadata no longer floods the log with repeated "log file not found" warnings.** Saving a single metadata change could make the background cover/metadata enforcer run several times over for that one change — the first run did the work and deleted its to-do note, and every later run logged a `Log file '…' not found after 3 attempts` / `Skipping processing` warning, up to six times per save. The change detector now collapses the burst of filesystem events a single save produces into one enforcement pass (both the inotify and polling watchers share one debounce now), and the already-handled case is a single calm note instead of a stack of warnings. Thanks to @auspex for the report ([#802](https://github.com/new-usemame/Calibre-Web-NextGen/issues/802)).
- **Reading progress now carries over between the classic reader and the new UI's reader.** Turning pages in one reader and then opening the same book in the other could resume at the beginning or an old spot. Both readers now save your position to your account continuously (not just when you tap the bookmark button) and, on open, resume from the newest position the server has — so you can switch interfaces mid-book and pick up where you left off. Libraries upgraded from older versions are repaired automatically on startup, and your last-read position still restores offline. Thanks to @Glalith121 for the report ([#805](https://github.com/new-usemame/Calibre-Web-NextGen/issues/805)).
- **"Run Hardcover Auto-Fetch" now works instead of failing immediately.** Triggering the Hardcover ID auto-fetch from settings could stop right after "Found N books…" with an internal "owning session has been closed" error, because the background job set up its database connection on the wrong thread. The job now opens its connection on the thread that actually runs it, so it works through your whole library — matching books to Hardcover and queuing uncertain matches for review — without crashing. ([#821](https://github.com/new-usemame/Calibre-Web-NextGen/issues/821))
- **Automatic metadata fetching during ingest no longer crashes when Hardcover is configured.** When a book was imported through the ingest folder with automatic metadata fetching on and a Hardcover token set, the import could fail with an internal error because the ingest process read its configuration from a partial, hand-maintained list of settings — so a newer setting (here, the Hardcover token) was simply missing. The ingest process now loads the full configuration the same way the rest of the app does, closing that whole class of "missing setting" crash. ([#819](https://github.com/new-usemame/Calibre-Web-NextGen/issues/819))
- **Two people on the same server can now share one Hardcover token.** Saving a Hardcover token that another account already used could fail with an internal server error, because each token had to be unique to a single user. Sharing one token across accounts is now allowed, and existing libraries are migrated automatically on upgrade.
- **The library's default newest-first order now has regression coverage across the API and new UI.** The default uses Calibre's added/modified timestamp (not publication date), and fresh catalog/filter mounts replace stale accumulated pages before rendering. ([#753](https://github.com/new-usemame/Calibre-Web-NextGen/issues/753))
- **Four remaining Russian interface strings are now complete in the new UI.** Suggestions, library refresh, highlight removal, and returning to the new interface no longer appear untranslated or use a fuzzy mistranslation. ([#656](https://github.com/new-usemame/Calibre-Web-NextGen/issues/656))
- **KOReader sync no longer loses the furthest reading position when another device is behind.** A later push from a different device on an earlier page could overwrite the server's further position, and device-clock differences could then classify a real forward sync as backwards. The server now keeps the highest known percentage across devices and file digests, while still accepting deliberate rewinds from the same device; marking a finished book unread also clears its KOReader server position so it can be restarted. The bundled KOReader plugin uses percentage—not clock order—to decide whether a remote position is ahead. Thanks to @Glalith121 and @mueslimak3r for the detailed cross-device reports. ([#633](https://github.com/new-usemame/Calibre-Web-NextGen/issues/633))
- **The new UI's send-to-e-reader dialog now shows your saved e-reader address instead of an empty recipient field.** The recipient box was blank with only a "blank = your e-reader email" hint, so it looked like the address you'd saved in your account had been lost — even though sending still worked. The field is now prefilled with your saved address; type a different one to override it for that send, or clear it to fall back to the saved address. ([#715](https://github.com/new-usemame/Calibre-Web-NextGen/issues/715))
- **Reporting an issue from the new UI's Help menu now opens the bug-report form instead of a blank issue.** The "Report Issue on GitHub" link pointed at the blank-issue URL, so reporters landed on an empty textarea rather than the Bug report / Feature request templates defined in the repo. It now opens the issue-template chooser. Thanks to @auspex for the report ([#799](https://github.com/new-usemame/Calibre-Web-NextGen/issues/799)).
- **The edit pencil on a book card can now be opened in a new tab.** In the new UI, the hover edit pencil on a book card was a button rather than a real link, so ⌘/ctrl-click (or middle-click) didn't open the editor in a new tab the way real links do — there was no `href` for the browser to open. The pencil is now a true link: a plain click still opens the editor in place (no full page reload), and a modified click opens it in a new tab. Thanks to @chloeroform for the report ([#798](https://github.com/new-usemame/Calibre-Web-NextGen/issues/798)).
- **Hardcover metadata is fetched again when a book is auto-ingested.** After the v4.1.9 change that centralised how the Hardcover token is read, the automatic fetch that runs on ingest aborted with an internal error and skipped Hardcover — even with a `HARDCOVER_TOKEN` set — while manual "Fetch Metadata" kept working. The token is now read safely in the background ingest process, so a `HARDCOVER_TOKEN` (or `HARDCOVER_TOKEN_FILE`) in the environment is applied during ingest again. Thanks to @ghub3297 and @Glalith121 for the reports ([#819](https://github.com/new-usemame/Calibre-Web-NextGen/issues/819)).
- **Saving a cover for a PDF-only or other non-EPUB/AZW3 book no longer ends with a false enforcement error.** The metadata enforcer now preserves the successful cover save, refreshes the format-independent `metadata.opf` backup, and logs an informational note that only in-file embedding was skipped for the unsupported format (#797).
- **Author-sort mismatch warnings now name the affected book and link straight to where you fix it.** The warning previously omitted the book title/ID and pointed at an author-admin screen that doesn't exist, so there was no clear way to act on it. It now names the book and gives the direct edit link (`/admin/book/<id>`): opening that page and re-saving the book's Authors field regenerates its author sort and clears the warning (or you can correct the book in Calibre). Thanks to @auspex for the report (#801).
- **The classic book page's read checkbox now matches the book's actual state.** Unread books previously showed a checked box beside the “Mark As Read” action, while read books showed an empty box. The checkbox is now empty for unread and checked for read; its tooltip continues to describe what clicking will do (#771).
- **OPDS readers now have a dedicated “Currently Reading” feed.** The OPDS root previously offered only Read and Unread, forcing in-progress books into the broad not-finished group. Signed-in users can now open a feed containing exactly books in the canonical in-progress state, with the same visibility and selected-shelf restrictions as the rest of their OPDS catalog (#672).

## [v4.1.9] - 2026-07-11

### Added

- **The new UI now has a Refresh library button, so a manual re-scan is one click away again.** The redesigned library page shipped without any equivalent of the classic header's "Refresh Library" action, so after dropping new files into the ingest folder there was no way to trigger a scan from the new UI — the books just didn't appear until the next automatic sweep. The library toolbar now has a refresh button that starts the background scan, shows a status line while it runs, and refreshes the grid so newly-added books show up. Thanks to the reporters (#780, #665). ([#780](https://github.com/new-usemame/Calibre-Web-NextGen/issues/780), [#665](https://github.com/new-usemame/Calibre-Web-NextGen/issues/665))
- **The new UI's book editor suggests existing tags, authors, series, publishers, and languages as you type again.** When you edit a book's metadata in the redesigned interface, each of these fields now offers a dropdown of values already in your library, so a typo no longer quietly creates a near-duplicate tag (`sci-fi` vs `scifi`) or series. Pick from the list, or keep typing to enter a brand-new value — the classic editor's autocomplete is back. Thanks to @magdalar for the report. ([#741](https://github.com/new-usemame/Calibre-Web-NextGen/issues/741), [#778](https://github.com/new-usemame/Calibre-Web-NextGen/issues/778), [#689](https://github.com/new-usemame/Calibre-Web-NextGen/issues/689))

### Fixed

- **The startup log no longer prints a scary "desktop integration failed" warning.** On first container start, Calibre's installer tried to register desktop menus and MIME types — pointless in a headless server image — and printed a WARNING with a traceback that made healthy startups look broken. The standard directories the step expects now exist, so it completes silently. Thanks to @darkmatterpelican for the report ([#769](https://github.com/new-usemame/Calibre-Web-NextGen/issues/769)).
- **The `HARDCOVER_TOKEN` environment variable now works everywhere.** Setting the Hardcover API token via the environment used to be honored by some features but ignored by others — most visibly, the Fetch Metadata panel told you to "set a Hardcover API key" even though your env token worked, and the admin page gave no hint a token was active. All features now resolve the token the same way, the admin page shows a note when an environment token is in use, and you can keep the secret out of your compose file entirely with the new `HARDCOVER_TOKEN_FILE` (docker-secrets style). Thanks to @KucharczykL for the report ([#743](https://github.com/new-usemame/Calibre-Web-NextGen/issues/743)).
- **OPDS feeds now show which letter or item you drilled into.** Following up on the per-feed titles added in v4.1.8: an alphabetical sub-list now shows its letter ("Alphabetical Books (U)", "Authors (V)"), and opening a specific author, category, series, publisher, rating, file format or language names it in the feed title ("Categories: Fantasy", "Ratings: 4.5 Stars", "Languages: German"). The author/category/series letter lists — which still showed only the bare server name — are fixed too. Thanks to @chloeroform for the suggestion ([#758](https://github.com/new-usemame/Calibre-Web-NextGen/pull/758)).
- **The Admin page's configuration buttons now open in the same tab.** In the new UI, everything under "More server configuration" (Basic configuration, UI settings, Logs, Scheduled tasks, …) opened a new browser tab, piling up windows and making it look like the app had forgotten you switched to the new UI. These are in-app pages and now navigate normally. Thanks to @auspex for the report ([#738](https://github.com/new-usemame/Calibre-Web-NextGen/issues/738)).
- **Choosing the new UI now sticks.** Once you switch to the redesigned interface, the choice is remembered on that browser — opening the library, following a bookmark, or opening the page in a new tab lands you back in the new UI instead of silently dropping you into the classic view and showing the "Try the new UI" banner again. Switch back to classic (from the new UI's account menu) and that choice sticks too. The preference is per-browser, so other devices and other people on the server are unaffected. Thanks to @auspex for the report ([#739](https://github.com/new-usemame/Calibre-Web-NextGen/issues/739)).
- **New UI reader: highlights can now be removed (and recolored).** In the redesigned in-browser EPUB reader you could create a colored highlight by selecting text, but there was no way to delete one — tapping an existing highlight did nothing, so unwanted highlights piled up with no way to clear them. Tapping a highlight now opens a small menu: pick a different swatch to recolor it, or choose "Remove highlight" to delete it. Thanks to @hayvan96 for the report (#782).
- **New UI: opening a shelf no longer shows a blank screen.** On v4.1.8, clicking any shelf — a manual shelf or a smart (magic) shelf — in the new UI left the page blank, and refreshing the browser did not recover it. The main book list, authors, series and other pages were unaffected. Rolling back to v4.1.7 was the only workaround. This is fixed; shelves open and list their books again. Thanks to @mrfearless and @Gauva1n for the reports (#784).
- **Half-star ratings no longer draw a tiny star floating inside the outline.** In the new UI, a book with a half-star rating (3.5, 4.5, …) showed the fractional star as a shrunken miniature star sitting inside the empty outline on the book page. The partial star now fills cleanly from the left edge. Thanks to @KucharczykL for the report ([#776](https://github.com/new-usemame/Calibre-Web-NextGen/issues/776)).
- The new UI could keep showing outdated interface translations after you upgraded — for example the French read button reverting to English "Read now" and the "mark as read" toggle showing the wrong wording, even though the fix had already shipped. The interface-text file the new UI loads now refreshes whenever it changes, so an upgrade always shows the current translations (a hard browser refresh clears any that were already cached). ([#615](https://github.com/new-usemame/Calibre-Web-NextGen/issues/615))

### Changed

- The new UI now uses the readable System font by default for both headings and body text, instead of the bookish serif some readers found hard to read. If you prefer the old look, "Bookish Serif" is still one click away under Account → UI display/body font (it's now offered for headings too). ([#641](https://github.com/new-usemame/Calibre-Web-NextGen/issues/641))
- **German interface: 19 strings that showed in English now appear in German.** The OPDS catalog descriptions (for example "Books sorted by series" and "Popular publications from this catalog based on rating") and the duplicate-scan progress messages were untranslated, so German users saw English there while the rest of the UI was translated. Filled in from pending German translations contributed upstream. Thanks to @djalexz85 and @fucx (Calibre-Web-Automated) and @ManuelDrescher (calibre-web).
- **Ukrainian interface: 141 more strings now appear in Ukrainian.** Error messages, the metadata review queue, the cover/thumbnail cache tools and other panels that previously showed English for Ukrainian users are now translated. Filled in from pending Ukrainian translations contributed upstream. Thanks to @Demelja (Calibre-Web-Automated).

## [v4.1.8] - 2026-07-10

### Added
- **Book pages now show when you started reading and when your progress last
  synced.** If you read with Kobo or KOReader, the book page now shows both
  dates so you can see how long a book has been in progress and whether its
  reading position is current. Thanks to @Kyraminol for the contribution (#763).
- **The table view can now show a Tags column.** In the redesigned interface's
  table view, each book's tags now appear as their own column, next to Series —
  handy when you're skimming or editing metadata and want to see genres and
  subjects at a glance. Use the "Columns" button to hide it if you'd rather not.
  Thanks to @mrdynamo and the original reporter (#725).

### Fixed
- **Russian interface translation updated** with another round of corrections.
  Thanks to @standhaftsohnsergius (#740).
- **Downloads failed with a server error for apps and scripts that don't send a
  browser identifier.** Some OPDS readers, download managers, and command-line
  tools (`curl`, scripts) omit the User-Agent header. Those requests hit a
  500 error instead of the book — the download and OPDS-download endpoints
  assumed the header was always present. They now handle its absence and serve
  the file normally. Thanks to @AshayK003, who reported and fixed the same crash
  upstream (janeczku/calibre-web#3668).
- **The "duplicates found" notice no longer nags about books you've archived.**
  If you archived one book of a duplicate pair, the duplicates page correctly
  showed nothing — but the sidebar badge and the pop-up notice kept counting it,
  so clicking through led to an empty page and the notice came back on every
  refresh. The count now respects the same archived and hidden books the
  duplicates page does, so the badge and the page agree. Reported by @auspex (#737).
- **OPDS feeds now each show their own name instead of all reading as your
  library's name.** In an OPDS reader, "Read Books," "Unread Books," each shelf,
  the author and series lists, and search results all appeared with the same
  title — your instance name — so the feed list was a wall of identical entries.
  Every feed now shows "Instance - Feed Name" (a shelf shows its own name, a
  search shows the query), so readers that list feeds by title can tell them
  apart. Thanks to @chloeroform for the report (#750).
- **Parts of the new interface stayed in English even when your language was
  fully translated.** Menu items like "Table view" and "Smart shelves," and whole
  screens such as the admin settings, cover picker, advanced search, and the book
  editor, showed English in the redesigned interface while the classic view
  translated them correctly. Those strings were never being collected for
  translation, so no locale could pick them up. They are now, so they translate
  into your language as each locale's translation is filled in. Thanks to
  @standhaftsohnsergius for the detailed report (#719).
- **Author names with a comma (like "William H. Keith, Jr.") now show the comma,
  not a pipe.** In the redesigned interface, an author whose name contains a
  comma appeared under book titles as "William H. Keith| Jr." — a raw `|` where
  the comma should be. Calibre stores those commas internally as a pipe, and the
  new interface was showing the stored form instead of the display form. Book
  cards on the Library and author pages, and the book detail page, now render the
  comma correctly. Reported on Discord by neontapir (#730).
- **Automatic Hardcover matching finds the right book more often.** When
  auto-fetching Hardcover metadata, the matcher only scored the first 10 of the
  up-to-50 results the search returns, so a correct edition ranked lower down
  (Hardcover puts author-in-title hits first) could be thrown away before it was
  ever considered. It now scores the whole result set, and the manual-review
  screen's "Top N" heading matches the candidates it actually shows. Thanks to
  @Schmavery for the fix (#729).

### Changed
- **Book lists load as you scroll instead of behind a "Load more" button.** The
  Library grid, Table view, shelves, smart shelves, and advanced-search results
  now fetch and append the next page automatically as you near the bottom, so
  browsing a large library is one continuous scroll. Thanks to @kurtlieber for
  the contribution (#735).
- **Reordering your sidebar sections now feels smooth and physical.** In the
  Customize panel (the left rail's **Customize** control), dragging a section used
  to snap the other rows around with no sense of motion and could jitter or stick
  at row edges. Now the row you grab lifts and tracks your pointer while the
  others glide aside to open a gap, then it settles into its slot when you release
  — the same on mouse, touch, and pen. Keyboard reordering (focus a section's
  drag handle, then use the arrow keys) and hiding/restoring sections animate
  through the same motion, and everything falls back to instant when your system
  is set to reduce motion.

## [v4.1.7] - 2026-07-08

### Added
- **Book pages now show star ratings and more from the same author.** In the
  redesigned interface, a book's page now displays its star rating (matching the
  classic view), and — below the details — a "More by this author" row of other
  books by that author, so a book page is a place to keep browsing instead of a
  dead end. Books with no cover art or description no longer leave the page
  looking half-empty.

### Fixed
- **Admins can find the Admin page in the new interface again.** In the
  redesigned UI the Admin/Settings entry lived only in the left sidebar rail, so
  admins who looked in the account (avatar) menu — the usual home for
  "Settings/Admin" — saw only *My account*, *Back to the classic view* and *Sign
  out*, and some switched back to the classic interface because they couldn't
  find admin. The account menu now shows an **Admin** link (for admin accounts
  only) that opens the in-app admin page. Reported through the in-app feedback
  form (#659).
- **The bulk-edit toolbar no longer shows a raw code placeholder.** In the new
  interface, selecting several books and choosing merge or bulk-apply showed
  literal text like "Merge %(n)s books…" and "Apply to %(n)s books" instead of
  the actual count. Both now read correctly (e.g. "Merge 3 books…"). The same
  underlying issue was corrected on the book page's tag controls.
- **Downloading a book on an iPhone no longer strands you.** In the new
  interface, tapping a format to download it used to navigate Safari away from
  the app to a page it couldn't show — leaving iPhone users stuck until they
  force-restarted the app to get back. Downloads now open in a separate tab, so
  the app stays put and you land right back where you were. Reported by
  @Arjan61 (#716). Also applies to the download buttons on the edit-book screen
  and the annotation exports.
- **Russian translation corrected in the new interface.** The font-setting
  labels in the redesigned UI were untranslated, and a few strings showed the
  wrong text (the "System Sans-Serif" font option read «Статистика системы»).
  Russian now reads correctly throughout those settings. Contributed by
  @standhaftsohnsergius (#718).
- **Auto-adding metadata during import no longer skips the cover on some setups.**
  On libraries that store book files separately from `metadata.db` (the "split
  library" option), fetching metadata during ingest failed to save the downloaded
  cover and logged an internal error. Covers now apply correctly during import.
  Reported by @maraken (#709).
- **Marking a book "unread" now fully resets it.** After opening a book "just to
  test it", marking it unread cleared the reading percentage but the book could
  stay flagged as *Currently reading*. Unread now clears that state too, so the
  book reads as untouched everywhere. Reported by @uschi1 (#683).
- **Converting from formats that need a Calibre plugin works again.** Converting
  e.g. KFX→EPUB failed with "No plugin to handle input format" even with the
  plugin installed, because the converter wasn't looking in your Calibre plugins
  folder. It now does. Reported by @jhazan-jpg (#724).
- **Changing a book's cover now updates the cover inside the file.** Picking a new
  cover updated it in the library but downloads (and the "Currently embedded"
  preview) kept the old image. The new cover is now embedded into the book file.
  Reported by @GustavPersson (#707).
- **Removing a duplicate now tells your Kobo to drop the old copy.** When the
  duplicate-scanner replaced an older copy of a book with a newer one, the server
  never told a synced Kobo that the old copy was gone, so it could linger as a
  duplicate. The server now sends the removal to the device on its next sync.
  (Some Kobo devices may still keep a removed sideloaded book until it's archived
  on the device — we're improving that in a follow-up.) Reported by
  @Chronosmage-alt (#708).
- **Uploading a new format to a book no longer creates a duplicate on very long
  filenames.** An over-long uploaded filename could be imported as a separate book
  instead of being added as a format to the existing one. Reported by @jrhedman
  (#690).

## [v4.1.6] - 2026-07-07

### Added
- **Pick the right Hardcover edition when fetching metadata (new interface).**
  On a Hardcover search result you can now click **Editions** to drill into that
  book's individual editions (paperback, e-book, translations…) and apply the one
  you want — so the correct edition ISBN and Hardcover edition id land on your
  book, which is what Hardcover reading-progress sync needs to match the right
  copy. Every result also gets a **⋯ (View all details)** button that opens the
  full record — complete description, every tag, and each identifier on its own
  line — as a popup on desktop or a bottom sheet on mobile, so nothing is hidden
  behind the truncated preview. Requested on Discord (mgrimace, Wasabi).
- **A "What's New" page, so you can see what changed without reading a
  changelog.** The Help menu (the "?" in the top bar) now has a What's New entry
  that opens a plain-English log of recent features and fixes — newest first,
  grouped by release, each with a "Try it" link straight to the thing it
  describes. A small dot on the Help menu points it out once after an update and
  clears the moment you open it.
- **Customize your sidebar from the new interface.** A **Customize** capsule at
  the top of the left rail turns the sidebar into an editable list: drag sections
  into the order you want (for example, move **Shelves** to the top so you don't
  have to scroll) and tap the ✕ to hide the ones you don't use. Reordering works
  with the mouse, on touch, and with the keyboard, and your layout is saved to
  your account. Earlier (v4.1.4) the new UI started respecting the visibility
  settings from the classic interface; now you set both visibility and order
  without leaving the new UI. Requested by @Glennza1962 and @alva-seal (#585).

- **Choose the interface font in the new UI.** Account settings now has **UI
  body font** and **UI display font** pickers — pick System Sans-Serif, a
  bookish serif, or monospace instead of the defaults. Each option previews in
  its own font, the choice is saved to your account so it follows you across
  devices and browsers, and "Default" always returns to the theme font.
  Contributed by @kurtlieber (#701).

### Changed
- **New browser-tab icon that matches the app.** The favicon is now the amber
  book mark from the refreshed interface, on the app's dark background — so the
  tab, bookmark, and home-screen icon read as Calibre-Web NextGen instead of the
  inherited upstream icon.

### Fixed
- **Removed the stray number next to "User administration" in the new
  interface.** The admin page showed a bare, unlabeled count (e.g. "1") beside
  the title that read as a glitch rather than information. It's gone; the user
  count is already clear from the list itself. Reported by @chloeroform (#669),
  patch by @chloeroform.
- **KOReader reading position now syncs between two devices even after a book
  is re-uploaded or edited.** If one reader was ahead (say 80%) and the other
  behind (67%), the second device could refuse to jump forward — a manual pull
  just said "already synced". This happened when the two devices held slightly
  different files for the same book (a re-download after a metadata edit, a
  sideloaded copy, or a format the server didn't embed metadata into), so the
  server couldn't tell they were the same book and kept each device's position
  separate. The server now registers the fingerprint of every file it hands out
  (not only metadata-embedded downloads) and unifies a book's reading position
  across all of a book's known files, so the furthest position wins on every
  device. Reported by @Glalith121 (#633).
- **Your profile picture now shows in the new interface.** If you set a profile
  picture in the classic account settings, the new interface didn't use it — the
  account button in the top bar and the account page both showed a generic
  silhouette. Both now display your picture, and fall back to the silhouette only
  when you haven't set one. Reported by @chloeroform (#668).
- **Marking a book "unread" now clears its reading progress.** If you opened a
  book just to peek at it, it could stick at something like "0.6% read" with no
  way to reset it — the read/unread switch flipped the status but left the
  percentage behind. Marking a book unread now also resets its progress to zero
  (and clears where the in-browser reader would resume), so an unread book reads
  as untouched everywhere. Marking a book read is unchanged. Reported by
  @uschi1 (#683).
- **The new interface now hides the smart shelves you turned off.** If you
  unticked some entries under "Magic Shelves Visibility" in your account
  settings, the new UI sidebar still listed every smart shelf — the setting only
  worked in the classic view. The sidebar now honours it, so hidden smart
  shelves stay hidden in both interfaces. Reported by @chloeroform (#667).
- **Fixed a startup crash-loop on servers that had synced annotations to
  Hardcover.** If your library had ever synced highlights to Hardcover, an
  upgrade could get stuck restarting over and over, never finishing boot. A
  one-time database migration was refusing to run because it double-counted
  sync records the app had written during normal use. The migration now checks
  the right thing and completes, so the server starts normally again — no data
  is lost and no manual steps are needed. Reported by @PulsarFTW (#684).
- **The "Currently reading" badge now shows on the new-UI book page.** A book
  you're partway through on KOReader/Kobo showed the "Currently reading" marker
  on the classic book page but nothing on the new UI. The new-UI book page now
  displays the same marker — with the synced percentage when it's known — while
  unread and finished books still don't show it. Reported by @iroQuai (#634).
- **Fetch Metadata no longer shows the same cover for every volume of a
  series.** Searching for one volume of a series could return results where
  Vol.1, Vol.2, and Vol.3 all carried an identical cover — and applying
  metadata then saved that wrong cover onto the book. The cover-upgrade step
  now refuses to swap in artwork whose volume number disagrees with the
  book's title, and Kobo search results keep their ISBN so the exact-edition
  cover sources can be used in the first place. Reported by @boegill (#638).
- **Your shelves are listed under the SHELVES heading in the sidebar again.** In
  the new UI the sidebar showed a SHELVES heading with Tasks and About directly
  beneath it, while your actual shelves were pushed to the very bottom of the
  menu, off the end of the drawer. Shelves now appear right under the SHELVES
  heading, with Tasks and About moved to the bottom where they belong.
- **The "Contribute here!" link on the translation banner works again.** When
  your language is only partly translated, the banner offering to help now points
  at the wiki page that exists instead of a renamed one that returned a "page not
  found".

## [v4.1.5] - 2026-07-03

### Fixed
- **"Currently Reading" now shows the right books for libraries that use a
  Calibre "Read" column.** If your admin settings link read status to a
  custom Calibre column, the Currently Reading smart shelf listed every book
  you'd marked read and never the book you were actually partway through —
  and the "reading now" badge on a book's page never appeared, even with
  KOReader progress synced. In-progress state (which comes from KOReader and
  Kobo sync) is now read from the sync tracker regardless of the configured
  column, and finished books stay out of the shelf. "Yet to Read" also now
  counts books you've never touched, instead of only books explicitly marked
  unread. Reported by @alva-seal, seconded by @iroQuai.
- **KOReader sync now works when your reader matches books by filename.**
  KOReader's sync plugin (and apps like Crossink) can identify a book by a
  hash of its filename instead of its file contents. The server only ever
  knew the content hash, so filename-mode devices always got "no book found"
  and progress never linked up. The server now registers a filename digest
  for every book — on download and, for your existing library, automatically
  at startup. This also gives devices holding older copies of a book (from
  before an update, or side-loaded) a way back into sync without re-sending
  every file: switch the KOReader sync plugin's document-matching method to
  "filename". Reported by @natabat, seconded by @Metamatam; also relevant to
  reports from @uschi1 and @Glalith121.
- **A single problem PDF can no longer hang the whole server on download.**
  Downloading certain PDFs (UI or OPDS) triggered a metadata-embedding step
  that could hang inside Calibre's PDF writer, pinning a CPU core, eating
  memory, and leaving the request stuck until a 504. The embed step is now
  bounded (90 seconds by default, tunable with `CWA_EMBED_TIMEOUT`), the hung
  Calibre process tree is cleaned up, and the download falls back to serving
  the original file from your library — you get your book instead of a dead
  server. Send-to-eReader and Kepub conversion degrade the same way instead
  of failing. Reported by @darkmatterpelican.
- **The library's view-settings (gear) menu no longer opens offscreen on
  phones.** On narrow screens the toolbar wraps, and when the gear ended up on
  the left side its menu opened toward the left and slid off the edge of the
  screen. The menu now drops below the toolbar and stays fully visible at any
  width. Reported by @iroQuai.

## [v4.1.4] - 2026-07-02

### Added
- **Quick-edit shortcuts are back in the new UI.** Two things the old interface
  had returned: hovering a book in your library or search results now shows a
  small pencil that drops you straight into that book's edit page — no need to
  open the book first. And on a book's page you can now add or remove individual
  tags right there (each tag has an × to remove it, plus an "Add tag" box) rather
  than opening the full editor and hand-editing a long comma-separated list. Both
  only appear if you have edit permission. Larger batch-editing improvements are
  still on the way. Reported by @magdalar.
- **The new UI's sidebar now respects which sections you've turned off.** Just
  like the classic UI, if an admin (or a per-user setting) has hidden sections
  such as Hot, Top Rated, Discover, Categories, Series, Authors, Publishers,
  Languages, Ratings, Formats, Archived, Favorites, Table view, or Duplicates,
  those entries no longer appear in the new-UI sidebar — it follows your
  configured Visibility settings instead of always showing everything. Nothing
  changes if you never hid anything. Reordering sidebar entries is still on the
  list for a later update. Requested by @Glennza1962.

### Fixed
- **The new UI can now sort a series by its reading order, and shows each book's
  position.** Opening a series in the new UI listed its books newest-first with
  no way to order them 1, 2, 3, and the series position never appeared on the
  covers unless you'd baked it into the titles. A series now opens in ascending
  series order by default, the sort menu gains "Series order" (and its reverse)
  while you're inside a series, and every cover shows its number. Reported by
  @magdalar.
- **Admin config links now work behind a reverse proxy on a sub-path.** In the
  new UI, the "More server configuration" cards on the Admin page (Basic
  configuration, Database & library path, Scheduled tasks, Logs, and the rest)
  pointed at the domain root instead of inside your mount, so on a setup served
  at something like `https://host/cwa/` they broke out of the app and landed on
  a 404. They now stay inside the sub-path like the rest of the interface.
  Installs mounted at the domain root are unaffected. Reported by @chloeroform.
- **Opening a "More server configuration" page no longer throws you out of the
  new UI.** Those cards on the Admin page link to the deep, classic
  configuration screens (database path, scheduled tasks, logs, and the like).
  Clicking one used to replace the whole new interface with the old page, so it
  felt like the app had reverted to the old UI. They now open in a new browser
  tab, so the new UI stays exactly where it was and you can close the tab to
  come back. The full native rebuild of those config screens is still on the
  roadmap. Reported by @Glennza1962.
- **The new UI now shows your site's name.** If you set a custom title under
  Admin → Basic Configuration, the new UI ignored it — the top bar, the login
  screen, and the browser tab always said "Calibre-Web NextGen". All three now
  follow your configured title; installs that never changed the title look
  exactly the same as before. Reported by @Glennza1962, confirmed by @iroQuai.
- **French (and 16 other languages) no longer offer "mark as unread" on a book
  you haven't read.** The new UI's read toggle said "Marquer comme non lu"
  (mark as unread) on unread books because the translation for "Mark as read"
  carried the opposite meaning — the same copy-paste slip existed in Arabic,
  Czech, Greek, Spanish, Finnish, Galician, Indonesian, Portuguese, Slovak,
  Slovenian, Swedish, Turkish, Ukrainian, Vietnamese, and both Chinese
  variants. All 17 are fixed. The classic detail page's big read button also
  said "Lu" (has been read) in French where it meant "open the reader" — it
  now says "Lire", and the status badge keeps "Lu" where that's correct.
  Reported by @hayvan96.
- **You can log out again on mobile in the classic view.** With the caliBlur
  theme on a phone, tapping your username in the menu did nothing — an
  invisible upload control was swallowing the tap, so the account submenu
  with Logout never opened, and the drawer's profile area rendered squashed
  with overlapping text. The profile block now sits in its own space again
  and tapping your name reliably opens the menu. Reported by @iroQuai.
- **Switching shelves no longer mixes both shelves' books.** In the new UI,
  going from one shelf straight to another kept the first shelf's books on
  screen and drew the next shelf's books after them — and removing one of the
  leftover books actually removed it from the shelf you were now on. Each
  shelf (and smart shelf) now shows only its own books, and the page counter
  resets when you switch. Reported by @mstewart14.
- **Table view covers are no longer squished.** In the new UI's Table view,
  cover thumbnails rendered as narrow 32px slivers that cropped the sides off
  the artwork. They now display at a proper book-cover shape (48×72), and on
  desktop a title made of one long unbreakable string (common for auto-ingested
  filenames) wraps inside its cell instead of forcing the whole table to scroll
  sideways. Reported by @blahblah57.
- **The library now keeps your scroll position when you scroll the first page
  and go Back from a book.** The scroll-restore added in v4.1.1 worked once you'd
  loaded more pages, but if you only scrolled the first screen of books, opened
  one, and came back, the list jumped to the top. Reported by @KucharczykL.
- **App passwords now work with the KOReader plugin.** KOReader sync only
  accepted your main Calibre-Web password, so OAuth- or LDAP-only accounts (which
  have no local password) got "Invalid password" and a 401. KOReader progress and
  annotation sync now accept per-user app passwords, the same as OPDS already
  does. Reported by @alva-seal.

## [v4.1.3] - 2026-07-01

Corrective release: if you're on v4.1.1 or v4.1.2, update — those versions show
a stuck popup over the classic view.

### Fixed
- **The classic view no longer shows a feedback popup you can't close.** In
  v4.1.1 and v4.1.2, the optional "what made you switch back?" prompt appeared
  on every classic page — not just after switching from the new UI — and none of
  its buttons could dismiss it (on phones it didn't even fit the screen). It now
  stays hidden unless you've just switched back from the new interface, every
  button closes it, and it fits and scrolls on small screens. Reported by
  @iroQuai (#576).

## [v4.1.2] - 2026-07-01

This release carries exactly the same fixes as v4.1.1, re-published under a new
version number so the in-app "update available" prompt reaches everyone. If you
updated to v4.1.1 in the short window right after it first went out, you may have
landed on an earlier build of it; moving to v4.1.2 guarantees you're on the
corrected version. Nothing else changed — the full list of what's fixed is in the
v4.1.1 notes below.

## [v4.1.1] - 2026-07-01

### Added
- **The new-UI edit page can now edit identifiers, and you choose which fetched
  values to apply.** Editing a book in the new interface now has an Identifiers
  table — add, change or remove ISBN, ASIN/Amazon, Google, DOI and the rest — and
  when you fetch metadata from the web, each result has a "Choose fields" checklist
  so you apply just the title, cover, description, identifiers (or whatever you
  pick) instead of overwriting everything. Reported by @uschi1 (#580).
- **Switching back to the classic view now asks (optionally) what made you
  switch.** The new interface's user menu has a "Back to the classic view" item;
  when you use it, the classic page shows a short, two-step prompt — pick what
  didn't work and add a note if you like. It's completely optional and anonymous:
  no account, name, IP address, version or device info is sent or stored (it's
  sent over HTTPS and saved as just your feedback, like unmarked mail). It only
  appears right after you switch back, and won't nag you again.

### Fixed
- **The new UI's book page now shows your KOReader/Kobo reading progress.** If
  you sync progress from KOReader or a Kobo, the book page again shows "KOReader
  progress: X%" (it was only on the classic page before — the synced progress was
  never lost). Reported by @alva-seal (#587).
- **Dutch: the new UI's book buttons read correctly.** The button that opens the
  reader said "Gelezen" ("has been read") instead of a "read now" verb, and the
  already-read marker showed the English word "Read". The reader button now says
  "Nu lezen" and the marker shows "Gelezen ✓". (Under the hood the reader action
  and the read-status label are now separate strings, so this collision can't
  recur in other languages either.) Reported in #577.
- **Book identifiers are clickable links again in the new UI.** On a book's page,
  identifiers like Goodreads, StoryGraph, Hardcover, Amazon and ISBN now link out
  to the book on that site (as they did in the classic UI) instead of showing as
  plain text. Reported by @alva-seal (#582).
- **The new UI now keeps your place in the library when you go back from a book.**
  Scrolling down, opening a book, then pressing Back used to jump you to the top
  of the library (losing loaded pages) — annoying when opening several books in a
  row. It now restores your scroll position and the books you'd already loaded.
  Reported in #578.
- **The mobile menu drawer in the new UI is now solid and scrolls properly.** On
  phones, opening the navigation menu showed a see-through panel that couldn't be
  scrolled — trying to scroll it moved the page behind instead, so lower items
  (like Magic Shelves) were unreachable. The drawer now has a solid background and
  scrolls on its own. Reported in #576.
- **The new UI now shows the Calibre-Web favicon in the browser tab.** The
  redesigned interface had a blank tab icon; it now uses the same favicon as the
  classic UI (and it works behind a reverse-proxy subpath too). Reported in #574.
- **The new UI now works behind a reverse proxy with a path prefix.** If you
  serve Calibre-Web NextGen under a subpath (e.g. `https://host/cwa/` via nginx,
  Traefik or similar), the new interface showed a blank white page because its
  scripts, styles, API calls, covers and downloads were requested without the
  prefix and 404'd. Everything now honours the mount prefix automatically, so the
  new UI loads and works the same behind a subpath as at the domain root. Reported
  by @chloeroform (#571).
- **The read/unread checkmark shows again in the new UI when read status is
  linked to a Calibre column.** If you set Admin → View Configuration → "Link
  Read/Unread Status to Calibre Column" to a custom column, the new interface
  showed every book as unread (no checkmark) and the read/unread filters returned
  everything. The new UI now reads that column, so finished books get their badge
  and the Read/Unread/Discover filters work again. The built-in read status is
  unchanged. Reported by @uschi1 (#579).

## [v4.1.0] - 2026-06-30

### Changed
- **The new interface is now offered to everyone — opt in when you're ready.**
  After updating, a dismissible bar invites you to try the redesigned interface;
  your classic view stays the default until you tap "Try the new UI" (or the
  "Switch to New UI" button in the top bar). Dismiss it and it stays gone until
  the next update, when it gently reminds you again. You can still turn the new
  interface off entirely by setting `CWNG_SPA=0`. (Previously the new UI was
  hidden unless an admin opted the whole instance in.)

### Added
- **A redesigned "Change cover" screen in the new UI.** Picking a new cover now
  opens a polished page instead of the old one: your current cover with a one-tap
  **lock** (so a metadata refresh can't overwrite it), a grid of candidates from
  every source we search (plus the cover embedded in the book), and tabs to paste
  a URL or upload your own. If you use a Kobo, flip on **E-reader preview** to see
  how each candidate looks padded for your device before you choose. You can reach
  it straight from a book — hover or tap its cover and choose **Change cover** —
  or from the edit page. Keyboard- and screen-reader-friendly throughout.
- **A "Discover" shelf of random picks on your library home (new UI).** The
  redesigned library now opens with a set-apart "Discover" box — a row of random
  books from your collection to stumble onto something to read. Hit the shuffle
  button for a fresh set, dismiss it with the × in its corner, and bring it back
  any time from the new gear (View settings → "Show Discover section"). Your
  choice is remembered on that device.
- **"Remember me" and a show-password toggle are back on the new sign-in screen.**
  The redesigned login page now has the "Remember me" checkbox (on by default, so
  you stay signed in) and an eye button to reveal what you typed — matching the
  classic login.
- **Magic-link sign-in now has a polished page in the new UI.** Choosing "Log in
  with a magic link" opens a redesigned screen with the QR code, a one-tap copy of
  the verification link, a live "waiting…" indicator and an expiry countdown. Scan
  or open it on a device you're already signed in on and the waiting device logs in
  automatically. (Previously this dropped you onto the old-style page.)
- **The version number on the Admin page links to its release notes.** The
  "Calibre-Web NextGen" version in the Version Information table (Admin page) is
  now a link to that release's notes on GitHub, so you can see what changed in
  the build you're running. Dev/canary builds link to the releases list instead.
  Requested by @chloeroform.
- **Email your users straight from the admin area.** A new "Email Your Users"
  page (Admin → Email Your Users) lets you write a message and send it by email
  to everyone — or just the people you pick. Handy for announcing new books or
  server updates to the people sharing your library. It uses the same mail
  server you already set up for password resets, formats with HTML (links,
  bold) with an automatic plain-text fallback, can pull in your announcement
  banner text with one click, and has a "Send test to me" button so you can
  preview before sending. Messages send in the background — check Tasks for
  delivery. Requested by @froggybottomboys.

### Fixed
- **Uploading a book with a very long filename no longer fails.** A file whose
  name ran past the filesystem limit (~255 characters) used to fail to import
  with an unhelpful "Failed to queue for processing" message. The temporary
  staging name is now trimmed to fit (the file is renamed from its metadata on
  import anyway), so the upload succeeds. Normal filenames are untouched.
  Reported by @chloeroform (#553).
- **Bulk actions and drag-to-merge now work behind a reverse proxy on a
  sub-path.** If you run NextGen under a proxy mounted at something like
  `example.com/books/`, marking books read/unread, adding a selection to a
  shelf, deleting selected books, the cover badge toggle, and dragging one
  book onto another to merge all failed with a 404 — those requests went to
  the server root instead of your sub-path. They now use the correct path in
  every setup. Nothing changes if you don't use a sub-path proxy. Reported by
  @chloeroform.
- **The "Discover (Random Books)" row now actually appears.** Turning on "Show
  Random Books in Detail View" did nothing — a leftover theme rule hid the
  random-books row for everyone, so the "No. of Random Books to Display" setting
  had no visible effect. The row now shows as a "Discover (Random Books)" strip
  above your book list, on desktop and mobile. Reported by @chloeroform.
- **Changing the "Regular Expression for Title Sorting" now re-sorts your whole
  library right away.** After editing that setting (Admin → UI Configuration),
  the book order didn't change until you edited each book one by one — the new
  rule only applied to books you touched afterwards. Saving the setting now
  recomputes the sort order for every book immediately, the same way Calibre
  desktop does. Reported by @chloeroform.

## [v4.0.172] - 2026-06-25

### Added
- **Books you're partway through now show a "Currently reading" badge.** If you
  read on KOReader (or a Kobo) and your progress syncs back, the book used to
  look exactly like one you'd never opened — the web only marked books as read
  once you finished them. Now an in-progress book gets an amber "Currently
  reading" marker on its detail page and a badge on its cover in the grid,
  shelves, search and author pages, so synced reading progress is actually
  visible. Reported by @barukh27.

### Fixed
- **Sorting the Books List by Title no longer breaks the table.** In the "Books
  List" table view, clicking the Title, Title Sort, or Series ID column header
  produced an empty table and flooded the log with `no such column: title`
  errors — only Author sorting worked. The table now sorts correctly by every
  column. Reported by @Mr-Me-torn.

## [v4.0.171] - 2026-06-24

### Added
- **Choose what permissions new Generic OAuth users get.** Instead of every
  OAuth sign-up inheriting the one global default role, admins can now set a
  per-provider permission set (downloads, viewer, uploads, edit, delete, change
  password, edit public shelves) for accounts auto-created via Generic OAuth.
  Leaving it unconfigured keeps the existing global default, so upgrading
  changes nothing until you opt in. Existing users are untouched. Thanks to
  @lduesing.
- **Restrict Generic OAuth/OIDC login to specific identity-provider groups.**
  Admins can now require that a user belong to one of an allowed list of OAuth
  groups before an account is created or logged in, and can name the token claim
  that carries the group list (handy for Keycloak/Authentik, which often use a
  custom claim rather than `groups`). Membership is enforced before any account
  is provisioned, and turning the requirement on with an empty allow-list denies
  everyone rather than admitting all directory users. Thanks to @lduesing.

### Fixed
- **"Send to eReader" now shows the real reason it failed.** When your mail
  server rejected the recipient address, the send used to die with a confusing
  `TypeError` and hid the actual rejection. It now reports the address and the
  server's reason (e.g. `kid@home.net: 550 User unknown`) so you can fix it.
  Reported by @kurtlieber.
- **Beta (`:dev`) builds no longer nag about a "false" update.** If you run the
  beta image, the "update available" banner kept pointing at the latest *stable*
  release even though a beta build is actually ahead of it. Beta/unversioned
  builds are now recognised and don't show the banner.
- **Stacked notices no longer pile up into an unreadable blur.** When more than
  one pop-up notice showed at once — e.g. the duplicate-scan setup notice plus
  the update banner — they all floated to the same spot and rendered on top of
  each other. They now stack neatly in a column.

## [v4.0.170] - 2026-06-23

### Added
- **Update from a button instead of hunting for the right Docker command.** When
  a new version is available, the update banner and the Admin page now show an
  **Update now** button that gives you the exact one-line command for your setup
  — Docker Compose, `docker run`, Unraid, or Portainer/Synology — with one-click
  copy. A new **Automatic updates** section under Admin → NextGen Settings walks
  you through turning on truly hands-off updates with Watchtower, so new versions
  install themselves. (Admin only.) The README gains a matching "Updating" guide,
  including how to run NextGen under Podman.

### Fixed
- **The epub reader's Settings panel no longer sits flush against its edges.**
  After the recent settings redesign, the option labels were pressed against the
  left edge and the slider readouts ("150%", "0px") were clipped at the right.
  The panel now insets its content again, and the "Settings" title keeps its
  full-width bar across the top. Reported by @sambong.
- **The Duplicate Books page works again behind a reverse proxy on a sub-path.**
  Behind a proxy mounted on a sub-path, the cover placeholder kept requesting
  `generic_cover.svg` in an endless loop, and dismissing or resolving a duplicate
  group failed with "Failed to update duplicate group." Both came from page URLs
  that dropped the proxy's sub-path prefix; they now carry it. Reported by
  @chloeroform.

## [v4.0.169] - 2026-06-22

### Changed
- Simplified Chinese (`zh_Hans`): more of the interface now appears in Chinese —
  279 menu, button and message strings that previously fell back to English are
  translated. Thanks to @GSAlex.
- Spanish (`es`): 76 strings that were showing in English — or, in a few cases,
  the wrong Spanish phrase — now read correctly. This covers the duplicate-book
  tools, OAuth sign-in messages and several admin labels. Thanks to @HaruIjima-kun.

### Fixed
- **Kobo no longer re-downloads your whole magic shelf on every sync.** If you
  synced magic (smart) shelves to a Kobo, books kept dropping back to
  "Download"/"Unread" and losing your place — every sync unless you synced twice
  back-to-back. The shelf's membership cache was being re-stamped with a new
  timestamp every 30 minutes even when nothing changed, which made the sync
  re-send the entire shelf. It now only re-sends when the shelf's contents
  actually change. Reported by @Glennza1962 and @bigbold1023.
- **Right-click on an image in the epub reader now offers "Save image as"
  again.** The reader was swallowing the right-click (and Android long-press)
  menu on everything so the in-app highlight popup could be the way you select
  text — but that also blocked the browser's own menu on illustrations, so you
  couldn't save a picture. Images now get their native menu back (including the
  iOS long-press "Save Image"), while right-clicking text still opens the
  highlight popup. Reported by @sambong.
- **The epub reader's Settings panel no longer gets cut off on short browser
  windows.** On a window shorter than the panel — common on a NAS admin tab — the
  Theme row at the top and the Font, Spread and Reflow options at the bottom were
  clipped off-screen with no way to scroll to them. The panel now caps its height
  and scrolls internally at every window size, so every setting stays reachable.
  Reported by @sambong.

## [v4.0.168] - 2026-06-19

### Fixed
- **Archiving a book now updates the shelf count in the sidebar.** The badge
  next to a shelf name counted archived books even though opening the shelf
  already hid them, so the number stayed too high. It now matches what you see
  inside the shelf. Reported by @jasonxbergman.

## [v4.0.167] - 2026-06-18

### Added
- You can now **support Calibre-Web NextGen's development** directly — the
  project has its own [Ko-fi](https://ko-fi.com/calibrewebnextgen), linked from the
  README and the GitHub "Sponsor" button. (The upstream project it builds on is
  still credited and linked too.)

### Fixed
- **Hardcover metadata search no longer fails when one of your saved API tokens
  is stale.** If you have both a per-account token and a global one, search used
  the per-account token and gave up if it was expired — even when the global
  token was valid. It now tries each configured token until one is accepted, and
  trims a stray `Bearer ` prefix or whitespace from a pasted token. Thanks to
  @WasabiBurns for diagnosing the precedence.
- On a Kobo that syncs **by shelves**, a book you're currently reading no longer
  gets **removed from the device and forced to re-download** because of a
  momentary database hiccup while the server works out which books belong on
  your sync shelves. If it can't read that list reliably, the sync now leaves
  your books in place and reconciles on the next sync, instead of treating the
  failure as "this shelf is empty." Reported by @Glennza1962 and @bigbold1023.

## [v4.0.166] - 2026-06-17

### Added
- The **KOReader sync plugin can now be kept up to date with the Updates
  Manager plugin** (updatesmanager.koplugin) instead of hand-copying files onto
  your device. The plugin now reports its version where Updates Manager looks
  for it, and every release ships a ready-to-install `cwasync.koplugin.zip` on
  the GitHub release page — extract it into KOReader's `plugins` folder, or
  point Updates Manager at this repository to install updates from the KOReader
  menu. Requested by @filiporlo.
- **Tap the left or right side of the page to turn pages in the web reader.**
  The page is split down the middle — tap (or click) the right half to go
  forward, the left half to go back. Swiping left/right still works. Two
  annoyances are fixed along the way: a stray finger-wobble no longer flips the
  page, and selecting text to highlight no longer turns the page out from under
  you.
- **Your reader display settings now follow you across devices.** Theme, font,
  font size, page layout and the new text-margin setting are saved to your
  account, so a book you open on your phone looks the way you set it on your
  laptop — previously these lived only in one browser and didn't travel.
- **Adjustable text margins in the reader.** A new slider in the reader's
  Settings trims the side whitespace to fit more text per line, or widens it —
  whatever's comfortable to read.
- You can now **star your favorite books**. Tap the star on a book's page — or
  the star on its cover anywhere in the grid — to favorite it; favorited books
  show a gold star on the cover. Use the new **Favorites** entry in the sidebar
  to see just your starred books. Favorites are private to your own account.
- The **Published Date** field now accepts just a **year**. When you edit a
  book you can type `2020` (or `2020-05`) instead of clicking through the date
  picker for the full day — the missing month and day default to January 1st.
  Handy for the many books that only carry a publication year. Thanks to
  @huperaisan for the suggestion.

### Changed
- On the **main books list**, your **starred books now float to the top**, so
  your favorites are the first thing you see in the full library (the Favorites
  sidebar entry still shows them on their own). Within the starred group your
  chosen sort order still applies. Only the main list is affected — author,
  series, category and search views keep their usual order.
- **Duplicate detection catches more real duplicates.** Books that differ only
  by accents (Café vs Cafe) or punctuation (The Book! vs The Book) are now
  recognized as the same. It stays deliberately careful not to merge genuinely
  different books — "Dune" vs "Dune: Messiah" and "Volume 1" vs "Volume 2" stay
  separate — so nothing distinct gets wrongly flagged for removal.
- The **Magic Shelf editor** is easier to use on a phone. The rule builder and
  the Kobo-sync / OPDS / public option cards were being squeezed into a narrow
  strip with big wasted margins; they now use much more of the screen width, and
  each rule's field/operator/value controls stack full-width instead of
  clustering. A typo that mis-sized the rule's field dropdown is fixed too
  (helps desktop).
- In the **web reader**, long-pressing or right-clicking text no longer pops up
  the browser's own menu competing with the highlight popup — the in-app
  highlight menu is the one that shows. (On iOS Safari, Apple's built-in
  text-selection menu still appears alongside it; that one can't be switched off
  from a web page.)
- The **reader's Settings panel** has a cleaner layout — clearly labelled
  sections, live value readouts on the font-size and margin sliders, and bigger
  touch targets that fit comfortably on a phone.
- The **book details page** is easier to read, especially on phones. The big
  empty margins that boxed in the cover and info are gone — you get noticeably
  more width for the title, tags and description — and the page is tidier
  overall. The star rating now shows clean stars instead of a stray white box.
  On wider screens the cover and details sit side-by-side from 1024px up
  (previously only above 1400px), so desktops and landscape tablets use the
  width instead of stranding the cover alone in the middle.
- The book details page now has a clear **Read** button right under the cover —
  the full width of the cover — as the obvious way to start reading in your
  browser. The small "read" icon was removed from the row of action buttons so
  that row is less cluttered.

### Fixed
- Books that a download client adds by **hardlink** into a subfolder of the
  ingest directory are now picked up automatically. Apps like Readarr and
  Bookshelf (via qBittorrent) hardlink completed downloads into per-author
  subfolders; a hardlink fires only a "create" filesystem event, never the
  "close-write" the ingest watcher waited for, so those books were silently
  skipped until you moved them to the ingest root by hand. The watcher now also
  acts on a completed hardlink (a file that already has its full contents),
  while still leaving an in-progress download to finish writing before it is
  ingested. Reported by @stuhby.
- A book you're in the middle of reading no longer **disappears from the
  "Currently Reading" shelf** just because it has no language set. If you've
  picked a preferred language in your account, the shelf used to silently hide
  any in-progress book missing language metadata — which often hit PDFs while
  EPUBs (which usually carry a language) stayed visible, even though the book's
  own page still showed your reading progress. The progress shelves now ignore
  the language preference, so everything you're actually reading shows up. Your
  other library filters (hidden, archived, tag restrictions) are unaffected.
  Thanks to @chloeroform for the report.
- On a phone, tapping the **Search** box (or other text fields) no longer zooms
  the page in. iOS Safari zooms toward any field whose text is smaller than 16px;
  the inputs are now sized so that doesn't happen, while pinch-to-zoom still works
  normally.
- The cover editor's **Back** link now returns you to wherever you opened it from —
  the book's page when you tapped its cover, or the edit screen when you came from
  there — instead of always jumping to the edit screen. The **Edit metadata** screen
  also gained a clear **Back to book** link at the top, and on a phone its form is no
  longer pushed off-screen.
- On a phone, the **Edit Metadata** page now shows the book's details form first —
  you can edit the title, author and tags straight away instead of scrolling past
  the cover. On wider screens the cover and form still sit side-by-side. (Builds on
  the earlier off-screen-form fix; replaces a brittle fixed-offset layout.)

## [v4.0.165] - 2026-06-16

### Fixed
- On a desktop browser, the **Fetch Metadata** popup on the Edit Book page no
  longer runs off the bottom of the screen when a search returns a long list of
  results — the "Close" button at the bottom stays on screen. Previously the
  popup grew taller than the window and the only way to dismiss it was the small
  "X" in the corner; zooming the page out to 80% was the usual workaround.
  Reported by @sltvtr.

### Changed
- The Custom CSS and server announcement banner options moved to the **UI
  Configuration** admin page. They were previously on Basic Configuration,
  tucked inside the "Logfile Configuration" section next to the log level — an
  unintuitive spot that also disagreed with the documentation. They now sit in
  their own "Site Customization" section on the UI Configuration page. Existing
  values are preserved; nothing about how custom CSS or the banner behaves has
  changed, only where you set them. Reported by @Andrew-H2O.

## [v4.0.164] - 2026-06-15

### Fixed
- Editing a book whose author shares a name with another author after accents
  are stripped (for example "George Pólya" alongside "George Polya", or two
  Chinese names that romanize the same way) no longer fails with a database
  error. Previously any metadata change to such a book — even just adding a
  cover — was rejected. Reported on Calibre-Web by @annProg, @apetresc and
  @wnmurphy.
- On the caliBlur theme, the read-status quick-action button that appears when
  you hover a book cover now shows the right icon and tooltip the moment a page
  loads. In book lists like Read Books, search results and author pages, an
  already-read book used to show "Mark As Read" until you clicked it once;
  it now correctly shows "Mark As Unread" straight away. (Reported by @droM4X
  on #319)

## [v4.0.163] - 2026-06-14

### Fixed

- French (`fr`): the Hardcover integration labels no longer translate the service name "Hardcover" as "livres reliés" (hardback books). "Run Hardcover Auto-Fetch", "Hardcover Token Required" and "Enable Hardcover Auto-Fetch" now keep the Hardcover name so the buttons match the feature. Thanks to @Korri.
- Spanish (`es`): the "Invalid request" error now reads "Petición inválida" instead of the incorrect "Rol inválido" (Invalid role), and punctuation is tidied across 36 shared interface strings to match the source text. Thanks to @pablo-alcaniz.
- German (`de`): fixed 11 interface strings that showed the wrong text — the cover-size limit read "5-120 Minuten" (minutes) instead of "1–200 MB", "Failed to update shelves" showed the tags message, and "KOReader Sync is disabled" showed the default-login message. OIDC, logfile, email and Magic Shelves labels are corrected too. Thanks to @futurelook.

## [v4.0.162] - 2026-06-13

### Added
- You can now write your own message for the emails the server sends with a
  book. Edit Email Server Settings has a new "Email Message Body" box; whatever
  you type there replaces the default "This Email has been sent via
  Calibre-Web NextGen." on books sent to an eReader and on test emails. Write
  it in any language, add a link to your library, keep it short — leave the box
  blank to keep the original wording. (Requested by @iroQuai in #428)
- Admins can now style their instance with their own CSS. A new Custom CSS
  box under Admin → Edit UI Configuration injects your rules into every page
  as the last stylesheet, so they override the built-in themes — recolor the
  navbar, tweak spacing, adjust for your screen, all without editing source,
  and it survives upgrades because it lives in the database. The box is
  admin-only and can't accidentally break the page layout. (Issue #323 by
  @olskar)
- Magic Shelves can now filter on your Calibre custom columns. The rule
  builder lists every queryable custom column — text, numbers, yes/no,
  dates, ratings, and fixed-choice columns (which get a proper dropdown of
  their allowed values) — so shelves like "Mood is cozy" or "Page Count
  over 400" just work, including the "is empty / is not empty" operators.
  (PR #387 by @8bitgentleman)
- You can now open the same library in Calibre desktop while the server is
  running. Set `NETWORK_SHARE_MODE=true` plus the new
  `DESKTOP_COMPAT_MODE=true` and the server releases its database lock
  between web requests, so Calibre desktop opens the library instead of
  crashing or hanging; edits you make there show up in the web UI on the
  next page load. Occasional desktop use is the intent — heavy simultaneous
  use of both slows the web UI rather than corrupting anything. See the
  README's "Calibre desktop coexistence" section for trade-offs.
  (PR #386 by @8bitgentleman)

### Changed
- Loading spinners are crisp at any size and follow your theme's color. The
  old animated GIFs (admin Restart/Status dialogs, settings save flashes, the
  book reader, and the PDF viewer) rendered pixelated and ignored your theme;
  they're replaced by a smooth CSS ring that matches the theme's primary
  color, centers correctly everywhere, and slows down rather than freezing
  when your system asks for reduced motion. (PR #384 by @jbelascoain)

### Fixed
- The hover button for marking a book read/unread in the library grid now
  uses the same checkbox icons as the book page, instead of an eye symbol
  that looked like a hide/show control. The icon also tells you what the
  click will do — checkbox for "mark as read", unchecked box for "mark as
  unread" — and updates after each click. (#319 follow-up, reported by
  @droM4X)
- Turning on DEBUG logging no longer fills docker logs with repeating Magic
  Shelf messages. The "Found N total magic shelves", per-shelf "Hiding...",
  and "Filtered to N visible" lines fired on every request — an open browser
  tab meant the same block every ~3 seconds. They're now a single line that
  only appears when your shelf setup actually changes, with the hidden
  shelves named in it. (Fix by @KucharczykL in #443; reported by @SpookyUSAF
  in #445 and on CWA as #1060)
- Hardcover progress sync now survives Hardcover deleting or merging a book.
  If your book's saved Hardcover ID no longer exists ("We weren't able to
  find that book. Was it deleted?" in the logs), the sync looks up the
  book's current ID from its edition or slug and retries instead of
  giving up. When nothing can be looked up, the log now tells you the fix
  (refresh the book's metadata) instead of only the raw API error.
  (Follow-up to #433, reported by @SpookyUSAF)
- Calibre plugin and configuration loading is now reliable when you opt in
  with `CWA_CALIBRE_USER_PLUGINS=true`. The image used to set a misspelled
  environment variable (`CALIBRE_CONFIG_DIR`) that Calibre simply ignores, so
  Calibre invocations could fall back to a nonexistent home directory and
  miss plugins installed under `/config/.config/calibre/plugins`. The opt-in
  now sets Calibre's documented `CALIBRE_CONFIG_DIRECTORY` on every Calibre
  subprocess it covers (ingest, conversion, cover enforcement, metadata
  embed). Plugin loading stays off unless you opt in. (Diagnosed by
  @jasonobrien in #434)
- **LubimyCzytac.pl metadata search returned "no results" for every book.**
  The Polish catalog redesigned its site, so the provider's search and book-page
  parsing no longer matched anything — searches came back empty even though the
  site was reachable. Search now finds books again, and publisher, description,
  language, rating and publication date populate correctly on the metadata
  screen. Reported by @sltvtr (#431).
- Dropping an Adobe `.acsm` file into the ingest folder now explains what
  actually went wrong. An `.acsm` is a download ticket, not a book, so
  conversion fails — but the log only showed Calibre's cryptic "No plugin to
  handle input format: acsm" (followed by a stray "None"). The ingest log now
  spells out the two ways forward: install the ACSM Input plugin via
  `CWA_CALIBRE_USER_PLUGINS`, or fulfill the ticket in Adobe Digital Editions
  or Calibre desktop and ingest the downloaded book. Failure mode surfaced by
  @jbelascoain in #388 (#448).

## [v4.0.161] - 2026-06-12

### Fixed
- Hardcover progress sync no longer dies on books without a chosen edition.
  Reading on a KOReader/Kobo device synced progress to the library fine, but
  the push to Hardcover failed every time with `'NoneType' object has no
  attribute 'get'` — typically when the book's entry on Hardcover has no
  edition picked, or when Hardcover rejects a status change. The sync now
  handles those responses, logs Hardcover-side errors with a full traceback,
  and tells you when a book needs an edition selected on Hardcover for
  page-based progress. (#433, reported by @SpookyUSAF)
- Search now opens on phones. Tapping the search icon in the top bar did
  nothing on mobile (most visibly in Safari on iOS) — the icon was covered by
  the header bar, so the tap never reached the search box, and the box never
  appeared. Tapping the icon now opens the search field as expected. Desktop is
  unchanged. (#425, reported by @getthething)
- On phones, the book detail page no longer shows an oversized, off-center
  cover. The cover used to render wider than its column and sit left of center
  (on the caliBlur theme), pushing the description far down the page. It now
  caps to its column and centers, and the title/spacing on narrow screens are
  tightened so the description sits closer to the top. (#288, reported with a
  screenshot by @iroQuai)

## [v4.0.160] - 2026-06-10

### Security
- Closed a cross-site scripting hole in the comic (CBR/CBZ) reader. The reader
  ran your saved page bookmark through JavaScript's `eval()`, so a bookmark
  value that contained code — which any logged-in account could store for a
  comic — would execute when the reader page opened. Bookmarks are now read
  strictly as a page number.

### Fixed
- The metadata search dialog now lists providers in the order you set under
  Settings, instead of alphabetically. Whatever provider order you configure
  for automatic metadata fetching is now also the order the search popup shows
  and ranks results in, so your preferred source appears first.
- Adding several books at once to a Kobo-synced shelf now syncs them to
  Hardcover, just like adding one book does. Before, only single adds reached
  Hardcover — "add all" from search results, multi-select adds, and
  add-series-to-shelf silently skipped it. The sync now runs as a background
  task (visible under Tasks, cancellable), so adding a long series doesn't
  hold the page open on an external service — and single adds respond faster
  for the same reason.
- The experimental "SQL" duplicate-scan mode no longer produces different (and
  sometimes wrong) results than the default mode. It grouped co-authored books
  into multiple duplicate groups at once and skipped a title normalization the
  default scan applies, so the same library showed different duplicates
  depending on an admin toggle. That mode now uses the same single grouping
  engine as everything else, keeping SQL only as the fast candidate prefilter.
- Books you've hidden no longer show up in your duplicate scan. The Duplicates
  page respected your language, tag, and archive filters but not your hidden
  list, so hidden books reappeared there and could even be swept into
  duplicate auto-resolution.
- Duplicate detection now catches copies whose titles differ only in unicode
  form or spacing. A "Café" imported from a Mac (decomposed accents) and a
  "Café" typed by hand, or "The  Book" with a double space, counted as
  different books and never showed up as duplicates. All duplicate matching
  now normalizes accents and whitespace first; the duplicate index rebuilds
  itself on first scan after the update, and your existing dismissals carry
  over automatically.
- Dismissed duplicate groups stay dismissed. Adding another copy of a book or
  editing its title changed the group's internal label, so groups you had
  dismissed popped back onto the Duplicates page (and could re-enter
  auto-resolve). Dismissals are now tied to the group's stable identity and
  survive new ingests and metadata edits; existing dismissals are upgraded
  automatically the first time they match. Two different groups that happened
  to share a display title also no longer share one dismissal.
- Merging duplicate books can no longer overwrite one of the kept book's
  files. If a file with the merge target's name was already on disk (from an
  earlier partial failure or a manual edit), the merge silently copied over
  it; it now refuses that group with a clear error and leaves every file
  untouched. A merge that fails partway also cleans up after itself instead
  of leaving stray copied files or phantom format entries behind.
- Finishing a book in KOReader now marks it read on the website when you use a
  custom "read" column. If your admin set a Calibre custom column as the read
  marker (a stock option under Feature Configuration), KOReader completions
  only wrote the built-in read list, so the book page checkmark stayed empty.
  The sync now also sets the custom column — and only ever sets it: re-opening
  a finished book never silently un-reads it.
- Automatic metadata fetch now actually downloads covers. The "update cover"
  option existed but did nothing — books imported with auto-fetch on never got
  their cover updated. Covers now download through the same safe path as the
  manual editor (size limits, image checks, server-side request protections),
  respect the per-book cover lock, and in "smart application" mode only fill in
  a missing cover, never replace one you have. (#404, confirmed by @beanscg)
- Downloading a cover by URL (manual editor and auto-fetch alike) no longer
  destroys the existing cover when the server misbehaves: a redirect stub or an
  error page served with an image content-type used to get saved as the cover
  file. The download now follows redirects properly (cover CDNs like Open
  Library's redirect every image) and verifies the bytes are really an image
  before anything is overwritten.
- Shelf reorder: the giant white sort icon (a down arrow with lines) that sat on
  top of the first covers on wide screens is gone. It was a leftover decoration
  from the old list-style reorder page — the theme drew it in what used to be
  empty space, and the new cover grid now fills that space. The wider your
  browser window, the bigger the icon got. (#320, reported with screenshots by
  @SpookyUSAF — the covers themselves were already the right size; this was the
  last piece.)
- Resolving duplicate books no longer loses your highlights, notes, reading
  progress, or shelf placement. When duplicates were merged or resolved, only
  the book files moved to the kept copy — anything you'd done on the removed
  copy (annotations, read status, Kobo reading position, shelf membership)
  silently disappeared. All of it now follows the kept book, whichever
  resolve strategy you use. Deleting a book and deleting a user also clean up
  everything that belongs to them now (deleted accounts previously left their
  annotations and annotation-backup files behind).
- Deleting a book no longer risks leaving a broken "ghost" entry if something
  fails partway through. Previously the book's files were removed before the
  library database was updated, so an error in between could leave an entry that
  still shows in your library but won't open. The database is now updated first
  and the files removed last, so a failure leaves the book fully intact. (Mirrors
  the same data-safety fix already made for duplicate resolution.)
- Shelf reorder covers: the stylesheet that keeps the covers at the normal
  thumbnail size now loads from the page head, alongside every other stylesheet,
  instead of from the page body. A body-loaded stylesheet link can be dropped by
  some reverse proxies, which left the covers oversized on an otherwise-correct
  page — the case @SpookyUSAF kept hitting on caliBlur even after v4.0.158/159.
  (#320 follow-up, reported by @SpookyUSAF)
- Automatic metadata fetch (the admin "auto metadata fetch" option, off by
  default) no longer overwrites a book's correct author, ISBN, series,
  publication date or rating with a wrong match's. Previously, with auto-fetch
  on, importing a book could silently replace good metadata with a random
  foreign edition's — and the "smart application" mode that's meant to only fill
  gaps didn't actually protect those fields. Now it prefers the edition whose
  ISBN matches your book, and smart mode never overwrites a value you already
  have (it only fills what's missing). Open Library is also now part of the
  default provider order.

## [v4.0.159] – 2026-06-09

### Added
- You can now add books to a shelf right from the shelf page. A new **Add Books**
  button opens a searchable picker — type to find books in your library, tick the
  ones you want, and add them all at once. Books already on the shelf show as
  "Already on this shelf" so you can't add duplicates, and it works on phone and
  desktop. Especially handy for filling a brand-new empty shelf.

### Fixed
- Resolving duplicate books no longer risks leaving a book in a broken,
  half-deleted state if something fails partway through. Previously the files
  were removed before the library database was updated, so an error in between
  could leave a "ghost" book that still showed in your library but wouldn't open.
  The database is now updated first and the files removed last, so a failure
  leaves the book fully intact and the duplicate is simply re-resolved next time.
- Resolving duplicate books is now safe even if a duplicate scan happens to run
  at the same moment. Before, the two could collide — deleting the same book
  twice, leaving a duplicate only half-removed, or throwing a brief error that
  left the library inconsistent. Now only one resolution runs at a time and the
  other steps aside, so your books stay intact.
- Duplicate detection no longer treats books that are *missing* a title or
  author as duplicates of each other. Two unrelated books that both happen to
  have no title (or no author) used to collapse together as a "duplicate" — and
  could then be offered up for deletion. They're now kept separate; only books
  with real matching metadata are grouped.
- Resolving duplicate books is more reliable: the resolver no longer closes a
  shared database connection mid-operation, which could cause errors or a
  half-finished cleanup when the library was being used at the same time.
- The shelf reorder screen's cover-size fix now reaches more setups: the covers
  were still showing oversized for some users on v4.0.158 (e.g. behind certain
  reverse proxies). The styling moved out of the page into a regular stylesheet
  and now sizes covers on its own, so they stay at the normal thumbnail size
  regardless of theme or proxy. (#320 follow-up, reported by @SpookyUSAF)
- On phones, the menu (hamburger) button is now on the **left**, the same side
  the navigation drawer slides out from — so the button and the menu it opens
  line up. Tapping it opens the menu; tapping outside still closes it.
- On phones, the select and settings buttons above a book list now sit on the
  right (matching the desktop layout), so tapping the gear opens its menu on
  screen instead of off the left edge where it was getting cut off.
- Pages no longer occasionally fall back to the old, deprecated light theme —
  including error pages. That fallback could happen when a request hit a snag
  while loading, and it was the underlying cause of display glitches like the
  oversized shelf-reorder covers (#320). The dark theme is now enforced even on
  error pages and requests that are interrupted before they finish loading.

## [v4.0.158] – 2026-06-08

### Fixed
- The shelf reorder screen now shows covers at the normal thumbnail size
  instead of blown-up "large icon" size, and the Back button lines up under
  the covers with proper spacing above it. (#320 follow-up, reported by
  @droM4X and @SpookyUSAF)

## [v4.0.157] – 2026-06-07

### Added
- You can now add a whole series to a shelf in one click: series pages have an
  "Add Series to Shelf" button that adds every book in series order, skipping
  ones already on the shelf. (#334, requested by @Glennza1962)
- The book detail and edit pages now show the filename a book was imported
  with ("Imported as: …"). Ingest renames files to match their metadata —
  including wrong auto-matches — so the original name is the one stable
  reference for recognizing misidentified books while you fix their tags.
  Captured automatically for new imports from this version on. (#346,
  requested by @BakaPhoenix and @magdalar)

### Changed
- Rearranging a shelf now happens in the same cover grid as the regular shelf
  view — drag a cover where it belongs, on desktop or phone (long-press to
  lift), or move it with the keyboard arrows. The order saves by itself on
  every change; the old cramped list and its Save button are gone. A shelf
  that changed in another tab no longer breaks saving. (#320, requested by
  @SpookyUSAF with design input from @droM4X)
- Series pages now list books in series order by default (1, 2, 3…) instead of
  newest-first — matching what the OPDS feed always did. Choosing a different
  sort still sticks for next time.
- On phones, the menu button now looks like one: a standard hamburger icon
  replaces the round profile-head glyph, which nobody recognized as the way
  to open the sidebar. Same spot (top right), same tap target; your profile
  options are inside the menu it opens, where they always were.

### Fixed
- On phones, opening the sidebar no longer dead-ends the page: tapping
  anywhere outside the menu now closes it (it used to do nothing, and the
  menu button itself became untappable behind the overlay — the page was
  stuck until a reload).
- Fixed a rare freeze where the whole app could lock up — pages never loading
  until the container was restarted — when a background task (thumbnail
  generation, metadata backup, duplicate scan…) hit the database at the same
  moment as a page load. Database access is now coordinated so the standoff
  can't happen.
- Kobo sync no longer fails behind reverse proxies with default buffer sizes
  (Synology DSM, stock nginx). The sync token header could exceed nginx's 4K
  default when Kobo store proxying was on; it's now compressed to roughly
  half the size, with older tokens still accepted — no device reconfiguration
  needed. If you added `proxy_buffer_size` overrides for this, they can stay
  (harmless) or go. (#331, reported by @Gusdezup)
- "Reload Metadata" now also reloads authors, tags, and series (with series
  number) from the book file — previously only title, description, publisher,
  publish date, and languages came through. Author changes also rename the
  book's folder and file to match, the same way editing in the web UI does.
  A file that's missing its author or tags fields leaves your existing data
  alone instead of wiping it. (#218, reported by @yodatak)
- Adding a single book to a Kobo-synced shelf without JavaScript now syncs it
  to Hardcover the same way the normal button does.
- Bulk shelf adds no longer claim books were added when a database error
  actually rolled everything back.

## [v4.0.156] – 2026-06-06

### Fixed
- **Magic Shelves marked for Kobo sync now actually reach your Kobo** — books
  deliver and the shelf appears as a collection on the device. Previously a
  global setting (off by default) silently swallowed the per-shelf "Enable Kobo
  sync" checkbox; if you'd ever ticked that checkbox, the upgrade enables the
  global setting for you automatically. The checkbox now also tells you when the
  global setting is off instead of silently doing nothing. (#359, reported with
  excellent diagnostics by @recruiterguy)

### Security
- `POST /duplicates/invalidate-cache` now requires authentication — previously
  it accepted unauthenticated requests on internet-facing deployments (limited
  impact: it could only force a duplicate-scan refresh). (#370, found and fixed
  by @8bitgentleman)

### Added
- A `:dev` docker channel: `ghcr.io/new-usemame/calibre-web-nextgen:dev` gets
  every merge as it lands — it's what we run at home. Versioned releases now
  batch to at most one per day, so release notifications get quieter.

## [v4.0.155] – 2026-06-06

### Fixed
- Kobo sync: after a Magic Shelf cache rebuild, the per-shelf delivery cursor
  could silently revert to a stale value, leaving newly-added low-numbered books
  undelivered until the next shelf change. (#368 follow-up)

## [v4.0.154] – 2026-06-06

### Fixed
- Kobo sync: adding a book to a Magic Shelf between syncs now reliably delivers
  it — the sync cursor detects the cache rebuild and re-walks the shelf. (#367
  follow-up)

## [v4.0.153] – 2026-06-06

### Fixed
- Kobo sync: Magic Shelves with more than 100 books no longer re-send the same
  first 100 books forever — delivery now pages through the whole shelf. (#366
  follow-up)

## [v4.0.152] – 2026-06-06

### Fixed
- Kobo sync: when more than 100 books were pending at once alongside a Magic
  Shelf refresh, some regular books could be skipped permanently. Nothing is
  dropped anymore. (#361 follow-up)

## [v4.0.151] – 2026-06-06

### Fixed
- Kobo sync: Magic Shelf delivery and cache refresh now work in
  sync-entire-library mode, not just "selected shelves only" mode. (#359)

## [v4.0.150] – 2026-06-05

### Changed
- Read/unread toggle on the book detail page now shows the action you're about
  to take (checkmark = "mark as read") instead of the current state, and the
  read badge uses a consistent checkmark icon everywhere. (#319)

## [v4.0.149] – 2026-06-05

### Added
- "Reload Metadata" button on the book detail page — re-reads title, author,
  and other metadata from the book file on disk after you've changed it
  externally (e.g. in Calibre desktop). (#218, requested by @yodatak)

## [v4.0.148] – 2026-06-05

### Fixed
- Sorting the Hidden Books page no longer dumps you into the unfiltered
  library. (#319, reported by @SethMilliken)

## [v4.0.147] – 2026-06-05

### Fixed
- Kobo sync: libraries with thousands of books imported in one batch (all
  sharing one timestamp) now sync completely — previously the device could loop
  on the same batch or skip the remainder. (#347, reported by @andree392)
- Kobo sync: first delivery pass for Magic Shelf membership. (#359)

---

Older releases: see the [GitHub releases page](https://github.com/new-usemame/Calibre-Web-NextGen/releases).
