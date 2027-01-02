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
#include <math.h>
#include <png.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <unistd.h>
#include <wlr/render/swapchain.h>
#include <wlr/render/wlr_texture.h>
#include <wlr/util/transform.h>

#include "audience.h"
#include "shell.h"

struct qoo_shot_job {
	/* What the thread works on. Nothing of the compositor's: it may not
	 * touch that. */
	uint32_t *pixels; // the part of the screen that is wanted, XRGB8888
	/* Where in that the first pixel wanted is, and how far it is from one to
	 * the next across and down. (The picture of a turned screen is turned;
	 * what is handed out is the way up that people see it.) */
	ptrdiff_t origin, across, down;
	int width, height; // of the part that is wanted
	int to_w, to_h;    // and how big that is to be handed out, if smaller
	char *path;              // the file to write; NULL: base64 in `text`
	char *text;
	size_t text_size;
	/* Or the PNG itself in `text`, whether or not there is a file, with a small one
	 * to show of it: XRGB8888, `small_w` by `small_h`. */
	bool raw;
	uint32_t *small;
	int small_w, small_h;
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
	 * size of the slow ones, in a fraction of the time. (And to try two filters
	 * for every line takes longer than it saves.) */
	png_set_compression_level(png, 1);
	png_set_filter(png, 0, PNG_FILTER_UP);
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

/* The same in small, each point the middle of those it stands for. */
static uint32_t *smaller(const struct qoo_shot_job *job, int w, int h) {
	uint32_t *small = malloc((size_t)w * (size_t)h * sizeof(*small));
	if (!small) {
		return NULL;
	}
	for (int y = 0; y < h; y++) {
		int y1 = y * job->height / h, y2 = (y + 1) * job->height / h;
		for (int x = 0; x < w; x++) {
			int x1 = x * job->width / w, x2 = (x + 1) * job->width / w;
			uint64_t r = 0, g = 0, b = 0, n = 0;
			for (int v = y1; v < y2; v++) {
				const uint32_t *row = job->pixels + job->origin + v * job->down;
				for (int u = x1; u < x2; u++, n++) {
					uint32_t p = row[u * job->across];
					r += (p >> 16) & 255;
					g += (p >> 8) & 255;
					b += p & 255;
				}
			}
			n += n == 0;
			small[y * w + x] = 0xff000000 | (uint32_t)(r / n) << 16 |
				(uint32_t)(g / n) << 8 | (uint32_t)(b / n);
		}
	}
	return small;
}

/* A small one, to show beside what is said of it. */
static void shrink(struct qoo_shot_job *job) {
	double by = fmin(1, fmin((double)QOO_SMALL_W / job->width,
		(double)QOO_SMALL_H / job->height));
	int w = (int)fmax(1, job->width * by), h = (int)fmax(1, job->height * by);
	job->small = smaller(job, w, h);
	if (job->small) {
		job->small_w = w;
		job->small_h = h;
	}
}

/* No bigger than was asked for. */
static bool reduce(struct qoo_shot_job *job) {
	if (job->to_w == job->width && job->to_h == job->height) {
		return true;
	}
	uint32_t *small = smaller(job, job->to_w, job->to_h);
	if (!small) {
		return false;
	}
	free(job->pixels);
	job->pixels = small;
	job->width = job->to_w;
	job->height = job->to_h;
	job->origin = 0;
	job->across = 1;
	job->down = job->to_w;
	return true;
}

static void *shot_work(void *data) {
	struct qoo_shot_job *job = data;
	struct bytes bytes = {0};
	job->ok = reduce(job) && encode(job, &bytes);
	if (job->ok && job->path) {
		FILE *file = fopen(job->path, "wbe");
		job->ok = file && fwrite(bytes.data, 1, bytes.size, file) == bytes.size;
		if (file) {
			job->ok = fclose(file) == 0 && job->ok;
		}
	} else if (job->ok && !job->raw) {
		job->text = base64(bytes.data, bytes.size, &job->text_size);
		job->ok = job->text != NULL;
	}
	if (job->raw) {
		shrink(job);
		job->text = (char *)bytes.data;
		job->text_size = bytes.size;
		bytes.data = NULL;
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
	free(job->small);
	free(job);
	return 0;
}

/* ---- what is not for whoever asked ---------------------------------------- */

struct parts {
	pixman_region32_t *region;
	const struct qoo_map *map;
	int x, y;    // where the window is
	bool solid;  // only what nothing can be seen through
};

static void part_add(struct parts *parts, struct wlr_box box, int grow) {
	qoo_map_box(parts->map, &box);
	box.x -= grow;
	box.y -= grow;
	box.width += 2 * grow;
	box.height += 2 * grow;
	if (box.width > 0 && box.height > 0) {
		pixman_region32_union_rect(parts->region, parts->region, box.x, box.y,
			(unsigned)box.width, (unsigned)box.height);
	}
}

static void part_buffer(struct wlr_scene_buffer *buffer, int x, int y, void *data) {
	struct parts *parts = data;
	const struct qoo_part *is = buffer->node.data;
	if (is && is->kind == QOO_PART_SHADE) {
		return; // (it says no more than that there is a window)
	}
	struct wlr_box box = {x, y, buffer->dst_width, buffer->dst_height};
	if (box.width <= 0 && buffer->buffer) {
		box.width = buffer->buffer->width;
		box.height = buffer->buffer->height;
	}
	if (!parts->solid) {
		part_add(parts, box, 1);
		return;
	}
	struct wlr_scene_surface *shows = wlr_scene_surface_try_from_buffer(buffer);
	if (!shows || buffer->opacity < 1) {
		return;
	}
	/* Opaque rectangles start at the surface origin, even when the
	 * scene buffer starts farther in because of a clip. */
	x -= buffer->node.x;
	y -= buffer->node.y;
	int n = 0;
	const pixman_box32_t *rects =
		pixman_region32_rectangles(&shows->surface->opaque_region, &n);
	for (int i = 0; i < n; i++) {
		struct wlr_box solid, at = {x + rects[i].x1, y + rects[i].y1,
			rects[i].x2 - rects[i].x1, rects[i].y2 - rects[i].y1};
		if (wlr_box_intersection(&solid, &at, &box)) {
			part_add(parts, solid, parts->map->zoom == 1 ? 0 : -1);
		}
	}
}

/* Everything a window draws: its frame, what is in it, and its menus. */
static void window_parts(struct qoo_toplevel *toplevel, pixman_region32_t *region,
		bool solid) {
	struct qoo_map map;
	qoo_toplevel_map(toplevel, &map);
	struct parts parts = {.region = region, .map = &map, .solid = solid};
	if (!solid) {
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		part_add(&parts, frame, 1);
	}
	wlr_scene_node_for_each_buffer(&toplevel->tree->node, part_buffer, &parts);
}

/* May it see that window at all? (Not one of a screen or a desktop that it is kept
 * off, either: it can be over the edge of that, and be here.) */
bool qoo_sees(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	return qoo_may(cursor, toplevel, QOO_SEE) &&
		qoo_level_told(cursor, toplevel) >= QOO_SEE;
}

/* What there is on this screen (or on that desktop out of sight) that `cursor`
 * is not to see, in layout coordinates: windows, except where another one that
 * it may see covers them, and wherever else they are called by name. */
static void not_for(struct qoo_cursor *cursor, struct qoo_output *output,
		struct qoo_shadow *view, pixman_region32_t *hidden) {
	struct qoo_server *server = output->server;
	struct qoo_toplevel *toplevel;
	bool any = false;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) { // (from behind)
		if (!toplevel->mapped || !qoo_toplevel_visible(toplevel) ||
				qoo_toplevel_view(toplevel) != view) {
			continue;
		}
		if (!qoo_sees(cursor, toplevel)) {
			window_parts(toplevel, hidden, false);
			any = true;
		} else if (any) {
			pixman_region32_t over;
			pixman_region32_init(&over);
			window_parts(toplevel, &over, true);
			pixman_region32_subtract(hidden, hidden, &over);
			pixman_region32_fini(&over);
		}
	}
	/* Icons travel over other windows. Nothing in the window stack
	 * can cover them. Include every part, even beyond the source's
	 * output, and undo only the offset of the screen being read. */
	struct qoo_map glass = {view ? -view->dx : 0, view ? -view->dy : 0, 1};
	struct parts icon = {.region = hidden, .map = &glass};
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &server->cseats, link) {
		if (cs->drag_icon && (!cs->drag_window || !cs->drag_window->mapped ||
				!qoo_sees(cursor, cs->drag_window))) {
			wlr_scene_node_for_each_buffer(&cs->drag_icon->node, part_buffer, &icon);
		}
	}
	qoo_panel_not_for(cursor, output, view, hidden);
	if (!view) {
		qoo_notify_private(cursor, hidden);
	}
	/* (With its shadow: that is as high as what was found, and not all it can take.) */
	int side = 0, top = 0, bottom = 0;
	qoo_shade_reach(qoo_look()->shadows ? QOO_SHADE_HIGH : QOO_SHADE_NONE, &side, &top, &bottom);
	struct qoo_cursor *other;
	wl_list_for_each(other, &server->cursors, link) {
		struct qoo_launcher *launcher = other->launcher;
		if (launcher && qoo_cursor_view(other) == view) {
			int height = qoo_popup_private_height(launcher, cursor);
			if (height > 0) {
				int from = launcher->y - top; // (there is none of it on the bar)
				from = from < launcher->area.y ? launcher->area.y : from;
				from = from > launcher->y ? launcher->y : from;
				pixman_region32_union_rect(hidden, hidden, launcher->x - side, from,
					(unsigned)(launcher->width + 2 * side),
					(unsigned)(launcher->y + height + bottom - from));
			}
		}
	}
}

