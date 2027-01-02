/*
 * A screen of one's own.
 *
 * Somebody who comes from elsewhere can have more than a picture of one
 * desktop (audience.c): a screen that is theirs. They are on whichever desktop
 * they like, whatever the others look at, and turn to another by themselves.
 * There is a bar, with what is on that desktop; there are the apps, menus and
 * settings; and windows are moved, resized and closed as at the main screen.
 *
 * The desktops are the same ones for everybody. What is somebody's own is where
 * they look at them from: an infinite one is seen by each from another place,
 * as near or as far as they like; one with edges is made to fit. Others who are
 * on that desktop are seen there with their pointers.
 *
 * It is made of what there was. Their cursor goes about the desktops like an
 * agent's (view.c), so what they are on is kept going when the main screen
 * shows another. Their picture goes where their cursor goes. What is in front
 * of the windows is drawn in that picture and not on the desk: nobody else sees
 * what menu they have open. And what they may do goes by the same rules as for
 * everyone (access.c): a window that is not for them to see is a box in it, or
 * is not there.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "audience.h"
#include "shell.h"

#define KEEP 90     // how much of what there is stays in sight, at least
#define SEEN 24     // how much of a window has to be, to say that it is
#define EDGE 6      // how near the edge a window is held to move the view
#define EDGE_PACE 14

static double within(double v, double low, double high) {
	return v < low ? low : v > high ? high : v;
}

static struct qoo_audience *own_of(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = cursor && cursor->own ?
		qoo_audience_by_id(cursor->server, cursor->guest) : NULL;
	return audience && audience->cursor == cursor ? audience : NULL;
}

/* Use the ordinary inset when deciding which screens are narrow. Otherwise
 * changing the bar itself would change the cutoff on a phone turned sideways. */
static bool touch_view(struct qoo_audience *a) {
	if (!a || a->visiting) return false;
	struct wlr_box area = {.width = a->width, .height = a->height - a->server->panel_height};
	return a->coarse || qoo_phone_area(&area);
}

/* Higher for a finger. But with the keyboard of a phone up there is hardly room for one thing
 * below it, and that is what they are typing for. */
static int bar_height(struct qoo_audience *a) {
	int normal = a->server->panel_height;
	return normal && touch_view(a) && a->height >= 300 ? 44 : normal;
}

bool qoo_own_touch(struct qoo_cursor *cursor) {
	return touch_view(own_of(cursor));
}

int qoo_own_bar(struct qoo_cursor *cursor) {
	struct qoo_audience *a = own_of(cursor);
	return a ? bar_height(a) : cursor->server->panel_height;
}

/* Where what a cursor has under its hand is: on the screens, or in their
 * picture. (And that is where its menus are.) */
void qoo_cursor_glass(struct qoo_cursor *cursor, double *x, double *y) {
	*x = cursor->guest ? cursor->guest_x : cursor->wlr_cursor->x;
	*y = cursor->guest ? cursor->guest_y : cursor->wlr_cursor->y;
}

/* The part of the screen there, less the bar, that a menu can be in. */
void qoo_cursor_glass_area(struct qoo_cursor *cursor, double x, double y,
		struct wlr_box *area) {
	struct qoo_audience *audience = own_of(cursor);
	if (audience) {
		int bar = bar_height(audience);
		*area = (struct wlr_box){0, bar, audience->width, audience->height - bar};
	} else if (cursor->fence && cursor->fence->home) {
		*area = cursor->fence->usable;
	} else {
		qoo_output_usable_box(cursor->server, x, y, area);
	}
}

static bool infinite(struct qoo_audience *audience) {
	return qoo_plane_on(audience->output, audience->desktop);
}

/* It is another picture from now on, as of the next one. */
static void changed(struct qoo_audience *audience) {
	audience->dirty = true;
	wlr_output_schedule_frame(audience->wlr_output);
}

/* ---- where it is looked at from ------------------------------------------- */

static struct own_view *view_of(struct qoo_audience *audience, bool make) {
	return qoo_plane_own(audience->output, audience->desktop, audience->who->id, make);
}

/* All that is there for them, as a box; false: nothing. */
static bool everything(struct qoo_audience *audience, double box[4]) {
	bool any = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &audience->server->toplevels, link) {
		if (!qoo_audience_sees(audience, toplevel) || !qoo_toplevel_on_plane(toplevel)) {
			continue;
		}
		struct wlr_box frame;
		qoo_audience_frame(audience, toplevel, &frame);
		box[0] = any ? fmin(box[0], frame.x) : frame.x;
		box[1] = any ? fmin(box[1], frame.y) : frame.y;
		box[2] = any ? fmax(box[2], frame.x + frame.width) : frame.x + frame.width;
		box[3] = any ? fmax(box[3], frame.y + frame.height) : frame.y + frame.height;
		any = true;
	}
	return any;
}

/* Half of what there is room for in the picture. */
static double half_w(struct qoo_audience *audience) {
	return audience->mx;
}

static double half_h(struct qoo_audience *audience) {
	return audience->height - audience->my;
}

static void home(struct qoo_audience *audience, double *x, double *y) {
	struct qoo_output *output = audience->output;
	*x = output->usable.x - output->box.x + output->usable.width / 2.0;
	*y = output->usable.y - output->box.y + output->usable.height / 2.0;
}

/* How big things can be for that much of the desktop to be in the picture. */
static double fitting(struct qoo_audience *audience, double w, double h) {
	if (w <= 2 * half_w(audience) && h <= 2 * half_h(audience)) {
		return 1;
	}
	return within(fmin(2 * (half_w(audience) - FIT_MARGIN) / w,
		2 * (half_h(audience) - FIT_MARGIN) / h), ZOOM_LEAST, 1);
}

static double whole(struct qoo_audience *audience, double *x, double *y) {
	double all[4];
	home(audience, x, y);
	if (!everything(audience, all)) {
		return 1;
	}
	*x = (all[0] + all[2]) / 2;
	*y = (all[1] + all[3]) / 2;
	return fitting(audience, all[2] - all[0], all[3] - all[1]);
}

/* Look from there: not so far off that nothing is left of what there is. (If
 * nothing was to begin with, they can only come nearer.) */
static void look(struct qoo_audience *audience, double x, double y, double zoom) {
	double all[4], low[2], high[2], half[2] = {half_w(audience) / zoom,
		half_h(audience) / zoom};
	if (!everything(audience, all)) {
		home(audience, &all[0], &all[1]);
		all[2] = all[0];
		all[3] = all[1];
	}
	for (int i = 0; i < 2; i++) {
		double keep = fmin(KEEP / zoom, (all[i + 2] - all[i]) / 2);
		low[i] = all[i] + keep - half[i];
		high[i] = all[i + 2] - keep + half[i];
	}
	audience->x = within(x, fmin(low[0], audience->x), fmax(high[0], audience->x));
	audience->y = within(y, fmin(low[1], audience->y), fmax(high[1], audience->y));
	bool sized = zoom != audience->zoom || audience->near.id;
	if (audience->near.id) audience->nprevious = 0;
	audience->near.id = 0; // (they look from where they say now)
	audience->zoom = zoom;
	if (zoom == 1) { // (a point of theirs is a point of the desktop)
		audience->x = floor(audience->x) + audience->mx - floor(audience->mx);
		audience->y = floor(audience->y) + audience->my - floor(audience->my);
	}
	struct own_view *view = view_of(audience, true);
	view->x = audience->x;
	view->y = audience->y;
	view->zoom = audience->zoom;
	view->fitted = false;
	changed(audience);
	if (sized) {
		qoo_panel_update(audience->server); // (it says how big things are)
	}
}

/* All of it, from there: and that is how it stays when their screen turns. */
static void fit(struct qoo_audience *audience) {
	double zoom = whole(audience, &audience->x, &audience->y);
	look(audience, audience->x, audience->y, zoom);
	view_of(audience, true)->fitted = true;
}

/* Fit the whole desktop. A little room around it, or a few points less of its
 * edges, keeps the letters sharp: to stretch them by a few percent does not. */
void qoo_own_glass(struct qoo_audience *audience, const struct wlr_box *box,
		struct own_view *view) {
	const struct wlr_box *screen = &audience->output->box;
	view->x = box->x - screen->x + box->width / 2.0;
	view->y = box->y - screen->y + box->height / 2.0;
	double zoom = wlr_box_empty(box) ? 1 : fmin(2 * half_w(audience) / box->width,
		2 * half_h(audience) / box->height);
	view->zoom = zoom > 0.99 && zoom <= 1.05 ? 1 : fmin(zoom, ZOOM_MOST);
}

/* ---- a window brought up to them -------------------------------------------- */

/* On a small screen a whole desktop is there, and too small to work in. This
 * brings one window up close. The window stays as it is, and so
 * does everybody else's picture. */

#define STILL_MS 400 // a second press lands where the first one did
#define NONE UINT32_MAX // (of near.then: they go back to where they looked from)

