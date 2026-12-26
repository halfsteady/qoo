/*
 * A home is a single ordinary desktop with a work area of its own. Its
 * output is never in the monitor layout, never displayed, never rendered.
 * The first viewer makes a shadow exactly as for an off-screen desktop.
 */
#include <inttypes.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <wlr/backend/headless.h>

#include "qoo.h"
#include "shell.h"

bool qoo_home_name(const char *name) {
	return name && !strncmp(name, "HOME-", 5);
}

struct qoo_person *qoo_enrolled(struct qoo_server *server, uint64_t id) {
	if (!id) return NULL;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->stays && who->enrollment == id) return who;
	}
	return NULL;
}

struct qoo_output *qoo_home_host(struct qoo_server *server, uint64_t id) {
	if (!id) return NULL;
	struct qoo_output *out;
	wl_list_for_each(out, &server->homes, link) {
		if (out->home == id) return out;
	}
	return NULL;
}

struct qoo_output *qoo_home_of(struct qoo_person *who) {
	return who ? qoo_home_host(who->server, who->enrollment) : NULL;
}

struct qoo_person *qoo_home_owner(struct qoo_output *output) {
	return output ? qoo_enrolled(output->server, output->home) : NULL;
}

/* The screen whose row of desktops the bar of somebody has: the one they are on or, for
 * who is on a desktop of somebody's own, the one they were on before. */
struct qoo_output *qoo_cursor_desks(struct qoo_cursor *cursor) {
	struct qoo_output *at = NULL, *out, *any = NULL;
	qoo_cursor_desktop(cursor, &at);
	if (!at || !at->home) return at;
	bool some = false;
	wl_list_for_each_reverse(out, &cursor->server->outputs, link) {
		if (out->going || wlr_box_empty(&out->box)) continue;
		if (out->serial == cursor->desks) return out;
		for (int d = 0; d < out->ndesktops && !some; d++) {
			if (qoo_desktop_open_to(out, d, cursor)) {
				some = true;
				any = out;
			}
		}
		any = any ? any : out;
	}
	return any;
}

/* Whose it is, for a list. (An archived one keeps no name.) */
const char *qoo_home_owner_name(struct qoo_output *home) {
	struct qoo_person *owner = qoo_home_owner(home);
	return owner ? qoo_person_called(owner) : "Left behind";
}

static int by_owner(const void *a, const void *b) {
	struct qoo_output *x = *(struct qoo_output *const *)a, *y = *(struct qoo_output *const *)b;
	bool old_x = !qoo_home_owner(x), old_y = !qoo_home_owner(y);
	int order = old_x != old_y ? old_x - old_y :
		strcasecmp(qoo_home_owner_name(x), qoo_home_owner_name(y));
	return order ? order : x->serial < y->serial ? -1 : 1;
}

/* The desktops of others that `by` may go to, by name. Returns how many there are, which
 * can be more than fit. (An archived one that is empty is of no use to anybody.) */
int qoo_homes_for(struct qoo_cursor *by, struct qoo_output **homes, int most) {
	int n = 0;
	struct qoo_output *out;
	if (!by || qoo_lent(by)) return 0;
	wl_list_for_each(out, &by->server->homes, link) {
		struct qoo_person *owner = qoo_home_owner(out);
		if ((owner && owner == by->who) || !qoo_desktop_open_to(out, 0, by) ||
				(!owner && !qoo_home_has_windows(out))) continue;
		if (n < most) homes[n] = out;
		n++;
	}
	if (most > 1) qsort(homes, (size_t)(n < most ? n : most), sizeof(*homes), by_owner);
	return n;
}

/* A window counts even if nobody is there to see it, or it goes away at once. */
void qoo_home_used(struct qoo_output *out) {
	if (!out || !out->home_new) return;
	out->home_new = false;
	qoo_homes_save(out->server);
}

/* Has it been opened to anybody? (Admins may go everywhere.) */
bool qoo_home_shared(struct qoo_output *home) {
	struct qoo_person *who, *owner = qoo_home_owner(home);
	wl_list_for_each(who, &home->server->people, link) {
		if (who != owner && !who->admin && !who->agent && qoo_desktop_open_to_person(home, 0, who)) {
			return true;
		}
	}
	return home->desktop_access[0].everyone > QOO_NOTHING;
}

/* Something is about to be said of who may come there, and then it has been: whoever can come
 * now, and could not, finds a word about it on their own screen. */
void qoo_home_letting(struct qoo_output *home) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &home->server->cursors, link) {
		cursor->comes_in = qoo_desktop_open_to(home, 0, cursor);
	}
}

