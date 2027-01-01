/* Measuring and drawing sheets. Input uses the same boxes. */
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "sheet.h"
#include "sound.h"

#define PROMPT_WIDTH 360
#define SETTINGS_W 880
#define SETTINGS_H 640
#define SIDEBAR_W 182
#define SIDEBAR_TWO 248 // where they are in two columns
#define PAD 8
#define TITLE_H 34
#define PAGES_TOP 46 // below the Settings title and Close
#define ITEM_TALL 40 // room for a finger
#define FIELD_H 38   // and whatever else is on one line of a page of Settings
#define LABEL_H 18 // the name of a field, or what is said of somebody, above it
#define SNAP_H 44
#define SNAP_CELL_W 30
#define SNAP_CELL_SMALL 24 // nine in a line
#define SNAP_CELL_H 22
#define SNAP_GAP 4
#define TAIL_W 76
#define CROSS_W 28
#define METERS_H 46
#define NOTICE_ICON 26
#define WINDOW_H 52 // its app, and under that its title
#define WINDOW_ICON 28
#define CHOICE_H 46 // what there is to choose from, beside what it is about
#define CHOICE_TALL 60 // or under it
#define CHOICE_TOUCH 96 // and with what is said of it, where it is likely to be touched
#define CHOICE_CELL_H 24
#define CHOICE_ROOM 316 // for what there is to choose from, where it is beside
#define NARROW 620 // settings that are less wide than this have it all in one column
#define LABEL_ROOM 230 // what something is called needs that much, beside what there is to choose
#define CARD_W 540   // what was open before a restart
#define CARD_TITLE 70
#define SITE_TITLE 52 // (there is only the title)
#define CARD_NARROW 440
#define CARD_ROW 32
#define CARD_FOOT 50
#define BUTTON_GAP 8
#define FONT "Sans 11"
#define FONT_SMALL "Sans 10"
#define FONT_HEAD "Sans Bold 11"
#define FONT_TITLE "Sans Bold 13"

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.60f, 0.63f, 0.69f, 1.0f};
static const float soft_color[4] = {0.79f, 0.81f, 0.86f, 1.0f};
static const float faint_color[4] = {0.42f, 0.45f, 0.50f, 1.0f};
static const float danger_color[4] = {1.00f, 0.50f, 0.47f, 1.0f};

/* The snaps of a window are in one line, or in two where there are more or it is touched. */
static int snap_lines(const struct qoo_sheet *sheet, const struct sheet_row *row) {
	return sheet->touch || row->thirds ? 2 : 1;
}

const char *sheet_notice_label(struct qoo_sheet *sheet, struct sheet_row *row) {
	const char *text = qoo_notice_read(sheet->launcher->cursor, row->notice, NULL);
	return text ? text : "";
}

/* Reserve the right end of the heading for the time. The body
 * has the whole width, including on a phone. */
static int notice_draw(cairo_t *cr, struct qoo_sheet *sheet, struct sheet_row *row,
		double x, double y) {
	const char *text = sheet_notice_label(sheet, row);
	/* Remember the heading to repaint a renamed desktop in the open list. */
	qoo_text_copy(row->label, sizeof(row->label), text);
	const char *body = strchr(text, '\n');
	char head[416];
	if (body) {
		snprintf(head, sizeof(head), "%.*s", (int)(body - text), text);
		text = head;
	}
	if (cr) {
		qoo_notice_icon(cr, sheet->launcher->cursor, row->notice, x, y, NOTICE_ICON);
		if (row->fresh) {
			const float *owner = sheet->launcher->cursor->color;
			cairo_new_path(cr);
			cairo_arc(cr, x + NOTICE_ICON - 1, y + 1, 5.5, 0, 2 * M_PI);
			cairo_set_source_rgb(cr, 0.12, 0.13, 0.16);
			cairo_fill(cr);
			cairo_arc(cr, x + NOTICE_ICON - 1, y + 1, 4, 0, 2 * M_PI);
			cairo_set_source_rgb(cr, owner[0], owner[1], owner[2]);
			cairo_fill(cr);
		}
	}
	x += NOTICE_ICON + 10;
	struct wlr_box tail;
	sheet_tail_box(sheet, row, &tail);
	int w = sheet->cw - 24 - NOTICE_ICON - 10, tw, head_w = tail.x - 4 - 12 - NOTICE_ICON - 10;
	qoo_text_size(FONT_SMALL, row->value, 0, &tw, NULL);
	if (tw > head_w / 2) tw = head_w / 2;
	if (cr && tw) {
		qoo_text_draw(cr, FONT_SMALL, row->value, x + head_w - tw, y + 1, tw, dim_color);
	}
	int h = qoo_text_block(cr, FONT, text, x, y, head_w - tw - 6, 2416, text_color);
	if (body) {
		h += 4;
		h += qoo_text_block(cr, FONT_SMALL, body + 1, x, y + h, w, 2416, dim_color);
	}
	return h > NOTICE_ICON ? h : NOTICE_ICON;
}

static const char *page_label(struct qoo_cursor *cursor, int page) {
	return page == PAGE_QOOERS && !qoo_cursor_admin(cursor) ? "Who is here" : sheet_page_names[page];
}

/* ---- drawing ------------------------------------------------------------- */

static int side_width(const struct qoo_sheet *sheet) {
	return sheet->page_across > 1 ? SIDEBAR_TWO : SIDEBAR_W;
}

/* Where the name of a page is: down the side or, where there is no room for
 * that, in rows across the top. False: it is not there for them. */
static bool page_box(struct qoo_sheet *sheet, int page, struct wlr_box *box) {
	struct qoo_cursor *cursor = sheet->launcher->cursor;
	int n = 0;
	for (int p = 0; p < page; p++) {
		n += sheet_page_for(cursor, p);
	}
	int across = sheet->page_across, h = sheet->page_h;
	int w = sheet->narrow ? sheet->cw / across : (side_width(sheet) - 14) / across;
	*box = (struct wlr_box){(sheet->narrow ? sheet->cx : 10) + n % across * w,
		sheet->page_y + n / across * h, w, h};
	return sheet_page_for(cursor, page);
}

/* Only the part still below the title can be pressed. */
bool sheet_page_box(struct qoo_sheet *sheet, int page, struct wlr_box *box) {
	if (!page_box(sheet, page, box)) return false;
	if (sheet->narrow && box->y < PAGES_TOP) {
		box->height -= PAGES_TOP - box->y;
		box->y = PAGES_TOP;
	}
	return box->height > 0;
}

/* Is what there is to choose from beside what it is about, and not under it? */
static bool beside(const struct qoo_sheet *sheet) {
	return sheet->kind == SHEET_SETTINGS && !sheet->stacked;
}

/* Measure at the font used to draw the label, before any ellipsis. */
static int label_width(const char *font, const char *label) {
	int width;
	qoo_text_size(font, label, 0, &width, NULL);
	return width;
}

/* Give every word its full width and every finger a target, then share
 * what is left. The space needed for "See" must not squeeze "Grey box". */
static void lay_choices(const struct qoo_sheet *sheet, struct sheet_row *row) {
	int width[CHOICES], all = 0, least = sheet->touch ? ITEM_TALL : 0;
	for (int cell = 0; cell < row->nchoices; cell++) {
		int need = label_width(sheet->touch ? FONT_SMALL : "Sans 9", row->choice[cell]) + 8;
		width[cell] = need > least ? need : least;
		all += width[cell];
	}
	int room = beside(sheet) ? CHOICE_ROOM : sheet->cw - 24;
	/* Widen into unused label space, or borrow from the side insets on a phone. */
	int limit = sheet->cw - (beside(sheet) ? LABEL_ROOM + (row->tail[0] ? TAIL_W + 8 : 0) : 8);
	if (all > room && limit > room) room = all < limit ? all : limit;
	/* A monitor scaled down past the smallest phone may not even fit
	 * the touch targets. Divide that much in proportion to their widths. */
	if (room < row->nchoices * least) least = 0;
	int minimum = row->nchoices * least;
	for (int cell = 0, before = 0; cell < row->nchoices; cell++) {
		before += width[cell];
		/* When even that is too small (a long screen name), divide only
		 * what is left after reserving the minimum for each button. */
		int base = (cell + 1) * least;
		row->edge[cell + 1] = all <= room ?
			before + (room - all) * (cell + 1) / row->nchoices :
			base + (room - minimum) * (before - base) / (all - minimum);
	}
}

