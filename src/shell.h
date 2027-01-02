/* Internals shared by the built-in desktop shell (panel, launcher). */
#ifndef QOO_SHELL_H
#define QOO_SHELL_H

#include <cairo.h>
#include <glib.h>

#include "qoo.h"

/* The area below the bar. Leave room to tap on a phone held either way. */
static inline bool qoo_phone_area(const struct wlr_box *area) {
	return area->width < 636 || area->height <= 400;
}

/* A viewer tells us about touch even when its screen is as wide as a monitor. */
static inline bool qoo_touch_area(struct qoo_cursor *cursor, const struct wlr_box *area) {
	return cursor->own ? qoo_own_touch(cursor) : qoo_phone_area(area);
}

/* Offer Fit and open in Fit on the same screens, also on a phone turned sideways. */
static inline bool qoo_compact_bar(struct qoo_cursor *own, int width) {
	if (width < QOO_PANEL_NARROW) return true;
	if (!own) return false;
	struct wlr_box area;
	qoo_cursor_glass_area(own, 0, 0, &area);
	return qoo_phone_area(&area);
}

/* draw.c */
cairo_t *qoo_canvas_begin(int width, int height, struct wlr_buffer **buffer);
#define QOO_FINEST 4 // points to one, each way, at most
struct wlr_buffer *qoo_draw_with(int width, int height,
	void (*draw)(cairo_t *cr, const void *with), const void *with, size_t size);
struct wlr_buffer *qoo_drawn(int width, int height,
	void (*draw)(cairo_t *cr, const void *with), const void *with, size_t size);
struct wlr_buffer *qoo_buffer_fine(struct wlr_buffer *buffer, double scale);
cairo_t *qoo_canvas_begin_at(double scale, int width, int height,
	struct wlr_buffer **buffer);
cairo_t *qoo_canvas_over(struct wlr_buffer *of, struct wlr_buffer **buffer);
void qoo_canvas_part(cairo_t *cr, int x, int width, pixman_region32_t *fresh);
void qoo_canvas_end(cairo_t *cr);
void qoo_rounded_rect(cairo_t *cr, double x, double y, double w, double h,
	double r);
enum { QOO_CARD = 12 }; // how round is what comes up over windows
enum { QOO_SNAP_IN = 6 }; // so far within the place a window would go to is the line that shows it
void qoo_card(cairo_t *cr, double x, double y, double w, double h, double r);
void qoo_text_size(const char *font, const char *text, int max_width,
	int *width, int *height);
void qoo_draw_shield(cairo_t *cr, double x, double y);
void qoo_draw_letter_tile(cairo_t *cr, const char *name, double x, double y,
	double size);
int qoo_text_block(cairo_t *cr, const char *font, const char *text, double x,
	double y, int width, int max_lines, const float *rgba);
int qoo_text_said(cairo_t *cr, const char *font, const char *text, double x, double y,
	int width, const float *rgba);
int qoo_text_name_block(cairo_t *cr, const char *font, const char *text, double x,
	double y, int width, int max_lines, const float *rgba);
int qoo_text_name(cairo_t *cr, const char *font, const char *text, double x,
		double y, int max_width, const float rgba[4]);
int qoo_text_draw(cairo_t *cr, const char *font, const char *text, double x,
	double y, int max_width, const float rgba[4]);

/* anim.c: copies of what is in the scene, and pictures of qoo's own, put
 * anywhere at any size and cut off at the edges of a box */
struct qoo_piece {
	struct wlr_scene_buffer *node;
	struct wlr_fbox src;
	int w, h;
};
void qoo_piece_set(struct qoo_piece *piece, struct wlr_scene_tree *parent,
	struct wlr_buffer *buffer);
void qoo_piece_place(struct qoo_piece *piece, double x, double y, double scale,
	float alpha, const struct wlr_box *clip);
void qoo_piece_drop(struct qoo_piece *piece);
/* How much of a window's frame a copy has. */
enum qoo_copy {
	QOO_COPY_ALL,
	QOO_COPY_NEAR, // not its shadow
	QOO_COPY_APP,  // nor anything that says who is in it: only what the app has drawn
};
struct qoo_mirror *qoo_mirror_create(struct wlr_scene_tree *parent,
	struct wlr_scene_node *of, enum qoo_copy what);
struct qoo_mirror *qoo_mirror_keep(struct qoo_mirror *was, struct wlr_scene_tree *parent,
	struct wlr_scene_node *of, double scale, enum qoo_copy what);
