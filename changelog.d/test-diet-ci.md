### Changed

- **Faster checks on pull requests.** The browser test suite now runs on
  frontend pull requests, release tags and on demand rather than on every push
  to main, and it retries a failed test once instead of twice. A slow audit of which CI job
  runs each test now runs on main and release tags instead of every pull request.
