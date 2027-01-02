# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Regression tests for fork #1360 — books already in the ingest folder when
the container starts are never imported.

``cwa-ingest-service`` is purely event-driven on the inotify path: it ends in
a bare ``inotifywait -m`` pipeline, and inotify only reports events that occur
*after* its watches are established. There is no initial scan, so any file
already sitting in the watch folder at boot is never seen — no error, no log
line, the book simply never appears in the library. Restarting does not help,
because the next boot has the same blind spot. The user has to touch every
file again to generate a fresh event.

Reproduced 2026-08-04 against the real run script in a Linux container, with
only the Docker-Desktop detection neutralized so the inotify branch is taken
(the branch a default native-Linux Docker install gets):

    A) file present before the watcher boots -> 0 processor invocations
    B) control, file created after boot      -> 1 processor invocation

The watcher itself is fine; only pre-existing files are dropped.

Why this stayed quiet: the polling fallback does **not** have the gap.
``watch_fallback.py`` walks the tree with ``os.walk`` on its first pass, so
pre-existing files are emitted there. Every setup that takes the fallback —
``NETWORK_SHARE_MODE``, ``CWA_WATCH_MODE=poll``, and Docker Desktop — is
therefore immune, which is most of the environments this gets tested in. The
default native-Linux inotify path is the one that bites, and it is the most
common production deployment.

