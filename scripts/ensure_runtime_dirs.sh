#!/usr/bin/env bash
# Prepare writable runtime directories without trying to change ownership when
# the container was explicitly started as an arbitrary non-root UID.
set -euo pipefail

if [ "$#" -eq 0 ]; then
  exit 0
fi

app_user_can_use() {
  cwa-as-abc test -d "$1" -a -w "$1" -a -x "$1"
}

ensure_as_app_user() {
  cwa-as-abc mkdir -p -- "$1" && app_user_can_use "$1"
}

uid="$(id -u)"
network_share_mode="${NETWORK_SHARE_MODE:-}"
prefer_app_user=false
case "${network_share_mode,,}" in
  true|1|yes|on) prefer_app_user=true ;;
esac

if [ "$uid" = "0" ]; then
  for dir in "$@"; do
    # On a root-squashed share install may create the directory before failing
    # to set ownership. Let the app user create it when possible.
    if "$prefer_app_user" && ensure_as_app_user "$dir" 2>/dev/null; then
      continue
    fi
    # Preserve root creation when the app user cannot create the directory.
    if install_err="$(install -d -o abc -g abc "$dir" 2>&1)" \
        && { ! "$prefer_app_user" || app_user_can_use "$dir"; }; then
      continue
    fi
    # Root cannot create or chown on every filesystem: an NFS export with root
    # squash maps root to an unprivileged user, so `install` is refused even
    # though the app user (PUID/PGID) can write there. Accept the directory when
    # the app user can create it or already owns a usable one, and only fail when
    # it cannot.
    echo "[cwa-init] could not prepare ${dir} as root for the app user; retrying as the app user"
    if ensure_as_app_user "$dir"; then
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
