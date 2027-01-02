/* The Lend page, Controlplaine installs and the adapters they use. */
#include <arpa/inet.h>
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <unistd.h>

#include "sheet.h"

#define LEND_MS 60000 // how long a yes given on the page waits for the question

/* ---- agents: lending this desktop to tasks on Controlplaine installs ------ */

/*
 * An install is one Controlplaine server the person has added: a name and
 * an address. Lending is done by Controlplaine's own adapter, a program
 * qoo starts once per install; the adapter asks that server which tasks
 * there are, so the page always shows what is there now.
 */
static const char *agent_command(struct qoo_server *server) {
	const char *command = qoo_setting_get(server, "agent.command");
	return command && command[0] ? command : "controlplaine-qoo";
}

static bool on_path(const char *program) {
	if (strchr(program, '/')) {
		return access(program, X_OK) == 0;
	}
	const char *path = getenv("PATH");
	char copy[4096], full[4352];
	snprintf(copy, sizeof(copy), "%s", path ? path : "/usr/local/bin:/usr/bin:/bin");
	for (char *dir = strtok(copy, ":"); dir; dir = strtok(NULL, ":")) {
		snprintf(full, sizeof(full), "%s/%s", dir, program);
		if (access(full, X_OK) == 0) {
			return true;
		}
	}
	return false;
}

/* Where the adapter is: as given, on the PATH, or in ~/.local/bin, which a
 * session started from a display manager may not have on its PATH. */
static bool agent_program(struct qoo_server *server, char *path, size_t size) {
	const char *command = agent_command(server);
	snprintf(path, size, "%s", command);
	if (on_path(command)) {
		return true;
	}
	const char *home = getenv("HOME");
	if (home && !strchr(command, '/')) {
		snprintf(path, size, "%s/.local/bin/%s", home, command);
		return access(path, X_OK) == 0;
	}
	return false;
}

static void installs_save(struct qoo_server *server) {
	char key[32], value[420];
	server->installs_loaded = true; // (from now on there is a list, if an empty one)
	for (int i = 0; i < QOO_MAX_INSTALLS; i++) {
		snprintf(key, sizeof(key), "install.%d", i + 1);
		if (i < server->ninstalls) {
			struct qoo_install *install = &server->installs[i];
			snprintf(value, sizeof(value), "%s|%s|%s|%s", install->name, install->url,
				install->task, install->cpi);
			qoo_setting_put(server, key, value);
		} else {
			qoo_setting_put(server, key, NULL);
		}
	}
	snprintf(value, sizeof(value), "%d", server->ninstalls);
	qoo_setting_put(server, "installs", value);
	qoo_settings_save(server);
}

/* Where the Controlplaine on this machine is. */
static const char *agent_local(struct qoo_server *server) {
	const char *local = qoo_setting_get(server, "agent.local");
	return local && local[0] ? local : "http://127.0.0.1:7710";
}

/* The part of this table of listening sockets that is at that port and can answer for 127.0.0.1
 * (`v4`) or ::1 (`six`): is it ours, or the system's? Somebody else's counts for more. */
enum answers { ANSWERS_NOBODY, ANSWERS_OURS, ANSWERS_OTHER };

static enum answers who_listens(const char *table, in_addr_t v4, bool six, int port) {
	char line[512], text[40];
	enum answers who = ANSWERS_NOBODY;
	FILE *file = fopen(table, "re");
	while (file && fgets(line, sizeof(line), file)) {
		unsigned at, state, uid, a[4] = {0};
		if (sscanf(line, " %*d: %32[0-9A-Fa-f]:%x %*[0-9A-Fa-f]:%*x %x %*x:%*x %*x:%*x %*x %u",
				text, &at, &state, &uid) != 4 || state != 0x0a || (int)at != port) {
			continue;
		}
		/* (The words of an address, each as it is in memory.) */
		int words = strlen(text) == 32 ? 4 : 1;
		sscanf(text, "%8x%8x%8x%8x", &a[0], &a[1], &a[2], &a[3]);
		bool any = !a[0] && !a[1] && !a[2] && !a[3];
		bool mapped = words == 4 && !a[0] && !a[1] && a[2] == htonl(0xffff);
		bool here = any || (words == 1 && v4 && a[0] == v4) ||
			(mapped && v4 && (a[3] == v4 || !a[3])) ||
			(words == 4 && six && !a[0] && !a[1] && !a[2] && a[3] == htonl(1));
		if (here && uid != getuid() && uid != 0) {
			who = ANSWERS_OTHER;
			break;
		}
		who = here ? ANSWERS_OURS : who;
	}
	if (file) {
		fclose(file);
	}
	return who;
}

/* Who answers at that address of this machine? Over http nothing else says so: a port that
 * nobody has just now can be taken by any other user. The system knows whose it is, and
 * nobody has to be asked. Of an address elsewhere it is taken to be who it says, by its
 * certificate. (The page is built again and again: every few seconds is enough for that.) */
static enum answers who_answers(const char *url, bool fresh) {
	static char asked[256];
	static int64_t when;
	static enum answers who;
	if (!fresh && !strcmp(asked, url) && qoo_now_msec() - when < 3000) {
		return who;
	}
	snprintf(asked, sizeof(asked), "%.255s", url);
	when = qoo_now_msec();
	const char *host = strstr(url, "://");
	host = host ? host + 3 : url;
	bool six = !strncmp(host, "[::1]", 5);
	size_t len = six ? 5 : strcspn(host, ":/");
	int port = host[len] == ':' ? atoi(host + len + 1) : strncmp(url, "http://", 7) ? 443 : 80;
	char name[64];
	struct in_addr v4 = {0};
	snprintf(name, sizeof(name), "%.*s", (int)len, host);
	if (!strcmp(name, "localhost")) {
		v4.s_addr = htonl(INADDR_LOOPBACK); // (curl tries both)
		six = true;
	} else if (!six && (len >= sizeof(name) || inet_pton(AF_INET, name, &v4) != 1 ||
			ntohl(v4.s_addr) >> 24 != 127)) {
		return who = ANSWERS_OURS;
	}
	who = who_listens("/proc/net/tcp", v4.s_addr, six, port);
	enum answers also = who_listens("/proc/net/tcp6", v4.s_addr, six, port);
	return who = also > who ? also : who;
}

/* The installs kept last time. Before there are any, it is the Controlplaine on this
 * machine, where the adapter looks by default: if there is one. (If not, it is looked for
 * again the next time, and the page does not offer what nobody can be lent to by.) */
static void installs_load(struct qoo_server *server) {
	if (server->installs_loaded) {
		return;
	}
	if (!qoo_setting_get(server, "installs") && who_answers(agent_local(server), false) != ANSWERS_OURS) {
		return;
	}
	server->installs_loaded = true;
	if (!qoo_setting_get(server, "installs")) {
		struct qoo_install *install = &server->installs[server->ninstalls++];
		snprintf(install->name, sizeof(install->name), "This machine");
		snprintf(install->url, sizeof(install->url), "%.255s", agent_local(server));
		install->id = ++server->install_ids;
		return;
	}
	for (int i = 0; i < QOO_MAX_INSTALLS; i++) {
		char key[32], copy[420];
		snprintf(key, sizeof(key), "install.%d", i + 1);
		const char *saved = qoo_setting_get(server, key);
		if (!saved) {
			break;
		}
		snprintf(copy, sizeof(copy), "%s", saved);
		char *url = strchr(copy, '|');
		if (!url) {
			continue;
		}
		*url++ = '\0';
		char *task = strchr(url, '|');
		if (task) {
			*task++ = '\0';
		}
		char *cpi = task ? strchr(task, '|') : NULL;
		if (cpi) {
			*cpi++ = '\0';
		}
		struct qoo_install *install = &server->installs[server->ninstalls++];
		qoo_text_line(install->name, sizeof(install->name), copy);
		snprintf(install->url, sizeof(install->url), "%.255s", url);
		snprintf(install->task, sizeof(install->task), "%.95s", task ? task : "");
		snprintf(install->cpi, sizeof(install->cpi), "%.71s", cpi ? cpi : "");
		install->id = ++server->install_ids;
	}
}

