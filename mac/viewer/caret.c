/* The line where the next letter goes. An app that is not in front on the Mac does
 * not draw it, and here one can type in it all the same: so the Mac says where it
 * is, and it is drawn here. It does not blink. */
#include <math.h>
#include <stdlib.h>

#include "single-pixel-buffer-v1-client.h"
#include "viewer.h"
#include "viewporter-client.h"

#define CARET_WIDTH 2 // points

struct caret {
	struct wire_caret at;
	struct wl_surface *surface; // on the window's, over the picture
	struct wl_subsurface *sub;
	struct wp_viewport *view;
	struct wl_buffer *blue; // (seen on white and on black)
	bool shown;
	int x, y, height;
};

static bool caret_open(struct window *window, struct caret *caret) {
	struct instance *instance = window->instance;
	if (caret->surface) {
		return true;
	}
	if (!instance->display) {
		return false;
	}
	caret->surface = wl_compositor_create_surface(instance->compositor);
	caret->sub = wl_subcompositor_get_subsurface(instance->subcompositor,
		caret->surface, window->surface);
	caret->view = wp_viewporter_get_viewport(instance->viewporter, caret->surface);
	caret->blue = wp_single_pixel_buffer_manager_v1_create_u32_rgba_buffer(
		instance->pixels, 0x0a0a0a0au, 0x7a7a7a7au, UINT32_MAX - 1,
		UINT32_MAX - 1); // (see set_solid in window.c)
	struct wl_region *none = wl_compositor_create_region(instance->compositor);
	wl_surface_set_input_region(caret->surface, none);
	wl_region_destroy(none);
	return true;
}

bool caret_place(struct window *window) {
	struct caret *caret = window->caret;
	if (!caret) {
		return false;
	}
	const struct wire_caret *at = &caret->at;
	/* (It is told before the picture it belongs to is here, or after the window
	 * has got another size.) */
	bool seen = at->height > 0 && window->id && at->geometry == window->picture_geometry &&
		input_types_in(window->instance->input, window) && at->x >= -1 && at->y >= -1 &&
		(double)at->x <= window->picture_width + 1 &&
		(double)at->y + (double)at->height <= window->picture_height + 1;
	if (!seen || !caret_open(window, caret)) {
		if (!caret->shown) {
			return false;
		}
		caret->shown = false;
		wl_surface_attach(caret->surface, NULL, 0, 0);
		wl_surface_commit(caret->surface);
		return true;
	}
	int most = (int)(window->offset_x + window->picture_width) - CARET_WIDTH;
	int x = (int)lround(window->offset_x + (double)at->x) - CARET_WIDTH / 2;
	x = x < most ? x : most;
	x = x > 0 ? x : 0;
	int y = (int)lround(window->offset_y + fmax((double)at->y, 0));
	int height = at->height < 1 ? 1 : (int)lroundf(at->height);
	if (caret->shown && x == caret->x && y == caret->y && height == caret->height) {
		return false;
	}
	caret->x = x;
	caret->y = y;
	caret->height = height;
	wl_subsurface_set_position(caret->sub, x, y);
	wp_viewport_set_destination(caret->view, CARET_WIDTH, height);
	if (!caret->shown) {
		caret->shown = true;
		wl_surface_attach(caret->surface, caret->blue, 0, 0);
		wl_surface_damage_buffer(caret->surface, 0, 0, 1, 1);
	}
	wl_surface_commit(caret->surface);
	return true;
}

void caret_update(struct window *window) {
	if (window->mapped && caret_place(window)) {
		wl_surface_commit(window->surface);
	}
}

void caret_told(struct window *window, const struct wire_caret *at) {
	if (!window->caret && at->height > 0) {
		window->caret = calloc(1, sizeof(*window->caret));
	}
	if (window->caret) {
		window->caret->at = *at;
		caret_update(window);
	}
}

void caret_destroy(struct window *window) {
	struct caret *caret = window->caret;
	if (caret && caret->surface) {
		wp_viewport_destroy(caret->view);
		wl_subsurface_destroy(caret->sub);
		wl_surface_destroy(caret->surface);
		wl_buffer_destroy(caret->blue);
	}
	free(caret);
	window->caret = NULL;
}