/* Is any window of this server not this cursor's to see? */
bool qoo_hides_any(struct qoo_cursor *cursor) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &cursor->server->toplevels, link) {
		if (toplevel->mapped && !qoo_sees(cursor, toplevel)) {
			return true;
		}
	}
	return false;
}

/* Paint over that, in the picture as it was read: what there is of it in `want`
 * (points of the screen, the first of which is at `origin`). */
static void paint_over(struct qoo_shot_job *job, ptrdiff_t origin,
		const struct wlr_box *box, double sx, double sy, const struct wlr_box *want,
		const pixman_region32_t *hidden) {
	int n = 0;
	const pixman_box32_t *rects = pixman_region32_rectangles(hidden, &n);
	for (int i = 0; i < n; i++) {
		int x1 = (int)floor((rects[i].x1 - box->x) * sx), y1 = (int)floor((rects[i].y1 - box->y) * sy);
		int x2 = (int)ceil((rects[i].x2 - box->x) * sx), y2 = (int)ceil((rects[i].y2 - box->y) * sy);
		x1 = x1 < want->x ? want->x : x1;
		y1 = y1 < want->y ? want->y : y1;
		x2 = x2 > want->x + want->width ? want->x + want->width : x2;
		y2 = y2 > want->y + want->height ? want->y + want->height : y2;
		for (int y = y1; y < y2; y++) {
			ptrdiff_t row = origin + y * job->down;
			for (int x = x1; x < x2; x++) {
				job->pixels[row + x * job->across] = 0xff333845; // (as a box is for a guest)
			}
		}
	}
}

