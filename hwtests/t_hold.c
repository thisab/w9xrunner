/* T_HOLD.EXE: an unreadable collected file followed by many readable ones,
 * for the Win32-only publication fixes (M1 review; VALIDATION.md H-PUB).
 *   T_HOLD N KB HOLD_S [WAIT_S]
 *                        starts a detached copy of itself that creates
 *                        A_LOCK.LOG with no sharing and keeps it open for
 *                        HOLD_S seconds, then writes N files BIGnnn.LOG of
 *                        KB kilobytes each, then sleeps WAIT_S seconds
 *                        (default 0); exit 0
 *   T_HOLD child HOLD_S  (internal) the lock holder */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

static int child(unsigned long hold_s)
{
    DWORD w;
    HANDLE h = CreateFileA("A_LOCK.LOG", GENERIC_WRITE, 0, NULL, CREATE_ALWAYS,
                           FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return 1;
    WriteFile(h, "locked\r\n", 8, &w, NULL);
    Sleep(hold_s * 1000UL);
    CloseHandle(h);
    return 0;
}

int main(int argc, char **argv)
{
    char self[MAX_PATH], cmd[MAX_PATH + 32], name[16];
    static char block[1024];
    STARTUPINFOA si;
    PROCESS_INFORMATION pi;
    unsigned long n, kb, i, k, tries;
    HANDLE h;
    FILE *f;

    if (argc == 3 && strcmp(argv[1], "child") == 0)
        return child(strtoul(argv[2], NULL, 10));
    if (argc != 4 && argc != 5) {
        fprintf(stderr, "usage: T_HOLD N KB HOLD_S [WAIT_S]\n");
        return 2;
    }
    n = strtoul(argv[1], NULL, 10);
    kb = strtoul(argv[2], NULL, 10);
    if (GetModuleFileNameA(NULL, self, sizeof self) == 0 || strlen(self) + 24 > sizeof cmd)
        return 1;
    sprintf(cmd, "\"%s\" child %lu", self, strtoul(argv[3], NULL, 10));
    memset(&si, 0, sizeof si);
    si.cb = sizeof si;
    if (!CreateProcessA(NULL, cmd, NULL, NULL, FALSE, DETACHED_PROCESS, NULL, NULL, &si, &pi)) {
        fprintf(stderr, "CreateProcessA failed: %lu\n", (unsigned long)GetLastError());
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    for (tries = 0; tries < 100; tries++) {          /* wait until the lock is held */
        h = CreateFileA("A_LOCK.LOG", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                        OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (h == INVALID_HANDLE_VALUE && GetLastError() == ERROR_SHARING_VIOLATION)
            break;
        if (h != INVALID_HANDLE_VALUE)
            CloseHandle(h);
        Sleep(100);
    }
    printf("lock %s\n", tries < 100 ? "held" : "NOT held");
    for (i = 0; i < sizeof block; i++)
        block[i] = (char)('A' + i % 26);
    for (i = 1; i <= n; i++) {
        sprintf(name, "BIG%03lu.LOG", i);
        f = fopen(name, "wb");
        if (f == NULL)
            return 1;
        for (k = 0; k < kb; k++) {
            block[0] = (char)('0' + i % 10);       /* make each file different */
            fwrite(block, 1, sizeof block, f);
        }
        fclose(f);
    }
    printf("wrote %lu files of %lu KB\n", n, kb);
    fflush(stdout);
    if (argc == 5)
        Sleep(strtoul(argv[4], NULL, 10) * 1000UL);
    return 0;
}
