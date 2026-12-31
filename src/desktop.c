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

#include "shell.h"

struct qoo_output *qoo_cursor_output(struct qoo_cursor *cursor) {
	if (cursor->fence && cursor->fence->home) return cursor->fence;
	return qoo_output_at(cursor->server, cursor->wlr_cursor->x,
		cursor->wlr_cursor->y);
}

bool qoo_toplevel_on_current(struct qoo_toplevel *toplevel) {
	return !toplevel->output || (!toplevel->output->home &&
		(toplevel->sticky || toplevel->desktop == toplevel->output->desktop));
}

/* A window came to be drawn there, or was: on a desktop out of sight, or else on
 * one of the screens. */
static void changed_at(struct qoo_toplevel *toplevel, struct wlr_scene_tree *there) {
	struct qoo_server *server = toplevel->server;
	struct qoo_shadow *view;
	wl_list_for_each(view, &server->shadows, link) {
		if (view->windows == there) {
			qoo_view_changed(view);
			return;
		}
	}
	if (there == server->layer_windows) {
		qoo_arrange_changed_by_window(toplevel);
		return;
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->plane && qoo_plane_tree(output) == there) {
			qoo_arrange_changed(server, output);
		}
	} // (else it was one that nobody is on any more)
}

/* Draw a window where its desktop is. If it came or went by that, the pictures of
 * where it was seen are out of date, and of where it is seen now, and no others. */
bool qoo_toplevel_place(struct qoo_toplevel *toplevel, bool *moved) {
	struct wlr_scene_node *node = &toplevel->tree->node;
	struct wlr_scene_tree *from = node->parent;
	bool was = node->enabled;
	*moved = qoo_toplevel_apply_view(toplevel);
	if (!*moved && was == node->enabled) {
		return false;
	}
	if (was) {
		changed_at(toplevel, from);
	}
	if (node->enabled) {
		changed_at(toplevel, node->parent);
	}
	qoo_audience_touch(toplevel->server);
	return true;
}

void qoo_toplevel_update_visibility(struct qoo_toplevel *toplevel) {
	bool moved;
	if (!qoo_toplevel_place(toplevel, &moved)) {
		qoo_arrange_changed_of(toplevel);
	} else if (moved) {
		qoo_toplevel_restack(toplevel->server);
	}
	qoo_covered_update(toplevel->server);
	qoo_grant_fence_sweep(toplevel->server);
}

/* While desktops are being switched or taken away, the ones that belong to
 * full-screen windows are left alone: the others would change numbers under
 * whoever is counting by them. They are looked at when that is done. */
static int sweep_held;

static void sweep_release(struct qoo_server *server) {
	if (--sweep_held == 0) {
		qoo_desktop_sweep(server);
	}
}

/* The ordinary desktops have numbers of their own, from 0, that do not
 * change when a full-screen window gets one or gives it up. One of those
 * counts as the ordinary one before it. */
int qoo_ordinary_number(struct qoo_output *output, int desktop) {
	int n = -1;
	for (int d = 0; d <= desktop && d < output->ndesktops; d++) {
		n += output->desktop_owner[d] == 0;
	}
	return n < 0 ? 0 : n;
}

/* And back: the last one, if there are not so many. */
int qoo_ordinary_desktop(struct qoo_output *output, int number) {
	int last = 0;
	for (int d = 0; d < output->ndesktops; d++) {
		if (!output->desktop_owner[d]) {
			last = d;
			if (number-- == 0) {
				break;
			}
		}
	}
	return last;
}

