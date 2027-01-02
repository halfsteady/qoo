/*
 * The panel: a bar along the top of each screen.
 *
 *   [Apps] 1 2 3 4  [window] [window] ...  (1) (2) (agent)  ~ bell  Sun 20 Dec 14:05
 *
 * It is shared by every cursor but acts for the one that clicks it: "Apps"
 * opens that cursor's launcher, a window button focuses that window for that
 * cursor. The numbers are this screen's desktops; the window buttons are the
 * windows on the desktop it is showing. Window buttons are underlined in the colours of the cursors
 * focused on them, so the bar also shows who is working where.
 *
 * What there is no room for is in a list: the windows that have no button, and
 * the desktops if they would take most of the bar. On a narrow screen both are:
 *
 *   [::] [Main v]          [the window they are in  6 v] [...]  14:05
 */
#include <math.h>
#include <linux/input-event-codes.h>
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "shell.h"
#include "sound.h"

#define PANEL_MAX_ITEMS 192 // (a window's button is 61 wide, and a screen up to 7680)
#define PANEL_FONT "Sans 10"
#define PANEL_INSET 4    // above and below the button; the whole bar takes the press
#define PANEL_TOUCH_W 40
#define PANEL_WINDOW_MAX 210
#define PANEL_WINDOW_MIN 56
#define PANEL_WINDOW_TITLE 140 // room for a title before grouping touch buttons
#define PANEL_LIST_W 44  // the button of the windows that have none
#define PANEL_LIST_TEXT 28 // in it, what there is beside how many they are,
#define PANEL_LIST_ICON 30 // or before the title of a single one,
#define PANEL_LIST_MORE 21 // and after that
#define PANEL_WORDED 480 // less, and "Apps" is a picture only (if there are windows)
#define PANEL_MENU_W 40  // the button of a window's menu, there
#define PANEL_TITLE_LEAST 64 // of a window's name, before "3 windows" is only "3"
#define PANEL_GAP 5      // between those of windows
#define PANEL_ZOOM_W 52  // how big things are on an infinite desktop
#define PANEL_HOUSE_W 17 // before the name of a desktop of somebody's own
#define PANEL_INFINITE_W 14 // after that of an infinite one
#define PANEL_HOMES_W 48 // the button of those that others have
#define PANEL_NAME_W 96  // the most that is said of a desktop's name,
#define PANEL_NAME_LEAST 48 // and what it has before there is a clock
#define PANEL_PILL_LEAST 60 // somebody's pill, with a little of their name
#define PANEL_SIGN_W 30  // a sign before the clock: see signs[]
#define PANEL_SIGNS 800  // less, and of those there is only the bell
#define PANEL_BATTERY_W 60

enum panel_item_kind {
	PANEL_APPS,
	PANEL_WINDOW,
	PANEL_CURSOR,
	PANEL_CLOCK,
	PANEL_DESKTOP, // id: its number, from 1
	PANEL_OVERVIEW,
	PANEL_ZOOM, // how big things are on an infinite desktop
	PANEL_DESKTOPS, // the one showing, and the list of them
	PANEL_WINDOWS,  // the list of the windows
	PANEL_MENU,     // the menu of the window they are in: id
	PANEL_NEAR,     // fit that window to their screen, and back: id
	PANEL_ADMIN,    // on the main screen: it is an admin's, and all qooers
	PANEL_HOME,     // a desktop of somebody's own: its number there, from 1
	PANEL_HOMES,    // the list of those that others have
	PANEL_BELL,     // the notifications, and how many there are that nobody has read
	PANEL_RUNNING,  // what is running here
	PANEL_BATTERY,  // on a machine that has one
	PANEL_SOUND,    // how loud it is, where there is anything to be heard by
	PANEL_LAYOUT,   // what the keys write, where there is more than one layout
};

static const char *const kinds[] = {"apps", "window", "cursor", "clock", "desktop",
	"overview", "zoom", "desktops", "windows", "menu", "near", "admin", "home", "homes",
	"bell", "running", "battery", "sound", "layout"};

/* How full it is in percent, as last looked at: with every minute of the clock. */
static int battery = -1;
static bool charging;

struct panel_item {
	enum panel_item_kind kind;
	uint32_t id;
	uint32_t serial; // whose it is, of a cursor (a number is given to the next one)
	struct qoo_output *output; // what a desktop is one of (none, or off: NULL)
	struct wlr_box box; // layout coordinates
	uint64_t who; // who was in that window when it was drawn
};

struct qoo_panel {
	struct qoo_server *server;
	struct qoo_output *output;
	struct qoo_output *desks; // whose row of desktops is in it: not of a desktop of somebody's own
	struct qoo_shadow *view; // for a desktop kept going out of sight: its own
	struct qoo_cursor *own;  // on a screen of somebody's own (own.c): theirs
	struct wlr_scene_buffer *node;
	struct wlr_box box;
	struct panel_item items[PANEL_MAX_ITEMS];
	int nitems;
	double ty;  // how far down its words are
	char clock[64]; // what the time was when all of it was drawn
	uint64_t rest;  // and what else there was to tell (rest_of)
	char says[24];  // how many are in the list of windows, as its button says it,
	uint32_t names; // or the single one that it calls by its title
	bool plain; // there is no room for the sign of an infinite desktop
	bool again; // it is to be drawn again
};

/* Reserve the space for a tap while measuring, before placing anything beside it. */
static int button_width(struct qoo_panel *panel, int width) {
	return panel->box.height > QOO_PANEL_HEIGHT && width < PANEL_TOUCH_W ? PANEL_TOUCH_W : width;
}

/* The desktop a panel is the panel of. */
static int panel_desktop(struct qoo_panel *panel) {
	return panel->own ? qoo_cursor_desktop(panel->own, NULL) : panel->view ? panel->view->desktop : panel->output->desktop;
}

static const float color_text[4] = {0.92f, 0.93f, 0.95f, 1.0f};
static const float color_dim[4] = {0.62f, 0.64f, 0.69f, 1.0f};
static const float color_admin[4] = {0.96f, 0.77f, 0.38f, 1.0f};

static struct panel_item *panel_add_item(struct qoo_panel *panel, enum panel_item_kind kind,
		uint32_t id, int x, int y, int w, int h) {
	static struct panel_item spare;
	if (panel->nitems >= PANEL_MAX_ITEMS) {
		return &spare;
	}
	struct panel_item *item = &panel->items[panel->nitems++];
	item->kind = kind;
	item->id = id;
	item->output = panel->output;
	struct qoo_cursor *cursor = kind == PANEL_CURSOR ?
		qoo_cursor_by_id(panel->server, id) : NULL;
	item->serial = cursor ? cursor->serial : 0;
	item->box = (struct wlr_box){panel->box.x + x, panel->box.y + y, w, h};
	return item;
}

enum clock_detail { TIME_ONLY, WITH_DATE, WITH_WEEKDAY };

/* "Mon 21 Dec  16:05", or as Settings has it: a 12-hour clock, no date. */
static void clock_text(struct qoo_server *server, char *buf, size_t size, enum clock_detail detail) {
	time_t now = time(NULL);
	struct tm tm;
	localtime_r(&now, &tm);
	const char *hours = getenv("QOO_CLOCK");
	const char *date = getenv("QOO_CLOCK_DATE");
	bool twelve = hours && !strcmp(hours, "12");
	if (date && !strcmp(date, "off")) detail = TIME_ONLY;
	const char *format = detail == WITH_WEEKDAY ? (twelve ? "%a %-d %b  %-I:%M %p" : "%a %-d %b  %H:%M") :
		detail == WITH_DATE ? (twelve ? "%-d %b  %-I:%M %p" : "%-d %b  %H:%M") :
		(twelve ? "%-I:%M %p" : "%H:%M");
	strftime(buf, size, format, &tm);
}

/* No more than the time, as it is in the bar. */
void qoo_clock_brief(struct qoo_server *server, char *buf, size_t size) {
	clock_text(server, buf, size, TIME_ONLY);
}

/* The windows on the desktop this screen is showing, in the order they
 * were opened, so buttons do not jump around. */
static bool panel_has(struct qoo_panel *panel, struct qoo_toplevel *toplevel) {
	struct qoo_output *at = panel->output;
	bool on;
	if (panel->own) { // (and what is not for them to see has no name)
		at = NULL; // (the screen may have gone since it was drawn)
		int desktop = qoo_cursor_desktop(panel->own, &at);
		on = at && qoo_toplevel_with(toplevel, panel->own) &&
			qoo_sees(panel->own, toplevel) &&
			qoo_desktop_open_to(at, desktop, panel->own);
	} else {
		on = panel->view ? qoo_toplevel_view(toplevel) == panel->view :
			qoo_toplevel_on_current(toplevel);
	}
	return toplevel->mapped && !toplevel->widget && on &&
		(toplevel->output == at || !toplevel->output);
}

static int panel_windows(struct qoo_panel *panel, struct qoo_toplevel **out,
		int max, struct qoo_cursor *reader) {
	int n = 0;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &panel->server->toplevels, link) {
		if (n == max && (!reader || reader->focus != toplevel)) continue;
		if (!panel_has(panel, toplevel) || (reader && !qoo_sees(reader, toplevel))) continue;
		if (n < max) {
			out[n++] = toplevel;
		} else if (n) {
			out[n - 1] = toplevel; // keep the one they are in
		}
	}
	for (int i = 1; i < n; i++) {
		struct qoo_toplevel *t = out[i];
		int j = i - 1;
		for (; j >= 0 && out[j]->id > t->id; j--) {
			out[j + 1] = out[j];
		}
		out[j + 1] = t;
	}
	return n;
}

/* The windows that have a name in the bar `cursor` has before it, and that it
 * may see: the ones opened last first. */
int qoo_panel_list(struct qoo_cursor *cursor, struct qoo_output *output,
		struct qoo_toplevel **out, int max) {
	struct qoo_shadow *view = qoo_cursor_view(cursor);
	struct qoo_panel *panel = cursor->own ? cursor->panel : view ? view->panel :
		output ? output->panel : NULL;
	struct qoo_toplevel *windows[QOO_LISTED_MAX];
	if (max > QOO_LISTED_MAX) max = QOO_LISTED_MAX;
	int n = panel && panel->output ? panel_windows(panel, windows, max, cursor) : 0;
	int found = 0;
	while (n > 0) out[found++] = windows[--n];
	return found;
}

static void draw_mouse_glyph(cairo_t *cr, double x, double y) {
	cairo_set_line_width(cr, 1.2);
	qoo_rounded_rect(cr, x + 0.5, y + 0.5, 7, 11, 3.5);
	cairo_stroke(cr);
	cairo_move_to(cr, x + 4, y + 2.5);
	cairo_line_to(cr, x + 4, y + 5);
	cairo_stroke(cr);
}

static void draw_keyboard_glyph(cairo_t *cr, double x, double y) {
	cairo_set_line_width(cr, 1.2);
	qoo_rounded_rect(cr, x + 0.5, y + 1.5, 14, 9, 2);
	cairo_stroke(cr);
	for (int i = 0; i < 3; i++) {
		cairo_rectangle(cr, x + 3.5 + i * 3.5, y + 4, 1.5, 1.5);
	}
	cairo_rectangle(cr, x + 4.5, y + 7, 6, 1.2);
	cairo_fill(cr);
}

/* The sign on an infinite desktop's button, about (x, y). */
static void draw_infinite(cairo_t *cr, double x, double y) {
	for (int i = 0; i <= 48; i++) {
		double t = i * 6.283185 / 48, d = 1 + sin(t) * sin(t);
		double px = x + 5.5 * cos(t) / d, py = y + 8 * sin(t) * cos(t) / d;
		if (i == 0) {
			cairo_move_to(cr, px, py);
		} else {
			cairo_line_to(cr, px, py);
		}
	}
	cairo_close_path(cr);
	cairo_set_line_width(cr, 1.2);
	cairo_stroke(cr);
}

/* That there is a list behind it, about (x, y). */
static void draw_more(cairo_t *cr, double x, double y) {
	cairo_new_path(cr);
	cairo_move_to(cr, x - 3.5, y - 1.5);
	cairo_line_to(cr, x, y + 2);
	cairo_line_to(cr, x + 3.5, y - 1.5);
	cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, 0.70);
	cairo_set_line_width(cr, 1.4);
	cairo_stroke(cr);
}

/* More than one window, 14 by 11: before how many, where there is no room for the word. */
static void draw_windows(cairo_t *cr, double x, double y) {
	cairo_new_path(cr);
	qoo_rounded_rect(cr, x + 0.6, y + 3, 9.8, 7.4, 1.6);
	cairo_move_to(cr, x + 0.6, y + 5.4);
	cairo_line_to(cr, x + 10.4, y + 5.4);
	cairo_move_to(cr, x + 3.6, y + 3);
	cairo_line_to(cr, x + 3.6, y + 0.6);
	cairo_line_to(cr, x + 13.4, y + 0.6);
	cairo_line_to(cr, x + 13.4, y + 7.8);
	cairo_line_to(cr, x + 10.4, y + 7.8);
	cairo_set_source_rgba(cr, color_text[0], color_text[1], color_text[2], 0.85);
	cairo_set_line_width(cr, 1.2);
	cairo_stroke(cr);
}

/* A window put away: down to the low dash of its minimize button. */
static void draw_minimized(cairo_t *cr, double x, double y) {
	cairo_save(cr);
	cairo_new_path(cr);
	cairo_move_to(cr, x - 4, y - 4);
	cairo_line_to(cr, x, y);
	cairo_line_to(cr, x + 4, y - 4);
	cairo_move_to(cr, x - 5, y + 4);
	cairo_line_to(cr, x + 5, y + 4);
	cairo_set_source_rgb(cr, color_text[0], color_text[1], color_text[2]);
	cairo_set_line_width(cr, 2);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_stroke(cr);
	cairo_restore(cr);
}

/* What a desktop is called in the bar: of somebody's own screen, or of a monitor. */
void qoo_button_label(struct qoo_output *output, int desktop, struct qoo_cursor *own,
		char *label, size_t size) {
	if (own && output->desktop_owner[desktop]) { // (if they may know its app)
		qoo_desktop_words(output, desktop, own, label, size, true);
	} else {
		qoo_desktop_label(output, desktop, label, size);
	}
}

/* A desktop of somebody's own, and not one made there for a full-screen window? */
static bool home_button(struct qoo_output *output, int d) {
	return output && output->home && d >= 0 && !output->desktop_owner[d];
}

/* A house, 12 by 11, for a desktop of somebody's own; `full` for the one they are on. */
static void draw_house(cairo_t *cr, double x, double y, bool full) {
	cairo_new_path(cr);
	cairo_move_to(cr, x + 0.6, y + 5.6);
	cairo_line_to(cr, x + 6, y + 0.8);
	cairo_line_to(cr, x + 11.4, y + 5.6);
	cairo_set_line_width(cr, 1.3);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_stroke(cr);
	cairo_move_to(cr, x + 2.2, y + 4.8);
	cairo_line_to(cr, x + 2.2, y + 10.4);
	cairo_line_to(cr, x + 9.8, y + 10.4);
	cairo_line_to(cr, x + 9.8, y + 4.8);
	if (full) {
		cairo_line_to(cr, x + 6, y + 1.4);
		cairo_close_path(cr);
		cairo_fill(cr);
	} else {
		cairo_stroke(cr);
	}
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_BUTT);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_MITER);
}

static bool infinite_sign(struct qoo_panel *panel, struct qoo_output *output, int d) {
	return output && d >= 0 && output->planes[d].on && !panel->plain;
}

/* What is on the button of a desktop, and how wide that is, with no more than
 * `most` for its name. */
static int desktop_button(struct qoo_panel *panel, struct qoo_output *output, int d, bool listed,
		int most, char *label, size_t size, int *text_width) {
	bool home = home_button(output, d);
	if (d < 0 && !most && output) {
		int count = 0;
		for (int i = 0; i < output->ndesktops; i++) {
			if (!panel->own || qoo_desktop_open_to(output, i, panel->own)) count++;
		}
		snprintf(label, size, "%d", count);
	} else if (d < 0) { // (they are on none of these just now)
		snprintf(label, size, output ? "Desktops" : "");
	} else if (home && panel->own && qoo_home_owner(output) != panel->own->who) {
		qoo_text_copy(label, size, qoo_home_owner_name(output));
	} else {
		qoo_button_label(output, d, panel->own, label, size);
	}
	qoo_text_size(PANEL_FONT, label, 0, text_width, NULL);
	/* A number gets a square; a name gets the room it needs. */
	int width = d < 0 || home || output->desktop_names[d][0] || output->desktop_owner[d] ?
		(*text_width > most ? most : *text_width) + 16 : 24;
	width += (home ? PANEL_HOUSE_W : 0) + (infinite_sign(panel, output, d) ? PANEL_INFINITE_W : 0);
	return button_width(panel, width + (listed ? 16 : 0));
}

/* Room for the desktop buttons, including the gaps. */
static int desktops_width(struct qoo_panel *panel, struct qoo_output *home, bool others,
		bool listed) {
	struct qoo_output *at = panel->output;
	char label[160];
	int all = 0, tw;
	struct qoo_output *desks = panel->desks;
	if (desks && listed) {
		int d = desks == at ? panel_desktop(panel) : -1;
		all += desktop_button(panel, desks, d, true, PANEL_NAME_W, label, sizeof(label), &tw) + 2;
	}
	for (int d = 0; desks && !listed && d < desks->ndesktops; d++) {
		if (!panel->own || qoo_desktop_open_to(desks, d, panel->own)) {
			all += desktop_button(panel, desks, d, false, PANEL_NAME_W, label, sizeof(label), &tw) + 2;
		}
	}
	if (home) {
		all += desktop_button(panel, home, 0, false, PANEL_NAME_W, label, sizeof(label), &tw) + 6;
	}
	for (int d = 1; at->home && d < at->ndesktops; d++) {
		all += desktop_button(panel, at, d, false, PANEL_NAME_W, label, sizeof(label), &tw) + 2;
	}
	if (others) {
		all += (at->home && at != home ? desktop_button(panel, at, 0, true, PANEL_NAME_W, label,
			sizeof(label), &tw) : PANEL_HOMES_W) + 6;
	}
	return all;
}

