/*
 * qoo cursors: each one is an independent pointer with its own keyboard
 * focus. Pointer events are routed to the private seat of whichever client
 * is under the cursor; keyboard focus is tracked per cursor and never
 * changes because of what another cursor does.
 */
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/interfaces/wlr_keyboard.h>

#include "qoo.h"
#include "shell.h"

static const float palette[][3] = {
	{0.26f, 0.60f, 1.00f}, // blue
	{1.00f, 0.58f, 0.16f}, // orange
	{0.30f, 0.82f, 0.45f}, // green
	{0.96f, 0.38f, 0.68f}, // pink
	{0.66f, 0.48f, 1.00f}, // purple
	{0.98f, 0.84f, 0.22f}, // yellow
	{0.25f, 0.84f, 0.86f}, // cyan
	{0.96f, 0.33f, 0.31f}, // red
};

/* A cursor's name or colour has changed: show it everywhere, and keep it. */
static void cursor_restyled(struct qoo_cursor *cursor, bool named) {
	struct qoo_server *server = cursor->server;
	char key[32], value[64];
	/* (An agent's label says what it is there for: that stays.) */
	qoo_person_like(cursor->who, named && !cursor->who->agent ? cursor->name : NULL,
		cursor->color);
	snprintf(key, sizeof(key), "qooer.%u", cursor->id);
	snprintf(value, sizeof(value), "%s|#%02x%02x%02x", cursor->name,
		(unsigned)(cursor->color[0] * 255 + 0.5f),
		(unsigned)(cursor->color[1] * 255 + 0.5f),
		(unsigned)(cursor->color[2] * 255 + 0.5f));
	if (!cursor->who->stays) { // (they are remembered by name)
		qoo_setting_set(server, key, value);
	}
	struct qoo_cursor *one; // (theirs in somebody's own desktop on a monitor is as they are)
	wl_list_for_each(one, &server->cursors, link) {
		if (one != cursor && !(one->visits && one->who == cursor->who)) {
			continue;
		}
		memcpy(one->name, cursor->name, sizeof(one->name));
		memcpy(one->color, cursor->color, sizeof(one->color));
		qoo_cursor_redraw(one);
		qoo_widget_person(one, false);
		struct qoo_toplevel *toplevel;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			if (one->focus == toplevel) {
				qoo_toplevel_refresh_focus(toplevel);
			}
		}
	}
	qoo_panel_update(server);
}

/* False: somebody else who is known by name is called that. */
bool qoo_cursor_set_name(struct qoo_cursor *cursor, const char *name) {
	struct qoo_cursor *first = cursor->visits ? qoo_person_cursor(cursor->who) : cursor;
	if (first != cursor) {
		return qoo_cursor_set_name(first, name); // (it is one and the same person)
	}
	char clean[sizeof(cursor->name)];
	qoo_person_clean(clean, sizeof(clean), name ? name : "");
	if (!clean[0]) {
		snprintf(clean, sizeof(clean), "%u", cursor->id);
	}
	struct qoo_person *known = cursor->who && cursor->who->stays ?
		qoo_person_by_name(cursor->server, clean) : NULL;
	if (known && known != cursor->who) {
		return false; // (what was said of the one would be so for the other)
	}
	snprintf(cursor->name, sizeof(cursor->name), "%s", clean);
	cursor_restyled(cursor, true);
	return true;
}

void qoo_cursor_set_color(struct qoo_cursor *cursor, const float rgb[3]) {
	struct qoo_cursor *first = cursor->visits ? qoo_person_cursor(cursor->who) : cursor;
	if (first != cursor) {
		qoo_cursor_set_color(first, rgb);
		return;
	}
	cursor->color[0] = rgb[0];
	cursor->color[1] = rgb[1];
	cursor->color[2] = rgb[2];
	cursor_restyled(cursor, false);
}

/* The colour after this one, of the ones cursors are given. */
void qoo_cursor_next_color(struct qoo_cursor *cursor) {
	size_t ncolors = sizeof(palette) / sizeof(palette[0]), at = 0;
	float best = 10;
	for (size_t i = 0; i < ncolors; i++) {
		float d = 0;
		for (int c = 0; c < 3; c++) {
			d += (palette[i][c] - cursor->color[c]) * (palette[i][c] - cursor->color[c]);
		}
		if (d < best) {
			best = d;
			at = i;
		}
	}
	qoo_cursor_set_color(cursor, palette[(at + 1) % ncolors]);
}

/* What is in QOO_BY for the programs a cursor starts, and whose that is. */
void qoo_cursor_mark(struct qoo_cursor *cursor, char *mark, size_t size) {
	snprintf(mark, size, "%08x-%u", qoo_epoch(cursor->server), cursor->serial);
}

struct qoo_cursor *qoo_cursor_by_mark(struct qoo_server *server, const char *mark) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		char its[32];
		qoo_cursor_mark(cursor, its, sizeof(its));
		if (!strcmp(its, mark)) {
			return cursor;
		}
	}
	return NULL;
}

struct qoo_cursor *qoo_cursor_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->id == id) {
			return cursor;
		}
	}
	return NULL;
}

bool qoo_cursor_has_devices(struct qoo_cursor *cursor) {
	struct qoo_device *device;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor == cursor && !device->synthetic) {
			return true;
		}
	}
	return false;
}

/* The keyboard whose state (keymap, held keys, modifiers) represents this
 * cursor: the one it used last, else the server's idle keyboard. */
struct wlr_keyboard *qoo_cursor_keyboard(struct qoo_cursor *cursor) {
	if (cursor->last_keyboard) {
		return cursor->last_keyboard->keyboard;
	}
	return &cursor->server->idle_keyboard;
}

/* ---- an app's own pointer image ---- */

static void app_image_forget(struct qoo_cursor *cursor) {
	if (cursor->app_image) {
		wl_list_remove(&cursor->app_image_commit.link);
		wl_list_remove(&cursor->app_image_destroy.link);
		cursor->app_image = NULL;
	}
}

static void app_image_commit(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, app_image_commit);
	cursor->app_hot[0] -= cursor->app_image->current.dx;
	cursor->app_hot[1] -= cursor->app_image->current.dy;
	qoo_cursor_tag(cursor);
}

static void app_image_destroy(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, app_image_destroy);
	app_image_forget(cursor);
	qoo_cursor_tag(cursor);
}

/* An app paints its pointer itself (`surface` NULL: it wants none to be seen). */
void qoo_cursor_app_image(struct qoo_cursor *cursor, struct wlr_surface *surface,
		int hot_x, int hot_y) {
	app_image_forget(cursor);
	cursor->shape = -1;
	if (surface) {
		cursor->app_image = surface;
		cursor->app_hot[0] = hot_x;
		cursor->app_hot[1] = hot_y;
		cursor->app_image_commit.notify = app_image_commit;
		wl_signal_add(&surface->events.commit, &cursor->app_image_commit);
		cursor->app_image_destroy.notify = app_image_destroy;
		wl_signal_add(&surface->events.destroy, &cursor->app_image_destroy);
	}
	if (!cursor->own) { // (others keep seeing the arrow)
		wlr_cursor_set_surface(cursor->wlr_cursor, surface, hot_x, hot_y);
	}
	qoo_cursor_tag(cursor);
}

/* What its image is (only to tell one from another). NULL: it has none. */
const void *qoo_cursor_image(struct qoo_cursor *cursor) {
	return cursor->shape < 0 ? (const void *)cursor->app_image : cursor->images[cursor->shape];
}

/* Put the pointer image where the cursor is: on its screen, or, on a
 * desktop kept going out of sight, in the picture of that desktop (no
 * screen draws a pointer there). */
static void cursor_show_image(struct qoo_cursor *cursor) {
	int shape = cursor->shape;
	if (cursor->guest) {
		qoo_audience_pointer(cursor); // (and in the picture they have)
	}
	if (shape < 0 || !cursor->images[shape] || !cursor->shown) {
		return;
	}
	app_image_forget(cursor);
	if (!cursor->in_view) {
		wlr_cursor_set_buffer(cursor->wlr_cursor, cursor->images[shape],
			cursor->hot[shape][0], cursor->hot[shape][1],
			(float)qoo_draw_scale());
		return;
	}
	if (!cursor->sprite) {
		cursor->sprite = wlr_scene_buffer_create(cursor->server->layer_overlay, NULL);
	}
	qoo_scene_set_buffer(cursor->sprite, cursor->images[shape]);
	wlr_scene_node_set_enabled(&cursor->sprite->node, true);
	struct qoo_shadow *view = qoo_cursor_view(cursor);
	wlr_scene_node_set_position(&cursor->sprite->node,
		(int)cursor->wlr_cursor->x - cursor->hot[shape][0] + (view ? view->dx : 0),
		(int)cursor->wlr_cursor->y - cursor->hot[shape][1] + (view ? view->dy : 0));
}

/* Set the same image once more: how it is shown is settled then. (wlroots takes one that it
 * has already for no change.) */
void qoo_cursor_image_again(struct qoo_cursor *cursor) {
	if (cursor->shape < 0 && cursor->app_image) {
		wlr_cursor_set_surface(cursor->wlr_cursor, cursor->app_image, cursor->app_hot[0] + 1,
			cursor->app_hot[1]);
		wlr_cursor_set_surface(cursor->wlr_cursor, cursor->app_image, cursor->app_hot[0],
			cursor->app_hot[1]);
	} else {
		wlr_cursor_unset_image(cursor->wlr_cursor);
		cursor_show_image(cursor);
	}
}

static void shape_draw(struct qoo_cursor *cursor, enum qoo_shape shape) {
	if (!cursor->images[shape]) {
		cursor->images[shape] = qoo_draw_shape(shape, cursor->color,
			&cursor->hot[shape][0], &cursor->hot[shape][1]);
	}
}

/* The one of qoo's own pointer images that others see of them: an arrow, while an
 * app has one of its own there. */
enum qoo_shape qoo_cursor_drawn(struct qoo_cursor *cursor) {
	enum qoo_shape shape = cursor->shape < 0 ? QOO_SHAPE_ARROW : cursor->shape;
	shape_draw(cursor, shape);
	return shape;
}

/* Show one of qoo's own pointer images, in this cursor's colour. */
void qoo_cursor_set_shape(struct qoo_cursor *cursor, enum qoo_shape shape) {
	shape_draw(cursor, shape);
	cursor->shape = shape;
	cursor_show_image(cursor);
	if (cursor->quiet) qoo_cursor_tag(cursor);
	if (cursor->visits) {
		qoo_visit_shape(cursor);
	}
}

void qoo_cursor_default_image(struct qoo_cursor *cursor) {
	qoo_cursor_set_shape(cursor, QOO_SHAPE_ARROW);
}

/* A name is not to lie over a menu that somebody is reading on these screens. */
static void tag_fade(struct qoo_cursor *cursor) {
	struct qoo_cursor *other;
	qoo_launcher_fade(NULL, cursor->tag);
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (other->launcher && !other->glass && cursor->tag->opacity == 1) {
			qoo_launcher_fade(other->launcher, cursor->tag);
		}
	}
}

/* A menu has come, or gone. */
void qoo_cursor_tags_fade(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		tag_fade(cursor);
		if (cursor->glass) {
			qoo_own_moved(cursor); // (and in the pictures of those with their own)
		}
	}
}

/* A full-screen app can take the name away with its pointer, except on loan. */
static bool quiet(struct qoo_cursor *cursor) {
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (cursor->shape >= 0 || !cs || qoo_lent(cursor) ||
			(cursor->app_image && wlr_surface_has_buffer(cursor->app_image))) {
		return false;
	}
	struct qoo_toplevel *window = qoo_toplevel_of_surface(cs->seat->pointer_state.focused_surface);
	return window && window->fullscreen;
}

/* Is the name tag to be seen? (Not while it would lie across a note about what is under the
 * pointer.) */
void qoo_cursor_tag(struct qoo_cursor *cursor) {
	bool hide = quiet(cursor);
	if (cursor->quiet != hide && cursor->own) {
		qoo_own_moved(cursor);
	}
	cursor->quiet = hide;
	wlr_scene_node_set_enabled(&cursor->tag->node, (!hide || cursor->own) &&
		cursor->shown && !cursor->tag_off && !qoo_widget_names(cursor) &&
		!(cursor->tip && !cursor->glass));
}

static void cursor_update_tag(struct qoo_cursor *cursor) {
	if (cursor->wlr_cursor->x != cursor->tag_x || cursor->wlr_cursor->y != cursor->tag_y) {
		cursor->tag_x = cursor->wlr_cursor->x;
		cursor->tag_y = cursor->wlr_cursor->y;
		qoo_hw_moved(cursor);
	}
	qoo_drag_icon_move(cursor);
	if (!wl_list_empty(&cursor->server->audiences)) {
		qoo_own_moved(cursor);
	}
	if (cursor->guest) {
		qoo_audience_pointer(cursor);
	}
	double zoom = qoo_pointer_zoom();
	struct qoo_shadow *view = qoo_cursor_view(cursor);
	int dx = view ? view->dx : 0, dy = view ? view->dy : 0;
	wlr_scene_node_set_position(&cursor->tag->node,
		(int)(cursor->wlr_cursor->x + 14 * zoom) + dx,
		(int)(cursor->wlr_cursor->y + 26 * zoom) + dy);
	tag_fade(cursor);
	if (cursor->halo) {
		wlr_scene_node_set_position(&cursor->halo->node,
			(int)cursor->wlr_cursor->x - QOO_HALO_SIZE / 2 + dx,
			(int)cursor->wlr_cursor->y - QOO_HALO_SIZE / 2 + dy);
	}
	if (cursor->sprite && cursor->in_view && cursor->shape >= 0) {
		wlr_scene_node_set_position(&cursor->sprite->node,
			(int)cursor->wlr_cursor->x - cursor->hot[cursor->shape][0] + dx,
			(int)cursor->wlr_cursor->y - cursor->hot[cursor->shape][1] + dy);
	}
}

