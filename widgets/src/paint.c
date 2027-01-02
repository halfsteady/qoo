/* From the tree to a picture, at any scale: everything is drawn, nothing is enlarged. */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "ops.h"
#include "rt.h"

static void source(cairo_t *cr, struct rgba c) {
	cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
}

void rounded(cairo_t *cr, float x, float y, float w, float h, const float r[4]) {
	float most = fminf(w, h) / 2, a = fminf(r[0], most), b = fminf(r[1], most), c = fminf(r[2], most), d = fminf(r[3], most);
	cairo_new_sub_path(cr);
	cairo_arc(cr, x + w - b, y + b, b, -M_PI / 2, 0);
	cairo_arc(cr, x + w - c, y + h - c, c, 0, M_PI / 2);
	cairo_arc(cr, x + d, y + h - d, d, M_PI / 2, M_PI);
	cairo_arc(cr, x + a, y + a, a, M_PI, M_PI * 1.5);
	cairo_close_path(cr);
}

/* What every widget lies on. */
void paint_card(cairo_t *cr, float w, float h, float radius, bool clear) {
	cairo_save(cr);
	cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
	cairo_set_source_rgba(cr, 0, 0, 0, 0);
	cairo_paint(cr);
	cairo_restore(cr);
	if (clear) return;
	const float r[4] = {radius, radius, radius, radius};
	rounded(cr, 0, 0, w, h, r);
	struct rgba ground = color_named("surface");
	if (!radius) ground.a = 1; // (a window of our own, and not a card on the desktop)
	source(cr, ground);
	cairo_fill_preserve(cr);
	/* A little light from above. */
	cairo_pattern_t *light = cairo_pattern_create_linear(0, 0, 0, h);
	cairo_pattern_add_color_stop_rgba(light, 0, 1, 1, 1, theme.light ? 0.25 : 0.045);
	cairo_pattern_add_color_stop_rgba(light, fmin(1, 120 / h), 1, 1, 1, 0);
	cairo_set_source(cr, light);
	cairo_fill(cr);
	cairo_pattern_destroy(light);
	const float in[4] = {radius - 0.5f, radius - 0.5f, radius - 0.5f, radius - 0.5f};
	rounded(cr, 0.5f, 0.5f, w - 1, h - 1, in);
	light = cairo_pattern_create_linear(0, 0, 0, h);
	struct rgba c = theme.light ? (struct rgba){0, 0, 0, 0} : (struct rgba){1, 1, 1, 0};
	cairo_pattern_add_color_stop_rgba(light, 0, c.r, c.g, c.b, 0.17);
	cairo_pattern_add_color_stop_rgba(light, 1, c.r, c.g, c.b, 0.07);
	cairo_set_source(cr, light);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
	cairo_pattern_destroy(light);
}

/* ---- a canvas ---- */

struct pen { cairo_pattern_t *fill, *stroke; float alpha, size; int weight, family, align, base; bool italic; };

struct reader { const uint8_t *p, *end; };

static float num(struct reader *r) {
	float v = 0;
	if (r->p + 4 <= r->end) memcpy(&v, r->p, 4);
	r->p += 4;
	return isfinite(v) ? v : 0;
}

static char *words(struct reader *r) {
	uint32_t n = 0;
	if (r->p + 4 <= r->end) memcpy(&n, r->p, 4);
	r->p += 4;
	if (n > (size_t)(r->end - r->p)) n = r->p < r->end ? r->end - r->p : 0;
	char *s = strndup((const char *)r->p, n);
	r->p += n;
	return s;
}

static cairo_pattern_t *gradient(struct reader *r) {
	float v[7];
	for (int i = 0; i < 7; i++) v[i] = num(r);
	cairo_pattern_t *p = v[0] ? cairo_pattern_create_radial(v[1], v[2], fabsf(v[3]), v[4], v[5], fabsf(v[6])) :
		cairo_pattern_create_linear(v[1], v[2], v[4], v[5]);
	for (int n = num(r); n > 0 && r->p < r->end; n--) {
		float at = num(r), c[4];
		for (int i = 0; i < 4; i++) c[i] = num(r);
		cairo_pattern_add_color_stop_rgba(p, at, c[0], c[1], c[2], c[3]);
	}
	return p;
}

