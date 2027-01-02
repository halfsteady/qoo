/* Application windows: frames, titles, placement, and who gets focus. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/types/wlr_xdg_activation_v1.h>
#include <wlr/types/wlr_xdg_dialog_v1.h>

#include "shell.h"
#include "xdg-toplevel-tag-v1-protocol.h"

struct qoo_popup {
	struct wlr_xdg_popup *xdg_popup;
	struct qoo_server *server;
	struct wl_listener commit;
	struct wl_listener reposition;
	struct wl_listener unmap;
	struct wl_listener destroy;
};

static const float color_unfocused[4] = {0.27f, 0.28f, 0.32f, 1.0f};

/* A full-screen window has no frame at all, and a widget neither. */
static int titlebar_height(struct qoo_toplevel *toplevel) {
	return toplevel->ssd && !toplevel->fullscreen && !toplevel->widget ? qoo_look()->bar : 0;
}

static int border_width(struct qoo_toplevel *toplevel) {
	return toplevel->fullscreen || toplevel->widget ? 0 : QOO_BORDER;
}

int qoo_toplevel_border(struct qoo_toplevel *toplevel) {
	return border_width(toplevel);
}

int qoo_toplevel_titlebar(struct qoo_toplevel *toplevel) {
	return titlebar_height(toplevel);
}

/* On its screen: open, not minimized, and on the desktop that screen is
 * showing. */
bool qoo_toplevel_showing(struct qoo_toplevel *toplevel) {
	return toplevel->mapped && !toplevel->minimized &&
		qoo_toplevel_on_current(toplevel);
}

/* Being drawn: on its screen, or on a desktop kept going out of sight. */
bool qoo_toplevel_visible(struct qoo_toplevel *toplevel) {
	return toplevel->mapped && !toplevel->minimized &&
		(qoo_toplevel_on_current(toplevel) || qoo_toplevel_view(toplevel));
}

static bool toplevel_being_dragged(struct qoo_toplevel *toplevel);

/* The nearest place to `box` that is wholly in `area`, or has its top left
 * corner there. */
static void put_inside(struct wlr_box *box, const struct wlr_box *area) {
	if (box->x + box->width > area->x + area->width) {
		box->x = area->x + area->width - box->width;
	}
	if (box->y + box->height > area->y + area->height) {
		box->y = area->y + area->height - box->height;
	}
	box->x = box->x < area->x ? area->x : box->x;
	box->y = box->y < area->y ? area->y : box->y;
}

/* It comes from an infinite desktop, where it may have been anywhere, and is
 * somewhere now that has edges. */
static void come_ashore(struct qoo_toplevel *toplevel) {
	if (!toplevel->output || wlr_box_empty(&toplevel->output->usable)) {
		return;
	}
	struct wlr_box frame, *area = &toplevel->output->usable;
	qoo_toplevel_frame_box(toplevel, &frame);
	put_inside(&frame, area);
	put_inside(&toplevel->saved, area);
	wlr_scene_node_set_position(&toplevel->tree->node, frame.x, frame.y);
	if (toplevel->tile != QOO_TILE_NONE) {
		qoo_toplevel_refit(toplevel);
	}
}

/* Which buttons an app that draws its own title bar is to have there: the ones that qoo's
 * has. (Older apps are not told, and have all of them.) */
static void tell_buttons(struct qoo_toplevel *toplevel) {
	if (toplevel->xdg_toplevel->base->initialized) {
		wlr_xdg_toplevel_set_wm_capabilities(toplevel->xdg_toplevel,
			WLR_XDG_TOPLEVEL_WM_CAPABILITIES_WINDOW_MENU |
			WLR_XDG_TOPLEVEL_WM_CAPABILITIES_MINIMIZE |
			WLR_XDG_TOPLEVEL_WM_CAPABILITIES_FULLSCREEN |
			(toplevel->controls_plane ? 0 : WLR_XDG_TOPLEVEL_WM_CAPABILITIES_MAXIMIZE));
	}
}

/* Draw a window where its desktop is: among the screen's windows, on the
 * infinite desktop it shows, or with the ones of a desktop out of sight.
 * True if that was a move. */
bool qoo_toplevel_apply_view(struct qoo_toplevel *toplevel) {
	struct qoo_shadow *view = qoo_toplevel_view(toplevel);
	bool plane = qoo_toplevel_on_plane(toplevel);
	struct wlr_scene_tree *parent = view ? view->windows :
		plane && qoo_toplevel_on_current(toplevel) ?
			qoo_plane_tree(toplevel->output) : toplevel->server->layer_windows;
	bool moved = toplevel->tree->node.parent != parent;
	if (moved) {
		/* When its last viewer leaves, hide the window before putting it back.
		 * Otherwise it visits a monitor for an instant and changes scale. */
		if (!view && !qoo_toplevel_on_current(toplevel)) {
			wlr_scene_node_set_enabled(&toplevel->tree->node, false);
		}
		wlr_scene_node_reparent(&toplevel->tree->node, parent);
	}
	if (toplevel->controls && toplevel->controls_plane != plane) {
		toplevel->controls_plane = plane;
		if (toplevel->mapped) {
			qoo_frame_draw(toplevel); // (there is one more or less, and all else moves up)
		}
		tell_buttons(toplevel);
	}
	if (plane) {
		toplevel->planar = true;
	} else if (toplevel->planar && toplevel->mapped && !toplevel->fullscreen) {
		toplevel->planar = false; // (full screen, it may be on its way back)
		if (!toplevel_being_dragged(toplevel)) {
			come_ashore(toplevel);
		}
	}
	wlr_scene_node_set_enabled(&toplevel->tree->node,
		qoo_toplevel_visible(toplevel) && (!plane || qoo_plane_near(toplevel)));
	return moved;
}

static void part_opacity(struct wlr_scene_buffer *buffer, int sx, int sy, void *data) {
	wlr_scene_buffer_set_opacity(buffer, *(float *)data);
}

/* Not drawn for a moment, though everything else about it is as ever: a
 * copy of it is on its way here. */
void qoo_toplevel_hide(struct qoo_toplevel *toplevel, bool hidden) {
	if (!toplevel->hidden && !hidden) {
		return;
	}
	toplevel->hidden = hidden;
	float opacity = hidden ? 0 : 1;
	wlr_scene_node_for_each_buffer(&toplevel->tree->node, part_opacity, &opacity);
	qoo_frame_hide(toplevel);
}

/* Windows that changed places are stacked as the list has them again. */
void qoo_toplevel_restack(struct qoo_server *server) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		wlr_scene_node_raise_to_top(&toplevel->tree->node);
	}
}

/* The room a window has: its own screen, less the panel and any bars. (Of an
 * infinite desktop, what that shows of it.) */
static void toplevel_area(struct qoo_toplevel *toplevel, struct wlr_box *area) {
	if (toplevel->output && !wlr_box_empty(&toplevel->output->usable)) {
		struct qoo_map map;
		*area = toplevel->output->usable;
		qoo_toplevel_map(toplevel, &map);
		qoo_map_back(&map, area);
		return;
	}
	struct wlr_box frame;
	qoo_toplevel_frame_box(toplevel, &frame);
	qoo_output_usable_box(toplevel->server, frame.x + frame.width / 2.0,
		frame.y + frame.height / 2.0, area);
}

/* The room for a tile: a screenful. On an infinite desktop seen from further
 * away, or closer by, that is the one around the window. */
static void tile_area(struct qoo_toplevel *toplevel, struct wlr_box *area) {
	struct qoo_map map;
	toplevel_area(toplevel, area);
	qoo_toplevel_map(toplevel, &map);
	if (map.zoom != 1) {
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		*area = toplevel->output->usable;
		area->x = frame.x + (frame.width - area->width) / 2;
		area->y = frame.y + (frame.height - area->height) / 2;
	}
}

/* And where that is for one that is tiled already. */
static void tiled_area(struct qoo_toplevel *toplevel, struct wlr_box *area) {
	if (toplevel->planar && toplevel->output) {
		*area = toplevel->output->usable;
		area->x = toplevel->tile_x;
		area->y = toplevel->tile_y;
	} else {
		toplevel_area(toplevel, area);
		toplevel->tile_x = area->x;
		toplevel->tile_y = area->y;
	}
}

const char *qoo_toplevel_title(struct qoo_toplevel *toplevel) {
	const char *text = toplevel->xdg_toplevel->title;
	if (!text || !text[0]) {
		text = toplevel->xdg_toplevel->app_id;
	}
	return text && text[0] ? text : "window";
}

struct qoo_toplevel *qoo_toplevel_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->id == id) {
			return toplevel;
		}
	}
	return NULL;
}

int qoo_toplevel_focus_count(struct qoo_toplevel *toplevel) {
	int count = 0;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->focus == toplevel) {
			count++;
		}
	}
	return count;
}

struct qoo_toplevel *qoo_toplevel_from_node(struct wlr_scene_node *node) {
	struct wlr_scene_tree *tree = node->parent;
	while (tree != NULL && tree->node.data == NULL) {
		tree = tree->node.parent;
	}
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	return toplevel && toplevel->kind == QOO_NODE_TOPLEVEL ? toplevel : NULL;
}

void qoo_toplevel_frame_box(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	box->x = toplevel->tree->node.x;
	box->y = toplevel->tree->node.y;
	int b = border_width(toplevel);
	box->width = toplevel->content_w + 2 * b;
	box->height = toplevel->content_h + titlebar_height(toplevel) + 2 * b;
}

/* When even the smallest the app allows is too tall, let someone pull
 * up just that much. Leave twelve points of the title to pull it back by.
 * This is for moving a floating window, never for placing a new one. */
int qoo_toplevel_move_top(struct qoo_toplevel *toplevel, const struct wlr_box *area) {
	int title = titlebar_height(toplevel), b = border_width(toplevel);
	if (!title || toplevel->tile != QOO_TILE_NONE) return area->y;
	int64_t height = toplevel->xdg_toplevel->current.min_height;
	if (height <= 0) return area->y;
	if (height > toplevel->content_h) height = toplevel->content_h;
	int64_t extra = height + title + 2 * b - area->height;
	if (extra <= 0) return area->y;
	int most = title + b - 12;
	return area->y - (extra < most ? (int)extra : most);
}

/* Where it floats when it is neither tiled nor full screen. */
void qoo_toplevel_floating_box(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	if (toplevel->tile != QOO_TILE_NONE) {
		*box = toplevel->saved;
	} else if (toplevel->fullscreen) {
		*box = toplevel->unfull;
	} else {
		qoo_toplevel_frame_box(toplevel, box);
	}
}

void qoo_toplevel_set_frame_box(struct qoo_toplevel *toplevel,
		const struct wlr_box *box) {
	toplevel->anchored = 0;
	wlr_scene_node_set_position(&toplevel->tree->node, box->x, box->y);
	qoo_arrange_changed_of(toplevel);
	int b = border_width(toplevel);
	int width = box->width - 2 * b;
	int height = box->height - titlebar_height(toplevel) - 2 * b;
	qoo_audience_prompt(toplevel->output, toplevel->desktop);
	wlr_xdg_toplevel_set_size(toplevel->xdg_toplevel,
		width > 1 ? width : 1, height > 1 ? height : 1);
}

/* Resized by hand from `edges`. How big it gets is for the app to say, when
 * it gets round to it: it may have a smallest size, or go by whole rows of
 * text. The sides that are not being pulled stay where they are, so a window
 * pulled by its left or top edge moves only when its new size arrives (see
 * toplevel_layout). */
void qoo_toplevel_resize(struct qoo_toplevel *toplevel, const struct wlr_box *box,
		uint32_t edges) {
	int b = border_width(toplevel);
	int width = box->width - 2 * b;
	int height = box->height - titlebar_height(toplevel) - 2 * b;
	const struct wlr_xdg_toplevel_state *app = &toplevel->xdg_toplevel->current;
	if (app->max_width > 0 && width > app->max_width) width = app->max_width;
	if (app->max_height > 0 && height > app->max_height) height = app->max_height;
	if (width < app->min_width) width = app->min_width;
	if (height < app->min_height) height = app->min_height;
	toplevel->anchored = edges & (WLR_EDGE_LEFT | WLR_EDGE_TOP);
	toplevel->anchor_right = box->x + box->width;
	toplevel->anchor_bottom = box->y + box->height;
	qoo_audience_prompt(toplevel->output, toplevel->desktop);
	toplevel->anchor_serial = wlr_xdg_toplevel_set_size(toplevel->xdg_toplevel,
		width > 1 ? width : 1, height > 1 ? height : 1);
	qoo_arrange_changed_of(toplevel);
}

/* What of a window's frame is at a point: its title bar, one of the buttons
 * there, or a resize border. */
void qoo_frame_hit(struct qoo_toplevel *toplevel, double lx, double ly,
		struct qoo_hit *hit) {
	hit->toplevel = toplevel;
	struct wlr_box box;
	qoo_toplevel_frame_box(hit->toplevel, &box);
	int title = titlebar_height(hit->toplevel), b = border_width(hit->toplevel);
	struct wlr_box tab;
	if (qoo_frame_tab(toplevel, &tab) && wlr_box_contains_point(&tab, lx, ly)) {
		hit->part = QOO_HIT_TITLEBAR; // (it is as good as one)
		return;
	}
	if (title > 0 && ly >= box.y + b && ly < box.y + b + title &&
			lx >= box.x + b && lx < box.x + box.width - b) {
		hit->part = QOO_HIT_TITLEBAR;
		hit->control = qoo_frame_control_at(toplevel, lx - box.x - b);
		return;
	}
	hit->part = QOO_HIT_BORDER;
	const int corner = 14;
	if (lx < box.x + corner) hit->edges |= WLR_EDGE_LEFT;
	if (lx >= box.x + box.width - corner) hit->edges |= WLR_EDGE_RIGHT;
	if (ly < box.y + corner) hit->edges |= WLR_EDGE_TOP;
	if (ly >= box.y + box.height - corner) hit->edges |= WLR_EDGE_BOTTOM;
}

/* Which window is under a point: its content, title bar, or resize border. */
static bool hit_test_windows(struct qoo_server *server,
		struct qoo_shadow *view, double lx, double ly, struct qoo_hit *hit) {
	double sx, sy;
	struct wlr_scene_node *node = wlr_scene_node_at(&server->layer_windows->node,
		lx + (view ? view->dx : 0), ly + (view ? view->dy : 0), &sx, &sy);
	struct qoo_output *output = node || view ? NULL : qoo_output_at(server, lx, ly);
	if (output && qoo_plane_copying(output)) {
		/* What is seen here are copies: which of the windows is that? */
		struct qoo_map map;
		qoo_plane_map(output, output->desktop, &map);
		lx = (lx - map.x) / map.zoom;
		ly = (ly - map.y) / map.zoom;
		node = wlr_scene_node_at(&qoo_plane_tree(output)->node, lx, ly, &sx, &sy);
	}
	if (!node) {
		return false;
	}
	hit->toplevel = qoo_toplevel_from_node(node);
	if (!hit->toplevel || qoo_toplevel_view(hit->toplevel) != view) {
		hit->toplevel = NULL;
		return false;
	}
	if (node->type == WLR_SCENE_NODE_BUFFER) {
		struct wlr_scene_surface *scene_surface =
			wlr_scene_surface_try_from_buffer(wlr_scene_buffer_from_node(node));
		if (scene_surface) {
			hit->part = QOO_HIT_SURFACE;
			hit->surface = scene_surface->surface;
			hit->node = node;
			hit->sx = sx;
			hit->sy = sy;
			return true;
		} else if (qoo_handoff_is(hit->toplevel, node)) {
			hit->part = QOO_HIT_TITLEBAR;
			hit->control = QOO_CONTROL_HANDOFF;
			return true;
		}
	}
	qoo_frame_hit(hit->toplevel, lx, ly, hit);
	return true;
}

