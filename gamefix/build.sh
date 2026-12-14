#!/bin/bash
# Builds the 32-bit game helpers with mingw-w64 (brew install mingw-w64):
#   aspectfix.exe  screen ratio + Vert+ field of view, shipped in Tintin.app
#   peek.exe       prints the renderer's ratio and viewport fields (troubleshooting)
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:$PATH"
for t in aspectfix peek; do
  i686-w64-mingw32-gcc -O2 -Wall -s -o "$t.exe" "$t.c"
done
echo "built in $(pwd)"