void qoo_home_let(struct qoo_output *home) {
	struct qoo_person *owner = qoo_home_owner(home);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &home->server->cursors, link) {
		if (!owner || !cursor->own || cursor->comes_in || cursor->who == owner || cursor->who->admin ||
				!qoo_desktop_open_to(home, 0, cursor)) {
			continue;
		}
		char summary[160];
		snprintf(summary, sizeof(summary), "%.100s shares their desktop with you", qoo_person_called(owner));
		qoo_notice_home(cursor, home, summary, "Press this to go there. It is beside the desktops "
			"in your bar, too.");
	}
}

/* Is that window not to be named on the screen of `reader`? What is on somebody's own desktop
 * is not for all who are at a main screen, but an admin there can go and see it. */
bool qoo_home_untold(struct qoo_cursor *reader, struct qoo_toplevel *window) {
	return reader && !reader->own && window->output && window->output->home &&
		!qoo_visit_may(reader);
}

/* A desktop of somebody's own in a sentence for `by`, who may know of it. */
void qoo_home_words(struct qoo_output *home, struct qoo_cursor *by, char *text, size_t size,
		bool capital) {
	struct qoo_person *owner = qoo_home_owner(home);
	char words[160];
	if (owner && by && owner == by->who) {
		snprintf(words, sizeof(words), "%cour own desktop", capital ? 'Y' : 'y');
	} else if (owner) {
		snprintf(words, sizeof(words), "%.100s’s own desktop", qoo_person_called(owner));
	} else {
		snprintf(words, sizeof(words), "%c desktop left behind", capital ? 'A' : 'a');
	}
	qoo_text_copy(text, size, words);
}

/* May `by` take that window onto a desktop of somebody's own, or away from one? Others lose
 * it by the first and can see it after the second. So that is for whoever has opened it,
 * whoever's desktop it is on, and admins. */
bool qoo_window_carry(struct qoo_cursor *by, struct qoo_toplevel *window, struct qoo_output *to) {
	struct qoo_output *from = window->output;
	return from == to || !by || !((from && from->home) || (to && to->home)) ||
		qoo_cursor_admin(by) || window->opened_by == by->who->id ||
		(from && from->home && qoo_home_owner(from) == by->who);
}

bool qoo_home_manage(struct qoo_cursor *cursor, struct qoo_output *output) {
	return output && output->home && (qoo_cursor_admin(cursor) ||
		(cursor->own && cursor->who == qoo_home_owner(output) &&
		qoo_desktop_open_to(output, 0, cursor)));
}

bool qoo_home_backdrop(struct qoo_output *out, const char *id) {
	if (!out || !out->home) return false;
	if (id && id[0]) {
		int i = 0;
		while (i < qoo_backdrop_count() && strcmp(qoo_backdrop_id(i), id)) i++;
		if (i == qoo_backdrop_count()) return false;
		id = qoo_backdrop_id(i);
	}
	snprintf(out->home_backdrop, sizeof(out->home_backdrop), "%s", id ? id : "");
	qoo_homes_save(out->server);
	qoo_views_repaint(out->server);
	qoo_audience_touch(out->server);
	return true;
}

/* Commands can use home:PERSON. Saved places and open menus go by the
 * stable name, which never identifies a physical or virtual monitor. */
struct qoo_output *qoo_place_by_name(struct qoo_server *server, const char *name) {
	if (!strncmp(name, "home:", 5)) {
		char *end;
		unsigned long id = strtoul(name + 5, &end, 10);
		return !*end && id && id <= UINT32_MAX ?
			qoo_home_of(qoo_person_by_id(server, (uint32_t)id)) : NULL;
	}
	if (!qoo_home_name(name)) return qoo_output_by_name(server, name);
	struct qoo_output *out;
	wl_list_for_each(out, &server->homes, link) {
		if (!strcmp(out->wlr_output->name, name)) return out;
	}
	return NULL;
}

/* Use logical points, including the bar. A phone looks at the desktop
 * as it was left on a larger screen. */
bool qoo_home_size_valid(int width, int height) {
	return width >= 1000 && height >= 560 && width <= 7680 && height <= 4320;
}

/* Also used when reading the saved homes, before anybody is there. */
bool qoo_home_resize(struct qoo_output *out, int width, int height) {
	if (!out->home || !qoo_home_size_valid(width, height) ||
			(out->box.width == width && out->box.height == height)) return false;
	int bar = out->server->panel_height;
	out->box = (struct wlr_box){0, 0, width, height};
	out->usable = (struct wlr_box){0, bar, width, height - bar};
	return true;
}