/* What it draws with is one colour, which can be as see-through as the whole is to be: that
 * costs nothing. (With a gradient it is drawn apart and laid on.) */
static bool thin(cairo_t *cr, cairo_pattern_t *with, float alpha) {
	double r, g, b, a;
	if (alpha >= 0.999f || cairo_pattern_get_rgba(with, &r, &g, &b, &a)) return false;
	cairo_set_source_rgba(cr, r, g, b, a * alpha);
	return true;
}

static void draw_with(cairo_t *cr, struct pen *pen, bool stroke, bool keep, bool odd) {
	cairo_set_source(cr, stroke ? pen->stroke : pen->fill);
	cairo_set_fill_rule(cr, odd ? CAIRO_FILL_RULE_EVEN_ODD : CAIRO_FILL_RULE_WINDING);
	if (pen->alpha >= 0.999f || thin(cr, stroke ? pen->stroke : pen->fill, pen->alpha)) {
		if (stroke) keep ? cairo_stroke_preserve(cr) : cairo_stroke(cr);
		else keep ? cairo_fill_preserve(cr) : cairo_fill(cr);
		return;
	}
	cairo_save(cr);
	cairo_push_group(cr);
	cairo_set_source(cr, stroke ? pen->stroke : pen->fill);
	if (stroke) keep ? cairo_stroke_preserve(cr) : cairo_stroke(cr);
	else keep ? cairo_fill_preserve(cr) : cairo_fill(cr);
	cairo_pop_group_to_source(cr);
	cairo_paint_with_alpha(cr, pen->alpha);
	cairo_restore(cr);
}

static void draw_text(cairo_t *cr, struct pen *pen, const char *text, float x, float y, float most, bool stroke) {
	PangoLayout *layout = pango_cairo_create_layout(cr);
	PangoFontDescription *font = text_font(pen->family, pen->size, pen->weight, pen->italic);
	pango_layout_set_font_description(layout, font);
	pango_font_description_free(font);
	pango_layout_set_text(layout, text, -1);
	PangoRectangle box;
	pango_layout_get_extents(layout, NULL, &box);
	double w = box.width / (double)PANGO_SCALE, h = box.height / (double)PANGO_SCALE;
	double base = pango_layout_get_baseline(layout) / (double)PANGO_SCALE;
	double squeeze = most > 0 && w > most ? most / w : 1;
	cairo_save(cr);
	cairo_translate(cr, x, y);
	cairo_scale(cr, squeeze, 1);
	double dy = pen->base == 1 ? h / 2 : pen->base == 2 ? h * 0.12 : pen->base == 3 ? h : base;
	cairo_new_path(cr);
	cairo_move_to(cr, pen->align == 1 ? -w / 2 : pen->align == 2 ? -w : 0, -dy);
	if (stroke) {
		pango_cairo_layout_path(cr, layout);
		draw_with(cr, pen, true, false, false);
	} else {
		cairo_set_source(cr, pen->fill);
		if (pen->alpha < 0.999f && !thin(cr, pen->fill, pen->alpha)) {
			cairo_push_group(cr);
			cairo_set_source(cr, pen->fill);
			pango_cairo_show_layout(cr, layout);
			cairo_pop_group_to_source(cr);
			cairo_paint_with_alpha(cr, pen->alpha);
		} else {
			pango_cairo_show_layout(cr, layout);
		}
	}
	cairo_restore(cr);
	g_object_unref(layout);
}

static void swap_in(cairo_pattern_t **to, cairo_pattern_t *p) {
	cairo_pattern_destroy(*to);
	*to = p;
}

static void curve(cairo_t *cr, float cx, float cy, float x, float y) {
	if (!cairo_has_current_point(cr)) cairo_move_to(cr, cx, cy);
	double px, py;
	cairo_get_current_point(cr, &px, &py);
	cairo_curve_to(cr, px + (cx - px) * 2 / 3, py + (cy - py) * 2 / 3, x + (cx - x) * 2 / 3, y + (cy - y) * 2 / 3, x, y);
}

