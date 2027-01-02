/*
 * Input devices and how they map onto cursors.
 *
 * Devices bind to a cursor lazily, on first use:
 *   - a mouse that moves for the first time gets a cursor of its own
 *     (or cursor 1, if no mouse is driving that yet), unless whoever has it
 *     is moving another one already (devices.c);
 *   - a keyboard that types for the first time joins the cursor whose mouse
 *     moved most recently and that has no keyboard yet.
 * So "wiggle your mouse, then type" pairs a keyboard with a mouse. Devices
 * that belong together (the nodes of one physical device, or the pointer and
 * keyboard of one remote-desktop client) start out on the same cursor.
 * Bindings and the control socket can reassign any device afterwards.
 */
#include <linux/input-event-codes.h>
#include <math.h>
#include <signal.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wlr/backend/libinput.h>
#include <wlr/backend/session.h>
#include <wlr/interfaces/wlr_keyboard.h>
#include <wlr/types/wlr_xdg_activation_v1.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "shell.h"
#include "sound.h"
#include "qoo.h"

uint32_t qoo_now_msec(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (uint32_t)(now.tv_sec * 1000 + now.tv_nsec / 1000000);
}

struct qoo_device *qoo_device_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		if (device->id == id) {
			return device;
		}
	}
	return NULL;
}

/* ---- assignment -------------------------------------------------------- */

static struct qoo_cursor *first_cursor(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (qoo_cursor_local(cursor)) {
			return cursor;
		}
	}
	return qoo_cursor_create(server, NULL, NULL, true);
}

static bool cursor_has_kind(struct qoo_cursor *cursor, enum qoo_device_kind kind) {
	struct qoo_device *device;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor == cursor && device->kind == kind && !device->synthetic) {
			return true;
		}
	}
	return false;
}

static struct qoo_cursor *sibling_cursor(struct qoo_device *device) {
	if (!device->group) {
		return NULL;
	}
	struct qoo_device *other;
	wl_list_for_each(other, &device->server->devices, link) {
		if (other != device && other->group == device->group && other->cursor) {
			return other->cursor;
		}
	}
	return NULL;
}

static struct qoo_cursor *pick_cursor_for_pointer(struct qoo_device *device) {
	struct qoo_server *server = device->server;
	struct qoo_cursor *cursor = sibling_cursor(device);
	if (cursor) {
		return cursor;
	}
	cursor = server->shared_pointer ? NULL : qoo_device_shares(device);
	if (cursor) {
		return cursor;
	}
	cursor = first_cursor(server);
	if (server->shared_pointer || !cursor_has_kind(cursor, QOO_DEVICE_POINTER)) {
		return cursor;
	}
	cursor = qoo_cursor_create(server, NULL, NULL, false);
	qoo_device_ask(device, cursor);
	return cursor;
}

static struct qoo_cursor *pick_cursor_for_keyboard(struct qoo_device *device) {
	struct qoo_server *server = device->server;
	struct qoo_cursor *cursor = sibling_cursor(device);
	if (cursor) {
		return cursor;
	}
	struct qoo_cursor *best = NULL, *best_free = NULL;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (!qoo_cursor_has_devices(cursor) || cursor->guest) {
			continue; // e.g. a cursor driven only by the control socket
		}
		if (!best || cursor->pointer_seq > best->pointer_seq) {
			best = cursor;
		}
		if (!cursor_has_kind(cursor, QOO_DEVICE_KEYBOARD) &&
				(!best_free || cursor->pointer_seq > best_free->pointer_seq)) {
			best_free = cursor;
		}
	}
	if (best_free) {
		return best_free;
	}
	return best ? best : first_cursor(server);
}

static void pointer_remove_wake(struct qoo_device *device) {
	if (device->waking) {
		wl_list_remove(&device->wake_motion.link);
		wl_list_remove(&device->wake_motion_absolute.link);
		wl_list_remove(&device->wake_button.link);
		wl_list_remove(&device->wake_axis.link);
		device->waking = false;
	}
}

static void swallow(struct qoo_device *device, uint32_t code);

/* A cursor has this keyboard no more. The app that it was typing in must not keep believing
 * that its keys are held. */
static void keys_leave(struct qoo_device *device, struct qoo_cursor *old) {
	old->last_keyboard = NULL;
	while (device->nsent > 0) { // (nor does the next one hear of those that come up)
		swallow(device, device->sent[--device->nsent].code);
	}
	if (qoo_switcher_of(device) == old) {
		qoo_switcher_drop(old); // (nobody will let go of that key)
	}
	struct qoo_cseat *typing = qoo_cursor_typing_target(old, NULL);
	if (typing && typing->keyboard_owner == old) {
		wlr_seat_keyboard_notify_clear_focus(typing->seat);
		qoo_cseat_sync_keyboard(typing, -1);
	}
}

/* `to` is who has it now, if that is somebody in a home that is on a monitor. Who else is in
 * one has it no more: whoever types has gone to another monitor, say. */
static void keys_follow(struct qoo_device *device, struct qoo_cursor *to) {
	struct qoo_cursor *in;
	wl_list_for_each(in, &device->server->cursors, link) {
		if (in->visits && in != to && in->last_keyboard == device) {
			keys_leave(device, in);
		}
	}
}

/* Whose keys are they? (visit.c) */
static struct qoo_cursor *keys_of(struct qoo_device *device) {
	struct qoo_cursor *cursor = device->cursor, *in = qoo_visit_typing(cursor);
	if (in != cursor) {
		qoo_visit_drive(cursor);
		in->key_seq = cursor->key_seq;
		in->last_keyboard = device;
	}
	keys_follow(device, in);
	return in;
}

/* Is the owner of this machine at that cursor, by a browser that shows the main screen? */
static void owner_here(struct qoo_cursor *cursor) {
	struct qoo_device *device;
	bool here = false;
	wl_list_for_each(device, &cursor->server->devices, link) {
		here = here || (device->owners && device->cursor == cursor);
	}
	qoo_person_vouched(cursor->who, here);
}

/* A device moves `old` no more. */
static void device_left(struct qoo_device *device, struct qoo_cursor *old) {
	if (old->last_pointer == device) {
		old->last_pointer = NULL;
		old->by_hand = 0; // (that hand is elsewhere: see hwcursor.c)
		qoo_cursor_release_buttons(old);
	}
	if (old->last_keyboard == device) {
		keys_leave(device, old);
	}
	keys_follow(device, NULL);
	if (!old->persistent && !qoo_cursor_has_devices(old)) {
		qoo_cursor_destroy(old);
	} else {
		owner_here(old);
	}
}

void qoo_device_assign(struct qoo_device *device, struct qoo_cursor *cursor) {
	if (device->guest) {
		return; // (a guest's never moves any cursor but theirs)
	}
	if (cursor && !device->synthetic && qoo_grant_dedicated(device->server, cursor)) {
		/* Never onto a cursor that is a program's: a new one instead. */
		cursor = qoo_cursor_create(device->server, NULL, NULL, false);
	}
	struct qoo_cursor *old = device->cursor;
	if (old == cursor || !cursor) {
		return;
	}
	qoo_handoff_device(device, false);
	if (device->kind == QOO_DEVICE_POINTER) {
		pointer_remove_wake(device);
		if (old) {
			wlr_cursor_detach_input_device(old->wlr_cursor, device->wlr_device);
		}
		wlr_cursor_attach_input_device(cursor->wlr_cursor, device->wlr_device);
		if (device->output) {
			/* A remote viewer sees one screen; its pointer stays on it. */
			wlr_cursor_map_input_to_output(cursor->wlr_cursor, device->wlr_device,
				device->output);
		}
	}
	device->cursor = cursor;
	device->shut = false;
	qoo_device_map(device);
	qoo_keyboard_lay(device);
	wlr_log(WLR_INFO, "device %u (%s) -> cursor %u", device->id,
		device->wlr_device->name ? device->wlr_device->name : "?", cursor->id);
	owner_here(cursor);
	qoo_notify_people(device->server, NULL);
	qoo_panel_update(device->server);

	if (old) {
		device_left(device, old);
		qoo_devices_settle(device->server); // (somebody has moved it)
	}
}

/* Whoever has it was shown out. */
void qoo_device_shut(struct qoo_device *device) {
	struct qoo_cursor *old = device->cursor;
	qoo_handoff_device(device, false);
	device->shut = true;
	device->cursor = NULL;
	if (device->kind == QOO_DEVICE_POINTER) {
		pointer_remove_wake(device);
		if (old) {
			wlr_cursor_detach_input_device(old->wlr_cursor, device->wlr_device);
		}
	}
	if (old) {
		device_left(device, old);
	}
}

/* ---- spawning ---------------------------------------------------------- */

pid_t qoo_spawn(struct qoo_server *server, struct qoo_cursor *cursor,
		const char *cmd) {
	return qoo_spawn_app(server, cursor, cmd, NULL);
}

/* For a program about to be started: signals do what they do anywhere. (qoo
 * has some of them for itself, and one that was started in the background by
 * a script was told to ignore Ctrl+C: a terminal in it would pass that on to
 * everything run there.) */
void qoo_child_signals(void) {
	sigset_t none;
	sigemptyset(&none);
	sigprocmask(SIG_SETMASK, &none, NULL);
	static const int usual[] = {SIGHUP, SIGINT, SIGQUIT, SIGTERM, SIGPIPE, SIGCHLD,
		SIGTSTP, SIGTTIN, SIGTTOU};
	for (size_t i = 0; i < sizeof(usual) / sizeof(usual[0]); i++) {
		signal(usual[i], SIG_DFL);
	}
}

/* The program that a command runs: its first word, but for what only starts
 * another ("env A=b mousepad", "gtk-launch org.xfce.mousepad"). */
const char *qoo_program_of(const char *cmd, size_t *len) {
	static const char *const starters[] = {"env", "exec", "nohup", "setsid",
		"qoo-app", "dbus-run-session", "gtk-launch", "gapplication", "launch",
		"flatpak", "snap", "run", NULL};
	bool after = false; // (their options are not it either)
	for (const char *word = cmd + strspn(cmd, " \t"); *word;
			word += *len, word += strspn(word, " \t")) {
		*len = strcspn(word, " \t");
		bool starter = memchr(word, '=', *len) || (after && word[0] == '-');
		for (int i = 0; starters[i] && !starter; i++) {
			starter = strlen(starters[i]) == *len && !strncmp(word, starters[i], *len);
		}
		if (!starter) {
			return word;
		}
		after = true;
	}
	*len = 0;
	return "";
}

struct qoo_launch *qoo_launch_by_number(struct qoo_server *server, uint32_t number) {
	for (int i = 0; number && i < QOO_SPAWN_TABLE; i++) {
		if (server->spawns[i].number == number) {
			return &server->spawns[i];
		}
	}
	return NULL;
}

