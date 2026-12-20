/*
 * The desktop background: QOO_WALLPAPER (a PNG, scaled to cover the screen),
 * or a generated gradient.
 */
#include <pixman.h>
#include <stdlib.h>

#include "shell.h"

static void paint_generated(cairo_t *cr, int w, int h) {
	cairo_pattern_t *base = cairo_pattern_create_linear(0, 0, w, h);
	cairo_pattern_add_color_stop_rgb(base, 0.0, 0.070, 0.090, 0.160);
	cairo_pattern_add_color_stop_rgb(base, 0.55, 0.095, 0.105, 0.200);
	cairo_pattern_add_color_stop_rgb(base, 1.0, 0.150, 0.100, 0.215);
	cairo_set_source(cr, base);
	cairo_paint(cr);
	cairo_pattern_destroy(base);

	/* Two soft glows give it some depth. */
	struct { double x, y, r, red, green, blue, alpha; } glows[] = {
		{w * 0.14, h * 0.92, h * 0.85, 0.10, 0.42, 0.50, 0.42},
		{w * 0.90, h * 0.10, h * 0.75, 0.30, 0.28, 0.72, 0.36},
	};
	for (size_t i = 0; i < sizeof(glows) / sizeof(glows[0]); i++) {
		cairo_pattern_t *glow = cairo_pattern_create_radial(glows[i].x,
			glows[i].y, 0, glows[i].x, glows[i].y, glows[i].r);
		cairo_pattern_add_color_stop_rgba(glow, 0, glows[i].red, glows[i].green,
			glows[i].blue, glows[i].alpha);
		cairo_pattern_add_color_stop_rgba(glow, 1, glows[i].red, glows[i].green,
			glows[i].blue, 0);
		cairo_set_source(cr, glow);
		cairo_paint(cr);
		cairo_pattern_destroy(glow);
	}
}

/* A little noise hides the banding a dark 8-bit gradient otherwise shows. */
static void dither(cairo_surface_t *surface) {
	cairo_surface_flush(surface);
	unsigned char *data = cairo_image_surface_get_data(surface);
	int stride = cairo_image_surface_get_stride(surface);
	int w = cairo_image_surface_get_width(surface);
	int h = cairo_image_surface_get_height(surface);
	uint32_t state = 0x9e3779b9u;
	for (int y = 0; y < h; y++) {
		unsigned char *row = data + (size_t)y * stride;
		for (int x = 0; x < w; x++) {
			state ^= state << 13;
			state ^= state >> 17;
			state ^= state << 5;
			int noise = (int)(state & 3) - 1; // -1 .. 2
			for (int c = 0; c < 3; c++) {
				int v = row[x * 4 + c] + noise;
				row[x * 4 + c] = v < 0 ? 0 : v > 255 ? 255 : v;
			}
		}
	}
	cairo_surface_mark_dirty(surface);
}

static bool paint_image(cairo_t *cr, const char *path, int w, int h) {
	cairo_surface_t *image = cairo_image_surface_create_from_png(path);
	if (cairo_surface_status(image) != CAIRO_STATUS_SUCCESS) {
		wlr_log(WLR_ERROR, "wallpaper: cannot read %s (PNG only)", path);
		cairo_surface_destroy(image);
		return false;
	}
	double iw = cairo_image_surface_get_width(image);
	double ih = cairo_image_surface_get_height(image);
	double scale = w / iw > h / ih ? w / iw : h / ih;
	cairo_save(cr);
	cairo_translate(cr, (w - iw * scale) / 2, (h - ih * scale) / 2);
	cairo_scale(cr, scale, scale);
	cairo_set_source_surface(cr, image, 0, 0);
	cairo_paint(cr);
	cairo_restore(cr);
	cairo_surface_destroy(image);
	return true;
}

/* (Re)draw the background: every screen gets the whole picture. */
void qoo_wallpaper_update(struct qoo_server *server) {
	struct wlr_box box;
	wlr_output_layout_get_box(server->output_layout, NULL, &box);
	if (box.width <= 0 || box.height <= 0) {
		return;
	}
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(box.width, box.height, &buffer);
	if (!cr) {
		return;
	}
	const char *path = getenv("QOO_WALLPAPER");
	bool generated = false;
	cairo_set_source_rgb(cr, 0.07, 0.09, 0.16); // between screens, if anywhere
	cairo_paint(cr);
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_box screen;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output,
			&screen);
		if (wlr_box_empty(&screen)) {
			continue;
		}
		cairo_save(cr);
		cairo_translate(cr, screen.x - box.x, screen.y - box.y);
		cairo_rectangle(cr, 0, 0, screen.width, screen.height);
		cairo_clip(cr);
		if (!path || !path[0] || !paint_image(cr, path, screen.width, screen.height)) {
			paint_generated(cr, screen.width, screen.height);
			generated = true;
		}
		cairo_restore(cr);
	}
	if (generated) {
		dither(cairo_get_target(cr));
	}
	qoo_canvas_end(cr);

	if (!server->wallpaper) {
		server->wallpaper = wlr_scene_buffer_create(server->layer_bg, NULL);
	}
	wlr_scene_node_set_position(&server->wallpaper->node, box.x, box.y);
	qoo_scene_set_buffer(server->wallpaper, buffer);
	pixman_region32_t opaque;
	pixman_region32_init_rect(&opaque, 0, 0, box.width, box.height);
	wlr_scene_buffer_set_opaque_region(server->wallpaper, &opaque);
	pixman_region32_fini(&opaque);
	wlr_buffer_drop(buffer);
}
