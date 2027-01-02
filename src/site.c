/*
 * A web address typed in Apps: whether it is one, which browser opens it, and whether that
 * browser can make an app of the site. Nothing is started to find any of that out, and no
 * request goes anywhere: the browser does that, once somebody has chosen to open it.
 */
#include <arpa/inet.h>
#include <string.h>
#include <strings.h>

#include "sheet.h"

/* ---- what is an address --------------------------------------------------- */

/* A part of a name, in whatever letters. Of one with http:// before it less is asked:
 * that it is meant as an address goes without saying. */
static bool label_ok(const char *label, bool said) {
	size_t len = strlen(label);
	if (!len || (len > 63 && g_str_is_ascii(label)) || label[0] == '-' || label[len - 1] == '-') {
		return false;
	}
	for (const char *p = label; *p; p = g_utf8_next_char(p)) {
		gunichar c = g_utf8_get_char(p);
		if (!g_unichar_isalnum(c) && !g_unichar_ismark(c) && c != '-' && c != '_' &&
				c != 0x200c && c != 0x200d && (c < 0x80 || !said)) {
			return false;
		}
	}
	return true;
}

/* Could a name end in that? ("com", "рф", "xn--p1ai"; not the "3" of "1.2.3".) */
static bool last_ok(const char *label) {
	if (!g_ascii_strncasecmp(label, "xn--", 4)) {
		return label[4];
	}
	int letters = 0;
	for (const char *p = label; *p; p = g_utf8_next_char(p), letters++) {
		gunichar c = g_utf8_get_char(p);
		if (c < 0x80 ? !g_ascii_isalpha(c) : !g_unichar_isalpha(c) && !g_unichar_ismark(c)) {
			return false;
		}
	}
	return letters > 1;
}

/* `host` is changed on the way. `here`: it is this computer. */
static bool host_ok(char *host, bool said, bool *here) {
	unsigned char ip[16];
	size_t len = strlen(host);
	if (host[0] == '[' && host[len - 1] == ']') {
		static const unsigned char loopback[16] = {[15] = 1};
		host[len - 1] = '\0';
		bool ok = inet_pton(AF_INET6, host + 1, ip) == 1;
		*here = ok && !memcmp(ip, loopback, sizeof(ip));
		return ok;
	} else if (inet_pton(AF_INET, host, ip) == 1) {
		*here = ip[0] == 127;
		return true;
	}
	if (len > 1 && host[len - 1] == '.') {
		host[--len] = '\0'; // (the root, which goes without saying)
	}
	g_auto(GStrv) labels = g_strsplit(host, ".", -1);
	guint n = g_strv_length(labels);
	for (guint i = 0; i < n; i++) {
		if (!label_ok(labels[i], said)) return false;
	}
	*here = n && !strcasecmp(labels[n - 1], "localhost");
	return n && len <= 253 && (said || *here || (n > 1 && last_ok(labels[n - 1])));
}

/* Is what was typed the address of a site? Then `url` is all of it, as it is to be opened. */
bool qoo_site_address(const char *typed, char *url, size_t size) {
	g_autofree char *text = g_strstrip(g_strdup(typed));
	url[0] = '\0';
	if (!g_utf8_validate(text, -1, NULL)) {
		return false;
	}
	for (const char *p = text; *p; p = g_utf8_next_char(p)) {
		gunichar c = g_utf8_get_char(p); // (isgraph: no space, control or change of direction)
		if (c == '\\' || (!g_unichar_isgraph(c) && c != 0x200c && c != 0x200d)) return false;
	}
	int secure = !g_ascii_strncasecmp(text, "https://", 8) ? 8 : 0;
	int plain = !g_ascii_strncasecmp(text, "http://", 7) ? 7 : 0;
	const char *rest = text + secure + plain;
	size_t len = strcspn(rest, "/?#");
	g_autofree char *host = g_strndup(rest, len);
	char *port = strrchr(host, ':');
	if (port && !strchr(port, ']')) {
		*port++ = '\0';
		size_t digits = strspn(port, "0123456789");
		if (!digits || port[digits] || digits > 5 || atoi(port) < 1 || atoi(port) > 65535) {
			return false; // (the host's name, or the word before the colon of javascript:)
		}
	}
	bool here = false; // (an @ is in no name: neither a password nor a mail address is one)
	if (!host[0] || !host_ok(host, secure || plain, &here)) {
		return false;
	}
	return snprintf(url, size, "http%s://%s", secure || (!plain && !here) ? "s" : "", rest) < (int)size ||
		(url[0] = '\0');
}

