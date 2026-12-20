# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Regression pins for the library-wide enforcement run in the web UI (fork #1408).

Reported by @stripeymonkey on #1372: the v4.1.30 notes pointed at "one pass from
Settings via the cover and metadata enforcement", and no such control existed.
CWA Settings only has the ``auto_metadata_enforcement`` toggle, which is the
*on-edit* service. The only library-wide pass was ``cover_enforcer.py -all``,
reachable exclusively over ``docker exec``.

Two halves have to hold for the page to work, and each fails silently in a
different way, so both are pinned here.

**Script half.** ``enforce_all_covers()`` printed a total up front and then ran
the loop silently. The status poller derives the progress bar from the LAST
``n/n`` match in the log (``extract_progress``), so without a per-book line the
bar reads 0/0 for the entire run and then jumps to done — on a large library
that is indistinguishable from a hung job. It also printed no end marker, and
``is_cover_enforcer_finished()`` keys the kill thread's exit on exactly that
string, so the watcher thread would spin at 20Hz forever after a completed run.

The end marker is pinned as printed *unconditionally* after the summary
if/elif chain rather than inside a branch. ``enforce_all_covers`` returns
``(False, False, False)`` when the library holds no supported files, which takes
the first branch — marker inside the chain would mean an empty library hangs the
page and leaks the watcher thread.

**Flask half.** The routes and the blueprint registration are pinned
structurally. The routes actually serving is proven against a live container in
the PR, not here; what this file catches is the silent-drop case where the
blueprint is defined but never registered in ``main.py``, which yields a 404 on
a page whose nav button renders fine.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
COVER_ENFORCER = REPO_ROOT / "scripts" / "cover_enforcer.py"
CWA_FUNCTIONS = REPO_ROOT / "cps" / "cwa_functions.py"
LIBRARY_JOBS = REPO_ROOT / "cps" / "services" / "library_jobs.py"
MAIN_PY = REPO_ROOT / "cps" / "main.py"
ADMIN_HTML = REPO_ROOT / "cps" / "templates" / "admin.html"
PAGE_TEMPLATE = REPO_ROOT / "cps" / "templates" / "cwa_cover_enforcer.html"

RUN_ENDED_MARKER = "NextGen Cover & Metadata Enforcement Service - Run Ended: "


def _find_function(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name}() not found")


def _enforce_all_covers() -> ast.FunctionDef:
    return _find_function(ast.parse(COVER_ENFORCER.read_text()), "enforce_all_covers")


# ---------------------------------------------------------------- script half


def test_enforce_all_covers_prints_per_book_progress():
    """The book loop must emit a "n/n" line, or the progress bar never moves.

    extract_progress() takes the LAST (\\d+)/(\\d+) in the log. Pinning that the
    loop is enumerate-driven and prints inside the body, so the denominator is
    the real book count rather than a constant.
    """
    fn = _enforce_all_covers()

    for_loops = [n for n in ast.walk(fn) if isinstance(n, ast.For)]
    assert for_loops, "enforce_all_covers() has no loop over books"

    book_loop = None
    for loop in for_loops:
        if isinstance(loop.iter, ast.Call) and getattr(loop.iter.func, "id", "") == "enumerate":
            book_loop = loop
            break
    assert book_loop is not None, (
        "the book loop must be enumerate()-driven so each book can report its "
        "index; without it there is no per-book n/n for extract_progress()"
    )

    printed = [
        n for n in ast.walk(book_loop)
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "print"
    ]
    assert printed, "no print() inside the book loop — the progress bar cannot move"

    progress_sources = [ast.unparse(n) for n in printed]
    assert any("/" in src and "index" in src.lower() for src in progress_sources), (
        "expected a progress print of the form '... {index}/{total} ...' inside "
        f"the book loop, found: {progress_sources}"
    )