static bool can_be_near(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	/* (On an infinite desktop, one that is on every desktop is on the glass.) */
	return toplevel && audience->cursor && !audience->server->locked &&
		qoo_audience_sees(audience, toplevel) && qoo_may_use(audience->cursor, toplevel) &&
		!(toplevel->sticky && infinite(audience));
}

/* Start with the first line. The pointer may still be over the app
 * launcher or a window list, which says nothing about where to type. */
static void near_to(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	struct near *near = &audience->near;
	struct qoo_toplevel *was = qoo_toplevel_by_id(audience->server, near->id);
	/* (A question about a widget is a window by itself: back to the widget then.) */
	*near = (struct near){.id = toplevel->id, .timer = near->timer, .about =
		qoo_widget_asks(toplevel) && was && was->widget ? was->id : 0};
}

/* Leave room for both halves of a line. A letter may draw a little higher
 * or lower than the last one, so leave a little more when we do move. */
static double line_in_sight(double top, double at, double part) {
	if (at - top < 12 || top + part - at < 12) {
		/* When the keyboard covers it completely, leave room for a
		 * line break too. A page may redraw all at once as it wraps. */
		double margin = fmin(at > top + part + 40 ? 40 : 20, part / 2);
		return within(top, at + margin - part, at - margin);
	}
	return top;
}

/* Allow for the address bar coming and going on its own. */
static bool room_for_keys(int before, int height) {
	return before - height > before / 8;
}

/* Where that is looked at from. */
static void near_place(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	struct near *near = &audience->near;
	struct qoo_toplevel *parent = qoo_toplevel_parent(toplevel);
	struct wlr_box frame;
	near->parent = parent ? parent->id : near->about;
	near->then = 0;
	qoo_audience_frame(audience, toplevel, &frame);
	double wide = 2 * half_w(audience), high = 2 * half_h(audience);
	double zoom = wide / fmax(frame.width, 1), whole = high / fmax(frame.height, 1);
	if (fmin(zoom, whole) >= (toplevel->widget ? 0.5 : 0.75)) {
		/* Keep the whole frame in sight when it is large enough to read.
		 * At native size the letters stay sharp. (A widget is a picture more
		 * than a text: nobody can play with half of a board.) */
		zoom = fmin(1, fmin(zoom, whole));
	} else if (whole < zoom && whole > zoom * 0.75) {
		zoom = whole; // (all of it, if there is not much missing)
	}
	zoom = within(zoom, ZOOM_LEAST, ZOOM_MOST);
	zoom = zoom > 1 && zoom < 1.01 ? 1 : zoom;
	bool typing = room_for_keys(near->height, audience->height);
	if (typing) {
		zoom = fmin(zoom, near->old_zoom); // no nearer for having less room
	} else if (near->height) {
		near->top = near->old_top; // go back as far as the last line allows
	}
	near->zoom = zoom;
	near->x = frame.x + frame.width / 2.0;
	near->y = frame.y + frame.height / 2.0;
	double part = high / zoom;
	if (frame.height > part + 1) {
		double low = frame.height - part;
		near->top = within(near->top, 0, low);
		double at = within(near->at, 0, frame.height), in = (at - near->top) / part;
		if (near->pressed && (in < 0.25 || in > 0.75)) {
			near->top = at - part / 2; // (there is more, that way)
		}
		/* Leave that place where it is if possible. On a phone turned
		 * sideways the page itself slides the picture above the keys. */
		near->top = near->height ? line_in_sight(near->top, at, part) :
			within(near->top, at + 1 / zoom - part, at);
		near->top = within(near->top, 0, low);
		near->y = frame.y + near->top + part / 2;
	} else {
		near->top = 0;
	}
	if (!typing) near->height = 0;
	near->pressed = false;
	if (zoom == 1) { // (a point of theirs is a point of the desktop)
		near->x = floor(near->x) + audience->mx - floor(audience->mx);
		near->y = floor(near->y) + audience->my - floor(audience->my);
	}
}

/* A window may be put away or permission to use it taken back
 * even while another window fills the phone. */
static void check_previous(struct qoo_audience *a) {
	int n = 0;
	for (int i = 0; i < a->nprevious; i++) {
		struct fitted_window w = a->previous[i];
		if (can_be_near(a, qoo_toplevel_by_id(a->server, w.id))) a->previous[n++] = w;
	}
	a->nprevious = n;
}

/* A second document can take the place of one that filled the phone.
 * Only remember windows they had up close, never a question of one. */
static void remember_fit(struct qoo_audience *a, struct qoo_toplevel *next) {
	struct near *near = &a->near;
	if (near->parent || qoo_toplevel_parent(next) || qoo_widget_asks(next) || !qoo_compact_bar(a->cursor, a->width) ||
			!can_be_near(a, qoo_toplevel_by_id(a->server, near->id))) {
		return;
	}
	int n = 0;
	for (int i = 0; i < a->nprevious; i++) {
		if (a->previous[i].id != next->id) a->previous[n++] = a->previous[i];
	}
	if (n == (int)(sizeof(a->previous) / sizeof(a->previous[0]))) {
		n--;
		memmove(a->previous, a->previous + 1, n * sizeof(a->previous[0]));
	}
	a->previous[n++] = (struct fitted_window){near->id, near->top, near->at};
	a->nprevious = n;
}

/* Do not choose which window gets the keys. If it is one they saw up
 * close, return to the same line when it is time to move the picture. */
static struct qoo_toplevel *previous_fit(struct qoo_audience *a) {
	struct qoo_toplevel *focus = a->cursor->focus;
	while (a->nprevious > 0) {
		struct fitted_window w = a->previous[--a->nprevious];
		if (focus && w.id == focus->id) {
			near_to(a, focus);
			a->near.top = w.top;
			a->near.at = w.at;
			return focus;
		}
	}
	return NULL;
}

/* Which one it is by now: the one it was, or what that belonged to when it has been
 * closed; but another when they have gone to that. NULL: none. (What they type is
 * always for a window that they see.) */
static struct qoo_toplevel *near_next(struct qoo_audience *audience) {
	if (audience->near.then) {
		struct qoo_toplevel *then = qoo_toplevel_by_id(audience->server, audience->near.then);
		return can_be_near(audience, then) ? then : NULL;
	}
	struct qoo_toplevel *focus = audience->cursor->focus,
		*toplevel = qoo_toplevel_by_id(audience->server, audience->near.id);
	if (!can_be_near(audience, toplevel)) {
		toplevel = qoo_toplevel_by_id(audience->server, audience->near.parent);
		if (!can_be_near(audience, toplevel)) {
			return NULL;
		}
	}
	return !focus || focus == toplevel ? toplevel :
		can_be_near(audience, focus) ? focus : NULL;
}

/* Look at it from there, as things are; and from where they were before if there
 * is none any more. Nothing moves while they press, also when it is closed then.
 * (Nor behind the lock: it is there again afterwards.) */
static void near_aim(struct qoo_audience *audience) {
	struct qoo_cursor *cursor = audience->cursor;
	struct near *near = &audience->near;
	uint32_t was = near->id;
	double zoom = near->zoom;
	bool still = near->still && (int32_t)(near->still - qoo_now_msec()) > 0;
	still = near->zoom > 0 && (still || cursor->buttons_down > 0 ||
		cursor->mode != QOO_MODE_PASSTHROUGH);
	if (!audience->server->locked && audience->nprevious) check_previous(audience);
	if (!still && !audience->server->locked) {
		struct qoo_toplevel *toplevel = near->then == NONE ?
			previous_fit(audience) : near_next(audience);
		if (!toplevel) {
			near->id = 0;
			audience->nprevious = 0;
		} else if (toplevel->id != near->id) {
			remember_fit(audience, toplevel);
			near_to(audience, toplevel);
		}
		if (toplevel) {
			near_place(audience, toplevel);
		}
		if (near->id != was || near->zoom != zoom) {
			qoo_panel_update(audience->server); // (it says so)
		}
	}
	if (near->id == 0 || near->zoom <= 0) {
		return;
	}
	audience->x = near->x;
	audience->y = near->y;
	audience->zoom = near->zoom;
}

static void aim(struct qoo_audience *audience);

/* Which part of the desktop is in their picture, as things are. */
void qoo_own_aim(struct qoo_audience *audience) {
	aim(audience);
	if (audience->near.id) {
		near_aim(audience);
	}
}

/* As they look at it without that, until it is taken up again. */
static uint32_t stand_back(struct qoo_audience *audience) {
	uint32_t near = audience->near.id;
	if (near) {
		audience->near.id = 0;
		aim(audience);
	}
	return near;
}

static void stand_near(struct qoo_audience *audience, uint32_t near) {
	if (near) {
		audience->near.id = near;
		qoo_own_aim(audience);
	}
}

