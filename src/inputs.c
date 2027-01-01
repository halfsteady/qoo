/*
 * Mouse and keyboard, in Settings.
 *
 * A mouse is one of those at this machine, and so are its keyboards: how they are is an
 * admin's to say, like the screens. Whoever types on another computer says here what is on
 * the keys of that one, and nothing else: their mouse is set there, and so is how often a key
 * repeats.
 *
 * What is chosen for Caps Lock, Compose and the key that turns to the next layout is one of
 * the `keyboard_options` each. Those that are about something else stay as they are.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "sheet.h"

#define LISTED 40 // so many layouts, and more by their names

/* Do they type on another computer, and is what they type for qoo too? */
bool qoo_types_from_afar(const struct qoo_cursor *cursor) {
	const struct qoo_device *kb = cursor->last_keyboard;
	if (cursor->who->agent || qoo_lent((struct qoo_cursor *)cursor)) {
		return false;
	}
	return cursor->own || (!cursor->guest && kb && !kb->synthetic && !qoo_keyboard_here(kb));
}

static struct qoo_device *mouse_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		if (device->id == id && qoo_mouse_settable(device)) {
			return device;
		}
	}
	return NULL;
}

/* ---- a mouse --------------------------------------------------------------------- */

/* (libinput goes down to -1. There a mouse without acceleration does not move any more, and
 * nobody would get back from that by hand.) */
static const double speeds[] = {-0.6, -0.3, 0, 0.5, 1}, scrolls[] = {0.5, 1, 2, 3};
static const char *const speed_names[] = {"Slowest", "Slow", "Normal", "Fast", "Fastest", NULL};
static const char *const scroll_names[] = {"Slow", "Normal", "Fast", "Faster", NULL};
static const char *const click_names[] = {"Two fingers", "Corner", NULL};
static const char *const clicks[] = {"fingers", "corner"};

/* One of several numbers. If it is at another, that is said. */
static struct sheet_row *add_steps(struct qoo_sheet *sheet, struct qoo_device *device,
		const char *what, const char *label, const double *steps, const char *const *names) {
	char now[24];
	if (!qoo_mouse_get(device, what, now, sizeof(now))) {
		return NULL;
	}
	struct sheet_row *row = sheet_add_choice(sheet, what, label, ACT_MOUSE_SET, names);
	row->a = device->id;
	for (int i = 0; i < row->nchoices; i++) {
		row->pick = fabs(atof(now) - steps[i]) < 0.005 ? i : row->pick;
	}
	if (row->pick < 0) {
		snprintf(row->value, sizeof(row->value), "%s now", now);
	}
	return row;
}

static void add_switch(struct qoo_sheet *sheet, struct qoo_device *device, const char *what,
		const char *label, const char *says) {
	char now[24];
	if (qoo_mouse_get(device, what, now, sizeof(now))) {
		struct sheet_row *row = sheet_add_item(sheet, what, label, ACT_MOUSE_SET);
		row->a = device->id;
		row->check = !strcmp(now, "on");
		snprintf(row->ref, sizeof(row->ref), "%s %s", what, row->check ? "off" : "on");
		snprintf(row->value, sizeof(row->value), "%s", says);
	}
}

