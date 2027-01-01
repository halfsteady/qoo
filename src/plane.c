/*
 * Infinite desktops: ones without edges.
 *
 * Any desktop can be one. Its windows lie wherever they were put, on the
 * screen or far off it, and what the screen shows is a view: it is moved
 * about by dragging the empty desktop, and seen from further away or from
 * closer by. A small map in the corner says where everything is. (In the
 * code such a desktop is a plane.)
 *
 * Windows keep the coordinates they have on every other desktop: at 100% a
 * window is exactly where its place says, and that is the real window, with
 * nothing in between. Moving the view moves the windows, all by as much.
 * Seen at another size, or on its way to another place, the desktop is drawn
 * with copies of its windows (anim.c) and the windows themselves are not
 * drawn; and what a pointer is on is looked up where that is among the real
 * ones. So everything can be used at any size, and no app knows of it.
 *
 * The view has its bounds: it stops where the last window would go out of
 * sight, eight screens from where it began at the most, and it does not go
 * further away than it takes to see everything.
 *
 * A program's own cursor does not move what people are looking at. On a
 * desktop that is kept going for it out of sight it may, and that is always
 * at 100% there.
 */
#include <linux/input-event-codes.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <wlr/render/pixman.h>

#include "shell.h"

#define ZOOM_EASY 0.5   // this far away is always allowed
#define SCREENS 8       // how far from where it began, each way
#define KEEP 60         // of the outermost window, this much stays in sight
#define SEEN 24         // how much of a window has to be, to say that it is
#define CLOSE_BY 1500   // windows further off than this are switched off
#define GRID 80
#define GRID_LEAST 44.0
#define EDGE 8          // a window dragged this near the edge moves the view
#define EDGE_WAIT 180
#define EDGE_PACE 16.0  // for each step of the timer
#define EDGE_MS 16

#define WHEEL_MS QOO_QUICK
#define ZOOM_MS QOO_SHORT
#define GO_MS QOO_MEDIUM

#define MAP_W 236
#define MAP_H 150
#define MAP_BAR 32
#define MAP_MARGIN 14
#define MAP_STAY 1800

struct spot { // a view: how far it has travelled, and how big things are in it
	double x, y, zoom;
};

struct plane_copy {
	uint32_t id;
	struct qoo_mirror *mirror;
};

enum map_part { MAP_NONE, MAP_AREA, MAP_OUT, MAP_RESET, MAP_IN, MAP_FIT, MAP_PARTS };

/* What there is on a screen of the infinite desktop it is showing. */
struct qoo_plane {
	struct qoo_server *server;
	struct qoo_output *output;
	struct wlr_scene_tree *holder, *windows; // the windows; the holder is
	                                         // switched off to hide them all
	struct wlr_scene_tree *grid, *copies;
	struct wlr_scene_rect **lines;
	int nlines;
	struct plane_copy *copy;
	int ncopies;
	bool active, copying, dirty;

	/* Pushed about by hand since the last picture, and pinched: to be this big, about
	 * that place (0: it was not). */
	double push_x, push_y;
	double pinch_to, pinch_x, pinch_y;
	int pinch_desktop;

	/* On its way from one view to another (the windows are there already). */
	struct qoo_anim *glide;
	struct spot from, to, at;

	/* The map in the corner. */
	struct wlr_scene_buffer *map;
	struct wlr_box map_box;  // where it is; empty: it is not showing
	struct wlr_box part[MAP_PARTS];
	double map_x, map_y, map_scale; // a place p is at map_x + p * map_scale
	uint64_t map_sum;
	uint32_t map_until;
	int map_hot;
	bool map_held;
	bool map_stale; // it is to be drawn, before the next picture
	struct wl_event_source *map_timer;
};

static double within(double v, double low, double high) {
	return v < low ? low : v > high ? high : v;
}

static double between(double a, double b, double t) {
	return a + (b - a) * t;
}

static struct qoo_plane_state *state(struct qoo_output *output, int desktop) {
	return &output->planes[desktop];
}

bool qoo_plane_on(struct qoo_output *output, int desktop) {
	return output && desktop >= 0 && desktop < output->ndesktops &&
		state(output, desktop)->on;
}

/* Only people kept by name or account have a screen of their own. There
 * are at most QOO_PEOPLE_SLOTS of them, and nobody with a screen can be
 * forgotten. So when asked to make a view we can always find a place. */
struct own_view *qoo_plane_own(struct qoo_output *output, int desktop,
		uint32_t who, bool make) {
	struct own_view *all = state(output, desktop)->own;
	for (int i = 0; i < QOO_PEOPLE_SLOTS; i++) {
		if (all[i].who == who) return &all[i];
	}
	if (make) {
		for (int i = 0; i < QOO_PEOPLE_SLOTS; i++) {
			struct qoo_person *old = all[i].who ?
				qoo_person_by_id(output->server, all[i].who) : NULL;
			if (!old || !old->stays) {
				all[i] = (struct own_view){.who = who};
				return &all[i];
			}
		}
	}
	return NULL;
}

/* Is this window lying on an infinite desktop? (One shown on every desktop is
 * not: it stays on the glass. Nor is a full-screen one, which has a desktop
 * of its own.) */
bool qoo_toplevel_on_plane(struct qoo_toplevel *toplevel) {
	return !toplevel->sticky && !toplevel->fullscreen &&
		qoo_plane_on(toplevel->output, toplevel->desktop);
}

static bool lies_on(struct qoo_toplevel *toplevel, struct qoo_output *output,
		int desktop) {
	return toplevel->output == output && toplevel->desktop == desktop &&
		qoo_toplevel_on_plane(toplevel);
}

/* May this cursor move the view of a desktop? */
static bool may_move(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop) {
	return !cursor || !qoo_cursor_roams(cursor) || desktop != output->desktop;
}

/* ---- from the desktop to the glass and back ------------------------------- */

static void middle(struct qoo_output *output, double *x, double *y) {
	*x = output->usable.x + output->usable.width / 2.0;
	*y = output->usable.y + output->usable.height / 2.0;
}

/* The map of a view, for windows that are where the view has `gone` to. */
static void spot_map(struct qoo_output *output, const struct spot *spot,
		double gone_x, double gone_y, struct qoo_map *map) {
	double cx, cy;
	middle(output, &cx, &cy);
	map->zoom = spot->zoom;
	map->x = cx - (cx + spot->x - gone_x) * spot->zoom;
	map->y = cy - (cy + spot->y - gone_y) * spot->zoom;
}

/* How a desktop is seen on its screen: a point p of it is at x + p * zoom. */
void qoo_plane_map(struct qoo_output *output, int desktop, struct qoo_map *map) {
	*map = (struct qoo_map){0, 0, 1};
	if (qoo_plane_on(output, desktop) && state(output, desktop)->zoom != 1) {
		struct qoo_plane_state *p = state(output, desktop);
		struct spot spot = {p->x + p->rest_x, p->y + p->rest_y, p->zoom};
		spot_map(output, &spot, p->x, p->y, map);
	}
}

/* How far its view has gone from where it began, and its windows with it. */
void qoo_plane_gone(struct qoo_output *output, int desktop, double *x, double *y) {
	*x = qoo_plane_on(output, desktop) ? state(output, desktop)->x : 0;
	*y = qoo_plane_on(output, desktop) ? state(output, desktop)->y : 0;
}

/* The same for the desktop a window is on, as it is drawn now: out of sight
 * nothing is made bigger or smaller. */
void qoo_toplevel_map(struct qoo_toplevel *toplevel, struct qoo_map *map) {
	*map = (struct qoo_map){0, 0, 1};
	if (qoo_toplevel_on_plane(toplevel) && !qoo_toplevel_view(toplevel)) {
		qoo_plane_map(toplevel->output, toplevel->desktop, map);
	}
}

void qoo_map_box(const struct qoo_map *map, struct wlr_box *box) {
	double r = map->x + (box->x + box->width) * map->zoom;
	double b = map->y + (box->y + box->height) * map->zoom;
	box->x = (int)round(map->x + box->x * map->zoom);
	box->y = (int)round(map->y + box->y * map->zoom);
	box->width = (int)round(r) - box->x;
	box->height = (int)round(b) - box->y;
}

/* And back, for a part of the screen. */
void qoo_map_back(const struct qoo_map *map, struct wlr_box *box) {
	struct qoo_map back = {-map->x / map->zoom, -map->y / map->zoom, 1 / map->zoom};
	qoo_map_box(&back, box);
}

/* A point of the screen, for this cursor: where that is among the windows of
 * the desktop it is on. */
void qoo_plane_point(struct qoo_cursor *cursor, double lx, double ly, double *x,
		double *y) {
	if (cursor->guest) { // (and theirs is a point of their picture)
		qoo_audience_spot(cursor->server, cursor->guest, lx, ly, x, y);
		return;
	}
	struct qoo_map map = {0, 0, 1};
	struct qoo_output *output = qoo_cursor_view(cursor) ? NULL :
		qoo_output_at(cursor->server, lx, ly);
	if (output) {
		qoo_plane_map(output, output->desktop, &map);
	}
	*x = (lx - map.x) / map.zoom;
	*y = (ly - map.y) / map.zoom;
}

/* The same as that window has it: one that is on every desktop is on the glass,
 * however an infinite one is looked at. */
void qoo_plane_point_for(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		double lx, double ly, double *x, double *y) {
	if (cursor->guest) {
		qoo_audience_spot_for(cursor->server, cursor->guest, toplevel, lx, ly, x, y);
	} else if (toplevel->sticky) {
		*x = lx;
		*y = ly;
	} else {
		qoo_plane_point(cursor, lx, ly, x, y);
	}
}

/* Is there enough of that window in this cursor's picture to be seen? On a
 * desktop with edges there always is. */
bool qoo_plane_in_view(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (cursor->own) {
		return qoo_own_in_view(cursor, toplevel);
	}
	if (!qoo_toplevel_on_plane(toplevel)) {
		return true;
	}
	struct wlr_box box, seen;
	struct qoo_map map;
	qoo_toplevel_frame_box(toplevel, &box);
	qoo_toplevel_map(toplevel, &map);
	qoo_map_box(&map, &box);
	return wlr_box_intersection(&seen, &box, &toplevel->output->usable) &&
		seen.width >= (box.width < SEEN ? box.width : SEEN) &&
		seen.height >= (box.height < SEEN ? box.height : SEEN);
}

