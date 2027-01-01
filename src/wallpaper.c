/*
 * The desktop background: a picture (QOO_WALLPAPER: a PNG or JPEG, scaled to
 * cover the screen), or one of the generated styles (the "backdrop" setting).
 */
#include <pixman.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <sys/stat.h>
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
static cairo_surface_t *read_jpeg(const char *path, int want, int *limit) {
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
	/* A larger screen may need the next step up. At full size there is no limit. */
	if (info.scale_denom > 1) {
		*limit = (info.image_width < info.image_height ? info.image_width : info.image_height) /
			info.scale_denom;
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
enum picture_kind { NONE, PNG, JPEG };
static enum picture_kind picture_kind(const char *path) {
	unsigned char start[8] = {0};
	struct stat about;
	if (stat(path, &about) != 0 || !S_ISREG(about.st_mode)) {
		return NONE; // (a pipe would keep everyone waiting for its other end)
	}
	FILE *file = fopen(path, "rb");
	if (!file) {
		return NONE;
	}
	size_t n = fread(start, 1, sizeof(start), file);
	fclose(file);
	if (n == 8 && !memcmp(start, "\x89PNG\r\n\x1a\n", 8)) {
		return PNG;
	}
#ifdef HAVE_JPEG
	if (n >= 3 && start[0] == 0xff && start[1] == 0xd8 && start[2] == 0xff) return JPEG;
#endif
	return NONE;
}

bool qoo_wallpaper_can_read(const char *path) {
	return picture_kind(path) != NONE;
}

/* Keep one original across sizes, including those a browser passes through only
 * once. A Home with a style of its own need not evict the shared picture. */
static struct {
	cairo_surface_t *image;
	char *path;
	struct timespec changed;
	int limit, keep_ms;
	struct wl_event_source *timer;
} source;

/* Only the decoded original. The scaled copies are already counted in drawn. */
size_t qoo_wallpaper_source_bytes(void) {
	return source.image ? (size_t)cairo_image_surface_get_stride(source.image) *
		(size_t)cairo_image_surface_get_height(source.image) : 0;
}

static void source_drop(void) {
	if (!source.image) return;
	if (source.timer) wl_event_source_remove(source.timer);
	cairo_surface_destroy(source.image);
	free(source.path);
	memset(&source, 0, sizeof(source));
}

static int source_expired(void *data) {
	source_drop();
	return 0;
}

static bool paint_image(struct qoo_server *server, cairo_t *cr, const char *path,
		struct timespec changed, int w, int h) {
	int want = (int)((w > h ? w : h) * qoo_draw_scale());
	if (source.image && (strcmp(source.path, path) ||
			source.changed.tv_sec != changed.tv_sec || source.changed.tv_nsec != changed.tv_nsec ||
			(source.limit && want > source.limit))) source_drop();
	if (!source.image) {
		cairo_surface_t *image = NULL;
		int limit = 0;
		enum picture_kind kind = picture_kind(path);
		if (kind == PNG) image = cairo_image_surface_create_from_png(path);
#ifdef HAVE_JPEG
		if (kind == JPEG) image = read_jpeg(path, want, &limit);
#endif
		if (!image || cairo_surface_status(image) != CAIRO_STATUS_SUCCESS) {
			wlr_log(WLR_ERROR, "wallpaper: cannot read %s (a PNG or JPEG picture)", path);
			if (image) cairo_surface_destroy(image);
			return false;
		}
		source.image = image;
		source.path = strdup(path);
		source.changed = changed;
		source.limit = limit;
		const char *test = server->session ? NULL : getenv("QOO_TEST_WALLPAPER_MS");
		source.keep_ms = test && atoi(test) > 0 ? atoi(test) : 10000;
		source.timer = wl_event_loop_add_timer(server->loop, source_expired, NULL);
	}
	cairo_surface_t *image = source.image;
	double iw = cairo_image_surface_get_width(image);
	double ih = cairo_image_surface_get_height(image);
	double scale = w / iw > h / ih ? w / iw : h / ih;
	cairo_save(cr);
	cairo_translate(cr, (w - iw * scale) / 2, (h - ih * scale) / 2);
	cairo_scale(cr, scale, scale);
	cairo_set_source_surface(cr, image, 0, 0);
	cairo_paint(cr);
	cairo_restore(cr);
	/* Only keep the original while new sizes are being drawn. */
	if (!source.timer || wl_event_source_timer_update(source.timer, source.keep_ms) < 0) {
		source_drop();
	}
	return true;
}

/*
 * One screen's worth of background, as it is to be shown. Reading a big
 * picture takes a good part of a second, and everyone waits for it, so the
 * last few are kept: a program going from desktop to desktop asks for the
 * same one every time.
 */
#define KEPT_BACKGROUNDS 4
static struct background {
	struct wlr_buffer *buffer; // the picture, as it goes on the screen
	cairo_surface_t *surface;  // the same one, to draw from
	char *path; // "": one of the generated styles
	struct timespec changed;
	int style, width, height;
	double scale;
	uint64_t id, used;
	const struct qoo_output *of; // the monitor it was made for, and for all of that; or NULL
	bool failed; // the picture could not be read: a style in its place
} backgrounds[KEPT_BACKGROUNDS];

static void background_drop(struct background *background) {
	if (background->buffer) {
		cairo_surface_destroy(background->surface);
		wlr_buffer_unlock(background->buffer); // (a screen may be showing it still)
		free(background->path);
	}
	*background = (struct background){0};
}

/* Some screens have just been given theirs. One that a monitor had before, at another size
 * or scale, is not asked for again, and it is as large as all of the monitor. (Somebody's own
 * screen is: a phone is turned, and turned back.) */
void qoo_wallpaper_tidy(void) {
	for (int i = 0; i < KEPT_BACKGROUNDS; i++) {
		struct background *old = &backgrounds[i];
		bool newer = false;
		for (int k = 0; k < KEPT_BACKGROUNDS; k++) {
			newer = newer || (old->of && backgrounds[k].of == old->of && backgrounds[k].used > old->used);
		}
		if (old->buffer && newer && old->buffer->n_locks == 1) { // (ours: no screen shows it)
			background_drop(old);
		}
	}
}

/* Is that for the whole of a monitor? (By the layout: output->box may still be what it was.) */
static bool all_of(struct qoo_server *server, struct qoo_output *output, int width, int height) {
	struct wlr_box all = {0};
	if (output && !output->home) {
		wlr_output_layout_get_box(server->output_layout, output->wlr_output, &all);
	}
	return all.width == width && all.height == height;
}

static struct background *background_for(struct qoo_server *server, struct qoo_output *output,
		int width, int height) {
	static uint64_t clock, made;
	const char *path = getenv("QOO_WALLPAPER");
	path = path ? path : "";
	if (!path[0]) source_drop();
	int style = qoo_backdrop_current(server);
	if (output && output->home_backdrop[0]) {
		for (int i = 0; i < NBACKDROPS; i++) {
			if (!strcmp(output->home_backdrop, backdrops[i].id)) {
				style = i;
				path = "";
				break;
			}
		}
	}
	double scale = qoo_draw_scale();
	struct stat about = {0};
	if (path[0]) {
		stat(path, &about);
	}
	struct background *oldest = &backgrounds[0];
	for (int i = 0; i < KEPT_BACKGROUNDS; i++) {
		struct background *kept = &backgrounds[i];
		if (kept->buffer && !strcmp(kept->path, path) && kept->width == width &&
				kept->height == height && kept->scale == scale &&
				((path[0] && !kept->failed) || kept->style == style) &&
				kept->changed.tv_sec == about.st_mtim.tv_sec &&
				kept->changed.tv_nsec == about.st_mtim.tv_nsec) {
			kept->used = ++clock;
			return kept;
		}
		if (kept->used < oldest->used) {
			oldest = kept;
		}
	}
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(width, height, &buffer);
	if (!cr) {
		return NULL;
	}
	background_drop(oldest);
	/* (Kept by the lock: it lives as long as it is here or on a screen.) */
	wlr_buffer_lock(buffer);
	wlr_buffer_drop(buffer);
	cairo_surface_t *surface = cairo_surface_reference(cairo_get_target(cr));
	*oldest = (struct background){.buffer = buffer, .surface = surface,
		.path = strdup(path), .changed = about.st_mtim, .style = style,
		.width = width, .height = height, .scale = scale, .id = ++made, .used = ++clock,
		.of = all_of(server, output, width, height) ? output : NULL};
	if (!path[0] || !paint_image(server, cr, path, about.st_mtim, width, height)) {
		oldest->failed = path[0] != '\0';
		paint_generated(cr, width, height, &backdrops[style]);
		dither(surface);
	}
	qoo_canvas_end(cr);
	return oldest;
}

/* The background of a screen that size. It is not the caller's to drop: the
 * same one is given to all who ask. */
struct wlr_buffer *qoo_wallpaper_draw(struct qoo_server *server, struct qoo_output *output,
		int width, int height) {
	struct background *background = background_for(server, output, width, height);
	if (background && (!output || !output->home)) {
		picture_failed = background->failed;
	}
	return background ? background->buffer : NULL;
}

/* A small one of it, onto a drawing. */
void qoo_wallpaper_paint(cairo_t *cr, struct qoo_output *output, double x,
		double y, int width, int height) {
	static cairo_surface_t *small;
	static uint64_t of; // (its number: held on to, it would be there twice)
	static int small_w, small_h;
	static double small_scale;
	struct background *background = background_for(output->server, output,
		output->box.width, output->box.height);
	if (!background) {
		return;
	}
	double scale = qoo_draw_scale();
	if (!small || of != background->id || small_w != width ||
			small_h != height || small_scale != scale) {
		if (small) {
			cairo_surface_destroy(small);
		}
		small = cairo_image_surface_create(CAIRO_FORMAT_RGB24,
			(int)ceil(width * scale), (int)ceil(height * scale));
		cairo_surface_set_device_scale(small, scale, scale);
		cairo_t *to = cairo_create(small);
		cairo_scale(to, (double)width / output->box.width,
			(double)height / output->box.height);
		cairo_set_source_surface(to, background->surface, 0, 0);
		cairo_pattern_set_filter(cairo_get_source(to), CAIRO_FILTER_GOOD);
		cairo_paint(to);
		cairo_destroy(to);
		of = background->id;
		small_w = width;
		small_h = height;
		small_scale = scale;
	}
	cairo_set_source_surface(cr, small, x, y);
	cairo_paint(cr);
}

/* (Re)draw the background: every screen gets the whole picture. */
void qoo_wallpaper_update(struct qoo_server *server) {
	bool failed = false;
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_box screen;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output,
			&screen);
		if (wlr_box_empty(&screen)) {
			continue;
		}
		struct background *background =
			background_for(server, output, screen.width, screen.height);
		if (!background) {
			continue;
		}
		failed = failed || background->failed;
		if (!output->wallpaper) {
			output->wallpaper = wlr_scene_buffer_create(server->layer_bg, NULL);
		}
		wlr_scene_node_set_position(&output->wallpaper->node, screen.x, screen.y);
		if (output->wallpaper_id != background->id) {
			output->wallpaper_id = background->id;
			qoo_scene_set_buffer(output->wallpaper, background->buffer);
			pixman_region32_t opaque;
			pixman_region32_init_rect(&opaque, 0, 0, screen.width, screen.height);
			wlr_scene_buffer_set_opaque_region(output->wallpaper, &opaque);
			pixman_region32_fini(&opaque);
		}
	}
	picture_failed = failed;
	qoo_views_repaint(server);
	qoo_wallpaper_tidy();
}
