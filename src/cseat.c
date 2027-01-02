/*
 * Client seats: every Wayland client gets a wl_seat global that only it can
 * see. This is what lets several cursors hold keyboard focus at once without
 * any app having to understand multiple seats. A program that a lent cursor
 * started does not see everything else there is, either (door.c).
 */
#include <stdio.h>
#include <stdlib.h>
#include <wayland-server-protocol.h>
#include <wlr/types/wlr_transient_seat_v1.h>

#include "qoo.h"

/* Hide every wl_seat global from every client except the one it was made for,
 * nearly everything from those who are only to watch (audience.c), and what is
 * not for them from those who came in by a door of their own (door.c). */
static bool global_filter(const struct wl_client *client,
		const struct wl_global *global, void *data) {
	struct qoo_server *server = data;
	if (!qoo_audience_lets(server, client, global) ||
			!qoo_handoff_lets(server, client, global)) {
		return false;
	}
	if (wl_global_get_interface(global) != &wl_seat_interface) {
		struct qoo_cseat *asking;
		wl_list_for_each(asking, &server->cseats, link) {
			if (asking->client == client) {
				return asking->widget ? qoo_widget_lets(global) :
					!qoo_widget_global(global) && (!asking->door || qoo_door_lets(global));
			}
		}
		return !server->door_coming && !qoo_widget_global(global); // (not one of them yet)
	}
	struct wlr_seat *seat = wl_global_get_user_data(global);
	if (seat == NULL) {
		return false; // global is being torn down
	}
	struct qoo_cseat *cs = seat->data;
	if (cs == NULL) {
		// wlr_seat_create() announces the global before we can tag it.
		return client == server->seat_for_client;
	}
	return cs->client == client && !cs->widget;
}

struct qoo_cseat *qoo_cseat_for_client(struct qoo_server *server,
		struct wl_client *client) {
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &server->cseats, link) {
		if (cs->client == client) {
			return cs;
		}
	}
	return NULL;
}

struct qoo_cseat *qoo_cseat_for_surface(struct qoo_server *server,
		struct wlr_surface *surface) {
	if (!surface || !surface->resource) {
		return NULL;
	}
	return qoo_cseat_for_client(server, wl_resource_get_client(surface->resource));
}

/* A cursor is about to be out of this app with keys down on it. Somebody else
 * may be in the same window: the app would then not hear that anything has
 * changed, and go on with that key, for them. */
void qoo_cseat_drop_keys(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	struct qoo_device *device;
	wl_list_for_each(device, &cs->server->devices, link) {
		if (device->cursor == cursor && device->keyboard &&
				device->keyboard->num_keycodes > 0) {
			wlr_seat_keyboard_notify_clear_focus(cs->seat);
			return;
		}
	}
}

/* Which key of Ctrl the app is to believe is down, for Command (mackeys.c). It hears of that
 * as of any key: before what is held is said, and it comes up again when that is no longer so.
 * What the app has been told is kept here, with the app, and not with who holds the key: it
 * cannot stay down when somebody else types there, or the keyboard is gone. */
void qoo_cseat_command(struct qoo_cseat *cs, uint32_t as) {
	uint32_t was = cs->command_as;
	if (as == was || !cs->seat->keyboard_state.focused_surface) {
		return;
	}
	qoo_drag_keys(cs);
	if (was) {
		wlr_seat_keyboard_notify_key(cs->seat, qoo_now_msec(), was, WL_KEYBOARD_KEY_STATE_RELEASED);
	}
	if (as) {
		wlr_seat_keyboard_notify_key(cs->seat, qoo_now_msec(), as, WL_KEYBOARD_KEY_STATE_PRESSED);
	}
	cs->command_as = as;
}

/* What is held, for whoever types there. */
void qoo_cseat_tell_mods(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	qoo_cseat_command(cs, qoo_command_as(cursor));
	struct wlr_keyboard_modifiers mods;
	qoo_app_mods(cursor, &mods);
	wlr_seat_keyboard_notify_modifiers(cs->seat, &mods);
}

/* It is this keyboard that the app hears from now on. wlroots says at once what is held on it,
 * and says it as it is: Command would be Super there. So that is told as the app is to hear it,
 * and of Ctrl not before the key of that (as whoever presses Ctrl was not holding it before). */
