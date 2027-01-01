/*
 * What the keys write, and how fast they repeat.
 *
 * All keyboards at this machine write with the same layouts, `keyboard_layout` in the
 * settings, and each is at one of them: which one is its own affair, as with Caps Lock. So
 * are the keyboards that a program types on (the control socket), but for that they rest at
 * the first one, or what `key` presses would depend on what was typed before.
 *
 * Who types on another computer has the keys of that one. A program says what these write
 * (vkbd.c), until they say themselves which layouts they have ("person_layouts").
 *
 * Shortcuts need our letters (keys.c), and so do the apps. If none of the layouts has them,
 * an American one goes behind the others in the keymap. It is not one of those to choose
 * from: whatever turns to it is sent on to the next.
 */
#include <ctype.h>
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <wlr/interfaces/wlr_keyboard.h>

#include "shell.h"
#include "qoo.h"

/* Of a key that is held: so often a second, and after so many ms. (A Mac's, as people have
 * measured it, repeats 11 to 33 times and waits for 375 or 525 ms.) */
#define REPEAT 30
#define DELAY 400
#define NO_LAYOUT "there is no keyboard layout of that name"

/* ---- in words ------------------------------------------------------------- */

static bool plain(const char *name) {
	for (const char *p = name; *p; p++) {
		if (!isalnum((unsigned char)*p) && *p != '_' && *p != '-') {
			return false; // (it is part of the name of a file)
		}
	}
	return true;
}

/* "us,gr(polytonic)", or as xkb has it: "us,gr" and ",polytonic". (Nothing: "us".) False:
 * that is no such list. */
bool qoo_layouts_read(const char *names, const char *variants, struct qoo_layouts *to) {
	*to = (struct qoo_layouts){0};
	char *name_list = strdup(names && names[0] ? names : "us");
	char *variant_list = strdup(variants ? variants : "");
	char *rest = name_list, *more = variant_list, *name;
	bool good = true;
	while (to->n < QOO_LAYOUTS && (name = strsep(&rest, ","))) {
		struct qoo_layout *layout = &to->all[to->n];
		const char *variant = more ? strsep(&more, ",") : NULL;
		name += strspn(name, " ");
		char *open = strchr(name, '('), *close = open ? strchr(open, ')') : NULL;
		if (close) {
			*open = *close = '\0';
			variant = open + 1;
		}
		name[strcspn(name, " ")] = '\0';
		if (!name[0]) {
			continue;
		}
		good = good && plain(name) && plain(variant ? variant : "") &&
			strlen(name) < sizeof(layout->name) &&
			strlen(variant ? variant : "") < sizeof(layout->variant);
		snprintf(layout->name, sizeof(layout->name), "%.23s", name);
		snprintf(layout->variant, sizeof(layout->variant), "%.31s", variant ? variant : "");
		to->n++;
	}
	free(name_list);
	free(variant_list);
	return good && to->n > 0;
}

static void layout_words(const struct qoo_layout *layout, char *text, size_t size) {
	snprintf(text, size, layout->variant[0] ? "%s(%s)" : "%s", layout->name, layout->variant);
}

void qoo_layouts_words(const struct qoo_layouts *layouts, char *text, size_t size) {
	size_t n = 0;
	text[0] = '\0';
	for (int i = 0; i < layouts->n && n < size; i++) {
		char one[64];
		layout_words(&layouts->all[i], one, sizeof(one));
		n += (size_t)snprintf(text + n, size - n, "%s%s", i ? "," : "", one);
	}
}

static bool same(const struct qoo_layout *a, const struct qoo_layout *b) {
	return !strcmp(a->name, b->name) && !strcmp(a->variant, b->variant);
}

/* ---- the ones there are ------------------------------------------------------ */

static struct known {
	struct qoo_layout layout;
	char called[80];
} *list;
static int nlist = -1; // (it has not been looked for yet)

