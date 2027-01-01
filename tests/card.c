/*
 * Stands in for a graphics card whose memory a monitor shows (LD_PRELOAD, see
 * test_pictures_for_a_monitor): HEADLESS-1 is taken for that monitor. What happens to
 * its pictures is written to $TOLD, a line each:
 *
 *   made WxH, gone     a picture in the card's memory, and the end of one
 *   read               somebody means to read it there, which is very slow on a real one
 *   same, differs      the monitor shows one: is it what qoo has drawn?
 *   none               there is none to show (while $FULL exists, the card has no room)
 *
 * While $SLOW exists it takes 30 ms to give it something.
 *
 * With an empty $TOLD it says nothing and looks at no picture, which takes longer than to draw
 * one: that is for measuring (tests/speed.py).
 *
 * With $DRIVER (virtio_gpu) it is the screen of a virtual machine, with $BLOBS one whose
 * host looks into the machine's memory. Then there is also, for each picture shown,
 *
 *   again WxH, other WxH   the one that was there already, or another; and what is new in it
 *
 *   over X,Y               the pointer that lies over it goes there, and there is no picture
 *                          (not with $STUCK: then that is refused)
 *
 * for a pointer can lie over the picture (one of 64x64 at most), and there are two mice of the
 * machine's own. $HAND is a pipe that takes "move N X Y" for them (N: 0 or 1; the place: from
 * 0 to 1), "button N DOWN" (the left one; 0: it is let go), "pinch N SCALE DX DY" (SCALE 0
 * begins one), and "save FILE" for what the monitor shows, without a pointer that lies over it.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <drm_fourcc.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <virtgpu_drm.h>
#include <wlr/backend.h>
#include <wlr/backend/drm.h>
#include <wlr/interfaces/wlr_buffer.h>
#include <wlr/interfaces/wlr_output.h>
#include <wlr/interfaces/wlr_pointer.h>
#include <wlr/render/allocator.h>
#include <wlr/render/drm_format_set.h>
#include <wlr/types/wlr_output.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

struct card_picture {
	struct wlr_buffer base;
	struct wlr_dmabuf_attributes dmabuf;
	char *data;
};

struct monitor {
	struct wlr_output *output;
	struct wl_listener commit, destroy;
	struct wlr_buffer *shown;
	struct wl_event_source *hand;
	struct wlr_pointer mice[2];
	bool plugged[2];
	const struct wlr_output_impl *real;
	struct wlr_output_impl impl; // the same, and how large a pointer can be
};

static bool quiet(void) {
	return !*getenv("TOLD");
}

static void tell(const char *what, int width, int height) {
	if (quiet()) {
		return;
	}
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
	} else if (!access(getenv("SLOW"), F_OK)) {
		usleep(30000);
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
	struct monitor *monitor = wl_container_of(listener, monitor, commit);
	if (quiet()) {
		wlr_buffer_lock(buffer);
		wlr_buffer_unlock(monitor->shown);
		monitor->shown = buffer;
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
	if (getenv("DRIVER")) {
		const pixman_box32_t *new = pixman_region32_extents(&event->state->damage);
		bool all = !(event->state->committed & WLR_OUTPUT_STATE_DAMAGE);
		char said[64];
		snprintf(said, sizeof(said), "%s %dx%d", buffer == monitor->shown ? "again" : "other",
			all ? card.width : new->x2 - new->x1, all ? card.height : new->y2 - new->y1);
		tell(said, 0, 0);
	}
	wlr_buffer_lock(buffer);
	wlr_buffer_unlock(monitor->shown);
	monitor->shown = buffer;
}

/* ---- the screen of a virtual machine ---- */

bool wlr_output_is_drm(struct wlr_output *output) {
	return getenv("DRIVER") && !strcmp(output->name, "HEADLESS-1");
}

/* (It is by its `impl` that this is known. There is no other kind here.) */
bool wlr_output_is_headless(struct wlr_output *output) {
	return true;
}

