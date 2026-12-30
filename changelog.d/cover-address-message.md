### Fixed

- **A refused cover says which site was the problem.** When the server won't fetch a cover because the site leads to a local address there, the message now names the site and the log shows the address it found. A DNS filter such as Pi-hole can cause this. Reported by @nioc (#3455).
