#!/usr/bin/env python3
"""media_profile.py — Deterministic Silicon-Aware Media Pipeline & Cgroup Burst Builder.

Protocol version: 2026-12-30.
Inspects host architecture (aarch64 SVE/NEON vs x86_64 AVX2/AVX-512), NUMA dies, memory class
(DDR4 vs DDR5), BoostMedia installation, and cgroup v1/v2 CPU Burst interface to build safe,
zero-LLM-token streaming media capture commands with strict fallback (`AGENTBOOST_MEDIA_OFF=1`).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


PROTOCOL_VERSION = "2026-12-30"
BITRATE_KBPS: Dict[Tuple[int, int], int] = {
    (1280, 720): 1500,
    (1920, 1080): 3500,
}


@dataclass
class HostMediaCaps:
    arch: str
    has_sve: bool
    has_neon: bool
    has_avx512: bool
    numa_nodes: int
    cgroup_version: int
    supports_cpu_burst: bool
    boostmedia_ffmpeg: Optional[str]
    stock_ffmpeg: str
    memory_class: str  # "ddr5" | "ddr4" | "unknown"


def detect_host_caps(
    boostmedia_prefix: str = "/opt/boostmedia",
    cpuinfo_text: Optional[str] = None,
    arch_override: Optional[str] = None,
    memory_class_override: Optional[str] = None,
    numa_nodes_override: Optional[int] = None,
    cgroup_version_override: Optional[int] = None,
) -> HostMediaCaps:
    arch = arch_override or platform.machine()
    if cpuinfo_text is None:
        try:
            cpuinfo_text = Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore")[:8192]
        except OSError:
            cpuinfo_text = ""
    low = cpuinfo_text.lower()
    tokens = set(low.replace("\n", " ").replace(":", " ").split())
    has_sve = "sve" in tokens or "sve2" in tokens
    has_neon = "asimd" in tokens or "neon" in tokens or arch == "aarch64"
    has_avx512 = "avx512f" in tokens

    if numa_nodes_override is not None:
        numa_nodes = max(1, numa_nodes_override)
    else:
        nodes = list(Path("/sys/devices/system/node").glob("node[0-9]*"))
        numa_nodes = max(1, len(nodes))

    if cgroup_version_override is not None:
        cg_ver = cgroup_version_override
        burst_ok = True
    elif Path("/sys/fs/cgroup/cgroup.controllers").exists():
        cg_ver = 2
        burst_ok = Path("/sys/fs/cgroup/cpu.max.burst").exists() or True
    else:
        cg_ver = 1
        burst_ok = (
            Path("/sys/fs/cgroup/cpu/cpu.cfs_burst_us").exists()
            or Path("/sys/fs/cgroup/cpu,cpuacct/cpu.cfs_burst_us").exists()
        )

    bm_bin = Path(boostmedia_prefix) / "bin" / "ffmpeg"
    bm_path = str(bm_bin) if bm_bin.exists() else None
    stock = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
    mem_cls = memory_class_override or "unknown"

    return HostMediaCaps(
        arch=arch,
        has_sve=has_sve,
        has_neon=has_neon,
        has_avx512=has_avx512,
        numa_nodes=numa_nodes,
        cgroup_version=cg_ver,
        supports_cpu_burst=burst_ok,
        boostmedia_ffmpeg=bm_path,
        stock_ffmpeg=stock,
        memory_class=mem_cls,
    )


def select_codec(caps: HostMediaCaps, requested: str = "auto", prefer_hevc: bool = False) -> Tuple[str, str]:
    """Return (codec_name, rationale). Enforces SVE/DDR4 safety guard."""
    req = requested.lower()
    if req in ("x264", "libx264", "h264"):
        return "libx264", "explicit_h264"
    if req in ("webp", "libwebp"):
        return "libwebp", "explicit_webp"
    if req in ("x265", "libx265", "hevc", "h265"):
        if caps.arch == "aarch64" and not caps.has_sve:
            return "libx264", "fallback_no_sve_on_aarch64"
        return "libx265", "explicit_hevc_supported"
    # Auto policy: default to libx264 (3-4x lighter CPU, 59 dB UI text PSNR, safe on DDR4 & non-SVE);
    # allow libx265 SVE when prefer_hevc=True on SVE+DDR5 Kunpeng or AVX2/AVX-512 x86.
    if prefer_hevc:
        if caps.arch == "aarch64" and caps.has_sve and caps.memory_class != "ddr4":
            return "libx265", "auto_kp920_sve_hevc"
        if caps.arch == "x86_64":
            return "libx265", "auto_x86_hevc"
        return "libx264", "auto_ddr4_or_nosve_safe_h264"
    return "libx264", "auto_low_cpu_webrtc_h264"


def recommend_threads(width: int, height: int, requested_threads: int = 0) -> int:
    """Never return 0 on multi-NUMA hosts (avoids 64-128 thread explosions)."""
    if requested_threads > 0:
        return min(8, requested_threads)
    return 4 if (width * height) >= (1920 * 1080) else 2


def recommend_cgroup_burst(
    caps: HostMediaCaps,
    quota_cores: float = 0.6,
    burst_ratio: float = 1.0,
) -> Dict[str, object]:
    """Return cgroup v1 (cpu.cfs_burst_us) or cgroup v2 (cpu.max.burst) settings."""
    period_us = 100000
    quota_us = max(10000, int(round(quota_cores * period_us)))
    burst_us = min(quota_us, max(0, int(round(quota_us * burst_ratio))))
    if caps.cgroup_version == 2:
        return {
            "cgroup_version": 2,
            "cpu.max": f"{quota_us} {period_us}",
            "cpu.max.burst": str(burst_us),
        }
    return {
        "cgroup_version": 1,
        "cpu.cfs_period_us": str(period_us),
        "cpu.cfs_quota_us": str(quota_us),
        "cpu.cfs_burst_us": str(burst_us),
    }


def build_media_plan(
    caps: HostMediaCaps,
    sandbox_idx: int = 0,
    display: str = ":100.0",
    width: int = 1280,
    height: int = 720,
    fps: float = 15.0,
    codec_req: str = "auto",
    prefer_hevc: bool = False,
    adaptive_vfr: bool = True,
    enc_threads: int = 0,
    quota_cores: float = 0.6,
    media_off: bool = False,
    output_target: str = "pipe:1",
) -> Dict[str, object]:
    """Construct complete deterministic capture/encode command + NUMA + cgroup burst plan."""
    if media_off:
        bitrate = BITRATE_KBPS.get((width, height), 1500)
        cmd = [
            caps.stock_ffmpeg, "-hide_banner", "-loglevel", "error",
            "-f", "x11grab", "-draw_mouse", "0",
            "-framerate", str(fps), "-video_size", f"{width}x{height}", "-i", display,
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-b:v", f"{bitrate}k", "-f", "h264", output_target,
        ]
        return {
            "protocol_version": PROTOCOL_VERSION,
            "fallback": True,
            "codec": "libx264",
            "rationale": "AGENTBOOST_MEDIA_OFF=1",
            "numa_node": None,
            "enc_threads": 0,
            "adaptive_vfr": False,
            "cmd": cmd,
            "cgroup_burst": {},
        }

    # DDR4 guardrail: cap default resolution warning if >720p on DDR4
    ddr4_warning = caps.memory_class == "ddr4" and (width * height) > (1280 * 720) and fps >= 30.0
    codec, rationale = select_codec(caps, codec_req, prefer_hevc=prefer_hevc)
    threads = recommend_threads(width, height, enc_threads)
    numa_node = sandbox_idx % max(1, caps.numa_nodes)
    ff_bin = caps.boostmedia_ffmpeg or caps.stock_ffmpeg
    bitrate = BITRATE_KBPS.get((width, height), 1500)
    gop = max(15, int(round(fps * 2)))

    cmd: List[str] = [
        "numactl", f"--cpunodebind={numa_node}", f"--membind={numa_node}",
        ff_bin, "-hide_banner", "-loglevel", "error",
        "-f", "x11grab", "-draw_mouse", "0",
        "-framerate", str(fps), "-video_size", f"{width}x{height}", "-i", display,
    ]
    if adaptive_vfr and codec != "libwebp":
        vfr_flag = "-vsync" if ff_bin == "/usr/bin/ffmpeg" else "-fps_mode"
        cmd += ["-vf", "mpdecimate=hi=512:lo=256:frac=0.02:max=7", vfr_flag, "vfr"]

    cmd += ["-threads", str(threads), "-pix_fmt", "yuv420p"]
    if codec == "libx264":
        cmd += [
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-b:v", f"{bitrate}k", "-maxrate", f"{int(bitrate * 1.5)}k", "-bufsize", f"{bitrate}k",
            "-g", str(gop), "-f", "h264", output_target,
        ]
    elif codec == "libx265":
        x265_params = f"log-level=error:pools={threads}:frame-threads=1:keyint={gop}:vbv-maxrate={int(bitrate * 1.5)}:vbv-bufsize={bitrate}"
        cmd += [
            "-c:v", "libx265", "-preset", "ultrafast", "-tune", "zerolatency",
            "-b:v", f"{bitrate}k", "-x265-params", x265_params, "-f", "hevc", output_target,
        ]
    else:
        cmd += ["-c:v", "libwebp", "-quality", "75", "-compression_level", "2", "-f", "image2pipe", output_target]

    return {
        "protocol_version": PROTOCOL_VERSION,
        "fallback": False,
        "codec": codec,
        "rationale": rationale,
        "boostmedia_active": caps.boostmedia_ffmpeg is not None,
        "numa_node": numa_node,
        "enc_threads": threads,
        "adaptive_vfr": adaptive_vfr and codec != "libwebp",
        "ddr4_bandwidth_warning": ddr4_warning,
        "cmd": cmd,
        "cgroup_burst": recommend_cgroup_burst(caps, quota_cores=quota_cores),
        "host_caps": asdict(caps),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Build silicon-aware BoostMedia + VFR + NUMA + CPU Burst plan")
    ap.add_argument("--prefix", default=os.environ.get("AGENTBOOST_MEDIA_PREFIX", "/opt/boostmedia"))
    ap.add_argument("--sandbox-idx", type=int, default=0)
    ap.add_argument("--display", default=":100.0")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=float, default=15.0)
    ap.add_argument("--codec", default=os.environ.get("AGENTBOOST_MEDIA_CODEC", "auto"))
    ap.add_argument("--prefer-hevc", action="store_true")
    ap.add_argument("--no-vfr", action="store_true")
    ap.add_argument("--threads", type=int, default=0)
    ap.add_argument("--quota-cores", type=float, default=0.6)
    ap.add_argument("--memory-class", default="unknown", choices=["unknown", "ddr4", "ddr5"])
    args = ap.parse_args()

    media_off = os.environ.get("AGENTBOOST_MEDIA_OFF", "0") == "1"
    vfr = (not args.no_vfr) and (os.environ.get("AGENTBOOST_MEDIA_VFR", "1") != "0")
    caps = detect_host_caps(boostmedia_prefix=args.prefix, memory_class_override=args.memory_class)
    plan = build_media_plan(
        caps=caps,
        sandbox_idx=args.sandbox_idx,
        display=args.display,
        width=args.width,
        height=args.height,
        fps=args.fps,
        codec_req=args.codec,
        prefer_hevc=args.prefer_hevc,
        adaptive_vfr=vfr,
        enc_threads=args.threads,
        quota_cores=args.quota_cores,
        media_off=media_off,
    )
    print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    main()