/* How large a desktop is drawn on the card, before what was open on it. */
static void card_picture(const struct qoo_sheet *sheet, int *width, int *height) {
	bool narrow = sheet->cw < CARD_NARROW;
	*width = narrow ? 104 : 152;
	*height = narrow ? 66 : 92;
}

/* On the card about a site: which it is, with the browser under it, or what there is to do.
 * With cr NULL it only measures. */
static int step_draw(cairo_t *cr, const struct qoo_sheet *sheet, const struct sheet_row *row,
		double x, double y) {
	int w = sheet->cw - 24, h;
	if (!row->value[0]) {
		return qoo_text_said(cr, FONT, row->label, x + 12, y + 6, w,
			row->danger ? danger_color : text_color) + 12;
	}
	qoo_text_size(FONT_HEAD, row->label, 0, NULL, &h);
	if (cr) {
		qoo_site_sign(cr, x + 14, y + 6 + (h - 12) / 2.0, false, text_color);
		qoo_text_name(cr, FONT_HEAD, row->label, x + 38, y + 6, w - 26, text_color);
		qoo_text_draw(cr, FONT_SMALL, row->value, x + 38, y + 8 + h, w - 26, dim_color);
	}
	return 2 * h + 18;
}

/* The buttons of a card: at the right, or as wide as it is where there is little room. */
static void lay_buttons(const struct qoo_sheet *sheet, struct sheet_row *row) {
	int width[CHOICES], all = 0, room = sheet->cw - 16 + BUTTON_GAP;
	for (int cell = 0; cell < row->nchoices; cell++) {
		qoo_text_size("Sans Bold 10", row->choice[cell], 0, &width[cell], NULL);
		width[cell] += BUTTON_GAP + (sheet->cw < CARD_NARROW ? 16 : 32);
		all += width[cell];
	}
	int spare = sheet->cw < CARD_NARROW || all > room ? room - all : 0;
	row->edge[0] = spare ? 0 : room - all;
	for (int cell = 0; cell < row->nchoices; cell++) {
		row->edge[cell + 1] = row->edge[cell] + width[cell] + spare / row->nchoices;
	}
}

/* The buttons of a card stay at the foot of it, whatever is scrolled behind them. */
int sheet_foot_height(const struct qoo_sheet *sheet) {
	return sheet->nrows && sheet->rows[sheet->nrows - 1].foot ? CARD_FOOT : 0;
}

const char *sheet_choice_note(const struct qoo_sheet *sheet, const struct sheet_row *row) {
	return sheet->touch && row->action == ACT_Q_MORE && row->hint[0] ? row->hint : row->value;
}

/* Below the name there is room for its explanation, even when pointing
 * at a choice changes it. The buttons must not move under the pointer. */
static int touch_choice_height(struct qoo_sheet *sheet, struct sheet_row *row) {
	if (beside(sheet) || (row->levels == LEVELS_OWN && !row->nchoices && !row->tail[0])) return 48;
	int room = sheet->cw - 28 - (row->swatch ? 20 : 0) - (row->tail[0] ? TAIL_W - 4 : 0);
	row->label_h = qoo_text_block(NULL, FONT, row->label, 0, 0, room - (row->agent ? 48 : 0), 2, NULL);
	const char *says = sheet_choice_note(sheet, row);
	int note = says[0] ? qoo_text_block(NULL, "Sans 9", says, 0, 0, room, 2, NULL) : 0;
	if (row->not && row->never[0]) {
		int why = qoo_text_block(NULL, "Sans 9", row->never, 0, 0, room, 2, NULL);
		if (why > note) note = why;
	}
	int head = 10 + row->label_h + note;
	if (head < 48 && (!row->nchoices || row->tail[0] || row->levels == LEVELS_OWN)) head = 48;
	return head + (row->nchoices || row->levels == LEVELS_OWN ? 48 : 0);
}

static int item_sides(const struct sheet_row *row) {
	return 24 + (row->swatch ? 20 : 0) + (row->app[0] ? 30 : 0) +
		(row->mark ? 24 : 0) + (row->cross ? CROSS_W : row->tail[0] ? TAIL_W + 4 : 0) +
		(row->check >= 0 ? 44 : 0);
}

static int item_width(const struct sheet_row *row) {
	int name = label_width(FONT, row->label);
	int value = row->value[0] ? label_width(FONT_SMALL, row->value) : 0;
	int both = name + (value ? 12 + value : 0);
	/* The detail at the right gets at most half the room plus 40. */
	return item_sides(row) + (both > 2 * (value - 40) ? both : 2 * (value - 40));
}

/* Is it about the row above it? */
static bool below(const struct sheet_row *row) {
	return !strncmp(row->label, "  ", 2);
}

static int item_height(struct qoo_sheet *sheet, struct sheet_row *row) {
	if (row->action == ACT_LIST_WINDOW) { // (all alike, whatever there is to say of each)
		return WINDOW_H;
	}
	int one = sheet->touch ? ITEM_TALL :
		sheet->kind == SHEET_SETTINGS && !row->one && !below(row) ? FIELD_H : ITEM_H;
	/* (What an agent is doing is all there, if on a line of its own.) */
	bool folds = sheet->touch || sheet->menu == MENU_HOMES || sheet->menu == MENU_DESKTOPS ||
		sheet->places || (sheet->menu == MENU_RUNNING && row->swatch);
	int room = sheet->cw - (sheet->own_touch && row->cross ? ITEM_TALL - CROSS_W : 0);
	if (!folds || item_width(row) <= room) return one;
	row->label_h = qoo_text_block(NULL, FONT, row->label, 0, 0, room - item_sides(row), 2, NULL);
	int h = 12 + row->label_h + (row->value[0] ? 18 : 0);
	return h < one ? one : h;
}

static int field_height(const struct qoo_sheet *sheet) {
	return sheet->touch ? 48 : FIELD_H;
}