static void cursor_drop_images(struct qoo_cursor *cursor) {
	for (int shape = 0; shape < QOO_SHAPE_COUNT; shape++) {
		if (cursor->images[shape]) {
			wlr_buffer_drop(cursor->images[shape]);
			cursor->images[shape] = NULL;
		}
	}
}

/* (Re)draw this cursor's pointer and name tag at the current drawing scale. */
void qoo_cursor_redraw(struct qoo_cursor *cursor) {
	if (cursor->shape >= 0) {
		/* (An app's own pointer image stays.) Draw the new image before
		 * letting go of the one that is showing. */
		struct wlr_buffer *old = cursor->images[cursor->shape];
		cursor->images[cursor->shape] = NULL;
		qoo_cursor_set_shape(cursor, cursor->shape);
		if (old) {
			wlr_buffer_drop(old);
		}
	}
	for (int shape = 0; shape < QOO_SHAPE_COUNT; shape++) {
		if (shape != cursor->shape && cursor->images[shape]) {
			wlr_buffer_drop(cursor->images[shape]);
			cursor->images[shape] = NULL;
		}
	}
	const float black[4] = {0.05f, 0.05f, 0.07f, 1.0f};
	struct wlr_buffer *label = qoo_draw_text(qoo_cursor_called(cursor), "Sans Bold 9", black,
		cursor->color, 0, 6, 1);
	qoo_scene_set_buffer(cursor->tag, label);
	if (label) {
		wlr_buffer_lock(label);
		wlr_buffer_drop(label);
	}
	wlr_buffer_unlock(cursor->label);
	cursor->label = label;
}

/* ---- keyboard focus ---------------------------------------------------- */

/* Change which window this cursor types into, without restacking. */
/* A cursor is kept to one screen, or a program's cursor off a desktop: the
 * windows there are not for it, not even one its own program has opened. Nor
 * is one that is somebody else's, unless it has been opened to it. */
static bool out_of_reach(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	return (cursor->fence && toplevel->output != cursor->fence) ||
		(qoo_cursor_roams(cursor) && toplevel->output &&
		!qoo_desktop_open_to(toplevel->output, toplevel->desktop, cursor));
}

bool qoo_cursor_kept_from(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	return !qoo_may_use(cursor, toplevel) || out_of_reach(cursor, toplevel);
}

/* Not to type in, but to move: it comes to the front, and their keys stay where they are. */
static void cursor_lift(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (qoo_may(cursor, toplevel, QOO_MOVE) && !out_of_reach(cursor, toplevel)) {
		qoo_toplevel_set_minimized(toplevel, false);
		qoo_toplevel_raise(toplevel);
	}
}

static void focus_put(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	struct qoo_server *server = cursor->server;
	struct qoo_toplevel *old = cursor->focus;
	if (old == toplevel) {
		return;
	}
	if (toplevel && qoo_cursor_kept_from(cursor, toplevel)) {
		return;
	}
	qoo_handoff_disturb(cursor);
	cursor->focus = toplevel;
	cursor->focus_gen++;
	cursor->focus_seq = ++server->seq;
	if (toplevel) {
		qoo_switcher_used(cursor, toplevel);
	}
	qoo_own_focused(cursor);
	if (old) {
		qoo_toplevel_entered(old);
		qoo_cseat_drop_keys(old->cseat, cursor);
		qoo_cseat_sync_keyboard(old->cseat, -1);
	}
	if (toplevel) {
		qoo_toplevel_entered(toplevel);
		if (!old || old->cseat != toplevel->cseat) {
			qoo_cseat_sync_keyboard(toplevel->cseat, -1);
		}
		qoo_hang_ask(toplevel->cseat);
	}
}

/* (For who changes more than that: all of the bars is drawn again.) */
void qoo_cursor_set_focus_quiet(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	if (cursor->focus != toplevel) {
		focus_put(cursor, toplevel);
		qoo_panel_update(cursor->server);
	}
}

/* Focus a window on purpose: it also comes to the front. */
static void cursor_take(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (cursor->guest && !cursor->own) {
		focus_put(cursor, toplevel);
		return; // (what is in front is not theirs to say)
	}
	if (toplevel && qoo_cursor_kept_from(cursor, toplevel)) {
		cursor_lift(cursor, toplevel);
		return;
	}
	if (toplevel && qoo_cursor_roams(cursor)) {
		/* A program's cursor goes to the desktop that window is on, by
		 * itself: the screen is not turned for it. */
		if (!qoo_toplevel_with(toplevel, cursor)) {
			if (toplevel->output && toplevel->output != qoo_cursor_output(cursor) &&
					(!qoo_toplevel_on_current(toplevel) ||
					!qoo_desktop_open_to(toplevel->output,
						toplevel->output->desktop, cursor))) {
				return; // (put away on another screen: out of its reach)
			}
			if (toplevel->output == qoo_cursor_output(cursor)) {
				qoo_desktop_go(toplevel->output, toplevel->desktop, cursor, false);
				if (!qoo_toplevel_with(toplevel, cursor)) {
					return; // (kept off that desktop)
				}
			}
		}
		qoo_toplevel_set_minimized(toplevel, false);
		qoo_toplevel_raise(toplevel);
	} else if (toplevel) {
		if (!qoo_toplevel_on_current(toplevel)) {
			/* It is on a desktop that is put away: bring that desktop up. */
			qoo_desktop_go(toplevel->output, toplevel->desktop, cursor, false);
			if (!qoo_toplevel_on_current(toplevel)) {
				return; // (kept off that desktop)
			}
		}
		qoo_toplevel_set_minimized(toplevel, false);
		qoo_toplevel_raise(toplevel);
	}
	if (toplevel && cursor->focus == toplevel) {
		qoo_own_meant(cursor);
	}
	focus_put(cursor, toplevel);
}

/* Go to a window (from the panel, with a binding, because it is new). On an
 * infinite desktop it may be out of view: then it is brought in. (One that
 * is clicked on stays where it is, under the pointer.) */
void qoo_cursor_set_focus(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	cursor_take(cursor, toplevel);
	if (toplevel && cursor->focus == toplevel && (!cursor->guest || cursor->own)) {
		qoo_plane_reveal(cursor, toplevel);
	}
}

/* Lend this cursor's keyboard to a layer-shell surface (or take it back). */
void qoo_cursor_set_layer_focus(struct qoo_cursor *cursor,
		struct qoo_layer *layer) {
	struct qoo_layer *old = cursor->layer_focus;
	if (old == layer || (layer && !qoo_may_use_layer(cursor, layer))) {
		return;
	}
	cursor->layer_focus = layer;
	cursor->focus_gen++;
	cursor->focus_seq = ++cursor->server->seq;
	if (old) {
		qoo_cseat_drop_keys(old->cseat, cursor);
		qoo_cseat_sync_keyboard(old->cseat, -1);
	}
	if (cursor->focus) {
		if (!old) {
			qoo_cseat_drop_keys(cursor->focus->cseat, cursor);
		}
		qoo_cseat_sync_keyboard(cursor->focus->cseat, -1); // loses or regains it
	}
	if (layer) {
		qoo_cseat_sync_keyboard(layer->cseat, -1);
	}
}

/* The window or panel a surface is a part of, or a menu of. */
static struct wlr_surface *top_of(struct wlr_surface *surface) {
	for (int depth = 0; surface && depth < 32; depth++) {
		surface = wlr_surface_get_root_surface(surface);
		struct wlr_xdg_popup *popup = wlr_xdg_popup_try_from_wlr_surface(surface);
		if (!popup) {
			return surface;
		}
		surface = popup->parent;
	}
	return NULL;
}

struct qoo_toplevel *qoo_toplevel_of_surface(struct wlr_surface *surface) {
	surface = top_of(surface);
	struct wlr_xdg_toplevel *xdg_toplevel = surface ?
		wlr_xdg_toplevel_try_from_wlr_surface(surface) : NULL;
	struct wlr_scene_tree *tree = xdg_toplevel ? xdg_toplevel->base->data : NULL;
	return tree ? qoo_toplevel_from_node(&tree->node) : NULL;
}

/* An app has one keyboard, and while a menu of it is open every key goes to
 * that menu. Is this cursor in one window of an app, and the menu another's?
 * (An agent's keys then go nowhere: that window need not be its to use.) */
bool qoo_cursor_unheard(struct qoo_cursor *cursor) {
	struct wlr_surface *target;
	struct qoo_cseat *cs = qoo_cursor_roams(cursor) ?
		qoo_cursor_typing_target(cursor, &target) : NULL;
	return cs && wlr_seat_keyboard_has_grab(cs->seat) &&
		top_of(cs->seat->keyboard_state.focused_surface) != top_of(target);
}

/* What a key that is pressed now is for. */
const char *qoo_cursor_keys_to(struct qoo_cursor *cursor) {
	return cursor->server->locked ? "nothing" : cursor->launcher ? "launcher" :
		qoo_cursor_unheard(cursor) || !qoo_cursor_typing_target(cursor, NULL) ? "nothing" :
		cursor->layer_focus && qoo_may_use_layer(cursor, cursor->layer_focus) ? "panel" : "window";
}

struct qoo_cseat *qoo_cursor_typing_target(struct qoo_cursor *cursor,
		struct wlr_surface **surface) {
	struct wlr_surface *target = NULL;
	struct qoo_cseat *cs = NULL;
	if (cursor->launcher || cursor->switcher || cursor->server->locked) {
		/* keys are going to the launcher or the lock screen */
	} else if (cursor->layer_focus && qoo_may_use_layer(cursor, cursor->layer_focus)) {
		target = cursor->layer_focus->layer_surface->surface;
		cs = cursor->layer_focus->cseat;
	} else if (cursor->focus && qoo_may_use(cursor, cursor->focus)) {
		target = cursor->focus->xdg_toplevel->base->surface;
		cs = cursor->focus->cseat;
	}
	if (surface) {
		*surface = target;
	}
	return cs;
}

/* The cursor that did something most recently. (A guest is not at the desk.) */
/* How many there are, and the first: of those that are at the desk. (A guest
 * comes and goes, and nothing is ever left to them.) */
int qoo_cursor_count(struct qoo_server *server) {
	int count = 0;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		count += !cursor->guest;
	}
	return count;
}

struct qoo_cursor *qoo_cursor_first(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (!cursor->guest) {
			return cursor;
		}
	}
	return NULL;
}

struct qoo_cursor *qoo_cursor_most_recent(struct qoo_server *server) {
	struct qoo_cursor *cursor, *best = NULL;
	uint64_t best_seq = 0;
	wl_list_for_each(cursor, &server->cursors, link) {
		uint64_t seq = cursor->key_seq > cursor->pointer_seq ?
			cursor->key_seq : cursor->pointer_seq;
		if (!cursor->guest && (!best || seq > best_seq)) {
			best = cursor;
			best_seq = seq;
		}
	}
	return best;
}

/* ---- pointer routing --------------------------------------------------- */

/* Is something in their hand that an app has let them take out of it? */
static bool carries(struct qoo_cursor *cursor) {
	struct qoo_cseat *cs = cursor->pointer_cseat;
	return cs && cs->pointer_owner == cursor && cs->seat->drag;
}

/* Stop driving whatever client seat this cursor's pointer was in. */
void qoo_cursor_leave_cseat(struct qoo_cursor *cursor) {
	qoo_widget_leave(cursor);
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (!cs) {
		return;
	}
	if (cs->pointer_owner == cursor) {
		/* (Out first, and then any button that is held: the other way about
		 * would finish the click.) */
		wlr_seat_pointer_notify_clear_focus(cs->seat);
		for (int i = 0; i < cursor->nforwarded; i++) {
			wlr_seat_pointer_notify_button(cs->seat, qoo_now_msec(),
				cursor->forwarded[i], WL_POINTER_BUTTON_STATE_RELEASED);
		}
		cs->pointer_owner = NULL;
	}
	cursor->nforwarded = 0;
	cursor->pointer_cseat = NULL;
}

static void cursor_clear_grab(struct qoo_cursor *cursor) {
	if (cursor->grab_node) {
		wl_list_remove(&cursor->grab_node_destroy.link);
	}
	cursor->grab_node = NULL;
	cursor->grab_surface = NULL;
}

void qoo_cursor_drag_ended(struct qoo_cursor *cursor) {
	/* A drag starts with one forwarded press. Later presses never went
	 * to the app. Leave buttons_down to the physical releases. */
	qoo_panel_drag_end(cursor);
	cursor->nforwarded = 0;
	cursor_clear_grab(cursor);
}