/* ---- the browser ----------------------------------------------------------- */

/* Those that are made of Chromium have a command that makes an app of a page. `seen`: we
 * know what it is called in its menu (Chromium 156 and lmnop 159 on Linux). */
bool qoo_site_installs(const struct qoo_app *browser, bool *seen) {
	static const struct {
		const char *name;
		bool seen;
	} kinds[] = {{"chromium", true}, {"lmnop", true}, {"chrome"}, {"brave"}, {"microsoft-edge"},
		{"microsoft.edge"}, {"vivaldi"}};
	size_t len;
	const char *program = qoo_program_of(browser->exec, &len);
	g_autofree char *path = g_strndup(program, len), *name = g_path_get_basename(path);
	for (size_t i = 0; i < G_N_ELEMENTS(kinds); i++) {
		if (strcasestr(browser->id, kinds[i].name) || strcasestr(name, kinds[i].name)) {
			if (seen) *seen = kinds[i].seen;
			return true;
		}
	}
	return false;
}

/* The one that is the default for web addresses in that folder, if it is in the list. */
static const struct qoo_app *default_in(const char *dir, const struct qoo_app_list *list) {
	const char *desktop = getenv("XDG_CURRENT_DESKTOP");
	g_autofree char *names = g_ascii_strdown(desktop ? desktop : "qoo:wlroots", -1);
	g_autofree char *all = g_strconcat(names, ":", NULL); // (the last is for every desktop)
	g_auto(GStrv) desktops = g_strsplit(all, ":", -1);
	for (char **of = desktops; *of; of++) {
		g_autofree char *path = g_strdup_printf("%s/%s%smimeapps.list", dir, *of, **of ? "-" : "");
		g_autoptr(GKeyFile) file = g_key_file_new();
		if (!g_key_file_load_from_file(file, path, G_KEY_FILE_NONE, NULL)) continue;
		g_auto(GStrv) ids = g_key_file_get_string_list(file, "Default Applications", QOO_WEB, NULL, NULL);
		for (char **id = ids; id && *id; id++) {
			if (g_str_has_suffix(*id, ".desktop")) (*id)[strlen(*id) - strlen(".desktop")] = '\0';
			for (int i = 0; i < list->count; i++) {
				const struct qoo_app *app = &list->apps[i];
				if (app->command && !strcmp(app->id, *id)) return app;
			}
		}
	}
	return NULL;
}

/* The person's default, or that of the computer. If there is none, one that can make apps of
 * sites comes before the others that open addresses. NULL: none is installed. */
const struct qoo_app *qoo_site_browser(const struct qoo_app_list *list) {
	g_autoptr(GPtrArray) dirs = g_ptr_array_new_with_free_func(g_free);
	g_ptr_array_add(dirs, g_strdup(g_get_user_config_dir()));
	for (const char *const *dir = g_get_system_config_dirs(); *dir; dir++) {
		g_ptr_array_add(dirs, g_strdup(*dir));
	}
	g_ptr_array_add(dirs, g_build_filename(g_get_user_data_dir(), "applications", NULL));
	for (const char *const *dir = g_get_system_data_dirs(); *dir; dir++) {
		g_ptr_array_add(dirs, g_build_filename(*dir, "applications", NULL));
	}
	const struct qoo_app *found = NULL;
	for (guint i = 0; i < dirs->len && !found; i++) {
		found = default_in(dirs->pdata[i], list);
	}
	for (int installs = 1; installs >= 0 && !found; installs--) {
		for (int i = 0; i < list->count && !found; i++) {
			const struct qoo_app *app = &list->apps[i];
			found = app->web && (!installs || qoo_site_installs(app, NULL)) ? app : NULL;
		}
	}
	return found;
}

/* "Chromium", of "Chromium Web Browser": it is in a button. */
void qoo_site_called(const struct qoo_app *browser, char *name, size_t size) {
	qoo_text_copy(name, size, browser->name);
	char *more = strstr(name, " Web Browser");
	if (more && more > name && !more[strlen(" Web Browser")]) {
		*more = '\0';
	}
}

