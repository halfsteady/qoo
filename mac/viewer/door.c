#include "door.h"

#include "say.h"

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#define REQUEST_MAX (64u << 10)
#define NAMES_MAX 256
#define CALLERS_MAX 32

struct caller {
	struct wl_list link;
	struct door *door;
	int fd;
	struct wl_event_source *source;
	char *text; // the request, as it comes
	size_t size;
	bool heard; // all of it
};

struct door {
	struct wl_event_loop *loop;
	int fd, lock;
	struct sockaddr_un at;
	struct wl_event_source *source;
	struct wl_list callers;
	int ncallers;
	const struct door_handler *handler;
	void *data;
};

bool request_add(struct request *request, const char *name) {
	char **names = request->count < NAMES_MAX ?
		realloc(request->names, (size_t)(request->count + 1) * sizeof(*names)) : NULL;
	if (!names) {
		return false;
	}
	request->names = names;
	names[request->count] = strdup(name);
	return names[request->count] && ++request->count;
}

void request_free(struct request *request) {
	for (int i = 0; i < request->count; i++) {
		free(request->names[i]);
	}
	free(request->names);
	free(request->token);
	*request = (struct request){0};
}

/* Where it is. The name says nothing readable: a Mac's name can be longer than
 * a socket's may be, or have a / in it. */
static bool place(struct sockaddr_un *at, const char *mac) {
	const char *runtime = getenv("XDG_RUNTIME_DIR");
	const char *display = getenv("WAYLAND_DISPLAY");
	const char *parts[] = { display ? display : "wayland-0", mac };
	uint64_t sum = 0xcbf29ce484222325u; // (FNV-1a)
	for (size_t i = 0; i < 2; i++) {
		for (const char *c = parts[i]; ; c++) {
			sum = (sum ^ (unsigned char)*c) * 0x100000001b3u;
			if (!*c) {
				break;
			}
		}
	}
	*at = (struct sockaddr_un){ .sun_family = AF_UNIX };
	return runtime && runtime[0] == '/' && snprintf(at->sun_path, sizeof(at->sun_path),
		"%s/qoo-mac-%016llx", runtime, (unsigned long long)sum) < (int)sizeof(at->sun_path) - 5;
}

/* ---- those at the door ----------------------------------------------------- */

static void caller_free(struct caller *caller) {
	wl_list_remove(&caller->link);
	caller->door->ncallers--;
	wl_event_source_remove(caller->source);
	close(caller->fd);
	free(caller->text);
	free(caller);
}

static void caller_gone(struct caller *caller) {
	if (caller->heard) {
		caller->door->handler->gone(caller->door->data, caller);
	}
	caller_free(caller);
}

static bool put_all(int fd, const void *data, size_t size) {
	const char *at = data;
	while (size > 0) {
		ssize_t put = send(fd, at, size, MSG_NOSIGNAL);
		if (put < 0 && errno == EINTR) {
			continue;
		}
		if (put <= 0) {
			return false;
		}
		at += put;
		size -= (size_t)put;
	}
	return true;
}

/* An answer is a byte to exit with, how long the first text is, and the texts. */
void door_answer(struct caller *caller, int status, const char *out, const char *err) {
	uint8_t head[5] = { (uint8_t)status };
	uint32_t length = (uint32_t)strlen(out);
	memcpy(head + 1, &length, sizeof(length)); // (both ends are this machine)
	/* It is a few lines and somebody is waiting for them; one that is not
	 * reading them after a second is not worth more of ours. */
	int flags = fcntl(caller->fd, F_GETFL);
	fcntl(caller->fd, F_SETFL, flags & ~O_NONBLOCK);
	struct timeval second = { .tv_sec = 1 };
	setsockopt(caller->fd, SOL_SOCKET, SO_SNDTIMEO, &second, sizeof(second));
	(void)(put_all(caller->fd, head, sizeof(head)) && put_all(caller->fd, out, length) &&
		put_all(caller->fd, err, strlen(err)));
	caller_free(caller);
}

/* The kind, and then texts that each end with a zero: the token, the names. */
static bool understand(const struct caller *caller, struct request *request) {
	const char *at = caller->text, *end = at + caller->size;
	if (caller->size < 2 || end[-1] || (*at != REQUEST_OPEN && *at != REQUEST_LIST &&
			*at != REQUEST_LAUNCHER)) {
		return false;
	}
	request->kind = (enum request_kind)*at++;
	request->token = strdup(at);
	for (at += strlen(at) + 1; at < end; at += strlen(at) + 1) {
		if (!request_add(request, at)) {
			return false;
		}
	}
	return request->token;
}

