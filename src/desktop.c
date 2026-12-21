/*
 * Desktops, and which screen a window belongs to.
 *
 * Every screen has its own row of desktops and shows one of them at a time.
 * A window lives on one desktop of one screen, and is only drawn (and only
 * reachable) while that desktop is up. So two people at two screens, or one
 * person and a remote viewer on a virtual screen, each flip through their
 * own desktops without moving anything under the other.
 *
 * Focus stays per cursor here too. When a desktop is put away, the cursors
 * that were typing in its windows are remembered on those windows and get
 * them back when the desktop returns; nobody else's focus is touched.
 */
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

struct qoo_output *qoo_cursor_output(struct qoo_cursor *cursor) {
	return qoo_output_at(cursor->server, cursor->wlr_cursor->x,
		cursor->wlr_cursor->y);
}

bool qoo_toplevel_on_current(struct qoo_toplevel *toplevel) {
	return !toplevel->output || toplevel->desktop == toplevel->output->desktop;
}

void qoo_toplevel_update_visibility(struct qoo_toplevel *toplevel) {
	wlr_scene_node_set_enabled(&toplevel->tree->node,
		qoo_toplevel_visible(toplevel));
	qoo_arrange_changed(toplevel->server, NULL);
	qoo_covered_update(toplevel->server);
	qoo_grant_fence_sweep(toplevel->server);
}

static void update_pointers(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* The topmost window showing on a screen that no cursor is typing in. */
static struct qoo_toplevel *free_window_on(struct qoo_output *output) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (toplevel->output == output && qoo_toplevel_visible(toplevel) &&
				qoo_toplevel_focus_count(toplevel) == 0) {
			return toplevel;
		}
	}
	return NULL;
}

static void desktop_switch(struct qoo_output *output, int desktop,
		struct qoo_cursor *by) {
	struct qoo_server *server = output->server;
	int old = output->desktop;
	struct qoo_cursor *cursor;
	struct qoo_toplevel *toplevel;

	/* A window somebody is holding (dragging, resizing) comes along. */
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *held = cursor->grabbed;
		if (held && held->output == output && held->desktop == old) {
			held->desktop = desktop;
		}
	}

	/* Remember who was typing where, then let go. */
	uint32_t lost[32];
	int nlost = 0;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output != output || toplevel->desktop != old) {
			continue;
		}
		toplevel->nparked = 0;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (cursor->focus == toplevel && toplevel->nparked < QOO_MAX_PARKED) {
				toplevel->parked[toplevel->nparked++] = cursor->id;
			}
		}
	}
	output->desktop = desktop;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *focus = cursor->focus;
		if (focus && focus->output == output && focus->desktop == old) {
			if (nlost < 32) {
				lost[nlost++] = cursor->id;
			}
			qoo_cursor_set_focus_quiet(cursor, NULL);
		}
	}
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output) {
			qoo_toplevel_update_visibility(toplevel);
		}
	}

	/* The desktop coming up: everyone gets back the window they had. */
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output != output || toplevel->desktop != desktop) {
			continue;
		}
		for (int i = 0; i < toplevel->nparked && !toplevel->minimized; i++) {
			cursor = qoo_cursor_by_id(server, toplevel->parked[i]);
			if (cursor && !cursor->focus) {
				qoo_cursor_set_focus_quiet(cursor, toplevel);
			}
		}
		toplevel->nparked = 0;
	}
	/* Whoever asked, and whoever just lost their window, is not left typing
	 * into nothing if there is a free window to be had here. */
	wl_list_for_each(cursor, &server->cursors, link) {
		bool involved = cursor == by;
		for (int i = 0; i < nlost && !involved; i++) {
			involved = lost[i] == cursor->id;
		}
		if (!involved || cursor->focus || qoo_cursor_output(cursor) != output) {
			continue;
		}
		toplevel = free_window_on(output);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	update_pointers(server);
	qoo_panel_update(server);
	wlr_log(WLR_INFO, "%s shows desktop %d", output->wlr_output->name,
		desktop + 1);
}

void qoo_desktop_go(struct qoo_output *output, int desktop,
		struct qoo_cursor *by, bool take) {
	struct qoo_server *server = output->server;
	if (desktop < 0 || desktop >= server->desktops ||
			desktop == output->desktop) {
		return;
	}
	if (take && by && by->focus && by->focus->output == output &&
			qoo_toplevel_visible(by->focus)) {
		by->focus->desktop = desktop; // (it is shown again in a moment)
	}
	desktop_switch(output, desktop, by);
}