static void build_mouse(struct qoo_sheet *sheet, struct qoo_device *device) {
	char now[24];
	sheet_add_item(sheet, "input-back", "‹  All mice and keyboards", ACT_INPUT_BACK);
	sheet_add_header(sheet, qoo_device_called(device));
	add_steps(sheet, device, "speed", "Pointer speed", speeds, speed_names);
	add_switch(sheet, device, "acceleration", "Acceleration", "A fast move goes further");
	add_switch(sheet, device, "natural", "Natural scrolling", "Things go where your fingers go");
	add_steps(sheet, device, "scroll", "Scroll speed", scrolls, scroll_names);
	add_switch(sheet, device, "tap", "Tap to click", "");
	if (qoo_mouse_get(device, "click", now, sizeof(now))) {
		struct sheet_row *row = sheet_add_choice(sheet, "click", "Right click", ACT_MOUSE_SET,
			click_names);
		row->a = device->id;
		row->pick = !strcmp(now, clicks[1]);
		snprintf(row->value, sizeof(row->value), "%s", row->pick ? "Press at the bottom right" :
			"Press with two fingers");
	}
	add_switch(sheet, device, "typing", "Off while typing", "");
	add_switch(sheet, device, "left", "Left-handed", "The right button is the main one");
	add_switch(sheet, device, "middle", "Middle click", "Press left and right together");
	if (qoo_device_words(device)[0]) {
		sheet_add_item(sheet, "mouse-forget", "Back to how it was at first", ACT_MOUSE_FORGET)->a =
			device->id;
	}
	sheet_add_text(sheet, qoo_device_imagined(device) ?
		"This is the pointer of the computer that shows this machine in a window. That computer "
		"has its own speed and direction, and what you choose here comes on top of it." :
		"qoo remembers this for each mouse and touchpad, also while it is unplugged.");
}

/* ---- keyboards -------------------------------------------------------------------------- */

static const char *const switch_kind[] = {"grp:", NULL};
static const char *const caps_kind[] = {"caps:", "ctrl:nocaps", "ctrl:swapcaps", NULL};
static const char *const compose_kind[] = {"compose:", NULL};

static const char *const switches[] = {"", "grp:ctrl_space_toggle", "grp:alt_shift_toggle",
	"grp:caps_toggle"};
static const char *const switch_names[] = {"None", "Ctrl+Space", "Alt+Shift", "Caps Lock", NULL};
static const char *const switch_names_mac[] = {"None", "Ctrl+Space", "Option+Shift", "Caps Lock",
	NULL};
#define SWITCH_CAPS 3
static const char *const caps[] = {"", "ctrl:nocaps", "caps:escape", "caps:none"};
static const char *const caps_names[] = {"Caps Lock", "Ctrl", "Escape", "Off", NULL};
static const char *const composes[] = {"", "compose:ralt", "compose:rwin", "compose:rctrl",
	"compose:menu"};
static const char *const compose_names[] = {"Off", "Right Alt", "Right Super", "Right Ctrl", "Menu",
	NULL};
static const char *const compose_names_mac[] = {"Off", "Right Option", "Right Cmd", "Right Ctrl",
	"Menu", NULL};
static const int delays[] = {200, 300, 400, 600, 1000}, rates[] = {0, 12, 20, 30, 50};
static const char *const delay_names[] = {"0.2 s", "0.3 s", "0.4 s", "0.6 s", "1 s", NULL};
static const char *const rate_names[] = {"Off", "Slow", "Medium", "Fast", "Faster", NULL};

/* One of the options. If it is another of that kind, by hand, that is said. */
static struct sheet_row *add_option(struct qoo_sheet *sheet, const char *id, const char *label,
		const char *const *kind, const char *const *options, const char *const *names,
		const char *says) {
	char now[64];
	qoo_keyboard_option(kind, now, sizeof(now));
	struct sheet_row *row = sheet_add_choice(sheet, id, label, ACT_KEYS_SET, names);
	for (int i = 0; i < row->nchoices; i++) {
		row->pick = !strcmp(options[i], now) ? i : row->pick;
	}
	snprintf(row->value, sizeof(row->value), "%s", row->pick < 0 ? now : says);
	return row;
}

static void add_number(struct qoo_sheet *sheet, const char *id, const char *label, int now,
		const int *steps, const char *const *names, const char *unit) {
	struct sheet_row *row = sheet_add_choice(sheet, id, label, ACT_KEYS_SET, names);
	for (int i = 0; i < row->nchoices; i++) {
		row->pick = steps[i] == now ? i : row->pick;
	}
	if (row->pick < 0) {
		snprintf(row->value, sizeof(row->value), "%d %s", now, unit);
	}
}

