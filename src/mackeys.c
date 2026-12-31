/*
 * A Mac's shortcuts, for whoever has them in their hands: Command does in an app what
 * Ctrl does here, also in a terminal, and qoo's own are where macOS has them.
 *
 * It is each person's own choice, and a matter of their keyboard. What a program types as
 * its cursor (the control socket) means what it says, whatever its person has chosen.
 *
 * Nothing here holds on to anything: which key an app was told instead of the one that is
 * down is kept with the keyboard (input.c), and whether it was told of Ctrl's instead of
 * Command with the app (cseat.c).
 */
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "qoo.h"

enum {
	SHIFT = WLR_MODIFIER_SHIFT, CTRL = WLR_MODIFIER_CTRL, ALT = WLR_MODIFIER_ALT,
	CMD = WLR_MODIFIER_LOGO, ALL = SHIFT | CTRL | ALT | CMD,
};

/* ---- who has them ---------------------------------------------------------- */

bool qoo_person_mac(struct qoo_server *server, const struct qoo_person *who) {
	enum qoo_shortcut_style style = who ? who->shortcuts : QOO_SHORTCUTS_UNSAID;
	if (style == QOO_SHORTCUTS_UNSAID) {
		const char *all = getenv("QOO_SHORTCUTS");
		return all && !strcasecmp(all, "mac");
	}
	return style == QOO_SHORTCUTS_MAC;
}

/* Is that keyboard one of those? */
bool qoo_mac_keyboard(const struct qoo_device *device) {
	return device && !device->synthetic &&
		qoo_person_mac(device->server, device->cursor ? device->cursor->who : NULL);
}

/* Is that key Command, there? No app hears of it (but of Ctrl's: qoo_command_as). */
bool qoo_mac_command(const struct qoo_device *device, uint32_t keycode) {
	xkb_keysym_t sym = qoo_mac_keyboard(device) ? qoo_key_sym(device->keyboard, keycode) :
		XKB_KEY_NoSymbol;
	return sym == XKB_KEY_Super_L || sym == XKB_KEY_Super_R;
}

/* In what is written for them to read. (NULL: on the main screen, for all who are there. If
 * they differ it is what people start with.) */
bool qoo_mac_words(struct qoo_server *server, struct qoo_cursor *cursor) {
	if (cursor) {
		return !cursor->who->agent && qoo_person_mac(server, cursor->who);
	}
	int those = 0, macs = 0;
	struct qoo_cursor *c;
	wl_list_for_each(c, &server->cursors, link) {
		if (!c->own && !c->who->agent) {
			those++;
			macs += qoo_person_mac(server, c->who);
		}
	}
	return those && (!macs || macs == those) ? macs > 0 : qoo_person_mac(server, NULL);
}

/* What goes before the key in most of qoo's own, */
const char *qoo_chord_mod(struct qoo_server *server, struct qoo_cursor *cursor) {
	return qoo_mac_words(server, cursor) ? "Ctrl+Cmd" :
		server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super";
}

/* in those for desktops, */
const char *qoo_chord_desktop(struct qoo_server *server, struct qoo_cursor *cursor) {
	return qoo_mac_words(server, cursor) ? "Ctrl" :
		server->mod == WLR_MODIFIER_ALT ? "Alt+Ctrl" : "Super+Ctrl";
}

/* and before the number of the cursor that is to have this keyboard. */
const char *qoo_chord_send(struct qoo_server *server, struct qoo_cursor *cursor, bool make) {
	return qoo_mac_words(server, cursor) ? "Ctrl+Option+Cmd" : make ? "Ctrl+Alt+Super" :
		server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super";
}

static const char *const styles[] = {
	[QOO_SHORTCUTS_UNSAID] = "default", [QOO_SHORTCUTS_QOO] = "qoo", [QOO_SHORTCUTS_MAC] = "mac",
};

const char *qoo_shortcut_style_name(enum qoo_shortcut_style style) {
	return styles[style];
}

int qoo_shortcut_style_by_name(const char *name) {
	for (int i = 0; i < (int)(sizeof(styles) / sizeof(styles[0])); i++) {
		if (!strcasecmp(name, styles[i])) {
			return i;
		}
	}
	return -1;
}

