# Install / switch with `docker compose` (command line)

The baseline path, on any machine with Docker installed. If switching from CWA, stop it
and back up its mounted volumes first. See [Returning to CWA](../../README.md#returning-to-cwa).

## Fresh install

1. Create a folder and save the README's [canonical Docker Compose block](../../README.md#full-docker-compose-setup)
   as `docker-compose.yml`. That block is the single source of truth; adjust its volume paths,
   `PUID`/`PGID` (run `id` to see yours), and `TZ`.
2. Start it:

   ```bash
   docker compose up -d
   ```
3. Open `http://<host>:8083` and log in.

The screenshots below come from that exact flow on a real Docker host. The test used a fresh
empty volume set and host port `8105`; your normal URL will use the host port in your compose file.

![The real NextGen login page after a fresh-volume Docker Compose start](images/verified/01-login.jpeg)

![The empty library after the documented first login](images/verified/02-library.jpeg)

![The redesigned library after choosing Try the new UI](images/verified/03-new-ui.jpeg)

## Switching from stock CWA

In your existing `docker-compose.yml`, change only the image line:

```diff
- image: crocodilestick/calibre-web-automated:latest
+ image: ghcr.io/new-usemame/calibre-web-nextgen:latest
```

Keep the same `volumes` (so `/config` and `/calibre-library` point at your existing data),
then:

```bash
docker compose pull
docker compose up -d
```

Your library, users and Read checkmarks carry over. NextGen migrates the mounted databases
on startup. Follow [Returning to CWA](../../README.md#returning-to-cwa) to restore your backup.

## Updating later

```bash
docker compose pull && docker compose up -d
```

`pull` fetches the newest `:latest` image; `up -d` recreates the container with your data
intact. (`restart` alone does **not** pull a new image.)

---

**Your setup might differ.** If a step doesn't match what you see, or if sync / auto-ingest
isn't working after you switch, we'll help you through it:

- **Open an issue** (best for tracking): https://github.com/new-usemame/Calibre-Web-NextGen/issues
- **Ask on Discord** (faster back-and-forth): https://discord.gg/B8NXZmcp32

Include your platform and what you ran, and we'll help you sort it out.
