/*
 * Drawing the pictures of screens with the processor, on several of its cores.
 *
 * It is what wlroots has for that (render/pixman), and draws point for point the same. But
 * that one puts one thing after another into the picture, on one core. Where all of a large
 * screen is new, as when somebody scrolls a page or moves over an infinite desktop, that
 * took longer than there is for a picture (16 ms for one of 3456x2234, with giving it to the
 * graphics card), while the other cores had nothing to do.
 *
 * So here a picture is only drawn once all is known that belongs in it (the end of the
 * pass). It is cut into strips, and each core that is free takes the next strip, with
 * everything in it from the back to the front. That alone is a sixth less work, as a strip
 * stays in reach of the core. What is not large is drawn by the one that is here.
 *
 * Nothing but this runs on those threads, and it waits for them before it goes on. They
 * see memory, and nothing of the compositor.
 */
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <drm_fourcc.h>
#include <pixman.h>
#include <wlr/render/interface.h>
#include <wlr/render/pixman.h>
#include <wlr/util/log.h>
#include <wlr/util/transform.h>

#include "qoo.h"

/* So many of them. A third or fourth finds little to do: it is memory that they wait for, and
 * the processor is at work all that time. */
#define CORES 2
#ifndef STRIP
#define STRIP 32          // lines (so that all of one stays in reach of the core that draws it)
#endif
#define MANY 400000        // from so many points on a picture is drawn in strips
#define SCALED 4          // so much longer takes one that is made larger or smaller
/* With less than this one core is done in about half the time that there is for a picture, and
 * the second takes more of the processor than it is worth: a page that scrolls on a screen of
 * 3456x2234 is 7 million. It was seen 2 ms sooner, for half as much work again. What the second
 * one is for is the view of all desktops, an infinite one, and larger screens. (If somebody has
 * said how many cores there are to be, they are meant to be used.) */
#define ALONE 8000000
#define ALONE_SAID 1500000

/* ---- the other cores ------------------------------------------------------------- */

static struct {
	pthread_mutex_t lock;
	pthread_cond_t begin, end;
	int threads;   // how many there are, not counting this one. -1: not looked yet
	uint64_t alone; // with less to do than this they are not woken
	unsigned turn; // goes up with each piece of work
	int busy;      // threads that are not done with this one
	void (*work)(void *data, int i);
	void *data;
	int n;
	atomic_int next;
} cores = {.lock = PTHREAD_MUTEX_INITIALIZER, .begin = PTHREAD_COND_INITIALIZER,
	.end = PTHREAD_COND_INITIALIZER, .threads = -1, .alone = ALONE_SAID};

static void take_turns(void) {
	for (int i; (i = atomic_fetch_add(&cores.next, 1)) < cores.n;) {
		cores.work(cores.data, i);
	}
}

static void *core(void *data) {
	unsigned seen = 0;
	pthread_mutex_lock(&cores.lock);
	for (;;) {
		while (cores.turn == seen) {
			pthread_cond_wait(&cores.begin, &cores.lock);
		}
		seen = cores.turn;
		pthread_mutex_unlock(&cores.lock);
		take_turns();
		pthread_mutex_lock(&cores.lock);
		if (--cores.busy == 0) {
			pthread_cond_signal(&cores.end);
		}
	}
	return NULL;
}

/* (QOO_CORES=1: all of it on this one.) */
static void wake_first(void) {
	cpu_set_t may;
	int n = sched_getaffinity(0, sizeof(may), &may) == 0 ? CPU_COUNT(&may) : 1;
	const char *said = getenv("QOO_CORES");
	n = n > CORES ? CORES : n;
	bool so = said && atoi(said) > 0 && atoi(said) <= 16;
	n = so ? atoi(said) : n;
	cores.alone = so ? ALONE_SAID : ALONE;
	/* A signal is for the one that waits for it. But memory of a program that has gone from
	 * under a picture (SIGBUS) is for whoever was reading it: wlroots puts other there. */
	sigset_t none, was;
	sigfillset(&none);
	const int own[] = {SIGBUS, SIGSEGV, SIGILL, SIGFPE, SIGABRT, SIGTRAP};
	for (size_t i = 0; i < sizeof(own) / sizeof(own[0]); i++) {
		sigdelset(&none, own[i]);
	}
	pthread_sigmask(SIG_BLOCK, &none, &was);
	cores.threads = 0;
	pthread_attr_t attr;
	pthread_attr_init(&attr);
	pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
	pthread_attr_setstacksize(&attr, 512 * 1024);
	for (pthread_t thread; cores.threads < n - 1 &&
			pthread_create(&thread, &attr, core, NULL) == 0;) {
		cores.threads++;
	}
	pthread_attr_destroy(&attr);
	pthread_sigmask(SIG_SETMASK, &was, NULL);
}