/* Put a window on another desktop of its screen, without following it. */
void qoo_toplevel_send_to_desktop(struct qoo_toplevel *toplevel, int desktop) {
	struct qoo_server *server = toplevel->server;
	if (!toplevel->output || desktop < 0 || desktop >= server->desktops ||
			desktop == toplevel->desktop) {
		return;
	}
	toplevel->desktop = desktop;
	toplevel->nparked = 0;
	if (!qoo_toplevel_on_current(toplevel)) {
		/* Out of sight: whoever was in it moves on, as when it closes. */
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			qoo_cursor_forget_toplevel(cursor, toplevel);
		}
		qoo_toplevel_refresh_focus(toplevel);
	}
	qoo_toplevel_update_visibility(toplevel);
	update_pointers(server);
	qoo_panel_update(server);
}

/* Move a window to another screen, onto the desktop that screen is showing,
 * keeping its place relative to the screen's corner. */
void qoo_toplevel_send_to_output(struct qoo_toplevel *toplevel,
		struct qoo_output *output) {
	struct qoo_server *server = toplevel->server;
	struct qoo_output *old = toplevel->output;
	if (!output || old == output || wlr_box_empty(&output->box)) {
		return;
	}
	struct wlr_box frame;
	qoo_toplevel_frame_box(toplevel, &frame);
	int dx = output->usable.x - (old ? old->usable.x : frame.x);
	int dy = output->usable.y - (old ? old->usable.y : frame.y);
	bool was_visible = qoo_toplevel_visible(toplevel);
	toplevel->output = output;
	toplevel->desktop = output->desktop;
	toplevel->nparked = 0;
	toplevel->saved.x += dx;
	toplevel->saved.y += dy;
	toplevel->unfull.x += dx;
	toplevel->unfull.y += dy;
	int x = frame.x + dx, y = frame.y + dy;
	if (x + frame.width > output->usable.x + output->usable.width) {
		x = output->usable.x + output->usable.width - frame.width;
	}
	if (y + frame.height > output->usable.y + output->usable.height) {
		y = output->usable.y + output->usable.height - frame.height;
	}
	x = x < output->usable.x ? output->usable.x : x;
	y = y < output->usable.y ? output->usable.y : y;
	wlr_scene_node_set_position(&toplevel->tree->node, x, y);
	qoo_arrange_changed(toplevel->server, NULL);
	qoo_toplevel_refit(toplevel); // a tiled window fills its new screen
	qoo_toplevel_update_visibility(toplevel);
	if (!was_visible && qoo_toplevel_visible(toplevel)) {
		qoo_toplevel_raise(toplevel);
	}
	update_pointers(server);
	qoo_panel_update(server);
}

void qoo_toplevel_send_direction(struct qoo_toplevel *toplevel,
		enum wlr_direction direction) {
	struct qoo_server *server = toplevel->server;
	struct qoo_output *from = toplevel->output;
	if (!from) {
		return;
	}
	struct wlr_output *next = wlr_output_layout_adjacent_output(
		server->output_layout, direction, from->wlr_output,
		from->box.x + from->box.width / 2.0, from->box.y + from->box.height / 2.0);
	if (next && next->data) {
		qoo_toplevel_send_to_output(toplevel, next->data);
	}
}

void qoo_toplevel_follow(struct qoo_toplevel *toplevel, double lx, double ly) {
	struct qoo_output *output = qoo_output_at(toplevel->server, lx, ly);
	if (!output || output == toplevel->output) {
		return;
	}
	toplevel->output = output;
	toplevel->desktop = output->desktop;
	toplevel->nparked = 0;
	qoo_toplevel_update_visibility(toplevel);
	qoo_panel_update(toplevel->server);
}

static struct qoo_output *any_other_output(struct qoo_output *output) {
	struct qoo_output *other;
	wl_list_for_each_reverse(other, &output->server->outputs, link) {
		if (other != output && other->wlr_output->enabled &&
				!wlr_box_empty(&other->box)) {
			return other;
		}
	}
	return NULL;
}