pid_t qoo_spawn_app(struct qoo_server *server, struct qoo_cursor *cursor,
		const char *cmd, const char *names) {
	/* (A program with a lent cursor is not the person: what it starts is
	 * kept apart, or if that cannot be done, not started.) */
	bool open;
	struct qoo_door *door = qoo_door_for(server, cursor, &open);
	const char *trouble = qoo_apart_trouble(server, cursor);
	if (!open && (!door || trouble)) {
		wlr_log(WLR_ERROR, "not started for cursor %u: %s", cursor->id,
			trouble ? trouble : "no way to keep it apart");
		return -1;
	}
	/* What it starts may not be a new program at all: many apps, asked to
	 * start a second time, have the one already running open a window, and
	 * that one may be someone else's. So the launch carries a token
	 * (xdg-activation) that such an app hands on, and the window that
	 * comes of it is then known to be this cursor's doing. */
	char token[64] = "";
	uint32_t number = ++server->launches;
	if (cursor && server->activation) {
		struct wlr_xdg_activation_token_v1 *made =
			wlr_xdg_activation_token_v1_create(server->activation);
		if (made) {
			made->data = (void *)(uintptr_t)number;
			snprintf(token, sizeof(token), "%s",
				wlr_xdg_activation_token_v1_get_name(made));
		}
	}
	/* (In a container it is another terminal, see qoo_door_exec.) */
	char *alone = door && qoo_door_boxed(door) ? NULL : qoo_terminal_alone(cmd);
	const char *home = names ? getenv("HOME") : NULL;
	pid_t pid = fork();
	if (pid < 0) {
		free(alone);
		return -1;
	}
	if (pid == 0) {
		setsid();
		/* (What is picked from Apps begins at home, not where qoo was started.) */
		if (home && chdir(home) == 0) {
			setenv("PWD", home, 1);
		}
		if (token[0]) {
			setenv("XDG_ACTIVATION_TOKEN", token, 1);
			setenv("DESKTOP_STARTUP_ID", token, 1);
		} else {
			unsetenv("XDG_ACTIVATION_TOKEN");
			unsetenv("DESKTOP_STARTUP_ID");
		}
		qoo_child_signals();
		if (cursor) {
			char id[16];
			snprintf(id, sizeof(id), "%u", cursor->id);
			setenv("QOO_CURSOR", id, 1);
			char by[32];
			qoo_cursor_mark(cursor, by, sizeof(by));
			setenv("QOO_BY", by, 1);
		} else {
			unsetenv("QOO_CURSOR");
			unsetenv("QOO_BY");
		}
		struct qoo_grant *grant = qoo_lent(cursor);
		unsetenv("QOO_LOAN");
		if (grant && grant->own_cursor) {
			char mark[32];
			qoo_grant_mark(server, grant, mark, sizeof(mark));
			setenv("QOO_LOAN", mark, 1);
		}
		if (door) {
			qoo_door_exec(door, alone ? alone : cmd);
		}
		execl("/bin/sh", "/bin/sh", "-c", alone ? alone : cmd, (char *)NULL);
		_exit(127);
	}
	free(alone);
	/* Remember who launched it, so its window gets that cursor's focus. That is in
	 * place of the oldest one, but for those that are waited for. */
	for (int i = 0; i < QOO_SPAWN_TABLE - 1 &&
			qoo_launched_awaits(server, server->spawns[server->spawn_next].number); i++) {
		server->spawn_next = (server->spawn_next + 1) % QOO_SPAWN_TABLE;
	}
	server->spawns[server->spawn_next].reopen_id[0] = '\0';
	struct qoo_output *place = NULL;
	if (cursor) qoo_cursor_desktop(cursor, &place);
	server->spawns[server->spawn_next].home = place ? place->home : 0;
	server->spawns[server->spawn_next].number = number;
	server->spawns[server->spawn_next].pid = pid;
	server->spawns[server->spawn_next].cursor_id = cursor ? cursor->id : 0;
	server->spawns[server->spawn_next].time = qoo_now_msec();
	server->spawns[server->spawn_next].used = false;
	server->spawns[server->spawn_next].boxed = door && qoo_door_boxed(door);
	server->spawns[server->spawn_next].orphan = false;
	/* (Of what an agent runs, the program and no more: any word would do to
	 * have the next window of an app by that name.) */
	size_t len = strlen(cmd);
	const char *program = cursor && qoo_cursor_program(cursor) ?
		qoo_program_of(cmd, &len) : cmd;
	snprintf(server->spawns[server->spawn_next].what,
		sizeof(server->spawns[0].what), "%s %.*s", names ? names : "", (int)len,
		program);
	server->spawn_next = (server->spawn_next + 1) % QOO_SPAWN_TABLE;
	return pid;
}

/* ---- compositor key bindings ------------------------------------------- */

/* A cursor made to be lent to a program is the program's alone. So is one of somebody who
 * is elsewhere: what is typed here is not for the screen in front of them. */
static bool takes_devices(struct qoo_cursor *cursor) {
	return !qoo_grant_dedicated(cursor->server, cursor) && !cursor->guest && !cursor->own &&
		!cursor->visits;
}

/* Is there another cursor here that a keyboard or a mouse could be sent to? */
static bool has_company(struct qoo_cursor *cursor) {
	struct qoo_cursor *other;
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (other != cursor && takes_devices(other)) {
			return true;
		}
	}
	return false;
}

/* Send this keyboard, or the mouse that was used last, to cursor `n`. With `make` to a new
 * one if there is none: that takes keys nobody presses by accident, for whoever ends up on
 * a cursor they did not ask for wonders where the other one came from. False: there is
 * nothing to send, or nobody to send it to. */
static bool send_device(struct qoo_device *keyboard, uint32_t n, bool mouse, bool make) {
	struct qoo_server *server = keyboard->server;
	struct qoo_cursor *from = keyboard->cursor, *to = qoo_cursor_by_id(server, n);
	struct qoo_device *device = mouse ? from->last_pointer : keyboard;
	if (!device || to == from || (to ? !takes_devices(to) : !make)) {
		return false;
	}
	uint32_t was = from->id;
	bool made = !to;
	to = to ? to : qoo_cursor_create(server, NULL, NULL, false);
	qoo_device_assign(device, to);
	/* Whoever that was is told how to undo it. (Where it came from may have gone, if there
	 * was nothing else to it: then it takes the keys that make one. And a mouse is sent from
	 * a keyboard at the cursor it moves, if that has one.) */
	from = qoo_cursor_by_id(server, was);
	char summary[96], undo[96] = "";
	if (!mouse || (to->last_keyboard && !to->last_keyboard->synthetic)) {
		snprintf(undo, sizeof(undo), "Press %s+%s%u to send it back.",
			qoo_chord_send(server, to, !from), mouse ? "Shift+" : "", was);
	}
	if (made && from) {
		qoo_device_sent(device, from, undo);
		return true;
	}
	const char *name = to->who->name;
	snprintf(summary, sizeof(summary), mouse ? "This mouse now moves %s%s" :
		"This keyboard now types for %s%s", name[strspn(name, "0123456789")] ? "" : "cursor ", name);
	qoo_notify_show(server, to, summary, undo);
	return true;
}

/* The window it is in, if that is its to move about (or to close). */
static struct qoo_toplevel *in_hand(struct qoo_cursor *cursor, enum qoo_level what) {
	return cursor && cursor->focus && qoo_may(cursor, cursor->focus, what) ?
		cursor->focus : NULL;
}

/* On a screen of somebody's own: along the row in their bar, where their own desktop comes
 * before the others, or straight to one. The window they are in comes along, if that is
 * asked for and it is theirs to take there. */
static void own_desktop(struct qoo_cursor *cursor, xkb_keysym_t sym, bool take) {
	struct qoo_output *at = NULL, *home = qoo_home_of(cursor->who), *to = qoo_cursor_desks(cursor);
	int on = qoo_cursor_desktop(cursor, &at), step = sym == XKB_KEY_Left ? -1 : 1, target;
	if (!at || !to) {
		return;
	}
	if (sym == XKB_KEY_0) {
		to = home;
		target = 0;
	} else if (sym >= XKB_KEY_1 && sym <= XKB_KEY_9) {
		target = sym - XKB_KEY_1;
	} else {
		target = on + step;
		if (at->home && target >= 0 && target < at->ndesktops) {
			to = at; // (one that was made there for a full-screen window)
		} else if (at->home && step < 0) {
			to = at == home ? NULL : home;
			target = 0;
		} else {
			target = at->home ? 0 : target;
			while (target >= 0 && target < to->ndesktops && !qoo_desktop_open_to(to, target, cursor)) {
				target += step; // (those that are not for them are not in the bar)
			}
			to = target < 0 ? home : to;
			target = target < 0 ? 0 : target;
		}
	}
	if (!to || target >= to->ndesktops || !qoo_desktop_open_to(to, target, cursor)) {
		return;
	}
	struct qoo_toplevel *window = take ? in_hand(cursor, QOO_MOVE) : NULL;
	if (window && to != at) {
		if (window->fullscreen || window->sticky || window->widget || to->desktop_owner[target] ||
				!qoo_window_carry(cursor, window, to)) {
			return; // (it is meant to come along: going without it would only surprise)
		}
		qoo_toplevel_send_to(window, to, target);
		qoo_desktop_along(cursor, window);
	} else {
		qoo_desktop_go(to, target, cursor, window != NULL);
	}
}

void qoo_own_adjacent(struct qoo_cursor *cursor, int by) {
	own_desktop(cursor, by < 0 ? XKB_KEY_Left : XKB_KEY_Right, false);
}

/* Ask about this cursor's desktop, permissions and focused window just as handle_binding
 * does, even when the list stays up. */
