/*
 * Per-cursor clipboards.
 *
 * Because each client has a private seat, a copy in one app would normally be
 * invisible to every other app. Instead each cursor owns a clipboard: what a
 * cursor copies follows that cursor into whichever app it types in next, and
 * two cursors never overwrite each other's clipboard.
 *
 * The app's real data source is never installed on a seat. Each seat that
 * should see it gets a small proxy source that forwards "send me the data"
 * to the real one, so seats can come and go without destroying the original.
 *
 * What is on a clipboard can also come from outside, as text (somebody with a
 * screen of their own copied it on the machine their browser is on), and be read
 * from there. An app takes its time over either, and qoo waits for none.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

#include "qoo.h"

struct qoo_clip_proxy {
	struct wlr_data_source base;
	struct wlr_data_source *real;
	struct wl_listener real_destroy;
};

static void proxy_send(struct wlr_data_source *source, const char *mime_type,
		int32_t fd) {
	struct qoo_clip_proxy *proxy = wl_container_of(source, proxy, base);
	if (proxy->real) {
		wlr_data_source_send(proxy->real, mime_type, fd);
	} else {
		close(fd);
	}
}

static void proxy_destroy(struct wlr_data_source *source) {
	struct qoo_clip_proxy *proxy = wl_container_of(source, proxy, base);
	if (proxy->real) {
		wl_list_remove(&proxy->real_destroy.link);
	}
	free(proxy);
}

static const struct wlr_data_source_impl proxy_impl = {
	.send = proxy_send,
	.destroy = proxy_destroy,
};

static void proxy_handle_real_destroy(struct wl_listener *listener, void *data) {
	struct qoo_clip_proxy *proxy = wl_container_of(listener, proxy, real_destroy);
	wl_list_remove(&proxy->real_destroy.link);
	proxy->real = NULL;
	/* If this proxy is a seat's selection, the seat clears itself. */
	wlr_data_source_destroy(&proxy->base);
}

static bool add_type(struct wlr_data_source *source, const char *name) {
	char *copy = strdup(name);
	if (!copy) {
		return false;
	}
	char **slot = wl_array_add(&source->mime_types, sizeof(*slot));
	if (!slot) {
		free(copy);
		return false;
	}
	*slot = copy;
	return true;
}

static struct qoo_clip_proxy *proxy_create(struct wlr_data_source *real) {
	struct qoo_clip_proxy *proxy = calloc(1, sizeof(*proxy));
	if (!proxy) {
		return NULL;
	}
	wlr_data_source_init(&proxy->base, &proxy_impl);
	char **mime;
	wl_array_for_each(mime, &real->mime_types) {
		if (!add_type(&proxy->base, *mime)) {
			wlr_data_source_destroy(&proxy->base);
			return NULL;
		}
	}
	proxy->real = real;
	proxy->real_destroy.notify = proxy_handle_real_destroy;
	wl_signal_add(&real->events.destroy, &proxy->real_destroy);
	return proxy;
}

static void clip_show(struct qoo_cseat *cs, struct wlr_data_source *real) {
	if (cs->offered_clip == real && (real || !cs->seat->selection_source)) {
		return;
	}
	struct qoo_clip_proxy *proxy = real ? proxy_create(real) : NULL;
	/* Even if there is no room for this offer, take the previous one away. */
	cs->offered_clip = proxy ? real : NULL;
	wlr_seat_set_selection(cs->seat, proxy ? &proxy->base : NULL,
		wl_display_next_serial(cs->server->display));
}

/* Make this client's selection mirror the given cursor's clipboard. */
void qoo_clip_offer(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	struct wlr_data_source *real = cursor ? cursor->clip : NULL;
	if (real && cs->door && cursor != qoo_door_cursor(cs->door) &&
			cursor->clip_from != cs) {
		real = NULL; // (a person's, in an agent's program: see qoo_clip_paste)
	}
	clip_show(cs, real);
}

/* The person at this cursor is pasting what they copied into it. */
void qoo_clip_paste(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	clip_show(cs, cursor->clip);
}

