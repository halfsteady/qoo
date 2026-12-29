/*
 * Sheets: the right-click menus, the one-line questions and the settings
 * page. A sheet is a column of rows drawn by qoo itself and shown in the
 * place a cursor's launcher goes, so like the launcher it belongs to one
 * cursor: that cursor's keys go to it, and nobody else can use it.
 */
#include <linux/input-event-codes.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon.h>

#include "sheet.h"

const char *const sheet_page_ids[PAGE_COUNT] = {"general", "appearance",
	"desktops", "windows", "qooers", "about"};

static uint64_t mixed(uint64_t sum, const void *of, size_t size) { // (FNV-1a)
	const unsigned char *bytes = of;
	for (size_t i = 0; i < size; i++) {
		sum = (sum ^ bytes[i]) * 0x100000001b3u;
	}
	return sum;
}

/* ---- rows --------------------------------------------------------------- */

struct sheet_row *sheet_add_row(struct qoo_sheet *sheet, enum row_kind kind,
		const char *id, const char *label) {
	static struct sheet_row spare;
	struct sheet_row *row = sheet->nrows < SHEET_MAX_ROWS ?
		&sheet->rows[sheet->nrows++] : &spare;
	memset(row, 0, sizeof(*row));
	row->kind = kind;
	row->check = -1;
	row->pick = row->cell = -1;
	snprintf(row->id, sizeof(row->id), "%s", id ? id : "");
	snprintf(row->label, sizeof(row->label), "%s", label ? label : "");
	return row;
}

struct sheet_row *sheet_add_item(struct qoo_sheet *sheet, const char *id,
		const char *label, int action) {
	struct sheet_row *row = sheet_add_row(sheet, ROW_ITEM, id, label);
	row->action = action;
	return row;
}

struct sheet_row *sheet_add_field(struct qoo_sheet *sheet, const char *id,
		const char *label, const char *value, const char *hint, int action) {
	struct sheet_row *row = sheet_add_row(sheet, ROW_FIELD, id, label);
	snprintf(row->value, sizeof(row->value), "%s", value ? value : "");
	snprintf(row->hint, sizeof(row->hint), "%s", hint ? hint : "");
	row->action = action;
	return row;
}

struct sheet_row *sheet_add_choice(struct qoo_sheet *sheet, const char *id,
		const char *label, int action, const char *const *words) {
	struct sheet_row *row = sheet_add_row(sheet, ROW_CHOICE, id, label);
	row->action = action;
	row->stay = true;
	while (row->nchoices < CHOICES && words[row->nchoices]) {
		snprintf(row->choice[row->nchoices], sizeof(row->choice[0]), "%s",
			words[row->nchoices]);
		row->nchoices++;
	}
	return row;
}

void sheet_add_header(struct qoo_sheet *sheet, const char *label) {
	sheet_add_row(sheet, ROW_HEADER, "", label);
}

void sheet_add_text(struct qoo_sheet *sheet, const char *label) {
	sheet_add_row(sheet, ROW_TEXT, "", label);
}

void sheet_add_sep(struct qoo_sheet *sheet) {
	if (sheet->nrows > 0 && sheet->rows[sheet->nrows - 1].kind != ROW_SEP) {
		sheet_add_row(sheet, ROW_SEP, "", "");
	}
}

bool sheet_row_selectable(const struct sheet_row *row) {
	return (row->kind == ROW_ITEM || row->kind == ROW_FIELD ||
		row->kind == ROW_SNAP || row->kind == ROW_CHOICE) && !row->disabled;
}

/* Make the rows again from how things are now. False: what it was about
 * has gone. */
bool sheet_rebuild(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	if (sheet->kind == SHEET_PROMPT) {
		return true; // (its rows were made once, by whoever asked)
	}
	char keep[48] = "";
	if (sheet->selected >= 0 && sheet->selected < sheet->nrows) {
		snprintf(keep, sizeof(keep), "%s", sheet->rows[sheet->selected].id);
	}
	int cell = keep[0] ? sheet->rows[sheet->selected].cell : -1;
	sheet->nrows = 0;
	sheet->drafted = sheet->drafted && sheet->lend; // (left: nothing came of it)
	bool ok = true;
	if (sheet->kind == SHEET_SETTINGS) {
		sheet_build_settings(sheet, cursor);
	} else {
		ok = sheet_build_menu(sheet, cursor);
	}
	if (sheet->permissions) {
		sheet_permission_list(sheet, cursor);
	}
	sheet->drawn = mixed(0xcbf29ce484222325u, sheet->rows,
		(size_t)sheet->nrows * sizeof(sheet->rows[0]));
	for (int i = 0; i < sheet->nback; i++) { // (and the pictures of the desktops)
		const struct qoo_back *b = &sheet->back[i];
		sheet->drawn = mixed(sheet->drawn, &b->box, sizeof(b->box));
		sheet->drawn = mixed(sheet->drawn, &b->screen, sizeof(b->screen));
		sheet->drawn = mixed(sheet->drawn, &b->plane, sizeof(b->plane));
	}
	sheet->selected = -1;
	sheet->hover = -1;
	for (int i = 0; i < sheet->nrows && keep[0]; i++) {
		if (!strcmp(sheet->rows[i].id, keep) && sheet_row_selectable(&sheet->rows[i])) {
			sheet->selected = i;
			sheet->rows[i].cell = cell; // (what the pointer or the keys are at)
		}
	}
	return ok;
}

/* Stands for what a click in it does: what the rows are that are in sight, and where.
 * (In a list of windows or desktops it is that window or desktop, whatever it is
 * called at the moment.) */
uint64_t qoo_sheet_does(const struct qoo_sheet *sheet) {
	static struct sheet_row row;
	const int at[] = {sheet->kind, sheet->menu, sheet->page, sheet->cx, sheet->cy,
		sheet->cw, sheet->ch};
	bool list = sheet->kind == SHEET_MENU && (sheet->menu == MENU_WINDOWS ||
		sheet->menu == MENU_DESKTOPS || sheet->menu == MENU_HOMES);
	uint64_t does = mixed(0xcbf29ce484222325u, at, sizeof(at));
	for (int i = 0; i < sheet->nrows; i++) {
		row = sheet->rows[i];
		row.y -= sheet->scroll;
		if (row.y + row.h <= 0 || row.y >= sheet->ch) {
			continue;
		}
		row.cell = -1; // (where the pointer is)
		if (list) {
			memset(row.label, 0, sizeof(row.label));
			memset(row.app, 0, sizeof(row.app));
		}
		does = mixed(does, &row, sizeof(row));
	}
	return does;
}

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

