/* Reopen the apps a person chose in the launcher, a window for each that was
 * open, and their terminals. Never save or interpret a command, window title,
 * activation token or claim of ownership. */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include "shell.h"

#define TERMINAL "qoo.terminal"
enum { LIMIT = QOO_SPAWN_TABLE, LINE = 320, ABOVE = 1, STICKY = 2, PLANE = 4 };

struct place {
	char person[44], screen[64], id[128];
	int desk, x, y, width, height, tile, flags;
};

struct offer {
	struct place place;
	uint32_t who; // the person here this time, even if renamed
	uint32_t launch; // accepted, waiting for that app's first window
};

/* One whose window went a moment ago. When a machine is turned off the apps may be told
 * before qoo is, and then it was not anybody who closed them. */
struct gone {
	struct place place;
	uint32_t when;
};

struct qoo_reopen {
	struct qoo_server *server;
	struct wl_event_source *timer;
	int lock;
	char path[528], tmp[544];
	struct offer offers[LIMIT];
	int count;
	struct gone gone[LIMIT]; // the latest at ngone - 1, and round again
	unsigned ngone;
	char last[LIMIT * LINE + 1];
	bool disabled, quiet; // (quiet: it is in Apps, and nobody is asked)
};

static bool person(struct qoo_person *who) {
	return who && !who->agent && !who->outside && (who->seat || who->stays) &&
		who->entry == QOO_ENTRY_IN;
}

static bool ready(struct qoo_cursor *c) {
	return c && !c->server->locked && person(c->who) && !qoo_lent(c) &&
		(!c->guest || (c->own && qoo_guest_heard(c))) && qoo_cursor_output(c) &&
		qoo_may_open(c);
}

static void identify(struct place *p, struct qoo_person *who) {
	if (who->seat) {
		snprintf(p->person, sizeof(p->person), "c:%u", who->seat);
	} else if (who->account[0]) {
		snprintf(p->person, sizeof(p->person), "a:%s", who->account);
	} else {
		snprintf(p->person, sizeof(p->person), "n:%s", who->name);
	}
}

