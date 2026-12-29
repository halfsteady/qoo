/*
 * Sheets: the right-click menus, the one-line questions and the settings
 * page. A sheet is a column of rows drawn by qoo itself and shown in the
 * place a cursor's launcher goes, so like the launcher it belongs to one
 * cursor: that cursor's keys go to it, and nobody else can use it.
 */
#include <strings.h>
#include <arpa/inet.h>
#include <dirent.h>
#include <fcntl.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>
#include <xkbcommon/xkbcommon.h>

#include "changelog.h"
#include "shell.h"

#define SHEET_MAX_ROWS 160
#define MENU_WIDTH 272
#define MENU_WIDE 352 // (one that says who may do what)
#define PROMPT_WIDTH 360
#define SETTINGS_W 880
#define SETTINGS_H 640
#define SIDEBAR_W 164
#define PAD 8
#define TITLE_H 34
#define ITEM_H 32
#define ITEM_TALL 40 // on a narrow screen, which is likely to be touched
#define FIELD_H 38
#define LABEL_H 18 // the name of a field, or what is said of somebody, above it
#define SNAP_H 44
#define SNAP_CELL_W 30
#define SNAP_CELL_H 22
#define TAIL_W 76
#define CHOICE_H 46 // what there is to choose from, beside what it is about
#define CHOICE_TALL 60 // or under it
#define CHOICE_CELL_H 24
#define CHOICE_ROOM 316 // for what there is to choose from, where it is beside
#define CHOICES 6
#define NARROW 620 // settings that are less wide than this have it all in one column
#define LABEL_ROOM 230 // what something is called needs that much, beside what there is to choose
#define CARD_W 540   // what was open before a restart
#define CARD_TITLE 70
#define CARD_NARROW 440
#define CARD_ROW 32
#define CARD_FOOT 50
#define BUTTON_GAP 8
#define WINDOWS_MOST 8 // single windows, in the menu of somebody
#define LEND_MS 60000 // how long a yes given on the page waits for the question
#define FONT "Sans 11"
#define FONT_SMALL "Sans 10"
#define FONT_HEAD "Sans Bold 11"
#define FONT_TITLE "Sans Bold 13"

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.60f, 0.63f, 0.69f, 1.0f};
static const float faint_color[4] = {0.42f, 0.45f, 0.50f, 1.0f};
static const float danger_color[4] = {1.00f, 0.50f, 0.47f, 1.0f};

enum sheet_kind { SHEET_MENU, SHEET_PROMPT, SHEET_SETTINGS };
enum menu_kind { MENU_DESKTOP, MENU_WINDOW, MENU_QOOER, MENU_PANEL, MENU_QUIT,
	MENU_DESKTOPS, MENU_WINDOWS, MENU_ZOOM, MENU_NOTICES, MENU_BACK, MENU_HOMES };
enum page {
	PAGE_GENERAL, PAGE_LOOK, PAGE_DESKTOPS, PAGE_WINDOWS, PAGE_QOOERS,
	PAGE_ABOUT, PAGE_COUNT,
};
static const char *const page_names[PAGE_COUNT] = {"General", "Appearance",
	"Desktops", "Windows", "Qooers", "About"};
const char *const sheet_page_ids[PAGE_COUNT] = {"general", "appearance",
	"desktops", "windows", "qooers", "about"};

enum row_kind { ROW_HEADER, ROW_TEXT, ROW_SEP, ROW_ITEM, ROW_FIELD, ROW_SNAP,
	ROW_CHOICE };

enum action {
	ACT_NONE,
	ACT_DESK_GO, ACT_DESK_RENAME, ACT_DESK_NAME_SET, ACT_DESK_ADD,
	ACT_DESK_REMOVE, ACT_DESK_COLOR, ACT_DESK_INFINITE, ACT_DESK_ALL_INFINITE,
	ACT_DESK_FIT, ACT_DESK_BACKDROP, ACT_DESK_UNSAY, ACT_DESK_LEVEL,
	ACT_ZOOM_IN, ACT_ZOOM_OUT, ACT_ZOOM_RESET, ACT_ZOOM_ALL,
	ACT_NOTICES, ACT_NOTICE, ACT_CLEAR_NOTICES, ACT_CLEAR_FIND,
	ACT_WIN_NEAR, ACT_WIN_MAX, ACT_WIN_FULL, ACT_WIN_TILE, ACT_WIN_TOP, ACT_WIN_STICKY,
	ACT_WIN_MIN, ACT_WIN_CLOSE, ACT_WIN_LEVEL, ACT_WIN_UNSAY, ACT_WIN_SHARE, ACT_WIDGET, ACT_WIN_SEND_DESK, ACT_WIN_SEND_PLACE, ACT_WIN_SEND_SCREEN,
	ACT_WIDGET_ADD,
	ACT_Q_RENAME, ACT_Q_NAME_SET, ACT_Q_COLOR, ACT_Q_REMOVE, ACT_Q_PAUSE,
	ACT_Q_SCREEN, ACT_Q_LEVEL, ACT_Q_ADMIN, ACT_Q_DESK, ACT_Q_ONLY,
	ACT_Q_MORE, ACT_Q_FORGET, ACT_Q_FORGET_CONFIRM, ACT_Q_ENTER, ACT_Q_END,
	ACT_LEND, ACT_LEND_BACK, ACT_LEND_TASK, ACT_LEND_MAY,
	ACT_LEND_DESKTOP, ACT_LEND_SCREEN, ACT_LEND_APART, ACT_LEND_NAME, ACT_LEND_KEEP,
	ACT_LEND_GO,
	ACT_OPEN_SETTINGS, ACT_OPEN_QOOERS, ACT_OPEN_MINE, ACT_OPEN_AGENTS, ACT_LOCK, ACT_LAUNCHER, ACT_RESTART, ACT_QUIT,
	ACT_SET_MOD, ACT_SET_LOCK, ACT_SET_SLEEP, ACT_SET_FULLSCREEN, ACT_SET_KEY, ACT_SET_FLAG,
	ACT_SET_TO, ACT_SET_BACKDROP, ACT_SET_PICTURE,
	ACT_INSTALL_URL, ACT_INSTALL_REMOVE, ACT_INSTALL_LEND,
	ACT_INSTALL_DRAFT, ACT_INSTALL_ADD,
	ACT_INSTALL_FIND, ACT_INSTALL_SUGGEST,
	ACT_LIST_WINDOW, ACT_LIST_MENU, ACT_LIST_DESKTOP, ACT_LIST_HOMES,
	ACT_PERMISSION, ACT_PERMISSION_BACK,
	ACT_BACK, ACT_BACK_ONE, ACT_SET_REOPEN, ACT_EARLIER,
};

static const enum qoo_tile snap_cells[] = {QOO_TILE_LEFT, QOO_TILE_RIGHT,
	QOO_TILE_TOP_LEFT, QOO_TILE_TOP_RIGHT, QOO_TILE_BOTTOM_LEFT,
	QOO_TILE_BOTTOM_RIGHT, QOO_TILE_MAXIMIZED};
#define SNAP_CELLS ((int)(sizeof(snap_cells) / sizeof(snap_cells[0])))

struct sheet_row {
	enum row_kind kind;
	char id[48];
	char label[640];
	char value[256];  // the text at the right, or what a field holds
	char hint[72];    // shown in an empty field
	char tail[16];    // a small button at the end of the row
	int tail_action;
	int action;
	uint64_t notice; // the version that was here when the list opened
	enum qoo_notice_action press;
	uint32_t a;       // the window or cursor it is about
	int b;            // a desktop, a tile, a page
	char ref[40];     // a screen's name, or a setting's
	int check;        // -1: not a switch
	bool danger, disabled, dirty, stay, swatch;
	bool button;      // drawn as something to press
	bool agent;       // whose name it is, is an agent's
	bool plain_tail;  // the small button takes nothing away
	int mark;         // one of several to choose from: 1, or 2 if it is this one
	/* What a ROW_CHOICE offers, which of that it is (-1: none), and which one
	 * the pointer or the keys are at. */
	char choice[CHOICES][24];
	int nchoices, pick, cell;
	int edge[CHOICES + 1]; // where each begins, from the first
	bool implied;     // nobody has said so: it follows from something else
	/* Or its choices are switches, each on or off: those of `level`. In general there is a
	 * page of them for where there is little room. */
	enum { NO_LEVELS, LEVELS, LEVELS_OWN } levels;
	enum qoo_level level;
	enum qoo_can cans[CHOICES];
	int ncans;
	unsigned on;      // by bit
	unsigned not;     // the ones that cannot be chosen, by bit
	char never[48];   // and why
	uint32_t window;  // the window it is about, where `a` is somebody
	char app[64];     // the app whose picture is before it
	int back;         // which of what was open it is, from 1; or the first of a desktop
	bool one_owner;   // say whose once beside the desktop name
	bool foot;        // its choices are the buttons at the foot of a card
	float color[3];
	int y, h;         // where it is among the rows
	int label_h;      // when the name and the detail each need the width
};

struct qoo_sheet {
	enum sheet_kind kind;
	enum menu_kind menu;
	struct qoo_launcher *launcher;
	char title[128];
	int page;
	struct sheet_row rows[SHEET_MAX_ROWS];
	int nrows;
	int selected, hover;
	bool earlier; // About also shows previous releases
	bool moving; // only destinations, from the Share page in Mine
	bool switching; // while a permission switch is changing
	int scroll, content_h;
	int cx, cy, cw, ch; // where the rows go, inside the sheet
	bool narrow;        // and there is no room for anything beside them,
	bool stacked;       // or in them for what there is to choose beside its name
	bool touch;         // a narrow screen, or a phone held sideways
	int page_h;
	int ax, ay;         // where a menu was asked for
	bool placed;
	uint32_t permissions; // whose defaults are open in the list
	char permission_row[48];
	int permission_scroll;
	bool lend;          // the page of qooers is at lending a cursor to an agent,
	uint32_t install;   // at which install,
	char task[96];      // to which of its tasks,
	uint32_t lend_screen, screen_choices[CHOICES]; // keep a choice through redraws
	bool task_gone;
	bool drafted;       // and on these terms, which are not yet anything else's
	struct qoo_terms terms;
	int here;       // which row of a list is the one they are at
	uint64_t drawn; // stands for what the rows said when last made
	uint64_t through; // Clear stops here
	bool answered;
	uint32_t answer_focus; // a program may open a window after a notification click
	struct wl_event_source *timer;
	/* What it is about. */
	char output[40];
	uint32_t zoom_screen;
	int desktop;
	uint32_t window, qooer;
	char forget[40]; // the name being confirmed
	char find[64]; // part of a name in Desktops of others
	uint32_t home_of; // whose own desktop that is
	struct qoo_back *back; // what was open, that could be again,
	int nback;
	uint32_t since;  // when that was asked,
	bool returned;   // and whether it was, or they came to look
};

extern const char *const sheet_page_ids[PAGE_COUNT];

/* sheet.c */
struct sheet_row *sheet_add_row(struct qoo_sheet *sheet, enum row_kind kind,
		const char *id, const char *label);
struct sheet_row *sheet_add_item(struct qoo_sheet *sheet, const char *id,
		const char *label, int action);
struct sheet_row *sheet_add_field(struct qoo_sheet *sheet, const char *id,
		const char *label, const char *value, const char *hint, int action);
struct sheet_row *sheet_add_choice(struct qoo_sheet *sheet, const char *id,
		const char *label, int action, const char *const *words);
void sheet_add_header(struct qoo_sheet *sheet, const char *label);
void sheet_add_text(struct qoo_sheet *sheet, const char *label);
void sheet_add_sep(struct qoo_sheet *sheet);
bool sheet_row_selectable(const struct sheet_row *row);
bool sheet_rebuild(struct qoo_launcher *launcher);
void sheet_show(struct qoo_launcher *launcher, int index);
void sheet_prompt(struct qoo_cursor *cursor, const char *title,
		const char *value, const char *hint, const char *note,
		const struct sheet_row *like);
void sheet_open_settings(struct qoo_cursor *cursor, const char *page,
		struct qoo_output *output, int desktop);

/* menus.c */
bool sheet_is_lent(struct qoo_server *server, struct qoo_cursor *cursor);
bool sheet_may_do(struct qoo_server *server, struct qoo_cursor *cursor,
		int action, uint32_t window, int b, const char *ref);
bool sheet_qooer_removable(struct qoo_server *server, struct qoo_cursor *by,
		struct qoo_cursor *about);
void sheet_offer(struct sheet_row *row, enum qoo_level level, bool window);
void sheet_who_is(struct sheet_row *row, struct qoo_person *who);
void sheet_color_of(struct sheet_row *row, uint32_t rgb);
struct qoo_output *sheet_screen_of(struct qoo_server *server, const char *name);
struct qoo_output *sheet_hangs_from(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by);
bool sheet_zoom_here(const struct qoo_sheet *sheet, struct qoo_cursor *by);
int sheet_backdrop_of(struct qoo_output *home);
void sheet_about_words(struct qoo_person *who, struct qoo_cursor *by, const char *more,
		bool brief, char *text, size_t size);
int sheet_open_windows(struct qoo_server *server);
void sheet_permission_list(struct qoo_sheet *sheet, struct qoo_cursor *by);
bool sheet_build_menu(struct qoo_sheet *sheet, struct qoo_cursor *cursor);

/* settings.c */
const char *sheet_setting_or_env(struct qoo_server *server, const char *key,
		const char *env);
const char *sheet_mod_name(struct qoo_server *server);
bool sheet_page_for(struct qoo_cursor *cursor, int page);
void sheet_build_settings(struct qoo_sheet *sheet, struct qoo_cursor *cursor);
void sheet_run_setting(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row);
void sheet_set_page(struct qoo_launcher *launcher, int page);

/* lend.c */
void sheet_lend_leave(struct qoo_server *server, struct qoo_sheet *sheet);
void sheet_build_lend(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by);
bool sheet_run_lend(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row);

/* sheetdraw.c */
const char *sheet_notice_label(struct qoo_sheet *sheet, struct sheet_row *row);
bool sheet_page_box(struct qoo_sheet *sheet, int page, struct wlr_box *box);
int sheet_foot_height(const struct qoo_sheet *sheet);
const char *sheet_choice_note(const struct qoo_sheet *sheet, const struct sheet_row *row);
void sheet_layout(struct qoo_launcher *launcher, int *width, int *height);
struct wlr_box sheet_snap_cell_box(const struct qoo_sheet *sheet, int cell);
void sheet_choice_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		int cell, struct wlr_box *box);
void sheet_tail_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		struct wlr_box *box);

/* sheetact.c */
bool sheet_permissions_run(struct qoo_launcher *launcher, const struct sheet_row *row);
bool sheet_find_homes(struct qoo_launcher *launcher);
bool sheet_cancel_forget(struct qoo_launcher *launcher);
bool sheet_run(struct qoo_launcher *launcher, int action,
		const struct sheet_row *from);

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

/* ---- what the rows say --------------------------------------------------- */

bool sheet_is_lent(struct qoo_server *server, struct qoo_cursor *cursor) {
	return qoo_lent(cursor) != NULL;
}

/* What a row of the window menu does, may this cursor do that? For one that is
 * lent the control socket's own rules decide, about the same thing put as a
 * command, so that the menu is no way round them. */
bool sheet_may_do(struct qoo_server *server, struct qoo_cursor *cursor,
		int action, uint32_t window, int b, const char *ref) {
	struct qoo_grant *grant = qoo_lent(cursor);
	if (action == ACT_WIN_LEVEL || action == ACT_WIN_UNSAY) {
		return !grant && qoo_cursor_admin(cursor);
	} else if (action == ACT_WIN_SHARE) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, window);
		return !grant && toplevel && (qoo_window_sharer(cursor->who, toplevel) ||
			(qoo_cursor_admin(cursor) && toplevel->output && toplevel->output->home &&
			toplevel == qoo_window_whole(toplevel) && !qoo_home_untold(cursor, toplevel)));
	} else if (action == ACT_WIN_NEAR) { // (it is only how they look at it)
		return qoo_own_near_can(cursor, qoo_toplevel_by_id(server, window));
	} else if (!grant) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, window);
		struct qoo_output *to = action == ACT_WIN_SEND_SCREEN ? qoo_output_by_name(server, ref) :
			action == ACT_WIN_SEND_PLACE ? sheet_screen_of(server, ref) : toplevel ? toplevel->output : NULL;
		if (toplevel && !qoo_window_carry(cursor, toplevel, to)) {
			return false;
		}
		/* (Nor is anything put where they may not be themselves.) */
		return toplevel && qoo_may(cursor, toplevel, action == ACT_WIN_CLOSE ||
			action == ACT_WIDGET ? QOO_CLOSE : QOO_MOVE) &&
			(action != ACT_WIN_STICKY || toplevel->sticky || !qoo_cursor_restricted(cursor)) &&
			(action != ACT_WIN_SEND_DESK || qoo_desktop_open_to(to, b, cursor)) &&
			(action != ACT_WIN_SEND_PLACE || (to && b >= 0 && b < to->ndesktops &&
			!to->desktop_owner[b] && qoo_desktop_open_to(to, b, cursor))) &&
			(action != ACT_WIN_SEND_SCREEN || !to ||
			qoo_desktop_open_to(to, qoo_output_front(to), cursor));
	}
	char line[120];
	switch (action) {
	case ACT_WIN_MAX:
	case ACT_WIN_TILE: snprintf(line, sizeof(line), "tile %u", window); break;
	case ACT_WIN_FULL: snprintf(line, sizeof(line), "fullscreen %u", window); break;
	case ACT_WIN_TOP: snprintf(line, sizeof(line), "pin %u top", window); break;
	case ACT_WIN_STICKY: snprintf(line, sizeof(line), "pin %u desktops", window); break;
	case ACT_WIN_MIN: snprintf(line, sizeof(line), "minimize %u", window); break;
	case ACT_WIDGET: // (what it does itself, and is asked to as whoever chose it)
	case ACT_WIN_CLOSE: snprintf(line, sizeof(line), "close %u", window); break;
	case ACT_WIN_SEND_DESK:
		snprintf(line, sizeof(line), "send %u desktop %d", window, b + 1);
		break;
	case ACT_WIN_SEND_SCREEN:
		snprintf(line, sizeof(line), "send %u screen %s", window, ref);
		break;
	default: return false;
	}
	const char *code;
	return qoo_grant_check(server, grant->id, line, &code) == NULL;
}

/* A cursor nobody is holding, which can go without taking anything along. */
bool sheet_qooer_removable(struct qoo_server *server, struct qoo_cursor *by,
		struct qoo_cursor *about) {
	return about != by && about->id != 1 && !qoo_cursor_has_devices(about) &&
		!sheet_is_lent(server, about) && qoo_cursor_count(server) > 1;
}

static void add_grant_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_grant *grant, struct qoo_cursor *lent, bool self) {
	struct sheet_row *row;
	if (!self) { // (or they could not undo it)
		row = sheet_add_item(sheet, "pause", "Paused", ACT_Q_PAUSE);
		row->a = lent->who->id;
		row->check = grant->paused;
		row->stay = true;
	}
	if (grant->own_cursor && !grant->guest &&
			wl_list_length(&server->outputs) > 1) {
		row = sheet_add_item(sheet, "screen", "Kept to", ACT_Q_SCREEN);
		row->a = lent->who->id;
		row->stay = true;
		if (lent->fence && lent->fence->home) {
			qoo_home_words(lent->fence, sheet->launcher->cursor, row->value, sizeof(row->value), true);
		} else {
			snprintf(row->value, sizeof(row->value), "%s",
				lent->fence ? lent->fence->wlr_output->name : "Any screen");
		}
	}
	row = sheet_add_item(sheet, "end", self ? "Leave" : grant->guest ?
		"Show them out" : "End the loan",
		ACT_Q_END);
	row->a = lent->who->id;
	row->danger = true;
}

/* ---- who may do what ------------------------------------------------------ */

/* What there is to switch for somebody, with `level` as it is now. */
void sheet_offer(struct sheet_row *row, enum qoo_level level, bool window) {
	row->ncans = row->nchoices = qoo_cans_of(window, row->cans);
	row->level = level;
	row->on = 0;
	for (int cell = 0; cell < row->ncans; cell++) {
		snprintf(row->choice[cell], sizeof(row->choice[0]), "%s", qoo_cans[row->cans[cell]].word);
		row->on |= qoo_level_on_for(level, row->cans[cell]) ? 1u << cell : 0;
	}
}

/* A row that says what somebody may do, and lets that be said: `level` it is now,
 * `said` in so many words or because of something else. What was said can be taken
 * back; what they may do is then as it would be. */
static struct sheet_row *add_level(struct qoo_sheet *sheet, const char *id,
		const char *label, int action, enum qoo_level level, bool said) {
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, id, label, action, none);
	row->levels = LEVELS;
	sheet_offer(row, level, action == ACT_WIN_LEVEL);
	row->implied = !said;
	if (said) {
		snprintf(row->tail, sizeof(row->tail), "Reset");
		row->tail_action = action == ACT_WIN_LEVEL ? ACT_WIN_UNSAY : ACT_DESK_UNSAY;
		row->plain_tail = true;
	}
	return row;
}

void sheet_who_is(struct sheet_row *row, struct qoo_person *who) {
	row->a = who->id;
	row->swatch = true;
	row->agent = who->agent;
	memcpy(row->color, who->color, sizeof(row->color));
	for (int cell = 0; cell < row->ncans; cell++) {
		const char *why = qoo_can_never(who, row->cans[cell], row->action == ACT_WIN_LEVEL);
		if (why) {
			row->not |= 1u << cell;
			snprintf(row->never, sizeof(row->never), "%s", why);
		}
	}
}

/* What somebody may do unless something else was said. */
static struct sheet_row *add_usual(struct qoo_sheet *sheet, const char *id,
		const char *label, struct qoo_person *who) {
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, id, label, ACT_Q_LEVEL, none);
	enum qoo_level level = who->level & who->most;
	row->levels = LEVELS_OWN;
	sheet_offer(row, level, false);
	sheet_who_is(row, who);
	snprintf(row->hint, sizeof(row->hint), "%s · %s  ›",
		who->entry == QOO_ENTRY_OUT ? "If let in" : "Permissions", qoo_level_short(level));
	return row;
}

/* Is there anything to say about them: are they here, or known by name? */
static bool is_somebody(struct qoo_person *who) {
	return (who->stays && who->entry == QOO_ENTRY_IN) || qoo_person_cursor(who) || qoo_audience_of(who);
}

