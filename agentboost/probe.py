"""Read-only Linux guest probe. Run inside the same guest and cgroup namespace."""
import json
import os
from pathlib import Path
import sys


def _controller(entries, root, kind):
    unified = None
    for line in entries.splitlines():
        group, controllers, suffix = line.split(":", 2)
        if kind in controllers.split(","):
            dirs = (kind, "cpu,cpuacct", "cpuacct,cpu") if kind == "cpu" else (kind,)
            base = next((root / d for d in dirs if (root / d).is_dir()), None)
            if base is None:
                return None
            v2 = False
            break
        if group == "0" and controllers == "":
            unified = suffix
    else:
        if unified is None:
            return None
        base, suffix, v2 = root, unified, True
    if not suffix.startswith("/") or ".." in Path(suffix).parts:
        return None
    return base, base / suffix.lstrip("/"), v2


def cpu_quota(entries, root):
    group = _controller(entries, root, "cpu")
    if group is None:
        return 0
    base, path, v2 = group
    limit = -1
    while True:
        if v2:
            f = path / "cpu.max"
            if path == base and not f.exists():
                # A real v2 root has no cpu.max; never infer this for a child.
                if not (base / "cgroup.controllers").is_file():
                    return 0
                break
            quota, period = f.read_text().split()
        else:
            quota = (path / "cpu.cfs_quota_us").read_text().strip()
            period = (path / "cpu.cfs_period_us").read_text().strip()
        if quota != ("max" if v2 else "-1"):
            if int(quota) < 0 or int(period) <= 0:
                return 0
            millis = (1000 * int(quota)) // int(period)
            limit = millis if limit == -1 else min(limit, millis)
        if path == base:
            break
        path = path.parent
    return limit


def memory_available(entries, root, meminfo):
    """Conservative remaining bytes, bounded by both guest and all visible parents."""
    group = _controller(entries, root, "memory")
    if group is None:
        return 0
    base, path, v2 = group
    for line in meminfo.splitlines():
        if line.startswith("MemAvailable:"):
            _, amount, unit = line.split()
            if unit != "kB":
                return 0
            available = int(amount) * 1024
            break
    else:
        return 0
    limit, usage = (("memory.max", "memory.current") if v2 else
                    ("memory.limit_in_bytes", "memory.usage_in_bytes"))
    while True:
        if (v2 and path == base and not (path / limit).exists()
                and (path / "cgroup.controllers").is_file()):
            break
        ceiling = (path / limit).read_text().strip()
        if not (v2 and ceiling == "max"):
            current = int((path / usage).read_text())
            if current < 0:
                return 0
            available = min(available, int(ceiling) - current)
        if path == base:
            break
        path = path.parent
    return max(0, available)


def sample(pid, ticks):
    proc = Path("/proc") / str(pid)

    def identity():
        return (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]

    if identity() != str(ticks):
        raise RuntimeError("guest worker changed")
    affinity = len(os.sched_getaffinity(pid))
    root = Path("/sys/fs/cgroup")
    entries = (proc / "cgroup").read_text()
    try:
        quota = cpu_quota(entries, root)
    except (OSError, ValueError):
        quota = 0
    try:
        available = memory_available(entries, root, Path("/proc/meminfo").read_text())
    except (OSError, ValueError):
        available = 0
    if identity() != str(ticks) or (proc / "cgroup").read_text() != entries:
        raise RuntimeError("guest worker changed")
    return dict(affinity=affinity, quota_millis=quota, memory_available_bytes=available)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self"]:
        pid = os.getpid()
        ticks = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]
    elif len(sys.argv) == 3:
        pid, ticks = int(sys.argv[1]), sys.argv[2]
    else:
        raise SystemExit("expected --self or PID START_TICKS")
    print(json.dumps(sample(pid, ticks)))
