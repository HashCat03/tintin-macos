#!/bin/bash
# Builds Tintin.app into /Applications and a zip in dist/. Usage: scripts/build_app.sh [version]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:-$(cat "$ROOT/app/VERSION")}"
OUT="/Applications/Tintin.app"

[ -f "$ROOT/gamefix/aspectfix.exe" ] || "$ROOT/gamefix/build.sh"   # needs: brew install mingw-w64
rm -rf "$OUT"
mkdir -p "$OUT/Contents/MacOS" "$OUT/Contents/Resources"
sed "s/__VERSION__/$VERSION/g" "$ROOT/app/Info.plist" > "$OUT/Contents/Info.plist"
cp "$ROOT/app/Tintin" "$OUT/Contents/MacOS/Tintin"
chmod +x "$OUT/Contents/MacOS/Tintin"
# Optional icon: put your own Tintin.icns into app/ (not part of the repository)
[ -f "$ROOT/app/Tintin.icns" ] && cp "$ROOT/app/Tintin.icns" "$OUT/Contents/Resources/Tintin.icns"
cp "$ROOT/gamefix/aspectfix.exe" "$OUT/Contents/Resources/aspectfix.exe"
codesign --force --sign - "$OUT" >/dev/null 2>&1 || true   # ad-hoc, keeps Gatekeeper quiet locally
touch "$OUT"

mkdir -p "$ROOT/dist"
rm -f "$ROOT/dist/Tintin.zip"
ditto -c -k --keepParent "$OUT" "$ROOT/dist/Tintin.zip"
echo "Built Tintin $VERSION -> $OUT and dist/Tintin.zip"
