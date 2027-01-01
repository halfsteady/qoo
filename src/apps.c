/*
 * Installed applications, read from freedesktop .desktop files, plus the
 * search that the launcher runs over them.
 */
#include <math.h>
#include <ctype.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

#include "sheet.h"
#include "sound.h"

static bool each_data_dir(bool (*fn)(const char *dir, void *data), void *data);

static char *trimmed(const char *s) {
	while (*s == ' ' || *s == '\t') s++;
	size_t len = strlen(s);
	while (len > 0 && (s[len - 1] == '\n' || s[len - 1] == '\r' ||
			s[len - 1] == ' ' || s[len - 1] == '\t')) {
		len--;
	}
	return strndup(s, len);
}

/* The command as the shell is to have it: the quoted name for %c, and `url` as one
 * argument where the first file or address goes, or at the end if no place is given for
 * it. (Within quotes of its own that place is not one.) Without a URL they are dropped. */
char *qoo_desktop_exec(const char *exec, const char *name, const char *url) {
	GString *cmd = g_string_new(NULL);
	g_autofree char *address = url ? g_shell_quote(url) : NULL;
	char quote = 0;
	for (const char *p = exec; *p; p++) {
		if (*p != '%') {
			if (quote ? *p == quote : *p == '"' || *p == '\'') {
				quote = p > exec && p[-1] == '\\' ? quote : quote ? 0 : *p;
			}
			g_string_append_c(cmd, *p);
		} else if (*++p == '%') {
			g_string_append_c(cmd, '%');
		} else if (*p == 'c') {
			g_autofree char *quoted = g_shell_quote(name);
			g_string_append(cmd, quoted);
		} else if (!*p) {
			break;
		} else if (address && !quote && strchr("uUfF", *p)) {
			g_string_append(cmd, address);
			g_clear_pointer(&address, g_free);
		}
	}
	if (address) {
		g_string_append_printf(cmd, " %s", address);
	}
	return g_strstrip(g_string_free(cmd, false));
}

/*
 * Many apps are one program however often they are started, and some answer
 * a second start with a tab in a window they already have, wherever that
 * is, or with nothing at all. Whoever picks an app from a launcher wants a
 * window in front of them, so qoo asks a running app for one outright. An
 * app says how in its desktop file, as an action called "new-window" (or
 * near enough); for the few that do not, the way is written down here.
 */
static const struct {
	const char *id, *arguments;
} new_window_arguments[] = {
	{"org.xfce.mousepad", "--opening-mode=window"},
	{"mousepad", "--opening-mode=window"},
	{"pluma", "--new-window"},
	{"xed", "--new-window"},
	{"org.x.editor", "--new-window"},
	{"geany", "--new-instance"},
};

/* How well a desktop action's name says "a new window": 0 is not at all. */
static int new_window_action(const char *id, size_t len) {
	char plain[32];
	size_t n = 0;
	for (size_t i = 0; i < len && n + 1 < sizeof(plain); i++) {
		if (id[i] != '-' && id[i] != '_') {
			plain[n++] = (char)tolower((unsigned char)id[i]);
		}
	}
	plain[n] = '\0';
	return !strcmp(plain, "newwindow") ? 2 : !strcmp(plain, "newemptywindow") ? 1 : 0;
}

/* Is it there already? Two different apps may well be called "Calculator",
 * and both belong in the list. One app that is here twice (installed, and in
 * the container as well), or that has the name of one of qoo's own entries,
 * is listed once. */
static bool list_has(struct qoo_app_list *list, const char *name, const char *exec) {
	bool contained = !strncmp(exec, "qoo-app ", 8);
	for (int i = 0; i < list->count; i++) {
		struct qoo_app *app = &list->apps[i];
		if (!strcasecmp(app->name, name) && (!app->id || contained ||
				!strncmp(app->exec, "qoo-app ", 8) || !strcmp(app->exec, exec))) {
			return true;
		}
	}
	return false;
}

/* A desktop file in the person's own directory stands in for the one of the
 * same name in the system's, also where all it says is "do not show this".
 * The ID belongs to seen. Record it before reading the file. */
const char *qoo_desktop_id(GHashTable *seen, const char *file) {
	size_t len = strlen(file);
	if (len < 9 || strcmp(file + len - 8, ".desktop")) return NULL;
	char *id = g_strndup(file, len - 8);
	return g_hash_table_add(seen, id) ? id : NULL;
}

/* Is there a program of this name (or at this path) to run? */
bool qoo_program_exists(const char *name) {
	if (strchr(name, '/')) {
		return access(name, X_OK) == 0;
	}
	const char *dirs = getenv("PATH");
	for (const char *p = dirs && dirs[0] ? dirs : "/usr/local/bin:/usr/bin:/bin"; *p;) {
		size_t len = strcspn(p, ":");
		char full[1024];
		struct stat about;
		if (len > 0 && snprintf(full, sizeof(full), "%.*s/%s", (int)len, p, name) <
				(int)sizeof(full) && stat(full, &about) == 0 &&
				S_ISREG(about.st_mode) && access(full, X_OK) == 0) {
			return true;
		}
		p += len + (p[len] == ':');
	}
	return false;
}

/* Is that word in a list of them? ("GNOME;XFCE;", or "ubuntu:GNOME".) */
bool qoo_word_in(const char *list, const char *word, const char *between) {
	size_t len = strlen(word);
	for (const char *p = list; *p;) {
		size_t n = strcspn(p, between);
		if (n == len && !strncasecmp(p, word, n)) {
			return true;
		}
		p += n + (p[n] != '\0');
	}
	return false;
}

/* Is this desktop in it? (OnlyShowIn, NotShowIn. By what qoo says it is: see main.c.) */
static bool names_this_desktop(const char *list) {
	const char *said = getenv("XDG_CURRENT_DESKTOP");
	char *names = strdup(said ? said : "qoo:wlroots"), *save = NULL;
	bool found = false;
	for (char *name = strtok_r(names, ":", &save); name && !found;
			name = strtok_r(NULL, ":", &save)) {
		found = qoo_word_in(list, name, ";");
	}
	free(names);
	return found;
}

/* ---- categories ---------------------------------------------------------- */

const char *const qoo_category_names[QOO_CATEGORIES] = {
	"Internet", "Utilities", "Office", "Development", "Graphics", "Sound & video", "Games",
	"Education", "System", "On a Mac", "Other", "In a terminal",
};

/* The words of the menu specification. An app can have many: the first of its own that is
 * here says where it is. Those with a `last` are only looked at if none of the others is
 * there: an app that has just these has left out the one it should have had. */
static const struct {
	const char *word;
	enum qoo_category category;
	bool last;
} category_words[] = {
	{"Network", QOO_INTERNET}, {"Utility", QOO_UTILITIES}, {"Office", QOO_OFFICE},
	{"Development", QOO_DEVELOPMENT}, {"Graphics", QOO_GRAPHICS},
	{"AudioVideo", QOO_SOUND_VIDEO}, {"Audio", QOO_SOUND_VIDEO}, {"Video", QOO_SOUND_VIDEO},
	{"Education", QOO_EDUCATION}, {"Science", QOO_EDUCATION},
	{"System", QOO_SYSTEM}, {"Settings", QOO_SYSTEM},
	{"WebBrowser", QOO_INTERNET, true}, {"Email", QOO_INTERNET, true},
	{"Chat", QOO_INTERNET, true}, {"InstantMessaging", QOO_INTERNET, true},
	{"FileTransfer", QOO_INTERNET, true}, {"RemoteAccess", QOO_INTERNET, true},
	{"TextEditor", QOO_UTILITIES, true}, {"Calculator", QOO_UTILITIES, true},
	{"Archiving", QOO_UTILITIES, true}, {"Accessibility", QOO_UTILITIES, true},
	{"WordProcessor", QOO_OFFICE, true}, {"Spreadsheet", QOO_OFFICE, true},
	{"Presentation", QOO_OFFICE, true}, {"Calendar", QOO_OFFICE, true},
	{"IDE", QOO_DEVELOPMENT, true}, {"Debugger", QOO_DEVELOPMENT, true},
	{"RasterGraphics", QOO_GRAPHICS, true}, {"VectorGraphics", QOO_GRAPHICS, true},
	{"Photography", QOO_GRAPHICS, true}, {"3DGraphics", QOO_GRAPHICS, true},
	{"Player", QOO_SOUND_VIDEO, true}, {"Music", QOO_SOUND_VIDEO, true},
	{"Recorder", QOO_SOUND_VIDEO, true}, {"Emulator", QOO_SYSTEM, true},
	{"Monitor", QOO_SYSTEM, true}, {"PackageManager", QOO_SYSTEM, true},
	{"HardwareSettings", QOO_SYSTEM, true},
};

