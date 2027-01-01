/*
 * Try your keys and mouse, a page in Settings (inputs.c has the row that opens it).
 *
 * It says which keys arrive here, in the words of qoo's own shortcuts, and which device each
 * came from, and the same of the mouse. That is for when a shortcut does nothing: around a
 * virtual machine is another computer that may have kept it, and the mouse that moves may not
 * be the one that clicks.
 *
 * It is about the hands of whoever has opened it, and it is for their eyes. Only keys that
 * would have gone to this very sheet are looked at, and only while the page is open; what it
 * knows is gone with the page, and the lock closes that. Nothing is written down, no picture
 * for somebody else has it, and the control socket is told of no key (sheet.c).
 *
 * Meanwhile the keys do nothing else. Trying Super+Q is not to close the window behind this,
 * and Super+Space would take away the page that is to say so. Escape goes back whatever else is
 * down, for a key that is stuck is one of the things to find here. The mouse does what it always
 * does.
 */
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "sheet.h"

enum {
	SHIFT = WLR_MODIFIER_SHIFT, CTRL = WLR_MODIFIER_CTRL, ALT = WLR_MODIFIER_ALT,
	SUPER = WLR_MODIFIER_LOGO, RIGHT_ALT = WLR_MODIFIER_MOD5,
	CHORD = CTRL | ALT | SUPER, ALL = CHORD | SHIFT | RIGHT_ALT,
};

struct from {
	uint32_t device; // 0: none yet
	char name[100];
	const char *where;
};

struct qoo_trying {
	char key[80], does[120];
	char button[32];
	uint32_t code; // of that button
	struct from keys, moved, pressed;
};

static int open_pages; // (with none, a key or a movement costs one look at this)

/* ---- in words -------------------------------------------------------------- */

static uint32_t modifier(xkb_keysym_t sym) {
	switch (sym) {
	case XKB_KEY_Shift_L: case XKB_KEY_Shift_R: return SHIFT;
	case XKB_KEY_Control_L: case XKB_KEY_Control_R: return CTRL;
	case XKB_KEY_Alt_L: case XKB_KEY_Alt_R: case XKB_KEY_Meta_L: case XKB_KEY_Meta_R: return ALT;
	case XKB_KEY_Super_L: case XKB_KEY_Super_R: return SUPER;
	case XKB_KEY_ISO_Level3_Shift: return RIGHT_ALT;
	default: return 0;
	}
}

static void add(char *text, size_t size, const char *word) {
	size_t length = strlen(text);
	snprintf(text + length, size - length, "%s+", word);
}

/* What is held, as the list of shortcuts has it, with a + after each: Mod before the others,
 * but for all three together; on a Mac's keyboard as they are on that. */
static void held_words(struct qoo_server *server, bool mac, uint32_t mods, char *text, size_t size) {
	static const struct { uint32_t mod; const char *word, *mac; } words[] = {
		{CTRL, "Ctrl", "Ctrl"}, {ALT, "Alt", "Option"}, {SUPER, "Super", "Cmd"},
		{RIGHT_ALT, "Right Alt", "Right Option"}, {SHIFT, "Shift", "Shift"},
	};
	uint32_t first = mac || (mods & CHORD) == CHORD ? 0 : mods & server->mod;
	text[0] = '\0';
	for (int round = 0; round < 2; round++) {
		for (size_t i = 0; i < sizeof(words) / sizeof(words[0]); i++) {
			if (words[i].mod & (round ? mods & ~first : first)) {
				add(text, size, mac ? words[i].mac : words[i].word);
			}
		}
	}
}