/* In words, why somebody may do with a window what they may. */
static const char *why_words(enum qoo_why why) {
	return why == QOO_WHY_OPENED ? "opened it" :
		why == QOO_WHY_WINDOW_ALL ? "as for everyone" : why == QOO_WHY_DESKTOP ||
		why == QOO_WHY_DESKTOP_ALL ? "as on this desktop" :
		why == QOO_WHY_SHARED ? "as it is shared" : why == QOO_WHY_PERSON ? "by default" : why == QOO_WHY_KEPT ? "for now" : "";
}

/* Everybody, and then one by one: what they may do with a window or, with none,
 * with what is on a desktop. (Of an admin there is nothing to say.) */
static void add_who_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_person *by, struct qoo_toplevel *toplevel, struct qoo_output *output,
		int desktop) {
	int action = toplevel ? ACT_WIN_LEVEL : ACT_DESK_LEVEL;
	const struct qoo_access *access = toplevel ? &toplevel->access :
		&output->desktop_access[desktop];
	struct qoo_person *owner = output && output->home ? qoo_home_owner(output) : NULL;
	bool home = output && output->home;
	sheet_add_header(sheet, toplevel ? "Who may do what with it" : home ? "Share this desktop" :
		"Who may do what on it");
	enum qoo_level usual = toplevel ? qoo_level_everyone(toplevel) : qoo_level_chosen(server, false);
	enum qoo_level all = toplevel ? qoo_window_said(by, toplevel, 0) : access->everyone;
	all = home && all == QOO_NOTHING ? QOO_UNSAID : all; // (which it is by itself)
	struct sheet_row *row = add_level(sheet, "who-everyone", "Everyone", action,
		access->everyone ? access->everyone : usual, all != QOO_UNSAID);
	row->window = toplevel ? toplevel->id : 0;
	if (home && access->everyone <= QOO_NOTHING) {
		snprintf(row->value, sizeof(row->value), "not shared");
	}
	struct qoo_person *who;
	/* (Nothing said for everyone: then it is what they all may, if that is the
	 * same for all.) */
	enum qoo_level first = QOO_UNSAID;
	wl_list_for_each(who, &server->people, link) {
		if (who == by || !is_somebody(who) || all || who->admin || home ||
				who->outside) { // (a guest has what was said of them, and no more)
			continue;
		}
		enum qoo_level level = toplevel ? qoo_level_of(who, toplevel, NULL) :
			qoo_level_on(who, output, desktop, NULL);
		if (!first) {
			sheet_offer(row, level, toplevel != NULL);
		} else if (level != first) {
			/* Each switch changes the default. Showing them all off would
			 * mean pressing See to turn it on could hide the window. */
			sheet_offer(row, usual, toplevel != NULL);
			snprintf(row->value, sizeof(row->value), "default · varies by person");
			break;
		}
		first = level;
	}
	bool admins = false;
	wl_list_for_each(who, &server->people, link) {
		if (who == by || !is_somebody(who) || (home && !who->admin &&
				(who == owner || who->agent || who->outside))) {
			continue; // (an agent is lent a cursor there, and a guest shown a desktop)
		} else if (who->admin) {
			admins = true;
			continue;
		}
		char id[48];
		enum qoo_why why;
		enum qoo_level said = toplevel ? qoo_window_said(by, toplevel, who->id) :
			qoo_access_said(access, who->id);
		enum qoo_level level = toplevel ? qoo_level_of(who, toplevel, &why) :
			qoo_level_on(who, output, desktop, &why);
		said = why == QOO_WHY_KEPT ? QOO_UNSAID : said; // (it does not count for now)
		snprintf(id, sizeof(id), "who-%u", who->id);
		row = add_level(sheet, id, who->name, action, level, said != QOO_UNSAID);
		sheet_who_is(row, who);
		row->window = toplevel ? toplevel->id : 0;
		snprintf(row->value, sizeof(row->value), "%s", said ? "" :
			home && level <= QOO_NOTHING ? "not shared" :
			!toplevel && why == QOO_WHY_DESKTOP_ALL ? "as for everyone" : why_words(why));
	}
	if (admins) {
		char line[200] = "Admins";
		if (owner && owner != by && !owner->admin) {
			snprintf(line, sizeof(line), "%.90s and admins", qoo_person_called(owner));
		}
		strcat(line, " may do everything, whatever it says here.");
		sheet_add_text(sheet, line);
	}
}

void sheet_color_of(struct sheet_row *row, uint32_t rgb) {
	row->swatch = rgb != 0;
	row->color[0] = ((rgb >> 16) & 0xff) / 255.0f;
	row->color[1] = ((rgb >> 8) & 0xff) / 255.0f;
	row->color[2] = (rgb & 0xff) / 255.0f;
}

/* The screen that is called that, if it is on; or the desktop of somebody's own. (What is
 * called that is only for finding it again. It is not to be read by anybody.) */
struct qoo_output *sheet_screen_of(struct qoo_server *server, const char *name) {
	struct qoo_output *output = qoo_place_by_name(server, name);
	return output && !wlr_box_empty(&output->box) ? output : NULL;
}

/* The one that a list or menu hangs from. Somebody with a screen of their own has
 * another before them when they have been moved to that. */
struct qoo_output *sheet_hangs_from(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = sheet_screen_of(server, sheet->output), *at = NULL;
	if (by && by->own) {
		qoo_cursor_desktop(by, &at);
		return at == output ? output : NULL;
	}
	return output;
}

/* Is that desktop the one that whoever asks has before them? (Somebody with a
 * screen of their own, or a program that is kept to a desktop, may be on another
 * than the main screen shows.) */
static bool before_them(struct qoo_cursor *by, struct qoo_output *output, int d) {
	struct qoo_output *at = NULL;
	return by && (by->own || qoo_cursor_view(by)) ? qoo_cursor_desktop(by, &at) == d && at == output :
		d == output->desktop && !(by && output->home); // (at a monitor: see visit.c)
}

/* The percentage belongs to one view. Check again at the press, in case
 * the bar has not yet caught up with a change of screen or desktop. */
bool sheet_zoom_here(const struct qoo_sheet *sheet, struct qoo_cursor *by) {
	if (!by || !by->own || by->server->locked || sheet->kind != SHEET_MENU ||
			sheet->menu != MENU_ZOOM || sheet->launcher->cursor != by) {
		return false;
	}
	struct qoo_output *output = sheet_screen_of(by->server, sheet->output);
	int d = sheet->desktop;
	return output && !output->going && output->serial == sheet->zoom_screen &&
		qoo_plane_on(output, d) && before_them(by, output, d) &&
		qoo_desktop_open_to(output, d, by);
}

static bool build_zoom(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	if (!sheet_zoom_here(sheet, by)) {
		return false;
	}
	struct sheet_row *in = sheet_add_item(sheet, "zoom-in", "Zoom in", ACT_ZOOM_IN);
	struct sheet_row *out = sheet_add_item(sheet, "zoom-out", "Zoom out", ACT_ZOOM_OUT);
	in->stay = out->stay = true;
	in->disabled = !qoo_own_can_step(by, 1);
	out->disabled = !qoo_own_can_step(by, -1);
	sheet_add_item(sheet, "zoom-reset", "100%", ACT_ZOOM_RESET);
	sheet_add_item(sheet, "zoom-all", "Show all", ACT_ZOOM_ALL);
	return true;
}

/* A snapshot. A new message does not slide a different action under a finger. */
static bool build_notices(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	uint64_t versions[QOO_RECENT];
	int count = qoo_notice_open(by, versions);
	snprintf(sheet->title, sizeof(sheet->title), "Notifications");
	if (!count) {
		sheet_add_text(sheet, "No recent notifications");
		return true;
	}
	sheet->through = versions[0];
	sheet_add_item(sheet, "clear", "Clear", ACT_CLEAR_NOTICES);
	for (int i = 0; i < count; i++) {
		char id[32];
		snprintf(id, sizeof(id), "notice-%d", i + 1);
		sheet_add_sep(sheet);
		struct sheet_row *row = sheet_add_item(sheet, id, "", ACT_NOTICE);
		row->notice = versions[i];
		qoo_notice_read(by, row->notice, &row->press);
		qoo_notice_time(by, row->notice, row->value, sizeof(row->value));
		row->disabled = row->press != NOTICE_CLICK && row->press != NOTICE_VISIT;
	}
	return true;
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
	int w = sheet->cw - 24, tw;
	qoo_text_size(FONT_SMALL, row->value, 0, &tw, NULL);
	if (tw > w / 2) tw = w / 2;
	if (cr && tw) {
		qoo_text_draw(cr, FONT_SMALL, row->value, x + w - tw, y + 1, tw, dim_color);
	}
	int h = qoo_text_block(cr, FONT, text, x, y, w - tw - 6, 2416,
		row->disabled ? dim_color : text_color);
	if (body) {
		h += 4;
		h += qoo_text_block(cr, FONT_SMALL, body + 1, x, y + h, w, 2416, dim_color);
	}
	return h;
}

/* The widgets on a desktop: they have no name in the bar, and one can be under a window. */
static void add_widget_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by, struct qoo_output *output, int desktop) {
	bool any = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		if (!toplevel->widget || !toplevel->mapped || toplevel->output != output ||
				(toplevel->desktop != desktop && !toplevel->sticky) || !qoo_sees(by, toplevel)) {
			continue;
		}
		if (!any) {
			sheet_add_header(sheet, "Widgets here");
		}
		any = true;
		char id[48];
		snprintf(id, sizeof(id), "widget-%u", toplevel->id);
		struct sheet_row *row = sheet_add_item(sheet, id, qoo_toplevel_title(toplevel), ACT_LIST_MENU);
		row->window = toplevel->id;
		row->disabled = !qoo_may_touch(by, toplevel);
	}
	if (qoo_widgets_there(server) && !sheet_is_lent(server, by) && by &&
			qoo_may_open_on(by->who, output, desktop)) {
		if (!any) {
			sheet_add_sep(sheet);
		}
		sheet_add_item(sheet, "widget-add", "Add a widget…", ACT_WIDGET_ADD);
	}
}

/* What can be done with a widget, besides what goes for any window: what it says itself. */
static void add_widget_items(struct qoo_sheet *sheet, struct qoo_toplevel *toplevel) {
	const char *menu = qoo_widget_menu(toplevel);
	char *copy = menu ? strdup(menu) : NULL, *rest = copy, *line;
	bool any = false;
	for (int most = 24; most > 0 && (line = strsep(&rest, "\n")); most--) { // (qoo's own have to fit)
		char *label = strchr(line, '=');
		if (!label || !label[1]) {
			continue;
		}
		*label++ = '\0';
		char id[48];
		snprintf(id, sizeof(id), "do-%s", line);
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_WIDGET);
		snprintf(row->ref, sizeof(row->ref), "%s", line);
		any = true;
	}
	free(copy);
	if (any) {
		sheet_add_sep(sheet);
	}
	sheet_add_item(sheet, "every-desktop", "On every desktop", ACT_WIN_STICKY)->check =
		toplevel->sticky;
	sheet_add_item(sheet, "on-top", "Above the windows", ACT_WIN_TOP)->check = toplevel->on_top;
	if (!toplevel->hands) {
		struct sheet_row *row = sheet_add_item(sheet, "do-window", "A window again", ACT_WIDGET);
		snprintf(row->ref, sizeof(row->ref), "window");
	}
}

/* Which of the built-in backgrounds a desktop of somebody's own has: -1, the one that all
 * have. */
int sheet_backdrop_of(struct qoo_output *home) {
	for (int i = 0; home->home_backdrop[0] && i < qoo_backdrop_count(); i++) {
		if (!strcmp(qoo_backdrop_id(i), home->home_backdrop)) {
			return i;
		}
	}
	return -1;
}

static bool build_desktop_menu(struct qoo_sheet *sheet,
		struct qoo_server *server, struct qoo_cursor *by) {
	struct qoo_output *output = sheet_screen_of(server, sheet->output);
	int d = sheet->desktop;
	if (!output || d < 0 || d >= output->ndesktops) {
		return false;
	}
	bool home = output->home && !output->desktop_owner[d];
	bool manage = home && qoo_home_owner(output) && qoo_home_manage(by, output);
	sheet->home_of = output->home && qoo_home_owner(output) ? qoo_home_owner(output)->id : 0;
	if (output->home) {
		char called[80], whose[128];
		qoo_desktop_words(output, d, by, called, sizeof(called), true);
		qoo_home_words(output, by, whose, sizeof(whose), true);
		bool same = !strcmp(called, whose);
		if (!same) {
			qoo_home_words(output, by, whose, sizeof(whose), false);
		}
		snprintf(sheet->title, sizeof(sheet->title), "%.40s%s%.80s", same ? "" : called, same ? "" :
			"  ·  ", whose);
	} else if (output->desktop_names[d][0]) {
		snprintf(sheet->title, sizeof(sheet->title), "%s  ·  desktop %d",
			output->desktop_names[d], d + 1);
	} else {
		snprintf(sheet->title, sizeof(sheet->title), "Desktop %d", d + 1);
	}
	bool own = by && by->own, admin = qoo_cursor_admin(by);
	bool there = before_them(by, output, d);
	/* (Whoever is there already and has nothing to say about it gets the way back.) */
	struct qoo_output *back = output->home && !manage && there && own ? qoo_home_of(by->who) : NULL;
	struct qoo_output *main = there && by && by->visits ? qoo_cursor_desks(by) : NULL;
	struct sheet_row *row = sheet_add_item(sheet, back || main ? "back" : "go", main ? "Back to the main screen" :
		back ? "Back to your own desktop" : there ? "You’re here" : "Go to this desktop", ACT_DESK_GO);
	row->disabled = there && !back && !main;
	if (home && !manage && qoo_home_owner(output)) {
		char line[120];
		snprintf(line, sizeof(line), "Shared with you  ·  %s",
			qoo_level_short(qoo_level_on(by->who, output, d, NULL)));
		sheet_add_text(sheet, line);
	} else if (home && manage && qoo_home_owner(output) == by->who && !qoo_home_shared(output)) {
		sheet_add_text(sheet, "Only you and admins can see what is here.");
	}
	if (output->home ? manage : admin) {
		if (!output->home || qoo_home_owner(output) == by->who) {
			sheet_add_item(sheet, "rename", "Rename…", ACT_DESK_RENAME); // (only they see what it is called)
		}
		row = sheet_add_item(sheet, "colour", "Colour", ACT_DESK_COLOR);
		row->stay = true;
		sheet_color_of(row, output->desktop_color[d]);
		snprintf(row->value, sizeof(row->value), "%s",
			output->desktop_color[d] ? "" : "none");
		row = sheet_add_item(sheet, "infinite", "Infinite: no edges, zoom in and out",
			ACT_DESK_INFINITE);
		row->check = output->planes[d].on;
		row->disabled = output->desktop_owner[d] != 0;
	}
	if (manage) {
		row = sheet_add_item(sheet, "background", "Background", ACT_DESK_BACKDROP);
		row->stay = true;
		int style = sheet_backdrop_of(output);
		snprintf(row->value, sizeof(row->value), "%s", style < 0 ? "as everywhere" :
			qoo_backdrop_label(style));
	}
	if (output->planes[d].on && there) {
		double zoom = own ? qoo_own_zoom(by) : output->planes[d].zoom;
		sheet_add_item(sheet, "fit", zoom == 1 ? "See all of it" : "Back to 100%",
			ACT_DESK_FIT);
	}
	if (admin && !output->home) {
		row = sheet_add_item(sheet, "add", "New desktop after this one", ACT_DESK_ADD);
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	if (!admin || home) {
		// (how the desktops are is for an admin to say, and one's own stays)
	} else if (output->desktop_owner[d]) {
		row = sheet_add_item(sheet, "remove", "Leave full screen", ACT_WIN_FULL);
		row->a = output->desktop_owner[d];
	} else {
		row = sheet_add_item(sheet, "remove", "Remove this desktop", ACT_DESK_REMOVE);
		row->danger = true;
		row->disabled = !qoo_desktop_removable(output, d);
	}
	/* (One made for a full-screen window: what goes for that window.) */
	struct qoo_toplevel *owner =
		qoo_toplevel_by_id(server, output->desktop_owner[d]);
	if (manage || (admin && !home && (owner || !output->desktop_owner[d]))) {
		add_who_rows(sheet, server, by->who, owner, output, d);
	}
	add_widget_rows(sheet, server, by, output, d);
	sheet_add_sep(sheet);
	if (admin && (!output->home || qoo_home_owner(output))) {
		sheet_add_item(sheet, "share", "Lend a cursor to an agent…", ACT_OPEN_AGENTS);
	}
	if (!output->home) {
		sheet_add_item(sheet, "settings", admin ? "Desktop settings…" : "Who is here…", ACT_OPEN_SETTINGS);
	}
	for (int i = 0; i < sheet->nrows; i++) {
		row = &sheet->rows[i];
		snprintf(row->ref, sizeof(row->ref), "%s", sheet->output);
		row->b = row->action == ACT_OPEN_SETTINGS ? PAGE_DESKTOPS : d;
		if (row->action == ACT_WIN_FULL) {
			row->window = row->a;
		} else if (!strcmp(row->id, "back")) {
			snprintf(row->ref, sizeof(row->ref), "%s", (main ? main : back)->wlr_output->name);
			row->b = main ? qoo_output_front(main) : 0;
		}
	}
	return true;
}

/* How many windows are there, for the end of its row. */
static void windows_there(struct sheet_row *row, struct qoo_cursor *by, struct qoo_output *output,
		int desktop) {
	int n = qoo_desktop_count(by, output, desktop, row->value, sizeof(row->value));
	enum qoo_level level = output->home && by && by->who != qoo_home_owner(output) ?
		qoo_level_on(by->who, output, desktop, NULL) : QOO_ALL;
	if (!qoo_has(level, QOO_MOVE) && !qoo_has(level, QOO_USE) && !qoo_has(level, QOO_CLOSE) &&
			!qoo_has(level, QOO_OPEN)) {
		snprintf(row->value + n, sizeof(row->value) - (size_t)n, "  ·  %s",
			qoo_has(level, QOO_SEE) ? "look only" : "a grey box");
	}
}

/* A row for each desktop of a screen, or of somebody's own. Returns which row of all is of
 * the one that they have before them, if one of these is, and else `here`. */
static int add_places(struct qoo_sheet *sheet, struct qoo_cursor *by, struct qoo_output *output,
		int here) {
	for (int d = 0; d < output->ndesktops; d++) {
		if (!qoo_desktop_open_to(output, d, by)) {
			continue;
		}
		char id[48], label[160];
		snprintf(id, sizeof(id), !output->home ? "desktop-%d" : qoo_home_owner(output) == by->who ?
			"home-%d" : "visit-%d", d + 1);
		if (output->home && !output->desktop_owner[d] && qoo_home_owner(output) == by->who) {
			qoo_desktop_label(output, d, label, sizeof(label));
		} else {
			qoo_desktop_words(output, d, by, label, sizeof(label), true);
		}
		here = before_them(by, output, d) ? sheet->nrows : here;
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_DESK_GO);
		row->b = d;
		snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		sheet_color_of(row, output->desktop_color[d]);
		windows_there(row, by, output, d);
	}
	return here;
}

