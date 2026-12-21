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
	return !toplevel->output || toplevel->sticky ||
		toplevel->desktop == toplevel->output->desktop;
}

void qoo_toplevel_update_visibility(struct qoo_toplevel *toplevel) {
	bool was = toplevel->tree->node.enabled;
	bool moved = qoo_toplevel_apply_view(toplevel);
	if (moved) {
		qoo_toplevel_restack(toplevel->server);
	}
	if (moved || was != toplevel->tree->node.enabled) {
		qoo_arrange_changed(toplevel->server, NULL); // (it came or went somewhere)
	} else {
		qoo_arrange_changed_of(toplevel);
	}
	qoo_covered_update(toplevel->server);
	qoo_grant_fence_sweep(toplevel->server);
}

static void update_pointers(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* The topmost window on a desktop of a screen that no cursor is typing in. */
static struct qoo_toplevel *free_window_on(struct qoo_output *output,
		int desktop) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (toplevel->output == output && qoo_toplevel_visible(toplevel) &&
				(toplevel->desktop == desktop ||
					(toplevel->sticky && desktop == output->desktop)) &&
				qoo_toplevel_focus_count(toplevel) == 0) {
			return toplevel;
		}
	}
	return NULL;
}

/* ---- who is on which desktop -------------------------------------------- */

bool qoo_desktop_open_to(struct qoo_output *output, int desktop,
		struct qoo_cursor *cursor) {
	if (!output || !cursor || desktop < 0 || desktop >= output->ndesktops) {
		return true;
	}
	for (int i = 0; i < QOO_MAX_BARRED; i++) {
		if (output->desktop_barred[desktop][i] == cursor->id) {
			return false;
		}
	}
	return true;
}

/* Is it kept off any desktop of this screen? */
bool qoo_cursor_kept(struct qoo_cursor *cursor, struct qoo_output *output) {
	for (int d = 0; output && d < output->ndesktops; d++) {
		if (!qoo_desktop_open_to(output, d, cursor)) {
			return true;
		}
	}
	return false;
}

/* On the desktop that is showing where it is, and allowed to be. */
bool qoo_cursor_here(struct qoo_cursor *cursor) {
	if (cursor->away) {
		return false;
	}
	struct qoo_output *output = qoo_cursor_output(cursor);
	return !output || qoo_desktop_open_to(output, output->desktop, cursor);
}

/* The desktop it is on (from 0), and of which screen. */
int qoo_cursor_desktop(struct qoo_cursor *cursor, struct qoo_output **output) {
	struct qoo_output *at = cursor->away ? cursor->away_output :
		qoo_cursor_output(cursor);
	if (output) {
		*output = at;
	}
	return !at ? 0 : cursor->away ? cursor->away_desktop : at->desktop;
}

/* Say which desktop of a screen a cursor is on. */
void qoo_cursor_put(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop) {
	cursor->away = desktop != output->desktop;
	cursor->away_output = cursor->away ? output : NULL;
	cursor->away_desktop = desktop;
}

/* A cursor that stayed behind is back once its desktop is showing again
 * (or its screen has gone, and it is wherever it is). */
static void settle(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		/* A program's cursor that has been kept off the desktop it is on
		 * moves to one it may use: the one showing, for preference. */
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(cursor, &at);
		if (qoo_cursor_roams(cursor) && at && !wlr_box_empty(&at->box) &&
				!qoo_desktop_open_to(at, on, cursor)) {
			int to = qoo_desktop_open_to(at, at->desktop, cursor) ? at->desktop : -1;
			for (int d = 0; d < at->ndesktops && to < 0; d++) {
				to = qoo_desktop_open_to(at, d, cursor) ? d : -1;
			}
			if (to >= 0) {
				qoo_launcher_close(cursor);
				qoo_cursor_end_interactive(cursor);
				qoo_cursor_release_buttons(cursor);
				qoo_cursor_park(cursor);
				qoo_cursor_put(cursor, at, to);
			}
		}
		if (!cursor->away) {
			continue;
		}
		bool there = false;
		struct qoo_output *output;
		wl_list_for_each(output, &server->outputs, link) {
			there = there || (output == cursor->away_output &&
				!wlr_box_empty(&output->box));
		}
		if (!there || cursor->away_output->desktop == cursor->away_desktop) {
			cursor->away = false;
			cursor->away_output = NULL;
		}
	}
}

