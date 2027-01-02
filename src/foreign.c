/*
 * What other programs may know and ask about windows.
 *
 * - The window list (wlr-foreign-toplevel-management): third-party taskbars
 *   and docks show the open windows and can focus, minimize or close them.
 *   A click in such a bar acts for the cursor that clicked it.
 * - Focus requests (xdg-activation): an app may ask for another window to be
 *   brought forward, e.g. a link clicked in a terminal opening in a browser
 *   that is already running. Only the cursor that was using the asking app
 *   has its focus moved; nobody else's.
 * - Naming a window (xdg-foreign), so that a dialog of another program can belong to it.
 * - Idle inhibition: a video player can keep the screen from locking itself.
 * - Idle notice: a program can ask to hear when nobody has done anything for a while,
 *   as a chat does that says who is away.
 */
#include <stdlib.h>
#include <string.h>
#include <wlr/types/wlr_foreign_toplevel_management_v1.h>
#include <wlr/types/wlr_idle_inhibit_v1.h>
#include <wlr/types/wlr_idle_notify_v1.h>
#include <wlr/types/wlr_xdg_activation_v1.h>
#include <wlr/types/wlr_xdg_foreign_v1.h>
#include <wlr/types/wlr_xdg_foreign_v2.h>

#include "qoo.h"

/* A moving mouse says so a thousand times a second: this often is enough. */
#define ACTIVE_EVERY_MS 100

static struct qoo_cseat *cseat_for_seat(struct qoo_server *server,
		struct wlr_seat *seat) {
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &server->cseats, link) {
		if (cs->seat == seat) {
			return cs;
		}
	}
	return NULL;
}

/* ---- the window list --------------------------------------------------- */

static void foreign_handle_activate(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, foreign_activate);
	struct wlr_foreign_toplevel_handle_v1_activated_event *event = data;
	/* The seat is the bar's own: whoever is pointing at the bar asked. */
	struct qoo_cseat *cs = cseat_for_seat(toplevel->server, event->seat);
	/* (Or whoever started it, for a command that does this and nothing else.
	 * A program nobody is using does not get to move anyone's focus.) */
	struct qoo_cursor *cursor = !cs ? NULL :
		cs->pointer_owner ? cs->pointer_owner :
		cs->keyboard_owner ? cs->keyboard_owner :
		qoo_cursor_for_pid(toplevel->server, cs->pid, cs);
	if (cursor && toplevel->mapped) {
		qoo_cursor_set_focus(cursor, toplevel);
	}
}

static void foreign_handle_close(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, foreign_close);
	qoo_toplevel_close(toplevel, NULL);
}

static void foreign_handle_minimize(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, foreign_minimize);
	struct wlr_foreign_toplevel_handle_v1_minimized_event *event = data;
	qoo_toplevel_set_minimized(toplevel, event->minimized);
}

static void foreign_handle_maximize(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, foreign_maximize);
	struct wlr_foreign_toplevel_handle_v1_maximized_event *event = data;
	qoo_toplevel_set_tile(toplevel,
		event->maximized ? QOO_TILE_MAXIMIZED : QOO_TILE_NONE);
}

void qoo_foreign_unmap(struct qoo_toplevel *toplevel) {
	if (!toplevel->foreign) {
		return;
	}
	wl_list_remove(&toplevel->foreign_activate.link);
	wl_list_remove(&toplevel->foreign_close.link);
	wl_list_remove(&toplevel->foreign_minimize.link);
	wl_list_remove(&toplevel->foreign_maximize.link);
	wlr_foreign_toplevel_handle_v1_destroy(toplevel->foreign);
	toplevel->foreign = NULL;
	toplevel->foreign_output = NULL;
}

static void foreign_map(struct qoo_toplevel *toplevel) {
	struct qoo_server *server = toplevel->server;
	toplevel->foreign = wlr_foreign_toplevel_handle_v1_create(server->foreign_mgr);
	if (!toplevel->foreign) {
		return;
	}
	toplevel->foreign_activate.notify = foreign_handle_activate;
	wl_signal_add(&toplevel->foreign->events.request_activate,
		&toplevel->foreign_activate);
	toplevel->foreign_close.notify = foreign_handle_close;
	wl_signal_add(&toplevel->foreign->events.request_close,
		&toplevel->foreign_close);
	toplevel->foreign_minimize.notify = foreign_handle_minimize;
	wl_signal_add(&toplevel->foreign->events.request_minimize,
		&toplevel->foreign_minimize);
	toplevel->foreign_maximize.notify = foreign_handle_maximize;
	wl_signal_add(&toplevel->foreign->events.request_maximize,
		&toplevel->foreign_maximize);
}

