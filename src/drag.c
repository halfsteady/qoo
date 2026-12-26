/*
 * One pointer drag, two private seats. The original grab stays with the
 * cursor. A foreign app sees a short-lived drag on its own seat, never
 * another client's wl_seat. Only a successful drop extends that offer.
 */
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "qoo.h"

#define COPY WL_DATA_DEVICE_MANAGER_DND_ACTION_COPY
#define FINISH_MS 15000 // for the app to fetch what it was given

struct qoo_drop {
	struct wlr_data_source proxy;
	struct wlr_data_source *real;
	struct wl_listener gone;
	struct qoo_cseat *from, *to;
	struct qoo_cursor *by;
	struct qoo_toplevel *source, *target; // detached on unmap
	struct wl_event_source *timer;
	uint32_t grant, revision;
	bool dropped, finished;
};

static int finish_ms(void) {
	const char *wait = getenv("QOO_DROP_MS"); // shorter in the tests
	int ms = wait ? atoi(wait) : 0;
	return ms > 0 && ms < FINISH_MS ? ms : FINISH_MS;
}

/* As for copying and pasting: it is that window that has to be theirs to use, and not
 * every other one of the app. */
static bool usable(struct qoo_cursor *by, struct qoo_toplevel *window) {
	return window && window->mapped && window->output && qoo_may_use(by, window) &&
		qoo_has(qoo_level_told(by, window), QOO_USE);
}

static bool available(struct qoo_cseat *to, struct qoo_cursor *by) {
	return !to->pointer_owner && (!to->keyboard_owner || to->keyboard_owner == by);
}

static bool allowed(struct qoo_drop *d) {
	struct qoo_cursor *by = d->by;
	struct qoo_grant *g = qoo_grant_for_cursor(by->server, by->id);
	return d->real && !d->finished && !by->server->locked && qoo_cursor_live(by) &&
		!qoo_overview_at(by) && !d->from->door && !d->to->door &&
		(g ? g->id : 0) == d->grant && (!g || (g->own_cursor && !g->paused &&
		!g->view && g->revision == d->revision)) &&
		usable(by, d->source) && usable(by, d->target) &&
		(d->dropped || (d->from->pointer_owner == by && available(d->to, by)));
}

static struct qoo_drop *of(struct wlr_data_source *base) {
	struct qoo_drop *d = wl_container_of(base, d, proxy);
	return d;
}

static bool offered(struct qoo_drop *d, const char *type) {
	char **name;
	wl_array_for_each(name, &d->proxy.mime_types) {
		if (!strcmp(*name, type)) return true;
	}
	return false;
}

static void send_data(struct wlr_data_source *base, const char *type, int32_t fd) {
	struct qoo_drop *d = of(base);
	if (allowed(d) && offered(d, type)) {
		wlr_data_source_send(d->real, type, fd);
	} else {
		close(fd);
	}
}

static void accept_type(struct wlr_data_source *base, uint32_t serial, const char *type) {
	struct qoo_drop *d = of(base);
	if (d->dropped) {
		/* GTK says once more that it takes what it has just been given. That is no
		 * refusal: wlroots would throw the app out when it says it has finished. */
		return;
	}
	if (!allowed(d)) {
		base->accepted = false;
		return;
	}
	if (type && !offered(d, type)) {
		base->accepted = false;
		type = NULL;
	}
	wlr_data_source_accept(d->real, serial, type);
}

static void action(struct wlr_data_source *base, enum wl_data_device_manager_dnd_action a) {
	struct qoo_drop *d = of(base);
	if (!d->dropped && allowed(d)) wlr_data_source_dnd_action(d->real, a);
}

static void dropped(struct wlr_data_source *base) {
	struct qoo_drop *d = of(base);
	if (d->dropped || !allowed(d)) return;
	d->dropped = true;
	wlr_data_source_dnd_drop(d->real);
}

static void finished(struct wlr_data_source *base) {
	struct qoo_drop *d = of(base);
	if (!d->dropped || !allowed(d)) return;
	d->finished = true;
	wlr_data_source_dnd_finish(d->real);
}

/* In the middle of a drag wlroots tells an app nothing of the keyboard: not of a key
 * that is let go of, nor that somebody types elsewhere now. */
void qoo_drag_keys(struct qoo_cseat *cs) {
	if (cs->seat->drag) cs->keys_missed = true;
}