static const struct { xkb_keysym_t sym; const char *name; } names[] = {
	{XKB_KEY_Return, "Enter"}, {XKB_KEY_space, "Space"}, {XKB_KEY_BackSpace, "Backspace"},
	{XKB_KEY_Page_Up, "Page Up"}, {XKB_KEY_Page_Down, "Page Down"},
	{XKB_KEY_plus, "Plus"}, {XKB_KEY_minus, "Minus"},
	{XKB_KEY_ISO_Next_Group, "Next layout"}, {XKB_KEY_Multi_key, "Compose"},
	{XKB_KEY_XF86AudioRaiseVolume, "Volume up"}, {XKB_KEY_XF86AudioLowerVolume, "Volume down"},
	{XKB_KEY_XF86AudioMute, "Mute"}, {XKB_KEY_XF86AudioMicMute, "Microphone"},
	{XKB_KEY_XF86AudioPlay, "Play"}, {XKB_KEY_XF86AudioPause, "Play"},
	{XKB_KEY_XF86AudioNext, "Next"}, {XKB_KEY_XF86AudioPrev, "Previous"},
	{XKB_KEY_XF86MonBrightnessUp, "Brightness up"},
	{XKB_KEY_XF86MonBrightnessDown, "Brightness down"},
	{XKB_KEY_XF86LaunchA, "Mission Control"},
};

static bool keypad(xkb_keysym_t sym) {
	return sym >= XKB_KEY_KP_Space && sym <= XKB_KEY_KP_Equal;
}

/* A key by itself. With Ctrl, Alt or Super it is what a shortcut goes by, whatever the keyboard
 * writes with (keys.c). */
static void key_word(struct wlr_keyboard *kb, uint32_t keycode, bool chord, char *text, size_t size) {
	xkb_keycode_t code = keycode + 8;
	xkb_keysym_t sym = qoo_key_sym(kb, keycode);
	xkb_layout_index_t layout = xkb_state_key_get_layout(kb->xkb_state, code);
	int digit = chord ? qoo_key_digit(kb, keycode) : -1;
	const xkb_keysym_t *syms;
	if (!chord && layout != XKB_LAYOUT_INVALID &&
			xkb_keymap_key_get_syms_by_level(kb->keymap, code, layout, 0, &syms) > 0) {
		sym = syms[0];
	}
	if (keypad(sym)) { // (what it is now goes by Num Lock)
		sym = xkb_state_key_get_one_sym(kb->xkb_state, code);
	}
	const char *before = keypad(sym) ? "Keypad " : "";
	if (digit >= 0) {
		snprintf(text, size, "%d", digit);
		return;
	}
	for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
		if (names[i].sym == sym) {
			snprintf(text, size, "%s", names[i].name);
			return;
		}
	}
	char name[64] = "";
	if (sym == XKB_KEY_NoSymbol) {
		snprintf(text, size, "Key %u", keycode); // (it has arrived, and nobody has named it)
	} else if (xkb_keysym_to_utf8(xkb_keysym_to_upper(sym), name, sizeof(name)) > 1 &&
			(unsigned char)name[0] > ' ' && name[0] != 0x7f) {
		snprintf(text, size, "%s%.16s", before, name);
	} else {
		xkb_keysym_get_name(sym, name, sizeof(name));
		for (char *p = name; *p; p++) {
			*p = *p == '_' ? ' ' : *p;
		}
		snprintf(text, size, "%s%.40s", before, name + (!strncmp(name, "XF86", 4) ? 4 :
			!strncmp(name, "KP ", 3) ? 3 : 0));
	}
}

/* ---- what a shortcut is for ------------------------------------------------- */

static bool is(const char *text, size_t n, const char *word) {
	return n == strlen(word) && !strncmp(text, word, n);
}