void sheet_layout(struct qoo_launcher *launcher, int *width, int *height) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct wlr_box area;
	qoo_cursor_glass_area(cursor, sheet->ax, sheet->ay, &area);
	if (area.width <= 0) {
		area.width = 1280;
		area.height = 720;
	}
	int w, h = 0;
	bool phone = qoo_phone_area(&area);
	sheet->own_touch = qoo_own_touch(cursor);
	sheet->touch = qoo_touch_area(cursor, &area);
	if (sheet->kind == SHEET_SETTINGS) {
		w = area.width - 16 < SETTINGS_W ? area.width - 16 : SETTINGS_W;
		h = area.height - 16 < SETTINGS_H ? area.height - 16 : SETTINGS_H;
		sheet->narrow = w < NARROW;
		int pages = 0;
		for (int p = 0; p < PAGE_COUNT; p++) {
			pages += sheet_page_for(cursor, p);
		}
		sheet->page_h = sheet->touch ? ITEM_TALL : ITEM_H;
		sheet->page_y = sheet->narrow ? PAGES_TOP : 50;
		sheet->page_across = sheet->narrow ? 3 : 1;
		if (sheet->touch && !sheet->narrow && pages * ITEM_TALL > h - 54) {
			/* A phone held sideways: their names need the room of the title too. If a
			 * finger would still not fit on each, they are in two columns. */
			int minimum = sheet->own_touch ? ITEM_TALL : 36;
			sheet->page_across = pages * minimum > h - 12 ? 2 : 1;
			int down = (pages + sheet->page_across - 1) / sheet->page_across;
			sheet->page_y = down * minimum > h - 54 ? 8 : 50;
			sheet->page_h = (h - sheet->page_y - 4) / down;
			if (sheet->page_h > ITEM_TALL) sheet->page_h = ITEM_TALL;
		} else if (sheet->touch && sheet->narrow &&
				h - 66 - (pages + 2) / 3 * ITEM_TALL < CHOICE_TOUCH) {
			/* Leave a choice in sight while the keyboard is up. */
			if (sheet->own_touch) sheet->page_across = 4;
			else sheet->page_h = 36;
		}
		sheet->cx = sheet->narrow ? 6 : side_width(sheet) + 14;
		int lines = (pages + sheet->page_across - 1) / sheet->page_across;
		sheet->cy = sheet->narrow ? PAGES_TOP + lines * sheet->page_h + 8 : 50;
		sheet->cw = w - sheet->cx - 14;
		sheet->stacked = phone || sheet->cw < CHOICE_ROOM + LABEL_ROOM;
		sheet->ch = h - sheet->cy - 12;
	} else {
		w = sheet->kind == SHEET_PROMPT ? PROMPT_WIDTH : sheet->menu == MENU_NOTICES ||
			sheet->menu == MENU_RUNNING || sheet->menu == MENU_SOUND ? MENU_WIDE : MENU_WIDTH;
		for (int i = 0; i < sheet->nrows; i++) {
			if (sheet->rows[i].kind == ROW_CHOICE || sheet->rows[i].app[0] ||
					(sheet->touch && sheet->rows[i].kind == ROW_SNAP)) w = MENU_WIDE;
		}
		/* Fit commands and destinations, even in a window menu without
		 * permission switches. Live titles and notices keep a steady width. */
		if (sheet->menu == MENU_HOMES && sheet->find[0] && launcher->width > w) {
			w = launcher->width;
		}
		if (sheet->kind == SHEET_MENU && sheet->menu != MENU_BACK &&
				sheet->menu != MENU_WINDOWS && sheet->menu != MENU_RUNNING &&
				sheet->menu != MENU_NOTICES && sheet->menu != MENU_SOUND) {
			for (int i = 0; i < sheet->nrows && w < 420; i++) {
				if (sheet->rows[i].kind != ROW_ITEM) continue;
				int need = item_width(&sheet->rows[i]) + 2 * PAD;
				if (need > w) w = need > 420 ? 420 : need;
			}
		}
		if (sheet->touch && sheet->places && w < MENU_WIDE) w = MENU_WIDE;
		w = sheet->menu == MENU_BACK || sheet->menu == MENU_SITE ? CARD_W : w;
		w = w > area.width - 16 ? area.width - 16 : w;
		sheet->cx = PAD;
		sheet->cy = PAD + (sheet->menu == MENU_BACK ? CARD_TITLE : sheet->menu == MENU_SITE ? SITE_TITLE :
			sheet->title[0] && !sheet->places ? TITLE_H : 0);
		sheet->cw = w - 2 * PAD;
	}
	int y = 0;
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		row->y = y;
		row->label_h = 0;
		if (row->notice) {
			if (row->press != NOTICE_GONE || !row->h) {
				row->h = notice_draw(NULL, sheet, row, 0, 0) + 18;
				if (row->h < ITEM_TALL) row->h = ITEM_TALL;
			}
			y += row->h;
			continue;
		}
		if (row->action == ACT_LEND_GO) {
			row->h = 48;
			y += row->h;
			continue;
		}
		if (row->foot) {
			row->h = CARD_FOOT;
			lay_buttons(sheet, row);
			y += row->h;
			continue;
		}
		if (sheet->menu == MENU_BACK && sheet->kind == SHEET_MENU && row->kind != ROW_TEXT) {
			bool last = i + 2 >= sheet->nrows || sheet->rows[i + 1].kind == ROW_TEXT;
			int picture, from = i;
			card_picture(sheet, &picture, &row->h);
			while (from > 0 && sheet->rows[from].kind != ROW_HEADER) {
				from--;
			}
			/* (A desktop is as high as its picture, however little was on it.) */
			int left = sheet->rows[from].y + row->h + 6 - y;
			row->h = row->kind == ROW_HEADER ? 26 :
				row->kind == ROW_ITEM ? sheet->own_touch || area.width < NARROW ? ITEM_TALL : CARD_ROW :
				(left > 4 ? left : 4) + (last ? 5 : 17);
			y += row->h;
			continue;
		}
		switch (row->kind) {
		case ROW_HEADER:
			row->h = i == 0 ? 28 : 40;
			break;
		case ROW_TEXT:
			row->h = sheet->menu == MENU_SITE && row->id[0] ? step_draw(NULL, sheet, row, 0, 0) :
				qoo_text_block(NULL, FONT_SMALL, sheet_label(row), 0, 0,
				sheet->cw - 24, INT_MAX, NULL) + 10;
			break;
		case ROW_SEP:
			row->h = 9;
			break;
		case ROW_METERS:
			row->h = METERS_H;
			break;
		case ROW_SLIDER:
			row->h = sheet->touch ? 48 : ITEM_TALL;
			break;
		case ROW_FIELD:
			row->h = field_height(sheet) + (sheet->stacked && row->label[0] ? LABEL_H : 0);
			break;
		case ROW_SNAP:
			row->h = (sheet->touch ? 48 : SNAP_H) + (snap_lines(sheet, row) - 1) *
				((sheet->touch ? ITEM_TALL : SNAP_CELL_H) + SNAP_GAP);
			break;
		case ROW_CHOICE:
			if (row->levels == LEVELS_OWN) {
				/* Use the available width even in More, which is always a menu.
				 * Leave the choice words in place for the next resize. */
				if ((phone && row->cell > 0) || (!phone && !row->nchoices)) {
					row->cell = -1;
				}
				row->nchoices = phone ? 0 : row->ncans;
			}
			row->h = sheet->touch ? touch_choice_height(sheet, row) :
				beside(sheet) && !row->value[0] && !row->tail[0] ? FIELD_H :
				beside(sheet) || row->nchoices == 0 ? CHOICE_H :
				CHOICE_TALL + (row->tail[0] && row->levels != LEVELS ? LABEL_H : 0);
			lay_choices(sheet, row);
			break;
		default:
			if (row->action == ACT_PERMISSION) {
				int height_needed = qoo_text_block(NULL, FONT_SMALL, row->value, 0, 0,
					sheet->cw - 68, 12, NULL) + 32;
				row->h = height_needed < 52 ? 52 : height_needed;
			} else {
				row->h = item_height(sheet, row);
			}
			break;
		}
		y += row->h;
	}
	/* With a keyboard up even one labelled control may not fit. In that
	 * case the page names scroll with the rows, leaving Close in place. */
	if (sheet->kind == SHEET_SETTINGS && sheet->narrow) {
		for (int i = 0; i < sheet->nrows; i++) {
			struct sheet_row *row = &sheet->rows[i];
			if (row->h <= sheet->ch || !sheet_row_selectable(row)) continue;
			int before = sheet->cy - PAGES_TOP;
			for (int j = 0; j < sheet->nrows; j++) sheet->rows[j].y += before;
			y += before;
			sheet->ch += before;
			sheet->cy = PAGES_TOP;
			break;
		}
	}
	sheet->content_h = y;
	if (sheet->kind != SHEET_SETTINGS) {
		int room = area.height - 16 - sheet->cy - PAD;
		/* The size of the patch covered in another cursor's picture
		 * must say nothing about how many messages there are. */
		if (sheet->menu == MENU_NOTICES) {
			if (room > 360) room = 360;
			launcher->reserved_height = sheet->cy + room + PAD;
		}
		/* End a list between commands on opening. Keep its height stable
		 * while scrolling and enough space for any one row the keys reach. */
		if (y > room && sheet->kind == SHEET_MENU && !sheet_foot_height(sheet) &&
				sheet->menu != MENU_NOTICES) {
			int end = 0, tallest = 0;
			for (int i = 0; i < sheet->nrows; i++) {
				struct sheet_row *row = &sheet->rows[i];
				if (row->h > tallest) tallest = row->h;
				if (row->y + row->h <= room && row->kind != ROW_SEP) end = row->y + row->h;
			}
			if (end >= tallest) room = end;
		}
		sheet->ch = y < room ? y : room;
		h = sheet->cy + sheet->ch + PAD;
	}
	int max_scroll = sheet->content_h - sheet->ch;
	if (sheet->scroll > max_scroll) sheet->scroll = max_scroll;
	if (sheet->scroll < 0) sheet->scroll = 0;
	if (sheet->kind == SHEET_SETTINGS && sheet->cy == PAGES_TOP) sheet->page_y -= sheet->scroll;
	if (sheet_foot_height(sheet)) {
		sheet->rows[sheet->nrows - 1].y = sheet->scroll + sheet->ch - CARD_FOOT;
	}
	*width = w;
	*height = h;
}

/* Where a field's box is within its row, at the bottom of it. */
static void field_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		int *x, int *w) {
	int label_w = row->label[0] && beside(sheet) ? 190 : 0;
	*x = 10 + label_w;
	*w = sheet->cw - *x - (beside(sheet) ? 12 : 10) - (row->tail[0] ? TAIL_W + 8 : 0);
}

/* The bar of a slider within its row: between its picture and what it says. */
struct wlr_box sheet_slider_box(const struct qoo_sheet *sheet, const struct sheet_row *row) {
	int left = sheet->own_touch ? ITEM_TALL + SLIDER_END : 46;
	return (struct wlr_box){left, row->h / 2 - 3, sheet->cw - left - 68, 6};
}

