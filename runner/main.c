/*
 * W9xRunner - native runner for Windows 95/98 (Win32 console program).
 *
 *   W9XRUN.EXE [local_root]      default local_root: C:\W9XRUNNER
 *   W9XRUN.EXE -v                version and third-party notice
 *
 * Single thread: poll jobs/, claim, validate, deploy to the local disk,
 * execute, publish, recover. See docs/DESIGN.md and docs/PROTOCOL.md.
 */
#include <string.h>
#include "win.h"

static const char notice[] =
    "W9xRunner " W9X_VERSION " (protocol " W9X_PROTOCOL "), MIT License.\r\n"
    "W9XRUN.EXE contains portions of the Open Watcom C runtime library, which are\r\n"
    "covered by the Sybase Open Watcom Public License version 1.0. The source code\r\n"
    "of these portions is available under that license from\r\n"
    "https://github.com/open-watcom/open-watcom-v2.\r\n";

#define WAIT_SLICE_MS 250UL

/* configuration */
static char g_local[PATHMAX];      /* C:\W9XRUNNER (no trailing backslash) */
static char g_base[PATHMAX];       /* share_root: W: or \\server\share (no trailing backslash) */
static char g_share[PATHMAX];      /* operational root: g_base, or g_base\root_dir */
static char g_root_dir[W9X_MAX_ROOT_DIR + 1];   /* "" for the share-level root */
static char g_computer[W9X_MAX_COMPUTER + 1];   /* "" if unavailable */
static char g_root_id[65];
static unsigned long g_poll_ms = 2000, g_work_keep = 10, g_min_free_kb = 4096;

/* state */
static char g_instance[9];
static unsigned long g_seq, g_max_exe_path;
static DWORD g_last_hb;
static const char *g_state = "starting";
static char g_job[W9X_JOB_ID_LEN + 1];
static char g_detail[W9X_DETAIL_MAX + 1];
static int g_root_ok, g_need_recovery = 1, g_hb_failed, g_dir_ok;
static volatile int g_stop;

/* large buffers: static, never on the stack */
static w9x_ini g_ini;
static w9x_job g_spec;
static w9x_result g_res;
static char g_text[W9X_INI_MAX_FILE + 1];
static char g_cmdline[W9X_MAX_CMDLINE + 1];

/* ------------------------------------------------------------------ */
/* output and log                                                      */

static void out(const char *s)
{
    DWORD n;
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), s, (DWORD)strlen(s), &n, NULL);
}

static void two(char *p, unsigned v)
{
    p[0] = (char)('0' + v / 10 % 10);
    p[1] = (char)('0' + v % 10);
}

/* YYYY-MM-DDTHH:MM:SS */
static void now_text(char *t)
{
    SYSTEMTIME st;
    GetLocalTime(&st);
    two(t, st.wYear / 100);
    two(t + 2, st.wYear % 100);
    t[4] = '-';
    two(t + 5, st.wMonth);
    t[7] = '-';
    two(t + 8, st.wDay);
    t[10] = 'T';
    two(t + 11, st.wHour);
    t[13] = ':';
    two(t + 14, st.wMinute);
    t[16] = ':';
    two(t + 17, st.wSecond);
    t[19] = '\0';
}

#define LOG_MSG_MAX 840

static void log_write(const char *msg)
{
    char line[LOG_MSG_MAX + 32], path[PATHMAX];
    HANDLE h;
    DWORD n;
    now_text(line);
    strcat(line, " ");
    strncat(line, msg, LOG_MSG_MAX);
    strcat(line, "\r\n");
    out(line);
    if (fs_join(path, g_local, "runner.log") != 0)
        return;
    h = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ, NULL, OPEN_ALWAYS,
                    FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return;
    SetFilePointer(h, 0, NULL, FILE_END);
    WriteFile(h, line, (DWORD)strlen(line), &n, NULL);
    CloseHandle(h);
}

static void log3(const char *a, const char *b, const char *c)
{
    char m[600];
    m[0] = '\0';
    strncat(m, a, 150);
    strncat(m, b, 150);
    strncat(m, c, 250);
    log_write(m);
}

static void log_err(const char *a, const char *b, DWORD e)
{
    char t[24] = " (error ";
    w9x_utoa(e, t + 8);
    strcat(t, ")");
    log3(a, b, t);
}

static void attr_text(char *out, DWORD a)
{
    if (a == FS_NO_ATTR) {
        strcpy(out, "absent");
    } else {
        strcpy(out, "attributes 0x");
        w9x_hex8(a, out + 13);
    }
}

/* Logs "<who>: <what> failed: <op> error <n> [path] -> [path]" from fs_diag.
 * who <= 30 bytes, what <= 60; the paths are at most PATHMAX - 1 each. */
static void log_fs(const char *who, const char *what)
{
    char m[LOG_MSG_MAX], t[24];
    m[0] = '\0';
    strncat(m, who, 30);
    strcat(m, ": ");
    strncat(m, what, 60);
    if (fs_diag.op == NULL) {
        strcat(m, " failed (no filesystem error recorded)");
        log_write(m);
        return;
    }
    strcat(m, " failed: ");
    strncat(m, fs_diag.op, 30);
    strcat(m, " error ");
    w9x_utoa(fs_diag.err, t);
    strcat(m, t);
    if (fs_diag.a[0] != '\0') {
        strcat(m, " [");
        strcat(m, fs_diag.a);
        strcat(m, "]");
    }
    if (fs_diag.b[0] != '\0') {
        strcat(m, " -> [");
        strcat(m, fs_diag.b);
        strcat(m, "]");
    }
    if (fs_diag.op[0] == 'M') {          /* MoveFileA: state after the failure */
        strcat(m, "; afterwards source ");
        attr_text(t, fs_diag.a_attr);
        strcat(m, t);
        strcat(m, ", destination ");
        attr_text(t, fs_diag.b_attr);
        strcat(m, t);
    }
    log_write(m);
}

