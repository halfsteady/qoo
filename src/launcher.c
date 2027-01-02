/*
 * The launcher: a searchable list of apps.
 *
 * It belongs to a cursor. It opens where that cursor is, takes that cursor's
 * keyboard (and nobody else's), and what it launches opens for that cursor.
 * Several cursors can each have a launcher open at the same time.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "shell.h"

#define LAUNCHER_WIDTH 520
#define LAUNCHER_SEARCH 46
#define LAUNCHER_ROW 44
#define LAUNCHER_ROWS 8
#define LAUNCHER_PAD 6
#define SHORTCUTS_NARROW 450

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.60f, 0.62f, 0.67f, 1.0f};

/* qoo's own apps have a place of their own over the list, as high as two rows of it,
 * until something is typed: each is one press away. (Not where that would leave no list,
 * as on a phone with its keyboard up.) */
#define TILE_ROWS 2

static int tiles_height(const struct qoo_launcher *launcher) {
	return launcher->ntiles ? TILE_ROWS * LAUNCHER_ROW : 0;
}

/* Below a site's rows, in the place of the last one: whose browser that is. An admin knows,
 * and one in a container is nobody's. */
static bool site_note(const struct qoo_launcher *launcher) {
	return launcher->url[0] && launcher->browser && !launcher->contained && launcher->rows > 1 &&
		(qoo_lent(launcher->cursor) || !qoo_cursor_admin(launcher->cursor));
}

/* How many rows there is room for under those. */
static int list_rows(const struct qoo_launcher *launcher) {
	return launcher->rows - (launcher->ntiles ? TILE_ROWS : 0) - site_note(launcher);
}

static int visible_rows(struct qoo_launcher *launcher) {
	int rows = launcher->nresults > 0 ? launcher->nresults : 1;
	return rows > list_rows(launcher) ? list_rows(launcher) : rows;
}

/* The categories are beside the list, until something is typed. There it stays as high
 * as it is, however few apps one of them has. */
static int beside_width(const struct qoo_launcher *launcher) {
	return !launcher->nbeside ? 0 : launcher->width < SHORTCUTS_NARROW ? 104 : 132;
}

static int list_height(struct qoo_launcher *launcher) {
	return LAUNCHER_ROW * (launcher->nbeside ? list_rows(launcher) : visible_rows(launcher));
}

/* As wide, and with as many rows, as there is room for. */
static void launcher_fit(struct qoo_launcher *launcher) {
	int width = launcher->area.width - 16;
	int rows = (launcher->area.height - 16 - LAUNCHER_SEARCH - 2 * LAUNCHER_PAD) /
		LAUNCHER_ROW;
	launcher->width = width <= 0 || width > LAUNCHER_WIDTH ? LAUNCHER_WIDTH : width;
	launcher->rows = width <= 0 || rows > LAUNCHER_ROWS ? LAUNCHER_ROWS : rows < 1 ? 1 : rows;
}

/* Keep the same room for an empty list of notifications or search results. */
static int whole_height(const struct qoo_launcher *launcher) {
	if (launcher->reserved_height > launcher->height) return launcher->reserved_height;
	return launcher->sheet || launcher->qooers || launcher->switcher ? launcher->height :
		LAUNCHER_SEARCH + launcher->rows * LAUNCHER_ROW + 2 * LAUNCHER_PAD;
}

/* How much of it is to be covered in a picture for `reader` (0: nothing). What somebody
 * types into theirs is not for others, nor how much was found: all the room it can take
 * is covered. (On a screen of somebody's own it is not in the picture at all.) */
int qoo_popup_private_height(struct qoo_launcher *launcher, struct qoo_cursor *reader) {
	if (launcher->cursor->glass) {
		return 0;
	}
	if (launcher->sheet) {
		return qoo_sheet_shows(launcher->sheet, reader) ? 0 : whole_height(launcher);
	} else if (launcher->qooers) {
		return qoo_qooers_shows(launcher->qooers, reader) ? 0 : launcher->height;
	}
	return reader == launcher->cursor ? 0 : whole_height(launcher);
}

/* It has come, gone, or is somewhere else: pictures of where it was, and of where it
 * is, are old. (On a screen of somebody's own it is in no picture but theirs. And what
 * is typed into it makes nobody else's old: they have none of it.) */
static void popup_counts(struct qoo_launcher *launcher, bool there) {
	struct wlr_box now = {0};
	if (there && launcher->height > 0) {
		now = (struct wlr_box){launcher->x, launcher->y, launcher->width, whole_height(launcher)};
	}
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_shadow *view = cursor->glass ? NULL : qoo_cursor_view(cursor);
	uint32_t in = view ? view->serial : 0;
	if (wlr_box_equal(&now, &launcher->drawn) && in == launcher->drawn_in) {
		return;
	}
	struct wlr_box was = launcher->drawn;
	uint32_t was_in = launcher->drawn_in;
	launcher->pressed = false; // the popup moved under the press
	launcher->went = 0;
	launcher->drawn = now;
	launcher->drawn_in = in;
	if (cursor->glass) {
		return;
	}
	/* (The desktop it was on may be on a screen by now, or not be drawn at all.) */
	wl_list_for_each(view, &cursor->server->shadows, link) {
		if ((view->serial == was_in && !wlr_box_empty(&was)) ||
				(view->serial == in && !wlr_box_empty(&now))) {
			qoo_view_changed(view);
		}
	}
	if (!was_in) {
		qoo_arrange_changed_at(cursor->server, &was);
	}
	if (!in) {
		qoo_arrange_changed_at(cursor->server, &now);
	}
}

static uint64_t mix(uint64_t sum, const void *of, size_t size) {
	const unsigned char *bytes = of;
	for (size_t i = 0; i < size; i++) {
		sum = (sum ^ bytes[i]) * 0x100000001b3u;
	}
	return sum;
}

/* In the search field, alongside the hint. */
static struct wlr_box shortcuts_button(const struct qoo_launcher *launcher) {
	if (!launcher->shortcuts && (launcher->query[0] || launcher->width < SHORTCUTS_NARROW)) {
		return (struct wlr_box){0};
	}
	int width = launcher->shortcuts ? 70 : 92;
	int inset = launcher->touch ? 3 : 7;
	return (struct wlr_box){launcher->width - width - 14, LAUNCHER_PAD + inset, width,
		LAUNCHER_SEARCH - 2 * inset};
}

/* It was drawn anew. Does a click in it still do what it did? If not, that is noted
 * for whoever goes by a picture of it. (Which row is lit makes no difference.) */
void qoo_popup_changed(struct qoo_launcher *launcher) {
	if (!launcher->field.seen && launcher->field.id[0]) qoo_field_clear(launcher);
	launcher->field.seen = false;
	uint64_t does = 0xcbf29ce484222325u;
	if (launcher->sheet) {
		does = qoo_sheet_does(launcher->sheet);
	} else if (launcher->qooers) {
		does = qoo_qooers_does(launcher->qooers);
	} else if (launcher->switcher) {
		does = qoo_switcher_does(launcher);
	} else {
		struct wlr_box button = shortcuts_button(launcher);
		does = mix(does, &button, sizeof(button));
		does = mix(does, launcher->tiles, (size_t)launcher->ntiles * sizeof(launcher->tiles[0]));
		does = mix(does, &launcher->nbeside, sizeof(launcher->nbeside));
		does = mix(does, launcher->beside, (size_t)launcher->nbeside * sizeof(launcher->beside[0]));
		for (int i = 0; i < visible_rows(launcher); i++) {
			int at = launcher->scroll + i;
			int row = at < launcher->nresults ? launcher->results[at] : LAUNCHER_NONE;
			does = mix(does, &row, sizeof(row));
			if (row == LAUNCHER_WINDOW) {
				const struct qoo_found *f = &launcher->found[at - launcher->first_window];
				does = mix(does, &f->id, sizeof(f->id));
				does = mix(does, &f->opening, sizeof(f->opening));
				does = mix(does, &f->gone, sizeof(f->gone));
			} else if (row == LAUNCHER_RUN) {
				does = mix(does, launcher->query, strlen(launcher->query));
			} else if (row == LAUNCHER_REOPEN) {
				does = mix(does, &launcher->reopen, sizeof(launcher->reopen));
			} else if (row == LAUNCHER_SITE || row == LAUNCHER_ADD) {
				does = mix(does, launcher->url, strlen(launcher->url));
			}
		}
	}
	if (does != launcher->does) {
		launcher->does = does;
		if (!launcher->sliding) launcher->pressed = false; // no longer the same choice
		launcher->went = qoo_hand(launcher->cursor) ? launcher->went : 0;
		launcher->cursor->menu_gen++;
	}
	popup_counts(launcher, true);
}

/* Was anything said of it, or of the window it belongs to; or is it kept from somebody? */
static bool said_of(struct qoo_toplevel *window) {
	if (qoo_window_kept_back(window)) {
		return true;
	}
	for (int depth = 0; window && depth < 16; depth++, window = qoo_toplevel_parent(window)) {
		if (qoo_access_counts(window->server, &window->access)) {
			return true;
		}
	}
	return window != NULL;
}

/* A launcher on a monitor is before everybody who looks at that, whoever opened it.
 * May they all read there what this window is called? They can already if it is on the
 * desktop that is showing; or else if nothing was said of it or of its desktop, and
 * nobody whose place is at the main screen (`seat`: the cursor they have there) is kept
 * from it. What is on somebody's own desktop is told there if they are all admins. */
static bool public_here(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	struct qoo_output *output = window->output;
	if (output == qoo_cursor_output(cursor) && !window->minimized &&
			qoo_toplevel_on_current(window)) {
		return true;
	}
	if (output->home && !qoo_visit_may(cursor)) {
		return false;
	}
	int desktop = window->desktop;
	uint32_t id = output->desktop_owner[desktop];
	struct qoo_toplevel *owner = id ? qoo_toplevel_by_id(cursor->server, id) : NULL;
	struct qoo_access *access = qoo_desktop_access(output, desktop);
	/* (That a home is not for everybody goes without saying. Admins are not kept from it.) */
	if (!access || (id && !owner) || (!output->home && (qoo_access_counts(cursor->server, access) ||
			said_of(window) || (id && said_of(owner))))) {
		return false;
	}
	struct qoo_person *who;
	wl_list_for_each(who, &cursor->server->people, link) {
		if (who->seat && (qoo_level_on(who, output, desktop, NULL) < QOO_SEE ||
				qoo_level_of(who, window, NULL) < QOO_SEE ||
				(owner && qoo_level_of(who, owner, NULL) < QOO_SEE))) {
			return false;
		}
	}
	return true;
}

