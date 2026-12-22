/*
 * Which windows an agent may use.
 *
 * A cursor made for a loan clicks and types in the windows that were opened
 * for that loan, and in no others, until a person says so: for one window,
 * for whatever is on a desktop, or for all there are; and for that loan, or
 * for every one. It sees the others all the same (what it may see is a matter
 * of screens and desktops: grant.c, desktop.c); a press on one does nothing.
 *
 * It goes by the loan, not by what an agent calls itself or by the number of
 * its cursor, which the next one may be given: a new loan starts with nothing.
 *
 * People may use everything. So may a program that a person has lent their own
 * cursor to: whose click it is cannot be told, there.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

/* The loan that holds this cursor to its own windows, if one does. */
static struct qoo_grant *held_by(struct qoo_cursor *cursor) {
	struct qoo_grant *grant = cursor ?
		qoo_grant_for_cursor(cursor->server, cursor->id) : NULL;
	return grant && grant->own_cursor && (grant->guest || !grant->all_windows) ?
		grant : NULL;
}

static bool let_has(const struct qoo_let *let, uint32_t grant) {
	for (int i = 0; i < QOO_MAX_LET; i++) {
		if (let->grants[i] == grant) {
			return true;
		}
	}
	return let->all;
}

/* The window that a dialog belongs to. */
static struct qoo_toplevel *parent_of(struct qoo_toplevel *toplevel) {
	struct wlr_xdg_toplevel *parent = toplevel->xdg_toplevel->parent;
	struct wlr_scene_tree *tree = parent ? parent->base->data : NULL;
	struct qoo_toplevel *above = tree ? tree->node.data : NULL;
	return above && above->kind == QOO_NODE_TOPLEVEL ? above : NULL;
}

/* Who may use what is on a desktop. One that was made for a full-screen window
 * goes with the desktop that window came from, the nearest ordinary one before
 * it: NULL if there is none. */
struct qoo_let *qoo_desktop_let_of(struct qoo_output *output, int desktop) {
	if (!output || desktop < 0 || desktop >= output->ndesktops) {
		return NULL;
	}
	while (desktop >= 0 && output->desktop_owner[desktop]) {
		desktop--;
	}
	return desktop >= 0 ? &output->desktop_let[desktop] : NULL;
}

/* May this loan's cursor use that window, and by what? */
enum qoo_may qoo_grant_may(struct qoo_grant *grant, struct qoo_toplevel *toplevel) {
	if (grant && grant->guest) {
		/* (Nothing said here of agents is about a guest.) */
		return qoo_audience_uses(toplevel->server, grant->guest, toplevel) ?
			QOO_MAY_WINDOW : QOO_MAY_NOT;
	}
	if (!grant || !grant->own_cursor || grant->all_windows) {
		return QOO_MAY_ALL;
	}
	int depth = 0;
	for (struct qoo_toplevel *at = toplevel; at && depth < 16;
			at = parent_of(at), depth++) {
		if (at->loan == grant->id) {
			return QOO_MAY_STARTED;
		} else if (let_has(&at->let, grant->id)) {
			return QOO_MAY_WINDOW;
		}
	}
	/* (One that is on every desktop is not on any of them; and one that is
	 * here because its screen has gone was not put here by anybody.) */
	struct qoo_let *let = toplevel->sticky || toplevel->home.screen[0] ? NULL :
		qoo_desktop_let_of(toplevel->output, toplevel->desktop);
	return let && let_has(let, grant->id) ? QOO_MAY_DESKTOP : QOO_MAY_NOT;
}

/* Is this an agent's cursor that is held to some of the windows? */
bool qoo_held(struct qoo_cursor *cursor) {
	return held_by(cursor) != NULL;
}

bool qoo_may_use(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_grant *grant = held_by(cursor);
	return !grant || qoo_grant_may(grant, toplevel) != QOO_MAY_NOT;
}

/* The same for a bar, a launcher, or whatever else another program shows
 * around the windows or behind them. */
bool qoo_may_use_layer(struct qoo_cursor *cursor, struct qoo_layer *layer) {
	return !held_by(cursor) || layer->lent_to == cursor->id;
}

/* ---- saying so ------------------------------------------------------------ */

/* Is it holding a button down on something that is not its to use? */
static bool pressed_on_other(struct qoo_cursor *cursor) {
	struct wlr_surface *surface = cursor->grab_surface;
	if (!surface) {
		return false;
	}
	struct qoo_toplevel *toplevel = qoo_toplevel_of_surface(surface);
	struct wlr_layer_surface_v1 *layer =
		wlr_layer_surface_v1_try_from_wlr_surface(wlr_surface_get_root_surface(surface));
	return (toplevel && !qoo_may_use(cursor, toplevel)) || (layer && layer->data &&
		!qoo_may_use_layer(cursor, layer->data));
}