/* ------------------------------------------------------------------ */
/* paths and configuration                                             */

static int pathf(char *out, const char *base, const char *a, const char *b, const char *c)
{
    char t[PATHMAX];
    if (fs_join(out, base, a) != 0)
        return -1;
    if (b == NULL)
        return 0;
    strcpy(t, out);
    if (fs_join(out, t, b) != 0)
        return -1;
    if (c == NULL)
        return 0;
    strcpy(t, out);
    return fs_join(out, t, c);
}

static int prefix_ci(const char *s, const char *prefix)
{
    char a[PATHMAX];
    size_t n = strlen(prefix);
    if (strlen(s) < n || n >= PATHMAX)
        return 0;
    memcpy(a, s, n);
    a[n] = '\0';
    return w9x_eq_ci(a, prefix);
}

/* True if dir (no trailing backslash) is at or below an entry of forbid. */
static int forbidden(const char *dir, const char *forbid)
{
    char d[PATHMAX + 1], f[PATHMAX + 1];
    const char *p = forbid, *semi;
    size_t n;
    strcpy(d, dir);
    strcat(d, "\\");
    while (p != NULL && *p != '\0') {
        semi = strchr(p, ';');
        n = semi ? (size_t)(semi - p) : strlen(p);
        if (n > 0 && n < PATHMAX - 1) {
            memcpy(f, p, n);
            f[n] = '\0';
            if (f[n - 1] != '\\')
                strcat(f, "\\");
            if (prefix_ci(d, f))
                return 1;
        }
        p = semi ? semi + 1 : NULL;
    }
    return 0;
}

