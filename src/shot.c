/* Pictures of what a screen is showing, for the control socket: a script or
 * an agent looks at the desktop this way, without running a capture program
 * of its own. */
#include <cairo.h>
#include <drm_fourcc.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/render/wlr_texture.h>

#include "qoo.h"

struct png {
	FILE *out;
	bool base64;
	uint8_t pending[3]; // bytes waiting for a full base64 group
	int npending;
};

static void base64_group(FILE *out, const uint8_t *in, int count) {
	static const char digits[] =
		"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	uint32_t bits = (uint32_t)in[0] << 16 | (count > 1 ? in[1] << 8 : 0) |
		(count > 2 ? in[2] : 0);
	fputc(digits[bits >> 18], out);
	fputc(digits[(bits >> 12) & 63], out);
	fputc(count > 1 ? digits[(bits >> 6) & 63] : '=', out);
	fputc(count > 2 ? digits[bits & 63] : '=', out);
}

static cairo_status_t png_write(void *closure, const unsigned char *data,
		unsigned int length) {
	struct png *png = closure;
	if (!png->base64) {
		return fwrite(data, 1, length, png->out) == length ?
			CAIRO_STATUS_SUCCESS : CAIRO_STATUS_WRITE_ERROR;
	}
	for (unsigned int i = 0; i < length; i++) {
		png->pending[png->npending++] = data[i];
		if (png->npending == 3) {
			base64_group(png->out, png->pending, 3);
			png->npending = 0;
		}
	}
	return CAIRO_STATUS_SUCCESS;
}

/* The picture `output` is showing, or the part of it inside `crop` (layout
 * coordinates), as a PNG: into the file at `path`, or with no path as
 * base64 text on `out`. *taken is the part pictured, in layout coordinates. */
bool qoo_shot(struct qoo_output *output, struct qoo_shadow *view,
		const struct wlr_box *crop, const char *path, FILE *out,
		struct wlr_box *taken, int *width, int *height) {
	struct qoo_server *server = output->server;
	if (wlr_box_empty(&output->box)) {
		return false;
	}
	/* Bring the picture up to date with anything that has just changed.
	 * (With a view: the picture of that desktop, which is drawn out of
	 * sight, in the place of the screen's.) */
	struct wlr_scene_output *scene_output = view ? view->scene_output :
		wlr_scene_get_scene_output(server->scene, output->wlr_output);
	if (scene_output) {
		wlr_scene_output_commit(scene_output, NULL);
	}
	struct wlr_buffer *shown = view ? view->shown : output->shown;
	if (!shown) {
		return false;
	}
	struct wlr_texture *texture =
		wlr_texture_from_buffer(server->renderer, shown);
	if (!texture) {
		return false;
	}
	int full_w = (int)texture->width, full_h = (int)texture->height;
	cairo_surface_t *whole =
		cairo_image_surface_create(CAIRO_FORMAT_RGB24, full_w, full_h);
	bool ok = cairo_surface_status(whole) == CAIRO_STATUS_SUCCESS &&
		wlr_texture_read_pixels(texture, &(struct wlr_texture_read_pixels_options){
			.data = cairo_image_surface_get_data(whole),
			.format = DRM_FORMAT_XRGB8888,
			.stride = (uint32_t)cairo_image_surface_get_stride(whole),
		});
	wlr_texture_destroy(texture);
	if (!ok) {
		cairo_surface_destroy(whole);
		return false;
	}
	cairo_surface_mark_dirty(whole);

	/* Which part: the whole screen, or what of `crop` is on it. */
	struct wlr_box part = output->box;
	if (crop && !wlr_box_intersection(&part, &output->box, crop)) {
		cairo_surface_destroy(whole);
		return false;
	}
	double sx = (double)full_w / output->box.width;
	double sy = (double)full_h / output->box.height;
	int px = (int)((part.x - output->box.x) * sx);
	int py = (int)((part.y - output->box.y) * sy);
	int pw = (int)(part.width * sx), ph = (int)(part.height * sy);
	cairo_surface_t *picture =
		cairo_surface_create_for_rectangle(whole, px, py, pw, ph);

	struct png png = {.out = out, .base64 = path == NULL};
	if (path) {
		png.out = fopen(path, "wb");
		ok = png.out != NULL;
	}
	if (ok) {
		ok = cairo_surface_write_to_png_stream(picture, png_write, &png) ==
			CAIRO_STATUS_SUCCESS;
		if (png.base64 && png.npending) {
			base64_group(png.out, png.pending, png.npending);
		}
		if (path) {
			ok = fclose(png.out) == 0 && ok;
		}
	}
	cairo_surface_destroy(picture);
	cairo_surface_destroy(whole);
	*taken = part;
	*width = pw;
	*height = ph;
	return ok;
}
