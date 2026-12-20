/*
 * The config file: ~/.config/qoo/config (or $QOO_CONFIG).
 *
 *   # comment
 *   mod = super                  # or alt
 *   terminal = foot
 *   wallpaper = ~/Pictures/wall.png
 *   panel = on                   # or off
 *   pointers = separate          # or shared: every mouse drives cursor 1
 *   lock_after = 10              # minutes without input; 0 = never
 *   keyboard_layout = us,de
 *   keyboard_variant = ,nodeadkeys
 *   keyboard_options = grp:alt_shift_toggle
 *   output HDMI-A-1 mode 1920x1080@60 scale 1.5 pos 0 0
 *   output * scale 2             # every screen
 *   autostart = waybar
 *
 * Most settings are also environment variables (see `qoo -h`); the
 * environment wins, so a one-off `QOO_MOD=alt qoo` behaves as expected.
 */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

static const struct {
	const char *key, *env;
} settings[] = {
	{"mod", "QOO_MOD"},
	{"terminal", "QOO_TERMINAL"},
	{"screenshot", "QOO_SCREENSHOT"},
	{"wallpaper", "QOO_WALLPAPER"},
	{"panel", "QOO_PANEL"},
	{"pointers", "QOO_POINTERS"},
	{"desktops", "QOO_DESKTOPS"},
	{"virtual_screens", "QOO_VIRTUAL_SCREENS"},
	{"lock_after", "QOO_LOCK_AFTER"},
	{"keyboard_layout", "XKB_DEFAULT_LAYOUT"},
	{"keyboard_variant", "XKB_DEFAULT_VARIANT"},
	{"keyboard_options", "XKB_DEFAULT_OPTIONS"},
	{"keyboard_model", "XKB_DEFAULT_MODEL"},
	{"cursor_theme", "XCURSOR_THEME"},
	{"cursor_size", "XCURSOR_SIZE"},
};

static char *trim(char *text) {
	while (isspace((unsigned char)*text)) {
		text++;
	}
	char *end = text + strlen(text);
	while (end > text && isspace((unsigned char)end[-1])) {
		*--end = '\0';
	}
	return text;
}

/* "~/x" means a file in the home directory. */
static char *expand_home(const char *value) {
	const char *home = getenv("HOME");
	if (value[0] == '~' && (value[1] == '/' || value[1] == '\0') && home) {
		size_t len = strlen(home) + strlen(value);
		char *path = malloc(len);
		snprintf(path, len, "%s%s", home, value + 1);
		return path;
	}
	return strdup(value);
}

static void config_line(struct qoo_server *server, const char *path, int number,
		char *line) {
	/* A '#' starts a comment at the start of a line or after a space. */
	for (char *p = line; *p; p++) {
		if (*p == '#' && (p == line || isspace((unsigned char)p[-1]))) {
			*p = '\0';
			break;
		}
	}
	line = trim(line);
	if (!*line) {
		return;
	}
	if (!strncmp(line, "output", 6) && isspace((unsigned char)line[6])) {
		char *name = trim(line + 6);
		char *rest = name;
		while (*rest && !isspace((unsigned char)*rest)) {
			rest++;
		}
		if (!*rest) {
			wlr_log(WLR_ERROR, "%s:%d: output wants a name and settings", path,
				number);
			return;
		}
		*rest++ = '\0';
		struct qoo_output_rule *rule = calloc(1, sizeof(*rule));
		rule->name = strdup(name);
		rule->settings = strdup(trim(rest));
		wl_list_insert(server->output_rules.prev, &rule->link);
		return;
	}
	char *equals = strchr(line, '=');
	if (!equals) {
		wlr_log(WLR_ERROR, "%s:%d: expected `name = value`", path, number);
		return;
	}
	*equals = '\0';
	char *key = trim(line), *value = trim(equals + 1);
	if (!strcmp(key, "autostart")) {
		if (*value) {
			struct qoo_autostart *entry = calloc(1, sizeof(*entry));
			entry->command = strdup(value);
			wl_list_insert(server->autostart.prev, &entry->link);
		}
		return;
	}
	for (size_t i = 0; i < sizeof(settings) / sizeof(settings[0]); i++) {
		if (!strcmp(key, settings[i].key)) {
			char *expanded = !strcmp(key, "wallpaper") ? expand_home(value) :
				strdup(value);
			setenv(settings[i].env, expanded, 0); // the environment wins
			free(expanded);
			return;
		}
	}
	wlr_log(WLR_ERROR, "%s:%d: unknown setting \"%s\"", path, number, key);
}

void qoo_config_load(struct qoo_server *server) {
	wl_list_init(&server->output_rules);
	wl_list_init(&server->autostart);
	char path[512];
	const char *explicit_path = getenv("QOO_CONFIG");
	const char *config_home = getenv("XDG_CONFIG_HOME");
	const char *home = getenv("HOME");
	if (explicit_path && explicit_path[0]) {
		snprintf(path, sizeof(path), "%s", explicit_path);
	} else if (config_home && config_home[0]) {
		snprintf(path, sizeof(path), "%s/qoo/config", config_home);
	} else if (home) {
		snprintf(path, sizeof(path), "%s/.config/qoo/config", home);
	} else {
		return;
	}
	FILE *file = fopen(path, "r");
	if (!file) {
		if (explicit_path && explicit_path[0]) {
			wlr_log(WLR_ERROR, "config: cannot read %s", path);
		}
		return;
	}
	char *line = NULL;
	size_t size = 0;
	int number = 0;
	while (getline(&line, &size, file) >= 0) {
		config_line(server, path, ++number, line);
	}
	free(line);
	fclose(file);
	wlr_log(WLR_INFO, "config: read %s", path);
}
