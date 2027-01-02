/*
 * Widgets: windows that lie on the desktop itself.
 *
 * A widget is a window for nearly all of qoo. It is on a desktop, an infinite one or not,
 * who may see and use it is said as for any other, and an agent clicks in it as it does
 * elsewhere. What is different: it has no frame, it is below all other windows, it is not
 * in the bar or among what Mod+Tab goes through, and several people can be in it at the
 * same time, each with a pointer and a place in the text of their own. A wl_seat cannot
 * say that, so they are told of it in words of our own (protocol/qoo-widget-v1.xml).
 *
 * That says who is here and what they type, so it is not for every program to find. The
 * widgets come in by a door of their own, a Wayland socket whose name the control socket
 * tells to the program that runs them (qoo-widgets). Nobody else sees the protocol, and who
 * comes in there sees little else. (As with the door for agents: it stops accidents. What
 * keeps a widget from doing harm is the box it is run in, see widgets/src/sandbox.c.)
 *
 * Any other window can be made one too, over the control socket. That one goes on as it was,
 * with its wl_seat. So it is with a page in a browser, of which it is said before it comes.
 */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include "audience.h"
#include "qoo-widget-v1-protocol.h"
#include "shell.h"

#define TOLD_MS 400        // how long it stays somewhere before that is told
#define SCALE_MS 250       // the same, for how near it is looked at
#define WAIT_MS 2000       // and either of them at the latest, whatever goes on moving
#define JUST_MS 2000       // what somebody has just done stands for what comes of it
#define FRESH_MS 5000      // to come to its size, for a new one
#define LEAVE_MS 3000      // to go by itself, once it is to be removed
#define TEXT_MOST (1 << 20)
#define MOST_POINTS 4096   // of a widget, each way
#define MOST_PIXELS (16 << 20) // of a picture of one: 64 MB
#define SHOWN_MS 4000      // what somebody looked for is in front, at least
#define ROOM 16            // between one widget and the next
#define TOP 44             // of a widget: there it says what it is
#define PULL 9             // so near they are drawn to where they line up
#define MOST_DOWN 16       // keys that somebody holds down in it
#define DOWN_MS 100        // how often it is looked whether they still do

/* Somebody who is in a widget, or was. */
struct hand {
	struct wl_list link;
	struct qoo_hands *of;
	uint32_t person; // the number of their cursor
	bool in, typing;
	bool named; // it says itself who that is, for as long as they are in it
	char name[64], as[17];
	struct { uint32_t id, seat; uint64_t enrollment; } who; // whom `as` was made of
	uint32_t color, flags;
	uint32_t acted_at, pasted_at; // (the second: when they asked for what they have copied)
	uint32_t pressed_at; // what the program that runs it has not asked about yet
	bool spent; // it has, about this press
	enum qoo_shape shape;
	/* The key they are holding down. */
	struct wl_event_source *repeat;
	uint32_t keycode, sym, mods, focus_gen;
	char text[16];
	/* And all that they hold down, as it was told of them. */
	struct { uint32_t keycode, sym, focus_gen; } down[MOST_DOWN];
	int ndown;
	struct wl_event_source *still;
	struct qoo_clip_read *read; // what they have copied, on its way
};

struct qoo_hands {
	struct wl_resource *resource;
	struct qoo_toplevel *toplevel;
	struct wl_list hands;
	bool scrolls;
	bool above, over; // it is to be above the windows for now; it is
	uint32_t chosen_at; // from its menu, by nobody with a cursor
	bool put; // it was shown before: `restore` is how it was then
	char *menu, *restore, *kept;
	uint32_t scale;
	/* One that is new comes to its size after it is there. Until it has, or somebody has
	 * put it somewhere, it may go to where it has room. */
	bool fresh;
	int sought;
	/* It was moved in from the edge, to be seen whole while it is larger: from where, and to
	 * where. */
	struct { bool on; int from_x, from_y, x, y; } aside;
	uint32_t since;
	int x, y, w, h;
	struct wl_event_source *tell;
	uint32_t tell_from; // since when that is due
	bool tell_now; // what somebody may do with it has changed: that does not wait
	uint64_t told_home; // whose own desktop it was on then, if on one
};

/* A surface of one that came in by the door: there is a lid on what it can be. */
struct lid {
	struct wl_list link;
	struct wl_client *client;
	struct wlr_surface *surface;
	struct wl_listener commit, destroy;
};

/* One that was told to go. That is for the program, whatever it does with its window. */
struct leaving {
	struct wl_client *client;
	struct wl_listener destroy;
	struct wl_event_source *timer;
};

static struct { // (there is one qoo)
	char *path; // of the door
	int fd;
	struct wl_event_source *source, *look;
	struct wl_global *global;
	int count;
	bool coming;
	uint32_t look_from;
	struct qoo_server *server;
	struct wl_listener new_surface;
	struct wl_list lids;
} door = {.fd = -1};

/* Each cursor may be visiting one widget. Only temporary raises are recorded. */
struct visit {
	struct wl_list link;
	uint32_t id, by, screen, since;
};
static struct wl_list visits;
static struct wl_event_source *visit_timer;
static void visits_end(struct qoo_server *server, uint32_t by, uint32_t id);

static bool visiting(uint32_t id) {
	struct visit *v;
	wl_list_for_each(v, &visits, link) {
		if (v->id == id) return true;
	}
	return false;
}

/* ---- the door ------------------------------------------------------------- */

const char *qoo_widget_door(void) {
	return door.path;
}

/* Is this client a widget's? (cseat.c writes it down when it comes in.) */
bool qoo_widget_coming(void) {
	return door.coming;
}

bool qoo_widget_global(const struct wl_global *global) {
	return global == door.global;
}

/* What a widget needs to be drawn, and nothing with which it could look at, or listen to,
 * anything else. No wl_seat either: what is done in it is told in the one way. */
bool qoo_widget_lets(const struct wl_global *global) {
	static const char *const needed[] = {"wl_compositor", "wl_shm", "wl_output", "xdg_wm_base",
		"zxdg_decoration_manager_v1", "wp_viewporter", "wp_fractional_scale_manager_v1", NULL};
	const char *what = wl_global_get_interface(global)->name;
	for (int i = 0; needed[i]; i++) {
		if (!strcmp(what, needed[i])) {
			return true;
		}
	}
	return global == door.global;
}

static int door_open(int fd, uint32_t mask, void *data) {
	struct qoo_server *server = data;
	int client = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
	if (client < 0) {
		return 0;
	}
	door.coming = true;
	if (!wl_client_create(server->display, client)) {
		close(client);
	}
	door.coming = false;
	return 0;
}

/* A widget is one surface, and that a widget: no second window, no menu of its own that
 * could lie over anything, nothing that is so large that it is trouble by itself. */
static void lid_commit(struct wl_listener *listener, void *data) {
	struct lid *lid = wl_container_of(listener, lid, commit);
	struct wlr_surface_state *now = &lid->surface->current;
	struct qoo_toplevel *toplevel = lid->surface->mapped ?
		qoo_toplevel_of_surface(lid->surface) : NULL;
	bool large = now->width > MOST_POINTS || now->height > MOST_POINTS ||
		(int64_t)now->buffer_width * now->buffer_height > MOST_PIXELS;
	if (large) {
		wl_client_post_implementation_error(lid->client, "a widget is not that large");
	} else if (!qoo_cseat_for_client(door.server, lid->client)->ticketed) {
		/* (Whose it is and who may do less with it comes with that: without one it would be
		 * open to everybody.) */
		wl_client_post_implementation_error(lid->client, "a widget has a ticket");
	} else if (lid->surface->mapped && !(toplevel && toplevel->hands)) {
		wl_client_post_implementation_error(lid->client, "what comes in here is a widget");
	}
}

static void lid_destroy(struct wl_listener *listener, void *data) {
	struct lid *lid = wl_container_of(listener, lid, destroy);
	wl_list_remove(&lid->commit.link);
	wl_list_remove(&lid->destroy.link);
	wl_list_remove(&lid->link);
	free(lid);
}

static void new_surface(struct wl_listener *listener, void *data) {
	struct wlr_surface *surface = data;
	struct wl_client *client = wl_resource_get_client(surface->resource);
	if (!qoo_cseat_for_client(door.server, client)->widget) {
		return;
	}
	struct lid *lid, *other;
	int n = 0;
	wl_list_for_each(other, &door.lids, link) {
		n += other->client == client;
	}
	lid = calloc(1, sizeof(*lid));
	if (!lid || n > 0) {
		free(lid);
		wl_client_post_implementation_error(client, "a widget has one surface");
		return;
	}
	lid->client = client;
	lid->surface = surface;
	wl_list_insert(&door.lids, &lid->link);
	lid->commit.notify = lid_commit;
	wl_signal_add(&surface->events.commit, &lid->commit);
	lid->destroy.notify = lid_destroy;
	wl_signal_add(&surface->events.destroy, &lid->destroy);
}

/* ---- who is in it --------------------------------------------------------- */

static struct hand *hand_of(struct qoo_hands *hands, uint32_t person) {
	struct hand *hand;
	wl_list_for_each(hand, &hands->hands, link) {
		if (hand->person == person) {
			return hand;
		}
	}
	return NULL;
}

static uint32_t color_of(struct qoo_cursor *cursor) {
	uint32_t rgb = 0;
	for (int i = 0; i < 3; i++) {
		rgb = rgb << 8 | (uint32_t)lround(fmin(fmax(cursor->color[i], 0), 1) * 255);
	}
	return rgb;
}

static bool new_name(char name[33]);

/* Who somebody is, for when they come back with another number. What qoo knows them by is not
 * for a program somebody wrote: it gets a name made of that. */
static void known_as(struct qoo_person *who, char as[17]) {
	static char now[33]; // (whoever is only here this once is somebody else the next time qoo runs)
	char key[80];
	if (who->seat) {
		snprintf(key, sizeof(key), "c:%u", who->seat);
	} else if (who->enrollment) {
		snprintf(key, sizeof(key), "e:%016" PRIx64, who->enrollment);
	} else {
		if (!now[0]) {
			new_name(now);
		}
		snprintf(key, sizeof(key), "p:%u:%s", who->id, now);
	}
	g_autofree char *sum = g_compute_checksum_for_string(G_CHECKSUM_SHA256, key, -1);
	snprintf(as, 17, "%.16s", sum);
}

static void hand_said(struct hand *hand, struct qoo_cursor *cursor) {
	const char *name = qoo_cursor_called(cursor);
	uint32_t color = color_of(cursor);
	uint32_t flags = (cursor->who->agent ? QOO_WIDGET_V1_FLAG_AGENT : 0) |
		(cursor->widget_away ? QOO_WIDGET_V1_FLAG_AWAY : 0);
	if (strcmp(hand->name, name) || hand->color != color || hand->flags != flags) {
		snprintf(hand->name, sizeof(hand->name), "%s", name);
		hand->color = color;
		hand->flags = flags;
		qoo_widget_v1_send_person(hand->of->resource, hand->person, hand->name, color, flags);
	}
	struct qoo_person *who = cursor->who;
	if (hand->who.id != who->id || hand->who.seat != who->seat ||
			hand->who.enrollment != who->enrollment) {
		hand->who.id = who->id;
		hand->who.seat = who->seat;
		hand->who.enrollment = who->enrollment;
		known_as(who, hand->as);
		if (wl_resource_get_version(hand->of->resource) >= QOO_WIDGET_V1_KNOWN_SINCE_VERSION) {
			qoo_widget_v1_send_known(hand->of->resource, hand->person, hand->as);
		}
	}
}

