/* What a pointer and a keyboard do in a Mac app's windows, told to the Mac. */
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <xkbcommon/xkbcommon-compose.h>

#include "cursor-shape-v1-client.h"
#include "qoo-hands-v1-client.h"
#include "viewer.h"
#include "xdg-shell-client.h"

#define DOWN_MAX 32
#define TITLE 28  // points: how high a Mac title bar is at least
#define STILL 4   // no further than this, and it was a click

struct actor {
	uint32_t cursor; // of qoo's; 0: not known
	uint8_t kind;    // 0 not known, 1 a person, 2 an agent, as the wire has it
};

struct input {
	struct instance *instance;
	struct qoo_hands_v1 *hands;
	struct actor points, types; // whose pointer and whose keyboard this is now
	bool mac; // that keyboard is a Mac's: Command is where it is there
	struct wl_pointer *pointer;
	struct wl_keyboard *keyboard;
	struct wp_cursor_shape_device_v1 *shape;
	struct xkb_context *xkb;
	struct xkb_keymap *keymap;
	struct xkb_state *state;
	struct xkb_compose_table *compositions; // NULL: none for this language
	struct xkb_compose_state *compose;

	struct window *over; // the pointer is in it
	double x, y;
	bool moved;
	uint32_t enter_serial, press_serial;
	uint8_t buttons;     // bit for each held
	uint32_t drag_serial, drag_sequence; // the last press: qoo's number, and ours
	int drag_button;
	struct {
		uint32_t serial; // 0: no press waits
		double x, y;
	} title;             // a press in a title bar, that may yet move the window
	struct {
		double dx, dy;
		bool any, finger, end;
	} scroll;            // of this frame

	struct window *focus; // types in it
	struct {
		xkb_keycode_t key;
		struct mac_key sent; // (its release says the same)
	} down[DOWN_MAX];
	int ndown;
	struct wl_event_source *repeat;
	xkb_keycode_t repeating;
	int repeat_every, repeat_after; // milliseconds
};

/* Every message about input begins with whose it is. (An older qoo, or another compositor,
 * does not say, nor does qoo to what an agent has started: then nobody vouches for it.) */
static struct wire_out *begin(struct input *input, enum wire_kind kind,
		struct window *window) {
	struct link *link = input->instance->viewer->link;
	if (!link || !window || !window->id || input->instance->viewer->trouble ||
			handoff_holds(window_root(window))) {
		return NULL; // (the Mac does not know it, or not yet again; or is locked; or it is
		             // in use there)
	}
	struct wire_out *out = link_begin(link, kind, window->id);
	const struct actor *actor = kind == WIRE_V_FOCUS || kind == WIRE_V_KEY ?
		&input->types : &input->points;
	wire_put_u32(out, actor->cursor);
	wire_put_u8(out, actor->kind);
	return out;
}

static void send(struct input *input) {
	link_send(input->instance->viewer->link);
}

static void resume(struct input *input, struct window *window);

/* ---- pointer ------------------------------------------------------------- */

/* Something the Mac is to answer for. */
static void put_sequence(struct input *input, struct wire_out *out) {
	wire_put_u32(out, ++input->instance->viewer->sequence);
}

static enum command_key command(const struct input *input) {
	return input->mac ? COMMAND_SUPER : input->instance->viewer->command;
}

static uint8_t held(struct input *input) {
	return input->state ? mac_held(input->state, command(input)) : 0;
}

static void put_place(struct input *input, struct wire_out *out) {
	wire_put_f32(out, (float)(input->x - input->over->offset_x));
	wire_put_f32(out, (float)(input->y - input->over->offset_y));
	wire_put_u32(out, input->over->picture_geometry);
	wire_put_u8(out, held(input));
}

/* (In a window that has no picture yet there is nothing to point at.) */
static bool seen(struct input *input) {
	return input->over && input->over->picture_geometry &&
		!input->instance->viewer->trouble && !handoff_holds(window_root(input->over));
}