static void arc_to(cairo_t *cr, float x1, float y1, float x2, float y2, float r) {
	if (!cairo_has_current_point(cr)) cairo_move_to(cr, x1, y1);
	double x0, y0;
	cairo_get_current_point(cr, &x0, &y0);
	double ax = x0 - x1, ay = y0 - y1, bx = x2 - x1, by = y2 - y1, la = hypot(ax, ay), lb = hypot(bx, by);
	double cross = ax * by - ay * bx;
	if (la < 1e-6 || lb < 1e-6 || fabs(cross) < 1e-6 || r <= 0) {
		cairo_line_to(cr, x1, y1);
		return;
	}
	double half = acos(fmax(-1, fmin(1, (ax * bx + ay * by) / (la * lb)))) / 2, d = r / tan(half);
	double sx = x1 + ax / la * d, sy = y1 + ay / la * d, ex = x1 + bx / lb * d, ey = y1 + by / lb * d;
	double mx = ax / la + bx / lb, my = ay / la + by / lb, ml = hypot(mx, my), c = r / sin(half);
	double cx = x1 + mx / ml * c, cy = y1 + my / ml * c;
	cairo_line_to(cr, sx, sy);
	if (cross < 0) cairo_arc(cr, cx, cy, r, atan2(sy - cy, sx - cx), atan2(ey - cy, ex - cx));
	else cairo_arc_negative(cr, cx, cy, r, atan2(sy - cy, sx - cx), atan2(ey - cy, ex - cx));
}

