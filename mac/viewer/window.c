/*
 * One window of a Mac app.
 *
 * To qoo it is a plain rectangle of the size qoo asked for. The picture is a
 * surface of its own lying on that rectangle, always at its true size: while
 * the Mac catches up with a new size it stays in the corner, and in a window
 * the app cannot fill it sits in the middle. So nothing is ever stretched.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "fractional-scale-v1-client.h"
#include "single-pixel-buffer-v1-client.h"
#include "viewer.h"
#include "viewporter-client.h"
#include "xdg-shell-client.h"
#include "xdg-toplevel-tag-v1-client.h"

#define PATIENCE_MS 700 // for the first picture, before an empty window opens
#define RETRY_MS 250    // before asking again for a picture; longer each time
#define RETRY_MAX_MS 8000
#define TITLE_MAX 1024
#define UNSEEN_MS 1000  // for a picture to be seen, before we take it nobody looks

static void window_draw(struct window *window);

struct window *window_by_id(struct viewer *viewer, uint32_t id) {
	struct instance *instance;
	wl_list_for_each(instance, &viewer->instances, link) {
		struct window *window;
		wl_list_for_each(window, &instance->windows, link) {
			if (id && window->id == id) {
				return window;
			}
		}
	}
	return NULL;
}

/* The way to the Mac, for what is about this window. NULL: there is none, or
 * the Mac has not named the window since there is. */
static struct link *line(struct window *window) {
	return window->id ? window->instance->viewer->link : NULL;
}

struct window *window_by_surface(struct instance *instance,
		struct wl_surface *surface) {
	struct window *window;
	wl_list_for_each(window, &instance->windows, link) {
		if (window->surface == surface) {
			return window;
		}
	}
	return NULL;
}

struct window *window_root(struct window *window) {
	while (window->popup && window->parent) {
		window = window->parent;
	}
	return window;
}

static bool is_popup(uint8_t role) {
	return role == WIRE_ROLE_MENU || role == WIRE_ROLE_POPOVER ||
		role == WIRE_ROLE_TOOLTIP;
}

static void tell(struct window *window, enum wire_kind kind) {
	struct link *link = line(window);
	if (link) {
		link_begin(link, kind, window->id);
		link_send(link);
	}
}

static void tell_live(struct window *window, bool on) {
	struct link *link = line(window);
	window->resting = !on;
	if (link) {
		wire_put_u8(link_begin(link, WIRE_V_LIVE, window->id), on);
		link_send(link);
	}
	handoff_follow(window);
}

/* Once: until the key picture comes there is nothing more to say. If that is
 * of no use either, ask again, but not as fast as the Mac can answer. */
static void ask_redraw(struct window *window) {
	if (window->redrawing) {
		return;
	}
	window->redrawing = true;
	int before = window->failures++;
	if (before == 0) {
		tell(window, WIRE_V_REDRAW);
		return;
	}
	int wait = before > 5 ? RETRY_MAX_MS : RETRY_MS << (before - 1);
	wl_event_source_timer_update(window->retry, wait < RETRY_MAX_MS ? wait : RETRY_MAX_MS);
	if (before == 3) {
		fprintf(stderr, "qoo-mac: the pictures of \"%s\" cannot be shown; "
			"trying again from time to time\n", window->title ? window->title : "");
	}
}

static int retry_due(void *data) {
	struct window *window = data;
	if (window->redrawing) {
		tell(window, WIRE_V_REDRAW);
	}
	return 0;
}

/* ---- size ------------------------------------------------------------------ */

static int whole(double v) {
	return v < 1 ? 1 : (int)lround(v);
}

/* Pixels for each point. Nobody has said how many: then a picture has as many as the screen. */
static double sharpness(const struct window *window) {
	const struct viewer *viewer = window->instance->viewer;
	return viewer->scale > 0 ? viewer->scale : window->scale > 0 ? window->scale :
		viewer->first_scale;
}

static void ask_size(struct window *window, int width, int height) {
	struct link *link = line(window);
	double scale = sharpness(window);
	/* (A larger window than there can be on the Mac has its picture in the
	 * middle, like any that cannot be filled.) */
	width = width < WIRE_SIDE_MAX ? width : WIRE_SIDE_MAX;
	height = height < WIRE_SIDE_MAX ? height : WIRE_SIDE_MAX;
	if (!link || (window->asked_width == width && window->asked_height == height &&
			window->asked_scale == scale)) {
		return;
	}
	window->asked_width = width;
	window->asked_height = height;
	window->asked_scale = scale;
	struct wire_out *out = link_begin(link, WIRE_V_SIZE, window->id);
	wire_put_u32(out, ++window->serial);
	wire_put_f32(out, (float)width);
	wire_put_f32(out, (float)height);
	wire_put_f32(out, (float)scale);
	link_send(link);
}

