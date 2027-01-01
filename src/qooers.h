/* What the Qooers app (qooers.c) and "Mine" (mine.c) are made of. */
#ifndef QOO_QOOERS_H
#define QOO_QOOERS_H

#include "shell.h"

#define MOST_W 1120
#define MOST_H 700
#define HEAD_H 46
#define FOOT_H 56
#define LIST_W 330
#define NARROW 720 // less wide than this, the list and what it is about take turns
#define EDGE 14
#define GAP 8
#define FONT "Sans 11"
#define FONT_BOLD "Sans Bold 11"
#define FONT_SMALL "Sans 9"
#define FONT_NAME "Sans Bold 16"

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.62f, 0.65f, 0.71f, 1.0f};
static const float faint_color[4] = {0.44f, 0.47f, 0.52f, 1.0f};
static const float gold_color[4] = {0.96f, 0.77f, 0.38f, 1.0f};
static const float agent_color[4] = {1.00f, 0.71f, 0.42f, 1.0f};
static const float danger_color[4] = {1.00f, 0.55f, 0.51f, 1.0f};
static const float dark_color[4] = {0.08f, 0.09f, 0.11f, 1.0f};

/* (The last three are those of "Mine".) */
enum tab { TAB_PEOPLE, TAB_TABLE, TAB_NEW, TAB_OPEN, TAB_ALL, TAB_GIVES, TABS };

enum pane { PANE_FRAME, PANE_LIST, PANE_TOP, PANE_PAGE, PANE_PICK, PANES };

enum look { LOOK_TAB, LOOK_CLOSE, LOOK_HEAD, LOOK_TITLE, LOOK_TEXT, LOOK_LINE, LOOK_PERSON,
	LOOK_FACE, LOOK_BUTTON, LOOK_CHIP, LOOK_CARD, LOOK_PICTURE, LOOK_SWITCH, LOOK_WINDOW,
	LOOK_CELL, LOOK_OPTION, LOOK_FIELD, LOOK_PLATE, LOOK_SHOT, LOOK_CHOICE };

enum does { DO_NOTHING, DO_TAB, DO_CLOSE, DO_BACK, DO_PERSON, DO_LET_IN, DO_KEEP_OUT, DO_OUT,
	DO_FORGET, DO_CANCEL, DO_CONFIRM, DO_GO, DO_RENAME, DO_COLOR, DO_PAUSE, DO_ALONE, DO_KEEP, DO_FENCE, DO_ADMIN,
	DO_LEVEL,	DO_ASK_DESK, DO_ASK_WINDOW, DO_ASK_LEVEL, DO_PICK, DO_COLUMNS, DO_INVITE, DO_LEND,
	DO_DROP, DO_COPY, DO_JOINING, DO_NEW_ENTRY, DO_NEW_PEOPLE, DO_NEW_AGENTS, DO_ADD, DO_NAME, DO_MAKE,
	DO_FIND, DO_CLEAR_FIND, DO_ASK_LET, DO_ASK_CHOICE, DO_MORE,
	DO_CARD, DO_KIND, DO_WIN_GO, DO_WIN_BRING, DO_WIN_SHARE, DO_HOME_WHO, DO_WIN_MENU, DO_WIN_CLOSE, DO_LET, DO_CHOOSE,
	DO_STOP, DO_GIVE_NOW, DO_GIVE_CONFIRM, DO_SHARE_BACK, DO_SENDS }; // (from the cards on: mine.c)

enum aside { ASIDE_NONE, ASIDE_INVITE, ASIDE_MAKE }; // instead of somebody's page

enum { PLAIN, STRONG, QUIET, DANGER }; // buttons
#define LIVE_MS 250 // how often the pictures of windows are new
#define SWITCH_ROOM 76 // what a switch needs beside its words

struct piece {
	enum pane pane;
	enum look look;
	enum does does;
	char id[48], label[160], note[256];
	struct wlr_box box; // from the corner of its pane, as if nothing had been scrolled
	uint32_t who, window; // whom it is about (0: everybody), and which window
	char screen[40];
	int desktop, n; // (of a cell or a chip, `n` is what they may do; of a switch, which it is)
	bool on, said, off;
	uint64_t shows; // stands for the windows in a picture
};

