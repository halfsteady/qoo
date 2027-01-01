/*
 * Icons that are drawings (SVG). Any app can name a file as its icon, and such
 * a file is a small program: it can take minutes to draw, or all the memory
 * there is. So qoo does not draw it itself, where everybody would wait for it.
 * rsvg-convert does, off to one side and with little to spend, and leaves a
 * picture in ~/.cache/qoo/icons. That is once for each icon: from then on the
 * picture is read like any other. Without rsvg-convert there is no picture.
 */
#include <errno.h>
#include <fcntl.h>
#include <glib.h>
#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

#include "shell.h"

#define SVG_MOST (2 * 1024 * 1024)
#define SVG_SIDE "128"     // (as large as what is kept of others)
#define SVG_AT_ONCE 2
#define SVG_WAITING 400
#define SVG_PATIENCE 10000 // milliseconds

struct drawing {
	struct wl_list link;
	GPtrArray *names; // one conversion for every name of the same file
	char *from, *to, *part;
	pid_t pid; // 0: its turn has not come
	int fd;    // closed at the other end when it is done
	struct wl_event_source *done, *late;
};

static struct qoo_server *server_of;
static struct wl_list drawings;
static struct wl_event_source *shown;

static bool cache_path(const char *path, const struct stat *about, char *to, size_t size) {
	const char *cache = getenv("XDG_CACHE_HOME"), *home = getenv("HOME");
	uint64_t hash = 0xcbf29ce484222325u;
	char dir[512], what[64];
	if (cache && cache[0] == '/') {
		snprintf(dir, sizeof(dir), "%s", cache);
	} else if (home && home[0] == '/') {
		snprintf(dir, sizeof(dir), "%s/.cache", home);
	} else {
		return false;
	}
	/* (Another version of the same icon is another picture.) */
	snprintf(what, sizeof(what), "|%lld|%lld.%09ld", (long long)about->st_size,
		(long long)about->st_mtim.tv_sec, about->st_mtim.tv_nsec);
	for (const char *p = path; *p; p++) hash = (hash ^ (unsigned char)*p) * 0x100000001b3u;
	for (const char *p = what; *p; p++) hash = (hash ^ (unsigned char)*p) * 0x100000001b3u;
	static const char *const below[] = {"", "/qoo", "/icons"};
	for (size_t i = 0; i < sizeof(below) / sizeof(below[0]); i++) {
		if (strlen(dir) + strlen(below[i]) >= sizeof(dir)) {
			return false;
		}
		strcat(dir, below[i]);
		if (mkdir(dir, 0700) && errno != EEXIST) {
			return false;
		}
	}
	return snprintf(to, size, "%s/%016" PRIx64 ".png", dir, hash) < (int)size;
}

static void drawing_free(struct drawing *d) {
	if (d->done) wl_event_source_remove(d->done);
	if (d->late) wl_event_source_remove(d->late);
	if (d->pid > 0) close(d->fd);
	wl_list_remove(&d->link);
	g_ptr_array_unref(d->names);
	g_free(d->from);
	g_free(d->to);
	g_free(d->part);
	g_free(d);
}

/* (Many can come at once: everything is drawn again once for all of them.) */
static int show(void *data) {
	struct qoo_server *server = server_of;
	struct qoo_cursor *cursor;
	qoo_panel_update(server);
	qoo_plane_touch_all(server);
	qoo_notify_relayout(server, true);
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->launcher) {
			qoo_launcher_redraw(cursor);
		}
	}
	return 0;
}

static void start_some(void);

static int drawing_done(int fd, uint32_t mask, void *data) {
	struct drawing *d = data;
	cairo_surface_t *picture = qoo_icon_file(d->part);
	if (picture && rename(d->part, d->to) == 0) {
		for (guint i = 0; i < d->names->len; i++) {
			qoo_icon_arrived(g_ptr_array_index(d->names, i));
		}
		wl_event_source_timer_update(shown, 40);
	} else {
		wlr_log(WLR_INFO, "icons: %s could not be drawn", d->from);
		unlink(d->part);
	}
	if (picture) {
		cairo_surface_destroy(picture);
	}
	drawing_free(d);
	start_some();
	return 0;
}

