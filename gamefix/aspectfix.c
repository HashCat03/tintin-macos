/* aspectfix.exe: fits The Adventures of Tintin to screens that are not 16:9 (e.g. 3024x1964 MacBook Pro
 * screens, 1.54:1) without black bars and without zooming in.
 *
 * 1. Ratio: the LyN engine keeps its aspect ratios in a table; the renderer's ratio index is set to 3
 *    (16:9) at startup and the 3D view is letterboxed to it. The float behind index 3 (16/9 at 0x8d4a68
 *    in .rdata, read only by the table function at 0x402e80) is replaced with the ratio of the game's
 *    back buffer, so the view fills the screen. Cinematic ratios (2.4) set by scripts stay as they are.
 * 2. Field of view (Vert+): the engine keeps the vertical field of view, so on a screen narrower than
 *    16:9 the picture would only be a cropped, zoomed-in 16:9 picture. Everything that turns the camera's
 *    field of view into screen space is scaled by S = ratio * 9/16 while the viewport is narrower than
 *    16:9 (main camera mode with [device+0x8e8] set), so the picture keeps the width of the 16:9 design
 *    and shows more at the top and bottom. S lives in int3 padding at 0x408e08; 1.0 = as before.
 *    - projection builder 0x408a10: its mode-A branch 0x408c18..0x408c4b is replaced in place
 *    - water: K3D_Ocean (0x88dd40) builds its own projector frustum; its epilogue jumps to code that
 *      scales that matrix, so the water grid still reaches the screen edges
 *    - screen <-> world: K3D_BasicCamera Project 0x41b4c0 / Unproject 0x41b7d0 (script on-screen tests,
 *      markers) divide tan(fov/2) by S through a small helper
 *    The two helpers go into memory allocated in the game process.
 *
 * The executable is wrapped by Solidshield and not touched on disk. This tool watches for TINTIN.exe
 * processes (the game restarts itself once, so every new process gets its own thread), waits until the
 * protection has unpacked the code, checks every original byte (game version), installs the code before
 * the renderer first runs (later, the CPU emulation may already have translated the old code), and then
 * keeps both values equal to the back buffer's ratio, twice a second.
 *   aspectfix.exe          started by Tintin.app before the game; ends 2 minutes after the last game
 * It does not touch the copy protection, the activation or any licence check, only rendering values.
 * Build: gamefix/build.sh */
#include <windows.h>
#include <tlhelp32.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define RATIO_VA   0x8d4a68   /* float 16/9, index 3 of the ratio table */
#define LOADER_VA  0x402ea6   /* fld dword ptr [0x8d4a68] in the table function */
#define DEVICE_VA  0x9ee670   /* renderer device pointer; set once the engine starts */
#define SCALE_VA   0x408e08   /* 4 bytes of int3 padding after the projection builder */
#define OCEAN_OFF  0x00       /* helper offsets in the allocated block */
#define FOCAL_OFF  0x50       /* ocean helper is 67 bytes */

static const BYTE loader[] = { 0xd9, 0x05, 0x68, 0x4a, 0x8d, 0x00 };   /* fld [0x8d4a68] */
static const BYTE padding[] = { 0xcc, 0xcc, 0xcc, 0xcc };

/* ebx = w, [ebp-4] = h (ints); m11 at [ebp-0x58], m22 at [ebp-0x44]. Same exit as the original:
 * [ebp-4] = (float)h, [ebp+0x10] = (float)w, m11 *= h/w, FPU stack empty; plus both *= S if 9w < 16h. */