/* A qooer's pointer is drawn, and it can do things, only on the desktop it
 * is on. Away from what is showing it lets go of everything and is put
 * out of sight; back, it gets its arrow and the window it was typing in. */
static void cursor_set_shown(struct qoo_cursor *cursor, bool shown) {
	cursor->shown = shown;
	qoo_cursor_tag(cursor);
	if (shown) {
		qoo_cursor_default_image(cursor);
		qoo_cursor_unpark(cursor);
	} else {
		qoo_launcher_close(cursor);
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_release_buttons(cursor);
		cursor_clear_grab(cursor);
		if (cursor->pointer_cseat) {
			qoo_cursor_leave_cseat(cursor);
		}
		qoo_cursor_set_layer_focus(cursor, NULL);
		qoo_cursor_park(cursor);
		wlr_cursor_unset_image(cursor->wlr_cursor);
		if (cursor->sprite) {
			wlr_scene_node_set_enabled(&cursor->sprite->node, false);
		}
	}
	if (cursor->halo) {
		wlr_scene_node_set_enabled(&cursor->halo->node, shown && cursor->located);
	}
	qoo_panel_hover(cursor);
	qoo_panel_update(cursor->server);
}

static void cursor_handle_grab_node_destroy(struct wl_listener *listener,
		void *data) {
	struct qoo_cursor *cursor =
		wl_container_of(listener, cursor, grab_node_destroy);
	cursor_clear_grab(cursor);
}

/* Dragging a window to the left or right edge offers that half of the
 * screen; to the top, all of it. A tinted outline shows what would happen. */
static void cursor_update_snap(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	double lx = cursor->wlr_cursor->x, ly = cursor->wlr_cursor->y;
	struct wlr_box area, screen;
	struct qoo_output *at = NULL;
	int desktop = qoo_cursor_desktop(cursor, &at);
	if (cursor->grabbed->widget && !qoo_plane_on(at, desktop)) {
		cursor->snap = QOO_TILE_NONE; // (it is as large as it is)
		return;
	}
	if (qoo_plane_on(at, desktop)) {
		/* An infinite desktop has no edges to fit it to: it goes on. */
		cursor->snap = QOO_TILE_NONE;
		qoo_ring_hide(cursor->snap_ring);
		qoo_own_snap(cursor, NULL);
		qoo_plane_edge(cursor);
		return;
	}
	cursor->edging = false;
	if (at && at->home) {
		area = at->usable;
		screen = at->box;
	} else {
		qoo_output_usable_box(server, lx, ly, &area);
		wlr_output_layout_get_box(server->output_layout,
			wlr_output_layout_output_at(server->output_layout, lx, ly), &screen);
	}
	enum qoo_tile snap = QOO_TILE_NONE;
	if (area.width > 0 && screen.width > 0) {
		/* The top edge maximizes, a side edge takes that half, and a corner
		 * (the ends of a side edge) takes that quarter. */
		const int corner = 90;
		bool left = lx < screen.x + 6, right = lx >= screen.x + screen.width - 6;
		bool top = ly < area.y + corner;
		bool bottom = ly >= screen.y + screen.height - corner;
		if (left || right) {
			snap = top ? (left ? QOO_TILE_TOP_LEFT : QOO_TILE_TOP_RIGHT) :
				bottom ? (left ? QOO_TILE_BOTTOM_LEFT : QOO_TILE_BOTTOM_RIGHT) :
				(left ? QOO_TILE_LEFT : QOO_TILE_RIGHT);
		} else if (ly < area.y + (area.y > screen.y ? 0 : 3)) {
			snap = QOO_TILE_MAXIMIZED;
		}
		struct wlr_box whole = area;
		qoo_tile_box(&whole, snap, &area);
	}
	cursor->snap = snap;
	qoo_own_snap(cursor, snap == QOO_TILE_NONE ? NULL : &area);
	if (snap == QOO_TILE_NONE) {
		qoo_ring_hide(cursor->snap_ring);
		return;
	}
	if (!cursor->snap_ring) {
		cursor->snap_ring = qoo_ring_create(server->layer_panel);
		wlr_scene_node_lower_to_bottom(qoo_ring_node(cursor->snap_ring));
	}
	struct qoo_shadow *view = qoo_cursor_view(cursor);
	area.x += QOO_SNAP_IN + (view ? view->dx : 0);
	area.y += QOO_SNAP_IN + (view ? view->dy : 0);
	area.width -= 2 * QOO_SNAP_IN;
	area.height -= 2 * QOO_SNAP_IN;
	qoo_ring_place(cursor->snap_ring, &area, QOO_CARD, 2, cursor->color, 0.2f, 1, NULL);
}

static void cursor_process_move(struct qoo_cursor *cursor) {
	struct wlr_box box;
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	qoo_plane_point_for(cursor, cursor->grabbed, x, y, &x, &y);
	qoo_toplevel_frame_box(cursor->grabbed, &box);
	box.x = (int)floor(x - cursor->grab_x);
	box.y = (int)floor(y - cursor->grab_y);
	if (cursor->grabbed->widget) {
		qoo_widget_align(cursor->grabbed, &box);
	}
	/* Keep enough of the title bar within reach. (On an infinite
	 * desktop one may be further up already, of a window that is higher than what is
	 * to be seen: it is not to jump.) */
	struct wlr_box area;
	qoo_plane_area_for(cursor, cursor->grabbed, true, &area);
	if (area.height > 0) {
		bool there = cursor->grab_above && qoo_toplevel_on_plane(cursor->grabbed) &&
			(cursor->own || cursor->grabbed->output->home ||
			qoo_output_at(cursor->server, cursor->wlr_cursor->x,
				cursor->wlr_cursor->y) == cursor->grabbed->output);
		int least = there && cursor->grab_box.y < area.y ? cursor->grab_box.y : area.y;
		struct qoo_output *at;
		int desktop = qoo_cursor_desktop(cursor, &at);
		if (!cursor->own && at && !at->home && !qoo_plane_on(at, desktop) &&
				!qoo_toplevel_on_plane(cursor->grabbed)) {
			least = qoo_toplevel_move_top(cursor->grabbed, &area);
			/* More room while held: let it come down with the hand,
			 * or when let go. Do not push it out from under the pointer. */
			int was = cursor->grabbed->tree->node.y;
			if (cursor->lifted && at == cursor->grabbed->output && was < least) least = was;
			cursor->lifted = box.y < area.y && least < area.y;
		} else {
			cursor->lifted = false;
		}
		box.y = box.y < least ? least : box.y;
	}
	wlr_scene_node_set_position(&cursor->grabbed->tree->node, box.x, box.y);
	qoo_arrange_changed_of(cursor->grabbed);
	/* Carried onto another screen, it is that screen's window from then on. */
	if (!cursor->own) {
		struct qoo_output *from = cursor->grabbed->output;
		qoo_toplevel_follow(cursor->grabbed, cursor->wlr_cursor->x,
			cursor->wlr_cursor->y);
		cursor->grab_above = cursor->grab_above && cursor->grabbed->output == from;
	}
	cursor_update_snap(cursor);
}

/* A mouse says where it is up to a thousand times a second. What it carries goes along once for
 * each picture, right before that is drawn, so nothing is seen any later: each time it is put
 * somewhere, what can be seen of everything there is is worked out again. False: it is to be
 * done now, as no picture is going to wait for it. */
static bool cursor_follow_later(struct qoo_cursor *cursor) {
	struct qoo_output *output = cursor->grabbed->output;
	if (!cursor->by_mouse || cursor->guest || !output || output->home || output->sleeping ||
			!output->wlr_output->enabled) {
		return false;
	}
	cursor->trails = true;
	wlr_output_schedule_frame(output->wlr_output);
	return true;
}

static void cursor_catch_up(struct qoo_cursor *cursor) {
	bool trails = cursor->trails;
	cursor->trails = false;
	if (trails && cursor->mode == QOO_MODE_MOVE && cursor->grabbed) {
		cursor_process_move(cursor);
	}
}

/* A picture is about to be drawn, or somebody goes by where things are. */
void qoo_cursors_catch_up(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		cursor_catch_up(cursor);
	}
}

static void cursor_process_resize(struct qoo_cursor *cursor) {
	struct qoo_toplevel *toplevel = cursor->grabbed;
	double border_x, border_y;
	qoo_cursor_glass(cursor, &border_x, &border_y);
	qoo_plane_point_for(cursor, toplevel, border_x, border_y, &border_x, &border_y);
	border_x -= cursor->grab_x;
	border_y -= cursor->grab_y;
	int left = cursor->grab_box.x;
	int right = cursor->grab_box.x + cursor->grab_box.width;
	int top = cursor->grab_box.y;
	int bottom = cursor->grab_box.y + cursor->grab_box.height;
	int min_w = toplevel->widget ? 24 : 120, min_h = toplevel->widget ? 24 : 80;

	if (cursor->resize_edges & WLR_EDGE_TOP) {
		top = (int)border_y;
		if (top > bottom - min_h) top = bottom - min_h;
	} else if (cursor->resize_edges & WLR_EDGE_BOTTOM) {
		bottom = (int)border_y;
		if (bottom < top + min_h) bottom = top + min_h;
	}
	if (cursor->resize_edges & WLR_EDGE_LEFT) {
		left = (int)border_x;
		if (left > right - min_w) left = right - min_w;
	} else if (cursor->resize_edges & WLR_EDGE_RIGHT) {
		right = (int)border_x;
		if (right < left + min_w) right = left + min_w;
	}
	struct wlr_box box = {left, top, right - left, bottom - top};
	qoo_toplevel_resize(toplevel, &box, cursor->resize_edges);
}

/* What somebody may do with a window goes by what of it is under their pointer. Where they
 * may not click in it, but move or close it, all of it is what its title is otherwise.
 * False: there is nothing they may do. */
bool qoo_hit_settle(struct qoo_cursor *cursor, struct qoo_hit *hit) {
	/* (Nor does it for an app that has stopped responding, see hang.c, or while it is in use
	 * elsewhere, see handoff.c.) */
	bool there = hit->part != QOO_HIT_SURFACE ||
		(qoo_responds(hit->toplevel) && !qoo_handoff_away(hit->toplevel));
	if (qoo_may_use(cursor, hit->toplevel) && there) {
		return true;
	} else if (!qoo_may_touch(cursor, hit->toplevel)) {
		return false;
	}
	if (hit->part == QOO_HIT_SURFACE) {
		*hit = (struct qoo_hit){.toplevel = hit->toplevel, .part = QOO_HIT_TITLEBAR,
			.whole = true};
	}
	return true;
}

/* What is under this cursor. A cursor kept to one screen does not touch a
 * window of another screen that hangs over onto its own. */
static void cursor_hit_test(struct qoo_cursor *cursor, double lx, double ly,
		struct qoo_hit *hit) {
	if (cursor->guest) {
		qoo_guest_hit(cursor, hit); // (it is in their picture that they point)
		if (!cursor->own && hit->toplevel && !qoo_responds(hit->toplevel)) {
			*hit = (struct qoo_hit){.part = QOO_HIT_BARRED};
		}
		return;
	}
	struct qoo_shadow *view = qoo_cursor_view(cursor);
	qoo_hit_test(cursor->server, view, lx, ly, hit);
	if (cursor->server->exiting && !view && hit->part != QOO_HIT_TOAST &&
			hit->part != QOO_HIT_LAUNCHER && (!hit->layer ||
			hit->layer->layer_surface->current.layer != ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY) &&
			qoo_exit_note_at(cursor, lx, ly)) {
		*hit = (struct qoo_hit){.part = cursor->exit_note && !qoo_lent(cursor) ?
			QOO_HIT_EXIT : QOO_HIT_BARRED};
		return;
	}
	if (cursor->fence && hit->toplevel && hit->toplevel->output != cursor->fence) {
		memset(hit, 0, sizeof(*hit));
	}
	if ((hit->toplevel && !qoo_hit_settle(cursor, hit)) ||
			(hit->layer && !qoo_may_use_layer(cursor, hit->layer)) ||
			(hit->part == QOO_HIT_TOAST && !qoo_notify_may(cursor, hit->toast_id))) {
		/* (It is in the way, all the same. But what draws the desktop is no
		 * more to it than the desktop.) */
		bool behind = hit->layer && hit->layer->layer_surface->current.layer ==
			ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND;
		struct qoo_toplevel *barred = hit->toplevel;
		memset(hit, 0, sizeof(*hit));
		hit->part = behind ? QOO_HIT_NONE : QOO_HIT_BARRED;
		hit->barred = barred;
	}
	/* While a screen shows all its desktops, that is what people there have
	 * under their pointers, in place of its windows. */
	bool above = hit->part == QOO_HIT_LAUNCHER || hit->part == QOO_HIT_TOAST ||
		hit->part == QOO_HIT_PANEL || (hit->layer &&
			hit->layer->layer_surface->current.layer >= ZWLR_LAYER_SHELL_V1_LAYER_TOP);
	if (!above && qoo_overview_at(cursor)) {
		memset(hit, 0, sizeof(*hit));
		hit->part = QOO_HIT_OVERVIEW;
	}
}

/* The same for taking hold of something: that need not be quite on the frame of a window.
 * (A program goes by a picture, to the point.) */
