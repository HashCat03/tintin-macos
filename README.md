# The Adventures of Tintin on Apple Silicon Macs (unofficial compatibility fix)

Runs **The Adventures of Tintin: The Secret of the Unicorn** (PC, 2011, DirectX 9, 32-bit) on an
Apple Silicon Mac through Wine, as a normal Mac app:

- starts through Ubisoft Connect (needed for the game's activation; works offline once activated)
- full screen at the display's native resolution, including the area beside the notch
- Cmd-Tab and Mission Control work; the game cannot grab the mouse pointer
- no 16:9 black bars on screens like the MacBook's 1.54:1, with a Vert+ field of view (experimental)

You need your own copy of the game. This repository contains no game files.

This is not a crack. It contains no keys, no patched or unpacked game executables and nothing that
removes, emulates or bypasses the game's copy protection, Ubisoft Connect's login or the activation: the
game still starts through Ubisoft Connect and needs your own activated copy. Please do not ask for or
share game files, keys or cracked executables in issues.

Tested with the retail DVD (USA, multi-language) on an M4 Pro MacBook Pro with macOS 27.2 and Gcenx's
Wine Staging 11.23. Earlier macOS versions and digital versions of the game are untested.

## Why this needs patches

Stock Wine can't run this game on Apple Silicon:

| Problem | Fix |
| --- | --- |
| Wine 11 crashes 32-bit code under Rosetta 2 ([WineHQ bug 60494](https://bugs.winehq.org/show_bug.cgi?id=60494)) | `wine-patch/0001`, applied to `wow64cpu.dll` by `patch_wow64cpu.py` |
| Ubisoft Connect's window stays black (its Chromium GPU process draws into another process's window) | `wine-patch/0002` (win32u) |
| Ubisoft Connect's Chromium renderers crash under Rosetta (V8's JIT) | `wine-patch/0003` (ntdll): renderers start with `--js-flags=--jitless` |
| The game re-centers the cursor every frame and traps the Mac pointer | `wine-patch/0004` (winemac): new Mac Driver option `IgnoreMouse` |
| A monitor plugged in after Wine started gets a window twice the screen size | `wine-patch/0005` (winemac): keeps Retina mode for it |
| The retail installer needs a Windows setup run | `scripts/install.sh` unpacks the DVD with `innoextract` |
| The game letterboxes everything to 16:9 and keeps the vertical field of view | `gamefix/aspectfix.c`, see below |

`wine-patch/apply.sh` installs prebuilt copies of the patched modules into Wine Staging 11.23 (it refuses
any other build and keeps the originals as `*.orig`). `wine-patch/BUILD.md` explains how to rebuild them,
`wine-patch/SOURCE.md` lists their sources.

## Install

All commands run in Terminal from this repository's folder.

0. Rosetta 2 (the Wine build is x86_64), the tools, and this repository:

   ```bash
   softwareupdate --install-rosetta --agree-to-license
   brew install innoextract mingw-w64
   git clone https://github.com/HashCat03/tintin-macos.git && cd tintin-macos
   ```

   Downloaded the ZIP instead? Run `xattr -dr com.apple.quarantine .` in the unpacked folder first.

1. Wine Staging **11.23** by Gcenx (exactly this version: `wine-patch/apply.sh` refuses every other build):

   ```bash
   curl -L -o /tmp/wine-staging-11.23.tar.xz https://github.com/Gcenx/macOS_Wine_builds/releases/download/11.23/wine-staging-11.23-macos-x64.tar.xz
   tar -xf /tmp/wine-staging-11.23.tar.xz -C /Applications
   xattr -dr com.apple.quarantine "/Applications/Wine Staging.app"
   ```

   (The Homebrew cask `gcenx/wine/wine@staging` installs the newest Gcenx build, so it only works while
   that is still 11.23.)

2. Patch Wine:

   ```bash
   wine-patch/apply.sh
   ```

3. Make an image of your retail DVD with another Mac's drive or a USB DVD drive (Disk Utility > File >
   New Image > Image from the disc, format "DVD/CD master"), rename the `.cdr` to `Tintin.iso` and put it
   into this folder.

4. Install the game into `~/Games/Tintin` (about 10 GB free space needed):

   ```bash
   scripts/install.sh
   ```

5. Install Ubisoft Connect into the same Wine prefix. Start it once (it updates itself and may restart a
   few times under Rosetta, give it a few minutes), log in and activate the game with the key from the
   DVD case, then quit it:

   ```bash
   curl -L -o "$HOME/Games/UbisoftConnectInstaller.exe" https://static3.cdn.ubi.com/orbit/launcher_installer/UbisoftConnectInstaller.exe
   WINEPREFIX="$HOME/Games/Tintin" WINEDLLOVERRIDES="mscoree,mshtml=;winemenubuilder.exe=d" \
     "/Applications/Wine Staging.app/Contents/Resources/wine/bin/wine" "$HOME/Games/UbisoftConnectInstaller.exe"
   ```

   If Ubisoft Connect lists the game as not installed, use "Locate installed game" and pick
   `C:\Program Files (x86)\Ubisoft\Tintin`.