static int hand_repeats(void *data);
static int hand_holds(void *data);

/* They are in it now: it is told who that is, if it does not know. */
static struct hand *hand_get(struct qoo_hands *hands, struct qoo_cursor *cursor) {
	struct hand *hand = hand_of(hands, cursor->id);
	if (!hand) {
		hand = calloc(1, sizeof(*hand));
		hand->of = hands;
		hand->person = cursor->id;
		hand->color = 1u << 24; // (no colour is that)
		hand->repeat = wl_event_loop_add_timer(cursor->server->loop, hand_repeats, hand);
		hand->still = wl_event_loop_add_timer(cursor->server->loop, hand_holds, hand);
		wl_list_insert(&hands->hands, &hand->link);
	}
	hand_said(hand, cursor);
	return hand;
}

static void hand_rests(struct hand *hand) { // no key is to come again
	hand->keycode = 0;
	if (hand->repeat) {
		wl_event_source_timer_update(hand->repeat, 0);
	}
}

static void hand_up(struct hand *hand, int i) { // this key is not down in it any more
	uint32_t sym = hand->down[i].sym;
	hand->down[i] = hand->down[--hand->ndown];
	if (wl_resource_get_version(hand->of->resource) >= QOO_WIDGET_V1_KEY_UP_SINCE_VERSION) {
		qoo_widget_v1_send_key_up(hand->of->resource, hand->person, sym);
	}
}

static void hand_lets_go(struct hand *hand) {
	hand_rests(hand);
	while (hand->ndown) {
		hand_up(hand, hand->ndown - 1);
	}
}

static void hand_free(struct hand *hand) {
	if (hand->read) {
		qoo_clip_read_end(hand->read);
	}
	if (hand->repeat) {
		wl_event_source_remove(hand->repeat);
	}
	if (hand->still) {
		wl_event_source_remove(hand->still);
	}
	wl_list_remove(&hand->link);
	free(hand);
}

/* May they, just now? (Nobody while the screen is locked, nor who is paused.) */
static bool may(struct qoo_hands *hands, struct qoo_cursor *cursor, enum qoo_level level) {
	struct qoo_grant *grant = qoo_grant_for_cursor(cursor->server, cursor->id);
	return !cursor->widget_away && !cursor->server->locked && !(grant && grant->paused) &&
		hands->toplevel && hands->toplevel->mapped && qoo_may(cursor, hands->toplevel, level);
}

/* They do something in it. For the program that runs it that is one thing, however long a
 * button is held down: see qoo_widget_acted. */
static void hand_acts(struct hand *hand, bool begins) {
	hand->acted_at = qoo_now_msec();
	hand->spent = hand->spent && !begins;
	if (!hand->spent) {
		hand->pressed_at = hand->acted_at;
	}
}

/* The window whose people are told apart that this surface is, or NULL. */
struct qoo_toplevel *qoo_widget_of(struct wlr_surface *surface) {
	struct qoo_toplevel *toplevel = surface ? qoo_toplevel_of_surface(surface) : NULL;
	return toplevel && toplevel->hands ? toplevel : NULL;
}

void qoo_widget_motion(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel, double x,
		double y) {
	struct qoo_hands *hands = toplevel->hands;
	if (!may(hands, cursor, QOO_USE)) {
		qoo_cursor_leave_cseat(cursor);
		return;
	}
	struct hand *hand = hand_get(hands, cursor);
	if (cursor->in != toplevel) {
		cursor->in = toplevel;
		hand->shape = QOO_SHAPE_ARROW;
	}
	hand->in = true;
	if (cursor->shape != (int)hand->shape) {
		qoo_cursor_set_shape(cursor, hand->shape);
	}
	qoo_widget_v1_send_motion(hands->resource, hand->person, wl_fixed_from_double(x),
		wl_fixed_from_double(y));
}

/* Does the widget that they are in say who they are? Then their name is not beside their pointer,
 * unless a program has that. */
bool qoo_widget_names(struct qoo_cursor *cursor) {
	struct hand *hand = cursor->in && cursor->in->hands ? hand_of(cursor->in->hands, cursor->id) :
		NULL;
	return hand && hand->in && hand->named && !cursor->who->agent && !qoo_lent(cursor);
}

static void set_named(struct hand *hand, struct qoo_cursor *cursor, bool on) {
	if (hand->named != on) {
		hand->named = on;
		qoo_cursor_tag(cursor);
		qoo_own_moved(cursor); // (and in the pictures of those with their own)
	}
}

/* They are somewhere else. What they were holding down there is not let go of, but taken
 * from them. */
void qoo_widget_leave(struct qoo_cursor *cursor) {
	struct qoo_toplevel *toplevel = cursor->in;
	if (!toplevel) {
		return;
	}
	cursor->in = NULL;
	cursor->nforwarded = 0;
	struct hand *hand = toplevel->hands ? hand_of(toplevel->hands, cursor->id) : NULL;
	if (hand && hand->in) {
		hand->in = false;
		set_named(hand, cursor, false);
		qoo_widget_v1_send_leave(toplevel->hands->resource, hand->person);
	}
}

void qoo_widget_button(struct qoo_cursor *cursor, uint32_t time, uint32_t button, bool down) {
	struct qoo_hands *hands = cursor->in ? cursor->in->hands : NULL;
	if (!hands || !may(hands, cursor, QOO_USE)) {
		qoo_widget_leave(cursor);
		return;
	}
	struct hand *hand = hand_get(hands, cursor);
	hand_acts(hand, down);
	qoo_widget_v1_send_button(hands->resource, hand->person, time, button, down);
}

void qoo_widget_scroll(struct qoo_cursor *cursor, enum wl_pointer_axis axis, double delta) {
	struct qoo_hands *hands = cursor->in ? cursor->in->hands : NULL;
	if (!hands || !may(hands, cursor, QOO_USE)) {
		return;
	}
	bool across = axis == WL_POINTER_AXIS_HORIZONTAL_SCROLL;
	qoo_widget_v1_send_scroll(hands->resource, hand_get(hands, cursor)->person,
		wl_fixed_from_double(across ? delta : 0), wl_fixed_from_double(across ? 0 : delta));
}

/* Is there nothing in it to scroll? Then the wheel is for the desktop. */
bool qoo_widget_still(struct qoo_toplevel *toplevel) {
	return toplevel && toplevel->widget && toplevel->hands && !toplevel->hands->scrolls;
}

static void hand_unfocus(struct hand *hand) {
	hand_lets_go(hand);
	if (hand->typing) {
		hand->typing = false;
		qoo_widget_v1_send_focus(hand->of->resource, hand->person, 0);
	}
}

/* Who types in it may have changed. */
void qoo_widget_focused(struct qoo_toplevel *toplevel) {
	struct qoo_hands *hands = toplevel->hands;
	struct qoo_cursor *cursor;
	if (!hands) {
		return;
	}
	struct hand *hand;
	wl_list_for_each(hand, &hands->hands, link) {
		cursor = qoo_cursor_by_id(toplevel->server, hand->person);
		if (hand->typing && (!cursor || cursor->focus != toplevel ||
				!may(hands, cursor, QOO_USE))) {
			hand_unfocus(hand);
		}
	}
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->focus != toplevel || !may(hands, cursor, QOO_USE)) {
			continue;
		}
		hand = hand_get(hands, cursor);
		if (!hand->typing) {
			hand->typing = true;
			qoo_widget_v1_send_focus(hands->resource, hand->person, 1);
		}
	}
}

/* The screen is locked or open again, or somebody is paused or may go on. */
void qoo_widgets_again(struct qoo_server *server) {
	if (server->locked) visits_end(server, 0, 0);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_hands *hands = cursor->in ? cursor->in->hands : NULL;
		if (hands && !may(hands, cursor, QOO_USE)) {
			qoo_widget_leave(cursor);
		}
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		qoo_widget_focused(toplevel);
	}
}

static uint32_t mods_of(uint32_t held) {
	return (held & WLR_MODIFIER_SHIFT ? QOO_WIDGET_V1_MOD_SHIFT : 0) |
		(held & WLR_MODIFIER_CTRL ? QOO_WIDGET_V1_MOD_CTRL : 0) |
		(held & WLR_MODIFIER_ALT ? QOO_WIDGET_V1_MOD_ALT : 0);
}

/* They press a key. If it is one that pastes, they want it to know what they have copied. */
static void hand_types(struct hand *hand) {
	bool ctrl = hand->mods & QOO_WIDGET_V1_MOD_CTRL, shift = hand->mods & QOO_WIDGET_V1_MOD_SHIFT;
	hand_acts(hand, true);
	if ((ctrl && (hand->sym == XKB_KEY_v || hand->sym == XKB_KEY_V)) ||
			(shift && hand->sym == XKB_KEY_Insert) || hand->sym == XKB_KEY_XF86Paste) {
		hand->pasted_at = hand->acted_at;
	}
}

/* Do this one's keys go to a widget that hears of each person by themselves? */
bool qoo_widget_typing(struct qoo_cursor *cursor) {
	struct qoo_toplevel *toplevel = cursor->focus;
	struct wlr_surface *target = NULL;
	return toplevel && toplevel->hands && qoo_cursor_typing_target(cursor, &target) &&
		target == toplevel->xdg_toplevel->base->surface;
}

/* A key of somebody who types in one. False: it is for something else. */
bool qoo_widget_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
		const struct wlr_keyboard_key_event *event, const struct qoo_app_key *key) {
	if (!qoo_widget_typing(cursor)) {
		return false;
	}
	if (cursor->widget_away) return true;
	struct qoo_hands *hands = cursor->focus->hands;
	struct hand *hand = hand_get(hands, cursor);
	int at = 0;
	while (at < hand->ndown && hand->down[at].keycode != event->keycode) {
		at++;
	}
	if (event->state == WL_KEYBOARD_KEY_STATE_RELEASED) {
		if (event->keycode == hand->keycode) {
			hand_rests(hand);
		}
		if (at < hand->ndown) {
			hand_up(hand, at);
		}
		return true;
	}
	hand_rests(hand);
	if (at < hand->ndown || hand->ndown == MOST_DOWN) { // (on two keyboards; or more than there are fingers)
		hand_up(hand, at < hand->ndown ? at : 0);
	}
	if (!may(hands, cursor, QOO_USE) ||
			(key->mods & WLR_MODIFIER_LOGO)) { // (that is qoo's own)
		return true;
	}
	/* (A shortcut goes by our letters, also where the keys write others.) */
	hand->sym = key->mods & (WLR_MODIFIER_CTRL | WLR_MODIFIER_LOGO) ? qoo_key_sym(kb, key->code) :
		xkb_state_key_get_one_sym(kb->xkb_state, key->code + 8);
	hand->text[0] = '\0';
	if (key->code == event->keycode && key->mods == wlr_keyboard_get_modifiers(kb)) {
		xkb_state_key_get_utf8(kb->xkb_state, event->keycode + 8, hand->text,
			sizeof(hand->text));
	} // (or else it is a shortcut, on a Mac's keyboard)
	hand->mods = mods_of(key->mods);
	hand_types(hand);
	qoo_widget_v1_send_key(hands->resource, hand->person, hand->sym, hand->text, hand->mods);
	hand->down[hand->ndown].keycode = event->keycode;
	hand->down[hand->ndown].sym = hand->sym;
	hand->down[hand->ndown++].focus_gen = cursor->focus_gen;
	if (hand->still) {
		wl_event_source_timer_update(hand->still, DOWN_MS);
	} else { // (nobody would see to it that it comes up)
		hand_up(hand, hand->ndown - 1);
	}
	if (hand->repeat && xkb_keymap_key_repeats(kb->keymap, event->keycode + 8)) {
		hand->keycode = event->keycode;
		hand->focus_gen = cursor->focus_gen;
		int delay = 450, every = 33;
		qoo_repeat_own(kb, &delay, &every);
		wl_event_source_timer_update(hand->repeat, every ? delay : 0);
	}
	return true;
}