static int caller_readable(int fd, uint32_t mask, void *data) {
	struct caller *caller = data;
	char more[4096];
	ssize_t got = caller->heard ? 0 : read(fd, more, sizeof(more));
	if (got < 0 && (errno == EAGAIN || errno == EINTR)) {
		return 0;
	}
	if (got > 0) {
		char *text = caller->size + (size_t)got <= REQUEST_MAX ?
			realloc(caller->text, caller->size + (size_t)got) : NULL;
		if (!text) {
			caller_gone(caller);
			return 0;
		}
		memcpy(text + caller->size, more, (size_t)got);
		caller->text = text;
		caller->size += (size_t)got;
		return 0;
	}
	if (got < 0 || caller->heard) {
		caller_gone(caller); // it does not wait any more
		return 0;
	}
	struct request request = {0};
	if (!understand(caller, &request)) {
		request_free(&request);
		caller_gone(caller);
		return 0;
	}
	caller->heard = true;
	/* (From here on only its going away is news.) */
	wl_event_source_fd_update(caller->source, 0);
	caller->door->handler->asked(caller->door->data, &request, caller);
	return 0;
}

static int door_readable(int fd, uint32_t mask, void *data) {
	struct door *door = data;
	int who = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
	struct caller *caller = who >= 0 && door->ncallers < CALLERS_MAX ?
		calloc(1, sizeof(*caller)) : NULL;
	if (!caller) {
		if (who >= 0) {
			close(who);
		}
		return 0;
	}
	caller->door = door;
	caller->fd = who;
	caller->source = wl_event_loop_add_fd(door->loop, who, WL_EVENT_READABLE,
		caller_readable, caller);
	wl_list_insert(door->callers.prev, &caller->link);
	door->ncallers++;
	return 0;
}

/* ---- the door ------------------------------------------------------------------ */

struct door *door_open(struct wl_event_loop *loop, const char *mac,
		const struct door_handler *handler, void *data) {
	struct door *door = calloc(1, sizeof(*door));
	if (!door) {
		return NULL;
	}
	door->loop = loop;
	door->handler = handler;
	door->data = data;
	door->fd = door->lock = -1;
	wl_list_init(&door->callers);
	errno = ENOENT;
	if (!place(&door->at, mac)) {
		free(door);
		return NULL;
	}
	/* The lock is what counts, and goes with the process however it ends. The
	 * socket of one that was killed is still there, and is swept away. */
	char lock[sizeof(door->at.sun_path) + 8];
	snprintf(lock, sizeof(lock), "%s.lock", door->at.sun_path);
	door->lock = open(lock, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
	if (door->lock < 0 || flock(door->lock, LOCK_EX | LOCK_NB) != 0) {
		int why = errno;
		if (door->lock >= 0) {
			close(door->lock);
		}
		free(door);
		errno = why == EWOULDBLOCK ? 0 : why;
		return NULL;
	}
	unlink(door->at.sun_path);
	door->fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	mode_t before = umask(077);
	bool there = door->fd >= 0 &&
		bind(door->fd, (struct sockaddr *)&door->at, sizeof(door->at)) == 0 &&
		listen(door->fd, CALLERS_MAX) == 0;
	umask(before);
	if (!there) {
		int why = errno;
		door_close(door);
		errno = why;
		return NULL;
	}
	door->source = wl_event_loop_add_fd(loop, door->fd, WL_EVENT_READABLE,
		door_readable, door);
	return door;
}

void door_close(struct door *door) {
	if (!door) {
		return;
	}
	struct caller *caller, *next;
	wl_list_for_each_safe(caller, next, &door->callers, link) {
		caller_gone(caller);
	}
	if (door->source) {
		wl_event_source_remove(door->source);
	}
	if (door->fd >= 0) {
		unlink(door->at.sun_path);
		close(door->fd);
	}
	close(door->lock); // (its file stays: another may be waiting on it)
	free(door);
}

static void copy_out(const char *text, size_t size, FILE *to) {
	if (size > 0) {
		fwrite(text, 1, size, to);
	}
}

int door_hand_over(const char *mac, const struct request *request) {
	struct sockaddr_un at;
	int fd = place(&at, mac) ? socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0) : -1;
	if (fd < 0 || connect(fd, (struct sockaddr *)&at, sizeof(at)) != 0) {
		if (fd >= 0) {
			close(fd);
		}
		return -1;
	}
	char kind = (char)request->kind;
	const char *token = request->token ? request->token : "";
	bool said = put_all(fd, &kind, 1) && put_all(fd, token, strlen(token) + 1);
	for (int i = 0; said && i < request->count; i++) {
		said = put_all(fd, request->names[i], strlen(request->names[i]) + 1);
	}
	shutdown(fd, SHUT_WR);
	char *answer = NULL;
	size_t size = 0;
	FILE *all = open_memstream(&answer, &size);
	char more[4096];
	ssize_t got;
	while (all && said && ((got = read(fd, more, sizeof(more))) > 0 ||
			(got < 0 && errno == EINTR))) {
		if (got > 0) {
			fwrite(more, 1, (size_t)got, all);
		}
	}
	if (all) {
		fclose(all);
	}
	close(fd);
	uint32_t length = 0;
	int status = -1;
	if (size >= 5) {
		memcpy(&length, answer + 1, sizeof(length));
	}
	if (size >= 5 && length <= size - 5) {
		status = (unsigned char)answer[0];
		copy_out(answer + 5, length, stdout);
		say_lines(answer + 5 + length); // (the stream ends it with a zero)
	}
	free(answer);
	return status;
}