static enum qoo_category category_of(const char *words) {
	/* A game shop says Network first, and a file manager System. That is not where
	 * people look for them; nor for a terminal. */
	if (qoo_word_in(words, "Game", ";")) {
		return QOO_GAMES;
	} else if (qoo_word_in(words, "FileManager", ";") || qoo_word_in(words, "TerminalEmulator", ";")) {
		return QOO_UTILITIES;
	}
	for (int last = 0; last < 2; last++) {
		for (const char *p = words; *p;) {
			size_t n = strcspn(p, ";");
			for (size_t i = 0; i < sizeof(category_words) / sizeof(category_words[0]); i++) {
				if (category_words[i].last == last && strlen(category_words[i].word) == n &&
						!strncasecmp(category_words[i].word, p, n)) {
					return category_words[i].category;
				}
			}
			p += n + (p[n] != '\0');
		}
	}
	return QOO_OTHER;
}

/* The part of its name that says which app it is: "thunar" of org.xfce.thunar. */
static const char *last_part(const char *id) {
	const char *dot = strrchr(id, '.');
	return dot && dot[1] ? dot + 1 : id;
}

/* Some packages have an entry for each part of the app: its settings, a server, a tool
 * that another program starts. Nobody who looks around for an app is after those. */
static bool part_of(const char *id, const char *app) {
	static const char *const parts[] = {"-settings", "-preferences", "-server", "-client",
		"client", "-daemon", "-bulk-rename", "-url-handler", "-open"};
	size_t len = strlen(app);
	if (strncasecmp(id, app, len)) {
		return false;
	}
	for (size_t i = 0; i < sizeof(parts) / sizeof(parts[0]); i++) {
		if (!strcasecmp(id + len, parts[i])) {
			return true;
		}
	}
	return false;
}

/* Put those aside, and the terminal that "Terminal" stands for. They are found by who
 * searches for them. */
static void set_aside(struct qoo_app_list *list, const char *terminal) {
	const struct qoo_terminal *kind = qoo_terminal_kind(terminal);
	for (int i = 0; i < list->count; i++) {
		struct qoo_app *app = &list->apps[i];
		if (!app->id) {
			continue;
		}
		app->aside = qoo_terminal_is(kind, app->id) || !strcasecmp(app->id, "debian-uxterm");
		for (int k = 0; k < list->count && !app->aside; k++) {
			app->aside = k != i && list->apps[k].id &&
				part_of(last_part(app->id), last_part(list->apps[k].id));
		}
	}
}

/* ---- reading them -------------------------------------------------------- */

static struct qoo_app *list_add(struct qoo_app_list *list) {
	list->apps = realloc(list->apps, (list->count + 1) * sizeof(*list->apps));
	struct qoo_app *app = &list->apps[list->count++];
	memset(app, 0, sizeof(*app));
	return app;
}

static void load_desktop_file(struct qoo_app_list *list, const char *path, const char *id,
		bool identifying) {
	FILE *f = fopen(path, "r");
	if (!f) {
		return;
	}
	char line[2048];
	char *name = NULL, *generic = NULL, *comment = NULL, *icon = NULL;
	char *wm_class = NULL, *categories = NULL;
	g_autofree char *command = NULL, *action_command = NULL;
	bool mac = false, web = false;
	bool in_entry = false, hidden = false, terminal = false, is_app = false;
	int in_action = 0, action = 0; // how well this group, and the one kept, fit
	while (fgets(line, sizeof(line), f)) {
		if (line[0] == '[') {
			in_entry = !strncmp(line, "[Desktop Entry]", 15);
			in_action = 0;
			if (!strncmp(line, "[Desktop Action ", 16)) {
				in_action = new_window_action(line + 16, strcspn(line + 16, "]\r\n"));
			}
			continue;
		}
		char *eq = strchr(line, '=');
		if (!eq || (!in_entry && !in_action)) {
			continue;
		}
		*eq = '\0';
		char *key = trimmed(line), *value = trimmed(eq + 1);
		if (in_action) {
			if (!strcmp(key, "Exec") && in_action > action && value[0]) {
				free(action_command);
				action_command = strdup(value);
				action = in_action;
			}
		} else if (!strcmp(key, "Name") && !name) {
			name = strdup(value);
		} else if (!strcmp(key, "GenericName") && !generic) {
			generic = strdup(value);
		} else if (!strcmp(key, "Comment") && !comment) {
			comment = strdup(value);
		} else if (!strcmp(key, "Exec") && !command) {
			command = strdup(value);
		} else if (!strcmp(key, "Icon") && !icon) {
			icon = strdup(value);
		} else if (!strcmp(key, "StartupWMClass") && !wm_class) {
			wm_class = strdup(value);
		} else if (!strcmp(key, "Type")) {
			is_app = !strcmp(value, "Application");
		} else if (!strcmp(key, "Terminal")) {
			terminal = !strcmp(value, "true");
		} else if ((!strcmp(key, "NoDisplay") || !strcmp(key, "Hidden")) &&
				!strcmp(value, "true")) {
			hidden = true;
		} else if (!strcmp(key, "TryExec") && value[0] && !qoo_program_exists(value)) {
			hidden = true; // what it starts is not installed
		} else if (!strcmp(key, "OnlyShowIn") && !names_this_desktop(value)) {
			hidden = true; // belongs to some other desktop environment
		} else if (!strcmp(key, "NotShowIn") && names_this_desktop(value)) {
			hidden = true;
		} else if (!strcmp(key, "Categories") && !categories) {
			categories = strdup(value);
		} else if (!strcmp(key, "MimeType")) {
			web = qoo_word_in(value, QOO_WEB, ";");
		} else if (!strcmp(key, "X-Qoo-Mac")) {
			mac = true;
		}
		free(key);
		free(value);
	}
	fclose(f);
	/* Name may follow Exec, even the one in a new-window action. */
	char *exec = name && command ? qoo_desktop_exec(command, name, NULL) : NULL;
	char *new_window = name && action_command ? qoo_desktop_exec(action_command, name, NULL) : NULL;
	enum qoo_category category = mac ? QOO_ON_A_MAC : terminal ? QOO_IN_A_TERMINAL :
		category_of(categories ? categories : "");
	bool emulator = categories && qoo_word_in(categories, "TerminalEmulator", ";");
	free(categories);

	if (is_app && (identifying || !hidden) && name && name[0] && exec && exec[0] &&
			(!list->contained || !strncmp(exec, "qoo-app ", 8)) &&
			(identifying || !list_has(list, name, exec))) {
		struct qoo_app *app = list_add(list);
		app->name = name;
		app->detail = generic ? generic : comment;
		if (generic && comment) {
			free(comment);
		}
		app->exec = exec;
		app->command = g_steal_pointer(&command);
		app->web = web;
		app->icon = icon;
		app->wm_class = wm_class;
		app->id = strdup(id);
		app->terminal = terminal;
		app->emulator = emulator;
		app->category = category;
		for (size_t i = 0; !new_window && i < sizeof(new_window_arguments) /
				sizeof(new_window_arguments[0]); i++) {
			if (!strcasecmp(app->id, new_window_arguments[i].id)) {
				size_t size = strlen(exec) + strlen(new_window_arguments[i].arguments) + 2;
				new_window = malloc(size);
				snprintf(new_window, size, "%s %s", exec, new_window_arguments[i].arguments);
			}
		}
		/* (One that is told to be a process of its own opens a window of its own.) */
		const struct qoo_terminal *kind = qoo_terminal_kind(exec);
		if (kind && kind->alone) {
			char *shared = strstr(exec, " --gtk-single-instance=true");
			if (shared) {
				size_t len = strlen(" --gtk-single-instance=true");
				memmove(shared, shared + len, strlen(shared + len) + 1);
			}
			free(new_window);
			new_window = NULL;
		}
		app->new_window = new_window;
		return;
	}
	free(new_window);
	free(wm_class);
	free(name);
	free(generic);
	free(comment);
	free(exec);
	free(icon);
}