static void cursor_hit_near(struct qoo_cursor *cursor, double lx, double ly,
		struct qoo_hit *hit) {
	cursor_hit_test(cursor, lx, ly, hit);
	struct qoo_hit beside = *hit;
	if (!qoo_cursor_program(cursor) && hit->part != QOO_HIT_OVERVIEW &&
			(cursor->own ? qoo_own_beside(cursor, &beside) : !cursor->guest &&
			qoo_hit_beside(cursor->server, qoo_cursor_view(cursor), lx, ly, &beside)) &&
			!(cursor->fence && beside.toplevel->output != cursor->fence) &&
			qoo_may(cursor, beside.toplevel, QOO_MOVE)) {
		*hit = beside;
	}
}

/* What it has under its hand, were that there. */
void qoo_cursor_hit(struct qoo_cursor *cursor, double lx, double ly, struct qoo_hit *hit) {
	cursor_hit_test(cursor, lx, ly, hit);
}

/* What it takes to do what that button does there, on a window's frame, if they may not. */
static enum qoo_level frame_needs(struct qoo_cursor *cursor, struct qoo_hit *hit,
		uint32_t button) {
	bool title = hit->part == QOO_HIT_TITLEBAR;
	enum qoo_level what = title && hit->control == QOO_CONTROL_CLOSE ? QOO_CLOSE : QOO_MOVE;
	return qoo_may(cursor, hit->toplevel, what) || (title && button == BTN_RIGHT &&
		!hit->control && qoo_may(cursor, hit->toplevel, QOO_CLOSE)) ? QOO_UNSAID : what;
}

/* Why what is there is not for this cursor to press with that button (0: to scroll); NULL:
 * it is. `held`: it may well be carried somewhere. */
const char *qoo_cursor_barred(struct qoo_cursor *cursor, double lx, double ly,
		uint32_t button, bool held) {
	struct qoo_cursor *in = cursor->guest ? NULL : qoo_visit_there(cursor, &lx, &ly);
	if (in) {
		return qoo_cursor_barred(in, lx, ly, button, held);
	}
	struct qoo_hit hit;
	qoo_cursor_hit_there(cursor, lx, ly, &hit);
	struct qoo_server *server = cursor->server;
	if (server->ipc_frame && !cursor->own &&
			!wlr_box_contains_point(&server->ipc_frame->box, lx, ly)) {
		return QOO_NOT_IN_PICTURE;
	} else if (hit.part == QOO_HIT_PANEL && server->ipc_bar_old) {
		return QOO_BAR_OLD;
	} else if (hit.part == QOO_HIT_LAUNCHER && hit.launcher_owner != cursor) {
		return QOO_OTHERS_MENU; // (that is theirs alone)
	} else if (hit.part == QOO_HIT_LAUNCHER && server->ipc_menu_old) {
		return QOO_MENU_OLD;
	} else if (cursor->launcher) {
		/* (A press anywhere only puts that away. If it was not there yet, on this
		 * screen or another, that is not what is wanted.) */
		return server->ipc_menu_old ? QOO_MENU_OLD : NULL;
	}
	if (hit.part == QOO_HIT_BARRED) {
		return QOO_NOT_ITS;
	} else if (!hit.toplevel || hit.part == QOO_HIT_SURFACE) {
		return NULL;
	}
	if (hit.whole && button != BTN_RIGHT && !held) {
		return !qoo_responds(hit.toplevel) ? QOO_NOT_THERE :
			qoo_handoff_away(hit.toplevel) ? QOO_ON_THE_MAC : QOO_NOT_TO_TYPE;
	} else if (hit.control == QOO_CONTROL_HANDOFF) {
		return QOO_AT_THE_MAC;
	}
	enum qoo_level what = frame_needs(cursor, &hit, button);
	return !what ? NULL : what == QOO_CLOSE ? QOO_NOT_TO_CLOSE : QOO_NOT_TO_MOVE;
}

/* What it would be at, if it went there. */
void qoo_cursor_hit_there(struct qoo_cursor *cursor, double lx, double ly,
		struct qoo_hit *hit) {
	struct qoo_cursor *in = cursor->guest ? NULL : qoo_visit_there(cursor, &lx, &ly);
	if (in) {
		qoo_cursor_hit_there(in, lx, ly, hit);
	} else if (cursor->own) {
		double x = cursor->guest_x, y = cursor->guest_y;
		cursor->guest_x = lx;
		cursor->guest_y = ly;
		cursor_hit_test(cursor, lx, ly, hit);
		cursor->guest_x = x;
		cursor->guest_y = y;
	} else {
		/* (It does not leave the screen it is kept to, nor the desktop out of sight.) */
		struct qoo_shadow *view = qoo_cursor_view(cursor);
		struct qoo_output *on = view ? view->output : cursor->fence;
		if (on && on->home) {
			wlr_box_closest_point(&on->box, lx, ly, &lx, &ly);
		} else {
			wlr_output_layout_closest_point(cursor->server->output_layout,
				on ? on->wlr_output : NULL, lx, ly, &lx, &ly);
		}
		cursor_hit_test(cursor, lx, ly, hit);
	}
}

/* Is it at a screen that shows a desktop which is closed to it? (Not one that is
 * a program's, or in a picture of somebody's own: those go elsewhere.) */
static bool turned_away(struct qoo_cursor *cursor) {
	struct qoo_output *output = qoo_cursor_output(cursor);
	return output && !cursor->guest && !qoo_cursor_roams(cursor) &&
		!qoo_desktop_open_to(output, output->desktop, cursor);
}

/* Its pointer does not leave this screen. (NULL: it goes anywhere. A screen that
 * goes is to be let go of here first: wlroots does not do that by itself.) */
void qoo_cursor_keep_on(struct qoo_cursor *cursor, struct qoo_output *output) {
	if (output && output->home) output = NULL; // (outside the monitor layout)
	if (cursor->kept_on != output) {
		cursor->kept_on = output;
		wlr_cursor_map_to_output(cursor->wlr_cursor, output ? output->wlr_output : NULL);
	}
}

/* Work out what is under the cursor and deliver enter/motion to it. (`over`: the button of
 * a title bar that it is on, if it is on one.) */
static void update_pointer(struct qoo_cursor *cursor, uint32_t time, struct qoo_hit *over) {
	struct qoo_server *server = cursor->server;
	if (cursor->guest) {
		qoo_guest_place(cursor);
	} else {
		qoo_notify_people(server, cursor);
	}
	bool live = qoo_cursor_live(cursor);
	struct qoo_shadow *view = live ? qoo_cursor_view(cursor) : NULL;
	qoo_cursor_keep_on(cursor, view ? view->output : cursor->fence);
	if (cursor->swipe.output && cursor->swipe.output != qoo_cursor_output(cursor)) {
		qoo_swipe_end(cursor, true);
	}
	if ((view != NULL) != cursor->in_view) {
		/* Onto a desktop that is out of sight, or back from one: its pointer
		 * is drawn where it is. */
		cursor->in_view = view != NULL;
		if (cursor->in_view) {
			wlr_cursor_unset_image(cursor->wlr_cursor);
		} else if (cursor->sprite) {
			wlr_scene_node_set_enabled(&cursor->sprite->node, false);
		}
		if (cursor->shape < 0) {
			cursor->shape = QOO_SHAPE_ARROW;
		}
		cursor_show_image(cursor);
	}
	bool away = !live && turned_away(cursor);
	if ((live || away) != cursor->shown) {
		cursor_set_shown(cursor, live || away);
	}
	cursor_update_tag(cursor);
	if (cursor->pick) {
		qoo_pick_move(cursor);
		if (cursor->pick) {
			return;
		}
	}
	if (cursor->launcher && cursor->launcher->pressed) {
		qoo_launcher_slide(cursor->launcher);
		return;
	}
	if (away) {
		qoo_panel_hover(cursor);
		qoo_cursor_set_shape(cursor, QOO_SHAPE_NOT_ALLOWED);
	}
	if (!live) {
		return;
	}
	if (!cursor->guest || cursor->own) {
		qoo_panel_hover(cursor);
	}
	struct qoo_cursor *in = qoo_visit_under(cursor);
	if (in) {
		qoo_visit_point(cursor, in, time);
		return;
	}
	if (!view && server->any_full_top && !cursor->guest) {
		qoo_covered_update(server); // (a pointer at the top edge shows the panel)
	}

	if (cursor->mode == QOO_MODE_TITLE) {
		double x, y;
		qoo_cursor_glass(cursor, &x, &y);
		if (fabs(x - cursor->press_x) >= 4 || fabs(y - cursor->press_y) >= 4) {
			cursor->title_click_toplevel = NULL;
			qoo_cursor_begin_interactive(cursor, cursor->grabbed, QOO_MODE_MOVE, 0);
		}
		return;
	} else if (cursor->mode == QOO_MODE_MOVE) {
		if (!cursor_follow_later(cursor)) {
			cursor->trails = false;
			cursor_process_move(cursor);
		}
		return;
	} else if (cursor->mode == QOO_MODE_RESIZE) {
		cursor_process_resize(cursor);
		return;
	} else if (cursor->mode == QOO_MODE_PAN) {
		qoo_plane_drag(cursor);
		return;
	} else if (cursor->mode == QOO_MODE_CONTROL) {
		/* (Off it again it does nothing, until it is back on it.) */
		if (!server->locked) {
			cursor_hit_test(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y, over);
		}
		if (!over->toplevel || over->toplevel->id != cursor->held_window ||
				over->control != cursor->held_control) {
			*over = (struct qoo_hit){0};
		}
		return;
	}

	struct wlr_surface *surface = NULL;
	double sx = 0, sy = 0;
	enum qoo_shape shape = QOO_SHAPE_ARROW; // where no app says otherwise
	bool dragging = carries(cursor);
	bool grabbing = cursor->grab_surface && cursor->buttons_down > 0 &&
		!dragging && !server->locked;
	if (grabbing && cursor->guest) {
		surface = cursor->grab_surface;
		qoo_guest_on(cursor, surface, cursor->grab_node, &sx, &sy);
	} else if (grabbing) {
		/* Implicit grab: a held button keeps talking to the pressed surface. */
		int lx, ly;
		wlr_scene_node_coords(cursor->grab_node, &lx, &ly);
		if (view) {
			lx -= view->dx; // (where it would be on its screen)
			ly -= view->dy;
		}
		surface = cursor->grab_surface;
		sx = cursor->wlr_cursor->x;
		sy = cursor->wlr_cursor->y;
		if (cursor->grab_plane) {
			qoo_plane_point(cursor, sx, sy, &sx, &sy);
		}
		sx -= lx;
		sy -= ly;
	} else if (!server->locked) {
		struct qoo_hit hit;
		(dragging ? cursor_hit_test : cursor_hit_near)(cursor, cursor->wlr_cursor->x,
			cursor->wlr_cursor->y, &hit);
		if (!view && !cursor->guest) {
			qoo_plane_map_motion(cursor);
		}
		if (hit.control && !dragging && cursor->buttons_down == 0 &&
				!frame_needs(cursor, &hit, BTN_LEFT)) {
			*over = hit;
		}
		if (hit.part == QOO_HIT_SURFACE) {
			surface = hit.surface;
			sx = hit.sx;
			sy = hit.sy;
		} else if (hit.part == QOO_HIT_BORDER) {
			shape = qoo_may(cursor, hit.toplevel, QOO_MOVE) ?
				qoo_shape_for_edges(hit.edges) : QOO_SHAPE_ARROW;
		} else if (hit.whole && qoo_may(cursor, hit.toplevel, QOO_MOVE)) {
			shape = QOO_SHAPE_MOVE;
		} else if (hit.part == QOO_HIT_BARRED || hit.whole) {
			shape = QOO_SHAPE_NOT_ALLOWED;
		} else if (hit.part == QOO_HIT_LAUNCHER && hit.launcher_owner == cursor) {
			/* (Over the shell or a title bar, the pointer belongs to no app.) */
			double gx, gy;
			qoo_cursor_glass(cursor, &gx, &gy);
			qoo_launcher_motion(cursor, gx, gy);
		} else if (hit.part == QOO_HIT_OVERVIEW) {
			qoo_overview_motion(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y);
		}
	}

	if (grabbing) {
		/* Both grabs measured from the visible buffer. Its offset within
		 * the surface is the margin clipped away by the scene. A fresh
		 * hit already includes that offset. */
		sx += cursor->grab_node->x;
		sy += cursor->grab_node->y;
	}

	/* In a widget everybody is by themselves, and in nobody's way. */
	struct qoo_toplevel *widget = dragging ? NULL : qoo_widget_of(surface);
	if (cursor->in != widget) {
		qoo_cursor_leave_cseat(cursor);
	}
	if (widget) {
		qoo_widget_motion(cursor, widget, sx, sy);
		return;
	}

	struct qoo_cseat *cs = qoo_cseat_for_surface(server, surface);
	if (dragging && !server->locked) {
		bool over = qoo_drag_motion(cursor, cs, surface, sx, sy, time);
		if (cs != cursor->pointer_cseat) {
			qoo_cursor_set_shape(cursor, over ? QOO_SHAPE_COPY : cs ? QOO_SHAPE_NOT_ALLOWED : shape);
			return;
		}
	}
	if (!cs) {
		if (cursor->pointer_cseat) {
			qoo_cursor_leave_cseat(cursor);
		}
		qoo_cursor_set_shape(cursor, shape);
		return;
	}

	if (cs->pointer_owner != cursor) {
		qoo_drag_busy(cs);
		struct qoo_cursor *other = cs->pointer_owner;
		if (other && other->buttons_down > 0) {
			/* Another cursor is mid-click or mid-drag in this app. An app
			 * only has one pointer, so wait until that cursor lets go. */
			if (cursor->pointer_cseat) {
				qoo_cursor_leave_cseat(cursor);
			}
			qoo_cursor_default_image(cursor);
			return;
		}
		qoo_cursor_leave_cseat(cursor);
		if (other) {
			other->pointer_cseat = NULL;
			other->nforwarded = 0;
			qoo_cursor_default_image(other);
			/* Force a fresh enter so the app re-sends its cursor image. */
			wlr_seat_pointer_notify_clear_focus(cs->seat);
		}
		cs->pointer_owner = cursor;
		cursor->pointer_cseat = cs;
		qoo_hands_point(cs, cursor);
		qoo_cursor_default_image(cursor);
		qoo_clip_others(cs, cursor);
		qoo_primary_near(cs, cursor, false);
	}

	wlr_seat_pointer_notify_enter(cs->seat, surface, sx, sy);
	wlr_seat_pointer_notify_motion(cs->seat, time, sx, sy);
}

