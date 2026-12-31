/*
 * The keys for louder, softer, mute, play and brighter; the sheet that opens from the
 * speaker in the bar; and "qooctl volume".
 *
 * There is one sound for the machine, and everybody hears it. It is for whoever is at the
 * machine to change, and for admins wherever they are. Somebody on a screen of their own,
 * who is no admin, does not hear it and is not shown it, and a cursor that is lent to a
 * program changes nothing of the machine: not by its keys, nor by the bar or the socket.
 */
#include <stdlib.h>
#include <string.h>

#include "sheet.h"
#include "sound.h"

#define STEP 5 // percent
enum { HOLD_MS = 400, AGAIN_MS = 70 }; // a key that is held

bool qoo_sound_may(struct qoo_cursor *cursor) {
	return !qoo_lent(cursor) && !cursor->who->agent &&
		(cursor->own ? qoo_cursor_admin(cursor) : !cursor->guest);
}

/* ---- how loud ------------------------------------------------------------------ */

/* The next multiple of five that way, whatever it is now. */
static int stepped(int now, int by) {
	int to = by > 0 ? (now / STEP + 1) * STEP : now > 0 ? (now - 1) / STEP * STEP : 0;
	/* (Louder than all there is, is for other programs to say. It is not taken back when
	 * somebody asks for more.) */
	return by > 0 && to > 100 ? now > 100 ? now : 100 : to;
}

/* Louder than it is now, it is to be heard. Softer, it stays muted if it is. */
static bool set_level(enum qoo_sound_side side, int level) {
	struct qoo_sound_device d;
	if (!qoo_pulse_device(side, &d)) {
		return false;
	}
	if (d.muted && level > d.level) {
		qoo_pulse_set_muted(side, false);
	}
	if (level != d.level) {
		qoo_pulse_set_level(side, level);
	}
	return true;
}

static bool step_level(enum qoo_sound_side side, int by) {
	struct qoo_sound_device d;
	if (!qoo_pulse_device(side, &d)) {
		return false;
	}
	if (d.muted && by > 0) {
		qoo_pulse_set_muted(side, false);
	}
	for (int i = 0; i < abs(by); i++) {
		d.level = stepped(d.level, by);
	}
	return set_level(side, d.level);
}

/* What the bar shows of it. False: there is nothing to be heard by. */
bool qoo_sound_now(int *level, bool *muted) {
	struct qoo_sound_device d;
	if (!qoo_pulse_device(QOO_SPEAKER, &d)) {
		return false;
	}
	*level = d.level;
	*muted = d.muted;
	return true;
}

bool qoo_sound_step(struct qoo_cursor *by, int steps) {
	return qoo_sound_may(by) && step_level(QOO_SPEAKER, steps);
}

/* ---- keys ------------------------------------------------------------------------- */

static struct {
	struct wl_event_source *timer;
	struct qoo_server *server;
	uint32_t device, keycode;
	xkb_keysym_t sym;
} held;

/* What a key did, where whoever pressed it is looking. */
static void show_level(struct qoo_cursor *cursor, enum qoo_sound_side side) {
	struct qoo_sound_device d;
	enum qoo_level_of of = side == QOO_SPEAKER ? QOO_LEVEL_SPEAKER : QOO_LEVEL_MICROPHONE;
	if (qoo_pulse_device(side, &d)) {
		qoo_level_show(qoo_cursor_output(cursor), of, d.level, d.muted, NULL);
	} else {
		qoo_level_show(qoo_cursor_output(cursor), of, 0, false, side == QOO_SPEAKER ?
			"No sound output" : "No microphone");
	}
}