struct app_scan {
	struct qoo_app_list *list;
	GHashTable *seen;
	bool identifying;
};

static bool load_dir(const char *data_dir, void *data) {
	struct app_scan *scan = data;
	char dir[1024];
	snprintf(dir, sizeof(dir), "%s/applications", data_dir);
	DIR *d = opendir(dir);
	if (!d) return false;
	struct dirent *entry;
	while ((entry = readdir(d))) {
		const char *id = qoo_desktop_id(scan->seen, entry->d_name);
		if (!id) continue;
		char path[2048];
		snprintf(path, sizeof(path), "%s/%s", dir, entry->d_name);
		load_desktop_file(scan->list, path, id, scan->identifying);
	}
	closedir(d);
	return false; // keep going: every directory contributes
}

static void scan_entries(struct qoo_app_list *list, bool identifying) {
	struct app_scan scan = {list, g_hash_table_new_full(g_str_hash, g_str_equal, g_free, NULL), identifying};
	each_data_dir(load_dir, &scan);
	g_hash_table_destroy(scan.seen);
}

static int compare_names(const void *a, const void *b) {
	const struct qoo_app *x = a, *y = b;
	if (x->builtin != y->builtin) {
		return x->builtin - y->builtin; // "Quit" sorts last
	}
	return strcasecmp(x->name, y->name);
}

/* The apps a launcher offers. One opened by a cursor that is lent to a
 * program (not "session") leaves out the settings, and what locks the session ("locks",
 * for whoever is there or has the say) or ends it ("ends", for admins); one that goes from
 * desktop to desktop by itself, the picture of all of them ("overview"); and
 * where what it starts runs in a container ("contained"), what is not there. */
static struct qoo_app_list *read_apps(struct qoo_server *server, bool session,
		bool locks, bool ends, bool overview, bool contained) {
	struct qoo_app_list *list = calloc(1, sizeof(*list));

	struct qoo_app *app = list_add(list);
	app->name = strdup("Terminal");
	const char *terminal = contained ? "foot" : qoo_terminal_now(server);
	const struct qoo_terminal *kind = qoo_terminal_kind(terminal);
	char detail[64];
	snprintf(detail, sizeof(detail), "Command line%s%s", kind ? ", in " : "", kind ? kind->name : "");
	app->detail = strdup(terminal[0] ? detail : "None is installed");
	app->exec = strdup(terminal);
	app->category = QOO_UTILITIES;
	/* Use the terminal program's own icon when it has one. */
	size_t len;
	const char *program = qoo_program_of(terminal, &len);
	char *named = strndup(program, len), *slash = strrchr(named, '/');
	const char *icon = slash ? slash + 1 : named;
	app->icon = strdup(kind && qoo_icon(kind->id) ? kind->id : qoo_icon(icon) ? icon :
		"utilities-terminal");
	free(named);

	list->contained = contained;
	scan_entries(list, false);
	set_aside(list, terminal);

	/* The keyboard reference is also for those who may open no apps. */
	app = list_add(list);
	app->name = strdup("Shortcuts");
	app->detail = strdup("Find the keys for an action");
	app->exec = strdup("");
	app->icon = strdup("qoo-shortcuts");
	app->builtin = QOO_APP_SHORTCUTS;

	if (locks && qoo_lock_available(server)) {
		app = list_add(list);
		app->name = strdup("Lock screen");
		app->detail = strdup("Cover the desktop until the password is typed");
		app->exec = strdup("");
		app->icon = strdup("qoo-lock");
		app->builtin = QOO_APP_LOCK;
	}

	if (session && overview) {
		app = list_add(list);
		app->name = strdup("Desktops");
		app->detail = strdup("All of them at once, and what is open on each");
		app->exec = strdup("");
		app->icon = strdup("qoo-desktops");
		app->builtin = QOO_APP_DESKTOPS;
	}

	if (session) {
		app = list_add(list);
		app->name = strdup("Running");
		app->detail = strdup("What is open on every desktop, who is here and how the machine is doing");
		app->exec = strdup("");
		app->icon = strdup("qoo-running");
		app->builtin = QOO_APP_RUNNING;
		app = list_add(list);
		app->name = strdup("Notifications");
		app->detail = strdup("The recent ones, and Do not disturb");
		app->exec = strdup("");
		app->icon = strdup("qoo-notices");
		app->builtin = QOO_APP_NOTICES;
		static const char *const capture[] = {"screenshot", "screen capture", NULL};
		app = list_add(list);
		app->name = strdup("Take a screenshot…");
		app->detail = strdup("The same as pressing Print");
		app->exec = strdup("");
		app->icon = strdup("qoo-screenshot");
		app->builtin = QOO_APP_SCREENSHOT;
		app->words = capture;
		int level;
		bool muted;
		if (locks && qoo_sound_now(&level, &muted)) { // (for who hears it: see qoo_sound_may)
			app = list_add(list);
			app->name = strdup("Sound");
			app->detail = strdup("How loud it is, where it comes out, and what is playing");
			app->exec = strdup("");
			app->icon = strdup("qoo-sound");
			app->builtin = QOO_APP_SOUND;
		}
		app = list_add(list);
		app->name = strdup("Settings");
		app->detail = strdup(ends ? "Display resolution, desktops, qooers and agents" :
			"Who is here, and about qoo") /* (which is all there is of it for others) */;
		app->exec = strdup("");
		app->icon = strdup("qoo-settings");
		app->builtin = QOO_APP_SETTINGS;
		app = list_add(list);
		app->name = strdup("Qooers");
		app->detail = strdup(ends ? "Who is here, and what each of them may do" :
			"Who is here");
		app->exec = strdup("");
		app->icon = strdup("qoo-qooers");
		app->builtin = QOO_APP_QOOERS;
		app = list_add(list);
		app->name = strdup("Mine");
		app->detail = strdup("What I have open, on every desktop, and who else may use it");
		app->exec = strdup("");
		app->icon = strdup("qoo-mine");
		app->builtin = QOO_APP_MINE;
		if (qoo_widgets_there(server)) {
			app = list_add(list);
			app->name = strdup("Widgets");
			app->detail = strdup("Add one to this desktop, or say what you would like");
			app->exec = strdup("");
			app->icon = strdup("qoo-widgets");
			app->builtin = QOO_APP_WIDGETS;
		}
	}

	if (ends) {
		app = list_add(list);
		app->name = strdup("Quit qoo");
		app->detail = strdup("End this session");
		app->exec = strdup("");
		app->icon = strdup("qoo-quit");
		app->builtin = QOO_APP_QUIT;
		/* (These two are not listed. Whoever types them finds them.) */
		if (qoo_power_can(server, QOO_POWER_OFF)) {
			app = list_add(list);
			app->name = strdup("Shut down");
			app->detail = strdup("Switch the computer off");
			app->exec = strdup("");
			app->icon = strdup("qoo-quit");
			app->builtin = QOO_APP_SHUT_DOWN;
		}
		if (qoo_power_can(server, QOO_REBOOT)) {
			app = list_add(list);
			app->name = strdup("Restart the computer");
			app->detail = strdup("Switch it off and on again");
			app->exec = strdup("");
			app->icon = strdup("qoo-restart");
			app->builtin = QOO_APP_REBOOT;
		}
	}

	qsort(list->apps, list->count, sizeof(*list->apps), compare_names);
	return list;
}

/* The pages of Settings that are for them. They are not listed: whoever types what is on
 * one goes straight to it. (That of the qooers is an app of its own.) */
