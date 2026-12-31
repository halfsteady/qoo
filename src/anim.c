/*
 * Movement: short animations, and the live copies of windows that they (and
 * the overview, and the previews in the panel) are made of.
 *
 * Nothing that moves here is the real thing. A window that opens, closes or
 * changes place is where it ends up from the first moment, for clicks, for
 * keys and for programs that ask; what is seen travelling is a copy of it in
 * front. So nobody can click on something half-way, and an animation can be
 * dropped at any time with nothing left to put right.
 *
 * The copies share the apps' own pictures: making one costs next to nothing,
 * and no pixels are read or written.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/render/wlr_texture.h>
#include <wlr/util/region.h>

#include "shell.h"

#define SLIDE_MS 240
#define OPEN_MS 150
#define CLOSE_MS 130
#define TUCK_MS 200
#define RESHAPE_MS 170
#define FADE_MS 90

/* ---- the clock ----------------------------------------------------------- */

struct qoo_anim {
	struct wl_list link;
	struct qoo_server *server;
	struct qoo_output *output;
	uint32_t start, ms;
	uint32_t ticked;
	qoo_anim_step step;
	qoo_anim_done done;
	void *data;
};

bool qoo_anim_on(void) {
	const char *setting = getenv("QOO_ANIMATIONS");
	return !(setting && (!strcmp(setting, "off") || !strcmp(setting, "0")));
}

/* Is there anything to be gained by moving things on this screen? */
bool qoo_anim_can(struct qoo_output *output) {
	return output && !output->home && qoo_anim_on() && !output->going && !output->server->locked &&
		qoo_output_enabled(output) && !wlr_box_empty(&output->box);
}

static void anim_free(struct qoo_anim *anim) {
	wl_list_remove(&anim->link);
	free(anim);
}

/* Go straight to the end. */
void qoo_anim_finish(struct qoo_anim *anim) {
	qoo_anim_step step = anim->step;
	qoo_anim_done done = anim->done;
	void *data = anim->data;
	anim_free(anim);
	step(data, 1.0);
	if (done) {
		done(data);
	}
}

/* Forget it, wherever it has got to. */
void qoo_anim_cancel(struct qoo_anim *anim) {
	if (anim) {
		anim_free(anim);
	}
}

/* Fast at first, and gently to a stop. */
static double eased(double t) {
	double left = 1 - t;
	return 1 - left * left * left;
}

/* On with everything that is moving. (A step only draws: it neither starts
 * nor ends an animation. What comes at the end may do either.) */
void qoo_anim_tick(struct qoo_server *server) {
	if (wl_list_empty(&server->anims)) {
		return;
	}
	uint32_t now = qoo_now_msec(), round = ++server->anim_round;
	struct qoo_anim *anim;
again:
	wl_list_for_each(anim, &server->anims, link) {
		if (anim->ticked == round) {
			continue;
		}
		anim->ticked = round;
		double t = (double)(now - anim->start) / anim->ms;
		if (t >= 1) {
			qoo_anim_finish(anim);
			goto again; // (the list may be another one now)
		}
		anim->step(anim->data, eased(t));
	}
	wl_list_for_each(anim, &server->anims, link) {
		wlr_output_schedule_frame(anim->output->wlr_output);
	}
}

/* (Screens ask for the next step as they draw. Should one stop drawing, what
 * was moving on it still comes to its end.) */
static int anim_overdue(void *data) {
	struct qoo_server *server = data;
	qoo_anim_tick(server);
	if (!wl_list_empty(&server->anims)) {
		wl_event_source_timer_update(server->anim_timer, 40);
	}
	return 0;
}

/* `step` is called with 0 now, and with more and more up to 1 over the next
 * `ms`; then `done`. Only where qoo_anim_can(). */
struct qoo_anim *qoo_anim_start(struct qoo_output *output, int ms,
		qoo_anim_step step, qoo_anim_done done, void *data) {
	struct qoo_server *server = output->server;
	struct qoo_anim *anim = calloc(1, sizeof(*anim));
	anim->server = server;
	anim->output = output;
	anim->start = qoo_now_msec();
	anim->ms = (uint32_t)(ms > 0 ? ms : 1);
	anim->step = step;
	anim->done = done;
	anim->data = data;
	wl_list_insert(server->anims.prev, &anim->link);
	step(data, 0);
	wlr_output_schedule_frame(output->wlr_output);
	wl_event_source_timer_update(server->anim_timer, ms + 40);
	return anim;
}

/* Is something still on its way on this screen? */
bool qoo_anim_busy(struct qoo_output *output) {
	struct qoo_anim *anim;
	wl_list_for_each(anim, &output->server->anims, link) {
		if (anim->output == output) {
			return true;
		}
	}
	return false;
}

/* Everything on this screen (or on every one) is where it belongs, now. */
void qoo_anim_settle(struct qoo_server *server, struct qoo_output *output) {
	struct qoo_anim *anim;
again:
	wl_list_for_each(anim, &server->anims, link) {
		if (!output || anim->output == output) {
			qoo_anim_finish(anim);
			goto again;
		}
	}
	if (output && output->slide) {
		qoo_slide_drop(output); // (one held by somebody's fingers)
	}
}

/* ---- pictures in the scene, cut off at the edge of a screen --------------- */

/* Show a picture at (x0, y0)-(x1, y1), as much of it as is inside `clip`:
 * one that leaves its screen does not turn up on the one beside it. */