/* Do what a row is for. Returns false if the sheet is gone as a result. */
bool sheet_run(struct qoo_launcher *launcher, int action,
		const struct sheet_row *from) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_server *server = cursor->server;
	struct sheet_row row = *from; // (the rows are about to be made again)
	if (sheet->forget[0] && action == ACT_NONE) return sheet_cancel_forget(launcher);
	if (action == ACT_CLEAR_FIND) {
		sheet->find[0] = '\0';
		return sheet_find_homes(launcher);
	}
	if (action == ACT_NOTICES) {
		qoo_menu_notices(cursor, sheet->ax, sheet->ay);
		return false;
	}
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
			action != ACT_BACK_ONE && action != ACT_WIDGET_ADD && action != ACT_NONE) {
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
	case ACT_BACK_ONE: {
		struct qoo_back one = sheet->back[row.back - 1];
		qoo_reopen_one(cursor, &one); // (which has the bar, and this, follow)
		return cursor->launcher == launcher;
	}
	case ACT_RESTART:
	case ACT_QUIT:
		if (server->locked || !admin || sheet_is_lent(server, cursor) ||
				(action == ACT_RESTART && !server->can_restart)) {
			return false;
		}
		server->restart = action == ACT_RESTART;
		qoo_launcher_close(cursor);
		wl_display_terminate(server->display);
		return false;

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
					"all of it.", sheet_mod_name(server), sheet_mod_name(server));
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
		if (row.b >= 0 && row.b < SNAP_CELLS) {
			qoo_toplevel_set_tile(window, window->tile == snap_cells[row.b] ?
				QOO_TILE_NONE : snap_cells[row.b]);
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
		wlr_xdg_toplevel_send_close(window->xdg_toplevel);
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
	case ACT_WIN_SEND_PLACE:
		if (output && sheet->moving) {
			qoo_launcher_close(cursor);
			qoo_toplevel_send_to(window, output, row.b);
			qoo_mine_moved(cursor, window);
			return false;
		}
		if (output) {
			qoo_toplevel_send_to(window, output, row.b);
		}
		break;
	case ACT_WIN_SEND_SCREEN:
		if (output) {
			qoo_toplevel_send_to_output(window, output);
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
	case ACT_Q_REMOVE:
		if (about && sheet_qooer_removable(server, cursor, about)) {
			uint32_t seat = who->seat;
			qoo_cursor_destroy(about);
			qoo_person_removed(server, seat);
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
		if (grant && grant->own_cursor) {
			/* Any screen, then each screen in turn. */
			struct qoo_output *next = NULL, *each;
			bool after = about->fence == NULL;
			wl_list_for_each(each, &server->outputs, link) {
				if (after) {
					next = each;
					break;
				}
				after = each == about->fence;
			}
			qoo_grant_set_fence(server, grant, next);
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
			/* "Only that desktop" means no other screen's either. */
			if (!qoo_desktop_keep_to(about, output, row.b)) {
				break;
			} else if (grant && grant->own_cursor && row.b >= 0 && !about->fence) {
				qoo_grant_set_fence(server, grant, output);
				grant->fence_kept = about->fence != NULL;
			} else if (grant && row.b < 0 && grant->fence_kept) {
				qoo_grant_set_fence(server, grant, NULL);
			}
		}
		break;
	case ACT_Q_END:
		if (grant) {
			qoo_grant_end_by(cursor, grant);
		} else {
			qoo_audience_close(server, qoo_audience_of(who));
		}
		break;
	case ACT_Q_ENTER:
		if ((who->entry == QOO_ENTRY_IN) == row.check) {
			qoo_person_enter(who, row.check ? QOO_ENTRY_OUT : QOO_ENTRY_IN);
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
	case ACT_SET_MOD:
	case ACT_SET_LOCK:
	case ACT_SET_SLEEP:
	case ACT_SET_FULLSCREEN:
	case ACT_SET_KEY:
	case ACT_SET_REOPEN:
	case ACT_SET_TO:
	case ACT_SET_BACKDROP:
	case ACT_SET_PICTURE:
	case ACT_SET_FLAG:
	case ACT_EARLIER:
		sheet_run_setting(sheet, action, &row);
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
	}
	qoo_sheet_render(launcher);
	return true;
}

/* What was typed into a field takes effect when it is left. */
static bool sheet_commit(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (sheet->selected < 0 || sheet->selected >= sheet->nrows) {
		return true;
	}
	struct sheet_row *row = &sheet->rows[sheet->selected];
	if (row->kind == ROW_FIELD) row->cell = -1; // Tab or a click leaves Remove behind
	if (row->kind != ROW_FIELD || !row->dirty || sheet->kind == SHEET_PROMPT) {
		return true;
	}
	row->dirty = false;
	return sheet_run(launcher, row->action, row);
}

void sheet_show(struct qoo_launcher *launcher, int index) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (index < 0 || index >= sheet->nrows) {
		return;
	}
	struct sheet_row *row = &sheet->rows[index];
	if (row->action == ACT_LEND_GO && index > 0) {
		int top = sheet->rows[index - 1].y;
		if (row->y + row->h - top <= sheet->ch && sheet->scroll > top) {
			sheet->scroll = top;
		}
	}
	int high = sheet->ch - sheet_foot_height(sheet);
	if (row->foot) {
		return;
	} else if (row->y < sheet->scroll) {
		sheet->scroll = row->y;
	} else if (row->y + row->h > sheet->scroll + high) {
		sheet->scroll = row->y + row->h - high;
	}
}

static void sheet_step(struct qoo_launcher *launcher, int by) {
	struct qoo_sheet *sheet = launcher->sheet;
	int index = sheet->selected;
	for (int tries = 0; tries < sheet->nrows; tries++) {
		index += by;
		if (index < 0) index = sheet->nrows - 1;
		if (index >= sheet->nrows) index = 0;
		if (sheet_row_selectable(&sheet->rows[index])) {
			sheet->selected = index;
			if (sheet->rows[index].kind == ROW_SNAP && sheet->rows[index].b < 0) {
				sheet->rows[index].b = 0;
			}
			if (sheet->rows[index].foot && sheet->rows[index].cell < 0) {
				sheet->rows[index].cell = sheet->rows[index].nchoices - 1;
			}
			sheet_show(launcher, index);
			return;
		}
	}
}

static void sheet_scroll(struct qoo_launcher *launcher, int pixels, bool keys);

bool qoo_sheet_key(struct qoo_launcher *launcher, xkb_keysym_t sym,
		const char *text) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = sheet->selected >= 0 && sheet->selected < sheet->nrows ?
		&sheet->rows[sheet->selected] : NULL;
	bool field = row && row->kind == ROW_FIELD;
	size_t len = field ? strlen(row->value) : 0;
	/* Right goes to Remove. Only Enter there takes something away.
	 * Return to the text on Left, Escape or when typing resumes. */
	if (field && row->tail_action && !row->plain_tail) {
		if (sym == XKB_KEY_Right || (row->cell == 0 &&
				(sym == XKB_KEY_Left || sym == XKB_KEY_Escape))) {
			row->cell = sym == XKB_KEY_Right ? 0 : -1;
			sheet_show(launcher, sheet->selected);
			qoo_sheet_render(launcher);
			return true;
		}
		if (row->cell == 0 && (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter)) {
			row->cell = -1; // another field may take this one's place
			return sheet_run(launcher, row->tail_action, row);
		}
		if (sym == XKB_KEY_BackSpace || (text && (unsigned char)text[0] >= 0x20 &&
				text[0] != 0x7f)) row->cell = -1;
	}
	if (sheet->menu == MENU_HOMES && sheet->nrows && sheet->rows[0].kind == ROW_FIELD) {
		if (field && (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter)) {
			return sheet->nrows < 2 || sheet->rows[1].action != ACT_DESK_GO ||
				sheet_run(launcher, ACT_DESK_GO, &sheet->rows[1]);
		}
		if (qoo_find_key(sheet->find, sizeof(sheet->find), field, sym, text)) {
			return sheet_find_homes(launcher);
		}
	}
	if (sheet->permissions) {
		if (sym == XKB_KEY_Escape || sym == XKB_KEY_Left) {
			return sheet_permissions_run(launcher, NULL);
		}
		if (sym == XKB_KEY_Right) {
			return true;
		}
	}
	switch (sym) {
	case XKB_KEY_Escape:
		if (sheet->forget[0]) return sheet_cancel_forget(launcher);
		qoo_launcher_close(launcher->cursor);
		return false;
	case XKB_KEY_Return:
	case XKB_KEY_KP_Enter:
		if (!row || qoo_sheet_settles(launcher->cursor)) {
			return true;
		}
		row->dirty = false;
		return sheet_run(launcher, row->kind == ROW_CHOICE && row->tail_action &&
			row->cell == row->nchoices ? row->tail_action : row->action, row);
	case XKB_KEY_Down:
	case XKB_KEY_Tab:
	case XKB_KEY_Up:
	case XKB_KEY_ISO_Left_Tab:
		if (!sheet_commit(launcher)) {
			return false;
		}
		sheet_step(launcher, sym == XKB_KEY_Down || sym == XKB_KEY_Tab ? 1 : -1);
		break;
	case XKB_KEY_Left:
	case XKB_KEY_Right:
		if (row && row->levels == LEVELS_OWN && !row->nchoices) {
			row->cell = row->tail_action && sym == XKB_KEY_Right ? 0 : -1;
		} else if (row && row->kind == ROW_SNAP) {
			row->b = ((row->b < 0 ? 0 : row->b) +
				(sym == XKB_KEY_Right ? 1 : SNAP_CELLS - 1)) % SNAP_CELLS;
		} else if (row && row->kind == ROW_CHOICE && (row->nchoices > 0 ||
				(row->tail_action && (sym == XKB_KEY_Right || row->cell == 0)))) {
			/* (Past the last of them is the small button.) */
			int by = sym == XKB_KEY_Right ? 1 : -1;
			int cell = (row->cell >= 0 ? row->cell : row->nchoices ? row->pick : -1) + by;
			while (cell >= 0 && cell < row->nchoices && (row->not & (1u << cell))) {
				cell += by;
			}
			if ((cell >= 0 || !row->nchoices) && cell < row->nchoices + (row->tail_action != 0)) {
				row->cell = cell;
			}
		} else if (row && sheet->kind == SHEET_MENU && row->plain_tail && row->tail_action &&
				sym == XKB_KEY_Right) {
			return sheet_run(launcher, row->tail_action, row); // (what is beside it)
		} else if (sheet->kind == SHEET_SETTINGS && !field) {
			int page = sheet->page;
			do {
				page = (page + (sym == XKB_KEY_Right ? 1 : PAGE_COUNT - 1)) % PAGE_COUNT;
			} while (!sheet_page_for(launcher->cursor, page));
			sheet_set_page(launcher, page);
			return true;
		}
		break;
	case XKB_KEY_Page_Down:
	case XKB_KEY_Page_Up:
		if (!sheet_commit(launcher)) return false;
		sheet_scroll(launcher, (sym == XKB_KEY_Page_Down ? 6 : -6) * ITEM_H, true);
		return true;
	case XKB_KEY_Delete:
		/* In a text field Delete is never a request to remove the row. */
		if (row && row->tail_action && !row->plain_tail && !field) {
			return sheet_run(launcher, row->tail_action, row);
		}
		return true;
	case XKB_KEY_BackSpace:
		if (!field) {
			return true;
		}
		while (len > 0 && ((unsigned char)row->value[len - 1] & 0xc0) == 0x80) {
			len--; // step back over a multi-byte character
		}
		if (len > 0) {
			len--;
		}
		row->value[len] = '\0';
		row->dirty = true;
		break;
	default:
		if (!text || !text[0] || (unsigned char)text[0] < 0x20 || text[0] == 0x7f) {
			return true;
		}
		if (!field) {
			if (text[0] == ' ' && row && !qoo_sheet_settles(launcher->cursor)) {
				return sheet_run(launcher, row->action, row);
			}
			return true;
		}
		if (len + strlen(text) < sizeof(row->value)) {
			strcat(row->value, text);
			row->dirty = true;
		}
		break;
	}
	qoo_sheet_render(launcher);
	return true;
}