void qoo_apps_add_pages(struct qoo_app_list *list, struct qoo_cursor *cursor) {
	static const struct {
		int page;
		const char *name, *detail, *words[20]; // end with NULL
	} pages[] = {
		{PAGE_GENERAL, NULL, "Settings: shortcuts, terminal, lock and what starts with qoo",
			{"shortcuts", "shortcut key", "sleep", "autostart", "startup", "start with qoo",
			"default terminal", "terminal command", "reopen apps", "often used",
			"mac", "mac shortcuts"}},
		{PAGE_LOOK, NULL, "Settings: windows, movement, pointers, clock and background",
			{"wallpaper", "background", "clock", "animations", "theme", "pointer size",
			"cursor size", "shadows", "title bars", "title buttons", "round corners", "corners",
			"movement", "reduce motion", "motion"}},
		{PAGE_SCREENS, NULL, "Settings: resolution, scale and rotation",
			{"resolution", "displays", "display", "monitors", "monitor", "scale", "scaling",
			"rotation", "refresh rate"}},
		{PAGE_INPUT, NULL, "Settings: speed, scrolling, clicks and layouts",
			{"keyboard", "keyboard layout", "trackpad", "touchpad", "scrolling",
			"natural scrolling", "tap to click", "pointer speed", "mouse speed", "input",
			"layout", "repeat", "key repeat", "caps lock", "compose", "acceleration", "scroll speed"}},
		{PAGE_DESKTOPS, NULL, "Settings: names, colours and infinite desktops",
			{"infinite desktops", "workspaces", "minimap"}},
		{PAGE_WINDOWS, NULL, "Settings: full screen, sizes and snapping",
			{"snapping", "full screen", "fullscreen", "tiling", "window size", "pinning"}},
		{PAGE_ABOUT, "About qoo", "Settings: the version, and what is new",
			{"version", "new", "what's new", "what’s new", "whats new", "changes", "changelog"}},
	};
	for (size_t i = 0; i < sizeof(pages) / sizeof(pages[0]); i++) {
		if (!sheet_page_for(cursor, pages[i].page)) {
			continue;
		}
		struct qoo_app *app = list_add(list);
		app->name = strdup(pages[i].name ? pages[i].name : sheet_page_names[pages[i].page]);
		app->detail = strdup(pages[i].detail);
		app->exec = strdup("");
		app->icon = strdup("qoo-settings");
		app->builtin = QOO_APP_PAGE;
		app->page = sheet_page_ids[pages[i].page];
		app->words = pages[i].words;
	}
}

void qoo_apps_free(struct qoo_app_list *list) {
	if (!list) {
		return;
	}
	for (int i = 0; i < list->count; i++) {
		struct qoo_app *app = &list->apps[i];
		free(app->name);
		free(app->detail);
		free(app->exec);
		free(app->command);
		free(app->icon);
		free(app->id);
		free(app->wm_class);
		free(app->new_window);
	}
	free(list->apps);
	free(list);
}

/* ---- search ------------------------------------------------------------ */

static const char *find_nocase(const char *haystack, const char *needle) {
	return haystack ? strcasestr(haystack, needle) : NULL;
}

/* Is it in there at the start of a word? ("top" is not in "desktop".) */
static bool starts_a_word(const char *text, const char *query) {
	for (const char *hit = find_nocase(text, query); hit;
			hit = find_nocase(hit + 1, query)) {
		if (hit == text || !isalnum((unsigned char)hit[-1])) {
			return true;
		}
	}
	return false;
}

static bool is_subsequence(const char *text, const char *query) {
	for (; *text && *query; text++) {
		if (tolower((unsigned char)*text) == tolower((unsigned char)*query)) {
			query++;
		}
	}
	return *query == '\0';
}

static int score_app(const struct qoo_app *app, const char *query) {
	if (app->builtin == QOO_APP_PAGE && strlen(query) < 3) {
		return 0; // (there are apps enough with a letter or two of it)
	}
	const char *hit = find_nocase(app->name, query);
	static const char *const running[] = {"tasks", "task manager", "activity", "processes",
		"system monitor", "battery", "open apps", NULL}; // (what others call it)
	for (int i = 0; app->builtin == QOO_APP_RUNNING && running[i]; i++) {
		if (strlen(query) >= 4 && find_nocase(running[i], query) == running[i]) return 90;
	}
	if (app->builtin == QOO_APP_SHORTCUTS && (!strcasecmp(query, "keys") ||
			!strcasecmp(query, "keyboard") || (hit == app->name && strlen(query) >= 5))) {
		return 110; // ahead of installed apps such as Keyboard Settings
	}
	/* (Not to be left to the programs of those names, which do not ask. Until the whole of
	 * it is there, an app whose name begins like that comes first.) */
	static const struct {
		enum qoo_app_builtin builtin;
		const char *word;
	} others[] = {{QOO_APP_SHUT_DOWN, "shutdown"}, {QOO_APP_SHUT_DOWN, "poweroff"},
		{QOO_APP_SHUT_DOWN, "power off"}, {QOO_APP_SHUT_DOWN, "turn off"},
		{QOO_APP_SHUT_DOWN, "switch off"}, {QOO_APP_SHUT_DOWN, "halt"}, {QOO_APP_REBOOT, "reboot"},
		{QOO_APP_SETTINGS, "control panel"}, {QOO_APP_NOTICES, "alerts"},
		{QOO_APP_SOUND, "volume"}, {QOO_APP_SOUND, "volume control"}, {QOO_APP_SOUND, "mute"},
		{QOO_APP_SOUND, "audio"}, {QOO_APP_SOUND, "microphone"}, {QOO_APP_SOUND, "speaker"}};
	for (size_t i = 0; i < sizeof(others) / sizeof(others[0]); i++) {
		if (app->builtin == others[i].builtin && strlen(query) >= 4 &&
				!strncasecmp(others[i].word, query, strlen(query))) {
			return others[i].word[strlen(query)] ? 90 : 110;
		}
	}
	/* Installed apps come first in a tie with a page. Keep power actions above both. */
	if (app->builtin == QOO_APP_NORMAL && !strcasecmp(app->name, query)) {
		return 105;
	}
	int word = 0;
	for (int i = 0; app->words && app->words[i]; i++) {
		if (!strcasecmp(app->words[i], query)) return 105;
		if (strlen(query) >= 4 && !strncasecmp(app->words[i], query, strlen(query))) {
			word = 90;
		}
	}
	if (word) {
		return word;
	}
	if (hit == app->name) {
		return 100; // name starts with it
	}
	if (hit && (hit[-1] == ' ' || hit[-1] == '-')) {
		return 80;  // a later word starts with it
	}
	if (hit) { // ("top" is a program, and not how anybody asks for the Desktops)
		return app->builtin == QOO_APP_NORMAL ? 60 : 30;
	}
	if (starts_a_word(app->detail, query) || starts_a_word(app->exec, query)) {
		return 30;
	}
	/* (A letter or two are in nearly everything, in that order.) */
	return strlen(query) >= 3 && is_subsequence(app->name, query) ? 10 : 0;
}

/* Also available when they may open no apps, and only by searching. */
bool qoo_app_looks(const struct qoo_app *app) {
	return app->builtin == QOO_APP_SHORTCUTS || app->builtin == QOO_APP_RUNNING ||
		app->builtin == QOO_APP_NOTICES || app->builtin == QOO_APP_SOUND ||
		app->builtin == QOO_APP_SCREENSHOT;
}

/* Fill out[] with indices of the apps matching query, best first. *best_score
 * says how good the first one is: 60 and up, the query is in its name. */
