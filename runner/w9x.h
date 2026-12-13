/*
 * W9xRunner - portable core (C89). Parsing, validation and formatting for
 * PROTOCOL.md 1.0. No platform headers: compiled on Linux for the host tests
 * and with OpenWatcom for the runner.
 */
#ifndef W9X_H
#define W9X_H

#include <stddef.h>

#define W9X_VERSION       "0.2.0"
#define W9X_PROTOCOL      "1.0"

/* PROTOCOL.md section 12 */
#define W9X_INI_MAX_FILE  8192
#define W9X_INI_MAX_LINE  512
#define W9X_INI_MAX_VALUE 255
#define W9X_INI_MAX_KEYS  320
#define W9X_MAX_NAME      64
#define W9X_JOB_ID_LEN    24
#define W9X_MAX_ARGS      32
#define W9X_MAX_ARG       255
#define W9X_MAX_CMDLINE   1023
#define W9X_MAX_FILES     64
#define W9X_MAX_FILE_SIZE (16UL * 1024UL * 1024UL)
#define W9X_MAX_JOB_SIZE  (64UL * 1024UL * 1024UL)
#define W9X_MAX_COLLECT   16
#define W9X_MAX_COLLECTED 64
#define W9X_MAX_COLLECTED_SIZE (64UL * 1024UL * 1024UL)
#define W9X_MAX_OUTPUT    (16UL * 1024UL * 1024UL)
#define W9X_MAX_TIMEOUT   86400UL
#define W9X_HEARTBEAT_MS  2000UL
#define W9X_HEARTBEAT_LEN 512
#define W9X_DETAIL_MAX    120
#define W9X_UNSET         0xFFFFFFFFUL  /* "empty" for optional numbers */
#define W9X_MAX_ROOT_DIR  8             /* PROTOCOL 2.2 */
#define W9X_MAX_COMPUTER  15            /* PROTOCOL 3 (NetBIOS name length) */

/* ---- ini.c ---- */

typedef struct {
    const char *section;
    const char *key;
    const char *value;
} w9x_ini_entry;

typedef struct {
    char buf[W9X_INI_MAX_FILE + 1];
    w9x_ini_entry e[W9X_INI_MAX_KEYS];
    int n;              /* entries */
    int nsec;           /* sections */
    const char *first_section;
    const char *err;    /* NULL on success */
    int err_line;
} w9x_ini;

/* Parses data[0..len). Returns 0 on success, -1 with d->err set. */
int w9x_ini_parse(w9x_ini *d, const char *data, unsigned long len);
/* Returns the value or NULL. */
const char *w9x_ini_get(const w9x_ini *d, const char *section, const char *key);
/* Unsigned decimal, no sign or leading zeros, <= max. 0 ok, -1 invalid. */
int w9x_parse_uint(const char *s, unsigned long max, unsigned long *out);
/* "MAJOR.MINOR"; returns 0 if MAJOR == 1. */
int w9x_check_protocol(const char *s);

/* Output buffer for INI files: CRLF lines, overflow is sticky. */
typedef struct {
    char *p;
    unsigned long len, cap;
    int overflow;
} w9x_buf;

void w9x_buf_init(w9x_buf *b, char *mem, unsigned long cap);
void w9x_buf_str(w9x_buf *b, const char *s);
void w9x_buf_line(w9x_buf *b, const char *s);              /* s + CRLF */
void w9x_buf_kv(w9x_buf *b, const char *key, const char *value); /* sanitized */
void w9x_buf_ku(w9x_buf *b, const char *key, unsigned long v);
void w9x_buf_kopt(w9x_buf *b, const char *key, unsigned long v); /* empty if W9X_UNSET */
void w9x_buf_kx(w9x_buf *b, const char *key, unsigned long v);   /* 8 hex digits */
void w9x_utoa(unsigned long v, char *out);   /* out >= 11 bytes */
void w9x_hex8(unsigned long v, char *out);   /* out >= 9 bytes */
/* Copies src to dst (cap includes NUL), replacing bytes outside 0x20-0x7E. */
void w9x_sanitize(char *dst, const char *src, unsigned cap);

/* ---- names.c ---- */

