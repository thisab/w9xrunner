/* W9xRunner - contained file operations (Win32, Windows 95 API).
 *
 * Every failing Win32 call is recorded in fs_diag: the operation, the
 * path(s) and GetLastError() captured immediately after the call, before
 * any cleanup call (CloseHandle, FindClose, GetFileAttributesA) can
 * overwrite it. Callers clear fs_diag before a step and log it on failure. */
#include <string.h>
#include "win.h"

static char copybuf[32768];

fs_diag_t fs_diag;

void fs_diag_clear(void)
{
    fs_diag.op = NULL;
    fs_diag.err = 0;
    fs_diag.a[0] = fs_diag.b[0] = '\0';
    fs_diag.a_attr = fs_diag.b_attr = FS_NO_ATTR;
}

/* err must be the value GetLastError() returned right after the call */
static void diag(const char *op, const char *a, const char *b, DWORD err)
{
    fs_diag.op = op;
    fs_diag.err = err;
    fs_diag.a[0] = fs_diag.b[0] = '\0';
    if (a != NULL && strlen(a) < sizeof fs_diag.a)
        strcpy(fs_diag.a, a);
    if (b != NULL && strlen(b) < sizeof fs_diag.b)
        strcpy(fs_diag.b, b);
    fs_diag.a_attr = fs_diag.b_attr = FS_NO_ATTR;
}

int fs_join(char *out, const char *a, const char *b)
{
    size_t la = strlen(a), lb = strlen(b);
    if (la + 1 + lb >= PATHMAX)
        return -1;
    memcpy(out, a, la);
    out[la] = '\\';
    memcpy(out + la + 1, b, lb + 1);
    return 0;
}