static void clip_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, clip_destroy);
	struct wlr_data_source *gone = cursor->clip;
	wl_list_remove(&cursor->clip_destroy.link);
	cursor->clip = NULL;
	cursor->clip_from = NULL;
	cursor->clip_grant = cursor->clip_window = 0;
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &cursor->server->cseats, link) {
		if (cs->offered_clip == gone) {
			cs->offered_clip = NULL;
		}
	}
}

/* Forget (and cancel) a cursor's clipboard. */
void qoo_clip_drop(struct qoo_cursor *cursor) {
	if (cursor->clip) {
		struct wlr_data_source *old = cursor->clip;
		clip_handle_destroy(&cursor->clip_destroy, NULL);
		wlr_data_source_destroy(old);
	}
}

/* This cursor has that on its clipboard now (NULL: nothing), from that app. */
static void clip_take(struct qoo_cursor *cursor, struct wlr_data_source *source,
		struct qoo_cseat *from) {
	qoo_clip_drop(cursor);
	if (source) {
		cursor->clip_generation++;
		cursor->clip = source;
		cursor->clip_from = from;
		cursor->clip_destroy.notify = clip_handle_destroy;
		wl_signal_add(&source->events.destroy, &cursor->clip_destroy);
	}
	/* Show the new clipboard to every app this cursor is typing in. */
	struct qoo_cseat *other;
	wl_list_for_each(other, &cursor->server->cseats, link) {
		if (other->keyboard_owner == cursor || other == from) {
			qoo_clip_offer(other, cursor);
		}
	}
}

/* A loan of somebody's existing cursor would mix two people's copies.
 * Only the program's own cursor has an independent selection. */
bool qoo_clip_allowed(struct qoo_cursor *cursor, struct qoo_grant *grant) {
	return grant && grant->own_cursor && !grant->guest && !grant->view &&
		cursor && cursor->id == grant->cursor && cursor->who && cursor->who->agent &&
		!cursor->who->stays && !cursor->who->seat;
}

static bool clip_window(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	if (!window || !window->mapped || !window->output || !window->cseat ||
			(cursor->fence && cursor->fence != window->output) ||
			!qoo_desktop_open_to(window->output, window->desktop, cursor) ||
			!qoo_may_use(cursor, window)) {
		return false;
	}
	struct qoo_cseat *cs = window->cseat;
	struct qoo_toplevel *other;
	wl_list_for_each(other, &cs->server->toplevels, link) {
		/* (Which of its windows an app copied in, it does not say.) */
		if (other != window && other->cseat == cs && other->mapped &&
				!qoo_may_use(cursor, other)) {
			return false;
		}
	}
	struct qoo_layer *layer;
	wl_list_for_each(layer, &cs->server->layers, link) {
		if (layer->cseat == cs && layer->mapped) {
			return false;
		}
	}
	return true;
}

bool qoo_clip_readable(struct qoo_cursor *cursor, struct qoo_grant *grant) {
	if (!qoo_clip_allowed(cursor, grant) || grant->paused || cursor->server->locked ||
			!qoo_cursor_live(cursor) || qoo_overview_at(cursor) ||
			!cursor->clip || cursor->clip_grant != grant->id) {
		return false;
	}
	if (!cursor->clip_window) {
		return !cursor->clip_from; // (set by this loan)
	}
	struct qoo_toplevel *window = qoo_toplevel_by_id(cursor->server, cursor->clip_window);
	return clip_window(cursor, window) && window->cseat == cursor->clip_from;
}

/* Attribute an app offer only while the same loan still drives its one
 * window. In particular, a recent actor alone can be out of date. */
