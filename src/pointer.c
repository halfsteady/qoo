/* Pointer images. qoo draws its own, as vectors, so that every cursor can
 * have them in its own colour and they stay sharp at any scale. The same
 * drawings are written out as an Xcursor theme for the apps that paint
 * their own pointer instead of asking for one by name. */
#include <cairo.h>
#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "qoo.h"
#include "shell.h"

#define CANVAS 32 // every image is drawn in a 32x32 box (a "24 pixel" cursor)

/* ---- ink --------------------------------------------------------------- */

static const float dark[4] = {0.05f, 0.05f, 0.07f, 1.0f};
static const float pale[4] = {0.96f, 0.96f, 0.97f, 1.0f};

/* A soft shadow under the current path, which is left in place. */
static void shadow(cairo_t *cr, double width) {
	cairo_path_t *path = cairo_copy_path(cr);
	cairo_save(cr);
	cairo_new_path(cr);
	cairo_translate(cr, 0, 1.0);
	cairo_append_path(cr, path);
	cairo_set_source_rgba(cr, 0, 0, 0, 0.07);
	cairo_set_line_width(cr, width + 5.6);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, 0, 0, 0, 0.11);
	cairo_set_line_width(cr, width + 4.0);
	cairo_stroke(cr);
	cairo_restore(cr);
	cairo_append_path(cr, path);
	cairo_path_destroy(path);
}

/* Fill the current (closed) path in a colour, ringed in white and edged in
 * black so that it shows on any background. */
static void ink_shape(cairo_t *cr, const float *color) {
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	shadow(cr, 0);
	cairo_set_source_rgba(cr, dark[0], dark[1], dark[2], 0.92);
	cairo_set_line_width(cr, 3.5);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 1);
	cairo_set_line_width(cr, 1.8);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], 1);
	cairo_fill(cr);
}

/* The same for a path that is a line of some width. */
static void ink_line(cairo_t *cr, const float *color, double width) {
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	shadow(cr, width);
	cairo_set_source_rgba(cr, dark[0], dark[1], dark[2], 0.92);
	cairo_set_line_width(cr, width + 3.3);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 1);
	cairo_set_line_width(cr, width + 1.6);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], 1);
	cairo_set_line_width(cr, width);
	cairo_stroke(cr);
}

/* A detail drawn on top of a filled shape. */
static void detail(cairo_t *cr, double width) {
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_set_source_rgba(cr, dark[0], dark[1], dark[2], 0.95);
	cairo_set_line_width(cr, width);
	cairo_stroke(cr);
}

/* ---- the drawings ------------------------------------------------------ */

static void arrow(cairo_t *cr, const float *color) {
	const double x = 4, y = 3;
	cairo_move_to(cr, x, y);
	cairo_line_to(cr, x, y + 19);
	cairo_line_to(cr, x + 4.9, y + 14.6);
	cairo_line_to(cr, x + 8.7, y + 22.6);
	cairo_line_to(cr, x + 12.1, y + 21.0);
	cairo_line_to(cr, x + 8.4, y + 13.2);
	cairo_line_to(cr, x + 14.6, y + 13.2);
	cairo_close_path(cr);
	ink_shape(cr, color);
}

/* A hand seen from the back: four fingers whose tips reach the given
 * heights, and a thumb that is either out to the side or tucked in. */
static void hand(cairo_t *cr, const float *color, const double tops[4],
		bool tucked) {
	const double x0 = 10.8, w = 3.7, r = w / 2, xr = x0 + 4 * w;
	cairo_move_to(cr, x0, 20);
	for (int i = 0; i < 4; i++) {
		cairo_line_to(cr, x0 + i * w, tops[i] + r);
		cairo_arc(cr, x0 + i * w + r, tops[i] + r, r, M_PI, 2 * M_PI);
	}
	cairo_line_to(cr, xr, 21);
	cairo_curve_to(cr, xr, 25.6, xr - 2.6, 28.4, xr - 5.6, 28.4);
	cairo_line_to(cr, x0 + 3.4, 28.4);
	if (tucked) {
		cairo_curve_to(cr, x0 + 1.0, 27.6, x0 - 2.0, 24.4, x0 - 2.4, 21.2);
		cairo_curve_to(cr, x0 - 2.7, 18.4, x0 - 0.8, 17.2, x0, 18.4);
	} else {
		cairo_curve_to(cr, x0 + 1.4, 27.6, x0 - 1.0, 24.8, x0 - 2.6, 22.9);
		cairo_line_to(cr, x0 - 5.3, 20.0);
		cairo_curve_to(cr, x0 - 6.9, 18.2, x0 - 4.6, 15.8, x0 - 2.8, 17.4);
	}
	cairo_close_path(cr);
	ink_shape(cr, color);
	for (int i = 1; i < 4; i++) {
		double top = fmax(tops[i - 1], tops[i]) + r + 0.8;
		if (top < 18.6) {
			cairo_move_to(cr, x0 + i * w, top);
			cairo_line_to(cr, x0 + i * w, 19.6);
		}
	}
	cairo_set_source_rgba(cr, dark[0], dark[1], dark[2], 0.45);
	cairo_set_line_width(cr, 0.9);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_stroke(cr);
}