static void place_buffer(struct wlr_scene_buffer *node, const struct wlr_fbox *src,
		bool turned, double x0, double y0, double x1, double y1, float alpha,
		const struct wlr_box *clip) {
	int l = (int)round(x0), t = (int)round(y0);
	int r = (int)round(x1), b = (int)round(y1);
	int w = r - l, h = b - t;
	int cl = l, ct = t, cr = r, cb = b;
	if (clip) {
		if (cl < clip->x) cl = clip->x;
		if (ct < clip->y) ct = clip->y;
		if (cr > clip->x + clip->width) cr = clip->x + clip->width;
		if (cb > clip->y + clip->height) cb = clip->y + clip->height;
	}
	bool seen = w > 0 && h > 0 && cr > cl && cb > ct && alpha > 0.004f;
	if (seen && turned && (cl != l || ct != t || cr != r || cb != b)) {
		seen = false; // (a picture the app gives sideways: not worth the sums)
	}
	wlr_scene_node_set_enabled(&node->node, seen);
	if (!seen) {
		return;
	}
	struct wlr_fbox part = *src;
	part.x += src->width * (cl - l) / w;
	part.y += src->height * (ct - t) / h;
	part.width = src->width * (cr - cl) / w;
	part.height = src->height * (cb - ct) / h;
	wlr_scene_buffer_set_source_box(node, &part);
	wlr_scene_buffer_set_dest_size(node, cr - cl, cb - ct);
	wlr_scene_buffer_set_opacity(node, alpha);
	wlr_scene_node_set_position(&node->node, cl, ct);
}

/* A picture of qoo's own. Takes `buffer` over. */
void qoo_piece_set(struct qoo_piece *piece, struct wlr_scene_tree *parent,
		struct wlr_buffer *buffer) {
	if (!piece->node) {
		piece->node = wlr_scene_buffer_create(parent, NULL);
	}
	if (!buffer) {
		piece->w = piece->h = 0;
		wlr_scene_buffer_set_buffer(piece->node, NULL);
		return;
	}
	piece->src = (struct wlr_fbox){0, 0, buffer->width, buffer->height};
	qoo_buffer_size(buffer, &piece->w, &piece->h);
	wlr_scene_buffer_set_buffer(piece->node, buffer);
	wlr_buffer_drop(buffer);
}

void qoo_piece_place(struct qoo_piece *piece, double x, double y, double scale,
		float alpha, const struct wlr_box *clip) {
	if (piece->node) {
		place_buffer(piece->node, &piece->src, false, x, y, x + piece->w * scale,
			y + piece->h * scale, alpha, clip);
	}
}

void qoo_piece_drop(struct qoo_piece *piece) {
	if (piece->node) {
		wlr_scene_node_destroy(&piece->node->node);
		piece->node = NULL;
	}
}

/* ---- copies --------------------------------------------------------------- */

struct mirror_item {
	struct wlr_scene_node *node;
	int x, y, w, h; // from the corner of what is copied
	struct wlr_fbox src;
	float color[4];
	bool turned, opaque;
	struct qoo_part is;        // what it is of a window's frame
	struct wlr_buffer *buffer; // what was copied, only to be compared
	struct wlr_buffer *fine; // what is shown for it: held on to, or NULL (the same)
	uint32_t seq; // and as of which commit
};

struct qoo_mirror {
	struct wlr_scene_tree *tree;
	uint64_t shape; // of what is copied, by which it can be kept
	double scale;   // so many points there are where it is shown to one of what is copied
	enum qoo_copy what;
	struct mirror_item *items;
	int n, room;
	bool partial;   // something is not in it, for want of memory
};

/* How often an app has drawn that; or which of qoo's own pictures it is. */
static uint32_t commit_of(struct wlr_scene_buffer *buffer) {
	struct wlr_scene_surface *surface = wlr_scene_surface_try_from_buffer(buffer);
	return surface ? surface->surface->current.seq : qoo_buffer_number(buffer->buffer);
}

/* Which part of a picture is shown: of the finer one there may be of it. */
static struct wlr_fbox part_of(struct wlr_scene_buffer *from, struct wlr_buffer *fine) {
	struct wlr_fbox part = !wlr_fbox_empty(&from->src_box) ? from->src_box :
		(struct wlr_fbox){0, 0, from->buffer->width, from->buffer->height};
	double x = fine ? (double)fine->width / from->buffer->width : 1,
		y = fine ? (double)fine->height / from->buffer->height : 1;
	return (struct wlr_fbox){part.x * x, part.y * y, part.width * x, part.height * y};
}

/* A surface may promise that even a picture with an alpha channel is
 * opaque. Only take that promise for the whole picture, so a scaled edge
 * cannot pick up a transparent neighbour just outside it. */
static bool opaque_surface(struct wlr_scene_buffer *from) {
	if (from->WLR_PRIVATE.buffer_is_opaque || !wlr_scene_surface_try_from_buffer(from) ||
			from->transform != WL_OUTPUT_TRANSFORM_NORMAL ||
			from->dst_width <= 0 || from->dst_height <= 0) {
		return false;
	}
	struct wlr_fbox src = part_of(from, NULL);
	pixman_box32_t all = {0, 0, from->dst_width, from->dst_height};
	return src.x == 0 && src.y == 0 && src.width == from->buffer->width &&
		src.height == from->buffer->height &&
		pixman_region32_contains_rectangle(&from->opaque_region, &all) == PIXMAN_REGION_IN;
}

/* What a leaf is of a window's frame: nothing (a plain surface), if it is not of one. */
static struct qoo_part part_is(struct wlr_scene_node *node) {
	return node->data ? *(const struct qoo_part *)node->data : (struct qoo_part){0};
}

/* Is it something that is not wanted in this copy? */
static bool left_out(const struct qoo_mirror *mirror, struct wlr_scene_node *node) {
	enum qoo_part_kind kind = part_is(node).kind;
	return (kind == QOO_PART_SHADE && mirror->what != QOO_COPY_ALL) ||
		((kind == QOO_PART_CORNER || kind == QOO_PART_MARKS) && mirror->what == QOO_COPY_APP);
}

/* On close, descend into the surface trees just disabled by unmap.
 * A disabled buffer inside one was already invisible (e.g. a subsurface
 * wholly outside the window geometry). Keep it out of the copy. */