/* May it be among what `cursor` finds? What they see, on any desktop that is open to
 * them; put away, only if they can bring it back. (Asked before anything of it is read
 * or counted, and again when it is chosen.) */
bool qoo_may_find(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	if (!cursor || cursor->server->locked || (cursor->guest && !cursor->own) || !window ||
			!window->mapped || !window->output || window->output->going ||
			wlr_box_empty(&window->output->box) || window->desktop < 0 ||
			window->desktop >= window->output->ndesktops || !qoo_sees(cursor, window) ||
			(window->minimized && !qoo_may_use(cursor, window) &&
			!qoo_may(cursor, window, QOO_MOVE))) {
		return false;
	}
	return cursor->own || public_here(cursor, window);
}

/* What an app is called, in this launcher's list: one for a container has none of what
 * is installed outside of that. */
static const struct qoo_app *window_app(struct qoo_launcher *launcher, const char *id) {
	for (int pass = 0; id && id[0] && pass < 3; pass++) {
		for (int i = 0; i < launcher->apps->count; i++) {
			const struct qoo_app *app = &launcher->apps->apps[i];
			const char *key = pass == 1 ? app->wm_class : app->id;
			if (pass == 2 && key) {
				const char *dot = strrchr(key, '.');
				key = dot ? dot + 1 : NULL;
			}
			if (key && !strcasecmp(key, id)) {
				return app;
			}
		}
	}
	return NULL;
}

/* What a desktop is called in a list, for somebody who may know that. */
void qoo_desktop_where(struct qoo_cursor *cursor, struct qoo_output *output, int desktop,
		char *where, size_t size) {
	char label[160];
	if (output->home) {
		qoo_desktop_words(output, desktop, cursor, where, size, true);
		return;
	}
	qoo_button_label(output, desktop, cursor->own ? cursor : NULL, label, sizeof(label));
	bool number = label[strspn(label, "0123456789")] == '\0'; // (it has no name)
	snprintf(where, size, "%s%s", number ? "Desktop " : "", label);
}

/* Which desktop it is on, in words, for somebody who may find it. */
void qoo_found_where(struct qoo_cursor *cursor, struct qoo_toplevel *w, char *where,
		size_t size) {
	if (w->widget && w->sticky) {
		snprintf(where, size, "On every desktop");
	} else {
		qoo_desktop_where(cursor, w->output, w->desktop, where, size);
	}
}

/* What is said of that window, as it is now. False if it is not there for them. */
static bool found_describe(struct qoo_launcher *launcher, struct qoo_toplevel *w,
		struct qoo_found *f) {
	struct qoo_cursor *cursor = launcher->cursor;
	*f = (struct qoo_found){0};
	if (!qoo_may_find(cursor, w) || qoo_widget_asks(w)) {
		return false;
	}
	f->id = w->id;
	f->opening = w->opening;
	f->minimized = w->minimized;
	f->usable = qoo_may_touch(cursor, w);
	qoo_text_copy(f->title, sizeof(f->title), qoo_toplevel_title(w));
	const char *id = w->xdg_toplevel->app_id;
	const struct qoo_app *app = window_app(launcher, id);
	qoo_text_copy(f->app, sizeof(f->app), w->widget ? "Widget" : app ? app->name :
		id && id[0] ? qoo_app_name_for_id(cursor->server, id) : "");
	f->icon = w->widget ? "qoo-widgets" : app ? app->icon : NULL;
	qoo_found_where(cursor, w, f->desktop, sizeof(f->desktop));
	return true;
}

static void reopen_label(int count, char *label, size_t size) {
	snprintf(label, size, "Reopen apps (%d)…", count);
}

/* Each word can match the action or its keys. Filter again if a window
 * closes or permissions change while the reference is open. */
static bool shortcuts_follow(struct qoo_launcher *launcher) {
	struct qoo_shortcut all[QOO_SHORTCUTS];
	int count = qoo_shortcuts(launcher->cursor, all), n = 0;
	bool changed = false;
	for (int i = 0; i < count; i++) {
		char query[sizeof(launcher->query)], *save;
		strcpy(query, launcher->query);
		char *word = strtok_r(query, " ", &save);
		while (word && (strcasestr(all[i].action, word) || strcasestr(all[i].keys, word))) {
			word = strtok_r(NULL, " ", &save);
		}
		if (word) continue;
		struct qoo_shortcut *row = &launcher->keys[n];
		if (row->action != all[i].action || strcmp(row->keys, all[i].keys)) changed = true;
		*row = all[i];
		launcher->results[n++] = i;
	}
	if (n != launcher->nresults || changed) {
		launcher->nresults = n;
		launcher->selected = launcher->scroll = 0;
		return true;
	}
	return false;
}

/* The windows in the list as they are now: called something else, or on another desktop.
 * Each stays in its row, so that nothing else gets under a click or an Enter that is on
 * its way; and one that has gone leaves it empty. Has anything changed? */
static bool found_follow(struct qoo_launcher *launcher) {
	if (launcher->shortcuts) return shortcuts_follow(launcher);
	/* Somebody may already have opened the apps from another cursor. The
	 * offer is only ever there with an empty search, when no windows are listed. */
	if (launcher->nresults && launcher->results[0] == LAUNCHER_REOPEN) {
		int count = qoo_reopen_count(launcher->cursor);
		if (count == launcher->reopen) return false;
		launcher->reopen = count;
		return true;
	}
	bool changed = false;
	for (int i = 0; i < launcher->nfound; i++) {
		struct qoo_found *f = &launcher->found[i], now;
		if (f->gone) {
			continue;
		}
		struct qoo_toplevel *w = qoo_toplevel_by_id(launcher->cursor->server, f->id);
		if (!found_describe(launcher, w, &now) || now.opening != f->opening) {
			now = (struct qoo_found){.id = f->id, .opening = f->opening, .gone = true};
		}
		if (now.gone || now.minimized != f->minimized || now.usable != f->usable ||
				strcmp(now.title, f->title) || strcmp(now.app, f->app) ||
				strcmp(now.desktop, f->desktop)) {
			*f = now;
			changed = true;
		}
	}
	return changed;
}

/* The windows whose title or app has what was typed in it, the one in front first. */
static void found_search(struct qoo_launcher *launcher) {
	char word[sizeof(launcher->query)];
	const char *from = launcher->query + strspn(launcher->query, " ");
	size_t n = strlen(from);
	while (n > 0 && from[n - 1] == ' ') {
		n--;
	}
	snprintf(word, sizeof(word), "%.*s", (int)n, from);
	launcher->nfound = 0;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &launcher->cursor->server->toplevels, link) {
		struct qoo_found *f = &launcher->found[launcher->nfound];
		if (!word[0] || launcher->nfound == LAUNCHER_WINDOWS) {
			return;
		}
		if (found_describe(launcher, w, f) &&
				(strcasestr(f->title, word) || strcasestr(f->app, word))) {
			launcher->nfound++;
		}
	}
}

/* Where the one of them is, in the launcher. */
static struct wlr_box tile_box(const struct qoo_launcher *launcher, int tile) {
	int room = launcher->width - 16, n = launcher->ntiles;
	int from = room * tile / n, to = room * (tile + 1) / n;
	return (struct wlr_box){8 + from, LAUNCHER_PAD + LAUNCHER_SEARCH + 5, to - from,
		TILE_ROWS * LAUNCHER_ROW - 11};
}

static void tiles_render(struct qoo_launcher *launcher, cairo_t *cr) {
	const float *color = launcher->cursor->color;
	for (int i = 0; i < launcher->ntiles; i++) {
		const struct qoo_app *app = &launcher->apps->apps[launcher->tiles[i]];
		struct wlr_box box = tile_box(launcher, i);
		if (i == launcher->tile) {
			qoo_rounded_rect(cr, box.x + 2, box.y, box.width - 4, box.height, 8);
			cairo_set_source_rgba(cr, color[0], color[1], color[2], 0.28);
			cairo_fill(cr);
		}
		/* (There is no room for "Lock screen", and "Lock" says it.) */
		char name[32];
		snprintf(name, sizeof(name), "%.*s", (int)strcspn(app->name, " "), app->name);
		int tw, th;
		qoo_text_size("Sans 9.5", name, 0, &tw, &th);
		if (tw > box.width - 4) tw = box.width - 4;
		qoo_icon_draw(cr, app->icon, app->name, box.x + box.width / 2.0 - 15, box.y + 12, 30);
		qoo_text_draw(cr, "Sans 9.5", name, box.x + (box.width - tw) / 2.0, box.y + 50, tw + 2,
			text_color);
	}
	if (launcher->ntiles) {
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, 12, LAUNCHER_PAD + LAUNCHER_SEARCH + tiles_height(launcher) - 1,
			launcher->width - 24, 1);
		cairo_fill(cr);
	}
}

/* ---- the categories ------------------------------------------------------ */

enum { BESIDE_LEAST = 20, BESIDE_MOST = 34 }; // how high the name of one is

/* Which there are to choose from. None where everything is in sight anyhow, or where
 * they would not all fit. */
static void beside_take(struct qoo_launcher *launcher) {
	bool has[QOO_CATEGORIES] = {false};
	int all[LAUNCHER_MAX_RESULTS];
	int apps = qoo_apps_browse(launcher->apps, -1, all, LAUNCHER_MAX_RESULTS), n = 0;
	for (int i = 0; i < apps; i++) {
		has[launcher->apps->apps[all[i]].category] = true;
	}
	launcher->beside[n++] = -1;
	for (int c = 0; c < QOO_CATEGORIES; c++) {
		if (has[c]) launcher->beside[n++] = c;
	}
	int rows = launcher->rows - (launcher->rows > 2 * TILE_ROWS ? TILE_ROWS : 0);
	launcher->nbeside = n > 2 && apps > rows && rows * LAUNCHER_ROW >= n * BESIDE_LEAST ? n : 0;
	if (!launcher->nbeside) {
		launcher->category = -1;
	}
}