void qoo_mirror_place(struct qoo_mirror *mirror, double x, double y, double sx,
	double sy, float alpha, const struct wlr_box *clip);
void qoo_mirror_raise(struct qoo_mirror *mirror);
void qoo_mirror_destroy(struct qoo_mirror *mirror);
uint64_t qoo_mirror_sum(struct wlr_scene_node *node, uint64_t sum);
void qoo_stage_backdrop(struct qoo_output *output, struct wlr_scene_tree *tree);
void qoo_stage_backdrop_back(struct qoo_output *output);

/* hang.c */
void qoo_hang_veil(struct qoo_toplevel *toplevel);

/* overview.c: a small live picture of a desktop */
struct qoo_mini *qoo_mini_create(struct wlr_scene_tree *parent,
	struct qoo_output *output, int desktop, int width);
void qoo_mini_place(struct qoo_mini *mini, double x, double y, double alpha);
void qoo_mini_refresh(struct qoo_mini *mini);
void qoo_mini_destroy(struct qoo_mini *mini);

/* wallpaper.c */
size_t qoo_wallpaper_source_bytes(void);
void qoo_wallpaper_paint(cairo_t *cr, struct qoo_output *output, double x,
	double y, int width, int height);

/* apps.c: installed applications, from their .desktop files */
enum qoo_app_builtin {
	QOO_APP_NORMAL,
	QOO_APP_QUIT,
	QOO_APP_LOCK,
	QOO_APP_SETTINGS,
	QOO_APP_QOOERS,
	QOO_APP_WIDGETS,
	QOO_APP_DESKTOPS,
	QOO_APP_MINE,
	QOO_APP_SHORTCUTS,
	QOO_APP_SHUT_DOWN,
	QOO_APP_REBOOT,
	QOO_APP_RUNNING,
	QOO_APP_NOTICES,
	QOO_APP_SOUND,
	QOO_APP_SCREENSHOT,
	QOO_APP_PAGE, // of Settings
};

/* Where Apps has it, in the order they are listed. (Every app is in one of them.) */
enum qoo_category {
	QOO_INTERNET, QOO_UTILITIES, QOO_OFFICE, QOO_DEVELOPMENT, QOO_GRAPHICS, QOO_SOUND_VIDEO,
	QOO_GAMES, QOO_EDUCATION, QOO_SYSTEM, QOO_ON_A_MAC, QOO_OTHER, QOO_IN_A_TERMINAL,
	QOO_CATEGORIES,
};
extern const char *const qoo_category_names[QOO_CATEGORIES];

struct qoo_app {
	char *name;
	char *detail;
	char *exec;
	char *command;  // the same as its file has it, with the place for an address
	char *icon;
	char *id;       // desktop file name without ".desktop"
	char *wm_class; // StartupWMClass, if the app declares one
	char *new_window; // how to ask it for another window while it runs, if known
	bool terminal; // runs in a terminal
	bool emulator; // is a terminal
	bool web;      // says that it opens web addresses
	enum qoo_category category;
	bool aside; // part of another app, or there already: only for who searches for it
	enum qoo_app_builtin builtin;
	const char *page; // which one of Settings it opens,
	const char *const *words; // and what else people call what is there
	int score;
};

struct qoo_app_list {
	struct qoo_app *apps;
	int count;
	bool contained; // only what runs from the container
};

struct qoo_app_list *qoo_apps_load(struct qoo_server *server, bool session,
	bool locks, bool ends, bool overview, bool contained);
void qoo_apps_add_pages(struct qoo_app_list *list, struct qoo_cursor *cursor);
void qoo_apps_free(struct qoo_app_list *list);
bool qoo_app_looks(const struct qoo_app *app);
int qoo_apps_filter(struct qoo_app_list *list, const char *query, bool find_only,
	int *out, int max, int *best_score);
int qoo_apps_browse(const struct qoo_app_list *list, int category, int *out, int max);
const char *qoo_app_key(const struct qoo_app *app);
bool qoo_program_exists(const char *name);
const char *qoo_desktop_id(GHashTable *seen, const char *file);
char *qoo_desktop_exec(const char *exec, const char *name, const char *url);