/* Does the thing itself, once. */
static void key_does(struct qoo_cursor *cursor, xkb_keysym_t sym) {
	struct qoo_sound_device d;
	if (sym == XKB_KEY_XF86MonBrightnessUp || sym == XKB_KEY_XF86MonBrightnessDown) {
		int level = qoo_power_brightness(cursor->server,
			sym == XKB_KEY_XF86MonBrightnessUp ? STEP : -STEP);
		if (level >= 0) {
			qoo_level_show(qoo_cursor_output(cursor), QOO_LEVEL_BRIGHTNESS, level, false, NULL);
		}
		return;
	}
	enum qoo_sound_side side = sym == XKB_KEY_XF86AudioMicMute ? QOO_MICROPHONE : QOO_SPEAKER;
	qoo_pulse_try();
	if (sym == XKB_KEY_XF86AudioRaiseVolume || sym == XKB_KEY_XF86AudioLowerVolume) {
		step_level(side, sym == XKB_KEY_XF86AudioRaiseVolume ? 1 : -1);
	} else if (qoo_pulse_device(side, &d)) {
		qoo_pulse_set_muted(side, !d.muted);
	}
	show_level(cursor, side);
}

static int key_again(void *data) {
	struct qoo_device *device;
	wl_list_for_each(device, &held.server->devices, link) {
		for (size_t i = 0; device->id == held.device && device->cursor && device->keyboard &&
				i < device->keyboard->num_keycodes; i++) {
			if (device->keyboard->keycodes[i] == held.keycode) {
				key_does(device->cursor, held.sym);
				wl_event_source_timer_update(held.timer, AGAIN_MS);
				return 0;
			}
		}
	}
	return 0;
}

/* The key by what is on it, whatever is held with it. */
static xkb_keysym_t plain_sym(struct wlr_keyboard *kb, uint32_t keycode) {
	const xkb_keysym_t *syms;
	xkb_layout_index_t layout = xkb_state_key_get_layout(kb->xkb_state, keycode + 8);
	return layout != XKB_LAYOUT_INVALID && xkb_keymap_key_get_syms_by_level(kb->keymap,
		keycode + 8, layout, 0, &syms) == 1 ? syms[0] : XKB_KEY_NoSymbol;
}

/*
 * A key has been pressed: is it one of those that are for the machine, whatever is open and
 * whoever has it? True: it was, and is for nobody else.
 *
 * On the lock screen it can be made softer, louder and brighter, as whoever hears an alarm
 * or sits before a dark screen may not be who has the password. What plays, and the
 * microphone, stay as they are.
 */
bool qoo_media_key(struct qoo_device *device, uint32_t keycode) {
	struct qoo_server *server = device->server;
	xkb_keysym_t sym = plain_sym(device->keyboard, keycode);
	int play = -1;
	bool holds = false;
	switch (sym) {
	case XKB_KEY_XF86AudioRaiseVolume:
	case XKB_KEY_XF86AudioLowerVolume:
	case XKB_KEY_XF86MonBrightnessUp:
	case XKB_KEY_XF86MonBrightnessDown:
		holds = true;
		break;
	case XKB_KEY_XF86AudioMute:
	case XKB_KEY_XF86AudioMicMute:
		break;
	case XKB_KEY_XF86AudioPlay:
		play = QOO_MEDIA_TOGGLE;
		break;
	case XKB_KEY_XF86AudioPause:
		play = QOO_MEDIA_PAUSE;
		break;
	case XKB_KEY_XF86AudioStop:
		play = QOO_MEDIA_STOP;
		break;
	case XKB_KEY_XF86AudioNext:
		play = QOO_MEDIA_NEXT;
		break;
	case XKB_KEY_XF86AudioPrev:
		play = QOO_MEDIA_PREVIOUS;
		break;
	default:
		return false;
	}
	if (device->guest) {
		return false; // (the keyboard is somewhere else, and so is the sound that they hear)
	} else if ((device->synthetic || device->virtual_device) && !qoo_sound_may(device->cursor)) {
		return true; // (a program's, and not for it to say)
	} else if (server->locked && (play >= 0 || sym == XKB_KEY_XF86AudioMicMute)) {
		return true;
	} else if (play >= 0) {
		return qoo_media_do(0, play); // (with no player it is for the app they are in)
	}
	key_does(device->cursor, sym);
	if (holds && held.timer) {
		held.device = device->id;
		held.keycode = keycode;
		held.sym = sym;
		wl_event_source_timer_update(held.timer, HOLD_MS);
	}
	return true;
}

/* ---- it is different now ------------------------------------------------------- */

