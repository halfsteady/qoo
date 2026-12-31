/*
 * Memory for the pictures of screens, where the processor draws them.
 *
 * wlroots has an allocator for that (render/allocator/shm.c), and qoo has its
 * own for two reasons. As of 0.19.2 that one frees a buffer without saying so
 * first (wlr_buffer_finish). Whatever had taken note of it, such as a screen's
 * list of what has changed since each of its pictures, then points to memory
 * that has gone: whenever a screen gets another size, or ends. And its memory is
 * a file in /dev/shm, of which a container has 64 MB, handed out as it is
 * written to and not when it is asked for: once that is full, the next thing
 * drawn is the end of qoo. Here all of it is asked for at once, from where no
 * such limit is, and if there is none left there is one picture less.
 *
 * What a monitor shows has to be in memory of the graphics card, and there the
 * processor writes fast but reads very slowly: to draw something one can see
 * through, which takes reading what is under it, was measured to take two hundred
 * times as long (25 ms for a menu, with everybody waiting). So it is drawn in
 * ordinary memory there too, and the card gets each picture once it is done: what
 * is new in it, and no more (see "what the card is given").
 * Pictures that go to no monitor, such as those of people's own screens, have no
 * second one on the card.
 */
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <drm_fourcc.h>
#include <virtgpu_drm.h>
#include <xf86drm.h>
#include <wlr/interfaces/wlr_buffer.h>

#include "qoo.h"

struct memory {
	struct wlr_allocator base;
	struct wlr_allocator *card; // what makes the ones a monitor can show, or NULL
};

struct picture {
	struct wlr_buffer base;
	struct wlr_shm_attributes shm;
	void *data;
	size_t size;
	struct memory *memory;
	struct wlr_drm_format_set as; // what it can be on the card
	struct wlr_buffer *shown;     // the one there, once a monitor has asked for it
	bool writing;
	bool behind; // the one there lacks what was drawn last: qoo_given_add() is to follow
};

struct qoo_held qoo_pictures_held;
static uint64_t copied; // bytes that went to the card, ever
static bool holding; // what is drawn now is given to the card by qoo_given_add()

static void picture_destroy(struct wlr_buffer *base) {
	struct picture *picture = wl_container_of(base, picture, base);
	wlr_buffer_finish(base);
	wlr_buffer_drop(picture->shown);
	wlr_drm_format_set_finish(&picture->as);
	munmap(picture->data, picture->size);
	close(picture->shm.fd);
	qoo_pictures_held.n--;
	qoo_pictures_held.bytes -= picture->size;
	free(picture);
}

/* Give the card what has been drawn: what of it is in `fresh` (NULL: all of it, which takes
 * 0.3 ms for 1920x1080, and four times that for the screen of a good laptop). */
static bool picture_copy(struct picture *picture, struct wlr_buffer *to,
		const pixman_region32_t *fresh) {
	void *data;
	uint32_t format;
	size_t stride, line = (size_t)picture->shm.stride;
	const pixman_box32_t all = {0, 0, picture->base.width, picture->base.height}, *box = &all;
	int boxes = 1;
	if (fresh) {
		box = pixman_region32_rectangles(fresh, &boxes);
	}
	if (boxes == 0) {
		return true;
	}
	if (!wlr_buffer_begin_data_ptr_access(to, WLR_BUFFER_DATA_PTR_ACCESS_WRITE, &data,
			&format, &stride)) {
		return false;
	}
	for (; boxes-- > 0; box++) {
		/* (Only what there is of it.) */
		int x1 = box->x1 < 0 ? 0 : box->x1, x2 = box->x2 > all.x2 ? all.x2 : box->x2;
		int y1 = box->y1 < 0 ? 0 : box->y1, y2 = box->y2 > all.y2 ? all.y2 : box->y2;
		for (int y = y1; x2 > x1 && y < y2; y++) {
			memcpy((char *)data + (size_t)y * stride + (size_t)x1 * 4,
				(char *)picture->data + (size_t)y * line + (size_t)x1 * 4, (size_t)(x2 - x1) * 4);
			copied += (size_t)(x2 - x1) * 4;
		}
	}
	wlr_buffer_end_data_ptr_access(to);
	return true;
}

