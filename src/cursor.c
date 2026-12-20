/*
 * qoo cursors: each one is an independent pointer with its own keyboard
 * focus. Pointer events are routed to the private seat of whichever client
 * is under the cursor; keyboard focus is tracked per cursor and never
 * changes because of what another cursor does.
 */
#include <linux/input-event-codes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/interfaces/wlr_keyboard.h>

#include "qoo.h"

static const float palette[][3] = {
	{0.26f, 0.60f, 1.00f}, // blue
	{1.00f, 0.58f, 0.16f}, // orange
	{0.30f, 0.82f, 0.45f}, // green
	{0.96f, 0.38f, 0.68f}, // pink
	{0.66f, 0.48f, 1.00f}, // purple
	{0.98f, 0.84f, 0.22f}, // yellow
	{0.25f, 0.84f, 0.86f}, // cyan
	{0.96f, 0.33f, 0.31f}, // red
};

struct qoo_cursor *qoo_cursor_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->id == id) {
			return cursor;
		}
	}
	return NULL;
}

bool qoo_cursor_has_devices(struct qoo_cursor *cursor) {
	struct qoo_device *device;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor == cursor && !device->synthetic) {
			return true;
		}
	}
	return false;
}

/* The keyboard whose state (keymap, held keys, modifiers) represents this
 * cursor: the one it used last, else the server's idle keyboard. */
struct wlr_keyboard *qoo_cursor_keyboard(struct qoo_cursor *cursor) {
	if (cursor->last_keyboard) {
		return cursor->last_keyboard->keyboard;
	}
	return &cursor->server->idle_keyboard;
}

void qoo_cursor_default_image(struct qoo_cursor *cursor) {
	if (cursor->arrow) {
		wlr_cursor_set_buffer(cursor->wlr_cursor, cursor->arrow, 2, 2, 1.0f);
	} else {
		wlr_cursor_set_xcursor(cursor->wlr_cursor, cursor->server->xcursor_mgr,
			"default");
	}
}

static void cursor_update_tag(struct qoo_cursor *cursor) {
	wlr_scene_node_set_position(&cursor->tag->node,
		(int)cursor->wlr_cursor->x + 14, (int)cursor->wlr_cursor->y + 22);
}

/* ---- keyboard focus ---------------------------------------------------- */

/* Change which window this cursor types into, without restacking. */
static void cursor_set_focus_quiet(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	struct qoo_server *server = cursor->server;
	struct qoo_toplevel *old = cursor->focus;
	if (old == toplevel) {
		return;
	}
	cursor->focus = toplevel;
	cursor->focus_seq = ++server->seq;
	if (old) {
		qoo_toplevel_refresh_focus(old);
		qoo_cseat_sync_keyboard(old->cseat, -1);
	}
	if (toplevel) {
		qoo_toplevel_refresh_focus(toplevel);
		if (!old || old->cseat != toplevel->cseat) {
			qoo_cseat_sync_keyboard(toplevel->cseat, -1);
		}
	}
}

/* Focus a window on purpose (a click, a binding, a new window): it also
 * comes to the front. */
void qoo_cursor_set_focus(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	if (toplevel) {
		qoo_toplevel_raise(toplevel);
	}
	cursor_set_focus_quiet(cursor, toplevel);
}

/* ---- pointer routing --------------------------------------------------- */

/* Stop driving whatever client seat this cursor's pointer was in. */
void qoo_cursor_leave_cseat(struct qoo_cursor *cursor) {
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (!cs) {
		return;
	}
	if (cs->pointer_owner == cursor) {
		/* Balance any buttons the client still believes are held. */
		for (int i = 0; i < cursor->nforwarded; i++) {
			wlr_seat_pointer_notify_button(cs->seat, qoo_now_msec(),
				cursor->forwarded[i], WL_POINTER_BUTTON_STATE_RELEASED);
		}
		wlr_seat_pointer_notify_clear_focus(cs->seat);
		cs->pointer_owner = NULL;
	}
	cursor->nforwarded = 0;
	cursor->pointer_cseat = NULL;
}

static void cursor_clear_grab(struct qoo_cursor *cursor) {
	if (cursor->grab_node) {
		wl_list_remove(&cursor->grab_node_destroy.link);
	}
	cursor->grab_node = NULL;
	cursor->grab_surface = NULL;
}

