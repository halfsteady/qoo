/*
 * The window switcher: hold Mod or Alt and press Tab, and the windows come up in
 * the order this cursor was last in them. Letting go picks one; until then nothing
 * has moved. Each cursor has its own, and two may be open side by side.
 *
 * A quick tap goes back to the window before this one, and shows nothing.
 */
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "qoo.h"
#include "shell.h"

enum {
	SHOW_MS = 150,  // held for longer than that, it shows
	LIVE_MS = 100,  // and its pictures are as old as that, at most
	REPEAT_MS = 450,
	EDGE = 14,      // around the cards
	GAP = 8,        // between them
	PAD = 8,        // around the picture on one
	CARD_TEXT = 42, // under it
	HEAD = 30,      // the line before what is on other desktops
	COLUMNS = 7,
};

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.66f, 0.68f, 0.73f, 1.0f};

struct choice {
	uint32_t id, opening;
	struct qoo_mirror *mirror; // what is in it, as it is now
	uint64_t sum;              // and what that was made from
};

struct qoo_switcher {
	struct qoo_cursor *cursor;
	struct qoo_launcher *launcher; // NULL: it does not show yet
	struct wl_event_source *timer;
	uint32_t keyboard; // whose key it is that is held,
	uint32_t held;     // and which: it lasts until that is let go of
	bool same;         // only windows of one app
	struct choice *choices;
	int n, here; // the first so many are on the desktop that they are at
	int at;
	uint32_t repeats, repeats_from; // the key that is down, and since when
	int step;                       // and which way it goes

	int columns, card_w, card_h, scroll, full;
	uint64_t drawn; // what it says
	double px, py;  // where their pointer was when it came
	bool pointed;   // it has moved since
	struct wlr_scene_tree *live;
};

/* ---- which windows ------------------------------------------------------- */

/* Is it one that they can go to from here? *here: it is on the desktop they are at. */
static bool offered(struct qoo_cursor *cursor, struct qoo_toplevel *w, bool *here) {
	if (!w || !w->mapped || w->widget || !w->output || !qoo_may_use(cursor, w)) {
		return false;
	}
	*here = qoo_toplevel_with(w, cursor);
	if (*here && !w->minimized) {
		return qoo_toplevel_visible(w) && qoo_toplevel_in_reach(w, cursor);
	} else if (*here && qoo_cursor_roams(cursor) && !cursor->own) {
		return qoo_sees(cursor, w); // (what it has in front of it is in no picture but its own)
	}
	/* Of this screen, and on one's own also what the bar there leads to. (What it is called
	 * is before everybody at a monitor: qoo_may_find.) */
	struct qoo_output *at = NULL;
	qoo_cursor_desktop(cursor, &at);
	return (w->output == at || (cursor->own && (w->output == qoo_cursor_desks(cursor) ||
		w->output == qoo_home_of(cursor->who)))) && qoo_may_find(cursor, w);
}

static struct qoo_toplevel *window_of(struct qoo_switcher *sw, int i, bool *here) {
	struct qoo_toplevel *w = i >= 0 && i < sw->n ?
		qoo_toplevel_by_id(sw->cursor->server, sw->choices[i].id) : NULL;
	return w && w->opening == sw->choices[i].opening && offered(sw->cursor, w, here) ? w : NULL;
}

/* How long ago they were in it, by how many others they have been in since. */
static int rank(struct qoo_cursor *cursor, struct qoo_toplevel *w) {
	int i = 0;
	while (i < cursor->nrecent && cursor->recent[i] != w->id) {
		i++;
	}
	return i;
}

/* This cursor is in that window now: before all the others it has been in. */
void qoo_switcher_used(struct qoo_cursor *cursor, struct qoo_toplevel *w) {
	int i = rank(cursor, w);
	if (i == cursor->nrecent && cursor->nrecent < QOO_RECENT_WINDOWS) {
		cursor->nrecent++;
	}
	i = i < QOO_RECENT_WINDOWS ? i : QOO_RECENT_WINDOWS - 1;
	memmove(cursor->recent + 1, cursor->recent, (size_t)i * sizeof(cursor->recent[0]));
	cursor->recent[0] = w->id;
}