/* Whether holding this key down should do it again: moving about and
 * typing, yes; switching something or taking it away, once. */
bool qoo_sheet_repeats(struct qoo_launcher *launcher, xkb_keysym_t sym) {
	struct qoo_sheet *sheet = launcher->sheet;
	switch (sym) {
	case XKB_KEY_Up:
	case XKB_KEY_Down:
	case XKB_KEY_Tab:
	case XKB_KEY_ISO_Left_Tab:
	case XKB_KEY_Page_Up:
	case XKB_KEY_Page_Down:
		return true;
	case XKB_KEY_Delete:
	case XKB_KEY_KP_Enter:
	case XKB_KEY_Left:
	case XKB_KEY_Right:
		return false;
	default:
		return sheet->selected >= 0 && sheet->selected < sheet->nrows &&
			sheet->rows[sheet->selected].kind == ROW_FIELD;
	}
}

/* The row under a point of the sheet, or -1. */
static int sheet_row_at(struct qoo_launcher *launcher, double x, double y) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (x < sheet->cx || x >= sheet->cx + sheet->cw || y < sheet->cy ||
			y >= sheet->cy + sheet->ch) {
		return -1;
	}
	int at = (int)y - sheet->cy + sheet->scroll;
	if (sheet_foot_height(sheet) && at >= sheet->rows[sheet->nrows - 1].y) {
		return sheet->nrows - 1;
	}
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		if (at >= row->y && at < row->y + row->h) {
			return i;
		}
	}
	return -1;
}

