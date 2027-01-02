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
 * An app that has copied something pastes that by itself, whatever it is offered. So
 * when somebody else types in the same app, what was copied there is held here from
 * then on, and the app is told that it is no longer the one (see qoo_clip_others).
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

static bool add_type(struct wl_array *types, const char *name) {
	char *copy = strdup(name);
	if (!copy) {
		return false;
	}
	char **slot = wl_array_add(types, sizeof(*slot));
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
		if (!add_type(&proxy->base.mime_types, *mime)) {
			wlr_data_source_destroy(&proxy->base);
			return NULL;
		}
	}
	proxy->real = real;
	proxy->real_destroy.notify = proxy_handle_real_destroy;
	wl_signal_add(&real->events.destroy, &proxy->real_destroy);
	return proxy;
}

/* wlroots takes no answer of an app that is older than what its seat was offered since.
 * That can be one for another cursor, so here it hears of an offer as if it were long ago,
 * and what is too late is said below. */
#define LONG_AGO (UINT32_MAX / 4)

/* Whose clipboard is it that this cursor has? What an admin at a monitor copies in somebody's
 * own desktop is on their own, for when they are back (visit.c). */
struct qoo_cursor *qoo_clip_owner(struct qoo_cursor *cursor) {
	struct qoo_cursor *driver = cursor && cursor->visits ? qoo_visit_driver(cursor) : NULL;
	return driver ? driver : cursor;
}

uint64_t qoo_clip_generation(struct qoo_cursor *cursor) {
	return qoo_clip_owner(cursor)->clip_generation;
}

static void clip_show(struct qoo_cseat *cs, struct wlr_data_source *real) {
	if (cs->offered_clip == real && (real || !cs->seat->selection_source)) {
		return;
	}
	struct qoo_clip_proxy *proxy = real ? proxy_create(real) : NULL;
	/* Even if there is no room for this offer, take the previous one away. */
	cs->offered_clip = proxy ? real : NULL;
	cs->offered_at = wl_display_next_serial(cs->server->display);
	wlr_seat_set_selection(cs->seat, proxy ? &proxy->base : NULL,
		cs->offered_at - LONG_AGO);
}

/* Make this client's selection mirror the given cursor's clipboard. */
void qoo_clip_offer(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	cursor = qoo_clip_owner(cursor);
	struct wlr_data_source *real = cursor ? cursor->clip : NULL;
	if (real && cs->door && cursor != qoo_door_cursor(cs->door) &&
			cursor->clip_from != cs) {
		real = NULL; // (a person's, in an agent's program: see qoo_clip_paste)
	}
	clip_show(cs, real);
}

/* The person at this cursor is pasting what they copied into it. */
void qoo_clip_paste(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	clip_show(cs, qoo_clip_owner(cursor)->clip);
}

/* Somebody else has it in hand now: so what it pastes is another thing. */
void qoo_clip_turn(struct qoo_cursor *cursor) {
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &cursor->server->cseats, link) {
		if (cs->keyboard_owner == cursor) {
			qoo_clip_offer(cs, cursor);
		}
	}
}

/* The app has thought that the clipboard was its own. Say again what there is on it for
 * the one who types there, also if that is what it was offered last. */
static void clip_tell(struct qoo_cseat *cs) {
	if (!cs->keyboard_owner) {
		return;
	}
	if (!cs->seat->selection_source) {
		/* (That there is nothing it would not hear, if that is no change.) */
		struct qoo_clip_proxy *nothing = calloc(1, sizeof(*nothing));
		if (nothing) {
			wlr_data_source_init(&nothing->base, &proxy_impl);
			wlr_seat_set_selection(cs->seat, &nothing->base, 0);
		}
	}
	cs->offered_clip = NULL;
	qoo_clip_offer(cs, cs->keyboard_owner);
}

static void keep_start(struct qoo_cursor *cursor, bool persist);
static struct wlr_data_source *keep_saved(struct qoo_cursor *cursor);
static void keep_end(struct qoo_cursor *cursor);

static void clip_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, clip_destroy);
	struct wlr_data_source *gone = cursor->clip;
	struct qoo_cseat *from = cursor->clip_from;
	struct wlr_data_source *saved = keep_saved(cursor);
	keep_end(cursor);
	wl_list_remove(&cursor->clip_destroy.link);
	cursor->clip = saved;
	if (saved) {
		wl_signal_add(&saved->events.destroy, &cursor->clip_destroy);
	}
	cursor->clip_from = NULL;
	cursor->clip_grant = cursor->clip_window = 0;
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &cursor->server->cseats, link) {
		if (cs->offered_clip == gone) {
			cs->offered_clip = NULL;
			/* Replace only existing offers. An agent's program needs a fresh
			 * paste, and the old source may itself be disconnecting. */
			if (saved && cs != from && !cs->door && qoo_clip_owner(cs->keyboard_owner) == cursor) {
				clip_show(cs, saved);
			}
		}
	}
}

/* Forget (and cancel) a cursor's clipboard. */
void qoo_clip_drop(struct qoo_cursor *cursor) {
	if (cursor->clip) {
		struct wlr_data_source *old = cursor->clip;
		keep_end(cursor); // replacement, clear or teardown must win
		clip_handle_destroy(&cursor->clip_destroy, NULL);
		wlr_data_source_destroy(old);
	}
}