static void clip_origin(struct qoo_cursor *cursor, struct qoo_cseat *cs) {
	struct qoo_grant *grant = qoo_lent(cursor);
	struct qoo_toplevel *in = cursor->focus;
	if (!qoo_clip_allowed(cursor, grant) || grant->paused || grant->id != cs->copy_grant ||
			grant->revision != cs->copy_revision || cs->server->locks != cs->copy_locks ||
			!qoo_cursor_live(cursor) || qoo_overview_at(cursor) ||
			cs->keyboard_owner != cursor || qoo_cseat_actor(cs) != cursor ||
			cursor->layer_focus || qoo_cursor_unheard(cursor) ||
			qoo_cursor_typing_target(cursor, NULL) != cs ||
			!clip_window(cursor, in) || in->cseat != cs || in->id != cs->copy_window) {
		return;
	}
	cursor->clip_grant = grant->id;
	cursor->clip_window = in->id;
}

/* A client asked to set the selection (the user copied something). */
void qoo_clip_request(struct qoo_cseat *cs, struct wlr_data_source *source,
		uint32_t serial) {
	struct qoo_cursor *cursor = qoo_cseat_user(cs);
	if (!cursor) {
		/* Nobody is using this client; keep the selection local to it. */
		cs->offered_clip = NULL;
		wlr_seat_set_selection(cs->seat, source, serial);
		return;
	}
	if (source != cursor->clip) {
		clip_take(cursor, source, cs);
		if (source) {
			clip_origin(cursor, cs);
		}
		cs->copy_grant = 0;
	}
}

/* ---- text from outside ----------------------------------------------------- */

#define SLOW_MS 5000 // how long an app may take none of it, or say nothing
#define MOST_MS 15000 // and how long for all of it, if it is to be read here
#define PASTE_BYTES (8 * 1024 * 1024)
#define PIECE 65536

/* What text is called, as apps ask for it: the best first. */
static const char *const text_types[] = {"text/plain;charset=utf-8", "UTF8_STRING",
	"text/plain", "TEXT", "STRING"};

struct text { // (it may be on its way to an app when something else is copied)
	int used, sending;
	size_t size;
	char words[];
};

struct text_source {
	struct wlr_data_source base;
	struct qoo_server *server;
	struct text *text;
};

struct sending {
	struct wl_list link;
	struct qoo_server *server;
	struct text *text;
	size_t at;
	int fd;
	struct wl_event_source *ready, *timer;
};

static void text_drop(struct text *text) {
	if (--text->used == 0) {
		free(text);
	}
}

static void sending_end(struct sending *sending) {
	if (sending->server) {
		wl_list_remove(&sending->link);
		if (--sending->text->sending == 0) {
			sending->server->paste_bytes -= sending->text->size;
		}
	}
	if (sending->ready) {
		wl_event_source_remove(sending->ready);
	}
	if (sending->timer) {
		wl_event_source_remove(sending->timer);
	}
	close(sending->fd);
	text_drop(sending->text);
	free(sending);
}

static int sending_late(void *data) {
	sending_end(data);
	return 0;
}

static int sending_step(int fd, uint32_t mask, void *data) {
	struct sending *sending = data;
	struct text *text = sending->text;
	ssize_t n = 0;
	if (sending->at < text->size) {
		n = write(fd, text->words + sending->at, text->size - sending->at);
	}
	if (n > 0) {
		sending->at += (size_t)n;
		if (wl_event_source_timer_update(sending->timer, SLOW_MS) < 0) {
			sending_end(sending);
			return 0;
		}
	}
	if (sending->at == text->size || (n <= 0 && errno != EAGAIN && errno != EINTR)) {
		sending_end(sending); // (it has all of it, or wants no more)
	}
	return 0;
}

