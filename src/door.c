/*
 * What a lent cursor starts is kept apart from what is the person's.
 *
 * A share limits what its program can do through qoo. The programs it starts
 * are programs like any other, though: left to themselves they run as the
 * person whose desktop it is, can take pictures of every screen, and find the
 * control socket. So each share that starts something gets a door: a Wayland
 * socket of its own, where a client finds what an app needs to show a window
 * and nothing with which to look at, or act on, anything else. It is also how
 * their windows are known to be that agent's.
 *
 * That door is all there is to it unless somebody chooses more: the programs
 * run as the person, with their files and the network. It stops accidents. It
 * is no wall: such a program can find its way to the other sockets.
 *
 * QOO_APART_BOX is one. The programs are run in a container that holds the
 * door, a folder of their own, and no network. It is made by qoo-apart, a
 * script beside qoo.
 *
 * When the share ends nobody else comes in. The windows that are open stay
 * for the people at the desk, still behind that door; when the last of them
 * has closed, everything the share started is ended.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "qoo.h"
#include "shell.h"

/* Between one window and the next an app may have none for a moment. */
#define OVER_MS 5000

struct qoo_door {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t grant, cursor;
	char label[64], folder[96];
	enum qoo_apart apart;
	char *path; // of the socket; NULL: nobody comes in any more
	int fd;
	struct wl_event_source *source, *timer;
	bool ending;
};

/* ---- who is behind it ----------------------------------------------------- */

/* What an app needs. All that is not named here it does not find: pictures of
 * the screens, pointers and keyboards of its own making, the list of windows,
 * bars and covers over everything, where the screens are and their settings,
 * keeping the screen from locking, and whatever is added to qoo later. (A
 * middle press offers the selection for that paste. A token from
 * xdg_activation is good for the cursor it was given to, and what it brings
 * forward is a window of the asker's own.) */
bool qoo_door_lets(const struct wl_global *global) {
	static const char *const needed[] = {"wl_compositor", "wl_subcompositor",
		"wl_shm", "wl_output", "wl_data_device_manager", "xdg_wm_base",
		"xdg_activation_v1", "zxdg_decoration_manager_v1",
		"org_kde_kwin_server_decoration_manager",
		"wp_viewporter", "wp_fractional_scale_manager_v1",
		"wp_single_pixel_buffer_manager_v1", "wp_cursor_shape_manager_v1",
		"zwp_primary_selection_device_manager_v1", NULL};
	const char *what = wl_global_get_interface(global)->name;
	for (int i = 0; needed[i]; i++) {
		if (!strcmp(what, needed[i])) {
			return true;
		}
	}
	return false;
}

/* The cursor whose program this is: NULL once it is lent no more. */
struct qoo_cursor *qoo_door_cursor(struct qoo_door *door) {
	return door->path ? qoo_cursor_by_id(door->server, door->cursor) : NULL;
}

bool qoo_door_boxed(struct qoo_door *door) {
	return door->apart == QOO_APART_BOX;
}

uint32_t qoo_door_grant(struct qoo_door *door) {
	return door->grant;
}

const char *qoo_door_label(struct qoo_door *door) {
	return door->label;
}

static int door_open(int fd, uint32_t mask, void *data) {
	struct qoo_door *door = data;
	struct qoo_server *server = door->server;
	int client = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
	if (client < 0) {
		return 0;
	}
	server->door_coming = door; // (cseat.c writes down where it came in)
	if (!wl_client_create(server->display, client)) {
		close(client);
	}
	server->door_coming = NULL;
	return 0;
}

/* ---- the end of it --------------------------------------------------------- */

static void door_shut(struct qoo_door *door) {
	if (door->source) {
		wl_event_source_remove(door->source);
		door->source = NULL;
	}
	if (door->fd >= 0) {
		close(door->fd);
		door->fd = -1;
	}
	if (door->path) {
		unlink(door->path);
		free(door->path);
		door->path = NULL;
	}
}

static void box_name(struct qoo_door *door, char *name, size_t size) {
	snprintf(name, size, "qoo-agent-%08x-%u", qoo_epoch(door->server), door->grant);
}

static void box_end(struct qoo_door *door) {
	char name[48];
	box_name(door, name, sizeof(name));
	pid_t pid = door->apart == QOO_APART_BOX ? fork() : -1;
	if (pid == 0) {
		setsid();
		qoo_child_signals();
		execlp("qoo-apart", "qoo-apart", "end", name, (char *)NULL);
		_exit(127);
	}
}

