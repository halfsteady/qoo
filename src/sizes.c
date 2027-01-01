/*
 * How large each person had the windows of an app, so that the next one opens like that.
 *
 * An app that sees to this itself is left alone, and so is one that was started with a size:
 * what is kept goes with the size the app had chosen by itself then, and holds only for a
 * window that opens at that again. So nothing is kept either of a window that nobody has
 * made larger or smaller.
 *
 * It is about size, and whether it filled the screen. Where a window opens is by whoever
 * asked for it; where it was is for reopen.c, which has the last word on what it brings
 * back. At Home and on a phone a window has the size that there is room for: that is no
 * choice of anybody's. Of what an agent or a guest has open nothing is kept, nor of
 * dialogs.
 *
 * settings.sizes, beside the settings: a line for each app and person, the last used last.
 *     NATURAL-WIDTH HEIGHT WIDTH HEIGHT MAXIMIZED APP-ID|PERSON
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "shell.h"

enum { MOST = 200, LINE = 256, CLOSE = 16 };

struct size {
	char person[44], app[128];
	uint32_t who; // the person here this time (0: nobody yet, or not here now)
	int own_w, own_h; // what the app draws, less the frame: as it opened by itself,
	int width, height; // and as it was left
	int maximized;
};

struct qoo_sizes {
	struct qoo_server *server;
	char path[600], tmp[610];
	struct size sizes[MOST];
	int count;
	bool news, off, failed;
};

static bool parse(struct qoo_server *server, char *line, struct size *size) {
	int *to[] = {&size->own_w, &size->own_h, &size->width, &size->height, &size->maximized};
	for (int i = 0; i < 5; i++) {
		char *end;
		long n = strtol(line, &end, 10);
		if (end == line || *end != ' ' || n < (i < 4) || n > 32768) return false;
		*to[i] = (int)n;
		line = end + 1;
	}
	char *app = strsep(&line, "|");
	if (!line || !qoo_reopen_word(app, sizeof(size->app)) || strlen(line) >= sizeof(size->person)) {
		return false;
	}
	strcpy(size->app, app);
	strcpy(size->person, line);
	/* (Whoever has the name of somebody who was forgotten has none of this.) */
	return qoo_reopen_known(server, line, &size->who) && (size->who || line[0] == 'c');
}

static void drop(struct qoo_sizes *s, int i) {
	memmove(s->sizes + i, s->sizes + i + 1, (size_t)(--s->count - i) * sizeof(*s->sizes));
	s->news = true;
}

static struct size *find(struct qoo_sizes *s, const char *person, const char *app) {
	for (int i = 0; i < s->count; i++) {
		if (!strcmp(s->sizes[i].person, person) && !strcmp(s->sizes[i].app, app)) {
			return &s->sizes[i];
		}
	}
	return NULL;
}

static bool fixed(struct qoo_toplevel *w) {
	const struct wlr_xdg_toplevel_state *app = &w->xdg_toplevel->current;
	return app->min_width > 0 && app->min_width == app->max_width &&
		app->min_height > 0 && app->min_height == app->max_height;
}

/* Is it one of those that this is about, and whose? */
static bool counts(struct qoo_toplevel *w, char person[44]) {
	const char *app = w->xdg_toplevel->app_id;
	/* On a shared desktop most_w describes the monitor even for somebody on a phone. */
	struct qoo_person *who = qoo_person_by_id(w->server, w->opened_by);
	struct qoo_cursor *by = who ? qoo_person_cursor(who) : NULL;
	return w->server->sizes && !w->server->sizes->off && app &&
		qoo_reopen_word(app, sizeof(((struct size *)0)->app)) && qoo_reopen_ordinary(w) &&
		!w->hands && w->output && !w->output->home && !fixed(w) &&
		w->most_w >= QOO_PANEL_NARROW && qoo_reopen_key(person, who) &&
		!(by && by->own && qoo_compact_bar(by, w->most_w));
}

/* Do they have no other window of that app? (A small one that an app opens beside its
 * window is not to say how large that is next time.) */
static bool alone(struct qoo_toplevel *w) {
	struct qoo_toplevel *other;
	wl_list_for_each(other, &w->server->toplevels, link) {
		if (other != w && other->opened_by == w->opened_by && qoo_reopen_ordinary(other) &&
				other->xdg_toplevel->app_id && !fixed(other) &&
				!strcmp(other->xdg_toplevel->app_id, w->xdg_toplevel->app_id)) {
			return false;
		}
	}
	return true;
}

/* A window has come, as large as its app wants it. Is there a size it is to have? */
bool qoo_sizes_find(struct qoo_toplevel *w, bool first, int *width, int *height, bool *maximized) {
	char person[44];
	w->alone = counts(w, person) && (first || alone(w));
	struct size *size = w->alone ?
		find(w->server->sizes, person, w->xdg_toplevel->app_id) : NULL;
	if (!size || size->own_w != w->content_w || size->own_h != w->content_h) {
		return false;
	}
	const struct wlr_xdg_toplevel_state *app = &w->xdg_toplevel->current;
	*width = size->width < app->min_width ? app->min_width :
		app->max_width > 0 && size->width > app->max_width ? app->max_width : size->width;
	*height = size->height < app->min_height ? app->min_height :
		app->max_height > 0 && size->height > app->max_height ? app->max_height : size->height;
	*maximized = size->maximized;
	return true;
}