struct wlr_box sheet_snap_cell_box(const struct qoo_sheet *sheet,
		const struct sheet_row *row, int cell) {
	int lines = snap_lines(sheet, row), all = sheet_snaps(row), each = (all + lines - 1) / lines;
	int line = cell / each, count = line < lines - 1 ? each : all - line * each;
	int height = sheet->touch ? ITEM_TALL : SNAP_CELL_H;
	int width = sheet->touch ? (sheet->cw - (each - 1) * SNAP_GAP) / each :
		lines > 1 ? SNAP_CELL_W : SNAP_CELL_SMALL;
	int total = count * width + (count - 1) * SNAP_GAP;
	return (struct wlr_box){(sheet->cw - total) / 2 + cell % each * (width + SNAP_GAP),
		(sheet->touch ? 4 : (SNAP_H - SNAP_CELL_H) / 2) + line * (height + SNAP_GAP),
		width, height};
}

/* Where one of the things to choose from is within its row: at the right, or in
 * a menu, which is narrow, across it and under the name. */
void sheet_choice_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		int cell, struct wlr_box *box) {
	if (row->foot) {
		int inset = sheet->own_touch ? 5 : 6;
		*box = (struct wlr_box){8 + row->edge[cell], inset,
			row->edge[cell + 1] - row->edge[cell] - BUTTON_GAP, CARD_FOOT - 2 * inset};
		return;
	}
	bool wide = beside(sheet);
	int free_w = sheet->cw - row->edge[row->nchoices];
	int left = wide ? free_w - 12 - (row->tail[0] ? TAIL_W + 8 : 0) : free_w / 2;
	int h = sheet->touch ? ITEM_TALL : CHOICE_CELL_H;
	*box = (struct wlr_box){left + row->edge[cell], wide ? (row->h - h) / 2 :
		row->h - h - (sheet->touch ? 4 : 7), row->edge[cell + 1] - row->edge[cell], h};
}

/* And the small button at the end of it. */
void sheet_tail_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		struct wlr_box *box) {
	if (row->cross) { // (a finger needs more of it than there is to see)
		int size = sheet->touch ? ITEM_TALL : CROSS_W;
		int h = sheet->own_touch ? ITEM_TALL : CROSS_W;
		*box = (struct wlr_box){sheet->cw - 4 - size, row->notice ? 22 - h / 2 : (row->h - h) / 2,
			size, h};
		return;
	}
	int h = row->kind == ROW_CHOICE ? 26 : FIELD_H - 12;
	int y = row->kind == ROW_FIELD ? row->h - FIELD_H + 6 : beside(sheet) ||
		row->nchoices == 0 ? (row->h - h) / 2 : 5;
	if (sheet->touch) {
		h = ITEM_TALL;
		y = row->kind == ROW_FIELD ? row->h - h - 4 :
			row->kind == ROW_CHOICE ? 4 : (row->h - h) / 2;
	}
	int w = TAIL_W;
	if (row->levels == LEVELS && !sheet->touch) {
		h = 21;
		y = beside(sheet) ? (row->h - h) / 2 : 5;
		w = TAIL_W - 24;
	}
	*box = (struct wlr_box){sheet->cw - 8 - w - (row->levels == LEVELS || beside(sheet) ? 4 : 0), y, w, h};
}

/* "agent", small, after a name. */
static double draw_tag(cairo_t *cr, double x, double middle, const float *color) {
	int tw, th;
	qoo_text_size("Sans 8", "agent", 0, &tw, &th);
	qoo_rounded_rect(cr, x, middle - th / 2.0 - 1, tw + 10, th + 2, (th + 2) / 2.0);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], 0.26);
	cairo_fill(cr);
	qoo_text_draw(cr, "Sans 8", "agent", x + 5, middle - th / 2.0, tw + 2, text_color);
	return tw + 10;
}

static void draw_tail(cairo_t *cr, const struct sheet_row *row, double x, double y,
		int w, int h, bool at) {
	int tw, th;
	bool more = row->tail_action == ACT_Q_MORE && h == ITEM_TALL;
	int inset = more || (row->kind == ROW_ITEM && h == ITEM_TALL) ? 4 : 0; // (one above the other)
	qoo_rounded_rect(cr, x, y + inset, w, h - 2 * inset, 6);
	cairo_set_source_rgba(cr, 1, 1, 1, at ? 0.20 : more ? 0.05 : 0.08);
	cairo_fill(cr);
	const char *font = h < 24 ? "Sans 9" : FONT_SMALL;
	qoo_text_size(font, row->tail, 0, &tw, &th);
	qoo_text_draw(cr, font, row->tail, x + (w - tw) / 2.0, y + (h - th) / 2.0,
		w, row->plain_tail ? text_color : danger_color);
}

/* Whatever its row is about goes with it: brighter on the row that they are at. */
static void draw_cross(cairo_t *cr, const struct wlr_box *box, double x, double y, bool at) {
	double cx = x + box->x + box->width / 2.0, cy = y + box->y + box->height / 2.0;
	cairo_save(cr);
	cairo_new_path(cr);
	for (int i = -1; i <= 1; i += 2) {
		cairo_move_to(cr, cx - 4, cy - 4 * i);
		cairo_line_to(cr, cx + 4, cy + 4 * i);
	}
	const float *color = at ? text_color : dim_color;
	cairo_set_source_rgb(cr, color[0], color[1], color[2]);
	cairo_set_line_width(cr, 1.5);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_stroke(cr);
	cairo_restore(cr);
}

/* Side by side, each with its name over it: "Memory 3.1 of 16 GB", in `value` with two
 * spaces, a dot and two spaces between them. */
static void draw_meters(cairo_t *cr, const struct qoo_sheet *sheet, const struct sheet_row *row,
		double x, double y) {
	char words[sizeof(row->value)], *each[8], *said[8];
	int width[8], n = 0, all = 0;
	snprintf(words, sizeof(words), "%s", row->value);
	for (char *at = words; at && n < 8; n++) {
		char *next = strstr(at, METER_GAP), *space = strchr(at, ' ');
		if (next) *next = '\0';
		each[n] = at;
		said[n] = space && *space ? space + 1 : "";
		if (space) *space = '\0';
		int name, value;
		qoo_text_size("Sans 8", each[n], 0, &name, NULL);
		qoo_text_size(FONT_SMALL, said[n], 0, &value, NULL);
		width[n] = name > value ? name : value;
		all += width[n];
		at = next ? next + strlen(METER_GAP) : NULL;
	}
	double gap = n > 1 ? (sheet->cw - 24 - all) / (double)(n - 1) : 0;
	gap = gap > 36 ? 36 : gap < 6 ? 6 : gap;
	x += 12;
	for (int i = 0; i < n; i++) {
		qoo_text_draw(cr, "Sans 8", each[i], x, y + 5, 0, dim_color);
		qoo_text_draw(cr, FONT_SMALL, said[i], x, y + 19, 0, text_color);
		x += width[i] + gap;
	}
}

static void draw_slider(cairo_t *cr, struct qoo_launcher *launcher, int index, double x, double y) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = &sheet->rows[index];
	const float *owner = launcher->cursor->color, *color = row->off ? dim_color : text_color;
	struct wlr_box box = sheet_slider_box(sheet, row);
	double mid = y + row->h / 2.0, left = x + box.x;
	double full = box.width * (row->percent > 100 ? 1 : row->percent / 100.0);
	bool selected = index == sheet->selected;
	int tw, th;
	if (selected) {
		qoo_rounded_rect(cr, x + 2, y + 1, sheet->cw - 4, row->h - 2, 7);
		cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 0.10);
		cairo_fill(cr);
	}
	if (row->a == QOO_MICROPHONE) {
		qoo_draw_microphone(cr, x + 12, mid - 10, 20, row->off, color);
	} else {
		qoo_draw_speaker(cr, x + 12, mid - 10, 20, row->percent, row->off, color);
	}
	qoo_rounded_rect(cr, left, mid - 3, box.width, 6, 3);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.16);
	cairo_fill(cr);
	if (full > 0) {
		qoo_rounded_rect(cr, left, mid - 3, full < 6 ? 6 : full, 6, 3);
		cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], row->off ? 0.40 : 1);
		cairo_fill(cr);
	}
	cairo_new_path(cr);
	cairo_arc(cr, left + full, mid, sheet->touch ? 9 : selected ? 8 : 7, 0, 2 * M_PI);
	cairo_set_source_rgb(cr, row->off ? 0.62 : 0.95, row->off ? 0.64 : 0.96, row->off ? 0.69 : 0.98);
	cairo_fill(cr);
	qoo_text_size(FONT_SMALL, row->value, 0, &tw, &th);
	qoo_text_draw(cr, FONT_SMALL, row->value, x + sheet->cw - 12 - tw, mid - th / 2.0, 0, color);
}

