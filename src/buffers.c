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
 * ordinary memory there too, and the card gets each picture once it is done.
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
};

static void picture_destroy(struct wlr_buffer *base) {
	struct picture *picture = wl_container_of(base, picture, base);
	wlr_buffer_finish(base);
	wlr_buffer_drop(picture->shown);
	wlr_drm_format_set_finish(&picture->as);
	munmap(picture->data, picture->size);
	close(picture->shm.fd);
	free(picture);
}

/* Give the card what has been drawn. (All of it: 0.3 ms for 1920x1080. Which parts are
 * new is not said here.) */
static bool picture_show(struct picture *picture) {
	void *data;
	uint32_t format;
	size_t stride, line = (size_t)picture->shm.stride;
	if (!wlr_buffer_begin_data_ptr_access(picture->shown,
			WLR_BUFFER_DATA_PTR_ACCESS_WRITE, &data, &format, &stride)) {
		return false;
	}
	for (size_t y = 0; y < (size_t)picture->base.height; y++) {
		memcpy((char *)data + y * stride, (char *)picture->data + y * line, line);
	}
	wlr_buffer_end_data_ptr_access(picture->shown);
	return true;
}

static bool picture_dmabuf(struct wlr_buffer *base, struct wlr_dmabuf_attributes *dmabuf) {
	struct picture *picture = wl_container_of(base, picture, base);
	if (!picture->shown && picture->memory->card) {
		picture->shown = wlr_allocator_create_buffer(picture->memory->card, base->width,
			base->height, wlr_drm_format_set_get(&picture->as, picture->shm.format));
		if (picture->shown && !picture_show(picture)) {
			wlr_buffer_drop(picture->shown);
			picture->shown = NULL;
		}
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
	if (picture->writing && picture->shown && !picture_show(picture)) {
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