void qoo_cseat_set_keyboard(struct qoo_cseat *cs, struct qoo_cursor *cursor, struct wlr_keyboard *kb) {
	struct wlr_keyboard_modifiers held = kb->modifiers;
	if (kb == qoo_cursor_keyboard(cursor) && kb != wlr_seat_get_keyboard(cs->seat)) {
		struct wlr_keyboard_modifiers as;
		qoo_app_mods(cursor, &as);
		if (qoo_command_as(cursor) != cs->command_as && kb->mod_indexes[2] != XKB_MOD_INVALID) {
			as.depressed &= ~(1u << kb->mod_indexes[2]); // (WLR_MODIFIER_CTRL)
		}
		kb->modifiers = as;
	}
	wlr_seat_set_keyboard(cs->seat, kb);
	kb->modifiers = held;
}

/* The app is in another window of its own now, or in none: no key is down there but those that
 * it was told of with that. */
static void cseat_keyboard_focus(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, keyboard_focus);
	cs->command_as = 0;
}

void qoo_cseat_sync_keyboard(struct qoo_cseat *cs, int skip_key) {
	struct qoo_server *server = cs->server;

	/* Of the cursors focused on one of this client's windows, the one that
	 * focused or typed most recently is the one the client hears. */
	struct qoo_cursor *owner = NULL, *cursor;
	struct wlr_surface *owner_surface = NULL;
	uint64_t owner_seq = 0;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct wlr_surface *surface;
		if (qoo_cursor_typing_target(cursor, &surface) != cs) {
			continue;
		}
		uint64_t seq = cursor->focus_seq > cursor->key_seq ?
			cursor->focus_seq : cursor->key_seq;
		if (!owner || seq > owner_seq) {
			owner = cursor;
			owner_surface = surface;
			owner_seq = seq;
		}
	}
	if (owner && owner != cs->keyboard_owner) qoo_drag_busy(cs);
	cs->keyboard_owner = owner;
	qoo_hands_type(cs, owner);
	qoo_clip_others(cs, owner);
	qoo_primary_focus(cs, owner);
	if (!owner) {
		if (cs->command_as && wlr_seat_keyboard_has_grab(cs->seat)) {
			/* An open menu keeps the keyboard, and nobody is there to let go of it. */
			struct wlr_keyboard *last = wlr_seat_get_keyboard(cs->seat);
			struct wlr_keyboard_modifiers none = last ? last->modifiers :
				(struct wlr_keyboard_modifiers){0};
			none.depressed = 0;
			qoo_cseat_command(cs, 0);
			wlr_seat_keyboard_notify_modifiers(cs->seat, &none);
		}
		wlr_seat_keyboard_notify_clear_focus(cs->seat);
		return;
	}

	qoo_clip_offer(cs, owner);

	struct wlr_keyboard *kb = qoo_cursor_keyboard(owner);
	qoo_cseat_set_keyboard(cs, owner, kb);

	uint32_t keys[WLR_KEYBOARD_KEYS_CAP];
	size_t nkeys = 0;
	for (size_t i = 0; i < kb->num_keycodes; i++) {
		/* Nor a wake key that is still down when focus changes. */
		bool kept = owner->last_keyboard && qoo_key_kept(owner, kb->keycodes[i]);
		if (!kept && (int)kb->keycodes[i] != skip_key) {
			keys[nkeys++] = kb->keycodes[i];
		}
	}
	uint32_t as = qoo_command_as(owner);
	if (as && nkeys < WLR_KEYBOARD_KEYS_CAP) {
		keys[nkeys++] = as;
	}
	uint32_t before = wl_display_get_serial(server->display);
	struct wlr_surface *was_in = cs->seat->keyboard_state.focused_surface;
	struct wlr_keyboard_modifiers mods;
	qoo_app_mods(owner, &mods);
	wlr_seat_keyboard_notify_enter(cs->seat, owner_surface, keys, nkeys, &mods);
	if (cs->seat->keyboard_state.focused_surface != was_in) {
		cs->command_as = as; // (it was told with the others)
	} else if (cs->command_as != as) {
		qoo_cseat_tell_mods(cs, owner); // (somebody else's hands, in the same window)
	}
	qoo_cseat_told(cs, owner, before, QOO_COPY_OTHER);
}

/* The pointer over the app is not for it just now: they choose what to take a picture of. */
static bool picking(struct qoo_cseat *cs) {
	struct qoo_cursor *driver = qoo_visit_driver(cs->pointer_owner);
	return cs->pointer_owner->pick || (driver && driver->pick);
}