/* Do work(data, 0) to work(data, n - 1), which are so many points together: in any order, and
 * several at a time if it pays. Back once all of it is done. */
void qoo_share_work(void (*work)(void *data, int i), void *data, int n, uint64_t points) {
	if (points >= ALONE_SAID && cores.threads < 0) {
		wake_first();
	}
	if (points < cores.alone) {
		for (int i = 0; i < n; i++) {
			work(data, i);
		}
		return;
	}
	pthread_mutex_lock(&cores.lock);
	cores.work = work;
	cores.data = data;
	cores.n = n;
	atomic_store(&cores.next, 0);
	cores.busy = n > 1 ? cores.threads : 0;
	if (cores.busy) {
		cores.turn++;
		pthread_cond_broadcast(&cores.begin);
	}
	pthread_mutex_unlock(&cores.lock);
	take_turns();
	pthread_mutex_lock(&cores.lock);
	while (cores.busy) {
		pthread_cond_wait(&cores.end, &cores.lock);
	}
	pthread_mutex_unlock(&cores.lock);
}

/* ---- what is drawn --------------------------------------------------------------- */

/* The points of a buffer, while it is known that they are there. */
struct points {
	struct wlr_buffer *buffer;
	pixman_format_code_t format;
	void *data;
	int stride;
	bool open;
};

struct texture {
	struct wlr_texture base;
	struct wlr_buffer *buffer;
	uint32_t format;
	bool pad; // past its edge there is more of the same
};

struct op {
	pixman_op_t how;
	int from; // which of the pass's points; -1: `color` everywhere
	pixman_color_t color;
	bool pad, turned;
	struct pixman_transform turn;
	pixman_filter_t filter;
	float alpha;
	pixman_region32_t clip; // where in the picture
	int sx, sy, x, y, width, height;
};

struct painter {
	struct wlr_renderer base;
	struct wlr_drm_format_set formats;
};

struct pass {
	struct wlr_render_pass base;
	struct points to;
	struct op *ops;
	struct points *from;
	int n_ops, room_ops, n_from, room_from;
	bool straight; // each strip goes to the graphics card at once
	bool lost; // no memory: there is something missing
	int top;   // the first strip begins here
};

static const struct {
	uint32_t drm;
	pixman_format_code_t pixman;
} formats[] = {
	{DRM_FORMAT_ARGB8888, PIXMAN_a8r8g8b8}, {DRM_FORMAT_XBGR8888, PIXMAN_x8b8g8r8},
	{DRM_FORMAT_XRGB8888, PIXMAN_x8r8g8b8}, {DRM_FORMAT_ABGR8888, PIXMAN_a8b8g8r8},
	{DRM_FORMAT_RGBA8888, PIXMAN_r8g8b8a8}, {DRM_FORMAT_RGBX8888, PIXMAN_r8g8b8x8},
	{DRM_FORMAT_BGRA8888, PIXMAN_b8g8r8a8}, {DRM_FORMAT_BGRX8888, PIXMAN_b8g8r8x8},
	{DRM_FORMAT_RGB565, PIXMAN_r5g6b5}, {DRM_FORMAT_BGR565, PIXMAN_b5g6r5},
	{DRM_FORMAT_ARGB2101010, PIXMAN_a2r10g10b10}, {DRM_FORMAT_XRGB2101010, PIXMAN_x2r10g10b10},
	{DRM_FORMAT_ABGR2101010, PIXMAN_a2b10g10r10}, {DRM_FORMAT_XBGR2101010, PIXMAN_x2b10g10r10},
};