static bool same_app(struct qoo_toplevel *a, struct qoo_toplevel *b) {
	const char *x = a->xdg_toplevel->app_id, *y = b->xdg_toplevel->app_id;
	return x && x[0] && y && y[0] ? !strcasecmp(x, y) : a->cseat == b->cseat;
}

struct found {
	struct qoo_toplevel *w;
	bool here;
	int rank, in; // how many are in it
	int place;    // from the front
};

/* Those here, and then the others; of each the last one they were in first. Of those they
 * have not been in the ones that nobody uses, and then what is in front. */
static int by_use(const void *one, const void *other) {
	const struct found *a = one, *b = other;
	return a->here != b->here ? b->here - a->here : a->rank != b->rank ? a->rank - b->rank :
		!a->in != !b->in ? !b->in - !a->in : a->place - b->place;
}

static void list(struct qoo_switcher *sw) {
	struct qoo_cursor *cursor = sw->cursor;
	struct qoo_toplevel *w;
	int most = wl_list_length(&cursor->server->toplevels), n = 0, place = 0;
	struct found *found = calloc((size_t)most + 1, sizeof(*found));
	sw->choices = calloc((size_t)most + 1, sizeof(*sw->choices));
	if (!found || !sw->choices) {
		free(found);
		return;
	}
	wl_list_for_each(w, &cursor->server->toplevels, link) {
		bool here;
		place++;
		if (offered(cursor, w, &here)) {
			found[n++] = (struct found){w, here, rank(cursor, w),
				qoo_toplevel_focus_count(w), place};
		}
	}
	qsort(found, (size_t)n, sizeof(*found), by_use);
	struct qoo_toplevel *of = cursor->focus ? cursor->focus : n ? found[0].w : NULL;
	for (int i = 0; i < n; i++) {
		if (!sw->same || same_app(found[i].w, of)) {
			sw->choices[sw->n++] = (struct choice){.id = found[i].w->id,
				.opening = found[i].w->opening};
			sw->here += found[i].here;
		}
	}
	free(found);
}

/* Is there one to go to besides the one they are in? */
bool qoo_switcher_has(struct qoo_cursor *cursor, bool same) {
	struct qoo_toplevel *w;
	wl_list_for_each(w, &cursor->server->toplevels, link) {
		bool here;
		if (w != cursor->focus && (!same || (cursor->focus && same_app(w, cursor->focus))) &&
				offered(cursor, w, &here)) {
			return true;
		}
	}
	return false;
}

/* What has closed meanwhile, or is not for them any more, is not there to be picked. */
static bool drop_gone(struct qoo_switcher *sw) {
	bool any = false, here;
	for (int i = 0; i < sw->n; i++) {
		if (window_of(sw, i, &here) && here == (i < sw->here)) {
			continue;
		}
		qoo_mirror_destroy(sw->choices[i].mirror);
		memmove(sw->choices + i, sw->choices + i + 1,
			(size_t)(sw->n - i - 1) * sizeof(sw->choices[0]));
		sw->n--;
		sw->here -= i < sw->here;
		sw->at -= sw->at > i || sw->at == sw->n;
		i--;
		any = true;
	}
	return any;
}

/* ---- where they are ------------------------------------------------------- */

static int rows_of(int n, int columns) {
	return (n + columns - 1) / columns;
}

/* As few columns as give no more rows: seven cards are four and three, not six and one. */
static int even(int n, int columns) {
	return n ? rows_of(n, rows_of(n, columns)) : 1;
}