/* site.c: a web address that was typed in Apps, and the browser for it */
#define QOO_WEB "x-scheme-handler/https"
#define QOO_SITE_NOTE "This opens the computer owner’s browser and uses their sign-in."
bool qoo_site_address(const char *typed, char *url, size_t size);
const struct qoo_app *qoo_site_browser(const struct qoo_app_list *list);
void qoo_site_called(const struct qoo_app *browser, char *name, size_t size);
bool qoo_site_installs(const struct qoo_app *browser, bool *seen);
void qoo_site_start(struct qoo_cursor *cursor, const struct qoo_app *browser, const char *url);
void qoo_site_sign(cairo_t *cr, double x, double y, bool plus, const float *color);

/* autostart.c: what is to start with the desktop, from ~/.config/autostart and
 * /etc/xdg/autostart */
struct qoo_starter {
	char *id; // its file's name, without the .desktop
	char *name;
	char *exec;
	bool terminal;
	bool off; // switched off in Settings
};
int qoo_starters(struct qoo_server *server, struct qoo_starter **starters);
void qoo_starters_free(struct qoo_starter *starters, int n);
bool qoo_terminal_app(const char *id, struct qoo_app_list **entries);
const char *qoo_app_name_for_id(struct qoo_server *server, const char *app_id);
const char *qoo_app_name_in_apps(struct qoo_server *server, const char *app_id);
const char *qoo_icon_for_app_id(struct qoo_server *server, const char *app_id);
cairo_surface_t *qoo_icon(const char *name);
void qoo_window_icon(cairo_t *cr, struct qoo_toplevel *w, double x, double y, double size);
void qoo_icon_draw(cairo_t *cr, const char *icon, const char *fallback_name,
	double x, double y, double size);

/* svg.c: icons that are drawings */
cairo_surface_t *qoo_svg_read(const char *name, const char *path);
cairo_surface_t *qoo_icon_file(const char *path);
void qoo_icon_arrived(const char *name);

/* terminal.c: the terminal that qoo opens, and what runs in it */
struct qoo_terminal {
	const char *program, *name; // as it is started, and as people call it
	const char *id;             // its desktop file
	const char *run;            // what comes before a command that is to run in it
	const char *alone;          // what gives a window a process of its own, if that must be said
	const char *said;           // part of an option by which somebody decided about that
};
const struct qoo_terminal *qoo_terminal_kind(const char *command);
bool qoo_terminal_is(const struct qoo_terminal *kind, const char *id);
int qoo_terminals(const struct qoo_terminal **out, int most);
char *qoo_terminal_run(struct qoo_server *server, struct qoo_cursor *cursor, const char *command);

/* often.c: which apps somebody starts most from Apps */
#define QOO_OFTEN 4
void qoo_often_count(struct qoo_cursor *cursor, const char *app);
int qoo_often(struct qoo_cursor *cursor, const char *apps[QOO_OFTEN]);

/*
 * launcher.c: the thing a cursor has open in front of everything else. It
 * is the list of apps, or (with a sheet) a menu, a question or the settings
 * page, or the Qooers app; a cursor has one at a time, and its keys go there.
 */
#define LAUNCHER_MAX_RESULTS 256
#define LAUNCHER_RUN (-1) // the row that runs what was typed, as a command
#define LAUNCHER_WINDOW (-2)
#define LAUNCHER_REOPEN (-3) // what was open before a restart
#define LAUNCHER_SITE (-4)   // the site whose address was typed, in the browser,
#define LAUNCHER_ADD (-5)    // and how to make an app of it
#define LAUNCHER_NONE (-6)   // (room without a row in it)
#define LAUNCHER_WINDOWS 5
#define LAUNCHER_TILES 7
struct qoo_found { // a window that is open, among what was searched for
	uint32_t id, opening;
	bool gone; // or not for them any more: the row stays, and says nothing of it
	bool minimized, usable;
	char title[256], app[128], desktop[176];
	const char *icon; // of that app, in the launcher's list
};

#define QOO_SHORTCUTS 48
struct qoo_shortcut {
	const char *action;
	const char *elsewhere; // the same for who is not at such a window just now (trying.c), or NULL
	char keys[48];
	bool now; // it would do something where they are
};
int qoo_shortcuts(struct qoo_cursor *cursor, struct qoo_shortcut *out);
int qoo_shortcuts_all(struct qoo_cursor *cursor, struct qoo_shortcut *out);

