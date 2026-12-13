/* W9xRunner - names, patterns and matching (PROTOCOL.md section 4). C89. */
#include <string.h>
#include "w9x.h"

static int lower(int c)
{
    return (c >= 'A' && c <= 'Z') ? c - 'A' + 'a' : c;
}

int w9x_eq_ci(const char *a, const char *b)
{
    return w9x_cmp_ci(a, b) == 0;
}

int w9x_cmp_ci(const char *a, const char *b)
{
    for (;; a++, b++) {
        int x = lower((unsigned char)*a), y = lower((unsigned char)*b);
        if (x != y)
            return x < y ? -1 : 1;
        if (x == '\0')
            return 0;
    }
}

static int is_digit(char c) { return c >= '0' && c <= '9'; }
static int is_alnum(char c)
{
    return is_digit(c) || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z');
}

/* YYYYMMDD-HHMMSS-xxxxxxxx */
int w9x_valid_job_id(const char *s)
{
    int i;
    if (strlen(s) != W9X_JOB_ID_LEN)
        return 0;
    for (i = 0; i < W9X_JOB_ID_LEN; i++) {
        char c = s[i];
        if (i == 8 || i == 15) {
            if (c != '-')
                return 0;
        } else if (i < 15) {
            if (!is_digit(c))
                return 0;
        } else if (!is_digit(c) && !(c >= 'a' && c <= 'f')) {
            return 0;
        }
    }
    return 1;
}

int w9x_valid_root_id(const char *s)
{
    size_t i, n = strlen(s);
    if (n < 8 || n > 64)
        return 0;
    for (i = 0; i < n; i++)
        if (!is_digit(s[i]) && !(s[i] >= 'a' && s[i] <= 'z') && s[i] != '-')
            return 0;
    return 1;
}

static const char *const reserved[] = {
    "CON", "PRN", "AUX", "NUL", "CLOCK", "CONFIG", "EMMXXXX0", "XMSXXXX0",
    "SETVERXX", "SCSIMGR", "IFS", NULL
};

static int reserved_base(const char *s)
{
    char base[W9X_MAX_NAME + 1];
    size_t n = 0;
    int i;
    while (s[n] != '\0' && s[n] != '.' && n < W9X_MAX_NAME) {
        base[n] = s[n];
        n++;
    }
    base[n] = '\0';
    for (i = 0; reserved[i] != NULL; i++)
        if (w9x_eq_ci(base, reserved[i]))
            return 1;
    if (n == 4 && base[3] >= '1' && base[3] <= '9') {      /* COM1-9, LPT1-9 */
        base[3] = '\0';
        if (w9x_eq_ci(base, "COM") || w9x_eq_ci(base, "LPT"))
            return 1;
    }
    return 0;
}

/* Common part of names and patterns: length, charset, dots. */
static int shape_ok(const char *s, int wild)
{
    size_t i, n = strlen(s);
    if (n < 1 || n > W9X_MAX_NAME || s[n - 1] == '.' || strstr(s, "..") != NULL)
        return 0;
    for (i = 0; i < n; i++) {
        char c = s[i];
        if (!is_alnum(c) && c != '_' && c != '-' && c != '.' &&
            !(wild && (c == '*' || c == '?')))
            return 0;
    }
    return 1;
}

int w9x_valid_file_name(const char *s)
{
    if (!shape_ok(s, 0))
        return 0;
    if (!is_alnum(s[0]) && s[0] != '_')
        return 0;
    return !reserved_base(s);
}

int w9x_valid_pattern(const char *s)
{
    return shape_ok(s, 1);
}

/* PROTOCOL 2.2: 1-8 of A-Z a-z 0-9 _ -, first a letter or digit, no device
 * name, not a protocol directory. A valid 8.3 name without extension. */
int w9x_valid_root_dir(const char *s)
{
    size_t i, n = strlen(s);
    if (n < 1 || n > W9X_MAX_ROOT_DIR || !is_alnum(s[0]))
        return 0;
    for (i = 1; i < n; i++)
        if (!is_alnum(s[i]) && s[i] != '_' && s[i] != '-')
            return 0;
    if (w9x_eq_ci(s, "jobs") || w9x_eq_ci(s, "running") || w9x_eq_ci(s, "results"))
        return 0;
    return !reserved_base(s);
}

/* PROTOCOL 3: 1-15 characters a Windows 9x computer name may hold. */
int w9x_valid_computer_name(const char *s)
{
    static const char extra[] = "!@#$%^&()-_'{}.~";
    size_t i, n = strlen(s);
    if (n < 1 || n > W9X_MAX_COMPUTER)
        return 0;
    for (i = 0; i < n; i++)
        if (!is_alnum(s[i]) && strchr(extra, s[i]) == NULL)
            return 0;
    return 1;
}

/* '*' any sequence (dots included), '?' one character. Iterative, with one
 * backtracking point, so it runs in O(len(p) * len(n)). */
int w9x_match(const char *p, const char *n)
{
    const char *star = NULL, *mark = NULL;
    while (*n != '\0') {
        if (*p == '*') {
            star = p++;
            mark = n;
        } else if (*p != '\0' && (*p == '?' || lower((unsigned char)*p) == lower((unsigned char)*n))) {
            p++;
            n++;
        } else if (star != NULL) {
            p = star + 1;
            n = ++mark;
        } else {
            return 0;
        }
    }
    while (*p == '*')
        p++;
    return *p == '\0';
}