static void draw_choice(cairo_t *cr, struct qoo_launcher *launcher, int index,
		double x, double y) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = &sheet->rows[index];
	const float *owner = launcher->cursor->color;
	bool selected = index == sheet->selected;
	/* (What is said of it is under the name, or in a menu beside it.) */
	bool wide = sheet->touch || beside(sheet) || row->nchoices == 0 ||
		(row->tail[0] && row->levels != LEVELS);
	struct wlr_box first, tail;
	sheet_choice_box(sheet, row, 0, &first);
	sheet_tail_box(sheet, row, &tail);
	double lx = x + 12;
	int right = row->nchoices && beside(sheet) ? first.x : row->tail[0] ? tail.x :
		sheet->cw - 12;
	int room = right - 12 - 4, tw, th;
	const char *says = sheet_choice_note(sheet, row);
	if (selected && row->cell >= 0 && row->cell < row->nchoices) {
		says = row->not & (1u << row->cell) ? row->never[0] ? row->never : says :
			row->levels ? qoo_cans[row->cans[row->cell]].says :
			row->action == ACT_SCREEN_SCALE ? sheet_scale_note(sheet, row) : says;
	}
	if (selected) {
		qoo_rounded_rect(cr, x + 2, y + 1, sheet->cw - 4, row->h - 2, 7);
		cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 0.10);
		cairo_fill(cr);
	}
	/* The name, and what goes with it: under it, or in a menu beside it. */
	qoo_text_size(FONT, "Ag", 0, &tw, &th);
	double top = wide && !says[0] && (beside(sheet) || !row->nchoices) ?
		y + (row->h - th) / 2.0 : y + 5;
	if (row->levels == LEVELS_OWN && !row->nchoices) {
		bool at = selected && row->cell < 0;
		double bottom = y + row->h;
		qoo_rounded_rect(cr, x + 8, bottom - 46, sheet->cw - 16, 44, 7);
		cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], at ? 0.36 : 0.16);
		cairo_fill(cr);
		qoo_text_draw(cr, FONT, row->hint, x + 16, bottom - 24 - th / 2.0,
			sheet->cw - 32, text_color);
		if (!row->tail[0]) {
			return;
		}
		top = y + 5;
	}
	if (row->swatch) {
		cairo_arc(cr, lx + 6, top + th / 2.0, 5.5, 0, 2 * M_PI);
		cairo_set_source_rgb(cr, row->color[0], row->color[1], row->color[2]);
		cairo_fill(cr);
		lx += 20;
		room -= 20;
	}
	int tag = row->agent ? 48 : 0;
	int value_w = 0;
	if (!wide && says[0]) {
		int name_w;
		qoo_text_size(FONT, row->label, 0, &name_w, NULL);
		name_w += tag;
		qoo_text_size("Sans 9", says, room - 10 - (name_w < room / 2 ? name_w : room / 2),
			&value_w, NULL);
	}
	double end;
	if (row->label_h > th) {
		qoo_text_block(cr, FONT, row->label, lx, top, room - tag, 2, text_color);
		end = lx + room - tag;
	} else {
		end = lx + qoo_text_draw(cr, FONT, row->label, lx, top,
			room - tag - value_w - (value_w ? 10 : 0), text_color);
	}
	if (row->agent) {
		draw_tag(cr, end + 8, top + th / 2.0 + 1, row->color);
	}
	if (says[0] && sheet->touch && !beside(sheet)) {
		qoo_text_block(cr, "Sans 9", says, lx, top + row->label_h + 1, room, 2, dim_color);
	} else if (says[0] && wide) {
		qoo_text_draw(cr, "Sans 9", says, lx, top + th + 1, room, dim_color);
	} else if (says[0]) {
		qoo_text_draw(cr, "Sans 9", says, x + right - (row->tail[0] ? 8 : 0) - value_w, top + 2,
			value_w + 2, dim_color);
	}
	if (row->nchoices > 0) {
		qoo_rounded_rect(cr, x + first.x, y + first.y, row->edge[row->nchoices],
			first.height, 6);
		cairo_set_source_rgba(cr, 0, 0, 0, 0.28);
		cairo_fill(cr);
	}
	for (int cell = 0; cell < row->nchoices; cell++) {
		struct wlr_box box;
		sheet_choice_box(sheet, row, cell, &box);
		bool on = row->levels ? row->on & (1u << cell) : cell == row->pick;
		bool never = row->not & (1u << cell), at = selected && cell == row->cell && !never;
		if (on || at) {
			qoo_rounded_rect(cr, x + box.x + 1.5, y + box.y + 1.5, box.width - 3,
				box.height - 3, 5);
			if (on && never) {
				/* Fixed on: a neutral ground keeps the word readable
				 * regardless of the cursor colour. */
				cairo_set_source_rgb(cr, 0.23, 0.25, 0.30);
				cairo_fill(cr);
			} else if (on && !row->implied) {
				cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], at ? 0.80 : 0.62);
				cairo_fill(cr);
			} else {
				cairo_set_source_rgba(cr, 1, 1, 1, at ? 0.16 : 0.06);
				cairo_fill_preserve(cr);
				/* (It follows from something else, and nobody said so here.) */
				cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], on ? 0.75 : 0);
				cairo_set_line_width(cr, 1);
				cairo_stroke(cr);
			}
		}
		const char *font = sheet->touch ? FONT_SMALL : "Sans 9";
		qoo_text_size(font, row->choice[cell], box.width - 4, &tw, &th);
		qoo_text_draw(cr, font, row->choice[cell], x + box.x + (box.width - tw) / 2.0,
			y + box.y + (box.height - th) / 2.0, box.width - 4, on ? text_color :
			never ? dim_color : soft_color);
	}
	if (row->tail[0]) {
		draw_tail(cr, row, x + tail.x, y + tail.y, tail.width, tail.height,
			selected && row->cell == row->nchoices);
	}
}

static void back_dot(cairo_t *cr, const struct qoo_back *b, double x, double y) {
	cairo_new_path(cr);
	cairo_arc(cr, x, y, 4, 0, 2 * M_PI);
	cairo_set_source_rgb(cr, b->color[0], b->color[1], b->color[2]);
	cairo_fill(cr);
}