static bool word(const char *s, size_t size) {
	return s && s[0] && strnlen(s, size) < size &&
		strspn(s, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._+-")
			== strlen(s);
}

static bool valid(const struct place *p) {
	return word(p->id, sizeof(p->id)) && word(p->screen, sizeof(p->screen)) &&
		p->desk >= 0 && p->desk < QOO_MAX_DESKTOPS &&
		p->x >= -10000000 && p->x <= 10000000 &&
		p->y >= -10000000 && p->y <= 10000000 &&
		p->width > 0 && p->width <= 32768 && p->height > 0 && p->height <= 32768 &&
		p->tile >= 0 && p->tile < QOO_TILE_COUNT && !(p->flags & ~7);
}

static bool number(char **s, char sep, int *value) {
	char *end;
	if (**s != '-' && (**s < '0' || **s > '9')) return false;
	errno = 0;
	long v = strtol(*s, &end, 10);
	if (errno || end == *s || *end != sep || v < -10000000 || v > 10000000) return false;
	*value = (int)v;
	*s = end + 1;
	return true;
}

static uint32_t gone_ms(void) {
	const char *ms = getenv("QOO_REOPEN_GONE_MS"); // (for the tests)
	return ms ? (uint32_t)atoi(ms) : 20000;
}

/* One complete record per line. No part of a bad file makes an offer; a line about
 * somebody who is not known here any more is passed over, and says nothing of the rest. */
static bool parse(struct qoo_server *server, char *line, struct offer *o, bool *known) {
	*known = true;
	struct place *p = &o->place;
	char *key = strsep(&line, "|"), *screen = strsep(&line, "|");
	if (!screen || !line || strlen(key) >= sizeof(p->person) ||
			!word(screen, sizeof(p->screen)) ||
			!number(&line, '|', &p->desk) || !number(&line, ' ', &p->x) ||
			!number(&line, ' ', &p->y) || !number(&line, ' ', &p->width) ||
			!number(&line, ' ', &p->height) || !number(&line, ' ', &p->tile) ||
			!number(&line, '|', &p->flags) || !word(line, sizeof(p->id))) return false;
	p->desk--; // numbered from one in the file
	strcpy(p->id, line);
	strcpy(p->screen, screen);
	strcpy(p->person, key);
	if (!valid(p)) return false;
	if (!strncmp(key, "c:", 2)) {
		char *seat = key + 2;
		int n;
		return seat[0] != '0' && number(&seat, '\0', &n) && n > 0;
	}
	/* A name that is forgotten and given to somebody new cannot carry
	 * the old offer with it. A signed-in person is known by account. */
	struct qoo_person *who;
	if (!strncmp(key, "n:", 2)) {
		who = qoo_person_by_name(server, key + 2);
		if (who && who->account[0]) who = NULL;
	} else if (!strncmp(key, "a:", 2)) {
		who = qoo_person_by_account(server, key + 2);
	} else {
		return false;
	}
	*known = who != NULL;
	o->who = who ? who->id : 0;
	return true;
}

static bool load(struct qoo_reopen *r) {
	int fd = open(r->path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0) return errno == ENOENT;
	struct stat st;
	bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == getuid() &&
		st.st_nlink == 1 && (st.st_mode & 07777) == 0600 && st.st_size > 0 &&
		st.st_size < (off_t)sizeof(r->last) &&
		read(fd, r->last, sizeof(r->last)) == st.st_size;
	close(fd);
	if (!ok || memchr(r->last, 0, st.st_size)) return false;
	char *at = r->last;
	while (*at) {
		char *end = strchr(at, '\n'), line[LINE];
		if (!end || end - at >= LINE || r->count == LIMIT) return false;
		memcpy(line, at, end - at);
		line[end - at] = '\0';
		struct offer *o = &r->offers[r->count];
		bool known;
		if (!parse(r->server, line, o, &known)) return false;
		if (known) r->count++;
		at = end + 1;
	}
	return true;
}

/* (The disk is not waited for: nobody's pointer would move meanwhile. After a power cut
 * the file may be the one before, or none that is any good.) */
static bool save(struct qoo_reopen *r, const char *text) {
	if (!text[0]) {
		return !unlink(r->path) || errno == ENOENT;
	}
	int fd = open(r->tmp, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600);
	if (fd < 0) return false;
	size_t size = strlen(text);
	bool ok = write(fd, text, size) == (ssize_t)size;
	if (close(fd) || !ok || rename(r->tmp, r->path)) {
		unlink(r->tmp);
		return false;
	}
	return true;
}

static int compare(const void *a, const void *b) {
	const struct place *p = a, *q = b;
	int order = strcmp(p->person, q->person);
	if (!order) order = strcmp(p->id, q->id);
	if (!order) order = strcmp(p->screen, q->screen);
	if (!order) order = p->desk - q->desk;
	if (!order) order = p->x - q->x;
	return order ? order : p->y - q->y;
}

static bool ordinary(struct qoo_toplevel *w) {
	return w->mapped && !w->loan && !w->cseat->door && !w->xdg_toplevel->parent &&
		!w->started_by[0];
}

/* Whose it is, and where it is, if it is to be remembered. */
static bool describe(struct qoo_toplevel *w, struct place *p) {
	if (!w->reopen_id[0] || !ordinary(w)) return false;
	struct qoo_person *who = qoo_person_by_id(w->server, w->opened_by);
	struct qoo_output *out = w->output;
	if (!person(who) || !out || !word(out->wlr_output->name, sizeof(p->screen)) ||
			qoo_level_of(who, w, NULL) < QOO_USE) return false;
	struct wlr_box box;
	qoo_toplevel_frame_box(w, &box);
	if (w->tile != QOO_TILE_NONE) box = w->saved;
	else if (w->fullscreen) box = w->unfull;
	*p = (struct place){
		.desk = qoo_ordinary_number(out, w->desktop),
		.x = box.x - out->box.x, .y = box.y - out->box.y,
		.width = box.width, .height = box.height, .tile = w->tile,
		.flags = (w->on_top ? ABOVE : 0) | (w->sticky ? STICKY : 0) |
			(!w->sticky && qoo_plane_on(out, w->desktop) ? PLANE : 0),
	};
	identify(p, who);
	strcpy(p->id, w->reopen_id);
	strcpy(p->screen, out->wlr_output->name);
	return valid(p);
}

void qoo_reopen_gone(struct qoo_toplevel *w) {
	struct qoo_reopen *r = w->server->reopen;
	struct gone gone = {.when = qoo_now_msec()};
	if (r && !r->disabled && describe(w, &gone.place)) {
		r->gone[r->ngone++ % LIMIT] = gone;
	}
}

static void add(struct place *places, int *n, const struct place *p) {
	if (*n < LIMIT) places[(*n)++] = *p;
}

/* Keep unanswered offers alongside what is open now. A person need not
 * be connected, or have a cursor, for their apps to be remembered. */
static void remember(struct qoo_reopen *r) {
	if (r->disabled || r->server->locked) return;
	struct place places[LIMIT];
	int n = 0;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &r->server->toplevels, link) {
		struct place p;
		if (describe(w, &p)) add(places, &n, &p);
	}
	uint32_t now = qoo_now_msec(), keep = gone_ms();
	for (unsigned i = 1; i <= LIMIT && i <= r->ngone; i++) {
		struct gone *gone = &r->gone[(r->ngone - i) % LIMIT];
		if (gone->place.id[0] && now - gone->when < keep) add(places, &n, &gone->place);
	}
	/* If the list fills, keep live apps ahead of old offers. */
	for (int i = 0; i < r->count; i++) {
		struct offer *o = &r->offers[i];
		if (o->launch || !o->place.id[0]) continue;
		if (o->who) {
			struct qoo_person *who = qoo_person_by_id(r->server, o->who);
			if (!person(who)) continue;
			identify(&o->place, who);
		}
		add(places, &n, &o->place);
	}
	/* Raising a window alone should not rewrite the file. */
	qsort(places, n, sizeof(places[0]), compare);
	char text[sizeof(r->last)] = "";
	size_t used = 0;
	for (int i = 0; i < n; i++) {
		struct place *p = &places[i];
		int len = snprintf(text + used, LINE, "%s|%s|%d|%d %d %d %d %d %d|%s\n",
			p->person, p->screen, p->desk + 1, p->x, p->y, p->width, p->height,
			p->tile, p->flags, p->id);
		if (len < 0 || len >= LINE) return;
		used += len;
	}
	if (strcmp(text, r->last)) {
		if (save(r, text)) strcpy(r->last, text);
		else wlr_log(WLR_ERROR, "Could not save the apps to reopen");
	}
}

