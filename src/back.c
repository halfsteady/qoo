/*
 * What was open before a restart, as a picture of each desktop: where every window was
 * and, by its colour, whose. (What is offered is in reopen.c; the card that has these
 * pictures, and the buttons, is a sheet.)
 */
#include <math.h>

#include "shell.h"

#define INSET 5

static void grow(struct wlr_box *all, const struct wlr_box *b) {
	int right = fmax(all->x + all->width, b->x + b->width);
	int bottom = fmax(all->y + all->height, b->y + b->height);
	all->x = fmin(all->x, b->x);
	all->y = fmin(all->y, b->y);
	all->width = right - all->x;
	all->height = bottom - all->y;
}

/* `from` up to `to` are on one desktop; `lit` (or -1) is the one that is pointed at. */
void qoo_back_picture(cairo_t *cr, const struct qoo_back *items, int from, int to, int lit,
		double x, double y, double width, double height) {
	/* The screen as it is. An infinite desktop only as far as there was something on it,
	 * which may be a long way from where it began; and no closer than on a screen. */
	const struct wlr_box *screen = &items[from].screen;
	struct wlr_box all = items[from].plane ? items[from].box : *screen;
	for (int i = from; i < to; i++) {
		grow(&all, &items[i].box);
	}
	struct wlr_box middle = {all.x + (all.width - screen->width) / 2,
		all.y + (all.height - screen->height) / 2, screen->width, screen->height};
	if (all.width < middle.width) {
		all.x = middle.x;
		all.width = middle.width;
	}
	if (all.height < middle.height) {
		all.y = middle.y;
		all.height = middle.height;
	}
	double scale = fmin((width - 2 * INSET) / all.width, (height - 2 * INSET) / all.height);
	double left = x + (width - all.width * scale) / 2 - all.x * scale;
	double top = y + (height - all.height * scale) / 2 - all.y * scale;

	cairo_save(cr);
	qoo_rounded_rect(cr, x, y, width, height, 8);
	cairo_pattern_t *sky = cairo_pattern_create_linear(x, y, x + width, y + height);
	cairo_pattern_add_color_stop_rgb(sky, 0, 0.10, 0.16, 0.24);
	cairo_pattern_add_color_stop_rgb(sky, 1, 0.17, 0.13, 0.27);
	cairo_set_source(cr, sky);
	cairo_fill_preserve(cr);
	cairo_pattern_destroy(sky);
	cairo_clip(cr);
	/* (The one that is pointed at last, so that nothing is over it.) */
	for (int k = from; k <= to; k++) {
		int i = k < to ? k : lit;
		if (i < from || i >= to || (k < to && i == lit)) {
			continue;
		}
		const struct qoo_back *b = &items[i];
		double w = fmax(b->box.width * scale, 10), h = fmax(b->box.height * scale, 9);
		double wx = left + b->box.x * scale, wy = top + b->box.y * scale;
		const float *c = b->color;
		cairo_push_group(cr);
		qoo_rounded_rect(cr, wx + 0.75, wy + 0.75, w - 1.5, h - 1.5, 3);
		cairo_set_source_rgb(cr, 0.13 + c[0] * (i == lit ? 0.40 : 0.12),
			0.14 + c[1] * (i == lit ? 0.40 : 0.12), 0.18 + c[2] * (i == lit ? 0.40 : 0.12));
		cairo_fill_preserve(cr);
		cairo_set_source_rgb(cr, c[0], c[1], c[2]);
		cairo_set_line_width(cr, i == lit ? 2 : 1.25);
		cairo_stroke(cr);
		double icon = fmin(fmin(w, h) * 0.62, 22);
		if (icon >= 7 && !b->blank) {
			qoo_icon_draw(cr, b->icon, b->name, wx + (w - icon) / 2, wy + (h - icon) / 2, icon);
		}
		cairo_pop_group_to_source(cr);
		cairo_paint_with_alpha(cr, b->done ? 0.30 : 1);
	}
	cairo_restore(cr);
	qoo_rounded_rect(cr, x + 0.5, y + 0.5, width - 1, height - 1, 8);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
}