/* It is over: the app hears how things are. (Which keys are down is said to one that
 * comes to be typed in, so it is out of it for a moment if it has missed any.) */
static void keys_again(struct qoo_cseat *cs) {
	if (cs->going) return;
	if (cs->keys_missed) wlr_seat_keyboard_notify_clear_focus(cs->seat);
	cs->keys_missed = false;
	qoo_cseat_sync_keyboard(cs, -1);
}

/* wlroots tears down the destination grab and offers before calling this.
 * A leave during motion never cancels the drag at its origin. */
static void dispose(struct wlr_data_source *base) {
	struct qoo_drop *d = of(base);
	if (d->from->outgoing == d) d->from->outgoing = NULL;
	if (d->to->incoming == d) d->to->incoming = NULL;
	if (d->timer) wl_event_source_remove(d->timer);
	if (!d->dropped) keys_again(d->to);
	if (d->real) {
		wl_list_remove(&d->gone.link);
		if (d->dropped && !d->finished) {
			wlr_data_source_destroy(d->real); // destination abandoned a committed drop
		}
	}
	free(d);
}

static const struct wlr_data_source_impl proxy_impl = {
	.send = send_data,
	.accept = accept_type,
	.dnd_action = action,
	.dnd_drop = dropped,
	.dnd_finish = finished,
	.destroy = dispose,
};

static void source_gone(struct wl_listener *listener, void *data) {
	struct qoo_drop *d = wl_container_of(listener, d, gone);
	wl_list_remove(&d->gone.link);
	d->real = NULL;
	wlr_data_source_destroy(&d->proxy);
}

static int expired(void *data) {
	struct qoo_drop *d = data;
	wlr_data_source_destroy(&d->proxy);
	return 0;
}

static void leave(struct qoo_cseat *from) {
	struct qoo_drop *d = from->outgoing;
	if (d && !d->dropped) {
		wlr_data_source_accept(d->real, 0, NULL);
		wlr_data_source_dnd_action(d->real, WL_DATA_DEVICE_MANAGER_DND_ACTION_NONE);
		wlr_data_source_destroy(&d->proxy);
	}
}

/* A real pointer or keyboard takes priority over an incoming hover. */
void qoo_drag_busy(struct qoo_cseat *cs) {
	if (cs->incoming) leave(cs->incoming->from);
}

static bool enter(struct qoo_cursor *by, struct qoo_cseat *to,
		struct qoo_toplevel *target) {
	struct qoo_cseat *from = by->pointer_cseat;
	struct wlr_data_source *real = from->seat->drag->source;
	struct wlr_seat *seat = to->seat;
	if (!real || !(real->actions & COPY) || !from->drag_window || !target ||
			from->drag_window->cseat != from || from->pointer_owner != by ||
			by->nforwarded != 1 || by->forwarded[0] != from->seat->pointer_state.grab_button ||
			target->cseat != to || from->door || to->door || !available(to, by) ||
			seat->drag || seat->drag_source || seat->pointer_state.button_count ||
			wlr_seat_keyboard_has_grab(seat) || wlr_seat_pointer_has_grab(seat)) return false;
	struct wlr_seat_client *client = wlr_seat_client_for_wl_client(seat, to->client);
	if (!client || wl_list_empty(&client->data_devices)) return false;

	struct qoo_drop *d = calloc(1, sizeof(*d));
	if (!d) return false;
	d->from = from;
	d->to = to;
	d->by = by;
	d->source = from->drag_window;
	d->target = target;
	d->grant = from->drag_grant;
	d->revision = from->drag_revision;
	d->real = real;
	d->gone.notify = source_gone;
	wl_signal_add(&real->events.destroy, &d->gone);
	wlr_data_source_init(&d->proxy, &proxy_impl);
	if (!allowed(d)) goto failed;
	d->proxy.actions = COPY;
	d->proxy.compositor_action = real->compositor_action & COPY;
	char **name;
	wl_array_for_each(name, &real->mime_types) {
		char **slot = wl_array_add(&d->proxy.mime_types, sizeof(*slot));
		if (!slot || !(*slot = strdup(*name))) goto failed;
	}
	d->timer = wl_event_loop_add_timer(by->server->loop, expired, d);
	if (!d->timer) goto failed;
	struct wlr_drag *drag = wlr_drag_create(client, &d->proxy, NULL);
	if (!drag) goto failed;
	from->outgoing = to->incoming = d;
	wlr_seat_start_pointer_drag(seat, drag, wl_display_next_serial(by->server->display));
	return true;
failed:
	wlr_data_source_destroy(&d->proxy);
	return false;
}

