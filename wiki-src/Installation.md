# Installation

Calibre-Web-NextGen ships as a single Docker image:

```
ghcr.io/new-usemame/calibre-web-nextgen:latest
```

NextGen can use your existing Calibre-Web-Automated (CWA) volumes and migrates their databases on startup. Stop CWA and back up its mounted volumes before switching.

For the shortest possible path, see **[[Quick Start]]**. Coming from another image? See **[[Migrating]]**.

---

## Not using a terminal? Pick your platform

Every guide covers both a **fresh install** and **switching from stock CWA**, and tells you how to **update** later on that platform (on most NAS GUIs a "restart" does **not** pull a new image, so you have to re-pull; each guide shows exactly how).

| You run Docker through… | Guide |
|---|---|
| **Synology** (Container Manager / DSM 7.2+) | [[Install on Synology]] |
| **Unraid** (Docker tab) | [[Install on Unraid]] |
| **Portainer** (Stacks) | [[Install with Portainer]] |
| **TrueNAS SCALE** (Apps) | [[Install on TrueNAS SCALE]] |
| **QNAP** (Container Station) | [[Install on QNAP]] |
| **Dockge** (compose stacks) | [[Install with Dockge]] |
| **A terminal / `docker compose`** | [[Install with Docker Compose]] |

---

{{repo:README.md#full-docker-compose-setup|heading}}

{{repo:docs/runtime-paths.md#runtime-path-overrides-for-packagers|heading}}

{{repo:README.md#nixos|heading}}

**Next:** **[[First Run]]** → **[[Updating]]**.
