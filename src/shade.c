/*
 * Soft shadows, around windows and around what comes up over them.
 *
 * A shadow is made of a few pictures that everything of the same kind has in common: two
 * for each corner, and a strip for each side that is laid down as often as it takes. They
 * are shown point for point and never stretched, which is what the renderer is quickest
 * at. And there is nothing of it below what casts it, so that nothing is painted twice,
 * nor seen through a window that can be seen through.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "shell.h"

#define STRIP 512
#define KEPT 160
#define FAINT (1.5 / 255) // nobody sees that much of a shadow

/* Two make one: a wide one from a light above, and a narrow one where it touches. */
static const struct {
	struct {
		double reach, down, dark; // how far it goes, how much lower it lies, and that
	} of[2];
} kinds[] = {
	[QOO_SHADE_LOW] = {{{22, 6, 0.30}, {7, 1, 0.22}}},
	[QOO_SHADE_HIGH] = {{{32, 10, 0.42}, {8, 2, 0.28}}},
};

/* How much of a soft edge there is at `t` past the middle of it, where it is `reach`
 * to where it ends. (As smooth as a normal distribution, but it does end.) */
static double soft(double t, double reach) {
	double h = t / (reach / 1.5);
	if (h <= -1.5) return 0;
	if (h >= 1.5) return 1;
	if (h < -0.5) return pow(h + 1.5, 3) / 6;
	if (h > 0.5) return 1 - pow(1.5 - h, 3) / 6;
	return 0.5 + 0.75 * h - h * h * h / 3;
}

static double most(double a, double b) {
	return a > b ? a : b;
}

struct piece {
	enum qoo_shade kind;
	int round;           // the corner of what casts it
	bool right, bottom;  // which corner, or which side
	bool strip, upright; // a side; or, of a corner, the part beside it and not above
};

/* How far it goes beyond what casts it, as far as that can be seen: at its outer end it is
 * so light that it would only be painted for nothing, and that is a third of all of it. */
void qoo_shade_reach(enum qoo_shade kind, int *side, int *top, int *bottom) {
	*side = *top = *bottom = 0;
	for (int i = 0; kind && i < 2; i++) {
		double down = kinds[kind].of[i].down;
		double reach = kinds[kind].of[i].reach * (1 - cbrt(6 * FAINT / kinds[kind].of[i].dark) / 1.5);
		*side = (int)most(*side, ceil(reach));
		*top = (int)most(*top, ceil(reach - down));
		*bottom = (int)most(*bottom, ceil(reach + down));
	}
}

/* And from a corner inwards, until it is as along the rest of the side. */
static int inwards(const struct piece *piece, bool down) {
	double far = kinds[piece->kind].of[0].reach, lower = kinds[piece->kind].of[0].down;
	return piece->round + (int)(!down ? far : piece->bottom ? far - lower : far + lower);
}

/* Where its picture is, from that corner or side. */
static struct wlr_box piece_box(const struct piece *piece) {
	int side, top, bottom, r = piece->round;
	qoo_shade_reach(piece->kind, &side, &top, &bottom);
	int over = piece->bottom ? bottom : top;
	struct wlr_box box = {-side, -over, side + inwards(piece, false), over + r};
	if (piece->strip) {
		box = piece->upright ? (struct wlr_box){-side, 0, side, STRIP} :
			(struct wlr_box){0, -over, STRIP, over};
	} else if (piece->upright) {
		box = (struct wlr_box){-side, r, side, inwards(piece, true) - r};
	}
	return box;
}

/* How dark it is at a point is how much of what casts it is around there. That is as if it
 * were blurred: of a rectangle, how much there is across times how much there is down. Of the
 * round part of a corner each row is a rectangle by itself. What each of those has across is
 * the same for all rows of the picture, and how much of it counts for all points of one: so
 * neither is worked out for each point. */
