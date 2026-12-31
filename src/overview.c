/*
 * All of a screen's desktops at once: along the top a small live picture of
 * each, and below them the windows of the one that is showing, spread out so
 * that none covers another. Click a window to go to it, a desktop to go to
 * that; drag a window up onto a desktop to put it there. The arrow keys, the
 * wheel and a swipe go through the desktops one by one.
 *
 * It covers one screen, for the people at it. A program working there with a
 * lent cursor is not in it: its clicks go to the windows, as if nothing were
 * in front of them.
 *
 * The small pictures are also what the panel shows of a desktop that is
 * pointed at.
 */
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <xkbcommon/xkbcommon.h>

#include "shell.h"

#define OVERVIEW_MS 220
#define REFRESH_MS 66
#define LABEL_H 34
#define IDLE_MS 60000    // (with a program waiting to see the screen again)
#define SWIPE_WAY 400.0  // how far fingers go for a whole desktop
#define SWIPE_RISE 220.0 // and to open or close the overview

static double between(double a, double b, double t) {
	return a + (b - a) * t;
}

static double within(double v, double low, double high) {
	return v < low ? low : v > high ? high : v;
}

static bool on_desktop(struct qoo_toplevel *toplevel, struct qoo_output *output,
		int desktop) {
	return toplevel->mapped && toplevel->output == output &&
		(toplevel->desktop == desktop ||
			(toplevel->sticky && desktop == output->desktop));
}

/* The window that has a desktop to itself, or covers all of it. */
struct qoo_toplevel *qoo_desktop_full(struct qoo_output *output, int desktop) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (on_desktop(toplevel, output, desktop) && !toplevel->minimized &&
				!qoo_toplevel_over(toplevel)) {
			return toplevel->fullscreen ? toplevel : NULL; // (the one in front)
		}
	}
	return NULL;
}

/* ---- a small picture of a desktop ------------------------------------------ */

struct mini_window {
	struct qoo_mirror *mirror;
	double x, y, scale; // from the corner of the screen
};

struct qoo_mini {
	struct qoo_output *output;
	int desktop, w, h;
	struct wlr_scene_tree *tree;
	struct qoo_piece card;
	struct wlr_scene_rect *band; // where the panel is, unless it is covered
	struct mini_window *windows;
	int n, behind; // (the first ones are backgrounds other programs draw)
	uint64_t sum;
	double x, y, alpha;
};

/* A number that changes when the desktop looks different. */
static uint64_t desktop_sum(struct qoo_output *output, int desktop) {
	uint64_t sum = 0xcbf29ce484222325u ^ (uint64_t)(desktop + 1);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (on_desktop(toplevel, output, desktop)) {
			sum = (sum ^ (toplevel->id * 8 + toplevel->minimized * 2 +
				toplevel->fullscreen)) * 0x100000001b3u;
			sum = qoo_mirror_sum(&toplevel->tree->node, sum);
		}
	}
	/* (An infinite one can be seen from another distance.) */
	struct qoo_map map;
	uint64_t bits[3];
	qoo_plane_map(output, desktop, &map);
	memcpy(bits, &map, sizeof(bits));
	for (int i = 0; i < 3; i++) {
		sum = (sum ^ bits[i] ^ bits[i] >> 29) * 0x100000001b3u;
	}
	return sum;
}

static void mini_add(struct qoo_mini *mini, struct wlr_scene_node *of, double x,
		double y, double scale) {
	mini->windows = realloc(mini->windows,
		(size_t)(mini->n + 1) * sizeof(*mini->windows));
	mini->windows[mini->n++] = (struct mini_window){
		qoo_mirror_create(mini->tree, of, QOO_COPY_NEAR), x - mini->output->box.x,
		y - mini->output->box.y, scale};
}

static void mini_clear(struct qoo_mini *mini) {
	for (int i = 0; i < mini->n; i++) {
		qoo_mirror_destroy(mini->windows[i].mirror);
	}
	mini->n = mini->behind = 0;
}

static void mini_fill(struct qoo_mini *mini) {
	struct qoo_server *server = mini->output->server;
	mini_clear(mini);
	struct qoo_layer *layer;
	for (int pass = ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND;
			pass <= ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM; pass++) {
		wl_list_for_each_reverse(layer, &server->layers, link) {
			if (layer->output == mini->output && layer->mapped && !layer->put_away &&
					(int)layer->layer_surface->current.layer == pass) {
				struct wlr_scene_node *node = &layer->scene->tree->node;
				mini_add(mini, node, node->x, node->y, 1);
			}
		}
	}
	mini->behind = mini->n;
	wlr_scene_node_raise_to_top(&mini->band->node);
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		if (on_desktop(toplevel, mini->output, mini->desktop) && !toplevel->minimized) {
			struct wlr_box frame;
			struct qoo_map map = {0, 0, 1};
			qoo_toplevel_frame_box(toplevel, &frame);
			if (qoo_toplevel_on_plane(toplevel)) {
				qoo_plane_map(mini->output, mini->desktop, &map);
			}
			mini_add(mini, &toplevel->tree->node, map.x + frame.x * map.zoom,
				map.y + frame.y * map.zoom, map.zoom);
		}
	}
	if (qoo_plane_on(mini->output, mini->desktop)) {
		wlr_scene_node_raise_to_top(&mini->band->node); // (they go under the panel)
	}
	mini->sum = desktop_sum(mini->output, mini->desktop);
}

void qoo_mini_place(struct qoo_mini *mini, double x, double y, double alpha) {
	mini->x = x;
	mini->y = y;
	mini->alpha = alpha;
	struct wlr_box clip = {(int)round(x), (int)round(y), mini->w, mini->h}, seen;
	/* (Above or beside the screen, while it is on its way in: not there.) */
	bool there = wlr_box_intersection(&seen, &clip, &mini->output->box);
	wlr_scene_node_set_enabled(&mini->tree->node, there);
	if (!there) {
		return;
	}
	double scale = (double)mini->w / mini->output->box.width;
	qoo_piece_place(&mini->card, clip.x, clip.y, 1, alpha, &seen);
	int panel = mini->output->server->panel_height;
	struct wlr_box band = {clip.x, clip.y, mini->w, (int)ceil(panel * scale)};
	bool shown = panel > 0 && !qoo_desktop_full(mini->output, mini->desktop) &&
		wlr_box_intersection(&band, &band, &seen);
	wlr_scene_node_set_enabled(&mini->band->node, shown);
	if (shown) {
		const float color[4] = {0.05f * alpha, 0.055f * alpha, 0.075f * alpha,
			0.92f * alpha};
		wlr_scene_rect_set_size(mini->band, band.width, band.height);
		wlr_scene_rect_set_color(mini->band, color);
		wlr_scene_node_set_position(&mini->band->node, band.x, band.y);
	}
	for (int i = 0; i < mini->n; i++) {
		struct mini_window *window = &mini->windows[i];
		qoo_mirror_place(window->mirror, clip.x + window->x * scale,
			clip.y + window->y * scale, scale * window->scale, scale * window->scale,
			alpha, &seen);
	}
}

/* `width` wide, and as high as the screen's shape makes it. */
struct qoo_mini *qoo_mini_create(struct wlr_scene_tree *parent,
		struct qoo_output *output, int desktop, int width) {
	struct qoo_mini *mini = calloc(1, sizeof(*mini));
	mini->output = output;
	mini->desktop = desktop;
	mini->w = width;
	mini->h = (int)round((double)width * output->box.height / output->box.width);
	if (mini->h < 1) {
		mini->h = 1;
	}
	mini->tree = wlr_scene_tree_create(parent);
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(mini->w, mini->h, &buffer);
	if (cr) {
		qoo_wallpaper_paint(cr, output, 0, 0, mini->w, mini->h);
		qoo_canvas_end(cr);
	}
	qoo_piece_set(&mini->card, mini->tree, buffer);
	const float none[4] = {0};
	mini->band = wlr_scene_rect_create(mini->tree, 1, 1, none);
	mini_fill(mini);
	return mini;
}

