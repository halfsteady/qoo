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
};

struct qoo_app {
	char *name;
	char *detail;
	char *exec;
	char *icon;
	char *id;       // desktop file name without ".desktop"
	char *wm_class; // StartupWMClass, if the app declares one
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

#endif
