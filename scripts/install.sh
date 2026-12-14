#!/bin/bash
# Installs The Adventures of Tintin from the retail ISO into a Wine prefix (~/Games/Tintin).
#
# The retail Inno Setup crashed under unpatched Wine 11 (WoW64 mode under Rosetta, see wine-patch/0001),
# and it would need the DVD's other installers too: the files are unpacked natively with innoextract
# instead, and the installer's registry entries are written from tintin-install.reg.
# Needs: Wine Staging 11.23 (README step 1), wine-patch/apply.sh, brew install innoextract
# The retail ISO goes into the repository folder (any name ending in .iso).
set -euo pipefail
source "$(dirname "$0")/env.sh"

GAME_DIR="$WINEPREFIX/drive_c/Program Files (x86)/Ubisoft/Tintin"

[ -f "$WINE_BIN/../lib/wine/x86_64-windows/wow64cpu.dll.orig" ] || { echo "Run wine-patch/apply.sh first." >&2; exit 1; }
mkdir -p "$(dirname "$WINEPREFIX")"

[ -d "$WINEPREFIX/drive_c" ] || { wine wineboot --init; wineserver -w; }

if [ ! -f "$GAME_DIR/TINTIN.exe" ]; then
  mount_iso
  tmp="$WINEPREFIX/drive_c/Program Files (x86)/Ubisoft/_extract"
  rm -rf "$tmp"; mkdir -p "$tmp"
  innoextract -e -m -q --progress=0 -d "$tmp" "$CDROM_MNT/setup.exe"
  mv "$tmp/app" "$GAME_DIR"; rmdir "$tmp"
  unmount_iso
fi

wine 'C:\windows\syswow64\regedit.exe' /S "$(winpath "$TINTIN_DIR/scripts/tintin-install.reg")"
wine regedit /S "$(winpath "$TINTIN_DIR/scripts/tintin-performance.reg")"
wineserver -w

echo "Game installed in: $GAME_DIR"
echo "Next: Ubisoft Connect (README step 5), then scripts/build_app.sh."
