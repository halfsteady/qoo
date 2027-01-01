/* Private to the files that build, draw and run sheets. */
#ifndef QOO_SHEET_H
#define QOO_SHEET_H

#include "shell.h"

#define SHEET_MAX_ROWS 160
#define MENU_WIDTH 272
#define MENU_WIDE 352 // (one that says who may do what)
#define ITEM_H 32
#define SLIDER_END 9 // beyond the track, on either side
#define METER_GAP "  ·  " // between what a row of meters says
#define CHOICES 6

enum sheet_kind { SHEET_MENU, SHEET_PROMPT, SHEET_SETTINGS };
enum menu_kind { MENU_DESKTOP, MENU_WINDOW, MENU_QOOER, MENU_PANEL, MENU_QUIT, MENU_FORCE,
	MENU_DESKTOPS, MENU_WINDOWS, MENU_ZOOM, MENU_NOTICES, MENU_BACK, MENU_HOMES,
	MENU_RUNNING, MENU_SOUND, MENU_SITE };
enum page {
	PAGE_GENERAL, PAGE_LOOK, PAGE_SCREENS, PAGE_INPUT, PAGE_DESKTOPS, PAGE_WINDOWS, PAGE_QOOERS,
	PAGE_ABOUT, PAGE_COUNT,
};

enum row_kind { ROW_HEADER, ROW_TEXT, ROW_SEP, ROW_ITEM, ROW_FIELD, ROW_SNAP,
	ROW_CHOICE, ROW_METERS, ROW_SLIDER };

enum action {
	ACT_NONE,
	ACT_DESK_GO, ACT_DESK_RENAME, ACT_DESK_NAME_SET, ACT_DESK_ADD,
	ACT_DESK_REMOVE, ACT_DESK_COLOR, ACT_DESK_INFINITE, ACT_DESK_ALL_INFINITE,
	ACT_DESK_FIT, ACT_DESK_BACKDROP, ACT_DESK_UNSAY, ACT_DESK_LEVEL,
	ACT_ZOOM_IN, ACT_ZOOM_OUT, ACT_ZOOM_RESET, ACT_ZOOM_ALL,
	ACT_NOTICES, ACT_NOTICE, ACT_CLEAR_NOTICES, ACT_CLEAR_FIND, ACT_PLACES,
	ACT_WIN_NEAR, ACT_WIN_MAX, ACT_WIN_FULL, ACT_WIN_TILE, ACT_WIN_TOP, ACT_WIN_STICKY,
	ACT_WIN_MIN, ACT_WIN_CLOSE, ACT_WIN_FORCE, ACT_WIN_KILL, ACT_WIN_LEVEL, ACT_WIN_UNSAY, ACT_WIN_SHARE, ACT_WIDGET, ACT_WIN_SEND_DESK, ACT_WIN_SEND_PLACE, ACT_WIN_SEND_SCREEN,
	ACT_WIDGET_ADD,
	ACT_Q_RENAME, ACT_Q_NAME_SET, ACT_Q_COLOR, ACT_Q_OUT, ACT_Q_PAUSE,
	ACT_Q_SCREEN, ACT_Q_LEVEL, ACT_Q_ADMIN, ACT_Q_DESK, ACT_Q_ONLY,
	ACT_Q_MORE, ACT_Q_FORGET, ACT_Q_FORGET_CONFIRM, ACT_Q_ENTER, ACT_Q_END,
	ACT_LEND, ACT_LEND_BACK, ACT_LEND_TASK, ACT_LEND_MAY,
	ACT_LEND_DESKTOP, ACT_LEND_SCREEN, ACT_LEND_APART, ACT_LEND_NAME, ACT_LEND_KEEP,
	ACT_LEND_GO,
	ACT_OPEN_SETTINGS, ACT_OPEN_QOOERS, ACT_OPEN_MINE, ACT_OPEN_AGENTS, ACT_LOCK, ACT_LAUNCHER, ACT_RESTART, ACT_QUIT, ACT_POWER,
	ACT_SET_MOD, ACT_SET_SHORTCUTS, ACT_SET_LOCK, ACT_SET_SLEEP, ACT_SET_FULLSCREEN, ACT_SET_KEY, ACT_SET_FLAG,
	ACT_KEEP_SHARING, ACT_END_SHARING, ACT_SET_TO, ACT_SET_WORD, ACT_SET_TERMINAL, ACT_SET_BACKDROP, ACT_SET_PICTURE,
	ACT_INSTALL_URL, ACT_INSTALL_REMOVE, ACT_INSTALL_LEND,
	ACT_INSTALL_DRAFT, ACT_INSTALL_ADD,
	ACT_INSTALL_FIND, ACT_INSTALL_SUGGEST,
	ACT_LIST_WINDOW, ACT_LIST_MENU, ACT_LIST_DESKTOP, ACT_LIST_HOMES,
	ACT_PERMISSION, ACT_PERMISSION_BACK,
	ACT_BACK, ACT_BACK_ONE, ACT_SITE, ACT_SET_REOPEN, ACT_ABOUT,
	ACT_NOTICE_REMOVE, ACT_QUIET, ACT_SCREENSHOT, ACT_RUNNING, ACT_RUN_GO, ACT_RUN_CLOSE,
	ACT_SCREEN_SIZES, ACT_SCREEN_BACK, ACT_SCREEN_SIZE, ACT_SCREEN_TYPED, ACT_SCREEN_SCALE,
	ACT_SCREEN_TURN, ACT_SCREEN_RATE, ACT_SCREEN_ON, ACT_SCREEN_KEEP,
	ACT_SOUND, ACT_SOUND_LEVEL, ACT_SOUND_LESS, ACT_SOUND_MORE, ACT_SOUND_MUTE,
	ACT_SOUND_DEVICE, ACT_SOUND_PLAYER,
	ACT_INPUT_BACK, ACT_INPUT_OPEN, ACT_MOUSE_SET, ACT_MOUSE_FORGET, ACT_KEYS_ADD,
	ACT_KEYS_REMOVE, ACT_KEYS_USE, ACT_KEYS_SET, ACT_KEYS_TYPED, ACT_LAYOUT_NEXT,
};

