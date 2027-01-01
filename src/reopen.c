/* Reopen the apps a person chose in the launcher, a window for each that was
 * open, and their terminals. Never save or interpret a command, window title,
 * activation token or claim of ownership. */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include "shell.h"

#define TERMINAL "qoo.terminal"
enum { LIMIT = QOO_SPAWN_TABLE, LINE = 320, FIELD = 66,
	RECORD = LINE + 2 * FIELD * (QOO_MAX_ACCESS + 1) + FIELD };
enum { ABOVE = 1, STICKY = 2, PLANE = 4, DESK_POS = 8 };

struct place {
	/* Only in memory. A group is a single launch here, a source an offer
	 * read at startup (one-based). Neither goes in the old files. */
	uint32_t group, owner;
	int source;
	char tag[129];
	struct qoo_access limits;
	struct qoo_access shared; // what whoever opened it lets others do with it,
	bool plain; // or that they had said nothing, where that is not so of all they open
	bool unsaid; // it had that by itself, though it is not as what they open by now,
	bool boxed; // or as a grey box from their Home
	bool minimized;
	char person[44], screen[64], id[128];
	int desk, x, y, width, height, tile, flags;
	int tile_x, tile_y; // the screenful filled by a tile on an infinite desktop
};

struct offer {
	struct place place;
	uint32_t who; // the person here this time, even if renamed
	uint32_t launch; // accepted, waiting for that app's first window
	uint32_t guess; // matched by name until the app tells us which window
};

/* One whose window went a moment ago. When a machine is turned off the apps may be told
 * before qoo is, and then it was not anybody who closed them. */
struct gone {
	struct place place;
	pid_t splash; // a fixed-size first window went away by itself
	bool placed;
	bool extra;
	uint32_t when;
	uint32_t window, opening; // during shutdown, the window and that particular map
	bool asked; // sent a close request by this exit
};

/* Keep validated views of absent screens by runtime identity. A
 * forgotten name cannot transfer its view to a new person. */
struct away_view {
	struct wl_list link;
	uint32_t who; // zero for the main screen
	char *position;
	char screen[]; // followed by the desktop number, position and zoom
};

struct views {
	struct wl_list away;
	char path[528], tmp[544];
	char *last, *writing;
	pthread_t thread;
	bool ok;
};

/* A tag is a position within an offer, and what was said of that window:
 * that only ever keeps it back from somebody, never gives it to them. There
 * are no commands or titles in this file. The first window uses the offer's
 * own position, so its tag costs no extra place. */
enum { TAG_HEAD = 448, TAG_LINE = RECORD - LINE + TAG_HEAD + 136, TAG_BYTES = 4 + LIMIT * TAG_LINE };
struct companion {
	int offer;
	struct place place;
};

