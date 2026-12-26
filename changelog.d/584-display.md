### Added

- **The classic "UI Configuration" page is part of the new interface.** Admin ▸ Library and display holds the site title, announcement, sidebar links, support link and custom CSS, books per page, sorting, custom columns, tags for uploads, the OPDS catalog, and what new accounts start with: permissions, theme, language, fonts, sidebar entries and which tags they see. Only what you change is saved. (#584)

### Fixed

- **A mistake in the rule for ignoring custom columns no longer breaks every book page.** The rule was saved as it was and each book then ended in an error. Now a rule that isn't valid is refused, with the reason. The rule for sorting titles is checked too.
- **Saving the classic "UI Configuration" page keeps the default theme for new accounts.** Its theme menu had only one choice left, dark, and replaced whatever you had picked in the new interface.