static void unpark_id(struct qoo_output *output, int desktop, uint32_t id,
		struct qoo_toplevel **found) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		if (toplevel->output != output || toplevel->desktop != desktop) {
			continue;
		}
		for (int i = 0; i < toplevel->nparked; i++) {
			if (toplevel->parked[i] == id) {
				toplevel->parked[i] = toplevel->parked[--toplevel->nparked];
				if (found && !*found) {
					*found = toplevel;
				}
				i--;
			}
		}
	}
}

/* Leave the window it is typing in, remembering it for when it is back on
 * that desktop. */
void qoo_cursor_park(struct qoo_cursor *cursor) {
	struct qoo_toplevel *focus = cursor->focus;
	if (!focus) {
		return;
	}
	if (focus->output) {
		unpark_id(focus->output, focus->desktop, cursor->id, NULL);
	}
	if (focus->nparked < QOO_MAX_PARKED) {
		focus->parked[focus->nparked++] = cursor->id;
	}
	qoo_cursor_set_focus_quiet(cursor, NULL);
}

/* Back on a desktop: the window it had there, if it is still there. */
void qoo_cursor_unpark(struct qoo_cursor *cursor) {
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	if (cursor->focus || !output) {
		return;
	}
	struct qoo_toplevel *found = NULL;
	unpark_id(output, desktop, cursor->id, &found);
	if (found && !found->minimized && qoo_toplevel_visible(found)) {
		qoo_cursor_set_focus_quiet(cursor, found);
	}
}

/* It used its mouse or keyboard: a qooer that stayed behind comes over to
 * the desktop that is showing, if that one is open to it. One lent to a
 * program does not: it works where it was put, and waits. */
void qoo_cursor_arrive(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	if (!cursor->away || qoo_grant_for_cursor(server, cursor->id)) {
		return;
	}
	struct qoo_output *output = qoo_cursor_output(cursor);
	if (output && !qoo_desktop_open_to(output, output->desktop, cursor)) {
		return;
	}
	cursor->away = false;
	cursor->away_output = NULL;
	qoo_cursor_update_pointer(cursor, qoo_now_msec()); // (shows it; its window back)
	if (!cursor->focus && output) {
		struct qoo_toplevel *toplevel = free_window_on(output, output->desktop);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	qoo_panel_update(server);
}

static void desktop_switch(struct qoo_output *output, int desktop,
		struct qoo_cursor *by) {
	struct qoo_server *server = output->server;
	int old = output->desktop;
	struct qoo_cursor *cursor;
	struct qoo_toplevel *toplevel;

	/* Who comes along: whoever asked, anyone holding a window or typing in
	 * one that is going there, and, when nobody in particular asked, the
	 * people at the screen. Everyone else stays on the desktop they were
	 * on, and is back when it is. */
	if (by) {
		by->away = false;
		by->away_output = NULL;
	}
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->away || cursor == by || qoo_cursor_output(cursor) != output) {
			continue;
		}
		struct qoo_toplevel *with = cursor->grabbed ? cursor->grabbed : cursor->focus;
		/* (A program's cursor is never taken along: it goes on where it is,
		 * out of sight, and changes desktop when it says so.) */
		bool along = !qoo_cursor_roams(cursor) &&
			((cursor->grabbed && cursor->grabbed->output == output) ||
			(with && with->output == output && with->desktop == desktop &&
				!with->sticky) ||
			(!by && !qoo_grant_for_cursor(server, cursor->id)));
		if (!along || !qoo_desktop_open_to(output, desktop, cursor)) {
			cursor->away = true;
			cursor->away_output = output;
			cursor->away_desktop = old;
		}
	}

	/* A window somebody is holding (dragging, resizing) comes along, and so
	 * do the windows pinned to every desktop. */
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *held = cursor->grabbed;
		if (held && held->output == output && held->desktop == old &&
				!(cursor->away && qoo_cursor_roams(cursor))) {
			held->desktop = desktop;
		}
	}
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output && toplevel->sticky) {
			toplevel->desktop = desktop;
		}
	}

	/* Remember who was typing where, then let go. */
	uint32_t lost[32];
	int nlost = 0;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output != output || toplevel->desktop != old) {
			continue;
		}
		wl_list_for_each(cursor, &server->cursors, link) {
			if (cursor->focus == toplevel &&
					!(cursor->away && qoo_cursor_roams(cursor))) {
				/* (A program's cursor that stays there goes on typing.) */
				unpark_id(output, old, cursor->id, NULL); // (one place each)
				if (toplevel->nparked < QOO_MAX_PARKED) {
					toplevel->parked[toplevel->nparked++] = cursor->id;
				}
			}
		}
	}
	output->desktop = desktop;
	settle(server);
	qoo_views_sync(server); // the old one is kept going for whoever stays on it
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *focus = cursor->focus;
		if (focus && focus->output == output && focus->desktop == old &&
				!qoo_cursor_view(cursor)) {
			if (nlost < 32) {
				lost[nlost++] = cursor->id;
			}
			if (cursor->away && qoo_cursor_roams(cursor)) {
				qoo_cursor_park(cursor); // (it could not be kept going: it waits)
			} else {
				qoo_cursor_set_focus_quiet(cursor, NULL);
			}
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
		int kept = 0;
		for (int i = 0; i < toplevel->nparked; i++) {
			cursor = qoo_cursor_by_id(server, toplevel->parked[i]);
			if (cursor && !qoo_cursor_here(cursor)) {
				toplevel->parked[kept++] = cursor->id; // (for when it is back)
			} else if (cursor && !cursor->focus && !toplevel->minimized) {
				qoo_cursor_set_focus_quiet(cursor, toplevel);
			}
		}
		toplevel->nparked = kept;
	}
	/* Whoever asked, and whoever just lost their window, is not left typing
	 * into nothing if there is a free window to be had here. */
	wl_list_for_each(cursor, &server->cursors, link) {
		bool involved = cursor == by;
		for (int i = 0; i < nlost && !involved; i++) {
			involved = lost[i] == cursor->id;
		}
		if (!involved || cursor->focus || qoo_cursor_output(cursor) != output ||
				!qoo_cursor_here(cursor)) {
			continue;
		}
		toplevel = free_window_on(output, desktop);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	update_pointers(server);
	qoo_panel_update(server);
	wlr_log(WLR_INFO, "%s shows desktop %d", output->wlr_output->name,
		desktop + 1);
}