/* This cursor has that on its clipboard now (NULL: nothing), from that app. */
static void clip_take(struct qoo_cursor *cursor, struct wlr_data_source *source,
		struct qoo_cseat *from) {
	qoo_clip_drop(cursor);
	cursor->clip_generation++; // (nothing is newer than what was there, too)
	cursor->clip_order = ++cursor->server->clip_order;
	if (source) {
		cursor->clip = source;
		cursor->clip_from = from;
		cursor->clip_destroy.notify = clip_handle_destroy;
		wl_signal_add(&source->events.destroy, &cursor->clip_destroy);
	}
	/* Show the new clipboard to every app this cursor is typing in. (Not to the one it
	 * comes from, if somebody else has gone on to type there.) */
	struct qoo_cseat *other;
	wl_list_for_each(other, &cursor->server->cseats, link) {
		if (qoo_clip_owner(other->keyboard_owner) == cursor || (other == from && !other->keyboard_owner)) {
			qoo_clip_offer(other, cursor);
		}
	}
	struct qoo_cursor *here;
	wl_list_for_each(here, &cursor->server->cursors, link) {
		if (source && from && qoo_clip_owner(here) != cursor && (here->pointer_cseat == from ||
				qoo_cursor_typing_target(here, NULL) == from)) {
			keep_start(cursor, false);
			break;
		}
	}
	if (source) {
		qoo_cliplink_copied(cursor);
	}
}

/* From somewhere else, or (NULL) taken away again. */
void qoo_clip_put(struct qoo_cursor *cursor, struct wlr_data_source *source) {
	clip_take(cursor, source, NULL);
}

void qoo_clip_record(struct qoo_server *server, struct qoo_grant *grant, bool read) {
	if (read) {
		grant->clip_reads++;
	} else {
		grant->clip_writes++;
	}
	grant->clip_last_read = read;
	qoo_panel_update(server);
}

/* A loan of somebody's existing cursor would mix two people's copies.
 * Only the program's own cursor has an independent selection. */
bool qoo_clip_allowed(struct qoo_cursor *cursor, struct qoo_grant *grant) {
	return grant && grant->own_cursor && !grant->guest && !grant->view &&
		cursor && cursor->id == grant->cursor && cursor->who && cursor->who->agent &&
		!cursor->who->stays && !cursor->who->seat;
}

/* May it use that window, and all others of the same app? (In which of them something
 * was copied, the app does not say.) */
static bool clip_window(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	if (!window || !window->mapped || !window->cseat) {
		return false;
	}
	struct qoo_cseat *cs = window->cseat;
	struct qoo_toplevel *other;
	wl_list_for_each(other, &cs->server->toplevels, link) {
		if (other->cseat == cs && other->mapped &&
				(!other->output || !qoo_has(qoo_level_told(cursor, other), QOO_USE))) {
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

/* What an app offers came of this loan only if that is what drives the app now, in the
 * window where it last did something. (Who last did is not enough: it can be long ago.) */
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

/* What did the app get that serial with? NULL: nothing that is known. */
static struct qoo_told *told_with(struct qoo_cseat *cs, uint32_t serial) {
	for (unsigned int i = 0; i < QOO_TOLD && i < cs->ntold; i++) {
		struct qoo_told *told = &cs->told[(cs->ntold - 1 - i) % QOO_TOLD];
		if ((int32_t)(serial - told->first) >= 0 && (int32_t)(told->last - serial) >= 0) {
			return told;
		}
	}
	return NULL;
}

/* Whoever did that: what the app copies for it goes to them, whoever is there by now.
 * NULL: to nobody, as they have gone, have copied something else since, or may not use
 * the app any more. An agent's program has little time: it is not to change what is on
 * somebody's clipboard when they have long been elsewhere. */
static struct qoo_cursor *told_by(struct qoo_cseat *cs, struct qoo_told *told) {
	struct qoo_cursor *cursor, *who = NULL;
	wl_list_for_each(cursor, &cs->server->cursors, link) {
		if (cursor->serial == told->who) {
			who = cursor;
		}
	}
	if (!who || qoo_clip_generation(who) != told->clip || (cs->door &&
			qoo_cursor_typing_target(who, NULL) != cs && qoo_now_msec() - told->at > 5000)) {
		return NULL;
	}
	bool windows = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &cs->server->toplevels, link) {
		if (toplevel->cseat == cs && toplevel->mapped) {
			if (qoo_may_use(who, toplevel)) {
				return qoo_clip_owner(who);
			}
			windows = true;
		}
	}
	return windows ? NULL : qoo_clip_owner(who);
}

/* A client asked to set the selection (the user copied something). It answers in its own
 * time: the serial says what that is an answer to. */
void qoo_clip_request(struct qoo_cseat *cs, struct wlr_data_source *source,
		uint32_t serial) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &cs->server->cursors, link) {
		if (source && cursor->clip == source) {
			return; // (some say it twice)
		}
	}
	struct qoo_told *told = told_with(cs, serial);
	bool late = false;
	if (told) {
		cursor = told_by(cs, told);
		late = !cursor;
	} else {
		cursor = qoo_clip_owner(qoo_cseat_user(cs));
		late = cs->seat->selection_source && (int32_t)(serial - cs->offered_at) < 0;
	}
	if (late) {
		if (source) {
			wlr_data_source_destroy(source);
			clip_tell(cs);
		}
		return;
	}
	if (!cursor) {
		/* Nobody is using this client; keep the selection local to it. */
		cs->offered_clip = NULL;
		cs->offered_at = serial;
		wlr_seat_set_selection(cs->seat, source, serial - LONG_AGO);
		return;
	}
	if (source != cursor->clip) {
		clip_take(cursor, source, cs);
	}
	/* (An answer for one is not one for whoever did something there after them.) */
	if (!told || told == &cs->told[(cs->ntold - 1) % QOO_TOLD]) {
		if (cursor->clip) {
			clip_origin(cursor, cs);
		}
		cs->copy_grant = 0;
	}
	if (told) {
		/* Wait for an actual offer in answer to a copy key or button.
		 * By the time a client closes it may be too late to ask. */
		if (cursor->clip && !cs->door && !cs->server->locked &&
				cursor->who && !cursor->who->agent && !qoo_lent(cursor) &&
				(int32_t)(serial - told->copy_first) >= 0 &&
				(int32_t)(told->copy_last - serial) >= 0) {
			keep_start(cursor, true);
		}
		told->clip = cursor->clip_generation; // (there may be more to come of it)
	}
}

