/* W9xRunner - INI subset (PROTOCOL.md section 5), parser and writer. C89. */
#include <string.h>
#include "w9x.h"

static int valid_key(const char *k)
{
    int i;
    if (k[0] < 'a' || k[0] > 'z')
        return 0;
    for (i = 1; k[i] != '\0'; i++) {
        char c = k[i];
        if (i >= 32)
            return 0;
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'))
            return 0;
    }
    return 1;
}

static int valid_section(const char *s)
{
    int i;
    if (s[0] == '\0')
        return 0;
    for (i = 0; s[i] != '\0'; i++) {
        char c = s[i];
        if (i >= 32)
            return 0;
        if (!((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-'))
            return 0;
    }
    return 1;
}

static int fail(w9x_ini *d, const char *msg, int line)
{
    d->err = msg;
    d->err_line = line;
    return -1;
}

int w9x_ini_parse(w9x_ini *d, const char *data, unsigned long len)
{
    unsigned long i, start;
    int line = 0, k;
    const char *section = NULL;
    const char *secs[16];

    d->n = 0;
    d->nsec = 0;
    d->first_section = NULL;
    d->err = NULL;
    d->err_line = 0;
    if (len > W9X_INI_MAX_FILE)
        return fail(d, "file too large", 0);
    memcpy(d->buf, data, (size_t)len);
    d->buf[len] = '\0';

    start = 0;
    while (start < len) {
        char *s;
        unsigned long end = start, ll;

        line++;
        while (end < len && d->buf[end] != '\n')
            end++;
        ll = end - start;
        if (ll > 0 && d->buf[end - 1] == '\r' && end < len)
            ll--;                                   /* CRLF */
        else if (ll > 0 && d->buf[end - 1] == '\r')
            return fail(d, "CR without LF", line);
        for (i = start; i < start + ll; i++) {
            unsigned char c = (unsigned char)d->buf[i];
            if (c < 0x20 || c > 0x7E)
                return fail(d, "invalid byte", line);
        }
        if (ll > W9X_INI_MAX_LINE)
            return fail(d, "line too long", line);
        s = d->buf + start;
        s[ll] = '\0';
        start = end + 1;

        if (ll == 0 || s[0] == ';')
            continue;
        if (s[0] == ' ')
            return fail(d, "leading space", line);
        if (s[0] == '[') {
            if (s[ll - 1] != ']')
                return fail(d, "bad section header", line);
            s[ll - 1] = '\0';
            if (!valid_section(s + 1))
                return fail(d, "bad section name", line);
            for (k = 0; k < d->nsec; k++)
                if (strcmp(secs[k], s + 1) == 0)
                    return fail(d, "duplicate section", line);
            if (d->nsec >= 16)
                return fail(d, "too many sections", line);
            section = s + 1;
            secs[d->nsec] = section;
            if (d->nsec == 0)
                d->first_section = section;
            d->nsec++;
            continue;
        } else {
            char *eq = strchr(s, '=');
            if (eq == NULL)
                return fail(d, "missing '='", line);
            if (section == NULL)
                return fail(d, "key before section", line);
            *eq = '\0';
            if (!valid_key(s))
                return fail(d, "bad key", line);
            if (strlen(eq + 1) > W9X_INI_MAX_VALUE)
                return fail(d, "value too long", line);
            for (k = 0; k < d->n; k++)
                if (d->e[k].section == section && strcmp(d->e[k].key, s) == 0)
                    return fail(d, "duplicate key", line);
            if (d->n >= W9X_INI_MAX_KEYS)
                return fail(d, "too many keys", line);
            d->e[d->n].section = section;
            d->e[d->n].key = s;
            d->e[d->n].value = eq + 1;
            d->n++;
        }
    }
    return 0;
}

const char *w9x_ini_get(const w9x_ini *d, const char *section, const char *key)
{
    int k;
    for (k = 0; k < d->n; k++)
        if (strcmp(d->e[k].section, section) == 0 && strcmp(d->e[k].key, key) == 0)
            return d->e[k].value;
    return NULL;
}

int w9x_parse_uint(const char *s, unsigned long max, unsigned long *out)
{
    unsigned long v = 0;
    int i;
    if (s == NULL || s[0] == '\0' || (s[0] == '0' && s[1] != '\0'))
        return -1;
    for (i = 0; s[i] != '\0'; i++) {
        unsigned d;
        if (s[i] < '0' || s[i] > '9' || i >= 10)
            return -1;
        d = (unsigned)(s[i] - '0');
        if (d > max || v > (max - d) / 10)
            return -1;
        v = v * 10 + d;
    }
    *out = v;
    return 0;
}

int w9x_check_protocol(const char *s)
{
    const char *dot;
    char major[11];
    unsigned long m, n;
    if (s == NULL || (dot = strchr(s, '.')) == NULL || dot - s > 10 || dot == s)
        return -1;
    memcpy(major, s, (size_t)(dot - s));
    major[dot - s] = '\0';
    if (w9x_parse_uint(major, 0xFFFFUL, &m) != 0 ||
        w9x_parse_uint(dot + 1, 0xFFFFUL, &n) != 0)
        return -1;
    return m == 1 ? 0 : -1;
}

void w9x_buf_init(w9x_buf *b, char *mem, unsigned long cap)
{
    b->p = mem;
    b->len = 0;
    b->cap = cap;
    b->overflow = 0;
}

void w9x_buf_str(w9x_buf *b, const char *s)
{
    unsigned long n = (unsigned long)strlen(s);
    if (b->overflow || n > b->cap - b->len) {
        b->overflow = 1;
        return;
    }
    memcpy(b->p + b->len, s, (size_t)n);
    b->len += n;
}

void w9x_buf_line(w9x_buf *b, const char *s)
{
    w9x_buf_str(b, s);
    w9x_buf_str(b, "\r\n");
}

void w9x_sanitize(char *dst, const char *src, unsigned cap)
{
    unsigned i;
    for (i = 0; i + 1 < cap && src[i] != '\0'; i++)
        dst[i] = (src[i] >= 0x20 && src[i] <= 0x7E) ? src[i] : '?';
    dst[i] = '\0';
}

void w9x_buf_kv(w9x_buf *b, const char *key, const char *value)
{
    char v[W9X_INI_MAX_VALUE + 1];
    w9x_sanitize(v, value, sizeof v);
    w9x_buf_str(b, key);
    w9x_buf_str(b, "=");
    w9x_buf_line(b, v);
}

void w9x_utoa(unsigned long v, char *out)
{
    char tmp[11];
    int n = 0, i;
    v &= 0xFFFFFFFFUL;
    do {
        tmp[n++] = (char)('0' + v % 10);
        v /= 10;
    } while (v != 0);
    for (i = 0; i < n; i++)
        out[i] = tmp[n - 1 - i];
    out[n] = '\0';
}

void w9x_hex8(unsigned long v, char *out)
{
    static const char hx[] = "0123456789abcdef";
    int i;
    for (i = 7; i >= 0; i--) {
        out[i] = hx[v & 0xF];
        v >>= 4;
    }
    out[8] = '\0';
}

void w9x_buf_ku(w9x_buf *b, const char *key, unsigned long v)
{
    char t[11];
    w9x_utoa(v, t);
    w9x_buf_kv(b, key, t);
}

void w9x_buf_kopt(w9x_buf *b, const char *key, unsigned long v)
{
    if (v == W9X_UNSET)
        w9x_buf_kv(b, key, "");
    else
        w9x_buf_ku(b, key, v);
}

void w9x_buf_kx(w9x_buf *b, const char *key, unsigned long v)
{
    char t[9];
    w9x_hex8(v, t);
    w9x_buf_kv(b, key, t);
}