/* Started like any other app. If it is running, in a window of its own: a tab could come up
 * in one that is somebody else's. */
void qoo_site_start(struct qoo_cursor *cursor, const struct qoo_app *browser, const char *url) {
	struct qoo_app with = *browser;
	g_autofree char *quoted = g_shell_quote(url), *another = NULL;
	g_autofree char *first = qoo_desktop_exec(browser->command, browser->name, url);
	/* (That command of Chromium's is without the option. Firefox's has it, if there is one.) */
	bool option = qoo_site_installs(browser, NULL) ||
		(!browser->new_window && strcasestr(browser->id, "firefox"));
	if (browser->new_window || option) {
		another = g_strdup_printf("%s%s %s", browser->new_window ? browser->new_window : browser->exec,
			option ? " --new-window" : "", quoted);
	}
	with.exec = first;
	with.new_window = another;
	qoo_often_count(cursor, qoo_app_key(browser));
	qoo_reopen_start(cursor, &with, false);
}

/* ---- how to make an app of a site ------------------------------------------- */

bool sheet_build_site(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	const struct qoo_launcher *launcher = sheet->launcher;
	bool seen = false;
	if (!launcher->url[0] || !launcher->browser || !qoo_may_open(by) ||
			!qoo_site_installs(launcher->browser, &seen)) {
		return false;
	}
	char name[40], words[2][24] = {"Back"};
	const char *const answers[] = {words[0], words[1], NULL};
	qoo_site_called(launcher->browser, name, sizeof(name));
	if (snprintf(words[1], sizeof(words[1]), "Open in %s", name) >= (int)sizeof(words[1])) {
		strcpy(words[1], "Open the site"); // (the name is above)
	}
	strcpy(sheet->title, "Add a site to Apps");
	struct sheet_row *row = sheet_add_row(sheet, ROW_TEXT, "site", launcher->url +
		(g_str_has_prefix(launcher->url, "https://") ? strlen("https://") : 0));
	qoo_text_copy(row->value, sizeof(row->value), name);
	/* Without these the browser makes an app that opens, and that nothing else knows of. */
	bool shows = qoo_program_exists("xdg-desktop-menu") && qoo_program_exists("xdg-icon-resource");
	if (!shows) {
		sheet_add_row(sheet, ROW_TEXT, "missing", "Install xdg-utils first. Without it the app will "
			"not show up in Apps.")->danger = true;
	}
	sheet_add_row(sheet, ROW_TEXT, "open", "Open the site and check its address.");
	sheet_add_row(sheet, ROW_TEXT, "install", seen ? "In the browser menu ⋮ choose “Cast, save, and "
		"share”, then “Install page as app…”, or “Install” with the name of the site." :
		"In the browser’s menus, find how to install the page as an app.");
	if (shows) {
		sheet_add_row(sheet, ROW_TEXT, "find", "After installing, start it from Apps. Then qoo can reopen it after a restart.");
	}
	sheet_add_sep(sheet);
	sheet_add_text(sheet, "Anyone who can open apps here can open this one. It uses the computer "
		"owner’s browser sign\u2011in."); // (a hyphen that no line ends with)
	row = sheet_add_choice(sheet, "answer", "", ACT_SITE, answers);
	row->foot = true;
	row->stay = false;
	return true;
}

/* Before its row, 12 by 12: an arrow that leads out of here, or a plus. */
void qoo_site_sign(cairo_t *cr, double x, double y, bool plus, const float *color) {
	cairo_save(cr);
	cairo_new_path(cr);
	cairo_translate(cr, x, y);
	if (plus) {
		cairo_move_to(cr, 6, 0.5);
		cairo_line_to(cr, 6, 11.5);
		cairo_move_to(cr, 0.5, 6);
		cairo_line_to(cr, 11.5, 6);
	} else {
		cairo_move_to(cr, 1, 11);
		cairo_line_to(cr, 11, 1);
		cairo_move_to(cr, 3.5, 1);
		cairo_line_to(cr, 11, 1);
		cairo_line_to(cr, 11, 8.5);
	}
	cairo_set_source_rgb(cr, color[0], color[1], color[2]);
	cairo_set_line_width(cr, 1.6);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_stroke(cr);
	cairo_restore(cr);
}