/* The layouts there are for them: a click turns their keyboard to that one. */
static void add_layouts(struct qoo_sheet *sheet, const struct qoo_layouts *layouts,
		const struct qoo_device *kb, bool mine) {
	char id[48], called[80];
	for (int i = 0; i < layouts->n; i++) {
		snprintf(id, sizeof(id), "%s-%d", mine ? "mine" : "layout", i + 1);
		qoo_layout_called(&layouts->all[i], called, sizeof(called));
		struct sheet_row *row = sheet_add_item(sheet, id, called, ACT_KEYS_USE);
		row->a = (uint32_t)i;
		row->b = mine;
		snprintf(row->ref, sizeof(row->ref), "%.23s", layouts->all[i].name);
		if (layouts->n > 1) {
			row->mark = kb && kb->layout == i ? 2 : 1;
		}
		if (layouts->n > 1 || mine) {
			snprintf(row->tail, sizeof(row->tail), "Remove");
			row->tail_action = ACT_KEYS_REMOVE;
		}
	}
	if (layouts->n < QOO_LAYOUTS) {
		struct sheet_row *row = sheet_add_item(sheet, mine ? "mine-add" : "layout-add",
			layouts->n ? "+  Add a layout…" : "Choose a layout…", ACT_INPUT_OPEN);
		snprintf(row->ref, sizeof(row->ref), "%s", mine ? "mine" : "layouts");
		row->b = mine;
	}
}

static void next_words(struct qoo_sheet *sheet, struct qoo_server *server, struct qoo_cursor *by) {
	char text[80];
	snprintf(text, sizeof(text), "%s turns to the next one.", qoo_layout_keys(server, by));
	sheet_add_text(sheet, text);
}

/* All there are, by country and language, to add one. */
static void build_list(struct qoo_sheet *sheet, struct qoo_server *server, bool mine,
		const struct qoo_layouts *have) {
	struct qoo_layout found[LISTED];
	char id[48], called[80], words[64], more[80];
	(void)server;
	sheet_add_item(sheet, "input-back", "‹  All mice and keyboards", ACT_INPUT_BACK)->b = mine;
	sheet_add_header(sheet, "Add a keyboard layout");
	sheet_add_field(sheet, "find", "", sheet->find, "Country or language", ACT_KEYS_TYPED)->b = mine;
	int n = qoo_layouts_find(sheet->find, found, LISTED);
	for (int i = 0; i < n && i < LISTED; i++) {
		struct qoo_layouts one = {.all = {found[i]}, .n = 1};
		qoo_layouts_words(&one, words, sizeof(words));
		snprintf(id, sizeof(id), "add-%.40s", words);
		qoo_layout_called(&found[i], called, sizeof(called));
		struct sheet_row *row = sheet_add_item(sheet, id, called, ACT_KEYS_ADD);
		snprintf(row->ref, sizeof(row->ref), "%s", words);
		snprintf(row->value, sizeof(row->value), "%s", words);
		row->b = mine;
		for (int k = 0; k < have->n; k++) {
			if (!memcmp(&have->all[k], &found[i], sizeof(found[i]))) {
				row->disabled = true;
				snprintf(row->value, sizeof(row->value), "already there");
			}
		}
	}
	if (n > LISTED) {
		snprintf(more, sizeof(more), "And %d more. Type part of a name to find one.", n - LISTED);
		sheet_add_text(sheet, more);
	} else if (!n) {
		sheet_add_text(sheet, "No layout is called that.");
	}
}