/* Is that key down on a keyboard of theirs? */
static bool key_down(struct qoo_cursor *cursor, uint32_t keycode) {
	struct qoo_device *device;
	wl_list_for_each(device, &cursor->server->devices, link) {
		struct wlr_keyboard *kb = device->keyboard;
		for (size_t i = 0; kb && device->cursor && i < kb->num_keycodes; i++) {
			if (kb->keycodes[i] == keycode && qoo_visit_typing(device->cursor) == cursor) {
				return true;
			}
		}
	}
	return false;
}

/* A key can come up where the widget does not hear of it: in a menu, or with the keyboard
 * that it was on pulled out. None is to be held there for ever. */
static int hand_holds(void *data) {
	struct hand *hand = data;
	struct qoo_toplevel *toplevel = hand->of->toplevel;
	struct qoo_cursor *cursor = toplevel ? qoo_cursor_by_id(toplevel->server, hand->person) : NULL;
	bool here = cursor && cursor->focus == toplevel && qoo_widget_typing(cursor) &&
		may(hand->of, cursor, QOO_USE);
	for (int i = hand->ndown - 1; i >= 0; i--) {
		if (!here || hand->down[i].focus_gen != cursor->focus_gen ||
				!key_down(cursor, hand->down[i].keycode)) {
			hand_up(hand, i);
		}
	}
	if (hand->ndown) {
		wl_event_source_timer_update(hand->still, DOWN_MS);
	}
	return 0;
}

static int hand_repeats(void *data) {
	struct hand *hand = data;
	struct qoo_toplevel *toplevel = hand->of->toplevel;
	struct qoo_cursor *cursor = toplevel && hand->keycode ?
		qoo_cursor_by_id(toplevel->server, hand->person) : NULL;
	struct wlr_keyboard *kb = cursor ? qoo_cursor_keyboard(cursor) : NULL;
	bool held = false; // (its keyboard may be somebody else's by now)
	for (size_t i = 0; kb && i < kb->num_keycodes; i++) {
		held = held || kb->keycodes[i] == hand->keycode;
	}
	if (!held || cursor->focus != toplevel || cursor->focus_gen != hand->focus_gen ||
			!may(hand->of, cursor, QOO_USE)) {
		hand_rests(hand);
		return 0;
	}
	hand_types(hand);
	qoo_widget_v1_send_key(hand->of->resource, hand->person, hand->sym, hand->text,
		hand->mods);
	int delay, every = 33;
	qoo_repeat_own(kb, &delay, &every);
	wl_event_source_timer_update(hand->repeat, every);
	return 0;
}

/* Keep their place and what they were writing. Even a widget they are no
 * longer pointing at may be waiting for them to take their turn. */
void qoo_widget_away(struct qoo_cursor *cursor, bool away) {
	if (cursor->widget_away == away) return;
	cursor->widget_away = away;
	if (away && cursor->in) {
		qoo_widget_leave(cursor); // cancel a drag before releasing the button
		if (cursor->buttons_down) qoo_cursor_drop_buttons(cursor);
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &cursor->server->toplevels, link) {
		struct hand *hand = toplevel->hands ? hand_of(toplevel->hands, cursor->id) : NULL;
		if (!hand) continue;
		if (away) hand_unfocus(hand);
		hand_said(hand, cursor);
	}
	if (!away) {
		if (cursor->focus) qoo_widget_focused(cursor->focus);
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* They have gone, or are called something else, or may do less than before. */
void qoo_widget_person(struct qoo_cursor *cursor, bool gone) {
	struct qoo_toplevel *toplevel;
	if (gone) {
		visits_end(cursor->server, cursor->id, 0);
		qoo_widget_leave(cursor);
	}
	wl_list_for_each(toplevel, &cursor->server->toplevels, link) {
		struct qoo_hands *hands = toplevel->hands;
		struct hand *hand = hands ? hand_of(hands, cursor->id) : NULL;
		qoo_widget_moved(toplevel); // (who may do what with it is kept, too)
		if (!hand) {
			continue;
		}
		if (gone || !qoo_may_use(cursor, toplevel)) {
			if (cursor->in == toplevel) {
				qoo_widget_leave(cursor);
			}
			hand_lets_go(hand);
			qoo_widget_v1_send_gone(hands->resource, hand->person);
			hand_free(hand);
		} else {
			hand_said(hand, cursor);
		}
	}
}

/* ---- where it is ---------------------------------------------------------- */

/* The corner of a desktop: an infinite one has moved from where it began. (`glass`: for one
 * that is on every desktop, which does not go along.) */
static void corner(struct qoo_output *output, int desktop, bool glass, double *x, double *y) {
	double gone_x = 0, gone_y = 0;
	if (!glass) {
		qoo_plane_gone(output, desktop, &gone_x, &gone_y);
	}
	*x = output->box.x - floor(gone_x);
	*y = output->box.y - floor(gone_y);
}

/* Whose own desktop it is on, or 0. */
static uint64_t home_id(struct qoo_toplevel *toplevel) {
	return toplevel->output ? toplevel->output->home : 0;
}

/* Lines of WHAT=VALUE, for another time. The widget itself is told only the place (`all`
 * false): whose it is, and who may do less with it, is not for a program somebody wrote.
 * A desktop of somebody's own goes by their enrollment, and not as a screen: an older qoo
 * would wait for a monitor of that name, and show it to everybody until then. */
static char *kept_words(struct qoo_toplevel *toplevel, bool all) {
	struct qoo_output *output = toplevel->output;
	char *words = NULL;
	size_t size = 0;
	FILE *out = open_memstream(&words, &size);
	if (!out) {
		return NULL;
	}
	if (toplevel->home.screen[0] && !home_id(toplevel)) { // (it is only here until that one is back)
		fprintf(out, "output=%s\ndesktop=%d\nx=%d\ny=%d\n", toplevel->home.screen,
			toplevel->home.desktop + 1, toplevel->home.x, toplevel->home.y);
	} else if (output) {
		double x, y;
		struct qoo_hands *hands = toplevel->hands;
		int at_x = toplevel->tree->node.x, at_y = toplevel->tree->node.y;
		if (hands && hands->aside.on && at_x == hands->aside.x && at_y == hands->aside.y) {
			at_x = hands->aside.from_x; // (it goes back there)
			at_y = hands->aside.from_y;
		}
		qoo_home_original(toplevel, &at_x, &at_y);
		corner(output, toplevel->desktop, toplevel->sticky, &x, &y);
		if (output->home && all) {
			fprintf(out, "home=%016" PRIx64 "\n", output->home);
		} else if (output->home) {
			fputs("home=yes\n", out);
		} else {
			fprintf(out, "output=%s\ndesktop=%d\n", output->wlr_output->name,
				qoo_ordinary_number(output, toplevel->desktop) + 1);
		}
		fprintf(out, "x=%d\ny=%d\n", at_x - (int)x, at_y - (int)y);
	}
	if (!toplevel->hands) { // (another program's window: it does not remember its size)
		struct wlr_box box;
		qoo_toplevel_frame_box(toplevel, &box);
		fprintf(out, "width=%d\nheight=%d\n", box.width, box.height);
	}
	if (toplevel->sticky) {
		fputs("every=1\n", out);
	}
	if (toplevel->on_top && !(toplevel->hands && toplevel->hands->over) &&
			!visiting(toplevel->id)) {
		fputs("top=1\n", out);
	}
	struct qoo_person *owner = all ? qoo_person_by_id(toplevel->server, toplevel->opened_by) : NULL;
	if (owner && (owner->seat || owner->stays)) {
		fputs("owner=", out);
		qoo_person_key(out, owner);
		fputc('\n', out);
	}
	struct qoo_access limits = {0};
	if (all) {
		qoo_window_limits(toplevel, &limits);
	}
	if (!qoo_access_none(&limits)) {
		fputs("limits=", out);
		qoo_access_keep(toplevel->server, out, &limits);
		fputc('\n', out);
	}
	if (all) { // (also if nothing was said: that is how it is shared, then)
		fputs("shared=", out);
		qoo_access_keep(toplevel->server, out, &toplevel->shared);
		fputs(toplevel->boxed ? "\nboxed=1\n" : qoo_window_older(toplevel) ? "\nunsaid=1\n" : "\n", out);
	}
	fclose(out);
	return words;
}

/* Something is due once it has stayed as it is for so long; and if it never does, at last. */
static void once_still(struct wl_event_source *source, uint32_t *from, int wait) {
	uint32_t now = qoo_now_msec(), gone;
	*from = *from ? *from : now ? now : 1;
	gone = now - *from;
	wl_event_source_timer_update(source, gone >= WAIT_MS ? 1 :
		gone + wait > WAIT_MS ? (int)(WAIT_MS - gone) : wait);
}

static int tell_kept(void *data) {
	struct qoo_hands *hands = data;
	hands->tell_from = 0;
	hands->tell_now = false;
	if (!hands->toplevel || !hands->toplevel->mapped) {
		return 0;
	}
	hands->told_home = home_id(hands->toplevel);
	char *words = kept_words(hands->toplevel, true);
	if (words && (!hands->kept || strcmp(words, hands->kept))) {
		free(hands->kept);
		hands->kept = words;
		char *place = kept_words(hands->toplevel, false);
		qoo_widget_v1_send_kept(hands->resource, place ? place : "");
		free(place);
	} else {
		free(words);
	}
	return 0;
}

/* What is said of a widget for when it comes, by whoever starts it. The widget has only a
 * ticket for it, good for once. */
#define TICKETS 256
static struct { char name[33]; char *words; } tickets[TICKETS];

/* A name that nobody guesses. */
static bool new_name(char name[33]) {
	uint8_t some[16];
	if (getrandom(some, sizeof(some), 0) != sizeof(some)) {
		return false;
	}
	for (size_t i = 0; i < sizeof(some); i++) {
		snprintf(name + 2 * i, 3, "%02x", some[i]);
	}
	return true;
}

const char *qoo_widget_ticket(const char *words) {
	static int next;
	char name[33];
	if (!new_name(name)) {
		return NULL;
	}
	int at = next++ % TICKETS; // (one that never came is forgotten in the end)
	memcpy(tickets[at].name, name, sizeof(name));
	free(tickets[at].words);
	tickets[at].words = strdup(words);
	return tickets[at].name;
}

static char *ticket_take(const char *name) {
	for (int i = 0; i < TICKETS; i++) {
		if (tickets[i].words && !strcmp(tickets[i].name, name)) {
			char *words = tickets[i].words;
			tickets[i].words = NULL;
			return words;
		}
	}
	return NULL;
}

/* A page is a window of a browser, which knows nothing of tickets. Whoever runs the widgets
 * says what is known of the next one, and then has the browser open it: it is laid where it
 * goes, for whom it is, before anybody sees it. The browser is known by a mark that it was
 * started with. That is the same for all of them, for as long as qoo runs: a second page can
 * come from the browser that is there. */
#define PAGE_MS 25000 // (a browser that starts for the first time takes its time)
static struct { char mark[33]; char *words; uint32_t from, window, came; } page;

/* NULL, or nothing: none is awaited any more. */
const char *qoo_widget_page(const char *words) {
	free(page.words);
	page.words = words && *words ? strdup(words) : NULL;
	page.from = qoo_now_msec();
	page.window = page.came = 0;
	return page.mark[0] || new_name(page.mark) ? page.mark : NULL;
}

/* The one that came of what was said last, or 0. (It may have been closed since.) */
uint32_t qoo_widget_page_window(void) {
	return page.came;
}

bool qoo_widget_page_awaited(struct qoo_toplevel *toplevel) {
	return page.words && !page.window && !toplevel->hands && !toplevel->widget &&
		qoo_now_msec() - page.from < PAGE_MS;
}

/* It is about to be shown for the first time, by a program with that mark. */
void qoo_widget_page_came(struct qoo_toplevel *toplevel, const char *mark) {
	if (page.mark[0] && !strcmp(mark, page.mark)) {
		page.window = toplevel->id;
		toplevel->widget = true;
	}
}

/* It may be somewhere else, or somebody else's. (Onto a desktop of somebody's own, or away
 * from one: if qoo ended before that is kept, it would come back where others are.) */
void qoo_widget_moved(struct qoo_toplevel *toplevel) {
	struct qoo_hands *hands = toplevel->hands;
	if (!hands || !hands->tell || hands->tell_now) {
		return;
	} else if (home_id(toplevel) != hands->told_home) {
		hands->tell_now = true;
		wl_event_source_timer_update(hands->tell, 1);
	} else {
		once_still(hands->tell, &hands->tell_from, TOLD_MS);
	}
}

/* It was said who may do what: that is kept at once, whatever comes next. */
void qoo_widgets_obey(struct qoo_server *server) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->hands && toplevel->hands->tell) {
			toplevel->hands->tell_now = true;
			wl_event_source_timer_update(toplevel->hands->tell, 1);
		}
	}
}