int qoo_shortcuts_all(struct qoo_cursor *cursor, struct qoo_shortcut *out) {
	struct qoo_server *server = cursor->server;
	struct qoo_output *at, *desks = qoo_cursor_desks(cursor);
	int on = qoo_cursor_desktop(cursor, &at);
	struct qoo_output *home = cursor->own ? qoo_home_of(cursor->who) : NULL;
	bool live = qoo_cursor_live(cursor), admin = qoo_cursor_admin(cursor);
	bool lent = qoo_grant_for_cursor(server, cursor->id) != NULL, mac = qoo_mac_words(server, cursor);
	bool overview = live && !qoo_cursor_roams(cursor) && at && !at->visit;
	bool plane = live && qoo_plane_movable(cursor);
	bool keyboard = !cursor->own && cursor->last_keyboard && !cursor->last_keyboard->synthetic;
	bool layouts = cursor->last_keyboard && !cursor->last_keyboard->synthetic &&
		cursor->last_keyboard->layouts.n > 1;
	struct qoo_toplevel *w = in_hand(cursor, QOO_MOVE);
	bool window = live && w && !w->widget;
	bool tile = window && !w->fullscreen && !qoo_toplevel_on_plane(w);
	bool take = w && w->output == at && !w->fullscreen && !w->sticky && !w->widget;
	bool visit = desks && home && home != at && qoo_desktop_open_to(home, 0, cursor);
	bool other = false, bring = false;
	for (int i = 0; desks && i < desks->ndesktops && i < 9; i++) {
		if ((desks != at || i != on) && qoo_desktop_open_to(desks, i, cursor)) {
			other = true;
			if (take && !desks->desktop_owner[i] && qoo_window_carry(cursor, w, desks)) bring = true;
		}
	}
	bool screen = false;
	if (window && !plane && w->output && !w->output->home && !(lent && qoo_cursor_restricted(cursor))) {
		struct qoo_output *next;
		wl_list_for_each(next, &server->outputs, link) {
			if (next != w->output && qoo_output_enabled(next) && !wlr_box_empty(&next->box)) screen = true;
		}
	}
	/* (Every screenshot key runs the same command, if they have chosen one.) */
	bool whole = live && !qoo_lent(cursor) && (cursor->own || !server->screenshot_cmd);
	/* (Those of the machine's keyboard, where there is something for them to change: sound.c.) */
	bool media = live && !cursor->own && qoo_sound_may(cursor);
	struct qoo_sound_device d;
	struct qoo_player players[QOO_PLAYERS];
	const struct {
		bool show;
		const char *action, *keys, *mac; // (mackeys.c)
		bool bare; // a key of its own, without Mod
		const char *elsewhere;
	} rows[] = {
		{live, "Search windows and apps", "Space", "Cmd+Space"},
		{live && qoo_may_open(cursor), "Open a terminal", "Enter", "Ctrl+Cmd+Enter"},
		{live && qoo_switcher_has(cursor, false), "Switch windows", "Tab", "Cmd+Tab"},
		{live && qoo_switcher_has(cursor, true), "Switch windows of this app", "`", "Cmd+`"},
		{overview, "Show all desktops", "W", "Ctrl+Up"},
		{other, "Go to a numbered desktop", "Ctrl+1…9", "Ctrl+1…9"},
		{other || visit, "Switch desktops", "Ctrl+Left / Right", "Ctrl+Left / Right"},
		{bring, "Bring this window with me", "Ctrl+Shift+1…9", "Ctrl+Shift+1…9"},
		{visit, "Go home", "Ctrl+0", "Ctrl+0"},
		{visit && take && qoo_window_carry(cursor, w, home), "Bring this window home", "Ctrl+Shift+0", "Ctrl+Shift+0"},
		{plane, "Move the view", "Shift+Arrow", "Ctrl+Cmd+Shift+Arrow"},
		{plane, "Zoom in or out", "Plus / Minus", "Ctrl+Cmd+Plus / Minus"},
		{plane, "Fit everything or return to 100%", "0", "Ctrl+Cmd+0"},
		{screen, "Move window to another screen", "Shift+Arrow", "Ctrl+Cmd+Shift+Arrow"},
		{window, "Toggle full screen", "Shift+F", "Ctrl+Cmd+F"},
		{tile, "Maximize or restore", "F", "Ctrl+Cmd+Up"},
		{tile, "Snap to half the screen", "Left / Right", "Ctrl+Cmd+Left / Right"},
		{tile && qoo_toplevel_thirds(w), "From a half, snap to a third", "Left / Right",
			"Ctrl+Cmd+Left / Right"},
		{tile, "From a half, snap to a quarter", "Up / Down", "Ctrl+Cmd+Up / Down"},
		{tile, "From a quarter, snap to the top or bottom", "Up / Down", "Ctrl+Cmd+Up / Down"},
		{window, "Minimize window", "M", "Cmd+M"},
		{window, "Toggle always on top", "P", "Ctrl+Cmd+P"},
		{window && w->sticky, "Stop showing on every desktop", "Shift+P", "Ctrl+Cmd+Shift+P"},
		{live && in_hand(cursor, QOO_CLOSE) && !cursor->focus->widget, "Close window", "Q", "Cmd+Q"},
		{live && qoo_handoff_can(cursor), "Use this window on the Mac", "U", "Ctrl+Cmd+U",
			.elsewhere = "Readies “Use on this Mac” in a Mac’s window"},
		{live && keyboard && has_company(cursor), "Move keyboard to another cursor", "1…9", "Ctrl+Option+Cmd+1…9"},
		{live && keyboard && has_company(cursor) && cursor->last_pointer,
			"Move mouse to another cursor", "Shift+1…9", "Ctrl+Option+Cmd+Shift+1…9"},
		{live && layouts, "Next keyboard layout", "Shift+Space", "Ctrl+Cmd+Shift+Space"},
		{live && !qoo_lent(cursor), "Open Settings", ",", "Cmd+,"},
		{live && !qoo_lent(cursor), "Take a screenshot", "Shift+S", "Cmd+Shift+4"},
		{whole, "Take a screenshot of the whole screen", "Shift+Print", "Cmd+Shift+3", true},
		{media && qoo_pulse_device(QOO_SPEAKER, &d), "Louder or softer", "Volume keys", "Volume keys", true},
		{media && qoo_pulse_device(QOO_SPEAKER, &d), "Mute the sound", "Mute key", "Mute key", true},
		{media && qoo_pulse_device(QOO_MICROPHONE, &d), "Mute the microphone", "Microphone key",
			"Microphone key", true},
		{media && qoo_media_players(players) > 0, "Play, pause or skip", "Play / Next / Previous",
			"Play / Next / Previous", true},
		{media && qoo_power_lights(server), "Make the screen brighter or darker", "Brightness keys",
			"Brightness keys", true},
		{live && (!lent || (cursor->own && admin)) && qoo_lock_available(server), "Lock screen", "L", "Ctrl+Cmd+Q"},
		{live && !lent && admin, "Quit qoo", "Shift+E", "Cmd+Shift+Q"},
	};
	_Static_assert(QOO_SHORTCUTS <= LAUNCHER_MAX_RESULTS, "launcher results too small");
	_Static_assert(sizeof(rows) / sizeof(rows[0]) <= QOO_SHORTCUTS, "shortcut list too small");
	int n = 0;
	for (size_t i = 0; i < sizeof(rows) / sizeof(rows[0]); i++) {
		out[n].now = rows[i].show;
		out[n].action = rows[i].action;
		out[n].elsewhere = rows[i].elsewhere;
		if (mac || rows[i].bare) {
			snprintf(out[n++].keys, sizeof(out[0].keys), "%s", mac ? rows[i].mac : rows[i].keys);
		} else {
			snprintf(out[n++].keys, sizeof(out[0].keys), "%s+%s",
				server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super", rows[i].keys);
		}
	}
	return n;
}

/* The reference in Apps: those that do something where they are. */
int qoo_shortcuts(struct qoo_cursor *cursor, struct qoo_shortcut *out) {
	int all = qoo_shortcuts_all(cursor, out), n = 0;
	for (int i = 0; i < all; i++) {
		if (out[i].now) {
			out[n++] = out[i];
		}
	}
	return n;
}

/* A picture of what they see: of the part of it that they choose, or at once of the
 * whole screen. (A program gets its pictures with "shot".) A command that somebody set
 * for this takes that of the monitors: it is not for a screen of one's own. */
void qoo_screenshot(struct qoo_cursor *cursor, bool whole) {
	if (!cursor || qoo_lent(cursor)) {
		return;
	}
	const char *command = cursor->server->screenshot_cmd;
	if (command && !cursor->own) {
		qoo_spawn(cursor->server, cursor, command);
	} else if (whole) {
		qoo_pick_whole(cursor, NULL);
	} else {
		qoo_pick_start(cursor, QOO_PICK_PICTURE, NULL);
	}
}

static bool handle_binding(struct qoo_device *device, uint32_t keycode) {
	struct qoo_server *server = device->server;
	struct qoo_cursor *cursor = device->cursor;
	struct wlr_keyboard *kb = device->keyboard;
	xkb_keycode_t xkb_code = keycode + 8;

	/* A cursor lent to a program gets no say over qoo itself: it cannot
	 * switch consoles, quit or lock. (Nor does somebody who is not here, except
	 * that whoever has the say may lock it.) */
	bool lent = cursor && qoo_grant_for_cursor(server, cursor->id);
	/* (Somebody's own desktop on a monitor: there it is for the one inside to do.) */
	struct qoo_cursor *here = cursor;
	cursor = qoo_visit_typing(cursor);
	if (qoo_layout_chord(device, keycode)) {
		return true; // (layouts.c)
	}

	/* VT switching must work no matter what. */
	const xkb_keysym_t *syms;
	int nsyms = xkb_state_key_get_syms(kb->xkb_state, xkb_code, &syms);
	for (int i = 0; i < nsyms; i++) {
		if (syms[i] >= XKB_KEY_XF86Switch_VT_1 &&
				syms[i] <= XKB_KEY_XF86Switch_VT_12) {
			if (server->session && !lent) {
				wlr_session_change_vt(server->session,
					syms[i] - XKB_KEY_XF86Switch_VT_1 + 1);
			}
			return true;
		}
	}

	/* While they go from window to window their keys are for that. */
	struct qoo_cursor *switching = qoo_switcher_of(device);
	if (switching || (cursor && cursor->switcher)) {
		qoo_switcher_key(switching ? switching : cursor, kb, keycode);
		return true;
	}

	if (nsyms > 0 && syms[0] == XKB_KEY_Escape && cursor && cursor->pointer_cseat &&
			cursor->pointer_cseat->seat->drag) {
		qoo_cursor_leave_cseat(cursor);
		return true;
	}
	if (here && here->pick) {
		qoo_pick_key(here, nsyms > 0 ? syms[0] : XKB_KEY_NoSymbol);
		return true; // (every key is for that, until it is over)
	}
	uint32_t mods = wlr_keyboard_get_modifiers(kb);
	uint32_t relevant = mods &
		(WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO | WLR_MODIFIER_CTRL);
	if (relevant == 0 && nsyms > 0 && syms[0] == XKB_KEY_Print) {
		qoo_screenshot(here, mods & WLR_MODIFIER_SHIFT);
		return true;
	}
	/* (The key with the windows on it, over the number row of a Mac.) */
	if (relevant == 0 && nsyms > 0 && syms[0] == XKB_KEY_XF86LaunchA && cursor &&
			!qoo_cursor_roams(cursor)) {
		qoo_overview_toggle(cursor);
		return true;
	}
	/* All three, and a digit: a cursor of its own for this keyboard, or with Shift for the
	 * mouse. (Alt and Super together: it is the same whichever of them is Mod.) */
	if (relevant == (WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO | WLR_MODIFIER_CTRL) && here &&
			!here->own && !device->synthetic && !lent) {
		int digit = qoo_key_digit(kb, keycode);
		if (digit > 0) {
			send_device(device, (uint32_t)digit, mods & WLR_MODIFIER_SHIFT, true);
			return true;
		}
	}
	xkb_keysym_t sym = qoo_key_sym(kb, keycode);
	int digit = qoo_key_digit(kb, keycode);
	uint32_t held = relevant; // (what a switcher waits for)
	if (qoo_mac_keyboard(device) && cursor) {
		if (!qoo_mac_chord(cursor, keycode, &mods, &sym, &digit)) {
			return false;
		}
		relevant = mods & (WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO | WLR_MODIFIER_CTRL);
	}
	/* From window to window. (With Alt as well where that is not Mod: that is where most
	 * people have it. The key over Tab stays in one app.) */
	bool tab = sym == XKB_KEY_Tab, tick = sym == XKB_KEY_grave || keycode == KEY_GRAVE;
	if (cursor && ((relevant == server->mod && (tab || tick)) ||
			(relevant == WLR_MODIFIER_ALT && tab))) {
		if (qoo_cursor_live(cursor) && !qoo_overview_at(cursor)) {
			qoo_switcher_open(cursor, device, held, mods & WLR_MODIFIER_SHIFT, !tab, keycode);
		}
		return true;
	}
	/* Mod+Ctrl is for desktops. */
	bool desktop_keys = server->mod != WLR_MODIFIER_CTRL &&
		relevant == (server->mod | WLR_MODIFIER_CTRL);
	if (relevant != server->mod && !desktop_keys) {
		return false;
	}
	bool shift = mods & WLR_MODIFIER_SHIFT;
	/* The window these keys are about: the one it is in, if that is its to move
	 * about, and not only to type in. */
	struct qoo_toplevel *window = in_hand(cursor, QOO_MOVE);
	bool plane = window && qoo_toplevel_on_plane(window);

	if (sym == XKB_KEY_NoSymbol) {
		return false;
	} else if (digit >= 0 && (desktop_keys || (sym != XKB_KEY_minus && sym != XKB_KEY_plus))) {
		sym = XKB_KEY_0 + digit;
	}

	if (desktop_keys) {
		/* Left/Right: the desktop before or after; a digit: that one. With
		 * Shift, the window this cursor is in comes along. All on the screen
		 * the cursor is at, and no other. */
		struct qoo_output *output = qoo_cursor_output(cursor);
		int target;
		if (cursor && cursor->own && (sym == XKB_KEY_Left || sym == XKB_KEY_Right ||
				(sym >= XKB_KEY_0 && sym <= XKB_KEY_9))) {
			own_desktop(cursor, sym, shift);
			return true;
		}
		if (sym == XKB_KEY_Left || sym == XKB_KEY_Right) {
			target = (!output ? 0 : qoo_cursor_roams(cursor) ?
				qoo_cursor_desktop(cursor, NULL) : output->desktop) +
				(sym == XKB_KEY_Right ? 1 : -1);
		} else if (sym >= XKB_KEY_1 && sym <= XKB_KEY_9) {
			target = sym - XKB_KEY_1;
		} else if (sym == XKB_KEY_Up || sym == XKB_KEY_Down) {
			/* Up: all the desktops of this screen. Down: back again. */
			if (output && !(cursor && qoo_cursor_roams(cursor))) {
				if (sym == XKB_KEY_Up) {
					qoo_overview_toggle(cursor);
				} else {
					qoo_overview_close(output);
				}
			}
			return true;
		} else {
			return false;
		}
		if (output) {
			qoo_desktop_go(output, target, cursor, shift && in_hand(cursor, QOO_MOVE));
		}
		return true;
	}
	if (cursor && !qoo_cursor_live(cursor)) {
		return true; // not on the desktop that is showing: its keys do nothing
	}

	if (sym >= XKB_KEY_1 && sym <= XKB_KEY_9) {
		/* With Shift the mouse. (What somebody has in their hands who is not here stays
		 * theirs, and a control-socket keyboard belongs to its cursor.) With nobody to
		 * send it to it is the app's. */
		return here && !here->own && !device->synthetic &&
			send_device(device, sym - XKB_KEY_0, shift, false);
	}
	if (shift) {
		if (sym == XKB_KEY_e) {
			if (!lent) {
				qoo_menu_quit(cursor); // (asks first, if anything is open)
			}
			return true;
		}
		if (sym == XKB_KEY_s || sym == XKB_KEY_Print) {
			qoo_screenshot(here, sym == XKB_KEY_Print);
			return true;
		}
		if (sym == XKB_KEY_f) {
			if (window) {
				qoo_toplevel_set_fullscreen(window, !window->fullscreen, lent);
			}
			return true;
		}
		if ((sym == XKB_KEY_plus || sym == XKB_KEY_equal) &&
				qoo_plane_movable(cursor)) {
			qoo_plane_step(cursor, 1, true);
			return true;
		}
		if (sym == XKB_KEY_p) {
			if (window && window->sticky) {
				qoo_toplevel_set_sticky(window, false);
			}
			return true;
		}
		/* Look further that way on an infinite desktop; on another, send the
		 * window to the next screen there. */
		if ((sym == XKB_KEY_Left || sym == XKB_KEY_Right || sym == XKB_KEY_Up ||
				sym == XKB_KEY_Down) && qoo_plane_nudge(cursor,
				(sym == XKB_KEY_Right) - (sym == XKB_KEY_Left),
				(sym == XKB_KEY_Down) - (sym == XKB_KEY_Up))) {
			return true;
		}
		enum wlr_direction direction =
			sym == XKB_KEY_Left ? WLR_DIRECTION_LEFT :
			sym == XKB_KEY_Right ? WLR_DIRECTION_RIGHT :
			sym == XKB_KEY_Up ? WLR_DIRECTION_UP :
			sym == XKB_KEY_Down ? WLR_DIRECTION_DOWN : 0;
		if (direction) {
			if (window && !(lent && qoo_cursor_restricted(cursor))) {
				qoo_toplevel_send_direction(window, direction);
			}
			return true;
		}
		return false;
	}
	if (qoo_plane_movable(cursor)) {
		/* An infinite desktop: closer by, further away, all of it. */
		switch (sym) {
		case XKB_KEY_equal:
		case XKB_KEY_plus:
		case XKB_KEY_KP_Add:
			qoo_plane_step(cursor, 1, true);
			return true;
		case XKB_KEY_minus:
		case XKB_KEY_KP_Subtract:
			qoo_plane_step(cursor, -1, true);
			return true;
		case XKB_KEY_0:
		case XKB_KEY_KP_0:
		case XKB_KEY_KP_Insert:
			qoo_plane_toggle(cursor, true);
			return true;
		default:
			break;
		}
	}
	switch (sym) {
	case XKB_KEY_Return:
		if (qoo_may_open(cursor)) {
			qoo_reopen_terminal(cursor);
		}
		return true;
	case XKB_KEY_comma:
		qoo_settings_open(cursor, NULL);
		return true;
	case XKB_KEY_u:
		return here == cursor && qoo_handoff_arm(cursor, device); // (else it is the app's)
	case XKB_KEY_w:
		if (!qoo_cursor_roams(cursor)) {
			qoo_overview_toggle(cursor);
		}
		return true;
	case XKB_KEY_q:
		window = in_hand(cursor, QOO_CLOSE);
		if (window && !window->widget) { // (that is taken away by its menu)
			qoo_toplevel_close(window, cursor);
		}
		return true;
	case XKB_KEY_l:
		if (!lent || (cursor->own && qoo_cursor_admin(cursor))) {
			qoo_lock(server);
		}
		return true;
	case XKB_KEY_space:
	case XKB_KEY_d:
		qoo_launcher_toggle(cursor);
		return true;
	case XKB_KEY_p:
		if (window) {
			qoo_toplevel_set_on_top(window, !window->on_top);
		}
		return true;
	case XKB_KEY_f:
	case XKB_KEY_Up:
		/* (No screen to fill or to halve on an infinite desktop.) */
		if (window && plane) {
			qoo_toplevel_set_tile(window, QOO_TILE_NONE);
		} else if (window) {
			/* From a half, Up takes the top quarter. */
			enum qoo_tile step = sym == XKB_KEY_Up ?
				qoo_toplevel_step(window, 0, -1) : window->tile;
			if (step != window->tile) {
				qoo_toplevel_set_tile(window, step);
			} else {
				qoo_toplevel_toggle_maximize(window);
			}
		}
		return true;
	case XKB_KEY_Left:
	case XKB_KEY_Right:
		if (window && plane) {
			qoo_toplevel_set_tile(window, QOO_TILE_NONE);
		} else if (window) {
			enum qoo_tile side = sym == XKB_KEY_Left ? QOO_TILE_LEFT : QOO_TILE_RIGHT;
			enum qoo_tile step = qoo_toplevel_step(window,
				sym == XKB_KEY_Left ? -1 : 1, 0);
			qoo_toplevel_set_tile(window,
				step != window->tile ? step :
				window->tile == side ? QOO_TILE_NONE : side);
		}
		return true;
	case XKB_KEY_Down:
	case XKB_KEY_m:
		if (!window) {
			return true;
		}
		if (sym == XKB_KEY_Down &&
				qoo_toplevel_step(window, 0, 1) != window->tile) {
			qoo_toplevel_set_tile(window,
				qoo_toplevel_step(window, 0, 1));
		} else if (sym == XKB_KEY_Down && window->tile != QOO_TILE_NONE) {
			qoo_toplevel_set_tile(window, QOO_TILE_NONE);
		} else {
			qoo_toplevel_set_minimized(window, true);
		}
		return true;
	default:
		return false;
	}
}

/* ---- keyboards --------------------------------------------------------- */

/* Is this key one that has an app do something, rather than text for it? */
static bool key_acts(struct wlr_keyboard *kb, uint32_t keycode) {
	if (wlr_keyboard_get_modifiers(kb) &
			(WLR_MODIFIER_CTRL | WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO)) {
		return true;
	}
	xkb_keysym_t sym = xkb_state_key_get_one_sym(kb->xkb_state, keycode + 8);
	return sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter ||
		(sym >= XKB_KEY_F1 && sym <= XKB_KEY_F35);
}

static bool copy_key(struct wlr_keyboard *kb, const struct qoo_app_key *key) {
	xkb_keysym_t sym = qoo_key_sym(kb, key->code);
	uint32_t mods = key->mods;
	return sym == XKB_KEY_XF86Copy || sym == XKB_KEY_XF86Cut ||
		((mods & WLR_MODIFIER_CTRL) &&
		 (sym == XKB_KEY_c || sym == XKB_KEY_x || sym == XKB_KEY_Insert)) ||
		((mods & WLR_MODIFIER_SHIFT) && sym == XKB_KEY_Delete);
}

static void key_to_app(struct qoo_device *device, struct qoo_cursor *cursor,
		struct wlr_keyboard_key_event *event);

/* Was the press of this key kept from the app? Then so is its release. */
static bool take_out(uint32_t *keys, int *nkeys, uint32_t keycode) {
	for (int i = 0; i < *nkeys; i++) {
		if (keys[i] == keycode) {
			keys[i] = keys[--*nkeys];
			return true;
		}
	}
	return false;
}

/* Only activity at the machine counts. The headless sleep test can stand
 * in for hardware with its main-screen viewer, never a guest or Own. */
static bool wakes_screen(struct qoo_device *device) {
	if (device->synthetic || device->guest) {
		return false;
	}
	if (device->virtual_device) {
		if (device->server->test_sleep_ms <= 0 || !getenv("QOO_TEST_LOCAL_INPUT")) {
			return false;
		}
	} else if (!wlr_input_device_is_libinput(device->wlr_device)) {
		return false;
	}
	return qoo_sleep_input(device->server);
}

static void swallow(struct qoo_device *device, uint32_t code) {
	if (device->nswallowed < QOO_MAX_SWALLOWED_KEYS) {
		device->swallowed[device->nswallowed++] = code;
	}
}

static bool unswallow(struct qoo_device *device, uint32_t keycode) {
	return take_out(device->swallowed, &device->nswallowed, keycode);
}

/* Is it down without the app knowing: qoo's own, or one that it was told of as another? */
bool qoo_key_kept(struct qoo_cursor *cursor, uint32_t keycode) {
	const struct qoo_device *device = cursor->last_keyboard;
	for (int i = 0; i < device->nswallowed; i++) {
		if (device->swallowed[i] == keycode) {
			return true;
		}
	}
	for (int i = 0; i < device->nsent; i++) {
		if (device->sent[i].code == keycode) {
			return true;
		}
	}
	return qoo_mac_command(device, keycode) && !qoo_mac_as_it_is(cursor);
}

/* ---- a Mac's shortcuts, for the app that somebody is in (mackeys.c) ------- */

#define HELD (WLR_MODIFIER_SHIFT | WLR_MODIFIER_CTRL | WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO)

static void sent_forget(struct qoo_device *device, int i) {
	memmove(device->sent + i, device->sent + i + 1,
		(size_t)(--device->nsent - i) * sizeof(device->sent[0]));
}

static int sent_of(const struct qoo_device *device, uint32_t keycode) {
	int i = 0;
	while (i < device->nsent && device->sent[i].code != keycode) {
		i++;
	}
	return i < device->nsent ? i : -1;
}

/* What an app is to be told of for this key. False: nothing. */
static bool key_for_app(struct qoo_device *device, struct qoo_cursor *cursor,
		const struct wlr_keyboard_key_event *event, struct qoo_app_key *key) {
	struct wlr_keyboard *kb = device->keyboard;
	int at = sent_of(device, event->keycode);
	if (qoo_mac_command(device, event->keycode) && !qoo_mac_as_it_is(cursor)) {
		return false; // (it has no such key: it hears of Ctrl, when that is held)
	} else if (event->state == WL_KEYBOARD_KEY_STATE_RELEASED) {
		if (at < 0) {
			return true;
		}
		struct qoo_sent sent = device->sent[at];
		sent_forget(device, at);
		key->code = sent.as;
		return sent.focus_gen == cursor->focus_gen; // (or it has left that app, and all its keys)
	} else if (!qoo_mac_keyboard(device)) {
		return true;
	}
	uint32_t held = key->mods & HELD;
	struct qoo_app_key as = qoo_mac_key(cursor, kb, event->keycode);
	if (device->guest && !cursor->own && (held & WLR_MODIFIER_LOGO)) {
		/* What is qoo's is nothing for a guest, and no Ctrl+Q for the app either. */
		uint32_t mods = held;
		xkb_keysym_t sym = qoo_key_sym(kb, event->keycode);
		int digit = qoo_key_digit(kb, event->keycode);
		as.drop = as.drop || qoo_mac_chord(cursor, event->keycode, &mods, &sym, &digit);
	}
	if (as.drop) {
		swallow(device, event->keycode);
		return false;
	}
	/* It is remembered as long as it is down. (Also one that stays as it is, with Command: it
	 * comes up in the app when that does. No Mac's browser says when it does itself.) */
	if (!as.modifier && (as.code != event->keycode || as.mods != held ||
			(held & WLR_MODIFIER_LOGO))) {
		if (at >= 0 || device->nsent == QOO_MAX_SENT_KEYS) {
			sent_forget(device, at >= 0 ? at : 0);
		}
		device->sent[device->nsent++] = (struct qoo_sent){event->keycode, as.code, held, as.mods,
			cursor->focus_gen};
	}
	key->code = as.code;
	key->mods = (key->mods & ~(uint32_t)HELD) | as.mods;
	return true;
}

/* Something else is held now. A key that was another in the app by what was held comes up
 * there; its own coming up is for nobody. */
static void held_changed(struct qoo_device *device, struct qoo_cursor *cursor) {
	struct wlr_keyboard *kb = device->keyboard;
	uint32_t held = wlr_keyboard_get_modifiers(kb) & HELD;
	for (int i = 0; i < device->nsent; i++) {
		struct qoo_sent *sent = &device->sent[i];
		uint32_t by = sent->held & (WLR_MODIFIER_LOGO | WLR_MODIFIER_ALT);
		if (sent->held == held) {
			continue;
		} else if (cursor && sent->focus_gen == cursor->focus_gen && (held & by) == by) {
			struct qoo_app_key as = qoo_mac_key(cursor, kb, sent->code);
			if (!as.drop && as.code == sent->as) { // (Shift, say: it goes on, with that)
				sent->held = held;
				sent->mods = as.mods;
				continue;
			}
		}
		struct wlr_keyboard_key_event up = {.time_msec = qoo_now_msec(), .keycode = sent->code,
			.state = WL_KEYBOARD_KEY_STATE_RELEASED};
		if (cursor) {
			key_to_app(device, cursor, &up); // (which forgets it)
		} else {
			sent_forget(device, i);
		}
		swallow(device, up.keycode);
		i = -1; // (that may have changed more than this one)
	}
}

static void key_came(struct qoo_device *device, struct wlr_keyboard_key_event *event) {
	struct qoo_server *server = device->server;
	struct wlr_keyboard *kb = device->keyboard;
	if (!kb->keymap || !kb->xkb_state) {
		return;
	}
	if (device->guest && device->cursor && device->cursor->own) {
		if (event->state == WL_KEYBOARD_KEY_STATE_PRESSED && !server->locked &&
				!qoo_guest_heard(device->cursor)) {
			return; // (paused)
		}
	} else if (device->guest) {
		/* A guest's keys are for the app they have clicked in: qoo does not
		 * look at them, and its lock screen does not hear of them. */
		bool press = event->state == WL_KEYBOARD_KEY_STATE_PRESSED;
		bool was_down = take_out(device->held, &device->nheld, event->keycode);
		if (press ? device->nheld == WLR_KEYBOARD_KEYS_CAP : !was_down) {
			return; // (more than anybody has fingers for; or let go of, unpressed)
		}
		if (press) {
			device->held[device->nheld++] = event->keycode;
		}
		bool kept = unswallow(device, event->keycode) && !press;
		if (!kept && device->cursor && qoo_guest_heard(device->cursor)) {
			device->cursor->key_seq = ++server->seq;
			device->cursor->last_keyboard = device;
			qoo_audience_input(device->cursor);
			key_to_app(device, device->cursor, event);
		}
		return;
	}
	/* The lock still takes the first character of the password. A key
	 * already down before sleep must still be released in its client. */
	if (wakes_screen(device) && !server->locked &&
			event->state == WL_KEYBOARD_KEY_STATE_PRESSED) {
		event->update_state = false;
		swallow(device, event->keycode);
		return;
	}
	if (!device->cursor && !device->shut) {
		qoo_device_assign(device, pick_cursor_for_keyboard(device));
	}
	struct qoo_cursor *cursor = device->cursor;
	if (!cursor) {
		return;
	}
	cursor->key_seq = ++server->seq;
	qoo_active(cursor);
	cursor->last_keyboard = device;
	qoo_layout_typed(device);
	if (event->state == WL_KEYBOARD_KEY_STATE_PRESSED) {
		qoo_cursor_arrive(cursor); // (a qooer that stayed behind comes over)
		qoo_audience_input(cursor);
	}
	bool pressed = event->state == WL_KEYBOARD_KEY_STATE_PRESSED;
	if (qoo_trying_key(device, keys_of(device), event->keycode, pressed)) {
		/* (They only want to see it arrive: trying.c. It is a key all the same, and no window
		 * goes on waiting for a Return after it: handoff.c.) */
		qoo_handoff_disturb(cursor);
		swallow(device, event->keycode);
		return;
	} else if (qoo_handoff_key(cursor, device, event->keycode, pressed)) {
		if (pressed) {
			swallow(device, event->keycode);
		} else {
			unswallow(device, event->keycode);
		}
		return;
	}

	if (event->state == WL_KEYBOARD_KEY_STATE_RELEASED) {
		qoo_switcher_key_up(device, event->keycode);
		/* Consume the release of any key kept by qoo. */
		if (unswallow(device, event->keycode)) {
			return;
		}
	} else if (qoo_media_key(device, event->keycode)) {
		swallow(device, event->keycode); // (louder, softer, brighter, play: sound.c)
		return;
	} else if (server->locked) {
		/* Every keyboard types the password and nothing else: no bindings,
		 * no switching to another virtual terminal. (But for the layout: it may
		 * have none of the letters in that password.) */
		swallow(device, event->keycode);
		if (!qoo_layout_chord(device, event->keycode)) {
			qoo_lock_key(cursor, kb, event);
		}
		return;
	} else {
		/* (First, for what it does may be to have them type in another window: that is
		 * told which keys are down there, and would never hear that this one comes up.) */
		swallow(device, event->keycode);
		if (handle_binding(device, event->keycode)) {
			return;
		}
		unswallow(device, event->keycode);
	}

	/* The binding may have moved this keyboard to another cursor. */
	if (!device->cursor) {
		return;
	}
	cursor = keys_of(device); // (nor may it be the same place any more)
	if (cursor->launcher) {
		qoo_launcher_key(cursor, kb, event);
		return;
	}
	if (event->state == WL_KEYBOARD_KEY_STATE_PRESSED && qoo_overview_at(cursor)) {
		/* All desktops are in view: the keys are for finding a way about. */
		swallow(device, event->keycode);
		const xkb_keysym_t *syms;
		int nsyms = xkb_state_key_get_syms(kb->xkb_state, event->keycode + 8, &syms);
		if (nsyms > 0) {
			qoo_overview_key(cursor, syms[0],
				wlr_keyboard_get_modifiers(kb) & WLR_MODIFIER_SHIFT);
		}
		return;
	}
	key_to_app(device, cursor, event);
}

static void keyboard_handle_key(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, key);
	struct qoo_server *server = device->server;
	server->acting = device;
	key_came(device, data);
	server->acting = NULL;
}

