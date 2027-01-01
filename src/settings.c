/* The Settings pages and what their controls change. */
#include <strings.h>
#include <dirent.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#include "changelog.h"
#include "sheet.h"

/* ---- the settings page --------------------------------------------------- */

/* (A setting with a variable of its own goes by that: what was in the
 * environment when qoo started comes before what was chosen here.) */
const char *sheet_setting_or_env(struct qoo_server *server, const char *key,
		const char *env) {
	const char *value = env ? getenv(env) : qoo_setting_get(server, key);
	return value ? value : "";
}

const char *sheet_mod_name(struct qoo_server *server) {
	return server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super";
}

/* The settings that are one of a few words: what is kept, what it is called on the page, and
 * which it is if nobody has chosen. */
static const struct word_setting {
	const char *key, *env, *label;
	const char *words[CHOICES], *names[CHOICES + 1];
	int usual;
} word_settings[] = {
	{"title_bars", "QOO_TITLE_BARS", "Title bars", {"compact", "regular", "large"},
		{"Compact", "Regular", "Large"}, 1},
	{"title_buttons", "QOO_TITLE_BUTTONS", "Buttons in them", {"left", "right"},
		{"Left", "Right"}, 1},
	{"corners", "QOO_CORNERS", "Corners", {"square", "slight", "round"},
		{"Square", "Slight", "Round"}, 2},
	{"accent", "QOO_ACCENT", "Line in your colour", {"subtle", "regular", "strong"},
		{"Subtle", "Regular", "Strong"}, 1},
	{"animations", "QOO_ANIMATIONS", "Speed", {"off", "fast", "on", "relaxed"},
		{"Off", "Fast", "Normal", "Relaxed"}, 2},
	{"clock", "QOO_CLOCK", "Hours", {"24", "12"}, {"0 to 23", "am and pm"}, 0},
	{"cursor_size", "XCURSOR_SIZE", "Size", {"24", "32", "48", "64"},
		{"Ordinary", "Large", "Larger", "Huge"}, 0},
	{"minimap", "QOO_MINIMAP", "Map", {"off", "auto", "on"},
		{"Never", "Moving", "Always"}, 1},
};

static const struct word_setting *word_setting(const char *key) {
	for (size_t i = 0; i < sizeof(word_settings) / sizeof(word_settings[0]); i++) {
		if (!strcmp(word_settings[i].key, key)) {
			return &word_settings[i];
		}
	}
	return NULL;
}

/* A row for one of them: with `label`, or as it is called there (NULL). */
static struct sheet_row *add_words(struct qoo_sheet *sheet, struct qoo_server *server,
		const char *key, const char *label) {
	const struct word_setting *of = word_setting(key);
	struct sheet_row *row = sheet_add_choice(sheet, key, label ? label : of->label,
		ACT_SET_WORD, of->names);
	const char *now = sheet_setting_or_env(server, key, of->env);
	snprintf(row->ref, sizeof(row->ref), "%s", key);
	row->pick = of->usual;
	for (int i = 0; i < row->nchoices; i++) {
		if (!strcmp(now, of->words[i])) {
			row->pick = i;
		}
	}
	return row;
}

/* And for one that is on or off. */
static struct sheet_row *add_switch(struct qoo_sheet *sheet, const char *key, const char *label,
		bool on, const char *word_on, const char *word_off) {
	struct sheet_row *row = sheet_add_item(sheet, key, label, ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "%s", key);
	row->check = on;
	snprintf(row->hint, sizeof(row->hint), "%s", on ? word_off : word_on);
	return row;
}

static const int sleep_steps[] = {0, 5, 10, 30};
static const int lock_steps[] = {0, 1, 5, 10, 30, 60};

/* What the keyboard of whoever reads this has: that is theirs to say. */
static void add_shortcut_style(struct qoo_sheet *sheet, struct qoo_server *server, struct qoo_person *who) {
	static const char *const choices[] = {"qoo", "Mac", NULL};
	struct sheet_row *row = sheet_add_choice(sheet, "shortcuts", "Your shortcuts", ACT_SET_SHORTCUTS, choices);
	row->pick = qoo_person_mac(server, who);
	if (row->pick) {
		snprintf(row->value, sizeof(row->value), "Cmd+C copies, Cmd+Q closes a window");
		sheet_add_text(sheet, "In apps Cmd does what Ctrl does otherwise, also in a terminal. For windows, "
			"hold Ctrl+Cmd and press a key. In Apps, search for ‘keys’ to see all shortcuts.");
	} else {
		snprintf(row->value, sizeof(row->value), "%s+Space for Apps, Ctrl+C copies", sheet_mod_name(server));
	}
}