struct kept {
	char output[32], owner[64], *limits, *shared, *page, *home;
	int desktop, x, y, width, height;
	uint32_t by, show; // (`show`: who wants to see it, and has it up close at a phone)
	bool place, near, every, top, above, window, boxed, unsaid;
};

static struct kept kept_read(char *words) {
	struct kept kept = {.desktop = -1};
	char *line, *rest = words;
	bool x = false, y = false;
	while ((line = strsep(&rest, "\n"))) {
		char *value = strchr(line, '=');
		if (!value) {
			continue;
		}
		*value++ = '\0';
		if (!strcmp(line, "output")) {
			snprintf(kept.output, sizeof(kept.output), "%s", value);
		} else if (!strcmp(line, "desktop")) {
			kept.desktop = atoi(value) - 1;
		} else if (!strcmp(line, "x")) {
			kept.x = atoi(value);
			x = true;
		} else if (!strcmp(line, "y")) {
			kept.y = atoi(value);
			y = true;
		} else if (!strcmp(line, "width")) {
			kept.width = atoi(value);
		} else if (!strcmp(line, "height")) {
			kept.height = atoi(value);
		} else if (!strcmp(line, "near")) {
			kept.near = atoi(value);
		} else if (!strcmp(line, "every")) {
			kept.every = atoi(value);
		} else if (!strcmp(line, "top")) {
			kept.top = atoi(value);
		} else if (!strcmp(line, "above")) {
			kept.above = atoi(value);
		} else if (!strcmp(line, "kind")) {
			kept.window = !strcmp(value, "window");
		} else if (!strcmp(line, "by")) {
			kept.by = (uint32_t)strtoul(value, NULL, 10);
		} else if (!strcmp(line, "show")) {
			kept.show = (uint32_t)strtoul(value, NULL, 10);
		} else if (!strcmp(line, "owner")) {
			snprintf(kept.owner, sizeof(kept.owner), "%s", value);
		} else if (!strcmp(line, "limits")) {
			kept.limits = value;
		} else if (!strcmp(line, "shared")) {
			kept.shared = value;
		} else if (!strcmp(line, "boxed")) {
			kept.boxed = atoi(value);
		} else if (!strcmp(line, "unsaid")) {
			kept.unsaid = atoi(value);
		} else if (!strcmp(line, "page")) {
			kept.page = value;
		} else if (!strcmp(line, "home")) {
			kept.home = value;
		}
	}
	kept.place = x && y;
	return kept;
}

/* A desktop of somebody's own, by their enrollment; or, for as long as qoo runs, by their
 * number (person:N). When they are forgotten, what is on it waits there for an admin: if
 * nothing has kept that desktop until now, it is made again, for nobody else. NULL: that
 * is no name of one. */
static struct qoo_output *home_named(struct qoo_server *server, const char *name) {
	if (!strncmp(name, "person:", 7)) {
		return qoo_home_of(qoo_person_by_id(server, (uint32_t)strtoul(name + 7, NULL, 10)));
	} else if (strlen(name) != 16 || strspn(name, "0123456789abcdef") != 16) {
		return NULL;
	}
	uint64_t id = strtoull(name, NULL, 16);
	struct qoo_output *home = qoo_home_host(server, id);
	return home ? home : qoo_home_create(server, id);
}

/* The desktop that was said, or the one `by` is on. False: a desktop of somebody's own was
 * said, and there is none, or it is closed to `by`. No other will do then. (*output stays
 * as it is if nothing is known.) */
static bool place_of(struct qoo_server *server, const struct kept *kept, struct qoo_cursor *by,
		struct qoo_output **output, int *desktop) {
	struct qoo_output *at = NULL, *to;
	int here = by ? qoo_cursor_desktop(by, &at) : 0, on;
	if (kept->home) {
		to = home_named(server, kept->home);
		if (!to || (by && !qoo_desktop_open_to(to, qoo_ordinary_desktop(to, 0), by))) {
			return false;
		}
		*output = to;
		*desktop = qoo_ordinary_desktop(to, 0);
		return true;
	}
	to = kept->output[0] ? qoo_output_by_name(server, kept->output) : NULL;
	if (to && !wlr_box_empty(&to->box)) {
		on = kept->desktop >= 0 ? qoo_ordinary_desktop(to, kept->desktop) : -1;
		if (by && !(on >= 0 && qoo_desktop_open_to(to, on, by))) {
			on = at == to ? here : qoo_output_front(to);
		}
		*output = to;
		*desktop = on >= 0 ? on : qoo_output_front(to);
	} else if (at) {
		*output = at;
		*desktop = here;
	}
	return true;
}

/* Do these words lead to a desktop of somebody's own? `id` is what to keep of it then, and
 * else "". False: they name one that is none, and nothing is to be shown for them. */
bool qoo_widget_home(struct qoo_server *server, const char *said, char id[17]) {
	char *words = strdup(said);
	struct kept kept = kept_read(words);
	struct qoo_output *output = NULL;
	int desktop;
	bool known = place_of(server, &kept, kept.by ? qoo_cursor_by_id(server, kept.by) : NULL,
		&output, &desktop);
	id[0] = '\0';
	if (known && output && output->home) {
		snprintf(id, 17, "%016" PRIx64, output->home);
	}
	free(words);
	return known;
}

static bool other_widget(struct qoo_toplevel *other, struct qoo_toplevel *toplevel) {
	return other != toplevel && other->widget && other->mapped &&
		other->output == toplevel->output &&
		(other->desktop == toplevel->desktop || other->sticky || toplevel->sticky);
}

static bool is_free(struct qoo_toplevel *toplevel, struct wlr_box box) {
	struct wlr_box part, with = {box.x - ROOM, box.y - ROOM, box.width + 2 * ROOM,
		box.height + 2 * ROOM};
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		struct wlr_box its;
		qoo_toplevel_frame_box(other, &its);
		if (other_widget(other, toplevel) && wlr_box_intersection(&part, &with, &its)) {
			return false;
		}
	}
	return true;
}

/* About where they point, as places on their desktop go; or on the glass, for one that is
 * on every desktop. */
static void at_pointer(struct qoo_toplevel *toplevel, struct qoo_cursor *by, struct wlr_box *box) {
	double x, y;
	qoo_cursor_glass(by, &x, &y);
	if (by->own && toplevel->sticky) {
		qoo_plane_point_for(by, toplevel, by->guest_x, by->guest_y, &x, &y);
	} else if (by->own) {
		qoo_own_spot(by, &x, &y);
	} else {
		qoo_plane_point_for(by, toplevel, x, y, &x, &y);
	}
	box->x = (int)x - box->width / 2;
	box->y = (int)y - box->height / 2;
}

/* How much of the others it would hide there: what part of each, and of its top once more,
 * as that says what it is. */
static double hides(struct qoo_toplevel *toplevel, struct wlr_box at) {
	double all = 0;
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		struct wlr_box part, its;
		qoo_toplevel_frame_box(other, &its);
		for (int i = 0; i < 2 && other_widget(other, toplevel); i++) {
			if (wlr_box_intersection(&part, &at, &its)) {
				all += (double)part.width * part.height / its.width / its.height;
			}
			its.height = its.height < TOP ? its.height : TOP;
		}
	}
	return all;
}

/* The place nearest to (x, y) where it is not over another widget. The places tried are
 * around that in ever larger squares; where none is free, it is where it hides the least. */
static void find_room(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	struct qoo_output *output = toplevel->output;
	struct wlr_box within = output->usable;
	bool edges = !qoo_toplevel_on_plane(toplevel);
	const int step = 24;
	struct wlr_box start = *box, best = *box;
	double least = INFINITY;
	within = (struct wlr_box){within.x + ROOM, within.y + ROOM, within.width - 2 * ROOM,
		within.height - 2 * ROOM};
	if (edges) {
		int x = within.x + within.width - box->width, y = within.y + within.height - box->height;
		start.x = start.x > x ? x : start.x;
		start.y = start.y > y ? y : start.y;
		start.x = start.x < within.x ? within.x : start.x;
		start.y = start.y < within.y ? within.y : start.y;
		best = start;
	}
	for (int ring = 0; ring <= 80 && ring * step < least; ring++) {
		for (int i = -ring; i <= ring; i++) {
			for (int k = -ring; k <= ring; k += abs(i) == ring || ring == 0 ? 1 : 2 * ring) {
				struct wlr_box at = {start.x + i * step, start.y + k * step, box->width,
					box->height};
				double far = hypot(i, k) * step;
				if (far >= least || (edges && (at.x < within.x || at.y < within.y ||
						at.x + at.width > within.x + within.width ||
						at.y + at.height > within.y + within.height)) ||
						!is_free(toplevel, at)) {
					continue;
				}
				best = at;
				least = far;
			}
		}
	}
	if (edges && least == INFINITY) {
		double most = hides(toplevel, start);
		for (int y = within.y; y + box->height <= within.y + within.height; y += step) {
			for (int x = within.x; x + box->width <= within.x + within.width; x += step) {
				struct wlr_box at = {x, y, box->width, box->height};
				double much = hides(toplevel, at) + hypot(x - start.x, y - start.y) / 1e5;
				if (much < most) { // (of two that are as good it is the nearer one)
					most = much;
					best = at;
				}
			}
		}
	}
	*box = best;
}

