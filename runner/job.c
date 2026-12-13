/* W9xRunner - job.ini validation, command line, result.ini and runner.ini
 * formatting (PROTOCOL.md sections 6, 9, 11). C89. */
#include <string.h>
#include "w9x.h"

/* Builds "<prefix><i><suffix>" (e.g. file12_size) and looks it up. */
static const char *getn(const w9x_ini *d, const char *prefix, int i, const char *suffix)
{
    char key[40], num[11];
    w9x_utoa((unsigned long)i, num);
    strcpy(key, prefix);
    strcat(key, num);
    strcat(key, suffix);
    return w9x_ini_get(d, "job", key);
}

int w9x_valid_arg(const char *a)
{
    size_t i, n = strlen(a);
    int space = 0;
    if (n > W9X_MAX_ARG)
        return 0;
    for (i = 0; i < n; i++) {
        if (a[i] < 0x20 || a[i] > 0x7E || a[i] == '"')
            return 0;
        if (a[i] == ' ')
            space = 1;
    }
    if (space && a[n - 1] == '\\')       /* would end in \" once quoted */
        return 0;
    return 1;
}

#define FAIL(msg) do { *err = (msg); return -1; } while (0)

int w9x_job_parse(w9x_job *j, w9x_ini *d, const char *data, unsigned long len,
                  const char *dir_id, const char **err)
{
    const char *v;
    unsigned long n;
    int i, k;

    memset(j, 0, sizeof *j);
    if (w9x_ini_parse(d, data, len) != 0)
        FAIL(d->err);
    if (d->nsec != 1 || strcmp(d->first_section, "job") != 0)
        FAIL("job.ini must contain exactly one [job] section");
    if (w9x_check_protocol(w9x_ini_get(d, "job", "protocol")) != 0)
        FAIL("missing or unsupported protocol version");
    v = w9x_ini_get(d, "job", "job_id");
    if (v == NULL || !w9x_valid_job_id(v) || strcmp(v, dir_id) != 0)
        FAIL("job_id missing or different from the directory name");
    strcpy(j->job_id, v);

    if (w9x_parse_uint(w9x_ini_get(d, "job", "argc"), W9X_MAX_ARGS, &n) != 0)
        FAIL("argc missing or out of range");
    j->argc = (int)n;
    for (i = 0; i < j->argc; i++) {
        v = getn(d, "arg", i + 1, "");
        if (v == NULL || !w9x_valid_arg(v))
            FAIL("argument missing or invalid");
        strcpy(j->arg[i], v);
    }
    if (w9x_parse_uint(w9x_ini_get(d, "job", "timeout_s"), W9X_MAX_TIMEOUT, &j->timeout_s) != 0 ||
        j->timeout_s == 0)
        FAIL("timeout_s missing or out of range");

    if (w9x_parse_uint(w9x_ini_get(d, "job", "file_count"), W9X_MAX_FILES, &n) != 0 || n == 0)
        FAIL("file_count missing or out of range");
    j->nfiles = (int)n;
    for (i = 0; i < j->nfiles; i++) {
        v = getn(d, "file", i + 1, "");
        if (v == NULL || !w9x_valid_file_name(v))
            FAIL("file name missing or invalid");
        if (w9x_eq_ci(v, "job.ini") || w9x_eq_ci(v, "job.tmp"))
            FAIL("file name collides with a protocol name");
        for (k = 0; k < i; k++)
            if (w9x_eq_ci(v, j->name[k]))
                FAIL("file names collide (case-insensitive)");
        strcpy(j->name[i], v);
        if (w9x_parse_uint(getn(d, "file", i + 1, "_size"), W9X_MAX_FILE_SIZE, &j->size[i]) != 0)
            FAIL("file size missing or out of range");
        j->total_size += j->size[i];
        if (j->total_size > W9X_MAX_JOB_SIZE)
            FAIL("job larger than 64 MiB");
        v = getn(d, "file", i + 1, "_crc32");
        if (v == NULL || w9x_parse_hex8(v, &j->crc[i]) != 0)
            FAIL("file crc32 missing or invalid");
    }
    v = w9x_ini_get(d, "job", "executable");
    j->exe = -1;
    for (i = 0; v != NULL && i < j->nfiles; i++)
        if (w9x_eq_ci(v, j->name[i]))
            j->exe = i;
    if (j->exe < 0)
        FAIL("executable missing or not in the file list");

    if (w9x_parse_uint(w9x_ini_get(d, "job", "collect_count"), W9X_MAX_COLLECT, &n) != 0)
        FAIL("collect_count missing or out of range");
    j->ncollect = (int)n;
    for (i = 0; i < j->ncollect; i++) {
        v = getn(d, "collect", i + 1, "");
        if (v == NULL || !w9x_valid_pattern(v))
            FAIL("collect pattern missing or invalid");
        strcpy(j->collect[i], v);
    }
    return 0;
}

static int put(char *out, unsigned cap, unsigned *len, const char *s, size_t n)
{
    if (n > cap || *len > cap - n)
        return -1;
    memcpy(out + *len, s, n);
    *len += (unsigned)n;
    return 0;
}