static void text_send(struct wlr_data_source *base, const char *mime_type, int32_t fd) {
	struct text_source *source = wl_container_of(base, source, base);
	struct sending *sending = calloc(1, sizeof(*sending));
	int flags = fcntl(fd, F_GETFL);
	if (!sending || flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
		free(sending);
		close(fd);
		return;
	}
	sending->fd = fd;
	sending->text = source->text;
	sending->text->used++;
	struct qoo_server *server = source->server;
	sending->ready = wl_event_loop_add_fd(server->loop, fd, WL_EVENT_WRITABLE,
		sending_step, sending);
	sending->timer = wl_event_loop_add_timer(server->loop, sending_late, sending);
	if (!sending->ready || !sending->timer ||
			wl_event_source_timer_update(sending->timer, SLOW_MS) < 0) {
		sending_end(sending);
		return;
	}
	/* Several requests can be reading the same bytes. Count those once.
	 * Let the oldest go first, however many cursors are pasting. */
	sending->server = server;
	wl_list_insert(server->pastes.prev, &sending->link);
	if (sending->text->sending++ == 0) {
		server->paste_bytes += sending->text->size;
	}
	while (server->paste_bytes > PASTE_BYTES) {
		struct sending *first = wl_container_of(server->pastes.next, first, link);
		sending_end(first);
	}
}

static void text_destroy(struct wlr_data_source *base) {
	struct text_source *source = wl_container_of(base, source, base);
	text_drop(source->text);
	free(source);
}

static const struct wlr_data_source_impl text_impl = {
	.send = text_send,
	.destroy = text_destroy,
};

/* Put text on a cursor's clipboard, as if it had been copied there. */
bool qoo_clip_set(struct qoo_cursor *cursor, const char *words) {
	size_t size = strlen(words);
	if (size == 0) {
		clip_take(cursor, NULL, NULL);
		return true;
	}
	struct text_source *source = calloc(1, sizeof(*source));
	if (!source) {
		return false;
	}
	source->server = cursor->server;
	source->text = malloc(sizeof(*source->text) + size);
	if (!source->text) {
		free(source);
		return false;
	}
	wlr_data_source_init(&source->base, &text_impl);
	source->text->used = 1;
	source->text->sending = 0;
	source->text->size = size;
	memcpy(source->text->words, words, size);
	for (size_t i = 0; i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		if (!add_type(&source->base, text_types[i])) {
			wlr_data_source_destroy(&source->base);
			return false;
		}
	}
	clip_take(cursor, &source->base, NULL);
	return true;
}

struct qoo_clip_read {
	int fd;
	char *words;
	size_t size, capacity;
	struct wl_event_source *ready, *timer;
	uint32_t since, limit;
	bool gone;
	struct wl_listener source_destroy;
	qoo_clip_done done;
	void *data;
};

/* A writer may close and exit before we read even its first byte.
 * With the pipe already closed, read it to EOF. With a writer still
 * attached, finish outside this signal without waiting for it. */
static void read_source_gone(struct wl_listener *listener, void *data) {
	struct qoo_clip_read *read = wl_container_of(listener, read, source_destroy);
	struct pollfd pipe = {.fd = read->fd, .events = POLLIN};
	int result;
	do {
		result = poll(&pipe, 1, 0);
	} while (result < 0 && errno == EINTR);
	if (result <= 0 || !(pipe.revents & POLLHUP)) {
		read->gone = true;
		wl_event_source_timer_update(read->timer, 1);
	}
	wl_list_remove(&read->source_destroy.link);
	wl_list_init(&read->source_destroy.link);
}

/* Nobody waits for it any more. */
void qoo_clip_read_end(struct qoo_clip_read *read) {
	wl_list_remove(&read->source_destroy.link);
	if (read->ready) {
		wl_event_source_remove(read->ready);
	}
	if (read->timer) {
		wl_event_source_remove(read->timer);
	}
	close(read->fd);
	free(read->words);
	free(read);
}

static void read_done(struct qoo_clip_read *read, const char *why) {
	if (!why) {
		if (read->size && !read->words[read->size - 1]) {
			read->size--;
		}
		if (memchr(read->words, 0, read->size)) {
			why = "this is not text";
		}
		read->words[read->size] = '\0';
	}
	read->done(read->data, why ? NULL : read->words, why);
	qoo_clip_read_end(read);
}

static int read_late(void *data) {
	struct qoo_clip_read *read = data;
	read_done(read, read->gone ? "what was copied is not there any more" :
		"the app it was copied in does not answer");
	return 0;
}