static const BYTE branch_orig[52] = {
    0x8b, 0x45, 0xfc, 0xdb, 0x45, 0xfc, 0x85, 0xc0, 0x7d, 0x06, 0xd8, 0x05, 0x84, 0x4a, 0x8d, 0x00,
    0x89, 0x5d, 0x10, 0xd9, 0x5d, 0xfc, 0xdb, 0x45, 0x10, 0x85, 0xdb, 0x7d, 0x06, 0xd8, 0x05, 0x84,
    0x4a, 0x8d, 0x00, 0xd9, 0x5d, 0x10, 0xd9, 0x45, 0xfc, 0xd8, 0x75, 0x10, 0xd8, 0x4d, 0xa8, 0xd9,
    0x5d, 0xa8, 0xeb, 0x32,
};
static const BYTE branch_new[52] = {
    0x6b, 0x45, 0xfc, 0x10,               /* imul eax, [ebp-4], 16       */
    0x8d, 0x14, 0xdb,                     /* lea  edx, [ebx+ebx*8]       */
    0xdb, 0x45, 0xfc,                     /* fild dword [ebp-4]          */
    0xd9, 0x55, 0xfc,                     /* fst  dword [ebp-4]          */
    0x89, 0x5d, 0x10,                     /* mov  [ebp+0x10], ebx        */
    0xdb, 0x45, 0x10,                     /* fild dword [ebp+0x10]       */
    0xd9, 0x55, 0x10,                     /* fst  dword [ebp+0x10]       */
    0xde, 0xf9,                           /* fdivp st(1)       ; h/w     */
    0xd8, 0x4d, 0xa8,                     /* fmul dword [ebp-0x58]       */
    0xd9, 0x45, 0xbc,                     /* fld  dword [ebp-0x44]       */
    0x39, 0xc2,                           /* cmp  edx, eax     ; 9w : 16h */
    0x73, 0x0a,                           /* jae  +10                    */
    0xd9, 0x05, 0x08, 0x8e, 0x40, 0x00,   /* fld  dword [0x408e08]       */
    0xdc, 0xca,                           /* fmul st(2), st(0)           */
    0xde, 0xc9,                           /* fmulp st(1)                 */
    0xd9, 0x5d, 0xbc,                     /* fstp dword [ebp-0x44]       */
    0xd9, 0x5d, 0xa8,                     /* fstp dword [ebp-0x58]       */
    0xeb, 0x32,                           /* jmp  0x408c7e               */
};

/* Ocean epilogue replacement, entered by a jmp from 0x88dfa4 right after its
 * D3DXMatrixPerspectiveFovLH call (eax = the matrix): m11, m22 *= S under the builder's condition. */
static const BYTE ocean_helper[67] = {
    0x83, 0xc4, 0x14,                     /* add  esp, 0x14              */
    0x8b, 0x0d, 0x70, 0xe6, 0x9e, 0x00,   /* mov  ecx, [0x9ee670]        */
    0x83, 0xb9, 0xe8, 0x08, 0x00, 0x00, 0x00, /* cmp dword [ecx+0x8e8], 0 */
    0x74, 0x2a,                           /* je   end                    */
    0x8b, 0x91, 0x40, 0x06, 0x00, 0x00,   /* mov  edx, [ecx+0x640]       */
    0x8d, 0x14, 0xd2,                     /* lea  edx, [edx+edx*8]       */
    0x8b, 0x89, 0x44, 0x06, 0x00, 0x00,   /* mov  ecx, [ecx+0x644]       */
    0xc1, 0xe1, 0x04,                     /* shl  ecx, 4                 */
    0x3b, 0xd1,                           /* cmp  edx, ecx               */
    0x73, 0x14,                           /* jae  end                    */
    0xd9, 0x05, 0x08, 0x8e, 0x40, 0x00,   /* fld  dword [0x408e08]       */
    0xd9, 0x00,                           /* fld  dword [eax]            */
    0xd8, 0xc9,                           /* fmul st(0), st(1)           */
    0xd9, 0x18,                           /* fstp dword [eax]            */
    0xd9, 0x40, 0x14,                     /* fld  dword [eax+0x14]       */
    0xde, 0xc9,                           /* fmulp st(1)                 */
    0xd9, 0x58, 0x14,                     /* fstp dword [eax+0x14]       */
    0x5f, 0x5e, 0x5b, 0x8b, 0xe5, 0x5d, 0xc3, /* end: original epilogue  */
};