static int sheet_page_at(struct qoo_sheet *sheet, double x, double y) {
	for (int p = 0; sheet->kind == SHEET_SETTINGS && p < PAGE_COUNT; p++) {
		struct wlr_box box;
		if (sheet_page_box(sheet, p, &box) && wlr_box_contains_point(&box, x, y)) {
			return p;
		}
	}
	return -1;
}

/* Is it on the small button of that row? */
static bool tail_at(struct qoo_sheet *sheet, struct sheet_row *row, double x, double y) {
	struct wlr_box box;
	sheet_tail_box(sheet, row, &box);
	box.y -= 6;
	box.height += 12;
	return row->tail_action && wlr_box_contains_point(&box, x - sheet->cx,
		y - sheet->cy + sheet->scroll - row->y);
}

static int snap_cell_at(struct qoo_sheet *sheet, struct sheet_row *row, double x,
		double y) {
	for (int cell = 0; cell < SNAP_CELLS; cell++) {
		struct wlr_box b = sheet_snap_cell_box(sheet, cell);
		double rx = x - sheet->cx, ry = y - sheet->cy + sheet->scroll - row->y;
		if (rx >= b.x - 2 && rx < b.x + b.width + 3 && ry >= b.y - 4 &&
				ry < b.y + b.height + 4) {
			return cell;
		}
	}
	return -1;
}

static int choice_at(struct qoo_sheet *sheet, struct sheet_row *row, double x,
		double y) {
	for (int cell = 0; cell < row->nchoices; cell++) {
		struct wlr_box box;
		sheet_choice_box(sheet, row, cell, &box);
		box.y -= 5; // (a little more to hit than there is to see)
		box.height += 10;
		if (wlr_box_contains_point(&box, x - sheet->cx,
				y - sheet->cy + sheet->scroll - row->y)) {
			return cell;
		}
	}
	return -1;
}

void qoo_sheet_click(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_cursor *cursor = launcher->cursor;
	double x = lx - launcher->x, y = ly - launcher->y;
	/* What was being typed is kept first; the rows may then be new ones. */
	if (!sheet_commit(launcher)) {
		return;
	}
	if (cursor->launcher != launcher || !launcher->sheet) {
		return;
	}
	struct qoo_sheet *sheet = launcher->sheet;
	if (sheet->kind == SHEET_SETTINGS && y < 44 && x > launcher->width - 90) {
		qoo_launcher_close(cursor);
		return;
	}
	int page = sheet_page_at(sheet, x, y);
	if (page >= 0) {
		sheet_set_page(launcher, page);
		return;
	}
	int index = sheet_row_at(launcher, x, y);
	if (index < 0 || !sheet_row_selectable(&sheet->rows[index])) {
		return;
	}
	struct sheet_row *row = &sheet->rows[index];
	sheet->selected = index;
	if (row->tail_action == ACT_Q_MORE || tail_at(sheet, row, x, y)) {
		sheet_run(launcher, row->tail_action, row);
	} else if (row->kind == ROW_SNAP) {
		int cell = snap_cell_at(sheet, row, x, y);
		if (cell >= 0) {
			row->b = cell;
			sheet_run(launcher, row->action, row);
		}
	} else if (row->kind == ROW_CHOICE) {
		row->cell = choice_at(sheet, row, x, y);
		if (row->cell >= 0 || (row->levels == LEVELS_OWN && !row->nchoices)) {
			sheet_run(launcher, row->action, row);
		}
	} else if (row->kind == ROW_FIELD) {
		qoo_sheet_render(launcher); // typing goes here now
	} else {
		sheet_run(launcher, row->action, row);
	}
}

/* Only the two ordinary choices in lists opened by the drag. In particular
 * a tail, "New desktop" and the other menu commands are never picked. */
struct qoo_output *qoo_sheet_drag_at(struct qoo_launcher *launcher, double lx, double ly,
		uint32_t *window, int *desktop) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (!sheet || !launcher->drag_list || sheet->kind != SHEET_MENU) return NULL;
	double x = lx - launcher->x, y = ly - launcher->y;
	int at = sheet_row_at(launcher, x, y);
	if (at < 0) return NULL;
	struct sheet_row *row = &sheet->rows[at];
	if (!sheet_row_selectable(row) || tail_at(sheet, row, x, y)) return NULL;
	if (sheet->menu == MENU_WINDOWS && row->action == ACT_LIST_WINDOW) {
		*window = row->window;
	} else if (sheet->menu == MENU_DESKTOPS && row->action == ACT_DESK_GO) {
		*desktop = row->b;
		return sheet_screen_of(launcher->cursor->server, row->ref);
	} else {
		return NULL;
	}
	return sheet_hangs_from(sheet, launcher->cursor->server, launcher->cursor);
}

void qoo_sheet_motion(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_sheet *sheet = launcher->sheet;
	/* A permission change checks what is now under every pointer.
	 * This one has not moved. Leave the keys on the switch. */
	if (sheet->switching) {
		return;
	}
	double x = lx - launcher->x, y = ly - launcher->y;
	int index = sheet_row_at(launcher, x, y);
	if (index >= 0 && !sheet_row_selectable(&sheet->rows[index])) {
		index = -1;
	}
	/* The pointer picks the row, except while a box is being typed in. */
	bool typing = sheet->selected >= 0 &&
		sheet->rows[sheet->selected].kind == ROW_FIELD;
	bool changed = false;
	if (typing || (index >= 0 && sheet->rows[index].kind == ROW_FIELD)) {
		changed = sheet->hover != index;
		sheet->hover = index;
	} else if (index >= 0) {
		changed = sheet->selected != index;
		sheet->selected = index;
		sheet->hover = -1;
		if (sheet->rows[index].kind == ROW_SNAP) {
			int cell = snap_cell_at(sheet, &sheet->rows[index], x, y);
			if (cell >= 0 && cell != sheet->rows[index].b) {
				sheet->rows[index].b = cell;
				changed = true;
			}
		} else if (sheet->rows[index].kind == ROW_CHOICE) {
			int cell = tail_at(sheet, &sheet->rows[index], x, y) ?
				sheet->rows[index].nchoices : choice_at(sheet, &sheet->rows[index], x, y);
			changed = changed || cell != sheet->rows[index].cell;
			sheet->rows[index].cell = cell;
		}
	}
	if (changed) {
		qoo_sheet_render(launcher);
	}
}