static bool available(struct qoo_output *out, int d, struct qoo_cursor *c) {
	return qoo_desktop_open_to(out, d, c) &&
		(c->who->opens || qoo_level_on(c->who, out, d, NULL) >= QOO_USE);
}

static struct qoo_output *destination(struct qoo_cursor *c, const struct place *p,
		int *desk) {
	struct qoo_output *out = qoo_output_by_name(c->server, p->screen);
	if (!out || (c->fence && c->fence != out) || wlr_box_empty(&out->box) ||
			wlr_box_empty(&out->usable)) return NULL;
	*desk = qoo_ordinary_desktop(out, p->desk);
	if (qoo_ordinary_number(out, *desk) != p->desk || !available(out, *desk, c)) return NULL;
	if (p->flags & STICKY) {
		for (int i = 0; i < out->ndesktops; i++) {
			if (!available(out, i, c)) return NULL;
		}
	}
	return out;
}

static int fit(int pos, int start, int length, int *size) {
	if (*size > length) {
		*size = length;
	}
	int end = start + length - *size;
	return pos < start ? start : pos > end ? end : pos;
}

static bool place_window(struct qoo_toplevel *w, struct qoo_cursor *c,
		const struct place *p) {
	int desk;
	struct qoo_output *out = destination(c, p, &desk);
	if (!out || w->fullscreen) {
		return false;
	}
	struct wlr_box b = {out->box.x + p->x, out->box.y + p->y, p->width, p->height};
	if (!(p->flags & PLANE) || !qoo_plane_on(out, desk)) {
		b.x = fit(b.x, out->usable.x, out->usable.width, &b.width);
		b.y = fit(b.y, out->usable.y, out->usable.height, &b.height);
	}
	qoo_toplevel_send_to_output(w, out);
	qoo_toplevel_send_to_desktop(w, desk);
	qoo_toplevel_set_sticky(w, p->flags & STICKY);
	qoo_toplevel_set_frame_box(w, &b);
	qoo_toplevel_set_tile(w, p->tile);
	qoo_toplevel_set_on_top(w, p->flags & ABOVE);
	qoo_toplevel_update_visibility(w);
	return true;
}

