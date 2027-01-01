/*
 * One clipboard with another computer, and how big the screen is that it shows.
 *
 * Where qoo runs in a virtual machine, whoever sits at that machine sits at another
 * computer: it shows qoo in a window, and has a clipboard as well. What they copy there is
 * to be pasted here, and the other way round. A program in the machine that can speak to the
 * other computer (tools/qoo-spice) opens a line to qoo for that: "clip-link" on the control
 * socket. From then on the connection is no longer one for commands. The program says
 *   take TYPE…   what it can use of a copy, the best first (nothing: it wants none)
 *   offer TYPE…  the other computer has that on its clipboard now (nothing: no longer)
 *   guess TYPE…  it may have that: only for who has nothing on theirs
 * and qoo says, one JSON object to a line,
 *   {"screen":[1600,900]}   how big the screen is, before anything else and when that changes
 *   {"shares":true}         whether this is wanted at all, at first and when that changes
 *   {"copied":"text/plain"} with a file descriptor to read: somebody has copied this
 *   {"paste":"text/plain"}  with one to write to: an app is pasting what was offered
 * Text is "text/plain", in UTF-8, whatever an app calls it. qoo hands on the two ends of a
 * pipe and has no part in what goes through it, so nothing here takes time, however much is
 * copied; and nobody waits for a program that does not read what it is told.
 *
 * How big is the screen? The other computer says where its pointer is in pixels of the picture
 * that this machine sends it. So that is the mode of the monitor: how the screen is scaled or
 * turned makes no difference, since it happens inside that picture. Of several monitors it is the
 * one that the tablet of that program moves on (qoo_machine_output), and another one when
 * that is turned off. null: there is none now. It is said whether the clipboard is shared or not.
 * A program that is older than this passes over it, as over anything that it does not know. One
 * that hears "shares" and no "screen" before it knows that qoo is older.
 *
 * Whose clipboard is it? That of whoever sits at that window: the keyboard and the pointer of a
 * virtual machine come from there (devices.c). It is one cursor's, the one that has the
 * keyboard. Anybody else is somewhere else: a second mouse, a browser, an agent. What they
 * copy does not go there, and they are not given what comes from there. That is asked again
 * for each copy and each paste, and not only when the line was opened. On a machine that is
 * in no such window there is no line: whoever has it hears every copy, and nobody needs that.
 *
 * Never told: what was copied before there was a line, what came from there, what a password
 * manager has marked as secret, and anything while the screen is locked.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <unistd.h>

#include "qoo.h"

#define TYPES 4

struct types {
	char name[TYPES][64];
	int n;
};

struct qoo_cliplink {
	struct qoo_server *server;
	int fd;
	struct wl_event_source *source, *idle;
	char buf[1024];
	size_t len;
	bool shares;
	int width, height; // of the screen, as it was told; -1: not yet
	struct types take, offer;
	bool guess;
	uint64_t since; // the offer is as old as that (see clip_order)
};

/* On a clipboard here: what is on the other one. */
struct link_source {
	struct wlr_data_source base;
	struct qoo_server *server;
};

static void link_close(struct qoo_cliplink *link);

static bool wanted(void) {
	const char *how = getenv("QOO_SHARE_CLIPBOARD");
	return !how || strcmp(how, "off");
}

/* Say something, with a file descriptor if there is one (which is closed here all the
 * same). It fits, or whoever is there has not read anything for long: then not. */
static bool say(struct qoo_cliplink *link, const char *what, const char *value, int fd) {
	char line[128];
	int n = snprintf(line, sizeof(line), "{\"%s\":%s}\n", what, value);
	struct iovec text = {line, (size_t)n};
	union {
		struct cmsghdr head;
		char room[CMSG_SPACE(sizeof(int))];
	} with = {0};
	struct msghdr message = {.msg_iov = &text, .msg_iovlen = 1};
	if (fd >= 0) {
		message.msg_control = with.room;
		message.msg_controllen = sizeof(with.room);
		struct cmsghdr *one = CMSG_FIRSTHDR(&message);
		one->cmsg_level = SOL_SOCKET;
		one->cmsg_type = SCM_RIGHTS;
		one->cmsg_len = CMSG_LEN(sizeof(int));
		memcpy(CMSG_DATA(one), &fd, sizeof(int));
	}
	ssize_t sent;
	do {
		sent = sendmsg(link->fd, &message, MSG_DONTWAIT | MSG_NOSIGNAL);
	} while (sent < 0 && errno == EINTR);
	if (fd >= 0) {
		close(fd);
	}
	return sent == n;
}

static bool say_type(struct qoo_cliplink *link, const char *what, const char *type, int fd) {
	char value[80];
	snprintf(value, sizeof(value), "\"%s\"", type); // (types_read takes no other letters)
	return say(link, what, value, fd);
}

