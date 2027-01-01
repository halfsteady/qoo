/*
 * Programs that ask to be started with the desktop (freedesktop's "Desktop
 * Application Autostart"): the .desktop files in ~/.config/autostart and
 * /etc/xdg/autostart. One in the first stands in for one of the same name in
 * the second. They are cursor 1's, as is what `autostart =` in qoo's own
 * config file starts.
 */
#include <ctype.h>
#include <dirent.h>
#include <glib.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "shell.h"

/* What has no business here. For all but the first that goes only for a file that
 * came with a package: what a person has added themselves is their word. */
static bool never_here(const char *id, bool theirs) {
	static const char *const never[] = {
		/* It makes one more pointer, which in qoo is one more person; and the
		 * clipboard it shares is that of X11. */
		"spice-vdagent",
		/* These belong to X11 desktops, and their files do not say so. */
		"light-locker", "picom", "xbindkeys", "vmware-user",
	};
	for (size_t i = 0; i < (theirs ? 1 : sizeof(never) / sizeof(never[0])); i++) {
		if (!strcmp(never[i], id)) {
			return true;
		}
	}
	return false;
}

/* Is one of the names of this desktop in the list at `key`? */
static bool names_us(GKeyFile *file, const char *key, bool *there) {
	char **list = g_key_file_get_string_list(file, G_KEY_FILE_DESKTOP_GROUP, key, NULL, NULL);
	char **us = g_strsplit(getenv("XDG_CURRENT_DESKTOP") ? getenv("XDG_CURRENT_DESKTOP") : "",
		":", -1);
	bool found = false;
	for (int i = 0; list && us[i]; i++) {
		found = found || (us[i][0] && g_strv_contains((const char *const *)list, us[i]));
	}
	if (there) {
		*there = list != NULL;
	}
	g_strfreev(us);
	g_strfreev(list);
	return found;
}

/* "if-exists FILE" and "unless-exists FILE", in the person's config directory.
 * The other conditions there are ask for something of a desktop's own. */
static bool condition_holds(const char *condition) {
	bool unless = g_str_has_prefix(condition, "unless-exists ");
	if (!unless && !g_str_has_prefix(condition, "if-exists ")) {
		return false;
	}
	char *path = g_build_filename(g_get_user_config_dir(), strchr(condition, ' ') + 1, NULL);
	bool exists = access(path, F_OK) == 0;
	g_free(path);
	return exists != unless;
}

/* Its command line, as the shell is to have it: without the places for files
 * to open (%U and so on), and in the directory it asks for. */
static char *command_of(GKeyFile *file, const char *name) {
	char *exec = g_key_file_get_string(file, G_KEY_FILE_DESKTOP_GROUP, "Exec", NULL);
	GString *cmd = g_string_new(NULL);
	for (const char *p = exec ? exec : ""; *p; p++) {
		if (*p != '%') {
			g_string_append_c(cmd, *p);
		} else if (*++p == '%') {
			g_string_append_c(cmd, '%');
		} else if (*p == 'c') {
			char *quoted = g_shell_quote(name);
			g_string_append(cmd, quoted);
			g_free(quoted);
		} else if (!*p) {
			break;
		}
	}
	g_strstrip(cmd->str);
	g_free(exec);
	char *dir = g_key_file_get_string(file, G_KEY_FILE_DESKTOP_GROUP, "Path", NULL);
	if (dir && dir[0] && cmd->str[0]) {
		char *quoted = g_shell_quote(dir), *both;
		both = g_strdup_printf("cd %s && %s", quoted, cmd->str);
		g_string_assign(cmd, both);
		g_free(both);
		g_free(quoted);
	}
	g_free(dir);
	return g_string_free(cmd, !cmd->str[0]);
}

