/* Only this file knows how to pair a remembered person with an enrollment.
 * A name is used only for an account known by name. Save the entire roster
 * before exposing forget/rename, including people invited before their first
 * visit. An enrollment need not yet have a desktop. */
#include <errno.h>
#include <fcntl.h>
#include <glib.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>
#include <wlr/util/log.h>

#include "qoo.h"

#define MAGIC "qoo-homes 1\n"
enum { MAX_BYTES = 4 * 1024 * 1024, MAX_HOMES = 4096 };

struct qoo_home_store {
	char path[544];
	int lock;
	bool ready, frozen;
	char *records[2], *last;
	/* Where windows and views are is written every few seconds while somebody moves
	 * them, and a disk can take its time: so that is not waited for. One at a time;
	 * what may no longer be so waits until it is written, and comes after it. */
	struct writing {
		pthread_t thread;
		char *path, *text, *sum; // (`text` is NULL: nothing is being written)
		size_t length;
		int error;
	} writing;
	uint64_t failed_at;
	bool warned;
	bool late; // something newer, or a write to retry
};

const char *qoo_homes_records(struct qoo_server *server, bool views) {
	struct qoo_home_store *s = server->home_store;
	return s && s->records[views] ? s->records[views] : "";
}

static void save(struct qoo_server *server, bool later);

/* Temporary Homes have nothing to write. For the others it is in the file
 * when this returns, unless it may be `later`. */
bool qoo_homes_update(struct qoo_server *server, bool views, const char *records, bool later) {
	struct qoo_home_store *s = server->home_store;
	if (!s || !s->ready) return true;
	bool same = !strcmp(records, qoo_homes_records(server, views));
	if (same && (later || (!s->late && !s->writing.text))) return true;
	if (!same) {
		g_free(s->records[views]);
		s->records[views] = g_strdup(records);
	}
	save(server, later);
	return later || !s->late;
}

/* Every now and then: is there something left to write? */
void qoo_homes_tick(struct qoo_server *server) {
	struct qoo_home_store *s = server->home_store;
	if (s && (s->late || s->writing.text)) save(server, true);
}

static bool enroll(struct qoo_person *who) {
	if (who->enrollment) return true;
	uint64_t id;
	do {
		if (getrandom(&id, sizeof(id), 0) != sizeof(id)) return false;
	} while (!id || qoo_enrolled(who->server, id) || qoo_home_host(who->server, id));
	who->enrollment = id;
	return true;
}

struct qoo_output *qoo_home_make(struct qoo_person *who) {
	if (!who || !who->stays || who->agent || who->outside || who->seat ||
			who->entry != QOO_ENTRY_IN || !enroll(who)) return NULL;
	struct qoo_output *out = qoo_home_of(who);
	if (!out) {
		out = qoo_home_create(who->server, who->enrollment);
		if (out) {
			out->home_new = true;
			snprintf(who->was_on, sizeof(who->was_on), "%s", out->wlr_output->name);
			who->was_at = 0;
			qoo_homes_save(who->server);
		}
	}
	return out;
}

static void save_person(GString *text, struct qoo_person *who) {
	struct qoo_cursor *c = qoo_person_cursor(who);
	struct qoo_output *at = qoo_place_by_name(who->server, who->was_on);
	if (c && c->own) qoo_cursor_desktop(c, &at);
	g_string_append_printf(text, "person|%016" PRIx64 "|%016" PRIx64 "|%c:%s\n",
		who->enrollment, at ? at->home : 0, who->account[0] ? 'a' : 'n',
		who->account[0] ? who->account : who->name);
}

/* The v1 roster rejects unknown records. Put sizes first among the views,
 * under names no home can have. Older readers ignore these absent screens
 * and use 1600x900. Keep the first-use markers after all sizes, so a reader
 * that knows only sizes can still read them. Without a marker we cannot
 * know that a home has never been used, so leave it quiet. */
