/*
 * Layer-shell clients: bars, wallpapers, notification daemons and launchers
 * written by other people (waybar, swaybg, mako, fuzzel, ...).
 *
 * They are ordinary apps as far as input goes: each has its private seat,
 * and a cursor's pointer drives it while over it. One that asks for the
 * keyboard gets the keyboard of a single cursor (the one that started it, or
 * the one that clicks it), never everyone's.
 */
#include <stdlib.h>

#include "qoo.h"

struct layer_popup {
	struct wlr_xdg_popup *xdg_popup;
	struct qoo_layer *layer;
	struct wl_listener commit;
	struct wl_listener reposition;
	struct wl_listener unmap;
	struct wl_listener destroy;
};

static struct qoo_layer *layer_from_node(struct wlr_scene_node *node) {
	struct wlr_scene_tree *tree = node->parent;
	while (tree != NULL && tree->node.data == NULL) {
		tree = tree->node.parent;
	}
	struct qoo_layer *layer = tree ? tree->node.data : NULL;
	return layer && layer->kind == QOO_NODE_LAYER ? layer : NULL;
}

/* A layer-shell surface (or one of its popups) under a point, if any. */
bool qoo_layer_hit_test(struct qoo_server *server, int shell_layer, double lx,
		double ly, struct qoo_hit *hit) {
	double sx, sy;
	struct wlr_scene_node *node = wlr_scene_node_at(
		&server->layer_shell_tree[shell_layer]->node, lx, ly, &sx, &sy);
	if (!node || node->type != WLR_SCENE_NODE_BUFFER) {
		return false;
	}
	struct wlr_scene_surface *scene_surface =
		wlr_scene_surface_try_from_buffer(wlr_scene_buffer_from_node(node));
	struct qoo_layer *layer = layer_from_node(node);
	if (!scene_surface || !layer) {
		return false;
	}
	hit->part = QOO_HIT_SURFACE;
	hit->layer = layer;
	hit->surface = scene_surface->surface;
	hit->node = node;
	hit->sx = sx;
	hit->sy = sy;
	return true;
}

/*
 * Position every layer surface on a screen and work out what is left over
 * for windows. Overlays and backgrounds may cover the whole screen; bars and
 * the like live below qoo's own panel.
 */
void qoo_layer_arrange(struct qoo_output *output) {
	if (!output) {
		return;
	}
	struct qoo_server *server = output->server;
	struct wlr_box full;
	wlr_output_layout_get_box(server->output_layout, output->wlr_output, &full);
	if (full.width <= 0 || full.height <= 0) {
		return;
	}
	struct wlr_box below_panel = full;
	if (below_panel.height > server->panel_height) {
		below_panel.y += server->panel_height;
		below_panel.height -= server->panel_height;
	}
	struct wlr_box usable = below_panel;
	struct wlr_box unused; // (what one that is out of sight would leave)

	static const int order[] = {
		ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, ZWLR_LAYER_SHELL_V1_LAYER_TOP,
		ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM, ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND,
	};
	/* Surfaces that reserve space go first, so the rest fit around them. */
	for (int pass = 0; pass < 2; pass++) {
		for (int i = 0; i < 4; i++) {
			struct qoo_layer *layer;
			wl_list_for_each(layer, &server->layers, link) {
				struct wlr_layer_surface_v1 *ls = layer->layer_surface;
				if (layer->output != output || !ls->initialized ||
						(int)ls->current.layer != order[i] ||
						(ls->current.exclusive_zone > 0) != (pass == 0)) {
					continue;
				}
				bool whole_screen =
					order[i] == ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY ||
					order[i] == ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND;
				unused = usable;
				wlr_scene_layer_surface_v1_configure(layer->scene,
					whole_screen ? &full : &below_panel,
					layer->put_away ? &unused : &usable);
			}
		}
	}
	/* However much they ask for (a margin can be less than nothing), windows
	 * stay below the panel and have some room. */
	if (!wlr_box_intersection(&usable, &usable, &below_panel) ||
			usable.width < below_panel.width / 4 ||
			usable.height < below_panel.height / 4) {
		usable = below_panel;
	}
	qoo_layer_covered(output);
	if (!wlr_box_equal(&output->usable, &usable)) {
		/* A bar appeared, went away or changed size. */
		output->usable = usable;
		qoo_plane_touch(output);
		qoo_toplevel_reflow(server);
		qoo_notify_relayout(server, false);
	}
}