/* It is on another screen now, or that has another scale: as large as it was, and as sharp as
 * that is. (The host takes what it was told to begin with for a window it heard nothing of.) */
static void ask_sharp(struct window *window) {
	double asked = window->asked_width ? window->asked_scale : window->instance->viewer->first_scale;
	if (asked == sharpness(window)) {
		return;
	} else if (window->told_width) {
		ask_size(window, window->told_width, window->told_height);
	} else {
		ask_size(window, whole(window->width), whole(window->height));
	}
}

static void preferred_scale(void *data, struct wp_fractional_scale_v1 *sharp, uint32_t scale) {
	struct window *window = data;
	window->scale = fmin(fmax(scale / 120.0, 0.5), 4); // (what the wire has)
	ask_sharp(window);
}

static const struct wp_fractional_scale_v1_listener sharp_listener = {
	.preferred_scale = preferred_scale,
};

/* How large the rectangle is to be, and where the picture lies on it. */
static void window_fit(struct window *window) {
	bool caught_up = window->picture_serial == window->serial;
	if (window->popup || !window->told_width ||
			(caught_up && window->picture_width && !window->held_to_size &&
				!window->resizing)) {
		/* As large as the Mac has it. */
		bool seen = window->picture_width > 0;
		window->box_width = whole(seen ? window->picture_width : window->width);
		window->box_height = whole(seen ? window->picture_height : window->height);
	} else {
		window->box_width = window->told_width;
		window->box_height = window->told_height;
	}
	window->offset_x = window->offset_y = 0;
	if (caught_up && !window->resizing && window->picture_width) {
		window->offset_x = floor((window->box_width - window->picture_width) / 2);
		window->offset_y = floor((window->box_height - window->picture_height) / 2);
	}
}

/* ---- pictures --------------------------------------------------------------- */

static void buffer_released(void *data, struct wl_buffer *wl_buffer) {
	struct image_buffer *buffer = data;
	struct video_image *image = buffer->image;
	buffer->image = NULL;
	if (image && image == buffer->window->current) {
		buffer->window->released = true;
	} else if (image) {
		video_give_back(buffer->window->video, image);
	}
}

static const struct wl_buffer_listener buffer_listener = { .release = buffer_released };

/* The compositor's name for the memory an image is in. */
static struct image_buffer *buffer_for(struct window *window,
		struct video_image *image) {
	struct image_buffer *buffer = NULL;
	for (int i = 0; i < VIDEO_IMAGES; i++) {
		struct image_buffer *b = &window->buffers[i];
		if (b->buffer && b->made == image->made && b->image == NULL) {
			buffer = b;
			break;
		}
		if (!b->image && !buffer) {
			buffer = b;
		}
	}
	if (buffer->buffer && buffer->made == image->made) {
		return buffer;
	}
	if (buffer->buffer) {
		wl_buffer_destroy(buffer->buffer);
	}
	struct wl_shm_pool *pool = wl_shm_create_pool(window->instance->shm, image->fd,
		(int32_t)image->room);
	buffer->window = window;
	buffer->made = image->made;
	buffer->buffer = wl_shm_pool_create_buffer(pool, 0, image->width, image->height,
		image->stride, WL_SHM_FORMAT_ARGB8888);
	wl_buffer_add_listener(buffer->buffer, &buffer_listener, buffer);
	wl_shm_pool_destroy(pool);
	return buffer;
}

/* The compositor asks for the next picture when it has shown this one. If it
 * does not, the window is on no screen: put away, or on another desktop. */
static int not_seen(void *data) {
	struct window *window = data;
	if (window->frame && !window->resting) {
		tell_live(window, false);
		if (window->next && window->next->number) {
			video_give_back(window->video, window->next);
			window->next = NULL;
		}
		video_rest(window->video);
	}
	return 0;
}

static void tell_shown(struct window *window, uint32_t number, uint32_t usec) {
	struct link *link = line(window);
	if (link && number) {
		struct wire_out *out = link_begin(link, WIRE_V_SHOWN, window->id);
		wire_put_u32(out, number);
		wire_put_u32(out, usec);
		link_send(link);
	}
}