/* Each launch gets a row, even if it opened several windows. */
static void draw_back(cairo_t *cr, struct qoo_launcher *launcher, int index,
		double x, double y) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = &sheet->rows[index];
	const float *owner = launcher->cursor->color;
	bool selected = index == sheet->selected;
	int pw, ph, tw, th;
	card_picture(sheet, &pw, &ph);
	double lx = x + 8 + pw + 14, right = x + sheet->cw - 14;
	if (row->foot) {
		cairo_set_source_rgb(cr, 0.12, 0.13, 0.16); // (over what is scrolled behind it)
		cairo_rectangle(cr, x, y - 1, sheet->cw, row->h + 1);
		cairo_fill(cr);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		cairo_rectangle(cr, x + 8, y - 1, sheet->cw - 16, 1);
		cairo_fill(cr);
		bool settling = qoo_sheet_settles(launcher->cursor);
		for (int cell = 0; cell < row->nchoices; cell++) {
			struct wlr_box box;
			sheet_choice_box(sheet, row, cell, &box);
			bool never = settling || (row->not & (1u << cell));
			bool main = cell == row->nchoices - 1, at = selected && cell == row->cell && !never;
			qoo_rounded_rect(cr, x + box.x, y + box.y, box.width, box.height, 9);
			if (main && !never) {
				cairo_set_source_rgb(cr, at ? 0.36 : 0.27, at ? 0.57 : 0.49, at ? 0.99 : 0.93);
			} else {
				cairo_set_source_rgba(cr, 1, 1, 1, (at ? 0.20 : 0.09) - (cell ? 0 : 0.03));
			}
			cairo_fill(cr);
			const char *font = cell ? "Sans Bold 10" : "Sans 10";
			qoo_text_size(font, row->choice[cell], 0, &tw, &th);
			tw = tw < box.width - 6 ? tw : box.width - 6;
			qoo_text_draw(cr, font, row->choice[cell], x + box.x + (box.width - tw) / 2.0,
				y + box.y + (box.height - th) / 2.0, box.width - 6, never ? faint_color : cell || at ? text_color : dim_color);
		}
		return;
	}
	if (row->kind == ROW_SEP) {
		if (index == sheet->nrows - 2) {
			return; // (the buttons have a line of their own)
		}
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		cairo_rectangle(cr, x + 8, y + row->h - 9, sheet->cw - 16, 1);
		cairo_fill(cr);
		return;
	}
	const struct qoo_back *b = &sheet->back[row->back - 1];
	if (row->kind == ROW_HEADER) {
		char where[128];
		snprintf(where, sizeof(where), "On %s", b->desktop);
		int room = (int)(right - lx);
		if (row->one_owner) {
			qoo_text_size("Sans 9", b->whose, 0, &tw, &th);
			room -= tw + 22 < room / 2 ? tw + 22 : room / 2;
		}
		double end = lx + qoo_text_name(cr, FONT_HEAD, where, lx, y + 2, room, text_color);
		if (row->one_owner && right - end > 22) {
			back_dot(cr, b, end + 12, y + 12);
			end += 22;
			end += qoo_text_name(cr, "Sans 9", b->whose, end, y + 4,
				(int)(right - end), dim_color);
		}
		if (b->plane && right - end > 60 && !strcasestr(row->label, "infini")) {
			qoo_text_draw(cr, "Sans 9", "infinite", end + 9, y + 4, (int)(right - end) - 9,
				faint_color);
		}
		return;
	}
	if (selected && !row->disabled) {
		qoo_rounded_rect(cr, lx - 8, y + 1, right - lx + 16, row->h - 2, 7);
		cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 0.22);
		cairo_fill(cr);
	}
	cairo_push_group(cr);
	qoo_icon_draw(cr, b->icon, b->name, lx, y + (row->h - 20) / 2.0, 20);
	cairo_pop_group_to_source(cr);
	cairo_paint_with_alpha(cr, row->disabled ? 0.4 : 1);
	/* (At the one that is pointed at it says what a click does.) */
	bool show_owner = !row->one_owner && !row->disabled && !selected;
	const char *says = row->value;
	if (selected && !row->disabled) {
		says = b->minimized ? "Open minimized" : "Open just this";
	} else if (row->one_owner && !row->disabled) {
		says = b->minimized ? "minimized" : "";
	}
	/* On a phone give even a single window's name the full first line.
	 * Keep the owner and optional window count together below it. */
	bool split = row->h >= ITEM_TALL && (says[0] || b->windows > 1);
	double name_end = right, mid = y + row->h / 2.0, detail = mid + (split ? 9 : 0);
	int room = (int)(right - lx) / 2 + 10;
	lx += 29;
	if (split) room = (int)(right - lx) - (show_owner ? 13 : 0);
	char count[32];
	int count_w = 0, count_h = 0;
	if (b->windows > 1) {
		snprintf(count, sizeof(count), "%d windows", b->windows);
		qoo_text_size("Sans 9", count, 0, &count_w, &count_h);
		/* Leave a gap and, beside a name, room for the coloured dot. */
		int spare = (int)(right - lx) - count_w - (show_owner ? 22 : 9);
		if (split && spare < room) room = spare < 16 ? 16 : spare;
	}
	if (says[0]) {
		qoo_text_size("Sans 9", says, room, &tw, &th);
		double at = split ? lx + (show_owner ? 13 : 0) : right - tw;
		if (show_owner) back_dot(cr, b, at - 9, detail);
		qoo_text_name(cr, "Sans 9", says, at, detail - th / 2.0, room,
			selected && !row->disabled ? text_color : row->disabled ? faint_color : dim_color);
		if (!split) right = at - (show_owner ? 22 : 9);
	}
	if (count_w && right > lx) {
		qoo_text_draw(cr, "Sans 9", count, right - count_w, detail - count_h / 2.0,
			(int)(right - lx), row->disabled ? faint_color : dim_color);
		right -= count_w + 10;
	}
	qoo_text_size(FONT, "Ag", 0, NULL, &th);
	qoo_text_name(cr, FONT, b->name, lx, mid - th / 2.0 - (split ? 8 : 0),
		(int)((split ? name_end : right) - lx) - 4, row->disabled ? faint_color : text_color);
}

/* Each desktop, as it was, beside what was open on it. */
static void draw_back_pictures(cairo_t *cr, struct qoo_sheet *sheet) {
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		if (row->kind != ROW_HEADER) {
			continue;
		}
		int from = row->back - 1, to = from, lit = -1, pw, ph;
		while (i + 1 + to - from < sheet->nrows && sheet->rows[i + 1 + to - from].kind == ROW_ITEM) {
			lit = i + 1 + to - from == sheet->selected ? to : lit;
			to++;
		}
		card_picture(sheet, &pw, &ph);
		qoo_back_picture(cr, sheet->back, from, to, lit, sheet->cx + 8,
			sheet->cy + row->y - sheet->scroll + 3, pw, ph);
	}
}

/* A window in the list: what its app is called, and under that its title and how it is. The
 * title is what gives way, but not to "Active", which its ground says as well. */
static void draw_window(cairo_t *cr, const struct sheet_row *row, double x, double y, int room,
		bool selected) {
	const float *under = selected ? soft_color : dim_color;
	char how[sizeof(row->value) + 8];
	int th, small, title = 0, state = 0;
	snprintf(how, sizeof(how), "%s%s", row->title[0] && row->value[0] ? " · " : "", row->value);
	qoo_text_size(FONT, "Ag", 0, NULL, &th);
	qoo_text_size(FONT_SMALL, "Ag", 0, NULL, &small);
	if (row->title[0]) qoo_text_size(FONT_SMALL, row->title, 0, &title, NULL);
	if (how[0]) qoo_text_size(FONT_SMALL, how, 0, &state, NULL);
	if (title + state > room && !strcmp(row->value, "Active")) state = 0;
	double top = y + (row->h - th - (title || state ? small + 1 : 0)) / 2.0, end = x;
	qoo_text_name(cr, FONT, row->label, x, top, room, row->disabled ? dim_color : text_color);
	if (title) { // (one point more: what it measures is rounded)
		end += qoo_text_name(cr, FONT_SMALL, row->title, x, top + th + 1, room - state + 1, under);
	}
	if (state) {
		qoo_text_draw(cr, FONT_SMALL, how, end, top + th + 1, room, under);
	}
}