static void key_to_app(struct qoo_device *device, struct qoo_cursor *cursor,
		struct wlr_keyboard_key_event *event) {
	struct wlr_keyboard *kb = device->keyboard;
	struct qoo_cseat *cs = qoo_cursor_typing_target(cursor, NULL);
	struct qoo_app_key key = {event->keycode, wlr_keyboard_get_modifiers(kb)};
	int sent = device->nsent;
	if (!key_for_app(device, cursor, event, &key) || !cs || qoo_widget_key(cursor, kb, event, &key)) {
		return;
	}
	bool as_another = sent || device->nsent;
	qoo_drag_busy(cs);
	if (event->state == WL_KEYBOARD_KEY_STATE_PRESSED) {
		if (qoo_cursor_unheard(cursor)) {
			cursor->unheard++;
			if (sent_of(device, event->keycode) >= 0) {
				sent_forget(device, sent_of(device, event->keycode));
			}
			swallow(device, event->keycode);
			return;
		}
		/* (Text is the lesser sign: it does not hide what somebody else has
		 * just done there.) */
		struct qoo_cursor *actor = qoo_cseat_actor(cs);
		if (!actor || actor == cursor || key_acts(kb, event->keycode)) {
			qoo_cseat_acted(cs, cursor);
		}
		if (cursor->focus && cursor->focus->cseat == cs && !cursor->layer_focus) {
			qoo_exit_input(cursor->focus, cursor);
			qoo_typing_key(cursor);
		}
		qoo_cseat_by(cs, cursor);
	}
	if (cs->keyboard_owner != cursor) {
		/* Another cursor typed in this app last; take the app's keyboard. */
		qoo_cseat_sync_keyboard(cs,
			event->state == WL_KEYBOARD_KEY_STATE_PRESSED ? (int)event->keycode : -1);
	}
	if (event->state == WL_KEYBOARD_KEY_STATE_PRESSED && cs->door) {
		/* What a person has copied is not shown to an agent's program for
		 * having been clicked on, but when they paste it there. */
		xkb_keysym_t sym = qoo_key_sym(kb, key.code);
		uint32_t mods = key.mods;
		if ((sym == XKB_KEY_v && (mods & WLR_MODIFIER_CTRL)) || (sym == XKB_KEY_Insert &&
				(mods & WLR_MODIFIER_SHIFT)) || sym == XKB_KEY_XF86Paste) {
			qoo_clip_paste(cs, cursor);
		}
	}
	qoo_drag_keys(cs);
	qoo_cseat_set_keyboard(cs, cursor, kb);
	uint32_t before = wl_display_get_serial(cs->server->display);
	if (as_another ? event->state == WL_KEYBOARD_KEY_STATE_PRESSED :
			cs->command_as != qoo_command_as(cursor)) { // (or another keyboard has Command)
		qoo_cseat_tell_mods(cs, cursor);
	}
	if (cs->command_as == key.code) {
		qoo_cseat_command(cs, 0); // (their own Ctrl now)
	}
	wlr_seat_keyboard_notify_key(cs->seat, event->time_msec, key.code, event->state);
	if (as_another && event->state == WL_KEYBOARD_KEY_STATE_RELEASED) {
		qoo_cseat_tell_mods(cs, cursor);
	}
	qoo_cseat_told(cs, cursor, before, event->state == WL_KEYBOARD_KEY_STATE_RELEASED ?
		QOO_COPY_RELEASE : copy_key(kb, &key) ? QOO_COPY_POSSIBLE : QOO_COPY_OTHER);
}