/* Read one. False if it is not to be started here. */
static bool starter_read(struct qoo_server *server, const char *path, const char *id,
		bool theirs, struct qoo_starter *starter) {
	static const char *const group = G_KEY_FILE_DESKTOP_GROUP;
	GKeyFile *file = g_key_file_new();
	bool only, wanted = false;
	char *type = NULL, *try = NULL, *phase = NULL, *condition = NULL;
	if (!g_key_file_load_from_file(file, path, G_KEY_FILE_NONE, NULL)) {
		goto done;
	}
	type = g_key_file_get_string(file, group, "Type", NULL);
	try = g_key_file_get_string(file, group, "TryExec", NULL);
	phase = g_key_file_get_string(file, group, "X-GNOME-Autostart-Phase", NULL);
	condition = g_key_file_get_string(file, group, "AutostartCondition", NULL);
	bool ours = names_us(file, "OnlyShowIn", &only);
	if ((type && strcmp(type, "Application")) || never_here(id, theirs) ||
			g_key_file_get_boolean(file, group, "Hidden", NULL) ||
			(only && !ours) || names_us(file, "NotShowIn", NULL) ||
			(g_key_file_has_key(file, group, "X-GNOME-Autostart-enabled", NULL) &&
			!g_key_file_get_boolean(file, group, "X-GNOME-Autostart-enabled", NULL)) ||
			/* (Steps in the start of a GNOME session, or for systemd to do. And
			 * a condition that only KDE can look up.) */
			(phase && phase[0]) ||
			g_key_file_has_key(file, group, "X-KDE-autostart-condition", NULL) ||
			g_key_file_get_boolean(file, group, "X-GNOME-HiddenUnderSystemd", NULL) ||
			(try && try[0] && !qoo_program_exists(try)) ||
			(condition && condition[0] && !condition_holds(condition))) {
		goto done;
	}
	*starter = (struct qoo_starter){.id = g_strdup(id),
		.name = g_key_file_get_locale_string(file, group, "Name", NULL, NULL),
		.terminal = g_key_file_get_boolean(file, group, "Terminal", NULL)};
	if (!starter->name || !starter->name[0]) {
		g_free(starter->name);
		starter->name = g_strdup(id);
	}
	starter->exec = command_of(file, starter->name);
	char key[300];
	snprintf(key, sizeof(key), "autostart.%s", id);
	const char *set = qoo_setting_get(server, key);
	starter->off = set && !strcmp(set, "off");
	wanted = starter->exec != NULL;
	if (!wanted) {
		g_free(starter->id);
		g_free(starter->name);
	}
done:
	g_free(type);
	g_free(try);
	g_free(phase);
	g_free(condition);
	g_key_file_free(file);
	return wanted;
}

static int starter_compare(const void *a, const void *b) {
	const struct qoo_starter *x = a, *y = b;
	int by_name = strcasecmp(x->name, y->name);
	return by_name ? by_name : strcmp(x->id, y->id);
}

/* All that would start with qoo, those switched off in Settings too. */
int qoo_starters(struct qoo_server *server, struct qoo_starter **starters) {
	GArray *list = g_array_new(FALSE, TRUE, sizeof(struct qoo_starter));
	GHashTable *seen = g_hash_table_new_full(g_str_hash, g_str_equal, g_free, NULL);
	const char *const *system = g_get_system_config_dirs();
	for (int i = -1; i < 0 || system[i]; i++) {
		char *dir = g_build_filename(i < 0 ? g_get_user_config_dir() : system[i], "autostart", NULL);
		DIR *d = opendir(dir);
		struct dirent *entry;
		while (d && (entry = readdir(d))) {
			size_t len = strlen(entry->d_name);
			if (len < 9 || strcmp(entry->d_name + len - 8, ".desktop") ||
					!g_hash_table_add(seen, g_strdup(entry->d_name))) {
				continue; // (or a file of that name has had its say)
			}
			char *path = g_build_filename(dir, entry->d_name, NULL);
			char *id = g_strndup(entry->d_name, len - 8);
			struct qoo_starter starter;
			if (starter_read(server, path, id, i < 0, &starter)) {
				g_array_append_val(list, starter);
			}
			g_free(id);
			g_free(path);
		}
		if (d) {
			closedir(d);
		}
		g_free(dir);
	}
	g_hash_table_destroy(seen);
	int n = (int)list->len;
	*starters = (struct qoo_starter *)g_array_free(list, FALSE);
	if (n > 1) {
		qsort(*starters, (size_t)n, sizeof(**starters), starter_compare);
	}
	return n;
}

void qoo_starters_free(struct qoo_starter *starters, int n) {
	for (int i = 0; i < n; i++) {
		g_free(starters[i].id);
		g_free(starters[i].name);
		g_free(starters[i].exec);
	}
	g_free(starters);
}

void qoo_autostart_write(struct qoo_server *server, FILE *out) {
	struct qoo_starter *starters;
	int n = qoo_starters(server, &starters);
	fputs("{\"ok\":true,\"apps\":[", out);
	for (int i = 0; i < n; i++) {
		fputs(i ? ",{\"id\":" : "{\"id\":", out);
		qoo_json_string(out, starters[i].id);
		fputs(",\"name\":", out);
		qoo_json_string(out, starters[i].name);
		fputs(",\"command\":", out);
		qoo_json_string(out, starters[i].exec);
		fprintf(out, ",\"on\":%s}", starters[i].off ? "false" : "true");
	}
	fputs("]}", out);
	qoo_starters_free(starters, n);
}

static char *proc_read(const char *pid, const char *what, size_t *len) {
	char path[300];
	char *text = NULL;
	snprintf(path, sizeof(path), "/proc/%s/%s", pid, what);
	return g_file_get_contents(path, &text, len, NULL) ? text : NULL;
}

/* Is the word at `name` (a program, or the way to it) one of the first words of
 * this command? */