/* One with edges is all there, as big as there is room for. */
static void aim(struct qoo_audience *audience) {
	struct qoo_output *output = audience->output;
	if (!output) {
		return;
	}
	if (infinite(audience)) {
		struct own_view *view = view_of(audience, false);
		if (view) {
			audience->x = view->x;
			audience->y = view->y;
			audience->zoom = view->zoom;
			return;
		}
		uint32_t near = audience->near.id; // (which has nothing to do with this)
		fit(audience);
		audience->near.id = near;
		return;
	}
	struct wlr_box box = !output->home && qoo_desktop_full(output, audience->desktop) ? output->box :
		output->usable;
	if (wlr_box_empty(&box)) {
		return;
	}
	struct own_view view;
	qoo_own_glass(audience, &box, &view);
	audience->x = view.x;
	audience->y = view.y;
	audience->zoom = view.zoom;
}

/* Their cursor is on another desktop now, and so are they. */
static void turn(struct qoo_audience *audience, struct qoo_output *output,
		int desktop) {
	audience->nprevious = 0;
	/* The desktop parks their focus. Remember only whether the same window
	 * should fill their phone again when that focus comes back. */
	bool phone = !audience->visiting && qoo_compact_bar(audience->cursor, audience->width);
	if (audience->output && audience->output->home &&
			qoo_home_owner(audience->output) == audience->who && phone) {
		audience->home_near = audience->near.id;
		audience->near.id = 0;
	}
	bool repaint = audience->output != output && (output->home ||
		(audience->output && audience->output->home));
	audience->output = output;
	if (repaint) qoo_audience_wallpaper(audience);
	audience->desktop = desktop;
	qoo_audience_clocks(audience->server);
	if (audience->home_near && output->home && qoo_home_owner(output) == audience->who) {
		/* Their focus may still be parked until this move finishes. */
		struct qoo_toplevel *window = qoo_toplevel_by_id(audience->server, audience->home_near);
		if (phone && can_be_near(audience, window)) {
			near_to(audience, window);
		}
		audience->home_near = 0;
	}
	audience->near.zoom = 0; // (there is nothing there that has to stay put)
	qoo_own_aim(audience);
	changed(audience);
	qoo_panel_update(audience->server);
}

/* That desktop has edges from now on, or none any more: its windows are not
 * where they were, and nobody looks at it from where they did. */
void qoo_own_forget(struct qoo_output *output, int desktop) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &output->server->audiences, link) {
		if (audience->own && audience->output == output && audience->desktop == desktop) {
			audience->near.zoom = 0; // (nor is it where it was)
			qoo_own_aim(audience);
			changed(audience);
		}
	}
}

/* Put their pointer on the desk where they point, as for a guest; but where
 * they are is for them to say. */
void qoo_own_place(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	if (!audience) {
		return;
	}
	if (!output || wlr_box_empty(&output->box)) {
		if (audience->output) {
			audience->output = NULL; // (until there is a screen again)
			qoo_audience_clocks(audience->server);
			changed(audience);
		}
		return;
	}
	if (output != audience->output || desktop != audience->desktop) {
		turn(audience, output, desktop);
	}
	if (audience->visit && !output->home) {
		qoo_visit_stray(audience->visit); // (that is for the monitor itself to show)
	}
	double x, y;
	qoo_audience_spot(cursor->server, cursor->guest, cursor->guest_x, cursor->guest_y,
		&x, &y);
	struct qoo_map map = {0, 0, 1};
	if (desktop == output->desktop) {
		qoo_plane_map(output, desktop, &map);
	}
	x = map.x + x * map.zoom;
	y = map.y + y * map.zoom;
	const struct wlr_box *box = &output->box;
	wlr_cursor_warp_closest(cursor->wlr_cursor, NULL,
		within(x, box->x, box->x + box->width - 1),
		within(y, box->y, box->y + box->height - 1));
}

void qoo_own_renumber(struct qoo_audience *audience, struct qoo_output *output,
		int index, int by) {
	if (audience->output == output) {
		if (by == 0 || (by < 0 && audience->desktop == index)) {
			audience->desktop = -1; // (it is where their cursor is put, next)
			audience->output = by == 0 ? NULL : output;
			changed(audience); // (with the last screen there is none to go to)
		} else {
			audience->desktop += by > 0 ? audience->desktop >= index :
				-(audience->desktop > index);
		}
	}
}

/* ---- moving about an infinite one ------------------------------------------- */

/* Theirs, if it is an infinite desktop that they are on. */
static struct qoo_audience *roomy(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	return audience && audience->output && !cursor->server->locked &&
		infinite(audience) ? audience : NULL;
}

/* What is under their pointer is something else now. */
static void moved(struct qoo_cursor *cursor) {
	qoo_cursor_update_pointer(cursor, qoo_now_msec());
}

/* The window that is brought up to them, or 0. */
uint32_t qoo_own_near(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	return audience ? audience->near.id : 0;
}

bool qoo_own_near_can(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = own_of(cursor);
	return audience && audience->output && can_be_near(audience, toplevel);
}

/* Bring it up to them; NULL: go back to where they looked from. */
void qoo_own_near_set(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = own_of(cursor);
	if (!audience || (toplevel && !qoo_own_near_can(cursor, toplevel))) {
		return;
	}
	if (toplevel && cursor->focus != toplevel) {
		qoo_cursor_set_focus(cursor, toplevel); // (it is the one they are in)
	}
	audience->nprevious = 0;
	stand_back(audience);
	if (toplevel) {
		near_to(audience, toplevel);
		qoo_own_aim(audience);
	}
	changed(audience);
	moved(cursor);
	qoo_panel_update(cursor->server);
}

static bool at_phone(struct qoo_audience *audience) {
	return audience && !audience->visiting && qoo_compact_bar(audience->cursor, audience->width);
}

/* Is the whole desktop in their picture, as it is by itself? */
static bool sees_all(struct qoo_audience *audience) {
	if (!infinite(audience)) {
		return true;
	}
	/* They may have moved or zoomed, or a window moved out of sight
	 * since they fitted everything. Leave that view alone. */
	struct own_view *view = view_of(audience, false);
	double all[4], w = half_w(audience) / audience->zoom, h = half_h(audience) / audience->zoom;
	return view && view->fitted && everything(audience, all) &&
		all[0] >= audience->x - w && all[2] <= audience->x + w &&
		all[1] >= audience->y - h && all[3] <= audience->y + h;
}

/* At a phone, bring up what they started. Undo fit lasts until another launch,
 * so neither focusing a window nor a dialog appearing is enough. */
void qoo_own_opened(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = own_of(cursor);
	if (at_phone(audience) && !audience->near.id && cursor->focus == toplevel &&
			!qoo_toplevel_parent(toplevel) && sees_all(audience)) {
		qoo_own_near_set(cursor, toplevel);
	}
}

/* How large one of our own windows has to be to fill their phone: it is laid out for
 * any size, and large letters are worth more there than a large window. False: they
 * are at no phone. (The keyboard may be there just now, and goes again.) */
bool qoo_own_fill(struct qoo_cursor *cursor, int *width, int *height) {
	struct qoo_audience *audience = own_of(cursor);
	if (!at_phone(audience)) {
		return false;
	}
	*width = audience->width;
	*height = audience->height - bar_height(audience);
	int least = *width < 600 ? *width * 3 / 2 : 320;
	*height = *height < least ? least : *height;
	return true;
}

/* The list of widgets is up close, and their phone is turned, or folded out. */
static void refill(struct qoo_audience *audience, struct qoo_toplevel *ours) {
	struct wlr_box box;
	qoo_toplevel_frame_box(ours, &box);
	int w = ours->own_w + box.width - ours->content_w, h = ours->own_h + box.height - ours->content_h;
	if (!qoo_own_fill(audience->cursor, &w, &h)) { // as it is on a monitor, if there is room
		w = (int)fmin(w, audience->width);
		h = (int)fmin(h, audience->height - bar_height(audience));
	}
	box.x += (box.width - w) / 2;
	box.y += (box.height - h) / 2;
	box.width = w;
	box.height = h;
	qoo_toplevel_set_frame_box(ours, &box);
	qoo_toplevel_refit(ours);
}

/* So does a widget that they have added or gone to, a copy, or what is asked about one:
 * also when another widget or the list of them is up close. What else they have up close
 * stays. (When they have done with a question, what they had before comes back.) */
void qoo_own_shown(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = own_of(cursor);
	struct qoo_toplevel *near = audience && audience->near.id ?
		qoo_toplevel_by_id(audience->server, audience->near.id) : NULL;
	if (!at_phone(audience) || !can_be_near(audience, toplevel)) {
		return;
	} else if (near && near->hands) {
		qoo_cursor_set_focus(cursor, toplevel); // (the picture goes with that)
	} else if (!near && (audience->near.id || sees_all(audience))) {
		qoo_own_near_set(cursor, toplevel);
	}
}

static int near_settled(void *data) {
	struct qoo_audience *audience = data;
	audience->near.still = 0;
	if (audience->near.id && audience->cursor && audience->cursor->buttons_down == 0) {
		qoo_own_aim(audience);
		changed(audience);
		moved(audience->cursor);
	}
	return 0;
}

/* What their keys are for when that window goes, if it is brought up to them or was
 * about to be: what it belonged to, or the one that is there still. NULL: that is not
 * for here to say, and (`lost`) there is none that they have asked for. */
