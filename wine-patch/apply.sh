#!/bin/bash
# Re-applies the Wine fixes after Wine Staging was (re)installed or updated:
#  1. wow64cpu.dll: Rosetta mode-switch fix (WineHQ bug 60494), patched in the bundle and the Tintin prefix
#  2. win32u.so: shared surfaces for cross-process drawing (Ubisoft Connect's black window), built from
#     Wine Staging 11.23 + 0002-win32u-*.patch, replaces the bundle's copy
#  3. ntdll.so: starts Ubisoft Connect's Chromium renderers with V8's JIT off (Rosetta crash), built from
#     Wine Staging 11.23 + 0003-ntdll-*.patch, replaces the bundle's copy
#  4. winemac.so: new Mac Driver option IgnoreMouse (set for TINTIN.exe): the game can no longer
#     move or confine the Mac cursor and gets no mouse input; and no cursor warps while another app
#     is active; and Retina mode stays on for a monitor connected after Wine started.
#     Built from Wine Staging 11.23 + 0004-winemac-*.patch + 0005-winemac-*.patch
# All refuse to touch anything that is not the Gcenx Wine Staging 11.23 build (wow64cpu.dll sha256:
# original 23ba095a19e66d24f119305c1ed2a72ad2fc598c440e828efb0a1a85ea0981b3,
# patched  89a43d12027df645d6623a6828024516ac4978ec023552d502a9c7641010da04).
# Way back: copy the .orig files next to the patched ones over them.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WINE_LIB="/Applications/Wine Staging.app/Contents/Resources/wine/lib/wine"

for dll in "$WINE_LIB/x86_64-windows/wow64cpu.dll" "$HOME/Games/Tintin/drive_c/windows/system32/wow64cpu.dll"; do
  [ -f "$dll" ] && python3 -I "$HERE/patch_wow64cpu.py" "$dll"
done

# install_so NAME ORIGINAL_SHA256: put bin/NAME into the bundle, keeping the original as NAME.orig
install_so() {
  local name=$1 orig_sha=$2 new="$HERE/bin/$1" so="$WINE_LIB/x86_64-unix/$1" new_sha cur_sha
  new_sha=$(shasum -a 256 "$new" | cut -d' ' -f1)
  cur_sha=$(shasum -a 256 "$so" | cut -d' ' -f1)
  if [ "$cur_sha" = "$new_sha" ]; then
    echo "already patched: $so"
  elif [ "$cur_sha" = "$orig_sha" ] || [ -f "$so.orig" ]; then
    [ -f "$so.orig" ] || cp -p "$so" "$so.orig"
    # new file + rename: running Wine processes keep their mapped copy
    cp "$new" "$so.new" && mv -f "$so.new" "$so"
    echo "patched: $so (original kept as $name.orig)"
  else
    echo "not the Wine Staging 11.23 build, left alone: $so" >&2
    return 1
  fi
}

install_so win32u.so b3c5290e1c3c12425811ef46c79c8abdb3d3d1b41cf394144e1d424a770da701
install_so ntdll.so e7f96590462d88226716da14cbb3393b565f226899fe8a2ceefac572fa172253
install_so winemac.so 373a675afd8584008cc6a760325e964cb0cc4f6aafcd63846df6c72030b68057