def test_progress_line_is_parseable_by_extract_progress():
    """The emitted shape must satisfy the regex the status route actually uses.

    Pinning the format against extract_progress()'s own regex rather than a
    hand-copied one, so a change to either side goes red.
    """
    from cps.services.library_jobs import extract_progress

    sample = "[cover-metadata-enforcer]: Enforcing book 3/57 ..."
    assert extract_progress(sample) == {"current": 3, "total": 57}, (
        "the progress line format is not parseable by extract_progress()"
    )


def test_run_ended_marker_is_printed_unconditionally_for_all_flag():
    """An empty library must still terminate the watcher thread.

    enforce_all_covers() returns (False, False, False) with no supported files,
    which lands in the first summary branch. If the marker were printed inside
    the if/elif chain, is_cover_enforcer_finished() would never return True and
    kill_cover_enforcer() would spin forever.
    """
    source = COVER_ENFORCER.read_text()
    assert RUN_ENDED_MARKER in source, (
        "cover_enforcer.py prints no run-ended marker; the web UI's kill thread "
        "keys its exit on this exact string"
    )

    tree = ast.parse(source)
    main_fn = _find_function(tree, "main")

    marker_stmt = None
    holder = None
    for node in ast.walk(main_fn):
        for field in ("body", "orelse"):
            for stmt in getattr(node, field, []) or []:
                if RUN_ENDED_MARKER in ast.unparse(stmt):
                    marker_stmt, holder = stmt, node
    assert marker_stmt is not None, "run-ended marker is not printed from main()"

    # The marker must be a sibling of the summary if/elif chain, not a branch of it.
    assert not isinstance(holder, ast.If) or RUN_ENDED_MARKER not in ast.unparse(holder.test), (
        "run-ended marker must not be gated on a summary condition"
    )
    enclosing = ast.unparse(holder)
    assert "n_enforced" not in ast.unparse(marker_stmt), (
        "the marker line must not depend on the enforcement result"
    )
    assert "args.all" in enclosing or "enforce_all_covers" in enclosing, (
        "the marker should be emitted from the -all dispatch branch"
    )


# ----------------------------------------------------------------- flask half


@pytest.mark.parametrize(
    "rule,endpoint",
    [
        ("/cwa-cover-enforcer-overview", "show_cover_enforcer_page"),
        ("/cwa-cover-enforcer-start", "start_cover_enforcer"),
        ("/cover-enforcer-cancel", "cancel_cover_enforcer"),
        ("/cover-enforcer-status", "get_status"),
        ("/cwa-cover-enforcer/log-archive", "show_cover_enforcer_logs"),
    ],
)
def test_enforcement_routes_declared(rule: str, endpoint: str):
    """Each route exists on the cover_enforcer_ui blueprint."""
    source = CWA_FUNCTIONS.read_text()
    assert "cover_enforcer_ui = Blueprint(" in source, "blueprint is not defined"
    pattern = rf"@cover_enforcer_ui\.route\(\s*['\"]{re.escape(rule)}['\"]"
    assert re.search(pattern, source), f"no cover_enforcer_ui route for {rule}"
    assert re.search(rf"def {endpoint}\(", source), f"handler {endpoint}() missing"


def test_enforcement_routes_are_admin_gated():
    """A library-wide rewrite of every ebook file must not be reachable by a
    normal user. Every handler in the block carries @admin_required."""
    source = CWA_FUNCTIONS.read_text()
    block = source[source.index("CWA COVER & METADATA ENFORCEMENT SERVICE"):]
    routes = re.findall(
        r"@cover_enforcer_ui\.route\([^)]*\)\s*(.*?)\s*def \w+\(",
        block,
        flags=re.DOTALL,
    )
    assert routes, "no cover_enforcer_ui routes found to check"
    for decorators in routes:
        assert "@admin_required" in decorators, (
            f"an enforcement route is not admin-gated: {decorators!r}"
        )