struct qoo_toplevel *qoo_own_after(struct qoo_cursor *cursor, struct qoo_toplevel *gone,
		bool *lost) {
	struct qoo_audience *audience = own_of(cursor);
	struct near *near = audience ? &audience->near : NULL;
	*lost = false;
	if (!near || !near->id || (gone->id != near->id && gone->id != near->then)) {
		return NULL;
	}
	struct qoo_toplevel *parent = qoo_toplevel_parent(gone);
	if (!parent && gone->id == near->id) {
		parent = qoo_toplevel_by_id(cursor->server, near->parent);
	}
	if (can_be_near(audience, parent) && qoo_toplevel_with(parent, cursor)) {
		return parent;
	}
	struct qoo_toplevel *still = qoo_toplevel_by_id(cursor->server, near->id);
	*lost = still == gone || !can_be_near(audience, still) ||
		!qoo_toplevel_with(still, cursor);
	if (*lost && (gone->mapped || near->parent)) audience->nprevious = 0;
	return *lost ? NULL : still;
}

/* The ordinary fallback has chosen a focus. It only fills the phone
 * if they already had it up close. */
void qoo_own_lost(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	if (audience) {
		audience->near.then = NONE;
	}
}

/* Does it lie over all the rest for them: it, and what belongs to it? Whatever the
 * others have put in front of it. */
bool qoo_own_lifts(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *near = audience->near.id ?
		qoo_toplevel_by_id(audience->server, audience->near.id) : NULL;
	return near && (toplevel == near || qoo_toplevel_belongs(toplevel, near));
}

/* They press, or have let go: the picture stays as it is meanwhile, and, where it
 * was the picture they pressed, a little longer. */
void qoo_own_pressed(struct qoo_cursor *cursor, bool down) {
	struct qoo_audience *audience = own_of(cursor);
	struct near *near = audience ? &audience->near : NULL;
	if (!near || !near->id) {
		return;
	}
	struct qoo_toplevel *toplevel = qoo_toplevel_by_id(cursor->server, near->id);
	if (down) {
		near->held = !cursor->launcher && cursor->guest_y >= bar_height(audience) &&
			!qoo_exit_note_at(cursor, cursor->guest_x, cursor->guest_y);
	}
	if (down && near->held && can_be_near(audience, toplevel)) {
		struct wlr_box frame;
		qoo_audience_frame(audience, toplevel, &frame);
		double x = audience->x + (cursor->guest_x - audience->mx) / audience->zoom - frame.x;
		double y = audience->y + (cursor->guest_y - audience->my) / audience->zoom - frame.y;
		if (x >= 0 && y >= 0 && x < frame.width && y < frame.height) {
			near->at = y;
			near->pressed = !qoo_typing_shown(cursor); // (a page that slides it itself)
		}
	}
	if (!near->timer) {
		near->timer = wl_event_loop_add_timer(cursor->server->loop, near_settled, audience);
	}
	near->still = near->held ? qoo_now_msec() + STILL_MS : 0;
	near->still += near->held && near->still == 0;
	if (near->timer) {
		wl_event_source_timer_update(near->timer, near->held ? STILL_MS + 1 : 1);
	}
}

/* They type in it, that far down. */
void qoo_own_typed(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel, double y) {
	struct qoo_audience *audience = own_of(cursor);
	struct near *near = audience ? &audience->near : NULL;
	if (!near || near->id != toplevel->id || near->zoom <= 0) {
		return;
	}
	double part = 2 * half_h(audience) / near->zoom, in = (y - near->top) / part;
	near->at = y;
	if (near->height) {
		/* On an upright phone, follow a new line just as far as necessary.
		 * Only an actual press at an edge asks to see more that way. */
		if (near->top == line_in_sight(near->top, y, part)) return;
	} else {
		if (in > 0.05 && in < 0.95) return;
		near->pressed = true;
	}
	if (!near->timer) {
		near->timer = wl_event_loop_add_timer(cursor->server->loop, near_settled, audience);
	}
	if (near->timer && !near->still) {
		wl_event_source_timer_update(near->timer, 1); // (when all is done)
	}
}

/* They have asked for the window that they are in already. */
void qoo_own_meant(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	if (audience && audience->near.id && audience->near.then == NONE) {
		qoo_own_focused(cursor);
	}
}

/* They are in another window now. */
void qoo_own_focused(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	if (audience && audience->near.id) {
		audience->near.then = cursor->focus ? cursor->focus->id : 0;
	}
	if (audience && audience->near.id && !audience->near.still) {
		if (!audience->near.timer) {
			audience->near.timer = wl_event_loop_add_timer(cursor->server->loop,
				near_settled, audience);
		}
		if (audience->near.timer) {
			wl_event_source_timer_update(audience->near.timer, 1); // (when all is done)
		}
	}
}

/* By so many points of the picture. */
void qoo_own_pan(struct qoo_cursor *cursor, double dx, double dy) {
	struct qoo_audience *audience = roomy(cursor);
	if (audience && (dx != 0 || dy != 0)) {
		double x = audience->x + audience->rest_x + dx / audience->zoom;
		double y = audience->y + audience->rest_y + dy / audience->zoom;
		look(audience, x, y, audience->zoom);
		x -= audience->x;
		y -= audience->y;
		audience->rest_x = fabs(x) < 1 ? x : 0; // (more: it goes no further)
		audience->rest_y = fabs(y) < 1 ? y : 0;
	}
}

static double least_zoom(struct qoo_audience *audience) {
	double x, y;
	return fmin(0.25, whole(audience, &x, &y));
}

bool qoo_own_can_step(struct qoo_cursor *cursor, int by) {
	struct qoo_audience *audience = roomy(cursor);
	return audience && (by > 0 ? audience->zoom < ZOOM_MOST :
		audience->zoom > least_zoom(audience));
}

/* As big as things are, with the window they are in before them. */
static void full(struct qoo_audience *audience, struct qoo_cursor *cursor) {
	double x = audience->x, y = audience->y;
	if (cursor->focus && qoo_audience_sees(audience, cursor->focus) &&
			qoo_toplevel_on_plane(cursor->focus)) {
		struct wlr_box frame;
		qoo_audience_frame(audience, cursor->focus, &frame);
		x = frame.x + frame.width / 2.0;
		y = frame.y + frame.height / 2.0;
	}
	look(audience, x, y, 1);
}

/* They have said which. (Either way a window is not fitted to their screen any more, also
 * if that was at 100%.) */
void qoo_own_reset(struct qoo_cursor *cursor, bool all) {
	struct qoo_audience *audience = roomy(cursor);
	if (audience) {
		audience->home_near = 0;
		if (all) {
			fit(audience);
		} else {
			full(audience, cursor);
		}
		moved(cursor);
	}
}

static void zoom_at(struct qoo_audience *audience, double zoom, double px, double py) {
	zoom = within(zoom, least_zoom(audience), ZOOM_MOST);
	zoom = fabs(zoom - 1) < 0.03 ? 1 : zoom;
	if (zoom != audience->zoom) {
		audience->home_near = 0;
		look(audience,
			audience->x + (px - audience->mx) * (1 / audience->zoom - 1 / zoom),
			audience->y + (py - audience->my) * (1 / audience->zoom - 1 / zoom), zoom);
	}
}

double qoo_own_zoom(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	return audience ? audience->zoom : 1;
}

/* How many points of the picture are one of what is drawn on it. */
double qoo_own_dense(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = own_of(cursor);
	return audience ? audience->dense : 1;
}

/* See qoo_plane_step, _toggle, _nudge, _reveal, _scroll and _pinch, which these
 * are for them. */
struct qoo_cursor *qoo_own_gesture(struct qoo_cursor *cursor,
		struct qoo_gesture *place, bool begin) {
	struct qoo_cursor *in = cursor->own ? cursor : qoo_visit_under(cursor);
	if (!in || cursor->server->locked || cursor->buttons_down ||
			in->mode != QOO_MODE_PASSTHROUGH || !qoo_cursor_live(in)) {
		return NULL;
	}
	if (in != cursor) {
		if (begin && qoo_visit_drive(cursor)) {
			qoo_visit_point(cursor, in, qoo_now_msec());
		}
		if (qoo_visit_driver(in) != cursor) return NULL;
	}
	struct qoo_output *at = NULL;
	int d = qoo_cursor_desktop(in, &at);
	if (!at || at->going) return NULL;
	if (begin) {
		*place = (struct qoo_gesture){in->id, at->serial, d};
	}
	return place->cursor == in->id && place->output == at->serial &&
		place->desktop == d ? in : NULL;
}

void qoo_own_pinch(struct qoo_cursor *cursor, double zoom, double dx, double dy) {
	struct qoo_audience *audience = roomy(cursor);
	if (!audience) return;
	zoom_at(audience, fabs(zoom - 1) < 0.05 ? 1 : zoom, cursor->guest_x, cursor->guest_y);
	qoo_own_pan(cursor, -dx, -dy);
	moved(cursor);
}

