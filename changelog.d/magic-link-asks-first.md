### Security

- **The magic link now asks first.** Opening the link or QR code on a signed-in device shows which kind of device wants to sign in, as whom, and the code it shows. Nothing happens until you choose Yes. The link no longer contains what the new device signs in with, and that isn't written to the log. Only servers with the magic link switched on are affected; it's off by default.

### Added

- **You can type the magic link's code instead of scanning it.** Open `/pair` on your server from a signed-in device and enter the code the new one shows.