static void send_motion(struct input *input) {
	struct wire_out *out = input->moved && seen(input) ?
		begin(input, WIRE_V_MOTION, input->over) : NULL;
	input->moved = false;
	if (out) {
		put_place(input, out);
		send(input);
	}
}

static void send_button(struct input *input, int button, bool down) {
	struct wire_out *out = begin(input, WIRE_V_BUTTON, input->over);
	if (out) {
		put_sequence(input, out);
		put_place(input, out);
		wire_put_u8(out, (uint8_t)button);
		wire_put_u8(out, down);
		send(input);
	}
}

void input_drop_buttons(struct input *input) {
	for (int i = 0; i < 3; i++) {
		if (input->buttons & 1 << i) {
			send_button(input, i, false);
		}
	}
	input->buttons = 0;
}

void input_shape(struct input *input) {
	if (!input || !input->pointer || !input->over) {
		return;
	}
	uint8_t shape = input->instance->shape;
	int hot_x = 0, hot_y = 0;
	struct wl_surface *drawing = shape_drawing(input->instance, &hot_x, &hot_y);
	if (!shape || drawing) {
		wl_pointer_set_cursor(input->pointer, input->enter_serial, drawing, hot_x, hot_y);
	} else if (input->shape) {
		wp_cursor_shape_device_v1_set_shape(input->shape, input->enter_serial, shape);
	}
}

/* A host that never says when a press is to move this app's window (ASK) leaves that to us:
 * whoever takes hold of the title bar and drags moves the window here. */
static bool on_title(struct input *input) {
	struct window *window = input->over;
	double y = window ? input->y - window->offset_y : -1;
	return window && window->toplevel && !window->fullscreen && !input->buttons &&
		!input->instance->app->asks && y >= 0 && y < TITLE;
}

static void title_drag(struct input *input) {
	if (input->title.serial && input->over && (fabs(input->x - input->title.x) > STILL ||
			fabs(input->y - input->title.y) > STILL)) {
		xdg_toplevel_move(input->over->toplevel, input->instance->seat,
			input->title.serial);
		input->title.serial = 0; // (its release is qoo's, or is of no press here)
	}
}

static void pointer_enter(void *data, struct wl_pointer *pointer, uint32_t serial,
		struct wl_surface *surface, wl_fixed_t x, wl_fixed_t y) {
	struct input *input = data;
	input->over = surface ? window_by_surface(input->instance, surface) : NULL;
	input->enter_serial = serial;
	input->x = wl_fixed_to_double(x);
	input->y = wl_fixed_to_double(y);
	input->moved = true;
	input_shape(input);
}

static void send_leave(struct input *input) {
	input->title.serial = 0;
	input_drop_buttons(input);
	if (begin(input, WIRE_V_LEAVE, input->over)) {
		send(input);
	}
	input->moved = false;
	memset(&input->scroll, 0, sizeof(input->scroll));
}

/* The pointer has left, or its window or the pointer itself has gone. */
static void let_go_pointer(struct input *input) {
	send_leave(input);
	input->over = NULL;
}

static void pointer_leave(void *data, struct wl_pointer *pointer, uint32_t serial,
		struct wl_surface *surface) {
	let_go_pointer(data);
}

static void pointer_motion(void *data, struct wl_pointer *pointer, uint32_t time,
		wl_fixed_t x, wl_fixed_t y) {
	struct input *input = data;
	input->x = wl_fixed_to_double(x);
	input->y = wl_fixed_to_double(y);
	input->moved = true;
	title_drag(input);
}