static struct qoo_install *install_by_id(struct qoo_server *server, uint32_t id) {
	for (int i = 0; i < server->ninstalls; i++) {
		if (server->installs[i].id == id) {
			return &server->installs[i];
		}
	}
	return NULL;
}

/* An address as the adapter wants it: http or https, a host, nothing after. */
static bool clean_url(char *to, size_t size, const char *from) {
	while (*from == ' ') {
		from++;
	}
	size_t n = 0;
	for (; *from && n + 1 < size; from++) {
		if ((unsigned char)*from > 0x20 && *from != '|') {
			to[n++] = *from;
		}
	}
	to[n] = '\0';
	while (n > 0 && to[n - 1] == '/') {
		to[--n] = '\0';
	}
	bool plain = !strncmp(to, "http://", 7);
	const char *host = !strncmp(to, "https://", 8) ? to + 8 : plain ? to + 7 : NULL;
	if (!host || !host[0] || strpbrk(host, "/?#@")) {
		return false;
	}
	/* Unencrypted only to this machine itself. */
	size_t len = strcspn(host, ":");
	if (host[0] == '[') {
		len = strcspn(host, "]") + 1;
	}
	char name[64];
	struct in_addr v4;
	snprintf(name, sizeof(name), "%.*s", (int)len, host);
	return !plain || !strcmp(name, "localhost") || !strcmp(name, "[::1]") ||
		(len < sizeof(name) && inet_pton(AF_INET, name, &v4) == 1 &&
			ntohl(v4.s_addr) >> 24 == 127); // (an address, not "127.example.com")
}

/*
 * An address as people give it: typed without https://, or taken from the browser with the
 * page they were at behind it. Only the server counts. `why` is what to say if it is none.
 */
static bool typed_url(char *to, size_t size, const char *from, const char **why) {
	char text[1024], full[300];
	*why = "that is not an address. One looks like cp.example.com, or https://cp.example.com";
	if (g_strlcpy(text, from, sizeof(text)) >= sizeof(text)) {
		return false;
	}
	g_strstrip(text);
	char *name = strstr(text, "://");
	bool plain = false, bare = !name;
	if (name) {
		*name = '\0';
		name += 3;
		plain = !g_ascii_strcasecmp(text, "http"); // (a phone begins it with a capital)
		if (!plain && g_ascii_strcasecmp(text, "https")) {
			return false;
		}
	} else {
		name = text;
	}
	name[strcspn(name, "/?#")] = '\0';
	/* A name or a number, and then a port or nothing. Whatever else is in it is not left
	 * out: it would be another address than the one that was given. */
	bool six = name[0] == '[';
	size_t len = six ? strcspn(name, "]") + 1 : strcspn(name, ":");
	if (!len || len > strlen(name)) {
		return false;
	}
	for (size_t i = six; i < len - six; i++) {
		if (six ? !g_ascii_isxdigit(name[i]) && !strchr(":.", name[i]) :
				!(name[i] & 0x80) && !g_ascii_isalnum(name[i]) && !strchr(".-_", name[i])) {
			return false;
		}
	}
	const char *port = name + len;
	if (port[0] && (port[0] != ':' || !port[1] || port[1 + strspn(port + 1, "0123456789")] ||
			strlen(port) > 6 || atoi(port + 1) < 1 || atoi(port + 1) > 65535)) {
		return false;
	}
	/* Without https://, a word is no address yet: a dot or a port makes it one. */
	if (bare && !six && !port[0] && !memchr(name, '.', len) && strcmp(name, "localhost")) {
		return false;
	}
	if (snprintf(full, sizeof(full), "http://%s", name) + 1 >= (int)size) {
		return false;
	}
	/* This machine itself is asked without encryption, as it is everywhere else here. */
	if ((plain || bare) && clean_url(to, size, full)) {
		return true;
	}
	if (plain) {
		*why = "http:// is not encrypted, so it is only for this machine. "
			"Use the address with https://";
		return false;
	}
	snprintf(full, sizeof(full), "https://%s", name);
	return clean_url(to, size, full);
}

/* What may be the matter with an address where nobody answers, if that can be told. */
static const char *unreached(const char *url) {
	const char *host = strstr(url, "://");
	host = host ? host + 3 : url;
	size_t len = strcspn(host, ":/");
	return len > 7 && !g_ascii_strncasecmp(host + len - 7, ".ts.net", 7) ?
		" Names that end in ts.net need Tailscale on this machine, signed in." : "";
}

/* ---- asking a Controlplaine about itself --------------------------------- */

/*
 * Two questions are put to a Controlplaine over HTTP, and only when the
 * person asks: who are you (GET /api/health, when an install is added), and
 * which installs do you know (GET /api/federation/peers, of the one on
 * this machine). curl does the asking, off to one side, and leaves the
 * answer in a file; nothing is sent but the request, and redirects are
 * not followed.
 */
#define FETCH_MOST (1024 * 1024)

static pid_t fetch_start(const char *url, const char *file) {
	unlink(file);
	pid_t pid = fork();
	if (pid == 0) {
		setsid();
		qoo_child_signals();
		int null = open("/dev/null", O_RDWR);
		if (null >= 0) {
			dup2(null, STDIN_FILENO);
			dup2(null, STDOUT_FILENO);
			dup2(null, STDERR_FILENO);
		}
		/* However much it is sent, it keeps no more than this: the file is in
		 * memory. (-q: whatever is in the person's .curlrc is not for this;
		 * -g: the address is one address, not a pattern.) */
		struct rlimit most = {FETCH_MOST, FETCH_MOST};
		setrlimit(RLIMIT_FSIZE, &most);
		/* (Without encryption it stays on this machine: it is not for a proxy. For https
		 * it is as the person has it, also where they want none.) */
		const char *argv[] = {"curl", "-q", "-g", "-fsS", "--max-time", "6",
			"--max-filesize", "1048576", "--max-redirs", "0",
			"--proto", "=http,https", "-o", file, "--url", url,
			strncmp(url, "http://", 7) ? NULL : "--noproxy", "*", NULL};
		execvp("curl", (char *const *)argv);
		_exit(127);
	}
	return pid;
}

static size_t fetch_read(const char *file, char *buffer, size_t size) {
	FILE *in = fopen(file, "r");
	size_t n = 0;
	if (in) {
		n = fread(buffer, 1, size - 1, in);
		fclose(in);
	}
	buffer[n] = '\0';
	unlink(file);
	return n;
}

/* The end of the JSON value (object, array or string) starting at `p`. */
static const char *json_skip(const char *p, const char *end) {
	int depth = 0;
	bool in_string = false;
	for (; p < end; p++) {
		if (in_string) {
			if (*p == '\\' && p + 1 < end) {
				p++;
			} else if (*p == '"') {
				in_string = false;
				if (depth == 0) {
					return p + 1;
				}
			}
		} else if (*p == '"') {
			in_string = true;
		} else if (*p == '{' || *p == '[') {
			depth++;
		} else if (*p == '}' || *p == ']') {
			if (--depth <= 0) {
				return p + 1;
			}
		}
	}
	return end;
}

/* Where the value of "key" starts in the JSON text [from, end), or NULL. */
static const char *json_value(const char *from, const char *end, const char *key) {
	char quoted[80];
	int len = snprintf(quoted, sizeof(quoted), "\"%s\"", key);
	for (const char *p = from; p + len < end; p++) {
		if (memcmp(p, quoted, len)) {
			continue;
		}
		const char *q = p + len;
		while (q < end && (*q == ' ' || *q == '\n' || *q == '\t' || *q == '\r')) {
			q++;
		}
		if (q < end && *q == ':') {
			q++;
			while (q < end && (*q == ' ' || *q == '\n' || *q == '\t' || *q == '\r')) {
				q++;
			}
			return q;
		}
	}
	return NULL;
}