/* 0: it cannot be drawn. */
static pixman_format_code_t pixman_format(uint32_t drm) {
	for (size_t i = 0; i < sizeof(formats) / sizeof(formats[0]); i++) {
		if (formats[i].drm == drm) {
			return formats[i].pixman;
		}
	}
	return 0;
}

static bool open_points(struct points *points, uint32_t how) {
	uint32_t format = 0;
	size_t stride = 0;
	points->open = wlr_buffer_begin_data_ptr_access(points->buffer, how, &points->data, &format,
		&stride);
	points->format = points->open ? pixman_format(format) : 0;
	points->stride = (int)stride;
	return points->format != 0;
}

static void close_points(struct points *points) {
	if (points->open) {
		wlr_buffer_end_data_ptr_access(points->buffer);
	}
	wlr_buffer_unlock(points->buffer);
}

static pixman_image_t *image_of(const struct points *points) {
	return pixman_image_create_bits_no_clear(points->format, points->buffer->width,
		points->buffer->height, points->data, points->stride);
}

/* Draw that much of it. (Images are this thread's own: they hold what is asked of them.) */
static void draw(const struct pass *pass, const struct op *op, pixman_image_t *to,
		const pixman_region32_t *strip) {
	const pixman_box32_t *here = &op->clip.extents, *there = &strip->extents;
	if (here->y1 >= here->y2 || here->y2 <= there->y1 || here->y1 >= there->y2 ||
			(op->from >= 0 && !pass->from[op->from].format)) { // (what it was has gone)
		return;
	}
	pixman_region32_t clip;
	pixman_region32_init(&clip);
	pixman_region32_intersect(&clip, &op->clip, strip);
	pixman_image_t *from = NULL, *mask = NULL;
	if (pixman_region32_not_empty(&clip)) {
		from = op->from < 0 ? pixman_image_create_solid_fill(&op->color) :
			image_of(&pass->from[op->from]);
	}
	if (from) {
		if (op->pad) {
			pixman_image_set_repeat(from, PIXMAN_REPEAT_PAD);
		}
		if (op->turned) {
			pixman_image_set_transform(from, &op->turn);
			pixman_image_set_filter(from, op->filter, NULL, 0);
		}
		if (op->alpha != 1) {
			mask = pixman_image_create_solid_fill(&(pixman_color_t){
				.alpha = (uint16_t)(0xFFFF * op->alpha)});
		}
		pixman_image_set_clip_region32(to, &clip);
		pixman_image_composite32(op->how, from, mask, to, op->sx, op->sy, 0, 0, op->x, op->y,
			op->width, op->height);
		if (mask) {
			pixman_image_unref(mask);
		}
		pixman_image_unref(from);
	}
	pixman_region32_fini(&clip);
}

static void draw_strip(void *data, int i) {
	struct pass *pass = data;
	pixman_image_t *to = image_of(&pass->to);
	int top = pass->top + i * STRIP;
	pixman_region32_t strip;
	pixman_region32_init_rect(&strip, 0, top, (unsigned)pass->to.buffer->width, STRIP);
	for (int k = 0; to && k < pass->n_ops; k++) {
		draw(pass, &pass->ops[k], to, &strip);
	}
	pixman_region32_fini(&strip);
	if (to) {
		pixman_image_unref(to);
	}
	if (pass->straight) {
		qoo_given_strip(top, top + STRIP);
	}
}

static void draw_here(struct pass *pass) {
	pixman_image_t *to = image_of(&pass->to);
	pixman_region32_t everywhere;
	pixman_region32_init_rect(&everywhere, 0, 0, (unsigned)pass->to.buffer->width,
		(unsigned)pass->to.buffer->height);
	for (int i = 0; to && i < pass->n_ops; i++) {
		draw(pass, &pass->ops[i], to, &everywhere);
	}
	pixman_region32_fini(&everywhere);
	if (to) {
		pixman_image_unref(to);
	}
}

/* (QOO_CHECK_PICTURES=1.) What it comes to with nothing left out, by one core. */
static void *draw_apart(struct pass *pass) {
	size_t size = (size_t)pass->to.stride * (size_t)pass->to.buffer->height;
	void *there = pass->to.data, *apart = malloc(size);
	if (apart) {
		memcpy(apart, there, size);
		pass->to.data = apart;
		draw_here(pass);
		pass->to.data = there;
	}
	return apart;
}