static void pointer_button(void *data, struct wl_pointer *pointer, uint32_t serial,
		uint32_t time, uint32_t button, uint32_t state) {
	struct input *input = data;
	int which = button == BTN_LEFT ? 0 : button == BTN_RIGHT ? 1 :
		button == BTN_MIDDLE ? 2 : -1;
	bool down = state == WL_POINTER_BUTTON_STATE_PRESSED;
	if (down && seen(input)) {
		resume(input, input->over);
	}
	if (which == 0 && down && on_title(input)) {
		input->title.serial = serial;
		input->title.x = input->x;
		input->title.y = input->y;
		return;
	} else if (which == 0 && !down && input->title.serial && seen(input)) {
		send_motion(input); // it was a click after all: the Mac gets the whole of it
		send_button(input, which, true);
		send_button(input, which, false);
		input->title.serial = 0;
		return;
	}
	input->title.serial = 0;
	if (which < 0 || !seen(input) || down == !!(input->buttons & 1 << which)) {
		return; // (also a release of one that was dropped)
	}
	send_motion(input); // first go there
	if (down) {
		input->press_serial = serial;
		input->buttons |= (uint8_t)(1 << which);
	} else {
		input->buttons &= (uint8_t)~(1 << which);
	}
	send_button(input, which, down);
	if (down) {
		input->drag_serial = serial;
		input->drag_sequence = input->instance->viewer->sequence;
		input->drag_button = which;
	}
}

static void pointer_axis(void *data, struct wl_pointer *pointer, uint32_t time,
		uint32_t axis, wl_fixed_t value) {
	struct input *input = data;
	*(axis == WL_POINTER_AXIS_VERTICAL_SCROLL ? &input->scroll.dy :
		&input->scroll.dx) += wl_fixed_to_double(value);
	input->scroll.any = true;
}

static void pointer_axis_source(void *data, struct wl_pointer *pointer,
		uint32_t source) {
	struct input *input = data;
	input->scroll.finger = source == WL_POINTER_AXIS_SOURCE_FINGER;
}

static void pointer_axis_stop(void *data, struct wl_pointer *pointer, uint32_t time,
		uint32_t axis) {
	struct input *input = data;
	input->scroll.any = input->scroll.end = true;
}

static void pointer_axis_discrete(void *data, struct wl_pointer *pointer,
		uint32_t axis, int32_t steps) {
}

static void pointer_axis_value120(void *data, struct wl_pointer *pointer,
		uint32_t axis, int32_t part) {
}

/* All that happened at once is told at once. */
static void pointer_frame(void *data, struct wl_pointer *pointer) {
	struct input *input = data;
	send_motion(input);
	struct wire_out *out = input->scroll.any && seen(input) ?
		begin(input, WIRE_V_SCROLL, input->over) : NULL;
	if (out) {
		put_sequence(input, out);
		put_place(input, out);
		wire_put_f32(out, (float)input->scroll.dx);
		wire_put_f32(out, (float)input->scroll.dy);
		wire_put_u8(out, input->scroll.finger);
		wire_put_u8(out, input->scroll.end);
		send(input);
	}
	memset(&input->scroll, 0, sizeof(input->scroll));
}

static const struct wl_pointer_listener pointer_listener = {
	.enter = pointer_enter,
	.leave = pointer_leave,
	.motion = pointer_motion,
	.button = pointer_button,
	.axis = pointer_axis,
	.frame = pointer_frame,
	.axis_source = pointer_axis_source,
	.axis_stop = pointer_axis_stop,
	.axis_discrete = pointer_axis_discrete,
	.axis_value120 = pointer_axis_value120,
};

/* ---- keyboard ------------------------------------------------------------ */

static void send_focus(struct input *input, struct window *window, bool on) {
	struct wire_out *out = window && handoff_waits(window) ? NULL : begin(input, WIRE_V_FOCUS, window);
	if (out) {
		wire_put_u8(out, on);
		send(input);
	}
}

/* It was in use on the Mac, and is back: now somebody does something in it again. (That it
 * is back is no reason for the Mac to take keys from here.) */