/* Keep a keyboard selection on a row the person can see. A wheel
 * scroll in Settings should leave the field being edited alone. */
static void sheet_keep_in_sight(struct qoo_sheet *sheet, bool keys) {
	bool list = sheet->kind == SHEET_MENU && (sheet->menu == MENU_DESKTOPS ||
		sheet->menu == MENU_WINDOWS || sheet->menu == MENU_HOMES);
	int top = sheet->scroll, bottom = top + sheet->ch - sheet_foot_height(sheet), best = -1;
	struct sheet_row *was = sheet->selected >= 0 && sheet->selected < sheet->nrows ?
		&sheet->rows[sheet->selected] : NULL;
	if (was ? was->foot : sheet->kind != SHEET_SETTINGS) return;
	if (!keys && !list) {
		/* Scrolling past a control must not leave Enter ready to toggle
		 * it or remove a desktop. Keep the text they are editing. */
		if (sheet->kind == SHEET_SETTINGS && was && (was->y < top || was->y + was->h > bottom)) {
			was->cell = -1;
			if (was->kind != ROW_FIELD) sheet->selected = -1;
		}
		return;
	}
	int target = was ? was->y : top;
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		if (!row->foot && sheet_row_selectable(row) && row->y >= top &&
				row->y + row->h <= bottom && (best < 0 ||
				abs(row->y - target) < abs(sheet->rows[best].y - target))) {
			best = i;
		}
	}
	if (best != sheet->selected) {
		if (was) was->cell = -1;
		sheet->selected = best;
	}
}

void qoo_sheet_scroll(struct qoo_launcher *launcher, int pixels) {
	sheet_scroll(launcher, pixels, false);
}

static void sheet_scroll(struct qoo_launcher *launcher, int pixels, bool keys) {
	struct qoo_sheet *sheet = launcher->sheet;
	int max = sheet->content_h - sheet->ch;
	int scroll = sheet->scroll + pixels;
	if (scroll > max) scroll = max;
	if (scroll < 0) scroll = 0;
	/* A key can also leave a field or its Remove button at the end of a page. */
	if (scroll != sheet->scroll || keys) {
		sheet->scroll = scroll;
		sheet_keep_in_sight(sheet, keys);
		qoo_sheet_render(launcher);
		/* The pointer has stayed put but it can be on another row. */
		if (launcher->drag_list) {
			double x, y;
			qoo_cursor_glass(launcher->cursor, &x, &y);
			if (x >= launcher->x && x < launcher->x + launcher->width &&
					y >= launcher->y && y < launcher->y + launcher->height) {
				qoo_sheet_motion(launcher, x, y);
				qoo_panel_hover(launcher->cursor);
			}
		}
	}
}

/* Is what it says for `reader` to know? (Not of a window they do not see, or of a
 * desktop that is closed to them, be it the menu of that or a list it is in.) */
bool qoo_sheet_shows(const struct qoo_sheet *sheet, struct qoo_cursor *reader) {
	if (sheet->kind == SHEET_MENU && sheet->menu == MENU_NOTICES) {
		if (!reader || reader != sheet->launcher->cursor || reader->server->locked) {
			return false;
		}
		for (int i = 0; i < sheet->nrows; i++) {
			uint64_t version = sheet->rows[i].notice;
			if (version && !qoo_notice_read(reader, version, NULL)) {
				return false;
			}
		}
		return true;
	}
	if (sheet->kind == SHEET_MENU && sheet->menu == MENU_ZOOM) {
		return sheet_zoom_here(sheet, reader);
	}
	if (sheet->kind == SHEET_PROMPT || sheet->kind == SHEET_SETTINGS ||
			(sheet->kind == SHEET_MENU && (sheet->menu == MENU_BACK ||
			sheet->menu == MENU_HOMES || sheet->menu == MENU_QOOER))) {
		return sheet->launcher->cursor == reader || qoo_cursor_admin(reader);
	}
	if (sheet->kind == SHEET_MENU && sheet->launcher->cursor != reader &&
			(sheet->menu == MENU_DESKTOPS || sheet->menu == MENU_DESKTOP)) {
		struct qoo_output *output = sheet_screen_of(reader->server, sheet->output);
		if (sheet->menu == MENU_DESKTOP) {
			if (!qoo_desktop_named_to(output, sheet->desktop, reader)) {
				return false;
			}
			/* The desktop menu names the widgets, too. */
			for (int i = 0; i < sheet->nrows; i++) {
				uint32_t id = sheet->rows[i].window;
				if (id) {
					struct qoo_toplevel *widget = qoo_toplevel_by_id(reader->server, id);
					if (!widget || !qoo_sees(reader, widget)) {
						return false;
					}
				}
			}
			return true;
		}
		for (int i = 0; i < sheet->nrows; i++) {
			const struct sheet_row *row = &sheet->rows[i];
			if (row->action == ACT_DESK_GO && !qoo_desktop_count_for(sheet_screen_of(reader->server,
					row->ref), row->b,
					sheet->launcher->cursor, reader)) {
				return false;
			}
		}
		return output != NULL;
	}
	bool list = sheet->kind == SHEET_MENU && sheet->menu == MENU_WINDOWS;
	if (!list && (sheet->kind != SHEET_MENU || sheet->menu != MENU_WINDOW)) {
		return true;
	}
	for (int i = 0; i < (list ? sheet->nrows : 1); i++) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(reader->server,
			list ? sheet->rows[i].window : sheet->window);
		if (toplevel && !qoo_sees(reader, toplevel)) {
			return false;
		}
	}
	return true;
}

/* Expiry can change a click into a visit. Count the change even if
 * the row stays enabled, and leave every row where it was. */
static void notices_follow(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *by = launcher->cursor;
	if (sheet->answered && by->focus && by->focus_gen != sheet->answer_focus) {
		qoo_launcher_close(by);
		return;
	}
	bool changed = false;
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		if (!row->notice) {
			continue;
		}
		enum qoo_notice_action press;
		const char *text = qoo_notice_read(by, row->notice, &press);
		if (!text) {
			qoo_launcher_close(by);
			return;
		}
		if (strncmp(text, row->label, 180)) changed = true;
		char when[sizeof(row->value)];
		qoo_notice_time(by, row->notice, when, sizeof(when));
		if (strcmp(when, row->value)) {
			snprintf(row->value, sizeof(row->value), "%s", when);
			changed = true;
		}
		if (press != row->press) {
			row->press = press;
			row->disabled = press != NOTICE_CLICK && press != NOTICE_VISIT;
			if (row->disabled && sheet->selected == i) sheet->selected = -1;
			if (row->disabled && sheet->hover == i) sheet->hover = -1;
			changed = true;
		}
	}
	if (changed) {
		qoo_sheet_render(launcher);
	}
}