/* What it is called in the file: its desktop entry, but for the terminal, which is
 * whatever the settings say. */
static const char *name_of(const struct qoo_app *app) {
	return app->id ? app->id : TERMINAL;
}

static bool app_ok(const struct qoo_app *app) {
	return app->builtin == QOO_APP_NORMAL && app->exec &&
		app->exec[0] && word(name_of(app), sizeof(((struct place *)0)->id));
}

static uint32_t started(struct qoo_cursor *cursor, pid_t pid, const char *name) {
	struct qoo_server *server = cursor->server;
	if (pid <= 0 || !server->reopen || server->reopen->disabled || !ready(cursor)) {
		return 0;
	}
	struct qoo_launch *l = qoo_launch_by_number(server, server->launches);
	if (!l || l->pid != pid || l->boxed || l->orphan) {
		return 0;
	}
	strcpy(l->reopen_id, name);
	l->reopen_person = cursor->who->id;
	return l->number;
}

void qoo_reopen_terminal(struct qoo_cursor *cursor) {
	started(cursor, qoo_spawn(cursor->server, cursor, cursor->server->terminal_cmd), TERMINAL);
}

uint32_t qoo_reopen_start(struct qoo_cursor *cursor, const struct qoo_app *app, bool several) {
	struct qoo_server *server = cursor->server;
	pid_t pid;
	if (app->terminal) {
		char cmd[2048];
		snprintf(cmd, sizeof(cmd), "%s -e %s", server->terminal_cmd, app->exec);
		pid = qoo_spawn(server, cursor, cmd);
	} else {
		/* Ask for a new window if possible. An existing instance may otherwise
		 * open a tab in a window that belongs to someone else. (Or do nothing at
		 * all: of "several" that are started at once, whichever comes second.) */
		bool another = app->new_window &&
			(several || qoo_app_has_window(server, app->id, app->wm_class));
		char names[160];
		snprintf(names, sizeof(names), "%s %s", app->id ? app->id : "",
			app->wm_class ? app->wm_class : "");
		pid = qoo_spawn_app(server, cursor, another ? app->new_window : app->exec, names);
	}
	return app_ok(app) ? started(cursor, pid, name_of(app)) : 0;
}

/* Whose it was: somebody who is known here, or whoever is at the main screen by the
 * number of their cursor. (NULL: that one is not there this time.) */
static struct qoo_person *whose(struct qoo_server *server, const struct offer *o) {
	if (o->who) return qoo_person_by_id(server, o->who);
	uint32_t seat = strtoul(o->place.person + 2, NULL, 10);
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->seat && who->seat == seat) return who;
	}
	return NULL;
}

static bool mine(const struct offer *o, struct qoo_person *who) {
	return o->who ? o->who == who->id :
		who->seat && strtoul(o->place.person + 2, NULL, 10) == who->seat;
}

static bool offers_launch(struct qoo_reopen *r, uint32_t number) {
	for (int i = 0; i < r->count; i++) {
		if (r->offers[i].launch == number) return true;
	}
	return false;
}