/* Of those who are known for longer than they are here: "c:1=mac|n:Alex=qoo". */
void qoo_shortcut_styles_save(struct qoo_server *server) {
	char *text = NULL;
	size_t size;
	FILE *out = open_memstream(&text, &size);
	if (!out) {
		return;
	}
	bool any = false;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if ((who->seat || who->stays) && who->shortcuts) {
			fputs(any ? "|" : "", out);
			qoo_person_key(out, who);
			fprintf(out, "=%s", styles[who->shortcuts]);
			any = true;
		}
	}
	const char *saved = qoo_setting_get(server, "shortcut_styles");
	if (fclose(out) == 0 && text && strcmp(saved ? saved : "", text)) {
		qoo_setting_set(server, "shortcut_styles", any ? text : NULL);
	}
	free(text);
}

void qoo_shortcut_styles_load(struct qoo_server *server) {
	const char *saved = qoo_setting_get(server, "shortcut_styles");
	char *copy = saved ? strdup(saved) : NULL, *rest = copy, *of;
	while ((of = strsep(&rest, "|"))) {
		char *name = strchr(of, '=');
		if (!name) {
			continue;
		}
		*name++ = '\0';
		struct qoo_person *who = qoo_person_of_key(server, of);
		int style = qoo_shortcut_style_by_name(name);
		if (who && style >= 0) {
			who->shortcuts = (enum qoo_shortcut_style)style;
		}
	}
	free(copy);
}

void qoo_person_shortcuts(struct qoo_person *who, enum qoo_shortcut_style style) {
	who->shortcuts = style;
	qoo_shortcut_styles_save(who->server);
	qoo_panel_update(who->server);
}

/* ---- what they are in ------------------------------------------------------- */

enum app {
	APP_ANY,
	APP_BROWSER,
	APP_TERMINAL, // from here on they are terminals; this one is most of them
	APP_FOOT, APP_GHOSTTY, APP_KITTY, APP_ALACRITTY,
	APP_WEZTERM,  // it has a Mac's shortcuts itself
};

static const struct {
	const char *id;
	enum app app;
} apps[] = {
	{"foot", APP_FOOT}, {"footclient", APP_FOOT},
	{"com.mitchellh.ghostty", APP_GHOSTTY}, {"com.mitchellh.ghostty-debug", APP_GHOSTTY},
	{"ghostty", APP_GHOSTTY},
	{"kitty", APP_KITTY}, {"alacritty", APP_ALACRITTY}, {"org.wezfurlong.wezterm", APP_WEZTERM},
	{"org.gnome.terminal", APP_TERMINAL}, {"gnome-terminal", APP_TERMINAL},
	{"gnome-terminal-server", APP_TERMINAL}, {"org.gnome.ptyxis", APP_TERMINAL},
	{"org.gnome.ptyxis.devel", APP_TERMINAL}, {"org.gnome.console", APP_TERMINAL},
	{"kgx", APP_TERMINAL}, {"org.kde.konsole", APP_TERMINAL}, {"konsole", APP_TERMINAL},
	{"org.kde.yakuake", APP_TERMINAL}, {"yakuake", APP_TERMINAL},
	{"xfce4-terminal", APP_TERMINAL}, {"mate-terminal", APP_TERMINAL},
	{"lxterminal", APP_TERMINAL}, {"qterminal", APP_TERMINAL}, {"terminator", APP_TERMINAL},
	{"com.gexperts.tilix", APP_TERMINAL}, {"tilix", APP_TERMINAL}, {"guake", APP_TERMINAL},
	{"com.raggesilver.blackbox", APP_TERMINAL}, {"com.system76.cosmicterm", APP_TERMINAL},
	{"io.elementary.terminal", APP_TERMINAL}, {"deepin-terminal", APP_TERMINAL},
	{"terminology", APP_TERMINAL}, {"org.contourterminal.contour", APP_TERMINAL},
	{"contour", APP_TERMINAL}, {"rio", APP_TERMINAL}, {"dev.warp.warp", APP_TERMINAL},
	{"st", APP_TERMINAL}, {"st-256color", APP_TERMINAL}, {"xterm", APP_TERMINAL},
	{"firefox", APP_BROWSER}, {"firefox-esr", APP_BROWSER}, {"org.mozilla.firefox", APP_BROWSER},
	{"firefox-developer-edition", APP_BROWSER}, {"librewolf", APP_BROWSER},
	{"io.gitlab.librewolf-community", APP_BROWSER}, {"waterfox", APP_BROWSER},
	{"zen", APP_BROWSER}, {"app.zen_browser.zen", APP_BROWSER}, {"floorp", APP_BROWSER},
	{"chromium", APP_BROWSER}, {"chromium-browser", APP_BROWSER},
	{"org.chromium.chromium", APP_BROWSER}, {"google-chrome", APP_BROWSER},
	{"google-chrome-beta", APP_BROWSER}, {"google-chrome-unstable", APP_BROWSER},
	{"com.google.chrome", APP_BROWSER}, {"brave-browser", APP_BROWSER},
	{"com.brave.browser", APP_BROWSER}, {"microsoft-edge", APP_BROWSER},
	{"com.microsoft.edge", APP_BROWSER}, {"vivaldi", APP_BROWSER},
	{"vivaldi-stable", APP_BROWSER}, {"opera", APP_BROWSER}, {"lmnop", APP_BROWSER},
	{"org.gnome.epiphany", APP_BROWSER}, {"org.kde.falkon", APP_BROWSER},
};

