#include "say.h"

#include <ctype.h>
#include <poll.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#define WORDS_MAX 400 // of a notification
#define QUIET_SECONDS 30
#define AT_ONCE 12 // in that time: a Mac that complains without end is heard so often

static const char NAME[] = "qoo-mac: ";
static char title[100]; // empty: no notifications
static int told = -1;   // where the last one was said, till it is heard

/* qoo finds out whose we are when it hears us, so we are not to be gone before that. */
static void wait_heard(void) {
	struct pollfd answer = { .fd = told, .events = POLLIN };
	if (told >= 0) {
		poll(&answer, 1, 1000);
	}
}

void say_with_notifications(const char *mac) {
	atexit(wait_heard);
	snprintf(title, sizeof(title), "%s%s", mac ? "The Mac " : "Mac windows", mac ? mac : "");
}

/* It says something new, and has not said much lately. */
static bool worth_it(const char *text) {
	static char last[WORDS_MAX];
	static time_t since;
	static int count;
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	if (!since || now.tv_sec - since > QUIET_SECONDS) {
		since = now.tv_sec;
		count = 0;
		last[0] = '\0';
	}
	if (count >= AT_ONCE || !strcmp(last, text)) {
		return false;
	}
	count++;
	snprintf(last, sizeof(last), "%s", text);
	return true;
}

/* qoo reads one line from its control socket; \n and \\ stand for those. */
static void put_escaped(FILE *out, const char *text) {
	for (; *text; text++) {
		if (*text == '\\' || *text == '\n') {
			fputc('\\', out);
		}
		fputc(*text == '\n' ? 'n' : *text, out);
	}
}

/* What did not fit may have been cut in the middle of a letter. */
static void whole_letters(char *text) {
	size_t length = strlen(text);
	if (length < WORDS_MAX - 1) {
		return;
	}
	while (length > 0 && ((unsigned char)text[length - 1] & 0xc0) == 0x80) {
		length--;
	}
	if (length > 0 && (unsigned char)text[length - 1] >= 0xc0) {
		length--;
	}
	text[length] = '\0';
}

/* (qoo shows it to whoever the windows are for, and only the last of them: what
 * was said before is not true any more, as often as not.) */
static void show(const char *bundle, char *text) {
	whole_letters(text);
	const char *path = getenv("QOO_SOCKET");
	struct sockaddr_un qoo = { .sun_family = AF_UNIX };
	if (!title[0] || !path || strlen(path) >= sizeof(qoo.sun_path) || !worth_it(text)) {
		return;
	}
	strcpy(qoo.sun_path, path);
	char *line = NULL;
	size_t size = 0;
	FILE *out = open_memstream(&line, &size);
	if (!out) {
		return;
	}
	fprintf(out, "notify self:%s ", bundle && !strpbrk(bundle, " \n") ? bundle : "computer");
	put_escaped(out, title);
	fputs("\\n", out);
	text[0] = (char)toupper((unsigned char)text[0]);
	put_escaped(out, text);
	fputc('\n', out);
	if (fclose(out) == 0) {
		int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
		if (fd >= 0 && connect(fd, (struct sockaddr *)&qoo, sizeof(qoo)) == 0) {
			send(fd, line, size, MSG_NOSIGNAL);
		}
		if (told >= 0) {
			close(told);
		}
		told = fd;
	}
	free(line);
}

void say(const char *format, ...) {
	char text[WORDS_MAX];
	va_list args;
	va_start(args, format);
	vsnprintf(text, sizeof(text), format, args);
	va_end(args);
	fprintf(stderr, "%s%s\n", NAME, text);
	show(NULL, text);
}

void say_of(const char *bundle, const char *format, ...) {
	char text[WORDS_MAX];
	va_list args;
	va_start(args, format);
	vsnprintf(text, sizeof(text), format, args);
	va_end(args);
	fprintf(stderr, "%s%s\n", NAME, text);
	show(bundle, text);
}

void say_apart(const char *format, ...) {
	char text[WORDS_MAX];
	va_list args;
	va_start(args, format);
	vsnprintf(text, sizeof(text), format, args);
	va_end(args);
	show(NULL, text);
}

void say_lines(const char *text) {
	char words[WORDS_MAX];
	size_t length = 0;
	fputs(text, stderr);
	while (*text && length + 1 < sizeof(words)) {
		if (!length || text[-1] == '\n') {
			text += !strncmp(text, NAME, strlen(NAME)) ? strlen(NAME) : 0;
		}
		words[length++] = *text ? *text++ : '\0';
	}
	while (length > 0 && (words[length - 1] == '\n' || !words[length - 1])) {
		length--;
	}
	words[length] = '\0';
	if (length > 0) {
		show(NULL, words);
	}
}
