/*
 * A round line about something, with or without a tint in it: about the window and the
 * desktop that are chosen in the view of all of them, and where a window will be when it is
 * let go of at an edge.
 *
 * It is made of four lines and four small pictures of a corner, so that one about half a
 * screen is as cheap to put somewhere else as a small one.
 */
#include <cairo.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "shell.h"

struct qoo_ring {
	struct wlr_scene_tree *tree;
	struct wlr_scene_rect *side[4], *fill[3];
	struct qoo_piece corner[4];
	int round, thick; // what those were drawn for
	double scale;
	float color[3], tint;
};

struct qoo_ring *qoo_ring_create(struct wlr_scene_tree *parent) {
	const float none[4] = {0};
	struct qoo_ring *ring = calloc(1, sizeof(*ring));
	ring->tree = wlr_scene_tree_create(parent);
	wlr_scene_node_set_enabled(&ring->tree->node, false);
	for (int i = 0; i < 4; i++) {
		ring->side[i] = wlr_scene_rect_create(ring->tree, 1, 1, none);
	}
	for (int i = 0; i < 3; i++) {
		ring->fill[i] = wlr_scene_rect_create(ring->tree, 1, 1, none);
	}
	return ring;
}

/* (`gone`: what it is in is taken away, and all of that with it.) */
void qoo_ring_destroy(struct qoo_ring *ring, bool gone) {
	if (ring && !gone) {
		wlr_scene_node_destroy(&ring->tree->node);
	}
	free(ring);
}

/* (Between the other things there.) */
struct wlr_scene_node *qoo_ring_node(struct qoo_ring *ring) {
	return &ring->tree->node;
}

static struct wlr_buffer *corner_picture(const struct qoo_ring *ring, bool right, bool bottom) {
	struct wlr_buffer *buffer;
	const double r = ring->round, x = right ? 0 : r, y = bottom ? 0 : r;
	cairo_t *cr = qoo_canvas_begin(ring->round, ring->round, &buffer);
	if (!cr) {
		return NULL;
	}
	if (ring->tint > 0) {
		cairo_arc(cr, x, y, r - ring->thick, 0, 2 * M_PI);
		cairo_set_source_rgba(cr, ring->color[0], ring->color[1], ring->color[2], ring->tint);
		cairo_fill(cr);
	}
	cairo_arc(cr, x, y, r - ring->thick / 2.0, 0, 2 * M_PI);
	cairo_set_source_rgb(cr, ring->color[0], ring->color[1], ring->color[2]);
	cairo_set_line_width(cr, ring->thick);
	cairo_stroke(cr);
	qoo_canvas_end(cr);
	return buffer;
}

static void rect_place(struct wlr_scene_rect *rect, struct wlr_box at, const float *color,
		double alpha, const struct wlr_box *clip) {
	const float shade[4] = {(float)(color[0] * alpha), (float)(color[1] * alpha),
		(float)(color[2] * alpha), (float)alpha};
	bool seen = alpha > 0.01 && at.width > 0 && at.height > 0 &&
		(!clip || wlr_box_intersection(&at, &at, clip));
	wlr_scene_node_set_enabled(&rect->node, seen);
	if (seen) {
		wlr_scene_rect_set_size(rect, at.width, at.height);
		wlr_scene_rect_set_color(rect, shade);
		wlr_scene_node_set_position(&rect->node, at.x, at.y);
	}
}

/* Its outer edge is `box`, with corners as round as that and a line `thick` wide. */
void qoo_ring_place(struct qoo_ring *ring, const struct wlr_box *box, int round, int thick,
		const float *color, float tint, double alpha, const struct wlr_box *clip) {
	const int most = (box->width < box->height ? box->width : box->height) / 2;
	round = round > most ? most : round;
	round = round < thick ? thick : round;
	if (!ring->corner[0].node || ring->round != round || ring->thick != thick ||
			ring->scale != qoo_draw_scale() || ring->tint != tint ||
			memcmp(ring->color, color, sizeof(ring->color))) {
		ring->round = round;
		ring->thick = thick;
		ring->scale = qoo_draw_scale();
		ring->tint = tint;
		memcpy(ring->color, color, sizeof(ring->color));
		for (int i = 0; i < 4; i++) {
			qoo_piece_set(&ring->corner[i], ring->tree, corner_picture(ring, i & 1, i & 2));
		}
	}
	const int x = box->x, y = box->y, w = box->width, h = box->height, r = round, t = thick;
	const struct wlr_box sides[4] = {
		{x + r, y, w - 2 * r, t}, {x + r, y + h - t, w - 2 * r, t},
		{x, y + r, t, h - 2 * r}, {x + w - t, y + r, t, h - 2 * r},
	}, fills[3] = {
		{x + r, y + t, w - 2 * r, h - 2 * t}, {x + t, y + r, r - t, h - 2 * r},
		{x + w - r, y + r, r - t, h - 2 * r},
	};
	for (int i = 0; i < 4; i++) {
		rect_place(ring->side[i], sides[i], color, alpha, clip);
		qoo_piece_place(&ring->corner[i], i & 1 ? x + w - r : x, i & 2 ? y + h - r : y, 1,
			(float)alpha, clip);
	}
	for (int i = 0; i < 3; i++) {
		rect_place(ring->fill[i], fills[i], color, alpha * tint, clip);
	}
	wlr_scene_node_set_enabled(&ring->tree->node, true);
}

void qoo_ring_hide(struct qoo_ring *ring) {
	if (ring) {
		wlr_scene_node_set_enabled(&ring->tree->node, false);
	}
}
