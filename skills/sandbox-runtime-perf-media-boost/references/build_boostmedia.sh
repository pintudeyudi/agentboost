#!/usr/bin/env bash
# build_boostmedia.sh — Reproducible build of Huawei BoostMedia (FFmpeg 7.1.1 sws_scale +
# x265 NEON/SVE + libwebp) on Kunpeng 920 (HCE 2.0 / openEuler aarch64).
# Protocol version: 2026-12-30.
set -euo pipefail

PREFIX="${AGENTBOOST_MEDIA_PREFIX:-/opt/boostmedia}"
WORK="${WORK_DIR:-/tmp/boostmedia_build}"
FFMPEG_VER="7.1.1"
mkdir -p "${WORK}" "${PREFIX}"/{bin,lib,include}

ARCH="$(uname -m)"
if [ "${ARCH}" != "aarch64" ]; then
  echo "build_boostmedia.sh is for Kunpeng aarch64 hosts (detected: ${ARCH})." >&2
  echo "On x86_64, compile upstream FFmpeg ${FFMPEG_VER} with -O3 -march=native instead." >&2
  exit 1
fi

HAS_SVE=0
if grep -qw "sve" /proc/cpuinfo; then
  HAS_SVE=1
fi
echo "Detected aarch64 host (SVE=${HAS_SVE}), installing BoostMedia to ${PREFIX}"

cd "${WORK}"
[ -d x265 ] || git clone --depth 1 https://gitcode.com/boostkit/x265.git x265
[ -d ffmpeg ] || git clone --depth 1 https://gitcode.com/boostkit/ffmpeg.git ffmpeg
[ -d libwebp ] || git clone --depth 1 https://gitcode.com/boostkit/libwebp.git libwebp

# 1. Build Huawei BoostMedia x265 (auto-enables SVE on SVE-capable Kunpeng 920 7280Z)
mkdir -p "${WORK}/x265/build" && cd "${WORK}/x265/build"
cmake -DCMAKE_INSTALL_PREFIX="${PREFIX}" -DENABLE_SHARED=ON -DENABLE_CLI=ON ../source
make -j"$(nproc)"
make install
cp -av "${WORK}/x265/build"/libx265.so* "${PREFIX}/lib/" 2>/dev/null || true

# 2. Patch & build Huawei BoostMedia libwebp
cd "${WORK}/libwebp"
rm -rf libwebp-1.2.1
tar -xzf libwebp-1.2.1.tar.gz
cd libwebp-1.2.1
patch -p1 < ../0001-webp_1.2.1-optimize-v1.0.1.patch
mkdir -p build && cd build
cmake -DCMAKE_INSTALL_PREFIX="${PREFIX}" -DBUILD_SHARED_LIBS=ON -DWEBP_BUILD_CWEBP=ON ..
make -j"$(nproc)"
make install

# 3. Download, patch & build Huawei BoostMedia FFmpeg 7.1.1 (sws_scale optimize patch)
cd "${WORK}"
if [ ! -f "ffmpeg-${FFMPEG_VER}.tar.xz" ] && [ ! -f "ffmpeg-${FFMPEG_VER}.tar.gz" ]; then
  wget -q --timeout=30 "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VER}.tar.xz" \
    || wget -q --timeout=30 "https://gh-proxy.com/https://github.com/FFmpeg/FFmpeg/archive/refs/tags/n${FFMPEG_VER}.tar.gz" -O "ffmpeg-${FFMPEG_VER}.tar.gz"
fi
rm -rf "ffmpeg-${FFMPEG_VER}-bm"
if [ -f "ffmpeg-${FFMPEG_VER}.tar.xz" ]; then
  tar -xf "ffmpeg-${FFMPEG_VER}.tar.xz" && mv "ffmpeg-${FFMPEG_VER}" "ffmpeg-${FFMPEG_VER}-bm"
else
  tar -xf "ffmpeg-${FFMPEG_VER}.tar.gz" && mv "FFmpeg-n${FFMPEG_VER}" "ffmpeg-${FFMPEG_VER}-bm"
fi

cd "${WORK}/ffmpeg-${FFMPEG_VER}-bm"
patch -p1 < "${WORK}/ffmpeg/ffmpeg-7.1.1_sws_scale_optimize.patch"
MARCH_FLAG="-O3"
[ "${HAS_SVE}" -eq 1 ] && MARCH_FLAG="-O3 -march=armv8.2-a+sve"

PKG_CONFIG_PATH="${PREFIX}/lib/pkgconfig:${PREFIX}/lib64/pkgconfig:/usr/lib64/pkgconfig" \
./configure --prefix="${PREFIX}" \
  --enable-gpl --enable-shared \
  --enable-libx264 --enable-libx265 --enable-libopus --enable-libwebp --enable-libxcb \
  --extra-cflags="${MARCH_FLAG} -I${PREFIX}/include" \
  --extra-ldflags="-L${PREFIX}/lib -L${PREFIX}/lib64 -Wl,-rpath,${PREFIX}/lib:${PREFIX}/lib64" \
  --disable-doc --disable-debug
make -j"$(nproc)"
make install

echo "BoostMedia installed successfully -> ${PREFIX}/bin/ffmpeg"
LD_LIBRARY_PATH="${PREFIX}/lib:${PREFIX}/lib64" "${PREFIX}/bin/ffmpeg" -version | head -n 3