bool qoo_drag_motion(struct qoo_cursor *by, struct qoo_cseat *to,
		struct wlr_surface *surface, double sx, double sy, uint32_t time) {
	struct qoo_cseat *from = by->pointer_cseat;
	struct qoo_drop *d = from->outgoing;
	struct qoo_toplevel *target = surface ? qoo_toplevel_of_surface(surface) : NULL;
	if (d && (!to || d->to != to || d->target != target || !allowed(d) ||
			!to->seat->drag || to->seat->drag->source != &d->proxy)) leave(from);
	if (to == from) return false; // native drag
	wlr_seat_pointer_notify_clear_focus(from->seat);
	if (!to || (!from->outgoing && !enter(by, to, target))) return false;
	qoo_hands_point(to, by);
	wlr_seat_pointer_notify_enter(to->seat, surface, sx, sy);
	wlr_seat_pointer_notify_motion(to->seat, time, sx, sy);
	return true;
}

/* A person's own pointer, including on their own screen. A remote
 * control of one desktop or a loan to a program stays as it was. */
bool qoo_drag_in_hand(struct qoo_cursor *by) {
	struct qoo_cseat *cs = by ? by->pointer_cseat : NULL;
	return cs && cs->pointer_owner == by && cs->seat->drag && cs->drag_window &&
		!by->server->locked && !qoo_lent(by) && (!by->guest || by->own) &&
		qoo_cursor_live(by) && (!by->own || qoo_guest_heard(by)) &&
		usable(by, cs->drag_window);
}

/* The pointer leaves the old target, including one in the source app.
 * Keep its original grab and press. On the new desktop the usual pointer
 * update finds what is under it, even on a newly made shadow. */
bool qoo_drag_turn(struct qoo_cursor *by) {
	if (!qoo_drag_in_hand(by)) return false;
	qoo_panel_drag_end(by);
	qoo_drag_motion(by, NULL, NULL, 0, 0, qoo_now_msec());
	return true;
}

void qoo_drag_release(struct qoo_cursor *by, struct qoo_hit *hit, uint32_t time, uint32_t button) {
	struct qoo_cseat *from = by->pointer_cseat;
	struct qoo_drop *d = from->outgoing;
	struct wlr_surface *surface = hit->part == QOO_HIT_SURFACE ? hit->surface : NULL;
	if (d) {
		struct wlr_seat *seat = d->to->seat;
		struct wlr_drag *drag = seat->drag;
		if (allowed(d) && drag && drag->source == &d->proxy &&
				seat->pointer_state.grab == &drag->pointer_grab &&
				drag->focus && drag->focus == surface && drag->focus_client &&
				d->proxy.accepted && d->proxy.current_dnd_action == COPY &&
				wl_event_source_timer_update(d->timer, finish_ms()) == 0) {
			/* (A window that opens for it is theirs.) */
			qoo_cseat_acted(d->to, by);
			/* Pair these inside the grab. There is no synthetic button
			 * to unwind if the pointer leaves before the release. */
			wlr_seat_pointer_notify_button(seat, time, button, WL_POINTER_BUTTON_STATE_PRESSED);
			wlr_seat_pointer_notify_button(seat, time, button, WL_POINTER_BUTTON_STATE_RELEASED);
			if (from->outgoing && from->outgoing->dropped) {
				keys_again(from->outgoing->to);
				wlr_seat_pointer_end_grab(from->seat);
				return;
			}
		}
		leave(from);
	}
	if (from->seat->drag->focus != surface) wlr_seat_pointer_notify_clear_focus(from->seat);
	wlr_seat_pointer_notify_button(from->seat, time, button, WL_POINTER_BUTTON_STATE_RELEASED);
}

void qoo_drag_forget(struct qoo_cursor *by) {
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &by->server->cseats, link) {
		if (cs->outgoing && cs->outgoing->by == by) {
			wlr_data_source_destroy(&cs->outgoing->proxy);
		}
	}
}