/* (Those in `terminals = ...` come first: somebody knows better.) */
static enum app app_of(struct qoo_cursor *cursor) {
	const char *id = cursor->focus && !cursor->layer_focus && !cursor->focus->widget ?
		cursor->focus->xdg_toplevel->app_id : NULL;
	if (!id || !id[0]) {
		return APP_ANY;
	}
	const char *more = getenv("QOO_TERMINALS");
	size_t length = strlen(id);
	for (const char *p = more; p && *p;) {
		size_t n = strcspn(p, " ,\t");
		if (n == length && !strncasecmp(p, id, n)) {
			return APP_TERMINAL;
		}
		p += n + (p[n] != '\0');
	}
	for (size_t i = 0; i < sizeof(apps) / sizeof(apps[0]); i++) {
		if (!strcasecmp(id, apps[i].id)) {
			return apps[i].app;
		}
	}
	return APP_ANY;
}

/* ---- what an app is told ------------------------------------------------------ */

/* With Command down and no key: Ctrl, so that a click or the wheel is what it is on a Mac
 * (a link in a new tab, the size of the letters). Not if Control is down as well. */
static uint32_t held_for_app(uint32_t held) {
	return (held & CMD) && !(held & CTRL) ? (held & ~(uint32_t)CMD) | CTRL : held;
}

/* What a terminal has for a chord with Command: ANY of them, or that one before it. `as` 0:
 * nothing. It has no Ctrl+letter to give: that is for what runs in it. */