void sheet_build_inputs(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	bool admin = qoo_cursor_admin(by), afar = qoo_types_from_afar(by), any = false;
	bool mac = qoo_person_mac(server, by->who);
	struct qoo_device *kb = qoo_layout_keyboard(by), *device;
	struct qoo_layouts mine = {0};
	if (by->who->layouts[0]) {
		qoo_layouts_read(by->who->layouts, NULL, &mine);
	}
	if (!strncmp(sheet->inner, "mouse-", 6) && admin) {
		device = mouse_by_id(server, (uint32_t)strtoul(sheet->inner + 6, NULL, 10));
		if (device) {
			build_mouse(sheet, device);
			return;
		}
	} else if (!strcmp(sheet->inner, "mine") ? afar && mine.n < QOO_LAYOUTS :
			!strcmp(sheet->inner, "layouts") && admin && server->layouts.n < QOO_LAYOUTS) {
		bool own = sheet->inner[0] == 'm';
		build_list(sheet, server, own, own ? &mine : &server->layouts);
		return;
	}
	bool may_try = sheet_may_try(by);
	if (!strcmp(sheet->inner, "trying") && may_try && !server->locked) {
		sheet_build_trying(sheet, by);
		return;
	}
	sheet->inner[0] = '\0';
	if (may_try) {
		struct sheet_row *row = sheet_add_item(sheet, "trying", "Try your keys and mouse…", ACT_INPUT_OPEN);
		snprintf(row->ref, sizeof(row->ref), "trying");
		snprintf(row->value, sizeof(row->value), "See what arrives");
		row->b = 1; // (that is for whoever types elsewhere too)
	}
	if (afar) {
		sheet_add_header(sheet, "Your keyboard");
		add_layouts(sheet, &mine, kb && !qoo_keyboard_here(kb) ? kb : NULL, true);
		if (mine.n > 1) {
			next_words(sheet, server, by);
		} else if (mine.n) {
			sheet_add_text(sheet, "This is for what you type yourself. Remove it if the right letters "
				"come without it.");
		} else {
			sheet_add_text(sheet, "You type on another computer. If the wrong letters come, choose "
				"what is on your keys.");
		}
		if (!admin) {
			return;
		}
	}
	sheet_add_header(sheet, "Mice and touchpads");
	wl_list_for_each(device, &server->devices, link) {
		if (!qoo_mouse_settable(device)) {
			continue;
		}
		char id[48];
		any = true;
		snprintf(id, sizeof(id), "mouse-%u", device->id);
		char label[100];
		snprintf(label, sizeof(label), "%s…", qoo_device_called(device));
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_INPUT_OPEN);
		snprintf(row->ref, sizeof(row->ref), "%.39s", id);
		if (device->cursor) { // (which of two alike: by the colour of what it moves)
			row->swatch = true;
			memcpy(row->color, device->cursor->color, sizeof(row->color));
			snprintf(row->value, sizeof(row->value), "%s", qoo_cursor_called(device->cursor));
		}
	}
	if (!any) {
		sheet_add_text(sheet, "None is plugged in. A mouse on another computer is set there.");
	}

	sheet_add_header(sheet, "Keyboard");
	add_layouts(sheet, &server->layouts, kb && qoo_keyboard_here(kb) ? kb : NULL, false);
	if (server->layouts.n > 1) {
		next_words(sheet, server, by);
		add_option(sheet, "switch", "Also switch with", switch_kind, switches,
			mac ? switch_names_mac : switch_names, "");
	}
	char now[64];
	bool turns = !strcmp(qoo_keyboard_option(switch_kind, now, sizeof(now)), switches[SWITCH_CAPS]);
	struct sheet_row *row = add_option(sheet, "caps", "Caps Lock key", caps_kind, caps, caps_names, "");
	if (turns) {
		row->pick = -1;
		snprintf(row->value, sizeof(row->value), "Turns to the next layout");
	}
	add_option(sheet, "compose", "Compose key", compose_kind, composes,
		mac ? compose_names_mac : compose_names, "Press it, then ' and e for é");
	int rate, delay;
	qoo_repeat_chosen(&rate, &delay);
	add_number(sheet, "delay", "Repeat a key after", delay, delays, delay_names, "ms");
	add_number(sheet, "repeat", "How fast it repeats", rate, rates, rate_names, "a second");
	sheet_add_field(sheet, "try", "Try it here", "", "Hold a key down", ACT_KEYS_TYPED);
	sheet_add_text(sheet, "This is for the keyboards at this machine. Those of people who are "
		"elsewhere are as they are there.");
}