static int by_name(const void *a, const void *b) {
	return strcasecmp(((const struct known *)a)->called, ((const struct known *)b)->called);
}

static struct known *known(const struct qoo_layout *layout) {
	for (int i = 0; i < nlist; i++) {
		if (same(&list[i].layout, layout)) {
			return &list[i];
		}
	}
	return NULL;
}

/* "  polytonic       gr: Greek (polytonic)", or without the "gr:" for a layout itself. */
static void list_line(char *line, bool variant) {
	struct known one = {0};
	char first[32], second[24] = "";
	int at = 0;
	if (sscanf(line, " %31s %n", first, &at) < 1 || !at) {
		return;
	}
	if (variant && (sscanf(line + at, "%23[^:]: %n", second, &at) < 1 || !strchr(line, ':'))) {
		return;
	}
	char *called = variant ? strchr(line, ':') + 1 : line + at;
	called += strspn(called, " ");
	called[strcspn(called, "\n")] = '\0';
	if (strlen(variant ? second : first) >= sizeof(one.layout.name) || !strcmp(first, "custom")) {
		return;
	}
	snprintf(one.layout.name, sizeof(one.layout.name), "%.23s", variant ? second : first);
	snprintf(one.layout.variant, sizeof(one.layout.variant), "%s", variant ? first : "");
	qoo_text_copy(one.called, sizeof(one.called), called);
	if (nlist % 128 == 0) {
		struct known *grown = realloc(list, (size_t)(nlist + 128) * sizeof(*list));
		if (!grown) {
			return;
		}
		list = grown;
	}
	if (!known(&one.layout)) {
		list[nlist++] = one;
	}
}

static void list_read(void) {
	if (nlist >= 0) {
		return;
	}
	nlist = 0;
	struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
	unsigned places = context ? xkb_context_num_include_paths(context) : 0;
	for (unsigned i = 0; i < places; i++) {
		char path[512], *line = NULL;
		size_t size = 0;
		snprintf(path, sizeof(path), "%s/rules/evdev.lst", xkb_context_include_path_get(context, i));
		FILE *file = fopen(path, "r");
		enum { ELSE, LAYOUT, VARIANT } part = ELSE;
		while (file && getline(&line, &size, file) >= 0) {
			if (line[0] == '!') {
				part = !strncmp(line, "! layout", 8) ? LAYOUT :
					!strncmp(line, "! variant", 9) ? VARIANT : ELSE;
			} else if (part) {
				list_line(line, part == VARIANT);
			}
		}
		free(line);
		if (file) {
			fclose(file);
		}
	}
	xkb_context_unref(context);
	if (nlist) {
		qsort(list, (size_t)nlist, sizeof(*list), by_name);
	}
}

/* What it is called, to be read by people: "Greek (polytonic)". */
void qoo_layout_called(const struct qoo_layout *layout, char *text, size_t size) {
	list_read();
	const struct known *one = known(layout);
	if (one) {
		snprintf(text, size, "%s", one->called);
	} else {
		layout_words(layout, text, size);
	}
}

/* And in the bar: "GR", or "GR2" for the second one of that country. */
void qoo_layout_brief(const struct qoo_layouts *layouts, int which, char *text, size_t size) {
	const char *name = layouts->all[which].name;
	int before = 0, all = 0;
	for (int i = 0; i < layouts->n; i++) {
		bool other = !strcmp(layouts->all[i].name, name);
		all += other;
		before += other && i < which;
	}
	char code[4] = "";
	for (int i = 0; i < 3 && name[i]; i++) {
		code[i] = (char)toupper((unsigned char)name[i]);
	}
	snprintf(text, size, all > 1 ? "%.2s%d" : "%s", code, before + 1);
}

/* Those with `text` in what they are called: first the ones that begin with it. Without a
 * text it is all of them but for their variants. Returns how many there are. */