bool qoo_reopen_mapped(struct qoo_toplevel *w, struct qoo_cursor *c,
		struct qoo_launch *l) {
	struct qoo_reopen *r = w->server->reopen;
	if (!r || r->disabled || !ready(c) || !ordinary(w) || c->who->id != w->opened_by) {
		return false;
	}
	/* Only a token or an unambiguous, direct child of the launcher can
	 * supply l. The app's own name need not be its desktop file's name. */
	if (l && l->reopen_id[0] && !l->orphan && !l->boxed &&
			l->cursor_id == c->id && l->reopen_person == w->opened_by &&
			qoo_now_msec() - l->time <= QOO_REOPEN_MS) {
		strcpy(w->reopen_id, l->reopen_id);
		l->reopen_id[0] = '\0';
		/* (Closed and opened again: it is there once.) */
		struct place p = {0};
		describe(w, &p);
		for (unsigned i = 1; i <= LIMIT && i <= r->ngone; i++) {
			struct place *was = &r->gone[(r->ngone - i) % LIMIT].place;
			if (!strcmp(was->person, p.person) && !strcmp(was->id, p.id)) {
				was->id[0] = '\0';
				break;
			}
		}
	}
	/* An app opened by hand settles one offer of it, of just that person. Only a
	 * launch from the offer itself gets to move a window. */
	const char *opened = w->reopen_id[0] ? w->reopen_id : w->xdg_toplevel->app_id;
	if (!opened || !opened[0]) return false;
	for (int i = 0; i < r->count; i++) {
		struct offer *o = &r->offers[i];
		if (strcmp(o->place.id, opened)) continue;
		if (!o->launch) {
			if (!mine(o, c->who)) continue;
			/* (Not by one of the offer's own; and once, though it may be asked
			 * again when the app says late what started it.) */
			if (w->settled || (l && offers_launch(r, l->number))) continue;
			o->place.id[0] = '\0';
			w->settled = true;
		} else if (l && o->launch == l->number && w->reopen_id[0]) {
			o->place.id[0] = '\0';
			if (!place_window(w, c, &o->place)) return false;
			/* (An admin has brought back somebody else's: it is still theirs.) */
			struct qoo_person *who = whose(w->server, o);
			if (person(who)) w->opened_by = who->id;
			w->reopened = l->number;
			return true;
		}
	}
	return false;
}

static bool asks(struct qoo_cursor *c) {
	struct qoo_reopen *r = c->server->reopen;
	return r && !r->disabled && r->count && ready(c) && c->launcher && c->launcher->apps;
}

/* Is that one there for them, among their own or `all` there are? Then the app it is of,
 * and where it goes. Use exactly the desktop entries this person sees in Apps. No command
 * comes from the saved file. Recheck the destination on acceptance and
 * again when the app finally maps its window. */
static struct qoo_app *offered(struct qoo_cursor *c, int i, bool all,
		struct qoo_output **out, int *desk) {
	struct offer *o = &c->server->reopen->offers[i];
	if (o->launch || !o->place.id[0] || (!mine(o, c->who) &&
			(!all || !c->who->admin || c->who->back_passed))) return NULL;
	*out = destination(c, &o->place, desk);
	struct qoo_app_list *list = c->launcher->apps;
	for (int j = 0; *out && j < list->count; j++) {
		struct qoo_app *app = &list->apps[j];
		if (app_ok(app) && !strcmp(o->place.id, name_of(app))) return app;
	}
	return NULL;
}

/* How many: what they had open themselves and, for an admin, what everybody had. */
int qoo_reopen_count(struct qoo_cursor *cursor) {
	struct qoo_output *out;
	int count = 0, desk;
	for (int i = 0; asks(cursor) && i < cursor->server->reopen->count; i++) {
		count += offered(cursor, i, true, &out, &desk) != NULL;
	}
	return count;
}

static void again(struct qoo_cursor *c, int i, struct qoo_app *app) {
	struct qoo_reopen *r = c->server->reopen;
	struct offer *o = &r->offers[i];
	bool several = false;
	for (int k = 0; k < r->count; k++) {
		several |= k != i && !strcmp(r->offers[k].place.id, o->place.id);
	}
	o->launch = qoo_reopen_start(c, app, several);
	if (!o->launch) o->place.id[0] = '\0';
}