/* Bring the published window list in line with the windows. */
void qoo_foreign_sync(struct qoo_server *server) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (!toplevel->mapped) {
			continue;
		}
		if (toplevel->widget || (toplevel->output && toplevel->output->home)) {
			qoo_foreign_unmap(toplevel);
			continue;
		}
		if (!toplevel->foreign) {
			foreign_map(toplevel);
			if (!toplevel->foreign) {
				continue;
			}
		}
		struct wlr_foreign_toplevel_handle_v1 *handle = toplevel->foreign;
		const char *title = toplevel->xdg_toplevel->title;
		const char *app_id = toplevel->xdg_toplevel->app_id;
		title = title ? title : "";
		app_id = app_id ? app_id : "";
		if (!handle->title || strcmp(handle->title, title)) {
			wlr_foreign_toplevel_handle_v1_set_title(handle, title);
		}
		if (!handle->app_id || strcmp(handle->app_id, app_id)) {
			wlr_foreign_toplevel_handle_v1_set_app_id(handle, app_id);
		}
		/* A window is "on" its screen while its desktop is the one showing,
		 * so a bar that lists its own screen's windows lists what is there. */
		struct wlr_output *output = toplevel->output &&
			qoo_toplevel_on_current(toplevel) ? toplevel->output->wlr_output : NULL;
		if (output != toplevel->foreign_output) {
			if (toplevel->foreign_output) {
				wlr_foreign_toplevel_handle_v1_output_leave(handle,
					toplevel->foreign_output);
			}
			if (output) {
				wlr_foreign_toplevel_handle_v1_output_enter(handle, output);
			}
			toplevel->foreign_output = output;
		}
		wlr_foreign_toplevel_handle_v1_set_activated(handle,
			qoo_toplevel_focus_count(toplevel) > 0);
		wlr_foreign_toplevel_handle_v1_set_minimized(handle, toplevel->minimized);
		wlr_foreign_toplevel_handle_v1_set_maximized(handle,
			toplevel->tile == QOO_TILE_MAXIMIZED);
		wlr_foreign_toplevel_handle_v1_set_fullscreen(handle,
			toplevel->fullscreen);
	}
}

/* A screen is going away; forget it before the window list trips on it. */
void qoo_foreign_output_destroy(struct qoo_server *server,
		struct wlr_output *output) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->foreign_output == output) {
			toplevel->foreign_output = NULL;
		}
	}
}

/* ---- focus requests ---------------------------------------------------- */

static void server_request_activate(struct wl_listener *listener, void *data) {
	struct qoo_server *server =
		wl_container_of(listener, server, request_activate);
	struct wlr_xdg_activation_v1_request_activate_event *event = data;
	struct wlr_xdg_toplevel *xdg_toplevel =
		wlr_xdg_toplevel_try_from_wlr_surface(event->surface);
	uint32_t number = (uint32_t)(uintptr_t)event->token->data;
	if (!xdg_toplevel) return;
	struct wlr_scene_tree *tree = xdg_toplevel->base->data;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	if (!toplevel || toplevel->kind != QOO_NODE_TOPLEVEL ||
			toplevel->xdg_toplevel != xdg_toplevel) {
		return;
	}
	if (!event->token->seat && !number) {
		qoo_notify_activate(toplevel, event->token);
		return;
	}
	/* Whose doing it is: the cursor that launched something (the token is
	 * one qoo gave out with the launch), or the one using the app that asks. */
	struct qoo_cseat *cs = number ? NULL :
		cseat_for_seat(server, event->token->seat);
	struct qoo_launch *launch = qoo_launch_by_number(server, number);
	struct qoo_cursor *cursor = launch ? qoo_cursor_by_id(server, launch->cursor_id) :
		cs ? qoo_cseat_user(cs) : NULL;
	if (!cursor) {
		return;
	}
	wlr_log(WLR_DEBUG, "window %u asked for by cursor %u (%s)", toplevel->id,
		cursor->id, toplevel->mapped ? "open" : "not open yet");
	if (!toplevel->mapped) {
		toplevel->asked_by = number; // (it is that launch's when it opens)
	} else if (launch) {
		qoo_toplevel_claim(toplevel, launch);
	} else {
		qoo_cursor_set_focus(cursor, toplevel);
	}
}

/* Is something (a video, a presentation) asking for the screen to stay on?
 * It counts while it can be seen, not from another desktop or from behind
 * the scenes. */