int qoo_layouts_find(const char *text, struct qoo_layout *found, int most) {
	list_read();
	int n = 0;
	size_t len = strlen(text);
	for (int pass = 0; pass < 3; pass++) {
		for (int i = 0; i < nlist; i++) {
			const struct known *one = &list[i];
			bool code = len && !strcasecmp(one->layout.name, text) && !one->layout.variant[0];
			bool begins = len && !strncasecmp(one->called, text, len);
			int rank = code ? 0 : begins ? 1 : 2;
			if (rank == pass && (len ? code || strcasestr(one->called, text) != NULL :
					!one->layout.variant[0])) {
				if (n < most) found[n] = one->layout;
				n++;
			}
		}
	}
	return n;
}

/* ---- keymaps --------------------------------------------------------------------- */

static struct xkb_keymap *compile(const struct qoo_layouts *layouts, const char *options,
		bool behind) {
	char names[QOO_LAYOUTS * 24 + 8] = "", variants[QOO_LAYOUTS * 32 + 8] = "";
	for (int i = 0; i < layouts->n; i++) {
		size_t n = strlen(names), v = strlen(variants);
		snprintf(names + n, sizeof(names) - n, "%s%s", i ? "," : "", layouts->all[i].name);
		snprintf(variants + v, sizeof(variants) - v, "%s%s", i ? "," : "", layouts->all[i].variant);
	}
	if (behind) {
		strcat(names, ",us");
		strcat(variants, ",");
	}
	struct xkb_rule_names rules = {.model = getenv("XKB_DEFAULT_MODEL"), .layout = names,
		.variant = variants, .options = options ? options : ""};
	struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
	struct xkb_keymap *keymap = context ? xkb_keymap_new_from_names(context, &rules,
		XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
	xkb_context_unref(context);
	return keymap;
}

/* (NULL: there are none like that.) */
static struct xkb_keymap *keymap_of(const struct qoo_layouts *layouts, const char *options) {
	struct xkb_keymap *keymap = compile(layouts, options, false);
	bool ours = false;
	for (int i = 0; keymap && i < layouts->n; i++) {
		ours = ours || qoo_writes_latin(keymap, (xkb_layout_index_t)i);
	}
	if (!keymap || ours || layouts->n == QOO_LAYOUTS) {
		return keymap;
	}
	struct xkb_keymap *with = compile(layouts, options, true);
	if (with) {
		xkb_keymap_unref(keymap);
	}
	return with ? with : keymap;
}

/* The one that the settings ask for. If a variant is none of that layout, it is without. */
static struct xkb_keymap *keymap_chosen(const char *names, const char *variants, const char *options,
		struct qoo_layouts *layouts) {
	struct xkb_keymap *keymap = qoo_layouts_read(names, variants, layouts) ?
		keymap_of(layouts, options) : NULL;
	if (!keymap && variants && variants[0] && qoo_layouts_read(names, NULL, layouts)) {
		keymap = keymap_of(layouts, options);
	}
	return keymap;
}

static bool number(const char *text, int least, int most) {
	char *end;
	long n = strtol(text, &end, 10);
	return end > text && !*end && n >= least && n <= most;
}

/* Why that setting cannot have this value, or NULL. */
const char *qoo_layouts_refused(const char *key, const char *value) {
	bool names = !strcmp(key, "keyboard_layout"), variants = !strcmp(key, "keyboard_variant");
	if (names || variants) {
		const char *layout = names ? value : getenv("XKB_DEFAULT_LAYOUT");
		struct qoo_layouts layouts;
		struct xkb_keymap *keymap = names ?
			keymap_chosen(layout, getenv("XKB_DEFAULT_VARIANT"), "", &layouts) :
			qoo_layouts_read(layout, value, &layouts) ? keymap_of(&layouts, "") : NULL;
		bool good = keymap != NULL;
		xkb_keymap_unref(keymap);
		return good ? NULL : names ? NO_LAYOUT : "there is no such variant of that layout";
	} else if (!strcmp(key, "keyboard_repeat") && strcmp(value, "off") && !number(value, 0, 100)) {
		return "that is how often a second, up to 100, or off";
	} else if (!strcmp(key, "keyboard_delay") && !number(value, 100, 2000)) {
		return "that is in thousandths of a second, from 100 to 2000";
	}
	return NULL;
}

/* ---- on a keyboard ------------------------------------------------------------------ */

/* Is it at this machine? (Else a program has it, for somebody at another.) */
bool qoo_keyboard_here(const struct qoo_device *device) {
	return !device->synthetic && (!device->virtual_device || device->plug);
}

/* How often a second a key that is held comes again, and after how many ms. */
void qoo_repeat_chosen(int *rate, int *delay) {
	const char *often = getenv("QOO_KEY_REPEAT"), *after = getenv("QOO_KEY_DELAY");
	*rate = !often || !often[0] ? REPEAT : number(often, 0, 100) ? atoi(often) :
		!strcmp(often, "off") ? 0 : REPEAT;
	*delay = after && number(after, 100, 2000) ? atoi(after) : DELAY;
}

/* For what qoo itself is typed into. (One on another computer repeats there: these stay as
 * they are for it. `every` 0: not at all.) */
void qoo_repeat_own(const struct wlr_keyboard *kb, int *delay, int *every) {
	const struct qoo_device *device = kb->base.data;
	if (device && qoo_keyboard_here(device)) {
		*delay = kb->repeat_info.delay;
		*every = kb->repeat_info.rate > 0 ? 1000 / kb->repeat_info.rate : 0;
	}
}

void qoo_layout_use(struct qoo_device *device, int which) {
	struct wlr_keyboard *kb = device->keyboard;
	wlr_keyboard_notify_modifiers(kb, kb->modifiers.depressed, kb->modifiers.latched,
		kb->modifiers.locked, (uint32_t)which);
}

/* "layout gr", "layout 2" or "layout next", from the control socket. */
const char *qoo_layout_turn(struct qoo_device *device, char *words) {
	char *rest = words;
	if (strcmp(qoo_next_word(&rest), "layout")) {
		return "of a keyboard that is: layout next|NUMBER|NAME";
	} else if (device->layouts.n < 1) {
		return "what that one writes is up to the program that has it";
	}
	char *which = qoo_next_word(&rest), name[64];
	int to = !strcmp(which, "next") ? (device->layout + 1) % device->layouts.n : -1;
	for (int i = 0; i < device->layouts.n && to < 0; i++) {
		layout_words(&device->layouts.all[i], name, sizeof(name));
		to = !strcmp(name, which) || atoi(which) == i + 1 ? i : to;
	}
	if (to < 0) {
		return "it has no such layout";
	}
	qoo_layout_use(device, to);
	return NULL;
}

/* It writes these from now on, and stays at the one it was at, if that is still there. (No
 * keymap: it is up to the program that has it.) */
static void lay(struct qoo_device *device, struct xkb_keymap *keymap,
		const struct qoo_layouts *layouts) {
	struct wlr_keyboard *kb = device->keyboard;
	struct qoo_layout was = device->layouts.n ? device->layouts.all[device->layout] :
		(struct qoo_layout){0};
	xkb_mod_index_t num = kb->keymap ? kb->mod_indexes[4] : XKB_MOD_INVALID; // (Mod2)
	uint32_t locked = num == XKB_MOD_INVALID ? 0 : kb->modifiers.locked & 1u << num;
	int to = 0;
	device->layouts = layouts ? *layouts : (struct qoo_layouts){0};
	device->layout = 0;
	for (int i = 0; i < device->layouts.n; i++) {
		to = same(&device->layouts.all[i], &was) ? i : to;
	}
	if (device->virtual_device) {
		qoo_vkbd_keymap(kb, keymap);
	} else {
		wlr_keyboard_set_keymap(kb, keymap);
	}
	if (keymap && kb->xkb_state) {
		wlr_keyboard_notify_modifiers(kb, kb->modifiers.depressed, 0, locked, (uint32_t)to);
	}
}

/* It has come, or has gone to somebody else, or they have chosen others. */
void qoo_keyboard_lay(struct qoo_device *device) {
	struct qoo_server *server = device->server;
	struct qoo_cursor *cursor = device->cursor;
	if (device->kind != QOO_DEVICE_KEYBOARD) {
		return;
	}
	if (qoo_keyboard_here(device) || device->synthetic) {
		if (device->keyboard->keymap != server->keymap) {
			lay(device, server->keymap, &server->layouts);
		}
		if (!device->synthetic) {
			int rate, delay;
			qoo_repeat_chosen(&rate, &delay);
			wlr_keyboard_set_repeat_info(device->keyboard, rate, delay);
		}
		return;
	}
	/* (A guest's keys, without a screen of their own, are for an app: qoo leaves them be.) */
	const char *words = cursor && (!device->guest || cursor->own) ? cursor->who->layouts : "";
	struct qoo_layouts layouts = {0};
	if (!words[0]) {
		if (device->layouts.n) {
			lay(device, NULL, NULL);
		}
		return;
	}
	if (!qoo_layouts_read(words, NULL, &layouts) ||
			!memcmp(&layouts, &device->layouts, sizeof(layouts))) {
		return;
	}
	struct xkb_keymap *keymap = keymap_of(&layouts, "");
	if (keymap) {
		lay(device, keymap, &layouts);
	}
	xkb_keymap_unref(keymap);
}

/* Something has changed what is held on a keyboard, or which layout it is at. True: it was
 * at the one that is not to be chosen, and has been sent on. */
bool qoo_layout_follow(struct qoo_device *device) {
	int n = device->layouts.n, now = (int)device->keyboard->modifiers.group;
	if (!n || now == device->layout) {
		return false;
	} else if (now >= n && !device->synthetic) {
		qoo_layout_use(device, device->layout == n - 1 ? 0 : n - 1); // (on, or back)
		return true;
	}
	device->layout = now;
	if (!device->synthetic) {
		qoo_panel_update(device->server);
		qoo_lock_layouts(device->server);
	}
	return false;
}

/* ---- the next one -------------------------------------------------------------------- */

/* The keys for that, on the keyboard of whoever reads it. */
const char *qoo_layout_keys(struct qoo_server *server, struct qoo_cursor *cursor) {
	static char keys[40];
	snprintf(keys, sizeof(keys), "%s+Shift+Space", qoo_chord_mod(server, cursor));
	return keys;
}

/* Was that them? Not if there is only one layout: then they are for the app. (A Mac has
 * Ctrl+Option+Space for the next one, and some that show this machine in a window keep
 * Ctrl+Option for themselves.) */
bool qoo_layout_chord(struct qoo_device *device, uint32_t keycode) {
	enum { SHIFT = WLR_MODIFIER_SHIFT, CTRL = WLR_MODIFIER_CTRL, ALT = WLR_MODIFIER_ALT,
		CMD = WLR_MODIFIER_LOGO };
	if (device->layouts.n < 2 || device->synthetic || keycode != KEY_SPACE) {
		return false;
	}
	uint32_t held = wlr_keyboard_get_modifiers(device->keyboard) & (SHIFT | CTRL | ALT | CMD);
	if (qoo_mac_keyboard(device) ? held != (CTRL | CMD | SHIFT) && held != (CTRL | ALT) :
			held != (device->server->mod | SHIFT)) {
		return false;
	}
	/* (Ctrl+Space or Alt+Shift may be chosen for that as well, and be part of these. Then
	 * the keymap turns it, or has already.) */
	static const char *const both[] = {"grp:alt_shift_toggle", NULL};
	char option[64];
	bool turns = xkb_state_key_get_one_sym(device->keyboard->xkb_state, keycode + 8) ==
		XKB_KEY_ISO_Next_Group || ((held & (ALT | SHIFT)) == (ALT | SHIFT) &&
		qoo_keyboard_here(device) && qoo_keyboard_option(both, option, sizeof(option))[0]);
	if (!turns) {
		qoo_layout_use(device, (device->layout + 1) % device->layouts.n);
	}
	return true;
}

/* The keyboard they type on: the last one, or the one they will. (An agent types on one that
 * rests at the first, and is not to turn anybody's.) */
struct qoo_device *qoo_layout_keyboard(struct qoo_cursor *cursor) {
	if (cursor->who->agent || qoo_lent(cursor)) {
		return NULL;
	} else if (cursor->last_keyboard && !cursor->last_keyboard->synthetic) {
		return cursor->last_keyboard;
	}
	struct qoo_device *device, *nobodys = NULL;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->kind != QOO_DEVICE_KEYBOARD || device->synthetic) {
			continue;
		} else if (device->cursor == cursor) {
			return device;
		} else if (!device->cursor && !nobodys && qoo_keyboard_here(device) &&
				qoo_cursor_local(cursor)) {
			nobodys = device;
		}
	}
	return nobodys;
}

