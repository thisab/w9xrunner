/*
 * Host tests for the portable runner core (ini.c, names.c, crc32.c, job.c).
 *
 *   test_core VECTOR_DIR            run all tests
 *   test_core --emit OUT_DIR        write sample runner.ini and result.ini
 *                                   (checked by the Python tests)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../w9x.h"

static int failures, checks;
static w9x_ini ini;
static w9x_job job;
static w9x_result res;
static char line[200000];
static char field[16][70000];
static unsigned long flen[16];

static void check(int cond, const char *what, const char *file, int ln)
{
    checks++;
    if (!cond) {
        failures++;
        fprintf(stderr, "FAIL %s (%s:%d)\n", what, file, ln);
    }
}
#define CHECK(c) check((c), #c, __FILE__, __LINE__)

static int hexval(int c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* Splits line into decoded fields; returns the count. */
static int split(char *s)
{
    int n = 0;
    char *tok = strtok(s, " \n");
    while (tok != NULL && n < 16) {
        unsigned long k = 0;
        char *p = tok;
        if (strcmp(tok, "\\-") != 0) {
            while (*p) {
                if (p[0] == '\\' && p[1] == 'x' && hexval(p[2]) >= 0 && hexval(p[3]) >= 0) {
                    field[n][k++] = (char)(hexval(p[2]) * 16 + hexval(p[3]));
                    p += 4;
                } else {
                    field[n][k++] = *p++;
                }
            }
        }
        field[n][k] = '\0';
        flen[n] = k;
        n++;
        tok = strtok(NULL, " \n");
    }
    return n;
}

static FILE *open_vec(const char *dir, const char *name)
{
    char path[1024];
    FILE *f;
    sprintf(path, "%s/%s", dir, name);
    f = fopen(path, "rb");
    if (f == NULL) {
        fprintf(stderr, "cannot open %s\n", path);
        exit(2);
    }
    return f;
}

static void vec_names(const char *dir)
{
    FILE *f = open_vec(dir, "names.txt");
    int ln = 0;
    while (fgets(line, sizeof line, f)) {
        int ok, got = -1;
        ln++;
        if (line[0] == '#' || split(line) != 3)
            continue;
        ok = field[1][0] == '1';
        if (strlen(field[2]) != flen[2])        /* embedded NUL: invalid everywhere */
            got = 0;
        else if (strcmp(field[0], "jobid") == 0)
            got = w9x_valid_job_id(field[2]);
        else if (strcmp(field[0], "file") == 0)
            got = w9x_valid_file_name(field[2]);
        else if (strcmp(field[0], "pattern") == 0)
            got = w9x_valid_pattern(field[2]);
        else if (strcmp(field[0], "rootid") == 0)
            got = w9x_valid_root_id(field[2]);
        else if (strcmp(field[0], "arg") == 0)
            got = w9x_valid_arg(field[2]);
        else if (strcmp(field[0], "rootdir") == 0)
            got = w9x_valid_root_dir(field[2]);
        else if (strcmp(field[0], "computer") == 0)
            got = w9x_valid_computer_name(field[2]);
        check(got == ok, field[2], "names.txt", ln);
    }
    fclose(f);
}

static void vec_match(const char *dir)
{
    FILE *f = open_vec(dir, "match.txt");
    int ln = 0;
    while (fgets(line, sizeof line, f)) {
        ln++;
        if (line[0] == '#' || split(line) != 3)
            continue;
        check(w9x_match(field[1], field[2]) == (field[0][0] == '1'), field[1], "match.txt", ln);
    }
    fclose(f);
}

static void vec_cmdline(const char *dir)
{
    static char out[2048];
    static char args[W9X_MAX_ARGS][W9X_MAX_ARG + 1];
    FILE *f = open_vec(dir, "cmdline.txt");
    int ln = 0, r;
    while (fgets(line, sizeof line, f)) {
        int n, i, argc = 0, bad = 0;
        ln++;
        if (line[0] == '#' || (n = split(line)) < 2)
            continue;
        for (i = 2; i < n; i++) {
            if (flen[i] > W9X_MAX_ARG)
                bad = 1;
            else
                strcpy(args[argc++], field[i]);
        }
        r = bad ? -1 : w9x_build_cmdline(out, sizeof out, "C:\\W\\run\\T.EXE", argc, args);
        if (strcmp(field[0], "ok") == 0)
            check(r >= 0 && strcmp(out, field[1]) == 0, "cmdline ok", "cmdline.txt", ln);
        else
            check(r < 0, "cmdline invalid", "cmdline.txt", ln);
    }
    fclose(f);
    /* PROTOCOL 6 / D-026 worked example: 69 bytes, 70 with the NUL */
    strcpy(args[0], "-q");
    strcpy(args[1], "a b");
    args[2][0] = '\0';
    r = w9x_build_cmdline(out, W9X_MAX_CMDLINE + 1,
                          "C:\\W9XRUNNER\\work\\20261206-031522-7f3a9c1e\\run\\TEST.EXE", 3, args);
    CHECK(r >= 0 && strlen(out) == 69);
    CHECK(strcmp(out, "\"C:\\W9XRUNNER\\work\\20261206-031522-7f3a9c1e\\run\\TEST.EXE\" -q \"a b\" \"\"") == 0);
    CHECK(strlen("C:\\W9XRUNNER") + 6 + W9X_JOB_ID_LEN + 5 + 2 == 49);
}

