#!/usr/bin/env bash
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
#
# Watches the ingest folder and imports every book that lands in it.

# shellcheck source=_common.sh
. "$(dirname "${BASH_SOURCE[0]}")/_common.sh"

# The service shell starts as root and cwa-as-abc changes only uid/gid, not
# HOME. Point every Calibre child at the abc-owned, plugin-free runtime config
# prepared by cwa-init rather than root's unwritable default.
export CALIBRE_CONFIG_DIRECTORY="${CALIBRE_CONFIG_DIRECTORY:-$CWA_CONFIG_DIR/.config/calibre-runtime}"

# CWA_INGEST_FOLDER is the public path override. WATCH_FOLDER remains a
# backwards-compatible service-local override only when the public knob is
# genuinely unset; unlike a command substitution it cannot hide a resolver
# failure because the resolver is still mandatory on the normal path.
CWA_APP_PATHS="${CWA_APP_PATHS:-$CWA_SCRIPTS/app_paths.py}"
if [ "${CWA_INGEST_FOLDER+x}" = "x" ] || [ -z "${WATCH_FOLDER:-}" ]; then
        if ! WATCH_FOLDER="$("$CWA_PYTHON" "${CWA_APP_PATHS}" ingest_folder)"; then
                echo "[cwa-ingest-service] ERROR: runtime ingest path resolver failed; refusing to start a watcher"
                exit 1
        fi
fi
case "$WATCH_FOLDER" in
        ""|"/"|*$'\n'*|*$'\r'*|*/../*|*/..)
                echo "[cwa-ingest-service] ERROR: runtime ingest path resolver returned an unsafe path; refusing to start a watcher"
                exit 1 ;;
        /*) ;;
        *)
                echo "[cwa-ingest-service] ERROR: runtime ingest path resolver returned a non-absolute path; refusing to start a watcher"
                exit 1 ;;
esac
echo "[cwa-ingest-service] Watching folder: $WATCH_FOLDER"

# Internal lifecycle state is initialized before the consumer function uses it.
SHUTDOWN_PENDING=0

# Persistent retry state. Each physical row is one path. As before, this
# line-oriented format cannot represent a path containing a newline.
QUEUE_FILE="${CWA_INGEST_RETRY_QUEUE:-$CWA_CONFIG_DIR/cwa_ingest_retry_queue}"
# Only busy inputs get timer retries. Other failures keep the existing startup
# and successful-ingest triggers. A restart reclassifies the durable queue.
declare -A BUSY_RETRY_PATHS=()

cleanup_queue_transaction_temps() {
        "$CWA_PYTHON" - "$QUEUE_FILE" <<'PY'
import glob
import os
import sys

queue = os.path.abspath(sys.argv[1])
for pattern in (queue + ".tmp.*", queue + ".trim.*"):
    for candidate in glob.glob(pattern):
        try:
            os.unlink(candidate)
        except FileNotFoundError:
            pass
PY
}

commit_queue_transaction() {
        local staged_queue="$1"
        local injected_failure="${2:-}"
        "$CWA_PYTHON" - "$QUEUE_FILE" "$staged_queue" "$injected_failure" <<'PY'
import os
import stat
import sys

target, staged = map(os.path.abspath, sys.argv[1:3])
injected_failure = sys.argv[3]
replaced = False
try:
    target_stat = os.stat(target, follow_symlinks=False)
    os.chmod(staged, stat.S_IMODE(target_stat.st_mode), follow_symlinks=False)
    staged_stat = os.stat(staged, follow_symlinks=False)
    if (staged_stat.st_uid, staged_stat.st_gid) != (target_stat.st_uid, target_stat.st_gid):
        os.chown(staged, target_stat.st_uid, target_stat.st_gid, follow_symlinks=False)
    with open(staged, "rb") as stream:
        os.fsync(stream.fileno())
    os.replace(staged, target)
    replaced = True
    if injected_failure == "after-replace":
        raise OSError("injected directory fsync failure")
    directory_fd = os.open(os.path.dirname(target), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
except Exception as error:
    phase = "after replacement" if replaced else "before replacement"
    print(f"queue commit failed {phase}: {error}", file=sys.stderr)
    raise SystemExit(3 if replaced else 2)
PY
}

report_queue_commit_failure() {
        local status="$1"
        local operation="$2"
        if [ "$status" -eq 3 ]; then
                echo "[cwa-ingest-service] ERROR: retry queue $operation replacement installed, but directory durability confirmation failed; crash durability is uncertain" >&2
        else
                echo "[cwa-ingest-service] ERROR: retry queue $operation failed before replacement; original preserved" >&2
        fi
}

cleanup_queue_transaction_temps || {
        echo "[cwa-ingest-service] ERROR: could not clean abandoned retry queue transactions"
        exit 1
}
if ! touch "$QUEUE_FILE"; then
        echo "[cwa-ingest-service] ERROR: could not initialize persistent ingest state"
        exit 1
fi

# Create status file for basic status tracking (persistent across restarts)
STATUS_FILE="${CWA_INGEST_STATUS_FILE:-$CWA_CONFIG_DIR/cwa_ingest_status}"
echo "idle" > "$STATUS_FILE"

# Ensure failed backup directory exists. cwa-init has already refused an unsafe
# CWA_PROCESSED_BOOKS_DIR, so a failure here only means failed files are not kept.
FAILED_BOOKS_DIR=""
if PROCESSED_BOOKS_DIR="$("$CWA_PYTHON" "${CWA_APP_PATHS}" processed_books_dir 2>/dev/null)"; then
        case "$PROCESSED_BOOKS_DIR" in
                ""|"/"|*$'\n'*|*$'\r'*|*/../*|*/..|[!/]*) ;;
                *) FAILED_BOOKS_DIR="$PROCESSED_BOOKS_DIR/failed" ;;
        esac
fi
if [ -n "$FAILED_BOOKS_DIR" ]; then
        mkdir -p "$FAILED_BOOKS_DIR" 2>/dev/null || true
else
        echo "[cwa-ingest-service] WARN: could not resolve the processed books folder; failed files will not be kept"
fi

# Treat cwa.db as untrusted at the shell boundary. SQLite affinity does not
# guarantee that an existing INTEGER column contains digits, and Bash
# recursively evaluates variable contents inside arithmetic expressions. Keep
# this validator free of arithmetic so a DB value cannot be interpreted before
# it has been reduced to canonical decimal digits. Leading zeroes are stripped
# as well, preventing otherwise-valid values such as 08 from acquiring Bash's
# octal semantics. The caller supplies the setting's documented schema default.
non_negative_integer_or_default() {
    local value="$1"
    local default_value="$2"

    case "$value" in
        ""|*[!0-9]*)
            value="$default_value"
            ;;
        *)
            while [ "${#value}" -gt 1 ] && [ "${value:0:1}" = "0" ]; do
                value="${value#0}"
            done
            ;;
    esac

    printf '%s\n' "$value"
}

