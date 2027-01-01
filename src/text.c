/*
 * Text that came from somewhere else: window titles, names, what a program
 * sent. It can be cut off in the middle of a character or not be UTF-8 at
 * all, and it ends up in JSON (which must be) and in small fixed buffers.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

/* How many bytes the character at `s` takes, or 0 if it is not one. */
static size_t utf8_length(const char *s) {
	const unsigned char *p = (const unsigned char *)s;
	size_t want;
	uint32_t ch;
	if (p[0] < 0x80) {
		return 1;
	} else if (p[0] >= 0xc2 && p[0] <= 0xdf) {
		want = 2;
		ch = p[0] & 0x1f;
	} else if (p[0] >= 0xe0 && p[0] <= 0xef) {
		want = 3;
		ch = p[0] & 0x0f;
	} else if (p[0] >= 0xf0 && p[0] <= 0xf4) {
		want = 4;
		ch = p[0] & 0x07;
	} else {
		return 0;
	}
	for (size_t i = 1; i < want; i++) {
		if ((p[i] & 0xc0) != 0x80) { // (also stops at the end)
			return 0;
		}
		ch = ch << 6 | (p[i] & 0x3f);
	}
	if ((want == 3 && ch < 0x800) || (want == 4 && (ch < 0x10000 || ch > 0x10ffff)) ||
			(ch >= 0xd800 && ch <= 0xdfff)) {
		return 0;
	}
	return want;
}

/* A JSON string, quotes and all. What is not text comes out as U+FFFD. */
void qoo_json_string(FILE *out, const char *s) {
	fputc('"', out);
	while (s && *s) {
		size_t len = utf8_length(s);
		unsigned char c = (unsigned char)*s;
		if (len == 0) {
			fputs("\xef\xbf\xbd", out);
			len = 1;
		} else if (c == '"' || c == '\\') {
			fprintf(out, "\\%c", c);
		} else if (c == '\n') {
			fputs("\\n", out);
		} else if (c < 0x20 || c == 0x7f) {
			fprintf(out, "\\u%04x", c);
		} else {
			fwrite(s, 1, len, out);
		}
		s += len;
	}
	fputc('"', out);
}

/* Copy as much of `from` as fits, whole characters only. */
void qoo_text_copy(char *to, size_t size, const char *from) {
	size_t n = 0;
	while (from && *from) {
		size_t len = utf8_length(from);
		if (len == 0) {
			from++; // (not text: left out)
			continue;
		}
		if (n + len + 1 > size) {
			break;
		}
		memcpy(to + n, from, len);
		n += len;
		from += len;
	}
	if (size > 0) {
		to[n] = '\0';
	}
}

/* What somebody else has written stays on its own line, in its own quotation marks,
 * and the way round it is read. */
void qoo_text_line(char *to, size_t size, const char *from) {
	qoo_text_copy(to, size, from);
	unsigned char *s = (unsigned char *)to;
	for (; *s; s++) {
		if (*s < 32 || *s == 127) {
			*s = ' ';
		} else if (s[0] == 0xc2 && ((s[1] >= 0x80 && s[1] <= 0xa0) || s[1] == 0xad)) {
			memset(s, ' ', 2);
		} else if (s[0] == 0xe2 && s[1] == 0x80 && s[2] >= 0x9c && s[2] <= 0x9f) {
			memcpy(s, " \" ", 3);
		} else if ((s[0] == 0xe2 && ((s[1] == 0x80 && s[2] >= 0x80 && s[2] <= 0x8f) ||
				(s[1] == 0x80 && s[2] >= 0xa8 && s[2] <= 0xaf) ||
				(s[1] == 0x81 && s[2] >= 0x9f && s[2] <= 0xaf))) ||
				(s[0] == 0xef && s[1] == 0xbb && s[2] == 0xbf)) { // (nor is it empty space)
			memset(s, ' ', 3);
		}
	}
}

/* Read a number somebody typed or sent. Not "nan", not "inf", and nothing
 * so large that arithmetic with it goes wrong. */
bool qoo_number(const char *word, double *value) {
	char *end;
	double v = strtod(word, &end);
	if (end == word || *end || !isfinite(v) || fabs(v) > 1e6) {
		return false;
	}
	*value = v;
	return true;
}