static void vec_ini(const char *dir)
{
    FILE *f = open_vec(dir, "ini.txt");
    int ln = 0;
    while (fgets(line, sizeof line, f)) {
        int r;
        ln++;
        if (line[0] == '#' || split(line) != 4)
            continue;
        r = w9x_ini_parse(&ini, field[3], flen[3]);
        if (strcmp(field[0], "ok") == 0)
            check(r == 0 && ini.nsec == atoi(field[1]) && ini.n == atoi(field[2]), "ini ok", "ini.txt", ln);
        else
            check(r != 0, "ini error", "ini.txt", ln);
    }
    fclose(f);
}

static void vec_job(const char *dir)
{
    FILE *f = open_vec(dir, "job.txt");
    int ln = 0;
    const char *err;
    while (fgets(line, sizeof line, f)) {
        int r;
        ln++;
        if (line[0] == '#' || split(line) != 3)
            continue;
        r = w9x_job_parse(&job, &ini, field[2], flen[2], field[1], &err);
        check((r == 0) == (strcmp(field[0], "ok") == 0), "job", "job.txt", ln);
    }
    fclose(f);
}

/* expect root_dir computer content; root_id fixed (vectors/marker.txt) */
static void vec_marker(const char *dir)
{
    FILE *f = open_vec(dir, "marker.txt");
    int ln = 0, rows = 0;
    const char *err;
    while (fgets(line, sizeof line, f)) {
        int r;
        const char *computer;
        ln++;
        if (line[0] == '#' || split(line) != 4)
            continue;
        rows++;
        err = NULL;
        computer = strcmp(field[2], "*") == 0 ? NULL : field[2];
        r = w9x_marker_check(&ini, field[3], flen[3], "3f2a9c1e-0000-4000-8000-00000000test",
                             field[1], computer, &err);
        check((r == 0) == (strcmp(field[0], "ok") == 0), "marker", "marker.txt", ln);
        check(r == 0 || (err != NULL && strlen(err) <= W9X_DETAIL_MAX), "marker message",
              "marker.txt", ln);
    }
    check(rows >= 30, "marker rows", "marker.txt", 0);
    fclose(f);
}

