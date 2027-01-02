### Fixed

- **Comics with pages in nested folders keep their page order when converted.** When a CBZ, CBR, or CB7 has images at different folder depths (such as a cover at the root alongside chapter folders), pages are repacked uncompressed into a temporary CBZ in natural path order before `ebook-convert` runs, keeping `ComicInfo.xml` and leaving the original archive untouched.