static void cursor_devices(struct qoo_cursor *cursor, bool *mouse,
		bool *keyboard) {
	*mouse = *keyboard = false;
	struct qoo_device *device;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor != cursor || device->synthetic) {
			continue;
		}
		if (device->kind == QOO_DEVICE_POINTER) {
			*mouse = true;
		} else {
			*keyboard = true;
		}
	}
}

/* Is some pointer on this item? Then it is drawn a little lighter. */
static bool panel_hot_at(struct qoo_panel *panel, struct qoo_output *output,
		enum panel_item_kind kind, uint32_t id) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &panel->server->cursors, link) {
		if (cursor->hover_output == output && !panel->view &&
				(cursor->own ? cursor : NULL) == panel->own &&
				cursor->hover_kind == (int)kind && cursor->hover_id == id) {
			return true;
		}
	}
	return false;
}

static bool panel_hot(struct qoo_panel *panel, enum panel_item_kind kind, uint32_t id) {
	return panel_hot_at(panel, panel->output, kind, id);
}

/* The button of a desktop: in its own colour, with what it is called and who is on it.
 * With `kind` it is the one before the list of all, in which `d` can be none of them (-1); or
 * that of the desktops that others have, with no `output` for somebody who is on none of
 * those. Returns how wide it is. */
static int draw_place(cairo_t *cr, struct qoo_panel *panel, struct qoo_output *output, int d,
		enum panel_item_kind kind, int x, int most, double ty) {
	struct qoo_server *server = panel->server;
	int h = panel->box.height, by = PANEL_INSET, bh = h - 2 * by, tw = 0;
	bool listed = kind == PANEL_DESKTOPS || kind == PANEL_HOMES;
	bool current = output && output == panel->output && d == panel_desktop(panel);
	bool home = home_button(output, d);
	uint32_t id = output && d >= 0 ? (uint32_t)d + 1 : 0;
	bool hot = panel_hot_at(panel, output ? output : panel->output, kind, id);
	char label[160] = "";
	int full = output ? desktop_button(panel, output, d, listed, most, label, sizeof(label), &tw) :
		PANEL_HOMES_W;
	int sign = infinite_sign(panel, output, d) ? PANEL_INFINITE_W : 0, house = home ? PANEL_HOUSE_W : 0;
	if (!most) { // Only the house or the count fits beside the arrow.
		full = PANEL_TOUCH_W;
		sign = 0;
	}
	int dw = full - (listed ? 16 : 0);
	uint32_t tint = output && d >= 0 ? output->desktop_color[d] : 0;
	bool occupied = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		occupied = occupied || (d >= 0 && !toplevel->widget && output &&
			toplevel->output == output && toplevel->desktop == d &&
			(!panel->own || qoo_may(panel->own, toplevel, QOO_BOX)));
	}
	qoo_rounded_rect(cr, x, by, full, bh, 7);
	if (tint) {
		/* Its own colour: strong while it is the one showing. */
		cairo_set_source_rgba(cr, ((tint >> 16) & 0xff) / 255.0,
			((tint >> 8) & 0xff) / 255.0, (tint & 0xff) / 255.0,
			(current ? 0.62 : 0.22) + (hot ? 0.10 : 0));
		cairo_fill(cr);
	} else if (current || hot || d < 0) {
		cairo_set_source_rgba(cr, 1, 1, 1, current ? (hot ? 0.22 : 0.16) : 0.08);
		cairo_fill(cr);
	}
	cairo_new_path(cr);
	if (listed) {
		draw_more(cr, x + full - 12, h / 2.0);
	}
	const float *color = current || occupied || tint || home ? color_text : color_dim;
	if (house) {
		cairo_set_source_rgba(cr, color[0], color[1], color[2], current || hot ? 1 : 0.75);
		draw_house(cr, x + 8, h / 2.0 - 6, current);
	} else if (!output) { // (more than one house)
		cairo_set_source_rgba(cr, color[0], color[1], color[2], hot ? 1 : 0.9);
		draw_house(cr, x + 6, h / 2.0 - 3, false);
		draw_house(cr, x + 13, h / 2.0 - 9, false);
	}
	if (sign) {
		cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, current ? 0.85 : 0.50);
		draw_infinite(cr, x + dw - sign - 1.5 + 5, h / 2.0);
	}
	if (most || d < 0) {
		int room = dw - sign - house - 8;
		if (tw > room) tw = room;
		int text = x + house + (dw - house - sign - tw) / 2;
		qoo_text_name(cr, PANEL_FONT, label, text, ty - 1, room, color);
	}
	/* Who is on it: a dot each, in their colours; and a ring in the colour of one
	 * somebody is pointing at in the panel. */
	int dots = 0;
	struct qoo_cursor *on;
	wl_list_for_each(on, &server->cursors, link) {
		struct qoo_output *at = NULL;
		if (!output || qoo_cursor_desktop(on, &at) != d || at != output) {
			continue;
		}
		if (dots < 4) {
			cairo_arc(cr, x + full - 4.5 - dots * 5, by + 4.5, 1.9, 0, 6.2832);
			cairo_set_source_rgba(cr, on->color[0], on->color[1], on->color[2], 1.0);
			cairo_fill(cr);
			dots++;
		}
		if (on->located) {
			qoo_rounded_rect(cr, x + 0.75, by + 0.75, full - 1.5, bh - 1.5, 7);
			cairo_set_source_rgba(cr, on->color[0], on->color[1], on->color[2], 1.0);
			cairo_set_line_width(cr, 1.5);
			cairo_stroke(cr);
		}
	}
	if (occupied) {
		cairo_arc(cr, x + house + (dw - house - sign) / 2.0, by + bh - 4.5, 1.6, 0, 6.2832);
		cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, current ? 0.95 : 0.60);
		cairo_fill(cr);
	}
	struct panel_item *item = panel_add_item(panel, kind, id, x, 0, full, h);
	item->output = output ? output : panel->output;
	return full;
}

static void underline(cairo_t *cr, struct qoo_cursor *cursor, double x, int bottom, double width) {
	qoo_rounded_rect(cr, x + 1, bottom - 3, width - 2, 3, 1.5);
	cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1], cursor->color[2], 1.0);
	cairo_fill(cr);
}

/* The button of the list of windows, in their colour if they are in one of those. */
static void list_button(cairo_t *cr, struct qoo_panel *panel, bool in, int x, int width) {
	int h = panel->box.height;
	qoo_rounded_rect(cr, x, PANEL_INSET, width, h - 2 * PANEL_INSET, 7);
	bool hot = panel_hot(panel, PANEL_WINDOWS, 0);
	if (in) {
		const float *color = panel->own->color;
		cairo_set_source_rgba(cr, color[0], color[1], color[2], hot ? 0.34 : 0.24);
	} else {
		cairo_set_source_rgba(cr, 1, 1, 1, hot ? 0.14 : 0.065);
	}
	cairo_fill(cr);
	draw_more(cr, x + width - 11, h / 2.0);
	panel_add_item(panel, PANEL_WINDOWS, 0, x, 0, width, h);
}

static void count_windows(struct qoo_panel *panel, int n, int *width) {
	snprintf(panel->says, sizeof(panel->says), n == 1 ? "%d window" : "%d windows", n);
	qoo_text_size(PANEL_FONT, panel->says, 0, width, NULL);
}

/* What that button needs on a narrow screen to say "3 windows", or the beginning of the title
 * of a single one that they are in. */
static int list_width(struct qoo_panel *panel, struct qoo_toplevel *in, int n) {
	int tw;
	if (in && n == 1) {
		qoo_text_size(PANEL_FONT, qoo_toplevel_title(in), PANEL_TITLE_LEAST, &tw, NULL);
		return PANEL_LIST_ICON + tw + PANEL_LIST_MORE;
	}
	count_windows(panel, n, &tw);
	return tw + PANEL_LIST_TEXT;
}

/* On a narrow screen: the list, and the menu of the window they are in. */
static void windows_narrow(cairo_t *cr, struct qoo_panel *panel,
		struct qoo_toplevel *in, int n, int x, int right, double ty) {
	int h = panel->box.height, by = PANEL_INSET, bh = h - 2 * by;
	if (in && qoo_may_use(panel->own, in)) {
		right -= PANEL_MENU_W;
		qoo_rounded_rect(cr, right, by, PANEL_MENU_W, bh, 7);
		cairo_set_source_rgba(cr, 1, 1, 1, panel_hot(panel, PANEL_MENU, in->id) ? 0.18 : 0.10);
		cairo_fill(cr);
		cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, 1.0);
		for (int i = -1; i <= 1; i++) {
			cairo_arc(cr, right + PANEL_MENU_W / 2.0 + i * 6, h / 2.0, 1.7, 0, 6.2832);
			cairo_fill(cr);
		}
		panel_add_item(panel, PANEL_MENU, in->id, right, 0, PANEL_MENU_W, h);
		right -= PANEL_GAP;
	}
	if (n == 0) {
		return;
	}
	int width = right - x < PANEL_WINDOW_MAX ? right - x : PANEL_WINDOW_MAX, tw;
	if (in && n == 1) {
		int room = width - PANEL_LIST_ICON - PANEL_LIST_MORE;
		panel->names = in->id;
		list_button(cr, panel, true, right - width, width);
		qoo_window_icon(cr, in, right - width + 6, h / 2.0 - 9, 18);
		if (room > 16) { // (or there is only room for the icon)
			qoo_text_name(cr, PANEL_FONT, qoo_toplevel_title(in), right - width + PANEL_LIST_ICON, ty,
				room, color_text);
		}
		return;
	}
	count_windows(panel, n, &tw);
	int sign = 0;
	if (tw + PANEL_LIST_TEXT > width) {
		snprintf(panel->says, sizeof(panel->says), "%d", n);
		qoo_text_size(PANEL_FONT, panel->says, 0, &tw, NULL);
		sign = tw + PANEL_LIST_TEXT + 18 <= width ? 18 : 0;
	}
	if (!in) { // (no wider than what it says)
		width = sign + tw + PANEL_LIST_TEXT;
		if (width < PANEL_LIST_W) width = PANEL_LIST_W;
	}
	x = right - width;
	list_button(cr, panel, in, x, width);
	x += (width - 16 - sign - tw) / 2;
	if (sign) draw_windows(cr, x, h / 2.0 - 5.5);
	qoo_text_draw(cr, PANEL_FONT, panel->says, x + sign, ty, 0, color_text);
}

/* Whose notifications the bell of this bar counts: theirs on a screen of somebody's own,
 * and on a monitor those of everybody who is at the monitors. (An agent reads its own, and
 * goes by no bell.) Returns how many people have new ones, `all` how many those are. */
static int bell_for(struct qoo_panel *panel, struct qoo_cursor **who, int most, int *all,
		bool *quiet) {
	int people = 0, there = 0, hushed = 0;
	struct qoo_cursor *cursor;
	*all = 0;
	wl_list_for_each(cursor, &panel->server->cursors, link) {
		if (panel->own ? cursor != panel->own : panel->view || cursor->own || cursor->guest ||
				cursor->who->agent || qoo_lent(cursor)) {
			continue;
		}
		int n = qoo_notices_new(cursor);
		there++;
		hushed += cursor->who->quiet;
		*all += n;
		if (n && people < most) who[people] = cursor;
		people += n > 0;
	}
	*quiet = there && hushed == there;
	return people < most ? people : most;
}

/* What is under a sign, and where it is pressed. */
static void sign_ground(cairo_t *cr, struct qoo_panel *panel, enum panel_item_kind kind, int x,
		int w) {
	if (panel_hot(panel, kind, 0)) {
		qoo_rounded_rect(cr, x, PANEL_INSET, w, panel->box.height - 2 * PANEL_INSET, 7);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
		cairo_fill(cr);
	}
	panel_add_item(panel, kind, 0, x, 0, w, panel->box.height);
}

/* A bell, and what is new: how many in the colour of who they are for, or a dot for each
 * of several people. With a line through it for who does not want to be disturbed. */
static void draw_bell(cairo_t *cr, struct qoo_panel *panel, int x) {
	struct qoo_cursor *who[4];
	int all;
	bool quiet;
	int people = bell_for(panel, who, 4, &all, &quiet);
	double cx = x + 13, cy = panel->box.height / 2.0 + 0.5;
	bool lit = people || panel_hot(panel, PANEL_BELL, 0);
	cairo_save(cr);
	cairo_push_group(cr);
	cairo_set_source_rgba(cr, color_text[0], color_text[1], color_text[2], quiet ? 0.55 :
		lit ? 0.95 : 0.70);
	cairo_set_line_width(cr, 1.3);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_new_path(cr);
	cairo_move_to(cr, cx - 5.6, cy + 3);
	cairo_curve_to(cr, cx - 4, cy + 1.4, cx - 4.1, cy, cx - 4.1, cy - 1.8);
	cairo_curve_to(cr, cx - 4.1, cy - 4.4, cx - 2.3, cy - 6, cx, cy - 6);
	cairo_curve_to(cr, cx + 2.3, cy - 6, cx + 4.1, cy - 4.4, cx + 4.1, cy - 1.8);
	cairo_curve_to(cr, cx + 4.1, cy, cx + 4, cy + 1.4, cx + 5.6, cy + 3);
	cairo_close_path(cr);
	cairo_stroke(cr);
	cairo_arc(cr, cx, cy + 4.6, 1.7, 0, M_PI);
	cairo_fill(cr);
	if (quiet) {
		cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
		for (int cut = 1; cut >= 0; cut--) { // (with some room about it)
			cairo_move_to(cr, cx - 5.5, cy - 5.5);
			cairo_line_to(cr, cx + 5.5, cy + 5.5);
			cairo_set_operator(cr, cut ? CAIRO_OPERATOR_DEST_OUT : CAIRO_OPERATOR_OVER);
			cairo_set_line_width(cr, cut ? 4 : 1.4);
			cairo_stroke(cr);
		}
	}
	cairo_pop_group_to_source(cr);
	cairo_paint(cr);
	cairo_restore(cr);
	if (people == 1) {
		char count[12];
		int tw, th;
		snprintf(count, sizeof(count), "%d", all);
		qoo_text_size("Sans Bold 7", count, 0, &tw, &th);
		int w = tw + 7 < 13 ? 13 : tw + 7;
		double left = x + PANEL_SIGN_W - w, top = (panel->box.height - QOO_PANEL_HEIGHT) / 2.0 + 4;
		qoo_rounded_rect(cr, left, top, w, 13, 6.5);
		cairo_set_source_rgb(cr, who[0]->color[0], who[0]->color[1], who[0]->color[2]);
		cairo_fill(cr);
		qoo_text_draw(cr, "Sans Bold 7", count, left + (w - tw) / 2.0, top + (13 - th) / 2.0, 0,
			(const float[]){0.06f, 0.07f, 0.09f, 1});
	}
	for (int i = 0; i < people && people > 1; i++) {
		cairo_new_path(cr);
		cairo_arc(cr, x + PANEL_SIGN_W - 5 - i * 6, 8, 2.6, 0, 2 * M_PI);
		cairo_set_source_rgb(cr, who[i]->color[0], who[i]->color[1], who[i]->color[2]);
		cairo_fill(cr);
	}
}

/* What is running: a beat. */
static void draw_running(cairo_t *cr, struct qoo_panel *panel, int x) {
	double cx = x + PANEL_SIGN_W / 2.0, cy = panel->box.height / 2.0;
	cairo_save(cr);
	cairo_new_path(cr);
	cairo_move_to(cr, cx - 7.5, cy + 1);
	cairo_line_to(cr, cx - 4, cy + 1);
	cairo_line_to(cr, cx - 1.6, cy - 5);
	cairo_line_to(cr, cx + 1.8, cy + 5);
	cairo_line_to(cr, cx + 4, cy + 1);
	cairo_line_to(cr, cx + 7.5, cy + 1);
	cairo_set_source_rgba(cr, color_text[0], color_text[1], color_text[2],
		panel_hot(panel, PANEL_RUNNING, 0) ? 0.95 : 0.70);
	cairo_set_line_width(cr, 1.4);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_stroke(cr);
	cairo_restore(cr);
}

/* A loudspeaker, and by what comes out of it how loud it is. */
static void draw_sound(cairo_t *cr, struct qoo_panel *panel, int x) {
	int level = 0;
	bool muted = false;
	qoo_sound_now(&level, &muted);
	const float color[4] = {color_text[0], color_text[1], color_text[2],
		panel_hot(panel, PANEL_SOUND, 0) ? 0.95f : muted ? 0.55f : 0.70f};
	qoo_draw_speaker(cr, x + (PANEL_SIGN_W - 18) / 2.0, panel->box.height / 2.0 - 9, 18, level,
		muted, color);
}

/* (On the monitors, for all who hear it; and on the screen of an admin's own.) */
static bool sound_there(struct qoo_panel *panel) {
	int level;
	bool muted;
	return (panel->own ? qoo_sound_may(panel->own) : !panel->view) &&
		qoo_sound_now(&level, &muted);
}