/* What this cursor sees of the desktop it is on, less the panel and bars. */
void qoo_plane_area(struct qoo_cursor *cursor, struct wlr_box *area) {
	if (cursor->own) {
		qoo_own_area(cursor, false, area);
		return;
	}
	if (cursor->fence && cursor->fence->home) {
		*area = cursor->fence->usable;
		return;
	}
	double lx = cursor->wlr_cursor->x, ly = cursor->wlr_cursor->y;
	qoo_output_usable_box(cursor->server, lx, ly, area);
	struct qoo_output *output = qoo_cursor_view(cursor) ? NULL :
		qoo_output_at(cursor->server, lx, ly);
	if (output && !wlr_box_empty(area)) {
		struct qoo_map map;
		qoo_plane_map(output, output->desktop, &map);
		qoo_map_back(&map, area);
	}
}

/* And where a window that it brings along, or (`now`) carries, can be. */
void qoo_plane_area_for(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		bool now, struct wlr_box *area) {
	if (toplevel->sticky && toplevel->output) {
		*area = toplevel->output->usable;
	} else if (cursor->own) {
		qoo_own_area(cursor, now, area);
	} else {
		qoo_plane_area(cursor, area);
	}
}

/* Is that the empty part of an infinite desktop this cursor may move? */
bool qoo_plane_movable(struct qoo_cursor *cursor) {
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	return qoo_plane_on(output, desktop) &&
		(cursor->own || may_move(cursor, output, desktop));
}

/* ---- how far it goes ------------------------------------------------------ */

/* Everything that lies on it, as a box. With nothing on it: the place where
 * the view began. */
static void everything(struct qoo_output *output, int desktop, struct wlr_box *all,
		bool *any) {
	struct qoo_plane_state *p = state(output, desktop);
	*all = output->usable;
	all->x -= (int)p->x;
	all->y -= (int)p->y;
	*any = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (!toplevel->mapped || toplevel->minimized ||
				!lies_on(toplevel, output, desktop)) {
			continue;
		}
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		if (!*any) {
			*all = frame;
			*any = true;
			continue;
		}
		int right = fmax(all->x + all->width, frame.x + frame.width);
		int bottom = fmax(all->y + all->height, frame.y + frame.height);
		all->x = fmin(all->x, frame.x);
		all->y = fmin(all->y, frame.y);
		all->width = right - all->x;
		all->height = bottom - all->y;
	}
}

/* The view that has all of it. */
static struct spot whole(struct qoo_output *output, int desktop) {
	struct qoo_plane_state *p = state(output, desktop);
	struct wlr_box all;
	bool any;
	everything(output, desktop, &all, &any);
	double cx, cy;
	middle(output, &cx, &cy);
	struct spot spot = {all.x + all.width / 2.0 - cx + p->x,
		all.y + all.height / 2.0 - cy + p->y, 1};
	if (any) {
		double w = output->usable.width, h = output->usable.height;
		spot.zoom = fmin((w - fmin(96, w / 8)) / fmax(all.width, 1),
			(h - fmin(96, h / 8)) / fmax(all.height, 1));
		if (all.width <= w && all.height <= h) {
			spot.zoom = 1; // (it is all there as it is)
		}
		spot.zoom = within(spot.zoom, ZOOM_LEAST, 1);
	}
	return spot;
}

static double least_zoom(struct qoo_output *output, int desktop) {
	return fmin(ZOOM_EASY, whole(output, desktop).zoom);
}

/* One way across: keep `v` where something is still in sight. (Or if nothing
 * was to begin with, let it only go nearer.) */
static double bounded(double v, double now, double low, double high, double most) {
	low = fmax(low, -most);
	high = fmin(high, most);
	if (low > high) {
		low = high = (low + high) / 2;
	}
	return within(v, fmin(low, now), fmax(high, now));
}

/* A view that is not further off than it may be. */
static struct spot bound(struct qoo_output *output, int desktop, struct spot spot) {
	struct qoo_plane_state *p = state(output, desktop);
	struct wlr_box all;
	bool any;
	everything(output, desktop, &all, &any);
	double cx, cy;
	middle(output, &cx, &cy);
	double w = output->usable.width, h = output->usable.height;
	double hw = w / 2 / spot.zoom, hh = h / 2 / spot.zoom;
	double kx = fmin(KEEP / spot.zoom, all.width / 2.0);
	double ky = fmin(KEEP / spot.zoom, all.height / 2.0);
	double left = all.x - cx + p->x, top = all.y - cy + p->y;
	spot.x = bounded(spot.x, p->x + p->rest_x, left + kx - hw,
		left + all.width - kx + hw, SCREENS * w);
	spot.y = bounded(spot.y, p->y + p->rest_y, top + ky - hh,
		top + all.height - ky + hh, SCREENS * h);
	return spot;
}

/* Going further away brings things in, it does not lose them: as soon as all
 * of it fits, all of it is there. */
static void gather(struct qoo_output *output, int desktop, struct spot *spot) {
	struct qoo_plane_state *p = state(output, desktop);
	struct wlr_box all;
	bool any;
	everything(output, desktop, &all, &any);
	double cx, cy;
	middle(output, &cx, &cy);
	double hw = output->usable.width / 2.0 / spot->zoom;
	double hh = output->usable.height / 2.0 / spot->zoom;
	double left = all.x - cx + p->x, top = all.y - cy + p->y;
	if (any && all.width <= 2 * hw) {
		spot->x = within(spot->x, left + all.width - hw, left + hw);
	}
	if (any && all.height <= 2 * hh) {
		spot->y = within(spot->y, top + all.height - hh, top + hh);
	}
}

/* ---- drawing it ----------------------------------------------------------- */

static void copies_clear(struct qoo_plane *plane) {
	wlr_scene_node_set_enabled(&plane->copies->node, false);
	for (int i = 0; i < plane->ncopies; i++) {
		qoo_mirror_destroy(plane->copy[i].mirror);
	}
	free(plane->copy);
	plane->copy = NULL;
	plane->ncopies = 0;
}

static void map_hide(struct qoo_plane *plane) {
	if (plane->map) {
		wlr_scene_node_destroy(&plane->map->node);
		plane->map = NULL;
	}
	plane->map_box = (struct wlr_box){0};
	plane->map_sum = 0;
	plane->map_hot = MAP_NONE;
}

static int map_tick(void *data) {
	struct qoo_plane *plane = data;
	qoo_plane_touch(plane->output); // (it is seen then whether it is to go)
	return 0;
}

static struct qoo_plane *plane_get(struct qoo_output *output) {
	if (output->plane || output->going) {
		return output->plane;
	}
	struct qoo_server *server = output->server;
	struct qoo_plane *plane = calloc(1, sizeof(*plane));
	plane->server = server;
	plane->output = output;
	plane->grid = wlr_scene_tree_create(server->layer_plane);
	plane->copies = wlr_scene_tree_create(server->layer_plane);
	plane->holder = wlr_scene_tree_create(server->layer_windows);
	wlr_scene_node_lower_to_bottom(&plane->holder->node);
	plane->windows = wlr_scene_tree_create(plane->holder);
	plane->map_timer = wl_event_loop_add_timer(server->loop, map_tick, plane);
	output->plane = plane;
	return plane;
}

/* The tree the windows of the infinite desktop a screen shows are in. */
struct wlr_scene_tree *qoo_plane_tree(struct qoo_output *output) {
	struct qoo_plane *plane = plane_get(output);
	return plane ? plane->windows : output->server->layer_windows;
}

/* Is it being drawn with copies of the windows? */
bool qoo_plane_copying(struct qoo_output *output) {
	return output && output->plane && output->plane->active && output->plane->copying;
}

/* Should the window itself be in the scene, being where it is? Far away it
 * is not: it would be on some other screen, or on what is drawn out of
 * sight. */
bool qoo_plane_near(struct qoo_toplevel *toplevel) {
	struct qoo_output *output = toplevel->output;
	if (qoo_plane_copying(output) && toplevel->desktop == output->desktop) {
		return true; // (none is drawn, and each can be clicked)
	}
	struct wlr_box frame, box = output->box;
	qoo_toplevel_frame_box(toplevel, &frame);
	box.x -= CLOSE_BY;
	box.y -= CLOSE_BY;
	box.width += 2 * CLOSE_BY;
	box.height += 2 * CLOSE_BY;
	return wlr_box_intersection(&frame, &frame, &box);
}

static bool drawn_on(struct qoo_toplevel *toplevel, struct qoo_output *output) {
	return toplevel->mapped && !toplevel->minimized &&
		lies_on(toplevel, output, output->desktop);
}

/* Is one of its windows over the edge, where another screen is? That screen
 * has its own things to show. */
static bool overhangs(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	if (wl_list_length(&server->outputs) < 2) {
		return false;
	}
	struct qoo_toplevel *toplevel;
	struct qoo_output *other;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (!drawn_on(toplevel, output)) {
			continue;
		}
		struct wlr_box frame, both;
		qoo_toplevel_frame_box(toplevel, &frame);
		wl_list_for_each(other, &server->outputs, link) {
			if (other != output && wlr_box_intersection(&both, &frame, &other->box)) {
				return true;
			}
		}
	}
	return false;
}

/* The view as it is drawn, which on the way somewhere is not yet there. */
static struct spot drawn_spot(struct qoo_plane *plane) {
	struct qoo_plane_state *p = state(plane->output, plane->output->desktop);
	return plane->glide ? plane->at :
		(struct spot){p->x + p->rest_x, p->y + p->rest_y, p->zoom};
}

static void drawn_map(struct qoo_plane *plane, struct qoo_map *map) {
	struct qoo_plane_state *p = state(plane->output, plane->output->desktop);
	struct spot spot = drawn_spot(plane);
	if (!plane->glide && p->zoom == 1) {
		*map = (struct qoo_map){0, 0, 1};
	} else {
		spot_map(plane->output, &spot, p->x, p->y, map);
	}
}