/* The one that the bar of a monitor speaks of: that somebody there typed on last, or will.
 * `differ`: another person there has theirs at another layout. */
struct qoo_device *qoo_layout_here(struct qoo_server *server, bool *differ) {
	struct qoo_device *device, *best = NULL;
	uint64_t typed = 0;
	*differ = false;
	for (int pass = 0; pass < 2; pass++) {
		wl_list_for_each(device, &server->devices, link) {
			struct qoo_cursor *cursor = device->cursor;
			if (device->kind != QOO_DEVICE_KEYBOARD || device->synthetic || device->layouts.n < 2 ||
					(cursor && (cursor->own || cursor->guest || cursor->who->agent || qoo_lent(cursor)))) {
				continue;
			}
			uint64_t seq = cursor && cursor->last_keyboard == device ? cursor->key_seq : 0;
			if (!pass && (!best || seq > typed)) {
				best = device;
				typed = seq;
			} else if (pass && cursor && best->cursor && cursor != best->cursor &&
					!same(&device->layouts.all[device->layout], &best->layouts.all[best->layout])) {
				*differ = true;
			}
		}
	}
	return best;
}

/* Somebody types on it. If that was another one until now, the bar may have something else
 * to say. */
void qoo_layout_typed(struct qoo_device *device) {
	if (device->synthetic || device->server->typed_on == device->id) {
		return;
	}
	device->server->typed_on = device->id;
	if (device->layouts.n > 1 || device->server->layouts.n > 1) {
		qoo_panel_update(device->server);
	}
}