static void compare(const struct pass *pass, void *apart) {
	size_t line = (size_t)pass->to.stride;
	for (int y = 0; y < pass->to.buffer->height; y++) {
		if (memcmp((char *)apart + (size_t)y * line, (char *)pass->to.data + (size_t)y * line, line)) {
			wlr_log(WLR_ERROR, "a picture is not what it should be, at line %d", y);
			abort();
		}
	}
	free(apart);
}

static void draw_strips(struct pass *pass, int top, int bottom, uint64_t work) {
	pixman_region32_t all;
	pixman_region32_init(&all);
	for (int i = 0; i < pass->n_ops; i++) {
		pixman_region32_union(&all, &all, &pass->ops[i].clip);
	}
	pass->top = top;
	pass->straight = qoo_given_strips(pass->to.buffer, &all);
	qoo_share_work(draw_strip, pass, (bottom - top + STRIP - 1) / STRIP, work);
	if (pass->straight) {
		qoo_given_strips_end();
	}
	pixman_region32_fini(&all);
}

static void draw_all(struct pass *pass) {
	const pixman_region32_t *need = qoo_given_need(pass->to.buffer);
	void *apart = qoo_pictures_checked() ? draw_apart(pass) : NULL;
	for (int i = 0; need && i < pass->n_ops; i++) {
		pixman_region32_intersect(&pass->ops[i].clip, &pass->ops[i].clip, need);
	}
	uint64_t work = 0;
	int top = pass->to.buffer->height, bottom = 0;
	for (int i = 0; i < pass->n_ops; i++) {
		const struct op *op = &pass->ops[i];
		const pixman_box32_t *box = pixman_region32_extents(&op->clip);
		if (box->y1 >= box->y2) {
			continue;
		}
		work += qoo_region_points(&op->clip) * (op->turned ? SCALED : 1);
		top = box->y1 < top ? box->y1 : top;
		bottom = box->y2 > bottom ? box->y2 : bottom;
	}
	if (work >= MANY) {
		draw_strips(pass, top, bottom, work);
	} else {
		draw_here(pass);
	}
	if (apart) {
		compare(pass, apart);
	}
}

static bool pass_submit(struct wlr_render_pass *base) {
	struct pass *pass = wl_container_of(base, pass, base);
	for (int i = 0; i < pass->n_from; i++) {
		open_points(&pass->from[i], WLR_BUFFER_DATA_PTR_ACCESS_READ);
	}
	draw_all(pass);
	for (int i = 0; i < pass->n_from; i++) {
		close_points(&pass->from[i]);
	}
	for (int i = 0; i < pass->n_ops; i++) {
		pixman_region32_fini(&pass->ops[i].clip);
	}
	close_points(&pass->to);
	bool ok = !pass->lost;
	free(pass->ops);
	free(pass->from);
	free(pass);
	return ok;
}

/* One more thing to draw, over this much of the picture (`clip` NULL: all of it). NULL: there
 * is nothing of it to be seen. */
static struct op *add(struct pass *pass, const struct wlr_box *box, const pixman_region32_t *clip) {
	if (pass->n_ops == pass->room_ops) {
		int room = pass->room_ops ? 2 * pass->room_ops : 32;
		struct op *ops = realloc(pass->ops, (size_t)room * sizeof(*ops));
		if (!ops) {
			pass->lost = true;
			return NULL;
		}
		pass->ops = ops;
		pass->room_ops = room;
	}
	struct op *op = &pass->ops[pass->n_ops];
	*op = (struct op){.from = -1, .alpha = 1, .x = box->x, .y = box->y, .width = box->width,
		.height = box->height};
	pixman_region32_init_rect(&op->clip, 0, 0, (unsigned)pass->to.buffer->width,
		(unsigned)pass->to.buffer->height);
	pixman_region32_intersect_rect(&op->clip, &op->clip, box->x, box->y,
		(unsigned)(box->width > 0 ? box->width : 0), (unsigned)(box->height > 0 ? box->height : 0));
	if (clip) {
		pixman_region32_intersect(&op->clip, &op->clip, clip);
	}
	if (!pixman_region32_not_empty(&op->clip)) {
		pixman_region32_fini(&op->clip);
		return NULL;
	}
	pass->n_ops++;
	return op;
}

