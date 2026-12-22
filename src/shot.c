/* Pictures of what a screen is showing, for the control socket: a script or
 * an agent looks at the desktop this way, without running a capture program
 * of its own.
 *
 * Reading the pixels takes a couple of milliseconds and has to happen here,
 * between two frames. Turning them into a PNG takes far longer (a tenth of a
 * second for a big screen), and a program at work looks every few seconds,
 * so that part is done on a thread: nobody else's pointer stops for it. */
#include <drm_fourcc.h>
#include <fcntl.h>
#include <png.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <unistd.h>
#include <wlr/render/wlr_texture.h>
#include <wlr/util/transform.h>

#include "qoo.h"

struct qoo_shot_job {
	/* What the thread works on. Nothing of the compositor's: it may not
	 * touch that. */
	uint32_t *pixels; // the whole screen, XRGB8888
	/* Where in that the first pixel wanted is, and how far it is from one to
	 * the next across and down. (The picture of a turned screen is turned;
	 * what is handed out is the way up that people see it.) */
	ptrdiff_t origin, across, down;
	int width, height; // of the part that is wanted
	char *path;              // the file to write; NULL: base64 in `text`
	char *text;
	size_t text_size;
	bool ok;
	int finished; // an eventfd: written to when all of that is ready

	pthread_t thread;
	struct wl_event_source *source;
	qoo_shot_done done; // NULL: nobody wants it any more
	void *data;
};

struct bytes {
	uint8_t *data;
	size_t size, room;
};

static void bytes_write(png_structp png, png_bytep data, size_t length) {
	struct bytes *bytes = png_get_io_ptr(png);
	if (bytes->size + length > bytes->room) {
		size_t room = (bytes->room ? bytes->room * 2 : 256 * 1024) + length;
		uint8_t *more = realloc(bytes->data, room);
		if (!more) {
			png_error(png, "out of memory");
		}
		bytes->data = more;
		bytes->room = room;
	}
	memcpy(bytes->data + bytes->size, data, length);
	bytes->size += length;
}

static void bytes_flush(png_structp png) {
}

static void quiet(png_structp png, png_const_charp message) {
}

static bool encode(struct qoo_shot_job *job, struct bytes *bytes) {
	png_structp png = png_create_write_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, quiet);
	png_infop info = png ? png_create_info_struct(png) : NULL;
	uint32_t *const line = malloc((size_t)job->width * sizeof(*line));
	if (!info || !line || setjmp(png_jmpbuf(png))) {
		png_destroy_write_struct(&png, info ? &info : NULL);
		free(line);
		return false;
	}
	png_set_write_fn(png, bytes, bytes_write, bytes_flush);
	/* Windows are flat colour and text: the fast settings give nearly the
	 * size of the slow ones, in a fraction of the time. */
	png_set_compression_level(png, 2);
	png_set_filter(png, 0, PNG_FILTER_SUB | PNG_FILTER_UP);
	png_set_IHDR(png, info, (png_uint_32)job->width, (png_uint_32)job->height, 8,
		PNG_COLOR_TYPE_RGB, PNG_INTERLACE_NONE, PNG_COMPRESSION_TYPE_DEFAULT,
		PNG_FILTER_TYPE_DEFAULT);
	png_write_info(png, info);
	png_set_bgr(png);
	png_set_filler(png, 0, PNG_FILLER_AFTER);
	for (int row = 0; row < job->height; row++) {
		const uint32_t *from = job->pixels + job->origin + row * job->down;
		if (job->across == 1) {
			memcpy(line, from, (size_t)job->width * sizeof(*line));
		} else {
			for (int i = 0; i < job->width; i++) {
				line[i] = from[i * job->across];
			}
		}
		png_write_row(png, (png_const_bytep)line);
	}
	png_write_end(png, info);
	png_destroy_write_struct(&png, &info);
	free(line);
	return true;
}

static char *base64(const uint8_t *in, size_t size, size_t *length) {
	static const char digits[] =
		"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	char *out = malloc(size / 3 * 4 + 5), *o = out;
	if (!out) {
		return NULL;
	}
	for (size_t i = 0; i < size; i += 3) {
		size_t left = size - i;
		uint32_t bits = (uint32_t)in[i] << 16 |
			(left > 1 ? (uint32_t)in[i + 1] << 8 : 0) | (left > 2 ? in[i + 2] : 0);
		*o++ = digits[bits >> 18];
		*o++ = digits[(bits >> 12) & 63];
		*o++ = left > 1 ? digits[(bits >> 6) & 63] : '=';
		*o++ = left > 2 ? digits[bits & 63] : '=';
	}
	*o = '\0';
	*length = (size_t)(o - out);
	return out;
}

static void *shot_work(void *data) {
	struct qoo_shot_job *job = data;
	struct bytes bytes = {0};
	job->ok = encode(job, &bytes);
	if (job->ok && job->path) {
		FILE *file = fopen(job->path, "wbe");
		job->ok = file && fwrite(bytes.data, 1, bytes.size, file) == bytes.size;
		if (file) {
			job->ok = fclose(file) == 0 && job->ok;
		}
	} else if (job->ok) {
		job->text = base64(bytes.data, bytes.size, &job->text_size);
		job->ok = job->text != NULL;
	}
	free(bytes.data);
	if (eventfd_write(job->finished, 1) < 0) {
		abort(); // (it cannot fail: the counter starts at nothing)
	}
	return NULL;
}