/* ---- the settings ---------------------------------------------------------------------- */

static void choose(struct qoo_server *server) {
	const char *names = getenv("XKB_DEFAULT_LAYOUT"), *variants = getenv("XKB_DEFAULT_VARIANT"),
		*options = getenv("XKB_DEFAULT_OPTIONS");
	struct qoo_layouts layouts;
	struct xkb_keymap *keymap = keymap_chosen(names, variants, options, &layouts);
	if (!keymap) {
		wlr_log(WLR_ERROR, "keyboards: there is no layout \"%s\" (%s): it is \"us\"",
			names ? names : "", variants ? variants : "");
		qoo_layouts_read("us", NULL, &layouts);
		keymap = keymap_of(&layouts, options);
		keymap = keymap ? keymap : keymap_of(&layouts, "");
	}
	if (keymap) {
		xkb_keymap_unref(server->keymap);
		server->keymap = keymap;
		server->layouts = layouts;
		wlr_keyboard_set_keymap(&server->idle_keyboard, keymap);
	}
}

/* (Before there are any keyboards. The idle one has been made.) */
void qoo_layouts_init(struct qoo_server *server) {
	choose(server);
}

void qoo_layouts_changed(struct qoo_server *server) {
	choose(server);
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		qoo_keyboard_lay(device);
	}
	qoo_panel_update(server);
	qoo_lock_layouts(server);
}