void qoo_cursor_update_pointer(struct qoo_cursor *cursor, uint32_t time) {
	struct qoo_hit over = {0};
	update_pointer(cursor, time, &over);
	if (cursor->shape < 0 || cursor->quiet) {
		qoo_cursor_tag(cursor);
	}
	qoo_handoff_motion(cursor);
	qoo_frame_over(cursor, over.toplevel, over.control, cursor->mode == QOO_MODE_CONTROL);
}

/* A menu closes, and the hand that was in it keeps still (Escape, say). What is under the
 * pointer now is to hear that it is there: else the wheel turns nothing before the mouse moves,
 * and nothing lights up. Only for whoever was in the menu: another pointer that rests over the
 * same app has not come back to it by that. */
void qoo_cursor_menu_gone(struct qoo_server *server, struct wlr_surface *menu) {
	struct qoo_cseat *cs = qoo_cseat_for_surface(server, menu);
	struct wlr_surface *in = cs ? cs->seat->pointer_state.focused_surface : NULL;
	if (in && cs->pointer_owner && wlr_surface_get_root_surface(in) == menu) {
		qoo_cursor_update_pointer(cs->pointer_owner, qoo_now_msec());
	}
}

void qoo_cursor_begin_interactive(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel, enum qoo_cursor_mode mode,
		uint32_t edges) {
	if ((cursor->guest && !cursor->own) || !qoo_may(cursor, toplevel, QOO_MOVE)) {
		return; // (to use a window is not to move it)
	}
	/* One cursor per window at a time for move/resize. */
	struct qoo_cursor *other;
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (other != cursor && other->grabbed == toplevel) {
			return;
		}
	}
	if (toplevel->fullscreen) {
		return;
	}
	if (mode == QOO_MODE_TITLE && toplevel->tile != QOO_TILE_NONE) {
		/* A click on the title must not pull a tiled window free. */
		cursor->grabbed = toplevel;
		cursor->mode = mode;
		return;
	} else if (mode == QOO_MODE_TITLE) {
		mode = QOO_MODE_MOVE; // in hand at once: the desktop may be moved under it
	}
	double hold_x, hold_y, press_x, press_y; // (among the windows)
	qoo_cursor_glass(cursor, &hold_x, &hold_y);
	qoo_plane_point_for(cursor, toplevel, hold_x, hold_y, &hold_x, &hold_y);
	qoo_plane_point_for(cursor, toplevel, cursor->press_x, cursor->press_y, &press_x,
		&press_y);
	if (mode == QOO_MODE_MOVE) {
		/* Dragging a maximized or half-screen window pulls it free. */
		qoo_toplevel_float_for_drag(toplevel, cursor->mode == QOO_MODE_TITLE ? press_x : hold_x);
	} else if (toplevel->tile == QOO_TILE_MAXIMIZED) {
		return;
	} else if (toplevel->tile != QOO_TILE_NONE) {
		toplevel->tile = QOO_TILE_NONE; // resized by hand: floating from here on
		wlr_xdg_toplevel_set_tiled(toplevel->xdg_toplevel, 0);
	}
	cursor->grabbed = toplevel;
	cursor->mode = mode;
	toplevel->anchored = 0;
	struct wlr_box box;
	qoo_toplevel_frame_box(toplevel, &box);
	if (mode == QOO_MODE_MOVE) {
		/* An app that draws its own title bar asks for the move only once
		 * the pointer has travelled a little with the button held. The
		 * window is held by where it was pressed, not by where the pointer
		 * has got to since, so it does not trail behind by that much. */
		bool late = cursor->buttons_down > 0 &&
			(press_x != hold_x || press_y != hold_y) &&
			wlr_box_contains_point(&box, press_x, press_y);
		if (late) {
			hold_x = press_x;
			hold_y = press_y;
		}
		cursor->grab_x = hold_x - box.x;
		cursor->grab_y = hold_y - box.y;
		cursor->grab_box = box;
		struct wlr_box area;
		qoo_plane_area_for(cursor, toplevel, true, &area);
		cursor->grab_above = box.y < area.y;
		cursor->lifted = cursor->grab_above && !cursor->own && toplevel->output &&
			!toplevel->output->home && !qoo_plane_on(toplevel->output, toplevel->desktop) &&
			qoo_toplevel_move_top(toplevel, &area) < area.y;
		qoo_cursor_set_shape(cursor, QOO_SHAPE_GRABBING);
		if (late) {
			cursor_process_move(cursor); // (catch up with the pointer now)
		}
	} else {
		double border_x = box.x + ((edges & WLR_EDGE_RIGHT) ? box.width : 0);
		double border_y = box.y + ((edges & WLR_EDGE_BOTTOM) ? box.height : 0);
		cursor->grab_x = hold_x - border_x;
		cursor->grab_y = hold_y - border_y;
		cursor->grab_box = box;
		cursor->resize_edges = edges;
		qoo_cursor_set_shape(cursor, qoo_shape_for_edges(edges));
		wlr_xdg_toplevel_set_resizing(toplevel->xdg_toplevel, true);
	}
	/* The app stops seeing this pointer for the duration. */
	if (cursor->pointer_cseat && cursor->pointer_cseat->pointer_owner == cursor) {
		wlr_seat_pointer_notify_clear_focus(cursor->pointer_cseat->seat);
	}
	qoo_widget_leave(cursor);
	cursor_clear_grab(cursor);
}

void qoo_cursor_end_interactive(struct qoo_cursor *cursor) {
	cursor_catch_up(cursor);
	if (cursor->mode == QOO_MODE_RESIZE && cursor->grabbed) {
		wlr_xdg_toplevel_set_resizing(cursor->grabbed->xdg_toplevel, false);
	}
	struct qoo_toplevel *dropped =
		cursor->mode == QOO_MODE_MOVE ? cursor->grabbed : NULL;
	enum qoo_tile snap = cursor->snap;
	bool panned = cursor->mode == QOO_MODE_PAN;
	if (cursor->mode == QOO_MODE_MOVE) {
		/* (The hand opens now. What is under it may be an app that takes a
		 * while to say what it wants shown.) */
		qoo_cursor_set_shape(cursor, QOO_SHAPE_ARROW);
	}
	cursor->mode = QOO_MODE_PASSTHROUGH;
	cursor->grabbed = NULL;
	cursor->snap = QOO_TILE_NONE;
	qoo_ring_hide(cursor->snap_ring);
	qoo_own_snap(cursor, NULL);
	if (panned) {
		qoo_plane_let_go(cursor);
	}
	if (dropped && snap != QOO_TILE_NONE) {
		/* Let go against a screen edge. Where it was dropped is half off
		 * the screen, so what it goes back to later is the nearest place
		 * that is wholly on it. */
		struct wlr_box box, area;
		qoo_toplevel_frame_box(dropped, &box);
		if (dropped->output && dropped->output->home) {
			area = dropped->output->usable;
		} else {
			qoo_output_usable_box(cursor->server, cursor->wlr_cursor->x,
				cursor->wlr_cursor->y, &area);
		}
		if (area.width > 0) {
			if (box.x + box.width > area.x + area.width) {
				box.x = area.x + area.width - box.width;
			}
			if (box.y + box.height > area.y + area.height) {
				box.y = area.y + area.height - box.height;
			}
			if (box.x < area.x) box.x = area.x;
			if (box.y < area.y) box.y = area.y;
			wlr_scene_node_set_position(&dropped->tree->node, box.x, box.y);
		}
		qoo_toplevel_set_tile(dropped, snap);
	} else if (dropped && cursor->lifted) {
		qoo_toplevel_refit(dropped);
	}
}

/* A window is going away: drop every reference this cursor has to it. */
void qoo_cursor_forget_toplevel(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	if (cursor->grabbed == toplevel) {
		cursor->grabbed = NULL; // nothing left to drop
		qoo_cursor_end_interactive(cursor);
	}
	if (cursor->focus != toplevel) {
		return;
	}
	/* Fall back to the topmost window on the same screen that nobody else
	 * is using. (One they do not see would have their keys unseen.) */
	bool lost = false;
	struct qoo_toplevel *next = cursor->own ? qoo_own_after(cursor, toplevel, &lost) : NULL,
		*order[wl_list_length(&cursor->server->toplevels) + 1];
	int n = next ? 0 : qoo_toplevels_in_order(cursor->server, order);
	/* (A guest's keys go where they have clicked, and nowhere else.) */
	for (int i = 0; i < n; i++) {
		struct qoo_toplevel *candidate = order[i];
		if (!candidate->widget && (!cursor->guest || cursor->own) && candidate != toplevel && qoo_toplevel_visible(candidate) &&
				candidate->output == toplevel->output &&
				qoo_toplevel_in_reach(candidate, cursor) &&
				qoo_plane_in_view(cursor, candidate) &&
				qoo_toplevel_focus_count(candidate) == 0) {
			next = candidate;
			break;
		}
	}
	cursor->focus = NULL;
	cursor->focus_gen++;
	cursor->focus_seq = ++cursor->server->seq;
	if (toplevel->mapped) {
		qoo_toplevel_refresh_focus(toplevel); // (it is only somewhere else)
	}
	qoo_cseat_drop_keys(toplevel->cseat, cursor);
	qoo_cseat_sync_keyboard(toplevel->cseat, -1);
	if (next) {
		/* Not raised: losing a window must not rearrange anyone's screen. */
		qoo_cursor_set_focus_quiet(cursor, next);
	}
	if (lost) {
		qoo_own_lost(cursor);
	}
}

static uint32_t edges_for_quadrant(struct qoo_cursor *cursor,
		struct qoo_toplevel *toplevel) {
	struct wlr_box box;
	double lx, ly;
	qoo_cursor_glass(cursor, &lx, &ly);
	qoo_plane_point(cursor, lx, ly, &lx, &ly);
	qoo_toplevel_frame_box(toplevel, &box);
	uint32_t edges = 0;
	edges |= lx < box.x + box.width / 2.0 ? WLR_EDGE_LEFT : WLR_EDGE_RIGHT;
	edges |= ly < box.y + box.height / 2.0 ? WLR_EDGE_TOP : WLR_EDGE_BOTTOM;
	return edges;
}

/* Is that the desktop itself? (A picture that some program shows behind the
 * windows counts as that.) */
static bool cursor_on_bare(const struct qoo_hit *hit) {
	return hit->part == QOO_HIT_NONE || (hit->layer &&
		hit->layer->layer_surface->current.layer ==
			ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND);
}

/* A click elsewhere dismisses menus this cursor opened in another app. */
static void cursor_dismiss_popups(struct qoo_cursor *cursor,
		struct qoo_cseat *target, uint32_t time, uint32_t button) {
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &cursor->server->cseats, link) {
		if (cs == target || !wlr_seat_pointer_has_grab(cs->seat) || cs->seat->drag) {
			continue;
		}
		if (cs->keyboard_owner != cursor && cs->pointer_owner != cursor) {
			continue;
		}
		wlr_seat_pointer_notify_clear_focus(cs->seat);
		wlr_seat_pointer_notify_button(cs->seat, time, button,
			WL_POINTER_BUTTON_STATE_PRESSED);
		wlr_seat_pointer_notify_button(cs->seat, time, button,
			WL_POINTER_BUTTON_STATE_RELEASED);
	}
}

/* It is this cursor's hands that the app is in: what is pasted there by a press
 * is what this one has copied, whoever has typed there meanwhile. */
static void hands_on(struct qoo_cursor *cursor, struct qoo_cseat *cs) {
	if (cs->keyboard_owner != cursor && qoo_cursor_typing_target(cursor, NULL) == cs) {
		cursor->focus_seq = ++cursor->server->seq;
		qoo_cseat_sync_keyboard(cs, -1);
	}
}

/* A click on app content: make sure this cursor is the one driving the
 * app's pointer, then pass the press through. */
