/* T_ARGS.EXE: prints the raw command line and the argv the OpenWatcom
 * runtime parsed from it (ROADMAP M2 tests 5 and 6). Exit 0. */
#include <stdio.h>
#include <string.h>
#include <windows.h>

int main(int argc, char **argv)
{
    const char *cl = GetCommandLineA();
    int i;
    printf("cmdline=[%s]\n", cl);
    printf("cmdline_len=%u\n", (unsigned)strlen(cl));
    printf("argc=%d\n", argc);
    for (i = 1; i < argc; i++)
        printf("argv[%d]=[%s] len=%u\n", i, argv[i], (unsigned)strlen(argv[i]));
    return 0;
}