static void put_at(struct qoo_toplevel *toplevel, int x, int y) {
	wlr_scene_node_set_position(&toplevel->tree->node, x, y);
	qoo_toplevel_apply_view(toplevel);
	qoo_arrange_changed(toplevel->server, NULL);
	qoo_widget_moved(toplevel);
	qoo_widgets_look(toplevel->server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec()); // (something else is under it now)
	}
}

/* Somebody is making up their mind about it: for as long as that takes it is above the
 * windows, where it can be seen. But one that is nearly as large as the screen is not, whoever
 * asks: it would be all there is to be seen, and could look like anything. */
static bool can_be_over(struct qoo_toplevel *toplevel) {
	struct wlr_box box;
	struct qoo_map map;
	qoo_toplevel_frame_box(toplevel, &box);
	qoo_toplevel_map(toplevel, &map);
	return toplevel->output && box.width * map.zoom * 3 <= toplevel->output->usable.width * 2 &&
		box.height * map.zoom * 3 <= toplevel->output->usable.height * 2;
}

static void over_settle(struct qoo_toplevel *toplevel) {
	struct qoo_hands *hands = toplevel->hands;
	bool on = hands->above && can_be_over(toplevel);
	if (!toplevel->mapped || on == hands->over || (on && toplevel->on_top)) {
		return; // (that one is there because somebody wants it to be)
	}
	hands->over = on;
	qoo_toplevel_set_on_top(toplevel, on);
	qoo_widget_moved(toplevel);
}

bool qoo_widget_above(struct qoo_toplevel *toplevel, bool on) {
	struct qoo_hands *hands = toplevel->hands;
	if (!hands || !toplevel->widget) {
		return false;
	}
	if (hands->above != on) {
		if (qoo_now_msec() - hands->since > FRESH_MS) {
			hands->fresh = false; // (it was decided on, or a change to an older one begins)
		}
		hands->above = on;
		over_settle(toplevel);
	}
	return true;
}

static bool within(struct wlr_box all, struct wlr_box box) {
	return box.x >= all.x && box.y >= all.y && box.x + box.width <= all.x + all.width &&
		box.y + box.height <= all.y + all.height;
}

/* One at the edge of the screen that becomes larger (what there is to choose about it comes
 * up under it) is moved in, and goes back to where it was put once it is as small again. */
static void step_aside(struct qoo_toplevel *toplevel, int was_w, int was_h) {
	struct qoo_hands *hands = toplevel->hands;
	struct qoo_output *output = toplevel->output;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->grabbed == toplevel) {
			hands->aside.on = false; // (somebody is at it by hand)
			return;
		}
	}
	struct wlr_box box, all = output->usable;
	qoo_toplevel_frame_box(toplevel, &box);
	if (qoo_toplevel_on_plane(toplevel) || qoo_toplevel_view(toplevel) || toplevel->fullscreen) {
		return;
	}
	struct wlr_box now = box;
	bool aside = hands->aside.on && box.x == hands->aside.x && box.y == hands->aside.y;
	if (aside) {
		box.x = hands->aside.from_x;
		box.y = hands->aside.from_y;
	}
	struct wlr_box was = {box.x, box.y, was_w, was_h};
	if (!aside && !within(all, was)) {
		hands->aside.on = false;
		return; // (it was put there, and that is how they want it)
	}
	struct wlr_box to = box;
	to.x = fmax(all.x, fmin(to.x, all.x + all.width - to.width));
	to.y = fmax(all.y, fmin(to.y, all.y + all.height - to.height));
	hands->aside.on = to.x != box.x || to.y != box.y;
	hands->aside.from_x = box.x;
	hands->aside.from_y = box.y;
	hands->aside.x = to.x;
	hands->aside.y = to.y;
	if (to.x != now.x || to.y != now.y) {
		put_at(toplevel, to.x, to.y);
	}
}

/* It is drawn at another size, perhaps: a new one makes sure that it still has room. */
void qoo_widget_sized(struct qoo_toplevel *toplevel) {
	struct qoo_hands *hands = toplevel->hands;
	struct wlr_scene_node *node = &toplevel->tree->node;
	struct wlr_box now = toplevel->xdg_toplevel->base->geometry;
	if (!hands || (hands->w == now.width && hands->h == now.height)) {
		return; // (it has only drawn)
	}
	int was_w = hands->w, was_h = hands->h;
	hands->w = now.width;
	hands->h = now.height;
	if (!toplevel->output || !toplevel->mapped || was_w <= 0) { // (that is its size when it comes)
		return;
	}
	over_settle(toplevel);
	if (!hands->fresh) {
		step_aside(toplevel, was_w, was_h);
		return;
	}
	if (node->x != hands->x || node->y != hands->y || ++hands->sought > 12 ||
			(!hands->above && qoo_now_msec() - hands->since > FRESH_MS)) {
		hands->fresh = false;
		step_aside(toplevel, was_w, was_h);
		return;
	}
	struct wlr_box box, was;
	qoo_toplevel_frame_box(toplevel, &box);
	was = box;
	find_room(toplevel, &box); // (where it is, if it has room there)
	if (box.x == was.x && box.y == was.y) {
		return;
	}
	hands->x = box.x;
	hands->y = box.y;
	put_at(toplevel, box.x, box.y);
}

/* Who asked for it, if it is new and says so. */
struct qoo_cursor *qoo_widget_asker(struct qoo_toplevel *toplevel) {
	char *words = toplevel->hands && toplevel->hands->restore ?
		strdup(toplevel->hands->restore) : NULL;
	uint32_t by = words ? kept_read(words).by : 0;
	free(words);
	return by ? qoo_cursor_by_id(toplevel->server, by) : NULL;
}

/* One that comes by our door as an ordinary window (the list of all widgets): to whom it is
 * closed from the start. (For a widget: see put.) */
void qoo_widget_limits(struct qoo_toplevel *toplevel) {
	if (toplevel->widget || !toplevel->hands || !toplevel->hands->restore) {
		return;
	}
	char *words = strdup(toplevel->hands->restore);
	struct kept kept = kept_read(words);
	if (kept.limits) {
		qoo_access_kept(toplevel->server, &toplevel->access, kept.limits);
	}
	if (kept.shared) {
		qoo_window_shared_kept(toplevel, kept.shared, kept.boxed, kept.unsaid);
	}
	free(words);
}

static bool put(struct qoo_toplevel *toplevel, const char *restore);

/* Before it is seen for the first time: where it goes, and whose it is. True: it was there
 * before, and nobody is waiting for it. */
bool qoo_widget_put(struct qoo_toplevel *toplevel) {
	if (!toplevel->hands) {
		char *words = page.window == toplevel->id ? page.words : NULL;
		if (!words) {
			return false;
		}
		page.words = NULL;
		page.window = 0;
		page.came = toplevel->id;
		toplevel->comes_back = true;
		bool was = put(toplevel, words);
		free(words);
		return was;
	}
	toplevel->hands->put = true;
	return put(toplevel, toplevel->hands->restore);
}

static bool put(struct qoo_toplevel *toplevel, const char *restore) {
	struct qoo_server *server = toplevel->server;
	struct qoo_hands *hands = toplevel->hands;
	char *words = strdup(restore ? restore : "");
	struct kept kept = kept_read(words);
	struct qoo_cursor *by = kept.by ? qoo_cursor_by_id(server, kept.by) : NULL;
	/* (Both: `by` puts it there, and it stays whose it was.) */
	struct qoo_person *owner = kept.owner[0] ? qoo_person_of_key(server, kept.owner) : NULL;
	owner = owner || !by ? owner : by->who;
	toplevel->loan = 0;
	toplevel->started_by[0] = '\0';
	snprintf(toplevel->page, sizeof(toplevel->page), "%s", kept.page ? kept.page : "");
	toplevel->access = (struct qoo_access){0};
	qoo_window_opened(toplevel, owner ? owner->id : 0, 0);
	if (kept.limits) {
		qoo_access_kept(server, &toplevel->access, kept.limits);
	}
	if (kept.shared) {
		qoo_window_shared_kept(toplevel, kept.shared, kept.boxed, kept.unsaid);
	}
	struct wlr_box box;
	double x = 0, y = 0;
	if (!place_of(server, &kept, by, &toplevel->output, &toplevel->desktop)) {
		/* (Whoever runs them asks first, see `widget-door`. If that desktop has gone
		 * since, it is not shown to others in its place.) */
		qoo_access_say(&toplevel->access, 0, QOO_NOTHING);
	}
	struct qoo_output *output = toplevel->output;
	if (!output) {
		free(words);
		return false;
	}
	toplevel->sticky = kept.every;
	corner(output, toplevel->desktop, kept.every, &x, &y);
	qoo_toplevel_frame_box(toplevel, &box);
	if (!hands && kept.width > 0 && kept.height > 0) {
		box.width = kept.width;
		box.height = kept.height;
		qoo_toplevel_set_frame_box(toplevel, &box);
	}
	if (kept.place) {
		box.x = (int)x + kept.x;
		box.y = (int)y + kept.y;
	} else if (by) {
		at_pointer(toplevel, by, &box);
	}
	if (kept.near || !kept.place) {
		find_room(toplevel, &box);
	}
	/* Its screen is not here: it goes there when that comes. */
	if (kept.output[0] && !kept.home && !by && strcmp(kept.output, output->wlr_output->name)) {
		snprintf(toplevel->home.screen, sizeof(toplevel->home.screen), "%s", kept.output);
		toplevel->home.desktop = kept.desktop > 0 ? kept.desktop : 0;
		toplevel->home.x = kept.x;
		toplevel->home.y = kept.y;
		toplevel->home.tile = QOO_TILE_NONE;
	}
	wlr_scene_node_set_position(&toplevel->tree->node, box.x, box.y);
	if (hands) {
		hands->fresh = kept.near || !kept.place;
		hands->since = qoo_now_msec();
		hands->x = box.x;
		hands->y = box.y;
	}
	toplevel->on_top = kept.top;
	if (hands) {
		hands->over = hands->above && !kept.top && can_be_over(toplevel);
		toplevel->on_top = kept.top || hands->over;
	}
	toplevel->planar = qoo_toplevel_on_plane(toplevel);
	qoo_toplevel_apply_view(toplevel);
	struct wlr_box seen;
	if (toplevel->home.screen[0] || !wlr_box_intersection(&seen, &box, &output->usable)) {
		qoo_toplevel_refit(toplevel); // (its screen is not here, or is smaller than it was)
	}
	qoo_toplevel_restack(server);
	qoo_toplevel_raise(toplevel);
	qoo_arrange_changed(server, NULL);
	qoo_widget_moved(toplevel);
	qoo_widgets_look(server);
	struct qoo_cursor *show = kept.show ? qoo_cursor_by_id(server, kept.show) : NULL;
	if (show) {
		qoo_own_shown(show, toplevel);
	}
	free(words);
	return !by;
}