/* What the bar has no room for (panel.c): the desktops of a screen, */
static bool build_desktop_list(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = by && by->own ? qoo_cursor_desks(by) : sheet_hangs_from(sheet, server, by);
	if (!output || strcmp(output->wlr_output->name, sheet->output)) {
		return false;
	}
	int here = -1;
	struct sheet_row *row;
	struct qoo_output *own = by && by->own ? qoo_home_of(by->who) : NULL, *at = NULL;
	if (own) { // (theirs is the first, as in the bar)
		here = add_places(sheet, by, own, here);
	}
	if (by && by->own) {
		qoo_cursor_desktop(by, &at);
	}
	bool theirs = at && at->home && at != own;
	here = theirs ? add_places(sheet, by, at, here) : here;
	if (by && qoo_homes_for(by, NULL, 0) > theirs) {
		sheet_add_item(sheet, "homes", "Desktops of others…", ACT_LIST_HOMES);
	}
	if (sheet->nrows) {
		sheet_add_sep(sheet);
	}
	here = add_places(sheet, by, output, here);
	if (here >= 0 && !sheet_is_lent(server, by)) {
		sheet_add_sep(sheet);
		struct qoo_output *on = sheet_screen_of(server, sheet->rows[here].ref);
		row = sheet_add_item(sheet, "this", own && on == own ? "Settings and sharing…" : on && on->home &&
			!qoo_home_manage(by, on) ? "About this desktop…" : qoo_cursor_admin(by) ?
			"More for this desktop…" : "This desktop and people…", ACT_LIST_DESKTOP);
		row->b = sheet->rows[here].b;
		snprintf(row->ref, sizeof(row->ref), "%s", sheet->rows[here].ref);
		// A home's settings are for sharing it. The people are reached separately.
		if (on && on->home) {
			sheet_add_item(sheet, "people", qoo_cursor_admin(by) ? "All qooers…" : "Who is here…", ACT_OPEN_QOOERS);
		}
	}
	sheet_add_item(sheet, "notices", "Notifications…", ACT_NOTICES);
	if (qoo_cursor_admin(by) && !sheet_is_lent(server, by)) {
		row = sheet_add_item(sheet, "add", "New desktop", ACT_DESK_ADD);
		row->b = output->ndesktops - 1;
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	for (int i = 0; i < sheet->nrows; i++) {
		if (!sheet->rows[i].ref[0]) {
			snprintf(sheet->rows[i].ref, sizeof(sheet->rows[i].ref), "%s", sheet->output);
		}
	}
	sheet->here = here;
	return sheet->nrows > 0;
}

/* those that are somebody else's own and that they may go to, */
static bool build_home_list(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_output *homes[SHEET_MAX_ROWS - 8];
	int most = (int)(sizeof(homes) / sizeof(homes[0])), n = qoo_homes_for(by, homes, most);
	sheet->here = -1;
	if (!n) {
		return false;
	}
	snprintf(sheet->title, sizeof(sheet->title), "Desktops of others");
	if (n >= 10 || sheet->find[0]) {
		struct sheet_row *field = sheet_add_field(sheet, "find", "", sheet->find, "Find people", ACT_NONE);
		if (sheet->find[0]) {
			strcpy(field->tail, "Clear");
			field->tail_action = ACT_CLEAR_FIND;
			field->plain_tail = true;
		}
	}
	for (int i = 0; i < n && i < most; i++) {
		if (!qoo_name_matches(sheet->find, qoo_home_owner_name(homes[i]))) continue;
		struct qoo_person *owner = qoo_home_owner(homes[i]);
		char id[48];
		snprintf(id, sizeof(id), owner ? "home-of-%u" : "home-left-%u", owner ? owner->id :
			homes[i]->serial);
		if (before_them(by, homes[i], qoo_cursor_desktop(by, NULL))) {
			sheet->here = sheet->nrows;
		}
		struct sheet_row *row = sheet_add_item(sheet, id, qoo_home_owner_name(homes[i]), ACT_DESK_GO);
		snprintf(row->ref, sizeof(row->ref), "%s", homes[i]->wlr_output->name);
		windows_there(row, by, homes[i], 0);
		if (owner) {
			row->swatch = true;
			memcpy(row->color, owner->color, sizeof(row->color));
		}
	}
	if (n > most) {
		sheet_add_text(sheet, "There are more. The page of somebody in Qooers has a way to theirs.");
	} else if (sheet->find[0] && sheet->nrows == 1) {
		sheet_add_text(sheet, "No desktops match that name.");
	} else if (!qoo_cursor_admin(by)) {
		sheet_add_text(sheet, "These are shared with you.");
	}
	return true;
}

/* and the windows on the one that they have before them. */
static bool build_window_list(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_toplevel *windows[QOO_LISTED_MAX];
	/* (Of the bar it hangs from, wherever their pointer has gone since.) */
	struct qoo_output *output = sheet_hangs_from(sheet, by->server, by);
	int n = output ? qoo_panel_list(by, output, windows, QOO_LISTED_MAX) : 0;
	sheet->here = -1;
	for (int i = 0; i < n; i++) {
		char id[48];
		snprintf(id, sizeof(id), "window-%u", windows[i]->id);
		sheet->here = by->focus == windows[i] ? sheet->nrows : sheet->here;
		struct sheet_row *row = sheet_add_item(sheet, id, qoo_toplevel_title(windows[i]),
			ACT_LIST_WINDOW);
		const char *app_id = windows[i]->xdg_toplevel->app_id;
		row->window = windows[i]->id;
		row->disabled = !qoo_may_touch(by, windows[i]);
		snprintf(row->app, sizeof(row->app), "%s", app_id && app_id[0] ? app_id : "?");
		if (row->disabled) {
			snprintf(row->value, sizeof(row->value), "view only");
			continue;
		} else if (windows[i]->minimized) {
			snprintf(row->value, sizeof(row->value), "minimized");
		}
		snprintf(row->tail, sizeof(row->tail), "More");
		row->tail_action = ACT_LIST_MENU;
		row->plain_tail = true;
	}
	return n > 0;
}

static void terms_renumber(struct qoo_terms *terms, struct qoo_output *output,
		int index, int by) {
	if (terms->desktop >= index && !strcmp(terms->screen, output->wlr_output->name)) {
		terms->desktop = by < 0 && terms->desktop == index ? -2 : terms->desktop + by;
	}
}

/* A desktop of this screen has come, or gone: menus that are open go on being
 * about the one they were opened for. */
void qoo_sheet_renumber(struct qoo_output *output, int index, int by) {
	qoo_notices_renumber(output, index, by);
	struct qoo_cursor *cursor;
	for (int i = 0; i < output->server->ninstalls; i++) {
		terms_renumber(&output->server->installs[i].terms, output, index, by);
	}
	wl_list_for_each(cursor, &output->server->cursors, link) {
		struct qoo_sheet *sheet = cursor->launcher ? cursor->launcher->sheet : NULL;
		if (!sheet) {
			continue;
		}
		terms_renumber(&sheet->terms, output, index, by);
		const char *screen = output->wlr_output->name;
		if (!strcmp(sheet->output, screen) && sheet->desktop >= index) {
			if (sheet->kind == SHEET_MENU && sheet->menu == MENU_ZOOM) {
				sheet->desktop = -1; // the bar will close it on the next redraw
			} else {
				sheet->desktop = by < 0 && sheet->desktop == index ? -1 :
					sheet->desktop + by;
			}
		}
		for (int i = 0; i < sheet->nrows; i++) {
			struct sheet_row *row = &sheet->rows[i];
			struct qoo_toplevel *window = row->action == ACT_WIN_SEND_DESK ?
				qoo_toplevel_by_id(output->server, row->a) : NULL;
			bool here = window ? window->output == output : !strcmp(row->ref, screen) &&
				((row->action >= ACT_DESK_GO && row->action <= ACT_DESK_LEVEL) ||
				row->action == ACT_LIST_DESKTOP || row->action == ACT_WIDGET_ADD ||
				row->action == ACT_Q_DESK || row->action == ACT_Q_ONLY ||
				row->action == ACT_WIN_SEND_PLACE);
			if (!here || row->b < index) {
				continue;
			} else if (by < 0 && row->b == index) {
				row->action = ACT_NONE;
				row->disabled = true;
			} else {
				row->b += by;
			}
			if (sheet->menu == MENU_DESKTOPS && row->action == ACT_DESK_GO) {
				/* (By which it is known when the list is made again.) */
				char *number = strrchr(row->id, '-');
				if (number) {
					snprintf(number + 1, sizeof(row->id) - (size_t)(number + 1 - row->id), "%d", row->b + 1);
				}
			} else if (sheet->menu == MENU_DESKTOPS && row->action == ACT_NONE) {
				row->id[0] = '\0';
			}
		}
	}
}

/* Same destinations in Mine and in the ordinary window menu. */
static bool destination(struct qoo_cursor *by, struct qoo_toplevel *window,
		struct qoo_output *desks, int d) {
	return sheet_may_do(by->server, by, ACT_WIN_SEND_PLACE, window->id, d, desks->wlr_output->name);
}

bool qoo_window_can_move_out(struct qoo_cursor *by, struct qoo_toplevel *window) {
	if (!by->own || !window->output || !window->output->home || window->sticky ||
			window->fullscreen) return false;
	struct qoo_output *desks = qoo_cursor_desks(by);
	for (int d = 0; desks && d < desks->ndesktops; d++) {
		if (destination(by, window, desks, d)) return true;
	}
	return false;
}

static void add_destinations(struct qoo_sheet *sheet, struct qoo_cursor *by,
		struct qoo_toplevel *window, struct qoo_output *desks) {
	bool said = false;
	for (int d = 0; desks && d < desks->ndesktops; d++) {
		if (!destination(by, window, desks, d)) continue;
		char id[48], label[96];
		qoo_desktop_words(desks, d, by, label, sizeof(label), true);
		snprintf(id, sizeof(id), "out-%d", d + 1);
		if (!said) {
			sheet_add_header(sheet, "Move to a shared desktop");
			sheet_add_text(sheet, "People there may see or use this window as soon as you move it.");
			said = true;
		}
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_WIN_SEND_PLACE);
		row->a = row->window = window->id;
		row->b = d;
		snprintf(row->ref, sizeof(row->ref), "%s", desks->wlr_output->name);
		if (sheet->moving && !qoo_may_open_on(by->who, desks, d)) {
			snprintf(row->value, sizeof(row->value), "Limited control");
		}
	}
}

static bool build_window_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, sheet->window);
	if (!toplevel || !toplevel->mapped) {
		return false;
	}
	snprintf(sheet->title, sizeof(sheet->title), "%s", qoo_toplevel_title(toplevel));
	if (sheet->moving) {
		if (!qoo_window_can_move_out(by, toplevel)) return false;
		add_destinations(sheet, by, toplevel, qoo_cursor_desks(by));
		if (sheet_may_do(server, by, ACT_WIN_SHARE, toplevel->id, 0, "")) {
			sheet_add_sep(sheet);
			struct sheet_row *back = sheet_add_item(sheet, "back", "‹  Back to sharing", ACT_WIN_SHARE);
			back->window = toplevel->id;
		}
		return true;
	}
	struct sheet_row *row;
	/* (On an infinite desktop there is no side of a screen to be put against, and
	 * nothing to maximize to. What it is all the same can be undone.) */
	struct qoo_output *at = NULL;
	int on = by && toplevel->sticky ? qoo_cursor_desktop(by, &at) : 0;
	bool plane = qoo_toplevel_on_plane(toplevel) || (!toplevel->fullscreen && at &&
		qoo_plane_on(at, on)); // (one on every desktop is on that too)
	if (by && by->own && (qoo_own_near(by) == toplevel->id ||
			qoo_own_near_can(by, toplevel))) {
		bool back = qoo_own_near(by) == toplevel->id;
		sheet_add_item(sheet, "near", back ? "Back to the view before" : "Fit to my screen",
			ACT_WIN_NEAR)->b = back; // (what it does is what it says)
		sheet_add_sep(sheet);
	}
	if (by && by->own) { // (the rest is no matter of their own screen)
		sheet_add_header(sheet, "For everyone who sees it");
	}
	if (toplevel->widget) {
		add_widget_items(sheet, toplevel);
	}
	if (!toplevel->widget && !toplevel->fullscreen && (!plane || toplevel->tile == QOO_TILE_MAXIMIZED)) {
		sheet_add_item(sheet, "maximize", toplevel->tile == QOO_TILE_MAXIMIZED ?
			"Restore" : "Maximize", ACT_WIN_MAX);
	}
	if (!toplevel->widget) {
		sheet_add_item(sheet, "fullscreen", toplevel->fullscreen ? "Leave full screen" :
			qoo_toplevel_full_apart(toplevel) ? "Full screen, on a separate desktop" :
			"Full screen", ACT_WIN_FULL);
	}
	if (!toplevel->widget && !toplevel->fullscreen && !plane) {
		row = sheet_add_row(sheet, ROW_SNAP, "snap", "");
		row->action = ACT_WIN_TILE;
		row->b = -1;
		for (int i = 0; i < SNAP_CELLS; i++) {
			if (snap_cells[i] == toplevel->tile) {
				row->b = i;
			}
		}
	}
	if (!toplevel->widget && (!plane || toplevel->on_top)) {
		sheet_add_sep(sheet);
		row = sheet_add_item(sheet, "on-top", "Keep on top", ACT_WIN_TOP);
		row->check = toplevel->on_top;
	}
	if (toplevel->sticky && !toplevel->widget) {
		row = sheet_add_item(sheet, "every-desktop", "On every desktop", ACT_WIN_STICKY);
		row->check = true;
		row->disabled = toplevel->fullscreen;
	}
	struct qoo_output *output = toplevel->output;
	if (output && !toplevel->sticky && !toplevel->fullscreen) {
		sheet_add_sep(sheet);
		for (int d = 0; d < output->ndesktops; d++) {
			if (d == toplevel->desktop || output->desktop_owner[d] ||
					!sheet_may_do(server, by, ACT_WIN_SEND_DESK, toplevel->id, d, "")) {
				continue;
			}
			char id[48], label[96], name[40];
			qoo_desktop_label(output, d, name, sizeof(name));
			snprintf(id, sizeof(id), "send-%d", d + 1);
			snprintf(label, sizeof(label), output->desktop_names[d][0] ?
				"Move to %s" : "Move to desktop %s", name);
			row = sheet_add_item(sheet, id, label, ACT_WIN_SEND_DESK);
			row->b = d;
		}
		/* (To a desktop of their own, and from there to the ones in the bar.) */
		struct qoo_output *own = by && by->own ? qoo_home_of(by->who) : NULL, *other,
			*desks = by && by->own && output->home ? qoo_cursor_desks(by) : NULL;
		if (own && own != output && sheet_may_do(server, by, ACT_WIN_SEND_PLACE, toplevel->id, 0,
				own->wlr_output->name)) {
			row = sheet_add_item(sheet, "send-home", "Move to your own desktop", ACT_WIN_SEND_PLACE);
			snprintf(row->ref, sizeof(row->ref), "%s", own->wlr_output->name);
		}
		add_destinations(sheet, by, toplevel, desks);
		wl_list_for_each(other, &server->outputs, link) {
			if (other == output || other == desks || !sheet_may_do(server, by, ACT_WIN_SEND_SCREEN,
					toplevel->id, 0, other->wlr_output->name)) {
				continue;
			}
			char id[48], label[96];
			snprintf(id, sizeof(id), "screen-%s", other->wlr_output->name);
			snprintf(label, sizeof(label), "Move to screen %s",
				other->wlr_output->name);
			row = sheet_add_item(sheet, id, label, ACT_WIN_SEND_SCREEN);
			snprintf(row->ref, sizeof(row->ref), "%s", other->wlr_output->name);
		}
	}
	/* A window switch alone cannot invite somebody onto a personal desktop.
	 * Mine offers both the move and the desktop, then the people who can visit. */
	bool share = by && sheet_may_do(server, by, ACT_WIN_SHARE, toplevel->id, 0, "");
	if (!sheet_is_lent(server, by) && qoo_cursor_admin(by) && !(share && output && output->home)) {
		add_who_rows(sheet, server, by->who, toplevel, NULL, 0);
	} else if (share) {
		sheet_add_sep(sheet);
		sheet_add_item(sheet, "share", "Share this window…", ACT_WIN_SHARE);
	}
	sheet_add_sep(sheet);
	if (!toplevel->widget) {
		sheet_add_item(sheet, "minimize", "Minimize", ACT_WIN_MIN);
		row = sheet_add_item(sheet, "close", "Close", ACT_WIN_CLOSE);
	} else {
		row = sheet_add_item(sheet, "remove", "Remove", ACT_WIDGET);
		snprintf(row->ref, sizeof(row->ref), "remove");
	}
	row->danger = true;
	for (int i = 0; i < sheet->nrows; i++) {
		row = &sheet->rows[i];
		if (row->action != ACT_WIN_LEVEL) { // (those are about somebody as well)
			row->a = row->window = toplevel->id;
		}
		if (row->action != ACT_NONE && row->action != ACT_WIN_LEVEL &&
				!sheet_may_do(server, by, row->action, row->a, row->b, row->ref)) {
			row->disabled = true;
		}
	}
	return true;
}

/* What there is to say about somebody in a word or two: where they are, what
 * they are here for. */
void sheet_about_words(struct qoo_person *who, struct qoo_cursor *by, const char *more,
		bool brief, char *text, size_t size) {
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	struct qoo_grant *grant = cursor ?
		qoo_grant_for_cursor(who->server, cursor->id) : NULL;
	struct qoo_output *at = NULL;
	int on = cursor ? qoo_cursor_desktop(cursor, &at) : 0;
	char where[96] = "";
	if (at && at->home && qoo_home_owner(at) == who) {
		snprintf(where, sizeof(where), "At home");
	} else if (at) {
		qoo_desktop_words(at, on, by, where, sizeof(where), true);
	}
	const char *screen = at && !at->home && wl_list_length(&who->server->outputs) > 1 ?
		at->wlr_output->name : NULL;
	const char *how = grant && grant->paused ? "paused" :
		!cursor && qoo_audience_of(who) ? "Look only" :
		who->owner ? (brief ? "owner" : "owner of this machine") :
		qoo_person_head(who) ? "the admin screen" :
		who->admin ? (brief ? "admin" : "admin: can change permissions") :
		who->agent ? grant && grant->view ? "looks only" : "" :
		!qoo_audience_of(who) && cursor && !qoo_cursor_has_devices(cursor) ?
		"no mouse or keyboard" : "";
	const char *from = grant && who->agent ? strstr(grant->label, " @ ") : NULL;
	/* (The end of it may be cut off: what tells the least is there.) */
	snprintf(text, size, "%s%s%s%s%s%s%s%s%s%s", who->entry == QOO_ENTRY_OUT ?
		"Is not let in" : !cursor && !qoo_audience_of(who) ? "Not here now" : where, screen ? " of " : "", screen ? screen : "",
		where[0] && how[0] ? "  ·  " : "", how,
		who->nkeeps && !who->admin ? "  ·  kept there" : "", more,
		from ? "  ·  from " : "", from ? from + 3 : "",
		!who->admin && cursor && cursor->own ? "  ·  own screen" : "");
}

static bool build_qooer_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_person *who = qoo_person_by_id(server, sheet->qooer);
	if (!who || (!who->stays && !is_somebody(who))) {
		return false;
	}
	struct qoo_cursor *about = qoo_person_cursor(who);
	struct qoo_grant *grant = about ? qoo_grant_for_cursor(server, about->id) : NULL;
	bool admin = qoo_cursor_admin(by), self = about == by;
	snprintf(sheet->title, sizeof(sheet->title), "%s%s", qoo_person_called(who), self ? "  ·  you" :
		who->agent ? "  ·  agent" : who->outside ? "  ·  a guest" : "");
	struct sheet_row *row;
	if (sheet->forget[0]) {
		if (!admin || strcmp(sheet->forget, who->name) || about || qoo_audience_of(who) ||
				!who->stays || who->owner || qoo_homes_stuck(server)) {
			return false;
		}
		char label[64];
		snprintf(label, sizeof(label), "%s %s", qoo_person_named(who) ? "Remove" : "Forget", who->name);
		snprintf(sheet->title, sizeof(sheet->title), "%s?", label);
		sheet_add_item(sheet, "cancel", "Cancel", ACT_NONE);
		row = sheet_add_item(sheet, "confirm", label, ACT_Q_FORGET_CONFIRM);
		row->a = who->id;
		row->danger = true;
		return true;
	}
	if (admin && grant && (grant->clip_reads || grant->clip_writes)) {
		char summary[112];
		snprintf(summary, sizeof(summary), "Text taken from its clipboard: %u×, put there: %u×",
			grant->clip_reads, grant->clip_writes);
		sheet_add_text(sheet, summary);
	}
	if (about && (admin || self)) {
		row = sheet_add_item(sheet, "rename", "Rename…", ACT_Q_RENAME);
		row->a = who->id;
		row = sheet_add_item(sheet, "colour", "Change colour", ACT_Q_COLOR);
		row->a = who->id;
		row->stay = true;
		row->swatch = true;
		memcpy(row->color, who->color, sizeof(row->color));
	}
	if (qoo_person_named(who) && (admin || self)) {
		sheet_add_text(sheet, "A named account. Only the owner can come in as this one.");
	} else if (who->account[0] && (admin || self)) {
		sheet_add_text(sheet, who->login);
	}
	/* Where they are, and where they may go. */
	int screens = wl_list_length(&server->outputs);
	struct qoo_output *at = NULL;
	int on = about ? qoo_cursor_desktop(about, &at) : 0;
	char name[96], line[160], id[48];
	if (at && !before_them(by, at, on) && !who->outside &&
			qoo_desktop_open_to(at, on, by)) {
		qoo_desktop_words(at, on, by, name, sizeof(name), false);
		snprintf(line, sizeof(line), "Go to %s, where %s", name,
			who->agent ? "it is" : "they are");
		row = sheet_add_item(sheet, "go", line, ACT_DESK_GO);
		row->b = on;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
	}
	struct qoo_output *own = qoo_home_of(who);
	if (own && qoo_goes_home(by) && own != at && !before_them(by, own, 0) && qoo_desktop_open_to(own, 0, by)) {
		row = sheet_add_item(sheet, "home", self ? "Go to your own desktop" : "Go to their own desktop", ACT_DESK_GO);
		snprintf(row->ref, sizeof(row->ref), "%s", own->wlr_output->name);
	}
	bool head = qoo_person_head(who);
	if (admin && !self && head) {
		sheet_add_text(sheet, who->owner ? "This machine is theirs. They are always an admin, and "
			"only they can join the main screen." : "The main screen of this machine. Only whoever "
			"it belongs to can join it, and what is done there is an admin's doing.");
	} else if (admin && !self && who->account[0] && !qoo_person_named(who)) {
		row = sheet_add_item(sheet, "enter", "May come in", ACT_Q_ENTER);
		row->a = who->id;
		row->stay = true;
		row->check = who->entry == QOO_ENTRY_IN;
	}
	if (admin && !self && !head) {
		sheet_add_header(sheet, who->agent ? "What it may do" : who->entry == QOO_ENTRY_IN ?
			"What they may do" : "What they may do once they are let in");
		if (!who->agent && !who->outside && who->entry == QOO_ENTRY_IN) {
			row = sheet_add_item(sheet, "admin", "Admin: may do everything",
				ACT_Q_ADMIN);
			row->a = who->id;
			row->stay = true;
			row->check = who->admin;
		}
		if (!who->admin) {
			row = add_usual(sheet, "level", "By default", who);
			row->swatch = row->agent = false;
		}
	}
	/* (An admin may be anywhere, and do everything there: that is all there is to it.) */
	bool limits = admin && !self && !who->admin;
	if (limits && at && at->home && who->nkeeps) {
		row = sheet_add_item(sheet, "all", "Remove the limit to one desktop", ACT_Q_ONLY);
		row->a = who->id;
		row->b = -1;
		row->stay = true;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
	} else if (limits && at && !at->home && !who->outside) {
		qoo_desktop_words(at, on, by, name, sizeof(name), false);
		snprintf(line, sizeof(line), "Keep %s to %s", who->agent ? "it" : "them", name);
		row = sheet_add_item(sheet, "only", line, ACT_Q_ONLY);
		row->a = who->id;
		row->b = on;
		row->stay = true;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		int kept = 0;
		for (int i = 0; i < who->nkeeps; i++) {
			kept += __builtin_popcount(who->keep[i].on);
		}
		if (kept == 1) { // (which is so already, and is not to be done again)
			snprintf(row->label, sizeof(row->label), "Kept to %s%s%s for now", name,
				screens > 1 ? " of " : "", screens > 1 ? at->wlr_output->name : "");
			row->disabled = true;
		}
		if (who->nkeeps) {
			row = sheet_add_item(sheet, "all", "Remove this limit", ACT_Q_ONLY);
			row->a = who->id;
			row->b = -1;
			row->stay = true;
			snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		}
	}
	/* (The screen they are at first; the others after it.) */
	struct qoo_output *first = at && !at->home ? at : by && by->own ? qoo_cursor_desks(by) : by ?
		qoo_cursor_output(by) : NULL, *output;
	for (int s = -1; limits && !who->outside && s < screens; s++) {
		int nth = 0;
		struct qoo_output *one;
		output = s < 0 ? first : NULL;
		wl_list_for_each_reverse(one, &server->outputs, link) {
			output = nth++ == s && one != first && !wlr_box_empty(&one->box) ? one : output;
		}
		if (!output) {
			continue;
		}
		snprintf(line, sizeof(line), "On each desktop%s%s", screens > 1 ? " of " : "",
			screens > 1 ? output->wlr_output->name : "");
		sheet_add_header(sheet, line);
		for (int d = 0; d < output->ndesktops; d++) {
			if (output->desktop_owner[d]) {
				continue; // (that goes with the one its window came from)
			}
			enum qoo_why why;
			enum qoo_level level = qoo_level_on(who, output, d, &why);
			bool said = why != QOO_WHY_KEPT &&
				qoo_access_said(&output->desktop_access[d], who->id) != QOO_UNSAID;
			qoo_desktop_words(output, d, by, name, sizeof(name), true);
			if (output == first) {
				snprintf(id, sizeof(id), "desk-%d", d + 1);
			} else {
				snprintf(id, sizeof(id), "desk-%.32s-%d", output->wlr_output->name, d + 1);
			}
			row = add_level(sheet, id, name, ACT_Q_DESK, level, said);
			sheet_who_is(row, who);
			row->agent = false;
			row->b = d;
			sheet_color_of(row, output->desktop_color[d]);
			bool here = output == at && d == on;
			snprintf(row->value, sizeof(row->value), "%s%s%s", here ?
				who->agent ? "it is here" : "they are here" : "",
				here && !said ? "  ·  " : "",
				said ? "" :
				why == QOO_WHY_DESKTOP_ALL ? "as for everyone" : why_words(why));
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		}
	}
	/* The windows that are not as everything around them is, and why. */
	struct qoo_toplevel *toplevel;
	int n = 0;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		bool said = (by ? qoo_window_said(by->who, toplevel, who->id) :
			qoo_access_said(&toplevel->access, who->id)) != QOO_UNSAID;
		if (!limits || !toplevel->mapped || n > WINDOWS_MOST ||
				(!said && toplevel->opened_by != who->id) || qoo_home_untold(by, toplevel)) {
			continue;
		} else if (n++ == 0) {
			sheet_add_header(sheet, "Single windows");
		} else if (n > WINDOWS_MOST) {
			sheet_add_text(sheet, "There are more. What is said of a window is in its own menu.");
			continue;
		}
		enum qoo_why why;
		enum qoo_level level = qoo_level_of(who, toplevel, &why);
		snprintf(id, sizeof(id), "win-%u", toplevel->id);
		row = add_level(sheet, id, qoo_toplevel_title(toplevel), ACT_WIN_LEVEL, level, said);
		sheet_who_is(row, who);
		row->swatch = row->agent = false;
		row->window = toplevel->id;
		snprintf(row->value, sizeof(row->value), "%s", said ? "" : why_words(why));
	}
	sheet_add_sep(sheet);
	if (grant && admin) {
		add_grant_rows(sheet, server, grant, about, self);
	} else if (about && admin && sheet_qooer_removable(server, by, about)) {
		row = sheet_add_item(sheet, "remove", "Remove", ACT_Q_REMOVE);
		row->a = who->id;
		row->danger = true;
	} else if (admin && !about && who->stays && !who->owner && !qoo_audience_of(who)) {
		row = sheet_add_item(sheet, "forget", qoo_person_named(who) ? "Remove this account" : "Forget them",
			ACT_Q_FORGET);
		row->a = who->id;
		row->danger = true;
		row->disabled = qoo_homes_stuck(server);
		if (row->disabled) {
			sheet_add_text(sheet, QOO_HOMES_STUCK);
		}
	} else if (admin && !about && qoo_audience_of(who)) {
		row = sheet_add_item(sheet, "end", "End their view", ACT_Q_END);
		row->a = who->id;
		row->danger = true;
	}
	sheet_add_sep(sheet);
	row = sheet_add_item(sheet, "settings", admin ? "All qooers…" : "Who is here…",
		ACT_OPEN_QOOERS);
	row->a = who->id;
	return true;
}