6. Build the app into `/Applications/Tintin.app`:

   ```bash
   scripts/build_app.sh
   ```

   To give it an icon, put your own `Tintin.icns` into `app/` before building.

Open Tintin.app to play. Hold Option while opening it to get the game's own launcher instead
(language, graphics). The launch log is `~/Library/Logs/Tintin.log`.

Undo the Wine patches: copy each `*.orig` back over its file in
`/Applications/Wine Staging.app/Contents/Resources/wine/lib/wine/x86_64-unix` (`ntdll.so`, `win32u.so`,
`winemac.so`) and `x86_64-windows` (`wow64cpu.dll`).

## Layout

| What | Where |
| --- | --- |
| Wine prefix | `~/Games/Tintin` |
| Game files | `~/Games/Tintin/drive_c/Program Files (x86)/Ubisoft/Tintin` |
| Saves and `Tintin.config` | `~/Games/Tintin/drive_c/users/<you>/Documents/The Adventures of Tintin` |
| Mac app | `/Applications/Tintin.app`, built from `app/` |
| Launch log | `~/Library/Logs/Tintin.log` |

## What Tintin.app does

- sets the game's resolution to the main display's real pixel size at every start once the game has
  written its `Tintin.config` (Wine runs in Retina mode, the game is marked DPI-aware), so the game never
  changes the display mode; after the very first start, quit and open Tintin.app again
- keeps the prefix's Documents/Desktop/... folders inside the prefix: an app opened from the Finder may
  not read `~/Documents`, and the game then can't find its settings
- turns Ubisoft Connect's overlay off and its forced offline mode off (`settings.yaml`); the overlay's
  extra Chromium processes are what Rosetta crashes
- waits until Ubisoft Connect has settled (under Rosetta it often restarts once in the first seconds),
  then launches the game through it and retries if the game was cut off
- lets the game start while Ubisoft Connect is offline: Ubisoft Connect then passes `-offline`, which the
  game mistakes for the name of its data file, so three symlinks with such names point at the real data
  files (no game file is modified, no check is skipped)
- starts `aspectfix.exe` next to the game
- closes Ubisoft Connect and everything else Wine started 20 seconds after the game ends

Registry settings are in `scripts/tintin-performance.reg` (wined3d with the threaded command stream,
2 GB reported video memory, Retina mode at 192 dpi, `IgnoreMouse` for the game, Windows 7 for the game
and Windows 10 for Ubisoft Connect).

## Widescreen and field of view (experimental)

The LyN engine letterboxes the 3D view to a fixed 16:9 and keeps the vertical field of view, so a
1.54:1 MacBook screen gets black bars, and simply removing them crops the sides. `aspectfix.exe`
changes only rendering values in the memory of your own running game; no file on disk is touched and
the game's copy protection and activation stay fully in place:

- the engine's 16:9 ratio becomes the back buffer's ratio: no bars
- on screens narrower than 16:9, the projection, the water's projector and the screen/world conversion
  (markers, on-screen tests) get a Vert+ field of view: the 16:9 width stays, more is visible at the top
  and bottom

Cinematic 2.4:1 scenes keep their bars. On a 16:9 screen nothing changes; on a wider screen the side bars
disappear too (the vertical field of view stays). The tool checks every byte it replaces and does nothing
on an unknown game version; its log lines start with `aspectfix:`.

For troubleshooting, `gamefix/build.sh` also builds `peek.exe`, which prints the renderer's ratio and
viewport while the game runs:
`WINEPREFIX="$HOME/Games/Tintin" "/Applications/Wine Staging.app/Contents/Resources/wine/bin/wine" gamefix/peek.exe`

## Known limits

- The game ignores the mouse (by design of `IgnoreMouse`): play with the keyboard (controllers are
  untested).
- After switching to another monitor, restart the game so it picks up the new resolution.
- The game restarts itself once right after launch; that is normal.
- Ubisoft Connect updates itself and may break with a future version.
- Needs Rosetta 2.

## License

The code in this repository is MIT licensed, see `LICENSE`. The exception is `wine-patch/` (the Wine
patches, the modified Wine modules in `bin/` and the scripts that go with them): it is licensed under the
LGPL 2.1 or later like Wine itself, see `wine-patch/COPYING.LIB`; the sources of the binaries are listed
in `wine-patch/SOURCE.md`.

`gamefix/aspectfix.c` contains a few dozen bytes of the game's original machine code, only to recognise
the exact game version before it changes the running game. The repository contains no game files, keys
or artwork.

The Adventures of Tintin, Tintin, Hergé, Ubisoft, Ubisoft Connect, Solidshield, Apple, macOS, Rosetta,
Wine and other names are trademarks of their respective owners and are used only to describe
compatibility. This is an unofficial fan project, not affiliated with or endorsed by Ubisoft, Moulinsart,
Hergé's estate, Apple or the Wine project. Thanks to Gcenx for the macOS Wine builds and to the Wine,
Wine Staging and innoextract projects.