/* One that is carried is drawn to where it lines up with those around it: side by side
 * with a gap, or edge under edge. */
void qoo_widget_align(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	double pull = PULL, best_x = PULL + 1, best_y = PULL + 1;
	struct qoo_map map;
	qoo_toplevel_map(toplevel, &map);
	pull /= map.zoom;
	best_x = best_y = pull + 1;
	int to_x = box->x, to_y = box->y;
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		if (!other_widget(other, toplevel)) {
			continue;
		}
		struct wlr_box its;
		qoo_toplevel_frame_box(other, &its);
		/* (Only those it is about beside: the far ones line up with everything.) */
		const int far = 260;
		if (box->x > its.x + its.width + far || box->x + box->width < its.x - far ||
				box->y > its.y + its.height + far || box->y + box->height < its.y - far) {
			continue;
		}
		const int xs[] = {its.x, its.x + its.width - box->width, its.x + its.width + ROOM,
			its.x - ROOM - box->width};
		const int ys[] = {its.y, its.y + its.height - box->height, its.y + its.height + ROOM,
			its.y - ROOM - box->height};
		for (int i = 0; i < 4; i++) {
			if (abs(xs[i] - box->x) < best_x) {
				best_x = abs(xs[i] - box->x);
				to_x = xs[i];
			}
			if (abs(ys[i] - box->y) < best_y) {
				best_y = abs(ys[i] - box->y);
				to_y = ys[i];
			}
		}
	}
	if (best_x <= pull) {
		box->x = to_x;
	}
	if (best_y <= pull) {
		box->y = to_y;
	}
}

/* ---- how near it is looked at --------------------------------------------- */

/* One picture of it is what everybody is shown, at whatever size each has it before them:
 * it is to be fine enough for who is nearest. */
static double nearest(struct qoo_toplevel *toplevel) {
	double most = 0;
	struct qoo_output *output = toplevel->output;
	if (output && !wlr_box_empty(&output->box)) {
		struct qoo_map map = {0, 0, 1};
		if (!toplevel->sticky) { // (that is on the glass)
			qoo_plane_map(output, toplevel->desktop, &map);
		}
		most = output->wlr_output->scale * map.zoom;
	}
	struct qoo_audience *audience;
	wl_list_for_each(audience, &toplevel->server->audiences, link) {
		if (audience->output == output && (audience->desktop == toplevel->desktop ||
				toplevel->sticky)) {
			most = fmax(most, audience->dense * (audience->own ? audience->zoom : 1));
		}
	}
	/* (In steps: how far away somebody is changes all the time.) */
	most = most > 1 ? ceil(most * 4 - 0.01) / 4 : 1;
	return fmin(most, QOO_FINEST);
}

static int look(void *data) {
	struct qoo_server *server = data;
	struct qoo_toplevel *toplevel;
	door.look_from = 0;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		struct qoo_hands *hands = toplevel->hands;
		uint32_t scale = hands && toplevel->mapped ? (uint32_t)lround(nearest(toplevel) * 120) : 0;
		if (scale && scale != hands->scale) {
			hands->scale = scale;
			qoo_widget_v1_send_scale(hands->resource, scale);
		}
	}
	return 0;
}

/* Something is where it was not, or is seen from somewhere else. */
void qoo_widgets_look(struct qoo_server *server) {
	if (door.count > 0) {
		once_still(door.look, &door.look_from, SCALE_MS);
	}
}

/* ---- one that is looked for ----------------------------------------------- */

/* What somebody goes to is above the windows until they turn to something else: it can be
 * under all of them. */

static void visit_end(struct qoo_server *server, struct visit *v) {
	uint32_t id = v->id;
	wl_list_remove(&v->link);
	free(v);
	if (wl_list_empty(&visits)) wl_event_source_timer_update(visit_timer, 0);
	if (visiting(id)) return;
	struct qoo_toplevel *w = qoo_toplevel_by_id(server, id);
	if (w && w->on_top) {
		qoo_toplevel_set_on_top(w, false);
		if (w->hands) over_settle(w);
		qoo_widget_moved(w);
	}
}

static void visits_end(struct qoo_server *server, uint32_t by, uint32_t id) {
	struct visit *v, *next;
	wl_list_for_each_safe(v, next, &visits, link) {
		if ((!by || v->by == by) && (!id || v->id == id)) visit_end(server, v);
	}
}

static int shown_look(void *data) {
	struct qoo_server *server = data;
	struct visit *v, *next;
	wl_list_for_each_safe(v, next, &visits, link) {
		struct qoo_toplevel *w = qoo_toplevel_by_id(server, v->id);
		struct qoo_cursor *by = qoo_cursor_by_id(server, v->by);
		if (!w || !w->on_top || !by || !w->output || w->output->serial != v->screen ||
				!qoo_toplevel_visible(w) || !qoo_may_find(by, w) ||
				(qoo_now_msec() - v->since >= SHOWN_MS && by->focus != w)) {
			visit_end(server, v);
		}
	}
	if (!wl_list_empty(&visits)) wl_event_source_timer_update(visit_timer, 300);
	return 0;
}

static struct visit *visit_by(struct qoo_cursor *by) {
	struct visit *v;
	wl_list_for_each(v, &visits, link) {
		if (v->by == by->id) return v;
	}
	return NULL;
}

static void show_to(struct qoo_toplevel *toplevel, struct qoo_cursor *by) {
	qoo_widget_past(by, toplevel);
	/* (A large one is not put before everybody by who only looks at it.) */
	if (visit_timer && (!toplevel->on_top || visiting(toplevel->id)) &&
			(can_be_over(toplevel) || qoo_may(by, toplevel, QOO_MOVE))) {
		struct visit *v = visit_by(by);
		if (!v) {
			v = calloc(1, sizeof(*v));
			if (!v) return;
			if (wl_list_empty(&visits)) wl_event_source_timer_update(visit_timer, 300);
			wl_list_insert(&visits, &v->link);
		}
		v->id = toplevel->id;
		v->by = by->id;
		v->screen = toplevel->output->serial;
		v->since = qoo_now_msec();
		qoo_toplevel_set_on_top(toplevel, true);
	}
	qoo_effect_open(toplevel);
	qoo_own_shown(by, toplevel);
}

/* They have gone to where it is. */
void qoo_widget_visited(struct qoo_toplevel *toplevel, struct qoo_cursor *by) {
	if (toplevel->widget && toplevel->mapped && qoo_toplevel_visible(toplevel)) {
		show_to(toplevel, by);
	}
}

/* They press something. When that is something else, they have seen it. */
void qoo_widget_past(struct qoo_cursor *by, struct qoo_toplevel *pressed) {
	struct visit *v = visit_by(by);
	if (v && (!pressed || v->id != pressed->id)) visit_end(by->server, v);
}

/* It comes to them: onto the desktop they are on, near where they point. */
bool qoo_widget_bring(struct qoo_toplevel *toplevel, struct qoo_cursor *by) {
	struct qoo_output *to = NULL;
	int desktop = qoo_cursor_desktop(by, &to);
	if (!to || desktop < 0 || !qoo_may(by, toplevel, QOO_MOVE) ||
			!qoo_desktop_open_to(to, desktop, by)) {
		return false;
	}
	/* A deliberate move overrides the return to a missing screen, even
	 * if its temporary desktop is already the destination. */
	toplevel->home.screen[0] = '\0';
	toplevel->nparked = 0;
	qoo_toplevel_send_to_output(toplevel, to);
	if (!toplevel->sticky) {
		qoo_toplevel_send_to_desktop(toplevel, desktop);
	}
	struct wlr_box box;
	qoo_toplevel_frame_box(toplevel, &box);
	at_pointer(toplevel, by, &box);
	find_room(toplevel, &box);
	put_at(toplevel, box.x, box.y);
	show_to(toplevel, by);
	return true;
}

/* The gallery groups by this label. Two screens can both have a Desktop 1, but only one of
 * them is `here`. */
static void write_where(FILE *out, struct qoo_output *here, struct qoo_output *output,
		const char *where) {
	char place[256];
	snprintf(place, sizeof(place), "%s · %s", where, output->wlr_output->name);
	qoo_json_string(out, output == here || output->home ? where : place);
}

/* Those that this one can find, by the rules of the search in Apps: for a list of them. */
static void write_found(struct qoo_server *server, struct qoo_cursor *by, FILE *out) {
	struct qoo_output *here = NULL;
	qoo_cursor_desktop(by, &here);
	struct qoo_toplevel *toplevel;
	bool first = true;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (!toplevel->widget || qoo_widget_asks(toplevel) || !qoo_may_find(by, toplevel)) {
			continue;
		}
		char where[176];
		qoo_found_where(by, toplevel, where, sizeof(where));
		fprintf(out, "%s{\"window\":%u,\"pid\":%d,\"title\":", first ? "" : ",", toplevel->id,
			(int)toplevel->cseat->pid);
		qoo_json_string(out, qoo_toplevel_title(toplevel));
		fputs(",\"where\":", out);
		write_where(out, here, toplevel->output, where);
		fprintf(out, ",\"desktop\":%d,\"here\":%s,\"all\":%s}", toplevel->desktop + 1,
			qoo_toplevel_with(toplevel, by) ? "true" : "false",
			qoo_may(by, toplevel, QOO_CLOSE) ? "true" : "false");
		first = false;
	}
}

/* What the desktops are called, as far as that is for them to know: for what has been
 * taken away from one. They go by what is kept of a widget (kept_words). */
static void write_desktops(struct qoo_server *server, struct qoo_cursor *by, FILE *out) {
	if (server->locked || (by->guest && !by->own)) {
		return;
	}
	struct qoo_output *here = NULL, *output;
	struct wl_list *lists[] = {&server->outputs, &server->homes};
	bool first = true;
	qoo_cursor_desktop(by, &here);
	for (size_t i = 0; i < sizeof(lists) / sizeof(lists[0]); i++) {
		wl_list_for_each(output, lists[i], link) {
			for (int d = 0; d < output->ndesktops; d++) {
				char where[176];
				if (output->desktop_owner[d] || !qoo_desktop_named_to(output, d, by)) {
					continue;
				}
				qoo_desktop_where(by, output, d, where, sizeof(where));
				fputs(first ? "{" : ",{", out);
				if (output->home) {
					fprintf(out, "\"home\":\"%016" PRIx64 "\"", output->home);
				} else {
					fputs("\"output\":", out);
					qoo_json_string(out, output->wlr_output->name);
					fprintf(out, ",\"desktop\":%d", qoo_ordinary_number(output, d) + 1);
				}
				fputs(",\"where\":", out);
				write_where(out, here, output, where);
				fputc('}', out);
				first = false;
			}
		}
	}
}