/* The pointer that the monitor draws itself is not in its picture: paint it into what was
 * read of that (`from`: which part of the buffer). False: it could not be read. */
static bool paint_pointer(struct qoo_shot_job *job, struct qoo_output *output,
		const struct wlr_box *from) {
	int x, y;
	struct wlr_buffer *image = qoo_hw_image(output, &x, &y);
	if (!image) {
		return true;
	}
	/* (Through the renderer: with GL the image is in the card's memory.) */
	struct wlr_texture *texture = wlr_texture_from_buffer(output->server->renderer, image);
	size_t stride = (size_t)image->width * 4;
	uint32_t *pixels = malloc(stride * (size_t)image->height);
	bool ok = texture && pixels &&
		wlr_texture_read_pixels(texture, &(struct wlr_texture_read_pixels_options){
			.data = pixels,
			.format = DRM_FORMAT_ARGB8888,
			.stride = (uint32_t)stride,
		});
	if (texture) {
		wlr_texture_destroy(texture);
	}
	pixman_image_t *over = ok ? pixman_image_create_bits(PIXMAN_a8r8g8b8, image->width,
		image->height, pixels, (int)stride) : NULL;
	pixman_image_t *under = ok ? pixman_image_create_bits(PIXMAN_x8r8g8b8, from->width,
		from->height, job->pixels, from->width * 4) : NULL;
	ok = over && under;
	if (ok) {
		pixman_image_composite32(PIXMAN_OP_OVER, over, NULL, under, 0, 0, 0, 0, x - from->x,
			y - from->y, image->width, image->height);
	}
	if (over) {
		pixman_image_unref(over);
	}
	if (under) {
		pixman_image_unref(under);
	}
	free(pixels);
	return ok;
}

