### Fixed

- **Signing in over plain HTTP keeps the session when OAuth is the login type.** Secure session cookies were forced on whenever OAuth was enabled, so a browser reaching the app over HTTP silently dropped the session cookie and the login never stuck. Cookie security now follows the "Use via HTTPS" setting and the `SESSION_COOKIE_SECURE` environment variable for every login type. Instances with "Use via HTTPS" checked are unchanged.