static void resume(struct input *input, struct window *window) {
	if (window && handoff_resume(window_root(window))) {
		input->moved = input->over; // (it goes there first)
		if (input->focus == window_root(window)) {
			clip_tell(input->instance->clip);
			send_focus(input, input->focus, true);
		}
	}
}

static void send_key(struct input *input, struct mac_key key, bool down, bool repeat) {
	if (key.code == WIRE_NO_KEY && !key.letter && !key.text[0]) {
		return;
	}
	struct wire_out *out = begin(input, WIRE_V_KEY, input->focus);
	if (out) {
		put_sequence(input, out);
		wire_put_u16(out, key.code);
		wire_put_u32(out, key.letter);
		wire_put_u8(out, down);
		wire_put_u8(out, repeat);
		wire_put_u8(out, key.held);
		wire_put_str(out, key.text);
		send(input);
		if (down) {
			clip_typed(input->instance->clip, key.letter, key.held);
		}
	}
}

/* Dead keys, and what follows a Compose key, are put together here: only the
 * finished letter goes to the Mac. */
static struct mac_key composed(struct input *input, xkb_keycode_t code,
		struct mac_key key) {
	const struct mac_key nothing = { .code = WIRE_NO_KEY, .held = key.held };
	if (!input->compose || key.held & (WIRE_CONTROL | WIRE_OPTION | WIRE_COMMAND) ||
			xkb_compose_state_feed(input->compose,
				xkb_state_key_get_one_sym(input->state, code)) ==
			XKB_COMPOSE_FEED_IGNORED) {
		return key;
	}
	struct mac_key whole = nothing;
	switch (xkb_compose_state_get_status(input->compose)) {
	case XKB_COMPOSE_COMPOSING:
	case XKB_COMPOSE_CANCELLED:
		return nothing;
	case XKB_COMPOSE_COMPOSED:
		if (xkb_compose_state_get_utf8(input->compose, whole.text,
				sizeof(whole.text)) >= (int)sizeof(whole.text)) {
			return nothing; // (none is that long)
		}
		return whole;
	default:
		return key;
	}
}

static void repeat_stop(struct input *input) {
	input->repeating = 0;
	if (input->repeat) {
		wl_event_source_timer_update(input->repeat, 0);
	}
}

static int repeat_due(void *data) {
	struct input *input = data;
	int at = 0;
	while (at < input->ndown && input->down[at].key != input->repeating) {
		at++;
	}
	if (!input->repeating || !input->focus || at == input->ndown) {
		repeat_stop(input);
		return 0;
	}
	/* (Shift may have come since; but what was composed stays as it is.) */
	struct mac_key means = input->down[at].sent;
	if (means.code != WIRE_NO_KEY || means.letter) {
		means = mac_key_for(input->state, input->repeating, command(input));
	}
	send_key(input, means, true, true);
	wl_event_source_timer_update(input->repeat, input->repeat_every);
	return 0;
}

static void keyboard_keymap(void *data, struct wl_keyboard *keyboard,
		uint32_t format, int32_t fd, uint32_t size) {
	struct input *input = data;
	char *text = format == WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 && size > 0 ?
		mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0) : MAP_FAILED;
	close(fd);
	if (text == MAP_FAILED) {
		return;
	}
	struct xkb_keymap *keymap = xkb_keymap_new_from_buffer(input->xkb, text,
		strnlen(text, size), XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS);
	munmap(text, size);
	struct xkb_state *state = keymap ? xkb_state_new(keymap) : NULL;
	if (!state) {
		xkb_keymap_unref(keymap);
		return;
	}
	repeat_stop(input);
	xkb_state_unref(input->state);
	xkb_keymap_unref(input->keymap);
	input->keymap = keymap;
	input->state = state;
}

static void let_go_keys(struct input *input) {
	clip_forbid(input->instance->clip);
	repeat_stop(input);
	input->ndown = 0;
	send_focus(input, input->focus, false); // (which lets go of all keys)
	if (input->compose) {
		xkb_compose_state_reset(input->compose);
	}
}