/* The string that is the value of "key", plain characters only. */
static bool json_string(const char *from, const char *end, const char *key,
		char *out, size_t size) {
	const char *p = json_value(from, end, key);
	out[0] = '\0';
	if (!p || p >= end || *p != '"') {
		return false;
	}
	size_t n = 0;
	for (p++; p < end && *p != '"' && n + 1 < size; p++) {
		if (*p == '\\' && p + 1 < end) {
			p++; // (the character after a backslash, as it is)
			unsigned code;
			char hex[5] = {0};
			if (*p == 'u' && end - p > 4) {
				memcpy(hex, p + 1, 4);
			}
			if (hex[0] && strspn(hex, "0123456789abcdefABCDEF") == 4 &&
					sscanf(hex, "%x", &code) == 1) {
				p += 4;
				char utf8[8];
				int len = code >= 0x20 && code != '|' && (code & 0xf800) != 0xd800 ?
					xkb_keysym_to_utf8(xkb_utf32_to_keysym(code), utf8, sizeof(utf8)) : 0;
				if (len > 1 && n + (size_t)len <= size) {
					memcpy(out + n, utf8, (size_t)len - 1);
					n += (size_t)len - 1;
				}
				continue;
			}
		}
		if ((unsigned char)*p >= 0x20 && *p != '|') {
			out[n++] = *p;
		}
	}
	out[n] = '\0';
	char whole[256];
	qoo_text_line(whole, sizeof(whole), out);
	snprintf(out, size, "%s", whole);
	return out[0] != '\0';
}

static void install_file(struct qoo_server *server, const char *what, char *path,
		size_t size) {
	snprintf(path, size, "%s.%s.json", server->ipc_path, what);
}

/* Begin adding an install: first it is asked who it is. `expect` is who
 * it has to be, when it was offered by this machine's Controlplaine. */
static void install_add_begin(struct qoo_server *server, const char *name,
		const char *url, const char *expect) {
	char clean[256], file[512], ask[300];
	const char *why = "there are as many as the list can hold";
	if (server->install_pending.active) {
		return;
	}
	if (server->ninstalls >= QOO_MAX_INSTALLS || !typed_url(clean, sizeof(clean), url, &why)) {
		snprintf(server->install_note, sizeof(server->install_note), "Not added: %s.", why);
		return;
	}
	for (int i = 0; i < server->ninstalls; i++) {
		if (!strcmp(server->installs[i].url, clean)) {
			snprintf(server->install_note, sizeof(server->install_note),
				"%s is already in the list.", server->installs[i].name);
			return;
		}
	}
	server->install_pending.active = true;
	size_t n = 0;
	for (const char *p = name ? name : ""; *p && n + 1 < sizeof(server->install_pending.name); p++) {
		if (*p != '|' && (unsigned char)*p >= 0x20) {
			server->install_pending.name[n++] = *p;
		}
	}
	server->install_pending.name[n] = '\0';
	snprintf(server->install_pending.url, sizeof(server->install_pending.url), "%s", clean);
	snprintf(server->install_pending.expect, sizeof(server->install_pending.expect),
		"%.71s", expect ? expect : "");
	server->install_note[0] = '\0';
	install_file(server, "health", file, sizeof(file));
	snprintf(ask, sizeof(ask), "%s/api/health", clean);
	server->install_pending.pid = fetch_start(ask, file);
}

/* See whether the answers asked for have come, and act on them. */
static void installs_poll(struct qoo_server *server) {
	char file[512];
	static char buffer[FETCH_MOST + 1];
	if (server->install_pending.active && (server->install_pending.pid <= 0 ||
			kill(server->install_pending.pid, 0) != 0)) {
		char cpi[72], name[48];
		const char *url = server->install_pending.url;
		const char *expect = server->install_pending.expect;
		server->install_pending.active = false;
		install_file(server, "health", file, sizeof(file));
		size_t n = fetch_read(file, buffer, sizeof(buffer));
		const char *end = buffer + n;
		bool answered = json_string(buffer, end, "installation_id", cpi, sizeof(cpi));
		const char *about = json_value(buffer, end, "installation");
		name[0] = '\0';
		if (about && *about == '{') {
			json_string(about, json_skip(about, end), "name", name, sizeof(name));
		}
		char label[sizeof(server->installs[0].name)];
		const char *names[] = {server->install_pending.name, name, strstr(url, "://") + 3};
		label[0] = '\0';
		for (int i = 0; i < 3 && !label[0]; i++) { // (one of blanks only is none)
			qoo_text_line(label, sizeof(label), names[i]);
			g_strstrip(label);
		}
		if (expect[0] && (!answered || strcmp(cpi, expect))) {
			snprintf(server->install_note, sizeof(server->install_note), answered ?
				"Not added: what answers at %.120s is not the install this "
				"machine knows as %s." :
				"Not added: %.120s did not answer, so it could not be checked.",
				url, label);
		} else if (server->ninstalls < QOO_MAX_INSTALLS) {
			struct qoo_install *added = &server->installs[server->ninstalls++];
			memset(added, 0, sizeof(*added));
			added->id = ++server->install_ids;
			snprintf(added->name, sizeof(added->name), "%s", label);
			snprintf(added->url, sizeof(added->url), "%.255s", url);
			snprintf(added->cpi, sizeof(added->cpi), "%s", answered ? cpi : "");
			installs_save(server);
			if (!answered && !qoo_program_exists("curl")) {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %s. Nobody has asked it who it is: that takes curl, which "
					"is not on this machine.", label);
			} else if (!answered) {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %s, but %.90s did not answer just now.%s", label, url,
					unreached(url));
			} else if (!strstr(buffer, "\"qoo_v1\"")) {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %s. It does not say it can be lent a qoo desktop; "
					"it may need updating.", label);
			} else {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %s.", label);
			}
		}
	}
	if (server->install_find == 1 && (server->install_find_pid <= 0 ||
			kill(server->install_find_pid, 0) != 0)) {
		install_file(server, "peers", file, sizeof(file));
		size_t n = fetch_read(file, buffer, sizeof(buffer));
		const char *end = buffer + n;
		const char *list = json_value(buffer, end, "peers");
		server->install_find = 2;
		server->ninstall_found = 0;
		if (!list || *list != '[') {
			server->install_find = 0;
			snprintf(server->install_note, sizeof(server->install_note),
				"The Controlplaine on this machine (%.120s) did not answer.",
				agent_local(server));
			return;
		}
		const char *list_end = json_skip(list, end);
		for (const char *p = list + 1; p < list_end &&
				server->ninstall_found < QOO_MAX_INSTALLS; p++) {
			if (*p != '{') {
				continue;
			}
			const char *object_end = json_skip(p, list_end);
			char url[256], clean[256];
			int at = server->ninstall_found;
			if (json_string(p, object_end, "origin", url, sizeof(url)) &&
					clean_url(clean, sizeof(clean), url) &&
					json_string(p, object_end, "installation_id",
						server->install_found[at].cpi,
						sizeof(server->install_found[at].cpi))) {
				snprintf(server->install_found[at].url,
					sizeof(server->install_found[at].url), "%s", clean);
				if (!json_string(p, object_end, "alias", server->install_found[at].name,
						sizeof(server->install_found[at].name))) {
					qoo_text_line(server->install_found[at].name,
						sizeof(server->install_found[at].name),
						strstr(clean, "://") + 3);
				}
				server->ninstall_found++;
			}
			p = object_end - 1;
		}
	}
}

static bool install_running(struct qoo_server *server, struct qoo_install *install) {
	if (install->pid > 0 && kill(install->pid, 0) != 0) {
		install->pid = 0;
	}
	if (install->pid <= 0 && install->in > 0) {
		close(install->in);
		install->in = 0;
	}
	return install->pid > 0;
}

static void install_log_path(struct qoo_server *server, struct qoo_install *install,
		char *path, size_t size) {
	snprintf(path, size, "%s.agent-%u.log", server->ipc_path, install->id);
}

/* Say something to an install's adapter, which listens on its input. */
static void install_say(struct qoo_install *install, const char *line) {
	if (install->in > 0) {
		ssize_t n = write(install->in, line, strlen(line));
		(void)n; // (it has gone: install_running will notice)
	}
}

