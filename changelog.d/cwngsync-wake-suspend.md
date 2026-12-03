### Fixed

- **KOReader no longer keeps syncing after your reader sleeps or Wi-Fi drops.** Before suspend or disconnect, cwngsync still sends the open book's position and read status while Wi-Fi is up. Highlights and other books now wait for the next connection, instead of running after Wi-Fi is gone and stalling the reader on network timeouts. After wake, the sleep-screen check runs in the background and reuses a recent capability report instead of repeating the full handshake. Reported by @aakashsethi20.