/* ---- what it does -------------------------------------------------------------------------- */

/* Is that theirs to do? (What is the machine's is an admin's, as the screens are.) */
bool sheet_inputs_may(struct qoo_cursor *by, int action, const struct sheet_row *row) {
	if (action < ACT_INPUT_BACK || action > ACT_LAYOUT_NEXT) {
		return false;
	}
	return qoo_cursor_admin(by) || action == ACT_LAYOUT_NEXT || (row->b && qoo_types_from_afar(by));
}

/* Their keyboard is at the next one. False: they have none to turn. */
bool qoo_layout_next(struct qoo_cursor *cursor) {
	struct qoo_device *kb = qoo_layout_keyboard(cursor);
	if (!kb || kb->layouts.n < 2) {
		return false;
	}
	qoo_layout_use(kb, (kb->layout + 1) % kb->layouts.n);
	return true;
}

static void leave_inner(struct qoo_sheet *sheet) {
	snprintf(sheet->left, sizeof(sheet->left), "%s", sheet->inner);
	sheet->inner[0] = sheet->find[0] = '\0';
	sheet->scroll = 0;
}

static void keys_set(struct qoo_server *server, const struct sheet_row *row) {
	char text[24], now[64];
	int cell = row->cell;
	if (!strcmp(row->id, "switch")) {
		/* (Caps Lock does one thing.) */
		if (cell == SWITCH_CAPS) qoo_keyboard_option_set(server, caps_kind, "");
		qoo_keyboard_option_set(server, switch_kind, switches[cell]);
	} else if (!strcmp(row->id, "caps")) {
		qoo_keyboard_option(switch_kind, now, sizeof(now));
		if (!strcmp(now, switches[SWITCH_CAPS])) qoo_keyboard_option_set(server, switch_kind, "");
		qoo_keyboard_option_set(server, caps_kind, caps[cell]);
	} else if (!strcmp(row->id, "compose")) {
		qoo_keyboard_option_set(server, compose_kind, composes[cell]);
	} else if (!strcmp(row->id, "delay")) {
		snprintf(text, sizeof(text), "%d", delays[cell]);
		qoo_setting_set(server, "keyboard_delay", text);
	} else if (!strcmp(row->id, "repeat")) {
		snprintf(text, sizeof(text), "%d", rates[cell]);
		qoo_setting_set(server, "keyboard_repeat", cell ? text : "off");
	}
}

/* One more, or one less, of what they or the machine have. */
static const char *layouts_set(struct qoo_cursor *by, const struct sheet_row *row, bool add) {
	struct qoo_layouts layouts = {0}, one;
	char words[QOO_LAYOUT_WORDS];
	if (!row->b) {
		layouts = by->server->layouts;
	} else if (by->who->layouts[0]) {
		qoo_layouts_read(by->who->layouts, NULL, &layouts);
	}
	if (add) {
		if (layouts.n == QOO_LAYOUTS || !qoo_layouts_read(row->ref, NULL, &one)) return NULL;
		layouts.all[layouts.n++] = one.all[0];
	} else {
		int at = (int)row->a;
		if (at >= layouts.n || strcmp(layouts.all[at].name, row->ref) || (!row->b && layouts.n < 2)) {
			return NULL; // (it has changed since this was drawn)
		}
		memmove(&layouts.all[at], &layouts.all[at + 1],
			(size_t)(layouts.n - at - 1) * sizeof(layouts.all[0]));
		layouts.n--;
	}
	qoo_layouts_words(&layouts, words, sizeof(words));
	if (row->b) {
		return qoo_layouts_of_person(by->who, layouts.n ? words : NULL);
	}
	qoo_layouts_choose(by->server, &layouts);
	return NULL;
}

