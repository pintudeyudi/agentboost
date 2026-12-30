#!/bin/sh
# Automated no-root regression selftest for sandbox-runtime-perf-media-boost.
# Protocol version: 2026-12-30.
set -eu
DIR="$(cd "$(dirname "$0")" && pwd)"

python3 - "$DIR" <<'PY'
import csv, sys, tempfile
from pathlib import Path

ref_dir = Path(sys.argv[1])
sys.path.insert(0, str(ref_dir))
from media_profile import build_media_plan, detect_host_caps
from media_ab_bench import check_quality_gate, write_timings_csv

# 1. KP920 7280Z (SVE + DDR5) -> allows x265 SVE when prefer_hevc=True, pins NUMA die, caps threads, enables VFR + cgroup v1 burst
caps_kp_sve = detect_host_caps(
    boostmedia_prefix="/nonexistent",
    cpuinfo_text="Features : fp asimd sve svei8mm",
    arch_override="aarch64",
    memory_class_override="ddr5",
    numa_nodes_override=4,
    cgroup_version_override=1,
)
p_hevc = build_media_plan(caps_kp_sve, sandbox_idx=5, width=1920, height=1080, fps=30, prefer_hevc=True)
assert p_hevc["codec"] == "libx265" and p_hevc["rationale"] == "auto_kp920_sve_hevc", p_hevc
assert p_hevc["numa_node"] == 1 and p_hevc["enc_threads"] == 4, p_hevc
assert p_hevc["adaptive_vfr"] is True and "mpdecimate=hi=512:lo=256:frac=0.02:max=7" in p_hevc["cmd"], p_hevc
assert p_hevc["cgroup_burst"]["cpu.cfs_burst_us"] == "60000", p_hevc["cgroup_burst"]
assert p_hevc["ddr4_bandwidth_warning"] is False, p_hevc

# 2. Older Non-SVE KP920 / DDR4 -> enforces libx264 safety fallback and DDR4 1080p30 warning!
caps_kp_ddr4 = detect_host_caps(
    boostmedia_prefix="/nonexistent",
    cpuinfo_text="Features : fp asimd aes crc32",
    arch_override="aarch64",
    memory_class_override="ddr4",
    numa_nodes_override=4,
    cgroup_version_override=1,
)
p_ddr4 = build_media_plan(caps_kp_ddr4, sandbox_idx=2, width=1920, height=1080, fps=30, codec_req="x265")
assert p_ddr4["codec"] == "libx264" and p_ddr4["rationale"] == "fallback_no_sve_on_aarch64", p_ddr4
assert p_ddr4["ddr4_bandwidth_warning"] is True, p_ddr4

# 3. x86 AVX-512 + cgroup v2 -> cpu.max.burst + per-socket NUMA + thread cap (never 0!)
caps_x86 = detect_host_caps(
    boostmedia_prefix="/nonexistent",
    cpuinfo_text="flags : fpu sse avx2 avx512f avx512bw",
    arch_override="x86_64",
    memory_class_override="ddr4",
    numa_nodes_override=2,
    cgroup_version_override=2,
)
p_x86 = build_media_plan(caps_x86, sandbox_idx=3, width=1280, height=720, fps=15)
assert p_x86["codec"] == "libx264" and p_x86["numa_node"] == 1 and p_x86["enc_threads"] == 2, p_x86
assert p_x86["cgroup_burst"]["cpu.max.burst"] == "60000", p_x86["cgroup_burst"]

# 4. Strict fallback when AGENTBOOST_MEDIA_OFF=1
p_off = build_media_plan(caps_kp_sve, media_off=True)
assert p_off["fallback"] is True and p_off["numa_node"] is None and p_off["adaptive_vfr"] is False, p_off

# 5. PSNR/SSIM parity gate + triage.py-compatible timings.csv export
g_pass = check_quality_gate(46.26, 46.26, 0.9913)
g_fail = check_quality_gate(46.26, 44.50, 0.9913)
assert g_pass["passed"] is True and g_fail["passed"] is False, (g_pass, g_fail)

with tempfile.TemporaryDirectory(prefix="media_selftest_") as td:
    csv_p = Path(td) / "timings.csv"
    write_timings_csv([
        {"arm": "base", "case": "libx265_1280x720@15", "run": 1, "command_total_s": 6.32, "fps": 35.6, "psnr_db": 46.26, "ssim": 0.9914},
        {"arm": "boost", "case": "libx265_1280x720@15", "run": 1, "command_total_s": 2.28, "fps": 98.6, "psnr_db": 46.26, "ssim": 0.9913},
    ], csv_p)
    rows = list(csv.DictReader(csv_p.open(encoding="utf-8")))
    assert len(rows) == 2 and rows[1]["arm"] == "boost" and float(rows[1]["fps"]) == 98.6, rows

print("media selftest ok")
PY