/* A frame is thin. Whoever is just outside it may take hold of it as well, of the front one
 * there; but not across what is in front of that. True: `hit` is that now. */
bool qoo_hit_beside(struct qoo_server *server, struct qoo_shadow *view,
		double lx, double ly, struct qoo_hit *hit) {
	struct qoo_output *output = view ? view->output : qoo_output_at(server, lx, ly);
	if (!output || (hit->part != QOO_HIT_NONE && !hit->toplevel &&
			(!hit->layer || hit->layer->layer_surface->current.layer >=
				ZWLR_LAYER_SHELL_V1_LAYER_TOP))) {
		return false; // (a menu, a message, the bar)
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel == hit->toplevel) {
			return false;
		} else if (toplevel->widget || toplevel->fullscreen || !qoo_toplevel_visible(toplevel) ||
				toplevel->tile != QOO_TILE_NONE || qoo_toplevel_view(toplevel) != view) {
			continue;
		}
		struct qoo_map map;
		struct wlr_box box;
		qoo_toplevel_map(toplevel, &map);
		double x = (lx - map.x) / map.zoom, y = (ly - map.y) / map.zoom;
		double reach = QOO_BESIDE / map.zoom;
		qoo_toplevel_frame_box(toplevel, &box);
		if (x >= box.x - reach && x < box.x + box.width + reach && y >= box.y - reach &&
				y < box.y + box.height + reach) {
			*hit = (struct qoo_hit){0};
			qoo_frame_hit(toplevel, x, y, hit);
			return true;
		}
	}
	return false;
}

/* What is under a point, from the top of the stack down. */
bool qoo_hit_test(struct qoo_server *server, struct qoo_shadow *view,
		double lx, double ly, struct qoo_hit *hit) {
	memset(hit, 0, sizeof(*hit));
	if (view) {
		/* On a desktop out of sight there is that desktop and no more: its
		 * launchers, its panel, its windows. */
		hit->launcher_owner = qoo_launcher_at(server, view, lx, ly);
		if (hit->launcher_owner) {
			hit->part = QOO_HIT_LAUNCHER;
			return true;
		}
		if (qoo_panel_contains(server, view, lx, ly)) {
			hit->part = QOO_HIT_PANEL;
			return true;
		}
		if (hit_test_windows(server, view, lx, ly, hit)) {
			return true;
		}
		memset(hit, 0, sizeof(*hit));
		return false;
	}
	if (qoo_layer_hit_test(server, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, lx, ly, hit)) {
		return true;
	}
	hit->toast_id = qoo_notify_at(server, lx, ly);
	if (hit->toast_id) {
		hit->part = QOO_HIT_TOAST;
		return true;
	}
	if (qoo_visit_at(server, lx, ly)) {
		hit->part = QOO_HIT_BARRED; // (for whoever that is not for; see qoo_visit_under)
		return true;
	}
	hit->launcher_owner = qoo_launcher_at(server, NULL, lx, ly);
	if (hit->launcher_owner) {
		hit->part = QOO_HIT_LAUNCHER;
		return true;
	}
	if (qoo_panel_contains(server, NULL, lx, ly)) {
		hit->part = QOO_HIT_PANEL;
		return true;
	}
	if (qoo_layer_hit_test(server, ZWLR_LAYER_SHELL_V1_LAYER_TOP, lx, ly, hit)) {
		return true;
	}
	if (qoo_plane_map_at(server, lx, ly)) {
		hit->part = QOO_HIT_MAP;
		return true;
	}
	if (hit_test_windows(server, NULL, lx, ly, hit) ||
			qoo_layer_hit_test(server, ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM, lx, ly, hit) ||
			qoo_layer_hit_test(server, ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND, lx, ly, hit)) {
		return true;
	}
	memset(hit, 0, sizeof(*hit));
	return false;
}

/* ---- frame (what is drawn in it: frame.c) ------------------------------- */

/* The scale things are drawn at has changed: redraw this window's frame. */
void qoo_toplevel_redraw(struct qoo_toplevel *toplevel) {
	qoo_toplevel_refresh_focus(toplevel);
}

static void toplevel_layout(struct qoo_toplevel *toplevel);

/* What frames look like is another now, and a title bar is so much taller: what is in it stays
 * as large as it was, unless it fills a part of the screen. Then it is once it floats again,
 * also where it goes when the screen it had is back. */
void qoo_toplevel_relook(struct qoo_toplevel *toplevel, int taller) {
	if (!toplevel->mapped) {
		return;
	}
	if (toplevel->ssd && !toplevel->widget) {
		/* (Full screen and tiled, it goes back to its tile first, which is as large as ever.) */
		if (toplevel->tile != QOO_TILE_NONE) {
			toplevel->saved.height += taller;
		} else if (toplevel->fullscreen) {
			toplevel->unfull.height += taller;
		}
		if (toplevel->home.tile != QOO_TILE_NONE) {
			toplevel->home.saved.height += taller;
		} else if (toplevel->home.fullscreen) {
			toplevel->home.unfull.height += taller;
		}
	}
	if (toplevel->ssd && toplevel->title_h != titlebar_height(toplevel) &&
			toplevel->tile != QOO_TILE_NONE) {
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		frame.height -= titlebar_height(toplevel) - toplevel->title_h;
		qoo_toplevel_set_frame_box(toplevel, &frame);
	}
	toplevel_layout(toplevel);
	if (taller < 0 && toplevel->ssd && toplevel->output && !toplevel->output->home &&
			toplevel->tree->node.y < toplevel->output->usable.y &&
			toplevel->tile == QOO_TILE_NONE && !toplevel->fullscreen) {
		qoo_toplevel_refit(toplevel);
	}
	qoo_toplevel_refresh_focus(toplevel);
}

/* Colour the frame for whoever is focused on this window, and tell the app
 * whether it is active. Several cursors may be focused on one window. */
static void refresh_focus(struct qoo_toplevel *toplevel) {
	struct qoo_server *server = toplevel->server;
	struct qoo_cursor *cursor, *latest = NULL;
	int count = 0;

	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->focus != toplevel) {
			continue;
		}
		if (!latest || cursor->focus_seq > latest->focus_seq) {
			latest = cursor;
		}
		count++;
	}

	memcpy(toplevel->frame_color, latest ? latest->color : color_unfocused,
		sizeof(toplevel->frame_color));
	qoo_frame_whose(toplevel);
	qoo_widget_focused(toplevel);

	if (toplevel->xdg_toplevel->base->initialized) {
		wlr_xdg_toplevel_set_activated(toplevel->xdg_toplevel, count > 0);
	}
}

void qoo_toplevel_refresh_focus(struct qoo_toplevel *toplevel) {
	refresh_focus(toplevel);
	qoo_panel_update(toplevel->server);
}

/* Somebody came to it or left it, and nothing else is new: less of the bars is. */
void qoo_toplevel_entered(struct qoo_toplevel *toplevel) {
	refresh_focus(toplevel);
	qoo_panel_who(toplevel->server);
}

static void toplevel_layout(struct qoo_toplevel *toplevel) {
	struct wlr_xdg_surface *xdg_surface = toplevel->xdg_toplevel->base;
	struct wlr_box geo = xdg_surface->geometry;
	if (geo.width <= 0 || geo.height <= 0) {
		geo.x = geo.y = 0;
		geo.width = xdg_surface->surface->current.width;
		geo.height = xdg_surface->surface->current.height;
	}
	int b = border_width(toplevel), t = titlebar_height(toplevel);
	int w = geo.width, h = geo.height;
	int outer_w = w + 2 * b, outer_h = h + t + 2 * b;
	bool resized = w != toplevel->content_w || t != toplevel->title_h ||
		b != toplevel->border_w;
	bool other = resized || h != toplevel->content_h;
	if (toplevel->anchored) {
		int x = toplevel->anchored & WLR_EDGE_LEFT ?
			toplevel->anchor_right - outer_w : toplevel->tree->node.x;
		int y = toplevel->anchored & WLR_EDGE_TOP ?
			toplevel->anchor_bottom - outer_h : toplevel->tree->node.y;
		wlr_scene_node_set_position(&toplevel->tree->node, x, y);
		if ((int32_t)(xdg_surface->current.configure_serial -
				toplevel->anchor_serial) >= 0) {
			toplevel->anchored = 0; // (that was the last size asked for)
		}
	}

	/* The scene helper shifts the surface by its geometry offset. The frame
	 * is ours, also around an app that draws its own title bar: keep the
	 * app's shadow margin off it. Popups are siblings of content_tree and
	 * may extend past the frame. */
	wlr_scene_node_set_position(&toplevel->surface_tree->node, b, b + t);
	if (!toplevel->widget) {
		wlr_scene_subsurface_tree_set_clip(&toplevel->content_tree->node, &geo);
	}

	toplevel->content_w = w;
	toplevel->content_h = h;
	toplevel->title_h = t;
	toplevel->border_w = b;
	if (other) { // (with its new size: it may be over the edge of its screen now)
		qoo_arrange_changed_of(toplevel);
	}
	qoo_frame_layout(toplevel, w, t, b, resized);
	if (other && toplevel->veil) {
		qoo_toplevel_dim(toplevel);
	}
}

/* The window it is a dialog of, or NULL. */
struct qoo_toplevel *qoo_toplevel_parent(struct qoo_toplevel *toplevel) {
	struct wlr_xdg_toplevel *parent = toplevel->xdg_toplevel->parent;
	struct wlr_scene_tree *tree = parent ? parent->base->data : NULL;
	struct qoo_toplevel *above = tree ? tree->node.data : NULL;
	return above && above->kind == QOO_NODE_TOPLEVEL ? above : NULL;
}

/* Is it a dialog of that one, or of one that is? */
bool qoo_toplevel_belongs(struct qoo_toplevel *toplevel, struct qoo_toplevel *to) {
	struct wlr_xdg_toplevel *each = toplevel->xdg_toplevel->parent;
	while (each && each != to->xdg_toplevel) {
		each = each->parent;
	}
	return each != NULL;
}

/* The desktop it is drawn on: one that is on all of them, on the one that shows. */
static int drawn_on(struct qoo_toplevel *toplevel) {
	return toplevel->sticky && toplevel->output ? toplevel->output->desktop :
		toplevel->desktop;
}

/* Can one of the two be in front of the other? */
static bool together(struct qoo_toplevel *one, struct qoo_toplevel *two) {
	return one->mapped && two->mapped && !one->minimized && !two->minimized &&
		one->output == two->output && drawn_on(one) == drawn_on(two);
}

/* What has to be answered before anything else is done in that window, if it is there
 * with it for this cursor to answer: a dialog that says so of itself, or what that asks
 * in turn. A NULL cursor checks for a question regardless of who can answer it.
 * Returns NULL when there is none. */
struct qoo_toplevel *qoo_toplevel_asks(struct qoo_toplevel *toplevel,
		struct qoo_cursor *cursor) {
	struct qoo_toplevel *asks = NULL, *each;
	for (int depth = 0; depth < 16; depth++) {
		struct qoo_toplevel *of = asks ? asks : toplevel;
		wl_list_for_each(each, &toplevel->server->toplevels, link) {
			struct wlr_xdg_dialog_v1 *dialog = each->xdg_toplevel->parent == of->xdg_toplevel ?
				wlr_xdg_dialog_v1_try_from_wlr_xdg_toplevel(each->xdg_toplevel) : NULL;
			if (dialog && dialog->modal && together(each, of) &&
					(!cursor || !qoo_cursor_kept_from(cursor, each))) {
				break;
			}
		}
		if (&each->link == &toplevel->server->toplevels) {
			break;
		}
		asks = each;
	}
	return asks;
}

/* Is it above the windows that are not pinned on top: is it pinned itself, or a
 * dialog of one that is? */
bool qoo_toplevel_over(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *each = toplevel;
	while (each && !(each->on_top && (each == toplevel || together(each, toplevel)))) {
		each = each->xdg_toplevel->parent ? qoo_toplevel_parent(each) : NULL;
	}
	return each != NULL;
}

/* A window and the dialogs that are there with it, each after what it belongs to. */
static int family(struct qoo_toplevel *toplevel, struct qoo_toplevel *first,
		struct qoo_toplevel **out, int n) {
	if (toplevel == first || together(toplevel, first)) {
		out[n++] = toplevel;
	}
	struct qoo_toplevel *other;
	wl_list_for_each_reverse(other, &first->server->toplevels, link) {
		if (other->xdg_toplevel->parent == toplevel->xdg_toplevel) {
			n = family(other, first, out, n);
		}
	}
	return n;
}

static int place_in(struct qoo_toplevel *toplevel, struct qoo_toplevel **all, int n) {
	for (int i = 0; i < n; i++) {
		if (all[i] == toplevel) {
			return i;
		}
	}
	return -1;
}

/* Put every dialog before the window it belongs to: what an app asks is not to be
 * lost behind the window that waits for the answer. (The front one is the first.)
 * `anywhere`: they are all in one picture; else it is by where they are drawn. */
void qoo_toplevels_ask_first(struct qoo_toplevel **order, int n, bool anywhere) {
	bool again = true;
	for (int depth = 0; again && depth <= n; depth++) {
		again = false;
		for (int i = 1; i < n; i++) {
			/* (One between them may be somewhere else.) */
			struct qoo_toplevel *it = order[i], *parent = qoo_toplevel_parent(it);
			while (parent && !(anywhere ? place_in(parent, order, n) >= 0 :
					together(it, parent))) {
				parent = qoo_toplevel_parent(parent);
			}
			int at = parent ? place_in(parent, order, i) : -1;
			if (at >= 0) {
				memmove(order + at + 1, order + at, (size_t)(i - at) * sizeof(*order));
				order[at] = it;
				again = true; // (it may have dialogs of its own)
			}
		}
	}
}

/* Draw it where it is in that order. (The same as before is no work.) */
static void stack(struct qoo_toplevel **order, int i) {
	struct wlr_scene_node *node = &order[i]->tree->node;
	for (int k = i - 1; k >= 0; k--) {
		if (order[k]->tree->node.parent == node->parent) {
			wlr_scene_node_place_below(node, &order[k]->tree->node);
			return;
		}
	}
	wlr_scene_node_raise_to_top(node);
}

/* Every window where it belongs: `first` (may be NULL) in front, with its dialogs;
 * above it the ones that are pinned on top, with theirs; and the others as they were, the
 * widgets last.
 * `old`, `order`: as they are in the list, and as they are to be. */