int qoo_apps_filter(struct qoo_app_list *list, const char *query, bool find_only,
		int *out, int max, int *best_score) {
	int n = 0;
	*best_score = 0;
	for (int i = 0; i < list->count; i++) {
		struct qoo_app *app = &list->apps[i];
		if (find_only && (!query[0] || !qoo_app_looks(app))) {
			app->score = 0;
		} else {
			app->score = query[0] ? score_app(app, query) : 1;
		}
	}
	/* The list is alphabetical; a stable selection keeps ties that way. */
	for (int rank = 0; rank < list->count && n < max; rank++) {
		int best = -1;
		for (int i = 0; i < list->count; i++) {
			if (list->apps[i].score > 0 &&
					(best < 0 || list->apps[i].score > list->apps[best].score)) {
				best = i;
			}
		}
		if (best < 0) {
			break;
		}
		if (n == 0) {
			*best_score = list->apps[best].score;
		}
		out[n++] = best;
		list->apps[best].score = -1;
	}
	return n;
}

/* Those of one category, or (-1) all of them, category by category. The list is in the
 * order of the alphabet. */
int qoo_apps_browse(const struct qoo_app_list *list, int category, int *out, int max) {
	int n = 0;
	for (int c = category < 0 ? 0 : category; c <= (category < 0 ? QOO_CATEGORIES - 1 : category); c++) {
		for (int i = 0; i < list->count && n < max; i++) {
			const struct qoo_app *app = &list->apps[i];
			if (app->builtin == QOO_APP_NORMAL && !app->aside && (int)app->category == c) {
				out[n++] = i;
			}
		}
	}
	return n;
}

/* What it is called where something is kept of it: its desktop file, but for the terminal,
 * which is whatever the settings say. */
const char *qoo_app_key(const struct qoo_app *app) {
	return app->id ? app->id : "qoo.terminal";
}

/* ---- icons ------------------------------------------------------------- */

struct icon_entry {
	char *name;
	cairo_surface_t *surface; // NULL: looked for and not found
};
static struct icon_entry *icon_cache;
static int icon_count;

static void drawn_forget(const char *name);

#define ICON_CACHE_MOST 400
#define ICON_FILE_MOST (4 * 1024 * 1024)
#define ICON_SIDE_MOST 2048
#define ICON_SIDE_KEPT 128 // (they are drawn a good deal smaller than that)

/* What is kept of a large one: 400 of them are kept, and each could be 16 MB. */
static cairo_surface_t *icon_kept(cairo_surface_t *surface) {
	int w = cairo_image_surface_get_width(surface);
	int h = cairo_image_surface_get_height(surface);
	int to_w = w < ICON_SIDE_KEPT ? w : ICON_SIDE_KEPT;
	int to_h = h < ICON_SIDE_KEPT ? h : ICON_SIDE_KEPT;
	if (w == to_w && h == to_h) {
		return surface;
	}
	cairo_surface_t *kept = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, to_w, to_h);
	cairo_t *cr = cairo_create(kept);
	cairo_scale(cr, (double)to_w / w, (double)to_h / h);
	cairo_set_source_surface(cr, surface, 0, 0);
	cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
	cairo_paint(cr);
	bool good = cairo_status(cr) == CAIRO_STATUS_SUCCESS;
	cairo_destroy(cr);
	cairo_surface_destroy(surface);
	if (!good) {
		cairo_surface_destroy(kept);
		return NULL;
	}
	return kept;
}

/* (Any app can name a file here, as its icon or its notification's, and it
 * is read while everyone waits. So: an ordinary file, not a pipe that never
 * says anything, and a picture of a size an icon could be.) */
cairo_surface_t *qoo_icon_file(const char *path) {
	struct stat about;
	if (stat(path, &about) != 0 || !S_ISREG(about.st_mode) ||
			about.st_size > ICON_FILE_MOST) {
		return NULL;
	}
	unsigned char head[24];
	FILE *file = fopen(path, "rbe");
	if (!file) {
		return NULL;
	}
	size_t n = fread(head, 1, sizeof(head), file);
	fclose(file);
	uint32_t w = n == sizeof(head) ? (uint32_t)head[16] << 24 | (uint32_t)head[17] << 16 |
		(uint32_t)head[18] << 8 | head[19] : 0;
	uint32_t h = n == sizeof(head) ? (uint32_t)head[20] << 24 | (uint32_t)head[21] << 16 |
		(uint32_t)head[22] << 8 | head[23] : 0;
	if (memcmp(head, "\x89PNG\r\n\x1a\n", n < 8 ? n : 8) || w == 0 || h == 0 ||
			w > ICON_SIDE_MOST || h > ICON_SIDE_MOST) {
		return NULL;
	}
	cairo_surface_t *surface = cairo_image_surface_create_from_png(path);
	if (cairo_surface_status(surface) == CAIRO_STATUS_SUCCESS) {
		return icon_kept(surface);
	}
	cairo_surface_destroy(surface);
	return NULL;
}

/* Call fn(dir) for each freedesktop data directory, most specific first,
 * until it returns true. */
static bool each_data_dir(bool (*fn)(const char *dir, void *data), void *data) {
	char buf[1024];
	const char *home = getenv("HOME");
	const char *data_home = getenv("XDG_DATA_HOME");
	if (data_home && data_home[0]) {
		snprintf(buf, sizeof(buf), "%s", data_home);
	} else if (home) {
		snprintf(buf, sizeof(buf), "%s/.local/share", home);
	} else {
		buf[0] = '\0';
	}
	if (buf[0] && fn(buf, data)) {
		return true;
	}
	const char *data_dirs = getenv("XDG_DATA_DIRS");
	char *dirs = strdup(data_dirs && data_dirs[0] ? data_dirs :
		"/usr/local/share:/usr/share");
	char *save = NULL;
	bool done = false;
	for (char *dir = strtok_r(dirs, ":", &save); dir && !done;
			dir = strtok_r(NULL, ":", &save)) {
		done = fn(dir, data);
	}
	free(dirs);
	return done;
}

/* An icon of one colour, for a theme to give it one. Black would not be seen here. */
static cairo_surface_t *lighten(cairo_surface_t *surface) {
	if (surface) {
		cairo_t *cr = cairo_create(surface);
		cairo_set_operator(cr, CAIRO_OPERATOR_IN);
		cairo_set_source_rgb(cr, 0.86, 0.88, 0.92);
		cairo_paint(cr);
		cairo_destroy(cr);
	}
	return surface;
}

/* From the file that somebody named, or that a theme has. */
static cairo_surface_t *icon_read(const char *name, const char *path) {
	size_t len = strlen(path);
	if (len < 4 || strcasecmp(path + len - 4, ".svg")) {
		return qoo_icon_file(path);
	}
	cairo_surface_t *surface = qoo_svg_read(name, path);
	return len > 13 && !strcasecmp(path + len - 13, "-symbolic.svg") ? lighten(surface) : surface;
}

struct icon_search {
	const char *name;
	int pass;
	cairo_surface_t *surface;
};

static bool icon_search_dir(const char *dir, void *data) {
	/* (A drawing if there is no picture, and one of those that have no colours last.) */
	static const char *const patterns[] = {
		"%s/icons/hicolor/48x48/apps/%s.png",
		"%s/icons/hicolor/64x64/apps/%s.png",
		"%s/icons/hicolor/128x128/apps/%s.png",
		"%s/icons/hicolor/32x32/apps/%s.png",
		"%s/icons/hicolor/256x256/apps/%s.png",
		"%s/icons/Adwaita/48x48/apps/%s.png",
		"%s/icons/Adwaita/48x48/legacy/%s.png",
		"%s/pixmaps/%s.png",
		NULL,
		"%s/icons/hicolor/scalable/apps/%s.svg",
		"%s/icons/Adwaita/scalable/apps/%s.svg",
		"%s/pixmaps/%s.svg",
		NULL,
		"%s/icons/hicolor/symbolic/apps/%s-symbolic.svg",
		"%s/icons/Adwaita/symbolic/apps/%s-symbolic.svg",
		"%s/icons/Adwaita/symbolic/legacy/%s-symbolic.svg",
	};
	struct icon_search *search = data;
	char path[1280];
	int pass = 0;
	for (size_t i = 0; i < sizeof(patterns) / sizeof(patterns[0]); i++) {
		if (!patterns[i]) {
			pass++;
		} else if (pass == search->pass) {
			snprintf(path, sizeof(path), patterns[i], dir, search->name);
			search->surface = icon_read(search->name, path);
			if (search->surface || (pass && access(path, R_OK) == 0)) {
				return true; // (or it is on its way)
			}
		}
	}
	return false;
}