static bool picture_dmabuf(struct wlr_buffer *base, struct wlr_dmabuf_attributes *dmabuf) {
	struct picture *picture = wl_container_of(base, picture, base);
	if (!picture->shown && picture->memory->card) {
		picture->shown = wlr_allocator_create_buffer(picture->memory->card, base->width,
			base->height, wlr_drm_format_set_get(&picture->as, picture->shm.format));
		if (picture->shown && !picture_copy(picture, picture->shown, NULL)) {
			wlr_buffer_drop(picture->shown);
			picture->shown = NULL;
		}
		picture->behind = false;
	}
	return picture->shown && wlr_buffer_get_dmabuf(picture->shown, dmabuf);
}

static bool picture_shm(struct wlr_buffer *base, struct wlr_shm_attributes *shm) {
	struct picture *picture = wl_container_of(base, picture, base);
	*shm = picture->shm;
	return true;
}

static bool picture_begin(struct wlr_buffer *base, uint32_t flags, void **data,
		uint32_t *format, size_t *stride) {
	struct picture *picture = wl_container_of(base, picture, base);
	*data = picture->data;
	*format = picture->shm.format;
	*stride = (size_t)picture->shm.stride;
	picture->writing = flags & WLR_BUFFER_DATA_PTR_ACCESS_WRITE;
	return true;
}

static void picture_end(struct wlr_buffer *base) {
	struct picture *picture = wl_container_of(base, picture, base);
	if (picture->writing && holding) {
		picture->behind = true;
	} else if (picture->writing && picture->shown &&
			!picture_copy(picture, picture->shown, NULL)) {
		wlr_log(WLR_ERROR, "a picture could not be given to the graphics card");
	}
}

static const struct wlr_buffer_impl picture_impl = {
	.destroy = picture_destroy,
	.get_dmabuf = picture_dmabuf,
	.get_shm = picture_shm,
	.begin_data_ptr_access = picture_begin,
	.end_data_ptr_access = picture_end,
};

/* Does a point take four bytes in it? (Of all that can be drawn here nothing
 * else is asked for: a screen is one of these.) */
static bool is_plain(uint32_t format) {
	switch (format) {
	case DRM_FORMAT_XRGB8888: case DRM_FORMAT_ARGB8888:
	case DRM_FORMAT_XBGR8888: case DRM_FORMAT_ABGR8888:
	case DRM_FORMAT_RGBX8888: case DRM_FORMAT_RGBA8888:
	case DRM_FORMAT_BGRX8888: case DRM_FORMAT_BGRA8888:
	case DRM_FORMAT_XRGB2101010: case DRM_FORMAT_ARGB2101010:
	case DRM_FORMAT_XBGR2101010: case DRM_FORMAT_ABGR2101010:
		return true;
	}
	return false;
}