/* ---- text from outside ----------------------------------------------------- */

#define SLOW_MS 5000 // how long an app may take none of it, or say nothing
#define MOST_MS 15000 // and how long for all of it, if it is to be read here
#define KEEP_BYTES (8 * 1024 * 1024) // the most there is of one
#define PASTE_BYTES (4 * KEEP_BYTES) // and of all that are being pasted
#define PIECE 65536
#define KEEP_PARTS 16 // of what is not only text, so many kinds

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
	struct text *text; // under all the names there are for that
	/* What is no text, or not only: held here for the app it was copied in. */
	struct part {
		char *type;
		struct text *data;
	} parts[KEEP_PARTS];
	int nparts;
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
		/* (First is whoever has taken none of it for longest.) */
		wl_list_remove(&sending->link);
		wl_list_insert(sending->server->pastes.prev, &sending->link);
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

bool qoo_clip_is_text(const char *type) {
	for (size_t i = 0; i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		if (!strcasecmp(type, text_types[i])) {
			return true;
		}
	}
	return false;
}

static struct text *text_as(struct text_source *source, const char *type) {
	for (int i = 0; i < source->nparts; i++) {
		if (!strcmp(source->parts[i].type, type)) {
			return source->parts[i].data;
		}
	}
	return qoo_clip_is_text(type) ? source->text : NULL;
}

static void text_send(struct wlr_data_source *base, const char *mime_type, int32_t fd) {
	struct text_source *source = wl_container_of(base, source, base);
	struct text *text = text_as(source, mime_type);
	struct sending *sending = text ? calloc(1, sizeof(*sending)) : NULL;
	int flags = fcntl(fd, F_GETFL);
	if (!sending || flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
		free(sending);
		close(fd);
		return;
	}
	sending->fd = fd;
	sending->text = text;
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
	 * If it is too much, the one that has stood still for longest ends. */
	sending->server = server;
	wl_list_insert(server->pastes.prev, &sending->link);
	if (sending->text->sending++ == 0) {
		server->paste_bytes += sending->text->size;
	}
	/* (Not the one that has just begun: a picture of a big screen can be more.) */
	const char *few = getenv("QOO_CLIP_MB");
	size_t most = few ? (size_t)atoi(few) * 1024 * 1024 : PASTE_BYTES;
	while (server->paste_bytes > most && server->pastes.next != server->pastes.prev) {
		struct sending *first = wl_container_of(server->pastes.next, first, link);
		sending_end(first);
	}
}

static void text_destroy(struct wlr_data_source *base) {
	struct text_source *source = wl_container_of(base, source, base);
	for (int i = 0; i < source->nparts; i++) {
		free(source->parts[i].type);
		text_drop(source->parts[i].data);
	}
	if (source->text) {
		text_drop(source->text);
	}
	free(source);
}

static const struct wlr_data_source_impl text_impl = {
	.send = text_send,
	.destroy = text_destroy,
};

/* Put text on a cursor's clipboard, as if it had been copied there. */
bool qoo_clip_set(struct qoo_cursor *cursor, const char *words) {
	cursor = qoo_clip_owner(cursor);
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
	if (!qoo_clip_add_type(&source->base, "text/plain")) {
		wlr_data_source_destroy(&source->base);
		return false;
	}
	clip_take(cursor, &source->base, NULL);
	return true;
}

/* And a picture: that is a PNG. */
bool qoo_clip_set_picture(struct qoo_cursor *cursor, const void *png, size_t size) {
	cursor = qoo_clip_owner(cursor);
	struct text_source *source = calloc(1, sizeof(*source));
	struct text *data = source ? malloc(sizeof(*data) + size) : NULL;
	char *type = data ? strdup("image/png") : NULL;
	if (!type) {
		free(data);
		free(source);
		return false;
	}
	wlr_data_source_init(&source->base, &text_impl);
	source->server = cursor->server;
	*data = (struct text){.used = 1, .size = size};
	memcpy(data->words, png, size);
	source->parts[source->nparts++] = (struct part){type, data};
	if (!add_type(&source->base.mime_types, type)) {
		wlr_data_source_destroy(&source->base);
		return false;
	}
	clip_take(cursor, &source->base, NULL);
	return true;
}

/* What does it offer its text as? In the spelling that it did, and the best of them. */
static const char *text_type(struct wlr_data_source *source) {
	for (size_t i = 0; i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		char **mime;
		wl_array_for_each(mime, &source->mime_types) {
			if (!strcasecmp(*mime, text_types[i])) {
				return *mime;
			}
		}
	}
	return NULL;
}

/* What it calls that type; NULL if it has none of it. */
const char *qoo_clip_type(struct wlr_data_source *source, const char *type) {
	if (qoo_clip_is_text(type)) {
		return text_type(source);
	}
	char **mime;
	wl_array_for_each(mime, &source->mime_types) {
		if (!strcmp(*mime, type)) {
			return *mime;
		}
	}
	return NULL;
}

