/*
 * JSX to plain JavaScript: <Row gap={8}>…</Row> becomes $h(Row,{gap:(8)},…). Lines stay
 * where they were, so what the engine says of an error is true of the file.
 *
 * It is no parser of JavaScript. It goes along it and has to know one thing, whether a
 * `<` (or a `/`) begins something or stands between two values, and that is told by what
 * was before it.
 */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "rt.h"

struct jsx {
	const char *all, *s; // the whole of it, and where we are
	struct str out, *error;
	bool failed;
	bool value; // what came last was a value (so `<` is "less than")
	int depth;
};

static void element(struct jsx *j);

static void fail(struct jsx *j, const char *at, const char *what) {
	if (j->failed) return;
	j->failed = true;
	int line = 1;
	for (const char *p = j->all; p < at; p++) line += *p == '\n';
	str_fmt(j->error, "line %d: %s", line, what);
}

static void copy(struct jsx *j, size_t n) {
	str_add(&j->out, j->s, n);
	j->s += n;
}

static bool name_start(char c) {
	return isalpha((unsigned char)c) || c == '_' || c == '$' || (c & 0x80);
}

static bool name_part(char c) {
	return name_start(c) || isdigit((unsigned char)c);
}

static void script(struct jsx *j, char until);

static void quoted(struct jsx *j) {
	char q = *j->s;
	size_t n = 1;
	while (j->s[n] && j->s[n] != q && j->s[n] != '\n') n += j->s[n] == '\\' && j->s[n + 1] ? 2 : 1;
	if (j->s[n] != q) {
		fail(j, j->s, "a text that does not end");
		return;
	}
	copy(j, n + 1);
}

static void template(struct jsx *j) {
	copy(j, 1);
	while (*j->s && *j->s != '`' && !j->failed) {
		if (*j->s == '\\' && j->s[1]) {
			copy(j, 2);
		} else if (*j->s == '$' && j->s[1] == '{') {
			copy(j, 2);
			script(j, '}');
			if (*j->s == '}') copy(j, 1);
		} else {
			copy(j, 1);
		}
	}
	if (*j->s != '`') fail(j, j->s, "a `text` that does not end");
	else copy(j, 1);
}

static void regex(struct jsx *j) {
	size_t n = 1;
	bool set = false;
	for (; j->s[n] && j->s[n] != '\n' && (j->s[n] != '/' || set); n++) {
		if (j->s[n] == '\\' && j->s[n + 1]) n++;
		else if (j->s[n] == '[') set = true;
		else if (j->s[n] == ']') set = false;
	}
	if (j->s[n] == '/') n++;
	while (isalpha((unsigned char)j->s[n])) n++;
	copy(j, n);
}

/* Words after which a value begins. */
static bool before_value(const char *s, size_t n) {
	static const char *const words[] = {"return", "typeof", "case", "default", "do", "else", "in",
		"of", "void", "delete", "await", "yield", "throw", "new", "instanceof", "extends"};
	for (size_t i = 0; i < COUNT(words); i++) {
		if (strlen(words[i]) == n && !memcmp(words[i], s, n)) return true;
	}
	return false;
}

/* Plain JavaScript, up to a closing bracket that belongs to nothing in it. */
static void script(struct jsx *j, char until) {
	if (++j->depth > 200) {
		fail(j, j->s, "too many brackets in each other");
		return;
	}
	bool was = j->value;
	j->value = false;
	while (*j->s && !j->failed) {
		char c = *j->s;
		if (c == until) break;
		if (isspace((unsigned char)c)) {
			copy(j, 1);
		} else if (c == '/' && j->s[1] == '/') {
			copy(j, strcspn(j->s, "\n"));
		} else if (c == '/' && j->s[1] == '*') {
			const char *end = strstr(j->s + 2, "*/");
			if (!end) {
				fail(j, j->s, "a comment that does not end");
			} else {
				copy(j, end + 2 - j->s);
			}
		} else if (c == '"' || c == '\'') {
			quoted(j);
			j->value = true;
		} else if (c == '`') {
			template(j);
			j->value = true;
		} else if (c == '(' || c == '[' || c == '{') {
			char close = c == '(' ? ')' : c == '[' ? ']' : '}';
			const char *open = j->s;
			copy(j, 1);
			script(j, close);
			if (j->failed) break;
			if (*j->s != close) {
				char what[64];
				snprintf(what, sizeof(what), "this %c is never closed", c);
				fail(j, open, what);
				break;
			}
			copy(j, 1);
			j->value = c != '{'; // (after a block something new begins; of an object, `<` is rare)
		} else if (c == ')' || c == ']' || c == '}') {
			char what[64];
			snprintf(what, sizeof(what), "a %c that closes nothing", c);
			fail(j, j->s, what);
		} else if (name_start(c)) {
			size_t n = 1;
			while (name_part(j->s[n])) n++;
			bool member = j->out.n && j->out.s[j->out.n - 1] == '.';
			j->value = member || !before_value(j->s, n);
			copy(j, n);
		} else if (isdigit((unsigned char)c) || (c == '.' && isdigit((unsigned char)j->s[1]))) {
			size_t n = 1;
			while (name_part(j->s[n]) || j->s[n] == '.') n++;
			copy(j, n);
			j->value = true;
		} else if (c == '/' && !j->value) {
			regex(j);
			j->value = true;
		} else if (c == '<' && !j->value && (name_start(j->s[1]) || j->s[1] == '>')) {
			element(j);
			j->value = true;
		} else if ((c == '+' || c == '-') && j->s[1] == c) {
			copy(j, 2); // i++ < n is still a value; ++i is one soon
		} else if (c == '=' && j->s[1] == '>') {
			copy(j, 2);
			j->value = false;
		} else {
			copy(j, 1);
			j->value = false;
		}
	}
	j->depth--;
	j->value = was;
}