void qoo_notices_changed(struct qoo_server *server) {
	struct qoo_cursor *by;
	wl_list_for_each(by, &server->cursors, link) {
		struct qoo_sheet *sheet = by->launcher ? by->launcher->sheet : NULL;
		if (sheet && sheet->kind == SHEET_MENU && sheet->menu == MENU_NOTICES) {
			notices_follow(by->launcher);
		}
	}
}

/* Things have changed while it is open. A list goes on being of what there is, and
 * a menu closes when what it is about has gone. (It is not made again: nothing is
 * to move under a hand that is about to click on "Close".) */
void qoo_sheet_follow(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	bool there = true;
	if (sheet->kind != SHEET_MENU) {
		return;
	} else if (sheet->menu == MENU_NOTICES) {
		notices_follow(launcher);
		return;
	} else if (sheet->menu == MENU_WINDOW) {
		struct qoo_toplevel *window = qoo_toplevel_by_id(launcher->cursor->server, sheet->window);
		there = window && window->mapped;
	} else if (sheet->menu == MENU_DESKTOP) {
		struct qoo_output *output = sheet_screen_of(launcher->cursor->server, sheet->output);
		struct qoo_person *owner = output ? qoo_home_owner(output) : NULL;
		there = output && sheet->desktop >= 0 && sheet->desktop < output->ndesktops &&
			(!output->home || ((owner ? owner->id : 0) == sheet->home_of &&
			qoo_desktop_open_to(output, sheet->desktop, launcher->cursor)));
	} else if (sheet->menu == MENU_QOOER) {
		/* (Or they are not where it says any more, for whoever reads it.) */
		there = qoo_person_by_id(launcher->cursor->server, sheet->qooer) != NULL;
		for (int i = 0; there && i < sheet->nrows; i++) {
			const struct sheet_row *row = &sheet->rows[i];
			struct qoo_output *output = sheet_screen_of(launcher->cursor->server, row->ref);
			there = row->action != ACT_DESK_GO || !qoo_home_name(row->ref) ||
				(qoo_home_owner(output) && qoo_desktop_open_to(output, row->b, launcher->cursor));
		}
	} else if (sheet->menu == MENU_DESKTOPS || sheet->menu == MENU_WINDOWS ||
			sheet->menu == MENU_HOMES || sheet->menu == MENU_ZOOM || sheet->menu == MENU_BACK) {
		uint64_t drawn = sheet->drawn;
		int selected = sheet->selected, scroll = sheet->scroll;
		there = sheet_rebuild(launcher);
		int width, height;
		sheet_layout(launcher, &width, &height); // (the rows are new, if like the old)
		sheet_show(launcher, sheet->selected); // (it may be further down now)
		if (there && (sheet->drawn != drawn || sheet->selected != selected ||
				sheet->scroll != scroll)) {
			qoo_sheet_render(launcher);
		}
	}
	if (!there) {
		qoo_launcher_close(launcher->cursor);
	}
}

/* The screen it is on has another size: it is put, and laid out, as there is
 * room now. What was typed in it stays. */
void qoo_sheet_refit(struct qoo_launcher *launcher) {
	int width, height;
	launcher->sheet->placed = false;
	sheet_layout(launcher, &width, &height);
	if (launcher->sheet->selected >= 0) {
		sheet_show(launcher, launcher->sheet->selected);
	}
	qoo_sheet_render(launcher);
}

/* Where its cursor was when it was opened. */
void qoo_sheet_opened_at(struct qoo_sheet *sheet, double *x, double *y) {
	*x = sheet->ax;
	*y = sheet->ay;
}

/* Clicked away from: what was being typed on the settings page is kept, as
 * it is on going to another row. (Escape leaves it as it was.) */
void qoo_sheet_leave(struct qoo_cursor *cursor) {
	if (cursor->launcher && cursor->launcher->sheet) {
		sheet_commit(cursor->launcher);
	}
}

void qoo_sheet_free(struct qoo_sheet *sheet) {
	if (sheet->install) {
		sheet_lend_leave(sheet->launcher->cursor->server, sheet);
	}
	if (sheet->timer) {
		wl_event_source_remove(sheet->timer);
	}
	free(sheet->back);
	free(sheet);
}

/* The settings page keeps up with what changes under it. */
static int sheet_handle_timer(void *data) {
	struct qoo_sheet *sheet = data;
	struct qoo_launcher *launcher = sheet->launcher;
	wl_event_source_timer_update(sheet->timer, 1500);
	bool typing = sheet->selected >= 0 && sheet->selected < sheet->nrows &&
		sheet->rows[sheet->selected].dirty;
	if (!typing) {
		int hover = sheet->hover, selected = sheet->selected, page_h = sheet->content_h;
		uint64_t drawn = sheet->drawn;
		sheet_rebuild(launcher);
		sheet->hover = hover < sheet->nrows ? hover : -1;
		int width, height;
		sheet_layout(launcher, &width, &height);
		if (sheet->drawn != drawn || sheet->selected != selected ||
				sheet->content_h != page_h || width != launcher->width ||
				height != launcher->height) {
			qoo_sheet_render(launcher);
		}
	}
	return 0;
}

/* ---- opening ------------------------------------------------------------- */

static struct qoo_sheet *sheet_open(struct qoo_cursor *cursor,
		enum sheet_kind kind) {
	struct qoo_launcher *launcher = qoo_popup_create(cursor);
	if (!launcher) {
		return NULL;
	}
	struct qoo_sheet *sheet = calloc(1, sizeof(*sheet));
	sheet->kind = kind;
	sheet->launcher = launcher;
	sheet->selected = -1;
	sheet->hover = -1;
	double at_x, at_y;
	qoo_cursor_glass(cursor, &at_x, &at_y);
	sheet->ax = (int)at_x;
	sheet->ay = (int)at_y;
	launcher->sheet = sheet;
	return sheet;
}

static void sheet_finish(struct qoo_cursor *cursor, struct qoo_sheet *sheet) {
	if (!sheet_rebuild(sheet->launcher)) {
		qoo_launcher_close(cursor);
		return;
	}
	qoo_sheet_render(sheet->launcher);
}