static struct wlr_box beside_box(const struct qoo_launcher *launcher, int i) {
	int room = list_rows(launcher) * LAUNCHER_ROW - 6, n = launcher->nbeside;
	int high = room / n > BESIDE_MOST ? BESIDE_MOST : 0; // (0: they share all there is)
	int from = high ? high * i : room * i / n, to = high ? from + high : room * (i + 1) / n;
	return (struct wlr_box){6, LAUNCHER_PAD + LAUNCHER_SEARCH + tiles_height(launcher) + 4 + from,
		beside_width(launcher) - 10, to - from};
}

static int beside_at(const struct qoo_launcher *launcher, double lx, double ly) {
	for (int i = 0; i < launcher->nbeside; i++) {
		struct wlr_box box = beside_box(launcher, i);
		if (wlr_box_contains_point(&box, lx - launcher->x, ly - launcher->y)) {
			return i;
		}
	}
	return -1;
}

static const char *beside_name(int category) {
	return category < 0 ? "All apps" : qoo_category_names[category];
}

static void beside_render(struct qoo_launcher *launcher, cairo_t *cr) {
	for (int i = 0; i < launcher->nbeside; i++) {
		struct wlr_box box = beside_box(launcher, i);
		bool chosen = launcher->beside[i] == launcher->category;
		if (chosen || i == launcher->over) {
			qoo_rounded_rect(cr, box.x, box.y + 0.5, box.width, box.height - 1, 6);
			cairo_set_source_rgba(cr, 1, 1, 1, chosen ? 0.13 : 0.06);
			cairo_fill(cr);
		}
		const char *font = chosen ? "Sans Bold 9.5" : "Sans 9.5", *name = beside_name(launcher->beside[i]);
		int th;
		qoo_text_size(font, name, 0, NULL, &th);
		qoo_text_draw(cr, font, name, box.x + 8, box.y + (box.height - th) / 2.0, box.width - 10,
			chosen ? text_color : dim_color);
	}
	if (launcher->nbeside) {
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, beside_width(launcher), LAUNCHER_PAD + LAUNCHER_SEARCH +
			tiles_height(launcher) + 4, 1, list_height(launcher) - 6);
		cairo_fill(cr);
	}
}

/* What a row is among, where all of them are listed. NULL: nothing with a name. */
static const char *section_of(const struct qoo_launcher *launcher, int index) {
	int at = index - (launcher->reopen > 0), app = index < launcher->nresults ?
		launcher->results[index] : LAUNCHER_RUN;
	if (launcher->query[0] || launcher->find_only || launcher->shortcuts ||
			launcher->category >= 0 || app < 0 ||
			launcher->apps->apps[app].builtin != QOO_APP_NORMAL) {
		return NULL;
	}
	return at < launcher->noften ? "Often used" :
		qoo_category_names[launcher->apps->apps[app].category];
}

/* The first layout at each size asks fontconfig to find a font. Do one
 * at a time after startup, in the order Apps, Settings, Qooers. The sign
 * for an infinite desktop can take another search for a fallback font. */
bool qoo_prepare_popup_font(int index) {
	static const char *const sizes[] = {
		"Sans 13", "Sans 9.5", "Sans Bold 12", "Sans 11", "Sans Bold 11",
		"Sans 9", "Sans Bold 13", "Sans Bold 10", "Sans 8", "Sans Bold 16",
		"Sans Bold 18", NULL
	};
	int h;
	if (sizes[index]) {
		qoo_text_size(sizes[index], "Ag…", 0, NULL, &h);
		return true;
	}
	qoo_text_size("Sans 11", "∞", 0, NULL, &h);
	return false;
}

/* The three popups have the same frame. Draw the opaque middle once
 * with a plain rectangle. Only the edges need the two rounded fills. */
void qoo_popup_frame(cairo_t *cr, int w, int h, const float *owner) {
	cairo_save(cr);
	if (w > 24 && h > 24) {
		/* Use the very same pixels for the fill and the hole at any scale. */
		cairo_set_antialias(cr, CAIRO_ANTIALIAS_NONE);
		cairo_rectangle(cr, 12, 12, w - 24, h - 24);
		cairo_set_source_rgb(cr, 0.12, 0.13, 0.16);
		cairo_fill_preserve(cr);
		cairo_rectangle(cr, -1, -1, w + 2, h + 2);
		cairo_set_fill_rule(cr, CAIRO_FILL_RULE_EVEN_ODD);
		cairo_clip(cr);
		cairo_set_antialias(cr, CAIRO_ANTIALIAS_DEFAULT);
	}
	qoo_rounded_rect(cr, 0, 0, w, h, 12);
	cairo_set_source_rgb(cr, owner[0], owner[1], owner[2]);
	cairo_fill(cr);
	qoo_rounded_rect(cr, 2, 2, w - 4, h - 4, 10);
	cairo_set_source_rgb(cr, 0.12, 0.13, 0.16);
	cairo_fill(cr);
	cairo_restore(cr);
}

/* On a phone put the keys below the action instead of truncating either. */
static void shortcut_draw(cairo_t *cr, const struct qoo_shortcut *row, int width, double y) {
	if (width < SHORTCUTS_NARROW) {
		qoo_text_draw(cr, "Sans 10", row->action, 20, y + 3, width - 40, text_color);
		qoo_text_draw(cr, "Sans Bold 9", row->keys, 20, y + 23, width - 40, dim_color);
		return;
	}
	int tw, th;
	qoo_text_size("Sans Bold 10", row->keys, 0, &tw, &th);
	qoo_rounded_rect(cr, width - 36 - tw, y + 9, tw + 16, 26, 6);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
	cairo_fill(cr);
	qoo_text_draw(cr, "Sans Bold 10", row->keys, width - 28 - tw,
		y + (LAUNCHER_ROW - th) / 2.0, 0, text_color);
	qoo_text_draw(cr, "Sans 11", row->action, 20, y + 12, width - 68 - tw, text_color);
}

/* What will be opened is in the row: at the right, or below if it is long. (If there is no
 * room for all of it even then, its middle is left out.) */
static void site_draw(struct qoo_launcher *launcher, cairo_t *cr, bool add, int x, double y) {
	int w = launcher->width - 20, tw, th, uw, uh;
	char line[64] = "How to add this site to Apps", name[40];
	if (!add && launcher->browser) {
		qoo_site_called(launcher->browser, name, sizeof(name));
		snprintf(line, sizeof(line), "Open in %s", name);
	} else if (!add) {
		snprintf(line, sizeof(line), "There is no browser to open this");
	}
	const char *more = add ? "›" : launcher->url;
	const float *color = launcher->browser ? text_color : dim_color;
	qoo_text_size("Sans 11", line, 0, &tw, &th);
	qoo_text_size("Sans 10", more, 0, &uw, &uh);
	bool below = tw + 24 + uw > w - x;
	qoo_site_sign(cr, x - 32, y + (LAUNCHER_ROW - 12) / 2.0, add, color);
	qoo_text_draw(cr, "Sans 11", line, x, below ? y + 4 : y + (LAUNCHER_ROW - th) / 2.0, w - x, color);
	if (below) {
		qoo_text_name(cr, "Sans 9", more, x, y + 23, w - x, dim_color);
	} else {
		qoo_text_draw(cr, "Sans 10", more, w - uw, y + (LAUNCHER_ROW - uh) / 2.0, 0, dim_color);
	}
}

