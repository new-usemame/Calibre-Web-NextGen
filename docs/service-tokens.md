# Service tokens: let an invitation service manage accounts

A service token lets another program create and look after reader accounts for you. The usual reason is an invitation manager such as [Wizarr](https://docs.wizarr.dev/): you send someone an invitation link, they pick their own username and password, and the service creates the account here. Public registration can stay off.

A service token is not an account. It doesn't sign in as you or as any other user, and it can only do the few things listed below. Only the token's SHA-256 is stored, so the token itself can't be recovered. If it leaks, revoke it and make a new one.

## Make a token

1. Sign in as an administrator and open **Admin** in the new UI.
2. Scroll to **Service tokens**, give the token a label (for example `Wizarr`) and choose **Create token**.
3. Copy the token. It starts with `cwng_st_` and is shown only once. It stays on screen until you leave the page.
4. Paste it into the service. The service sends it on every request as:

   ```
   Authorization: Bearer cwng_st_...
   ```

The same list shows when each token was created and last used. **Revoke** cuts a token off immediately.

## Let a token manage trusted accounts

By default a token can't see accounts that can upload, edit or delete books. If you give one of your invited readers such a right, the service loses sight of them: it can't reset their password or remove them when their access ends.

To allow it, tick **Upload books**, **Edit metadata** or **Delete books** when you create the token, or choose **Change roles** on a token you already have. The token itself stays the same, so nothing changes in the service, and the new choice counts from its next request. Unticking a role hides accounts that have it from the token again.

A token only reaches an account when every such right the account has is ticked. With only **Upload books** ticked, an account that can upload and delete books stays hidden.

Tick only what you need. **Whoever holds the token can sign in as any account it manages, so with Delete books ticked, a leaked token can delete books.**

## What a token can do

Every token has the `users:provision` scope, which allows exactly these requests:

| Request | What it does |
|---|---|
| `GET /api/v1/admin/users` | List accounts |
| `POST /api/v1/admin/users` | Create an account with a password the invitee chose |
| `POST /api/v1/admin/users/<id>` | Change an account's email, roles, language or password |
| `POST /api/v1/admin/users/<id>/delete` | Delete an account and everything stored for it |
| `POST /api/v1/admin/users/<id>/reset-password` | Email the user a new random password (needs mail set up) |

Passwords set through a token go through the same password rules as everywhere else.

## What a token can't do

- **Reach the Guest account or a trusted account.** A trusted account is one with the `admin`, `upload`, `edit` or `delete_books` role, or one whose book requests are approved automatically. You can allow `upload`, `edit` and `delete_books` for a token, but never the others. Trusted accounts are left out of the list, and changing, resetting or deleting one answers `404`. Their usernames and email addresses are still taken, so trying to create an account with one answers `400`.
- **Grant those roles.** Asking for any of the four answers `403`. If your default role for new users includes one, an account made with a token is created without it. Roles you allowed for the token are the exception: it can grant those.
- **Use anything else.** Books, shelves, settings, other admin pages, and making or revoking tokens all refuse a token.
- **Fall back to something else.** A wrong or revoked token answers `401`. It is never treated as a guest visit or as a session the same client might also have.

Because a service sets the passwords of the accounts it manages, whoever holds the token can sign in as any of them and do what they can do. Keep it as safe as a password.

## Log

Every request that carries a token writes one line to the log, with the token's label, the request, the result, and what it did or why it was refused:

```
INFO  service token 'Wizarr': POST /api/v1/admin/users -> 201 (created user 'sam')
WARN  service token 'Wizarr': POST /api/v1/admin/users/1 -> 404 (tried to reach a hidden account (id 1); not_found)
```

Line breaks and other control characters in a request are written as escapes such as `\n`, so a request always takes one line. When an account a token creates or updates can upload, edit or delete books, the line says so, for example `(created user 'sam', roles: upload)`. Refusals are logged as warnings. A stolen token, or a service trying more than it should, shows up there.

## Before you connect a service: roles for new users

An account created without roles gets your **default settings for new users**, under **Admin → Library and display** (in the classic interface **Edit UI Configuration → Default Settings for New Users**). On a new install that default allows nothing, not even reading, so an invited user could sign in and see an empty library.

Either tick the defaults you want there (usually **Allow Downloads** and **Allow eBook Viewer**), or have the service send the roles with each new account, as the examples below do.

## Example: an invitee chooses their own password

The service collects the username and password on its invitation page, then creates the account:

```bash
curl -X POST https://books.example.com/api/v1/admin/users \
  -H "Authorization: Bearer cwng_st_..." \
  -H "Content-Type: application/json" \
  -d '{"name": "sam", "password": "Their-own-pw-1!", "email": "sam@example.com",
       "roles": {"viewer": true, "download": true}}'
```

The answer is `201` with the new account, including its `id`. If the invitee later picks a new password through the service:

```bash
curl -X POST https://books.example.com/api/v1/admin/users/7 \
  -H "Authorization: Bearer cwng_st_..." \
  -H "Content-Type: application/json" \
  -d '{"password": "Their-new-pw-2!"}'
```

Errors come back as JSON with a code and a readable message. A password that breaks your password rules, or a username or email that is already taken, answers `400` with `{"error": {"code": "invalid_request", "message": "This username is already taken"}}` or similar.

## For service developers

- Send the token as a Bearer header. No session, cookie or CSRF token is needed.
- Values that don't start with `cwng_st_` are ignored, so a reverse proxy that forwards its own Bearer token on browser requests (oauth2-proxy, for example) keeps working as before.
- Account ids are numbers. Use the list to match a username to its id.
- More scopes may be added later. A token only ever gets the scopes it was made with.