drmVersionPtr drmGetVersion(int fd) {
	if (!getenv("DRIVER")) {
		return NULL;
	}
	drmVersion *version = calloc(1, sizeof(*version));
	version->name = strdup(getenv("DRIVER"));
	return version;
}

int drmIoctl(int fd, unsigned long request, void *data) {
	if (request != DRM_IOCTL_VIRTGPU_GETPARAM) {
		errno = EINVAL;
		return -1;
	}
	struct drm_virtgpu_getparam *ask = data;
	*(int *)(uintptr_t)ask->value =
		ask->param == VIRTGPU_PARAM_RESOURCE_BLOB && getenv("BLOBS");
	return 0;
}

uint32_t wlr_drm_connector_get_id(struct wlr_output *output) {
	return 1;
}

struct wlr_backend *wlr_drm_backend_get_parent(struct wlr_backend *backend) {
	return NULL; // (it is the only card)
}

drmModeConnectorPtr drmModeGetConnectorCurrent(int fd, uint32_t id) {
	drmModeConnector *connector = calloc(1, sizeof(*connector));
	connector->encoder_id = 2;
	return connector;
}

drmModeEncoderPtr drmModeGetEncoder(int fd, uint32_t id) {
	drmModeEncoder *encoder = calloc(1, sizeof(*encoder));
	encoder->crtc_id = 3;
	return encoder;
}

int drmModeMoveCursor(int fd, uint32_t crtc, int x, int y) {
	char said[64];
	if (getenv("STUCK") || crtc != 3) {
		return -EBUSY;
	}
	snprintf(said, sizeof(said), "over %d,%d", x, y);
	tell(said, 0, 0);
	return 0;
}

static const struct wlr_output_cursor_size *pointer_sizes(struct wlr_output *output, size_t *n) {
	static const struct wlr_output_cursor_size size = {64, 64};
	*n = 1;
	return &size;
}

/* (Its own functions want to see their own `impl`.) */
static bool output_test(struct wlr_output *output, const struct wlr_output_state *state) {
	struct monitor *monitor = wl_container_of(output->impl, monitor, impl);
	output->impl = monitor->real;
	bool ok = output->impl->test(output, state);
	output->impl = &monitor->impl;
	return ok;
}

static bool output_commit(struct wlr_output *output, const struct wlr_output_state *state) {
	struct monitor *monitor = wl_container_of(output->impl, monitor, impl);
	output->impl = monitor->real;
	bool ok = output->impl->commit(output, state);
	output->impl = &monitor->impl;
	return ok;
}

static void output_destroy(struct wlr_output *output) {
	struct monitor *monitor = wl_container_of(output->impl, monitor, impl);
	output->impl = monitor->real;
	output->impl->destroy(output);
}

static void save(struct wlr_buffer *buffer, const char *path) {
	void *data;
	uint32_t format;
	size_t stride;
	char part[512];
	snprintf(part, sizeof(part), "%s.part", path);
	FILE *file = fopen(part, "w");
	wlr_buffer_begin_data_ptr_access(buffer, 0, &data, &format, &stride);
	for (int y = 0; y < buffer->height; y++) {
		fwrite((char *)data + (size_t)y * stride, 4, (size_t)buffer->width, file);
	}
	wlr_buffer_end_data_ptr_access(buffer);
	fclose(file);
	rename(part, path);
}

static struct wlr_pointer *mouse_of(struct monitor *monitor, int n) {
	static const struct wlr_pointer_impl impl = {.name = "mouse"};
	if (!monitor->plugged[n]) {
		wlr_pointer_init(&monitor->mice[n], &impl, "mouse");
		wl_signal_emit_mutable(&monitor->output->backend->events.new_input,
			&monitor->mice[n].base);
		monitor->plugged[n] = true;
	}
	return &monitor->mice[n];
}