static void update_pointers(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* The topmost window on a desktop of a screen that no cursor is typing in, of
 * those that this one may be in. */
static struct qoo_toplevel *free_window_for(struct qoo_cursor *cursor) {
	if (qoo_visit_covers(cursor)) return NULL; // (those that are pinned are behind it)
	struct qoo_toplevel *order[wl_list_length(&cursor->server->toplevels) + 1];
	int n = qoo_toplevels_in_order(cursor->server, order);
	for (int i = 0; i < n; i++) {
		struct qoo_toplevel *toplevel = order[i];
		if (qoo_toplevel_with(toplevel, cursor) && qoo_toplevel_visible(toplevel) &&
				!toplevel->widget &&
				qoo_toplevel_focus_count(toplevel) == 0 &&
				!qoo_cursor_kept_from(cursor, toplevel)) {
			return toplevel;
		}
	}
	return NULL;
}

/* ---- who is on which desktop -------------------------------------------- */

bool qoo_desktop_open_to(struct qoo_output *output, int desktop,
		struct qoo_cursor *cursor) {
	if (cursor && cursor->fence && cursor->fence->home && cursor->fence != output) return false;
	/* (Those at a monitor see a home there as an admin does, or not at all: visit.c.) */
	if (output && output->home && cursor && !qoo_cursor_roams(cursor) && !qoo_visit_may(cursor)) return false;
	if (output && desktop >= 0 && desktop < output->ndesktops &&
			output->desktop_owner[desktop] == QOO_VISIT) return !cursor || qoo_visit_may(cursor);
	return !cursor || qoo_desktop_open_to_person(output, desktop, cursor->who);
}

bool qoo_desktop_open_to_person(struct qoo_output *output, int desktop,
		struct qoo_person *who) {
	if (output && output->home && (who->outside || desktop < 0 ||
			desktop >= output->ndesktops)) return false;
	if (!output || desktop < 0 || desktop >= output->ndesktops ||
			who->outside) { // (who is where their picture is taken)
		return true;
	} else if (output->desktop_owner[desktop] == QOO_VISIT) {
		return false; // (that is for some at the monitor, and not for a person as such)
	}
	/* (One that was made for a window that is not there for them is not, either.) */
	struct qoo_toplevel *owner = output->desktop_owner[desktop] ?
		qoo_toplevel_by_id(output->server, output->desktop_owner[desktop]) : NULL;
	return qoo_level_on(who, output, desktop, NULL) > QOO_NOTHING &&
		(!owner || qoo_level_of(who, owner, NULL) > QOO_NOTHING);
}

/* May it know what that desktop is called? (One that a window has to itself is called
 * after that.) */
bool qoo_desktop_named_to(struct qoo_output *output, int desktop, struct qoo_cursor *cursor) {
	if (!output || desktop < 0 || desktop >= output->ndesktops ||
			(cursor && cursor->fence && output != cursor->fence)) {
		return false;
	}
	struct qoo_toplevel *owner = output->desktop_owner[desktop] ?
		qoo_toplevel_by_id(output->server, output->desktop_owner[desktop]) : NULL;
	return qoo_desktop_open_to(output, desktop, cursor) &&
		(!output->desktop_owner[desktop] || (owner && qoo_sees(cursor, owner)));
}

/* A list or a tip includes the opener's count. Only the windows of that
 * desktop in that count matter, and a box counts as one. */
bool qoo_desktop_count_for(struct qoo_output *output, int desktop,
		struct qoo_cursor *by, struct qoo_cursor *reader) {
	if (!qoo_desktop_named_to(output, desktop, reader)) {
		return false;
	}
	struct qoo_toplevel *w;
	wl_list_for_each(w, &output->server->toplevels, link) {
		if (w->mapped && w->output == output && w->desktop == desktop &&
				qoo_may(by, w, QOO_BOX) && !qoo_may(reader, w, QOO_BOX)) {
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
	cursor->away = output->home || desktop != output->desktop;
	cursor->away_output = cursor->away ? output : NULL;
	cursor->away_desktop = desktop;
	if (!output->home) cursor->desks = output->serial;
	else if (cursor->own) qoo_own_match_home(cursor, output);
}

/* It is on a desktop of this screen from now on: so its pointer is there. */
static void carry(struct qoo_cursor *cursor, struct qoo_output *output, int desktop) {
	if (qoo_cursor_output(cursor) != output) {
		qoo_cursor_keep_on(cursor, NULL);
		cursor->by_hand = 0;
		wlr_cursor_warp_closest(cursor->wlr_cursor, NULL,
			output->box.x + output->box.width / 2.0,
			output->box.y + output->box.height / 2.0);
	}
	qoo_cursor_put(cursor, output, desktop);
}

/* A cursor that stayed behind is back once its desktop is showing again
 * (or its screen has gone, and it is wherever it is). */
static void settle(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		/* A program's cursor that has been kept off the desktop it is on
		 * moves to one it may use: the one showing, for preference. (Somebody
		 * with a desktop of their own has that, when there is no other.) */
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(cursor, &at);
		if (qoo_cursor_roams(cursor) && at && !wlr_box_empty(&at->box) &&
				!qoo_desktop_open_to(at, on, cursor)) {
			struct qoo_output *other;
			int to = qoo_desktop_open_to(at, at->desktop, cursor) ? at->desktop : -1;
			for (int d = 0; d < at->ndesktops && to < 0; d++) {
				to = qoo_desktop_open_to(at, d, cursor) ? d : -1;
			}
			wl_list_for_each_reverse(other, &server->outputs, link) {
				for (int d = 0; to < 0 && !cursor->fence && !wlr_box_empty(&other->box) &&
						d < other->ndesktops; d++) {
					to = qoo_desktop_open_to(other, d, cursor) ? d : -1;
					at = to >= 0 ? other : at;
				}
			}
			if (to < 0 && cursor->own && !cursor->fence && (other = qoo_home_of(cursor->who)) &&
					other != at && qoo_desktop_open_to(other, 0, cursor)) {
				at = other;
				to = 0;
			}
			if (to >= 0) {
				qoo_launcher_close(cursor);
				qoo_cursor_end_interactive(cursor);
				qoo_cursor_release_buttons(cursor);
				qoo_cursor_park(cursor);
				carry(cursor, at, to);
			} else if (cursor->focus) {
				/* None is left to it: it waits, with nothing in its hands. */
				qoo_launcher_close(cursor);
				qoo_cursor_end_interactive(cursor);
				qoo_cursor_release_buttons(cursor);
				qoo_cursor_park(cursor);
			}
		}
		if (!cursor->away || (cursor->away_output && cursor->away_output->home)) {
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
		struct qoo_toplevel *toplevel = free_window_for(cursor);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	qoo_panel_update(server);
}

/* A program's cursor types only where it is. A window can go from under it:
 * one pinned to every desktop goes with the screen when that is turned, and
 * any can be sent away. */
void qoo_desktop_drop_strays(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *focus = cursor->focus;
		if (!focus || !focus->output || !qoo_cursor_roams(cursor) ||
				qoo_toplevel_with(focus, cursor)) {
			continue;
		}
		/* (It may type on another screen, in what that one is showing.) */
		if (cursor->away || focus->output == qoo_cursor_output(cursor) ||
				!qoo_toplevel_on_current(focus) ||
				!qoo_desktop_open_to(focus->output, focus->output->desktop, cursor)) {
			qoo_cursor_forget_toplevel(cursor, focus);
			qoo_toplevel_refresh_focus(focus);
		}
	}
}

static void desktop_switch(struct qoo_output *output, int desktop,
		struct qoo_cursor *by) {
	struct qoo_server *server = output->server;
	int old = output->desktop;
	bool visit = output->desktop_owner[old] == QOO_VISIT || output->desktop_owner[desktop] == QOO_VISIT;
	sweep_held++;
	if (output->desktop_owner[desktop] != QOO_VISIT) {
		qoo_visit_over(output);
	}
	qoo_plane_settle(output);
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
		/* Another person turned this screen. End a local app drag before
		 * anything new can be under it, even if the pointer stays visible
		 * to use the bar. Independent views keep their own desktop. */
		bool roams = qoo_cursor_roams(cursor);
		struct qoo_cseat *cs = cursor->pointer_cseat;
		if (!roams && cs && cs->pointer_owner == cursor && cs->seat->drag) {
			qoo_cursor_leave_cseat(cursor);
		}
		struct qoo_toplevel *with = cursor->grabbed ? cursor->grabbed : cursor->focus;
		/* (A program's cursor is never taken along: it goes on where it is,
		 * out of sight, and changes desktop when it says so.) */
		bool along = !roams &&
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
	/* (On the others, which go on out of sight, everything is where it was.) */
	bool moved, any = false;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output == output) {
			qoo_toplevel_place(toplevel, &moved);
			any = any || moved;
		}
	}
	if (any) {
		qoo_toplevel_restack(server);
	}
	qoo_arrange_changed(server, output);
	qoo_covered_update(server);
	qoo_grant_fence_sweep(server);
	qoo_plane_sync(output); // (one of the two may be an infinite one)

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
		toplevel = free_window_for(cursor);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	update_pointers(server);
	qoo_panel_update(server);
	wlr_log(WLR_INFO, "%s shows desktop %d", output->wlr_output->name,
		desktop + 1);
	if (!qoo_overview_follow(output) && !visit) { // (what that one is of was never on it)
		qoo_slide(output, old, desktop);
	}
	sweep_release(server);
}

/* A program's cursor goes to another desktop of its screen, or somebody's with a
 * screen of their own to one of any. The screen is not turned: if nobody is
 * looking at that desktop it is kept going out of sight, and the cursor works
 * there. */
static void cursor_go(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop, bool take, bool visit) {
	struct qoo_server *server = output->server;
	struct qoo_output *at = NULL;
	int on = qoo_cursor_desktop(cursor, &at);
	if (desktop < 0 || desktop >= output->ndesktops ||
			(at != output && ((!cursor->own && !visit) || wlr_box_empty(&output->box))) ||
			(visit && cursor->fence && cursor->fence != output) ||
			(at == output && on == desktop) ||
			!qoo_desktop_open_to(output, desktop, cursor)) {
		return;
	}
	struct qoo_toplevel *with = take && at == output && cursor->focus && !cursor->focus->sticky &&
		!cursor->focus->fullscreen && qoo_toplevel_with(cursor->focus, cursor) &&
		qoo_may(cursor, cursor->focus, QOO_MOVE) ? cursor->focus : NULL;
	qoo_launcher_close(cursor);
	qoo_cursor_end_interactive(cursor);
	if (take || visit || !qoo_drag_turn(cursor)) {
		qoo_cursor_release_buttons(cursor);
	}
	if (with) {
		/* Its window comes along; anyone else typing in it is left without. */
		with->desktop = desktop;
		with->home.screen[0] = '\0';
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
	carry(cursor, output, desktop);
	/* (A picture says which desktop it is of. What is on them is as it was, but for
	 * the window that comes along.) */
	qoo_plane_touch(output);
	qoo_audience_touch(server);
	qoo_views_sync(server);
	if (with) {
		qoo_toplevel_update_visibility(with);
		qoo_toplevel_refresh_focus(with);
	}
	if (!cursor->focus) {
		qoo_cursor_unpark(cursor);
	}
	if (!cursor->focus) {
		struct qoo_toplevel *toplevel = free_window_for(cursor);
		if (toplevel) {
			qoo_cursor_set_focus_quiet(cursor, toplevel);
		}
	}
	update_pointers(server);
	qoo_panel_update(server);
	wlr_log(WLR_INFO, "cursor %u is on desktop %d of %s", cursor->id, desktop + 1,
		output->wlr_output->name);
}

/* The monitor shows somebody's own desktop from now on, over one that is there for that
 * alone. (`by` is the one who wants to see it.) */
bool qoo_desktop_cover(struct qoo_output *output, struct qoo_cursor *by) {
	/* What others here are dragging stays where it is: it has no place on that one. */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (cursor->grabbed && cursor->grabbed->output == output) {
			qoo_cursor_end_interactive(cursor);
		}
	}
	sweep_held++;
	int made = qoo_desktop_insert(output, output->ndesktops, "", QOO_VISIT);
	if (made >= 0) {
		desktop_switch(output, made, by);
	}
	sweep_release(output->server);
	return made >= 0;
}

/* And now one of its own again. */
void qoo_desktop_uncover(struct qoo_output *output, int desktop, struct qoo_cursor *by) {
	bool there = desktop >= 0 && desktop < output->ndesktops &&
		output->desktop_owner[desktop] != QOO_VISIT;
	desktop_switch(output, there ? desktop : qoo_ordinary_desktop(output, 0), by);
	qoo_desktop_drop_strays(output->server);
}

void qoo_desktop_go(struct qoo_output *output, int desktop,
		struct qoo_cursor *by, bool take) {
	if (by && qoo_visit_go(by, output, desktop)) return;
	if (output->home && (!by || !qoo_cursor_roams(by))) return;
	if (by && qoo_cursor_roams(by)) {
		cursor_go(by, output, desktop, take, false);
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
			qoo_toplevel_showing(by->focus) && qoo_may(by, by->focus, QOO_MOVE)) {
		by->focus->desktop = desktop; // (it is shown again in a moment)
		by->focus->home.screen[0] = '\0';
	}
	if (!take) qoo_drag_turn(by);
	desktop_switch(output, desktop, by);
	qoo_desktop_drop_strays(output->server);
}

/* (`along`: they have just taken it there themselves. What is a search result on a monitor
 * must be for everybody who looks at that; this need only be for them.) */
static bool may_visit(struct qoo_cursor *cursor, struct qoo_toplevel *window, bool along) {
	return along ? qoo_sees(cursor, window) : qoo_may_find(cursor, window);
}

/* A permitted search result gives a roaming cursor a specific destination
 * on another screen. Go straight there without visiting its front desktop. */
static void visit(struct qoo_cursor *cursor, struct qoo_toplevel *window, bool along) {
	if (!may_visit(cursor, window, along)) {
		return;
	}
	struct qoo_output *out = window->output;
	if (cursor->visits && !out->home) { // (it is they who go, and not the one inside)
		cursor = qoo_visit_driver(cursor);
		if (cursor) visit(cursor, window, along);
		return;
	} else if (out->home && qoo_visit_may(cursor)) {
		cursor = qoo_visit_begin(cursor, out, window->desktop);
		if (cursor) visit(cursor, window, along);
		return;
	}
	if (qoo_cursor_roams(cursor)) {
		if (!qoo_toplevel_with(window, cursor)) {
			cursor_go(cursor, out, window->desktop, false, true);
			if (!qoo_toplevel_with(window, cursor)) {
				return;
			}
		}
	} else {
		qoo_desktop_go(out, window->desktop, cursor, false);
		if (qoo_cursor_output(cursor) != out && qoo_toplevel_on_current(window)) {
			qoo_cursor_warp(cursor, out->box.x + out->box.width / 2.0,
				out->box.y + out->box.height / 2.0, qoo_now_msec());
		}
	}
	if (!may_visit(cursor, window, along)) {
		return;
	}
	if (qoo_may_use(cursor, window)) {
		qoo_cursor_set_focus(cursor, window);
	} else {
		/* Looking gives no keys to the window and does not restack it. (Whoever may
		 * move it has it in front.) */
		qoo_cursor_set_focus(cursor, window);
		qoo_plane_reveal(cursor, window);
	}
	qoo_widget_visited(window, cursor);
}

void qoo_desktop_visit(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	visit(cursor, window, false);
}

void qoo_desktop_along(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	visit(cursor, window, true);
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
	toplevel->home.screen[0] = '\0';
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
	if (output) qoo_toplevel_send_to(toplevel, output, qoo_output_front(output));
}

/* Or onto that one of its desktops, whichever it is showing. */
void qoo_toplevel_send_to(struct qoo_toplevel *toplevel, struct qoo_output *output, int desktop) {
	qoo_toplevel_send_out(toplevel, output, desktop, qoo_window_box_first(toplevel));
}

/* `box`: out of its owner's Home, to be a grey box to others at first. */
void qoo_toplevel_send_out(struct qoo_toplevel *toplevel, struct qoo_output *output, int desktop,
		bool box) {
	if (toplevel->output == output) {
		qoo_toplevel_send_to_desktop(toplevel, desktop);
		return;
	}
	struct qoo_server *server = toplevel->server;
	struct qoo_output *old = toplevel->output;
	if (desktop < 0 || desktop >= output->ndesktops || wlr_box_empty(&output->box)) {
		return;
	}
	if (!output->home) {
		qoo_window_left_home(toplevel, box); // (before there is anybody to see it)
	}
	struct wlr_box frame;
	qoo_toplevel_frame_box(toplevel, &frame);
	int dx = output->usable.x - (old ? old->usable.x : frame.x);
	int dy = output->usable.y - (old ? old->usable.y : frame.y);
	bool was_visible = qoo_toplevel_visible(toplevel);
	toplevel->home.screen[0] = '\0';
	toplevel->fitted.home = 0;
	toplevel->output = output;
	toplevel->desktop = desktop;
	if (toplevel->mapped) qoo_home_used(output);
	toplevel->nparked = 0;
	toplevel->saved.x += dx;
	toplevel->saved.y += dy;
	toplevel->tile_x += dx;
	toplevel->tile_y += dy;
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
	if ((old && old->home) || output->home) qoo_reopen_access_changed(toplevel);
	if (output->home) qoo_window_back_home(toplevel);
	qoo_desktop_drop_strays(server);
	update_pointers(server);
	qoo_panel_update(server);
}

void qoo_toplevel_send_direction(struct qoo_toplevel *toplevel,
		enum wlr_direction direction) {
	struct qoo_server *server = toplevel->server;
	struct qoo_output *from = toplevel->output;
	if (!from || from->home) {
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
	if (toplevel->output && toplevel->output->home) return;
	struct qoo_output *output = qoo_output_at(toplevel->server, lx, ly);
	if (!output || output == toplevel->output) {
		return;
	}
	toplevel->home.screen[0] = '\0';
	toplevel->output = output;
	toplevel->desktop = qoo_output_front(output);
	toplevel->nparked = 0;
	qoo_toplevel_update_visibility(toplevel);
	qoo_panel_update(toplevel->server);
}

static struct qoo_output *any_other_output(struct qoo_output *output) {
	struct qoo_output *other;
	wl_list_for_each_reverse(other, &output->server->outputs, link) {
		if (other != output && qoo_output_enabled(other) &&
				!wlr_box_empty(&other->box)) {
			return other;
		}
	}
	return NULL;
}

static struct wlr_box moved_box(struct wlr_box box, int dx, int dy) {
	box.x += dx;
	box.y += dy;
	return box;
}

/* Note where a window is, for when its screen is back. (If it is only here
 * because another screen went before this one, that one is its home.) */
static void remember_home(struct qoo_toplevel *toplevel) {
	struct qoo_output *output = toplevel->output;
	if (toplevel->home.screen[0] || wlr_box_empty(&output->box)) {
		return;
	}
	int x = output->box.x, y = output->box.y;
	snprintf(toplevel->home.screen, sizeof(toplevel->home.screen), "%s",
		output->wlr_output->name);
	toplevel->home.desktop = qoo_ordinary_number(output, toplevel->desktop);
	int desk = qoo_ordinary_desktop(output, toplevel->home.desktop);
	toplevel->home.plane = !toplevel->sticky && qoo_plane_on(output, desk);
	if (toplevel->home.plane) {
		/* Only whole points of a pan move the windows and their tile anchors. */
		x -= (int)output->planes[desk].x;
		y -= (int)output->planes[desk].y;
	}
	struct wlr_box box;
	qoo_toplevel_floating_box(toplevel, &box);
	toplevel->home.x = box.x - x;
	toplevel->home.y = box.y - y;
	toplevel->home.saved = moved_box(toplevel->saved, -x, -y);
	/* If first tiled while away, use the room its own desktop had for a tile. */
	bool tiled = toplevel->tile != QOO_TILE_NONE;
	toplevel->home.tile_x = (tiled ? toplevel->tile_x : output->usable.x) - x;
	toplevel->home.tile_y = (tiled ? toplevel->tile_y : output->usable.y) - y;
	toplevel->home.unfull = moved_box(toplevel->unfull, -x, -y);
	toplevel->home.tile = toplevel->tile;
	toplevel->home.fullscreen = toplevel->fullscreen;
}

/* Its screen is back: so is the window, where it was. */
static void go_home(struct qoo_toplevel *toplevel, struct qoo_output *output) {
	struct qoo_server *server = toplevel->server;
	int x = output->box.x, y = output->box.y;
	int desk = toplevel->sticky ? output->desktop :
		qoo_ordinary_desktop(output, toplevel->home.desktop);
	if (toplevel->home.plane && !toplevel->sticky && qoo_plane_on(output, desk)) {
		x -= (int)output->planes[desk].x;
		y -= (int)output->planes[desk].y;
	}
	struct wlr_box from = toplevel->output ? toplevel->output->box : output->box;
	qoo_arrange_changed(server, NULL);
	wlr_scene_node_set_position(&toplevel->tree->node, x + toplevel->home.x,
		y + toplevel->home.y);
	bool same = toplevel->tile == toplevel->home.tile &&
		toplevel->fullscreen == toplevel->home.fullscreen;
	toplevel->saved = same ? moved_box(toplevel->home.saved, x, y) :
		moved_box(toplevel->saved, x - from.x, y - from.y);
	if (!same && toplevel->tile != QOO_TILE_NONE) {
		toplevel->saved.x = x + toplevel->home.x;
		toplevel->saved.y = y + toplevel->home.y;
	}
	toplevel->unfull = same ? moved_box(toplevel->home.unfull, x, y) :
		moved_box(toplevel->unfull, x - from.x, y - from.y);
	toplevel->tile_x = x + toplevel->home.tile_x;
	toplevel->tile_y = y + toplevel->home.tile_y;
	toplevel->output = output;
	toplevel->desktop = desk;
	toplevel->home.screen[0] = '\0';
	toplevel->nparked = 0;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->focus == toplevel && !qoo_toplevel_in_reach(toplevel, cursor)) {
			qoo_cursor_forget_toplevel(cursor, toplevel);
		}
	}
	qoo_toplevel_refresh_focus(toplevel);
	qoo_toplevel_update_visibility(toplevel);
}

