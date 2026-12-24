#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "rt.h"

void str_add(struct str *to, const char *s, size_t n) {
	if (to->n + n + 1 > to->room) {
		while (to->n + n + 1 > to->room) to->room = to->room ? to->room * 2 : 256;
		to->s = realloc(to->s, to->room);
	}
	if (n) memcpy(to->s + to->n, s, n);
	to->s[to->n += n] = '\0';
}

void str_puts(struct str *to, const char *s) {
	str_add(to, s, strlen(s));
}

void str_fmt(struct str *to, const char *fmt, ...) {
	char *s;
	va_list args;
	va_start(args, fmt);
	int n = vasprintf(&s, fmt, args);
	va_end(args);
	if (n < 0) return;
	str_add(to, s, n);
	free(s);
}

double now_ms(void) {
	struct timespec t;
	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000.0 + t.tv_nsec / 1e6;
}

char *read_file(const char *path, size_t *size) {
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	struct stat st;
	if (fd < 0) return NULL;
	struct str all = {0};
	if (!fstat(fd, &st) && st.st_size > 0) {
		all.s = malloc(st.st_size + 1);
		all.room = st.st_size + 1;
	}
	char part[16384];
	ssize_t n;
	while ((n = read(fd, part, sizeof(part))) > 0) str_add(&all, part, n);
	close(fd);
	if (!all.s) str_puts(&all, "");
	all.s[all.n] = '\0';
	if (size) *size = all.n;
	return all.s;
}
