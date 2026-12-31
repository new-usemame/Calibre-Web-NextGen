### Added

- **Let every new reader request books.** The book source permissions can be part of the defaults for new accounts, also for those made at their first OAuth sign-in. Both stay off until you tick them, or list `acquisition` and `acquisition_auto_approve` in `GENERIC_OAUTH_DEFAULT_ROLE` (#1785). <!-- new: Admin | /admin/library | Open Admin -->

### Changed

- **A slow Shelfmark source no longer holds up the others.** Each source is searched on its own, and its books appear as soon as it answers. Find books names the ones that are still searching, for up to five minutes instead of 50 seconds, and the ones that gave no answer (#1785). <!-- new: Library | /find-books | Open Find books -->