static int in_order(struct qoo_server *server, struct qoo_toplevel *first,
		struct qoo_toplevel **old, struct qoo_toplevel **order) {
	int count = wl_list_length(&server->toplevels), n = 0, all = 0;
	struct qoo_toplevel *each, *raised[count + 1], *group[count + 1];
	wl_list_for_each(each, &server->toplevels, link) {
		old[all++] = each;
	}
	int ngroup = first ? family(first, first, group, 0) : 0;
	for (int i = ngroup - 1; i >= 0; i--) {
		raised[n++] = group[i];
	}
	for (int i = 0; i < all; i++) {
		if (place_in(old[i], group, ngroup) < 0) {
			raised[n++] = old[i];
		}
	}
	int over[count + 1];
	for (int i = 0; i < n; i++) {
		over[i] = qoo_toplevel_over(raised[i]) ? 1 : raised[i]->widget ? -1 : 0;
	}
	n = 0;
	for (int above = 1; above >= -1; above--) {
		for (int i = 0; i < all; i++) {
			if (over[i] == above) {
				order[n++] = raised[i];
			}
		}
	}
	qoo_toplevels_ask_first(order, n, false);
	return n;
}

/* The windows, the front one first, also while the list has yet to be put in order.
 * That stays as it is, for whoever is going through it. (`order` has room for as many
 * as there are, and one more.) */
int qoo_toplevels_in_order(struct qoo_server *server, struct qoo_toplevel **order) {
	struct qoo_toplevel *old[wl_list_length(&server->toplevels) + 1];
	return in_order(server, NULL, old, order);
}

/* Is that not all on this screen? */
static bool beyond(const struct wlr_box *where, struct qoo_output *output) {
	struct wlr_box part;
	return !wlr_box_intersection(&part, where, &output->box) || !wlr_box_equal(&part, where);
}

/* Are both drawn on the screens, and in the same place, where one of them is over the
 * edge of its own? Then where is that? */
static bool hangs_over(struct qoo_toplevel *one, struct qoo_toplevel *two,
		struct wlr_box *where) {
	struct wlr_scene_tree *on = one->server->layer_windows;
	struct wlr_box a, b;
	if (!one->tree->node.enabled || !two->tree->node.enabled || !one->output || !two->output ||
			one->tree->node.parent != on || two->tree->node.parent != on) {
		return false;
	}
	qoo_toplevel_frame_box(one, &a);
	qoo_toplevel_frame_box(two, &b);
	return wlr_box_intersection(where, &a, &b) &&
		(beyond(where, one->output) || beyond(where, two->output));
}

/* Only where that is another order than before is a picture out of date by it. False:
 * it was in order. (The list is made anew: not while somebody goes through it.) */
static bool order_put(struct qoo_server *server, struct qoo_toplevel *first) {
	int count = wl_list_length(&server->toplevels);
	struct qoo_toplevel *old[count + 1], *order[count + 1];
	int n = in_order(server, first, old, order);
	struct wlr_box over;
	if (!memcmp(order, old, (size_t)n * sizeof(*order))) {
		return false;
	}
	for (int i = 0; i < n; i++) {
		wl_list_remove(&order[i]->link);
		wl_list_insert(server->toplevels.prev, &order[i]->link);
		stack(order, i);
	}
	for (int i = 0; i < n; i++) {
		bool known = !qoo_toplevel_visible(order[i]); // (or not to be seen)
		for (int k = 0; k < i && !known; k++) {
			known = together(order[k], order[i]);
		}
		bool moved = false;
		for (int k = i, at = 0; k < n && !known; k++) {
			if (k == i || together(order[k], order[i])) {
				while (old[at] != order[i] && !together(old[at], order[i])) {
					at++;
				}
				moved = moved || old[at] != order[k];
				at++;
			}
		}
		if (moved) {
			qoo_arrange_changed_of(order[i]);
		}
	}
	/* (And where one hangs over the edge of its screen, onto one of the next.) */
	int was[count + 1];
	for (int i = 0; i < n; i++) {
		was[i] = place_in(order[i], old, n);
	}
	for (int i = 0; i < n; i++) {
		for (int k = i + 1; k < n; k++) {
			if (was[i] > was[k] && hangs_over(order[i], order[k], &over)) {
				qoo_arrange_changed_at(server, &over);
			}
		}
	}
	qoo_audience_touch(server); // (there may be others beside one in their picture)
	return true;
}

static void order_mend(void *data) {
	struct qoo_server *server = data;
	server->order_idle = NULL;
	if (order_put(server, NULL)) {
		qoo_covered_update(server);
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			qoo_cursor_update_pointer(cursor, qoo_now_msec());
		}
	}
}

/* A window has come to others, or gone from them, or is a dialog of another one now.
 * Whoever did that may be doing it to all of them, one after the other: they are put
 * in order when that is done. */
static void order_soon(struct qoo_server *server) {
	if (!server->order_idle) {
		server->order_idle = wl_event_loop_add_idle(server->loop, order_mend, server);
	}
}

/* Put a window in front, and its dialogs before it. */
void qoo_toplevel_raise(struct qoo_toplevel *toplevel) {
	if (toplevel->mapped) {
		order_put(toplevel->server, toplevel);
		qoo_covered_update(toplevel->server);
	}
}

/* Keep a window above the ones that are not pinned, or stop. */
void qoo_toplevel_set_on_top(struct qoo_toplevel *toplevel, bool on_top) {
	if (!toplevel->mapped || toplevel->on_top == on_top) {
		return;
	}
	toplevel->on_top = on_top;
	qoo_toplevel_raise(toplevel);
	qoo_arrange_changed_of(toplevel);
	qoo_toplevel_refresh_focus(toplevel);
}

/* Show a window on every desktop of its screen, or only on one again. */
void qoo_toplevel_set_sticky(struct qoo_toplevel *toplevel, bool sticky) {
	if (!toplevel->mapped || toplevel->sticky == sticky) {
		return;
	}
	struct qoo_map map;
	qoo_toplevel_map(toplevel, &map);
	toplevel->sticky = sticky;
	if (toplevel->output) {
		toplevel->desktop = sticky ? toplevel->output->desktop : qoo_output_front(toplevel->output);
	}
	if (sticky) {
		/* (From an infinite desktop onto the glass, where it is seen; and
		 * back.) */
		struct wlr_scene_node *node = &toplevel->tree->node;
		wlr_scene_node_set_position(node, (int)(map.x + node->x * map.zoom),
			(int)(map.y + node->y * map.zoom));
	} else {
		struct wlr_scene_node *node = &toplevel->tree->node;
		qoo_toplevel_map(toplevel, &map);
		wlr_scene_node_set_position(node, (int)((node->x - map.x) / map.zoom),
			(int)((node->y - map.y) / map.zoom));
	}
	qoo_toplevel_update_visibility(toplevel);
	qoo_desktop_drop_strays(toplevel->server);
	qoo_toplevel_refresh_focus(toplevel);
}

/* ---- tiles: halves, quarters and thirds of a screen --------------------- */

static const char *const tile_names[QOO_TILE_COUNT] = {"none", "maximized",
	"left", "right", "top-left", "top-right", "bottom-left", "bottom-right",
	"top", "bottom", "left-third", "middle-third", "right-third"};

const char *qoo_tile_name(enum qoo_tile tile) {
	return tile < QOO_TILE_COUNT ? tile_names[tile] : "none";
}

enum qoo_tile qoo_tile_by_name(const char *name) {
	if (!strcmp(name, "max")) {
		return QOO_TILE_MAXIMIZED;
	}
	for (int i = 0; i < QOO_TILE_COUNT; i++) {
		if (!strcmp(name, tile_names[i])) {
			return i;
		}
	}
	return QOO_TILE_NONE;
}

static bool tile_is_left(enum qoo_tile t) {
	return t == QOO_TILE_LEFT || t == QOO_TILE_TOP_LEFT || t == QOO_TILE_BOTTOM_LEFT;
}

static bool tile_is_right(enum qoo_tile t) {
	return t == QOO_TILE_RIGHT || t == QOO_TILE_TOP_RIGHT || t == QOO_TILE_BOTTOM_RIGHT;
}

static bool tile_is_top(enum qoo_tile t) {
	return t == QOO_TILE_TOP_LEFT || t == QOO_TILE_TOP_RIGHT || t == QOO_TILE_TOP;
}

static bool tile_is_bottom(enum qoo_tile t) {
	return t == QOO_TILE_BOTTOM_LEFT || t == QOO_TILE_BOTTOM_RIGHT || t == QOO_TILE_BOTTOM;
}

static bool tile_is_third(enum qoo_tile t) {
	return t >= QOO_TILE_LEFT_THIRD && t <= QOO_TILE_RIGHT_THIRD;
}

/* The part of `area` a tile takes. */
void qoo_tile_box(const struct wlr_box *area, enum qoo_tile tile,
		struct wlr_box *box) {
	*box = *area;
	if (tile_is_left(tile)) {
		box->width = area->width / 2;
	} else if (tile_is_right(tile)) {
		box->x += area->width / 2;
		box->width -= area->width / 2;
	} else if (tile_is_third(tile)) {
		int which = tile - QOO_TILE_LEFT_THIRD;
		box->x += area->width * which / 3;
		box->width = area->width * (which + 1) / 3 - area->width * which / 3;
	}
	if (tile_is_top(tile)) {
		box->height = area->height / 2;
	} else if (tile_is_bottom(tile)) {
		box->y += area->height / 2;
		box->height -= area->height / 2;
	}
}

/* Is there room for three windows side by side on its screen? (On an ordinary one a third
 * is too narrow for most of what is in a window.) */
bool qoo_toplevel_thirds(struct qoo_toplevel *toplevel) {
	const struct wlr_box *area = toplevel->output ? &toplevel->output->usable : NULL;
	return area && area->width >= 1800 && area->width >= 2 * area->height;
}

/*
 * Where an arrow key takes a tiled window. A half goes to its quarters with
 * Up and Down, a quarter goes back to its half, or across to the other
 * side; and from a quarter the same key once more gives the whole of the top or
 * bottom. Where there is room for thirds a half becomes one with the key that made it,
 * and that goes from side to side, and back to what the window was. Returns the same
 * tile where the arrow means something else.
 */
enum qoo_tile qoo_toplevel_step(struct qoo_toplevel *toplevel, int dx, int dy) {
	enum qoo_tile tile = toplevel->tile;
	bool left = tile_is_left(tile), right = tile_is_right(tile);
	bool top = tile_is_top(tile), bottom = tile_is_bottom(tile);
	if (dx && tile_is_third(tile)) {
		tile += dx;
		return tile_is_third(tile) ? tile : QOO_TILE_NONE;
	}
	if (dx && qoo_toplevel_thirds(toplevel) &&
			tile == (dx < 0 ? QOO_TILE_LEFT : QOO_TILE_RIGHT)) {
		return dx < 0 ? QOO_TILE_LEFT_THIRD : QOO_TILE_RIGHT_THIRD;
	}
	if (dx && (tile == QOO_TILE_TOP || tile == QOO_TILE_BOTTOM)) {
		return top ? (dx < 0 ? QOO_TILE_TOP_LEFT : QOO_TILE_TOP_RIGHT) :
			(dx < 0 ? QOO_TILE_BOTTOM_LEFT : QOO_TILE_BOTTOM_RIGHT);
	}
	if (!left && !right) {
		return tile;
	}
	if (dy < 0) {
		return bottom ? (left ? QOO_TILE_LEFT : QOO_TILE_RIGHT) :
			top ? QOO_TILE_TOP : (left ? QOO_TILE_TOP_LEFT : QOO_TILE_TOP_RIGHT);
	} else if (dy > 0) {
		return top ? (left ? QOO_TILE_LEFT : QOO_TILE_RIGHT) :
			bottom ? QOO_TILE_BOTTOM : (left ? QOO_TILE_BOTTOM_LEFT : QOO_TILE_BOTTOM_RIGHT);
	} else if ((dx < 0 && right) || (dx > 0 && left)) {
		if (top) {
			return left ? QOO_TILE_TOP_RIGHT : QOO_TILE_TOP_LEFT;
		} else if (bottom) {
			return left ? QOO_TILE_BOTTOM_RIGHT : QOO_TILE_BOTTOM_LEFT;
		}
	}
	return tile;
}

static bool toplevel_being_dragged(struct qoo_toplevel *toplevel) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->grabbed == toplevel) {
			return true;
		}
	}
	return false;
}

static void toplevel_send_tile_state(struct qoo_toplevel *toplevel) {
	enum qoo_tile tile = toplevel->tile;
	wlr_xdg_toplevel_set_maximized(toplevel->xdg_toplevel,
		tile == QOO_TILE_MAXIMIZED);
	uint32_t edges = 0;
	if (tile != QOO_TILE_NONE && tile != QOO_TILE_MAXIMIZED) {
		/* (The sides of the screen that it is against.) */
		edges = (tile_is_right(tile) || tile == QOO_TILE_RIGHT_THIRD ||
				tile == QOO_TILE_MIDDLE_THIRD ? 0 : WLR_EDGE_LEFT) |
			(tile_is_left(tile) || tile == QOO_TILE_LEFT_THIRD ||
				tile == QOO_TILE_MIDDLE_THIRD ? 0 : WLR_EDGE_RIGHT) |
			(tile_is_bottom(tile) ? 0 : WLR_EDGE_TOP) | (tile_is_top(tile) ? 0 : WLR_EDGE_BOTTOM);
	}
	wlr_xdg_toplevel_set_tiled(toplevel->xdg_toplevel, edges);
}

/* Fill the screen, fill one half of it, or go back to floating. */
void qoo_toplevel_set_tile(struct qoo_toplevel *toplevel, enum qoo_tile tile) {
	if (!toplevel->mapped || toplevel->tile == tile || toplevel->fullscreen ||
			toplevel->widget || toplevel_being_dragged(toplevel)) {
		return;
	}
	struct wlr_box box;
	qoo_effect_reshape(toplevel);
	if (tile == QOO_TILE_NONE) {
		box = toplevel->saved;
	} else {
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		tile_area(toplevel, &box);
		if (box.width <= 0 || box.height <= 0) {
			qoo_effect_drop(toplevel);
			return;
		}
		if (toplevel->tile == QOO_TILE_NONE) {
			toplevel->saved = frame;
			/* If a size was asked for and the app has not caught up yet
			 * (it was just pulled free of a tile), remember that size. */
			struct wlr_xdg_toplevel_configure *asked =
				&toplevel->xdg_toplevel->scheduled;
			if (asked->width > 0 && asked->height > 0) {
				toplevel->saved.width = asked->width + 2 * QOO_BORDER;
				toplevel->saved.height = asked->height +
					titlebar_height(toplevel) + 2 * QOO_BORDER;
			}
		}
		struct wlr_box area = box;
		toplevel->tile_x = area.x;
		toplevel->tile_y = area.y;
		qoo_tile_box(&area, tile, &box);
	}
	toplevel->tile = tile;
	toplevel_send_tile_state(toplevel);
	qoo_toplevel_set_frame_box(toplevel, &box);
	qoo_effect_reshape_to(toplevel, &box);
}

/* How large a window may be there, frame and all: as its screen, less the bars. However
 * much of an infinite desktop there is to be seen, it is not to be larger than that; or,
 * for who has a screen of their own, than theirs. */
static void most_on(struct qoo_output *output, int desktop, struct qoo_cursor *owner,
		int *width, int *height) {
	*width = output->usable.width;
	*height = output->usable.height;
	if (owner && owner->own && qoo_plane_on(output, desktop)) {
		struct wlr_box room;
		qoo_cursor_glass_area(owner, 0, 0, &room);
		*width = room.width;
		*height = room.height;
	}
}