#define SIZE_VIEW "main|HOME-size-"
#define NEW_VIEW "main|HOME-new-"

static void save_home(GString *text, GString *sizes, GString *fresh, struct qoo_output *out) {
	if (out->home_new) {
		g_string_append_printf(fresh, NEW_VIEW "%016" PRIx64 "|1|0 0 1\n", out->home);
	}
	if (out->box.width != 1600 || out->box.height != 900) {
		g_string_append_printf(sizes, SIZE_VIEW "%016" PRIx64 "|1|%d %d 1\n",
			out->home, out->box.width, out->box.height);
	}
	struct qoo_access *a = &out->desktop_access[0];
	g_string_append_printf(text, "home|%016" PRIx64 "|%08x|%d|%s|%s\n", out->home,
		out->desktop_color[0], out->planes[0].on, qoo_level_name(a->everyone), out->desktop_names[0]);
	if (out->home_backdrop[0]) g_string_append_printf(text, "backdrop|%s\n", out->home_backdrop);
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (!a->of[i].who) continue;
		struct qoo_person *who = qoo_person_by_id(out->server, a->of[i].who);
		if (who && who->stays && who->enrollment) {
			g_string_append_printf(text, "allow|%016" PRIx64 "|%s\n", who->enrollment,
				qoo_level_name(a->of[i].level));
		}
	}
}

/* Keep a host alive for pointers into it until the session ends. It need
 * not come back next time if it has neither owner nor windows to recover. */
bool qoo_home_has_windows(struct qoo_output *out) {
	struct qoo_toplevel *w;
	wl_list_for_each(w, &out->server->toplevels, link) {
		if (w->mapped && w->output == out) return true;
	}
	return strstr(qoo_homes_records(out->server, false), out->wlr_output->name) != NULL;
}

static void *put(void *data) {
	struct writing *w = data;
	w->error = qoo_save_private(w->path, w->text, w->length);
	return NULL;
}

/* On the main loop, including for a write that was done in the background.
 * Keep trying, without filling the log on a disk that may already be full. */
static void completed(struct qoo_server *server) {
	struct qoo_home_store *s = server->home_store;
	struct writing *w = &s->writing;
	g_free(s->last);
	s->last = w->error ? NULL : g_steal_pointer(&w->sum);
	if (w->error) {
		s->late = true;
		const char *reason = w->length > MAX_BYTES ? "The list of Homes is too large." : g_strerror(w->error);
		uint64_t now = qoo_now_usec();
		if (!s->failed_at) {
			s->failed_at = now;
			wlr_log(WLR_ERROR, "Could not save homes: %s: %s", w->path, reason);
		}
		const char *test = server->session ? NULL : getenv("QOO_TEST_HOMES_MS");
		int delay = test && atoi(test) > 0 ? atoi(test) : 60000;
		if (!s->warned && now - s->failed_at >= (uint64_t)delay * 1000) {
			qoo_notify_show(server, NULL, "Changes to Homes are not being saved", reason);
			s->warned = true;
		}
	} else if (s->failed_at) {
		wlr_log(WLR_INFO, "Homes are being saved again");
		s->failed_at = 0;
		s->warned = false;
	}
	g_clear_pointer(&w->sum, g_free);
	g_clear_pointer(&w->text, g_free);
}