static bool build_panel_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = qoo_output_by_name(server, sheet->output);
	if (!output) {
		return false;
	}
	sheet->title[0] = '\0';
	struct sheet_row *row = sheet_add_item(sheet, "apps", "Apps…", ACT_LAUNCHER);
	row->disabled = !qoo_may_open(by);
	sheet_add_item(sheet, "mine", "Mine…", ACT_OPEN_MINE);
	if (!qoo_cursor_admin(by)) {
		sheet_add_item(sheet, "settings", "Who is here…", ACT_OPEN_QOOERS);
		return true;
	}
	row = sheet_add_item(sheet, "add", "New desktop", ACT_DESK_ADD);
	snprintf(row->ref, sizeof(row->ref), "%s", sheet->output);
	row->b = output->ndesktops - 1;
	row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	sheet_add_sep(sheet);
	row = sheet_add_item(sheet, "settings", "Settings…", ACT_OPEN_SETTINGS);
	row->b = PAGE_GENERAL;
	if (qoo_lock_available(server)) {
		sheet_add_item(sheet, "lock", "Lock screen", ACT_LOCK);
	}
	return true;
}

int sheet_open_windows(struct qoo_server *server) {
	int count = 0;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		count += toplevel->mapped && !(toplevel->widget && (toplevel->hands || toplevel->comes_back));
	}
	return count;
}

static bool build_quit_menu(struct qoo_sheet *sheet, struct qoo_server *server) {
	int windows = sheet_open_windows(server);
	char line[160];
	snprintf(sheet->title, sizeof(sheet->title), "Quit qoo?");
	if (windows) {
		const char *mode = qoo_setting_get(server, "reopen");
		bool reopen = server->can_restart && server->reopen && (!mode || strcmp(mode, "off"));
		snprintf(line, sizeof(line), windows == 1 ? "One window will close for everyone." :
			"%d windows will close for everyone.", windows);
		sheet_add_text(sheet, line);
		if (reopen) {
			sheet_add_text(sheet, "You can reopen apps, but unsaved work will be lost.");
		}
	}
	if (server->can_restart) {
		sheet_add_text(sheet, "Restart brings the screen back automatically.");
		sheet_add_item(sheet, "restart", "Restart qoo", ACT_RESTART)->danger = true;
	}
	struct sheet_row *row = sheet_add_item(sheet, "quit", "Quit", ACT_QUIT);
	row->danger = true;
	sheet_add_item(sheet, "stay", "Stay", ACT_NONE);
	return true;
}

/* A monitor is before everybody. What others had open is said there if whoever sits at it
 * may see everything anyhow. */
static bool may_be_told(struct qoo_cursor *cursor) {
	struct qoo_person *who;
	wl_list_for_each(who, &cursor->server->people, link) {
		if (who->seat && !who->admin && !cursor->own) {
			return false;
		}
	}
	return true;
}

/* Where it was has a new name or number, or has become infinite, while they look at it.
 * The rows stay in the order that they have, and what has been opened goes with what was
 * on the same desktop. */
static void back_follow(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	struct qoo_back *now = calloc(SHEET_MAX_ROWS / 2, sizeof(*now));
	int count = now ? qoo_reopen_list(cursor, now, SHEET_MAX_ROWS / 2) : 0;
	for (int from = 0, to; from < sheet->nback; from = to) {
		const struct qoo_back *there = NULL;
		int at = sheet->back[from].at;
		for (to = from; to < sheet->nback && sheet->back[to].at == at; to++) {
			struct qoo_back *b = &sheet->back[to];
			for (int i = 0; i < count; i++) {
				if (now[i].offer == b->offer && !strcmp(now[i].id, b->id)) {
					*b = now[i];
					there = b;
					break;
				}
			}
			b->done = there != b;
		}
		for (int i = from; i < to; i++) {
			struct qoo_back *b = &sheet->back[i];
			if (!there) {
				b->at = -2 - from; // (all opened: its number may be another's by now)
			} else if (b->done) {
				b->at = there->at;
				b->plane = there->plane;
				memcpy(b->desktop, there->desktop, sizeof(b->desktop));
			}
		}
	}
	free(now);
}

/* What was open before a restart: the first thing they see after it (qoo_reopen_ask), or
 * from Apps. What has been opened since stays where it is, and says so. */
static bool build_back(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	int mine = 0, all = 0, hidden = 0;
	bool told = may_be_told(cursor);
	if (!sheet->back) {
		sheet->back = calloc(SHEET_MAX_ROWS / 2, sizeof(*sheet->back));
		sheet->nback = sheet->back ? qoo_reopen_list(cursor, sheet->back,
			SHEET_MAX_ROWS / 2) : 0;
	} else {
		back_follow(sheet, cursor);
	}
	for (int i = 0; i < sheet->nback; i++) {
		struct qoo_back *b = &sheet->back[i];
		if (b->home) {
			struct qoo_output *out = qoo_home_host(cursor->server, b->home);
			if (!out || !qoo_home_owner(out) || !qoo_desktop_open_to(out, 0, cursor) ||
					!qoo_may_open_on(cursor->who, out, 0)) return false;
			/* No live offer left in this group to refresh the invitation list. */
			if (b->at < 0) qoo_home_words(out, cursor, b->desktop, sizeof(b->desktop), false);
		}
		all += !b->done;
		mine += !b->done && b->mine;
	}
	if (!all) {
		return false;
	}
	const char *name = cursor->who->name;
	bool named = !cursor->who->seat || name[strspn(name, "0123456789")] != '\0';
	snprintf(sheet->title, sizeof(sheet->title), !sheet->returned ? "Reopen apps" :
		named ? "Welcome back, %s" : "Welcome back", name);
	bool one_owner = false;
	for (int i = 0, desk = -1; i < sheet->nback; i++) {
		struct qoo_back *b = &sheet->back[i];
		char id[48];
		if (!b->mine && !told) {
			hidden += !b->done;
			continue;
		}
		if (b->at != desk) {
			desk = b->at;
			sheet_add_sep(sheet);
			/* Only compare the rows this person can see. */
			one_owner = b->owner != 0;
			for (int j = i + 1; j < sheet->nback && sheet->back[j].at == desk; j++) {
				const struct qoo_back *other = &sheet->back[j];
				if ((other->mine || told) && other->owner != b->owner) one_owner = false;
			}
			struct sheet_row *heading = sheet_add_row(sheet, ROW_HEADER, "", b->desktop);
			heading->back = i + 1;
			heading->one_owner = one_owner;
		}
		snprintf(id, sizeof(id), "window-%d", i + 1);
		struct sheet_row *row = sheet_add_item(sheet, id, b->name, ACT_BACK_ONE);
		if (b->windows > 1) {
			qoo_text_copy(row->label, sizeof(row->label) - 16, b->name);
			size_t used = strlen(row->label);
			snprintf(row->label + used, sizeof(row->label) - used, ", %d windows", b->windows);
		}
		row->back = i + 1;
		row->one_owner = one_owner;
		row->disabled = b->done;
		snprintf(row->value, sizeof(row->value), "%s%s", b->done ? "Opened" : b->whose,
			!b->done && b->minimized ? " · minimized" : "");
		memcpy(row->color, b->color, sizeof(row->color));
	}
	sheet_add_sep(sheet);
	if (hidden) {
		char line[80];
		snprintf(line, sizeof(line), "And %d that others had open", hidden);
		sheet_add_text(sheet, line);
	}
	/* (The same buttons for as long as it is open: none is to move under a hand.) */
	char own[24], every[24];
	const char *words[4] = {"Not now"};
	int n = 1, theirs = 0;
	for (int i = 0; i < sheet->nback; i++) {
		theirs += sheet->back[i].mine;
	}
	bool both = theirs && theirs < sheet->nback;
	if (both) {
		snprintf(own, sizeof(own), "Only mine (%d)", mine);
		words[n++] = own;
	}
	snprintf(every, sizeof(every), both ? "Open everything (%d)" : sheet->nback == 1 ?
		"Open it" : "Open all (%d)", all);
	words[n++] = every;
	struct sheet_row *row = sheet_add_choice(sheet, "answer", "", ACT_BACK, words);
	row->foot = true;
	row->stay = false;
	row->not = both && !mine ? 1u << 1 : 0;
	return true;
}

/* ---- the settings page --------------------------------------------------- */

/* (A setting with a variable of its own goes by that: what was in the
 * environment when qoo started comes before what was chosen here.) */
const char *sheet_setting_or_env(struct qoo_server *server, const char *key,
		const char *env) {
	const char *value = env ? getenv(env) : qoo_setting_get(server, key);
	return value ? value : "";
}

const char *sheet_mod_name(struct qoo_server *server) {
	return server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super";
}

static const int sleep_steps[] = {0, 5, 10, 30};

static void build_general(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct sheet_row *row = sheet_add_item(sheet, "mod", "Shortcut key", ACT_SET_MOD);
	snprintf(row->value, sizeof(row->value), "%s", sheet_mod_name(server));
	row = sheet_add_field(sheet, "terminal", "Terminal",
		sheet_setting_or_env(server, "terminal", "QOO_TERMINAL"), "foot", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "terminal");
	char screenshot[64];
	snprintf(screenshot, sizeof(screenshot), "Command for Print or %s+Shift+S", sheet_mod_name(server));
	row = sheet_add_field(sheet, "screenshot", "Screenshot",
		sheet_setting_or_env(server, "screenshot", "QOO_SCREENSHOT"), screenshot, ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "screenshot");
	row = sheet_add_item(sheet, "lock_after", "Lock when nobody is here", ACT_SET_LOCK);
	double minutes = atof(sheet_setting_or_env(server, "lock_after", "QOO_LOCK_AFTER"));
	if (!qoo_lock_available(server)) {
		row->disabled = true;
		snprintf(row->value, sizeof(row->value), "no way to check a password");
	} else if (minutes > 0) {
		snprintf(row->value, sizeof(row->value), "After %g minute%s", minutes,
			minutes == 1 ? "" : "s");
	} else {
		snprintf(row->value, sizeof(row->value), "Never");
	}
	static const char *const sleep_choices[] = {"Off", "5 min", "10 min", "30 min", NULL};
	row = sheet_add_choice(sheet, "sleep_after", "Monitor sleep", ACT_SET_SLEEP, sleep_choices);
	int after = qoo_sleep_minutes(server);
	for (int i = 0; i < row->nchoices; i++) {
		if (sleep_steps[i] == after) {
			row->pick = i;
		}
	}
	snprintf(row->value, sizeof(row->value), "After the last local input");
	static const char *const reopen[] = {"Ask", "In Apps", "Off", NULL};
	const char *how = sheet_setting_or_env(server, "reopen", NULL);
	row = sheet_add_choice(sheet, "reopen", "Reopen apps", ACT_SET_REOPEN, reopen);
	row->pick = !strcmp(how, "off") ? 2 : !strcmp(how, "apps");
	snprintf(row->value, sizeof(row->value), "%s", row->pick == 2 ?
		"Do not save the list of open apps" : row->pick ? "Show the list in Apps after a restart" :
		"Ask which apps to reopen after a restart");
	row = sheet_add_item(sheet, "look", "Background, clock and pointers…", ACT_OPEN_SETTINGS);
	row->b = PAGE_LOOK;
	sheet_add_text(sheet, "Press Enter to save a text field. qoo saves changes in "
		"~/.config/qoo/settings. You can still use ~/.config/qoo/config. "
		"Environment variables set at startup override both files.");
}

/* The pictures in the usual places, newest first. (Top level only; a folder
 * of thousands is not read to the end.) They are looked for when the page
 * is opened, not every time it is brought up to date. */
#define MAX_PICTURES 24
struct picture {
	char path[256];
	time_t changed;
};
static struct picture pictures[MAX_PICTURES];
static int npictures = -1;

static int newer_picture(const void *a, const void *b) {
	const struct picture *x = a, *y = b;
	return x->changed != y->changed ? (x->changed < y->changed) -
		(x->changed > y->changed) : strcmp(x->path, y->path);
}

static void find_pictures(void) {
	const char *home = getenv("HOME");
	const char *places[] = {"%s/Pictures/Wallpapers", "%s/Pictures",
		"%s/.local/share/backgrounds", "/usr/share/backgrounds"};
	npictures = 0;
	for (size_t p = 0; p < sizeof(places) / sizeof(places[0]); p++) {
		char dir[200];
		if (strchr(places[p], '%')) {
			if (!home) {
				continue;
			}
			snprintf(dir, sizeof(dir), places[p], home);
		} else {
			snprintf(dir, sizeof(dir), "%s", places[p]);
		}
		DIR *d = opendir(dir);
		struct dirent *entry;
		int room = MAX_PICTURES - npictures, n = 0;
		struct picture found[400];
		for (int seen = 0; d && seen < 5000 && n < 400 && (entry = readdir(d)); seen++) {
			const char *name = entry->d_name, *dot = strrchr(name, '.');
			struct stat about;
			if (name[0] == '.' || !dot || (strcasecmp(dot, ".png") &&
					strcasecmp(dot, ".jpg") && strcasecmp(dot, ".jpeg"))) {
				continue;
			}
			if (snprintf(found[n].path, sizeof(found[n].path), "%s/%s", dir, name) <
					(int)sizeof(found[n].path) && stat(found[n].path, &about) == 0 &&
					S_ISREG(about.st_mode)) {
				found[n++].changed = about.st_mtime;
			}
		}
		if (d) {
			closedir(d);
		}
		qsort(found, (size_t)n, sizeof(found[0]), newer_picture);
		for (int i = 0; i < n && room > 0; i++) {
			if (qoo_wallpaper_can_read(found[i].path)) {
				pictures[npictures++] = found[i];
				room--;
			}
		}
	}
}

static void build_look(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *picture = sheet_setting_or_env(server, "wallpaper", "QOO_WALLPAPER");
	bool pictured = picture[0] && !qoo_wallpaper_failed();
	struct sheet_row *row;
	char id[48];

	sheet_add_header(sheet, "Background");
	int current = qoo_backdrop_current(server);
	for (int i = 0; i < qoo_backdrop_count(); i++) {
		snprintf(id, sizeof(id), "backdrop-%s", qoo_backdrop_id(i));
		row = sheet_add_item(sheet, id, qoo_backdrop_label(i), ACT_SET_BACKDROP);
		snprintf(row->ref, sizeof(row->ref), "%s", qoo_backdrop_id(i));
		row->check = !pictured && i == current;
		row->swatch = true;
		qoo_backdrop_color(i, row->color);
	}
	sheet_add_header(sheet, "Or a picture");
	row = sheet_add_field(sheet, "wallpaper", "Picture file", picture,
		"a PNG or JPEG, such as ~/Pictures/hills.jpg", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "wallpaper");
	if (picture[0] && qoo_wallpaper_failed()) {
		sheet_add_text(sheet, "qoo could not read that file as a PNG or JPEG picture, "
			"so the style above is showing.");
	}
	if (npictures < 0) {
		find_pictures();
	}
	int n = npictures;
	for (int i = 0; i < n; i++) {
		const char *path = pictures[i].path, *name = strrchr(path, '/');
		snprintf(id, sizeof(id), "picture-%d", i + 1);
		row = sheet_add_item(sheet, id, name ? name + 1 : path, ACT_SET_PICTURE);
		row->b = i;
		row->check = pictured && !strcmp(picture, path);
	}
	sheet_add_text(sheet, n ? "qoo lists pictures from ~/Pictures, ~/Pictures/Wallpapers and "
		"/usr/share/backgrounds. Pictures fill each screen. Choose a style to replace the picture." :
		"Put pictures in ~/Pictures or ~/Pictures/Wallpapers to see them here. "
		"Pictures fill each screen. Choose a style to replace the picture.");

	sheet_add_header(sheet, "Clock");
	const char *hours = sheet_setting_or_env(server, "clock", "QOO_CLOCK");
	bool twelve = !strcmp(hours, "12");
	row = sheet_add_item(sheet, "clock", "Hours", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "clock");
	snprintf(row->hint, sizeof(row->hint), "%s", twelve ? "24" : "12");
	snprintf(row->value, sizeof(row->value), "%s", twelve ? "1 to 12, am and pm" :
		"0 to 23");
	row = sheet_add_item(sheet, "clock_date", "Show the date", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "clock_date");
	row->check = strcmp(sheet_setting_or_env(server, "clock_date", "QOO_CLOCK_DATE"), "off") != 0;
	snprintf(row->hint, sizeof(row->hint), "%s", row->check ? "off" : "on");

	sheet_add_header(sheet, "Movement");
	row = sheet_add_item(sheet, "animations", "Animations", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "animations");
	row->check = strcmp(sheet_setting_or_env(server, "animations", "QOO_ANIMATIONS"), "off") != 0;
	snprintf(row->hint, sizeof(row->hint), "%s", row->check ? "off" : "on");
	sheet_add_text(sheet, "Turn off animations to switch desktops and open or close windows instantly.");

	sheet_add_header(sheet, "Pointers");
	static const int sizes[] = {24, 32, 48, 64};
	static const char *const size_names[] = {"Ordinary", "Large", "Larger", "Huge"};
	int size = atoi(sheet_setting_or_env(server, "cursor_size", "XCURSOR_SIZE"));
	size_t at = 0, nsizes = sizeof(sizes) / sizeof(sizes[0]);
	for (size_t i = 0; i < nsizes; i++) {
		if (size >= sizes[i]) {
			at = i;
		}
	}
	row = sheet_add_item(sheet, "cursor_size", "Size", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "cursor_size");
	snprintf(row->hint, sizeof(row->hint), "%d", sizes[(at + 1) % nsizes]);
	snprintf(row->value, sizeof(row->value), "%s", size_names[at]);
	sheet_add_text(sheet, "Every qooer's pointer changes at once. An app that draws "
		"its own pointer takes the new size the next time it is opened. Each "
		"qooer's colour and name are on the Qooers page, and each desktop's "
		"colour on the Desktops page.");
}

