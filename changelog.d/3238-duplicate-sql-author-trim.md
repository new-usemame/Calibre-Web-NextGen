### Fixed

- **Hybrid duplicate scans find matches when only one copy lists a second author.** The SQL prefilter kept the trailing space before `&` in `author_sort`, so a single-author copy and a co-authored copy with the same first author were split into separate groups and missed by hybrid scans and `get_unresolved_duplicate_count`. (#3238)