int w9x_build_cmdline(char *out, unsigned cap, const char *exe_path,
                      int argc, char (*argv)[W9X_MAX_ARG + 1])
{
    unsigned len = 0;
    int i;
    if (cap == 0 || strchr(exe_path, '"') != NULL)
        return -1;
    if (put(out, cap, &len, "\"", 1) || put(out, cap, &len, exe_path, strlen(exe_path)) ||
        put(out, cap, &len, "\"", 1))
        return -1;
    for (i = 0; i < argc; i++) {
        const char *a = argv[i];
        int quote = a[0] == '\0' || strchr(a, ' ') != NULL;
        if (!w9x_valid_arg(a))
            return -1;
        if (put(out, cap, &len, " ", 1) || (quote && put(out, cap, &len, "\"", 1)) ||
            put(out, cap, &len, a, strlen(a)) || (quote && put(out, cap, &len, "\"", 1)))
            return -1;
    }
    if (len > W9X_MAX_CMDLINE || len >= cap)
        return -1;
    out[len] = '\0';
    return (int)len;
}

void w9x_result_init(w9x_result *r, const char *job_id, const char *instance)
{
    memset(r, 0, sizeof *r);
    strcpy(r->job_id, job_id);
    strcpy(r->instance, instance);
    r->state = "infrastructure_error";
    r->exit_code = W9X_UNSET;
    r->error_stage = "";
    r->error_code = W9X_UNSET;
    r->timing_source = "tick";
    r->timer_hz = 1000;
    r->deploy_ms = r->exec_ms = r->collect_ms = r->total_ms = W9X_UNSET;
    r->exec_unc_ms = W9X_UNSET;
}

static void kn(w9x_buf *b, const char *prefix, int i, const char *suffix,
               const char *sval, unsigned long uval, int hex)
{
    char key[40], num[11];
    w9x_utoa((unsigned long)i, num);
    strcpy(key, prefix);
    strcat(key, num);
    strcat(key, suffix);
    if (sval != NULL)
        w9x_buf_kv(b, key, sval);
    else if (hex)
        w9x_buf_kx(b, key, uval);
    else
        w9x_buf_ku(b, key, uval);
}

long w9x_format_result(const w9x_result *r, char *out, unsigned long cap)
{
    w9x_buf b;
    int i;
    w9x_buf_init(&b, out, cap);
    w9x_buf_line(&b, "[result]");
    w9x_buf_kv(&b, "protocol", W9X_PROTOCOL);
    w9x_buf_kv(&b, "runner_version", W9X_VERSION);
    w9x_buf_kv(&b, "runner_instance", r->instance);
    w9x_buf_kv(&b, "job_id", r->job_id);
    w9x_buf_kv(&b, "state", r->state);
    /* every value is a valid exit code (0xFFFFFFFF included): the state, not
     * W9X_UNSET, decides whether the field is empty (PROTOCOL 9.1) */
    if (strcmp(r->state, "completed") == 0)
        w9x_buf_ku(&b, "exit_code", r->exit_code);
    else
        w9x_buf_kv(&b, "exit_code", "");
    w9x_buf_kv(&b, "timed_out", strcmp(r->state, "timed_out") == 0 ? "1" : "0");
    w9x_buf_kv(&b, "error_stage", r->error_stage);
    w9x_buf_kopt(&b, "error_code", r->error_code);
    w9x_buf_kv(&b, "error_detail", r->error_detail);
    w9x_buf_kv(&b, "timing_source", r->timing_source);
    w9x_buf_ku(&b, "timer_hz", r->timer_hz);
    w9x_buf_kopt(&b, "deploy_ms", r->deploy_ms);
    w9x_buf_kopt(&b, "exec_ms", r->exec_ms);
    w9x_buf_kv(&b, "exec_ticks", r->exec_ticks);
    w9x_buf_kopt(&b, "exec_end_uncertainty_ms", r->exec_unc_ms);
    w9x_buf_kopt(&b, "collect_ms", r->collect_ms);
    w9x_buf_kopt(&b, "total_ms", r->total_ms);
    w9x_buf_kv(&b, "start_local", r->start_local);
    w9x_buf_kv(&b, "end_local", r->end_local);
    w9x_buf_ku(&b, "stdout_size", r->out_size[0]);
    w9x_buf_kx(&b, "stdout_crc32", r->out_crc[0]);
    w9x_buf_kv(&b, "stdout_truncated", r->out_trunc[0] ? "1" : "0");
    w9x_buf_ku(&b, "stderr_size", r->out_size[1]);
    w9x_buf_kx(&b, "stderr_crc32", r->out_crc[1]);
    w9x_buf_kv(&b, "stderr_truncated", r->out_trunc[1] ? "1" : "0");
    w9x_buf_ku(&b, "collected_count", (unsigned long)r->ncollected);
    for (i = 0; i < r->ncollected; i++) {
        kn(&b, "collected", i + 1, "", r->collected[i], 0, 0);
        kn(&b, "collected", i + 1, "_size", NULL, r->csize[i], 0);
        kn(&b, "collected", i + 1, "_crc32", NULL, r->ccrc[i], 1);
    }
    w9x_buf_kv(&b, "collect_truncated", r->collect_truncated ? "1" : "0");
    w9x_buf_ku(&b, "collect_skipped", r->collect_skipped);
    return b.overflow ? -1 : (long)b.len;
}

