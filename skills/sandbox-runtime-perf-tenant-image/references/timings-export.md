# timings.csv 导出（通用适配器）

> 其他 Agent 用例的 harness 字段不同；按 `measurement.md` §1.1/§1.2 映射。
> 没有逐命令计时先埋点；不要用 case 级汇总硬猜热点。

## 输入约定

- 每个 case 有 `tool_events`：`seq`、`tool`、`args`、`duration_ms`、`success`，
  可选 `start_ms`/`end_ms`。
- 包装层提供 `case`/`rep`/`pass`、`config_hash`、`batch`、`ts`、`mode`、
  `image_kind`；非 image 模式的 `image_kind` 写 `N/A`。`invalid`/`failed` 标
  `verified=false`；`mode=implementation|prompt|toolset|tool|scaffold` 还要提供
  每个 rep 的 `generated_code_sha`。
- 布尔值接受 `true/false`、`"true"/"false"`、`1/0`、`"yes"/"no"`；未知值报错。

## 导出模板

```python
import csv, math, os, tempfile

def _bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"unknown boolean: {value!r}")
        return value != 0
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "ok", "passed", "success"):
        return True
    if text in ("0", "false", "no", "n", "", "none", "null"):
        return False
    raise ValueError(f"unknown boolean: {value!r}")

def _num(value, field):
    if value in (None, ""):
        raise ValueError(f"missing {field}")
    try:
        number = float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"invalid {field}: {value!r}") from e
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"invalid {field}: {value!r}")
    return number

def _status(event):
    status = event.get("status")
    if status not in (None, ""):
        return str(status)
    if _bool(event.get("timeout")):
        return "timeout"
    if _bool(event.get("skipped")):
        return "skipped"
    code = event.get("returncode", event.get("exit_code"))
    if code not in (None, ""):
        return f"rc={code}"
    return "ok" if _bool(event.get("success")) else "fail"

def export(cases, path="timings.csv"):
    rows = []
    for c in cases:
        case = c.get("case_id") or c.get("name") or "all"
        metadata = {}
        for key in ("config_hash", "batch", "ts", "mode", "image_kind"):
            if c.get(key) in (None, ""):
                raise ValueError(f"missing case metadata: {key}")
            metadata[key] = c[key]
        mode = str(metadata["mode"]).strip().lower()
        image_kind = str(metadata["image_kind"]).strip().lower()
        if image_kind not in ("original", "replay", "n/a"):
            raise ValueError(f"invalid image_kind: {metadata['image_kind']!r}")
        if mode in {"implementation", "prompt", "toolset", "tool", "scaffold"}:
            if c.get("generated_code_sha") in (None, ""):
                raise ValueError("missing generated_code_sha for non-image mode")
            metadata["generated_code_sha"] = c["generated_code_sha"]
        invalid = _bool(c.get("invalid")) or _bool(c.get("failed"))
        for e in c.get("tool_events", []):
            args = e.get("args") or ""
            command = args if isinstance(args, str) else " ".join(map(str, args))
            elapsed_ms = _num(e.get("duration_ms"), "duration_ms")
            row = {
                "schema_version": 1, "case": case,
                "rep": c.get("rep") or 0, "pass": c.get("pass") or 0,
                "cmd_id": e.get("seq"), "ordinal": e.get("seq"),
                "tool": e.get("tool"), "command": command,
                "status": _status(e),
                "verified": "false" if invalid else "true",
                "elapsed": elapsed_ms / 1000.0,
            }
            start_ms, end_ms = e.get("start_ms"), e.get("end_ms")
            if (start_ms in (None, "")) != (end_ms in (None, "")):
                raise ValueError("start_ms/end_ms must be supplied together")
            if start_ms not in (None, ""):
                start = _num(start_ms, "start_ms") / 1000.0
                end = _num(end_ms, "end_ms") / 1000.0
                if end < start:
                    raise ValueError(f"end_ms before start_ms: {end_ms!r} < {start_ms!r}")
                row["start"], row["end"] = start, end
            row.update(metadata)
            rows.append(row)
    if not rows:
        raise SystemExit("no tool_events")
    fields = []
    for row in rows:
        for k in row:
            if k not in fields:
                fields.append(k)
    outdir = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(outdir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=outdir, prefix=".timings.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
```

- `start`/`end` 写秒；若 harness 只有 ms，写 `start_ms`/`end_ms` 或全部转秒。
- 失败/超时/跳过保留原始 `status`、timeout/skipped 标记或真实退出码；不要把所有失败
  压成 `rc=1`，也不要静默丢弃。
- 多 rep/多 pass 必须保留字段；并行写独立文件后原子合并。
- 临时文件建在目标目录，避免跨文件系统 `EXDEV`；写后 `chmod 0644`。
- 没有逐命令 `elapsed`/`status`：先埋点，不要进入 triage。