static void sheets_follow(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_sheet *sheet = cursor->launcher ? cursor->launcher->sheet : NULL;
		if (sheet && sheet->kind == SHEET_MENU && sheet->menu == MENU_SOUND) {
			qoo_sheet_follow(cursor->launcher);
		}
	}
}

void qoo_sound_changed(struct qoo_server *server) {
	static int looked;
	struct qoo_sound_device d;
	bool there = qoo_pulse_device(QOO_SPEAKER, &d);
	int looks = !there ? 0 : 1 + (d.muted ? 4 : 0) + (d.level <= 0 ? 0 : d.level < 50 ? 1 : 2);
	/* (The bar is drawn again only if there is something else to see in it.) */
	qoo_panel_sound(server, looks != looked);
	looked = looks;
	if (there) qoo_level_follow(QOO_LEVEL_SPEAKER, d.level, d.muted);
	if (qoo_pulse_device(QOO_MICROPHONE, &d)) {
		qoo_level_follow(QOO_LEVEL_MICROPHONE, d.level, d.muted);
	}
	sheets_follow(server);
}

void qoo_media_changed(struct qoo_server *server) {
	sheets_follow(server);
}

void qoo_sound_init(struct qoo_server *server) {
	held.server = server;
	held.timer = wl_event_loop_add_timer(server->loop, key_again, NULL);
	qoo_pulse_init(server);
}

void qoo_sound_finish(void) {
	if (held.timer) wl_event_source_remove(held.timer);
	held.timer = NULL;
	qoo_pulse_finish();
	qoo_level_finish();
}

/* ---- the sheet -------------------------------------------------------------------- */

/* May they read what is on? It can be somebody's own: that is as with the title of the
 * window it is in, or of the terminal it was started from. If it has none it is for whoever
 * started it, and for admins. */
static bool may_read(struct qoo_cursor *by, const struct qoo_player *player) {
	struct qoo_server *server = by->server;
	int depth = 0;
	for (pid_t p = player->pid; p > 1 && depth < 32; p = qoo_parent_pid(p), depth++) {
		bool windows = false;
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			if (w->mapped && w->cseat && w->cseat->pid == p) {
				windows = true;
				if (qoo_may_find(by, w)) return true;
			}
		}
		if (windows) return false;
	}
	return qoo_cursor_admin(by) ||
		(player->pid > 0 && qoo_cursor_for_pid(server, player->pid, NULL) == by);
}

static void add_side(struct qoo_sheet *sheet, enum qoo_sound_side side) {
	static const char *const names[] = {"volume", "microphone"};
	struct qoo_sound_device all[QOO_SOUND_DEVICES], d;
	int n = qoo_pulse_devices(side, all);
	bool out = side == QOO_SPEAKER;
	char id[48];
	if (!qoo_pulse_device(side, &d)) {
		if (out) sheet_add_text(sheet, "There is nothing here that sound could come out of.");
		return;
	}
	if (!out) {
		sheet_add_header(sheet, "Microphone");
	}
	struct sheet_row *row = sheet_add_row(sheet, ROW_SLIDER, names[side], out ? "Volume" :
		"Microphone");
	row->action = ACT_SOUND_MUTE; // (Enter; and a click on its picture)
	row->a = side;
	row->percent = d.level;
	row->off = d.muted;
	if (d.muted) {
		snprintf(row->value, sizeof(row->value), "Muted");
	} else {
		snprintf(row->value, sizeof(row->value), "%d%%", d.level);
	}
	snprintf(id, sizeof(id), "%s-mute", names[side]);
	row = sheet_add_item(sheet, id, out ? "Mute" : "Mute the microphone", ACT_SOUND_MUTE);
	row->a = side;
	row->check = d.muted;
	if (n < 2) {
		return;
	}
	if (out) sheet_add_header(sheet, "Comes out of");
	for (int i = 0; i < n; i++) {
		snprintf(id, sizeof(id), "%s-%u", out ? "output" : "input", all[i].id);
		row = sheet_add_item(sheet, id, all[i].label, ACT_SOUND_DEVICE);
		row->a = side;
		row->window = all[i].id;
		row->mark = all[i].chosen ? 2 : 1;
	}
}