/* What the machine starts with a desktop, and what they have added to that. */
static void build_starters(struct qoo_sheet *sheet, struct qoo_server *server) {
	const struct qoo_starter *starters = sheet->starters;
	int n = sheet->nstarters;
	const char *all = sheet_setting_or_env(server, "autostart_apps", "QOO_AUTOSTART_APPS");
	if (n && strcmp(all, "off")) {
		sheet_add_header(sheet, "Start with qoo");
		for (int i = 0; i < n && i < 40; i++) {
			char id[48];
			snprintf(id, sizeof(id), "start-%d", i + 1);
			struct sheet_row *row = sheet_add_item(sheet, id, starters[i].name, ACT_SET_FLAG);
			snprintf(row->ref, sizeof(row->ref), "autostart.%s", starters[i].id);
			row->b = 1; // (on, unless it says off)
			row->disabled = strlen(starters[i].id) + strlen("autostart.") >= sizeof(row->ref);
			const char *set = qoo_setting_get(server, row->ref);
			row->check = row->disabled ? !starters[i].off : !set || strcmp(set, "off");
		}
		sheet_add_text(sheet, "A change here counts the next time qoo starts.");
	}
}

static void add_terminal(struct qoo_sheet *sheet, struct qoo_server *server) {
	/* The terminals there are, to pick one; and any command, for whoever wants another or
	 * has something to say to it. */
	const char *chosen = sheet_setting_or_env(server, "terminal", "QOO_TERMINAL");
	const struct qoo_terminal *now = qoo_terminal_kind(server->terminal_cmd);
	const char *names[CHOICES + 1] = {NULL};
	struct sheet_row *row;
	int nterminals = sheet->nterminals;
	for (int i = 0; i < nterminals; i++) {
		names[i] = sheet->terminals[i]->name;
	}
	if (nterminals > 1 || server->terminal_gone) {
		row = sheet_add_choice(sheet, "terminal_app", "Terminal", ACT_SET_TERMINAL, names);
		row->pick = -1;
		for (int i = 0; i < nterminals; i++) {
			row->pick = sheet->terminals[i] == now ? i : row->pick;
		}
		if (server->terminal_gone) {
			snprintf(row->value, sizeof(row->value), "%.40s is not installed%s%s", chosen,
				now ? ". Using " : "", now ? now->name : "");
		} else {
			snprintf(row->value, sizeof(row->value), "%s", chosen[strspn(chosen, " ")] ? "What Apps and the shortcut open" :
				"qoo picks one. Choose another here");
		}
	}
	row = sheet_add_field(sheet, "terminal", nterminals > 1 ? "Terminal command" : "Terminal",
		chosen, nterminals > 1 ? "Optional: a command of your own" : now ? now->program :
		"None is installed", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "terminal");
}

/* What happens when nobody has touched anything for a while. */
static void add_away(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct sheet_row *row;
	double minutes = atof(sheet_setting_or_env(server, "lock_after", "QOO_LOCK_AFTER"));
	if (!qoo_lock_available(server)) {
		row = sheet_add_item(sheet, "lock_after", "Lock the screen", ACT_NONE);
		row->disabled = true;
		snprintf(row->value, sizeof(row->value), "no way to check a password");
	} else {
		static const char *const lock_choices[] = {"Never", "1 min", "5 min", "10 min", "30 min",
			"1 hour", NULL};
		row = sheet_add_choice(sheet, "lock_after", "Lock the screen", ACT_SET_LOCK, lock_choices);
		row->pick = minutes > 0 ? -1 : 0;
		for (int i = 0; i < row->nchoices; i++) {
			row->pick = lock_steps[i] == minutes ? i : row->pick;
		}
		if (row->pick < 0) {
			snprintf(row->value, sizeof(row->value), "After %g minute%s", minutes,
				minutes == 1 ? "" : "s");
		}
	}
	static const char *const sleep_choices[] = {"Off", "5 min", "10 min", "30 min", NULL};
	row = sheet_add_choice(sheet, "sleep_after", "Monitor sleep", ACT_SET_SLEEP, sleep_choices);
	int after = qoo_sleep_minutes(server);
	for (int i = 0; i < row->nchoices; i++) {
		if (sleep_steps[i] == after) {
			row->pick = i;
		}
	}
	snprintf(row->value, sizeof(row->value), "After the last local input");
}