/* From now on, and kept. */
void qoo_layouts_choose(struct qoo_server *server, const struct qoo_layouts *layouts) {
	char names[QOO_LAYOUTS * 24 + 4] = "", variants[QOO_LAYOUTS * 32 + 4] = "";
	bool any = false;
	for (int i = 0; i < layouts->n; i++) {
		size_t n = strlen(names), v = strlen(variants);
		snprintf(names + n, sizeof(names) - n, "%s%s", i ? "," : "", layouts->all[i].name);
		snprintf(variants + v, sizeof(variants) - v, "%s%s", i ? "," : "", layouts->all[i].variant);
		any = any || layouts->all[i].variant[0];
	}
	/* (Both at once: for a moment one would be about another layout. An empty one is kept as
	 * well, or the config file's would be back next time.) */
	qoo_setting_put(server, "keyboard_variant", any ? variants : "");
	setenv("XKB_DEFAULT_VARIANT", any ? variants : "", 1);
	qoo_setting_set(server, "keyboard_layout", names);
}

static bool of_kind(const char *option, const char *const *kind) {
	for (int i = 0; kind[i]; i++) {
		if (!strncmp(option, kind[i], strlen(kind[i]))) {
			return true;
		}
	}
	return false;
}

/* What `keyboard_options` says of one thing: the first option that begins with one of
 * `kind`, or "". */
