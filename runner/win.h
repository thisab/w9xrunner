/* W9xRunner - Win32 layer (fs.c, proc.c, main.c). Windows 95 API surface,
 * ANSI functions only, KERNEL32.DLL only. */
#ifndef W9X_WIN_H
#define W9X_WIN_H

#include <windows.h>
#include "w9x.h"

#define PATHMAX MAX_PATH

/* ---- fs.c ---- */
#define FS_NO_ATTR 0xFFFFFFFFUL    /* GetFileAttributesA failure: no such entry */

/* The last failed filesystem operation (fs.c). op is NULL if none was
 * recorded since fs_diag_clear(). err is GetLastError() captured right after
 * the failing call (0 for short reads and writes). For MoveFileA, a_attr and
 * b_attr hold the attributes of source and destination after the failure. */
typedef struct {
    const char *op;
    char a[PATHMAX];
    char b[PATHMAX];
    DWORD err;
    DWORD a_attr, b_attr;
} fs_diag_t;
extern fs_diag_t fs_diag;
void fs_diag_clear(void);

int fs_join(char *out, const char *a, const char *b);   /* a\b; -1 if too long */
int fs_is_dir(const char *p);
int fs_is_file(const char *p);
/* 0 ok; -1 missing or unreadable; -2 larger than cap */
int fs_read_small(const char *p, char *buf, unsigned long cap, unsigned long *len);
int fs_write_file(const char *p, const char *data, unsigned long len);
int fs_mkdir(const char *p);           /* 0 if created or already a directory */
/* MoveFileA; on failure, checks whether the move happened anyway (lost reply). */
int fs_move(const char *from, const char *to);

#define COPY_OK        0
#define COPY_SRC_OPEN (-1)   /* source could not be opened: nothing written */
#define COPY_SRC      (-2)   /* source read failed after the target was created */
#define COPY_DST      (-3)   /* target could not be created or written */
/* Copies at most max bytes; *truncated is set if the source was longer. */
int fs_copy(const char *src, const char *dst, unsigned long max,
            unsigned long *size, unsigned long *crc, int *truncated);

typedef int (*fs_visit)(void *ctx, const WIN32_FIND_DATAA *fd);
/* Calls cb for every entry except . and ..; cb returns nonzero to stop.
 * Returns -1 if the directory cannot be listed. */
int fs_list(const char *dir, fs_visit cb, void *ctx);
/* Local work directories only: bounded recursive delete. */
int fs_delete_tree(const char *p, int depth);
unsigned long fs_free_kb(const char *path);

/* ---- proc.c ---- */
extern int tm_qpc;
extern unsigned long tm_hz;
void tm_init(void);
void tm_now(LARGE_INTEGER *t);
unsigned long tm_ms(const LARGE_INTEGER *a, const LARGE_INTEGER *b);
void tm_ticks(const LARGE_INTEGER *a, const LARGE_INTEGER *b, char *out);   /* decimal */
int pe_check(const char *path);        /* 1 if MZ + PE\0\0 */
/* Starts the process with redirected standard handles. NULL on failure
 * (*err = GetLastError()). */
HANDLE proc_start(const char *app, char *cmdline, const char *cwd, const char *in,
                  const char *out, const char *errf, DWORD *err);

#endif