/* As full as it is, and red when that is little. */
static void draw_battery(cairo_t *cr, struct qoo_panel *panel, int x) {
	double left = x + 6, top = panel->box.height / 2.0 - 4.5;
	bool low = battery <= 10 && !charging;
	char level[8];
	cairo_save(cr);
	cairo_set_source_rgba(cr, color_text[0], color_text[1], color_text[2], 0.70);
	cairo_set_line_width(cr, 1.1);
	qoo_rounded_rect(cr, left + 0.5, top, 15, 9, 2.2);
	cairo_stroke(cr);
	cairo_rectangle(cr, left + 16.6, top + 3, 1.6, 3);
	cairo_fill(cr);
	if (low) {
		cairo_set_source_rgb(cr, 0.95, 0.42, 0.40);
	} else if (charging) {
		cairo_set_source_rgb(cr, 0.45, 0.80, 0.52);
	}
	double full = 11.4 * battery / 100;
	cairo_rectangle(cr, left + 2.3, top + 1.8, full < 2.4 ? 2.4 : full, 5.4);
	cairo_fill(cr);
	cairo_restore(cr);
	snprintf(level, sizeof(level), "%d%%", battery);
	int tw, th;
	qoo_text_size("Sans 8", level, 0, &tw, &th);
	qoo_text_draw(cr, "Sans 8", level, left + 22, (panel->box.height - th) / 2.0, 0, color_text);
}

/* (The machine is where the monitors are. Who looks from elsewhere has their own.) */
static bool battery_there(struct qoo_panel *panel) {
	return battery >= 0 && !panel->own && !panel->view;
}

/* Whose keyboard it is about: theirs, on a screen of somebody's own, and on a monitor the
 * last one that somebody there typed on. */
static struct qoo_device *layout_of(struct qoo_panel *panel, bool *differ) {
	*differ = false;
	struct qoo_device *kb = panel->view ? NULL : panel->own ? qoo_layout_keyboard(panel->own) :
		qoo_layout_here(panel->server, differ);
	return kb && kb->layouts.n > 1 ? kb : NULL;
}

static bool layout_there(struct qoo_panel *panel) {
	bool differ;
	return layout_of(panel, &differ) != NULL;
}

/* On a key, as on a Mac: "GR". In the colour of whoever types with it, if somebody else
 * beside them does with another. */
static void draw_layout(cairo_t *cr, struct qoo_panel *panel, int x) {
	bool differ;
	struct qoo_device *kb = layout_of(panel, &differ);
	char code[8];
	int tw, th;
	if (!kb) {
		return;
	}
	const float *color = differ && kb->cursor ? kb->cursor->color : color_text;
	double alpha = differ || panel_hot(panel, PANEL_LAYOUT, 0) ? 0.95 : 0.70;
	qoo_layout_brief(&kb->layouts, kb->layout, code, sizeof(code));
	qoo_text_size("Sans Bold 7", code, 0, &tw, &th);
	cairo_save(cr);
	cairo_new_path(cr);
	qoo_rounded_rect(cr, x + 2.5, panel->box.height / 2.0 - 7.5, PANEL_SIGN_W - 5, 15, 3.5);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], alpha);
	cairo_set_line_width(cr, 1.1);
	cairo_stroke(cr);
	cairo_restore(cr);
	qoo_text_draw(cr, "Sans Bold 7", code, x + (PANEL_SIGN_W - tw) / 2.0,
		(panel->box.height - th) / 2.0, 0, (const float[]){color[0], color[1], color[2], 0.95f});
}

/*
 * The signs: small things before the clock that say how something is, and open what there is
 * to say about it. They are listed from the clock inwards, which is also what matters most:
 *
 *   (people)  layout  battery  speaker  running  bell  clock
 *
 * One more is one more line here, with a kind of its own (enum panel_item_kind and kinds[]),
 * what it says to who rests on it (tip_text, panel_point) and what a click does
 * (qoo_panel_click). Its width is the same whatever it says, as nothing in the bar moves
 * by itself. Where the bar is less wide than `least` a sign is not there, and what it opens
 * is in the bar's own menu and in the list of desktops (build_panel_menu,
 * build_desktop_list). A narrow bar, as on a phone, has only the first of them, and that if
 * there is room.
 */
static const struct sign {
	enum panel_item_kind kind;
	int width, least;
	void (*draw)(cairo_t *cr, struct qoo_panel *panel, int x);
	bool (*there)(struct qoo_panel *panel); // NULL: always
} signs[] = {
	{PANEL_BELL, PANEL_SIGN_W, 0, draw_bell, NULL},
	{PANEL_RUNNING, PANEL_SIGN_W, PANEL_SIGNS, draw_running, NULL},
	{PANEL_SOUND, PANEL_SIGN_W, PANEL_SIGNS, draw_sound, sound_there},
	{PANEL_BATTERY, PANEL_BATTERY_W, PANEL_SIGNS, draw_battery, battery_there},
	{PANEL_LAYOUT, PANEL_SIGN_W, PANEL_SIGNS, draw_layout, layout_there},
};

static bool sign_there(struct qoo_panel *panel, const struct sign *sign) {
	return panel->box.width >= sign->least && (!sign->there || sign->there(panel));
}

/* (`cursor` NULL: on a screen that others read too.) */
static const char *zoom_key(struct qoo_server *server, struct qoo_cursor *cursor) {
	static char key[24];
	snprintf(key, sizeof(key), "%s+0", qoo_chord_mod(server, cursor));
	return key;
}

/* The percentage keeps its place. Where there is room, say what the key does
 * beside it. Reserve the same width either way so zooming never moves a window button. */
static int draw_zoom(cairo_t *cr, struct qoo_panel *panel, struct panel_item *item,
		int spare, double ty) {
	double how = panel->own ? qoo_own_zoom(panel->own) :
		panel->output->planes[panel->output->desktop].zoom;
	const char *key = zoom_key(panel->server, panel->own);
	int x = item->box.x - panel->box.x, by = PANEL_INSET, bh = panel->box.height - 2 * by;
	int extra = 0, kw = 0, tw;
	if (spare > 0) {
		int fit, reset;
		qoo_text_size(PANEL_FONT, "Fit all", 0, &fit, NULL);
		qoo_text_size(PANEL_FONT, "Reset", 0, &reset, NULL);
		qoo_text_size(PANEL_FONT, key, 0, &kw, NULL);
		int need = (fit > reset ? fit : reset) + 10 + kw + 10;
		if (spare >= need) extra = need;
	}
	item->box.width += extra;
	qoo_rounded_rect(cr, x, by, item->box.width, bh, 7);
	cairo_set_source_rgba(cr, 1, 1, 1, panel_hot(panel, PANEL_ZOOM, 0) ? 0.12 : 0.05);
	cairo_fill(cr);
	char zoom[16];
	snprintf(zoom, sizeof(zoom), "%.0f%%", how * 100);
	qoo_text_size(PANEL_FONT, zoom, 0, &tw, NULL);
	qoo_text_draw(cr, PANEL_FONT, zoom, x + (PANEL_ZOOM_W - 2 - tw) / 2.0, ty - 1, 0,
		how == 1 ? color_dim : color_text);
	if (extra) {
		qoo_text_draw(cr, PANEL_FONT, how == 1 ? "Fit all" : "Reset",
			x + PANEL_ZOOM_W - 2, ty - 1, 0, color_text);
		qoo_text_draw(cr, PANEL_FONT, key, x + item->box.width - kw - 10, ty - 1, 0, color_dim);
	}
	return extra;
}

/* Is there an admin at the monitors, for whom there are desktops of others? */
static bool homes_for_admins(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (qoo_visit_may(cursor)) {
			return qoo_homes_for(cursor, NULL, 0) > 0;
		}
	}
	return false;
}

static const char *near_says(uint32_t near) {
	return near ? "Undo fit" : "Fit";
}

static uint64_t with(uint64_t all, uint64_t one) {
	return (all ^ one) * 0x100000001b3u + 1;
}

/* What a bar tells without being asked to: on which desktop each of them is. (No bar is drawn
 * for a pointer that goes to another screen: it tells of that when it is drawn for something
 * else.) */
static uint64_t rest_of(struct qoo_panel *panel) {
	uint64_t rest = 0;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &panel->server->cursors, link) {
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(cursor, &at);
		rest = with(with(with(rest, cursor->serial), at ? at->serial : 0), (uint64_t)on);
	}
	return rest;
}

/* Who is in that window, as its entry in the bar tells it: each of them, and the last who came
 * (`latest`), whose colour it has. 0: nobody. */
static uint64_t who_in(struct qoo_server *server, struct qoo_toplevel *toplevel,
		struct qoo_cursor **latest, int *count) {
	uint64_t who = 0;
	struct qoo_cursor *cursor;
	*latest = NULL;
	*count = 0;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->focus != toplevel) {
			continue;
		}
		who = with(who, cursor->serial);
		++*count;
		if (!*latest || cursor->focus_seq > (*latest)->focus_seq) {
			*latest = cursor;
		}
	}
	return *latest ? with(who, (*latest)->serial) : 0;
}

/* The entry of a window, `bw` wide. Returns who it says is in there. */
static uint64_t window_entry(cairo_t *cr, struct qoo_panel *panel, struct qoo_toplevel *toplevel,
		int x, int bw, double ty) {
	struct qoo_server *server = panel->server;
	struct qoo_cursor *latest, *cursor;
	int h = panel->box.height, by = PANEL_INSET, bh = h - 2 * by, focused;
	uint64_t who = who_in(server, toplevel, &latest, &focused);
	qoo_rounded_rect(cr, x, by, bw, bh, 7);
	if (latest) {
		cairo_set_source_rgba(cr, latest->color[0], latest->color[1],
			latest->color[2], 0.24);
	} else {
		cairo_set_source_rgba(cr, 1, 1, 1,
			toplevel->minimized ? 0.025 : 0.065);
	}
	cairo_fill_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1,
		panel_hot(panel, PANEL_WINDOW, toplevel->id) ? 0.08 : 0);
	cairo_fill(cr);

	bool seen = toplevel->seen_by[0] && bw > 60;
	int mark = toplevel->minimized ? 16 : 0;
	int end = bw - (seen ? 30 : 8);
	int room = end - 30 - mark;
	bool label = room >= 34; // enough for a few letters and the ellipsis
	/* Where the name would not fit, centre the icon and mark together. */
	int icon = label ? 6 : (bw - (seen ? 24 : 0) - 18 - mark) / 2;
	cairo_save(cr);
	if (mark) cairo_push_group(cr);
	qoo_window_icon(cr, toplevel, x + icon, h / 2.0 - 9, 18);
	if (mark) {
		cairo_pop_group_to_source(cr);
		cairo_paint_with_alpha(cr, 0.45);
	}
	cairo_restore(cr);
	if (label) {
		qoo_text_name(cr, PANEL_FONT, qoo_toplevel_title(toplevel), x + 30, ty, room,
			mark ? color_dim : color_text);
	}
	if (mark) {
		draw_minimized(cr, x + (label ? end : icon + 18 + mark) - 6, h / 2.0);
	}
	if (seen) { // somebody else is shown it: an eye
		double ex = x + bw - 16, ey = h / 2.0;
		cairo_new_path(cr);
		cairo_move_to(cr, ex - 8, ey);
		cairo_curve_to(cr, ex - 4, ey - 6, ex + 4, ey - 6, ex + 8, ey);
		cairo_curve_to(cr, ex + 4, ey + 6, ex - 4, ey + 6, ex - 8, ey);
		cairo_close_path(cr);
		cairo_set_source_rgba(cr, color_text[0], color_text[1],
			color_text[2], 0.9);
		cairo_set_line_width(cr, 1.4);
		cairo_stroke(cr);
		cairo_arc(cr, ex, ey, 2.4, 0, 2 * M_PI);
		cairo_fill(cr);
	}

	/* One underline segment per cursor focused here. */
	if (focused > 0) {
		double seg = (bw - 16.0) / focused, sx = x + 8;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (cursor->focus != toplevel) {
				continue;
			}
			underline(cr, cursor, sx, by + bh, seg);
			sx += seg;
		}
	}
	return who;
}

/* The list stands in for the windows that have no entry: the last who came to one of those. */
static struct qoo_cursor *latest_listed(struct qoo_panel *panel, struct qoo_toplevel **windows,
		int from, int n) {
	struct qoo_cursor *latest = NULL, *cursor;
	wl_list_for_each(cursor, &panel->server->cursors, link) {
		if ((panel->own && cursor != panel->own) || !cursor->focus ||
				(latest && latest->focus_seq >= cursor->focus_seq)) {
			continue;
		}
		for (int i = from; i < n; i++) {
			if (cursor->focus == windows[i]) {
				latest = cursor;
				break;
			}
		}
	}
	return latest;
}

/* The button of that list, for all but the first `shown` of them. Returns who it says is in
 * there. */
static uint64_t rest_entry(cairo_t *cr, struct qoo_panel *panel, struct qoo_toplevel **windows,
		int shown, int n, int x, double ty) {
	int tw;
	snprintf(panel->says, sizeof(panel->says), shown && n - shown < 100 ? "+%d" : "%d", n - shown);
	qoo_text_size(PANEL_FONT, panel->says, 0, &tw, NULL);
	list_button(cr, panel, false, x, PANEL_LIST_W);
	qoo_text_draw(cr, PANEL_FONT, panel->says, x + PANEL_LIST_W - 19 - tw, ty, 0, color_text);
	struct qoo_cursor *latest = latest_listed(panel, windows, shown, n);
	if (latest) {
		underline(cr, latest, x + 8, panel->box.height - PANEL_INSET, PANEL_LIST_W - 16);
	}
	return latest ? latest->serial : 0;
}