static void save(struct qoo_server *server, bool later) {
	struct qoo_home_store *s = server->home_store;
	if (!s || !s->ready) return;
	struct writing *w = &s->writing;
	if (w->text) {
		if (later && pthread_tryjoin_np(w->thread, NULL)) {
			s->late = true;
			return;
		}
		if (!later) pthread_join(w->thread, NULL);
		completed(server);
	}
	s->late = false;
	GString *text = g_string_new(NULL);
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->stays && enroll(who)) save_person(text, who);
	}
	g_autoptr(GString) sizes = g_string_new("views\n");
	g_autoptr(GString) fresh = g_string_new(NULL);
	struct qoo_output *out;
	wl_list_for_each(out, &server->homes, link) {
		if (qoo_home_owner(out) || qoo_home_has_windows(out)) save_home(text, sizes, fresh, out);
	}
	g_string_append(text, sizes->str);
	g_string_append(text, fresh->str);
	g_string_append(text, qoo_homes_records(server, true));
	g_string_append(text, "reopen\n");
	g_string_append(text, qoo_homes_records(server, false));
	g_autofree char *sum = g_compute_checksum_for_string(G_CHECKSUM_SHA256, text->str, text->len);
	if (g_strcmp0(s->last, sum)) {
		g_string_prepend_c(text, '\n');
		g_string_prepend(text, sum);
		g_string_prepend(text, MAGIC);
		*w = (struct writing){.path = s->path, .length = text->len, .sum = g_steal_pointer(&sum)};
		w->text = g_string_free(text, false);
		if (w->length > MAX_BYTES) {
			w->error = EFBIG;
		} else if (later && !pthread_create(&w->thread, NULL, put, w)) {
			return;
		} else {
			put(w);
		}
		completed(server);
	} else {
		g_string_free(text, true);
	}
}

bool qoo_homes_save(struct qoo_server *server) {
	struct qoo_home_store *s = server->home_store;
	if (!s || !s->ready) return true;
	save(server, false);
	return !s->late;
}

/* Leave the saved roster and sizes as they were before closing apps.
 * Explicit changes (in particular to access) still go through save. */
void qoo_homes_freeze(struct qoo_server *server, bool frozen) {
	if (server->home_store) server->home_store->frozen = frozen;
}

void qoo_homes_save_later(struct qoo_server *server) {
	if (server->home_store && !server->home_store->frozen) save(server, true);
}

/* Parse the whole roster into temporary records. Unrecognized identities stay
 * unbound. Even if everyone was invited, such a home is for admins alone. */
struct binding {
	uint64_t id, at;
	struct qoo_person *who;
};

struct saved_home {
	uint64_t id;
	unsigned color;
	int width, height;
	bool infinite, fresh;
	char *name, *backdrop;
	struct qoo_access access;
};

static bool hex(const char *word, size_t digits) {
	return word && strlen(word) == digits && strspn(word, "0123456789abcdef") == digits;
}