void qoo_reopen_answer(struct qoo_cursor *cursor, bool all) {
	struct qoo_output *out;
	int desk;
	for (int i = 0; asks(cursor) && i < cursor->server->reopen->count; i++) {
		struct qoo_app *app = offered(cursor, i, all, &out, &desk);
		if (app) again(cursor, i, app);
	}
	qoo_panel_update(cursor->server);
}

/* They want to hear no more of it. (What somebody else had open is not an admin's to
 * forget: they are asked themselves when they come.) */
void qoo_reopen_forget(struct qoo_cursor *cursor) {
	struct qoo_output *out;
	int desk;
	for (int i = 0; asks(cursor) && i < cursor->server->reopen->count; i++) {
		struct offer *o = &cursor->server->reopen->offers[i];
		if (offered(cursor, i, true, &out, &desk) && (!o->who || mine(o, cursor->who))) {
			o->place.id[0] = '\0';
		}
	}
	cursor->who->back_passed = true;
	qoo_panel_update(cursor->server);
}

static int by_place(const void *a, const void *b) {
	const struct qoo_back *p = a, *q = b;
	int order = p->at - q->at;
	if (!order) order = q->mine - p->mine;
	if (!order) order = strcmp(p->whose, q->whose);
	if (!order) order = strcmp(p->name, q->name);
	return order ? order : p->offer - q->offer;
}

/* All of it, one desktop after the other: what it is, where it was and whose. */
int qoo_reopen_list(struct qoo_cursor *cursor, struct qoo_back *items, int most) {
	struct qoo_server *server = cursor->server;
	int n = 0;
	for (int i = 0; asks(cursor) && i < server->reopen->count && n < most; i++) {
		struct offer *o = &server->reopen->offers[i];
		struct place *p = &o->place;
		struct qoo_output *out, *other;
		int desk, screen = 0;
		struct qoo_app *app = offered(cursor, i, true, &out, &desk);
		if (!app) continue;
		struct qoo_back *b = &items[n++];
		*b = (struct qoo_back){.offer = i, .name = app->name, .icon = app->icon,
			.mine = mine(o, cursor->who), .plane = qoo_plane_on(out, desk),
			.color = {0.62f, 0.65f, 0.72f}, .box = {p->x, p->y, p->width, p->height},
			.screen = {0, 0, out->box.width, out->box.height}};
		strcpy(b->id, p->id);
		if (p->tile != QOO_TILE_NONE) {
			struct wlr_box area = out->usable;
			area.x -= out->box.x;
			area.y -= out->box.y;
			qoo_tile_box(&area, p->tile, &b->box);
		}
		wl_list_for_each(other, &server->outputs, link) {
			if (other == out) break;
			screen++;
		}
		b->at = screen * QOO_MAX_DESKTOPS + desk;
		char label[80];
		qoo_button_label(out, desk, cursor, label, sizeof(label));
		bool number = label[strspn(label, "0123456789")] == '\0'; // (it has no name)
		snprintf(b->desktop, sizeof(b->desktop), "%s%s", number ? "Desktop " : "", label);
		struct qoo_person *who = whose(server, o);
		if (who) memcpy(b->color, who->color, sizeof(b->color));
		number = !who || who->name[strspn(who->name, "0123456789")] == '\0';
		snprintf(b->whose, sizeof(b->whose), "%s", b->mine ? "You" :
			number ? "Main screen" : who->name);
	}
	qsort(items, n, sizeof(*items), by_place);
	return n;
}

static struct qoo_app *still(struct qoo_cursor *c, const struct qoo_back *item) {
	struct qoo_output *out;
	int desk;
	return asks(c) && item->offer < c->server->reopen->count &&
		!strcmp(c->server->reopen->offers[item->offer].place.id, item->id) ?
		offered(c, item->offer, true, &out, &desk) : NULL;
}

bool qoo_reopen_offers(struct qoo_cursor *cursor, const struct qoo_back *item) {
	return still(cursor, item) != NULL;
}