void qoo_own_step(struct qoo_cursor *cursor, int by, bool here) {
	struct qoo_audience *audience = roomy(cursor);
	if (!audience) {
		return;
	}
	double now = audience->zoom, zoom = by > 0 ? now * 1.25 : now / 1.25;
	if ((now < 0.99 && zoom > 1) || (now > 1.01 && zoom < 1)) {
		zoom = 1;
	}
	zoom_at(audience, zoom, here ? cursor->guest_x : audience->mx,
		here ? cursor->guest_y : audience->my);
	moved(cursor);
}

void qoo_own_toggle(struct qoo_cursor *cursor, bool here) {
	struct qoo_audience *audience = roomy(cursor);
	if (!audience) {
		return;
	}
	audience->home_near = 0;
	if (audience->zoom == 1) {
		fit(audience);
	} else if (here) {
		zoom_at(audience, 1, cursor->guest_x, cursor->guest_y);
	} else {
		full(audience, cursor);
	}
	moved(cursor);
}

bool qoo_own_nudge(struct qoo_cursor *cursor, int dx, int dy) {
	struct qoo_audience *audience = roomy(cursor);
	if (audience) {
		qoo_own_pan(cursor, dx * half_w(audience), dy * half_h(audience));
		moved(cursor);
	}
	return audience != NULL;
}

/* How far to go, one way across, for [at, at + size] to be in [low, high]. */
static double into(double at, double size, double low, double high, double room) {
	room = size + 2 * room <= high - low ? room : 0;
	if (at < low - 4 || at + size > high + 4) {
		double by = at + size > high - room ? at + size - (high - room) : 0;
		return at - by < low + room ? at - low - room : by;
	}
	return 0;
}

void qoo_own_reveal(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = roomy(cursor);
	if (!audience || !qoo_audience_sees(audience, toplevel) ||
			!qoo_toplevel_on_plane(toplevel)) {
		return;
	}
	struct wlr_box frame;
	uint32_t near = stand_back(audience); // (that is where they will see it later)
	qoo_audience_frame(audience, toplevel, &frame);
	double w = half_w(audience) / audience->zoom, h = half_h(audience) / audience->zoom;
	double room = 24 / audience->zoom;
	double dx = into(frame.x, frame.width, audience->x - w, audience->x + w, room);
	double dy = into(frame.y, frame.height, audience->y - h, audience->y + h, room);
	if (dx != 0 || dy != 0) {
		look(audience, audience->x + dx, audience->y + dy, audience->zoom);
	}
	stand_near(audience, near);
	if (near || dx != 0 || dy != 0) {
		moved(cursor);
	}
}

bool qoo_own_scroll(struct qoo_cursor *cursor, enum wl_pointer_axis orientation,
		double delta, bool wheel, uint32_t mods, bool empty) {
	struct qoo_audience *audience = roomy(cursor);
	if (!audience || cursor->mode == QOO_MODE_MOVE || cursor->mode == QOO_MODE_RESIZE) {
		return false;
	}
	if (mods & (cursor->server->mod | WLR_MODIFIER_CTRL)) {
		if (orientation == WL_POINTER_AXIS_VERTICAL_SCROLL) {
			double was = audience->zoom, zoom = was * exp(-delta * 0.012);
			zoom = (was < 1 && zoom > 1) || (was > 1 && zoom < 1) ? 1 : zoom;
			zoom_at(audience, zoom, cursor->guest_x, cursor->guest_y);
			moved(cursor);
		}
		return true;
	}
	uint32_t now = qoo_now_msec();
	bool going = cursor->pan_scrolled && now - cursor->pan_scrolled < QOO_SCROLL_MS;
	if (!empty && !going) {
		return false;
	}
	cursor->pan_scrolled = now ? now : 1;
	double by = delta * (wheel ? 5 : 1.5);
	bool across = (orientation == WL_POINTER_AXIS_HORIZONTAL_SCROLL) !=
		((mods & WLR_MODIFIER_SHIFT) != 0);
	qoo_own_pan(cursor, across ? by : 0, across ? 0 : by);
	moved(cursor);
	return true;
}

/* A window that is held against the edge takes the view along. True: it is. */
bool qoo_own_edge(struct qoo_cursor *cursor, bool go) {
	struct qoo_audience *audience = roomy(cursor);
	if (!audience) {
		return false;
	}
	double x = cursor->guest_x, y = cursor->guest_y;
	int dx = x < EDGE ? -1 : x >= audience->width - EDGE ? 1 : 0;
	int dy = y < bar_height(audience) + EDGE ? -1 :
		y >= audience->height - EDGE ? 1 : 0;
	if (go && (dx || dy)) {
		qoo_own_pan(cursor, dx * EDGE_PACE, dy * EDGE_PACE);
		moved(cursor); // (what is in their hand comes along)
	}
	return dx || dy;
}

/* Where they point, for what is opened there: as they look at it without the window
 * that is brought up to them. */
void qoo_own_spot(struct qoo_cursor *cursor, double *x, double *y) {
	struct qoo_audience *audience = own_of(cursor);
	if (audience && audience->output) {
		uint32_t near = stand_back(audience);
		qoo_audience_spot(cursor->server, cursor->guest, cursor->guest_x, cursor->guest_y,
			x, y);
		stand_near(audience, near);
	}
}

/* What they see of the desktop they are on, as its windows have it. `now`: with the
 * window that is brought up to them, for what they do with it. */
void qoo_own_area(struct qoo_cursor *cursor, bool now, struct wlr_box *area) {
	struct qoo_audience *audience = own_of(cursor);
	*area = (struct wlr_box){0};
	if (!audience || !audience->output) {
		return;
	}
	if (!infinite(audience)) {
		*area = audience->output->usable;
		return;
	}
	double l, t, r, b;
	uint32_t near = now ? 0 : stand_back(audience); // (one is no room for another)
	qoo_audience_spot(cursor->server, cursor->guest, 0, bar_height(audience),
		&l, &t);
	qoo_audience_spot(cursor->server, cursor->guest, audience->width, audience->height,
		&r, &b);
	stand_near(audience, near);
	*area = (struct wlr_box){(int)ceil(l), (int)ceil(t), (int)(r - l), (int)(b - t)};
}

/* For the control socket: the place in the middle, and how big things are. */
void qoo_own_write(struct qoo_cursor *cursor, FILE *out) {
	struct qoo_audience *audience = own_of(cursor);
	fprintf(out, "{\"x\":%.0f,\"y\":%.0f,\"zoom\":%.4g}", audience ? audience->x : 0,
		audience ? audience->y : 0, audience ? audience->zoom : 1);
}

/* See qoo_plane_command. */
const char *qoo_own_command(struct qoo_cursor *cursor, const char *what, char *rest) {
	struct qoo_audience *audience = roomy(cursor);
	double a, b;
	if (!audience) {
		return "that desktop is not to be seen now";
	} else if (!strcmp(what, "pan")) {
		if (!qoo_number(qoo_next_word(&rest), &a) || !qoo_number(qoo_next_word(&rest), &b)) {
			return "usage: view CURSOR pan DX DY";
		}
		look(audience, audience->x + a, audience->y + b, audience->zoom);
	} else if (!strcmp(what, "zoom")) {
		char *how = qoo_next_word(&rest);
		double zoom;
		if (!strcmp(how, "in") || !strcmp(how, "out")) {
			qoo_own_step(cursor, how[0] == 'i' ? 1 : -1, false);
		} else if (!qoo_number(how, &zoom) || zoom <= 0) {
			return "usage: view CURSOR zoom in|out|N [X Y]  (N: 1 is 100%)";
		} else {
			char *x = qoo_next_word(&rest), *y = qoo_next_word(&rest);
			a = audience->mx;
			b = audience->my;
			if (x[0] && (!qoo_number(x, &a) || !qoo_number(y, &b))) {
				return "usage: view CURSOR zoom in|out|N [X Y]  (N: 1 is 100%)";
			}
			zoom_at(audience, zoom, a, b);
		}
	} else if (!strcmp(what, "fit")) {
		audience->home_near = 0;
		fit(audience);
	} else if (!strcmp(what, "reset")) {
		audience->home_near = 0;
		look(audience, audience->x, audience->y, 1);
	} else if (!strcmp(what, "to")) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(cursor->server,
			(uint32_t)atoi(qoo_next_word(&rest)));
		if (!toplevel || !qoo_may(cursor, toplevel, QOO_BOX)) {
			return "no such window";
		}
		qoo_own_reveal(cursor, toplevel);
	} else {
		return "usage: view CURSOR [pan DX DY | zoom in|out|N [X Y] | fit | reset | "
			"to WINDOW]";
	}
	moved(cursor);
	return NULL;
}

/* ---- pointing -------------------------------------------------------------- */