static void piece_draw(cairo_t *cr, const void *with) {
	const struct piece *piece = with;
	struct wlr_box box = piece_box(piece);
	double sx = 1, sy = 1;
	cairo_user_to_device_distance(cr, &sx, &sy);
	cairo_surface_t *on = cairo_get_target(cr);
	double dx = 1, dy = 1;
	cairo_surface_get_device_scale(on, &dx, &dy);
	sx *= dx;
	sy *= dy;
	cairo_surface_flush(on);
	unsigned char *data = cairo_image_surface_get_data(on);
	int w = cairo_image_surface_get_width(on), h = cairo_image_surface_get_height(on);
	int stride = cairo_image_surface_get_stride(on), rows = piece->strip ? 0 : piece->round;
	double r = piece->round;
	float *across = data ? malloc((size_t)w * (size_t)(2 * rows + 4) * sizeof(*across)) : NULL;
	if (!across) {
		return;
	}
	float *light = across + (size_t)w * (size_t)(2 * rows + 2), *sum = light + w;
	for (int k = 0; k < 2; k++) {
		for (int at = 0; at <= rows; at++) { // (the last one is all that is not round)
			float *of = across + (size_t)w * (size_t)(k * (rows + 1) + at);
			double in = at < rows ? r - sqrt(r * r - (r - at - 0.5) * (r - at - 0.5)) : 0;
			for (int i = 0; i < w; i++) {
				double x = (i + 0.5) / sx;
				x = piece->right ? box.width - x + box.x : x + box.x;
				of[i] = piece->strip && !piece->upright ? 1 :
					(float)soft(x - in, kinds[piece->kind].of[k].reach);
			}
		}
	}
	/* (On a scale between two whole ones a row of points can be on the edge of what casts it,
	 * partly outside. It goes to there, as something of what is behind would show otherwise.) */
	double rim_x = sx == floor(sx) ? 0 : 1 / sx, rim_y = sy == floor(sy) ? 0 : 1 / sy;
	for (int j = 0; j < h; j++) {
		double y = (j + 0.5) / sy;
		y = piece->bottom ? box.height - y + box.y : y + box.y;
		for (int i = 0; i < w; i++) {
			light[i] = 1;
		}
		for (int k = 0; k < 2; k++) {
			double reach = kinds[piece->kind].of[k].reach, down = kinds[piece->kind].of[k].down;
			double v = piece->bottom ? y + down : y - down;
			memset(sum, 0, (size_t)w * sizeof(*sum));
			for (int at = 0; at <= rows; at++) {
				const float *of = across + (size_t)w * (size_t)(k * (rows + 1) + at);
				float share = piece->strip && piece->upright ? 1 : (float)(at == rows ?
					soft(v - r, reach) : soft(v - at, reach) - soft(v - at - 1, reach));
				if (share <= 0) {
					continue;
				}
				for (int i = 0; i < w; i++) {
					sum[i] += share * of[i];
				}
			}
			for (int i = 0; i < w; i++) {
				light[i] *= 1 - (float)kinds[piece->kind].of[k].dark * sum[i];
			}
		}
		uint32_t *line = (uint32_t *)(data + j * (ptrdiff_t)stride);
		for (int i = 0; i < w; i++) {
			float alpha = 1 - light[i];
			double x = (i + 0.5) / sx;
			x = piece->right ? box.width - x + box.x : x + box.x;
			if (!piece->strip && x > 0 && y > 0) { // (nothing within: but up to under its rim)
				double off = x < r && y < r ? hypot(r - x, r - y) - (r - 1.5) :
					x < rim_x || y < rim_y ? 1 : 0;
				alpha *= (float)(off < 0 ? 0 : off > 1 ? 1 : off);
			}
			line[i] = (uint32_t)(alpha * 255 + 0.5f) << 24;
		}
	}
	free(across);
	cairo_surface_mark_dirty(on);
}

/* The picture for a piece: there is one of each, for as long as somebody shows it, and
 * a little longer. */
