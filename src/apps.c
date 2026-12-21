/*
 * Installed applications, read from freedesktop .desktop files, plus the
 * search that the launcher runs over them.
 */
#include <ctype.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

#include "shell.h"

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

/* Exec lines carry placeholders (%f, %U, ...) for files to open; drop them. */
static char *clean_exec(const char *exec) {
	char *out = malloc(strlen(exec) + 1), *w = out;
	for (const char *p = exec; *p; p++) {
		if (*p == '%' && p[1]) {
			p++;
			if (*p == '%') {
				*w++ = '%';
			}
			continue;
		}
		*w++ = *p;
	}
	*w = '\0';
	char *result = trimmed(out);
	free(out);
	return result;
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

static bool list_has_name(struct qoo_app_list *list, const char *name) {
	for (int i = 0; i < list->count; i++) {
		if (!strcasecmp(list->apps[i].name, name)) {
			return true;
		}
	}
	return false;
}

static struct qoo_app *list_add(struct qoo_app_list *list) {
	list->apps = realloc(list->apps, (list->count + 1) * sizeof(*list->apps));
	struct qoo_app *app = &list->apps[list->count++];
	memset(app, 0, sizeof(*app));
	return app;
}

static void load_desktop_file(struct qoo_app_list *list, const char *path) {
	FILE *f = fopen(path, "r");
	if (!f) {
		return;
	}
	char line[2048];
	char *name = NULL, *generic = NULL, *comment = NULL, *exec = NULL, *icon = NULL;
	char *wm_class = NULL, *new_window = NULL;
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
				free(new_window);
				new_window = clean_exec(value);
				action = in_action;
			}
		} else if (!strcmp(key, "Name") && !name) {
			name = strdup(value);
		} else if (!strcmp(key, "GenericName") && !generic) {
			generic = strdup(value);
		} else if (!strcmp(key, "Comment") && !comment) {
			comment = strdup(value);
		} else if (!strcmp(key, "Exec") && !exec) {
			exec = clean_exec(value);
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
		} else if (!strcmp(key, "OnlyShowIn")) {
			hidden = true; // belongs to some other desktop environment
		}
		free(key);
		free(value);
	}
	fclose(f);

	if (is_app && !hidden && name && name[0] && exec && exec[0] &&
			!list_has_name(list, name)) {
		struct qoo_app *app = list_add(list);
		app->name = name;
		app->detail = generic ? generic : comment;
		if (generic && comment) {
			free(comment);
		}
		app->exec = exec;
		app->icon = icon;
		app->wm_class = wm_class;
		const char *base = strrchr(path, '/');
		base = base ? base + 1 : path;
		app->id = strndup(base, strlen(base) - strlen(".desktop"));
		app->terminal = terminal;
		for (size_t i = 0; !new_window && i < sizeof(new_window_arguments) /
				sizeof(new_window_arguments[0]); i++) {
			if (!strcasecmp(app->id, new_window_arguments[i].id)) {
				size_t size = strlen(exec) + strlen(new_window_arguments[i].arguments) + 2;
				new_window = malloc(size);
				snprintf(new_window, size, "%s %s", exec, new_window_arguments[i].arguments);
			}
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

static void load_dir(struct qoo_app_list *list, const char *data_dir) {
	char dir[1024];
	snprintf(dir, sizeof(dir), "%s/applications", data_dir);
	DIR *d = opendir(dir);
	if (!d) {
		return;
	}
	struct dirent *entry;
	while ((entry = readdir(d))) {
		size_t len = strlen(entry->d_name);
		if (len < 9 || strcmp(entry->d_name + len - 8, ".desktop")) {
			continue;
		}
		char path[2048];
		snprintf(path, sizeof(path), "%s/%s", dir, entry->d_name);
		load_desktop_file(list, path);
	}
	closedir(d);
}

static bool load_dir_cb(const char *dir, void *data) {
	load_dir(data, dir);
	return false; // keep going: every directory contributes
}

static int compare_names(const void *a, const void *b) {
	const struct qoo_app *x = a, *y = b;
	if (x->builtin != y->builtin) {
		return x->builtin - y->builtin; // "Quit" sorts last
	}
	return strcasecmp(x->name, y->name);
}

/* The apps a launcher offers. One opened by a cursor that is lent to a
 * program (not "session") leaves out what ends or locks the session. */
struct qoo_app_list *qoo_apps_load(struct qoo_server *server, bool session) {
	struct qoo_app_list *list = calloc(1, sizeof(*list));

	struct qoo_app *app = list_add(list);
	app->name = strdup("Terminal");
	app->detail = strdup("Command line");
	app->exec = strdup(server->terminal_cmd);
	/* Use the terminal program's own icon when it has one. */
	char *program = strndup(server->terminal_cmd, strcspn(server->terminal_cmd, " "));
	const char *slash = strrchr(program, '/');
	app->icon = strdup(qoo_icon(slash ? slash + 1 : program) ?
		(slash ? slash + 1 : program) : "utilities-terminal");
	free(program);

	each_data_dir(load_dir_cb, list);

	if (session && qoo_lock_available(server)) {
		app = list_add(list);
		app->name = strdup("Lock screen");
		app->detail = strdup("Cover the desktop until the password is typed");
		app->exec = strdup("");
		app->icon = strdup("system-lock-screen");
		app->builtin = QOO_APP_LOCK;
	}

	if (session) {
		app = list_add(list);
		app->name = strdup("Settings");
		app->detail = strdup("Desktops, qooers, agents and the rest of qoo");
		app->exec = strdup("");
		app->icon = strdup("preferences-system");
		app->builtin = QOO_APP_SETTINGS;
	}

	if (session) {
		app = list_add(list);
		app->name = strdup("Quit qoo");
		app->detail = strdup("End this session");
		app->exec = strdup("");
		app->builtin = QOO_APP_QUIT;
	}

	qsort(list->apps, list->count, sizeof(*list->apps), compare_names);
	return list;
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

static bool is_subsequence(const char *text, const char *query) {
	for (; *text && *query; text++) {
		if (tolower((unsigned char)*text) == tolower((unsigned char)*query)) {
			query++;
		}
	}
	return *query == '\0';
}

static int score_app(const struct qoo_app *app, const char *query) {
	const char *hit = find_nocase(app->name, query);
	if (hit == app->name) {
		return 100; // name starts with it
	}
	if (hit && (hit[-1] == ' ' || hit[-1] == '-')) {
		return 80;  // a later word starts with it
	}
	if (hit) {
		return 60;
	}
	if (find_nocase(app->detail, query) || find_nocase(app->exec, query)) {
		return 30;
	}
	return is_subsequence(app->name, query) ? 10 : 0;
}

/* Fill out[] with indices of the apps matching query, best first. */
int qoo_apps_filter(struct qoo_app_list *list, const char *query, int *out,
		int max) {
	int n = 0;
	for (int i = 0; i < list->count; i++) {
		list->apps[i].score = query[0] ? score_app(&list->apps[i], query) : 1;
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
		out[n++] = best;
		list->apps[best].score = -1;
	}
	return n;
}

/* ---- icons ------------------------------------------------------------- */

struct icon_entry {
	char *name;
	cairo_surface_t *surface; // NULL: looked for and not found
};
static struct icon_entry *icon_cache;
static int icon_count;

static cairo_surface_t *icon_read(const char *path) {
	if (access(path, R_OK) != 0) {
		return NULL;
	}
	cairo_surface_t *surface = cairo_image_surface_create_from_png(path);
	if (cairo_surface_status(surface) == CAIRO_STATUS_SUCCESS) {
		return surface;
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

struct icon_search {
	const char *name;
	cairo_surface_t *surface;
};

static bool icon_search_dir(const char *dir, void *data) {
	static const char *patterns[] = {
		"%s/icons/hicolor/48x48/apps/%s.png",
		"%s/icons/hicolor/64x64/apps/%s.png",
		"%s/icons/hicolor/128x128/apps/%s.png",
		"%s/icons/hicolor/32x32/apps/%s.png",
		"%s/icons/hicolor/256x256/apps/%s.png",
		"%s/icons/Adwaita/48x48/apps/%s.png",
		"%s/icons/Adwaita/48x48/legacy/%s.png",
		"%s/pixmaps/%s.png",
	};
	struct icon_search *search = data;
	char path[1280];
	for (size_t i = 0; i < sizeof(patterns) / sizeof(patterns[0]); i++) {
		snprintf(path, sizeof(path), patterns[i], dir, search->name);
		search->surface = icon_read(path);
		if (search->surface) {
			return true;
		}
	}
	return false;
}

static cairo_surface_t *icon_load(const char *name) {
	if (name[0] == '/') {
		return icon_read(name);
	}
	struct icon_search search = {.name = name};
	each_data_dir(icon_search_dir, &search);
	return search.surface;
}

/* An icon by name (as in a .desktop file) or by path. Only PNG icons are
 * supported; NULL means the caller should draw a lettered tile instead.
 * Results are cached for the life of the compositor. */
cairo_surface_t *qoo_icon(const char *name) {
	if (!name || !name[0]) {
		return NULL;
	}
	for (int i = 0; i < icon_count; i++) {
		if (!strcmp(icon_cache[i].name, name)) {
			return icon_cache[i].surface;
		}
	}
	icon_cache = realloc(icon_cache, (icon_count + 1) * sizeof(*icon_cache));
	icon_cache[icon_count].name = strdup(name);
	icon_cache[icon_count].surface = icon_load(name);
	return icon_cache[icon_count++].surface;
}

/*
 * The icon name for a window, from its app id. An app id is normally the
 * name of the app's .desktop file; some apps use their program name or
 * window class instead. The answer is remembered per app id.
 */
const char *qoo_icon_for_app_id(struct qoo_server *server, const char *app_id) {
	struct known {
		char *app_id;
		char *icon;
	};
	static struct known *known;
	static int nknown;
	if (!app_id || !app_id[0]) {
		return NULL;
	}
	for (int i = 0; i < nknown; i++) {
		if (!strcmp(known[i].app_id, app_id)) {
			return known[i].icon;
		}
	}
	const char *icon = NULL;
	struct qoo_app_list *list = qoo_apps_load(server, true);
	for (int pass = 0; pass < 3 && !icon; pass++) {
		for (int i = 0; i < list->count && !icon; i++) {
			struct qoo_app *app = &list->apps[i];
			if (!app->id || !app->icon) {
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
			if (match) {
				icon = app->icon;
			}
		}
	}
	if (!icon && qoo_icon(app_id)) {
		icon = app_id; // no launcher entry, but an icon of that name exists
	}
	known = realloc(known, (nknown + 1) * sizeof(*known));
	known[nknown].app_id = strdup(app_id);
	known[nknown].icon = icon ? strdup(icon) : NULL;
	qoo_apps_free(list);
	return known[nknown++].icon;
}

/* Draw an icon scaled into a square, or a lettered tile if there is none. */
void qoo_icon_draw(cairo_t *cr, const char *icon, const char *fallback_name,
		double x, double y, double size) {
	cairo_surface_t *surface = qoo_icon(icon);
	if (!surface) {
		qoo_draw_letter_tile(cr, fallback_name, x, y, size);
		return;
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
}