static void build_general(struct qoo_sheet *sheet, struct qoo_server *server) {
	/* Keep the lists for this visit, but show changes made here or by another cursor. */
	if (!sheet->general_loaded) {
		sheet->nstarters = qoo_starters(server, &sheet->starters);
		sheet->nterminals = qoo_terminals(sheet->terminals, CHOICES);
		qoo_terminal_now(server);
		sheet->general_loaded = true;
	}
	struct qoo_person *who = sheet->launcher->cursor->who;
	struct sheet_row *row;
	add_shortcut_style(sheet, server, who);
	static const char *const mods[] = {"Super", "Alt", NULL};
	row = sheet_add_choice(sheet, "mod", "Shortcut key", ACT_SET_MOD, mods);
	row->pick = server->mod == WLR_MODIFIER_ALT;
	snprintf(row->value, sizeof(row->value), "%s", qoo_person_mac(server, who) ?
		"For whoever has qoo's shortcuts" : "Held with another key, for what is qoo's");

	sheet_add_header(sheet, "Apps");
	add_terminal(sheet, server);
	add_switch(sheet, "often", "Often used apps first",
		strcmp(sheet_setting_or_env(server, "often", NULL), "off"), "on", "off");
	static const char *const reopen[] = {"Ask", "In Apps", "Off", NULL};
	const char *how = sheet_setting_or_env(server, "reopen", NULL);
	row = sheet_add_choice(sheet, "reopen", "Reopen apps", ACT_SET_REOPEN, reopen);
	row->pick = !strcmp(how, "off") ? 2 : !strcmp(how, "apps");
	snprintf(row->value, sizeof(row->value), "%s", row->pick == 2 ?
		"Do not save the list of open apps" : row->pick ? "Show the list in Apps after a restart" :
		"Ask which apps to reopen after a restart");
	row = sheet_add_field(sheet, "screenshot", "Screenshot",
		sheet_setting_or_env(server, "screenshot", "QOO_SCREENSHOT"),
		"qoo's own, or a command to run instead", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "screenshot");
	if (server->cliplink) {
		row = add_switch(sheet, "share_clipboard", "Share the clipboard",
			strcmp(sheet_setting_or_env(server, "share_clipboard", "QOO_SHARE_CLIPBOARD"), "off") != 0,
			"on", "off");
		snprintf(row->value, sizeof(row->value), "With the computer this runs on");
	}
	if (qoo_cursor_at_machine(sheet->launcher->cursor) && qoo_machine_shown(server)) {
		row = add_switch(sheet, "mac_handoff", "Use windows on this Mac", qoo_handoff_on(), "on", "off");
		snprintf(row->value, sizeof(row->value), "Each gets a button for it, until a restart");
		if (sheet->for_hands && !qoo_handoff_on()) {
			char how[200];
			snprintf(how, sizeof(how), "qoo cannot tell that this was somebody at the Mac. Press %s+, "
				"on its keyboard to open Settings again, go down to this row with the arrow keys, "
				"and press Return.", qoo_person_mac(server, who) ? "Cmd" :
				server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super");
			sheet_add_text(sheet, how);
		}
	}

	sheet_add_header(sheet, "When nobody is here");
	add_away(sheet, server);

	sheet_add_header(sheet, "On other pages");
	row = sheet_add_item(sheet, "look", "How windows look and move, background, clock…", ACT_OPEN_SETTINGS);
	row->b = PAGE_LOOK;
	row = sheet_add_item(sheet, "size", "Resolution and scale…", ACT_OPEN_SETTINGS);
	row->b = PAGE_SCREENS;
	build_starters(sheet, server);
	sheet_add_text(sheet, "Press Enter to save a text field. qoo saves changes in "
		"~/.config/qoo/settings. You can still use ~/.config/qoo/config. "
		"Environment variables set at startup override both files.");
}

/* The pictures in the usual places, newest first. (Top level only; a folder
 * of thousands is not read to the end.) They are looked for when the page
 * is opened, not every time it is brought up to date. */
#define MAX_PICTURES 24
struct picture {
	char path[256];
	time_t changed;
};
static struct picture pictures[MAX_PICTURES];
static int npictures = -1;

static int newer_picture(const void *a, const void *b) {
	const struct picture *x = a, *y = b;
	return x->changed != y->changed ? (x->changed < y->changed) -
		(x->changed > y->changed) : strcmp(x->path, y->path);
}

static void find_pictures(void) {
	const char *home = getenv("HOME");
	const char *places[] = {"%s/Pictures/Wallpapers", "%s/Pictures",
		"%s/.local/share/backgrounds", "/usr/share/backgrounds"};
	npictures = 0;
	for (size_t p = 0; p < sizeof(places) / sizeof(places[0]); p++) {
		char dir[200];
		if (strchr(places[p], '%')) {
			if (!home) {
				continue;
			}
			snprintf(dir, sizeof(dir), places[p], home);
		} else {
			snprintf(dir, sizeof(dir), "%s", places[p]);
		}
		DIR *d = opendir(dir);
		struct dirent *entry;
		int room = MAX_PICTURES - npictures, n = 0;
		struct picture found[400];
		for (int seen = 0; d && seen < 5000 && n < 400 && (entry = readdir(d)); seen++) {
			const char *name = entry->d_name, *dot = strrchr(name, '.');
			struct stat about;
			if (name[0] == '.' || !dot || (strcasecmp(dot, ".png") &&
					strcasecmp(dot, ".jpg") && strcasecmp(dot, ".jpeg"))) {
				continue;
			}
			if (snprintf(found[n].path, sizeof(found[n].path), "%s/%s", dir, name) <
					(int)sizeof(found[n].path) && stat(found[n].path, &about) == 0 &&
					S_ISREG(about.st_mode)) {
				found[n++].changed = about.st_mtime;
			}
		}
		if (d) {
			closedir(d);
		}
		qsort(found, (size_t)n, sizeof(found[0]), newer_picture);
		for (int i = 0; i < n && room > 0; i++) {
			if (qoo_wallpaper_can_read(found[i].path)) {
				pictures[npictures++] = found[i];
				room--;
			}
		}
	}
}

static void build_look(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *picture = sheet_setting_or_env(server, "wallpaper", "QOO_WALLPAPER");
	bool pictured = picture[0] && !qoo_wallpaper_failed();
	struct sheet_row *row;
	char id[48];

	sheet_add_header(sheet, "Windows");
	add_words(sheet, server, "title_bars", NULL);
	add_words(sheet, server, "title_buttons", NULL);
	add_words(sheet, server, "corners", NULL);
	add_words(sheet, server, "accent", NULL);
	add_switch(sheet, "shadows", "Shadows",
		strcmp(sheet_setting_or_env(server, "shadows", "QOO_SHADOWS"), "off"), "on", "off");
	sheet_add_text(sheet, "The line around a window is in the colour of whoever is in it. "
		"An app that draws its own title bar has its own buttons too.");

	sheet_add_header(sheet, "Movement");
	row = add_words(sheet, server, "animations", NULL);
	row->pick = qoo_anim_on() ? row->pick : 0; // (there is more than one word for that)
	add_switch(sheet, "motion", "Reduce motion",
		!strcmp(sheet_setting_or_env(server, "motion", "QOO_MOTION"), "less"), "less", "full");
	sheet_add_text(sheet, "How windows open, close and go somewhere else, and how desktops "
		"change. With less motion they fade in place. When a screen cannot keep up, qoo does "
		"that by itself for a while.");

	sheet_add_header(sheet, "Pointers");
	row = add_words(sheet, server, "cursor_size", NULL);
	int size = atoi(sheet_setting_or_env(server, "cursor_size", "XCURSOR_SIZE"));
	for (int i = 0; i < row->nchoices; i++) { // (another size is as good as the one below it)
		row->pick = size >= atoi(word_setting("cursor_size")->words[i]) || !i ? i : row->pick;
	}
	sheet_add_text(sheet, "Every qooer's pointer changes at once. An app that draws "
		"its own pointer takes the new size the next time it is opened. Each "
		"qooer's colour and name are on the Qooers page, and each desktop's "
		"colour on the Desktops page.");

	sheet_add_header(sheet, "Clock");
	add_words(sheet, server, "clock", NULL);
	add_switch(sheet, "clock_date", "Show the date",
		strcmp(sheet_setting_or_env(server, "clock_date", "QOO_CLOCK_DATE"), "off"), "on", "off");

	/* (Last: there may be many pictures.) */
	sheet_add_header(sheet, "Background");
	int current = qoo_backdrop_current(server);
	for (int i = 0; i < qoo_backdrop_count(); i++) {
		snprintf(id, sizeof(id), "backdrop-%s", qoo_backdrop_id(i));
		row = sheet_add_item(sheet, id, qoo_backdrop_label(i), ACT_SET_BACKDROP);
		snprintf(row->ref, sizeof(row->ref), "%s", qoo_backdrop_id(i));
		row->check = !pictured && i == current;
		row->one = true;
		row->swatch = true;
		qoo_backdrop_color(i, row->color);
	}
	sheet_add_header(sheet, "Or a picture");
	row = sheet_add_field(sheet, "wallpaper", "Picture file", picture,
		"a PNG or JPEG, such as ~/Pictures/hills.jpg", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "wallpaper");
	if (picture[0] && qoo_wallpaper_failed()) {
		sheet_add_text(sheet, "qoo could not read that file as a PNG or JPEG picture, "
			"so the style above is showing.");
	}
	if (npictures < 0) {
		find_pictures();
	}
	int n = npictures;
	for (int i = 0; i < n; i++) {
		const char *path = pictures[i].path, *name = strrchr(path, '/');
		snprintf(id, sizeof(id), "picture-%d", i + 1);
		row = sheet_add_item(sheet, id, name ? name + 1 : path, ACT_SET_PICTURE);
		row->b = i;
		row->check = pictured && !strcmp(picture, path);
		row->one = true;
	}
	sheet_add_text(sheet, n ? "qoo lists pictures from ~/Pictures, ~/Pictures/Wallpapers and "
		"/usr/share/backgrounds. Pictures fill each screen. Choose a style to replace the picture." :
		"Put pictures in ~/Pictures or ~/Pictures/Wallpapers to see them here. "
		"Pictures fill each screen. Choose a style to replace the picture.");
}

static void build_desktops(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct qoo_output *output;
	struct sheet_row *every = sheet_add_item(sheet, "all-infinite",
		"Every desktop is infinite", ACT_DESK_ALL_INFINITE);
	every->check = qoo_plane_everywhere(server);
	bool own = sheet->launcher->cursor->own;
	char how[480];
	snprintf(how, sizeof(how), "An infinite desktop has no edges. Drag or scroll on empty "
		"space to move around. Use %s and the wheel to zoom, and %s+0 to fit everything. "
		"%s Use the switches below to set this for one desktop at a time.",
		qoo_chord_mod(server, sheet->launcher->cursor),
		qoo_chord_mod(server, sheet->launcher->cursor), own ? "The map is on the main screen." :
		"The map in the corner shows where everything is.");
	sheet_add_text(sheet, how);
	add_words(sheet, server, "minimap", own ? "Map on the main screen" :
		"The map in the corner");
	wl_list_for_each(output, &server->outputs, link) {
		char line[160], id[48];
		snprintf(line, sizeof(line), "%s  ·  %d×%d", output->wlr_output->name,
			output->box.width, output->box.height);
		sheet_add_header(sheet, line);
		for (int d = 0; d < output->ndesktops; d++) {
			snprintf(id, sizeof(id), "desk-%s-%d", output->wlr_output->name, d + 1);
			snprintf(line, sizeof(line), "Desktop %d%s", d + 1,
				d == output->desktop ? "  (showing)" : "");
			if (output->desktop_owner[d] == QOO_VISIT) {
				continue; // (somebody's own is seen there now: that is no desktop to count)
			}
			struct sheet_row *row;
			if (output->desktop_owner[d]) {
				row = sheet_add_item(sheet, id, line, ACT_NONE);
				row->disabled = true;
				snprintf(row->value, sizeof(row->value), "full screen: %.200s",
					output->desktop_names[d]);
				continue;
			}
			row = sheet_add_field(sheet, id, line, output->desktop_names[d],
				"a name, if you want one", ACT_DESK_NAME_SET);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			if (qoo_desktop_removable(output, d)) {
				snprintf(row->tail, sizeof(row->tail), "Remove");
				row->tail_action = ACT_DESK_REMOVE;
			}
			snprintf(id, sizeof(id), "colour-%s-%d", output->wlr_output->name, d + 1);
			row = sheet_add_item(sheet, id, "    Its colour in the bar", ACT_DESK_COLOR);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			sheet_color_of(row, output->desktop_color[d]);
			snprintf(row->value, sizeof(row->value), "%s",
				output->desktop_color[d] ? "" : "none");
			snprintf(id, sizeof(id), "infinite-%s-%d", output->wlr_output->name, d + 1);
			row = sheet_add_item(sheet, id, "    Infinite", ACT_DESK_INFINITE);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			row->check = output->planes[d].on;
		}
		snprintf(id, sizeof(id), "add-%s", output->wlr_output->name);
		struct sheet_row *row = sheet_add_item(sheet, id, "+  New desktop", ACT_DESK_ADD);
		snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		row->b = output->ndesktops - 1;
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	if (own && qoo_compact_bar(sheet->launcher->cursor, sheet->launcher->area.width)) {
		sheet_add_text(sheet, "Tap the current desktop in the bar to choose another. "
			"Search in Apps to find a window.");
		return;
	}
	char keys[480], preview[220];
	const char *mod = qoo_chord_desktop(server, sheet->launcher->cursor);
	snprintf(preview, sizeof(preview), "%s+Up shows them all at once. On a touchpad, "
		"swipe with three fingers: sideways to switch, up to see them all.", mod);
	snprintf(keys, sizeof(keys), "Every screen has its own row of desktops. "
		"Right-click one in the bar for the same things. %s+Left and Right "
		"switch, %s+1…9 go straight to one, and a window you are dragging "
		"comes along. %s", mod, mod, own ?
		"Hover over a desktop in the bar for a preview. Search in Apps to find a window." : preview);
	sheet_add_text(sheet, keys);
}

static void build_windows(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *mod = qoo_chord_mod(server, sheet->launcher->cursor);
	char line[480];
	struct sheet_row *row = sheet_add_item(sheet, "fullscreen",
		"A full-screen app gets a desktop of its own", ACT_SET_FULLSCREEN);
	row->check = server->fullscreen_desktop;
	sheet_add_text(sheet, "The new desktop takes the app’s name and disappears when you leave "
		"full screen. Turn this off to stay on the current desktop. Move the pointer "
		"to the top edge to show the bar.");
	add_switch(sheet, "window_sizes", "Apps open at the size they last had",
		strcmp(sheet_setting_or_env(server, "window_sizes", NULL), "off"), "on", "off");
	sheet_add_text(sheet, "That goes for windows you have made larger or smaller, or that filled "
		"the screen, but not at Home or on a phone. An app that remembers its own size is "
		"left alone.");
	sheet_add_header(sheet, "Snapping");
	snprintf(line, sizeof(line), "Drag a window to a side to fill half the screen, "
		"to a corner for a quarter or to the top to fill the screen. "
		"Press %s+Left or %s+Right for a half, then %s+Up or %s+Down for a quarter, and "
		"again for all of the top or bottom. On a wide screen, Left or Right again gives "
		"a third. All of them are in the window’s menu too.", mod, mod, mod, mod);
	sheet_add_text(sheet, line);
	sheet_add_text(sheet, "Snapping is unavailable on infinite desktops.");
	sheet_add_header(sheet, "Pinning");
	snprintf(line, sizeof(line), "%s+P keeps a window on top of the others.", mod);
	sheet_add_text(sheet, line);
	sheet_add_header(sheet, "Also");
	if (qoo_mac_words(server, sheet->launcher->cursor)) {
		sheet_add_text(sheet, "Ctrl+Cmd+F full screen  ·  Ctrl+Cmd+Up maximize  ·  Cmd+M minimize  ·  "
			"Cmd+Q close  ·  Cmd+Tab next window  ·  Ctrl+Cmd+drag move, Ctrl+Cmd+right-drag resize");
		return;
	}
	snprintf(line, sizeof(line), "%s+Shift+F full screen  ·  %s+F maximize  ·  "
		"%s+M minimize  ·  %s+Q close  ·  %s+Tab next window  ·  %s+drag move, "
		"%s+right-drag resize", mod, mod, mod, mod, mod, mod, mod);
	sheet_add_text(sheet, line);
}

/* One row for somebody: who they are, and where. */
static void add_person(struct qoo_sheet *sheet, struct qoo_person *who,
		struct qoo_cursor *by) {
	char id[48], label[80];
	bool self = by->who == who;
	snprintf(id, sizeof(id), "person-%u", who->id);
	snprintf(label, sizeof(label), "%s%s", qoo_person_called(who), self ? "  (you)" : "");
	struct sheet_row *row = sheet_add_row(sheet, ROW_CHOICE, id, label);
	row->action = ACT_Q_MORE;
	row->disabled = !self; // Only the row with More opens a menu.
	sheet_who_is(row, who);
	sheet_about_words(who, by, "", false, row->value, sizeof(row->value));
	if (who->admin) {
		/* Keep both for a change of size while the page is open. */
		char brief[sizeof(row->value)];
		sheet_about_words(who, by, "", true, brief, sizeof(brief));
		qoo_text_copy(row->hint, sizeof(row->hint), brief);
	}
	if (self) {
		snprintf(row->tail, sizeof(row->tail), "More…");
		row->tail_action = ACT_Q_MORE;
		row->plain_tail = true;
	}
}

/* The share that supplied the invitation knows which doors started. A
 * change here is only for the next start, and leaves current Macs alone. */
static void mac_setting(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *state = server->address_macs;
	bool fixed = !strcmp(state, "macs-fixed-on") || !strcmp(state, "macs-fixed-off");
	bool now = !strcmp(state, "macs-on") || !strcmp(state, "macs-fixed-on");
	const char *why = !server->address[0] ? "Sharing is off" :
		!server->address_signs ? "Needs sign-in" :
		!strcmp(state, "macs-missing") ? "Viewer not installed" :
		!strcmp(state, "macs-failed") ? "Could not start" :
		!fixed && !now && strcmp(state, "macs-off") ? "Status unknown" :
		server->settings_unread ? "Settings unreadable" : NULL;
	struct sheet_row *row = sheet_add_item(sheet, "macs", "Connect a Mac", ACT_SET_TO);
	row->disabled = why || fixed;
	if (why) {
		snprintf(row->value, sizeof(row->value), "%s", why);
		return;
	}
	if (fixed) {
		snprintf(row->value, sizeof(row->value), "%s by qoo-share", now ? "On" : "Off");
	} else {
		const char *saved = qoo_setting_get(server, "macs");
		bool next = saved ? !strcmp(saved, "on") : now;
		row->check = next;
		snprintf(row->ref, sizeof(row->ref), "macs");
		snprintf(row->hint, sizeof(row->hint), "%s", next ? "off" : "on");
		snprintf(row->value, sizeof(row->value), "%s now%s", now ? "On" : "Off",
			server->settings_unsaved ? " · Not saved" : next == now ? "" :
			next ? " · On next time" : " · Off next time");
		sheet_add_text(sheet, "Changes apply next time sharing starts. Only the owner can pair a Mac.");
	}
	if (now) sheet_add_text(sheet, "To disconnect now, use the Connect a Mac page or stop sharing on the Mac.");
}

/* Coming in from a browser (joining.c): the one switch for it, and how it goes. */
static void joining_setting(struct qoo_sheet *sheet, struct qoo_server *server, struct qoo_cursor *by) {
	bool on = qoo_joining_on(server);
	char leaving[160];
	bool here = on && qoo_joining_guests(server, leaving, sizeof(leaving));
	if (sheet->launcher->ending_sharing && here && qoo_joining_may(by)) {
		sheet_add_header(sheet, "End sharing for everyone?");
		sheet_add_text(sheet, leaving);
		sheet_add_item(sheet, "cancel", "Keep sharing", ACT_KEEP_SHARING)->button = true;
		sheet_add_item(sheet, "confirm", "End sharing", ACT_END_SHARING)->danger = true;
		sheet_add_sep(sheet);
		return;
	}
	sheet->launcher->ending_sharing = false;
	if (!qoo_joining_offered(server)) return;
	const char *trouble = qoo_joining_trouble(server);
	struct sheet_row *row = add_switch(sheet, "joining", "People can join from a browser", on, "on", "off");
	row->disabled = !qoo_joining_may(by);
	snprintf(row->value, sizeof(row->value), "%s", row->disabled ? "Change this at the machine" :
		trouble ? server->address[0] ? "Not now" : "Not yet" : on ? "On" : "Off");
	if (trouble) {
		sheet_add_text(sheet, trouble);
	} else if (on) {
		char line[400];
		snprintf(line, sizeof(line), "At %s. To send it, choose Invite… in Qooers.", server->address);
		sheet_add_text(sheet, line);
	} else {
		sheet_add_text(sheet, "People sign in with Tailscale, and you let them in. It stays on after a restart.");
	}
	if (on && (!trouble || here)) sheet_add_text(sheet, "Turning it off ends sharing for everyone here.");
	sheet_add_sep(sheet);
}

/* For admins that is an app of its own (qooers.c); others see who is here. */
static void build_qooers(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	if (qoo_cursor_admin(by)) {
		struct sheet_row *row = sheet_add_item(sheet, "qooers", "Open Qooers", ACT_OPEN_QOOERS);
		row->button = true;
		sheet_add_text(sheet, "See who’s here, invite people and choose what they can use.");
		sheet_add_sep(sheet);
		joining_setting(sheet, server, by);
		sheet_add_item(sheet, "lend", "Lend a cursor to an agent…", ACT_LEND);
		sheet_add_sep(sheet);
		mac_setting(sheet, server);
		return;
	}
	sheet_add_header(sheet, "Here now");
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (qoo_person_cursor(who) || qoo_audience_of(who)) {
			add_person(sheet, who, by);
		}
	}
	sheet_add_text(sheet, "Ask an admin if you need access to a desktop or window.");
	if (!by->who->agent) {
		sheet_add_sep(sheet);
		add_shortcut_style(sheet, server, by->who);
	}
}

/* About starts with the first two sections of this version. The index and
 * the notes it leads to each fit in a sheet, even for a long release. */
enum { NEWS_ALL = -1, NEWS_EARLIER = -2 }; // positive numbers are one-based parts

static void news_link(struct qoo_sheet *sheet, const char *id, const char *label, int to) {
	sheet_add_item(sheet, id, label, ACT_ABOUT)->b = to;
}

static void news_text(struct qoo_sheet *sheet, int i) {
	sheet_add_header(sheet, news[i].title);
	for (const char *const *row = news[i].rows; *row; row++) {
		sheet_add_row(sheet, ROW_TEXT, "", NULL)->paragraph = *row;
	}
}

static void build_about(struct qoo_sheet *sheet) {
	if (!sheet->changes) {
		sheet_add_header(sheet, "qoo " QOO_VERSION "  ·  What’s new");
		news_link(sheet, "all-changes", "All changes by section…", NEWS_ALL);
		int shown = 0;
		for (int i = 0; i < NEWS_CURRENT && shown < 2; i++) {
			if (news[i].part) break;
			if (!news[i].rows[0]) continue; // grouping headings are in the index
			news_text(sheet, i);
			shown++;
		}
		if (NEWS_CURRENT < NEWS_TOTAL) {
			news_link(sheet, "earlier", "Earlier releases…", NEWS_EARLIER);
		}
		sheet_add_text(sheet, "A Wayland compositor where every cursor has its own focus.");
	} else if (sheet->changes < 0) {
		news_link(sheet, "highlights", "‹  What’s new", 0);
		bool earlier = sheet->changes == NEWS_EARLIER;
		int end = earlier ? NEWS_TOTAL : NEWS_CURRENT;
		for (int i = earlier ? NEWS_CURRENT : 0; i < end; i++) {
			if (news[i].part) continue;
			if (!news[i].rows[0]) {
				sheet_add_header(sheet, news[i].title);
			} else {
				char id[32];
				snprintf(id, sizeof(id), "section-%d", i);
				news_link(sheet, id, news[i].title, i + 1);
			}
		}
	} else {
		int i = sheet->changes - 1;
		bool earlier = i >= NEWS_CURRENT;
		news_link(sheet, "sections", earlier ? "‹  Earlier releases" : "‹  All changes by section",
			earlier ? NEWS_EARLIER : NEWS_ALL);
		if (news[i].part) news_link(sheet, "previous", "‹  Previous part", i);
		news_text(sheet, i);
		int end = earlier ? NEWS_TOTAL : NEWS_CURRENT;
		int next = i + 1;
		while (next < end && !news[next].rows[0]) next++;
		if (next < end) {
			news_link(sheet, "next", news[next].part ? "More in this section…" :
				"Next section…", next + 1);
		}
	}
}

/* Is that page for them? */
bool sheet_page_for(struct qoo_cursor *cursor, int page) {
	return qoo_cursor_admin(cursor) || page == PAGE_QOOERS || page == PAGE_ABOUT ||
		(page == PAGE_SCREENS && cursor->own) || (page == PAGE_INPUT && qoo_types_from_afar(cursor));
}

void sheet_build_settings(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	snprintf(sheet->title, sizeof(sheet->title), "Settings");
	/* (How qoo is set up is an admin's to say. Who is here anybody can
	 * see, and what they are called themselves is theirs.) */
	if (!sheet_page_for(cursor, sheet->page) || (sheet->lend && !qoo_cursor_admin(cursor))) {
		if (sheet->install) {
			sheet_lend_leave(server, sheet);
			sheet->install = 0;
		}
		sheet->page = PAGE_QOOERS;
		sheet->lend = false;
		sheet->inner[0] = '\0'; // (Escape is not for a page that they are not at)
	}
	switch (sheet->page) {
	case PAGE_SCREENS: sheet_build_screens(sheet, server, cursor); break;
	case PAGE_INPUT: sheet_build_inputs(sheet, server, cursor); break;
	case PAGE_DESKTOPS: build_desktops(sheet, server); break;
	case PAGE_WINDOWS: build_windows(sheet, server); break;
	case PAGE_QOOERS:
		if (sheet->lend) {
			sheet_build_lend(sheet, server, cursor);
		} else {
			build_qooers(sheet, server, cursor);
		}
		break;
	case PAGE_ABOUT: build_about(sheet); break;
	case PAGE_LOOK: build_look(sheet, server); break;
	default: build_general(sheet, server); break;
	}
}

void sheet_run_setting(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row) {
	struct qoo_server *server = sheet->launcher->cursor->server;
	char text[300];
	switch (action) {
	case ACT_SET_MOD:
		qoo_setting_set(server, "mod", row->cell ? "alt" : "super");
		break;
	case ACT_SET_SHORTCUTS:
		qoo_person_shortcuts(sheet->launcher->cursor->who, row->cell ? QOO_SHORTCUTS_MAC : QOO_SHORTCUTS_QOO);
		break;
	case ACT_SET_LOCK:
		snprintf(text, sizeof(text), "%d", lock_steps[row->cell]);
		qoo_setting_set(server, "lock_after", text);
		break;
	case ACT_SET_SLEEP:
		snprintf(text, sizeof(text), "%d", sleep_steps[row->cell]);
		qoo_setting_set(server, "sleep_after", text);
		break;
	case ACT_SET_FULLSCREEN:
		qoo_setting_set(server, "fullscreen",
			server->fullscreen_desktop ? "window" : "desktop");
		break;
	case ACT_SET_KEY:
		/* (An emptied box is a choice too, for "none" or "the usual one": it
		 * is kept, or the config file's would be back next time.) */
		qoo_setting_set(server, row->ref, row->value);
		break;
	case ACT_SET_TERMINAL:
		if (row->cell >= 0 && row->cell < sheet->nterminals) {
			qoo_setting_set(server, "terminal", sheet->terminals[row->cell]->program);
		}
		break;
	case ACT_SET_REOPEN: {
		static const char *const to[] = {"ask", "apps", "off"};
		qoo_setting_set(server, "reopen", to[row->cell]);
		break;
	}
	case ACT_SET_WORD: {
		const struct word_setting *of = word_setting(row->ref);
		if (of && row->cell >= 0 && row->cell < row->nchoices) {
			qoo_setting_set(server, row->ref, of->words[row->cell]);
		}
		break;
	}
	case ACT_SET_TO:
		/* (The row carries what a click turns the setting to.) */
		if (!strcmp(row->ref, "joining")) {
			qoo_joining_press(sheet->launcher, row->check, false);
		} else if (!strcmp(row->ref, "mac_handoff") && !strcmp(row->hint, "off")) {
			qoo_handoff_switch_off(server);
		} else if (!strcmp(row->ref, "mac_handoff")) { // (on: that takes a hand)
			sheet->for_hands = !qoo_handoff_switch_on(sheet->launcher);
			if (sheet->for_hands && sheet_rebuild(sheet->launcher)) {
				int width, height; // (what there is to do instead comes after that row)
				sheet_layout(sheet->launcher, &width, &height);
				sheet_show(sheet->launcher, sheet->selected + 1);
			}
		} else {
			qoo_setting_set(server, row->ref, row->hint);
		}
		break;
	case ACT_SET_BACKDROP:
		qoo_setting_set(server, "backdrop", row->ref);
		qoo_setting_set(server, "wallpaper", "");
		break;
	case ACT_SET_PICTURE: {
		const char *path = row->b >= 0 && row->b < npictures ?
			pictures[row->b].path : "";
		const char *name = strrchr(path, '/');
		if (name && !strcmp(name + 1, row->label)) { // (still the one the row named)
			qoo_setting_set(server, "wallpaper", path);
		}
		break;
	}
	case ACT_SET_FLAG: {
		const char *now = qoo_setting_get(server, row->ref);
		if (row->b) {
			qoo_setting_set(server, row->ref, now && !strcmp(now, "off") ? NULL : "off");
			break;
		}
		qoo_setting_set(server, row->ref, now && !strcmp(now, "on") ? NULL : "on");
		break;
	}
	case ACT_ABOUT:
		sheet->changes = row->b;
		sheet->scroll = 0;
		sheet->selected = -1;
		break;
	}
}

void sheet_set_page(struct qoo_launcher *launcher, int page) {
	struct qoo_sheet *sheet = launcher->sheet;
	sheet->permissions = 0;
	sheet->launcher->ending_sharing = false;
	sheet->changes = 0;
	sheet->sizes[0] = sheet->typed[0] = sheet->inner[0] = sheet->find[0] = '\0';
	sheet_screens_left(launcher->cursor);
	sheet->page = (page % PAGE_COUNT + PAGE_COUNT) % PAGE_COUNT;
	if (sheet->install) {
		sheet_lend_leave(launcher->cursor->server, sheet);
	}
	sheet->lend = false;
	sheet->install = 0;
	npictures = -1;
	qoo_starters_free(sheet->starters, sheet->nstarters);
	sheet->starters = NULL;
	sheet->nstarters = 0;
	sheet->general_loaded = false;
	sheet->scroll = 0;
	sheet->selected = -1;
	sheet_rebuild(launcher);
	sheet->selected = -1;
	qoo_sheet_render(launcher);
}