/* Has a password manager marked it as secret? (What the mark itself says is never asked for.) */
bool qoo_clip_secret(struct wlr_data_source *source) {
	char **mime;
	wl_array_for_each(mime, &source->mime_types) {
		if (!strcasecmp(*mime, "x-kde-passwordManagerHint")) {
			return true;
		}
	}
	return false;
}

/* Offer that type: text under all the names there are for it. */
bool qoo_clip_add_type(struct wlr_data_source *source, const char *type) {
	if (!qoo_clip_is_text(type)) {
		return add_type(&source->mime_types, type);
	}
	for (size_t i = 0; i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		if (!add_type(&source->mime_types, text_types[i])) {
			return false;
		}
	}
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
	qoo_clip_picture_done picture;
	void *data;
};

static bool writer_gone(int fd) {
	struct pollfd pipe = {.fd = fd, .events = POLLIN};
	int result;
	do {
		result = poll(&pipe, 1, 0);
	} while (result < 0 && errno == EINTR);
	return result > 0 && (pipe.revents & POLLHUP);
}

/* A writer may close and exit before we read even its first byte.
 * With the pipe already closed, read it to EOF. With a writer still
 * attached, finish outside this signal without waiting for it. */
static void read_source_gone(struct wl_listener *listener, void *data) {
	struct qoo_clip_read *read = wl_container_of(listener, read, source_destroy);
	if (!writer_gone(read->fd)) {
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
	if (read->picture) {
		char *png = why ? NULL : read->words;
		if (png) read->words = NULL;
		read->picture(read->data, png, why ? 0 : read->size, why);
		qoo_clip_read_end(read);
		return;
	}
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
	size_t limit = job->picture ? QOO_CLIP_PNG_MOST : QOO_CLIP_MOST + 1;
	if (job->size == job->capacity && job->capacity < limit) {
		size_t more = job->capacity ? 2 * job->capacity : 4096;
		if (more > limit) {
			more = limit;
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
			read_done(job, job->picture ? "that picture is too large" : "this is not text");
			return 0;
		}
		job->size += (size_t)n;
		if (!job->picture && job->size > QOO_CLIP_MOST && job->words[job->size - 1]) {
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
			read_done(job, job->picture ? "could not wait for the picture" :
				"could not wait for the text");
		}
	} else if (errno != EAGAIN && errno != EINTR) {
		read_done(job, "it could not be read");
	}
	return 0;
}

/* NULL means it did not start: why says why, and done is not called. */
static struct qoo_clip_read *clip_read(struct qoo_cursor *cursor, qoo_clip_done done,
		qoo_clip_picture_done picture, void *data, const char **why) {
	cursor = qoo_clip_owner(cursor);
	const char *type = cursor->clip ?
		qoo_clip_type(cursor->clip, picture ? "image/png" : "text/plain") : NULL;
	int ends[2];
	if (!type) {
		*why = picture ? "there is no PNG on that clipboard" : "there is no text on that clipboard";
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
	read->picture = picture;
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

struct qoo_clip_read *qoo_clip_read(struct qoo_cursor *cursor, qoo_clip_done done,
		void *data, const char **why) {
	return clip_read(cursor, done, NULL, data, why);
}

struct qoo_clip_read *qoo_clip_read_picture(struct qoo_cursor *cursor, qoo_clip_picture_done done,
		void *data, const char **why) {
	return clip_read(cursor, NULL, done, data, why);
}

/* ---- PRIMARY: selecting and middle-clicking --------------------------------
 *
 * Independent of the regular clipboard. Only the bounded pipe reader and
 * writer above are shared. The native source stays with the selecting app
 * until another selection or an actual middle press in that same app.
 * A seat gets a proxy only for a paste, never for passing over an app. */
struct qoo_primary {
	struct qoo_cursor *by;
	struct qoo_primary_event origin;
	struct wlr_primary_selection_source *native;
	struct wl_listener destroy;
	struct qoo_clip_read *reading;
	struct text *held;
};

struct primary_offer {
	struct wlr_primary_selection_source base;
	struct qoo_cseat *cs;
	struct qoo_primary_event to;
};

static struct qoo_cursor *primary_owner(struct qoo_server *server,
		const struct qoo_primary_event *e) {
	if (server->locked || e->locks != server->locks) return NULL;
	struct qoo_cursor *by;
	wl_list_for_each(by, &server->cursors, link) {
		if (by->serial != e->who) continue;
		struct qoo_grant *g = qoo_grant_for_cursor(server, by->id);
		if (by->primary_generation != e->generation || (g ? g->id : 0) != e->grant ||
				(g && (!g->own_cursor || g->paused || g->view || g->revision != e->revision))) {
			return NULL;
		}
		struct qoo_toplevel *w = qoo_toplevel_by_id(server, e->window);
		return w && w->mapped && w->opening == e->opening && w->output &&
			qoo_may_use(by, w) && qoo_has(qoo_level_told(by, w), QOO_USE) ? by : NULL;
	}
	return NULL;
}

static struct qoo_primary_event primary_event(struct qoo_cursor *by,
		struct qoo_toplevel *w) {
	struct qoo_grant *g = qoo_grant_for_cursor(by->server, by->id);
	return (struct qoo_primary_event){.who = by->serial, .generation = by->primary_generation,
		.window = w->id, .opening = w->opening, .locks = by->server->locks,
		.grant = g ? g->id : 0, .revision = g ? g->revision : 0, .at = qoo_now_msec()};
}

void qoo_primary_told(struct qoo_cseat *cs, struct qoo_cursor *by,
		uint32_t first, uint32_t last) {
	if (!by->focus || by->focus->cseat != cs || by->layer_focus) return;
	struct qoo_primary_event *e = &cs->primary_events[cs->primary_next++ % QOO_TOLD];
	*e = primary_event(by, by->focus);
	e->first = first;
	e->last = last;
}

static void primary_show(struct qoo_cseat *cs, struct primary_offer *offer) {
	cs->primary_by = offer ? offer->to.who : 0;
	/* As for a clipboard proxy, leave room for an earlier answer from
	 * another hand. The PRIMARY event ring decides whether it counts. */
	wlr_seat_set_primary_selection(cs->seat, offer ? &offer->base : NULL,
		wl_display_next_serial(cs->server->display) - LONG_AGO);
}

void qoo_primary_focus(struct qoo_cseat *cs, struct qoo_cursor *by) {
	/* A paste offer is good for that focus only. Removing a proxy
	 * does not cancel an app's native highlight. */
	if (cs->primary_by && (!by || cs->primary_by != by->serial)) {
		primary_show(cs, NULL);
	}
	qoo_primary_near(cs, by, false);
}

static void primary_cancel(struct qoo_primary *p) {
	struct wlr_primary_selection_source *source = p->native;
	if (source) {
		p->native = NULL;
		wl_list_remove(&p->destroy.link);
		wlr_primary_selection_source_destroy(source);
	}
}

void qoo_primary_drop(struct qoo_cursor *by) {
	struct qoo_primary *p = by->primary;
	by->primary = NULL;
	by->primary_generation++;
	if (!p) return;
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &by->server->cseats, link) {
		if (cs->primary_by == by->serial) primary_show(cs, NULL);
	}
	primary_cancel(p);
	if (p->reading) qoo_clip_read_end(p->reading);
	if (p->held) text_drop(p->held);
	free(p);
}

/* A press, release and more keys may all be out before the first
 * answer. Let later serials in this client supersede this selection.
 * An older clear or a reply from another app must not do so. */
static void primary_advance(struct qoo_cseat *cs, struct qoo_primary_event *e,
		struct qoo_cursor *by) {
	uint64_t old = e->generation;
	qoo_primary_drop(by);
	for (int i = 0; i < QOO_TOLD; i++) {
		struct qoo_primary_event *at = &cs->primary_events[i];
		if (at->who == e->who && at->generation == old &&
				(int32_t)(at->first - e->first) >= 0) {
			at->generation = by->primary_generation;
		}
	}
}

static void primary_destroyed(struct wl_listener *listener, void *data) {
	struct qoo_primary *p = wl_container_of(listener, p, destroy);
	wl_list_remove(&p->destroy.link);
	p->native = NULL;
	/* The app has put it away itself, and may be about to say it once more for the
	 * same click: GTK does so for every selection. That is not too late. */
	struct qoo_cursor *by = p->by;
	uint64_t generation = by->primary_generation;
	qoo_primary_drop(by);
	by->primary_generation = generation;
}

void qoo_primary_obey(struct qoo_cursor *by) {
	if (by->primary && !primary_owner(by->server, &by->primary->origin)) {
		qoo_primary_drop(by);
	}
}

static void primary_done(void *data, const char *words, const char *why) {
	struct qoo_primary *p = data;
	p->reading = NULL;
	if (!primary_owner(p->by->server, &p->origin)) {
		qoo_primary_drop(p->by);
		return;
	}
	if (words) {
		size_t n = strlen(words);
		p->held = malloc(sizeof(*p->held) + n);
		if (p->held) {
			*p->held = (struct text){.used = 1, .size = n};
			memcpy(p->held->words, words, n);
		}
	}
	if (!p->native && !p->held) qoo_primary_drop(p->by);
}

static void primary_read(struct qoo_primary *p) {
	if (p->held || p->reading || !p->native) return;
	const char *type = NULL;
	for (size_t i = 0; !type && i < sizeof(text_types) / sizeof(text_types[0]); i++) {
		char **name;
		wl_array_for_each(name, &p->native->mime_types) {
			if (!strcasecmp(*name, text_types[i])) {
				type = *name;
				break;
			}
		}
	}
	int ends[2];
	if (!type || pipe2(ends, O_CLOEXEC) < 0) return;
	struct qoo_clip_read *job = calloc(1, sizeof(*job));
	if (!job) {
		close(ends[0]);
		close(ends[1]);
		return;
	}
	struct wl_event_loop *loop = p->by->server->loop;
	job->fd = ends[0];
	job->data = p;
	job->done = primary_done;
	job->since = qoo_now_msec();
	job->limit = 3000;
	/* This read belongs to p. Intentional native cancellation may
	 * precede EOF, while replacement and withdrawal stop it outright. */
	wl_list_init(&job->source_destroy.link);
	job->timer = wl_event_loop_add_timer(loop, read_late, job);
	job->ready = fcntl(job->fd, F_SETFL, O_NONBLOCK) < 0 ? NULL :
		wl_event_loop_add_fd(loop, job->fd, WL_EVENT_READABLE, read_step, job);
	if (!job->ready || !job->timer || wl_event_source_timer_update(job->timer, 3000) < 0) {
		close(ends[1]);
		qoo_clip_read_end(job);
		return;
	}
	p->reading = job;
	wlr_primary_selection_source_send(p->native, type, ends[1]);
}

/* Get a head start on reading the selection. No waiting, and no
 * cancellation for just typing or moving a pointer. */
void qoo_primary_near(struct qoo_cseat *cs, struct qoo_cursor *here, bool take) {
	if (!here) return;
	struct qoo_cursor *by;
	wl_list_for_each(by, &cs->server->cursors, link) {
		struct qoo_primary *p = by->primary;
		if (by == here || !p || !p->native) continue;
		struct qoo_toplevel *w = qoo_toplevel_by_id(cs->server, p->origin.window);
		if (!w || w->cseat != cs) continue;
		if (!primary_owner(cs->server, &p->origin)) {
			qoo_primary_drop(by);
			continue;
		}
		primary_read(p);
		if (take) {
			primary_cancel(p);
			if (!p->held && !p->reading) qoo_primary_drop(by);
		}
	}
}

static void primary_send(struct wlr_primary_selection_source *base,
		const char *type, int fd) {
	struct primary_offer *offer = wl_container_of(base, offer, base);
	struct qoo_cseat *cs = offer->cs;
	struct qoo_cursor *by = primary_owner(cs->server, &offer->to);
	struct qoo_primary *p = by ? by->primary : NULL;
	if (!p || cs->keyboard_owner != by || qoo_cursor_typing_target(by, NULL) != cs ||
			!by->focus || by->focus->id != offer->to.window ||
			by->focus->cseat != cs || !primary_owner(cs->server, &p->origin)) {
		close(fd);
		return;
	}
	if (p->native) {
		char **name;
		wl_array_for_each(name, &p->native->mime_types) {
			if (!strcmp(type, *name)) {
				wlr_primary_selection_source_send(p->native, type, fd);
				return;
			}
		}
		close(fd);
	} else if (p->held && qoo_clip_is_text(type)) {
		/* text_send retains the bytes independently for the transfer. */
		struct text_source held = {.server = by->server, .text = p->held};
		text_send(&held.base, type, fd);
	} else {
		close(fd);
	}
}

static void primary_free(struct wlr_primary_selection_source *base) {
	struct primary_offer *offer = wl_container_of(base, offer, base);
	free(offer);
}

static const struct wlr_primary_selection_source_impl primary_impl = {
	.send = primary_send,
	.destroy = primary_free,
};

static bool primary_type(struct primary_offer *offer, const char *name) {
	char **slot = wl_array_add(&offer->base.mime_types, sizeof(*slot));
	return slot && (*slot = strdup(name));
}

static struct primary_offer *primary_make(struct qoo_cseat *cs, struct qoo_cursor *by) {
	struct qoo_primary *p = by->primary;
	if (!p || !by->focus || by->focus->cseat != cs || cs->keyboard_owner != by ||
			qoo_cursor_typing_target(by, NULL) != cs) return NULL;
	struct qoo_primary_event to = primary_event(by, by->focus);
	if (!primary_owner(cs->server, &to) || !primary_owner(cs->server, &p->origin)) return NULL;
	struct primary_offer *offer = calloc(1, sizeof(*offer));
	if (!offer) return NULL;
	offer->cs = cs;
	offer->to = to;
	wlr_primary_selection_source_init(&offer->base, &primary_impl);
	if (p->native) {
		char **name;
		wl_array_for_each(name, &p->native->mime_types) {
			if (!primary_type(offer, *name)) goto failed;
		}
	} else if (p->held) {
		for (size_t i = 0; i < sizeof(text_types) / sizeof(text_types[0]); i++) {
			if (!primary_type(offer, text_types[i])) goto failed;
		}
	} else {
		goto failed;
	}
	return offer;
failed:
	wlr_primary_selection_source_destroy(&offer->base);
	return NULL;
}

/* Called only for a middle press that is actually being forwarded. */
void qoo_primary_paste(struct qoo_cseat *cs, struct qoo_cursor *by) {
	qoo_primary_near(cs, by, true);
	primary_show(cs, primary_make(cs, by));
}

void qoo_primary_request(struct qoo_cseat *cs, struct wlr_primary_selection_source *source,
		uint32_t serial) {
	struct qoo_cursor *by;
	wl_list_for_each(by, &cs->server->cursors, link) {
		if (source && by->primary && by->primary->native == source) return;
	}
	struct qoo_primary_event *e = NULL;
	for (unsigned i = 0; i < QOO_TOLD; i++) {
		struct qoo_primary_event *at =
			&cs->primary_events[(cs->primary_next - 1 - i) % QOO_TOLD];
		if (at->who && (int32_t)(serial - at->first) >= 0 && (int32_t)(at->last - serial) >= 0) {
			e = at;
			break;
		}
	}
	by = e ? primary_owner(cs->server, e) : NULL;
	if (!by || (cs->door && qoo_now_msec() - e->at > 5000)) {
		if (source) wlr_primary_selection_source_destroy(source);
		return;
	}
	if (!source) {
		/* An app losing a highlight cannot clear a later selection
		 * held for somebody else, or a copy already handed off. */
		if (!by->primary || !by->primary->native ||
				by->primary->origin.window != e->window) return;
		primary_advance(cs, e, by);
		return;
	}
	qoo_primary_near(cs, by, true);
	primary_advance(cs, e, by);
	struct qoo_primary *p = calloc(1, sizeof(*p));
	if (!p) {
		wlr_primary_selection_source_destroy(source);
		return;
	}
	by->primary = p;
	p->by = by;
	p->origin = *e;
	p->native = source;
	p->destroy.notify = primary_destroyed;
	wl_signal_add(&source->events.destroy, &p->destroy);
	if (cs->primary_by) primary_show(cs, NULL);
	/* A second person may have arrived while the answer was on its way. */
	struct qoo_cursor *other;
	wl_list_for_each(other, &cs->server->cursors, link) {
		if (other != by && (other->pointer_cseat == cs || cs->keyboard_owner == other)) {
			primary_read(p);
			break;
		}
	}
}

/* ---- keep a copy for a change of hands or the end of the app --------------- */

#define KEEP_MS 3000 // how long an app may take over all of it

struct qoo_clip_keep {
	struct qoo_cursor *cursor;
	struct text_source *into; // what has been read of it (NULL: there was nothing)
	size_t size;
	bool text_asked, done, persist;
	bool few;    // only what is worth asking for each time something is copied
	size_t next; // of the types that are offered

	char *type; // the one being read, even if the app has gone
	struct wl_array aliases; // text is asked for once, under its best name
	struct text *part;
	size_t room;
	int fd;
	struct wl_event_source *ready, *timer;
};

static int keep_step(int fd, uint32_t mask, void *data);
static bool keep_read(struct qoo_clip_keep *keep, bool ending);

static void keep_shut(struct qoo_clip_keep *keep) {
	if (keep->ready) {
		wl_event_source_remove(keep->ready);
		keep->ready = NULL;
	}
	if (keep->fd >= 0) {
		close(keep->fd);
		keep->fd = -1;
	}
	free(keep->type);
	keep->type = NULL;
	char **mime;
	wl_array_for_each(mime, &keep->aliases) free(*mime);
	wl_array_release(&keep->aliases);
	wl_array_init(&keep->aliases);
	free(keep->part);
	keep->part = NULL;
	keep->room = 0;
}

static void keep_end(struct qoo_cursor *cursor) {
	struct qoo_clip_keep *keep = cursor->clip_keep;
	if (keep) {
		cursor->clip_keep = NULL;
		keep_shut(keep);
		if (keep->timer) {
			wl_event_source_remove(keep->timer);
		}
		if (keep->into) {
			wlr_data_source_destroy(&keep->into->base);
		}
		free(keep);
	}
}

/* It has been read, and somebody else types in that app: hold it from here on. For the
 * one who copied it nothing changes. */
static void keep_settle(struct qoo_cursor *cursor) {
	struct qoo_clip_keep *keep = cursor->clip_keep;
	struct qoo_cseat *from = cursor->clip_from, *cs;
	if (!keep || keep->few || !keep->done || !keep->into || !from || !from->keyboard_owner ||
			qoo_clip_owner(from->keyboard_owner) == cursor) {
		return;
	}
	struct wlr_data_source *old = cursor->clip, *held = &keep->into->base;
	keep->into = NULL;
	keep_end(cursor);
	wl_list_remove(&cursor->clip_destroy.link);
	wl_signal_add(&held->events.destroy, &cursor->clip_destroy);
	cursor->clip = held;
	wl_list_for_each(cs, &cursor->server->cseats, link) {
		if (cs != from && cs->offered_clip == old) {
			clip_show(cs, held);
		}
	}
	/* (Who is just reading it goes on: the app has been asked for that.) */
	struct wl_listener *listener, *next;
	wl_list_for_each_safe(listener, next, &old->events.destroy.listener_list, link) {
		if (listener->notify == read_source_gone) {
			wl_list_remove(&listener->link);
			wl_signal_add(&held->events.destroy, listener);
		}
	}
	wlr_data_source_destroy(old); // now the app is told
	clip_tell(from);
}

/* Only what reached EOF. A closed pipe may still hold the last part.
 * Never wait for a writer or ask the departing app for another part. */
static struct wlr_data_source *keep_saved(struct qoo_cursor *cursor) {
	struct qoo_clip_keep *keep = cursor->clip_keep;
	if (!keep || !keep->persist || !keep->into) return NULL;
	if (keep->part && writer_gone(keep->fd)) {
		while (keep_read(keep, true)) {}
	}
	if (!keep->into->base.mime_types.size) return NULL;
	struct wlr_data_source *saved = &keep->into->base;
	keep->into = NULL;
	return saved;
}

static void keep_done(struct qoo_clip_keep *keep) {
	keep_shut(keep);
	keep->done = true;
	wl_event_source_timer_update(keep->timer, 0);
	struct text_source *into = keep->into;
	if (!into->base.mime_types.size) {
		keep->into = NULL; // (the app stays the one who has it)
		wlr_data_source_destroy(&into->base);
	}
	keep_settle(keep->cursor);
}

static bool keep_ask(struct qoo_clip_keep *keep, const char *type) {
	struct qoo_server *server = keep->cursor->server;
	int ends[2];
	if (pipe2(ends, O_CLOEXEC) != 0) {
		return false;
	}
	keep->fd = ends[0];
	keep->type = strdup(type);
	keep->part = malloc(sizeof(*keep->part));
	keep->ready = keep->type && keep->part && fcntl(ends[0], F_SETFL, O_NONBLOCK) == 0 ?
		wl_event_loop_add_fd(server->loop, ends[0], WL_EVENT_READABLE, keep_step, keep) : NULL;
	if (!keep->ready) {
		close(ends[1]);
		return false;
	}
	*keep->part = (struct text){.used = 1};
	if (qoo_clip_is_text(type)) {
		char **mime;
		wl_array_for_each(mime, &keep->cursor->clip->mime_types) {
			if (qoo_clip_is_text(*mime)) add_type(&keep->aliases, *mime);
		}
	}
	wlr_data_source_send(keep->cursor->clip, type, ends[1]); // (which closes that end)
	return true;
}

/* What has no name of the kind that says what it is (text/html, image/png) is between the
 * parts of one program. And an app can have many, and draw up each only when it is asked:
 * not all of them for every copy, only in case the app goes. */
static bool keep_wants(const struct qoo_clip_keep *keep, const char *name) {
	/* LibreOffice marks its own selection with its process ID. Replaying the
	 * marker makes it paste its current local copy instead of this one. */
	static const char internal[] = "application/x-libreoffice-internal-id-";
	if (!strncmp(name, internal, sizeof(internal) - 1)) {
		return false;
	}
	for (int i = 0; i < keep->into->nparts; i++) {
		if (!strcmp(keep->into->parts[i].type, name)) {
			return false;
		}
	}
	return strchr(name, '/') && !qoo_clip_is_text(name) && (!keep->few || !strcmp(name, "text/html") ||
		!strcmp(name, "text/uri-list") || !strcmp(name, "x-special/gnome-copied-files") ||
		(!strcmp(name, "image/png") && !text_type(keep->cursor->clip)));
}

/* One after the other: the text, and what else there is. */
static void keep_next(struct qoo_clip_keep *keep) {
	keep_shut(keep);
	struct wlr_data_source *clip = keep->cursor->clip;
	const char *type = NULL;
	if (!keep->text_asked) {
		keep->text_asked = true;
		type = text_type(clip);
	}
	char **types = clip->mime_types.data;
	size_t n = clip->mime_types.size / sizeof(*types);
	while (!type && keep->next < n && keep->into->nparts < KEEP_PARTS) {
		const char *name = types[keep->next++];
		type = keep_wants(keep, name) ? name : NULL;
	}
	if (!type || !keep_ask(keep, type)) {
		keep_done(keep);
	}
}

static int keep_late(void *data) {
	keep_done(data);
	return 0;
}

/* True while there is more to read of this part. */
static bool keep_read(struct qoo_clip_keep *keep, bool ending) {
	struct text *part = keep->part;
	if (part->size == keep->room) {
		size_t room = keep->room ? 2 * keep->room : 4096;
		part = realloc(part, sizeof(*part) + room);
		if (!part) return false;
		keep->part = part;
		keep->room = room;
	}
	size_t room = keep->room - part->size;
	ssize_t n = read(keep->fd, part->words + part->size, room > PIECE ? PIECE : room);
	if (n > 0) {
		part->size += (size_t)n;
		return keep->size + part->size <= KEEP_BYTES;
	}
	if (n < 0) return errno == EINTR || (!ending && errno == EAGAIN);
	if (ending && !part->size) return false;
	struct text_source *into = keep->into;
	if (qoo_clip_is_text(keep->type)) {
		into->text = part;
		/* Text is always first. Only now are its names offered. */
		into->base.mime_types = keep->aliases;
		wl_array_init(&keep->aliases);
	} else {
		into->parts[into->nparts++] = (struct part){keep->type, part};
		add_type(&into->base.mime_types, keep->type);
		keep->type = NULL;
	}
	keep->part = NULL;
	keep->size += part->size;
	return false;
}

static int keep_step(int fd, uint32_t mask, void *data) {
	if (!keep_read(data, false)) keep_next(data);
	return 0;
}

static struct text_source *keep_room(struct qoo_server *server) {
	struct text_source *into = calloc(1, sizeof(*into));
	if (into) {
		wlr_data_source_init(&into->base, &text_impl);
		into->server = server;
	}
	return into;
}

static void keep_start(struct qoo_cursor *cursor, bool persist) {
	if (cursor->clip_keep) {
		struct qoo_clip_keep *keep = cursor->clip_keep;
		keep->persist = keep->persist || persist;
		if (persist || !keep->few) {
			return;
		}
		/* Somebody else is coming: now the rest of it too. */
		if (!keep->into && !(keep->into = keep_room(cursor->server))) {
			return;
		}
		keep->few = false;
		keep->next = 0;
		wl_event_source_timer_update(keep->timer, KEEP_MS);
		if (keep->done) {
			keep->done = false;
			keep_next(keep);
		}
		return;
	}
	if (qoo_clip_secret(cursor->clip)) {
		/* When another person takes the keyboard, give up the app's local copy too. */
		struct qoo_cseat *from = cursor->clip_from;
		if (from->keyboard_owner && qoo_clip_owner(from->keyboard_owner) != cursor) {
			qoo_clip_drop(cursor);
			clip_tell(from);
		}
		return;
	}
	struct qoo_clip_keep *keep = calloc(1, sizeof(*keep));
	struct text_source *into = keep_room(cursor->server);
	struct wl_event_source *timer = keep && into ? wl_event_loop_add_timer(
		cursor->server->loop, keep_late, keep) : NULL;
	if (!timer) {
		free(keep);
		if (into) {
			wlr_data_source_destroy(&into->base);
		}
		return;
	}
	keep->cursor = cursor;
	keep->into = into;
	keep->persist = keep->few = persist;
	keep->timer = timer;
	keep->fd = -1;
	cursor->clip_keep = keep;
	wl_event_source_timer_update(timer, KEEP_MS);
	keep_next(keep);
}

/* `here` is in this app, or its pointer has just come there. What others have copied in it
 * is read, so that it is here when somebody types there who is not the one it is for. */
void qoo_clip_others(struct qoo_cseat *cs, struct qoo_cursor *here) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &cs->server->cursors, link) {
		if (here && cursor != qoo_clip_owner(here) && cursor->clip_from == cs && cursor->clip &&
				cursor->clip->impl != &text_impl) {
			keep_start(cursor, false);
			keep_settle(cursor);
		}
	}
}