/* A screen was unplugged or switched off: its windows move to one that is
 * left. What was showing stays showing; the rest keep their desktop number. */
void qoo_desktop_output_gone(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	struct qoo_output *target = any_other_output(output);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output != output) {
			continue;
		}
		bool showing = toplevel->desktop == output->desktop;
		toplevel->output = target;
		toplevel->nparked = 0;
		if (!target) {
			continue; // no screens at all; adopted when one appears
		}
		int dx = target->box.x - output->box.x, dy = target->box.y - output->box.y;
		qoo_arrange_changed(toplevel->server, NULL);
		wlr_scene_node_set_position(&toplevel->tree->node,
			toplevel->tree->node.x + dx, toplevel->tree->node.y + dy);
		toplevel->saved.x += dx;
		toplevel->saved.y += dy;
		toplevel->unfull.x += dx;
		toplevel->unfull.y += dy;
		if (showing) {
			toplevel->desktop = target->desktop;
		} else {
			struct qoo_cursor *cursor;
			wl_list_for_each(cursor, &server->cursors, link) {
				qoo_cursor_forget_toplevel(cursor, toplevel);
			}
		}
		qoo_toplevel_update_visibility(toplevel);
	}
	output->box = (struct wlr_box){0};
	qoo_grant_output_gone(output);
	qoo_panel_update(server);
}

/* Screens moved, appeared or went: windows stay with their own screen. */
void qoo_desktop_layout_changed(struct qoo_server *server) {
	struct qoo_output *output;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_box box;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output, &box);
		if (wlr_box_empty(&box)) {
			continue; // switched off: dealt with below, once the rest is known
		}
		int dx = box.x - output->box.x, dy = box.y - output->box.y;
		if (!wlr_box_empty(&output->box) && (dx || dy)) {
			wl_list_for_each(toplevel, &server->toplevels, link) {
				if (toplevel->output != output) {
					continue;
				}
				qoo_arrange_changed(toplevel->server, NULL);
				wlr_scene_node_set_position(&toplevel->tree->node,
					toplevel->tree->node.x + dx, toplevel->tree->node.y + dy);
				toplevel->saved.x += dx;
				toplevel->saved.y += dy;
				toplevel->unfull.x += dx;
				toplevel->unfull.y += dy;
			}
		}
		output->box = box;
	}
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_box box;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output, &box);
		if (wlr_box_empty(&box) && !wlr_box_empty(&output->box)) {
			qoo_desktop_output_gone(output);
		}
	}
	/* Windows left without a screen take the first one there is. */
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output) {
			continue;
		}
		struct wlr_box frame;
		qoo_toplevel_frame_box(toplevel, &frame);
		output = qoo_output_at(server, frame.x + frame.width / 2.0,
			frame.y + frame.height / 2.0);
		if (output) {
			toplevel->output = output;
			toplevel->desktop = output->desktop;
			qoo_toplevel_update_visibility(toplevel);
		}
	}
}

void qoo_desktop_describe(struct qoo_server *server, FILE *out) {
	fprintf(out, "{\"ok\":true,\"count\":%d,\"screens\":[", server->desktops);
	bool first = true;
	struct qoo_output *output;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		if (wlr_box_empty(&output->box) ||
				(server->ipc_fence && output != server->ipc_fence)) {
			continue;
		}
		fprintf(out, "%s{\"output\":\"%s\",\"current\":%d,\"windows\":[",
			first ? "" : ",", output->wlr_output->name, output->desktop + 1);
		first = false;
		for (int d = 0; d < server->desktops; d++) {
			fprintf(out, "%s[", d ? "," : "");
			bool first_window = true;
			struct qoo_toplevel *toplevel;
			wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
				if (toplevel->output == output && toplevel->desktop == d) {
					fprintf(out, "%s%u", first_window ? "" : ",", toplevel->id);
					first_window = false;
				}
			}
			fputc(']', out);
		}
		fputs("]}", out);
	}
	fputs("]}", out);
}

void qoo_desktop_init(struct qoo_server *server) {
	const char *setting = getenv("QOO_DESKTOPS");
	int count = setting && setting[0] ? atoi(setting) : 4;
	server->desktops = count < 1 ? 1 : count > QOO_MAX_DESKTOPS ?
		QOO_MAX_DESKTOPS : count;
}