/* An arrow with a head at both ends, through the middle of the box. */
static void double_arrow(cairo_t *cr, const float *color, double degrees,
		double reach) {
	const double t = reach, h = reach - 5.2, a = 4.7, s = 1.5;
	cairo_save(cr);
	cairo_translate(cr, 16, 16);
	cairo_rotate(cr, degrees * M_PI / 180);
	cairo_move_to(cr, -t, 0);
	cairo_line_to(cr, -h, -a);
	cairo_line_to(cr, -h, -s);
	cairo_line_to(cr, h, -s);
	cairo_line_to(cr, h, -a);
	cairo_line_to(cr, t, 0);
	cairo_line_to(cr, h, a);
	cairo_line_to(cr, h, s);
	cairo_line_to(cr, -h, s);
	cairo_line_to(cr, -h, a);
	cairo_close_path(cr);
	cairo_restore(cr);
	ink_shape(cr, color);
}

static void four_arrows(cairo_t *cr, const float *color) {
	const double t = 11.4, h = 6.6, a = 4.3, s = 1.5;
	cairo_save(cr);
	cairo_translate(cr, 16, 16);
	for (int arm = 0; arm < 4; arm++) {
		if (arm == 0) {
			cairo_move_to(cr, -s, -s);
		}
		cairo_line_to(cr, -s, -h);
		cairo_line_to(cr, -a, -h);
		cairo_line_to(cr, 0, -t);
		cairo_line_to(cr, a, -h);
		cairo_line_to(cr, s, -h);
		cairo_line_to(cr, s, -s);
		cairo_rotate(cr, M_PI / 2);
	}
	cairo_close_path(cr);
	cairo_restore(cr);
	ink_shape(cr, color);
}

static void beam(cairo_t *cr, const float *color, bool sideways) {
	cairo_save(cr);
	if (sideways) {
		cairo_translate(cr, 16, 16);
		cairo_rotate(cr, M_PI / 2);
		cairo_translate(cr, -16, -16);
	}
	cairo_move_to(cr, 12.2, 6.4);
	cairo_curve_to(cr, 14.6, 6.4, 16, 7.0, 16, 8.8);
	cairo_line_to(cr, 16, 23.2);
	cairo_curve_to(cr, 16, 25.0, 14.6, 25.6, 12.2, 25.6);
	cairo_move_to(cr, 19.8, 6.4);
	cairo_curve_to(cr, 17.4, 6.4, 16, 7.0, 16, 8.8);
	cairo_move_to(cr, 16, 23.2);
	cairo_curve_to(cr, 16, 25.0, 17.4, 25.6, 19.8, 25.6);
	cairo_restore(cr);
	ink_line(cr, color, 1.5);
}

static void crosshair(cairo_t *cr, const float *color) {
	cairo_move_to(cr, 16, 5.5);
	cairo_line_to(cr, 16, 12.5);
	cairo_move_to(cr, 16, 19.5);
	cairo_line_to(cr, 16, 26.5);
	cairo_move_to(cr, 5.5, 16);
	cairo_line_to(cr, 12.5, 16);
	cairo_move_to(cr, 19.5, 16);
	cairo_line_to(cr, 26.5, 16);
	cairo_move_to(cr, 16, 16);
	cairo_line_to(cr, 16, 16);
	ink_line(cr, color, 1.4);
}

