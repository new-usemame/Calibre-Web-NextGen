### Fixed

- **An e-reader you removed works again after you pair it again.** It stayed switched off, so every KOReader sync was refused although pairing said it worked. It also keeps the name you gave it (#2351). <!-- new: Sync -->
- **No highlight is sent to Hardcover twice.** When saving failed in the middle of a batch, the ones already sent were forgotten and sent again (#1871). <!-- new: no -->
- **Imports no longer wait with DESKTOP_COMPAT_MODE.** Each import tried for up to 20 seconds to switch a database that was in use, and wrote a warning to the log every time (#2082). <!-- new: no -->