/* How things are, until something else is said. If there is no room for that (it has read nothing
 * for long), what it knows would stay wrong. So it is hung up on, and is told all of it anew when
 * it calls again. (The end comes back as an event, and not in the middle of whatever this is.) */
static void tell(struct qoo_cliplink *link, const char *what, const char *value) {
	if (!say(link, what, value, -1)) {
		shutdown(link->fd, SHUT_RDWR);
	}
}

static void tell_shares(struct qoo_cliplink *link) {
	tell(link, "shares", link->shares ? "true" : "false");
}

static void tell_screen(struct qoo_cliplink *link) {
	struct qoo_output *output = qoo_machine_output(link->server);
	int width = output ? output->wlr_output->width : 0;
	int height = output ? output->wlr_output->height : 0;
	if (width != link->width || height != link->height) {
		char value[32] = "null";
		if (width > 0 && height > 0) {
			snprintf(value, sizeof(value), "[%d,%d]", width, height);
		}
		link->width = width;
		link->height = height;
		tell(link, "screen", value);
	}
}

/* ---- from there to here ------------------------------------------------- */

static void link_send(struct wlr_data_source *base, const char *type, int32_t fd) {
	struct link_source *source = wl_container_of(base, source, base);
	struct qoo_server *server = source->server;
	struct qoo_cliplink *link = server->cliplink;
	struct qoo_cursor *cursor, *who = NULL;
	wl_list_for_each(cursor, &server->cursors, link) {
		who = cursor->clip == base ? cursor : who;
	}
	const char *as = qoo_clip_is_text(type) ? "text/plain" : type;
	if (link && link->shares && !server->locked && who && qoo_cursor_at_machine(who)) {
		say_type(link, "paste", as, fd);
	} else {
		close(fd);
	}
}

static void link_free(struct wlr_data_source *base) {
	struct link_source *source = wl_container_of(base, source, base);
	free(source);
}

static const struct wlr_data_source_impl link_impl = {
	.send = link_send,
	.destroy = link_free,
};

static bool from_there(const struct qoo_cursor *cursor) {
	return cursor->clip && cursor->clip->impl == &link_impl;
}

static void put(struct qoo_cliplink *link, struct qoo_cursor *cursor) {
	struct link_source *source = calloc(1, sizeof(*source));
	if (!source) {
		return;
	}
	wlr_data_source_init(&source->base, &link_impl);
	source->server = link->server;
	for (int i = 0; i < link->offer.n; i++) {
		if (!qoo_clip_add_type(&source->base, link->offer.name[i])) {
			wlr_data_source_destroy(&source->base);
			return;
		}
	}
	qoo_clip_put(cursor, &source->base);
}

/* What was copied there is on the clipboard of whoever is at that window, until they copy
 * something else; and on nobody else's. */
static void follow(struct qoo_cliplink *link) {
	struct qoo_cursor *cursor;
	bool any = link->shares && link->offer.n;
	wl_list_for_each(cursor, &link->server->cursors, link) {
		bool theirs = any && qoo_cursor_at_machine(cursor), has = from_there(cursor);
		if (theirs && cursor->clip_order < link->since && (!link->guess || has || !cursor->clip)) {
			put(link, cursor);
		} else if (has && !theirs) {
			qoo_clip_put(cursor, NULL);
			cursor->clip_order = 0; // (as if it had never been there)
		}
	}
}

static void follow_soon(void *data) {
	struct qoo_cliplink *link = data;
	link->idle = NULL;
	follow(link);
}

/* A mouse or a keyboard is somebody else's now, or somebody has come or gone. */
void qoo_cliplink_follow(struct qoo_server *server) {
	struct qoo_cliplink *link = server->cliplink;
	if (link && !link->idle) {
		link->idle = wl_event_loop_add_idle(server->loop, follow_soon, link);
	}
}

/* ---- from here to there ------------------------------------------------- */

static bool secret(struct wlr_data_source *source) {
	char **type;
	wl_array_for_each(type, &source->mime_types) {
		if (!strcasecmp(*type, "x-kde-passwordManagerHint")) {
			return true;
		}
	}
	return false;
}

/* That is on this cursor's clipboard now. If it is for the other computer as well, the app
 * is asked for it at once, and hands it to the program that asked for this. */
void qoo_cliplink_copied(struct qoo_cursor *cursor) {
	struct qoo_cliplink *link = cursor->server->cliplink;
	if (!link || !link->shares || cursor->server->locked || from_there(cursor) ||
			secret(cursor->clip) || !qoo_cursor_at_machine(cursor)) {
		return;
	}
	const char *type = NULL, *as = NULL;
	for (int i = 0; !type && i < link->take.n; i++) {
		as = link->take.name[i];
		type = qoo_clip_type(cursor->clip, as);
	}
	int ends[2];
	if (!type || pipe2(ends, O_CLOEXEC) != 0) {
		return;
	}
	if (say_type(link, "copied", as, ends[0])) {
		wlr_data_source_send(cursor->clip, type, ends[1]); // (which closes that end)
	} else {
		close(ends[1]);
	}
}