static void arrange(struct qoo_switcher *sw, int *width, int *height) {
	const struct wlr_box *area = &sw->launcher->area;
	int there = sw->n - sw->here, room_w = area->width - 16, room_h = area->height - 16;
	static const int pictures[] = {216, 176, 144};
	for (size_t i = 0; i < sizeof(pictures) / sizeof(pictures[0]); i++) {
		sw->card_w = pictures[i] + 2 * PAD;
		int most = (room_w - 2 * EDGE + GAP) / (sw->card_w + GAP);
		if (most < 2 && sw->n > 1) { // (a phone)
			most = 2;
			sw->card_w = (room_w - 2 * EDGE - GAP) / 2;
			sw->card_w = sw->card_w < 60 ? 60 : sw->card_w;
		}
		most = most < 1 ? 1 : most > COLUMNS ? COLUMNS : most;
		int a = even(sw->here, most), b = even(there, most);
		sw->columns = a > b ? a : b;
		sw->card_h = (sw->card_w - 2 * PAD) * 10 / 16 + PAD + CARD_TEXT;
		int rows = rows_of(sw->here, sw->columns) + rows_of(there, sw->columns);
		sw->full = rows * (sw->card_h + GAP) - GAP + (there ? sw->here ? HEAD : HEAD - GAP : 0);
		if (sw->full + 2 * EDGE <= room_h) {
			break;
		}
	}
	*width = sw->columns * (sw->card_w + GAP) - GAP + 2 * EDGE;
	*height = sw->full + 2 * EDGE;
	*height = *height > room_h && room_h > 0 ? room_h : *height;
}

/* From the corner of the first one, however far that is down. */
static struct wlr_box place_of(const struct qoo_switcher *sw, int i) {
	bool here = i < sw->here;
	int k = here ? i : i - sw->here;
	int row = k / sw->columns + (here ? 0 : rows_of(sw->here, sw->columns));
	return (struct wlr_box){(k % sw->columns) * (sw->card_w + GAP), row * (sw->card_h + GAP) +
		(here ? 0 : sw->here ? HEAD : HEAD - GAP), sw->card_w, sw->card_h};
}

static struct wlr_box card_of(const struct qoo_switcher *sw, int i) {
	struct wlr_box box = place_of(sw, i);
	box.x += EDGE;
	box.y += EDGE - sw->scroll;
	return box;
}

static struct wlr_box picture_of(const struct wlr_box *card) {
	return (struct wlr_box){card->x + PAD, card->y + PAD, card->width - 2 * PAD,
		card->height - PAD - CARD_TEXT};
}

static struct wlr_box view_of(const struct qoo_switcher *sw) {
	return (struct wlr_box){2, EDGE - 4, sw->launcher->width - 4, sw->launcher->height - 2 * EDGE + 8};
}

static void keep_in_sight(struct qoo_switcher *sw, int height) {
	int room = height - 2 * EDGE, most = sw->full - room;
	struct wlr_box box = place_of(sw, sw->at);
	int top = sw->at < sw->columns ? 0 : sw->at == sw->here ? box.y - HEAD : box.y;
	sw->scroll = sw->scroll > top ? top : sw->scroll;
	if (box.y + box.height - sw->scroll > room) {
		sw->scroll = box.y + box.height - room;
	}
	sw->scroll = most < 0 ? 0 : sw->scroll > most ? most : sw->scroll;
}

/* In the middle of the screen; or beside what somebody else has open there. */
static void put(struct qoo_switcher *sw, int width, int height) {
	const struct wlr_box *area = &sw->launcher->area;
	int left = area->x + 8, right = area->x + area->width - 8 - width,
		top = area->y + 8, low = area->y + area->height - 8 - height,
		x = area->x + (area->width - width) / 2, y = area->y + (area->height - height) / 2;
	const int spots[][2] = {{x, y}, {x, top}, {x, low}, {left, y}, {right, y}, {left, top},
		{right, low}, {right, top}, {left, low}};
	int64_t least = INT64_MAX;
	for (size_t i = 0; i < sizeof(spots) / sizeof(spots[0]) && least > 0; i++) {
		struct wlr_box box = {spots[i][0], spots[i][1], width, height}, over;
		int64_t covers = 0;
		struct qoo_cursor *other;
		wl_list_for_each(other, &sw->cursor->server->cursors, link) {
			struct qoo_launcher *its = other->launcher;
			if (its && other != sw->cursor && !other->glass && !sw->cursor->glass &&
					qoo_cursor_view(other) == qoo_cursor_view(sw->cursor) &&
					wlr_box_intersection(&over, &box, &(struct wlr_box){its->x, its->y,
					its->width, its->height})) {
				covers += (int64_t)over.width * over.height;
			}
		}
		if (covers < least) {
			least = covers;
			x = box.x;
			y = box.y;
		}
	}
	qoo_popup_place(sw->launcher, x, y, width, height);
}

