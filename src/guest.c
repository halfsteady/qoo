/*
 * Guests: somebody who looks at a desktop from elsewhere (audience.c), and may
 * click and type in some of its windows.
 *
 * A guest comes in by the door of their audience, if that was made for it,
 * with a pointer and a keyboard of their own. For as long as these are there
 * they have a cursor, which people at the desk see like any other, with its
 * name on it, and can pause or send away.
 *
 * What a guest points at is what is there in their picture, and not what is
 * at that place on anybody's screen. Of what is in the picture only the
 * windows they may use take anything, so the panel, launchers, notifications
 * and what is hidden from them are not kept from them by a rule: there is no
 * way to point at them. Nor do their keys do anything but reach the app they
 * have clicked in: no shortcut of qoo's is looked for among them, and nothing
 * they do counts as somebody being at the desk.
 *
 * To use a window is to click, scroll and type in it and in its menus. It is
 * not to move, resize or close it by its frame, or to bring it to the front.
 * And a program is not a wall: whoever may type in a terminal can do there
 * what its owner can.
 */
#include <math.h>
#include <stdlib.h>

#include "qoo.h"

static struct qoo_cursor *cursor_of(struct qoo_server *server, uint32_t audience) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (audience && cursor->guest == audience) {
			return cursor;
		}
	}
	return NULL;
}

/* The loan that stands for an audience's guest, while there is one. */
struct qoo_grant *qoo_guest_grant(struct qoo_server *server, uint32_t audience) {
	struct qoo_cursor *cursor = cursor_of(server, audience);
	return cursor ? qoo_grant_for_cursor(server, cursor->id) : NULL;
}

/* Is anything they do to be heard, as things are? */
bool qoo_guest_heard(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
	struct qoo_output *output = NULL, *at = NULL;
	int desktop = 0;
	if (cursor->own) {
		return grant && !grant->paused && !server->locked;
	}
	return grant && grant->guest == cursor->guest && !grant->paused &&
		!server->locked && qoo_audience_place(server, cursor->guest, &output, &desktop) &&
		qoo_cursor_desktop(cursor, &at) == desktop && at == output;
}

/* Put their pointer, on the desk, where they point: that need not be in sight
 * there, and is then at the edge nearest to it. */
void qoo_guest_place(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
	struct qoo_output *output = NULL, *at = NULL;
	int desktop = 0;
	if (cursor->own) {
		qoo_own_place(cursor);
		return;
	}
	if (!grant || grant->paused ||
			!qoo_audience_place(server, cursor->guest, &output, &desktop)) {
		return;
	}
	double x, y;
	qoo_audience_spot(server, cursor->guest, cursor->guest_x, cursor->guest_y, &x, &y);
	struct qoo_map map = {0, 0, 1};
	if (desktop == output->desktop) {
		qoo_plane_map(output, desktop, &map); // (out of sight it is at 100%)
	}
	x = map.x + x * map.zoom;
	y = map.y + y * map.zoom;
	const struct wlr_box *box = &output->box;
	wlr_cursor_warp_closest(cursor->wlr_cursor, NULL,
		fmax(box->x, fmin(box->x + box->width - 1, x)),
		fmax(box->y, fmin(box->y + box->height - 1, y)));
	if (qoo_cursor_desktop(cursor, &at) != desktop || at != output) {
		bool away = cursor->away;
		struct qoo_output *was = cursor->away_output;
		int on = cursor->away_desktop;
		qoo_cursor_put(cursor, output, desktop);
		/* (That looks at every cursor again, and so at this one. It need not
		 * have got there: the screen may be off, or another lie over it. It
		 * is not asked to try for ever.) */
		if (cursor->away != away || cursor->away_output != was ||
				(away && cursor->away_desktop != on)) {
			qoo_views_sync(server);
		}
	}
}

/* What they point at. A window that is not theirs to use is in the way of what
 * is behind it, in their picture as on a screen. */
void qoo_guest_hit(struct qoo_cursor *cursor, struct qoo_hit *hit) {
	if (cursor->own) {
		qoo_own_hit(cursor, hit);
		return;
	}
	*hit = (struct qoo_hit){0};
	if (!qoo_guest_heard(cursor)) {
		hit->part = QOO_HIT_BARRED;
		return;
	}
	qoo_audience_at(cursor->server, cursor->guest, cursor->guest_x, cursor->guest_y,
		hit);
}

/* Where they point, for something that is part of a window: it is still held
 * when the pointer has gone from it. */