/* What is under all of it. */
static void bar_ground(cairo_t *cr, int w, int h) {
	cairo_set_source_rgba(cr, 0.075, 0.080, 0.105, 0.95);
	cairo_paint(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
	cairo_rectangle(cr, 0, h - 1, w, 1);
	cairo_fill(cr);
}

static void panel_render(struct qoo_panel *panel) {
	struct qoo_server *server = panel->server;
	if (panel->own) {
		struct qoo_output *at = NULL;
		qoo_cursor_desktop(panel->own, &at);
		panel->output = at;
		if (!at) {
			panel->nitems = 0; // (no screen there is, and so no desktops)
			return;
		}
	}
	panel->desks = panel->own ? qoo_cursor_desks(panel->own) : panel->output;
	struct qoo_output *home = panel->own ? qoo_home_of(panel->own->who) : NULL;
	bool others = panel->own ? (panel->output->home && panel->output != home) ||
		qoo_homes_for(panel->own, NULL, 0) > 0 : !panel->view && homes_for_admins(server);
	int w = panel->box.width, h = panel->box.height;
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(panel->own ? qoo_own_dense(panel->own) : 1, w, h, &buffer);
	if (!cr) {
		return;
	}
	panel->nitems = 0;
	panel->says[0] = '\0';
	panel->names = 0;
	panel->plain = false;
	clock_text(server, panel->clock, sizeof(panel->clock), false);
	panel->rest = rest_of(panel);
	bar_ground(cr, w, h);

	int by = PANEL_INSET, bh = h - 2 * by;
	int th, tw;
	qoo_text_size(PANEL_FONT, "Ag", 0, &tw, &th);
	double ty = panel->ty = (h - th) / 2.0;
	bool narrow = qoo_compact_bar(panel->own, w);
	bool touch = h > QOO_PANEL_HEIGHT;

	struct qoo_toplevel *windows[QOO_LISTED_MAX], *in = NULL;
	int n = panel_windows(panel, windows, QOO_LISTED_MAX, NULL);
	for (int i = 0; i < n && panel->own; i++) {
		in = panel->own->focus == windows[i] ? windows[i] : in;
	}
	/* (A widget they have pressed is in no list, but small like anything else.) */
	struct qoo_toplevel *small = in || !panel->own || !panel->own->focus ||
		!panel->own->focus->widget ? in : panel->own->focus;

	/* Apps button. (In words as well if there is room for that; and it says so if
	 * they may open none here.) */
	bool opens = !panel->own || qoo_may_open(panel->own),
		worded = w >= PANEL_WORDED || n == 0;
	int margin = touch && !worded ? 4 : 6, x = margin;
	const char *apps = opens ? "Apps" : "Apps off";
	qoo_text_size(PANEL_FONT, apps, 0, &tw, NULL);
	int apps_w = button_width(panel, 12 + 12 + (worded ? 7 + tw : 0) + 12);
	int grid = x + (worded ? 12 : (apps_w - 12) / 2);
	qoo_rounded_rect(cr, x, by, apps_w, bh, 7);
	cairo_set_source_rgba(cr, 1, 1, 1, !opens ? 0.04 :
		panel_hot(panel, PANEL_APPS, 0) ? 0.18 : 0.10);
	cairo_fill(cr);
	cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, opens ? 1.0 : 0.35);
	for (int row = 0; row < 3; row++) {
		for (int col = 0; col < 3; col++) {
			cairo_rectangle(cr, grid + col * 4.5, h / 2.0 - 6 + row * 4.5, 3, 3);
		}
	}
	cairo_fill(cr);
	if (worded) {
		qoo_text_draw(cr, PANEL_FONT, apps, x + 12 + 12 + 7, ty, 0,
			opens ? color_text : color_dim);
	}
	panel_add_item(panel, PANEL_APPS, 0, x, 0, apps_w, h);
	x += apps_w + (narrow ? margin : 10);

	/* Every window can be reached from here, at least from a list. The room for
	 * that is kept, and what else there is to say has what is left. */
	int need = n == 0 ? 0 : PANEL_LIST_W + (narrow && in && qoo_may_use(panel->own, in) ?
		PANEL_MENU_W + PANEL_GAP : 0);
	/* (Where the clock would be. On a small screen: a phone has one. And the way back
	 * is there however wide it is, for who has turned their phone.) */
	uint32_t near = panel->own ? qoo_own_near(panel->own) : 0;
	const char *fit = near || (narrow && small && qoo_own_near_can(panel->own, small)) ?
		near_says(near) : NULL;
	struct panel_item *zoom = NULL;
	bool plane = !panel->view && qoo_plane_on(panel->output, panel_desktop(panel));
	bool all_at_once = !panel->own && !narrow; // (the button of the overview)
	int after = (plane ? PANEL_ZOOM_W : 0) + (all_at_once ? 24 + 8 : narrow ? 4 : 8);
	int edge = narrow ? 8 : 14, clock_tw;
	char clock[64];
	qoo_clock_brief(server, clock, sizeof(clock));
	qoo_text_size(PANEL_FONT, clock, 0, &clock_tw, NULL);
	int clock_w = button_width(panel, clock_tw);
	int name_w = PANEL_NAME_W;
	bool listed = narrow, single = narrow, timed = true, count_only = false;
	int titles = need;
	/* So many of the signs, and what they take. (Without the bell, its list is behind the
	 * clock, with a dot.) */
	int nsigns = narrow ? 0 : (int)(sizeof(signs) / sizeof(signs[0])), signs_w = narrow ? 0 : 6;
	for (int i = 0; i < nsigns; i++) {
		signs_w += sign_there(panel, &signs[i]) ? button_width(panel, signs[i].width) : 0;
	}
	if (fit) {
		snprintf(clock, sizeof(clock), "%s", fit);
		qoo_text_size(PANEL_FONT, "Undo fit", 0, &clock_w, NULL); // (as wide, both: it is one spot)
		clock_w = button_width(panel, clock_w + 16);
		edge = 6;
	}
	if (narrow) {
		/* What goes if there is too little room: the bell and the clock (a phone has one of its
		 * own), the end of the desktop's name, the word in "3 windows", and only then the sign
		 * of an infinite desktop and the button that says how large things are on it. A house
		 * says enough by itself. */
		struct qoo_output *at = panel->output;
		int d = panel_desktop(panel);
		bool house = touch && home_button(at, d);
		char label[160];
		int room = w - x - after - need - 2 * edge - clock_w - 2;
		int full = desktop_button(panel, at, d, true, name_w, label, sizeof(label), &tw);
		int has = tw < name_w ? tw : name_w; // (what there is to take from)
		int least = full - has + (has < PANEL_NAME_LEAST ? has : PANEL_NAME_LEAST);
		int bell = button_width(panel, signs[0].width) + (touch ? 0 : 2);
		nsigns = !fit && room - bell >= full ? 1 : 0;
		if (nsigns) {
			room -= bell;
		} else if (room < least && !fit) {
			timed = false;
			room += clock_w + edge;
		}
		if (room < least && infinite_sign(panel, at, d)) {
			panel->plain = true;
			full -= PANEL_INFINITE_W;
			least -= PANEL_INFINITE_W;
		}
		if (house) least = PANEL_TOUCH_W;
		if (room < least && plane) {
			plane = false;
			after -= PANEL_ZOOM_W;
			room += PANEL_ZOOM_W;
		}
		int says = n ? list_width(panel, in, n) - PANEL_LIST_W : 0, spare = room - least;
		if (says > 0 && spare > 0 && (spare >= says || (in && n == 1))) {
			room -= says < spare ? says : spare;
		}
		int left = has - (full - room);
		name_w = room >= full ? name_w : house && left < PANEL_NAME_LEAST ? 0 : left > 8 ? left : 8;
	} else {
		int room = w - x - after - need - 2 * edge - signs_w - clock_w - PANEL_PILL_LEAST - 12;
		/* Keep one tap per desktop while the windows still have room for
		 * their titles. The other pointers have dots on the numbers. */
		int places = room;
		if (touch && n) {
			titles = n * (PANEL_WINDOW_TITLE + PANEL_GAP) - PANEL_GAP;
			places -= (titles > w / 3 ? w / 3 : titles) - need;
		}
		int span = desktops_width(panel, home, others, false);
		listed = span > (places < w / 2 ? places : w / 2);
		if (listed) span = desktops_width(panel, home, others, true);
		/* Even the homes may have to go in the list, as on a phone. */
		single = touch && listed && (home || others) && span > room;

		/* Keep the bar still when a title changes. Budget by window count, giving
		 * up the weekday, the word Desktops and finally the date, in that order. */
		if (!fit && !single) {
			int some = (n < 3 ? n : 3) * (PANEL_WINDOW_MIN + PANEL_GAP);
			if (some < titles) some = titles;
			int space = room + need + clock_w - span - some;
			for (enum clock_detail detail = WITH_WEEKDAY; detail >= WITH_DATE; detail--) {
				char dated[64];
				clock_text(server, dated, sizeof(dated), detail);
				qoo_text_size(PANEL_FONT, dated, 0, &tw, NULL);
				int width = button_width(panel, tw);
				if (width > space && detail == WITH_DATE && touch && n && listed &&
						panel->desks && panel->desks != panel->output) {
					char label[160];
					int len;
					space += desktop_button(panel, panel->desks, -1, true, name_w,
						label, sizeof(label), &len) - PANEL_TOUCH_W;
					count_only = true;
				}
				if (width <= space) {
					snprintf(clock, sizeof(clock), "%s", dated);
					clock_tw = tw;
					clock_w = width;
					break;
				}
				if (!touch || !n) break;
			}
		}
	}

	/* The desktops: the one showing is lit, ones with windows on them are marked with a
	 * dot. On a screen of somebody's own theirs is the first, and those of others are behind
	 * one button at the end. (On a narrow one all are in the list of the one showing.) */
	{
		struct qoo_output *output = panel->output, *desks = panel->desks;
		int on = panel_desktop(panel);
		if (single) {
			x += draw_place(cr, panel, output, on, PANEL_DESKTOPS, x, name_w, ty) + 2;
		}
		for (int d = 0; home && !single && d < (output == home ? home->ndesktops : 1); d++) {
			x += draw_place(cr, panel, home, d, PANEL_HOME, x, name_w, ty) + 2;
		}
		if (home && !single) {
			x += 4; // (they are of another kind)
		}
		if (listed && !single && desks) {
			x += draw_place(cr, panel, desks, desks == output ? on : -1, PANEL_DESKTOPS, x,
				count_only ? 0 : name_w, ty) + 2;
		}
		for (int d = 0; desks && !listed && d < desks->ndesktops; d++) {
			if (panel->own ? qoo_desktop_open_to(desks, d, panel->own) :
					desks->desktop_owner[d] != QOO_VISIT) {
				x += draw_place(cr, panel, desks, d, PANEL_DESKTOP, x, name_w, ty) + 2;
			} // (else it is not for them: nor is what it is called)
		}
		if (others && !single) {
			x += 4;
			bool there = output->home && output != home;
			x += draw_place(cr, panel, there ? output : NULL, 0, PANEL_HOMES, x, name_w, ty) + 2;
			for (int d = 1; there && d < output->ndesktops; d++) {
				x += draw_place(cr, panel, output, d, PANEL_HOME, x, name_w, ty) + 2;
			}
		}
		/* All of them at once: two over one another. */
		bool hot = false;
		if (!all_at_once) {
			x += narrow ? 4 : 8;
			goto zoom;
		}
		hot = panel_hot(panel, PANEL_OVERVIEW, 0);
		bool open = output->overview && !panel->view;
		if (hot || open) {
			qoo_rounded_rect(cr, x, by, 24, bh, 7);
			cairo_set_source_rgba(cr, 1, 1, 1, open ? 0.16 : 0.08);
			cairo_fill(cr);
		}
		double gx = x + 6.5, gy = h / 2.0 - 4.5;
		cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, hot || open ? 0.95 : 0.60);
		cairo_set_line_width(cr, 1.2);
		qoo_rounded_rect(cr, gx, gy + 2.5, 8, 6.5, 1.5);
		cairo_stroke(cr);
		cairo_move_to(cr, gx + 3, gy);
		cairo_line_to(cr, gx + 11, gy);
		cairo_line_to(cr, gx + 11, gy + 6.5);
		cairo_stroke(cr);
		panel_add_item(panel, PANEL_OVERVIEW, 0, x, 0, 24, h);
		x += 24 + 8;
zoom:
		/* Reserve the percentage first. The clock, people and windows get their room
		 * before we decide whether to include the shortcut. */
		if (plane) {
			zoom = panel_add_item(panel, PANEL_ZOOM, 0, x - 4, 0, PANEL_ZOOM_W - 2, h);
			x += PANEL_ZOOM_W;
		}
	}

	/* Right side, laid out from the edge inwards: clock, then cursors. */
	int right = w - edge;
	if (fit) {
		right -= clock_w;
		qoo_rounded_rect(cr, right, by, clock_w, bh, 7);
		bool hot = panel_hot(panel, PANEL_NEAR, near ? near : small->id);
		if (near) {
			const float *color = panel->own->color;
			cairo_set_source_rgba(cr, color[0], color[1], color[2], hot ? 0.44 : 0.34);
		} else {
			cairo_set_source_rgba(cr, 1, 1, 1, hot ? 0.18 : 0.10);
		}
		cairo_fill(cr);
		qoo_text_size(PANEL_FONT, fit, 0, &tw, NULL);
		qoo_text_draw(cr, PANEL_FONT, fit, right + (clock_w - tw) / 2.0, ty, 0, color_text);
		panel_add_item(panel, PANEL_NEAR, near ? near : small->id, right, 0, clock_w, h);
		right -= PANEL_GAP;
	} else if (timed) {
		right -= clock_w;
		qoo_text_draw(cr, PANEL_FONT, clock, right + (clock_w - clock_tw) / 2.0, ty, 0, color_text);
		panel_add_item(panel, PANEL_CLOCK, 0, right, 0, clock_w, h);
		right -= nsigns ? 4 : edge;
	}
	for (int i = 0; i < nsigns; i++) {
		if (!sign_there(panel, &signs[i])) continue;
		int width = button_width(panel, signs[i].width);
		right -= width;
		sign_ground(cr, panel, signs[i].kind, right, width);
		signs[i].draw(cr, panel, right + (width - signs[i].width) / 2);
	}
	if (nsigns) right -= narrow && touch ? 4 : 6;

	struct qoo_cursor *cursor;
	if (narrow) {
		if (zoom) draw_zoom(cr, panel, zoom, 0, ty);
		windows_narrow(cr, panel, in, n, x, right, ty);
		goto done;
	}
	/* Where only the owner may come, it says so: what is done here is an admin's doing. */
	if ((!panel->own || panel->own->visits) && !panel->view && qoo_people_owned(server)) {
		qoo_text_size(PANEL_FONT, "Admin", 0, &tw, NULL);
		int admin_w = 10 + 11 + 6 + tw + 11;
		if (right - admin_w - 6 - PANEL_PILL_LEAST - 12 - need >= x) {
			right -= admin_w;
			qoo_rounded_rect(cr, right, by + 1, admin_w, bh - 2, (bh - 2) / 2.0);
			cairo_set_source_rgba(cr, color_admin[0], color_admin[1], color_admin[2],
				panel_hot(panel, PANEL_ADMIN, 0) ? 0.30 : 0.17);
			cairo_fill(cr);
			cairo_set_source_rgb(cr, color_admin[0], color_admin[1], color_admin[2]);
			qoo_draw_shield(cr, right + 10, h / 2.0 - 6);
			qoo_text_draw(cr, PANEL_FONT, "Admin", right + 27, ty, 0, color_admin);
			panel_add_item(panel, PANEL_ADMIN, 0, right, 0, admin_w, h);
			right -= 6;
		}
	}
	int first = right;
	wl_list_for_each_reverse(cursor, &server->cursors, link) {
		bool mouse, keyboard;
		cursor_devices(cursor, &mouse, &keyboard);
		/* One that is on a desktop that is not showing is drawn faint, with
		 * where it is. */
		char name[96];
		struct qoo_output *at = NULL;
		if (qoo_visit_hides(cursor)) {
			continue; // (they are there as the one who is in that home)
		}
		int on = qoo_cursor_desktop(cursor, &at);
		if (qoo_visit_covers(cursor)) {
			struct qoo_output *home;
			int desktop = qoo_visit_desktop(at, &home);
			if (home && home->home) {
				at = home;
				on = desktop;
			}
		}
		/* (On the panel of a desktop out of sight: the ones on that one.) */
		bool here = panel->view || panel->own ? at == panel->output &&
			on == panel_desktop(panel) : qoo_cursor_here(cursor);
		if (!here && at) {
			char where[64];
			if (at->home && qoo_home_owner(at) == cursor->who) {
				snprintf(where, sizeof(where), "at home"); // (what they call it is theirs)
			} else if (at->home ? !panel->own || !qoo_desktop_open_to(at, on, panel->own) :
					panel->own && !qoo_desktop_open_to(at, on, panel->own)) {
				snprintf(where, sizeof(where), "elsewhere");
			} else {
				qoo_desktop_words(at, on, panel->own, where, sizeof(where), false);
			}
			snprintf(name, sizeof(name), "%s \xc2\xb7 %s", qoo_cursor_called(cursor), where);
		} else {
			snprintf(name, sizeof(name), "%s", qoo_cursor_called(cursor));
		}
		int name_max = here ? 110 : 170;
		qoo_text_size(PANEL_FONT, name, name_max, &tw, NULL);
		int pill_w = button_width(panel, 9 + 9 + 6 + tw + (mouse ? 13 : 0) + (keyboard ? 20 : 0) + 10);
		int over = pill_w - (right - 12 - (right == first ? need : titles) - x);
		if (over > 0 && (right != first || over >= tw || (touch && pill_w - over < PANEL_TOUCH_W))) {
			break; // no room; windows matter more than a long cursor list
		} else if (over > 0) { // (the only one: as much of its name as there is room for)
			name_max = tw - over;
			pill_w -= over;
		}
		int px = right - pill_w;
		qoo_rounded_rect(cr, px, by + 1, pill_w, bh - 2, (bh - 2) / 2.0);
		cairo_set_source_rgba(cr, 1, 1, 1,
			panel_hot(panel, PANEL_CURSOR, cursor->id) ? 0.16 : here ? 0.07 : 0.035);
		cairo_fill(cr);
		struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
		if (grant && !grant->paused) {
			grant = qoo_lent(cursor);
		}
		cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
			cursor->color[2], here ? 1.0 : 0.55);
		if (grant && grant->paused) {
			/* Lent to a program, and stopped for now: a pause sign. */
			cairo_rectangle(cr, px + 9 + 0.5, h / 2.0 - 4.5, 3, 9);
			cairo_rectangle(cr, px + 9 + 5.5, h / 2.0 - 4.5, 3, 9);
			cairo_fill(cr);
		} else {
			cairo_arc(cr, px + 9 + 4.5, h / 2.0, grant ? 3.0 : 4.5, 0, 6.2832);
			cairo_fill(cr);
			if (grant) {
				/* Lent to a program: a ring around its dot. */
				cairo_arc(cr, px + 9 + 4.5, h / 2.0, 5.6, 0, 6.2832);
				cairo_set_line_width(cr, 1.4);
				cairo_stroke(cr);
			}
		}
		double cx = px + 9 + 9 + 6;
		cx += qoo_text_name(cr, PANEL_FONT, name, cx, ty, name_max,
			here ? color_text : color_dim);
		cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, 0.70);
		if (mouse) {
			draw_mouse_glyph(cr, cx + 6, h / 2.0 - 6);
			cx += 13;
		}
		if (keyboard) {
			draw_keyboard_glyph(cr, cx + 6, h / 2.0 - 6);
		}
		panel_add_item(panel, PANEL_CURSOR, cursor->id, px, 0, pill_w, h);
		right = px - 6;
	}
	right -= 6;

	/* Windows fill what is left in the middle. */
	if (zoom) {
		int keep = n * (30 + PANEL_TITLE_LEAST + 8 + PANEL_GAP);
		x += draw_zoom(cr, panel, zoom, right - x - keep, ty);
	}
	int avail = right - x;
	if (n > 0) {
		int gap = PANEL_GAP, shown = n;
		int bw = (avail - (n - 1) * gap) / n;
		if (bw < PANEL_WINDOW_MIN) { // (the others are in a list)
			shown = (avail - PANEL_LIST_W) / (PANEL_WINDOW_MIN + gap);
			shown = shown < 0 ? 0 : shown;
			bw = shown ? (avail - PANEL_LIST_W) / shown - gap : 0;
		}
		if (bw > PANEL_WINDOW_MAX) bw = PANEL_WINDOW_MAX;
		for (int i = 0; i < shown; i++) {
			uint64_t who = window_entry(cr, panel, windows[i], x, bw, ty);
			panel_add_item(panel, PANEL_WINDOW, windows[i]->id, x, 0, bw, h)->who = who;
			x += bw + gap;
		}
		if (shown < n) {
			int list = panel->nitems;
			uint64_t who = rest_entry(cr, panel, windows, shown, n, x, ty);
			if (panel->nitems > list) {
				panel->items[list].who = who;
			}
		}
	}

