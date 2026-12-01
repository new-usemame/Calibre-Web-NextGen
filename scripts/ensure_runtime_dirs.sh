#!/usr/bin/env bash
# Prepare writable runtime directories without trying to change ownership when
# the container was explicitly started as an arbitrary non-root UID.
set -euo pipefail

if [ "$#" -eq 0 ]; then
  exit 0
fi

uid="$(id -u)"
if [ "$uid" = "0" ]; then
  for dir in "$@"; do
    # Preserve the normal LinuxServer image ownership contract.
    if install_err="$(install -d -o abc -g abc "$dir" 2>&1)"; then
      continue
    fi
    # Root cannot create or chown on every filesystem: an NFS export with root
    # squash maps root to an unprivileged user, so `install` is refused even
    # though the app user (PUID/PGID) can write there. Accept the directory when
    # the app user can create it or already owns a usable one, and only fail when
    # it cannot.
    echo "[cwa-init] could not create or chown ${dir} as root (NFS root squash?); retrying as the app user"
    if cwa-as-abc mkdir -p -- "$dir" \
        && cwa-as-abc test -d "$dir" -a -w "$dir" -a -x "$dir"; then
      continue
    fi
    [ -z "$install_err" ] || echo "$install_err" >&2
    echo "[cwa-init] ERROR: ${dir} is not writable by the app user either" >&2
    exit 1
  done
else
  echo "[cwa-init] running as uid ${uid} (not root); creating runtime directories with current ownership"
  for dir in "$@"; do
    mkdir -p -- "$dir"
  done
fi
