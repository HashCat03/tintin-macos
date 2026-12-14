/* peek.exe: prints the renderer's aspect state of a running TINTIN.exe (read only). */
#include <windows.h>
#include <tlhelp32.h>
#include <stdio.h>
int main(void)
{
    PROCESSENTRY32 pe = { sizeof(pe) };
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0), proc;
    DWORD pid = 0, dev, f[12];
    float ratio;
    SIZE_T n;
    for (BOOL ok = Process32First(snap, &pe); ok; ok = Process32Next(snap, &pe))
        if (!lstrcmpiA(pe.szExeFile, "TINTIN.exe")) pid = pe.th32ProcessID;
    if (!pid || !(proc = OpenProcess(PROCESS_VM_READ, FALSE, pid))) { puts("no game"); return 1; }
    ReadProcessMemory(proc, (void *)0x8d4a68, &ratio, 4, &n);
    ReadProcessMemory(proc, (void *)0x9ee670, &dev, 4, &n);
    ReadProcessMemory(proc, (void *)(dev + 0x8e4), f, sizeof(f), &n);
    printf("ratio[3] %.4f index %ld | 8e8 %ld 8ec %ld 8f0 %ld 8f4 %ld 8f8 %ld 8fc %ld 900 %ld 904 %ld 908 %ld 90c %ld\n",
           ratio, f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f[8], f[9], f[10]);
    return 0;
}
