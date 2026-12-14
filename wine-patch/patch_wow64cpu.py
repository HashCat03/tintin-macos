#!/usr/bin/env python3
# SPDX-License-Identifier: LGPL-2.1-or-later
"""Binary-patch Wine 11.23's x86_64 wow64cpu.dll against WineHQ bug 60494 (32-bit code under Rosetta 2).

Rosetta occasionally completes a far jump between the 32-bit and the 64-bit code selector without
switching the CPU mode. Wine's WoW64 thunks hit this in both directions:

  32 -> 64  syscall_32to64 / unix_call_32to64 run as 32-bit code and fault on their first RIP-relative
            load: "page fault on read access to 0x00002ec5" at wow64cpu+0x1135.
  64 -> 32  the fast return (ljmp *(%r14)) stays in 64-bit mode; the 32-bit caller's "ret" then pops 8
            bytes and jumps to two glued stack words ("Exception frame is not in stack limits").

Fix (same as 0001-wow64cpu-Recover-from-Rosetta-dropping-the-mode-switch.patch, applied to the binary).
All new code goes into the int3 padding at the end of .text:

  * entry stubs for both thunks whose bytes are valid in both modes: in 64-bit mode a dead movabs into
    r9 plus a jump to the original code; in 32-bit mode they reload the far pointer from the thunk
    (TEB32->WOW32Reserved) and retry the switch with lret. BTCpuProcessInit's two leas that store the
    thunk targets are pointed at them.
  * the fast return of both thunks jumps to one new routine that pushes the 32-bit return address
    onto the 32-bit stack and far-jumps to a polyglot trampoline: "ret" in 32-bit mode, and in 64-bit
    mode the same far jump again (r14 still points to the far pointer).

Usage: patch_wow64cpu.py path/to/wow64cpu.dll
Idempotent; upgrades a DLL with only the first (32->64) part applied; keeps the original as path.orig.
"""
import hashlib
import shutil
import struct
import sys

SYSCALL_32TO64, UNIX_CALL_32TO64 = 0x110C, 0x1210
LEA_SYSCALL, LEA_UNIX = 0x140E, 0x1430         # leaq <thunk target>(%rip),%rcx / %rdx in BTCpuProcessInit
FAST_RET_SYSCALL, FAST_RET_UNIX = 0x118D, 0x1276  # 34-byte fast return sequence ending in ljmp *(%r14)
CAVE_SYSCALL, CAVE_UNIX, CAVE_RET, CAVE_TRAMP = 0x1D90, 0x1DB0, 0x1DD0, 0x1E10
TEXT_VSIZES_KNOWN, TEXT_VSIZE_NEW = (0xD86, 0xDD0), 0xE20


def rel32(src_next: int, dst: int) -> bytes:
    return struct.pack("<i", dst - src_next)


def entry_stub(rva: int, target: int, thunk_off: int) -> bytes:
    """32->64 entry. 64-bit: jmp target. 32-bit: lret to the thunk's far pointer (fs:0xc0 + thunk_off)."""
    code = bytes([0x49, 0xB9, 0, 0, 0, 0, 0xEB, 0x04, 0x90, 0x90])  # 64: movabs $..,%r9 | 32: dec ecx; mov $0,ecx; jmp +4
    code += bytes([0xEB, 0x0E])                                      # 64: jmp +0x0e (to the e9 below)
    code += bytes([0x64, 0x8B, 0x0D, 0xC0, 0, 0, 0])                 # 32: movl %fs:0xc0,%ecx  (syscall thunk)
    code += bytes([0xFF, 0x71, thunk_off + 10])                      # 32: pushl cs (thunk+10)
    code += bytes([0xFF, 0x71, thunk_off + 6])                       # 32: pushl addr (thunk+6)
    code += bytes([0xCB])                                            # 32: lret
    code += b"\xE9" + rel32(rva + len(code) + 5, target)             # 64: jmp target
    assert len(code) == 0x1F
    return code