static bool restore(struct qoo_server *server, char *text) {
	if (strncmp(text, MAGIC, strlen(MAGIC))) return false;
	text += strlen(MAGIC);
	char *sum = strsep(&text, "\n");
	if (!hex(sum, 64) || !text) return false;
	g_autofree char *check = g_compute_checksum_for_string(G_CHECKSUM_SHA256, text, -1);
	if (strcmp(sum, check)) return false;

	struct binding people[QOO_PEOPLE_SLOTS];
	int n = 0, count = 0;
	g_autoptr(GArray) homes = g_array_new(false, true, sizeof(struct saved_home));
	struct saved_home *h = NULL;
	while (text && strncmp(text, "views\n", 6)) {
		char *line = strsep(&text, "\n"), *kind = strsep(&line, "|");
		if (!strcmp(kind, "backdrop")) {
			if (!h || h->backdrop || !line || strlen(line) >= 16) return false;
			h->backdrop = line;
			continue;
		}
		char *number = line ? strsep(&line, "|") : NULL;
		if (!hex(number, 16) || !line) return false;
		uint64_t id = strtoull(number, NULL, 16);
		if (!id) return false;
		if (!strcmp(kind, "person")) {
			char *at = strsep(&line, "|");
			if (h || n == QOO_PEOPLE_SLOTS || !hex(at, 16) || !line ||
					(line[0] != 'a' && line[0] != 'n') || line[1] != ':' || !line[2]) return false;
			struct qoo_person *who = line[0] == 'a' ?
				qoo_person_by_account(server, line + 2) : qoo_person_by_name(server, line + 2);
			if (who && line[0] == 'n' && who->account[0]) who = NULL;
			for (int i = 0; i < n; i++) {
				if (people[i].id == id || (who && people[i].who == who)) return false;
			}
			people[n++] = (struct binding){id, strtoull(at, NULL, 16), who};
		} else if (!strcmp(kind, "home")) {
			char *color = strsep(&line, "|");
			char *on = line ? strsep(&line, "|") : NULL;
			int level = line ? qoo_level_by_name(strsep(&line, "|")) : -1;
			if (!hex(color, 8) || !on || (strcmp(on, "1") && strcmp(on, "0")) ||
					level <= QOO_UNSAID || !line || strlen(line) >= 32 || count >= MAX_HOMES) return false;
			for (int i = 0; i < count; i++) {
				if (g_array_index(homes, struct saved_home, i).id == id) return false;
			}
			g_array_set_size(homes, count + 1);
			h = &g_array_index(homes, struct saved_home, count++);
			h->id = id;
			h->name = line;
			h->color = strtoul(color, NULL, 16);
			h->infinite = *on == '1';
			h->access.everyone = level;
		} else if (!strcmp(kind, "allow")) {
			int level = qoo_level_by_name(line);
			if (!h || level <= QOO_UNSAID) return false;
			for (int i = 0; i < n; i++) {
				if (people[i].id == id && people[i].who &&
						!qoo_access_say(&h->access, people[i].who->id, level)) return false;
			}
		} else return false;
	}
	if (!text) return false;
	char *views = text + 6, *reopen = strstr(views - 1, "\nreopen\n");
	if (!reopen) return false;
	*++reopen = '\0';
	/* An older writer may have forgotten a home since it last saved views.
	 * Ignore its stale size rather than applying it to a different home. */
	for (int i = 0; g_str_has_prefix(views, SIZE_VIEW) || g_str_has_prefix(views, NEW_VIEW); i++) {
		bool fresh = g_str_has_prefix(views, NEW_VIEW);
		char *line = strsep(&views, "\n") + strlen(fresh ? NEW_VIEW : SIZE_VIEW);
		char *number = strsep(&line, "|");
		if (i >= 2 * MAX_HOMES || !views || !hex(number, 16) ||
				!line || strncmp(line, "1|", 2)) return false;
		line += 2;
		guint64 width = 0, height = 0;
		if (fresh) {
			if (strcmp(line, "0 0 1")) return false;
		} else {
			char *x = strsep(&line, " "), *y = strsep(&line, " ");
			if (!line || strcmp(line, "1") ||
					!g_ascii_string_to_unsigned(x, 10, 1, G_MAXINT, &width, NULL) ||
					!g_ascii_string_to_unsigned(y, 10, 1, G_MAXINT, &height, NULL) ||
					!qoo_home_size_valid(width, height)) return false;
		}
		uint64_t id = strtoull(number, NULL, 16);
		for (int j = 0; j < count; j++) {
			h = &g_array_index(homes, struct saved_home, j);
			if (h->id != id) continue;
			if (fresh) {
				h->fresh = true;
			} else {
				h->width = width;
				h->height = height;
			}
			break;
		}
	}
	server->home_store->records[true] = g_strdup(views);
	server->home_store->records[false] = g_strdup(reopen + 7);
	for (int i = 0; i < count; i++) {
		h = &g_array_index(homes, struct saved_home, i);
		struct qoo_output *out = qoo_home_create(server, h->id);
		if (!out) return false; // (rather than write a file without it)
		out->home_new = h->fresh;
		strcpy(out->desktop_names[0], h->name);
		out->desktop_color[0] = h->color;
		if (h->backdrop) strcpy(out->home_backdrop, h->backdrop);
		out->planes[0].on = h->infinite;
		out->desktop_access[0] = h->access;
		if (h->width) qoo_home_resize(out, h->width, h->height, out->server->panel_height);
	}
	for (int i = 0; i < n; i++) {
		struct qoo_person *who = people[i].who;
		if (!who) continue;
		who->enrollment = people[i].id;
		struct qoo_output *at = qoo_home_host(server, people[i].at);
		if (at) snprintf(who->was_on, sizeof(who->was_on), "%s", at->wlr_output->name);
	}
	return true;
}