void paint_ops(cairo_t *cr, const uint8_t *ops, size_t size) {
	struct pen pen = {cairo_pattern_create_rgba(1, 1, 1, 1), cairo_pattern_create_rgba(1, 1, 1, 1), 1, 10, 400, 0, 0, 0, false};
	struct pen saved[24];
	int depth = 0;
	struct reader r = {ops, ops + size};
	cairo_save(cr);
	cairo_matrix_t base;
	cairo_get_matrix(cr, &base);
	cairo_set_line_width(cr, 1);
	cairo_set_miter_limit(cr, 10);
	cairo_new_path(cr);
	float v[8];
	while (r.p < r.end) {
		int op = *r.p++;
		if (op <= 0 || op >= OPS) break;
		int n = op_args[op];
		for (int i = 0; i < n; i++) v[i] = num(&r);
		switch (op) {
		case OP_BEGIN: cairo_new_path(cr); break;
		case OP_MOVE: cairo_move_to(cr, v[0], v[1]); break;
		case OP_LINE: cairo_line_to(cr, v[0], v[1]); break;
		case OP_ARC: case OP_ELLIPSE: {
			float rx = v[2], ry = op == OP_ARC ? v[2] : v[3], turn = op == OP_ARC ? 0 : v[4];
			float from = op == OP_ARC ? v[3] : v[5], to = op == OP_ARC ? v[4] : v[6];
			bool back = op == OP_ARC ? v[5] : v[7];
			if (rx <= 0 || ry <= 0) break;
			cairo_matrix_t was;
			cairo_get_matrix(cr, &was);
			cairo_translate(cr, v[0], v[1]);
			cairo_rotate(cr, turn);
			cairo_scale(cr, rx, ry);
			bool all = fabsf(to - from) >= 2 * M_PI - 1e-4;
			if (all) to = from + (back ? -2 * M_PI : 2 * M_PI);
			if (back) cairo_arc_negative(cr, 0, 0, 1, from, to);
			else cairo_arc(cr, 0, 0, 1, from, to);
			cairo_set_matrix(cr, &was);
			break;
		}
		case OP_ARCTO: arc_to(cr, v[0], v[1], v[2], v[3], v[4]); break;
		case OP_RECT: cairo_rectangle(cr, v[0], v[1], v[2], v[3]); break;
		case OP_ROUND: rounded(cr, v[0], v[1], v[2], v[3], v + 4); break;
		case OP_CURVE:
			if (!cairo_has_current_point(cr)) cairo_move_to(cr, v[0], v[1]);
			cairo_curve_to(cr, v[0], v[1], v[2], v[3], v[4], v[5]);
			break;
		case OP_QUAD: curve(cr, v[0], v[1], v[2], v[3]); break;
		case OP_CLOSE: cairo_close_path(cr); break;
		case OP_PATH: {
			char *path = words(&r);
			path_draw(cr, path);
			free(path);
			break;
		}
		case OP_FILL: draw_with(cr, &pen, false, true, false); break;
		case OP_FILL_ODD: draw_with(cr, &pen, false, true, true); break;
		case OP_STROKE: draw_with(cr, &pen, true, true, false); break;
		case OP_FILLRECT: case OP_STROKERECT: case OP_CLEARRECT: {
			cairo_path_t *was = cairo_copy_path(cr); // (these leave the path as it is)
			cairo_new_path(cr);
			cairo_rectangle(cr, v[0], v[1], v[2], v[3]);
			if (op == OP_CLEARRECT) cairo_new_path(cr); // (what is behind a canvas stays)
			else draw_with(cr, &pen, op == OP_STROKERECT, false, false);
			cairo_new_path(cr);
			cairo_append_path(cr, was);
			cairo_path_destroy(was);
			break;
		}
		case OP_TEXT: case OP_STROKETEXT: {
			for (int i = 0; i < 3; i++) v[i] = num(&r);
			char *text = words(&r);
			cairo_path_t *was = cairo_copy_path(cr);
			draw_text(cr, &pen, text, v[0], v[1], v[2], op == OP_STROKETEXT);
			cairo_new_path(cr);
			cairo_append_path(cr, was);
			cairo_path_destroy(was);
			free(text);
			break;
		}
		case OP_SAVE:
			if (depth < (int)COUNT(saved)) {
				saved[depth] = pen;
				cairo_pattern_reference(pen.fill);
				cairo_pattern_reference(pen.stroke);
				cairo_save(cr);
				depth++;
			}
			break;
		case OP_RESTORE:
			if (depth > 0) {
				cairo_pattern_destroy(pen.fill);
				cairo_pattern_destroy(pen.stroke);
				pen = saved[--depth];
				cairo_restore(cr);
			}
			break;
		case OP_TRANSLATE: cairo_translate(cr, v[0], v[1]); break;
		case OP_ROTATE: cairo_rotate(cr, v[0]); break;
		case OP_SCALE: if (v[0] && v[1]) cairo_scale(cr, v[0], v[1]); break;
		case OP_MATRIX: case OP_SETMATRIX: {
			cairo_matrix_t m = {v[0], v[1], v[2], v[3], v[4], v[5]};
			if (fabs(m.xx * m.yy - m.xy * m.yx) < 1e-9) break;
			if (op == OP_SETMATRIX) cairo_set_matrix(cr, &base);
			cairo_transform(cr, &m);
			break;
		}
		case OP_CLIP: cairo_clip_preserve(cr); break;
		case OP_FILLCOLOR: swap_in(&pen.fill, cairo_pattern_create_rgba(v[0], v[1], v[2], v[3])); break;
		case OP_STROKECOLOR: swap_in(&pen.stroke, cairo_pattern_create_rgba(v[0], v[1], v[2], v[3])); break;
		case OP_FILLGRAD: swap_in(&pen.fill, gradient(&r)); break;
		case OP_STROKEGRAD: swap_in(&pen.stroke, gradient(&r)); break;
		case OP_WIDTH: if (v[0] > 0) cairo_set_line_width(cr, v[0]); break;
		case OP_CAP: cairo_set_line_cap(cr, v[0] == 1 ? CAIRO_LINE_CAP_ROUND : v[0] == 2 ? CAIRO_LINE_CAP_SQUARE : CAIRO_LINE_CAP_BUTT); break;
		case OP_JOIN: cairo_set_line_join(cr, v[0] == 1 ? CAIRO_LINE_JOIN_ROUND : v[0] == 2 ? CAIRO_LINE_JOIN_BEVEL : CAIRO_LINE_JOIN_MITER); break;
		case OP_ALPHA: pen.alpha = fminf(fmaxf(v[0], 0), 1); break;
		case OP_DASH: {
			double dash[16], sum = 0;
			float off = num(&r);
			float n = num(&r);
			int k = n > 0 && n <= 16 ? n : 0;
			for (int i = 0; i < k; i++) {
				float d = num(&r);
				if (i < 16) sum += dash[i] = d > 0 ? d : 0;
			}
			if (k > 16) k = 16;
			cairo_set_dash(cr, dash, sum > 0 ? k : 0, off);
			break;
		}
		case OP_FONT:
			pen.size = v[0] > 0 ? v[0] : 10;
			pen.weight = v[1];
			pen.family = v[2] >= 0 && v[2] < 3 ? v[2] : 0;
			pen.italic = v[3];
			break;
		case OP_ALIGN: pen.align = v[0]; break;
		case OP_BASELINE: pen.base = v[0]; break;
		}
	}
	while (depth > 0) {
		depth--;
		cairo_restore(cr);
		cairo_pattern_destroy(saved[depth].fill);
		cairo_pattern_destroy(saved[depth].stroke);
	}
	cairo_pattern_destroy(pen.fill);
	cairo_pattern_destroy(pen.stroke);
	cairo_new_path(cr);
	cairo_restore(cr);
}