/* st0 = tan(fov/2): rounded to float like the replaced fstp/fld, then / S under the builder's
 * condition; keeps eax/edx. Bit-identical to the original whenever S is not applied. */
static const BYTE focal_helper[59] = {
    0x83, 0xec, 0x04,                     /* sub  esp, 4                 */
    0xd9, 0x1c, 0x24,                     /* fstp dword [esp]            */
    0xd9, 0x04, 0x24,                     /* fld  dword [esp]            */
    0x83, 0xc4, 0x04,                     /* add  esp, 4                 */
    0x50,                                 /* push eax                    */
    0xa1, 0x70, 0xe6, 0x9e, 0x00,         /* mov  eax, [0x9ee670]        */
    0x83, 0xb8, 0xe8, 0x08, 0x00, 0x00, 0x00, /* cmp dword [eax+0x8e8], 0 */
    0x74, 0x1e,                           /* je   end                    */
    0x52,                                 /* push edx                    */
    0x8b, 0x90, 0x40, 0x06, 0x00, 0x00,   /* mov  edx, [eax+0x640]       */
    0x8d, 0x14, 0xd2,                     /* lea  edx, [edx+edx*8]       */
    0x8b, 0x80, 0x44, 0x06, 0x00, 0x00,   /* mov  eax, [eax+0x644]       */
    0xc1, 0xe0, 0x04,                     /* shl  eax, 4                 */
    0x3b, 0xd0,                           /* cmp  edx, eax               */
    0x5a,                                 /* pop  edx                    */
    0x73, 0x06,                           /* jae  end                    */
    0xd8, 0x35, 0x08, 0x8e, 0x40, 0x00,   /* fdiv dword [0x408e08]       */
    0x58, 0xc3,                           /* end: pop eax; ret           */
};

/* sites in TINTIN.exe; target != 0: the new bytes start with a rel32 jmp/call to helper + target */
struct site { DWORD va; BYTE len; BYTE orig[8]; BYTE op; DWORD target; const BYTE *code; };
static const struct site sites[] = {
    { 0x88dfa4, 5, { 0x83, 0xc4, 0x14, 0x5f, 0x5e }, 0xe9, OCEAN_OFF },                 /* jmp ocean   */
    { 0x41b6f9, 6, { 0xd9, 0x5d, 0x18, 0xd9, 0x45, 0x18 }, 0xe8, FOCAL_OFF },           /* Project     */
    { 0x41b9df, 6, { 0xd9, 0x5d, 0x10, 0xd9, 0x45, 0x10 }, 0xe8, FOCAL_OFF },           /* Unproject   */
    { 0x408c18, sizeof(branch_new), { 0 }, 0, 0, branch_new },                         /* builder     */
};

static volatile LONG active;   /* threads handling a game process */