/* A program's cursor goes to another desktop of its screen. The screen is
 * not turned: if nobody is looking at that desktop it is kept going out of
 * sight, and the cursor works there. */
static void cursor_go(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop, bool take) {
	struct qoo_server *server = output->server;
	struct qoo_output *at = NULL;
	int on = qoo_cursor_desktop(cursor, &at);
	if (desktop < 0 || desktop >= output->ndesktops || at != output ||
			on == desktop || !qoo_desktop_open_to(output, desktop, cursor)) {
		return;
	}
	struct qoo_toplevel *with = take && cursor->focus && !cursor->focus->sticky &&
		!cursor->focus->fullscreen && qoo_toplevel_with(cursor->focus, cursor) ?
		cursor->focus : NULL;
	qoo_launcher_close(cursor);
	qoo_cursor_end_interactive(cursor);
	qoo_cursor_release_buttons(cursor);
	if (with) {
		/* Its window comes along; anyone else typing in it is left without. */
		with->desktop = desktop;
		with->nparked = 0;
		struct qoo_cursor *other;
		wl_list_for_each(other, &server->cursors, link) {
			if (other != cursor && other->focus == with) {
				qoo_cursor_forget_toplevel(other, with);
			}
		}
	} else {
		qoo_cursor_park(cursor);
	}
	qoo_cursor_put(cursor, output, desktop);
	server->view_arrange++; // (what it saw is not where it is now)
	qoo_arrange_changed(server, output);
	qoo_views_sync(server);
	if (with) {
		qoo_toplevel_update_visibility(with);
		qoo_toplevel_refresh_focus(with);
	}
	if (!cursor->focus) {
		qoo_cursor_unpark(cursor);
	}
	if (!cursor->focus) {
		struct qoo_toplevel *toplevel = free_window_on(output, desktop);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	update_pointers(server);
	qoo_panel_update(server);
	wlr_log(WLR_INFO, "cursor %u is on desktop %d of %s", cursor->id, desktop + 1,
		output->wlr_output->name);
}

void qoo_desktop_go(struct qoo_output *output, int desktop,
		struct qoo_cursor *by, bool take) {
	if (by && qoo_cursor_roams(by)) {
		cursor_go(by, output, desktop, take);
		return;
	}
	if (by && by->away && desktop == output->desktop &&
			qoo_cursor_output(by) == output &&
			qoo_desktop_open_to(output, desktop, by)) {
		/* Asking for the one that is showing: one that stayed behind comes
		 * over to it. */
		by->away = false;
		by->away_output = NULL;
		qoo_cursor_update_pointer(by, qoo_now_msec());
		qoo_panel_update(output->server);
		return;
	}
	if (desktop < 0 || desktop >= output->ndesktops ||
			desktop == output->desktop) {
		return;
	}
	if (by && !qoo_desktop_open_to(output, desktop, by)) {
		return; // (kept off that one)
	}
	if (take && by && by->focus && by->focus->output == output &&
			qoo_toplevel_showing(by->focus)) {
		by->focus->desktop = desktop; // (it is shown again in a moment)
	}
	desktop_switch(output, desktop, by);
}

/* Put a window on another desktop of its screen, without following it. */
void qoo_toplevel_send_to_desktop(struct qoo_toplevel *toplevel, int desktop) {
	struct qoo_server *server = toplevel->server;
	if (!toplevel->output || desktop < 0 ||
			desktop >= toplevel->output->ndesktops ||
			desktop == toplevel->desktop) {
		return;
	}
	toplevel->desktop = desktop;
	toplevel->nparked = 0;
	/* Whoever was in it and is not where it has gone moves on, as when it
	 * closes. */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->focus == toplevel && !qoo_toplevel_in_reach(toplevel, cursor)) {
			qoo_cursor_forget_toplevel(cursor, toplevel);
		}
	}
	qoo_toplevel_refresh_focus(toplevel);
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
	settle(server);
	qoo_views_renumber(output, -1, 0); // (nothing of it is kept going)
	qoo_views_sync(server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->hover_output == output) {
			cursor->hover_output = NULL;
			cursor->hover_kind = -1;
		}
	}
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
		fprintf(out, "%s{\"output\":\"%s\",\"current\":%d,\"names\":[",
			first ? "" : ",", output->wlr_output->name, output->desktop + 1);
		for (int d = 0; d < output->ndesktops; d++) {
			fprintf(out, "%s\"", d ? "," : "");
			for (const char *p = output->desktop_names[d]; *p; p++) {
				if (*p == '"' || *p == '\\') fputc('\\', out);
				fputc(*p, out);
			}
			fputc('"', out);
		}
		fputs("],\"made_for\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			fprintf(out, "%s%u", d ? "," : "", output->desktop_owner[d]);
		}
		fputs("],\"colors\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			if (output->desktop_color[d]) {
				fprintf(out, "%s\"#%06x\"", d ? "," : "",
					output->desktop_color[d] & 0xffffff);
			} else {
				fprintf(out, "%snull", d ? "," : "");
			}
		}
		fputs("],\"closed\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			fprintf(out, "%s[", d ? "," : "");
			bool first_id = true;
			for (int i = 0; i < QOO_MAX_BARRED; i++) {
				if (output->desktop_barred[d][i]) {
					fprintf(out, "%s%u", first_id ? "" : ",", output->desktop_barred[d][i]);
					first_id = false;
				}
			}
			fputc(']', out);
		}
		fputs("],\"qooers\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			fprintf(out, "%s[", d ? "," : "");
			bool first_id = true;
			struct qoo_cursor *cursor;
			wl_list_for_each(cursor, &server->cursors, link) {
				struct qoo_output *at;
				if (qoo_cursor_desktop(cursor, &at) == d && at == output) {
					fprintf(out, "%s%u", first_id ? "" : ",", cursor->id);
					first_id = false;
				}
			}
			fputc(']', out);
		}
		/* The ones that are not showing but are kept going, out of sight,
		 * for a program's cursor that is working there. */
		fputs("],\"background\":[", out);
		bool first_bg = true;
		for (int d = 0; d < output->ndesktops; d++) {
			if (qoo_view_of(output, d)) {
				fprintf(out, "%s%d", first_bg ? "" : ",", d + 1);
				first_bg = false;
			}
		}
		fputs("],\"windows\":[", out);
		first = false;
		for (int d = 0; d < output->ndesktops; d++) {
			fprintf(out, "%s[", d ? "," : "");
			bool first_window = true;
			struct qoo_toplevel *toplevel;
			wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
				if (!qoo_desktop_open_to(output, d, server->ipc_cursor)) {
					break; // (not this share's to see)
				}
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

/* ---- a screen's own row of desktops ------------------------------------ */

/* The names of a screen's ordinary desktops, remembered between runs. */
static void desktops_save(struct qoo_output *output) {
	char key[96], value[QOO_MAX_DESKTOPS * 33 + 1] = "";
	snprintf(key, sizeof(key), "desktops.%s", output->wlr_output->name);
	bool first = true;
	for (int d = 0; d < output->ndesktops; d++) {
		if (output->desktop_owner[d]) {
			continue; // (made for a full-screen window: it goes with it)
		}
		if (!first) {
			strcat(value, "|");
		}
		first = false;
		strcat(value, output->desktop_names[d]);
	}
	qoo_setting_set(output->server, key, value);

	/* Their colours, and the qooers kept off each: the same way. (Not the
	 * ones made to be lent: those come and go.) */
	char colors[QOO_MAX_DESKTOPS * 8 + 1] = "";
	char closed[QOO_MAX_DESKTOPS * (QOO_MAX_BARRED * 11 + 1) + 1] = "";
	bool any_color = false, any_closed = false;
	first = true;
	for (int d = 0; d < output->ndesktops; d++) {
		if (output->desktop_owner[d]) {
			continue;
		}
		if (!first) {
			strcat(colors, "|");
			strcat(closed, "|");
		}
		first = false;
		if (output->desktop_color[d]) {
			snprintf(colors + strlen(colors), 8, "#%06x",
				output->desktop_color[d] & 0xffffff);
			any_color = true;
		}
		bool first_id = true;
		for (int i = 0; i < QOO_MAX_BARRED; i++) {
			uint32_t id = output->desktop_barred[d][i];
			if (!id || qoo_grant_dedicated(output->server,
					qoo_cursor_by_id(output->server, id))) {
				continue;
			}
			snprintf(closed + strlen(closed), 12, "%s%u", first_id ? "" : ",", id);
			first_id = false;
			any_closed = true;
		}
	}
	snprintf(key, sizeof(key), "desktop_colors.%s", output->wlr_output->name);
	qoo_setting_set(output->server, key, any_color ? colors : NULL);
	snprintf(key, sizeof(key), "desktop_closed.%s", output->wlr_output->name);
	qoo_setting_set(output->server, key, any_closed ? closed : NULL);
}

static void refresh(struct qoo_server *server) {
	settle(server);
	qoo_views_sync(server);
	update_pointers(server);
	qoo_panel_update(server);
}

/* Let a cursor onto a desktop, or keep it off. It is never kept off the
 * last one of a screen that is open to it. */
bool qoo_desktop_set_open(struct qoo_output *output, int desktop,
		struct qoo_cursor *cursor, bool open) {
	if (!cursor || desktop < 0 || desktop >= output->ndesktops) {
		return false;
	}
	uint32_t *row = output->desktop_barred[desktop];
	if (open == qoo_desktop_open_to(output, desktop, cursor)) {
		return true;
	}
	if (open) {
		for (int i = 0; i < QOO_MAX_BARRED; i++) {
			if (row[i] == cursor->id) {
				row[i] = 0;
			}
		}
	} else {
		int left = 0, slot = -1;
		for (int d = 0; d < output->ndesktops; d++) {
			left += qoo_desktop_open_to(output, d, cursor);
		}
		for (int i = 0; i < QOO_MAX_BARRED; i++) {
			if (!row[i] && slot < 0) {
				slot = i;
			}
		}
		if (left <= 1 || slot < 0) {
			return false;
		}
		row[slot] = cursor->id;
	}
	desktops_save(output);
	refresh(output->server);
	return true;
}

/* Keep a cursor to one desktop of a screen (or, with none, let it onto
 * them all again). */
void qoo_desktop_keep_to(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop) {
	if (!output || desktop >= output->ndesktops) {
		return;
	}
	for (int d = 0; d < output->ndesktops; d++) {
		uint32_t *row = output->desktop_barred[d];
		int slot = -1;
		for (int i = 0; i < QOO_MAX_BARRED; i++) {
			if (row[i] == cursor->id) {
				row[i] = 0;
			}
			if (!row[i] && slot < 0) {
				slot = i;
			}
		}
		if (desktop >= 0 && d != desktop && slot >= 0) {
			row[slot] = cursor->id;
		}
	}
	desktops_save(output);
	refresh(output->server);
}

/* A cursor made to be lent has come or gone: nothing is left over for the
 * next one that is given its number. */
void qoo_desktop_forget_cursor(struct qoo_server *server, uint32_t id) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		bool changed = false;
		for (int d = 0; d < QOO_MAX_DESKTOPS; d++) {
			for (int i = 0; i < QOO_MAX_BARRED; i++) {
				if (output->desktop_barred[d][i] == id) {
					output->desktop_barred[d][i] = 0;
					changed = true;
				}
			}
		}
		if (changed) {
			desktops_save(output);
		}
	}
}

/* The colours a desktop can be given, for telling them apart in the panel. */
static const uint32_t desktop_palette[] = {0xff4c8dff, 0xff34c28a, 0xfff2a83a,
	0xffe8587c, 0xffa57bff, 0xff3fc7d6, 0xfff0d040, 0xffec6a52};

void qoo_desktop_set_color(struct qoo_output *output, int desktop, uint32_t color) {
	if (desktop < 0 || desktop >= output->ndesktops) {
		return;
	}
	output->desktop_color[desktop] = color ? 0xff000000u | color : 0;
	desktops_save(output);
	qoo_panel_update(output->server);
}

/* The next colour along, and after the last, none again. */
void qoo_desktop_next_color(struct qoo_output *output, int desktop) {
	if (desktop < 0 || desktop >= output->ndesktops) {
		return;
	}
	size_t n = sizeof(desktop_palette) / sizeof(desktop_palette[0]), at = n;
	for (size_t i = 0; i < n; i++) {
		if (desktop_palette[i] == output->desktop_color[desktop]) {
			at = i;
		}
	}
	uint32_t next = at == n ? desktop_palette[0] : at + 1 < n ? desktop_palette[at + 1] : 0;
	qoo_desktop_set_color(output, desktop, next);
}

static void clean_name(char *to, size_t size, const char *from) {
	size_t n = 0;
	while (from && *from == ' ') {
		from++;
	}
	for (; from && *from && n + 1 < size; from++) {
		if (*from != '|' && (unsigned char)*from >= 0x20) {
			to[n++] = *from;
		}
	}
	/* (Cut short, it must not end part of the way through a character.) */
	size_t start = n;
	while (start > 0 && ((unsigned char)to[start - 1] & 0xc0) == 0x80) {
		start--;
	}
	if (start > 0 && ((unsigned char)to[start - 1] & 0x80)) {
		unsigned char lead = (unsigned char)to[start - 1];
		size_t want = lead >= 0xf0 ? 4 : lead >= 0xe0 ? 3 : 2;
		if (n - (start - 1) < want) {
			n = start - 1;
		}
	}
	while (n > 0 && to[n - 1] == ' ') {
		n--;
	}
	to[n] = '\0';
}

/* A new screen: as many desktops as last time, with their names. */
void qoo_desktop_output_init(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	char key[96];
	snprintf(key, sizeof(key), "desktops.%s", output->wlr_output->name);
	const char *saved = qoo_setting_get(server, key);
	output->ndesktops = 0;
	if (saved) {
		char copy[QOO_MAX_DESKTOPS * 33 + 1];
		snprintf(copy, sizeof(copy), "%s", saved);
		for (char *name = copy; name && output->ndesktops < QOO_MAX_DESKTOPS;) {
			char *bar = strchr(name, '|');
			if (bar) {
				*bar = '\0';
			}
			clean_name(output->desktop_names[output->ndesktops],
				sizeof(output->desktop_names[0]), name);
			output->ndesktops++;
			name = bar ? bar + 1 : NULL;
		}
	}
	if (output->ndesktops == 0) {
		output->ndesktops = server->desktops;
	}
	memset(output->desktop_color, 0, sizeof(output->desktop_color));
	memset(output->desktop_barred, 0, sizeof(output->desktop_barred));
	snprintf(key, sizeof(key), "desktop_colors.%s", output->wlr_output->name);
	saved = qoo_setting_get(server, key);
	int d = 0;
	for (const char *at = saved; at && d < output->ndesktops; d++) {
		unsigned rgb;
		if (sscanf(at, "#%6x", &rgb) == 1) {
			output->desktop_color[d] = 0xff000000u | rgb;
		}
		at = strchr(at, '|');
		at = at ? at + 1 : NULL;
	}
	snprintf(key, sizeof(key), "desktop_closed.%s", output->wlr_output->name);
	saved = qoo_setting_get(server, key);
	d = 0;
	for (const char *at = saved; at && d < output->ndesktops; d++) {
		const char *end = strchr(at, '|');
		for (int i = 0; i < QOO_MAX_BARRED && *at && *at != '|'; i++) {
			output->desktop_barred[d][i] = (uint32_t)strtoul(at, NULL, 10);
			at += strspn(at, "0123456789");
			at += *at == ',';
		}
		at = end ? end + 1 : NULL;
	}
}

/* What a desktop is called: its name, else its number. */
void qoo_desktop_label(struct qoo_output *output, int desktop, char *label,
		size_t size) {
	struct qoo_toplevel *owner = desktop >= 0 && desktop < output->ndesktops &&
		output->desktop_owner[desktop] ?
		qoo_toplevel_by_id(output->server, output->desktop_owner[desktop]) : NULL;
	if (owner && qoo_toplevel_title(owner)[0]) {
		clean_name(label, size, qoo_toplevel_title(owner)); // (as it is now)
	} else if (desktop >= 0 && desktop < output->ndesktops &&
			output->desktop_names[desktop][0]) {
		snprintf(label, size, "%s", output->desktop_names[desktop]);
	} else {
		snprintf(label, size, "%d", desktop + 1);
	}
}

void qoo_desktop_set_name(struct qoo_output *output, int desktop,
		const char *name) {
	if (desktop < 0 || desktop >= output->ndesktops) {
		return;
	}
	clean_name(output->desktop_names[desktop], sizeof(output->desktop_names[0]),
		name);
	desktops_save(output);
	qoo_panel_update(output->server);
}

/* A new desktop at `index` (the ones from there on move up one). Returns
 * where it is, or -1 if the screen has as many as it can. */
int qoo_desktop_insert(struct qoo_output *output, int index, const char *name,
		uint32_t owner) {
	struct qoo_server *server = output->server;
	if (output->ndesktops >= QOO_MAX_DESKTOPS) {
		return -1;
	}
	index = index < 0 ? 0 : index > output->ndesktops ? output->ndesktops : index;
	for (int d = output->ndesktops; d > index; d--) {
		memcpy(output->desktop_names[d], output->desktop_names[d - 1],
			sizeof(output->desktop_names[0]));
		output->desktop_owner[d] = output->desktop_owner[d - 1];
		output->desktop_color[d] = output->desktop_color[d - 1];
		memcpy(output->desktop_barred[d], output->desktop_barred[d - 1],
			sizeof(output->desktop_barred[0]));
	}
	clean_name(output->desktop_names[index], sizeof(output->desktop_names[0]),
		name);
	output->desktop_owner[index] = owner;
	output->desktop_color[index] = 0;
	/* Who may use it: one made for a full-screen window, whoever could use
	 * the desktop that window came from; a plain new one, everyone who is
	 * not being kept to particular desktops. */
	uint32_t barred[QOO_MAX_BARRED] = {0};
	if (owner && index > 0) {
		memcpy(barred, output->desktop_barred[index - 1], sizeof(barred));
	} else if (!owner) {
		int n = 0;
		for (int d = 0; d <= output->ndesktops; d++) {
			for (int i = 0; d != index && i < QOO_MAX_BARRED; i++) {
				uint32_t id = output->desktop_barred[d][i];
				bool have = !id;
				for (int k = 0; k < n; k++) {
					have = have || barred[k] == id;
				}
				if (!have && n < QOO_MAX_BARRED) {
					barred[n++] = id;
				}
			}
		}
	}
	memcpy(output->desktop_barred[index], barred, sizeof(barred));
	output->ndesktops++;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->away && cursor->away_output == output &&
				cursor->away_desktop >= index) {
			cursor->away_desktop++;
		}
	}
	qoo_views_renumber(output, index, 1);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output && toplevel->desktop >= index) {
			toplevel->desktop++;
		}
	}
	if (output->desktop >= index) {
		output->desktop++;
	}
	if (!owner) {
		desktops_save(output);
	}
	qoo_views_sync(server);
	qoo_panel_update(server);
	return index;
}