void sheet_run_input(struct qoo_sheet *sheet, int action, const struct sheet_row *row) {
	struct qoo_cursor *by = sheet->launcher->cursor;
	struct qoo_server *server = by->server;
	struct qoo_device *device = mouse_by_id(server, row->a), *kb = qoo_layout_keyboard(by);
	const char *error = NULL;
	char words[64] = "";
	bool chose = row->cell >= 0 && row->cell < row->nchoices;
	switch (action) {
	case ACT_INPUT_BACK:
		leave_inner(sheet);
		break;
	case ACT_INPUT_OPEN:
		snprintf(sheet->inner, sizeof(sheet->inner), "%.23s", row->ref);
		sheet->find[0] = '\0';
		sheet->scroll = 0;
		break;
	case ACT_MOUSE_SET:
		if (row->check >= 0) {
			snprintf(words, sizeof(words), "%.63s", row->ref);
		} else if (chose && !strcmp(row->id, "click")) {
			snprintf(words, sizeof(words), "click %s", clicks[row->cell]);
		} else if (chose) {
			snprintf(words, sizeof(words), "%.12s %g", row->id, !strcmp(row->id, "speed") ?
				speeds[row->cell] : scrolls[row->cell]);
		}
		error = device ? qoo_mouse_set(device, words) : NULL;
		break;
	case ACT_MOUSE_FORGET:
		if (device) {
			qoo_device_say(device, "");
			qoo_mouse_came(device);
		}
		break;
	case ACT_KEYS_ADD:
		error = layouts_set(by, row, true);
		leave_inner(sheet);
		break;
	case ACT_KEYS_REMOVE:
		error = layouts_set(by, row, false);
		break;
	case ACT_KEYS_USE:
		if (kb && (int)row->a < kb->layouts.n && qoo_keyboard_here(kb) == !row->b) {
			qoo_layout_use(kb, (int)row->a);
		}
		break;
	case ACT_KEYS_SET:
		if (chose) keys_set(server, row);
		break;
	case ACT_KEYS_TYPED: // (what is in a field here is for nothing but to be read)
		break;
	case ACT_LAYOUT_NEXT:
		qoo_layout_next(by);
		break;
	}
	if (error) {
		qoo_notify_show(server, by, "That was not done", error);
	}
}

/* Where the keys are next: in the field of the list, or at what led there. */
void sheet_input_ran(struct qoo_launcher *launcher, int action, const struct sheet_row *row) {
	struct qoo_sheet *sheet = launcher->sheet;
	bool back = action == ACT_INPUT_BACK || action == ACT_KEYS_ADD;
	const char *to = action == ACT_INPUT_OPEN ? sheet->trying || (sheet->inner[0] == 'm' &&
		sheet->inner[1] == 'o') ? "" : "find" : !strcmp(sheet->left, "layouts") ? "layout-add" :
		!strcmp(sheet->left, "mine") ? "mine-add" : sheet->left;
	int width, height, at = -1;
	if (!back && action != ACT_INPUT_OPEN) {
		return;
	}
	(void)row;
	sheet_layout(launcher, &width, &height);
	for (int i = 0; i < sheet->nrows && at < 0; i++) {
		/* (Of a mouse, the first thing there is to set. Where keys are tried, nothing.) */
		if (to[0] ? !strcmp(sheet->rows[i].id, to) : i && sheet_row_selectable(&sheet->rows[i])) {
			at = i;
		}
	}
	if (at >= 0) {
		sheet->selected = at;
		sheet->rows[at].cell = -1;
		sheet_show(launcher, at);
	}
}

/* A key, in the list of all layouts. True: it was for the name that is looked for. */
bool sheet_inputs_key(struct qoo_launcher *launcher, bool field, xkb_keysym_t sym,
		const char *text) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (sheet->nrows < 3 || sheet->rows[2].action != ACT_KEYS_TYPED ||
			!qoo_field_find(launcher, sheet->find, sizeof(sheet->find), field, sym, text)) {
		return false;
	}
	sheet->selected = 2;
	if (launcher->field.changed) {
		sheet->scroll = 0;
		sheet_rebuild(launcher);
		sheet->selected = 2;
	} else {
		sheet_show(launcher, 2);
	}
	qoo_sheet_render(launcher);
	return true;
}