/* Have its app know that, so that what it opens by itself fits. (Only what is news: each
 * time, it draws the window anew.) */
static void tell_most(struct qoo_toplevel *toplevel, int width, int height) {
	width -= 2 * QOO_BORDER;
	height -= 2 * QOO_BORDER + (toplevel->ssd ? qoo_look()->bar : 0);
	if (!toplevel->widget && width > 0 && height > 0 &&
			(width != toplevel->most_w || height != toplevel->most_h)) {
		toplevel->most_w = width;
		toplevel->most_h = height;
		wlr_xdg_toplevel_set_bounds(toplevel->xdg_toplevel, width, height);
	}
}

/*
 * The room for windows has changed (a screen was resized or rescaled, a bar
 * appeared): fit tiled windows to it again and pull stranded ones back.
 */
void qoo_toplevel_reflow(struct qoo_server *server) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		qoo_toplevel_refit(toplevel);
	}
}

/* A temporary move for a smaller home isn't a decision about where to
 * keep this window. A move by hand, even on the small screen, is. */
void qoo_home_original(struct qoo_toplevel *w, int *x, int *y) {
	if (w->fitted.home && w->output && w->fitted.home == w->output->home &&
			*x == w->fitted.x && *y == w->fitted.y) {
		*x = w->fitted.from_x;
		*y = w->fitted.from_y;
	}
}

static void fit_at_home(struct qoo_toplevel *w, struct wlr_box *box) {
	const struct wlr_box *area = &w->output->usable;
	qoo_home_original(w, &box->x, &box->y);
	w->fitted.home = 0;
	/* Leave even a partly visible window where it was if its top can
	 * still be reached. A widget has no title bar to pull it by. */
	if (box->x + box->width >= 80 && box->x <= area->width - 80 &&
			box->y >= area->y && box->y <= area->y + area->height - qoo_look()->bar - QOO_BORDER &&
			(!w->widget || wlr_box_contains_point(area, box->x + box->width - 1,
				box->y + box->height - 1))) return;
	w->fitted.from_x = box->x;
	w->fitted.from_y = box->y;
	put_inside(box, area);
	w->fitted.x = box->x;
	w->fitted.y = box->y;
	w->fitted.home = w->output->home;
}

/* One window: fit it to its screen as it is now. */
void qoo_toplevel_refit(struct qoo_toplevel *toplevel) {
	if (toplevel->mapped && toplevel->output) {
		tell_most(toplevel, toplevel->output->usable.width, toplevel->output->usable.height);
	}
	if (!toplevel->mapped || toplevel_being_dragged(toplevel) ||
			(qoo_toplevel_on_plane(toplevel) && toplevel->tile == QOO_TILE_NONE)) {
		return; // (on an infinite desktop, nothing is out of reach)
	}
	struct wlr_box frame, area, next;
	qoo_toplevel_frame_box(toplevel, &frame);
	tiled_area(toplevel, &area);
	if (area.width <= 0 || area.height <= 0) {
		return;
	}
	next = frame;
	bool home = toplevel->output && toplevel->output->home;
	if (home && !qoo_plane_on(toplevel->output, 0)) {
		if (toplevel->tile != QOO_TILE_NONE) {
			fit_at_home(toplevel, &toplevel->saved);
		} else if (toplevel->fullscreen) {
			fit_at_home(toplevel, &toplevel->unfull);
		} else {
			fit_at_home(toplevel, &next);
			/* Moving it should not ask the client to round its size again. */
			if (next.x != frame.x || next.y != frame.y) {
				wlr_scene_node_set_position(&toplevel->tree->node, next.x, next.y);
				qoo_arrange_changed_of(toplevel);
			}
			return;
		}
	}
	if (toplevel->fullscreen) {
		if (toplevel->output && !wlr_box_empty(&toplevel->output->box)) {
			next = home ? toplevel->output->usable : toplevel->output->box;
		}
	} else if (toplevel->tile != QOO_TILE_NONE) {
		qoo_tile_box(&area, toplevel->tile, &next);
	} else {
		/* Keep the title bar where a pointer can reach it. */
		int reach = 80;
		if (next.x + next.width < area.x + reach) {
			next.x = area.x + reach - next.width;
		}
		if (next.x > area.x + area.width - reach) {
			next.x = area.x + area.width - reach;
		}
		if (next.y > area.y + area.height - qoo_look()->bar - QOO_BORDER) {
			next.y = area.y + area.height - qoo_look()->bar - QOO_BORDER;
		}
		int top = qoo_toplevel_move_top(toplevel, &area);
		if (next.y < top) {
			next.y = top;
		}
	}
	if (!wlr_box_equal(&next, &frame)) {
		qoo_toplevel_set_frame_box(toplevel, &next);
	}
}

void qoo_toplevel_toggle_maximize(struct qoo_toplevel *toplevel) {
	qoo_toplevel_set_tile(toplevel, toplevel->tile == QOO_TILE_MAXIMIZED ?
		QOO_TILE_NONE : QOO_TILE_MAXIMIZED);
}

/*
 * Which screens have a full-screen window on top? Those lose their panel and
 * the bars above windows until something else comes to the front. The window
 * stays as big as the screen either way.
 */
void qoo_covered_update(struct qoo_server *server) {
	order_soon(server); // (one may have come back to those it belongs with)
	qoo_desktop_sweep(server);
	qoo_views_covered(server);
	struct qoo_output *output;
	bool any = false;
	wl_list_for_each(output, &server->outputs, link) {
		bool full_top = false;
		struct qoo_toplevel *toplevel;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			if (toplevel->output == output && qoo_toplevel_showing(toplevel) &&
					!qoo_toplevel_over(toplevel)) {
				full_top = toplevel->fullscreen;
				break;
			}
		}
		/* A pointer pushed against the top edge brings the panel back for as
		 * long as some pointer stays on it. */
		bool peek = false;
		struct qoo_cursor *pointer;
		wl_list_for_each(pointer, &server->cursors, link) {
			double x = pointer->wlr_cursor->x, y = pointer->wlr_cursor->y;
			if (full_top && !pointer->guest && server->panel_height > 0 &&
					qoo_cursor_here(pointer) &&
					pointer->mode == QOO_MODE_PASSTHROUGH &&
					wlr_box_contains_point(&output->box, x, y) &&
					(y < output->box.y + 2 ||
					(output->peek && y < output->box.y + server->panel_height))) {
				peek = true;
			}
		}
		output->full_top = full_top;
		output->peek = peek;
		any = any || full_top;
		bool covered = full_top && !peek;
		if (covered == output->covered) {
			continue;
		}
		output->covered = covered;
		qoo_arrange_changed(server, output);
		qoo_panel_covered(output);
		qoo_layer_covered(output);
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			qoo_cursor_update_pointer(cursor, qoo_now_msec());
		}
	}
	server->any_full_top = any;
}

/* Would it get a desktop to itself, if it filled the screen? As on a Mac it does, if
 * that is not turned off, and always if it is on an infinite one: it would be in the way
 * of the rest there. (Not if it is on every desktop, or if there are as many as can be.) */
bool qoo_toplevel_full_apart(struct qoo_toplevel *toplevel) {
	return (toplevel->server->fullscreen_desktop || qoo_toplevel_on_plane(toplevel)) &&
		!toplevel->sticky && toplevel->output && toplevel->output->ndesktops < QOO_MAX_DESKTOPS;
}

/* Fill the whole screen with nothing around it, or go back to how it was.
 * `aside` is for when it is an agent's doing: the window may have a desktop
 * to itself, but no screen is turned to that, unless a person is in it. */
void qoo_toplevel_set_fullscreen(struct qoo_toplevel *toplevel, bool fullscreen,
		bool aside) {
	struct qoo_server *server = toplevel->server;
	if (!toplevel->mapped || toplevel->fullscreen == fullscreen || toplevel->widget ||
			toplevel_being_dragged(toplevel)) {
		return;
	}
	struct wlr_box box;
	bool apart = qoo_toplevel_full_apart(toplevel);
	if (fullscreen) {
		if (!toplevel->output || wlr_box_empty(&toplevel->output->box)) {
			return;
		}
		qoo_toplevel_frame_box(toplevel, &toplevel->unfull);
		struct wlr_xdg_toplevel_configure *asked =
			&toplevel->xdg_toplevel->scheduled;
		if (asked->width > 0 && asked->height > 0) {
			toplevel->unfull.width = asked->width + 2 * QOO_BORDER;
			toplevel->unfull.height = asked->height +
				titlebar_height(toplevel) + 2 * QOO_BORDER;
		}
		/* A screen of one's own always has its bar. */
		box = toplevel->output->home ? toplevel->output->usable : toplevel->output->box;
	} else {
		box = toplevel->unfull;
	}
	/* (It is seen to grow or shrink; the desktop it gets, or gives up, is not
	 * seen to turn as well.) */
	qoo_effect_reshape(toplevel);
	server->keep_still++;
	toplevel->fullscreen = fullscreen;
	if (fullscreen && apart) {
		/* Next to the one it was on; and it goes when it leaves full screen. */
		struct qoo_output *output = toplevel->output;
		bool showing = qoo_toplevel_on_current(toplevel);
		int made = qoo_desktop_insert(output, toplevel->desktop + 1, "",
			toplevel->id);
		if (made >= 0) {
			/* A program's cursor that is in it goes where it goes. */
			struct qoo_cursor *in;
			wl_list_for_each(in, &server->cursors, link) {
				if (in->focus == toplevel && qoo_cursor_roams(in)) {
					qoo_cursor_put(in, output, made);
				} else if (in->focus == toplevel) {
					aside = false;
				}
			}
			if (showing && !aside) {
				qoo_desktop_go(output, made, NULL, false);
			} else {
				qoo_views_sync(server);
				qoo_toplevel_update_visibility(toplevel);
			}
		}
	}
	wlr_xdg_toplevel_set_fullscreen(toplevel->xdg_toplevel, fullscreen);
	if (!fullscreen && toplevel->tile != QOO_TILE_NONE) {
		/* Back into its tile, on the screen as it is now. */
		struct wlr_box area;
		tiled_area(toplevel, &area);
		if (!wlr_box_empty(&area)) {
			qoo_tile_box(&area, toplevel->tile, &box);
		}
	}
	qoo_toplevel_set_frame_box(toplevel, &box);
	toplevel_layout(toplevel); // the frame goes, or comes back, right away
	if (fullscreen) {
		qoo_toplevel_raise(toplevel);
	}
	qoo_covered_update(server);
	server->keep_still--;
	qoo_effect_reshape_to(toplevel, &box);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	qoo_panel_update(server);
}

/* A tiled window is being dragged away by its title bar: shrink it back to
 * its floating size, keeping the same spot of the title bar under lx. */
void qoo_toplevel_float_for_drag(struct qoo_toplevel *toplevel, double lx) {
	if (toplevel->tile == QOO_TILE_NONE || toplevel->fullscreen) {
		return;
	}
	struct wlr_box box, next = toplevel->saved;
	qoo_toplevel_frame_box(toplevel, &box);
	double ratio = box.width > 0 ? (lx - box.x) / box.width : 0.5;
	ratio = ratio < 0 ? 0 : ratio > 1 ? 1 : ratio;
	next.x = (int)(lx - ratio * next.width);
	next.y = box.y;
	toplevel->tile = QOO_TILE_NONE;
	toplevel_send_tile_state(toplevel);
	qoo_toplevel_set_frame_box(toplevel, &next);
}

/* Hide a window without closing it; its panel button brings it back. */
void qoo_toplevel_set_minimized(struct qoo_toplevel *toplevel, bool minimized) {
	struct qoo_server *server = toplevel->server;
	if (!toplevel->mapped || toplevel->minimized == minimized || toplevel->widget) {
		return;
	}
	if (minimized) {
		qoo_effect_tuck(toplevel, true);
	}
	toplevel->minimized = minimized;
	qoo_toplevel_update_visibility(toplevel);
	if (!minimized) {
		qoo_toplevel_raise(toplevel);
		qoo_effect_tuck(toplevel, false);
	}
	if (minimized) {
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			qoo_cursor_forget_toplevel(cursor, toplevel);
		}
		qoo_toplevel_refresh_focus(toplevel);
		wl_list_for_each(cursor, &server->cursors, link) {
			qoo_cursor_update_pointer(cursor, qoo_now_msec());
		}
	}
	qoo_panel_update(server);
}

/* ---- who does a new window belong to? ---------------------------------- */

pid_t qoo_parent_pid(pid_t pid) {
	char path[64], buf[512];
	snprintf(path, sizeof(path), "/proc/%d/stat", (int)pid);
	FILE *f = fopen(path, "r");
	if (!f) {
		return 0;
	}
	size_t n = fread(buf, 1, sizeof(buf) - 1, f);
	fclose(f);
	buf[n] = '\0';
	char *paren = strrchr(buf, ')'); // the command name may contain anything
	int ppid = 0;
	if (!paren || sscanf(paren + 1, " %*c %d", &ppid) != 1) {
		return 0;
	}
	return ppid;
}

/* qoo_spawn_app runs the command through a shell. It can exec the
 * program, or wait for it as its immediate child. */
bool qoo_launch_process(struct qoo_launch *launch, pid_t pid) {
	return pid > 1 && launch->pid > 1 && (launch->pid == pid || qoo_parent_pid(pid) == launch->pid);
}

/* Did an agent start it, as far as its parents say? (Or a cursor that has gone: then nobody
 * knows.) */
bool qoo_agent_started(struct qoo_server *server, pid_t pid) {
	for (int depth = 0; depth < 32 && pid > 1; depth++, pid = qoo_parent_pid(pid)) {
		for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
			struct qoo_launch *launch = &server->spawns[i];
			if (launch->pid != pid) {
				continue;
			}
			struct qoo_cursor *cursor = qoo_cursor_by_id(server, launch->cursor_id);
			if (launch->orphan || !cursor || qoo_lent(cursor) ||
					(cursor->who && cursor->who->agent)) {
				return true;
			}
		}
	}
	return false;
}

/* What a program was started with, or "". `key` ends in "=". */
static const char *environ_of(pid_t pid, const char *key) {
	char path[64];
	snprintf(path, sizeof(path), "/proc/%d/environ", (int)pid);
	FILE *f = fopen(path, "r");
	if (!f) {
		return "";
	}
	static char buf[65536];
	size_t n = fread(buf, 1, sizeof(buf) - 1, f);
	fclose(f);
	buf[n] = '\0';
	for (size_t i = 0; i < n; i += strlen(buf + i) + 1) {
		if (strncmp(buf + i, key, strlen(key)) == 0) {
			return buf + i + strlen(key);
		}
	}
	return "";
}

/* Has this process windows that different people opened? */
static bool shared_by_several(struct qoo_server *server, pid_t pid, struct qoo_cseat *self) {
	struct qoo_toplevel *w;
	uint32_t by = 0;
	wl_list_for_each(w, &server->toplevels, link) {
		if (w->mapped && w->opened_by && w->cseat && w->cseat != self && w->cseat->pid == pid) {
			if (by && by != w->opened_by) {
				return true;
			}
			by = w->opened_by;
		}
	}
	return false;
}

/* The cursor that is there and started this program, or is in the one that
 * did (a terminal). */