/* Bring it up to date with the desktop. */
void qoo_mini_refresh(struct qoo_mini *mini) {
	if (mini->sum != desktop_sum(mini->output, mini->desktop)) {
		mini_fill(mini);
		qoo_mini_place(mini, mini->x, mini->y, mini->alpha);
	}
}

void qoo_mini_destroy(struct qoo_mini *mini) {
	if (mini) {
		mini_clear(mini);
		free(mini->windows);
		wlr_scene_node_destroy(&mini->tree->node);
		free(mini);
	}
}

/* ---- the overview ------------------------------------------------------------ */

struct ov_window {
	uint32_t id;
	int desktop;
	bool minimized;
	struct wlr_box frame; // where it is among the others, and how big
	struct wlr_box from;  // where it is seen
	struct wlr_box slot;  // and where it goes here
	struct qoo_mirror *mirror;
	struct qoo_piece label;
};

struct ov_desktop {
	struct qoo_mini *mini;
	struct wlr_box box;
	struct qoo_piece label;
	uint64_t sum;
};

struct qoo_overview {
	struct qoo_server *server;
	struct qoo_output *output;
	struct wlr_scene_tree *tree, *spread, *strip, *over;
	struct qoo_mirror *behind[4]; // backgrounds other programs draw
	int nbehind;
	struct wlr_scene_rect *dim, *shelf;
	int shelf_y, shelf_h;

	struct ov_desktop desktops[QOO_MAX_DESKTOPS];
	int ndesktops;
	uint64_t names; // what they are called and coloured, summed up
	struct qoo_piece plus, cross;
	struct wlr_box plus_box; // empty: there are as many as there can be
	struct ov_window *windows;
	int nwindows;
	struct qoo_piece empty;
	struct wlr_scene_rect *ring[4], *lit[4]; // round the window, and the desktop

	double open;      // 0: the desktop as it is, 1: all of this
	double open_from, open_to;
	double pos;       // the desktop in the middle (between two, on the way)
	double pos_from, pos_to;
	struct qoo_anim *opening, *turning;
	bool closing;
	bool held;        // by somebody's fingers

	uint32_t by;       // whoever opened it
	uint32_t selected; // a window, for the keys and the ring
	int hot;           // the desktop pointed at; ndesktops: the plus
	uint32_t drag_cursor, drag_window, drag_opening;
	int drag_desktop;  // the one it was on
	double drag_x, drag_y, at_x, at_y;
	bool dragging;
	uint32_t touched;
	struct wl_event_source *timer;
};

static uint64_t names_sum(struct qoo_output *output) {
	uint64_t sum = 0xcbf29ce484222325u;
	for (int d = 0; d < output->ndesktops; d++) {
		char label[160];
		qoo_desktop_label(output, d, label, sizeof(label));
		for (const char *p = label; *p; p++) {
			sum = (sum ^ (unsigned char)*p) * 0x100000001b3u;
		}
		sum = (sum ^ output->desktop_color[d] ^ (d + 1)) * 0x100000001b3u;
	}
	return sum;
}

static void ring_create(struct wlr_scene_rect **ring, struct wlr_scene_tree *tree) {
	const float none[4] = {0};
	for (int i = 0; i < 4; i++) {
		ring[i] = wlr_scene_rect_create(tree, 1, 1, none);
		wlr_scene_node_set_enabled(&ring[i]->node, false);
	}
}

/* A frame round a box, `thick` wide and just outside it. */
static void ring_place(struct wlr_scene_rect **ring, const struct wlr_box *box,
		int thick, const float *color, double alpha, const struct wlr_box *clip) {
	struct wlr_box sides[4] = {
		{box->x - thick, box->y - thick, box->width + 2 * thick, thick},
		{box->x - thick, box->y + box->height, box->width + 2 * thick, thick},
		{box->x - thick, box->y, thick, box->height},
		{box->x + box->width, box->y, thick, box->height},
	};
	float shade[4];
	for (int c = 0; c < 4; c++) {
		shade[c] = (float)(color[c] * alpha);
	}
	for (int i = 0; i < 4; i++) {
		bool seen = alpha > 0.01 && wlr_box_intersection(&sides[i], &sides[i], clip);
		wlr_scene_node_set_enabled(&ring[i]->node, seen);
		if (seen) {
			wlr_scene_rect_set_size(ring[i], sides[i].width, sides[i].height);
			wlr_scene_rect_set_color(ring[i], shade);
			wlr_scene_node_set_position(&ring[i]->node, sides[i].x, sides[i].y);
		}
	}
}

static void ring_hide(struct wlr_scene_rect **ring) {
	for (int i = 0; i < 4; i++) {
		wlr_scene_node_set_enabled(&ring[i]->node, false);
	}
}