done:
	/* Where there was no room for the bell: a dot at the clock. Leave all hit boxes
	 * unchanged. When Fit or Undo fit takes the clock's place, mark the list instead. */
	if (!nsigns && panel->own && qoo_notices_new(panel->own)) {
		enum panel_item_kind where = timed && !fit ? PANEL_CLOCK : PANEL_DESKTOPS;
		for (int i = 0; i < panel->nitems; i++) {
			if (panel->items[i].kind == where) {
				struct wlr_box b = panel->items[i].box;
				double dot_x = where == PANEL_DESKTOPS ? b.x + 4.5 : b.x + b.width - 4.5;
				cairo_arc(cr, dot_x, 4.5, 3, 0, 6.2832);
				cairo_set_source_rgb(cr, color_text[0], color_text[1], color_text[2]);
				cairo_fill(cr);
				break;
			}
		}
	}
	/* A short line in the carrier's colour while the choice is pending. */
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_dwell *d = &cursor->dwell;
		if (!d->pending || d->row || panel->view ||
				(cursor->own ? cursor : NULL) != panel->own) continue;
		for (int i = 0; i < panel->nitems; i++) {
			struct panel_item *item = &panel->items[i];
			if ((int)item->kind != d->kind || item->id != d->id || !item->output ||
					item->output->serial != d->screen) continue;
			cairo_set_source_rgb(cr, cursor->color[0], cursor->color[1], cursor->color[2]);
			cairo_rectangle(cr, item->box.x - panel->box.x + 3, h - 3, item->box.width - 6, 3);
			cairo_fill(cr);
		}
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(panel->node, buffer);
	wlr_buffer_drop(buffer);
}

/* Draw it anew, and count it if something to press is elsewhere by that, or is
 * something else. (Not for how it looks: a dot, a colour, a window's title.) */
static void panel_redraw(struct qoo_panel *panel) {
	struct panel_item was[PANEL_MAX_ITEMS];
	int n = panel->nitems;
	memcpy(was, panel->items, (size_t)n * sizeof(was[0]));
	panel_render(panel);
	bool same = n == panel->nitems;
	for (int i = 0; i < n && same; i++) {
		struct panel_item *a = &was[i], *b = &panel->items[i];
		same = a->kind == b->kind && a->id == b->id && a->serial == b->serial && a->output == b->output &&
			wlr_box_equal(&a->box, &b->box);
	}
	if (!same && panel->view) {
		panel->view->bar = ++panel->server->view_arrange; // (never one it had)
	} else if (!same && !panel->own) {
		panel->output->bar++;
	}
}

/* (QOO_CHECK_PICTURES=1.) Is that what it comes to if all of it is drawn? (But for the time, if
 * that has gone on since all of it was.) */
static void entries_check(struct qoo_panel *panel) {
	char clock[sizeof(panel->clock)];
	memcpy(clock, panel->clock, sizeof(clock));
	struct wlr_buffer *buffer = wlr_buffer_lock(panel->node->buffer);
	panel_render(panel);
	if (!strcmp(clock, panel->clock) && !qoo_same_picture(buffer, panel->node->buffer)) {
		wlr_log(WLR_ERROR, "a bar is not what it should be");
		abort();
	}
	wlr_buffer_unlock(buffer);
}

/* Somebody went from one window to another. Nothing is elsewhere in the bar by that, and only
 * the entries of those two look different: they are drawn again, on a copy of what there is,
 * and no more of the screen than that is. False: it takes all of it. */
static bool panel_entries(struct qoo_panel *panel) {
	struct qoo_server *server = panel->server;
	struct wlr_buffer *was = panel->node->buffer, *buffer = NULL;
	struct qoo_cursor *cursor;
	if (!was || qoo_compact_bar(panel->own, panel->box.width) || // (that one says where they are)
			panel->rest != rest_of(panel)) {
		return false;
	}
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->dwell.pending) {
			return false; // (a line lies over what is waited at)
		}
	}
	int shown = 0, n = -1, nitems = panel->nitems;
	struct qoo_toplevel *windows[QOO_LISTED_MAX];
	cairo_t *cr = NULL;
	pixman_region32_t fresh;
	pixman_region32_init(&fresh);
	bool ok = true;
	for (int i = 0; i < nitems && ok; i++) {
		struct panel_item *item = &panel->items[i];
		struct qoo_toplevel *toplevel = NULL;
		uint64_t who = item->who;
		struct qoo_cursor *latest;
		int count;
		if (item->kind == PANEL_WINDOW) {
			shown++;
			toplevel = qoo_toplevel_by_id(server, item->id);
			who = toplevel ? who_in(server, toplevel, &latest, &count) : who;
		} else if (item->kind == PANEL_WINDOWS) { // (it comes after those)
			n = panel_windows(panel, windows, QOO_LISTED_MAX, NULL);
			latest = latest_listed(panel, windows, shown, n);
			who = latest ? latest->serial : 0;
		}
		if (who == item->who) {
			continue;
		}
		cr = cr ? cr : qoo_canvas_over(was, &buffer);
		if (!cr) {
			ok = false;
			break;
		}
		int x = item->box.x - panel->box.x;
		cairo_save(cr);
		qoo_canvas_part(cr, x, item->box.width, &fresh);
		bar_ground(cr, panel->box.width, panel->box.height);
		item->who = item->kind == PANEL_WINDOW ?
			window_entry(cr, panel, toplevel, x, item->box.width, panel->ty) :
			rest_entry(cr, panel, windows, shown, n, x, panel->ty);
		panel->nitems = nitems; // (it is there already)
		cairo_restore(cr);
	}
	if (cr) {
		qoo_canvas_end(cr);
	}
	if (cr && ok) {
		qoo_scene_set_part(panel->node, buffer, &fresh);
		if (qoo_pictures_checked()) {
			entries_check(panel);
		}
	}
	if (buffer) {
		wlr_buffer_drop(buffer);
	}
	pixman_region32_fini(&fresh);
	return ok;
}

static void panel_again(struct qoo_panel *panel, bool all, bool who) {
	if (!panel || wlr_box_empty(&panel->box)) { // (its screen is off)
		return;
	}
	if (all || panel->again || (who && !panel_entries(panel))) {
		panel->again = false;
		panel_redraw(panel);
	}
}

static void tip_follow(struct qoo_cursor *cursor);

static void panel_idle_render(void *data) {
	struct qoo_server *server = data;
	bool all = server->panel_all, who = server->panel_who, named = all || who || server->panel_named;
	server->panel_idle = NULL;
	server->panel_all = server->panel_who = server->panel_named = false;
	if (all || who) {
		qoo_access_sweep(server); // (a window has moved, perhaps, to where it is not theirs)
	}
	if (named) {
		if (server->exiting) qoo_exit_notes(server);
		qoo_foreign_sync(server); // third-party taskbars show the same things
		qoo_overview_update(server);
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		panel_again(output->panel, all, who);
	}
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &server->shadows, link) {
		panel_again(shadow->panel, all, who);
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		panel_again(cursor->panel, all, who);
		if (named) {
			qoo_launcher_follow(cursor); // (a list that is open is of the same things)
		}
	}
	/* (A pointer that rests is on something else, if that has moved; and what the
	 * note about it says is not so any more.) */
	wl_list_for_each(cursor, &server->cursors, link) {
		if (named && (!cursor->guest || cursor->own)) {
			qoo_panel_hover(cursor);
			tip_follow(cursor);
		}
	}
}

static void panel_soon(struct qoo_server *server) {
	if (!server->panel_idle) {
		server->panel_idle =
			wl_event_loop_add_idle(server->loop, panel_idle_render, server);
	}
}

/* Something the panel shows has changed; redraw it once things settle. */
void qoo_panel_update(struct qoo_server *server) {
	server->panel_all = true;
	panel_soon(server);
}

/* Somebody is in another window than before, and that is all. */
void qoo_panel_who(struct qoo_server *server) {
	server->panel_who = true;
	panel_soon(server);
}

/* Only this one is to look different. */
static void panel_touch(struct qoo_panel *panel) {
	if (panel) {
		panel->again = true;
		panel_soon(panel->server);
	}
}

void qoo_panel_notices(struct qoo_cursor *by) {
	if (!by || by->own) {
		if (by) panel_touch(by->panel);
		return;
	}
	struct qoo_output *output;
	wl_list_for_each(output, &by->server->outputs, link) {
		panel_touch(output->panel); // (all of them have the same bell)
	}
}

/* It is louder, or softer: the note at the speaker says so. If it `looks` different too, or
 * has come or gone, the bars that have it are drawn again. */
void qoo_panel_sound(struct qoo_server *server, bool looks) {
	struct qoo_output *output;
	struct qoo_cursor *cursor;
	wl_list_for_each(output, &server->outputs, link) {
		if (looks) panel_touch(output->panel);
	}
	wl_list_for_each(cursor, &server->cursors, link) {
		if (looks) panel_touch(cursor->panel);
		if (cursor->hover_kind == PANEL_SOUND) tip_follow(cursor);
	}
}

/* A window is called something else. (Some programs do that all the time: the bars
 * that do not have it stay as they are. But a desktop that it fills can go by its
 * name, and that is in others too.) */
void qoo_panel_named(struct qoo_toplevel *toplevel) {
	struct qoo_server *server = toplevel->server;
	server->panel_named = true;
	panel_soon(server);
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			if (output->desktop_owner[d] == toplevel->id) {
				server->panel_all = true;
				return;
			}
		}
	}
	wl_list_for_each(output, &server->outputs, link) {
		if (output->panel && panel_has(output->panel, toplevel)) {
			panel_touch(output->panel);
		}
	}
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &server->shadows, link) {
		if (shadow->panel && panel_has(shadow->panel, toplevel)) {
			panel_touch(shadow->panel);
		}
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->panel && panel_has(cursor->panel, toplevel)) {
			panel_touch(cursor->panel);
		}
	}
}

/* ... or now, for whoever goes by what is in it. */
void qoo_panel_flush(struct qoo_server *server) {
	for (int i = 0; server->panel_idle && i < 4; i++) { // (what a pointer is on follows)
		wl_event_source_remove(server->panel_idle);
		panel_idle_render(server);
	}
}

static void dwell_clear(struct qoo_cursor *cursor);

/* What a button of the bars of this screen says is what it was, perhaps, and not
 * what it does: the desktops have other numbers. */
void qoo_bars_changed(struct qoo_output *output) {
	output->bar++;
	/* A number may now name another desktop. Start its wait afresh. */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (cursor->dwell.screen == output->serial) dwell_clear(cursor);
	}
	struct qoo_shadow *view;
	wl_list_for_each(view, &output->server->shadows, link) {
		if (view->output == output) {
			view->bar = ++output->server->view_arrange;
		}
	}
}

/* Screens came or went: give each one a panel across its top edge. */
void qoo_panel_layout(struct qoo_server *server) {
	if (server->panel_height == 0) {
		return;
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_box box;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output, &box);
		if (box.width <= 0 || box.height <= 0) {
			if (output->panel) { // (it is off: another can be where it was)
				output->panel->box = (struct wlr_box){0};
				output->panel->nitems = 0;
				qoo_panel_covered(output);
			}
			continue;
		}
		if (!output->panel) {
			struct qoo_panel *panel = calloc(1, sizeof(*panel));
			panel->server = server;
			panel->output = output;
			panel->node = wlr_scene_buffer_create(server->layer_panel, NULL);
			output->panel = panel;
		}
		output->panel->box =
			(struct wlr_box){box.x, box.y, box.width, server->panel_height};
		qoo_panel_covered(output);
		wlr_scene_node_set_position(&output->panel->node->node, box.x, box.y);
	}
	qoo_panel_update(server);
}

/* The panel steps aside for a full-screen window. */
void qoo_panel_covered(struct qoo_output *output) {
	if (output->panel) {
		wlr_scene_node_set_enabled(&output->panel->node->node, !output->covered &&
			!wlr_box_empty(&output->panel->box));
	}
}

static struct qoo_panel *panel_at(struct qoo_server *server,
		struct qoo_shadow *view, double lx, double ly) {
	if (view) {
		return view->panel && !view->covered &&
			wlr_box_contains_point(&view->panel->box, lx, ly) ? view->panel : NULL;
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->panel && !output->covered && !output->going &&
				wlr_box_contains_point(&output->panel->box, lx, ly)) {
			return output->panel;
		}
	}
	return NULL;
}

/* ---- pointing at things in the panel ------------------------------------- */

static struct panel_item *panel_find(struct qoo_panel *panel, int kind,
		uint32_t id, struct qoo_output *output) {
	for (int i = 0; panel && i < panel->nitems; i++) {
		if ((int)panel->items[i].kind == kind && panel->items[i].id == id &&
				panel->items[i].output == output) {
			return &panel->items[i];
		}
	}
	return NULL;
}

/* The bar what it points at is in. */
static struct qoo_panel *hover_panel(struct qoo_cursor *cursor) {
	return cursor->panel ? cursor->panel :
		cursor->hover_output ? cursor->hover_output->panel : NULL;
}

/* Is what that says not for `cursor`: a window or a desktop that it does not know of? */
static bool names_hidden(struct qoo_cursor *cursor, struct qoo_output *output,
		enum panel_item_kind kind, uint32_t id) {
	struct qoo_server *server = cursor->server;
	if (kind == PANEL_DESKTOP || kind == PANEL_DESKTOPS) {
		return output && id > 0 && id <= (uint32_t)output->ndesktops &&
			!qoo_desktop_named_to(output, (int)id - 1, cursor);
	}
	struct qoo_cursor *about = kind == PANEL_CURSOR ? qoo_cursor_by_id(server, id) : NULL;
	struct qoo_toplevel *toplevel = kind == PANEL_WINDOW ?
		qoo_toplevel_by_id(server, id) : about ? about->focus : NULL;
	return toplevel && !qoo_sees(cursor, toplevel);
}

/* Where a press of somebody's name takes whoever has a screen of their own: to the
 * desktop that they are on. NULL: nowhere. (An admin stops an agent with it.) */
static struct qoo_output *name_goes_to(struct qoo_cursor *cursor, struct qoo_cursor *about,
		int *desktop) {
	struct qoo_output *at = NULL, *here = NULL;
	*desktop = about ? qoo_cursor_desktop(about, &at) : 0;
	bool goes = cursor->own || (at && at->home && qoo_visit_may(cursor)); // (see visit.c)
	return goes && at && about != cursor && !qoo_cursor_program(cursor) &&
		!(qoo_lent(about) && qoo_cursor_admin(cursor)) &&
		qoo_desktop_open_to(at, *desktop, cursor) &&
		(qoo_cursor_desktop(cursor, &here) != *desktop || here != at) ? at : NULL;
}

/* What little they may do with that window, if they may not click in it. */
static const char *only(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	bool move = qoo_may(cursor, toplevel, QOO_MOVE), close = qoo_may(cursor, toplevel, QOO_CLOSE);
	return move && close ? "move and close" : move ? "move" : close ? "close" : "look at";
}

/* The same count in the bar and in the list of desktops. Widgets alone
 * still give somebody a reason to visit. Do not name a grey box. */
int qoo_desktop_count(struct qoo_cursor *by, struct qoo_output *out, int desktop,
		char *text, size_t size) {
	int windows = 0, widgets = 0;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &out->server->toplevels, link) {
		if (!w->mapped || w->output != out || w->desktop != desktop || !qoo_may(by, w, QOO_BOX)) continue;
		if (!w->widget) windows++;
		else if (qoo_sees(by, w)) widgets++;
	}
	if (windows) return snprintf(text, size, windows == 1 ? "%d window" : "%d windows", windows);
	if (widgets) return snprintf(text, size, widgets == 1 ? "%d widget" : "%d widgets", widgets);
	return snprintf(text, size, "No windows");
}

/* What there is to say of a desktop of somebody's own, or of one made there for a
 * full-screen window. */
static void home_text(struct qoo_cursor *cursor, struct qoo_output *home, int d, char *text,
		size_t size) {
	struct qoo_server *server = cursor->server;
	struct qoo_person *owner = qoo_home_owner(home);
	bool own = owner && owner == cursor->who;
	if (d < 0 || d >= home->ndesktops || !qoo_desktop_open_to(home, d, cursor)) {
		return;
	}
	char label[160], whose[160], names[200], here[200] = "";
	struct qoo_cursor *on;
	size_t n = 0;
	wl_list_for_each(on, &server->cursors, link) {
		struct qoo_output *at = NULL;
		if (qoo_cursor_desktop(on, &at) == d && at == home && n < sizeof(here)) {
			n += (size_t)snprintf(here + n, sizeof(here) - n, "%s%s", n ? ", " : "\nHere: ",
				qoo_cursor_called(on));
		}
	}
	qoo_desktop_words(home, d, cursor, label, sizeof(label), true);
	qoo_home_words(home, cursor, whose, sizeof(whose), true);
	n = (size_t)snprintf(text, size, "%s%s%s", label, strcmp(label, whose) ? "\n" : "",
		strcmp(label, whose) ? whose : "");
	char count[32];
	qoo_desktop_count(cursor, home, d, count, sizeof(count));
	if (n < size) {
		n += (size_t)snprintf(text + n, size - n, "\n%s%s%s", count, qoo_desktop_full(home, d) ?
			", full screen" : home->planes[d].on ? ", infinite" : "", here);
	}
	qoo_access_words(server, &home->desktop_access[0], names, sizeof(names));
	if (n < size && owner && (own || qoo_cursor_admin(cursor))) {
		n += (size_t)snprintf(text + n, size - n, qoo_home_shared(home) ? "\nOf the others, %s" : own ?
			"\nOnly you can come here, and admins" : "\nNobody else can come here, but admins", names);
	}
	if (n < size && qoo_home_manage(cursor, home) && !home->desktop_owner[d]) {
		n += (size_t)snprintf(text + n, size - n, "%s", own ?
			"\nRight-click to name it, colour it or share it" : "\nRight-click to change its colour or sharing");
	}
	if (n < size && cursor->visits) {
		snprintf(text + n, size - n, "\nChoose a numbered desktop to use Desktops again");
	}
}

