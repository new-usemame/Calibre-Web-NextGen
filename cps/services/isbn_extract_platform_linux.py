# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux isolation for the standalone ISBN parser child.

This module is loaded by path from ``isbn_extract_worker.py`` and imported by
``isbn_extract.py``, so it must stay standalone: no ``cps`` imports.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

CPU_SOFT_SECONDS, CPU_HARD_SECONDS = 6, 7
ADDRESS_SPACE_BYTES = 768 * 1024 * 1024


def run_worker(worker_path, formats, max_input_bytes, *, timeout, max_output):
    """Launch the worker with POSIX rlimits enforced by the child itself."""
    payload = json.dumps(
        {"formats": formats, "max_input_bytes": max_input_bytes},
        separators=(",", ":"),
    ).encode("ascii")
    completed = subprocess.run(
        [sys.executable, str(worker_path)],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
        close_fds=True,
        pass_fds=tuple(item["fd"] for item in formats),
        start_new_session=True,
        env={"PYTHONIOENCODING": "utf-8"},
    )
    return completed.returncode, completed.stdout


def ensure_sandbox(job_handle=None):
    """Install the CPU and address-space ceilings, or fail closed."""
    if os.name != "posix":
        raise RuntimeError("resource_limits_unavailable")
    import resource

    # Do not parse hostile documents unless both CPU and address-space limits
    # were installed. The parent timeout is a second bound, not a substitute
    # for the memory/CPU limits on supported POSIX deployments.
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SOFT_SECONDS, CPU_HARD_SECONDS))
    memory_resource = getattr(resource, "RLIMIT_AS", getattr(resource, "RLIMIT_VMEM", None))
    if memory_resource is None:
        raise RuntimeError("address_space_limit_unavailable")
    resource.setrlimit(memory_resource, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))
    if hasattr(resource, "RLIMIT_CORE"):
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def adopt_inputs(formats):
    """Linux inherits the parent's file descriptors unchanged."""
    return formats