static void build_desktops(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct qoo_output *output;
	struct sheet_row *every = sheet_add_item(sheet, "all-infinite",
		"Every desktop is infinite", ACT_DESK_ALL_INFINITE);
	every->check = qoo_plane_everywhere(server);
	bool own = sheet->launcher->cursor->own;
	char how[480];
	snprintf(how, sizeof(how), "An infinite desktop has no edges. Drag or scroll on empty "
		"space to move around. Use %s and the wheel to zoom, and %s+0 to fit everything. "
		"%s Use the switches below to set this for one desktop at a time.",
		sheet_mod_name(server), sheet_mod_name(server), own ? "The map is on the main screen." :
		"The map in the corner shows where everything is.");
	sheet_add_text(sheet, how);
	const char *map = sheet_setting_or_env(server, "minimap", "QOO_MINIMAP");
	bool always = !strcmp(map, "on"), never = !strcmp(map, "off");
	every = sheet_add_item(sheet, "minimap", own ? "Map on the main screen" :
		"The map in the corner", ACT_SET_TO);
	snprintf(every->ref, sizeof(every->ref), "minimap");
	snprintf(every->hint, sizeof(every->hint), "%s", always ? "off" : never ? "auto" : "on");
	snprintf(every->value, sizeof(every->value), "%s", always ? "Always" :
		never ? "Never" : "While moving about");
	wl_list_for_each(output, &server->outputs, link) {
		char line[160], id[48];
		snprintf(line, sizeof(line), "%s  ·  %d×%d", output->wlr_output->name,
			output->box.width, output->box.height);
		sheet_add_header(sheet, line);
		for (int d = 0; d < output->ndesktops; d++) {
			snprintf(id, sizeof(id), "desk-%s-%d", output->wlr_output->name, d + 1);
			snprintf(line, sizeof(line), "Desktop %d%s", d + 1,
				d == output->desktop ? "  (showing)" : "");
			if (output->desktop_owner[d] == QOO_VISIT) {
				continue; // (somebody's own is seen there now: that is no desktop to count)
			}
			struct sheet_row *row;
			if (output->desktop_owner[d]) {
				row = sheet_add_item(sheet, id, line, ACT_NONE);
				row->disabled = true;
				snprintf(row->value, sizeof(row->value), "full screen: %.200s",
					output->desktop_names[d]);
				continue;
			}
			row = sheet_add_field(sheet, id, line, output->desktop_names[d],
				"a name, if you want one", ACT_DESK_NAME_SET);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			if (qoo_desktop_removable(output, d)) {
				snprintf(row->tail, sizeof(row->tail), "Remove");
				row->tail_action = ACT_DESK_REMOVE;
			}
			snprintf(id, sizeof(id), "colour-%s-%d", output->wlr_output->name, d + 1);
			row = sheet_add_item(sheet, id, "    Its colour in the bar", ACT_DESK_COLOR);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			sheet_color_of(row, output->desktop_color[d]);
			snprintf(row->value, sizeof(row->value), "%s",
				output->desktop_color[d] ? "" : "none");
			snprintf(id, sizeof(id), "infinite-%s-%d", output->wlr_output->name, d + 1);
			row = sheet_add_item(sheet, id, "    Infinite", ACT_DESK_INFINITE);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			row->check = output->planes[d].on;
		}
		snprintf(id, sizeof(id), "add-%s", output->wlr_output->name);
		struct sheet_row *row = sheet_add_item(sheet, id, "+  New desktop", ACT_DESK_ADD);
		snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		row->b = output->ndesktops - 1;
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	if (own && qoo_compact_bar(sheet->launcher->cursor, sheet->launcher->area.width)) {
		sheet_add_text(sheet, "Tap the current desktop in the bar to choose another. "
			"Search in Apps to find a window.");
		return;
	}
	char keys[480], preview[220];
	const char *mod = sheet_mod_name(server);
	snprintf(preview, sizeof(preview), "%s+Ctrl+Up shows them all at once. On a touchpad, "
		"swipe with three fingers: sideways to switch, up to see them all.", mod);
	snprintf(keys, sizeof(keys), "Every screen has its own row of desktops. "
		"Right-click one in the bar for the same things. %s+Ctrl+Left and Right "
		"switch, %s+Ctrl+1…9 go straight to one, and a window you are dragging "
		"comes along. %s", mod, mod, own ?
		"Hover over a desktop in the bar for a preview. Search in Apps to find a window." : preview);
	sheet_add_text(sheet, keys);
}

static void build_windows(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *mod = sheet_mod_name(server);
	char line[320];
	struct sheet_row *row = sheet_add_item(sheet, "fullscreen",
		"A full-screen app gets a desktop of its own", ACT_SET_FULLSCREEN);
	row->check = server->fullscreen_desktop;
	sheet_add_text(sheet, "The new desktop takes the app’s name and disappears when you leave "
		"full screen. Turn this off to stay on the current desktop. Move the pointer "
		"to the top edge to show the bar.");
	sheet_add_header(sheet, "Snapping");
	snprintf(line, sizeof(line), "Drag a window to a side to fill half the screen, "
		"to a corner for a quarter or to the top to fill the screen. "
		"Press %s+Left or %s+Right for a half, then %s+Up or %s+Down for a quarter.",
		mod, mod, mod, mod);
	sheet_add_text(sheet, line);
	sheet_add_text(sheet, "Snapping is unavailable on infinite desktops.");
	sheet_add_header(sheet, "Pinning");
	snprintf(line, sizeof(line), "%s+P keeps a window on top of the others.", mod);
	sheet_add_text(sheet, line);
	sheet_add_header(sheet, "Also");
	snprintf(line, sizeof(line), "%s+Shift+F full screen  ·  %s+F maximize  ·  "
		"%s+M minimize  ·  %s+Q close  ·  %s+Tab next window  ·  %s+drag move, "
		"%s+right-drag resize", mod, mod, mod, mod, mod, mod, mod);
	sheet_add_text(sheet, line);
}

/* One row for somebody: who they are, and where. */
static void add_person(struct qoo_sheet *sheet, struct qoo_person *who,
		struct qoo_cursor *by) {
	char id[48], label[80];
	bool self = by->who == who;
	snprintf(id, sizeof(id), "person-%u", who->id);
	snprintf(label, sizeof(label), "%s%s", qoo_person_called(who), self ? "  (you)" : "");
	struct sheet_row *row = sheet_add_row(sheet, ROW_CHOICE, id, label);
	row->action = ACT_Q_MORE;
	row->disabled = !self; // Only the row with More opens a menu.
	sheet_who_is(row, who);
	sheet_about_words(who, by, "", false, row->value, sizeof(row->value));
	if (who->admin) {
		/* Keep both for a change of size while the page is open. */
		char brief[sizeof(row->value)];
		sheet_about_words(who, by, "", true, brief, sizeof(brief));
		qoo_text_copy(row->hint, sizeof(row->hint), brief);
	}
	if (self) {
		snprintf(row->tail, sizeof(row->tail), "More…");
		row->tail_action = ACT_Q_MORE;
		row->plain_tail = true;
	}
}

/* The share that supplied the invitation knows which doors started. A
 * change here is only for the next start, and leaves current Macs alone. */
static void mac_setting(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *state = server->address_macs;
	bool fixed = !strcmp(state, "macs-fixed-on") || !strcmp(state, "macs-fixed-off");
	bool now = !strcmp(state, "macs-on") || !strcmp(state, "macs-fixed-on");
	const char *why = !server->address[0] ? "Sharing is off" :
		!server->address_signs ? "Needs sign-in" :
		!strcmp(state, "macs-missing") ? "Viewer not installed" :
		!strcmp(state, "macs-failed") ? "Could not start" :
		!fixed && !now && strcmp(state, "macs-off") ? "Status unknown" :
		server->settings_unread ? "Settings unreadable" : NULL;
	struct sheet_row *row = sheet_add_item(sheet, "macs", "Connect a Mac", ACT_SET_TO);
	row->disabled = why || fixed;
	if (why) {
		snprintf(row->value, sizeof(row->value), "%s", why);
		return;
	}
	if (fixed) {
		snprintf(row->value, sizeof(row->value), "%s by qoo-share", now ? "On" : "Off");
	} else {
		const char *saved = qoo_setting_get(server, "macs");
		bool next = saved ? !strcmp(saved, "on") : now;
		row->check = next;
		snprintf(row->ref, sizeof(row->ref), "macs");
		snprintf(row->hint, sizeof(row->hint), "%s", next ? "off" : "on");
		snprintf(row->value, sizeof(row->value), "%s now%s", now ? "On" : "Off",
			server->settings_unsaved ? " · Not saved" : next == now ? "" :
			next ? " · On next time" : " · Off next time");
		sheet_add_text(sheet, "Changes apply next time sharing starts. Only the owner can pair a Mac.");
	}
	if (now) sheet_add_text(sheet, "To disconnect now, use the Connect a Mac page or stop sharing on the Mac.");
}

/* For admins that is an app of its own (qooers.c); others see who is here. */
static void build_qooers(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	if (qoo_cursor_admin(by)) {
		struct sheet_row *row = sheet_add_item(sheet, "qooers", "Open Qooers", ACT_OPEN_QOOERS);
		row->button = true;
		sheet_add_text(sheet, "See who’s here, invite people and choose which desktops they can use. "
			"Open Qooers from Apps or from Admin in the bar on the main screen.");
		sheet_add_sep(sheet);
		sheet_add_item(sheet, "lend", "Lend a cursor to an agent…", ACT_LEND);
		sheet_add_sep(sheet);
		mac_setting(sheet, server);
		return;
	}
	sheet_add_header(sheet, "Here now");
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (qoo_person_cursor(who) || qoo_audience_of(who)) {
			add_person(sheet, who, by);
		}
	}
	sheet_add_text(sheet, "Ask an admin if you need access to a desktop or window.");
}

/* ---- agents: lending this desktop to tasks on Controlplaine installs ------ */

/*
 * An install is one Controlplaine server the person has added: a name and
 * an address. Lending is done by Controlplaine's own adapter, a program
 * qoo starts once per install; the adapter asks that server which tasks
 * there are, so the page always shows what is there now.
 */
static const char *agent_command(struct qoo_server *server) {
	const char *command = qoo_setting_get(server, "agent.command");
	return command && command[0] ? command : "controlplaine-qoo";
}

static bool on_path(const char *program) {
	if (strchr(program, '/')) {
		return access(program, X_OK) == 0;
	}
	const char *path = getenv("PATH");
	char copy[4096], full[4352];
	snprintf(copy, sizeof(copy), "%s", path ? path : "/usr/local/bin:/usr/bin:/bin");
	for (char *dir = strtok(copy, ":"); dir; dir = strtok(NULL, ":")) {
		snprintf(full, sizeof(full), "%s/%s", dir, program);
		if (access(full, X_OK) == 0) {
			return true;
		}
	}
	return false;
}

/* Where the adapter is: as given, on the PATH, or in ~/.local/bin, which a
 * session started from a display manager may not have on its PATH. */
static bool agent_program(struct qoo_server *server, char *path, size_t size) {
	const char *command = agent_command(server);
	snprintf(path, size, "%s", command);
	if (on_path(command)) {
		return true;
	}
	const char *home = getenv("HOME");
	if (home && !strchr(command, '/')) {
		snprintf(path, size, "%s/.local/bin/%s", home, command);
		return access(path, X_OK) == 0;
	}
	return false;
}

static void installs_save(struct qoo_server *server) {
	char key[32], value[420];
	for (int i = 0; i < QOO_MAX_INSTALLS; i++) {
		snprintf(key, sizeof(key), "install.%d", i + 1);
		if (i < server->ninstalls) {
			struct qoo_install *install = &server->installs[i];
			snprintf(value, sizeof(value), "%s|%s|%s|%s", install->name, install->url,
				install->task, install->cpi);
			qoo_setting_set(server, key, value);
		} else if (qoo_setting_get(server, key)) {
			qoo_setting_set(server, key, NULL);
		}
	}
	snprintf(value, sizeof(value), "%d", server->ninstalls);
	qoo_setting_set(server, "installs", value);
}

/* The installs kept last time. The first time there is one: the
 * Controlplaine on this machine, where the adapter looks by default. */
/* Where the Controlplaine on this machine is. */
static const char *agent_local(struct qoo_server *server) {
	const char *local = qoo_setting_get(server, "agent.local");
	return local && local[0] ? local : "http://127.0.0.1:7710";
}

static void installs_load(struct qoo_server *server) {
	if (server->installs_loaded) {
		return;
	}
	server->installs_loaded = true;
	if (!qoo_setting_get(server, "installs")) {
		struct qoo_install *install = &server->installs[server->ninstalls++];
		snprintf(install->name, sizeof(install->name), "This machine");
		snprintf(install->url, sizeof(install->url), "%.255s", agent_local(server));
		install->id = ++server->install_ids;
		return;
	}
	for (int i = 0; i < QOO_MAX_INSTALLS; i++) {
		char key[32], copy[420];
		snprintf(key, sizeof(key), "install.%d", i + 1);
		const char *saved = qoo_setting_get(server, key);
		if (!saved) {
			break;
		}
		snprintf(copy, sizeof(copy), "%s", saved);
		char *url = strchr(copy, '|');
		if (!url) {
			continue;
		}
		*url++ = '\0';
		char *task = strchr(url, '|');
		if (task) {
			*task++ = '\0';
		}
		char *cpi = task ? strchr(task, '|') : NULL;
		if (cpi) {
			*cpi++ = '\0';
		}
		struct qoo_install *install = &server->installs[server->ninstalls++];
		snprintf(install->name, sizeof(install->name), "%.47s", copy);
		snprintf(install->url, sizeof(install->url), "%.255s", url);
		snprintf(install->task, sizeof(install->task), "%.95s", task ? task : "");
		snprintf(install->cpi, sizeof(install->cpi), "%.71s", cpi ? cpi : "");
		install->id = ++server->install_ids;
	}
}

static struct qoo_install *install_by_id(struct qoo_server *server, uint32_t id) {
	for (int i = 0; i < server->ninstalls; i++) {
		if (server->installs[i].id == id) {
			return &server->installs[i];
		}
	}
	return NULL;
}

/* An address as the adapter wants it: http or https, a host, nothing after. */
static bool clean_url(char *to, size_t size, const char *from) {
	while (*from == ' ') {
		from++;
	}
	size_t n = 0;
	for (; *from && n + 1 < size; from++) {
		if ((unsigned char)*from > 0x20 && *from != '|') {
			to[n++] = *from;
		}
	}
	to[n] = '\0';
	while (n > 0 && to[n - 1] == '/') {
		to[--n] = '\0';
	}
	bool plain = !strncmp(to, "http://", 7);
	const char *host = !strncmp(to, "https://", 8) ? to + 8 : plain ? to + 7 : NULL;
	if (!host || !host[0] || strpbrk(host, "/?#@")) {
		return false;
	}
	/* Unencrypted only to this machine itself. */
	size_t len = strcspn(host, ":");
	if (host[0] == '[') {
		len = strcspn(host, "]") + 1;
	}
	char name[64];
	struct in_addr v4;
	snprintf(name, sizeof(name), "%.*s", (int)len, host);
	return !plain || !strcmp(name, "localhost") || !strcmp(name, "[::1]") ||
		(len < sizeof(name) && inet_pton(AF_INET, name, &v4) == 1 &&
			ntohl(v4.s_addr) >> 24 == 127); // (an address, not "127.example.com")
}

/* ---- asking a Controlplaine about itself --------------------------------- */

/*
 * Two questions are put to a Controlplaine over HTTP, and only when the
 * person asks: who are you (GET /api/health, when an install is added), and
 * which installs do you know (GET /api/federation/peers, of the one on
 * this machine). curl does the asking, off to one side, and leaves the
 * answer in a file; nothing is sent but the request, and redirects are
 * not followed.
 */
#define FETCH_MOST (1024 * 1024)

static pid_t fetch_start(const char *url, const char *file) {
	unlink(file);
	pid_t pid = fork();
	if (pid == 0) {
		setsid();
		qoo_child_signals();
		int null = open("/dev/null", O_RDWR);
		if (null >= 0) {
			dup2(null, STDIN_FILENO);
			dup2(null, STDOUT_FILENO);
			dup2(null, STDERR_FILENO);
		}
		/* However much it is sent, it keeps no more than this: the file is in
		 * memory. (-q: whatever is in the person's .curlrc is not for this;
		 * -g: the address is one address, not a pattern.) */
		struct rlimit most = {FETCH_MOST, FETCH_MOST};
		setrlimit(RLIMIT_FSIZE, &most);
		execlp("curl", "curl", "-q", "-g", "-fsS", "--max-time", "6",
			"--max-filesize", "1048576", "--max-redirs", "0",
			"--proto", "=http,https", "-o", file, "--", url, (char *)NULL);
		_exit(127);
	}
	return pid;
}

static size_t fetch_read(const char *file, char *buffer, size_t size) {
	FILE *in = fopen(file, "r");
	size_t n = 0;
	if (in) {
		n = fread(buffer, 1, size - 1, in);
		fclose(in);
	}
	buffer[n] = '\0';
	unlink(file);
	return n;
}

/* The end of the JSON value (object, array or string) starting at `p`. */
static const char *json_skip(const char *p, const char *end) {
	int depth = 0;
	bool in_string = false;
	for (; p < end; p++) {
		if (in_string) {
			if (*p == '\\' && p + 1 < end) {
				p++;
			} else if (*p == '"') {
				in_string = false;
				if (depth == 0) {
					return p + 1;
				}
			}
		} else if (*p == '"') {
			in_string = true;
		} else if (*p == '{' || *p == '[') {
			depth++;
		} else if (*p == '}' || *p == ']') {
			if (--depth <= 0) {
				return p + 1;
			}
		}
	}
	return end;
}

/* Where the value of "key" starts in the JSON text [from, end), or NULL. */
static const char *json_value(const char *from, const char *end, const char *key) {
	char quoted[80];
	int len = snprintf(quoted, sizeof(quoted), "\"%s\"", key);
	for (const char *p = from; p + len < end; p++) {
		if (memcmp(p, quoted, len)) {
			continue;
		}
		const char *q = p + len;
		while (q < end && (*q == ' ' || *q == '\n' || *q == '\t' || *q == '\r')) {
			q++;
		}
		if (q < end && *q == ':') {
			q++;
			while (q < end && (*q == ' ' || *q == '\n' || *q == '\t' || *q == '\r')) {
				q++;
			}
			return q;
		}
	}
	return NULL;
}

/* The string that is the value of "key", plain characters only. */
static bool json_string(const char *from, const char *end, const char *key,
		char *out, size_t size) {
	const char *p = json_value(from, end, key);
	out[0] = '\0';
	if (!p || p >= end || *p != '"') {
		return false;
	}
	size_t n = 0;
	for (p++; p < end && *p != '"' && n + 1 < size; p++) {
		if (*p == '\\' && p + 1 < end) {
			p++; // (the character after a backslash, as it is)
			unsigned code;
			char hex[5] = {0};
			if (*p == 'u' && end - p > 4) {
				memcpy(hex, p + 1, 4);
			}
			if (hex[0] && strspn(hex, "0123456789abcdefABCDEF") == 4 &&
					sscanf(hex, "%x", &code) == 1) {
				p += 4;
				char utf8[8];
				int len = code >= 0x20 && code != '|' && (code & 0xf800) != 0xd800 ?
					xkb_keysym_to_utf8(xkb_utf32_to_keysym(code), utf8, sizeof(utf8)) : 0;
				if (len > 1 && n + (size_t)len <= size) {
					memcpy(out + n, utf8, (size_t)len - 1);
					n += (size_t)len - 1;
				}
				continue;
			}
		}
		if ((unsigned char)*p >= 0x20 && *p != '|') {
			out[n++] = *p;
		}
	}
	out[n] = '\0';
	char whole[256];
	qoo_text_copy(whole, sizeof(whole), out);
	snprintf(out, size, "%s", whole);
	return out[0] != '\0';
}

static void install_file(struct qoo_server *server, const char *what, char *path,
		size_t size) {
	snprintf(path, size, "%s.%s.json", server->ipc_path, what);
}

/* Begin adding an install: first it is asked who it is. `expect` is who
 * it has to be, when it was offered by this machine's Controlplaine. */
static void install_add_begin(struct qoo_server *server, const char *name,
		const char *url, const char *expect) {
	char clean[256], file[512], ask[300];
	if (server->install_pending.active) {
		return;
	}
	if (server->ninstalls >= QOO_MAX_INSTALLS || !clean_url(clean, sizeof(clean), url)) {
		snprintf(server->install_note, sizeof(server->install_note),
			"Not added: an address is https:// and a name, with nothing after it "
			"(http:// only for this machine).");
		return;
	}
	for (int i = 0; i < server->ninstalls; i++) {
		if (!strcmp(server->installs[i].url, clean)) {
			snprintf(server->install_note, sizeof(server->install_note),
				"%.60s is already in the list.", server->installs[i].name);
			return;
		}
	}
	server->install_pending.active = true;
	size_t n = 0;
	for (const char *p = name ? name : ""; *p && n + 1 < sizeof(server->install_pending.name); p++) {
		if (*p != '|' && (unsigned char)*p >= 0x20) {
			server->install_pending.name[n++] = *p;
		}
	}
	server->install_pending.name[n] = '\0';
	snprintf(server->install_pending.url, sizeof(server->install_pending.url), "%s", clean);
	snprintf(server->install_pending.expect, sizeof(server->install_pending.expect),
		"%.71s", expect ? expect : "");
	server->install_note[0] = '\0';
	install_file(server, "health", file, sizeof(file));
	snprintf(ask, sizeof(ask), "%s/api/health", clean);
	server->install_pending.pid = fetch_start(ask, file);
}