static struct qoo_cursor *cursor_behind(struct qoo_server *server, pid_t pid,
		struct qoo_cseat *self) {
	int depth = 0;
	for (pid_t p = pid; p > 1 && depth < 32; p = qoo_parent_pid(p), depth++) {
		/* (One process can have windows of several people, as some terminals do. Whoever
		 * started it says nothing about those: who is in it does.) */
		bool several = shared_by_several(server, p, self);
		for (int i = 0; i < QOO_SPAWN_TABLE && !several; i++) {
			if (server->spawns[i].pid == p && server->spawns[i].cursor_id) {
				struct qoo_cursor *cursor =
					qoo_cursor_by_id(server, server->spawns[i].cursor_id);
				if (cursor) {
					return cursor;
				}
			}
		}
		struct qoo_cseat *other;
		wl_list_for_each(other, &server->cseats, link) {
			if (other == self || other->pid != p) {
				continue;
			}
			struct qoo_cursor *cursor = other->keyboard_owner ?
				other->keyboard_owner : other->pointer_owner;
			if (cursor) {
				return cursor;
			}
		}
	}
	return NULL;
}

struct qoo_cursor *qoo_cursor_for_pid(struct qoo_server *server, pid_t pid,
		struct qoo_cseat *self) {
	struct qoo_cursor *cursor = cursor_behind(server, pid, self);
	return cursor ? cursor : qoo_cursor_by_mark(server, environ_of(pid, "QOO_BY="));
}

/* D-Bus gives us a process, not a window. A command in a terminal
 * belongs with the terminal. A process with multiple mapped clients
 * is ambiguous. Several windows on the same connection are fine. */
bool qoo_notice_origin(struct qoo_server *server, pid_t pid,
		struct qoo_cseat **client, struct qoo_output **home) {
	*client = NULL;
	*home = NULL;
	for (int depth = 0; pid > 1 && depth < 32; pid = qoo_parent_pid(pid), depth++) {
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			if (w->mapped && w->cseat && w->cseat->pid == pid) {
				if (*client && *client != w->cseat) {
					return false;
				}
				*client = w->cseat;
			}
		}
		if (*client) {
			return true;
		}
		struct qoo_cseat *cs;
		wl_list_for_each(cs, &server->cseats, link) {
			if (cs->pid == pid) {
				return false;
			}
		}
		for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
			if (server->spawns[i].pid == pid) {
				*home = qoo_home_host(server, server->spawns[i].home);
				return !server->spawns[i].orphan && !server->spawns[i].used;
			}
		}
	}
	return false;
}

/* Was it started by a cursor that is no longer there? */
bool qoo_pid_orphan(struct qoo_server *server, pid_t pid) {
	int depth = 0;
	for (pid_t p = pid; p > 1 && depth < 32; p = qoo_parent_pid(p), depth++) {
		for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
			if (server->spawns[i].pid == p) {
				return server->spawns[i].orphan;
			}
		}
	}
	const char *by = environ_of(pid, "QOO_BY=");
	return by[0] && !qoo_cursor_by_mark(server, by);
}

/* Is this word of a launch a name for the app whose windows call themselves
 * `app_id`? ("mousepad" is, for org.xfce.mousepad; so is the whole of it.) */
static bool names_app(const char *word, size_t len, const char *app_id) {
	const char *last = strrchr(app_id, '.');
	last = last ? last + 1 : app_id;
	return len >= 3 && ((strlen(app_id) == len && !strncasecmp(word, app_id, len)) ||
		(strlen(last) == len && !strncasecmp(word, last, len)));
}

/* Does an app (by its desktop file's name, or the class it declares) have a
 * window open? */
bool qoo_app_has_window(struct qoo_server *server, const char *id, const char *wm_class) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		const char *app_id = toplevel->xdg_toplevel->app_id;
		if (!toplevel->xdg_toplevel->base->surface->mapped || !app_id || !app_id[0]) {
			continue;
		}
		if ((id && names_app(id, strlen(id), app_id)) ||
				(wm_class && names_app(wm_class, strlen(wm_class), app_id)) ||
				(id && names_app(app_id, strlen(app_id), id))) {
			return true;
		}
	}
	return false;
}

/* Is it this app that was started? (By its program's name, or its desktop file's.) */
static bool launch_names(const struct qoo_launch *launch, const char *app_id) {
	for (const char *word = launch->what; *word;) {
		size_t len = strcspn(word, " \t");
		const char *name = word;
		for (size_t k = 0; k < len; k++) {
			if (word[k] == '/') {
				name = word + k + 1; // (the program, not the way to it)
			}
		}
		size_t name_len = len - (size_t)(name - word);
		if (name_len > 8 && !strncmp(name + name_len - 8, ".desktop", 8)) {
			name_len -= 8;
		}
		if (names_app(name, name_len, app_id)) {
			return true;
		}
		word += len + strspn(word + len, " \t");
	}
	return false;
}

/*
 * An app that is already running opens a window. Usually that is the doing
 * of whoever is using it. But many apps are one program however often they
 * are started: start one a second time and the first opens the window. So
 * if another cursor has just launched something of this app's name, and
 * nothing has come of that launch yet, the window is that cursor's.
 */
static struct qoo_cursor *launched_elsewhere(struct qoo_toplevel *toplevel,
		struct qoo_cursor *owner, struct qoo_launch **direct, bool *by_name) {
	struct qoo_server *server = toplevel->server;
	const char *app_id = toplevel->xdg_toplevel->app_id;
	uint32_t now = qoo_now_msec();
	/* Wait until we have checked the token before spending a launch.
	 * The app may have inherited it through several wrappers. */
	bool ancestor[QOO_SPAWN_TABLE] = {0};
	int depth = 0;
	int matches = 0;
	for (pid_t p = toplevel->cseat->pid; p > 1 && depth < 32; p = qoo_parent_pid(p), depth++) {
		for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
			if (server->spawns[i].pid == p) {
				struct qoo_launch *l = &server->spawns[i];
				if (depth <= 1 && !toplevel->cseat->had_window && now - l->time <= QOO_REOPEN_MS) {
					if (!l->used || qoo_reopen_guessed(server, l)) {
						*direct = ++matches == 1 ? l : NULL;
					} else if (!depth) {
						/* A second connection from the same program gets
						 * its limits, without claiming another place. */
						toplevel->cseat->reopen_launch = l->number;
					}
				}
				ancestor[i] = true;
			}
		}
	}
	/* A wrapper such as qoo-app hands on the activation token but is
	 * not the app's parent. Only match a launch by the same owner. */
	if (!matches && owner && !toplevel->cseat->had_window && server->activation &&
			!toplevel->cseat->door && !toplevel->loan && !qoo_lent(owner)) {
		const char *name = environ_of(toplevel->cseat->pid, "XDG_ACTIVATION_TOKEN=");
		struct wlr_xdg_activation_token_v1 *token = name[0] ?
			wlr_xdg_activation_v1_find_token(server->activation, name) : NULL;
		struct qoo_launch *l = token ?
			qoo_launch_by_number(server, (uint32_t)(uintptr_t)token->data) : NULL;
		if (l && (!l->used || qoo_reopen_guessed(server, l)) &&
				l->reopen_id[0] && l->cursor_id == owner->id &&
				l->reopen_person == owner->who->id && now - l->time <= QOO_REOPEN_MS) {
			*direct = l;
			l->used = true;
		}
	}
	for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
		if (ancestor[i]) server->spawns[i].used = true;
	}
	if (!toplevel->cseat->had_window || !app_id || !app_id[0]) {
		return NULL;
	}
	if (toplevel->cseat->door && qoo_door_boxed(toplevel->cseat->door)) {
		return NULL; // (nobody else's launch gets into its container)
	}
	/* (If a person has just done something in the app, that is where it comes
	 * from, whatever an agent has started.) */
	struct qoo_cursor *actor = qoo_cseat_actor(toplevel->cseat);
	bool by_person = actor && !qoo_cursor_program(actor);
	int found = -1;
	for (int i = 0; i < QOO_SPAWN_TABLE; i++) {
		struct qoo_cursor *starter =
			qoo_cursor_by_id(server, server->spawns[i].cursor_id);
		if (by_person && starter && qoo_cursor_program(starter)) {
			continue;
		}
		if (server->spawns[i].used || !server->spawns[i].cursor_id ||
				server->spawns[i].boxed || // (nor does that agent's get out)
				!server->spawns[i].time || now - server->spawns[i].time > 5000 ||
				(owner && server->spawns[i].cursor_id == owner->id) ||
				(found >= 0 && server->spawns[found].time >= server->spawns[i].time)) {
			continue;
		}
		if (launch_names(&server->spawns[i], app_id)) {
			found = i;
		}
	}
	if (found < 0) {
		/* Their own, then. If they have started it again, which one it came of is
		 * of use only for what to open again; of two, the one that waits longest. */
		struct qoo_launch *mine = NULL;
		for (int i = 0; i < QOO_SPAWN_TABLE && owner && !toplevel->xdg_toplevel->parent; i++) {
			struct qoo_launch *l = &server->spawns[i];
			if (!l->used && l->reopen_id[0] && l->cursor_id == owner->id &&
					l->reopen_person == owner->who->id && now - l->time <= QOO_REOPEN_MS &&
					(!mine || (int32_t)(l->number - mine->number) < 0) && launch_names(l, app_id)) {
				mine = l;
			}
		}
		if (mine) {
			*by_name = true;
			mine->used = true;
			*direct = mine;
		}
		return NULL;
	}
	*by_name = true;
	server->spawns[found].used = true;
	*direct = &server->spawns[found];
	return qoo_cursor_by_id(server, server->spawns[found].cursor_id);
}

/*
 * A new window should take the focus of the cursor that caused it, and of
 * nobody else. In order: the cursor that has just done something in this app;
 * the one typing in it; the cursor
 * that launched this process (or typed the command in a terminal that did);
 * the cursor recorded in the process's environment. If there is but one, it can
 * only be that; unless it has to be `certain`.
 */
struct qoo_cursor *qoo_cseat_owner_cursor(struct qoo_cseat *cs, bool certain) {
	struct qoo_server *server = cs->server;
	struct qoo_cursor *actor = qoo_cseat_actor(cs);
	if (actor || cs->keyboard_owner) {
		return actor ? actor : cs->keyboard_owner;
	}
	if (cs->door) {
		return qoo_door_cursor(cs->door); // (whatever it says of itself)
	}
	struct qoo_cursor *cursor = qoo_cursor_for_pid(server, cs->pid, cs);
	if (cursor) {
		return cursor;
	}
	/* Nobody's: then it is for the one person there is. (An agent that is there too
	 * has nothing to do with it, or it would be known to be that one's.) */
	struct qoo_cursor *only = NULL;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (!cursor->guest && !qoo_cursor_program(cursor)) {
			if (only || certain) return NULL;
			only = cursor;
		}
	}
	return only;
}

/* The app has a window on somebody's own desktop, and none anywhere else (or had one a
 * moment ago, before this). Then what it opens by itself belongs there too, even if
 * nobody of that home is here now: not on a monitor, before whoever looks at that. */
static struct qoo_output *at_home(struct qoo_toplevel *toplevel, int *desktop, uint32_t *by) {
	struct qoo_toplevel *kin = qoo_toplevel_parent(toplevel), *other;
	struct qoo_cseat *cs = toplevel->cseat;
	*desktop = 0;
	if (kin && kin->mapped && kin->output) {
		*desktop = kin->desktop;
		*by = kin->opened_by;
		return kin->output->home ? kin->output : NULL;
	}
	kin = NULL;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		if (other == toplevel || !other->mapped || other->cseat != cs) {
			continue;
		}
		if (!other->output || !other->output->home || (kin && other->output != kin->output)) {
			return NULL;
		}
		kin = kin ? kin : other;
	}
	*by = kin ? kin->opened_by : cs->left_by;
	return kin ? kin->output : cs->left_home && qoo_now_msec() - cs->left_at < 5000 ?
		qoo_home_host(toplevel->server, cs->left_home) : NULL;
}

/*
 * Note whom a window was opened for: a loan, or a person. An agent may use it
 * for that, and for good, so this goes by whose program it is: the way in an
 * agent's programs have is that agent's, and so is what was started with its
 * loan's number. (Not a cursor's: the next one is given it again.) If a person
 * starts an app that an agent has running, the window is the person's.
 *
 * A program of a person's may open one for an agent all the same: the agent
 * has started an app that was running already, or has opened another window
 * from one that it may use. That is no less the person's. It is opened to the
 * agent as a person would open it, says so, and can be closed to it again. A
 * dialog needs none of this. It goes with its window.
 */
enum opened {
	OPENED_THERE,    // by what has happened in the app, as far as is known
	OPENED_LAUNCHED, // it carries the token of a launch by that cursor
	OPENED_GUESS,    // it has the name of what that cursor has just launched
};

static void opened_for(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor,
		enum opened how) {
	struct qoo_server *server = toplevel->server;
	struct qoo_cseat *cs = toplevel->cseat;
	struct qoo_grant *grant = cursor ?
		qoo_grant_for_cursor(server, cursor->id) : NULL;
	/* (What comes of what a guest does in an app is no more theirs than it
	 * was: what they see and may use is said in audience.c.) */
	grant = grant && grant->own_cursor && !grant->guest ? grant : NULL;
	bool boxed = cs->door && qoo_door_boxed(cs->door);
	struct qoo_grant *from = cs->door ? qoo_grant_by_id(server, qoo_door_grant(cs->door)) :
		qoo_grant_by_mark(server, environ_of(cs->pid, "QOO_LOAN="));
	uint32_t was = toplevel->opened_by, by = 0;
	toplevel->loan = 0;
	if (toplevel->mapped) qoo_access_keep_limits(&toplevel->access);
	else toplevel->access = (struct qoo_access){0};
	if (boxed || (how == OPENED_THERE && cs->door)) {
		toplevel->loan = qoo_door_grant(cs->door);
	} else if (from && (from == grant || (!cursor && how == OPENED_THERE))) {
		toplevel->loan = from->id;
	} else if (grant && (how != OPENED_THERE || (!toplevel->xdg_toplevel->parent &&
			(cs->keyboard_owner == cursor || qoo_cseat_actor(cs) == cursor ||
			cursor_behind(server, cs->pid, cs) == cursor)))) {
		qoo_access_say(&toplevel->access, cursor->who->id, QOO_ALL);
	} else if (!grant && cursor && !cursor->who->outside) {
		by = cursor->who->id;
		/* Where they may open nothing it comes of a window that they were let use,
		 * and is theirs like that one; unless something was said of it before. */
		if (!qoo_may_open(cursor) && cursor->focus && qoo_may_use(cursor, cursor->focus) &&
				!qoo_access_said(&toplevel->access, cursor->who->id)) {
			qoo_access_say(&toplevel->access, cursor->who->id, QOO_ALL);
		}
	}
	struct qoo_grant *loan = toplevel->loan ?
		qoo_grant_by_id(server, toplevel->loan) : NULL;
	struct qoo_cursor *its = loan ? qoo_cursor_by_id(server, loan->cursor) : NULL;
	qoo_window_opened(toplevel, its ? its->who->id : by, was);
	/* (A program that is an agent's says so, whoever asked it for this.) */
	snprintf(toplevel->started_by, sizeof(toplevel->started_by), "%s",
		cs->door ? qoo_door_label(cs->door) : toplevel->loan ?
		qoo_grant_by_id(server, toplevel->loan)->label : "");
}

