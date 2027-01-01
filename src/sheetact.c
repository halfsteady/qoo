/* What happens when someone chooses a row. */
#include <stdlib.h>
#include <string.h>

#include "sheet.h"

/* ---- doing things -------------------------------------------------------- */

bool sheet_permissions_run(struct qoo_launcher *launcher, const struct sheet_row *row) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *by = launcher->cursor;
	bool opening = row && row->action == ACT_Q_LEVEL;
	bool switching = row && row->action == ACT_PERMISSION && row->a == sheet->permissions;
	if (opening) {
		sheet->permissions = row->a;
		snprintf(sheet->permission_row, sizeof(sheet->permission_row), "%s", row->id);
		sheet->permission_scroll = sheet->scroll;
		sheet->scroll = 0;
	} else {
		if (switching) {
			/* Ask again before applying, including before the next timer tick. */
			if (!sheet_rebuild(launcher)) {
				qoo_launcher_close(by);
				return false;
			}
			for (int i = 0; i < sheet->nrows; i++) {
				struct sheet_row *now = &sheet->rows[i];
				if (now->action == ACT_PERMISSION && now->a == row->a &&
						now->b == row->b && !now->disabled && now->check == row->check) {
					struct qoo_person *who = qoo_person_by_id(by->server, now->a);
					if (who) {
						qoo_person_level(who, qoo_level_switch(who->level & who->most,
							(enum qoo_can)now->b));
					}
					break;
				}
			}
			if (by->launcher != launcher) {
				return false;
			}
		}
		if (!switching) {
			sheet->permissions = 0;
			sheet->scroll = sheet->permission_scroll;
		}
	}
	sheet->selected = -1;
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(by);
		return false;
	}
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *r = &sheet->rows[i];
		if (sheet_row_selectable(r) && (opening ? r->action == ACT_PERMISSION :
				!strcmp(r->id, switching ? row->id : sheet->permission_row))) {
			sheet->selected = i;
			break;
		}
	}
	if (opening && sheet->selected < 0) {
		sheet->selected = 0;
	}
	int width, height;
	sheet_layout(launcher, &width, &height);
	if (sheet->selected >= 0) {
		struct sheet_row *r = &sheet->rows[sheet->selected];
		if (opening || r->y + r->h <= sheet->scroll || r->y >= sheet->scroll + sheet->ch) {
			sheet_show(launcher, sheet->selected);
		}
	}
	qoo_sheet_render(launcher);
	return true;
}

bool sheet_find_homes(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	sheet->selected = 0;
	sheet->scroll = 0;
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(launcher->cursor);
		return false;
	}
	qoo_sheet_render(launcher);
	return true;
}

/* Cancelling a confirmation returns to the action that opened it. */
bool sheet_cancel_forget(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	sheet->forget[0] = '\0';
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(launcher->cursor);
		return false;
	}
	int width, height;
	sheet_layout(launcher, &width, &height);
	for (int i = 0; i < sheet->nrows; i++) {
		if (sheet->rows[i].action == ACT_Q_FORGET) {
			sheet->selected = i;
			sheet_show(launcher, i);
			break;
		}
	}
	qoo_sheet_render(launcher);
	return true;
}

/* In the notifications and in what is running: go to one of them or put it away, with the
 * list still there. Whatever comes to where it was is not what a second press was for. */
enum { NEXT_ONE_MS = 400 };
static bool run_listed(struct qoo_launcher *launcher, int action, const struct sheet_row *row) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_toplevel *window = qoo_toplevel_by_id(cursor->server, row->window);
	if (action == ACT_RUN_GO) {
		bool there = qoo_may_find(cursor, window);
		qoo_launcher_close(cursor);
		if (there) qoo_desktop_visit(cursor, window);
		return false;
	} else if (action == ACT_QUIET) {
		qoo_quiet_set(cursor, !row->check);
	} else {
		uint32_t now = qoo_now_msec();
		if (sheet->since && now - sheet->since < NEXT_ONE_MS) return true;
		sheet->since = now;
		if (action == ACT_NOTICE_REMOVE) {
			qoo_notice_remove(cursor, row->notice);
		} else if (qoo_may_find(cursor, window) && sheet_may_do(cursor->server, cursor,
				ACT_WIN_CLOSE, window->id, 0, "")) {
			if (qoo_toplevel_close(window, cursor)) return false; // (it asks first, in place of this)
		}
	}
	if (cursor->launcher != launcher) return false;
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(cursor);
		return false;
	}
	qoo_sheet_render(launcher);
	return true;
}

