### Fixed

- **Uploading books works on Windows servers.** The upload check couldn't find the file-type library it ships with, so it refused every file. With Git for Windows on the PATH, the app could hang at startup instead (#3111).