#define ANY_SHIFT 1
static const struct {
	enum app app;
	xkb_keysym_t sym;
	uint32_t with; // SHIFT, or 0; ANY_SHIFT here: either
	xkb_keysym_t as;
	uint32_t mods;
} in_terminals[] = {
	{APP_FOOT, XKB_KEY_f, 0, XKB_KEY_r, CTRL | SHIFT},
	{APP_FOOT, XKB_KEY_t, 0, XKB_KEY_n, CTRL | SHIFT}, // (it has no tabs)
	{APP_FOOT, XKB_KEY_a, 0, 0, 0},
	{APP_FOOT, XKB_KEY_Up, 0, XKB_KEY_z, CTRL | SHIFT}, // the command before this one
	{APP_FOOT, XKB_KEY_Down, 0, XKB_KEY_x, CTRL | SHIFT},
	/* (Its Ctrl+Shift+C goes to what runs in it when nothing is selected.) */
	{APP_GHOSTTY, XKB_KEY_c, 0, XKB_KEY_Insert, CTRL},
	{APP_GHOSTTY, XKB_KEY_d, 0, XKB_KEY_o, CTRL | SHIFT}, // split
	{APP_GHOSTTY, XKB_KEY_d, SHIFT, XKB_KEY_e, CTRL | SHIFT},
	{APP_GHOSTTY, XKB_KEY_bracketleft, 0, XKB_KEY_bracketleft, CTRL | CMD},
	{APP_GHOSTTY, XKB_KEY_bracketright, 0, XKB_KEY_bracketright, CTRL | CMD},
	{APP_GHOSTTY, XKB_KEY_p, SHIFT, XKB_KEY_p, CTRL | SHIFT},
	{APP_GHOSTTY, XKB_KEY_Up, 0, XKB_KEY_Up, CTRL | SHIFT},
	{APP_GHOSTTY, XKB_KEY_Down, 0, XKB_KEY_Down, CTRL | SHIFT},
	{APP_GHOSTTY, XKB_KEY_Return, 0, XKB_KEY_Return, CTRL},
	{APP_GHOSTTY, XKB_KEY_Return, SHIFT, XKB_KEY_Return, CTRL | SHIFT},
	{APP_KITTY, XKB_KEY_f, 0, 0, 0},
	{APP_KITTY, XKB_KEY_a, 0, 0, 0},
	{APP_KITTY, XKB_KEY_equal, ANY_SHIFT, XKB_KEY_equal, CTRL | SHIFT},
	{APP_KITTY, XKB_KEY_plus, ANY_SHIFT, XKB_KEY_plus, CTRL | SHIFT},
	{APP_KITTY, XKB_KEY_minus, ANY_SHIFT, XKB_KEY_minus, CTRL | SHIFT},
	{APP_KITTY, XKB_KEY_0, 0, XKB_KEY_BackSpace, CTRL | SHIFT},
	{APP_KITTY, XKB_KEY_Up, 0, XKB_KEY_z, CTRL | SHIFT},
	{APP_KITTY, XKB_KEY_Down, 0, XKB_KEY_x, CTRL | SHIFT},
	{APP_ALACRITTY, XKB_KEY_a, 0, 0, 0},
	{APP_ANY, XKB_KEY_c, 0, XKB_KEY_c, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_v, 0, XKB_KEY_v, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_t, 0, XKB_KEY_t, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_n, 0, XKB_KEY_n, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_w, 0, XKB_KEY_w, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_f, 0, XKB_KEY_f, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_a, 0, XKB_KEY_a, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_k, 0, XKB_KEY_l, CTRL}, // an empty screen
	{APP_ANY, XKB_KEY_equal, 0, XKB_KEY_equal, CTRL},
	{APP_ANY, XKB_KEY_equal, SHIFT, XKB_KEY_equal, CTRL | SHIFT},
	{APP_ANY, XKB_KEY_plus, 0, XKB_KEY_plus, CTRL},
	{APP_ANY, XKB_KEY_minus, 0, XKB_KEY_minus, CTRL},
	{APP_ANY, XKB_KEY_0, 0, XKB_KEY_0, CTRL},
	{APP_ANY, XKB_KEY_BackSpace, 0, XKB_KEY_u, CTRL}, // what was typed up to here
	{APP_ANY, XKB_KEY_Home, 0, XKB_KEY_Home, SHIFT}, // all the way up, and down
	{APP_ANY, XKB_KEY_End, 0, XKB_KEY_End, SHIFT},
	{APP_ANY, XKB_KEY_Page_Up, 0, XKB_KEY_Page_Up, SHIFT},
	{APP_ANY, XKB_KEY_Page_Down, 0, XKB_KEY_Page_Down, SHIFT},
};