static void cseat_request_set_cursor(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, request_set_cursor);
	struct wlr_seat_pointer_request_set_cursor_event *event = data;
	if (!cs->pointer_owner ||
			cs->seat->pointer_state.focused_client != event->seat_client) {
		return;
	}
	if (!cs->pointer_owner->shown) {
		return;
	}
	struct qoo_cursor *driver = qoo_visit_driver(cs->pointer_owner);
	if (picking(cs)) {
		return;
	}
	if (qoo_cursor_roams(cs->pointer_owner) && !driver) {
		/* A program's pointer is always one of qoo's own drawings, in its
		 * colour: people need to see where it is and whose it is, and an
		 * app may not hide it (as one does while it is typed into). */
		qoo_cursor_default_image(cs->pointer_owner);
		if (!cs->pointer_owner->own) {
			return;
		}
	}
	cs->pointer_owner->shape = -1; // the app paints its own
	/* (With a driver it is their pointer that is there to be seen.) */
	qoo_cursor_app_image(driver ? driver : cs->pointer_owner, event->surface,
		event->hotspot_x, event->hotspot_y);
}

/* A cursor has pressed something in this app: what the app does next, such as
 * opening a window, is likely its doing. */
void qoo_cseat_acted(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	cs->acted_by = cursor->serial;
	cs->acted_at = qoo_now_msec();
}

/* Somebody has clicked or typed there: what the app does next is theirs. */
void qoo_cseat_by(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	qoo_hang_ask(cs);
	/* (The same cursor may have been lent since, or is so no more.) */
	qoo_hands_point(cs, cs->pointer_owner);
	qoo_hands_type(cs, cs->keyboard_owner);
	struct qoo_toplevel *in = cursor->focus && cursor->focus->cseat == cs ?
		cursor->focus : NULL;
	/* A selection arrives later and names a client, not a window. Remember
	 * a direct action of this loan, never an action at the desk. */
	struct qoo_grant *grant = cs->server->ipc_cursor == cursor ? qoo_lent(cursor) : NULL;
	cs->copy_grant = grant && in ? grant->id : 0;
	cs->copy_revision = grant ? grant->revision : 0;
	cs->copy_locks = cs->server->locks;
	cs->copy_window = in ? in->id : 0;
	cs->guests = cursor->guest && !cursor->own;
	cs->user = in ? !qoo_may(cursor, in, QOO_MOVE) : cs->guests;
}

/* The app has just been told of something this cursor did. Which serials it got with
 * that is not said by all of what tells it: they are those since `before`. */
void qoo_cseat_told(struct qoo_cseat *cs, struct qoo_cursor *cursor,
		uint32_t before, enum qoo_copy_input input) {
	uint32_t now = wl_display_get_serial(cs->server->display);
	if (now == before) {
		return; // (it was not told)
	}
	qoo_primary_told(cs, cursor, before + 1, now);
	struct qoo_told *told = &cs->told[(cs->ntold - 1) % QOO_TOLD];
	if (cs->ntold == 0 || told->who != cursor->serial ||
			told->clip != qoo_clip_generation(cursor)) {
		told = &cs->told[cs->ntold++ % QOO_TOLD];
		told->first = before + 1;
		told->who = cursor->serial;
		told->clip = qoo_clip_generation(cursor);
		told->copy_first = before + 1;
		told->copy_last = before; // empty
	}
	/* Some apps use the press serial, others the last release of the chord.
	 * Keep the original grouping for attribution and late replies. */
	if (input == QOO_COPY_POSSIBLE) {
		told->copy_first = before + 1;
		told->copy_last = now;
	} else if (input == QOO_COPY_RELEASE && told->copy_first != told->copy_last + 1 &&
			told->copy_last == told->last) {
		told->copy_last = now;
	}
	told->last = now;
	told->at = qoo_now_msec();
}

/* Whose doing is it, if anybody has just done something there? */
struct qoo_cursor *qoo_cseat_actor(struct qoo_cseat *cs) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &cs->server->cursors, link) {
		if (cursor->serial == cs->acted_by) {
			return qoo_now_msec() - cs->acted_at < 2000 ? cursor : NULL;
		}
	}
	return NULL;
}

/* Who is using this app, for things it says someone asked for: whoever has
 * just done something in it, or is typing in it. A pointer passing over it is
 * no request. */
struct qoo_cursor *qoo_cseat_user(struct qoo_cseat *cs) {
	struct qoo_cursor *actor = qoo_cseat_actor(cs);
	if (actor) {
		return actor;
	}
	if (cs->keyboard_owner) {
		return cs->keyboard_owner;
	}
	return cs->pointer_owner && cs->pressed_at &&
		qoo_now_msec() - cs->pressed_at < 3000 ? cs->pointer_owner : NULL;
}

