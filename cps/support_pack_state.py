# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""State collectors for the support pack (fork issue #2728).

The support pack used to carry settings and logs only. These collectors add
the state a maintainer otherwise has to ask for: runtime and container limits,
storage by role, database health, and background work.

Design rules, so the pack stays safe to paste into a public issue:

* **Allow-list, never a redaction pass.** Each collector names the fields it
  emits. Nothing is copied wholesale and then scrubbed.
* **Counts, versions and sizes only.** No paths, no IPs, no usernames, no
  titles, no row contents. Storage is reported per role (config, library,
  ingest) with free space and mount type, never the literal path, because
  paths often contain a username or a NAS share name.
* **Failures are isolated and quiet.** A collector that raises produces
  ``{"error": "<ExceptionType>"}`` for its own section only. The exception
  *message* is never included: it can quote a path.
* **Bounded.** Each section is capped at ``MAX_SECTION_BYTES`` and database
  work has a time budget, so a 300,000-book library cannot blow up the pack
  or stall the request.

Every function takes its inputs as arguments so it can be tested without
booting the app; ``cps.debug_info`` resolves the real paths.
"""

from __future__ import annotations

import ipaddress
import json
import os
import platform
import re
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCHEMA_VERSION = 1
MAX_SECTION_BYTES = 64 * 1024
DB_TIME_BUDGET_SECONDS = 10.0
INGEST_COUNT_CAP = 10_000
MAX_JOBS_LISTED = 100
MAX_FORMATS_LISTED = 50

# Other integration settings are reported by name only, never by value.
_ENV_NAME_PATTERN = re.compile(r"^(CWA_|CALIBRE_|HARDCOVER_|FLASK_)")

# Filesystem types where SQLite locking and latency problems are common.
_NETWORK_FS_TYPES = frozenset(
    {"nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "glusterfs", "ceph", "afs",
     "fuse.sshfs", "fuse.rclone"}
)


def _error(ex: BaseException) -> dict:
    """Error marker carrying the exception type only, never its message."""
    return {"error": type(ex).__name__}


def _read_text(path: str):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fd:
            return fd.read().strip()
    except OSError:
        return None


def _int_or_none(text):
    try:
        return int(text)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- runtime

def _cgroup_limits() -> dict:
    """Memory and CPU limits from cgroup v2, falling back to v1."""
    out: dict = {}
    v2 = "/sys/fs/cgroup"
    mem_max = _read_text(f"{v2}/memory.max")
    if mem_max is not None:
        out["version"] = 2
        out["memory_limit_bytes"] = None if mem_max == "max" else _int_or_none(mem_max)
        out["memory_current_bytes"] = _int_or_none(_read_text(f"{v2}/memory.current"))
        cpu_max = _read_text(f"{v2}/cpu.max")
        if cpu_max:
            quota, _, period = cpu_max.partition(" ")
            q, p = _int_or_none(quota), _int_or_none(period)
            out["cpu_limit_cores"] = round(q / p, 2) if q and p else None
        return out
    v1_mem = _read_text("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    if v1_mem is not None:
        out["version"] = 1
        limit = _int_or_none(v1_mem)
        # v1 reports "unlimited" as a huge number rather than a keyword.
        out["memory_limit_bytes"] = None if limit is None or limit >= 1 << 60 else limit
        quota = _int_or_none(_read_text("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"))
        period = _int_or_none(_read_text("/sys/fs/cgroup/cpu/cpu.cfs_period_us"))
        out["cpu_limit_cores"] = round(quota / period, 2) if quota and quota > 0 and period else None
    return out


def _mem_total_bytes():
    meminfo = _read_text("/proc/meminfo")
    if not meminfo:
        return None
    match = re.search(r"^MemTotal:\s+(\d+)\s+kB", meminfo, re.MULTILINE)
    return int(match.group(1)) * 1024 if match else None


def _safe_env_values(env) -> dict:
    """Validate each setting's value, keeping literal reads for the env SSOT."""
    raw = {
        "TZ": env.get("TZ"),
        "PUID": env.get("PUID"),
        "PGID": env.get("PGID"),
        "NETWORK_SHARE_MODE": env.get("NETWORK_SHARE_MODE"),
        "CWA_PORT_OVERRIDE": env.get("CWA_PORT_OVERRIDE"),
        "CWA_CALIBRE_USER_PLUGINS": env.get("CWA_CALIBRE_USER_PLUGINS"),
    }
    values = {}
    for name, value in raw.items():
        if value is None:
            continue
        text = str(value)
        valid = False
        if name == "TZ":
            if len(text) <= 64 and re.fullmatch(r"[A-Za-z0-9_+/-]+", text):
                try:
                    ZoneInfo(text)
                    valid = True
                except (ValueError, ZoneInfoNotFoundError):
                    pass
        elif name in {"PUID", "PGID", "CWA_PORT_OVERRIDE"}:
            if re.fullmatch(r"[0-9]{1,10}", text):
                valid = (0 <= int(text) < 2**32 if name != "CWA_PORT_OVERRIDE"
                         else 1 <= int(text) <= 65535)
        else:
            valid = text.lower() in {"true", "false", "yes", "no", "on", "off", "1", "0"}
        values[name] = text if valid else "set"
    return values


