/*
 * Desktops that carry on while they are not on their screen.
 *
 * A screen shows one of its desktops. A qooer made for a program (a lent
 * cursor) is on a desktop of its own choosing, and that need not be the one
 * the people at the screen are looking at. Such a desktop is kept going out
 * of sight: its windows are drawn far away from every real screen, onto an
 * output of the same size that nothing displays (a "shadow"), so the apps
 * there keep painting, the program gets pictures of them, and its pointer
 * finds them. When the screen turns to that desktop the shadow goes and the
 * same windows are simply on the screen.
 *
 * Everything keeps the coordinates it would have on the real screen. Only
 * the scene nodes are shifted, by (dx, dy), and what is looked up for a
 * cursor that is on a shadow is looked up shifted the same way.
 */
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <wlr/backend/headless.h>
#include <wlr/render/allocator.h>
#include <wlr/render/swapchain.h>

#include "audience.h"
#include "qoo.h"

/* Where the shadows are drawn: nowhere near a real screen, and apart. */
#define VIEW_FAR 100000
#define VIEW_STEP 20000

/* One made for a program goes about the desktops by itself. */
bool qoo_cursor_roams(struct qoo_cursor *cursor) {
	return qoo_grant_dedicated(cursor->server, cursor);
}

/* The shadow a desktop is kept going on, if it is not showing and is. */
struct qoo_shadow *qoo_view_of(struct qoo_output *output, int desktop) {
	if (!output || (!output->home && desktop == output->desktop)) {
		return NULL;
	}
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &output->server->shadows, link) {
		if (shadow->output == output && shadow->desktop == desktop) {
			return shadow;
		}
	}
	return NULL;
}

struct qoo_shadow *qoo_cursor_view(struct qoo_cursor *cursor) {
	if (!cursor->away || !cursor->away_output || !qoo_cursor_roams(cursor) ||
			!qoo_desktop_open_to(cursor->away_output, cursor->away_desktop, cursor)) {
		return NULL; // (or: nowhere it may be, and so it waits)
	}
	return qoo_view_of(cursor->away_output, cursor->away_desktop);
}

struct qoo_shadow *qoo_toplevel_view(struct qoo_toplevel *toplevel) {
	return toplevel->output && (!toplevel->sticky || toplevel->output->home) ?
		qoo_view_of(toplevel->output, toplevel->desktop) : NULL;
}

/* Can it do things: on the desktop its screen shows, or on one that is
 * kept going for it. */
bool qoo_cursor_live(struct qoo_cursor *cursor) {
	return qoo_cursor_here(cursor) || qoo_cursor_view(cursor) != NULL;
}

/* A screen of one's own shows pins on all its desktops. A program
 * working on a shadow sees only the windows of that desktop. */
bool qoo_toplevel_with(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor) {
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	return toplevel->output == output && (toplevel->sticky ?
		output && (cursor->own || desktop == output->desktop) :
		toplevel->desktop == desktop);
}

/* Can this cursor work in that window, as things are? A person works on
 * what their screen shows; a program on the desktop it is on. */
bool qoo_toplevel_in_reach(struct qoo_toplevel *toplevel,
		struct qoo_cursor *cursor) {
	if (!qoo_may_use(cursor, toplevel)) {
		return false;
	}
	if (qoo_cursor_roams(cursor) || cursor->away) {
		return qoo_toplevel_with(toplevel, cursor);
	}
	return qoo_toplevel_on_current(toplevel);
}

/* ---- the output nothing displays ---------------------------------------- */

static void shadow_frame(struct wl_listener *listener, void *data) {
	struct qoo_shadow *shadow = wl_container_of(listener, shadow, frame);
	if (!shadow->scene_output) {
		return;
	}
	/* Own screens draw from the surfaces. Only qoo_shot_ready needs the
	 * shadow's pixels. An empty commit still arms the headless output's
	 * frame timer, so an app that immediately asks for another frame waits
	 * a refresh. Go by requests, not the damage left for the next shot. */
	if (shadow->wlr_output->needs_frame) {
		struct wlr_output_state state;
		wlr_output_state_init(&state);
		wlr_output_commit_state(shadow->wlr_output, &state);
		wlr_output_state_finish(&state);
	}
	if (shadow->quiet) return; // paced by audience_look
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	wlr_scene_output_send_frame_done(shadow->scene_output, &now);
}

/* Keep hold of the picture, for the program that asks to see it. */
static void shadow_commit(struct wl_listener *listener, void *data) {
	struct qoo_shadow *shadow = wl_container_of(listener, shadow, commit);
	const struct wlr_output_event_commit *event = data;
	if (!(event->state->committed & WLR_OUTPUT_STATE_BUFFER)) {
		return;
	}
	if (shadow->shown) {
		wlr_buffer_unlock(shadow->shown);
	}
	shadow->shown = event->state->buffer ?
		wlr_buffer_lock(event->state->buffer) : NULL;
}

