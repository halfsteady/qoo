/* Internals shared by the built-in desktop shell (panel, launcher). */
#ifndef QOO_SHELL_H
#define QOO_SHELL_H

#include <cairo.h>

#include "qoo.h"

/* draw.c */
cairo_t *qoo_canvas_begin(int width, int height, struct wlr_buffer **buffer);
void qoo_canvas_end(cairo_t *cr);
void qoo_rounded_rect(cairo_t *cr, double x, double y, double w, double h,
	double r);
void qoo_text_size(const char *font, const char *text, int max_width,
	int *width, int *height);
void qoo_draw_letter_tile(cairo_t *cr, const char *name, double x, double y,
	double size);
int qoo_text_block(cairo_t *cr, const char *font, const char *text, double x,
	double y, int width, int max_lines, const float *rgba);
int qoo_text_draw(cairo_t *cr, const char *font, const char *text, double x,
	double y, int max_width, const float rgba[4]);

/* apps.c: installed applications, from their .desktop files */
enum qoo_app_builtin {
	QOO_APP_NORMAL,
	QOO_APP_QUIT,
	QOO_APP_LOCK,
	QOO_APP_SETTINGS,
};

struct qoo_app {
	char *name;
	char *detail;
	char *exec;
	char *icon;
	char *id;       // desktop file name without ".desktop"
	char *wm_class; // StartupWMClass, if the app declares one
	char *new_window; // how to ask it for another window while it runs, if known
	bool terminal;
	enum qoo_app_builtin builtin;
	int score;
};

struct qoo_app_list {
	struct qoo_app *apps;
	int count;
};

struct qoo_app_list *qoo_apps_load(struct qoo_server *server, bool session);
void qoo_apps_free(struct qoo_app_list *list);
int qoo_apps_filter(struct qoo_app_list *list, const char *query, int *out,
	int max);
const char *qoo_icon_for_app_id(struct qoo_server *server, const char *app_id);
cairo_surface_t *qoo_icon(const char *name);
void qoo_icon_draw(cairo_t *cr, const char *icon, const char *fallback_name,
	double x, double y, double size);

/*
 * launcher.c: the thing a cursor has open in front of everything else. It
 * is the list of apps, or (with a sheet) a menu, a question or the settings
 * page; a cursor has one at a time, and its keys go there.
 */
#define LAUNCHER_MAX_RESULTS 256
struct qoo_sheet;
struct qoo_launcher {
	struct qoo_cursor *cursor;
	struct wlr_scene_buffer *node;
	int x, y, width, height;
	struct qoo_sheet *sheet;

	char query[128];
	struct qoo_app_list *apps;
	int results[LAUNCHER_MAX_RESULTS];
	int nresults;
	int selected;
	int scroll;

	struct wl_event_source *repeat_timer;
	uint32_t repeat_keycode;
	xkb_keysym_t repeat_sym;
	char repeat_text[8];
};
struct qoo_launcher *qoo_popup_create(struct qoo_cursor *cursor);
void qoo_popup_place(struct qoo_launcher *launcher, int x, int y, int width,
	int height);

/* sheet.c */
void qoo_sheet_render(struct qoo_launcher *launcher);
bool qoo_sheet_key(struct qoo_launcher *launcher, xkb_keysym_t sym,
	const char *text);
void qoo_sheet_click(struct qoo_launcher *launcher, double lx, double ly);
bool qoo_sheet_repeats(struct qoo_launcher *launcher, xkb_keysym_t sym);
void qoo_sheet_motion(struct qoo_launcher *launcher, double lx, double ly);
void qoo_sheet_scroll(struct qoo_launcher *launcher, int rows);
void qoo_sheet_free(struct qoo_sheet *sheet);
void qoo_sheet_describe(struct qoo_launcher *launcher, FILE *out);

#endif