/* Do what a row is for. Returns false if the sheet is gone as a result. */
bool sheet_run(struct qoo_launcher *launcher, int action,
		const struct sheet_row *from) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_server *server = cursor->server;
	struct sheet_row row = *from; // (the rows are about to be made again)
	if (sheet->forget[0] && action == ACT_NONE) return sheet_cancel_forget(launcher);
	if (action == ACT_PLACES) {
		sheet->places = !sheet->places;
		sheet->scroll = 0;
		sheet->selected = -1;
		if (!sheet_rebuild(launcher)) {
			qoo_launcher_close(cursor);
			return false;
		}
		for (int i = 0; i < sheet->nrows; i++) {
			if (sheet->rows[i].action == ACT_PLACES) {
				sheet->selected = i; // Back, or Move again
				break;
			}
		}
		qoo_sheet_render(launcher);
		return true;
	}
	if (action == ACT_CLEAR_FIND) {
		sheet->find[0] = '\0';
		return sheet_find_homes(launcher);
	}
	if (action == ACT_NOTICES) {
		qoo_menu_notices(cursor, sheet->ax, sheet->ay);
		return false;
	}
	if (action == ACT_SCREENSHOT) {
		qoo_launcher_close(cursor);
		qoo_screenshot(cursor, false);
		return false;
	}
	if (action == ACT_RUNNING) {
		qoo_menu_running(cursor, sheet->ax, sheet->ay);
		return false;
	}
	if (action == ACT_SOUND) {
		qoo_menu_sound(cursor, sheet->ax, sheet->ay);
		return false;
	}
	if (action > ACT_SOUND && action <= ACT_SOUND_PLAYER) {
		return sheet_run_sound(launcher, action, &row);
	}
	if (action == ACT_RUN_GO || action == ACT_RUN_CLOSE || action == ACT_NOTICE_REMOVE ||
			action == ACT_QUIET) {
		return run_listed(launcher, action, &row);
	}
	if (action == ACT_NOTICE && row.disabled) return true; // (it leads nowhere)
	if (action == ACT_NOTICE || action == ACT_CLEAR_NOTICES) {
		uint64_t through = sheet->through;
		bool valid = !row.disabled && qoo_sheet_shows(sheet, cursor);
		if (valid && action == ACT_NOTICE && row.press == NOTICE_CLICK) {
			/* Dispatch can disable this row or close the list. Keep the same
			 * snapshot for the next action. Never advance to Clear. */
			int at = sheet->selected;
			sheet->answered = true;
			sheet->answer_focus = cursor->focus_gen;
			qoo_notice_press(cursor, row.notice, row.press);
			if (cursor->launcher != launcher) return false;
			for (int step = 1; step <= sheet->nrows; step++) {
				int i = (at + step) % sheet->nrows;
				struct sheet_row *next = &sheet->rows[i];
				if (next->notice && next->notice != row.notice && !next->disabled) {
					sheet->selected = i;
					sheet_show(launcher, i);
					qoo_sheet_render(launcher);
					return true;
				}
			}
			qoo_launcher_close(cursor);
			return false;
		}
		qoo_launcher_close(cursor);
		if (valid && action == ACT_NOTICE) {
			qoo_notice_press(cursor, row.notice, row.press);
		} else if (valid) {
			qoo_notices_clear(cursor, through);
		}
		return false;
	}
	if ((action == ACT_Q_LEVEL && !row.nchoices) || action == ACT_PERMISSION ||
			action == ACT_PERMISSION_BACK) {
		return sheet_permissions_run(launcher, &row);
	}
	if (action == ACT_Q_LEVEL || action == ACT_Q_DESK || action == ACT_DESK_LEVEL ||
			action == ACT_WIN_LEVEL) {
		/* Another admin may have changed this row. Use the same source as
		 * the menu, including what Everyone means when settings vary. */
		if (!sheet_rebuild(launcher)) {
			qoo_launcher_close(cursor);
			return false;
		}
		const struct sheet_row *now = sheet->selected < 0 ? NULL : &sheet->rows[sheet->selected];
		int cell = row.cell;
		if (!now || now->action != action || now->a != row.a || now->b != row.b ||
				now->window != row.window || strcmp(now->ref, row.ref) ||
				cell < 0 || cell >= now->ncans || now->cans[cell] != row.cans[cell] ||
				((now->not | (row.on ^ now->on)) & (1u << cell))) {
			qoo_sheet_render(launcher); // (unavailable, or already the way they asked)
			return true;
		}
		row.level = now->level;
	}
	bool keep = sheet->kind == SHEET_SETTINGS || row.stay;
	struct qoo_output *output = row.ref[0] ? qoo_place_by_name(server, row.ref) :
		NULL;
	struct qoo_toplevel *window = NULL;
	struct qoo_person *who = NULL;
	struct qoo_cursor *about = NULL;
	bool admin = qoo_cursor_admin(cursor);
	/* (Asked again, too: how a desktop of somebody's own is, is theirs to say.) */
	bool theirs = output && output->home && (action == ACT_DESK_RENAME || action == ACT_DESK_NAME_SET ||
		action == ACT_DESK_COLOR || action == ACT_DESK_INFINITE || action == ACT_DESK_BACKDROP ||
		action == ACT_DESK_UNSAY || action == ACT_DESK_LEVEL);
	struct qoo_person *owner = theirs ? qoo_home_owner(output) : NULL;
	if (theirs && (!owner || !qoo_home_manage(cursor, output) || (owner != cursor->who &&
			(action == ACT_DESK_RENAME || action == ACT_DESK_NAME_SET)))) {
		action = ACT_NONE;
	}
	if (action >= ACT_ZOOM_IN && action <= ACT_ZOOM_ALL) {
		if (!sheet_zoom_here(sheet, cursor)) {
			qoo_launcher_close(cursor);
			return false;
		}
	} else if (action >= ACT_WIN_NEAR && action <= ACT_WIN_SEND_SCREEN) {
		window = qoo_toplevel_by_id(server, row.window);
		/* (Asked again: things may have moved since the menu was made.) */
		if (!window || !window->mapped ||
				(sheet->moving && action == ACT_WIN_SEND_PLACE &&
				(!qoo_window_can_move_out(cursor, window) || output != qoo_cursor_desks(cursor))) ||
				!sheet_may_do(server, cursor, action, row.window, row.b, row.ref)) {
			action = ACT_NONE;
		}
	} else if (action >= ACT_Q_RENAME && action <= ACT_Q_END) {
		who = qoo_person_by_id(server, row.a);
		about = who ? qoo_person_cursor(who) : NULL;
		bool own = action == ACT_Q_RENAME || action == ACT_Q_NAME_SET ||
			action == ACT_Q_COLOR || action == ACT_Q_MORE;
		if (!who || (own && action != ACT_Q_MORE && !about) ||
				!(admin || (own && about == cursor))) {
			action = ACT_NONE;
		}
	} else if (action == ACT_LIST_WINDOW || action == ACT_LIST_MENU) {
		window = qoo_toplevel_by_id(server, row.window);
		if (!window || !window->mapped || !qoo_may_touch(cursor, window)) {
			action = ACT_NONE;
		}
	} else if (sheet->kind != SHEET_SETTINGS && ((action >= ACT_DESK_GO &&
			action <= ACT_DESK_LEVEL) || action == ACT_LIST_DESKTOP) &&
			row.ref[0] && !sheet_screen_of(server, row.ref)) {
		action = ACT_NONE; // (that screen has been turned off)
	} else if (!admin && !theirs && action != ACT_DESK_GO && action != ACT_LIST_HOMES && action != ACT_OPEN_SETTINGS && action != ACT_OPEN_QOOERS && action != ACT_OPEN_MINE &&
			action != ACT_LIST_DESKTOP && action != ACT_LAUNCHER && action != ACT_DESK_FIT && action != ACT_BACK &&
			action != ACT_BACK_ONE && action != ACT_WIDGET_ADD && action != ACT_SET_SHORTCUTS && action != ACT_NONE &&
			action != ACT_SITE && action != ACT_ABOUT && !sheet_inputs_may(cursor, action, &row)) {
		action = ACT_NONE; // (the rest is about how qoo is set up)
	}
	/* What was chosen, of what there is to choose from; or what they may do now, with one
	 * of its switches the other way. */
	bool chose = row.cell >= 0 && row.cell < row.nchoices && !(row.not & (1u << row.cell));
	enum qoo_level level = chose && row.levels && action != row.tail_action ?
		qoo_level_switch(row.level, row.cans[row.cell]) : QOO_UNSAID;
	if (row.kind == ROW_CHOICE && action != ACT_NONE && action != row.tail_action && !chose) {
		action = ACT_NONE;
	}
	struct qoo_grant *grant = about ? qoo_grant_for_cursor(server, about->id) : NULL;
	char text[300];

	sheet->switching = row.levels != NO_LEVELS;
	switch (action) {
	/* The ones that open something else in this sheet's place. */
	case ACT_DESK_RENAME:
		if (output && row.b < output->ndesktops) {
			char whose[120];
			qoo_home_words(output, cursor, whose, sizeof(whose), false);
			if (output->home) {
				snprintf(text, sizeof(text), "Name for %s", whose);
			} else {
				snprintf(text, sizeof(text), "Name for desktop %d", row.b + 1);
			}
			row.action = ACT_DESK_NAME_SET;
			sheet_prompt(cursor, text, output->desktop_names[row.b], output->home ? "Home" : "",
				output->home ? "Enter to keep it. Empty goes back to “Home”." :
				"Enter to keep it. Empty goes back to the number.", &row);
		} else {
			qoo_launcher_close(cursor);
		}
		return false;
	case ACT_Q_RENAME:
		snprintf(text, sizeof(text), "Name for %s", qoo_cursor_called(about));
		row.action = ACT_Q_NAME_SET;
		sheet_prompt(cursor, text, qoo_cursor_called(about), "",
			"Enter to keep it. Empty takes the name away.", &row);
		return false;
	case ACT_Q_MORE:
		qoo_menu_qooer(cursor, who);
		return false;
	case ACT_LIST_WINDOW:
		qoo_launcher_close(cursor);
		qoo_cursor_set_focus(cursor, window); // (restores and raises)
		return false;
	case ACT_LIST_MENU:
		qoo_menu_window(cursor, window);
		return false;
	case ACT_LIST_DESKTOP:
		qoo_launcher_close(cursor);
		if (output && row.b < output->ndesktops) {
			qoo_menu_desktop(cursor, output, row.b);
		}
		return false;
	case ACT_LIST_HOMES:
		qoo_menu_list(cursor, NULL, QOO_LIST_HOMES, sheet->ax, sheet->ay);
		return false;
	case ACT_WIDGET_ADD:
		qoo_launcher_close(cursor);
		if (output && row.b < output->ndesktops) {
			qoo_widgets_open(cursor, output, row.b);
		}
		return false;
	case ACT_OPEN_AGENTS:
		sheet_open_settings(cursor, "agents", output, row.b); // (to that desktop, for a start)
		return false;
	case ACT_OPEN_SETTINGS:
		qoo_settings_open(cursor, sheet_page_ids[row.b >= 0 && row.b < PAGE_COUNT ?
			row.b : 0]);
		return false;
	case ACT_OPEN_QOOERS:
		qoo_qooers_open(cursor, NULL, row.a);
		return false;
	case ACT_OPEN_MINE:
		qoo_mine_open(cursor, NULL, 0);
		return false;
	case ACT_LAUNCHER:
		qoo_launcher_close(cursor);
		qoo_launcher_open(cursor);
		return false;
	case ACT_LOCK:
		qoo_launcher_close(cursor);
		qoo_lock(server);
		return false;

	case ACT_BACK: // (not now, or only their own if there is a choice, or all of it)
		if (row.cell > 0) {
			qoo_reopen_answer(cursor, row.cell == row.nchoices - 1);
		}
		qoo_launcher_close(cursor);
		return false;
	case ACT_SITE: // (back to Apps, or into the browser)
		if (row.cell == 0) {
			qoo_launcher_again(cursor);
			return false;
		}
		if (qoo_may_open(cursor)) {
			qoo_site_start(cursor, launcher->browser, launcher->url);
		}
		qoo_launcher_close(cursor);
		return false;
	case ACT_BACK_ONE: {
		struct qoo_back one = sheet->back[row.back - 1];
		qoo_reopen_one(cursor, &one); // (which has the bar, and this, follow)
		return cursor->launcher == launcher;
	}
	case ACT_POWER:
	case ACT_RESTART:
	case ACT_QUIT: {
		if (server->locked || !admin || sheet_is_lent(cursor) ||
				(action == ACT_RESTART && !server->can_restart)) {
			return false;
		}
		enum qoo_exit_action what = action == ACT_POWER ?
			(row.b == QOO_REBOOT ? QOO_EXIT_REBOOT : QOO_EXIT_OFF) :
			(action == ACT_RESTART ? QOO_EXIT_RESTART : QOO_EXIT_QUIT);
		qoo_launcher_close(cursor);
		const char *why = qoo_exit_begin(server, cursor, what, false);
		if (why) qoo_notify_show(server, cursor, "Could not close the session", why);
		return false;
	}

	case ACT_DESK_GO:
		if (output) {
			qoo_desktop_go(output, row.b, cursor, false);
		}
		break;
	case ACT_DESK_NAME_SET:
		if (output) {
			qoo_desktop_set_name(output, row.b, row.value);
		}
		break;
	case ACT_DESK_ADD:
		if (output) {
			/* (From the list it is one more after all there are now.) */
			bool last = sheet->kind == SHEET_MENU && sheet->menu == MENU_DESKTOPS;
			int made = qoo_desktop_insert(output, last ? output->ndesktops : row.b + 1, "", 0);
			if (made >= 0 && sheet->kind == SHEET_MENU) {
				qoo_desktop_go(output, made, cursor, false);
			}
		}
		break;
	case ACT_DESK_REMOVE:
		if (output && !output->desktop_owner[row.b]) {
			qoo_desktop_remove(output, row.b);
		}
		break;
	case ACT_DESK_COLOR:
		if (output) {
			qoo_desktop_next_color(output, row.b);
		}
		break;
	case ACT_DESK_BACKDROP:
		if (output && output->home) { // (each in turn, and then the one that all have)
			int style = sheet_backdrop_of(output) + 1;
			qoo_home_backdrop(output, style < qoo_backdrop_count() ? qoo_backdrop_id(style) : NULL);
		}
		break;
	case ACT_DESK_INFINITE:
		if (output && row.b < output->ndesktops) {
			bool on = !output->planes[row.b].on;
			if (qoo_plane_set(output, row.b, on) && on && sheet->kind == SHEET_MENU) {
				snprintf(text, sizeof(text), "Drag the empty desktop to move about. "
					"%s and the wheel go closer and further away, and %s+0 shows "
					"all of it.", qoo_chord_mod(server, cursor), qoo_chord_mod(server, cursor));
				qoo_notify_show(server, cursor, "This desktop has no edges now", text);
			}
		}
		break;
	case ACT_DESK_ALL_INFINITE:
		qoo_plane_set_all(server, !qoo_plane_everywhere(server));
		break;
	case ACT_ZOOM_IN:
	case ACT_ZOOM_OUT: {
		int by = action == ACT_ZOOM_IN ? 1 : -1;
		if (qoo_own_can_step(cursor, by)) {
			qoo_own_step(cursor, by, false);
		}
		break;
	}
	case ACT_ZOOM_RESET:
	case ACT_ZOOM_ALL:
		qoo_own_reset(cursor, action == ACT_ZOOM_ALL);
		break;
	case ACT_DESK_FIT:
		qoo_plane_toggle(cursor, false);
		break;
	case ACT_DESK_UNSAY: // (then `level` is none)
	case ACT_DESK_LEVEL:
		if (output) {
			struct qoo_person *of = row.a ? qoo_person_by_id(server, row.a) : NULL;
			if (of ? !of->admin : !row.a) {
				const char *why = qoo_share_desktop(cursor, output, row.b, of, level);
				if (why) qoo_notify_show(server, cursor, "That was not done", why);
			}
		}
		break;
	case ACT_WIN_UNSAY:
	case ACT_WIN_LEVEL:
		if ((!row.a || qoo_person_by_id(server, row.a)) &&
				!qoo_share_window(cursor->who, window, row.a, level, false)) {
			qoo_notify_show(server, cursor, "That was not done", QOO_WINDOW_FULL);
		}
		break;

	case ACT_WIN_NEAR:
		qoo_own_near_set(cursor, row.b ? NULL : window);
		break;
	case ACT_WIN_MAX:
		qoo_toplevel_toggle_maximize(window);
		break;
	case ACT_WIN_FULL:
		qoo_toplevel_set_fullscreen(window, !window->fullscreen,
			qoo_cursor_roams(cursor));
		break;
	case ACT_WIN_TILE:
		if (row.b >= 0 && row.b < sheet_snaps(&row)) {
			enum qoo_tile tile = sheet_snap(&row, row.b);
			qoo_toplevel_set_tile(window, window->tile == tile ? QOO_TILE_NONE : tile);
		}
		break;
	case ACT_WIN_TOP:
		qoo_toplevel_set_on_top(window, !window->on_top);
		break;
	case ACT_WIN_STICKY:
		qoo_toplevel_set_sticky(window, !window->sticky);
		break;
	case ACT_WIN_MIN:
		qoo_toplevel_set_minimized(window, true);
		break;
	case ACT_WIN_SHARE:
		qoo_mine_open(cursor, NULL, qoo_window_whole(window)->id);
		return false;
	case ACT_WIN_CLOSE:
	case ACT_WIN_FORCE:
		if (qoo_toplevel_close(window, cursor)) {
			return false; // (it asks first)
		}
		break;
	case ACT_WIN_KILL:
		qoo_force_quit(cursor, window);
		break;
	case ACT_WIDGET:
		if (!strcmp(row.ref, "window")) {
			qoo_widget_set(window, false, NULL);
		} else {
			qoo_widget_chosen(window, cursor, row.ref);
		}
		break;
	case ACT_WIN_SEND_DESK:
		qoo_toplevel_send_to_desktop(window, row.b);
		break;
	case ACT_WIN_SEND_SCREEN:
	case ACT_WIN_SEND_PLACE:
		if (output && action == ACT_WIN_SEND_PLACE && sheet->moving) {
			qoo_launcher_close(cursor);
			qoo_toplevel_send_to(window, output, row.b);
			qoo_mine_moved(cursor, window);
			return false;
		}
		if (output) {
			bool out = window->output && window->output->home && !output->home;
			int desk = action == ACT_WIN_SEND_SCREEN ? qoo_output_front(output) : row.b;
			qoo_toplevel_send_to(window, output, desk);
			if (out && window->output == output) qoo_banner_moved(cursor, window);
		}
		break;
	case ACT_Q_NAME_SET:
		if (strcmp(row.value, qoo_cursor_called(about)) && !qoo_cursor_set_name(about, row.value)) {
			qoo_notify_show(server, cursor, "That was not done",
				"Somebody else is known by that name.");
		}
		break;
	case ACT_Q_COLOR:
		qoo_cursor_next_color(about);
		break;
	case ACT_Q_OUT:
		if (!qoo_out_do(cursor, who, (enum qoo_out)row.b) && who->entry == QOO_ENTRY_IN &&
				row.b == QOO_OUT_STAY) {
			qoo_notify_show(server, cursor, "That was not done", "They are the only admin.");
		}
		break;
	case ACT_Q_FORGET:
		qoo_text_copy(sheet->forget, sizeof(sheet->forget), who->name);
		sheet->scroll = 0;
		keep = true;
		break;
	case ACT_Q_FORGET_CONFIRM:
		if (!strcmp(sheet->forget, who->name)) {
			qoo_person_forget(who);
		}
		break;
	case ACT_Q_PAUSE:
		if (grant && grant->paused == row.check) {
			qoo_grant_set_paused(server, grant, !row.check);
		}
		break;
	case ACT_Q_SCREEN:
		if (grant) {
			qoo_grant_next_fence(server, grant);
		}
		break;
	case ACT_Q_LEVEL:
		if (level) { // (there is nothing for it to follow from)
			qoo_person_level(who, level);
		}
		break;
	case ACT_Q_ADMIN:
		if (who->admin == row.check) {
			qoo_person_admin(who, !row.check);
		}
		break;
	case ACT_Q_DESK:
		if (output && !who->admin) {
			const char *why = qoo_share_desktop(cursor, output, row.b, who, level);
			if (why) qoo_notify_show(server, cursor, "That was not done", why);
		}
		break;
	case ACT_Q_ONLY:
		if (output && about) {
			qoo_grant_keep_only(about, output, row.b);
		}
		break;
	case ACT_Q_END:
		if (grant) {
			qoo_grant_end_by(cursor, grant);
		}
		break;
	case ACT_Q_ENTER:
		if (who->entry != QOO_ENTRY_IN) {
			qoo_person_enter(who, QOO_ENTRY_IN);
		}
		break;

	case ACT_LEND:
	case ACT_LEND_BACK:
	case ACT_LEND_TASK:
	case ACT_LEND_MAY:
	case ACT_LEND_DESKTOP:
	case ACT_LEND_SCREEN:
	case ACT_LEND_APART:
	case ACT_LEND_NAME:
	case ACT_LEND_KEEP:
	case ACT_INSTALL_URL:
	case ACT_INSTALL_REMOVE:
	case ACT_INSTALL_LEND:
	case ACT_LEND_GO:
	case ACT_INSTALL_DRAFT:
	case ACT_INSTALL_ADD:
	case ACT_INSTALL_FIND:
	case ACT_INSTALL_SUGGEST:
		if (!sheet_run_lend(sheet, action, &row)) return false;
		break;
	case ACT_KEEP_SHARING:
	case ACT_END_SHARING:
		if (action == ACT_END_SHARING) qoo_joining_press(launcher, true, true);
		else launcher->ending_sharing = false;
		break;
	case ACT_SET_MOD:
	case ACT_SET_SHORTCUTS:
	case ACT_SET_LOCK:
	case ACT_SET_SLEEP:
	case ACT_SET_FULLSCREEN:
	case ACT_SET_KEY:
	case ACT_SET_REOPEN:
	case ACT_SET_TO:
	case ACT_SET_WORD:
	case ACT_SET_TERMINAL:
	case ACT_SET_BACKDROP:
	case ACT_SET_PICTURE:
	case ACT_SET_FLAG:
	case ACT_ABOUT:
		sheet_run_setting(sheet, action, &row);
		break;
	case ACT_SCREEN_SIZES:
	case ACT_SCREEN_BACK:
	case ACT_SCREEN_SIZE:
	case ACT_SCREEN_TYPED:
	case ACT_SCREEN_SCALE:
	case ACT_SCREEN_TURN:
	case ACT_SCREEN_RATE:
	case ACT_SCREEN_ON:
	case ACT_SCREEN_KEEP:
		sheet_run_screen(sheet, action, &row);
		break;
	case ACT_INPUT_BACK:
	case ACT_INPUT_OPEN:
	case ACT_MOUSE_SET:
	case ACT_MOUSE_FORGET:
	case ACT_KEYS_ADD:
	case ACT_KEYS_REMOVE:
	case ACT_KEYS_USE:
	case ACT_KEYS_SET:
	case ACT_KEYS_TYPED:
	case ACT_LAYOUT_NEXT:
		sheet_run_input(sheet, action, &row);
		break;
	default:
		break;
	}

	if (cursor->launcher != launcher) {
		return false; // (doing it put this away: its desktop went, say)
	}
	sheet->switching = false;
	if (!keep) {
		qoo_launcher_close(cursor);
		return false;
	}
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(cursor);
		return false;
	}
	if (action == ACT_Q_FORGET) {
		sheet->selected = 0; // Cancel
	} else if (action == ACT_SET_TO && launcher->ending_sharing) {
		int w, h;
		sheet_layout(launcher, &w, &h);
		sheet_show(launcher, sheet->selected); // Keep sharing, even on a short screen
	}
	if (action >= ACT_SCREEN_SIZES && action <= ACT_SCREEN_KEEP) {
		sheet_screen_ran(launcher, action, &row);
	} else if (action >= ACT_INPUT_BACK && action <= ACT_LAYOUT_NEXT) {
		sheet_input_ran(launcher, action, &row);
	}
	qoo_sheet_render(launcher);
	return true;
}