static void launcher_render(struct qoo_launcher *launcher) {
	if (launcher->sheet) {
		qoo_sheet_render(launcher);
		return;
	} else if (launcher->qooers) {
		qoo_qooers_render(launcher);
		return;
	} else if (launcher->switcher) {
		qoo_switcher_render(launcher);
		return;
	}
	found_follow(launcher);
	struct qoo_cursor *cursor = launcher->cursor;
	int rows = visible_rows(launcher);
	launcher->height = LAUNCHER_SEARCH + tiles_height(launcher) + list_height(launcher) +
		site_note(launcher) * LAUNCHER_ROW + 2 * LAUNCHER_PAD;

	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(qoo_own_dense(cursor), launcher->width,
		launcher->height, &buffer);
	if (!cr) {
		wlr_scene_node_set_enabled(&launcher->node->node, false);
		return;
	}
	int w = launcher->width, h = launcher->height;

	qoo_popup_frame(cr, w, h, cursor->color);
	/* Search field. */
	int th, tw;
	qoo_text_size("Sans 13", "Ag", 0, &tw, &th);
	double ty = LAUNCHER_PAD + (LAUNCHER_SEARCH - th) / 2.0;
	double tx = 18;
	struct wlr_box button = shortcuts_button(launcher);
	int room = w - 40 - button.width;
	if (button.width) {
		const char *label = launcher->shortcuts ? "‹ Apps" : "Shortcuts";
		int bw, bh;
		qoo_text_size("Sans Bold 10", label, 0, &bw, &bh);
		qoo_rounded_rect(cr, button.x, button.y, button.width, button.height, 8);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
		cairo_fill(cr);
		qoo_text_draw(cr, "Sans Bold 10", label, button.x + (button.width - bw) / 2.0,
			button.y + (button.height - bh) / 2.0, 0, text_color);
	}
	qoo_field_draw(launcher, cr, "query", "Sans 13", launcher->query, tx, ty - 2, room, th + 4, text_color);
	launcher->field.box.y = 0;
	launcher->field.box.height = LAUNCHER_PAD + LAUNCHER_SEARCH;
	if (!launcher->query[0]) {
		const char *hint = launcher->shortcuts ? "Search shortcuts" :
			launcher->find_only ? "Search open windows" :
			"Search windows and apps, or type a command";
		int wide = 0;
		qoo_text_size("Sans 13", hint, 0, &wide, NULL);
		qoo_text_draw(cr, "Sans 13", wide <= room || launcher->shortcuts ||
			launcher->find_only ? hint : "Search windows and apps", tx + 6, ty, room, dim_color);
	}
	cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
	cairo_rectangle(cr, 12, LAUNCHER_PAD + LAUNCHER_SEARCH - 1, w - 24, 1);
	cairo_fill(cr);

	tiles_render(launcher, cr);
	beside_render(launcher, cr);

	/* Results. */
	double y = LAUNCHER_PAD + LAUNCHER_SEARCH + tiles_height(launcher);
	int left = beside_width(launcher);
	double icon_size = 28, ix = left + (left ? 14 : 18), name_x = ix + icon_size + 12;
	if (launcher->shortcuts && !launcher->nresults) {
		qoo_text_draw(cr, "Sans 10", "No matching shortcuts", 20, y + 12, w - 40, dim_color);
	} else if (launcher->find_only && !launcher->nresults) {
		qoo_text_draw(cr, "Sans 10", launcher->query[0] ? "No open window has that in its name" :
			!qoo_cursor_here(cursor) ? "This desktop is closed to you. Pick another one in the bar." :
			"Type what a window or its app is called", 20, y + 12, w - 40, dim_color);
	}
	for (int row = 0; row < rows && launcher->nresults > 0; row++) {
		int index = launcher->scroll + row;
		if (index >= launcher->nresults) {
			break;
		}
		double ry = y + row * LAUNCHER_ROW;
		if (launcher->results[index] == LAUNCHER_REOPEN && !launcher->reopen) continue;
		if (index == launcher->selected && launcher->tile < 0) {
			qoo_rounded_rect(cr, left + (left ? 6 : 8), ry + 3, w - left - (left ? 14 : 16),
				LAUNCHER_ROW - 6, 8);
			cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
				cursor->color[2], 0.28);
			cairo_fill(cr);
		}
		if (launcher->shortcuts) {
			shortcut_draw(cr, &launcher->keys[index], w, ry);
			continue;
		}
		if (launcher->results[index] == LAUNCHER_REOPEN) {
			char line[64];
			reopen_label(launcher->reopen, line, sizeof(line));
			th = qoo_text_block(NULL, "Sans 11", line, 0, 0, w - 72, 2, NULL);
			qoo_text_block(cr, "Sans 11", line, 20, ry + (LAUNCHER_ROW - th) / 2.0,
				w - 72, 2, text_color);
			qoo_rounded_rect(cr, w - 43, ry + 8, 28, 28, 14);
			cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
			cairo_fill(cr);
			qoo_text_size("Sans 14", "×", 0, &tw, &th);
			qoo_text_draw(cr, "Sans 14", "×", w - 29 - tw / 2.0,
				ry + (LAUNCHER_ROW - th) / 2.0, 0, text_color);
			continue;
		}
		if (launcher->results[index] == LAUNCHER_WINDOW) {
			const struct qoo_found *f = &launcher->found[index - launcher->first_window];
			if (f->gone) {
				qoo_text_draw(cr, "Sans 11", "This window is not there any more", name_x,
					ry + 12, w - (int)name_x - 20, dim_color);
				continue;
			}
			char detail[360];
			snprintf(detail, sizeof(detail), "Open%s%s · %s%s%s", f->app[0] ? " · " : "",
				f->app, f->desktop, f->minimized ? " · put away" : "",
				f->usable ? "" : " · view only");
			qoo_icon_draw(cr, f->icon, f->app[0] ? f->app : f->title, ix,
				ry + (LAUNCHER_ROW - icon_size) / 2, icon_size);
			qoo_text_name(cr, "Sans 11", f->title, name_x, ry + 4, w - (int)name_x - 20, text_color);
			qoo_text_draw(cr, "Sans 9", detail, name_x, ry + 23, w - (int)name_x - 20, dim_color);
			continue;
		}
		if (launcher->results[index] == LAUNCHER_SITE || launcher->results[index] == LAUNCHER_ADD) {
			site_draw(launcher, cr, launcher->results[index] == LAUNCHER_ADD, (int)name_x, ry);
			continue;
		}
		if (launcher->results[index] == LAUNCHER_RUN) {
			char line[320];
			if (launcher->runnable) {
				snprintf(line, sizeof(line), "Run “%s”", launcher->query);
			} else {
				snprintf(line, sizeof(line), "There is no program called “%.*s”",
					(int)strcspn(launcher->query, " "), launcher->query);
			}
			qoo_text_size("Sans 11", line, 0, &tw, &th);
			qoo_text_draw(cr, "Sans 11", line, 20, ry + (LAUNCHER_ROW - th) / 2.0,
				w - 40, launcher->runnable ? text_color : dim_color);
			continue;
		}
		struct qoo_app *app = &launcher->apps->apps[launcher->results[index]];
		/* (Where another category begins there is a line, and its name at the end.) */
		const char *section = section_of(launcher, index);
		const char *before = index > 0 ? section_of(launcher, index - 1) : NULL;
		int named = 0;
		if (section && row > 0 && section != before) {
			cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
			cairo_rectangle(cr, left + 12, ry, w - left - 24, 1);
			cairo_fill(cr);
		}
		if (section && (row == 0 || section != before)) {
			qoo_text_size("Sans 9", section, 0, &named, &th);
			qoo_text_size("Sans 11", app->name, 0, &tw, NULL);
			if (name_x + tw + 12 + named + 20 > w) {
				named = 0; // (the app's own comes first)
			} else {
				qoo_text_draw(cr, "Sans 9", section, w - 20 - named,
					ry + (LAUNCHER_ROW - th) / 2.0, 0, dim_color);
				named += 16;
			}
		}
		qoo_icon_draw(cr, app->icon, app->name, ix, ry + (LAUNCHER_ROW - icon_size) / 2, icon_size);
		qoo_text_size("Sans 11", app->name, 0, &tw, &th);
		int name_w = qoo_text_draw(cr, "Sans 11", app->name, name_x,
			ry + (LAUNCHER_ROW - th) / 2.0, w - (int)name_x - 20, text_color);
		if (app->detail && app->detail[0]) {
			int room = w - (int)name_x - name_w - 36 - named;
			if (room > 60) {
				qoo_text_draw(cr, "Sans 10", app->detail, name_x + name_w + 12,
					ry + (LAUNCHER_ROW - th) / 2.0 + 1, room, dim_color);
			}
		}
	}
	if (site_note(launcher)) {
		double ny = y + list_height(launcher);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, 12, ny + 3, w - 24, 1);
		cairo_fill(cr);
		th = qoo_text_block(NULL, "Sans 9", QOO_SITE_NOTE, 0, 0, w - 40, 2, NULL);
		qoo_text_block(cr, "Sans 9", QOO_SITE_NOTE, 20, ny + 4 + (LAUNCHER_ROW - 4 - th) / 2.0, w - 40, 2,
			dim_color);
	}
	if (launcher->nresults > rows) { // which part of them this is
		double all = rows * LAUNCHER_ROW - 8, part = all * rows / launcher->nresults;
		part = part < 24 ? 24 : part;
		qoo_rounded_rect(cr, w - 7, y + 4 + (all - part) * launcher->scroll /
			(launcher->nresults - rows), 3, part, 1.5);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.28);
		cairo_fill(cr);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(launcher->node, buffer);
	wlr_scene_node_set_enabled(&launcher->node->node, true);
	wlr_buffer_drop(buffer);
	qoo_popup_changed(launcher);
}

/* Would the shell find something to run in this? Where it is more than a
 * program and its arguments, that is for the shell to say. (An address can have
 * the same signs in it.) */
static bool command_runs(const char *command, bool address) {
	static const char *const words[] = {"cd", "exec", "export", "eval", "set",
		"if", "for", "while", "case", "until", "test", "echo", "true", ".", "!"};
	command += strspn(command, " ");
	size_t len = strcspn(command, " ");
	char first[128];
	if (len == 0 || len >= sizeof(first)) {
		return len > 0;
	}
	memcpy(first, command, len);
	first[len] = '\0';
	if (strpbrk(first, "|&;<>()$`\"'\\*?[]{}~=#")) {
		return !address;
	}
	for (size_t i = 0; i < sizeof(words) / sizeof(words[0]); i++) {
		if (!strcmp(first, words[i])) {
			return true;
		}
	}
	return qoo_program_exists(first);
}

/* Builtins sort after installed apps. Leave room for them even when the
 * result limit is reached, so the same choices fit as tiles or as rows. */
static int tiles_take(struct qoo_launcher *launcher, int n) {
	static const enum qoo_app_builtin order[LAUNCHER_TILES] = {QOO_APP_WIDGETS,
		QOO_APP_DESKTOPS, QOO_APP_MINE, QOO_APP_QOOERS, QOO_APP_SETTINGS, QOO_APP_LOCK, QOO_APP_QUIT};
	const struct qoo_app *apps = launcher->apps->apps;
	int count = launcher->apps->count, first = count;
	while (first && apps[first - 1].builtin != QOO_APP_NORMAL) first--;
	int room = LAUNCHER_MAX_RESULTS - 1 - (count - first); // one for Reopen apps
	if (n > room) n = room;
	if (launcher->rows <= 2 * TILE_ROWS) {
		for (int i = first; i < count; i++) {
			if (apps[i].builtin < QOO_APP_SHORTCUTS) launcher->results[n++] = i;
		}
		return n;
	}
	for (int k = 0; k < LAUNCHER_TILES; k++) {
		for (int i = first; i < count; i++) {
			if (apps[i].builtin == order[k]) {
				launcher->tiles[launcher->ntiles++] = i;
				break;
			}
		}
	}
	return n;
}

/* Nothing is typed: what there is, or one category of it. Before all of it come the ones
 * they start most, which are in their own places as well. */
static int browse(struct qoo_launcher *launcher) {
	const struct qoo_app_list *list = launcher->apps;
	const char *often[QOO_OFTEN];
	beside_take(launcher);
	int n = 0, known = launcher->nbeside && launcher->category < 0 ?
		qoo_often(launcher->cursor, often) : 0;
	for (int k = 0; k < known; k++) {
		for (int i = 0; i < list->count; i++) {
			if (list->apps[i].builtin == QOO_APP_NORMAL && !strcmp(qoo_app_key(&list->apps[i]), often[k])) {
				launcher->results[n++] = i;
				break;
			}
		}
	}
	launcher->noften = n;
	n += qoo_apps_browse(list, launcher->category, launcher->results + n, LAUNCHER_MAX_RESULTS - 1 - n);
	return tiles_take(launcher, n);
}

/* What matches, best first. What is typed can also be run as a command, if
 * it is one: that row is the last, or the first where the text is a program's
 * name and no app's ("top" is not meant to find "Lock screen: cover the
 * desktop"). The address of a site is for the browser, after all that matches. Where
 * nothing matches at all, the row says so. */