static int read_step(int fd, uint32_t mask, void *data) {
	struct qoo_clip_read *job = data;
	if (job->gone) {
		return read_late(job);
	}
	if (job->size == job->capacity && job->capacity < QOO_CLIP_MOST + 1) {
		size_t more = job->capacity ? 2 * job->capacity : 4096;
		if (more > QOO_CLIP_MOST + 1) {
			more = QOO_CLIP_MOST + 1;
		}
		char *words = realloc(job->words, more);
		if (!words) {
			read_done(job, "out of memory");
			return 0;
		}
		job->capacity = more;
		job->words = words;
	}
	/* At the limit a single trailing NUL is still allowed. Check for EOF
	 * with one byte outside the buffer when even that place is taken. */
	size_t room = job->capacity - job->size;
	char extra;
	ssize_t n = room ? read(fd, job->words + job->size, room > PIECE ? PIECE : room) :
		read(fd, &extra, 1);
	if (n == 0) {
		/* When the last read filled the buffer, the growth above has made
		 * room for the terminator, or the last byte is itself a NUL. */
		read_done(job, NULL);
	} else if (n > 0) {
		if (!room) {
			read_done(job, "this is not text");
			return 0;
		}
		job->size += (size_t)n;
		if (job->size > QOO_CLIP_MOST && job->words[job->size - 1]) {
			read_done(job, "that is too much text");
			return 0;
		}
		uint32_t took = qoo_now_msec() - job->since;
		if (took >= job->limit) { // (also if a byte comes now and then)
			return read_late(job);
		}
		uint32_t left = job->limit - took;
		if (wl_event_source_timer_update(job->timer, left < SLOW_MS ?
				(int)left : SLOW_MS) < 0) {
			read_done(job, "could not wait for the text");
		}
	} else if (errno != EAGAIN && errno != EINTR) {
		read_done(job, "it could not be read");
	}
	return 0;
}

/* NULL means it did not start: why says why, and done is not called. */
struct qoo_clip_read *qoo_clip_read(struct qoo_cursor *cursor, qoo_clip_done done,
		void *data, const char **why) {
	const char *type = NULL;
	for (size_t i = 0; cursor->clip && !type && i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		char **mime;
		wl_array_for_each(mime, &cursor->clip->mime_types) {
			if (!strcasecmp(*mime, text_types[i])) {
				type = *mime; // ask for the spelling that was offered
				break;
			}
		}
	}
	int ends[2];
	if (!type) {
		*why = "there is no text on that clipboard";
		return NULL;
	}
	*why = "could not start reading the clipboard";
	if (pipe2(ends, O_CLOEXEC) != 0) {
		return NULL;
	}
	if (fcntl(ends[0], F_SETFL, O_NONBLOCK) < 0) { // (ours only)
		close(ends[0]);
		close(ends[1]);
		return NULL;
	}
	struct qoo_clip_read *read = calloc(1, sizeof(*read));
	if (!read) {
		*why = "out of memory";
		close(ends[0]);
		close(ends[1]);
		return NULL;
	}
	read->fd = ends[0];
	const char *wait = getenv("QOO_CLIP_MS"); // shorter in the tests
	int ms = wait ? atoi(wait) : 0;
	read->limit = ms > 0 && ms < MOST_MS ? ms : MOST_MS;
	read->done = done;
	read->data = data;
	read->since = qoo_now_msec();
	read->source_destroy.notify = read_source_gone;
	wl_signal_add(&cursor->clip->events.destroy, &read->source_destroy);
	read->ready = wl_event_loop_add_fd(cursor->server->loop, ends[0], WL_EVENT_READABLE,
		read_step, read);
	read->timer = wl_event_loop_add_timer(cursor->server->loop, read_late, read);
	if (!read->ready || !read->timer || wl_event_source_timer_update(read->timer,
			read->limit < SLOW_MS ? (int)read->limit : SLOW_MS) < 0) {
		close(ends[1]);
		qoo_clip_read_end(read);
		return NULL;
	}
	wlr_data_source_send(cursor->clip, type, ends[1]); // (which closes that end)
	return read;
}
