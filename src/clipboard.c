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
#include <stdlib.h>
#include <string.h>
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

static struct qoo_clip_proxy *proxy_create(struct wlr_data_source *real) {
	struct qoo_clip_proxy *proxy = calloc(1, sizeof(*proxy));
	wlr_data_source_init(&proxy->base, &proxy_impl);
	char **mime;
	wl_array_for_each(mime, &real->mime_types) {
		char **slot = wl_array_add(&proxy->base.mime_types, sizeof(*slot));
		*slot = strdup(*mime);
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
	cs->offered_clip = real;
	uint32_t serial = wl_display_next_serial(cs->server->display);
	if (real) {
		struct qoo_clip_proxy *proxy = proxy_create(real);
		wlr_seat_set_selection(cs->seat, &proxy->base, serial);
	} else {
		wlr_seat_set_selection(cs->seat, NULL, serial);
	}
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
	}
}

/* ---- text from outside ----------------------------------------------------- */

#define SLOW_MS 5000 // how long an app may take none of it, or say nothing
#define MOST_MS 15000 // and how long for all of it, if it is to be read here
#define OVER_MS 20 // (an app that has just gone may be noticed after what it wrote)
#define PIECE 65536

/* What text is called, as apps ask for it: the best first. */
static const char *const text_types[] = {"text/plain;charset=utf-8", "UTF8_STRING",
	"text/plain", "TEXT", "STRING"};

struct text { // (it may be on its way to an app when something else is copied)
	int used;
	size_t size;
	char words[];
};

struct text_source {
	struct wlr_data_source base;
	struct wl_event_loop *loop;
	struct text *text;
};

struct sending {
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
		wl_event_source_timer_update(sending->timer, SLOW_MS);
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
	if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
		free(sending);
		close(fd);
		return;
	}
	sending->fd = fd;
	sending->text = source->text;
	sending->text->used++;
	sending->ready = wl_event_loop_add_fd(source->loop, fd, WL_EVENT_WRITABLE,
		sending_step, sending);
	sending->timer = wl_event_loop_add_timer(source->loop, sending_late, sending);
	if (!sending->ready || !sending->timer) { // (that is no pipe: a file, say)
		sending_end(sending);
		return;
	}
	wl_event_source_timer_update(sending->timer, SLOW_MS);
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
void qoo_clip_set(struct qoo_cursor *cursor, const char *words) {
	size_t size = strlen(words);
	if (size == 0) {
		clip_take(cursor, NULL, NULL);
		return;
	}
	struct text_source *source = calloc(1, sizeof(*source));
	wlr_data_source_init(&source->base, &text_impl);
	source->loop = cursor->server->loop;
	source->text = malloc(sizeof(*source->text) + size);
	source->text->used = 1;
	source->text->size = size;
	memcpy(source->text->words, words, size);
	for (size_t i = 0; i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		char **slot = wl_array_add(&source->base.mime_types, sizeof(*slot));
		*slot = strdup(text_types[i]);
	}
	clip_take(cursor, &source->base, NULL);
}

struct qoo_clip_read {
	int fd;
	char *words;
	size_t size;
	struct wl_event_source *ready, *timer;
	uint32_t since;
	bool over, gone; // all there is has been read; what it is from is no more
	struct wl_listener source_destroy;
	qoo_clip_done done;
	void *data;
};

/* The app has gone, or something else was copied: what has come may be half of it. */
static void read_source_gone(struct wl_listener *listener, void *data) {
	struct qoo_clip_read *read = wl_container_of(listener, read, source_destroy);
	read->gone = true;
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
	read->words[read->size] = '\0';
	read->done(read->data, why ? NULL : read->words, why);
	qoo_clip_read_end(read);
}

static int read_late(void *data) {
	struct qoo_clip_read *read = data;
	read_done(read, !read->over ? "the app it was copied in does not answer" :
		read->gone ? "what was copied is not there any more" : NULL);
	return 0;
}

static int read_step(int fd, uint32_t mask, void *data) {
	struct qoo_clip_read *job = data;
	job->words = realloc(job->words, job->size + PIECE + 1);
	ssize_t n = read(fd, job->words + job->size, PIECE);
	if (n > 0) {
		job->size += (size_t)n;
		uint32_t took = qoo_now_msec() - job->since;
		wl_event_source_timer_update(job->timer, took + SLOW_MS < MOST_MS ? SLOW_MS :
			took < MOST_MS ? (int)(MOST_MS - took) : 1);
	}
	if (job->size > QOO_CLIP_MOST) {
		read_done(job, "that is too much text");
	} else if (n == 0) {
		job->over = true;
		wl_event_source_remove(job->ready); // (or it says so without end)
		job->ready = NULL;
		wl_event_source_timer_update(job->timer, OVER_MS);
	} else if (n < 0 && errno != EAGAIN && errno != EINTR) {
		read_done(job, "it could not be read");
	}
	return 0;
}

/* Read the text on a cursor's clipboard; `done` gets it, or why not. NULL: there is
 * none (and `done` is not called). */
struct qoo_clip_read *qoo_clip_read(struct qoo_cursor *cursor, qoo_clip_done done,
		void *data) {
	const char *type = NULL;
	for (size_t i = 0; cursor->clip && !type && i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		char **mime;
		wl_array_for_each(mime, &cursor->clip->mime_types) {
			type = !strcmp(*mime, text_types[i]) ? text_types[i] : type;
		}
	}
	int ends[2];
	if (!type || pipe2(ends, O_CLOEXEC) != 0) {
		return NULL;
	}
	fcntl(ends[0], F_SETFL, O_NONBLOCK); // (ours only: an app may not expect it)
	struct qoo_clip_read *read = calloc(1, sizeof(*read));
	read->fd = ends[0];
	read->words = calloc(1, 1);
	read->done = done;
	read->data = data;
	read->since = qoo_now_msec();
	read->source_destroy.notify = read_source_gone;
	wl_signal_add(&cursor->clip->events.destroy, &read->source_destroy);
	read->ready = wl_event_loop_add_fd(cursor->server->loop, ends[0], WL_EVENT_READABLE,
		read_step, read);
	read->timer = wl_event_loop_add_timer(cursor->server->loop, read_late, read);
	if (!read->ready || !read->timer) { // (too much is open)
		close(ends[1]);
		qoo_clip_read_end(read);
		return NULL;
	}
	wl_event_source_timer_update(read->timer, SLOW_MS);
	wlr_data_source_send(cursor->clip, type, ends[1]); // (which closes that end)
	return read;
}