static void launcher_refilter(struct qoo_launcher *launcher) {
	launcher->first_window = -1;
	launcher->selected = launcher->scroll = launcher->ntiles = launcher->nbeside = 0;
	launcher->noften = 0;
	launcher->url[0] = '\0';
	launcher->tile = launcher->over = -1;
	if (launcher->shortcuts) {
		launcher->nfound = launcher->reopen = 0;
		launcher->runnable = false;
		shortcuts_follow(launcher);
		return;
	}
	bool typed = launcher->query[strspn(launcher->query, " ")] != 0;
	found_search(launcher);
	int score = 0, n = launcher->nfound;
	int *rows = launcher->results;
	int apps = !launcher->query[0] && !launcher->find_only ? browse(launcher) :
		qoo_apps_filter(launcher->apps, launcher->query, launcher->find_only,
			rows, LAUNCHER_MAX_RESULTS - n - 3, &score);
	bool site = typed && !launcher->find_only &&
		qoo_site_address(launcher->query, launcher->url, sizeof(launcher->url));
	launcher->runnable = typed && !launcher->find_only &&
		(launcher->contained || command_runs(launcher->query, site));
	/* (What the start of an app's name, or a command, does on Enter does not depend on
	 * what is open: the windows are under those. Anything else is about a window first.) */
	bool run_first = launcher->runnable && score < 60 && !(site && launcher->contained);
	int at = score >= 80 || run_first ? apps : 0;
	if (n) {
		memmove(rows + at + n, rows + at, (size_t)(apps - at) * sizeof(*rows));
		for (int i = 0; i < n; i++) {
			rows[at + i] = LAUNCHER_WINDOW;
		}
		launcher->first_window = at + (run_first ? 1 : 0);
	}
	launcher->nresults = apps + n;
	if (site) {
		if (!launcher->browser) launcher->browser = qoo_site_browser(launcher->apps);
		rows[launcher->nresults++] = LAUNCHER_SITE;
		/* (What is installed in a container would not be among the apps here.) */
		if (launcher->browser && !launcher->contained && qoo_site_installs(launcher->browser, NULL)) {
			rows[launcher->nresults++] = LAUNCHER_ADD;
		}
	}
	launcher->reopen = !launcher->query[0] && !launcher->find_only && launcher->category < 0 ?
		qoo_reopen_count(launcher->cursor) : 0;
	if (launcher->reopen) {
		memmove(rows + 1, rows, (size_t)launcher->nresults * sizeof(*rows));
		rows[0] = LAUNCHER_REOPEN;
		launcher->nresults++;
	} else if (launcher->runnable || (typed && !launcher->find_only && !launcher->nresults)) {
		int run = run_first ? 0 : launcher->nresults;
		memmove(rows + run + 1, rows + run, (size_t)(launcher->nresults - run) * sizeof(*rows));
		rows[run] = LAUNCHER_RUN;
		launcher->nresults++;
	}
}

static void launcher_select(struct qoo_launcher *launcher, int index) {
	if (launcher->nresults == 0) {
		return;
	}
	if (index < 0) index = launcher->nresults - 1;
	if (index >= launcher->nresults) index = 0;
	launcher->selected = index;
	launcher->tile = -1;
	if (index < launcher->scroll) {
		launcher->scroll = index;
	} else if (index >= launcher->scroll + list_rows(launcher)) {
		launcher->scroll = index - list_rows(launcher) + 1;
	}
}

/* One further up or down. qoo's own apps are one row, between the last and the first. */
static void launcher_step(struct qoo_launcher *launcher, int by) {
	int to = launcher->selected + by;
	if (launcher->tile >= 0) {
		launcher_select(launcher, by > 0 ? 0 : launcher->nresults - 1);
	} else if (launcher->ntiles && (to < 0 || to >= launcher->nresults)) {
		launcher->tile = 0;
	} else {
		launcher_select(launcher, to);
	}
}

/* Another category, by its place beside the list. */
static void beside_choose(struct qoo_launcher *launcher, int i) {
	int over = launcher->over;
	launcher->category = launcher->beside[i];
	launcher_refilter(launcher);
	launcher->over = over;
	launcher_render(launcher);
}

void qoo_launcher_close(struct qoo_cursor *cursor) {
	struct qoo_launcher *launcher = cursor->launcher;
	if (!launcher) {
		qoo_switcher_drop(cursor); // (it may be about to come up)
		return;
	}
	cursor->launcher = NULL;
	cursor->focus_gen++;
	popup_counts(launcher, false);
	if (!launcher->replaced && !launcher->switcher && !qoo_cursor_view(cursor) && !cursor->glass) {
		qoo_fade_out(qoo_cursor_output(cursor), launcher->node);
	}
	qoo_field_clear(launcher);
	wl_event_source_remove(launcher->repeat_timer);
	wlr_scene_node_destroy(&launcher->node->node);
	if (launcher->apps) {
		qoo_apps_free(launcher->apps);
	}
	if (launcher->sheet) {
		qoo_sheet_free(launcher->sheet);
	}
	if (launcher->qooers) {
		qoo_qooers_free(launcher->qooers);
	}
	if (launcher->switcher) {
		qoo_switcher_free(launcher->switcher);
	}
	free(launcher);
	qoo_cursor_tags_fade(cursor->server);
	/* Give the cursor's keyboard back to its window. */
	if (cursor->focus) {
		qoo_cseat_sync_keyboard(cursor->focus->cseat, -1);
	}
	qoo_panel_update(cursor->server);
}

static void shortcuts_toggle(struct qoo_launcher *launcher) {
	qoo_field_clear(launcher);
	launcher->shortcuts = !launcher->shortcuts;
	launcher->query[0] = '\0';
	launcher_refilter(launcher);
	launcher_render(launcher);
}

/* Do what is picked. False if it closed as a result. */
static bool launcher_activate(struct qoo_launcher *launcher) {
	if (launcher->shortcuts) return true; // a reference, never a command
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_server *server = cursor->server;
	bool tile = launcher->tile >= 0;
	if (!tile && launcher->nresults && launcher->results[launcher->selected] == LAUNCHER_WINDOW) {
		if (found_follow(launcher)) {
			launcher_render(launcher);
		}
		struct qoo_found *f = &launcher->found[launcher->selected - launcher->first_window];
		struct qoo_toplevel *w = f->gone ? NULL : qoo_toplevel_by_id(server, f->id);
		if (!w) {
			return true; // (there is nothing to go to)
		}
		qoo_launcher_close(cursor);
		qoo_desktop_visit(cursor, w);
		return false;
	}
	if (!launcher->nresults && !tile) return true;
	int picked = tile ? launcher->tiles[launcher->tile] : launcher->results[launcher->selected];
	if (picked >= 0 && launcher->apps->apps[picked].builtin == QOO_APP_SHORTCUTS) {
		shortcuts_toggle(launcher);
		return true;
	} else if (picked >= 0 && launcher->apps->apps[picked].builtin == QOO_APP_RUNNING) {
		qoo_menu_running(cursor, launcher->x, launcher->y); // (which takes this one's place)
		return false;
	} else if (picked >= 0 && launcher->apps->apps[picked].builtin == QOO_APP_NOTICES) {
		qoo_menu_notices(cursor, launcher->x, launcher->y);
		return false;
	} else if (picked >= 0 && launcher->apps->apps[picked].builtin == QOO_APP_SOUND) {
		qoo_menu_sound(cursor, launcher->x, launcher->y);
		return false;
	} else if (picked >= 0 && launcher->apps->apps[picked].builtin == QOO_APP_SCREENSHOT) {
		qoo_launcher_close(cursor); // leave Apps out of the picture
		qoo_screenshot(cursor, false);
		return false;
	}
	if (launcher->find_only || !qoo_may_open(cursor)) {
		return true;
	} else if (picked == LAUNCHER_REOPEN) {
		if (found_follow(launcher) || !launcher->reopen) {
			launcher_render(launcher);
			return true;
		}
		qoo_menu_back(cursor, false); // (what it was, where and whose)
		return false;
	} else if (picked == LAUNCHER_RUN) {
		if (!launcher->runnable) {
			return true; // (the row says so: nothing would come of it)
		}
		qoo_spawn(server, cursor, launcher->query);
	} else if (picked == LAUNCHER_ADD) {
		qoo_menu_site(cursor);
		return false;
	} else if (picked == LAUNCHER_SITE) {
		if (!launcher->browser) {
			return true; // (and that row says so too)
		}
		qoo_site_start(cursor, launcher->browser, launcher->url);
	} else {
		struct qoo_app *app = &launcher->apps->apps[picked];
		if (app->builtin == QOO_APP_QUIT) {
			qoo_menu_quit(cursor); // (which asks, if there is anything to lose)
			return false;
		} else if (app->builtin == QOO_APP_SHUT_DOWN || app->builtin == QOO_APP_REBOOT) {
			qoo_menu_power(cursor, app->builtin == QOO_APP_REBOOT ? QOO_REBOOT : QOO_POWER_OFF);
			return cursor->launcher == launcher;
		} else if (app->builtin == QOO_APP_SETTINGS) {
			qoo_settings_open(cursor, NULL); // (which takes this one's place)
			return false;
		} else if (app->builtin == QOO_APP_PAGE) {
			qoo_settings_open(cursor, app->page); // (or on another, if it is not for them now)
			return false;
		} else if (app->builtin == QOO_APP_QOOERS) {
			qoo_qooers_open(cursor, NULL, 0);
			return false;
		} else if (app->builtin == QOO_APP_MINE) {
			qoo_mine_open(cursor, NULL, 0);
			return false;
		} else if (app->builtin == QOO_APP_WIDGETS) {
			qoo_launcher_close(cursor);
			qoo_widgets_open(cursor, NULL, 0);
			return false;
		} else if (app->builtin == QOO_APP_DESKTOPS) {
			qoo_launcher_close(cursor);
			qoo_overview_open(cursor);
			return false;
		} else if (app->builtin == QOO_APP_LOCK) {
			/* (It may have been open since before they were no longer an admin.) */
			bool may = !qoo_lent(cursor) && (!cursor->own || qoo_cursor_admin(cursor));
			qoo_launcher_close(cursor);
			if (may) {
				qoo_lock(server);
			}
			return false;
		} else {
			qoo_often_count(cursor, qoo_app_key(app));
			qoo_reopen_start(cursor, app, false);
		}
	}
	qoo_launcher_close(cursor);
	return false;
}