The fix adds a bounded startup sweep over the watch folder before the inotify
loop, and drains the retry queue at boot (its file is documented as
"persistent across restarts", but nothing ever read it back — ``process_retry_queue``
was only ever called from inside ``handle_event``).
"""

import os
import subprocess
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
RUN_SCRIPT = (
    REPO_ROOT / "scripts" / "services" / "cwa-ingest-service.sh"
)


@pytest.fixture
def harness(tmp_path):
    """Source the run script in TEST_MODE with a processor stub, then run an
    arbitrary snippet of bash against the sourced functions."""
    if not RUN_SCRIPT.exists():
        pytest.skip("run script missing")

    watch = tmp_path / "watch"
    processing = tmp_path / "processing"
    recent = tmp_path / "recent"
    for d in (watch, processing, recent):
        d.mkdir()

    processor_log = tmp_path / "processor.log"
    processor_log.write_text("")
    retry_queue = tmp_path / "retry_queue"

    stub = tmp_path / "processor-stub.sh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        'printf "%s\\n" "$1" >> "$PROCESSOR_LOG"\n'
        "exit 0\n"
    )
    stub.chmod(0o755)

    post_batch_stub = tmp_path / "post-batch-stub.sh"
    post_batch_stub.write_text("#!/usr/bin/env bash\nexit 0\n")
    post_batch_stub.chmod(0o755)

    env = {
        **os.environ,
        "WATCH_FOLDER": str(watch),
        "CWA_INGEST_SERVICE_TEST_MODE": "1",
        # As the image sets it: the watcher runs through cwa-as-abc, which
        # these tests replace with a shell function that emits fake events.
        "CWA_RUN_AS": "cwa-as-abc",
        "CWA_INGEST_PROCESSING_DIR": str(processing),
        "CWA_INGEST_RECENT_DIR": str(recent),
        "CWA_INGEST_RETRY_QUEUE": str(retry_queue),
        "CWA_INGEST_STATUS_FILE": str(tmp_path / "status"),
        "CWA_INGEST_RECENT_EVENT_TTL": "120",
        "CWA_INGEST_BATCH_DIRTY_FILE": str(tmp_path / "batch_dirty"),
        "CWA_INGEST_BATCH_LAST_SUCCESS_FILE": str(tmp_path / "batch_success"),
        "CWA_INGEST_BATCH_QUIET_SECONDS": "1",
        "CWA_INGEST_POST_BATCH_CMD": str(post_batch_stub),
        "CWA_INGEST_PROCESSOR_CMD": str(stub),
        "PROCESSOR_LOG": str(processor_log),
        # Keep the stability probe fast for tests.
        "CWA_INGEST_STABLE_CHECKS": "2",
        "CWA_INGEST_STABLE_CONSEC_MATCH": "2",
        "CWA_INGEST_STABLE_INTERVAL": "0.05",
    }

    def run(snippet: str, *, production_timings: bool = False):
        script = textwrap.dedent(
            f"""
            set -uo pipefail
            source "{RUN_SCRIPT}" >/dev/null 2>&1
            {snippet}
            """
        )
        run_env = env.copy()
        if production_timings:
            run_env.pop("CWA_INGEST_STABLE_CHECKS")
            run_env.pop("CWA_INGEST_STABLE_CONSEC_MATCH")
            run_env.pop("CWA_INGEST_STABLE_INTERVAL")
        subprocess.run(["bash", "-c", script], env=run_env, check=False, timeout=120)
        return processor_log.read_text().splitlines()

    run.watch = watch
    run.retry_queue = retry_queue
    run.processor_log = processor_log
    return run


# --------------------------------------------------------------------------
# Driving a file that is still being written
# --------------------------------------------------------------------------
def test_queued_input_retries_when_maintenance_ends_without_another_event(harness):
    """A silent live watcher must retry a busy source after its owner releases it."""
    import shlex
    book = harness.watch / "queued input.epub"
    book.write_bytes(b"published book")
    path = shlex.quote(str(book))
    processed = harness(f"""
        run_processor_with_timeout() {{
            printf '%s\\n' "$2" >> "$PROCESSOR_LOG"
            [ -f "$WATCH_FOLDER/.maintenance-ended" ] || return 2
            rm -f -- "$2"
        }}
        cwa-as-abc() {{
            printf 'CLOSE_WRITE %s\\n' {path}
            sleep 1.25
            touch "$WATCH_FOLDER/.maintenance-ended"
            sleep 1.25
        }}
        run_fallback >/dev/null 2>&1
    """)
    assert len(processed) >= 2, "a queued source was never retried during watcher silence"
    assert set(processed) == {str(book)}
    assert not book.exists(), "maintenance ended but the queued source never completed"
    assert not harness.retry_queue.read_text().strip()


def test_timed_event_consumer_keeps_a_fragmented_path_intact(harness):
    """Retry ticks must not discard bytes already read from a partial event line."""
    import shlex
    book = harness.watch / "space and backslash \\ book.epub"
    book.write_bytes(b"published book")
    path = shlex.quote(str(book))
    processed = harness(f"""
        handle_event() {{ printf '%s\\n' "$1" >> "$PROCESSOR_LOG"; }}
        cwa-as-abc() {{
            printf 'CLOSE_WR'
            sleep 1.25
            printf 'ITE %s\\n' {path}
            sleep 1.25
        }}
        run_fallback >/dev/null 2>&1
    """)
    assert processed == [str(book)], "the timeout consumed part of the event path"


def test_retry_processor_stdin_cannot_consume_another_queued_path(harness):
    """Plugin stdin belongs to the processor, never to the durable queue reader."""
    first = harness.watch / "first.epub"
    second = harness.watch / "second.epub"
    for book in (first, second):
        book.write_bytes(b"published book")
    harness.retry_queue.write_text(f"{first}\n{second}\n")
    processed = harness("""
        run_processor_with_timeout() {
            local unexpected_input
            read -r unexpected_input || true
            printf '%s\\n' "$2" >> "$PROCESSOR_LOG"
            rm -f -- "$2"
        }
        process_retry_queue >/dev/null 2>&1
    """)
    assert processed == [str(first), str(second)], "processor stdin ate the next queue record"
    assert not first.exists() and not second.exists()
    assert not harness.retry_queue.read_text().strip()


def test_periodic_retry_does_not_repeat_a_failed_conversion(harness):
    """Non-busy failures retain the old explicit retry triggers, not a five-second loop."""
    import shlex
    book = harness.watch / "failed.epub"
    book.write_bytes(b"published book")
    path = shlex.quote(str(book))
    processed = harness(f"""
        run_processor_with_timeout() {{
            printf '%s\\n' "$2" >> "$PROCESSOR_LOG"
            return 1
        }}
        cwa-as-abc() {{
            printf 'CLOSE_WRITE %s\\n' {path}
            sleep 2.5
        }}
        run_fallback >/dev/null 2>&1
    """)
    assert processed == [str(book)], "a persistent conversion failure became a periodic hot loop"
    assert book.is_file()
    assert harness.retry_queue.read_text().strip() == str(book)


def test_idle_timer_leaves_an_ordinary_failure_queue_untouched(harness):
    """An ineligible queue must not produce timer logs or durable queue rewrites."""
    import shlex
    book = harness.watch / "failed.epub"
    book.write_bytes(b"failed input")
    harness.retry_queue.write_text(str(book) + "\n")
    before_file = harness.watch / ".queue-before"
    output = harness.watch.parent / "timer-output"
    harness(f"""
        python3 -c 'import os,sys; print(os.stat(sys.argv[1]).st_mtime_ns)' "$QUEUE_FILE" > {shlex.quote(str(before_file))}
        for tick in 1 2 3; do
            process_retry_queue busy-only
        done > {shlex.quote(str(output))} 2>&1
    """)
    assert output.read_text() == "", "idle retry timer kept emitting queue activity"
    assert harness.retry_queue.stat().st_mtime_ns == int(before_file.read_text()), "idle timer rewrote a durable queue"
    assert harness.retry_queue.read_text() == str(book) + "\n"


_STOP_BUSY_WRITER = (
    'kill "$WRITER" 2>/dev/null || true; wait "$WRITER" 2>/dev/null || true'
)


# --------------------------------------------------------------------------
# Behavioural pins — the user-visible symptom
# --------------------------------------------------------------------------

def test_startup_sweep_ingests_preexisting_file(harness):
    """THE reported symptom: a book already in the ingest folder when the
    service starts must be imported.

    RED on main — no startup sweep exists, so nothing ever processes it."""
    book = harness.watch / "already-here.epub"
    book.write_text("a whole book")

    processed = harness("startup_ingest_sweep >/dev/null 2>&1 || true")

    assert str(book) in processed, (
        "a book present in the ingest folder at service start was never "
        "ingested (#1360) — inotify has no initial scan, so without a "
        "startup sweep it stays unimported forever"
    )


def test_startup_sweep_ingests_uppercase_extension(harness):
    """Fork #1740: Calibre format extensions are case-insensitive on disk;
    the startup sweep must not silently strand ``Book.EPUB``."""
    book = harness.watch / "Book.EPUB"
    book.write_text("a whole book")

    processed = harness("startup_ingest_sweep >/dev/null 2>&1 || true")

    assert str(book) in processed, (
        "startup sweep silently ignored a supported uppercase extension (#1740)"
    )


def test_startup_sweep_recurses_into_subfolders(harness):
    """The watcher is recursive (`inotifywait -r`) and download clients drop
    books into per-author subfolders, so the sweep must recurse too."""
    sub = harness.watch / "Author Name" / "Series"
    sub.mkdir(parents=True)
    book = sub / "nested.epub"
    book.write_text("a nested book")

    processed = harness("startup_ingest_sweep >/dev/null 2>&1 || true")

    assert str(book) in processed, (
        "startup sweep must recurse into subfolders — the inotify watch does"
    )


def test_startup_sweep_skips_unsupported_and_partial_files(harness):
    """The sweep must apply the same filters as the event path: no temp
    suffixes (a download interrupted by the restart), no sidecar manifests,
    no unsupported extensions. Ingesting a `.crdownload` would import a
    half-downloaded book."""
    partial = harness.watch / "still-downloading.epub.crdownload"
    partial.write_text("half a book")
    sidecar = harness.watch / "book.cwa.json"
    sidecar.write_text("{}")
    unsupported = harness.watch / "cover.jpg"
    unsupported.write_text("not a book")
    real = harness.watch / "real.epub"
    real.write_text("a whole book")

    processed = harness("startup_ingest_sweep >/dev/null 2>&1 || true")

    assert str(real) in processed
    for skipped in (partial, sidecar, unsupported):
        assert str(skipped) not in processed, (
            f"startup sweep must not ingest {skipped.name}"
        )


def test_startup_sweep_is_noop_on_empty_folder(harness):
    """An empty ingest folder is the overwhelmingly common case; the sweep
    must not invoke the processor at all (and must not fail)."""
    processed = harness("startup_ingest_sweep >/dev/null 2>&1 || true")
    assert processed == [], (
        f"startup sweep touched the processor on an empty folder: {processed}"
    )


def test_startup_sweep_handles_real_world_filenames(harness):
    """Book filenames routinely contain spaces, apostrophes, ampersands and
    non-ASCII. A sweep that word-splits or globs would drop them — the classic
    way a shell loop over `find` output goes wrong."""
    names = [
        "Alice's Adventures & Friends [v2].epub",
        "Émile Zola — Germinal.epub",
        "-leading-dash.epub",
    ]
    for name in names:
        (harness.watch / name).write_text("a whole book")
    nested = harness.watch / "A Sub Dir"
    nested.mkdir()
    (nested / "Nested Book Title.epub").write_text("a whole book")

    processed = harness("startup_ingest_sweep >/dev/null 2>&1 || true")

    assert len(processed) == 4, f"expected all 4 books swept, got {processed}"
    for name in names:
        assert str(harness.watch / name) in processed, f"dropped {name!r}"


def test_startup_event_does_not_defeat_the_hardlink_create_guard(harness):
    """The sweep passes a synthetic "STARTUP" event string. handle_event's
    CREATE gate (fork #465) refuses a bare CREATE on an nlink==1 file so an
    in-progress download is not ingested half-written. STARTUP must bypass
    that gate — a file sitting there at boot is not mid-download — without
    weakening the gate itself for real CREATE events."""
    book = harness.watch / "gatecheck.epub"
    book.write_text("a whole book")

    # Bare CREATE on a single-link file: still refused (guard intact).
    processed = harness(f'handle_event "{book}" "CREATE" >/dev/null 2>&1 || true')
    assert str(book) not in processed, (
        "the #465 hardlink guard was weakened — a bare CREATE on an nlink==1 "
        "file must still wait for close_write"
    )

    # Same file under STARTUP: ingested.
    harness.processor_log.write_text("")
    processed = harness(f'handle_event "{book}" "STARTUP" >/dev/null 2>&1 || true')
    assert str(book) in processed, (
        "STARTUP must bypass the CREATE gate; a pre-existing file is not an "
        "in-progress download"
    )


def test_retry_queue_is_drained_at_startup(harness):
    """The retry queue file is documented as "persistent across restarts", but
    nothing ever read it back: `process_retry_queue` was only reachable from
    inside `handle_event`, so a queued file was stranded until some *other*
    file happened to arrive.

    RED on main via the boot wiring pin below; this pins the behaviour that
    draining the queue actually re-runs the processor."""
    queued = harness.watch / "queued-last-run.epub"
    queued.write_text("a whole book")
    harness.retry_queue.write_text(f"{queued}\n")

    processed = harness("process_retry_queue >/dev/null 2>&1 || true")

    assert str(queued) in processed, (
        "a file left in the persistent retry queue was not retried"
    )


def test_startup_sweep_leaves_a_still_growing_file_to_the_watcher(harness):
    """A copy interrupted by the restart — or one still streaming in when the
    container comes up — must NOT be swept, or half a book gets imported.

    `wait_for_stable_file` used to `return 0` after exhausting its checks,
    reporting a still-growing file as settled. The event path tolerated that
    because a bare CREATE on an nlink==1 file is refused anyway; the sweep
    would not have. The file is left for the close_write that arrives when the
    writer finishes — safe precisely because the watcher is established before
    the sweep runs."""
    growing = harness.watch / "still-copying.epub"
    growing.write_text("start")

    # Production timings are intentional here. Pause longer than the old
    # single 0.5s quiet window, then resume before the full six-sample probe
    # completes. That is a stalled copy, not a continuously busy writer.
    processed = harness(
        f'( sleep 1.1; printf "more" >> "{growing}"; sleep 4 ) & '
        + "WRITER=$!; startup_ingest_sweep >/dev/null 2>&1 || true; "
        + _STOP_BUSY_WRITER,
        production_timings=True,
    )

    assert str(growing) not in processed, (
        "a file still being written was swept — that imports a partial book"
    )


def test_wait_for_stable_file_reports_failure_when_never_stable(harness):
    """Direct pin on the helper both callers depend on."""
    growing = harness.watch / "growing.epub"
    growing.write_text("start")

    # The file grows each time the helper waits. A writer of its own did not
    # always get its turn between two looks on a busy CI machine.
    out = harness(
        f'sleep() {{ printf "more" >> "{growing}"; command sleep "$@"; }}; '
        f'if wait_for_stable_file "{growing}"; then echo STABLE; else echo UNSTABLE; fi >> "$PROCESSOR_LOG"'
    )
    assert "UNSTABLE" in out, (
        "wait_for_stable_file reported a continuously growing file as settled"
    )


def test_startup_sweep_handles_a_newline_in_a_filename(harness):
    """A newline is legal in a filename. A line-based `find | read` splits one
    path into two, and the second fragment can look like an unrelated absolute
    path — at best the real book is skipped, at worst something outside the
    watch folder is acted on."""
    weird = harness.watch / "two\nlines.epub"
    weird.write_text("a whole book")

    harness("startup_ingest_sweep >/dev/null 2>&1 || true")

    # Asserted against the raw log, not splitlines(): the path itself contains
    # a newline, so a line-oriented view of the log cannot represent it.
    logged = harness.processor_log.read_text()
    assert str(weird) in logged, (
        "a filename containing a newline was not swept intact — the traversal "
        f"must be NUL-delimited. Log was: {logged!r}"
    )


def test_startup_sweep_follows_a_symlinked_watch_folder(tmp_path, harness):
    """`inotifywait` dereferences a symlinked watch folder, so the sweep must
    too — otherwise `find`'s default -P walks the link itself, finds nothing,
    and the sweep silently no-ops on exactly the setups that use a symlink."""
    real = tmp_path / "real-ingest"
    real.mkdir()
    book = real / "linked.epub"
    book.write_text("a whole book")

    link = tmp_path / "linked-watch"
    link.symlink_to(real, target_is_directory=True)

    processed = harness(f'WATCH_FOLDER="{link}" startup_ingest_sweep >/dev/null 2>&1 || true')

    assert str(book) in processed or str(link / "linked.epub") in processed, (
        f"symlinked WATCH_FOLDER was not traversed; swept: {processed}"
    )


# --------------------------------------------------------------------------
# Wiring pins — a sweep that is defined but never called is a no-op
# --------------------------------------------------------------------------

def _boot_section() -> str:
    """The part of the script that runs after the TEST_MODE early-return —
    i.e. the actual service boot sequence."""
    text = RUN_SCRIPT.read_text()
    marker = 'CWA_INGEST_SERVICE_TEST_MODE'
    idx = text.index(marker)
    return text[idx:]


def test_boot_sequence_calls_startup_sweep():
    """Defining the function is not enough — the boot path must invoke it,
    or #1360 is unfixed while the unit tests go green."""
    boot = _boot_section()
    assert "startup_ingest_sweep" in boot, (
        "startup_ingest_sweep is never called from the service boot sequence; "
        "a sweep that no one runs does not fix #1360"
    )


def test_boot_sequence_drains_retry_queue():
    """Same for the persistent retry queue — it must be drained at boot."""
    boot = _boot_section()
    assert "process_retry_queue" in boot, (
        "the persistent retry queue is never drained at startup; files queued "
        "before a restart stay stranded until an unrelated file arrives"
    )


def test_boot_work_runs_after_the_watcher_is_established():
    """The ordering is the safety property, not a detail.

    If the sweep and the retry drain run *before* `inotifywait`, then for as
    long as they take — minutes or hours with a real backlog — arriving files
    land in exactly the blind spot #1360 is about, and the fix reintroduces
    its own bug in a new window. Both must sit inside the pipeline's consumer
    block, which starts concurrently with `inotifywait`, so events are buffered
    in the pipe instead of lost.

    RED on the first revision of this fix, which swept before the pipeline."""
    boot = _boot_section()
    watcher_at = boot.index("inotifywait")
    assert boot.index("startup_ingest_sweep") > watcher_at, (
        "startup_ingest_sweep runs before inotifywait is established — that "
        "recreates #1360 in a window as long as the sweep itself"
    )
    assert boot.index("process_retry_queue") > watcher_at, (
        "the retry drain runs before inotifywait is established — same gap"
    )


def test_sweep_traversal_is_nul_delimited_and_dereferences_the_root():
    """Pins the two traversal flags against a future 'tidy-up' that reverts
    them: -print0/-d '' for newline-safety, -H so a symlinked watch folder is
    walked the way inotifywait walks it."""
    text = RUN_SCRIPT.read_text()
    start = text.index("ingest_directory_sweep()")
    # Slice to the function's closing brace rather than a fixed width, so the
    # pin cannot silently stop covering the traversal line as the body grows.
    body = text[start:text.index("\n}", start)]
    assert "-print0" in body and "read -r -d ''" in body, (
        "the sweep traversal must be NUL-delimited; a newline in a filename "
        "otherwise splits one path into two"
    )
    assert "find -H" in body, (
        "the sweep must dereference a symlinked WATCH_FOLDER (-H), as "
        "inotifywait does"
    )


def test_startup_sweep_defined_before_test_mode_guard():
    """The sweep must be defined above the TEST_MODE early-return so it is
    available to sourced-script tests (and so the boot section can call it)."""
    text = RUN_SCRIPT.read_text()
    assert "startup_ingest_sweep()" in text, "startup_ingest_sweep is not defined"
    assert text.index("startup_ingest_sweep()") < text.index(
        "CWA_INGEST_SERVICE_TEST_MODE"
    ), "startup_ingest_sweep must be defined before the TEST_MODE guard"


@pytest.mark.parametrize("ordinary_succeeds", [True, False])
def test_successful_busy_retry_triggers_one_ordinary_retry(harness, ordinary_succeeds):
    """Timer recovery is a successful ingest, so ordinary inputs get the same
    one-shot retry opportunity as after a newly uploaded book succeeds.
    """
    import shlex
    ordinary = harness.watch / "ordinary.epub"
    busy = harness.watch / "busy.epub"
    for book in (ordinary, busy):
        book.write_bytes(b"retained input")
    harness.retry_queue.write_text(f"{ordinary}\n{busy}\n")
    processed = harness(f"""
        run_processor_with_timeout() {{
            printf '%s\\n' "$2" >> "$PROCESSOR_LOG"
            if [ "$2" = {shlex.quote(str(ordinary))} ] && [ {int(ordinary_succeeds)} = 0 ]; then
                return 1
            fi
            rm -f -- "$2"
        }}
        BUSY_RETRY_PATHS[{shlex.quote(str(busy))}]=1
        process_retry_queue busy-only >/dev/null 2>&1
        for tick in 1 2 3; do
            process_retry_queue busy-only >/dev/null 2>&1
        done
    """)
    assert processed == [str(busy), str(ordinary)], "timer success did not trigger exactly one ordinary retry"
    assert not busy.exists()
    assert ordinary.exists() is not ordinary_succeeds
    assert harness.retry_queue.read_text() == ("" if ordinary_succeeds else str(ordinary) + "\n")


# A whole directory moved within one filesystem generates only MOVED_TO,ISDIR
# on the watched parent. No per-file close_write or moved_to event is emitted.
@pytest.mark.parametrize('suffix', ['', '/'])
def test_moved_directory_ingests_supported_children_only(harness, tmp_path, suffix):
    import shlex

    incoming = tmp_path / 'incoming' / 'Author.epub'
    series = incoming / 'Series'
    series.mkdir(parents=True)
    (series / 'Good Book.EPUB').write_bytes(b'complete')
    (incoming / 'second.mobi').write_bytes(b'complete')
    (incoming / 'ignored.epub.part').write_bytes(b'incomplete')
    (incoming / 'book.cwa.json').write_text('{}')
    (incoming / 'cover.jpg').write_bytes(b'cover')
    (harness.watch / 'unrelated.epub').write_bytes(b'unrelated')
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'private.epub').write_bytes(b'outside')
    (incoming / 'symlinked').symlink_to(outside, target_is_directory=True)
    (incoming / 'linked.epub').symlink_to(outside / 'private.epub')
    owned = incoming / 'owned-library'
    owned.mkdir()
    (owned / 'Author').mkdir()
    (owned / 'Author' / 'already-in-library.epub').write_bytes(b'existing')
    target = harness.watch / incoming.name
    incoming.rename(target)
    event = shlex.quote(str(target) + suffix)
    library = shlex.quote(str(target / owned.name))
    processed = harness(f'''
        LIBRARY_FOLDERS=({library})
        handle_event {event} 'MOVED_TO,ISDIR'
        handle_event {event} 'MOVED_TO,ISDIR'
    ''')
    assert sorted(processed) == sorted([
        str(target / 'Series' / 'Good Book.EPUB'), str(target / 'second.mobi'),
    ])
    assert (outside / 'private.epub').read_bytes() == b'outside'