struct qoo_reopen {
	struct views views;
	struct qoo_server *server;
	struct wl_event_source *timer;
	int lock;
	char path[528], tmp[544];
	char tags[544], tags_tmp[560], last_tags[TAG_BYTES];
	struct companion extra[LIMIT];
	int nextra;
	struct offer offers[LIMIT];
	int count;
	struct gone gone[LIMIT]; // the latest at ngone - 1, and round again
	unsigned ngone;
	bool frozen; // gone holds the open windows instead, without an expiry
	struct gone late[LIMIT]; // a close already requested can arrive after cancellation
	unsigned nlate;
	uint32_t cancelled;
	char last[LIMIT * RECORD + 1];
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

/* A home carries the identity from this enrollment, even if the same
 * account joins again after being forgotten. */
static void identify(char key[44], struct qoo_person *who, bool home) {
	if (who->seat) {
		snprintf(key, 44, "c:%u", who->seat);
	} else if (home) {
		snprintf(key, 44, "e:%016" PRIx64, who->enrollment);
	} else if (who->account[0]) {
		snprintf(key, 44, "a:%s", who->account);
	} else {
		snprintf(key, 44, "n:%s", who->name);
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
		p->tile >= 0 && p->tile < QOO_TILE_COUNT && !(p->flags & ~15) &&
		(!(p->flags & DESK_POS) || !(p->flags & (PLANE | STICKY)));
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

static bool resolve(struct qoo_server *server, char *key, uint32_t *person_id, bool home) {
	if (!strncmp(key, "c:", 2)) {
		char *seat = key + 2;
		int n;
		if (seat[0] == '0' || !number(&seat, '\0', &n) || n <= 0) return false;
		struct qoo_person *at;
		wl_list_for_each(at, &server->people, link) {
			if (at->seat == (uint32_t)n) *person_id = at->id;
		}
		return true;
	}
	/* A name that is forgotten and given to somebody new cannot carry
	 * the old offer with it. A signed-in person is known by account. */
	struct qoo_person *who;
	if (home) {
		if (strncmp(key, "e:", 2) || strlen(key + 2) != 16 ||
				strspn(key + 2, "0123456789abcdef") != 16) return false;
		who = qoo_enrolled(server, strtoull(key + 2, NULL, 16));
	} else if (!strncmp(key, "n:", 2)) {
		who = qoo_person_by_name(server, key + 2);
		if (who && who->account[0]) who = NULL;
	} else if (!strncmp(key, "a:", 2)) {
		who = qoo_person_by_account(server, key + 2);
	} else {
		return false;
	}
	*person_id = who ? who->id : 0;
	return true;
}

/* What was said of a window, after its place. The suffix is optional. Ignore individual
 * mistakes, and never transfer a name's restriction to a signed-in namesake. (But what they
 * shared and cannot be read is not shared: it was theirs to keep back.) */
static bool rules(struct qoo_server *server, char *line, struct place *p, bool home) {
	while (line) {
		char *to = strsep(&line, "|");
		/* An optional suffix so older readers of the public file still
		 * recognize every offer and all of its limits. */
		if (!strcmp(to, "minimized")) {
			p->minimized = true;
			continue;
		}
		bool shared = to[0] == '~'; // (said by whoever has opened it)
		if (!strcmp(to, "~")) {
			p->plain = true;
			continue;
		}
		/* (By itself. Neither is in a line where it goes without saying.) */
		if (!strcmp(to, "unsaid") || !strcmp(to, "boxed")) {
			p->unsaid = true;
			p->boxed = to[0] == 'b' && !home;
			continue;
		}
		int level = qoo_level_by_name(strsep(&to, ":") + shared);
		if (home && (!to || level <= QOO_UNSAID)) return false;
		if (shared && (!to || level <= QOO_UNSAID)) {
			level = QOO_NOTHING;
			to = to ? to : "*";
		}
		if (!to || level <= QOO_UNSAID || (level == QOO_ALL && !shared)) continue;
		uint32_t whom = 0;
		if (strcmp(to, "*")) {
			if (!resolve(server, to, &whom, home)) {
				if (home) return false;
				continue;
			}
			if (!whom && to[0] == 'c') {
				unsigned long seat = strtoul(to + 2, NULL, 10);
				if (seat < 1000) whom = qoo_person_at(server, seat)->id;
			}
			if (!whom) continue;
		}
		bool ok = shared ? qoo_access_say(&p->shared, whom, level) :
			qoo_access_limit(&p->limits, whom, level);
		if (!ok && home) return false;
	}
	return true;
}

/* One complete record per line. No part of a bad file makes an offer; a line about
 * somebody who is not known here any more is passed over, and says nothing of the rest. */
static bool parse(struct qoo_server *server, char *line, struct offer *o, bool *known, bool home) {
	*known = true;
	struct place *p = &o->place;
	char *key = strsep(&line, "|"), *screen = strsep(&line, "|");
	if (!screen || !line || strlen(key) >= sizeof(p->person) ||
			!word(screen, sizeof(p->screen)) ||
			!number(&line, '|', &p->desk) || !number(&line, ' ', &p->x) ||
			!number(&line, ' ', &p->y) || !number(&line, ' ', &p->width) ||
			!number(&line, ' ', &p->height) || !number(&line, ' ', &p->tile) ||
			!number(&line, '|', &p->flags)) return false;
	if ((p->flags & DESK_POS) && p->tile != QOO_TILE_NONE &&
			(!number(&line, ' ', &p->tile_x) || !number(&line, '|', &p->tile_y))) return false;
	char *app = strsep(&line, "|");
	if (!word(app, sizeof(p->id))) return false;
	p->desk--; // numbered from one in the file
	strcpy(p->id, app);
	strcpy(p->screen, screen);
	strcpy(p->person, key);
	if (!valid(p)) return false;
	uint32_t id = 0;
	if (qoo_home_name(screen) != home) {
		*known = false;
		return !home; // never take a home offer from the public file
	}
	if (!resolve(server, key, &id, home)) return false;
	if (key[0] != 'c') {
		o->who = id;
		*known = id != 0;
	}
	return !*known || rules(server, line, p, home);
}

static bool read_file(const char *path, char *text, size_t size) {
	int fd = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
	if (fd < 0) return errno == ENOENT;
	struct stat st;
	bool ok = !fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == getuid() &&
		st.st_nlink == 1 && (st.st_mode & 07777) == 0600 && st.st_size > 0 &&
		st.st_size < (off_t)size && read(fd, text, size) == st.st_size;
	close(fd);
	return ok && !memchr(text, 0, st.st_size);
}

static bool load(struct qoo_reopen *r, bool home) {
	if (!home && !read_file(r->path, r->last, sizeof(r->last))) return false;
	const char *at = home ? qoo_homes_records(r->server, false) : r->last;
	int count = r->count;
	while (*at) {
		const char *end = strchr(at, '\n');
		char line[RECORD];
		if (!end || end - at >= RECORD) return false;
		memcpy(line, at, end - at);
		line[end - at] = '\0';
		struct offer o = {0};
		bool known;
		if (!parse(r->server, line, &o, &known, home)) return false;
		if (known) {
			if (count == LIMIT && !home) return false;
			if (count < LIMIT) r->offers[count++] = o;
		}
		at = end + 1;
	}
	r->count = count;
	return true;
}

/* A previous version, or a crash between writes, can leave different
 * generations of the two files. Ignore absent and ambiguous primaries. */
static int primary(struct qoo_reopen *r, const char *person, const char *screen, const char *id) {
	int found = -1;
	for (int i = 0; i < r->count; i++) {
		struct place *p = &r->offers[i].place;
		if (strcmp(person, p->person) || strcmp(screen, p->screen) || strcmp(id, p->id)) continue;
		if (found >= 0) return -1;
		found = i;
	}
	return found;
}

/* Each line ends with a tab and the whole tag. Neither a tab nor a
 * newline is printable ASCII. Split here before interpreting any pipes
 * or spaces, even if the tag itself looks just like an offer. */
static bool load_tags(struct qoo_reopen *r) {
	if (!read_file(r->tags, r->last_tags, sizeof(r->last_tags)) ||
			strncmp(r->last_tags, "v1\n", 3)) return false;
	const char *at = r->last_tags + 3;
	int n = 0;
	while (*at) {
		const char *end = strchr(at, '\n');
		char line[TAG_LINE];
		if (!end || end - at >= TAG_LINE || ++n > LIMIT) return false;
		memcpy(line, at, end - at);
		line[end - at] = '\0';
		at = end + 1;
		char *tag = strchr(line, '\t');
		if (!tag) return false;
		*tag++ = '\0';
		if (!*tag || strlen(tag) > 128) return false;
		for (char *c = tag; *c; c++) if (*c < ' ' || *c > '~') return false;
		char *rest = line, *key = strsep(&rest, "|"), *screen = strsep(&rest, "|");
		char *id = strsep(&rest, "|");
		if (!rest || !*key || strlen(key) >= 44 || !word(screen, 64) ||
				!word(id, 128)) return false;
		int index = primary(r, key, screen, id);
		struct place p = {0};
		bool first = !strcmp(rest, "first");
		if (!first) {
			char *where = strsep(&rest, "|");
			bool minimized;
			if (!rest || !word(where, sizeof(p.screen)) || !number(&rest, ' ', &p.desk) ||
					!number(&rest, ' ', &p.x) || !number(&rest, ' ', &p.y) ||
					!number(&rest, ' ', &p.width) || !number(&rest, ' ', &p.height) ||
					!number(&rest, ' ', &p.tile) || !number(&rest, ' ', &p.flags) ||
					!number(&rest, ' ', &p.tile_x) || !number(&rest, ' ', &p.tile_y) ||
					strspn(rest, "01") != 1 || (rest[1] && rest[1] != '|')) return false;
			minimized = rest[0] == '1';
			/* Not to be made out: then it is only for whoever opened it. */
			if (!rules(r->server, rest[1] ? rest + 2 : NULL, &p, qoo_home_name(screen))) {
				p.shared = (struct qoo_access){.everyone = QOO_NOTHING};
			}
			p.minimized = minimized;
			strcpy(p.screen, where);
			strcpy(p.id, id);
			strcpy(p.person, key);
			if (!valid(&p) || (qoo_home_name(screen) && !qoo_home_name(where))) return false;
		}
		if (index < 0) continue;
		struct place *base = &r->offers[index].place;
		if (!strcmp(base->tag, tag)) return false;
		for (int i = 0; i < r->nextra; i++) {
			if (r->extra[i].offer == index && !strcmp(r->extra[i].place.tag, tag)) return false;
		}
		if (first) {
			if (base->tag[0]) return false;
			strcpy(base->tag, tag);
		} else if (r->count + r->nextra < LIMIT) {
			strcpy(p.tag, tag);
			r->extra[r->nextra++] = (struct companion){index, p};
		}
	}
	return n > 0;
}

/* The view belongs to the desktop. There is one on its screen, and a
 * centre and zoom for each person who has looked at it on their own.
 * Keep them even if Apps is not to offer anything after a restart. */
#define VIEW_BYTES (1024 * 1024)

/* Discover all screens before copying a profile. Two new connectors
 * or two absent profiles are ambiguous. Exact names always win. */
struct replacement {
	struct qoo_output *out;
	char from[64];
};

static void consider(struct replacement *copy, const char *name) {
	if (!copy->out || !name || !*name || qoo_home_name(name)) return;
	struct qoo_output *known = qoo_output_by_name(copy->out->server, name);
	if (known == copy->out) copy->out = NULL;
	else if (!known) {
		if (!word(name, sizeof(copy->from)) || (copy->from[0] && strcmp(copy->from, name))) {
			copy->out = NULL;
		} else strcpy(copy->from, name);
	}
}

static struct replacement replacement(struct qoo_server *server) {
	struct replacement copy = {.out = qoo_output_at(server, 0, 0)};
	if (!copy.out || !word(copy.out->wlr_output->name, 64)) return (struct replacement){0};
	struct qoo_output *out;
	wl_list_for_each(out, &server->outputs, link) {
		if (out == copy.out || wlr_box_empty(&out->box)) continue;
		bool known = false;
		for (int i = 0; i < server->nkv; i++) {
			const char *name = qoo_desktop_setting_screen(server->kv[i].key);
			if (name && !strcmp(name, out->wlr_output->name)) known = true;
		}
		if (!known) return (struct replacement){0};
	}
	for (int i = 0; copy.out && i < server->nkv; i++) {
		consider(&copy, qoo_desktop_setting_screen(server->kv[i].key));
	}
	return copy;
}

static bool view_line(struct qoo_reopen *r, char *line, const char *original, size_t length,
		struct replacement *copy, bool apply) {
	struct qoo_server *server = r->server;
	bool home = !copy;
	char *key = strsep(&line, "|"), *screen = strsep(&line, "|");
	int desk;
	if (!word(screen, 64) || !line || strlen(key) >= 44 ||
			!number(&line, '|', &desk) || desk < 1 || desk > QOO_MAX_DESKTOPS) return false;
	if (qoo_home_name(screen) != home) return !home;
	char *sx = strsep(&line, " "), *sy = strsep(&line, " "), *sz = strsep(&line, " ");
	double x, y, zoom;
	bool main = !strcmp(key, "main");
	uint32_t id = 0;
	if (!sy || !sz || !qoo_number(sx, &x) || !qoo_number(sy, &y) ||
			!qoo_number(sz, &zoom) || zoom < ZOOM_LEAST || zoom > ZOOM_MOST ||
			(line && (main || strcmp(line, "1"))) ||
			(!main && !resolve(server, key, &id, home))) return false;
	if (!apply) {
		if (!home) consider(copy, screen);
		return true;
	}
	struct qoo_output *out = qoo_place_by_name(server, screen);
	if (!out && !home && (main || id)) {
		const char *row = original + strlen(key) + 1;
		size_t size = length - (row - original);
		struct away_view *v = malloc(sizeof(*v) + size + 1);
		if (!v) return false;
		v->who = id;
		memcpy(v->screen, row, size);
		v->screen[size] = '\0';
		v->position = v->screen + strlen(screen);
		*v->position++ = '\0';
		wl_list_insert(r->views.away.prev, &v->link);
		if (copy->out && !strcmp(screen, copy->from)) out = copy->out;
	}
	if (!out) return true;
	int d = qoo_ordinary_desktop(out, desk - 1);
	if (!qoo_plane_on(out, d) || qoo_ordinary_number(out, d) != desk - 1) return true;
	if (main) {
		struct qoo_plane_state *p = &out->planes[d];
		p->x = round(x);
		p->y = round(y);
		p->rest_x = zoom == 1 ? 0 : x - p->x;
		p->rest_y = zoom == 1 ? 0 : y - p->y;
		p->zoom = zoom;
	} else if (person(qoo_person_by_id(server, id))) {
		struct own_view *v = qoo_plane_own(out, d, id, true);
		if (v) *v = (struct own_view){.who = id, .fitted = line != NULL,
			.x = x, .y = y, .zoom = zoom};
	}
	return true;
}

/* No replacement for a home, even if the monitor has never been here. */
static bool apply_views(struct qoo_reopen *r, const char *text, struct replacement *copy) {
	/* Check the whole file before moving even one desktop. */
	for (int pass = 0; pass < 2; pass++) {
		if (pass && copy && copy->out && copy->from[0]) {
			qoo_copy_desktop_settings(copy->out, copy->from);
			qoo_panel_update(r->server);
		}
		for (const char *at = text; *at; ) {
			const char *end = strchr(at, '\n');
			char line[LINE];
			if (!end || end - at >= LINE) return false;
			memcpy(line, at, end - at);
			line[end - at] = '\0';
			if (!view_line(r, line, at, end - at, copy, pass != 0)) return false;
			at = end + 1;
		}
	}
	return true;
}

static bool load_views(struct qoo_reopen *r) {
	struct views *v = &r->views;
	wl_list_init(&v->away);
	if (!apply_views(r, qoo_homes_records(r->server, true), NULL)) {
		wlr_log(WLR_ERROR, "Ignoring invalid home views");
	}
	char *text = calloc(1, VIEW_BYTES);
	if (!text) return false;
	struct replacement copy = replacement(r->server);
	bool ok = read_file(v->path, text, VIEW_BYTES) && apply_views(r, text, &copy);
	if (ok && *text) {
		v->last = strdup(text);
		struct qoo_output *out;
		wl_list_for_each(out, &r->server->outputs, link) qoo_plane_sync(out);
		qoo_panel_update(r->server);
	}
	free(text);
	return ok;
}

/* Only the writer touches the file while the session runs. Its snapshot
 * has no pointers to screens, windows or people. */
static void *write_views(void *data) {
	struct views *v = data;
	v->ok = qoo_save_state(v->path, v->tmp, v->writing);
	return NULL;
}

/* A window can be much further away than a view command accepts. Leave
 * out just that view if it cannot be read back. */
static bool in_range(double x, double y, double zoom) {
	return fabs(x) <= 1e6 && fabs(y) <= 1e6 && zoom >= ZOOM_LEAST && zoom <= ZOOM_MOST;
}

static char *views_text(struct qoo_server *server, bool home) {
	char *text = NULL;
	size_t len;
	FILE *file = open_memstream(&text, &len);
	if (!file) return NULL;
	struct qoo_output *out;
	struct wl_list *places = home ? &server->homes : &server->outputs;
	wl_list_for_each(out, places, link) {
		const char *screen = out->wlr_output->name;
		if (!word(screen, 64) || qoo_home_name(screen) != home) continue;
		for (int d = 0; d < out->ndesktops; d++) {
			const struct qoo_plane_state *p = &out->planes[d];
			if (!p->on) continue;
			int n = qoo_ordinary_number(out, d) + 1;
			double x = p->x + p->rest_x, y = p->y + p->rest_y;
			if ((x || y || p->zoom != 1) && in_range(x, y, p->zoom)) {
				fprintf(file, "main|%s|%d|%.17g %.17g %.17g\n", screen, n, x, y, p->zoom);
			}
			for (int i = 0; i < QOO_PEOPLE_SLOTS; i++) {
				const struct own_view *own = &p->own[i];
				if (!own->who || !in_range(own->x, own->y, own->zoom)) continue;
				struct qoo_person *who = qoo_person_by_id(server, own->who);
				if (!person(who)) continue;
				char key[44];
				identify(key, who, home);
				fprintf(file, "%s|%s|%d|%.17g %.17g %.17g%s\n", key, screen, n,
					own->x, own->y, own->zoom, own->fitted ? " 1" : "");
			}
		}
	}
	struct away_view *v;
	wl_list_for_each(v, &server->reopen->views.away, link) {
		if (home) break;
		if (qoo_output_by_name(server, v->screen)) continue; // plugged in again
		char key[44] = "main";
		if (v->who) {
			struct qoo_person *who = qoo_person_by_id(server, v->who);
			if (!person(who)) continue;
			identify(key, who, false);
		}
		fprintf(file, "%s|%s|%s\n", key, v->screen, v->position);
	}
	bool ok = !ferror(file);
	if (fclose(file) || !ok || len >= VIEW_BYTES) {
		free(text);
		return NULL;
	}
	return text;
}

static bool remember_views(struct qoo_reopen *r, bool ending) {
	struct views *v = &r->views;
	if (v->writing) {
		if (ending) pthread_join(v->thread, NULL);
		else if (pthread_tryjoin_np(v->thread, NULL)) return true;
		if (v->ok) {
			free(v->last);
			v->last = v->writing;
		} else {
			free(v->writing);
			wlr_log(WLR_ERROR, "Could not save desktop views");
		}
		v->writing = NULL;
	}
	char *homes = views_text(r->server, true);
	bool ok = homes && qoo_homes_update(r->server, true, homes, !ending);
	free(homes);
	char *text = views_text(r->server, false);
	if (!text) return false;
	if (!strcmp(text, v->last ? v->last : "")) {
		free(text);
		return ok;
	}
	if (ending) {
		if (qoo_save_state(v->path, v->tmp, text)) {
			free(v->last);
			v->last = text;
			return ok;
		}
		wlr_log(WLR_ERROR, "Could not save desktop views");
	} else {
		v->writing = text;
		if (!pthread_create(&v->thread, NULL, write_views, v)) return ok;
		v->writing = NULL;
		wlr_log(WLR_ERROR, "Could not start saving desktop views");
	}
	free(text);
	return false;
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
		!w->started_by[0] && !w->widget && !w->cseat->widget;
}

/* Whose it is, and where it is, if it is to be remembered. */
static bool describe(struct qoo_toplevel *w, struct place *p) {
	if (!w->reopen_id[0] || !ordinary(w)) return false;
	struct qoo_person *who = qoo_person_by_id(w->server, w->opened_by);
	struct qoo_output *out = w->output;
	if (!person(who) || !out || !word(out->wlr_output->name, sizeof(p->screen)) ||
			!qoo_has(qoo_level_of(who, w, NULL), QOO_USE)) return false;
	struct wlr_box box;
	qoo_toplevel_floating_box(w, &box);
	qoo_home_original(w, &box.x, &box.y);
	*p = (struct place){
		.group = w->reopen_group, .owner = w->opened_by,
		.desk = qoo_ordinary_number(out, w->desktop),
		.x = box.x - out->box.x, .y = box.y - out->box.y,
		.width = box.width, .height = box.height, .tile = w->tile,
		.flags = (w->on_top ? ABOVE : 0) | (w->sticky ? STICKY : 0),
		.minimized = w->minimized,
	};
	int desk = qoo_ordinary_desktop(out, p->desk);
	if (!out->home && w->home.screen[0]) {
		/* Its own desktop, even if the temporary screen had to bring it into view. */
		p->desk = w->home.desktop;
		p->x = w->home.x;
		p->y = w->home.y;
		/* Freed just before we quit, the app may still be drawing at tile size.
		 * Fitting that much on the screen would push it out of its place. */
		const struct wlr_xdg_toplevel_state *state = &w->xdg_toplevel->current;
		if (w->home.tile != QOO_TILE_NONE && w->tile == QOO_TILE_NONE &&
				!w->fullscreen && (state->tiled || state->maximized)) {
			p->width = w->home.saved.width;
			p->height = w->home.saved.height;
		}
		if (w->home.plane && !w->sticky) {
			p->flags |= DESK_POS;
			p->tile_x = w->home.tile_x;
			p->tile_y = w->home.tile_y;
		}
	} else if (!w->sticky && qoo_plane_on(out, desk)) {
		/* Panning moves the nodes by whole points. The fraction and
		 * the zoom are only for drawing, never for placing a window. */
		const struct qoo_plane_state *view = &out->planes[desk];
		p->flags |= DESK_POS;
		p->x += (int)view->x;
		p->y += (int)view->y;
		p->tile_x = w->tile_x - out->box.x + (int)view->x;
		p->tile_y = w->tile_y - out->box.y + (int)view->y;
	}
	snprintf(p->screen, sizeof(p->screen), "%s", !out->home && w->home.screen[0] ?
		w->home.screen : out->wlr_output->name);
	if (qoo_home_name(p->screen) != (out->home != 0)) return false;
	qoo_window_limits(w, &p->limits);
	p->shared = w->shared;
	/* (Where it is not as all that they open now, that has to be said.) */
	p->plain = qoo_access_none(&w->shared) && !qoo_access_none(&who->gives);
	p->unsaid = qoo_window_older(w);
	p->boxed = w->boxed;
	identify(p->person, who, out->home != 0);
	strcpy(p->id, w->reopen_id);
	if (p->group) strcpy(p->tag, w->reopen_tag);
	return valid(p);
}

static bool fixed_size(struct qoo_toplevel *w) {
	const struct wlr_xdg_toplevel_state *size = &w->xdg_toplevel->current;
	return size->min_width && size->min_width == size->max_width &&
		size->min_height && size->min_height == size->max_height;
}

static bool after_splash(struct qoo_toplevel *w, struct qoo_cursor *c, struct gone *gone);

static struct gone *after_cancel(struct qoo_toplevel *w);
static bool recover(struct qoo_reopen *r, struct gone *g);

void qoo_reopen_gone(struct qoo_toplevel *w) {
	struct qoo_reopen *r = w->server->reopen;
	struct gone gone = {.when = qoo_now_msec(), .extra = w->reopen_extra};
	struct gone *late = after_cancel(w);
	if (r && !r->disabled && describe(w, &gone.place)) {
		/* Closing the first window must not strand the others. Keep one
		 * launch, with the surviving window's own ordinary offer. */
		if (!gone.extra && w->reopen_group) {
			struct qoo_toplevel *next;
			wl_list_for_each(next, &w->server->toplevels, link) {
				if (next->reopen_extra && next->reopen_group == w->reopen_group &&
						next->opened_by == w->opened_by && ordinary(next)) {
					next->reopen_extra = false;
					gone.extra = true;
					break;
				}
			}
		}
		if (r->frozen) return;
		/* The unmap handler updates the panel after taking this window
		 * out of the list. Never also count this as a recent closure. */
		if (late && late->asked && (gone.extra || recover(r, late))) return;
		if (!gone.extra && w->reopen_group && !w->reopen_tag[0] && !w->closing && fixed_size(w) &&
				(!w->cseat->acted_by || (int32_t)(w->cseat->acted_at - w->mapped_at) < 0)) {
			gone.splash = w->cseat->pid;
			gone.placed = w->reopened != 0;
			/* Sometimes the editor is already behind the splash. */
			struct qoo_toplevel *next;
			wl_list_for_each_reverse(next, &w->server->toplevels, link) {
				if ((int32_t)(next->opening - w->opening) <= 0 || !ordinary(next)) continue;
				if (after_splash(next, qoo_cseat_owner_cursor(next->cseat, true), &gone)) return;
			}
		}
		r->gone[r->ngone++ % LIMIT] = gone;
	}
}

/* "|see:n:Alex|nothing:*", each with that before it. False: there is no room. */
static bool write_said(struct qoo_server *server, const struct qoo_access *access,
		bool home, const char *before, char *text, size_t *used) {
	for (int j = -1; j < QOO_MAX_ACCESS; j++) {
		char key[44] = "*";
		enum qoo_level level = access->everyone;
		if (j >= 0) {
			if (!access->of[j].who) continue;
			struct qoo_person *who = qoo_person_by_id(server, access->of[j].who);
			if (!who || (!who->stays && !who->seat) || who->agent || who->outside) continue;
			identify(key, who, home);
			level = access->of[j].level;
		}
		if (!level) continue;
		int len = snprintf(text + *used, FIELD, "|%s%s:%s", before, qoo_level_name(level), key);
		if (len < 0 || len >= FIELD) return false;
		*used += len;
	}
	return true;
}

static void add(struct place *places, int *n, const struct place *p) {
	static bool said;
	if (*n < LIMIT) {
		places[(*n)++] = *p;
	} else if (!said) {
		said = true;
		wlr_log(WLR_ERROR, "More than %d windows are open: not all of them will be offered "
			"again after a restart", LIMIT);
	}
}

static bool write_offers(struct qoo_reopen *r, struct place *places, int n, bool home, bool later) {
	char text[sizeof(r->last)];
	text[0] = '\0';
	size_t used = 0;
	for (int i = 0; i < n; i++) {
		struct place *p = &places[i];
		if (qoo_home_name(p->screen) != home) continue;
		char tile[32] = "";
		if ((p->flags & DESK_POS) && p->tile != QOO_TILE_NONE) {
			snprintf(tile, sizeof(tile), "|%d %d", p->tile_x, p->tile_y);
		}
		int len = snprintf(text + used, LINE, "%s|%s|%d|%d %d %d %d %d %d%s|%s%s",
			p->person, p->screen, p->desk + 1, p->x, p->y, p->width, p->height,
			p->tile, p->flags, tile, p->id, p->minimized ? "|minimized" : "");
		if (len < 0 || len >= LINE) return false;
		used += len;
		if (!write_said(r->server, &p->limits, home, "", text, &used) ||
				!write_said(r->server, &p->shared, home, "~", text, &used)) return false;
		if (p->plain) used += snprintf(text + used, FIELD, "|~");
		if (p->boxed || p->unsaid) {
			used += snprintf(text + used, FIELD, p->boxed ? "|boxed" : "|unsaid");
		}
		text[used++] = '\n';
		text[used] = '\0';
	}
	if (home) {
		return qoo_homes_update(r->server, false, text, later);
	} else if (strcmp(text, r->last)) {
		if (qoo_save_state(r->path, r->tmp, text)) strcpy(r->last, text);
		else {
			wlr_log(WLR_ERROR, "Could not save the apps to reopen");
			return false;
		}
	}
	return true;
}

/* Write tags last, after all primary offers have had their turn. Keep
 * each launch together even when its apps have separate Wayland clients. */
static bool write_tags(struct qoo_reopen *r, struct place *places, int n) {
	struct place extra[LIMIT];
	int count = 0;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &r->server->toplevels, link) {
		if (r->frozen || n + count >= LIMIT) break;
		if (w->reopen_extra && describe(w, &extra[count])) count++;
	}
	uint32_t now = qoo_now_msec();
	for (unsigned i = 1; n + count < LIMIT && i <= LIMIT && i <= r->ngone; i++) {
		struct gone *g = &r->gone[(r->ngone - i) % LIMIT];
		if (g->extra && g->place.id[0] && (r->frozen || now - g->when < gone_ms())) {
			extra[count++] = g->place;
		}
	}
	for (int i = 0; i < r->nextra && n + count < LIMIT; i++) {
		struct companion *c = &r->extra[i];
		if (!r->offers[c->offer].place.id[0] || !c->place.tag[0]) continue;
		extra[count] = c->place;
		extra[count++].source = c->offer + 1;
	}
	qsort(extra, count, sizeof(*extra), compare);
	char text[TAG_BYTES];
	strcpy(text, "v1\n");
	size_t used = 3;
	for (int i = 0; i < n; i++) {
		struct place *base = &places[i];
		if (!base->group && !base->source) continue;
		for (int j = -1; j < count; j++) {
			struct place *p = j < 0 ? base : &extra[j];
			if (!p->tag[0] || p->group != base->group || p->source != base->source ||
					p->owner != base->owner || (qoo_home_name(base->screen) && !qoo_home_name(p->screen))) continue;
			if (j >= 0 && !strcmp(base->tag, p->tag)) continue;
			bool duplicate = false;
			for (int k = 0; k < j; k++) {
				if (extra[k].group == base->group && extra[k].source == base->source &&
						!strcmp(extra[k].tag, p->tag)) duplicate = true;
			}
			if (duplicate) continue;
			char position[192] = "first";
			if (j >= 0) {
				snprintf(position, sizeof(position), "%s|%d %d %d %d %d %d %d %d %d %d",
					p->screen, p->desk, p->x, p->y, p->width, p->height, p->tile, p->flags,
					p->tile_x, p->tile_y, p->minimized);
			}
			if (sizeof(text) - used < TAG_LINE) return false;
			bool home = qoo_home_name(base->screen);
			used += snprintf(text + used, TAG_HEAD, "%s|%s|%s|%s",
				base->person, base->screen, base->id, position);
			if (j >= 0 && (!write_said(r->server, &p->limits, home, "", text, &used) ||
					!write_said(r->server, &p->shared, home, "~", text, &used))) return false;
			used += snprintf(text + used, sizeof(p->tag) + 2, "\t%s\n", p->tag);
		}
	}
	if (used == 3) text[0] = '\0';
	if (!strcmp(text, r->last_tags)) return true;
	if (qoo_save_state(r->tags, r->tags_tmp, text)) {
		strcpy(r->last_tags, text);
		return true;
	} else {
		wlr_log(WLR_ERROR, "Could not save window places");
		if (qoo_save_state(r->tags, r->tags_tmp, "")) r->last_tags[0] = '\0';
		return false;
	}
}

/* A change to sharing can affect every window at once. Keep the frozen
 * geometry, except across a move into or out of a Home. Never retain a
 * window which the original opener can no longer use. */
static void refresh(struct qoo_reopen *r, struct gone *g) {
	struct place *p = &g->place, now;
	struct qoo_toplevel *w = qoo_toplevel_by_id(r->server, g->window);
	if (!w || !w->mapped || !p->id[0]) return;
	if (w->opened_by != p->owner || !describe(w, &now)) {
		p->id[0] = '\0';
	} else if (strcmp(now.screen, p->screen) &&
			(qoo_home_name(now.screen) || qoo_home_name(p->screen))) {
		*p = now;
	} else {
		p->limits = now.limits;
		p->shared = now.shared;
		p->plain = now.plain;
		p->unsaid = now.unsaid;
		p->boxed = now.boxed;
		strcpy(p->person, now.person);
	}
}

/* Keep unanswered offers alongside what is open now. A person need not
 * be connected, or have a cursor, for their apps to be remembered. */
static bool remember(struct qoo_reopen *r, bool access_changed) {
	/* Leave the last snapshot alone while locked, except when an
	 * explicit change of rights would leave an older offer too open. */
	if (r->disabled || (r->server->locked && !access_changed)) return true;
	struct place places[LIMIT];
	int n = 0;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &r->server->toplevels, link) {
		if (r->frozen) break;
		struct place p;
		if (!w->reopen_extra && describe(w, &p)) add(places, &n, &p);
	}
	uint32_t now = qoo_now_msec(), keep = gone_ms();
	for (unsigned i = 1; i <= LIMIT && i <= r->ngone; i++) {
		struct gone *gone = &r->gone[(r->ngone - i) % LIMIT];
		if (r->frozen && access_changed) refresh(r, gone);
		if (!gone->extra && gone->place.id[0] && (r->frozen || now - gone->when < keep)) {
			add(places, &n, &gone->place);
		}
	}
	/* If the list fills, keep live apps ahead of old offers. */
	for (int i = 0; i < r->count; i++) {
		struct offer *o = &r->offers[i];
		if (o->guess || !o->place.id[0]) continue; // a launch alone is still waiting
		if (o->who) {
			struct qoo_person *who = qoo_person_by_id(r->server, o->who);
			if (!person(who)) continue;
			identify(o->place.person, who, qoo_home_name(o->place.screen));
		}
		o->place.source = i + 1;
		add(places, &n, &o->place);
	}
	/* Raising a window alone should not rewrite the file. */
	qsort(places, n, sizeof(places[0]), compare);
	bool ok = write_offers(r, places, n, false, !access_changed);
	ok = write_offers(r, places, n, true, !access_changed) && ok;
	return ok && write_tags(r, places, n);
}

/* Commit a change with the place, before publishing it or replying to
 * the caller. If the write failed, leave no older, more open offer. */
void qoo_reopen_access_changed(struct qoo_toplevel *w) {
	struct qoo_reopen *r = w->server->reopen;
	if (!r || !w->reopen_id[0] || remember(r, true)) return;
	if (qoo_save_state(r->tags, r->tags_tmp, "")) r->last_tags[0] = '\0';
	if (qoo_save_state(r->path, r->tmp, "")) r->last[0] = '\0';
	else wlr_log(WLR_ERROR, "Could not remove the old offers to reopen");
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

/* That screen, unless it is unplugged or switched off. */
static struct qoo_output *here(struct qoo_server *server, const char *screen) {
	struct qoo_output *out = qoo_place_by_name(server, screen);
	return out && !wlr_box_empty(&out->box) ? out : NULL;
}

static bool available(struct qoo_output *out, int d, struct qoo_person *who) {
	return qoo_desktop_open_to_person(out, d, who) &&
		qoo_may_open_on(who, out, d);
}

static bool usable(struct qoo_output *out, int d, struct qoo_person *who,
		struct qoo_person *owner) {
	return available(out, d, who) && (!owner || owner == who || available(out, d, owner));
}

static struct qoo_output *destination(struct qoo_person *who, struct qoo_output *fence,
		const struct offer *o, int *desk) {
	const struct place *p = &o->place;
	struct qoo_output *out = here(who->server, p->screen);
	bool away = !out;
	if (qoo_home_name(p->screen) && (!out || !out->home)) return NULL;
	if (away) out = qoo_output_at(who->server, 0, 0);
	if (!out || (fence && fence != out) || wlr_box_empty(&out->box) ||
			wlr_box_empty(&out->usable)) return NULL;
	struct qoo_person *owner = away ? whose(who->server, o) : NULL;
	*desk = qoo_ordinary_desktop(out, p->desk);
	if (qoo_ordinary_number(out, *desk) != p->desk || !usable(out, *desk, who, owner)) {
		if (!away) return NULL;
		for (*desk = 0; *desk < out->ndesktops; (*desk)++) {
			if (!out->desktop_owner[*desk] && usable(out, *desk, who, owner)) break;
		}
		if (*desk == out->ndesktops) return NULL;
	}
	if (p->flags & STICKY) {
		for (int i = 0; i < out->ndesktops; i++) {
			if (!usable(out, i, who, owner)) return NULL;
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

/* A pending window follows the same desktop as an open one. On a change
 * of desktop, keep its position on screen, accounting for both pans.
 * The numbers in a place do not include full-screen desktops. */
static void change_places(struct qoo_output *out, int index, int by,
		const struct qoo_plane_state *from, const struct qoo_plane_state *to) {
	struct qoo_reopen *r = out->server->reopen;
	if (!r || r->disabled) return;
	int desk = qoo_ordinary_number(out, index);
	struct place *moved[3 * LIMIT];
	int n = 0;
	struct wlr_box room = out->usable, all = {0};
	room.x -= out->box.x;
	room.y -= out->box.y;
	uint32_t now = qoo_now_msec(), keep = gone_ms();
	for (int i = 0; i < r->count + r->nextra + LIMIT; i++) {
		struct place *p;
		if (i < r->count) {
			p = &r->offers[i].place;
		} else if (i < r->count + r->nextra) {
			p = &r->extra[i - r->count].place;
		} else {
			struct gone *gone = &r->gone[i - r->count - r->nextra];
			if (r->frozen || now - gone->when >= keep) continue;
			p = &gone->place;
		}
		if (!p->id[0] || p->desk < desk || strcmp(p->screen, out->wlr_output->name)) continue;
		if (by > 0 || p->desk > desk) {
			if (p->desk + by < QOO_MAX_DESKTOPS) p->desk += by;
			continue;
		}
		if (by < 0 && desk) p->desk--;
		if ((p->flags & STICKY) || (!from && (p->flags & DESK_POS))) continue;
		if (from && (p->flags & DESK_POS)) {
			p->x -= (int)from->x;
			p->y -= (int)from->y;
			p->tile_x -= (int)from->x;
			p->tile_y -= (int)from->y;
		} else {
			p->tile_x = room.x;
			p->tile_y = room.y;
		}
		p->flags &= ~(DESK_POS | PLANE);
		if (to && to->on) {
			p->flags |= DESK_POS;
			p->x += (int)to->x;
			p->y += (int)to->y;
			p->tile_x += (int)to->x;
			p->tile_y += (int)to->y;
		} else if (from && from->on && p->tile == QOO_TILE_NONE) {
			/* Bring the group into the available space in the same order. */
			if (!n) all = (struct wlr_box){p->x, p->y, p->width, p->height};
			int right = fmax(all.x + all.width, p->x + p->width);
			int bottom = fmax(all.y + all.height, p->y + p->height);
			all.x = fmin(all.x, p->x);
			all.y = fmin(all.y, p->y);
			all.width = right - all.x;
			all.height = bottom - all.y;
			moved[n++] = p;
		}
	}
	for (int i = 0; i < n; i++) {
		struct place *p = moved[i];
		struct wlr_box b = {p->x, p->y, p->width, p->height};
		qoo_plane_bring_in(&b, &all, &room);
		p->x = fit(b.x, room.x, room.width, &p->width);
		p->y = fit(b.y, room.y, room.height, &p->height);
	}
}

void qoo_reopen_renumber(struct qoo_output *out, int index, int by) {
	int desk = qoo_ordinary_number(out, index);
	int target = qoo_ordinary_desktop(out, desk ? desk - 1 : 1);
	change_places(out, index, by, &out->planes[index], &out->planes[target]);
}

void qoo_reopen_plane(struct qoo_output *out, int desktop, bool on) {
	struct qoo_plane_state *view = &out->planes[desktop];
	change_places(out, desktop, 0, on ? NULL : view, on ? view : NULL);
}

static bool place_window(struct qoo_toplevel *w, struct qoo_person *who,
		struct qoo_output *fence, const struct offer *o) {
	const struct place *p = &o->place;
	int desk;
	struct qoo_output *out = destination(who, fence, o, &desk);
	if (!out || w->fullscreen) {
		return false;
	}
	struct wlr_box b = {out->box.x + p->x, out->box.y + p->y, p->width, p->height};
	bool on_plane = qoo_plane_on(out, desk);
	bool absolute = on_plane && (p->flags & DESK_POS);
	if (absolute) {
		b.x -= (int)out->planes[desk].x;
		b.y -= (int)out->planes[desk].y;
	} else if (!on_plane || !(p->flags & PLANE)) {
		/* Old flag 4 already held the node position on an infinite desktop. */
		b.x = fit(b.x, out->usable.x, out->usable.width, &b.width);
		b.y = fit(b.y, out->usable.y, out->usable.height, &b.height);
	}
	/* (Not a grey box for having started at Home: it is shared as it was.) */
	qoo_toplevel_send_out(w, out, qoo_output_front(out), false);
	qoo_toplevel_send_to_desktop(w, desk);
	qoo_toplevel_set_sticky(w, p->flags & STICKY);
	qoo_toplevel_set_frame_box(w, &b);
	qoo_toplevel_set_tile(w, p->tile);
	if (absolute && w->tile != QOO_TILE_NONE) {
		w->tile_x = out->box.x + p->tile_x - (int)out->planes[desk].x;
		w->tile_y = out->box.y + p->tile_y - (int)out->planes[desk].y;
		qoo_toplevel_refit(w);
	}
	qoo_toplevel_set_on_top(w, p->flags & ABOVE);
	if (p->minimized) {
		/* Release any focus from a late match without ever playing the
		 * animation of the window shrinking into the panel. */
		qoo_toplevel_set_minimized(w, true);
		qoo_effect_drop(w);
	}
	qoo_toplevel_update_visibility(w);
	return true;
}

/* What it is called in the file: its desktop entry, but for the terminal, which is
 * whatever the settings say. */
static const char *name_of(const struct qoo_app *app) {
	return qoo_app_key(app);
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

/* Both start from home. If there is no terminal at all, that is said. */
static pid_t in_terminal(struct qoo_cursor *cursor, const char *command, const char *names) {
	char *line = qoo_terminal_run(cursor->server, cursor, command);
	pid_t pid = line ? qoo_spawn_app(cursor->server, cursor, line, names) : -1;
	if (!line) {
		qoo_notify_show(cursor->server, cursor, "There is no terminal here",
			"Install one, such as Ghostty or foot. qoo opens it from then on.");
	}
	free(line);
	return pid;
}

static uint32_t open_terminal(struct qoo_cursor *cursor) {
	return started(cursor, in_terminal(cursor, NULL, ""), TERMINAL);
}

void qoo_reopen_terminal(struct qoo_cursor *cursor) {
	open_terminal(cursor);
}

uint32_t qoo_reopen_start(struct qoo_cursor *cursor, const struct qoo_app *app, bool several) {
	struct qoo_server *server = cursor->server;
	pid_t pid;
	if (!app->id && app->builtin == QOO_APP_NORMAL) {
		return open_terminal(cursor);
	} else if (app->terminal) {
		pid = in_terminal(cursor, app->exec, app->id);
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

static bool mine(const struct offer *o, struct qoo_person *who) {
	return o->who ? o->who == who->id :
		who->seat && strtoul(o->place.person + 2, NULL, 10) == who->seat;
}

static struct offer *for_launch(struct qoo_reopen *r, struct qoo_launch *l) {
	for (int i = 0; i < r->count; i++) {
		struct offer *o = &r->offers[i];
		if (o->launch == l->number && !strcmp(o->place.id, l->reopen_id)) return o;
	}
	return NULL;
}

/* An app can appear after the cursor has gone elsewhere or its holder
 * has left. Start its first window in the home, before checking again
 * whether to restore the rest of its place. */
struct qoo_output *qoo_reopen_home(struct qoo_server *server, struct qoo_launch *launch) {
	if (!server->reopen || !launch || !launch->reopen_id[0]) return NULL;
	struct offer *o = for_launch(server->reopen, launch);
	if (!o || !qoo_home_name(o->place.screen)) return NULL;
	return here(server, o->place.screen);
}

/* Once a launch expires, Apps can offer it again. Keep its number so
 * qoo_reopen_ask does not bring the card up again on its own. */
static bool waiting(struct qoo_reopen *r, const struct offer *o) {
	if (!o->launch) return false;
	if (o->guess) return true; // already placed
	struct qoo_launch *l = qoo_launch_by_number(r->server, o->launch);
	return l && qoo_now_msec() - l->time <= QOO_REOPEN_MS;
}

static struct offer *by_hand(struct qoo_reopen *r, struct qoo_launch *l) {
	struct qoo_person *starter = qoo_person_by_id(r->server, l->reopen_person);
	if (!starter || !l->reopen_id[0]) return NULL;
	struct qoo_cursor *c = qoo_cursor_by_id(r->server, l->cursor_id);
	struct qoo_output *at = NULL;
	if (c) qoo_cursor_desktop(c, &at);
	for (int i = 0; i < r->count; i++) {
		struct offer *o = &r->offers[i];
		if ((at && at->home) || qoo_home_name(o->place.screen)) {
			if (!at || strcmp(o->place.screen, at->wlr_output->name)) continue;
		}
		if (!waiting(r, o) && mine(o, starter) && !strcmp(o->place.id, l->reopen_id)) return o;
	}
	return NULL;
}

/* What they had said of it themselves, or that it was nothing. */
static void shared_again(struct qoo_toplevel *w, const struct place *p) {
	if (p->boxed || p->unsaid) qoo_window_share_unsaid(w, &p->shared, p->boxed);
	else if (p->plain || !qoo_access_none(&p->shared)) qoo_window_share_like(w, &p->shared);
}

static enum qoo_level common(const struct qoo_access *a, const struct qoo_access *b, uint32_t who) {
	enum qoo_level x = qoo_access_said(a, who), y = qoo_access_said(b, who);
	x = x ? x : a->everyone;
	y = y ? y : b->everyone;
	/* (Closing what others opened is something that is given: it is not so in general.) */
	return x && y ? x & y : x ? x : y & ~(QOO_CLOSE & ~QOO_SEE);
}

/* It was said of one window, and this is another of the same launch. What was kept back
 * there is kept back here as well, but nothing is given that its opener does not give of
 * all they open: nobody has said that this one may be seen. */
static void shared_less(struct qoo_toplevel *w, const struct place *p) {
	const struct qoo_access *of[] = {&w->shared, &p->shared};
	struct qoo_access both = {.everyone = common(of[0], of[1], 0)};
	if (!w->shared.everyone && qoo_has(both.everyone, QOO_USE | QOO_MOVE)) {
		both.everyone = QOO_UNSAID; // (that keeps back nothing)
	}
	bool room = true;
	for (int i = 0; i < 2 * QOO_MAX_ACCESS; i++) {
		uint32_t who = of[i / QOO_MAX_ACCESS]->of[i % QOO_MAX_ACCESS].who;
		room = room && (!who || qoo_access_say(&both, who, common(of[0], of[1], who)));
	}
	if (!room) both = (struct qoo_access){.everyone = QOO_NOTHING};
	qoo_window_share_unsaid(w, &both, false);
}

static void limited_again(struct qoo_toplevel *w, const struct place *p) {
	const struct qoo_access *limits = &p->limits;
	if (limits->everyone) qoo_access_limit(&w->access, 0, limits->everyone);
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		uint32_t id = limits->of[i].who;
		if (id && qoo_person_by_id(w->server, id)) {
			qoo_access_limit(&w->access, id, limits->of[i].level);
		}
	}
}

/* Is it the window that the offer speaks of? With a tag that says so; without, it is
 * the one that was started for it. */
static bool its_window(struct qoo_toplevel *w, const struct offer *o, bool started) {
	return o->place.tag[0] ? !strcmp(o->place.tag, w->reopen_tag) : started;
}

/* Several Wayland clients can belong to one viewer. A launch token
 * identifies just its own connection. Only a direct start can include
 * others from that same process, and never one with a launch of its own. */
static struct qoo_toplevel *primary_window(struct qoo_toplevel *w) {
	if (w->xdg_toplevel->parent || !w->opened_by) return NULL;
	struct qoo_toplevel *p, *found = NULL;
	wl_list_for_each(p, &w->server->toplevels, link) {
		if (p == w || p->reopen_extra || !p->reopen_group || !p->reopen_id[0] ||
				p->cseat->pid != w->cseat->pid || p->opened_by != w->opened_by || !ordinary(p)) continue;
		if (w->cseat != p->cseat && !p->reopen_process) continue;
		if (w->cseat->reopen_launch && w->cseat->reopen_launch != p->reopen_group) continue;
		if (found) return NULL;
		found = p;
	}
	return found;
}

/* Before the window enters any list. One launch can open several
 * windows in the same client. Only the first takes the saved place. */
void qoo_reopen_limits(struct qoo_toplevel *w, struct qoo_launch *l) {
	struct qoo_reopen *r = w->server->reopen;
	if (!r || r->disabled || w->loan || w->cseat->door || w->started_by[0]) return;
	bool started = l != NULL;
	if (l) w->cseat->reopen_launch = l->number;
	else {
		/* The process determines the inherited limits, independently
		 * of whether this particular window has a tag. */
		struct qoo_toplevel *p = primary_window(w);
		if (p) w->cseat->reopen_launch = p->reopen_group;
		l = qoo_launch_by_number(w->server, w->cseat->reopen_launch);
	}
	if (!l || l->boxed || qoo_now_msec() - l->time > QOO_REOPEN_MS) return;
	struct offer *o = for_launch(r, l);
	if (!o) o = by_hand(r, l);
	if (!o) return;
	if (its_window(w, o, started)) shared_again(w, &o->place);
	else shared_less(w, &o->place);
	limited_again(w, &o->place);
	/* Its number may be another document's by now. So what was given to somebody of the one
	 * that had it is not given again, and what was kept from them is. */
	for (int i = 0; i < r->nextra && w->reopen_tag[0]; i++) {
		struct companion *item = &r->extra[i];
		if (&r->offers[item->offer] == o && !strcmp(item->place.tag, w->reopen_tag)) {
			shared_less(w, &item->place);
			limited_again(w, &item->place);
		}
	}
	/* (What was on every desktop was under the rules of none.) */
	if (!(o->place.flags & STICKY) && !here(w->server, o->place.screen)) {
		/* Only the first matched window gets a place. Siblings and manual
		 * launches can land elsewhere, so keep all source limits there. */
		struct qoo_person *starter = qoo_person_by_id(w->server, l->reopen_person);
		struct qoo_cursor *c = qoo_cursor_by_id(w->server, l->cursor_id);
		int desk = 0;
		bool placed = starter && o->launch == l->number && l->reopen_id[0] &&
			!w->server->locked && !w->fullscreen &&
			(l->orphan || ready(c));
		struct qoo_output *out = placed ? destination(starter, c ? c->fence : NULL, o, &desk) : NULL;
		if (!qoo_carry_desktop_limits(w->server, o->place.screen, o->place.desk,
				whose(w->server, o), out, desk, &w->access)) {
			qoo_access_limit(&w->access, 0, QOO_NOTHING);
		}
	}
}

bool qoo_reopen_guessed(struct qoo_server *server, struct qoo_launch *l) {
	if (!server->reopen || !l->reopen_id[0] || l->boxed ||
			qoo_now_msec() - l->time > QOO_REOPEN_MS) return false;
	struct offer *o = for_launch(server->reopen, l);
	return o && o->guess;
}

/* A number can be reused for another document. A wrong match can move
 * it, never give it another audience. Compare the same window under the
 * rules of both desktops, including the default for somebody still to come. */
static bool as_private(struct qoo_toplevel *w, struct qoo_cursor *c,
		const struct offer *base, const struct offer *hint) {
	struct qoo_toplevel before = *w, after = *w;
	before.output = destination(c->who, c->fence, base, &before.desktop);
	after.output = destination(c->who, c->fence, hint, &after.desktop);
	if (!before.output || !after.output || !here(w->server, base->place.screen) ||
			!here(w->server, hint->place.screen)) return false;
	if (after.output->home) return c->own && qoo_home_owner(after.output) == c->who;
	if (before.output->home) return false;
	before.sticky = base->place.flags & STICKY;
	after.sticky = hint->place.flags & STICKY;
	before.home.screen[0] = after.home.screen[0] = '\0';
	if (qoo_level_everyone(&after) & ~qoo_level_everyone(&before)) return false;
	struct qoo_person *who;
	wl_list_for_each(who, &w->server->people, link) {
		if (qoo_level_of(who, &after, NULL) & ~qoo_level_of(who, &before, NULL)) return false;
	}
	return true;
}

/* Try each tag only once, even if its desktop has gone or changed hands. */
static bool tagged(struct qoo_toplevel *w, struct qoo_cursor *c, struct offer *o) {
	struct qoo_reopen *r = w->server->reopen;
	if (!o || !w->reopen_tag[0] || !mine(o, c->who)) return false;
	struct qoo_output *out = here(w->server, o->place.screen);
	if (!out || (out->home && (!c->own || qoo_home_owner(out) != c->who))) return false;
	if (!strcmp(o->place.tag, w->reopen_tag)) {
		o->place.tag[0] = '\0';
		return place_window(w, c->who, c->fence, o);
	}
	for (int i = 0; i < r->nextra; i++) {
		struct companion *item = &r->extra[i];
		if (&r->offers[item->offer] != o || strcmp(item->place.tag, w->reopen_tag)) continue;
		item->place.tag[0] = '\0';
		struct offer hint = {.place = item->place, .who = o->who};
		return as_private(w, c, o, &hint) && place_window(w, c->who, c->fence, &hint);
	}
	return false;
}

/* A splash uses the launch before its editor gets there. Pass it on
 * once within that same launch. LibreOffice shows two splashes in
 * successive children of its launcher. Only the second can take it
 * across processes. */
static bool after_splash(struct qoo_toplevel *w, struct qoo_cursor *c, struct gone *g) {
	if (!g->splash || !g->place.id[0] || w->reopen_id[0] || !ready(c) ||
			w->opened_by != g->place.owner || w->opened_by != c->who->id) return false;
	struct qoo_launch *l = qoo_launch_by_number(w->server, g->place.group);
	if (!l || l->orphan || l->boxed || l->cursor_id != c->id || l->reopen_person != w->opened_by ||
			qoo_now_msec() - l->time > QOO_REOPEN_MS) return false;
	if (w->cseat->reopen_launch && w->cseat->reopen_launch != l->number) return false;
	if (w->cseat->pid != g->splash &&
			(!fixed_size(w) || !qoo_launch_process(l, qoo_parent_pid(w->cseat->pid)))) return false;
	w->cseat->reopen_launch = w->reopen_group = l->number;
	w->reopen_process = qoo_launch_process(l, w->cseat->pid);
	/* Keep restrictions. Never copy extra grants to a different window. */
	limited_again(w, &g->place);
	shared_less(w, &g->place);
	struct offer *o = g->placed ? for_launch(w->server->reopen, l) : NULL;
	if (o && place_window(w, c->who, c->fence, o)) w->reopened = l->number;
	strcpy(w->reopen_id, g->place.id);
	g->place.id[0] = '\0';
	return true;
}

static bool sibling(struct qoo_toplevel *w, struct qoo_cursor *c) {
	if (!w->reopen_tag[0]) return false;
	struct qoo_toplevel *p = primary_window(w);
	if (!p || !ready(c) || w->opened_by != c->who->id) return false;
	w->reopen_group = p->reopen_group;
	w->reopen_process = p->reopen_process;
	w->reopen_extra = true;
	strcpy(w->reopen_id, p->reopen_id);
	struct qoo_launch *l = qoo_launch_by_number(w->server, p->reopen_group);
	if (!l || l->orphan || l->boxed || l->cursor_id != c->id ||
			l->reopen_person != w->opened_by || qoo_now_msec() - l->time > QOO_REOPEN_MS ||
			p->reopened != l->number) return false;
	if (!tagged(w, c, for_launch(w->server->reopen, l))) return false;
	w->reopened = l->number;
	return true;
}

bool qoo_reopen_mapped(struct qoo_toplevel *w, struct qoo_cursor *c,
		struct qoo_launch *l, bool by_name) {
	struct qoo_reopen *r = w->server->reopen;
	if (!r || r->disabled || w->server->locked || !ordinary(w)) return false;
	/* GIMP can present its launch token again for the editor. */
	if (!l || !l->reopen_id[0]) {
		if (by_name) return false;
		for (unsigned i = 1; i <= LIMIT && i <= r->ngone; i++) {
			if (after_splash(w, c, &r->gone[(r->ngone - i) % LIMIT])) return w->reopened != 0;
		}
		return !l && sibling(w, c);
	}
	if (l->boxed || !l->reopen_id[0] || qoo_now_msec() - l->time > QOO_REOPEN_MS) {
		return false;
	}
	struct offer *o = for_launch(r, l);
	struct qoo_person *starter = qoo_person_by_id(w->server, l->reopen_person);
	if (l->orphan) {
		/* The screen has closed. Only the launch itself can say who
		 * answered, never an app name or the next person at that cursor. */
		if (!o || by_name || !person(starter)) return false;
	} else if (!ready(c) || l->cursor_id != c->id || starter != c->who ||
			l->reopen_person != w->opened_by) {
		return false;
	}
	bool exact = !by_name && !l->orphan && (!o || mine(o, starter));
	bool its = o && its_window(w, o, true); // (its tag counts once: so ask before)
	bool placed = o && ((exact && tagged(w, c, o)) ||
		place_window(w, starter, l->orphan ? NULL : c->fence, o));
	if (l->orphan && !placed) return false;
	if (o) {
		/* A running app may open a window before saying which launch
		 * it belongs to. A token or direct child takes precedence. */
		struct qoo_toplevel *other = o->guess ? qoo_toplevel_by_id(w->server, o->guess) : NULL;
		if (other && other->reopened == l->number) {
			other->reopen_id[0] = '\0';
			other->reopened = 0;
		}
		o->guess = by_name ? w->id : 0;
		if (!by_name) o->place.id[0] = '\0';
		if (placed) {
			/* ordinary() ruled out a loan. Discard any access attributed
			 * to a fallback cursor before the exact launch was known. */
			if (l->orphan) qoo_access_keep_limits(&w->access);
			struct qoo_person *who = whose(w->server, o);
			qoo_window_opened(w, person(who) ? who->id : starter->id, w->opened_by);
			if (its) shared_again(w, &o->place);
			else shared_less(w, &o->place);
			w->reopened = l->number;
		}
	} else {
		/* One manual launch from Apps settles one of their offers.
		 * An extra window with the same app_id settles nothing. */
		struct offer *item = by_hand(r, l);
		if (item) {
			item->launch = l->number;
			item->place.id[0] = '\0';
		}
	}
	w->reopen_group = exact ? l->number : 0;
	w->reopen_process = exact && qoo_launch_process(l, w->cseat->pid);
	w->reopen_extra = false;
	strcpy(w->reopen_id, l->reopen_id);
	if (!o || !by_name) l->reopen_id[0] = '\0';
	/* A launch during shutdown does not replace the original snapshot. */
	if (r->frozen) return placed;
	/* Closed and opened again: it is there once. */
	struct place p = {0};
	describe(w, &p);
	for (unsigned i = 1; i <= LIMIT && i <= r->ngone; i++) {
		struct gone *gone = &r->gone[(r->ngone - i) % LIMIT];
		if (gone->extra) continue;
		struct place *was = &gone->place;
		if ((qoo_home_name(p.screen) || qoo_home_name(was->screen)) &&
				strcmp(was->screen, p.screen)) continue;
		if (!strcmp(was->person, p.person) && !strcmp(was->id, p.id)) {
			was->id[0] = '\0';
			break;
		}
	}
	return placed;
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
	if (!o->place.id[0] || (!c->own && qoo_home_name(o->place.screen)) ||
			(o->who && !whose(c->server, o)) ||
			waiting(c->server->reopen, o) || (!mine(o, c->who) &&
			(!all || !c->who->admin || c->who->back_passed))) return NULL;
	*out = destination(c->who, c->fence, o, desk);
	if (*out && !(o->place.flags & STICKY) && strcmp(o->place.screen, (*out)->wlr_output->name)) {
		struct qoo_access limits = o->place.limits;
		if (!qoo_carry_desktop_limits(c->server, o->place.screen, o->place.desk,
				whose(c->server, o), *out, *desk, &limits)) return NULL;
	}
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
	if (cursor->server->reopen) remember(cursor->server->reopen, true);
	cursor->who->back_passed = true;
	qoo_panel_update(cursor->server);
}

/* The next one who is given that number at the main screen is somebody else: what the
 * one before had open is not theirs to have back. */
void qoo_reopen_removed(struct qoo_server *server, uint32_t seat) {
	struct qoo_reopen *r = server->reopen;
	char key[44];
	snprintf(key, sizeof(key), "c:%u", seat);
	qoo_sizes_forgotten(server, 0, key);
	for (int i = 0; r && i < r->count; i++) {
		if (!strcmp(r->offers[i].place.person, key)) {
			r->offers[i].place.id[0] = '\0';
		}
	}
	for (int i = 0; r && i < LIMIT; i++) {
		if (!strcmp(r->gone[i].place.person, key)) r->gone[i].place.id[0] = '\0';
		if (!strcmp(r->late[i].place.person, key)) r->late[i].place.id[0] = '\0';
	}
	if (r) {
		remember(r, true);
		if (r->frozen) remember_views(r, true);
	}
}

void qoo_reopen_forgotten(struct qoo_server *server, uint32_t id) {
	struct qoo_reopen *r = server->reopen;
	qoo_sizes_forgotten(server, id, NULL);
	if (!r) return;
	for (int i = 0; i < r->count; i++) {
		if (r->offers[i].who == id) r->offers[i].place.id[0] = '\0';
	}
	for (int i = 0; i < LIMIT; i++) {
		if (r->gone[i].place.owner == id) r->gone[i].place.id[0] = '\0';
		if (r->late[i].place.owner == id) r->late[i].place.id[0] = '\0';
	}
	remember(r, true);
	if (r->frozen) remember_views(r, true);
}

static int by_place(const void *a, const void *b) {
	const struct qoo_back *p = a, *q = b;
	int order = p->at - q->at;
	if (!order) order = q->mine - p->mine;
	if (!order) order = strcmp(p->whose, q->whose);
	if (!order) order = strcmp(p->name, q->name);
	return order ? order : p->offer - q->offer;
}

/* On somebody else's home the name they gave it is private. Only the
 * owner sees who else has been invited, and only on their own screen. */
static void back_home(struct qoo_back *b, struct qoo_output *out, struct qoo_cursor *cursor) {
	struct qoo_person *owner = qoo_home_owner(out), *who, *first = NULL;
	b->home = out->home;
	if (owner != cursor->who) {
		qoo_home_words(out, cursor, b->desktop, sizeof(b->desktop), false);
		return;
	}
	char name[80], words[240];
	qoo_button_label(out, 0, cursor, name, sizeof(name));
	int others = 0;
	wl_list_for_each(who, &out->server->people, link) {
		if (who != owner && !who->admin && !who->agent && qoo_desktop_open_to_person(out, 0, who)) {
			if (!others) first = who;
			others++;
		}
	}
	if (out->desktop_access[0].everyone > QOO_NOTHING) {
		snprintf(words, sizeof(words), "%s, shared", name);
	} else if (others > 1) {
		snprintf(words, sizeof(words), "%s, shared with %d people", name, others);
	} else if (first) {
		snprintf(words, sizeof(words), "%s, shared with %s", name, qoo_person_called(first));
	} else {
		qoo_text_copy(words, sizeof(words), name);
	}
	qoo_text_copy(b->desktop, sizeof(b->desktop), words);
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
			.mine = mine(o, cursor->who), .minimized = p->minimized,
			.plane = qoo_plane_on(out, desk),
			.color = {0.62f, 0.65f, 0.72f}, .box = {p->x, p->y, p->width, p->height},
			.screen = {0, 0, out->box.width, out->box.height}};
		b->windows = 1;
		for (int j = 0; j < server->reopen->nextra; j++) {
			if (server->reopen->extra[j].offer == i) b->windows++;
		}
		strcpy(b->id, p->id);
		if (p->tile != QOO_TILE_NONE) {
			struct wlr_box area = out->usable;
			if (b->plane && (p->flags & DESK_POS)) {
				area.x = p->tile_x;
				area.y = p->tile_y;
			} else {
				area.x -= out->box.x;
				area.y -= out->box.y;
			}
			qoo_tile_box(&area, p->tile, &b->box);
		}
		wl_list_for_each(other, &server->outputs, link) {
			if (other == out) break;
			screen++;
		}
		if (out->home) {
			wl_list_for_each(other, &server->homes, link) {
				if (other == out) break;
				screen++;
			}
		}
		b->at = screen * QOO_MAX_DESKTOPS + desk;
		if (out->home) {
			back_home(b, out, cursor);
		} else {
			qoo_desktop_words(out, desk, cursor, b->desktop, sizeof(b->desktop), true);
		}
		struct qoo_person *who = whose(server, o);
		if (who) {
			b->owner = who->id;
			memcpy(b->color, who->color, sizeof(b->color));
		}
		bool number = !who || (who->seat && who->name[strspn(who->name, "0123456789")] == '\0');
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
			cursor->buttons_down || qoo_visit_covers(cursor) ||
			qoo_overview_open_on(qoo_cursor_output(cursor))) {
		return;
	}
	for (int i = 0; i < r->count; i++) {
		const struct offer *o = &r->offers[i];
		/* Offers from a cancelled exit belong in Apps. Only a previous
		 * session (which has no runtime owner ID) prompts at startup. */
		if (o->place.owner) continue;
		int desk;
		if (qoo_home_name(o->place.screen) && (!cursor->own ||
				!destination(cursor->who, cursor->fence, o, &desk))) continue;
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
		r->nlate = r->ngone = r->nextra = 0;
		r->last_tags[0] = '\0';
		if (!qoo_save_state(r->tags, r->tags_tmp, "")) wlr_log(WLR_ERROR, "Could not forget window places");
		r->last[0] = '\0';
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			w->reopen_id[0] = '\0';
		}
		for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
			server->spawns[i].reopen_id[0] = '\0';
		}
		qoo_homes_update(server, false, "", false);
		if (!qoo_save_state(r->path, r->tmp, "")) wlr_log(WLR_ERROR, "Could not forget the apps to reopen");
		qoo_panel_update(server);
	}
}

static int tick(void *data) {
	struct qoo_reopen *r = data;
	if (!r->frozen) {
		qoo_plane_flush(r->server);
		remember(r, false);
		remember_views(r, false);
		qoo_sizes_save(r->server);
	}
	qoo_homes_tick(r->server);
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
	snprintf(r->tags, sizeof(r->tags), "%s.places", r->path);
	snprintf(r->tags_tmp, sizeof(r->tags_tmp), "%s.new", r->tags);
	unlink(r->tags_tmp);
	snprintf(r->views.path, sizeof(r->views.path), "%s.views", base);
	snprintf(r->views.tmp, sizeof(r->views.tmp), "%s.new", r->views.path);
	unlink(r->views.tmp);
	server->reopen = r;
	if (!load_views(r)) {
		wlr_log(WLR_ERROR, "Ignoring an invalid file of desktop views");
		/* The settings themselves are independent of the views file. */
		struct replacement copy = replacement(server);
		if (copy.out && copy.from[0]) qoo_copy_desktop_settings(copy.out, copy.from);
	}
	qoo_reopen_changed(server);
	if (!r->disabled && !load(r, false)) {
		r->count = 0;
		r->last[0] = '\0';
		wlr_log(WLR_ERROR, "Ignoring an invalid file of apps to reopen");
	}
	if (!r->disabled && !load(r, true)) {
		wlr_log(WLR_ERROR, "Ignoring invalid home offers");
	}
	if (!r->disabled && !load_tags(r)) {
		r->nextra = 0;
		for (int i = 0; i < r->count; i++) r->offers[i].place.tag[0] = '\0';
		wlr_log(WLR_INFO, "No usable window places, using app places");
	}
	/* Old flag 4 positions are relative to the view we just loaded. */
	struct qoo_output *out;
	wl_list_for_each(out, &server->outputs, link) {
		for (int d = 0; d < out->ndesktops; d++) {
			if (qoo_plane_on(out, d)) qoo_reopen_plane(out, d, true);
		}
	}
	qoo_sizes_init(server, base);
	wl_event_source_timer_update(r->timer, 4000);
}

/* For sizes.c, which is about the same people, and keeps its file in the same way. */
bool qoo_reopen_key(char key[44], struct qoo_person *who) {
	if (!person(who)) return false;
	identify(key, who, false);
	return true;
}

bool qoo_reopen_known(struct qoo_server *server, char *key, uint32_t *id) {
	return resolve(server, key, id, false);
}

bool qoo_reopen_word(const char *s, size_t size) {
	return word(s, size);
}

bool qoo_reopen_ordinary(struct qoo_toplevel *w) {
	return ordinary(w);
}

bool qoo_reopen_read(const char *path, char *text, size_t size) {
	return read_file(path, text, size);
}

bool qoo_reopen_frozen(struct qoo_server *server) {
	return server->reopen && server->reopen->frozen;
}

/* No close request has gone out yet. Finish the background writes and
 * save exactly what is open, alongside any still unanswered offers. */
bool qoo_reopen_freeze(struct qoo_server *server, bool without_save) {
	struct qoo_reopen *r = server->reopen;
	if (!r) {
		/* Homes have their own lock, independent of reopen, views and sizes. */
		if (!without_save && !qoo_homes_save(server)) return false;
		qoo_homes_freeze(server, true);
		return true;
	}
	if (r->frozen) return true;
	qoo_plane_flush(server);
	unsigned previous = r->ngone;
	r->ngone = 0;
	if (!without_save && (!remember(r, true) || !remember_views(r, true) ||
			!qoo_sizes_snapshot(server) || !qoo_homes_save(server))) {
		r->ngone = previous;
		return false;
	}
	/* The recent-close buffer is no longer needed. Keep a copy in it
	 * for a later cancellation, or a change in who may use a window.
	 * Primaries take precedence over tagged companions as in remember. */
	for (int extra = 0; !r->disabled && extra <= 1; extra++) {
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			if (r->ngone == LIMIT) break;
			struct gone g = {.window = w->id, .opening = w->opening, .extra = extra};
			if (w->reopen_extra == extra && describe(w, &g.place)) r->gone[r->ngone++] = g;
		}
	}
	r->nlate = 0;
	r->frozen = true;
	qoo_homes_freeze(server, true);
	return true;
}

void qoo_reopen_closing(struct qoo_toplevel *w) {
	struct qoo_reopen *r = w->server->reopen;
	if (!r || !r->frozen) return;
	for (unsigned i = 0; i < r->ngone; i++) {
		if (r->gone[i].opening == w->opening) r->gone[i].asked = true;
	}
}

/* Wayland cannot withdraw a close already sent. Allow two seconds for
 * a reply, only on that very map. Recheck rights even on a companion
 * that closes before its siblings. */
static struct gone *after_cancel(struct qoo_toplevel *w) {
	struct qoo_reopen *r = w->server->reopen;
	if (!r || !r->nlate) return NULL;
	if (qoo_now_msec() - r->cancelled >= 2000) r->nlate = 0;
	for (unsigned i = 0; i < r->nlate; i++) {
		struct gone *g = &r->late[i];
		if (g->opening != w->opening) continue;
		refresh(r, g);
		return g->place.id[0] ? g : NULL;
	}
	return NULL;
}

/* A launch with even one window still open needs no offer. It may
 * have kept a companion and closed the original primary. */
static bool remains(struct qoo_reopen *r, const struct gone *g) {
	struct qoo_toplevel *w;
	wl_list_for_each(w, &r->server->toplevels, link) {
		if (!w->mapped) continue;
		if (w->id == g->window || (g->place.group && w->reopen_group == g->place.group &&
				w->opened_by == g->place.owner)) return true;
	}
	return false;
}

/* Leave existing menu indices and pending launches alone. Once a
 * consumed offer's launch has expired its slot can be reused. */
static int vacant(struct qoo_reopen *r) {
	if (r->count < LIMIT) return r->count++;
	for (int i = 0; i < r->count; i++) {
		struct offer *o = &r->offers[i];
		if (o->place.id[0] || waiting(r, o)) continue;
		for (int j = r->nextra - 1; j >= 0; j--) {
			if (r->extra[j].offer == i) r->extra[j] = r->extra[--r->nextra];
		}
		return i;
	}
	return -1;
}

/* Restore a launch once, with the original primary even if the last
 * window to close had been a companion. */
static bool recover(struct qoo_reopen *r, struct gone *g) {
	if (g->extra) {
		for (unsigned i = 0; i < r->nlate; i++) {
			struct gone *base = &r->late[i];
			if (!base->extra && base->place.group == g->place.group &&
					base->place.owner == g->place.owner) {
				g = base;
				break;
			}
		}
	}
	struct place *p = &g->place;
	if (g->extra || !p->id[0]) return false;
	struct qoo_person *who = qoo_person_by_id(r->server, p->owner);
	if (!person(who)) return false;
	int index = vacant(r);
	if (index < 0) return false;
	r->offers[index] = (struct offer){.place = *p, .who = who->seat ? 0 : who->id};
	p->id[0] = '\0';
	for (unsigned j = 0; p->group && j < r->nlate && r->nextra < LIMIT; j++) {
		struct gone *other = &r->late[j];
		struct place *extra = &other->place;
		if (!other->extra || !extra->id[0] || !extra->tag[0] ||
				extra->group != p->group || extra->owner != p->owner) continue;
		if (qoo_home_name(p->screen) && !qoo_home_name(extra->screen)) continue;
		r->extra[r->nextra++] = (struct companion){index, *extra};
	}
	return true;
}

unsigned qoo_reopen_thaw(struct qoo_server *server) {
	struct qoo_reopen *r = server->reopen;
	qoo_homes_freeze(server, false);
	if (!r || !r->frozen) return 0;
	unsigned offers = 0;
	r->frozen = false;
	r->cancelled = qoo_now_msec();
	r->nlate = r->ngone;
	memcpy(r->late, r->gone, r->nlate * sizeof(*r->late));
	r->ngone = 0;
	for (unsigned i = 0; i < r->nlate; i++) {
		struct gone *g = &r->late[i];
		if (!g->extra && !remains(r, g) && recover(r, g)) offers++;
	}
	remember(r, false);
	qoo_panel_update(server);
	return offers;
}

void qoo_reopen_finish(struct qoo_server *server) {
	struct qoo_reopen *r = server->reopen;
	if (r) {
		if (!r->frozen) {
			qoo_plane_flush(server);
			/* During logout apps may exit before qoo does. On an explicit
			 * restart the windows already closed were closed on purpose. */
			if (server->restart) r->ngone = 0;
			remember(r, false);
			remember_views(r, true);
		}
		qoo_sizes_finish(server);
		struct away_view *v, *next;
		wl_list_for_each_safe(v, next, &r->views.away, link) free(v);
		free(r->views.last);
		server->reopen = NULL;
		wl_event_source_remove(r->timer);
		close(r->lock);
		free(r);
	}
}