static void cseat_request_set_selection(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, request_set_selection);
	struct wlr_seat_request_set_selection_event *event = data;
	qoo_clip_request(cs, event->source, event->serial);
}

static void cseat_request_set_primary_selection(struct wl_listener *listener,
		void *data) {
	struct qoo_cseat *cs =
		wl_container_of(listener, cs, request_set_primary_selection);
	struct wlr_seat_request_set_primary_selection_event *event = data;
	qoo_primary_request(cs, event->source, event->serial);
}

static void cseat_request_start_drag(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, request_start_drag);
	struct wlr_seat_request_start_drag_event *event = data;
	if (wlr_seat_validate_pointer_grab_serial(cs->seat, event->origin,
			event->serial)) {
		qoo_drag_start(cs, event);
	} else {
		wlr_data_source_destroy(event->drag->source);
	}
}

static void cseat_client_destroy(struct wl_listener *listener, void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, client_destroy);
	struct qoo_server *server = cs->server;
	cs->going = true;
	qoo_drag_disconnect(cs);

	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->clip_from == cs) {
			cursor->clip_from = NULL; // (what was copied there may be held here)
		}
		if (cursor->pointer_cseat == cs) {
			cursor->pointer_cseat = NULL;
			cursor->nforwarded = 0;
			qoo_cursor_default_image(cursor);
		}
	}

	wl_list_remove(&cs->client_destroy.link);
	wl_list_remove(&cs->keyboard_focus.link);
	wl_list_remove(&cs->request_set_cursor.link);
	wl_list_remove(&cs->request_set_selection.link);
	wl_list_remove(&cs->request_set_primary_selection.link);
	wl_list_remove(&cs->request_start_drag.link);
	wl_list_remove(&cs->link);
	wlr_seat_destroy(cs->seat);
	if (cs->door) {
		qoo_door_left(cs->door);
	}
	free(cs);
}

static void server_client_created(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, client_created);
	struct wl_client *client = data;
	if (server->audience_coming) {
		return; // it only watches: it has no seat, and hears of none
	}

	struct qoo_cseat *cs = calloc(1, sizeof(*cs));
	cs->server = server;
	cs->client = client;
	cs->door = server->door_coming;
	cs->widget = qoo_widget_coming();
	wl_client_get_credentials(client, &cs->pid, NULL, NULL);

	server->seat_for_client = client;
	cs->seat = wlr_seat_create(server->display, "seat0");
	server->seat_for_client = NULL;
	cs->seat->data = cs;
	/* Capabilities never change, so apps never see seat hotplug. */
	wlr_seat_set_capabilities(cs->seat,
		WL_SEAT_CAPABILITY_POINTER | WL_SEAT_CAPABILITY_KEYBOARD);
	wlr_seat_set_keyboard(cs->seat, &server->idle_keyboard);

	cs->keyboard_focus.notify = cseat_keyboard_focus;
	wl_signal_add(&cs->seat->keyboard_state.events.focus_change, &cs->keyboard_focus);
	cs->request_set_cursor.notify = cseat_request_set_cursor;
	wl_signal_add(&cs->seat->events.request_set_cursor, &cs->request_set_cursor);
	cs->request_set_selection.notify = cseat_request_set_selection;
	wl_signal_add(&cs->seat->events.request_set_selection,
		&cs->request_set_selection);
	cs->request_set_primary_selection.notify = cseat_request_set_primary_selection;
	wl_signal_add(&cs->seat->events.request_set_primary_selection,
		&cs->request_set_primary_selection);
	cs->request_start_drag.notify = cseat_request_start_drag;
	wl_signal_add(&cs->seat->events.request_start_drag, &cs->request_start_drag);

	/* "Late" = after all of the client's resources are gone, so nothing
	 * still points into the seat when it is destroyed. */
	cs->client_destroy.notify = cseat_client_destroy;
	wl_client_add_destroy_late_listener(client, &cs->client_destroy);

	wl_list_insert(&server->cseats, &cs->link);
}