def test_directory_create_does_not_sweep_and_file_move_still_works(harness):
    import shlex

    folder = harness.watch / 'directory.epub'
    folder.mkdir()
    (folder / 'still-being-written.epub').write_bytes(b'partial')
    book = harness.watch / 'normal.epub'
    book.write_bytes(b'complete')
    processed = harness(f'''
        handle_event {shlex.quote(str(folder))} 'CREATE,ISDIR'
        handle_event {shlex.quote(str(book))} 'MOVED_TO'
    ''')
    assert processed == [str(book)]


@pytest.mark.skipif(os.name != 'posix' or not Path('/proc/sys/fs/inotify').exists(), reason='Linux inotify only')
def test_kernel_directory_move_event_reaches_ingest_consumer(harness, tmp_path):
    import ctypes
    import select
    import shlex
    import struct

    incoming = tmp_path / 'drop'
    incoming.mkdir()
    (incoming / 'book.epub').write_bytes(b'complete')
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK)
    assert fd >= 0, ctypes.get_errno()
    in_moved_to, in_isdir = 0x80, 0x40000000
    try:
        assert libc.inotify_add_watch(fd, os.fsencode(harness.watch), in_moved_to) >= 0
        incoming.rename(harness.watch / 'drop')
        assert select.select([fd], [], [], 2)[0]
        record = os.read(fd, 4096)
        _, mask, _, name_length = struct.unpack_from('iIII', record)
        assert mask == in_moved_to | in_isdir
        assert len(record) == 16 + name_length, 'unexpected per-file event'
        name = os.fsdecode(record[16:16 + name_length].split(b'\0', 1)[0])
        assert name == 'drop'
    finally:
        os.close(fd)
    event = shlex.quote(f'MOVED_TO,ISDIR {harness.watch / name}')
    processed = harness(f"printf '%s\\0' {event} | consume_ingest_events \"\"")
    assert processed == [str(harness.watch / name / 'book.epub')]