/* How much of a canvas those from `from` on can have touched, at most. */
void ops_extents(const uint8_t *all, size_t size, size_t from, float *x1, float *y1, float *x2, float *y2) {
	struct { cairo_matrix_t m; float width, font, clip[4]; } s = {.width = 1, .font = 10, .clip = {-1e9f, -1e9f, 1e9f, 1e9f}}, saved[24];
	int depth = 0;
	struct reader r = {all, all + size};
	cairo_matrix_init_identity(&s.m);
	float p1 = 1e9f, q1 = 1e9f, p2 = -1e9f, q2 = -1e9f, v[8]; // (the path so far)
#define REACH(a, b, more, l, t, rr, bb) do { double px = (a), py = (b), k = (more); \
	cairo_matrix_transform_point(&s.m, &px, &py); \
	k *= sqrt(fabs(s.m.xx * s.m.yy - s.m.xy * s.m.yx)) * 1.5; \
	l = fminf(l, px - k); t = fminf(t, py - k); rr = fmaxf(rr, px + k); bb = fmaxf(bb, py + k); } while (0)
#define PATH(a, b, more) REACH(a, b, more, p1, q1, p2, q2)
#define DRAWN(l, t, rr, bb) do { /* (no more of it than the clip lets through) */ \
	float dl = fmaxf(l, s.clip[0]), dt = fmaxf(t, s.clip[1]), dr = fminf(rr, s.clip[2]), db = fminf(bb, s.clip[3]); \
	if (dl < dr && dt < db) *x1 = fminf(*x1, dl), *y1 = fminf(*y1, dt), *x2 = fmaxf(*x2, dr), *y2 = fmaxf(*y2, db); } while (0)
	while (r.p < r.end) {
		bool counts = (size_t)(r.p - all) >= from;
		int op = *r.p++;
		if (op <= 0 || op >= OPS) break;
		for (int i = 0; i < op_args[op]; i++) v[i] = num(&r);
		switch (op) {
		case OP_BEGIN: p1 = q1 = 1e9f, p2 = q2 = -1e9f; break;
		case OP_MOVE: case OP_LINE: PATH(v[0], v[1], 0); break;
		case OP_ARC: PATH(v[0], v[1], v[2]); break;
		case OP_ELLIPSE: PATH(v[0], v[1], fmaxf(v[2], v[3])); break;
		case OP_ARCTO: PATH(v[0], v[1], v[4]); PATH(v[2], v[3], v[4]); break;
		case OP_RECT: case OP_ROUND:
			PATH(v[0], v[1], 0); PATH(v[0] + v[2], v[1], 0); PATH(v[0], v[1] + v[3], 0); PATH(v[0] + v[2], v[1] + v[3], 0);
			break;
		case OP_CURVE: PATH(v[0], v[1], 0); PATH(v[2], v[3], 0); PATH(v[4], v[5], 0); break;
		case OP_QUAD: PATH(v[0], v[1], 0); PATH(v[2], v[3], 0); break;
		case OP_PATH: free(words(&r)); PATH(0, 0, 1e5); break;
		case OP_FILL: case OP_FILL_ODD: case OP_STROKE:
			if (counts && p1 <= p2) {
				float k = op == OP_STROKE ? s.width * 1.5f * sqrt(fabs(s.m.xx * s.m.yy - s.m.xy * s.m.yx)) + 1 : 1;
				DRAWN(p1 - k, q1 - k, p2 + k, q2 + k);
			}
			break;
		case OP_CLIP:
			s.clip[0] = fmaxf(s.clip[0], p1 - 1), s.clip[1] = fmaxf(s.clip[1], q1 - 1);
			s.clip[2] = fminf(s.clip[2], p2 + 1), s.clip[3] = fminf(s.clip[3], q2 + 1);
			break;
		case OP_FILLRECT: case OP_STROKERECT: {
			if (!counts) break;
			float d[] = {1e9f, 1e9f, -1e9f, -1e9f};
			for (int i = 0; i < 4; i++) REACH(v[0] + (i & 1 ? v[2] : 0), v[1] + (i & 2 ? v[3] : 0), s.width, d[0], d[1], d[2], d[3]);
			DRAWN(d[0], d[1], d[2], d[3]);
			break;
		}
		case OP_TEXT: case OP_STROKETEXT: {
			for (int i = 0; i < 3; i++) v[i] = num(&r);
			char *text = words(&r);
			float reach = strlen(text) * s.font * 1.1f;
			free(text);
			if (!counts) break;
			float d[] = {1e9f, 1e9f, -1e9f, -1e9f};
			for (int i = 0; i < 4; i++) REACH(v[0] + (i & 1 ? reach : -reach), v[1] + (i & 2 ? s.font : -s.font) * 1.4f, 0, d[0], d[1], d[2], d[3]);
			DRAWN(d[0], d[1], d[2], d[3]);
			break;
		}
		case OP_SAVE: if (depth < (int)COUNT(saved)) memcpy(&saved[depth++], &s, sizeof(s)); break;
		case OP_RESTORE: if (depth > 0) memcpy(&s, &saved[--depth], sizeof(s)); break;
		case OP_TRANSLATE: cairo_matrix_translate(&s.m, v[0], v[1]); break;
		case OP_ROTATE: cairo_matrix_rotate(&s.m, v[0]); break;
		case OP_SCALE: if (v[0] && v[1]) cairo_matrix_scale(&s.m, v[0], v[1]); break;
		case OP_MATRIX: case OP_SETMATRIX: {
			cairo_matrix_t m = {v[0], v[1], v[2], v[3], v[4], v[5]};
			if (op == OP_SETMATRIX) s.m = m;
			else cairo_matrix_multiply(&s.m, &m, &s.m);
			break;
		}
		case OP_FILLGRAD: case OP_STROKEGRAD: cairo_pattern_destroy(gradient(&r)); break;
		case OP_WIDTH: s.width = v[0]; break;
		case OP_FONT: s.font = v[0]; break;
		case OP_DASH:
			num(&r);
			for (float k = num(&r); k > 0 && r.p < r.end; k--) num(&r);
			break;
		}
	}
}