static void cursor_handle_grab_node_destroy(struct wl_listener *listener,
		void *data) {
	struct qoo_cursor *cursor =
		wl_container_of(listener, cursor, grab_node_destroy);
	cursor_clear_grab(cursor);
}

static void cursor_process_move(struct qoo_cursor *cursor) {
	struct wlr_box box;
	qoo_toplevel_frame_box(cursor->grabbed, &box);
	box.x = (int)(cursor->wlr_cursor->x - cursor->grab_x);
	box.y = (int)(cursor->wlr_cursor->y - cursor->grab_y);
	wlr_scene_node_set_position(&cursor->grabbed->tree->node, box.x, box.y);
}

static void cursor_process_resize(struct qoo_cursor *cursor) {
	struct qoo_toplevel *toplevel = cursor->grabbed;
	double border_x = cursor->wlr_cursor->x - cursor->grab_x;
	double border_y = cursor->wlr_cursor->y - cursor->grab_y;
	int left = cursor->grab_box.x;
	int right = cursor->grab_box.x + cursor->grab_box.width;
	int top = cursor->grab_box.y;
	int bottom = cursor->grab_box.y + cursor->grab_box.height;
	int min_w = 120, min_h = 80;

	if (cursor->resize_edges & WLR_EDGE_TOP) {
		top = (int)border_y;
		if (top > bottom - min_h) top = bottom - min_h;
	} else if (cursor->resize_edges & WLR_EDGE_BOTTOM) {
		bottom = (int)border_y;
		if (bottom < top + min_h) bottom = top + min_h;
	}
	if (cursor->resize_edges & WLR_EDGE_LEFT) {
		left = (int)border_x;
		if (left > right - min_w) left = right - min_w;
	} else if (cursor->resize_edges & WLR_EDGE_RIGHT) {
		right = (int)border_x;
		if (right < left + min_w) right = left + min_w;
	}
	struct wlr_box box = {left, top, right - left, bottom - top};
	qoo_toplevel_set_frame_box(toplevel, &box);
}

/* Work out what is under the cursor and deliver enter/motion to it. */
void qoo_cursor_update_pointer(struct qoo_cursor *cursor, uint32_t time) {
	struct qoo_server *server = cursor->server;
	cursor_update_tag(cursor);

	if (cursor->mode == QOO_MODE_MOVE) {
		cursor_process_move(cursor);
		return;
	} else if (cursor->mode == QOO_MODE_RESIZE) {
		cursor_process_resize(cursor);
		return;
	}

	struct wlr_surface *surface = NULL;
	double sx = 0, sy = 0;
	bool dragging = cursor->pointer_cseat && cursor->pointer_cseat->seat->drag;
	if (cursor->grab_surface && cursor->buttons_down > 0 && !dragging) {
		/* Implicit grab: a held button keeps talking to the pressed surface. */
		int lx, ly;
		wlr_scene_node_coords(cursor->grab_node, &lx, &ly);
		surface = cursor->grab_surface;
		sx = cursor->wlr_cursor->x - lx;
		sy = cursor->wlr_cursor->y - ly;
	} else {
		struct qoo_hit hit;
		if (qoo_hit_test(server, cursor->wlr_cursor->x, cursor->wlr_cursor->y,
				&hit) && hit.part == QOO_HIT_SURFACE) {
			surface = hit.surface;
			sx = hit.sx;
			sy = hit.sy;
		}
	}

	struct qoo_cseat *cs = qoo_cseat_for_surface(server, surface);
	if (!cs) {
		if (cursor->pointer_cseat) {
			qoo_cursor_leave_cseat(cursor);
		}
		qoo_cursor_default_image(cursor);
		return;
	}

	if (cs->pointer_owner != cursor) {
		struct qoo_cursor *other = cs->pointer_owner;
		if (other && other->buttons_down > 0) {
			/* Another cursor is mid-click or mid-drag in this app. An app
			 * only has one pointer, so wait until that cursor lets go. */
			if (cursor->pointer_cseat) {
				qoo_cursor_leave_cseat(cursor);
			}
			qoo_cursor_default_image(cursor);
			return;
		}
		qoo_cursor_leave_cseat(cursor);
		if (other) {
			other->pointer_cseat = NULL;
			other->nforwarded = 0;
			qoo_cursor_default_image(other);
			/* Force a fresh enter so the app re-sends its cursor image. */
			wlr_seat_pointer_notify_clear_focus(cs->seat);
		}
		cs->pointer_owner = cursor;
		cursor->pointer_cseat = cs;
		qoo_cursor_default_image(cursor);
	}

	wlr_seat_pointer_notify_enter(cs->seat, surface, sx, sy);
	wlr_seat_pointer_notify_motion(cs->seat, time, sx, sy);
}

