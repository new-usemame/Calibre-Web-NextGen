### Added

- **Password sign-in can be turned off when your reverse proxy signs people in.** The setting is under Admin → Authentication & security, with the header login. It can only be switched on from a browser your proxy signs in as an admin, and `CWNG_ALLOW_PASSWORD_SIGN_IN=1` brings the form back if the proxy ever breaks. E-readers and apps keep their passwords. Nothing changes until you switch it on. (#3451)