/* ---- drawing --------------------------------------------------------------- */

static void fill(cairo_t *cr, const struct wlr_box *b, double r, const float *rgb, double alpha) {
	qoo_rounded_rect(cr, b->x, b->y, b->width, b->height, r);
	cairo_set_source_rgba(cr, rgb[0], rgb[1], rgb[2], alpha);
	cairo_fill(cr);
}

static void words_of(struct qoo_switcher *sw, struct qoo_toplevel *w, bool here, char *app,
		size_t app_size, char *words, size_t size) {
	const char *id = w->xdg_toplevel->app_id;
	qoo_text_copy(app, app_size, id && id[0] ? qoo_app_name_for_id(sw->cursor->server, id) : "");
	char where[176] = "";
	if (w->minimized) {
		snprintf(where, sizeof(where), "Minimized");
	} else if (!here) {
		qoo_found_where(sw->cursor, w, where, sizeof(where));
	}
	/* (Where it is comes first: that is what the line is for, and it may be cut off.) */
	snprintf(words, size, "%s%s%s", where, where[0] && app[0] ? "  ·  " : "", app);
}

static void draw_card(struct qoo_switcher *sw, cairo_t *cr, int i) {
	static const float white[3] = {1, 1, 1}, dark[3] = {0.085f, 0.09f, 0.11f};
	const float *color = sw->cursor->color;
	struct wlr_box card = card_of(sw, i), pic = picture_of(&card);
	bool here;
	struct qoo_toplevel *w = window_of(sw, i, &here);
	if (!w) {
		return;
	}
	if (i == sw->at) {
		fill(cr, &card, 10, color, 0.26);
		qoo_rounded_rect(cr, card.x + 1, card.y + 1, card.width - 2, card.height - 2, 9);
		cairo_set_source_rgb(cr, color[0], color[1], color[2]);
		cairo_set_line_width(cr, 2);
		cairo_stroke(cr);
	} else {
		fill(cr, &card, 10, white, 0.045);
	}
	fill(cr, &pic, 5, dark, 1);
	qoo_window_icon(cr, w, pic.x + pic.width / 2.0 - 16, pic.y + pic.height / 2.0 - 16, 32);
	char app[128], words[320];
	words_of(sw, w, here, app, sizeof(app), words, sizeof(words));
	int x = card.x + PAD + 2, y = pic.y + pic.height + 5, room = card.width - 2 * PAD - 4;
	qoo_window_icon(cr, w, x, y + 1, 16);
	qoo_text_name(cr, "Sans Bold 10", qoo_toplevel_title(w), x + 22, y, room - 22, text_color);
	qoo_text_draw(cr, "Sans 9", words, x + 22, y + 18, room - 22, dim_color);
}

static uint64_t mix(uint64_t sum, const void *of, size_t size) {
	const unsigned char *bytes = of;
	for (size_t i = 0; i < size; i++) {
		sum = (sum ^ bytes[i]) * 0x100000001b3u;
	}
	return sum;
}

/* Stands for what it says, but for which one is lit; and so for what a click does. */
static uint64_t says(struct qoo_switcher *sw) {
	uint64_t sum = 0xcbf29ce484222325u;
	for (int i = 0; i < sw->n; i++) {
		bool here;
		char app[128], words[320];
		struct qoo_toplevel *w = window_of(sw, i, &here);
		sum = mix(sum, &sw->choices[i].id, sizeof(sw->choices[i].id));
		if (w) {
			words_of(sw, w, here, app, sizeof(app), words, sizeof(words));
			sum = mix(mix(sum, qoo_toplevel_title(w), strlen(qoo_toplevel_title(w))), words, strlen(words));
		}
	}
	return mix(sum, &sw->scroll, sizeof(sw->scroll));
}