def fast_return() -> bytes:
    """64->32 fast return, replacing the original: return through the trampoline instead of to Eip."""
    c = bytes.fromhex("458bb5c4000000")       # movl 0xc4(%r13),%r14d     context->Esp
    c += bytes.fromhex("418b95b8000000")      # movl 0xb8(%r13),%edx      context->Eip
    c += bytes.fromhex("418956fc")            # movl %edx,-4(%r14)        push Eip on the 32-bit stack
    c += bytes.fromhex("4183ee04")            # subl $4,%r14d
    c += b"\x48\x8D\x15" + rel32(CAVE_RET + len(c) + 7, CAVE_TRAMP)  # leaq trampoline(%rip),%rdx
    c += bytes.fromhex("891424")              # movl %edx,(%rsp)          far pointer offset
    c += bytes.fromhex("418b95bc000000")      # movl 0xbc(%r13),%edx      context->SegCs
    c += bytes.fromhex("89542404")            # movl %edx,4(%rsp)
    c += bytes.fromhex("4987e6")              # xchgq %r14,%rsp
    c += bytes.fromhex("41ff2e")              # ljmp *(%r14)
    return c


def trampoline() -> bytes:
    """32-bit: dec ecx; mov $0,ecx; jmp +5; ret.   64-bit: movabs $..,%r9; ljmp *(%r14) (retry)."""
    return bytes([0x49, 0xB9, 0, 0, 0, 0, 0xEB, 0x05, 0x90, 0x90, 0x41, 0xFF, 0x2E, 0xC3])


ORIG_FAST_RET = bytes.fromhex("418b95b8000000891424418b95bc0000008954240445" "8bb5c40000004987e641ff2e")


def patches():
    """(rva, original bytes, patched bytes)"""
    out = [
        (LEA_SYSCALL, b"\x48\x8D\x0D" + rel32(LEA_SYSCALL + 7, SYSCALL_32TO64),
         b"\x48\x8D\x0D" + rel32(LEA_SYSCALL + 7, CAVE_SYSCALL)),
        (LEA_UNIX, b"\x48\x8D\x15" + rel32(LEA_UNIX + 7, UNIX_CALL_32TO64),
         b"\x48\x8D\x15" + rel32(LEA_UNIX + 7, CAVE_UNIX)),
    ]
    for rva, code in ((CAVE_SYSCALL, entry_stub(CAVE_SYSCALL, SYSCALL_32TO64, 0)),
                      (CAVE_UNIX, entry_stub(CAVE_UNIX, UNIX_CALL_32TO64, 12)),
                      (CAVE_RET, fast_return()), (CAVE_TRAMP, trampoline())):
        out.append((rva, b"\xCC" * len(code), code))
    for rva in (FAST_RET_SYSCALL, FAST_RET_UNIX):
        jmp = b"\xE9" + rel32(rva + 5, CAVE_RET)
        out.append((rva, ORIG_FAST_RET, jmp + b"\xCC" * (len(ORIG_FAST_RET) - 5)))
    return out


def main(path: str) -> None:
    data = bytearray(open(path, "rb").read())
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    text_hdr = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
    name, vsize, va, rsize, rptr = struct.unpack_from("<8sIIII", data, text_hdr)
    if name.rstrip(b"\0") != b".text" or va != 0x1000 or rptr != 0x1000 or rsize < 0xE20:
        sys.exit("unexpected .text layout: not the Wine 11.23 x86_64 wow64cpu.dll this patch was made for")
    assert len(ORIG_FAST_RET) == 34
    assert data[SYSCALL_32TO64: SYSCALL_32TO64 + 3] == b"\x49\x87\xE6", "not Wine 11.23"

    todo = []
    for rva, orig, new in patches():
        cur = bytes(data[rva: rva + len(orig)])  # file offset == RVA for this layout
        if cur == new:
            continue
        if cur != orig:
            sys.exit(f"bytes at RVA {rva:#x} are neither original nor patched: refusing to patch")
        todo.append((rva, new))
    if not todo and vsize == TEXT_VSIZE_NEW:
        print("already patched:", path)
        return
    if vsize not in TEXT_VSIZES_KNOWN + (TEXT_VSIZE_NEW,):
        sys.exit(f"unexpected .text size {vsize:#x}: refusing to patch")

    try:
        open(path + ".orig", "rb").close()
    except FileNotFoundError:
        shutil.copy2(path, path + ".orig")
    for rva, new in todo:
        data[rva: rva + len(new)] = new
    struct.pack_into("<I", data, text_hdr + 8, TEXT_VSIZE_NEW)
    open(path, "wb").write(data)
    print("patched:", path, hashlib.sha256(data).hexdigest()[:16])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
