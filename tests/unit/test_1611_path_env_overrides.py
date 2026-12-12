# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Regression tests for #1611 — per-key runtime path overrides."""

import importlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
S6_DIR = REPO_ROOT / "root/etc/s6-overlay/s6-rc.d"
sys.path.insert(0, str(SCRIPTS_DIR))

PATH_CASES = (
    ("ingest_folder", "CWA_INGEST_FOLDER", "/cwa-book-ingest"),
    ("calibre_library_dir", "CWA_CALIBRE_LIBRARY_DIR", "/calibre-library"),
    ("tmp_conversion_dir", "CWA_TMP_CONVERSION_DIR", "/config/.cwa_conversion_tmp"),
)
PATH_ENV_VARS = tuple(case[1] for case in PATH_CASES)
ROOT_EQUIVALENT_PATHS = ("/", "/./", "//", "///./")
CWA_INIT_INGEST_BLOCK_BEGIN = "# cwa-init:ingest-directory:block-begin"
CWA_INIT_INGEST_BLOCK_END = "# cwa-init:ingest-directory:block-end"


class CwaInitIngestBlockSentinelError(RuntimeError):
    """Raised when the cwa-init ingest test-block contract is broken."""


@pytest.fixture()
def resolvers(monkeypatch):
    """Return fresh scripts and cps resolvers with an isolated environment."""
    for name in ("CWA_DIRS_JSON", *PATH_ENV_VARS):
        monkeypatch.delenv(name, raising=False)

    app_paths = importlib.reload(importlib.import_module("app_paths"))
    from cps import constants

    getattr(constants, "_DIRS_JSON_LOGGED_KEYS", set()).clear()
    return app_paths, constants


def _write_dirs(path, values):
    path.write_text(json.dumps(values), encoding="utf-8")
    return path


def _answers(module):
    return {key: getattr(module, key)() for key, _env, _default in PATH_CASES}


@pytest.mark.parametrize("key,env_name,default", PATH_CASES)
def test_each_env_var_overrides_its_file_value_on_both_sides(
    resolvers, monkeypatch, tmp_path, key, env_name, default
):
    app_paths, constants = resolvers
    values = {case_key: f"/from-file/{case_key}" for case_key, _env, _default in PATH_CASES}
    dirs_file = _write_dirs(tmp_path / "dirs.json", values)
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))
    monkeypatch.setenv(env_name, f"  /from-env/{key}  ")

    assert getattr(app_paths, key)() == f"/from-env/{key}"
    assert getattr(constants, key)() == f"/from-env/{key}"

    for other_key, _other_env, _other_default in PATH_CASES:
        if other_key != key:
            assert getattr(app_paths, other_key)() == values[other_key]
            assert getattr(constants, other_key)() == values[other_key]


def test_env_unset_honours_hand_edited_dirs_json_on_both_sides(
    resolvers, monkeypatch, tmp_path
):
    app_paths, constants = resolvers
    values = {key: f"/edited/{key}" for key, _env, _default in PATH_CASES}
    dirs_file = _write_dirs(tmp_path / "dirs.json", values)
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))

    assert _answers(app_paths) == values
    assert _answers(constants) == values


def test_missing_file_yields_defaults_at_every_python_read_site(
    resolvers, monkeypatch, tmp_path
):
    _app_paths, constants = resolvers
    missing = tmp_path / "missing-dirs.json"
    monkeypatch.setenv("CWA_DIRS_JSON", str(missing))
    monkeypatch.setattr(constants, "DIRS_JSON", str(missing))

    from cps import cwa_functions, web
    from cps.services import library_jobs
    import convert_library
    import cover_enforcer
    import ingest_processor
    import library_paths

    monkeypatch.setattr(cover_enforcer, "dirs_json", str(missing))

    assert web.cwa_get_library_location() == "/calibre-library"
    assert cwa_functions.get_ingest_dir() == "/cwa-book-ingest"
    assert library_jobs.tmp_conversion_dir() == "/config/.cwa_conversion_tmp/"
    expected_dirs = (
        "/cwa-book-ingest/",
        "/calibre-library/",
        "/config/.cwa_conversion_tmp/",
    )
    assert convert_library.LibraryConverter.get_dirs(None, str(missing)) == expected_dirs
    assert ingest_processor.NewBookProcessor.get_dirs(None, str(missing)) == expected_dirs
    assert cover_enforcer.Book.get_calibre_library(None) == "/calibre-library"
    assert cover_enforcer.Enforcer.get_calibre_library(None) == "/calibre-library"
    assert library_paths.get_calibre_library_dir(str(missing)) == "/calibre-library"


