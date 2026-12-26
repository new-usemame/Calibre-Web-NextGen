# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Who owns the files ``scripts/`` writes, and whether we can set that owner.

The container runs the Flask app as LinuxServer.io's ``abc`` service account,
so scripts that run as root under s6 hand their output back with
``chown -R abc:abc``. Off Docker there is no ``abc``: the process already runs
as whoever owns the install, the files are already correct, and the chown is
both unnecessary and impossible.

``convert_library.py`` and ``kindle_epub_fixer.py`` already knew this — both
carried their own ``pwd.getpwnam(...) / except KeyError: pass`` guard with the
comment "skip if user doesn't exist, e.g. in CI environments". ``auto_library.py``
and ``ingest_processor.py`` did not, so a source install got a
``CalledProcessError`` traceback printed as an error on first run (#1462
follow-up, reported by @Thovi98 packaging for YunoHost):

.. code-block:: text

    chown: invalid user: 'abc:abc'
    [cwa-auto-library] An error occurred while attempting to recursively set
    ownership of /config to abc:abc. See the following error:
    Command '['chown', '-R', 'abc:abc', '/config']' returned non-zero exit status 1.

Nothing was actually wrong, but the operator cannot tell that from the output.
This module is the single place that answers "is there a service account to
chown to?", so the four scripts stop each having an opinion.

``CWA_SERVICE_USER`` / ``CWA_SERVICE_GROUP`` override the account for packagers
who run under a different one. An account that does not exist is not an error —
it is the normal source-install case, and the chown is skipped.

Deliberately dependency-free, like :mod:`app_paths`: these run before the Flask
stack is usable.
"""

import os
import subprocess

# pwd/grp are POSIX-only: on Windows they do not exist, and the bare imports
# made every script that imports this module die with ModuleNotFoundError at
# startup (auto_library, cover_enforcer, ingest_processor, convert_library)
# before any of the "no service account -> skip chown" logic could run.
# Windows is definitionally "not the container": service_ids() returning None
# is the same normal source-install outcome the KeyError path already models.
try:
    import grp
    import pwd
except ImportError:  # pragma: no cover — Windows
    grp = None
    pwd = None

__all__ = [
    "DEFAULT_SERVICE_USER",
    "DEFAULT_SERVICE_GROUP",
    "service_ids",
    "network_share_mode",
    "chown_to_service_user",
]

#: LinuxServer.io's service account, the owner the container expects.
DEFAULT_SERVICE_USER = "abc"
DEFAULT_SERVICE_GROUP = "abc"


def service_ids():
    """Return ``(uid, gid)`` for the service account, or ``None`` when absent.

    ``None`` means "this is not the container" — a source install, a CI runner,
    a dev checkout. Callers skip the chown; they do not report a failure.
    """
    if pwd is None or grp is None:
        # POSIX account lookups do not exist on this platform (Windows).
        return None
    user = os.environ.get("CWA_SERVICE_USER", DEFAULT_SERVICE_USER).strip()
    group = os.environ.get("CWA_SERVICE_GROUP", DEFAULT_SERVICE_GROUP).strip()
    if not user or not group:
        return None
    try:
        return pwd.getpwnam(user).pw_uid, grp.getgrnam(group).gr_gid
    except KeyError:
        return None


def network_share_mode():
    """True when NETWORK_SHARE_MODE asks us to leave ownership alone.

    Set for libraries on NFS/SMB, where a chown either fails or fights the
    server's own mapping.
    """
    return os.getenv("NETWORK_SHARE_MODE", "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def chown_to_service_user(
    path, label, recursive=True, respect_network_share_mode=True, log=print, *, skip_matching=False
):
    """Give ``path`` to the service account, skipping cleanly when we cannot.

    Return True on success, including a recursive check that finds nothing to
    change. Return False with a log message if ownership work is skipped or fails.
    Only root does any of it: another user can't give files away, and what it wrote is
    already its own. That covers a container started with ``--user`` (#3212), and the
    importer, which runs as the service account and asks after every book: a pointless
    walk cost it 53 s a book on a large library (#3258).
    With skip_matching, a recursive walk changes only entries whose ownership differs.

    ``log`` takes the caller's own emitter — ``convert_library`` needs its
    ``print_and_log`` so these lines reach the run log like everything else.
    """
    if respect_network_share_mode and network_share_mode():
        log(f"{label} NETWORK_SHARE_MODE=true detected; skipping chown of {path}")
        return False

    ids = service_ids()
    if ids is None:
        user = os.environ.get("CWA_SERVICE_USER", DEFAULT_SERVICE_USER).strip()
        log(
            f"{label} No '{user}' account on this system; leaving ownership of "
            f"{path} as-is. This is expected outside the Docker image, where "
            f"the files already belong to the user running the app."
        )
        return False

    if os.geteuid() != 0:
        return False

    uid, gid = ids
    owner = f"{uid}:{gid}"
    if recursive and skip_matching:
        # Prefix relative paths so find treats even "-library" as a path.
        root = str(path)
        if root and not os.path.isabs(root):
            root = os.path.join(".", root)
        # Match chown -R's symlink handling by inspecting and changing the link itself.
        command = [
            "find", "-P", root,
            "(", "!", "-uid", str(uid), "-o", "!", "-gid", str(gid), ")",
            "-exec", "chown", "-h", "--", owner, "{}", "+",
        ]
    else:
        command = ["chown"]
        if recursive:
            command.append("-R")
        command += [owner, "--", str(path)]
    try:
        subprocess.run(command, check=True)
        return True
    except (subprocess.CalledProcessError, OSError) as error:
        log(
            f"{label} An error occurred while attempting to set ownership of "
            f"{path} to {uid}:{gid}. See the following error:\n{error}"
        )
        return False
