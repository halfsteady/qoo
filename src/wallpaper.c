/*
 * The desktop background: a picture (QOO_WALLPAPER: a PNG or JPEG, scaled to
 * cover the screen), or one of the generated styles (the "backdrop" setting).
 */
#include <pixman.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef HAVE_JPEG
#include <jpeglib.h>
#endif

#include "shell.h"

/* The generated styles: a slanted gradient through three colours, and two
 * soft glows (bottom left, top right) for some depth. */
static const struct backdrop {
	const char *id, *label;
	double base[3][3];
	double glow[2][4]; // red, green, blue, strength
} backdrops[] = {
	{"dusk", "Dusk",
		{{0.070, 0.090, 0.160}, {0.095, 0.105, 0.200}, {0.150, 0.100, 0.215}},
		{{0.10, 0.42, 0.50, 0.42}, {0.30, 0.28, 0.72, 0.36}}},
	{"ocean", "Ocean",
		{{0.030, 0.085, 0.150}, {0.040, 0.130, 0.215}, {0.045, 0.180, 0.250}},
		{{0.05, 0.50, 0.62, 0.40}, {0.16, 0.36, 0.80, 0.34}}},
	{"forest", "Forest",
		{{0.045, 0.095, 0.085}, {0.060, 0.135, 0.105}, {0.090, 0.160, 0.110}},
		{{0.12, 0.52, 0.34, 0.38}, {0.46, 0.56, 0.22, 0.26}}},
	{"ember", "Ember",
		{{0.115, 0.060, 0.070}, {0.170, 0.075, 0.075}, {0.215, 0.105, 0.070}},
		{{0.80, 0.30, 0.16, 0.34}, {0.86, 0.56, 0.20, 0.30}}},
	{"plum", "Plum",
		{{0.100, 0.060, 0.130}, {0.145, 0.070, 0.165}, {0.180, 0.075, 0.150}},
		{{0.62, 0.22, 0.58, 0.36}, {0.36, 0.26, 0.80, 0.34}}},
	{"slate", "Slate",
		{{0.085, 0.095, 0.110}, {0.115, 0.125, 0.145}, {0.140, 0.150, 0.170}},
		{{0.32, 0.38, 0.46, 0.30}, {0.44, 0.46, 0.54, 0.24}}},
	{"mist", "Mist",
		{{0.560, 0.640, 0.720}, {0.660, 0.720, 0.790}, {0.770, 0.790, 0.840}},
		{{0.94, 0.88, 0.84, 0.50}, {0.98, 0.98, 1.00, 0.55}}},
	{"night", "Night",
		{{0.020, 0.022, 0.030}, {0.028, 0.030, 0.042}, {0.036, 0.036, 0.052}},
		{{0.10, 0.12, 0.20, 0.30}, {0.14, 0.12, 0.24, 0.26}}},
};
enum { NBACKDROPS = sizeof(backdrops) / sizeof(backdrops[0]) };

static bool picture_failed;

int qoo_backdrop_count(void) {
	return NBACKDROPS;
}

const char *qoo_backdrop_id(int i) {
	return backdrops[i].id;
}

const char *qoo_backdrop_label(int i) {
	return backdrops[i].label;
}

/* A colour that stands for the style, for a swatch. */
void qoo_backdrop_color(int i, float rgb[3]) {
	for (int c = 0; c < 3; c++) {
		double v = backdrops[i].base[1][c] * 0.9 + backdrops[i].glow[0][c] * 0.38 +
			backdrops[i].glow[1][c] * 0.30;
		rgb[c] = (float)(v > 1 ? 1 : v < 0.16 ? 0.16 + v : v); // (seen on the dark page)
	}
}

/* The style in use when there is no picture. */
int qoo_backdrop_current(struct qoo_server *server) {
	const char *id = getenv("QOO_BACKDROP");
	for (int i = 0; id && i < NBACKDROPS; i++) {
		if (!strcmp(id, backdrops[i].id)) {
			return i;
		}
	}
	return 0;
}

/* Is a picture asked for, and could it not be read? */
bool qoo_wallpaper_failed(void) {
	return picture_failed;
}

