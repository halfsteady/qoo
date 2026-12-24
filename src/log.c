/*
 * Logs that do not grow for ever.
 *
 * What is started from here says what it has to say in qoo's own log, and that can be
 * in memory (./dev host has it in the runtime directory). One browser that complains
 * about every picture it draws would have all of that in a week. So if whoever keeps
 * the log says how large it may be, in QOO_LOG_MOST, it is cut to its beginning, which
 * says what runs, and its end. The logs of the adapters that qoo starts always are.
 * What is written just while that is done may be lost: they are a help, and no record.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "qoo.h"

#define KEPT (32 * 1024) // of its beginning, and of its end

static size_t own_most;

static int look_ms(void) {
	const char *wait = getenv("QOO_LOG_MS"); // (for the tests)
	return wait ? atoi(wait) : 15000;
}

static bool all_read(int file, char *to, size_t size, off_t at) {
	while (size > 0) {
		ssize_t n = pread(file, to, size, at);
		if (n <= 0 && (n == 0 || errno != EINTR)) {
			return false;
		} else if (n > 0) {
			to += n, at += n, size -= (size_t)n;
		}
	}
	return true;
}

static void all_written(int file, const char *from, size_t size) {
	while (size > 0) {
		ssize_t n = write(file, from, size);
		if (n == 0 || (n < 0 && errno != EINTR)) {
			return; // (there is no room for that much? Then there is some now)
		} else if (n > 0) {
			from += n, size -= (size_t)n;
		}
	}
}

/* Cut that file, if it has grown larger than that. Everybody who writes to it must do
 * so at its end, wherever that is (O_APPEND). */
void qoo_log_cut(const char *path, size_t most) {
	static const char between[] = "\n(… what was here is left out: it was too much)\n";
	struct stat about;
	int file = open(path, O_RDWR | O_CLOEXEC | O_APPEND | O_NONBLOCK | O_NOCTTY);
	if (file < 0) {
		return;
	}
	char *end = malloc(sizeof(between) - 1 + KEPT);
	if (end && fstat(file, &about) == 0 && S_ISREG(about.st_mode) &&
			(size_t)about.st_size > most && about.st_size > 4 * KEPT) {
		size_t size = sizeof(between) - 1;
		memcpy(end, between, size);
		/* (Its beginning stays where it is: whoever reads it now finds that.) */
		if (all_read(file, end + size, KEPT, about.st_size - KEPT) &&
				ftruncate(file, KEPT) == 0) {
			all_written(file, end, size + KEPT);
		}
	}
	free(end);
	close(file);
}

static int log_look(void *data) {
	struct qoo_server *server = data;
	if (own_most) {
		qoo_log_cut("/proc/self/fd/2", own_most);
	}
	if (qoo_agent_logs(server) || own_most) {
		qoo_log_watch(server);
	}
	return 0;
}

/* There is one to look after. */
void qoo_log_watch(struct qoo_server *server) {
	if (!server->log_timer) {
		server->log_timer = wl_event_loop_add_timer(server->loop, log_look, server);
	}
	wl_event_source_timer_update(server->log_timer, look_ms());
}

void qoo_log_init(struct qoo_server *server) {
	const char *said = getenv("QOO_LOG_MOST"); // (bytes)
	int how = fcntl(STDERR_FILENO, F_GETFL);
	if (said && how >= 0 && (how & O_APPEND)) {
		own_most = strtoul(said, NULL, 10);
	}
	unsetenv("QOO_LOG_MOST"); // (not for a qoo that is started in this one)
	if (own_most) {
		qoo_log_watch(server);
	}
}