static void unit(void)
{
    unsigned long v;
    char buf[W9X_HEARTBEAT_LEN + 1], text[W9X_INI_MAX_FILE];
    long n;
    const char *s;

    CHECK(w9x_crc32(0, (const unsigned char *)"123456789", 9) == 0xCBF43926UL);
    CHECK(w9x_crc32(0, NULL, 0) == 0);
    CHECK(w9x_crc32(w9x_crc32(0, (const unsigned char *)"1234", 4), (const unsigned char *)"56789", 5) == 0xCBF43926UL);
    CHECK(w9x_parse_hex8("cbf43926", &v) == 0 && v == 0xCBF43926UL);
    CHECK(w9x_parse_hex8("CBF43926", &v) != 0);
    CHECK(w9x_parse_uint("4294967295", 0xFFFFFFFFUL, &v) == 0 && v == 0xFFFFFFFFUL);
    CHECK(w9x_parse_uint("4294967296", 0xFFFFFFFFUL, &v) != 0);
    CHECK(w9x_parse_uint("99999999999", 0xFFFFFFFFUL, &v) != 0);
    CHECK(w9x_parse_uint("0", 5, &v) == 0 && v == 0);
    CHECK(w9x_parse_uint("01", 5, &v) != 0);
    CHECK(w9x_parse_uint("6", 5, &v) != 0);
    CHECK(w9x_parse_uint("-1", 5, &v) != 0);
    CHECK(w9x_parse_uint("+1", 5, &v) != 0);
    CHECK(w9x_parse_uint("", 5, &v) != 0);
    CHECK(w9x_check_protocol("1.0") == 0 && w9x_check_protocol("1.12") == 0);
    CHECK(w9x_check_protocol("2.0") != 0 && w9x_check_protocol("1") != 0 && w9x_check_protocol("1.") != 0);
    CHECK(w9x_check_protocol("01.0") != 0 && w9x_check_protocol(NULL) != 0);

    /* result.ini formatting */
    w9x_result_init(&res, "20261206-031522-7f3a9c1e", "0badcafe");
    res.state = "completed";
    res.exit_code = 0xC0000005UL;
    res.ncollected = 1;
    strcpy(res.collected[0], "out.log");
    res.csize[0] = 3;
    res.ccrc[0] = 0x12345678UL;
    strcpy(res.error_detail, "bad\tbyte");
    n = w9x_format_result(&res, text, sizeof text);
    CHECK(n > 0);
    CHECK(w9x_ini_parse(&ini, text, (unsigned long)n) == 0);
    CHECK((s = w9x_ini_get(&ini, "result", "exit_code")) != NULL && strcmp(s, "3221225477") == 0);
    CHECK((s = w9x_ini_get(&ini, "result", "deploy_ms")) != NULL && s[0] == '\0');
    CHECK((s = w9x_ini_get(&ini, "result", "error_detail")) != NULL && strcmp(s, "bad?byte") == 0);
    CHECK((s = w9x_ini_get(&ini, "result", "collected1_crc32")) != NULL && strcmp(s, "12345678") == 0);
    CHECK(w9x_format_result(&res, text, 100) == -1);
    /* exit code 0xFFFFFFFF is a real exit code, not "unset" (seen on Windows 98
     * for faulting processes): completed results always carry a number */
    res.exit_code = 0xFFFFFFFFUL;
    n = w9x_format_result(&res, text, sizeof text);
    CHECK(n > 0 && w9x_ini_parse(&ini, text, (unsigned long)n) == 0);
    CHECK((s = w9x_ini_get(&ini, "result", "exit_code")) != NULL && strcmp(s, "4294967295") == 0);
    res.state = "timed_out";
    n = w9x_format_result(&res, text, sizeof text);
    CHECK(n > 0 && w9x_ini_parse(&ini, text, (unsigned long)n) == 0);
    CHECK((s = w9x_ini_get(&ini, "result", "exit_code")) != NULL && s[0] == '\0');

    /* heartbeat: fixed length, CRC, tamper detection */
    w9x_format_heartbeat(buf, "0badcafe", 4294967295UL, "busy", "20261206-031522-7f3a9c1e", 45,
                         "2026-12-06T03:15:22",
                         "a very long detail that is longer than the limit of one hundred and twenty "
                         "bytes so it must be truncated by the formatter without overflowing");
    CHECK(w9x_heartbeat_parse(&ini, buf, W9X_HEARTBEAT_LEN) == 0);
    CHECK((s = w9x_ini_get(&ini, "runner", "seq")) != NULL && strcmp(s, "4294967295") == 0);
    CHECK((s = w9x_ini_get(&ini, "runner", "detail")) != NULL && strlen(s) == W9X_DETAIL_MAX);
    CHECK(buf[W9X_HEARTBEAT_LEN - 2] == '\r' && buf[W9X_HEARTBEAT_LEN - 1] == '\n');
    buf[40] ^= 1;
    CHECK(w9x_heartbeat_parse(&ini, buf, W9X_HEARTBEAT_LEN) != 0);
    buf[40] ^= 1;
    CHECK(w9x_heartbeat_parse(&ini, buf, 300) != 0);         /* torn: short read */
    CHECK(w9x_heartbeat_parse(&ini, buf, W9X_HEARTBEAT_LEN - 2) == 0);   /* no final CRLF */
}

static int emit(const char *dir)
{
    char path[1024], text[W9X_INI_MAX_FILE], hb[W9X_HEARTBEAT_LEN];
    FILE *f;
    long n;
    w9x_format_heartbeat(hb, "0badcafe", 7, "idle", "", 45, "2026-12-06T03:15:22", "");
    sprintf(path, "%s/runner.ini", dir);
    f = fopen(path, "wb");
    if (f == NULL || fwrite(hb, 1, sizeof hb, f) != sizeof hb)
        return 1;
    fclose(f);
    w9x_result_init(&res, "20261206-031522-7f3a9c1e", "0badcafe");
    res.state = "completed";
    res.exit_code = 3;
    res.deploy_ms = 12;
    res.exec_ms = 3456;
    res.exec_unc_ms = 0;
    strcpy(res.exec_ticks, "4124235");
    res.timing_source = "qpc";
    res.timer_hz = 1193182UL;
    n = w9x_format_result(&res, text, sizeof text);
    sprintf(path, "%s/result.ini", dir);
    f = fopen(path, "wb");
    if (n < 0 || f == NULL || fwrite(text, 1, (size_t)n, f) != (size_t)n)
        return 1;
    fclose(f);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 3 && strcmp(argv[1], "--emit") == 0)
        return emit(argv[2]);
    if (argc != 2) {
        fprintf(stderr, "usage: test_core VECTOR_DIR | --emit OUT_DIR\n");
        return 2;
    }
    unit();
    vec_names(argv[1]);
    vec_match(argv[1]);
    vec_cmdline(argv[1]);
    vec_ini(argv[1]);
    vec_job(argv[1]);
    vec_marker(argv[1]);
    printf("test_core: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
