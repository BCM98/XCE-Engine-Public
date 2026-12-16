#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Cross-build on x86-64 Linux; Zig 0.14.1 is supplied by the builder, never fetched.
set -euo pipefail
test "$#" -eq 2 || { echo 'Usage: bash compile.sh /path/to/zig /fresh/output' >&2; exit 2; }
ZIG="$(realpath "$1")"
HERE="$(dirname "$(realpath "$0")")"
mkdir -m700 "$2"
OUT="$(realpath "$2")"
echo "9df4f1d2eaa7c6ee7649d0e13853ad40deed5d94e643e9ff2a2bab52ffd9feee  $ZIG" | sha256sum --check -
test "$("$ZIG" version)" = 0.14.1
export ZIG_GLOBAL_CACHE_DIR="$OUT/.zig-global" ZIG_LOCAL_CACHE_DIR="$OUT/.zig-local"
for T in aarch64 x86_64; do
 "$ZIG" cc -target "$T-macos.14.0" -Wall -Wextra -Werror -Os -s -o "$OUT/launcher-$T" "$HERE/launcher.c"
done
cc -Wall -Wextra -Werror -O2 -o "$OUT/launch-test" "$HERE/launcher.c"
sha256sum "$OUT"/launcher-*
python3 -I -B -c 'import runpy,sys;runpy.run_path(sys.argv[1])["test_contract"](sys.argv[2])' "$HERE/build_macos.py" "$OUT/launch-test"
