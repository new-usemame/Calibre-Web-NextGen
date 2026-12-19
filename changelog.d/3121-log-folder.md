### Added

- **Keep the logs in a folder of their own.** Set `CWA_LOG_DIR`, for example to a separate Docker mount, and the main log, access log, Convert Library, EPUB Fixer and cover enforcement logs go there instead of `/config`. Useful for config backups and fail2ban. (#3121)
