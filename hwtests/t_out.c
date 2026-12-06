/* T_OUT.EXE: standard output, standard error and files to collect
 * (M2 tests 2, 3 and 7).
 *   T_OUT basic [N]     N lines to stdout and stderr, then the files below; exit 3
 *   T_OUT list          lists the working directory into stdout and into
 *                       Returned_Long_Name.Output.log; exit 0
 *   T_OUT flood KB      KB kilobytes to stdout; exit 0 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

static int put(const char *name, const char *data, unsigned long len)
{
    FILE *f = fopen(name, "wb");
    if (f == NULL || fwrite(data, 1, len, f) != len) {
        fprintf(stderr, "cannot write %s\n", name);
        return 1;
    }
    return fclose(f) != 0;
}

static int basic(int n)
{
    char bin[256];
    int i, c, in = 0, bad = 0;
    for (i = 1; i <= n; i++) {
        printf("out line %d\n", i);
        fprintf(stderr, "err line %d\n", i);
    }
    while ((c = getchar()) != EOF)
        in++;
    printf("stdin bytes: %d\n", in);
    for (i = 0; i < 256; i++)
        bin[i] = (char)i;
    bad |= put("OUT1.LOG", "one\r\n", 5);
    bad |= put("Mixed_Case.Name.log", "mixed\r\n", 7);
    bad |= put("data.bin", bin, 256);
    bad |= put("skip.txt", "not collected\r\n", 15);
    bad |= put("bad name.log", "invalid name\r\n", 14);
    return bad ? 1 : 3;
}

static int list(void)
{
    WIN32_FIND_DATAA fd;
    HANDLE h = FindFirstFileA("*", &fd);
    FILE *f = fopen("Returned_Long_Name.Output.log", "wb");
    if (h == INVALID_HANDLE_VALUE || f == NULL)
        return 1;
    do {
        if (fd.cFileName[0] == '.')
            continue;
        printf("%s %lu\n", fd.cFileName, (unsigned long)fd.nFileSizeLow);
        fprintf(f, "%s %lu\r\n", fd.cFileName, (unsigned long)fd.nFileSizeLow);
    } while (FindNextFileA(h, &fd));
    printf("end of listing, GetLastError=%lu\n", (unsigned long)GetLastError());
    FindClose(h);
    return fclose(f) != 0;
}

static int flood(unsigned long kb)
{
    static char line[1024];
    unsigned long i;
    memset(line, 'x', sizeof line);
    line[sizeof line - 2] = '\r';
    line[sizeof line - 1] = '\n';
    for (i = 0; i < kb; i++)
        if (fwrite(line, 1, sizeof line, stdout) != sizeof line)
            return 1;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "basic") == 0)
        return basic(argc > 2 ? atoi(argv[2]) : 3);
    if (argc == 2 && strcmp(argv[1], "list") == 0)
        return list();
    if (argc == 3 && strcmp(argv[1], "flood") == 0)
        return flood(strtoul(argv[2], NULL, 10));
    fprintf(stderr, "usage: T_OUT basic [N] | list | flood KB\n");
    return 2;
}