static struct wlr_buffer *picture(const struct piece *piece) {
	static struct {
		struct piece of;
		double scale;
		struct wlr_buffer *buffer;
	} kept[KEPT];
	static int n;
	for (int i = 0; i < n; i++) {
		if (kept[i].scale == qoo_draw_scale() && kept[i].of.kind == piece->kind &&
				kept[i].of.round == piece->round && kept[i].of.right == piece->right &&
				kept[i].of.bottom == piece->bottom && kept[i].of.strip == piece->strip &&
				kept[i].of.upright == piece->upright) {
			return kept[i].buffer;
		}
	}
	if (n == KEPT || (n && kept[0].scale != qoo_draw_scale())) {
		while (n > 0) {
			wlr_buffer_unlock(kept[--n].buffer);
		}
	}
	struct wlr_box box = piece_box(piece);
	struct wlr_buffer *buffer = qoo_draw_with(box.width, box.height, piece_draw, piece,
		sizeof(*piece));
	if (buffer) {
		wlr_buffer_lock(buffer);
		wlr_buffer_drop(buffer);
		kept[n].of = *piece;
		kept[n].scale = qoo_draw_scale();
		kept[n++].buffer = buffer;
	}
	return buffer;
}

/* (It is not there for a pointer.) */
bool qoo_not_there(struct wlr_scene_buffer *buffer, double *sx, double *sy) {
	return false;
}

/* The next piece of it, as much of its picture as `of` says, at (x, y). */
static void lay(struct qoo_shade_around *shade, int *n, const struct piece *piece, int x,
		int y, const struct wlr_box *of) {
	static const struct qoo_part is = {.kind = QOO_PART_SHADE};
	struct wlr_box cut = *of, *part = &cut;
	int side, top, bottom;
	qoo_shade_reach(piece->kind, &side, &top, &bottom);
	int above = shade->cut > 0 ? shade->cut - top - y : 0;
	if (above > 0) {
		part->y += above;
		part->height -= above;
		y += above;
	}
	if (part->width <= 0 || part->height <= 0) {
		return;
	}
	if (*n == shade->n) {
		struct wlr_scene_buffer **more = realloc(shade->piece,
			(size_t)(shade->n + 1) * sizeof(*more));
		if (!more) {
			return;
		}
		shade->piece = more;
		struct wlr_scene_buffer *node = wlr_scene_buffer_create(shade->tree, NULL);
		if (!node) {
			return;
		}
		node->node.data = (void *)&is;
		node->point_accepts_input = qoo_not_there;
		shade->piece[shade->n++] = node;
	}
	struct wlr_scene_buffer *node = shade->piece[(*n)++];
	struct wlr_buffer *buffer = picture(piece);
	if (!buffer) {
		return;
	}
	struct wlr_box whole = piece_box(piece);
	double sx = (double)buffer->width / whole.width, sy = (double)buffer->height / whole.height;
	struct wlr_fbox src = {part->x * sx, part->y * sy, part->width * sx, part->height * sy};
	if (node->buffer != buffer) {
		wlr_scene_buffer_set_buffer(node, buffer);
	}
	wlr_scene_buffer_set_source_box(node, &src);
	wlr_scene_buffer_set_dest_size(node, part->width, part->height);
	wlr_scene_buffer_set_opacity(node, shade->opacity);
	wlr_scene_node_set_position(&node->node, x, y);
	wlr_scene_node_set_enabled(&node->node, true);
}

/* The shadow of something that is as big as that, with corners as round (top left, top
 * right, bottom left, bottom right), at (0, 0) of `parent` and behind all that is there. */
