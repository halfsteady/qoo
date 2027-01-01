/*
 * Soft shadows, around windows and around what comes up over them.
 *
 * A shadow is made of a few pictures that everything of the same kind has in common: four
 * for each corner, and a strip for each side that is laid down as often as it takes. But in
 * the copies of windows at another zoom they are shown point for point and not stretched,
 * which is what the renderer is quickest at. And there is nothing of it below what casts it,
 * so that nothing is painted twice, nor seen through a window that can be seen through.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "audience.h"
#include "shell.h"

#define STRIP 512
/* What is past the edge of a piece is drawn as well, though not shown: made larger, a point at
 * its edge is partly what is beyond, and there would be a light line wherever two of them meet.
 * (So much that it is whole points at a scale in quarters too.) */
#define PAST 4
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

/* Each of them ends where what casts it does, as the ones beside it do. So where all of it is
 * shown at another size, and each of them goes to whole points there, those that meet are made
 * larger by the same. */
enum part {
	PART_CORNER, // neither above it nor beside it
	PART_ABOVE,  // (or below it)
	PART_BESIDE,
	PART_WITHIN, // in its corner, where that is round
	PARTS,
};

struct piece {
	enum qoo_shade kind;
	int round;           // the corner of what casts it
	bool right, bottom;  // which corner, or which side
	bool strip, upright; // a side
	enum part part;      // of a corner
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

/* All that there can be a shadow of `box` on. */
static struct wlr_box reaches(enum qoo_shade kind, const struct wlr_box *box) {
	int side, top, bottom;
	qoo_shade_reach(kind, &side, &top, &bottom);
	return (struct wlr_box){box->x - side, box->y - top, box->width + 2 * side,
		box->height + top + bottom};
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
	if (piece->strip) {
		return piece->upright ? (struct wlr_box){-side, 0, side, STRIP} :
			(struct wlr_box){0, -over, STRIP, over};
	}
	switch (piece->part) {
	case PART_ABOVE:
		return (struct wlr_box){0, -over, inwards(piece, false), over};
	case PART_BESIDE:
		return (struct wlr_box){-side, 0, side, inwards(piece, true)};
	case PART_WITHIN:
		return (struct wlr_box){0, 0, r, r};
	default:
		return (struct wlr_box){-side, -over, side, over};
	}
}

/* How dark it is at a point is how much of what casts it is around there. That is as if it
 * were blurred: of a rectangle, how much there is across times how much there is down. Of the
 * round part of a corner each row is a rectangle by itself. What each of those has across is
 * the same for all rows of the picture, and how much of it counts for all points of one: so
 * neither is worked out for each point. */
static void piece_draw(cairo_t *cr, const void *with) {
	const struct piece *piece = with;
	struct wlr_box box = piece_box(piece);
	box = (struct wlr_box){box.x - PAST, box.y - PAST, box.width + 2 * PAST, box.height + 2 * PAST};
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
			if (!piece->strip && piece->part == PART_WITHIN) { // (but up to under its rim)
				double off = hypot(most(r - x, 0), most(r - y, 0)) - (r - 1.5);
				alpha *= (float)(off < 0 ? 0 : off > 1 ? 1 : off);
			}
			line[i] = (uint32_t)(alpha * 255 + 0.5f) << 24;
		}
	}
	free(across);
	cairo_surface_mark_dirty(on);
}

/* (It is not there for a pointer.) */
bool qoo_not_there(struct wlr_scene_buffer *buffer, double *sx, double *sy) {
	return false;
}

/* The next piece of it, as much of its picture as `of` says, at (x, y); or what is to be
 * seen of that. */
static void lay(struct qoo_shade_around *shade, int *n, const struct piece *piece, int x,
		int y, const struct wlr_box *of) {
	static const struct qoo_part is = {.kind = QOO_PART_SHADE};
	struct wlr_box at = {x, y, of->width, of->height};
	if (!wlr_box_intersection(&at, &at, &shade->seen)) {
		return;
	}
	struct wlr_box part = {of->x + at.x - x, of->y + at.y - y, at.width, at.height};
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
	struct wlr_box whole = piece_box(piece);
	int width = whole.width + 2 * PAST, height = whole.height + 2 * PAST;
	struct wlr_buffer *buffer = qoo_drawn(width, height, piece_draw, piece, sizeof(*piece));
	if (!buffer) {
		return;
	}
	struct wlr_buffer *fine = qoo_buffer_fine(buffer, shade->dense);
	buffer = fine ? fine : buffer;
	double sx = (double)buffer->width / width, sy = (double)buffer->height / height;
	struct wlr_fbox src = {(part.x + PAST) * sx, (part.y + PAST) * sy, part.width * sx,
		part.height * sy};
	if (node->buffer != buffer) {
		wlr_scene_buffer_set_buffer(node, buffer);
	}
	wlr_buffer_unlock(fine);
	wlr_scene_buffer_set_source_box(node, &src);
	wlr_scene_buffer_set_dest_size(node, part.width, part.height);
	wlr_scene_buffer_set_opacity(node, shade->opacity);
	wlr_scene_node_set_position(&node->node, at.x, at.y);
	wlr_scene_node_set_enabled(&node->node, true);
}

