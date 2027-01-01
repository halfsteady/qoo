/* Where in their picture somebody is typing. A phone on its side has room for only a
 * strip of it above its keyboard, and that is the strip to show.
 *
 * No app says where its caret is. But they press where they want to type, and as they
 * type the app draws there: something small, a line high at most. */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <wlr/util/region.h>

#include "audience.h"
#include "qoo.h"
#include "qooers.h"
#include "sheet.h"
#include "shell.h"

#define DRAWS_MS 700 // what an app draws for a key comes within this
#define LINE 56      // the highest line of text, in points of the window
#define NEAR 90      // and as far as the next one may be from the last
#define ASKS_MS 4000 // a page that shows that part only asks more often than this

static struct qoo_typing *typing_of(struct qoo_cursor *cursor) {
	struct qoo_typing *t = &cursor->typing;
	uint32_t window = cursor->focus ? cursor->focus->id : 0;
	if (t->window != window) {
		*t = (struct qoo_typing){.window = window, .asked = t->asked};
	}
	return t;
}

/* Where a part of a window is in it, from the top of its frame. */
struct part {
	struct wlr_surface *surface;
	int y;
	bool found;
};

static void look_for(struct wlr_surface *surface, int sx, int sy, void *data) {
	struct part *part = data;
	if (surface == part->surface) {
		part->y = sy;
		part->found = true;
	}
}

static bool part_of(struct qoo_toplevel *toplevel, struct wlr_surface *surface, double *y) {
	struct wlr_xdg_surface *base = toplevel->xdg_toplevel->base;
	struct part part = {.surface = surface};
	wlr_surface_for_each_surface(base->surface, look_for, &part); // (not its menus)
	*y = part.y - base->geometry.y + qoo_toplevel_border(toplevel) +
		qoo_toplevel_titlebar(toplevel);
	return part.found;
}

/* They press in what an app shows. */
void qoo_typing_pressed(struct qoo_cursor *cursor, const struct qoo_hit *hit) {
	double y;
	if (hit->toplevel && hit->toplevel == cursor->focus && hit->surface &&
			part_of(hit->toplevel, hit->surface, &y)) {
		struct qoo_typing *t = typing_of(cursor);
		t->y = y + hit->sy;
		t->known = true;
		t->seen = false;
		t->far = 0;
	}
}

/* A key of theirs goes to the window they are in. */
void qoo_typing_key(struct qoo_cursor *cursor) {
	struct qoo_typing *t = typing_of(cursor);
	t->at = cursor->server->typing_at = qoo_now_msec();
	t->keys++;
}

/* What an app has drawn since: is that where they type? */
static bool follow(struct qoo_typing *t, double y, pixman_region32_t *where) {
	int n;
	double best = -1, last = -1;
	const pixman_box32_t *box = pixman_region32_rectangles(where, &n);
	for (int i = 0; i < n; i++) { // (from the top)
		double top = y + box[i].y1, high = box[i].y2 - box[i].y1, at = top + high / 2;
		if (high > LINE) {
			/* All from there on down: it has become a line longer. */
			if (!t->known || top < t->y - LINE / 2.0) {
				continue;
			}
			at = fmax(top + LINE / 4.0, t->y);
		}
		/* An editor counts the letters at its foot. Until it is seen where theirs are,
		 * the last of several is that: a press below the text is in its last line. */
		double new = t->seen ? at : last;
		if (new >= 0 && (best < 0 || fabs(new - t->y) < fabs(best - t->y))) {
			best = new;
		}
		last = at;
	}
	best = best < 0 ? last : best;
	if (best < 0) {
		return false;
	} else if (t->seen && fabs(best - t->y) > NEAR) {
		/* Something else, as that count; or they have gone there by a key. Then it is
		 * all there is for the next one too. */
		bool again = t->far > 0 && fabs(best - t->far) <= LINE / 2.0;
		if (!again || t->far_key == t->keys) {
			t->far_key = again ? t->far_key : t->keys;
			t->far = best;
			return false;
		}
	}
	t->y = best;
	t->known = t->seen = true;
	t->far = 0;
	return true;
}