static void draw_row(cairo_t *cr, struct qoo_launcher *launcher, int index,
		double x, double y) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = &sheet->rows[index];
	const float *owner = launcher->cursor->color;
	int w = sheet->cw, tw, th;
	bool selected = index == sheet->selected;
	bool hover = index == sheet->hover && !selected;

	if (row->back || row->foot || (sheet->back && row->kind == ROW_SEP)) {
		draw_back(cr, launcher, index, x, y);
		return;
	}
	if (row->kind == ROW_HEADER) {
		qoo_text_size(FONT_HEAD, row->label, 0, &tw, &th);
		qoo_text_draw(cr, FONT_HEAD, row->label, x + 12, y + row->h - th - 6,
			w - 24, text_color);
		return;
	}
	if (row->kind == ROW_TEXT && sheet->menu == MENU_SITE && row->id[0]) {
		step_draw(cr, sheet, row, x, y);
		return;
	}
	if (row->kind == ROW_TEXT) {
		qoo_text_block(cr, FONT_SMALL, sheet_label(row), x + 12, y + 4, w - 24, INT_MAX,
			dim_color);
		return;
	}
	if (row->kind == ROW_METERS) {
		draw_meters(cr, sheet, row, x, y);
		return;
	}
	if (row->kind == ROW_SLIDER) {
		draw_slider(cr, launcher, index, x, y);
		return;
	}
	if (row->kind == ROW_CHOICE) {
		draw_choice(cr, launcher, index, x, y);
		return;
	}
	if (row->kind == ROW_SEP) {
		if (sheet->kind == SHEET_SETTINGS) {
			return; // (what it is between is on grounds of its own)
		}
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, x + 8, y + 4, w - 16, 1);
		cairo_fill(cr);
		return;
	}
	if (row->kind == ROW_SNAP) {
		for (int cell = 0; cell < sheet_snaps(row); cell++) {
			struct wlr_box b = sheet_snap_cell_box(sheet, row, cell);
			bool on = selected && cell == row->b;
			qoo_rounded_rect(cr, x + b.x, y + b.y, b.width, b.height, 4);
			cairo_set_source_rgba(cr, 1, 1, 1, on ? 0.20 : 0.09);
			cairo_fill(cr);
			struct wlr_box whole = {(int)(x + b.x) + 2, (int)(y + b.y) + 2,
				b.width - 4, b.height - 4}, part;
			qoo_tile_box(&whole, sheet_snap(row, cell), &part);
			qoo_rounded_rect(cr, part.x, part.y, part.width, part.height, 2.5);
			cairo_set_source_rgba(cr, owner[0], owner[1], owner[2],
				on || cell == row->b ? 1.0 : 0.55);
			cairo_fill(cr);
		}
		return;
	}

	if (row->button) {
		qoo_rounded_rect(cr, x + 2, y + 2, w - 4, row->h - 4, 7);
		if (row->disabled) {
			cairo_set_source_rgba(cr, 1, 1, 1, 0.05);
		} else {
			cairo_set_source_rgba(cr, owner[0], owner[1], owner[2],
				selected ? 0.50 : 0.24);
		}
		cairo_fill(cr);
	} else if ((selected || hover) && row->kind == ROW_ITEM) {
		qoo_rounded_rect(cr, x + 2, y + 2, w - 4, row->h - 4, 7);
		cairo_set_source_rgba(cr, owner[0], owner[1], owner[2],
			selected ? 0.28 : 0.13);
		cairo_fill(cr);
	}
	if (row->notice) {
		notice_draw(cr, sheet, row, x + 12, y + 9);
		struct wlr_box cross;
		sheet_tail_box(sheet, row, &cross);
		draw_cross(cr, &cross, x, y, selected);
		return;
	}
	/* A fixed switch still has to be read. Its track and thumb stay dim. */
	bool told = row->disabled && sheet->menu == MENU_RUNNING; // (only to be read)
	const float *color = told ? text_color : row->disabled ? (row->check >= 0 ? dim_color : faint_color) : row->danger ? danger_color :
		text_color;
	qoo_text_size(FONT, "Ag", 0, &tw, &th);
	double ty = y + (row->h - th) / 2.0;
	double lx = x + 12;
	if (row->swatch) {
		cairo_arc(cr, lx + 6, y + row->h / 2.0, 6, 0, 2 * M_PI);
		cairo_set_source_rgb(cr, row->color[0], row->color[1], row->color[2]);
		cairo_fill(cr);
		lx += 20;
	}
	if (row->app[0]) {
		int size = row->action == ACT_LIST_WINDOW ? WINDOW_ICON : 20;
		cairo_push_group(cr);
		qoo_icon_draw(cr, qoo_icon_for_app_id(launcher->cursor->server, row->app),
			row->label, lx, y + (row->h - size) / 2.0, size);
		cairo_pop_group_to_source(cr);
		cairo_paint_with_alpha(cr, row->disabled ? 0.45 : 1);
		lx += size + 10;
	}
	if (row->mark) {
		cairo_new_path(cr);
		cairo_arc(cr, lx + 7, y + row->h / 2.0, 6, 0, 2 * M_PI);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.45);
		cairo_set_line_width(cr, 1.3);
		cairo_stroke(cr);
		if (row->mark == 2) {
			cairo_arc(cr, lx + 7, y + row->h / 2.0, 3.4, 0, 2 * M_PI);
			cairo_set_source_rgb(cr, owner[0], owner[1], owner[2]);
			cairo_fill(cr);
		}
		lx += 24;
	}
	double right = x + w - 12;
	if (row->cross) {
		struct wlr_box cross;
		sheet_tail_box(sheet, row, &cross);
		draw_cross(cr, &cross, x, y, selected);
		right = x + cross.x - 4;
	} else if (row->tail[0]) {
		struct wlr_box tail;
		sheet_tail_box(sheet, row, &tail);
		bool remove = selected && row->kind == ROW_FIELD && row->cell == 0;
		draw_tail(cr, row, x + tail.x, y + tail.y, tail.width, tail.height, remove);
		if (remove) {
			qoo_rounded_rect(cr, x + tail.x + 1, y + tail.y + 1, tail.width - 2, tail.height - 2, 6);
			cairo_set_source_rgb(cr, owner[0], owner[1], owner[2]);
			cairo_set_line_width(cr, 2);
			cairo_stroke(cr);
			selected = false; // no caret while the button has the keys
		}
		right = x + tail.x - 8;
	}
	if (row->kind == ROW_FIELD) {
		int fx, fw;
		field_box(sheet, row, &fx, &fw);
		if (row->label[0] && beside(sheet)) {
			qoo_text_draw(cr, FONT, row->label, lx, ty, fx - (int)(lx - x) - 8,
				text_color);
		} else if (row->label[0] && sheet->kind == SHEET_SETTINGS) {
			qoo_text_draw(cr, "Sans 9", row->label, lx, y + 3, w - 24, dim_color);
		}
		int fh = field_height(sheet);
		y += row->h - fh; // (the box itself)
		ty = y + (fh - th) / 2.0;
		qoo_rounded_rect(cr, x + fx, y + 4, fw, fh - 8, 6);
		cairo_set_source_rgba(cr, 0, 0, 0, 0.30);
		cairo_fill(cr);
		qoo_rounded_rect(cr, x + fx + 0.5, y + 4.5, fw - 1, fh - 9, 6);
		if (selected) {
			cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 1.0);
		} else {
			cairo_set_source_rgba(cr, 1, 1, 1, hover ? 0.22 : 0.10);
		}
		cairo_set_line_width(cr, 1);
		cairo_stroke(cr);
		double tx = x + fx + 10;
		if (selected) {
			qoo_field_draw(launcher, cr, row->id, FONT, row->value, tx, y + 4, fw - 24, fh - 8, text_color);
			launcher->field.box.y = MAX(y, sheet->cy);
			launcher->field.box.height = MIN(y + fh, sheet->cy + sheet->ch) - launcher->field.box.y;
		} else if (row->value[0]) {
			/* Match the initial (end) position when clicked. */
			qoo_text_size(FONT, row->value, 0, &tw, NULL);
			cairo_save(cr);
			cairo_rectangle(cr, tx, y, fw - 24, fh);
			cairo_clip(cr);
			qoo_text_draw(cr, FONT, row->value, tx - MAX(0, tw - fw + 24), ty, 0, text_color);
			cairo_restore(cr);
		}
		if (!row->value[0] && row->hint[0]) {
			qoo_text_draw(cr, FONT, row->hint, tx + (selected ? 6 : 0), ty, fw - 30, faint_color);
		}
		return;
	}
	if (row->check >= 0 && row->one) {
		if (row->check) {
			double cx = right - 14, cy = y + row->h / 2.0;
			cairo_move_to(cr, cx - 5, cy + 0.5);
			cairo_line_to(cr, cx - 1.5, cy + 4);
			cairo_line_to(cr, cx + 5.5, cy - 4);
			cairo_set_source_rgb(cr, owner[0], owner[1], owner[2]);
			cairo_set_line_width(cr, 2);
			cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
			cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
			cairo_stroke(cr);
		}
		right -= 34;
	} else if (row->check >= 0) {
		double sw = 34, sh = 18, sx = right - sw, sy = y + (row->h - sh) / 2.0;
		qoo_rounded_rect(cr, sx, sy, sw, sh, sh / 2);
		if (row->check) {
			cairo_set_source_rgba(cr, owner[0], owner[1], owner[2],
				row->disabled ? 0.4 : 1.0);
		} else {
			cairo_set_source_rgba(cr, 1, 1, 1, 0.16);
		}
		cairo_fill(cr);
		cairo_arc(cr, row->check ? sx + sw - sh / 2 : sx + sh / 2, sy + sh / 2,
			sh / 2 - 2.5, 0, 2 * M_PI);
		cairo_set_source_rgba(cr, 1, 1, 1, row->disabled ? 0.5 : 0.95);
		cairo_fill(cr);
		right = sx - 10;
	}
	if (row->action == ACT_PERMISSION) {
		qoo_text_draw(cr, FONT, row->label, lx, y + 5, (int)(right - lx), color);
		qoo_text_block(cr, FONT_SMALL, row->value, lx, y + 25, (int)(right - lx), 12, dim_color);
		return;
	}
	if (row->action == ACT_LIST_WINDOW) {
		draw_window(cr, row, lx, y, (int)(right - lx), selected);
		return;
	}
	/* Window titles and desktop names may only differ at the end. */
	bool name = row->action == ACT_RUN_GO ||
		(row->action == ACT_DESK_GO && (sheet->menu == MENU_DESKTOPS || sheet->menu == MENU_HOMES));
	if (row->label_h) {
		if (name) {
			qoo_text_name_block(cr, FONT, row->label, lx, y + 6, (int)(right - lx), 2, color);
		} else {
			qoo_text_block(cr, FONT, row->label, lx, y + 6, (int)(right - lx), 2, color);
		}
		if (row->value[0]) {
			qoo_text_draw(cr, FONT_SMALL, row->value, lx, y + 7 + row->label_h,
				(int)(right - lx), row->disabled && !told ? faint_color : dim_color);
		}
		return;
	}
	if (row->value[0]) {
		int room = (int)(right - lx) / 2 + 40;
		qoo_text_size(FONT_SMALL, row->value, room, &tw, NULL);
		qoo_text_draw(cr, FONT_SMALL, row->value, right - tw, ty + 1, room,
			row->disabled && !told ? faint_color : dim_color);
		right -= tw + 12;
	}
	if (name) {
		qoo_text_name(cr, FONT, row->label, lx, ty, (int)(right - lx), color);
	} else {
		qoo_text_draw(cr, FONT, row->label, lx, ty, (int)(right - lx), color);
	}
}

