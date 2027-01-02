/* Pictures: PNG, JPEG and WebP. They come from the hub, and are read in here, where a bad
 * one can do no harm. */
#include <math.h>
#include <setjmp.h>
#include <stdio.h>

#include <jpeglib.h>
#include <stdlib.h>
#include <string.h>
#include <webp/decode.h>

#include "rt.h"

#define MOST 2048 // points to a side

static struct image *images;

static struct image *find(const char *url) {
	for (struct image *i = images; i; i = i->next) {
		if (!strcmp(i->url, url)) return i;
	}
	return NULL;
}

/* A node owns one reference. A new tree is built before the old one goes. */
struct image *image_get(const char *url) {
	struct image *image = find(url);
	if (!image) {
		image = calloc(1, sizeof(*image));
		image->url = strdup(url);
		image->link = &images;
		image->next = images;
		if (images) images->link = &image->next;
		images = image;
	}
	image->users++;
	return image;
}

void image_drop(struct image *image) {
	if (!image || --image->users) return;
	*image->link = image->next;
	if (image->next) image->next->link = image->link;
	if (image->surface) cairo_surface_destroy(image->surface);
	free(image->url);
	free(image);
}

struct bytes { const unsigned char *p; size_t n; };

static cairo_status_t take(void *data, unsigned char *to, unsigned int n) {
	struct bytes *b = data;
	if (b->n < n) return CAIRO_STATUS_READ_ERROR;
	memcpy(to, b->p, n);
	b->p += n;
	b->n -= n;
	return CAIRO_STATUS_SUCCESS;
}

struct jpeg_trouble { struct jpeg_error_mgr base; jmp_buf out; };

static void jpeg_out(j_common_ptr info) {
	longjmp(((struct jpeg_trouble *)info->err)->out, 1);
}

static void jpeg_quiet(j_common_ptr info, int level) {}

/* How the telephone was held that took it, in quarters: it says so, and leaves the turning to us. */
static int quarters(const struct jpeg_decompress_struct *info) {
	for (jpeg_saved_marker_ptr m = info->marker_list; m; m = m->next) {
		const unsigned char *p = m->data;
		size_t n = m->data_length;
		if (m->marker != JPEG_APP0 + 1 || n < 20 || memcmp(p, "Exif\0", 6)) continue;
		p += 6, n -= 6;
		bool little = p[0] == 'I';
#define TWO(at) (little ? p[at] | p[(at) + 1] << 8 : p[at] << 8 | p[(at) + 1])
		size_t at = little ? p[4] | p[5] << 8 | (size_t)p[6] << 16 | (size_t)p[7] << 24 : (size_t)p[4] << 24 | (size_t)p[5] << 16 | p[6] << 8 | p[7];
		if (at > n || n - at < 2) return 0;
		for (int left = TWO(at); left > 0 && n - at >= 14; left--, at += 12) {
			if (TWO(at + 2) == 0x112) return TWO(at + 10) == 3 ? 2 : TWO(at + 10) == 6 ? 1 : TWO(at + 10) == 8 ? 3 : 0;
		}
#undef TWO
		return 0;
	}
	return 0;
}

static cairo_surface_t *turn(cairo_surface_t *from, int quarters) {
	int w = cairo_image_surface_get_width(from), h = cairo_image_surface_get_height(from);
	cairo_surface_t *to = cairo_image_surface_create(CAIRO_FORMAT_RGB24, quarters % 2 ? h : w, quarters % 2 ? w : h);
	cairo_t *cr = cairo_create(to);
	cairo_translate(cr, quarters == 3 ? 0 : quarters % 2 ? h : w, quarters == 1 ? 0 : quarters == 3 ? w : h);
	cairo_rotate(cr, quarters * M_PI / 2);
	cairo_set_source_surface(cr, from, 0, 0);
	cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_NEAREST);
	cairo_paint(cr);
	cairo_destroy(cr);
	cairo_surface_destroy(from);
	return to;
}