static const float color_label[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float color_label_dim[4] = {0.70f, 0.72f, 0.77f, 1.0f};
static const float color_lit[4] = {0.95f, 0.96f, 0.98f, 1.0f};

/* ---- where everything goes ---------------------------------------------------- */

static int by_height(const void *a, const void *b) {
	const struct ov_window *const *p = a, *const *q = b;
	int y = (*p)->frame.y + (*p)->frame.height / 2;
	int z = (*q)->frame.y + (*q)->frame.height / 2;
	return y != z ? (y > z) - (y < z) : ((*p)->id > (*q)->id) - ((*p)->id < (*q)->id);
}

static int by_side(const void *a, const void *b) {
	const struct ov_window *const *p = a, *const *q = b;
	int x = (*p)->frame.x + (*p)->frame.width / 2;
	int z = (*q)->frame.x + (*q)->frame.width / 2;
	return x != z ? (x > z) - (x < z) : ((*p)->id > (*q)->id) - ((*p)->id < (*q)->id);
}

/* Spread windows over an area: in rows, each about where it is on its
 * desktop, all made smaller by as much and by as little as will do. */
static void spread_out(struct ov_window **windows, int n, const struct wlr_box *area) {
	const int gap = 36;
	double best = 0;
	int best_rows = 1;
	qsort(windows, (size_t)n, sizeof(*windows), by_height);
	for (int rows = 1; rows <= n; rows++) {
		int per = (n + rows - 1) / rows, high = 0;
		double scale = 0.85;
		for (int r = 0; r < rows; r++) {
			int wide = 0, tall = 0, k = 0;
			for (int i = r * per; i < n && i < (r + 1) * per; i++, k++) {
				wide += windows[i]->frame.width;
				if (windows[i]->frame.height > tall) {
					tall = windows[i]->frame.height;
				}
			}
			high += tall;
			if (wide > 0) {
				scale = fmin(scale, (double)(area->width - gap * (k - 1)) / wide);
			}
		}
		if (high > 0) {
			scale = fmin(scale,
				(double)(area->height - rows * LABEL_H - gap * (rows - 1)) / high);
		}
		if (scale > best) {
			best = scale;
			best_rows = rows;
		}
	}
	if (best <= 0) {
		best = 0.02; // (more than there is room for: tiny, but there)
	}
	int per = (n + best_rows - 1) / best_rows;
	double high = 0;
	for (int r = 0; r * per < n; r++) {
		int tall = 0;
		for (int i = r * per; i < n && i < (r + 1) * per; i++) {
			tall = windows[i]->frame.height > tall ? windows[i]->frame.height : tall;
		}
		high += tall * best + LABEL_H + (r > 0 ? gap : 0);
	}
	double y = area->y + (area->height - high) / 2;
	for (int r = 0; r * per < n; r++) {
		int count = n - r * per < per ? n - r * per : per, tall = 0;
		double wide = gap * (count - 1);
		struct ov_window **row = windows + r * per;
		qsort(row, (size_t)count, sizeof(*row), by_side);
		for (int i = 0; i < count; i++) {
			wide += row[i]->frame.width * best;
			tall = row[i]->frame.height > tall ? row[i]->frame.height : tall;
		}
		double x = area->x + (area->width - wide) / 2;
		for (int i = 0; i < count; i++) {
			struct wlr_box *slot = &row[i]->slot;
			slot->width = (int)fmax(1, row[i]->frame.width * best);
			slot->height = (int)fmax(1, row[i]->frame.height * best);
			slot->x = (int)x;
			slot->y = (int)(y + (tall * best - slot->height) / 2);
			x += row[i]->frame.width * best + gap;
		}
		y += tall * best + LABEL_H + gap;
	}
}

static struct ov_window *window_by_id(struct qoo_overview *ov, uint32_t id) {
	for (int i = 0; id && i < ov->nwindows; i++) {
		if (ov->windows[i].id == id) {
			return &ov->windows[i];
		}
	}
	return NULL;
}

/* Is that one of those that are there side by side? */
static bool on_show(struct qoo_overview *ov, uint32_t id) {
	struct ov_window *window = window_by_id(ov, id);
	return window && window->desktop == ov->output->desktop;
}

/* Where a window is drawn now. */
static void window_box(struct qoo_overview *ov, struct ov_window *window,
		double *x, double *y, double *w, double *h, double *alpha) {
	struct wlr_box *slot = &window->slot, *frame = &window->from;
	double off = (window->desktop - ov->pos) * ov->output->box.width;
	bool home = window->desktop == ov->output->desktop && !window->minimized;
	double t = home ? ov->open : 1;
	*x = between(frame->x, slot->x, t) + off;
	*y = between(frame->y, slot->y, t);
	*w = between(frame->width, slot->width, t);
	*h = between(frame->height, slot->height, t);
	*alpha = home ? 1 : ov->open;
}

static void overview_place(struct qoo_overview *ov) {
	struct wlr_box *screen = &ov->output->box;
	double o = within(ov->open, 0, 1);
	const float dim[4] = {0.02f * o, 0.025f * o, 0.045f * o, 0.66f * o};
	wlr_scene_rect_set_color(ov->dim, dim);
	double rise = (1 - o) * (ov->shelf_y + ov->shelf_h - screen->y);
	struct wlr_box shelf = {screen->x, (int)(ov->shelf_y - rise), screen->width,
		ov->shelf_h};
	bool shelved = o > 0.01 && wlr_box_intersection(&shelf, &shelf, screen);
	wlr_scene_node_set_enabled(&ov->shelf->node, shelved);
	if (shelved) {
		const float shade[4] = {0, 0, 0, 0.28f * o};
		wlr_scene_rect_set_size(ov->shelf, shelf.width, shelf.height);
		wlr_scene_rect_set_color(ov->shelf, shade);
		wlr_scene_node_set_position(&ov->shelf->node, shelf.x, shelf.y);
	}

	/* The strip. The frame round the desktop that is showing travels. */
	struct wlr_box lit = {0};
	for (int d = 0; d < ov->ndesktops; d++) {
		struct ov_desktop *desktop = &ov->desktops[d];
		qoo_mini_place(desktop->mini, desktop->box.x, desktop->box.y - rise, o);
		qoo_piece_place(&desktop->label, desktop->box.x +
			(desktop->box.width - desktop->label.w) / 2.0,
			desktop->box.y + desktop->box.height + 7 - rise, 1, o, screen);
		if (d <= ov->pos || d == 0) {
			lit = desktop->box;
			if (d + 1 < ov->ndesktops && ov->pos > d) {
				lit.x = (int)between(lit.x, ov->desktops[d + 1].box.x, ov->pos - d);
			}
		}
	}
	lit.y -= (int)rise;
	uint32_t tint = ov->output->desktop_color[ov->output->desktop];
	const float tinted[4] = {((tint >> 16) & 0xff) / 255.0f,
		((tint >> 8) & 0xff) / 255.0f, (tint & 0xff) / 255.0f, 1.0f};
	ring_place(ov->lit, &lit, 3, tint ? tinted : color_lit, o, screen);
	if (!wlr_box_empty(&ov->plus_box)) {
		qoo_piece_place(&ov->plus, ov->plus_box.x, ov->plus_box.y - rise, 1,
			o * (ov->hot == ov->ndesktops ? 1 : 0.65), screen);
	}
	bool crossed = ov->hot >= 0 && ov->hot < ov->ndesktops && !ov->dragging &&
		qoo_desktop_removable(ov->output, ov->hot) && o > 0.9;
	qoo_piece_place(&ov->cross, crossed ? ov->desktops[ov->hot].box.x - 9 : 0,
		crossed ? ov->desktops[ov->hot].box.y - 9 : 0, 1, crossed ? 1 : 0, screen);

	/* The windows. */
	bool any = false;
	for (int i = 0; i < ov->nwindows; i++) {
		struct ov_window *window = &ov->windows[i];
		double x, y, w, h, alpha;
		window_box(ov, window, &x, &y, &w, &h, &alpha);
		bool dragged = ov->dragging && ov->drag_window == window->id;
		if (dragged) {
			double small = fmin(1, 220.0 / w);
			x = ov->at_x - (ov->drag_x - x) * small;
			y = ov->at_y - (ov->drag_y - y) * small;
			w *= small;
			h *= small;
			alpha = 0.85;
		}
		bool here = fabs(window->desktop - ov->pos) < 1;
		if (window->minimized) {
			alpha *= 0.55;
		}
		qoo_mirror_place(window->mirror, x, y, w / window->frame.width,
			h / window->frame.height, here ? alpha : 0, screen);
		double off = fabs(window->desktop - ov->pos);
		qoo_piece_place(&window->label, x + (w - window->label.w) / 2.0, y + h + 8, 1,
			dragged ? 0 : within((1 - 2 * off) * (o * 1.6 - 0.6), 0, 1), screen);
		any = any || window->desktop == ov->output->desktop;
		if (window->id == ov->selected && !dragged && off < 0.02) {
			struct qoo_cursor *by = qoo_cursor_by_id(ov->server, ov->by);
			struct wlr_box box = {(int)round(x), (int)round(y), (int)round(w),
				(int)round(h)};
			ring_place(ov->ring, &box, 4, by ? by->color : color_lit,
				within(o * 2 - 1, 0, 1), screen);
			any = true;
		} else if (window->id == ov->selected) {
			ring_hide(ov->ring);
		}
	}
	if (!window_by_id(ov, ov->selected)) {
		ring_hide(ov->ring);
	}
	struct wlr_box *usable = &ov->output->usable;
	qoo_piece_place(&ov->empty, usable->x + (usable->width - ov->empty.w) / 2.0,
		(ov->shelf_y + ov->shelf_h + usable->y + usable->height) / 2.0 - 20, 1,
		any ? 0 : o, screen);
	wlr_output_schedule_frame(ov->output->wlr_output);
}

/* ---- what is in it -------------------------------------------------------------- */

static void windows_clear(struct qoo_overview *ov) {
	for (int i = 0; i < ov->nwindows; i++) {
		qoo_mirror_destroy(ov->windows[i].mirror);
		qoo_piece_drop(&ov->windows[i].label);
	}
	free(ov->windows);
	ov->windows = NULL;
	ov->nwindows = 0;
}

/* "[icon] title", under a window. */
static struct wlr_buffer *window_label(struct qoo_toplevel *toplevel, int most) {
	const char *title = qoo_toplevel_title(toplevel);
	char text[200];
	snprintf(text, sizeof(text), "%.120s%s", title,
		toplevel->minimized ? "  \xc2\xb7  minimized" : "");
	int tw, th;
	most = most < 90 ? 90 : most > 340 ? 340 : most;
	qoo_text_size("Sans 10", text, most - 40, &tw, &th);
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(tw + 40, 26, &buffer);
	if (!cr) {
		return NULL;
	}
	qoo_rounded_rect(cr, 0, 0, tw + 40, 26, 7);
	cairo_set_source_rgba(cr, 0.06, 0.065, 0.09, 0.85);
	cairo_fill(cr);
	qoo_window_icon(cr, toplevel, 7, 4, 18);
	qoo_text_draw(cr, "Sans 10", text, 31, (26 - th) / 2.0, most - 40, color_label);
	qoo_canvas_end(cr);
	return buffer;
}

/* The windows of every desktop, each in its place. */
static void windows_fill(struct qoo_overview *ov) {
	struct qoo_output *output = ov->output;
	wlr_scene_node_set_enabled(&ov->spread->node, false);
	windows_clear(ov);
	struct qoo_toplevel *toplevel;
	int n = 0;
	wl_list_for_each(toplevel, &ov->server->toplevels, link) {
		n += toplevel->mapped && toplevel->output == output && !toplevel->widget;
	}
	ov->windows = calloc((size_t)n + 1, sizeof(*ov->windows));
	struct wlr_box area = output->usable;
	int top = ov->shelf_y + ov->shelf_h + 26;
	area.height = area.y + area.height - 20 - top;
	area.y = top;
	area.x += 48;
	area.width -= 96;
	if (area.height < 60) {
		area.height = 60;
	}
	/* (From the back to the front, as they are drawn.) */
	wl_list_for_each_reverse(toplevel, &ov->server->toplevels, link) {
		if (!toplevel->mapped || toplevel->output != output || toplevel->widget) {
			continue; // (a widget is in the small picture of its desktop)
		}
		struct ov_window *window = &ov->windows[ov->nwindows++];
		window->id = toplevel->id;
		window->desktop = toplevel->sticky ? output->desktop : toplevel->desktop;
		window->minimized = toplevel->minimized;
		qoo_toplevel_frame_box(toplevel, &window->frame);
		window->frame.width = window->frame.width > 0 ? window->frame.width : 1;
		window->frame.height = window->frame.height > 0 ? window->frame.height : 1;
		window->from = window->frame;
		if (qoo_toplevel_on_plane(toplevel)) {
			struct qoo_map map;
			qoo_plane_map(output, toplevel->desktop, &map);
			qoo_map_box(&map, &window->from);
		}
		window->mirror = qoo_mirror_create(ov->spread, &toplevel->tree->node,
			QOO_COPY_ALL);
	}
	for (int d = 0; d < output->ndesktops; d++) {
		struct ov_window *row[256];
		int k = 0;
		for (int i = 0; i < ov->nwindows && k < 256; i++) {
			if (ov->windows[i].desktop == d) {
				row[k++] = &ov->windows[i];
			}
		}
		if (k > 0) {
			spread_out(row, k, &area);
		}
	}
	for (int i = 0; i < ov->nwindows; i++) {
		struct ov_window *window = &ov->windows[i];
		toplevel = qoo_toplevel_by_id(ov->server, window->id);
		qoo_piece_set(&window->label, ov->spread,
			window_label(toplevel, window->slot.width));
	}
	wlr_scene_node_set_enabled(&ov->spread->node, true);
}

static struct wlr_buffer *plus_buffer(int w, int h) {
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(w, h, &buffer);
	if (!cr) {
		return NULL;
	}
	cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
	cairo_paint(cr);
	cairo_set_source_rgba(cr, 0.93, 0.94, 0.96, 1);
	cairo_set_line_width(cr, 2.5);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_move_to(cr, w / 2.0 - 9, h / 2.0);
	cairo_line_to(cr, w / 2.0 + 9, h / 2.0);
	cairo_move_to(cr, w / 2.0, h / 2.0 - 9);
	cairo_line_to(cr, w / 2.0, h / 2.0 + 9);
	cairo_stroke(cr);
	qoo_canvas_end(cr);
	return buffer;
}

static struct wlr_buffer *cross_buffer(void) {
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(22, 22, &buffer);
	if (!cr) {
		return NULL;
	}
	cairo_arc(cr, 11, 11, 10, 0, 6.2832);
	cairo_set_source_rgba(cr, 0.16, 0.17, 0.21, 0.97);
	cairo_fill_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.35);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
	cairo_set_source_rgba(cr, 0.93, 0.94, 0.96, 1);
	cairo_set_line_width(cr, 1.8);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_move_to(cr, 7.5, 7.5);
	cairo_line_to(cr, 14.5, 14.5);
	cairo_move_to(cr, 14.5, 7.5);
	cairo_line_to(cr, 7.5, 14.5);
	cairo_stroke(cr);
	qoo_canvas_end(cr);
	return buffer;
}