/* Use the same name in both caches and when an SVG finishes drawing. */
static const char *icon_key(const char *name) {
	return name && !strncmp(name, "file://", 7) ? name + 7 : name;
}

static cairo_surface_t *icon_load(const char *name) {
	if (strchr(name, '/')) {
		return name[0] == '/' ? icon_read(name, name) : NULL;
	}
	struct icon_search search = {.name = name};
	while (search.pass < 3 && !each_data_dir(icon_search_dir, &search)) {
		search.pass++;
	}
	return search.surface;
}

/* An icon by name (as in a .desktop file) or by path, a PNG or (svg.c) an
 * SVG; NULL means the caller should draw a lettered tile instead.
 * Results are cached (use it at once: the oldest make room for new ones). */
cairo_surface_t *qoo_icon(const char *name) {
	name = icon_key(name);
	if (!name || !name[0]) {
		return NULL;
	}
	for (int i = 0; i < icon_count; i++) {
		if (!strcmp(icon_cache[i].name, name)) {
			return icon_cache[i].surface;
		}
	}
	if (icon_count == ICON_CACHE_MOST) {
		drawn_forget(icon_cache[0].name);
		free(icon_cache[0].name);
		if (icon_cache[0].surface) {
			cairo_surface_destroy(icon_cache[0].surface);
		}
		memmove(icon_cache, icon_cache + 1, --icon_count * sizeof(*icon_cache));
	}
	icon_cache = realloc(icon_cache, (icon_count + 1) * sizeof(*icon_cache));
	icon_cache[icon_count].name = strdup(name);
	icon_cache[icon_count].surface = icon_load(name);
	return icon_cache[icon_count++].surface;
}

static void known_icon(const char *name);

/* A drawing has been made into a picture: look for it again. */
void qoo_icon_arrived(const char *name) {
	for (int i = 0; i < icon_count; i++) {
		if (!strcmp(icon_cache[i].name, name)) {
			drawn_forget(name);
			free(icon_cache[i].name);
			if (icon_cache[i].surface) {
				cairo_surface_destroy(icon_cache[i].surface);
			}
			memmove(icon_cache + i, icon_cache + i + 1, (size_t)(--icon_count - i) * sizeof(*icon_cache));
			break;
		}
	}
	known_icon(name);
}

/*
 * The icon name for a window, from its app id. An app id is normally the
 * name of the app's .desktop file; some apps use their program name or
 * window class instead. The answer is remembered per app id.
 */
struct known {
	char *app_id;
	char *icon; // NULL: it has none
	char *name; // NULL: not an app there is an entry for
};

static struct known *known;
static int nknown;

/* (An app without an entry can still have an icon of its name.) */
static void known_icon(const char *name) {
	for (int i = 0; i < nknown; i++) {
		if (!known[i].icon && !strcmp(known[i].app_id, name)) {
			known[i].icon = strdup(name);
		}
	}
}

static const struct qoo_app *match_id(const char *app_id, struct qoo_app_list *list) {
	for (int pass = 0; pass < 3; pass++) {
		for (int i = 0; i < list->count; i++) {
			struct qoo_app *app = &list->apps[i];
			if (!app->id || !app->exec) {
				continue;
			}
			const char *program = app->exec;
			if (!strncmp(program, "qoo-app ", 8)) {
				program += 8; // launched through the container wrapper
			}
			size_t word = strcspn(program, " ");
			for (size_t k = 0; k < word; k++) {
				if (program[k] == '/') {
					program += k + 1;
					word -= k + 1;
					k = (size_t)-1;
				}
			}
			size_t len = strlen(app_id);
			bool match =
				pass == 0 ? !strcasecmp(app->id, app_id) :
				pass == 1 ? app->wm_class && !strcasecmp(app->wm_class, app_id) :
				/* "thunar" for org.xfce.thunar, or the program's own name */
				(strlen(app->id) > len &&
					!strcasecmp(app->id + strlen(app->id) - len, app_id) &&
					app->id[strlen(app->id) - len - 1] == '.') ||
				(!strncasecmp(program, app_id, len) &&
					(program[len] == ' ' || program[len] == '\0'));
			if (match) return app;
		}
	}
	return NULL;
}

/* The hardware bundle uses its own foot without installing a desktop
 * entry. For other terminals use the window's desktop entry, including
 * ones hidden from Apps or sharing the built-in name "Terminal". */
bool qoo_terminal_app(const char *id, struct qoo_app_list **entries) {
	if (!id || !id[0]) return false;
	if (!strcasecmp(id, "foot") || !strcasecmp(id, "footclient") ||
			!strcasecmp(id, "org.codeberg.dnkl.foot")) return true;
	if (!*entries) {
		*entries = calloc(1, sizeof(**entries));
		scan_entries(*entries, true);
	}
	const struct qoo_app *app = match_id(id, *entries);
	return app && app->emulator;
}

static void look_up(struct known *entry, struct qoo_app_list *list) {
	const char *app_id = entry->app_id;
	const struct qoo_app *app = match_id(app_id, list);
	const char *icon = app && app->icon && app->icon[0] ? app->icon : NULL;
	const char *name = app ? app->name : NULL;
	if (!strcmp(app_id, "qoo.widgets")) {
		icon = "qoo-widgets"; // (our own: see below)
		name = "Widgets";
	}
	if (!icon && !strchr(app_id, '/') && qoo_icon(app_id)) {
		icon = app_id; // no launcher entry, but an icon of that name exists
	}
	free(entry->icon);
	entry->icon = icon ? strdup(icon) : NULL;
	entry->name = name && name[0] ? strdup(name) : NULL;
}

struct qoo_app_list *qoo_apps_load(struct qoo_server *server, bool session,
		bool locks, bool ends, bool overview, bool contained) {
	struct qoo_app_list *list = read_apps(server, session, locks, ends, overview, contained);
	/* A Mac window can arrive before its launcher entry. Look again for
	 * missing names and icons when Apps has read the full list anyway. */
	for (int i = 0; !contained && i < nknown; i++) {
		if (!known[i].name) {
			look_up(&known[i], list);
			if (known[i].name) qoo_panel_update(server);
		}
	}
	return list;
}

/* A Mac publishes its entries by renaming them into applications. While a
 * window still lacks a name, check the directories once a second. Only read
 * the entries again when a directory changed. */
static struct wl_event_source *watch;
static uint64_t stamp;

static bool modified(const char *dir, void *data) {
	char path[1024];
	struct stat st;
	snprintf(path, sizeof(path), "%s/applications", dir);
	if (!stat(path, &st)) {
		uint64_t *value = data;
		*value = *value * 33 + st.st_ino + (uint64_t)st.st_mtim.tv_sec * 1000000000 +
			st.st_mtim.tv_nsec;
	}
	return false;
}

static bool missing_name(struct qoo_server *server) {
	struct qoo_toplevel *w;
	wl_list_for_each(w, &server->toplevels, link) {
		const char *id = w->xdg_toplevel->app_id;
		if (!w->mapped || !id) continue;
		for (int i = 0; i < nknown; i++) {
			if (!known[i].name && !strcmp(known[i].app_id, id)) return true;
		}
	}
	return false;
}

static int check_apps(void *data) {
	struct qoo_server *server = data;
	if (!missing_name(server)) {
		wl_event_source_remove(watch);
		watch = NULL;
		return 0;
	}
	uint64_t now = 0;
	each_data_dir(modified, &now);
	if (now != stamp) {
		stamp = now;
		qoo_apps_free(qoo_apps_load(server, true, true, true, true, false));
	}
	wl_event_source_timer_update(watch, 1000);
	return 0;
}

static struct known *watch_missing(struct qoo_server *server, struct known *app) {
	if (!app->name && !watch) {
		watch = wl_event_loop_add_timer(server->loop, check_apps, server);
		if (watch) wl_event_source_timer_update(watch, 1000);
	}
	return app;
}