/* The key that a shortcut would call that. 0: this keyboard has none. */
static uint32_t code_of(struct wlr_keyboard *kb, xkb_keysym_t sym) {
	switch (sym) {
	case XKB_KEY_Return: return KEY_ENTER;
	case XKB_KEY_BackSpace: return KEY_BACKSPACE;
	case XKB_KEY_Insert: return KEY_INSERT;
	case XKB_KEY_Home: return KEY_HOME;
	case XKB_KEY_End: return KEY_END;
	case XKB_KEY_Page_Up: return KEY_PAGEUP;
	case XKB_KEY_Page_Down: return KEY_PAGEDOWN;
	case XKB_KEY_Left: return KEY_LEFT;
	case XKB_KEY_Right: return KEY_RIGHT;
	case XKB_KEY_Up: return KEY_UP;
	case XKB_KEY_Down: return KEY_DOWN;
	default: break;
	}
	for (uint32_t code = KEY_1; code < KEY_SPACE; code++) {
		if (qoo_key_sym(kb, code) == sym) {
			return code;
		}
	}
	return 0;
}

static bool modifier(xkb_keysym_t sym) {
	return (sym >= XKB_KEY_Shift_L && sym <= XKB_KEY_Hyper_R) ||
		(sym >= XKB_KEY_ISO_Lock && sym <= XKB_KEY_ISO_Last_Group_Lock) ||
		sym == XKB_KEY_Num_Lock || sym == XKB_KEY_Mode_switch;
}

static void in_terminal(struct qoo_app_key *key, enum app app, struct wlr_keyboard *kb,
		uint32_t keycode, xkb_keysym_t sym, uint32_t held) {
	int digit = qoo_key_digit(kb, keycode);
	uint32_t shift = held & SHIFT;
	if (app == APP_WEZTERM) {
		key->mods = held;
		return;
	} else if (digit > 0 && !shift && !(held & ALT)) { // the tab of that number
		key->mods = ALT;
		key->drop = app == APP_FOOT || app == APP_KITTY || app == APP_ALACRITTY;
		return;
	}
	sym = digit == 0 ? XKB_KEY_0 : sym;
	for (size_t i = 0; i < sizeof(in_terminals) / sizeof(in_terminals[0]) && !(held & ALT); i++) {
		if (in_terminals[i].sym == sym && (in_terminals[i].app == app || !in_terminals[i].app) &&
				(in_terminals[i].with == shift || in_terminals[i].with == ANY_SHIFT)) {
			key->code = in_terminals[i].as == sym ? keycode : code_of(kb, in_terminals[i].as);
			key->mods = in_terminals[i].mods;
			key->drop = !key->code;
			return;
		}
	}
	/* Nothing, as on a Mac. (With Ctrl it would be for what runs there, and Ctrl+D ends that;
	 * with Super most terminals type the letter.) */
	key->drop = true;
}

/* This key is pressed: what is the app that they are in to hear? */
struct qoo_app_key qoo_mac_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb, uint32_t keycode) {
	uint32_t held = wlr_keyboard_get_modifiers(kb) & ALL, shift = held & SHIFT;
	xkb_keysym_t sym = qoo_key_sym(kb, keycode);
	struct qoo_app_key key = {keycode, held_for_app(held), .modifier = modifier(sym)};
	bool option = held & ALT;
	if (key.modifier || (held & CTRL) || !(held & (ALT | CMD))) {
		return key;
	}
	enum app app = app_of(cursor);
	bool terminal = app >= APP_TERMINAL;
	bool left = sym == XKB_KEY_Left, right = sym == XKB_KEY_Right;
	if (!(held & CMD)) {
		/* By words. (In a terminal Alt+Backspace is that already.) */
		if (left || right || (!terminal && (sym == XKB_KEY_BackSpace || sym == XKB_KEY_Delete))) {
			key.mods = CTRL | shift;
		}
		return key;
	}
	if (app != APP_WEZTERM && ((left || right) || (shift && !option &&
			(sym == XKB_KEY_bracketleft || sym == XKB_KEY_bracketright)))) {
		bool back = left || sym == XKB_KEY_bracketleft;
		if (option || !(left || right)) { // the tab beside this one
			key = (struct qoo_app_key){back ? KEY_PAGEUP : KEY_PAGEDOWN, CTRL};
		} else { // the start of the line, and its end
			key = (struct qoo_app_key){back ? KEY_HOME : KEY_END, shift};
		}
		return key;
	} else if (terminal) {
		in_terminal(&key, app, kb, keycode, sym, held);
		return key;
	}
	if (option) {
		/* (What makes a page is behind Option on a Mac, and behind Shift elsewhere.) */
		if (app == APP_BROWSER && (sym == XKB_KEY_i || sym == XKB_KEY_j || sym == XKB_KEY_c)) {
			key.mods = CTRL | SHIFT;
		} else if (app == APP_BROWSER && sym == XKB_KEY_u) {
			key.mods = CTRL;
		}
		return key;
	}
	if (sym == XKB_KEY_Up || sym == XKB_KEY_Down) {
		key.code = sym == XKB_KEY_Up ? KEY_HOME : KEY_END; // of all of it
	} else if (sym == XKB_KEY_BackSpace) {
		key.mods = CTRL | SHIFT; // back to the start of the line
	} else if (app == APP_BROWSER && !shift && qoo_key_digit(kb, keycode) > 0) {
		key.mods = ALT; // (Firefox has its tabs there, and the others there too)
	} else if (app == APP_BROWSER && (sym == XKB_KEY_bracketleft || sym == XKB_KEY_bracketright)) {
		key = (struct qoo_app_key){sym == XKB_KEY_bracketleft ? KEY_LEFT : KEY_RIGHT, ALT};
	}
	return key;
}