/* (The same one may be there many times: a window, and small copies of it.) */
static int points_of(struct pass *pass, struct wlr_buffer *buffer) {
	for (int i = pass->n_from - 1; i >= 0; i--) {
		if (pass->from[i].buffer == buffer) {
			return i;
		}
	}
	if (pass->n_from == pass->room_from) {
		int room = pass->room_from ? 2 * pass->room_from : 32;
		struct points *from = realloc(pass->from, (size_t)room * sizeof(*from));
		if (!from) {
			return -1;
		}
		pass->from = from;
		pass->room_from = room;
	}
	pass->from[pass->n_from] = (struct points){.buffer = wlr_buffer_lock(buffer)};
	return pass->n_from++;
}

static pixman_op_t blending(enum wlr_render_blend_mode mode) {
	return mode == WLR_RENDER_BLEND_MODE_NONE ? PIXMAN_OP_SRC : PIXMAN_OP_OVER;
}

static void pass_add_rect(struct wlr_render_pass *base, const struct wlr_render_rect_options *options) {
	struct pass *pass = wl_container_of(base, pass, base);
	struct wlr_box box;
	wlr_render_rect_options_get_box(options, pass->to.buffer, &box);
	struct op *op = add(pass, &box, options->clip);
	if (op) {
		op->how = options->color.a == 1 ? PIXMAN_OP_SRC : blending(options->blend_mode);
		op->color = (pixman_color_t){
			.red = (uint16_t)(options->color.r * 0xFFFF), .green = (uint16_t)(options->color.g * 0xFFFF),
			.blue = (uint16_t)(options->color.b * 0xFFFF), .alpha = (uint16_t)(options->color.a * 0xFFFF)};
	}
}

/* Where in the texture a point of the picture is found, counted from the corner of where it
 * is drawn. (Read from below: this turns places, and not the image. The part that is wanted
 * is cut out, turned, and made as large as it is to be; as wlroots does it.) */
static void turn_for(struct pixman_transform *turn, enum wl_output_transform how,
		const struct wlr_box *part, double wide, double high) {
	int c = 1, s = 0, x = 0, y = 0; // (the cosine and sine of a quarter turn are whole)
	switch (how & 3) {
	case 1:
		c = 0, s = 1, y = part->width;
		break;
	case 2:
		c = -1, x = part->width, y = part->height;
		break;
	case 3:
		c = 0, s = -1, x = part->height;
		break;
	}
	pixman_transform_init_identity(turn);
	pixman_transform_scale(turn, NULL, pixman_double_to_fixed(wide), pixman_double_to_fixed(high));
	pixman_transform_translate(turn, NULL, -pixman_int_to_fixed(x), -pixman_int_to_fixed(y));
	pixman_transform_rotate(turn, NULL, pixman_int_to_fixed(c), pixman_int_to_fixed(s));
	if (how >= WL_OUTPUT_TRANSFORM_FLIPPED) {
		pixman_transform_translate(turn, NULL, -pixman_int_to_fixed(part->width), 0);
		pixman_transform_scale(turn, NULL, pixman_int_to_fixed(-1), pixman_int_to_fixed(1));
	}
	pixman_transform_translate(turn, NULL, pixman_int_to_fixed(part->x), pixman_int_to_fixed(part->y));
}

static const struct wlr_texture_impl texture_impl;