static int alpha(char c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z'); }

/* "X:\" or "X:" -> "X:"; "\\server\share[\]" -> "\\server\share". */
static int set_share_root(const char *v)
{
    size_t n = strlen(v);
    const char *p;
    int parts = 0, len = 0;
    if (alpha(v[0]) && v[1] == ':' && (n == 2 || (n == 3 && v[2] == '\\'))) {
        g_base[0] = v[0];
        g_base[1] = ':';
        g_base[2] = '\0';
        return 0;
    }
    if (n < 5 || n >= 200 || v[0] != '\\' || v[1] != '\\')
        return -1;
    for (p = v + 2; *p != '\0'; p++) {
        if (*p == '\\') {
            if (len == 0)
                return -1;
            parts++;
            len = 0;
            continue;
        }
        if (!alpha(*p) && !(*p >= '0' && *p <= '9') && *p != '_' && *p != '-' &&
            *p != '.' && *p != '$')
            return -1;
        len++;
    }
    if (!((parts == 1 && len > 0) || (parts == 2 && len == 0)))
        return -1;
    strcpy(g_base, v);
    if (g_base[n - 1] == '\\')
        g_base[n - 1] = '\0';
    return 0;
}

static int set_local_root(const char *v)
{
    size_t n = strlen(v);
    char name[W9X_MAX_NAME + 1];
    if (n > 0 && v[n - 1] == '\\')
        n--;
    if (n < 4 || n > 3 + W9X_MAX_NAME || !alpha(v[0]) || v[1] != ':' || v[2] != '\\')
        return -1;
    memcpy(name, v + 3, n - 3);
    name[n - 3] = '\0';
    if (!w9x_valid_file_name(name))
        return -1;
    memcpy(g_local, v, n);
    g_local[n] = '\0';
    return 0;
}

static int cfg_uint(const char *key, unsigned long lo, unsigned long hi, unsigned long *out)
{
    const char *v = w9x_ini_get(&g_ini, "runner", key);
    if (v == NULL)
        return 0;                          /* keep the default */
    if (w9x_parse_uint(v, hi, out) != 0 || *out < lo) {
        log3("config: invalid value for ", key, "");
        return -1;
    }
    return 0;
}

static int load_config(void)
{
    char path[PATHMAX];
    unsigned long len;
    const char *v, *forbid;
    if (fs_join(path, g_local, "config.ini") != 0 ||
        fs_read_small(path, g_text, W9X_INI_MAX_FILE, &len) != 0) {
        log3("cannot read ", g_local, "\\config.ini");
        return -1;
    }
    if (w9x_ini_parse(&g_ini, g_text, len) != 0) {
        log3("config.ini: ", g_ini.err, "");
        return -1;
    }
    v = w9x_ini_get(&g_ini, "runner", "share_root");
    if (v == NULL || set_share_root(v) != 0) {
        log3("config: share_root missing or not a drive or UNC share root", "", "");
        return -1;
    }
    v = w9x_ini_get(&g_ini, "runner", "root_dir");      /* PROTOCOL 2.2, D-032 */
    if (v != NULL && !w9x_valid_root_dir(v)) {
        log3("config: root_dir is not a valid root directory name (1-8 of A-Z a-z 0-9 _ -)", "", "");
        return -1;
    }
    if (v != NULL)
        strcpy(g_root_dir, v);
    if (g_root_dir[0] == '\0')
        strcpy(g_share, g_base);
    else if (fs_join(g_share, g_base, g_root_dir) != 0)
        return -1;
    v = w9x_ini_get(&g_ini, "runner", "root_id");
    if (v == NULL || !w9x_valid_root_id(v)) {
        log3("config: root_id missing or invalid", "", "");
        return -1;
    }
    strcpy(g_root_id, v);
    if (cfg_uint("poll_ms", 1000, 60000, &g_poll_ms) || cfg_uint("work_keep", 0, 100, &g_work_keep) ||
        cfg_uint("min_free_kb", 0, 1048576UL, &g_min_free_kb))
        return -1;
    forbid = w9x_ini_get(&g_ini, "runner", "forbid");
    if (forbid != NULL && (forbidden(g_base, forbid) || forbidden(g_share, forbid) ||
                           forbidden(g_local, forbid))) {
        log3("config: share_root, operational root or local root is forbidden by 'forbid': ",
             g_share, "");
        return -1;
    }
    return 0;
}

/* ------------------------------------------------------------------ */
/* root marker and heartbeat                                           */

typedef struct {
    int n, dir;
} name_count;

/* Entries of the share's top level named like root_dir (case-insensitive,
 * long or short name). */
static int count_entry(void *vctx, const WIN32_FIND_DATAA *fd)
{
    name_count *c = (name_count *)vctx;
    if (w9x_eq_ci(fd->cFileName, g_root_dir) ||
        (fd->cAlternateFileName[0] != '\0' && w9x_eq_ci(fd->cAlternateFileName, g_root_dir))) {
        c->n++;
        c->dir = (fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0;
    }
    return 0;
}

static int check_root_once(void)
{
    char path[PATHMAX];
    unsigned long len;
    const char *err;
    static const char *const dirs[3] = { "jobs", "running", "results" };
    int i;

    /* PROTOCOL 2.2: a nested root's name must appear exactly once in the
     * share's top level. Listed (names only) on first use and after a failure. */
    if (g_root_dir[0] != '\0' && !g_dir_ok) {
        name_count c;
        c.n = c.dir = 0;
        if (fs_list(g_base, count_entry, &c) != 0) {
            strcpy(g_detail, "cannot list the share to find root_dir");
            return -1;
        }
        if (c.n != 1 || !c.dir) {
            strcpy(g_detail, c.n == 0 ? "root_dir not found in the share"
                   : c.n > 1 ? "root_dir appears more than once in the share (case-insensitive)"
                   : "root_dir is not a directory");
            return -1;
        }
    }
    if (fs_join(path, g_share, ".w9xrunner-root") != 0 ||
        fs_read_small(path, g_text, W9X_INI_MAX_FILE, &len) != 0) {
        strcpy(g_detail, "root marker missing or unreadable");
        return -1;
    }
    if (w9x_marker_check(&g_ini, g_text, len, g_root_id, g_root_dir, g_computer, &err) != 0) {
        strcpy(g_detail, err);
        return -1;
    }
    for (i = 0; i < 3; i++)
        if (fs_join(path, g_share, dirs[i]) != 0 || !fs_is_dir(path)) {
            strcpy(g_detail, "jobs, running or results directory missing");
            return -1;
        }
    return 0;
}

static int check_root(void)
{
    int rc = check_root_once();
    g_dir_ok = rc == 0;
    return rc;
}

static void heartbeat(int force)
{
    char buf[W9X_HEARTBEAT_LEN], path[PATHMAX], t[20];
    HANDLE h;
    DWORD n = 0, now = GetTickCount(), err = 0;
    BOOL ok;

    if (!g_root_ok || (!force && now - g_last_hb < W9X_HEARTBEAT_MS))
        return;
    g_last_hb = now;
    g_seq = (g_seq + 1) & 0xFFFFFFFFUL;
    now_text(t);
    w9x_format_heartbeat(buf, g_instance, g_seq, g_state, g_job, g_max_exe_path, t, g_detail);
    if (fs_join(path, g_share, "runner.ini") != 0)
        return;
    h = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                    OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    ok = h != INVALID_HANDLE_VALUE;
    if (!ok)
        err = GetLastError();
    if (ok) {
        ok = WriteFile(h, buf, sizeof buf, &n, NULL) && n == sizeof buf;
        if (!ok)
            err = GetLastError();
        if (ok && GetFileSize(h, NULL) != sizeof buf) {
            ok = SetEndOfFile(h);
            if (!ok)
                err = GetLastError();
        }
        CloseHandle(h);
    }
    if (!ok && !g_hb_failed)
        log_err("heartbeat write failed", path, err);
    else if (ok && g_hb_failed)
        log3("heartbeat write recovered", "", "");
    g_hb_failed = !ok;
}

/* Sleeps up to ms while keeping the heartbeat; returns early on stop. */
static void idle_wait(unsigned long ms)
{
    DWORD start = GetTickCount();
    DWORD used;
    while (!g_stop && (used = GetTickCount() - start) < ms) {
        unsigned long left = ms - used;
        Sleep(left < WAIT_SLICE_MS ? left : WAIT_SLICE_MS);
        heartbeat(0);
    }
}

/* PROTOCOL 11: refuse to start if another runner's heartbeat advances. */
static int other_runner_active(void)
{
    char path[PATHMAX], inst[9];
    const char *v;
    unsigned long len, seq1 = 0, seq2 = 0;
    int i;
    if (fs_join(path, g_share, "runner.ini") != 0)
        return 0;
    for (i = 0; i < 2; i++) {
        if (fs_read_small(path, g_text, W9X_INI_MAX_FILE, &len) != 0 ||
            w9x_heartbeat_parse(&g_ini, g_text, len) != 0)
            return 0;
        v = w9x_ini_get(&g_ini, "runner", "instance");
        if (v == NULL || strcmp(v, g_instance) == 0 || strlen(v) != 8)
            return 0;
        if (i == 0)
            strcpy(inst, v);
        else if (strcmp(inst, v) != 0)
            return 0;
        if (w9x_parse_uint(w9x_ini_get(&g_ini, "runner", "seq"), 0xFFFFFFFFUL,
                           i == 0 ? &seq1 : &seq2) != 0)
            return 0;
        if (i == 0) {
            log3("checking whether another runner is active (5 s)", "", "");
            Sleep(5000);
        }
    }
    return seq1 != seq2;
}

/* ------------------------------------------------------------------ */
/* publication (PROTOCOL 9) and recovery (PROTOCOL 10)                 */

/* Copies a local output; a missing local file is published as empty. */
static int publish_output(const char *id, const char *name, int idx, w9x_result *r)
{
    char src[PATHMAX], dst[PATHMAX];
    int rc;
    if (pathf(src, g_local, "work", id, name) != 0 ||
        pathf(dst, g_share, "results", id, name) != 0)
        return -1;
    rc = fs_copy(src, dst, W9X_MAX_OUTPUT, &r->out_size[idx], &r->out_crc[idx], &r->out_trunc[idx]);
    if (rc == COPY_SRC_OPEN) {
        fs_diag_clear();             /* a missing local output is not an error */
        return fs_write_file(dst, "", 0);
    }
    return rc == COPY_DST ? -1 : 0;
}

static int pub_fail(const char *id, const char *step)
{
    log_fs(id, step);
    return -1;
}

static int publish_once(const char *id, w9x_result *r, const LARGE_INTEGER *t_claim,
                        const LARGE_INTEGER *t_end)
{
    char res[PATHMAX], p[PATHMAX], q[PATHMAX], dir[PATHMAX];
    char copied[W9X_MAX_COLLECTED];
    unsigned long total = 0, size, crc;
    int i, k, trunc, rc;
    LARGE_INTEGER now;
    long n;

    fs_diag_clear();
    if (pathf(res, g_share, "results", id, NULL) != 0 || fs_mkdir(res) != 0 ||
        pathf(p, g_share, "results", id, "files") != 0 || fs_mkdir(p) != 0)
        return pub_fail(id, "publish step 1 (create results directories)");
    fs_diag_clear();
    if (publish_output(id, "stdout.txt", 0, r) != 0)
        return pub_fail(id, "publish step 2 (copy stdout.txt)");
    fs_diag_clear();
    if (publish_output(id, "stderr.txt", 1, r) != 0)
        return pub_fail(id, "publish step 2 (copy stderr.txt)");
    /* r->collected is compacted only after every copy succeeded: a failed attempt
       leaves the list intact for the retry. */
    for (i = 0; i < r->ncollected; i++) {
        copied[i] = 0;
        if (r->csize[i] > W9X_MAX_COLLECTED_SIZE - total) {
            r->collect_truncated = 1;
            continue;
        }
        fs_diag_clear();
        if (pathf(dir, g_local, "work", id, "run") != 0 || fs_join(p, dir, r->collected[i]) != 0 ||
            pathf(dir, g_share, "results", id, "files") != 0 || fs_join(q, dir, r->collected[i]) != 0)
            return pub_fail(id, "publish step 2 (collected file path)");
        rc = fs_copy(p, q, W9X_MAX_COLLECTED_SIZE - total, &size, &crc, &trunc);
        if (rc == COPY_DST)
            return pub_fail(id, "publish step 2 (copy collected file)");
        if (rc == COPY_SRC_OPEN || rc == COPY_SRC)
            log_fs(id, "collecting a file (published without it)");
        if (rc == COPY_SRC_OPEN || rc == COPY_SRC) {
            if (r->error_stage[0] == '\0') {
                r->error_stage = "collect";
                strcpy(r->error_detail, rc == COPY_SRC ? "read error, file incomplete: "
                                                       : "could not open: ");
                strcat(r->error_detail, r->collected[i]);
            }
            if (rc == COPY_SRC_OPEN)
                continue;
        }
        if (trunc)
            r->collect_truncated = 1;
        r->csize[i] = size;
        r->ccrc[i] = crc;
        total += size;
        copied[i] = 1;
    }
    for (i = 0, k = 0; i < r->ncollected; i++) {
        if (!copied[i])
            continue;
        if (k != i) {
            strcpy(r->collected[k], r->collected[i]);
            r->csize[k] = r->csize[i];
            r->ccrc[k] = r->ccrc[i];
        }
        k++;
    }
    r->ncollected = k;

    fs_diag_clear();
    if (pathf(p, g_share, "running", id, NULL) != 0 || pathf(q, g_share, "results", id, "job") != 0)
        return pub_fail(id, "publish step 3 (job directory path)");
    if (fs_is_dir(p) && fs_move(p, q) != 0)
        return pub_fail(id, "publish step 3 (move job directory)");

    tm_now(&now);
    if (t_end != NULL)
        r->collect_ms = tm_ms(t_end, &now);
    if (t_claim != NULL)
        r->total_ms = tm_ms(t_claim, &now);
    fs_diag_clear();
    n = w9x_format_result(r, g_text, W9X_INI_MAX_FILE);
    if (n < 0 || pathf(p, g_share, "results", id, "result.tmp") != 0 ||
        pathf(q, g_share, "results", id, "result.ini") != 0)
        return pub_fail(id, "publish step 4 (format result.ini)");
    if (fs_write_file(p, g_text, (unsigned long)n) != 0)
        return pub_fail(id, "publish step 4 (write result.tmp)");
    if (fs_move(p, q) != 0)
        return pub_fail(id, "publish step 4 (rename result.tmp)");
    log3(id, ": published, state ", r->state);
    return 0;
}

/* Retries until published, the marker is valid again, or stop. */
static int publish(const char *id, w9x_result *r, const LARGE_INTEGER *t_claim,
                   const LARGE_INTEGER *t_end)
{
    unsigned long backoff = 2000;
    const char *saved = g_state;
    for (;;) {
        fs_diag_clear();
        if (check_root() != 0) {
            log3(id, ": publication: share root not usable: ", g_detail);
            if (fs_diag.op != NULL)
                log_fs(id, "root check");
        } else if (publish_once(id, r, t_claim, t_end) == 0) {
            g_state = saved;
            return 0;
        }
        g_state = "publishing";
        log3(id, ": publication failed, retrying", "");
        idle_wait(backoff);
        if (g_stop) {
            log3(id, ": stopping with an unpublished result; it will be reported as interrupted", "");
            return -1;
        }
        backoff = backoff >= 30000 ? 60000 : backoff * 2;
    }
}

typedef struct {
    char id[64][W9X_JOB_ID_LEN + 1];
    int n;
    int more;
    int total;
    const char *need;      /* if set, only directories lacking this file */
    const char *base;
} id_list;

static int collect_id(void *vctx, const WIN32_FIND_DATAA *fd)
{
    id_list *l = (id_list *)vctx;
    char p[PATHMAX];
    if (!(fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || !w9x_valid_job_id(fd->cFileName))
        return 0;
    if (l->need != NULL &&
        (pathf(p, l->base, fd->cFileName, l->need, NULL) != 0 || fs_is_file(p)))
        return 0;
    if (l->n >= 64) {
        l->more = 1;
        return 1;
    }
    strcpy(l->id[l->n++], fd->cFileName);
    return 0;
}

static id_list g_ids;

static int recover_dir(const char *sub, const char *need)
{
    char dir[PATHMAX];
    int i;
    do {
        g_ids.n = 0;
        g_ids.more = 0;
        g_ids.need = need;
        if (fs_join(dir, g_share, sub) != 0)
            return -1;
        g_ids.base = dir;
        fs_diag_clear();
        if (fs_list(dir, collect_id, &g_ids) != 0) {
            log_fs("recovery", sub[1] == 'u' ? "listing running" : "listing results");
            return -1;
        }
        for (i = 0; i < g_ids.n; i++) {
            w9x_result_init(&g_res, g_ids.id[i], g_instance);
            g_res.state = "interrupted";
            g_res.error_stage = "recover";
            strcpy(g_res.error_detail, "found unfinished by the runner; not executed again");
            g_res.timing_source = tm_qpc ? "qpc" : "tick";
            g_res.timer_hz = tm_hz;
            log3(g_ids.id[i], ": recovering as interrupted", "");
            if (publish_once(g_ids.id[i], &g_res, NULL, NULL) != 0)
                return -1;
        }
    } while (g_ids.more);
    return 0;
}

static int recover(void)
{
    const char *saved = g_state;
    int rc;
    g_state = "recovering";
    heartbeat(1);
    rc = recover_dir("running", NULL);
    if (rc == 0)
        rc = recover_dir("results", "result.ini");
    g_state = saved;
    return rc;
}

/* ------------------------------------------------------------------ */
/* one job                                                             */

typedef struct {
    const char *dir;
    int bad;
    int seen[W9X_MAX_FILES];
    int job_ini;
} dir_check;

static int check_entry(void *vctx, const WIN32_FIND_DATAA *fd)
{
    dir_check *c = (dir_check *)vctx;
    int i, hit = -1;
    if (fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
        c->bad = 1;
        return 1;
    }
    if (w9x_eq_ci(fd->cFileName, "job.ini")) {
        c->bad |= c->job_ini++;
        return 0;
    }
    for (i = 0; i < g_spec.nfiles; i++)
        if (w9x_eq_ci(fd->cFileName, g_spec.name[i]))
            hit = i;
    if (hit < 0 || c->seen[hit]++ || fd->nFileSizeHigh != 0 || fd->nFileSizeLow != g_spec.size[hit])
        c->bad = 1;
    return c->bad;
}

static int collect_entry(void *vctx, const WIN32_FIND_DATAA *fd)
{
    w9x_result *r = (w9x_result *)vctx;
    int i, match = 0;
    if (fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
        return 0;
    for (i = 0; i < g_spec.ncollect && !match; i++)
        match = w9x_match(g_spec.collect[i], fd->cFileName);
    if (!match)
        return 0;
    if (!w9x_valid_file_name(fd->cFileName) || fd->nFileSizeHigh != 0) {
        r->collect_skipped++;
        return 0;
    }
    if (r->ncollected >= W9X_MAX_COLLECTED) {
        r->collect_truncated = 1;
        return 1;
    }
    strcpy(r->collected[r->ncollected], fd->cFileName);
    r->csize[r->ncollected] = fd->nFileSizeLow;
    r->ncollected++;
    return 0;
}

static void fail(w9x_result *r, const char *state, const char *stage, const char *detail, DWORD code)
{
    r->state = state;
    r->error_stage = stage;
    w9x_sanitize(r->error_detail, detail, sizeof r->error_detail);
    r->error_code = code ? code : W9X_UNSET;
}

/* Validates and deploys. Returns 0 when ready to execute. */
static int prepare(const char *id, w9x_result *r, char *exe, char *run, const LARGE_INTEGER *t_claim)
{
    char p[PATHMAX], q[PATHMAX], work[PATHMAX];
    unsigned long len, size, crc;
    const char *err;
    dir_check dc;
    int i, trunc, rc;
    LARGE_INTEGER t;

    fs_diag_clear();
    if (pathf(p, g_share, "running", id, "job.ini") != 0)
        rc = -1;
    else
        rc = fs_read_small(p, g_text, W9X_INI_MAX_FILE, &len);
    if (rc == -2) {
        fail(r, "rejected", "validate", "job.ini larger than 8192 bytes", 0);
        return -1;
    }
    if (rc != 0) {
        fail(r, "infrastructure_error", "validate", "cannot read job.ini", fs_diag.err);
        return -1;
    }
    if (w9x_job_parse(&g_spec, &g_ini, g_text, len, id, &err) != 0) {
        fail(r, "rejected", "validate", err, 0);
        return -1;
    }
    memset(&dc, 0, sizeof dc);
    if (pathf(p, g_share, "running", id, NULL) != 0 || fs_list(p, check_entry, &dc) != 0) {
        fail(r, "infrastructure_error", "validate", "cannot list the job directory", fs_diag.err);
        return -1;
    }
    for (i = 0; i < g_spec.nfiles; i++)
        if (!dc.seen[i])
            dc.bad = 1;
    if (dc.bad) {
        fail(r, "rejected", "validate", "job directory does not match the file list", 0);
        return -1;
    }
    if (pathf(work, g_local, "work", id, NULL) != 0 || pathf(run, g_local, "work", id, "run") != 0 ||
        fs_join(exe, run, g_spec.name[g_spec.exe]) != 0 ||
        w9x_build_cmdline(g_cmdline, sizeof g_cmdline, exe, g_spec.argc, g_spec.arg) < 0) {
        fail(r, "rejected", "validate", "command line or local path too long", 0);
        return -1;
    }
    if (fs_free_kb(g_local) < g_spec.total_size / 1024 + 1 + g_min_free_kb) {
        fail(r, "infrastructure_error", "deploy", "insufficient local disk space", 0);
        return -1;
    }
    if (fs_is_dir(work))
        fs_delete_tree(work, 8);
    if (fs_mkdir(work) != 0 || fs_mkdir(run) != 0) {
        fail(r, "infrastructure_error", "deploy", "cannot create the local work directory", fs_diag.err);
        return -1;
    }
    for (i = 0; i < g_spec.nfiles; i++) {
        if (pathf(p, g_share, "running", id, g_spec.name[i]) != 0 || fs_join(q, run, g_spec.name[i]) != 0) {
            fail(r, "rejected", "validate", "path too long", 0);
            return -1;
        }
        rc = fs_copy(p, q, W9X_MAX_FILE_SIZE, &size, &crc, &trunc);
        if (rc != COPY_OK) {
            fail(r, "infrastructure_error", "deploy", rc == COPY_DST ? "local write failed: "
                 : "share read failed: ", fs_diag.err);
            strcat(r->error_detail, g_spec.name[i]);
            return -1;
        }
        if (trunc || size != g_spec.size[i] || crc != g_spec.crc[i]) {
            fail(r, "rejected", "validate", "size or crc32 mismatch: ", 0);
            strcat(r->error_detail, g_spec.name[i]);
            return -1;
        }
    }
    if (pathf(p, g_local, "work", id, "stdin.txt") != 0 || fs_write_file(p, "", 0) != 0) {
        fail(r, "infrastructure_error", "deploy", "cannot create stdin.txt", fs_diag.err);
        return -1;
    }
    tm_now(&t);
    r->deploy_ms = tm_ms(t_claim, &t);
    if (!pe_check(exe)) {
        fail(r, "failed_to_start", "start", "not a Win32 (PE) executable", 0);
        return -1;
    }
    return 0;
}

static void execute(const char *id, w9x_result *r, const char *exe, const char *run,
                    LARGE_INTEGER *t_end)
{
    char in[PATHMAX], o[PATHMAX], e[PATHMAX];
    LARGE_INTEGER t0, hb0;
    HANDLE h;
    DWORD code = 0, err, w;
    int timed_out = 0;
    unsigned long limit = g_spec.timeout_s * 1000UL;

    pathf(in, g_local, "work", id, "stdin.txt");
    pathf(o, g_local, "work", id, "stdout.txt");
    pathf(e, g_local, "work", id, "stderr.txt");
    log3(id, ": starting ", g_cmdline);
    tm_now(&t0);
    h = proc_start(exe, g_cmdline, run, in, o, e, &err);
    if (h == NULL) {
        tm_now(t_end);
        fail(r, "failed_to_start", "start", "CreateProcessA failed", err);
        return;
    }
    r->exec_unc_ms = 0;
    for (;;) {
        w = WaitForSingleObject(h, WAIT_SLICE_MS);
        if (w == WAIT_OBJECT_0) {
            tm_now(t_end);
            break;
        }
        tm_now(&hb0);
        if (!timed_out && tm_ms(&t0, &hb0) >= limit) {
            log3(id, ": timeout, terminating", "");
            timed_out = 1;
        }
        if (timed_out)                /* repeat until the handle is signalled */
            TerminateProcess(h, 0xFFFFFFFFUL);
        heartbeat(0);
        if (WaitForSingleObject(h, 0) == WAIT_OBJECT_0) {
            tm_now(t_end);
            r->exec_unc_ms = tm_ms(&hb0, t_end);
            break;
        }
    }
    GetExitCodeProcess(h, &code);
    CloseHandle(h);
    r->exec_ms = tm_ms(&t0, t_end);
    tm_ticks(&t0, t_end, r->exec_ticks);
    if (timed_out) {
        r->state = "timed_out";
    } else {
        r->state = "completed";
        r->exit_code = code;
    }
}

static void run_job(const char *id)
{
    char src[PATHMAX], dst[PATHMAX], exe[PATHMAX], run[PATHMAX];
    LARGE_INTEGER t_claim, t_end;
    w9x_result *r = &g_res;

    tm_now(&t_claim);
    if (pathf(src, g_share, "jobs", id, NULL) != 0 || pathf(dst, g_share, "running", id, NULL) != 0)
        return;
    fs_diag_clear();
    if (fs_move(src, dst) != 0) {
        int in_run = fs_is_dir(dst), in_jobs = fs_is_dir(src);
        if (in_jobs && !in_run) {
            log_fs(id, "claim (will retry)");
            return;
        }
        log_fs(id, "claim");
        log3(id, ": claim ambiguous; not executed, recovery will report it", "");
        g_need_recovery = 1;
        return;
    }
    strcpy(g_job, id);
    g_state = "busy";
    heartbeat(1);
    log3(id, ": claimed", "");

    w9x_result_init(r, id, g_instance);
    r->timing_source = tm_qpc ? "qpc" : "tick";
    r->timer_hz = tm_hz;
    now_text(r->start_local);
    if (prepare(id, r, exe, run, &t_claim) == 0) {
        execute(id, r, exe, run, &t_end);
        if (g_spec.ncollect > 0 && fs_list(run, collect_entry, r) != 0 && r->error_stage[0] == '\0') {
            r->error_stage = "collect";
            strcpy(r->error_detail, "cannot list the working directory");
        }
    } else {
        tm_now(&t_end);
        log3(id, ": not executed: ", r->error_detail);
        if (fs_diag.op != NULL)
            log_fs(id, "preparation");
    }
    now_text(r->end_local);
    publish(id, r, &t_claim, &t_end);
    g_job[0] = '\0';
    g_state = "idle";
}

/* ------------------------------------------------------------------ */
/* polling and local work directory retention                          */

typedef struct {
    char best[W9X_JOB_ID_LEN + 1];
    const char *jobs;
} pick_ctx;

static int pick_entry(void *vctx, const WIN32_FIND_DATAA *fd)
{
    pick_ctx *c = (pick_ctx *)vctx;
    char p[PATHMAX];
    if (!(fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || !w9x_valid_job_id(fd->cFileName))
        return 0;
    if (c->best[0] != '\0' && strcmp(fd->cFileName, c->best) >= 0)
        return 0;
    if (pathf(p, c->jobs, fd->cFileName, "job.ini", NULL) == 0 && fs_is_file(p))
        strcpy(c->best, fd->cFileName);
    return 0;
}

static int prune_entry(void *vctx, const WIN32_FIND_DATAA *fd)
{
    id_list *l = (id_list *)vctx;
    int k, newest = 0;
    if (!(fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) || !w9x_valid_job_id(fd->cFileName))
        return 0;
    l->total++;
    if (l->n < 64) {
        strcpy(l->id[l->n++], fd->cFileName);
        return 0;
    }
    /* keep the 64 oldest: replace the newest kept entry if this one is older */
    for (k = 1; k < 64; k++)
        if (strcmp(l->id[k], l->id[newest]) > 0)
            newest = k;
    if (strcmp(fd->cFileName, l->id[newest]) < 0)
        strcpy(l->id[newest], fd->cFileName);
    return 0;
}

static void prune_work(void)
{
    char dir[PATHMAX], p[PATHMAX], tmp[W9X_JOB_ID_LEN + 1];
    int i, k, ndel;
    g_ids.n = 0;
    g_ids.total = 0;
    if (fs_join(dir, g_local, "work") != 0 || fs_list(dir, prune_entry, &g_ids) != 0)
        return;
    for (i = 1; i < g_ids.n; i++)                 /* sort ascending (oldest first) */
        for (k = i; k > 0 && strcmp(g_ids.id[k - 1], g_ids.id[k]) > 0; k--) {
            strcpy(tmp, g_ids.id[k]);
            strcpy(g_ids.id[k], g_ids.id[k - 1]);
            strcpy(g_ids.id[k - 1], tmp);
        }
    ndel = g_ids.total - (int)g_work_keep;       /* g_ids holds the oldest */
    if (ndel > g_ids.n)
        ndel = g_ids.n;
    for (i = 0; i < ndel; i++)
        if (fs_join(p, dir, g_ids.id[i]) == 0 && fs_delete_tree(p, 8) != 0)
            log3("could not delete work directory ", g_ids.id[i], "");
}

static void poll_once(void)
{
    pick_ctx c;
    char jobs[PATHMAX];

    fs_diag_clear();
    if (check_root() != 0) {
        if (g_root_ok) {
            log3("share root not usable: ", g_detail, "");
            if (fs_diag.op != NULL)
                log_fs("poll", "root check");
        }
        g_root_ok = 0;
        g_state = "error";
        return;
    }
    if (!g_root_ok)
        log3("share root valid", "", "");
    g_root_ok = 1;
    if (strcmp(g_state, "error") == 0) {
        g_state = "idle";
        g_detail[0] = '\0';
        heartbeat(1);
    }
    if (g_need_recovery) {
        if (recover() != 0) {
            log3("recovery incomplete, retrying at the next poll", "", "");
            return;
        }
        g_need_recovery = 0;
    }
    c.best[0] = '\0';
    if (fs_join(jobs, g_share, "jobs") != 0)
        return;
    c.jobs = jobs;
    fs_diag_clear();
    if (fs_list(jobs, pick_entry, &c) != 0) {
        log_fs("poll", "listing jobs");
        return;
    }
    if (c.best[0] != '\0') {
        run_job(c.best);
        prune_work();
    }
}

static BOOL WINAPI on_ctrl(DWORD type)
{
    (void)type;
    g_stop = 1;
    return TRUE;
}

int main(int argc, char **argv)
{
    char path[PATHMAX];
    HANDLE lock;
    DWORD last_poll, now, size;
    LARGE_INTEGER t;
    unsigned long mix[3];

    if (argc > 1 && (strcmp(argv[1], "-v") == 0 || strcmp(argv[1], "/v") == 0)) {
        out(notice);
        return 0;
    }
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    if (set_local_root(argc > 1 ? argv[1] : "C:\\W9XRUNNER") != 0 || !fs_is_dir(g_local)) {
        out("W9xRunner: local root must be an existing directory X:\\NAME\r\n");
        return 2;
    }
    if (fs_join(path, g_local, "runner.lck") != 0)
        return 2;
    lock = CreateFileA(path, GENERIC_WRITE, 0, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (lock == INVALID_HANDLE_VALUE) {
        out("W9xRunner: another runner is already using this local root\r\n");
        return 2;
    }
    if (fs_join(path, g_local, "runner.log") == 0) {
        HANDLE h = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                               FILE_ATTRIBUTE_NORMAL, NULL);
        if (h != INVALID_HANDLE_VALUE) {
            size = GetFileSize(h, NULL);
            CloseHandle(h);
            if (size != 0xFFFFFFFFUL && size > 256UL * 1024UL)
                fs_write_file(path, "", 0);
        }
    }
    log3("W9xRunner " W9X_VERSION " starting, local root ", g_local, "");
    if (load_config() != 0)
        return 2;
    size = sizeof g_computer;                    /* D-033: read once, never changes */
    if (!GetComputerNameA(g_computer, &size))
        g_computer[0] = '\0';
    tm_init();
    tm_now(&t);
    mix[0] = (unsigned long)t.LowPart;
    mix[1] = GetTickCount();
    mix[2] = GetCurrentProcessId();
    w9x_hex8(w9x_crc32(0, (const unsigned char *)mix, sizeof mix), g_instance);
    g_max_exe_path = (unsigned long)strlen(g_local) + 6 + W9X_JOB_ID_LEN + 5 + 2;
    if (fs_join(path, g_local, "work") != 0 || fs_mkdir(path) != 0) {
        log3("cannot create ", g_local, "\\work");
        return 2;
    }
    SetConsoleCtrlHandler(on_ctrl, TRUE);
    log3("instance ", g_instance, tm_qpc ? ", timer qpc" : ", timer tick");
    log3("share root ", g_base, g_root_dir[0] != '\0' ? ", nested root" : ", share-level root");
    log3("operational root ", g_share, "");
    log3("computer name ", g_computer[0] != '\0' ? g_computer : "(unavailable)", "");

    while (!g_stop && check_root() != 0) {
        log3("share root not usable: ", g_detail, "; waiting");
        Sleep(g_poll_ms);
    }
    if (g_stop)
        return 0;
    if (other_runner_active()) {
        log3("another runner is active on this root; exiting", "", "");
        return 3;
    }
    g_root_ok = 1;
    g_detail[0] = '\0';
    g_state = "idle";
    heartbeat(1);
    last_poll = GetTickCount() - g_poll_ms;
    while (!g_stop) {
        now = GetTickCount();
        if (now - last_poll >= g_poll_ms) {
            last_poll = now;
            poll_once();
        }
        heartbeat(0);
        now = GetTickCount() - last_poll;
        Sleep(now >= g_poll_ms ? 0 : (g_poll_ms - now < 1000 ? g_poll_ms - now : 1000));
    }
    g_state = "stopping";
    heartbeat(1);
    log3("stopped", "", "");
    CloseHandle(lock);
    return 0;
}