static void shadow_unhook(struct qoo_shadow *shadow) {
	wl_list_remove(&shadow->frame.link);
	wl_list_remove(&shadow->commit.link);
	wl_list_remove(&shadow->destroy.link);
	shadow->wlr_output = NULL;
	shadow->scene_output = NULL; // (the scene lets go of it with the output)
}

static void shadow_destroy(struct wl_listener *listener, void *data) {
	struct qoo_shadow *shadow = wl_container_of(listener, shadow, destroy);
	shadow_unhook(shadow);
}

static void view_new_output(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, view_new_output);
	struct wlr_output *wlr_output = data;
	if (!server->view_making) {
		return;
	}
	wlr_output_init_render(wlr_output, server->allocator, server->renderer);
	*server->view_making = wlr_output;
}

/* The most that the pictures of a screen of this size take. */
static double pictures(double width, double height) {
	return width * height * 4 * WLR_SWAPCHAIN_CAP;
}

/* Is there room for the pictures of a screen of that size (`instead` of the
 * one it has now, or NULL)? Whoever comes in by the door may ask for a large
 * one: all of them together are not to take more than half of the computer's
 * memory. (Or than QOO_PICTURE_MEMORY, in MB.) */
static bool room_for(struct qoo_server *server, int width, int height,
		struct wlr_output *instead, struct qoo_output *home) {
	if (!(server->allocator->buffer_caps & WLR_BUFFER_CAP_DATA_PTR)) {
		return true; // (they are on the graphics card)
	}
	const char *said = getenv("QOO_PICTURE_MEMORY");
	double most = said ? atof(said) * 1e6 :
		(double)sysconf(_SC_PHYS_PAGES) * (double)sysconf(_SC_PAGESIZE) / 2;
	double all = home ? 0 : pictures(width, height);
	int views = 0;
	struct qoo_output *output;
	struct qoo_shadow *shadow;
	struct qoo_audience *audience;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->wlr_output != instead) {
			all += pictures(output->wlr_output->width, output->wlr_output->height);
		}
	}
	wl_list_for_each(shadow, &server->shadows, link) {
		if (home && shadow->output == home) {
			views++;
		} else if (shadow->wlr_output) {
			all += pictures(shadow->wlr_output->width, shadow->wlr_output->height);
		}
	}
	/* The owner may be about to create the first view. */
	if (home) all += pictures(width, height) * (views ? views : 1);
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->wlr_output && audience->wlr_output != instead) {
			all += pictures(audience->wlr_output->width, audience->wlr_output->height);
		}
	}
	bool room = all <= most;
	if (!room && !server->view_no_room) { // (once: it is asked again and again)
		wlr_log(WLR_ERROR, "one more screen of %dx%d would be too much: the pictures of "
			"all could take %.0f MB, of %.0f", width, height, all / 1e6, most / 1e6);
	}
	server->view_no_room = !room;
	return room;
}

bool qoo_view_room(struct qoo_server *server, int width, int height,
		struct wlr_output *instead) {
	return room_for(server, width, height, instead, NULL);
}

bool qoo_view_home_room(struct qoo_output *out, int width, int height) {
	return room_for(out->server, width, height, NULL, out);
}

/* One more output that nothing displays, or NULL. */
struct wlr_output *qoo_view_output(struct qoo_server *server, int width, int height) {
	struct wlr_output *made = NULL;
	if (server->view_backend && qoo_view_room(server, width, height, NULL)) {
		server->view_making = &made;
		wlr_headless_add_output(server->view_backend, width > 0 ? (unsigned)width : 1280,
			height > 0 ? (unsigned)height : 720);
		server->view_making = NULL;
	}
	return made;
}

static void shadow_wallpaper(struct qoo_shadow *shadow) {
	struct qoo_server *server = shadow->server;
	int w = shadow->output->box.width, h = shadow->output->box.height;
	struct wlr_buffer *buffer = qoo_wallpaper_draw(server, shadow->output, w, h);
	if (!buffer) {
		return;
	}
	if (!shadow->wallpaper) {
		shadow->wallpaper = wlr_scene_buffer_create(server->layer_bg, NULL);
	}
	wlr_scene_node_set_position(&shadow->wallpaper->node,
		shadow->output->box.x + shadow->dx, shadow->output->box.y + shadow->dy);
	qoo_scene_set_buffer(shadow->wallpaper, buffer);
	qoo_wallpaper_tidy();
	shadow->wall_w = w;
	shadow->wall_h = h;
}

/* A home has no display mode to change. Only its shadow is rendered. */
static void shadow_size(struct qoo_output *out, int *width, int *height) {
	*width = out->home ? out->box.width : out->wlr_output->width;
	*height = out->home ? out->box.height : out->wlr_output->height;
}

