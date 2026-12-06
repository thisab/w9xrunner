/* W9xRunner - timing, PE check and process creation (Win32). Integer
 * arithmetic only; 64-bit values use OpenWatcom's unsigned __int64. */
#include <string.h>
#include "win.h"

typedef unsigned __int64 u64;

int tm_qpc;
unsigned long tm_hz = 1000;

void tm_init(void)
{
    LARGE_INTEGER f;
    if (QueryPerformanceFrequency(&f) && f.QuadPart > 0 && (u64)f.QuadPart <= 0xFFFFFFFFUL) {
        tm_qpc = 1;
        tm_hz = (unsigned long)f.QuadPart;
    }
}

void tm_now(LARGE_INTEGER *t)
{
    if (tm_qpc && QueryPerformanceCounter(t))
        return;
    t->QuadPart = (LONGLONG)GetTickCount();
}

static u64 diff(const LARGE_INTEGER *a, const LARGE_INTEGER *b)
{
    if (!tm_qpc)   /* GetTickCount: modulo 2^32 */
        return (u64)(((unsigned long)b->QuadPart - (unsigned long)a->QuadPart) & 0xFFFFFFFFUL);
    return (u64)b->QuadPart - (u64)a->QuadPart;
}

unsigned long tm_ms(const LARGE_INTEGER *a, const LARGE_INTEGER *b)
{
    u64 d = diff(a, b), ms;
    ms = (d / tm_hz) * 1000 + ((d % tm_hz) * 1000) / tm_hz;
    return ms >= 0xFFFFFFFFUL ? 0xFFFFFFFEUL : (unsigned long)ms;
}

void tm_ticks(const LARGE_INTEGER *a, const LARGE_INTEGER *b, char *out)
{
    char tmp[24];
    u64 d = diff(a, b);
    int n = 0, i;
    do {
        tmp[n++] = (char)('0' + (int)(d % 10));
        d /= 10;
    } while (d != 0);
    for (i = 0; i < n; i++)
        out[i] = tmp[n - 1 - i];
    out[n] = '\0';
}

int pe_check(const char *path)
{
    unsigned char h[64], sig[4];
    unsigned long off;
    DWORD got, size;
    int ok = 0;
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE)
        return 0;
    size = GetFileSize(f, NULL);
    if (ReadFile(f, h, sizeof h, &got, NULL) && got == sizeof h && h[0] == 'M' && h[1] == 'Z') {
        off = (unsigned long)h[0x3C] | ((unsigned long)h[0x3D] << 8) |
              ((unsigned long)h[0x3E] << 16) | ((unsigned long)h[0x3F] << 24);
        if (off >= 64 && size != 0xFFFFFFFFUL && off <= size - 4 &&
            SetFilePointer(f, (LONG)off, NULL, FILE_BEGIN) == off &&
            ReadFile(f, sig, 4, &got, NULL) && got == 4 &&
            sig[0] == 'P' && sig[1] == 'E' && sig[2] == 0 && sig[3] == 0)
            ok = 1;
    }
    CloseHandle(f);
    return ok;
}

static HANDLE open_std(const char *p, int write)
{
    SECURITY_ATTRIBUTES sa;
    sa.nLength = sizeof sa;
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;
    if (write)
        return CreateFileA(p, GENERIC_WRITE, FILE_SHARE_READ, &sa, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    return CreateFileA(p, GENERIC_READ, FILE_SHARE_READ, &sa, OPEN_EXISTING,
                       FILE_ATTRIBUTE_NORMAL, NULL);
}

HANDLE proc_start(const char *app, char *cmdline, const char *cwd, const char *in,
                  const char *out, const char *errf, DWORD *err)
{
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    HANDLE h[3];
    BOOL ok = FALSE;
    int i;

    h[0] = open_std(in, 0);
    h[1] = open_std(out, 1);
    h[2] = open_std(errf, 1);
    *err = 0;
    if (h[0] != INVALID_HANDLE_VALUE && h[1] != INVALID_HANDLE_VALUE &&
        h[2] != INVALID_HANDLE_VALUE) {
        memset(&si, 0, sizeof si);
        si.cb = sizeof si;
        si.dwFlags = STARTF_USESTDHANDLES;
        si.hStdInput = h[0];
        si.hStdOutput = h[1];
        si.hStdError = h[2];
        ok = CreateProcessA(app, cmdline, NULL, NULL, TRUE, 0, NULL, cwd, &si, &pi);
    }
    if (!ok)
        *err = GetLastError();
    for (i = 0; i < 3; i++)
        if (h[i] != INVALID_HANDLE_VALUE)
            CloseHandle(h[i]);
    if (!ok)
        return NULL;
    CloseHandle(pi.hThread);
    return pi.hProcess;
}