/* `shown`, which is what `on` shows at `box`, or the part of it inside
 * `crop` (both in the same coordinates), without what is in `hidden`, as a PNG: into the file at `path`,
 * or with no path as base64 text. `screen` is the one whose own picture it is, if it is.
 * *taken is the part pictured; with `most`, its longer side has no more points than that,
 * in the picture. `done` is called with it once it is ready: `raw` with the PNG
 * itself. NULL if there is no picture to take. */
struct qoo_shot_job *qoo_shot_of(struct qoo_server *server, struct wlr_output *on,
		struct qoo_output *screen, struct wlr_buffer *shown, const struct wlr_box *box,
		const struct wlr_box *crop, const pixman_region32_t *hidden, int most, const char *path,
		bool raw, struct wlr_box *taken, int *width, int *height, qoo_shot_done done, void *data) {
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
	/* The screen the way it is seen: W x H pixels, and what is wanted of them. (No
	 * more than that is read: a window is a small part of a screen, as a rule.) */
	enum wl_output_transform turned = on->transform, back = wlr_output_transform_invert(turned);
	int full_w = (int)texture->width, full_h = (int)texture->height;
	int seen_w = turned & 1 ? full_h : full_w, seen_h = turned & 1 ? full_w : full_h;
	double sx = (double)seen_w / box->width, sy = (double)seen_h / box->height;
	struct wlr_box from, want = {(int)((part.x - box->x) * sx), (int)((part.y - box->y) * sy),
		(int)(part.width * sx), (int)(part.height * sy)};
	/* Below scale 1 even a single point (PickColor) has a pixel to read. */
	if (!want.width) want.width = 1;
	if (!want.height) want.height = 1;
	wlr_box_transform(&from, &want, back, seen_w, seen_h);
	bool ok = job && want.width > 0 && want.height > 0 &&
		want.x + want.width <= seen_w && want.y + want.height <= seen_h;
	if (job) {
		job->finished = -1;
		job->pixels = ok ? malloc((size_t)from.width * (size_t)from.height * 4) : NULL;
	}
	ok = ok && job->pixels &&
		wlr_texture_read_pixels(texture, &(struct wlr_texture_read_pixels_options){
			.data = job->pixels,
			.format = DRM_FORMAT_XRGB8888,
			.stride = (uint32_t)from.width * 4,
			.src_box = from,
		});
	wlr_texture_destroy(texture);
	ok = ok && (!screen || paint_pointer(job, screen, &from));
	if (ok) {
		/* Where three points of the screen are in what was read says where all of
		 * them are. */
		ptrdiff_t at[3];
		for (int i = 0; i < 3; i++) {
			struct wlr_box dot = {i == 1, i == 2, 1, 1};
			wlr_box_transform(&dot, &dot, back, seen_w, seen_h);
			at[i] = (ptrdiff_t)(dot.y - from.y) * from.width + dot.x - from.x;
		}
		job->across = at[1] - at[0];
		job->down = at[2] - at[0];
		if (hidden) {
			paint_over(job, at[0], box, sx, sy, &want, hidden);
		}
		job->width = want.width;
		job->height = want.height;
		/* (Said here: the thread has it from now on.) */
		double by = most > 0 ? fmin(1, (double)most / (want.width > want.height ? want.width : want.height)) : 1;
		*width = job->to_w = (int)fmax(1, round(want.width * by));
		*height = job->to_h = (int)fmax(1, round(want.height * by));
		job->origin = at[0] + want.x * job->across + want.y * job->down;
		job->path = path ? strdup(path) : NULL;
		job->raw = raw;
		job->done = done;
		job->data = data;
		job->finished = eventfd(0, EFD_CLOEXEC);
		ok = job->finished >= 0 && (!path || job->path);
		/* (First whoever waits for it: else it would never be put away.) */
		job->source = ok ? wl_event_loop_add_fd(server->loop, job->finished,
			WL_EVENT_READABLE, shot_finished, job) : NULL;
		ok = job->source && pthread_create(&job->thread, NULL, shot_work, job) == 0;
	}
	if (!ok) {
		if (job) {
			if (job->source) {
				wl_event_source_remove(job->source);
			}
			if (job->finished >= 0) {
				close(job->finished);
			}
			free(job->pixels);
			free(job->path);
			free(job);
		}
		return NULL;
	}
	*taken = part;
	return job;
}