/* Is that key what the list has after the last +? ("Left / Right", "1…9", "Volume keys") */
static bool among(const char *list, const char *key) {
	bool arrow = !strcmp(key, "Left") || !strcmp(key, "Right") || !strcmp(key, "Up") ||
		!strcmp(key, "Down"), digit = key[0] >= '1' && key[0] <= '9' && !key[1];
	for (const char *p = list; *p;) {
		const char *end = strstr(p, " / ");
		size_t n = end ? (size_t)(end - p) : strlen(p);
		const char *of = memchr(p, ' ', n); // ("Volume keys": up and down)
		size_t word = of ? (size_t)(of - p) : 0;
		if (is(p, n, key) || (digit && is(p, n, "1…9")) || (arrow && is(p, n, "Arrow")) ||
				(!strcmp(key, "=") && is(p, n, "Plus")) || // (the same key)
				(word && !strncmp(of, " key", 4) && strcspn(key, " ") == word &&
				!strncmp(p, key, word))) {
			return true;
		}
		p += n + (end ? 3 : 0);
	}
	return false;
}

static const struct qoo_shortcut *listed(const struct qoo_shortcut *all, int n, const char *held,
		const char *key) {
	const struct qoo_shortcut *other = NULL;
	for (int i = 0; i < n; i++) {
		const char *plus = strrchr(all[i].keys, '+');
		size_t before = plus ? (size_t)(plus + 1 - all[i].keys) : 0;
		if (before == strlen(held) && !strncmp(all[i].keys, held, before) &&
				among(all[i].keys + before, key)) {
			if (all[i].now) {
				return &all[i];
			}
			other = other ? other : &all[i];
		}
	}
	return other;
}

/* A second way to one of them, which the list leaves out: said as the first (input.c and
 * mackeys.c). */
static bool second_way(struct qoo_server *server, bool mac, uint32_t *mods, char *key, size_t size) {
	uint32_t held = *mods & CHORD, shift = *mods & SHIFT, mod = mac ? SUPER : server->mod;
	bool tab = !strcmp(key, "Tab");
	if (!held && !shift && !strcmp(key, "Print")) {
		*mods = mod | SHIFT;
		snprintf(key, size, "%s", mac ? "4" : "S");
	} else if (!held && !strcmp(key, "Mission Control")) {
		*mods = mac ? CTRL : mod;
		snprintf(key, size, "%s", mac ? "Up" : "W");
	} else if (tab && held == ALT && mod != ALT) {
		*mods = mod;
	} else if (shift && (tab || !strcmp(key, "`") || !strcmp(key, "="))) {
		*mods = held; // (backwards, or the + that is over the =)
	} else if (mac && held == (CTRL | ALT)) {
		*mods = !strcmp(key, "Space") ? CTRL | SUPER | SHIFT : CTRL | shift;
	} else {
		return false;
	}
	return true;
}

/* (Of what a program presses nothing is said to somebody with a Mac's shortcuts: it has the
 * others, and what is in the list for them is not for it.) */
static void say_does(struct qoo_trying *now, struct qoo_cursor *by, bool mac, uint32_t mods,
		const char *pressed) {
	struct qoo_shortcut all[QOO_SHORTCUTS];
	const struct qoo_shortcut *found = NULL;
	char held[64], key[64];
	int n = qoo_shortcuts_all(by, all);
	snprintf(key, sizeof(key), "%s", pressed);
	now->does[0] = '\0';
	if (mac != qoo_mac_words(by->server, by)) {
		return;
	}
	do {
		held_words(by->server, mac, mods, held, sizeof(held));
		found = listed(all, n, held, key);
	} while (!found && second_way(by->server, mac, &mods, key, sizeof(key)));
	if (found) {
		/* (Settings is what they are in here: "this window" would be that.) */
		snprintf(now->does, sizeof(now->does), "%s%s", found->elsewhere ? found->elsewhere :
			found->action, found->now ? "" : "  ·  not possible just now");
	} else {
		/* (Some have more than one way, and not each of those is in it: this much is true.) */
		snprintf(now->does, sizeof(now->does), "Not in the list of qoo’s shortcuts");
	}
}

/* ---- what arrives ------------------------------------------------------------ */

static struct qoo_sheet *page_of(const struct qoo_cursor *cursor) {
	struct qoo_sheet *sheet = cursor && cursor->launcher ? cursor->launcher->sheet : NULL;
	return sheet && sheet->trying ? sheet : NULL;
}

