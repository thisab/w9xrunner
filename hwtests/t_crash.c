/* T_CRASH.EXE: faults and the inherited error mode (M2 test 10).
 *   T_CRASH null      writes through a NULL pointer (expect 0xC0000005)
 *   T_CRASH div       integer division by zero (expect 0xC0000094)
 *   T_CRASH errmode   prints the error mode inherited from the runner; exit 0 */
#include <stdio.h>
#include <string.h>
#include <windows.h>

int main(int argc, char **argv)
{
    volatile int zero = 0;
    volatile int *p = NULL;
    UINT mode;
    if (argc == 2 && strcmp(argv[1], "null") == 0) {
        printf("writing through NULL\n");
        fflush(stdout);
        *p = 1;
        return 0;
    }
    if (argc == 2 && strcmp(argv[1], "div") == 0) {
        printf("dividing by zero\n");
        fflush(stdout);
        return 1 / zero;
    }
    if (argc == 2 && strcmp(argv[1], "errmode") == 0) {
        mode = SetErrorMode(0);       /* 9x has no GetErrorMode */
        SetErrorMode(mode);
        printf("inherited error mode: 0x%04X (FAILCRITICALERRORS=%d NOGPFAULTERRORBOX=%d)\n",
               mode, (mode & SEM_FAILCRITICALERRORS) != 0, (mode & SEM_NOGPFAULTERRORBOX) != 0);
        return 0;
    }
    fprintf(stderr, "usage: T_CRASH null | div | errmode\n");
    return 2;
}