static void cursor_forward_press(struct qoo_cursor *cursor, struct qoo_hit *hit,
		struct qoo_cseat *target, uint32_t time, uint32_t button) {
	qoo_cursor_update_pointer(cursor, time);
	struct qoo_cseat *cs = cursor->pointer_cseat;
	if (cursor->in ? cursor->in != hit->toplevel :
			!cs || cs->pointer_owner != cursor || cs != target) {
		return;
	}
	if (cursor->buttons_down == 1 && hit->node) {
		cursor_clear_grab(cursor);
		cursor->grab_surface = hit->surface;
		cursor->grab_node = hit->node;
		cursor->grab_plane = hit->toplevel && qoo_toplevel_on_plane(hit->toplevel);
		cursor->grab_node_destroy.notify = cursor_handle_grab_node_destroy;
		wl_signal_add(&hit->node->events.destroy, &cursor->grab_node_destroy);
	}
	if (cursor->nforwarded < QOO_MAX_FORWARDED_BUTTONS) {
		cursor->forwarded[cursor->nforwarded++] = button;
		if (cursor->in) {
			qoo_widget_button(cursor, time, button, true);
			return;
		}
		qoo_exit_input(hit->toplevel, cursor);
		qoo_typing_pressed(cursor, hit);
		cs->pressed_at = qoo_now_msec();
		qoo_cseat_acted(cs, cursor);
		qoo_cseat_by(cs, cursor);
		hands_on(cursor, cs);
		if (button == BTN_MIDDLE && hit->toplevel && hit->toplevel == cursor->focus) {
			qoo_primary_paste(cs, cursor);
		}
		uint32_t before = wl_display_get_serial(cs->server->display);
		wlr_seat_pointer_notify_button(cs->seat, time, button,
			WL_POINTER_BUTTON_STATE_PRESSED);
		qoo_cseat_told(cs, cursor, before, QOO_COPY_POSSIBLE); // e.g. a menu item
	}
}

/* A guest's press: it is for what they point at, or for nothing at all. */
static void cursor_guest_press(struct qoo_cursor *cursor, uint32_t time,
		uint32_t button) {
	struct qoo_hit hit;
	cursor_hit_test(cursor, 0, 0, &hit);
	struct qoo_cseat *target = hit.part == QOO_HIT_SURFACE ?
		qoo_cseat_for_surface(cursor->server, hit.surface) : NULL;
	cursor_dismiss_popups(cursor, target, time, button);
	if (!target || !hit.toplevel) {
		return;
	}
	focus_put(cursor, hit.toplevel);
	if (cursor->focus == hit.toplevel) {
		cursor_forward_press(cursor, &hit, target, time, button);
	}
}

/* Let go of every button this cursor holds (it is being stopped, or is somewhere else
 * from now on). What it carries goes nowhere: that was not for this to say. */
void qoo_cursor_release_buttons(struct qoo_cursor *cursor) {
	uint32_t now = qoo_now_msec();
	if (cursor->launcher) cursor->launcher->pressed = false;
	qoo_visit_let_go(cursor);
	cursor->held_whole = 0; // (nor is there anything to be said of it)
	qoo_overview_let_go(cursor);
	if (carries(cursor)) {
		qoo_cursor_leave_cseat(cursor);
	}
	while (cursor->nforwarded > 0) {
		qoo_cursor_button(cursor, now, cursor->forwarded[0],
			WL_POINTER_BUTTON_STATE_RELEASED);
	}
	if (cursor->buttons_down > 0) {
		cursor->buttons_down = 0;
		qoo_cursor_end_interactive(cursor);
		cursor_clear_grab(cursor);
		qoo_own_pressed(cursor, false);
		qoo_cursor_update_pointer(cursor, now);
	}
}

/* The same, but what was pressed does not become a click: for a cursor that is
 * being stopped. */
void qoo_cursor_drop_buttons(struct qoo_cursor *cursor) {
	if (cursor->nforwarded > 0) {
		qoo_cursor_leave_cseat(cursor);
	}
	qoo_cursor_release_buttons(cursor);
}

/* On an infinite desktop there is no screen to fill. (What was filled before it
 * was one can be let go of.) */
static bool fills_nothing(struct qoo_toplevel *toplevel) {
	return qoo_toplevel_on_plane(toplevel) && toplevel->tile == QOO_TILE_NONE;
}

/* One of the buttons of a title bar does what it is for when it is let go of, on it. */
static void control_release(struct qoo_cursor *cursor, uint32_t window,
		enum qoo_control control, double x, double y) {
	struct qoo_hit hit;
	if (cursor->server->locked || !qoo_cursor_live(cursor)) {
		return;
	}
	cursor_hit_test(cursor, x, y, &hit);
	if (!hit.toplevel || hit.toplevel->id != window || hit.control != control ||
			frame_needs(cursor, &hit, BTN_LEFT)) {
		return;
	}
	if (control == QOO_CONTROL_CLOSE) {
		qoo_toplevel_close(hit.toplevel, cursor);
	} else if (control == QOO_CONTROL_MAXIMIZE) {
		qoo_toplevel_toggle_maximize(hit.toplevel);
	} else if (control == QOO_CONTROL_MINIMIZE) {
		qoo_toplevel_set_minimized(hit.toplevel, true);
	} else if (control == QOO_CONTROL_HANDOFF) {
		/* (Whoever may was heard before this: see cursor_handle_button.) */
		if (!qoo_cursor_at_machine(cursor) || !qoo_device_of_window(cursor->last_pointer)) {
			qoo_panel_refused_handoff(cursor, hit.toplevel);
		}
	}
}

static void launcher_release(struct qoo_cursor *cursor, uint32_t button, double x, double y) {
	struct qoo_launcher *launcher = cursor->launcher;
	launcher->pressed = false;
	if (launcher->sliding || button != BTN_LEFT || cursor->server->locked ||
			(!qoo_cursor_live(cursor) && !turned_away(cursor)) ||
			fabs(x - cursor->press_x) >= 6 || fabs(y - cursor->press_y) >= 6) {
		return;
	}
	struct qoo_hit hit;
	cursor_hit_test(cursor, x, y, &hit);
	if (hit.part == QOO_HIT_LAUNCHER && hit.launcher_owner == cursor) {
		qoo_launcher_click(cursor, cursor->press_x, cursor->press_y);
	}
}

void qoo_cursor_button(struct qoo_cursor *cursor, uint32_t time,
		uint32_t button, enum wl_pointer_button_state state) {
	struct qoo_server *server = cursor->server;
	qoo_handoff_disturb(cursor);
	cursor->pointer_seq = ++server->seq;
	qoo_active(cursor);
	if (cursor->pick && qoo_pick_button(cursor, button,
			state != WL_POINTER_BUTTON_STATE_RELEASED)) {
		return;
	}
	struct qoo_cursor *whose = cursor->guest ? cursor :
		qoo_visit_button(cursor, state != WL_POINTER_BUTTON_STATE_RELEASED, time);
	if (whose != cursor) {
		if (whose) {
			qoo_cursor_button(whose, time, button, state);
		}
		return;
	}

	if (state == WL_POINTER_BUTTON_STATE_RELEASED) {
		if (cursor->buttons_down > 0) {
			cursor->buttons_down--;
		}
		for (int i = 0; i < cursor->nforwarded; i++) {
			if (cursor->forwarded[i] != button) {
				continue;
			}
			cursor->forwarded[i] = cursor->forwarded[--cursor->nforwarded];
			struct qoo_cseat *cs = cursor->pointer_cseat;
			if (cursor->in) {
				qoo_widget_button(cursor, time, button, false);
			} else if (cs && cs->pointer_owner == cursor) {
				qoo_cseat_acted(cs, cursor);
				qoo_cseat_by(cs, cursor);
				hands_on(cursor, cs);
				if (cs->seat->drag) {
					struct qoo_hit hit = {0};
					if (!server->locked && qoo_cursor_live(cursor)) {
						cursor_hit_test(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y, &hit);
					}
					qoo_drag_release(cursor, &hit, time, button);
					break;
				}
				uint32_t before = wl_display_get_serial(cs->server->display);
				wlr_seat_pointer_notify_button(cs->seat, time, button, state);
				qoo_cseat_told(cs, cursor, before, QOO_COPY_RELEASE);
			}
			break;
		}
		if (cursor->buttons_down == 0) {
			struct qoo_toplevel *whole = qoo_toplevel_by_id(server, cursor->held_whole);
			cursor->held_whole = 0;
			double x, y;
			qoo_cursor_glass(cursor, &x, &y);
			if (cursor->launcher && cursor->launcher->pressed) {
				launcher_release(cursor, button, x, y);
			}
			if (whole && fabs(x - cursor->press_x) < 6 && fabs(y - cursor->press_y) < 6) {
				qoo_panel_refused(cursor, whole, QOO_USE); // (it was to click in it)
			}
			enum qoo_control held = cursor->mode == QOO_MODE_CONTROL ? cursor->held_control :
				QOO_CONTROL_NONE;
			qoo_cursor_end_interactive(cursor);
			if (held) {
				control_release(cursor, cursor->held_window, held, x, y);
			}
			cursor_clear_grab(cursor);
			qoo_overview_release(cursor);
			qoo_own_pressed(cursor, false);
			qoo_cursor_update_pointer(cursor, time);
		}
		return;
	}

	qoo_cursor_arrive(cursor);
	if (!qoo_cursor_live(cursor) && !turned_away(cursor)) {
		return; // not on the desktop that is showing: nothing there is its to press
	}
	qoo_audience_input(cursor);
	if (cursor->buttons_down++ == 0) {
		qoo_cursor_glass(cursor, &cursor->press_x, &cursor->press_y);
		qoo_own_pressed(cursor, true);
	} else if (cursor->launcher && cursor->launcher->pressed) {
		cursor->launcher->pressed = false;
		return;
	}
	if (cursor->mode != QOO_MODE_PASSTHROUGH || carries(cursor)) {
		return; // (that is to be let go of first)
	}

	if (server->locked) {
		return; // the lock screen takes no clicks
	}
	if (cursor->guest && !cursor->own) {
		cursor_guest_press(cursor, time, button);
		return;
	}
	if (qoo_sheet_settles(cursor)) {
		return;
	}
	double lx, ly;
	qoo_cursor_glass(cursor, &lx, &ly);
	struct qoo_hit hit;
	(button == BTN_LEFT ? cursor_hit_near : cursor_hit_test)(cursor, lx, ly, &hit);
	/* The shell first: launchers, notifications, the panel. */
	if (hit.part == QOO_HIT_LAUNCHER) {
		if (hit.launcher_owner == cursor && button == BTN_LEFT && cursor->buttons_down == 1) {
			struct qoo_launcher *launcher = cursor->launcher;
			uint32_t hand = qoo_hand(cursor);
			launcher->by_hand = launcher->by_hand && hand;
			launcher->pressed_by = launcher->went < QOO_LAUNCHER_AIMED ? 0 : hand;
			launcher->pressed = true;
			launcher->sliding = false;
			launcher->slide_y = ly;
		}
		return; // someone else's launcher is theirs alone
	}
	if (turned_away(cursor)) {
		/* What is showing is closed to them. They can turn to another.
		 * (The bar may have the others in a list.) */
		if (cursor->launcher) {
			qoo_launcher_close(cursor);
		} else if (hit.part == QOO_HIT_PANEL) {
			qoo_panel_click(cursor, button, lx, ly);
		}
		return;
	}
	if (hit.part == QOO_HIT_EXIT) {
		if (button == BTN_LEFT && cursor->buttons_down == 1) {
			qoo_exit_note_press(cursor, lx, ly);
		}
		return;
	}
	if (hit.part == QOO_HIT_TOAST) {
		/* (Even with a launcher of its own open: the question whether to lend
		 * a cursor comes up while Settings is, and the answer must count.) */
		if (cursor->own) {
			qoo_banner_press(cursor, hit.toast_id, button);
		} else {
			qoo_notify_click(cursor, hit.toast_id, button, lx, ly);
		}
		return;
	}
	if (cursor->launcher) {
		qoo_sheet_leave(cursor);
		qoo_qooers_leave(cursor);
		qoo_launcher_close(cursor); // a click elsewhere dismisses mine
		return;
	}
	struct qoo_cseat *target = hit.part == QOO_HIT_SURFACE ?
		qoo_cseat_for_surface(server, hit.surface) : NULL;
	cursor_dismiss_popups(cursor, target, time, button);
	if (hit.part == QOO_HIT_PANEL) {
		qoo_panel_click(cursor, button, lx, ly);
		return;
	}
	if (hit.part == QOO_HIT_OVERVIEW) {
		qoo_overview_press(cursor, button, lx, ly);
		return;
	}
	if (hit.part == QOO_HIT_MAP) {
		qoo_plane_map_press(cursor, button);
		return;
	}
	if (hit.part == QOO_HIT_BARRED) {
		qoo_panel_refused(cursor, hit.barred, QOO_USE);
		return;
	}
	uint32_t mods = qoo_cursor_mods(cursor);
	if (button == BTN_MIDDLE && qoo_plane_movable(cursor) &&
			(cursor_on_bare(&hit) || (hit.toplevel && (mods & server->mod)))) {
		qoo_plane_grab(cursor);
		return;
	}
	qoo_widget_past(cursor, hit.toplevel);

	if (hit.layer && !(cursor_on_bare(&hit) && qoo_plane_movable(cursor))) {
		/* Another program's bar, launcher or notification. It may take
		 * this cursor's keyboard if it asked for one. */
		if (hit.layer->layer_surface->current.keyboard_interactive !=
				ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_NONE) {
			qoo_cursor_set_layer_focus(cursor, hit.layer);
		}
		cursor_forward_press(cursor, &hit, target, time, button);
		return;
	}
	if (cursor->layer_focus &&
			cursor->layer_focus->layer_surface->current.keyboard_interactive !=
			ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_EXCLUSIVE) {
		qoo_cursor_set_layer_focus(cursor, NULL); // clicked away from it
	}

	/* The second click of a double-click lands where the first one did. */
	bool same_spot = fabs(lx - cursor->click_x) < 6 && fabs(ly - cursor->click_y) < 6;
	cursor->click_x = lx;
	cursor->click_y = ly;

	if (!hit.toplevel) {
		/* Double-click on the empty desktop: a terminal for this cursor.
		 * (A mouse-only way in, for when shortcuts are out of reach.) */
		if (button == BTN_LEFT && cursor->desktop_click_time != 0 && same_spot &&
				time - cursor->desktop_click_time < 400 && qoo_may_open(cursor)) {
			cursor->desktop_click_time = 0;
			qoo_reopen_terminal(cursor);
		} else if (button == BTN_LEFT) {
			cursor->desktop_click_time = time ? time : 1;
			qoo_plane_grab(cursor); // (an infinite one is moved about by this)
		} else if (button == BTN_RIGHT) {
			qoo_launcher_open(cursor);
		}
		return;
	}
	cursor->desktop_click_time = 0;
	/* Clicking a window focuses it for this cursor, and only this cursor. */
	cursor_take(cursor, hit.toplevel);
	/* (While an app waits for an answer, that is where a click in its window leads. Its
	 * frame is qoo's, and goes on as ever; so does a menu.) */
	struct qoo_toplevel *asks = hit.part == QOO_HIT_SURFACE && !(mods & server->mod) &&
		wlr_surface_get_root_surface(hit.surface) == hit.toplevel->xdg_toplevel->base->surface ?
		qoo_toplevel_asks(hit.toplevel, cursor) : NULL;
	if (asks) {
		qoo_cursor_set_focus(cursor, asks);
		return;
	}
	enum qoo_level what = hit.part == QOO_HIT_SURFACE ? QOO_UNSAID :
		frame_needs(cursor, &hit, button);
	cursor->held_whole = hit.whole && button == BTN_LEFT ? hit.toplevel->id : 0;
	if (what) { // (what its frame does is not theirs to do)
		if (button == BTN_LEFT && !hit.whole) {
			qoo_panel_refused(cursor, hit.toplevel, what);
		}
		return;
	}

	if (mods & server->mod) {
		if (button == BTN_LEFT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_MOVE, 0);
		} else if (button == BTN_RIGHT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_RESIZE,
				edges_for_quadrant(cursor, hit.toplevel));
		}
		return;
	}
	if (hit.part == QOO_HIT_TITLEBAR) {
		if (button == BTN_RIGHT && hit.control == QOO_CONTROL_NONE) {
			qoo_menu_window(cursor, hit.toplevel);
		}
		if (button != BTN_LEFT) {
			return;
		}
		bool again = cursor->title_click_toplevel == hit.toplevel && same_spot && !hit.whole &&
			time - cursor->title_click_time < 400;
		cursor->title_click_toplevel = again || hit.whole ? NULL : hit.toplevel;
		cursor->title_click_time = time;
		if (hit.control) {
			cursor->title_click_toplevel = NULL;
			cursor->mode = QOO_MODE_CONTROL;
			cursor->held_window = hit.toplevel->id;
			cursor->held_control = hit.control;
			qoo_frame_over(cursor, hit.toplevel, hit.control, true);
		} else if (again && !fills_nothing(hit.toplevel)) {
			qoo_toplevel_toggle_maximize(hit.toplevel); // by a double-click
		} else {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_TITLE, 0);
		}
		return;
	}
	if (hit.part == QOO_HIT_BORDER) {
		if (button == BTN_LEFT) {
			qoo_cursor_begin_interactive(cursor, hit.toplevel, QOO_MODE_RESIZE,
				hit.edges);
		}
		return;
	}

	cursor_forward_press(cursor, &hit, target, time, button);
}