void qoo_own_hit(struct qoo_cursor *cursor, struct qoo_hit *hit) {
	struct qoo_server *server = cursor->server;
	struct qoo_audience *audience = own_of(cursor);
	*hit = (struct qoo_hit){0};
	if (!audience || !qoo_guest_heard(cursor)) {
		hit->part = QOO_HIT_BARRED;
		return;
	}
	double px = cursor->guest_x, py = cursor->guest_y, x, y, sx, sy;
	struct qoo_launcher *launcher = cursor->launcher;
	if (launcher && px >= launcher->x && px < launcher->x + launcher->width &&
			py >= launcher->y && py < launcher->y + launcher->height) {
		hit->part = QOO_HIT_LAUNCHER;
		hit->launcher_owner = cursor;
		return;
	}
	if (audience->dirty) {
		qoo_audience_refresh(audience);
	}
	if (qoo_exit_note_at(cursor, px, py)) {
		hit->part = QOO_HIT_EXIT;
		return;
	}
	if (py < bar_height(audience)) {
		hit->part = QOO_HIT_PANEL;
		return;
	}
	hit->toast_id = qoo_banner_at(audience, px, py);
	if (hit->toast_id) {
		hit->part = QOO_HIT_TOAST;
		return;
	}
	for (int i = audience->nitem - 1; i >= 0; i--) {
		struct item *item = &audience->item[i];
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, item->id);
		if (!toplevel) {
			continue;
		}
		bool touch = item->sight == QOO_SEE && qoo_may_touch(cursor, toplevel);
		struct wlr_box tab;
		qoo_audience_spot_for(server, audience->id, toplevel, px, py, &x, &y);
		bool on_tab = item->mirror && qoo_frame_tab(toplevel, &tab) &&
			wlr_box_contains_point(&tab, x, y);
		if (item->mirror && !(on_tab && toplevel->marks_way == QOO_MARKS_HANG)) {
			qoo_audience_among(server, audience->id, toplevel, px, py, &x, &y);
			struct wlr_scene_node *node =
				wlr_scene_node_at(&toplevel->surface_tree->node, x, y, &sx, &sy);
			struct wlr_scene_surface *surface = node &&
				node->type == WLR_SCENE_NODE_BUFFER ? wlr_scene_surface_try_from_buffer(
				wlr_scene_buffer_from_node(node)) : NULL;
			if (surface) {
				hit->part = QOO_HIT_BARRED;
				hit->barred = toplevel;
				if (touch) {
					hit->barred = NULL;
					hit->part = QOO_HIT_SURFACE;
					hit->toplevel = toplevel;
					hit->surface = surface->surface;
					hit->node = node;
					hit->sx = sx;
					hit->sy = sy;
					qoo_hit_settle(cursor, hit);
				}
				return;
			}
		}
		struct wlr_box spot = qoo_audience_spot_of(audience, item);
		if (on_tab || wlr_box_contains_point(&spot, px, py)) {
			hit->part = QOO_HIT_BARRED;
			hit->barred = toplevel;
			if (touch) {
				hit->barred = NULL;
				qoo_audience_spot_for(server, audience->id, toplevel, px, py, &x, &y);
				qoo_frame_hit(toplevel, x, y, hit);
			}
			return;
		}
	}
}

/* As qoo_hit_beside, in the picture they have. */
bool qoo_own_beside(struct qoo_cursor *cursor, struct qoo_hit *hit) {
	struct qoo_audience *audience = own_of(cursor);
	if (!audience || (hit->part != QOO_HIT_NONE && !hit->toplevel && !hit->barred)) {
		return false;
	}
	double px = cursor->guest_x, py = cursor->guest_y, x, y;
	for (int i = audience->nitem - 1; i >= 0; i--) {
		struct item *item = &audience->item[i];
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(cursor->server, item->id);
		if (toplevel && (toplevel == hit->toplevel || toplevel == hit->barred)) {
			return false;
		} else if (!toplevel || item->sight != QOO_SEE || toplevel->widget ||
				toplevel->fullscreen || toplevel->tile != QOO_TILE_NONE) {
			continue;
		}
		struct wlr_box spot = qoo_audience_spot_of(audience, item);
		if (px >= spot.x - QOO_BESIDE && px < spot.x + spot.width + QOO_BESIDE &&
				py >= spot.y - QOO_BESIDE && py < spot.y + spot.height + QOO_BESIDE) {
			*hit = (struct qoo_hit){0};
			qoo_audience_spot_for(cursor->server, audience->id, toplevel, px, py, &x, &y);
			qoo_frame_hit(toplevel, x, y, hit);
			return true;
		}
	}
	return false;
}

/* Where the window they carry would go, if they let go of it now. */
void qoo_own_snap(struct qoo_cursor *cursor, const struct wlr_box *area) {
	struct qoo_audience *audience = own_of(cursor);
	if (!audience || !audience->snap) {
		return;
	}
	if (!area || !audience->output) {
		qoo_ring_hide(audience->snap);
		return;
	}
	const struct wlr_box *box = &audience->output->box;
	const struct wlr_box at = {
		(int)round(audience->mx + (area->x - box->x - audience->x) * audience->zoom) + QOO_SNAP_IN,
		(int)round(audience->my + (area->y - box->y - audience->y) * audience->zoom) + QOO_SNAP_IN,
		(int)round(area->width * audience->zoom) - 2 * QOO_SNAP_IN,
		(int)round(area->height * audience->zoom) - 2 * QOO_SNAP_IN};
	double was = qoo_draw_scale();
	qoo_draw_set_scale(fmax(was, audience->dense));
	qoo_ring_place(audience->snap, &at, QOO_CARD, 2, cursor->color, 0.2f, 1, NULL);
	qoo_draw_set_scale(was);
}

/* ---- what is drawn --------------------------------------------------------- */

static void show(struct qoo_audience *audience, struct wlr_scene_buffer *node,
		struct shown *was, struct wlr_buffer *image, double x, double y) {
	struct wlr_buffer *fine = qoo_buffer_fine(image, audience->dense);
	uint32_t number = qoo_buffer_number(image);
	if (number != was->number || fine != was->fine) {
		qoo_scene_set_buffer(node, fine ? fine : image);
		wlr_buffer_unlock(was->fine);
		*was = (struct shown){number, fine};
	} else {
		wlr_buffer_unlock(fine);
	}
	wlr_scene_node_set_enabled(&node->node, image != NULL);
	wlr_scene_node_set_position(&node->node, (int)round(x), (int)round(y));
}

static void other_drop(struct other *other) {
	qoo_mirror_destroy(other->carried);
	wlr_scene_node_destroy(&other->image->node);
	wlr_scene_node_destroy(&other->tag->node);
	wlr_buffer_unlock(other->drawn.fine);
	wlr_buffer_unlock(other->named.fine);
}

/* Is there no desktop that is open to them? Then they wait until there is. */
bool qoo_own_waits(struct qoo_audience *audience) {
	return !audience->output || (audience->own && audience->cursor && audience->desktop >= 0 &&
		!qoo_desktop_open_to(audience->output, audience->desktop, audience->cursor));
}

/* The others who are on this desktop, where they point; and their own pointer,
 * in front of it all. */
void qoo_own_people(struct qoo_audience *audience) {
	struct qoo_server *server = audience->server;
	struct qoo_cursor *own = audience->cursor, *cursor;
	int n = 0;
	audience->moved = false;
	if (!own || !audience->people) {
		return;
	}
	if (audience->nbanners && audience->banners_hidden != (own->launcher != NULL)) {
		qoo_banners_layout(audience);
	}
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_output *at = NULL;
		if (cursor == own || !cursor->shown || qoo_own_waits(audience) ||
				qoo_cursor_desktop(cursor, &at) != audience->desktop ||
				at != audience->output) {
			continue;
		}
		if (n == audience->nother) {
			audience->other = realloc(audience->other,
				(size_t)(n + 1) * sizeof(*audience->other));
			audience->other[n] = (struct other){
				.image = wlr_scene_buffer_create(audience->people, NULL),
				.tag = wlr_scene_buffer_create(audience->people, NULL)};
			audience->nother++;
		}
		struct other *other = &audience->other[n++];
		other->id = cursor->id;
		int shape = qoo_cursor_drawn(cursor);
		double x, y, gone_x, gone_y;
		qoo_cursor_glass(cursor, &x, &y);
		qoo_plane_point(cursor, x, y, &x, &y);
		qoo_plane_gone(at, audience->desktop, &gone_x, &gone_y);
		x += (int)gone_x - at->box.x;
		y += (int)gone_y - at->box.y;
		x = audience->mx + (x - audience->x) * audience->zoom;
		y = audience->my + (y - audience->y) * audience->zoom;
		qoo_audience_icon(audience, cursor, &other->carried, x, y);
		show(audience, other->image, &other->drawn, cursor->images[shape],
			x - cursor->hot[shape][0], y - cursor->hot[shape][1]);
		show(audience, other->tag, &other->named,
			qoo_widget_names(cursor) ? NULL : cursor->label, x + 14, y + 26);
		qoo_launcher_fade(own->launcher, other->tag);
	}
	while (audience->nother > n) {
		other_drop(&audience->other[--audience->nother]);
	}
	int shape = qoo_cursor_drawn(own);
	qoo_audience_icon(audience, own, &audience->carried, own->guest_x, own->guest_y);
	if (audience->visiting) {
		return; // (on a monitor it is the pointer of whoever is there that is seen)
	}
	show(audience, audience->pointer, &audience->pointer_shown,
		own->quiet ? NULL : own->images[shape],
		own->guest_x - own->hot[shape][0], own->guest_y - own->hot[shape][1]);
}