int w9x_valid_job_id(const char *s);
int w9x_valid_root_id(const char *s);
int w9x_valid_file_name(const char *s);
int w9x_valid_pattern(const char *s);
int w9x_valid_root_dir(const char *s);      /* nested root directory name */
int w9x_valid_computer_name(const char *s); /* marker computer= value */
int w9x_match(const char *pattern, const char *name);   /* case-insensitive */
int w9x_eq_ci(const char *a, const char *b);
int w9x_cmp_ci(const char *a, const char *b);

/* ---- crc32.c ---- */

/* zlib-compatible: crc = w9x_crc32(0, NULL, 0); crc = w9x_crc32(crc, p, n) */
unsigned long w9x_crc32(unsigned long crc, const unsigned char *p, unsigned long n);
/* 8 lowercase hex digits -> value. 0 ok, -1 invalid. */
int w9x_parse_hex8(const char *s, unsigned long *out);

/* ---- job.c ---- */

typedef struct {
    char job_id[W9X_JOB_ID_LEN + 1];
    int exe;                                   /* index into name[] */
    int argc;
    char arg[W9X_MAX_ARGS][W9X_MAX_ARG + 1];
    unsigned long timeout_s;
    int nfiles;
    char name[W9X_MAX_FILES][W9X_MAX_NAME + 1];
    unsigned long size[W9X_MAX_FILES];
    unsigned long crc[W9X_MAX_FILES];
    unsigned long total_size;
    int ncollect;
    char collect[W9X_MAX_COLLECT][W9X_MAX_NAME + 1];
} w9x_job;

/* Parses and validates job.ini (sections 4-6). dir_id is the directory name.
 * Returns 0, or -1 with a static message in *err. */
int w9x_job_parse(w9x_job *j, w9x_ini *scratch, const char *data,
                  unsigned long len, const char *dir_id, const char **err);
int w9x_valid_arg(const char *a);
/* "<exe>" args... into out (cap bytes). Returns length, or -1 if invalid or
 * longer than W9X_MAX_CMDLINE. */
int w9x_build_cmdline(char *out, unsigned cap, const char *exe_path,
                      int argc, char (*argv)[W9X_MAX_ARG + 1]);

typedef struct {
    char job_id[W9X_JOB_ID_LEN + 1];
    char instance[9];
    const char *state;           /* completed, failed_to_start, ... */
    unsigned long exit_code;     /* W9X_UNSET unless completed */
    const char *error_stage;     /* "" or stage */
    unsigned long error_code;    /* W9X_UNSET if none */
    char error_detail[W9X_INI_MAX_VALUE + 1];
    const char *timing_source;   /* qpc or tick */
    unsigned long timer_hz;
    unsigned long deploy_ms, exec_ms, collect_ms, total_ms, exec_unc_ms;
    char exec_ticks[24];         /* decimal, "" if not reached */
    char start_local[20], end_local[20];
    unsigned long out_size[2], out_crc[2];
    int out_trunc[2];
    int ncollected;
    char collected[W9X_MAX_COLLECTED][W9X_MAX_NAME + 1];
    unsigned long csize[W9X_MAX_COLLECTED], ccrc[W9X_MAX_COLLECTED];
    int collect_truncated;
    unsigned long collect_skipped;
} w9x_result;

void w9x_result_init(w9x_result *r, const char *job_id, const char *instance);
/* Returns length, or -1 on overflow. */
long w9x_format_result(const w9x_result *r, char *out, unsigned long cap);

/* Parses and checks a root marker (PROTOCOL 3). root_dir is "" for the
 * share-level root. computer is the local computer name ("" if it could not
 * be read), or NULL to check only the syntax of a computer= key. Returns 0, or
 * -1 with a static message of at most W9X_DETAIL_MAX bytes in *err. */
int w9x_marker_check(w9x_ini *d, const char *data, unsigned long len,
                     const char *root_id, const char *root_dir,
                     const char *computer, const char **err);

/* Fills exactly W9X_HEARTBEAT_LEN bytes (PROTOCOL section 11). */
void w9x_format_heartbeat(char *out, const char *instance, unsigned long seq,
                          const char *state, const char *job_id,
                          unsigned long max_exe_path, const char *local_time,
                          const char *detail);
/* Checks the trailing crc32 line and parses. 0 ok, -1 invalid. */
int w9x_heartbeat_parse(w9x_ini *d, const char *data, unsigned long len);

#endif