/* The windows themselves, small, over their cards. What is on no screen is told to draw,
 * for as long as it is looked at here. */
static void live(struct qoo_switcher *sw, bool again) {
	struct qoo_launcher *launcher = sw->launcher;
	struct wlr_scene_node *node = &launcher->node->node;
	struct wlr_box view = view_of(sw);
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	if (!sw->live) {
		sw->live = wlr_scene_tree_create(node->parent);
		if (!sw->live) {
			return;
		}
		wlr_scene_node_set_enabled(&sw->live->node, false); // (all at once, when in place)
	}
	for (int i = 0; i < sw->n; i++) {
		struct choice *choice = &sw->choices[i];
		struct wlr_box card = card_of(sw, i), pic = picture_of(&card), seen, frame;
		bool here;
		struct qoo_toplevel *w = wlr_box_intersection(&seen, &pic, &view) ?
			window_of(sw, i, &here) : NULL;
		if (!w) {
			qoo_mirror_destroy(choice->mirror);
			choice->mirror = NULL;
			continue;
		}
		if (again && !qoo_toplevel_visible(w)) {
			wlr_surface_send_frame_done(w->xdg_toplevel->base->surface, &now);
		}
		uint64_t sum = qoo_mirror_sum(&w->tree->node, 0xcbf29ce484222325u);
		if (!choice->mirror || sum != choice->sum) {
			choice->mirror = qoo_mirror_keep(choice->mirror, sw->live, &w->tree->node, 1,
				QOO_COPY_NEAR);
			choice->sum = sum;
		} else if (again) {
			continue;
		}
		qoo_toplevel_frame_box(w, &frame);
		if (!choice->mirror || wlr_box_empty(&frame)) {
			continue;
		}
		double scale = fmin(1, fmin((double)pic.width / frame.width, (double)pic.height / frame.height));
		qoo_mirror_place(choice->mirror, pic.x + (pic.width - frame.width * scale) / 2,
			pic.y + (pic.height - frame.height * scale) / 2, scale, scale, 1, &seen);
	}
	wlr_scene_node_set_position(&sw->live->node, node->x, node->y);
	wlr_scene_node_place_above(&sw->live->node, node);
	wlr_scene_node_set_enabled(&sw->live->node, node->enabled);
}

void qoo_switcher_render(struct qoo_launcher *launcher) {
	struct qoo_switcher *sw = launcher->switcher;
	int w = launcher->width, h = launcher->height;
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(qoo_own_dense(sw->cursor), w, h, &buffer);
	wlr_scene_node_set_enabled(&launcher->node->node, cr != NULL);
	if (!cr) {
		return;
	}
	qoo_popup_frame(cr, w, h, sw->cursor->color);
	struct wlr_box view = view_of(sw);
	cairo_save(cr);
	cairo_rectangle(cr, view.x, view.y, view.width, view.height);
	cairo_clip(cr);
	if (sw->here < sw->n) {
		struct wlr_box first = card_of(sw, sw->here);
		int tw, th, y = first.y - 24;
		const char *head = "Other desktops";
		qoo_text_size("Sans Bold 9", head, 0, &tw, &th);
		qoo_text_draw(cr, "Sans Bold 9", head, EDGE + 2, y, 0, dim_color);
		cairo_rectangle(cr, EDGE + tw + 12, y + th / 2, w - 2 * EDGE - tw - 12, 1);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.14);
		cairo_fill(cr);
	}
	for (int i = 0; i < sw->n; i++) {
		draw_card(sw, cr, i);
	}
	cairo_restore(cr);
	if (sw->full > h - 2 * EDGE) { // (there is more than has room)
		double bar = (double)view.height * view.height / sw->full;
		double at = (view.height - bar) * sw->scroll / (sw->full - (h - 2 * EDGE));
		qoo_rounded_rect(cr, w - 9, view.y + at, 4, bar, 2);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.3);
		cairo_fill(cr);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(launcher->node, buffer);
	wlr_buffer_drop(buffer);
	live(sw, false);
	sw->drawn = says(sw);
	qoo_popup_changed(launcher);
}

