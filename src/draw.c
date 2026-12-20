/* Small cairo-backed buffers: text labels and the coloured cursor arrows. */
#include <cairo.h>
#include <drm_fourcc.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/interfaces/wlr_buffer.h>

#include "qoo.h"
#include "shell.h"

struct qoo_buffer {
	struct wlr_buffer base;
	cairo_surface_t *surface;
	int width, height; // in layout units; the pixels are draw_scale times that
};

/* Everything the compositor draws itself is rendered at the scale of the
 * densest screen, so it stays sharp on HiDPI displays. */
static double draw_scale = 1.0;

void qoo_draw_set_scale(double scale) {
	draw_scale = scale >= 1.0 ? scale : 1.0;
}

double qoo_draw_scale(void) {
	return draw_scale;
}

static void buffer_destroy(struct wlr_buffer *wlr_buffer) {
	struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
	wlr_buffer_finish(wlr_buffer);
	cairo_surface_destroy(buffer->surface);
	free(buffer);
}

static bool buffer_begin_data_ptr_access(struct wlr_buffer *wlr_buffer,
		uint32_t flags, void **data, uint32_t *format, size_t *stride) {
	struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
	if (flags & WLR_BUFFER_DATA_PTR_ACCESS_WRITE) {
		return false;
	}
	*data = cairo_image_surface_get_data(buffer->surface);
	*stride = cairo_image_surface_get_stride(buffer->surface);
	*format = DRM_FORMAT_ARGB8888;
	return true;
}

static void buffer_end_data_ptr_access(struct wlr_buffer *wlr_buffer) {
}

static const struct wlr_buffer_impl buffer_impl = {
	.destroy = buffer_destroy,
	.begin_data_ptr_access = buffer_begin_data_ptr_access,
	.end_data_ptr_access = buffer_end_data_ptr_access,
};

/* A width x height image (layout units). Draw on it in those units: the
 * surface carries the scale. */
static struct qoo_buffer *buffer_create(int width, int height) {
	struct qoo_buffer *buffer = calloc(1, sizeof(*buffer));
	if (!buffer) {
		return NULL;
	}
	int pw = (int)ceil(width * draw_scale), ph = (int)ceil(height * draw_scale);
	buffer->width = width;
	buffer->height = height;
	buffer->surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, pw, ph);
	if (cairo_surface_status(buffer->surface) != CAIRO_STATUS_SUCCESS) {
		cairo_surface_destroy(buffer->surface);
		free(buffer);
		return NULL;
	}
	cairo_surface_set_device_scale(buffer->surface, draw_scale, draw_scale);
	wlr_buffer_init(&buffer->base, &buffer_impl, pw, ph);
	return buffer;
}

/* The size of one of our images in layout units. */
void qoo_buffer_size(struct wlr_buffer *wlr_buffer, int *width, int *height) {
	if (wlr_buffer && wlr_buffer->impl == &buffer_impl) {
		struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
		*width = buffer->width;
		*height = buffer->height;
	} else {
		*width = wlr_buffer ? wlr_buffer->width : 0;
		*height = wlr_buffer ? wlr_buffer->height : 0;
	}
}

/* Show one of our images in a scene node at its intended size. */
void qoo_scene_set_buffer(struct wlr_scene_buffer *node,
		struct wlr_buffer *buffer) {
	wlr_scene_buffer_set_buffer(node, buffer);
	int width, height;
	qoo_buffer_size(buffer, &width, &height);
	wlr_scene_buffer_set_dest_size(node, width, height);
}

void qoo_rounded_rect(cairo_t *cr, double x, double y, double w, double h,
		double r) {
	cairo_new_sub_path(cr);
	cairo_arc(cr, x + w - r, y + r, r, -1.5708, 0);
	cairo_arc(cr, x + w - r, y + h - r, r, 0, 1.5708);
	cairo_arc(cr, x + r, y + h - r, r, 1.5708, 3.14159);
	cairo_arc(cr, x + r, y + r, r, 3.14159, 4.71239);
	cairo_close_path(cr);
}

/*
 * Render one line of text. With bg set, the text sits on a rounded pill of
 * that colour. max_width (>0) ellipsizes. Returns a buffer the caller owns
 * (wlr_buffer_drop() it once it has been handed to the scene).
 */
