/* T_SPIN.EXE: long-running jobs (M2 tests 8, 9, 11 and 12).
 *   T_SPIN busy        endless busy loop
 *   T_SPIN block       blocks forever in Sleep(INFINITE)
 *   T_SPIN sleep S     sleeps S seconds, prints "done", exit 0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

int main(int argc, char **argv)
{
    volatile unsigned long n = 0;
    if (argc == 2 && strcmp(argv[1], "busy") == 0) {
        printf("busy\n");
        fflush(stdout);
        for (;;)
            n++;
    }
    if (argc == 2 && strcmp(argv[1], "block") == 0) {
        printf("block\n");
        fflush(stdout);
        Sleep(INFINITE);
    }
    if (argc == 3 && strcmp(argv[1], "sleep") == 0) {
        Sleep(strtoul(argv[2], NULL, 10) * 1000UL);
        printf("done\n");
        return 0;
    }
    fprintf(stderr, "usage: T_SPIN busy | block | sleep S\n");
    return 2;
}