const char *qoo_keyboard_option(const char *const *kind, char *text, size_t size) {
	const char *options = getenv("XKB_DEFAULT_OPTIONS");
	char *copy = strdup(options ? options : ""), *rest = copy, *option;
	text[0] = '\0';
	while (!text[0] && (option = strsep(&rest, ","))) {
		option += strspn(option, " ");
		if (of_kind(option, kind)) {
			snprintf(text, size, "%s", option);
		}
	}
	free(copy);
	return text;
}

/* This instead of all of them ("": none), and the others stay. */
void qoo_keyboard_option_set(struct qoo_server *server, const char *const *kind,
		const char *option) {
	const char *options = getenv("XKB_DEFAULT_OPTIONS");
	char *copy = strdup(options ? options : ""), *rest = copy, *one, text[300] = "";
	size_t n = 0;
	while ((one = strsep(&rest, ","))) {
		one += strspn(one, " ");
		if (one[0] && !of_kind(one, kind) && n < sizeof(text)) {
			n += (size_t)snprintf(text + n, sizeof(text) - n, "%s%s", n ? "," : "", one);
		}
	}
	free(copy);
	if (option[0] && n < sizeof(text)) {
		snprintf(text + n, sizeof(text) - n, "%s%s", n ? "," : "", option);
	}
	qoo_setting_set(server, "keyboard_options", text);
}

/* ---- of those who type on another computer ------------------------------------------------ */

/* "us,gr" is what they have there; NULL: they have not said. Returns why not. */
const char *qoo_layouts_of_person(struct qoo_person *who, const char *words) {
	struct qoo_layouts layouts;
	if (words && words[0]) {
		struct xkb_keymap *keymap = qoo_layouts_read(words, NULL, &layouts) ?
			keymap_of(&layouts, "") : NULL;
		if (!keymap) {
			return NO_LAYOUT;
		}
		xkb_keymap_unref(keymap);
		qoo_layouts_words(&layouts, who->layouts, sizeof(who->layouts));
	} else {
		who->layouts[0] = '\0';
	}
	qoo_person_layouts_save(who->server);
	struct qoo_device *device;
	wl_list_for_each(device, &who->server->devices, link) {
		if (device->cursor && device->cursor->who == who) {
			qoo_keyboard_lay(device);
		}
	}
	qoo_panel_update(who->server);
	return NULL;
}