void qoo_cursor_begin_interactive(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel, enum qoo_cursor_mode mode,
		uint32_t edges) {
	/* One cursor per window at a time for move/resize. */
	struct qoo_cursor *other;
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (other != cursor && other->grabbed == toplevel) {
			return;
		}
	}
	if (toplevel->maximized) {
		return;
	}
	cursor->grabbed = toplevel;
	cursor->mode = mode;
	struct wlr_box box;
	qoo_toplevel_frame_box(toplevel, &box);
	if (mode == QOO_MODE_MOVE) {
		cursor->grab_x = cursor->wlr_cursor->x - box.x;
		cursor->grab_y = cursor->wlr_cursor->y - box.y;
		wlr_cursor_set_xcursor(cursor->wlr_cursor, cursor->server->xcursor_mgr,
			"grabbing");
	} else {
		double border_x = box.x + ((edges & WLR_EDGE_RIGHT) ? box.width : 0);
		double border_y = box.y + ((edges & WLR_EDGE_BOTTOM) ? box.height : 0);
		cursor->grab_x = cursor->wlr_cursor->x - border_x;
		cursor->grab_y = cursor->wlr_cursor->y - border_y;
		cursor->grab_box = box;
		cursor->resize_edges = edges;
		wlr_xdg_toplevel_set_resizing(toplevel->xdg_toplevel, true);
	}
	/* The app stops seeing this pointer for the duration. */
	if (cursor->pointer_cseat && cursor->pointer_cseat->pointer_owner == cursor) {
		wlr_seat_pointer_notify_clear_focus(cursor->pointer_cseat->seat);
	}
	cursor_clear_grab(cursor);
}

void qoo_cursor_end_interactive(struct qoo_cursor *cursor) {
	if (cursor->mode == QOO_MODE_RESIZE && cursor->grabbed) {
		wlr_xdg_toplevel_set_resizing(cursor->grabbed->xdg_toplevel, false);
	}
	cursor->mode = QOO_MODE_PASSTHROUGH;
	cursor->grabbed = NULL;
}

/* A window is going away: drop every reference this cursor has to it. */
void qoo_cursor_forget_toplevel(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	if (cursor->grabbed == toplevel) {
		cursor->mode = QOO_MODE_PASSTHROUGH;
		cursor->grabbed = NULL;
	}
	if (cursor->focus != toplevel) {
		return;
	}
	/* Fall back to the topmost window nobody else is using. */
	struct qoo_toplevel *next = NULL, *candidate;
	wl_list_for_each(candidate, &cursor->server->toplevels, link) {
		if (candidate != toplevel && candidate->mapped &&
				qoo_toplevel_focus_count(candidate) == 0) {
			next = candidate;
			break;
		}
	}
	cursor->focus = NULL;
	cursor->focus_seq = ++cursor->server->seq;
	qoo_cseat_sync_keyboard(toplevel->cseat, -1);
	if (next) {
		/* Not raised: losing a window must not rearrange anyone's screen. */
		cursor_set_focus_quiet(cursor, next);
	}
}

static uint32_t edges_for_quadrant(struct qoo_toplevel *toplevel, double lx,
		double ly) {
	struct wlr_box box;
	qoo_toplevel_frame_box(toplevel, &box);
	uint32_t edges = 0;
	edges |= lx < box.x + box.width / 2.0 ? WLR_EDGE_LEFT : WLR_EDGE_RIGHT;
	edges |= ly < box.y + box.height / 2.0 ? WLR_EDGE_TOP : WLR_EDGE_BOTTOM;
	return edges;
}