static void anew(struct qoo_switcher *sw) {
	int width, height;
	arrange(sw, &width, &height);
	keep_in_sight(sw, height);
	if (sw->launcher->width == width && sw->launcher->height == height) {
		qoo_popup_place(sw->launcher, sw->launcher->x, sw->launcher->y, width, height);
	} else {
		put(sw, width, height);
	}
	qoo_switcher_render(sw->launcher);
}

/* ---- coming and going -------------------------------------------------------- */

/* The popup that shows it is going, or it has not come yet. */
void qoo_switcher_free(struct qoo_switcher *sw) {
	if (sw->live) {
		wlr_scene_node_set_enabled(&sw->live->node, false);
	}
	for (int i = 0; i < sw->n; i++) {
		qoo_mirror_destroy(sw->choices[i].mirror);
	}
	if (sw->live) {
		wlr_scene_node_destroy(&sw->live->node);
	}
	wl_event_source_remove(sw->timer);
	sw->cursor->switcher = NULL;
	free(sw->choices);
	free(sw);
}

/* Without going anywhere. */
void qoo_switcher_drop(struct qoo_cursor *cursor) {
	struct qoo_switcher *sw = cursor->switcher;
	if (sw && sw->launcher) {
		qoo_launcher_close(cursor);
	} else if (sw) {
		qoo_switcher_free(sw);
		if (cursor->focus) {
			qoo_cseat_sync_keyboard(cursor->focus->cseat, -1);
		}
	}
}

static void go(struct qoo_switcher *sw) {
	struct qoo_cursor *cursor = sw->cursor;
	bool here = false;
	struct qoo_toplevel *w = window_of(sw, sw->at, &here);
	bool may = !cursor->server->locked && qoo_cursor_live(cursor) &&
		(!cursor->guest || qoo_guest_heard(cursor));
	qoo_switcher_drop(cursor);
	if (!w || !may) {
		return;
	} else if (here) {
		qoo_cursor_set_focus(cursor, w);
	} else {
		qoo_desktop_visit(cursor, w);
	}
}

static int handle_timer(void *data) {
	struct qoo_switcher *sw = data;
	struct qoo_cursor *cursor = sw->cursor;
	if (!sw->launcher && cursor->launcher) {
		qoo_switcher_drop(cursor); // (something else has come up)
		return 0;
	}
	bool gone = drop_gone(sw);
	if (!sw->n || cursor->server->locked) {
		qoo_switcher_drop(cursor);
		return 0;
	}
	wl_event_source_timer_update(sw->timer, LIVE_MS);
	if (!sw->launcher) {
		struct qoo_launcher *launcher = qoo_popup_create(cursor);
		if (!launcher) {
			qoo_switcher_drop(cursor);
			return 0;
		}
		launcher->switcher = sw;
		sw->launcher = launcher;
		qoo_cursor_glass(cursor, &sw->px, &sw->py);
		anew(sw);
		return 0;
	}
	if (sw->repeats && qoo_now_msec() - sw->repeats_from > REPEAT_MS) {
		sw->at = (sw->at + sw->step + sw->n) % sw->n;
		anew(sw);
	} else if (gone || says(sw) != sw->drawn) {
		anew(sw);
	}
	live(sw, true);
	return 0;
}

/* Tab, with `held` down on that keyboard, for the first time: the window before this one,
 * or with Shift the last one of all. `same`: of the app they are in. */