/* The same, or what goes with the key that this app was told of last, while that is down. */
static uint32_t held_there(const struct qoo_cursor *cursor, const struct qoo_device *device, uint32_t held) {
	uint32_t as = held_for_app(held);
	for (int i = 0; i < device->nsent; i++) {
		if (device->sent[i].focus_gen == cursor->focus_gen) {
			as = device->sent[i].mods;
		}
	}
	return as;
}

/* Command is down and the app hears that Ctrl is held: then it is to hear of a key as well, as
 * it does from anybody who holds Ctrl. Which modifiers there are is only said by the way, and
 * much looks at that no sooner than with the next key, or when the mouse moves: a terminal and
 * an editor that show a link under the pointer, and a page with keys of its own. This is the key
 * of Ctrl on that keyboard (some have changed places with Caps Lock). 0: none, now. */
uint32_t qoo_command_as(struct qoo_cursor *cursor) {
	const struct qoo_device *device = cursor->last_keyboard;
	struct wlr_keyboard *kb = qoo_cursor_keyboard(cursor);
	uint32_t held = wlr_keyboard_get_modifiers(kb) & ALL;
	if (!(held & CMD) || (held & CTRL) || !qoo_mac_keyboard(device) ||
			!(held_there(cursor, device, held) & CTRL) || qoo_widget_typing(cursor)) {
		return 0;
	}
	bool down = false; // (when it has just come up, that is not among what is held yet)
	for (size_t i = 0; i < kb->num_keycodes; i++) {
		down = down || qoo_mac_command(device, kb->keycodes[i]);
	}
	static const uint32_t keys[] = {KEY_LEFTCTRL, KEY_RIGHTCTRL, KEY_CAPSLOCK};
	for (size_t i = 0; down && i < sizeof(keys) / sizeof(keys[0]); i++) {
		xkb_keysym_t sym = qoo_key_sym(kb, keys[i]);
		if (sym == XKB_KEY_Control_L || sym == XKB_KEY_Control_R) {
			return keys[i];
		}
	}
	return 0;
}

/* What is held, as the app of this cursor is to hear of it now. */
void qoo_app_mods(struct qoo_cursor *cursor, struct wlr_keyboard_modifiers *mods) {
	struct wlr_keyboard *kb = qoo_cursor_keyboard(cursor);
	const struct qoo_device *device = cursor->last_keyboard;
	*mods = kb->modifiers;
	if (wlr_keyboard_get_modifiers(kb) & (CTRL | CMD)) {
		mods->group = qoo_key_group(kb); // (keys.c)
	}
	if (!device || !qoo_mac_keyboard(device)) {
		return;
	}
	uint32_t held = wlr_keyboard_get_modifiers(kb) & ALL, as = held_there(cursor, device, held);
	for (int i = 0; i < WLR_MODIFIER_COUNT; i++) {
		uint32_t one = 1u << i & (as ^ held);
		if (!one || kb->mod_indexes[i] == XKB_MOD_INVALID) {
			continue;
		}
		xkb_mod_mask_t bit = 1u << kb->mod_indexes[i];
		if (as & one) {
			mods->depressed |= bit;
		} else {
			mods->depressed &= ~bit;
			mods->latched &= ~bit;
			mods->locked &= ~bit;
		}
	}
}

