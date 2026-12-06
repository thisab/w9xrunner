/* Host-test stand-in for the Win32 subset used by runner/fs.c. Not a
 * Windows API implementation: every function follows a script set by
 * test_fsdiag.c, so that failures and error codes can be injected. */
#ifndef SHIM_WINDOWS_H
#define SHIM_WINDOWS_H

typedef unsigned long DWORD;
typedef int BOOL;
typedef void *HANDLE;
typedef const char *LPCSTR;
typedef struct { DWORD LowPart; long HighPart; } LARGE_INTEGER;
typedef struct {
    DWORD dwFileAttributes;
    DWORD nFileSizeHigh, nFileSizeLow;
    char cFileName[260];
} WIN32_FIND_DATAA;

#define TRUE 1
#define FALSE 0
#define WINAPI
#define MAX_PATH 260
#define INVALID_HANDLE_VALUE ((HANDLE)(unsigned long)-1)   /* LP64 host */
#define FILE_ATTRIBUTE_DIRECTORY 0x10UL
#define FILE_ATTRIBUTE_NORMAL 0x80UL
#define GENERIC_READ 0x80000000UL
#define GENERIC_WRITE 0x40000000UL
#define FILE_SHARE_READ 1UL
#define FILE_SHARE_WRITE 2UL
#define CREATE_ALWAYS 2UL
#define OPEN_EXISTING 3UL
#define ERROR_FILE_NOT_FOUND 2UL
#define ERROR_NO_MORE_FILES 18UL

DWORD GetLastError(void);
DWORD GetFileAttributesA(LPCSTR p);
BOOL SetFileAttributesA(LPCSTR p, DWORD a);
HANDLE CreateFileA(LPCSTR p, DWORD acc, DWORD share, void *sa, DWORD disp, DWORD flags, HANDLE t);
DWORD GetFileSize(HANDLE h, DWORD *hi);
BOOL ReadFile(HANDLE h, void *buf, DWORD n, DWORD *got, void *ov);
BOOL WriteFile(HANDLE h, const void *buf, DWORD n, DWORD *put, void *ov);
BOOL CloseHandle(HANDLE h);
BOOL CreateDirectoryA(LPCSTR p, void *sa);
BOOL MoveFileA(LPCSTR a, LPCSTR b);
HANDLE FindFirstFileA(LPCSTR p, WIN32_FIND_DATAA *fd);
BOOL FindNextFileA(HANDLE h, WIN32_FIND_DATAA *fd);
BOOL FindClose(HANDLE h);
BOOL DeleteFileA(LPCSTR p);
BOOL RemoveDirectoryA(LPCSTR p);
BOOL GetDiskFreeSpaceA(LPCSTR r, DWORD *a, DWORD *b, DWORD *c, DWORD *d);
#endif