/* A screen was unplugged or switched off: its windows move to one that is
 * left. What was showing stays showing; the rest keep their desktop number.
 * They go back if it returns, unless somebody has moved them since. */
void qoo_desktop_output_gone(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	if (output->visit) {
		qoo_visit_back(output->visit);
	}
	if (!wlr_box_empty(&output->box)) {
		/* What it was showing, for a screen of this name that turns up. */
		int slot = server->gone_next;
		for (int i = 0; i < QOO_GONE_SCREENS; i++) {
			if (!strcmp(server->gone[i].screen, output->wlr_output->name)) {
				slot = i;
			}
		}
		if (slot == server->gone_next) {
			server->gone_next = (slot + 1) % QOO_GONE_SCREENS;
		}
		snprintf(server->gone[slot].screen, sizeof(server->gone[slot].screen), "%s",
			output->wlr_output->name);
		server->gone[slot].desktop = qoo_ordinary_number(output, output->desktop);
	}
	struct qoo_output *target = any_other_output(output);
	qoo_access_away(output);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->output != output) {
			continue;
		}
		bool showing = toplevel->desktop == output->desktop;
		int number = qoo_ordinary_number(output, toplevel->desktop);
		remember_home(toplevel);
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
		toplevel->tile_x += dx;
		toplevel->tile_y += dy;
		toplevel->unfull.x += dx;
		toplevel->unfull.y += dy;
		if (showing) {
			toplevel->desktop = qoo_output_front(target);
		} else {
			toplevel->desktop = qoo_ordinary_desktop(target, number);
			struct qoo_cursor *cursor;
			wl_list_for_each(cursor, &server->cursors, link) {
				qoo_cursor_forget_toplevel(cursor, toplevel);
			}
		}
		qoo_toplevel_update_visibility(toplevel);
	}
	output->box = (struct wlr_box){0};
	qoo_plane_output_gone(output);
	settle(server);
	qoo_views_renumber(output, -1, 0); // (nothing of it is kept going)
	qoo_views_sync(server);
	qoo_audiences_lost(server);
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
				toplevel->tile_x += dx;
				toplevel->tile_y += dy;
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
	/* A screen that went is back: so are the windows that were on it. */
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (!toplevel->home.screen[0]) {
			continue;
		}
		output = qoo_output_by_name(server, toplevel->home.screen);
		if (output && output == toplevel->output) {
			toplevel->home.screen[0] = '\0';
		} else if (output && !wlr_box_empty(&output->box)) {
			go_home(toplevel, output);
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
			/* (Still on desktops of their own, if they were.) */
			toplevel->desktop = toplevel->home.screen[0] && !toplevel->sticky ?
				qoo_ordinary_desktop(output, toplevel->home.desktop) : qoo_output_front(output);
			qoo_toplevel_update_visibility(toplevel);
		}
	}
}