/* A copy of every window that can be seen, up to date and in order. */
static void copies_refresh(struct qoo_plane *plane) {
	struct qoo_server *server = plane->server;
	struct qoo_output *output = plane->output;
	struct qoo_map map;
	drawn_map(plane, &map);
	struct plane_copy *old = plane->copy;
	int nold = plane->ncopies, last = -1;
	plane->copy = calloc((size_t)wl_list_length(&server->toplevels) + 1,
		sizeof(*plane->copy));
	plane->ncopies = 0;
	bool raise = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		if (!drawn_on(toplevel, output)) {
			continue;
		}
		struct wlr_box frame, seen;
		qoo_toplevel_frame_box(toplevel, &frame);
		seen = frame;
		seen.x -= 400; // (its menus may be seen where it is not)
		seen.y -= 400;
		seen.width += 800;
		seen.height += 800;
		qoo_map_box(&map, &seen);
		if (!wlr_box_intersection(&seen, &seen, &output->box)) {
			continue;
		}
		int k = 0;
		while (k < nold && old[k].id != toplevel->id) {
			k++;
		}
		struct plane_copy *copy = &plane->copy[plane->ncopies++];
		copy->id = toplevel->id;
		struct qoo_mirror *was = NULL;
		if (k < nold) {
			was = old[k].mirror;
			old[k].mirror = NULL;
			raise = raise || k < last;
			last = k;
		}
		copy->mirror = qoo_mirror_keep(was, plane->copies, &toplevel->tree->node, 1,
			QOO_COPY_ALL);
		if (copy->mirror != was) {
			raise = true; // (it is on top, and what goes over it is not yet)
		} else if (raise) {
			qoo_mirror_raise(was);
		}
		qoo_mirror_place(copy->mirror, map.x + frame.x * map.zoom,
			map.y + frame.y * map.zoom, map.zoom, map.zoom, 1, &output->box);
	}
	for (int k = 0; k < nold; k++) {
		qoo_mirror_destroy(old[k].mirror);
	}
	free(old);
}

static void line_put(struct qoo_plane *plane, int *n, int x, int y, int w, int h,
		float shade) {
	if (*n == plane->nlines) {
		plane->nlines += 32;
		plane->lines = realloc(plane->lines,
			(size_t)plane->nlines * sizeof(*plane->lines));
		const float none[4] = {0};
		for (int i = *n; i < plane->nlines; i++) {
			plane->lines[i] = wlr_scene_rect_create(plane->grid, 0, 0, none);
			wlr_scene_node_set_enabled(&plane->lines[i]->node, false);
		}
	}
	struct wlr_scene_rect *line = plane->lines[(*n)++];
	const float color[4] = {shade, shade, shade, shade};
	wlr_scene_rect_set_size(line, w, h);
	wlr_scene_rect_set_color(line, color);
	wlr_scene_node_set_position(&line->node, x, y);
	wlr_scene_node_set_enabled(&line->node, true);
}

/* Fine lines behind the windows, which go where the desktop goes: they say
 * that this one moves, and how far it has. */
static void grid_place(struct qoo_plane *plane) {
	struct qoo_output *output = plane->output;
	struct spot spot = drawn_spot(plane);
	struct wlr_box *box = &output->usable;
	double cx, cy, step = GRID;
	middle(output, &cx, &cy);
	while (step * spot.zoom < GRID_LEAST) {
		step *= 2;
	}
	double pace = step * spot.zoom;
	double x0 = cx - (cx - box->x + spot.x) * spot.zoom;
	double y0 = cy - (cy - box->y + spot.y) * spot.zoom;
	int n = 0;
	for (long i = (long)ceil((box->x - x0) / pace); x0 + i * pace < box->x + box->width; i++) {
		line_put(plane, &n, (int)(x0 + i * pace), box->y, 1, box->height,
			i % 4 ? 0.035f : 0.075f);
	}
	for (long i = (long)ceil((box->y - y0) / pace); y0 + i * pace < box->y + box->height; i++) {
		line_put(plane, &n, box->x, (int)(y0 + i * pace), box->width, 1,
			i % 4 ? 0.035f : 0.075f);
	}
	for (int i = n; i < plane->nlines; i++) {
		wlr_scene_node_set_enabled(&plane->lines[i]->node, false);
	}
}

/* ---- the map in the corner ------------------------------------------------- */

static const char *map_setting(void) {
	const char *setting = getenv("QOO_MINIMAP");
	return setting && setting[0] ? setting : "auto";
}

/* Which part of the map is under a point. */
static enum map_part map_part_at(struct qoo_plane *plane, double lx, double ly) {
	if (!plane || !plane->map || !wlr_box_contains_point(&plane->map_box, lx, ly)) {
		return MAP_NONE;
	}
	for (int i = MAP_AREA + 1; i < MAP_PARTS; i++) {
		if (wlr_box_contains_point(&plane->part[i], lx, ly)) {
			return i;
		}
	}
	return MAP_AREA;
}

static bool map_wanted(struct qoo_plane *plane) {
	const char *setting = map_setting();
	if (!strcmp(setting, "off") || plane->output->usable.width < 2 * MAP_W ||
			plane->output->usable.height < 2 * MAP_H) {
		return false;
	}
	if (!strcmp(setting, "on") || plane->map_held || plane->glide ||
			state(plane->output, plane->output->desktop)->zoom != 1) {
		return true;
	}
	/* At 100%: for a while after the view was moved, and for as long as
	 * somebody is on it. */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &plane->server->cursors, link) {
		if (cursor->shown && !cursor->in_view && plane->map &&
				wlr_box_contains_point(&plane->map_box, cursor->wlr_cursor->x,
					cursor->wlr_cursor->y)) {
			return true;
		}
	}
	return (int32_t)(plane->map_until - qoo_now_msec()) > 0;
}

static uint64_t mix(uint64_t sum, double v) {
	uint64_t bits;
	memcpy(&bits, &v, sizeof(bits));
	return (sum ^ bits ^ bits >> 29) * 0x100000001b3u;
}

static void glyph(cairo_t *cr, const struct wlr_box *box, enum map_part part) {
	double x = box->x + box->width / 2.0, y = box->y + box->height / 2.0;
	cairo_set_source_rgba(cr, 0.93, 0.94, 0.96, 0.95);
	cairo_set_line_width(cr, 1.7);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	if (part == MAP_OUT || part == MAP_IN) {
		cairo_move_to(cr, x - 5, y);
		cairo_line_to(cr, x + 5, y);
		if (part == MAP_IN) {
			cairo_move_to(cr, x, y - 5);
			cairo_line_to(cr, x, y + 5);
		}
	} else { // (four corners: everything in view)
		for (int i = 0; i < 4; i++) {
			double sx = i & 1 ? 1 : -1, sy = i & 2 ? 1 : -1;
			cairo_move_to(cr, x + sx * 6, y + sy * 2);
			cairo_line_to(cr, x + sx * 6, y + sy * 5);
			cairo_line_to(cr, x + sx * 3, y + sy * 5);
		}
	}
	cairo_stroke(cr);
}

/* (Once for each picture, however often the view has moved since the last.) */
static void map_draw(struct qoo_plane *plane) {
	struct qoo_output *output = plane->output;
	if (!plane->map_stale || !plane->map) {
		return;
	}
	plane->map_stale = false;
	struct wlr_box usable = output->usable, *view = &usable;
	struct qoo_map map;
	qoo_plane_map(output, output->desktop, &map);
	qoo_map_back(&map, view);
	struct wlr_box *box = &plane->map_box;
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(box->width, box->height, &buffer);
	if (!cr) {
		return;
	}
	cairo_translate(cr, -box->x, -box->y);
	qoo_card(cr, box->x, box->y, box->width, box->height, QOO_CARD);

	struct wlr_box *area = &plane->part[MAP_AREA];
	cairo_save(cr);
	qoo_rounded_rect(cr, area->x, area->y, area->width, area->height, 5);
	cairo_clip(cr);
	cairo_set_source_rgba(cr, 0, 0, 0, 0.30);
	cairo_paint(cr);
	double s = plane->map_scale;
	/* What is in view is lighter; then the windows, from the back. */
	double vx = plane->map_x + view->x * s, vy = plane->map_y + view->y * s;
	double vw = view->width * s, vh = view->height * s;
	cairo_rectangle(cr, vx, vy, vw, vh);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
	cairo_fill(cr);
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &plane->server->toplevels, link) {
		if (!drawn_on(toplevel, output)) {
			continue;
		}
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		double x = plane->map_x + frame.x * s, y = plane->map_y + frame.y * s;
		double w = fmax(frame.width * s, 3), h = fmax(frame.height * s, 3);
		bool used = qoo_toplevel_focus_count(toplevel) > 0;
		const float *c = toplevel->frame_color;
		qoo_rounded_rect(cr, x, y, w, h, fmin(2.5, fmin(w, h) / 3));
		cairo_set_source_rgba(cr, used ? c[0] * 0.75 : 0.42, used ? c[1] * 0.75 : 0.45,
			used ? c[2] * 0.75 : 0.52, 0.95);
		cairo_fill_preserve(cr);
		cairo_set_source_rgba(cr, 0, 0, 0, 0.45);
		cairo_set_line_width(cr, 1);
		cairo_stroke(cr);
		if (w > 20 && h > 18 && !toplevel->widget) { // (those have none)
			double size = fmin(16, fmin(w, h) - 4);
			qoo_window_icon(cr, toplevel, x + (w - size) / 2, y + (h - size) / 2, size);
		}
	}
	cairo_rectangle(cr, vx + 0.75, vy + 0.75, fmax(vw - 1.5, 1), fmax(vh - 1.5, 1));
	cairo_set_source_rgba(cr, 1, 1, 1, 0.85);
	cairo_set_line_width(cr, 1.5);
	cairo_stroke(cr);
	cairo_restore(cr);

	for (int i = MAP_OUT; i < MAP_PARTS; i++) {
		struct wlr_box *part = &plane->part[i];
		if (plane->map_hot == i) {
			qoo_rounded_rect(cr, part->x, part->y, part->width, part->height, 6);
			cairo_set_source_rgba(cr, 1, 1, 1, 0.14);
			cairo_fill(cr);
		}
		if (i != MAP_RESET) {
			glyph(cr, part, i);
			continue;
		}
		char text[16];
		snprintf(text, sizeof(text), "%.0f%%",
			state(output, output->desktop)->zoom * 100);
		int tw, th;
		const float white[4] = {0.93f, 0.94f, 0.96f, 1.0f};
		qoo_text_size("Sans 10", text, 0, &tw, &th);
		qoo_text_draw(cr, "Sans 10", text, part->x + (part->width - tw) / 2.0,
			part->y + (part->height - th) / 2.0, 0, white);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(plane->map, buffer);
	wlr_buffer_drop(buffer);
}