/* The shadow of something that is as big as that, with corners as round (top left, top
 * right, bottom left, bottom right), at (0, 0) of `parent` and behind all that is there. There
 * is none of it outside of `room` (from there on as well; NULL: it may be anywhere). */
void qoo_shade_set(struct qoo_shade_around *shade, struct wlr_scene_tree *parent,
		enum qoo_shade kind, int width, int height, const int round[4], const struct wlr_box *room) {
	if (kind == QOO_SHADE_NONE || width < 8 || height < 8) {
		if (shade->tree) {
			wlr_scene_node_set_enabled(&shade->tree->node, false);
		}
		shade->kind = QOO_SHADE_NONE;
		return;
	}
	struct wlr_box seen = reaches(kind, &(struct wlr_box){0, 0, width, height});
	if (room) {
		wlr_box_intersection(&seen, &seen, room);
	}
	if (shade->tree && shade->kind == kind && shade->width == width &&
			shade->height == height && shade->scale == qoo_draw_scale() &&
			wlr_box_equal(&shade->seen, &seen) &&
			!memcmp(shade->round, round, sizeof(shade->round))) {
		return;
	}
	if (!shade->tree) {
		shade->tree = wlr_scene_tree_create(parent);
		if (!shade->tree) {
			return;
		}
		wlr_scene_node_lower_to_bottom(&shade->tree->node);
	}
	/* (With each thing said of each piece, what can be seen of everything would be worked out
	 * again. Switched off, it is once, and once more.) */
	wlr_scene_node_set_enabled(&shade->tree->node, false);
	shade->kind = kind;
	shade->width = width;
	shade->height = height;
	shade->scale = qoo_draw_scale();
	shade->seen = seen;
	memcpy(shade->round, round, sizeof(shade->round));
	int n = 0, across[4], along[4]; // how much of each side its corners have
	for (int i = 0; i < 4; i++) {
		struct piece piece = {.kind = kind, .round = round[i], .right = i & 1, .bottom = i & 2};
		int half_w = piece.right ? width - width / 2 : width / 2;
		int half_h = piece.bottom ? height - height / 2 : height / 2;
		across[i] = (int)fmin(inwards(&piece, false), half_w);
		along[i] = (int)fmin(inwards(&piece, true), half_h);
		for (piece.part = 0; piece.part < PARTS; piece.part++) {
			/* (There is not room for all of it in something small: then its outer part.) */
			struct wlr_box box = piece_box(&piece);
			int w = (int)fmin(box.width, across[i] - box.x);
			int h = (int)fmin(box.height, along[i] - box.y);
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

/* (All pieces at once, as above: a menu that fades has another one in each picture.) */
void qoo_shade_opacity(struct qoo_shade_around *shade, float opacity) {
	if (shade->opacity == opacity || !shade->tree) {
		shade->opacity = opacity;
		return;
	}
	bool on = shade->tree->node.enabled;
	wlr_scene_node_set_enabled(&shade->tree->node, false);
	shade->opacity = opacity;
	for (int i = 0; i < shade->n; i++) {
		wlr_scene_buffer_set_opacity(shade->piece[i], opacity);
	}
	wlr_scene_node_set_enabled(&shade->tree->node, on);
}

/* (Its nodes go with the tree they are in.) */
void qoo_shade_forget(struct qoo_shade_around *shade) {
	free(shade->piece);
	*shade = (struct qoo_shade_around){0};
}

/* ---- where it may be -------------------------------------------------------- */

/* Something is at `box` on the screens: there its shadow is as well, and not on one beside
 * them. (On several, it is on all that is between them too.) That is from its corner on.
 * NULL: there is no other that it would fall on. */
const struct wlr_box *qoo_shade_room(struct qoo_server *server, enum qoo_shade kind,
		const struct wlr_box *box, struct wlr_box *room) {
	struct wlr_box all = reaches(kind, box), part;
	bool on = false, beside = false;
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->home) {
			continue; // (it is beside nothing)
		} else if (!wlr_box_intersection(&part, box, &output->box)) {
			beside = beside || wlr_box_intersection(&part, &all, &output->box);
		} else if (!on) {
			*room = output->box;
			on = true;
		} else {
			int right = room->x + room->width, bottom = room->y + room->height;
			int x = output->box.x + output->box.width, y = output->box.y + output->box.height;
			room->x = room->x < output->box.x ? room->x : output->box.x;
			room->y = room->y < output->box.y ? room->y : output->box.y;
			room->width = (right > x ? right : x) - room->x;
			room->height = (bottom > y ? bottom : y) - room->y;
		}
	}
	if (!on || !beside) {
		return NULL;
	}
	room->x -= box->x;
	room->y -= box->y;
	return room;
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

/* How many points of the picture are one of what is drawn there, on a screen of somebody's
 * own. Anywhere else what qoo draws has as many as it takes (0). */
static double dense_at(struct qoo_server *server, struct wlr_scene_tree *root) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->scene && &audience->scene->tree == root) {
			return audience->dense;
		}
	}
	return 0;
}