/* How many of a screen's desktops somebody may be on. */
static int open_count(struct qoo_output *output, struct qoo_person *who) {
	int n = 0;
	for (int d = 0; d < output->ndesktops; d++) {
		n += qoo_level_on(who, output, d, NULL) > QOO_NOTHING;
	}
	return n;
}

/* How many are left to them, if this screen's change: one who is at the main
 * screen has nothing from what another one shows. Anybody else goes to any that
 * is on, unless they are fenced in; and to their own. */
static int left_to(struct qoo_person *who, struct qoo_output *output) {
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	if (who->seat) {
		return open_count(output, who);
	}
	int n = (!cursor || !cursor->fence) && qoo_home_of(who);
	struct qoo_output *other;
	wl_list_for_each(other, &who->server->outputs, link) {
		n += !wlr_box_empty(&other->box) && (!cursor || !cursor->fence ||
			cursor->fence == other) ? open_count(other, who) : 0;
	}
	return n;
}

/* Are they being kept to a desktop of each of the other screens? */
static bool kept_on_each(struct qoo_person *who, struct qoo_output *but) {
	bool each = who->nkeeps > 0;
	struct qoo_output *output;
	wl_list_for_each(output, &who->server->outputs, link) {
		bool on = output == but;
		for (int d = 0; !on && d < output->ndesktops; d++) {
			on = !qoo_kept_off(who, output, d);
		}
		each = each && on;
	}
	return each;
}