static void as_it_is(struct qoo_toplevel *w, int *width, int *height) {
	struct wlr_box box;
	qoo_toplevel_floating_box(w, &box);
	*width = box.width - 2 * QOO_BORDER;
	*height = box.height - 2 * QOO_BORDER - (w->ssd ? qoo_look()->bar : 0);
}

/* It goes: this is how they had it. */
void qoo_sizes_note(struct qoo_toplevel *w) {
	char person[44];
	int width, height;
	if (qoo_reopen_frozen(w->server) || !counts(w, person) || !(w->alone || alone(w))) return;
	struct qoo_sizes *s = w->server->sizes;
	struct size *had = find(s, person, w->xdg_toplevel->app_id);
	as_it_is(w, &width, &height);
	/* (On an infinite desktop there is no filling the screen, and nothing to learn.) */
	bool plane = qoo_toplevel_on_plane(w), maximized = w->tile == QOO_TILE_MAXIMIZED;
	bool same = abs(width - w->opened_w) < CLOSE && abs(height - w->opened_h) < CLOSE &&
		(plane || maximized == w->opened_maximized);
	if (width <= 0 || height <= 0 || width > 32768 || height > 32768 || (same && !had)) return;
	struct size size = {.who = w->opened_by, .own_w = w->own_w, .own_h = w->own_h,
		.width = width, .height = height, .maximized = plane ? had && had->maximized : maximized};
	strcpy(size.person, person);
	strcpy(size.app, w->xdg_toplevel->app_id);
	if (same) {
		size = *had;
	}
	if (had) {
		if (same && had == &s->sizes[s->count - 1]) return;
		drop(s, (int)(had - s->sizes));
	} else if (s->count == MOST) {
		drop(s, 0);
	}
	s->sizes[s->count++] = size;
	s->news = true;
}

void qoo_sizes_forgotten(struct qoo_server *server, uint32_t who, const char *person) {
	struct qoo_sizes *s = server->sizes;
	for (int i = s ? s->count - 1 : -1; i >= 0; i--) {
		if (person ? !strcmp(s->sizes[i].person, person) : s->sizes[i].who == who) {
			drop(s, i);
		}
	}
	qoo_sizes_save(server);
}

bool qoo_sizes_save(struct qoo_server *server) {
	struct qoo_sizes *s = server->sizes;
	if (!s || !s->news) return true;
	char *text = NULL;
	size_t length;
	FILE *out = open_memstream(&text, &length);
	if (!out) return false;
	for (int i = 0; i < s->count; i++) {
		struct size *size = &s->sizes[i];
		fprintf(out, "%d %d %d %d %d %s|%s\n", size->own_w, size->own_h, size->width,
			size->height, size->maximized, size->app, size->person);
	}
	bool ok = !ferror(out);
	if (fclose(out) || !ok || !qoo_save_state(s->path, s->tmp, text)) {
		if (!s->failed) wlr_log(WLR_ERROR, "Could not save the sizes of windows");
		ok = false;
	}
	s->news = s->failed = !ok;
	free(text);
	return ok;
}

void qoo_sizes_changed(struct qoo_server *server) {
	struct qoo_sizes *s = server->sizes;
	const char *mode = qoo_setting_get(server, "window_sizes");
	if (!s) return;
	s->off = mode && !strcmp(mode, "off");
	if (s->off) {
		s->count = 0;
		s->news = true; // (which takes the file away)
		qoo_sizes_save(server);
	}
}

/* `base`: the settings file. Only for the one qoo that keeps what is beside that. */
void qoo_sizes_init(struct qoo_server *server, const char *base) {
	struct qoo_sizes *s = calloc(1, sizeof(*s));
	char *text = calloc(1, MOST * LINE + 1), *rest = text, *line;
	if (!s || !text) {
		free(s);
		free(text);
		return;
	}
	s->server = server;
	snprintf(s->path, sizeof(s->path), "%s.sizes", base);
	snprintf(s->tmp, sizeof(s->tmp), "%s.new", s->path);
	unlink(s->tmp);
	server->sizes = s;
	if (!qoo_reopen_read(s->path, text, MOST * LINE + 1)) {
		wlr_log(WLR_ERROR, "Ignoring an invalid file of window sizes");
		text[0] = '\0';
	}
	while ((line = strsep(&rest, "\n")) && s->count < MOST) {
		struct size size = {0};
		if (line[0] && parse(server, line, &size)) {
			s->sizes[s->count++] = size;
		}
	}
	free(text);
	qoo_sizes_changed(server);
}

bool qoo_sizes_snapshot(struct qoo_server *server) {
	if (!server->sizes) return false;
	/* Those in front last: of two of the same app, that is the one that was used. */
	struct qoo_toplevel *w;
	wl_list_for_each_reverse(w, &server->toplevels, link) {
		qoo_sizes_note(w);
	}
	return qoo_sizes_save(server);
}

void qoo_sizes_finish(struct qoo_server *server) {
	if (!qoo_reopen_frozen(server)) qoo_sizes_snapshot(server);
	free(server->sizes);
	server->sizes = NULL;
}