static void keyboard_handle_modifiers(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, modifiers);
	if (qoo_layout_follow(device)) {
		return; // (it is at another layout now, and that has been said)
	}
	qoo_switcher_held(device, wlr_keyboard_get_modifiers(device->keyboard));
	struct qoo_cursor *cursor = qoo_visit_typing(device->cursor);
	held_changed(device, cursor);
	if (!cursor || cursor->last_keyboard != device) {
		return;
	}
	struct qoo_cseat *cs = qoo_cursor_typing_target(cursor, NULL);
	if (!cs || qoo_cursor_unheard(cursor)) {
		return;
	} else if (cs->keyboard_owner != cursor) {
		if (qoo_command_as(cursor)) { // (it takes the app's keyboard, as Ctrl and any key does)
			qoo_cseat_sync_keyboard(cs, -1);
		}
		return;
	}
	qoo_drag_keys(cs);
	qoo_cseat_set_keyboard(cs, cursor, device->keyboard);
	uint32_t before = wl_display_get_serial(cs->server->display), was = cs->command_as;
	qoo_cseat_tell_mods(cs, cursor);
	if (cs->command_as != was) {
		qoo_cseat_told(cs, cursor, before, was ? QOO_COPY_RELEASE : QOO_COPY_OTHER);
	}
}