static void frame_shown(void *data, struct wl_callback *callback, uint32_t time) {
	struct window *window = data;
	wl_callback_destroy(callback);
	window->frame = NULL;
	wl_event_source_timer_update(window->unseen, 0);
	if (window->resting) {
		tell_live(window, true); // (which starts the counting anew)
	} else {
		tell_shown(window, window->showing, window->showing_usec);
	}
	if (window->next) {
		window_draw(window);
	}
}

static const struct wl_callback_listener frame_listener = { .done = frame_shown };

/* What is behind this part of a surface need not be drawn: all but the corners.
 *
 * It is said for every surface, and none has a buffer that is opaque by nature:
 * wlroots (0.19) does not notice when such a one makes way for one that is not,
 * and what was hidden behind it stays black. */
static void set_solid(struct window *window, struct wl_surface *surface,
		int width, int height, int corner) {
	struct wl_region *region = wl_compositor_create_region(window->instance->compositor);
	if (width > 2 * corner && height > 2 * corner) {
		wl_region_add(region, corner, 0, width - 2 * corner, height);
		wl_region_add(region, 0, corner, width, height - 2 * corner);
	}
	wl_surface_set_opaque_region(surface, region);
	wl_region_destroy(region);
}

static void draw_picture(struct window *window) {
	struct video_image *image = window->next;
	if (!image || window->frame) {
		return; // (the one before it has not been seen yet)
	}
	window->next = NULL;
	if (window->released) {
		video_give_back(window->video, window->current);
	}
	window->current = image;
	window->released = false;
	struct image_buffer *buffer = buffer_for(window, image);
	buffer->image = image;
	window->picture_serial = image->serial;
	window->picture_geometry = image->geometry;
	window->picture_width = image->points_width;
	window->picture_height = image->points_height;
	window->picture_corner = image->corner;
	window->showing = image->number;
	window->showing_usec = image->decode_usec;
	wl_surface_attach(window->picture, buffer->buffer, 0, 0);
	wp_viewport_set_source(window->picture_view, 0, 0,
		wl_fixed_from_double(image->seen_width), wl_fixed_from_double(image->seen_height));
	wp_viewport_set_destination(window->picture_view,
		whole(window->picture_width), whole(window->picture_height));
	/* (A stretched pixel reaches as far as it is large.) */
	set_solid(window, window->picture, whole(window->picture_width),
		whole(window->picture_height), image->corner > 0 ?
			(int)ceil(image->corner + window->picture_width / image->seen_width) : 0);
	wl_surface_damage_buffer(window->picture, 0, 0, image->width, image->height);
	window->frame = wl_surface_frame(window->picture);
	wl_callback_add_listener(window->frame, &frame_listener, window);
	wl_event_source_timer_update(window->unseen, UNSEEN_MS);
}

/* Everything as it should be now, in one step. */
/* What lies under the picture: nothing where it has round corners, and a plain
 * dark ground where it does not fill the window. */
static void draw_ground(struct window *window) {
	bool fills = window->picture_width && !window->offset_x && !window->offset_y &&
		window->box_width == whole(window->picture_width) &&
		window->box_height == whole(window->picture_height);
	bool clear = window->popup || (fills && window->picture_corner > 0 && !window->fullscreen);
	wl_surface_attach(window->surface, clear ? window->clear : window->plain, 0, 0);
	wl_surface_damage_buffer(window->surface, 0, 0, 1, 1);
	set_solid(window, window->surface, clear ? 0 : window->box_width, window->box_height, 0);
}

static void window_draw(struct window *window) {
	if (!window->configured) {
		return; // qoo has to speak first
	}
	draw_picture(window);
	window_fit(window);
	wl_subsurface_set_position(window->sub, (int)window->offset_x,
		(int)window->offset_y);
	handoff_draws(window);
	wl_surface_commit(window->picture);
	caret_place(window);
	draw_ground(window);
	wp_viewport_set_destination(window->surface_view, window->box_width,
		window->box_height);
	xdg_surface_set_window_geometry(window->xdg, 0, 0, window->box_width,
		window->box_height);
	/* A small window may have its first picture before a large one
	 * announced first. Give the launch to the first one to map, so
	 * its connection is known before its other windows arrive. */
	if (!window->mapped) app_window_opens(window->instance->app, window);
	wl_surface_commit(window->surface);
	window->mapped = true;
	if (window->patience) {
		wl_event_source_remove(window->patience);
		window->patience = NULL;
	}
}