/* An adapter that was asked to stop and is still there a moment later. */
static int agent_handle_reap(void *data) {
	struct qoo_server *server = data;
	for (size_t i = 0; i < sizeof(server->agent_dying) / sizeof(server->agent_dying[0]); i++) {
		pid_t pid = server->agent_dying[i];
		server->agent_dying[i] = 0;
		if (pid > 0 && kill(pid, 0) == 0) {
			kill(-pid, SIGTERM); // (it is the leader of its own group)
		}
	}
	return 0;
}

/* Ask an install's adapter to stop: in words, by ending its input, and if
 * neither has worked two seconds on (or at once, `now`), with a signal. */
static void install_stop(struct qoo_server *server, struct qoo_install *install,
		bool now) {
	if (!install_running(server, install)) {
		return;
	}
	install_say(install, "stop\n");
	close(install->in); // (the end of its input ends the share too)
	install->in = 0;
	pid_t pid = install->pid;
	install->pid = 0;
	size_t slots = sizeof(server->agent_dying) / sizeof(server->agent_dying[0]);
	size_t slot = 0;
	while (slot < slots && server->agent_dying[slot] > 0) {
		slot++;
	}
	if (now || slot == slots) {
		kill(-pid, SIGTERM);
		return;
	}
	server->agent_dying[slot] = pid;
	if (!server->agent_reaper) {
		server->agent_reaper =
			wl_event_loop_add_timer(server->loop, agent_handle_reap, server);
	}
	wl_event_source_timer_update(server->agent_reaper, 2000);
}

/* What they say is not to fill the runtime directory. Is there one that runs? */
bool qoo_agent_logs(struct qoo_server *server) {
	bool any = false;
	for (int i = 0; i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		if (install->pid > 0) {
			char log[512];
			install_log_path(server, install, log, sizeof(log));
			qoo_log_cut(log, 1024 * 1024);
			any = true;
		}
	}
	return any;
}

/* qoo is closing: stop every adapter the settings page started. */
void qoo_agent_stop(struct qoo_server *server) {
	for (int i = 0; i < server->ninstalls; i++) {
		install_stop(server, &server->installs[i], true);
		char log[512]; // (numbered from 1 each time: not for the next to find)
		install_log_path(server, &server->installs[i], log, sizeof(log));
		unlink(log);
	}
	agent_handle_reap(server);
}

/* Is the next one lent to do things, and not only to look? */
static bool lend_acts(struct qoo_server *server) {
	const char *value = qoo_setting_get(server, "agent.control");
	return !value || !value[0] || !strcmp(value, "on");
}

/* What is lent if nobody says anything else. */
static void terms_usual(struct qoo_server *server, struct qoo_terms *terms) {
	*terms = (struct qoo_terms){.view = !lend_acts(server), .desktop = -1,
		.level = qoo_agents_level(server), .apart = qoo_apart_chosen(server)};
	snprintf(terms->screen, sizeof(terms->screen), "%s",
		sheet_setting_or_env(server, "agent.screen", NULL));
	/* Only the initial choice, visible before lending. A screen lost
	 * while the page is open still needs a new choice. */
	if (terms->screen[0] && !sheet_screen_of(server, terms->screen)) {
		struct qoo_output *main = qoo_output_at(server, 0, 0);
		if (main && strlen(main->wlr_output->name) < sizeof(terms->screen)) {
			strcpy(terms->screen, main->wlr_output->name);
		}
	}
	snprintf(terms->name, sizeof(terms->name), "%s",
		sheet_setting_or_env(server, "agent.name", NULL));
}

/* To the one desktop that it was asked for, or that whoever is lending is on. */
static void terms_here(struct qoo_sheet *sheet, struct qoo_terms *terms,
		struct qoo_cursor *by) {
	struct qoo_output *at = sheet->output[0] ?
		qoo_place_by_name(by->server, sheet->output) : NULL;
	int on = sheet->desktop;
	if (!at || on < 0 || on >= at->ndesktops) {
		on = qoo_cursor_desktop(by, &at);
	}
	while (at && on > 0 && at->desktop_owner[on]) {
		on--; // (one for a full-screen window goes with the one that came from)
	}
	terms->desktop = at && on >= 0 ? on : -2;
	snprintf(terms->screen, sizeof(terms->screen), "%s", at ? at->wlr_output->name : "");
}

/* With one of the switches the other way. Whoever is lent a cursor sees what is there, or
 * opens apps of their own: with neither there would be nothing for them. */
static void terms_switch(struct qoo_terms *terms, enum qoo_can can) {
	terms->level = qoo_level_switch(terms->level, can);
	if (terms->level < QOO_SEE && !qoo_has(terms->level, QOO_OPEN)) {
		terms->level |= QOO_OPEN;
	}
	terms->view = terms->level == QOO_SEE; // (they do nothing, then)
}

static bool usually_here(struct qoo_server *server) {
	return !strcmp(sheet_setting_or_env(server, "agent.desktop", NULL), "on");
}

static bool terms_are_usual(struct qoo_server *server, const struct qoo_terms *terms) {
	struct qoo_terms usual;
	terms_usual(server, &usual);
	return terms->level == usual.level && !strcmp(terms->name, usual.name) &&
		(terms->view || terms->apart == usual.apart) &&
		(terms->desktop >= 0) == usually_here(server) &&
		(terms->desktop >= 0 || !strcmp(terms->screen, usual.screen));
}

/* The caller saves these permissions together with any other choices. */
static void put_permissions(struct qoo_server *server, const struct qoo_terms *terms) {
	qoo_setting_put(server, "agent.control", terms->view ? "off" : "on");
	if (!terms->view) {
		qoo_setting_put(server, "agent.windows", terms->level == (QOO_SEE | QOO_OPEN) ? "own" :
			qoo_level_name(terms->level));
	}
}

/* What an agent may do, unless something else is said when it is lent a cursor. */
enum qoo_level qoo_agents_level(struct qoo_server *server) {
	enum qoo_level level = qoo_level_chosen(server, true);
	return !lend_acts(server) || (level < QOO_SEE && !qoo_has(level, QOO_OPEN)) ? QOO_SEE : level;
}

/* From now on, with one of the switches the other way. */
void qoo_agents_switch(struct qoo_server *server, enum qoo_can can) {
	struct qoo_terms usual;
	terms_usual(server, &usual);
	terms_switch(&usual, can);
	put_permissions(server, &usual);
	qoo_settings_save(server);
}

static void terms_keep(struct qoo_server *server, const struct qoo_terms *terms) {
	put_permissions(server, terms);
	qoo_setting_put(server, "agent.desktop", terms->desktop >= 0 ? "on" : NULL);
	if (terms->desktop < 0) {
		qoo_setting_put(server, "agent.screen", terms->screen[0] ? terms->screen : NULL);
	}
	if (!terms->view) {
		qoo_setting_put(server, "agent.apart",
			terms->apart == QOO_APART_BOX ? "on" : "door");
	}
	qoo_setting_put(server, "agent.name", terms->name[0] ? terms->name : NULL);
	qoo_settings_save(server);
}

/* The adapter checks the screen in the answer against -screen. Even a
 * single desktop has a screen, except that a Home is never named. */
static const char *adapter_screen(const struct qoo_terms *terms) {
	return qoo_home_name(terms->screen) ? "" : terms->screen;
}

/*
 * Start the adapter for an install. It lists the tasks there are, and waits to
 * be told the number of one. It is run as it is, with no shell. What it prints goes to a file for the page to show,
 * and qoo holds the other end of its standard input: the adapter takes the
 * end of its input to mean the share is over.
 */
