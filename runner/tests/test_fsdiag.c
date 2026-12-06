/* Host test of runner/fs.c failure diagnostics, against the scripted Win32
 * stand-in in shim/. Checks that fs_diag records the operation, the paths
 * and the error of the failing call, even though later calls (CloseHandle,
 * FindClose, GetFileAttributesA) change the last error. */
#include <stdio.h>
#include <string.h>
#include "../win.h"

/* ---- script ---- */
static DWORD last_error;
static const char *fail_op;      /* name of the call that fails once */
static DWORD fail_err;
static DWORD attr_a = FS_NO_ATTR, attr_b = FS_NO_ATTR;   /* for paths "A" and "B" */
static int find_left;

static char h_read, h_write, h_find;   /* fake handles */

#define CLOBBER 9999UL           /* what any other call leaves in the last error */

static BOOL step(const char *op)
{
    if (fail_op != NULL && strcmp(op, fail_op) == 0) {
        fail_op = NULL;
        last_error = fail_err;
        return FALSE;
    }
    last_error = CLOBBER;
    return TRUE;
}

DWORD GetLastError(void) { return last_error; }
DWORD GetFileAttributesA(LPCSTR p)
{
    last_error = CLOBBER;
    if (strcmp(p, "A") == 0 || strcmp(p, "A\\x") == 0)
        return attr_a;
    if (strcmp(p, "B") == 0)
        return attr_b;
    return FS_NO_ATTR;
}
BOOL SetFileAttributesA(LPCSTR p, DWORD a) { (void)p; (void)a; return step("SetFileAttributesA"); }
HANDLE CreateFileA(LPCSTR p, DWORD acc, DWORD share, void *sa, DWORD disp, DWORD flags, HANDLE t)
{
    (void)p; (void)share; (void)sa; (void)disp; (void)flags; (void)t;
    if (!step(acc == GENERIC_READ ? "CreateFileA(read)" : "CreateFileA(write)"))
        return INVALID_HANDLE_VALUE;
    return acc == GENERIC_READ ? (HANDLE)&h_read : (HANDLE)&h_write;
}
DWORD GetFileSize(HANDLE h, DWORD *hi) { (void)h; (void)hi; return step("GetFileSize") ? 4 : 0xFFFFFFFFUL; }
static int reads;
BOOL ReadFile(HANDLE h, void *buf, DWORD n, DWORD *got, void *ov)
{
    (void)h; (void)ov;
    *got = 0;
    if (!step("ReadFile"))
        return FALSE;
    if (reads++ == 0 && n >= 4) {
        memcpy(buf, "data", 4);
        *got = 4;
    }
    return TRUE;
}
BOOL WriteFile(HANDLE h, const void *buf, DWORD n, DWORD *put, void *ov)
{
    (void)h; (void)buf; (void)ov;
    *put = 0;
    if (!step("WriteFile"))
        return FALSE;
    *put = n;
    return TRUE;
}
BOOL CloseHandle(HANDLE h) { return step(h == (HANDLE)&h_write ? "CloseHandle(write)" : "CloseHandle"); }
BOOL CreateDirectoryA(LPCSTR p, void *sa) { (void)p; (void)sa; return step("CreateDirectoryA"); }
BOOL MoveFileA(LPCSTR a, LPCSTR b) { (void)a; (void)b; return step("MoveFileA"); }
HANDLE FindFirstFileA(LPCSTR p, WIN32_FIND_DATAA *fd)
{
    (void)p;
    if (!step("FindFirstFileA"))
        return INVALID_HANDLE_VALUE;
    strcpy(fd->cFileName, "x");
    fd->dwFileAttributes = FILE_ATTRIBUTE_NORMAL;
    return (HANDLE)&h_find;
}
BOOL FindNextFileA(HANDLE h, WIN32_FIND_DATAA *fd)
{
    (void)h;
    if (find_left-- > 0) {
        strcpy(fd->cFileName, "y");
        last_error = CLOBBER;
        return TRUE;
    }
    if (!step("FindNextFileA"))
        return FALSE;
    last_error = ERROR_NO_MORE_FILES;      /* the normal end of a listing */
    return FALSE;
}
BOOL FindClose(HANDLE h) { (void)h; return step("FindClose"); }
BOOL DeleteFileA(LPCSTR p) { (void)p; return step("DeleteFileA"); }
BOOL RemoveDirectoryA(LPCSTR p) { (void)p; return step("RemoveDirectoryA"); }
BOOL GetDiskFreeSpaceA(LPCSTR r, DWORD *a, DWORD *b, DWORD *c, DWORD *d)
{
    (void)r;
    *a = 8; *b = 512; *c = 100; *d = 200;
    return step("GetDiskFreeSpaceA");
}

/* ---- tests ---- */
static int checks, failures;
static void check(int ok, const char *what, int line)
{
    checks++;
    if (!ok) {
        failures++;
        printf("FAIL line %d: %s\n", line, what);
    }
}
#define CHECK(c) check((c) != 0, #c, __LINE__)