/* What there is to say about the thing a cursor is pointing at. */
static void tip_text(struct qoo_cursor *cursor, char *text, size_t size) {
	struct qoo_toplevel *refused = qoo_toplevel_by_id(cursor->server, cursor->refused);
	struct qoo_server *server = cursor->server;
	struct qoo_output *output = cursor->hover_output;
	size_t n = 0;
	text[0] = '\0';
#define SAY(...) do { \
		if (n + 1 < size) n += (size_t)snprintf(text + n, size - n, __VA_ARGS__); \
		if (n >= size) n = size - 1; \
	} while (0)
	if (cursor->refused) {
		enum qoo_level to = cursor->refused_to;
		if (cursor->refused_handoff && refused && refused->mapped) {
			if (!qoo_cursor_at_machine(cursor)) {
				SAY("Only at the Mac itself\nWith the mouse or the keyboard there");
			} else {
				SAY("This mouse cannot do that\nPress %s, then Return",
					qoo_mac_words(server, cursor) ? "Ctrl+Cmd+U" :
					server->mod == WLR_MODIFIER_ALT ? "Alt+U" : "Super+U");
			}
			return;
		} else if (refused && refused->mapped && to == QOO_USE && qoo_handoff_away(refused) &&
				qoo_may(cursor, refused, QOO_SEE)) {
			SAY("In use on the Mac\nTo have it here again, go to this machine’s window there");
			return;
		}
		if (refused && refused->mapped && to == QOO_USE && !qoo_responds(refused) &&
				qoo_may(cursor, refused, QOO_SEE)) {
			SAY("This app is not responding\n%s", qoo_force_count(cursor, refused) ?
				"Wait, or close it to force it to quit" : "It may just need a moment");
			return;
		} else if (!refused || !refused->mapped || qoo_may(cursor, refused, to)) {
			return;
		} else if (!qoo_may(cursor, refused, QOO_SEE)) {
			SAY("This window is not open to you\nAn admin can let you use it");
		} else if (to == QOO_USE) {
			SAY("You can only %s this window\nAn admin can let you use it", only(cursor, refused));
		} else {
			SAY("You cannot %s this window\nAn admin can let you",
				to == QOO_CLOSE ? "close" : "move");
			return; // (that they type in it, or somewhere else, was not the question)
		}
		/* (On their own screen: on another, somebody else may read it.) */
		if (cursor->glass && cursor->focus && qoo_may_use(cursor, cursor->focus)) {
			SAY("\nWhat you type goes to “%.60s”", qoo_toplevel_title(cursor->focus));
		}
	} else if (cursor->hover_kind == PANEL_APPS && cursor->own && !qoo_may_open(cursor)) {
		SAY("You cannot open apps here\nAn admin can let you");
	} else if (cursor->hover_kind == PANEL_CLOCK) {
		SAY("Recent notifications");
	} else if (cursor->hover_kind == PANEL_BELL) {
		int fresh = qoo_notices_new(cursor);
		if (fresh) {
			SAY("%d new notification%s", fresh, fresh == 1 ? "" : "s");
		} else {
			SAY("Notifications");
		}
		if (cursor->who->quiet) SAY("\nDo not disturb is on");
	} else if (cursor->hover_kind == PANEL_RUNNING) {
		SAY("What is running");
	} else if (cursor->hover_kind == PANEL_BATTERY) {
		SAY("Battery %d%%%s", battery, charging ? ", charging" : "");
	} else if (cursor->hover_kind == PANEL_SOUND) {
		int level;
		bool muted;
		if (!qoo_sound_now(&level, &muted)) return;
		SAY(muted ? "Muted (volume %d%%)" : "Volume %d%%", level);
		if (qoo_sound_may(cursor)) SAY("\nTurn the wheel here to change it");
	} else if (cursor->hover_kind == PANEL_LAYOUT) {
		struct qoo_device *kb = qoo_layout_keyboard(cursor);
		char called[80];
		if (!kb || kb->layouts.n < 2) {
			SAY("What the keyboard here writes");
			return;
		}
		qoo_layout_called(&kb->layouts.all[kb->layout], called, sizeof(called));
		SAY("Your keyboard: %s", called);
		qoo_layout_called(&kb->layouts.all[(kb->layout + 1) % kb->layouts.n], called, sizeof(called));
		SAY("\nNext: %s\nClick or press %s", called, qoo_layout_keys(server, cursor));
	} else if (cursor->hover_kind == PANEL_ADMIN) {
		if (qoo_cursor_admin(cursor)) {
			SAY("This is the admin screen: only you can join it\nClick for all qooers and what they may do");
		} else {
			SAY("This is the admin screen\nClick to see who is here");
		}
	} else if (cursor->hover_kind == PANEL_OVERVIEW) {
		SAY("All desktops\n%s+Up, or three fingers up on a touchpad",
			qoo_chord_desktop(server, cursor));
	} else if (cursor->hover_kind == PANEL_ZOOM && cursor->own) {
		SAY("Click for zoom options or to show all\n%s to %s\nOnly your view changes",
			zoom_key(server, cursor), qoo_own_zoom(cursor) == 1 ? "fit all" : "go back to 100%");
	} else if (cursor->hover_kind == PANEL_ZOOM && output) {
		SAY("%s · Click or press %s\nZoom: %s with the wheel, or with + and -\n"
			"Drag the empty desktop to move about",
			output->planes[output->desktop].zoom == 1 ? "Fit all" : "Back to 100%",
			zoom_key(server, cursor), qoo_chord_mod(server, cursor));
	} else if (cursor->hover_kind == PANEL_CURSOR) {
		struct qoo_cursor *about = qoo_cursor_by_id(server, cursor->hover_id);
		if (!about) {
			return;
		}
		struct qoo_grant *grant = qoo_grant_for_cursor(server, about->id);
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(about, &at);
		enum qoo_level usual = about->who->level & about->who->most;
		bool own = usual == (QOO_SEE | QOO_OPEN);
		char does[96];
		qoo_level_words(usual, "windows", "them", does, sizeof(does));
		if (about->who->admin || own) {
			snprintf(does, sizeof(does), about->who->admin ? "control windows and set permissions" :
				"open apps and work in them");
		}
		char where[40] = "";
		if (at) {
			qoo_desktop_words(at, on, cursor, where, sizeof(where), false);
		}
		SAY("%s%s", qoo_cursor_called(about), about == cursor ? " (you)" : "");
		if (about->own) {
			SAY("\n%s%s", about == cursor ? "Your screen" : "On their own screen",
				grant && grant->paused ? " (paused now)" : "");
			SAY("\nBy default, %s can %s", about == cursor ? "you" : "they", does);
		} else if (grant && grant->guest) {
			SAY("\nA guest, who sees this desktop from elsewhere\nThey may click "
				"and type in the windows you let them use%s",
				grant->paused ? " (paused now)" : "");
		} else if (grant) {
			SAY("\nAn agent, lent to %s\nIt may %s%s", grant->label, grant->view ?
				"look, not touch" : own ?
				"look, and use what it opens" : does, grant->paused ? " (paused now)" : "");
			char says[160];
			if (qoo_grant_doing_words(grant, cursor, says, sizeof(says))) {
				// ("It waits: May I …", "It says: Running …")
				SAY("\nIt %s%s", grant->doing == QOO_DOING_WAIT ? "" : "says: ", says);
			}
		} else if (about != cursor) {
			SAY("\nThey may %s", does);
		}
		if (at) {
			SAY("\nOn %s%s", where, qoo_cursor_here(about) ? "" :
				qoo_cursor_live(about) ? ", out of sight: it carries on there" :
				", which is not showing");
		}
		if (about->focus && !names_hidden(cursor, NULL, PANEL_CURSOR, about->id)) {
			SAY("\nIn %.60s", qoo_toplevel_title(about->focus));
		}
		if (at && qoo_cursor_kept(about, at)) {
			SAY("\nKept to:");
			for (int d = 0; d < at->ndesktops; d++) {
				if (qoo_desktop_open_to(at, d, about) && qoo_desktop_open_to(at, d, cursor)) {
					qoo_desktop_words(at, d, cursor, where, sizeof(where), false);
					SAY(" %s,", where);
				}
			}
			if (n > 0 && text[n - 1] == ',') {
				text[--n] = '\0'; // (the last comma)
			}
		}
		SAY(qoo_lent(about) && !qoo_lent(cursor) && qoo_cursor_admin(cursor) ?
			"\nClick to pause, right-click for more" : name_goes_to(cursor, about, &on) ?
			"\nClick to go there, right-click for more" : "\nClick for more");
	} else if (cursor->hover_kind == PANEL_HOMES && !cursor->hover_id) {
		SAY("Desktops that are somebody’s own\n%s", qoo_cursor_admin(cursor) ?
			"As an admin you can go to each of them" : cursor->own ? "Those that are shared with you" :
			"From here only an admin can go to them");
	} else if ((cursor->hover_kind == PANEL_HOME || cursor->hover_kind == PANEL_HOMES) && output) {
		home_text(cursor, output, (int)cursor->hover_id - 1, text, size);
	} else if (cursor->hover_kind == PANEL_DESKTOP && output) {
		int d = (int)cursor->hover_id - 1;
		if (d < 0 || d >= output->ndesktops) {
			return;
		}
		char label[40];
		qoo_desktop_words(output, d, cursor, label, sizeof(label), true);
		char count[32];
		qoo_desktop_count(cursor, output, d, count, sizeof(count));
		SAY("%s\n%s", label, count);
		SAY("%s", qoo_desktop_full(output, d) ? ", full screen" :
			output->planes[d].on ? ", infinite" : "");
		struct qoo_cursor *on;
		bool first = true;
		wl_list_for_each(on, &server->cursors, link) {
			struct qoo_output *at = NULL;
			if (qoo_cursor_desktop(on, &at) == d && at == output) {
				SAY("%s%s", first ? "\nHere: " : ", ", qoo_cursor_called(on));
				first = false;
			}
		}
		first = true;
		wl_list_for_each(on, &server->cursors, link) {
			if (!qoo_desktop_open_to(output, d, on)) {
				SAY("%s%s", first ? "\nNot for: " : ", ", qoo_cursor_called(on));
				first = false;
			}
		}
		char names[200];
		qoo_access_words(server, qoo_desktop_access(output, d), names, sizeof(names));
		if (names[0]) {
			SAY("\nWhat is on it: %s", names);
		}
		if (qoo_cursor_admin(cursor)) {
			SAY("\nRight-click to rename or colour it, to say who may use it, or to %s",
				output->planes[d].on ? "give it edges again" : "make it infinite");
		} else if (cursor->own && d != qoo_cursor_desktop(cursor, NULL)) {
			SAY("\nClick to go there, on your screen only");
		}
	} else if (cursor->hover_kind == PANEL_WINDOW) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, cursor->hover_id);
		if (!toplevel || !qoo_sees(cursor, toplevel)) {
			return;
		}
		SAY("%.120s", qoo_toplevel_title(toplevel));
		if (!qoo_responds(toplevel)) {
			SAY("\nNot responding");
		}
		if (toplevel->minimized) {
			SAY("\nMinimized");
			if (qoo_may_use(cursor, toplevel) || qoo_may(cursor, toplevel, QOO_MOVE)) {
				SAY(" · Restore with a click");
			}
		}
		if (cursor->own) {
			if (!qoo_may_use(cursor, toplevel)) {
				SAY("\nYou can only %s it. An admin can let you use it", only(cursor, toplevel));
			}
			if (qoo_may_touch(cursor, toplevel)) {
				SAY("\nRight-click for window options");
			}
		}
		if (toplevel->started_by[0]) { // (an app with a title bar of its own says it nowhere)
			SAY("\nStarted by %.60s", toplevel->started_by);
		}
		char names[200];
		struct qoo_access told;
		qoo_window_told(toplevel, &told);
		qoo_access_words(server, &told, names, sizeof(names));
		if (names[0]) {
			names[0] = (char)toupper((unsigned char)names[0]);
			SAY("\n%s", names);
		}
		struct qoo_cursor *in;
		bool first = true;
		wl_list_for_each(in, &server->cursors, link) {
			if (in->focus == toplevel) {
				SAY("%s%s", first ? "\nIn it: " : ", ", qoo_cursor_called(in));
				first = false;
			}
		}
		if (toplevel->seen_by[0]) {
			SAY("\nSeen by %s", toplevel->seen_by);
		}
	}
#undef SAY
}

static void tip_hide(struct qoo_cursor *cursor) {
	if (cursor->tip) {
		wlr_scene_node_destroy(&cursor->tip->node);
		cursor->tip = NULL;
		cursor->tip_gone = qoo_now_msec();
		qoo_mini_destroy(cursor->tip_mini);
		cursor->tip_mini = NULL;
		qoo_cursor_tag(cursor);
	}
}

/* A screen is going, or changes: no notes about what was on it. */
void qoo_panel_tips_drop(struct qoo_output *output) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (cursor->hover_output == output) {
			tip_hide(cursor);
		}
	}
}

void qoo_panel_output_destroy(struct qoo_output *output) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (cursor->dwell.screen == output->serial) dwell_clear(cursor);
		if (cursor->hover_output == output) {
			tip_hide(cursor);
			cursor->hover_output = NULL;
			cursor->hover_kind = -1;
		}
		if (cursor->panel && (cursor->panel->output == output || cursor->panel->desks == output)) {
			cursor->panel->output = cursor->panel->desks = NULL; // (until it is known where they are now)
			cursor->panel->nitems = 0;
		}
	}
	if (!output->panel) {
		return;
	}
	wlr_scene_node_destroy(&output->panel->node->node);
	free(output->panel);
	output->panel = NULL;
}

/* Where this screen's bar, and the notes under it, say what the windows and desktops
 * are called that `cursor` is not to know of. */
void qoo_panel_not_for(struct qoo_cursor *cursor, struct qoo_output *output,
		struct qoo_shadow *view, pixman_region32_t *hidden) {
	if (!view && cursor->server->exiting) qoo_exit_note_private(cursor, hidden);
	struct qoo_panel *panel = view ? view->panel : output->panel;
	for (int i = 0; panel && i < panel->nitems; i++) {
		struct panel_item *item = &panel->items[i];
		/* (Nor is it for them how many messages others have: not even that there are any.) */
		if (item->kind == PANEL_BELL ? !qoo_cursor_admin(cursor) : item->kind != PANEL_CURSOR &&
				names_hidden(cursor, output, item->kind, item->id)) {
			pixman_region32_union_rect(hidden, hidden, item->box.x, item->box.y,
				(unsigned)item->box.width, (unsigned)item->box.height);
		}
	}
	struct qoo_cursor *other;
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (view || !other->tip || other->glass || other->hover_output != output) {
			continue;
		}
		bool hidden_tip = other->hover_kind == PANEL_DESKTOP ?
			!qoo_desktop_count_for(output, (int)other->hover_id - 1, other, cursor) :
			other->hover_kind == PANEL_BELL ? !qoo_cursor_admin(cursor) :
			names_hidden(cursor, output, other->hover_kind, other->hover_id);
		if (!hidden_tip) {
			continue;
		}
		int width = other->tip->dst_width, height = other->tip->dst_height;
		if (other->tip->buffer && width <= 0) {
			width = other->tip->buffer->width;
			height = other->tip->buffer->height;
		}
		if (width > 0 && height > 0) {
			pixman_region32_union_rect(hidden, hidden, other->tip->node.x,
				other->tip->node.y, (unsigned)width, (unsigned)height);
		}
	}
}

/* Is a desktop being shown in small on this screen? */
bool qoo_panel_previews(struct qoo_output *output) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (cursor->tip_mini && !cursor->glass && cursor->hover_output == output) {
			return true;
		}
	}
	return false;
}

#define PREVIEW_W 256
#define PREVIEW_MS 100
#define REFUSED_MS 4000

/* What a note says, what it hangs from and what there is room for, in one number
 * (FNV-1a). */
static uint64_t tip_sum(const char *text, struct panel_item *item,
		struct qoo_panel *panel, int pw, int ph) {
	uint64_t sum = 0xcbf29ce484222325;
	for (; *text; text++) {
		sum = (sum ^ (unsigned char)*text) * 0x100000001b3;
	}
	int at[] = {item ? item->box.x : -1, item ? item->box.y : -1, item ? item->box.width : -1,
		panel ? panel->box.x : -1, panel ? panel->box.width : -1, panel ? panel->box.height : -1, pw, ph};
	for (size_t i = 0; i < sizeof(at) / sizeof(at[0]); i++) {
		sum = (sum ^ (uint32_t)at[i]) * 0x100000001b3;
	}
	return sum;
}

/* The pointer has rested on something: say what it is, under the panel. A
 * desktop is shown as well, as it is now: small, and live. */
