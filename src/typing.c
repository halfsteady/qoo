/* Where in their picture somebody is typing. A phone on its side has room for only a
 * strip of it above its keyboard, and that is the strip to show.
 *
 * No app says where its caret is. But they press where they want to type, and as they
 * type the app draws there. How much it says it has drawn differs: a letter, all from
 * there on down, or the whole page. So look which rows of points are not as they were. */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include <drm_fourcc.h>
#include <wlr/render/wlr_texture.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <wlr/util/region.h>

#include "audience.h"
#include "qoo.h"
#include "qooers.h"
#include "sheet.h"
#include "shell.h"

#define DRAWS_MS 700 // what an app draws for a key comes within this
#define SAME_MS 300  // keys that are typed at a stretch
#define LINE 56      // the highest line of text, in points of the window
#define NEAR 90      // and as far as the next one may be from the last
#define LEAST 6      // less than a caret: a line in a small map of the text, say
#define BANDS 64     // more places than that have changed: what is below those is left out
#define ASKS_MS 4000 // a page that shows that part only asks more often than this

static struct qoo_typing *typing_of(struct qoo_cursor *cursor) {
	struct qoo_typing *t = &cursor->typing;
	uint32_t window = cursor->focus ? cursor->focus->id : 0;
	if (t->window != window) {
		qoo_typing_forget(cursor);
		*t = (struct qoo_typing){.window = window, .asked = t->asked};
	}
	return t;
}

/* ---- the rows of a window --------------------------------------------------------- */

void qoo_typing_forget(struct qoo_cursor *cursor) {
	for (int i = 0; i < QOO_TYPING_PARTS; i++) {
		free(cursor->typing.rows[i].sum);
		cursor->typing.rows[i] = (struct qoo_rows){0};
	}
}

static uint64_t sum_of(const uint32_t *point, int n) {
	uint64_t sum = 0xcbf29ce484222325u, two;
	for (; n > 1; n -= 2, point += 2) {
		memcpy(&two, point, sizeof(two));
		sum = (sum ^ two) * 0x100000001b3u;
	}
	return n ? (sum ^ *point) * 0x100000001b3u : sum;
}

/* What the rows of its picture `from` up to `to` are like, each as one number. */
static bool look_at(struct wlr_surface *surface, int from, int to, uint64_t *sum) {
	static uint32_t points[1 << 15];
	struct wlr_texture *texture = surface->buffer ? surface->buffer->texture : NULL;
	int width = texture ? (int)texture->width : 0;
	int most = width ? (int)(sizeof(points) / sizeof(points[0])) / width : 0;
	if (!most || from < 0 || to > (int)texture->height) {
		return false;
	}
	for (int y = from, n; y < to; y += n) {
		n = to - y < most ? to - y : most;
		if (!wlr_texture_read_pixels(texture, &(struct wlr_texture_read_pixels_options){
				.data = points, .format = DRM_FORMAT_ARGB8888, .stride = (uint32_t)width * 4,
				.src_box = {0, y, width, n}})) {
			return false;
		}
		for (int i = 0; i < n; i++) {
			sum[y - from + i] = sum_of(points + i * width, width);
		}
	}
	return true;
}

static void remember(struct wlr_surface *surface, int sx, int sy, void *data) {
	struct qoo_typing *t = data;
	struct wlr_texture *texture = surface->buffer ? surface->buffer->texture : NULL;
	struct qoo_rows *rows = t->rows;
	while (rows < t->rows + QOO_TYPING_PARTS && rows->surface) {
		rows++;
	}
	if (!texture || rows == t->rows + QOO_TYPING_PARTS) {
		return;
	}
	if (rows->count != (int)texture->height) {
		free(rows->sum);
		rows->sum = calloc(texture->height, sizeof(*rows->sum));
	}
	rows->surface = surface;
	rows->count = rows->sum && look_at(surface, 0, (int)texture->height, rows->sum) ?
		(int)texture->height : 0;
}

/* Which of its rows are not as they were, of those that it says it has drawn: from and up
 * to where, from the top. What is in between two of them is part of a letter. */
struct band {
	double from, to;
};