/* The strip along the top: as big as they fit, up to a comfortable size. */
static void strip_fill(struct qoo_overview *ov) {
	struct qoo_output *output = ov->output;
	for (int d = 0; d < ov->ndesktops; d++) {
		qoo_mini_destroy(ov->desktops[d].mini);
		ov->desktops[d].mini = NULL;
		qoo_piece_drop(&ov->desktops[d].label);
	}
	int n = output->ndesktops, gap = 20;
	ov->ndesktops = n;
	bool more = n < QOO_MAX_DESKTOPS;
	double shape = (double)output->box.height / output->box.width;
	double w = within(output->box.height * 0.15, 80, 190) / shape;
	double room = output->box.width - 80 - (more ? 0.5 * w + gap : 0) - gap * (n - 1);
	if (w * n > room) {
		w = (output->box.width - 80 - gap * (more ? n : n - 1)) / (n + (more ? 0.5 : 0));
	}
	w = w < 40 ? 40 : floor(w);
	double all = n * w + (n - 1) * gap + (more ? gap + floor(w / 2) : 0);
	int x = output->box.x + (int)((output->box.width - all) / 2);
	int y = output->usable.y + 18, h = (int)round(w * shape);
	ov->shelf_y = output->usable.y;
	ov->shelf_h = 18 + h + LABEL_H;
	for (int d = 0; d < n; d++) {
		struct ov_desktop *desktop = &ov->desktops[d];
		desktop->box = (struct wlr_box){x, y, (int)w, h};
		desktop->mini = qoo_mini_create(ov->strip, output, d, (int)w);
		char name[160], label[180];
		qoo_desktop_label(output, d, name, sizeof(name));
		snprintf(label, sizeof(label), "%s%s", output->desktop_names[d][0] ||
			output->desktop_owner[d] ? "" : "Desktop ", name);
		qoo_piece_set(&desktop->label, ov->strip, qoo_draw_text(label, "Sans 9",
			d == output->desktop ? color_label : color_label_dim, NULL,
			(int)w + gap - 6, 0, 0));
		x += (int)w + gap;
	}
	ov->plus_box = more ? (struct wlr_box){x, y, (int)(w / 2), h} : (struct wlr_box){0};
	qoo_piece_set(&ov->plus, ov->strip, plus_buffer((int)(w / 2), h));
	wlr_scene_node_set_enabled(&ov->plus.node->node, more);
	ov->names = names_sum(output);
}

/* The one to have ready for the keys: where the person was, or the one in
 * front. */
static void overview_select(struct qoo_overview *ov, struct qoo_cursor *cursor) {
	ov->selected = 0;
	if (cursor && cursor->focus && !cursor->focus->widget &&
			on_desktop(cursor->focus, ov->output, ov->output->desktop)) {
		ov->selected = cursor->focus->id;
		return;
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &ov->server->toplevels, link) {
		if (on_desktop(toplevel, ov->output, ov->output->desktop) &&
				!toplevel->minimized && !toplevel->widget) {
			ov->selected = toplevel->id;
			return;
		}
	}
}

/* Have there been changes? Then it shows them. */
static void overview_refresh(struct qoo_overview *ov) {
	struct qoo_output *output = ov->output;
	bool changed = false;
	if (ov->ndesktops != output->ndesktops) {
		/* (They have other numbers now: no way from one to the next.) */
		qoo_anim_cancel(ov->turning);
		ov->turning = NULL;
		ov->pos = ov->pos_to = output->desktop;
	}
	if (ov->ndesktops != output->ndesktops || ov->names != names_sum(output)) {
		strip_fill(ov);
		ov->hot = -1;
		changed = true;
	}
	for (int d = 0; d < ov->ndesktops; d++) {
		uint64_t sum = desktop_sum(output, d);
		if (sum != ov->desktops[d].sum) {
			ov->desktops[d].sum = sum;
			changed = true;
		}
		qoo_mini_refresh(ov->desktops[d].mini);
	}
	if (changed) {
		windows_fill(ov);
		if (!on_show(ov, ov->selected)) {
			overview_select(ov, qoo_cursor_by_id(ov->server, ov->by));
		}
		overview_place(ov);
	}
}