def collect_runtime(environ=None) -> dict:
    """Build and runtime facts. Versions of Calibre, Kepubify and the Python
    packages are already in ``libs.txt`` and are not repeated here."""
    from . import constants, logger

    env = os.environ if environ is None else environ
    values = _safe_env_values(env)
    names_only = sorted(
        n for n in env if _ENV_NAME_PATTERN.match(n) and n not in values
    )
    process = {}
    if hasattr(os, "getuid"):
        process = {"uid": os.getuid(), "gid": os.getgid()}
    return {
        "cwng_version": constants.INSTALLED_VERSION,
        "version_stamped": bool(getattr(constants, "VERSION_IS_STAMPED", False)),
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "system": platform.system(),
        "kernel": platform.release(),
        "machine": platform.machine(),
        "containerised": os.path.exists("/.dockerenv"),
        "cpu_count": os.cpu_count(),
        "mem_total_bytes": _mem_total_bytes(),
        "cgroup": _cgroup_limits(),
        "process": process,
        "env_values": values,
        "env_names_set": names_only,
        "reproduce_mode": {
            key: value for key, value in logger.reproduce_status().items()
            if key not in {"available", "minutes"}
        },
    }


# ---------------------------------------------------------------- storage

def _unescape_mount_field(field: str) -> str:
    """mountinfo octal-escapes space, tab, newline and backslash."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def read_mounts(mountinfo_text=None) -> list:
    """Parse /proc/self/mountinfo into ``(mount_point, fs_type, options)``."""
    text = mountinfo_text if mountinfo_text is not None else _read_text("/proc/self/mountinfo")
    mounts = []
    for line in (text or "").splitlines():
        left, sep, right = line.partition(" - ")
        fields = left.split()
        right_fields = right.split()
        if not sep or len(fields) < 6 or not right_fields:
            continue
        mounts.append((_unescape_mount_field(fields[4]), right_fields[0], fields[5]))
    return mounts


def mount_for(path: str, mounts: list):
    """The mount entry with the longest mount point containing ``path``."""
    real = os.path.realpath(path)
    best = None
    for mount_point, fs_type, options in mounts:
        prefix = mount_point.rstrip("/")
        if real == mount_point or real.startswith(prefix + "/") or mount_point == "/":
            if best is None or len(mount_point) > len(best[0]):
                best = (mount_point, fs_type, options)
    return best


def collect_storage(roles: dict, mounts=None) -> dict:
    """Free space, writability and mount type per role. Never a path."""
    mounts = read_mounts() if mounts is None else mounts
    out = {}
    for role, path in roles.items():
        if not path:
            out[role] = {"configured": False}
            continue
        entry = {"configured": True, "exists": os.path.isdir(path)}
        if entry["exists"]:
            try:
                usage = shutil.disk_usage(path)
                entry["free_bytes"] = usage.free
                entry["total_bytes"] = usage.total
            except OSError as ex:
                entry["usage"] = _error(ex)
            entry["writable"] = os.access(path, os.W_OK)
            mount = mount_for(path, mounts)
            if mount:
                entry["fs_type"] = mount[1]
                entry["network_fs"] = mount[1] in _NETWORK_FS_TYPES
                entry["mount_read_only"] = "ro" in mount[2].split(",")
        out[role] = entry
    return out


# -------------------------------------------------------------- databases

def _open_readonly(path: str) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    conn.execute("PRAGMA query_only=ON")
    return conn


def _known_table_names() -> set:
    """Read code-owned schema names; arbitrary imported table names stay private."""
    from . import constants, db, ub

    names = {table.name for base in (db.Base, ub.Base) for table in base.metadata.tables.values()}
    schema = Path(constants.SCRIPTS_DIR, "cwa_schema.sql").read_text(encoding="utf-8")
    names.update(re.findall(r"CREATE TABLE IF NOT EXISTS ([A-Za-z0-9_]+)\s*\(", schema))
    return names


def _bounded_query(conn, budget_s):
    """Bound scans and repeated short queries, including SQLite lock waits."""
    deadline = time.monotonic() + budget_s
    conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 10_000)

    def execute(sql, parameters=()):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        conn.execute(f"PRAGMA busy_timeout={min(2000, int(remaining * 1000))}")
        return conn.execute(sql, parameters)

    return execute


def collect_database(path, budget_s: float = DB_TIME_BUDGET_SECONDS, formats: bool = False) -> dict:
    """Health and size facts for one SQLite database, opened read-only.

    Row *counts* per table only, never row contents. ``formats`` adds the
    per-format book count for a Calibre ``metadata.db``.
    """
    if not path or not os.path.isfile(path):
        return {"exists": False}
    entry: dict = {"exists": True, "size_bytes": os.path.getsize(path)}
    wal = path + "-wal"
    if os.path.isfile(wal):
        entry["wal_bytes"] = os.path.getsize(wal)
    try:
        conn = _open_readonly(path)
    except Exception as ex:  # pylint: disable=broad-except
        entry.update(_error(ex))
        return entry
    try:
        query = _bounded_query(conn, budget_s)
        entry["journal_mode"] = query("PRAGMA journal_mode").fetchone()[0]
        entry["user_version"] = query("PRAGMA user_version").fetchone()[0]
        entry["page_size"] = query("PRAGMA page_size").fetchone()[0]
        entry["page_count"] = query("PRAGMA page_count").fetchone()[0]
        # quick_check, not integrity_check: it skips the index/content
        # cross-checks that make integrity_check slow on a large library.
        result = query("PRAGMA quick_check(1)").fetchone()
        entry["quick_check"] = "ok" if result and result[0] == "ok" else "failed"
        tables = [
            r[0] for r in query(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        known_tables = _known_table_names()
        counts = {}
        entry["unlisted_tables"] = 0
        for table in tables:
            if table not in known_tables and not re.fullmatch(
                r"(?:custom_column_[0-9]+|books_custom_column_[0-9]+_link)", table
            ):
                entry["unlisted_tables"] += 1
                continue
            quoted = '"' + table.replace('"', '""') + '"'
            try:
                counts[table] = query(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
            except sqlite3.OperationalError as ex:
                if "interrupt" in str(ex).lower():
                    raise
                counts[table] = None
            except sqlite3.Error:
                counts[table] = None
        entry["row_counts"] = counts
        if formats and "data" in counts:
            from . import constants
            allowed = sorted({fmt.upper() for fmt in (
                set(constants.EXTENSIONS_UPLOAD) | set(constants.EXTENSIONS_CONVERT_FROM)
                | set(constants.EXTENSIONS_CONVERT_TO) | constants.EXTENSIONS_AUDIO
            )})
            placeholders = ",".join("?" for _ in allowed)
            rows = query(
                f"SELECT CASE WHEN UPPER(format) IN ({placeholders}) "
                "THEN UPPER(format) ELSE 'other' END AS safe_format, COUNT(*) "
                "FROM data GROUP BY safe_format ORDER BY 2 DESC LIMIT ?",
                (*allowed, MAX_FORMATS_LISTED),
            ).fetchall()
            entry["formats"] = dict(rows)
    except TimeoutError:
        entry["timed_out"] = True
    except sqlite3.OperationalError as ex:
        if "interrupt" in str(ex).lower():
            entry["timed_out"] = True
        else:
            entry.update(_error(ex))
    except Exception as ex:  # pylint: disable=broad-except
        entry.update(_error(ex))
    finally:
        conn.close()
    return entry


def collect_databases(paths: dict) -> dict:
    out = {}
    for name, path in paths.items():
        try:
            out[name] = collect_database(path, formats=(name == "metadata_db"))
        except Exception as ex:  # pylint: disable=broad-except
            out[name] = _error(ex)
    return out


# -------------------------------------------------------------- scheduler

def _scheduler_instance():
    from .services.background_scheduler import BackgroundScheduler
    return BackgroundScheduler._instance  # pylint: disable=protected-access


def _count_ingest_entries(path, cap: int) -> dict:
    if not path or not os.path.isdir(path):
        return {"exists": False}
    count = 0
    with os.scandir(path) as it:
        for inspected, entry in enumerate(it, 1):
            if not entry.name.startswith("."):
                count += 1
            if inspected >= cap:
                return {"exists": True, "entries": count, "capped": True}
    return {"exists": True, "entries": count, "capped": False}


def collect_background(cwa_db_path, ingest_path, scheduler=None, ingest_cap: int = INGEST_COUNT_CAP,
                       job_runs=None) -> dict:
    """Scheduled jobs and ingest queue depth. Job ids and names are left out
    on purpose: they can embed book and user ids."""
    out: dict = {}
    try:
        instance = scheduler if scheduler is not None else _scheduler_instance()
        jobs = list(instance.get_jobs()) if instance is not None else []
        out["scheduler"] = {
            "available": instance is not None,
            "job_count": len(jobs),
            "jobs": [
                {
                    "func": str(getattr(job, "func_ref", None) or "unknown"),
                    "trigger": type(getattr(job, "trigger", None)).__name__,
                    "paused": getattr(job, "next_run_time", None) is None,
                }
                for job in jobs[:MAX_JOBS_LISTED]
            ],
        }
    except Exception as ex:  # pylint: disable=broad-except
        out["scheduler"] = _error(ex)

    out["job_runs"] = job_runs or {"unavailable": True}
    out["scheduled_send_jobs"] = _scheduled_send_state(cwa_db_path)
    out["ingest_results"] = _ingest_results(cwa_db_path)
    try:
        out["ingest_queue"] = _count_ingest_entries(ingest_path, ingest_cap)
    except Exception as ex:  # pylint: disable=broad-except
        out["ingest_queue"] = _error(ex)
    return out


def _scheduled_send_state(cwa_db_path, budget_s=DB_TIME_BUDGET_SECONDS) -> dict:
    """Counts of ``cwa_scheduled_jobs`` by state, no users, titles or ids."""
    if not cwa_db_path or not os.path.isfile(cwa_db_path):
        return {"exists": False}
    try:
        conn = _open_readonly(cwa_db_path)
    except Exception as ex:  # pylint: disable=broad-except
        return _error(ex)
    try:
        query = _bounded_query(conn, budget_s)
        rows = query(
            "SELECT CASE WHEN state IN ('scheduled', 'dispatched', 'cancelled') "
            "THEN state ELSE 'other' END AS safe_state, COUNT(*), "
            "SUM(CASE WHEN COALESCE(last_error, '') != '' THEN 1 ELSE 0 END) "
            "FROM cwa_scheduled_jobs GROUP BY safe_state"
        ).fetchall()
        return {
            "exists": True,
            "by_state": {str(s): {"count": n, "with_error": int(e or 0)} for s, n, e in rows},
        }
    except TimeoutError:
        return {"timed_out": True}
    except sqlite3.OperationalError as ex:
        return {"timed_out": True} if "interrupt" in str(ex).lower() else _error(ex)
    except Exception as ex:  # pylint: disable=broad-except
        return _error(ex)
    finally:
        conn.close()


# ------------------------------------------------------------ reverse proxy

def _proxy_env(env) -> dict:
    """The proxy settings that are set. Only fixed-vocabulary values are shown."""
    raw = {
        "PROXY_SCRIPT_NAME": env.get("PROXY_SCRIPT_NAME"),
        "PROXY_SCHEME": env.get("PROXY_SCHEME"),
        "PROXY_HOST": env.get("PROXY_HOST"),
        "PROXY_PORT": env.get("PROXY_PORT"),
        "TRUSTED_PROXY_COUNT": env.get("TRUSTED_PROXY_COUNT"),
        "TRUSTED_PROXY_NETWORKS": env.get("TRUSTED_PROXY_NETWORKS"),
    }
    values = {}
    for name, value in raw.items():
        if not value:
            continue
        shown = "set"
        if name == "PROXY_SCHEME" and value in {"http", "https"}:
            shown = value
        elif name == "TRUSTED_PROXY_COUNT" and re.fullmatch(r"[0-9]{1,3}", value):
            shown = value
        elif name == "TRUSTED_PROXY_NETWORKS" and value.strip() in {"*", "private"}:
            shown = value.strip()
        values[name] = shown
    return values


def _peer_kind(value) -> str:
    try:
        address = ipaddress.ip_address((value or "").split("%", 1)[0])
    except ValueError:
        return "not_ip"
    address = getattr(address, "ipv4_mapped", None) or address
    if address.is_loopback:
        return "loopback"
    return "public" if address.is_global else "private"


def snapshot_proxy(environ, middleware, *, login_header=None, env=None) -> dict:
    """What the request downloading the pack shows about the path to the app.

    ``environ`` is that request's WSGI environ and ``middleware`` the outermost
    WSGI layer. Header names only, never a value or an address. ``login_header``
    is the configured login header name, or None when header login is off.
    """
    from .reverseproxy import DIRECT_PEER, SENT_PROXY_HEADERS

    peer = environ.get(DIRECT_PEER)
    trusts = getattr(middleware, "trusts", None)
    headers = {}
    for key in environ.get(SENT_PROXY_HEADERS) or {}:
        name = "-".join(part.capitalize() for part in key[len("HTTP_"):].split("_"))
        # An untrusted peer's headers are removed from the environ.
        headers[name] = {"arrived": True, "trusted": key in environ}
    login = {"enabled": bool(login_header)}
    if login_header:
        key = "HTTP_" + login_header.upper().replace("-", "_")
        login["arrived"] = key in environ
    return {
        "describes": "the request that downloaded this pack",
        "headers": headers,
        "direct_peer": {
            "kind": _peer_kind(peer),
            "trusted": bool(trusts(peer)) if trusts else None,
        },
        "scheme_seen": environ.get("wsgi.url_scheme") if environ.get("wsgi.url_scheme") in {"http", "https"} else "other",
        "url_prefix": bool(environ.get("SCRIPT_NAME")),
        "login_header": login,
        "env": _proxy_env(os.environ if env is None else env),
    }


# ----------------------------------------------------------------- ingest

def _ingest_results(cwa_db_path, budget_s=DB_TIME_BUDGET_SECONDS) -> dict:
    """Counts of ``cwa_ingest_results`` by result, and when the last of each
    unsuccessful kind happened. No filenames, paths or detail text."""
    if not cwa_db_path or not os.path.isfile(cwa_db_path):
        return {"exists": False}
    try:
        conn = _open_readonly(cwa_db_path)
    except Exception as ex:  # pylint: disable=broad-except
        return _error(ex)
    try:
        query = _bounded_query(conn, budget_s)
        if not query("SELECT 1 FROM sqlite_master WHERE type='table' "
                     "AND name='cwa_ingest_results'").fetchone():
            return {"exists": False}
        rows = query(
            "SELECT CASE WHEN result IN ('imported', 'imported_unconverted', "
            "'imported_large_scan', 'format_added', 'kept_existing', 'already_imported', "
            "'unpacked', 'failed', 'retained', 'retrying', 'timed_out') THEN result ELSE 'other' END "
            "AS safe_result, COUNT(*), MAX(timestamp) "
            "FROM cwa_ingest_results GROUP BY safe_result"
        ).fetchall()
        unsuccessful = {"imported_unconverted", "failed", "retained", "retrying", "timed_out"}
        out: dict = {"exists": True, "by_result": {}}
        for result, count, newest in rows:
            entry = {"count": count}
            if result in unsuccessful and re.fullmatch(
                    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", str(newest)):
                entry["newest_utc"] = newest
            out["by_result"][result] = entry
        return out
    except TimeoutError:
        return {"timed_out": True}
    except sqlite3.OperationalError as ex:
        return {"timed_out": True} if "interrupt" in str(ex).lower() else _error(ex)
    except Exception as ex:  # pylint: disable=broad-except
        return _error(ex)
    finally:
        conn.close()


# ---------------------------------------------------------- orchestration

def _encode(section: dict) -> tuple:
    """Serialise a section, replacing an oversize one with a truncation
    marker. Returns ``(bytes, truncated)`` so the manifest can say so."""
    data = json.dumps(section, sort_keys=True, indent=2).encode("utf-8")
    if len(data) > MAX_SECTION_BYTES:
        marker = {"truncated": True, "original_bytes": len(data)}
        return json.dumps(marker, sort_keys=True, indent=2).encode("utf-8"), True
    return data, False


def _section_ok(value) -> bool:
    """Include nested failures in the manifest's per-section status."""
    if isinstance(value, dict):
        if ("error" in value or value.get("unavailable") or value.get("timed_out")
                or value.get("truncated") or value.get("quick_check") == "failed"):
            return False
        if "row_counts" in value and any(count is None for count in value["row_counts"].values()):
            return False
        return all(_section_ok(item) for item in value.values())
    if isinstance(value, list):
        return all(_section_ok(item) for item in value)
    return True