/* ---- pointers ---------------------------------------------------------- */

/* Called on the device event path, before any click actions. Both the
 * first and subsequent events use the same per-device list of releases. */
bool qoo_pointer_activity(struct wlr_pointer *pointer,
		const struct wlr_pointer_button_event *button) {
	struct qoo_device *device = pointer ? pointer->base.data : NULL;
	if (!device) {
		return false;
	}
	bool woke = wakes_screen(device);
	if (button) {
		if (button->state == WL_POINTER_BUTTON_STATE_RELEASED) {
			return unswallow(device, button->button);
		}
		qoo_trying_mouse(device, button->button);
		if (woke) {
			swallow(device, button->button);
		}
	}
	return woke;
}

/*
 * First event from a pointer nobody has used yet: give it a cursor, then
 * deliver this event by hand (the cursor only starts listening afterwards).
 */
static struct qoo_cursor *pointer_wake(struct qoo_device *device) {
	qoo_device_assign(device, pick_cursor_for_pointer(device));
	struct qoo_cursor *cursor = device->cursor;
	cursor->pointer_seq = ++device->server->seq;
	cursor->last_pointer = device;
	device->server->acting = device; // (until all of it is done)
	qoo_hw_by_hand(cursor, device);
	return cursor;
}

static void pointer_handle_wake_motion(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, wake_motion);
	struct wlr_pointer_motion_event *event = data;
	struct qoo_cursor *cursor = pointer_wake(device);
	qoo_pointer_activity(event->pointer, NULL);
	qoo_trying_mouse(device, 0);
	wlr_cursor_move(cursor->wlr_cursor, device->wlr_device, event->delta_x,
		event->delta_y);
	qoo_cursor_update_pointer(cursor, event->time_msec);
	qoo_launcher_went(cursor, hypot(event->delta_x, event->delta_y));
	cursor->server->acting = NULL;
}

static void pointer_handle_wake_motion_absolute(struct wl_listener *listener,
		void *data) {
	struct qoo_device *device =
		wl_container_of(listener, device, wake_motion_absolute);
	struct wlr_pointer_motion_absolute_event *event = data;
	qoo_device_absolute(device);
	struct qoo_cursor *cursor = pointer_wake(device);
	qoo_pointer_activity(event->pointer, NULL);
	qoo_trying_mouse(device, 0);
	wlr_cursor_warp_absolute(cursor->wlr_cursor, device->wlr_device, event->x,
		event->y);
	qoo_cursor_update_pointer(cursor, event->time_msec);
	qoo_launcher_went(cursor, QOO_LAUNCHER_AIMED);
	cursor->server->acting = NULL;
}

static void pointer_handle_wake_button(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, wake_button);
	struct wlr_pointer_button_event *event = data;
	struct qoo_server *server = device->server;
	struct qoo_cursor *cursor = pointer_wake(device);
	if (!qoo_pointer_activity(event->pointer, event) &&
			!qoo_handoff_button(cursor, device, event->button,
				event->state == WL_POINTER_BUTTON_STATE_PRESSED)) {
		qoo_cursor_button(cursor, event->time_msec, event->button, event->state);
	}
	server->acting = NULL;
}

/* Scrolling before the first motion counts without assigning a cursor. */
static void pointer_handle_wake_axis(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, wake_axis);
	wakes_screen(device);
}

/* ---- device lifecycle -------------------------------------------------- */

/* A pointer that has no cursor gets one with its next event. */
void qoo_device_waits(struct qoo_device *device) {
	struct wlr_pointer *pointer = wlr_pointer_from_input_device(device->wlr_device);
	device->wake_motion.notify = pointer_handle_wake_motion;
	wl_signal_add(&pointer->events.motion, &device->wake_motion);
	device->wake_motion_absolute.notify = pointer_handle_wake_motion_absolute;
	wl_signal_add(&pointer->events.motion_absolute,
		&device->wake_motion_absolute);
	device->wake_button.notify = pointer_handle_wake_button;
	wl_signal_add(&pointer->events.button, &device->wake_button);
	device->wake_axis.notify = pointer_handle_wake_axis;
	wl_signal_add(&pointer->events.axis, &device->wake_axis);
	device->waking = true;
}

static void device_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_device *device = wl_container_of(listener, device, destroy);
	struct qoo_cursor *cursor = device->cursor;

	qoo_handoff_device(device, true);
	if (device->server->acting == device) {
		device->server->acting = NULL;
	}
	if (device->watching && device->output) {
		qoo_sleep_hold(device->output->data, false);
	}
	wl_list_remove(&device->destroy.link);
	wl_list_remove(&device->link);
	bool waits = qoo_device_went(device);
	if (device->kind == QOO_DEVICE_KEYBOARD) {
		wl_list_remove(&device->key.link);
		wl_list_remove(&device->modifiers.link);
	} else {
		pointer_remove_wake(device);
	}

	if (cursor) {
		if (cursor->last_pointer == device) {
			cursor->last_pointer = NULL;
			cursor->by_hand = 0;
			/* (A viewer that leaves, or a mouse that is unplugged, with a
			 * button down: nobody is left to let go of it.) */
			if (device->guest) {
				qoo_cursor_drop_buttons(cursor); // (nor is it to be a click)
			}
			qoo_cursor_release_buttons(cursor);
			if (cursor->swipe.on) {
				qoo_swipe_end(cursor, true);
			}
		}
		if (cursor->last_keyboard == device) {
			keys_leave(device, cursor);
		}
		keys_follow(device, NULL);
		if (!cursor->persistent && !qoo_cursor_has_devices(cursor) && !waits) {
			qoo_cursor_destroy(cursor);
		} else {
			owner_here(cursor);
		}
	}
	if (device->guest) {
		qoo_guest_left(device);
	} else if (!device->synthetic) {
		qoo_notify_people(device->server, NULL);
	}
	qoo_panel_update(device->server);
	free(device);
}

