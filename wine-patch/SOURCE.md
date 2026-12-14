# Corresponding source for `bin/*.so`

`ntdll.so`, `win32u.so` and `winemac.so` in `bin/` are modified builds of the Wine modules of the same
name. Like Wine, they are licensed under the GNU Lesser General Public License 2.1 or later
(`COPYING.LIB`); the copyrights of the unmodified parts stay with the Wine authors (see `AUTHORS` in the
Wine source). Changed by HashCat03, December 2026.

Complete corresponding source:

1. Wine 11.23: <https://dl.winehq.org/wine/source/11.x/wine-11.23.tar.xz>
   sha256 `b3eeee8837383b3eefb65e5b95851a2568d1dc54702cb100207dd0082b1a227f`
2. Wine Staging 11.23 (all patch sets applied): <https://github.com/wine-staging/wine-staging/archive/refs/tags/v11.23.tar.gz>
   sha256 `f63aad71782cf882e50a027540049641324d789b13491b2f3191c418891d463f`
3. The patches in this folder, on top of 1 + 2: `0002` gives `win32u.so`, `0003` gives `ntdll.so`,
   `0004` and `0005` give `winemac.so`.
4. The build recipe in `BUILD.md`. Toolchain: Apple clang 21.0.0, macOS SDK 27.2,
   `MACOSX_DEPLOYMENT_TARGET=10.15`.

Copies of 1 and 2 are attached to this repository's GitHub releases.

Shipped files (sha256):

| File | sha256 |
| --- | --- |
| `win32u.so` | `3fa1cec49b7bd43e6a6949f67234386f72bd23dc477c422e7173a77cc8e03aa9` |
| `ntdll.so` | `a530750f1727703fb73ed333a75cd5c604f3ad6273b82589cefdd0567bbbb93e` |
| `winemac.so` | `61c9cb3bed88c7253dca2e7d8d46c6a1c429ece68a1fea42c2707b4f69d2dd9e` |

They replace the unmodified Gcenx Wine Staging 11.23 files whose hashes are in `apply.sh`.
`wow64cpu.dll` is not distributed: `patch_wow64cpu.py` changes the user's own copy.