static void install_start(struct qoo_server *server, struct qoo_install *install,
		const struct qoo_terms *terms) {
	char program[600], name[60], screen[64], log[512];
	char *argv[12];
	int argc = 0;
	if (install_running(server, install) ||
			!agent_program(server, program, sizeof(program))) {
		return;
	}
	argv[argc++] = program;
	argv[argc++] = "-server";
	argv[argc++] = install->url;
	if (terms->name[0]) {
		snprintf(name, sizeof(name), "%s", terms->name); // (room for " (SCREEN)" after it)
		argv[argc++] = "-name";
		argv[argc++] = name;
	}
	/* (That it is kept to a desktop, qoo sees to by itself.) */
	if (adapter_screen(terms)[0]) {
		snprintf(screen, sizeof(screen), "%s", adapter_screen(terms));
		argv[argc++] = "-screen";
		argv[argc++] = screen;
	}
	if (!terms->view) {
		argv[argc++] = "-control";
	}
	argv[argc] = NULL;
	install_log_path(server, install, log, sizeof(log));
	unlink(log); // (one that was just told to stop may still be saying so there)

	int input[2];
	if (pipe2(input, O_CLOEXEC) != 0) {
		return;
	}
	pid_t pid = fork();
	if (pid < 0) {
		close(input[0]);
		close(input[1]);
		return;
	}
	if (pid == 0) {
		setsid();
		qoo_child_signals();
		int out = open(log, O_WRONLY | O_CREAT | O_TRUNC | O_APPEND, 0600);
		if (out < 0 || dup2(input[0], STDIN_FILENO) < 0 ||
				dup2(out, STDOUT_FILENO) < 0 || dup2(out, STDERR_FILENO) < 0) {
			_exit(127);
		}
		execvp(program, argv);
		dprintf(STDERR_FILENO, "%s could not be started\n", program);
		_exit(127);
	}
	close(input[0]);
	install->pid = pid;
	install->in = input[1];
	install->chosen = install->allowed = install->failed = false;
	install->loan = 0;
	qoo_log_watch(server);
}

/* The last thing an install's adapter said, for the page. */
static void install_last_line(struct qoo_server *server, struct qoo_install *install,
		char *line, size_t size) {
	char path[512], buffer[2048];
	line[0] = '\0';
	install_log_path(server, install, path, sizeof(path));
	FILE *file = fopen(path, "r");
	if (!file) {
		return;
	}
	fseek(file, 0, SEEK_END);
	long length = ftell(file);
	fseek(file, length > (long)sizeof(buffer) - 1 ? length - (long)sizeof(buffer) + 1 : 0,
		SEEK_SET);
	size_t n = fread(buffer, 1, sizeof(buffer) - 1, file);
	fclose(file);
	buffer[n] = '\0';
	while (n > 0 && (buffer[n - 1] == '\n' || buffer[n - 1] == '\r' ||
			buffer[n - 1] == ' ')) {
		buffer[--n] = '\0';
	}
	char *start = strrchr(buffer, '\n');
	start = start ? start + 1 : buffer;
	size_t out = 0;
	for (; *start && out + 1 < size; start++) {
		if ((unsigned char)*start >= 0x20) {
			line[out++] = *start;
		}
	}
	line[out] = '\0';
}

/*
 * Started with no task, the adapter lists the tasks it could be lent to
 * ("  2  project/task") and waits for a number. Those lines, so that the
 * page can offer them. Returns how many.
 */
#define AGENT_TASKS 24
static int install_tasks(struct qoo_server *server, struct qoo_install *install,
		char names[][96], int *numbers) {
	char path[512], buffer[4096];
	install_log_path(server, install, path, sizeof(path));
	FILE *file = fopen(path, "r");
	if (!file) {
		return 0;
	}
	int count = 0;
	bool listing = false;
	while (fgets(buffer, sizeof(buffer), file) && count < AGENT_TASKS) {
		if (!strncmp(buffer, "Choose a task", 13)) {
			listing = true;
			continue;
		}
		char *p = buffer;
		while (*p == ' ') {
			p++;
		}
		char *digits = p;
		while (*p >= '0' && *p <= '9') {
			p++;
		}
		if (!listing || p == digits || *p != ' ') {
			continue;
		}
		while (*p == ' ') {
			p++;
		}
		size_t len = strcspn(p, " \t\r\n");
		if (len == 0 || len >= sizeof(names[0]) || p[len] == ' ') {
			continue; // (a task is one word; this is some other line)
		}
		memcpy(names[count], p, len);
		names[count][len] = '\0';
		numbers[count] = atoi(digits);
		count++;
	}
	fclose(file);
	return count;
}

/* Has it listed its tasks, and is it waiting to be told which? */
static bool install_waits(struct qoo_server *server, struct qoo_install *install) {
	char last[200];
	if (install->chosen || !install_running(server, install)) {
		return false;
	}
	install_last_line(server, install, last, sizeof(last));
	return !strncmp(last, "Task number", 11);
}

/* What was chosen on the page of an install that nothing was lent to after all:
 * its adapter is not left waiting. (That of another install may be somebody
 * else's, who is at lending too.) */
void sheet_lend_leave(struct qoo_server *server, struct qoo_sheet *sheet) {
	struct qoo_install *install = install_by_id(server, sheet->install);
	if (install && install->pid > 0 && !install->chosen) {
		install_stop(server, install, true);
	}
}

/* Somebody else is at lending by way of this install just now: its adapter was
 * told what they chose, and is theirs. */
static struct qoo_cursor *lend_taken(struct qoo_server *server,
		struct qoo_install *install, const struct qoo_sheet *sheet) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_sheet *its = cursor->launcher ? cursor->launcher->sheet : NULL;
		if (its && its != sheet && its->install == install->id) {
			return cursor;
		}
	}
	return NULL;
}

/* Whose adapter is this program, or what it has started? (It can be a script around the
 * real one. Each leads a session of its own: see install_start.) */
static struct qoo_install *install_of(struct qoo_server *server, pid_t pid) {
	pid_t leader = pid > 0 ? getsid(pid) : -1;
	for (int i = 0; pid > 0 && i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		if (install->pid > 0 && (install->pid == pid || install->pid == leader)) {
			return install;
		}
	}
	return NULL;
}

/* A question whether to lend a cursor has come from this program. Is it the one
 * that was just told to, on the page that says all that the question would? Then
 * those are the terms. (If the desktop it was to have has gone since, that is less
 * than -1, and somebody is asked.) */
bool qoo_lend_terms(struct qoo_server *server, pid_t pid, struct qoo_terms *terms) {
	struct qoo_install *install = install_of(server, pid);
	if (!install || !install->allowed || qoo_now_msec() - install->allowed_at >= LEND_MS) {
		return false;
	}
	*terms = install->terms;
	return true;
}

/* Its question has been put, or answered with that: should it ask again, somebody is asked.
 * (Not before: while another question is open it is told to come back.) */
void qoo_lend_asked(struct qoo_server *server, pid_t pid) {
	struct qoo_install *install = install_of(server, pid);
	if (install) {
		install->allowed = false;
	}
}

/* Keep the grant number even if the adapter has already exited by the time
 * its connection closes. A new loan at this install has its own number. */
void qoo_loan_came(struct qoo_server *server, struct qoo_grant *grant) {
	struct qoo_install *install = install_of(server, grant->pid);
	if (install) {
		install->loan = grant->id;
	}
}

void qoo_loan_failed(struct qoo_server *server, uint32_t loan) {
	for (int i = 0; i < server->ninstalls; i++) {
		if (server->installs[i].loan == loan) {
			server->installs[i].failed = true;
		}
	}
}

/* What is being lent and has not come yet, or will not: for the list of who is here. */
int qoo_loans_begun(struct qoo_server *server, struct qoo_loan *loans, int most) {
	installs_load(server);
	int n = 0;
	for (int i = 0; i < server->ninstalls && n < most; i++) {
		struct qoo_install *install = &server->installs[i];
		bool running = install_running(server, install);
		if (!install->chosen || qoo_grant_by_id(server, install->loan) ||
				(!running && install->loan && !install->failed)) {
			continue; // (once it is here it is listed as everybody is)
		}
		char last[200] = "";
		if (!install->loan) {
			install_last_line(server, install, last, sizeof(last));
			if (!running && !last[0]) {
				continue;
			}
		}
		struct qoo_loan *loan = &loans[n++];
		memset(loan, 0, sizeof(*loan));
		loan->install = install->id;
		loan->pid = running ? install->pid : 0;
		snprintf(loan->what, sizeof(loan->what), "%s  ·  %s", install->task, install->name);
		qoo_text_copy(loan->says, sizeof(loan->says),
			install->failed ? "Couldn’t connect to the task. Try again." :
			install->loan ? "ending" :
			last[0] ? last : "asking the server");
	}
	return n;
}

