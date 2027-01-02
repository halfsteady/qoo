/*
 * Sheets: the right-click menus, the one-line questions and the settings
 * page. A sheet is a column of rows drawn by qoo itself and shown in the
 * place a cursor's launcher goes, so like the launcher it belongs to one
 * cursor: that cursor's keys go to it, and nobody else can use it.
 */
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon.h>

#include "sheet.h"
#include "sound.h"

const char *const sheet_page_ids[PAGE_COUNT] = {"general", "appearance",
	"screens", "input", "desktops", "windows", "qooers", "about"};
const char *const sheet_page_names[PAGE_COUNT] = {"General", "Appearance",
	"Screens", "Mouse and keyboard", "Desktops", "Windows", "Qooers", "About"};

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
	qoo_text_copy(row->value, sizeof(row->value), value);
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
		row->kind == ROW_SNAP || row->kind == ROW_CHOICE || row->kind == ROW_SLIDER) &&
		(!row->disabled || row->notice); // (one that leads nowhere can still be put away)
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
		if (launcher->ending_sharing && !strcmp(keep, "joining")) strcpy(keep, "cancel");
	} else {
		ok = sheet_build_menu(sheet, cursor);
	}
	if (sheet->page != PAGE_INPUT || strcmp(sheet->inner, "trying")) {
		sheet_trying_end(sheet); // (left in one way or another: it listens no more)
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
		sheet->cw, sheet->ch, sheet->touch, sheet->page_y};
	bool list = sheet->kind == SHEET_MENU && (sheet->menu == MENU_WINDOWS ||
		sheet->menu == MENU_DESKTOPS || sheet->menu == MENU_HOMES || sheet->menu == MENU_RUNNING);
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
			memset(row.title, 0, sizeof(row.title));
			memset(row.app, 0, sizeof(row.app));
			if (sheet->menu == MENU_RUNNING || sheet->menu == MENU_WINDOWS) {
				memset(row.value, 0, sizeof(row.value));
			}
		} else if (sheet->kind == SHEET_MENU && sheet->menu == MENU_SOUND) {
			/* (Louder, or the next song: a press is for the same thing.) */
			memset(row.label, 0, sizeof(row.label));
			memset(row.value, 0, sizeof(row.value));
			row.percent = 0;
		}
		does = mixed(does, &row, sizeof(row));
	}
	return does;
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
	if (row->action == ACT_SCREEN_TYPED) { // (Enter says that the size is all there)
		qoo_text_copy(sheet->typed, sizeof(sheet->typed), row->value);
		sheet->no_size = row->dirty = false;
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

static bool sheet_key(struct qoo_launcher *launcher, xkb_keysym_t sym,
		const char *text) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = sheet->selected >= 0 && sheet->selected < sheet->nrows ?
		&sheet->rows[sheet->selected] : NULL;
	bool field = row && row->kind == ROW_FIELD;
	struct qoo_field *edit = &launcher->field;
	/* Right at the end goes to Remove. Only Enter there takes something away.
	 * Return to the text on Left, Escape or when typing resumes. */
	if (field && row->tail_action && !row->plain_tail) {
		bool end = !edit->id[0] || (edit->caret == edit->anchor && edit->caret == (int)strlen(row->value));
		if ((sym == XKB_KEY_Right && end && !(launcher->mods &
				(WLR_MODIFIER_SHIFT | WLR_MODIFIER_CTRL | WLR_MODIFIER_ALT | WLR_MODIFIER_LOGO))) ||
				(row->cell == 0 &&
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
		if (qoo_field_find(launcher, sheet->find, sizeof(sheet->find), field, sym, text)) {
			if (edit->changed) return sheet_find_homes(launcher);
			sheet->selected = 0;
			sheet_show(launcher, 0);
			qoo_sheet_render(launcher);
			return true;
		}
	}
	if (sheet->places && (sym == XKB_KEY_Escape || sym == XKB_KEY_Left)) {
		return sheet_run(launcher, ACT_PLACES, &sheet->rows[0]);
	}
	if (sheet->permissions) {
		if (sym == XKB_KEY_Escape || sym == XKB_KEY_Left) {
			return sheet_permissions_run(launcher, NULL);
		}
		if (sym == XKB_KEY_Right) {
			return true;
		}
	}
	if (sheet->sizes[0] && (sym == XKB_KEY_Escape || (sym == XKB_KEY_Left && !field))) {
		return sheet_run(launcher, ACT_SCREEN_BACK, &sheet->rows[0]);
	}
	if (sheet->inner[0]) {
		if (field && (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter)) { // (the first of them)
			return !sheet->find[0] || sheet->nrows < 4 || sheet->rows[3].action != ACT_KEYS_ADD ||
				sheet->rows[3].disabled || sheet_run(launcher, ACT_KEYS_ADD, &sheet->rows[3]);
		} else if (sheet_inputs_key(launcher, field, sym, text)) {
			return true;
		} else if (sym == XKB_KEY_Escape || (sym == XKB_KEY_Left && !field &&
				(!row || row->kind != ROW_CHOICE))) {
			return sheet_run(launcher, ACT_INPUT_BACK, &sheet->rows[0]);
		}
	}
	if (field && qoo_field_key(launcher, row->id, row->value, sizeof(row->value), sym, text)) {
		row->cell = -1;
		row->dirty |= edit->changed;
		sheet_show(launcher, sheet->selected);
		qoo_sheet_render(launcher);
		return true;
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
		} else if (row && row->kind == ROW_SLIDER) {
			return sheet_run(launcher, sym == XKB_KEY_Right ? ACT_SOUND_MORE : ACT_SOUND_LESS, row);
		} else if (row && row->kind == ROW_SNAP) {
			row->b = ((row->b < 0 ? 0 : row->b) +
				(sym == XKB_KEY_Right ? 1 : sheet_snaps(row) - 1)) % sheet_snaps(row);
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
	default:
		if (!field && text && text[0] == ' ' && row && !qoo_sheet_settles(launcher->cursor)) {
			return sheet_run(launcher, row->action, row);
		}
		return true;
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
	case XKB_KEY_Left:
	case XKB_KEY_Right:
		return sheet->selected >= 0 && sheet->selected < sheet->nrows &&
			(sheet->rows[sheet->selected].kind == ROW_SLIDER ||
				sheet->rows[sheet->selected].kind == ROW_FIELD);
	case XKB_KEY_KP_Enter:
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
	if (!sheet->own_touch || !row->cross) {
		box.y -= 6;
		box.height += 12;
	}
	return row->tail_action && wlr_box_contains_point(&box, x - sheet->cx,
		y - sheet->cy + sheet->scroll - row->y);
}

static int snap_cell_at(struct qoo_sheet *sheet, struct sheet_row *row, double x,
		double y) {
	for (int cell = 0; cell < sheet_snaps(row); cell++) {
		struct wlr_box b = sheet_snap_cell_box(sheet, row, cell);
		double rx = x - sheet->cx, ry = y - sheet->cy + sheet->scroll - row->y;
		if (rx >= b.x - 2 && rx < b.x + b.width + 3 && ry >= b.y - 4 &&
				ry < b.y + b.height + 3) {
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

/* Is it at the bar of that slider, or near enough? (Its ends are easy to miss.) */
static bool slider_at(struct qoo_sheet *sheet, struct sheet_row *row, double x) {
	struct wlr_box box = sheet_slider_box(sheet, row);
	x -= sheet->cx;
	return row->kind == ROW_SLIDER && x >= box.x - SLIDER_END && x < box.x + box.width + SLIDER_END;
}

static bool slider_set(struct qoo_launcher *launcher, struct sheet_row *row, double x) {
	struct wlr_box box = sheet_slider_box(launcher->sheet, row);
	double at = (x - launcher->sheet->cx - box.x) / box.width;
	row->percent = (int)round(100 * (at < 0 ? 0 : at > 1 ? 1 : at));
	return sheet_run(launcher, ACT_SOUND_LEVEL, row);
}

/* The pointer moves with the button held. If it `begins` to, along a slider, that goes with
 * it until the button is let go of; if not, false: then what is in the sheet moves. */
bool qoo_sheet_slide(struct qoo_launcher *launcher, double lx, double ly, bool begins) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (begins) {
		double px = launcher->cursor->press_x, py = launcher->cursor->press_y;
		int index = fabs(lx - px) < fabs(ly - py) ? -1 :
			sheet_row_at(launcher, px - launcher->x, py - launcher->y);
		sheet->sliding[0] = '\0';
		if (index >= 0 && sheet->rows[index].kind == ROW_FIELD &&
				!tail_at(sheet, &sheet->rows[index], px - launcher->x, py - launcher->y)) {
			struct qoo_cursor *cursor = launcher->cursor;
			qoo_sheet_click(launcher, px, py);
			if (cursor->launcher != launcher) return true;
			if (qoo_field_point(launcher, px, py, false)) {
				launcher->field.dragging = true;
				qoo_field_point(launcher, lx, ly, true);
				qoo_sheet_render(launcher);
				return true;
			}
			index = -1; // (the rows may be new ones)
		}
		if (index >= 0 && slider_at(sheet, &sheet->rows[index], px - launcher->x)) {
			snprintf(sheet->sliding, sizeof(sheet->sliding), "%s", sheet->rows[index].id);
			sheet->selected = index;
		}
	}
	for (int i = 0; i < sheet->nrows && sheet->sliding[0]; i++) {
		if (!strcmp(sheet->rows[i].id, sheet->sliding)) {
			if (!slider_set(launcher, &sheet->rows[i], lx - launcher->x)) {
				return true; // (it has closed)
			}
			break;
		}
	}
	return sheet->sliding[0];
}

/* The wheel over a slider moves it, unless there is more of the sheet to come to. */
bool qoo_sheet_wheel(struct qoo_launcher *launcher, int steps) {
	struct qoo_sheet *sheet = launcher->sheet;
	double x, y;
	qoo_cursor_glass(launcher->cursor, &x, &y);
	int index = sheet_row_at(launcher, x - launcher->x, y - launcher->y);
	if (index < 0 || sheet->rows[index].kind != ROW_SLIDER || sheet->content_h > sheet->ch) {
		return false;
	}
	struct sheet_row row = sheet->rows[index];
	for (int i = 0; i < abs(steps); i++) {
		if (!sheet_run(launcher, steps < 0 ? ACT_SOUND_MORE : ACT_SOUND_LESS, &row)) break;
	}
	return true;
}

static const char *selected_id(const struct qoo_sheet *sheet) {
	return sheet->selected >= 0 && sheet->selected < sheet->nrows ?
		sheet->rows[sheet->selected].id : "";
}

bool qoo_sheet_key(struct qoo_launcher *launcher, xkb_keysym_t sym,
		const char *text) {
	struct qoo_sheet *sheet = launcher->sheet;
	char was[sizeof(sheet->rows[0].id)];
	snprintf(was, sizeof(was), "%s", selected_id(sheet));
	if (!sheet_key(launcher, sym, text)) {
		return false;
	}
	if (strcmp(was, selected_id(sheet))) {
		sheet->picked_by = qoo_hand(launcher->cursor);
	}
	return true;
}

void qoo_sheet_click(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_cursor *cursor = launcher->cursor;
	double x = lx - launcher->x, y = ly - launcher->y;
	/* What was being typed is kept first. That can take a row away or bring one, and the
	 * click is for the row that was there as they clicked. */
	int index = sheet_row_at(launcher, x, y), top = 0;
	char id[sizeof(launcher->sheet->rows[0].id)] = "";
	if (index >= 0) {
		snprintf(id, sizeof(id), "%s", launcher->sheet->rows[index].id);
		top = launcher->sheet->rows[index].y - launcher->sheet->scroll;
	}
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
	index = sheet_row_at(launcher, x, y);
	if (strcmp(id, index >= 0 ? sheet->rows[index].id : "")) {
		for (index = id[0] ? sheet->nrows - 1 : -1; index >= 0; index--) {
			if (!strcmp(sheet->rows[index].id, id)) {
				y += sheet->rows[index].y - sheet->scroll - top;
				break;
			}
		}
	}
	if (index < 0 || !sheet_row_selectable(&sheet->rows[index])) {
		return;
	}
	struct sheet_row *row = &sheet->rows[index];
	sheet->selected = index;
	sheet->picked_by = 0;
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
		if (sheet->kind == SHEET_SETTINGS) sheet_show(launcher, index);
		if (row->cell >= 0 || (row->levels == LEVELS_OWN && !row->nchoices)) {
			sheet_run(launcher, row->action, row);
		} else if (sheet->kind == SHEET_SETTINGS) {
			qoo_sheet_render(launcher); // the label was tapped
		}
	} else if (row->kind == ROW_SLIDER) {
		if (slider_at(sheet, row, x)) {
			slider_set(launcher, row, x);
		} else if (x < sheet->cx + sheet_slider_box(sheet, row).x) {
			sheet_run(launcher, row->action, row); // (the picture before it)
		}
	} else if (row->kind == ROW_FIELD) {
		sheet_show(launcher, index);
		qoo_sheet_render(launcher); // typing goes here now
		if (qoo_field_point(launcher, lx, launcher->y + y, false)) qoo_sheet_render(launcher);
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
	/* (Nor does a message that has been answered, under a pointer that is still there, take
	 * the keys from the one that is next.) */
	bool still = lx == sheet->px && ly == sheet->py;
	sheet->px = lx;
	sheet->py = ly;
	if (index >= 0 && (!sheet_row_selectable(&sheet->rows[index]) ||
			(still && sheet->rows[index].disabled))) {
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
		sheet->picked_by = changed ? 0 : sheet->picked_by;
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
		sheet->menu == MENU_WINDOWS || sheet->menu == MENU_HOMES || sheet->menu == MENU_RUNNING);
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
	if (sheet->kind == SHEET_MENU && sheet->menu == MENU_SITE) {
		return sheet->launcher->cursor == reader; // (they typed that, as anything in Apps)
	}
	if (sheet->trying) {
		return sheet->launcher->cursor == reader; // (what they press is not for an admin either)
	}
	if (sheet->kind == SHEET_PROMPT || sheet->kind == SHEET_SETTINGS ||
			(sheet->kind == SHEET_MENU && (sheet->menu == MENU_BACK ||
			sheet->menu == MENU_HOMES || sheet->menu == MENU_QOOER ||
			sheet->menu == MENU_RUNNING || sheet->menu == MENU_SOUND))) {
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
	if (!list && (sheet->kind != SHEET_MENU || (sheet->menu != MENU_WINDOW &&
			sheet->menu != MENU_FORCE))) {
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
	} else if (sheet->menu == MENU_FORCE) {
		struct qoo_toplevel *window = qoo_toplevel_by_id(launcher->cursor->server, sheet->window);
		there = window && window->mapped && !qoo_responds(window);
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
			sheet->menu == MENU_HOMES || sheet->menu == MENU_ZOOM || sheet->menu == MENU_BACK ||
			sheet->menu == MENU_RUNNING || sheet->menu == MENU_SOUND || sheet->menu == MENU_SITE) {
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

/* A card comes up in the middle, or a little above it. */
static void card_show(struct qoo_sheet *sheet) {
	struct qoo_launcher *launcher = sheet->launcher;
	int width, height;
	sheet_layout(launcher, &width, &height);
	sheet->ax = launcher->area.x + (launcher->area.width - width) / 2;
	sheet->ay = launcher->area.y + (launcher->area.height - height) * 2 / 5;
	qoo_sheet_render(launcher);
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
	if (sheet_foot_height(launcher->sheet)) {
		card_show(launcher->sheet); // (in the middle again)
	} else {
		qoo_sheet_render(launcher);
	}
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
	if (sheet->kind == SHEET_SETTINGS) {
		sheet_screens_left(sheet->launcher->cursor);
		qoo_starters_free(sheet->starters, sheet->nstarters);
		sheet_trying_end(sheet);
	}
	if (sheet->timer) {
		wl_event_source_remove(sheet->timer);
	}
	free(sheet->back);
	free(sheet);
}

bool qoo_settings_shown(struct qoo_cursor *cursor) {
	return cursor->launcher && cursor->launcher->sheet &&
		cursor->launcher->sheet->kind == SHEET_SETTINGS;
}

/* The settings page keeps up with what changes under it, and so does what is running. */
static int sheet_handle_timer(void *data) {
	struct qoo_sheet *sheet = data;
	wl_event_source_timer_update(sheet->timer, sheet->kind == SHEET_MENU ? 2000 : 1500);
	sheet_catch_up(sheet);
	return 0;
}

/* Where the rows were before they were made again. */
struct rows_were {
	int n, at;   // how many, and the one to go by
	bool picked; // that is the one they were at, and not only the first in sight
	struct {
		char id[sizeof(((struct sheet_row *)0)->id)];
		int y;
	} row[SHEET_MAX_ROWS];
};

static void rows_note(const struct qoo_sheet *sheet, struct rows_were *were) {
	struct qoo_launcher *launcher = sheet->launcher;
	/* The row they are at: where the pointer is, also if it can do nothing yet, or where
	 * the keys have gone since. */
	int at = sheet_row_at(launcher, sheet->px - launcher->x, sheet->py - launcher->y);
	if (at < 0 || (sheet->picked_by && sheet->selected >= 0)) {
		at = sheet->selected;
	}
	were->n = sheet->nrows;
	were->at = -1;
	for (int i = 0; i < sheet->nrows; i++) {
		const struct sheet_row *row = &sheet->rows[i];
		snprintf(were->row[i].id, sizeof(were->row[i].id), "%s", row->id);
		were->row[i].y = row->y;
		bool seen = !row->foot && row->y + row->h > sheet->scroll &&
			row->y < sheet->scroll + sheet->ch;
		if (seen && (were->at < 0 || i == at)) {
			were->at = i;
		}
	}
	were->picked = at >= 0 && were->at == at;
}

static int row_called(const struct qoo_sheet *sheet, const char *id) {
	int i = id[0] ? sheet->nrows - 1 : -1;
	while (i >= 0 && strcmp(sheet->rows[i].id, id)) {
		i--;
	}
	return i;
}

/* If something above what they look at has gone, that stays where it is: nobody has moved it.
 * (What is new is to be seen, so it may push the rest down.) Another row may be in the place
 * of the one they were at. Then the ones before it tell where that is. */
static void rows_hold(struct qoo_sheet *sheet, const struct rows_were *were) {
	int now = -1, i = were->at;
	for (; were->picked && i >= 0 && (now = row_called(sheet, were->row[i].id)) < 0; i--);
	if (now < 0) {
		for (i = were->at; i >= 0 && i < were->n &&
			(now = row_called(sheet, were->row[i].id)) < 0; i++);
	}
	if (now >= 0 && sheet->rows[now].y < were->row[i].y) {
		sheet->scroll = MAX(0, sheet->scroll - (were->row[i].y - sheet->rows[now].y));
	}
}

void sheet_catch_up(struct qoo_sheet *sheet) {
	struct qoo_launcher *launcher = sheet->launcher;
	bool typing = sheet->selected >= 0 && sheet->selected < sheet->nrows &&
		sheet->rows[sheet->selected].dirty;
	if (!typing) {
		static struct rows_were were;
		int hover = sheet->hover, selected = sheet->selected, page_h = sheet->content_h;
		int scroll = sheet->scroll;
		uint64_t drawn = sheet->drawn;
		rows_note(sheet, &were);
		sheet_rebuild(launcher);
		sheet->hover = hover < sheet->nrows ? hover : -1;
		int width, height;
		sheet_layout(launcher, &width, &height);
		if (sheet->drawn != drawn) {
			sheet->scroll = scroll; // (the layout may have taken it to the end of the page)
			rows_hold(sheet, &were);
			sheet_layout(launcher, &width, &height);
		}
		if (sheet->drawn != drawn || sheet->selected != selected || sheet->scroll != scroll ||
				sheet->content_h != page_h || width != launcher->width ||
				height != launcher->height) {
			qoo_sheet_render(launcher);
		}
	}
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
	if (sheet_is_lent(cursor)) {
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

/* It hangs from its button in the bar, or beside the notifications that are up there: those
 * have priority in drawing and hit testing. */
static void hang(struct qoo_sheet *sheet, struct qoo_cursor *cursor, int x, int y) {
	sheet->ax = x;
	sheet->ay = y;
	if ((cursor->visits || (!cursor->glass && !qoo_cursor_view(cursor))) &&
			qoo_notify_up(cursor->server, qoo_cursor_output(cursor))) {
		struct wlr_box area = sheet->launcher->area;
		int right = area.x + area.width - TOAST_WIDTH - 24 - MENU_WIDE;
		if (right >= area.x + 8) {
			if (x > right) sheet->ax = right;
		} else {
			sheet->ay = area.y + area.height - 1;
		}
	}
}

void qoo_menu_notices(struct qoo_cursor *cursor, int x, int y) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_NOTICES;
		sheet->news = qoo_notices_opened(cursor);
		hang(sheet, cursor, x, y);
		sheet_finish(cursor, sheet);
	}
}

/* What is running here, for whoever asks. How the machine is doing is looked at only for as
 * long as this is open: first when there is something to compare with, and then seldom. */
void qoo_menu_running(struct qoo_cursor *cursor, int x, int y) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_RUNNING;
		hang(sheet, cursor, x, y);
		sheet->timer = wl_event_loop_add_timer(cursor->server->loop, sheet_handle_timer, sheet);
		if (sheet->timer) wl_event_source_timer_update(sheet->timer, 700);
		sheet_finish(cursor, sheet);
	}
}

/* How loud it is, where it comes out and what is playing. (Not for who may not say: a
 * program with a lent cursor, or somebody who does not hear it.) */
void qoo_menu_sound(struct qoo_cursor *cursor, int x, int y) {
	struct qoo_sheet *sheet = qoo_sound_may(cursor) ? sheet_open(cursor, SHEET_MENU) : NULL;
	if (sheet) {
		sheet->menu = MENU_SOUND;
		hang(sheet, cursor, x, y);
		qoo_pulse_try();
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

/* Its app is not responding, and they want it gone: wait for it, or force it to quit? The
 * keys start from the first of these. False: there is nothing to ask. */
bool qoo_menu_force(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (qoo_responds(toplevel) || sheet_is_lent(cursor) || (cursor->guest && !cursor->own) ||
			cursor->server->locked) {
		return false;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (!sheet) {
		return false;
	}
	sheet->menu = MENU_FORCE;
	sheet->window = toplevel->id;
	sheet->since = qoo_now_msec();
	if (!sheet_rebuild(sheet->launcher)) {
		qoo_launcher_close(cursor);
		return false;
	}
	sheet->selected = sheet->nrows - 1;
	qoo_sheet_render(sheet->launcher);
	return true;
}

void qoo_menu_move_out(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	window_menu(cursor, toplevel, true);
}

void qoo_menu_qooer(struct qoo_cursor *cursor, struct qoo_person *about) {
	if (sheet_is_lent(cursor)) {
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
static void quit_menu(struct qoo_cursor *cursor, const char *chosen) {
	struct qoo_server *server = cursor->server;
	if (server->locked || sheet_is_lent(cursor) || !qoo_cursor_admin(cursor)) {
		return;
	}
	qoo_power_look(server);
	/* The launcher offers Restart even at an empty desk. The shortcut
	 * still quits directly if there is nothing to lose. */
	bool more = server->can_restart || qoo_power_can(server, QOO_POWER_OFF) ||
		qoo_power_can(server, QOO_REBOOT);
	if (sheet_open_windows(server) == 0 && !(more && cursor->launcher)) {
		qoo_exit_begin(server, cursor, QOO_EXIT_QUIT, false);
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_QUIT;
		if (!sheet_rebuild(sheet->launcher)) {
			return;
		}
		/* Enter does what was asked for, Quit or another, and never more than that. */
		for (int i = 0; i < sheet->nrows; i++) {
			if (!strcmp(sheet->rows[i].id, chosen) || !strcmp(sheet->rows[i].id, "stay")) {
				sheet->selected = i;
				break;
			}
		}
		qoo_sheet_render(sheet->launcher);
	}
}

void qoo_menu_quit(struct qoo_cursor *cursor) {
	quit_menu(cursor, "quit");
}

void qoo_menu_power(struct qoo_cursor *cursor, enum qoo_power what) {
	if (cursor->launcher && qoo_power_can(cursor->server, what)) { // (which has it ask first)
		quit_menu(cursor, what == QOO_REBOOT ? "reboot" : "shut-down");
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

/* Enter is for the last of its buttons. */
static void card_answer(struct qoo_sheet *sheet) {
	sheet->selected = sheet->nrows - 1;
	sheet->rows[sheet->selected].cell = sheet->rows[sheet->selected].nchoices - 1;
}

/* How to make an app of the site whose address is typed in Apps, in the place of that. */
void qoo_menu_site(struct qoo_cursor *cursor) {
	char typed[sizeof(cursor->launcher->query)];
	strcpy(typed, cursor->launcher->query);
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (!sheet) {
		return;
	}
	struct qoo_launcher *launcher = sheet->launcher;
	sheet->menu = MENU_SITE;
	strcpy(launcher->query, typed);
	qoo_launcher_load_apps(launcher);
	qoo_site_address(typed, launcher->url, sizeof(launcher->url));
	launcher->browser = qoo_site_browser(launcher->apps);
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(cursor);
		return;
	}
	card_answer(sheet);
	card_show(sheet);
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
		card_answer(sheet);
	}
	card_show(sheet);
}

/* It has only just come up, by itself or under a second click: a press now was meant for
 * something else. */
bool qoo_sheet_settles(struct qoo_cursor *cursor) {
	struct qoo_sheet *sheet = cursor->launcher ? cursor->launcher->sheet : NULL;
	return sheet && sheet->kind == SHEET_MENU && (sheet->menu == MENU_FORCE ||
		(sheet->menu == MENU_BACK && sheet->returned)) &&
		qoo_now_msec() - sheet->since < BACK_SETTLE_MS;
}

void qoo_menu_panel(struct qoo_cursor *cursor, struct qoo_output *output) {
	if (sheet_is_lent(cursor)) {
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
	if (sheet_is_lent(cursor)) {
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
		"field", "snap", "choice", "meters", "slider"};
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
		/* (Any program may ask. What somebody presses is not for it, but in a test.) */
		bool untold = row->untold && !getenv("QOO_TEST_LOCAL_INPUT");
		fprintf(out, "%s{\"kind\":\"%s\",\"id\":", i ? "," : "", rows[row->kind]);
		qoo_json_string(out, row->id);
		if (row->kind == ROW_FIELD) qoo_field_describe(launcher, out, row->id);
		fputs(",\"label\":", out);
		qoo_json_string(out, untold ? "" : row->notice ? sheet_notice_label(sheet, row) :
			sheet_label(row));
		if (row->title[0]) {
			fputs(",\"title\":", out);
			qoo_json_string(out, row->title);
		}
		fputs(",\"value\":", out);
		if (row->levels == LEVELS_OWN && !row->nchoices) {
			char value[sizeof(row->hint) + sizeof(row->value) + 8];
			snprintf(value, sizeof(value), "%s%s%s", row->hint, row->value[0] ?
				"  ·  " : "", row->value);
			qoo_json_string(out, value);
		} else {
			qoo_json_string(out, untold ? "" : sheet_choice_note(sheet, row));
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
		if (row->kind == ROW_SLIDER) {
			struct wlr_box box = sheet_slider_box(sheet, row);
			fprintf(out, ",\"percent\":%d,\"off\":%s,\"track\":{\"x\":%d,\"y\":%d,"
				"\"width\":%d,\"height\":%d}", row->percent, row->off ? "true" : "false",
				launcher->x + sheet->cx + box.x, launcher->y + y + box.y, box.width, box.height);
		}
		if (row->notice) {
			fprintf(out, ",\"new\":%s", row->fresh ? "true" : "false");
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
			for (int cell = 0; cell < sheet_snaps(row); cell++) {
				struct wlr_box b = sheet_snap_cell_box(sheet, row, cell);
				fprintf(out, "%s{\"tile\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
					"\"height\":%d}", cell ? "," : "",
					qoo_tile_name(sheet_snap(row, cell)), launcher->x + sheet->cx + b.x,
					launcher->y + y + b.y, b.width, b.height);
			}
			fputc(']', out);
		}
		fputc('}', out);
	}
	fputs("]}", out);
}
