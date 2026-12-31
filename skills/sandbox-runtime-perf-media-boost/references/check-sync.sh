#!/bin/sh
# Consistency check for sandbox-runtime-perf-media-boost (mirrors host-boost check-sync.sh).
set -eu
cd "$(dirname "$0")/.."

fail=0
need() {
  if ! grep -q -- "$1" "$2"; then
    echo "MISSING: $1 in $2" >&2
    fail=1
  fi
}

# Protocol version sync
for f in SKILL.md references/protocol.md references/media_profile.py references/build_boostmedia.sh references/media_ab_bench.py references/media-selftest.sh; do
  if ! grep -q '2026-12-30' "$f"; then
    echo "VERSION MISMATCH: $f" >&2
    fail=1
  fi
done

# Required entry references
for term in 'references/protocol.md' 'references/media_profile.py' 'references/build_boostmedia.sh' 'references/media_ab_bench.py' 'references/media-selftest.sh' 'references/check-sync.sh'; do
  need "$term" SKILL.md
done

# Required protocol keywords
for f in SKILL.md references/protocol.md; do
  for term in 'AGENTBOOST_MEDIA_OFF' 'mpdecimate' 'cpu.cfs_burst_us' 'PSNR' 'timings.csv'; do
    need "$term" "$f"
  done
done

# Python syntax check
for py in references/media_profile.py references/media_ab_bench.py; do
  if ! python3 -c 'import ast, sys; ast.parse(open(sys.argv[1], encoding="utf-8").read())' "$py"; then
    echo "SYNTAX ERROR: $py" >&2
    fail=1
  fi
done

# Shell syntax check
for shf in references/build_boostmedia.sh references/media-selftest.sh references/check-sync.sh; do
  if ! bash -n "$shf"; then
    echo "SHELL SYNTAX ERROR: $shf" >&2
    fail=1
  fi
done

# Run regression selftest
if ! sh references/media-selftest.sh >/dev/null; then
  echo "media selftest failed" >&2
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  exit 1
fi
echo "sync ok"