# Function to get timeout from database
get_timeout_from_db() {
    local timeout_minutes
    # Try sqlite3 first, fallback to Python if not available
    if command -v sqlite3 >/dev/null 2>&1; then
        timeout_minutes=$(sqlite3 "$CWA_CONFIG_DIR/cwa.db" "SELECT ingest_timeout_minutes FROM cwa_settings LIMIT 1;" 2>/dev/null || echo "15")
    else
        # Fallback to Python
        timeout_minutes=$("$CWA_PYTHON" -c "
import sqlite3, sys
try:
    conn = sqlite3.connect(sys.argv[1])
    cursor = conn.cursor()
    cursor.execute('SELECT ingest_timeout_minutes FROM cwa_settings LIMIT 1')
    result = cursor.fetchone()
    conn.close()
    print(result[0] if result else 15)
except:
    print(15)
" "$CWA_CONFIG_DIR/cwa.db" 2>/dev/null || echo "15")
    fi
    timeout_minutes=$(non_negative_integer_or_default "$timeout_minutes" 15)
    printf '%s\n' "$((timeout_minutes * 60))"  # Convert to seconds
}

# Tunables (override via env)
STABLE_CHECKS=${CWA_INGEST_STABLE_CHECKS:-6}
STABLE_CONSEC_MATCH=${CWA_INGEST_STABLE_CONSEC_MATCH:-6}
STABLE_INTERVAL=${CWA_INGEST_STABLE_INTERVAL:-0.5}
MAX_QUEUE_SIZE=${CWA_INGEST_MAX_QUEUE_SIZE:-50}
SUPPORTED_EXT_REGEX='(epub|mobi|azw3|azw|azw4|pdf|txt|rtf|cbz|cbr|cb7|cbc|fb2|fbz|docx|html|htmlz|lit|lrf|odt|prc|pdb|pml|rb|snb|tcr|txtz|kepub|m4b|m4a|mp4|acsm|lcpl|chm|djvu|kfx|kfx-zip)$'
TEMP_SUFFIXES='crdownload download part uploading'
# Extensions the admin added in the settings (#3246), as ",physical,print,".
EXTRA_INGEST_FORMATS=","
load_extra_ingest_formats() {
        local formats
        # A cwa.db that is busy or from an older version keeps the last known list.
        if command -v sqlite3 >/dev/null 2>&1; then
                formats=$(sqlite3 -cmd ".timeout 2000" "$CWA_CONFIG_DIR/cwa.db" "SELECT auto_ingest_extra_formats || CASE WHEN auto_ingest_unpack_archives THEN ',zip,rar,7z' ELSE '' END FROM cwa_settings LIMIT 1;" 2>/dev/null) || return 0
        else
                formats=$("$CWA_PYTHON" -c "
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
print(conn.execute('''SELECT auto_ingest_extra_formats || CASE WHEN auto_ingest_unpack_archives THEN ',zip,rar,7z' ELSE '' END FROM cwa_settings LIMIT 1''').fetchone()[0])
" "$CWA_CONFIG_DIR/cwa.db" 2>/dev/null) || return 0
        fi
        EXTRA_INGEST_FORMATS=",$formats,"
}

has_ingest_extension() {
        local name="${1##*/}"
        name="${name,,}"
        [[ "$name" =~ $SUPPORTED_EXT_REGEX ]] && return 0
        [[ "$name" == *.* ]] && [[ "$EXTRA_INGEST_FORMATS" == *",${name##*.},"* ]]
}
PROCESSING_DIR="${CWA_INGEST_PROCESSING_DIR:-/tmp/cwa_ingest_processing}"
RECENT_DIR="${CWA_INGEST_RECENT_DIR:-/tmp/cwa_ingest_recent}"
RECENT_EVENT_TTL="${CWA_INGEST_RECENT_EVENT_TTL:-120}"
INGEST_BATCH_DIRTY_FILE="${CWA_INGEST_BATCH_DIRTY_FILE:-$CWA_CONFIG_DIR/cwa_ingest_batch_dirty}"
INGEST_BATCH_LAST_SUCCESS_FILE="${CWA_INGEST_BATCH_LAST_SUCCESS_FILE:-/tmp/cwa_ingest_batch_last_success}"
INGEST_BATCH_QUIET_SECONDS="${CWA_INGEST_BATCH_QUIET_SECONDS:-5}"
mkdir -p "$PROCESSING_DIR" "$RECENT_DIR"
get_stale_temp_minutes_from_db() {
        local minutes
        if command -v sqlite3 >/dev/null 2>&1; then
                minutes=$(sqlite3 "$CWA_CONFIG_DIR/cwa.db" "SELECT ingest_stale_temp_minutes FROM cwa_settings LIMIT 1;" 2>/dev/null || echo "120")
        else
                minutes=$("$CWA_PYTHON" -c "
import sqlite3, sys
try:
    conn = sqlite3.connect(sys.argv[1])
    cursor = conn.cursor()
    cursor.execute('SELECT ingest_stale_temp_minutes FROM cwa_settings LIMIT 1')
    result = cursor.fetchone()
    conn.close()
    print(result[0] if result else 120)
except:
    print(120)
" "$CWA_CONFIG_DIR/cwa.db" 2>/dev/null || echo "120")
        fi
        non_negative_integer_or_default "$minutes" 120
}

get_stale_temp_interval_from_db() {
        local seconds
        if command -v sqlite3 >/dev/null 2>&1; then
                seconds=$(sqlite3 "$CWA_CONFIG_DIR/cwa.db" "SELECT ingest_stale_temp_interval FROM cwa_settings LIMIT 1;" 2>/dev/null || echo "600")
        else
                seconds=$("$CWA_PYTHON" -c "
import sqlite3, sys
try:
    conn = sqlite3.connect(sys.argv[1])
    cursor = conn.cursor()
    cursor.execute('SELECT ingest_stale_temp_interval FROM cwa_settings LIMIT 1')
    result = cursor.fetchone()
    conn.close()
    print(result[0] if result else 600)
except:
    print(600)
" "$CWA_CONFIG_DIR/cwa.db" 2>/dev/null || echo "600")
        fi
        non_negative_integer_or_default "$seconds" 600
}

wait_for_stable_file() {
        local file="$1" last_size="" same_count=0 i sz
        for (( i=0; i<STABLE_CHECKS; i++ )); do
                [ -f "$file" ] || return 1
                sz=$(stat -c %s "$file" 2>/dev/null || stat -f %z "$file" 2>/dev/null || echo "")
                [ -n "$sz" ] || return 1
                if [ "$sz" = "$last_size" ]; then
                        same_count=$((same_count+1))
                        if [ $same_count -ge $((STABLE_CONSEC_MATCH-1)) ]; then
                                return 0
                        fi
                else
                        same_count=0
                        last_size="$sz"
                fi
                sleep "$STABLE_INTERVAL"
        done
        # Exhausted every check without the configured run of identical sizes.
        # The startup sweep leaves the file for the watcher's future
        # close_write. A hardlink CREATE has no later close_write at this path,
        # so its special event path simply declines this event and leaves the
        # source untouched. Production defaults require 2.5 s of unchanged
        # size (six samples, five equal intervals).
        return 1
}

# Nothing has written to the file, or put it here, for a minute. A backlog found
# at startup is made of these, and watching each one's size for 2.5 s adds up to
# hours over thousands of books (#2907).
is_settled_file() {
        local file="$1" changed now
        changed=$(stat -c '%Y %Z' "$file" 2>/dev/null || stat -f '%m %c' "$file" 2>/dev/null) || return 1
        now=$(date +%s)
        [ -n "$changed" ] && [ $((now - ${changed% *})) -ge 60 ] && [ $((now - ${changed#* })) -ge 60 ]
}

retry_path_is_representable() {
        [[ "$1" != *$'\n'* ]]
}

report_unqueueable_retry_path() {
        # Escape the name too: it must not create misleading extra log lines.
        printf '[cwa-ingest-service] ERROR: cannot safely queue a path containing a newline; source retained. Rename it to retry, or retry on restart: %q\n' "$1" >&2
}

append_retry_entry_to_file() {
        local destination="$1"
        local path="$2"
        if ! retry_path_is_representable "$path"; then
                report_unqueueable_retry_path "$path"
                return 1
        fi
        printf '%s\n' "$path" >> "$destination"
}

queue_retry_file() {
        local path="$1"
        local injected_failure="${2:-}"
        local temp_queue trim_queue queue_size commit_status

        # Keep the existing durable line format, but never admit a path that
        # would later be split into unrelated file entries. Do this before grep
        # (which interprets a newline as a second pattern) or staging writes.
        if ! retry_path_is_representable "$path"; then
                report_unqueueable_retry_path "$path"
                return 1
        fi
        if grep -Fqx -- "$path" "$QUEUE_FILE" 2>/dev/null; then
                return 0
        fi

        if ! temp_queue=$(mktemp "${QUEUE_FILE}.tmp.XXXXXX"); then
                echo "[cwa-ingest-service] ERROR: could not create retry queue transaction" >&2
                return 1
        fi
        if ! cat "$QUEUE_FILE" > "$temp_queue" \
                || ! append_retry_entry_to_file "$temp_queue" "$path"; then
                echo "[cwa-ingest-service] ERROR: could not stage retry queue update; original preserved" >&2
                rm -f "$temp_queue" 2>/dev/null || true
                return 1
        fi

        queue_size=$(wc -l < "$temp_queue" 2>/dev/null || echo 0)
        if [ "$queue_size" -gt "$MAX_QUEUE_SIZE" ]; then
                echo "[cwa-ingest-service] Queue size ($queue_size) exceeds maximum ($MAX_QUEUE_SIZE), removing oldest entries"
                if ! trim_queue=$(mktemp "${QUEUE_FILE}.trim.XXXXXX") \
                        || ! tail -n "$MAX_QUEUE_SIZE" "$temp_queue" > "$trim_queue" \
                        || ! mv -f -- "$trim_queue" "$temp_queue"; then
                        echo "[cwa-ingest-service] ERROR: could not trim retry queue; original preserved" >&2
                        rm -f "$temp_queue" "${trim_queue:-}" 2>/dev/null || true
                        return 1
                fi
        fi

        if commit_queue_transaction "$temp_queue" "$injected_failure"; then
                :
        else
                commit_status=$?
                report_queue_commit_failure "$commit_status" "update"
                rm -f "$temp_queue" 2>/dev/null || true
                return 1
        fi
}

consume_ingest_events() {
        # Retry in the same consumer that writes the queue. A background
        # drain could race its durable read/replace transaction with an event.
        local interval pending="" fragment line events filepath read_status
        # Polling events are newline-delimited. Native inotify emits NUL records
        # so a newline in a directory name cannot turn into a different path.
        local delimiter="${1-$'\n'}"
        interval=$(non_negative_integer_or_default "$INGEST_BATCH_QUIET_SECONDS" 5)
        [ "$interval" -ge 1 ] || interval=1
        local next_retry=$((SECONDS + interval))
        while true; do
                if [ "$SECONDS" -ge "$next_retry" ]; then
                        process_retry_queue busy-only < /dev/null
                        next_retry=$((SECONDS + interval))
                fi
                sweep_created_directories < /dev/null
                fragment=""
                if IFS= read -r -d "$delimiter" -t "$interval" fragment; then
                        line="${pending}${fragment}"
                        pending=""
                        events="${line%% *}"
                        filepath="${line#* }"
                        # The polling producer emits file events only. Do not
                        # allow its legacy line framing to initiate a directory
                        # sweep via an embedded newline in a filename.
                        if [ -n "$delimiter" ] && [[ ",$events," == *",ISDIR,"* ]]; then
                                continue
                        fi
                        handle_event "$filepath" "$events"
                else
                        read_status=$?
                        [ "$SHUTDOWN_PENDING" = "0" ] || return 0
                        # Bash consumes partial bytes on timeout. Preserve
                        # them until the watcher finishes the same event line.
                        pending="${pending}${fragment}"
                        if [ "$read_status" -gt 128 ]; then
                                process_retry_queue busy-only < /dev/null
                                next_retry=$((SECONDS + interval))
                        else
                                return 0
                        fi
                fi
        done
}

run_fallback() {
        echo "[cwa-ingest-service] Falling back to polling watcher" >&2
        cwa_run_as "$CWA_PYTHON" "$CWA_SCRIPTS/watch_fallback.py" --path "$WATCH_FOLDER" --interval 5 |
        {
                # Drain anything a previous run left queued (#1360). No startup
                # sweep here: watch_fallback.py walks the whole tree on its
                # first pass, so pre-existing files already arrive as events.
                process_retry_queue < /dev/null
                consume_ingest_events
        }
}

cleanup_stale_temps() {
        # Skip if disabled or watch folder doesn't exist
        local minutes
        minutes=$(get_stale_temp_minutes_from_db)
        if [ -z "$minutes" ] || [ "$minutes" -le 0 ] || [ ! -d "$WATCH_FOLDER" ]; then
                return 0
        fi
        local deleted_any=0
        for suf in $TEMP_SUFFIXES; do
                if find "$WATCH_FOLDER" -type f -name "*.$suf" -mmin +"$minutes" -print -delete 2>/dev/null | grep -q .; then
                        deleted_any=1
                fi
        done
        if [ $deleted_any -eq 1 ]; then
                echo "[cwa-ingest-service] Cleaned stale temp files older than ${minutes} minutes"
        fi
}

is_docker_desktop() {
        local osr mounts
        osr=$(cat /proc/sys/kernel/osrelease 2>/dev/null || true)
        echo "$osr" | grep -qi 'microsoft' && return 0
        echo "$osr" | grep -qi 'linuxkit' && return 0
        mounts=$(cat /proc/self/mountinfo 2>/dev/null || true)
        echo "$mounts" | grep -Eqi '/host_mnt/|/Users/|osxfs|virtiofs.*docker' && return 0
        return 1
}

marker_key_for_path() {
        local path="$1"
        if command -v sha256sum >/dev/null 2>&1; then
                printf '%s' "$path" | sha256sum | awk '{print $1}'
        elif command -v shasum >/dev/null 2>&1; then
                printf '%s' "$path" | shasum -a 256 | awk '{print $1}'
        else
                printf '%s' "$path" | cksum | awk '{print $1}'
        fi
}

marker_stat_for_path() {
        local path="$1"
        local size mtime
        size=$(stat -c %s "$path" 2>/dev/null || stat -f %z "$path" 2>/dev/null || echo "")
        mtime=$(stat -c %Y "$path" 2>/dev/null || stat -f %m "$path" 2>/dev/null || echo "")
        printf '%s:%s\n' "$size" "$mtime"
}

marker_age_seconds() {
        local marker="$1"
        local now marker_mtime
        now=$(date +%s)
        marker_mtime=$(stat -c %Y "$marker" 2>/dev/null || stat -f %m "$marker" 2>/dev/null || echo 0)
        echo $((now - marker_mtime))
}

processing_marker_for_path() {
        printf '%s/%s.processing\n' "$PROCESSING_DIR" "$(marker_key_for_path "$1")"
}

recent_marker_for_path() {
        printf '%s/%s.recent\n' "$RECENT_DIR" "$(marker_key_for_path "$1")"
}

mark_recent_path() {
        local path="$1"
        local marker
        marker=$(recent_marker_for_path "$path")
        mkdir -p "$RECENT_DIR"
        {
                printf 'path=%s\n' "$path"
                if [ -e "$path" ]; then
                        printf 'stat=%s\n' "$(marker_stat_for_path "$path")"
                else
                        printf 'stat=missing\n'
                fi
        } > "$marker"
}

has_live_processing_marker() {
        local path="$1"
        local marker age
        marker=$(processing_marker_for_path "$path")
        [ -e "$marker" ] || return 1
        age=$(marker_age_seconds "$marker")
        if [ "$age" -ge "$RECENT_EVENT_TTL" ]; then
                rm -f "$marker" 2>/dev/null || true
                return 1
        fi
        return 0
}

is_recent_duplicate_event() {
        local path="$1"
        local marker age previous_stat current_stat
        marker=$(recent_marker_for_path "$path")
        [ -e "$marker" ] || return 1
        age=$(marker_age_seconds "$marker")
        if [ "$age" -ge "$RECENT_EVENT_TTL" ]; then
                rm -f "$marker" 2>/dev/null || true
                return 1
        fi
        if [ ! -e "$path" ]; then
                return 0
        fi
        previous_stat=$(sed -n 's/^stat=//p' "$marker" 2>/dev/null | tail -n 1)
        current_stat=$(marker_stat_for_path "$path")
        [ "$previous_stat" = "$current_stat" ]
}

run_processor_with_timeout() {
        local safety_timeout="$1"
        local filepath="$2"
        local readiness_timeout="${3:-$(( safety_timeout / 3 ))}"
        local budget_helper="${CWA_INGEST_BUDGET_HELPER:-$CWA_SCRIPTS/ingest_budget.py}"
        local selected_budget
        local helper_exit=0
        # Both fresh events and retries use this one budget selection. Keep
        # the DB setting and the processor's file-stability wait unchanged.
        if [ "$safety_timeout" -gt 0 ] 2>/dev/null; then
                if [ -n "${CWA_INGEST_PROCESSOR_CMD:-}" ]; then
                        selected_budget=$("$CWA_PYTHON" "$budget_helper" "$safety_timeout" "$filepath" "$readiness_timeout") || helper_exit=$?
                else
                        selected_budget=$(cwa_run_as "$CWA_PYTHON" "$budget_helper" "$safety_timeout" "$filepath" "$readiness_timeout") || helper_exit=$?
                fi
                if [ "$helper_exit" -eq 75 ]; then
                        echo "[cwa-ingest-service] PDF did not become ready within the configured wait; retaining for retry: $filepath" >&2
                        return 2
                fi
                if [ "$helper_exit" -eq 0 ] && [ -n "$selected_budget" ] && \
                        [ "$selected_budget" = "$(non_negative_integer_or_default "$selected_budget" invalid)" ] && \
                        [ "${#selected_budget}" -le 10 ] && [ "$selected_budget" -ge "$safety_timeout" ]; then
                        safety_timeout="$selected_budget"
                else
                        echo "[cwa-ingest-service] WARN: page-budget helper failed; keeping base budget ${safety_timeout}s" >&2
                fi
        fi
        echo "[cwa-ingest-service] Selected safety timeout: ${safety_timeout}s (base $1s) for $filepath"
        # Give the processor its own conversion deadline just inside the hard
        # one, so a slow conversion ends as a normal Python failure -- which
        # imports the original instead of losing it (#1094) -- rather than as
        # a SIGTERM that kills the processor before it can recover. Derived
        # here so the two limits can't drift apart. The margin is the budget
        # for backing up and importing the original after the deadline fires.
        # `timeout 0` means "no limit", so there is nothing to sit inside of.
        if [ "$safety_timeout" -gt 0 ] 2>/dev/null; then
                # Reserve ~10% for backing up and importing the original after
                # the deadline fires, with a 30s floor so the reserve is useful
                # at ordinary timeouts. The reserve is then capped at a fifth of
                # the budget so it can never swallow the conversion window: a
                # flat floor applied to a small timeout used to invert the two
                # (a 31s timeout left 1s to convert while 30s left 23s), which
                # is a cliff rather than a margin. Capping keeps the deadline
                # monotonic in the timeout across the whole range.
                local max_margin=$(( safety_timeout / 5 ))
                [ "$max_margin" -lt 1 ] && max_margin=1
                local margin=$(( safety_timeout / 10 ))
                [ "$margin" -lt 30 ] && margin=30
                [ "$margin" -gt "$max_margin" ] && margin=$max_margin
                export CWA_CONVERSION_DEADLINE_SECONDS=$(( safety_timeout - margin ))
        else
                unset CWA_CONVERSION_DEADLINE_SECONDS
        fi
        # Privilege-drop to the abc service user (PR #37 / #56) so books
        # written by the ingest pipeline land with PUID:PGID ownership
        # rather than root:root. The CWA_INGEST_PROCESSOR_CMD override
        # is for test environments where the harness already manages
        # the uid context (and the binary may not exist in /app/...).
        # ingest_warm.py runs ingest_processor.py without loading the app again
        # for every book.
        if [ -n "${CWA_INGEST_PROCESSOR_CMD:-}" ]; then
                CWA_INGEST_READINESS_TIMEOUT_SECONDS="$readiness_timeout" timeout "$safety_timeout" "$CWA_INGEST_PROCESSOR_CMD" "$filepath"
        else
                CWA_INGEST_READINESS_TIMEOUT_SECONDS="$readiness_timeout" timeout "$safety_timeout" "${CWA_RUN_AS_ARGV[@]}" "$CWA_PYTHON" "$CWA_SCRIPTS/ingest_warm.py" "$filepath"
        fi
}

has_processing_markers() {
	find "$PROCESSING_DIR" -type f -name '*.processing' -print -quit 2>/dev/null | grep -q .
}

# Folders inside the watch folder whose files are ours already: the library and
# the processed-books backups. Importing those copies a book over and over and
# deletes the library's own file (#2482). `-ef` compares the folders themselves,
# because Docker can mount one folder at two unrelated paths. The rules are
# those of owning_folder() in ingest_owned_folders.py, which the processor uses;
# this copy spares a large library one processor start per book.
LIBRARY_FOLDERS=()
while IFS= read -r library_folder; do
        [ -n "$library_folder" ] && LIBRARY_FOLDERS+=("$library_folder")
done < <("$CWA_PYTHON" "$CWA_SCRIPTS/ingest_owned_folders.py" 2>/dev/null)
OWNED_FOLDER_REPORTED=0

is_library_owned_file() {
        # A name with a line break in it can arrive in pieces, and a piece has
        # no folders above it to climb.
        [[ "$1" == /* ]] || return 1
        local start="${1%/*}" folder library owner=""
        folder="${start:-/}"
        while :; do
                if [ -n "$PROCESSED_BOOKS_DIR" ] && [ "$folder" -ef "$PROCESSED_BOOKS_DIR" ]; then
                        owner="$PROCESSED_BOOKS_DIR"
                        break
                fi
                for library in "${LIBRARY_FOLDERS[@]}"; do
                        if [ "$folder" -ef "$library" ]; then
                                [ "$folder" = "$start" ] && return 1
                                owner="$library"
                                break 2
                        fi
                done
                [ "$folder" -ef "$WATCH_FOLDER" ] && return 1
                [ "$folder" = "/" ] && return 1
                folder="${folder%/*}"
                folder="${folder:-/}"
        done
        if [ "$OWNED_FOLDER_REPORTED" = 0 ]; then
                OWNED_FOLDER_REPORTED=1
                echo "[cwa-ingest-service] WARN: $owner lies inside the ingest folder ($WATCH_FOLDER). Files in it are not imported. Give the ingest folder a place of its own."
        fi
        return 0
}

is_supported_ingest_file() {
        local filepath="$1"
        local suf
        for suf in $TEMP_SUFFIXES; do
                [[ "$filepath" == *.$suf ]] && return 1
        done
        [[ "$filepath" == *.cwa.json ]] || [[ "$filepath" == *.cwa.failed.json ]] && return 1
        has_ingest_extension "$filepath" || return 1
        ! is_library_owned_file "$filepath"
}

has_pending_ingest_files() {
        local candidate
        [ -d "$WATCH_FOLDER" ] || return 1
        load_extra_ingest_formats
        while IFS= read -r candidate; do
                if is_supported_ingest_file "$candidate"; then
                        return 0
                fi
        done < <(find "$WATCH_FOLDER" -type f -print 2>/dev/null)
        return 1
}

batch_marker_age_seconds() {
        local marker="$1"
        [ -e "$marker" ] || return 1
        marker_age_seconds "$marker"
}

latest_batch_activity_age_seconds() {
        local dirty_age success_age
        dirty_age=$(batch_marker_age_seconds "$INGEST_BATCH_DIRTY_FILE" 2>/dev/null || echo "")
        success_age=$(batch_marker_age_seconds "$INGEST_BATCH_LAST_SUCCESS_FILE" 2>/dev/null || echo "")
        if [ -n "$dirty_age" ] && [ -n "$success_age" ] && [ "$success_age" -lt "$dirty_age" ]; then
                echo "$success_age"
        else
                echo "${dirty_age:-0}"
        fi
}

is_ingest_batch_quiet() {
        [ -e "$INGEST_BATCH_DIRTY_FILE" ] || return 1
        [ -d "$WATCH_FOLDER" ] || return 1
        has_processing_markers && return 1
        [ -s "$QUEUE_FILE" ] && return 1
        has_pending_ingest_files && return 1
        local age
        age=$(latest_batch_activity_age_seconds)
        [ "$age" -ge "$INGEST_BATCH_QUIET_SECONDS" ]
}

run_post_batch_follow_up() {
        if [ -n "${CWA_INGEST_POST_BATCH_CMD:-}" ]; then
                "$CWA_INGEST_POST_BATCH_CMD"
        else
                cwa_run_as "$CWA_PYTHON" "$CWA_SCRIPTS/ingest_processor.py" --post-batch-follow-up
        fi
}

maybe_run_post_batch_follow_up() {
        is_ingest_batch_quiet || return 0

        local running_marker="${INGEST_BATCH_DIRTY_FILE}.running"
        if ! mv "$INGEST_BATCH_DIRTY_FILE" "$running_marker" 2>/dev/null; then
                return 0
        fi

        echo "[cwa-ingest-service] Post-batch follow-up triggered"
        if run_post_batch_follow_up; then
                rm -f "$running_marker" 2>/dev/null || true
                echo "[cwa-ingest-service] Post-batch follow-up completed"
        else
                echo "[cwa-ingest-service] WARN: Post-batch follow-up failed; will retry later"
                mv "$running_marker" "$INGEST_BATCH_DIRTY_FILE" 2>/dev/null || touch "$INGEST_BATCH_DIRTY_FILE"
        fi
}

post_batch_follow_up_loop() {
        local interval="$INGEST_BATCH_QUIET_SECONDS"
        if [ "$interval" -lt 1 ]; then
                interval=1
        fi
        while true; do
                maybe_run_post_batch_follow_up
                sleep "$interval"
        done
}

POST_BATCH_FOLLOW_UP_PID=""
STALE_TEMP_CLEANUP_PID=""
MAIN_WATCHER_PID=""

stop_process_group() {
        local pid="$1"
        local attempt
        [ -n "$pid" ] || return 0

        # Every long-running child is started with job control enabled, so its
        # PID is also the process-group ID. Signal the group rather than only
        # its shell wrapper: both watcher implementations contain a pipeline,
        # and killing just the wrapper would orphan inotifywait/Python or a
        # processor currently handling an event.
        kill -TERM -- "-$pid" 2>/dev/null || true

        # Close the small fork race between signalling the group and checking
        # it: a pipeline member can have started a child just after the first
        # TERM was delivered. Keep the grace bounded as well -- an unresponsive
        # watcher must not turn this explicit wait into the original shutdown
        # hang under a different spelling.
        for attempt in {1..20}; do
                if ! kill -0 -- "-$pid" 2>/dev/null; then
                        wait "$pid" 2>/dev/null || true
                        return 0
                fi
                kill -TERM -- "-$pid" 2>/dev/null || true
                sleep 0.05
        done
        kill -KILL -- "-$pid" 2>/dev/null || true

        # SIGKILL is not proof that the group is already gone. In particular,
        # a process blocked in uninterruptible filesystem I/O remains visible
        # until the kernel operation returns. Poll the GROUP, not just its
        # leader, but keep this bounded so a wedged network share cannot turn
        # shutdown into another indefinite wait.
        for attempt in {1..20}; do
                if ! kill -0 -- "-$pid" 2>/dev/null; then
                        wait "$pid" 2>/dev/null || true
                        return 0
                fi
                sleep 0.05
        done
        echo "[cwa-ingest-service] WARNING: process group $pid remained after SIGKILL; leaving shutdown bounded" >&2
}

cleanup_background_jobs() {
        if [ -n "$MAIN_WATCHER_PID" ]; then
                stop_process_group "$MAIN_WATCHER_PID"
                MAIN_WATCHER_PID=""
        fi
        if [ -n "$STALE_TEMP_CLEANUP_PID" ]; then
                stop_process_group "$STALE_TEMP_CLEANUP_PID"
                STALE_TEMP_CLEANUP_PID=""
        fi
        if [ -n "$POST_BATCH_FOLLOW_UP_PID" ]; then
                stop_process_group "$POST_BATCH_FOLLOW_UP_PID"
                POST_BATCH_FOLLOW_UP_PID=""
        fi
}

terminate_service() {
        cleanup_background_jobs
        exit 0
}

defer_termination() {
        # Bash has no signal-mask builtin. During the tiny `command &` -> `$!`
        # publication window, record the request instead of running cleanup
        # against an empty PID. finish_pid_publication restores the normal
        # handler and replays the request after the group ID is published.
        SHUTDOWN_PENDING=1
}

begin_pid_publication() {
        trap defer_termination TERM HUP INT
}

finish_pid_publication() {
        trap terminate_service TERM HUP INT
        if [ "$SHUTDOWN_PENDING" = "1" ]; then
                SHUTDOWN_PENDING=0
                terminate_service
        fi
}

pause_before_pid_publication_for_test() {
        local stage="$1"
        [ "${CWA_INGEST_PID_PUBLICATION_TEST_STAGE:-}" = "$stage" ] || return 0
        : > "$CWA_INGEST_PID_PUBLICATION_TEST_READY"
        while [ ! -e "$CWA_INGEST_PID_PUBLICATION_TEST_RELEASE" ]; do
                sleep 0.01
        done
}

# Move a file the processor could not finish in time to the failed folder. The
# file stays where it is when no copy can be made.
set_aside_timed_out_file() {
        local filepath="$1" label="$2" saved_to="" result=retained
        if [ -d "$FAILED_BOOKS_DIR" ]; then
                saved_to="$FAILED_BOOKS_DIR/$(date '+%Y%m%d_%H%M%S')_${label}_$(basename "$filepath")"
                if ! cp "$filepath" "$saved_to" 2>/dev/null; then
                        rm -f "$saved_to" 2>/dev/null || true
                        saved_to=""
                fi
        fi
        [ -z "$saved_to" ] || result=timed_out
        cwa_run_as "$CWA_PYTHON" "$CWA_SCRIPTS/ingest_results.py" "$filepath" "$result" "$saved_to" || true
        if [ -z "$saved_to" ]; then
                echo "[cwa-ingest-service] ERROR: no copy could be saved, leaving it in place: $filepath" >&2
                return 0
        fi
        echo "[cwa-ingest-service] Moved $(basename "$filepath") to $saved_to"
        rm -f "$filepath" 2>/dev/null || true
        # An upload's sidecar is of no use without its file. Book sources clears
        # up after its own downloads.
        [[ "$(basename "$filepath")" == cwng-acquisition-* ]] || rm -f "$filepath.cwa.json" 2>/dev/null || true
}

process_retry_queue() {
        local retry_scope="${1:-all}" succeeded=0
        if [ "$retry_scope" = "busy-only" ] && [ "${#BUSY_RETRY_PATHS[@]}" -eq 0 ]; then
                maybe_run_post_batch_follow_up
                return 0
        fi
        if [ -s "$QUEUE_FILE" ]; then
                echo "[cwa-ingest-service] Processing retry queue..."
                local temp_queue commit_status
                if ! temp_queue=$(mktemp "${QUEUE_FILE}.tmp.XXXXXX"); then
                        echo "[cwa-ingest-service] ERROR: could not create retry queue transaction; original preserved" >&2
                        return 1
                fi
                local rewrite_ok=1
                local queued_file

                while IFS= read -r queued_file || [ -n "$queued_file" ]; do
                        [ -n "$queued_file" ] || continue
                        if [ "$retry_scope" = "busy-only" ] && [ "${BUSY_RETRY_PATHS["$queued_file"]:-0}" != "1" ]; then
                                if ! append_retry_entry_to_file "$temp_queue" "$queued_file"; then
                                        rewrite_ok=0
                                        break
                                fi
                                continue
                        fi
                        unset 'BUSY_RETRY_PATHS[$queued_file]'
                        if [ -f "$queued_file" ]; then
                                echo "[cwa-ingest-service] Retrying: $queued_file"
                                local configured_timeout=$(get_timeout_from_db)  # Get configured timeout from database
                                local safety_timeout=$((configured_timeout * 3))  # Safety timeout is 3x the configured timeout
                                local processing_marker
                                processing_marker=$(processing_marker_for_path "$queued_file")
                                mkdir -p "$PROCESSING_DIR"
                                : > "$processing_marker"
                                # Busy retries probe once so one open writer
                                # cannot repeatedly monopolize this worker.
                                run_processor_with_timeout "$safety_timeout" "$queued_file" 0 < /dev/null
                                local retry_exit=$?
                                rm -f "$processing_marker" 2>/dev/null || true

                                if [ $retry_exit -eq 2 ]; then
                                        # Still busy, keep in queue
                                        BUSY_RETRY_PATHS["$queued_file"]=1
                                        if ! append_retry_entry_to_file "$temp_queue" "$queued_file"; then
                                                rewrite_ok=0
                                                break
                                        fi
                                elif [ $retry_exit -eq 124 ]; then
                                        # Timeout
                                        echo "[cwa-ingest-service] TIMEOUT on retry: $queued_file"
                                        set_aside_timed_out_file "$queued_file" retry_timeout
                                        mark_recent_path "$queued_file"
                                elif [ $retry_exit -eq 0 ]; then
                                        echo "[cwa-ingest-service] Finished with retry: $queued_file"
                                        succeeded=1
                                        mark_recent_path "$queued_file"
                                        touch "$INGEST_BATCH_LAST_SUCCESS_FILE" 2>/dev/null || true
                                elif [ $retry_exit -eq 3 ]; then
                                        echo "[cwa-ingest-service] Terminal ingest failure; source retained: $queued_file" >&2
                                else
                                        # Anything not explicitly terminal is
                                        # transient and remains queued.
                                        echo "[cwa-ingest-service] Error on retry: $queued_file (exit: $retry_exit); retaining"
                                        if ! append_retry_entry_to_file "$temp_queue" "$queued_file"; then
                                                rewrite_ok=0
                                                break
                                        fi
                                fi
                        else
                                echo "[cwa-ingest-service] Skipping vanished retry queue entry: $queued_file"
                                mark_recent_path "$queued_file"
                        fi
                done < "$QUEUE_FILE"

                if [ "$rewrite_ok" -ne 1 ]; then
                        echo "[cwa-ingest-service] ERROR: retry queue rewrite failed; original preserved" >&2
                        rm -f "$temp_queue" 2>/dev/null || true
                        return 1
                fi

                if commit_queue_transaction "$temp_queue"; then
                        :
                else
                        commit_status=$?
                        report_queue_commit_failure "$commit_status" "rewrite"
                        rm -f "$temp_queue" 2>/dev/null || true
                        return 1
                fi

                if [ -s "$QUEUE_FILE" ]; then
                        echo "[cwa-ingest-service] $(wc -l < "$QUEUE_FILE") files remain in retry queue"
                fi
        fi
        # A timer retry that imports a book has the same after-success trigger
        # as handle_event. Commit its removals first, then give ordinary queued
        # failures one opportunity. The all-scope pass never recurses, and a
        # failure remains ineligible for later idle timer ticks.
        if [ "$retry_scope" = "busy-only" ] && [ "$succeeded" -eq 1 ] && [ -s "$QUEUE_FILE" ]; then
                process_retry_queue all
                return $?
        fi
        maybe_run_post_batch_follow_up
}

startup_ingest_sweep() {
        # inotify only reports events that happen AFTER its watches are
        # established, and inotifywait has no initial scan. Anything already
        # sitting in the watch folder when the service starts is therefore
        # never seen -- no error, no log line, the book simply never appears
        # in the library, and restarting does not help because the next boot
        # has the same blind spot (#1360). The user has to touch every file
        # again to generate a fresh event.
        #
        # The polling fallback does not have this gap: watch_fallback.py walks
        # the tree on its first pass. That asymmetry is why this stayed quiet
        # -- NETWORK_SHARE_MODE, CWA_WATCH_MODE=poll and Docker Desktop all
        # take the fallback, so it only bit the default native-Linux inotify
        # path, which is also the most common production deployment.
        #
        # Ordering matters and is the caller's job: this MUST run only after the
        # watcher is already established, so that anything arriving while the
        # sweep is working is captured as an event rather than falling into the
        # very gap being closed. Sweeping first would recreate the same
        # lost-file bug in a window as long as the sweep itself -- which, with a
        # large backlog, is minutes or hours rather than milliseconds.
        ingest_directory_sweep "$WATCH_FOLDER" "STARTUP" "Startup sweep"
}

ingest_directory_sweep() {
        local directory="$1" event="$2" label="$3"
        [ -d "$directory" ] || return 0
        local candidate found=0
        load_extra_ingest_formats
        # -H dereferences a symlinked WATCH_FOLDER at startup (the watcher
        # itself follows it). For a moved subtree, use -P so a directory
        # replaced with a symlink is not followed. Neither follows links
        # inside the tree. -print0 because a newline is
        # legal in a filename and a line-based read would split one path into
        # two -- the second fragment could look like an unrelated absolute path.
        while IFS= read -r -d '' candidate; do
                # Same filters as the event path -- reusing is_supported_ingest_file
                # keeps the temp-suffix/sidecar/extension rules in one place.
                is_supported_ingest_file "$candidate" || continue
                # A restart can interrupt a copy, leaving a partially written
                # file with no temp suffix. If it is still growing, skip it --
                # the watcher is already live by now, so its close_write will
                # bring it in complete rather than us importing half a book.
                # In a folder that was just created, two equal sizes in a row can
                # also be a copy that stalled: only what rested for a minute counts.
                is_settled_file "$candidate" || { [ "$event" != "CREATED" ] && wait_for_stable_file "$candidate"; } || {
                        echo "[cwa-ingest-service] $label: still being written, leaving to the watcher: $candidate"
                        continue
                }
                found=$((found+1))
                echo "[cwa-ingest-service] $label: found pre-existing file: $candidate"
                handle_event "$candidate" "$event"
        done < <(
                if [ "$event" = "STARTUP" ]; then
                        find -H "$directory" -type f -print0 2>/dev/null
                else
                        find -P "$directory" -type f -print0 2>/dev/null
                fi | sort -z
        )
        if [ "$found" -gt 0 ]; then
                echo "[cwa-ingest-service] $label complete ($found pre-existing file(s) processed)"
        fi
}

record_acquisition_failure() {
        # A requested book (Book sources) is imported by a job that waits for
        # the processor's receipt. A terminal failure writes no receipt, so
        # leave the job an explicit result beside the book; the acquisition
        # worker fails the job and removes the book, its sidecar and this file.
        # `.cwa.failed.json` is a name the watcher and the processor ignore.
        local filepath="$1" exit_code="$2"
        [[ "$(basename "$filepath")" == cwng-acquisition-* ]] || return 0
        printf '{"exit_code": %d}\n' "$exit_code" > "$filepath.cwa.failed.json" 2>/dev/null || \
                echo "[cwa-ingest-service] ERROR: could not record acquisition failure for $filepath" >&2
}

# Sweep a folder below the watch folder, never one that a link put elsewhere.
sweep_watched_directory() {
        local directory="${1%/}" event="$2" label="$3" root_path directory_path
        [ -d "$directory" ] && [ ! -L "$directory" ] || return 0
        root_path=$(cd -P -- "$WATCH_FOLDER" && pwd -P) || return 0
        directory_path=$(cd -P -- "$directory" && pwd -P) || return 0
        case "$directory_path" in
                "$root_path"/*) ingest_directory_sweep "$directory" "$event" "$label" ;;
        esac
}

# A folder copied in is announced before inotifywait watches inside it. A book
# that is complete by then is never announced: with small folders that is more
# than half of them, and they stayed until the next restart. So look into every
# new folder once, after a minute. Whatever is still being written then gets its
# close_write, because the folder has long been watched.
CREATED_DIRECTORIES=()
CREATED_DIRECTORY_WAIT=$(non_negative_integer_or_default "${CWA_INGEST_CREATED_DIRECTORY_WAIT:-65}" 65)

sweep_created_directories() {
        local entry waiting=() due=()
        [ "${#CREATED_DIRECTORIES[@]}" -gt 0 ] || return 0
        for entry in "${CREATED_DIRECTORIES[@]}"; do
                if [ "$SECONDS" -ge "${entry%% *}" ]; then due+=("${entry#* }"); else waiting+=("$entry"); fi
        done
        CREATED_DIRECTORIES=("${waiting[@]}")
        for entry in "${due[@]}"; do
                sweep_watched_directory "$entry" "CREATED" "New folder"
        done
}

handle_event() {
        local filepath="$1"
        local events="${2:-}"
        local filename=$(basename "$filepath")

        # An atomic directory move supplies a single MOVED_TO,ISDIR event,
        # not one event per child. Sweep only that subtree with the same
        # stability and filtering rules as startup. Into a directory that was
        # created, files are still being copied: it gets its look later.
        if [[ ",$events," == *",ISDIR,"* ]]; then
                if [[ ",$events," == *",MOVED_TO,"* ]]; then
                        sweep_watched_directory "$filepath" "MOVED_TO" "Moved directory sweep"
                elif [[ ",$events," == *",CREATE,"* ]]; then
                        CREATED_DIRECTORIES+=("$((SECONDS + CREATED_DIRECTORY_WAIT)) ${filepath%/}")
                fi
                return 0
        fi

        # temp suffixes
        for suf in $TEMP_SUFFIXES; do
                [[ "$filepath" == *.$suf ]] && return 0
        done
        # ignore sidecar manifests
        if [[ "$filepath" == *.cwa.json ]] || [[ "$filepath" == *.cwa.failed.json ]]; then
                echo "[cwa-ingest-service] Skipping sidecar manifest event: $filepath (not a standalone ingest candidate)"
                return 0
        fi
        # extension filter
        if ! has_ingest_extension "$filepath"; then
                # Perhaps the admin added it since the list was last read.
                load_extra_ingest_formats
                has_ingest_extension "$filepath" || return 0
        fi

        is_library_owned_file "$filepath" && return 0

        # Hardlink ingest support (fork #465 / CWA #1396): a hardlink fires
        # only IN_CREATE -- no IN_CLOSE_WRITE, because link() never opens or
        # writes a file descriptor. Download clients (Readarr/qBittorrent)
        # hardlink completed files into ingest subfolders, so without acting on
        # CREATE they are never ingested. But a normal in-progress download
        # ALSO fires an early CREATE while its data is still being written;
        # processing it then would ingest a partial file. We distinguish a
        # completed hardlink -- st_nlink > 1 (its source inode already exists)
        # with a non-zero, stable size -- from a single-link download
        # (nlink == 1), which we leave for its eventual close_write. A bare
        # CREATE,ISDIR for an auto-watched subfolder is ignored via the
        # regular-file check.
        if [[ ",$events," == *",CREATE,"* ]] \
                && [[ ",$events," != *",CLOSE_WRITE,"* ]] \
                && [[ ",$events," != *",MOVED_TO,"* ]]; then
                if [ ! -f "$filepath" ]; then
                        return 0
                fi
                local _nlink _size
                _nlink=$(stat -c %h "$filepath" 2>/dev/null || stat -f %l "$filepath" 2>/dev/null || echo 1)
                _size=$(stat -c %s "$filepath" 2>/dev/null || stat -f %z "$filepath" 2>/dev/null || echo 0)
                if [ "${_nlink:-1}" -le 1 ] || [ "${_size:-0}" -le 0 ]; then
                        # Ordinary new/empty file or in-progress download --
                        # wait for close_write instead of ingesting now.
                        return 0
                fi
                echo "[cwa-ingest-service] Detected completed hardlink (nlink=$_nlink): $filepath"
                # Belt-and-suspenders: require the configured unchanged-size window.
                wait_for_stable_file "$filepath" || return 0
        fi

        if is_recent_duplicate_event "$filepath"; then
                echo "[cwa-ingest-service] Skipping duplicate recent event: $filepath"
                return 0
        fi

        if [ ! -e "$filepath" ]; then
                echo "[cwa-ingest-service] Skipping stale event for missing file: $filepath"
                mark_recent_path "$filepath"
                return 0
        fi

        if has_live_processing_marker "$filepath"; then
                echo "[cwa-ingest-service] Skipping duplicate event for in-flight file: $filepath"
                return 0
        fi

        cleanup_stale_temps

        local configured_timeout=$(get_timeout_from_db)  # Get configured timeout from database
        local safety_timeout=$((configured_timeout * 3))  # Safety timeout is 3x the configured timeout
        local processing_marker
        processing_marker=$(processing_marker_for_path "$filepath")

        echo "[cwa-ingest-service] New file detected - $filepath - Starting Ingest Processor..."
        echo "[cwa-ingest-service] File-stability timeout: ${configured_timeout}s, Base safety timeout: ${safety_timeout}s"
        echo "processing:$filename:$(date '+%Y-%m-%d %H:%M:%S')" > "$STATUS_FILE"

        # Use safety timeout as last resort - processor should handle its own timeout internally
        mkdir -p "$PROCESSING_DIR"
        : > "$processing_marker"
        run_processor_with_timeout "$safety_timeout" "$filepath" < /dev/null
        local exit_code=$?
        unset 'BUSY_RETRY_PATHS[$filepath]'
        rm -f "$processing_marker" 2>/dev/null || true

        if [ $exit_code -eq 124 ]; then
                echo "[cwa-ingest-service] SAFETY TIMEOUT: $filepath exceeded the selected safety timeout logged above"
                echo "[cwa-ingest-service] The processor normally ends conversion earlier to leave time for importing the original."
                echo "[cwa-ingest-service] Raise 'Ingest Timeout' in CWA Settings to increase the base budget; PDFs above 500 pages receive an automatic extension."
                echo "safety_timeout:$filename:$(date '+%Y-%m-%d %H:%M:%S')" > "$STATUS_FILE"
                record_acquisition_failure "$filepath" "$exit_code"
                set_aside_timed_out_file "$filepath" safety_timeout
                mark_recent_path "$filepath"
        elif [ $exit_code -ne 0 ] && [ $exit_code -ne 3 ] && ! retry_path_is_representable "$filepath"; then
                # Busy/transient failure for an otherwise valid newline path:
                # leave it in place rather than putting a split record on disk,
                # claiming it is queued, or creating an orphaned busy-map key.
                report_unqueueable_retry_path "$filepath"
        elif [ $exit_code -eq 2 ]; then
                echo "[cwa-ingest-service] Processor busy, adding to retry queue: $filepath"
                echo "queued:$filename:$(date '+%Y-%m-%d %H:%M:%S')" > "$STATUS_FILE"
                BUSY_RETRY_PATHS["$filepath"]=1

                queue_retry_file "$filepath" || \
                        echo "[cwa-ingest-service] ERROR: failed to persist retry entry: $filepath" >&2
        elif [ $exit_code -eq 3 ]; then
                echo "[cwa-ingest-service] Terminal ingest failure; source retained: $filepath" >&2
                echo "error:$filename:source_retained:$(date '+%Y-%m-%d %H:%M:%S')" > "$STATUS_FILE"
                record_acquisition_failure "$filepath" "$exit_code"
        elif [ $exit_code -ne 0 ]; then
                echo "[cwa-ingest-service] Error processing $filepath (exit code: $exit_code)"
                echo "error:$filename:$exit_code:$(date '+%Y-%m-%d %H:%M:%S')" > "$STATUS_FILE"
                queue_retry_file "$filepath" || \
                        echo "[cwa-ingest-service] ERROR: failed to persist retry entry: $filepath" >&2
        else
                # The importer's own lines say whether the library took it.
                echo "[cwa-ingest-service] Finished with: $filepath"
                echo "completed:$filename:$(date '+%Y-%m-%d %H:%M:%S')" > "$STATUS_FILE"
                mark_recent_path "$filepath"
                touch "$INGEST_BATCH_LAST_SUCCESS_FILE" 2>/dev/null || true
                # Try to process any queued files after successful completion
                process_retry_queue
                maybe_run_post_batch_follow_up
        fi

        echo "idle" > "$STATUS_FILE"
}

if [ "${CWA_INGEST_SERVICE_TEST_MODE:-0}" = "1" ]; then
        return 0 2>/dev/null || exit 0
fi

# In a non-interactive shell, asynchronous commands normally remain in the
# shell's own process group. Monitor mode gives each background job a distinct
# group whose ID is $!, allowing the TERM handler to stop complete pipelines.
set -m
trap cleanup_background_jobs EXIT
trap defer_termination TERM HUP INT
( set +m; post_batch_follow_up_loop ) &
pause_before_pid_publication_for_test post_batch
POST_BATCH_FOLLOW_UP_PID=$!
finish_pid_publication

wait_for_main_watcher() {
        # An explicit PID is essential: bare `wait` returns when ANY helper
        # exits, which could make s6 think the ingest watcher itself stopped.
        wait "$MAIN_WATCHER_PID"
        local watcher_status=$?
        MAIN_WATCHER_PID=""
        return "$watcher_status"
}

run_fallback_in_background() {
        # The parent has already put this subshell in its own process group.
        # Disable monitor mode inside it so run_fallback's pipeline and every
        # watcher grandchild remain in that same group.
        begin_pid_publication
        ( set +m; run_fallback ) &
        pause_before_pid_publication_for_test fallback
        MAIN_WATCHER_PID=$!
        finish_pid_publication
        wait_for_main_watcher
}

if [ "${NETWORK_SHARE_MODE,,}" = "true" ] || [ "${NETWORK_SHARE_MODE}" = "1" ] || [ "${NETWORK_SHARE_MODE,,}" = "yes" ] || [ "${NETWORK_SHARE_MODE,,}" = "on" ]; then
        echo "[cwa-ingest-service] NETWORK_SHARE_MODE=true -> using fallback watcher"
        run_fallback_in_background; exit 0
fi

if [ "${CWA_WATCH_MODE:-inotify}" = "poll" ]; then
        run_fallback_in_background; exit 0
fi

if is_docker_desktop; then
        echo "[cwa-ingest-service] Docker Desktop detected -> using fallback watcher"
        run_fallback_in_background; exit 0
fi

# Background cleanup loop for stale temp files
if [ -n "$(get_stale_temp_interval_from_db)" ]; then
        begin_pid_publication
        (
                set +m
                while true; do
                        cleanup_stale_temps
                        interval=$(get_stale_temp_interval_from_db)
                        if [ -z "$interval" ] || [ "$interval" -le 0 ]; then
                                sleep 60
                        else
                                sleep "$interval"
                        fi
                done
        ) &
        pause_before_pid_publication_for_test stale_cleanup
        STALE_TEMP_CLEANUP_PID=$!
        finish_pid_publication
fi

run_inotify_with_fallback() {
        # This function is itself a grouped background job. Keep its nested
        # pipeline and failover watcher in that group as well.
        set +m
        ( set -o pipefail
                cwa_run_as inotifywait -m -r --format="%e %w%f%0" --no-newline -e close_write -e moved_to -e create "$WATCH_FOLDER" | \
                {
                        # Both ends of a pipeline start together, so by the time this
                        # block runs inotifywait is already establishing its watches
                        # and anything arriving from here on is buffered in the pipe
                        # rather than lost. That ordering is the whole point: doing
                        # this work *before* the pipeline would leave a blind spot as
                        # long as the work itself (#1360).
                        #
                        # stdin is /dev/null for both so nothing they invoke can
                        # consume a buffered inotify event out of the pipe.
                        #
                        # The retry queue is written to /config specifically so it
                        # survives a restart, but nothing ever read it back:
                        # process_retry_queue was only reachable from inside
                        # handle_event, so a queued file stayed stranded until some
                        # *unrelated* file happened to arrive.
                        process_retry_queue < /dev/null
                        # Only the inotify path needs the sweep -- run_fallback's first
                        # poll already walks the tree, so sweeping there too would
                        # double-process every pending file.
                        startup_ingest_sweep < /dev/null
                        consume_ingest_events ""
                }
        ) || run_fallback
}

# Bash dispatches a trapped signal as soon as this PID-specific wait is
# interrupted. The handler then stops this entire job group plus both helpers.
begin_pid_publication
run_inotify_with_fallback &
pause_before_pid_publication_for_test inotify
MAIN_WATCHER_PID=$!
finish_pid_publication
wait_for_main_watcher
