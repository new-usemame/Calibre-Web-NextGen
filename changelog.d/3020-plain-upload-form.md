### Fixed

- **Uploading from the classic interface no longer ends on a page of raw JSON.** When the browser sent the form without the upload window, it showed `{"location": "/tasks"}`. It now goes to the right page and shows any error there. (#3020)