/* ---- xdg_toplevel events ----------------------------------------------- */

/* A window asks for something by itself. Is that an agent's doing, as far as
 * can be told? (What an agent that has gone has left running is no person's
 * either.) */
static bool agents_doing(struct qoo_toplevel *toplevel) {
	struct qoo_server *server = toplevel->server;
	struct qoo_cursor *actor = qoo_cseat_actor(toplevel->cseat), *cursor;
	if (actor) {
		return qoo_cursor_roams(actor);
	}
	bool agent = toplevel->loan || toplevel->cseat->door ||
		qoo_pid_orphan(server, toplevel->cseat->pid);
	wl_list_for_each(cursor, &server->cursors, link) {
		agent = agent || (cursor->focus == toplevel && qoo_cursor_roams(cursor));
	}
	return agent;
}

/* Is what this app asks for the doing of somebody who may use it, and no more
 * than that? To use a window is not to say how big it is, or where. (It need not
 * ask at once. So it is theirs until somebody else does something there.) */
static bool users_doing(struct qoo_toplevel *toplevel) {
	return toplevel->cseat->user;
}

/* Opening a saved window must not move somebody across the desktop, or
 * give a window out of sight their keys. */
static void focus_opened(struct qoo_cursor *cursor, struct qoo_toplevel *w, bool placed) {
	if (placed && (w->minimized || !qoo_toplevel_in_reach(w, cursor))) return;
	if (placed && qoo_toplevel_on_plane(w)) {
		uint32_t near = qoo_own_near(cursor);
		if ((!near || near == w->id) && qoo_plane_in_view(cursor, w)) {
			qoo_cursor_set_focus_quiet(cursor, w);
		} else if (cursor->focus == w) {
			qoo_cursor_forget_toplevel(cursor, w); // (claimed after it appeared)
		}
	} else {
		qoo_cursor_set_focus(cursor, w);
	}
}

enum { CASCADE = 28 };

static bool occupied(struct qoo_toplevel *w, struct qoo_cursor *owner,
		const struct wlr_box *frame) {
	struct qoo_toplevel *other;
	wl_list_for_each(other, &w->server->toplevels, link) {
		if (other == w || other->tree->node.x != frame->x || other->tree->node.y != frame->y ||
				other->widget || other->fullscreen || other->tile != QOO_TILE_NONE) continue;
		if (together(w, other) && qoo_toplevel_on_plane(w) == qoo_toplevel_on_plane(other) &&
				(!owner || qoo_sees(owner, other))) return true;
	}
	return false;
}

/* At an edge the usual steps can all land in the same place. Continue
 * towards the corner with most room, one title bar at a time. */
static void cascade(struct qoo_toplevel *w, struct qoo_cursor *owner,
		struct wlr_box *frame, const struct wlr_box *area) {
	if (w->hands || w->widget || w->xdg_toplevel->requested.fullscreen ||
			!occupied(w, owner, frame)) return;
	int width = area->width > frame->width ? area->width - frame->width : 0;
	int height = area->height > frame->height ? area->height - frame->height : 0;
	int dx = frame->x - area->x > width / 2 ? -CASCADE : CASCADE;
	int dy = frame->y - area->y > height / 2 ? -CASCADE : CASCADE;
	struct wlr_box next = *frame;
	for (;;) {
		int x = next.x, y = next.y;
		next.x += dx;
		next.y += dy;
		put_inside(&next, area);
		if (next.x == x && next.y == y) break;
		if (!occupied(w, owner, &next)) {
			*frame = next;
			return;
		}
	}
	/* With very little room that diagonal may be full already. */
	for (int step = CASCADE; step; step /= 2) {
		for (next.y = area->y; next.y <= area->y + height; next.y += step) {
			for (next.x = area->x; next.x <= area->x + width; next.x += step) {
				if (!occupied(w, owner, &next)) {
					*frame = next;
					return;
				}
			}
		}
	}
}

/* Where a window that is not there yet will open, and for whom, as far as that can be told
 * by now. See toplevel_handle_map, which has the last word. */
static struct qoo_output *will_open(struct qoo_toplevel *toplevel, int *desktop,
		struct qoo_cursor **owner) {
	struct qoo_server *server = toplevel->server;
	struct qoo_launch *launch = qoo_launch_by_number(server, toplevel->asked_by);
	*owner = launch ? qoo_cursor_by_id(server, launch->cursor_id) : qoo_widget_asker(toplevel);
	if (!*owner) {
		*owner = qoo_cseat_owner_cursor(toplevel->cseat, false);
	}
	struct qoo_toplevel *of = qoo_toplevel_parent(toplevel);
	if (of && of->mapped && of->output) {
		*desktop = drawn_on(of);
		return of->output;
	}
	uint32_t by;
	struct qoo_output *home = launch ? qoo_reopen_home(server, launch) :
		at_home(toplevel, desktop, &by);
	if (launch) {
		*desktop = 0;
		home = home ? home : qoo_home_host(server, launch->home);
	}
	struct qoo_cursor *near = *owner ? *owner : qoo_cursor_most_recent(server);
	if (home || !near) {
		return home;
	}
	struct qoo_output *output = NULL;
	*desktop = qoo_cursor_desktop(near, &output);
	return output;
}

/* Is this cursor at work in that window, or in one that goes with it? Then what that
 * asks is for them. (And one that is in no window at all is not taken away from
 * anything.) */
static bool at_work_in(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *whole = qoo_window_whole(toplevel), *in = cursor->focus;
	return in ? in == whole || qoo_toplevel_belongs(in, whole) :
		!cursor->layer_focus && qoo_toplevel_in_reach(toplevel, cursor);
}

static void toplevel_handle_map(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, map);
	toplevel->tag_closed = true;
	struct qoo_server *server = toplevel->server;

	struct qoo_launch *direct = NULL;
	bool by_name = false;
	toplevel->reopen_id[0] = '\0';
	toplevel->reopened = 0;
	toplevel->reopen_group = 0;
	toplevel->reopen_extra = false;
	if (qoo_widget_page_awaited(toplevel)) {
		qoo_widget_page_came(toplevel, environ_of(toplevel->cseat->pid, "QOO_WIDGET_PAGE="));
	}

	/* Whose it is: the cursor that asked for it, if it said so (it may have
	 * asked an app that someone else is running); or the app's own. */
	struct qoo_launch *launch = qoo_launch_by_number(server, toplevel->asked_by);
	struct qoo_cursor *owner = launch ? qoo_cursor_by_id(server, launch->cursor_id) :
		qoo_widget_asker(toplevel);
	struct qoo_cursor *actor = qoo_cseat_actor(toplevel->cseat);
	/* (An app that was running may have opened it for a launch it says nothing
	 * of yet. The first window of a program is that program's own.) */
	toplevel->asked = owner || !toplevel->cseat->had_window ||
		(actor && !qoo_cursor_program(actor));
	int home_desktop = 0;
	uint32_t home_by = 0;
	struct qoo_output *home = launch || toplevel->widget ? NULL :
		at_home(toplevel, &home_desktop, &home_by);
	if (!owner && !toplevel->widget) {
		/* (A dialog that another program has up for an app, as the desktop's own is
		 * for choosing a file, is for whoever has that app in hand.) */
		struct qoo_toplevel *of = qoo_toplevel_parent(toplevel);
		owner = qoo_cseat_owner_cursor(of && of->cseat ? of->cseat : toplevel->cseat,
			home != NULL);
		opened_for(toplevel, owner, OPENED_THERE);
		struct qoo_cursor *other = launched_elsewhere(toplevel, owner, &direct, &by_name);
		if (other) {
			owner = other;
			opened_for(toplevel, other, OPENED_GUESS);
		}
	} else if (owner) {
		opened_for(toplevel, owner, OPENED_LAUNCHED);
		if (launch) {
			launch->used = true;
		}
	}
	bool first = !toplevel->cseat->had_window;
	toplevel->cseat->had_window = true;
	uint32_t came_of = owner && launch ? launch->number : 0;
	struct qoo_launch *start = came_of ? launch : direct;
	qoo_reopen_limits(toplevel, start);
	qoo_widget_limits(toplevel);
	toplevel->mapped = true;
	wl_list_remove(&toplevel->link);
	wl_list_insert(&server->toplevels, &toplevel->link);
	toplevel_layout(toplevel);
	toplevel->asked_by = 0;
	toplevel->closing = false;
	toplevel->mapped_at = qoo_now_msec();
	toplevel->opening = ++server->openings;
	toplevel->launches = server->launches;

	/* It belongs to the screen its cursor is on, and to the desktop that
	 * screen is showing. Nobody's cursor: wherever something last happened. */
	struct qoo_cursor *near = owner ? owner : qoo_cursor_most_recent(server);
	toplevel->output = near ? qoo_cursor_output(near) :
		qoo_output_at(server, 0, 0);
	toplevel->desktop = toplevel->output ? qoo_output_front(toplevel->output) : 0;
	if (owner && qoo_cursor_roams(owner) && toplevel->output) {
		/* (What a program opens is on the desktop its cursor is on, which
		 * need not be the one showing.) */
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(owner, &at);
		if (at && at->home) toplevel->output = at;
		if (at == toplevel->output) {
			toplevel->desktop = on;
		}
	}
	struct qoo_output *restore = qoo_reopen_home(server, start);
	if (!restore && start && !toplevel->widget) restore = qoo_home_host(server, start->home);
	if (restore) {
		toplevel->output = restore;
		toplevel->desktop = 0;
	} else if (home && !start && toplevel->output != home) {
		toplevel->output = restore = home;
		toplevel->desktop = home_desktop;
		if (!owner && !toplevel->loan && !toplevel->opened_by) {
			qoo_window_opened(toplevel, home_by, 0);
		}
	}
	/* What a window asks is where that window is, wherever whoever caused it has gone
	 * since. (Something they have started is where they are.) */
	struct qoo_toplevel *of = toplevel->widget ? NULL : qoo_toplevel_parent(toplevel);
	if (of && (!of->mapped || !of->output || (start && (of->output != toplevel->output ||
			drawn_on(of) != toplevel->desktop)))) {
		of = NULL;
	}
	if (of) {
		toplevel->output = of->output;
		toplevel->desktop = drawn_on(of);
		toplevel->sticky = of->sticky;
	}
	toplevel->nparked = 0;
	qoo_toplevel_apply_view(toplevel);

	/* Open near the cursor that asked for it, cascading a little. */
	struct wlr_box frame, area;
	qoo_toplevel_frame_box(toplevel, &frame);
	double lx = 0, ly = 0;
	if (owner) {
		qoo_cursor_glass(owner, &lx, &ly);
	}
	toplevel_area(toplevel, &area);
	if (owner && owner->own) {
		qoo_plane_area(owner, &area); // (of what they see of it, that is)
	}
	if (wlr_box_empty(&area)) {
		qoo_output_usable_box(server, lx, ly, &area);
	}
	if (owner && owner->own) {
		qoo_own_spot(owner, &lx, &ly);
	} else if (owner) {
		qoo_plane_point(owner, lx, ly, &lx, &ly);
	}
	/* (However much of an infinite desktop there is to be seen, no window is
	 * to be bigger than the screen.) */
	int most_w = area.width, most_h = area.height;
	if (qoo_toplevel_on_plane(toplevel)) {
		most_on(toplevel->output, toplevel->desktop, owner, &most_w, &most_h);
	}
	if (of) {
		/* In the middle of it, and of an infinite desktop on the screenful there. */
		struct wlr_box from;
		qoo_toplevel_frame_box(of, &from);
		if (qoo_toplevel_on_plane(toplevel)) {
			area = (struct wlr_box){from.x + (from.width - most_w) / 2,
				from.y + (from.height - most_h) / 2, most_w, most_h};
		} else {
			toplevel_area(toplevel, &area);
			most_w = area.width;
			most_h = area.height;
		}
		lx = from.x + from.width / 2;
		ly = from.y + from.height / 2;
	}
	int fill_w, fill_h;
	bool fill = toplevel->hands && !toplevel->widget && owner && qoo_own_fill(owner, &fill_w, &fill_h);
	if (fill) { // (where widgets are found, at a phone)
		most_w = frame.width = fill_w < most_w ? fill_w : most_w;
		most_h = frame.height = fill_h < most_h ? fill_h : most_h;
	}
	tell_most(toplevel, most_w, most_h);
	/* (Placed by the size it is to have. It draws that a moment later.) */
	const struct wlr_xdg_toplevel_requested *asks = &toplevel->xdg_toplevel->requested;
	int width, height;
	bool full = false, sized = qoo_sizes_find(toplevel, first, &width, &height, &full) &&
		!asks->fullscreen;
	if (sized) {
		frame.width += width - toplevel->content_w;
		frame.height += height - toplevel->content_h;
	}
	int step = of ? 0 : (int)(toplevel->id % 6) * CASCADE;
	frame.x = owner || of ? (int)lx - frame.width / 2 + step : area.x + 60 + step;
	frame.y = owner || of ? (int)ly - frame.height / 2 + step : area.y + 60 + step;
	if (toplevel->hands) { // (where widgets are found: a large one, and it opens by itself)
		frame.x = area.x + (area.width - frame.width) / 2;
		frame.y = area.y + (area.height - frame.height) / 2;
	}
	if (!wlr_box_empty(&area)) {
		put_inside(&frame, &area);
		cascade(toplevel, owner, &frame, &area);
	}
	wlr_scene_node_set_position(&toplevel->tree->node, frame.x, frame.y);
	qoo_arrange_changed_of(toplevel);
	if (area.width > 0 && area.height > 0) {
		/* If it asks for more room than there is, it gets what there is. */
		struct wlr_box fit = {frame.x, frame.y,
			frame.width > most_w ? most_w : frame.width,
			frame.height > most_h ? most_h : frame.height};
		if (sized || fill || fit.width != frame.width || fit.height != frame.height) {
			qoo_toplevel_set_frame_box(toplevel, &fit);
		}
		frame = fit;
	}
	toplevel->own_w = toplevel->content_w;
	toplevel->own_h = toplevel->content_h;
	toplevel->opened_w = frame.width - 2 * border_width(toplevel);
	toplevel->opened_h = frame.height - 2 * border_width(toplevel) - titlebar_height(toplevel);
	qoo_toplevel_apply_view(toplevel);
	qoo_toplevel_restack(server); // (it is drawn where it was made, or was last)
	qoo_toplevel_raise(toplevel);

	bool placed = toplevel->widget ? qoo_widget_put(toplevel) :
		qoo_reopen_mapped(toplevel, owner, start, by_name);
	qoo_home_used(toplevel->output);
	qoo_hang_veil(toplevel);
	qoo_toplevel_refresh_focus(toplevel);
	/* What it has asked for before it was there: to fill the screen (as an app does that
	 * did so when it was closed), or to begin in the panel. Where it was put back, that
	 * says how it is; and one that came by the widgets' door does not ask for that. */
	bool heard = !placed && !users_doing(toplevel) && !toplevel->hands;
	if (heard && asks->minimized && !toplevel->xdg_toplevel->parent) {
		qoo_toplevel_set_minimized(toplevel, true);
		qoo_effect_drop(toplevel);
	}
	if (owner && !toplevel->widget && !(start && start->orphan && placed) &&
			(!toplevel->minimized || placed) && (!of || start || at_work_in(owner, of))) {
		focus_opened(owner, toplevel, placed || restore);
		if (toplevel->hands || (start && start->cursor_id == owner->id && !start->orphan && !placed)) {
			qoo_own_opened(owner, toplevel);
		}
	}
	if (heard && (asks->maximized || (sized && full)) && !qoo_toplevel_on_plane(toplevel)) {
		qoo_toplevel_set_tile(toplevel, QOO_TILE_MAXIMIZED);
	}
	toplevel->opened_maximized = toplevel->tile == QOO_TILE_MAXIMIZED;
	if (heard && asks->fullscreen) {
		qoo_toplevel_set_fullscreen(toplevel, true, owner ? qoo_cursor_roams(owner) :
			agents_doing(toplevel));
	}
	qoo_covered_update(server);
	if (!toplevel->fullscreen && !toplevel->minimized) {
		qoo_effect_open(toplevel);
	}
	qoo_audience_prompt(toplevel->output, toplevel->desktop);
	if (came_of) {
		qoo_launched_window(toplevel, came_of);
	}
	wlr_log(WLR_INFO, "window %u mapped (pid %d) for cursor %u", toplevel->id,
		(int)toplevel->cseat->pid, owner ? owner->id : 0);
}