/* A click elsewhere dismisses menus this cursor opened in another app. */
static void cursor_dismiss_popups(struct qoo_cursor *cursor,
		struct qoo_cseat *target, uint32_t time, uint32_t button) {
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &cursor->server->cseats, link) {
		if (cs == target || !wlr_seat_pointer_has_grab(cs->seat) || cs->seat->drag) {
			continue;
		}
		if (cs->keyboard_owner != cursor && cs->pointer_owner != cursor) {
			continue;
		}
		wlr_seat_pointer_notify_clear_focus(cs->seat);
		wlr_seat_pointer_notify_button(cs->seat, time, button,
			WL_POINTER_BUTTON_STATE_PRESSED);
		wlr_seat_pointer_notify_button(cs->seat, time, button,
			WL_POINTER_BUTTON_STATE_RELEASED);
	}
}

void qoo_cursor_button(struct qoo_cursor *cursor, uint32_t time,
		uint32_t button, enum wl_pointer_button_state state) {
	struct qoo_server *server = cursor->server;
	cursor->pointer_seq = ++server->seq;

	if (state == WL_POINTER_BUTTON_STATE_RELEASED) {
		if (cursor->buttons_down > 0) {
			cursor->buttons_down--;
		}
		for (int i = 0; i < cursor->nforwarded; i++) {
			if (cursor->forwarded[i] != button) {
				continue;
			}
			cursor->forwarded[i] = cursor->forwarded[--cursor->nforwarded];
			struct qoo_cseat *cs = cursor->pointer_cseat;
			if (cs && cs->pointer_owner == cursor) {
				wlr_seat_pointer_notify_button(cs->seat, time, button, state);
			}
			break;
		}
		if (cursor->buttons_down == 0) {
			qoo_cursor_end_interactive(cursor);
			cursor_clear_grab(cursor);
			qoo_cursor_update_pointer(cursor, time);
		}
		return;
	}

	cursor->buttons_down++;
	if (cursor->mode != QOO_MODE_PASSTHROUGH) {
		return;
	}

	struct qoo_hit hit;
	qoo_hit_test(server, cursor->wlr_cursor->x, cursor->wlr_cursor->y, &hit);
	struct qoo_cseat *target = hit.part == QOO_HIT_SURFACE ?
		qoo_cseat_for_surface(server, hit.surface) : NULL;
	cursor_dismiss_popups(cursor, target, time, button);

	if (!hit.toplevel) {
		/* Double-click on the empty desktop: a terminal for this cursor.
		 * (A mouse-only way in, for when shortcuts are out of reach.) */
		if (button == BTN_LEFT && cursor->desktop_click_time != 0 &&
				time - cursor->desktop_click_time < 400) {
			cursor->desktop_click_time = 0;
			qoo_spawn(server, cursor, server->terminal_cmd);
		} else if (button == BTN_LEFT) {
			cursor->desktop_click_time = time ? time : 1;
		}
		return;
	}
	cursor->desktop_click_time = 0;
	/* Clicking a window focuses it for this cursor, and only this cursor. */
	qoo_cursor_set_focus(cursor, hit.toplevel);

	uint32_t mods = wlr_keyboard_get_modifiers(qoo_cursor_keyboard(cursor));
	if (mods & server->mod) {
		if (button == BTN_LEFT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_MOVE, 0);
		} else if (button == BTN_RIGHT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_RESIZE,
				edges_for_quadrant(hit.toplevel, cursor->wlr_cursor->x,
					cursor->wlr_cursor->y));
		}
		return;
	}
	if (hit.part == QOO_HIT_TITLEBAR) {
		if (button == BTN_LEFT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_MOVE, 0);
		}
		return;
	}
	if (hit.part == QOO_HIT_BORDER) {
		if (button == BTN_LEFT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_RESIZE,
				hit.edges);
		}
		return;
	}

	/* A click on app content: make sure this cursor is the one driving the
	 * app's pointer, then pass the press through. */
	qoo_cursor_update_pointer(cursor, time);
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (!cs || cs->pointer_owner != cursor || cs != target) {
		return;
	}
	if (cursor->buttons_down == 1 && hit.node) {
		cursor_clear_grab(cursor);
		cursor->grab_surface = hit.surface;
		cursor->grab_node = hit.node;
		cursor->grab_node_destroy.notify = cursor_handle_grab_node_destroy;
		wl_signal_add(&hit.node->events.destroy, &cursor->grab_node_destroy);
	}
	if (cursor->nforwarded < QOO_MAX_FORWARDED_BUTTONS) {
		cursor->forwarded[cursor->nforwarded++] = button;
		wlr_seat_pointer_notify_button(cs->seat, time, button, state);
	}
}