static void plus(cairo_t *cr, const float *color) {
	const double t = 8.6, s = 2.5;
	cairo_save(cr);
	cairo_translate(cr, 16, 16);
	for (int arm = 0; arm < 4; arm++) {
		if (arm == 0) {
			cairo_move_to(cr, -s, -s);
		}
		cairo_line_to(cr, -s, -t);
		cairo_line_to(cr, s, -t);
		cairo_line_to(cr, s, -s);
		cairo_rotate(cr, M_PI / 2);
	}
	cairo_close_path(cr);
	cairo_restore(cr);
	ink_shape(cr, color);
}

/* A ring, three quarters of it in the cursor's colour: something is busy. */
static void spinner(cairo_t *cr, const float *color, double x, double y,
		double radius, double width) {
	cairo_new_sub_path(cr);
	cairo_arc(cr, x, y, radius, 0, 2 * M_PI);
	ink_line(cr, pale, width);
	cairo_arc(cr, x, y, radius, -0.5 * M_PI, 0.85 * M_PI);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], 1);
	cairo_set_line_width(cr, width);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_BUTT);
	cairo_stroke(cr);
}

static void forbidden(cairo_t *cr, const float *color) {
	cairo_new_sub_path(cr);
	cairo_arc(cr, 16, 16, 8.4, 0, 2 * M_PI);
	cairo_move_to(cr, 10.1, 10.1);
	cairo_line_to(cr, 21.9, 21.9);
	ink_line(cr, color, 2.4);
}

/* A small round badge beside the arrow, ready for a mark at (x, y). */
static void badge(cairo_t *cr, const float *color, double x, double y) {
	cairo_new_sub_path(cr);
	cairo_arc(cr, x, y, 5.4, 0, 2 * M_PI);
	ink_shape(cr, color);
}

static void magnifier(cairo_t *cr, const float *color, bool in) {
	const double x = 13.6, y = 13.6, radius = 7.4;
	cairo_arc(cr, x, y, radius, 0, 2 * M_PI);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.82);
	cairo_fill(cr);
	cairo_new_sub_path(cr);
	cairo_arc(cr, x, y, radius, 0, 2 * M_PI);
	cairo_move_to(cr, x + 5.6, y + 5.6);
	cairo_line_to(cr, 26, 26);
	ink_line(cr, color, 2.3);
	cairo_move_to(cr, x - 3.4, y);
	cairo_line_to(cr, x + 3.4, y);
	if (in) {
		cairo_move_to(cr, x, y - 3.4);
		cairo_line_to(cr, x, y + 3.4);
	}
	detail(cr, 1.7);
}

struct drawing {
	int hot_x, hot_y;
};