static struct known *known_app(struct qoo_server *server, const char *app_id) {
	if (!app_id || !app_id[0]) {
		return NULL;
	}
	for (int i = 0; i < nknown; i++) {
		if (!strcmp(known[i].app_id, app_id)) {
			return watch_missing(server, &known[i]);
		}
	}
	if (nknown == ICON_CACHE_MOST) {
		free(known[0].app_id);
		free(known[0].icon);
		free(known[0].name);
		memmove(known, known + 1, --nknown * sizeof(*known));
	}
	known = realloc(known, (nknown + 1) * sizeof(*known));
	known[nknown] = (struct known){ .app_id = strdup(app_id) };
	struct qoo_app_list *list = read_apps(server, true, true, true, true, false);
	look_up(&known[nknown], list);
	qoo_apps_free(list);
	return watch_missing(server, &known[nknown++]);
}

const char *qoo_icon_for_app_id(struct qoo_server *server, const char *app_id) {
	struct known *app = known_app(server, app_id);
	return app ? app->icon : NULL;
}

/* What people call the app: "Firefox", for org.mozilla.firefox. NULL if it
 * gives no clue. */
const char *qoo_app_name_for_id(struct qoo_server *server, const char *app_id) {
	static char made[64];
	struct known *app = known_app(server, app_id);
	if (!app) {
		return NULL;
	}
	if (app->name) {
		return app->name;
	}
	const char *last = strrchr(app_id, '.');
	last = last && last[1] ? last + 1 : app_id;
	qoo_text_copy(made, sizeof(made), last);
	if (made[0] >= 'a' && made[0] <= 'z') {
		made[0] = (char)(made[0] - 'a' + 'A');
	}
	return made;
}

/* The same, as Apps lists it: the terminal that "Terminal" opens there is that and not Foot. */
const char *qoo_app_name_in_apps(struct qoo_server *server, const char *app_id) {
	const struct qoo_terminal *kind = qoo_terminal_kind(server->terminal_cmd);
	return qoo_terminal_is(kind, app_id) ? "Terminal" : qoo_app_name_for_id(server, app_id);
}

void qoo_window_icon(cairo_t *cr, struct qoo_toplevel *w, double x, double y, double size) {
	const char *id = w->xdg_toplevel->app_id;
	const char *name = qoo_app_name_for_id(w->server, id);
	qoo_icon_draw(cr, qoo_icon_for_app_id(w->server, id), name ? name : qoo_toplevel_title(w),
		x, y, size);
}

/* Four tiles, one of them round: no theme has an icon for this. */
static void draw_widgets_icon(cairo_t *cr, double x, double y, double size) {
	static const double colors[4][3] = {{0.42, 0.62, 1}, {1, 0.72, 0.36}, {0.35, 0.84, 0.66},
		{0.79, 0.61, 1}};
	double gap = size * 0.1, tile = (size - gap) / 2 - size * 0.04, from = size * 0.04;
	for (int i = 0; i < 4; i++) {
		double tx = x + from + (i % 2) * (tile + gap), ty = y + from + (i / 2) * (tile + gap);
		double r = i == 1 ? tile / 2 : tile * 0.28;
		qoo_rounded_rect(cr, tx, ty, tile, tile, r);
		cairo_set_source_rgb(cr, colors[i][0], colors[i][1], colors[i][2]);
		cairo_fill(cr);
	}
}

/* And those of qoo's other own apps, drawn like that one: they are in a row together.
 * (Each in a square of 24.) */
static void ink(cairo_t *cr, uint32_t rgb) {
	cairo_set_source_rgb(cr, (rgb >> 16) / 255.0, (rgb >> 8 & 255) / 255.0, (rgb & 255) / 255.0);
}

static void draw_person(cairo_t *cr, double x, double head, double top, uint32_t rgb) {
	ink(cr, rgb);
	cairo_arc(cr, x, top + head, head, 0, 2 * M_PI);
	cairo_fill(cr);
	double w = head * 1.95, y = top + head * 2 + 1.3;
	cairo_move_to(cr, x - w, 21);
	cairo_curve_to(cr, x - w, y + 1, x - w * 0.6, y, x, y);
	cairo_curve_to(cr, x + w * 0.6, y, x + w, y + 1, x + w, 21);
	cairo_close_path(cr);
	cairo_fill(cr);
}

static bool draw_own_icon(cairo_t *cr, const char *icon, double x, double y, double size) {
	if (strncmp(icon, "qoo-", 4)) {
		return false;
	} else if (!strcmp(icon, "qoo-widgets")) {
		draw_widgets_icon(cr, x, y, size);
		return true;
	}
	cairo_save(cr);
	cairo_new_path(cr); // (what was written before leaves off somewhere)
	cairo_translate(cr, x, y);
	cairo_scale(cr, size / 24, size / 24);
	cairo_push_group(cr); // (what is cut out of one is not cut out of what it is on)
	bool known = true;
	if (!strcmp(icon, "qoo-desktops")) { // one before the other
		qoo_rounded_rect(cr, 7, 3, 16, 12, 2.6);
		ink(cr, 0x57618a);
		cairo_fill(cr);
		qoo_rounded_rect(cr, 0, 7.6, 18.4, 14.4, 3.4); // (a gap between them)
		cairo_set_operator(cr, CAIRO_OPERATOR_DEST_OUT);
		cairo_fill(cr);
		cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
		qoo_rounded_rect(cr, 1, 9, 16, 12, 2.6);
		ink(cr, 0x6b9eff);
		cairo_fill(cr);
	} else if (!strcmp(icon, "qoo-qooers")) {
		draw_person(cr, 16.4, 3.3, 4.6, 0xffb85c);
		cairo_set_operator(cr, CAIRO_OPERATOR_DEST_OUT);
		cairo_set_line_width(cr, 2.6);
		cairo_arc(cr, 8.6, 7.2, 4.1, 0, 2 * M_PI);
		cairo_stroke(cr);
		cairo_arc(cr, 8.6, 20.6, 8.2, M_PI, 2 * M_PI);
		cairo_stroke(cr);
		cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
		draw_person(cr, 8.6, 4, 3.2, 0x59d6a8);
	} else if (!strcmp(icon, "qoo-mine")) { // a few of them, and whose they are
		static const double at[3][2] = {{1.5, 2.5}, {13, 2.5}, {1.5, 13.2}};
		static const unsigned shade[3] = {0x6b9eff, 0x57618a, 0x57618a};
		for (int i = 0; i < 3; i++) {
			qoo_rounded_rect(cr, at[i][0], at[i][1], 9.6, 8.8, 2.2);
			ink(cr, shade[i]);
			cairo_fill(cr);
		}
		draw_person(cr, 17.8, 2.5, 11.4, 0xffb85c);
	} else if (!strcmp(icon, "qoo-settings")) {
		ink(cr, 0xa9b1c6);
		cairo_translate(cr, 12, 12);
		for (int i = 0; i < 8; i++) {
			qoo_rounded_rect(cr, -2.1, -10.8, 4.2, 6, 1.3);
			cairo_fill(cr);
			cairo_rotate(cr, M_PI / 4);
		}
		cairo_set_line_width(cr, 5);
		cairo_arc(cr, 0, 0, 5.7, 0, 2 * M_PI);
		cairo_stroke(cr);
	} else if (!strcmp(icon, "qoo-running")) { // as in the bar
		ink(cr, 0x59d6a8);
		cairo_set_line_width(cr, 2.6);
		cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
		cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
		cairo_move_to(cr, 1.8, 13.4);
		cairo_line_to(cr, 6.4, 13.4);
		cairo_line_to(cr, 9.8, 4.4);
		cairo_line_to(cr, 14.4, 19.6);
		cairo_line_to(cr, 17.4, 13.4);
		cairo_line_to(cr, 22.2, 13.4);
		cairo_stroke(cr);
	} else if (!strcmp(icon, "qoo-sound")) {
		qoo_draw_speaker(cr, 0, 0, 24, 100, false, (const float[]){0.42f, 0.62f, 1, 1});
	} else if (!strcmp(icon, "qoo-notices")) {
		ink(cr, 0xffb85c);
		cairo_move_to(cr, 2.6, 17.6);
		cairo_curve_to(cr, 5, 15.4, 4.8, 13, 4.8, 9.8);
		cairo_curve_to(cr, 4.8, 5.4, 7.8, 2.4, 12, 2.4);
		cairo_curve_to(cr, 16.2, 2.4, 19.2, 5.4, 19.2, 9.8);
		cairo_curve_to(cr, 19.2, 13, 19, 15.4, 21.4, 17.6);
		cairo_close_path(cr);
		cairo_fill(cr);
		cairo_arc(cr, 12, 19.2, 2.8, 0, M_PI);
		cairo_fill(cr);
	} else if (!strcmp(icon, "qoo-screenshot")) {
		ink(cr, 0xc99cff);
		qoo_rounded_rect(cr, 1, 6, 22, 15, 3);
		cairo_fill(cr);
		qoo_rounded_rect(cr, 7, 3, 10, 6, 2);
		cairo_fill(cr);
		cairo_set_operator(cr, CAIRO_OPERATOR_DEST_OUT);
		cairo_set_line_width(cr, 2.2);
		cairo_arc(cr, 12, 13, 4.6, 0, 2 * M_PI);
		cairo_stroke(cr);
		cairo_arc(cr, 19.6, 9.2, 1.1, 0, 2 * M_PI);
		cairo_fill(cr);
	} else if (!strcmp(icon, "qoo-shortcuts")) {
		ink(cr, 0x6b9eff);
		qoo_rounded_rect(cr, 1, 4, 22, 16, 3);
		cairo_fill(cr);
		cairo_set_operator(cr, CAIRO_OPERATOR_DEST_OUT);
		for (int i = 0; i < 10; i++) {
			cairo_rectangle(cr, 4 + (i % 5) * 3.5, 7 + (i / 5) * 4, 2, 2);
		}
		cairo_rectangle(cr, 7, 15, 10, 2);
		cairo_fill(cr);
	} else if (!strcmp(icon, "qoo-lock")) {
		ink(cr, 0xc99cff);
		cairo_set_line_width(cr, 2.6);
		cairo_arc(cr, 12, 8.2, 4.6, M_PI, 2 * M_PI);
		cairo_line_to(cr, 16.6, 12);
		cairo_move_to(cr, 7.4, 8.2);
		cairo_line_to(cr, 7.4, 12);
		cairo_stroke(cr);
		qoo_rounded_rect(cr, 4, 10.6, 16, 11, 2.8);
		cairo_fill(cr);
	} else if (!strcmp(icon, "qoo-restart")) { // round, and an arrow where it ends
		ink(cr, 0xf0787f);
		cairo_set_line_width(cr, 2.7);
		cairo_arc(cr, 12, 12.6, 7.6, -0.15 * M_PI, 1.5 * M_PI);
		cairo_stroke(cr);
		cairo_move_to(cr, 11.4, 0.6);
		cairo_line_to(cr, 17.4, 5);
		cairo_line_to(cr, 11.4, 9.4);
		cairo_close_path(cr);
		cairo_fill(cr);
	} else if (!strcmp(icon, "qoo-quit")) {
		ink(cr, 0xf0787f);
		cairo_set_line_width(cr, 2.7);
		cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
		cairo_arc(cr, 12, 13, 8, -M_PI / 2 + 0.72, 1.5 * M_PI - 0.72);
		cairo_stroke(cr);
		cairo_move_to(cr, 12, 3.4);
		cairo_line_to(cr, 12, 12);
		cairo_stroke(cr);
	} else {
		known = false;
	}
	cairo_pop_group_to_source(cr);
	cairo_paint(cr);
	cairo_restore(cr);
	return known;
}

