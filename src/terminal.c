/*
 * The terminal that qoo opens: with a key, from Apps, and for a program that
 * runs in one. It is the one that was chosen, or else the best of those that
 * are installed. Each has its own way to be told what to run.
 *
 * Several of them are one process however often they are started, and that one
 * process has a single keyboard: two people could not type in two windows of
 * it at once, and what an agent runs would be a child of a person's terminal.
 * So qoo has each window it opens be a process of its own, where the terminal
 * has an option for that and nobody has said otherwise.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "shell.h"

/* In the order they are taken where nobody has chosen. */
static const struct qoo_terminal kinds[] = {
	{"ghostty", "Ghostty", "com.mitchellh.ghostty", "-e",
		"--gtk-single-instance=false", "gtk-single-instance"},
	{"kitty", "kitty", "kitty", "--", NULL, NULL},
	{"alacritty", "Alacritty", "Alacritty", "-e", NULL, NULL},
	{"wezterm", "WezTerm", "org.wezfurlong.wezterm", "start --",
		"start --always-new-process", "--always-new-process"},
	{"foot", "Foot", "foot", "-e", NULL, NULL},
	{"ptyxis", "Ptyxis", "org.gnome.Ptyxis", "--", "--standalone", "--standalone"},
	{"gnome-terminal", "GNOME Terminal", "org.gnome.Terminal", "--", NULL, NULL},
	{"kgx", "Console", "org.gnome.Console", "-e", NULL, NULL},
	{"konsole", "Konsole", "org.kde.konsole", "-e", NULL, NULL},
	{"xfce4-terminal", "Xfce Terminal", "xfce4-terminal", "-x", "--disable-server",
		"--disable-server"},
	{"xterm", "XTerm", "debian-xterm", "-e", NULL, NULL}, // (needs X: only if that is there)
	{"x-terminal-emulator", "Terminal", "", "-e", NULL, NULL}, // (what Debian says it is)
};
enum { KINDS = sizeof(kinds) / sizeof(kinds[0]) };

/* Which of them does this start? NULL: none that is known here. */
const struct qoo_terminal *qoo_terminal_kind(const char *command) {
	size_t len;
	const char *program = qoo_program_of(command, &len);
	for (size_t i = 0; i < len; i++) {
		if (program[i] == '/') {
			program += i + 1; // (the program, not the way to it)
			len -= i + 1;
			i = (size_t)-1;
		}
	}
	for (int i = 0; i < KINDS; i++) {
		if (strlen(kinds[i].program) == len && !strncmp(kinds[i].program, program, len)) {
			return &kinds[i];
		}
	}
	return NULL;
}

/* Is that its desktop file? ("org.codeberg.dnkl.foot" is foot's as well.) */
bool qoo_terminal_is(const struct qoo_terminal *kind, const char *id) {
	const char *last = id ? strrchr(id, '.') : NULL;
	return kind && id && (!strcasecmp(kind->id, id) || !strcasecmp(kind->program, id) ||
		(last && !strcasecmp(kind->program, last + 1)));
}

static bool installed(const struct qoo_terminal *kind) {
	bool x = !strcmp(kind->program, "xterm");
	if (!strcmp(kind->program, "x-terminal-emulator")) {
		char to[4096];
		const char *link = "/etc/alternatives/x-terminal-emulator";
		x = realpath(link, to) && strstr(to, "xterm");
	}
	const char *display = getenv("DISPLAY");
	return (!x || (display && display[0])) && qoo_program_exists(kind->program);
}

/* Those there are to choose from. */
int qoo_terminals(const struct qoo_terminal **out, int most) {
	int n = 0;
	for (int i = 0; i < KINDS && n < most; i++) {
		if (installed(&kinds[i]) && (n == 0 || strcmp(kinds[i].program, "x-terminal-emulator"))) {
			out[n++] = &kinds[i];
		}
	}
	return n;
}

/* What somebody has written down for all desktops (the file is that of xdg-terminal-exec):
 * the names of desktop files, the best first. */
static const struct qoo_terminal *listed(void) {
	static const char *const names[] = {"qoo-xdg-terminals.list", "xdg-terminals.list"};
	const char *config = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
	const struct qoo_terminal *found = NULL;
	for (size_t f = 0; f < sizeof(names) / sizeof(names[0]) && !found; f++) {
		char path[1024], line[256];
		if (config && config[0]) {
			snprintf(path, sizeof(path), "%s/%s", config, names[f]);
		} else {
			snprintf(path, sizeof(path), "%s/.config/%s", home ? home : "", names[f]);
		}
		FILE *file = fopen(path, "r");
		while (file && !found && fgets(line, sizeof(line), file)) {
			char *id = line + strspn(line, " \t+");
			id[strcspn(id, ": \t\r\n")] = '\0'; // (an action can come after it)
			size_t len = strlen(id);
			if (len > 8 && !strcmp(id + len - 8, ".desktop")) {
				id[len - 8] = '\0';
			}
			for (int i = 0; i < KINDS && id[0] && !found; i++) {
				found = qoo_terminal_is(&kinds[i], id) && installed(&kinds[i]) ? &kinds[i] : NULL;
			}
		}
		if (file) {
			fclose(file);
		}
	}
	return found;
}