static void pass_add_texture(struct wlr_render_pass *base,
		const struct wlr_render_texture_options *options) {
	struct pass *pass = wl_container_of(base, pass, base);
	struct texture *texture = wl_container_of(options->texture, texture, base);
	struct wlr_fbox exact;
	wlr_render_texture_options_get_src_box(options, &exact);
	struct wlr_box part = {.x = (int)roundf((float)exact.x), .y = (int)roundf((float)exact.y),
		.width = (int)roundf((float)exact.width), .height = (int)roundf((float)exact.height)};
	struct wlr_box box, turned;
	wlr_render_texture_options_get_dst_box(options, &box);
	wlr_box_transform(&turned, &part, options->transform, pass->to.buffer->width,
		pass->to.buffer->height);
	bool plain = options->transform == WL_OUTPUT_TRANSFORM_NORMAL && turned.width == box.width &&
		turned.height == box.height;
	struct op *op = add(pass, &box, options->clip);
	if (!op) {
		return;
	}
	op->from = points_of(pass, texture->buffer);
	if (op->from < 0) {
		pixman_region32_fini(&op->clip);
		pass->n_ops--;
		pass->lost = true;
		return;
	}
	op->how = blending(options->blend_mode);
	op->alpha = wlr_render_texture_options_get_alpha(options);
	op->pad = texture->pad;
	if (plain) {
		op->sx = part.x;
		op->sy = part.y;
	} else {
		op->turned = true;
		op->filter = options->filter_mode == WLR_SCALE_FILTER_NEAREST ? PIXMAN_FILTER_NEAREST :
			PIXMAN_FILTER_BILINEAR;
		turn_for(&op->turn, options->transform, &part, turned.width / (double)box.width,
			turned.height / (double)box.height);
	}
}

static const struct wlr_render_pass_impl pass_impl = {
	.submit = pass_submit,
	.add_texture = pass_add_texture,
	.add_rect = pass_add_rect,
};

/* ---- what wlroots asks of it ------------------------------------------------------- */

static bool texture_read(struct wlr_texture *base,
		const struct wlr_texture_read_pixels_options *options) {
	struct texture *texture = wl_container_of(base, texture, base);
	pixman_format_code_t format = pixman_format(options->format);
	struct points points = {.buffer = wlr_buffer_lock(texture->buffer)};
	struct wlr_box box;
	wlr_texture_read_pixels_options_get_src_box(options, base, &box);
	bool ok = format && open_points(&points, WLR_BUFFER_DATA_PTR_ACCESS_READ);
	pixman_image_t *from = ok ? image_of(&points) : NULL;
	pixman_image_t *to = ok ? pixman_image_create_bits_no_clear(format, box.width, box.height,
		wlr_texture_read_pixel_options_get_data(options), (int)options->stride) : NULL;
	ok = from && to;
	if (ok) {
		pixman_image_composite32(PIXMAN_OP_SRC, from, NULL, to, box.x, box.y, 0, 0, 0, 0,
			box.width, box.height);
	}
	if (from) {
		pixman_image_unref(from);
	}
	if (to) {
		pixman_image_unref(to);
	}
	close_points(&points);
	return ok;
}

static uint32_t texture_format(struct wlr_texture *base) {
	struct texture *texture = wl_container_of(base, texture, base);
	return texture->format;
}

static void texture_destroy(struct wlr_texture *base) {
	struct texture *texture = wl_container_of(base, texture, base);
	wlr_buffer_unlock(texture->buffer);
	free(texture);
}

static const struct wlr_texture_impl texture_impl = {
	.read_pixels = texture_read,
	.preferred_read_format = texture_format,
	.destroy = texture_destroy,
};

static struct wlr_texture *texture_from(struct wlr_renderer *base, struct wlr_buffer *buffer) {
	void *data;
	uint32_t format;
	size_t stride;
	if (!wlr_buffer_begin_data_ptr_access(buffer, WLR_BUFFER_DATA_PTR_ACCESS_READ, &data, &format,
			&stride)) {
		return NULL;
	}
	wlr_buffer_end_data_ptr_access(buffer);
	/* (pixman goes by whole words: of anything else it makes no image, and nothing would be drawn.) */
	struct texture *texture = pixman_format(format) && stride % sizeof(uint32_t) == 0 ?
		calloc(1, sizeof(*texture)) : NULL;
	if (!texture) {
		return NULL;
	}
	wlr_texture_init(&texture->base, base, &texture_impl, (uint32_t)buffer->width,
		(uint32_t)buffer->height);
	texture->format = format;
	texture->buffer = wlr_buffer_lock(buffer);
	return &texture->base;
}

/* What is past the edge of this one is to be like the edge, and not see-through. (If it is
 * drawn here at all, and has no see-through points of its own.) */