void qoo_cursor_axis(struct qoo_cursor *cursor, uint32_t time,
		enum wl_pointer_axis orientation, double delta, int32_t delta_discrete,
		enum wl_pointer_axis_source source,
		enum wl_pointer_axis_relative_direction direction) {
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (cs && cs->pointer_owner == cursor) {
		wlr_seat_pointer_notify_axis(cs->seat, time, orientation, delta,
			delta_discrete, source, direction);
	}
}

void qoo_cursor_frame(struct qoo_cursor *cursor) {
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (cs && cs->pointer_owner == cursor) {
		wlr_seat_pointer_notify_frame(cs->seat);
	}
}

/* Absolute move, used by the control socket. */
void qoo_cursor_warp(struct qoo_cursor *cursor, double lx, double ly,
		uint32_t time) {
	cursor->pointer_seq = ++cursor->server->seq;
	wlr_cursor_warp_closest(cursor->wlr_cursor, NULL, lx, ly);
	qoo_cursor_update_pointer(cursor, time);
	qoo_cursor_frame(cursor);
}

/* ---- events from real / virtual pointer devices ------------------------ */

static void cursor_note_device(struct qoo_cursor *cursor,
		struct wlr_pointer *pointer) {
	cursor->pointer_seq = ++cursor->server->seq;
	if (pointer && pointer->base.data) {
		cursor->last_pointer = pointer->base.data;
	}
}

static void cursor_handle_motion(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, motion);
	struct wlr_pointer_motion_event *event = data;
	cursor_note_device(cursor, event->pointer);
	wlr_cursor_move(cursor->wlr_cursor, &event->pointer->base, event->delta_x,
		event->delta_y);
	qoo_cursor_update_pointer(cursor, event->time_msec);
}

static void cursor_handle_motion_absolute(struct wl_listener *listener,
		void *data) {
	struct qoo_cursor *cursor =
		wl_container_of(listener, cursor, motion_absolute);
	struct wlr_pointer_motion_absolute_event *event = data;
	cursor_note_device(cursor, event->pointer);
	wlr_cursor_warp_absolute(cursor->wlr_cursor, &event->pointer->base,
		event->x, event->y);
	qoo_cursor_update_pointer(cursor, event->time_msec);
}

static void cursor_handle_button(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, button);
	struct wlr_pointer_button_event *event = data;
	cursor_note_device(cursor, event->pointer);
	qoo_cursor_button(cursor, event->time_msec, event->button, event->state);
}

static void cursor_handle_axis(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, axis);
	struct wlr_pointer_axis_event *event = data;
	qoo_cursor_axis(cursor, event->time_msec, event->orientation, event->delta,
		event->delta_discrete, event->source, event->relative_direction);
}

static void cursor_handle_frame(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, frame);
	qoo_cursor_frame(cursor);
}

/* ---- lifecycle --------------------------------------------------------- */