struct qoo_sheet;
struct qoo_qooers;
struct qoo_switcher;
/* field.c: the active single-line editor. No pointers into a list of results. */
struct qoo_field {
	char id[48], value[256];
	int caret, anchor; // UTF-8 byte offsets
	bool changed, seen, dragging;
	struct qoo_clip_read *paste;
	uint64_t generation;
	uint32_t loan, revision;
	struct _PangoLayout *layout;
	struct wlr_box box;
	double scroll, origin, click_x, click_y;
	uint32_t clicked;
};
struct _PangoLayout *qoo_text_layout(cairo_t *cr, const char *font, const char *text, int max_width);
void qoo_field_clear(struct qoo_launcher *launcher);
bool qoo_field_key(struct qoo_launcher *launcher, const char *id, char *value, size_t size,
	xkb_keysym_t sym, const char *text);
bool qoo_field_find(struct qoo_launcher *launcher, char *find, size_t size, bool field,
	xkb_keysym_t sym, const char *text);
bool qoo_field_point(struct qoo_launcher *launcher, double x, double y, bool extend);
void qoo_field_draw(struct qoo_launcher *launcher, cairo_t *cr, const char *id, const char *font,
	const char *value, double x, double y, int width, int height, const float *ink);
void qoo_field_describe(struct qoo_launcher *launcher, FILE *out, const char *id);
void qoo_launcher_insert(struct qoo_launcher *launcher, const char *text);

struct qoo_launcher {
	struct qoo_field field;
	uint32_t mods;
	bool mac;
	struct qoo_cursor *cursor;
	struct wlr_scene_buffer *node;
	int x, y, width, height;
	int reserved_height; // the full patch behind a shorter private menu
	int rows; // of apps, that there is room for
	struct wlr_box area; // what it was fitted into
	bool touch; // the targets it was fitted with
	bool ending_sharing; // waiting for an answer in Settings or Invite
	struct qoo_sheet *sheet;
	struct qoo_qooers *qooers;
	struct qoo_switcher *switcher;
	bool pressed, sliding; // a choice is made on release, unless the list moved
	double slide_y;
	bool drag_list; // opened by resting a drag on the bar
	bool replaced;  // the next one comes up in its place: it is not seen to go
	/* For what only whoever is at this machine may do in it (qoo_hand): all there has been
	 * done in it since it was opened was theirs, the button that is down is that mouse's,
	 * and the key that repeats that keyboard's. (Numbers of devices, or 0.) */
	bool by_hand;
	uint32_t pressed_by, repeat_by;
	double at_x, at_y; // where the pointer was last
	double went;       // so far that mouse has gone since anything else changed what is under it

	char query[256];
	char url[272]; // what was typed, if that is the address of a site,
	const struct qoo_app *browser; // and what opens it (of `apps`), if there is any
	bool shortcuts; // read-only list, with its own search
	struct qoo_shortcut keys[QOO_SHORTCUTS];
	struct qoo_app_list *apps;
	struct qoo_found found[LAUNCHER_WINDOWS];
	int nfound, first_window;
	bool find_only; // they may open no apps where they are
	int results[LAUNCHER_MAX_RESULTS]; // app indices, or one of the special rows above
	int reopen; // number of apps offered in the first row, if any
	int nresults;
	bool runnable; // what is typed names a program there is
	bool contained; // it runs in a container, with what is in that
	int selected;
	int scroll;
	int category; // the one that is listed (-1: all of them, one after the other)
	int beside[QOO_CATEGORIES + 1]; // those to choose from, beside the list (-1 is all),
	int nbeside, over;              // if there are any; and the one a pointer is at, or -1
	int noften;   // so many of the first are the ones they start most
	int tiles[LAUNCHER_TILES]; // qoo's own apps, over the list while nothing is typed
	int ntiles, tile;          // and the one of them that is selected, or -1

	uint64_t does; // stands for what a click in it does,
	struct wlr_box drawn; // where it is, as far as pictures of it are concerned,
	uint32_t drawn_in;    // and on which desktop out of sight (0: on the screens)

	struct wl_event_source *repeat_timer;
	uint32_t repeat_keycode;
	xkb_keysym_t repeat_sym;
	char repeat_text[8];
	int repeat_every; // in ms
};
void qoo_launcher_slide(struct qoo_launcher *launcher);
void qoo_launcher_again(struct qoo_cursor *cursor);
bool qoo_may_find(struct qoo_cursor *cursor, struct qoo_toplevel *window);
void qoo_desktop_where(struct qoo_cursor *cursor, struct qoo_output *output, int desktop,
	char *where, size_t size);
void qoo_found_where(struct qoo_cursor *cursor, struct qoo_toplevel *window, char *where,
	size_t size);