/* See whether the answers asked for have come, and act on them. */
static void installs_poll(struct qoo_server *server) {
	char file[512];
	static char buffer[FETCH_MOST + 1];
	if (server->install_pending.active && (server->install_pending.pid <= 0 ||
			kill(server->install_pending.pid, 0) != 0)) {
		char cpi[72], name[48];
		const char *url = server->install_pending.url;
		const char *expect = server->install_pending.expect;
		server->install_pending.active = false;
		install_file(server, "health", file, sizeof(file));
		size_t n = fetch_read(file, buffer, sizeof(buffer));
		const char *end = buffer + n;
		bool answered = json_string(buffer, end, "installation_id", cpi, sizeof(cpi));
		const char *about = json_value(buffer, end, "installation");
		name[0] = '\0';
		if (about && *about == '{') {
			json_string(about, json_skip(about, end), "name", name, sizeof(name));
		}
		const char *label = server->install_pending.name[0] ?
			server->install_pending.name : name[0] ? name : strstr(url, "://") + 3;
		if (expect[0] && (!answered || strcmp(cpi, expect))) {
			snprintf(server->install_note, sizeof(server->install_note), answered ?
				"Not added: what answers at %.120s is not the install this "
				"machine knows as %.40s." :
				"Not added: %.120s did not answer, so it could not be checked.",
				url, label);
		} else if (server->ninstalls < QOO_MAX_INSTALLS) {
			struct qoo_install *added = &server->installs[server->ninstalls++];
			memset(added, 0, sizeof(*added));
			added->id = ++server->install_ids;
			snprintf(added->name, sizeof(added->name), "%.47s", label);
			snprintf(added->url, sizeof(added->url), "%.255s", url);
			snprintf(added->cpi, sizeof(added->cpi), "%s", answered ? cpi : "");
			installs_save(server);
			if (!answered) {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %.40s, but %.120s did not answer just now.", label, url);
			} else if (!strstr(buffer, "\"qoo_v1\"")) {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %.40s. It does not say it can be lent a qoo desktop; "
					"it may need updating.", label);
			} else {
				snprintf(server->install_note, sizeof(server->install_note),
					"Added %.40s.", label);
			}
		}
	}
	if (server->install_find == 1 && (server->install_find_pid <= 0 ||
			kill(server->install_find_pid, 0) != 0)) {
		install_file(server, "peers", file, sizeof(file));
		size_t n = fetch_read(file, buffer, sizeof(buffer));
		const char *end = buffer + n;
		const char *list = json_value(buffer, end, "peers");
		server->install_find = 2;
		server->ninstall_found = 0;
		if (!list || *list != '[') {
			server->install_find = 0;
			snprintf(server->install_note, sizeof(server->install_note),
				"The Controlplaine on this machine (%.120s) did not answer.",
				agent_local(server));
			return;
		}
		const char *list_end = json_skip(list, end);
		for (const char *p = list + 1; p < list_end &&
				server->ninstall_found < QOO_MAX_INSTALLS; p++) {
			if (*p != '{') {
				continue;
			}
			const char *object_end = json_skip(p, list_end);
			char url[256], clean[256];
			int at = server->ninstall_found;
			if (json_string(p, object_end, "origin", url, sizeof(url)) &&
					clean_url(clean, sizeof(clean), url) &&
					json_string(p, object_end, "installation_id",
						server->install_found[at].cpi,
						sizeof(server->install_found[at].cpi))) {
				snprintf(server->install_found[at].url,
					sizeof(server->install_found[at].url), "%s", clean);
				if (!json_string(p, object_end, "alias", server->install_found[at].name,
						sizeof(server->install_found[at].name))) {
					snprintf(server->install_found[at].name,
						sizeof(server->install_found[at].name), "%.47s",
						strstr(clean, "://") + 3);
				}
				server->ninstall_found++;
			}
			p = object_end - 1;
		}
	}
}

static bool install_running(struct qoo_server *server, struct qoo_install *install) {
	if (install->pid > 0 && kill(install->pid, 0) != 0) {
		install->pid = 0;
	}
	if (install->pid <= 0 && install->in > 0) {
		close(install->in);
		install->in = 0;
	}
	return install->pid > 0;
}

static void install_log_path(struct qoo_server *server, struct qoo_install *install,
		char *path, size_t size) {
	snprintf(path, size, "%s.agent-%u.log", server->ipc_path, install->id);
}

/* Say something to an install's adapter, which listens on its input. */
static void install_say(struct qoo_install *install, const char *line) {
	if (install->in > 0) {
		ssize_t n = write(install->in, line, strlen(line));
		(void)n; // (it has gone: install_running will notice)
	}
}

/* An adapter that was asked to stop and is still there a moment later. */
static int agent_handle_reap(void *data) {
	struct qoo_server *server = data;
	for (size_t i = 0; i < sizeof(server->agent_dying) / sizeof(server->agent_dying[0]); i++) {
		pid_t pid = server->agent_dying[i];
		server->agent_dying[i] = 0;
		if (pid > 0 && kill(pid, 0) == 0) {
			kill(-pid, SIGTERM); // (it is the leader of its own group)
		}
	}
	return 0;
}

/* Ask an install's adapter to stop: in words, by ending its input, and if
 * neither has worked two seconds on (or at once, `now`), with a signal. */
static void install_stop(struct qoo_server *server, struct qoo_install *install,
		bool now) {
	if (!install_running(server, install)) {
		return;
	}
	install_say(install, "stop\n");
	close(install->in); // (the end of its input ends the share too)
	install->in = 0;
	pid_t pid = install->pid;
	install->pid = 0;
	size_t slots = sizeof(server->agent_dying) / sizeof(server->agent_dying[0]);
	size_t slot = 0;
	while (slot < slots && server->agent_dying[slot] > 0) {
		slot++;
	}
	if (now || slot == slots) {
		kill(-pid, SIGTERM);
		return;
	}
	server->agent_dying[slot] = pid;
	if (!server->agent_reaper) {
		server->agent_reaper =
			wl_event_loop_add_timer(server->loop, agent_handle_reap, server);
	}
	wl_event_source_timer_update(server->agent_reaper, 2000);
}

/* What they say is not to fill the runtime directory. Is there one that runs? */
bool qoo_agent_logs(struct qoo_server *server) {
	bool any = false;
	for (int i = 0; i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		if (install->pid > 0) {
			char log[512];
			install_log_path(server, install, log, sizeof(log));
			qoo_log_cut(log, 1024 * 1024);
			any = true;
		}
	}
	return any;
}

/* qoo is closing: stop every adapter the settings page started. */
void qoo_agent_stop(struct qoo_server *server) {
	for (int i = 0; i < server->ninstalls; i++) {
		install_stop(server, &server->installs[i], true);
		char log[512]; // (numbered from 1 each time: not for the next to find)
		install_log_path(server, &server->installs[i], log, sizeof(log));
		unlink(log);
	}
	agent_handle_reap(server);
}

/* Is the next one lent to do things, and not only to look? */
static bool lend_acts(struct qoo_server *server) {
	const char *value = qoo_setting_get(server, "agent.control");
	return !value || !value[0] || !strcmp(value, "on");
}

/* What is lent if nobody says anything else. */
static void terms_usual(struct qoo_server *server, struct qoo_terms *terms) {
	*terms = (struct qoo_terms){.view = !lend_acts(server), .desktop = -1,
		.level = qoo_agents_level(server), .apart = qoo_apart_chosen(server)};
	snprintf(terms->screen, sizeof(terms->screen), "%s",
		sheet_setting_or_env(server, "agent.screen", NULL));
	/* Only the initial choice, visible before lending. A screen lost
	 * while the page is open still needs a new choice. */
	if (terms->screen[0] && !sheet_screen_of(server, terms->screen)) {
		struct qoo_output *main = qoo_output_at(server, 0, 0);
		if (main && strlen(main->wlr_output->name) < sizeof(terms->screen)) {
			strcpy(terms->screen, main->wlr_output->name);
		}
	}
	snprintf(terms->name, sizeof(terms->name), "%s",
		sheet_setting_or_env(server, "agent.name", NULL));
}

/* To the one desktop that it was asked for, or that whoever is lending is on. */
static void terms_here(struct qoo_sheet *sheet, struct qoo_terms *terms,
		struct qoo_cursor *by) {
	struct qoo_output *at = sheet->output[0] ?
		qoo_place_by_name(by->server, sheet->output) : NULL;
	int on = sheet->desktop;
	if (!at || on < 0 || on >= at->ndesktops) {
		on = qoo_cursor_desktop(by, &at);
	}
	while (at && on > 0 && at->desktop_owner[on]) {
		on--; // (one for a full-screen window goes with the one that came from)
	}
	terms->desktop = at && on >= 0 ? on : -2;
	snprintf(terms->screen, sizeof(terms->screen), "%s", at ? at->wlr_output->name : "");
}

/* With one of the switches the other way. Whoever is lent a cursor sees what is there, or
 * opens apps of their own: with neither there would be nothing for them. */
static void terms_switch(struct qoo_terms *terms, enum qoo_can can) {
	terms->level = qoo_level_switch(terms->level, can);
	if (terms->level < QOO_SEE && !qoo_has(terms->level, QOO_OPEN)) {
		terms->level |= QOO_OPEN;
	}
	terms->view = terms->level == QOO_SEE; // (they do nothing, then)
}

static bool usually_here(struct qoo_server *server) {
	return !strcmp(sheet_setting_or_env(server, "agent.desktop", NULL), "on");
}

static bool terms_are_usual(struct qoo_server *server, const struct qoo_terms *terms) {
	struct qoo_terms usual;
	terms_usual(server, &usual);
	return terms->level == usual.level && !strcmp(terms->name, usual.name) &&
		(terms->view || terms->apart == usual.apart) &&
		(terms->desktop >= 0) == usually_here(server) &&
		(terms->desktop >= 0 || !strcmp(terms->screen, usual.screen));
}

/* From now on that is what is lent, if nobody says anything else. */
static void may_keep(struct qoo_server *server, const struct qoo_terms *terms) {
	qoo_setting_set(server, "agent.control", terms->view ? "off" : "on");
	if (!terms->view) {
		qoo_setting_set(server, "agent.windows", terms->level == (QOO_SEE | QOO_OPEN) ? "own" :
			qoo_level_name(terms->level));
	}
}

/* What an agent may do, unless something else is said when it is lent a cursor. */
enum qoo_level qoo_agents_level(struct qoo_server *server) {
	enum qoo_level level = qoo_level_chosen(server, true);
	return !lend_acts(server) || (level < QOO_SEE && !qoo_has(level, QOO_OPEN)) ? QOO_SEE : level;
}

/* From now on, with one of the switches the other way. */
void qoo_agents_switch(struct qoo_server *server, enum qoo_can can) {
	struct qoo_terms usual;
	terms_usual(server, &usual);
	terms_switch(&usual, can);
	may_keep(server, &usual);
}

static void terms_keep(struct qoo_server *server, const struct qoo_terms *terms) {
	may_keep(server, terms);
	qoo_setting_set(server, "agent.desktop", terms->desktop >= 0 ? "on" : NULL);
	if (terms->desktop < 0) {
		qoo_setting_set(server, "agent.screen", terms->screen[0] ? terms->screen : NULL);
	}
	if (!terms->view) {
		qoo_setting_set(server, "agent.apart",
			terms->apart == QOO_APART_BOX ? "on" : "door");
	}
	qoo_setting_set(server, "agent.name", terms->name[0] ? terms->name : NULL);
}

/*
 * Start the adapter for an install. It lists the tasks there are, and waits to
 * be told the number of one. It is run as it is, with no shell. What it prints goes to a file for the page to show,
 * and qoo holds the other end of its standard input: the adapter takes the
 * end of its input to mean the share is over.
 */
static void install_start(struct qoo_server *server, struct qoo_install *install,
		const struct qoo_terms *terms) {
	char program[600], name[60], screen[64], log[512];
	char *argv[12];
	int argc = 0;
	if (install_running(server, install) ||
			!agent_program(server, program, sizeof(program))) {
		return;
	}
	argv[argc++] = program;
	argv[argc++] = "-server";
	argv[argc++] = install->url;
	if (terms->name[0]) {
		snprintf(name, sizeof(name), "%s", terms->name); // (room for " (SCREEN)" after it)
		argv[argc++] = "-name";
		argv[argc++] = name;
	}
	/* (That it is kept to a desktop, qoo sees to by itself.) */
	if (terms->screen[0] && terms->desktop < 0) {
		snprintf(screen, sizeof(screen), "%s", terms->screen);
		argv[argc++] = "-screen";
		argv[argc++] = screen;
	}
	if (!terms->view) {
		argv[argc++] = "-control";
	}
	argv[argc] = NULL;
	install_log_path(server, install, log, sizeof(log));
	unlink(log); // (one that was just told to stop may still be saying so there)

	int input[2];
	if (pipe2(input, O_CLOEXEC) != 0) {
		return;
	}
	pid_t pid = fork();
	if (pid < 0) {
		close(input[0]);
		close(input[1]);
		return;
	}
	if (pid == 0) {
		setsid();
		qoo_child_signals();
		int out = open(log, O_WRONLY | O_CREAT | O_TRUNC | O_APPEND, 0600);
		if (out < 0 || dup2(input[0], STDIN_FILENO) < 0 ||
				dup2(out, STDOUT_FILENO) < 0 || dup2(out, STDERR_FILENO) < 0) {
			_exit(127);
		}
		execvp(program, argv);
		dprintf(STDERR_FILENO, "%s could not be started\n", program);
		_exit(127);
	}
	close(input[0]);
	install->pid = pid;
	install->in = input[1];
	install->chosen = install->allowed = install->came = false;
	qoo_log_watch(server);
}

/* The last thing an install's adapter said, for the page. */
static void install_last_line(struct qoo_server *server, struct qoo_install *install,
		char *line, size_t size) {
	char path[512], buffer[2048];
	line[0] = '\0';
	install_log_path(server, install, path, sizeof(path));
	FILE *file = fopen(path, "r");
	if (!file) {
		return;
	}
	fseek(file, 0, SEEK_END);
	long length = ftell(file);
	fseek(file, length > (long)sizeof(buffer) - 1 ? length - (long)sizeof(buffer) + 1 : 0,
		SEEK_SET);
	size_t n = fread(buffer, 1, sizeof(buffer) - 1, file);
	fclose(file);
	buffer[n] = '\0';
	while (n > 0 && (buffer[n - 1] == '\n' || buffer[n - 1] == '\r' ||
			buffer[n - 1] == ' ')) {
		buffer[--n] = '\0';
	}
	char *start = strrchr(buffer, '\n');
	start = start ? start + 1 : buffer;
	size_t out = 0;
	for (; *start && out + 1 < size; start++) {
		if ((unsigned char)*start >= 0x20) {
			line[out++] = *start;
		}
	}
	line[out] = '\0';
}

/*
 * Started with no task, the adapter lists the tasks it could be lent to
 * ("  2  project/task") and waits for a number. Those lines, so that the
 * page can offer them. Returns how many.
 */
#define AGENT_TASKS 24
static int install_tasks(struct qoo_server *server, struct qoo_install *install,
		char names[][96], int *numbers) {
	char path[512], buffer[4096];
	install_log_path(server, install, path, sizeof(path));
	FILE *file = fopen(path, "r");
	if (!file) {
		return 0;
	}
	int count = 0;
	bool listing = false;
	while (fgets(buffer, sizeof(buffer), file) && count < AGENT_TASKS) {
		if (!strncmp(buffer, "Choose a task", 13)) {
			listing = true;
			continue;
		}
		char *p = buffer;
		while (*p == ' ') {
			p++;
		}
		char *digits = p;
		while (*p >= '0' && *p <= '9') {
			p++;
		}
		if (!listing || p == digits || *p != ' ') {
			continue;
		}
		while (*p == ' ') {
			p++;
		}
		size_t len = strcspn(p, " \t\r\n");
		if (len == 0 || len >= sizeof(names[0]) || p[len] == ' ') {
			continue; // (a task is one word; this is some other line)
		}
		memcpy(names[count], p, len);
		names[count][len] = '\0';
		numbers[count] = atoi(digits);
		count++;
	}
	fclose(file);
	return count;
}

/* Has it listed its tasks, and is it waiting to be told which? */
static bool install_waits(struct qoo_server *server, struct qoo_install *install) {
	char last[200];
	if (install->chosen || !install_running(server, install)) {
		return false;
	}
	install_last_line(server, install, last, sizeof(last));
	return !strncmp(last, "Task number", 11);
}

/* What was chosen on the page of an install that nothing was lent to after all:
 * its adapter is not left waiting. (That of another install may be somebody
 * else's, who is at lending too.) */
void sheet_lend_leave(struct qoo_server *server, struct qoo_sheet *sheet) {
	struct qoo_install *install = install_by_id(server, sheet->install);
	if (install && install->pid > 0 && !install->chosen) {
		install_stop(server, install, true);
	}
}

/* Somebody else is at lending by way of this install just now: its adapter was
 * told what they chose, and is theirs. */
static struct qoo_cursor *lend_taken(struct qoo_server *server,
		struct qoo_install *install, const struct qoo_sheet *sheet) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_sheet *its = cursor->launcher ? cursor->launcher->sheet : NULL;
		if (its && its != sheet && its->install == install->id) {
			return cursor;
		}
	}
	return NULL;
}

/* A question whether to lend a cursor has come from this program. Is it the one
 * that was just told to, on the page that says all that the question would? Then
 * those are the terms. (Once: should it ask again, somebody is asked. And not if
 * the desktop it was to have has gone since.) */
bool qoo_lend_terms(struct qoo_server *server, pid_t pid, struct qoo_terms *terms) {
	for (int i = 0; pid > 0 && i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		if (install->pid == pid && install->allowed) {
			install->allowed = false;
			*terms = install->terms;
			return qoo_now_msec() - install->allowed_at < LEND_MS && terms->desktop >= -1;
		}
	}
	return false;
}

/* What this program was told to lend is here. Should it be gone later, then it has ended:
 * it did not fail to come. */
void qoo_loan_came(struct qoo_server *server, pid_t pid) {
	for (int i = 0; pid > 0 && i < server->ninstalls; i++) {
		if (server->installs[i].pid == pid) {
			server->installs[i].came = true;
		}
	}
}

/* What is being lent and has not come yet, or will not: for the list of who is here. */
int qoo_loans_begun(struct qoo_server *server, struct qoo_loan *loans, int most) {
	installs_load(server);
	int n = 0;
	for (int i = 0; i < server->ninstalls && n < most; i++) {
		struct qoo_install *install = &server->installs[i];
		char last[200];
		install_last_line(server, install, last, sizeof(last));
		bool running = install_running(server, install);
		struct qoo_grant *grant;
		bool here = false;
		wl_list_for_each(grant, &server->grants, link) {
			here = here || (running && grant->pid == install->pid);
		}
		if (!install->chosen || here || (!running && (install->came || !last[0]))) {
			continue; // (once it is here it is listed as everybody is)
		}
		struct qoo_loan *loan = &loans[n++];
		memset(loan, 0, sizeof(*loan));
		loan->install = install->id;
		loan->pid = running ? install->pid : 0;
		snprintf(loan->what, sizeof(loan->what), "%s  ·  %s", install->task, install->name);
		qoo_text_copy(loan->says, sizeof(loan->says), install->came ? "ending" :
			last[0] ? last : "asking the server");
	}
	return n;
}

/* (That one, as it was listed: by now somebody can be lending there anew.) */
void qoo_loan_drop(struct qoo_server *server, uint32_t id, pid_t pid) {
	struct qoo_install *install = install_by_id(server, id);
	if (install && install->chosen && (install_running(server, install) ? install->pid : 0) == pid) {
		install_stop(server, install, false);
		install->chosen = false;
	}
}

static void remember_screen(struct qoo_sheet *sheet) {
	struct qoo_output *out = sheet_screen_of(sheet->launcher->cursor->server, sheet->terms.screen);
	sheet->lend_screen = out ? out->serial : 0;
}

static const char *container_missing(void) {
	return !qoo_program_exists("docker") ? "Docker is unavailable" :
		!qoo_program_exists("qoo-apart") ? "qoo-apart is unavailable" : NULL;
}

/* A desktop that went away stays unchosen until they choose again. Never
 * turn it back into the current one, or a missing screen into Any. */
static const char *lend_problem(struct qoo_sheet *sheet) {
	struct qoo_terms *t = &sheet->terms;
	struct qoo_output *out = sheet_screen_of(sheet->launcher->cursor->server, t->screen);
	if (t->screen[0] && (!out || out->going || out->serial != sheet->lend_screen)) {
		return "That screen is gone. Choose a screen or desktop again.";
	}
	if (t->desktop != -1 && (!out || t->desktop < 0 || t->desktop >= out->ndesktops ||
			out->desktop_owner[t->desktop])) {
		return "That desktop is gone. Choose a desktop again.";
	}
	if (!t->view && t->apart == QOO_APART_BOX) {
		return container_missing() ? "Docker or qoo-apart is unavailable. Choose how programs run." : NULL;
	}
	return NULL;
}

/* Only new programs start this way. An app the agent can already use
 * can open its own files, including when new programs run in a container. */
static bool lend_summary(struct qoo_sheet *sheet, bool picked, char *text, size_t size) {
	const char *problem = lend_problem(sheet);
	if (problem || !picked) {
		snprintf(text, size, "%s", problem ? problem : sheet->task_gone ?
			"That task is gone. Choose another task above." : sheet->task[0] ?
			"The selected task is not listed. Check the connection above." :
			"Choose a task above. Every terminal in that task will share the loan.");
		return false;
	}
	struct qoo_terms *t = &sheet->terms;
	char where[160];
	if (t->desktop >= 0) {
		struct qoo_output *out = sheet_screen_of(sheet->launcher->cursor->server, t->screen);
		char name[80];
		qoo_desktop_words(out, t->desktop, NULL, name, sizeof(name), !out->home);
		snprintf(where, sizeof(where), out->home ? "on %s only" : "on %s on %s only", name, t->screen);
	} else {
		snprintf(where, sizeof(where), "on all desktops on %s",
			t->screen[0] ? t->screen : "all screens");
	}
	char may[128];
	qoo_level_words(t->level, "windows", "them", may, sizeof(may));
	if (!t->view && qoo_has(t->level, QOO_OPEN)) {
		size_t n = strlen(may);
		snprintf(may + n, sizeof(may) - n, ", and open its own apps");
	}
	const char *apps = t->view ? "" : t->apart == QOO_APART_BOX ?
		" Programs it starts through qoo run in a container with the loan’s folder,"
		" without your home folder or external network access. Existing apps keep their access." :
		" Programs it starts through qoo run as you, with your file and network access.";
	snprintf(text, size, "Every terminal in %s can %s %s. Window and desktop rules apply.%s",
		sheet->task, may, where, apps);
	return true;
}