static int drawing_late(void *data) {
	struct drawing *d = data;
	kill(d->pid, SIGKILL); // (its end is what drawing_done waits for)
	return 0;
}

static void limit(int what, rlim_t most) {
	struct rlimit to = {most, most};
	setrlimit(what, &to);
}

static bool drawing_start(struct drawing *d) {
	int ends[2];
	if (pipe2(ends, O_CLOEXEC) < 0) {
		return false;
	}
	unlink(d->part);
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
		fcntl(ends[1], F_SETFD, 0); // (it says when this has ended)
		limit(RLIMIT_CPU, 5);
		limit(RLIMIT_AS, (rlim_t)1024 * 1024 * 1024);
		limit(RLIMIT_FSIZE, 4 * 1024 * 1024);
		limit(RLIMIT_CORE, 0);
		if (nice(10) == -1) {
			// (then it is as quick as the rest)
		}
		execlp("rsvg-convert", "rsvg-convert", "-w", SVG_SIDE, "-h", SVG_SIDE, "-a",
			"-f", "png", "-o", d->part, d->from, (char *)NULL);
		_exit(127);
	}
	close(ends[1]);
	if (pid < 0) {
		close(ends[0]);
		return false;
	}
	d->pid = pid;
	d->fd = ends[0];
	d->done = wl_event_loop_add_fd(server_of->loop, d->fd, WL_EVENT_READABLE, drawing_done, d);
	d->late = wl_event_loop_add_timer(server_of->loop, drawing_late, d);
	if (d->late) wl_event_source_timer_update(d->late, SVG_PATIENCE);
	return true;
}

static void start_some(void) {
	struct drawing *d, *next;
	int running = 0;
	wl_list_for_each(d, &drawings, link) {
		running += d->pid > 0;
	}
	wl_list_for_each_safe(d, next, &drawings, link) {
		if (d->pid || running == SVG_AT_ONCE) {
			continue;
		} else if (drawing_start(d)) {
			running++;
		} else {
			drawing_free(d);
		}
	}
}

/* The picture of this drawing; or NULL, and it is made. Then `name`, which the icon goes
 * by, is looked for again (qoo_icon_arrived). */
cairo_surface_t *qoo_svg_read(const char *name, const char *path) {
	struct stat about;
	char to[600];
	if (!server_of || path[0] != '/' || stat(path, &about) || !S_ISREG(about.st_mode) ||
			about.st_size > SVG_MOST || !cache_path(path, &about, to, sizeof(to))) {
		return NULL;
	}
	cairo_surface_t *picture = qoo_icon_file(to);
	if (picture) {
		return picture;
	}
	struct drawing *d, *same = NULL;
	unsigned waiting = 0;
	wl_list_for_each(d, &drawings, link) {
		if (!strcmp(d->to, to)) same = d;
		waiting += d->names->len;
	}
	if (waiting >= SVG_WAITING) return NULL;
	if (same) {
		if (!g_ptr_array_find_with_equal_func(same->names, name, g_str_equal, NULL)) {
			g_ptr_array_add(same->names, g_strdup(name));
		}
		return NULL;
	}
	if (!qoo_program_exists("rsvg-convert")) return NULL;
	d = g_new0(struct drawing, 1);
	d->names = g_ptr_array_new_with_free_func(g_free);
	g_ptr_array_add(d->names, g_strdup(name));
	d->from = g_strdup(path);
	d->to = g_strdup(to);
	d->part = g_strdup_printf("%s.%d", to, (int)getpid());
	wl_list_insert(drawings.prev, &d->link);
	start_some();
	return NULL;
}

void qoo_svg_init(struct qoo_server *server) {
	wl_list_init(&drawings);
	shown = wl_event_loop_add_timer(server->loop, show, NULL);
	server_of = shown ? server : NULL;
}

void qoo_svg_finish(void) {
	struct drawing *d, *next;
	if (!server_of) {
		return;
	}
	server_of = NULL;
	wl_event_source_remove(shown);
	wl_list_for_each_safe(d, next, &drawings, link) {
		if (d->pid > 0) {
			kill(d->pid, SIGKILL);
			unlink(d->part);
		}
		drawing_free(d);
	}
}