struct wlr_buffer *qoo_draw_text(const char *text, const char *font,
		const float fg[4], const float *bg, int max_width, int pad_x,
		int pad_y) {
	cairo_surface_t *probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
	cairo_t *probe_cr = cairo_create(probe);
	PangoLayout *layout = pango_cairo_create_layout(probe_cr);
	PangoFontDescription *desc = pango_font_description_from_string(font);
	pango_layout_set_font_description(layout, desc);
	pango_layout_set_text(layout, text, -1);
	if (max_width > 0) {
		int inner = max_width - 2 * pad_x;
		pango_layout_set_width(layout, (inner > 1 ? inner : 1) * PANGO_SCALE);
		pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_END);
	}
	int tw = 0, th = 0;
	pango_layout_get_pixel_size(layout, &tw, &th);
	int width = tw + 2 * pad_x, height = th + 2 * pad_y;
	if (width < 1) width = 1;
	if (height < 1) height = 1;

	struct qoo_buffer *buffer = buffer_create(width, height);
	if (buffer) {
		cairo_t *cr = cairo_create(buffer->surface);
		if (bg) {
			double r = height / 2.0 < 6 ? height / 2.0 : 6;
			qoo_rounded_rect(cr, 0, 0, width, height, r);
			cairo_set_source_rgba(cr, bg[0], bg[1], bg[2], bg[3]);
			cairo_fill(cr);
		}
		cairo_set_source_rgba(cr, fg[0], fg[1], fg[2], fg[3]);
		cairo_move_to(cr, pad_x, pad_y);
		pango_cairo_update_layout(cr, layout);
		pango_cairo_show_layout(cr, layout);
		cairo_destroy(cr);
		cairo_surface_flush(buffer->surface);
	}

	pango_font_description_free(desc);
	g_object_unref(layout);
	cairo_destroy(probe_cr);
	cairo_surface_destroy(probe);
	return buffer ? &buffer->base : NULL;
}

/* A classic arrow pointer filled with the cursor's colour. Hotspot is (2,2). */
struct wlr_buffer *qoo_draw_arrow(const float color[4]) {
	struct qoo_buffer *buffer = buffer_create(28, 28);
	if (!buffer) {
		return NULL;
	}
	cairo_t *cr = cairo_create(buffer->surface);
	cairo_translate(cr, 2, 2);
	cairo_move_to(cr, 0, 0);
	cairo_line_to(cr, 0, 19);
	cairo_line_to(cr, 5, 14.5);
	cairo_line_to(cr, 9, 23);
	cairo_line_to(cr, 12.5, 21.3);
	cairo_line_to(cr, 8.5, 13);
	cairo_line_to(cr, 15, 13);
	cairo_close_path(cr);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_source_rgba(cr, 0, 0, 0, 0.9);
	cairo_set_line_width(cr, 3.4);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 1);
	cairo_set_line_width(cr, 1.6);
	cairo_stroke_preserve(cr);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], 1);
	cairo_fill(cr);
	cairo_destroy(cr);
	cairo_surface_flush(buffer->surface);
	return &buffer->base;
}

/* ---- free-form drawing (panel, launcher, wallpaper) ------------------- */

/* Start drawing a width x height image. Finish with qoo_canvas_end(), then
 * hand *buffer to the scene and wlr_buffer_drop() it. */
cairo_t *qoo_canvas_begin(int width, int height, struct wlr_buffer **buffer) {
	struct qoo_buffer *qbuf = buffer_create(width > 0 ? width : 1,
		height > 0 ? height : 1);
	if (!qbuf) {
		*buffer = NULL;
		return NULL;
	}
	*buffer = &qbuf->base;
	return cairo_create(qbuf->surface);
}

void qoo_canvas_end(cairo_t *cr) {
	cairo_surface_t *surface = cairo_get_target(cr);
	cairo_destroy(cr);
	cairo_surface_flush(surface);
}

static PangoLayout *text_layout(cairo_t *cr, const char *font, const char *text,
		int max_width) {
	PangoLayout *layout = pango_cairo_create_layout(cr);
	PangoFontDescription *desc = pango_font_description_from_string(font);
	pango_layout_set_font_description(layout, desc);
	pango_font_description_free(desc);
	pango_layout_set_text(layout, text, -1);
	if (max_width > 0) {
		pango_layout_set_width(layout, max_width * PANGO_SCALE);
		pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_END);
	}
	return layout;
}

