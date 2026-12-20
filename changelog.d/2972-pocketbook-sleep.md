### Fixed

- **A PocketBook now sends your place when you press the power button.** Its
  KOReader puts the device to sleep without telling plugins, so the CWNG plugin
  only sent your place when you closed the book or pushed it by hand. With
  "Turn on Wi-Fi to send my place" on, the plugin now sends it as the device
  goes to sleep, turning Wi-Fi on if needed. If that fails, the plugin turns Wi-Fi
  on to send it when the device wakes and doesn't reconnect by itself. Closing a
  book while Wi-Fi is still connecting from a few pages earlier now waits for
  that connection instead of skipping the send. Update the KOReader plugin to
  get this. Reported by @uschi1. (#2972)
