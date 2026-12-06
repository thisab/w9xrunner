/* T_PROBE.EXE: Win32 behaviour the runner depends on (VALIDATION.md H-API).
 * Touches only its own working directory. Exit 0.
 *
 * Starting at all proves that every implicit import of an OpenWatcom
 * program resolved, including KERNEL32!GetCommandLineW,
 * KERNEL32!GetModuleFileNameW and USER32!CharUpperA (D-025). The probe
 * then reports what those functions do on this system. */
#include <stdio.h>
#include <string.h>
#include <windows.h>

static void u64(const char *label, unsigned long hi, unsigned long lo)
{
    char d[24];
    int i = 23;
    unsigned __int64 v = ((unsigned __int64)hi << 32) | lo;
    d[i] = '\0';
    do {
        d[--i] = (char)('0' + (int)(v % 10));
        v /= 10;
    } while (v != 0);
    printf("%s=%s\n", label, d + i);
}

static void present(HMODULE m, const char *dll, const char *fn)
{
    printf("export %s!%s: %s\n", dll, fn, GetProcAddress(m, fn) ? "present" : "MISSING");
}

int main(void)
{
    HMODULE k32 = GetModuleHandleA("KERNEL32.DLL"), u32 = LoadLibraryA("USER32.DLL");
    DWORD v = GetVersion(), t0, t1, dmin = 0xFFFFFFFFUL, dmax = 0, n, err;
    LARGE_INTEGER f;
    LPWSTR w;
    WCHAR wbuf[MAX_PATH];
    char abuf[MAX_PATH], up[8];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    BOOL (WINAPI *movex)(LPCSTR, LPCSTR, DWORD);
    UINT mode;
    int i;

    printf("GetVersion=0x%08lX (major %lu, minor %lu, %s)\n", (unsigned long)v,
           (unsigned long)(v & 0xFF), (unsigned long)((v >> 8) & 0xFF),
           (v & 0x80000000UL) ? "Windows 9x family" : "Windows NT family");

    present(k32, "KERNEL32", "GetCommandLineW");
    present(k32, "KERNEL32", "GetModuleFileNameW");
    present(k32, "KERNEL32", "MultiByteToWideChar");
    present(k32, "KERNEL32", "MoveFileExA");
    if (u32 != NULL)
        present(u32, "USER32", "CharUpperA");
    else
        printf("LoadLibraryA(USER32.DLL) failed: %lu\n", (unsigned long)GetLastError());

    SetLastError(0);
    w = GetCommandLineW();
    err = GetLastError();
    printf("GetCommandLineW: %s, GetLastError=%lu\n", w ? "non-NULL" : "NULL", (unsigned long)err);
    if (w != NULL) {
        printf("GetCommandLineW text (low bytes): [");
        for (i = 0; i < 80 && w[i] != 0; i++)
            putchar(w[i] < 0x80 ? (int)w[i] : '?');
        printf("]\n");
    }
    SetLastError(0);
    n = GetModuleFileNameW(NULL, wbuf, MAX_PATH);
    printf("GetModuleFileNameW: returned %lu, GetLastError=%lu\n", (unsigned long)n,
           (unsigned long)GetLastError());
    n = GetModuleFileNameA(NULL, abuf, sizeof abuf);
    printf("GetModuleFileNameA: returned %lu, [%s]\n", (unsigned long)n, n ? abuf : "");

    strcpy(up, "abc");
    CharUpperA(up);
    printf("CharUpperA(\"abc\")=[%s]\n", up);

    if (QueryPerformanceFrequency(&f))
        u64("QueryPerformanceFrequency", (unsigned long)f.HighPart, f.LowPart);
    else
        printf("QueryPerformanceFrequency: not available\n");
    for (i = 0; i < 20; i++) {                  /* GetTickCount step size */
        t0 = GetTickCount();
        while ((t1 = GetTickCount()) == t0)
            ;
        if (t1 - t0 < dmin)
            dmin = t1 - t0;
        if (t1 - t0 > dmax)
            dmax = t1 - t0;
    }
    printf("GetTickCount step: min %lu ms, max %lu ms\n", (unsigned long)dmin, (unsigned long)dmax);

    mode = SetErrorMode(0);
    SetErrorMode(mode);
    printf("inherited error mode: 0x%04X\n", mode);

    n = 0;
    h = FindFirstFileA("*", &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do
            n++;
        while (FindNextFileA(h, &fd));
        err = GetLastError();
        FindClose(h);
        printf("local listing: %lu entries, end GetLastError=%lu (ERROR_NO_MORE_FILES=%lu)\n",
               (unsigned long)n, (unsigned long)err, (unsigned long)ERROR_NO_MORE_FILES);
    }

    movex = (BOOL (WINAPI *)(LPCSTR, LPCSTR, DWORD))GetProcAddress(k32, "MoveFileExA");
    h = CreateFileA("PROBE1.TMP", GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h != INVALID_HANDLE_VALUE)
        CloseHandle(h);
    if (movex != NULL) {
        SetLastError(0);
        i = movex("PROBE1.TMP", "PROBE2.TMP", MOVEFILE_REPLACE_EXISTING);
        printf("MoveFileExA: returned %d, GetLastError=%lu\n", i, (unsigned long)GetLastError());
    }
    DeleteFileA("PROBE1.TMP");
    DeleteFileA("PROBE2.TMP");
    return 0;
}