bool sheet_build_sound(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	static const char *const paused[] = {"Previous", "Play", "Next", NULL},
		*const playing[] = {"Previous", "Pause", "Next", NULL};
	if (!qoo_sound_may(by)) {
		return false;
	}
	snprintf(sheet->title, sizeof(sheet->title), "Sound");
	add_side(sheet, QOO_SPEAKER);
	add_side(sheet, QOO_MICROPHONE);
	struct qoo_player players[QOO_PLAYERS];
	int n = qoo_media_players(players);
	for (int i = 0; i < n; i++) {
		const struct qoo_player *p = &players[i];
		char id[48], label[340];
		bool read = may_read(by, p);
		if (i == 0) sheet_add_header(sheet, p->playing ? "Playing" : "Paused");
		snprintf(id, sizeof(id), "player-%u", p->id);
		snprintf(label, sizeof(label), "%s", !read ? "Something of somebody else’s" :
			p->title[0] ? p->title : p->name);
		struct sheet_row *row = sheet_add_choice(sheet, id, label, ACT_SOUND_PLAYER,
			p->playing ? playing : paused);
		row->window = p->id;
		row->pick = -1;
		row->not = (p->can[QOO_MEDIA_PREVIOUS] ? 0 : 1u) |
			(p->can[p->playing ? QOO_MEDIA_PAUSE : QOO_MEDIA_PLAY] ? 0 : 2u) |
			(p->can[QOO_MEDIA_NEXT] ? 0 : 4u);
		if (read && p->title[0]) {
			snprintf(row->value, sizeof(row->value), "%s%s%s", p->artist,
				p->artist[0] ? " · " : "", p->name);
		}
	}
	return true;
}

/* What was pressed there. The sheet stays, and shows what came of it. */
bool sheet_run_sound(struct qoo_launcher *launcher, int action, const struct sheet_row *row) {
	enum qoo_sound_side side = row->a == QOO_MICROPHONE ? QOO_MICROPHONE : QOO_SPEAKER;
	struct qoo_sound_device d;
	if (!qoo_sound_may(launcher->cursor)) {
		qoo_launcher_close(launcher->cursor);
		return false;
	}
	switch (action) {
	case ACT_SOUND_LEVEL:
		set_level(side, row->percent);
		break;
	case ACT_SOUND_LESS:
	case ACT_SOUND_MORE:
		step_level(side, action == ACT_SOUND_MORE ? 1 : -1);
		break;
	case ACT_SOUND_MUTE:
		if (qoo_pulse_device(side, &d)) qoo_pulse_set_muted(side, !d.muted);
		break;
	case ACT_SOUND_DEVICE:
		qoo_pulse_choose(side, row->window);
		break;
	case ACT_SOUND_PLAYER:
		/* (Enter on what is playing, and not on one of its buttons, is for the middle one.
		 * That does what it says: two people who pause it at once have it paused.) */
		if (!(row->not & (1u << (row->cell < 0 ? 1 : row->cell)))) {
			qoo_media_do(row->window, row->cell == 0 ? QOO_MEDIA_PREVIOUS : row->cell == 2 ?
				QOO_MEDIA_NEXT : !strcmp(row->choice[1], "Pause") ? QOO_MEDIA_PAUSE :
				QOO_MEDIA_PLAY);
		}
		break;
	}
	return true;
}

/* ---- for the control socket --------------------------------------------------------- */

static void write_devices(FILE *out, enum qoo_sound_side side) {
	struct qoo_sound_device all[QOO_SOUND_DEVICES];
	int n = qoo_pulse_devices(side, all);
	fputc('[', out);
	for (int i = 0; i < n; i++) {
		fprintf(out, "%s{\"id\":%u,\"name\":", i ? "," : "", all[i].id);
		qoo_json_string(out, all[i].name);
		fputs(",\"label\":", out);
		qoo_json_string(out, all[i].label);
		fprintf(out, ",\"volume\":%d,\"muted\":%s,\"used\":%s}", all[i].level,
			all[i].muted ? "true" : "false", all[i].chosen ? "true" : "false");
	}
	fputc(']', out);
}