/* ---- opening and closing --------------------------------------------------------- */

static void overview_destroy(struct qoo_overview *ov) {
	struct qoo_server *server = ov->server;
	ov->output->overview = NULL;
	qoo_anim_cancel(ov->opening);
	qoo_anim_cancel(ov->turning);
	wl_event_source_remove(ov->timer);
	qoo_stage_backdrop_back(ov->output);
	wlr_scene_node_set_enabled(&ov->tree->node, false);
	windows_clear(ov);
	for (int i = 0; i < ov->nbehind; i++) {
		qoo_mirror_destroy(ov->behind[i]);
	}
	for (int d = 0; d < ov->ndesktops; d++) {
		qoo_mini_destroy(ov->desktops[d].mini);
	}
	wlr_scene_node_destroy(&ov->tree->node); // (and all that is in it)
	qoo_plane_touch(ov->output);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->scroll_overview == ov) {
			cursor->scroll_overview = NULL;
		}
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	free(ov);
	qoo_panel_update(server);
}

/* At once, without any ceremony. */
void qoo_overview_drop(struct qoo_output *output) {
	if (output->overview) {
		overview_destroy(output->overview);
	}
}

/* The whole group moves together. Keep its copies out of the scene while
 * placing their pieces, so wlroots need only find what is visible at the old
 * and new positions. Nothing is drawn in between. */
static void overview_animate(struct qoo_overview *ov, bool move_strip) {
	wlr_scene_node_set_enabled(&ov->spread->node, false);
	if (move_strip) {
		wlr_scene_node_set_enabled(&ov->strip->node, false);
	}
	overview_place(ov);
	if (move_strip) {
		wlr_scene_node_set_enabled(&ov->strip->node, true);
	}
	wlr_scene_node_set_enabled(&ov->spread->node, true);
}

static void open_step(void *data, double t) {
	struct qoo_overview *ov = data;
	ov->open = between(ov->open_from, ov->open_to, t);
	overview_animate(ov, true);
}

static void open_done(void *data) {
	struct qoo_overview *ov = data;
	ov->opening = NULL;
	if (ov->closing) {
		overview_destroy(ov);
	}
}

static void overview_go(struct qoo_overview *ov, double to) {
	qoo_anim_cancel(ov->opening);
	ov->opening = NULL;
	ov->held = false;
	ov->open_from = ov->open;
	ov->open_to = to;
	if (qoo_anim_can(ov->output)) {
		ov->opening = qoo_anim_start(ov->output,
			(int)(OVERVIEW_MS * (0.4 + 0.6 * fabs(to - ov->open))), open_step,
			open_done, ov);
	} else {
		open_step(ov, 1);
		open_done(ov); // (which may be the end of it)
	}
}

static int overview_tick(void *data) {
	struct qoo_overview *ov = data;
	struct qoo_server *server = ov->server;
	/* The desktop that is showing goes on, though it is covered: its apps
	 * are told to draw as they would be. */
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (on_desktop(toplevel, ov->output, ov->output->desktop) &&
				!toplevel->minimized) {
			wlr_surface_send_frame_done(toplevel->xdg_toplevel->base->surface, &now);
		}
	}
	if (!ov->closing) {
		overview_refresh(ov);
		/* A program that works on this screen cannot see it meanwhile, so
		 * nobody leaves it like this and walks away. */
		struct qoo_cursor *cursor;
		bool waiting = false;
		wl_list_for_each(cursor, &server->cursors, link) {
			struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
			waiting = waiting || (grant && !grant->guest && // (who has their own picture)
				qoo_cursor_output(cursor) == ov->output && !cursor->away);
		}
		const char *idle = getenv("QOO_OVERVIEW_IDLE_MS"); // (for the tests)
		if (waiting && qoo_now_msec() - ov->touched > (idle ? (uint32_t)atoi(idle) : IDLE_MS)) {
			qoo_overview_close(ov->output);
			return 0;
		}
	}
	wl_event_source_timer_update(ov->timer, REFRESH_MS);
	return 0;
}

static struct qoo_overview *overview_new(struct qoo_cursor *cursor,
		struct qoo_output *output) {
	struct qoo_server *server = output->server;
	if (output->overview) {
		return output->overview;
	}
	if (server->locked || output->going || wlr_box_empty(&output->box) ||
			cursor->mode != QOO_MODE_PASSTHROUGH) {
		return NULL;
	}
	qoo_launcher_close(cursor);
	qoo_anim_settle(server, output);
	struct qoo_overview *ov = calloc(1, sizeof(*ov));
	ov->server = server;
	ov->output = output;
	ov->by = cursor->id;
	ov->hot = -1;
	ov->pos = ov->pos_to = output->desktop;
	ov->touched = qoo_now_msec();
	ov->tree = wlr_scene_tree_create(server->layer_stage);
	qoo_stage_backdrop(output, ov->tree);
	struct qoo_layer *layer;
	wl_list_for_each_reverse(layer, &server->layers, link) {
		if (layer->output == output && layer->mapped && !layer->put_away &&
				layer->layer_surface->current.layer ==
				ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND && ov->nbehind < 4) {
			struct wlr_scene_node *node = &layer->scene->tree->node;
			ov->behind[ov->nbehind] = qoo_mirror_create(ov->tree, node, QOO_COPY_ALL);
			qoo_mirror_place(ov->behind[ov->nbehind++], node->x, node->y, 1, 1, 1,
				&output->box);
		}
	}
	const float none[4] = {0};
	ov->dim = wlr_scene_rect_create(ov->tree, output->box.width, output->box.height,
		none);
	wlr_scene_node_set_position(&ov->dim->node, output->box.x, output->box.y);
	ov->shelf = wlr_scene_rect_create(ov->tree, 1, 1, none);
	ov->strip = wlr_scene_tree_create(ov->tree);
	ov->spread = wlr_scene_tree_create(ov->tree);
	ov->over = wlr_scene_tree_create(ov->tree);
	ring_create(ov->ring, ov->over);
	ring_create(ov->lit, ov->over);
	qoo_piece_set(&ov->cross, ov->over, cross_buffer());
	qoo_piece_set(&ov->empty, ov->spread, qoo_draw_text(
		"No windows on this desktop", "Sans 13", color_label_dim, NULL, 0, 0, 0));
	output->overview = ov;
	strip_fill(ov);
	for (int d = 0; d < ov->ndesktops; d++) {
		ov->desktops[d].sum = desktop_sum(output, d);
	}
	windows_fill(ov);
	overview_select(ov, cursor);
	overview_animate(ov, true);
	ov->timer = wl_event_loop_add_timer(server->loop, overview_tick, ov);
	wl_event_source_timer_update(ov->timer, REFRESH_MS);
	struct qoo_cursor *each;
	wl_list_for_each(each, &server->cursors, link) {
		qoo_cursor_update_pointer(each, qoo_now_msec()); // (off the windows)
	}
	return ov;
}

void qoo_overview_open(struct qoo_cursor *cursor) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	struct qoo_overview *ov = output && !output->visit ? overview_new(cursor, output) : NULL;
	if (ov) {
		ov->closing = false;
		overview_go(ov, 1);
	}
}

/* Back to the desktop that is showing. */
void qoo_overview_close(struct qoo_output *output) {
	struct qoo_overview *ov = output->overview;
	if (ov && !ov->closing) {
		ov->closing = true;
		ov->dragging = false;
		ov->drag_window = 0;
		windows_fill(ov); // (each to where it is now, the front one in front)
		overview_go(ov, 0);
	}
}

/* Is somebody looking at all of its desktops? (Not once it is closing.) */
bool qoo_overview_open_on(struct qoo_output *output) {
	return output->overview && !output->overview->closing;
}

void qoo_overview_toggle(struct qoo_cursor *cursor) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	if (output && qoo_overview_open_on(output)) {
		qoo_overview_close(output);
	} else {
		qoo_overview_open(cursor);
	}
}