static void cursor_scroll_app(struct qoo_cursor *cursor, uint32_t time,
		enum wl_pointer_axis orientation, double delta, int32_t delta_discrete,
		enum wl_pointer_axis_source source,
		enum wl_pointer_axis_relative_direction direction) {
	struct qoo_cseat *cs = cursor->pointer_cseat;
	qoo_widget_scroll(cursor, orientation, delta);
	if (cs && cs->pointer_owner == cursor) {
		/* A scroll redraws the page too. Wait for the next key before
		 * following its changes as typing again. */
		if (delta && cursor->focus && cursor->focus->cseat == cs &&
				qoo_own_near(cursor) == cursor->focus->id) {
			cursor->typing.at = 0;
		}
		qoo_hands_point(cs, cursor);
		struct wlr_seat_pointer_state *state = &cs->seat->pointer_state;
		if (state->sent_axis_source && state->cached_axis_source != source) {
			/* (Two kinds of wheel in one go. A program can say that, and
			 * wlroots takes it for a mistake of ours, and ends qoo.) */
			wlr_seat_pointer_notify_frame(cs->seat);
		}
		wlr_seat_pointer_notify_axis(cs->seat, time, orientation, delta,
			delta_discrete, source, direction);
	}
}

void qoo_cursor_axis(struct qoo_cursor *cursor, uint32_t time,
		enum wl_pointer_axis orientation, double delta, int32_t delta_discrete,
		enum wl_pointer_axis_source source,
		enum wl_pointer_axis_relative_direction direction) {
	qoo_cursor_arrive(cursor);
	qoo_handoff_disturb(cursor);
	cursor->pointer_seq = ++cursor->server->seq;
	qoo_active(cursor);
	if (cursor->launcher && !qoo_hand(cursor)) {
		cursor->launcher->went = 0;
	}
	if (cursor->pick) {
		return;
	}
	struct qoo_cursor *in = qoo_visit_under(cursor);
	if (in) {
		qoo_visit_point(cursor, in, time);
		if (qoo_visit_driver(in) == cursor) {
			qoo_cursor_axis(in, time, orientation, delta, delta_discrete, source, direction);
		}
		return;
	}
	/* (Before a desktop that is closed to them there is only the list of the
	 * others, if it is open: see the clicks.) */
	bool live = qoo_cursor_live(cursor);
	if (cursor->server->locked || (!live && !(cursor->launcher && turned_away(cursor)))) {
		return;
	}
	if (cursor->guest && !cursor->own) {
		cursor_scroll_app(cursor, time, orientation, delta, delta_discrete, source,
			direction);
		return;
	}
	struct qoo_hit hit;
	cursor_hit_test(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y, &hit);
	if (hit.part == QOO_HIT_EXIT) return;
	struct qoo_cursor *owner = cursor->own ? hit.launcher_owner :
		qoo_launcher_at(cursor->server, qoo_cursor_view(cursor),
		cursor->wlr_cursor->x, cursor->wlr_cursor->y);
	if (owner) {
		if (owner == cursor && orientation == WL_POINTER_AXIS_VERTICAL_SCROLL) {
			/* A wheel gives a click at a time (15), a touchpad a great many
			 * small amounts, and 0 when the fingers lift. */
			if (delta == 0 || (delta > 0) != (cursor->scrolled > 0)) {
				cursor->scrolled = 0;
			}
			cursor->scrolled += delta;
			int rows = (int)(fmax(-1000, fmin(1000, cursor->scrolled / 15)));
			cursor->scrolled -= rows * 15.0;
			if (rows != 0) {
				qoo_launcher_scroll(cursor, rows);
			}
		}
		return;
	}
	if (!live) {
		return;
	}
	if (hit.part == QOO_HIT_PANEL && orientation == WL_POINTER_AXIS_VERTICAL_SCROLL &&
			qoo_panel_scroll(cursor, delta)) {
		return;
	}
	if (qoo_overview_at(cursor)) {
		if (hit.part == QOO_HIT_OVERVIEW) {
			qoo_overview_scroll(cursor, delta);
			return;
		}
	}
	if (qoo_plane_movable(cursor)) {
		uint32_t mods = qoo_cursor_mods(cursor);
		if (hit.part != QOO_HIT_PANEL && hit.part != QOO_HIT_TOAST &&
				qoo_plane_scroll(cursor, orientation, delta,
				source == WL_POINTER_AXIS_SOURCE_WHEEL || delta_discrete != 0, mods,
				cursor_on_bare(&hit) || qoo_widget_still(hit.toplevel))) {
			return;
		}
	}
	cursor_scroll_app(cursor, time, orientation, delta, delta_discrete, source,
		direction);
}

void qoo_cursor_frame(struct qoo_cursor *cursor) {
	struct qoo_cursor *in = qoo_visit_under(cursor);
	struct qoo_cseat *cs = (in ? in : cursor)->pointer_cseat;
	if (cs && cs->pointer_owner == (in ? in : cursor)) {
		wlr_seat_pointer_notify_frame(cs->seat);
	}
}

/* Absolute move, used by the control socket. */
void qoo_cursor_warp(struct qoo_cursor *cursor, double lx, double ly,
		uint32_t time) {
	if (!isfinite(lx) || !isfinite(ly)) {
		return;
	}
	cursor->pointer_seq = ++cursor->server->seq;
	qoo_active(cursor);
	cursor->by_hand = 0; // (it is not where the hand is: see hwcursor.c)
	if (cursor->own) { // (a place in their picture, and they go there in it)
		int width = 1, height = 1;
		qoo_audience_size(cursor->server, cursor->guest, &width, &height);
		cursor->guest_x = fmax(0, fmin(width - 1, lx));
		cursor->guest_y = fmax(0, fmin(height - 1, ly));
	} else if (cursor->fence && cursor->fence->home) {
		/* An agent here points only into the shadow. A warp through
		 * wlroots would keep its coordinates on a physical monitor. */
		wlr_box_closest_point(&cursor->fence->box, lx, ly,
			&cursor->wlr_cursor->x, &cursor->wlr_cursor->y);
	} else {
		wlr_cursor_warp_closest(cursor->wlr_cursor, NULL, lx, ly);
		qoo_sleep_schedule(qoo_cursor_output(cursor));
	}
	qoo_cursor_arrive(cursor);
	qoo_cursor_update_pointer(cursor, time);
	qoo_cursor_frame(cursor);
}

/* ---- events from real / virtual pointer devices ------------------------ */

static void cursor_note_device(struct qoo_cursor *cursor,
		struct wlr_pointer *pointer) {
	cursor->pointer_seq = ++cursor->server->seq;
	qoo_active(cursor);
	if (pointer && pointer->base.data) {
		cursor->last_pointer = pointer->base.data;
		qoo_hw_by_hand(cursor, cursor->last_pointer);
	}
}

static void cursor_handle_motion(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, motion);
	struct wlr_pointer_motion_event *event = data;
	struct qoo_server *server = cursor->server;
	server->acting = event->pointer->base.data;
	cursor_note_device(cursor, event->pointer);
	qoo_pointer_activity(event->pointer, NULL);
	qoo_trying_mouse(event->pointer->base.data, 0);
	wlr_cursor_move(cursor->wlr_cursor, &event->pointer->base, event->delta_x,
		event->delta_y);
	qoo_cursor_arrive(cursor);
	cursor->by_mouse = true;
	qoo_cursor_update_pointer(cursor, event->time_msec);
	cursor->by_mouse = false;
	qoo_launcher_went(cursor, hypot(event->delta_x, event->delta_y));
	qoo_reopen_ask(cursor);
	server->acting = NULL;
}

static void cursor_handle_motion_absolute(struct wl_listener *listener,
		void *data) {
	struct qoo_cursor *cursor =
		wl_container_of(listener, cursor, motion_absolute);
	struct wlr_pointer_motion_absolute_event *event = data;
	struct qoo_server *server = cursor->server;
	server->acting = event->pointer->base.data;
	cursor_note_device(cursor, event->pointer);
	qoo_pointer_activity(event->pointer, NULL);
	qoo_device_absolute(event->pointer->base.data);
	qoo_trying_mouse(event->pointer->base.data, 0);
	wlr_cursor_warp_absolute(cursor->wlr_cursor, &event->pointer->base,
		event->x, event->y);
	qoo_cursor_arrive(cursor);
	cursor->by_mouse = true;
	qoo_cursor_update_pointer(cursor, event->time_msec);
	cursor->by_mouse = false;
	qoo_launcher_went(cursor, QOO_LAUNCHER_AIMED);
	qoo_reopen_ask(cursor);
	server->acting = NULL;
}

static void cursor_handle_button(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, button);
	struct wlr_pointer_button_event *event = data;
	struct qoo_server *server = cursor->server;
	server->acting = event->pointer->base.data;
	cursor_note_device(cursor, event->pointer);
	if (!qoo_pointer_activity(event->pointer, event) &&
			!qoo_handoff_button(cursor, event->pointer->base.data, event->button,
				event->state == WL_POINTER_BUTTON_STATE_PRESSED)) {
		qoo_cursor_button(cursor, event->time_msec, event->button, event->state);
	}
	server->acting = NULL;
}

