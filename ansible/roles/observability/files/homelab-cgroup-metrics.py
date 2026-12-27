#!/usr/bin/env python3
"""Emit systemd service cgroup memory metrics for node_exporter's textfile collector.

Debian's prometheus-node-exporter build does not ship the cgroup v2 per-cgroup
collector, so this reads memory.current/memory.max directly from /sys/fs/cgroup
for Ollama and the rootless Podman quadlets (ADR 0003 #19, homelab #33).
Public-safe: no addresses, IDs, or secret values are emitted.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")
OUTPUT = Path("/var/lib/prometheus/node-exporter/homelab_cgroups.prom")
WALK_ROOTS = ("system.slice", "user.slice")


def read_int(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def main() -> int:
    lines = [
        "# HELP homelab_cgroup_memory_current_bytes Current memory usage of a systemd cgroup.",
        "# TYPE homelab_cgroup_memory_current_bytes gauge",
        "# HELP homelab_cgroup_memory_max_bytes Configured memory.max of a systemd cgroup (max int64 means unlimited).",
        "# TYPE homelab_cgroup_memory_max_bytes gauge",
    ]
    seen: set[str] = set()
    for root in WALK_ROOTS:
        base = CGROUP_ROOT / root
        if not base.is_dir():
            continue
        for dirpath, dirnames, _ in os.walk(base):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            name = os.path.basename(dirpath)
            if not (name.endswith(".service") or name.startswith("podman-")):
                continue
            if name in seen:
                continue
            current = read_int(Path(dirpath) / "memory.current")
            maximum = read_int(Path(dirpath) / "memory.max")
            if current is None and maximum is None:
                continue
            seen.add(name)
            label = name.replace("\\", "\\\\").replace('"', '\\"')
            if current is not None:
                lines.append(f'homelab_cgroup_memory_current_bytes{{cgroup="{label}"}} {current}')
            if maximum is not None and maximum < 2**62:
                lines.append(f'homelab_cgroup_memory_max_bytes{{cgroup="{label}"}} {maximum}')

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT.with_suffix(".prom.tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUTPUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