static int hand(int fd, uint32_t mask, void *data) {
	struct monitor *monitor = data;
	char said[4096];
	ssize_t length = read(fd, said, sizeof(said) - 1);
	said[length > 0 ? length : 0] = 0;
	for (char *next, *line = strtok_r(said, "\n", &next); line; line = strtok_r(NULL, "\n", &next)) {
		struct wlr_pointer_motion_absolute_event event = {0};
		struct wlr_pointer_pinch_update_event pinch = {.fingers = 2};
		int n, down;
		if (!strncmp(line, "save ", 5)) {
			save(monitor->shown, line + 5);
		} else if (sscanf(line, "move %d %lf %lf", &n, &event.x, &event.y) == 3) {
			struct wlr_pointer *mouse = event.pointer = mouse_of(monitor, n);
			wl_signal_emit_mutable(&mouse->events.motion_absolute, &event);
			wl_signal_emit_mutable(&mouse->events.frame, mouse);
		} else if (sscanf(line, "button %d %d", &n, &down) == 2) {
			struct wlr_pointer *mouse = mouse_of(monitor, n);
			struct wlr_pointer_button_event press = {mouse, 0, 0x110, // (BTN_LEFT)
				down ? WL_POINTER_BUTTON_STATE_PRESSED : WL_POINTER_BUTTON_STATE_RELEASED};
			wl_signal_emit_mutable(&mouse->events.button, &press);
			wl_signal_emit_mutable(&mouse->events.frame, mouse);
		} else if (sscanf(line, "pinch %d %lf %lf %lf", &n, &pinch.scale, &pinch.dx,
				&pinch.dy) == 4) {
			pinch.pointer = mouse_of(monitor, n);
			if (pinch.scale > 0) {
				wl_signal_emit_mutable(&pinch.pointer->events.pinch_update, &pinch);
			} else {
				struct wlr_pointer_pinch_begin_event begin = {pinch.pointer, 0, 2};
				wl_signal_emit_mutable(&pinch.pointer->events.pinch_begin, &begin);
			}
		}
	}
	return 0;
}

static void monitor_destroy(struct wl_listener *listener, void *data) {
	struct monitor *monitor = wl_container_of(listener, monitor, destroy);
	wl_list_remove(&monitor->commit.link);
	wl_list_remove(&monitor->destroy.link);
	wlr_buffer_unlock(monitor->shown);
	if (monitor->hand) {
		wl_event_source_remove(monitor->hand);
	} // (the rest is wanted to the very end)
}

bool wlr_output_init_render(struct wlr_output *output, struct wlr_allocator *allocator,
		struct wlr_renderer *renderer) {
	static bool (*real)(struct wlr_output *, struct wlr_allocator *, struct wlr_renderer *);
	if (!real) {
		real = dlsym(RTLD_NEXT, "wlr_output_init_render");
	}
	if (!strcmp(output->name, "HEADLESS-1")) {
		struct monitor *monitor = calloc(1, sizeof(*monitor));
		monitor->output = output;
		if (getenv("DRIVER")) {
			monitor->real = output->impl;
			monitor->impl = *output->impl;
			monitor->impl.get_cursor_sizes = pointer_sizes;
			monitor->impl.test = monitor->impl.test ? output_test : NULL;
			monitor->impl.commit = output_commit;
			monitor->impl.destroy = output_destroy;
			output->impl = &monitor->impl;
		}
		if (getenv("HAND")) {
			monitor->hand = wl_event_loop_add_fd(output->event_loop,
				open(getenv("HAND"), O_RDWR | O_NONBLOCK | O_CLOEXEC), WL_EVENT_READABLE, hand,
				monitor);
		}
		monitor->commit.notify = monitor_commit;
		wl_signal_add(&output->events.commit, &monitor->commit);
		monitor->destroy.notify = monitor_destroy;
		wl_signal_add(&output->events.destroy, &monitor->destroy);
	}
	return real(output, allocator, renderer);
}