/* (That one, as it was listed: by now somebody can be lending there anew.) */
void qoo_loan_drop(struct qoo_server *server, uint32_t id, pid_t pid) {
	struct qoo_install *install = install_by_id(server, id);
	if (install && install->chosen && (install_running(server, install) ? install->pid : 0) == pid) {
		install_stop(server, install, false);
		install->chosen = false;
	}
}

static void remember_screen(struct qoo_sheet *sheet) {
	struct qoo_output *out = sheet_screen_of(sheet->launcher->cursor->server, sheet->terms.screen);
	sheet->lend_screen = out ? out->serial : 0;
}

static const char *container_missing(void) {
	return !qoo_program_exists("docker") ? "Docker is unavailable" :
		!qoo_program_exists("qoo-apart") ? "qoo-apart is unavailable" : NULL;
}

/* A desktop that went away stays unchosen until they choose again. Never
 * turn it back into the current one, or a missing screen into Any. */
static const char *lend_problem(struct qoo_sheet *sheet) {
	struct qoo_terms *t = &sheet->terms;
	struct qoo_output *out = sheet_screen_of(sheet->launcher->cursor->server, t->screen);
	if (t->screen[0] && (!out || out->going || out->serial != sheet->lend_screen)) {
		return "That screen is gone. Choose a screen or desktop again.";
	}
	if (t->desktop != -1 && (!out || t->desktop < 0 || t->desktop >= out->ndesktops ||
			out->desktop_owner[t->desktop])) {
		return "That desktop is gone. Choose a desktop again.";
	}
	if (!t->view && t->apart == QOO_APART_BOX) {
		return container_missing() ? "Docker or qoo-apart is unavailable. Choose how programs run." : NULL;
	}
	return NULL;
}

/* Only new programs start this way. An app the agent can already use
 * can open its own files, including when new programs run in a container. */
static bool lend_summary(struct qoo_sheet *sheet, bool picked, char *text, size_t size) {
	const char *problem = lend_problem(sheet);
	if (problem || !picked) {
		snprintf(text, size, "%s", problem ? problem : sheet->task_gone ?
			"That task is gone. Choose another task above." : sheet->task[0] ?
			"The selected task is not listed. Check the connection above." :
			"Choose a task above. Every terminal in that task will share the loan.");
		return false;
	}
	struct qoo_terms *t = &sheet->terms;
	char where[160];
	if (t->desktop >= 0) {
		struct qoo_output *out = sheet_screen_of(sheet->launcher->cursor->server, t->screen);
		char name[80];
		qoo_desktop_words(out, t->desktop, NULL, name, sizeof(name), !out->home);
		snprintf(where, sizeof(where), out->home ? "on %s only" : "on %s on %s only", name, t->screen);
	} else {
		snprintf(where, sizeof(where), "on all desktops on %s",
			t->screen[0] ? t->screen : "all screens");
	}
	char may[128];
	qoo_level_words(t->level, "windows", "them", may, sizeof(may));
	if (!t->view && qoo_has(t->level, QOO_OPEN)) {
		size_t n = strlen(may);
		snprintf(may + n, sizeof(may) - n, ", and open its own apps");
	}
	const char *apps = t->view ? "" : t->apart == QOO_APART_BOX ?
		" Programs it starts through qoo run in a container with the loan’s folder,"
		" without your home folder or external network access. Existing apps keep their access." :
		" Programs it starts through qoo run as you, with your file and network access.";
	snprintf(text, size, "Every terminal in %s can %s %s. Window and desktop rules apply.%s",
		sheet->task, may, where, apps);
	return true;
}

/* What this one is lent with. */
static void add_lend_options(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_terms *terms = &sheet->terms;
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, "lend-may", "It may", ACT_LEND_MAY, none);
	row->levels = LEVELS;
	sheet_offer(row, terms->level, false);
	const char *why = qoo_agent_never(terms->level, QOO_CAN_OPEN);
	if (why) {
		row->not = 1u << QOO_CAN_OPEN;
		snprintf(row->never, sizeof(row->never), "%s", why);
	}
	snprintf(row->value, sizeof(row->value), "%s", why ? why : terms->view ? "look only" :
		"what it opens is its own");
	bool acts = !terms->view;

	/* (The one it was chosen for; or that it would be, where whoever lends is.) */
	struct qoo_terms one = *terms;
	if (one.desktop < 0) {
		terms_here(sheet, &one, by);
	}
	struct qoo_output *output = qoo_place_by_name(server, one.screen);
	char called[48] = "This one", here[16];
	if (output && !output->home && one.desktop >= 0 && one.desktop < output->ndesktops) {
		qoo_desktop_words(output, one.desktop, NULL, called, sizeof(called), true);
	}
	qoo_text_copy(here, sizeof(here), called);
	const char *const where[] = {"All of them", here, NULL};
	row = sheet_add_choice(sheet, "lend-desktop", "Desktops", ACT_LEND_DESKTOP, where);
	row->pick = terms->desktop < -1 || (terms->desktop >= 0 &&
		(!output || output->serial != sheet->lend_screen)) ? -1 : terms->desktop >= 0;
	snprintf(row->value, sizeof(row->value), "%s", row->pick < 0 ? "choose again" :
		row->pick ? "it stays on that one, whatever you look at" : "it goes where its work is");

	if ((wl_list_length(&server->outputs) > 1 || terms->screen[0]) && terms->desktop == -1) {
		const char *names[CHOICES + 1] = {"Any"};
		int n = 1, pick = terms->screen[0] ? -1 : 0;
		memset(sheet->screen_choices, 0, sizeof(sheet->screen_choices));
		wl_list_for_each_reverse(output, &server->outputs, link) {
			if (n < CHOICES && !output->going && !wlr_box_empty(&output->box) &&
					strlen(output->wlr_output->name) < sizeof(terms->screen)) {
				sheet->screen_choices[n] = output->serial;
				pick = sheet->lend_screen == output->serial ? n : pick;
				names[n++] = output->wlr_output->name;
			}
		}
		row = sheet_add_choice(sheet, "lend-screen", "Screens", ACT_LEND_SCREEN, names);
		row->pick = pick;
	}
	if (acts) {
		static const char *const run[] = {"As you", "In a container", NULL};
		const char *missing = container_missing();
		row = sheet_add_choice(sheet, "lend-apart", "Its programs run", ACT_LEND_APART, run);
		row->pick = terms->apart == QOO_APART_BOX;
		row->not = missing ? 2 : 0;
		snprintf(row->value, sizeof(row->value), "%s", missing ? missing :
			row->pick ? "the loan’s folder, no external network" : "your file and network access");
		if (missing) {
			snprintf(row->never, sizeof(row->never), "%s", missing);
		}
	}
	sheet_add_field(sheet, "lend-name", "Name in Controlplaine", terms->name, "Qoo", ACT_LEND_NAME);
}