void sheet_prompt(struct qoo_cursor *cursor, const char *title,
		const char *value, const char *hint, const char *note,
		const struct sheet_row *like) {
	struct sheet_row keep = *like;
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_PROMPT);
	if (!sheet) {
		return;
	}
	snprintf(sheet->title, sizeof(sheet->title), "%s", title);
	struct sheet_row *row = sheet_add_field(sheet, "text", "", value, hint, keep.action);
	row->a = keep.a;
	row->b = keep.b;
	snprintf(row->ref, sizeof(row->ref), "%s", keep.ref);
	sheet_add_text(sheet, note);
	sheet->selected = 0;
	qoo_sheet_render(sheet->launcher);
}

void qoo_menu_desktop(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop) {
	if (sheet_is_lent(cursor->server, cursor)) {
		return; // a lent cursor does not rearrange the desk
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_DESKTOP;
		sheet->desktop = desktop;
		snprintf(sheet->output, sizeof(sheet->output), "%s", output->wlr_output->name);
		sheet_finish(cursor, sheet);
	}
}

void qoo_menu_notices(struct qoo_cursor *cursor, int x, int y) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_NOTICES;
		sheet->ax = x;
		sheet->ay = y;
		if (cursor->visits || (!cursor->glass && !qoo_cursor_view(cursor))) {
			/* Live notifications have priority in drawing and hit testing. */
			struct wlr_box area = sheet->launcher->area;
			int right = area.x + area.width - TOAST_WIDTH - 24 - MENU_WIDTH;
			if (right >= area.x + 8) {
				if (x > right) sheet->ax = right;
			} else {
				sheet->ay = area.y + area.height - 1;
			}
		}
		sheet_finish(cursor, sheet);
	}
}

void qoo_menu_zoom(struct qoo_cursor *cursor, struct qoo_output *output, int x, int y) {
	if (!cursor->own || !output) {
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_ZOOM;
		sheet->ax = x;
		sheet->ay = y;
		sheet->zoom_screen = output->serial;
		sheet->desktop = qoo_cursor_desktop(cursor, NULL);
		snprintf(sheet->output, sizeof(sheet->output), "%s", output->wlr_output->name);
		sheet_finish(cursor, sheet);
	}
}

/* What the bar of a screen has no room for: its desktops, or the windows; or the desktops
 * that others have of their own. It hangs
 * from its button. */
void qoo_menu_list(struct qoo_cursor *cursor, struct qoo_output *output, enum qoo_list list,
		int x, int y) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (!sheet) {
		return;
	}
	sheet->menu = list == QOO_LIST_WINDOWS ? MENU_WINDOWS : list == QOO_LIST_HOMES ? MENU_HOMES :
		MENU_DESKTOPS;
	if (output) { // (a screen of somebody's own may be between two)
		snprintf(sheet->output, sizeof(sheet->output), "%s", output->wlr_output->name);
	}
	sheet->ax = x;
	sheet->ay = y;
	if (!sheet_rebuild(sheet->launcher)) {
		qoo_launcher_close(cursor);
		return;
	}
	if (sheet->here >= 0 && sheet_row_selectable(&sheet->rows[sheet->here])) {
		sheet->selected = sheet->here; // (where the keys start from)
	}
	int width, height;
	sheet_layout(sheet->launcher, &width, &height);
	sheet_show(sheet->launcher, sheet->selected);
	qoo_sheet_render(sheet->launcher);
}

static void window_menu(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel, bool moving) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_WINDOW;
		sheet->moving = moving;
		sheet->window = toplevel->id;
		sheet_finish(cursor, sheet);
	}
}

void qoo_menu_window(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	window_menu(cursor, toplevel, false);
}

void qoo_menu_move_out(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	window_menu(cursor, toplevel, true);
}

void qoo_menu_qooer(struct qoo_cursor *cursor, struct qoo_person *about) {
	if (sheet_is_lent(cursor->server, cursor)) {
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_QOOER;
		sheet->qooer = about->id;
		sheet_finish(cursor, sheet);
	}
}

/* End the session: at once if nothing is open, else after asking. (Enter
 * says yes: it is a second press, and a chosen one.) */
void qoo_menu_quit(struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	if (server->locked || sheet_is_lent(server, cursor) || !qoo_cursor_admin(cursor)) {
		return;
	}
	/* The launcher offers Restart even at an empty desk. The shortcut
	 * still quits directly if there is nothing to lose. */
	if (sheet_open_windows(server) == 0 && !(server->can_restart && cursor->launcher)) {
		wl_display_terminate(server->display);
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_QUIT;
		if (!sheet_rebuild(sheet->launcher)) {
			return;
		}
		sheet->selected = sheet->nrows - 2; // Enter still means Quit
		qoo_sheet_render(sheet->launcher);
	}
}

/* Repaint once when a press can be an answer. The timer belongs to
 * this card and is removed with it even if they dismiss it at once. */
enum { BACK_SETTLE_MS = 500 };
static int back_ready(void *data) {
	struct qoo_sheet *sheet = data;
	qoo_sheet_render(sheet->launcher);
	return 0;
}

/* What was open before qoo restarted: again? If they have just `returned`, nobody asked
 * for this, and no key does anything until they have gone to one of the rows. */
void qoo_menu_back(struct qoo_cursor *cursor, bool returned) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (!sheet) {
		return;
	}
	struct qoo_launcher *launcher = sheet->launcher;
	sheet->menu = MENU_BACK;
	sheet->returned = returned;
	sheet->since = qoo_now_msec();
	qoo_launcher_load_apps(launcher);
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(cursor);
		return;
	}
	if (returned) {
		sheet->timer = wl_event_loop_add_timer(cursor->server->loop, back_ready, sheet);
		if (sheet->timer) wl_event_source_timer_update(sheet->timer, BACK_SETTLE_MS);
	} else { // (Enter in Apps, and Enter again)
		sheet->selected = sheet->nrows - 1;
		sheet->rows[sheet->selected].cell = sheet->rows[sheet->selected].nchoices - 1;
	}
	int width, height;
	sheet_layout(launcher, &width, &height);
	sheet->ax = launcher->area.x + (launcher->area.width - width) / 2;
	sheet->ay = launcher->area.y + (launcher->area.height - height) * 2 / 5;
	qoo_sheet_render(launcher);
}

/* It has only just come up, by itself: a press now was meant for something else. */
bool qoo_sheet_settles(struct qoo_cursor *cursor) {
	struct qoo_sheet *sheet = cursor->launcher ? cursor->launcher->sheet : NULL;
	return sheet && sheet->kind == SHEET_MENU && sheet->menu == MENU_BACK && sheet->returned &&
		qoo_now_msec() - sheet->since < BACK_SETTLE_MS;
}