/* Where everything goes on it, and whether it needs drawing again. */
static void map_update(struct qoo_plane *plane) {
	struct qoo_output *output = plane->output;
	struct qoo_server *server = plane->server;
	if (!map_wanted(plane)) {
		if (plane->map) {
			map_hide(plane);
		}
		return;
	}
	struct wlr_box *usable = &output->usable;
	struct wlr_box box = {usable->x + usable->width - MAP_W - MAP_MARGIN,
		usable->y + usable->height - MAP_H - MAP_BAR - MAP_MARGIN, MAP_W,
		MAP_H + MAP_BAR};
	struct wlr_box area = {box.x + 6, box.y + 6, MAP_W - 12, MAP_H - 6};
	struct wlr_box view = *usable, all;
	struct qoo_map map;
	qoo_plane_map(output, output->desktop, &map);
	qoo_map_back(&map, &view);
	if (!plane->map_held) { // (under a hand it stays as it is)
		bool any;
		everything(output, output->desktop, &all, &any);
		if (!any) {
			all = view;
		}
		double l = fmin(all.x, view.x), t = fmin(all.y, view.y);
		double r = fmax(all.x + all.width, view.x + view.width);
		double b = fmax(all.y + all.height, view.y + view.height);
		plane->map_scale = fmin((area.width - 12) / (r - l), (area.height - 12) / (b - t));
		plane->map_x = area.x + (area.width - (l + r) * plane->map_scale) / 2;
		plane->map_y = area.y + (area.height - (t + b) * plane->map_scale) / 2;
	}
	uint64_t sum = 0xcbf29ce484222325u ^ (uint64_t)plane->map_hot;
	sum = mix(mix(mix(sum, plane->map_x), plane->map_y), plane->map_scale);
	sum = mix(mix(mix(sum, view.x), view.y), view.width);
	sum = mix(mix(mix(sum, box.x), box.y), qoo_draw_scale());
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (drawn_on(toplevel, output)) {
			struct wlr_box frame;
			qoo_toplevel_frame_box(toplevel, &frame);
			sum = mix(mix(mix(sum, toplevel->id), frame.x), frame.y);
			sum = mix(mix(mix(sum, frame.width), frame.height),
				toplevel->frame_color[0] + 2 * toplevel->frame_color[1] +
				4 * toplevel->frame_color[2]);
		}
	}
	bool fresh = !plane->map;
	if (fresh) {
		plane->map = wlr_scene_buffer_create(server->layer_map, NULL);
	}
	if (fresh || sum != plane->map_sum) {
		plane->map_sum = sum;
		plane->map_box = box;
		plane->part[MAP_AREA] = area;
		int y = box.y + MAP_H + 2, h = MAP_BAR - 6, x = box.x + 6;
		plane->part[MAP_OUT] = (struct wlr_box){x, y, 40, h};
		plane->part[MAP_RESET] = (struct wlr_box){x + 42, y, 62, h};
		plane->part[MAP_IN] = (struct wlr_box){x + 106, y, 40, h};
		plane->part[MAP_FIT] = (struct wlr_box){box.x + box.width - 6 - 44, y, 44, h};
		plane->map_stale = true;
		wlr_output_schedule_frame(output->wlr_output);
		wlr_scene_node_set_position(&plane->map->node, box.x, box.y);
	}
	if (fresh) {
		qoo_fade_in(output, plane->map);
		qoo_lift(plane->map, QOO_SHADE_LOW, QOO_CARD, INT_MIN);
	}
	if (state(output, output->desktop)->zoom == 1 && !plane->glide &&
			strcmp(map_setting(), "on")) {
		wl_event_source_timer_update(plane->map_timer, 400); // (is it to go yet?)
	}
}

/* ---- keeping up ------------------------------------------------------------ */

/* Something about it may look different: see to it before the next picture. */
void qoo_plane_touch(struct qoo_output *output) {
	if (output->home) return;
	bool on = qoo_plane_on(output, output->desktop);
	struct qoo_plane *plane = on ? plane_get(output) : output->plane;
	if (plane && !plane->dirty && (on || plane->active)) {
		plane->dirty = true;
		wlr_output_schedule_frame(output->wlr_output);
	}
}

void qoo_plane_touch_all(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		qoo_plane_touch(output);
	}
}

/* Make the screen show what there is. */
void qoo_plane_sync(struct qoo_output *output) {
	if (output->home) return;
	bool on = qoo_plane_on(output, output->desktop) && !wlr_box_empty(&output->box) &&
		!wlr_box_empty(&output->usable);
	struct qoo_plane *plane = on ? plane_get(output) : output->plane;
	if (!plane) {
		return;
	}
	plane->dirty = false;
	if (!on) {
		if (plane->active) {
			plane->active = plane->copying = false;
			qoo_anim_cancel(plane->glide);
			plane->glide = NULL;
			copies_clear(plane);
			map_hide(plane);
			wlr_scene_node_set_enabled(&plane->grid->node, false);
			wlr_scene_node_set_enabled(&plane->holder->node, true);
		}
		return;
	}
	plane->active = true;
	bool copying = state(output, output->desktop)->zoom != 1 || plane->glide ||
		overhangs(output);
	if (copying != plane->copying) {
		plane->copying = copying;
		if (copying) {
			qoo_effects_drop_on(output); // (they are for windows as they are)
		} else {
			copies_clear(plane);
		}
		qoo_shades_follow(plane->server); // (they end elsewhere now, and are copied as they are)
	}
	bool moved = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &plane->server->toplevels, link) {
		if (lies_on(toplevel, output, output->desktop)) {
			moved = qoo_toplevel_apply_view(toplevel) || moved;
		}
	}
	if (moved) {
		qoo_toplevel_restack(plane->server);
	}
	if (copying && !output->overview && !output->slide) {
		/* All the copies move during a glide. Update their visibility
		 * together. Leave them up for ordinary damage from a client. */
		if (plane->glide || !plane->ncopies) {
			wlr_scene_node_set_enabled(&plane->copies->node, false);
		}
		copies_refresh(plane);
		wlr_scene_node_set_enabled(&plane->copies->node, true);
	}
	wlr_scene_node_set_enabled(&plane->holder->node, !copying);
	wlr_scene_node_set_enabled(&plane->grid->node, true);
	grid_place(plane);
	map_update(plane);
}

static void push_apply(struct qoo_output *output);

/* A picture is about to be made of this screen. */
void qoo_plane_tick(struct qoo_output *output) {
	push_apply(output);
	if (output->plane && output->plane->dirty) {
		qoo_plane_sync(output);
	}
	if (output->plane) {
		map_draw(output->plane);
	}
}

static void surface_done(struct wlr_surface *surface, int sx, int sy, void *data) {
	wlr_surface_send_frame_done(surface, data);
}

/* It has been made. The apps whose copies are on it can go on to their next
 * one, as they would if they were there themselves. */
void qoo_plane_frame_done(struct qoo_output *output, struct timespec *now) {
	struct qoo_plane *plane = output->plane;
	if (!qoo_plane_copying(output) || output->overview) {
		return;
	}
	for (int i = 0; i < plane->ncopies; i++) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(plane->server, plane->copy[i].id);
		if (toplevel) {
			wlr_xdg_surface_for_each_surface(toplevel->xdg_toplevel->base,
				surface_done, now);
		}
	}
}

#define DRAWN 8 // commits that are remembered: a copy is seldom further behind

/* Every surface there is: when an app draws, its copy is out of date. */
struct watched {
	struct qoo_server *server;
	struct wlr_surface *surface;
	uint64_t number; // never that of another one
	struct wl_listener commit, unmap, destroy;
	struct wlr_addon addon;
	struct {
		uint32_t seq;
		pixman_region32_t where;
	} drawn[DRAWN]; // (by their number, over and over)
};

static void watched_end(struct wlr_addon *addon) {
	wlr_addon_finish(addon); // (the rest goes in watched_destroy)
}
static const struct wlr_addon_interface watched_impl = {
	.name = "qoo_watched", .destroy = watched_end,
};

static struct watched *watched_of(struct wlr_surface *surface) {
	struct wlr_addon *addon = wlr_addon_find(&surface->addons, &watched_impl, &watched_impl);
	return addon ? wl_container_of(addon, (struct watched *)NULL, addon) : NULL;
}

uint64_t qoo_surface_number(struct wlr_surface *surface) {
	struct watched *watched = watched_of(surface);
	return watched ? watched->number : 0;
}

/* Where a surface was drawn on after the commit `since`, in its buffer. False: that is
 * not known any more, so it may be anywhere. */
bool qoo_surface_drawn(struct wlr_surface *surface, uint32_t since,
		pixman_region32_t *where) {
	struct watched *watched = watched_of(surface);
	uint32_t now = surface->current.seq;
	if (!watched) {
		return false;
	}
	for (uint32_t seq = since + 1; seq != now + 1; seq++) {
		if (watched->drawn[seq % DRAWN].seq != seq) {
			return false; // (another one has its place by now)
		}
		pixman_region32_union(where, where, &watched->drawn[seq % DRAWN].where);
	}
	return true;
}

static void watched_changed(struct watched *watched) {
	qoo_audience_drawn(watched->server, watched->surface);
	struct qoo_output *output;
	wl_list_for_each(output, &watched->server->outputs, link) {
		if (output->sleeping && !wl_list_empty(&watched->surface->current.frame_callback_list)) {
			qoo_sleep_schedule(output);
		}
		if (qoo_plane_copying(output)) {
			qoo_plane_touch(output);
		}
	}
}

/* A menu, or a part of a window, is taken away: that need not be drawn. */
static void watched_unmap(struct wl_listener *listener, void *data) {
	struct watched *watched = wl_container_of(listener, watched, unmap);
	watched_changed(watched);
}

/* Bilinear sampling can reach past the last pixel of an enlarged window.
 * Extend the edge of an XRGB picture there: it covers what is behind it,
 * so sampling nothing leaves a black rim. All views share this texture. */
static void pad_edge(struct wlr_surface *surface) {
	struct wlr_shm_attributes shm;
	if (!wlr_buffer_get_shm(surface->current.buffer, &shm)) {
		return;
	}
	struct wlr_texture *texture = wlr_surface_get_texture(surface);
	if (texture) {
		qoo_texture_pad(texture);
	}
}