/* Lending, a step at a time: where to, then which task and with what. */
void sheet_build_lend(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	installs_load(server);
	installs_poll(server);
	if (!sheet->drafted) {
		sheet->drafted = true;
		terms_usual(server, &sheet->terms);
		if (usually_here(server) || sheet->output[0]) {
			terms_here(sheet, &sheet->terms, by);
		}
		remember_screen(sheet);
		sheet->task_gone = false;
	}
	char program[600], line[480], id[48];
	bool found = agent_program(server, program, sizeof(program));
	struct sheet_row *row;
	struct qoo_install *to = install_by_id(server, sheet->install);

	if (to) {
		row = sheet_add_item(sheet, "back", "‹  Another install", ACT_LEND_BACK);
		snprintf(line, sizeof(line), "Which task at %s", to->name);
		sheet_add_header(sheet, line);
		char tasks[AGENT_TASKS][96], last[200];
		int numbers[AGENT_TASKS], ntasks = 0;
		bool running = install_running(server, to), picked = false;
		install_last_line(server, to, last, sizeof(last));
		if (install_waits(server, to)) {
			ntasks = install_tasks(server, to, tasks, numbers);
		}
		for (int t = 0; t < ntasks; t++) {
			snprintf(id, sizeof(id), "task-%d", t + 1);
			row = sheet_add_item(sheet, id, tasks[t], ACT_LEND_TASK);
			row->a = to->id;
			row->b = numbers[t];
			bool this = !strcmp(tasks[t], sheet->task);
			row->mark = this ? 2 : 1;
			picked = picked || this;
			snprintf(row->value, sizeof(row->value), "%s",
				!strcmp(tasks[t], to->task) ? "last time" : "");
		}
		if (ntasks == 0) {
			if (running) {
				snprintf(line, sizeof(line), "Loading tasks…");
			} else {
				snprintf(line, sizeof(line), "%s didn't answer. Try again.%s", to->name,
					unreached(to->url));
			}
			sheet_add_row(sheet, ROW_TEXT, "lend-note", line);
			if (last[0] && strcmp(last, "The server did not answer.")) {
				sheet_add_text(sheet, last);
			}
			if (!running) {
				row = sheet_add_item(sheet, "lend-again", "Try again", ACT_INSTALL_LEND);
				row->a = to->id;
				row->button = true;
				row->disabled = !found;
			}
		} else if (!picked && sheet->task[0]) {
			sheet->task_gone = true;
			sheet->task[0] = '\0';
		}
		sheet_add_header(sheet, "Permissions");
		add_lend_options(sheet, server, by);
		bool saved = terms_are_usual(server, &sheet->terms);
		row = sheet_add_item(sheet, "lend-keep", saved ? "Saved as the usual permissions" :
			"Save as the usual permissions", ACT_LEND_KEEP);
		row->disabled = saved || lend_problem(sheet);
		snprintf(row->value, sizeof(row->value), "%s", saved ? "" :
			"now it is only for this loan");
		char summary[640];
		bool ready = lend_summary(sheet, picked, summary, sizeof(summary));
		sheet_add_row(sheet, ROW_TEXT, "lend-summary", summary);
		if (picked) {
			snprintf(line, sizeof(line), "Lend to %s", sheet->task);
		} else {
			snprintf(line, sizeof(line), "Choose a task above");
		}
		row = sheet_add_item(sheet, "lend-go", line, ACT_LEND_GO);
		row->a = to->id;
		row->button = true;
		row->disabled = !ready;
		return;
	}

	sheet_add_item(sheet, "back", "‹  All qooers", ACT_LEND_BACK);
	sheet_add_text(sheet, "An agent gets a pointer of its own. It works beside you and never "
		"takes yours, and you can pause it or end the loan at any time, from the bar. "
		"Where does it run?");
	enum answers here = who_answers(agent_local(server), false);
	const char *adapter = strrchr(agent_command(server), '/');
	adapter = adapter ? adapter + 1 : agent_command(server);
	if (!found) {
		/* First, because nothing below can be done before. The page looks for it each
		 * time that it is built, and that is every moment while it is open. */
		struct utsname machine;
		const char *kind = uname(&machine) ? "" : machine.machine;
		sheet_add_header(sheet, "Needed first");
		if (strchr(agent_command(server), '/')) {
			snprintf(line, sizeof(line), "Lending goes through %.200s, and there is no such "
				"program. Put it there, and this page goes on by itself.",
				agent_command(server));
		} else {
			snprintf(line, sizeof(line), "Lending goes through %.80s, a small program that "
				"belongs to Controlplaine. It is not on this machine yet. Ask whoever looks "
				"after your Controlplaine for the one for Linux on %.20s, and put it into "
				"~/.local/bin. This page then goes on by itself.", adapter,
				!strcmp(kind, "x86_64") ? "amd64" : !strcmp(kind, "aarch64") ? "arm64" : kind);
		}
		sheet_add_row(sheet, ROW_TEXT, "needed", line);
	}
	sheet_add_header(sheet, "Controlplaine installs");
	if (!server->ninstalls) {
		snprintf(line, sizeof(line), "What answers at %.120s belongs to another user of this "
			"machine. Add it by its address if it is the one where your agents work.",
			agent_local(server));
		sheet_add_row(sheet, ROW_TEXT, "none", here == ANSWERS_OURS ? "There are none in the list." :
			here == ANSWERS_OTHER ? line :
			"There is no Controlplaine on this machine. Add the one where your agents work: "
			"copy its address from your browser and paste it below.");
	}
	for (int i = 0; i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		bool lent = install_running(server, install) && install->chosen;
		snprintf(id, sizeof(id), "install-%d", i + 1);
		row = sheet_add_field(sheet, id, install->name, install->url, "https://…",
			ACT_INSTALL_URL);
		row->a = install->id;
		snprintf(row->tail, sizeof(row->tail), "Remove");
		row->tail_action = ACT_INSTALL_REMOVE;
		snprintf(id, sizeof(id), "lend-%d", i + 1);
		struct qoo_cursor *other = lent ? NULL : lend_taken(server, install, sheet);
		if (lent) {
			snprintf(line, sizeof(line), "Lent to %s", install->task);
		} else if (other) {
			snprintf(line, sizeof(line), "%s is lending to a task at %s just now",
				other->name, install->name);
		} else {
			snprintf(line, sizeof(line), "Lend to a task at %s…", install->name);
		}
		row = sheet_add_item(sheet, id, line, lent ? ACT_NONE : ACT_INSTALL_LEND);
		row->a = install->id;
		row->button = !lent && !other;
		row->disabled = !found || lent || other;
		if (!found && !lent && !other) {
			snprintf(row->value, sizeof(row->value), "needs %.60s", adapter);
		}
		sheet_add_sep(sheet);
	}
	if (server->ninstalls < QOO_MAX_INSTALLS) {
		row = sheet_add_field(sheet, "new-name", "Add an install", server->install_draft_name,
			"its own name, if you leave this empty", ACT_INSTALL_DRAFT);
		row->b = 0;
		row = sheet_add_field(sheet, "new-server", "at the address", server->install_draft_url,
			"cp.example.com", ACT_INSTALL_DRAFT);
		row->b = 1;
		row = sheet_add_item(sheet, "add-install", server->install_pending.active ?
			"Asking it who it is…" : "Add", ACT_INSTALL_ADD);
		row->button = true;
		row->disabled = !server->install_draft_url[0] || server->install_pending.active;
		/* The ones the Controlplaine here is connected to, if asked for. */
		if (here != ANSWERS_OURS && server->install_find != 2) {
			; // (there is none to ask)
		} else if (server->install_find == 0) {
			row = sheet_add_item(sheet, "find", "Find the installs this machine's "
				"Controlplaine knows", ACT_INSTALL_FIND);
			snprintf(row->value, sizeof(row->value), "asks it");
		} else if (server->install_find == 1) {
			row = sheet_add_item(sheet, "find", "Asking this machine's Controlplaine…",
				ACT_NONE);
			row->disabled = true;
		} else {
			row = sheet_add_item(sheet, "find", "Look again", ACT_INSTALL_FIND);
			snprintf(row->value, sizeof(row->value), "asks this machine's Controlplaine");
			int offered = 0;
			for (int f = 0; f < server->ninstall_found; f++) {
				bool have = false;
				for (int i = 0; i < server->ninstalls; i++) {
					have = have || !strcmp(server->installs[i].url,
						server->install_found[f].url);
				}
				if (have) {
					continue;
				}
				snprintf(id, sizeof(id), "suggest-%d", f + 1);
				snprintf(line, sizeof(line), "Add %s", server->install_found[f].name);
				row = sheet_add_item(sheet, id, line, ACT_INSTALL_SUGGEST);
				row->b = f;
				row->disabled = server->install_pending.active;
				snprintf(row->value, sizeof(row->value), "%.250s",
					server->install_found[f].url);
				offered++;
			}
			if (!offered) {
				sheet_add_text(sheet, "This machine's Controlplaine knows no others.");
			}
		}
	}
	if (server->install_note[0]) {
		sheet_add_row(sheet, ROW_TEXT, "note", server->install_note);
	}
}