/* Take a desktop away. Its windows move to the one before it (the one
 * after, for the first). A screen keeps at least one. */
bool qoo_desktop_remove(struct qoo_output *output, int index) {
	struct qoo_server *server = output->server;
	if (index < 0 || index >= output->ndesktops || output->ndesktops <= 1) {
		return false;
	}
	int target = index > 0 ? index - 1 : 1;
	bool owned = output->desktop_owner[index] != 0;
	if (owned) {
		/* Back to where the full-screen window came from: the nearest
		 * ordinary desktop before it. */
		for (int d = index - 1; d >= 0; d--) {
			if (!output->desktop_owner[d]) {
				target = d;
				break;
			}
		}
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output && toplevel->desktop == index) {
			toplevel->desktop = target;
			toplevel->nparked = 0;
		}
	}
	if (output->desktop == index) {
		desktop_switch(output, target, NULL);
	}
	/* Whoever was on it is on the one its windows went to. */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->away && cursor->away_output == output) {
			if (cursor->away_desktop == index) {
				cursor->away_desktop = target;
			}
			if (cursor->away_desktop > index) {
				cursor->away_desktop--;
			}
		}
	}
	qoo_views_renumber(output, index, -1);
	for (int d = index; d + 1 < output->ndesktops; d++) {
		memcpy(output->desktop_names[d], output->desktop_names[d + 1],
			sizeof(output->desktop_names[0]));
		output->desktop_owner[d] = output->desktop_owner[d + 1];
		output->desktop_color[d] = output->desktop_color[d + 1];
		memcpy(output->desktop_barred[d], output->desktop_barred[d + 1],
			sizeof(output->desktop_barred[0]));
	}
	output->ndesktops--;
	output->desktop_names[output->ndesktops][0] = '\0';
	output->desktop_owner[output->ndesktops] = 0;
	output->desktop_color[output->ndesktops] = 0;
	memset(output->desktop_barred[output->ndesktops], 0,
		sizeof(output->desktop_barred[0]));
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output && toplevel->desktop > index) {
			toplevel->desktop--;
		}
	}
	if (output->desktop > index) {
		output->desktop--;
	}
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output) {
			qoo_toplevel_update_visibility(toplevel);
		}
	}
	if (!owned) {
		desktops_save(output);
	}
	settle(server);
	qoo_views_sync(server);
	update_pointers(server);
	qoo_panel_update(server);
	return true;
}

/* A desktop made for a full-screen window goes once that window is no
 * longer full screen on it: closed, restored, or taken somewhere else. */
void qoo_desktop_sweep(struct qoo_server *server) {
	static bool busy;
	if (busy) {
		return;
	}
	busy = true;
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			uint32_t owner = output->desktop_owner[d];
			if (!owner) {
				continue;
			}
			struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, owner);
			if (toplevel && toplevel->mapped && toplevel->fullscreen &&
					toplevel->output == output && toplevel->desktop == d) {
				continue;
			}
			if (!qoo_desktop_remove(output, d)) {
				output->desktop_owner[d] = 0; // (the only one left: it stays)
			}
			d = -1; // the row has changed: look again from the start
		}
	}
	busy = false;
}

void qoo_desktop_init(struct qoo_server *server) {
	const char *setting = getenv("QOO_DESKTOPS");
	int count = setting && setting[0] ? atoi(setting) : 4;
	server->desktops = count < 1 ? 1 : count > QOO_MAX_DESKTOPS ?
		QOO_MAX_DESKTOPS : count;
}