/* `widgets CURSOR [visit|bring WINDOW]`, from the control socket. */
void qoo_widgets_find(struct qoo_server *server, struct qoo_cursor *by, const char *what,
		uint32_t id, FILE *out) {
	struct qoo_toplevel *toplevel = id ? qoo_toplevel_by_id(server, id) : NULL;
	if (!what[0]) {
		fputs("{\"ok\":true,\"widgets\":[", out);
		write_found(server, by, out);
		fputs("],\"desktops\":[", out);
		write_desktops(server, by, out);
		fputs("]}", out);
		return;
	}
	bool well = toplevel && toplevel->widget && qoo_may_find(by, toplevel);
	if (well && !strcmp(what, "visit")) {
		qoo_desktop_visit(by, toplevel);
	} else {
		well = well && !strcmp(what, "bring") && qoo_widget_bring(toplevel, by);
	}
	fputs(well ? "{\"ok\":true}" :
		"{\"ok\":false,\"error\":\"there is no such widget for them\"}", out);
}

/* ---- what it asks for ----------------------------------------------------- */

/* Somebody who has just done something in it, and may do this. */
static struct qoo_cursor *acting(struct qoo_hands *hands, uint32_t person,
		enum qoo_level level) {
	struct hand *hand = hand_of(hands, person);
	struct qoo_cursor *cursor = hand && hands->toplevel ?
		qoo_cursor_by_id(hands->toplevel->server, person) : NULL;
	return cursor && hand->acted_at && qoo_now_msec() - hand->acted_at < JUST_MS &&
		may(hands, cursor, level) ? cursor : NULL;
}

static void handle_destroy(struct wl_client *client, struct wl_resource *resource) {
	wl_resource_destroy(resource);
}

static void widget_destroy(struct wl_client *client, struct wl_resource *resource) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	if (hands->toplevel && hands->toplevel->mapped) { // (there would be nobody to say who may use it)
		wl_resource_post_error(resource, QOO_WIDGET_MANAGER_V1_ERROR_MORE,
			"its window is still there");
	}
	wl_resource_destroy(resource);
}

static void handle_restore(struct wl_client *client, struct wl_resource *resource,
		const char *kept) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct qoo_cseat *cs = qoo_cseat_for_client(door.server, client);
	char *words = !cs->ticketed && hands->toplevel && !hands->toplevel->mapped &&
		!strncmp(kept, "ticket=", 7) ? ticket_take(kept + 7) : NULL;
	if (!words) {
		wl_resource_post_error(resource, QOO_WIDGET_MANAGER_V1_ERROR_TICKET,
			"that ticket is not good, or is not any more");
		return;
	}
	cs->ticketed = true;
	hands->restore = words;
	char *said = strdup(words);
	struct kept what = kept_read(said);
	hands->toplevel->widget = !what.window;
	hands->above = what.above && !what.window;
	free(said);
}

static void take_hold(struct wl_resource *resource, uint32_t person,
		enum qoo_cursor_mode mode, uint32_t edges) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct hand *hand = hand_of(hands, person);
	struct qoo_cursor *cursor = hand && hands->toplevel ?
		qoo_cursor_by_id(hands->toplevel->server, person) : NULL;
	if (cursor && cursor->in == hands->toplevel && cursor->nforwarded > 0 &&
			cursor->mode == QOO_MODE_PASSTHROUGH && may(hands, cursor, QOO_MOVE)) {
		qoo_cursor_begin_interactive(cursor, hands->toplevel, mode, edges);
	}
}

static void handle_move(struct wl_client *client, struct wl_resource *resource,
		uint32_t person) {
	take_hold(resource, person, QOO_MODE_MOVE, 0);
}

static void handle_resize(struct wl_client *client, struct wl_resource *resource,
		uint32_t person, uint32_t edges) {
	edges &= WLR_EDGE_TOP | WLR_EDGE_BOTTOM | WLR_EDGE_LEFT | WLR_EDGE_RIGHT;
	if (edges) {
		take_hold(resource, person, QOO_MODE_RESIZE, edges);
	}
}

static void handle_set_shape(struct wl_client *client, struct wl_resource *resource,
		uint32_t person, const char *shape) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct hand *hand = hand_of(hands, person);
	struct qoo_cursor *cursor = hand && hands->toplevel ?
		qoo_cursor_by_id(hands->toplevel->server, person) : NULL;
	if (!cursor) {
		return;
	}
	hand->shape = qoo_shape_from_name(shape);
	if (cursor->in == hands->toplevel && cursor->mode == QOO_MODE_PASSTHROUGH &&
			cursor->shape != (int)hand->shape) {
		qoo_cursor_set_shape(cursor, hand->shape);
	}
}

static void handle_set_named(struct wl_client *client, struct wl_resource *resource,
		uint32_t person, uint32_t on) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct hand *hand = hand_of(hands, person);
	struct qoo_cursor *cursor = hand && hand->in && hands->toplevel ?
		qoo_cursor_by_id(hands->toplevel->server, person) : NULL;
	if (cursor && cursor->in == hands->toplevel) {
		set_named(hand, cursor, on);
	}
}

static void handle_set_scrolls(struct wl_client *client, struct wl_resource *resource,
		uint32_t on) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	hands->scrolls = on;
}

static void handle_set_menu(struct wl_client *client, struct wl_resource *resource,
		const char *items) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	free(hands->menu);
	hands->menu = strdup(items);
}

const char *qoo_widget_menu(struct qoo_toplevel *toplevel) {
	return toplevel->hands ? toplevel->hands->menu : NULL;
}

static void handle_menu(struct wl_client *client, struct wl_resource *resource,
		uint32_t person) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct qoo_cursor *cursor = acting(hands, person, QOO_USE);
	if (cursor && hands->toplevel->widget && (!cursor->guest || cursor->own)) {
		qoo_menu_window(cursor, hands->toplevel);
	}
}

/* Text comes as a file, and only as one: what is read from a pipe may never end. */
static void handle_copy(struct wl_client *client, struct wl_resource *resource,
		uint32_t person, int32_t fd, uint32_t size) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct qoo_cursor *cursor = acting(hands, person, QOO_USE);
	struct stat st;
	if (cursor && size > 0 && size <= TEXT_MOST && fstat(fd, &st) == 0 &&
			S_ISREG(st.st_mode) && st.st_size >= size) {
		char *text = calloc(1, (size_t)size + 1);
		if (text && pread(fd, text, size, 0) == (ssize_t)size && text[0]) {
			qoo_clip_set(cursor, text);
		}
		free(text);
	}
	close(fd);
}

static void paste_done(void *data, const char *words, const char *why) {
	struct hand *hand = data;
	hand->read = NULL;
	size_t size = words ? strlen(words) : 0;
	struct qoo_toplevel *toplevel = hand->of->toplevel;
	struct qoo_cursor *cursor = toplevel ?
		qoo_cursor_by_id(toplevel->server, hand->person) : NULL;
	if (size == 0 || size > TEXT_MOST || !cursor || !may(hand->of, cursor, QOO_USE)) {
		return; // (that can have taken a while)
	}
	int fd = memfd_create("qoo-pasted", MFD_CLOEXEC);
	if (fd >= 0 && write(fd, words, size) == (ssize_t)size) {
		qoo_widget_v1_send_pasted(hand->of->resource, hand->person, fd, (uint32_t)size);
	}
	if (fd >= 0) {
		close(fd);
	}
}

static void handle_paste(struct wl_client *client, struct wl_resource *resource,
		uint32_t person) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	struct qoo_cursor *cursor = acting(hands, person, QOO_USE);
	struct hand *hand = hand_of(hands, person);
	const char *why;
	if (cursor && !hand->read && hand->pasted_at &&
			qoo_now_msec() - hand->pasted_at < JUST_MS) {
		hand->pasted_at = 0; // (once for each time they ask for it)
		hand->read = qoo_clip_read(cursor, paste_done, hand, &why);
	}
}

static const struct qoo_widget_v1_interface widget_impl = {
	.destroy = widget_destroy,
	.restore = handle_restore,
	.move = handle_move,
	.resize = handle_resize,
	.set_shape = handle_set_shape,
	.set_scrolls = handle_set_scrolls,
	.set_menu = handle_set_menu,
	.menu = handle_menu,
	.copy = handle_copy,
	.paste = handle_paste,
	.set_named = handle_set_named,
};

/* ---- from its menu -------------------------------------------------------- */

static void leaving_gone(struct wl_listener *listener, void *data) {
	struct leaving *leaving = wl_container_of(listener, leaving, destroy);
	wl_list_remove(&leaving->destroy.link);
	wl_event_source_remove(leaving->timer);
	free(leaving);
}

static int leaving_late(void *data) {
	struct leaving *leaving = data;
	wl_client_destroy(leaving->client);
	return 0;
}

/* The program has a moment to go by itself. It cannot get out of that: not by saying that its
 * window is no widget any more, nor by closing it and showing another. */
static void leave(struct qoo_server *server, struct wl_client *client) {
	if (wl_client_get_destroy_listener(client, leaving_gone)) {
		return; // (it was told already)
	}
	struct leaving *leaving = calloc(1, sizeof(*leaving));
	leaving->client = client;
	leaving->timer = wl_event_loop_add_timer(server->loop, leaving_late, leaving);
	if (!leaving->timer) {
		free(leaving);
		wl_client_destroy(client);
		return;
	}
	leaving->destroy.notify = leaving_gone;
	wl_client_add_destroy_listener(client, &leaving->destroy);
	wl_event_source_timer_update(leaving->timer, LEAVE_MS);
}

/* What somebody has chosen for it. (To remove it is not for it to refuse.) */
void qoo_widget_chosen(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor,
		const char *what) {
	struct qoo_hands *hands = toplevel->hands;
	bool remove = !strcmp(what, "remove");
	if (!hands) {
		if (remove) {
			wlr_xdg_toplevel_send_close(toplevel->xdg_toplevel);
		}
		return;
	}
	if (cursor) {
		hand_acts(hand_get(hands, cursor), true);
	} else {
		hands->chosen_at = qoo_now_msec();
	}
	qoo_widget_v1_send_chosen(hands->resource, cursor ? cursor->id : 0, what);
	if (remove) {
		leave(toplevel->server, wl_resource_get_client(hands->resource));
	}
}

/* Has this person (0: whoever has the control socket) just done something in a window of
 * that process? It can say what it likes about that, and may be somebody's program. One press is
 * good for one thing: who asks a second time is told no. `all`: may they do everything with it,
 * or only use it? */
bool qoo_widget_acted(struct qoo_server *server, int pid, uint32_t person, bool *all) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		struct qoo_hands *hands = toplevel->hands;
		if (!hands || !toplevel->cseat || (int)toplevel->cseat->pid != pid) {
			continue;
		}
		struct hand *hand = person ? hand_of(hands, person) : NULL;
		uint32_t *when = hand ? &hand->pressed_at : &hands->chosen_at;
		uint32_t at = hand || !person ? *when : 0;
		if (at && qoo_now_msec() - at < JUST_MS) {
			*when = 0;
			if (hand) {
				hand->spent = true;
			}
			struct qoo_cursor *cursor = qoo_cursor_by_id(server, person);
			*all = !person || (cursor && may(hands, cursor, QOO_MOVE | QOO_CLOSE));
			return true;
		}
	}
	*all = false;
	return false;
}