/* Is there something to start in this? More than a plain name is for the shell to say. */
static bool there(const char *command) {
	char first[256];
	command += strspn(command, " ");
	size_t len = strcspn(command, " ");
	if (!len || len >= sizeof(first)) {
		return len > 0;
	}
	memcpy(first, command, len);
	first[len] = '\0';
	return strpbrk(first, "|&;<>()$`\"'\\*?[]{}~=") || !strcmp(first, "exec") ||
		qoo_program_exists(first);
}

/* The terminal as things are: one may have been installed a moment ago. */
const char *qoo_terminal_now(struct qoo_server *server) {
	static char now[1024];
	const char *chosen = getenv("QOO_TERMINAL");
	const struct qoo_terminal *kind = NULL;
	bool any = chosen && chosen[strspn(chosen, " ")];
	server->terminal_gone = any && !there(chosen);
	if (!any || server->terminal_gone) {
		kind = listed();
		if (!kind && !qoo_terminals(&kind, 1)) {
			kind = NULL;
		}
		chosen = kind ? kind->program : "";
	}
	/* (How foot is started here, says the script that has brought it along.) */
	const char *foot = getenv("QOO_FOOT");
	snprintf(now, sizeof(now), "%s", foot && foot[0] && !strcmp(chosen, "foot") ? foot : chosen);
	server->terminal_cmd = now;
	return now;
}

/* What to start for a terminal (`command` is NULL), or to have something run in one.
 * NULL: there is no terminal. */
char *qoo_terminal_run(struct qoo_server *server, struct qoo_cursor *cursor, const char *command) {
	struct qoo_grant *grant = qoo_lent(cursor);
	const char *terminal = qoo_terminal_now(server), *run = "-e";
	if (grant && grant->apart == QOO_APART_BOX) {
		terminal = "foot"; // (that is the one in there)
	} else if (qoo_terminal_kind(terminal)) {
		run = qoo_terminal_kind(terminal)->run;
	}
	/* ("wezterm start" may be in it already.) */
	size_t verb = strcspn(run, " ");
	const char *at = run[verb] ? strstr(terminal, " start") : NULL;
	if (at && (at[1 + verb] == ' ' || !at[1 + verb])) {
		run += verb + 1;
	}
	char *line = NULL;
	if (!terminal[0] || asprintf(&line, "%s%s%s%s%s", terminal, command ? " " : "",
			command ? run : "", command ? " " : "", command ? command : "") < 0) {
		return NULL;
	}
	return line;
}

/* The same with a process of its own for the window; or NULL if there is nothing to add. */
char *qoo_terminal_alone(const char *command) {
	const struct qoo_terminal *kind = qoo_terminal_kind(command);
	if (!kind || !kind->alone || strstr(command, kind->said)) {
		return NULL;
	}
	size_t len;
	const char *program = qoo_program_of(command, &len), *rest = program + len;
	const char *alone = kind->alone;
	/* (Two words, and the first may be there: "wezterm start".) */
	size_t verb = strcspn(alone, " ");
	const char *next = rest + strspn(rest, " ");
	if (alone[verb]) {
		if (!strncmp(next, alone, verb) && (next[verb] == ' ' || !next[verb])) {
			rest = next + verb;
			alone += verb + 1;
		} else if (next[0]) {
			return NULL; // (it does something else)
		}
	} else if (next[0] == '+') {
		return NULL; // (nor does this open a terminal: "ghostty +list-fonts")
	}
	char *line = NULL;
	return asprintf(&line, "%.*s %s%s", (int)(rest - command), command, alone, rest) < 0 ?
		NULL : line;
}

/* In an agent's container the terminal is foot, whatever it is out here. What is to run
 * for `command` in there; or NULL if that does not start the terminal. */
char *qoo_terminal_boxed(const char *terminal, const char *command) {
	const struct qoo_terminal *kind = qoo_terminal_kind(terminal);
	size_t len = strlen(terminal), run = kind ? strlen(kind->run) : 0;
	if (!len || strncmp(command, terminal, len) || (command[len] != ' ' && command[len])) {
		return NULL;
	}
	const char *rest = command + len;
	bool runs = kind && rest[0] && !strncmp(rest + 1, kind->run, run) && rest[1 + run] == ' ';
	char *line = NULL;
	return asprintf(&line, "foot%s%s", runs ? " -e" : "", runs ? rest + 1 + run : rest) < 0 ?
		NULL : line;
}