/* ---- everything else ---- */

/* A soft shadow: rings of it that get fainter. (A real one would have to be blurred, for
 * every size there is.) */
static void shadow(cairo_t *cr, struct node *n) {
	int rings = fminf(n->shadow, 16);
	for (int i = rings; i > 0; i--) {
		float r[4];
		for (int k = 0; k < 4; k++) r[k] = n->radius[k] + i;
		rounded(cr, n->x - i, n->y - i + n->shadow * 0.35f, n->w + 2 * i, n->h + 2 * i, r);
		cairo_set_source_rgba(cr, 0, 0, 0, 0.32 / rings * (1 - i / (rings + 1.0)) * 1.6);
		cairo_fill(cr);
	}
}

static void fill(cairo_t *cr, struct node *n) {
	if (n->nbg == 1) {
		source(cr, n->bg[0]);
		cairo_fill(cr);
		return;
	}
	double a = n->bg_angle * M_PI / 180, dx = sin(a), dy = -cos(a);
	double reach = (fabs(dx) * n->w + fabs(dy) * n->h) / 2, cx = n->x + n->w / 2, cy = n->y + n->h / 2;
	cairo_pattern_t *p = cairo_pattern_create_linear(cx - dx * reach, cy - dy * reach, cx + dx * reach, cy + dy * reach);
	for (int i = 0; i < n->nbg; i++) {
		cairo_pattern_add_color_stop_rgba(p, i / (n->nbg - 1.0), n->bg[i].r, n->bg[i].g, n->bg[i].b, n->bg[i].a);
	}
	cairo_set_source(cr, p);
	cairo_fill(cr);
	cairo_pattern_destroy(p);
}