static void mirror_add(struct qoo_mirror *mirror, struct wlr_scene_node *node,
		int x, int y, struct wlr_scene_node *gone) {
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_tree *tree = wlr_scene_tree_from_node(node);
		struct wlr_scene_node *child;
		wl_list_for_each(child, &tree->children, link) {
			if (child->enabled || (child->type == WLR_SCENE_NODE_TREE &&
					(child == gone || node == gone))) {
				mirror_add(mirror, child, x + child->x, y + child->y,
					node == gone ? child : gone);
			}
		}
		return;
	}
	if (left_out(mirror, node)) {
		return;
	}
	struct mirror_item item = {.x = x, .y = y, .is = part_is(node)};
	if (node->type == WLR_SCENE_NODE_RECT) {
		struct wlr_scene_rect *rect = wlr_scene_rect_from_node(node);
		if (rect->width <= 0 || rect->height <= 0) {
			return;
		}
		item.w = rect->width;
		item.h = rect->height;
		/* (A window's frame says what colour it is meant to be, for when it
		 * is hidden behind its copy.) */
		memcpy(item.color, item.is.color ? item.is.color : rect->color, sizeof(item.color));
		item.node = &wlr_scene_rect_create(mirror->tree, item.w, item.h,
			item.color)->node;
	} else {
		struct wlr_scene_buffer *from = wlr_scene_buffer_from_node(node);
		if (!from->buffer) {
			return;
		}
		item.turned = from->transform != WL_OUTPUT_TRANSFORM_NORMAL;
		bool side = from->transform & WL_OUTPUT_TRANSFORM_90;
		item.w = from->dst_width > 0 ? from->dst_width :
			side ? from->buffer->height : from->buffer->width;
		item.h = from->dst_height > 0 ? from->dst_height :
			side ? from->buffer->width : from->buffer->height;
		struct wlr_buffer *fine = qoo_buffer_fine(from->buffer, mirror->scale);
		item.src = part_of(from, fine);
		struct wlr_scene_buffer *copy =
			wlr_scene_buffer_create(mirror->tree, fine ? fine : from->buffer);
		if (!copy) {
			wlr_buffer_unlock(fine);
			mirror->partial = true;
			return;
		}
		item.fine = fine;
		item.opaque = opaque_surface(from);
		wlr_scene_buffer_set_transform(copy, from->transform);
		item.node = &copy->node;
		item.buffer = from->buffer;
		item.seq = commit_of(from);
	}
	if (mirror->n == mirror->room) {
		mirror->room = mirror->room ? mirror->room * 2 : 16;
		mirror->items = realloc(mirror->items,
			(size_t)mirror->room * sizeof(*mirror->items));
	}
	mirror->items[mirror->n++] = item;
}

/* A copy of a node and what is in it, as it is now. Nothing shows until it
 * is placed. */
static struct qoo_mirror *mirror_create(struct wlr_scene_tree *parent,
		struct wlr_scene_node *of, struct wlr_scene_node *gone, double scale,
		enum qoo_copy what) {
	struct qoo_mirror *mirror = calloc(1, sizeof(*mirror));
	mirror->scale = scale;
	mirror->what = what;
	mirror->tree = wlr_scene_tree_create(parent);
	/* Its pieces are born at (0, 0). Keep them out of the scene until
	 * they are placed, or that corner is repainted and sent as well. */
	wlr_scene_node_set_enabled(&mirror->tree->node, false);
	mirror_add(mirror, of, 0, 0, gone);
	return mirror;
}

struct qoo_mirror *qoo_mirror_create(struct wlr_scene_tree *parent,
		struct wlr_scene_node *of, enum qoo_copy what) {
	return mirror_create(parent, of, NULL, 1, what);
}

void qoo_mirror_destroy(struct qoo_mirror *mirror) {
	if (mirror) {
		wlr_scene_node_destroy(&mirror->tree->node);
		for (int i = 0; i < mirror->n; i++) {
			wlr_buffer_unlock(mirror->items[i].fine);
		}
		free(mirror->items);
		free(mirror);
	}
}

#define SMALL 0.5 // less than this, and a frame is a line with square corners

/* One side of a frame, where that is shown: from its outer edge, `outer`, to what is in
 * the window, `inner`, and how much of that is the line in somebody's colour. */
struct band {
	int outer, inner, line;
};

static struct band band_of(double origin, int edge, bool far, double scale, int lining) {
	struct band band = {.outer = (int)round(origin + edge * scale),
		.inner = (int)round(origin + (edge + (far ? -QOO_BORDER : QOO_BORDER)) * scale)};
	int all = abs(band.inner - band.outer), line = (int)round((QOO_BORDER - lining) * scale);
	band.line = scale < SMALL || all <= 1 || line > all ? all : line < 1 ? 1 : line;
	return band;
}

/* A line of a frame, or its lining. False: there is none of it.
 *
 * What is thinner than one unit stays a line, but not at the cost of what is beside it: the
 * first letter of every line in a window that is shown small was behind its frame. It goes
 * outside. (At an edge there is none on that side then, and all of what is in the window.) */