/* Is that the question whether one of them may have something, or whether one that was taken away
 * is to come back? It goes with that one, and is in no list. (Only
 * what comes with a ticket can be: no other program is hidden by such a name.) */
bool qoo_widget_asks(struct qoo_toplevel *toplevel) {
	const char *id = toplevel->xdg_toplevel->app_id;
	return toplevel->hands && id && !strcmp(id, "qoo.widget.question");
}

/* Where one is and whose, for whoever is to bring it back. */
char *qoo_widget_where(struct qoo_toplevel *toplevel) {
	return toplevel->widget || toplevel->hands ? kept_words(toplevel, true) : NULL;
}

/* Make any window one, where it was before if that is known, or an ordinary one again. */
void qoo_widget_set(struct qoo_toplevel *toplevel, bool on, const char *restore) {
	if (toplevel->hands || toplevel->widget == on || !toplevel->mapped) {
		return;
	}
	if (!on) visits_end(toplevel->server, 0, toplevel->id);
	if (on) {
		qoo_toplevel_set_fullscreen(toplevel, false, false);
		qoo_toplevel_set_minimized(toplevel, false);
		qoo_toplevel_set_tile(toplevel, QOO_TILE_NONE);
		qoo_toplevel_set_on_top(toplevel, false);
	}
	struct wlr_box box;
	qoo_toplevel_frame_box(toplevel, &box);
	toplevel->widget = on;
	toplevel->comes_back = on && restore && *restore;
	qoo_toplevel_set_frame_box(toplevel, &box); // (it has the room of its frame, too)
	qoo_toplevel_raise(toplevel);
	qoo_arrange_changed_of(toplevel);
	qoo_toplevel_refresh_focus(toplevel);
	if (on && restore && *restore) {
		put(toplevel, restore);
	}
	qoo_foreign_sync(toplevel->server);
	qoo_panel_update(toplevel->server);
}

/* ---- coming and going ----------------------------------------------------- */

static void hands_empty(struct qoo_hands *hands) {
	struct qoo_cursor *cursor;
	if (hands->toplevel) {
		wl_list_for_each(cursor, &hands->toplevel->server->cursors, link) {
			if (cursor->in == hands->toplevel) {
				struct hand *hand = hand_of(hands, cursor->id);
				cursor->in = NULL;
				cursor->nforwarded = 0;
				if (hand) set_named(hand, cursor, false);
			}
		}
	}
	struct hand *hand, *tmp;
	wl_list_for_each_safe(hand, tmp, &hands->hands, link) {
		hand_free(hand);
	}
}

static void widget_resource_destroy(struct wl_resource *resource) {
	struct qoo_hands *hands = wl_resource_get_user_data(resource);
	hands_empty(hands);
	if (hands->toplevel) {
		hands->toplevel->hands = NULL; // (which has gone, or is about to)
	}
	if (hands->tell) {
		wl_event_source_remove(hands->tell);
	}
	door.count--;
	free(hands->menu);
	free(hands->restore);
	free(hands->kept);
	free(hands);
}

/* Its window has closed, or is gone altogether. */
void qoo_widget_closed(struct qoo_toplevel *toplevel, bool gone) {
	visits_end(toplevel->server, 0, toplevel->id);
	struct qoo_hands *hands = toplevel->hands;
	if (!hands) {
		toplevel->widget = false;
		return;
	}
	hands_empty(hands);
	free(hands->kept);
	hands->kept = NULL;
	hands->scale = 0;
	hands->over = false;
	if (hands->put && !gone) { // (if it is shown again it is where it was, and as open)
		free(hands->restore);
		hands->restore = kept_words(toplevel, true);
	}
	if (gone) {
		hands->toplevel = NULL;
		toplevel->hands = NULL;
	}
}

static void manager_get_widget(struct wl_client *client, struct wl_resource *resource,
		uint32_t id, struct wl_resource *toplevel_resource) {
	struct qoo_server *server = wl_resource_get_user_data(resource);
	struct wlr_xdg_toplevel *xdg = wlr_xdg_toplevel_from_resource(toplevel_resource);
	struct wlr_scene_tree *tree = xdg ? xdg->base->data : NULL;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	if (toplevel && (toplevel->hands || toplevel->mapped)) {
		wl_resource_post_error(resource, toplevel->hands ? QOO_WIDGET_MANAGER_V1_ERROR_TWICE :
			QOO_WIDGET_MANAGER_V1_ERROR_TOO_LATE, "it is one already, or shown");
		return;
	}
	if (qoo_cseat_for_client(server, client)->ticketed) {
		wl_resource_post_error(resource, QOO_WIDGET_MANAGER_V1_ERROR_MORE,
			"a ticket is good for one window");
		return;
	}
	struct qoo_hands *hands = calloc(1, sizeof(*hands));
	struct wl_resource *made = hands ? wl_resource_create(client, &qoo_widget_v1_interface,
		wl_resource_get_version(resource), id) : NULL;
	if (!made) {
		free(hands);
		wl_client_post_no_memory(client);
		return;
	}
	hands->resource = made;
	hands->toplevel = toplevel;
	hands->tell = wl_event_loop_add_timer(server->loop, tell_kept, hands);
	wl_list_init(&hands->hands);
	door.count++;
	wl_resource_set_implementation(made, &widget_impl, hands, widget_resource_destroy);
	if (toplevel) {
		toplevel->hands = hands;
		toplevel->widget = true; // (unless its ticket says something else)
	}
}

static const struct qoo_widget_manager_v1_interface manager_impl = {
	.destroy = handle_destroy,
	.get_widget = manager_get_widget,
};

static void manager_bind(struct wl_client *client, void *data, uint32_t version, uint32_t id) {
	struct wl_resource *resource =
		wl_resource_create(client, &qoo_widget_manager_v1_interface, (int)version, id);
	if (!resource) {
		wl_client_post_no_memory(client);
		return;
	}
	wl_resource_set_implementation(resource, &manager_impl, data, NULL);
}

/* ---- the program that runs them ------------------------------------------- */

/* Is there one, and is it wanted? */
bool qoo_widgets_there(struct qoo_server *server) {
	const char *said = qoo_setting_get(server, "widgets");
	return door.path && !(said && !strcmp(said, "off")) && qoo_program_exists("qoo-widgets");
}

/* Where it can be spoken to (as in widgets/hub/hub.py). NULL: nowhere. */
const char *qoo_widgets_path(void) {
	static char path[256];
	const char *said = getenv("QOO_WIDGETS_SOCKET"), *run = getenv("XDG_RUNTIME_DIR"),
		*display = getenv("WAYLAND_DISPLAY");
	if (said && *said) {
		snprintf(path, sizeof(path), "%s", said);
	} else if (!run || !display) {
		return NULL;
	} else {
		snprintf(path, sizeof(path), "%s/qoo-widgets/%s.sock", run, display);
	}
	return path;
}

/* Somebody wants something of it who cannot start it. (It ends at once if there is one.) */
void qoo_widgets_run(struct qoo_server *server) {
	static uint32_t last;
	uint32_t now = qoo_now_msec();
	if (!last || now - last > 3000) { // (it takes a moment, and they may ask again meanwhile)
		last = now ? now : 1;
		qoo_spawn(server, NULL, "exec qoo-widgets start");
	}
}

/* The place to choose or ask for one, for this cursor: what they add comes about where
 * they point, or on that desktop if they came from its menu. */
void qoo_widgets_open(struct qoo_cursor *cursor, struct qoo_output *output, int desktop) {
	struct qoo_server *server = cursor->server;
	struct qoo_output *at = NULL;
	int here = qoo_cursor_desktop(cursor, &at);
	if (!qoo_widgets_there(server) || qoo_lent(cursor) || !qoo_may_open(cursor) ||
			(output && !qoo_may_open_on(cursor->who, output, desktop))) {
		return;
	}
	char cmd[256], place[64];
	struct qoo_output *to = output ? output : at;
	if (to && to->home) { // (others can read what a program was started with)
		struct qoo_person *owner = qoo_home_owner(to);
		snprintf(place, sizeof(place), "home:%u", owner ? owner->id : 0);
	} else {
		snprintf(place, sizeof(place), "%s", to ? to->wlr_output->name : "");
	}
	if (output && (output != at || desktop != here)) {
		snprintf(cmd, sizeof(cmd), "qoo-widgets open %u %s %d", cursor->id,
			place, qoo_ordinary_number(output, desktop) + 1);
	} else if (at) {
		double px, py, x, y;
		qoo_cursor_glass(cursor, &px, &py);
		if (cursor->own) {
			qoo_own_spot(cursor, &px, &py);
		} else {
			qoo_plane_point(cursor, px, py, &px, &py);
		}
		corner(at, here, false, &x, &y);
		snprintf(cmd, sizeof(cmd), "qoo-widgets open %u %s %d %d %d", cursor->id,
			place, qoo_ordinary_number(at, here) + 1, (int)(px - x), (int)(py - y));
	} else {
		return;
	}
	qoo_spawn(server, cursor, cmd);
}

/* What was there before qoo restarted is there again. (It ends at once if there is none.) */
void qoo_widgets_start(struct qoo_server *server) {
	if (qoo_widgets_there(server)) {
		qoo_spawn(server, NULL, "exec qoo-widgets start --kept");
	}
}

void qoo_widgets_init(struct qoo_server *server, struct wlr_compositor *compositor) {
	door.server = server;
	wl_list_init(&door.lids);
	door.new_surface.notify = new_surface;
	wl_signal_add(&compositor->events.new_surface, &door.new_surface);
	door.global = wl_global_create(server->display, &qoo_widget_manager_v1_interface, 2,
		server, manager_bind);
	door.look = wl_event_loop_add_timer(server->loop, look, server);
	wl_list_init(&visits);
	visit_timer = wl_event_loop_add_timer(server->loop, shown_look, server);
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	size_t stem = server->ipc_path ? strlen(server->ipc_path) : 0;
	stem -= stem > 5 && !strcmp(server->ipc_path + stem - 5, ".sock") ? 5 : 0;
	int len = snprintf(addr.sun_path, sizeof(addr.sun_path), "%.*s-widgets", (int)stem,
		stem ? server->ipc_path : "");
	if (!stem || len < 0 || (size_t)len >= sizeof(addr.sun_path) || !door.global || !door.look) {
		return;
	}
	door.fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	unlink(addr.sun_path);
	mode_t before = umask(0177); // (as for the control socket)
	bool bound = door.fd >= 0 && bind(door.fd, (struct sockaddr *)&addr, sizeof(addr)) == 0;
	umask(before);
	if (bound && listen(door.fd, 64) == 0) {
		door.path = strdup(addr.sun_path);
		door.source = wl_event_loop_add_fd(server->loop, door.fd, WL_EVENT_READABLE, door_open,
			server);
	} else {
		wlr_log(WLR_ERROR, "no door for widgets: %s", strerror(errno));
	}
}

void qoo_widgets_finish(void) {
	wl_list_remove(&door.new_surface.link);
	if (door.path) {
		unlink(door.path);
		free(door.path);
		door.path = NULL;
	}
}