/* ---- qoo's own ----------------------------------------------------------------- */

/* Pictures: 3 is of everything at once, 4 of a part, and 5 is where one chooses what. (Those
 * two are the same here: one drags, or clicks a window.) */
static bool picture_chord(bool shift, xkb_keysym_t *sym, int *digit) {
	if (!shift || *digit < 3 || *digit > 5) {
		return false;
	}
	*sym = *digit == 3 ? XKB_KEY_Print : XKB_KEY_s;
	*digit = -1;
	return true;
}

/* Is that one of qoo's, on a Mac's keyboard? Then it is said the way it is on another: Mod
 * and a key, or Mod+Ctrl for the desktops. If not, the app gets it. */
bool qoo_mac_chord(struct qoo_cursor *cursor, uint32_t keycode, uint32_t *mods, xkb_keysym_t *sym,
		int *digit) {
	uint32_t mod = cursor->server->mod, shift = *mods & SHIFT, held = *mods & (CTRL | ALT | CMD);
	bool arrow = *sym >= XKB_KEY_Left && *sym <= XKB_KEY_Down;
	bool tick = *sym == XKB_KEY_grave || keycode == KEY_GRAVE;
	if (held == ALT) {
		return *sym == XKB_KEY_Tab;
	} else if (held == CTRL || held == (CTRL | ALT)) {
		/* As in macOS. (With Option too: around a virtual machine that keeps Ctrl+arrow.) */
		*mods = mod | CTRL | shift;
		return arrow || *digit >= 0;
	} else if (held == (CTRL | CMD)) {
		*mods = mod | shift;
		if (*digit > 0) {
			/* (There it is a picture that can be pasted. Here every one can.) */
			return picture_chord(shift, sym, digit);
		} else if (*sym == XKB_KEY_q) {
			*sym = XKB_KEY_l; // lock
			return !shift;
		} else if (*sym == XKB_KEY_f) {
			*mods ^= SHIFT; // full screen; with Shift as large as the screen
		}
		return *sym != XKB_KEY_Tab && !tick;
	} else if (held != CMD) {
		return false;
	}
	*mods = mod | shift;
	if (*sym == XKB_KEY_Tab || tick) {
		return true;
	} else if (shift) {
		if (picture_chord(true, sym, digit)) {
			return true;
		} else if (*sym == XKB_KEY_q) {
			*sym = XKB_KEY_e; // (it leaves macOS, and here qoo)
			return true;
		}
		return false;
	}
	enum app app = app_of(cursor);
	switch (*sym) {
	case XKB_KEY_space:
	case XKB_KEY_comma:
	case XKB_KEY_q:
	case XKB_KEY_m:
		return true;
	case XKB_KEY_h:
		*sym = XKB_KEY_m;
		return true;
	case XKB_KEY_w: // (these have neither tabs nor a key for it)
		*sym = XKB_KEY_q;
		return app == APP_FOOT || app == APP_ALACRITTY;
	case XKB_KEY_t:
	case XKB_KEY_n:
		*sym = XKB_KEY_Return;
		return app == APP_ALACRITTY;
	default:
		return false;
	}
}

/* What is held while they point, in the same way: Ctrl and Command have the mouse move
 * windows about and zoom, and Command alone is what Ctrl is elsewhere. */
uint32_t qoo_cursor_mods(struct qoo_cursor *cursor) {
	uint32_t held = wlr_keyboard_get_modifiers(qoo_cursor_keyboard(cursor));
	uint32_t mod = cursor->server->mod;
	if (!cursor->last_keyboard || !qoo_mac_keyboard(cursor->last_keyboard)) {
		return held;
	}
	uint32_t rest = held & ~(CTRL | CMD | mod);
	return (held & CTRL) && (held & CMD) ? rest | mod : held & (CTRL | CMD) ? rest | CTRL : rest;
}