static bool load_store(struct qoo_server *server, bool *missing) {
	struct qoo_home_store *s = server->home_store;
	char path[512], lock[576];
	qoo_settings_path(path, sizeof(path));
	if (!path[0] || strlen(path) == sizeof(path) - 1) return false;
	snprintf(s->path, sizeof(s->path), "%s.homes", path);
	snprintf(lock, sizeof(lock), "%s.lock", s->path);
	g_autofree char *dir = g_path_get_dirname(path);
	if (g_mkdir_with_parents(dir, 0700)) return false;
	s->lock = open(lock, O_CREAT | O_RDWR | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
	if (s->lock < 0 || flock(s->lock, LOCK_EX | LOCK_NB)) return false;
	int fd = open(s->path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0) {
		*missing = errno == ENOENT;
		return *missing;
	}
	struct stat st;
	bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && (st.st_mode & 0777) == 0600 &&
		st.st_uid == geteuid() && st.st_size > 0 && st.st_size <= MAX_BYTES;
	if (ok) {
		g_autofree char *text = g_malloc(st.st_size + 1);
		ssize_t n = read(fd, text, st.st_size + 1);
		ok = n == st.st_size && !memchr(text, 0, n);
		if (ok) {
			text[n] = '\0';
			ok = restore(server, text);
		}
	}
	close(fd);
	return ok;
}

void qoo_homes_init(struct qoo_server *server) {
	struct qoo_home_store *s = server->home_store = g_new0(struct qoo_home_store, 1);
	bool missing = false;
	s->lock = -1;
	/* (Without the settings it is not known who is who, and they would lose what is theirs.) */
	bool ok = !server->settings_unread && load_store(server, &missing);
	if (!ok) wlr_log(WLR_ERROR, "Cannot read homes, leaving the file alone");
	/* Before this version, everyone started on a shared desktop. A person
	 * enrolled since then may still be waiting for their first screen. */
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (missing || !ok || !who->enrollment) {
			qoo_home_make(who);
			if (missing) who->was_on[0] = '\0';
		}
	}
	s->ready = ok;
	if (ok && !wl_list_empty(&server->people)) qoo_homes_save(server);
}

/* Once at the machine and once when somebody opens a screen of their own. */
void qoo_homes_say(struct qoo_server *server, struct qoo_cursor *cursor) {
	if (server->home_store->ready || server->settings_unread) return;
	qoo_notify_show(server, cursor, "Homes could not be read", cursor ?
		"Your Home is temporary. Its layout and invitations will not be saved. Tell the person "
		"who runs qoo." :
		"Homes are temporary. Their layouts and invitations will not be saved. Check the "
		"settings.homes file and restart qoo.");
}

/* There is a file with people's own desktops, and it cannot be read: whose they are stays as
 * it says. Somebody forgotten now would be in it still, and with them whoever takes their name. */
bool qoo_homes_stuck(struct qoo_server *server) {
	struct qoo_home_store *s = server->home_store;
	struct stat st;
	return s && !s->ready && s->path[0] && !lstat(s->path, &st);
}

void qoo_homes_finish(struct qoo_server *server) {
	struct qoo_home_store *s = server->home_store;
	if (!s->frozen || s->late || s->writing.text) qoo_homes_save(server);
	if (s->lock >= 0) close(s->lock);
	g_free(s->records[0]);
	g_free(s->records[1]);
	g_free(s->last);
	g_free(s);
	server->home_store = NULL;
}