static bool edge_place(struct wlr_box *box, const struct mirror_item *item, double x,
		double y, double sx, double sy) {
	const struct qoo_part *is = &item->is;
	bool flat = is->side < 2, far = is->side & 1, lining = is->kind == QOO_PART_LINING;
	double origin = flat ? y : x, scale = flat ? sy : sx;
	int first = flat ? item->y : item->x, thick = flat ? item->h : item->w;
	int beyond = lining ? QOO_BORDER - is->lining : 0;
	struct band band = band_of(origin, far ? first + thick + beyond : first - beyond, far,
		scale, is->lining);
	int at, size;
	if (lining) {
		size = abs(band.inner - band.outer) - band.line;
		at = far ? band.inner : band.outer + band.line;
	} else if (band.inner == band.outer) {
		size = 1;
		at = far ? band.inner : band.inner - 1;
	} else {
		size = band.line;
		at = far ? band.outer - size : band.outer;
	}
	/* And along it: to where the pictures of the corners are, if those are shown; or right
	 * into the corner. (The ones from side to side have that.) */
	origin = flat ? x : y;
	scale = flat ? sx : sy;
	int from = flat ? item->x : item->y, to = from + (flat ? item->w : item->h);
	int start = (int)round(origin + from * scale), end = (int)round(origin + to * scale);
	int least = flat ? 0 : QOO_BORDER;
	for (int i = 0; i < 2 && !lining; i++) {
		if (is->cut[i] < 0 || (is->cut[i] > least && scale >= SMALL)) {
			continue;
		}
		struct band other = band_of(origin, i ? to + is->cut[1] : from - is->cut[0], i, scale,
			is->lining);
		int out = flat ? (other.inner == other.outer ? -1 : 0) : other.line;
		if (i) {
			end = other.outer - out;
		} else {
			start = other.outer + out;
		}
	}
	*box = flat ? (struct wlr_box){start, at, end - start, size} :
		(struct wlr_box){at, start, size, end - start};
	return size > 0 && end > start;
}

/* Put it with its corner at (x, y), so many times as big, as solid as
 * `alpha`, and only as far as the edges of `clip`. */
void qoo_mirror_place(struct qoo_mirror *mirror, double x, double y, double sx,
		double sy, float alpha, const struct wlr_box *clip) {
	for (int i = 0; i < mirror->n; i++) {
		struct mirror_item *item = &mirror->items[i];
		double x0 = x + item->x * sx, y0 = y + item->y * sy;
		double x1 = x + (item->x + item->w) * sx, y1 = y + (item->y + item->h) * sy;
		if (item->node->type == WLR_SCENE_NODE_BUFFER) {
			struct wlr_scene_buffer *copy = wlr_scene_buffer_from_node(item->node);
			bool square = item->is.kind == QOO_PART_CORNER && !item->is.under &&
				fmin(sx, sy) < SMALL;
			place_buffer(copy, &item->src, item->turned, x0, y0, x1, y1, square ? 0 : alpha, clip);
			if (item->opaque && copy->node.enabled) {
				/* All but its rim: enlarged, the outer half of the app's last
				 * pixel fades into what is behind, which has to be drawn there. */
				int rim = (int)ceil(fmax((x1 - x0) / item->src.width,
					(y1 - y0) / item->src.height) / 2);
				int w = copy->dst_width - 2 * rim, h = copy->dst_height - 2 * rim;
				pixman_region32_t inner;
				pixman_region32_init_rect(&inner, rim, rim, w > 0 ? w : 0, h > 0 ? h : 0);
				wlr_scene_buffer_set_opaque_region(copy, &inner);
				pixman_region32_fini(&inner);
			}
			continue;
		}
		struct wlr_box box = {(int)round(x0), (int)round(y0), 0, 0};
		box.width = (int)round(x1) - box.x;
		box.height = (int)round(y1) - box.y;
		bool seen = item->is.kind == QOO_PART_LINE || item->is.kind == QOO_PART_LINING ?
			edge_place(&box, item, x, y, sx, sy) : box.width > 0 && box.height > 0;
		seen = seen && alpha > 0.004f && (!clip || wlr_box_intersection(&box, &box, clip));
		wlr_scene_node_set_enabled(item->node, seen);
		if (seen) {
			struct wlr_scene_rect *rect = wlr_scene_rect_from_node(item->node);
			float color[4];
			for (int c = 0; c < 4; c++) {
				color[c] = item->color[c] * alpha;
			}
			wlr_scene_rect_set_size(rect, box.width, box.height);
			wlr_scene_rect_set_color(rect, color);
			wlr_scene_node_set_position(item->node, box.x, box.y);
		}
	}
	wlr_scene_node_set_enabled(&mirror->tree->node, true);
}

void qoo_mirror_raise(struct qoo_mirror *mirror) {
	wlr_scene_node_raise_to_top(&mirror->tree->node);
}

static uint64_t mix(uint64_t sum, uint64_t with) {
	return (sum ^ with) * 0x100000001b3u;
}

/* Which surface that is a picture of: another one may be in the same place in
 * memory, as big as that was, and have drawn as often. */
static uint64_t surface_of(struct wlr_scene_buffer *buffer) {
	struct wlr_scene_surface *surface = wlr_scene_surface_try_from_buffer(buffer);
	return surface ? qoo_surface_number(surface->surface) : 0;
}

/* `drawn`: also by what is drawn in it. Without, only by what there is, where, and
 * how big: then a copy can stay, and have the new pictures put into it. */
static uint64_t mirror_sum(struct wlr_scene_node *node, uint64_t sum, bool drawn) {
	sum = mix(mix(sum, (uint64_t)(uint32_t)node->x << 32 | (uint32_t)node->y),
		(uintptr_t)node);
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_node *child;
		wl_list_for_each(child, &wlr_scene_tree_from_node(node)->children, link) {
			if (child->enabled) {
				sum = mirror_sum(child, sum, drawn);
			}
		}
	} else if (node->type == WLR_SCENE_NODE_RECT) {
		struct wlr_scene_rect *rect = wlr_scene_rect_from_node(node);
		uint32_t color[4];
		const struct qoo_part is = part_is(node);
		memcpy(color, is.color ? is.color : rect->color, sizeof(color));
		sum = mix(sum, (uint64_t)(uint32_t)is.cut[0] << 32 | (uint32_t)is.cut[1]);
		sum = mix(sum, (uint64_t)(uint32_t)rect->width << 32 | (uint32_t)rect->height);
		sum = mix(mix(sum, color[0] ^ (uint64_t)color[1] << 32), color[2] ^ color[3]);
	} else {
		struct wlr_scene_buffer *buffer = wlr_scene_buffer_from_node(node);
		sum = mix(mix(sum, surface_of(buffer)), (uint64_t)(uint32_t)buffer->dst_width << 32 |
			(uint32_t)buffer->dst_height);
		if (drawn) {
			sum = mix(mix(sum, (uintptr_t)buffer->buffer), commit_of(buffer));
		} else if (buffer->buffer) {
			/* (One that can be seen through, after one that cannot: the scene
			 * would not draw what is behind it.) */
			sum = mix(sum, (uint64_t)(uint32_t)buffer->buffer->width << 32 |
				(uint32_t)buffer->buffer->height);
			sum = mix(sum, (uint64_t)buffer->transform << 2 |
				(uint64_t)opaque_surface(buffer) << 1 | buffer->WLR_PRIVATE.buffer_is_opaque);
			double src[4] = {buffer->src_box.x, buffer->src_box.y,
				buffer->src_box.width, buffer->src_box.height};
			for (int i = 0; i < 4; i++) {
				sum = mix(sum, (uint64_t)(int64_t)(src[i] * 256));
			}
		} else {
			sum = mix(sum, 1);
		}
	}
	return sum;
}