/* What this one is lent with. */
static void add_lend_options(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_terms *terms = &sheet->terms;
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, "lend-may", "It may", ACT_LEND_MAY, none);
	row->levels = LEVELS;
	sheet_offer(row, terms->level, false);
	const char *why = qoo_agent_never(terms->level, QOO_CAN_OPEN);
	if (why) {
		row->not = 1u << QOO_CAN_OPEN;
		snprintf(row->never, sizeof(row->never), "%s", why);
	}
	snprintf(row->value, sizeof(row->value), "%s", why ? why : terms->view ? "look only" :
		"what it opens is its own");
	bool acts = !terms->view;

	/* (The one it was chosen for; or that it would be, where whoever lends is.) */
	struct qoo_terms one = *terms;
	if (one.desktop < 0) {
		terms_here(sheet, &one, by);
	}
	struct qoo_output *output = qoo_place_by_name(server, one.screen);
	char called[48] = "This one", here[16];
	if (output && !output->home && one.desktop >= 0 && one.desktop < output->ndesktops) {
		qoo_desktop_words(output, one.desktop, NULL, called, sizeof(called), true);
	}
	qoo_text_copy(here, sizeof(here), called);
	const char *const where[] = {"All of them", here, NULL};
	row = sheet_add_choice(sheet, "lend-desktop", "Desktops", ACT_LEND_DESKTOP, where);
	row->pick = terms->desktop < -1 || (terms->desktop >= 0 &&
		(!output || output->serial != sheet->lend_screen)) ? -1 : terms->desktop >= 0;
	snprintf(row->value, sizeof(row->value), "%s", row->pick < 0 ? "choose again" :
		row->pick ? "it stays on that one, whatever you look at" : "it goes where its work is");

	if ((wl_list_length(&server->outputs) > 1 || terms->screen[0]) && terms->desktop == -1) {
		const char *names[CHOICES + 1] = {"Any"};
		int n = 1, pick = terms->screen[0] ? -1 : 0;
		memset(sheet->screen_choices, 0, sizeof(sheet->screen_choices));
		wl_list_for_each_reverse(output, &server->outputs, link) {
			if (n < CHOICES && !output->going && !wlr_box_empty(&output->box) &&
					strlen(output->wlr_output->name) < sizeof(terms->screen)) {
				sheet->screen_choices[n] = output->serial;
				pick = sheet->lend_screen == output->serial ? n : pick;
				names[n++] = output->wlr_output->name;
			}
		}
		row = sheet_add_choice(sheet, "lend-screen", "Screens", ACT_LEND_SCREEN, names);
		row->pick = pick;
	}
	if (acts) {
		static const char *const run[] = {"As you", "In a container", NULL};
		const char *missing = container_missing();
		row = sheet_add_choice(sheet, "lend-apart", "Its programs run", ACT_LEND_APART, run);
		row->pick = terms->apart == QOO_APART_BOX;
		row->not = missing ? 2 : 0;
		snprintf(row->value, sizeof(row->value), "%s", missing ? missing :
			row->pick ? "the loan’s folder, no external network" : "your file and network access");
		if (missing) {
			snprintf(row->never, sizeof(row->never), "%s", missing);
		}
	}
	sheet_add_field(sheet, "lend-name", "Name in Controlplaine", terms->name, "Qoo", ACT_LEND_NAME);
}

/* Lending, a step at a time: where to, then which task and with what. */
void sheet_build_lend(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	installs_load(server);
	installs_poll(server);
	if (!sheet->drafted) {
		sheet->drafted = true;
		terms_usual(server, &sheet->terms);
		if (usually_here(server) || sheet->output[0]) {
			terms_here(sheet, &sheet->terms, by);
		}
		remember_screen(sheet);
		sheet->task_gone = false;
	}
	char program[600], line[480], id[48];
	bool found = agent_program(server, program, sizeof(program));
	struct sheet_row *row;
	struct qoo_install *to = install_by_id(server, sheet->install);

	if (to) {
		row = sheet_add_item(sheet, "back", "‹  Another install", ACT_LEND_BACK);
		snprintf(line, sizeof(line), "Which task at %s", to->name);
		sheet_add_header(sheet, line);
		char tasks[AGENT_TASKS][96], last[200];
		int numbers[AGENT_TASKS], ntasks = 0;
		bool running = install_running(server, to), picked = false;
		install_last_line(server, to, last, sizeof(last));
		if (install_waits(server, to)) {
			ntasks = install_tasks(server, to, tasks, numbers);
		}
		for (int t = 0; t < ntasks; t++) {
			snprintf(id, sizeof(id), "task-%d", t + 1);
			row = sheet_add_item(sheet, id, tasks[t], ACT_LEND_TASK);
			row->a = to->id;
			row->b = numbers[t];
			bool this = !strcmp(tasks[t], sheet->task);
			row->mark = this ? 2 : 1;
			picked = picked || this;
			snprintf(row->value, sizeof(row->value), "%s",
				!strcmp(tasks[t], to->task) ? "last time" : "");
		}
		if (ntasks == 0) {
			if (running) {
				snprintf(line, sizeof(line), "Loading tasks…");
			} else {
				snprintf(line, sizeof(line), "%s didn't answer. Try again.", to->name);
			}
			sheet_add_row(sheet, ROW_TEXT, "lend-note", line);
			if (last[0] && strcmp(last, "The server did not answer.")) {
				sheet_add_text(sheet, last);
			}
			if (!running) {
				row = sheet_add_item(sheet, "lend-again", "Try again", ACT_INSTALL_LEND);
				row->a = to->id;
				row->button = true;
				row->disabled = !found;
			}
		} else if (!picked && sheet->task[0]) {
			sheet->task_gone = true;
			sheet->task[0] = '\0';
		}
		sheet_add_header(sheet, "Permissions");
		add_lend_options(sheet, server, by);
		bool saved = terms_are_usual(server, &sheet->terms);
		row = sheet_add_item(sheet, "lend-keep", saved ? "Saved as the usual permissions" :
			"Save as the usual permissions", ACT_LEND_KEEP);
		row->disabled = saved || lend_problem(sheet);
		snprintf(row->value, sizeof(row->value), "%s", saved ? "" :
			"now it is only for this loan");
		char summary[640];
		bool ready = lend_summary(sheet, picked, summary, sizeof(summary));
		sheet_add_row(sheet, ROW_TEXT, "lend-summary", summary);
		if (picked) {
			snprintf(line, sizeof(line), "Lend to %s", sheet->task);
		} else {
			snprintf(line, sizeof(line), "Choose a task above");
		}
		row = sheet_add_item(sheet, "lend-go", line, ACT_LEND_GO);
		row->a = to->id;
		row->button = true;
		row->disabled = !ready;
		return;
	}

	sheet_add_item(sheet, "back", "‹  All qooers", ACT_LEND_BACK);
	sheet_add_text(sheet, "An agent gets a pointer of its own. It works beside you and never "
		"takes yours, and you can pause it or end the loan at any time, from the bar. "
		"Where does it run?");
	sheet_add_header(sheet, "Controlplaine installs");
	if (!found) {
		snprintf(line, sizeof(line), "%.80s is not installed here. In "
			"Controlplaine, open Permissions and choose Share a Qoo desktop to "
			"get it.", agent_command(server));
		sheet_add_text(sheet, line);
	}
	for (int i = 0; i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		bool lent = install_running(server, install) && install->chosen;
		snprintf(id, sizeof(id), "install-%d", i + 1);
		row = sheet_add_field(sheet, id, install->name, install->url, "https://…",
			ACT_INSTALL_URL);
		row->a = install->id;
		snprintf(row->tail, sizeof(row->tail), "Remove");
		row->tail_action = ACT_INSTALL_REMOVE;
		snprintf(id, sizeof(id), "lend-%d", i + 1);
		struct qoo_cursor *other = lent ? NULL : lend_taken(server, install, sheet);
		if (lent) {
			snprintf(line, sizeof(line), "Lent to %s", install->task);
		} else if (other) {
			snprintf(line, sizeof(line), "%s is lending to a task at %s just now",
				other->name, install->name);
		} else {
			snprintf(line, sizeof(line), "Lend to a task at %s…", install->name);
		}
		row = sheet_add_item(sheet, id, line, lent ? ACT_NONE : ACT_INSTALL_LEND);
		row->a = install->id;
		row->button = !lent && !other;
		row->disabled = !found || lent || other;
		sheet_add_sep(sheet);
	}
	if (server->ninstalls < QOO_MAX_INSTALLS) {
		row = sheet_add_field(sheet, "new-name", "Add an install", server->install_draft_name,
			"what to call it: Production, Studio…", ACT_INSTALL_DRAFT);
		row->b = 0;
		row = sheet_add_field(sheet, "new-server", "at the address", server->install_draft_url,
			"https://…", ACT_INSTALL_DRAFT);
		row->b = 1;
		row = sheet_add_item(sheet, "add-install", server->install_pending.active ?
			"Asking it who it is…" : "Add", ACT_INSTALL_ADD);
		row->button = true;
		row->disabled = !server->install_draft_url[0] || server->install_pending.active;
		/* The ones the Controlplaine here is connected to, if asked for. */
		if (server->install_find == 0) {
			row = sheet_add_item(sheet, "find", "Find the installs this machine's "
				"Controlplaine knows", ACT_INSTALL_FIND);
			snprintf(row->value, sizeof(row->value), "asks it");
		} else if (server->install_find == 1) {
			row = sheet_add_item(sheet, "find", "Asking this machine's Controlplaine…",
				ACT_NONE);
			row->disabled = true;
		} else {
			row = sheet_add_item(sheet, "find", "Look again", ACT_INSTALL_FIND);
			snprintf(row->value, sizeof(row->value), "asks this machine's Controlplaine");
			int offered = 0;
			for (int f = 0; f < server->ninstall_found; f++) {
				bool have = false;
				for (int i = 0; i < server->ninstalls; i++) {
					have = have || !strcmp(server->installs[i].url,
						server->install_found[f].url);
				}
				if (have) {
					continue;
				}
				snprintf(id, sizeof(id), "suggest-%d", f + 1);
				snprintf(line, sizeof(line), "Add %s", server->install_found[f].name);
				row = sheet_add_item(sheet, id, line, ACT_INSTALL_SUGGEST);
				row->b = f;
				row->disabled = server->install_pending.active;
				snprintf(row->value, sizeof(row->value), "%.250s",
					server->install_found[f].url);
				offered++;
			}
			if (!offered) {
				sheet_add_text(sheet, "This machine's Controlplaine knows no others.");
			}
		}
	}
	if (server->install_note[0]) {
		sheet_add_row(sheet, ROW_TEXT, "note", server->install_note);
	}
}

/* The list of what is new in one version ends here. */
static void about_more(struct qoo_sheet *sheet, int left_out) {
	if (left_out > 0) {
		char line[80];
		snprintf(line, sizeof(line), "…and %d more, in CHANGELOG.md", left_out);
		sheet_add_text(sheet, line);
	}
}

#define ABOUT_NEWS 12 // of each version, the first of what is new

static void build_about(struct qoo_sheet *sheet) {
	sheet_add_header(sheet, "qoo " QOO_VERSION);
	sheet_add_text(sheet, "A Wayland compositor where every cursor has its own focus.");
	char line[600];
	const char *p = qoo_changelog;
	int listed = 0;
	while (*p) {
		const char *end = strchr(p, '\n');
		size_t len = end ? (size_t)(end - p) : strlen(p);
		if (len >= sizeof(line)) {
			len = sizeof(line) - 1;
		}
		size_t n = 0;
		for (size_t i = 0; i < len; i++) {
			if (p[i] != '*' && p[i] != '`') { // (here they would only be in the way)
				line[n++] = p[i];
			}
		}
		line[n] = '\0';
		p = end ? end + 1 : p + strlen(p);
		if (!strncmp(line, "## ", 3)) {
			about_more(sheet, listed - ABOUT_NEWS);
			if (listed && !sheet->earlier) {
				sheet_add_item(sheet, "earlier", "Earlier releases…", ACT_EARLIER);
				return;
			}
			listed = 0;
			sheet_add_header(sheet, line + 3);
		} else if (!strncmp(line, "- ", 2)) {
			if (++listed > ABOUT_NEWS) {
				continue;
			}
			char bullet[620];
			snprintf(bullet, sizeof(bullet), "•  %s", line + 2);
			sheet_add_text(sheet, bullet);
		} else if (line[0] && line[0] != '#' && listed <= ABOUT_NEWS) {
			sheet_add_text(sheet, line); // (it goes with the one before)
		}
	}
	about_more(sheet, listed - ABOUT_NEWS);
}

/* Is that page for them? */
bool sheet_page_for(struct qoo_cursor *cursor, int page) {
	return qoo_cursor_admin(cursor) || page == PAGE_QOOERS || page == PAGE_ABOUT;
}

static const char *page_label(struct qoo_cursor *cursor, int page) {
	return page == PAGE_QOOERS && !qoo_cursor_admin(cursor) ? "Who is here" : page_names[page];
}

/* Build the parent first, even while looking at the list. This keeps the
 * same eligibility, defaults and unavailable choices as the wider sheet. */
void sheet_permission_list(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_person *who = qoo_person_by_id(by->server, sheet->permissions);
	struct sheet_row model = {0};
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *r = &sheet->rows[i];
		if (r->action == ACT_Q_LEVEL && r->a == sheet->permissions &&
				!strcmp(r->id, sheet->permission_row)) {
			model = *r;
			break;
		}
	}
	sheet->nrows = 0;
	sheet_add_item(sheet, "permission-back", "‹  Back", ACT_PERMISSION_BACK);
	if (!who || !qoo_cursor_admin(by) || by->who == who || who->admin ||
			model.levels != LEVELS_OWN || model.disabled) {
		sheet_add_text(sheet, "These permissions are no longer available.");
		return;
	}
	char heading[128];
	snprintf(heading, sizeof(heading), who->entry == QOO_ENTRY_OUT ?
		"If %s is let in" : "Permissions for %s", who->name);
	sheet_add_header(sheet, heading);
	for (int i = 0; i < model.ncans; i++) {
		char id[48];
		const struct qoo_can_words *can = &qoo_cans[model.cans[i]];
		snprintf(id, sizeof(id), "permission-%s", can->name);
		struct sheet_row *r = sheet_add_item(sheet, id, can->label, ACT_PERMISSION);
		r->a = who->id;
		r->b = (int)model.cans[i];
		r->check = (model.on >> i) & 1;
		r->stay = true;
		r->disabled = model.not & (1u << i);
		snprintf(r->value, sizeof(r->value), "%s", r->disabled ? model.never : can->says);
	}
	sheet_add_text(sheet, "Window and desktop rules can change this.");
}

void sheet_build_settings(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	snprintf(sheet->title, sizeof(sheet->title), "Settings");
	/* (How qoo is set up is an admin's to say. Who is here anybody can
	 * see, and what they are called themselves is theirs.) */
	if (!sheet_page_for(cursor, sheet->page) || (sheet->lend && !qoo_cursor_admin(cursor))) {
		if (sheet->install) {
			sheet_lend_leave(server, sheet);
			sheet->install = 0;
		}
		sheet->page = PAGE_QOOERS;
		sheet->lend = false;
	}
	switch (sheet->page) {
	case PAGE_DESKTOPS: build_desktops(sheet, server); break;
	case PAGE_WINDOWS: build_windows(sheet, server); break;
	case PAGE_QOOERS:
		if (sheet->lend) {
			sheet_build_lend(sheet, server, cursor);
		} else {
			build_qooers(sheet, server, cursor);
		}
		break;
	case PAGE_ABOUT: build_about(sheet); break;
	case PAGE_LOOK: build_look(sheet, server); break;
	default: build_general(sheet, server); break;
	}
}