/* Where they point on their desktop. A tile keeps its place there. */
static void to_them(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor,
		struct qoo_output *at, int on, bool opening) {
	if (toplevel->output != at) {
		qoo_toplevel_send_to_output(toplevel, at);
	}
	if (toplevel->output == at && toplevel->desktop != on) {
		qoo_toplevel_send_to_desktop(toplevel, on);
	}
	bool tiled = toplevel->tile != QOO_TILE_NONE;
	if (tiled && (!opening || !qoo_toplevel_on_plane(toplevel))) {
		return;
	}
	struct wlr_box frame, area;
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	qoo_plane_point_for(cursor, toplevel, x, y, &x, &y);
	toplevel_area(toplevel, &area);
	if (cursor->own) {
		qoo_plane_area_for(cursor, toplevel, false, &area);
		if (!toplevel->sticky) {
			qoo_own_spot(cursor, &x, &y);
		}
	}
	/* A tile claimed onto an infinite desktop needs a screenful of its own
	 * where the opener points, even if they see several screens at once. */
	if (tiled) {
		frame = toplevel->output->usable;
	} else {
		qoo_toplevel_frame_box(toplevel, &frame);
	}
	frame.x = (int)x - frame.width / 2;
	frame.y = (int)y - frame.height / 2;
	put_inside(&frame, &area);
	if (tiled) {
		toplevel->tile_x = frame.x;
		toplevel->tile_y = frame.y;
		struct wlr_box box;
		qoo_tile_box(&frame, toplevel->tile, &box);
		qoo_toplevel_set_frame_box(toplevel, &box);
	} else {
		if (opening) cascade(toplevel, cursor, &frame, &area);
		wlr_scene_node_set_position(&toplevel->tree->node, frame.x, frame.y);
	}
	qoo_toplevel_update_visibility(toplevel);
	qoo_toplevel_refresh_focus(toplevel);
}

/* They want it where they are, from wherever it is. (It was asked whether they may.) */
void qoo_toplevel_bring(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor) {
	struct qoo_output *at = NULL;
	int on = qoo_cursor_desktop(cursor, &at);
	if (toplevel->widget) {
		qoo_widget_bring(toplevel, cursor);
		return;
	} else if (!at || wlr_box_empty(&at->box) || toplevel->sticky || toplevel->fullscreen) {
		return;
	}
	toplevel->home.screen[0] = '\0'; // (as when it is carried there: it stays)
	toplevel->nparked = 0;
	if (toplevel->minimized) {
		qoo_toplevel_set_minimized(toplevel, false);
	}
	if (qoo_plane_on(at, on)) {
		qoo_toplevel_set_tile(toplevel, QOO_TILE_NONE); // (there is no side of a screen to be at)
	}
	to_them(toplevel, cursor, at, on, false);
	qoo_cursor_set_focus(cursor, toplevel);
	qoo_panel_update(toplevel->server);
}

/* They want it closed. (It was asked whether they may.) A widget is told who takes it away:
 * they can put it back. True: its app is not responding, and they have a question about
 * that before them. */
bool qoo_toplevel_close(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor) {
	if (toplevel->widget) {
		qoo_widget_chosen(toplevel, cursor, "remove");
		return false;
	} else if (cursor && qoo_menu_force(cursor, toplevel)) {
		return true;
	}
	toplevel->closing = true;
	wlr_xdg_toplevel_send_close(toplevel->xdg_toplevel);
	qoo_hang_ask(toplevel->cseat);
	return false;
}

/* A window that has just opened turns out to have been asked for by
 * another cursor than the one it was given to (an app that was already
 * running opened it, for a launch that was this cursor's): it goes to where
 * that cursor is, and is its. One that was open all along, or that is known
 * to be somebody's, is only gone to. */
void qoo_toplevel_claim(struct qoo_toplevel *toplevel, struct qoo_launch *launch) {
	struct qoo_server *server = toplevel->server;
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, launch->cursor_id);
	/* An app can present its token after mapping. Its launch has
	 * already placed the window, possibly on another desktop. (Or that of another
	 * window of the same app, when two are opened again: it does not matter which.) */
	if (!cursor || toplevel->reopened == launch->number || (toplevel->reopened &&
			launch->reopen_id[0] && !strcmp(launch->reopen_id, toplevel->reopen_id))) {
		return;
	}
	struct qoo_output *at = NULL;
	int on = qoo_cursor_desktop(cursor, &at);
	bool fresh = !toplevel->asked && (!launch->used || qoo_reopen_guessed(server, launch)) &&
		qoo_now_msec() - toplevel->mapped_at < 3000 &&
		(int32_t)(toplevel->launches - launch->number) >= 0; // (it had been started)
	if (fresh) {
		struct qoo_output *restore = qoo_reopen_home(server, launch);
		if (!restore) restore = qoo_home_host(server, launch->home);
		if (restore) {
			at = restore;
			on = 0;
		}
		opened_for(toplevel, cursor, OPENED_LAUNCHED);
		qoo_reopen_limits(toplevel, launch);
		launch->used = true; // (one launch opens one window, and this was it)
		toplevel->asked = true;
	}
	if (fresh && cursor->focus != toplevel && at && !wlr_box_empty(&at->box) &&
			!toplevel->sticky && !toplevel->fullscreen) {
		struct qoo_cursor *other;
		wl_list_for_each(other, &server->cursors, link) {
			if (other != cursor && other->focus == toplevel) {
				qoo_cursor_forget_toplevel(other, toplevel);
			}
		}
		to_them(toplevel, cursor, at, on, true);
	}
	bool placed = fresh && qoo_reopen_mapped(toplevel, cursor, launch, false);
	if (!fresh && !launch->used && cursor->own && !qoo_toplevel_with(toplevel, cursor)) {
		/* What they chose in Apps is open on another desktop: that is where they go. */
		qoo_desktop_visit(cursor, toplevel);
	} else {
		focus_opened(cursor, toplevel, placed || (at && at->home));
		if (fresh && !placed) {
			qoo_own_opened(cursor, toplevel);
		}
	}
	qoo_panel_update(server);
	if (fresh) {
		qoo_launched_window(toplevel, launch->number);
	}
}

static void toplevel_handle_unmap(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, unmap);
	qoo_reopen_gone(toplevel);
	qoo_sizes_note(toplevel);
	qoo_window_cancel(toplevel->server, 0, toplevel->id);
	qoo_arrange_changed_of(toplevel);
	struct qoo_server *server = toplevel->server;

	struct qoo_cseat *cs = toplevel->cseat;
	cs->left_home = toplevel->output ? toplevel->output->home : 0;
	cs->left_by = toplevel->opened_by;
	cs->left_at = qoo_now_msec();
	qoo_drag_unmap(toplevel);
	qoo_effect_close(toplevel);
	qoo_widget_closed(toplevel, false);
	toplevel->mapped = false;
	qoo_hang_veil(toplevel);
	toplevel->minimized = false;
	toplevel->tile = QOO_TILE_NONE;
	toplevel->fullscreen = false;
	toplevel->on_top = false;
	toplevel->sticky = false;
	toplevel->most_w = toplevel->most_h = 0;
	toplevel->planar = false;
	qoo_foreign_unmap(toplevel);
	wlr_scene_node_set_enabled(&toplevel->tree->node, false);
	toplevel->counted = (struct wlr_box){0};
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->clip_window && cursor->clip_from == toplevel->cseat) {
			/* (It may have been copied in this one of its windows.) */
			cursor->clip_grant = cursor->clip_window = 0;
		}
		qoo_cursor_forget_toplevel(cursor, toplevel);
	}
	toplevel->cseat->copy_grant = 0;
	wl_list_remove(&toplevel->link);
	wl_list_init(&toplevel->link);
	if (toplevel->boxed) qoo_windows_back_home(server);
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	qoo_covered_update(server);
	qoo_panel_update(server);
	if (toplevel->cseat->door) {
		qoo_door_left(toplevel->cseat->door);
	}
}

static void decoration_settle(struct qoo_toplevel *toplevel);

static void toplevel_handle_commit(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, commit);
	struct wlr_xdg_surface *xdg_surface = toplevel->xdg_toplevel->base;
	if (xdg_surface->initial_commit) {
		decoration_settle(toplevel);
		tell_buttons(toplevel);
		struct qoo_cursor *owner;
		int desktop = 0, width, height;
		struct qoo_output *output = will_open(toplevel, &desktop, &owner);
		if (output) {
			most_on(output, desktop, owner, &width, &height);
			tell_most(toplevel, width, height);
		}
		wlr_xdg_toplevel_set_size(toplevel->xdg_toplevel, 0, 0);
		return;
	}
	if (toplevel->mapped) {
		toplevel_layout(toplevel);
		qoo_widget_sized(toplevel);
	}
}

static void toplevel_handle_set_title(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, set_title);
	qoo_frame_titled(toplevel);
	qoo_panel_named(toplevel);
}

static void toplevel_handle_set_parent(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, set_parent);
	order_soon(toplevel->server);
}

static void toplevel_drop_decoration(struct qoo_toplevel *toplevel) {
	if (toplevel->decoration) {
		wl_list_remove(&toplevel->decoration_destroy.link);
		wl_list_remove(&toplevel->decoration_request_mode.link);
		toplevel->decoration = NULL;
	}
}

static void toplevel_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, destroy);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->grabbed == toplevel) {
			cursor->grabbed = NULL;
			qoo_cursor_end_interactive(cursor);
		}
		if (cursor->title_click_toplevel == toplevel) {
			cursor->title_click_toplevel = NULL;
		}
		if (cursor->focus == toplevel) {
			cursor->focus = NULL;
			cursor->focus_gen++;
		}
	}
	qoo_audiences_forget(toplevel->server, toplevel->id);
	qoo_widget_closed(toplevel, true);
	toplevel_drop_decoration(toplevel);
	qoo_foreign_unmap(toplevel);
	qoo_effect_drop(toplevel);
	qoo_handoff_window_gone(toplevel);
	qoo_frame_free(toplevel);
	wl_list_remove(&toplevel->map.link);
	wl_list_remove(&toplevel->unmap.link);
	wl_list_remove(&toplevel->commit.link);
	wl_list_remove(&toplevel->destroy.link);
	wl_list_remove(&toplevel->request_move.link);
	wl_list_remove(&toplevel->request_resize.link);
	wl_list_remove(&toplevel->request_maximize.link);
	wl_list_remove(&toplevel->request_minimize.link);
	wl_list_remove(&toplevel->request_fullscreen.link);
	wl_list_remove(&toplevel->request_menu.link);
	wl_list_remove(&toplevel->set_title.link);
	wl_list_remove(&toplevel->set_parent.link);
	wl_list_remove(&toplevel->link);
	wlr_scene_node_destroy(&toplevel->tree->node);
	free(toplevel);
}

/* The cursor whose click the app is reacting to. */
static struct qoo_cursor *toplevel_acting_cursor(struct qoo_toplevel *toplevel) {
	struct qoo_cursor *cursor = toplevel->cseat->pointer_owner;
	return cursor && cursor->buttons_down > 0 ? cursor : NULL;
}

static void toplevel_handle_request_move(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, request_move);
	struct qoo_cursor *cursor = toplevel_acting_cursor(toplevel);
	if (cursor) {
		qoo_cursor_begin_interactive(cursor, toplevel, QOO_MODE_MOVE, 0);
	}
}

static void toplevel_handle_request_resize(struct wl_listener *listener,
		void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, request_resize);
	struct wlr_xdg_toplevel_resize_event *event = data;
	struct qoo_cursor *cursor = toplevel_acting_cursor(toplevel);
	if (cursor) {
		qoo_cursor_begin_interactive(cursor, toplevel, QOO_MODE_RESIZE,
			event->edges);
	}
}

static void toplevel_handle_request_maximize(struct wl_listener *listener,
		void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, request_maximize);
	if (!toplevel->xdg_toplevel->base->initialized) {
		return;
	}
	bool maximized = toplevel->tile == QOO_TILE_MAXIMIZED;
	if (toplevel->mapped && !users_doing(toplevel) && !toplevel->hands &&
			toplevel->xdg_toplevel->requested.maximized != maximized) {
		qoo_toplevel_toggle_maximize(toplevel);
	}
	wlr_xdg_surface_schedule_configure(toplevel->xdg_toplevel->base);
}

static void toplevel_handle_request_minimize(struct wl_listener *listener,
		void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, request_minimize);
	if (toplevel->xdg_toplevel->requested.minimized && !users_doing(toplevel) &&
			!toplevel->hands) {
		qoo_toplevel_set_minimized(toplevel, true);
	}
}

static void toplevel_handle_request_fullscreen(struct wl_listener *listener,
		void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, request_fullscreen);
	if (!toplevel->xdg_toplevel->base->initialized) {
		return;
	}
	if (toplevel->mapped && !users_doing(toplevel) && !toplevel->hands) {
		qoo_toplevel_set_fullscreen(toplevel,
			toplevel->xdg_toplevel->requested.fullscreen, agents_doing(toplevel));
	}
	wlr_xdg_surface_schedule_configure(toplevel->xdg_toplevel->base);
}

/* A right-click on the title bar an app has drawn, or its icon there: that is where the
 * menu of any other window opens. (The button may be up again by now.) */
static void toplevel_handle_request_menu(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel = wl_container_of(listener, toplevel, request_menu);
	struct qoo_cursor *cursor = toplevel_acting_cursor(toplevel);
	cursor = cursor ? cursor : qoo_cseat_actor(toplevel->cseat);
	if (toplevel->mapped && !toplevel->widget && !toplevel->hands && cursor &&
			!toplevel->server->locked &&
			(!cursor->guest || cursor->own) && !cursor->launcher &&
			(qoo_may(cursor, toplevel, QOO_MOVE) || qoo_may(cursor, toplevel, QOO_CLOSE))) {
		qoo_menu_window(cursor, toplevel);
	}
}