static void watched_commit(struct wl_listener *listener, void *data) {
	struct watched *watched = wl_container_of(listener, watched, commit);
	if (watched->surface->current.buffer) {
		pad_edge(watched->surface);
	}
	qoo_stats_since(QOO_APP);
	uint32_t seq = watched->surface->current.seq;
	watched->drawn[seq % DRAWN].seq = seq;
	pixman_region32_copy(&watched->drawn[seq % DRAWN].where, &watched->surface->buffer_damage);
	qoo_typing_drawn(watched->server, watched->surface);
	watched_changed(watched);
}

static void watched_destroy(struct wl_listener *listener, void *data) {
	struct watched *watched = wl_container_of(listener, watched, destroy);
	wl_list_remove(&watched->commit.link);
	wl_list_remove(&watched->unmap.link);
	wl_list_remove(&watched->destroy.link);
	wlr_addon_finish(&watched->addon);
	for (int i = 0; i < DRAWN; i++) {
		pixman_region32_fini(&watched->drawn[i].where);
	}
	free(watched);
}

static void new_surface(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_surface);
	struct wlr_surface *surface = data;
	static uint64_t made;
	struct watched *watched = calloc(1, sizeof(*watched));
	watched->server = server;
	watched->surface = surface;
	watched->number = ++made;
	for (int i = 0; i < DRAWN; i++) {
		pixman_region32_init(&watched->drawn[i].where);
	}
	wlr_addon_init(&watched->addon, &surface->addons, &watched_impl, &watched_impl);
	watched->commit.notify = watched_commit;
	wl_signal_add(&surface->events.commit, &watched->commit);
	watched->unmap.notify = watched_unmap;
	wl_signal_add(&surface->events.unmap, &watched->unmap);
	watched->destroy.notify = watched_destroy;
	wl_signal_add(&surface->events.destroy, &watched->destroy);
}

/* ---- moving the view -------------------------------------------------------- */

static void glide_step(void *data, double t) {
	struct qoo_plane *plane = data;
	struct spot *a = &plane->from, *b = &plane->to;
	double zoom = a->zoom * pow(b->zoom / a->zoom, t), u = t;
	if (fabs(b->zoom / a->zoom - 1) > 0.001) {
		/* (Around the one point that is in the same place in both.) */
		u = (1 / a->zoom - 1 / zoom) / (1 / a->zoom - 1 / b->zoom);
	}
	plane->at = (struct spot){between(a->x, b->x, u), between(a->y, b->y, u), zoom};
	plane->dirty = true;
}

static void glide_done(void *data) {
	struct qoo_plane *plane = data;
	plane->glide = NULL;
	qoo_plane_sync(plane->output);
	wlr_output_schedule_frame(plane->output->wlr_output);
}

static void pointers_update(struct qoo_output *output) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		struct qoo_output *at = NULL;
		qoo_cursor_desktop(cursor, &at);
		if (at == output) {
			qoo_cursor_update_pointer(cursor, qoo_now_msec());
		}
	}
}

static void shift_saved(struct qoo_toplevel *toplevel, int dx, int dy) {
	toplevel->saved.x -= dx;
	toplevel->saved.y -= dy;
	toplevel->tile_x -= dx;
	toplevel->tile_y -= dy;
}

/* The windows of a desktop, all of them by as much. One that somebody has in
 * their hand stays there. */
static void shift(struct qoo_output *output, int desktop, int dx, int dy) {
	struct qoo_server *server = output->server;
	struct qoo_toplevel *toplevel;
	struct qoo_cursor *cursor;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		/* Full screen has a desktop of its own. The place to go back
		 * to still moves with the desktop the window came from. */
		if (toplevel->fullscreen && !toplevel->sticky && toplevel->output == output &&
				qoo_ordinary_desktop(output, qoo_ordinary_number(output,
					toplevel->desktop)) == desktop) {
			toplevel->unfull.x -= dx;
			toplevel->unfull.y -= dy;
			shift_saved(toplevel, dx, dy);
			continue;
		}
		if (!lies_on(toplevel, output, desktop)) {
			continue;
		}
		bool held = false;
		wl_list_for_each(cursor, &server->cursors, link) {
			held = held || (cursor->grabbed == toplevel &&
				cursor->mode == QOO_MODE_MOVE);
			if (cursor->grabbed == toplevel && cursor->mode == QOO_MODE_RESIZE) {
				cursor->grab_box.x -= dx;
				cursor->grab_box.y -= dy;
			}
		}
		if (held) {
			continue;
		}
		struct wlr_scene_node *node = &toplevel->tree->node;
		wlr_scene_node_set_position(node, node->x - dx, node->y - dy);
		shift_saved(toplevel, dx, dy);
		toplevel->anchor_right -= dx;
		toplevel->anchor_bottom -= dy;
		wlr_scene_node_set_enabled(node, qoo_toplevel_visible(toplevel) &&
			qoo_plane_near(toplevel));
	}
}

/* Look at another part of a desktop, or from another distance; and be seen
 * to go there, if it is to take any time. */
static void view_set(struct qoo_output *output, int desktop, struct spot to, int ms) {
	struct qoo_plane_state *p = state(output, desktop);
	bool showing = desktop == output->desktop;
	struct qoo_plane *plane = showing ? plane_get(output) : NULL;
	if (plane) {
		plane->pinch_to = 0; // (this is what is wanted now)
	}
	struct spot from = {p->x + p->rest_x, p->y + p->rest_y, p->zoom};
	if (plane && plane->active) {
		from = drawn_spot(plane);
	}
	if (to.zoom == 1) {
		to.x = round(to.x); // (at 100% there is nothing between one point and the next)
		to.y = round(to.y);
	}
	int dx = (int)round(to.x - p->x), dy = (int)round(to.y - p->y);
	shift(output, desktop, dx, dy);
	p->x += dx;
	p->y += dy;
	p->rest_x = to.x - p->x;
	p->rest_y = to.y - p->y;
	bool resized = p->zoom != to.zoom;
	p->zoom = to.zoom;
	if (!showing) {
		struct qoo_shadow *view = qoo_view_of(output, desktop);
		if (view) {
			qoo_view_changed(view);
		}
		pointers_update(output);
		return;
	}
	if (!plane) {
		return;
	}
	if (plane->map_held) {
		/* (What is drawn on the map stays put: the places have moved.) */
		plane->map_x += dx * plane->map_scale;
		plane->map_y += dy * plane->map_scale;
	}
	qoo_anim_cancel(plane->glide);
	plane->glide = NULL;
	plane->map_until = qoo_now_msec() + MAP_STAY;
	if (ms > 0 && plane->active && qoo_anim_can(output) && !output->overview &&
			!output->slide) {
		plane->from = from;
		plane->to = to;
		plane->glide = qoo_anim_start(output, ms, glide_step, glide_done, plane);
	}
	qoo_arrange_changed(output->server, output);
	qoo_plane_sync(output);
	if (resized) {
		qoo_panel_update(output->server); // (it says how big things are)
	}
	wlr_output_schedule_frame(output->wlr_output);
	pointers_update(output);
}

static struct spot logical(struct qoo_output *output, int desktop) {
	struct qoo_plane_state *p = state(output, desktop);
	return (struct spot){p->x + p->rest_x, p->y + p->rest_y,
		desktop == output->desktop ? p->zoom : 1};
}

/* (Out of sight it is at 100%, whatever it will be on the screen.) */
static void view_go(struct qoo_output *output, int desktop, struct spot to, int ms) {
	double zoom = state(output, desktop)->zoom;
	view_set(output, desktop, to, ms);
	if (desktop != output->desktop) {
		state(output, desktop)->zoom = zoom;
	}
}

/* By so much of the desktop. */
static void pan(struct qoo_output *output, int desktop, double dx, double dy, int ms) {
	struct spot to = logical(output, desktop);
	to.x += dx;
	to.y += dy;
	view_go(output, desktop, bound(output, desktop, to), ms);
}

/* As big as that, if it can be. (Near 100% it is just that.) */
static double can_zoom(struct qoo_output *output, int desktop, double zoom) {
	zoom = within(zoom, least_zoom(output, desktop), ZOOM_MOST);
	return fabs(zoom - 1) < 0.03 ? 1 : zoom;
}

/* As big as `zoom` says, the point of the screen at (sx, sy) staying put. */
static void zoom_at(struct qoo_output *output, int desktop, double zoom, double sx,
		double sy, int ms) {
	struct spot now = logical(output, desktop), to = now;
	double cx, cy;
	middle(output, &cx, &cy);
	zoom = can_zoom(output, desktop, zoom);
	if (zoom == now.zoom) {
		return;
	}
	to.zoom = zoom;
	to.x += (sx - cx) * (1 / now.zoom - 1 / zoom);
	to.y += (sy - cy) * (1 / now.zoom - 1 / zoom);
	if (zoom < now.zoom) {
		gather(output, desktop, &to);
	}
	view_go(output, desktop, bound(output, desktop, to), ms);
}

/* Everything at once. */
static void fit(struct qoo_output *output, int desktop) {
	view_go(output, desktop, whole(output, desktop), GO_MS);
}

/* The desktop this cursor is on, if it is an infinite one that it may move. */
static struct qoo_output *movable(struct qoo_cursor *cursor, int *desktop) {
	struct qoo_output *output = NULL;
	*desktop = qoo_cursor_desktop(cursor, &output);
	return !cursor->server->locked && qoo_plane_on(output, *desktop) &&
		!wlr_box_empty(&output->box) && may_move(cursor, output, *desktop) &&
		!(output->overview && *desktop == output->desktop) ? output : NULL;
}

/* A step bigger (1) or smaller (-1), about the middle of the screen or, with
 * `here`, the pointer. */
void qoo_plane_step(struct qoo_cursor *cursor, int by, bool here) {
	if (cursor->own) {
		qoo_own_step(cursor, by, here);
		return;
	}
	int desktop;
	struct qoo_output *output = movable(cursor, &desktop);
	if (!output || desktop != output->desktop) {
		return;
	}
	double x, y, now = state(output, desktop)->zoom;
	middle(output, &x, &y);
	if (here) {
		x = cursor->wlr_cursor->x;
		y = cursor->wlr_cursor->y;
	}
	double zoom = by > 0 ? now * 1.25 : now / 1.25;
	if ((now < 0.99 && zoom > 1) || (now > 1.01 && zoom < 1)) {
		zoom = 1; // (it does not go past without stopping)
	}
	zoom_at(output, desktop, zoom, x, y, ZOOM_MS);
}

/* Everything, or, from there, back to 100%: at the pointer, or at the window
 * this cursor is in. */