def test_moved_directory_rejects_outside_symlinks_and_stale_events(harness, tmp_path):
    import shlex

    outside = tmp_path / 'external'
    outside.mkdir()
    (outside / 'book.epub').write_bytes(b'external')
    link = harness.watch / 'link'
    link.symlink_to(outside, target_is_directory=True)
    # A path through a different symlink cannot expand the sweep outside root.
    inner = outside / 'inner'
    inner.mkdir()
    (inner / 'nested.epub').write_bytes(b'external')
    paths = [outside, link, link / 'inner', harness.watch / 'gone', harness.watch]
    processed = harness('\n'.join(f"handle_event {shlex.quote(str(path))} 'MOVED_TO,ISDIR'" for path in paths))
    assert processed == []


def test_moved_directory_leaves_growing_file_for_close_write(harness, tmp_path):
    import shlex

    incoming = tmp_path / 'incoming'
    incoming.mkdir()
    (incoming / 'growing.epub').write_bytes(b'start')
    target = harness.watch / incoming.name
    incoming.rename(target)
    path = shlex.quote(str(target / 'growing.epub'))
    processed = harness(f'''
        is_settled_file() {{ return 1; }}
        sleep() {{ printf 'more' >> {path}; command sleep "$@"; }}
        handle_event {shlex.quote(str(target))} 'MOVED_TO,ISDIR'
        printf 'after-sweep:%s\n' "$(wc -l < "$PROCESSOR_LOG")" >> "$PROCESSOR_LOG"
        unset -f sleep
        handle_event {path} 'CLOSE_WRITE'
    ''')
    assert processed == ['after-sweep:0', str(target / 'growing.epub')]


