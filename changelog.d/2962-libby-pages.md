### Fixed

- **Libby opens on Kobos that sync with CWNG.** Opening the Libby section on a Kobo with linked library cards showed "Network Error", because CWNG did not pass those requests on to Kobo. It now does when "Proxy unknown requests to Kobo Store" is on. Reported by @Duckbilled, with help from @sgreadly. (#2962)