static void door_free(struct qoo_door *door) {
	struct qoo_server *server = door->server;
	door->ending = true;
	door_shut(door);
	for (;;) {
		struct qoo_cseat *cs, *found = NULL;
		wl_list_for_each(cs, &server->cseats, link) {
			if (cs->door == door) {
				found = cs;
				break;
			}
		}
		if (!found) {
			break;
		}
		wl_client_destroy(found->client);
	}
	box_end(door);
	wl_event_source_remove(door->timer);
	wl_list_remove(&door->link);
	free(door);
}

static int door_look(void *data) {
	struct qoo_door *door = data;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &door->server->toplevels, link) {
		if (toplevel->cseat->door == door) {
			return 0; // (looked at again when that one closes)
		}
	}
	door_free(door);
	return 0;
}

/* A window of a program from behind it has closed, or the program has gone. */
void qoo_door_left(struct qoo_door *door) {
	if (!door->path && !door->ending) {
		wl_event_source_timer_update(door->timer, OVER_MS);
	}
}

static struct qoo_door *door_of(struct qoo_server *server, uint32_t grant) {
	struct qoo_door *door;
	wl_list_for_each(door, &server->doors, link) {
		if (door->grant == grant && door->path) {
			return door;
		}
	}
	return NULL;
}

/* The share has ended. */
void qoo_door_over(struct qoo_server *server, uint32_t grant) {
	struct qoo_door *door = door_of(server, grant);
	if (door) {
		door_shut(door);
		wl_event_source_timer_update(door->timer, 1);
	}
}

/* qoo is closing. */
void qoo_door_finish(struct qoo_server *server) {
	struct qoo_door *door, *tmp;
	wl_list_for_each_safe(door, tmp, &server->doors, link) {
		door->ending = true;
		door_shut(door);
		box_end(door);
	}
}

/* ---- starting something ---------------------------------------------------- */

const char *qoo_apart_name(enum qoo_apart apart) {
	return apart == QOO_APART_BOX ? "apart" : apart == QOO_APART_DOOR ? "door" : "open";
}

/* How the next share's programs are kept, as chosen in Settings or, where
 * nothing has been, by whatever starts qoo. */
enum qoo_apart qoo_apart_chosen(struct qoo_server *server) {
	const char *how = qoo_setting_get(server, "agent.apart");
	if (!how || !how[0]) {
		how = getenv("QOO_AGENT_APART");
	}
	return how && !strcmp(how, "off") ? QOO_APART_OPEN :
		how && !strcmp(how, "on") ? QOO_APART_BOX : QOO_APART_DOOR;
}

/* Why what a cursor starts cannot be kept as it should be: NULL if it can. It
 * is then not started at all, rather than started without. */
const char *qoo_apart_trouble(struct qoo_server *server, struct qoo_cursor *cursor) {
	struct qoo_grant *grant = qoo_lent(cursor); // (people open what anybody here does)
	if (!grant || grant->apart != QOO_APART_BOX) {
		return NULL;
	}
	return !qoo_program_exists("docker") || !qoo_program_exists("qoo-apart") ?
		"what a lent cursor starts is kept in a container, and there is no "
		"Docker here to make one with" : NULL;
}

/* A name that can be given to an agent's folder: one plain word. */
bool qoo_folder_name(const char *name) {
	size_t len = strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
		"0123456789._-");
	return len > 0 && !name[len] && len <= 40 && name[0] != '.' && strcmp(name, "loans");
}

/* Each loan has a folder of its own, called after whom it is to and when: what
 * an agent calls itself says nothing about who it is, and is not enough to be
 * given what another has left. (To go on with one: "share new folder=NAME".) */
void qoo_apart_folder(struct qoo_server *server, struct qoo_grant *grant) {
	char plain[25], when[20] = "";
	size_t n = 0;
	for (const char *p = grant->label; *p; p++) {
		bool fine = (*p >= 'a' && *p <= 'z') || (*p >= 'A' && *p <= 'Z') ||
			(*p >= '0' && *p <= '9');
		if (n + 1 < sizeof(plain) && (fine || (n && plain[n - 1] != '-'))) {
			plain[n++] = fine ? *p : '-';
		}
	}
	n -= n && plain[n - 1] == '-';
	plain[n] = '\0';
	time_t now = time(NULL);
	struct tm tm;
	if (localtime_r(&now, &tm)) {
		strftime(when, sizeof(when), "%Y%m%d-%H%M", &tm);
	}
	snprintf(grant->folder, sizeof(grant->folder), "loans/%s-%s-%08x-%u",
		n ? plain : "agent", when, qoo_epoch(server), grant->id);
}