static int changed(struct qoo_typing *t, struct wlr_surface *surface, struct band *band) {
	struct qoo_rows *rows = t->rows;
	while (rows < t->rows + QOO_TYPING_PARTS && rows->surface != surface) {
		rows++;
	}
	struct wlr_fbox src;
	wlr_surface_get_buffer_source_box(surface, &src);
	double by = surface->current.height > 0 ? src.height / surface->current.height : 0;
	if (rows == t->rows + QOO_TYPING_PARTS || !rows->count || by <= 0 || !surface->buffer ||
			!surface->buffer->texture || (int)surface->buffer->texture->height != rows->count ||
			surface->current.transform != WL_OUTPUT_TRANSFORM_NORMAL) {
		return 0;
	}
	pixman_region32_t where;
	pixman_region32_init(&where);
	wlr_surface_get_effective_damage(surface, &where);
	int from = (int)fmax(floor(src.y + where.extents.y1 * by), 0);
	int to = (int)fmin(ceil(src.y + where.extents.y2 * by), rows->count);
	pixman_region32_fini(&where);
	uint64_t *now = to > from ? malloc((size_t)(to - from) * sizeof(*now)) : NULL;
	int n = 0;
	if (now && look_at(surface, from, to, now)) {
		for (int y = from; y < to; y++) {
			if (rows->sum[y] == now[y - from]) {
				continue;
			}
			rows->sum[y] = now[y - from];
			double top = (y - src.y) / by, end = (y + 1 - src.y) / by;
			if (n && top - band[n - 1].to < LEAST / 2.0) {
				band[n - 1].to = end;
			} else if (n < BANDS) {
				band[n++] = (struct band){top, end};
			}
		}
	}
	free(now);
	return n;
}

/* ---- the place ------------------------------------------------------------------- */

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

/* A key of theirs goes to the window they are in, and only a part of that is shown. */
void qoo_typing_key(struct qoo_cursor *cursor) {
	struct qoo_typing *t = typing_of(cursor);
	if (!qoo_typing_shown(cursor) && qoo_own_near(cursor) != t->window) {
		return;
	}
	uint32_t now = qoo_now_msec();
	if (now - t->at > SAME_MS) { // (or it is as it was at the last one, and what came since)
		for (int i = 0; i < QOO_TYPING_PARTS; i++) t->rows[i].surface = NULL;
		wlr_surface_for_each_surface(cursor->focus->xdg_toplevel->base->surface, remember, t);
	}
	t->at = cursor->server->typing_at = now;
	t->keys++;
}

/* These have changed: is one of them where they type? */
static bool follow(struct qoo_typing *t, double y, const struct band *band, int n, double bottom) {
	double best = -1, last = -1;
	for (int i = 0; i < n; i++) { // (from the top)
		double top = y + band[i].from, high = band[i].to - band[i].from;
		double at = y + band[i].to - fmin(high / 2, LINE / 4.0); // (a new line is the lower one)
		if (high < LEAST) {
			continue;
		} else if (high > LINE) {
			/* All from there on down: it has become a line longer. */
			if (!t->known || top < t->y - LINE / 2.0) {
				continue;
			}
			at = fmax(top + LINE / 4.0, t->y);
		}
		/* A changing overview and count can arrive separately from the
		 * letters, even for several keys in a row. */
		if (n > 1 && t->known && at >= bottom - LINE && at > t->y + NEAR) continue;
		if (!t->known && n > 2) {
			/* The tab can change as well. Start with the lowest line
			 * above the status bar, or the only one (a prompt). */
			if (best < 0 || at < bottom - LINE) best = at;
		} else if (last >= 0 && last == best && last >= t->y - LINE / 4.0 &&
				at - last <= LINE / 2.0 && at <= t->y + LINE) {
			/* A wrapped line can have a gap between rows of letters. */
			best = at;
		} else {
			/* The second of two can be an editor counting letters at its foot.
			 * Until we know where they write, prefer the first. */
			double new = t->seen ? at : last;
			if (new >= 0 && (best < 0 || fabs(new - t->y) < fabs(best - t->y))) {
				best = new;
			}
			if (best < 0 && t->known && fabs(at - t->y) <= LINE / 4.0) best = at;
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
		struct band band[BANDS];
		int n = changed(t, surface, band);
		if (n && follow(t, y, band, n, y + surface->current.height)) {
			qoo_own_typed(cursor, cursor->focus, t->y);
		}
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