/* Something may have been taken from an agent that it has in its hands. */
void qoo_access_sweep(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (!held_by(cursor)) {
			continue;
		}
		struct qoo_toplevel *focus = cursor->focus;
		struct qoo_layer *layer = cursor->layer_focus;
		bool typing = focus && !qoo_may_use(cursor, focus);
		bool in_layer = layer && !qoo_may_use_layer(cursor, layer);
		bool holding = cursor->grabbed && !qoo_may_use(cursor, cursor->grabbed);
		if (!typing && !in_layer && !holding && !pressed_on_other(cursor)) {
			continue;
		}
		qoo_grant_narrowed(server, cursor->id); // (a drag or a text under way ends)
		cursor->snap = QOO_TILE_NONE; // (what it was moving stays where it is)
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_drop_buttons(cursor);
		if (in_layer) {
			qoo_synth_release(cursor);
			qoo_cursor_set_layer_focus(cursor, NULL);
		}
		if (typing) {
			qoo_synth_release(cursor);
			qoo_cursor_forget_toplevel(cursor, focus);
			qoo_toplevel_refresh_focus(focus);
		}
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* Open something to a loan, or with none to every one there is and will be;
 * or close it. False: there are too many already. */
static bool let_set(struct qoo_let *let, struct qoo_grant *grant, bool on) {
	if (!grant) {
		let->all = on;
		if (!on) {
			memset(let->grants, 0, sizeof(let->grants)); // (to nobody, then)
		}
		return true;
	}
	int slot = -1;
	for (int i = 0; i < QOO_MAX_LET; i++) {
		if (let->grants[i] == grant->id) {
			let->grants[i] = 0;
		}
		if (!let->grants[i] && slot < 0) {
			slot = i;
		}
	}
	if (on && slot >= 0) {
		let->grants[slot] = grant->id;
	}
	return !on || slot >= 0;
}

static void changed(struct qoo_server *server) {
	qoo_access_sweep(server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (held_by(cursor)) {
			qoo_cursor_update_pointer(cursor, qoo_now_msec());
		}
	}
	qoo_panel_update(server);
}

bool qoo_window_let(struct qoo_toplevel *toplevel, struct qoo_grant *grant, bool on) {
	bool done = let_set(&toplevel->let, grant, on);
	qoo_toplevel_refresh_focus(toplevel); // (its title says so)
	changed(toplevel->server);
	return done;
}

bool qoo_desktop_let(struct qoo_output *output, int desktop, struct qoo_grant *grant,
		bool on) {
	if (desktop < 0 || desktop >= output->ndesktops) {
		return false;
	}
	if (output->desktop_owner[desktop]) {
		return false; // (it goes with another)
	}
	bool done = let_set(&output->desktop_let[desktop], grant, on);
	qoo_desktops_save(output);
	changed(output->server);
	return done;
}

void qoo_grant_set_all_windows(struct qoo_server *server, struct qoo_grant *grant,
		bool all) {
	if (grant->guest) {
		return;
	}
	grant->all_windows = all;
	changed(server);
}

/* A loan has ended: its places are free for others. */
void qoo_access_forget(struct qoo_server *server, uint32_t grant) {
	struct qoo_grant gone = {.id = grant};
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (!qoo_let_none(&toplevel->let)) {
			let_set(&toplevel->let, &gone, false);
			qoo_toplevel_refresh_focus(toplevel);
		}
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < QOO_MAX_DESKTOPS; d++) {
			let_set(&output->desktop_let[d], &gone, false);
		}
	}
}

/* What the next loan may use, as chosen in Settings, or by what starts qoo. */
bool qoo_access_chosen(struct qoo_server *server) {
	const char *how = qoo_setting_get(server, "agent.windows");
	if (!how || !how[0]) {
		how = getenv("QOO_AGENT_WINDOWS");
	}
	return how && !strcmp(how, "all");
}

/* ---- telling ---------------------------------------------------------------- */

bool qoo_let_none(const struct qoo_let *let) {
	bool none = !let->all;
	for (int i = 0; i < QOO_MAX_LET; i++) {
		none = none && !let->grants[i];
	}
	return none;
}

/* "all", or the cursors it has been opened to. */
void qoo_let_write(struct qoo_server *server, FILE *out, const struct qoo_let *let) {
	if (let->all) {
		fputs("\"all\"", out);
		return;
	}
	bool first = true;
	fputc('[', out);
	for (int i = 0; i < QOO_MAX_LET; i++) {
		struct qoo_grant *grant = let->grants[i] ?
			qoo_grant_by_id(server, let->grants[i]) : NULL;
		if (grant) {
			fprintf(out, "%s%u", first ? "" : ",", grant->cursor);
			first = false;
		}
	}
	fputc(']', out);
}

/* The same in words: "every agent", or their names. */
void qoo_let_names(struct qoo_server *server, const struct qoo_let *let, char *text,
		size_t size) {
	snprintf(text, size, "%s", let->all ? "every agent" : "");
	size_t n = strlen(text);
	for (int i = 0; i < QOO_MAX_LET && !let->all && n + 1 < size; i++) {
		struct qoo_grant *grant = let->grants[i] ?
			qoo_grant_by_id(server, let->grants[i]) : NULL;
		struct qoo_cursor *cursor = grant ?
			qoo_cursor_by_id(server, grant->cursor) : NULL;
		if (cursor) {
			n += (size_t)snprintf(text + n, size - n, "%s%s", n ? ", " : "", cursor->name);
		}
	}
}