/* Bring the picture up to date with anything that has just changed. False if that
 * cannot be done at this moment (a monitor is still busy with the last one): what
 * there is of it is from before, and is not to be taken for how things are. */
bool qoo_shot_ready(struct qoo_output *output, struct qoo_shadow *view) {
	struct qoo_server *server = output->server;
	qoo_panel_flush(server);
	struct wlr_scene_output *scene_output = view ? view->scene_output :
		wlr_scene_get_scene_output(server->scene, output->wlr_output);
	if (!scene_output || wlr_box_empty(&output->box)) {
		return true; // (there is none, which is said elsewhere)
	}
	qoo_audience_prompt(output, view ? view->desktop : output->desktop);
	if (!view) {
		qoo_match_cover(output); // (not in a picture of it)
		qoo_plane_tick(output);
		qoo_picks_draw(server, output, NULL);
		if (output->sleeping) {
			return qoo_sleep_picture(output);
		}
		/* (A pointer that the monitor draws itself is painted in as it is now.) */
		return (output->hw && !qoo_output_changed(output)) || qoo_output_draw(output);
	}
	qoo_shades_follow(server);
	return wlr_scene_output_commit(scene_output, NULL);
}

/* The picture `output` is showing as of now (with a view: that desktop of it,
 * which is drawn out of sight, in the place of the screen's), or the part of
 * it inside `crop` (layout coordinates); as it is for `cursor`, if there is
 * one: what that one may not see is a grey box. (`most` is as above.) After
 * qoo_shot_ready(). */
struct qoo_shot_job *qoo_shot(struct qoo_output *output, struct qoo_shadow *view,
		struct qoo_cursor *cursor,
		const struct wlr_box *crop, int most, const char *path, struct wlr_box *taken,
		int *width, int *height, qoo_shot_done done, void *data) {
	struct qoo_server *server = output->server;
	pixman_region32_t hidden;
	pixman_region32_init(&hidden);
	if (cursor) {
		not_for(cursor, output, view, &hidden);
	}
	struct qoo_shot_job *job = qoo_shot_of(server, output->wlr_output, view ? NULL : output,
		view ? view->shown : output->shown, &output->box, crop, &hidden, most, path, false, taken,
		width, height, done, data);
	pixman_region32_fini(&hidden);
	return job;
}

/* What that screen would show at this moment, in a picture of its own: the one that
 * is on it stays as it is, and nothing flickers. */