void window_check_video(struct window *window) {
	struct video_image *image = video_take(window->video);
	if (image) {
		window->failures = 0;
		if (window->next) {
			video_give_back(window->video, window->next);
		}
		window->next = image;
		if (!window->frame) {
			window_draw(window);
		}
	}
	/* (What was lost before the last key picture is of no more interest.) */
	uint32_t broken = video_broken(window->video);
	if (broken && broken >= window->key_number) {
		ask_redraw(window);
	}
}

/* Encoders take even sides only, so there may be a column or a row more than
 * the window has. How many of these pixels are the window's; `*points` becomes
 * how large those are. */
static double seen(int pixels, double *points, double window) {
	double more = (*points - window) * pixels / *points;
	if (more <= 0 || more >= 2 || pixels - more < 1) {
		return pixels; // (a picture of another size, which has its reasons)
	}
	*points = window;
	return pixels - more;
}

void window_picture(struct window *window, const struct wire_picture *picture) {
	if (window->resting) return; // LIVE 1 starts the count again.
	// The last part may arrive after the Mac has locked or gone to sleep.
	if (window->instance->viewer->trouble) {
		tell_shown(window, picture->number, 0);
		return;
	}
	window->came = picture->number;
	if (picture->key) {
		window->redrawing = false;
		window->key_number = picture->number;
		wl_event_source_timer_update(window->retry, 0);
	} else if (window->redrawing) {
		return; // it builds on one we do not have
	}
	struct video_packet packet = {
		.data = picture->data, .size = picture->size,
		.number = picture->number, .geometry = picture->geometry,
		.serial = picture->serial, .key = picture->key,
		.width = picture->width, .height = picture->height,
		.seen_width = picture->width, .seen_height = picture->height,
		.points_width = (double)picture->points_width,
		.points_height = (double)picture->points_height,
	};
	if (picture->geometry == window->geometry) {
		packet.seen_width = seen(packet.width, &packet.points_width, window->width);
		packet.seen_height = seen(packet.height, &packet.points_height, window->height);
	}
	if (picture->codec != WIRE_H264 || !video_push(window->video, &packet)) {
		ask_redraw(window);
	}
}

/* ---- what qoo says ----------------------------------------------------------- */

static void surface_configure(void *data, struct xdg_surface *xdg, uint32_t serial) {
	struct window *window = data;
	xdg_surface_ack_configure(xdg, serial);
	window->configured = true;
	if (window->toplevel && window->told_width) {
		ask_size(window, window->told_width, window->told_height);
	}
	if (window->mapped || window->next) {
		window_draw(window);
	}
}

static const struct xdg_surface_listener surface_listener = {
	.configure = surface_configure,
};

static void toplevel_configure(void *data, struct xdg_toplevel *toplevel,
		int32_t width, int32_t height, struct wl_array *states) {
	struct window *window = data;
	window->told_width = width > 0 && height > 0 ? width : 0;
	window->told_height = height;
	window->held_to_size = window->resizing = window->fullscreen = false;
	uint32_t *state;
	wl_array_for_each(state, states) {
		switch (*state) {
		case XDG_TOPLEVEL_STATE_RESIZING:
			window->resizing = true;
			break;
		case XDG_TOPLEVEL_STATE_FULLSCREEN:
			window->fullscreen = true; // fallthrough
		case XDG_TOPLEVEL_STATE_MAXIMIZED:
		case XDG_TOPLEVEL_STATE_TILED_LEFT:
		case XDG_TOPLEVEL_STATE_TILED_RIGHT:
		case XDG_TOPLEVEL_STATE_TILED_TOP:
		case XDG_TOPLEVEL_STATE_TILED_BOTTOM:
			window->held_to_size = true;
			break;
		default:
			break;
		}
	}
}

static void toplevel_close(void *data, struct xdg_toplevel *toplevel) {
	struct window *window = data;
	if (window->id) {
		tell(window, WIRE_V_CLOSE);
	} else {
		window_destroy(window); // (the Mac cannot be asked: it goes from here)
	}
}

static void toplevel_bounds(void *data, struct xdg_toplevel *toplevel,
		int32_t width, int32_t height) {
}

