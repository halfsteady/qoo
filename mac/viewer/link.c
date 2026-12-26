#include "link.h"

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define WAITING_MAX (64u << 20) // unsent; a Mac this far behind is gone
#define PARTS_MAX 64            // long messages under way at once
#define PARTS_BYTES (64u << 20) // and what they may take together

struct part {
	struct wl_list link;
	uint16_t kind;
	uint32_t id;
	struct wire_out body;
};

struct queue {
	struct wire_out bytes;
	size_t sent;
};

struct link {
	const struct link_handler *handler;
	void *data;
	int in, out;
	pid_t child;
	struct wl_event_loop *loop;
	struct wl_event_source *in_source, *out_source, *flush;
	struct queue urgent, bulk;
	size_t left;            // of the message that is partly sent
	struct queue *sending;  // and which queue it is from
	struct wl_list parts;
	int nparts;
	size_t parts_bytes;
	uint8_t head[WIRE_HEAD];
	size_t have; // of the message being read, head included
	uint8_t *body;
	bool closing, said_bye, deaf;
};

/* What the program that is the other end exited with; it closes its side just
 * before it does. -1: it has not, or not by itself. */
static int ended_with(struct link *link) {
	int status;
	for (int i = 0; link->child > 0 && i < 20; i++) {
		pid_t gone = waitpid(link->child, &status, WNOHANG);
		if (gone != 0) {
			link->child = 0;
			return gone > 0 && WIFEXITED(status) ? WEXITSTATUS(status) : -1;
		}
		nanosleep(&(struct timespec){ .tv_nsec = 10000000 }, NULL);
	}
	return -1;
}

static void over(struct link *link, const char *why, bool broken) {
	if (link->closing) {
		return;
	}
	link->closing = true;
	const struct link_handler *handler = link->handler;
	void *data = link->data;
	int status = broken ? ended_with(link) : -1;
	link_destroy(link);
	handler->closed(data, why, broken, status);
}

static const char *write_out(struct link *link);

void link_bye(struct link *link, enum wire_bye reason, const char *text) {
	if (link->said_bye) {
		return;
	}
	link->said_bye = true;
	struct wire_out *out = link_begin(link, WIRE_V_BYE, 0);
	wire_put_u8(out, (uint8_t)reason);
	wire_put_str(out, text);
	wire_end(out);
	write_out(link);
}

void link_deafen(struct link *link) {
	link->deaf = true;
	wl_event_source_fd_update(link->in_source, 0);
}

static void refuse(struct link *link, const char *why) {
	link_bye(link, WIRE_BYE_BAD, why);
	over(link, why, false);
}

/* ---- in ------------------------------------------------------------------ */

static void part_free(struct link *link, struct part *part) {
	wl_list_remove(&part->link);
	link->nparts--;
	link->parts_bytes -= part->body.size;
	wire_free(&part->body);
	free(part);
}

static struct part *part_for(struct link *link, const struct wire_head *head) {
	struct part *part;
	wl_list_for_each(part, &link->parts, link) {
		if (part->kind == head->kind && part->id == head->id) {
			return part;
		}
	}
	return NULL;
}

/* One message, as it came. NULL: go on; otherwise why not. */
static const char *received(struct link *link, const struct wire_head *head) {
	struct part *part = part_for(link, head);
	if (!part && !(head->flags & WIRE_MORE)) {
		struct wire_in body = { link->body, link->body + head->size, false };
		return link->handler->message(link->data, head->kind, head->id, body) ?
			NULL : "it sent something that makes no sense";
	}
	if (!part) {
		if (link->nparts >= PARTS_MAX || !(part = calloc(1, sizeof(*part)))) {
			return "it sent too much at once";
		}
		part->kind = head->kind;
		part->id = head->id;
		wl_list_insert(&link->parts, &part->link);
		link->nparts++;
	}
	if (part->body.size + head->size > WIRE_WHOLE_MAX ||
			link->parts_bytes + head->size > PARTS_BYTES) {
		return "it sent too much at once";
	}
	wire_put_bytes(&part->body, link->body, head->size);
	link->parts_bytes += head->size;
	if (head->flags & WIRE_MORE) {
		return NULL;
	}
	struct wire_in body = { part->body.data, part->body.data + part->body.size, false };
	bool fine = link->handler->message(link->data, head->kind, head->id, body);
	part_free(link, part);
	return fine ? NULL : "it sent something that makes no sense";
}