void qoo_reopen_one(struct qoo_cursor *cursor, const struct qoo_back *item) {
	struct qoo_app *app = still(cursor, item);
	if (app) {
		again(cursor, item->offer, app);
		qoo_panel_update(cursor->server);
	}
}

/* Somebody moves their pointer for the first time since qoo started: they are asked
 * whether to open again what was open. Not an admin about what only others had: those are
 * asked themselves. It is in Apps as well, whatever they say. */
void qoo_reopen_ask(struct qoo_cursor *cursor) {
	struct qoo_reopen *r = cursor->server->reopen;
	if (!r || r->disabled || r->quiet || !r->count || !cursor->who ||
			cursor->who->back_asked || cursor->launcher || !ready(cursor) ||
			!qoo_cursor_live(cursor) || cursor->mode != QOO_MODE_PASSTHROUGH ||
			cursor->buttons_down || qoo_overview_open_on(qoo_cursor_output(cursor))) {
		return;
	}
	for (int i = 0; i < r->count; i++) {
		const struct offer *o = &r->offers[i];
		if (!o->launch && o->place.id[0] && (mine(o, cursor->who) ||
				(!o->who && cursor->who->admin))) {
			cursor->who->back_asked = true;
			qoo_menu_back(cursor, true);
			return;
		}
	}
}

void qoo_reopen_changed(struct qoo_server *server) {
	struct qoo_reopen *r = server->reopen;
	if (!r) return;
	const char *mode = qoo_setting_get(server, "reopen");
	r->disabled = mode && !strcmp(mode, "off");
	r->quiet = mode && !strcmp(mode, "apps");
	if (r->disabled) {
		r->count = 0;
		r->ngone = 0;
		r->last[0] = '\0';
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			w->reopen_id[0] = '\0';
		}
		for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
			server->spawns[i].reopen_id[0] = '\0';
		}
		if (!save(r, "")) wlr_log(WLR_ERROR, "Could not forget the apps to reopen");
		qoo_panel_update(server);
	}
}

static int tick(void *data) {
	struct qoo_reopen *r = data;
	remember(r);
	wl_event_source_timer_update(r->timer, 4000);
	return 0;
}

void qoo_reopen_init(struct qoo_server *server) {
	char base[512], lock[544];
	qoo_settings_path(base, sizeof(base));
	if (!base[0] || strlen(base) == sizeof(base) - 1) {
		return;
	}
	struct qoo_reopen *r = calloc(1, sizeof(*r));
	if (!r) {
		return;
	}
	r->server = server;
	snprintf(r->path, sizeof(r->path), "%s.reopen", base);
	snprintf(lock, sizeof(lock), "%s.lock", r->path);
	for (char *p = base + 1; *p; p++) {
		if (*p == '/') {
			*p = '\0';
			mkdir(base, 0700);
			*p = '/';
		}
	}
	r->lock = open(lock, O_CREAT | O_RDWR | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
	if (r->lock < 0 || flock(r->lock, LOCK_EX | LOCK_NB) ||
			!(r->timer = wl_event_loop_add_timer(server->loop, tick, r))) {
		if (r->lock >= 0) {
			close(r->lock);
		}
		free(r);
		return;
	}
	/* With the lock held, an unfinished write can only be from an earlier run. */
	snprintf(r->tmp, sizeof(r->tmp), "%s.new", r->path);
	unlink(r->tmp);
	server->reopen = r;
	qoo_reopen_changed(server);
	if (!r->disabled && !load(r)) {
		r->count = 0;
		r->last[0] = '\0';
		wlr_log(WLR_ERROR, "Ignoring an invalid file of apps to reopen");
	}
	wl_event_source_timer_update(r->timer, 4000);
}

void qoo_reopen_finish(struct qoo_server *server) {
	struct qoo_reopen *r = server->reopen;
	if (r) {
		remember(r);
		server->reopen = NULL;
		wl_event_source_remove(r->timer);
		close(r->lock);
		free(r);
	}
}