/* A screen has been plugged in. A lent cursor that is kept to one desktop of each
 * is so on this one as well; and one that is off some of them has not got the run
 * of this one. (Whoever is being kept to a desktop is not let onto it.) */
void qoo_desktop_output_added(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_output *at = NULL;
		qoo_cursor_desktop(cursor, &at);
		if (!qoo_cursor_roams(cursor) || cursor->own || cursor->fence || !at ||
				at == output || !qoo_cursor_kept(cursor, at)) {
			continue;
		}
		qoo_access_before(server);
		if (kept_on_each(cursor->who, output)) {
			qoo_kept_to(cursor->who, output, qoo_output_front(output));
		}
		for (int d = 0; !cursor->who->nkeeps && d < output->ndesktops; d++) {
			if (d != qoo_output_front(output) && !output->desktop_owner[d]) {
				qoo_access_say(&output->desktop_access[d], cursor->who->id, QOO_NOTHING);
			}
		}
		qoo_access_after(server);
	}
}

/* Who is off a desktop, by their cursors: by name, or for now. */
static void write_closed(struct qoo_output *output, int desktop, FILE *out) {
	struct qoo_person *who;
	bool first = true;
	fputc('[', out);
	wl_list_for_each(who, &output->server->people, link) {
		struct qoo_cursor *cursor = qoo_person_cursor(who);
		uint32_t id = cursor ? cursor->id : who->seat;
		if (id && !who->admin && !output->desktop_owner[desktop] && (qoo_kept_off(who, output, desktop) ||
				qoo_access_said(&output->desktop_access[desktop], who->id) == QOO_NOTHING)) {
			fprintf(out, "%s%u", first ? "" : ",", id);
			first = false;
		}
	}
	fputc(']', out);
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
			fputs(d ? "," : "", out);
			/* (One made for a full-screen window is called after its app:
			 * no business of a share that is kept off it.) */
			char label[160] = "";
			if (output->desktop_owner[d]) {
				qoo_desktop_words(output, d, server->ipc_cursor, label, sizeof(label), true);
				if (!output->desktop_names[d][0] && !output->desktop_owner[d]) {
					snprintf(label, sizeof(label), "%d", d + 1);
				}
			}
			qoo_json_string(out, !qoo_desktop_open_to(output, d, server->ipc_cursor) ?
				"" : label[0] ? label : output->desktop_names[d]);
		}
		fputs("],\"made_for\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			struct qoo_toplevel *owner =
				qoo_toplevel_by_id(server, output->desktop_owner[d]);
			fprintf(out, "%s%u", d ? "," : "", output->desktop_owner[d] != QOO_VISIT && (!owner ||
				qoo_may(server->ipc_cursor, owner, QOO_BOX)) ? output->desktop_owner[d] : 0);
		}
		fputs("],\"colors\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			if (output->desktop_color[d] &&
					qoo_desktop_open_to(output, d, server->ipc_cursor)) {
				fprintf(out, "%s\"#%06x\"", d ? "," : "",
					output->desktop_color[d] & 0xffffff);
			} else {
				fprintf(out, "%snull", d ? "," : "");
			}
		}
		/* The infinite ones, and what is in view of each. */
		fputs("],\"infinite\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			fputs(d ? "," : "", out);
			if (qoo_desktop_open_to(output, d, server->ipc_cursor)) {
				qoo_plane_write(output, d, out);
			} else {
				fputs("null", out);
			}
		}
		/* What was said of each. (By cursor, in the words there were before
		 * there was more to say; then all of it, which is none of a share's
		 * business.) */
		struct qoo_access nothing = {0};
		fputs("],\"closed\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			fputs(d ? "," : "", out);
			if (!server->ipc_cursor) {
				write_closed(output, d, out);
			} else if (qoo_desktop_open_to(output, d, server->ipc_cursor)) {
				fputs("[]", out);
			} else { // (who else is kept off it is none of a share's business)
				fprintf(out, "[%u]", server->ipc_cursor->id);
			}
		}
		if (!server->ipc_cursor) {
			fputs("],\"open_to\":[", out);
			for (int d = 0; d < output->ndesktops; d++) {
				struct qoo_access *access = qoo_desktop_access(output, d);
				fputs(d ? "," : "", out);
				qoo_access_cursors(server, out, access ? access : &nothing);
			}
			fputs("],\"access\":[", out);
			for (int d = 0; d < output->ndesktops; d++) {
				struct qoo_access *access = qoo_desktop_access(output, d);
				fputs(d ? "," : "", out);
				qoo_access_write(out, access ? access : &nothing);
			}
		}
		fputs("],\"qooers\":[", out);
		for (int d = 0; d < output->ndesktops; d++) {
			fprintf(out, "%s[", d ? "," : "");
			bool first_id = true;
			struct qoo_cursor *cursor;
			wl_list_for_each(cursor, &server->cursors, link) {
				struct qoo_output *at;
				if (qoo_cursor_desktop(cursor, &at) == d && at == output &&
						(cursor == server->ipc_cursor ||
						qoo_desktop_open_to(output, d, server->ipc_cursor))) {
					fprintf(out, "%s%u", first_id ? "" : ",", cursor->id);
					first_id = false;
				}
			}
			fputc(']', out);
		}
		/* Somebody's own desktop is on it: on the last of these, which is there for that. */
		struct qoo_output *home = !server->ipc_cursor || qoo_cursor_admin(server->ipc_cursor) ?
			qoo_visit_home(output) : NULL;
		struct qoo_person *whose = home ? qoo_home_owner(home) : NULL;
		if (home) {
			fprintf(out, "],\"visit\":[%d,%u", output->ndesktops, whose ? whose->id : 0);
		}
		/* The ones that are not showing but are kept going, out of sight,
		 * for a program's cursor that is working there. */
		fputs("],\"background\":[", out);
		bool first_bg = true;
		for (int d = 0; d < output->ndesktops; d++) {
			if (qoo_view_of(output, d) &&
					qoo_desktop_open_to(output, d, server->ipc_cursor)) {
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
				if (toplevel->output == output && toplevel->desktop == d &&
						qoo_may(server->ipc_cursor, toplevel, QOO_BOX)) {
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
void qoo_desktops_save(struct qoo_output *output) {
	if (output->home) {
		qoo_homes_save(output->server);
		return;
	}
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

	/* Their colours, and who may do what there: the same way. */
	char colors[QOO_MAX_DESKTOPS * 8 + 1] = "";
	bool any_color = false;
	first = true;
	for (int d = 0; d < output->ndesktops; d++) {
		if (output->desktop_owner[d]) {
			continue;
		}
		strcat(colors, first ? "" : "|");
		first = false;
		if (output->desktop_color[d]) {
			snprintf(colors + strlen(colors), 8, "#%06x",
				output->desktop_color[d] & 0xffffff);
			any_color = true;
		}
	}
	snprintf(key, sizeof(key), "desktop_colors.%s", output->wlr_output->name);
	qoo_setting_set(output->server, key, any_color ? colors : NULL);
	qoo_desktop_access_save(output);

	/* And which are infinite, unless that is the usual thing for all. */
	char infinite[QOO_MAX_DESKTOPS * 4 + 1] = "";
	bool usual = qoo_plane_usual(), any_other = false;
	for (int d = 0; d < output->ndesktops; d++) {
		if (!output->desktop_owner[d]) {
			strcat(infinite, infinite[0] ? "|" : "");
			strcat(infinite, output->planes[d].on ? "on" : "off");
			any_other = any_other || output->planes[d].on != usual;
		}
	}
	snprintf(key, sizeof(key), "desktop_infinite.%s", output->wlr_output->name);
	qoo_setting_set(output->server, key, any_other ? infinite : NULL);
}

static void refresh(struct qoo_server *server) {
	settle(server);
	qoo_views_sync(server);
	update_pointers(server);
	qoo_panel_update(server);
}

/* The people at a screen have all been kept off what it is showing: they would
 * sit there and could do nothing. It shows the first one that they may be on.
 * (If only some of them have, they can turn it themselves, from the bar.) */
static void turn_away(struct qoo_output *output) {
	struct qoo_cursor *cursor, *first = NULL;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (cursor->guest || qoo_cursor_roams(cursor) ||
				qoo_cursor_output(cursor) != output) {
			continue;
		}
		if (qoo_desktop_open_to(output, output->desktop, cursor)) {
			return;
		}
		first = first ? first : cursor;
	}
	for (int d = 0; first && d < output->ndesktops; d++) {
		if (qoo_desktop_open_to(output, d, first)) {
			qoo_desktop_go(output, d, first, false);
			return;
		}
	}
}

/* Somebody may do more or less than before: nobody is left on a desktop that is
 * closed to them, if there is another. */
void qoo_desktops_obey(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		turn_away(output);
	}
	refresh(server);
	qoo_desktop_drop_strays(server); // (typing there from another screen)
}

/* It has been said who may do what on this screen's desktops: so it is. */
static void desktops_said(struct qoo_output *output, uint32_t closed_to) {
	struct qoo_server *server = output->server;
	struct qoo_person *who = closed_to ? qoo_person_by_id(server, closed_to) : NULL;
	struct qoo_cursor *cursor = who ? qoo_person_cursor(who) : NULL;
	if (cursor) {
		qoo_grant_narrowed(server, cursor->id); // (there need not be a window there)
	}
	qoo_desktops_save(output);
	qoo_access_after(server);
}

/* Say what somebody (or, with none, everybody) may do with what is on a
 * desktop. Nothing: they are kept off it, though never off the last one that is
 * open to them. One that is opened to them (`in`) is so at once, also if they are
 * being kept to others. Of an admin nothing is said: they may do everything. */
static const char *desktop_say(struct qoo_output *output, int desktop, struct qoo_person *who,
		enum qoo_level level, bool in) {
	if (desktop < 0 || desktop >= output->ndesktops || output->desktop_owner[desktop]) {
		return "That desktop goes with another.";
	} else if (who && who->admin && level) {
		return "An admin may use every desktop.";
	}
	if (output->home) {
		if (!qoo_home_owner(output)) return "That home has been archived.";
		if (who && who == qoo_home_owner(output)) return "That is their home.";
		if (!who && !level) level = QOO_NOTHING;
		in = false; // (only here still counts)
	}
	struct qoo_access *access = &output->desktop_access[desktop];
	enum qoo_level before = qoo_access_said(access, who ? who->id : 0);
	in = in && who && qoo_kept_off(who, output, desktop);
	if (before == level && !in) {
		return NULL;
	}
	int had = who ? left_to(who, output) : 0;
	if (output->home) {
		qoo_home_letting(output);
	}
	qoo_access_before(output->server);
	if (!qoo_access_say(access, who ? who->id : 0, level)) {
		return "The list of permissions for this desktop is full. Remove one before adding another.";
	}
	/* (Taking back that they may be here can come to the same.) */
	if (who && !who->outside && !output->home && had > 0 && left_to(who, output) == 0) {
		qoo_access_say(access, who->id, before);
		return "It is the last desktop they may be on. Let them onto another one first.";
	}
	if (in) {
		qoo_kept_to(who, output, desktop);
	}
	desktops_said(output, who && level <= QOO_NOTHING ? who->id : 0);
	if (output->home) {
		qoo_home_let(output);
	}
	return NULL;
}

const char *qoo_desktop_change(struct qoo_output *output, int desktop, struct qoo_person *who,
		enum qoo_level level) {
	return desktop_say(output, desktop, who, level, level > QOO_NOTHING);
}

/* Let a cursor onto a desktop, or keep it off. */
bool qoo_desktop_set_open(struct qoo_output *output, int desktop,
		struct qoo_cursor *cursor, bool open) {
	if (!cursor || desktop < 0 || desktop >= output->ndesktops) {
		return false;
	}
	/* (If they are only off it for now, what was said of them there stands.) */
	enum qoo_level said = qoo_access_said(&output->desktop_access[desktop], cursor->who->id);
	enum qoo_level level = !open ? QOO_NOTHING : said > QOO_NOTHING ? said : QOO_UNSAID;
	if (output->home && open && !level && output->desktop_access[desktop].everyone == QOO_NOTHING) {
		/* Removing the exception leaves an uninvited person outside. */
		level = cursor->who->level;
		if (level <= QOO_NOTHING) level = QOO_SEE;
	}
	return open == qoo_desktop_open_to(output, desktop, cursor) ||
		!desktop_say(output, desktop, cursor->who, level, open);
}

/* Keep a cursor to one desktop for now: that one and no other, of any screen. Or
 * with -1 no longer, and with -2 to the one that each of them shows (or only that
 * screen), also one that is off just now. */
bool qoo_desktop_keep_to(struct qoo_cursor *cursor, struct qoo_output *screen,
		int desktop) {
	struct qoo_server *server = cursor->server;
	if ((screen && screen->home) ||
			(desktop >= 0 && (!screen || desktop >= screen->ndesktops)) ||
			(desktop != -1 && cursor->who->admin)) {
		return false;
	}
	qoo_access_before(server);
	qoo_kept_no_more(cursor->who);
	struct qoo_output *output;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		if (desktop != -1 && (!screen || output == screen)) {
			qoo_kept_to(cursor->who, output, desktop >= 0 ? desktop : qoo_output_front(output));
		}
	}
	if (desktop != -1) {
		qoo_grant_narrowed(server, cursor->id);
	}
	qoo_access_after(server);
	return true;
}