static struct wlr_buffer *create(struct wlr_allocator *allocator, int width,
		int height, const struct wlr_drm_format *format) {
	struct memory *memory = wl_container_of(allocator, memory, base);
	if (!is_plain(format->format) && memory->card) {
		return wlr_allocator_create_buffer(memory->card, width, height, format);
	}
	if (!is_plain(format->format) || width <= 0 || height <= 0 ||
			width > 1 << 14 || height > 1 << 14) {
		wlr_log(WLR_ERROR, "no picture of %dx%d in format 0x%x can be made", width,
			height, format->format);
		return NULL;
	}
	struct picture *picture = calloc(1, sizeof(*picture));
	if (!picture) {
		return NULL;
	}
	picture->memory = memory;
	picture->size = (size_t)width * 4 * (size_t)height;
	int fd = memfd_create("qoo-picture", MFD_CLOEXEC), trouble = fd < 0 ? errno : 0;
	do {
		trouble = fd < 0 ? trouble : posix_fallocate(fd, 0, (off_t)picture->size);
	} while (trouble == EINTR);
	for (size_t i = 0; memory->card && i < format->len; i++) {
		if (!wlr_drm_format_set_add(&picture->as, format->format, format->modifiers[i])) {
			trouble = ENOMEM;
		}
	}
	picture->data = trouble ? MAP_FAILED : mmap(NULL, picture->size,
		PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (picture->data == MAP_FAILED) {
		wlr_log(WLR_ERROR, "no memory for a picture of %dx%d", width, height);
		if (fd >= 0) {
			close(fd);
		}
		wlr_drm_format_set_finish(&picture->as);
		free(picture);
		return NULL;
	}
	picture->shm = (struct wlr_shm_attributes){.fd = fd, .format = format->format,
		.width = width, .height = height, .stride = width * 4};
	wlr_buffer_init(&picture->base, &picture_impl, width, height);
	qoo_pictures_held.n++;
	qoo_pictures_held.bytes += picture->size;
	return &picture->base;
}

static void destroy(struct wlr_allocator *allocator) {
	struct memory *memory = wl_container_of(allocator, memory, base);
	wlr_allocator_destroy(memory->card);
	free(memory);
}

static const struct wlr_allocator_interface allocator_impl = {
	.create_buffer = create,
	.destroy = destroy,
};

/* Pictures in ordinary memory; with `card`, which is this one's from now on, also
 * where a monitor finds them. It has to outlive them. */
struct wlr_allocator *qoo_allocator_over(struct wlr_allocator *card) {
	struct memory *memory = calloc(1, sizeof(*memory));
	if (!memory) {
		return NULL;
	}
	memory->card = card;
	wlr_allocator_init(&memory->base, &allocator_impl, card ? card->buffer_caps :
		(uint32_t)WLR_BUFFER_CAP_DATA_PTR | WLR_BUFFER_CAP_SHM);
	return &memory->base;
}

/* What wlroots would take here; or, where the processor draws, the one above. */
struct wlr_allocator *qoo_allocator_create(struct wlr_backend *backend,
		struct wlr_renderer *renderer) {
	struct wlr_allocator *allocator = wlr_allocator_autocreate(backend, renderer);
	if (!allocator || !(allocator->buffer_caps & WLR_BUFFER_CAP_DATA_PTR)) {
		return allocator;
	}
	if (allocator->buffer_caps & WLR_BUFFER_CAP_DMABUF) {
		return qoo_allocator_over(allocator);
	}
	wlr_allocator_destroy(allocator);
	return qoo_allocator_over(NULL);
}

/* ---- what the card is given --------------------------------------------------- */

/*
 * A monitor is shown its pictures in turn, of which there are two or three. When one comes
 * to be drawn on again, wlroots draws what is new since it was last: only that has to go to
 * the card, too. (To go by what is new since the picture before would leave out what came
 * with that one.)
 *
 * On a virtual machine's screen (virtio-gpu) nobody looks at the card's memory itself: the
 * kernel sends the host what is new there, once it is told to. But it does so only for the
 * picture that is on the screen already, and all of another (virtio_gpu_plane_atomic_check).
 * There the card has one picture, then, which is always the one on the screen, and only what
 * is new travels: a few KB for a letter that is typed, and not the 31 MB of a screen of
 * 3456x2234. That is so from Linux 7.4 on. The ones before do not forget that there was
 * another picture once (ignore_damage_clips), and send all of it. They, too, are spared
 * showing the host another one each time.
 */
struct qoo_given {
	struct wlr_damage_ring ring; // what is new since each picture was given to the card
	bool one;                    // the card has a single one:
	struct wlr_buffer *only;
	const struct wlr_buffer *last; // what was to be shown last (only to tell it from others)
	bool whole;                  // what the card has is not to be relied on
};

static bool virtio_has(int fd, uint64_t what, bool *yes) {
	int value = 0;
	struct drm_virtgpu_getparam ask = {.param = what, .value = (uintptr_t)&value};
	if (drmIoctl(fd, DRM_IOCTL_VIRTGPU_GETPARAM, &ask) != 0) {
		return false;
	}
	*yes = value != 0;
	return true;
}

/* Is what is on this screen a copy, that the kernel makes when it is told what is new? (Not
 * with "blobs" and no 3D: there the host may look into this very memory.) */
static bool screen_is_copy(struct wlr_output *output) {
	int fd = wlr_backend_get_drm_fd(output->backend);
	drmVersion *driver = drmGetVersion(fd);
	bool virtio = driver && !strcmp(driver->name, "virtio_gpu"), blobs = true, gl = false;
	drmFreeVersion(driver);
	return virtio && virtio_has(fd, VIRTGPU_PARAM_RESOURCE_BLOB, &blobs) &&
		virtio_has(fd, VIRTGPU_PARAM_3D_FEATURES, &gl) && (gl || !blobs);
}

struct qoo_given *qoo_given_create(struct wlr_output *output) {
	struct qoo_given *given = calloc(1, sizeof(*given));
	wlr_damage_ring_init(&given->ring);
	given->one = screen_is_copy(output);
	return given;
}

void qoo_given_destroy(struct qoo_given *given) {
	wlr_damage_ring_finish(&given->ring);
	wlr_buffer_drop(given->only);
	free(given);
}

/* From here to the next qoo_given_add() pictures are drawn that it will give the card. */
void qoo_given_wait(void) {
	holding = true;
}

/* (To make sure of all this, at the cost of reading the card's memory: QOO_CHECK_PICTURES=1.) */
static void check(struct picture *picture, struct wlr_buffer *there) {
	static int wanted = -1;
	if (wanted < 0) {
		const char *said = getenv("QOO_CHECK_PICTURES");
		wanted = said && !strcmp(said, "1");
	}
	void *data;
	uint32_t format;
	size_t stride;
	if (!wanted || !there || !wlr_buffer_begin_data_ptr_access(there,
			WLR_BUFFER_DATA_PTR_ACCESS_READ, &data, &format, &stride)) {
		return;
	}
	for (size_t y = 0; y < (size_t)picture->base.height; y++) {
		if (memcmp((char *)data + y * stride, (char *)picture->data +
				y * (size_t)picture->shm.stride, (size_t)picture->base.width * 4)) {
			wlr_log(WLR_ERROR, "the graphics card has another picture, at line %zu", y);
			abort();
		}
	}
	wlr_buffer_end_data_ptr_access(there);
}

static void damage(struct wlr_output_state *state, int width, int height) {
	pixman_region32_t region;
	pixman_region32_init_rect(&region, 0, 0, (unsigned)width, (unsigned)height);
	wlr_output_state_set_damage(state, &region);
	pixman_region32_fini(&region);
}

/* Nothing is new in this picture. (To say just that would be taken for "all of it" by the
 * kernel. So one point is.) */
void qoo_damage_nothing(struct wlr_output_state *state) {
	damage(state, 1, 1);
}

/* The one picture the card has is brought up to date, and shown in place of the one that was
 * drawn. False: there is none. */
static bool give_only(struct qoo_given *given, struct picture *picture,
		struct wlr_output_state *state, bool whole) {
	struct wlr_buffer *base = &picture->base;
	struct wlr_dmabuf_attributes is;
	if (given->only && (given->only->width != base->width ||
			given->only->height != base->height ||
			!wlr_buffer_get_dmabuf(given->only, &is) || is.format != picture->shm.format)) {
		wlr_buffer_drop(given->only);
		given->only = NULL;
	}
	if (!given->only) {
		given->only = wlr_allocator_create_buffer(picture->memory->card, base->width,
			base->height, wlr_drm_format_set_get(&picture->as, picture->shm.format));
		whole = true;
	}
	if (!given->only || !picture_copy(picture, given->only, whole ? NULL : &state->damage)) {
		wlr_buffer_drop(given->only);
		given->only = NULL;
		return false;
	}
	check(picture, given->only);
	wlr_output_state_set_buffer(state, given->only);
	if (whole) {
		damage(state, base->width, base->height);
	} else if (pixman_region32_empty(&state->damage)) {
		qoo_damage_nothing(state);
	}
	return true;
}

/* A picture has been drawn since qoo_given_wait(), and is to be shown (`state` says which,
 * and what is new in it; NULL: that came to nothing). Give the card what it lacks of it.
 * How many bytes that was. */
uint64_t qoo_given_add(struct qoo_given *given, struct wlr_output_state *state) {
	uint64_t before = copied;
	holding = false;
	if (!state) {
		given->whole = true;
		return 0;
	}
	struct picture *picture = state->buffer && state->buffer->impl == &picture_impl ?
		wl_container_of(state->buffer, picture, base) : NULL;
	bool whole = given->whole || !(state->committed & WLR_OUTPUT_STATE_DAMAGE);
	given->whole = false;
	if (!picture || !picture->memory->card) {
		given->whole = true; // (nothing of this goes to the card)
	} else if (!given->one || !give_only(given, picture, state, whole)) {
		if (whole || given->one) {
			wlr_damage_ring_add_whole(&given->ring);
		} else {
			wlr_damage_ring_add(&given->ring, &state->damage);
		}
		pixman_region32_t fresh;
		pixman_region32_init(&fresh);
		wlr_damage_ring_rotate_buffer(&given->ring, &picture->base, &fresh);
		if (picture->shown && picture->behind && !picture_copy(picture, picture->shown, &fresh)) {
			wlr_log(WLR_ERROR, "a picture could not be given to the graphics card");
		}
		picture->behind = false;
		pixman_region32_fini(&fresh);
		check(picture, picture->shown);
	}
	given->last = state->buffer;
	return copied - before;
}

/* This is on the screen now. */
void qoo_given_shown(struct qoo_given *given, const struct wlr_buffer *buffer) {
	if (buffer != given->last) {
		given->whole = true; // (somebody else's doing: a new mode begins with a black one)
	}
}