static void write_side(FILE *out, enum qoo_sound_side side) {
	struct qoo_sound_device d;
	if (qoo_pulse_device(side, &d)) {
		fprintf(out, "{\"volume\":%d,\"muted\":%s}", d.level, d.muted ? "true" : "false");
	} else {
		fputs("null", out);
	}
}

void qoo_sound_describe(FILE *out) {
	struct qoo_player players[QOO_PLAYERS];
	int n = qoo_media_players(players);
	fputs("{\"ok\":true,\"output\":", out);
	write_side(out, QOO_SPEAKER);
	fputs(",\"microphone\":", out);
	write_side(out, QOO_MICROPHONE);
	fputs(",\"outputs\":", out);
	write_devices(out, QOO_SPEAKER);
	fputs(",\"inputs\":", out);
	write_devices(out, QOO_MICROPHONE);
	fputs(",\"players\":[", out);
	for (int i = 0; i < n; i++) {
		fprintf(out, "%s{\"id\":%u,\"name\":", i ? "," : "", players[i].id);
		qoo_json_string(out, players[i].name);
		fputs(",\"title\":", out);
		qoo_json_string(out, players[i].title);
		fputs(",\"artist\":", out);
		qoo_json_string(out, players[i].artist);
		fprintf(out, ",\"playing\":%s}", players[i].playing ? "true" : "false");
	}
	fputs("],\"showing\":", out);
	qoo_level_describe(out);
	fputc('}', out);
}

/* volume [mic] [N | +N | -N], volume output|input ID, mute [mic] on|off|toggle,
 * media play|pause|play-pause|stop|next|previous. Returns what is wrong, or NULL. */
const char *qoo_sound_command(const char *cmd, char *rest) {
	static const char *const doing[] = {"play-pause", "play", "pause", "stop", "next",
		"previous"};
	char *word = qoo_next_word(&rest);
	if (!strcmp(cmd, "media")) {
		for (int i = 0; i < QOO_MEDIA_DOES; i++) {
			if (!strcmp(word, doing[i])) {
				return qoo_media_do(0, i) ? NULL : "nothing here plays anything";
			}
		}
		return "media wants play-pause, play, pause, stop, next or previous";
	}
	enum qoo_sound_side side = QOO_SPEAKER;
	struct qoo_sound_device d, all[QOO_SOUND_DEVICES];
	qoo_pulse_try();
	if (!strcmp(word, "mic")) {
		side = QOO_MICROPHONE;
		word = qoo_next_word(&rest);
	} else if (!strcmp(word, "output") || !strcmp(word, "input")) {
		side = word[0] == 'o' ? QOO_SPEAKER : QOO_MICROPHONE;
		word = qoo_next_word(&rest);
		int n = qoo_pulse_devices(side, all);
		char number[16];
		for (int i = 0; i < n; i++) {
			snprintf(number, sizeof(number), "%u", all[i].id);
			if (!strcmp(all[i].name, word) || !strcmp(number, word)) {
				qoo_pulse_choose(side, all[i].id);
				return NULL;
			}
		}
		return "no such device (see volume)";
	}
	bool mute = !strcmp(cmd, "mute");
	if (!mute && !word[0]) {
		return NULL; // (only to be told)
	}
	if (!qoo_pulse_device(side, &d)) {
		return side == QOO_SPEAKER ? "there is no sound output" : "there is no microphone";
	}
	if (mute) {
		bool on = !strcmp(word, "on"), off = !strcmp(word, "off");
		if (!on && !off && strcmp(word, "toggle")) {
			return "mute wants on, off or toggle";
		}
		if ((on || off ? on : !d.muted) != d.muted) qoo_pulse_set_muted(side, !d.muted);
		return NULL;
	}
	char *end;
	long level = strtol(word, &end, 10);
	if (end == word || (*end && strcmp(end, "%")) || labs(level) > 100) {
		return "volume wants a number from 0 to 100, or +5 or -5";
	}
	if (word[0] == '+' || word[0] == '-') {
		level += d.level;
		level = level < 0 ? 0 : level > 100 ? word[0] == '+' && d.level > 100 ? d.level : 100 : level;
	}
	set_level(side, (int)level);
	return NULL;
}
