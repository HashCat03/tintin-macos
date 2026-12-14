# Rebuilding the patched Wine modules

`apply.sh` installs the prebuilt files from `bin/` into Gcenx Wine Staging 11.23 (sources: `SOURCE.md`).
To rebuild them after changing a patch, on Apple Silicon. For another Wine version, the patch contexts,
the SHA-256 values in `apply.sh` and the offsets in `patch_wow64cpu.py` must be redone as well.

1. Sources: Wine 11.23 plus wine-staging 11.23 (`python3 -I wine-staging-11.23/staging/patchinstall.py
   DESTDIR=wine-11.23 --all`), then `git apply` the patches 0002–0005 from this folder
   (`make_remote_surface_patch.py <wine-src>` applies the 0002 change as a script instead). 0001 is the source
   form of the wow64cpu fix; nothing here is built from it: `patch_wow64cpu.py` applies the same change to the
   bundle's `wow64cpu.dll` (its offsets are specific to Wine 11.23).
2. Homebrew bison first in PATH (`/opt/homebrew/opt/bison/bin`); the system bison is too old.
3. Configure and build in a separate `build64` folder, everything under `arch -x86_64` so the result matches the
   x86_64 build in the bundle:

   ```bash
   arch -x86_64 /bin/bash -c 'export MACOSX_DEPLOYMENT_TARGET=10.15; ../wine-11.23/configure --enable-win64 \
     --enable-archs=none --disable-tests --without-x --without-freetype --without-gstreamer --without-sdl \
     --without-cups CC="clang -arch x86_64" CFLAGS="-O2 -march=core2" ac_cv_func_pipe2=no'
   arch -x86_64 /bin/bash -c 'make -j10 dlls/win32u/win32u.so dlls/ntdll/ntdll.so dlls/winemac.drv/winemac.so'
   ```

   `--without-freetype` and `ac_cv_func_pipe2=no` keep the imports identical to the bundle's copies.
4. For each module: copy to `bin/`, `strip -x`, `install_name_tool -id NAME.so`, `codesign -f -s -`, and compare
   `nm -u` / `nm -gU` with the bundle's original (must be identical, except that `win32u.so` also imports
   `_NtCreateSection` and `_getenv` for patch 0002). The modules are plain Wine + Staging builds: Gcenx-only
   build settings in these three modules (e.g. ntdll's Vulkan ICD paths) are not carried over; the game uses
   wined3d with OpenGL and does not need them.

Patches:

| file | module | what |
|---|---|---|
| 0001 | wow64cpu.dll | recover when Rosetta drops the 32/64-bit mode switch (WineHQ 60494) |
| 0002 | win32u.so | draw into top-level windows of other processes (Ubisoft Connect's black window) |
| 0003 | ntdll.so | start Ubisoft Connect's Chromium renderers with V8's JIT off (Rosetta abort) |
| 0004 | winemac.so | option IgnoreMouse; no cursor warps while another app is active |
| 0005 | winemac.so | keep Retina mode for monitors connected after Wine started |