static struct qoo_device *device_create(struct qoo_server *server,
		struct wlr_input_device *wlr_device, void *group, bool virtual_device) {
	enum qoo_device_kind kind;
	if (wlr_device->type == WLR_INPUT_DEVICE_KEYBOARD) {
		kind = QOO_DEVICE_KEYBOARD;
	} else if (wlr_device->type == WLR_INPUT_DEVICE_POINTER) {
		kind = QOO_DEVICE_POINTER;
	} else {
		return NULL; // touch, tablets, switches: not yet
	}

	struct qoo_device *device = calloc(1, sizeof(*device));
	device->server = server;
	device->id = ++server->next_device_id;
	device->kind = kind;
	device->wlr_device = wlr_device;
	device->group = group;
	device->virtual_device = virtual_device;
	wlr_device->data = device;
	device->destroy.notify = device_handle_destroy;
	wl_signal_add(&wlr_device->events.destroy, &device->destroy);
	wl_list_insert(server->devices.prev, &device->link);

	if (kind == QOO_DEVICE_KEYBOARD) {
		struct wlr_keyboard *kb = wlr_keyboard_from_input_device(wlr_device);
		device->keyboard = kb;
		if (!virtual_device) {
			/* Virtual keyboards bring their own keymap. */
			qoo_keyboard_lay(device);
		}
		wlr_keyboard_set_repeat_info(kb, 25, 600); // (one that is here: qoo_device_came)
		device->key.notify = keyboard_handle_key;
		wl_signal_add(&kb->events.key, &device->key);
		device->modifiers.notify = keyboard_handle_modifiers;
		wl_signal_add(&kb->events.modifiers, &device->modifiers);
	} else {
		qoo_device_waits(device);
	}
	wlr_log(WLR_INFO, "device %u added: %s (%s)", device->id,
		wlr_device->name ? wlr_device->name : "?",
		kind == QOO_DEVICE_KEYBOARD ? "keyboard" : "pointer");
	return device;
}

static void server_new_input(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_input);
	struct wlr_input_device *wlr_device = data;
	void *group = NULL;
	if (wlr_input_device_is_libinput(wlr_device)) {
		group = libinput_device_get_device_group(
			wlr_libinput_get_device_handle(wlr_device));
	}
	struct qoo_device *device = device_create(server, wlr_device, group, false);
	if (device) {
		qoo_device_came(device);
	}
}

static bool is_owners(struct qoo_server *server, struct wl_client *client);

void qoo_vkbd_new(struct qoo_server *server, struct wlr_keyboard *keyboard,
		struct wlr_seat *seat, struct wl_resource *resource) {
	struct wl_client *client = wl_resource_get_client(resource);
	struct qoo_device *device = device_create(server, &keyboard->base,
		qoo_seat_group(seat, client), true);
	uint32_t audience = qoo_audience_let_act(server, client);
	if (device) {
		device->by = client;
		device->owners = !audience && is_owners(server, client);
	}
	if (device && audience) {
		qoo_guest_take(device, audience, resource);
	} else if (device) {
		qoo_device_came(device);
	}
}

static void server_new_vptr(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_vptr);
	struct wlr_virtual_pointer_v1_new_pointer_event *event = data;
	struct wlr_virtual_pointer_v1 *vptr = event->new_pointer;
	struct wl_client *client = wl_resource_get_client(vptr->resource);
	struct qoo_device *device = device_create(server, &vptr->pointer.base,
		qoo_seat_group(event->suggested_seat, client), true);
	uint32_t audience = qoo_audience_let_act(server, client);
	if (device) {
		device->by = client;
		device->owners = !audience && is_owners(server, client);
	}
	if (device && audience) {
		pointer_remove_wake(device);
		qoo_guest_take(device, audience, vptr->resource);
	} else if (device) {
		device->output = event->suggested_output;
		/* qoo-share's standalone wayvnc creates a transient seat per
		 * connected viewer. A server waiting for viewers has none. */
		if (device->group != client && device->output && device->output->data) {
			device->watching = qoo_sleep_hold(device->output->data, true);
		}
		qoo_device_came(device);
	}
}

/* Did it connect from a socket with that name? (An abstract one: it is what whoever
 * started the program has called it, and nobody else can have it meanwhile. Its number
 * would not do, for in a container that is another one.) */
static size_t abstract_name(int fd, struct sockaddr_un *at) {
	socklen_t size = sizeof(*at);
	size_t before = offsetof(struct sockaddr_un, sun_path) + 1;
	if (getpeername(fd, (struct sockaddr *)at, &size) ||
			at->sun_family != AF_UNIX || size <= before || size > sizeof(*at) || at->sun_path[0]) {
		return 0;
	}
	return size - before;
}

bool qoo_came_from(int fd, const char *name) {
	struct sockaddr_un at;
	size_t len = abstract_name(fd, &at);
	return len && len == strlen(name) && !memcmp(at.sun_path + 1, name, len);
}

/* A hint for choosing a capture source only. Anybody can pick such a name. */
bool qoo_viewer_line(const struct wl_client *client) {
	static const char prefix[] = "qoo-viewer-";
	struct sockaddr_un at;
	return abstract_name(wl_client_get_fd((struct wl_client *)client), &at) == sizeof(prefix) - 1 + 24 &&
		!memcmp(at.sun_path + 1, prefix, sizeof(prefix) - 1);
}

/* The program of that name, which is not there yet, shows the main screen to whoever this
 * machine belongs to. (The name is a new one each time, made up by whoever starts it: so
 * nobody else has it.) */
bool qoo_viewer_owner(struct qoo_server *server, const char *name) {
	if (strncmp(name, "qoo-viewer-", 11) || strlen(name) != sizeof(server->owners[0]) - 1) {
		return false;
	}
	strcpy(server->owners[server->nowners++ % 24], name);
	return true;
}

static bool is_owners(struct qoo_server *server, struct wl_client *client) {
	bool is = false;
	for (int i = 0; i < 24; i++) {
		is = is || (server->owners[i][0] && qoo_came_from(wl_client_get_fd(client), server->owners[i]));
	}
	return is;
}

/* The cursor of somebody who looks at a screen from elsewhere, by the program that shows
 * it to them: the one they type with, if that is not the one they point with. If they
 * have done neither yet, it is given to them as if they had. */
struct qoo_cursor *qoo_viewer_cursor(struct qoo_server *server, const char *name) {
	struct qoo_device *device, *of[] = {[QOO_DEVICE_POINTER] = NULL, [QOO_DEVICE_KEYBOARD] = NULL};
	wl_list_for_each(device, &server->devices, link) {
		if (device->by && !device->guest && !device->shut && qoo_came_from(wl_client_get_fd(device->by), name)) {
			of[device->kind] = device;
		}
	}
	struct qoo_device *points = of[QOO_DEVICE_POINTER], *types = of[QOO_DEVICE_KEYBOARD];
	if (types && types->cursor) {
		return types->cursor;
	} else if (points && !points->cursor) {
		qoo_device_assign(points, pick_cursor_for_pointer(points));
	} else if (types && !points) {
		qoo_device_assign(types, pick_cursor_for_keyboard(types));
	}
	return points ? points->cursor : types ? types->cursor : NULL;
}

/* ---- synthetic keyboards (control socket) ------------------------------ */

static const struct wlr_keyboard_impl synth_impl = {
	.name = "qoo-synthetic",
};

struct wlr_keyboard *qoo_cursor_synth_keyboard(struct qoo_cursor *cursor) {
	if (cursor->synth) {
		return cursor->synth;
	}
	struct wlr_keyboard *kb = calloc(1, sizeof(*kb));
	char name[48];
	snprintf(name, sizeof(name), "qoo-synthetic-%u", cursor->id);
	wlr_keyboard_init(kb, &synth_impl, name);
	struct qoo_device *device =
		device_create(cursor->server, &kb->base, NULL, false);
	device->synthetic = true;
	device->cursor = cursor;
	cursor->synth = kb;
	return kb;
}

static void synth_key(struct wlr_keyboard *kb, xkb_keycode_t xkb_code,
		bool pressed) {
	struct wlr_keyboard_key_event event = {
		.time_msec = qoo_now_msec(),
		.keycode = xkb_code - 8,
		.update_state = true,
		.state = pressed ? WL_KEYBOARD_KEY_STATE_PRESSED :
			WL_KEYBOARD_KEY_STATE_RELEASED,
	};
	wlr_keyboard_notify_key(kb, &event);
}

/* Find the key (and shift level 0/1) that produces a keysym, in the first of its layouts
 * that has it. */
static bool find_key_in(struct xkb_keymap *keymap, xkb_keysym_t want,
		xkb_keycode_t *code, int *level, uint32_t *group) {
	xkb_keycode_t min = xkb_keymap_min_keycode(keymap);
	xkb_keycode_t max = xkb_keymap_max_keycode(keymap);
	for (*group = 0; *group < xkb_keymap_num_layouts(keymap); ++*group) {
		for (int lvl = 0; lvl < 2; lvl++) {
			for (xkb_keycode_t kc = min; kc <= max; kc++) {
				const xkb_keysym_t *syms;
				int n = xkb_keymap_key_get_syms_by_level(keymap, kc, *group, lvl, &syms);
				if (n == 1 && syms[0] == want) {
					*code = kc;
					*level = lvl;
					return true;
				}
			}
		}
	}
	return false;
}

static bool find_key(struct xkb_keymap *keymap, xkb_keysym_t want,
		xkb_keycode_t *code, int *level) {
	uint32_t group;
	return find_key_in(keymap, want, code, level, &group);
}

/* Which of its layouts it writes with. */
static void synth_group(struct wlr_keyboard *kb, uint32_t group) {
	if (kb->modifiers.group != group) {
		wlr_keyboard_notify_modifiers(kb, kb->modifiers.depressed, kb->modifiers.latched,
			kb->modifiers.locked, group);
	}
}

static xkb_keysym_t keysym_for_char(uint32_t ch) {
	switch (ch) {
	case '\n': return XKB_KEY_Return;
	case '\t': return XKB_KEY_Tab;
	case 0x1b: return XKB_KEY_Escape;
	case 0x7f: return XKB_KEY_BackSpace;
	default: return xkb_utf32_to_keysym(ch);
	}
}

static bool synth_tap(struct wlr_keyboard *kb, xkb_keysym_t sym) {
	xkb_keycode_t code, shift_code;
	int level, shift_level;
	uint32_t group;
	if (!find_key_in(kb->keymap, sym, &code, &level, &group)) {
		return false;
	}
	synth_group(kb, group);
	bool shift = level == 1 &&
		find_key(kb->keymap, XKB_KEY_Shift_L, &shift_code, &shift_level);
	if (shift) synth_key(kb, shift_code, true);
	synth_key(kb, code, true);
	synth_key(kb, code, false);
	if (shift) synth_key(kb, shift_code, false);
	return true;
}