void qoo_text_size(const char *font, const char *text, int max_width,
		int *width, int *height) {
	static cairo_surface_t *probe;
	if (!probe) {
		probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
	}
	cairo_t *cr = cairo_create(probe);
	PangoLayout *layout = text_layout(cr, font, text, max_width);
	pango_layout_get_pixel_size(layout, width, height);
	g_object_unref(layout);
	cairo_destroy(cr);
}

/* Draw one line of text with its top-left at (x, y). Returns its width. */
int qoo_text_draw(cairo_t *cr, const char *font, const char *text, double x,
		double y, int max_width, const float rgba[4]) {
	PangoLayout *layout = text_layout(cr, font, text, max_width);
	int width = 0, height = 0;
	pango_layout_get_pixel_size(layout, &width, &height);
	cairo_set_source_rgba(cr, rgba[0], rgba[1], rgba[2], rgba[3]);
	cairo_move_to(cr, x, y);
	pango_cairo_show_layout(cr, layout);
	g_object_unref(layout);
	return width;
}

/*
 * Draw a paragraph, wrapped to `width` and cut off (with an ellipsis) after
 * max_lines. Returns its height. With cr NULL it only measures.
 */
int qoo_text_block(cairo_t *cr, const char *font, const char *text, double x,
		double y, int width, int max_lines, const float *rgba) {
	static cairo_surface_t *probe;
	cairo_t *use = cr;
	if (!use) {
		if (!probe) {
			probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
		}
		use = cairo_create(probe);
	}
	PangoLayout *layout = text_layout(use, font, text, width);
	pango_layout_set_wrap(layout, PANGO_WRAP_WORD_CHAR);
	pango_layout_set_height(layout, -max_lines);
	int w = 0, h = 0;
	pango_layout_get_pixel_size(layout, &w, &h);
	if (cr) {
		cairo_set_source_rgba(cr, rgba[0], rgba[1], rgba[2], rgba[3]);
		cairo_move_to(cr, x, y);
		pango_cairo_show_layout(cr, layout);
	} else {
		cairo_destroy(use);
	}
	g_object_unref(layout);
	return h;
}

/* A rounded tile carrying the first letter of a name, tinted by the name:
 * the stand-in for an app that has no icon. */
void qoo_draw_letter_tile(cairo_t *cr, const char *name, double x, double y,
		double size) {
	static const float tints[][3] = {
		{0.33f, 0.55f, 0.90f}, {0.90f, 0.52f, 0.25f}, {0.32f, 0.70f, 0.48f},
		{0.82f, 0.40f, 0.62f}, {0.58f, 0.47f, 0.88f}, {0.80f, 0.68f, 0.25f},
		{0.28f, 0.68f, 0.72f}, {0.85f, 0.38f, 0.36f},
	};
	if (!name || !name[0]) {
		name = "?";
	}
	unsigned hash = 5381;
	for (const char *p = name; *p; p++) {
		hash = hash * 33 + (unsigned char)*p;
	}
	const float *tint = tints[hash % (sizeof(tints) / sizeof(tints[0]))];
	qoo_rounded_rect(cr, x, y, size, size, size / 4);
	cairo_set_source_rgb(cr, tint[0], tint[1], tint[2]);
	cairo_fill(cr);

	char letter[8] = {0};
	size_t len = 1;
	unsigned char first = (unsigned char)name[0];
	if (first >= 0xf0) len = 4;
	else if (first >= 0xe0) len = 3;
	else if (first >= 0xc0) len = 2;
	memcpy(letter, name, strnlen(name, len));
	if (letter[0] >= 'a' && letter[0] <= 'z') {
		letter[0] -= 32;
	}
	char font[32];
	snprintf(font, sizeof(font), "Sans Bold %d", (int)(size * 0.42));
	int tw, th;
	qoo_text_size(font, letter, 0, &tw, &th);
	const float white[4] = {1, 1, 1, 0.96f};
	qoo_text_draw(cr, font, letter, x + (size - tw) / 2.0, y + (size - th) / 2.0,
		0, white);
}