@pytest.mark.parametrize(
    "contents",
    (
        "not JSON",
        json.dumps(["not", "an", "object"]),
        json.dumps({"ingest_folder": None, "calibre_library_dir": None,
                    "tmp_conversion_dir": None}),
        json.dumps({"ingest_folder": "", "calibre_library_dir": "   ",
                    "tmp_conversion_dir": ""}),
    ),
    ids=("not-json", "json-list", "null-values", "blank-values"),
)
def test_corrupt_or_unusable_file_values_yield_defaults_on_both_sides(
    resolvers, monkeypatch, tmp_path, contents
):
    app_paths, constants = resolvers
    dirs_file = tmp_path / "dirs.json"
    dirs_file.write_text(contents, encoding="utf-8")
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))

    expected = {key: default for key, _env, default in PATH_CASES}
    assert _answers(app_paths) == expected
    assert _answers(constants) == expected


def test_cps_and_scripts_resolvers_agree_for_same_env_and_file(
    resolvers, monkeypatch, tmp_path
):
    app_paths, constants = resolvers
    dirs_file = _write_dirs(
        tmp_path / "dirs.json",
        {
            "ingest_folder": "/file-ingest",
            "calibre_library_dir": "/file-library",
            "tmp_conversion_dir": "/file-tmp",
        },
    )
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))
    monkeypatch.setenv("CWA_INGEST_FOLDER", "/env-ingest")
    monkeypatch.setenv("CWA_TMP_CONVERSION_DIR", "/env-tmp")

    assert _answers(app_paths) == _answers(constants) == {
        "ingest_folder": "/env-ingest",
        "calibre_library_dir": "/file-library",
        "tmp_conversion_dir": "/env-tmp",
    }


@pytest.mark.parametrize("key,env_name,default", PATH_CASES)
@pytest.mark.parametrize(
    "invalid",
    ("relative/path", "..", "/safe/../escape", *ROOT_EQUIVALENT_PATHS),
)
def test_nonblank_invalid_env_paths_fail_on_both_sides(
    resolvers, monkeypatch, key, env_name, default, invalid
):
    app_paths, constants = resolvers
    monkeypatch.setenv(env_name, invalid)

    with pytest.raises(ValueError, match=env_name):
        getattr(app_paths, key)()
    with pytest.raises(ValueError, match=env_name):
        getattr(constants, key)()


@pytest.mark.parametrize("key,env_name,default", PATH_CASES)
@pytest.mark.parametrize("invalid", ("../escape", *ROOT_EQUIVALENT_PATHS))
def test_nonblank_invalid_dirs_json_paths_fail_on_both_sides(
    resolvers, monkeypatch, tmp_path, key, env_name, default, invalid
):
    app_paths, constants = resolvers
    dirs_file = _write_dirs(tmp_path / "dirs.json", {key: invalid})
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))

    with pytest.raises(ValueError, match=key):
        getattr(app_paths, key)()
    with pytest.raises(ValueError, match=key):
        getattr(constants, key)()