static void toplevel_capabilities(void *data, struct xdg_toplevel *toplevel,
		struct wl_array *capabilities) {
}

static const struct xdg_toplevel_listener toplevel_listener = {
	.configure = toplevel_configure,
	.close = toplevel_close,
	.configure_bounds = toplevel_bounds,
	.wm_capabilities = toplevel_capabilities,
};

static void popup_configure(void *data, struct xdg_popup *popup, int32_t x,
		int32_t y, int32_t width, int32_t height) {
}

static void popup_done(void *data, struct xdg_popup *popup) {
	tell(data, WIRE_V_DISMISS); // (the Mac says when it has gone)
}

static void popup_repositioned(void *data, struct xdg_popup *popup, uint32_t token) {
}

static const struct xdg_popup_listener popup_listener = {
	.configure = popup_configure,
	.popup_done = popup_done,
	.repositioned = popup_repositioned,
};

/* ---- what the Mac says --------------------------------------------------------- */

void window_ask(struct window *window, enum wire_ask what, uint32_t sequence) {
	struct input *input = window->instance->input;
	if (!window->toplevel) {
		return;
	}
	switch (what) {
	case WIRE_ASK_MOVE:
		if (input_drag_serial(input, sequence)) {
			xdg_toplevel_move(window->toplevel, window->instance->seat,
				input_drag_serial(input, sequence));
			input_drop_buttons(input);
		}
		break;
	case WIRE_ASK_MINIMIZE:
		xdg_toplevel_set_minimized(window->toplevel);
		break;
	case WIRE_ASK_FULLSCREEN:
		if (window->fullscreen) {
			xdg_toplevel_unset_fullscreen(window->toplevel);
		} else {
			xdg_toplevel_set_fullscreen(window->toplevel, NULL);
		}
		break;
	case WIRE_ASK_LEAVE_FULLSCREEN:
		xdg_toplevel_unset_fullscreen(window->toplevel);
		break;
	case WIRE_ASK_ZOOM:
		if (window->held_to_size) {
			xdg_toplevel_unset_maximized(window->toplevel);
		} else {
			xdg_toplevel_set_maximized(window->toplevel);
		}
		break;
	case WIRE_ASK_FRONT:
	case WIRE_ASK_ATTENTION:
		break; // (needs xdg-activation: later)
	}
}

/* A click that does nothing is a riddle, unless someone says why. */
void window_result(struct window *window, enum wire_result result) {
	struct app *app = window->instance->app;
	const char *name = app->name ? app->name : "this app";
	if ((result != WIRE_RESULT_NO_TURN && result != WIRE_RESULT_UNSUPPORTED) ||
			window->said & 1 << result) {
		return;
	}
	window->said |= (uint8_t)(1 << result);
	if (window->can & WIRE_ONLY_SHOWN) {
		/* (The switch at the Mac would not help here: so not a word of it.) */
		window->said |= 1 << WIRE_RESULT_NO_TURN | 1 << WIRE_RESULT_UNSUPPORTED;
		say_of(app->bundle, "%s can only be looked at from here for now. To use it, go to the "
			"Mac", name);
	} else if (window->instance->viewer->said.input == WIRE_INPUT_NEVER) {
		window->said |= 1 << WIRE_RESULT_NO_TURN | 1 << WIRE_RESULT_UNSUPPORTED;
		say_of(app->bundle, "you can only look at %s for now. To use it from here, switch on "
			"Let qoo type and click in Qoo Mac Host at the Mac", name);
	} else if (result == WIRE_RESULT_NO_TURN) {
		say_of(app->bundle, "%s did not take that. If it is in front on the Mac, click "
			"another app there; if it is on another Space, bring it back", name);
	} else {
		say_of(app->bundle, "%s did not take that. Some things can only be done at the Mac",
			name);
	}
}

static struct xdg_positioner *place(struct window *window) {
	struct xdg_positioner *at = xdg_wm_base_create_positioner(window->instance->wm);
	struct window *parent = window->parent;
	xdg_positioner_set_size(at, whole(window->width), whole(window->height));
	/* From where the parent's picture is, but from inside the parent: that
	 * is what the protocol allows an anchor to be. */
	double x = window->x + parent->offset_x, y = window->y + parent->offset_y;
	int ax = (int)fmin(fmax(x, 0), fmax(parent->box_width - 1, 0));
	int ay = (int)fmin(fmax(y, 0), fmax(parent->box_height - 1, 0));
	xdg_positioner_set_anchor_rect(at, ax, ay, 1, 1);
	xdg_positioner_set_anchor(at, XDG_POSITIONER_ANCHOR_TOP_LEFT);
	xdg_positioner_set_gravity(at, XDG_POSITIONER_GRAVITY_BOTTOM_RIGHT);
	xdg_positioner_set_offset(at, (int)lround(x) - ax, (int)lround(y) - ay);
	xdg_positioner_set_constraint_adjustment(at,
		XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_SLIDE_X |
		XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_SLIDE_Y);
	return at;
}