bool qoo_idle_inhibited(struct qoo_server *server, struct qoo_output *output) {
	if (output && server->locked) {
		return false; // the lock covers the apps
	}
	struct wlr_idle_inhibitor_v1 *inhibitor;
	if (!server->idle_inhibit) {
		return false;
	}
	wl_list_for_each(inhibitor, &server->idle_inhibit->inhibitors, link) {
		if (inhibitor->data) {
			continue; // (a guest's)
		}
		struct wlr_surface *surface =
			wlr_surface_get_root_surface(inhibitor->surface);
		if (!surface || !surface->mapped) {
			continue;
		}
		bool visible = !output;
		if (output) {
			/* The scene tracks which screens actually see the surface,
			 * including a window that straddles two screens. */
			struct wlr_surface_output *on;
			wl_list_for_each(on, &surface->current_outputs, link) {
				if (on->output == output->wlr_output) {
					visible = true;
					break;
				}
			}
		}
		/* Locking concerns the whole session. On a zoomed desktop
		 * the window itself may be hidden behind a copy. */
		struct wlr_xdg_toplevel *xdg_toplevel =
			wlr_xdg_toplevel_try_from_wlr_surface(surface);
		if (!xdg_toplevel) {
			if (visible) {
				return true; // (a bar, or a menu)
			}
			continue;
		}
		struct qoo_toplevel *toplevel;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			if (toplevel->xdg_toplevel != xdg_toplevel ||
					!qoo_toplevel_showing(toplevel)) {
				continue;
			}
			if (visible) {
				return true;
			}
			if (output == toplevel->output && qoo_plane_copying(output)) {
				struct wlr_box box;
				struct qoo_map map;
				qoo_toplevel_frame_box(toplevel, &box);
				qoo_toplevel_map(toplevel, &map);
				qoo_map_box(&map, &box);
				if (wlr_box_intersection(&box, &box, &output->box)) {
					return true;
				}
			}
		}
	}
	return false;
}

/*
 * This one has just done something: programs that asked to hear when nobody does are
 * told, or begin to count again. As for the lock, a guest is nobody to the programs at
 * the desk. And an agent is not somebody who is there: its work keeps no chat from
 * saying that they are away.
 */
void qoo_active(struct qoo_cursor *cursor) {
	qoo_stats_since(QOO_HAND);
	struct qoo_server *server = cursor->server;
	uint32_t now = qoo_now_msec();
	if (!server->idle_notify || now - cursor->active_at < ACTIVE_EVERY_MS ||
			qoo_cursor_program(cursor)) {
		return;
	}
	cursor->active_at = now;
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &server->cseats, link) {
		if (!cursor->guest || cursor->own || cs->guests) {
			wlr_idle_notifier_v1_notify_activity(server->idle_notify, cs->seat);
		}
	}
}

/* A film that a guest has started is not for whoever is at the desk. */
static void server_new_inhibitor(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_inhibitor);
	struct wlr_idle_inhibitor_v1 *inhibitor = data;
	struct qoo_cseat *cs = qoo_cseat_for_surface(server, inhibitor->surface);
	inhibitor->data = cs && cs->guests ? cs : NULL; // (only that it is there)
}

/* The window that a program has named to others like that. */
struct qoo_toplevel *qoo_toplevel_by_handle(struct qoo_server *server, const char *handle) {
	struct wlr_xdg_foreign_exported *named = server->named ?
		wlr_xdg_foreign_registry_find_by_handle(server->named, handle) : NULL;
	struct wlr_scene_tree *tree = named ? named->toplevel->base->data : NULL;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	return toplevel && toplevel->kind == QOO_NODE_TOPLEVEL ? toplevel : NULL;
}

void qoo_foreign_init(struct qoo_server *server) {
	server->foreign_mgr = wlr_foreign_toplevel_manager_v1_create(server->display);
	server->activation = wlr_xdg_activation_v1_create(server->display);
	server->request_activate.notify = server_request_activate;
	wl_signal_add(&server->activation->events.request_activate,
		&server->request_activate);
	/* A window can be named to another program, which can then have a dialog belong to
	 * it: as the desktop's own does, for choosing a file. (wlroots has it the parent of
	 * that, as if they were one program's.) */
	server->named = wlr_xdg_foreign_registry_create(server->display);
	if (server->named) {
		wlr_xdg_foreign_v1_create(server->display, server->named);
		wlr_xdg_foreign_v2_create(server->display, server->named);
	}
	server->idle_inhibit = wlr_idle_inhibit_v1_create(server->display);
	server->idle_notify = wlr_idle_notifier_v1_create(server->display);
	server->new_inhibitor.notify = server_new_inhibitor;
	wl_signal_add(&server->idle_inhibit->events.new_inhibitor,
		&server->new_inhibitor);
}