/* The next character of `*p`, which moves past it. -1: that is not text. */
static int32_t next_char(const unsigned char **p) {
	const unsigned char *s = *p;
	int len = *s < 0x80 ? 1 : (*s & 0xe0) == 0xc0 ? 2 : (*s & 0xf0) == 0xe0 ? 3 :
		(*s & 0xf8) == 0xf0 ? 4 : 0;
	int32_t ch = len == 1 ? *s : *s & (0xff >> (len + 1));
	for (int i = 1; i < len; i++) {
		if ((s[i] & 0xc0) != 0x80) {
			len = 0;
			break;
		}
		ch = (ch << 6) | (s[i] & 0x3f);
	}
	*p += len ? len : 1;
	return len ? ch : -1;
}

/* The keys that print something, by their Linux codes: each can be made to
 * type any one character. (Those, and not the unused codes a keyboard has
 * room for: some apps go by which key it was as well as by what it types.) */
static const uint8_t printing_keys[] = {2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13,
	16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 30, 31, 32, 33, 34, 35, 36,
	37, 38, 39, 40, 41, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53};
#define PRINTING_KEYS (int)sizeof(printing_keys)

/* A keyboard with these characters on it, one to a key, and Enter, Tab,
 * Escape, Backspace and the space bar where they always are. */
static struct xkb_keymap *keymap_of(const xkb_keysym_t *syms, int count) {
	char *text = NULL;
	size_t size = 0;
	FILE *out = open_memstream(&text, &size);
	fputs("xkb_keymap {\nxkb_keycodes \"qoo\" { minimum = 8; maximum = 255;\n"
		"<ESC> = 9; <BKSP> = 22; <TAB> = 23; <RTRN> = 36; <SPCE> = 65;\n", out);
	for (int i = 0; i < count; i++) {
		fprintf(out, "<Q%d> = %d;\n", i, printing_keys[i] + 8);
	}
	fputs("};\nxkb_types \"qoo\" { include \"complete\" };\n"
		"xkb_compatibility \"qoo\" { include \"complete\" };\n"
		"xkb_symbols \"qoo\" {\n"
		"key <ESC> { [ Escape ] };\nkey <BKSP> { [ BackSpace ] };\n"
		"key <TAB> { [ Tab ] };\nkey <RTRN> { [ Return ] };\n"
		"key <SPCE> { [ space ] };\n", out);
	for (int i = 0; i < count; i++) {
		fprintf(out, "key <Q%d> { [ 0x%x ] };\n", i, syms[i]);
	}
	fputs("};\n};\n", out);
	fclose(out);
	struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
	struct xkb_keymap *keymap = context ? xkb_keymap_new_from_string(context, text,
		XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
	xkb_context_unref(context);
	free(text);
	return keymap;
}

/*
 * Type text as this cursor: the next stretch of it, up to `max` characters.
 * Returns how many bytes of it that was. What the keyboard has no key for
 * (an accented letter, a dash, an emoji) is typed on a keyboard made for the
 * purpose, which the app is told about and which is put away again after.
 * *ok turns false if some of it is not text at all. It ends early where what was
 * typed so far has the rest go somewhere else (Return, in the launcher): *aside.
 */
size_t qoo_synth_type(struct qoo_cursor *cursor, const char *utf8, int max,
		bool *ok, bool *aside) {
	struct wlr_keyboard *kb = qoo_cursor_synth_keyboard(cursor);
	const unsigned char *start = (const unsigned char *)utf8, *p = start;
	xkb_keysym_t syms[PRINTING_KEYS]; // the different ones among them
	int count = 0;
	bool missing = false;
	/* How far this stretch goes: as many different characters as there are
	 * keys to put them on. */
	const unsigned char *end = p;
	for (int n = 0; *p && n < max; n++) {
		int32_t ch = next_char(&p);
		xkb_keysym_t sym = ch < 0 ? XKB_KEY_NoSymbol : keysym_for_char((uint32_t)ch);
		bool known = sym == XKB_KEY_NoSymbol || sym == XKB_KEY_Return ||
			sym == XKB_KEY_Tab || sym == XKB_KEY_Escape ||
			sym == XKB_KEY_BackSpace || sym == XKB_KEY_space;
		for (int i = 0; i < count && !known; i++) {
			known = syms[i] == sym;
		}
		if (!known) {
			if (count == PRINTING_KEYS) {
				break;
			}
			xkb_keycode_t code;
			int level;
			missing = missing || !find_key(kb->keymap, sym, &code, &level);
			syms[count++] = sym;
		}
		end = p;
	}
	/* (With a key held, say Ctrl, it stays the keyboard it is.) */
	uint32_t at = kb->modifiers.group; // (keys may have turned it to another layout)
	struct xkb_keymap *made = missing && kb->num_keycodes == 0 ?
		keymap_of(syms, count) : NULL;
	struct xkb_keymap *usual = made ? xkb_keymap_ref(kb->keymap) : NULL;
	if (made) {
		wlr_keyboard_set_keymap(kb, made);
		xkb_keymap_unref(made);
	}
	bool locked = cursor->server->locked;
	struct qoo_cursor *in = qoo_visit_typing(cursor);
	uint32_t gen = in->focus_gen;
	*aside = false;
	for (p = start; p < end && !*aside;) {
		int32_t ch = next_char(&p);
		if (ch < 0 || !synth_tap(kb, keysym_for_char((uint32_t)ch))) {
			*ok = false;
		}
		*aside = qoo_visit_typing(cursor) != in || gen != in->focus_gen || locked != cursor->server->locked;
	}
	if (usual) {
		wlr_keyboard_set_keymap(kb, usual);
		xkb_keymap_unref(usual);
	}
	synth_group(kb, at);
	return (size_t)(p - start);
}

/* Let go of every key a program is holding down as this cursor. */
void qoo_synth_release(struct qoo_cursor *cursor) {
	struct wlr_keyboard *kb = cursor->synth;
	for (size_t left = kb ? kb->num_keycodes : 0; left > 0; left--) {
		synth_key(kb, kb->keycodes[kb->num_keycodes - 1] + 8, false);
	}
}

static bool key_held(struct wlr_keyboard *kb, xkb_keycode_t code) {
	for (size_t i = 0; i < kb->num_keycodes; i++) {
		if (kb->keycodes[i] + 8 == code) {
			return true;
		}
	}
	return false;
}

/* Press a key combination such as "ctrl+shift+c", "Return" or "alt+Tab". *unheard: it
 * was for an app that does not get it now. */
bool qoo_synth_combo(struct qoo_cursor *cursor, const char *combo, int action,
		bool *unheard) {
	struct wlr_keyboard *kb = qoo_cursor_synth_keyboard(cursor);
	xkb_keycode_t codes[8];
	bool goes_along[8] = {false}; // (a modifier: it is only there for another one)
	int ncodes = 0;
	uint32_t before_it = kb->modifiers.group, in_group = 0;
	*unheard = false;

	char buf[128];
	snprintf(buf, sizeof(buf), "%s", combo);
	char *save = NULL;
	for (char *tok = strtok_r(buf, "+", &save); tok && ncodes < 7;
			tok = strtok_r(NULL, "+", &save)) {
		xkb_keysym_t sym;
		if (!strcasecmp(tok, "ctrl") || !strcasecmp(tok, "control")) {
			sym = XKB_KEY_Control_L;
		} else if (!strcasecmp(tok, "shift")) {
			sym = XKB_KEY_Shift_L;
		} else if (!strcasecmp(tok, "alt")) {
			sym = XKB_KEY_Alt_L;
		} else if (!strcasecmp(tok, "super") || !strcasecmp(tok, "logo")) {
			sym = XKB_KEY_Super_L;
		} else {
			sym = xkb_keysym_from_name(tok, XKB_KEYSYM_NO_FLAGS);
			if (sym == XKB_KEY_NoSymbol) {
				sym = xkb_keysym_from_name(tok, XKB_KEYSYM_CASE_INSENSITIVE);
			}
		}
		xkb_keycode_t code;
		int level;
		uint32_t group;
		if (sym == XKB_KEY_NoSymbol || !find_key_in(kb->keymap, sym, &code, &level, &group)) {
			return false;
		}
		in_group = group ? group : in_group; // (the first does not have it, as a "c" in Greek)
		if (level == 1) {
			xkb_keycode_t shift_code;
			int shift_level;
			if (find_key(kb->keymap, XKB_KEY_Shift_L, &shift_code, &shift_level)) {
				goes_along[ncodes] = true;
				codes[ncodes++] = shift_code;
			}
		}
		goes_along[ncodes] = sym >= XKB_KEY_Shift_L && sym <= XKB_KEY_Hyper_R;
		codes[ncodes++] = code;
	}
	if (ncodes == 0) {
		return false;
	}
	if (action == 0 || action == 1) {
		bool pressed[8];
		synth_group(kb, in_group ? in_group : before_it);
		for (int i = 0; i < ncodes; i++) {
			struct qoo_cursor *in = qoo_visit_typing(cursor);
			uint32_t before = in->unheard, serial = in->serial;
			pressed[i] = !key_held(kb, codes[i]);
			synth_key(kb, codes[i], true);
			/* (What counts is the key. One that only goes with others may be for the
			 * shell, which sees when it is let go of.) */
			in = qoo_visit_typing(cursor); // (that key may have taken it elsewhere)
			*unheard = *unheard || (in->serial == serial && in->unheard != before && !goes_along[i]);
		}
		/* It was refused, so nobody will think of letting go of it. */
		for (int i = ncodes - 1; i >= 0 && action == 1 && *unheard; i--) {
			if (pressed[i]) synth_key(kb, codes[i], false);
		}
	}
	if (action == 0 || action == 2) {
		for (int i = ncodes - 1; i >= 0; i--) synth_key(kb, codes[i], false);
		if (in_group && kb->num_keycodes == 0) { // (it was turned there for these)
			synth_group(kb, action == 0 ? before_it : 0);
		}
	}
	return true;
}

/* ---- setup ------------------------------------------------------------- */

static const struct wlr_keyboard_impl idle_impl = {
	.name = "qoo-idle",
};

void qoo_input_init(struct qoo_server *server) {
	wl_list_init(&server->devices);
	qoo_devices_init(server);
	wl_list_init(&server->cursors);
	wl_list_init(&server->grants);
	wl_list_init(&server->doors);

	wlr_keyboard_init(&server->idle_keyboard, &idle_impl, "qoo-idle");
	qoo_layouts_init(server);

	server->new_input.notify = server_new_input;
	wl_signal_add(&server->backend->events.new_input, &server->new_input);

	qoo_vkbd_init(server);
	server->vptr_mgr = wlr_virtual_pointer_manager_v1_create(server->display);
	server->new_vptr.notify = server_new_vptr;
	wl_signal_add(&server->vptr_mgr->events.new_virtual_pointer,
		&server->new_vptr);
}