static int out_of_patience(void *data) {
	struct window *window = data;
	wl_event_source_remove(window->patience);
	window->patience = NULL;
	window_draw(window);
	return 0;
}

static bool set_text(char **to, struct wire_str from) {
	if (*to && strlen(*to) == from.length && !memcmp(*to, from.text, from.length)) {
		return false;
	}
	char *text = strndup(from.text, wire_str_fit(from, TITLE_MAX));
	if (!text) {
		return false;
	}
	free(*to);
	*to = text;
	return true;
}

static void window_open(struct window *window) {
	struct instance *instance = window->instance;
	window->surface = wl_compositor_create_surface(instance->compositor);
	window->picture = wl_compositor_create_surface(instance->compositor);
	window->sub = wl_subcompositor_get_subsurface(instance->subcompositor,
		window->picture, window->surface);
	window->surface_view = wp_viewporter_get_viewport(instance->viewporter, window->surface);
	window->picture_view = wp_viewporter_get_viewport(instance->viewporter, window->picture);
	if (instance->scales) { // (of the picture: nobody sees what lies under it)
		window->sharp = wp_fractional_scale_manager_v1_get_fractional_scale(instance->scales,
			window->picture);
		wp_fractional_scale_v1_add_listener(window->sharp, &sharp_listener, window);
	}
	/* The pointer is always in the rectangle, never in the picture. */
	struct wl_region *none = wl_compositor_create_region(instance->compositor);
	wl_surface_set_input_region(window->picture, none);
	wl_region_destroy(none);
	bool popup = is_popup(window->role) && window->parent;
	uint32_t dark = 0x1e1e1e1eu;
	window->plain = wp_single_pixel_buffer_manager_v1_create_u32_rgba_buffer(
		instance->pixels, dark, dark, dark, UINT32_MAX - 1); // (see set_solid)
	window->clear = wp_single_pixel_buffer_manager_v1_create_u32_rgba_buffer(
		instance->pixels, 0, 0, 0, 0);

	window->xdg = xdg_wm_base_get_xdg_surface(instance->wm, window->surface);
	xdg_surface_add_listener(window->xdg, &surface_listener, window);
	if (popup) {
		struct xdg_positioner *at = place(window);
		window->popup = xdg_surface_get_popup(window->xdg, window->parent->xdg, at);
		xdg_positioner_destroy(at);
		xdg_popup_add_listener(window->popup, &popup_listener, window);
		if (window->role == WIRE_ROLE_MENU && input_press_serial(instance->input)) {
			xdg_popup_grab(window->popup, instance->seat, input_press_serial(instance->input));
		}
	} else {
		window->toplevel = xdg_surface_get_toplevel(window->xdg);
		xdg_toplevel_add_listener(window->toplevel, &toplevel_listener, window);
		char id[256];
		snprintf(id, sizeof(id), "%s", instance->app->bundle);
		xdg_toplevel_set_app_id(window->toplevel, id);
		/* The picker always uses 1. Spare numbers, from the top down,
		 * only last for one connection. Neither tells us where to reopen. */
		char tag[129];
		if (instance->tags && !window->parent_id &&
				window->id > 1 && window->id < 0xffff0000u &&
				launcher_window_tag(tag, sizeof(tag), &instance->viewer->launcher,
					instance->app->bundle, window->id)) {
			xdg_toplevel_tag_manager_v1_set_toplevel_tag(instance->tags, window->toplevel, tag);
		}
		if (window->parent && window->parent->toplevel) {
			xdg_toplevel_set_parent(window->toplevel, window->parent->toplevel);
		}
	}
	instance->viewer->opened = true;
	window->patience = wl_event_loop_add_timer(instance->viewer->loop, out_of_patience, window);
	wl_event_source_timer_update(window->patience, PATIENCE_MS);
	window->retry = wl_event_loop_add_timer(instance->viewer->loop, retry_due, window);
	window->unseen = wl_event_loop_add_timer(instance->viewer->loop, not_seen, window);
	handoff_open(window);
}

