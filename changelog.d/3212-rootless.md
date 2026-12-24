### Fixed

- **No more false ownership and time zone errors when the container runs as an ordinary user**, as with rootless Podman and `--user`. CWNG no longer tries to hand your library to another account or to write the system time zone files, which it can't do there and doesn't need. A folder it really can't write to is still reported. (#3212)
- **Time zones such as `America/Indiana/Knox` are recognised at startup.** Only names with two parts were. (#3212)