/* The two lists of keyboard choices use the same names for people:
 * "c:1=us,gr|n:Alex=de" and "c:1=mac|n:Alex=qoo". */
enum keyboard_list { PERSON_LAYOUTS, SHORTCUT_STYLES };
static const char *const list_keys[] = {
	[PERSON_LAYOUTS] = "person_layouts", [SHORTCUT_STYLES] = "shortcut_styles",
};

static void save_list(struct qoo_server *server, enum keyboard_list list) {
	char *text = NULL;
	size_t size;
	FILE *out = open_memstream(&text, &size);
	if (!out) return;
	bool any = false;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (!who->seat && !who->stays) continue;
		const char *value = who->layouts;
		if (list == SHORTCUT_STYLES) {
			if (!who->shortcuts) continue;
			value = qoo_shortcut_style_name(who->shortcuts);
		}
		if (!value[0]) continue;
		if (any) fputc('|', out);
		qoo_person_key(out, who);
		fprintf(out, "=%s", value);
		any = true;
	}
	const char *saved = qoo_setting_get(server, list_keys[list]);
	if (fclose(out) == 0 && text && strcmp(saved ? saved : "", text)) {
		qoo_setting_set(server, list_keys[list], any ? text : NULL);
	}
	free(text);
}

static void load_list(struct qoo_server *server, enum keyboard_list list) {
	const char *saved = qoo_setting_get(server, list_keys[list]);
	char *copy = saved ? strdup(saved) : NULL, *rest = copy, *of;
	while ((of = strsep(&rest, "|"))) {
		char *value = strchr(of, '=');
		if (!value) continue;
		*value++ = '\0';
		struct qoo_person *who = qoo_person_of_key(server, of);
		if (!who || !value[0]) continue;
		if (list == SHORTCUT_STYLES) {
			int style = qoo_shortcut_style_by_name(value);
			if (style >= 0) who->shortcuts = (enum qoo_shortcut_style)style;
		} else {
			struct qoo_layouts layouts;
			if (qoo_layouts_read(value, NULL, &layouts)) {
				qoo_layouts_words(&layouts, who->layouts, sizeof(who->layouts));
			}
		}
	}
	free(copy);
}

void qoo_person_layouts_save(struct qoo_server *server) {
	save_list(server, PERSON_LAYOUTS);
}

void qoo_shortcut_styles_save(struct qoo_server *server) {
	save_list(server, SHORTCUT_STYLES);
}

void qoo_person_keyboards_load(struct qoo_server *server) {
	load_list(server, SHORTCUT_STYLES);
	load_list(server, PERSON_LAYOUTS);
}

/* ---- for the control socket ------------------------------------------------------------------ */

void qoo_layouts_write(struct qoo_device *device, FILE *out) {
	struct wlr_keyboard *kb = device->keyboard;
	char words[64];
	fputs(",\"layouts\":[", out);
	for (int i = 0; i < device->layouts.n; i++) {
		layout_words(&device->layouts.all[i], words, sizeof(words));
		fputs(i ? "," : "", out);
		qoo_json_string(out, words);
	}
	fputs("],\"layout\":", out);
	if (device->layouts.n && device->layout < device->layouts.n) {
		layout_words(&device->layouts.all[device->layout], words, sizeof(words));
		qoo_json_string(out, words);
	} else {
		fputs("null", out);
	}
	const char *writes = kb->keymap ?
		xkb_keymap_layout_get_name(kb->keymap, kb->modifiers.group) : NULL;
	fputs(",\"writes\":", out);
	qoo_json_string(out, writes ? writes : "");
	fprintf(out, ",\"repeat\":%d,\"delay\":%d", kb->repeat_info.rate, kb->repeat_info.delay);
}