int fs_is_dir(const char *p)
{
    DWORD a = GetFileAttributesA(p);
    return a != FS_NO_ATTR && (a & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

int fs_is_file(const char *p)
{
    DWORD a = GetFileAttributesA(p);
    return a != FS_NO_ATTR && (a & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

int fs_read_small(const char *p, char *buf, unsigned long cap, unsigned long *len)
{
    HANDLE h;
    DWORD got = 0, size;
    int rc = 0;
    *len = 0;
    h = CreateFileA(p, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                    OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        diag("CreateFileA(read)", p, NULL, GetLastError());
        return -1;
    }
    size = GetFileSize(h, NULL);
    if (size == 0xFFFFFFFFUL) {
        diag("GetFileSize", p, NULL, GetLastError());
        rc = -1;
    } else if (size > cap) {
        rc = -2;
    } else if (!ReadFile(h, buf, size, &got, NULL)) {
        diag("ReadFile", p, NULL, GetLastError());
        rc = -1;
    } else if (got != size) {
        diag("ReadFile(short)", p, NULL, 0);
        rc = -1;
    }
    CloseHandle(h);
    *len = got;
    return rc;
}

int fs_write_file(const char *p, const char *data, unsigned long len)
{
    HANDLE h;
    DWORD put = 0;
    int rc = 0;
    h = CreateFileA(p, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        diag("CreateFileA(write)", p, NULL, GetLastError());
        return -1;
    }
    if (len != 0 && !WriteFile(h, data, len, &put, NULL)) {
        diag("WriteFile", p, NULL, GetLastError());
        rc = -1;
    } else if (put != len) {
        diag("WriteFile(short)", p, NULL, 0);
        rc = -1;
    }
    if (!CloseHandle(h) && rc == 0) {
        diag("CloseHandle(write)", p, NULL, GetLastError());
        rc = -1;
    }
    return rc;
}

int fs_mkdir(const char *p)
{
    DWORD err;
    if (CreateDirectoryA(p, NULL))
        return 0;
    err = GetLastError();
    if (fs_is_dir(p))
        return 0;
    diag("CreateDirectoryA", p, NULL, err);
    return -1;
}

int fs_move(const char *from, const char *to)
{
    DWORD err, fa, ta;
    if (MoveFileA(from, to))
        return 0;
    err = GetLastError();
    fa = GetFileAttributesA(from);
    ta = GetFileAttributesA(to);
    if (fa == FS_NO_ATTR && ta != FS_NO_ATTR)
        return 0;               /* the move happened; only the reply was lost */
    diag("MoveFileA", from, to, err);
    fs_diag.a_attr = fa;
    fs_diag.b_attr = ta;
    return -1;
}

int fs_copy(const char *src, const char *dst, unsigned long max,
            unsigned long *size, unsigned long *crc, int *truncated)
{
    HANDLE in, out;
    DWORD got, put;
    unsigned long total = 0;
    int rc = COPY_OK;

    *size = 0;
    *crc = w9x_crc32(0, NULL, 0);
    *truncated = 0;
    in = CreateFileA(src, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                     FILE_ATTRIBUTE_NORMAL, NULL);
    if (in == INVALID_HANDLE_VALUE) {
        diag("CreateFileA(read)", src, NULL, GetLastError());
        return COPY_SRC_OPEN;
    }
    out = CreateFileA(dst, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (out == INVALID_HANDLE_VALUE) {
        diag("CreateFileA(write)", dst, NULL, GetLastError());
        CloseHandle(in);
        return COPY_DST;
    }
    for (;;) {
        DWORD want = sizeof copybuf;
        if (!ReadFile(in, copybuf, want, &got, NULL)) {
            diag("ReadFile", src, NULL, GetLastError());
            rc = COPY_SRC;
            break;
        }
        if (got == 0)
            break;
        if (got > max - total) {
            got = (DWORD)(max - total);
            *truncated = 1;
        }
        if (got > 0 && !WriteFile(out, copybuf, got, &put, NULL)) {
            diag("WriteFile", dst, NULL, GetLastError());
            rc = COPY_DST;
            break;
        }
        if (got > 0 && put != got) {
            diag("WriteFile(short)", dst, NULL, 0);
            rc = COPY_DST;
            break;
        }
        *crc = w9x_crc32(*crc, (const unsigned char *)copybuf, got);
        total += got;
        if (*truncated)
            break;
    }
    CloseHandle(in);
    if (!CloseHandle(out) && rc == COPY_OK) {
        diag("CloseHandle(write)", dst, NULL, GetLastError());
        rc = COPY_DST;
    }
    *size = total;
    return rc;
}

int fs_list(const char *dir, fs_visit cb, void *ctx)
{
    char pat[PATHMAX];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    DWORD err;
    if (fs_join(pat, dir, "*") != 0) {
        diag("path too long", dir, NULL, 0);
        return -1;
    }
    h = FindFirstFileA(pat, &fd);
    if (h == INVALID_HANDLE_VALUE) {
        err = GetLastError();
        if (err == ERROR_FILE_NOT_FOUND)
            return 0;
        diag("FindFirstFileA", pat, NULL, err);
        return -1;
    }
    do {
        if (strcmp(fd.cFileName, ".") == 0 || strcmp(fd.cFileName, "..") == 0)
            continue;
        if (cb(ctx, &fd)) {
            FindClose(h);
            return 0;
        }
    } while (FindNextFileA(h, &fd));
    /* anything but the normal end of the listing means it is incomplete */
    err = GetLastError();
    FindClose(h);
    if (err == ERROR_NO_MORE_FILES)
        return 0;
    diag("FindNextFileA", pat, NULL, err);
    return -1;
}

typedef struct {
    const char *dir;
    int depth;
    int failed;
} del_ctx;

static int del_one(void *vctx, const WIN32_FIND_DATAA *fd)
{
    del_ctx *c = (del_ctx *)vctx;
    char p[PATHMAX];
    if (fs_join(p, c->dir, fd->cFileName) != 0) {
        c->failed = 1;
        return 0;
    }
    if (fd->dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
        if (fs_delete_tree(p, c->depth - 1) != 0)
            c->failed = 1;
    } else {
        SetFileAttributesA(p, FILE_ATTRIBUTE_NORMAL);
        if (!DeleteFileA(p)) {
            diag("DeleteFileA", p, NULL, GetLastError());
            c->failed = 1;
        }
    }
    return 0;
}

int fs_delete_tree(const char *p, int depth)
{
    del_ctx c;
    if (depth < 0)
        return -1;
    c.dir = p;
    c.depth = depth;
    c.failed = 0;
    if (fs_list(p, del_one, &c) != 0)
        return -1;
    if (!RemoveDirectoryA(p)) {
        diag("RemoveDirectoryA", p, NULL, GetLastError());
        return -1;
    }
    return c.failed ? -1 : 0;
}

unsigned long fs_free_kb(const char *path)
{
    char root[4];
    DWORD spc, bps, freec, total;
    unsigned long cluster;
    root[0] = path[0];
    root[1] = ':';
    root[2] = '\\';
    root[3] = '\0';
    if (!GetDiskFreeSpaceA(root, &spc, &bps, &freec, &total)) {
        diag("GetDiskFreeSpaceA", root, NULL, GetLastError());
        return 0;
    }
    cluster = (unsigned long)spc * bps;
    if (cluster >= 1024) {
        cluster /= 1024;
        if (freec > 0xFFFFFFFFUL / cluster)
            return 0xFFFFFFFFUL;
        return freec * cluster;
    }
    return (unsigned long)(freec / 1024) * cluster;
}