/* As big as its screen, as dense, turned the same way; and in its place. */
static void shadow_fit(struct qoo_shadow *shadow) {
	struct wlr_output *own = shadow->output->wlr_output, *o = shadow->wlr_output;
	int width, height;
	shadow_size(shadow->output, &width, &height);
	if (!o || !shadow->scene_output || width <= 0 || height <= 0) {
		return;
	}
	if (!o->enabled || o->width != width || o->height != height ||
			o->scale != own->scale || o->transform != own->transform) {
		struct wlr_output_state state;
		wlr_output_state_init(&state);
		wlr_output_state_set_enabled(&state, true);
		wlr_output_state_set_custom_mode(&state, width, height, 60000);
		wlr_output_state_set_scale(&state, own->scale);
		wlr_output_state_set_transform(&state, own->transform);
		wlr_output_commit_state(o, &state);
		wlr_output_state_finish(&state);
	}
	int x = VIEW_FAR + shadow->slot * VIEW_STEP, y = VIEW_FAR;
	shadow->dx = x - shadow->output->box.x;
	shadow->dy = y - shadow->output->box.y;
	wlr_scene_output_set_position(shadow->scene_output, x, y);
	wlr_scene_node_set_position(&shadow->windows->node, shadow->dx, shadow->dy);
	if (!shadow->wallpaper || shadow->wall_w != shadow->output->box.width ||
			shadow->wall_h != shadow->output->box.height) {
		shadow_wallpaper(shadow);
	} else {
		wlr_scene_node_set_position(&shadow->wallpaper->node, x, y);
	}
	qoo_panel_view_layout(shadow);
}

static struct qoo_shadow *shadow_create(struct qoo_output *output, int desktop) {
	struct qoo_server *server = output->server;
	if (!server->view_backend) {
		return NULL;
	}
	struct qoo_shadow *shadow = calloc(1, sizeof(*shadow)), *other;
	if (!shadow) {
		return NULL;
	}
	shadow->server = server;
	shadow->output = output;
	shadow->desktop = desktop;
	qoo_view_changed(shadow); // (a picture of it from before is not of this one)
	shadow->serial = shadow->arrange;
	for (bool taken = true; taken; shadow->slot += taken) {
		taken = false;
		wl_list_for_each(other, &server->shadows, link) {
			taken = taken || other->slot == shadow->slot;
		}
	}
	int width, height;
	shadow_size(output, &width, &height);
	shadow->wlr_output = qoo_view_output(server, width, height);
	if (!shadow->wlr_output) {
		free(shadow);
		return NULL;
	}
	wlr_output_set_name(shadow->wlr_output, "qoo-desktop");
	shadow->frame.notify = shadow_frame;
	wl_signal_add(&shadow->wlr_output->events.frame, &shadow->frame);
	shadow->commit.notify = shadow_commit;
	wl_signal_add(&shadow->wlr_output->events.commit, &shadow->commit);
	shadow->destroy.notify = shadow_destroy;
	wl_signal_add(&shadow->wlr_output->events.destroy, &shadow->destroy);
	shadow->scene_output = wlr_scene_output_create(server->scene, shadow->wlr_output);
	shadow->windows = wlr_scene_tree_create(server->layer_windows);
	wl_list_insert(&server->shadows, &shadow->link);
	wlr_log(WLR_INFO, "desktop %d of %s is kept going out of sight", desktop + 1,
		output->wlr_output->name);
	return shadow;
}

/* (It is off the list already, and no window is on it any more.) */
static void shadow_free(struct qoo_shadow *shadow) {
	struct qoo_server *server = shadow->server;
	qoo_panel_view_destroy(shadow);
	if (shadow->wallpaper) {
		wlr_scene_node_destroy(&shadow->wallpaper->node);
	}
	struct wlr_scene_node *node, *tmp;
	wl_list_for_each_safe(node, tmp, &shadow->windows->children, link) {
		wlr_scene_node_reparent(node, server->layer_windows); // (none, but be sure)
	}
	wlr_scene_node_destroy(&shadow->windows->node);
	if (shadow->shown) {
		wlr_buffer_unlock(shadow->shown);
	}
	if (shadow->wlr_output) {
		struct wlr_output *wlr_output = shadow->wlr_output;
		shadow_unhook(shadow);
		wlr_output_destroy(wlr_output);
	}
	free(shadow);
}

/* A desktop was put in at `index` (by +1) or taken out there (by -1): the
 * ones after it have another number now. (By 0: the screen has gone, and
 * all of them with it.) */
