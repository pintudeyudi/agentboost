"""Opt-in AgentBoost modules. No hook installation, network access or startup probe."""
from dataclasses import dataclass
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_IMAGE = "skills/sandbox-runtime-perf-tenant-image/"
_REF = _IMAGE + "references/"
_MODULES = {
    "parallel": ("agentboost/parallel.py", "agentboost/probe.py"),
    "skill": ("skills/kunpeng-sandbox-optimization/SKILL.md",),
    "guidance": ("AGENTS.md",),
    "image": ("agentboost/image.py", _IMAGE + "SKILL.md", _REF + "kunpeng-tuning.md", _REF + "demos.md",
              _REF + "cases.md", _REF + "runbook.md", _REF + "measurement.md"),
    "triage": (_REF + "timings-export.md", _REF + "triage.py",
               _REF + "triage-selftest.sh", _REF + "check-sync.sh"),
}


def _asset(name):
    path = _ROOT / name
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError("expected regular suite asset: " + name)
    return path


@dataclass(frozen=True)
class Suite:
    modules: frozenset

    def references(self):
        """Only resolve files of the explicitly selected modules."""
        return {name: _asset(name) for key, files in _MODULES.items()
                if key in self.modules for name in files}

    def dispatch(self, argv, run, **kwargs):
        """The caller owns tool identity, policy, environment, execution and scoring."""
        from .parallel import dispatch
        return dispatch(argv, run, enabled="parallel" in self.modules, **kwargs)

    def prompt(self):
        """Return requested guidance. No provider calls and no implicit injection."""
        parts = []
        if "skill" in self.modules:
            source = _asset(_MODULES["skill"][0]).read_text(encoding="utf-8")
            parts.append(source.split("---\n", 2)[-1].strip())
        if "guidance" in self.modules:
            source = _asset("AGENTS.md").read_text(encoding="utf-8")
            # Keep scope and file-selection rules together. The runtime skill
            # already covers capacity and native execution when both are enabled.
            keys = ["限定范围", "注意文件集合", "能批量就批量", "大文件流式",
                    "表格只取需要", "保持语义", "安全不让步"]
            if "skill" not in self.modules:
                keys.append("并发按沙箱规格")
            blocks = [b.strip() for b in source.split("\n- **")[1:]]
            for key in keys:
                matching = [b for b in blocks if b.startswith(key + "**")]
                if len(matching) != 1:
                    raise ValueError("review updated guidance section: " + key)
                parts.append("- **" + matching[0].split("\n\n", 1)[0])
        return "\n".join(parts)

    def triage(self, path, *, top=3, timeout=60):
        """Analyze a sanitized timings CSV using the existing offline triage tool."""
        if "triage" not in self.modules:
            raise RuntimeError("triage module disabled")
        if type(top) is not int or top < 1:
            raise ValueError("top must be a positive integer")
        import subprocess
        import sys
        script = _asset(_REF + "triage.py")
        return subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", str(script),
             "--timings", str(Path(path).resolve(strict=True)), "--top", str(top)],
            env={}, check=True, timeout=timeout, stdout=subprocess.PIPE,
            encoding="utf-8", stdin=subprocess.DEVNULL,
        ).stdout


def load(modules=()):
    """Create one suite per context. No module is enabled by default."""
    if isinstance(modules, str):
        raise TypeError("pass a sequence of module names")
    selected = frozenset(modules)
    if not selected.issubset(_MODULES):
        raise ValueError("unknown module, expected a subset of " + ", ".join(_MODULES))
    return Suite(selected)