static void paint_generated(cairo_t *cr, int w, int h, const struct backdrop *style) {
	cairo_pattern_t *base = cairo_pattern_create_linear(0, 0, w, h);
	static const double stops[3] = {0.0, 0.55, 1.0};
	for (int i = 0; i < 3; i++) {
		cairo_pattern_add_color_stop_rgb(base, stops[i], style->base[i][0],
			style->base[i][1], style->base[i][2]);
	}
	cairo_set_source(cr, base);
	cairo_paint(cr);
	cairo_pattern_destroy(base);

	struct { double x, y, r; } at[2] = {
		{w * 0.14, h * 0.92, h * 0.85},
		{w * 0.90, h * 0.10, h * 0.75},
	};
	for (int i = 0; i < 2; i++) {
		const double *g = style->glow[i];
		cairo_pattern_t *glow = cairo_pattern_create_radial(at[i].x, at[i].y, 0,
			at[i].x, at[i].y, at[i].r);
		cairo_pattern_add_color_stop_rgba(glow, 0, g[0], g[1], g[2], g[3]);
		cairo_pattern_add_color_stop_rgba(glow, 1, g[0], g[1], g[2], 0);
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

#ifdef HAVE_JPEG
struct jpeg_trouble {
	struct jpeg_error_mgr base;
	jmp_buf out;
};

static void jpeg_give_up(j_common_ptr info) {
	longjmp(((struct jpeg_trouble *)info->err)->out, 1);
}

/* A JPEG as a cairo picture. Huge photographs are read at a half, a quarter
 * or an eighth: a screen needs no more. */
static cairo_surface_t *read_jpeg(const char *path, int want) {
	FILE *file = fopen(path, "rb");
	if (!file) {
		return NULL;
	}
	struct jpeg_decompress_struct info;
	struct jpeg_trouble trouble;
	cairo_surface_t *volatile image = NULL;
	unsigned char *volatile line = NULL;
	info.err = jpeg_std_error(&trouble.base);
	trouble.base.error_exit = jpeg_give_up;
	if (setjmp(trouble.out)) {
		jpeg_destroy_decompress(&info);
		fclose(file);
		free(line);
		if (image) {
			cairo_surface_destroy(image);
		}
		return NULL;
	}
	jpeg_create_decompress(&info);
	jpeg_stdio_src(&info, file);
	jpeg_read_header(&info, TRUE);
	info.out_color_space = JCS_RGB;
	info.scale_num = 1;
	info.scale_denom = 1;
	while (info.scale_denom < 8 &&
			(int)(info.image_width / (info.scale_denom * 2)) >= want &&
			(int)(info.image_height / (info.scale_denom * 2)) >= want) {
		info.scale_denom *= 2;
	}
	jpeg_start_decompress(&info);
	int w = (int)info.output_width, h = (int)info.output_height;
	if (w < 1 || h < 1 || w > 16384 || h > 16384 || info.output_components != 3) {
		longjmp(trouble.out, 1);
	}
	image = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
	line = malloc((size_t)w * 3);
	if (cairo_surface_status(image) != CAIRO_STATUS_SUCCESS || !line) {
		longjmp(trouble.out, 1);
	}
	unsigned char *data = cairo_image_surface_get_data(image);
	int stride = cairo_image_surface_get_stride(image);
	while (info.output_scanline < info.output_height) {
		uint32_t *row = (uint32_t *)(void *)(data + (size_t)info.output_scanline * stride);
		JSAMPROW rows[1] = {line};
		jpeg_read_scanlines(&info, rows, 1);
		for (int x = 0; x < w; x++) {
			row[x] = 0xff000000u | ((uint32_t)line[x * 3] << 16) |
				((uint32_t)line[x * 3 + 1] << 8) | line[x * 3 + 2];
		}
	}
	jpeg_finish_decompress(&info);
	jpeg_destroy_decompress(&info);
	fclose(file);
	free(line);
	cairo_surface_mark_dirty(image);
	return image;
}
#endif

/* Can qoo show this file as a background? (By what it starts with.) */
bool qoo_wallpaper_can_read(const char *path) {
	unsigned char start[8] = {0};
	FILE *file = fopen(path, "rb");
	if (!file) {
		return false;
	}
	size_t n = fread(start, 1, sizeof(start), file);
	fclose(file);
	if (n == 8 && !memcmp(start, "\x89PNG\r\n\x1a\n", 8)) {
		return true;
	}
#ifdef HAVE_JPEG
	return n >= 3 && start[0] == 0xff && start[1] == 0xd8 && start[2] == 0xff;
#else
	return false;
#endif
}

static bool paint_image(cairo_t *cr, const char *path, int w, int h) {
	cairo_surface_t *image = NULL;
	unsigned char start[2] = {0};
	FILE *file = fopen(path, "rb");
	if (file) {
		if (fread(start, 1, 2, file) != 2) {
			start[0] = 0;
		}
		fclose(file);
	}
	if (start[0] == 0xff && start[1] == 0xd8) {
#ifdef HAVE_JPEG
		image = read_jpeg(path, w > h ? w : h);
#endif
	} else {
		image = cairo_image_surface_create_from_png(path);
	}
	if (!image || cairo_surface_status(image) != CAIRO_STATUS_SUCCESS) {
		wlr_log(WLR_ERROR, "wallpaper: cannot read %s (a PNG or JPEG picture)", path);
		if (image) {
			cairo_surface_destroy(image);
		}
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

/* One screen's worth of background, for a desktop drawn out of sight. */
struct wlr_buffer *qoo_wallpaper_draw(struct qoo_server *server, int width,
		int height) {
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(width, height, &buffer);
	if (!cr) {
		return NULL;
	}
	const char *path = getenv("QOO_WALLPAPER");
	if (!path || !path[0] || !paint_image(cr, path, width, height)) {
		paint_generated(cr, width, height, &backdrops[qoo_backdrop_current(server)]);
		dither(cairo_get_target(cr));
	}
	qoo_canvas_end(cr);
	return buffer;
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
	const struct backdrop *style = &backdrops[qoo_backdrop_current(server)];
	bool generated = false;
	picture_failed = false;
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
			picture_failed = path && path[0];
			paint_generated(cr, screen.width, screen.height, style);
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
	qoo_views_repaint(server);
}