static int tip_show(void *data) {
	struct qoo_cursor *cursor = data;
	if (cursor->refused && (int32_t)(qoo_now_msec() - cursor->refused_till) >= 0) {
		cursor->refused = 0;
		tip_hide(cursor);
		return 0;
	}
	struct qoo_server *server = cursor->server;
	struct qoo_output *output = cursor->hover_output;
	struct qoo_panel *panel = hover_panel(cursor);
	struct panel_item *item = output && !cursor->refused ?
		panel_find(panel, cursor->hover_kind, cursor->hover_id, output) : NULL;
	char text[480];
	tip_text(cursor, text, sizeof(text));
	/* (Not for a program with a lent cursor, nor of a desktop that is closed
	 * to whoever is asking.) */
	bool preview = item && (cursor->hover_kind == PANEL_DESKTOP || cursor->hover_kind == PANEL_HOME) &&
		!qoo_cursor_program(cursor) && !wlr_box_empty(&output->box) &&
		qoo_desktop_open_to(output, (int)cursor->hover_id - 1, cursor) &&
		!(cursor->own && qoo_hides_any(cursor));
	int pw = 0, ph = 0;
	if (preview) {
		pw = PREVIEW_W < output->box.width / 2 ? PREVIEW_W : output->box.width / 2;
		ph = (int)round((double)pw * output->box.height / output->box.width);
	}
	uint64_t said = tip_sum(text, item, panel, pw, ph);
	bool there = cursor->tip != NULL;
	if (there && said == cursor->tip_said) {
		if (cursor->tip_mini) {
			qoo_mini_refresh(cursor->tip_mini);
			wl_event_source_timer_update(cursor->tip_timer, PREVIEW_MS);
		}
		return 0;
	}
	tip_hide(cursor);
	cursor->tip_said = said;
	if ((!item && !cursor->refused) || !text[0] || cursor->launcher) {
		return 0;
	}
	const float fg[4] = {0.93f, 0.94f, 0.96f, 1.0f};
	const float bg[4] = {0.10f, 0.11f, 0.14f, 0.97f};
	struct wlr_buffer *buffer;
	int w = 0, h = 0;
	if (preview) {
		int tw, th;
		qoo_text_size("Sans 9", text, pw, &tw, &th);
		w = pw + 16;
		h = 8 + ph + 7 + th + 8;
		cairo_t *cr = qoo_canvas_begin_at(qoo_own_dense(cursor), w, h, &buffer);
		if (!cr) {
			return 0;
		}
		qoo_card(cr, 0, 0, w, h, 7);
		qoo_text_draw(cr, "Sans 9", text, 9, 8 + ph + 7, pw, fg);
		qoo_canvas_end(cr);
	} else {
		double was = qoo_draw_scale();
		qoo_draw_set_scale(fmax(was, qoo_own_dense(cursor)));
		buffer = qoo_draw_text(text, "Sans 9", fg, bg, 340, 10, 7);
		qoo_draw_set_scale(was);
		if (!buffer) {
			return 0;
		}
		qoo_buffer_size(buffer, &w, &h);
	}
	struct wlr_box area;
	int x, y;
	if (item) {
		area = panel->box;
		x = item->box.x + item->box.width / 2 - w / 2;
		y = area.y + area.height + 5;
	} else { // (under the pointer, or over it)
		qoo_cursor_glass_area(cursor, cursor->refused_x, cursor->refused_y, &area);
		x = (int)cursor->refused_x + 14;
		y = (int)cursor->refused_y + 20;
		y = y + h > area.y + area.height - 6 ? (int)cursor->refused_y - h - 10 : y;
		y = y < area.y + 6 ? area.y + 6 : y;
	}
	int right = area.x + area.width - 6;
	x = x + w > right ? right - w : x;
	x = x < area.x + 6 ? area.x + 6 : x;
	struct wlr_scene_tree *on = cursor->glass ? cursor->glass : server->layer_toasts;
	cursor->tip = wlr_scene_buffer_create(on, NULL);
	wlr_scene_node_set_position(&cursor->tip->node, x, y);
	qoo_scene_set_buffer(cursor->tip, buffer);
	wlr_buffer_drop(buffer);
	qoo_lift(cursor->tip, QOO_SHADE_LOW, 7, item ? area.y + area.height : area.y);
	if (preview) {
		cursor->tip_mini = qoo_mini_create(on, output, (int)cursor->hover_id - 1, pw);
		qoo_mini_place(cursor->tip_mini, x + 8, y + 8, 1);
		wl_event_source_timer_update(cursor->tip_timer, PREVIEW_MS);
	} else if (item && !cursor->glass && !there) {
		qoo_fade_in(output, cursor->tip);
	}
	qoo_cursor_tag(cursor); // (it would lie across the note)
	return 0;
}

/* They pressed something that they may only look at. Without a word they would wonder;
 * and type, into the window that they were in before. */
static void refused(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		enum qoo_level what, bool handoff) {
	if (!toplevel || qoo_cursor_program(cursor)) {
		return;
	}
	if (!cursor->tip_timer) {
		cursor->tip_timer = wl_event_loop_add_timer(cursor->server->loop, tip_show, cursor);
	}
	uint32_t till = qoo_now_msec() + REFUSED_MS; // (before the timer is set: not after it)
	if (!cursor->tip_timer || wl_event_source_timer_update(cursor->tip_timer, REFUSED_MS) < 0) {
		return; // (it would stay)
	}
	cursor->refused = toplevel->id;
	cursor->refused_to = what;
	cursor->refused_handoff = handoff;
	cursor->refused_till = till;
	qoo_cursor_glass(cursor, &cursor->refused_x, &cursor->refused_y);
	tip_hide(cursor);
	tip_show(cursor);
}

void qoo_panel_refused(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		enum qoo_level what) {
	refused(cursor, toplevel, what, false);
}

/* They pressed "Use on this Mac", and it was not for them to do; or not with that. */
void qoo_panel_refused_handoff(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	refused(cursor, toplevel, QOO_USE, true);
}

/* Something in the panel is not what it was: does the note still say what is so? */
static void tip_follow(struct qoo_cursor *cursor) {
	if (cursor->tip) {
		tip_show(cursor);
	}
}

/* The ring around a qooer somebody is pointing at in the panel. */
static void halo_set(struct qoo_cursor *cursor, bool located) {
	struct qoo_server *server = cursor->server;
	if (located == cursor->located && (cursor->halo || !located)) {
		return;
	}
	cursor->located = located;
	if (located && !cursor->halo) {
		struct wlr_buffer *buffer;
		cairo_t *cr = qoo_canvas_begin(QOO_HALO_SIZE, QOO_HALO_SIZE, &buffer);
		if (!cr) {
			return;
		}
		double c = QOO_HALO_SIZE / 2.0;
		cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
		cairo_set_source_rgba(cr, 0, 0, 0, 0);
		cairo_paint(cr);
		cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
		cairo_arc(cr, c, c, c - 7, 0, 6.2832);
		cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
			cursor->color[2], 0.16);
		cairo_fill_preserve(cr);
		cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
			cursor->color[2], 0.30);
		cairo_set_line_width(cr, 9);
		cairo_stroke_preserve(cr);
		cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
			cursor->color[2], 0.95);
		cairo_set_line_width(cr, 3);
		cairo_stroke(cr);
		qoo_canvas_end(cr);
		cursor->halo = wlr_scene_buffer_create(server->layer_toasts, NULL);
		qoo_scene_set_buffer(cursor->halo, buffer);
		wlr_buffer_drop(buffer);
		struct qoo_shadow *view = qoo_cursor_view(cursor);
		wlr_scene_node_set_position(&cursor->halo->node,
			(int)cursor->wlr_cursor->x - QOO_HALO_SIZE / 2 + (view ? view->dx : 0),
			(int)cursor->wlr_cursor->y - QOO_HALO_SIZE / 2 + (view ? view->dy : 0));
	} else if (!located && cursor->halo) {
		wlr_scene_node_destroy(&cursor->halo->node); // (its colour may change)
		cursor->halo = NULL;
	}
	if (cursor->halo) {
		wlr_scene_node_set_enabled(&cursor->halo->node, cursor->shown);
	}
}

/* A ring for every qooer some other one is pointing at in the panel. Are they others
 * than before? (The bars have a ring as well, at the desktop that one is on.) */
static bool halos_update(struct qoo_server *server) {
	struct qoo_cursor *target, *pointing;
	bool others = false;
	wl_list_for_each(target, &server->cursors, link) {
		bool located = false;
		wl_list_for_each(pointing, &server->cursors, link) {
			located = located || (pointing != target &&
				pointing->hover_kind == PANEL_CURSOR &&
				pointing->hover_id == target->id);
		}
		others = others || located != target->located;
		halo_set(target, located);
	}
	return others;
}

/* The one a pointer is on, by what was noted of that. */
static struct qoo_panel *panel_under(struct qoo_cursor *cursor) {
	return !cursor->hover_output ? NULL :
		cursor->own ? cursor->panel : cursor->hover_output->panel;
}

/* Remember a choice, never a pointer into a bar or list being rebuilt.
 * Even on expiry look again at the current layout and permissions. */
#define DWELL_MS 500
static void panel_point(struct qoo_cursor *cursor, bool expired);

static int dwell_done(void *data) {
	struct qoo_cursor *cursor = data;
	qoo_panel_flush(cursor->server);
	if (cursor->dwell.pending) panel_point(cursor, true);
	return 0;
}

static void dwell_clear(struct qoo_cursor *cursor) {
	struct qoo_dwell *d = &cursor->dwell;
	if (d->pending) {
		wl_event_source_timer_update(d->timer, 0);
		panel_touch(panel_under(cursor));
	}
	*d = (struct qoo_dwell){.timer = d->timer};
}

void qoo_panel_drag_end(struct qoo_cursor *cursor) {
	dwell_clear(cursor);
	if (cursor->launcher && cursor->launcher->drag_list) qoo_launcher_close(cursor);
}

static void drag_hover(struct qoo_cursor *cursor, struct qoo_output *output,
		int kind, uint32_t id, double x, double y, bool expired) {
	struct qoo_server *server = cursor->server;
	struct qoo_dwell *d = &cursor->dwell;
	struct qoo_launcher *list = cursor->launcher;
	bool row = false;
	if (cursor->mode != QOO_MODE_PASSTHROUGH ||
			qoo_overview_at(cursor) || (list && !list->drag_list)) {
		if (d->kind) dwell_clear(cursor);
		return;
	}
	/* The ordinary tooltip may have started before the drag did. */
	if (cursor->hover_kind >= 0 && !d->kind && cursor->tip_timer) {
		wl_event_source_timer_update(cursor->tip_timer, 0);
		tip_hide(cursor);
	}
	/* A notification or layer surface can cover the choice while we wait. */
	struct qoo_hit hit = {0};
	if (list || output) qoo_cursor_hit_there(cursor, x, y, &hit);
	if (hit.part != QOO_HIT_PANEL) output = NULL;
	if (list && !output) {
		/* Leave room to cross the gap between the button and its list. */
		if (y >= list->y && (x < list->x || x >= list->x + list->width ||
				y >= list->y + list->height)) {
			qoo_launcher_close(cursor);
		} else if (hit.part == QOO_HIT_LAUNCHER && hit.launcher_owner == cursor) {
			uint32_t window = 0;
			int desktop = -1;
			output = qoo_sheet_drag_at(list, x, y, &window, &desktop);
			row = true;
			kind = window ? PANEL_WINDOW : output && output->home ? PANEL_HOME : PANEL_DESKTOP;
			id = window ? window : (uint32_t)(desktop + 1);
		}
	}
	struct qoo_toplevel *w = NULL;
	if (output && kind == PANEL_WINDOW) {
		w = qoo_toplevel_by_id(server, id);
		if (!w || !w->mapped || w->output != output || !qoo_toplevel_with(w, cursor) ||
				qoo_cursor_kept_from(cursor, w)) output = NULL;
	} else if (output && (kind == PANEL_DESKTOP || kind == PANEL_HOME)) {
		int to = (int)id - 1;
		struct qoo_output *at = NULL;
		if (to < 0 || to >= output->ndesktops || !qoo_desktop_open_to(output, to, cursor) ||
				(!row && to == qoo_cursor_desktop(cursor, &at) && at == output)) output = NULL;
	} else if (kind != PANEL_WINDOWS && kind != PANEL_DESKTOPS) {
		output = NULL;
	}
	if (!output) {
		dwell_clear(cursor);
		return;
	}
	uint32_t now = qoo_now_msec();
	if (d->screen != output->serial || d->kind != kind || d->id != id || d->row != row) {
		dwell_clear(cursor);
		if (!d->timer) d->timer = wl_event_loop_add_timer(server->loop, dwell_done, cursor);
		if (!d->timer) return;
		*d = (struct qoo_dwell){.timer = d->timer, .screen = output->serial,
			.kind = kind, .id = id, .row = row, .since = now, .pending = true};
		wl_event_source_timer_update(d->timer, DWELL_MS);
		panel_touch(cursor->own ? cursor->panel : output->panel);
		return;
	}
	if (!expired || !d->pending) return;
	uint32_t elapsed = now - d->since;
	if (elapsed < DWELL_MS) {
		wl_event_source_timer_update(d->timer, (int)(DWELL_MS - elapsed));
		return;
	}
	d->pending = false; // once, even if bringing it forward redraws the bar
	struct qoo_panel *panel = cursor->own ? cursor->panel : output->panel;
	panel_touch(panel);
	if (cursor->launcher) qoo_launcher_close(cursor);
	if (kind == PANEL_WINDOW) {
		qoo_cursor_set_focus(cursor, w); // restore and raise, never minimize
	} else if (kind == PANEL_DESKTOP || kind == PANEL_HOME) {
		qoo_desktop_go(output, (int)id - 1, cursor, false);
	} else {
		struct panel_item *item = panel_find(panel, kind, id, output);
		if (!item) return;
		qoo_menu_list(cursor, kind == PANEL_WINDOWS ? output : panel->desks, kind == PANEL_WINDOWS ?
			QOO_LIST_WINDOWS : QOO_LIST_DESKTOPS, item->box.x, item->box.y + item->box.height + 4);
		if (cursor->launcher) cursor->launcher->drag_list = true;
	}
	qoo_cursor_update_pointer(cursor, now);
}

void qoo_panel_hover(struct qoo_cursor *cursor) {
	panel_point(cursor, false);
}

/* A pointer has moved: what in the panel is it on now? */
static void panel_point(struct qoo_cursor *cursor, bool expired) {
	struct qoo_server *server = cursor->server;
	double lx, ly;
	qoo_cursor_glass(cursor, &lx, &ly);
	int kind = -1;
	uint32_t id = 0;
	struct qoo_panel *panel = NULL;
	struct qoo_output *output = NULL;
	if (cursor->mode != QOO_MODE_PASSTHROUGH || server->locked) {
		// (it has something in its hand)
	} else if (cursor->own) {
		struct qoo_hit hit;
		qoo_own_hit(cursor, &hit);
		panel = hit.part == QOO_HIT_PANEL ? cursor->panel : NULL;
	} else if (cursor->shown && !cursor->in_view && !qoo_visit_at(server, lx, ly) &&
			!qoo_launcher_at(server, NULL, lx, ly)) {
		panel = panel_at(server, NULL, lx, ly);
	}
	for (int i = 0; panel && i < panel->nitems; i++) {
		if (wlr_box_contains_point(&panel->items[i].box, lx, ly)) {
			kind = (int)panel->items[i].kind;
			id = panel->items[i].id;
			output = panel->items[i].output;
			break;
		}
	}
	bool dragging = qoo_drag_in_hand(cursor);
	if (dragging) drag_hover(cursor, output, kind, id, lx, ly, expired);
	else if (cursor->dwell.kind) dwell_clear(cursor);
	if (expired) return;
	if (kind == cursor->hover_kind && id == cursor->hover_id &&
			output == cursor->hover_output) {
		return;
	}
	panel_touch(panel_under(cursor));
	cursor->hover_kind = kind;
	cursor->hover_id = id;
	cursor->hover_output = output;
	panel_touch(panel_under(cursor));
	cursor->refused = 0;
	tip_hide(cursor);
	if (!dragging && (kind == PANEL_APPS || kind == PANEL_CURSOR ||
			kind == PANEL_DESKTOP || kind == PANEL_WINDOW || kind == PANEL_OVERVIEW ||
			kind == PANEL_ZOOM || kind == PANEL_CLOCK || kind == PANEL_ADMIN ||
			kind == PANEL_HOME || kind == PANEL_HOMES || kind == PANEL_BELL ||
			kind == PANEL_RUNNING || kind == PANEL_BATTERY || kind == PANEL_SOUND ||
			kind == PANEL_LAYOUT)) {
		if (!cursor->tip_timer) {
			cursor->tip_timer = wl_event_loop_add_timer(server->loop, tip_show, cursor);
		}
		/* (From one to the next, there is no waiting again.) */
		bool reading = cursor->tip_gone && qoo_now_msec() - cursor->tip_gone < 400;
		if (cursor->tip_timer) {
			wl_event_source_timer_update(cursor->tip_timer, reading ? 50 : 450);
		}
	} else if (cursor->tip_timer) {
		wl_event_source_timer_update(cursor->tip_timer, 0);
	}
	if (halos_update(server)) {
		qoo_panel_update(server);
	}
}

void qoo_panel_cursor_gone(struct qoo_cursor *cursor) {
	if (cursor->dwell.timer) {
		wl_event_source_remove(cursor->dwell.timer);
		cursor->dwell = (struct qoo_dwell){0};
	}
	cursor->refused = 0;
	tip_hide(cursor);
	cursor->hover_kind = -1; // (whoever it was pointing at loses the ring)
	cursor->hover_output = NULL;
	halos_update(cursor->server);
	if (cursor->tip_timer) {
		wl_event_source_remove(cursor->tip_timer);
		cursor->tip_timer = NULL;
	}
	if (cursor->halo) {
		wlr_scene_node_destroy(&cursor->halo->node);
		cursor->halo = NULL;
	}
}

/* For the control socket and tests: what each pointer is on, and whether
 * a ring is round it. */