void qoo_guest_on(struct qoo_cursor *cursor, struct wlr_surface *surface,
		struct wlr_scene_node *node, double *sx, double *sy) {
	struct qoo_toplevel *toplevel = qoo_toplevel_of_surface(surface);
	*sx = *sy = 0;
	if (toplevel) {
		int x, y;
		qoo_audience_among(cursor->server, cursor->guest, toplevel, cursor->guest_x,
			cursor->guest_y, sx, sy);
		wlr_scene_node_coords(node, &x, &y);
		*sx -= x;
		*sy -= y;
	}
}

/* Take their hands off everything: what is held down is not a click, and what
 * they typed in hears no more from them. */
void qoo_guest_let_go(struct qoo_cursor *cursor) {
	qoo_launcher_let_go(cursor);
	qoo_cursor_drop_buttons(cursor);
	qoo_cursor_set_focus_quiet(cursor, NULL);
	qoo_cursor_leave_cseat(cursor);
}

/* What they see, or may use, is not what it was. */
void qoo_guest_look(struct qoo_server *server, uint32_t audience) {
	struct qoo_cursor *cursor = cursor_of(server, audience);
	if (cursor) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* ---- their pointer --------------------------------------------------------- */

enum { ON_MOTION, ON_MOTION_ABSOLUTE, ON_BUTTON, ON_AXIS, ON_FRAME };

static void pointed(struct qoo_device *device, double x, double y, uint32_t time) {
	struct qoo_cursor *cursor = device->cursor;
	int width = 1, height = 1;
	qoo_audience_size(device->server, device->guest, &width, &height);
	if (!cursor || !isfinite(x) || !isfinite(y)) {
		return;
	}
	cursor->last_pointer = device;
	cursor->guest_x = fmax(0, fmin(width - 1, x));
	cursor->guest_y = fmax(0, fmin(height - 1, y));
	qoo_trying_mouse(device, 0);
	qoo_cursor_update_pointer(cursor, time);
	qoo_reopen_ask(cursor);
}

static void handle_motion(struct wl_listener *listener, void *data) {
	struct qoo_device *device =
		wl_container_of(listener, device, guest_on[ON_MOTION]);
	struct wlr_pointer_motion_event *event = data;
	if (device->cursor) {
		pointed(device, device->cursor->guest_x + event->delta_x,
			device->cursor->guest_y + event->delta_y, event->time_msec);
	}
}

static void handle_motion_absolute(struct wl_listener *listener, void *data) {
	struct qoo_device *device =
		wl_container_of(listener, device, guest_on[ON_MOTION_ABSOLUTE]);
	struct wlr_pointer_motion_absolute_event *event = data;
	int width = 1, height = 1;
	qoo_audience_size(device->server, device->guest, &width, &height);
	pointed(device, event->x * width, event->y * height, event->time_msec);
}

static void handle_button(struct wl_listener *listener, void *data) {
	struct qoo_device *device =
		wl_container_of(listener, device, guest_on[ON_BUTTON]);
	struct wlr_pointer_button_event *event = data;
	struct qoo_cursor *cursor = device->cursor;
	if (!cursor || (event->state == WL_POINTER_BUTTON_STATE_PRESSED &&
			!qoo_guest_heard(cursor))) {
		return;
	}
	cursor->last_pointer = device;
	if (event->state == WL_POINTER_BUTTON_STATE_PRESSED) {
		qoo_trying_mouse(device, event->button);
	}
	qoo_cursor_button(cursor, event->time_msec, event->button, event->state);
}

static void handle_axis(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, guest_on[ON_AXIS]);
	struct wlr_pointer_axis_event *event = data;
	if (device->cursor && qoo_guest_heard(device->cursor)) {
		qoo_cursor_axis(device->cursor, event->time_msec, event->orientation,
			event->delta, event->delta_discrete, event->source,
			event->relative_direction);
	}
}

static void handle_frame(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, guest_on[ON_FRAME]);
	if (device->cursor) {
		qoo_cursor_frame(device->cursor);
	}
}

/* ---- coming and going ------------------------------------------------------ */

/* Is that screen looked at from somewhere else as well? (By the same person, at
 * another device or in another tab.) */
static bool another_looks(struct qoo_device *device) {
	struct qoo_device *other;
	wl_list_for_each(other, &device->server->devices, link) {
		if (other->guest == device->guest && other->guest_by != device->guest_by) {
			return true;
		}
	}
	return false;
}

