---
name: sandbox-runtime-perf-media-boost
description: Media & streaming computer-use acceleration skill for AgentBoost (offline build-time & host-runtime). Eliminates CPU/DDR bottlenecks for live-video GUI agents (Skydive-style Xvfb + H.264/H.265 + Opus) on Kunpeng 920 and x86 without hardware VENC cards or live LLM context bloat: integrates Huawei BoostMedia (FFmpeg 7.1.1 sws_scale + SVE x265 + libwebp), enforces per-die NUMA pinning + encoder thread capping, enables motion-driven Adaptive VFR (2-15 fps), pairs with cgroup v1/v2 CPU Burst (cpu.cfs_burst_us / cpu.max.burst), and gates speedups with matched-bitrate PSNR/SSIM verification.
---

# Sandbox Streaming Media Boost (BoostMedia + Adaptive VFR + CPU Burst)

> Protocol version: **2026-12-30**. Companion skill to `skills/sandbox-runtime-perf-tenant-image` and `skills/sandbox-runtime-perf-host-boost`. Designed for **zero live-context bloat**: build and configure offline so runtime execution adds **0 tokens** to the agent LLM prompt.

## 1. Scope & Boundaries

| Layer | Owner | Live LLM Tokens |
|---|---|:-:|
| Build-time general image & runtimes | `sandbox-runtime-perf-tenant-image` | `0` |
| Host Zygote + elastic burst + Bouncer | `sandbox-runtime-perf-host-boost` | `0` |
| **Streaming GUI / Video Agent Media Pipeline** | **This skill (`sandbox-runtime-perf-media-boost`)** | **`0`** |

**Hard Boundaries:**
- **Never** push media tuning flags or codec recipes into the live customer agent prompt; bake `BoostMedia` into the sandbox media layer and enforce thread/VFR/NUMA policy via `references/media_profile.py`.
- **Always** gate codec/encoder changes with matched-bitrate **PSNR/SSIM parity** (`ΔPSNR ≤ 0.2 dB`, `SSIM ≥ 0.985`) via `references/media_ab_bench.py` so speedups never blur UI text.
- **Always** keep strict fallback: setting `AGENTBOOST_MEDIA_OFF=1` reverts cleanly to stock `/usr/bin/ffmpeg` with identical output format.
- **Respect silicon limits:** `boostkit/x265` SVE requires ARM `sve` (e.g. Kunpeng 920 7280Z); non-SVE KP920/DDR4 fleets MUST default to `BoostMedia FFmpeg + libx264` and `720p` Adaptive VFR to stay under DDR4 bandwidth ceilings.

## 2. Four Core Mechanisms

### 2.1 Build-Time Huawei `BoostMedia` Stack + CPU-Feature Guard (`references/build_boostmedia.sh`)
- Replaces slow distro `FFmpeg 4.2.4` with `boostkit/ffmpeg` (`ffmpeg-7.1.1_sws_scale_optimize.patch`, **`22–33×`** faster RGB→YUV `sws_scale` on KP920), `boostkit/x265` (**NEON+SVE**, **`2.77–2.86×`** faster & **`3.06–3.29×`** fewer cores), and `boostkit/libwebp` (**`+44–48%`**).
- `media_profile.py` inspects `/proc/cpuinfo` (`sve` / `avx512f`) and memory class (`ddr4` / `ddr5`) to choose the safe optimal encoder (`libx264` default for low-CPU WebRTC & non-SVE DDR4; `libx265` SVE for HEVC on SVE/DDR5 nodes).

### 2.2 Per-Die NUMA Pinning + Encoder Thread Capping (`-threads 2–4`)
- Stock `libx265`/`ffmpeg` with `-threads 0` spawns `64–128` threads per stream on many-core hosts, causing **`19%` cross-socket HCCS storms** on KP920 and **`+52%` wasted CPU** on x86.
- Pin every sandbox capture/encode pipeline to **one local NUMA die** (`numactl --cpunodebind=d --membind=d`) with **`-threads 2` (`720p`) or `4` (`1080p`)** and `-x265-params pools=N:frame-threads=1` (**`38–47×`** lower HCCS, **`3.52×`** lower host CPU on KP920, **`-34%`** CPU on Intel).

### 2.3 Motion-Driven Adaptive Variable Frame Rate (`2↔15 fps` VFR)
- Computer-use GUI screens are ~60% static reading with ~15% high-motion scroll/repaint bursts.
- Apply `-vf mpdecimate=hi=512:lo=256:frac=0.02:max=7` with `-fps_mode vfr` (`-vsync vfr` on FFmpeg 4.x) so static reading idles down to `~2 fps` while clicks/scrolls encode immediately at `15 fps` (**`-33–38%` CPU**, **`-23%` DDR**, **`0.0%` dropped motion frames**).

### 2.4 Cgroup v1/v2 CPU Burst (`cpu.cfs_burst_us` / `cpu.max.burst`)
- Keep steady-state per-sandbox CPU quota compact (`0.35–0.60c`) for high server density, and enable `cpu.cfs_burst_us` (HCE 2.0 / cgroup v1) or `cpu.max.burst` (cgroup v2) so banked idle credit absorbs scroll/keyframe & `kuasar-sandbox` restore spikes (**`-29–31%` frame P99**, **`2.1–3.0×`** faster restore, **`12.8–31.8×`** less throttling).

## 3. Verification & Files

- Contract, silicon matrix & bare-metal A/B evidence: `references/protocol.md`
- CPU/NUMA/VFR/cgroup command builder & fallback: `references/media_profile.py`
- Official Huawei `BoostMedia` build script (KP920): `references/build_boostmedia.sh`
- Same-batch A/B + PSNR/SSIM gate + `timings.csv` exporter: `references/media_ab_bench.py`
- Automated no-root regression selftest: `references/media-selftest.sh`
- Cross-file consistency check: `references/check-sync.sh`

## 4. Anti-Patterns

1. Leaving `ffmpeg` / `libx265` on default auto-threading (`-threads 0`) on 64–160 core NUMA hosts.
2. Shipping distro `FFmpeg 4.2.4` on Kunpeng 920 (`33×` slower `sws_scale` framebuffer RGB→YUV conversion).
3. Enabling `boostkit/x265` SVE on non-SVE KP920/DDR4 CPUs or saturating DDR4 with unthrottled `1080p@30fps` streams (`>64` streams hits `270+ GB/s` DDR).
4. Reporting media speedups without matched-bitrate PSNR/SSIM verification and `triage.py`-compatible `timings.csv`.
5. Putting media encoding flags into live agent LLM system prompts instead of compiling them into the sandbox media layer.