static struct wlr_buffer *drawn_apart(struct qoo_server *server,
		struct wlr_scene_output *scene_output) {
	struct wlr_output *on = scene_output->output;
	struct wlr_swapchain *swapchain = on->swapchain ? wlr_swapchain_create(
		server->allocator, on->width, on->height, &on->swapchain->format) : NULL;
	if (!swapchain) {
		return NULL;
	}
	qoo_shades_follow(server);
	struct wlr_output_state state;
	wlr_output_state_init(&state);
	struct wlr_buffer *drawn = NULL;
	if (wlr_scene_output_build_state(scene_output, &state,
			&(struct wlr_scene_output_state_options){.swapchain = swapchain}) &&
			(state.committed & WLR_OUTPUT_STATE_BUFFER)) {
		drawn = wlr_buffer_lock(state.buffer);
	}
	wlr_output_state_finish(&state);
	wlr_swapchain_destroy(swapchain);
	return drawn;
}

/* A picture for somebody who asked for one with a key: of a monitor, or of the
 * screen of their own that they have. It is as they see it, but for the pointers, the
 * names at those, and what there is on it to choose a part with. What they may not
 * see is a grey box. *why says why not, if there is none. */
struct qoo_shot_job *qoo_shot_clean(struct qoo_cursor *cursor, struct qoo_output *output,
		struct qoo_audience *audience, const struct wlr_box *crop, const char *path,
		int *width, int *height, qoo_shot_done done, void *data, const char **why) {
	struct qoo_server *server = cursor->server;
	struct wlr_scene_output *scene_output = audience ? audience->scene_output :
		wlr_scene_get_scene_output(server->scene, output->wlr_output);
	*why = "The picture could not be taken.";
	if (!scene_output || server->locked || (output && output->sleeping)) {
		return NULL;
	}
	if (output && (qoo_cursor_restricted(cursor) || qoo_hides_any(cursor)) &&
			(qoo_overview_open_on(output) || qoo_panel_previews(output))) {
		*why = "Somebody is looking through the desktops. Try again when they are done.";
		return NULL; // (the ones that are not for them are on it too)
	}
	struct wlr_box all = {0, 0, 0, 0}, taken;
	if (audience) {
		all.width = audience->width;
		all.height = audience->height;
		qoo_audience_refresh(audience);
	} else {
		all = output->box;
		if (qoo_anim_busy(output) || output->slide) { // (what is on its way out may not be for them)
			qoo_anim_settle(server, output);
		}
		qoo_panel_flush(server);
		qoo_plane_tick(output);
		qoo_match_cover(output);
	}
	/* (What is switched off here is on again before the next picture is due.) */
	struct wlr_scene_node *without[2] = {
		audience ? &audience->pointer->node : &server->layer_overlay->node,
		audience && audience->people ? &audience->people->node : NULL};
	bool was[2] = {false, false};
	for (int i = 0; i < 2; i++) {
		was[i] = without[i] && without[i]->enabled;
		if (was[i]) wlr_scene_node_set_enabled(without[i], false);
	}
	qoo_picks_show(server, false);
	struct wl_list pointers;
	wl_list_init(&pointers);
	wl_list_insert_list(&pointers, &scene_output->output->cursors);
	wl_list_init(&scene_output->output->cursors);
	struct wlr_buffer *drawn = drawn_apart(server, scene_output);
	wl_list_insert_list(&scene_output->output->cursors, &pointers);
	qoo_picks_show(server, true);
	for (int i = 0; i < 2; i++) {
		if (was[i]) wlr_scene_node_set_enabled(without[i], true);
	}
	if (!drawn) {
		return NULL;
	}
	pixman_region32_t hidden;
	pixman_region32_init(&hidden);
	if (output) {
		not_for(cursor, output, NULL, &hidden);
	}
	struct qoo_shot_job *job = qoo_shot_of(server, scene_output->output, NULL, drawn, &all,
		crop, &hidden, 0, path, true, &taken, width, height, done, data);
	pixman_region32_fini(&hidden);
	wlr_buffer_unlock(drawn);
	return job;
}

/* The small one of a picture that is ready, as long as `done` has it. */
const uint32_t *qoo_shot_small(struct qoo_shot_job *job, int *width, int *height) {
	*width = job->small_w;
	*height = job->small_h;
	return job->small;
}

/* Whoever wanted it has gone. (The thread runs to its end by itself.) */
void qoo_shot_forget(struct qoo_shot_job *job) {
	job->done = NULL;
}