static void server_request_set_shape(struct wl_listener *listener, void *data) {
	struct qoo_server *server =
		wl_container_of(listener, server, request_set_shape);
	struct wlr_cursor_shape_manager_v1_request_set_shape_event *event = data;
	if (event->device_type != WLR_CURSOR_SHAPE_MANAGER_V1_DEVICE_TYPE_POINTER) {
		return;
	}
	struct qoo_cseat *cs = event->seat_client->seat->data;
	if (!cs || !cs->pointer_owner ||
			cs->seat->pointer_state.focused_client != event->seat_client || picking(cs)) {
		return;
	}
	/* The app names a shape; the image is qoo's, in the cursor's colour. */
	qoo_cursor_set_shape(cs->pointer_owner,
		qoo_shape_from_name(wlr_cursor_shape_v1_name(event->shape)));
}

/*
 * Transient seats: a remote-desktop server (wayvnc -t) asks for a fresh seat
 * for each viewer that connects. Here such a seat is only a handle: the
 * virtual pointer and keyboard created on it form one group, and so drive
 * one cursor of their own. Only the requesting client can see the seat.
 */
static void transient_free(void *data) {
	free(data);
}

static void transient_handle_seat_destroy(struct wl_listener *listener,
		void *data) {
	struct qoo_cseat *cs = wl_container_of(listener, cs, client_destroy);
	wl_list_remove(&cs->client_destroy.link);
	/* The seat still consults the global filter (and so this struct) while
	 * it withdraws its global, right after this signal. Free afterwards. */
	wl_event_loop_add_idle(cs->server->loop, transient_free, cs);
}

static struct wlr_seat *handle_create(struct qoo_server *server,
		struct wl_client *client, const char *name) {
	struct qoo_cseat *cs = calloc(1, sizeof(*cs));
	cs->server = server;
	cs->client = client;
	cs->transient = true;
	wl_list_init(&cs->link);
	server->seat_for_client = client;
	cs->seat = wlr_seat_create(server->display, name);
	server->seat_for_client = NULL;
	cs->seat->data = cs;
	wlr_seat_set_capabilities(cs->seat,
		WL_SEAT_CAPABILITY_POINTER | WL_SEAT_CAPABILITY_KEYBOARD);
	/* wlroots destroys the seat when the client lets go of it. */
	cs->client_destroy.notify = transient_handle_seat_destroy;
	wl_signal_add(&cs->seat->events.destroy, &cs->client_destroy);
	return cs->seat;
}

static void server_create_transient_seat(struct wl_listener *listener,
		void *data) {
	struct qoo_server *server =
		wl_container_of(listener, server, create_transient_seat);
	struct wlr_transient_seat_v1 *transient = data;
	static unsigned counter;
	char name[32];
	snprintf(name, sizeof(name), "viewer-%u", ++counter);
	wlr_transient_seat_v1_ready(transient, handle_create(server,
		wl_resource_get_client(transient->resource), name));
}

/* The same for a program that has come in by an audience's door, and has no
 * seat of an app: something to make its pointer and keyboard on. It goes when
 * the program does. */
struct handle {
	struct wlr_seat *seat;
	struct wl_listener gone;
};

static void handle_gone(struct wl_listener *listener, void *data) {
	struct handle *handle = wl_container_of(listener, handle, gone);
	wl_list_remove(&handle->gone.link);
	wlr_seat_destroy(handle->seat);
	free(handle);
}

void qoo_cseat_handle(struct qoo_server *server, struct wl_client *client) {
	struct handle *handle = calloc(1, sizeof(*handle));
	handle->seat = handle_create(server, client, "seat0");
	handle->gone.notify = handle_gone;
	wl_client_add_destroy_late_listener(client, &handle->gone);
}

/* The grouping key for a virtual input device created on a seat. */
void *qoo_seat_group(struct wlr_seat *seat, struct wl_client *client) {
	struct qoo_cseat *cs = seat ? seat->data : NULL;
	if (cs && cs->transient) {
		return seat;
	}
	return client;
}

void qoo_cseat_init(struct qoo_server *server) {
	struct wlr_transient_seat_manager_v1 *transient_mgr =
		wlr_transient_seat_manager_v1_create(server->display);
	server->create_transient_seat.notify = server_create_transient_seat;
	wl_signal_add(&transient_mgr->events.create_seat,
		&server->create_transient_seat);

	wl_list_init(&server->cseats);
	wl_display_set_global_filter(server->display, global_filter, server);
	server->client_created.notify = server_client_created;
	wl_display_add_client_created_listener(server->display,
		&server->client_created);

	server->cursor_shape_mgr =
		wlr_cursor_shape_manager_v1_create(server->display, 1);
	server->request_set_shape.notify = server_request_set_shape;
	wl_signal_add(&server->cursor_shape_mgr->events.request_set_shape,
		&server->request_set_shape);
}