/* Draw one shape in a 32x32 box and say where its hot spot is. */
static void draw(cairo_t *cr, enum qoo_shape shape, const float *color,
		int *hot_x, int *hot_y) {
	const double bx = 23.6, by = 22.2; // where a badge goes
	*hot_x = *hot_y = 16;
	switch (shape) {
	case QOO_SHAPE_TEXT:
		beam(cr, color, false);
		break;
	case QOO_SHAPE_VERTICAL_TEXT:
		beam(cr, color, true);
		break;
	case QOO_SHAPE_POINTER:
		hand(cr, color, (const double[]){3.6, 12.2, 12.8, 13.9}, false);
		*hot_x = 13, *hot_y = 4;
		break;
	case QOO_SHAPE_GRAB:
		hand(cr, color, (const double[]){8.4, 6.4, 7.2, 9.8}, false);
		*hot_x = 17, *hot_y = 14;
		break;
	case QOO_SHAPE_GRABBING:
		hand(cr, color, (const double[]){12.8, 11.8, 12.2, 13.4}, true);
		*hot_x = 17, *hot_y = 16;
		break;
	case QOO_SHAPE_MOVE:
		four_arrows(cr, color);
		break;
	case QOO_SHAPE_RESIZE_EW:
		double_arrow(cr, color, 0, 11.6);
		break;
	case QOO_SHAPE_RESIZE_NS:
		double_arrow(cr, color, 90, 11.6);
		break;
	case QOO_SHAPE_RESIZE_NWSE:
		double_arrow(cr, color, 45, 12.4);
		break;
	case QOO_SHAPE_RESIZE_NESW:
		double_arrow(cr, color, -45, 12.4);
		break;
	case QOO_SHAPE_COL_RESIZE:
	case QOO_SHAPE_ROW_RESIZE:
		cairo_save(cr);
		if (shape == QOO_SHAPE_ROW_RESIZE) {
			cairo_translate(cr, 16, 16);
			cairo_rotate(cr, M_PI / 2);
			cairo_translate(cr, -16, -16);
		}
		double_arrow(cr, color, 0, 11.6);
		cairo_move_to(cr, 16, 6.8);
		cairo_line_to(cr, 16, 25.2);
		cairo_restore(cr);
		ink_line(cr, color, 1.9);
		break;
	case QOO_SHAPE_CROSSHAIR:
		crosshair(cr, color);
		break;
	case QOO_SHAPE_CELL:
		plus(cr, color);
		break;
	case QOO_SHAPE_WAIT:
		spinner(cr, color, 16, 16, 8.2, 3.0);
		break;
	case QOO_SHAPE_NOT_ALLOWED:
		forbidden(cr, color);
		break;
	case QOO_SHAPE_ZOOM_IN:
	case QOO_SHAPE_ZOOM_OUT:
		magnifier(cr, color, shape == QOO_SHAPE_ZOOM_IN);
		*hot_x = *hot_y = 14;
		break;
	default:
		arrow(cr, color);
		*hot_x = 4, *hot_y = 3;
		break;
	}
	switch (shape) {
	case QOO_SHAPE_PROGRESS:
		spinner(cr, color, bx, by, 4.3, 2.2);
		break;
	case QOO_SHAPE_HELP:
		badge(cr, color, bx, by);
		cairo_arc(cr, bx, by - 1.5, 1.9, 1.05 * M_PI, 2.3 * M_PI);
		cairo_line_to(cr, bx, by + 1.2);
		cairo_move_to(cr, bx, by + 3.3);
		cairo_line_to(cr, bx, by + 3.3);
		detail(cr, 1.5);
		break;
	case QOO_SHAPE_COPY:
		badge(cr, color, bx, by);
		cairo_move_to(cr, bx - 2.7, by);
		cairo_line_to(cr, bx + 2.7, by);
		cairo_move_to(cr, bx, by - 2.7);
		cairo_line_to(cr, bx, by + 2.7);
		detail(cr, 1.6);
		break;
	case QOO_SHAPE_ALIAS:
		badge(cr, color, bx, by);
		cairo_move_to(cr, bx - 2.2, by + 2.2);
		cairo_line_to(cr, bx + 2.1, by - 2.1);
		cairo_move_to(cr, bx - 1.2, by - 2.1);
		cairo_line_to(cr, bx + 2.1, by - 2.1);
		cairo_line_to(cr, bx + 2.1, by + 1.2);
		detail(cr, 1.5);
		break;
	case QOO_SHAPE_CONTEXT_MENU:
		cairo_rectangle(cr, bx - 4.6, by - 5.0, 9.6, 10.4);
		ink_shape(cr, color);
		for (int line = -1; line <= 1; line++) {
			cairo_move_to(cr, bx - 2.3, by + 0.2 + line * 2.7);
			cairo_line_to(cr, bx + 2.7, by + 0.2 + line * 2.7);
		}
		detail(cr, 1.2);
		break;
	default:
		break;
	}
}

/* ---- names ------------------------------------------------------------- */

/* Every name a pointer image goes by: the ones apps ask for (the CSS
 * names), then the older X11 ones. The first name of a shape is its own. */