static int link_readable(int fd, uint32_t mask, void *data) {
	struct link *link = data;
	/* A few messages a turn, so that the windows get theirs too. */
	for (int turn = 0; turn < 64 && !link->deaf; turn++) {
		struct wire_head head = {0};
		uint8_t *to;
		size_t want;
		if (link->have < WIRE_HEAD) {
			to = link->head + link->have;
			want = WIRE_HEAD - link->have;
		} else {
			wire_read_head(link->head, &head); // (looked at before)
			to = link->body + (link->have - WIRE_HEAD);
			want = head.size - (link->have - WIRE_HEAD);
		}
		if (want > 0) {
			ssize_t got = read(fd, to, want);
			if (got < 0 && (errno == EAGAIN || errno == EINTR)) {
				return 0;
			}
			if (got <= 0) {
				over(link, got < 0 ? strerror(errno) : "it hung up", true);
				return 0;
			}
			link->have += (size_t)got;
			if ((size_t)got < want) {
				return 0;
			}
		}
		if (link->have == WIRE_HEAD && !wire_read_head(link->head, &head)) {
			refuse(link, "it does not speak our language");
			return 0;
		}
		if (link->have < WIRE_HEAD + head.size) {
			continue; // the head is here; now the body
		}
		link->have = 0;
		const char *why = received(link, &head);
		if (why) {
			refuse(link, why);
			return 0;
		}
	}
	return 0;
}

/* ---- out ----------------------------------------------------------------- */

/* What has been sent makes room, before a queue that is never empty grows
 * without end. */
static void queue_sent(struct queue *q, size_t count) {
	q->sent += count;
	if (q->sent == q->bytes.size) {
		q->sent = q->bytes.size = 0;
		if (q->bytes.room > WIRE_BODY_MAX) {
			wire_free(&q->bytes);
		}
	} else if (q->sent > WIRE_BODY_MAX) {
		q->bytes.size -= q->sent;
		memmove(q->bytes.data, q->bytes.data + q->sent, q->bytes.size);
		q->sent = 0;
	}
}

/* All that goes without waiting. Not NULL: what went wrong. */
static const char *write_out(struct link *link) {
	while (true) {
		if (!link->left) {
			link->sending = link->urgent.sent < link->urgent.bytes.size ?
				&link->urgent : &link->bulk;
			struct wire_head head;
			if (link->sending->sent >= link->sending->bytes.size) {
				break; // all said
			}
			wire_read_head(link->sending->bytes.data + link->sending->sent, &head);
			link->left = WIRE_HEAD + head.size;
		}
		struct queue *q = link->sending;
		ssize_t put = write(link->out, q->bytes.data + q->sent, link->left);
		if (put < 0) {
			if (errno == EINTR) {
				continue;
			}
			if (errno == EAGAIN) {
				break;
			}
			return strerror(errno);
		}
		link->left -= (size_t)put;
		queue_sent(q, (size_t)put);
	}
	bool more = link->left || link->urgent.bytes.size || link->bulk.bytes.size;
	wl_event_source_fd_update(link->out_source, more ? WL_EVENT_WRITABLE : 0);
	return NULL;
}

static void link_write(struct link *link) {
	const char *why = write_out(link);
	if (why) {
		over(link, why, true);
	}
}

static int link_writable(int fd, uint32_t mask, void *data) {
	struct link *link = data;
	if (mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR)) {
		over(link, "it hung up", true);
		return 0;
	}
	link_write(link);
	return 0;
}

static void link_flush(void *data) {
	struct link *link = data;
	link->flush = NULL;
	link_write(link);
}

/* (Not at once: whoever is sending is in the middle of something, and the
 * connection may turn out to be over.) */
static void link_flush_soon(struct link *link) {
	if (link->urgent.bytes.size - link->urgent.sent +
			link->bulk.bytes.size - link->bulk.sent > WAITING_MAX) {
		shutdown(link->in, SHUT_RDWR); // (which is then read as the end)
	} else if (!link->flush) {
		link->flush = wl_event_loop_add_idle(link->loop, link_flush, link);
	}
}

struct wire_out *link_begin(struct link *link, enum wire_kind kind, uint32_t id) {
	wire_begin(&link->urgent.bytes, kind, id);
	return &link->urgent.bytes;
}

void link_send(struct link *link) {
	wire_end(&link->urgent.bytes);
	link_flush_soon(link);
}

struct wire_out *link_begin_bulk(struct link *link, enum wire_kind kind, uint32_t id) {
	wire_begin(&link->bulk.bytes, kind, id);
	return &link->bulk.bytes;
}