static bool in_group(const struct sheet_row *row) {
	return row->kind != ROW_HEADER && row->kind != ROW_TEXT && row->kind != ROW_SEP && !row->button;
}

/* Rows of a page of Settings that follow each other belong together: they are on one
 * ground, with a line between them (but for what is about the row above it). What is said
 * of them is below that. */
static void draw_groups(cairo_t *cr, const struct qoo_sheet *sheet) {
	for (int i = 0; i < sheet->nrows; i++) {
		int from = i;
		while (i < sheet->nrows && in_group(&sheet->rows[i])) {
			i++;
		}
		if (i == from) {
			continue;
		}
		const struct sheet_row *first = &sheet->rows[from], *last = &sheet->rows[i - 1];
		int y = sheet->cy - sheet->scroll;
		qoo_rounded_rect(cr, sheet->cx, y + first->y, sheet->cw,
			last->y + last->h - first->y, 9);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.035);
		cairo_fill(cr);
		for (int k = from + 1; k < i; k++) {
			if (!below(&sheet->rows[k])) {
				cairo_rectangle(cr, sheet->cx + 12, y + sheet->rows[k].y, sheet->cw - 24, 1);
			}
		}
		cairo_set_source_rgba(cr, 1, 1, 1, 0.055);
		cairo_fill(cr);
	}
}

void qoo_sheet_render(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	int w, h;
	sheet_layout(launcher, &w, &h);
	if (!sheet->placed || w != launcher->width || h != launcher->height) {
		int x = sheet->ax, y = sheet->ay;
		if (sheet->kind != SHEET_MENU) {
			struct wlr_box area;
			double at_x, at_y;
			qoo_cursor_glass(cursor, &at_x, &at_y);
			qoo_cursor_glass_area(cursor, at_x, at_y, &area);
			if (!sheet->placed) {
				sheet->ax = area.x + (area.width - w) / 2;
				sheet->ay = area.y + (sheet->kind == SHEET_PROMPT ?
					area.height / 4 : (area.height - h) / 2);
			}
			x = sheet->ax;
			y = sheet->ay;
		}
		qoo_popup_place(launcher, x, y, w, h);
		sheet->placed = true;
	}

	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(qoo_own_dense(cursor), w, h, &buffer);
	if (!cr) {
		return;
	}
	const float *owner = cursor->color;
	qoo_popup_frame(cr, w, h, owner);

	int tw, th;
	if (sheet->kind == SHEET_SETTINGS) {
		qoo_text_size(FONT_TITLE, "Ag", 0, &tw, &th);
		if (sheet->narrow || sheet->page_y == 50) {
			qoo_text_draw(cr, FONT_TITLE, sheet->title, 20, (46 - th) / 2.0 + 2,
				SIDEBAR_W - 20, text_color);
		}
		/* On a phone there may be no Escape key. */
		const char *close = sheet->touch ? "Close" : sheet->inner[0] ? "Esc goes back" : "Esc closes";
		int title_x = sheet->narrow ? 100 : sheet->cx + 12, title_h = th;
		qoo_text_size(FONT_SMALL, close, 0, &tw, &th);
		qoo_text_draw(cr, FONT_TITLE, sheet->page == PAGE_QOOERS && sheet->lend ?
			"Lend to an agent" : page_label(cursor, sheet->page), title_x, (46 - title_h) / 2.0 + 2,
			w - title_x - tw - (sheet->touch ? 44 : 28), text_color);
		if (sheet->touch) {
			qoo_rounded_rect(cr, w - tw - 36, 4, tw + 26, 40, 6);
			cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
			cairo_fill(cr);
		}
		qoo_text_draw(cr, FONT_SMALL, close, w - tw - (sheet->touch ? 23 : 20),
			(46 - th) / 2.0 + (sheet->touch ? 1 : 2), 0, sheet->touch ? text_color : faint_color);
		cairo_save(cr);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		if (sheet->narrow) {
			cairo_rectangle(cr, 0, PAGES_TOP, w, h - PAGES_TOP);
			cairo_clip(cr);
			int top = sheet->cy == PAGES_TOP ? sheet->page_y + sheet->rows[0].y : sheet->cy;
			cairo_rectangle(cr, 12, top - 5, w - 24, 1);
		} else {
			cairo_rectangle(cr, side_width(sheet) + 4, 12, 1, h - 24);
		}
		cairo_fill(cr);
		for (int p = 0; p < PAGE_COUNT; p++) {
			struct wlr_box box;
			if (!page_box(sheet, p, &box)) {
				continue;
			}
			if (p == sheet->page) {
				qoo_rounded_rect(cr, box.x, box.y + 2, box.width, box.height - 4, 7);
				cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 0.28);
				cairo_fill(cr);
			}
			const char *label = page_label(cursor, p);
			qoo_text_size(FONT, label, 0, &tw, &th);
			if (sheet->page_across > 1 && p == PAGE_INPUT) {
				label = "Mouse, keys"; // (there is no room for all of it)
			}
			qoo_text_draw(cr, FONT, label, box.x + 12,
				box.y + (box.height - th) / 2.0, box.width - 16,
				p == sheet->page ? text_color : dim_color);
		}
		cairo_restore(cr);
	} else if (sheet->back) {
		qoo_text_draw(cr, "Sans Bold 15", sheet->title, PAD + 8, PAD + 8,
			w - 2 * PAD - 16, text_color);
		qoo_text_draw(cr, FONT_SMALL, sheet->returned ?
			"qoo restarted. This is what was open:" : "This was open before qoo restarted:",
			PAD + 8, PAD + 38, w - 2 * PAD - 16, dim_color);
	} else if (sheet->menu == MENU_SITE) {
		qoo_text_draw(cr, "Sans Bold 15", sheet->title, PAD + 12, PAD + 8, w - 2 * PAD - 24, text_color);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, PAD + 8, PAD + SITE_TITLE - 7, w - 2 * PAD - 16, 1);
		cairo_fill(cr);
	} else if (sheet->title[0] && !sheet->places) {
		qoo_text_size(FONT_HEAD, "Ag", 0, &tw, &th);
		qoo_text_name(cr, FONT_HEAD, sheet->title, PAD + 12,
			PAD + (TITLE_H - th) / 2.0 - 1, w - 2 * PAD - 24, dim_color);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, PAD + 8, PAD + TITLE_H - 3, w - 2 * PAD - 16, 1);
		cairo_fill(cr);
	}

	cairo_save(cr);
	cairo_rectangle(cr, sheet->cx, sheet->cy, sheet->cw, sheet->ch);
	cairo_clip(cr);
	if (sheet->back) {
		draw_back_pictures(cr, sheet);
	}
	if (sheet->kind == SHEET_SETTINGS) {
		draw_groups(cr, sheet);
	}
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		int y = sheet->cy + row->y - sheet->scroll;
		if (y + row->h <= sheet->cy || y >= sheet->cy + sheet->ch) {
			/* A wheel can take the field out of sight without leaving it. */
			if (i == sheet->selected && row->kind == ROW_FIELD &&
					!strcmp(row->id, launcher->field.id) && !strcmp(row->value, launcher->field.value)) {
				launcher->field.seen = true;
				launcher->field.box = (struct wlr_box){0};
			}
			continue;
		}
		draw_row(cr, launcher, i, sheet->cx, y);
	}
	cairo_restore(cr);
	if (sheet->content_h > sheet->ch) {
		double track = sheet->ch - sheet_foot_height(sheet) - 8;
		double bar = track * sheet->ch / sheet->content_h;
		double at = (track - bar) * sheet->scroll / (sheet->content_h - sheet->ch);
		qoo_rounded_rect(cr, w - 9, sheet->cy + 4 + at, 4, bar, 2);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.22);
		cairo_fill(cr);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(launcher->node, buffer);
	wlr_buffer_drop(buffer);
	qoo_popup_changed(launcher);
}