static void picture(cairo_t *cr, struct node *n) {
	struct image *image = n->image;
	if (!image || !image->surface) {
		rounded(cr, n->x, n->y, n->w, n->h, n->radius);
		source(cr, color_named("raised"));
		cairo_fill(cr);
		return;
	}
	double sx = n->w / image->w, sy = n->h / image->h;
	double s = n->fit ? fmin(sx, sy) : fmax(sx, sy);
	cairo_save(cr);
	rounded(cr, n->x, n->y, n->w, n->h, n->radius);
	cairo_translate(cr, n->x + (n->w - image->w * s) / 2, n->y + (n->h - image->h * s) / 2);
	cairo_scale(cr, s, s);
	cairo_set_source_surface(cr, image->surface, 0, 0);
	cairo_pattern_set_filter(cairo_get_source(cr), s < 0.6 ? CAIRO_FILTER_GOOD : CAIRO_FILTER_BILINEAR);
	cairo_fill(cr);
	cairo_restore(cr);
}

struct scene *paint_scene; // whose people are pointing at things (see scene_paint)

static void light(cairo_t *cr, struct node *n) {
	if (n->off || n->quiet || !paint_scene) return;
	if (JS_IsUndefined(n->on[ON_CLICK])) return;
	bool over = false, down = false;
	for (int i = 0; i < paint_scene->npeople; i++) {
		struct person *p = &paint_scene->people[i];
		if (!p->in || p->over != n->id) continue;
		over = true;
		down |= p->press == n->id;
	}
	if (!over) return;
	rounded(cr, n->x, n->y, n->w, n->h, n->radius);
	if (theme.light) cairo_set_source_rgba(cr, 0, 0, 0, down ? 0.12 : 0.06);
	else cairo_set_source_rgba(cr, 1, 1, 1, down ? 0.17 : 0.09);
	cairo_fill(cr);
}

static bool touches(const cairo_rectangle_int_t *only, float x, float y, float w, float h, float more) {
	return x - more < only->x + only->width && y - more < only->y + only->height && x + w + more > only->x && y + h + more > only->y;
}

static enum part part;    // of it all: what is under the first live canvas, or the rest
static struct node *live;
static bool reached;      // that one has been come to

static bool holds(struct node *n, struct node *what) { // (nothing is in nothing)
	while (what && what != n) what = what->parent;
	return what;
}

static void paint(cairo_t *cr, struct node *n, const cairo_rectangle_int_t *only);

