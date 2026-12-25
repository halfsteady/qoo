/*
 * Stands in for a graphics card whose memory a monitor shows (LD_PRELOAD, see
 * test_pictures_for_a_monitor): HEADLESS-1 is taken for that monitor. What happens to
 * its pictures is written to $TOLD, a line each:
 *
 *   made WxH, gone     a picture in the card's memory, and the end of one
 *   read               somebody means to read it there, which is very slow on a real one
 *   same, differs      the monitor shows one: is it what qoo has drawn?
 *   none               there is none to show (while $FULL exists, the card has no room)
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <drm_fourcc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wlr/interfaces/wlr_buffer.h>
#include <wlr/render/allocator.h>
#include <wlr/render/drm_format_set.h>
#include <wlr/types/wlr_output.h>

struct card_picture {
	struct wlr_buffer base;
	struct wlr_dmabuf_attributes dmabuf;
	char *data;
};

struct monitor {
	struct wl_listener commit, destroy;
};

static void tell(const char *what, int width, int height) {
	FILE *told = fopen(getenv("TOLD"), "a");
	fprintf(told, width ? "%s %dx%d\n" : "%s\n", what, width, height);
	fclose(told);
}

/* (Not for what qoo starts.) */
__attribute__((constructor)) static void begin(void) {
	unsetenv("LD_PRELOAD");
}

static size_t size_of(const struct card_picture *picture) {
	return (size_t)picture->dmabuf.stride[0] * (size_t)picture->dmabuf.height;
}

static void picture_destroy(struct wlr_buffer *base) {
	struct card_picture *picture = wl_container_of(base, picture, base);
	wlr_buffer_finish(base);
	munmap(picture->data, size_of(picture));
	close(picture->dmabuf.fd[0]);
	free(picture);
	tell("gone", 0, 0);
}

static bool picture_dmabuf(struct wlr_buffer *base, struct wlr_dmabuf_attributes *dmabuf) {
	struct card_picture *picture = wl_container_of(base, picture, base);
	*dmabuf = picture->dmabuf;
	return true;
}

static bool picture_begin(struct wlr_buffer *base, uint32_t flags, void **data,
		uint32_t *format, size_t *stride) {
	struct card_picture *picture = wl_container_of(base, picture, base);
	if (flags & WLR_BUFFER_DATA_PTR_ACCESS_READ) {
		tell("read", 0, 0);
	}
	*data = picture->data;
	*format = picture->dmabuf.format;
	*stride = picture->dmabuf.stride[0];
	return true;
}

static void picture_end(struct wlr_buffer *base) {
}

static const struct wlr_buffer_impl picture_impl = {
	.destroy = picture_destroy,
	.get_dmabuf = picture_dmabuf,
	.begin_data_ptr_access = picture_begin,
	.end_data_ptr_access = picture_end,
};

static struct wlr_buffer *create(struct wlr_allocator *allocator, int width, int height,
		const struct wlr_drm_format *format) {
	if (!access(getenv("FULL"), F_OK)) {
		return NULL;
	}
	struct card_picture *picture = calloc(1, sizeof(*picture));
	int fd = memfd_create("card", MFD_CLOEXEC);
	picture->dmabuf = (struct wlr_dmabuf_attributes){
		.width = width, .height = height, .format = format->format,
		.modifier = DRM_FORMAT_MOD_LINEAR, .n_planes = 1, .fd = {fd},
		.stride = {(uint32_t)width * 4 + 64}, // (a card has lines of its own length)
	};
	if (ftruncate(fd, (off_t)size_of(picture))) {
		abort();
	}
	picture->data = mmap(NULL, size_of(picture), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	wlr_buffer_init(&picture->base, &picture_impl, width, height);
	tell("made", width, height);
	return &picture->base;
}

static void destroy(struct wlr_allocator *allocator) {
	free(allocator);
}

static const struct wlr_allocator_interface allocator_impl = {
	.create_buffer = create,
	.destroy = destroy,
};

struct wlr_allocator *wlr_allocator_autocreate(struct wlr_backend *backend,
		struct wlr_renderer *renderer) {
	struct wlr_allocator *allocator = calloc(1, sizeof(*allocator));
	wlr_allocator_init(allocator, &allocator_impl,
		WLR_BUFFER_CAP_DATA_PTR | WLR_BUFFER_CAP_DMABUF);
	return allocator;
}

static void monitor_commit(struct wl_listener *listener, void *data) {
	const struct wlr_output_event_commit *event = data;
	struct wlr_buffer *buffer = event->state->buffer;
	struct wlr_dmabuf_attributes card;
	if (!(event->state->committed & WLR_OUTPUT_STATE_BUFFER) || !buffer) {
		return;
	}
	if (!wlr_buffer_get_dmabuf(buffer, &card)) {
		tell("none", 0, 0);
		return;
	}
	size_t length = (size_t)card.stride[0] * (size_t)card.height, stride;
	char *there = mmap(NULL, length, PROT_READ, MAP_SHARED, card.fd[0], 0);
	void *drawn;
	uint32_t format;
	if (there == MAP_FAILED || !wlr_buffer_begin_data_ptr_access(buffer,
			WLR_BUFFER_DATA_PTR_ACCESS_READ, &drawn, &format, &stride)) {
		abort();
	}
	bool same = format == card.format;
	for (int y = 0; y < card.height; y++) {
		same = same && !memcmp((char *)drawn + (size_t)y * stride,
			there + (size_t)y * card.stride[0], (size_t)card.width * 4);
	}
	wlr_buffer_end_data_ptr_access(buffer);
	munmap(there, length);
	tell(same ? "same" : "differs", 0, 0);
}

static void monitor_destroy(struct wl_listener *listener, void *data) {
	struct monitor *monitor = wl_container_of(listener, monitor, destroy);
	wl_list_remove(&monitor->commit.link);
	wl_list_remove(&monitor->destroy.link);
	free(monitor);
}

bool wlr_output_init_render(struct wlr_output *output, struct wlr_allocator *allocator,
		struct wlr_renderer *renderer) {
	static bool (*real)(struct wlr_output *, struct wlr_allocator *, struct wlr_renderer *);
	if (!real) {
		real = dlsym(RTLD_NEXT, "wlr_output_init_render");
	}
	if (!strcmp(output->name, "HEADLESS-1")) {
		struct monitor *monitor = calloc(1, sizeof(*monitor));
		monitor->commit.notify = monitor_commit;
		wl_signal_add(&output->events.commit, &monitor->commit);
		monitor->destroy.notify = monitor_destroy;
		wl_signal_add(&output->events.destroy, &monitor->destroy);
	}
	return real(output, allocator, renderer);
}