/* A number that is another one as soon as a copy made now would look
 * different from one made before. */
uint64_t qoo_mirror_sum(struct wlr_scene_node *node, uint64_t sum) {
	return mirror_sum(node, sum, true);
}

/* Another picture for a copy, of the same size, that is new in `drawn` or (NULL)
 * anywhere. Made bigger or smaller, a point has something of those beside it, also
 * of one that is cut off. And the scene goes by whole points of what is shown:
 * where that begins or ends within one, there is a line along the edge that it
 * leaves out. */
static void picture_put(struct wlr_scene_buffer *copy, struct wlr_buffer *buffer,
		pixman_region32_t *drawn) {
	const struct wlr_fbox *src = &copy->src_box;
	int x = (int)src->x, y = (int)src->y, w = (int)src->width, h = (int)src->height;
	bool within = x != src->x || y != src->y || w != src->width || h != src->height;
	if (drawn && (within || w != copy->dst_width || h != copy->dst_height)) {
		wlr_region_expand(drawn, drawn, 1);
	}
	if (within && copy->node.enabled) {
		struct pixman_box32 all = {x, y, (int)ceil(src->x + src->width),
			(int)ceil(src->y + src->height)};
		struct pixman_box32 sides[2] = {{x + w, all.y1, all.x2, all.y2},
			{all.x1, y + h, all.x2, all.y2}};
		bool edge = !drawn || copy->transform != WL_OUTPUT_TRANSFORM_NORMAL;
		for (int i = 0; i < 2 && !edge; i++) {
			edge = sides[i].x2 > sides[i].x1 && sides[i].y2 > sides[i].y1 &&
				pixman_region32_contains_rectangle(drawn, &sides[i]) != PIXMAN_REGION_OUT;
		}
		if (edge) {
			wlr_scene_buffer_set_buffer(copy, NULL); // (then all of it is new)
			drawn = NULL;
		}
	}
	wlr_scene_buffer_set_buffer_with_damage(copy, buffer, drawn);
}

/* What was drawn since, put into a copy of the same shape: only that is painted
 * and sent anew. (In the order of mirror_add.) */
static void mirror_follow(struct qoo_mirror *mirror, struct wlr_scene_node *node, int *at) {
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_node *child;
		wl_list_for_each(child, &wlr_scene_tree_from_node(node)->children, link) {
			if (child->enabled) {
				mirror_follow(mirror, child, at);
			}
		}
		return;
	} else if (left_out(mirror, node)) {
		return;
	} else if (node->type == WLR_SCENE_NODE_RECT) {
		struct wlr_scene_rect *rect = wlr_scene_rect_from_node(node);
		*at += rect->width > 0 && rect->height > 0;
		return;
	}
	struct wlr_scene_buffer *from = wlr_scene_buffer_from_node(node);
	if (!from->buffer) {
		return;
	}
	struct mirror_item *item = &mirror->items[(*at)++];
	uint32_t seq = commit_of(from);
	struct wlr_buffer *fine = qoo_buffer_fine(from->buffer, mirror->scale);
	if (item->buffer == from->buffer && item->seq == seq && item->fine == fine) {
		wlr_buffer_unlock(fine);
		return;
	}
	if (fine || item->fine) { // (one of qoo's own: small, and all of it is new)
		struct wlr_scene_buffer *copy = wlr_scene_buffer_from_node(item->node);
		item->src = part_of(from, fine);
		wlr_scene_buffer_set_buffer(copy, NULL);
		wlr_scene_buffer_set_source_box(copy, &item->src); // (until it is placed)
		wlr_scene_buffer_set_buffer(copy, fine ? fine : from->buffer);
		wlr_buffer_unlock(item->fine);
		item->fine = fine;
		item->buffer = from->buffer;
		item->seq = seq;
		return;
	}
	struct wlr_scene_surface *surface = wlr_scene_surface_try_from_buffer(from);
	pixman_region32_t drawn;
	pixman_region32_init(&drawn);
	bool known = surface && qoo_surface_drawn(surface->surface, item->seq, &drawn);
	picture_put(wlr_scene_buffer_from_node(item->node), from->buffer,
		known ? &drawn : NULL);
	pixman_region32_fini(&drawn);
	item->buffer = from->buffer;
	item->seq = seq;
}

/* A copy of what is in a tree, up to date: the one there was, if it can be. It is to
 * be placed after this, and there are so many points for one of what it is of. */
struct qoo_mirror *qoo_mirror_keep(struct qoo_mirror *was, struct wlr_scene_tree *parent,
		struct wlr_scene_node *of, double scale, enum qoo_copy what) {
	uint64_t shape = 0xcbf29ce484222325u;
	struct wlr_scene_node *node;
	wl_list_for_each(node, &wlr_scene_tree_from_node(of)->children, link) {
		if (node->enabled) {
			shape = mirror_sum(node, shape, false);
		}
	}
	if (was && was->shape == shape && !was->partial) {
		int at = 0;
		was->scale = scale;
		mirror_follow(was, of, &at);
		return was;
	}
	/* (In this order: whoever asks sees by its address that it is another one.) */
	struct qoo_mirror *mirror = mirror_create(parent, of, NULL, scale, what);
	mirror->shape = shape;
	qoo_mirror_destroy(was);
	return mirror;
}