void qoo_panel_tips(struct qoo_server *server, FILE *out) {
	fputs("{\"ok\":true,\"cursors\":[", out);
	struct qoo_cursor *cursor;
	bool first = true;
	wl_list_for_each(cursor, &server->cursors, link) {
		char text[480];
		tip_text(cursor, text, sizeof(text));
		fprintf(out, "%s{\"id\":%u,\"on\":", first ? "" : ",", cursor->id);
		first = false;
		if (cursor->hover_kind >= 0) {
			fprintf(out, "{\"kind\":\"%s\",\"id\":%u}", kinds[cursor->hover_kind],
				cursor->hover_id);
		} else {
			fputs("null", out);
		}
		fputs(",\"text\":", out);
		qoo_json_string(out, text);
		fprintf(out, ",\"showing\":%s,\"ring\":%s}", cursor->tip ? "true" : "false",
			cursor->halo && cursor->located ? "true" : "false");
	}
	fputs("]}", out);
}

bool qoo_panel_contains(struct qoo_server *server, struct qoo_shadow *view,
		double lx, double ly) {
	return panel_at(server, view, lx, ly) != NULL;
}

/* A desktop kept going out of sight has the panel it would have on its
 * screen, drawn with it. */
void qoo_panel_view_layout(struct qoo_shadow *shadow) {
	struct qoo_server *server = shadow->server;
	if (server->panel_height == 0) {
		return;
	}
	if (!shadow->panel) {
		struct qoo_panel *panel = calloc(1, sizeof(*panel));
		panel->server = server;
		panel->output = shadow->output;
		panel->view = shadow;
		panel->node = wlr_scene_buffer_create(server->layer_panel, NULL);
		shadow->panel = panel;
	}
	struct wlr_box *box = &shadow->output->box;
	shadow->panel->box =
		(struct wlr_box){box->x, box->y, box->width, server->panel_height};
	wlr_scene_node_set_position(&shadow->panel->node->node, box->x + shadow->dx,
		box->y + shadow->dy);
	wlr_scene_node_set_enabled(&shadow->panel->node->node, !shadow->covered);
	qoo_panel_update(server);
}

void qoo_panel_view_destroy(struct qoo_shadow *shadow) {
	if (shadow->panel) {
		wlr_scene_node_destroy(&shadow->panel->node->node);
		free(shadow->panel);
		shadow->panel = NULL;
	}
}

/* The bar of a screen of somebody's own: across the top of their picture. */
void qoo_panel_own(struct qoo_cursor *cursor, struct wlr_scene_tree *parent, int width) {
	struct qoo_server *server = cursor->server;
	int height = qoo_own_bar(cursor);
	if (height == 0) {
		return;
	}
	if (!cursor->panel) {
		cursor->panel = calloc(1, sizeof(*cursor->panel));
		cursor->panel->server = server;
		cursor->panel->own = cursor;
		cursor->panel->node = wlr_scene_buffer_create(parent, NULL);
	}
	cursor->panel->box = (struct wlr_box){0, 0, width, height};
	qoo_panel_update(server);
}

void qoo_panel_own_end(struct qoo_cursor *cursor) {
	qoo_panel_cursor_gone(cursor); // (the note about something in it)
	if (cursor->panel) {
		wlr_scene_node_destroy(&cursor->panel->node->node);
		free(cursor->panel);
		cursor->panel = NULL;
	}
}

/* Where a window's button is, if it has one there is room for. */
bool qoo_panel_button_box(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	struct qoo_output *output = toplevel->output;
	struct panel_item *item = output && !output->covered ?
		panel_find(output->panel, PANEL_WINDOW, toplevel->id, output) : NULL;
	if (item) {
		*box = item->box;
	}
	return item != NULL;
}

static bool panel_is_frontmost(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		if (qoo_toplevel_visible(other) && other->output == toplevel->output &&
				qoo_toplevel_view(other) == qoo_toplevel_view(toplevel)) {
			return other == toplevel;
		}
	}
	return false;
}

void qoo_panel_click(struct qoo_cursor *cursor, uint32_t button, double lx,
		double ly) {
	struct qoo_server *server = cursor->server;
	struct qoo_panel *panel = cursor->own ? cursor->panel :
		panel_at(server, qoo_cursor_view(cursor), lx, ly);
	if (!panel || !panel->output) {
		return;
	}
	for (int i = 0; i < panel->nitems; i++) {
		struct panel_item *item = &panel->items[i];
		if (!wlr_box_contains_point(&item->box, lx, ly)) {
			continue;
		}
		if (item->kind == PANEL_APPS && button == BTN_LEFT) {
			if (cursor->own && !qoo_may_open(cursor)) {
				tip_show(cursor); // (why not, and at once)
			} else {
				qoo_launcher_toggle(cursor);
			}
		} else if (item->kind == PANEL_LAYOUT) { // (theirs, whoever it speaks of)
			tip_hide(cursor);
			if (button == BTN_RIGHT || !qoo_layout_next(cursor)) {
				qoo_settings_open(cursor, "input");
			}
			return;
		} else if (item->kind == PANEL_RUNNING || item->kind == PANEL_BATTERY) {
			tip_hide(cursor);
			qoo_menu_running(cursor, item->box.x, item->box.y + item->box.height + 4);
			return;
		} else if (item->kind == PANEL_SOUND) {
			tip_hide(cursor);
			qoo_menu_sound(cursor, item->box.x, item->box.y + item->box.height + 4);
			return;
		} else if ((item->kind == PANEL_CLOCK && button == BTN_LEFT) || item->kind == PANEL_BELL) {
			tip_hide(cursor);
			qoo_menu_notices(cursor, item->box.x, item->box.y + item->box.height + 4);
			return;
		} else if (item->kind == PANEL_WINDOWS || (item->kind == PANEL_DESKTOPS &&
				button != BTN_RIGHT)) {
			qoo_menu_list(cursor, item->kind == PANEL_WINDOWS ? panel->output : panel->desks,
				item->kind == PANEL_WINDOWS ? QOO_LIST_WINDOWS : QOO_LIST_DESKTOPS, item->box.x,
				item->box.y + item->box.height + 4);
			return;
		} else if (item->kind == PANEL_HOMES && (button != BTN_RIGHT || !item->id)) {
			tip_hide(cursor);
			qoo_menu_list(cursor, NULL, QOO_LIST_HOMES, item->box.x, item->box.y + item->box.height + 4);
			return;
		} else if (item->kind == PANEL_DESKTOPS || ((item->kind == PANEL_DESKTOP ||
				item->kind == PANEL_HOME || item->kind == PANEL_HOMES) && button == BTN_RIGHT)) {
			tip_hide(cursor);
			if (item->output && item->id > 0) {
				qoo_menu_desktop(cursor, item->output, (int)item->id - 1);
			}
			return;
		} else if (item->kind == PANEL_CURSOR && button == BTN_RIGHT) {
			struct qoo_cursor *about = qoo_cursor_by_id(server, item->id);
			if (about) {
				qoo_menu_qooer(cursor, about->who);
			}
			return;
		} else if (item->kind == PANEL_MENU ||
				(item->kind == PANEL_WINDOW && button == BTN_RIGHT)) {
			struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, item->id);
			if (toplevel && qoo_may_touch(cursor, toplevel)) {
				qoo_menu_window(cursor, toplevel);
			} else if (toplevel) {
				tip_show(cursor);
			}
			return;
		} else if (item->kind == PANEL_NEAR) {
			qoo_own_near_set(cursor, qoo_own_near(cursor) ? NULL :
				qoo_toplevel_by_id(server, item->id));
			return;
		} else if (item->kind == PANEL_CURSOR) {
			/* A cursor lent to a program: click its pill to stop it and to
			 * let it carry on, middle-click to end the loan. (Not something
			 * a program can do with a lent cursor, for itself or another. A
			 * person whose own cursor is lent, with their mouse, can.) */
			struct qoo_cursor *about = qoo_cursor_by_id(server, item->id);
			struct qoo_grant *grant = qoo_lent(about);
			int on;
			struct qoo_output *at = name_goes_to(cursor, about, &on);
			if (at && button == BTN_LEFT) {
				tip_hide(cursor);
				qoo_desktop_go(at, on, cursor, false);
				return;
			}
			if (about && !grant && button == BTN_LEFT) {
				qoo_menu_qooer(cursor, about->who); // (there is nothing else to do with it)
				return;
			}
			if (!grant || !qoo_cursor_admin(cursor) ||
					(qoo_lent(cursor) && server->ipc_current)) {
				break;
			}
			if (button == BTN_LEFT) {
				qoo_grant_set_paused(server, grant, !grant->paused);
			} else if (button == BTN_MIDDLE) {
				qoo_grant_end_by(cursor, grant);
			}
			return; // (the panel has been redrawn; its items are new)
		} else if (item->kind == PANEL_ADMIN) {
			tip_hide(cursor);
			qoo_qooers_open(cursor, NULL, 0);
			return;
		} else if (item->kind == PANEL_OVERVIEW) {
			if (button == BTN_LEFT && !qoo_cursor_roams(cursor)) {
				qoo_overview_toggle(cursor);
			}
			return; // (and so have they here)
		} else if (item->kind == PANEL_ZOOM) {
			if (cursor->own && button == BTN_LEFT) {
				qoo_menu_zoom(cursor, panel->output, item->box.x,
					item->box.y + item->box.height + 4);
			} else if (button == BTN_LEFT) {
				qoo_plane_toggle(cursor, false);
			} else if (button == BTN_RIGHT) {
				qoo_menu_desktop(cursor, panel->output, panel_desktop(panel));
			}
			return;
		} else if ((item->kind == PANEL_DESKTOP || item->kind == PANEL_HOME) && button == BTN_LEFT) {
			tip_hide(cursor);
			if (item->output) {
				qoo_desktop_go(item->output, (int)item->id - 1, cursor, false);
			}
		} else if (item->kind == PANEL_WINDOW) {
			struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, item->id);
			if (!toplevel || !qoo_may_touch(cursor, toplevel)) {
				tip_show(cursor);
				return;
			}
			bool own = qoo_may(cursor, toplevel, QOO_MOVE), use = qoo_may_use(cursor, toplevel);
			if (button == BTN_MIDDLE) {
				if (qoo_may(cursor, toplevel, QOO_CLOSE)) {
					qoo_toplevel_close(toplevel, cursor);
				} else {
					qoo_panel_refused(cursor, toplevel, QOO_CLOSE);
				}
			} else if (button != BTN_LEFT) {
				return;
			} else if ((cursor->focus == toplevel || !use) && panel_is_frontmost(toplevel)) {
				/* Clicking the button of the window I am already in, and
				 * can see, tucks it away, unless someone else is working
				 * in it too. */
				if (qoo_toplevel_focus_count(toplevel) == (use ? 1 : 0) && own) {
					qoo_toplevel_set_minimized(toplevel, true);
				}
			} else {
				qoo_cursor_set_focus(cursor, toplevel); // restores and raises
				if (!use) {
					qoo_plane_reveal(cursor, toplevel);
				}
			}
		}
		return;
	}
	if (button == BTN_RIGHT) {
		qoo_menu_panel(cursor, panel->desks ? panel->desks : panel->output); // (the empty part of the bar)
	}
}

/* The wheel over the speaker: louder or softer, and how loud that is. True: it was there. */
bool qoo_panel_scroll(struct qoo_cursor *cursor, double delta) {
	if (cursor->hover_kind != PANEL_SOUND || cursor->launcher) {
		return false;
	}
	/* (A click of a wheel is 15, a touchpad says a great many small amounts, and 0 when the
	 * fingers lift. As over a launcher: qoo_cursor_axis.) */
	if (delta == 0 || (delta > 0) != (cursor->scrolled > 0)) {
		cursor->scrolled = 0;
	}
	cursor->scrolled += delta;
	int steps = (int)fmax(-20, fmin(20, cursor->scrolled / 15));
	cursor->scrolled -= steps * 15.0;
	if (steps && qoo_sound_step(cursor, -steps)) {
		tip_show(cursor);
	}
	return true;
}

static void write_level(FILE *out) {
	int level = 0;
	bool muted = false;
	qoo_sound_now(&level, &muted);
	fprintf(out, ",\"level\":%d,\"muted\":%s", level, muted ? "true" : "false");
}

/* What its bell says. */
static void write_new(FILE *out, struct qoo_panel *panel) {
	struct qoo_cursor *who[1];
	int all;
	bool quiet;
	bell_for(panel, who, 1, &all, &quiet);
	fprintf(out, ",\"new\":%d,\"quiet\":%s", all, quiet ? "true" : "false");
}

/* And the button of the list of windows. (A program is not told of how many there are that it
 * may not see.) */
static void write_windows(FILE *out, struct qoo_panel *panel) {
	struct qoo_toplevel *named = panel->names ? qoo_toplevel_by_id(panel->server, panel->names) : NULL;
	fputs(",\"says\":", out);
	qoo_json_string(out, named ? qoo_toplevel_title(named) : panel->says);
}

static void write_layout(FILE *out, struct qoo_panel *panel) {
	bool differ;
	struct qoo_device *kb = layout_of(panel, &differ);
	char code[8] = "";
	if (kb) qoo_layout_brief(&kb->layouts, kb->layout, code, sizeof(code));
	fprintf(out, ",\"says\":\"%s\",\"differ\":%s", code, differ ? "true" : "false");
}

/* For the control socket and tests: of the screens, or the one of their own that
 * somebody has. */
void qoo_panel_describe(struct qoo_server *server, struct qoo_cursor *own, FILE *out) {
	if (own) {
		struct qoo_panel *panel = own->panel;
		fprintf(out, "{\"ok\":true,\"height\":%d,\"items\":[", qoo_own_bar(own));
		for (int i = 0; panel && i < panel->nitems; i++) {
			struct panel_item *item = &panel->items[i];
			fprintf(out, "%s{\"kind\":\"%s\",\"id\":%u,\"x\":%d,\"y\":%d,"
				"\"width\":%d,\"height\":%d", i ? "," : "", kinds[item->kind],
				item->id, item->box.x, item->box.y, item->box.width, item->box.height);
			if (item->kind == PANEL_NEAR) {
				fprintf(out, ",\"says\":\"%s\"", near_says(qoo_own_near(own)));
			}
			if (item->kind == PANEL_WINDOWS) write_windows(out, panel);
			if (item->id && item->output && item->output->home && (item->kind == PANEL_HOME ||
					item->kind == PANEL_HOMES || item->kind == PANEL_DESKTOPS)) {
				struct qoo_person *owner = qoo_home_owner(item->output);
				fprintf(out, ",\"person\":%u", owner ? owner->id : 0);
			} else if (item->kind == PANEL_BELL) {
				write_new(out, panel);
			} else if (item->kind == PANEL_SOUND) {
				write_level(out);
			} else if (item->kind == PANEL_LAYOUT) {
				write_layout(out, panel);
			}
			fputc('}', out);
		}
		fputs("]}", out);
		return;
	}
	fprintf(out, "{\"ok\":true,\"height\":%d,\"items\":[", server->panel_height);
	struct qoo_output *output;
	bool first = true;
	wl_list_for_each(output, &server->outputs, link) {
		struct qoo_panel *panel = output->panel;
		/* (A program on a desktop out of sight is told of that one's.) */
		struct qoo_shadow *view = server->ipc_cursor &&
			qoo_cursor_output(server->ipc_cursor) == output ?
			qoo_cursor_view(server->ipc_cursor) : NULL;
		if (view) {
			panel = view->covered ? NULL : view->panel;
		} else if (!qoo_desktop_open_to(output, output->desktop, server->ipc_cursor)) {
			continue; // (what is showing there is not this share's to see)
		}
		for (int i = 0; panel && (view || !output->covered) &&
				(!server->ipc_fence || output == server->ipc_fence) && i < panel->nitems; i++) {
			struct panel_item *item = &panel->items[i];
			struct qoo_toplevel *window = item->kind == PANEL_WINDOW ?
				qoo_toplevel_by_id(server, item->id) : NULL;
			if (window && !qoo_may(server->ipc_cursor, window, QOO_BOX)) {
				continue; // (it is not there for this one)
			}
			fprintf(out, "%s{\"kind\":\"%s\",\"id\":%u,\"x\":%d,\"y\":%d,"
				"\"width\":%d,\"height\":%d,\"output\":\"%s\"", first ? "" : ",",
				kinds[item->kind], item->id, item->box.x, item->box.y,
				item->box.width, item->box.height, output->wlr_output->name);
			if (item->kind == PANEL_BELL && !server->ipc_cursor) write_new(out, panel);
			if (item->kind == PANEL_WINDOWS && !server->ipc_cursor) write_windows(out, panel);
			if (item->kind == PANEL_SOUND) write_level(out);
			if (item->kind == PANEL_LAYOUT) write_layout(out, panel);
			fputc('}', out);
			first = false;
		}
	}
	fputs("]}", out);
}

static int clock_tick(void *data) {
	struct qoo_server *server = data;
	battery = qoo_battery(&charging);
	qoo_panel_update(server);
	struct timespec now;
	clock_gettime(CLOCK_REALTIME, &now);
	wl_event_source_timer_update(server->clock_timer, // just after the minute
		60050 - (int)(now.tv_sec % 60 * 1000 + now.tv_nsec / 1000000));
	return 0;
}

void qoo_panel_init(struct qoo_server *server) {
	const char *setting = getenv("QOO_PANEL");
	if (setting && (!strcmp(setting, "off") || !strcmp(setting, "0"))) {
		server->panel_height = 0;
		return;
	}
	server->panel_height = QOO_PANEL_HEIGHT;
	server->clock_timer = wl_event_loop_add_timer(server->loop, clock_tick, server);
	clock_tick(server);
}
