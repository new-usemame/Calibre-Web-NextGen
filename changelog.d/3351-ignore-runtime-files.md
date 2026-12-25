### Fixed

- **Running `python cps.py` from a source checkout no longer leaves cover thumbnails, `user_profiles.json` and other generated files in `git status`** (#3351). The Google sign-in files it can keep there are ignored too, so they can't be committed by accident. Thanks to @Rol3333 for reporting it.