@pytest.mark.parametrize("invalid", ("../escape", *ROOT_EQUIVALENT_PATHS))
def test_app_paths_cli_rejects_invalid_path_without_partial_stdout(
    tmp_path, invalid
):
    dirs_file = _write_dirs(
        tmp_path / "dirs.json",
        {
            "ingest_folder": "/valid-ingest",
            "calibre_library_dir": invalid,
            "tmp_conversion_dir": "/valid-tmp",
        },
    )
    env = os.environ.copy()
    env.update({"CWA_DIRS_JSON": str(dirs_file)})
    for name in PATH_ENV_VARS:
        env.pop(name, None)

    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "app_paths.py"), "all"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "ERROR" in result.stderr
    assert "calibre_library_dir" in result.stderr


@pytest.mark.parametrize("key,env_name,default", PATH_CASES)
@pytest.mark.parametrize(
    "configured,normalised",
    (
        ("/safe//path/./", "/safe/path"),
        ("///safe/path//", "/safe/path"),
        ("  /safe/./path/  ", "/safe/path"),
    ),
)
def test_safe_runtime_paths_are_lexically_normalised_on_both_sides(
    resolvers, monkeypatch, key, env_name, default, configured, normalised
):
    app_paths, constants = resolvers
    monkeypatch.setenv(env_name, configured)

    assert getattr(app_paths, key)() == normalised
    assert getattr(constants, key)() == normalised


def test_read_site_trailing_separator_shapes_are_preserved(
    resolvers, monkeypatch, tmp_path
):
    _app_paths, constants = resolvers
    dirs_file = _write_dirs(
        tmp_path / "dirs.json",
        {
            "ingest_folder": "/shape-ingest",
            "calibre_library_dir": "/shape-library",
            "tmp_conversion_dir": "/shape-tmp",
        },
    )
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))

    from cps import cwa_functions, web
    from cps.services import library_jobs
    import convert_library
    import cover_enforcer
    import ingest_processor
    import library_paths

    monkeypatch.setattr(cover_enforcer, "dirs_json", str(dirs_file))

    assert cwa_functions.get_ingest_dir() == "/shape-ingest"
    assert web.cwa_get_library_location() == "/shape-library"
    assert library_jobs.tmp_conversion_dir() == "/shape-tmp/"
    expected_dirs = ("/shape-ingest/", "/shape-library/", "/shape-tmp/")
    assert convert_library.LibraryConverter.get_dirs(None, str(dirs_file)) == expected_dirs
    assert ingest_processor.NewBookProcessor.get_dirs(None, str(dirs_file)) == expected_dirs
    assert cover_enforcer.Book.get_calibre_library(None) == "/shape-library"
    assert cover_enforcer.Enforcer.get_calibre_library(None) == "/shape-library"
    assert library_paths.get_calibre_library_dir(str(dirs_file)) == "/shape-library"


def test_file_fallback_is_reported_once_per_key_per_process(
    resolvers, monkeypatch, tmp_path, caplog, capsys
):
    app_paths, constants = resolvers
    values = {key: f"/logged/{key}" for key, _env, _default in PATH_CASES}
    dirs_file = _write_dirs(tmp_path / "dirs.json", values)
    monkeypatch.setenv("CWA_DIRS_JSON", str(dirs_file))
    monkeypatch.setattr(constants, "DIRS_JSON", str(dirs_file))

    _answers(app_paths)
    _answers(app_paths)
    script_lines = [
        line for line in capsys.readouterr().err.splitlines()
        if line.startswith("[cwa-paths]")
    ]
    assert len(script_lines) == 3

    caplog.set_level(logging.INFO, logger="cps.constants")
    _answers(constants)
    _answers(constants)
    app_records = [r for r in caplog.records if r.name == "cps.constants"]
    assert len(app_records) == 3

    for key, _env, _default in PATH_CASES:
        assert sum(key in line and values[key] in line for line in script_lines) == 1
        assert sum(
            key in record.getMessage() and values[key] in record.getMessage()
            for record in app_records
        ) == 1