void qoo_views_renumber(struct qoo_output *output, int index, int by) {
	qoo_audience_renumber(output, index, by);
	qoo_visit_renumber(output, index, by);
	struct qoo_cursor *cursor; // (one that moves about one of them goes on)
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (by != 0 && cursor->mode == QOO_MODE_PAN && cursor->pan_output == output) {
			if (by < 0 && cursor->pan_desktop == index) {
				cursor->pan_desktop = -1; // (and is told so when it moves next)
			} else if (cursor->pan_desktop > index ||
					(by > 0 && cursor->pan_desktop == index)) {
				cursor->pan_desktop += by;
			}
		}
	}
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &output->server->shadows, link) {
		if (shadow->output != output) {
			continue;
		}
		if (by == 0) {
			shadow->desktop = -1; // (the screen itself is going)
		} else if (by > 0 && shadow->desktop >= index) {
			shadow->desktop++;
		} else if (by < 0 && shadow->desktop == index) {
			shadow->desktop = -1; // (gone: swept at the next look)
		} else if (by < 0 && shadow->desktop > index) {
			shadow->desktop--;
		}
	}
}

/* The background changed: the shadows have it too. */
void qoo_views_repaint(struct qoo_server *server) {
	qoo_audience_repaint(server);
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &server->shadows, link) {
		shadow_wallpaper(shadow);
		qoo_view_changed(shadow);
	}
}

/* A full-screen window on top of a desktop takes its panel away. */
void qoo_views_covered(struct qoo_server *server) {
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &server->shadows, link) {
		bool full = false;
		struct qoo_toplevel *toplevel;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			if (qoo_toplevel_view(toplevel) == shadow &&
					qoo_toplevel_visible(toplevel) && !qoo_toplevel_over(toplevel)) {
				full = toplevel->fullscreen;
				break;
			}
		}
		if (shadow->covered != full) {
			shadow->covered = full;
			qoo_panel_view_layout(shadow);
		}
	}
}

static void views_sync_once(struct qoo_server *server) {
	struct qoo_shadow *shadow, *tmp;
	struct qoo_cursor *cursor;
	wl_list_for_each(shadow, &server->shadows, link) {
		shadow->wanted = false;
	}
	/* A desktop is kept going for every program's cursor that is on one
	 * its screen is not showing. */
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_output *output = cursor->away_output;
		if (!cursor->away || !output || !qoo_cursor_roams(cursor) ||
				wlr_box_empty(&output->box) || cursor->away_desktop < 0 ||
				cursor->away_desktop >= output->ndesktops ||
				(!output->home && cursor->away_desktop == output->desktop) ||
				!qoo_desktop_open_to(output, cursor->away_desktop, cursor)) {
			continue;
		}
		shadow = qoo_view_of(output, cursor->away_desktop);
		if (!shadow) {
			shadow = shadow_create(output, cursor->away_desktop);
		}
		if (shadow) {
			shadow->wanted = true;
		}
	}
	struct wl_list dead;
	wl_list_init(&dead);
	wl_list_for_each_safe(shadow, tmp, &server->shadows, link) {
		if (shadow->wanted) {
			shadow_fit(shadow);
		} else {
			wl_list_remove(&shadow->link);
			wl_list_insert(&dead, &shadow->link);
		}
	}
	/* Every window is drawn where its desktop is. */
	bool any = false, moved;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		qoo_toplevel_place(toplevel, &moved);
		any = any || moved;
	}
	if (any) {
		qoo_toplevel_restack(server);
	}
	wl_list_for_each_safe(shadow, tmp, &dead, link) {
		wl_list_remove(&shadow->link);
		shadow_free(shadow);
	}
	uint32_t now = qoo_now_msec();
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, now);
		qoo_launcher_replace(cursor);
	}
	qoo_views_covered(server);
	qoo_layer_sync_lent(server);
	qoo_panel_update(server);
}

/* Things have changed (a desktop switched, a cursor came, went or moved to
 * another desktop, a screen changed): make the shadows match. */
void qoo_views_sync(struct qoo_server *server) {
	if (server->views_syncing) {
		server->views_again = true;
		return;
	}
	server->views_syncing = true;
	do {
		server->views_again = false;
		views_sync_once(server);
	} while (server->views_again);
	server->views_syncing = false;
	qoo_audience_clocks(server);
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		qoo_sleep_schedule(output); // (a loan may have moved to a sleeping screen)
	}
}

void qoo_view_init(struct qoo_server *server) {
	wl_list_init(&server->shadows);
	qoo_audience_init(server);
	/* A backend of their own, so that they are never taken for screens. */
	server->view_backend = wlr_headless_backend_create(server->loop);
	if (!server->view_backend) {
		return;
	}
	server->view_new_output.notify = view_new_output;
	wl_signal_add(&server->view_backend->events.new_output,
		&server->view_new_output);
	if (!wlr_backend_start(server->view_backend)) {
		wl_list_remove(&server->view_new_output.link);
		wlr_backend_destroy(server->view_backend);
		server->view_backend = NULL;
	}
}
