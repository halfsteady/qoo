/*
 * Logs that do not grow for ever.
 *
 * What is started from here says what it has to say in qoo's own log, and that can be
 * in memory (./dev host has it in the runtime directory). One browser that complains
 * about every picture it draws would have all of that in a week. So if whoever keeps
 * the log says how large it may be, in QOO_LOG_MOST, it is cut to its beginning, which
 * says what runs, and its end. The logs of the adapters that qoo starts always are.
 */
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

/* Cut that file, if it has grown larger than that. Everybody who writes to it must do
 * so at its end, wherever that is (O_APPEND). */
void qoo_log_cut(const char *path, size_t most) {
	static const char between[] = "\n(… what was here is left out: it was too much)\n";
	struct stat about;
	int file = open(path, O_RDWR | O_CLOEXEC | O_APPEND | O_NONBLOCK | O_NOCTTY);
	if (file < 0) {
		return;
	}
	char *kept = malloc(2 * KEPT + sizeof(between));
	if (kept && fstat(file, &about) == 0 && S_ISREG(about.st_mode) &&
			(size_t)about.st_size > most && about.st_size > 2 * KEPT) {
		ssize_t first = pread(file, kept, KEPT, 0);
		first = first < 0 ? 0 : first;
		memcpy(kept + first, between, sizeof(between) - 1);
		size_t size = (size_t)first + sizeof(between) - 1;
		ssize_t last = pread(file, kept + size, KEPT, about.st_size - KEPT);
		size += last < 0 ? 0 : (size_t)last;
		if (ftruncate(file, 0) == 0) {
			ssize_t n = write(file, kept, size);
			(void)n; // (there is no room for that much? Then there is some now)
		}
	}
	free(kept);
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