void qoo_switcher_open(struct qoo_cursor *cursor, struct qoo_device *device, uint32_t held,
		bool back, bool same, uint32_t keycode) {
	qoo_sheet_leave(cursor);
	qoo_qooers_leave(cursor);
	qoo_launcher_close(cursor);
	struct qoo_switcher *sw = calloc(1, sizeof(*sw));
	if (!sw) {
		return;
	}
	sw->cursor = cursor;
	sw->keyboard = device->id;
	sw->held = held;
	sw->same = same;
	list(sw);
	sw->timer = wl_event_loop_add_timer(cursor->server->loop, handle_timer, sw);
	bool here;
	struct qoo_toplevel *first = window_of(sw, 0, &here);
	sw->at = back ? sw->n - 1 : sw->n > 1 && first == cursor->focus ? 1 : 0;
	sw->repeats = keycode;
	sw->repeats_from = qoo_now_msec();
	sw->step = back ? -1 : 1;
	cursor->switcher = sw;
	if (!sw->n) {
		qoo_switcher_drop(cursor); // (there is nothing to go to)
		return;
	}
	/* Its keys are for this now. (What it is in is not to see Alt go up by itself, which
	 * would have it open its menu.) */
	if (cursor->focus) {
		qoo_cseat_drop_keys(cursor->focus->cseat, cursor);
		qoo_cseat_sync_keyboard(cursor->focus->cseat, -1);
	}
	wl_event_source_timer_update(sw->timer, SHOW_MS);
}

/* The cursor whose switcher is there for as long as something is held on that keyboard. */
struct qoo_cursor *qoo_switcher_of(struct qoo_device *device) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &device->server->cursors, link) {
		if (cursor->switcher && cursor->switcher->keyboard == device->id) {
			return cursor;
		}
	}
	return NULL;
}

/* What is held there now: was it let go of? Then that is the one they want. */
void qoo_switcher_held(struct qoo_device *device, uint32_t mods) {
	struct qoo_cursor *cursor = qoo_switcher_of(device);
	if (cursor && !(mods & cursor->switcher->held)) {
		go(cursor->switcher);
	}
}

static void pick(struct qoo_switcher *sw, int at) {
	if (at != sw->at && at >= 0 && at < sw->n) {
		sw->at = at;
		if (sw->launcher) {
			anew(sw);
		}
	}
}

/* A row up or down, in the same column as far as there is one. */
static int row_from(const struct qoo_switcher *sw, int by) {
	struct wlr_box from = place_of(sw, sw->at);
	int best = -1;
	for (int i = sw->at + by; i >= 0 && i < sw->n; i += by) {
		struct wlr_box box = place_of(sw, i);
		if (box.y == from.y) {
			continue;
		}
		if (best >= 0 && place_of(sw, best).y != box.y) {
			break;
		}
		if (best < 0 || abs(box.x - from.x) < abs(place_of(sw, best).x - from.x)) {
			best = i;
		}
	}
	return best;
}

/* A key while it is open, on whichever keyboard of theirs. */
void qoo_switcher_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb, uint32_t keycode) {
	struct qoo_switcher *sw = cursor->switcher;
	xkb_keysym_t sym = qoo_key_sym(kb, keycode);
	bool shift = wlr_keyboard_get_modifiers(kb) & WLR_MODIFIER_SHIFT;
	int by = 0;
	if (sym == XKB_KEY_Tab || sym == XKB_KEY_ISO_Left_Tab) {
		by = shift || sym == XKB_KEY_ISO_Left_Tab ? -1 : 1;
	} else if (keycode == KEY_GRAVE || sym == XKB_KEY_grave) {
		by = shift || !sw->same ? -1 : 1; // (after Tab it is the way back, as on a Mac)
	} else if (sym == XKB_KEY_Left || sym == XKB_KEY_Right) {
		by = sym == XKB_KEY_Left ? -1 : 1;
	}
	if (by) {
		sw->repeats = keycode;
		sw->repeats_from = qoo_now_msec();
		sw->step = by;
		pick(sw, (sw->at + by + sw->n) % sw->n);
		return;
	}
	sw->repeats = 0;
	switch (sym) {
	case XKB_KEY_Up:
	case XKB_KEY_Down:
		if (sw->launcher) {
			pick(sw, row_from(sw, sym == XKB_KEY_Up ? -1 : 1));
		}
		break;
	case XKB_KEY_Home:
	case XKB_KEY_End:
		pick(sw, sym == XKB_KEY_Home ? 0 : sw->n - 1);
		break;
	case XKB_KEY_Return:
	case XKB_KEY_KP_Enter:
	case XKB_KEY_space:
		go(sw);
		break;
	case XKB_KEY_Escape:
		qoo_switcher_drop(cursor);
		break;
	default:
		break;
	}
}