/* What is typed goes elsewhere, or the window or the keyboard has gone. */
static void let_go_keyboard(struct input *input) {
	let_go_keys(input);
	struct window *window = input->focus;
	input->focus = NULL;
	if (window) {
		caret_update(window);
	}
	/* From here on nobody tells us what is held. */
	if (input->state) {
		xkb_state_update_mask(input->state, 0, 0, 0, 0, 0, 0);
	}
}

static void keyboard_enter(void *data, struct wl_keyboard *keyboard, uint32_t serial,
		struct wl_surface *surface, struct wl_array *keys) {
	struct input *input = data;
	struct window *window = surface ? window_by_surface(input->instance, surface) : NULL;
	/* A menu takes no focus of its own: on a Mac the keys go to the app. */
	window = window ? window_root(window) : NULL;
	if (window != input->focus) {
		let_go_keyboard(input);
		input->focus = window;
		if (window) {
			handoff_resume(window); // (they came to it by themselves)
		}
		clip_tell(input->instance->clip);
		send_focus(input, window, true);
		if (window) {
			window->typed = serial;
			caret_update(window);
		}
	}
}

static void keyboard_leave(void *data, struct wl_keyboard *keyboard, uint32_t serial,
		struct wl_surface *surface) {
	let_go_keyboard(data);
}

/* The modifiers, without the one that this key itself is; unless the other
 * of the two Shift keys, say, is down as well. */
static uint8_t held_besides(struct input *input, uint16_t code) {
	uint8_t own = mac_modifier(code);
	for (int i = 0; i < input->ndown; i++) {
		if (mac_modifier(input->down[i].sent.code) & own) {
			return held(input);
		}
	}
	return held(input) & (uint8_t)~own;
}

static void keyboard_key(void *data, struct wl_keyboard *keyboard, uint32_t serial,
		uint32_t time, uint32_t key, uint32_t state) {
	struct input *input = data;
	xkb_keycode_t code = key + 8;
	bool down = state == WL_KEYBOARD_KEY_STATE_PRESSED;
	if (!input->state || input->instance->viewer->trouble ||
			(input->focus && handoff_holds(input->focus))) {
		return; // (what goes down now is not known to be down later, either)
	}
	int at = 0;
	while (at < input->ndown && input->down[at].key != code) {
		at++;
	}
	struct mac_key means = {0};
	bool repeats = xkb_keymap_key_repeats(input->keymap, code);
	if (down) {
		resume(input, input->focus);
		input->press_serial = serial;
		if (at < input->ndown || at == DOWN_MAX) {
			return; // it is down already, or nobody has that many fingers
		}
		if (repeats) {
			repeat_stop(input);
		}
		means = composed(input, code, mac_key_for(input->state, code, command(input)));
		means.held = held_besides(input, means.code);
		input->down[input->ndown].key = code;
		input->down[input->ndown++].sent = means;
	} else if (at < input->ndown) {
		/* Whatever it would mean by now, that is the one to let go of. */
		means = input->down[at].sent;
		means.text[0] = '\0';
		input->down[at] = input->down[--input->ndown];
		means.held = held_besides(input, means.code);
	} else {
		return; // it went down somewhere else
	}
	send_key(input, means, down, false);
	bool typed = means.code != WIRE_NO_KEY || means.letter || means.text[0];
	if (down && typed && repeats && input->repeat_every > 0) {
		input->repeating = code;
		wl_event_source_timer_update(input->repeat, input->repeat_after);
	} else if (!down && code == input->repeating) {
		repeat_stop(input);
	}
}