static const struct { const char *name, *is; } entities[] = {
	{"amp", "&"}, {"lt", "<"}, {"gt", ">"}, {"quot", "\\\""}, {"apos", "'"}, {"nbsp", "\u00a0"},
	{"middot", "·"}, {"bull", "•"}, {"hellip", "…"}, {"mdash", "—"}, {"ndash", "–"},
	{"rarr", "→"}, {"larr", "←"}, {"uarr", "↑"}, {"darr", "↓"}, {"times", "×"}, {"deg", "°"},
	{"copy", "©"}, {"laquo", "«"}, {"raquo", "»"}, {"ldquo", "“"}, {"rdquo", "”"},
	{"lsquo", "‘"}, {"rsquo", "’"}, {"euro", "€"}, {"plusmn", "±"}, {"minus", "−"}, {"infin", "∞"},
	{"check", "✓"}, {"ensp", " "}, {"emsp", " "}, {"thinsp", " "},
};

/* One character of text in JSX, put as in a "…" of JavaScript. Returns how many it took. */
static size_t text_char(struct str *out, const char *s, const char *end) {
	if (*s == '"' || *s == '\\') {
		str_add(out, "\\", 1);
		str_add(out, s, 1);
		return 1;
	}
	if (*s == '&') {
		const char *semi = memchr(s, ';', end - s < 12 ? (size_t)(end - s) : 12);
		if (semi && s[1] == '#') {
			long code = s[2] == 'x' || s[2] == 'X' ? strtol(s + 3, NULL, 16) : strtol(s + 2, NULL, 10);
			if (code > 0 && code <= 0x10ffff) {
				str_fmt(out, "\\u{%lx}", code);
				return semi + 1 - s;
			}
		}
		for (size_t i = 0; semi && i < COUNT(entities); i++) {
			size_t n = strlen(entities[i].name);
			if ((size_t)(semi - s - 1) == n && !memcmp(s + 1, entities[i].name, n)) {
				str_puts(out, entities[i].is);
				return n + 2;
			}
		}
	}
	str_add(out, s, 1);
	return 1;
}

/* Text between tags: its lines without what they are indented by, put together with a
 * space, and without the empty ones. */
static void text(struct jsx *j, bool *first) {
	const char *s = j->s, *end = s + strcspn(s, "<{");
	struct str is = {0};
	int lines = 0;
	bool any = false;
	for (const char *line = s; line <= end;) {
		const char *stop = memchr(line, '\n', end - line);
		bool last = !stop;
		if (last) stop = end;
		const char *a = line, *b = stop;
		if (line != s) while (a < b && isspace((unsigned char)*a)) a++;
		if (!last) while (b > a && isspace((unsigned char)b[-1])) b--;
		if (a < b) {
			if (any && line != s) str_puts(&is, " ");
			while (a < b) a += text_char(&is, a, b);
			any = true;
		}
		if (last) break;
		lines++;
		line = stop + 1;
	}
	if (any && is.n) {
		if (!*first) str_puts(&j->out, ",");
		*first = false;
		str_puts(&j->out, "\"");
		str_add(&j->out, is.s, is.n);
		str_puts(&j->out, "\"");
	}
	for (int i = 0; i < lines; i++) str_puts(&j->out, "\n");
	free(is.s);
	j->s = end;
}

static void space(struct jsx *j) {
	for (;;) {
		if (isspace((unsigned char)*j->s)) {
			if (*j->s == '\n') str_puts(&j->out, "\n");
			j->s++;
		} else if (j->s[0] == '/' && j->s[1] == '*' && strstr(j->s, "*/")) {
			const char *end = strstr(j->s, "*/") + 2;
			for (; j->s < end; j->s++) if (*j->s == '\n') str_puts(&j->out, "\n");
		} else if (j->s[0] == '/' && j->s[1] == '/') {
			j->s += strcspn(j->s, "\n");
		} else {
			return;
		}
	}
}