static void arm(const char *op, DWORD err)
{
    fail_op = op;
    fail_err = err;
    reads = 0;
    fs_diag_clear();
}

static int count_visit(void *ctx, const WIN32_FIND_DATAA *fd) { (void)fd; ++*(int *)ctx; return 0; }

int main(void)
{
    char buf[16];
    unsigned long len, size, crc;
    int trunc, n;

    /* MoveFileA: error 5, source still there, destination absent */
    attr_a = FILE_ATTRIBUTE_DIRECTORY;
    attr_b = FS_NO_ATTR;
    arm("MoveFileA", 5);
    CHECK(fs_move("A", "B") == -1);
    CHECK(fs_diag.op != NULL && strcmp(fs_diag.op, "MoveFileA") == 0);
    CHECK(fs_diag.err == 5);
    CHECK(strcmp(fs_diag.a, "A") == 0 && strcmp(fs_diag.b, "B") == 0);
    CHECK(fs_diag.a_attr == FILE_ATTRIBUTE_DIRECTORY && fs_diag.b_attr == FS_NO_ATTR);

    /* MoveFileA failed but the move happened (lost reply): success, nothing recorded */
    attr_a = FS_NO_ATTR;
    attr_b = FILE_ATTRIBUTE_DIRECTORY;
    arm("MoveFileA", 64);
    CHECK(fs_move("A", "B") == 0);
    CHECK(fs_diag.op == NULL);

    /* CreateDirectoryA fails with 3; fs_is_dir runs afterwards */
    attr_a = FS_NO_ATTR;
    arm("CreateDirectoryA", 3);
    CHECK(fs_mkdir("A") == -1 && fs_diag.err == 3 && strcmp(fs_diag.op, "CreateDirectoryA") == 0);
    /* already a directory: success */
    attr_a = FILE_ATTRIBUTE_DIRECTORY;
    arm("CreateDirectoryA", 183);
    CHECK(fs_mkdir("A") == 0 && fs_diag.op == NULL);

    /* copy: ReadFile fails with 59, then both CloseHandle calls succeed */
    arm("ReadFile", 59);
    CHECK(fs_copy("S", "D", 100, &size, &crc, &trunc) == COPY_SRC);
    CHECK(fs_diag.err == 59 && strcmp(fs_diag.op, "ReadFile") == 0 && strcmp(fs_diag.a, "S") == 0);
    /* copy: target CloseHandle fails with 64 */
    arm("CloseHandle(write)", 64);
    CHECK(fs_copy("S", "D", 100, &size, &crc, &trunc) == COPY_DST);
    CHECK(fs_diag.err == 64 && strcmp(fs_diag.op, "CloseHandle(write)") == 0 && strcmp(fs_diag.a, "D") == 0);
    /* copy: source open fails with 32 */
    arm("CreateFileA(read)", 32);
    CHECK(fs_copy("S", "D", 100, &size, &crc, &trunc) == COPY_SRC_OPEN && fs_diag.err == 32);
    /* copy: success records nothing */
    arm(NULL, 0);
    CHECK(fs_copy("S", "D", 100, &size, &crc, &trunc) == COPY_OK && size == 4 && fs_diag.op == NULL);

    /* write: WriteFile fails with 112, then CloseHandle succeeds */
    arm("WriteFile", 112);
    CHECK(fs_write_file("W", "abc", 3) == -1 && fs_diag.err == 112 && strcmp(fs_diag.a, "W") == 0);

    /* read: open fails with 32 (sharing violation) */
    arm("CreateFileA(read)", 32);
    CHECK(fs_read_small("R", buf, sizeof buf, &len) == -1 && fs_diag.err == 32);
    arm(NULL, 0);
    CHECK(fs_read_small("R", buf, sizeof buf, &len) == 0 && len == 4 && fs_diag.op == NULL);

    /* listing: normal end, then FindNextFileA failing with 64 before FindClose */
    n = 0;
    find_left = 2;
    arm(NULL, 0);
    CHECK(fs_list("L", count_visit, &n) == 0 && n == 3 && fs_diag.op == NULL);
    n = 0;
    find_left = 1;
    arm("FindNextFileA", 64);
    CHECK(fs_list("L", count_visit, &n) == -1);
    CHECK(fs_diag.err == 64 && strcmp(fs_diag.op, "FindNextFileA") == 0 && strcmp(fs_diag.a, "L\\*") == 0);
    arm("FindFirstFileA", 53);
    CHECK(fs_list("L", count_visit, &n) == -1 && fs_diag.err == 53);
    arm("FindFirstFileA", ERROR_FILE_NOT_FOUND);
    CHECK(fs_list("L", count_visit, &n) == 0 && fs_diag.op == NULL);

    /* bounded delete: RemoveDirectoryA fails with 145 */
    find_left = 0;
    arm("RemoveDirectoryA", 145);
    CHECK(fs_delete_tree("A", 2) == -1 && fs_diag.err == 145 && strcmp(fs_diag.op, "RemoveDirectoryA") == 0);

    printf("test_fsdiag: %d checks, %d failures\n", checks, failures);
    return failures ? 1 : 0;
}