static bool runs(const char *cmd, const char *name) {
	char **words = NULL;
	bool found = false;
	if (g_shell_parse_argv(cmd, NULL, &words, NULL)) {
		char *base = g_path_get_basename(name);
		for (int i = 0; words[i] && !found; i++) {
			char *word = g_path_get_basename(words[i]);
			found = !strcmp(word, base);
			g_free(word);
		}
		g_free(base);
		g_strfreev(words);
	}
	return found;
}

/*
 * After "Restart qoo", or if qoo has failed, what has no window goes on running.
 * It is not started twice. We know it by what it was started with; and by its
 * name, because what it has started itself was given that too.
 */
static bool still_here(const struct qoo_starter *starter) {
	const char *runtime = getenv("XDG_RUNTIME_DIR");
	char *mark = g_strdup_printf("QOO_AUTOSTARTED=%s", starter->id);
	char *place = g_strdup_printf("XDG_RUNTIME_DIR=%s", runtime ? runtime : "");
	bool found = false;
	DIR *d = opendir("/proc");
	struct dirent *entry;
	while (!found && d && (entry = readdir(d))) {
		size_t len = 0;
		char *env = isdigit((unsigned char)entry->d_name[0]) ?
			proc_read(entry->d_name, "environ", &len) : NULL;
		bool marked = false, near = false;
		for (size_t i = 0; env && i < len; i += strlen(env + i) + 1) {
			marked = marked || !strcmp(env + i, mark);
			near = near || !strcmp(env + i, place);
		}
		g_free(env);
		char *line = marked && near ? proc_read(entry->d_name, "cmdline", &len) : NULL;
		if (line && len) {
			/* (A script's name comes after that of what runs it.) */
			size_t second = strlen(line) + 1;
			found = runs(starter->exec, line) ||
				(second < len && runs(starter->exec, line + second));
		}
		g_free(line);
	}
	if (d) {
		closedir(d);
	}
	g_free(place);
	g_free(mark);
	return found;
}

/* ---- once the session is ready ------------------------------------------ */

struct begin {
	struct qoo_server *server;
	struct wl_event_source *timer;
	uint32_t cursor;
	pid_t after;
	uint32_t since;
};

static void start_all(struct qoo_server *server, struct qoo_cursor *cursor) {
	struct qoo_starter *starters;
	int n = qoo_starters(server, &starters), without = 0;
	for (int i = 0; i < n; i++) {
		struct qoo_starter *starter = &starters[i];
		if (starter->off) {
			continue;
		}
		if (still_here(starter)) {
			wlr_log(WLR_INFO, "autostart: %s is running already", starter->id);
			continue;
		}
		char *line = NULL, *alone = NULL;
		if (starter->terminal) {
			char *exec = g_shell_quote(starter->exec);
			char *command = g_strdup_printf("sh -c %s", exec);
			line = qoo_terminal_run(server, cursor, command);
			alone = line ? qoo_terminal_alone(line) : NULL;
			g_free(command);
			g_free(exec);
			if (!line) {
				wlr_log(WLR_ERROR, "autostart: there is no terminal for %s", starter->id);
				without++;
				continue;
			}
		}
		char *id = g_shell_quote(starter->id);
		char *cmd = g_strdup_printf("export QOO_AUTOSTARTED=%s; %s%s", id, line ? "exec " : "",
			alone ? alone : line ? line : starter->exec);
		wlr_log(WLR_INFO, "autostart: %s", starter->id);
		qoo_spawn_app(server, cursor, cmd, starter->id);
		g_free(cmd);
		g_free(id);
		free(alone);
		free(line);
	}
	qoo_starters_free(starters, n);
	if (without) {
		qoo_notify_show(server, cursor, "There is no terminal here",
			"What starts with qoo in one was not started. Install a terminal, such as Ghostty or foot.");
	}
}

static int begin_check(void *data) {
	struct begin *begin = data;
	if (begin->after > 0 && kill(begin->after, 0) == 0 &&
			qoo_now_msec() - begin->since < 3000) {
		wl_event_source_timer_update(begin->timer, 50);
		return 0;
	}
	start_all(begin->server, qoo_cursor_by_id(begin->server, begin->cursor));
	wl_event_source_remove(begin->timer);
	free(begin);
	return 0;
}

/* `after` is the command that tells the session bus where the screen is, if
 * there is one: what is started here may well ask the bus for a program. (It
 * can also be one that stays. So it is not waited for very long.) */
void qoo_autostart_begin(struct qoo_server *server, struct qoo_cursor *cursor, pid_t after) {
	const char *how = getenv("QOO_AUTOSTART_APPS");
	if (how && !strcmp(how, "off")) {
		return;
	}
	struct begin *begin = calloc(1, sizeof(*begin));
	*begin = (struct begin){.server = server, .cursor = cursor->id, .after = after,
		.since = qoo_now_msec()};
	begin->timer = wl_event_loop_add_timer(server->loop, begin_check, begin);
	wl_event_source_timer_update(begin->timer, 1);
}