/* What an adapter is told when it is started has changed: another one is, and
 * lists the tasks again. The one that was chosen still is, if it is there. */
static void lend_afresh(struct qoo_server *server, struct qoo_sheet *sheet) {
	struct qoo_install *install = install_by_id(server, sheet->install);
	if (install && !install->chosen && install_running(server, install)) {
		install_stop(server, install, true);
		install_start(server, install, &sheet->terms);
	}
}

/* False if the action has closed the sheet. */
bool sheet_run_lend(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row) {
	struct qoo_cursor *cursor = sheet->launcher->cursor;
	struct qoo_server *server = cursor->server;
	struct qoo_terms *terms = &sheet->terms;
	struct qoo_install *install = (action >= ACT_INSTALL_URL &&
		action < ACT_INSTALL_DRAFT) || action == ACT_LEND_GO ?
		install_by_id(server, row->a) : NULL;
	char text[300];
	const char *why;
	switch (action) {
	case ACT_LEND:
		sheet->lend = true;
		sheet->install = 0;
		sheet->scroll = 0;
		sheet->selected = -1;
		break;
	case ACT_LEND_BACK:
		sheet_lend_leave(server, sheet);
		if (!sheet->install) {
			qoo_qooers_open(cursor, NULL, 0);
			return false;
		}
		sheet->install = 0;
		sheet->task_gone = false;
		sheet->task[0] = '\0';
		sheet->scroll = 0;
		sheet->selected = -1;
		break;
	case ACT_LEND_TASK:
		sheet->task_gone = false;
		snprintf(sheet->task, sizeof(sheet->task), "%.95s", row->label);
		break;
	/* (All of this is for this loan. The adapter is told some of it when it is
	 * started.) */
	case ACT_LEND_MAY: {
		bool view = terms->view;
		if (row->cell >= 0 && row->cell < row->ncans) {
			terms_switch(terms, row->cans[row->cell]);
		}
		if (view != terms->view) {
			lend_afresh(server, sheet);
		}
		break;
	}
	case ACT_LEND_DESKTOP: {
		struct qoo_terms was = *terms, usual;
		if (row->cell == 1) {
			terms_here(sheet, terms, cursor);
		} else {
			terms_usual(server, &usual);
			terms->desktop = -1;
			snprintf(terms->screen, sizeof(terms->screen), "%s", usual.screen);
		}
		remember_screen(sheet);
		if (strcmp(adapter_screen(&was), adapter_screen(terms))) {
			lend_afresh(server, sheet);
		}
		break;
	}
	case ACT_LEND_SCREEN: {
		/* A label in a cell may be shortened. Keep the actual screen. */
		const char *name = "";
		if (row->cell > 0) {
			struct qoo_output *out;
			wl_list_for_each(out, &server->outputs, link) {
				if (out->serial == sheet->screen_choices[row->cell] &&
						!out->going && !wlr_box_empty(&out->box)) {
					name = out->wlr_output->name;
					break;
				}
			}
			if (!name[0]) {
				break;
			}
		}
		snprintf(terms->screen, sizeof(terms->screen), "%s", name);
		remember_screen(sheet);
		lend_afresh(server, sheet);
		break;
	}
	case ACT_LEND_APART:
		terms->apart = row->cell == 1 ? QOO_APART_BOX : QOO_APART_DOOR;
		break;
	case ACT_LEND_NAME: {
		char name[sizeof(terms->name)];
		qoo_text_copy(name, sizeof(name), row->value);
		if (strcmp(terms->name, name)) {
			snprintf(terms->name, sizeof(terms->name), "%s", name);
			lend_afresh(server, sheet);
		}
		break;
	}
	case ACT_LEND_KEEP:
		if (!lend_problem(sheet)) {
			terms_keep(server, terms);
		}
		break;
	case ACT_INSTALL_URL:
		if (install && !typed_url(text, sizeof(text), row->value, &why)) {
			snprintf(server->install_note, sizeof(server->install_note), "Not changed: %s.", why);
		} else if (install && !install_running(server, install) &&
				strcmp(text, install->url)) {
			snprintf(install->url, sizeof(install->url), "%.255s", text);
			install->task[0] = '\0'; // (another server: another set of tasks,
			install->cpi[0] = '\0';  //  and not asked who it is)
			installs_save(server);
		}
		break;
	case ACT_INSTALL_REMOVE:
		if (install) {
			char log[512];
			install_stop(server, install, false);
			install_log_path(server, install, log, sizeof(log));
			unlink(log);
			int at = (int)(install - server->installs);
			memmove(install, install + 1,
				(server->ninstalls - at - 1) * sizeof(*install));
			server->ninstalls--;
			installs_save(server);
		}
		break;
	case ACT_INSTALL_LEND:
		if (install && !lend_taken(server, install, sheet)) {
			if (sheet->install != install->id) {
				sheet_lend_leave(server, sheet);
				/* (What it was last lent to is offered, and not more than that.) */
				sheet->task_gone = false;
				snprintf(sheet->task, sizeof(sheet->task), "%s", install->task);
				sheet->scroll = 0;
				sheet->selected = -1;
			}
			sheet->install = install->id;
			install_start(server, install, terms);
		}
		break;
	case ACT_LEND_GO: {
		/* Revalidate at the actual press. If what they saw has changed,
		 * rebuild and let them read it before they press again. */
		char summary[640];
		if (!install || install->id != sheet->install || !sheet->task[0] ||
				!lend_summary(sheet, true, summary, sizeof(summary)) ||
				sheet->nrows < 2 ||
				strcmp(sheet->rows[sheet->nrows - 2].id, "lend-summary") ||
				strcmp(sheet->rows[sheet->nrows - 2].label, summary)) {
			break;
		}
		/* Its number in the list the adapter printed, to that same adapter,
		 * which knows exactly which task that was: the one on the button. */
		char tasks[AGENT_TASKS][96];
		int numbers[AGENT_TASKS];
		int n = install && install_waits(server, install) ?
			install_tasks(server, install, tasks, numbers) : 0;
		for (int t = 0; t < n; t++) {
			if (!strcmp(tasks[t], sheet->task)) {
				snprintf(text, sizeof(text), "%d\n", numbers[t]);
				install_say(install, text);
				install->chosen = install->allowed = true;
				install->allowed_at = qoo_now_msec();
				install->terms = *terms;
				snprintf(install->task, sizeof(install->task), "%.95s", tasks[t]);
				installs_save(server);
				qoo_qooers_open(cursor, NULL, 0); // (it is seen to come there)
				return false;
			}
		}
		break;
	}
	case ACT_INSTALL_DRAFT:
		if (row->b) {
			snprintf(server->install_draft_url, sizeof(server->install_draft_url),
				"%.255s", row->value);
		} else {
			qoo_text_copy(server->install_draft_name, sizeof(server->install_draft_name),
				row->value);
		}
		break;
	case ACT_INSTALL_ADD:
		install_add_begin(server, server->install_draft_name,
			server->install_draft_url, NULL);
		if (server->install_pending.active) {
			server->install_draft_name[0] = '\0';
			server->install_draft_url[0] = '\0';
		}
		break;
	case ACT_INSTALL_FIND: {
		char file[512], ask[300];
		install_file(server, "peers", file, sizeof(file));
		snprintf(ask, sizeof(ask), "%.255s/api/federation/peers", agent_local(server));
		server->install_note[0] = '\0';
		server->install_find_pid = fetch_start(ask, file);
		server->install_find = 1;
		break;
	}
	case ACT_INSTALL_SUGGEST:
		if (row->b >= 0 && row->b < server->ninstall_found) {
			install_add_begin(server, server->install_found[row->b].name,
				server->install_found[row->b].url, server->install_found[row->b].cpi);
		}
		break;
	}
	return true;
}