static int shot_finished(int fd, uint32_t mask, void *data) {
	struct qoo_shot_job *job = data;
	pthread_join(job->thread, NULL);
	wl_event_source_remove(job->source);
	close(job->finished);
	if (job->done) {
		job->done(job->data, job->ok, job->text, job->text_size);
	}
	free(job->pixels);
	free(job->path);
	free(job->text);
	free(job);
	return 0;
}

/* `shown`, which is what `on` shows at `box`, or the part of it inside
 * `crop` (both in the same coordinates), as a PNG: into the file at `path`,
 * or with no path as base64 text. *taken is the part pictured. `done` is
 * called with it once it is ready. NULL if there is no picture to take. */
struct qoo_shot_job *qoo_shot_of(struct qoo_server *server, struct wlr_output *on,
		struct wlr_buffer *shown, const struct wlr_box *box,
		const struct wlr_box *crop, const char *path, struct wlr_box *taken,
		int *width, int *height, qoo_shot_done done, void *data) {
	/* Which part: the whole screen, or what of `crop` is on it. */
	struct wlr_box part = *box;
	if (!shown || wlr_box_empty(box) ||
			(crop && !wlr_box_intersection(&part, box, crop))) {
		return NULL;
	}
	struct wlr_texture *texture =
		wlr_texture_from_buffer(server->renderer, shown);
	if (!texture) {
		return NULL;
	}
	struct qoo_shot_job *job = calloc(1, sizeof(*job));
	int full_w = (int)texture->width, full_h = (int)texture->height;
	if (job) {
		job->finished = -1;
		job->pixels = malloc((size_t)full_w * (size_t)full_h * 4);
	}
	bool ok = job && job->pixels &&
		wlr_texture_read_pixels(texture, &(struct wlr_texture_read_pixels_options){
			.data = job->pixels,
			.format = DRM_FORMAT_XRGB8888,
			.stride = (uint32_t)full_w * 4,
		});
	wlr_texture_destroy(texture);
	if (ok) {
		/* The screen the way it is seen: W x H pixels. Where three of them
		 * are in the picture says where all of them are. */
		enum wl_output_transform turned = on->transform;
		int seen_w = turned & 1 ? full_h : full_w, seen_h = turned & 1 ? full_w : full_h;
		ptrdiff_t at[3];
		for (int i = 0; i < 3; i++) {
			struct wlr_box dot = {i == 1, i == 2, 1, 1};
			wlr_box_transform(&dot, &dot, wlr_output_transform_invert(turned),
				seen_w, seen_h);
			at[i] = (ptrdiff_t)dot.y * full_w + dot.x;
		}
		job->across = at[1] - at[0];
		job->down = at[2] - at[0];
		double sx = (double)seen_w / box->width;
		double sy = (double)seen_h / box->height;
		int x = (int)((part.x - box->x) * sx);
		int y = (int)((part.y - box->y) * sy);
		job->width = (int)(part.width * sx);
		job->height = (int)(part.height * sy);
		job->origin = at[0] + x * job->across + y * job->down;
		job->path = path ? strdup(path) : NULL;
		job->done = done;
		job->data = data;
		job->finished = eventfd(0, EFD_CLOEXEC);
		ok = job->width > 0 && job->height > 0 && x + job->width <= seen_w &&
			y + job->height <= seen_h && job->finished >= 0 &&
			(!path || job->path) &&
			pthread_create(&job->thread, NULL, shot_work, job) == 0;
	}
	if (!ok) {
		if (job) {
			if (job->finished >= 0) {
				close(job->finished);
			}
			free(job->pixels);
			free(job->path);
			free(job);
		}
		return NULL;
	}
	job->source = wl_event_loop_add_fd(server->loop, job->finished,
		WL_EVENT_READABLE, shot_finished, job);
	*taken = part;
	*width = job->width;
	*height = job->height;
	return job;
}

/* The picture `output` is showing as of now (with a view: that desktop of it,
 * which is drawn out of sight, in the place of the screen's), or the part of
 * it inside `crop` (layout coordinates). */
struct qoo_shot_job *qoo_shot(struct qoo_output *output, struct qoo_shadow *view,
		const struct wlr_box *crop, const char *path, struct wlr_box *taken,
		int *width, int *height, qoo_shot_done done, void *data) {
	struct qoo_server *server = output->server;
	/* Bring the picture up to date with anything that has just changed. */
	struct wlr_scene_output *scene_output = view ? view->scene_output :
		wlr_scene_get_scene_output(server->scene, output->wlr_output);
	if (scene_output && !wlr_box_empty(&output->box)) {
		if (!view) {
			qoo_plane_tick(output);
		}
		wlr_scene_output_commit(scene_output, NULL);
	}
	return qoo_shot_of(server, output->wlr_output, view ? view->shown : output->shown,
		&output->box, crop, path, taken, width, height, done, data);
}

/* Whoever wanted it has gone. (The thread runs to its end by itself.) */
void qoo_shot_forget(struct qoo_shot_job *job) {
	job->done = NULL;
}