struct qoo_cursor *qoo_cursor_create(struct qoo_server *server,
		const char *name, bool persistent) {
	struct qoo_cursor *cursor = calloc(1, sizeof(*cursor));
	cursor->server = server;
	cursor->persistent = persistent;

	/* Lowest free id, so ids (and colours) stay small and stable. */
	uint32_t id = 1;
	while (qoo_cursor_by_id(server, id)) {
		id++;
	}
	cursor->id = id;
	if (name && name[0]) {
		snprintf(cursor->name, sizeof(cursor->name), "%s", name);
	} else {
		snprintf(cursor->name, sizeof(cursor->name), "%u", id);
	}
	size_t ncolors = sizeof(palette) / sizeof(palette[0]);
	const float *rgb = palette[(id - 1) % ncolors];
	cursor->color[0] = rgb[0];
	cursor->color[1] = rgb[1];
	cursor->color[2] = rgb[2];
	cursor->color[3] = 1.0f;

	cursor->wlr_cursor = wlr_cursor_create();
	wlr_cursor_attach_output_layout(cursor->wlr_cursor, server->output_layout);
	cursor->motion.notify = cursor_handle_motion;
	wl_signal_add(&cursor->wlr_cursor->events.motion, &cursor->motion);
	cursor->motion_absolute.notify = cursor_handle_motion_absolute;
	wl_signal_add(&cursor->wlr_cursor->events.motion_absolute,
		&cursor->motion_absolute);
	cursor->button.notify = cursor_handle_button;
	wl_signal_add(&cursor->wlr_cursor->events.button, &cursor->button);
	cursor->axis.notify = cursor_handle_axis;
	wl_signal_add(&cursor->wlr_cursor->events.axis, &cursor->axis);
	cursor->frame.notify = cursor_handle_frame;
	wl_signal_add(&cursor->wlr_cursor->events.frame, &cursor->frame);

	cursor->arrow = qoo_draw_arrow(cursor->color);

	const float black[4] = {0.05f, 0.05f, 0.07f, 1.0f};
	struct wlr_buffer *label = qoo_draw_text(cursor->name, "Sans Bold 9", black,
		cursor->color, 0, 6, 1);
	cursor->tag = wlr_scene_buffer_create(server->layer_overlay, label);
	if (label) {
		wlr_buffer_drop(label);
	}

	wl_list_insert(server->cursors.prev, &cursor->link);

	/* Start each cursor in a different spot so they are easy to tell apart. */
	struct wlr_box box;
	wlr_output_layout_get_box(server->output_layout, NULL, &box);
	double x = box.x + box.width / 2.0 + ((int)id - 1) * 48.0;
	double y = box.y + box.height / 2.0 + ((int)id - 1) * 32.0;
	wlr_cursor_warp_closest(cursor->wlr_cursor, NULL, x, y);
	qoo_cursor_default_image(cursor);
	cursor_update_tag(cursor);

	wlr_log(WLR_INFO, "cursor %u (%s) created", cursor->id, cursor->name);
	return cursor;
}

void qoo_cursor_destroy(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	wlr_log(WLR_INFO, "cursor %u (%s) removed", cursor->id, cursor->name);

	qoo_cursor_end_interactive(cursor);
	cursor_clear_grab(cursor);
	qoo_cursor_leave_cseat(cursor);
	qoo_clip_drop(cursor);

	struct qoo_toplevel *focus = cursor->focus;
	wl_list_remove(&cursor->link);
	cursor->focus = NULL;
	if (focus) {
		qoo_toplevel_refresh_focus(focus);
		qoo_cseat_sync_keyboard(focus->cseat, -1);
	}

	/* Devices left behind: mice fall back to the first remaining cursor,
	 * keyboards wait for their next key press. */
	struct qoo_cursor *fallback = wl_list_empty(&server->cursors) ? NULL :
		wl_container_of(server->cursors.next, fallback, link);
	struct qoo_device *device, *tmp;
	wl_list_for_each_safe(device, tmp, &server->devices, link) {
		if (device->cursor != cursor) {
			continue;
		}
		if (device->synthetic) {
			device->cursor = NULL; // freed with cursor->synth below
			continue;
		}
		if (device->kind == QOO_DEVICE_POINTER) {
			wlr_cursor_detach_input_device(cursor->wlr_cursor, device->wlr_device);
			device->cursor = fallback;
			if (fallback) {
				wlr_cursor_attach_input_device(fallback->wlr_cursor,
					device->wlr_device);
			}
		} else {
			device->cursor = NULL;
		}
	}
	if (cursor->synth) {
		struct wlr_keyboard *synth = cursor->synth;
		cursor->synth = NULL;
		wlr_keyboard_finish(synth); // emits destroy; input.c frees its device
		free(synth);
	}

	wl_list_remove(&cursor->motion.link);
	wl_list_remove(&cursor->motion_absolute.link);
	wl_list_remove(&cursor->button.link);
	wl_list_remove(&cursor->axis.link);
	wl_list_remove(&cursor->frame.link);
	wlr_cursor_destroy(cursor->wlr_cursor);
	wlr_scene_node_destroy(&cursor->tag->node);
	if (cursor->arrow) {
		wlr_buffer_drop(cursor->arrow);
	}
	free(cursor);
}