static const struct {
	const char *name;
	enum qoo_shape shape;
} names[] = {
	{"default", QOO_SHAPE_ARROW}, {"left_ptr", QOO_SHAPE_ARROW},
	{"arrow", QOO_SHAPE_ARROW}, {"top_left_arrow", QOO_SHAPE_ARROW},
	{"text", QOO_SHAPE_TEXT}, {"xterm", QOO_SHAPE_TEXT},
	{"ibeam", QOO_SHAPE_TEXT},
	{"vertical-text", QOO_SHAPE_VERTICAL_TEXT},
	{"pointer", QOO_SHAPE_POINTER}, {"hand1", QOO_SHAPE_POINTER},
	{"hand2", QOO_SHAPE_POINTER}, {"pointing_hand", QOO_SHAPE_POINTER},
	{"grab", QOO_SHAPE_GRAB}, {"openhand", QOO_SHAPE_GRAB},
	{"hand", QOO_SHAPE_GRAB},
	{"grabbing", QOO_SHAPE_GRABBING}, {"closedhand", QOO_SHAPE_GRABBING},
	{"dnd-move", QOO_SHAPE_GRABBING}, {"dnd-none", QOO_SHAPE_GRABBING},
	{"move", QOO_SHAPE_MOVE}, {"all-scroll", QOO_SHAPE_MOVE},
	{"all-resize", QOO_SHAPE_MOVE}, {"fleur", QOO_SHAPE_MOVE},
	{"size_all", QOO_SHAPE_MOVE},
	{"ew-resize", QOO_SHAPE_RESIZE_EW}, {"e-resize", QOO_SHAPE_RESIZE_EW},
	{"w-resize", QOO_SHAPE_RESIZE_EW}, {"left_side", QOO_SHAPE_RESIZE_EW},
	{"right_side", QOO_SHAPE_RESIZE_EW},
	{"sb_h_double_arrow", QOO_SHAPE_RESIZE_EW},
	{"h_double_arrow", QOO_SHAPE_RESIZE_EW}, {"size_hor", QOO_SHAPE_RESIZE_EW},
	{"ns-resize", QOO_SHAPE_RESIZE_NS}, {"n-resize", QOO_SHAPE_RESIZE_NS},
	{"s-resize", QOO_SHAPE_RESIZE_NS}, {"top_side", QOO_SHAPE_RESIZE_NS},
	{"bottom_side", QOO_SHAPE_RESIZE_NS},
	{"sb_v_double_arrow", QOO_SHAPE_RESIZE_NS},
	{"v_double_arrow", QOO_SHAPE_RESIZE_NS}, {"size_ver", QOO_SHAPE_RESIZE_NS},
	{"nwse-resize", QOO_SHAPE_RESIZE_NWSE},
	{"nw-resize", QOO_SHAPE_RESIZE_NWSE}, {"se-resize", QOO_SHAPE_RESIZE_NWSE},
	{"top_left_corner", QOO_SHAPE_RESIZE_NWSE},
	{"bottom_right_corner", QOO_SHAPE_RESIZE_NWSE},
	{"size_fdiag", QOO_SHAPE_RESIZE_NWSE},
	{"nesw-resize", QOO_SHAPE_RESIZE_NESW},
	{"ne-resize", QOO_SHAPE_RESIZE_NESW}, {"sw-resize", QOO_SHAPE_RESIZE_NESW},
	{"top_right_corner", QOO_SHAPE_RESIZE_NESW},
	{"bottom_left_corner", QOO_SHAPE_RESIZE_NESW},
	{"size_bdiag", QOO_SHAPE_RESIZE_NESW},
	{"col-resize", QOO_SHAPE_COL_RESIZE}, {"split_h", QOO_SHAPE_COL_RESIZE},
	{"row-resize", QOO_SHAPE_ROW_RESIZE}, {"split_v", QOO_SHAPE_ROW_RESIZE},
	{"crosshair", QOO_SHAPE_CROSSHAIR}, {"cross", QOO_SHAPE_CROSSHAIR},
	{"tcross", QOO_SHAPE_CROSSHAIR},
	{"cell", QOO_SHAPE_CELL}, {"plus", QOO_SHAPE_CELL},
	{"wait", QOO_SHAPE_WAIT}, {"watch", QOO_SHAPE_WAIT},
	{"progress", QOO_SHAPE_PROGRESS}, {"left_ptr_watch", QOO_SHAPE_PROGRESS},
	{"half-busy", QOO_SHAPE_PROGRESS},
	{"not-allowed", QOO_SHAPE_NOT_ALLOWED}, {"no-drop", QOO_SHAPE_NOT_ALLOWED},
	{"dnd-no-drop", QOO_SHAPE_NOT_ALLOWED},
	{"crossed_circle", QOO_SHAPE_NOT_ALLOWED},
	{"forbidden", QOO_SHAPE_NOT_ALLOWED}, {"circle", QOO_SHAPE_NOT_ALLOWED},
	{"help", QOO_SHAPE_HELP}, {"question_arrow", QOO_SHAPE_HELP},
	{"whats_this", QOO_SHAPE_HELP}, {"left_ptr_help", QOO_SHAPE_HELP},
	{"dnd-ask", QOO_SHAPE_HELP},
	{"context-menu", QOO_SHAPE_CONTEXT_MENU},
	{"copy", QOO_SHAPE_COPY}, {"dnd-copy", QOO_SHAPE_COPY},
	{"alias", QOO_SHAPE_ALIAS}, {"dnd-link", QOO_SHAPE_ALIAS},
	{"link", QOO_SHAPE_ALIAS},
	{"zoom-in", QOO_SHAPE_ZOOM_IN}, {"zoom-out", QOO_SHAPE_ZOOM_OUT},
};
#define NNAMES (sizeof(names) / sizeof(names[0]))