void qoo_button_label(struct qoo_output *output, int desktop, struct qoo_cursor *own,
	char *label, size_t size);
void qoo_desktop_visit(struct qoo_cursor *cursor, struct qoo_toplevel *window);
void qoo_desktop_along(struct qoo_cursor *cursor, struct qoo_toplevel *window);
int qoo_popup_private_height(struct qoo_launcher *launcher, struct qoo_cursor *reader);
struct qoo_launcher *qoo_popup_create(struct qoo_cursor *cursor);
void qoo_launcher_load_apps(struct qoo_launcher *launcher);
void qoo_launcher_fade(struct qoo_launcher *launcher, struct wlr_scene_buffer *tag);
void qoo_popup_changed(struct qoo_launcher *launcher);
void qoo_popup_frame(cairo_t *cr, int w, int h, const float *owner);
void qoo_popup_place(struct qoo_launcher *launcher, int x, int y, int width,
	int height);

/* switcher.c: the windows to go to, while a key is held */
void qoo_switcher_free(struct qoo_switcher *sw);
void qoo_switcher_render(struct qoo_launcher *launcher);
void qoo_switcher_motion(struct qoo_launcher *launcher, double lx, double ly);
void qoo_switcher_click(struct qoo_launcher *launcher, double lx, double ly);
void qoo_switcher_scroll(struct qoo_launcher *launcher, int by);
void qoo_switcher_follow(struct qoo_launcher *launcher);
void qoo_switcher_refit(struct qoo_launcher *launcher);
void qoo_switcher_placed(struct qoo_launcher *launcher);
uint64_t qoo_switcher_does(struct qoo_launcher *launcher);
void qoo_switcher_describe(struct qoo_launcher *launcher, FILE *out);

/* reopen.c, back.c: a window that was open before a restart, and could be again */
struct qoo_back {
	int windows;      // one row per launch, however many windows
	int offer;        // which one that is,
	char id[128];     // and of which app: it may be another's by now
	const char *name, *icon; // (in the launcher's list of apps)
	bool mine, done, minimized;
	uint64_t home;    // recheck access while the card is open
	bool blank;       // no more is shown than that something is there
	uint32_t owner;   // names need not be unique
	char whose[48];
	float color[3];   // that person's
	char desktop[96];
	int at;           // stands for that desktop
	bool plane;       // which is infinite
	struct wlr_box box, screen; // where it was, from the corner of the screen
};
int qoo_reopen_list(struct qoo_cursor *cursor, struct qoo_back *items, int most);
void qoo_reopen_one(struct qoo_cursor *cursor, const struct qoo_back *item);
void qoo_back_picture(cairo_t *cr, const struct qoo_back *items, int from, int to, int lit,
	double x, double y, double width, double height);

/* notify.c */
#define TOAST_WIDTH 360
#define QOO_RECENT 20
enum qoo_notice_action { NOTICE_NONE, NOTICE_GONE, NOTICE_CLICK, NOTICE_VISIT };
void qoo_share_window_usual(struct qoo_person *by, struct qoo_toplevel *window);
bool qoo_share_window(struct qoo_person *by, struct qoo_toplevel *window, uint32_t who,
	enum qoo_level level, bool reset);
const char *qoo_share_desktop(struct qoo_cursor *by, struct qoo_output *output, int desktop,
	struct qoo_person *who, enum qoo_level level);
int qoo_notices_new(struct qoo_cursor *by);
uint64_t qoo_notices_opened(struct qoo_cursor *by);
bool qoo_notice_fresh(struct qoo_cursor *by, uint64_t version, uint64_t since);
bool qoo_notify_up(struct qoo_server *server, struct qoo_output *output);
void qoo_panel_notices(struct qoo_cursor *by);
void qoo_panel_sound(struct qoo_server *server, bool looks);
bool qoo_panel_scroll(struct qoo_cursor *cursor, double delta);
int qoo_desktop_count(struct qoo_cursor *by, struct qoo_output *out, int desktop,
	char *text, size_t size);
int qoo_notice_open(struct qoo_cursor *by, uint64_t versions[QOO_RECENT]);
void qoo_notice_time(struct qoo_cursor *by, uint64_t version, char *buf, size_t size);
const char *qoo_notice_read(struct qoo_cursor *by, uint64_t version,
	enum qoo_notice_action *action);
void qoo_notice_press(struct qoo_cursor *by, uint64_t version,
	enum qoo_notice_action expected);
