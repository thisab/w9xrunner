/* T_MOVE.EXE SRC DST: one MoveFileA call, for manual diagnosis on the test
 * machine. Prints the attributes of both paths before and after, the result,
 * and GetLastError() captured immediately after the call. Exit 0 if the
 * call succeeded, 1 if it failed, 2 for a usage error. */
#include <stdio.h>
#include <windows.h>

static void show(const char *when, const char *label, const char *p)
{
    DWORD a = GetFileAttributesA(p);
    if (a == 0xFFFFFFFFUL)
        printf("%s %s [%s]: absent (error %lu)\n", when, label, p, (unsigned long)GetLastError());
    else
        printf("%s %s [%s]: attributes 0x%08lX%s\n", when, label, p, (unsigned long)a,
               (a & FILE_ATTRIBUTE_DIRECTORY) ? " (directory)" : "");
}

int main(int argc, char **argv)
{
    BOOL ok;
    DWORD err;
    if (argc != 3) {
        fprintf(stderr, "usage: T_MOVE SRC DST\n");
        return 2;
    }
    show("before", "source", argv[1]);
    show("before", "destination", argv[2]);
    SetLastError(0);
    ok = MoveFileA(argv[1], argv[2]);
    err = GetLastError();
    printf("MoveFileA: %s, GetLastError=%lu\n", ok ? "succeeded" : "FAILED", (unsigned long)err);
    show("after", "source", argv[1]);
    show("after", "destination", argv[2]);
    return ok ? 0 : 1;
}