/* It is about to go. wlroots will let go of what is held down on it, one by
 * one, which to an app is a click, or a key let go of: before that, they have
 * nothing in their hands. (What they hold at another device they go on holding: a tab
 * that is closed with Ctrl+W goes with those two keys down.) */
static void handle_going(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, guest_going);
	wl_list_remove(&device->guest_going.link);
	wl_list_init(&device->guest_going.link);
	struct qoo_cursor *cursor = device->cursor;
	if (!cursor) {
		return;
	}
	device->guest_in = cursor->focus ? cursor->focus->id : 0;
	if (!another_looks(device)) {
		qoo_guest_let_go(cursor);
	} else if (device->kind == QOO_DEVICE_POINTER) {
		if (wlr_pointer_from_input_device(device->wlr_device)->button_count > 0) {
			qoo_cursor_drop_buttons(cursor);
		} else if (cursor->last_pointer == device) {
			cursor->last_pointer = NULL; // (what is held is held by the other)
		}
	} else if (device->keyboard->num_keycodes > 0) {
		qoo_launcher_let_go(cursor);
		qoo_cursor_set_focus_quiet(cursor, NULL);
	}
}

/* A pointer or a keyboard came in by an audience's door. It is that guest's
 * for good: whatever becomes of their cursor, it never moves another. */
void qoo_guest_take(struct qoo_device *device, uint32_t audience,
		struct wl_resource *resource) {
	struct qoo_server *server = device->server;
	device->guest = audience;
	device->guest_by = wl_resource_get_client(resource);
	device->guest_going.notify = handle_going;
	wl_resource_add_destroy_listener(resource, &device->guest_going);
	struct qoo_cursor *cursor = cursor_of(server, audience);
	if (!cursor) {
		struct qoo_grant *grant = qoo_grant_create(server, NULL,
			qoo_audience_person(server, audience), qoo_audience_name(server, audience),
			false);
		cursor = grant ? qoo_cursor_by_id(server, grant->cursor) : NULL;
		if (cursor) {
			int width = 1, height = 1;
			qoo_audience_size(server, audience, &width, &height);
			grant->guest = cursor->guest = audience;
			grant->paused = qoo_audience_paused(server, audience);
			cursor->guest_x = width / 2.0;
			cursor->guest_y = height / 2.0;
			qoo_cursor_update_pointer(cursor, qoo_now_msec());
		}
	}
	device->cursor = cursor;
	qoo_keyboard_lay(device); // (as whoever this is has said)
	if (device->kind == QOO_DEVICE_POINTER) {
		struct wlr_pointer *pointer = wlr_pointer_from_input_device(device->wlr_device);
		static const wl_notify_func_t what[] = {handle_motion, handle_motion_absolute,
			handle_button, handle_axis, handle_frame};
		struct wl_signal *const when[] = {&pointer->events.motion,
			&pointer->events.motion_absolute, &pointer->events.button,
			&pointer->events.axis, &pointer->events.frame};
		for (int i = 0; i < QOO_GUEST_HEARS; i++) {
			device->guest_on[i].notify = what[i];
			wl_signal_add(when[i], &device->guest_on[i]);
		}
	}
	qoo_panel_update(server);
}

/* It is going, and with the last of them their cursor goes. */
void qoo_guest_left(struct qoo_device *device) {
	struct qoo_server *server = device->server;
	wl_list_remove(&device->guest_going.link);
	if (device->kind == QOO_DEVICE_POINTER) {
		for (int i = 0; i < QOO_GUEST_HEARS; i++) {
			wl_list_remove(&device->guest_on[i].link);
		}
	}
	if (device->cursor && device->cursor->own) {
		/* Their screen is still there, and they are at it, in the window they
		 * were in: that they can come back to. */
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, device->guest_in);
		if (toplevel && toplevel->mapped && !device->cursor->focus &&
				qoo_may_use(device->cursor, toplevel)) {
			qoo_cursor_set_focus_quiet(device->cursor, toplevel);
		}
		device->cursor = NULL;
		return;
	}
	struct qoo_device *other;
	wl_list_for_each(other, &server->devices, link) {
		if (other != device && other->guest == device->guest) {
			return;
		}
	}
	struct qoo_grant *grant = qoo_guest_grant(server, device->guest);
	device->cursor = NULL;
	qoo_audience_pointer_gone(server, device->guest);
	if (grant) {
		grant->guest = 0; // (this is the end of the loan, and not of the audience)
		qoo_grant_revoke(server, grant);
	}
}