/* Something was drawn, by any app. */
void qoo_typing_drawn(struct qoo_server *server, struct wlr_surface *surface) {
	uint32_t now = qoo_now_msec();
	if (!server->typing_at || now - server->typing_at > DRAWS_MS) {
		return;
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_typing *t = &cursor->typing;
		struct wlr_surface *root = wlr_surface_get_root_surface(surface);
		double y;
		if (!t->at || now - t->at > DRAWS_MS || !cursor->focus || cursor->focus->id != t->window ||
				cursor->focus->xdg_toplevel->base->surface != root ||
				!part_of(cursor->focus, surface, &y)) {
			continue;
		}
		pixman_region32_t where;
		pixman_region32_init(&where);
		wlr_surface_get_effective_damage(surface, &where);
		if (follow(t, y, &where)) {
			qoo_own_typed(cursor, cursor->focus, t->y);
		}
		pixman_region32_fini(&where);
	}
}

/* How high up in their picture, as a part of it. False: that is not known. */
static bool place(struct qoo_cursor *cursor, double *at) {
	struct qoo_audience *audience = cursor->own ?
		qoo_audience_by_id(cursor->server, cursor->guest) : NULL;
	struct qoo_output *output = qoo_cursor_output(cursor);
	double top = audience || !output ? 0 : output->box.y;
	double height = audience ? audience->height : output ? output->box.height : 0;
	struct qoo_launcher *launcher = cursor->launcher;
	struct qoo_toplevel *toplevel = cursor->focus;
	double y;
	if (height <= 0 || cursor->server->locked) {
		return false;
	} else if (launcher) {
		const struct qoo_field *f = &launcher->field;
		y = launcher->y + (f->layout ? f->box.y + f->box.height / 2.0 : 0);
	} else if (!toplevel || cursor->layer_focus) {
		return false;
	} else {
		struct wlr_box frame, spot;
		qoo_toplevel_frame_box(toplevel, &frame);
		spot = frame;
		if (audience) {
			if (!qoo_audience_finds(audience, toplevel, &spot)) {
				return false;
			}
		} else if (toplevel->output != output) {
			return false;
		} else {
			struct qoo_map map;
			qoo_toplevel_map(toplevel, &map);
			qoo_map_box(&map, &spot);
		}
		/* (Where they begin in a new one, if nothing is known yet.) */
		const struct qoo_typing *t = typing_of(cursor);
		double in = t->known ? t->y : qoo_toplevel_titlebar(toplevel) + LINE / 2.0;
		y = spot.y + fmin(in, frame.height) * spot.height / fmax(frame.height, 1);
	}
	*at = fmin(fmax((y - top) / height, 0), 1);
	return true;
}

/* Does a page show them only the part of their picture that they type in? */
bool qoo_typing_shown(struct qoo_cursor *cursor) {
	uint32_t asked = cursor->typing.asked;
	return asked && qoo_now_msec() - asked < ASKS_MS;
}

/* What they are typing in, and where that is: for that page. */
void qoo_typing_write(struct qoo_cursor *who, FILE *out) {
	struct qoo_server *server = who->server;
	struct qoo_cursor *cursor = qoo_visit_typing(who);
	struct qoo_launcher *launcher = cursor->launcher;
	const char *in = server->locked ? NULL : launcher ?
			launcher->qooers ? launcher->qooers->mine ? "Mine" : "Qooers" :
			launcher->sheet ? launcher->sheet->kind == SHEET_SETTINGS ? "Settings" : NULL : "Apps" :
		qoo_cursor_typing_target(cursor, NULL) && !cursor->layer_focus ?
			qoo_app_name_in_apps(server, cursor->focus->xdg_toplevel->app_id) : NULL;
	double at;
	cursor->typing.asked = qoo_now_msec();
	fputs("{\"ok\":true,\"in\":", out);
	if (in) {
		qoo_json_string(out, in);
	} else {
		fputs("null", out);
	}
	fputs(",\"at\":", out);
	if (cursor == who && place(cursor, &at)) { // (not in a home on a monitor)
		fprintf(out, "%.4f}", at);
	} else {
		fputs("null}", out);
	}
}