/* ---- a window that opens, closes or changes place ------------------------- */

enum effect_kind {
	EFFECT_OPEN,
	EFFECT_CLOSE,
	EFFECT_TUCK,    // minimized: down into its button in the panel
	EFFECT_UNTUCK,
	EFFECT_RESHAPE, // maximized, tiled, full screen, or back
};

struct qoo_effect {
	struct wl_list link;
	struct qoo_server *server;
	struct qoo_output *output;
	struct qoo_toplevel *toplevel; // NULL once it has gone
	enum effect_kind kind;
	struct qoo_mirror *mirror;
	struct wlr_box frame; // of the window, when it was copied
	struct qoo_mirror *before; // the way it was, if it is changing shape
	struct wlr_box before_frame;
	struct wlr_box from, to;
	bool hides; // the window itself is not seen until this is over
	struct qoo_anim *anim;
};

static void effect_free(struct qoo_effect *effect) {
	if (effect->hides && effect->toplevel) {
		qoo_toplevel_hide(effect->toplevel, false);
	}
	qoo_anim_cancel(effect->anim);
	qoo_mirror_destroy(effect->mirror);
	qoo_mirror_destroy(effect->before);
	wl_list_remove(&effect->link);
	free(effect);
}

/* No more of what a window was in the middle of. */
void qoo_effect_drop(struct qoo_toplevel *toplevel) {
	struct qoo_effect *effect, *tmp;
	wl_list_for_each_safe(effect, tmp, &toplevel->server->effects, link) {
		if (effect->toplevel == toplevel) {
			effect_free(effect);
		}
	}
}

static double between(double a, double b, double t) {
	return a + (b - a) * t;
}

static void effect_step(void *data, double t) {
	struct qoo_effect *effect = data;
	if (effect->hides && effect->toplevel) {
		/* (The app goes on drawing meanwhile, and that is seen; each time it
		 * does, it has to be hidden again.) */
		qoo_toplevel_hide(effect->toplevel, true);
		qoo_mirror_destroy(effect->mirror);
		effect->mirror = qoo_mirror_create(effect->server->layer_stage,
			&effect->toplevel->tree->node, QOO_COPY_ALL);
		qoo_toplevel_frame_box(effect->toplevel, &effect->frame);
		if (effect->kind == EFFECT_OPEN || effect->kind == EFFECT_UNTUCK) {
			effect->to = effect->frame;
		}
	}
	float alpha = effect->kind == EFFECT_OPEN ? t :
		effect->kind == EFFECT_CLOSE ? 1 - t :
		effect->kind == EFFECT_TUCK ? 1 - 0.85 * t * t :
		effect->kind == EFFECT_UNTUCK ? 1 - 0.85 * (1 - t) * (1 - t) :
		t < 0.75 ? t / 0.75 : 1;
	double x = between(effect->from.x, effect->to.x, t);
	double y = between(effect->from.y, effect->to.y, t);
	double w = between(effect->from.width, effect->to.width, t);
	double h = between(effect->from.height, effect->to.height, t);
	if (effect->before) {
		/* The way it was turns into the way it is, over it, in one frame
		 * that grows or shrinks. */
		qoo_mirror_place(effect->before, x, y,
			effect->before_frame.width > 0 ? w / effect->before_frame.width : 1,
			effect->before_frame.height > 0 ? h / effect->before_frame.height : 1,
			alpha < 1 ? 1 : 0, &effect->output->box);
	}
	qoo_mirror_place(effect->mirror, x, y,
		effect->frame.width > 0 ? w / effect->frame.width : 1,
		effect->frame.height > 0 ? h / effect->frame.height : 1, alpha,
		&effect->output->box);
}

static void effect_done(void *data) {
	struct qoo_effect *effect = data;
	effect->anim = NULL;
	effect_free(effect);
}

/* Would its copy, which goes in front of everything, be seen where the
 * window itself is not? */
static bool in_front(struct qoo_toplevel *toplevel) {
	struct wlr_box frame, other_frame, both;
	qoo_toplevel_frame_box(toplevel, &frame);
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		if (other == toplevel) {
			return true;
		}
		qoo_toplevel_frame_box(other, &other_frame);
		if (other->output == toplevel->output && qoo_toplevel_showing(other) &&
				wlr_box_intersection(&both, &frame, &other_frame)) {
			return false;
		}
	}
	return true;
}

static struct wlr_box shrunk(struct wlr_box box, double by) {
	int dx = (int)(box.width * by / 2), dy = (int)(box.height * by / 2);
	return (struct wlr_box){box.x + dx, box.y + dy, box.width - 2 * dx,
		box.height - 2 * dy};
}

/* A copy of a window as it is, ready to go; or NULL, if it stays put. Any
 * other thing it was in the middle of is over. */
static struct qoo_effect *effect_new(struct qoo_toplevel *toplevel,
		enum effect_kind kind) {
	struct qoo_output *output = toplevel->output;
	qoo_effect_drop(toplevel);
	if (!qoo_anim_can(output) || output->overview || output->slide ||
			(qoo_plane_copying(output) && !toplevel->sticky) ||
			!qoo_toplevel_on_current(toplevel) || !in_front(toplevel)) {
		return NULL;
	}
	struct qoo_effect *effect = calloc(1, sizeof(*effect));
	effect->server = toplevel->server;
	effect->output = output;
	effect->toplevel = toplevel;
	effect->kind = kind;
	qoo_toplevel_frame_box(toplevel, &effect->frame);
	effect->from = effect->to = effect->frame;
	effect->mirror = mirror_create(effect->server->layer_stage,
		&toplevel->tree->node, kind == EFFECT_CLOSE ? &toplevel->surface_tree->node : NULL, 1,
		QOO_COPY_ALL);
	wl_list_insert(&effect->server->effects, &effect->link);
	return effect;
}