/* (Copied: it can be unplugged while its name is here to be read.) */
static void came_from(struct from *from, struct qoo_device *device) {
	bool program = device->synthetic || (device->by && !device->plug);
	from->device = device->id;
	from->where = qoo_device_where(device);
	snprintf(from->name, sizeof(from->name), "%s", !program ? qoo_device_called(device) :
		device->kind == QOO_DEVICE_KEYBOARD ? "a program’s keyboard" : "a program’s mouse");
}

/* A key, pressed or let go of, on its way to the sheet of `by`. True: it is for this, and
 * nothing else is to hear of it. */
bool qoo_trying_key(struct qoo_device *device, struct qoo_cursor *by, uint32_t keycode, bool pressed) {
	struct qoo_sheet *sheet = open_pages ? page_of(by) : NULL;
	if (!sheet || by->server->locked) { // (no sheet is open then: and this is where a password is typed)
		return false;
	} else if (!pressed) {
		sheet_catch_up(sheet); // (what is held has changed)
		return false;
	}
	/* (Here, too, it is no longer all by a hand at this machine if somebody else presses one; and
	 * whatever row they had gone to, they go to it anew: see launcher_apply and qoo_sheet_key.) */
	sheet->launcher->by_hand = sheet->launcher->by_hand && qoo_hand(by);
	sheet->picked_by = 0;
	struct wlr_keyboard *kb = device->keyboard;
	struct qoo_trying *now = sheet->trying;
	const xkb_keysym_t *syms;
	int nsyms = xkb_state_key_get_syms(kb->xkb_state, keycode + 8, &syms);
	for (int i = 0; i < nsyms; i++) {
		if (syms[i] >= XKB_KEY_XF86Switch_VT_1 && syms[i] <= XKB_KEY_XF86Switch_VT_12) {
			return false; // (to another terminal: that must work no matter what)
		}
	}
	xkb_keysym_t sym = qoo_key_sym(kb, keycode);
	if (sym == XKB_KEY_Escape) {
		sheet_run(sheet->launcher, ACT_INPUT_BACK, &sheet->rows[0]);
		return true;
	}
	bool mac = qoo_mac_keyboard(device);
	uint32_t self = modifier(sym), mods = (wlr_keyboard_get_modifiers(kb) & ALL) | self;
	char key[64] = "";
	held_words(by->server, mac, mods, now->key, sizeof(now->key));
	if (self) {
		now->key[strlen(now->key) - 1] = '\0';
		snprintf(now->does, sizeof(now->does), "Press a key with it");
	} else {
		key_word(kb, keycode, mods & CHORD, key, sizeof(key));
		size_t length = strlen(now->key);
		snprintf(now->key + length, sizeof(now->key) - length, "%s", key);
		say_does(now, by, mac, mods, key);
	}
	came_from(&now->keys, device);
	sheet->selected = -1; // (Enter would not do what a row that is lit says)
	sheet_catch_up(sheet);
	return true;
}

/* A mouse has moved (0), or has had that button pressed. */
void qoo_trying_mouse(struct qoo_device *device, uint32_t button) {
	if (!open_pages || !device || !device->cursor) {
		return;
	}
	struct qoo_sheet *sheet = page_of(device->cursor);
	sheet = sheet ? sheet : page_of(qoo_visit_typing(device->cursor));
	struct from *from = !sheet ? NULL : button ? &sheet->trying->pressed : &sheet->trying->moved;
	if (!from || (from->device == device->id && (!button || button == sheet->trying->code))) {
		return; // (as it says already)
	}
	came_from(from, device);
	if (button) {
		static const char *const buttons[] = {"Left button", "Right button", "Middle button",
			"Back button", "Forward button"};
		uint32_t n = button - BTN_LEFT;
		sheet->trying->code = button;
		if (n < sizeof(buttons) / sizeof(buttons[0])) {
			snprintf(sheet->trying->button, sizeof(sheet->trying->button), "%s", buttons[n]);
		} else {
			snprintf(sheet->trying->button, sizeof(sheet->trying->button), "Button %u", n + 1);
		}
	}
	sheet_catch_up(sheet);
}

