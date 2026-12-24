/* What the pointer looks like over a Mac app's windows: a shape that has a name,
 * or a picture of the app's own. */
#include <math.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

#include "cursor-shape-v1-client.h"
#include "viewer.h"
#include "viewporter-client.h"

#define SHAPE_LAST 34 // of cursor-shape-v1's

struct drawing {
	struct wl_surface *surface;
	struct wp_viewport *view;
	struct wl_buffer *buffer;
	int hot_x, hot_y; // in points, from its corner
};

static uint8_t at_most(uint8_t colour, uint8_t alpha) {
	return colour < alpha ? colour : alpha;
}

static struct wl_buffer *copy(struct wl_shm *shm, const struct wire_pointer *pointer) {
	int width = pointer->width, height = pointer->height;
	size_t size = (size_t)width * (size_t)height * 4;
	int fd = memfd_create("qoo-mac-pointer", MFD_CLOEXEC);
	uint8_t *to = fd >= 0 && ftruncate(fd, (off_t)size) == 0 ?
		mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0) : MAP_FAILED;
	struct wl_buffer *buffer = NULL;
	if (to != MAP_FAILED) {
		const uint8_t *from = pointer->rgba;
		for (size_t i = 0; i < size; i += 4) {
			uint8_t alpha = from[i + 3];
			to[i] = at_most(from[i + 2], alpha);
			to[i + 1] = at_most(from[i + 1], alpha);
			to[i + 2] = at_most(from[i], alpha);
			to[i + 3] = alpha;
		}
		munmap(to, size);
		struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)size);
		buffer = wl_shm_pool_create_buffer(pool, 0, width, height, width * 4,
			WL_SHM_FORMAT_ARGB8888);
		wl_shm_pool_destroy(pool);
	}
	if (fd >= 0) {
		close(fd);
	}
	return buffer;
}

static int points(int pixels, double scale) {
	int whole = (int)lround(pixels / scale);
	return whole > 1 ? whole : 1;
}

/* (Rounded by itself it could be next to the picture.) */
static int spot(int pixels, double scale, int size) {
	int whole = (int)lround(pixels / scale);
	return whole < size ? whole : size - 1;
}

static bool draw(struct instance *instance, const struct wire_pointer *pointer) {
	struct wl_buffer *buffer = instance->display ? copy(instance->shm, pointer) : NULL;
	struct drawing *drawing = instance->drawing;
	if (buffer && !drawing && (drawing = calloc(1, sizeof(*drawing)))) {
		instance->drawing = drawing;
		drawing->surface = wl_compositor_create_surface(instance->compositor);
		drawing->view = wp_viewporter_get_viewport(instance->viewporter, drawing->surface);
	}
	if (!buffer || !drawing) {
		if (buffer) {
			wl_buffer_destroy(buffer);
		}
		return false;
	}
	int width = points(pointer->width, pointer->scale);
	int height = points(pointer->height, pointer->scale);
	drawing->hot_x = spot(pointer->hot_x, pointer->scale, width);
	drawing->hot_y = spot(pointer->hot_y, pointer->scale, height);
	wp_viewport_set_destination(drawing->view, width, height);
	wl_surface_attach(drawing->surface, buffer, 0, 0);
	wl_surface_damage_buffer(drawing->surface, 0, 0, pointer->width, pointer->height);
	wl_surface_commit(drawing->surface);
	if (drawing->buffer) {
		wl_buffer_destroy(drawing->buffer);
	}
	drawing->buffer = buffer;
	return true;
}

void shape_told(struct instance *instance, const struct wire_pointer *pointer) {
	bool named = pointer->shape <= SHAPE_LAST;
	bool drawn = pointer->shape == WIRE_POINTER_DRAWN && draw(instance, pointer);
	instance->shape = named || drawn ? pointer->shape :
		WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT;
	input_shape(instance->input);
}

struct wl_surface *shape_drawing(struct instance *instance, int *hot_x, int *hot_y) {
	const struct drawing *drawing = instance->drawing;
	if (!drawing || instance->shape != WIRE_POINTER_DRAWN) {
		return NULL;
	}
	*hot_x = drawing->hot_x;
	*hot_y = drawing->hot_y;
	return drawing->surface;
}

void shape_forget(struct instance *instance) {
	struct drawing *drawing = instance->drawing;
	if (drawing) {
		wp_viewport_destroy(drawing->view);
		wl_surface_destroy(drawing->surface);
		wl_buffer_destroy(drawing->buffer);
		free(drawing);
		instance->drawing = NULL;
	}
	if (instance->shape == WIRE_POINTER_DRAWN) {
		instance->shape = WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT;
	}
}