/* Things may have changed: look, before the next picture. */
void qoo_overview_update(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->overview && !output->overview->closing) {
			overview_refresh(output->overview);
		}
	}
}

static void turn_step(void *data, double t) {
	struct qoo_overview *ov = data;
	ov->pos = between(ov->pos_from, ov->pos_to, t);
	overview_animate(ov, false);
}

static void turn_done(void *data) {
	struct qoo_overview *ov = data;
	ov->turning = NULL;
}

/* The screen has turned to another desktop: so does this. False if it is not
 * open, and the screen itself should be seen to turn. */
bool qoo_overview_follow(struct qoo_output *output) {
	struct qoo_overview *ov = output->overview;
	if (!ov) {
		return false;
	}
	qoo_anim_cancel(ov->turning);
	ov->turning = NULL;
	ov->pos_from = ov->pos;
	ov->pos_to = output->desktop;
	if (ov->ndesktops != output->ndesktops) {
		return true; // (seen to at the next look)
	}
	overview_select(ov, qoo_cursor_by_id(ov->server, ov->by));
	strip_fill(ov);
	windows_fill(ov);
	if (qoo_anim_can(output)) {
		ov->turning = qoo_anim_start(output, OVERVIEW_MS, turn_step, turn_done, ov);
	} else {
		turn_step(ov, 1);
	}
	return true;
}

/* ---- pointers and keys ------------------------------------------------------------- */

/* The overview a cursor is in: that of the screen it is on, if it is one of
 * somebody there. */
struct qoo_output *qoo_overview_at(struct qoo_cursor *cursor) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	return output && output->overview && !output->overview->closing &&
		!qoo_cursor_roams(cursor) && !cursor->away ? output : NULL;
}

enum ov_part { OV_NONE, OV_WINDOW, OV_DESKTOP, OV_CROSS, OV_PLUS, OV_MOVING };

static enum ov_part overview_hit(struct qoo_overview *ov, double lx, double ly,
		uint32_t *id) {
	if (ov->hot >= 0 && ov->hot < ov->ndesktops && qoo_desktop_removable(ov->output, ov->hot)) {
		struct wlr_box *box = &ov->desktops[ov->hot].box;
		if (hypot(lx - (box->x + 2), ly - (box->y + 2)) < 12) {
			*id = (uint32_t)ov->hot;
			return OV_CROSS;
		}
	}
	for (int d = 0; d < ov->ndesktops; d++) {
		struct wlr_box box = ov->desktops[d].box;
		box.height += LABEL_H - 6; // (its name counts too)
		if (wlr_box_contains_point(&box, lx, ly)) {
			*id = (uint32_t)d;
			return OV_DESKTOP;
		}
	}
	if (wlr_box_contains_point(&ov->plus_box, lx, ly)) {
		return OV_PLUS;
	}
	/* Below the strip the slots are only where the windows are going. */
	if (ov->opening || ov->held || ov->turning || ov->pos != ov->output->desktop) {
		return OV_MOVING;
	}
	for (int i = 0; i < ov->nwindows; i++) {
		struct ov_window *window = &ov->windows[i];
		struct wlr_box box = window->slot;
		box.height += LABEL_H;
		if (window->desktop == ov->output->desktop &&
				wlr_box_contains_point(&box, lx, ly)) {
			*id = window->id;
			return OV_WINDOW;
		}
	}
	return OV_NONE;
}

void qoo_overview_motion(struct qoo_cursor *cursor, double lx, double ly) {
	struct qoo_overview *ov = qoo_cursor_output(cursor)->overview;
	uint32_t id = 0;
	if (ov->dragging && ov->drag_cursor != cursor->id &&
			qoo_cursor_by_id(ov->server, ov->drag_cursor)) {
		ov->touched = qoo_now_msec();
		return; // (somebody else has a window in their hand: where it goes is theirs)
	}
	enum ov_part part = overview_hit(ov, lx, ly, &id);
	int hot = part == OV_DESKTOP || part == OV_CROSS ? (int)id :
		part == OV_PLUS ? ov->ndesktops : -1;
	uint32_t selected = part == OV_WINDOW ? id : ov->selected;
	bool changed = hot != ov->hot || selected != ov->selected;
	if (ov->at_x != lx || ov->at_y != ly) {
		ov->touched = qoo_now_msec();
	}
	if (ov->drag_window && ov->drag_cursor == cursor->id) {
		if (!ov->dragging && hypot(lx - ov->drag_x, ly - ov->drag_y) > 8) {
			ov->dragging = true;
			struct ov_window *window = window_by_id(ov, ov->drag_window);
			if (window) {
				qoo_mirror_raise(window->mirror);
			}
		}
		changed = changed || ov->dragging;
	}
	if (cursor->buttons_down == 0 || ov->dragging) {
		ov->hot = hot;
		ov->selected = ov->dragging ? ov->selected : selected;
		if (part == OV_WINDOW && !ov->dragging) {
			ov->by = cursor->id; // (the frame round it is in their colour)
		}
	}
	ov->at_x = lx;
	ov->at_y = ly;
	if (changed) {
		overview_place(ov);
	}
}

/* To a window, wherever it is; and that is the end of this. */
static void overview_pick(struct qoo_overview *ov, struct qoo_cursor *cursor,
		uint32_t id) {
	struct qoo_toplevel *toplevel = qoo_toplevel_by_id(ov->server, id);
	struct qoo_output *output = ov->output;
	if (toplevel && toplevel->mapped) {
		qoo_cursor_set_focus(cursor, toplevel);
	}
	qoo_overview_close(output);
}

void qoo_overview_press(struct qoo_cursor *cursor, uint32_t button, double lx,
		double ly) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	struct qoo_overview *ov = output->overview;
	uint32_t id = 0;
	enum ov_part part = overview_hit(ov, lx, ly, &id);
	struct qoo_toplevel *toplevel =
		part == OV_WINDOW ? qoo_toplevel_by_id(ov->server, id) : NULL;
	ov->touched = qoo_now_msec();
	if (button == BTN_RIGHT) {
		if (part == OV_DESKTOP || part == OV_CROSS) {
			qoo_menu_desktop(cursor, output, (int)id);
		} else if (toplevel) {
			qoo_menu_window(cursor, toplevel);
		}
		return;
	}
	/* (They are the same here for whoever comes to this screen: what somebody may do with
	 * them is asked as it is on the desktop, and what the desktops are is for admins.) */
	bool admin = qoo_cursor_admin(cursor);
	if (button == BTN_MIDDLE) {
		if (toplevel && !qoo_may(cursor, toplevel, QOO_CLOSE)) {
			qoo_panel_refused(cursor, toplevel, QOO_CLOSE);
		} else if (toplevel) {
			qoo_toplevel_close(toplevel, cursor);
		}
		return;
	}
	if (button != BTN_LEFT) {
		return;
	}
	struct qoo_toplevel *owner;
	switch (part) {
	case OV_MOVING:
		break;
	case OV_WINDOW:
		/* (Whether it is picked or carried off is seen when it is let go.) */
		if (toplevel && toplevel->mapped &&
				(!ov->drag_window || !qoo_cursor_by_id(ov->server, ov->drag_cursor))) {
			ov->drag_window = id;
			ov->drag_opening = toplevel->opening;
			ov->drag_desktop = toplevel->desktop;
			ov->drag_cursor = cursor->id;
			ov->drag_x = ov->at_x = lx;
			ov->drag_y = ov->at_y = ly;
			ov->dragging = false;
		}
		break;
	case OV_DESKTOP:
		qoo_desktop_go(output, (int)id, cursor, false);
		if (output->desktop == (int)id) { // (it may be kept off that one)
			qoo_overview_close(output);
		}
		break;
	case OV_CROSS:
		owner = qoo_toplevel_by_id(ov->server, output->desktop_owner[id]);
		if (owner && !qoo_may(cursor, owner, QOO_MOVE)) {
			qoo_panel_refused(cursor, owner, QOO_MOVE);
		} else if (owner) {
			qoo_toplevel_set_fullscreen(owner, false, false); // (its desktop goes by itself)
		} else if (admin) {
			qoo_desktop_remove(output, (int)id);
		}
		break;
	case OV_PLUS:
		if (admin) {
			qoo_desktop_insert(output, output->ndesktops, "", 0);
		}
		break;
	default:
		qoo_overview_close(output);
		break;
	}
}

