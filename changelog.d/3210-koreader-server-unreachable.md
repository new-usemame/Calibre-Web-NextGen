### Fixed

- **KOReader no longer freezes when your server can't be reached.** With the server off or the VPN down, every request of a sync waited for its own timeout, which could hold the screen for half a minute or more at startup and after waking. The CWNG plugin now stops at the first request that gets no answer and waits before trying again: a few seconds at first, up to ten minutes. "Sync now" and other things you tap still try right away. Update the plugin in KOReader to get this. (#3210)
