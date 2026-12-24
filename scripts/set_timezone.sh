#!/usr/bin/env bash
# set_timezone.sh LABEL: make the container's own clock files match TZ.
# TZ alone is enough for everything that reads it; the files are for what doesn't.
label="$1"
if [ -z "${TZ:-}" ]; then
  echo "[$label] TZ is not set; using UTC."
elif [ ! -f "/usr/share/zoneinfo/$TZ" ]; then
  echo "[$label] Unknown time zone '$TZ'; using UTC."
elif [ "$(id -u)" != "0" ]; then
  # Started as an ordinary user, who can't write /etc and doesn't need to (#3212).
  echo "[$label] Using time zone $TZ."
elif ln -sfn "/usr/share/zoneinfo/$TZ" /etc/localtime && echo "$TZ" > /etc/timezone; then
  echo "[$label] Time zone set to $TZ."
else
  echo "[$label] WARN: could not write /etc/localtime and /etc/timezone; programs that read TZ still use $TZ." >&2
fi