/* A picture shows it where it was, in front of what it was. */
static void layer_counts(struct qoo_layer *layer) {
	struct wlr_box now = {0};
	int in = layer->layer_surface->current.layer;
	if (layer->mapped && wlr_scene_node_coords(&layer->scene->tree->node, &now.x, &now.y)) {
		now.width = layer->layer_surface->surface->current.width;
		now.height = layer->layer_surface->surface->current.height;
	} else {
		now = (struct wlr_box){0};
	}
	bool other = in != layer->counted_in && !wlr_box_empty(&now); // (else it is in no picture)
	if (other || !wlr_box_equal(&now, &layer->counted)) {
		layer->counted = now;
		layer->counted_in = in;
		qoo_arrange_changed(layer->server, layer->output);
	}
}

/* Bars above the windows are put away while a full-screen window is on top
 * of their screen. */
void qoo_layer_covered(struct qoo_output *output) {
	struct qoo_layer *layer;
	wl_list_for_each(layer, &output->server->layers, link) {
		struct wlr_layer_surface_v1 *ls = layer->layer_surface;
		if (layer->output != output || !ls->initialized) {
			continue;
		}
		bool hidden = output->covered &&
			ls->current.layer == ZWLR_LAYER_SHELL_V1_LAYER_TOP;
		wlr_scene_node_set_enabled(&layer->scene->tree->node,
			layer->mapped && !hidden && !layer->put_away);
		layer_counts(layer);
	}
}

void qoo_layer_describe(struct qoo_server *server, FILE *out) {
	static const char *names[] = {"background", "bottom", "top", "overlay"};
	static const char *keyboard[] = {"none", "exclusive", "on-demand"};
	fputs("{\"ok\":true,\"layers\":[", out);
	bool first = true;
	struct qoo_layer *layer;
	wl_list_for_each_reverse(layer, &server->layers, link) {
		struct wlr_layer_surface_v1 *ls = layer->layer_surface;
		int lx = 0, ly = 0;
		wlr_scene_node_coords(&layer->scene->tree->node, &lx, &ly);
		fprintf(out, "%s{\"namespace\":\"", first ? "" : ",");
		for (const char *p = ls->namespace ? ls->namespace : ""; *p; p++) {
			if (*p != '"' && *p != '\\' && (unsigned char)*p >= 0x20) {
				fputc(*p, out);
			}
		}
		fprintf(out, "\",\"layer\":\"%s\",\"output\":\"%s\",\"pid\":%d,"
			"\"mapped\":%s,\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
			"\"exclusive_zone\":%d,\"keyboard\":\"%s\",\"popups\":%d,\"typing\":[",
			names[ls->current.layer > 3 ? 3 : ls->current.layer],
			layer->output ? layer->output->wlr_output->name : "",
			(int)layer->cseat->pid, layer->mapped ? "true" : "false", lx, ly,
			(int)ls->current.actual_width, (int)ls->current.actual_height,
			ls->current.exclusive_zone,
			keyboard[ls->current.keyboard_interactive > 2 ? 0 :
				ls->current.keyboard_interactive],
			wl_list_length(&ls->popups));
		first = false;
		bool first_cursor = true;
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (cursor->layer_focus == layer) {
				fprintf(out, "%s%u", first_cursor ? "" : ",", cursor->id);
				first_cursor = false;
			}
		}
		fputs("]}", out);
	}
	fputs("]}", out);
}

static void layer_drop_focus(struct qoo_layer *layer) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &layer->server->cursors, link) {
		if (cursor->layer_focus == layer) {
			qoo_cursor_set_layer_focus(cursor, NULL);
		}
	}
}

static void layer_update_pointers(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

static uint64_t last_did(struct qoo_cursor *cursor) {
	return cursor->key_seq > cursor->pointer_seq ? cursor->key_seq : cursor->pointer_seq;
}

/* Whose program is it? Nobody's, if whoever started it has gone: it is not
 * then taken for the doing of someone else. */
static struct qoo_cursor *layer_owner(struct qoo_server *server,
		struct qoo_cseat *cs) {
	struct qoo_cursor *owner = cs->keyboard_owner ? cs->keyboard_owner :
		qoo_cursor_for_pid(server, cs->pid, cs);
	if (owner || qoo_pid_orphan(server, cs->pid)) {
		return owner;
	}
	/* (Nobody's in particular: a person's, then, and not an agent's.) */
	struct qoo_cursor *cursor, *last = NULL;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (!qoo_cursor_roams(cursor) && (!last || last_did(cursor) > last_did(last))) {
			last = cursor;
		}
	}
	return last;
}

/* A surface that insists on a keyboard gets one cursor's: that of whoever
 * started the program. */
static void layer_claim_keyboard(struct qoo_layer *layer) {
	if (!layer->mapped || layer->put_away || layer->layer_surface->current.keyboard_interactive !=
			ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_EXCLUSIVE) {
		return;
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &layer->server->cursors, link) {
		if (cursor->layer_focus == layer) {
			return; // somebody is typing into it already
		}
	}
	struct qoo_cursor *owner = layer_owner(layer->server, layer->cseat);
	if (owner) {
		qoo_cursor_set_layer_focus(owner, layer);
	}
}