/* ---- when the line breaks ------------------------------------------------------ */

void window_title(struct window *window) {
	const char *trouble = window->instance->viewer->trouble;
	if (!trouble && !window->id) {
		trouble = "the Mac cannot be reached";
	}
	if (window->toplevel) {
		char text[TITLE_MAX + 100];
		snprintf(text, sizeof(text), "%s%s%s%s", window->title ? window->title : "",
			trouble ? " (" : "", trouble ? trouble : "", trouble ? ")" : "");
		xdg_toplevel_set_title(window->toplevel, text);
	}
}

void window_fade(struct window *window) {
	caret_told(window, &(struct wire_caret){0}); // (nobody can type there now)
	uint32_t showing = window->showing;
	if (window->next) {
		if (!window->next->number) {
			return; // it is grey by now, but nobody has looked
		}
		showing = window->next->number;
		video_give_back(window->video, window->next);
	}
	window->next = video_fade(window->video, showing);
	tell_shown(window, window->came, 0); // (no more will come of those)
	window->showing = 0;
	window->picture_geometry = 0; // there is nothing to point at
	handoff_faded(window);
	if (window->next && !window->frame) {
		window_draw(window);
	}
}

void window_lost(struct window *window) {
	window->was = window->id ? window->id : window->was;
	window->id = 0;
	window_fade(window);
	handoff_lost(window);
	window_title(window);
	window->redrawing = false;
	window->failures = 0;
	window->key_number = window->came = 0;
	wl_event_source_timer_update(window->retry, 0);
}

int window_like(const struct window *window, uint32_t id, const struct wire_window *about) {
	if (window->id || window->role != about->role) {
		return 0;
	}
	size_t length = wire_str_fit(about->title, TITLE_MAX);
	bool title = window->title && strlen(window->title) == length &&
		!memcmp(window->title, about->title.text, length);
	bool number = window->was == id; // (a hint: some hosts keep them)
	bool size = window->width == (double)about->width &&
		window->height == (double)about->height;
	return title || number ? (title && length ? 4 : 0) + (number ? 2 : 0) + size : 0;
}

/* The same window as before, under the number it has now. */
static struct window *window_found(struct instance *instance, uint32_t id,
		const struct wire_window *about, struct window *parent) {
	struct window *window, *found = NULL;
	int most = 0;
	wl_list_for_each(window, &instance->windows, link) {
		int like = window_like(window, id, about);
		if (like > most) {
			most = like;
			found = window;
		}
	}
	if (found) { // (never a menu: those have gone)
		found->id = id;
		found->parent_id = about->parent;
		found->parent = parent;
		xdg_toplevel_set_parent(found->toplevel, parent ? parent->toplevel : NULL);
	}
	return found;
}

/* The Mac knows it again: what it has to know about it. */
static void window_catch_up(struct window *window) {
	handoff_open(window);
	window_title(window);
	window->asked_width = window->asked_height = 0;
	if (window->told_width) {
		ask_size(window, window->told_width, window->told_height);
	}
	ask_sharp(window);
	if (window->resting) {
		tell_live(window, false);
	}
	input_found(window->instance->input, window);
}

/* ---- what there is ------------------------------------------------------------- */

/* In whole points, and never a least that is more than the most: for that a
 * compositor may throw us out. 0: no limit. */
static void limits(double is, double least, double most, bool fixed, int *low,
		int *high) {
	*low = fixed ? whole(is) : (int)ceil(least);
	*high = fixed ? whole(is) : (int)floor(most);
	if (most > 0 && *high < *low) {
		*high = *low;
	}
	if (most > 0 && *high < 1) {
		*high = 1;
	}
}

static void window_limits(struct window *window) {
	bool fixed = !(window->can & WIRE_CAN_RESIZE);
	int low_x, low_y, high_x, high_y;
	limits(window->width, window->min_width, window->max_width, fixed, &low_x, &high_x);
	limits(window->height, window->min_height, window->max_height, fixed, &low_y, &high_y);
	xdg_toplevel_set_min_size(window->toplevel, low_x, low_y);
	xdg_toplevel_set_max_size(window->toplevel, high_x, high_y);
}