/* Apply one key. Returns false if the launcher closed as a result. */
static bool launcher_apply(struct qoo_launcher *launcher, xkb_keysym_t sym,
		const char *text) {
	launcher->by_hand = launcher->by_hand && qoo_hand(launcher->cursor);
	if (launcher->sheet) {
		return qoo_sheet_key(launcher, sym, text);
	} else if (launcher->qooers) {
		return qoo_qooers_key(launcher, sym, text);
	}
	bool browse = !launcher->query[0] && (sym == XKB_KEY_Left || sym == XKB_KEY_Right ||
		sym == XKB_KEY_Home || sym == XKB_KEY_End || sym == XKB_KEY_Delete || sym == XKB_KEY_BackSpace);
	if (!browse && qoo_field_key(launcher, "query", launcher->query, sizeof(launcher->query), sym, text)) {
		if (launcher->field.changed) launcher_refilter(launcher);
		launcher_render(launcher);
		return true;
	}
	switch (sym) {
	case XKB_KEY_Escape:
		qoo_launcher_close(launcher->cursor);
		return false;
	case XKB_KEY_Return:
	case XKB_KEY_KP_Enter:
		return launcher_activate(launcher);
	case XKB_KEY_Delete:
		if (launcher->reopen && launcher->selected == 0 && launcher->tile < 0) {
			qoo_reopen_forget(launcher->cursor);
			launcher_refilter(launcher);
		}
		break;
	case XKB_KEY_Page_Down:
	case XKB_KEY_End:
		launcher_select(launcher, sym == XKB_KEY_End || launcher->selected +
			list_rows(launcher) >= launcher->nresults ? launcher->nresults - 1 :
			launcher->selected + list_rows(launcher));
		break;
	case XKB_KEY_Page_Up:
	case XKB_KEY_Home:
		launcher_select(launcher, sym == XKB_KEY_Home ||
			launcher->selected < list_rows(launcher) ? 0 :
			launcher->selected - list_rows(launcher));
		break;
	case XKB_KEY_Down:
	case XKB_KEY_Tab:
		launcher_step(launcher, 1);
		break;
	case XKB_KEY_Up:
	case XKB_KEY_ISO_Left_Tab:
		launcher_step(launcher, -1);
		break;
	case XKB_KEY_Left:
	case XKB_KEY_Right:
		if (launcher->tile < 0) {
			for (int i = 0; i < launcher->nbeside; i++) {
				if (launcher->beside[i] == launcher->category) {
					beside_choose(launcher, (i + (sym == XKB_KEY_Left ? launcher->nbeside - 1 : 1)) %
						launcher->nbeside);
					break;
				}
			}
			return true;
		}
		launcher->tile = (launcher->tile + (sym == XKB_KEY_Left ? launcher->ntiles - 1 : 1)) %
			launcher->ntiles;
		break;
	case XKB_KEY_BackSpace:
		launcher->shortcuts = false;
		launcher_refilter(launcher);
		break;
	default:
		return true;
	}
	launcher_render(launcher);
	return true;
}

/* A paste is one edit, even in a list filtered as the person types. */
void qoo_launcher_insert(struct qoo_launcher *launcher, const char *text) {
	launcher_apply(launcher, XKB_KEY_NoSymbol, text);
}

static int launcher_handle_repeat(void *data) {
	struct qoo_launcher *launcher = data;
	struct qoo_server *server = launcher->cursor->server;
	server->acting = launcher->repeat_by ? qoo_device_by_id(server, launcher->repeat_by) : NULL;
	if (launcher_apply(launcher, launcher->repeat_sym, launcher->repeat_text)) {
		wl_event_source_timer_update(launcher->repeat_timer, launcher->repeat_every);
	}
	server->acting = NULL;
	return 0;
}

/* A key from the keyboard of a cursor whose launcher is open. */
bool qoo_launcher_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
		struct wlr_keyboard_key_event *event) {
	struct qoo_launcher *launcher = cursor->launcher;
	if (!launcher) {
		return false;
	}
	if (event->state == WL_KEYBOARD_KEY_STATE_RELEASED) {
		if (event->keycode == launcher->repeat_keycode) {
			wl_event_source_timer_update(launcher->repeat_timer, 0);
		}
		return true;
	}
	wl_event_source_timer_update(launcher->repeat_timer, 0);

	xkb_keysym_t sym = xkb_state_key_get_one_sym(kb->xkb_state, event->keycode + 8);
	char text[8] = {0};
	uint32_t mods = wlr_keyboard_get_modifiers(kb);
	launcher->mods = mods;
	launcher->mac = qoo_mac_keyboard(cursor->last_keyboard);
	if (!(mods & (WLR_MODIFIER_CTRL | WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO))) {
		xkb_state_key_get_utf8(kb->xkb_state, event->keycode + 8, text, sizeof(text));
	} else if (mods & (WLR_MODIFIER_CTRL | WLR_MODIFIER_LOGO)) {
		sym = qoo_key_sym(kb, event->keycode);
		if (sym == XKB_KEY_u && (mods & WLR_MODIFIER_CTRL) && !launcher->sheet && !launcher->qooers) {
			launcher->query[0] = '\0';
			qoo_field_clear(launcher);
			launcher_refilter(launcher);
			launcher_render(launcher);
			return true;
		}
	}
	if (!launcher_apply(launcher, sym, text)) {
		return true; // closed
	}
	/* Held keys repeat, like in any text field. */
	if (sym != XKB_KEY_Escape && sym != XKB_KEY_Return &&
			!((mods & (WLR_MODIFIER_CTRL | WLR_MODIFIER_LOGO)) && sym >= XKB_KEY_a && sym <= XKB_KEY_z) &&
			(!launcher->sheet || qoo_sheet_repeats(launcher, sym)) &&
			(!launcher->qooers || qoo_qooers_repeats(launcher, sym))) {
		launcher->repeat_keycode = event->keycode;
		launcher->repeat_sym = sym;
		launcher->repeat_by = qoo_hand(cursor);
		snprintf(launcher->repeat_text, sizeof(launcher->repeat_text), "%s", text);
		int delay = 450;
		launcher->repeat_every = 40;
		qoo_repeat_own(kb, &delay, &launcher->repeat_every);
		wl_event_source_timer_update(launcher->repeat_timer, launcher->repeat_every ? delay : 0);
	}
	return true;
}

/* Something new in front of this cursor (whatever it had open closes). The
 * caller fills it in, places it and draws it. */
struct qoo_launcher *qoo_popup_create(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	if (server->locked) {
		return NULL;
	}
	bool instead = cursor->launcher != NULL; // (from one menu to the next, at once)
	if (instead) {
		cursor->launcher->replaced = true;
		qoo_launcher_close(cursor);
	}
	struct qoo_launcher *launcher = calloc(1, sizeof(*launcher));
	launcher->cursor = cursor;
	launcher->by_hand = qoo_hand(cursor);
	qoo_cursor_glass(cursor, &launcher->at_x, &launcher->at_y);
	cursor->focus_gen++; // its keys go here now
	launcher->repeat_timer =
		wl_event_loop_add_timer(server->loop, launcher_handle_repeat, launcher);
	launcher->node = wlr_scene_buffer_create(cursor->glass ? cursor->glass :
		server->layer_popups, NULL);
	cursor->launcher = launcher;
	launcher->rows = LAUNCHER_ROWS;
	launcher->category = -1;
	qoo_power_look(cursor->server); // (for the next time: this one goes by what it said last)
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	qoo_cursor_glass_area(cursor, x, y, &launcher->area);
	launcher->touch = qoo_touch_area(cursor, &launcher->area);
	if (!instead && !qoo_cursor_view(cursor) && !cursor->glass) {
		qoo_fade_in(qoo_cursor_output(cursor), launcher->node);
	}
	/* While it is open this cursor's keys go to it, so its window must stop
	 * expecting them. Other cursors are untouched. */
	if (cursor->focus) {
		qoo_cseat_sync_keyboard(cursor->focus->cseat, -1);
	}
	qoo_panel_update(server);
	return launcher;
}

/* Its picture is where its cursor's desktop is drawn. */
static void launcher_place_node(struct qoo_launcher *launcher) {
	struct qoo_shadow *view = launcher->cursor->glass ? NULL :
		qoo_cursor_view(launcher->cursor);
	wlr_scene_node_set_position(&launcher->node->node,
		launcher->x + (view ? view->dx : 0), launcher->y + (view ? view->dy : 0));
	qoo_lift(launcher->node, QOO_SHADE_HIGH, QOO_CARD, launcher->area.y + (view ? view->dy : 0));
}

void qoo_launcher_replace(struct qoo_cursor *cursor) {
	if (cursor->launcher) {
		launcher_place_node(cursor->launcher);
		if (cursor->launcher->qooers) {
			qoo_qooers_placed(cursor->launcher);
		} else if (cursor->launcher->switcher) {
			qoo_switcher_placed(cursor->launcher);
		}
		popup_counts(cursor->launcher, true);
	}
}

/* The name under somebody's pointer is faint where it would lie over this. */
void qoo_launcher_fade(struct qoo_launcher *launcher, struct wlr_scene_buffer *tag) {
	int w = tag->dst_width, h = tag->dst_height;
	const struct wlr_scene_node *node = launcher ? &launcher->node->node : NULL;
	bool over = node && tag->node.x < node->x + launcher->width &&
		tag->node.x + w > node->x && tag->node.y < node->y + launcher->height &&
		tag->node.y + h > node->y;
	wlr_scene_buffer_set_opacity(tag, over ? 0.12f : 1);
}

/* Put it with its corner at (x, y), kept fully on the screen that is there. */
void qoo_popup_place(struct qoo_launcher *launcher, int x, int y, int width,
		int height) {
	struct qoo_cursor *cursor = launcher->cursor;
	struct wlr_box area;
	double at_x, at_y;
	qoo_cursor_glass(cursor, &at_x, &at_y);
	if (launcher->sheet) {
		qoo_sheet_opened_at(launcher->sheet, &at_x, &at_y); // (it stays on that screen)
	} else if (launcher->qooers) {
		qoo_qooers_opened_at(launcher->qooers, &at_x, &at_y);
	}
	qoo_cursor_glass_area(cursor, at_x, at_y, &area);
	if (area.width > 0) {
		if (x + width > area.x + area.width - 8) x = area.x + area.width - 8 - width;
		/* The position of the cover must not give away the length of the list either. */
		int room = launcher->reserved_height > height ? launcher->reserved_height : height;
		if (y + room > area.y + area.height - 8) y = area.y + area.height - 8 - room;
		if (x < area.x + 8) x = area.x + 8;
		if (y < area.y + 8) y = area.y + 8;
	}
	launcher->x = x;
	launcher->y = y;
	launcher->width = width;
	launcher->height = height;
	launcher_place_node(launcher);
	qoo_cursor_tags_fade(cursor->server);
	popup_counts(launcher, true);
}

