# Streaming Media Boost Protocol & Bare-Metal Evidence

> Protocol version: **2026-12-30**. Reference contract for `skills/sandbox-runtime-perf-media-boost`.

## 1. Environment & Fallback Contract

| Variable | Default | Purpose |
|---|---|---|
| `AGENTBOOST_MEDIA_OFF` | `0` | Set to `1` to bypass BoostMedia/VFR/pinning and fall back cleanly to stock `/usr/bin/ffmpeg` |
| `AGENTBOOST_MEDIA_PREFIX` | `/opt/boostmedia` | Install prefix for `boostkit/ffmpeg`, `boostkit/x265` (SVE), and `boostkit/libwebp` |
| `AGENTBOOST_MEDIA_CODEC` | `auto` | `auto` (recommended), `x264`, `x265`, or `webp` |
| `AGENTBOOST_MEDIA_VFR` | `1` | `1` enables `mpdecimate` + `-fps_mode vfr` (`2↔15 fps`); `0` forces constant FPS |
| `AGENTBOOST_MEDIA_THREADS` | `auto` | `2` for `≤720p`, `4` for `1080p` (never `0` on multi-NUMA hosts) |

## 2. Hardware Selection Matrix (Auto-Enforced by `media_profile.py`)

| Target Silicon | Detected Features | Recommended Pipeline | Rationale |
|---|---|---|---|
| **Kunpeng 920 7280Z (SVE, DDR5)** | `aarch64` + `sve` + `ddr5` | `BoostMedia FFmpeg 7.1.1` + `libx264` (WebRTC default) or `boostkit/x265` SVE (HEVC) + Per-Die NUMA + VFR + `cpu.cfs_burst_us` | `2.77–2.86×` `x265` SVE, `33×` `sws_scale`, `96` (`H.265`) to `128+` (`H.264`) `1080p30` streams/BMS |
| **Kunpeng 920 (Non-SVE, DDR4)** | `aarch64` (no `sve`) or `ddr4` | `BoostMedia FFmpeg 7.1.1` + `libx264` (`ultrafast`) + `720p` Adaptive VFR (`2↔15 fps`) + Per-Die NUMA | Avoids non-SVE `x265` penalty & stays at `30–58 GB/s` DDR (`64–96` sandboxes) safely inside DDR4 ceiling |
| **x86 Intel Xeon / AMD EPYC** | `x86_64` + `avx2`/`avx512f` | `FFmpeg 7.1.1` (`-march=native`) + `libx264`/`libx265` + Per-Socket NUMA + `2–4t` cap + VFR + CPU Burst | Cuts host CPU `-34%` (thread cap), `-38%` (VFR), and `-29%` frame P99 (CPU Burst) |

## 3. Quality Parity & `timings.csv` Contract

Every A/B benchmark run via `references/media_ab_bench.py` MUST verify:
1. **Matched target bitrate:** `1500 kbps` (`1280×720`), `3500 kbps` (`1920×1080`).
2. **PSNR/SSIM parity gate:** `|PSNR_boost - PSNR_base| ≤ 0.20 dB` and `SSIM_boost ≥ 0.985` on sharp UI text frames.
3. **`triage.py`-compatible `timings.csv` & `summary.json`:** Emits `case,rep,pass,command,status,elapsed,verified,arm,fps,psnr_db,ssim` plus `summary.json` (`{"status": ..., "cases": {...}}`) so results pass directly into `../sandbox-runtime-perf-tenant-image/references/triage.py --timings timings.csv --summary summary.json --global` (and fail closed if PSNR/SSIM parity fails).

## 4. Measured Bare-Metal Reference Data (HCE 2.0 `5.10.0-182`, `2026-12-30`)

* **KP920 7280Z (`160c`, DDR5-4800) Micro-Kernels (`4t`):**
  * `sws_scale` RGB→YUV: `88.5 → 1,966.8 fps` (`22.2×`, `720p`) and `40.4 → 1,313.9 fps` (`32.5×`, `1080p`) vs. stock HCE `FFmpeg 4.2.4` (beats Intel Xeon 8378C `1,664 / 879 fps`).
  * `boostkit/x265` SVE (`ultrafast`): `35.6 → 98.6 fps` (`2.77×`, `3.06×↓` cores, `720p@15`, matched `PSNR 46.26 dB / SSIM 0.9913`) and `20.6 → 58.9 fps` (`2.86×`, `3.29×↓` cores, `1080p@30`, matched `PSNR 44.22 dB / SSIM 0.9869`).
  * `boostkit/libwebp`: `+44%` (`720p`) / `+48%` (`1080p`).
* **Per-Die NUMA + Thread Cap (`N=16`, `720p@15` H.265):**
  * KP920: `HCCS 19.0% → 0.4–0.5%` (`38–47×↓`); combined with BoostMedia SVE, host CPU `8.45% → 2.40%` (`3.52×↓`).
  * Intel 8378C (`76c`, AVX-512): host CPU `5.51% → 3.62%` (`-34.3%`).
* **Adaptive VFR (`2↔15 fps`) + Cgroup v1 `cpu.cfs_burst_us`:**
  * VFR (`N=64` H.265): host CPU `-33%` on KP920 (`10.13% → 6.78%`, DDR `49.9 → 38.2 GB/s`) & `-38%` on Intel (`16.70% → 10.37%`, `-46 W`) with `0.0%` dropped frames.
  * CPU Burst (`N=16` H.265, `0.6c` cap): frame P99 `-30.6%` on KP920 (`270.8 → 188.0 ms`) & `-29.0%` on Intel (`202.8 → 144.1 ms`, `31.8×↓` throttling).
  * Real `kuasar-sandbox v0.3.2` (`16` VMs, `0.35c` cap): Restore P50 `2.12×↓` (`615.9 → 291.0 ms`) on KP920 and `3.00×↓` (`279.5 → 93.5 ms`) + Exec P99 `4.02×↓` (`196.4 → 48.8 ms`) on Intel.
* **Heavy `1080p@30fps` Saturation Wall:**
  * H.265: Intel 8378C fails SLA at `N=64` (`27.2 fps`, `88.8%` CPU, `654 W`); KP920 BoostMedia SVE holds `29.66 fps` at `N=64` (`40.9%` CPU) and `29.47 fps` at `N=96` (`76.4%` CPU) — **`2.0×` max density (`96` vs `48`)**.
  * H.264: Intel 8378C fails SLA at `N=128` (`27.8 fps`, `96.4%` CPU, `668 W`); KP920 holds `29.0 fps` at **`21.5%` CPU** (`269.7 GB/s` DDR5, `0.28%` HCCS).