void qoo_notices_clear(struct qoo_cursor *by, uint64_t through);
void qoo_notice_remove(struct qoo_cursor *by, uint64_t version);
void qoo_notice_icon(cairo_t *cr, struct qoo_cursor *by, uint64_t version, double x, double y,
	double size);
void qoo_quiet_set(struct qoo_cursor *by, bool on);
void qoo_notices_renumber(struct qoo_output *output, int index, int by);

/* joining.c */
bool qoo_joining_press(struct qoo_launcher *launcher, bool off, bool confirmed);

/* sheet.c */
int qoo_battery(bool *charging);
bool qoo_backlight(char *name, size_t size, int *now, int *most);
void qoo_menu_back(struct qoo_cursor *cursor, bool returned);
void qoo_menu_site(struct qoo_cursor *cursor);
bool qoo_sheet_settles(struct qoo_cursor *cursor);
void qoo_notices_changed(struct qoo_server *server);
void qoo_notice_home(struct qoo_cursor *by, struct qoo_output *home, const char *summary,
	const char *body);
void qoo_sheet_render(struct qoo_launcher *launcher);
uint64_t qoo_sheet_does(const struct qoo_sheet *sheet);
bool qoo_sheet_key(struct qoo_launcher *launcher, xkb_keysym_t sym,
	const char *text);
void qoo_sheet_click(struct qoo_launcher *launcher, double lx, double ly);
bool qoo_sheet_repeats(struct qoo_launcher *launcher, xkb_keysym_t sym);
struct qoo_output *qoo_sheet_drag_at(struct qoo_launcher *launcher, double lx, double ly,
	uint32_t *window, int *desktop);
void qoo_sheet_motion(struct qoo_launcher *launcher, double lx, double ly);
void qoo_sheet_scroll(struct qoo_launcher *launcher, int pixels);
bool qoo_sheet_wheel(struct qoo_launcher *launcher, int steps);
bool qoo_sheet_slide(struct qoo_launcher *launcher, double lx, double ly, bool begins);
void qoo_sheet_free(struct qoo_sheet *sheet);
void qoo_sheet_leave(struct qoo_cursor *cursor);
void qoo_sheet_opened_at(struct qoo_sheet *sheet, double *x, double *y);
bool qoo_sheet_shows(const struct qoo_sheet *sheet, struct qoo_cursor *reader);
void qoo_sheet_follow(struct qoo_launcher *launcher);
void qoo_sheet_refit(struct qoo_launcher *launcher);
bool qoo_settings_shown(struct qoo_cursor *cursor);
void qoo_sheet_describe(struct qoo_launcher *launcher, FILE *out);

/* What an agent is being lent, before it is here or if it does not come. */
struct qoo_loan {
	uint32_t install; // by which adapter
	pid_t pid;        // 0: that has ended
	char what[160], says[200];
};
int qoo_loans_begun(struct qoo_server *server, struct qoo_loan *loans, int most);
void qoo_loan_drop(struct qoo_server *server, uint32_t install, pid_t pid);

/* qooers.c: the same, of the Qooers app */
bool qoo_name_matches(const char *find, const char *text);
bool qoo_qooers_find_at(struct qoo_launcher *launcher, double lx, double ly);
void qoo_qooers_render(struct qoo_launcher *launcher);
uint64_t qoo_qooers_does(const struct qoo_qooers *app);
bool qoo_qooers_key(struct qoo_launcher *launcher, xkb_keysym_t sym, const char *text);
bool qoo_qooers_repeats(struct qoo_launcher *launcher, xkb_keysym_t sym);
void qoo_qooers_click(struct qoo_launcher *launcher, double lx, double ly);
void qoo_qooers_motion(struct qoo_launcher *launcher, double lx, double ly);
void qoo_qooers_scroll(struct qoo_launcher *launcher, int pixels);
void qoo_qooers_free(struct qoo_qooers *app);
void qoo_qooers_leave(struct qoo_cursor *cursor);
void qoo_qooers_opened_at(const struct qoo_qooers *app, double *x, double *y);
bool qoo_qooers_shows(const struct qoo_qooers *app, struct qoo_cursor *reader);
void qoo_qooers_follow(struct qoo_launcher *launcher);
void qoo_qooers_refit(struct qoo_launcher *launcher);
void qoo_qooers_placed(struct qoo_launcher *launcher);
void qoo_qooers_describe(struct qoo_launcher *launcher, FILE *out);

#endif
