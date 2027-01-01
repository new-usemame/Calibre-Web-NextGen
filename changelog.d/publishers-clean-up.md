### Added
- **Publishers in Metadata clean-up, and rename on the Publishers page.** Publishers get their own tab in Metadata clean-up: a rule renames a publisher or drops it (one name or none, since a book has one publisher), with the same preview, apply and undo as tags. The Publishers page can now rename a publisher, and merge it into an existing one on a name clash, for every book at once. There is no delete there, since that would leave books with no publisher. Admins get the same "Also add a rule in Metadata clean-up" box as on the Tags page, and every edit there is listed in the clean-up page's History with Undo.

### Fixed
- **Undo in Metadata clean-up is much faster on large changes.** Undoing a rename that touched about 5,000 books took four minutes and now takes under half a minute. Applying the clean-up rules is faster in the same way.
- **Renaming a tag to one that exists with an accent offers the merge.** Renaming to "Éditions" when "Éditions" was already there was refused without a way to merge the two.