static void effect_go(struct qoo_effect *effect, int ms, bool hides) {
	if (hides) {
		effect->hides = true;
		qoo_toplevel_hide(effect->toplevel, true);
	}
	effect->anim = qoo_anim_start(effect->output, ms, effect_step, effect_done,
		effect);
}

/* It has just appeared. */
void qoo_effect_open(struct qoo_toplevel *toplevel) {
	struct qoo_effect *effect = effect_new(toplevel, EFFECT_OPEN);
	if (effect) {
		effect->from = shrunk(effect->frame, 0.08);
		effect_go(effect, OPEN_MS, true);
	}
}

/* It is about to go. */
void qoo_effect_close(struct qoo_toplevel *toplevel) {
	qoo_overview_unmap(toplevel);
	struct qoo_effect *effect = !toplevel->minimized ?
		effect_new(toplevel, EFFECT_CLOSE) : NULL;
	if (effect) {
		effect->toplevel = NULL;
		effect->to = shrunk(effect->frame, 0.06);
		effect_go(effect, CLOSE_MS, false);
	} else {
		qoo_effect_drop(toplevel);
	}
}

/* It has been put in the panel, or taken out again. */
void qoo_effect_tuck(struct qoo_toplevel *toplevel, bool away) {
	struct wlr_box button;
	struct qoo_effect *effect = effect_new(toplevel,
		away ? EFFECT_TUCK : EFFECT_UNTUCK);
	if (!effect) {
		return;
	}
	if (!qoo_panel_button_box(toplevel, &button)) {
		struct wlr_box *box = &effect->output->box;
		button = (struct wlr_box){box->x + box->width / 2 - 60, box->y, 120, 20};
	}
	if (away) {
		effect->to = button;
	} else {
		effect->from = button;
	}
	effect_go(effect, TUCK_MS, !away);
}

/* It is going to be somewhere else, or another size: call this before, and
 * the other one after. */
void qoo_effect_reshape(struct qoo_toplevel *toplevel) {
	if (qoo_toplevel_showing(toplevel)) {
		effect_new(toplevel, EFFECT_RESHAPE);
	}
}

void qoo_effect_reshape_to(struct qoo_toplevel *toplevel, const struct wlr_box *box) {
	/* (If it is still there: what was done in between, such as switching
	 * desktops, can have put an end to it.) */
	struct qoo_effect *each, *effect = NULL;
	wl_list_for_each(each, &toplevel->server->effects, link) {
		if (each->toplevel == toplevel && each->kind == EFFECT_RESHAPE && !each->anim) {
			effect = each;
		}
	}
	if (effect) {
		effect->to = *box;
		effect->before = effect->mirror;
		effect->before_frame = effect->frame;
		effect->mirror = NULL; // (made anew at every step)
		effect_go(effect, RESHAPE_MS, true);
	}
}

/* ---- something of qoo's own that comes up --------------------------------- */

struct fade {
	struct wlr_scene_buffer *node;
	struct wl_listener destroy;
	struct qoo_anim *anim;
};

static void fade_step(void *data, double t) {
	struct fade *fade = data;
	wlr_scene_buffer_set_opacity(fade->node, 0.2f + 0.8f * (float)t);
}

static void fade_done(void *data) {
	struct fade *fade = data;
	wl_list_remove(&fade->destroy.link);
	free(fade);
}

static void fade_node_destroy(struct wl_listener *listener, void *data) {
	struct fade *fade = wl_container_of(listener, fade, destroy);
	qoo_anim_cancel(fade->anim);
	fade_done(fade);
}

void qoo_fade_in(struct qoo_output *output, struct wlr_scene_buffer *node) {
	if (!qoo_anim_can(output)) {
		return;
	}
	struct fade *fade = calloc(1, sizeof(*fade));
	fade->node = node;
	fade->destroy.notify = fade_node_destroy;
	wl_signal_add(&node->node.events.destroy, &fade->destroy);
	fade->anim = qoo_anim_start(output, FADE_MS, fade_step, fade_done, fade);
}

/* ---- a screen that turns to another desktop -------------------------------- */

struct slide_item {
	struct qoo_mirror *mirror;
	double x, y, scale;
	int at;     // -1: from the desktop on the left, 1: on the right
	bool still; // (on every desktop, or behind them all)
};

struct qoo_slide {
	struct qoo_output *output;
	struct wlr_scene_tree *tree;
	struct slide_item *items;
	int n;
	double pos, from, to;
	bool held; // by somebody's fingers
	struct qoo_anim *anim;
};

/* What is behind the windows of a screen: its background, brought in front
 * of them, and copies of what other programs draw there. */
void qoo_stage_backdrop(struct qoo_output *output, struct wlr_scene_tree *tree) {
	if (output->wallpaper) {
		wlr_scene_node_reparent(&output->wallpaper->node, tree);
	}
}

void qoo_stage_backdrop_back(struct qoo_output *output) {
	if (output->wallpaper) {
		wlr_scene_node_reparent(&output->wallpaper->node, output->server->layer_bg);
	}
}

static void slide_add(struct qoo_slide *slide, struct wlr_scene_node *of, double x,
		double y, double scale, int at, bool still) {
	slide->items = realloc(slide->items,
		(size_t)(slide->n + 1) * sizeof(*slide->items));
	slide->items[slide->n++] = (struct slide_item){
		.mirror = qoo_mirror_create(slide->tree, of, QOO_COPY_ALL), .x = x, .y = y,
		.scale = scale, .at = at, .still = still,
	};
}

static void slide_place(struct qoo_slide *slide) {
	struct wlr_box *box = &slide->output->box;
	for (int i = 0; i < slide->n; i++) {
		struct slide_item *item = &slide->items[i];
		double off = item->still ? 0 : (item->at - slide->pos) * box->width;
		qoo_mirror_place(item->mirror, item->x + off, item->y, item->scale,
			item->scale, 1, box);
	}
}