/* {…}: an expression. False if there is nothing in it but a comment. */
static bool braces(struct jsx *j, const char *before, const char *after) {
	const char *open = j->s++;
	size_t at = j->out.n;
	str_puts(&j->out, before);
	size_t from = j->out.n;
	script(j, '}');
	if (j->failed) return false;
	if (*j->s != '}') {
		fail(j, open, "this { is never closed");
		return false;
	}
	j->s++;
	bool any = false;
	for (const char *p = j->out.s + from, *e = j->out.s + j->out.n; p < e && !any;) {
		if (isspace((unsigned char)*p)) p++;
		else if (p + 1 < e && p[0] == '/' && p[1] == '*') p = strstr(p, "*/") + 2;
		else if (p + 1 < e && p[0] == '/' && p[1] == '/') p += strcspn(p, "\n");
		else any = true;
	}
	if (!any) {
		int lines = 0;
		for (size_t i = from; i < j->out.n; i++) lines += j->out.s[i] == '\n';
		j->out.n = at;
		while (lines--) str_puts(&j->out, "\n");
		return false;
	}
	str_puts(&j->out, after);
	return true;
}

static void element(struct jsx *j) {
	const char *open = j->s++;
	if (++j->depth > 200) {
		fail(j, open, "too many elements in each other");
		return;
	}
	size_t n = 0;
	while (name_part(j->s[n]) || j->s[n] == '.' || j->s[n] == '-') n++;
	char name[80];
	snprintf(name, sizeof(name), "%.*s", (int)n, j->s);
	j->s += n;
	bool plain = n && !strchr(name, '.') && (islower((unsigned char)name[0]) || strchr(name, '-'));
	str_fmt(&j->out, plain ? "$h(\"%s\"," : "$h(%s,", n ? name : "$Fragment");
	bool props = false, closed = false;
	str_puts(&j->out, "{");
	for (;;) {
		space(j);
		if (j->failed) return;
		if (!*j->s) {
			fail(j, open, "a tag that does not end");
			return;
		}
		if (*j->s == '/' && j->s[1] == '>') {
			j->s += 2;
			closed = true;
			break;
		}
		if (*j->s == '>') {
			j->s++;
			break;
		}
		if (props) str_puts(&j->out, ",");
		props = true;
		if (*j->s == '{') {
			j->s++;
			while (isspace((unsigned char)*j->s)) j->s++;
			if (strncmp(j->s, "...", 3)) {
				fail(j, j->s, "expected {...something} here");
				return;
			}
			j->s += 3;
			str_puts(&j->out, "...(");
			script(j, '}');
			if (*j->s == '}') j->s++;
			str_puts(&j->out, ")");
			continue;
		}
		n = 0;
		while (name_part(j->s[n]) || j->s[n] == '-' || j->s[n] == ':') n++;
		if (!n) {
			char what[64];
			snprintf(what, sizeof(what), "did not expect %.1s in a tag", j->s);
			fail(j, j->s, what);
			return;
		}
		str_fmt(&j->out, "\"%.*s\":", (int)n, j->s);
		j->s += n;
		space(j);
		if (*j->s != '=') {
			str_puts(&j->out, "true");
			continue;
		}
		j->s++;
		space(j);
		if (*j->s == '"' || *j->s == '\'') {
			const char *end = strchr(j->s + 1, *j->s);
			if (!end) {
				fail(j, j->s, "a text that does not end");
				return;
			}
			str_puts(&j->out, "\"");
			for (const char *p = j->s + 1; p < end;) {
				if (*p == '\n') {
					str_puts(&j->out, "\\n\\\n");
					p++;
				} else {
					p += text_char(&j->out, p, end);
				}
			}
			str_puts(&j->out, "\"");
			j->s = end + 1;
		} else if (*j->s == '{') {
			if (!braces(j, "(", ")")) str_puts(&j->out, "undefined");
		} else if (*j->s == '<') {
			element(j);
		} else {
			fail(j, j->s, "expected \"text\" or {value} after =");
			return;
		}
	}
	str_puts(&j->out, "}");
	bool first = false;
	while (!closed && !j->failed) {
		if (!*j->s) {
			char what[128];
			snprintf(what, sizeof(what), "<%s> is never closed", name);
			fail(j, open, what);
			return;
		}
		if (*j->s == '<' && j->s[1] == '/') {
			j->s += 2;
			space(j);
			n = 0;
			while (name_part(j->s[n]) || j->s[n] == '.' || j->s[n] == '-') n++;
			if (n != strlen(name) || memcmp(j->s, name, n)) {
				char what[200];
				snprintf(what, sizeof(what), "</%.*s> closes <%s>", (int)n, j->s, name);
				fail(j, j->s, what);
				return;
			}
			j->s += n;
			space(j);
			if (*j->s != '>') {
				fail(j, j->s, "expected > here");
				return;
			}
			j->s++;
			break;
		}
		if (*j->s == '<') {
			str_puts(&j->out, ",");
			element(j);
		} else if (*j->s == '{') {
			braces(j, ",(", ")");
		} else {
			text(j, &first);
		}
	}
	str_puts(&j->out, ")");
	j->depth--;
}

char *jsx_compile(const char *source, struct str *error) {
	struct jsx j = {.all = source, .s = source, .error = error};
	str_puts(&j.out, "");
	script(&j, '\0');
	if (j.failed) {
		free(j.out.s);
		return NULL;
	}
	return j.out.s;
}