void qoo_drag_unmap(struct qoo_toplevel *w) {
	struct qoo_cseat *cs = w->cseat;
	if (cs->incoming && cs->incoming->target == w) wlr_data_source_destroy(&cs->incoming->proxy);
	if (cs->outgoing && cs->outgoing->source == w) wlr_data_source_destroy(&cs->outgoing->proxy);
	if (cs->drag_window == w && cs->pointer_owner) qoo_cursor_leave_cseat(cs->pointer_owner);
}

void qoo_drag_disconnect(struct qoo_cseat *cs) {
	if (cs->incoming) wlr_data_source_destroy(&cs->incoming->proxy);
	if (cs->outgoing) wlr_data_source_destroy(&cs->outgoing->proxy);
}

/* Only the original drag has a picture. The scene helper tracks the
 * surface, its subsurfaces and each new attach offset. The tree is in
 * screen coordinates, outside all the layers used for hit testing. */
void qoo_drag_icon_move(struct qoo_cursor *by) {
	struct qoo_cseat *cs = by->pointer_cseat;
	if (!cs || cs->pointer_owner != by || !cs->drag_icon) return;
	struct wlr_scene_node *node = &cs->drag_icon->node;
	struct qoo_shadow *view = qoo_cursor_view(by);
	wlr_scene_node_set_position(node, (int)by->wlr_cursor->x + (view ? view->dx : 0),
		(int)by->wlr_cursor->y + (view ? view->dy : 0));
	wlr_scene_node_set_enabled(node, by->shown && qoo_cursor_live(by) &&
		!by->server->locked && cs->drag_window && cs->drag_window->mapped &&
		(!by->guest || qoo_guest_heard(by)));
}

static void icon_gone(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, icon_gone);
	wl_list_remove(&cs->icon_gone.link);
	wl_list_remove(&cs->icon_commit.link);
	cs->drag_icon = NULL;
	qoo_audience_touch(cs->server);
}

static void icon_commit(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, icon_commit);
	qoo_audience_touch(cs->server);
}

static void icon_begin(struct qoo_cseat *cs, struct wlr_drag_icon *icon) {
	if (!icon || !cs->drag_window || !cs->pointer_owner) return;
	cs->drag_icon = wlr_scene_drag_icon_create(cs->server->layer_drags, icon);
	if (!cs->drag_icon) return;
	cs->icon_gone.notify = icon_gone;
	wl_signal_add(&cs->drag_icon->node.events.destroy, &cs->icon_gone);
	cs->icon_commit.notify = icon_commit;
	wl_signal_add(&icon->surface->events.commit, &cs->icon_commit);
	qoo_drag_icon_move(cs->pointer_owner);
	qoo_audience_touch(cs->server);
}

static void ended(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, drag_end);
	wl_list_remove(&cs->drag_end.link);
	if (cs->drag_icon) wlr_scene_node_destroy(&cs->drag_icon->node);
	cs->drag_window = NULL;
	if (cs->outgoing && !cs->outgoing->dropped) {
		wlr_data_source_destroy(&cs->outgoing->proxy);
	}
	/* end_grab does not release the button. The default grab has no
	 * pointer focus until the cursor is routed again. */
	struct wlr_seat *seat = cs->seat;
	if (!seat->pointer_state.focused_client && !wlr_seat_pointer_has_grab(seat)) {
		wlr_seat_pointer_notify_button(seat, qoo_now_msec(),
			seat->pointer_state.grab_button, WL_POINTER_BUTTON_STATE_RELEASED);
	}
	if (cs->pointer_owner) qoo_cursor_drag_ended(cs->pointer_owner);
	keys_again(cs);
}

void qoo_drag_start(struct qoo_cseat *cs, struct wlr_seat_request_start_drag_event *event) {
	struct qoo_grant *g = cs->pointer_owner ?
		qoo_grant_for_cursor(cs->server, cs->pointer_owner->id) : NULL;
	cs->drag_window = qoo_toplevel_of_surface(event->origin);
	cs->drag_grant = g ? g->id : 0;
	cs->drag_revision = g ? g->revision : 0;
	cs->drag_end.notify = ended;
	wl_signal_add(&event->drag->events.destroy, &cs->drag_end);
	wlr_seat_start_pointer_drag(cs->seat, event->drag, event->serial);
	icon_begin(cs, event->drag->icon);
	/* The motion that led the app to start dragging may have reached
	 * the bar already. No more motion is needed to make a choice. */
	if (qoo_drag_in_hand(cs->pointer_owner)) qoo_panel_hover(cs->pointer_owner);
}