def test_blueprint_is_registered_in_main():
    """Defined-but-unregistered is the silent-404 failure mode."""
    main_src = MAIN_PY.read_text()
    assert "cover_enforcer_ui" in main_src, (
        "cover_enforcer_ui is never imported in cps/main.py — every route 404s "
        "while the admin nav button still renders"
    )
    assert re.search(r"register_blueprint\(\s*cover_enforcer_ui\s*\)", main_src), (
        "cover_enforcer_ui imported but never registered"
    )


def test_admin_page_links_to_the_run():
    """The control has to be discoverable — that gap is what #1408 is about."""
    admin_src = ADMIN_HTML.read_text()
    assert "cover_enforcer_ui.show_cover_enforcer_page" in admin_src, (
        "admin page has no link to the enforcement run"
    )


def test_page_template_exists_and_polls_status():
    """The page must poll its OWN status endpoint.

    Pinned against the ``url_for`` endpoint name rather than the URL string:
    the template resolves the route through Flask, which is what keeps it
    working under a reverse-proxy subpath. The failure this guards is a
    copy-paste of the epub fixer page still pointing at
    ``epub_fixer.get_status`` — the page would render and poll happily while
    showing a different service's log.
    """
    assert PAGE_TEMPLATE.exists(), "cwa_cover_enforcer.html is missing"
    tpl = PAGE_TEMPLATE.read_text()
    assert "cover_enforcer_ui.get_status" in tpl, (
        "page never polls its own status endpoint"
    )
    for foreign in ("epub_fixer.", "convert_library."):
        assert foreign not in tpl, (
            f"template still references {foreign} — leftover from the copied page"
        )


def test_page_reacts_to_both_terminal_markers():
    """The poller stops on completion AND on user cancellation.

    Both strings are produced elsewhere (the script prints one, the kill thread
    appends the other), so a change on either side that misses the template
    leaves the page spinning after the run is over.
    """
    tpl = PAGE_TEMPLATE.read_text()
    assert RUN_ENDED_MARKER.rstrip() in tpl, (
        "page does not detect the run-ended marker; it polls forever after a "
        "completed run"
    )
    cancel_marker = "TERMINATED BY USER AT"
    assert cancel_marker in tpl, "page does not detect a user cancellation"
    assert cancel_marker in LIBRARY_JOBS.read_text(), (
        "kill thread no longer writes the cancellation marker the page waits for"
    )


# ------------------------------------------------------ security fixes (review #1410)
#
# The cross-family review on #1410 found five HIGH issues in the first cut of this
# feature. These pin the fixes. Every one of them fails against that first cut, which is
# the bar the rest of this file's route tests do not meet — they search source text and
# stay green if the feature stops working.


def test_status_is_rendered_as_text_not_html():
    """Stored XSS: the run log is library content, and it was going through innerHTML.

    OBSERVED in review: `innerHTML = get.status.replace(/\\n/g, "<br>")`. The log is the
    enforcer's stdout, which prints book titles, authors and filenames. Anyone who can
    upload a book can put HTML in a title, so this executed in an ADMIN's session on this
    page — a privilege escalation from any upload-capable user.

    The newlines the `<br>` substitution existed for are handled by `white-space` now.
    """
    tpl = PAGE_TEMPLATE.read_text()

    # Strip comments/prose so the words "innerHTML" in the rationale don't fail this.
    code = re.sub(r"\{#.*?#\}", "", tpl, flags=re.S)
    code = re.sub(r"//.*", "", code)

    assert "innerHTML" not in code, (
        "the run log is assigned with innerHTML; it contains user-controllable library "
        "metadata and will execute as HTML in the admin's session"
    )
    assert re.search(r'innerStatus"\)\.textContent\s*=', code), (
        "the status must be written with textContent"
    )
    assert "white-space: pre-wrap" in tpl, (
        "textContent without pre-wrap collapses the log onto one line"
    )