/* A desktop was put in at `index` (by +1) or taken out there (by -1): the one a window
 * is carried from has another number now. (With that one gone, so is where it was: it
 * is not carried any more.) */
void qoo_overview_renumber(struct qoo_output *output, int index, int by) {
	struct qoo_overview *ov = output->overview;
	if (!ov || !ov->drag_window) {
		return;
	}
	if (by < 0 && ov->drag_desktop == index) {
		ov->drag_window = 0;
		ov->dragging = false;
	} else if (ov->drag_desktop > index || (by > 0 && ov->drag_desktop == index)) {
		ov->drag_desktop += by;
	}
}

/* Whoever carries a window there does not do so any more, and has not let go of it
 * anywhere: it stays where it was. */
void qoo_overview_let_go(struct qoo_cursor *cursor) {
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		struct qoo_overview *ov = output->overview;
		if (ov && ov->drag_window && ov->drag_cursor == cursor->id) {
			ov->drag_window = 0;
			ov->dragging = false;
			ov->hot = -1;
			overview_place(ov);
		}
	}
}

/* Even if it opens again before the button comes up. */
void qoo_overview_unmap(struct qoo_toplevel *toplevel) {
	struct qoo_output *output;
	wl_list_for_each(output, &toplevel->server->outputs, link) {
		struct qoo_overview *ov = output->overview;
		if (ov && ov->drag_window == toplevel->id) {
			ov->drag_window = 0;
			ov->dragging = false;
			ov->hot = -1;
		}
	}
}

void qoo_overview_release(struct qoo_cursor *cursor) {
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		struct qoo_overview *ov = output->overview;
		if (!ov || !ov->drag_window || ov->drag_cursor != cursor->id) {
			continue;
		}
		uint32_t id = ov->drag_window;
		bool carried = ov->dragging;
		ov->drag_window = 0;
		ov->dragging = false;
		/* (It may have been closed in their hand, or somebody has sent it to another
		 * screen or desktop. Or it is they who have gone to one.) */
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(ov->server, id);
		bool here = toplevel && toplevel->mapped && toplevel->output == output &&
			toplevel->opening == ov->drag_opening &&
			toplevel->desktop == ov->drag_desktop && qoo_cursor_output(cursor) == output;
		if (!carried && here) {
			overview_pick(ov, cursor, id);
			return;
		}
		uint32_t over = 0; // (where they are now, and not what was lit last)
		enum ov_part part = overview_hit(ov, cursor->wlr_cursor->x, cursor->wlr_cursor->y,
			&over);
		int to = part == OV_DESKTOP || part == OV_CROSS ? (int)over :
			part == OV_PLUS ? ov->ndesktops : -1;
		bool goes = here && carried && !toplevel->sticky && !toplevel->fullscreen;
		if (goes && to >= 0 && !qoo_may(cursor, toplevel, QOO_MOVE)) {
			qoo_panel_refused(cursor, toplevel, QOO_MOVE);
			goes = false;
		}
		if (goes && to == ov->ndesktops && qoo_cursor_admin(cursor) &&
				!wlr_box_empty(&ov->plus_box)) {
			to = qoo_desktop_insert(output, output->ndesktops, "", 0);
		}
		if (goes && to >= 0 && qoo_desktop_open_to(output, to, cursor)) {
			qoo_toplevel_send_to_desktop(toplevel, to);
		}
		overview_refresh(ov);
		overview_place(ov);
		return;
	}
}

static void overview_turn(struct qoo_output *output, struct qoo_cursor *cursor,
		int by) {
	int to = output->desktop + by;
	/* (Past one it is kept off, to the next.) */
	while (to >= 0 && to < output->ndesktops &&
			!qoo_desktop_open_to(output, to, cursor)) {
		to += by;
	}
	qoo_desktop_go(output, to, cursor, false);
}

/* The wheel goes through the desktops, a click at a time. */
void qoo_overview_scroll(struct qoo_cursor *cursor, double delta) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	struct qoo_overview *ov = output->overview;
	ov->touched = qoo_now_msec();
	if (output->swiping) {
		return;
	}
	if (cursor->scroll_overview != ov || delta == 0 ||
			(delta > 0) != (cursor->overview_scroll > 0)) {
		cursor->scroll_overview = ov;
		cursor->overview_scroll = 0;
	}
	cursor->overview_scroll += delta;
	/* (A touchpad has a good deal further to go: it sends a great many.) */
	double way = fabs(delta) >= 15 ? 15 : 60;
	if (fabs(cursor->overview_scroll) >= way) {
		int by = cursor->overview_scroll > 0 ? 1 : -1;
		cursor->overview_scroll = 0;
		overview_turn(output, cursor, by);
	}
}

static void overview_next(struct qoo_overview *ov, int by) {
	int here = -1, first = -1, last = -1, before = -1, after = -1;
	for (int i = 0; i < ov->nwindows; i++) {
		if (ov->windows[i].desktop != ov->output->desktop) {
			continue;
		}
		first = first < 0 ? i : first;
		if (here >= 0 && after < 0) {
			after = i;
		}
		if (ov->windows[i].id == ov->selected) {
			here = i;
			before = last;
		}
		last = i;
	}
	if (first < 0) {
		return;
	}
	int to = here < 0 ? last : by > 0 ? (after >= 0 ? after : first) :
		(before >= 0 ? before : last);
	ov->selected = ov->windows[to].id;
	overview_place(ov);
}

/* A key, from somebody at this screen. (Mod with something has been seen to
 * already.) */
void qoo_overview_key(struct qoo_cursor *cursor, xkb_keysym_t sym, bool shift) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	struct qoo_overview *ov = output->overview;
	ov->touched = qoo_now_msec();
	ov->by = cursor->id;
	switch (sym) {
	case XKB_KEY_Escape:
		qoo_overview_close(output);
		break;
	case XKB_KEY_Left:
	case XKB_KEY_Page_Up:
		overview_turn(output, cursor, -1);
		break;
	case XKB_KEY_Right:
	case XKB_KEY_Page_Down:
		overview_turn(output, cursor, 1);
		break;
	case XKB_KEY_Home:
		qoo_desktop_go(output, 0, cursor, false);
		break;
	case XKB_KEY_End:
		qoo_desktop_go(output, output->ndesktops - 1, cursor, false);
		break;
	case XKB_KEY_Tab:
	case XKB_KEY_ISO_Left_Tab:
		overview_next(ov, shift || sym == XKB_KEY_ISO_Left_Tab ? -1 : 1);
		break;
	case XKB_KEY_Down:
		overview_next(ov, 1);
		break;
	case XKB_KEY_Up:
		overview_next(ov, -1);
		break;
	case XKB_KEY_Return:
	case XKB_KEY_KP_Enter:
	case XKB_KEY_space:
		overview_pick(ov, cursor, on_show(ov, ov->selected) ? ov->selected : 0);
		break;
	default:
		if (sym >= XKB_KEY_1 && sym <= XKB_KEY_9) {
			qoo_desktop_go(output, (int)(sym - XKB_KEY_1), cursor, false);
		}
		break;
	}
}

/* ---- swiping ---------------------------------------------------------------------------- */

/*
 * Three fingers (or four) on a touchpad: sideways the screen follows them to
 * the next desktop, up opens the overview, and down closes it. What is far
 * enough along when they are lifted, or going fast enough, goes on by
 * itself; the rest goes back.
 */
