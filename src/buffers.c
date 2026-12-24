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
 */
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>
#include <drm_fourcc.h>
#include <wlr/interfaces/wlr_buffer.h>

#include "qoo.h"

struct picture {
	struct wlr_buffer base;
	struct wlr_shm_attributes shm;
	void *data;
	size_t size;
};

static void picture_destroy(struct wlr_buffer *base) {
	struct picture *picture = wl_container_of(base, picture, base);
	wlr_buffer_finish(base);
	munmap(picture->data, picture->size);
	close(picture->shm.fd);
	free(picture);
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
	return true;
}

static void picture_end(struct wlr_buffer *base) {
}

static const struct wlr_buffer_impl picture_impl = {
	.destroy = picture_destroy,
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
	picture->size = (size_t)width * 4 * (size_t)height;
	int fd = memfd_create("qoo-picture", MFD_CLOEXEC), trouble = fd < 0 ? errno : 0;
	do {
		trouble = fd < 0 ? trouble : posix_fallocate(fd, 0, (off_t)picture->size);
	} while (trouble == EINTR);
	picture->data = trouble ? MAP_FAILED : mmap(NULL, picture->size,
		PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (picture->data == MAP_FAILED) {
		wlr_log(WLR_ERROR, "no memory for a picture of %dx%d", width, height);
		if (fd >= 0) {
			close(fd);
		}
		free(picture);
		return NULL;
	}
	picture->shm = (struct wlr_shm_attributes){.fd = fd, .format = format->format,
		.width = width, .height = height, .stride = width * 4};
	wlr_buffer_init(&picture->base, &picture_impl, width, height);
	return &picture->base;
}

static void destroy(struct wlr_allocator *allocator) {
	free(allocator);
}

static const struct wlr_allocator_interface allocator_impl = {
	.create_buffer = create,
	.destroy = destroy,
};

/* What wlroots would take here; or, where that is the one above, this one. */
struct wlr_allocator *qoo_allocator_create(struct wlr_backend *backend,
		struct wlr_renderer *renderer) {
	const uint32_t shared = WLR_BUFFER_CAP_DATA_PTR | WLR_BUFFER_CAP_SHM;
	struct wlr_allocator *allocator = wlr_allocator_autocreate(backend, renderer);
	if (allocator && allocator->buffer_caps == shared) {
		wlr_allocator_destroy(allocator);
		allocator = calloc(1, sizeof(*allocator));
		if (allocator) {
			wlr_allocator_init(allocator, &allocator_impl, shared);
		}
	}
	return allocator;
}