/* What a ROW_SNAP offers; on a wide screen the thirds too, in two lines of six. */
static const enum qoo_tile snap_cells[] = {QOO_TILE_LEFT, QOO_TILE_RIGHT, QOO_TILE_TOP,
	QOO_TILE_BOTTOM, QOO_TILE_MAXIMIZED, QOO_TILE_TOP_LEFT, QOO_TILE_TOP_RIGHT,
	QOO_TILE_BOTTOM_LEFT, QOO_TILE_BOTTOM_RIGHT};
static const enum qoo_tile snap_cells_wide[] = {QOO_TILE_LEFT, QOO_TILE_RIGHT,
	QOO_TILE_LEFT_THIRD, QOO_TILE_MIDDLE_THIRD, QOO_TILE_RIGHT_THIRD, QOO_TILE_MAXIMIZED,
	QOO_TILE_TOP, QOO_TILE_BOTTOM, QOO_TILE_TOP_LEFT, QOO_TILE_TOP_RIGHT,
	QOO_TILE_BOTTOM_LEFT, QOO_TILE_BOTTOM_RIGHT};

struct sheet_row {
	enum row_kind kind;
	char id[48];
	char label[640];
	char title[640];  // of a window, under what its app is called
	const char *paragraph; // long, static entries in About
	char value[256];  // the text at the right, or what a field holds
	char hint[72];    // shown in an empty field
	char tail[16];    // a small button at the end of the row
	int tail_action;
	int action;
	uint64_t notice; // the version that was here when the list opened
	enum qoo_notice_action press;
	uint32_t a;       // the window or cursor it is about
	int b;            // a desktop, a tile, a page
	char ref[96];     // a screen's name, or a setting's
	int check;        // -1: not a switch
	int percent;      // how far a slider is along,
	bool off;         // and that it counts for nothing now
	bool danger, disabled, dirty, stay, swatch;
	bool button;      // drawn as something to press
	bool agent;       // whose name it is, is an agent's
	bool plain_tail;  // the small button takes nothing away
	bool cross;       // or it is only a cross, which does
	bool fresh;       // a message they have not had before them until now
	int mark;         // one of several to choose from: 1, or 2 if it is this one
	bool one;         // its switch is the choice of one of several: a tick, for this one
	/* What a ROW_CHOICE offers, which of that it is (-1: none), and which one
	 * the pointer or the keys are at. */
	char choice[CHOICES][24];
	int nchoices, pick, cell;
	bool thirds;      // a ROW_SNAP: with those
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
	bool untold;      // it says what somebody presses: for their eyes, not for a program
	float color[3];
	int y, h;         // where it is among the rows
	int label_h;      // when the name and the detail each need the width
};

static inline const char *sheet_label(const struct sheet_row *row) {
	return row->paragraph ? row->paragraph : row->label;
}