/* What a lent cursor's program shows on a screen is only there while that
 * cursor is: it may be working on a desktop nobody is looking at. */
void qoo_layer_sync_lent(struct qoo_server *server) {
	struct qoo_layer *layer;
	wl_list_for_each(layer, &server->layers, link) {
		struct qoo_cursor *cursor = layer->lent_to ?
			qoo_cursor_by_id(server, layer->lent_to) : NULL;
		bool put_away = cursor && cursor->away &&
			cursor->away_output == layer->output && qoo_cursor_roams(cursor);
		if (put_away == layer->put_away) {
			continue;
		}
		layer->put_away = put_away;
		if (put_away) {
			layer_drop_focus(layer);
		}
		qoo_layer_arrange(layer->output);
		layer_claim_keyboard(layer);
	}
}

/* That cursor is going. Something of it that nobody has seen does not turn
 * up in front of someone else now. */
void qoo_layer_cursor_gone(struct qoo_server *server, uint32_t id) {
	struct qoo_layer *layer, *tmp;
	wl_list_for_each_safe(layer, tmp, &server->layers, link) {
		if (layer->lent_to != id) {
			continue;
		}
		layer->lent_to = 0;
		if (layer->put_away) {
			wlr_layer_surface_v1_destroy(layer->layer_surface);
		}
	}
}

static void layer_handle_map(struct wl_listener *listener, void *data) {
	struct qoo_layer *layer = wl_container_of(listener, layer, map);
	layer->mapped = true;
	qoo_layer_arrange(layer->output);
	layer_counts(layer);
	layer_claim_keyboard(layer);
	layer_update_pointers(layer->server);
}

static void layer_handle_unmap(struct wl_listener *listener, void *data) {
	struct qoo_layer *layer = wl_container_of(listener, layer, unmap);
	layer->mapped = false;
	layer_counts(layer);
	layer_drop_focus(layer);
	qoo_layer_arrange(layer->output);
	layer_update_pointers(layer->server);
}

static void layer_handle_commit(struct wl_listener *listener, void *data) {
	struct qoo_layer *layer = wl_container_of(listener, layer, commit);
	struct wlr_layer_surface_v1 *ls = layer->layer_surface;
	if (!ls->initialized) {
		return;
	}
	if (ls->initial_commit || ls->current.committed != 0) {
		wlr_scene_node_reparent(&layer->scene->tree->node,
			layer->server->layer_shell_tree[ls->current.layer]);
		qoo_layer_arrange(layer->output);
	} else {
		layer_counts(layer); // (what it draws may have another size)
	}
	if (layer->mapped && ls->current.keyboard_interactive ==
			ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_NONE) {
		layer_drop_focus(layer);
	}
	layer_claim_keyboard(layer); // (it may have asked for one after mapping)
}

static void layer_handle_destroy(struct wl_listener *listener, void *data) {
	struct qoo_layer *layer = wl_container_of(listener, layer, destroy);
	layer_drop_focus(layer);
	wl_list_remove(&layer->map.link);
	wl_list_remove(&layer->unmap.link);
	wl_list_remove(&layer->commit.link);
	wl_list_remove(&layer->destroy.link);
	wl_list_remove(&layer->new_popup.link);
	wl_list_remove(&layer->link);
	struct qoo_output *output = layer->output;
	free(layer); // (its scene tree is destroyed by the scene helper)
	if (output) {
		qoo_layer_arrange(output);
	}
}

/* ---- popups of layer surfaces (a bar's menus) -------------------------- */

static void layer_popup_fit(struct layer_popup *popup) {
	struct qoo_layer *layer = popup->layer;
	if (!layer->output) {
		return;
	}
	struct wlr_box box;
	wlr_output_layout_get_box(layer->server->output_layout,
		layer->output->wlr_output, &box);
	int lx, ly;
	wlr_scene_node_coords(&layer->scene->tree->node, &lx, &ly);
	box.x -= lx;
	box.y -= ly;
	wlr_xdg_popup_unconstrain_from_box(popup->xdg_popup, &box);
}

static void layer_popup_handle_commit(struct wl_listener *listener, void *data) {
	struct layer_popup *popup = wl_container_of(listener, popup, commit);
	if (popup->xdg_popup->base->initial_commit) {
		layer_popup_fit(popup);
		wlr_xdg_surface_schedule_configure(popup->xdg_popup->base);
	}
}

static void layer_popup_handle_reposition(struct wl_listener *listener, void *data) {
	struct layer_popup *popup = wl_container_of(listener, popup, reposition);
	if (popup->xdg_popup->base->initialized) {
		layer_popup_fit(popup);
	}
}

