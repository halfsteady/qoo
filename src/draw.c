/* Small cairo-backed buffers: text labels and the coloured cursor arrows. */
#include <cairo.h>
#include <drm_fourcc.h>
#include <pango/pangocairo.h>
#include <stdlib.h>
#include <wlr/interfaces/wlr_buffer.h>

#include "qoo.h"

struct qoo_buffer {
	struct wlr_buffer base;
	cairo_surface_t *surface;
};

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

static struct qoo_buffer *buffer_create(int width, int height) {
	struct qoo_buffer *buffer = calloc(1, sizeof(*buffer));
	if (!buffer) {
		return NULL;
	}
	buffer->surface =
		cairo_image_surface_create(CAIRO_FORMAT_ARGB32, width, height);
	if (cairo_surface_status(buffer->surface) != CAIRO_STATUS_SUCCESS) {
		cairo_surface_destroy(buffer->surface);
		free(buffer);
		return NULL;
	}
	wlr_buffer_init(&buffer->base, &buffer_impl, width, height);
	return buffer;
}

static void rounded_rect(cairo_t *cr, double x, double y, double w, double h,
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
			rounded_rect(cr, 0, 0, width, height, r);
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