static void server_new_xdg_toplevel(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_xdg_toplevel);
	struct wlr_xdg_toplevel *xdg_toplevel = data;

	struct qoo_toplevel *toplevel = calloc(1, sizeof(*toplevel));
	toplevel->kind = QOO_NODE_TOPLEVEL;
	toplevel->server = server;
	toplevel->id = ++server->next_toplevel_id;
	toplevel->xdg_toplevel = xdg_toplevel;
	toplevel->cseat = qoo_cseat_for_client(server,
		wl_resource_get_client(xdg_toplevel->resource));
	wl_list_init(&toplevel->link);

	toplevel->tree = wlr_scene_tree_create(server->layer_windows);
	toplevel->tree->node.data = toplevel;
	wlr_scene_node_set_enabled(&toplevel->tree->node, false);
	qoo_frame_make(toplevel);
	toplevel->surface_tree = wlr_scene_tree_create(toplevel->tree);
	toplevel->content_tree =
		wlr_scene_xdg_surface_create(toplevel->surface_tree, xdg_toplevel->base);
	toplevel->surface_tree->node.data = toplevel;
	qoo_frame_make_over(toplevel);
	xdg_toplevel->base->data = toplevel->surface_tree;

	toplevel->map.notify = toplevel_handle_map;
	wl_signal_add(&xdg_toplevel->base->surface->events.map, &toplevel->map);
	toplevel->unmap.notify = toplevel_handle_unmap;
	wl_signal_add(&xdg_toplevel->base->surface->events.unmap, &toplevel->unmap);
	toplevel->commit.notify = toplevel_handle_commit;
	wl_signal_add(&xdg_toplevel->base->surface->events.commit, &toplevel->commit);
	toplevel->destroy.notify = toplevel_handle_destroy;
	wl_signal_add(&xdg_toplevel->events.destroy, &toplevel->destroy);
	toplevel->request_move.notify = toplevel_handle_request_move;
	wl_signal_add(&xdg_toplevel->events.request_move, &toplevel->request_move);
	toplevel->request_resize.notify = toplevel_handle_request_resize;
	wl_signal_add(&xdg_toplevel->events.request_resize, &toplevel->request_resize);
	toplevel->request_maximize.notify = toplevel_handle_request_maximize;
	wl_signal_add(&xdg_toplevel->events.request_maximize,
		&toplevel->request_maximize);
	toplevel->request_minimize.notify = toplevel_handle_request_minimize;
	wl_signal_add(&xdg_toplevel->events.request_minimize,
		&toplevel->request_minimize);
	toplevel->request_fullscreen.notify = toplevel_handle_request_fullscreen;
	wl_signal_add(&xdg_toplevel->events.request_fullscreen,
		&toplevel->request_fullscreen);
	toplevel->request_menu.notify = toplevel_handle_request_menu;
	wl_signal_add(&xdg_toplevel->events.request_show_window_menu, &toplevel->request_menu);
	toplevel->set_title.notify = toplevel_handle_set_title;
	wl_signal_add(&xdg_toplevel->events.set_title, &toplevel->set_title);
	toplevel->set_parent.notify = toplevel_handle_set_parent;
	wl_signal_add(&xdg_toplevel->events.set_parent, &toplevel->set_parent);
}

/* ---- decorations ------------------------------------------------------- */

/* There are two ways for an app to say who draws its title bar. Qt, terminals, browsers
 * and editors have the newer one, which is about a window. GTK has only the older one, by
 * KDE. That is about a surface, and can come before there is a window of it. */
struct old_decoration {
	struct qoo_server *server;
	struct wlr_server_decoration *it;
	struct wl_listener mode, destroy;
};

/* Who draws it? qoo does wherever the app leaves that to it. An app that asks to draw its
 * own does so whatever it is told: a second one above that is no help. One that says
 * nothing at all has its own as well, or is to have none. */
static bool ours_to_draw(struct qoo_toplevel *toplevel) {
	if (toplevel->decoration) {
		return toplevel->decoration->requested_mode !=
			WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE;
	}
	struct wlr_server_decoration *old;
	wl_list_for_each(old, &toplevel->server->old_decoration_mgr->decorations, link) {
		if (old->surface == toplevel->xdg_toplevel->base->surface) {
			return old->mode == WLR_SERVER_DECORATION_MANAGER_MODE_SERVER;
		}
	}
	return false;
}

/* It may say so later, too, and otherwise than before. */
static void decoration_settle(struct qoo_toplevel *toplevel) {
	bool ours = ours_to_draw(toplevel);
	if (toplevel->decoration && toplevel->xdg_toplevel->base->initialized) {
		wlr_xdg_toplevel_decoration_v1_set_mode(toplevel->decoration, ours ?
			WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE :
			WLR_XDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE);
	}
	if (ours == toplevel->ssd) {
		return;
	}
	struct wlr_box frame;
	qoo_toplevel_frame_box(toplevel, &frame);
	toplevel->ssd = ours;
	if (toplevel->mapped) {
		if (toplevel->tile != QOO_TILE_NONE) {
			qoo_toplevel_set_frame_box(toplevel, &frame); // (it fills as much as before)
		}
		toplevel_layout(toplevel);
		qoo_toplevel_refresh_focus(toplevel);
	}
}

static void decoration_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, decoration_destroy);
	toplevel_drop_decoration(toplevel);
}

static void decoration_handle_request_mode(struct wl_listener *listener,
		void *data) {
	struct qoo_toplevel *toplevel =
		wl_container_of(listener, toplevel, decoration_request_mode);
	decoration_settle(toplevel);
}

static void server_new_decoration(struct wl_listener *listener, void *data) {
	struct wlr_xdg_toplevel_decoration_v1 *decoration = data;
	struct wlr_scene_tree *tree = decoration->toplevel->base->data;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	if (!toplevel || toplevel->decoration) {
		return;
	}
	toplevel->decoration = decoration;
	toplevel->decoration_destroy.notify = decoration_handle_destroy;
	wl_signal_add(&decoration->events.destroy, &toplevel->decoration_destroy);
	toplevel->decoration_request_mode.notify = decoration_handle_request_mode;
	wl_signal_add(&decoration->events.request_mode,
		&toplevel->decoration_request_mode);
	decoration_settle(toplevel);
}

static void old_decoration_mode(struct wl_listener *listener, void *data) {
	struct old_decoration *old = wl_container_of(listener, old, mode);
	struct wlr_xdg_surface *xdg_surface =
		wlr_xdg_surface_try_from_wlr_surface(old->it->surface);
	struct wlr_scene_tree *tree = xdg_surface &&
		xdg_surface->role == WLR_XDG_SURFACE_ROLE_TOPLEVEL && xdg_surface->toplevel ?
		xdg_surface->data : NULL;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	if (toplevel) {
		decoration_settle(toplevel);
	}
}

static void old_decoration_destroy(struct wl_listener *listener, void *data) {
	struct old_decoration *old = wl_container_of(listener, old, destroy);
	wl_list_remove(&old->mode.link);
	wl_list_remove(&old->destroy.link);
	free(old);
}

static void server_new_old_decoration(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_old_decoration);
	struct old_decoration *old = calloc(1, sizeof(*old));
	if (!old) {
		return;
	}
	old->server = server;
	old->it = data;
	old->mode.notify = old_decoration_mode;
	wl_signal_add(&old->it->events.mode, &old->mode);
	old->destroy.notify = old_decoration_destroy;
	wl_signal_add(&old->it->events.destroy, &old->destroy);
	old_decoration_mode(&old->mode, old->it);
}

/* ---- popups (menus, tooltips) ------------------------------------------ */

/* Where a menu can be that comes out at (x, y): on the screen there, which is not always
 * the one that most of its window is on. Of an infinite desktop, on the part that whoever
 * opened it sees; or, if that is somewhere else, on the screenful around it. */
static void popup_area(struct qoo_toplevel *toplevel, double x, double y,
		struct wlr_box *area) {
	struct qoo_output *output = toplevel->output;
	if (!qoo_toplevel_on_plane(toplevel)) {
		if (output && output->home) {
			*area = output->usable; // (no monitor, so none is there)
		} else {
			qoo_output_usable_box(toplevel->server, x, y, area);
		}
		return;
	}
	struct qoo_cursor *user = qoo_cseat_user(toplevel->cseat);
	if (user && user->own && qoo_toplevel_with(toplevel, user)) {
		qoo_own_area(user, true, area);
	} else {
		toplevel_area(toplevel, area);
	}
	if (!wlr_box_contains_point(area, x, y)) {
		*area = output->usable;
		area->x = (int)x - area->width / 2;
		area->y = (int)y - area->height / 2;
	}
}

/* Keep it in sight. */
static void popup_fit(struct qoo_popup *popup) {
	struct wlr_scene_tree *tree = popup->xdg_popup->base->data;
	struct qoo_toplevel *toplevel = tree ? qoo_toplevel_from_node(&tree->node) : NULL;
	if (!toplevel) {
		return;
	}
	int lx, ly, px, py;
	wlr_scene_node_coords(&toplevel->surface_tree->node, &lx, &ly);
	struct qoo_shadow *view = qoo_toplevel_view(toplevel);
	if (view) {
		lx -= view->dx; // (where it would be on its screen)
		ly -= view->dy;
	}
	/* (wlroots counts from the corner of the surface, and with a shadow that an app
	 * draws itself that is further out than the window's.) */
	lx -= toplevel->xdg_toplevel->base->geometry.x;
	ly -= toplevel->xdg_toplevel->base->geometry.y;
	wlr_xdg_popup_get_toplevel_coords(popup->xdg_popup, 0, 0, &px, &py);
	const struct wlr_box *from = &popup->xdg_popup->scheduled.rules.anchor_rect;
	struct wlr_box area;
	popup_area(toplevel, lx + px + from->x + from->width / 2.0,
		ly + py + from->y + from->height / 2.0, &area);
	if (area.width > 0 && area.height > 0) {
		area.x -= lx;
		area.y -= ly;
		wlr_xdg_popup_unconstrain_from_box(popup->xdg_popup, &area);
	}
}

static void popup_handle_commit(struct wl_listener *listener, void *data) {
	struct qoo_popup *popup = wl_container_of(listener, popup, commit);
	if (popup->xdg_popup->base->initial_commit) {
		popup_fit(popup);
		wlr_xdg_surface_schedule_configure(popup->xdg_popup->base);
	}
}

/* It is to be somewhere else, or another size: a list that has grown, say. */
static void popup_handle_reposition(struct wl_listener *listener, void *data) {
	struct qoo_popup *popup = wl_container_of(listener, popup, reposition);
	if (popup->xdg_popup->base->initialized) {
		popup_fit(popup);
	}
}

static void popup_handle_unmap(struct wl_listener *listener, void *data) {
	struct qoo_popup *popup = wl_container_of(listener, popup, unmap);
	qoo_cursor_menu_gone(popup->server, popup->xdg_popup->base->surface);
}

static void popup_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_popup *popup = wl_container_of(listener, popup, destroy);
	wl_list_remove(&popup->commit.link);
	wl_list_remove(&popup->reposition.link);
	wl_list_remove(&popup->unmap.link);
	wl_list_remove(&popup->destroy.link);
	free(popup);
}

static void server_new_xdg_popup(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_xdg_popup);
	struct wlr_xdg_popup *xdg_popup = data;
	if (!xdg_popup->parent) {
		return; // a bar's popup: it gets its parent later (see layer.c)
	}
	struct wlr_xdg_surface *parent =
		wlr_xdg_surface_try_from_wlr_surface(xdg_popup->parent);
	if (!parent || !parent->data) {
		return;
	}
	struct qoo_popup *popup = calloc(1, sizeof(*popup));
	popup->xdg_popup = xdg_popup;
	popup->server = server;
	struct wlr_scene_tree *parent_tree = parent->data;
	xdg_popup->base->data =
		wlr_scene_xdg_surface_create(parent_tree, xdg_popup->base);

	popup->commit.notify = popup_handle_commit;
	wl_signal_add(&xdg_popup->base->surface->events.commit, &popup->commit);
	popup->reposition.notify = popup_handle_reposition;
	wl_signal_add(&xdg_popup->events.reposition, &popup->reposition);
	popup->unmap.notify = popup_handle_unmap; // (after its scene has gone)
	wl_signal_add(&xdg_popup->base->surface->events.unmap, &popup->unmap);
	popup->destroy.notify = popup_handle_destroy;
	wl_signal_add(&xdg_popup->events.destroy, &popup->destroy);
}

/* wlroots does not yet handle xdg-toplevel-tag-v1. Only a tag set before
 * first map can help to place a window. Ignore later changes, even across
 * unmaps, and descriptions (we never show the tag). */
static void tag_destroy(struct wl_client *client, struct wl_resource *resource) {
	wl_resource_destroy(resource);
}

static void tag_set(struct wl_client *client, struct wl_resource *resource,
		struct wl_resource *window, const char *tag) {
	struct wlr_xdg_toplevel *xdg = wlr_xdg_toplevel_from_resource(window);
	struct wlr_scene_tree *tree = xdg ? xdg->base->data : NULL;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	if (!toplevel || toplevel->tag_closed) return;
	toplevel->tag_closed = true;
	size_t length = strnlen(tag, sizeof(toplevel->reopen_tag));
	if (length == sizeof(toplevel->reopen_tag)) return;
	for (size_t i = 0; i < length; i++) {
		if (tag[i] < ' ' || tag[i] > '~') return;
	}
	memcpy(toplevel->reopen_tag, tag, length + 1);
}

static void tag_description(struct wl_client *client, struct wl_resource *resource,
		struct wl_resource *window, const char *description) {
}

static const struct xdg_toplevel_tag_manager_v1_interface tag_impl = {
	.destroy = tag_destroy,
	.set_toplevel_tag = tag_set,
	.set_toplevel_description = tag_description,
};

static void tag_bind(struct wl_client *client, void *data, uint32_t version, uint32_t id) {
	struct wl_resource *resource = wl_resource_create(client,
		&xdg_toplevel_tag_manager_v1_interface, (int)version, id);
	if (!resource) {
		wl_client_post_no_memory(client);
		return;
	}
	wl_resource_set_implementation(resource, &tag_impl, NULL, NULL);
}

void qoo_toplevel_init(struct qoo_server *server) {
	wl_list_init(&server->toplevels);
	server->xdg_shell = wlr_xdg_shell_create(server->display, 5);
	wlr_xdg_wm_dialog_v1_create(server->display, 1);
	wl_global_create(server->display, &xdg_toplevel_tag_manager_v1_interface, 1, NULL, tag_bind);
	server->new_xdg_toplevel.notify = server_new_xdg_toplevel;
	wl_signal_add(&server->xdg_shell->events.new_toplevel,
		&server->new_xdg_toplevel);
	server->new_xdg_popup.notify = server_new_xdg_popup;
	wl_signal_add(&server->xdg_shell->events.new_popup, &server->new_xdg_popup);

	server->decoration_mgr = wlr_xdg_decoration_manager_v1_create(server->display);
	server->new_decoration.notify = server_new_decoration;
	wl_signal_add(&server->decoration_mgr->events.new_toplevel_decoration,
		&server->new_decoration);
	server->old_decoration_mgr = wlr_server_decoration_manager_create(server->display);
	wlr_server_decoration_manager_set_default_mode(server->old_decoration_mgr,
		WLR_SERVER_DECORATION_MANAGER_MODE_SERVER);
	server->new_old_decoration.notify = server_new_old_decoration;
	wl_signal_add(&server->old_decoration_mgr->events.new_decoration,
		&server->new_old_decoration);
}