/* ---- the page ----------------------------------------------------------------- */

/* Not for what a program has in its hands: it knows what it presses. (And a guest's keys are for
 * the app they are in. qoo does not look at those.) */
bool sheet_may_try(struct qoo_cursor *by) {
	return !by->who->agent && !qoo_lent(by) && (!by->guest || by->own) &&
		(qoo_cursor_admin(by) || qoo_types_from_afar(by));
}

/* Only to be read: its name, and what there is to say of it under that. */
static void add_told(struct qoo_sheet *sheet, const char *id, const char *label, const char *says) {
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, id, label, ACT_NONE, none);
	row->disabled = row->untold = true;
	snprintf(row->value, sizeof(row->value), "%s", says);
}

static void add_from(struct qoo_sheet *sheet, const char *id, const char *how, const struct from *from,
		const char *first, const char *says) {
	char label[160];
	snprintf(label, sizeof(label), "%s %s", how, from->name);
	add_told(sheet, id, from->device ? label : first, from->device ? from->where : says);
}

/* (Worked out anew each time and kept nowhere. What is down that nobody presses is stuck.) */
static void add_held(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	const struct qoo_device *device = by->last_keyboard;
	struct wlr_keyboard *kb = device ? device->keyboard : NULL;
	char text[200] = "", key[64];
	for (size_t i = 0; kb && kb->xkb_state && i < kb->num_keycodes; i++) {
		uint32_t mod = modifier(qoo_key_sym(kb, kb->keycodes[i]));
		if (mod) {
			held_words(by->server, qoo_mac_keyboard(device), mod, key, sizeof(key));
			key[strlen(key) - 1] = '\0';
		} else {
			key_word(kb, kb->keycodes[i], false, key, sizeof(key));
		}
		size_t length = strlen(text);
		snprintf(text + length, sizeof(text) - length, "%s%s", length ? ", " : "Held down: ", key);
	}
	add_told(sheet, "try-held", text[0] ? text : "Nothing is held down", "");
}

void sheet_build_trying(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	if (!sheet->trying && (sheet->trying = calloc(1, sizeof(*sheet->trying)))) {
		open_pages++;
		/* (One that is down yet, in a text field say, is not to go on repeating in here.) */
		wl_event_source_timer_update(sheet->launcher->repeat_timer, 0);
	}
	static const struct qoo_trying nothing;
	const struct qoo_trying *now = sheet->trying ? sheet->trying : &nothing;
	sheet_add_item(sheet, "input-back", "‹  All mice and keyboards", ACT_INPUT_BACK)->b = 1;
	sheet_add_header(sheet, "Try your keys and mouse");
	sheet_add_text(sheet, "Press a key or a shortcut, move the mouse and click. This shows what "
		"arrives, and from where. Your keys do nothing else meanwhile. Escape goes back.");
	add_told(sheet, "try-key", now->key[0] ? now->key : "Press a key", now->key[0] ? now->does :
		"One, or several together");
	add_held(sheet, by);
	add_from(sheet, "try-keyboard", "Typed on", &now->keys, "Which keyboard it is",
		"Comes here with the first key");
	sheet_add_sep(sheet);
	add_from(sheet, "try-moved", "Moved by", &now->moved, "Move the mouse", "To see which one it is");
	char how[48];
	snprintf(how, sizeof(how), "%s of", now->button);
	add_from(sheet, "try-pressed", how, &now->pressed, "Click here", "To see which one that is");
}

/* The page is left, or not for them any more. */
void sheet_trying_end(struct qoo_sheet *sheet) {
	if (sheet->trying) {
		open_pages--;
		free(sheet->trying);
		sheet->trying = NULL;
	}
}