void qoo_plane_toggle(struct qoo_cursor *cursor, bool here) {
	if (cursor->own) {
		qoo_own_toggle(cursor, here);
		return;
	}
	int desktop;
	struct qoo_output *output = movable(cursor, &desktop);
	if (!output) {
		return;
	}
	if (desktop != output->desktop || state(output, desktop)->zoom == 1) {
		fit(output, desktop);
		return;
	}
	double x, y;
	middle(output, &x, &y);
	struct qoo_toplevel *focus = cursor->focus;
	if (here) {
		x = cursor->wlr_cursor->x;
		y = cursor->wlr_cursor->y;
	}
	if (here || !focus || !lies_on(focus, output, desktop)) {
		zoom_at(output, desktop, 1, x, y, GO_MS);
		return;
	}
	struct wlr_box frame;
	qoo_toplevel_frame_box(focus, &frame);
	struct qoo_plane_state *p = state(output, desktop);
	struct spot to = {frame.x + frame.width / 2.0 - x + p->x,
		frame.y + frame.height / 2.0 - y + p->y, 1};
	view_go(output, desktop, bound(output, desktop, to), GO_MS);
}

/* By part of a screen, with the arrow keys. */
bool qoo_plane_nudge(struct qoo_cursor *cursor, int dx, int dy) {
	if (cursor->own) {
		return qoo_own_nudge(cursor, dx, dy);
	}
	int desktop;
	struct qoo_output *output = movable(cursor, &desktop);
	if (!output) {
		return false;
	}
	double zoom = logical(output, desktop).zoom;
	pan(output, desktop, dx * output->usable.width * 0.5 / zoom,
		dy * output->usable.height * 0.5 / zoom, ZOOM_MS);
	return true;
}

/* A window that somebody goes to is brought into view, if it is not. */
void qoo_plane_reveal(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (cursor->own) {
		qoo_own_reveal(cursor, toplevel);
		return;
	}
	struct qoo_output *output = toplevel->output;
	int desktop = toplevel->desktop;
	if (!toplevel->mapped || !qoo_toplevel_on_plane(toplevel) ||
			wlr_box_empty(&output->usable) || !may_move(cursor, output, desktop) ||
			(desktop != output->desktop && !qoo_view_of(output, desktop))) {
		return;
	}
	struct wlr_box frame, area = output->usable;
	struct qoo_map map;
	qoo_toplevel_map(toplevel, &map);
	qoo_map_back(&map, &area);
	qoo_toplevel_frame_box(toplevel, &frame);
	/* (Its frame need not all be there: a point or two is no reason.) */
	if (frame.x >= area.x - 4 && frame.y >= area.y - 4 &&
			frame.x + frame.width <= area.x + area.width + 4 &&
			frame.y + frame.height <= area.y + area.height + 4) {
		return;
	}
	int room = (int)(24 / map.zoom), dx = 0, dy = 0;
	int rx = frame.width + 2 * room <= area.width ? room : 0;
	int ry = frame.height + 2 * room <= area.height ? room : 0;
	if (frame.x + frame.width > area.x + area.width - rx) {
		dx = frame.x + frame.width - (area.x + area.width - rx);
	}
	if (frame.y + frame.height > area.y + area.height - ry) {
		dy = frame.y + frame.height - (area.y + area.height - ry);
	}
	if (frame.x - dx < area.x + rx) {
		dx = frame.x - area.x - rx; // (its top left corner, if not all of it)
	}
	if (frame.y - dy < area.y + ry) {
		dy = frame.y - area.y - ry;
	}
	struct spot to = logical(output, desktop);
	to.x += dx;
	to.y += dy;
	view_go(output, desktop, to, GO_MS);
}

/* ---- by hand ---------------------------------------------------------------- */

/* Pushed about since the last picture: that is seen to once for each picture,
 * however often the pointer says that it has moved. So is a pinch. */
static void push_apply(struct qoo_output *output) {
	struct qoo_plane *plane = output->plane;
	if (plane && plane->pinch_to != 0) {
		double zoom = plane->pinch_to;
		plane->pinch_to = 0;
		if (plane->pinch_desktop == output->desktop && qoo_plane_on(output, output->desktop)) {
			zoom_at(output, output->desktop, zoom, plane->pinch_x, plane->pinch_y, 0);
		}
	}
	if (!plane || (plane->push_x == 0 && plane->push_y == 0)) {
		return;
	}
	double x = plane->push_x, y = plane->push_y;
	plane->push_x = plane->push_y = 0;
	if (!qoo_plane_on(output, output->desktop)) {
		return;
	}
	if (state(output, output->desktop)->zoom == 1) {
		/* (Windows go by whole points. What is left over counts next time.) */
		plane->push_x = x - round(x);
		plane->push_y = y - round(y);
		x = round(x);
		y = round(y);
	}
	if (x != 0 || y != 0) {
		pan(output, output->desktop, x, y, 0);
	}
}

/* Is it to be somewhere else, or as big as something else, in the next picture? */
bool qoo_plane_waits(struct qoo_output *output) {
	struct qoo_plane *plane = output->plane;
	return plane && (plane->dirty || plane->pinch_to != 0 || fabs(plane->push_x) > 0.5 ||
		fabs(plane->push_y) > 0.5); // (half a point is left over, and counts next time)
}

void qoo_plane_flush(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		push_apply(output);
	}
}

/* How big it is, or is to be in the next picture. */
static double zoom_soon(struct qoo_output *output, int desktop) {
	struct qoo_plane *plane = output->plane;
	return plane && plane->pinch_to != 0 && plane->pinch_desktop == desktop ?
		plane->pinch_to : state(output, desktop)->zoom;
}

/* Fingers make the desktop that is showing so big. */
static void pinch_to(struct qoo_output *output, double zoom, double sx, double sy) {
	struct qoo_plane *plane = plane_get(output);
	if (!plane) {
		return;
	}
	plane->pinch_to = can_zoom(output, output->desktop, zoom);
	plane->pinch_x = sx;
	plane->pinch_y = sy;
	plane->pinch_desktop = output->desktop;
	wlr_output_schedule_frame(output->wlr_output);
}

static void push(struct qoo_output *output, int desktop, double dx, double dy) {
	double zoom = zoom_soon(output, desktop);
	if (desktop != output->desktop) {
		pan(output, desktop, dx / zoom, dy / zoom, 0);
		return;
	}
	struct qoo_plane *plane = plane_get(output);
	if (!plane) {
		return;
	}
	if (plane->glide) {
		qoo_anim_cancel(plane->glide); // (a hand stops it: it is where it was going)
		plane->glide = NULL;
		plane->dirty = true;
	}
	plane->push_x += dx / zoom;
	plane->push_y += dy / zoom;
	wlr_output_schedule_frame(output->wlr_output);
}

/* The middle of the view goes to a point of the map. */
static void map_go(struct qoo_output *output, double lx, double ly) {
	struct qoo_plane *plane = output->plane;
	struct qoo_plane_state *p = state(output, output->desktop);
	double cx, cy;
	middle(output, &cx, &cy);
	struct spot to = {(lx - plane->map_x) / plane->map_scale - cx + p->x,
		(ly - plane->map_y) / plane->map_scale - cy + p->y, p->zoom};
	view_set(output, output->desktop, bound(output, output->desktop, to), 0);
}

/* A button goes down on the empty desktop: hold on to it. */
void qoo_plane_grab(struct qoo_cursor *cursor) {
	int desktop;
	struct qoo_output *output = NULL;
	if (cursor->own && qoo_plane_movable(cursor)) {
		desktop = qoo_cursor_desktop(cursor, &output);
	} else {
		output = movable(cursor, &desktop);
	}
	if (!output || cursor->mode != QOO_MODE_PASSTHROUGH) {
		return;
	}
	cursor->mode = QOO_MODE_PAN;
	cursor->pan_output = output;
	cursor->pan_desktop = desktop;
	cursor->pan_map = false;
	qoo_cursor_glass(cursor, &cursor->pan_x, &cursor->pan_y);
	cursor->pan_moved = false;
}

/* The pointer moves with the desktop, or a place on the map, in its hand. */
void qoo_plane_drag(struct qoo_cursor *cursor) {
	struct qoo_output *output = cursor->pan_output, *at = NULL;
	int desktop = qoo_cursor_desktop(cursor, &at);
	double lx, ly;
	qoo_cursor_glass(cursor, &lx, &ly);
	double dx = cursor->pan_x - lx, dy = cursor->pan_y - ly;
	if (!qoo_plane_on(output, cursor->pan_desktop) ||
			(at == output && desktop != cursor->pan_desktop)) {
		qoo_cursor_end_interactive(cursor); // (it is not what it was)
		return;
	}
	if (dx == 0 && dy == 0) {
		return;
	}
	if (!cursor->pan_moved && !cursor->pan_map && hypot(dx, dy) < 4) {
		return; // (a hand that shakes: the start of a double-click, perhaps)
	}
	if (!cursor->pan_moved) {
		cursor->pan_moved = true;
		cursor->desktop_click_time = 0;
		if (!cursor->pan_map) {
			qoo_cursor_set_shape(cursor, QOO_SHAPE_GRABBING);
		}
	}
	cursor->pan_x = lx;
	cursor->pan_y = ly;
	if (cursor->pan_map) {
		if (output->plane && output->plane->map && desktop == output->desktop) {
			map_go(output, lx, ly);
		}
		return;
	}
	if (cursor->own) {
		qoo_own_pan(cursor, dx, dy);
		return;
	}
	push(output, cursor->pan_desktop, dx, dy);
}

void qoo_plane_let_go(struct qoo_cursor *cursor) {
	struct qoo_output *output = cursor->pan_output;
	cursor->pan_output = NULL;
	if (output && !cursor->own) {
		push_apply(output);
		if (output->plane) {
			output->plane->map_held = false;
			qoo_plane_touch(output);
		}
	}
	qoo_cursor_set_shape(cursor, QOO_SHAPE_ARROW);
}

/* The wheel, or two fingers. Over the empty desktop it moves that, and goes
 * on doing so when a window comes under the pointer on the way; with the
 * modifier key it goes nearer and further, wherever the pointer is. False if
 * it is none of this one's business. */