static cairo_surface_t *read_jpeg(const unsigned char *data, size_t n) {
	struct jpeg_decompress_struct info;
	struct jpeg_trouble trouble;
	cairo_surface_t *volatile surface = NULL;
	info.err = jpeg_std_error(&trouble.base);
	trouble.base.error_exit = jpeg_out;
	trouble.base.emit_message = jpeg_quiet;
	if (setjmp(trouble.out)) {
		jpeg_destroy_decompress(&info);
		if (surface) cairo_surface_destroy(surface);
		return NULL;
	}
	jpeg_create_decompress(&info);
	jpeg_mem_src(&info, data, n);
	jpeg_save_markers(&info, JPEG_APP0 + 1, 0xffff);
	jpeg_read_header(&info, TRUE);
	/* (No more of it than there is use for.) */
	info.scale_num = 1;
	while (info.scale_denom < 8 && fmax(info.image_width, info.image_height) / info.scale_denom > MOST / 2) {
		info.scale_denom *= 2;
	}
	info.out_color_space = JCS_EXT_BGRX;
	jpeg_start_decompress(&info);
	if (info.output_width > 8192 || info.output_height > 8192) longjmp(trouble.out, 1);
	surface = cairo_image_surface_create(CAIRO_FORMAT_RGB24, info.output_width, info.output_height);
	if (cairo_surface_status(surface)) longjmp(trouble.out, 1);
	unsigned char *to = cairo_image_surface_get_data(surface);
	int stride = cairo_image_surface_get_stride(surface);
	while (info.output_scanline < info.output_height) {
		JSAMPROW row = to + (size_t)info.output_scanline * stride;
		jpeg_read_scanlines(&info, &row, 1);
	}
	int turns = quarters(&info); // (that is gone with the end of it)
	jpeg_finish_decompress(&info);
	jpeg_destroy_decompress(&info);
	cairo_surface_mark_dirty(surface);
	return turns ? turn(surface, turns) : surface;
}

static cairo_surface_t *read_webp(const unsigned char *data, size_t n) {
	int w, h;
	if (!WebPGetInfo(data, n, &w, &h) || w < 1 || h < 1 || w > 8192 || h > 8192) return NULL;
	cairo_surface_t *surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, w, h);
	if (cairo_surface_status(surface)) return NULL;
	unsigned char *to = cairo_image_surface_get_data(surface);
	int stride = cairo_image_surface_get_stride(surface);
	if (!WebPDecodeBGRAInto(data, n, to, (size_t)stride * h, stride)) {
		cairo_surface_destroy(surface);
		return NULL;
	}
	for (int y = 0; y < h; y++) { // (cairo wants it multiplied by how much there is of it)
		for (unsigned char *p = to + (size_t)y * stride, *end = p + w * 4; p < end; p += 4) {
			if (p[3] == 255) continue;
			for (int c = 0; c < 3; c++) p[c] = (p[c] * p[3] + 127) / 255;
		}
	}
	cairo_surface_mark_dirty(surface);
	return surface;
}

/* A missing reply gets at least a minute. A failed reply starts the wait
 * at the time it arrived. Rebuilding the same tree must not start over. */
void image_wait(struct image *image, bool pending) {
	static const int seconds[] = {10, 60, 600, 3600};
	if (!pending && !strncmp(image->url, "data:", 5)) {
		image->retry_at = -1;
		return;
	}
	if ((pending || !image->attempts) && image->attempts < (int)(sizeof(seconds) / sizeof(seconds[0]))) {
		image->attempts++;
	}
	const char *test = getenv("QOO_TEST_IMAGE_SECOND_MS");
	double delay = seconds[image->attempts - 1] * (test && atoi(test) > 0 ? (double)atoi(test) : 1000);
	image->retry_at = now_ms() + (pending ? fmax(60000, delay) : delay);
}

void image_fill(const char *url, const void *data, size_t n) {
	struct image *image = find(url);
	if (!image) return; // (it is no longer wanted)
	const unsigned char *p = data;
	cairo_surface_t *surface = NULL;
	if (n > 8 && !memcmp(p, "\x89PNG", 4)) {
		struct bytes b = {p, n};
		/* (A picture that says it is enormous is none.) */
		unsigned w = n > 24 ? p[16] << 24 | p[17] << 16 | p[18] << 8 | p[19] : 0;
		unsigned h = n > 24 ? p[20] << 24 | p[21] << 16 | p[22] << 8 | p[23] : 0;
		if (w && h && w <= 8192 && h <= 8192) surface = cairo_image_surface_create_from_png_stream(take, &b);
	} else if (n > 3 && p[0] == 0xff && p[1] == 0xd8) {
		surface = read_jpeg(p, n);
	} else if (n > 12 && !memcmp(p, "RIFF", 4) && !memcmp(p + 8, "WEBP", 4)) {
		surface = read_webp(p, n);
	}
	if (surface && cairo_surface_status(surface)) {
		cairo_surface_destroy(surface);
		surface = NULL;
	}
	if (image->surface) cairo_surface_destroy(image->surface);
	image->surface = surface;
	if (surface) {
		image->attempts = 0;
		image->retry_at = 0;
	} else {
		image_wait(image, false);
	}
	image->w = surface ? cairo_image_surface_get_width(surface) : 0;
	image->h = surface ? cairo_image_surface_get_height(surface) : 0;
}