bool sheet_build_menu(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	if (sheet->menu == MENU_NOTICES) {
		return build_notices(sheet, cursor);
	} else if (sheet->menu == MENU_ZOOM) {
		return build_zoom(sheet, cursor);
	} else if (sheet->menu == MENU_DESKTOP) {
		return build_desktop_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_WINDOW) {
		return build_window_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_QOOER) {
		return build_qooer_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_QUIT) {
		return build_quit_menu(sheet, server);
	} else if (sheet->menu == MENU_BACK) {
		return build_back(sheet, cursor);
	} else if (sheet->menu == MENU_DESKTOPS) {
		return build_desktop_list(sheet, server, cursor);
	} else if (sheet->menu == MENU_HOMES) {
		return build_home_list(sheet, cursor);
	} else if (sheet->menu == MENU_WINDOWS) {
		return build_window_list(sheet, cursor);
	} else {
		return build_panel_menu(sheet, server, cursor);
	}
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

/* ---- drawing ------------------------------------------------------------- */

/* Where the name of a page is: down the side or, where there is no room for
 * that, in rows across the top. False: it is not there for them. */
bool sheet_page_box(struct qoo_sheet *sheet, int page, struct wlr_box *box) {
	struct qoo_cursor *cursor = sheet->launcher->cursor;
	int n = 0;
	for (int p = 0; p < page; p++) {
		n += sheet_page_for(cursor, p);
	}
	int w = sheet->cw / 3;
	int h = sheet->page_h;
	*box = sheet->narrow ? (struct wlr_box){sheet->cx + n % 3 * w, 46 + n / 3 * h,
		w, h} : (struct wlr_box){10, 50 + n * h, SIDEBAR_W - 14, h};
	return sheet_page_for(cursor, page);
}

/* Is what there is to choose from beside what it is about, and not under it? */
static bool beside(const struct qoo_sheet *sheet) {
	return sheet->kind == SHEET_SETTINGS && !sheet->stacked;
}

/* Where each of the things to choose from begins: they are as wide as they need
 * to be, and share what is left. */
static void lay_choices(const struct qoo_sheet *sheet, struct sheet_row *row) {
	int width[CHOICES], all = 0, shortest = ITEM_TALL;
	for (int cell = 0; cell < row->nchoices; cell++) {
		qoo_text_size(sheet->touch ? FONT_SMALL : "Sans 9", row->choice[cell], 0, &width[cell], NULL);
		all += width[cell];
		if (width[cell] < shortest) shortest = width[cell];
	}
	int room = beside(sheet) ? CHOICE_ROOM : sheet->cw - 24;
	/* Equal space round each label wherever that leaves a full touch
	 * target. A long screen name must still leave room to press "Any". */
	if (sheet->touch && all && all + row->nchoices * (ITEM_TALL - shortest) > room) {
		int spare = room - row->nchoices * ITEM_TALL;
		for (int cell = 0, before = 0; cell < row->nchoices; cell++) {
			before += width[cell];
			row->edge[cell + 1] = ITEM_TALL * (cell + 1) + spare * before / all;
		}
		return;
	}
	for (int cell = 0, before = 0; cell < row->nchoices; cell++) {
		before += width[cell];
		row->edge[cell + 1] = before + (room - all) * (cell + 1) / row->nchoices;
	}
}

/* How large a desktop is drawn on the card, before what was open on it. */
static void card_picture(const struct qoo_sheet *sheet, int *width, int *height) {
	bool narrow = sheet->cw < CARD_NARROW;
	*width = narrow ? 104 : 152;
	*height = narrow ? 66 : 92;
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
	if (!row->tail[0] && row->levels == LEVELS_OWN) return 48;
	int room = sheet->cw - 28 - (row->swatch ? 20 : 0) - (row->tail[0] ? TAIL_W - 4 : 0);
	row->label_h = qoo_text_block(NULL, FONT, row->label, 0, 0, room - (row->agent ? 48 : 0), 2, NULL);
	const char *says = sheet_choice_note(sheet, row);
	int note = says[0] ? qoo_text_block(NULL, "Sans 9", says, 0, 0, room, 2, NULL) : 0;
	if (row->not && row->never[0]) {
		int why = qoo_text_block(NULL, "Sans 9", row->never, 0, 0, room, 2, NULL);
		if (why > note) note = why;
	}
	int head = 10 + row->label_h + note;
	if (head < 48 && (!row->nchoices || row->tail[0])) head = 48;
	return head + (row->nchoices || row->levels == LEVELS_OWN ? 48 : 0);
}

static int item_sides(const struct sheet_row *row) {
	return 24 + (row->swatch ? 20 : 0) + (row->app[0] ? 30 : 0) +
		(row->mark ? 24 : 0) + (row->tail[0] ? TAIL_W + 4 : 0) + (row->check >= 0 ? 44 : 0);
}

static int item_width(const struct sheet_row *row) {
	int name, value = 0;
	qoo_text_size(FONT, row->label, 0, &name, NULL);
	if (row->value[0]) qoo_text_size(FONT_SMALL, row->value, 0, &value, NULL);
	int both = name + (value ? 12 + value : 0);
	/* The detail at the right gets at most half the room plus 40. */
	return item_sides(row) + (both > 2 * (value - 40) ? both : 2 * (value - 40));
}

/* Leave single-line items alone when both the name and its value fit. */
static int item_height(struct qoo_sheet *sheet, struct sheet_row *row) {
	int one = sheet->touch ? ITEM_TALL : ITEM_H;
	if ((!sheet->touch && sheet->menu != MENU_HOMES) || item_width(row) <= sheet->cw) return one;
	row->label_h = qoo_text_block(NULL, FONT, row->label, 0, 0, sheet->cw - item_sides(row), 2, NULL);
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
	sheet->touch = qoo_phone_area(&area);
	if (sheet->kind == SHEET_SETTINGS) {
		w = area.width - 16 < SETTINGS_W ? area.width - 16 : SETTINGS_W;
		h = area.height - 16 < SETTINGS_H ? area.height - 16 : SETTINGS_H;
		sheet->narrow = w < NARROW;
		int pages = 0;
		for (int p = 0; p < PAGE_COUNT; p++) {
			pages += sheet_page_for(cursor, p);
		}
		sheet->page_h = sheet->touch ? ITEM_TALL : ITEM_H;
		if (sheet->touch && !sheet->narrow && pages * ITEM_TALL > h - 54) {
			sheet->page_h = (h - 54) / pages;
		}
		sheet->cx = sheet->narrow ? 6 : SIDEBAR_W + 14;
		sheet->cy = sheet->narrow ? 54 + (pages + 2) / 3 * sheet->page_h : 50;
		sheet->cw = w - sheet->cx - 14;
		sheet->stacked = sheet->touch || sheet->cw < CHOICE_ROOM + LABEL_ROOM;
		sheet->ch = h - sheet->cy - 12;
	} else {
		w = sheet->kind == SHEET_PROMPT ? PROMPT_WIDTH : MENU_WIDTH;
		for (int i = 0; i < sheet->nrows; i++) {
			if (sheet->rows[i].kind == ROW_CHOICE || sheet->rows[i].app[0] ||
					(sheet->touch && sheet->rows[i].kind == ROW_SNAP)) w = MENU_WIDE;
		}
		if (sheet->menu == MENU_HOMES) {
			if (sheet->find[0] && launcher->width > w) w = launcher->width;
			for (int i = 0; i < sheet->nrows && w < 420; i++) {
				if (sheet->rows[i].action != ACT_DESK_GO) continue;
				int need = item_width(&sheet->rows[i]) + 2 * PAD;
				if (need > w) w = need > 420 ? 420 : need;
			}
		}
		w = sheet->menu == MENU_BACK ? CARD_W : w;
		w = w > area.width - 16 ? area.width - 16 : w;
		sheet->cx = PAD;
		sheet->cy = PAD + (sheet->menu == MENU_BACK ? CARD_TITLE :
			sheet->title[0] ? TITLE_H : 0);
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
		if (sheet->menu == MENU_BACK && sheet->kind == SHEET_MENU && row->kind != ROW_TEXT) {
			bool last = i + 2 >= sheet->nrows || sheet->rows[i + 1].kind == ROW_TEXT;
			int picture, from = i;
			card_picture(sheet, &picture, &row->h);
			while (from > 0 && sheet->rows[from].kind != ROW_HEADER) {
				from--;
			}
			/* (A desktop is as high as its picture, however little was on it.) */
			int left = sheet->rows[from].y + row->h + 6 - y;
			row->h = row->foot ? CARD_FOOT : row->kind == ROW_HEADER ? 26 :
				row->kind == ROW_ITEM ? area.width < NARROW ? ITEM_TALL : CARD_ROW :
				(left > 4 ? left : 4) + (last ? 5 : 17);
			if (row->foot) {
				lay_buttons(sheet, row);
			}
			y += row->h;
			continue;
		}
		switch (row->kind) {
		case ROW_HEADER:
			row->h = i == 0 ? 28 : 40;
			break;
		case ROW_TEXT:
			row->h = qoo_text_block(NULL, FONT_SMALL, row->label, 0, 0,
				sheet->cw - 24, 12, NULL) + 10;
			break;
		case ROW_SEP:
			row->h = 9;
			break;
		case ROW_FIELD:
			row->h = field_height(sheet) + (sheet->stacked && row->label[0] ? LABEL_H : 0);
			break;
		case ROW_SNAP:
			row->h = sheet->touch ? 48 : SNAP_H;
			break;
		case ROW_CHOICE:
			if (row->levels == LEVELS_OWN) {
				/* Use the available width even in More, which is always a menu.
				 * Leave the choice words in place for the next resize. */
				bool small = sheet->touch;
				if ((small && row->cell > 0) || (!small && !row->nchoices)) {
					row->cell = -1;
				}
				row->nchoices = small ? 0 : row->ncans;
			}
			row->h = sheet->touch ? touch_choice_height(sheet, row) :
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
	sheet->content_h = y;
	if (sheet->kind != SHEET_SETTINGS) {
		int room = area.height - 16 - sheet->cy - PAD;
		/* The size of the patch covered in another cursor's picture
		 * must say nothing about how many messages there are. */
		if (sheet->menu == MENU_NOTICES) {
			if (room > 360) room = 360;
			launcher->reserved_height = sheet->cy + room + PAD;
		}
		sheet->ch = y < room ? y : room;
		h = sheet->cy + sheet->ch + PAD;
	}
	int max_scroll = sheet->content_h - sheet->ch;
	if (sheet->scroll > max_scroll) sheet->scroll = max_scroll;
	if (sheet->scroll < 0) sheet->scroll = 0;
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
	*w = sheet->cw - *x - 10 - (row->tail[0] ? TAIL_W + 8 : 0);
}

struct wlr_box sheet_snap_cell_box(const struct qoo_sheet *sheet, int cell) {
	int width = sheet->touch ? (sheet->cw - (SNAP_CELLS - 1) * 5) / SNAP_CELLS : SNAP_CELL_W;
	int total = SNAP_CELLS * width + (SNAP_CELLS - 1) * 5;
	return (struct wlr_box){(sheet->cw - total) / 2 + cell * (width + 5),
		sheet->touch ? 4 : (SNAP_H - SNAP_CELL_H) / 2, width, sheet->touch ? ITEM_TALL : SNAP_CELL_H};
}

/* Where one of the things to choose from is within its row: at the right, or in
 * a menu, which is narrow, across it and under the name. */
void sheet_choice_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		int cell, struct wlr_box *box) {
	if (row->foot) {
		*box = (struct wlr_box){8 + row->edge[cell], 6,
			row->edge[cell + 1] - row->edge[cell] - BUTTON_GAP, CARD_FOOT - 12};
		return;
	}
	bool wide = beside(sheet);
	int left = wide ? sheet->cw - 12 - CHOICE_ROOM - (row->tail[0] ? TAIL_W + 4 : 0) : 12;
	int h = sheet->touch ? ITEM_TALL : CHOICE_CELL_H;
	*box = (struct wlr_box){left + row->edge[cell], wide ? (row->h - h) / 2 :
		row->h - h - (sheet->touch ? 4 : 7), row->edge[cell + 1] - row->edge[cell], h};
}

/* And the small button at the end of it. */
void sheet_tail_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		struct wlr_box *box) {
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
	*box = (struct wlr_box){sheet->cw - 8 - w - (row->levels == LEVELS && !beside(sheet) ? 4 : 0), y, w, h};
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
	int inset = more ? 4 : 0;
	qoo_rounded_rect(cr, x, y + inset, w, h - 2 * inset, 6);
	cairo_set_source_rgba(cr, 1, 1, 1, at ? 0.20 : more ? 0.05 : 0.08);
	cairo_fill(cr);
	const char *font = h < 24 ? "Sans 9" : FONT_SMALL;
	qoo_text_size(font, row->tail, 0, &tw, &th);
	qoo_text_draw(cr, font, row->tail, x + (w - tw) / 2.0, y + (h - th) / 2.0,
		w, row->plain_tail ? text_color : danger_color);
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
			row->levels ? qoo_cans[row->cans[row->cell]].says : says;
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
	if (says[0] && sheet->touch) {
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
			never ? dim_color : (const float[]){0.79f, 0.81f, 0.86f, 1});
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
	if (row->kind == ROW_TEXT) {
		qoo_text_block(cr, FONT_SMALL, row->label, x + 12, y + 4, w - 24, 12,
			dim_color);
		return;
	}
	if (row->kind == ROW_CHOICE) {
		draw_choice(cr, launcher, index, x, y);
		return;
	}
	if (row->kind == ROW_SEP) {
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, x + 8, y + 4, w - 16, 1);
		cairo_fill(cr);
		return;
	}
	if (row->kind == ROW_SNAP) {
		for (int cell = 0; cell < SNAP_CELLS; cell++) {
			struct wlr_box b = sheet_snap_cell_box(sheet, cell);
			bool on = selected && cell == row->b;
			qoo_rounded_rect(cr, x + b.x, y + b.y, b.width, b.height, 4);
			cairo_set_source_rgba(cr, 1, 1, 1, on ? 0.20 : 0.09);
			cairo_fill(cr);
			struct wlr_box whole = {(int)(x + b.x) + 2, (int)(y + b.y) + 2,
				b.width - 4, b.height - 4}, part;
			qoo_tile_box(&whole, snap_cells[cell], &part);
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
		return;
	}
	/* A fixed switch still has to be read. Its track and thumb stay dim. */
	const float *color = row->disabled ? (row->check >= 0 ? dim_color : faint_color) : row->danger ? danger_color :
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
		cairo_push_group(cr);
		qoo_icon_draw(cr, qoo_icon_for_app_id(launcher->cursor->server, row->app),
			row->label, lx, y + (row->h - 20) / 2.0, 20);
		cairo_pop_group_to_source(cr);
		cairo_paint_with_alpha(cr, row->disabled ? 0.45 : 1);
		lx += 30;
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
	if (row->tail[0]) {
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
		if (row->value[0]) {
			/* A long value shows its end, where the typing is. */
			qoo_text_size(FONT, row->value, 0, &tw, &th);
			int room = fw - 24;
			cairo_save(cr);
			cairo_rectangle(cr, tx, y, room, fh);
			cairo_clip(cr);
			double shift = tw > room ? tw - room : 0;
			qoo_text_draw(cr, FONT, row->value, tx - shift, ty, 0, text_color);
			cairo_restore(cr);
			tx += tw - shift;
		} else if (row->hint[0]) {
			qoo_text_draw(cr, FONT, row->hint, tx + (selected ? 6 : 0), ty,
				fw - 30, faint_color);
		}
		if (selected) {
			cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 1.0);
			cairo_rectangle(cr, tx + 1, ty + 1, 2, th - 2); // caret
			cairo_fill(cr);
		}
		return;
	}
	if (row->check >= 0) {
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
	/* Window titles and desktop names may only differ at the end. */
	bool name = row->action == ACT_LIST_WINDOW ||
		(row->action == ACT_DESK_GO && (sheet->menu == MENU_DESKTOPS || sheet->menu == MENU_HOMES));
	if (row->label_h) {
		if (name) {
			qoo_text_name_block(cr, FONT, row->label, lx, y + 6, (int)(right - lx), 2, color);
		} else {
			qoo_text_block(cr, FONT, row->label, lx, y + 6, (int)(right - lx), 2, color);
		}
		if (row->value[0]) {
			qoo_text_draw(cr, FONT_SMALL, row->value, lx, y + 7 + row->label_h,
				(int)(right - lx), row->disabled ? faint_color : dim_color);
		}
		return;
	}
	if (row->value[0]) {
		int room = (int)(right - lx) / 2 + 40;
		qoo_text_size(FONT_SMALL, row->value, room, &tw, NULL);
		qoo_text_draw(cr, FONT_SMALL, row->value, right - tw, ty + 1, room,
			row->disabled ? faint_color : dim_color);
		right -= tw + 12;
	}
	if (name) {
		qoo_text_name(cr, FONT, row->label, lx, ty, (int)(right - lx), color);
	} else {
		qoo_text_draw(cr, FONT, row->label, lx, ty, (int)(right - lx), color);
	}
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
		qoo_text_draw(cr, FONT_TITLE, sheet->title, 20, (46 - th) / 2.0 + 2,
			SIDEBAR_W - 20, text_color);
		qoo_text_draw(cr, FONT_TITLE, sheet->page == PAGE_QOOERS && sheet->lend ?
			"Lend to an agent" : page_label(cursor, sheet->page), sheet->narrow ? 100 :
			sheet->cx + 12, (46 - th) / 2.0 + 2, w - 220, text_color);
		/* On a phone there may be no Escape key. */
		const char *close = sheet->touch ? "Close" : "Esc closes";
		qoo_text_size(FONT_SMALL, close, 0, &tw, &th);
		if (sheet->touch) {
			qoo_rounded_rect(cr, w - tw - 36, 4, tw + 26, 40, 6);
			cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
			cairo_fill(cr);
		}
		qoo_text_draw(cr, FONT_SMALL, close, w - tw - (sheet->touch ? 23 : 20),
			(46 - th) / 2.0 + (sheet->touch ? 1 : 2), 0, sheet->touch ? text_color : faint_color);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		if (sheet->narrow) {
			cairo_rectangle(cr, 12, sheet->cy - 5, w - 24, 1);
		} else {
			cairo_rectangle(cr, SIDEBAR_W + 4, 12, 1, h - 24);
		}
		cairo_fill(cr);
		for (int p = 0; p < PAGE_COUNT; p++) {
			struct wlr_box box;
			if (!sheet_page_box(sheet, p, &box)) {
				continue;
			}
			if (p == sheet->page) {
				qoo_rounded_rect(cr, box.x, box.y + 2, box.width, box.height - 4, 7);
				cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 0.28);
				cairo_fill(cr);
			}
			const char *label = page_label(cursor, p);
			qoo_text_size(FONT, label, 0, &tw, &th);
			qoo_text_draw(cr, FONT, label, box.x + 12,
				box.y + (box.height - th) / 2.0, box.width - 16,
				p == sheet->page ? text_color : dim_color);
		}
	} else if (sheet->back) {
		qoo_text_draw(cr, "Sans Bold 15", sheet->title, PAD + 8, PAD + 8,
			w - 2 * PAD - 16, text_color);
		qoo_text_draw(cr, FONT_SMALL, sheet->returned ?
			"qoo restarted. This is what was open:" : "This was open before qoo restarted:",
			PAD + 8, PAD + 38, w - 2 * PAD - 16, dim_color);
	} else if (sheet->title[0]) {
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
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		int y = sheet->cy + row->y - sheet->scroll;
		if (y + row->h <= sheet->cy || y >= sheet->cy + sheet->ch) {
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

/* ---- doing things -------------------------------------------------------- */

/* What an adapter is told when it is started has changed: another one is, and
 * lists the tasks again. The one that was chosen still is, if it is there. */
static void lend_afresh(struct qoo_server *server, struct qoo_sheet *sheet) {
	struct qoo_install *install = install_by_id(server, sheet->install);
	if (install && !install->chosen && install_running(server, install)) {
		install_stop(server, install, true);
		install_start(server, install, &sheet->terms);
	}
}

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

/* False if the action has closed the sheet. */
bool sheet_run_lend(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row) {
	struct qoo_cursor *cursor = sheet->launcher->cursor;
	struct qoo_server *server = cursor->server;
	struct qoo_terms *terms = &sheet->terms;
	struct qoo_install *install = (action >= ACT_INSTALL_URL &&
		action < ACT_INSTALL_DRAFT) || action == ACT_LEND_GO ?
		install_by_id(server, row->a) : NULL;
	char text[300];
	switch (action) {
	case ACT_LEND:
		sheet->lend = true;
		sheet->install = 0;
		sheet->scroll = 0;
		sheet->selected = -1;
		break;
	case ACT_LEND_BACK:
		sheet_lend_leave(server, sheet);
		if (!sheet->install) {
			qoo_qooers_open(cursor, NULL, 0);
			return false;
		}
		sheet->install = 0;
		sheet->task_gone = false;
		sheet->task[0] = '\0';
		sheet->scroll = 0;
		sheet->selected = -1;
		break;
	case ACT_LEND_TASK:
		sheet->task_gone = false;
		snprintf(sheet->task, sizeof(sheet->task), "%.95s", row->label);
		break;
	/* (All of this is for this loan. The adapter is told some of it when it is
	 * started.) */
	case ACT_LEND_MAY: {
		bool view = terms->view;
		if (row->cell >= 0 && row->cell < row->ncans) {
			terms_switch(terms, row->cans[row->cell]);
		}
		if (view != terms->view) {
			lend_afresh(server, sheet);
		}
		break;
	}
	case ACT_LEND_DESKTOP: {
		struct qoo_terms was = *terms, usual;
		if (row->cell == 1) {
			terms_here(sheet, terms, cursor);
		} else {
			terms_usual(server, &usual);
			terms->desktop = -1;
			snprintf(terms->screen, sizeof(terms->screen), "%s", usual.screen);
		}
		remember_screen(sheet);
		if (strcmp(was.desktop < 0 ? was.screen : "",
				terms->desktop < 0 ? terms->screen : "")) {
			lend_afresh(server, sheet);
		}
		break;
	}
	case ACT_LEND_SCREEN: {
		/* A label in a cell may be shortened. Keep the actual screen. */
		const char *name = "";
		if (row->cell > 0) {
			struct qoo_output *out;
			wl_list_for_each(out, &server->outputs, link) {
				if (out->serial == sheet->screen_choices[row->cell] &&
						!out->going && !wlr_box_empty(&out->box)) {
					name = out->wlr_output->name;
					break;
				}
			}
			if (!name[0]) {
				break;
			}
		}
		snprintf(terms->screen, sizeof(terms->screen), "%s", name);
		remember_screen(sheet);
		lend_afresh(server, sheet);
		break;
	}
	case ACT_LEND_APART:
		terms->apart = row->cell == 1 ? QOO_APART_BOX : QOO_APART_DOOR;
		break;
	case ACT_LEND_NAME: {
		char name[sizeof(terms->name)];
		qoo_text_copy(name, sizeof(name), row->value);
		if (strcmp(terms->name, name)) {
			snprintf(terms->name, sizeof(terms->name), "%s", name);
			lend_afresh(server, sheet);
		}
		break;
	}
	case ACT_LEND_KEEP:
		if (!lend_problem(sheet)) {
			terms_keep(server, terms);
		}
		break;
	case ACT_INSTALL_URL:
		if (install && !clean_url(text, sizeof(text), row->value)) {
			snprintf(server->install_note, sizeof(server->install_note),
				"Not changed: an address is https:// and a name, with nothing after "
				"it (http:// only for this machine).");
		} else if (install && !install_running(server, install) &&
				strcmp(text, install->url)) {
			snprintf(install->url, sizeof(install->url), "%.255s", text);
			install->task[0] = '\0'; // (another server: another set of tasks,
			install->cpi[0] = '\0';  //  and not asked who it is)
			installs_save(server);
		}
		break;
	case ACT_INSTALL_REMOVE:
		if (install) {
			char log[512];
			install_stop(server, install, false);
			install_log_path(server, install, log, sizeof(log));
			unlink(log);
			int at = (int)(install - server->installs);
			memmove(install, install + 1,
				(server->ninstalls - at - 1) * sizeof(*install));
			server->ninstalls--;
			installs_save(server);
		}
		break;
	case ACT_INSTALL_LEND:
		if (install && !lend_taken(server, install, sheet)) {
			if (sheet->install != install->id) {
				sheet_lend_leave(server, sheet);
				/* (What it was last lent to is offered, and not more than that.) */
				sheet->task_gone = false;
				snprintf(sheet->task, sizeof(sheet->task), "%s", install->task);
				sheet->scroll = 0;
				sheet->selected = -1;
			}
			sheet->install = install->id;
			install_start(server, install, terms);
		}
		break;
	case ACT_LEND_GO: {
		/* Revalidate at the actual press. If what they saw has changed,
		 * rebuild and let them read it before they press again. */
		char summary[640];
		if (!install || install->id != sheet->install || !sheet->task[0] ||
				!lend_summary(sheet, true, summary, sizeof(summary)) ||
				sheet->nrows < 2 ||
				strcmp(sheet->rows[sheet->nrows - 2].id, "lend-summary") ||
				strcmp(sheet->rows[sheet->nrows - 2].label, summary)) {
			break;
		}
		/* Its number in the list the adapter printed, to that same adapter,
		 * which knows exactly which task that was: the one on the button. */
		char tasks[AGENT_TASKS][96];
		int numbers[AGENT_TASKS];
		int n = install && install_waits(server, install) ?
			install_tasks(server, install, tasks, numbers) : 0;
		for (int t = 0; t < n; t++) {
			if (!strcmp(tasks[t], sheet->task)) {
				snprintf(text, sizeof(text), "%d\n", numbers[t]);
				install_say(install, text);
				install->chosen = install->allowed = true;
				install->came = false;
				install->allowed_at = qoo_now_msec();
				install->terms = *terms;
				snprintf(install->task, sizeof(install->task), "%.95s", tasks[t]);
				installs_save(server);
				qoo_qooers_open(cursor, NULL, 0); // (it is seen to come there)
				return false;
			}
		}
		break;
	}
	case ACT_INSTALL_DRAFT:
		if (row->b) {
			snprintf(server->install_draft_url, sizeof(server->install_draft_url),
				"%.255s", row->value);
		} else {
			snprintf(server->install_draft_name, sizeof(server->install_draft_name),
				"%.47s", row->value);
		}
		break;
	case ACT_INSTALL_ADD:
		install_add_begin(server, server->install_draft_name,
			server->install_draft_url, NULL);
		if (server->install_pending.active) {
			server->install_draft_name[0] = '\0';
			server->install_draft_url[0] = '\0';
		}
		break;
	case ACT_INSTALL_FIND: {
		char file[512], ask[300];
		install_file(server, "peers", file, sizeof(file));
		snprintf(ask, sizeof(ask), "%.255s/api/federation/peers", agent_local(server));
		server->install_note[0] = '\0';
		server->install_find_pid = fetch_start(ask, file);
		server->install_find = 1;
		break;
	}
	case ACT_INSTALL_SUGGEST:
		if (row->b >= 0 && row->b < server->ninstall_found) {
			install_add_begin(server, server->install_found[row->b].name,
				server->install_found[row->b].url, server->install_found[row->b].cpi);
		}
		break;
	}
	return true;
}

void sheet_run_setting(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row) {
	struct qoo_server *server = sheet->launcher->cursor->server;
	char text[300];
	switch (action) {
	case ACT_SET_MOD:
		qoo_setting_set(server, "mod",
			server->mod == WLR_MODIFIER_ALT ? "super" : "alt");
		break;
	case ACT_SET_LOCK: {
		static const int steps[] = {0, 1, 5, 10, 30, 60};
		double minutes = atof(sheet_setting_or_env(server, "lock_after", "QOO_LOCK_AFTER"));
		int next = steps[0];
		for (size_t i = 0; i < sizeof(steps) / sizeof(steps[0]); i++) {
			if (steps[i] > minutes) {
				next = steps[i];
				break;
			}
		}
		snprintf(text, sizeof(text), "%d", next);
		qoo_setting_set(server, "lock_after", text);
		break;
	}
	case ACT_SET_SLEEP:
		snprintf(text, sizeof(text), "%d", sleep_steps[row->cell]);
		qoo_setting_set(server, "sleep_after", text);
		break;
	case ACT_SET_FULLSCREEN:
		qoo_setting_set(server, "fullscreen",
			server->fullscreen_desktop ? "window" : "desktop");
		break;
	case ACT_SET_KEY:
		/* (An emptied box is a choice too, for "none" or "the usual one": it
		 * is kept, or the config file's would be back next time.) */
		qoo_setting_set(server, row->ref, row->value);
		break;
	case ACT_SET_REOPEN: {
		static const char *const to[] = {"ask", "apps", "off"};
		qoo_setting_set(server, "reopen", to[row->cell]);
		break;
	}
	case ACT_SET_TO:
		/* (The row carries what a click turns the setting to.) */
		qoo_setting_set(server, row->ref, row->hint);
		break;
	case ACT_SET_BACKDROP:
		qoo_setting_set(server, "backdrop", row->ref);
		qoo_setting_set(server, "wallpaper", "");
		break;
	case ACT_SET_PICTURE: {
		const char *path = row->b >= 0 && row->b < npictures ?
			pictures[row->b].path : "";
		const char *name = strrchr(path, '/');
		if (name && !strcmp(name + 1, row->label)) { // (still the one the row named)
			qoo_setting_set(server, "wallpaper", path);
		}
		break;
	}
	case ACT_SET_FLAG: {
		const char *now = qoo_setting_get(server, row->ref);
		if (row->b) {
			qoo_setting_set(server, row->ref, now && !strcmp(now, "off") ? NULL : "off");
			break;
		}
		qoo_setting_set(server, row->ref, now && !strcmp(now, "on") ? NULL : "on");
		break;
	}
	case ACT_EARLIER:
		sheet->earlier = true;
		break;
	}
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

void sheet_set_page(struct qoo_launcher *launcher, int page) {
	struct qoo_sheet *sheet = launcher->sheet;
	sheet->permissions = 0;
	sheet->earlier = false;
	sheet->page = (page % PAGE_COUNT + PAGE_COUNT) % PAGE_COUNT;
	if (sheet->install) {
		sheet_lend_leave(launcher->cursor->server, sheet);
	}
	sheet->lend = false;
	sheet->install = 0;
	npictures = -1;
	sheet->scroll = 0;
	sheet->selected = -1;
	sheet_rebuild(launcher);
	sheet->selected = -1;
	qoo_sheet_render(launcher);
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