static void layer_popup_handle_unmap(struct wl_listener *listener, void *data) {
	struct layer_popup *popup = wl_container_of(listener, popup, unmap);
	qoo_cursor_menu_gone(popup->layer->server, popup->xdg_popup->base->surface);
}

static void layer_popup_handle_destroy(struct wl_listener *listener, void *data) {
	struct layer_popup *popup = wl_container_of(listener, popup, destroy);
	wl_list_remove(&popup->commit.link);
	wl_list_remove(&popup->reposition.link);
	wl_list_remove(&popup->unmap.link);
	wl_list_remove(&popup->destroy.link);
	free(popup);
}

static void layer_handle_new_popup(struct wl_listener *listener, void *data) {
	struct qoo_layer *layer = wl_container_of(listener, layer, new_popup);
	struct wlr_xdg_popup *xdg_popup = data;
	struct layer_popup *popup = calloc(1, sizeof(*popup));
	popup->xdg_popup = xdg_popup;
	popup->layer = layer;
	/* Nested popups find this tree through their parent's data. */
	xdg_popup->base->data =
		wlr_scene_xdg_surface_create(layer->scene->tree, xdg_popup->base);
	popup->commit.notify = layer_popup_handle_commit;
	wl_signal_add(&xdg_popup->base->surface->events.commit, &popup->commit);
	popup->reposition.notify = layer_popup_handle_reposition;
	wl_signal_add(&xdg_popup->events.reposition, &popup->reposition);
	popup->unmap.notify = layer_popup_handle_unmap; // (after its scene has gone)
	wl_signal_add(&xdg_popup->base->surface->events.unmap, &popup->unmap);
	popup->destroy.notify = layer_popup_handle_destroy;
	wl_signal_add(&xdg_popup->events.destroy, &popup->destroy);
}

/* ---- lifecycle --------------------------------------------------------- */

static void server_new_layer_surface(struct wl_listener *listener, void *data) {
	struct qoo_server *server =
		wl_container_of(listener, server, new_layer_surface);
	struct wlr_layer_surface_v1 *ls = data;
	struct qoo_cseat *cs = qoo_cseat_for_client(server,
		wl_resource_get_client(ls->resource));

	struct qoo_cursor *owner = cs ? layer_owner(server, cs) : NULL;
	if (!ls->output) {
		/* No screen asked for: the one its cursor is on, else the first. */
		if (owner) {
			ls->output = wlr_output_layout_output_at(server->output_layout,
				owner->wlr_cursor->x, owner->wlr_cursor->y);
		}
		if (!ls->output && !wl_list_empty(&server->outputs)) {
			struct qoo_output *first =
				wl_container_of(server->outputs.next, first, link);
			ls->output = first->wlr_output;
		}
	}
	if (!ls->output || !cs) {
		wlr_layer_surface_v1_destroy(ls);
		return;
	}

	struct qoo_layer *layer = calloc(1, sizeof(*layer));
	layer->kind = QOO_NODE_LAYER;
	layer->server = server;
	layer->layer_surface = ls;
	layer->cseat = cs;
	layer->output = ls->output->data;
	layer->scene = wlr_scene_layer_surface_v1_create(
		server->layer_shell_tree[ls->pending.layer], ls);
	layer->scene->tree->node.data = layer;
	ls->data = layer;
	if (owner && qoo_cursor_roams(owner)) {
		layer->lent_to = owner->id;
		layer->put_away = owner->away && owner->away_output == layer->output;
	}
	wl_list_insert(&server->layers, &layer->link);

	layer->map.notify = layer_handle_map;
	wl_signal_add(&ls->surface->events.map, &layer->map);
	layer->unmap.notify = layer_handle_unmap;
	wl_signal_add(&ls->surface->events.unmap, &layer->unmap);
	layer->commit.notify = layer_handle_commit;
	wl_signal_add(&ls->surface->events.commit, &layer->commit);
	layer->destroy.notify = layer_handle_destroy;
	wl_signal_add(&ls->events.destroy, &layer->destroy);
	layer->new_popup.notify = layer_handle_new_popup;
	wl_signal_add(&ls->events.new_popup, &layer->new_popup);
}

/* A screen is going away: its layer surfaces go with it. */
void qoo_layer_output_destroy(struct qoo_output *output) {
	struct qoo_layer *layer, *tmp;
	wl_list_for_each_safe(layer, tmp, &output->server->layers, link) {
		if (layer->output == output) {
			layer->output = NULL;
			wlr_layer_surface_v1_destroy(layer->layer_surface);
		}
	}
}

void qoo_layer_init(struct qoo_server *server) {
	wl_list_init(&server->layers);
	server->layer_shell = wlr_layer_shell_v1_create(server->display, 4);
	server->new_layer_surface.notify = server_new_layer_surface;
	wl_signal_add(&server->layer_shell->events.new_surface,
		&server->new_layer_surface);
}