/* The app list with its corner at (x, y), kept fully on its screen even when it
 * is as long as it gets. */
static void launcher_put(struct qoo_launcher *launcher, int x, int y) {
	struct wlr_box *area = &launcher->area;
	int height = LAUNCHER_SEARCH + launcher->rows * LAUNCHER_ROW + 2 * LAUNCHER_PAD;
	if (area->width > 0) {
		if (x + launcher->width > area->x + area->width - 8) x = area->x + area->width - 8 - launcher->width;
		if (y + height > area->y + area->height - 8) y = area->y + area->height - 8 - height;
		if (x < area->x + 8) x = area->x + 8;
		if (y < area->y + 8) y = area->y + 8;
	}
	launcher->x = x;
	launcher->y = y;
	launcher_place_node(launcher);
	launcher_render(launcher);
}

/* The apps that this one's cursor may open. */
void qoo_launcher_load_apps(struct qoo_launcher *launcher) {
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_grant *grant = qoo_lent(cursor);
	launcher->contained = grant && grant->apart == QOO_APART_BOX;
	launcher->apps = qoo_apps_load(cursor->server, !grant,
		!grant && (!cursor->own || qoo_cursor_admin(cursor)), !grant && qoo_cursor_admin(cursor),
		!qoo_cursor_roams(cursor), launcher->contained);
	if (!grant) {
		qoo_apps_add_pages(launcher->apps, cursor);
	}
}

void qoo_launcher_open(struct qoo_cursor *cursor) {
	if (cursor->launcher || cursor->server->locked || (cursor->guest && !cursor->own)) {
		return;
	}
	struct qoo_launcher *launcher = qoo_popup_create(cursor);
	if (!launcher) {
		return;
	}
	launcher->find_only = !qoo_may_open(cursor);
	qoo_launcher_load_apps(launcher);
	launcher_fit(launcher);
	launcher_refilter(launcher);

	/* Open where the cursor is, kept fully on its screen. */
	double at_x, at_y;
	qoo_cursor_glass(cursor, &at_x, &at_y);
	launcher_put(launcher, (int)at_x - launcher->width / 2,
		(int)at_y - LAUNCHER_SEARCH / 2);
}

/* Back from the page about a site to what was typed, and to the row that led there. */
void qoo_launcher_again(struct qoo_cursor *cursor) {
	char typed[sizeof(cursor->launcher->query)];
	strcpy(typed, cursor->launcher->query);
	qoo_launcher_close(cursor);
	qoo_launcher_open(cursor);
	struct qoo_launcher *launcher = cursor->launcher;
	if (!launcher) {
		return;
	}
	strcpy(launcher->query, typed);
	launcher_refilter(launcher);
	for (int i = 0; i < launcher->nresults; i++) {
		if (launcher->results[i] == LAUNCHER_ADD) launcher_select(launcher, i);
	}
	launcher_render(launcher);
}

/* The screen that it is on may have another size now. It stays open: a phone was
 * turned, or its keyboard has come up for what is typed here. */
void qoo_launcher_refit(struct qoo_cursor *cursor) {
	struct qoo_launcher *launcher = cursor->launcher;
	struct wlr_box area;
	if (!launcher) {
		return;
	}
	int middle = launcher->x + launcher->width / 2;
	qoo_cursor_glass_area(cursor, middle, launcher->y, &area); // (its pointer may be on another)
	bool touch = qoo_touch_area(cursor, &area);
	if (touch == launcher->touch && wlr_box_equal(&area, &launcher->area)) {
		return;
	}
	launcher->area = area;
	launcher->touch = touch;
	if (launcher->sheet) {
		qoo_sheet_refit(launcher);
		return;
	} else if (launcher->qooers) {
		qoo_qooers_refit(launcher);
		return;
	} else if (launcher->switcher) {
		qoo_switcher_refit(launcher);
		return;
	}
	launcher_fit(launcher);
	if (!launcher->shortcuts && !launcher->query[0]) {
		/* (There is room for qoo's own apps now and for the categories, or no longer. What
		 * was selected still is.) */
		int at = launcher->selected, scroll = launcher->scroll;
		int was = launcher->tile >= 0 ? launcher->tiles[launcher->tile] :
			launcher->nresults ? launcher->results[at] : 0;
		launcher_refilter(launcher);
		launcher->scroll = scroll;
		for (int i = 0; i < launcher->ntiles; i++) {
			if (launcher->tiles[i] == was) launcher->tile = i;
		}
		for (int i = launcher->nresults - 1; i >= 0; i--) {
			launcher->selected = launcher->results[i] == was ? i : launcher->selected;
		}
		if (at < launcher->nresults && launcher->results[at] == was) {
			launcher->selected = at; // (it can be there twice)
		}
	}
	if (launcher->tile < 0) {
		launcher_select(launcher, launcher->selected); // (which is still in sight)
	}
	int last = launcher->nresults - list_rows(launcher);
	if (launcher->scroll > last) {
		launcher->scroll = last < 0 ? 0 : last;
	}
	launcher_put(launcher, middle - launcher->width / 2, launcher->y);
}

/* They may no longer see a window: a menu that has its name closes. */
void qoo_launcher_obey(struct qoo_cursor *cursor) {
	if (cursor->launcher && cursor->launcher->sheet &&
			!qoo_sheet_shows(cursor->launcher->sheet, cursor)) {
		qoo_launcher_close(cursor);
	} else if (cursor->launcher && cursor->launcher->qooers) {
		qoo_qooers_follow(cursor->launcher);
	} else if (cursor->launcher && cursor->launcher->switcher) {
		qoo_switcher_follow(cursor->launcher);
	} else if (cursor->launcher && found_follow(cursor->launcher)) {
		launcher_render(cursor->launcher);
	}
}

/* Things are not as they were when it was opened. */
void qoo_launcher_follow(struct qoo_cursor *cursor) {
	if (cursor->launcher && cursor->launcher->sheet) {
		qoo_sheet_follow(cursor->launcher);
	} else if (cursor->launcher && cursor->launcher->qooers) {
		qoo_qooers_follow(cursor->launcher);
	} else if (cursor->launcher && cursor->launcher->switcher) {
		qoo_switcher_follow(cursor->launcher);
	} else if (cursor->launcher && found_follow(cursor->launcher)) {
		launcher_render(cursor->launcher);
	}
}

void qoo_launcher_redraw(struct qoo_cursor *cursor) {
	if (cursor->launcher) {
		launcher_render(cursor->launcher);
	}
}

/* Their hands are taken off everything: a key that is held says no more. */
void qoo_launcher_let_go(struct qoo_cursor *cursor) {
	if (cursor->launcher) {
		wl_event_source_timer_update(cursor->launcher->repeat_timer, 0);
	}
}

void qoo_launcher_toggle(struct qoo_cursor *cursor) {
	if (cursor->launcher) {
		qoo_launcher_close(cursor);
	} else {
		qoo_launcher_open(cursor);
	}
}

/* The cursor whose launcher is under a point, if any. */
struct qoo_cursor *qoo_launcher_at(struct qoo_server *server,
		struct qoo_shadow *view, double lx, double ly) {
	struct qoo_cursor *cursor, *found = NULL;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_launcher *launcher = cursor->launcher;
		if (!launcher || cursor->glass || qoo_cursor_view(cursor) != view) {
			continue;
		}
		/* (An agent has a grey box there, and does not press on what it cannot see.) */
		int height = server->ipc_cursor && server->ipc_cursor != cursor ?
			whole_height(launcher) : launcher->height;
		if (lx >= launcher->x && lx < launcher->x + launcher->width &&
				ly >= launcher->y && ly < launcher->y + height) {
			found = cursor; // later cursors' launchers are drawn on top
		}
	}
	return found;
}

static int launcher_row_at(struct qoo_launcher *launcher, double lx, double ly) {
	double offset = ly - launcher->y - LAUNCHER_PAD - LAUNCHER_SEARCH - tiles_height(launcher);
	if (lx < launcher->x + beside_width(launcher) || offset < 0 || offset >= visible_rows(launcher) * LAUNCHER_ROW) {
		return -1; // (the frame below the last one is not the one after that)
	}
	int index = launcher->scroll + (int)(offset / LAUNCHER_ROW);
	return index < launcher->nresults ? index : -1;
}

static int launcher_tile_at(struct qoo_launcher *launcher, double lx, double ly) {
	for (int i = 0; i < launcher->ntiles; i++) {
		struct wlr_box box = tile_box(launcher, i);
		if (wlr_box_contains_point(&box, lx - launcher->x, ly - launcher->y)) {
			return i;
		}
	}
	return -1;
}

/* A mouse has moved this cursor so far. (One that says where to, and not how far, is all there
 * is to where the pointer is.) */
void qoo_launcher_went(struct qoo_cursor *cursor, double far) {
	if (cursor->launcher && qoo_hand(cursor)) {
		cursor->launcher->went += far;
	}
}

/* Pointer moved over owner's launcher: highlight the row under it. */
void qoo_launcher_motion(struct qoo_cursor *owner, double lx, double ly) {
	struct qoo_launcher *launcher = owner->launcher;
	if (lx != launcher->at_x || ly != launcher->at_y) {
		launcher->at_x = lx;
		launcher->at_y = ly;
		launcher->went = qoo_hand(owner) ? launcher->went : 0;
	}
	if (launcher->sheet) {
		qoo_sheet_motion(launcher, lx, ly);
		return;
	} else if (launcher->qooers) {
		qoo_qooers_motion(launcher, lx, ly);
		return;
	} else if (launcher->switcher) {
		qoo_switcher_motion(launcher, lx, ly);
		return;
	}
	int index = launcher_row_at(launcher, lx, ly), tile = launcher_tile_at(launcher, lx, ly);
	int over = beside_at(launcher, lx, ly);
	if (over != launcher->over) {
		launcher->over = over;
		launcher_render(launcher);
	}
	if (tile >= 0 && tile != launcher->tile) {
		launcher->tile = tile;
		launcher_render(launcher);
	} else if (index >= 0 && (index != launcher->selected || launcher->tile >= 0)) {
		launcher->selected = index;
		launcher->tile = -1;
		launcher_render(launcher);
	}
}