static void say(DWORD pid, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static void say(DWORD pid, const char *fmt, ...)
{
    char line[256];
    int n = snprintf(line, sizeof(line), "aspectfix: pid %lu: ", pid);
    va_list args;
    va_start(args, fmt);
    vsnprintf(line + n, sizeof(line) - n, fmt, args);
    va_end(args);
    puts(line);   /* one call: lines of two game threads cannot interleave */
    fflush(stdout);
}

static BOOL readm(HANDLE p, DWORD va, void *buf, SIZE_T size)
{
    SIZE_T n;
    return ReadProcessMemory(p, (void *)(ULONG_PTR)va, buf, size, &n) && n == size;
}

static BOOL writem(HANDLE p, DWORD va, const void *buf, SIZE_T size, BOOL code)
{
    DWORD old, err;
    SIZE_T n;
    BOOL ok;
    if (!VirtualProtectEx(p, (void *)(ULONG_PTR)va, size, code ? PAGE_EXECUTE_READWRITE : PAGE_READWRITE, &old))
        return FALSE;
    ok = WriteProcessMemory(p, (void *)(ULONG_PTR)va, buf, size, &n) && n == size;
    err = GetLastError();
    VirtualProtectEx(p, (void *)(ULONG_PTR)va, size, old, &old);
    if (code) FlushInstructionCache(p, (void *)(ULONG_PTR)va, size);
    SetLastError(err);
    return ok;
}

/* installs the field-of-view code if the renderer has not started yet; all or nothing.
 * 1 = installed, 0 = given up for good, -1 = bytes differ (the protection may still be unpacking: retry) */
static int patch_fov(HANDLE p, DWORD pid, BOOL last_try)
{
    const float one = 1.0f;
    BYTE buf[64], code[64];
    DWORD device, helpers, rel;
    unsigned int i;
    void *block;

    if (!readm(p, DEVICE_VA, &device, sizeof(device)) || device)
    { say(pid, "renderer already running, field of view left as it is"); return 0; }
    for (i = 0; i < ARRAYSIZE(sites); i++)
        if (!readm(p, sites[i].va, buf, sites[i].len) ||
            memcmp(buf, sites[i].code ? branch_orig : sites[i].orig, sites[i].len))
        {
            if (last_try) say(pid, "code at %#lx differs, field of view left as it is", sites[i].va);
            return -1;
        }
    if (!readm(p, SCALE_VA, buf, sizeof(padding)) || memcmp(buf, padding, sizeof(padding)))
    {
        if (last_try) say(pid, "padding differs, field of view left as it is");
        return -1;
    }

    /* helpers first (never run before, so nothing stale), then S, then the sites */
    if (!(block = VirtualAllocEx(p, NULL, 0x1000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)))
    { say(pid, "VirtualAllocEx failed (%lu)", GetLastError()); return 0; }
    helpers = (DWORD)(ULONG_PTR)block;
    if (!writem(p, helpers + OCEAN_OFF, ocean_helper, sizeof(ocean_helper), TRUE) ||
        !writem(p, helpers + FOCAL_OFF, focal_helper, sizeof(focal_helper), TRUE) ||
        !writem(p, SCALE_VA, &one, sizeof(one), TRUE))
    { say(pid, "writing the helpers failed (%lu)", GetLastError()); return 0; }
    for (i = 0; i < ARRAYSIZE(sites); i++)
    {
        if (sites[i].code)
            memcpy(code, sites[i].code, sites[i].len);
        else
        {
            rel = helpers + sites[i].target - (sites[i].va + 5);
            code[0] = sites[i].op;
            memcpy(code + 1, &rel, 4);
            memset(code + 5, 0x90, sites[i].len - 5);   /* nop */
        }
        if (!writem(p, sites[i].va, code, sites[i].len, TRUE))
        {
            say(pid, "patch at %#lx failed (%lu), field of view left as it is", sites[i].va, GetLastError());
            return 0;   /* S stays 1.0: every patched site then computes (almost) exactly as before */
        }
    }
    say(pid, "field of view patch installed (helpers at %#lx)", helpers);
    return 1;
}

static DWORD WINAPI handle_game(void *arg)
{
    const DWORD pid = (DWORD)(ULONG_PTR)arg;
    const float wide = 16.0f / 9.0f;
    float ratio, scale, cur_ratio = 0, cur_scale = 1.0f;
    BYTE code[sizeof(loader)];
    DWORD device, ctx;
    BOOL fov = FALSE;
    int i, r, cur_w = 0, cur_h = 0, fails = 0, wh[2];
    HANDLE p = OpenProcess(PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE | SYNCHRONIZE, FALSE, pid);

    if (!p) { say(pid, "OpenProcess failed (%lu)", GetLastError()); goto done; }

    /* the code is encrypted until the protection has unpacked it: wait for the known instruction */
    for (i = 0; ; i++)
    {
        if (readm(p, LOADER_VA, code, sizeof(code)) && !memcmp(code, loader, sizeof(code))) break;
        if (WaitForSingleObject(p, i < 500 ? 20 : 250) != WAIT_TIMEOUT) goto done;   /* ended unpacked */
    }
    if (!readm(p, RATIO_VA, &cur_ratio, sizeof(cur_ratio)) || cur_ratio != wide)
    {
        say(pid, "unknown game version, nothing changed");
        goto done;
    }
    for (i = 0; i < 500; i++)   /* the other sites may be unpacked a moment after the first one: up to ~10 s */
    {
        if ((r = patch_fov(p, pid, i == 499)) >= 0) { fov = r > 0; break; }
        if (WaitForSingleObject(p, 20) != WAIT_TIMEOUT) goto done;
    }

    while (WaitForSingleObject(p, 500) == WAIT_TIMEOUT)
    {
        if (!readm(p, DEVICE_VA, &device, sizeof(device)) || !device ||
            !readm(p, device + 0x292c, &ctx, sizeof(ctx)) || !ctx ||
            !readm(p, ctx + 0x6c70, wh, sizeof(wh)) || wh[0] < 320 || wh[1] < 200 ||
            wh[0] > 16384 || wh[1] > 16384)
            continue;
        if (wh[0] == cur_w && wh[1] == cur_h) continue;   /* integers: no x87 excess-precision surprises */
        ratio = (float)wh[0] / (float)wh[1];
        scale = fov && wh[0] * 9 < wh[1] * 16 ? ratio * (9.0f / 16.0f) : 1.0f;   /* same test as the game code */
        if ((ratio != cur_ratio && !writem(p, RATIO_VA, &ratio, sizeof(ratio), FALSE)) ||
            (scale != cur_scale && !writem(p, SCALE_VA, &scale, sizeof(scale), TRUE)))
        {
            say(pid, "write failed (%lu)", GetLastError());
            if (++fails < 5) continue;   /* retried at the next tick */
            break;
        }
        cur_ratio = ratio;
        cur_scale = scale;
        cur_w = wh[0];
        cur_h = wh[1];
        fails = 0;
        say(pid, "back buffer %dx%d: ratio %.4f, field of view scale %.4f", wh[0], wh[1], ratio, scale);
    }
done:
    if (p) CloseHandle(p);
    InterlockedDecrement(&active);
    return 0;
}

int main(void)
{
    DWORD seen[64], n = 0, idle = 0, i;
    PROCESSENTRY32 pe = { sizeof(pe) };
    HANDLE snap, thread, ping;
    BOOL found;

    ping = CreateEventA(NULL, FALSE, FALSE, "Local\\TintinAspectFixPing");   /* auto-reset */
    CreateMutexA(NULL, FALSE, "Local\\TintinAspectFix");
    if (GetLastError() == ERROR_ALREADY_EXISTS)   /* one instance per session ... */
    {
        if (ping) SetEvent(ping);                 /* ... but a new launch restarts its 2 minutes */
        return 0;
    }

    for (; idle < 120000; Sleep(active ? 100 : 20))   /* until no game for about 2 minutes */
    {
        idle = active ? 0 : idle + 20;   /* counts only while no game is handled */
        if (ping && WaitForSingleObject(ping, 0) == WAIT_OBJECT_0) idle = 0;
        if ((snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)) == INVALID_HANDLE_VALUE) continue;
        found = FALSE;
        for (BOOL ok = Process32First(snap, &pe); ok; ok = Process32Next(snap, &pe))
        {
            if (lstrcmpiA(pe.szExeFile, "TINTIN.exe")) continue;
            idle = 0;
            found = TRUE;
            for (i = 0; i < n && i < 64 && seen[i] != pe.th32ProcessID; i++);
            if (i < n && i < 64) continue;
            seen[n++ % 64] = pe.th32ProcessID;
            InterlockedIncrement(&active);
            if ((thread = CreateThread(NULL, 0, handle_game, (void *)(ULONG_PTR)pe.th32ProcessID, 0, NULL)))
                CloseHandle(thread);
            else
                InterlockedDecrement(&active);
        }
        CloseHandle(snap);
        if (!found) n = 0;   /* no game process left: forget the ids, they may be handed out again */
    }
    return 0;
}