bool qoo_plane_scroll(struct qoo_cursor *cursor, enum wl_pointer_axis orientation,
		double delta, bool wheel, uint32_t mods, bool empty) {
	/* A browser sends a pinch as Ctrl with the wheel. Keep it with the
	 * desktop or the app where it began, even across a window edge. */
	uint32_t now = qoo_now_msec();
	if ((mods & WLR_MODIFIER_CTRL) && !(mods & cursor->server->mod)) {
		if (!cursor->ctrl_scrolled || now - cursor->ctrl_scrolled >= QOO_SCROLL_MS) {
			cursor->ctrl_zoom = empty;
		}
		cursor->ctrl_scrolled = now ? now : 1;
		cursor->pan_scrolled = 0;
		if (!cursor->ctrl_zoom) return false;
	} else {
		cursor->ctrl_scrolled = 0;
	}
	if (cursor->own) {
		return qoo_own_scroll(cursor, orientation, delta, wheel, mods, empty);
	}
	int desktop;
	struct qoo_output *output = movable(cursor, &desktop);
	if (!output || cursor->mode == QOO_MODE_MOVE || cursor->mode == QOO_MODE_RESIZE) {
		return false;
	}
	double lx = cursor->wlr_cursor->x, ly = cursor->wlr_cursor->y;
	bool on_map = desktop == output->desktop &&
		map_part_at(output->plane, lx, ly) != MAP_NONE;
	if ((mods & (cursor->server->mod | WLR_MODIFIER_CTRL)) || on_map) {
		if (desktop == output->desktop && orientation == WL_POINTER_AXIS_VERTICAL_SCROLL) {
			double was = wheel ? state(output, desktop)->zoom : zoom_soon(output, desktop);
			double zoom = was * exp(-delta * 0.012);
			if ((was < 1 && zoom > 1) || (was > 1 && zoom < 1)) {
				zoom = 1;
			}
			if (on_map) {
				middle(output, &lx, &ly);
			}
			if (wheel) {
				zoom_at(output, desktop, zoom, lx, ly, WHEEL_MS);
			} else {
				pinch_to(output, zoom, lx, ly);
			}
		}
		return true;
	}
	bool going = cursor->pan_scrolled && now - cursor->pan_scrolled < QOO_SCROLL_MS;
	if (!empty && !going) {
		return false;
	}
	cursor->pan_scrolled = now ? now : 1;
	double by = delta * (wheel ? 5 : 1.5); // (a click of a wheel is 15)
	bool across = (orientation == WL_POINTER_AXIS_HORIZONTAL_SCROLL) !=
		((mods & WLR_MODIFIER_SHIFT) != 0);
	if (wheel) {
		double zoom = logical(output, desktop).zoom;
		pan(output, desktop, across ? by / zoom : 0, across ? 0 : by / zoom, WHEEL_MS);
	} else {
		push(output, desktop, across ? by : 0, across ? 0 : by);
	}
	return true;
}

/* Two fingers on a touchpad that move apart, or together. */
void qoo_plane_pinch(struct qoo_cursor *cursor, char what, double scale, double dx,
		double dy) {
	int desktop;
	if (what == 'b') {
		cursor->pinch = (struct qoo_gesture){0};
		cursor->pinch_from = 0;
	}
	if (cursor->own || cursor->pinch.cursor || qoo_visit_covers(cursor)) {
		struct qoo_cursor *in = qoo_own_gesture(cursor, &cursor->pinch, what == 'b');
		if (!in || !qoo_plane_movable(in) || what == 'e') {
			cursor->pinch_from = 0;
		} else if (what == 'b') {
			cursor->pinch_from = qoo_own_zoom(in);
		} else if (cursor->pinch_from > 0 && scale > 0) {
			qoo_own_pinch(in, cursor->pinch_from * scale, dx, dy);
		}
		return;
	}
	struct qoo_output *output = movable(cursor, &desktop);
	if (!output || desktop != output->desktop) {
		cursor->pinch_from = 0;
		return;
	}
	if (what == 'b') {
		cursor->pinch_from = zoom_soon(output, desktop);
	} else if (what == 'u' && cursor->pinch_from > 0 && scale > 0) {
		double zoom = cursor->pinch_from * scale;
		pinch_to(output, fabs(zoom - 1) < 0.05 ? 1 : zoom, cursor->wlr_cursor->x,
			cursor->wlr_cursor->y);
		if (dx != 0 || dy != 0) {
			push(output, desktop, -dx, -dy);
		}
	} else if (what == 'e') {
		cursor->pinch_from = 0;
	}
}

/* ---- a window carried to the edge ------------------------------------------- */

/* Which way it is pushing: where there is no other screen to go to. */
static void edges_at(struct qoo_cursor *cursor, struct qoo_output *output, int *dx,
		int *dy) {
	double lx = cursor->wlr_cursor->x, ly = cursor->wlr_cursor->y;
	struct wlr_box *box = &output->box, *usable = &output->usable;
	struct wlr_output_layout *layout = cursor->server->output_layout;
	bool alone = qoo_cursor_view(cursor) != NULL;
	*dx = lx < box->x + EDGE && (alone ||
		!wlr_output_layout_output_at(layout, box->x - 4, ly)) ? -1 :
		lx >= box->x + box->width - EDGE && (alone ||
		!wlr_output_layout_output_at(layout, box->x + box->width + 4, ly)) ? 1 : 0;
	*dy = ly < usable->y + EDGE && (alone ||
		!wlr_output_layout_output_at(layout, lx, box->y - 4)) ? -1 :
		ly >= box->y + box->height - EDGE && (alone ||
		!wlr_output_layout_output_at(layout, lx, box->y + box->height + 4)) ? 1 : 0;
}

static int edge_tick(void *data) {
	struct qoo_server *server = data;
	bool more = false;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		int desktop, dx, dy;
		if (cursor->own && cursor->edging) {
			cursor->edging = cursor->mode == QOO_MODE_MOVE && qoo_own_edge(cursor, true);
			more = more || cursor->edging;
			continue;
		}
		struct qoo_output *output = cursor->mode == QOO_MODE_MOVE ?
			movable(cursor, &desktop) : NULL;
		if (!cursor->edging || !output) {
			cursor->edging = false;
			continue;
		}
		edges_at(cursor, output, &dx, &dy);
		cursor->edging = dx || dy;
		if (cursor->edging) {
			double zoom = logical(output, desktop).zoom;
			pan(output, desktop, dx * EDGE_PACE / zoom, dy * EDGE_PACE / zoom, 0);
			more = true;
		}
	}
	if (more) {
		wl_event_source_timer_update(server->edge_timer, EDGE_MS);
	}
	return 0;
}

/* A window is being carried about: held against an edge, it takes the view
 * along. */
void qoo_plane_edge(struct qoo_cursor *cursor) {
	int desktop, dx = 0, dy = 0;
	struct qoo_output *output = movable(cursor, &desktop);
	if (cursor->own) {
		dx = qoo_own_edge(cursor, false);
	} else if (!output) {
		cursor->edging = false;
		return;
	} else {
		edges_at(cursor, output, &dx, &dy);
	}
	if (!dx && !dy) {
		cursor->edging = false;
	} else if (!cursor->edging) {
		cursor->edging = true;
		wl_event_source_timer_update(cursor->server->edge_timer, EDGE_WAIT);
	}
}

/* ---- pointing at the map ---------------------------------------------------- */

bool qoo_plane_map_at(struct qoo_server *server, double lx, double ly) {
	struct qoo_output *output = qoo_output_at(server, lx, ly);
	return output && map_part_at(output->plane, lx, ly) != MAP_NONE;
}

void qoo_plane_map_motion(struct qoo_cursor *cursor) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	struct qoo_plane *plane = output ? output->plane : NULL;
	enum map_part part = map_part_at(plane, cursor->wlr_cursor->x,
		cursor->wlr_cursor->y);
	if (plane && plane->map && plane->map_hot != (int)part) {
		plane->map_hot = part;
		qoo_plane_touch(output);
	}
}

void qoo_plane_map_press(struct qoo_cursor *cursor, uint32_t button) {
	double lx = cursor->wlr_cursor->x, ly = cursor->wlr_cursor->y, x, y;
	int desktop;
	struct qoo_output *output = movable(cursor, &desktop);
	if (!output || desktop != output->desktop || !output->plane) {
		return;
	}
	enum map_part part = map_part_at(output->plane, lx, ly);
	if (button == BTN_RIGHT) {
		qoo_menu_desktop(cursor, output, desktop);
		return;
	} else if (button != BTN_LEFT) {
		return;
	}
	middle(output, &x, &y);
	switch (part) {
	case MAP_OUT:
		qoo_plane_step(cursor, -1, false);
		break;
	case MAP_IN:
		qoo_plane_step(cursor, 1, false);
		break;
	case MAP_RESET:
		if (state(output, desktop)->zoom != 1) {
			qoo_plane_toggle(cursor, false);
		}
		break;
	case MAP_FIT:
		fit(output, desktop);
		break;
	case MAP_AREA:
		qoo_plane_grab(cursor);
		cursor->pan_map = true;
		output->plane->map_held = true;
		map_go(output, lx, ly);
		break;
	default:
		break;
	}
}

/* ---- making a desktop infinite, and ordinary again --------------------------- */

/* One way across: where a window goes among the others, so that they all lie
 * on the screen in the order they were in. */
static int squeezed(int at, int size, int all_at, int all_size, int to, int room) {
	if (all_size <= room) {
		int over = all_at + all_size - (to + room), under = to - all_at;
		return at + (under > 0 ? under : over > 0 ? -over : 0);
	}
	if (all_size <= size || room <= size) {
		return to;
	}
	return to + (int)((double)(at - all_at) * (room - size) / (all_size - size));
}

void qoo_plane_bring_in(struct wlr_box *frame, const struct wlr_box *all,
		const struct wlr_box *room) {
	frame->x = squeezed(frame->x, frame->width, all->x, all->width, room->x, room->width);
	frame->y = squeezed(frame->y, frame->height, all->y, all->height, room->y, room->height);
}

static void bring_in(struct qoo_output *output, int desktop) {
	struct wlr_box all, *room = &output->usable;
	bool any;
	everything(output, desktop, &all, &any);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (!any || !lies_on(toplevel, output, desktop)) {
			continue;
		}
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		toplevel->anchored = 0; // (to where it was)
		qoo_plane_bring_in(&frame, &all, room);
		wlr_scene_node_set_position(&toplevel->tree->node, frame.x, frame.y);
	}
}

/* True if it could be done: one made for a full-screen window stays as it
 * is. */