/* Somebody has moved: those on the same desktop see it, and those on the one that
 * they were on. (For everybody else nothing is to be drawn.) */
void qoo_own_moved(struct qoo_cursor *cursor) {
	struct qoo_output *at = NULL;
	int desktop = cursor->shown ? qoo_cursor_desktop(cursor, &at) : -1;
	struct qoo_audience *audience;
	wl_list_for_each(audience, &cursor->server->audiences, link) {
		if (!audience->own || audience->moved) {
			continue;
		}
		/* A visit uses the monitor's pointers. With nobody else's tag
		 * to fade and no drag icon to move or clear, nothing in the
		 * picture of the home changes when its pointer moves. */
		if (audience->visiting && audience->cursor == cursor && !audience->nother &&
				!audience->carried && !(cursor->pointer_cseat && cursor->pointer_cseat->drag_icon)) {
			continue;
		}
		bool there = audience->cursor == cursor ||
			(at && at == audience->output && desktop == audience->desktop);
		for (int i = 0; i < audience->nother && !there; i++) {
			there = audience->other[i].id == cursor->id;
		}
		if (there) {
			audience->moved = true;
			wlr_output_schedule_frame(audience->wlr_output);
		}
	}
}

/* What there is round the desktop, when it is not all of the picture. */
static void sides(struct qoo_audience *audience, bool on) {
	struct qoo_output *output = audience->output;
	on = on && output && !infinite(audience);
	int l = 0, t = 0, r = audience->width, b = audience->height;
	int bar = bar_height(audience);
	if (on) {
		struct wlr_box box = !output->home && qoo_desktop_full(output, audience->desktop) ? output->box :
			output->usable;
		double x = audience->mx + (box.x - output->box.x - audience->x) * audience->zoom;
		double y = audience->my + (box.y - output->box.y - audience->y) * audience->zoom;
		l = (int)within(round(x), 0, r);
		t = (int)within(round(y), 0, b);
		r = (int)within(round(x + box.width * audience->zoom), l, r);
		b = (int)within(round(y + box.height * audience->zoom), t, b);
	}
	const struct wlr_box part[4] = {{0, bar, audience->width, t - bar},
		{0, b, audience->width, audience->height - b}, {0, t, l, b - t},
		{r, t, audience->width - r, b - t}};
	for (int i = 0; i < 4; i++) {
		bool seen = on && part[i].width > 1 && part[i].height > 1;
		wlr_scene_node_set_enabled(&audience->side[i]->node, seen);
		if (seen) {
			wlr_scene_node_set_position(&audience->side[i]->node, part[i].x, part[i].y);
			wlr_scene_rect_set_size(audience->side[i], part[i].width, part[i].height);
		}
	}
}

/* A loan can see a home without an invitation to another person. */
static bool shared(struct qoo_output *out) {
	if (qoo_home_shared(out)) return true;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &out->server->cursors, link) {
		if (cursor->fence == out) return true;
	}
	return false;
}

/* A first-use hint lives in the picture, so a viewer need not draw another. */
bool qoo_own_home_hint(struct qoo_audience *audience) {
	struct qoo_output *out = audience->output;
	return audience->own && out && out->home_new && audience->who &&
		audience->who == qoo_home_owner(out);
}

/* Why there is nothing to see. A new home's hint lives only in the
 * owner's picture, below their menus and out of the pointer's way. */
static void notice(struct qoo_audience *audience) {
	enum { QUIET, LOCKED, WAITING, NEW_HOME, SHARED_HOME, TYPED, REJECTED };
	static const char *const says[] = {"",
		"Locked. An admin can unlock it. If you know the password of the computer that "
		"this runs on (not of yours), type it and press Enter.",
		"No desktop is open to you now. Ask an admin to open one: it will be here then, "
		"by itself.",
		"Only you and admins see what is here. Open something with Apps.",
		"This desktop is shared. Start with Apps.",
		"Typing the password. Press Enter when you are done.",
		"That is not the password of the computer that this runs on. Try again."};
	const float white[4] = {0.92f, 0.93f, 0.95f, 1};
	struct qoo_output *out = audience->output;
	int now = audience->server->locked ? LOCKED : qoo_own_waits(audience) ? WAITING : QUIET;
	if (now == LOCKED) {
		enum qoo_lock_hint feedback = qoo_lock_hint(audience);
		if (feedback == QOO_LOCK_TYPED) now = TYPED;
		if (feedback == QOO_LOCK_REJECTED) now = REJECTED;
	}
	bool hint = now == QUIET && qoo_own_home_hint(audience);
	if (hint) now = shared(out) ? SHARED_HOME : NEW_HOME;
	if (now && now != audience->noticed) {
		const char *font = hint ? "Sans 11" : "Sans 13";
		int pad = hint ? 8 : 0;
		int w, h, room = audience->width - 48 - 2 * pad;
		qoo_text_size(font, says[now], 0, &w, &h);
		w = w < room ? w : room;
		h = qoo_text_block(NULL, font, says[now], 0, 0, w, 6, NULL);
		struct wlr_buffer *text = NULL;
		cairo_t *cr = w > 0 ?
			qoo_canvas_begin_at(audience->dense, w + 2 * pad, h + 2 * pad, &text) : NULL;
		if (cr) {
			if (hint) {
				qoo_rounded_rect(cr, 0, 0, w + 2 * pad, h + 2 * pad, 7);
				cairo_set_source_rgba(cr, 0.08, 0.09, 0.12, 0.64);
				cairo_fill(cr);
			}
			qoo_text_block(cr, font, says[now], pad, pad, w, 6, white);
			qoo_canvas_end(cr);
			qoo_scene_set_buffer(audience->notice, text);
			wlr_buffer_drop(text);
		} else {
			now = QUIET;
		}
	}
	if (!now && audience->noticed) qoo_scene_set_buffer(audience->notice, NULL);
	audience->noticed = now;
	/* (Not the size of what is in it: once it is with the graphics card, that has gone.) */
	int w = audience->notice->dst_width, h = audience->notice->dst_height;
	int y = (audience->height - h) / 2;
	/* New arrivals' pointers and name tags start just below the middle. */
	if (hint && y >= bar_height(audience) + 50) y -= 50;
	wlr_scene_node_set_position(&audience->notice->node, (audience->width - w) / 2, y);
	wlr_scene_node_set_enabled(&audience->notice->node, now != 0);
}

/* The windows are in their places: the rest. */
void qoo_own_drawn(struct qoo_audience *audience, bool dark) {
	if (!audience->over) {
		return;
	}
	wlr_scene_node_set_enabled(&audience->over->node, !dark);
	notice(audience);
	if (audience->nbanners) qoo_banners_layout(audience);
	if (audience->server->exiting && audience->cursor) qoo_exit_note_follow(audience->cursor);
	sides(audience, !dark);
	qoo_own_people(audience);
}

/* Called on the way in, before the shadow is made, and after a resize.
 * One audience can have several devices, but has only one logical size. */
void qoo_own_match_home(struct qoo_cursor *cursor, struct qoo_output *out) {
	struct qoo_audience *a = own_of(cursor);
	if (!a || a->who != qoo_home_owner(out) || !qoo_home_size_valid(a->width, a->height)) return;
	bool resized = a->width != out->box.width || a->height != out->box.height;
	if ((resized && !qoo_view_home_room(out, a->width, a->height)) ||
			!qoo_home_resize(out, a->width, a->height, bar_height(a))) return;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &out->server->toplevels, link) {
		if (w->output == out && !qoo_toplevel_on_plane(w)) qoo_toplevel_refit(w);
	}
	for (int i = 0; i < out->ndesktops; i++) qoo_own_forget(out, i);
	if (resized) qoo_homes_save_later(out->server);
}

static int match_home(void *data) {
	struct qoo_audience *a = data;
	struct qoo_output *out;
	qoo_cursor_desktop(a->cursor, &out);
	if (out && out->home) {
		qoo_own_match_home(a->cursor, out);
		qoo_views_sync(a->server);
	}
	return 0;
}

/* ---- coming and going ------------------------------------------------------ */

