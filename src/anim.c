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

/* ---- the clock ----------------------------------------------------------- */

/*
 * One language of movement for all of qoo. There are three lengths of time (enum
 * qoo_pace): quick, for what answers a press right there; short, for what appears or
 * goes; medium, for what is seen to go from one place to another. And three ways to
 * use it (enum qoo_way). All of it is quicker or slower as somebody likes, or off.
 *
 * Who does not like things to move has them come and go in place ("less"), and so has a
 * screen that cannot keep up. One that cannot keep up with that either has none of it,
 * for a while.
 */
struct qoo_anim {
	struct wl_list link;
	struct qoo_server *server;
	struct qoo_output *output;
	uint32_t start, ms;
	uint32_t ticked;
	enum qoo_way way;
	qoo_anim_step step;
	qoo_anim_done done;
	void *data;
};

#define LATE_MS 45       // a picture that comes so long after the last one is late
#define LATE_MOST 4      // so many of them running, and what moves is there at once
#define LATE_TWICE 2     // so often without once keeping up, and there is less of it
#define LATE_FOR_MS 60000 // for so long

/* How long everything takes, to what it takes as a rule: 0 for not at all. */
static double speed(void) {
	const char *setting = getenv("QOO_ANIMATIONS"), *test = getenv("QOO_TEST_SLOWER");
	double slower = test ? atof(test) : 1; // (to look at what is half-way)
	return !setting ? slower : !strcmp(setting, "off") || !strcmp(setting, "0") ? 0 : slower *
		(!strcmp(setting, "fast") ? 0.6 : !strcmp(setting, "relaxed") ? 1.6 : 1);
}

bool qoo_anim_on(void) {
	return speed() > 0;
}

/* How far a screen has fallen behind: 0, 1 (there is less movement on it) or 2 (none). It
 * is tried again after a while, a step at a time. */
static int behind(struct qoo_output *output) {
	int level = output->late.level;
	uint32_t steps = level ? (qoo_now_msec() - output->late.since) / LATE_FOR_MS : 0;
	return steps < (uint32_t)level ? level - (int)steps : 0;
}

/* Is there anything to be gained by moving things on this screen? */
bool qoo_anim_can(struct qoo_output *output) {
	return output && !output->home && qoo_anim_on() && !output->going && !output->server->locked &&
		behind(output) < 2 && qoo_output_enabled(output) && !wlr_box_empty(&output->box);
}

/* Is nothing to travel, or to grow? */
bool qoo_anim_less(struct qoo_output *output) {
	const char *setting = getenv("QOO_MOTION");
	return (setting && !strcmp(setting, "less")) || (output && behind(output) > 0);
}

/* Somebody has said how they want it: however well a screen kept up until now. */
void qoo_anim_again(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		output->late = (struct qoo_late){0};
	}
}

const char *qoo_anim_how(struct qoo_output *output) {
	return !qoo_anim_can(output) ? "none" : qoo_anim_less(output) ? "less" : "full";
}

