### Security

- **Support packs no longer include the values from failed database statements.** A database error in the log printed the data it was saving, such as a shelf name. The shareable support pack and the public log copy now show `[parameters: <redacted>]`; the private debug download keeps the values (#2728).
