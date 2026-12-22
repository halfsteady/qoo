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
 */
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
	if (source == cursor->clip) {
		return;
	}
	qoo_clip_drop(cursor);
	if (source) {
		cursor->clip = source;
		cursor->clip_from = cs;
		cursor->clip_destroy.notify = clip_handle_destroy;
		wl_signal_add(&source->events.destroy, &cursor->clip_destroy);
	}
	/* Show the new clipboard to every app this cursor is typing in. */
	struct qoo_cseat *other;
	wl_list_for_each(other, &cs->server->cseats, link) {
		if (other->keyboard_owner == cursor || other == cs) {
			qoo_clip_offer(other, cursor);
		}
	}
}