void link_send_bulk(struct link *link) {
	wire_end(&link->bulk.bytes);
	link_flush_soon(link);
}

/* ---- a link's life ------------------------------------------------------- */

static bool unblock(int fd) {
	int flags = fcntl(fd, F_GETFL);
	return flags >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0;
}

/* Ask it to stop; one that will not is made to. */
static void end_child(pid_t child) {
	kill(child, SIGTERM);
	for (int i = 0; i < 50; i++) {
		if (waitpid(child, NULL, WNOHANG) != 0) {
			return;
		}
		nanosleep(&(struct timespec){ .tv_nsec = 10000000 }, NULL);
	}
	kill(child, SIGKILL);
	waitpid(child, NULL, 0);
}

static struct link *link_create(struct wl_event_loop *loop, int in, int out,
		pid_t child, const struct link_handler *handler, void *data) {
	struct link *link = calloc(1, sizeof(*link));
	uint8_t *body = malloc(WIRE_BODY_MAX);
	if (!link || !body || !unblock(in) || !unblock(out)) {
		free(link);
		free(body);
		return NULL;
	}
	link->loop = loop;
	link->in = in;
	link->out = out;
	link->child = child;
	link->body = body;
	link->handler = handler;
	link->data = data;
	wl_list_init(&link->parts);
	link->in_source = wl_event_loop_add_fd(loop, in, WL_EVENT_READABLE,
		link_readable, link);
	link->out_source = wl_event_loop_add_fd(loop, out, 0, link_writable, link);
	if (!link->in_source || !link->out_source) {
		if (link->in_source) {
			wl_event_source_remove(link->in_source);
		}
		if (link->out_source) {
			wl_event_source_remove(link->out_source);
		}
		free(link);
		free(body);
		return NULL;
	}
	return link;
}

struct link *link_to_socket(struct wl_event_loop *loop, const char *path,
		const struct link_handler *handler, void *data) {
	struct sockaddr_un addr = { .sun_family = AF_UNIX };
	if (strlen(path) >= sizeof(addr.sun_path)) {
		errno = ENAMETOOLONG;
		return NULL;
	}
	strcpy(addr.sun_path, path);
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0 || connect(fd, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
		if (fd >= 0) {
			close(fd);
		}
		return NULL;
	}
	int out = fcntl(fd, F_DUPFD_CLOEXEC, 0);
	struct link *link = out < 0 ? NULL :
		link_create(loop, fd, out, 0, handler, data);
	if (!link) {
		close(fd);
		if (out >= 0) {
			close(out);
		}
	}
	return link;
}

struct link *link_to_program(struct wl_event_loop *loop, char *const argv[], bool quiet,
		const struct link_handler *handler, void *data) {
	int pair[2];
	if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair) != 0) {
		return NULL;
	}
	pid_t child = fork();
	if (child == 0) {
		sigset_t none;
		sigemptyset(&none);
		sigprocmask(SIG_SETMASK, &none, NULL);
		dup2(pair[1], STDIN_FILENO);
		dup2(pair[1], STDOUT_FILENO);
		int nowhere = quiet ? open("/dev/null", O_WRONLY) : -1;
		if (nowhere >= 0) {
			dup2(nowhere, STDERR_FILENO); // (it has said the same a few times)
		}
		execvp(argv[0], argv);
		fprintf(stderr, "qoo-mac: cannot run %s: %s\n", argv[0], strerror(errno));
		_exit(127);
	}
	close(pair[1]);
	int out = child < 0 ? -1 : fcntl(pair[0], F_DUPFD_CLOEXEC, 0);
	struct link *link = out < 0 ? NULL :
		link_create(loop, pair[0], out, child, handler, data);
	if (!link) {
		close(pair[0]);
		if (out >= 0) {
			close(out);
		}
		if (child > 0) {
			end_child(child);
		}
	}
	return link;
}

void link_destroy(struct link *link) {
	if (!link) {
		return;
	}
	wl_event_source_remove(link->in_source);
	wl_event_source_remove(link->out_source);
	if (link->flush) {
		wl_event_source_remove(link->flush);
	}
	close(link->in);
	close(link->out);
	if (link->child > 0) {
		end_child(link->child);
	}
	struct part *part, *next;
	wl_list_for_each_safe(part, next, &link->parts, link) {
		part_free(link, part);
	}
	wire_free(&link->urgent.bytes);
	wire_free(&link->bulk.bytes);
	free(link->body);
	free(link);
}