static void cursor_handle_axis(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, axis);
	struct wlr_pointer_axis_event *event = data;
	if (qoo_pointer_activity(event->pointer, NULL)) {
		return;
	}
	struct qoo_server *server = cursor->server;
	double far = qoo_mouse_scroll(event->pointer); // (mice.c)
	server->acting = event->pointer->base.data;
	qoo_cursor_axis(cursor, event->time_msec, event->orientation, event->delta * far,
		(int32_t)lround(event->delta_discrete * far), event->source, event->relative_direction);
	server->acting = NULL;
}

static void cursor_handle_frame(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, frame);
	qoo_cursor_frame(cursor);
}

static void cursor_handle_swipe_begin(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, swipe_begin);
	struct wlr_pointer_swipe_begin_event *event = data;
	cursor_note_device(cursor, event->pointer);
	if (qoo_pointer_activity(event->pointer, NULL)) {
		return;
	}
	qoo_handoff_disturb(cursor);
	qoo_cursor_arrive(cursor);
	qoo_swipe_begin(cursor, event->fingers);
}

static void cursor_handle_swipe_update(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, swipe_update);
	struct wlr_pointer_swipe_update_event *event = data;
	qoo_pointer_activity(event->pointer, NULL);
	qoo_swipe_update(cursor, event->dx, event->dy);
}

static void cursor_handle_swipe_end(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, swipe_end);
	struct wlr_pointer_swipe_end_event *event = data;
	qoo_swipe_end(cursor, event->cancelled);
}

static void cursor_handle_pinch_begin(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, pinch_begin);
	struct wlr_pointer_pinch_begin_event *event = data;
	cursor_note_device(cursor, event->pointer);
	if (qoo_pointer_activity(event->pointer, NULL)) {
		return;
	}
	qoo_handoff_disturb(cursor);
	qoo_cursor_arrive(cursor);
	qoo_plane_pinch(cursor, 'b', 1, 0, 0);
}

static void cursor_handle_pinch_update(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, pinch_update);
	struct wlr_pointer_pinch_update_event *event = data;
	qoo_pointer_activity(event->pointer, NULL);
	qoo_plane_pinch(cursor, 'u', event->scale, event->dx, event->dy);
}

static void cursor_handle_pinch_end(struct wl_listener *listener, void *data) {
	struct qoo_cursor *cursor = wl_container_of(listener, cursor, pinch_end);
	qoo_plane_pinch(cursor, 'e', 1, 0, 0);
}

/* ---- lifecycle --------------------------------------------------------- */

/* The colour that the n-th of them has, from 1. */
void qoo_cursor_palette(uint32_t n, float color[4]) {
	const float *rgb = palette[(n - 1) % (sizeof(palette) / sizeof(palette[0]))];
	memcpy(color, rgb, 3 * sizeof(*color));
	color[3] = 1.0f;
}

/* (`who` it is for; NULL: whoever comes to the main screen next.) */
struct qoo_cursor *qoo_cursor_create(struct qoo_server *server,
		struct qoo_person *who, const char *name, bool persistent) {
	struct qoo_cursor *cursor = calloc(1, sizeof(*cursor));
	cursor->server = server;
	cursor->persistent = persistent;
	cursor->shown = true;
	cursor->hover_kind = -1;

	/* Lowest free id, so ids (and colours) stay small and stable. */
	uint32_t id = 1;
	while (qoo_cursor_by_id(server, id)) {
		id++;
	}
	cursor->id = id;
	cursor->serial = ++server->cursors_made;
	if (name && name[0]) {
		qoo_text_copy(cursor->name, sizeof(cursor->name), name);
	} else {
		snprintf(cursor->name, sizeof(cursor->name), "%u", id);
	}
	qoo_cursor_palette(id, cursor->color);
	/* What this one was called and coloured last time, if it was changed. */
	char key[32];
	snprintf(key, sizeof(key), "qooer.%u", id);
	const char *saved = who && !who->agent ? NULL : qoo_setting_get(server, key);
	if (saved) {
		const char *bar = strchr(saved, '|');
		unsigned r, g, b;
		if (bar && sscanf(bar + 1, "#%2x%2x%2x", &r, &g, &b) == 3) {
			cursor->color[0] = r / 255.0f;
			cursor->color[1] = g / 255.0f;
			cursor->color[2] = b / 255.0f;
		}
		size_t len = bar ? (size_t)(bar - saved) : strlen(saved);
		if (!(name && name[0]) && len > 0 && len < sizeof(cursor->name)) {
			memcpy(cursor->name, saved, len);
			cursor->name[len] = '\0';
		}
	}
	cursor->who = who ? who : qoo_person_at(server, id);
	if (who && (who->stays || qoo_person_cursor(who))) {
		memcpy(cursor->color, who->color, sizeof(cursor->color)); // (theirs already)
	} else {
		qoo_person_like(cursor->who, who ? NULL : cursor->name, cursor->color);
	}

	cursor->wlr_cursor = wlr_cursor_create();
	wlr_cursor_attach_output_layout(cursor->wlr_cursor, server->output_layout);
	cursor->motion.notify = cursor_handle_motion;
	wl_signal_add(&cursor->wlr_cursor->events.motion, &cursor->motion);
	cursor->motion_absolute.notify = cursor_handle_motion_absolute;
	wl_signal_add(&cursor->wlr_cursor->events.motion_absolute,
		&cursor->motion_absolute);
	cursor->button.notify = cursor_handle_button;
	wl_signal_add(&cursor->wlr_cursor->events.button, &cursor->button);
	cursor->axis.notify = cursor_handle_axis;
	wl_signal_add(&cursor->wlr_cursor->events.axis, &cursor->axis);
	cursor->frame.notify = cursor_handle_frame;
	wl_signal_add(&cursor->wlr_cursor->events.frame, &cursor->frame);
	cursor->swipe_begin.notify = cursor_handle_swipe_begin;
	wl_signal_add(&cursor->wlr_cursor->events.swipe_begin, &cursor->swipe_begin);
	cursor->swipe_update.notify = cursor_handle_swipe_update;
	wl_signal_add(&cursor->wlr_cursor->events.swipe_update, &cursor->swipe_update);
	cursor->swipe_end.notify = cursor_handle_swipe_end;
	wl_signal_add(&cursor->wlr_cursor->events.swipe_end, &cursor->swipe_end);
	cursor->pinch_begin.notify = cursor_handle_pinch_begin;
	wl_signal_add(&cursor->wlr_cursor->events.pinch_begin, &cursor->pinch_begin);
	cursor->pinch_update.notify = cursor_handle_pinch_update;
	wl_signal_add(&cursor->wlr_cursor->events.pinch_update, &cursor->pinch_update);
	cursor->pinch_end.notify = cursor_handle_pinch_end;
	wl_signal_add(&cursor->wlr_cursor->events.pinch_end, &cursor->pinch_end);

	cursor->tag = wlr_scene_buffer_create(server->layer_overlay, NULL);
	qoo_cursor_redraw(cursor);

	wl_list_insert(server->cursors.prev, &cursor->link);

	/* Start each cursor in a different spot so they are easy to tell apart. */
	struct wlr_box box;
	wlr_output_layout_get_box(server->output_layout, NULL, &box);
	struct qoo_output *output;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		if (!wlr_box_empty(&output->box)) {
			box = output->box; // the middle of the first screen, not of them all
			break;
		}
	}
	double x = box.x + box.width / 2.0 + ((int)id - 1) * 48.0;
	double y = box.y + box.height / 2.0 + ((int)id - 1) * 32.0;
	wlr_cursor_warp_closest(cursor->wlr_cursor, NULL, x, y);
	qoo_cursor_default_image(cursor);
	cursor_update_tag(cursor);

	wlr_log(WLR_INFO, "cursor %u (%s) created", cursor->id, cursor->name);
	qoo_panel_update(server);
	return cursor;
}

void qoo_cursor_destroy(struct qoo_cursor *cursor) {
	qoo_exit_note_drop(cursor);
	qoo_overview_let_go(cursor); // (the next one may be known by the same number)
	struct qoo_server *server = cursor->server;
	wlr_log(WLR_INFO, "cursor %u (%s) removed", cursor->id, cursor->name);

	qoo_synth_release(cursor); // (while it is still this one's: nobody else lets go of anything)
	qoo_pick_end(cursor);
	qoo_devices_cursor_gone(cursor);
	qoo_visit_let_go(cursor);
	qoo_visit_leave(cursor);
	qoo_grant_cursor_gone(server, cursor->id);
	qoo_layer_cursor_gone(server, cursor->id);
	if (cursor->swipe.on) {
		qoo_swipe_end(cursor, true);
	}
	qoo_launcher_close(cursor);
	qoo_typing_forget(cursor);
	qoo_cursor_end_interactive(cursor);
	qoo_frame_over(cursor, NULL, QOO_CONTROL_NONE, false);
	cursor_clear_grab(cursor);
	qoo_cursor_leave_cseat(cursor);
	qoo_widget_person(cursor, true);
	qoo_drag_forget(cursor);
	qoo_clip_drop(cursor);
	qoo_primary_drop(cursor);

	qoo_cursor_set_layer_focus(cursor, NULL);
	struct qoo_toplevel *focus = cursor->focus;
	wl_list_remove(&cursor->link);
	cursor->focus = NULL;
	if (focus) {
		qoo_toplevel_refresh_focus(focus);
		qoo_cseat_drop_keys(focus->cseat, cursor);
		qoo_cseat_sync_keyboard(focus->cseat, -1);
	}

	/* The next cursor may be given this one's number: it is not to be given
	 * its windows and programs as well. */
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		for (int i = 0; i < toplevel->nparked; i++) {
			if (toplevel->parked[i] == cursor->id) {
				toplevel->parked[i--] = toplevel->parked[--toplevel->nparked];
			}
		}
	}
	qoo_notify_forget_cursor(server, cursor->id);
	for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
		if (server->spawns[i].cursor_id == cursor->id) {
			server->spawns[i].cursor_id = 0;
			server->spawns[i].orphan = true;
		}
	}

	/* Devices left behind: mice fall back to the first remaining cursor of
	 * somebody at this machine, or wait until they are used again, as
	 * keyboards do for their next key press. */
	struct qoo_cursor *fallback = NULL, *other;
	wl_list_for_each_reverse(other, &server->cursors, link) {
		fallback = qoo_cursor_local(other) ? other : fallback;
	}
	struct qoo_device *device, *tmp;
	wl_list_for_each_safe(device, tmp, &server->devices, link) {
		if (device->cursor != cursor) {
			continue;
		}
		if (device->synthetic) {
			device->cursor = NULL; // freed with cursor->synth below
			continue;
		}
		if (device->guest) {
			device->cursor = NULL; // (a guest's, and nobody else's: it is dead)
			continue;
		}
		if (device->kind == QOO_DEVICE_POINTER) {
			wlr_cursor_detach_input_device(cursor->wlr_cursor, device->wlr_device);
			device->cursor = fallback;
			if (fallback) {
				wlr_cursor_attach_input_device(fallback->wlr_cursor,
					device->wlr_device);
				if (device->output) {
					wlr_cursor_map_input_to_output(fallback->wlr_cursor,
						device->wlr_device, device->output);
				}
				qoo_device_map(device);
			} else {
				qoo_device_waits(device);
			}
		} else {
			device->cursor = NULL;
		}
	}
	if (cursor->synth) {
		struct wlr_keyboard *synth = cursor->synth;
		cursor->synth = NULL;
		wlr_keyboard_finish(synth); // emits destroy; input.c frees its device
		free(synth);
	}

	wl_list_remove(&cursor->motion.link);
	wl_list_remove(&cursor->motion_absolute.link);
	wl_list_remove(&cursor->button.link);
	wl_list_remove(&cursor->axis.link);
	wl_list_remove(&cursor->frame.link);
	wl_list_remove(&cursor->swipe_begin.link);
	wl_list_remove(&cursor->swipe_update.link);
	wl_list_remove(&cursor->swipe_end.link);
	wl_list_remove(&cursor->pinch_begin.link);
	wl_list_remove(&cursor->pinch_update.link);
	wl_list_remove(&cursor->pinch_end.link);
	qoo_panel_cursor_gone(cursor);
	qoo_hw_cursor_gone(cursor);
	if (cursor->tag_timer) {
		wl_event_source_remove(cursor->tag_timer);
	}
	app_image_forget(cursor);
	wlr_cursor_destroy(cursor->wlr_cursor);
	wlr_scene_node_destroy(&cursor->tag->node);
	wlr_buffer_unlock(cursor->label);
	if (cursor->sprite) {
		wlr_scene_node_destroy(&cursor->sprite->node);
	}
	qoo_ring_destroy(cursor->snap_ring, false);
	cursor_drop_images(cursor);
	struct qoo_person *who = cursor->who;
	free(cursor);
	qoo_person_gone(who);
	qoo_notify_people(server, NULL);
	qoo_views_sync(server); // (a desktop kept going for it alone can stop)
	qoo_panel_update(server);
}
