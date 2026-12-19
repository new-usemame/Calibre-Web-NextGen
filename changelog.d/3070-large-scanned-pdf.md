### Fixed

- **Very large scanned PDFs no longer block conversion for hours.** A long scan with huge page images kept Calibre at 1% and held up every book behind it. Imports now add such a PDF as it is, and Convert Library skips it. If you convert it yourself, only its text is converted, which takes minutes; a scan without text says so at once. Reported by @budget-coder. (#3070)