/* The colours a desktop can be given, for telling them apart in the panel. */
static const uint32_t desktop_palette[] = {0xff4c8dff, 0xff34c28a, 0xfff2a83a,
	0xffe8587c, 0xffa57bff, 0xff3fc7d6, 0xfff0d040, 0xffec6a52};

void qoo_desktop_set_color(struct qoo_output *output, int desktop, uint32_t color) {
	if (desktop < 0 || desktop >= output->ndesktops) {
		return;
	}
	output->desktop_color[desktop] = color ? 0xff000000u | color : 0;
	qoo_desktops_save(output);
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
	output->desktop = 0;
	for (int i = 0; i < QOO_GONE_SCREENS; i++) {
		if (!strcmp(server->gone[i].screen, output->wlr_output->name)) {
			output->desktop = qoo_ordinary_desktop(output, server->gone[i].desktop);
		}
	}
	memset(output->desktop_color, 0, sizeof(output->desktop_color));
	snprintf(key, sizeof(key), "desktop_colors.%s", output->wlr_output->name);
	saved = qoo_setting_get(server, key);
	int d = 0;
	for (int i = 0; i < QOO_MAX_DESKTOPS; i++) {
		output->planes[i] = (struct qoo_plane_state){
			.on = i < output->ndesktops && qoo_plane_usual(), .zoom = 1};
	}
	for (const char *at = saved; at && d < output->ndesktops; d++) {
		unsigned rgb;
		if (sscanf(at, "#%6x", &rgb) == 1) {
			output->desktop_color[d] = 0xff000000u | rgb;
		}
		at = strchr(at, '|');
		at = at ? at + 1 : NULL;
	}
	qoo_desktop_access_load(output);
	snprintf(key, sizeof(key), "desktop_infinite.%s", output->wlr_output->name);
	saved = qoo_setting_get(server, key);
	d = 0;
	for (const char *at = saved; at && d < output->ndesktops; d++) {
		output->planes[d].on = !strncmp(at, "on", 2);
		at = strchr(at, '|');
		at = at ? at + 1 : NULL;
	}
}