bool qoo_plane_set(struct qoo_output *output, int desktop, bool on) {
	struct qoo_server *server = output->server;
	if (desktop < 0 || desktop >= output->ndesktops ||
			(on && output->desktop_owner[desktop])) {
		return false;
	}
	if (qoo_plane_on(output, desktop) == on) {
		return true;
	}
	struct qoo_toplevel *toplevel, *tmp;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if ((cursor->mode == QOO_MODE_PAN && cursor->pan_output == output &&
				cursor->pan_desktop == desktop) || (cursor->mode == QOO_MODE_RESIZE &&
				cursor->grabbed && cursor->grabbed->output == output &&
				cursor->grabbed->desktop == desktop)) {
			qoo_cursor_end_interactive(cursor); // (its other side is not where it was)
		}
	}
	if (on) {
		/* (One that covers it in its place has no place here.) */
		wl_list_for_each_safe(toplevel, tmp, &server->toplevels, link) {
			if (toplevel->output == output && toplevel->desktop == desktop &&
					toplevel->fullscreen) {
				qoo_toplevel_set_fullscreen(toplevel, false, false);
			}
		}
		*state(output, desktop) = (struct qoo_plane_state){.on = true, .zoom = 1};
		qoo_reopen_plane(output, desktop, true);
	} else {
		qoo_reopen_plane(output, desktop, false);
		bring_in(output, desktop);
		*state(output, desktop) = (struct qoo_plane_state){.zoom = 1};
	}
	if (desktop == output->desktop) {
		qoo_plane_sync(output);
	}
	qoo_own_forget(output, desktop);
	bool moved = false;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output && toplevel->desktop == desktop) {
			moved = qoo_toplevel_apply_view(toplevel) || moved;
			qoo_toplevel_refit(toplevel);
		}
	}
	if (moved) {
		qoo_toplevel_restack(server);
	}
	if (output->plane) {
		output->plane->map_until = qoo_now_msec() + 2 * MAP_STAY;
		output->plane->dirty = true;
		wlr_output_schedule_frame(output->wlr_output);
	}
	qoo_desktops_save(output);
	qoo_arrange_changed(server, NULL);
	pointers_update(output);
	qoo_panel_update(server);
	wlr_log(WLR_INFO, "desktop %d of %s is %s", desktop + 1, output->wlr_output->name,
		on ? "infinite" : "an ordinary one");
	return true;
}

/* All the desktops of every screen, and the ones there will be. */
void qoo_plane_set_all(struct qoo_server *server, bool on) {
	qoo_setting_set(server, "infinite", on ? "on" : "off");
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			qoo_plane_set(output, d, on);
		}
	}
}

/* Are they all? */
bool qoo_plane_everywhere(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			if (!output->planes[d].on && !output->desktop_owner[d]) {
				return false;
			}
		}
	}
	return qoo_plane_usual();
}

/* Are new ones made infinite? */
bool qoo_plane_usual(void) {
	const char *setting = getenv("QOO_INFINITE");
	return setting && !strcmp(setting, "on");
}

/* ---- comings and goings ------------------------------------------------------- */

/* The desktops of a screen are about to change places, or its size does:
 * nothing is on its way anywhere. */
void qoo_plane_settle(struct qoo_output *output) {
	struct qoo_plane *plane = output->plane;
	if (!plane) {
		return;
	}
	push_apply(output);
	if (plane->glide) {
		qoo_anim_cancel(plane->glide);
		plane->glide = NULL;
		qoo_plane_touch(output);
		plane->dirty = true;
	}
}

void qoo_plane_output_gone(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->pan_output == output) {
			cursor->pan_output = NULL;
			qoo_cursor_end_interactive(cursor);
		}
	}
	struct qoo_plane *plane = output->plane;
	if (!plane) {
		return;
	}
	output->plane = NULL;
	qoo_anim_cancel(plane->glide);
	copies_clear(plane);
	map_hide(plane);
	struct wlr_scene_node *node, *tmp;
	wl_list_for_each_safe(node, tmp, &plane->windows->children, link) {
		wlr_scene_node_reparent(node, server->layer_windows);
	}
	wlr_scene_node_destroy(&plane->holder->node);
	wlr_scene_node_destroy(&plane->grid->node);
	wlr_scene_node_destroy(&plane->copies->node);
	wl_event_source_remove(plane->map_timer);
	free(plane->lines);
	free(plane);
}

void qoo_plane_init(struct qoo_server *server, struct wlr_compositor *compositor) {
	server->new_surface.notify = new_surface;
	wl_signal_add(&compositor->events.new_surface, &server->new_surface);
	server->edge_timer = wl_event_loop_add_timer(server->loop, edge_tick, server);
}

/* ---- the control socket --------------------------------------------------------- */

static void write_box(FILE *out, const char *name, const struct wlr_box *box) {
	fprintf(out, "\"%s\":{\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}", name, box->x,
		box->y, box->width, box->height);
}

/* {"x":…,"y":…,"zoom":…}: how far the middle of the view has come from where
 * it began, and how big things are in it. */
void qoo_plane_write(struct qoo_output *output, int desktop, FILE *out) {
	if (!qoo_plane_on(output, desktop)) {
		fputs("null", out);
		return;
	}
	struct qoo_plane_state *p = state(output, desktop);
	fprintf(out, "{\"x\":%.0f,\"y\":%.0f,\"zoom\":%.4g}", p->x + p->rest_x,
		p->y + p->rest_y, p->zoom);
}

void qoo_plane_describe(struct qoo_cursor *cursor, FILE *out) {
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	fprintf(out, "{\"ok\":true,\"output\":");
	qoo_home_location(out, output);
	fprintf(out, ",\"desktop\":%d,\"infinite\":%s,\"view\":", desktop + 1,
		qoo_plane_on(output, desktop) ? "true" : "false");
	if (cursor->own && qoo_plane_on(output, desktop)) {
		qoo_own_write(cursor, out);
	} else if (output) {
		qoo_plane_write(output, desktop, out);
	} else {
		fputs("null", out);
	}
	struct qoo_plane *plane = output && desktop == output->desktop ? output->plane : NULL;
	if (cursor->own) {
		fprintf(out, ",\"near\":%u", qoo_own_near(cursor));
	}
	fprintf(out, ",\"moving\":%s,\"map\":", plane && plane->glide ? "true" : "false");
	if (plane && plane->map) {
		static const char *const names[MAP_PARTS] = {"", "area", "out", "reset", "in",
			"fit"};
		fputc('{', out);
		write_box(out, "box", &plane->map_box);
		for (int i = MAP_AREA; i < MAP_PARTS; i++) {
			fputc(',', out);
			write_box(out, names[i], &plane->part[i]);
		}
		fputc('}', out);
	} else {
		fputs("null", out);
	}
	fputc('}', out);
}

/* view CURSOR [pan DX DY | zoom in|out|N [X Y] | fit | reset | to WINDOW |
 * near [WINDOW] | back]:
 * the view of the infinite desktop that cursor is on. Why not, or NULL. */
const char *qoo_plane_command(struct qoo_cursor *cursor, char *rest) {
	char *what = qoo_next_word(&rest);
	int desktop;
	struct qoo_output *output = NULL;
	desktop = qoo_cursor_desktop(cursor, &output);
	if (!what[0]) {
		return NULL;
	} else if (cursor->own && (!strcmp(what, "near") || !strcmp(what, "back"))) {
		/* (This is for any desktop: a window as wide as their screen.) */
		char *which = qoo_next_word(&rest);
		struct qoo_toplevel *toplevel = what[0] == 'b' ? NULL : !which[0] ? cursor->focus :
			qoo_toplevel_by_id(cursor->server, (uint32_t)atoi(which));
		if (what[0] == 'n' && !qoo_own_near_can(cursor, toplevel)) {
			return which[0] ? "there is no such window for them there" :
				"they are in no window: say which";
		}
		qoo_own_near_set(cursor, toplevel);
		return NULL;
	} else if (!qoo_plane_on(output, desktop)) {
		return "that cursor is not on an infinite desktop";
	} else if (cursor->own) {
		return qoo_own_command(cursor, what, rest);
	} else if (!may_move(cursor, output, desktop)) {
		return "that desktop is on the screen, and people are looking at it: a "
			"lent cursor moves the view only on one that is out of sight";
	}
	output = movable(cursor, &desktop);
	if (!output) {
		return "that desktop is not to be seen now";
	}
	double a, b;
	if (!strcmp(what, "pan")) {
		if (!qoo_number(qoo_next_word(&rest), &a) || !qoo_number(qoo_next_word(&rest), &b)) {
			return "usage: view CURSOR pan DX DY";
		}
		pan(output, desktop, a, b, GO_MS);
	} else if (!strcmp(what, "zoom")) {
		char *how = qoo_next_word(&rest);
		double zoom;
		if (desktop != output->desktop) {
			return "out of sight a desktop is always at 100%";
		}
		middle(output, &a, &b);
		if (!strcmp(how, "in") || !strcmp(how, "out")) {
			qoo_plane_step(cursor, how[0] == 'i' ? 1 : -1, false);
		} else if (!qoo_number(how, &zoom) || zoom <= 0) {
			return "usage: view CURSOR zoom in|out|N [X Y]  (N: 1 is 100%)";
		} else {
			char *x = qoo_next_word(&rest), *y = qoo_next_word(&rest);
			if (x[0] && (!qoo_number(x, &a) || !qoo_number(y, &b))) {
				return "usage: view CURSOR zoom in|out|N [X Y]  (N: 1 is 100%)";
			}
			zoom_at(output, desktop, zoom, a, b, ZOOM_MS);
		}
	} else if (!strcmp(what, "fit")) {
		fit(output, desktop);
	} else if (!strcmp(what, "reset")) {
		middle(output, &a, &b);
		zoom_at(output, desktop, 1, a, b, ZOOM_MS);
	} else if (!strcmp(what, "to")) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(cursor->server,
			(uint32_t)atoi(qoo_next_word(&rest)));
		if (!toplevel || !lies_on(toplevel, output, desktop) ||
				!qoo_may(cursor, toplevel, QOO_BOX)) {
			return "no such window on that desktop";
		}
		qoo_plane_reveal(cursor, toplevel);
	} else {
		return "usage: view CURSOR [pan DX DY | zoom in|out|N [X Y] | fit | reset | to WINDOW]";
	}
	return NULL;
}