static bool draw_icon(cairo_t *cr, const char *icon, double x, double y, double size) {
	if (draw_own_icon(cr, icon, x, y, size)) {
		return true;
	}
	cairo_surface_t *surface = qoo_icon(icon);
	if (!surface) {
		return false;
	}
	int w = cairo_image_surface_get_width(surface);
	int h = cairo_image_surface_get_height(surface);
	cairo_save(cr);
	cairo_translate(cr, x, y);
	cairo_scale(cr, size / w, size / h);
	cairo_set_source_surface(cr, surface, 0, 0);
	cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
	cairo_paint(cr);
	cairo_restore(cr);
	return true;
}

/*
 * Icons as they were drawn, for the next time. A list draws the same ones at the same size with
 * every key that is pressed in it, and to scale one, or to draw one of qoo's own, takes ten
 * times as long as to copy it.
 */
#define DRAWN_ICONS 128
#define DRAWN_SIDE 192 // pixels; a larger one is drawn each time
#define DRAWN_EDGE 2   // (a line may go a little over)

static struct drawn_icon {
	char *name;
	double side; // pixels
	cairo_surface_t *surface;
	uint64_t used;
} drawn_icons[DRAWN_ICONS];

static void drawn_drop(struct drawn_icon *drawn) {
	free(drawn->name);
	if (drawn->surface) {
		cairo_surface_destroy(drawn->surface);
	}
	*drawn = (struct drawn_icon){0};
}

static void drawn_forget(const char *name) {
	for (int i = 0; i < DRAWN_ICONS; i++) {
		if (drawn_icons[i].name && !strcmp(drawn_icons[i].name, name)) {
			drawn_drop(&drawn_icons[i]);
		}
	}
}

/* The one of that many pixels, or NULL: there is no such icon. */
static cairo_surface_t *drawn_get(const char *name, double side) {
	static uint64_t now;
	struct drawn_icon *oldest = &drawn_icons[0];
	for (int i = 0; i < DRAWN_ICONS; i++) {
		struct drawn_icon *drawn = &drawn_icons[i];
		if (drawn->name && drawn->side == side && !strcmp(drawn->name, name)) {
			drawn->used = ++now;
			return drawn->surface;
		}
		oldest = drawn->used < oldest->used ? drawn : oldest;
	}
	int all = (int)ceil(side) + 2 * DRAWN_EDGE;
	cairo_surface_t *surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, all, all);
	cairo_t *cr = cairo_create(surface);
	bool good = draw_icon(cr, name, DRAWN_EDGE, DRAWN_EDGE, side) &&
		cairo_status(cr) == CAIRO_STATUS_SUCCESS;
	cairo_destroy(cr);
	if (!good) {
		cairo_surface_destroy(surface);
		return NULL;
	}
	drawn_drop(oldest);
	*oldest = (struct drawn_icon){strdup(name), side, surface, ++now};
	return surface;
}

/* Draw an icon scaled into a square, or a lettered tile if there is none. */
void qoo_icon_draw(cairo_t *cr, const char *icon, const char *fallback_name,
		double x, double y, double size) {
	/* Only one that begins at a whole pixel comes out the same from a copy. */
	cairo_matrix_t m;
	double dx, dy, px = x, py = y;
	cairo_get_matrix(cr, &m);
	cairo_surface_get_device_scale(cairo_get_target(cr), &dx, &dy);
	cairo_user_to_device(cr, &px, &py);
	px *= dx;
	py *= dy;
	double side = size * m.xx * dx;
	icon = icon_key(icon);
	bool there = icon && (!strncmp(icon, "qoo-", 4) || qoo_icon(icon));
	cairo_surface_t *drawn = there && m.xy == 0 && m.yx == 0 && m.xx == m.yy &&
		dx == dy && side >= 1 && side <= DRAWN_SIDE && px == floor(px) && py == floor(py) ?
		drawn_get(icon, side) : NULL;
	if (drawn) {
		cairo_save(cr);
		cairo_identity_matrix(cr);
		cairo_scale(cr, 1 / dx, 1 / dy);
		cairo_set_source_surface(cr, drawn, px - DRAWN_EDGE, py - DRAWN_EDGE);
		cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_NEAREST);
		cairo_paint(cr);
		cairo_restore(cr);
	} else if (!there || !draw_icon(cr, icon, x, y, size)) {
		qoo_draw_letter_tile(cr, fallback_name, x, y, size);
	}
}
