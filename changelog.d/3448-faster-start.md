### Fixed

- **Large libraries start faster (#3448).** Every start set the owner of every file in the library again, even when all of them were right, and the web server waited for it. Now only files with the wrong owner are changed, and when the library folder and its database are fine, the app starts while the rest is checked. Reported by @mduijm.
