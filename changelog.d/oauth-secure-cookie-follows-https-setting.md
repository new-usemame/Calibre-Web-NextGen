### Fixed

- **OAuth sign-in can work over plain HTTP.** Secure session cookies were forced on whenever OAuth was the login type, so a browser reaching the app over HTTP (for example inside a VPN) dropped the session cookie and the login never stuck. Setting `SESSION_COOKIE_SECURE=false` now turns that off. Without it, OAuth keeps secure cookies as before, and "Use via HTTPS" still forces them for every login type.