static void folder_path(const char *folder, char *path, size_t size) {
	const char *data = getenv("XDG_DATA_HOME"), *home = getenv("HOME");
	bool own = data && data[0] == '/';
	snprintf(path, size, "%s%s/qoo/agents/%s", own ? data : home ? home : "/tmp",
		own ? "" : "/.local/share", folder);
}

/* (Where its folder is, is for the person to know, and not for the agent.) */
void qoo_apart_write(struct qoo_server *server, FILE *out, struct qoo_grant *grant) {
	fprintf(out, ",\"programs\":\"%s\"", grant->view ? "none" :
		qoo_apart_name(grant->apart));
	if (grant->apart == QOO_APART_BOX && !grant->view && !server->ipc_cursor) {
		char path[1024];
		folder_path(grant->folder, path, sizeof(path));
		fputs(",\"files\":", out);
		qoo_json_string(out, path);
	}
}

/* The door for what this cursor starts, made when it first starts something.
 * *open: it needs none. */
struct qoo_door *qoo_door_for(struct qoo_server *server, struct qoo_cursor *cursor,
		bool *open) {
	struct qoo_grant *grant = qoo_lent(cursor); // (people open what anybody here does)
	*open = !grant || grant->apart == QOO_APART_OPEN;
	if (*open) {
		return NULL;
	}
	struct qoo_door *door = door_of(server, grant->id);
	if (door) {
		return door;
	}
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	size_t stem = server->ipc_path ? strlen(server->ipc_path) : 0;
	stem -= stem > 5 && !strcmp(server->ipc_path + stem - 5, ".sock") ? 5 : 0;
	int len = snprintf(addr.sun_path, sizeof(addr.sun_path), "%.*s-agent-%08x-%u",
		(int)stem, stem ? server->ipc_path : "", qoo_epoch(server), grant->id);
	int fd = !stem || len < 0 || (size_t)len >= sizeof(addr.sun_path) ? -1 :
		socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	door = fd >= 0 ? calloc(1, sizeof(*door)) : NULL;
	if (!door) {
		if (fd >= 0) {
			close(fd);
		}
		return NULL;
	}
	door->server = server;
	door->grant = grant->id;
	door->cursor = grant->cursor;
	door->apart = grant->apart;
	door->fd = fd;
	snprintf(door->label, sizeof(door->label), "%s", grant->label);
	snprintf(door->folder, sizeof(door->folder), "%s", grant->folder);
	unlink(addr.sun_path);
	mode_t before = umask(0177); // (as for the control socket)
	bool bound = bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0;
	umask(before);
	door->path = bound ? strdup(addr.sun_path) : NULL;
	door->timer = wl_event_loop_add_timer(server->loop, door_look, door);
	door->source = !door->path || !door->timer || listen(fd, 16) < 0 ? NULL :
		wl_event_loop_add_fd(server->loop, fd, WL_EVENT_READABLE, door_open, door);
	if (!door->source) {
		door_shut(door);
		if (door->timer) {
			wl_event_source_remove(door->timer);
		}
		free(door);
		return NULL;
	}
	wl_list_insert(&server->doors, &door->link);
	return door;
}

/* In the new process: become the program, behind the door. */
void qoo_door_exec(struct qoo_door *door, const char *cmd) {
	struct qoo_server *server = door->server;
	if (door->apart == QOO_APART_DOOR) {
		/* (qoo-app goes by the session's name.) */
		const char *session = getenv("WAYLAND_DISPLAY");
		setenv("QOO_SESSION", session ? session : "", 1);
		setenv("WAYLAND_DISPLAY", door->path, 1);
		unsetenv("QOO_SOCKET");
		unsetenv("DISPLAY");
		execl("/bin/sh", "/bin/sh", "-c", cmd, (char *)NULL);
		_exit(127);
	}
	/* The terminal chosen in Settings, and the apps that run from the
	 * container of the person's, go by other names in there. */
	size_t terminal = strlen(server->terminal_cmd);
	char *inside = NULL;
	if (!strncmp(cmd, "qoo-app ", 8)) {
		cmd += 8;
	} else if (!strncmp(cmd, server->terminal_cmd, terminal) &&
			(cmd[terminal] == ' ' || !cmd[terminal]) &&
			asprintf(&inside, "foot%s", cmd + terminal) >= 0) {
		cmd = inside;
	}
	char name[48], files[1024];
	box_name(door, name, sizeof(name));
	folder_path(door->folder, files, sizeof(files));
	execlp("qoo-apart", "qoo-apart", "run", name, door->path, files, cmd, (char *)NULL);
	_exit(127);
}