/* It is as large as that is by now, where that is, and as much to be seen. */
static void lift_follow(struct qoo_server *server, struct lift *lift) {
	struct wlr_scene_buffer *node = lift->node;
	struct wlr_scene_tree *in = node->node.parent, *root = in;
	bool seen = node->node.enabled && node->buffer && qoo_look()->shadows;
	if (seen && lift->shade.tree && lift->shade.tree->node.parent != in) {
		wlr_scene_node_reparent(&lift->shade.tree->node, in);
	}
	const int round[4] = {lift->round, lift->round, lift->round, lift->round};
	struct wlr_box box = {node->node.x, node->node.y, node->dst_width, node->dst_height}, room;
	const int far = 1 << 20;
	struct wlr_box below = {-far, lift->from > -far ? lift->from - box.y : -far, 2 * far, 2 * far};
	while (root->node.parent) {
		root = root->node.parent;
	}
	if (seen && root == &server->scene->tree) { // (and not on a screen of somebody's own)
		int x, y;
		wlr_scene_node_coords(&node->node, &x, &y);
		const struct wlr_box *on = qoo_shade_room(server, lift->kind,
			&(struct wlr_box){x, y, box.width, box.height}, &room);
		if (on && !wlr_box_intersection(&below, &below, on)) {
			seen = false;
		}
	}
	bool first = !lift->shade.tree;
	double dense = dense_at(server, root);
	if (lift->shade.dense != dense) {
		lift->shade.dense = dense;
		lift->shade.scale = 0; // (so it is drawn again)
	}
	qoo_shade_set(&lift->shade, in, seen ? lift->kind : QOO_SHADE_NONE, box.width, box.height,
		round, &below);
	if (first && lift->shade.tree) {
		lift->gone.notify = lift_gone;
		wl_signal_add(&lift->shade.tree->node.events.destroy, &lift->gone);
	}
	if (seen && lift->shade.tree) {
		wlr_scene_node_place_below(&lift->shade.tree->node, &node->node);
		wlr_scene_node_set_position(&lift->shade.tree->node, box.x, box.y);
		if (lift->shade.opacity != node->opacity) {
			qoo_shade_opacity(&lift->shade, node->opacity);
		}
	}
}

/* That comes up over the rest: it has a shadow from now on. Nothing more is to be said of
 * that: wherever it is put, hidden or drawn anew, the next picture has its shadow there as
 * well. It is on what is below `from`: what comes up right under the bar hangs from that, and
 * leaves it as it is. */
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
}

/* What `node` has is that one's from now on. */
void qoo_lift_pass(struct wlr_scene_buffer *node, struct wlr_scene_buffer *to) {
	struct lift *lift = lift_of(node);
	if (lift) {
		wlr_addon_finish(&lift->addon);
		wlr_addon_init(&lift->addon, &to->node.addons, &lift_is, &lift_is);
		lift->node = to;
	}
}

/* A picture is about to be drawn: every shadow goes to where what casts it is by now, or goes
 * with it. (So nobody who moves or hides something has to think of that. If none has, this is
 * a few numbers that are compared.) */
void qoo_shades_follow(struct qoo_server *server) {
	struct lift *lift;
	if (lifts.next) {
		wl_list_for_each(lift, &lifts, link) {
			lift_follow(server, lift);
		}
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		qoo_frame_shade(toplevel);
	}
}