void qoo_shade_set(struct qoo_shade_around *shade, struct wlr_scene_tree *parent,
		enum qoo_shade kind, int width, int height, const int round[4]) {
	if (kind == QOO_SHADE_NONE || width < 8 || height < 8) {
		if (shade->tree) {
			wlr_scene_node_set_enabled(&shade->tree->node, false);
		}
		shade->kind = QOO_SHADE_NONE;
		return;
	}
	if (shade->tree && shade->kind == kind && shade->width == width &&
			shade->height == height && shade->scale == qoo_draw_scale() &&
			shade->cut == shade->was_cut &&
			!memcmp(shade->round, round, sizeof(shade->round))) {
		return;
	}
	if (!shade->tree) {
		shade->tree = wlr_scene_tree_create(parent);
		if (!shade->tree) {
			return;
		}
		wlr_scene_node_lower_to_bottom(&shade->tree->node);
		shade->opacity = 1;
	}
	shade->kind = kind;
	shade->width = width;
	shade->height = height;
	shade->scale = qoo_draw_scale();
	shade->was_cut = shade->cut;
	memcpy(shade->round, round, sizeof(shade->round));
	int n = 0, across[4], along[4]; // how much of each side its corners have
	for (int i = 0; i < 4; i++) {
		struct piece piece = {.kind = kind, .round = round[i], .right = i & 1, .bottom = i & 2};
		int half_w = piece.right ? width - width / 2 : width / 2;
		int half_h = piece.bottom ? height - height / 2 : height / 2;
		across[i] = (int)fmin(inwards(&piece, false), half_w);
		along[i] = (int)fmin(inwards(&piece, true), half_h);
		for (int k = 0; k < 2; k++) {
			piece.upright = k;
			/* (There is not room for all of it in something small: then its outer part.) */
			struct wlr_box box = piece_box(&piece);
			int w = k ? box.width : across[i] - box.x, h = k ? along[i] - box.y : box.height;
			struct wlr_box part = {piece.right ? box.width - w : 0,
				piece.bottom ? box.height - h : 0, w, h};
			lay(shade, &n, &piece, piece.right ? width - box.x - w : box.x,
				piece.bottom ? height - box.y - h : box.y, &part);
		}
	}
	for (int side = 0; side < 4; side++) {
		struct piece piece = {.kind = kind, .strip = true, .upright = side >= 2,
			.right = side == 3, .bottom = side == 1};
		struct wlr_box box = piece_box(&piece);
		int from = side == 0 ? across[0] : side == 1 ? across[2] : side == 2 ? along[0] : along[1];
		int to = side == 0 ? width - across[1] : side == 1 ? width - across[3] :
			height - (side == 2 ? along[2] : along[3]);
		for (int at = from; at < to; at += STRIP) {
			int part = to - at < STRIP ? to - at : STRIP;
			if (piece.upright) {
				lay(shade, &n, &piece, piece.right ? width : box.x, at,
					&(struct wlr_box){0, 0, box.width, part});
			} else {
				lay(shade, &n, &piece, at, piece.bottom ? height : box.y,
					&(struct wlr_box){0, 0, part, box.height});
			}
		}
	}
	for (int i = n; i < shade->n; i++) {
		wlr_scene_node_set_enabled(&shade->piece[i]->node, false);
	}
	wlr_scene_node_set_enabled(&shade->tree->node, true);
}

void qoo_shade_opacity(struct qoo_shade_around *shade, float opacity) {
	shade->opacity = opacity;
	for (int i = 0; shade->tree && i < shade->n; i++) {
		wlr_scene_buffer_set_opacity(shade->piece[i], opacity);
	}
}

/* (Its nodes go with the tree they are in.) */
void qoo_shade_forget(struct qoo_shade_around *shade) {
	free(shade->piece);
	*shade = (struct qoo_shade_around){0};
}

/* ---- under a picture of qoo's own ------------------------------------------- */

static struct wl_list lifts; // all there are

struct lift {
	struct wlr_addon addon;
	struct wl_list link;
	struct wlr_scene_buffer *node;
	struct qoo_shade_around shade;
	struct wl_listener gone; // the shadow is, with all that is around it
	enum qoo_shade kind;
	int round, from;
};

