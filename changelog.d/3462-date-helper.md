### Fixed

- **Dates in the new UI follow your region.** With the interface in English, a browser set to the UK, Australia or New Zealand now shows "5 Dec 2026" instead of the US "Dec 5, 2026", and so does a browser in another language: English in a German or Dutch browser reads "5 Dec 2026, 16:28". Every page writes dates the same way now; before, some followed the interface language and others the browser. There is nothing to set, and your data doesn't change (#3462).