/* ---- the line ----------------------------------------------------------- */

static void types_read(struct types *types, char *words) {
	types->n = 0;
	for (char *word; types->n < TYPES && *(word = qoo_next_word(&words));) {
		size_t good = strspn(word, "abcdefghijklmnopqrstuvwxyz0123456789/.+-");
		if (!word[good] && strchr(word, '/') && good < sizeof(types->name[0])) {
			snprintf(types->name[types->n++], sizeof(types->name[0]), "%s",
				qoo_clip_is_text(word) ? "text/plain" : word);
		}
	}
}

static void link_line(struct qoo_cliplink *link, char *line) {
	char *word = qoo_next_word(&line);
	bool guess = !strcmp(word, "guess");
	if (!strcmp(word, "take")) {
		types_read(&link->take, line);
	} else if (guess || !strcmp(word, "offer")) {
		types_read(&link->offer, line);
		link->guess = guess;
		link->since = ++link->server->clip_order;
		follow(link);
	}
}

/* The whole lines there are. False if there is no end to one. */
static bool link_lines(struct qoo_cliplink *link) {
	char *start = link->buf, *end;
	while ((end = memchr(start, '\n', link->len - (size_t)(start - link->buf)))) {
		*end = '\0';
		link_line(link, start);
		start = end + 1;
	}
	link->len -= (size_t)(start - link->buf);
	memmove(link->buf, start, link->len);
	return link->len < sizeof(link->buf);
}

static int link_event(int fd, uint32_t mask, void *data) {
	struct qoo_cliplink *link = data;
	ssize_t n = recv(fd, link->buf + link->len, sizeof(link->buf) - link->len, MSG_DONTWAIT);
	if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
		n = 0;
	} else if (n <= 0) {
		link_close(link);
		return 0;
	}
	link->len += (size_t)n;
	if (!link_lines(link)) {
		link_close(link);
	}
	return 0;
}

static void link_close(struct qoo_cliplink *link) {
	link->offer.n = 0;
	follow(link);
	link->server->cliplink = NULL;
	if (link->idle) {
		wl_event_source_remove(link->idle);
	}
	if (link->source) {
		wl_event_source_remove(link->source);
	}
	close(link->fd);
	free(link);
	wlr_log(WLR_INFO, "clipboard: no longer shared with another computer");
}

/* Why there is to be no such line: a sentence, or NULL. */
const char *qoo_cliplink_refuses(struct qoo_server *server) {
	return server->cliplink ? "there is one already" : !qoo_machine_shown(server) ?
		"this machine is not in a window of another computer: it has no keyboard or mouse "
		"of a virtual machine" : NULL;
}

/* That connection is one from now on, and `size` bytes have come of it already. */
void qoo_cliplink_open(struct qoo_server *server, int with, const char *come, size_t size) {
	struct qoo_cliplink *link = size < sizeof(link->buf) && !server->cliplink ?
		calloc(1, sizeof(*link)) : NULL;
	if (!link) {
		return;
	}
	link->server = server;
	link->shares = wanted();
	link->width = link->height = -1;
	memcpy(link->buf, come, size);
	link->len = size;
	link->fd = fcntl(with, F_DUPFD_CLOEXEC, 0);
	link->source = link->fd < 0 ? NULL : wl_event_loop_add_fd(server->loop, link->fd,
		WL_EVENT_READABLE, link_event, link);
	if (!link->source) {
		if (link->fd >= 0) {
			close(link->fd);
		}
		free(link);
		return;
	}
	server->cliplink = link;
	wlr_log(WLR_INFO, "clipboard: shared with the computer that shows this one");
	tell_screen(link);
	tell_shares(link);
	if (!link_lines(link)) {
		link_close(link);
	}
}

/* Somebody has changed their mind about it, in Settings. */
void qoo_cliplink_changed(struct qoo_server *server) {
	struct qoo_cliplink *link = server->cliplink;
	if (link && link->shares != wanted()) {
		link->shares = !link->shares;
		link->offer.n = 0; // (it says anew what there is)
		tell_shares(link);
		follow(link);
	}
}

/* There may be another screen under that pointer, or the same one in another size. */
void qoo_cliplink_screens(struct qoo_server *server) {
	if (server->cliplink) {
		tell_screen(server->cliplink);
	}
}

void qoo_cliplink_finish(struct qoo_server *server) {
	if (server->cliplink) {
		link_close(server->cliplink);
	}
}