def _koreader_enabled(cwa_db_path):
    """Look up the flag without initializing or writing the live CWA database."""
    if not cwa_db_path or not os.path.isfile(cwa_db_path):
        return None
    try:
        conn = _open_readonly(cwa_db_path)
        try:
            row = conn.execute("SELECT koreader_sync_enabled FROM cwa_settings LIMIT 1").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return bool(row[0]) if row is not None and row[0] is not None else None


def collect_all(paths: dict, sanitized: bool, mounts=None, scheduler=None, environ=None,
                integrations=None) -> dict:
    """Return ``{archive filename: bytes}`` for the manifest and every section.

    ``paths`` keys: ``config``, ``library``, ``ingest`` (directories),
    ``library_books`` (directory, split libraries only) and ``app_db``,
    ``cwa_db``, ``metadata_db`` (files). Any may be ``None``.

    ``integrations`` carries the live inputs for the per-integration sections
    such as mail settings and worker tasks. Missing keys report that input
    as unavailable. The KOReader setting is read from the CWA database.
    """
    from . import support_pack_integrations as integ

    inputs = integrations or {}
    collectors = {
        "state/runtime.json": lambda: collect_runtime(environ),
        "state/storage.json": lambda: collect_storage(
            {
                role: paths.get(role)
                for role in ("config", "library", "library_books", "ingest")
                # library_books exists only for a split library.
                if role != "library_books" or paths.get("library_books")
            },
            mounts,
        ),
        "state/databases.json": lambda: collect_databases(
            {name: paths.get(name) for name in ("app_db", "cwa_db", "metadata_db")}
        ),
        "state/proxy.json": lambda: inputs.get("proxy") or {"unavailable": True},
        "state/opds.json": lambda: inputs.get("opds_clients") or {"unavailable": True},
        "state/background.json": lambda: collect_background(
            paths.get("cwa_db"), paths.get("ingest"), scheduler,
            job_runs=inputs.get("job_runs")
        ),
        "state/devices.json": lambda: integ.collect_devices(paths.get("app_db")),
        "state/koreader.json": lambda: integ.collect_koreader(
            paths.get("app_db"), _koreader_enabled(paths.get("cwa_db"))
        ),
        "state/email.json": lambda: integ.collect_email(
            inputs.get("mail_settings"), inputs.get("worker_tasks"), paths.get("app_db")
        ),
    }
    files: dict = {}
    manifest_sections = []
    for filename, collect in collectors.items():
        try:
            section = collect()
        except Exception as ex:  # pylint: disable=broad-except
            section = _error(ex)
        data, truncated = _encode(section)
        files[filename] = data
        manifest_sections.append({
            "file": filename,
            "ok": _section_ok(section) and not truncated,
            "bytes": len(data),
        })

    from . import constants
    manifest = {
        "kind": "cwng-support-pack",
        "schema_version": SCHEMA_VERSION,
        "cwng_version": constants.INSTALLED_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sanitized": bool(sanitized),
        "sections": manifest_sections,
    }
    files["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")
    return files