def test_moved_directory_preserves_literal_filename(harness, tmp_path):
    import shlex

    incoming = tmp_path / 'incoming'
    incoming.mkdir()
    name = "Apostrophe's & [v2] — two\nlines.EPUB"
    (incoming / name).write_bytes(b'complete')
    target = harness.watch / 'Author name'
    incoming.rename(target)
    harness(f"handle_event {shlex.quote(str(target))} 'MOVED_TO,ISDIR'")
    assert harness.processor_log.read_text() == str(target / name) + '\n'


def test_native_consumer_keeps_fragmented_nul_record_and_newline_directory(harness, tmp_path):
    import shlex

    sibling = harness.watch / 'Author'
    sibling.mkdir()
    (sibling / 'unrelated.epub').write_bytes(b'not moved')
    incoming = tmp_path / 'incoming'
    incoming.mkdir()
    (incoming / 'book.epub').write_bytes(b'complete')
    target = harness.watch / 'Author\nother'
    incoming.rename(target)
    first = shlex.quote(f'MOVED_TO,ISDIR {sibling}\n')
    processed = harness(f'''
        {{ printf '%s' {first}; command sleep 1.25; printf '%s\\0' 'other/'; }} | consume_ingest_events ""
    ''')
    assert harness.processor_log.read_text() == str(target / 'book.epub') + '\n'
    assert str(sibling / 'unrelated.epub') not in processed