void qoo_swipe_begin(struct qoo_cursor *cursor, uint32_t fingers) {
	if (cursor->swipe.on) {
		qoo_swipe_end(cursor, true); // (its end never came)
	}
	memset(&cursor->swipe, 0, sizeof(cursor->swipe));
	struct qoo_output *output = qoo_cursor_output(cursor);
	if (fingers < 3 || cursor->server->locked || cursor->mode != QOO_MODE_PASSTHROUGH) return;
	if (cursor->own || (output && output->visit)) {
		/* A private picture follows the row in its own bar on release.
		 * It must not slide the monitor or borrow its overview. */
		if (!qoo_own_gesture(cursor, &cursor->swipe.own, true)) return;
	} else {
		if (!output || output->going || output->swiping ||
				(output->overview && output->overview->drag_window) ||
				qoo_grant_dedicated(cursor->server, cursor)) return;
		cursor->swipe.output = output;
		output->swiping = cursor;
	}
	cursor->swipe.on = true;
	cursor->swipe.time = qoo_now_msec();
}

/* How far to the side, in desktops. There is less and less give where there
 * is no other desktop to go to. */
static double swipe_way(struct qoo_cursor *cursor, struct qoo_output *output) {
	double way = within(-cursor->swipe.dx / SWIPE_WAY, -1, 1);
	int to = output->desktop + (way > 0 ? 1 : -1);
	bool open = to >= 0 && to < output->ndesktops &&
		qoo_desktop_open_to(output, to, cursor);
	return open ? way : way * 0.15;
}

void qoo_swipe_update(struct qoo_cursor *cursor, double dx, double dy) {
	struct qoo_output *output = cursor->swipe.output;
	if (!cursor->swipe.on) return;
	if (cursor->server->locked || (output ? output != qoo_cursor_output(cursor) || output->visit :
			!qoo_own_gesture(cursor, &cursor->swipe.own, false))) {
		qoo_swipe_end(cursor, true);
		return;
	}
	uint32_t now = qoo_now_msec(), since = now - cursor->swipe.time;
	cursor->swipe.time = now;
	cursor->swipe.dx += dx;
	cursor->swipe.dy += dy;
	double pace = 1.0 / (since > 0 ? since : 1);
	cursor->swipe.vx = between(cursor->swipe.vx, dx * pace, 0.5);
	cursor->swipe.vy = between(cursor->swipe.vy, dy * pace, 0.5);
	if (!cursor->swipe.way) {
		double x = fabs(cursor->swipe.dx), y = fabs(cursor->swipe.dy);
		if (x < 12 && y < 12) {
			return;
		}
		cursor->swipe.way = x >= y ? 'x' : 'y';
	}
	if (!output) return;
	struct qoo_overview *ov = output->overview;
	if (cursor->swipe.way == 'x') {
		double way = swipe_way(cursor, output);
		if (ov && !ov->closing) {
			if (qoo_anim_on()) {
				qoo_anim_cancel(ov->turning);
				ov->turning = NULL;
				ov->pos = output->desktop + way;
				ov->touched = now;
				overview_animate(ov, false);
			}
		} else if (!ov) {
			qoo_slide_hold(output, way);
		}
		return;
	}
	bool open = ov && !ov->closing && !ov->held;
	if (!cursor->swipe.was && !open && cursor->swipe.dy < 0) {
		cursor->swipe.was = 'c'; // (closed when they began)
	} else if (!cursor->swipe.was) {
		cursor->swipe.was = 'o';
	}
	if (!qoo_anim_on()) {
		return; // (it opens or closes when they are lifted)
	}
	if (cursor->swipe.was == 'c') {
		ov = overview_new(cursor, output);
		if (ov) {
			ov->closing = false; // (it was on its way out: caught)
		}
	}
	if (ov && !ov->closing) {
		qoo_anim_cancel(ov->opening);
		ov->opening = NULL;
		ov->held = true;
		ov->open = within(cursor->swipe.was == 'c' ? -cursor->swipe.dy / SWIPE_RISE :
			1 - cursor->swipe.dy / SWIPE_RISE, 0, 1);
		overview_animate(ov, true);
	}
}

void qoo_swipe_end(struct qoo_cursor *cursor, bool cancelled) {
	struct qoo_output *output = cursor->swipe.output;
	if (!cursor->swipe.on) return;
	cursor->swipe.on = false;
	cursor->swipe.output = NULL;
	if (output) {
		output->swiping = NULL;
		cancelled = cancelled || qoo_cursor_output(cursor) != output || output->visit;
	} else if (cursor->swipe.way != 'x') {
		return;
	}
	if (cursor->server->locked) {
		return;
	}
	struct qoo_overview *ov = output ? output->overview : NULL;
	bool resting = qoo_now_msec() - cursor->swipe.time > 80;
	double vx = resting ? 0 : cursor->swipe.vx, vy = resting ? 0 : cursor->swipe.vy;
	if (cursor->swipe.way == 'x') {
		double way = -cursor->swipe.dx / SWIPE_WAY, speed = -vx;
		int by = cancelled ? 0 : way > 0.35 || (way > 0.05 && speed > 0.5) ? 1 :
			way < -0.35 || (way < -0.05 && speed < -0.5) ? -1 : 0;
		if (!output) {
			struct qoo_cursor *in = qoo_own_gesture(cursor, &cursor->swipe.own, false);
			if (by && in) qoo_own_adjacent(in, by);
			return;
		}
		int from = output->desktop;
		if (by) {
			qoo_desktop_go(output, from + by, cursor, false);
		}
		if (output->desktop == from) { // (not far enough, or nowhere to go)
			if (ov && !ov->closing) {
				qoo_overview_follow(output);
			} else {
				qoo_slide_return(output);
			}
		}
	} else if (cursor->swipe.way == 'y') {
		double up = -cursor->swipe.dy / SWIPE_RISE, speed = -vy;
		bool open = cursor->swipe.was == 'c' ? up > 0.35 || (up > 0.05 && speed > 0.4) :
			!(up < -0.35 || (up < -0.05 && speed < -0.4));
		if (cancelled) {
			open = cursor->swipe.was != 'c';
		}
		if (open && !ov && cursor->swipe.was == 'c') {
			qoo_overview_open(cursor);
		} else if (ov && !ov->closing) {
			if (open) {
				overview_go(ov, 1);
			} else {
				qoo_overview_close(output);
			}
		}
	}
}

/* ---- for the control socket and tests ----------------------------------------------------- */

void qoo_overview_describe(struct qoo_server *server, FILE *out) {
	qoo_overview_update(server);
	fputs("{\"ok\":true,\"screens\":[", out);
	struct qoo_output *output;
	bool first = true;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		struct qoo_overview *ov = output->overview;
		fprintf(out, "%s{\"output\":\"%s\",\"open\":%s,\"moving\":%s,\"desktop\":%d,"
			"\"at\":%.3f,\"desktops\":[", first ? "" : ",", output->wlr_output->name,
			ov && !ov->closing ? "true" : "false",
			qoo_anim_busy(output) ? "true" : "false", output->desktop + 1,
			ov ? ov->pos + 1 : output->desktop + 1.0);
		first = false;
		for (int d = 0; ov && d < ov->ndesktops; d++) {
			struct wlr_box *box = &ov->desktops[d].box;
			fprintf(out, "%s{\"desktop\":%d,\"x\":%d,\"y\":%d,\"width\":%d,"
				"\"height\":%d}", d ? "," : "", d + 1, box->x, box->y, box->width,
				box->height);
		}
		fputs("],\"new\":", out);
		if (ov && !wlr_box_empty(&ov->plus_box)) {
			fprintf(out, "{\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}",
				ov->plus_box.x, ov->plus_box.y, ov->plus_box.width, ov->plus_box.height);
		} else {
			fputs("null", out);
		}
		fputs(",\"windows\":[", out);
		bool first_window = true;
		for (int i = 0; ov && i < ov->nwindows; i++) {
			struct ov_window *window = &ov->windows[i];
			if (window->desktop != output->desktop) {
				continue;
			}
			fprintf(out, "%s{\"id\":%u,\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}",
				first_window ? "" : ",", window->id, window->slot.x, window->slot.y,
				window->slot.width, window->slot.height);
			first_window = false;
		}
		fprintf(out, "],\"selected\":%u}", ov ? ov->selected : 0);
	}
	fputs("]}", out);
}