/* What a desktop is called: its name, else its number. */
void qoo_desktop_label(struct qoo_output *output, int desktop, char *label,
		size_t size) {
	struct qoo_toplevel *owner = desktop >= 0 && desktop < output->ndesktops &&
		output->desktop_owner[desktop] ?
		qoo_toplevel_by_id(output->server, output->desktop_owner[desktop]) : NULL;
	/* (One with a full-screen window goes by its app, as on a Mac: what a
	 * window is called at the moment can be long, and never stays put.) */
	const char *app = owner ? qoo_app_name_for_id(output->server,
		owner->xdg_toplevel->app_id) : NULL;
	if (desktop >= 0 && desktop < output->ndesktops &&
			output->desktop_names[desktop][0]) {
		snprintf(label, size, "%s", output->desktop_names[desktop]);
	} else if (output->home && !owner) {
		snprintf(label, size, "Home");
	} else if (owner) {
		clean_name(label, size, app ? app : qoo_toplevel_title(owner));
	} else {
		snprintf(label, size, "%d", desktop + 1);
	}
}

/* The same in a sentence, "Payroll" or "desktop 2", as far as it is for whoever
 * reads it to know. (None: that is an admin, or qoo.) */
void qoo_desktop_words(struct qoo_output *output, int desktop,
		struct qoo_cursor *reader, char *text, size_t size, bool capital) {
	struct qoo_toplevel *owner = desktop >= 0 && desktop < output->ndesktops &&
		output->desktop_owner[desktop] ?
		qoo_toplevel_by_id(output->server, output->desktop_owner[desktop]) : NULL;
	struct qoo_output *home = desktop >= 0 && desktop < output->ndesktops &&
		output->desktop_owner[desktop] == QOO_VISIT ? qoo_visit_home(output) : NULL;
	if (reader && !qoo_desktop_open_to(output, desktop, reader)) {
		snprintf(text, size, capital ? "Another desktop" : "another desktop");
	} else if (home) { // (which is what it shows)
		qoo_home_words(home, reader, text, size, capital);
	} else if (output->home && !owner && (!reader || reader->who != qoo_home_owner(output) ||
			!output->desktop_names[desktop][0])) {
		qoo_home_words(output, reader, text, size, capital); // (what they call it is theirs)
	} else if (owner && reader && !qoo_may(reader, owner, QOO_SEE)) {
		snprintf(text, size, capital ? "Full screen" : "a full-screen window");
	} else if (owner || output->home || (desktop >= 0 && desktop < output->ndesktops &&
			output->desktop_names[desktop][0])) {
		qoo_desktop_label(output, desktop, text, size);
	} else {
		snprintf(text, size, "%s %d", capital ? "Desktop" : "desktop", desktop + 1);
	}
}

void qoo_desktop_set_name(struct qoo_output *output, int desktop,
		const char *name) {
	if (desktop < 0 || desktop >= output->ndesktops) {
		return;
	}
	clean_name(output->desktop_names[desktop], sizeof(output->desktop_names[0]),
		name);
	qoo_desktops_save(output);
	qoo_panel_update(output->server);
	qoo_notices_changed(output->server); // (one that leads there says its name)
}

/* A desktop comes or goes on a screen that is switched off: windows that wait for it belong
 * to the same one as before, or to `target`, which has those of the one that goes. */
static void homes_renumber(struct qoo_output *output, int index, int by, int target) {
	int number = qoo_ordinary_number(output, index), to = qoo_ordinary_number(output, target);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &output->server->toplevels, link) {
		int *home = &toplevel->home.desktop;
		if (strcmp(toplevel->home.screen, output->wlr_output->name) || *home < number) {
			continue;
		} else if (by < 0 && *home == number) {
			*home = to > number ? to - 1 : to;
		} else if (*home + by < QOO_MAX_DESKTOPS) {
			*home += by;
		}
	}
}