def _auto_library_writer(tmp_path, monkeypatch, env_value, discovered):
    import auto_library

    monkeypatch.setenv("CWA_CALIBRE_LIBRARY_DIR", env_value)
    writer = auto_library.AutoLibrary.__new__(auto_library.AutoLibrary)
    writer.dirs_path = str(tmp_path / "dirs.json")
    writer.lib_path = discovered
    original = {
        "ingest_folder": "/file-ingest",
        "calibre_library_dir": "/file-library",
        "tmp_conversion_dir": "/file-tmp",
    }
    Path(writer.dirs_path).write_text(json.dumps(original), encoding="utf-8")
    return writer, original


def test_auto_library_env_override_is_visible_and_leaves_file_untouched(
    tmp_path, monkeypatch, capsys
):
    writer, original = _auto_library_writer(
        tmp_path, monkeypatch, "/env-library", "/env-library"
    )

    writer.update_dirs_json()

    assert json.loads(Path(writer.dirs_path).read_text(encoding="utf-8")) == original
    output = capsys.readouterr().out
    assert "CWA_CALIBRE_LIBRARY_DIR" in output
    assert "authoritative" in output
    assert "unchanged" in output


def test_auto_library_stops_on_discovery_conflicting_with_env_override(
    tmp_path, monkeypatch, capsys
):
    writer, original = _auto_library_writer(
        tmp_path, monkeypatch, "/env-library", "/env-library/Books"
    )

    with pytest.raises(SystemExit) as excinfo:
        writer.update_dirs_json()

    assert excinfo.value.code == 1
    assert json.loads(Path(writer.dirs_path).read_text(encoding="utf-8")) == original
    output = capsys.readouterr().out
    assert "CWA_CALIBRE_LIBRARY_DIR" in output
    assert "/env-library" in output
    assert "/env-library/Books" in output


def _write_executable(path, body):
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _isolated_path_env(tmp_path):
    env = os.environ.copy()
    for name in ("CWA_DIRS_JSON", "WATCH_FOLDER", *PATH_ENV_VARS):
        env.pop(name, None)
    env.update(
        {
            "CWA_INGEST_RETRY_QUEUE": str(tmp_path / "retry-queue"),
            "CWA_INGEST_STATUS_FILE": str(tmp_path / "ingest-status"),
            "CWA_INGEST_SERVICE_TEST_MODE": "1",
        }
    )
    return env


def _cwa_init_ingest_block(tmp_path, source_path=None):
    source_path = source_path or S6_DIR / "cwa-init/run"
    source = source_path.read_text(encoding="utf-8")
    try:
        begin = source.index(CWA_INIT_INGEST_BLOCK_BEGIN)
    except ValueError as error:
        raise CwaInitIngestBlockSentinelError(
            "cwa-init ingest block begin sentinel is missing"
        ) from error

    start = begin + len(CWA_INIT_INGEST_BLOCK_BEGIN) + 1
    try:
        end = source.index(CWA_INIT_INGEST_BLOCK_END, start)
    except ValueError as error:
        raise CwaInitIngestBlockSentinelError(
            "cwa-init ingest block end sentinel is missing"
        ) from error

    script = tmp_path / "cwa-init-ingest-block.sh"
    return _write_executable(script, "#!/bin/bash\n" + source[start:end])


@pytest.mark.parametrize(
    ("sentinel", "missing_anchor"),
    (
        (CWA_INIT_INGEST_BLOCK_BEGIN, "begin"),
        (CWA_INIT_INGEST_BLOCK_END, "end"),
    ),
)
def test_cwa_init_ingest_block_reports_missing_sentinel(
    tmp_path, sentinel, missing_anchor
):
    source = (S6_DIR / "cwa-init/run").read_text(encoding="utf-8")
    script_copy = tmp_path / "cwa-init-run"
    script_copy.write_text(source.replace(sentinel, "", 1), encoding="utf-8")

    with pytest.raises(
        CwaInitIngestBlockSentinelError,
        match=rf"cwa-init ingest block {missing_anchor} sentinel is missing",
    ):
        _cwa_init_ingest_block(tmp_path, script_copy)