static void paint_one(cairo_t *cr, struct node *n, const cairo_rectangle_int_t *only) {
	reached = reached || n == live;
	bool around = part == PART_OVER && !reached; // (what it is in was painted with what is under it)
	if (part == PART_UNDER ? reached : around && !holds(n, live)) return;
	if (n->opacity <= 0.001f || n->clip_w <= 0 || n->clip_h <= 0) return;
	if (!touches(only, n->clip_x, n->clip_y, n->clip_w, n->clip_h, 0)) return;
	bool group = n->opacity < 0.999f;
	if (group) cairo_push_group(cr);
	if (!around && touches(only, n->x, n->y, n->w, n->h, n->shadow * 2 + 2)) {
		if (n->shadow > 0) shadow(cr, n);
		if (n->nbg) {
			rounded(cr, n->x, n->y, n->w, n->h, n->radius);
			fill(cr, n);
		}
		if (n->edge_w > 0) {
			float d = n->edge_w / 2, r[4];
			for (int i = 0; i < 4; i++) r[i] = fmaxf(n->radius[i] - d, 0);
			rounded(cr, n->x + d, n->y + d, n->w - 2 * d, n->h - 2 * d, r);
			source(cr, n->edge);
			cairo_set_line_width(cr, n->edge_w);
			cairo_stroke(cr);
		}
		light(cr, n);
		switch (n->kind) {
		case N_TEXT: {
			PangoLayout *layout = text_layout(n, fmaxf(n->w - n->pad[1] - n->pad[3], 0) + 0.5f);
			cairo_move_to(cr, n->x + n->pad[3], n->y + n->pad[0]);
			pango_cairo_show_layout(cr, layout);
			break;
		}
		case N_ICON:
			if (n->icon) {
				cairo_save(cr);
				cairo_translate(cr, n->x + (n->w - n->size) / 2, n->y + (n->h - n->size) / 2);
				cairo_scale(cr, n->size / 24, n->size / 24);
				cairo_new_path(cr);
				path_draw(cr, n->icon);
				cairo_set_line_width(cr, n->stroke);
				cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
				cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
				if (n->fit) {
					source(cr, n->runs[0].color);
					cairo_fill_preserve(cr);
				}
				source(cr, n->runs[0].color);
				cairo_stroke(cr);
				cairo_restore(cr);
			}
			break;
		case N_IMAGE:
			picture(cr, n);
			break;
		case N_CANVAS:
			if (n->nops) {
				cairo_save(cr);
				cairo_rectangle(cr, n->x, n->y, n->w, n->h);
				cairo_clip(cr);
				cairo_translate(cr, n->x, n->y);
				/* (Where a point has many pixels, nobody sees the difference in what moves.) */
				cairo_matrix_t m;
				cairo_get_matrix(cr, &m);
				if (n->live && m.xx >= 1.75) cairo_set_antialias(cr, CAIRO_ANTIALIAS_FAST);
				paint_ops(cr, n->ops, n->nops);
				cairo_restore(cr);
			}
			break;
		case N_EDIT:
			edit_paint(paint_scene, cr, n);
			break;
		default:
			break;
		}
	}
	if (n->first) {
		if (n->scroll || n->clip) {
			cairo_save(cr);
			if (n->radius[0] > 0) rounded(cr, n->x, n->y, n->w, n->h, n->radius);
			else cairo_rectangle(cr, n->x, n->y, n->w, n->h);
			cairo_clip(cr);
		}
		for (struct node *c = n->first; c; c = c->next) paint(cr, c, only);
		if (n->scroll || n->clip) cairo_restore(cr);
		if (n->scroll && n->full > n->h + 1) { // how far down it is
			float share = n->h / n->full, long_ = fmaxf(n->h * share, 18);
			float at = n->scrolled / (n->full - n->h) * (n->h - long_);
			const float r[4] = {1.5f, 1.5f, 1.5f, 1.5f};
			/* (In the margin beside it, where there is one: not over what is in it.) */
			float aside = n->parent ? n->parent->x + n->parent->w - n->x - n->w : 0;
			aside = fminf(fmaxf(aside - 4, 0), 7);
			rounded(cr, n->x + n->w - 3 + aside, n->y + at, 3, long_, r);
			source(cr, color_named("text/22"));
			cairo_fill(cr);
		}
	}
	if (group) {
		cairo_pop_group_to_source(cr);
		cairo_paint_with_alpha(cr, n->opacity);
	}
}

static void paint(cairo_t *cr, struct node *n, const cairo_rectangle_int_t *only) {
	paint_one(cr, n, only);
	reached = reached || holds(n, live); // (also if all of that was left out)
}

void paint_tree(cairo_t *cr, struct node *root, const cairo_rectangle_int_t *only, enum part which, struct node *from) {
	part = which;
	live = from;
	reached = false;
	paint(cr, root, only);
}