def test_page_invokes_the_actions_with_post():
    """A POST-only route is only reachable if the page stopped using <a href>."""
    tpl = PAGE_TEMPLATE.read_text()
    assert 'method: "POST"' in tpl, "the page never POSTs; the buttons cannot work"
    for endpoint in ("start_cover_enforcer", "cancel_cover_enforcer"):
        assert not re.search(rf"<a[^>]*url_for\('cover_enforcer_ui\.{endpoint}'\)", tpl), (
            f"{endpoint} is still a plain link, which issues a GET"
        )


def test_download_handler_lets_http_errors_through():
    """abort() raises HTTPException, which `except Exception` swallowed.

    403 and 404 both came back as 400 — collapsing exactly the distinction the checks
    above them exist to make.
    """
    # NB: cwa_functions.py defines THREE functions called download_current_log, one per
    # log-owning blueprint. _find_function returns the first, which is a different
    # blueprint's. Slice to this feature's route explicitly.
    source = CWA_FUNCTIONS.read_text()
    start = source.index(
        "@cover_enforcer_ui.route('/cwa-cover-enforcer/download-current-log")
    end = source.index("@cover_enforcer_ui.route('/cwa-cover-enforcer-start")
    fn = _find_function(ast.parse(source[start:end].lstrip()), "download_current_log")
    handlers = [n for n in ast.walk(fn) if isinstance(n, ast.ExceptHandler)]
    names = [ast.unparse(h.type) if h.type else "" for h in handlers]
    assert "HTTPException" in " ".join(names), (
        "HTTPException is not re-raised; abort(403)/abort(404) are rewritten to 400"
    )
    http_idx = next(i for i, n in enumerate(names) if "HTTPException" in n)
    broad_idx = next((i for i, n in enumerate(names) if n == "Exception"), None)
    if broad_idx is not None:
        assert http_idx < broad_idx, "HTTPException must be caught before Exception"


def test_poll_survives_a_failed_request():
    """One failed poll used to stop the page updating for the rest of the run.

    The catch logged to console and fell through to `get.status` on an undefined `get`,
    which threw before the setTimeout at the bottom — so polling silently never resumed
    and the user saw a frozen page with no error.
    """
    tpl = PAGE_TEMPLATE.read_text()
    # Body of the FIRST catch (the status poller's), from after its opening brace to the
    # matching close.
    opener = "} catch (e) {"
    body_start = tpl.index(opener) + len(opener)
    catch_block = tpl[body_start:tpl.index("}", body_start)]
    assert "setTimeout" in catch_block or "return" in catch_block, (
        "the catch neither reschedules nor returns; execution falls through to a "
        "dereference of the undefined response"
    )
    assert "res.ok" in tpl, "a non-2xx response is treated as a successful poll"
    assert "enforcerMessage" in tpl, "poll failures are not surfaced to the user"


def test_polling_chains_cannot_stack():
    """Pressing Start with a poll in flight must not leave two chains running.

    Introduced by the retry fix, not present in the original: the in-flight request
    resolves after the restart and schedules its own next tick, so two chains poll at
    once and only the last to assign `timeout` can ever be cleared. Every chain now
    carries the generation it started under and retires when superseded.
    """
    tpl = PAGE_TEMPLATE.read_text()
    assert "pollGeneration" in tpl, "no generation guard on the polling chain"
    assert tpl.count("generation !== pollGeneration") >= 2, (
        "both the success path and the retry path must retire a superseded chain"
    )
    # Every scheduled continuation must carry its generation forward, or the guard is
    # defeated by a bare re-entry that adopts the current generation.
    assert "setTimeout(getStatus," not in tpl, (
        "a continuation is scheduled without passing its generation"
    )
    assert "restartPolling" in tpl, "Start does not go through the generation bump"



# The run claim, the watcher and cancel now live in cps/services/library_jobs.py, shared
# by all three library-wide jobs. Their regressions from the #1410 review rounds (claim
# before truncate, release on every exit, spawn and log failures that end the run,
# reaping before the marker, lock clean-up only for an owned child) are pinned as
# behaviour in test_3097_library_job_claims.py.
