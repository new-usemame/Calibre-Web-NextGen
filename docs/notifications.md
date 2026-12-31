# Notifications

In **Account → Notifications**, add an ntfy topic or a JSON webhook and choose
what to send. An admin must allow notifications for readers first. Each account
can have up to ten addresses, including those set in a file.

## Load addresses at startup

Set `NOTIFICATIONS_FILE` to a YAML or JSON file inside the server. For example,
save this as `notifications.yaml`:

```yaml
notifications:
  - id: phone
    account: anna
    url: https://ntfy.example.org/books
    kind: ntfy
    token_file: /run/secrets/ntfy-token
    events: [finished, rated, book_added, import_failed]
    link_base: https://books.example.org
    enabled: true
```

Keep each `id` unique and stable. It identifies the address across restarts
and stays off the account page. Use the sign-in name for `account`. If the
account doesn't exist yet, CWNG checks again every 30 seconds. A new address
starts with events from then on.

- Personal events are `started`, `finished`, `rated`, `shelf_added` and
  `request_arrived`.
- Only admins receive `book_added`, `import_failed` and `request_waiting`.
  CWNG logs a warning and skips those events for other accounts.
- Use `kind: ntfy` for a single topic or `kind: json` for a webhook. If omitted,
  hosts starting with `ntfy.` use ntfy and other hosts use JSON.
- `link_base` is the optional library address to open from a message.
  `enabled` defaults to true.

## Compose and a secret file

Put the access token alone on the first line of a file called `ntfy-token`.
Keep it outside version control. Add these settings to the existing service:

```yaml
services:
  cwng:
    environment:
      NOTIFICATIONS_FILE: /etc/cwng/notifications.yaml
    volumes:
      - ./notifications.yaml:/etc/cwng/notifications.yaml:ro
    secrets:
      - ntfy-token
secrets:
  ntfy-token:
    file: ./ntfy-token
```

You can use `token` instead of `token_file`, or omit both for an address
that needs no token. The token is stored in the application database and
never shown on the account page.

Restart after changing the file or secret. Readers can send a test to a
managed address. To change or disable it, edit the file. Removing an entry
removes its address at the next start. Use `notifications: []` to remove all
managed addresses. A missing or invalid file leaves existing addresses alone.
Removing the environment variable keeps the addresses and makes them editable
on the page. Addresses added on the page stay separate, even at the same URL,
so listing the same destination twice can send two messages.