void qoo_menu_panel(struct qoo_cursor *cursor, struct qoo_output *output) {
	if (sheet_is_lent(cursor->server, cursor)) {
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_PANEL;
		snprintf(sheet->output, sizeof(sheet->output), "%s", output->wlr_output->name);
		sheet_finish(cursor, sheet);
	}
}

void qoo_settings_open(struct qoo_cursor *cursor, const char *page) {
	sheet_open_settings(cursor, page, NULL, 0);
}

/* (With a desktop: that is what it is to be about.) */
void sheet_open_settings(struct qoo_cursor *cursor, const char *page,
		struct qoo_output *output, int desktop) {
	struct qoo_server *server = cursor->server;
	if (sheet_is_lent(server, cursor)) {
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_SETTINGS);
	if (!sheet) {
		return;
	}
	for (int p = 0; p < PAGE_COUNT && page; p++) {
		if (!strcmp(page, sheet_page_ids[p])) {
			sheet->page = p;
		}
	}
	if (page && !strcmp(page, "agents")) { // (which is a step on that of the qooers)
		sheet->page = PAGE_QOOERS;
		sheet->lend = true;
	}
	if (output) {
		snprintf(sheet->output, sizeof(sheet->output), "%s", output->wlr_output->name);
		sheet->desktop = desktop;
	}
	sheet->timer = wl_event_loop_add_timer(server->loop, sheet_handle_timer, sheet);
	wl_event_source_timer_update(sheet->timer, 1500);
	sheet_finish(cursor, sheet);
}

/* ---- for the control socket ---------------------------------------------- */

void qoo_sheet_describe(struct qoo_launcher *launcher, FILE *out) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (sheet->menu == MENU_NOTICES && !qoo_sheet_shows(sheet,
			launcher->cursor->server->ipc_cursor ? launcher->cursor->server->ipc_cursor :
			launcher->cursor)) {
		fputs("null", out);
		return;
	}
	static const char *const kinds[] = {"menu", "prompt", "settings"};
	static const char *const rows[] = {"header", "text", "separator", "item",
		"field", "snap", "choice"};
	fprintf(out, "{\"cursor\":%u,\"kind\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
		"\"height\":%d,\"selected\":%d,\"title\":", launcher->cursor->id,
		kinds[sheet->kind], launcher->x, launcher->y, launcher->width,
		launcher->height, sheet->selected);
	qoo_json_string(out, sheet->title);
	if (sheet->kind == SHEET_SETTINGS) {
		fprintf(out, ",\"page\":\"%s\",\"pages\":[", sheet_page_ids[sheet->page]);
		const char *comma = "";
		for (int p = 0; p < PAGE_COUNT; p++) {
			struct wlr_box box;
			if (sheet_page_box(sheet, p, &box)) {
				fprintf(out, "%s{\"id\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
					"\"height\":%d}", comma, sheet_page_ids[p], launcher->x + box.x,
					launcher->y + box.y, box.width, box.height);
				comma = ",";
			}
		}
		fputc(']', out);
	}
	fputs(",\"rows\":[", out);
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		int y = sheet->cy + row->y - sheet->scroll;
		bool visible = y >= sheet->cy && y + row->h <= sheet->cy + sheet->ch -
			(row->foot ? 0 : sheet_foot_height(sheet));
		fprintf(out, "%s{\"kind\":\"%s\",\"id\":", i ? "," : "", rows[row->kind]);
		qoo_json_string(out, row->id);
		fputs(",\"label\":", out);
		qoo_json_string(out, row->notice ? sheet_notice_label(sheet, row) : row->label);
		fputs(",\"value\":", out);
		if (row->levels == LEVELS_OWN && !row->nchoices) {
			char value[sizeof(row->hint) + sizeof(row->value) + 8];
			snprintf(value, sizeof(value), "%s%s%s", row->hint, row->value[0] ?
				"  ·  " : "", row->value);
			qoo_json_string(out, value);
		} else {
			qoo_json_string(out, sheet_choice_note(sheet, row));
		}
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"visible\":%s,"
			"\"enabled\":%s", launcher->x + sheet->cx, launcher->y + y, sheet->cw,
			row->h, visible ? "true" : "false", row->disabled ? "false" : "true");
		if (row->check >= 0) {
			fprintf(out, ",\"on\":%s", row->check ? "true" : "false");
		}
		if (row->tail[0]) {
			struct wlr_box box;
			sheet_tail_box(sheet, row, &box);
			fprintf(out, ",\"tail\":{\"label\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
				"\"height\":%d,\"at\":%s}", row->tail, launcher->x + sheet->cx + box.x,
				launcher->y + y + box.y, box.width, box.height,
				row->cell == row->nchoices ? "true" : "false");
		}
		if (row->agent) {
			fputs(",\"agent\":true", out);
		}
		if (row->mark) {
			fprintf(out, ",\"on\":%s", row->mark == 2 ? "true" : "false");
		}
		if (row->nchoices > 0) {
			fputs(",\"pick\":", out);
			qoo_json_string(out, row->levels ? row->on || row->level < QOO_SEE ?
				qoo_level_name(row->level) : "" : row->pick < 0 ? "" : row->choice[row->pick]);
			fprintf(out, ",\"said\":%s,\"cells\":[", row->implied ? "false" : "true");
			for (int cell = 0; cell < row->nchoices; cell++) {
				struct wlr_box box;
				sheet_choice_box(sheet, row, cell, &box);
				fprintf(out, "%s{\"name\":", cell ? "," : "");
				qoo_json_string(out, row->levels ? qoo_cans[row->cans[cell]].name :
					row->choice[cell]);
				if (row->levels) {
					fprintf(out, ",\"on\":%s", row->on & (1u << cell) ? "true" : "false");
				}
				fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
					"\"enabled\":%s}", launcher->x + sheet->cx + box.x,
					launcher->y + y + box.y, box.width, box.height,
					row->not & (1u << cell) ? "false" : "true");
			}
			fputc(']', out);
		}
		if (row->kind == ROW_SNAP) {
			fputs(",\"cells\":[", out);
			for (int cell = 0; cell < SNAP_CELLS; cell++) {
				struct wlr_box b = sheet_snap_cell_box(sheet, cell);
				fprintf(out, "%s{\"tile\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
					"\"height\":%d}", cell ? "," : "",
					qoo_tile_name(snap_cells[cell]), launcher->x + sheet->cx + b.x,
					launcher->y + y + b.y, b.width, b.height);
			}
			fputc(']', out);
		}
		fputc('}', out);
	}
	fputs("]}", out);
}