#define MK "w9xrunner-root"

int w9x_marker_check(w9x_ini *d, const char *data, unsigned long len,
                     const char *root_id, const char *root_dir,
                     const char *computer, const char **err)
{
    const char *v;
    if (w9x_ini_parse(d, data, len) != 0 || d->nsec != 1 ||
        strcmp(d->first_section, MK) != 0 ||
        (v = w9x_ini_get(d, MK, "format")) == NULL || strcmp(v, "1") != 0)
        FAIL("root marker invalid");
    v = w9x_ini_get(d, MK, "root_id");
    if (v == NULL || strcmp(v, root_id) != 0)
        FAIL("root marker has a different root_id");
    v = w9x_ini_get(d, MK, "root_dir");
    if (root_dir[0] == '\0') {
        if (v != NULL)
            FAIL("root marker belongs to a nested root (it has root_dir)");
    } else if (v == NULL || !w9x_valid_root_dir(v) || !w9x_eq_ci(v, root_dir)) {
        FAIL("root marker root_dir does not name this root directory");
    }
    v = w9x_ini_get(d, MK, "computer");
    if (v != NULL) {
        if (!w9x_valid_computer_name(v))
            FAIL("root marker has an invalid computer name");
        if (computer != NULL && computer[0] == '\0')
            FAIL("root marker is bound to a computer; this computer's name is unavailable");
        if (computer != NULL && !w9x_eq_ci(v, computer))
            FAIL("root marker is bound to another computer");
    }
    return 0;
}

void w9x_format_heartbeat(char *out, const char *instance, unsigned long seq,
                          const char *state, const char *job_id,
                          unsigned long max_exe_path, const char *local_time,
                          const char *detail)
{
    char d[W9X_DETAIL_MAX + 1];
    w9x_buf b;
    unsigned long body, pad;
    const unsigned long tail = 16;        /* "crc32=xxxxxxxx\r\n" */

    w9x_sanitize(d, detail, sizeof d);
    w9x_buf_init(&b, out, W9X_HEARTBEAT_LEN - tail - 3);
    w9x_buf_line(&b, "[runner]");
    w9x_buf_kv(&b, "protocol", W9X_PROTOCOL);
    w9x_buf_kv(&b, "runner_version", W9X_VERSION);
    w9x_buf_kv(&b, "instance", instance);
    w9x_buf_ku(&b, "seq", seq);
    w9x_buf_kv(&b, "state", state);
    w9x_buf_kv(&b, "job_id", job_id);
    w9x_buf_ku(&b, "heartbeat_ms", W9X_HEARTBEAT_MS);
    w9x_buf_ku(&b, "max_exe_path", max_exe_path);
    w9x_buf_kv(&b, "local_time", local_time);
    w9x_buf_kv(&b, "detail", d);
    body = b.overflow ? 0 : b.len;       /* cannot overflow with bounded fields */
    pad = W9X_HEARTBEAT_LEN - tail - body;
    out[body] = ';';
    memset(out + body + 1, ' ', (size_t)(pad - 3));
    out[body + pad - 2] = '\r';
    out[body + pad - 1] = '\n';
    {
        char line[17];
        strcpy(line, "crc32=");
        w9x_hex8(w9x_crc32(0, (const unsigned char *)out, W9X_HEARTBEAT_LEN - tail), line + 6);
        memcpy(out + W9X_HEARTBEAT_LEN - tail, line, 14);
        out[W9X_HEARTBEAT_LEN - 2] = '\r';
        out[W9X_HEARTBEAT_LEN - 1] = '\n';
    }
}

int w9x_heartbeat_parse(w9x_ini *d, const char *data, unsigned long len)
{
    unsigned long pos, end = len, crc;
    const char *v;
    char hex[9];

    if (len < 16 || len > W9X_INI_MAX_FILE)
        return -1;
    if (end >= 1 && data[end - 1] == '\n')
        end--;
    if (end >= 1 && data[end - 1] == '\r')
        end--;
    pos = end;
    while (pos > 0 && data[pos - 1] != '\n')
        pos--;
    if (end - pos != 14 || memcmp(data + pos, "crc32=", 6) != 0)
        return -1;
    memcpy(hex, data + pos + 6, 8);
    hex[8] = '\0';
    if (w9x_parse_hex8(hex, &crc) != 0 ||
        crc != w9x_crc32(0, (const unsigned char *)data, pos))
        return -1;
    if (w9x_ini_parse(d, data, len) != 0 || d->nsec != 1 ||
        strcmp(d->first_section, "runner") != 0)
        return -1;
    v = w9x_ini_get(d, "runner", "protocol");
    return w9x_check_protocol(v) == 0 ? 0 : -1;
}