bool qoo_own_begin(struct qoo_audience *audience) {
	struct qoo_server *server = audience->server;
	struct wlr_scene_tree *root = &audience->scene->tree;
	const float shade[4] = {0, 0, 0, 0.45f};
	int bar = bar_height(audience);
	audience->mx = audience->width / 2.0;
	audience->my = bar + (audience->height - bar) / 2.0;
	audience->notice = wlr_scene_buffer_create(root, NULL);
	audience->over = wlr_scene_tree_create(root);
	for (int i = 0; i < 4; i++) {
		audience->side[i] = wlr_scene_rect_create(audience->over, 0, 0, shade);
	}

	struct qoo_grant *grant = qoo_grant_create(server, NULL, audience->who,
		audience->name, false);
	struct qoo_cursor *cursor = grant ? qoo_cursor_by_id(server, grant->cursor) : NULL;
	if (!cursor) {
		return false;
	}
	audience->snap = qoo_ring_create(audience->over);
	wlr_scene_node_reparent(&audience->icons->node, audience->over);
	audience->people = wlr_scene_tree_create(audience->over);
	audience->cursor = cursor;
	grant->guest = cursor->guest = audience->id;
	cursor->own = true;
	cursor->visits = audience->visit;
	cursor->guest_x = audience->mx;
	cursor->guest_y = audience->my;
	qoo_panel_own(cursor, audience->over, audience->width);
	cursor->glass = wlr_scene_tree_create(audience->over);
	wlr_scene_node_raise_to_top(&audience->pointer->node);

	struct qoo_output *output = audience->output;
	int desktop = audience->desktop;
	audience->output = NULL; // (and they are brought there)
	wlr_cursor_warp_closest(cursor->wlr_cursor, NULL,
		output->box.x + output->box.width / 2.0, output->box.y + output->box.height / 2.0);
	qoo_cursor_put(cursor, output, desktop);
	qoo_views_sync(server);
	if (output->home && !qoo_cursor_view(cursor)) return false;
	qoo_own_place(cursor);
	qoo_cursor_unpark(cursor);
	return true;
}

/* (While it is still known whose picture it is.) */
void qoo_own_end(struct qoo_audience *audience) {
	if (audience->home_size) wl_event_source_remove(audience->home_size);
	struct qoo_server *server = audience->server;
	struct qoo_cursor *cursor = audience->cursor;
	if (cursor) {
		qoo_pick_end(cursor);
		struct qoo_output *at = NULL;
		int desktop = qoo_cursor_desktop(cursor, &at);
		cursor->visits = NULL;
		if (at && audience->who && !audience->visiting) {
			snprintf(audience->who->was_on, sizeof(audience->who->was_on), "%s",
				at->wlr_output->name);
			audience->who->was_at = desktop;
		}
		qoo_launcher_close(cursor);
		qoo_cursor_end_interactive(cursor);
		qoo_guest_let_go(cursor);
		qoo_panel_own_end(cursor);
		qoo_exit_note_drop(cursor);
		cursor->glass = NULL;
		audience->cursor = NULL;
		struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
		if (grant) {
			grant->guest = 0;
			qoo_grant_revoke(server, grant);
		}
	}
	if (audience->near.timer) {
		wl_event_source_remove(audience->near.timer);
	}
	audience->near = (struct near){0};
	audience->nprevious = 0;
	while (audience->nother > 0) {
		other_drop(&audience->other[--audience->nother]);
	}
	wlr_buffer_unlock(audience->pointer_shown.fine);
	audience->pointer_shown = (struct shown){0};
	free(audience->other);
	audience->other = NULL;
	if (audience->move_timer) wl_event_source_remove(audience->move_timer);
	audience->move_timer = NULL;
	audience->nbanners = 0;
	audience->people = NULL;
	audience->over = NULL; // (all of it goes with the picture)
	qoo_ring_destroy(audience->snap, true);
	audience->snap = NULL;
}

/* How much of that window is in their picture: 2 for all, 1 for enough of it to
 * be seen. */
static int in_view(struct qoo_audience *audience, struct qoo_toplevel *toplevel,
		struct wlr_box *frame) {
	if (!audience->output || !qoo_audience_sees(audience, toplevel)) {
		return 0;
	}
	qoo_audience_frame(audience, toplevel, frame);
	if (!qoo_toplevel_on_plane(toplevel)) {
		return 2; // (on the glass, or on a desktop that is there as a whole)
	}
	double w = half_w(audience) / audience->zoom, h = half_h(audience) / audience->zoom;
	double l = frame->x - (audience->x - w), r = audience->x + w - frame->x;
	double t = frame->y - (audience->y - h), b = audience->y + h - frame->y;
	if (l > -1 && t > -1 && r > frame->width - 1 && b > frame->height - 1) {
		return 2;
	}
	double least = SEEN / audience->zoom;
	return l + frame->width >= least && t + frame->height >= least && r >= least &&
		b >= least;
}

/* Can they see that window, from where they look? */
bool qoo_own_in_view(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = own_of(cursor);
	struct wlr_box frame;
	if (!audience) {
		return false;
	}
	/* This can be a search for the next focus while the fitted window
	 * is going away. Do not settle on a view until the search is over. */
	double x = audience->x, y = audience->y, zoom = audience->zoom;
	uint32_t near = stand_back(audience);
	bool seen = in_view(audience, toplevel, &frame) > 0;
	audience->near.id = near;
	audience->x = x;
	audience->y = y;
	audience->zoom = zoom;
	return seen;
}

/* Their screen has another shape, and it is an infinite desktop that is on it:
 * what was fitted is fitted again, and otherwise the window in front that they
 * saw is what they still see. `all`: what was in their picture as a whole. */
static void turned(struct qoo_audience *audience, const double all[4],
		struct qoo_toplevel *seen) {
	struct own_view *view = view_of(audience, false);
	if (view && view->fitted && all[2] > all[0]) {
		look(audience, (all[0] + all[2]) / 2, (all[1] + all[3]) / 2,
			fitting(audience, all[2] - all[0], all[3] - all[1]));
		view_of(audience, true)->fitted = true;
		return;
	}
	struct wlr_box frame;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &audience->server->toplevels, link) {
		if (qoo_toplevel_on_plane(toplevel) && in_view(audience, toplevel, &frame)) {
			return; // (there is something to go by)
		}
	}
	if (seen) {
		qoo_own_reveal(audience->cursor, seen);
	}
}

/* Their window has another size (or is on a denser screen now). */
void qoo_own_resize(struct qoo_audience *audience, int width, int height, int dense, bool coarse) {
	struct qoo_cursor *cursor = audience->cursor;
	if (cursor) {
		qoo_pick_end(cursor);
	}
	double all[4] = {0};
	struct wlr_box frame;
	struct qoo_toplevel *toplevel, *seen = NULL;
	bool width_changed = width != audience->width;
	struct near *fit = &audience->near;
	if (fit->id && fit->zoom > 0 && !width_changed && !fit->height &&
			room_for_keys(audience->height, height) && audience->height > width &&
			audience->coarse && coarse && !audience->visiting) {
		fit->height = audience->height;
		fit->old_top = fit->top;
		fit->old_zoom = fit->zoom;
	}
	uint32_t near = stand_back(audience);
	wl_list_for_each(toplevel, &audience->server->toplevels, link) {
		int part = qoo_toplevel_on_plane(toplevel) ?
			in_view(audience, toplevel, &frame) : 0;
		seen = part && !seen ? toplevel : seen;
		if (part == 2) {
			bool any = all[2] > all[0];
			all[0] = any ? fmin(all[0], frame.x) : frame.x;
			all[1] = any ? fmin(all[1], frame.y) : frame.y;
			all[2] = any ? fmax(all[2], frame.x + frame.width) : frame.x + frame.width;
			all[3] = any ? fmax(all[3], frame.y + frame.height) : frame.y + frame.height;
		}
	}
	audience->width = width;
	audience->height = height;
	audience->coarse = coarse;
	int bar = bar_height(audience);
	if (cursor && audience->output && audience->output->home &&
			audience->who == qoo_home_owner(audience->output)) {
		if (!audience->home_size) audience->home_size =
			wl_event_loop_add_timer(audience->server->loop, match_home, audience);
		if (audience->home_size) wl_event_source_timer_update(audience->home_size, 180);
	}
	bool sharper = dense != audience->dense;
	audience->dense = dense;
	audience->noticed = 0; // (it is as wide as there is room)
	audience->mx = width / 2.0;
	audience->my = bar + (height - bar) / 2.0;
	if (cursor) {
		cursor->guest_x = fmin(cursor->guest_x, width - 1);
		cursor->guest_y = fmin(cursor->guest_y, height - 1);
		qoo_panel_own(cursor, audience->over, width);
		qoo_launcher_refit(cursor);
		if (sharper) {
			qoo_launcher_redraw(cursor);
		}
	}
	struct qoo_toplevel *ours = near && width_changed && cursor && audience->output ?
		qoo_toplevel_by_id(audience->server, near) : NULL;
	if (ours && ours->hands && !ours->widget) {
		refill(audience, ours);
	}
	qoo_own_aim(audience);
	if (cursor && audience->output && infinite(audience)) {
		/* A keyboard changes only the height. Don't pan a view they
		 * placed themselves, even if the last window goes out of sight. */
		struct own_view *view = view_of(audience, false);
		if (width_changed || (view && view->fitted)) {
			turned(audience, all, seen);
		}
	}
	if (near) {
		/* A turn starts at the top again. For Type, keep the last press,
		 * even when the keyboard arrived during the double tap delay. */
		if (width_changed) {
			fit->top = fit->at = 0;
			fit->height = 0;
		}
		fit->pressed = false;
		fit->zoom = 0; // (it is another picture anyhow)
		stand_near(audience, near);
	}
	changed(audience);
}
