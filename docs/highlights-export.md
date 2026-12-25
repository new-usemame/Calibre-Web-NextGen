# Export your highlights and notes

CWNG can give you every highlight and note on your account in one go, from all your books, wherever you made them: the web reader, a Kobo, or KOReader.

## Download a file

Open **Account** in the new UI and find **Highlights and notes**. **Download Markdown** gives you one readable document, grouped by book. **Download JSON** gives you the same highlights with all their details.

To export a single book, open it in the classic web reader and choose **Open annotations page**. That page offers Markdown, CSV and JSON.

## Bring highlights in

Under **Account ▸ Highlights and notes**, choose **Import highlights and notes**.

- **From a Kindle:** connect it over USB and choose the file `documents/My Clippings.txt`. The same file from KOReader or an Xteink reader works too.
- **From a Kobo:** connect it over USB and choose the file `.kobo/KoboReader.sqlite`. The `.kobo` folder is hidden, so your computer may have to show hidden files first.

Each highlight goes to its book and its place in the text. If a book isn't recognised, you choose it from your library. Importing the same file again adds only what is new.

## Fetch them from a script

`GET /api/v1/annotations` answers the same JSON. Sign in with HTTP Basic: your user name, and an **app password** from your account page. Your normal password works too, but an app password can be revoked on its own.

```bash
curl -u "alice:APP-PASSWORD" "https://books.example.com/api/v1/annotations"
```

```json
{
  "count": 1,
  "next_since": "2026-12-13T18:04:11.201934Z",
  "books": {
    "12": {
      "title": "Dune",
      "authors": ["Frank Herbert"],
      "series": "Dune",
      "series_index": 1.0,
      "uuid": "6c5e1b0a-..."
    }
  },
  "annotations": [
    {
      "annotation_id": "cwn-web-5f0c...",
      "book_id": 12,
      "deleted": false,
      "changed_at": "2026-12-13T17:58:40.112233Z",
      "highlighted_text": "Fear is the mind-killer.",
      "note_text": "Litany",
      "highlight_color": "yellow",
      "type": "highlight",
      "chapter_progress": 0.42,
      "pdf_page": null,
      "comic_page": null,
      "source": "webreader",
      "created_at": "2026-12-13T17:58:40.112233Z"
    }
  ]
}
```

`book_id` and `annotation_id` together identify a highlight. Any field can be `null`: a note about a whole book has no highlighted text, for example.

### Only what changed

Keep `next_since` from each answer and send it with the next request:

```bash
curl -u "alice:APP-PASSWORD" "https://books.example.com/api/v1/annotations?since=2026-12-13T18:04:11.201934Z"
```

You get the highlights that were added, edited or deleted since then. A deleted one comes as `"deleted": true` with only its ids and time, so your script knows what to remove.

- `next_since` reaches back a minute before the request, so a change that was being saved at that moment isn't missed. The same highlight can therefore come twice. Overwrite what you have and it does no harm.
- A highlight can also come again when only CWNG's own bookkeeping for it changed, such as its place in a replaced book file.
- `since` also takes a date (`2026-12-01`) or any ISO 8601 time. A time without a zone is UTC.

### What isn't in it

- When a book is deleted from the library, its highlights are deleted with it and aren't listed as deleted highlights. Run a full export now and then (leave out `since`) if you want to notice that.
- Books your account isn't allowed to see, and books you have hidden, are left out. If such a book becomes visible later, only a full export brings its older highlights.

### Other options

- `format=markdown` answers the Markdown document. With `since`, it holds only what was added or edited.
- `download=1` adds a file name, for saving from a browser.
