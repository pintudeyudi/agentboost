#!/usr/bin/env python3
"""media_ab_bench.py — Same-Batch Interleaved A/B + Matched-Bitrate PSNR/SSIM Quality Gate.

Protocol version: 2026-12-30.
Compares baseline FFmpeg vs BoostMedia / tuned FFmpeg on a deterministic synthetic UI-like clip,
enforces matched-bitrate PSNR/SSIM parity (|ΔPSNR| <= 0.20 dB, SSIM >= 0.985), and exports a
triage.py-compatible `timings.csv` alongside a JSON report.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple


PROTOCOL_VERSION = "2026-12-30"


def _parse_psnr_ssim(stderr_text: str) -> Tuple[float, float]:
    psnr = 0.0
    ssim = 0.0
    m1 = re.search(r"average:([0-9.]+|inf)", stderr_text)
    if m1:
        psnr = 99.99 if m1.group(1) == "inf" else float(m1.group(1))
    m2 = re.search(r"All:([0-9.]+)", stderr_text)
    if m2:
        ssim = float(m2.group(1))
    return round(psnr, 2), round(ssim, 4)


def check_quality_gate(base_psnr: float, boost_psnr: float, boost_ssim: float, max_delta_db: float = 0.20, min_ssim: float = 0.985) -> Dict[str, Any]:
    delta = round(boost_psnr - base_psnr, 2)
    passed = (abs(delta) <= max_delta_db or delta > 0.0) and (boost_ssim >= min_ssim)
    return {
        "passed": passed,
        "base_psnr_db": base_psnr,
        "boost_psnr_db": boost_psnr,
        "delta_psnr_db": delta,
        "boost_ssim": boost_ssim,
        "max_delta_db": max_delta_db,
        "min_ssim": min_ssim,
    }


def _run_encode_once(
    ff_bin: str,
    ld_path: str,
    ref_y4m: Path,
    out_file: Path,
    codec: str,
    threads: int,
    bitrate_kbps: int,
    fps: int,
) -> Dict[str, Any]:
    env = os.environ.copy()
    if ld_path:
        env["LD_LIBRARY_PATH"] = ld_path + ":" + env.get("LD_LIBRARY_PATH", "")
    gop = max(15, fps * 2)
    if codec == "libx264":
        enc_args = [
            "-threads", str(threads), "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-b:v", f"{bitrate_kbps}k", "-maxrate", f"{int(bitrate_kbps * 1.5)}k", "-bufsize", f"{bitrate_kbps}k",
            "-g", str(gop), "-f", "h264", str(out_file),
        ]
    else:
        enc_args = [
            "-threads", str(threads), "-c:v", "libx265", "-preset", "ultrafast", "-tune", "zerolatency",
            "-b:v", f"{bitrate_kbps}k",
            "-x265-params", f"log-level=error:pools={threads}:frame-threads=1:keyint={gop}:vbv-maxrate={int(bitrate_kbps * 1.5)}:vbv-bufsize={bitrate_kbps}",
            "-f", "hevc", str(out_file),
        ]
    cmd = [ff_bin, "-y", "-hide_banner", "-loglevel", "error", "-i", str(ref_y4m)] + enc_args
    t0 = time.monotonic()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    wall_s = max(1e-6, time.monotonic() - t0)
    if p.returncode != 0:
        raise RuntimeError(f"Encode failed ({ff_bin} {codec}): {p.stderr[-300:]}")
    q = subprocess.run(
        [ff_bin, "-hide_banner", "-i", str(out_file), "-i", str(ref_y4m), "-lavfi", "ssim;[0:v][1:v]psnr", "-f", "null", "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    psnr, ssim = _parse_psnr_ssim(q.stderr)
    return {"wall_s": round(wall_s, 4), "psnr_db": psnr, "ssim": ssim}


def write_timings_csv(rows: List[Dict[str, Any]], csv_path: Path) -> None:
    """Write triage.py-compatible timings.csv (case,rep,pass,command,status,elapsed,verified,...)."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "case", "rep", "pass", "command", "status", "elapsed", "verified",
        "arm", "fps", "psnr_db", "ssim",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def main() -> None:
    ap = argparse.ArgumentParser(description="Same-batch interleaved A/B + PSNR/SSIM gate for BoostMedia")
    ap.add_argument("--base-ffmpeg", default="/usr/bin/ffmpeg")
    ap.add_argument("--base-ld", default="")
    ap.add_argument("--boost-ffmpeg", default="/opt/boostmedia/bin/ffmpeg")
    ap.add_argument("--boost-ld", default="/opt/boostmedia/lib:/opt/boostmedia/lib64")
    ap.add_argument("--codec", default="libx265", choices=["libx264", "libx265"])
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--duration", type=int, default=6)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--runs", type=int, default=2)
    ap.add_argument("--out-dir", default="/tmp/media_ab_out")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bitrate = 3500 if (args.width * args.height) >= (1920 * 1080) else 1500
    total_frames = args.fps * args.duration

    with tempfile.TemporaryDirectory(prefix="media_ab_") as td:
        tdir = Path(td)
        ref_y4m = tdir / "ref.y4m"
        # Deterministic high-contrast test pattern (bars + grid + scrolling text proxy)
        subprocess.run(
            [
                args.base_ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", f"testsrc2=duration={args.duration}:size={args.width}x{args.height}:rate={args.fps}",
                "-pix_fmt", "yuv420p", str(ref_y4m),
            ],
            check=True,
        )

        rows: List[Dict[str, Any]] = []
        base_walls, boost_walls = [], []
        base_psnrs, boost_psnrs, boost_ssims = [], [], []
        case_name = f"{args.codec}_{args.width}x{args.height}@{args.fps}"
        ext = "h264" if args.codec == "libx264" else "hevc"

        # Same-batch interleaved A/B execution (base, boost, base, boost...)
        for run_idx in range(args.runs):
            for arm, ff, ld in [("base", args.base_ffmpeg, args.base_ld), ("boost", args.boost_ffmpeg, args.boost_ld)]:
                out_f = tdir / f"{arm}_{run_idx}.{ext}"
                res = _run_encode_once(ff, ld, ref_y4m, out_f, args.codec, args.threads, bitrate, args.fps)
                fps_ach = round(total_frames / res["wall_s"], 1)
                rows.append({
                    "case": f"{case_name}_{arm}",
                    "rep": run_idx,
                    "pass": 0,
                    "command": f"{Path(ff).name} -c:v {args.codec} -threads {args.threads}",
                    "status": "ok",
                    "elapsed": res["wall_s"],
                    "verified": "true",
                    "arm": arm,
                    "fps": fps_ach,
                    "psnr_db": res["psnr_db"],
                    "ssim": res["ssim"],
                })
                if arm == "base":
                    base_walls.append(res["wall_s"])
                    base_psnrs.append(res["psnr_db"])
                else:
                    boost_walls.append(res["wall_s"])
                    boost_psnrs.append(res["psnr_db"])
                    boost_ssims.append(res["ssim"])

        avg_base = sum(base_walls) / len(base_walls)
        avg_boost = sum(boost_walls) / len(boost_walls)
        gate = check_quality_gate(
            sum(base_psnrs) / len(base_psnrs),
            sum(boost_psnrs) / len(boost_psnrs),
            sum(boost_ssims) / len(boost_ssims),
        )
        # Fail closed: if quality gate fails, mark boost rows unverified/failed before exporting CSV
        if not gate["passed"]:
            for r in rows:
                if r["arm"] == "boost":
                    r["status"] = "failed"
                    r["verified"] = "false"

        csv_p = out_dir / "timings.csv"
        write_timings_csv(rows, csv_p)
        overall_status = "passed" if gate["passed"] else "failed"
        summary = {
            "protocol_version": PROTOCOL_VERSION,
            "status": overall_status,
            "cases": {
                f"{case_name}_base": {"status": "passed"},
                f"{case_name}_boost": {"status": overall_status},
            },
            "case": case_name,
            "base_avg_s": round(avg_base, 4),
            "boost_avg_s": round(avg_boost, 4),
            "speedup_x": round(avg_base / max(1e-6, avg_boost), 2),
            "quality_gate": gate,
            "timings_csv": str(csv_p),
        }
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(json.dumps(summary, indent=2))
        if not gate["passed"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