/* A new desktop at `index` (the ones from there on move up one). Returns
 * where it is, or -1 if the screen has as many as it can. */
int qoo_desktop_insert(struct qoo_output *output, int index, const char *name,
		uint32_t owner) {
	struct qoo_server *server = output->server;
	if ((output->home && !owner) || output->ndesktops >= QOO_MAX_DESKTOPS) {
		return -1;
	}
	index = index < 0 ? 0 : index > output->ndesktops ? output->ndesktops : index;
	if (index == output->ndesktops && index > 0 && output->desktop_owner[index - 1] == QOO_VISIT) {
		index--; // (that is no desktop to count by: it stays the last)
	}
	qoo_plane_settle(output);
	for (int d = output->ndesktops; d > index; d--) {
		memcpy(output->desktop_names[d], output->desktop_names[d - 1],
			sizeof(output->desktop_names[0]));
		output->desktop_owner[d] = output->desktop_owner[d - 1];
		output->desktop_color[d] = output->desktop_color[d - 1];
		output->planes[d] = output->planes[d - 1];
		output->desktop_access[d] = output->desktop_access[d - 1];
	}
	clean_name(output->desktop_names[index], sizeof(output->desktop_names[0]),
		name);
	output->desktop_owner[index] = owner;
	output->desktop_color[index] = 0;
	output->planes[index] = (struct qoo_plane_state){
		.on = !owner && qoo_plane_usual(), .zoom = 1};
	/* Nothing is said of a new one, but an agent that is kept off any is not let
	 * onto it by that. (Nor is whoever is being kept to another.) */
	if (!owner) {
		qoo_kept_renumber(output, index, 1);
	}
	struct qoo_access access = {0};
	for (int d = 0; !owner && d <= output->ndesktops; d++) {
		for (int i = 0; d != index && i < QOO_MAX_ACCESS; i++) {
			uint32_t id = output->desktop_access[d].of[i].who;
			struct qoo_person *who = id ? qoo_person_by_id(server, id) : NULL;
			if (who && who->agent &&
					output->desktop_access[d].of[i].level == QOO_NOTHING) {
				qoo_access_say(&access, id, QOO_NOTHING);
			}
		}
	}
	output->desktop_access[index] = access;
	output->ndesktops++;
	if (!owner) {
		qoo_reopen_renumber(output, index, 1);
		homes_renumber(output, index, 1, 0);
	}
	qoo_sheet_renumber(output, index, 1);
	qoo_qooers_renumber(output, index);
	qoo_overview_renumber(output, index, 1);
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
	/* (The window it is for is on it from the start: a desktop whose window
	 * is somewhere else is cleared away, and what follows may look.) */
	toplevel = owner ? qoo_toplevel_by_id(server, owner) : NULL;
	if (toplevel && toplevel->output == output) {
		toplevel->desktop = index;
		toplevel->nparked = 0;
	}
	if (output->desktop >= index) {
		output->desktop++;
	}
	if (!owner) {
		qoo_desktops_save(output);
	}
	qoo_views_sync(server);
	qoo_bars_changed(output);
	qoo_panel_update(server);
	qoo_notices_changed(server);
	return index;
}

static int neighbour(struct qoo_output *output, int index) {
	if (index < 0 || index >= output->ndesktops) return -1;
	/* A desktop made for one full-screen window cannot take the others. */
	int target = index - 1;
	while (target >= 0 && output->desktop_owner[target]) target--;
	if (target < 0) {
		target = index + 1;
		while (target < output->ndesktops && output->desktop_owner[target]) target++;
		if (target == output->ndesktops) return -1;
	}
	return target;
}

bool qoo_desktop_removable(struct qoo_output *output, int index) {
	return neighbour(output, index) >= 0;
}

/* Take a desktop away. Its windows move to the one before it (the one
 * after, for the first). A screen keeps at least one ordinary desktop. */
bool qoo_desktop_remove(struct qoo_output *output, int index) {
	struct qoo_server *server = output->server;
	int target = neighbour(output, index);
	if (target < 0) return false;
	sweep_held++;
	qoo_plane_settle(output);
	bool owned = output->desktop_owner[index] != 0;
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
	qoo_sheet_renumber(output, index, -1);
	qoo_qooers_renumber(output, index);
	qoo_overview_renumber(output, index, -1);
	if (!owned) {
		qoo_kept_renumber(output, index, -1);
		qoo_reopen_renumber(output, index, -1);
		homes_renumber(output, index, -1, target);
	}
	for (int d = index; d + 1 < output->ndesktops; d++) {
		memcpy(output->desktop_names[d], output->desktop_names[d + 1],
			sizeof(output->desktop_names[0]));
		output->desktop_owner[d] = output->desktop_owner[d + 1];
		output->desktop_color[d] = output->desktop_color[d + 1];
		output->planes[d] = output->planes[d + 1];
		output->desktop_access[d] = output->desktop_access[d + 1];
	}
	output->ndesktops--;
	output->desktop_names[output->ndesktops][0] = '\0';
	output->desktop_owner[output->ndesktops] = 0;
	output->desktop_color[output->ndesktops] = 0;
	output->planes[output->ndesktops] = (struct qoo_plane_state){.zoom = 1};
	output->desktop_access[output->ndesktops] = (struct qoo_access){0};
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
		qoo_desktops_save(output);
	}
	settle(server);
	qoo_views_sync(server);
	qoo_audiences_lost(server);
	qoo_desktop_drop_strays(server);
	update_pointers(server);
	qoo_bars_changed(output);
	qoo_panel_update(server);
	qoo_notices_changed(server);
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(cursor, &at);
		if (at == output && qoo_cursor_roams(cursor) &&
				!qoo_desktop_open_to(at, on, cursor)) {
			char summary[128];
			snprintf(summary, sizeof(summary), "%s has no desktop left",
				qoo_cursor_called(cursor));
			qoo_notify_show(server, NULL, summary, "The one it was kept to is gone, so "
				"it is waiting. Right-click its name in the panel to let it onto "
				"another, or to end the share.");
		}
	}
	sweep_release(server);
	return true;
}

/* A desktop made for a full-screen window goes once that window is no
 * longer full screen on it: closed, restored, or taken somewhere else. */
static void sweep_places(struct qoo_server *server, struct wl_list *places) {
	struct qoo_output *output;
	wl_list_for_each(output, places, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			uint32_t owner = output->desktop_owner[d];
			if (!owner || (owner == QOO_VISIT && output->visit)) {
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
}

void qoo_desktop_sweep(struct qoo_server *server) {
	if (sweep_held) return;
	sweep_held++;
	sweep_places(server, &server->outputs);
	sweep_places(server, &server->homes);
	sweep_held--;
}

void qoo_desktop_init(struct qoo_server *server) {
	const char *setting = getenv("QOO_DESKTOPS");
	int count = setting && setting[0] ? atoi(setting) : 4;
	server->desktops = count < 1 ? 1 : count > QOO_MAX_DESKTOPS ?
		QOO_MAX_DESKTOPS : count;
}