struct qoo_sheet {
	enum sheet_kind kind;
	enum menu_kind menu;
	struct qoo_launcher *launcher;
	char title[128];
	int page;
	struct sheet_row rows[SHEET_MAX_ROWS];
	int nrows;
	int selected, hover;
	uint32_t picked_by; // the keyboard of this machine that went to the selected row, or 0
	bool for_hands;     // what was to be done here takes that keyboard, or that mouse
	int changes; // highlights, an index or one section of About
	bool general_loaded; // the programs found when General opened
	struct qoo_starter *starters;
	int nstarters;
	const struct qoo_terminal *terminals[CHOICES];
	int nterminals;
	bool places; // destinations in the window menu
	bool moving; // only destinations, from the Share page in Mine
	bool switching; // while a permission switch is changing
	int scroll, content_h;
	int cx, cy, cw, ch; // where the rows go, inside the sheet
	bool narrow;        // and there is no room for anything beside them,
	bool stacked;       // or in them for what there is to choose beside its name
	bool own_touch;     // their own screen takes touch-sized controls
	bool touch;         // also on any screen as small as a phone
	int page_h, page_y; // the names of the pages: how high each is, where the first is,
	int page_across;    // and how many are side by side
	int ax, ay;         // where a menu was asked for
	double px, py;      // where the pointer was last in it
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
	uint64_t news;    // and what came after this was new when the list opened
	char sliding[48]; // the slider that is held: its row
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
	char sizes[96];  // the screen whose resolutions are open in the list,
	char typed[24];  // what was typed there and has not been chosen yet,
	bool no_size;    // and that it is none
	char inner[24];  // the mouse, or the list of layouts, that is open in Mouse and keyboard,
	char left[24];   // and the one that was
	struct qoo_trying *trying; // while they try their keys there: what has arrived (trying.c)
};

extern const char *const sheet_page_ids[PAGE_COUNT], *const sheet_page_names[PAGE_COUNT];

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
void sheet_catch_up(struct qoo_sheet *sheet);
void sheet_prompt(struct qoo_cursor *cursor, const char *title,
		const char *value, const char *hint, const char *note,
		const struct sheet_row *like);
void sheet_open_settings(struct qoo_cursor *cursor, const char *page,
		struct qoo_output *output, int desktop);

/* menus.c */
bool sheet_is_lent(struct qoo_cursor *cursor);
bool sheet_may_do(struct qoo_server *server, struct qoo_cursor *cursor,
		int action, uint32_t window, int b, const char *ref);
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

/* running.c */
bool sheet_build_running(struct qoo_sheet *sheet, struct qoo_cursor *by);

/* sound.c */
bool sheet_build_sound(struct qoo_sheet *sheet, struct qoo_cursor *by);
bool sheet_run_sound(struct qoo_launcher *launcher, int action, const struct sheet_row *row);

/* site.c */
bool sheet_build_site(struct qoo_sheet *sheet, struct qoo_cursor *by);

/* settings.c */
const char *sheet_setting_or_env(struct qoo_server *server, const char *key,
		const char *env);
const char *sheet_mod_name(struct qoo_server *server);
bool sheet_page_for(struct qoo_cursor *cursor, int page);
void sheet_build_settings(struct qoo_sheet *sheet, struct qoo_cursor *cursor);
void sheet_run_setting(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row);
void sheet_set_page(struct qoo_launcher *launcher, int page);

/* screens.c */
void sheet_build_screens(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by);
const char *sheet_scale_note(const struct qoo_sheet *sheet, const struct sheet_row *row);
void sheet_run_screen(struct qoo_sheet *sheet, int action,
		const struct sheet_row *row);
void sheet_screen_ran(struct qoo_launcher *launcher, int action,
		const struct sheet_row *row);
void sheet_screens_left(struct qoo_cursor *cursor);

/* inputs.c */
void sheet_build_inputs(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by);
bool sheet_inputs_may(struct qoo_cursor *by, int action, const struct sheet_row *row);
void sheet_run_input(struct qoo_sheet *sheet, int action, const struct sheet_row *row);
void sheet_input_ran(struct qoo_launcher *launcher, int action, const struct sheet_row *row);
bool sheet_inputs_key(struct qoo_launcher *launcher, bool field, xkb_keysym_t sym,
		const char *text);

/* trying.c */
bool sheet_may_try(struct qoo_cursor *by);
void sheet_build_trying(struct qoo_sheet *sheet, struct qoo_cursor *by);
void sheet_trying_end(struct qoo_sheet *sheet);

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
struct wlr_box sheet_snap_cell_box(const struct qoo_sheet *sheet,
	const struct sheet_row *row, int cell);
static inline int sheet_snaps(const struct sheet_row *row) {
	return row->thirds ? (int)(sizeof(snap_cells_wide) / sizeof(snap_cells_wide[0])) :
		(int)(sizeof(snap_cells) / sizeof(snap_cells[0]));
}
static inline enum qoo_tile sheet_snap(const struct sheet_row *row, int cell) {
	return row->thirds ? snap_cells_wide[cell] : snap_cells[cell];
}
void sheet_choice_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		int cell, struct wlr_box *box);
void sheet_tail_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		struct wlr_box *box);
struct wlr_box sheet_slider_box(const struct qoo_sheet *sheet, const struct sheet_row *row);

/* sheetact.c */
bool sheet_permissions_run(struct qoo_launcher *launcher, const struct sheet_row *row);
bool sheet_find_homes(struct qoo_launcher *launcher);
bool sheet_cancel_forget(struct qoo_launcher *launcher);
bool sheet_run(struct qoo_launcher *launcher, int action,
		const struct sheet_row *from);

#endif