struct qoo_qooers {
	struct qoo_launcher *launcher;
	struct wl_event_source *timer;
	enum tab tab;
	uint32_t who;  // whom the page is about (0: nobody, `left` has gone)
	char left[48]; // and what they were called
	bool page;     // and that is what there is to see, where there is room for just one
	enum aside aside; // or how somebody new comes here, or what a new account is called
	struct piece *pieces;
	int n, room;
	char lit[48];  // the piece that is pointed at,
	bool keys;     // or that the keys are at
	double key_x, key_y; // where the pointer was when they used the keys
	uint32_t moved; // when something else came to be where the pointer is
	char tap[48];   // what was pressed last, when and where
	uint32_t tapped;
	double tap_x, tap_y;
	struct wlr_box view[PANES];
	int scroll[PANES], full[PANES];
	int w, h, ax, ay;
	bool touch, narrow, placed;
	int table_scroll;
	int first, columns; // of the table: where it begins, and how many there is room for
	uint64_t drawn;
	char copied[200]; // the address of this place, as it was then
	bool searchable;
	char find[64]; // the same name on the list and in the table
	bool typing;   // a new name
	char text[40];
	char was[40];  // (they may be called something else by now)
	struct piece asks; // what came up (DO_NOTHING: nothing)
	char question[160], yes[160];

	/* "Mine" */
	bool mine;
	uint32_t share, picked; // the window it says of who may use it (0: none), and that is chosen
	uint32_t places[QOO_PEOPLE_SLOTS], places_of; // who has a place on the page of that window
	int nplaces;
	int kind; // what is shown: everything, apps, widgets
	uint32_t pressed; // when that one was, by the pointer
	struct wlr_scene_tree *live_tree; // the pictures, over the rest
	struct qoo_live *live;
	int nlive;
	unsigned ticks;
};

struct place {
	struct qoo_output *output;
	int desktop;
};
#define MOST_PLACES (4 * QOO_MAX_DESKTOPS)

/* qooers.c */
int qoo_page_wide(const char *font, const char *text);
int qoo_page_high(const char *font);
bool qoo_page_here(struct qoo_person *who);
bool qoo_page_somebody(struct qoo_person *who);
const char *qoo_page_app_of(struct qoo_toplevel *window);
struct piece *qoo_page_add(struct qoo_qooers *app, enum pane pane, enum look look, enum does does,
	const char *id, const char *label, int x, int y, int w, int h);
void qoo_page_confirm(struct qoo_qooers *app, const struct piece *p, const char *question,
		const char *label);
int qoo_page_button_width(struct qoo_qooers *app, const char *label);
int qoo_page_button_height(const struct qoo_qooers *app);
struct piece *qoo_page_button(struct qoo_qooers *app, enum pane pane, enum does does,
	const char *id, const char *label, int how, int x, int y, int w);
int qoo_page_text(struct qoo_qooers *app, enum pane pane, const char *text, int x, int y, int w);
int qoo_page_head(struct qoo_qooers *app, enum pane pane, const char *text, int x, int y, int w);
void qoo_page_desktop(struct piece *p, struct qoo_output *output, int desktop);
void qoo_page_desktop_name(struct qoo_qooers *app, struct qoo_output *output, int desktop,
	char *name, size_t size);
int qoo_page_places(struct qoo_server *server, struct place *all, int most);
int qoo_page_option(struct qoo_qooers *app, enum does does, const char *id, const char *label,
	const char *note, uint32_t who, bool on, int x, int y, int w);
struct piece *qoo_page_switch(struct qoo_qooers *app, enum pane pane, enum does does, const char *id,
	enum qoo_can can, enum qoo_level level, const char *no, int x, int y, int w, int h);
int qoo_page_chip_height(struct qoo_qooers *app);
int qoo_page_chip_width(const char *label);
void qoo_page_find(struct qoo_qooers *app, enum pane pane, int x, int y, int w);
void qoo_page_fill(cairo_t *cr, const struct wlr_box *b, double r, double red, double green,
	double blue, double alpha);
void qoo_page_frame(cairo_t *cr, const struct wlr_box *b, double r, double width, const float *c,
	double alpha);
int qoo_page_line(cairo_t *cr, const char *font, const char *text, double x, const struct wlr_box *b,
	int width, const float *color);
bool qoo_page_matches(const struct qoo_qooers *app, const char *name);

/* mine.c */
bool qoo_mine_shares(struct qoo_qooers *app);
int qoo_mine_choices(struct qoo_qooers *app, const struct piece *of, enum qoo_level now, bool as_all, int y,
	int w);
void qoo_mine_build(struct qoo_qooers *app, struct qoo_server *server);
void qoo_mine_draw(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b);
void qoo_mine_live(struct qoo_qooers *app, bool again);
void qoo_mine_free(struct qoo_qooers *app);
bool qoo_mine_run(struct qoo_qooers *app, const struct piece *p);
void qoo_mine_say(struct qoo_qooers *app, const struct piece *of, bool undo, enum qoo_can can);
const char *qoo_mine_never(struct qoo_qooers *app, const struct piece *of, enum qoo_can can);
void qoo_mine_asks(struct qoo_qooers *app, const struct piece *of, char *title, size_t size,
	char *undo, size_t undo_size);

#endif