bool window_told(struct viewer *viewer, uint32_t id, const struct wire_window *about) {
	struct app *app = app_by_id(viewer, about->app);
	struct window *window = window_by_id(viewer, id);
	struct window *parent = about->parent ? window_by_id(viewer, about->parent) : NULL;
	struct instance *instance = app ? instance_know(app, id, about) : NULL;
	struct window *found = window || !instance || instance->app != app ||
		(parent && parent->instance != instance) ? NULL :
		window_found(instance, id, about, parent);
	window = found ? found : window;
	if (!instance || instance->app != app ||
			(window && window->instance != instance) ||
			(parent && parent->instance != instance) || about->parent == id ||
			(window && (window->role != about->role ||
				window->parent_id != about->parent))) {
		return false; // (a parent that has gone is none, which is fine)
	}
	bool fresh = !window;
	if (fresh) {
		if ((is_popup(about->role) && !parent) || !instance_connect(instance)) {
			return true; // (nothing to hang it on: it stays on the Mac)
		}
		window = calloc(1, sizeof(*window));
		if (!window || !(window->video = video_create(viewer->wake_fd))) {
			free(window);
			return true;
		}
		window->instance = instance;
		window->id = id;
		window->role = about->role;
		window->parent = parent;
		window->parent_id = about->parent;
		wl_list_insert(&instance->windows, &window->link);
	}
	bool moved = !fresh && (window->x != (double)about->x ||
		window->y != (double)about->y || window->width != (double)about->width ||
		window->height != (double)about->height);
	if ((window->can ^ about->can) & WIRE_ONLY_SHOWN) {
		window->said = 0;
	}
	window->can = about->can;
	window->x = (double)about->x;
	window->y = (double)about->y;
	window->width = (double)about->width;
	window->height = (double)about->height;
	window->geometry = about->geometry;
	window->min_width = (double)about->min_width;
	window->min_height = (double)about->min_height;
	window->max_width = (double)about->max_width;
	window->max_height = (double)about->max_height;
	video_set_corner(window->video, about->corner);
	bool renamed = set_text(&window->title, about->title);
	if (fresh) {
		window_open(window);
	}
	if (window->toplevel) {
		window_limits(window);
		if (renamed) {
			window_title(window);
		}
	} else if (window->popup && moved &&
			xdg_popup_get_version(window->popup) >= XDG_POPUP_REPOSITION_SINCE_VERSION) {
		struct xdg_positioner *at = place(window);
		xdg_popup_reposition(window->popup, at, ++window->repositioned);
		xdg_positioner_destroy(at);
	}
	if (fresh || window->mapped) {
		wl_surface_commit(window->surface);
	}
	if (found) {
		window_catch_up(found);
	}
	handoff_follow(window); // (the picture is of how it was)
	return true;
}

void window_destroy(struct window *window) {
	/* What hangs on it goes first. */
	struct window *child, *next;
	wl_list_for_each_safe(child, next, &window->instance->windows, link) {
		if (child->parent == window && child->popup) {
			window_destroy(child);
			next = wl_container_of(window->instance->windows.next, next, link);
		} else if (child->parent == window) {
			child->parent = NULL;
		}
	}
	input_forget(window->instance->input, window);
	handoff_close(window);
	wl_list_remove(&window->link);
	if (window->patience) {
		wl_event_source_remove(window->patience);
	}
	wl_event_source_remove(window->retry);
	wl_event_source_remove(window->unseen);
	if (window->frame) {
		wl_callback_destroy(window->frame);
	}
	if (window->popup) {
		xdg_popup_destroy(window->popup);
	}
	if (window->toplevel) {
		xdg_toplevel_destroy(window->toplevel);
	}
	xdg_surface_destroy(window->xdg);
	caret_destroy(window);
	wp_viewport_destroy(window->picture_view);
	wp_viewport_destroy(window->surface_view);
	if (window->sharp) {
		wp_fractional_scale_v1_destroy(window->sharp);
	}
	wl_subsurface_destroy(window->sub);
	wl_surface_destroy(window->picture);
	wl_surface_destroy(window->surface);
	wl_buffer_destroy(window->plain);
	wl_buffer_destroy(window->clear);
	for (int i = 0; i < VIDEO_IMAGES; i++) {
		if (window->buffers[i].buffer) {
			wl_buffer_destroy(window->buffers[i].buffer);
		}
	}
	video_destroy(window->video);
	free(window->title);
	free(window);
}
