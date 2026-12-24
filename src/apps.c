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
 * True if this name has not come by before. */
static bool list_first_sight(struct qoo_app_list *list, const char *id) {
	for (int i = 0; i < list->nseen; i++) {
		if (!strcmp(list->seen[i], id)) {
			return false;
		}
	}
	list->seen = realloc(list->seen, (list->nseen + 1) * sizeof(*list->seen));
	list->seen[list->nseen++] = strdup(id);
	return true;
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
		} else if (!strcmp(key, "TryExec") && value[0] && !qoo_program_exists(value)) {
			hidden = true; // what it starts is not installed
		} else if (!strcmp(key, "OnlyShowIn")) {
			hidden = true; // belongs to some other desktop environment
		}
		free(key);
		free(value);
	}
	fclose(f);

	if (is_app && !hidden && name && name[0] && exec && exec[0] &&
			(!list->contained || !strncmp(exec, "qoo-app ", 8)) &&
			!list_has(list, name, exec)) {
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
		if (!list_first_sight(list, entry->d_name)) {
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
 * program (not "session") leaves out the settings, and what ends or locks the
 * session ("ends", which is for whoever is there or has the say); and
 * where what it starts runs in a container ("contained"), what is not there. */
struct qoo_app_list *qoo_apps_load(struct qoo_server *server, bool session,
		bool ends, bool contained) {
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

	list->contained = contained;
	each_data_dir(load_dir_cb, list);

	if (ends && qoo_lock_available(server)) {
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
		app = list_add(list);
		app->name = strdup("Qooers");
		app->detail = strdup("Who is here, and what each of them may do");
		app->exec = strdup("");
		app->icon = strdup("system-users");
		app->builtin = QOO_APP_QOOERS;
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
	for (int i = 0; i < list->nseen; i++) {
		free(list->seen[i]);
	}
	free(list->seen);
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
	if (starts_a_word(app->detail, query) || starts_a_word(app->exec, query)) {
		return 30;
	}
	/* (A letter or two are in nearly everything, in that order.) */
	return strlen(query) >= 3 && is_subsequence(app->name, query) ? 10 : 0;
}

/* Fill out[] with indices of the apps matching query, best first. *best_score
 * says how good the first one is: 60 and up, the query is in its name. */
int qoo_apps_filter(struct qoo_app_list *list, const char *query, int *out,
		int max, int *best_score) {
	int n = 0;
	*best_score = 0;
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
		if (n == 0) {
			*best_score = list->apps[best].score;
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
static cairo_surface_t *icon_read(const char *path) {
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
	if (!strncmp(name, "file://", 7)) {
		name += 7;
	}
	if (strchr(name, '/')) {
		return name[0] == '/' ? icon_read(name) : NULL;
	}
	struct icon_search search = {.name = name};
	each_data_dir(icon_search_dir, &search);
	return search.surface;
}

/* An icon by name (as in a .desktop file) or by path. Only PNG icons are
 * supported; NULL means the caller should draw a lettered tile instead.
 * Results are cached (use it at once: the oldest make room for new ones). */
cairo_surface_t *qoo_icon(const char *name) {
	if (!name || !name[0]) {
		return NULL;
	}
	for (int i = 0; i < icon_count; i++) {
		if (!strcmp(icon_cache[i].name, name)) {
			return icon_cache[i].surface;
		}
	}
	if (icon_count == ICON_CACHE_MOST) {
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

static struct known *known_app(struct qoo_server *server, const char *app_id) {
	static struct known *known;
	static int nknown;
	if (!app_id || !app_id[0]) {
		return NULL;
	}
	for (int i = 0; i < nknown; i++) {
		if (!strcmp(known[i].app_id, app_id)) {
			return &known[i];
		}
	}
	const char *icon = NULL, *name = NULL;
	struct qoo_app_list *list = qoo_apps_load(server, true, true, false);
	for (int pass = 0; pass < 3 && !name; pass++) {
		for (int i = 0; i < list->count && !name; i++) {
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
			if (match) {
				icon = app->icon && app->icon[0] ? app->icon : NULL;
				name = app->name;
			}
		}
	}
	if (!strcmp(app_id, "qoo.widgets")) {
		icon = "qoo-widgets"; // (our own: see below)
		name = "Widgets";
	}
	if (!icon && !strchr(app_id, '/') && qoo_icon(app_id)) {
		icon = app_id; // no launcher entry, but an icon of that name exists
	}
	if (nknown == ICON_CACHE_MOST) {
		free(known[0].app_id);
		free(known[0].icon);
		free(known[0].name);
		memmove(known, known + 1, --nknown * sizeof(*known));
	}
	known = realloc(known, (nknown + 1) * sizeof(*known));
	known[nknown].app_id = strdup(app_id);
	known[nknown].icon = icon ? strdup(icon) : NULL;
	known[nknown].name = name && name[0] ? strdup(name) : NULL;
	qoo_apps_free(list);
	return &known[nknown++];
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

/* Draw an icon scaled into a square, or a lettered tile if there is none. */
void qoo_icon_draw(cairo_t *cr, const char *icon, const char *fallback_name,
		double x, double y, double size) {
	if (icon && !strcmp(icon, "qoo-widgets")) {
		draw_widgets_icon(cr, x, y, size);
		return;
	}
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
