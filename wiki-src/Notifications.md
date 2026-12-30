# Notifications

CWNG can tell you when something happens in your library: on your phone through [ntfy](https://ntfy.sh), in a Discord channel, or in a program of your own. *(since v4.1.123)*

Go to **Account → Notifications → Set up notifications**. Admins always have it. Readers get it once an admin turns on **Let readers set up notifications** under **Admin → Server settings → Accounts**.

## On your phone, with ntfy

1. Install the ntfy app ([Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy), [iPhone](https://apps.apple.com/app/ntfy/id1625396347)).
2. In CWNG, press **Set up notifications**. The address is filled in with a topic nobody can guess.
3. In the ntfy app, subscribe to that topic.
4. Choose what you want to hear about and press **Save and send a test**.

Your own ntfy server works too: enter its address with the topic at the end, such as `http://192.168.1.5:8080/books`. If it needs a sign-in, make an access token in ntfy and enter that.

## In Discord

Make a webhook in the channel's settings, choose **Discord or another program**, and paste its address.

## What you can be told about

| | |
|---|---|
| Your own reading | you start, finish or rate a book, or one is added to a shelf of yours. It doesn't matter where: Kobo, KOReader, the web reader or the app. |
| Your requests | a book you asked for arrives |
| The server (admins) | a book is added, a file can't be imported, a request waits for approval |

New books are reported once no more are coming in, so an import of 200 books is one message on your phone.

## In your own program

Choose **Discord or another program** and enter an address that accepts a POST. You get one call for each book:

```json
{
  "event": "finished",
  "time": "2026-12-30T15:53:20Z",
  "user": "sam",
  "book": {
    "id": 22,
    "title": "A Wizard of Earthsea",
    "authors": ["Ursula K. Le Guin"],
    "series": "Earthsea",
    "series_index": 1.0,
    "identifiers": {"isbn": "9780547773742"},
    "url": "https://books.example.com/app/book/22"
  },
  "title": "Book finished",
  "message": "A Wizard of Earthsea · Ursula K. Le Guin",
  "url": "https://books.example.com/app/book/22"
}
```

| `event` | also has |
|---|---|
| `started`, `finished` | |
| `rated` | `rating`, 0.5 to 5 |
| `shelf_added` | `shelf`, its name |
| `request_arrived` | `request`, the title as it was asked for |
| `book_added` | |
| `import_failed` | `file` and `reason`; `book` is null |
| `request_waiting` | `request` and `requested_by`; `book` is null |
| `test` | `book` is null |

- Any answer from 200 to 299 counts as received. If your program can't be reached or answers 5xx, CWNG tries twice more, after 15 seconds and after 2 minutes. The page shows what went wrong.
- An access token is sent as `Authorization: Bearer <token>`.
- Redirects are not followed. Enter the final address.
- What is waiting to be sent is lost when CWNG restarts.
- `title` and `message` are in the language of the account. Use `event` in a script.