/* `desktops`: the ones to the left, in the middle and to the right (or -1). */
static struct qoo_slide *slide_new(struct qoo_output *output, const int desktops[3]) {
	struct qoo_server *server = output->server;
	struct qoo_slide *slide = calloc(1, sizeof(*slide));
	slide->output = output;
	slide->tree = wlr_scene_tree_create(server->layer_stage);
	qoo_stage_backdrop(output, slide->tree);
	struct qoo_layer *layer;
	for (int pass = ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND;
			pass <= ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM; pass++) {
		wl_list_for_each_reverse(layer, &server->layers, link) {
			if (layer->output == output && layer->mapped && !layer->put_away &&
					(int)layer->layer_surface->current.layer == pass) {
				struct wlr_scene_node *node = &layer->scene->tree->node;
				slide_add(slide, node, node->x, node->y, 1, 0, true);
			}
		}
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		if (toplevel->output != output || !toplevel->mapped || toplevel->minimized) {
			continue;
		}
		for (int i = 0; i < 3; i++) {
			if (toplevel->sticky ? i == 1 : toplevel->desktop == desktops[i]) {
				struct wlr_box frame;
				struct qoo_map map = {0, 0, 1};
				qoo_toplevel_frame_box(toplevel, &frame);
				if (qoo_toplevel_on_plane(toplevel)) {
					qoo_plane_map(output, toplevel->desktop, &map);
				}
				slide_add(slide, &toplevel->tree->node, map.x + frame.x * map.zoom,
					map.y + frame.y * map.zoom, map.zoom, i - 1, toplevel->sticky);
			}
		}
	}
	output->slide = slide;
	return slide;
}

void qoo_slide_drop(struct qoo_output *output) {
	struct qoo_slide *slide = output->slide;
	if (!slide) {
		return;
	}
	output->slide = NULL;
	qoo_anim_cancel(slide->anim);
	qoo_stage_backdrop_back(output);
	for (int i = 0; i < slide->n; i++) {
		qoo_mirror_destroy(slide->items[i].mirror);
	}
	wlr_scene_node_destroy(&slide->tree->node);
	free(slide->items);
	free(slide);
	qoo_plane_touch(output); // (what was behind it is to be seen again)
}

static void slide_step(void *data, double t) {
	struct qoo_slide *slide = data;
	slide->pos = between(slide->from, slide->to, t);
	slide_place(slide);
}

static void slide_done(void *data) {
	struct qoo_slide *slide = data;
	slide->anim = NULL;
	qoo_slide_drop(slide->output);
}

static void slide_go(struct qoo_slide *slide, double to) {
	slide->held = false;
	slide->from = slide->pos;
	slide->to = to;
	/* (What is left of the way takes what is left of the time.) */
	double way = fabs(to - slide->pos);
	slide->anim = qoo_anim_start(slide->output, (int)(SLIDE_MS * (0.4 + 0.6 * way)),
		slide_step, slide_done, slide);
}

void qoo_effects_drop_on(struct qoo_output *output) {
	struct qoo_effect *effect, *tmp;
	wl_list_for_each_safe(effect, tmp, &output->server->effects, link) {
		if (effect->output == output) {
			effect_free(effect);
		}
	}
}

/* This screen has just turned from one desktop to another. */
void qoo_slide(struct qoo_output *output, int from, int to) {
	int side = to > from ? 1 : -1;
	struct qoo_slide *slide = output->slide;
	if (output->server->keep_still || !qoo_anim_can(output)) {
		return;
	}
	qoo_effects_drop_on(output);
	if (slide && slide->held) {
		slide_go(slide, side); // (pushed there by hand: on from where it is)
		return;
	}
	double start = 0;
	if (slide) {
		/* Again, before the last turn was over: on from there as well. */
		start = slide->pos - slide->to;
		qoo_slide_drop(output);
	}
	int desktops[3] = {-1, from, -1};
	desktops[side + 1] = to;
	slide = slide_new(output, desktops);
	slide->pos = start < -1 ? -1 : start > 1 ? 1 : start;
	slide_go(slide, side);
}

/* Somebody has it by the fingers: `pos` is how far, from -1 to 1. */
void qoo_slide_hold(struct qoo_output *output, double pos) {
	struct qoo_slide *slide = output->slide;
	if (!qoo_anim_can(output)) {
		return;
	}
	if (!slide || !slide->held) {
		qoo_anim_settle(output->server, output);
		qoo_effects_drop_on(output);
		int d = output->desktop;
		int desktops[3] = {d - 1, d, d + 1 < output->ndesktops ? d + 1 : -1};
		slide = slide_new(output, desktops);
		slide->held = true;
	}
	slide->pos = pos;
	slide_place(slide);
	wlr_output_schedule_frame(output->wlr_output);
}

/* Let go of, and it goes back. */
void qoo_slide_return(struct qoo_output *output) {
	if (output->slide && output->slide->held) {
		slide_go(output->slide, 0);
	}
}

/* ---- comings and goings ---------------------------------------------------- */

/* A screen is going, or is not what it was: nothing is moving on it. */
void qoo_anim_output_gone(struct qoo_output *output) {
	/* The held view or slide is dropped below. Its end event may come later. */
	if (output->swiping) {
		output->swiping->swipe.on = false;
		output->swiping->swipe.output = NULL;
		output->swiping = NULL;
	}
	qoo_panel_tips_drop(output);
	qoo_overview_drop(output);
	qoo_plane_settle(output);
	qoo_anim_settle(output->server, output);
	qoo_effects_drop_on(output);
}

void qoo_anim_init(struct qoo_server *server) {
	wl_list_init(&server->anims);
	wl_list_init(&server->effects);
	server->anim_timer = wl_event_loop_add_timer(server->loop, anim_overdue, server);
}