static void keyboard_modifiers(void *data, struct wl_keyboard *keyboard,
		uint32_t serial, uint32_t depressed, uint32_t latched, uint32_t locked,
		uint32_t group) {
	struct input *input = data;
	const uint8_t shortcut = WIRE_CONTROL | WIRE_OPTION | WIRE_COMMAND;
	if (input->state) {
		uint8_t before = held(input) & shortcut;
		xkb_state_update_mask(input->state, depressed, latched, locked, 0, 0, group);
		if ((held(input) & shortcut) != before) {
			repeat_stop(input); // a letter held down is not a shortcut by now
		}
	}
}

static void keyboard_repeat_info(void *data, struct wl_keyboard *keyboard,
		int32_t rate, int32_t delay) {
	struct input *input = data;
	input->repeat_every = rate > 0 ? (rate > 200 ? 5 : 1000 / rate) : 0;
	input->repeat_after = delay > 0 ? delay : 1;
}

static const struct wl_keyboard_listener keyboard_listener = {
	.keymap = keyboard_keymap,
	.enter = keyboard_enter,
	.leave = keyboard_leave,
	.key = keyboard_key,
	.modifiers = keyboard_modifiers,
	.repeat_info = keyboard_repeat_info,
};

/* ---- whose hands ---------------------------------------------------------- */

/* What they held is let go of by them, and not by whoever comes now. The window may stay
 * the same: then the Mac has to be told of the next one, as qoo only says it here. */
static void hands_pointer(void *data, struct qoo_hands_v1 *hands, uint32_t cursor,
		uint32_t kind) {
	struct input *input = data;
	if (input->over) {
		send_leave(input);
		input->moved = true;
	}
	input->points = (struct actor){cursor, kind <= 2 ? (uint8_t)kind : 0};
}

static void hands_keyboard(void *data, struct qoo_hands_v1 *hands, uint32_t cursor,
		uint32_t kind) {
	struct input *input = data;
	if (input->focus) {
		let_go_keys(input);
	}
	input->types = (struct actor){cursor, kind <= 2 ? (uint8_t)kind : 0};
	if (input->focus) {
		clip_tell(input->instance->clip);
		send_focus(input, input->focus, true);
	}
}

/* Keys that are down by now were meant as the one before meant them, so they come up first. */
static void hands_command(void *data, struct qoo_hands_v1 *hands, uint32_t mac) {
	struct input *input = data;
	if (input->focus && input->ndown) {
		let_go_keys(input);
		input_found(input, input->focus);
	}
	input->mac = mac;
}

static const struct qoo_hands_v1_listener hands_listener = {
	.pointer = hands_pointer,
	.keyboard = hands_keyboard,
	.command = hands_command,
};

/* ---- the seat ------------------------------------------------------------- */

static void pointer_drop(struct input *input) {
	if (input->shape) {
		wp_cursor_shape_device_v1_destroy(input->shape);
		input->shape = NULL;
	}
	if (input->pointer) {
		let_go_pointer(input);
		wl_pointer_release(input->pointer);
		input->pointer = NULL;
	}
}

static void keyboard_drop(struct input *input) {
	if (input->keyboard) {
		let_go_keyboard(input);
		wl_keyboard_release(input->keyboard);
		input->keyboard = NULL;
	}
}

static void seat_capabilities(void *data, struct wl_seat *seat, uint32_t caps) {
	struct input *input = data;
	if (!(caps & WL_SEAT_CAPABILITY_POINTER)) {
		pointer_drop(input);
	}
	if (!(caps & WL_SEAT_CAPABILITY_KEYBOARD)) {
		keyboard_drop(input);
	}
	if ((caps & WL_SEAT_CAPABILITY_POINTER) && !input->pointer) {
		input->pointer = wl_seat_get_pointer(seat);
		wl_pointer_add_listener(input->pointer, &pointer_listener, input);
		if (input->instance->shapes) {
			input->shape = wp_cursor_shape_manager_v1_get_pointer(
				input->instance->shapes, input->pointer);
		}
	}
	if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !input->keyboard) {
		input->keyboard = wl_seat_get_keyboard(seat);
		wl_keyboard_add_listener(input->keyboard, &keyboard_listener, input);
	}
}