struct qoo_output *qoo_home_create(struct qoo_server *server, uint64_t id) {
	if (!server->view_backend || !id || qoo_home_host(server, id)) return NULL;
	struct qoo_output *out = calloc(1, sizeof(*out));
	if (!out) return NULL;
	const int width = 1600, height = 900, bar = server->panel_height;
	/* The view backend initializes rendering only for a requested picture.
	 * This is just a name and a mode. There is no scene output or global. */
	struct wlr_output *o = wlr_headless_add_output(server->view_backend, width, height);
	if (!o) {
		free(out);
		return NULL;
	}
	char name[32];
	snprintf(name, sizeof(name), "HOME-%016" PRIx64, id);
	wlr_output_set_name(o, name);
	out->server = server;
	out->serial = ++server->outputs_made;
	out->home = id;
	out->wlr_output = o;
	o->data = out;
	out->box = (struct wlr_box){0, 0, width, height};
	out->usable = (struct wlr_box){0, bar, width, height - bar};
	out->ndesktops = 1;
	out->planes[0] = (struct qoo_plane_state){.on = qoo_plane_usual(), .zoom = 1};
	out->desktop_access[0].everyone = QOO_NOTHING;
	wl_list_insert(server->homes.prev, &out->link);
	return out;
}

/* Retire the binding before the person number disappears. Live windows
 * stay on their host. Nobody else inherits its invitations or its name. */
void qoo_home_forget(struct qoo_person *who) {
	struct qoo_server *server = who->server;
	struct qoo_output *out = qoo_home_of(who);
	if (out) {
		qoo_grant_output_gone(out);
		qoo_access_before(server);
		who->enrollment = 0;
		out->desktop_access[0] = (struct qoo_access){.everyone = QOO_NOTHING};
		qoo_access_after(server);
	}
}

static bool visit(struct qoo_cursor *cursor, struct qoo_output *out) {
	if (cursor && out && qoo_visit_may(cursor)) return qoo_visit_begin(cursor, out, 0) != NULL;
	if (!cursor || !cursor->own || !out || !qoo_desktop_open_to(out, 0, cursor)) return false;
	qoo_desktop_go(out, 0, cursor, false);
	struct qoo_output *at;
	return qoo_cursor_desktop(cursor, &at) == 0 && at == out && qoo_cursor_live(cursor);
}

bool qoo_home_visit(struct qoo_cursor *cursor, struct qoo_person *who) {
	return visit(cursor, qoo_home_of(who));
}

/* Archives have no person number. Use a session-local number, never a
 * connector or the private enrollment, to distinguish them for an admin. */
bool qoo_home_archive_visit(struct qoo_cursor *cursor, uint32_t serial) {
	if (!cursor || !qoo_cursor_admin(cursor)) return false;
	struct qoo_output *out;
	wl_list_for_each(out, &cursor->server->homes, link) {
		if (out->serial == serial && !qoo_home_owner(out)) return visit(cursor, out);
	}
	return false;
}

/* After the "output" key. The connector is private to the compositor. */
void qoo_home_location(FILE *out, struct qoo_output *output) {
	if (!output) {
		fputs("null", out);
	} else if (output->home) {
		struct qoo_person *owner = qoo_home_owner(output);
		fprintf(out, "null,\"home\":%u", owner ? owner->id : 0);
		if (!owner) fprintf(out, ",\"archive\":%u", output->serial);
	} else {
		qoo_json_string(out, output->wlr_output->name);
	}
}

void qoo_homes_describe(struct qoo_server *server, struct qoo_cursor *by, FILE *file) {
	fputs("{\"ok\":true,\"homes\":[", file);
	bool first = true;
	struct qoo_output *out;
	wl_list_for_each(out, &server->homes, link) {
		struct qoo_person *owner = qoo_home_owner(out);
		if (!qoo_cursor_admin(by) && (!owner || !qoo_desktop_open_to(out, 0, by))) continue;
		fprintf(file, "%s{\"person\":%u,\"name\":", first ? "" : ",", owner ? owner->id : 0);
		first = false;
		qoo_json_string(file, out->desktop_names[0]);
		if (!owner) fprintf(file, ",\"archive\":%u", out->serial);
		fputs(",\"backdrop\":", file);
		qoo_json_string(file, out->home_backdrop);
		if (out->desktop_color[0]) {
			fprintf(file, ",\"color\":\"#%06x\"", out->desktop_color[0] & 0xffffff);
		} else {
			fputs(",\"color\":null", file);
		}
		fprintf(file, ",\"width\":%d,\"height\":%d,\"infinite\":%s",
			out->box.width, out->box.height, out->planes[0].on ? "true" : "false");
		if (qoo_home_manage(by, out)) {
			fputs(",\"access\":", file);
			qoo_access_write(file, &out->desktop_access[0]);
		}
		fputc('}', file);
	}
	fputs("]}", file);
}