def test_native_watch_uses_nul_record_format():
    text = RUN_SCRIPT.read_text()
    native = text[text.index('run_inotify_with_fallback()'):]
    assert '--format="%e %w%f%0" --no-newline' in native
    assert 'consume_ingest_events ""' in native


def test_real_inotifywait_directory_move_with_newline(harness, tmp_path):
    import select
    import shlex
    import shutil

    watcher = shutil.which('inotifywait')
    if not watcher or os.name != 'posix' or not Path('/proc/sys/fs/inotify').exists():
        pytest.skip('Linux with inotify-tools required (installed in production image)')
    sibling = harness.watch / 'Author'
    sibling.mkdir()
    (sibling / 'unrelated.epub').write_bytes(b'not moved')
    incoming = tmp_path / 'incoming'
    (incoming / 'Series').mkdir(parents=True)
    (incoming / 'Series' / 'book.epub').write_bytes(b'complete')
    target = harness.watch / 'Author\nother'
    with subprocess.Popen([watcher, '-r', '--format=%e %w%f%0', '--no-newline', '-e', 'moved_to', str(harness.watch)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as process:
        try:
            # A fixture creating the directory before watch registration could
            # accidentally test the startup path rather than the live event.
            for _ in range(5):
                assert select.select([process.stderr], [], [], 3)[0], 'inotifywait did not establish its recursive watch'
                if b'Watches established.' in process.stderr.readline():
                    break
            else:
                pytest.fail('watch never became ready')
            incoming.rename(target)
            payload, _ = process.communicate(timeout=5)
            assert process.returncode == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    assert payload.count(b'\0') == 1 and payload.endswith(b'\0')
    assert payload[:-1].rstrip(b'/') == b'MOVED_TO,ISDIR ' + os.fsencode(target)
    harness(f"printf '%s\\0' {shlex.quote(os.fsdecode(payload[:-1]))} | consume_ingest_events \"\"")
    assert harness.processor_log.read_text() == str(target / 'Series' / 'book.epub') + '\n'


def test_line_framed_polling_cannot_start_a_directory_sweep(harness):
    import shlex

    sibling = harness.watch / 'Author'
    sibling.mkdir()
    (sibling / 'unrelated.epub').write_bytes(b'not moved')
    book = harness.watch / 'normal.epub'
    book.write_bytes(b'complete')
    injected = shlex.quote(f'MOVED_TO,ISDIR {sibling}')
    control = shlex.quote(f'CLOSE_WRITE {book}')
    processed = harness(f"printf '%s\\n' {injected} {control} | consume_ingest_events")
    assert processed == [str(book)]


@pytest.mark.parametrize('retry_exit', [1, 2], ids=['transient', 'busy'])
def test_newline_filename_failure_never_enters_line_retry_queue(harness, tmp_path, retry_exit):
    import shlex

    sibling = harness.watch / 'unrelated.epub'
    sibling.write_bytes(b'not submitted')
    unsafe = harness.watch / 'unrelated.epub\nother.epub'
    unsafe.write_bytes(b'original input')
    ordinary = harness.watch / 'ordinary.epub'
    ordinary.write_bytes(b'ordinary input')
    queue_after_unsafe = tmp_path / 'queue-after-unsafe'
    queue_after_ordinary = tmp_path / 'queue-after-ordinary'
    busy_after_unsafe = tmp_path / 'busy-after-unsafe'
    log = tmp_path / 'stderr'
    q = shlex.quote
    event = q(f'MOVED_TO {unsafe}')
    ordinary_path, unsafe_path = q(str(ordinary)), q(str(unsafe))
    harness(f'''
        run_processor_with_timeout() {{
            printf '%s\\0' "$2" >> "$PROCESSOR_LOG"
            if [ "$2" = {unsafe_path} ]; then return {retry_exit}; fi
            if [ "$2" = {ordinary_path} ] && [ ! -e {q(str(tmp_path / 'ordinary-attempted'))} ]; then
                touch {q(str(tmp_path / 'ordinary-attempted'))}
                return {retry_exit}
            fi
            return 0
        }}
        consume_ingest_events "" < <(printf '%s\\0' {event}) 2> {q(str(log))}
        cp "$QUEUE_FILE" {q(str(queue_after_unsafe))}
        printf '%s\\n' "${{#BUSY_RETRY_PATHS[@]}}" > {q(str(busy_after_unsafe))}
        handle_event {ordinary_path} 'MOVED_TO'
        cp "$QUEUE_FILE" {q(str(queue_after_ordinary))}
        process_retry_queue busy-only
        process_retry_queue all
    ''')
    assert queue_after_unsafe.read_bytes() == b''
    assert busy_after_unsafe.read_text() == '0\n'
    assert queue_after_ordinary.read_bytes() == os.fsencode(ordinary) + b'\n'
    assert harness.retry_queue.read_bytes() == b''
    assert harness.processor_log.read_bytes().split(b'\0') == [
        os.fsencode(unsafe), os.fsencode(ordinary), os.fsencode(ordinary), b'',
    ]
    assert unsafe.read_bytes() == b'original input'
    assert sibling.read_bytes() == b'not submitted'
    assert 'newline' in log.read_text().lower()
    assert 'source retained' in log.read_text().lower()


def test_retry_admission_guard_preserves_existing_queue(harness, tmp_path):
    import shlex

    ordinary = harness.watch / 'ordinary.epub'
    ordinary.write_bytes(b'original')
    harness.retry_queue.write_bytes(os.fsencode(ordinary) + b'\n')
    newline_path = harness.watch / 'bad\nentry.epub'
    newline_path.write_bytes(b'retained')
    outcome = tmp_path / 'outcome'
    q = shlex.quote
    harness(f'''
        if queue_retry_file {q(str(newline_path))}; then
            printf 'admitted' > {q(str(outcome))}
        else
            printf 'rejected' > {q(str(outcome))}
        fi
    ''')
    assert outcome.read_text() == 'rejected'
    assert harness.retry_queue.read_bytes() == os.fsencode(ordinary) + b'\n'
    assert newline_path.read_bytes() == b'retained'


def test_a_copied_folder_is_looked_into_later_and_only_finished_files_are_taken(harness):
    """inotifywait watches a new folder a moment too late to see a small book arrive in it."""
    import shlex

    folder = harness.watch / 'Author' / 'A book'
    folder.mkdir(parents=True)
    (folder / 'finished.epub').write_bytes(b'complete')
    (folder / 'stalled.epub').write_bytes(b'half of it')
    processed = harness(f"""
        CREATED_DIRECTORY_WAIT=2
        is_settled_file() {{ [[ "$1" == *finished.epub ]]; }}
        {{ printf 'CREATE,ISDIR %s\\0' {shlex.quote(str(harness.watch / 'Author'))}; sleep 1; echo early >> "$PROCESSOR_LOG"; sleep 3; }} | consume_ingest_events ""
    """)
    assert processed == ['early', str(folder / 'finished.epub')]