static struct qoo_anim *anim_on(struct qoo_output *output) {
	struct qoo_anim *anim;
	wl_list_for_each(anim, &output->server->anims, link) {
		if (anim->output == output) {
			return anim;
		}
	}
	return NULL;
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

/* How much of its way it has gone after that much of its time. */
static double eased(enum qoo_way way, double t) {
	double left = 1 - t;
	if (way == QOO_GOES) {
		/* (A spring that does not swing: at once on its way, and soft at both ends.) */
		return (1 - (1 + 6 * t) * exp(-6 * t)) / (1 - 7 * exp(-6));
	}
	return way == QOO_LEAVES ? 1 - left * left : 1 - left * left * left;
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
		anim->step(anim->data, eased(anim->way, t));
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
 * `ms` (one of the paces, or a part of it); then `done`. Only where qoo_anim_can(). */
struct qoo_anim *qoo_anim_go(struct qoo_output *output, double ms, enum qoo_way way,
		qoo_anim_step step, qoo_anim_done done, void *data) {
	struct qoo_server *server = output->server;
	struct qoo_anim *anim = calloc(1, sizeof(*anim));
	ms *= speed() * (way == QOO_LEAVES ? 0.8 : 1); // (nobody waits for what goes)
	anim->server = server;
	anim->output = output;
	anim->start = qoo_now_msec();
	anim->ms = (uint32_t)(ms > 1 ? ms : 1);
	anim->way = way;
	anim->step = step;
	anim->done = done;
	anim->data = data;
	if (!qoo_anim_busy(output)) {
		struct qoo_late *late = &output->late;
		if (late->frames >= 3) { // (it kept up with the last one)
			late->again = 0;
		}
		late->at = 0;
		late->frames = late->of = late->row = 0;
	}
	wl_list_insert(server->anims.prev, &anim->link);
	step(data, 0);
	wlr_output_schedule_frame(output->wlr_output);
	wl_event_source_timer_update(server->anim_timer, (int)anim->ms + 40);
	return anim;
}

/* (As something comes to where it is wanted.) */
struct qoo_anim *qoo_anim_start(struct qoo_output *output, int ms,
		qoo_anim_step step, qoo_anim_done done, void *data) {
	return qoo_anim_go(output, ms, QOO_COMES, step, done, data);
}

/* A screen that draws the next picture: does it keep up with what is moving on it? */
void qoo_anim_frame(struct qoo_output *output) {
	if (wl_list_empty(&output->server->anims)) {
		return;
	}
	struct qoo_late *late = &output->late;
	uint32_t now = qoo_now_msec();
	if (qoo_anim_busy(output)) {
		const char *test = getenv("QOO_LATE_MS"); // (for the tests; 0: never)
		uint32_t limit = test ? (uint32_t)atoi(test) : LATE_MS;
		bool is = limit > 0 && late->at && now - late->at >= limit;
		late->frames += late->at != 0;
		late->of += is;
		late->row = is ? late->row + 1 : 0;
		late->at = now ? now : 1;
		if (late->row >= LATE_MOST || (late->of >= 3 && late->of * 2 > late->frames)) {
			late->frames = 0;
			if (++late->again >= LATE_TWICE) {
				late->again = 0;
				late->level = behind(output) < 2 ? behind(output) + 1 : 2;
				late->since = now;
				wlr_log(WLR_INFO, "%s does not keep up: %s movement on it for a while",
					output->wlr_output->name, late->level < 2 ? "less" : "no");
			}
			struct qoo_anim *anim;
			while ((anim = anim_on(output))) {
				qoo_anim_finish(anim);
			}
		}
	}
	qoo_anim_tick(output->server);
}

/* Is something still on its way on this screen? */
bool qoo_anim_busy(struct qoo_output *output) {
	return anim_on(output) != NULL;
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
	struct wlr_scene_buffer *more[3]; // what is beyond what its app has drawn: beside it,
	                                  // below it, and in the corner between those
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
		((kind == QOO_PART_CORNER || kind == QOO_PART_MARKS || kind == QOO_PART_HANDOFF) &&
			mirror->what == QOO_COPY_APP);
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

/* As far as the picture of an app does not reach, it goes on as it ends: its last column
 * or line, over and over. (That is for a moment, until the app has drawn that too.) */
static void mirror_more(struct qoo_mirror *mirror, const struct mirror_item *item, double x,
		double y, const struct wlr_box *inner, float alpha) {
	int right = (int)round(x + item->w), bottom = (int)round(y + item->h);
	int wide = inner->x + inner->width, high = inner->y + inner->height;
	struct wlr_fbox src = item->src;
	double sx = src.width / item->w, sy = src.height / item->h;
	double last_x = src.x + fmax(0, src.width - 2 * sx), last_y = src.y + fmax(0, src.height - 2 * sy);
	const struct {
		struct wlr_fbox src;
		double x0, y0, x1, y1;
	} part[3] = {
		{{last_x, src.y, sx, src.height}, right, y, wide, bottom},
		{{src.x, last_y, src.width, sy}, x, bottom, right, high},
		{{last_x, last_y, sx, sy}, right, bottom, wide, high},
	};
	for (int i = 0; i < 3; i++) {
		struct wlr_scene_buffer **more = &mirror->more[i];
		bool any = alpha > 0 && !item->turned && part[i].x1 > part[i].x0 && part[i].y1 > part[i].y0;
		if (!*more && any) {
			*more = wlr_scene_buffer_create(mirror->tree, NULL);
			if (*more) wlr_scene_node_lower_to_bottom(&(*more)->node);
		}
		if (*more && any) {
			struct wlr_buffer *buffer = wlr_scene_buffer_from_node(item->node)->buffer;
			if ((*more)->buffer != buffer) {
				wlr_scene_buffer_set_buffer(*more, buffer);
			}
			place_buffer(*more, &part[i].src, false, part[i].x0, part[i].y0, part[i].x1,
				part[i].y1, alpha, inner);
		} else if (*more) {
			wlr_scene_node_set_enabled(&(*more)->node, false);
		}
	}
}

/* Of a window: put there as if it were as large as `box`, with nothing of it made larger
 * or smaller. Its frame goes around that, and what is in it begins where it always does
 * and ends at the frame. `was` is how large it is, `inner` the room for what is in it.
 * Without `framed` there is only that. */
static void mirror_fit(struct qoo_mirror *mirror, const struct wlr_box *was,
		const struct wlr_box *box, const struct wlr_box *inner, bool framed, float alpha,
		const struct wlr_box *clip) {
	int dx = box->width - was->width, dy = box->height - was->height;
	const struct mirror_item *widest = NULL;
	int ends = box->width; // where the title does, at the latest
	for (int i = 0; i < mirror->n; i++) {
		struct mirror_item *item = &mirror->items[i];
		if (item->is.kind == QOO_PART_FACE && item->node->type == WLR_SCENE_NODE_BUFFER &&
				(!widest || item->w * item->h > widest->w * widest->h)) {
			widest = item;
		} else if (item->is.kind == QOO_PART_BUTTONS && item->is.side) {
			ends = item->x + dx;
		}
	}
	struct wlr_box room = *inner;
	bool any = wlr_box_intersection(&room, &room, clip);
	for (int i = 0; i < mirror->n; i++) {
		struct mirror_item *item = &mirror->items[i];
		int x0 = item->x, y0 = item->y, x1 = x0 + item->w, y1 = y0 + item->h;
		const struct qoo_part *is = &item->is;
		if (item->node->type == WLR_SCENE_NODE_BUFFER) {
			struct wlr_scene_buffer *copy = wlr_scene_buffer_from_node(item->node);
			bool app = is->kind == QOO_PART_FACE;
			int right = (is->kind == QOO_PART_CORNER || is->kind == QOO_PART_BUTTONS) &&
				(is->side & 1) ? dx : 0;
			int down = is->kind == QOO_PART_CORNER && (is->side & 2) ? dy : 0;
			struct wlr_box within = *clip;
			if (is->kind == QOO_PART_TITLE) {
				within = (struct wlr_box){box->x, box->y, ends, box->height};
			}
			bool seen = app ? any : framed && wlr_box_intersection(&within, &within, clip);
			place_buffer(copy, &item->src, item->turned, box->x + x0 + right, box->y + y0 + down,
				box->x + x1 + right, box->y + y1 + down, !seen ? 0 : app ? alpha : 1,
				app ? &room : &within);
			if (item->opaque && copy->node.enabled) {
				pixman_region32_t all;
				pixman_region32_init_rect(&all, 0, 0, copy->dst_width, copy->dst_height);
				wlr_scene_buffer_set_opaque_region(copy, &all);
				pixman_region32_fini(&all);
			}
			if (item == widest) {
				mirror_more(mirror, item, box->x + x0, box->y + y0, &room, any ? alpha : 0);
			}
			continue;
		}
		/* (What is beyond the middle goes with the other end; and where one part of a line
		 * goes on as another one, in the same place of all of it.) */
		bool line = is->kind == QOO_PART_LINE;
		x0 = line && is->cut[0] < 0 ? x0 * box->width / was->width : x0 > was->width / 2 ? x0 + dx : x0;
		x1 = line && is->cut[1] < 0 ? x1 * box->width / was->width : x1 > was->width / 2 ? x1 + dx : x1;
		y0 = y0 > was->height / 2 ? y0 + dy : y0;
		y1 = y1 > was->height / 2 ? y1 + dy : y1;
		struct wlr_box at = {box->x + x0, box->y + y0, x1 - x0, y1 - y0};
		bool seen = framed && at.width > 0 && at.height > 0 && wlr_box_intersection(&at, &at, clip);
		wlr_scene_node_set_enabled(item->node, seen);
		if (seen) {
			struct wlr_scene_rect *rect = wlr_scene_rect_from_node(item->node);
			wlr_scene_rect_set_size(rect, at.width, at.height);
			wlr_scene_rect_set_color(rect, item->color);
			wlr_scene_node_set_position(item->node, at.x, at.y);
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

#define LARGE 2500000 // so many points of the screen are not made larger or smaller in time
#define RISE 12       // how far one that large comes up instead

enum effect_kind {
	EFFECT_OPEN,
	EFFECT_CLOSE,
	EFFECT_TUCK,    // minimized: up into its button in the panel
	EFFECT_UNTUCK,
	EFFECT_RESHAPE, // maximized, tiled, full screen, or back
};

struct qoo_effect {
	struct wl_list link;
	struct qoo_server *server;
	struct qoo_output *output;
	struct qoo_toplevel *toplevel; // NULL once it has gone
	enum effect_kind kind;
	bool less;                     // it comes and goes in place
	struct wlr_scene_tree *tree;   // all of it that is seen
	struct qoo_shade_around shade;
	enum qoo_shade shaded;
	int round[4];
	struct qoo_mirror *mirror;
	struct wlr_box frame; // of the window, when it was copied
	struct qoo_mirror *before; // the way it was, if it is changing shape
	struct wlr_box before_frame;
	uint32_t drawn; // since when its app has drawn it the way it is to be (0: not yet)
	struct wlr_box from, to;
	float alpha_from, alpha_to;
	struct wlr_box at; // and where it is by now
	float alpha;
	double gone;       // how much of its way
	double left;       // and what there was of that to go, where it turned back half-way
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
	wlr_scene_node_destroy(&effect->tree->node);
	qoo_shade_forget(&effect->shade);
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

/* What its frame is like now, as far as that is not in the copy. */
static void effect_look(struct qoo_effect *effect) {
	const struct qoo_toplevel *of = effect->toplevel;
	if (of->shade.kind != QOO_SHADE_NONE || !effect->tree->node.enabled) {
		effect->shaded = of->shade.kind; // (one that fills the screen has none once it is there)
	}
	memcpy(effect->round, of->edges.round, sizeof(effect->round));
}

/* One that is changing shape. */
static void reshape_step(struct qoo_effect *effect, double t) {
	struct qoo_toplevel *of = effect->toplevel;
	const struct wlr_box *now = &effect->frame, *was = &effect->before_frame;
	const struct wlr_box *clip = &effect->output->box;
	bool same = now->width == was->width && now->height == was->height;
	if (effect->less) {
		qoo_mirror_place(effect->before, was->x, was->y, 1, 1, 1 - t, clip);
		qoo_mirror_place(effect->mirror, effect->to.x, effect->to.y, 1, 1, t, clip);
		return;
	}
	if (!effect->drawn && (!same || (effect->to.width == was->width &&
			effect->to.height == was->height))) {
		effect->drawn = qoo_now_msec();
		effect->drawn = effect->drawn ? effect->drawn : 1;
	}
	/* The way it was is there until what the app has drawn since has come up in front of
	 * it, and as far as that does not reach. */
	double up = !effect->drawn || same ? 1 :
		fmin(1, (qoo_now_msec() - effect->drawn) / (QOO_QUICK * speed()));
	int b = of->border_w;
	struct wlr_box inner = {effect->at.x + b, effect->at.y + b + of->title_h,
		effect->at.width - 2 * b, effect->at.height - 2 * b - of->title_h};
	bool whole = !effect->drawn || same || (now->width >= effect->at.width &&
		now->height >= effect->at.height);
	mirror_fit(effect->before, was, &effect->at, &inner, false, up < 1 || !whole ? 1 : 0, clip);
	mirror_fit(effect->mirror, now, &effect->at, &inner, true, (float)up, clip);
	if (effect->drawn && !same) {
		for (int i = 0; i < 3; i++) { // (what it was goes on there)
			if (effect->mirror->more[i]) {
				wlr_scene_node_set_enabled(&effect->mirror->more[i]->node, false);
			}
		}
	}
}

static void effect_step(void *data, double t) {
	struct qoo_effect *effect = data;
	if (effect->hides && effect->toplevel) {
		/* (The app goes on drawing meanwhile, and that is seen; each time it
		 * does, it has to be hidden again.) */
		qoo_toplevel_hide(effect->toplevel, true);
		effect->mirror = qoo_mirror_keep(effect->mirror, effect->tree,
			&effect->toplevel->tree->node, 1, QOO_COPY_NEAR);
		qoo_toplevel_frame_box(effect->toplevel, &effect->frame);
		effect_look(effect);
		if (effect->kind != EFFECT_RESHAPE || effect->drawn) {
			effect->to = effect->frame;
		}
	}
	bool away = effect->kind == EFFECT_TUCK, back = effect->kind == EFFECT_UNTUCK;
	effect->gone = effect->left * t;
	effect->alpha = (float)between(effect->alpha_from, effect->alpha_to,
		away ? pow(t, 6) : back ? 1 - pow(1 - t, 6) : t);
	effect->at = (struct wlr_box){
		(int)round(between(effect->from.x, effect->to.x, t)),
		(int)round(between(effect->from.y, effect->to.y, t)),
		(int)round(between(effect->from.width, effect->to.width, t)),
		(int)round(between(effect->from.height, effect->to.height, t))};
	const struct wlr_box *at = &effect->at;
	if (effect->kind == EFFECT_RESHAPE) {
		reshape_step(effect, t);
	} else {
		qoo_mirror_place(effect->mirror, at->x, at->y,
			effect->frame.width > 0 ? (double)at->width / effect->frame.width : 1,
			effect->frame.height > 0 ? (double)at->height / effect->frame.height : 1,
			effect->alpha, &effect->output->box);
	}
	/* (Not around what is small by now: there it would be as large as that.) */
	bool shaded = at->width * 2 > effect->frame.width || effect->kind == EFFECT_RESHAPE;
	const struct wlr_box *screen = &effect->output->box;
	qoo_shade_set(&effect->shade, effect->tree, shaded ? effect->shaded : QOO_SHADE_NONE,
		at->width, at->height, effect->round, &(struct wlr_box){screen->x - at->x,
			screen->y - at->y, screen->width, screen->height});
	if (effect->shade.tree) {
		wlr_scene_node_set_position(&effect->shade.tree->node, at->x, at->y);
		qoo_shade_opacity(&effect->shade, effect->kind != EFFECT_RESHAPE ? effect->alpha :
			effect->less ? (float)t : 1);
	}
	wlr_scene_node_set_enabled(&effect->tree->node, true);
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

/* A copy of a window as it is, ready to go; or NULL, if it stays put. Any other thing it
 * was in the middle of is over; and this begins with it as it was seen just then, so that
 * one can change their mind half-way. */
static struct qoo_effect *effect_new(struct qoo_toplevel *toplevel,
		enum effect_kind kind) {
	struct qoo_output *output = toplevel->output;
	struct qoo_effect *each, turned = {.left = 1};
	bool turns = false;
	wl_list_for_each(each, &toplevel->server->effects, link) {
		if (each->toplevel == toplevel && each->anim && each->output == output) {
			turned = *each;
			turns = true;
		}
	}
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
	effect->less = qoo_anim_less(output);
	effect->left = 1;
	qoo_toplevel_frame_box(toplevel, &effect->frame);
	effect->from = effect->to = effect->frame;
	effect->alpha_from = effect->alpha_to = 1;
	effect->tree = wlr_scene_tree_create(effect->server->layer_stage);
	wlr_scene_node_set_enabled(&effect->tree->node, false);
	effect_look(effect);
	effect->mirror = mirror_create(effect->tree,
		&toplevel->tree->node, kind == EFFECT_CLOSE ? &toplevel->surface_tree->node : NULL, 1,
		QOO_COPY_NEAR);
	wl_list_insert(&effect->server->effects, &effect->link);
	if (turns) {
		effect->from = turned.at;
		effect->alpha_from = turned.alpha;
		effect->left = turned.gone > 0.05 ? turned.gone : 0.05;
	} else if (kind == EFFECT_OPEN || kind == EFFECT_UNTUCK) {
		effect->alpha_from = 0;
	}
	return effect;
}

/* Is it seen to be made larger or smaller? That is the dearest there is: every point of it
 * is worked out anew for each picture. */
static bool grows(struct qoo_effect *effect) {
	double scale = effect->output->wlr_output->scale;
	return !effect->less &&
		effect->frame.width * scale * effect->frame.height * scale <= LARGE;
}

static void effect_go(struct qoo_effect *effect, double ms, enum qoo_way way, bool hides) {
	if (hides) {
		effect->hides = true;
		qoo_toplevel_hide(effect->toplevel, true);
	}
	/* (What is left of the way takes what is left of the time.) */
	effect->anim = qoo_anim_go(effect->output, ms * (0.4 + 0.6 * effect->left), way,
		effect_step, effect_done, effect);
}

/* It has just appeared. */
void qoo_effect_open(struct qoo_toplevel *toplevel) {
	struct qoo_effect *effect = effect_new(toplevel, EFFECT_OPEN);
	if (effect) {
		if (effect->alpha_from > 0) {
			; // (on from where it was)
		} else if (grows(effect)) {
			effect->from = shrunk(effect->frame, 0.08);
		} else if (!effect->less) {
			effect->from.y += RISE;
		}
		effect_go(effect, QOO_SHORT, QOO_COMES, true);
	}
}

/* It is about to go. */
void qoo_effect_close(struct qoo_toplevel *toplevel) {
	qoo_overview_unmap(toplevel);
	struct qoo_effect *effect = !toplevel->minimized ?
		effect_new(toplevel, EFFECT_CLOSE) : NULL;
	if (effect) {
		effect->toplevel = NULL;
		effect->alpha_to = 0;
		effect->left = 1;
		if (grows(effect)) {
			effect->to = shrunk(effect->from, 0.06);
		} else {
			effect->to = effect->from;
		}
		effect_go(effect, QOO_SHORT, QOO_LEAVES, false);
	} else {
		qoo_effect_drop(toplevel);
	}
}

/* As large as its button in the panel is wide, and going up into that (or down). */
static struct wlr_box tucked(struct qoo_effect *effect) {
	const struct wlr_box *screen = &effect->output->box, *frame = &effect->frame;
	struct wlr_box button;
	if (!qoo_panel_button_box(effect->toplevel, &button)) {
		button = (struct wlr_box){screen->x + screen->width / 2 - 60, screen->y, 120, 20};
	}
	double by = fmin(1, fmax(button.width, 60) / frame->width);
	by = fmin(by, 140.0 / frame->height);
	int w = (int)(frame->width * by), h = (int)(frame->height * by);
	bool above = button.y + button.height / 2 < screen->y + screen->height / 2;
	return (struct wlr_box){button.x + (button.width - w) / 2,
		above ? button.y : button.y + button.height - h, w, h};
}

/* It has been put in the panel, or taken out again. */
void qoo_effect_tuck(struct qoo_toplevel *toplevel, bool away) {
	struct qoo_effect *effect = effect_new(toplevel,
		away ? EFFECT_TUCK : EFFECT_UNTUCK);
	if (!effect) {
		return;
	}
	if (away) {
		effect->alpha_to = 0;
		effect->to = effect->less ? effect->from : tucked(effect);
	} else if (effect->alpha_from == 0 && !effect->less) {
		effect->from = tucked(effect);
	}
	effect_go(effect, effect->less ? QOO_SHORT : QOO_MEDIUM,
		effect->less ? QOO_COMES : QOO_GOES, !away);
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
		effect->mirror = NULL; // (made at the first step)
		effect->left = 1;
		effect_go(effect, effect->less ? QOO_SHORT : QOO_MEDIUM,
			effect->less ? QOO_COMES : QOO_GOES, true);
	}
}

/* ---- something of qoo's own that comes up, or goes ------------------------- */

/* One picture of qoo's own: a menu, a card, a note. It is where it belongs from the first
 * moment on for whoever presses it; that it comes from beside there is only seen. */
struct motion {
	struct wlr_addon addon;
	struct wlr_scene_buffer *node;
	struct qoo_anim *anim;
	double x[2], y[2]; // from where, and to where
	float alpha[2];
	bool moves;        // or it stays where whoever it belongs to has put it
	bool last;         // it is what is left of something that has gone: it goes as well
};

static void motion_free(struct motion *motion) {
	wlr_addon_finish(&motion->addon);
	qoo_anim_cancel(motion->anim);
	free(motion);
}

static void motion_node_destroy(struct wlr_addon *addon) {
	struct motion *motion = wl_container_of(addon, motion, addon);
	motion_free(motion);
}

static const struct wlr_addon_interface motion_is = {"qoo-motion", motion_node_destroy};

static struct motion *motion_of(struct wlr_scene_buffer *node) {
	struct wlr_addon *addon = wlr_addon_find(&node->node.addons, &motion_is, &motion_is);
	struct motion *motion = NULL;
	return addon ? wl_container_of(addon, motion, addon) : NULL;
}

static void motion_step(void *data, double t) {
	struct motion *motion = data;
	wlr_scene_buffer_set_opacity(motion->node,
		(float)between(motion->alpha[0], motion->alpha[1], t));
	if (motion->moves) {
		wlr_scene_node_set_position(&motion->node->node,
			(int)round(between(motion->x[0], motion->x[1], t)),
			(int)round(between(motion->y[0], motion->y[1], t)));
	}
}

static void motion_done(void *data) {
	struct motion *motion = data;
	struct wlr_scene_buffer *node = motion->last ? motion->node : NULL;
	motion->anim = NULL;
	motion_free(motion);
	if (node) {
		wlr_scene_node_destroy(&node->node);
	}
}

/* (In place of what it was in the middle of.) */
static void motion_go(struct qoo_output *output, struct motion what, double ms,
		enum qoo_way way) {
	struct motion *was = motion_of(what.node), *motion = calloc(1, sizeof(*motion));
	if (was) {
		motion_free(was);
	}
	if (!motion) {
		return;
	}
	*motion = what;
	wlr_addon_init(&motion->addon, &motion->node->node.addons, &motion_is, &motion_is);
	motion->anim = qoo_anim_go(output, ms, way, motion_step, motion_done, motion);
}

/* It has just come up, right where it is wanted. */
void qoo_fade_in(struct qoo_output *output, struct wlr_scene_buffer *node) {
	if (qoo_anim_can(output)) {
		motion_go(output, (struct motion){.node = node, .alpha = {0.2f, 1}}, QOO_QUICK, QOO_COMES);
	}
}

/* It is about to be taken away: a copy of it stays behind for a moment. */
void qoo_fade_out(struct qoo_output *output, struct wlr_scene_buffer *node) {
	if (!node || !node->node.enabled || !node->buffer || !qoo_anim_can(output)) {
		return;
	}
	struct wlr_scene_buffer *copy = wlr_scene_buffer_create(node->node.parent, node->buffer);
	if (!copy) {
		return;
	}
	wlr_scene_buffer_set_source_box(copy, &node->src_box);
	wlr_scene_buffer_set_dest_size(copy, node->dst_width, node->dst_height);
	wlr_scene_node_set_position(&copy->node, node->node.x, node->node.y);
	wlr_scene_node_place_above(&copy->node, &node->node);
	copy->point_accepts_input = qoo_not_there;
	wlr_scene_buffer_set_opacity(copy, node->opacity);
	qoo_lift_pass(node, copy);
	motion_go(output, (struct motion){.node = copy, .alpha = {node->opacity, 0}, .last = true},
		QOO_QUICK, QOO_LEAVES);
}

/* It comes in from so far beside its place, or (`anew` false) it has another place now. */
void qoo_glide(struct qoo_output *output, struct wlr_scene_buffer *node, int x, int y,
		bool anew, int dx, int dy) {
	struct motion *was = motion_of(node);
	if (was && was->moves && !anew && was->x[1] == x && was->y[1] == y) {
		return; // (it is on its way there)
	}
	struct motion motion = {.node = node, .x = {anew ? x + dx : node->node.x, x},
		.y = {anew ? y + dy : node->node.y, y}, .alpha = {anew ? 0 : node->opacity, 1},
		.moves = true};
	bool there = !anew && node->node.x == x && node->node.y == y;
	if (there && was && !was->moves) {
		return;
	} else if (!there && qoo_anim_can(output) && (anew || !qoo_anim_less(output))) {
		if (qoo_anim_less(output)) {
			motion.x[0] = x;
			motion.y[0] = y;
		}
		motion_go(output, motion, anew ? QOO_SHORT : QOO_MEDIUM, anew ? QOO_COMES : QOO_GOES);
		return;
	}
	if (was) {
		motion_free(was);
		wlr_scene_buffer_set_opacity(node, 1);
	}
	wlr_scene_node_set_position(&node->node, x, y);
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
	bool less; // nothing goes across: one takes the place of the other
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
		double off = item->still ? 0 : (item->at - slide->pos) * box->width, alpha = 1;
		if (slide->less) {
			alpha = item->still ? 1 : 1 - fmin(1, fabs(item->at - slide->pos));
			off = 0;
		}
		qoo_mirror_place(item->mirror, item->x + off, item->y, item->scale,
			item->scale, (float)alpha, box);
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
	slide->anim = qoo_anim_go(slide->output, (slide->less ? QOO_SHORT : QOO_MEDIUM) *
		(0.4 + 0.6 * way), slide->less ? QOO_COMES : QOO_GOES, slide_step, slide_done, slide);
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
	slide->less = qoo_anim_less(output);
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
