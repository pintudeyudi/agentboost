"""One-shot image inventory and optional bytecode warm-up, run by the image builder."""
import hashlib
import importlib
import json
import os
import platform
import py_compile
import sys
from pathlib import Path


def inventory(package, precompile=False):
    # Target only Python sources actually loaded by this package and its imports.
    sys.dont_write_bytecode = True
    lib = importlib.import_module(package)
    modules = {}
    for obj in list(sys.modules.values()):
        src = getattr(obj, "__file__", None)
        cache = getattr(obj, "__cached__", None)
        if src and cache and src.endswith(".py") and Path(src).is_file():
            modules[Path(src)] = Path(cache)
    if not modules:
        raise RuntimeError("no Python module sources")
    def current(path, cache):
        if not cache.is_file():
            return False
        import importlib.util
        with cache.open("rb") as f:
            header = f.read(16)
        if len(header) != 16 or header[:4] != importlib.util.MAGIC_NUMBER:
            return False
        flags = int.from_bytes(header[4:8], "little")
        if flags & 1:
            return header[8:] == importlib.util.source_hash(path.read_bytes())
        st = path.stat()
        return header[8:] == (int(st.st_mtime) & 0xffffffff).to_bytes(4, "little") + (st.st_size & 0xffffffff).to_bytes(4, "little")
    missing = [(s, c) for s,c in modules.items() if not current(s,c)]
    if precompile:
        if not missing:
            raise RuntimeError("cache current, no treatment")
        for src, cache in missing:
            py_compile.compile(str(src), cfile=str(cache), doraise=True)
        if not all(current(s,c) for s,c in modules.items()):
            raise RuntimeError("bytecode validation failed")
    signature = hashlib.sha256()
    for src in sorted(modules):
        signature.update(str(src).encode() + b"\x00" + hashlib.sha256(src.read_bytes()).digest())
    return dict(schema=1, arch=platform.machine(), executable=sys.executable, python=platform.python_version(),
                package=package, version=lib.__version__, sources_sha256=signature.hexdigest(),
                modules=len(modules), missing_before=len(missing), compiled=len(missing) if precompile else 0,
                mode="pyc" if precompile else "base", parallel_tools=[])


if __name__ == "__main__":
    package, mode = sys.argv[1:]
    if mode not in ("base", "pyc"):
        raise ValueError("unknown recipe")
    data = inventory(package, mode == "pyc")
    dest = Path("/etc/sandbox-runtime/perf.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(data, sort_keys=True) + "\n")
    print(json.dumps(data, sort_keys=True))