static bool field_start(struct qoo_launcher *launcher, double x, double y) {
	return qoo_field_point(launcher, x, y, false) ||
		(launcher->qooers && qoo_qooers_find_at(launcher, x, y));
}

void qoo_launcher_click(struct qoo_cursor *owner, double lx, double ly) {
	struct qoo_launcher *launcher = owner->launcher;
	if (field_start(launcher, lx, ly)) {
		launcher_render(launcher);
		return;
	}
	if (launcher->sheet) {
		qoo_sheet_click(launcher, lx, ly);
		return;
	} else if (launcher->qooers) {
		qoo_qooers_click(launcher, lx, ly);
		return;
	} else if (launcher->switcher) {
		qoo_switcher_click(launcher, lx, ly);
		return;
	}
	struct wlr_box button = shortcuts_button(launcher);
	if (wlr_box_contains_point(&button, lx - launcher->x, ly - launcher->y)) {
		shortcuts_toggle(launcher);
		return;
	}
	int index = launcher_row_at(launcher, lx, ly), tile = launcher_tile_at(launcher, lx, ly);
	int beside = beside_at(launcher, lx, ly);
	if (beside >= 0) {
		beside_choose(launcher, beside);
	} else if (tile >= 0) {
		launcher->tile = tile;
		launcher_activate(launcher);
	} else if (index >= 0) { // (beside them all, what is lit stays what Enter starts)
		launcher->tile = -1;
		launcher->selected = index;
		if (index == 0 && launcher->reopen && lx >= launcher->x + launcher->width - 50) {
			qoo_reopen_forget(owner);
			launcher_refilter(launcher);
			launcher_render(launcher);
		} else {
			launcher_activate(launcher);
		}
	}
}

/* A finger on the browser page comes through as a left drag. A swipe
 * stays a swipe even if it comes back, or the list is already at its end. */
void qoo_launcher_slide(struct qoo_launcher *launcher) {
	struct qoo_cursor *cursor = launcher->cursor;
	double x, y;
	if (launcher->switcher) {
		return; // (nothing in that slides)
	}
	qoo_cursor_glass(cursor, &x, &y);
	if (!launcher->sliding && fabs(x - cursor->press_x) < 6 && fabs(y - cursor->press_y) < 6) {
		return;
	}
	launcher->by_hand = launcher->by_hand && qoo_hand(cursor);
	if (!launcher->sliding) {
		launcher->field.dragging = fabs(x - cursor->press_x) >= fabs(y - cursor->press_y) &&
			field_start(launcher, cursor->press_x, cursor->press_y);
	}
	if (launcher->field.dragging) {
		launcher->sliding = true;
		qoo_field_point(launcher, x, y, true);
		launcher_render(launcher);
		return;
	}
	if (launcher->sheet && qoo_sheet_slide(launcher, x, y, !launcher->sliding)) {
		if (cursor->launcher == launcher) launcher->sliding = true;
		return;
	}
	launcher->sliding = true;
	int delta = launcher->slide_y - y;
	if (!launcher->sheet && !launcher->qooers) {
		int rows = delta / LAUNCHER_ROW;
		launcher->slide_y -= rows * LAUNCHER_ROW;
		if (rows) qoo_launcher_scroll(cursor, rows);
	} else if (delta) {
		launcher->slide_y -= delta;
		if (launcher->sheet) qoo_sheet_scroll(launcher, delta);
		else qoo_qooers_scroll(launcher, delta);
	}
}

void qoo_launcher_scroll(struct qoo_cursor *owner, int rows) {
	struct qoo_launcher *launcher = owner->launcher;
	if (launcher->sheet && qoo_sheet_wheel(launcher, rows)) {
		return;
	} else if (launcher->sheet) {
		qoo_sheet_scroll(launcher, rows * 64);
		return;
	} else if (launcher->qooers) {
		qoo_qooers_scroll(launcher, rows * 64);
		return;
	} else if (launcher->switcher) {
		qoo_switcher_scroll(launcher, rows);
		return;
	}
	int max = launcher->nresults - list_rows(launcher);
	int scroll = launcher->scroll + rows;
	if (scroll > max) scroll = max;
	if (scroll < 0) scroll = 0;
	if (scroll != launcher->scroll) {
		launcher->scroll = scroll;
		/* (Enter is for a row that can be seen.) */
		if (launcher->selected < scroll) {
			launcher->selected = scroll;
		} else if (launcher->selected >= scroll + list_rows(launcher)) {
			launcher->selected = scroll + list_rows(launcher) - 1;
		}
		launcher_render(launcher);
	}
}

/* For the control socket and tests. */
void qoo_launcher_describe(struct qoo_cursor *cursor, FILE *out) {
	struct qoo_launcher *launcher = cursor->launcher;
	if (launcher->sheet) {
		qoo_sheet_describe(launcher, out);
		return;
	} else if (launcher->qooers) {
		qoo_qooers_describe(launcher, out);
		return;
	} else if (launcher->switcher) {
		qoo_switcher_describe(launcher, out);
		return;
	}
	if (found_follow(launcher)) {
		launcher_render(launcher);
	}
	fprintf(out, "{\"cursor\":%u,\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
		"\"row_height\":%d,\"first_row_y\":%d,\"selected\":%d,\"query\":",
		cursor->id, launcher->x, launcher->y, launcher->width, launcher->height,
		LAUNCHER_ROW, launcher->y + LAUNCHER_PAD + LAUNCHER_SEARCH + tiles_height(launcher),
		launcher->selected);
	qoo_json_string(out, launcher->query);
	qoo_field_describe(launcher, out, "query");
	fprintf(out, ",\"first_window\":%d,\"windows\":[", launcher->first_window);
	for (int i = 0; i < launcher->nfound; i++) {
		const struct qoo_found *f = &launcher->found[i];
		fputs(i ? ",{\"title\":" : "{\"title\":", out);
		qoo_json_string(out, f->title);
		fputs(",\"app\":", out);
		qoo_json_string(out, f->app);
		fputs(",\"desktop\":", out);
		qoo_json_string(out, f->desktop);
		fprintf(out, ",\"minimized\":%s,\"usable\":%s,\"gone\":%s}",
			f->minimized ? "true" : "false", f->usable ? "true" : "false",
			f->gone ? "true" : "false");
	}
	fputc(']', out);
	if (launcher->shortcuts) {
		fputs(",\"kind\":\"shortcuts\",\"shortcuts\":[", out);
		for (int i = 0; i < launcher->nresults; i++) {
			fputs(i ? ",{\"action\":" : "{\"action\":", out);
			qoo_json_string(out, launcher->keys[i].action);
			fputs(",\"keys\":", out);
			qoo_json_string(out, launcher->keys[i].keys);
			fputc('}', out);
		}
		fputc(']', out);
	}
	int run = -1, site = -1, add = -1;
	bool first = true;
	int apps = 0;
	fputs(",\"results\":[", out);
	for (int i = 0; !launcher->shortcuts && i < launcher->nresults; i++) {
		if (launcher->results[i] == LAUNCHER_WINDOW) {
			continue;
		}
		if (launcher->results[i] == LAUNCHER_REOPEN && !launcher->reopen) continue;
		if (launcher->results[i] == LAUNCHER_RUN) {
			run = i;
		} else if (launcher->results[i] == LAUNCHER_SITE) {
			site = i;
		} else if (launcher->results[i] == LAUNCHER_ADD) {
			add = i;
		} else if (apps++ < 21 || !launcher->query[0]) {
			fputs(first ? "" : ",", out);
			first = false;
			if (launcher->results[i] == LAUNCHER_REOPEN) {
				char line[64];
				reopen_label(launcher->reopen, line, sizeof(line));
				qoo_json_string(out, line);
			} else {
				qoo_json_string(out, launcher->apps->apps[launcher->results[i]].name);
			}
		}
	}
	/* The row that runs the text as a command, counted from 0, if there is one. */
	fprintf(out, "],\"run_row\":%d,\"runs\":%s,\"tile\":%d,\"tiles\":[", run,
		run >= 0 && launcher->runnable ? "true" : "false", launcher->tile);
	for (int i = 0; i < launcher->ntiles; i++) {
		struct wlr_box box = tile_box(launcher, i);
		fputs(i ? ",{\"name\":" : "{\"name\":", out);
		qoo_json_string(out, launcher->apps->apps[launcher->tiles[i]].name);
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}", launcher->x + box.x,
			launcher->y + box.y, box.width, box.height);
	}
	/* The address that was typed: what opens it ("": nothing does), in which row, and in
	 * which one is how to add it to Apps (-1: that browser cannot). */
	fputs("],\"site\":", out);
	if (site >= 0) {
		char name[40] = "";
		if (launcher->browser) qoo_site_called(launcher->browser, name, sizeof(name));
		fprintf(out, "{\"row\":%d,\"add_row\":%d,\"address\":", site, add);
		qoo_json_string(out, launcher->url);
		fputs(",\"browser\":", out);
		qoo_json_string(out, name);
		fputs(",\"note\":", out);
		qoo_json_string(out, site_note(launcher) ? QOO_SITE_NOTE : "");
		fputc('}', out);
	} else {
		fputs("null", out);
	}
	/* What there is beside the list, and where in it each of them begins. */
	fputs(",\"category\":", out);
	qoo_json_string(out, launcher->nbeside ? beside_name(launcher->category) : "");
	fputs(",\"categories\":[", out);
	for (int i = 0; i < launcher->nbeside; i++) {
		struct wlr_box box = beside_box(launcher, i);
		fputs(i ? ",{\"name\":" : "{\"name\":", out);
		qoo_json_string(out, beside_name(launcher->beside[i]));
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}", launcher->x + box.x,
			launcher->y + box.y, box.width, box.height);
	}
	fputs("],\"sections\":[", out);
	const char *before = NULL, *comma = "";
	for (int i = 0; i < launcher->nresults; i++) {
		const char *section = section_of(launcher, i);
		if (section && section != before) {
			fprintf(out, "%s{\"name\":", comma);
			qoo_json_string(out, section);
			fprintf(out, ",\"row\":%d}", i);
			comma = ",";
		}
		before = section;
	}
	fputs("]}", out);
}