void qoo_texture_pad(struct wlr_texture *base) {
	if (wlr_texture_is_pixman(base)) { // (QOO_PAINT=wlroots)
		pixman_image_t *image = wlr_pixman_texture_get_image(base);
		if (image && pixman_image_get_format(image) == PIXMAN_x8r8g8b8) {
			pixman_image_set_repeat(image, PIXMAN_REPEAT_PAD);
		}
		return;
	} else if (base->impl != &texture_impl) {
		return;
	}
	struct texture *texture = wl_container_of(base, texture, base);
	texture->pad = texture->format == DRM_FORMAT_XRGB8888;
}

static struct wlr_render_pass *pass_begin(struct wlr_renderer *base, struct wlr_buffer *buffer,
		const struct wlr_buffer_pass_options *options) {
	struct pass *pass = calloc(1, sizeof(*pass));
	if (!pass) {
		return NULL;
	}
	wlr_render_pass_init(&pass->base, &pass_impl);
	pass->to.buffer = wlr_buffer_lock(buffer);
	if (!open_points(&pass->to, WLR_BUFFER_DATA_PTR_ACCESS_READ | WLR_BUFFER_DATA_PTR_ACCESS_WRITE)) {
		close_points(&pass->to);
		free(pass);
		return NULL;
	}
	return &pass->base;
}

static const struct wlr_drm_format_set *texture_formats(struct wlr_renderer *base, uint32_t caps) {
	struct painter *painter = wl_container_of(base, painter, base);
	return caps & WLR_BUFFER_CAP_DATA_PTR ? &painter->formats : NULL;
}

static const struct wlr_drm_format_set *render_formats(struct wlr_renderer *base) {
	struct painter *painter = wl_container_of(base, painter, base);
	return &painter->formats;
}

static void painter_destroy(struct wlr_renderer *base) {
	struct painter *painter = wl_container_of(base, painter, base);
	wlr_drm_format_set_finish(&painter->formats);
	free(painter);
}

static const struct wlr_renderer_impl painter_impl = {
	.get_texture_formats = texture_formats,
	.get_render_formats = render_formats,
	.texture_from_buffer = texture_from,
	.destroy = painter_destroy,
	.begin_buffer_pass = pass_begin,
};

static struct wlr_renderer *painter_create(void) {
	struct painter *painter = calloc(1, sizeof(*painter));
	if (!painter) {
		return NULL;
	}
	wlr_renderer_init(&painter->base, &painter_impl, WLR_BUFFER_CAP_DATA_PTR);
	for (size_t i = 0; i < sizeof(formats) / sizeof(formats[0]); i++) {
		wlr_drm_format_set_add(&painter->formats, formats[i].drm, DRM_FORMAT_MOD_INVALID);
		wlr_drm_format_set_add(&painter->formats, formats[i].drm, DRM_FORMAT_MOD_LINEAR);
	}
	return &painter->base;
}

/* Does the processor draw? */
bool qoo_paints(const struct wlr_renderer *renderer) {
	return renderer->render_buffer_caps & WLR_BUFFER_CAP_DATA_PTR;
}

/* What wlroots would take here; or, where that is the processor, the one above. (With
 * QOO_PAINT=wlroots its own, to compare.) */
struct wlr_renderer *qoo_renderer_create(struct wlr_backend *backend) {
	struct wlr_renderer *renderer = wlr_renderer_autocreate(backend), *own = NULL;
	const char *asked = getenv("WLR_RENDERER"), *said = getenv("QOO_PAINT");
	if (!renderer && !(asked && !strcmp(asked, "pixman"))) {
		/* (Whoever asked for the graphics card is better off with a slower screen than none.) */
		wlr_log(WLR_ERROR, "%s does not work here: the processor draws instead",
			asked ? asked : "the graphics card");
		setenv("WLR_RENDERER", "pixman", 1);
		renderer = wlr_renderer_autocreate(backend);
	}
	if (renderer && wlr_renderer_is_pixman(renderer) && !(said && !strcmp(said, "wlroots"))) {
		own = painter_create();
	}
	if (own) {
		wlr_renderer_destroy(renderer);
	}
	return own ? own : renderer;
}
