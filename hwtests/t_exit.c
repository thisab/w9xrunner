/* T_EXIT.EXE CODE: exits with CODE (decimal or 0x hex, full 32 bits) via
 * ExitProcess (M2 test 4). */
#include <stdio.h>
#include <stdlib.h>
#include <windows.h>

int main(int argc, char **argv)
{
    unsigned long code;
    if (argc != 2) {
        fprintf(stderr, "usage: T_EXIT CODE\n");
        return 2;
    }
    code = strtoul(argv[1], NULL, 0);
    printf("exiting with %lu\n", code);
    fflush(stdout);
    ExitProcess((UINT)code);
    return 0;
}