static void lift_destroy(struct wlr_addon *addon) {
	struct lift *lift = wl_container_of(addon, lift, addon);
	wlr_addon_finish(&lift->addon);
	wl_list_remove(&lift->link);
	if (lift->shade.tree) {
		wlr_scene_node_destroy(&lift->shade.tree->node);
	}
	free(lift);
}

static void lift_gone(struct wl_listener *listener, void *data) {
	struct lift *lift = wl_container_of(listener, lift, gone);
	wl_list_remove(&lift->gone.link);
	qoo_shade_forget(&lift->shade);
}

static const struct wlr_addon_interface lift_is = {"qoo-lift", lift_destroy};

static struct lift *lift_of(struct wlr_scene_buffer *node) {
	struct wlr_addon *addon = wlr_addon_find(&node->node.addons, &lift_is, &lift_is);
	struct lift *lift = NULL;
	return addon ? wl_container_of(addon, lift, addon) : NULL;
}

/* It is as large as that is by now, where that is, and as much to be seen. */
void qoo_lift_follow(struct wlr_scene_buffer *node) {
	struct lift *lift = lift_of(node);
	if (!lift) {
		return;
	}
	struct wlr_scene_tree *in = node->node.parent;
	bool seen = node->node.enabled && node->buffer && qoo_look()->shadows;
	if (seen && lift->shade.tree && lift->shade.tree->node.parent != in) {
		wlr_scene_node_reparent(&lift->shade.tree->node, in);
	}
	const int round[4] = {lift->round, lift->round, lift->round, lift->round};
	bool first = !lift->shade.tree;
	int side, top, bottom;
	qoo_shade_reach(lift->kind, &side, &top, &bottom);
	int above = node->node.y - top; // (where it begins)
	lift->shade.cut = lift->from > above ? lift->from - above : 0;
	qoo_shade_set(&lift->shade, in, seen ? lift->kind : QOO_SHADE_NONE, node->dst_width,
		node->dst_height, round);
	if (first && lift->shade.tree) {
		lift->gone.notify = lift_gone;
		wl_signal_add(&lift->shade.tree->node.events.destroy, &lift->gone);
	}
	if (seen && lift->shade.tree) {
		wlr_scene_node_place_below(&lift->shade.tree->node, &node->node);
		wlr_scene_node_set_position(&lift->shade.tree->node, node->node.x, node->node.y);
		if (lift->shade.opacity != node->opacity) {
			qoo_shade_opacity(&lift->shade, node->opacity);
		}
	}
}

/* That comes up over the rest: it has a shadow from now on, and goes with it. To be called
 * again whenever it was drawn anew or put elsewhere. The shadow is on what is below `from`:
 * what comes up right under the bar hangs from that, and leaves it as it is. */
void qoo_lift(struct wlr_scene_buffer *node, enum qoo_shade kind, int round, int from) {
	struct lift *lift = lift_of(node);
	if (!lift) {
		lift = calloc(1, sizeof(*lift));
		if (!lift) {
			return;
		}
		wlr_addon_init(&lift->addon, &node->node.addons, &lift_is, &lift_is);
		lift->node = node;
		if (!lifts.next) {
			wl_list_init(&lifts);
		}
		wl_list_insert(&lifts, &lift->link);
	}
	lift->kind = kind;
	lift->round = round;
	lift->from = from;
	qoo_lift_follow(node);
}

/* What `node` has is that one's from now on. */
void qoo_lift_pass(struct wlr_scene_buffer *node, struct wlr_scene_buffer *to) {
	struct lift *lift = lift_of(node);
	if (lift) {
		wlr_addon_finish(&lift->addon);
		wlr_addon_init(&lift->addon, &to->node.addons, &lift_is, &lift_is);
		lift->node = to;
		qoo_lift_follow(to);
	}
}

/* There are to be shadows from now on, or none. */
void qoo_lifts_again(void) {
	struct lift *lift;
	if (lifts.next) {
		wl_list_for_each(lift, &lifts, link) {
			qoo_lift_follow(lift->node);
		}
	}
}