def _run_network_share_ingest_block(tmp_path, fs_type, abc_can_write):
    """Run the cwa-init ingest block with NETWORK_SHARE_MODE on.

    `stat -f -c %T` (the filesystem type) and `cwa-as-abc` (the writability
    probe as the app user) are faked on PATH so the block's decision can be
    driven from the outside; chown is faked so nothing is really re-owned.
    `fs_type=None` makes the fake stat fail, as an unreadable mount would.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    chown_log = tmp_path / "chown.log"
    _write_executable(
        bin_dir / "chown",
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$CWA_TEST_CHOWN_LOG"\n',
    )
    if fs_type is None:
        _write_executable(bin_dir / "stat", "#!/bin/sh\nexit 1\n")
    else:
        _write_executable(
            bin_dir / "stat", f'#!/bin/sh\nprintf "%s\\n" "{fs_type}"\n'
        )
    _write_executable(
        bin_dir / "cwa-as-abc",
        "#!/bin/sh\nexit 0\n" if abc_can_write else "#!/bin/sh\nexit 1\n",
    )
    custom_ingest = tmp_path / "custom-ingest"
    env = _isolated_path_env(tmp_path)
    env.update(
        {
            "CWA_APP_PATHS": str(SCRIPTS_DIR / "app_paths.py"),
            "CWA_INGEST_FOLDER": str(custom_ingest),
            "NETWORK_SHARE_MODE": "true",
            "CWA_TEST_CHOWN_LOG": str(chown_log),
            "PATH": f"{bin_dir}:{env['PATH']}",
        }
    )

    result = subprocess.run(
        ["bash", str(_cwa_init_ingest_block(tmp_path))],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert custom_ingest.is_dir()
    chowned = chown_log.read_text().splitlines() if chown_log.exists() else []
    return custom_ingest, chowned, result.stdout


@pytest.mark.parametrize("fs_type", ("nfs", "cifs", "smb2", "fuseblk", None))
def test_cwa_init_skips_ingest_chown_on_a_network_share(tmp_path, fs_type):
    custom_ingest, chowned, stdout = _run_network_share_ingest_block(
        tmp_path, fs_type, abc_can_write=False
    )

    assert chowned == []
    assert f"skipping chown of {custom_ingest}" in stdout


@pytest.mark.parametrize("fs_type", ("ext2/ext3", "xfs", "btrfs", "zfs"))
def test_cwa_init_reowns_a_local_ingest_dir_the_app_user_cannot_write(
    tmp_path, fs_type
):
    # #2936: NETWORK_SHARE_MODE is often on for the library's sake while the
    # ingest folder is the image's own local volume, created 911-owned at build
    # time. Skipping it left uploads failing with "Ingest directory not
    # writable" after every update.
    custom_ingest, chowned, stdout = _run_network_share_ingest_block(
        tmp_path, fs_type, abc_can_write=False
    )

    assert chowned == [f"abc:abc {custom_ingest}"]
    assert "skipping chown" not in stdout


def test_cwa_init_leaves_a_writable_local_ingest_dir_alone_in_network_share_mode(
    tmp_path,
):
    _custom_ingest, chowned, _stdout = _run_network_share_ingest_block(
        tmp_path, "ext2/ext3", abc_can_write=True
    )

    assert chowned == []


@pytest.mark.parametrize("root_equivalent", ROOT_EQUIVALENT_PATHS)
def test_cwa_init_rejects_root_equivalent_ingest_before_chown(
    tmp_path, root_equivalent
):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    chown_log = tmp_path / "chown.log"
    _write_executable(
        bin_dir / "chown",
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$CWA_TEST_CHOWN_LOG"\n',
    )
    env = _isolated_path_env(tmp_path)
    env.update(
        {
            "CWA_APP_PATHS": str(SCRIPTS_DIR / "app_paths.py"),
            "CWA_INGEST_FOLDER": root_equivalent,
            "NETWORK_SHARE_MODE": "false",
            "CWA_TEST_CHOWN_LOG": str(chown_log),
            "PATH": f"{bin_dir}:{env['PATH']}",
        }
    )

    result = subprocess.run(
        ["bash", str(_cwa_init_ingest_block(tmp_path))],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode != 0
    assert not chown_log.exists()
    assert "ERROR" in result.stdout + result.stderr


def test_ingest_service_resolves_whitespace_env_through_file_fallback(tmp_path):
    ingest = tmp_path / "from-file"
    dirs_file = _write_dirs(tmp_path / "dirs.json", {"ingest_folder": str(ingest)})
    env = _isolated_path_env(tmp_path)
    env.update(
        {
            "CWA_APP_PATHS": str(SCRIPTS_DIR / "app_paths.py"),
            "CWA_DIRS_JSON": str(dirs_file),
            "CWA_INGEST_FOLDER": "   ",
        }
    )

    result = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "services/cwa-ingest-service.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert f"Watching folder: {ingest}" in result.stdout


@pytest.mark.parametrize("resolver_mode", ("missing", "empty"))
def test_each_s6_path_caller_fails_closed_on_unusable_resolver_output(
    tmp_path, resolver_mode
):
    if resolver_mode == "missing":
        app_paths = tmp_path / "missing-app-paths.py"
    else:
        app_paths = tmp_path / "empty-app-paths.py"
        app_paths.write_text("", encoding="utf-8")

    env = _isolated_path_env(tmp_path)
    env["CWA_APP_PATHS"] = str(app_paths)

    init_result = subprocess.run(
        ["bash", str(_cwa_init_ingest_block(tmp_path))],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    ingest_result = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "services/cwa-ingest-service.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )

    bin_dir = tmp_path / "checksum-bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "sleep", "#!/bin/sh\nexit 0\n")
    _write_executable(bin_dir / "cwa-as-abc", "#!/bin/sh\nexit 0\n")
    checksum_env = env.copy()
    checksum_env["PATH"] = f"{bin_dir}:{checksum_env['PATH']}"
    checksum_result = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "services/cwa-checksum-backfill.sh")],
        env=checksum_env,
        capture_output=True,
        text=True,
        timeout=10,
    )

    for result in (init_result, ingest_result, checksum_result):
        assert result.returncode != 0, result.stdout
        assert "ERROR" in result.stdout + result.stderr


def test_auto_library_s6_wrapper_propagates_child_failure(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "python3", "#!/bin/sh\nexit 23\n")
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env.pop("DISABLE_LIBRARY_AUTOMOUNT", None)

    result = subprocess.run(
        ["bash", str(SCRIPTS_DIR / "services/cwa-auto-library.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 23
    assert "exit code: 23" in result.stdout


def test_shell_consumers_delegate_path_resolution_to_app_paths_cli():
    consumers = {
        REPO_ROOT / "scripts/set_ownership.sh": "all",
        S6_DIR / "cwa-init/run": "ingest_folder",
        SCRIPTS_DIR / "services/cwa-ingest-service.sh": "ingest_folder",
        SCRIPTS_DIR / "services/cwa-checksum-backfill.sh": "calibre_library_dir",
    }
    for path, command in consumers.items():
        source = path.read_text(encoding="utf-8")
        assert "app_paths.py" in source, f"{path.relative_to(REPO_ROOT)} bypasses app_paths"
        assert command in source, f"{path.relative_to(REPO_ROOT)} does not resolve {command}"

    assert "/app/calibre-web-automated/dirs.json" not in (
        SCRIPTS_DIR / "services/cwa-ingest-service.sh"
    ).read_text(encoding="utf-8")
    assert "json.load(config_file).get(\"calibre_library_dir\")" not in (
        SCRIPTS_DIR / "services/cwa-checksum-backfill.sh"
    ).read_text(encoding="utf-8")
