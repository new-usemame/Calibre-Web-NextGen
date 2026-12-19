# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Guard that `docker build .` works for someone with no credentials (#943).

Python and kepubify are mirrored into ghcr.io/new-usemame/pbs-cache so the image
build does not depend on the GitHub release CDN, which intermittently 404s the
Actions egress. That mirror package is private, and for a while the Dockerfile
made it a *hard* build requirement:

    FROM ghcr.io/new-usemame/pbs-cache:cpython-... AS pbs_mirror

so `docker build .` died at the first stage with `error from registry:
unauthorized` for anyone outside the org. A contributor could not build, and
therefore could not test — #940 is the concrete cost: a plausible-looking change
to the init script that would have broken fresh installs and every PUID != 911
install, submitted by someone who had no way to run it.

The fix keeps the mirror for CI and makes it opt-in. `PBS_SOURCE` selects the
source; it defaults to `upstream` (public release CDN, no credentials), and the
CI image builds pass `PBS_SOURCE=ghcr`. BuildKit only resolves stages the
selected target actually reaches, so a default build never touches the private
package.

These tests fail on the pre-fix Dockerfile (no PBS_SOURCE, mirror reachable by
default) and on the two regressions that would quietly undo the fix: flipping
the default back to `ghcr` (locks contributors out again), or dropping
`PBS_SOURCE=ghcr` from a CI build (silently returns that build to the flaky CDN).
"""

import hashlib
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest


# Pure file parsing, no Docker and no network — mark `unit` so CI's
# `pytest -m "smoke or unit"` selector actually collects the module.
pytestmark = pytest.mark.unit


REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "Dockerfile"
WORKFLOWS = REPO_ROOT / ".github" / "workflows"

PRIVATE_MIRROR = "ghcr.io/new-usemame/pbs-cache"

# The one approved deviation from a bare `PBS_SOURCE=ghcr`, pinned byte-for-byte
# so a *different* conditional cannot slip in unreviewed (#1263).
#
# A fork PR's `GITHUB_TOKEN` is read-only and scoped to the fork, and `packages:
# read` on it does not extend to a private package in this owner's scope — the
# GHCR login step succeeds and the manifest pull still 403s. So a fork build
# takes the credential-free upstream path, the same one a contributor's local
# `docker build .` already uses.
#
# Every non-fork context still resolves to `ghcr`: on pushes, tags and
# `workflow_dispatch` there is no `pull_request` payload, so the left operand is
# null, `null == true` is false, and the `||` returns `'ghcr'`. Same-repo PRs
# have `fork == false`.
FORK_AWARE_PBS_SOURCE = (
    "PBS_SOURCE=${{ github.event.pull_request.head.repo.fork == true "
    "&& 'upstream' || 'ghcr' }}"
)

# These events can be reached from, or delegated by, a pull-request context.
# Only ordinary `pull_request` is proven by the classifier shell below; the
# privileged/callable variants require a separate threat model and therefore
# fail closed if an image-building workflow acquires one.
PR_REACHABLE_TRIGGERS = {
    "pull_request",
    "pull_request_target",
    "merge_group",
    "workflow_call",
    "workflow_run",
}


def _workflow_triggers(workflow: str) -> set[str]:
    """The event names a workflow is registered for.

    `on:` is the YAML 1.1 boolean `True` after parsing, not the string "on".
    """
    import yaml

    data = yaml.safe_load((WORKFLOWS / workflow).read_text()) or {}
    on = data.get(True, data.get("on")) or {}
    if isinstance(on, str):
        return {on}
    return set(on)


def _is_shell_image_build(step: dict) -> bool:
    """Whether a shell step invokes a Docker image build."""
    return bool(
        re.search(
            r"\bdocker\s+(?:buildx\s+build|build)\b",
            str(step.get("run") or ""),
        )
    )


def _local_composite_steps(step: dict, workflows: Path) -> tuple[Path, list[dict]] | None:
    """Resolve a repository-local composite action used by ``step``."""
    import yaml

    uses = str(step.get("uses") or "")
    if not uses.startswith("./"):
        return None

    repo_root = workflows.parent.parent
    action_path = repo_root / uses[2:]
    candidates = (
        (action_path / "action.yml", action_path / "action.yaml")
        if action_path.is_dir()
        else (action_path,)
    )
    definition = next((path for path in candidates if path.is_file()), None)
    if definition is None:
        return None

    data = yaml.safe_load(definition.read_text(encoding="utf-8")) or {}
    runs = data.get("runs") or {}
    if runs.get("using") != "composite":
        return None
    return definition.resolve(), [
        child for child in runs.get("steps") or [] if isinstance(child, dict)
    ]


def _image_build_steps(workflows: Path = WORKFLOWS) -> list[tuple[str, str, dict]]:
    """Every image-build step reachable from every workflow.

    Discovered, not listed: a hand-maintained allowlist is how the `tests.yml`
    image build was missed in the first place, which is exactly the regression
    this module claims to prevent. Both action-based builds and Docker shell
    commands are included, including those hidden in repository-local composite
    actions. Returns (workflow, job, leaf build step) triples.
    """
    import yaml

    found: list[tuple[str, str, dict]] = []

    def visit_step(
        workflow: str,
        job_name: str,
        step: dict,
        action_stack: frozenset[Path] = frozenset(),
    ) -> None:
        uses = str(step.get("uses") or "")
        if uses.startswith("docker/build-push-action") or _is_shell_image_build(step):
            found.append((workflow, job_name, step))

        composite = _local_composite_steps(step, workflows)
        if composite is None:
            return
        definition, children = composite
        if definition in action_stack:
            return
        next_stack = action_stack | {definition}
        for child in children:
            visit_step(workflow, job_name, child, next_stack)

    for path in sorted(workflows.glob("*.yml")) + sorted(workflows.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for job_name, job in (data.get("jobs") or {}).items():
            for step in (job or {}).get("steps") or []:
                if not isinstance(step, dict):
                    continue
                visit_step(path.name, job_name, step)
    return found


def _fork_unreachable_through_classifier(
    workflow: str,
    job_name: str,
    tmp_path: Path,
) -> str | None:
    """Return why a bare-mirror build is not proven unreachable from forks.

    The proof has two halves: the build job must depend *only* on a classifier
    output being true, and that output must evaluate false for a fork even when
    the classifier says the changed path requires a build. Executing the
    workflow's own classifier shell prevents a comment or familiar-looking
    substring from satisfying a guard whose behavior was weakened (Class 9b).
    """
    import yaml

    data = yaml.safe_load((WORKFLOWS / workflow).read_text()) or {}
    jobs = data.get("jobs") or {}
    job = jobs.get(job_name) or {}
    condition = str(job.get("if") or "").strip()
    match = re.fullmatch(
        r"needs\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)\s*==\s*'true'",
        condition,
    )
    if not match:
        return f"job `if` is not an exclusive classifier-output gate: {condition!r}"
    classifier_name, output_name = match.groups()

    needs = job.get("needs") or []
    if isinstance(needs, str):
        needs = [needs]
    if classifier_name not in needs:
        return f"job does not declare `needs: {classifier_name}`"

    classifier = jobs.get(classifier_name) or {}
    output_expr = str((classifier.get("outputs") or {}).get(output_name) or "").strip()
    output_match = re.fullmatch(
        r"\$\{\{\s*steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)\s*}}",
        output_expr,
    )
    if not output_match:
        return f"classifier output is not wired to a step output: {output_expr!r}"
    step_id, step_output = output_match.groups()
    if step_output != output_name:
        return (
            f"classifier job exposes {output_name!r} from a differently named "
            f"step output {step_output!r}"
        )

    classifier_step = next(
        (
            step
            for step in classifier.get("steps") or []
            if isinstance(step, dict) and step.get("id") == step_id
        ),
        None,
    )
    if classifier_step is None:
        return f"classifier step {step_id!r} does not exist"
    fork_expr = re.sub(
        r"\s+", "", str((classifier_step.get("env") or {}).get("IS_FORK") or "")
    )
    if fork_expr != "${{github.event.pull_request.head.repo.fork==true}}":
        return f"IS_FORK is not sourced from the PR head repository: {fork_expr!r}"

    script = str(classifier_step.get("run") or "").replace(
        "${{ github.event_name }}", "pull_request"
    )
    if "${{" in script:
        return "classifier shell contains an unevaluated GitHub expression"

    stub_dir = tmp_path / f"{workflow}-{job_name}"
    stub_dir.mkdir()
    (stub_dir / "git").write_text(
        "#!/bin/sh\nprintf 'cps/ub.py\\n'\n", encoding="utf-8"
    )
    (stub_dir / "python3").write_text(
        "#!/bin/sh\n"
        "printf 'frontend=false\\nbuild=true\\nconcurrency=true\\nimage=true\\n' "
        '>> "$GITHUB_OUTPUT"\n',
        encoding="utf-8",
    )
    (stub_dir / "git").chmod(0o755)
    (stub_dir / "python3").chmod(0o755)

    def classify(is_fork: bool) -> tuple[int, str, str]:
        output = stub_dir / ("fork.out" if is_fork else "same-repo.out")
        env = {
            **os.environ,
            "PATH": f"{stub_dir}:/usr/bin:/bin",
            "BASE_SHA": "base",
            "CONCURRENCY": "true",
            "GITHUB_EVENT_NAME": "pull_request",
            "HEAD_SHA": "head",
            "IMAGE": "true",
            "IS_FORK": "true" if is_fork else "false",
            "GITHUB_OUTPUT": str(output),
        }
        proc = subprocess.run(
            ["/bin/bash", "-c", script],
            cwd=REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return (
            proc.returncode,
            output.read_text(encoding="utf-8") if output.exists() else "",
            proc.stderr,
        )

    fork_rc, fork_output, fork_stderr = classify(True)
    same_rc, same_output, same_stderr = classify(False)
    if fork_rc != 0 or same_rc != 0:
        return (
            "classifier shell could not be evaluated: "
            f"fork rc={fork_rc} stderr={fork_stderr!r}; "
            f"same-repo rc={same_rc} stderr={same_stderr!r}"
        )

    def last_output(text: str, name: str) -> str | None:
        values = [
            line.split("=", 1)[1]
            for line in text.splitlines()
            if line.startswith(f"{name}=")
        ]
        return values[-1] if values else None

    fork_value = last_output(fork_output, output_name)
    same_value = last_output(same_output, output_name)
    if fork_value != "false" or same_value != "true":
        return (
            f"classifier must produce {output_name}=false for a fork and true "
            "for the same concurrency-shaped PR; got "
            f"fork={fork_value!r}, same-repo={same_value!r}"
        )
    return None


@pytest.fixture(scope="module")
def dockerfile_text() -> str:
    return DOCKERFILE.read_text()


def _stage_bodies(text: str) -> dict[str, str]:
    """Map `AS <name>` stage name -> the text of that stage."""
    froms = list(re.finditer(r"^FROM\s+(?:--platform=\S+\s+)?(?P<image>\S+)(?:\s+AS\s+(?P<name>\S+))?", text, re.MULTILINE))
    bodies: dict[str, str] = {}
    for i, m in enumerate(froms):
        if not m.group("name"):
            continue
        end = froms[i + 1].start() if i + 1 < len(froms) else len(text)
        bodies[m.group("name")] = text[m.start():end]
    return bodies


def test_pbs_source_defaults_to_credential_free_upstream(dockerfile_text: str) -> None:
    """`PBS_SOURCE` must be global and default to `upstream`.

    It has to be global because a FROM line can only interpolate a global ARG,
    and it has to default to `upstream` because the default is what a
    contributor's bare `docker build .` gets — that is the whole bug.
    """
    match = re.search(r"^ARG PBS_SOURCE=(\S+)", dockerfile_text, re.MULTILINE)
    assert match, "Dockerfile must declare `ARG PBS_SOURCE=<default>`"

    first_from = re.search(r"^FROM\b", dockerfile_text, re.MULTILINE)
    assert first_from and match.start() < first_from.start(), (
        "ARG PBS_SOURCE must be declared before the first FROM (global scope), "
        "otherwise the selector FROM lines cannot interpolate it."
    )
    assert match.group(1) == "upstream", (
        f"PBS_SOURCE defaults to {match.group(1)!r}, so a credential-free "
        f"`docker build .` resolves the PRIVATE {PRIVATE_MIRROR} package and "
        f"fails with `unauthorized` (#943). The default must be `upstream`; CI "
        f"opts into the mirror with PBS_SOURCE=ghcr."
    )


def test_mirror_is_selected_indirectly_not_hardwired(dockerfile_text: str) -> None:
    """The stages everything downstream COPYs from must be selectors, so the
    private mirror is only reachable when PBS_SOURCE=ghcr."""
    for stage in ("pbs", "kepubify"):
        assert re.search(
            rf"^FROM\s+{stage}_\$\{{PBS_SOURCE\}}\s+AS\s+{stage}_mirror\b",
            dockerfile_text,
            re.MULTILINE,
        ), (
            f"Expected `FROM {stage}_${{PBS_SOURCE}} AS {stage}_mirror`. Naming the "
            f"private mirror directly as {stage}_mirror makes it a hard build "
            f"requirement and locks contributors out (#943)."
        )


def test_default_build_reaches_no_private_mirror(dockerfile_text: str) -> None:
    """No stage reachable under the default (`upstream`) may reference the
    private package. Only the explicitly-opt-in `*_ghcr` stages may."""
    bodies = _stage_bodies(dockerfile_text)
    for stage in ("pbs_upstream", "kepubify_upstream"):
        assert stage in bodies, f"Missing credential-free `{stage}` stage"
        assert PRIVATE_MIRROR not in bodies[stage], (
            f"Stage {stage} references the private {PRIVATE_MIRROR}; it is the "
            f"fallback a contributor gets and must need no credentials."
        )

    referencing = {name for name, body in bodies.items() if PRIVATE_MIRROR in body}
    assert referencing <= {"pbs_ghcr", "kepubify_ghcr"}, (
        f"Only the opt-in *_ghcr stages may reference {PRIVATE_MIRROR}; found it "
        f"in {sorted(referencing - {'pbs_ghcr', 'kepubify_ghcr'})}."
    )


def test_both_sources_follow_the_same_version_pins(dockerfile_text: str) -> None:
    """The upstream fallback must download the versions the global pins name.

    If the two sources drift, contributors build against a different Python or
    kepubify than production ships, and their testing stops meaning anything —
    a subtler version of the same bug.
    """
    bodies = _stage_bodies(dockerfile_text)

    pbs = bodies["pbs_upstream"]
    assert "${PYTHON_BUILD_STANDALONE_RELEASE}" in pbs and "${PYTHON_VERSION}" in pbs, (
        "pbs_upstream must interpolate PYTHON_VERSION and "
        "PYTHON_BUILD_STANDALONE_RELEASE so it tracks the global pins."
    )
    assert "${KEPUBIFY_RELEASE}" in bodies["kepubify_upstream"], (
        "kepubify_upstream must interpolate KEPUBIFY_RELEASE so it tracks the global pin."
    )

    # The stages must re-declare the pins bare, or they inherit the empty string
    # and build a malformed URL (the #544 failure mode).
    for stage, args in (
        ("pbs_upstream", ("PYTHON_VERSION", "PYTHON_BUILD_STANDALONE_RELEASE")),
        ("kepubify_upstream", ("KEPUBIFY_RELEASE",)),
    ):
        for arg in args:
            assert re.search(rf"^ARG {arg}\s*$", bodies[stage], re.MULTILINE), (
                f"Stage {stage} must re-declare `ARG {arg}` (bare) to inherit the "
                f"global default; without it the download URL renders empty and 404s."
            )


def test_kepubify_build_name_matches_what_it_is_built_from(dockerfile_text: str) -> None:
    """CI reuses a mirrored kepubify by this name, so a changed input needs a new one.

    Otherwise an update to Go or a library is merged and the image keeps
    shipping the old binary (#3090).
    """
    pins = dict(re.findall(r"^ARG (KEPUBIFY_\w+)=(\S+)", dockerfile_text, re.MULTILINE))
    stage = [line for line in _stage_bodies(dockerfile_text)["kepubify_upstream"].splitlines()
             if line.strip() and not line.startswith("#")]
    digest = hashlib.sha256("\n".join([pins["KEPUBIFY_RELEASE"], pins["KEPUBIFY_COMMIT"], *stage]).encode())
    for name in ("go.mod", "go.sum"):
        digest.update((REPO_ROOT / "docker" / "kepubify" / name).read_bytes())
    go_version = re.search(r"golang:([\d.]+)", stage[0]).group(1)
    expected = f"go{go_version}-{digest.hexdigest()[:8]}"
    assert pins["KEPUBIFY_BUILD"] == expected, f"Set ARG KEPUBIFY_BUILD={expected} in the Dockerfile."


def test_upstream_fallback_produces_what_downstream_copies(dockerfile_text: str) -> None:
    """The fallback stages must expose the exact paths the later stages COPY."""
    bodies = _stage_bodies(dockerfile_text)
    assert "/python.tar.gz" in bodies["pbs_upstream"], (
        "pbs_upstream must produce /python.tar.gz — that is what the dependencies "
        "stage COPYs from pbs_mirror."
    )
    assert "/kepubify" in bodies["kepubify_upstream"], (
        "kepubify_upstream must produce /kepubify."
    )
    # kepubify is COPYd straight to /usr/bin and executed, so it must be executable.
    assert "chmod 755 /kepubify" in bodies["kepubify_upstream"], (
        "kepubify_upstream must chmod 755 /kepubify; the GHCR mirror ships it "
        "already executable, so the fallback has to match or kepubify won't run."
    )


def _pbs_source_selector(step: dict) -> list[str]:
    """The `PBS_SOURCE=` lines a build step passes, verbatim."""
    build_args = str((step.get("with") or {}).get("build-args", ""))
    selectors = [
        line.strip()
        for line in build_args.splitlines()
        if line.strip().startswith("PBS_SOURCE=")
    ]
    try:
        words = shlex.split(str(step.get("run") or ""), comments=False, posix=True)
    except ValueError:
        return selectors
    for index, word in enumerate(words):
        if word == "--build-arg" and index + 1 < len(words):
            candidate = words[index + 1]
        elif word.startswith("--build-arg="):
            candidate = word.removeprefix("--build-arg=")
        else:
            continue
        if candidate.startswith("PBS_SOURCE="):
            selectors.append(candidate)
    return selectors


def test_shell_and_local_composite_image_builds_are_discovered(tmp_path: Path) -> None:
    workflows = tmp_path / ".github" / "workflows"
    action = tmp_path / ".github" / "actions" / "image"
    workflows.mkdir(parents=True)
    action.mkdir(parents=True)
    (workflows / "images.yml").write_text(
        """
name: images
on: push
jobs:
  direct:
    runs-on: ubuntu-latest
    steps:
      - run: docker buildx build --push --build-arg PBS_SOURCE=ghcr .
  composite:
    runs-on: ubuntu-latest
    steps:
      - uses: ./.github/actions/image
""".lstrip(),
        encoding="utf-8",
    )
    (action / "action.yml").write_text(
        """
name: image
runs:
  using: composite
  steps:
    - shell: bash
      run: docker build --build-arg=PBS_SOURCE=ghcr .
""".lstrip(),
        encoding="utf-8",
    )

    builds = _image_build_steps(workflows)
    assert [(workflow, job) for workflow, job, _step in builds] == [
        ("images.yml", "direct"),
        ("images.yml", "composite"),
    ]
    assert [_pbs_source_selector(step) for _workflow, _job, step in builds] == [
        ["PBS_SOURCE=ghcr"],
        ["PBS_SOURCE=ghcr"],
    ]


def test_merge_queue_is_treated_as_pull_request_reachable() -> None:
    assert "merge_group" in PR_REACHABLE_TRIGGERS


def test_every_ci_image_build_selects_a_pbs_source_explicitly() -> None:
    """Every discovered CI image build must set `PBS_SOURCE` exactly once.

    Omitting it does not fail anything — it silently sends that build back to
    the release CDN that 404d the Actions egress and broke every image build.
    Asserted per discovered build step, so a newly added build job (or one that
    a hand-maintained allowlist would miss) cannot quietly ship unpinned.

    Only two values are allowed: the bare `ghcr` pin, or the fork-aware selector
    pinned above. Anything else — including a differently-worded conditional —
    fails here and has to be reviewed rather than absorbed.
    """
    steps = _image_build_steps()
    assert steps, "found no image-build steps to check"

    offenders: list[str] = []
    for workflow, job, step in steps:
        selectors = _pbs_source_selector(step)
        if len(selectors) != 1:
            offenders.append(
                f"{workflow}:{job}: expected exactly one PBS_SOURCE= line, "
                f"found {len(selectors)}"
            )
        elif selectors[0] not in ("PBS_SOURCE=ghcr", FORK_AWARE_PBS_SOURCE):
            offenders.append(f"{workflow}:{job}: {selectors[0]!r}")

    assert not offenders, (
        f"Unapproved PBS_SOURCE selection: {offenders}. A build with no "
        f"PBS_SOURCE silently falls back to the flaky release CDN; a build with "
        f"an ad-hoc conditional is how the fork/non-fork split gets it wrong."
    )


def test_pull_request_image_builds_do_not_hand_forks_the_private_mirror(
    tmp_path: Path,
) -> None:
    """A PR build must be fork-aware or proven unreachable from forks (#1263).

    A fork PR cannot pull the private mirror — the GHCR login succeeds and the
    manifest HEAD still 403s, because `packages: read` on a fork's read-only
    token does not reach a private package in this owner's scope. Pinning the
    bare mirror on a PR-triggered build therefore fails every community build PR
    on infrastructure rather than on their change, before the Dockerfile is even
    read.

    Discovered from the workflow triggers, not from a job allowlist: a new
    PR-triggered image build inherits this requirement automatically. A build
    may keep the safer literal mirror pin only when its job is exclusively
    gated by a classifier output whose actual shell behavior is false for a
    fork and true for the same concurrency-shaped PR.
    """
    pr_builds = [
        (workflow, job, step)
        for workflow, job, step in _image_build_steps()
        if PR_REACHABLE_TRIGGERS & _workflow_triggers(workflow)
    ]
    assert pr_builds, (
        "found no pull_request-triggered image build; if the integration build "
        "stopped running on PRs, community build PRs lost their only coverage"
    )

    offenders: list[str] = []
    for workflow, job, step in pr_builds:
        triggers = _workflow_triggers(workflow)
        unsupported = (triggers & PR_REACHABLE_TRIGGERS) - {"pull_request"}
        if unsupported:
            offenders.append(
                f"{workflow}:{job}: image build has unsupported PR-reachable "
                f"trigger(s) {sorted(unsupported)}"
            )
            continue
        selectors = _pbs_source_selector(step)
        if selectors == [FORK_AWARE_PBS_SOURCE]:
            continue
        if selectors != ["PBS_SOURCE=ghcr"]:
            offenders.append(f"{workflow}:{job}: unapproved selector {selectors}")
            continue
        failure = _fork_unreachable_through_classifier(workflow, job, tmp_path)
        if failure:
            offenders.append(
                f"{workflow}:{job}: bare mirror is fork-reachable: {failure}"
            )

    assert not offenders, (
        "These PR-triggered image builds neither use the fork-aware PBS_SOURCE "
        "selector nor prove that their literal private-mirror build is "
        f"unreachable from forks: {offenders}. Fork PRs will 403 on the private "
        "mirror (#1263)."
    )


def test_dev_image_workflow_trigger_set_is_security_pinned() -> None:
    """A privileged/callable trigger must not bypass the ordinary-PR fork gate.

    In particular, `pull_request_target` would execute the workflow from the
    base repository and its event name would skip the classifier's
    `pull_request` branch. Pinning the complete trigger set catches that change
    even when checkout is hidden behind BUILD_REF/GITHUB_ENV indirection.
    """
    triggers = _workflow_triggers("docker-image-build-dev.yml")
    assert triggers == {"push", "pull_request", "workflow_dispatch"}, (
        "docker-image-build-dev.yml trigger set changed. Image publication is "
        "proven safe only for push, ordinary pull_request, and explicit "
        f"workflow_dispatch; got {sorted(triggers)}"
    )


def test_non_pull_request_image_builds_keep_the_bare_mirror_pin() -> None:
    """Builds that never see a fork must stay on the literal `ghcr` pin.

    The fork-aware selector is a concession to a credential boundary that only
    exists on `pull_request`. Spreading it to the dev/release builds would let
    a published image quietly come from the flaky CDN if the expression ever
    evaluated wrong.
    """
    offenders = [
        f"{workflow}:{job}: {selectors}"
        for workflow, job, step in _image_build_steps()
        if not (PR_REACHABLE_TRIGGERS & _workflow_triggers(workflow))
        for selectors in [_pbs_source_selector(step)]
        if selectors != ["PBS_SOURCE=ghcr"]
    ]
    assert not offenders, (
        f"These builds never run on a fork PR and must pin PBS_SOURCE=ghcr "
        f"literally: {offenders}."
    )


def test_build_args_carry_no_comment_lines() -> None:
    """`build-args` is parsed line-by-line into KEY=VALUE.

    A `# explanation` line inside the block is not a comment to the action — it
    becomes a malformed build-arg. Keep prose above the `build-args:` key.
    """
    offenders: list[str] = []
    for workflow, job, step in _image_build_steps():
        for line in str((step.get("with") or {}).get("build-args", "")).splitlines():
            if line.strip().startswith("#"):
                offenders.append(f"{workflow}:{job}: {line.strip()[:50]}")
    assert not offenders, (
        f"Comment lines inside build-args are passed to the builder as "
        f"build-args, not ignored: {offenders}"
    )


@pytest.mark.parametrize(
    ("event_name", "is_fork", "dry_run"),
    [
        ("pull_request", True, False),
        ("pull_request", False, False),
        ("push", False, False),
        ("workflow_dispatch", False, False),
        ("workflow_dispatch", False, True),
    ],
)
def test_builds_selecting_the_mirror_authenticate_to_ghcr(
    event_name: str, is_fork: bool, dry_run: bool,
) -> None:
    """A job that pins the mirror must also log in to GHCR.

    The package is private, so `PBS_SOURCE=ghcr` without a login fails to pull.
    The release workflow used to skip its GHCR login on dry-runs while still
    selecting the mirror, so `workflow_dispatch` dry-runs could never build.
    """
    import yaml

    def login_runs(step: dict) -> bool:
        # Evaluate the login decision for each credential context. Skipping
        # login is valid when the build uses the public upstream source.
        condition = step.get("if", True)
        if isinstance(condition, bool):
            return condition
        expression = str(condition).strip()
        expression = expression.removeprefix("${{").removesuffix("}}").strip()
        values = {
            "github.event_name": event_name,
            "github.event.pull_request.head.repo.fork": is_fork,
            "inputs.dry_run": dry_run,
            "github.event.inputs.dry_run": str(dry_run).lower(),
            "true": True,
            "false": False,
        }
        # Substitute whole tokens once, preserving quoted strings and making
        # unsupported contexts fail visibly instead of assuming a login ran.
        expression = re.sub(
            r"'[^']*'|[A-Za-z_][A-Za-z_0-9.]*",
            lambda match: match[0] if match[0].startswith("'") else repr(values[match[0]]),
            expression,
        )
        expression = expression.replace("&&", " and ").replace("||", " or ")
        return bool(eval(expression, {"__builtins__": {}}))

    offenders: list[str] = []
    for workflow, job, build in _image_build_steps():
        if is_fork and _pbs_source_selector(build) == [FORK_AWARE_PBS_SOURCE]:
            continue  # This context selects upstream and needs no GHCR login.
        data = yaml.safe_load((WORKFLOWS / workflow).read_text()) or {}
        steps = ((data.get("jobs") or {}).get(job) or {}).get("steps") or []
        # `registry:` is usually `${{ env.REGISTRY }}`, so resolve workflow-level
        # env before matching.
        env = data.get("env") or {}

        def _is_ghcr(step: dict) -> bool:
            registry = str((step.get("with") or {}).get("registry", ""))
            for key, value in env.items():
                registry = registry.replace("${{ env.%s }}" % key, str(value))
            return "ghcr.io" in registry

        logins = [
            s for s in steps
            if isinstance(s, dict)
            and str(s.get("uses", "")).startswith("docker/login-action")
            and _is_ghcr(s)
        ]
        # A mirror build needs a successful prior login in this context,
        # including dry-runs. An upstream fork build does not need one.
        if not any(login_runs(s) and steps.index(s) < steps.index(build) for s in logins):
            offenders.append(f"{workflow}:{job}")

    assert not offenders, (
        f"These jobs build with PBS_SOURCE=ghcr but have no prior GHCR login "
        f"for {event_name=}, {is_fork=}, {dry_run=}: {offenders}. "
        "The mirror is private, so the pull fails."
    )