void qoo_switcher_key_up(struct qoo_device *device, uint32_t keycode) {
	struct qoo_cursor *cursor = qoo_switcher_of(device);
	if (cursor && cursor->switcher->repeats == keycode) {
		cursor->switcher->repeats = 0;
	}
}

/* ---- as something that a cursor has open (launcher.c) --------------------------- */

static int card_at(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_switcher *sw = launcher->switcher;
	struct wlr_box view = view_of(sw);
	double x = lx - launcher->x, y = ly - launcher->y;
	for (int i = 0; i < sw->n && wlr_box_contains_point(&view, x, y); i++) {
		struct wlr_box card = card_of(sw, i);
		if (wlr_box_contains_point(&card, x, y)) {
			return i;
		}
	}
	return -1;
}

/* (A pointer that is only lying there when it comes up picks nothing.) */
void qoo_switcher_motion(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_switcher *sw = launcher->switcher;
	double x, y;
	qoo_cursor_glass(sw->cursor, &x, &y);
	sw->pointed = sw->pointed || fabs(x - sw->px) > 4 || fabs(y - sw->py) > 4;
	if (sw->pointed) {
		pick(sw, card_at(launcher, lx, ly));
	}
}

void qoo_switcher_click(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_switcher *sw = launcher->switcher;
	int at = card_at(launcher, lx, ly);
	if (at >= 0) {
		sw->at = at;
		go(sw);
	}
}

void qoo_switcher_scroll(struct qoo_launcher *launcher, int by) {
	struct qoo_switcher *sw = launcher->switcher;
	int at = sw->at + (by > 0) - (by < 0);
	pick(sw, at);
}

/* Things are not as they were when it came. */
void qoo_switcher_follow(struct qoo_launcher *launcher) {
	struct qoo_switcher *sw = launcher->switcher;
	bool gone = drop_gone(sw);
	if (!sw->n) {
		qoo_switcher_drop(sw->cursor);
	} else if (gone || says(sw) != sw->drawn) {
		anew(sw);
	}
}

/* The screen it is on has another size. */
void qoo_switcher_refit(struct qoo_launcher *launcher) {
	launcher->width = 0; // (so that it is put in the middle of that)
	anew(launcher->switcher);
}

/* It is somewhere else in the scene: the pictures go along. */
void qoo_switcher_placed(struct qoo_launcher *launcher) {
	live(launcher->switcher, false);
}

uint64_t qoo_switcher_does(struct qoo_launcher *launcher) {
	return launcher->switcher->drawn;
}

void qoo_switcher_describe(struct qoo_launcher *launcher, FILE *out) {
	struct qoo_switcher *sw = launcher->switcher;
	struct wlr_box view = view_of(sw);
	fprintf(out, "{\"cursor\":%u,\"kind\":\"switcher\",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
		"\"selected\":%d,\"same_app\":%s,\"windows\":[", sw->cursor->id, launcher->x, launcher->y,
		launcher->width, launcher->height, sw->at, sw->same ? "true" : "false");
	bool first = true;
	for (int i = 0; i < sw->n; i++) {
		bool here;
		struct qoo_toplevel *w = window_of(sw, i, &here);
		if (!w) {
			continue;
		}
		char app[128], words[320];
		words_of(sw, w, here, app, sizeof(app), words, sizeof(words));
		struct wlr_box card = card_of(sw, i);
		fprintf(out, "%s{\"id\":%u,\"title\":", first ? "" : ",", w->id);
		first = false;
		qoo_json_string(out, qoo_toplevel_title(w));
		fputs(",\"app\":", out);
		qoo_json_string(out, app);
		fputs(",\"says\":", out);
		qoo_json_string(out, words);
		fprintf(out, ",\"here\":%s,\"minimized\":%s,\"visible\":%s,"
			"\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}", here ? "true" : "false",
			w->minimized ? "true" : "false", card.y >= view.y &&
			card.y + card.height <= view.y + view.height ? "true" : "false",
			launcher->x + card.x, launcher->y + card.y, card.width, card.height);
	}
	fputs("]}", out);
}