/* The shape for a name; the arrow for a name nobody knows. */
enum qoo_shape qoo_shape_from_name(const char *name) {
	for (size_t i = 0; name && i < NNAMES; i++) {
		if (!strcmp(names[i].name, name)) {
			return names[i].shape;
		}
	}
	return QOO_SHAPE_ARROW;
}

const char *qoo_shape_name(enum qoo_shape shape) {
	for (size_t i = 0; i < NNAMES; i++) {
		if (names[i].shape == shape) {
			return names[i].name;
		}
	}
	return "default";
}

/* The pointer for dragging these edges of a window. */
enum qoo_shape qoo_shape_for_edges(uint32_t edges) {
	bool across = edges & (WLR_EDGE_LEFT | WLR_EDGE_RIGHT);
	bool along = edges & (WLR_EDGE_TOP | WLR_EDGE_BOTTOM);
	if (across && along) {
		bool top = edges & WLR_EDGE_TOP, left = edges & WLR_EDGE_LEFT;
		return top == left ? QOO_SHAPE_RESIZE_NWSE : QOO_SHAPE_RESIZE_NESW;
	}
	return across ? QOO_SHAPE_RESIZE_EW :
		along ? QOO_SHAPE_RESIZE_NS : QOO_SHAPE_ARROW;
}

/* ---- images for the compositor's own cursors --------------------------- */

static double zoom = 1.0; // cursor_size / 24

double qoo_pointer_zoom(void) {
	return zoom;
}

/* Another size for qoo's own pointers (24 is the ordinary one). */
void qoo_pointer_set_size(int size) {
	zoom = (size < 8 ? 24 : size > 256 ? 256 : size) / 24.0;
}

struct shape {
	enum qoo_shape shape;
	float color[4];
	double zoom;
};

static int drawn_hot[2]; // of the one that was drawn last

static void shape_draw(cairo_t *cr, const void *with) {
	const struct shape *shape = with;
	cairo_scale(cr, shape->zoom, shape->zoom);
	draw(cr, shape->shape, shape->color, &drawn_hot[0], &drawn_hot[1]);
}

/* One shape in one colour, at the drawing scale. The hot spot comes back in
 * layout units. */
struct wlr_buffer *qoo_draw_shape(enum qoo_shape shape, const float color[4],
		int *hot_x, int *hot_y) {
	struct shape with = {.shape = shape, .zoom = zoom};
	memcpy(with.color, color, sizeof(with.color));
	int size = (int)ceil(CANVAS * zoom);
	struct wlr_buffer *buffer = qoo_draw_with(size, size, shape_draw, &with, sizeof(with));
	*hot_x = (int)round(drawn_hot[0] * zoom);
	*hot_y = (int)round(drawn_hot[1] * zoom);
	return buffer;
}

/* ---- the same drawings as an Xcursor theme ----------------------------- */

static void put32(FILE *out, uint32_t value) {
	uint8_t bytes[4] = {value & 0xff, (value >> 8) & 0xff,
		(value >> 16) & 0xff, (value >> 24) & 0xff};
	fwrite(bytes, 1, 4, out);
}

