/* W9xRunner - CRC-32 (IEEE 802.3, zlib-compatible). C89. */
#include "w9x.h"

static unsigned long table[256];
static int table_ready;

static void make_table(void)
{
    unsigned long c;
    int n, k;
    for (n = 0; n < 256; n++) {
        c = (unsigned long)n;
        for (k = 0; k < 8; k++)
            c = (c & 1) ? 0xEDB88320UL ^ (c >> 1) : c >> 1;
        table[n] = c;
    }
    table_ready = 1;
}

unsigned long w9x_crc32(unsigned long crc, const unsigned char *p, unsigned long n)
{
    if (!table_ready)
        make_table();
    crc = (crc ^ 0xFFFFFFFFUL) & 0xFFFFFFFFUL;
    while (n-- > 0)
        crc = table[(crc ^ *p++) & 0xFF] ^ (crc >> 8);
    return (crc ^ 0xFFFFFFFFUL) & 0xFFFFFFFFUL;
}

int w9x_parse_hex8(const char *s, unsigned long *out)
{
    unsigned long v = 0;
    int i;
    for (i = 0; i < 8; i++) {
        char c = s[i];
        if (c >= '0' && c <= '9')
            v = (v << 4) | (unsigned long)(c - '0');
        else if (c >= 'a' && c <= 'f')
            v = (v << 4) | (unsigned long)(c - 'a' + 10);
        else
            return -1;
    }
    if (s[8] != '\0')
        return -1;
    *out = v;
    return 0;
}
