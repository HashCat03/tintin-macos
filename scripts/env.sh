# Shared environment for the Tintin Wine setup. Source this from bash, don't run it.
#
# Translation layer: Wine Staging 11.23 (Gcenx build) with the fixes from wine-patch/ (apply.sh). Unpatched,
# Wine 11's WoW64 mode crashes 32-bit code under Rosetta (WineHQ bug 60494, "read access to 0x2ec5").
WINE_BIN="/Applications/Wine Staging.app/Contents/Resources/wine/bin"
export PATH="$WINE_BIN:$PATH"
export WINEPREFIX="${WINEPREFIX:-$HOME/Games/Tintin}"
export WINEDEBUG="${WINEDEBUG:--all}"
# No Mono/Gecko download prompts, no Linux-style menu entries in ~/.local
export WINEDLLOVERRIDES="${WINEDLLOVERRIDES:-mscoree,mshtml=;winemenubuilder.exe=d}"

wine() { "$WINE_BIN/wine" "$@"; }
winpath() { wine winepath -w "$1" 2>/dev/null | tr -d '\r'; }

TINTIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TINTIN_ISO="$(ls "$TINTIN_DIR"/*.iso 2>/dev/null | head -1 || true)"
CDROM_MNT="$WINEPREFIX/cdrom"

# Mount the retail DVD image read-only and expose it to Windows as drive D: (CD-ROM).
mount_iso() {
  [ -n "$TINTIN_ISO" ] || { echo "No .iso found in $TINTIN_DIR" >&2; return 1; }
  mkdir -p "$CDROM_MNT"
  if ! mount | grep -q " on $CDROM_MNT "; then
    hdiutil attach -readonly -nobrowse -noverify -mountpoint "$CDROM_MNT" "$TINTIN_ISO" >/dev/null ||
      { echo "Could not mount $TINTIN_ISO" >&2; return 1; }
  fi
  ln -sfn ../cdrom "$WINEPREFIX/dosdevices/d:"
  wine reg add 'HKLM\Software\Wine\Drives' /v 'd:' /t REG_SZ /d cdrom /f >/dev/null 2>&1
}

unmount_iso() {
  if mount | grep -q " on $CDROM_MNT "; then hdiutil detach "$CDROM_MNT" >/dev/null 2>&1 || true; fi
}