/* One cursor file holding the shape at several sizes. */
static bool write_xcursor(const char *path, enum qoo_shape shape) {
	static const double scales[] = {1, 1.5, 2, 3};
	enum { NSIZES = sizeof(scales) / sizeof(scales[0]) };
	const float ink[4] = {0.11f, 0.11f, 0.13f, 1.0f};
	FILE *out = fopen(path, "wb");
	if (!out) {
		return false;
	}
	fwrite("Xcur", 1, 4, out);
	put32(out, 16);      // header size
	put32(out, 0x10000); // file version
	put32(out, NSIZES);
	uint32_t position = 16 + NSIZES * 12;
	for (int i = 0; i < NSIZES; i++) {
		uint32_t pixels = (uint32_t)(CANVAS * scales[i]);
		put32(out, 0xfffd0002); // an image
		put32(out, (uint32_t)(24 * scales[i])); // its nominal size
		put32(out, position);
		position += 36 + pixels * pixels * 4;
	}
	for (int i = 0; i < NSIZES; i++) {
		int pixels = (int)(CANVAS * scales[i]);
		cairo_surface_t *surface =
			cairo_image_surface_create(CAIRO_FORMAT_ARGB32, pixels, pixels);
		cairo_t *cr = cairo_create(surface);
		cairo_scale(cr, scales[i], scales[i]);
		int hot_x, hot_y;
		draw(cr, shape, ink, &hot_x, &hot_y);
		cairo_destroy(cr);
		cairo_surface_flush(surface);
		put32(out, 36);
		put32(out, 0xfffd0002);
		put32(out, (uint32_t)(24 * scales[i]));
		put32(out, 1); // image version
		put32(out, (uint32_t)pixels);
		put32(out, (uint32_t)pixels);
		put32(out, (uint32_t)round(hot_x * scales[i]));
		put32(out, (uint32_t)round(hot_y * scales[i]));
		put32(out, 0); // not animated
		const uint8_t *data = cairo_image_surface_get_data(surface);
		int stride = cairo_image_surface_get_stride(surface);
		for (int y = 0; data && y < pixels; y++) {
			const uint32_t *row = (const uint32_t *)(const void *)(data + y * stride);
			for (int x = 0; x < pixels; x++) {
				put32(out, row[x]);
			}
		}
		cairo_surface_destroy(surface);
	}
	bool ok = !ferror(out);
	return fclose(out) == 0 && ok;
}

/* Write the theme under dir (as dir/qoo/cursors/...). Apps that paint their
 * own pointer load it by name, and so match the ones qoo draws. */
static bool write_theme(const char *dir) {
	char path[512], target[512];
	snprintf(path, sizeof(path), "%s/qoo", dir);
	if ((mkdir(dir, 0700) && errno != EEXIST) ||
			(mkdir(path, 0700) && errno != EEXIST)) {
		return false;
	}
	snprintf(path, sizeof(path), "%s/qoo/cursors", dir);
	if (mkdir(path, 0700) && errno != EEXIST) {
		return false;
	}
	snprintf(path, sizeof(path), "%s/qoo/index.theme", dir);
	FILE *index = fopen(path, "w");
	if (!index) {
		return false;
	}
	fputs("[Icon Theme]\nName=qoo\nComment=The pointers qoo draws\n", index);
	fclose(index);
	for (size_t i = 0; i < NNAMES; i++) {
		snprintf(path, sizeof(path), "%s/qoo/cursors/%s", dir, names[i].name);
		const char *own = qoo_shape_name(names[i].shape);
		if (own == names[i].name) {
			/* Written beside its place and moved in, so that an app never
			 * reads half a file. */
			snprintf(target, sizeof(target), "%s/qoo/cursors/.%s.%d", dir,
				own, (int)getpid());
			if (!write_xcursor(target, names[i].shape) || rename(target, path)) {
				unlink(target);
				return false;
			}
		} else {
			unlink(path);
			if (symlink(own, path) && errno != EEXIST) {
				return false;
			}
		}
	}
	return true;
}

/* Settle the pointer size, and unless a theme was asked for, give the
 * programs qoo starts its own. */
void qoo_pointer_init(void) {
	const char *size = getenv("XCURSOR_SIZE");
	if (size && atoi(size) >= 8) {
		zoom = fmin(atoi(size), 256) / 24.0;
	} else {
		setenv("XCURSOR_SIZE", "24", true);
	}
	const char *runtime = getenv("XDG_RUNTIME_DIR");
	if (getenv("XCURSOR_THEME") || !runtime) {
		return;
	}
	char dir[400], search[1024];
	snprintf(dir, sizeof(dir), "%s/qoo-cursors", runtime);
	if (!write_theme(dir)) {
		wlr_log(WLR_ERROR, "could not write the pointer theme to %s", dir);
		return;
	}
	const char *existing = getenv("XCURSOR_PATH");
	snprintf(search, sizeof(search), "%s:%s", dir, existing ? existing :
		"~/.local/share/icons:~/.icons:/usr/share/icons:/usr/share/pixmaps");
	setenv("XCURSOR_PATH", search, true);
	setenv("XCURSOR_THEME", "qoo", true);
}