static void seat_name(void *data, struct wl_seat *seat, const char *name) {
}

static const struct wl_seat_listener seat_listener = {
	.capabilities = seat_capabilities,
	.name = seat_name,
};

struct input *input_create(struct instance *instance) {
	struct input *input = calloc(1, sizeof(*input));
	if (!input || !(input->xkb = xkb_context_new(XKB_CONTEXT_NO_FLAGS))) {
		abort();
	}
	input->instance = instance;
	const char *language = NULL;
	static const char *const names[] = { "LC_ALL", "LC_CTYPE", "LANG" };
	for (int i = 0; i < 3 && !(language && language[0]); i++) {
		language = getenv(names[i]);
	}
	input->compositions = xkb_compose_table_new_from_locale(input->xkb,
		language && language[0] ? language : "en_US.UTF-8",
		XKB_COMPOSE_COMPILE_NO_FLAGS);
	input->compose = input->compositions ? xkb_compose_state_new(
		input->compositions, XKB_COMPOSE_STATE_NO_FLAGS) : NULL;
	input->repeat = wl_event_loop_add_timer(instance->viewer->loop, repeat_due, input);
	wl_seat_add_listener(instance->seat, &seat_listener, input);
	if (instance->hands) {
		input->hands = qoo_hands_manager_v1_get_hands(instance->hands);
		qoo_hands_v1_add_listener(input->hands, &hands_listener, input);
	}
	return input;
}

void input_destroy(struct input *input) {
	if (!input) {
		return;
	}
	pointer_drop(input);
	keyboard_drop(input);
	if (input->hands) {
		qoo_hands_v1_destroy(input->hands);
	}
	wl_event_source_remove(input->repeat);
	xkb_compose_state_unref(input->compose);
	xkb_compose_table_unref(input->compositions);
	xkb_state_unref(input->state);
	xkb_keymap_unref(input->keymap);
	xkb_context_unref(input->xkb);
	free(input);
}

void input_forget(struct input *input, struct window *window) {
	if (input && input->over == window) {
		let_go_pointer(input);
	}
	if (input && input->focus == window) {
		let_go_keyboard(input);
	}
}

void input_lost(struct input *input) {
	if (!input) {
		return;
	}
	repeat_stop(input);
	input->ndown = 0;
	input->buttons = 0;
	input->drag_sequence = 0;
	input->moved = false;
	memset(&input->scroll, 0, sizeof(input->scroll));
}

void input_found(struct input *input, struct window *window) {
	if (input->focus == window) {
		clip_tell(input->instance->clip);
		send_focus(input, window, true);
	}
}

bool input_has_keys(struct input *input) {
	return input && input->focus && input->focus->id && !handoff_holds(input->focus);
}

bool input_types_in(struct input *input, const struct window *window) {
	return input && input->focus == window;
}

void input_pause(struct input *input) {
	if (input) {
		send_leave(input);
		let_go_keys(input);
	}
}

void input_withhold(struct input *input, struct window *window) {
	if (input && input->over && window_root(input->over) == window) {
		send_leave(input);
	}
	if (input && input->focus == window) {
		let_go_keys(input);
	}
}

void input_resume(struct input *input) {
	if (input) {
		send_focus(input, input->focus, true);
		input->moved = input->over; // (it goes there before the next press)
	}
}

void input_say_focus(struct input *input) {
	if (input) {
		send_focus(input, input->focus, true);
	}
}

uint32_t input_press_serial(struct input *input) {
	return input ? input->press_serial : 0;
}

uint32_t input_drag_serial(struct input *input, uint32_t sequence) {
	return input && sequence && input->drag_sequence == sequence &&
			input->buttons & 1 << input->drag_button ?
		input->drag_serial : 0;
}
