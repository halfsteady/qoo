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
#define PROMPT_WIDTH 360
#define SETTINGS_W 820
#define SETTINGS_H 640
#define SIDEBAR_W 164
#define PAD 8
#define TITLE_H 34
#define ITEM_H 32
#define FIELD_H 38
#define SNAP_H 44
#define SNAP_CELL_W 30
#define SNAP_CELL_H 22
#define TAIL_W 76
#define FONT "Sans 11"
#define FONT_SMALL "Sans 10"
#define FONT_HEAD "Sans Bold 11"
#define FONT_TITLE "Sans Bold 13"

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.60f, 0.63f, 0.69f, 1.0f};
static const float faint_color[4] = {0.42f, 0.45f, 0.50f, 1.0f};
static const float danger_color[4] = {1.00f, 0.50f, 0.47f, 1.0f};

enum sheet_kind { SHEET_MENU, SHEET_PROMPT, SHEET_SETTINGS };
enum menu_kind { MENU_DESKTOP, MENU_WINDOW, MENU_QOOER, MENU_PANEL, MENU_QUIT };
enum page {
	PAGE_GENERAL, PAGE_LOOK, PAGE_DESKTOPS, PAGE_WINDOWS, PAGE_QOOERS,
	PAGE_AGENTS, PAGE_ABOUT, PAGE_COUNT,
};
static const char *const page_names[PAGE_COUNT] = {"General", "Appearance",
	"Desktops", "Windows", "Qooers", "Agents", "About"};
static const char *const page_ids[PAGE_COUNT] = {"general", "appearance",
	"desktops", "windows", "qooers", "agents", "about"};

enum row_kind { ROW_HEADER, ROW_TEXT, ROW_SEP, ROW_ITEM, ROW_FIELD, ROW_SNAP };

enum action {
	ACT_NONE,
	ACT_DESK_GO, ACT_DESK_RENAME, ACT_DESK_NAME_SET, ACT_DESK_ADD,
	ACT_DESK_REMOVE, ACT_DESK_COLOR, ACT_DESK_INFINITE, ACT_DESK_ALL_INFINITE,
	ACT_DESK_FIT, ACT_DESK_LET,
	ACT_WIN_MAX, ACT_WIN_FULL, ACT_WIN_TILE, ACT_WIN_TOP, ACT_WIN_STICKY,
	ACT_WIN_MIN, ACT_WIN_CLOSE, ACT_WIN_LET, ACT_WIN_SEND_DESK, ACT_WIN_SEND_SCREEN,
	ACT_WIN_SEEN, ACT_SEEN_REST, ACT_SEEN_END,
	ACT_Q_RENAME, ACT_Q_NAME_SET, ACT_Q_COLOR, ACT_Q_REMOVE, ACT_Q_PAUSE,
	ACT_Q_SCREEN, ACT_Q_OPEN, ACT_Q_ONLY, ACT_Q_KEEP, ACT_Q_WINDOWS,
	ACT_Q_END, ACT_Q_ADD,
	ACT_OPEN_SETTINGS, ACT_OPEN_AGENTS, ACT_LOCK, ACT_LAUNCHER, ACT_QUIT,
	ACT_SET_MOD, ACT_SET_LOCK, ACT_SET_FULLSCREEN, ACT_SET_KEY, ACT_SET_FLAG,
	ACT_SET_TO, ACT_SET_BACKDROP, ACT_SET_PICTURE,
	ACT_AGENT_SCREEN,
	ACT_INSTALL_URL, ACT_INSTALL_REMOVE, ACT_INSTALL_LEND,
	ACT_INSTALL_TASK, ACT_INSTALL_STOP, ACT_INSTALL_DRAFT, ACT_INSTALL_ADD,
	ACT_INSTALL_FIND, ACT_INSTALL_SUGGEST,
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
	uint32_t a;       // the window or cursor it is about
	int b;            // a desktop, a tile, a page
	char ref[40];     // a screen's name, or a setting's
	int check;        // -1: not a switch
	bool danger, disabled, dirty, stay, swatch;
	bool button;      // drawn as something to press
	float color[3];
	int y, h;         // where it is among the rows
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
	int scroll, content_h;
	int cx, cy, cw, ch; // where the rows go, inside the sheet
	int ax, ay;         // where a menu was asked for
	bool placed;
	uint64_t drawn; // stands for what the rows said when last made
	struct wl_event_source *timer;
	/* What it is about. */
	char output[40];
	int desktop;
	uint32_t window, qooer;
};

/* ---- rows --------------------------------------------------------------- */

static struct sheet_row *row_add(struct qoo_sheet *sheet, enum row_kind kind,
		const char *id, const char *label) {
	static struct sheet_row spare;
	struct sheet_row *row = sheet->nrows < SHEET_MAX_ROWS ?
		&sheet->rows[sheet->nrows++] : &spare;
	memset(row, 0, sizeof(*row));
	row->kind = kind;
	row->check = -1;
	snprintf(row->id, sizeof(row->id), "%s", id ? id : "");
	snprintf(row->label, sizeof(row->label), "%s", label ? label : "");
	return row;
}

static struct sheet_row *add_item(struct qoo_sheet *sheet, const char *id,
		const char *label, int action) {
	struct sheet_row *row = row_add(sheet, ROW_ITEM, id, label);
	row->action = action;
	return row;
}

static struct sheet_row *add_field(struct qoo_sheet *sheet, const char *id,
		const char *label, const char *value, const char *hint, int action) {
	struct sheet_row *row = row_add(sheet, ROW_FIELD, id, label);
	snprintf(row->value, sizeof(row->value), "%s", value ? value : "");
	snprintf(row->hint, sizeof(row->hint), "%s", hint ? hint : "");
	row->action = action;
	return row;
}

static void add_header(struct qoo_sheet *sheet, const char *label) {
	row_add(sheet, ROW_HEADER, "", label);
}

static void add_text(struct qoo_sheet *sheet, const char *label) {
	row_add(sheet, ROW_TEXT, "", label);
}

static void add_sep(struct qoo_sheet *sheet) {
	if (sheet->nrows > 0 && sheet->rows[sheet->nrows - 1].kind != ROW_SEP) {
		row_add(sheet, ROW_SEP, "", "");
	}
}

static bool row_selectable(const struct sheet_row *row) {
	return (row->kind == ROW_ITEM || row->kind == ROW_FIELD ||
		row->kind == ROW_SNAP) && !row->disabled;
}

/* ---- what the rows say --------------------------------------------------- */

static bool is_lent(struct qoo_server *server, struct qoo_cursor *cursor) {
	return qoo_grant_for_cursor(server, cursor->id) != NULL;
}

/* What a row of the window menu does, put as a command, is that something a
 * lent cursor may do? The control socket's own rules decide, so that the
 * menu is no way round them. (Anyone else may do all of it.) */
static bool may_do(struct qoo_server *server, struct qoo_cursor *cursor,
		int action, uint32_t window, int b, const char *ref) {
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
	if (!grant) {
		return true;
	}
	char line[120];
	switch (action) {
	case ACT_WIN_MAX:
	case ACT_WIN_TILE: snprintf(line, sizeof(line), "tile %u", window); break;
	case ACT_WIN_FULL: snprintf(line, sizeof(line), "fullscreen %u", window); break;
	case ACT_WIN_TOP: snprintf(line, sizeof(line), "pin %u top", window); break;
	case ACT_WIN_STICKY: snprintf(line, sizeof(line), "pin %u desktops", window); break;
	case ACT_WIN_MIN: snprintf(line, sizeof(line), "minimize %u", window); break;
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
static bool qooer_removable(struct qoo_server *server, struct qoo_cursor *by,
		struct qoo_cursor *about) {
	return about != by && about->id != 1 && !qoo_cursor_has_devices(about) &&
		!is_lent(server, about) && qoo_cursor_count(server) > 1;
}

static void add_grant_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_grant *grant) {
	char id[48];
	struct qoo_cursor *lent = qoo_cursor_by_id(server, grant->cursor);
	snprintf(id, sizeof(id), "pause-%u", grant->cursor);
	struct sheet_row *row = add_item(sheet, id, "Paused", ACT_Q_PAUSE);
	row->a = grant->cursor;
	row->check = grant->paused;
	row->stay = true;
	if (grant->own_cursor && lent && !grant->guest) {
		snprintf(id, sizeof(id), "screen-%u", grant->cursor);
		row = add_item(sheet, id, "Kept to", ACT_Q_SCREEN);
		row->a = grant->cursor;
		row->stay = true;
		snprintf(row->value, sizeof(row->value), "%s",
			lent->fence ? lent->fence->wlr_output->name : "Any screen");
	}
	if (grant->own_cursor && !grant->view && !grant->guest) {
		snprintf(id, sizeof(id), "windows-%u", grant->cursor);
		row = add_item(sheet, id, "Use every window", ACT_Q_WINDOWS);
		row->a = grant->cursor;
		row->check = grant->all_windows;
		row->stay = true;
		snprintf(row->value, sizeof(row->value), "%s", grant->all_windows ? "" :
			"only what it opens");
	}
	snprintf(id, sizeof(id), "end-%u", grant->cursor);
	row = add_item(sheet, id, grant->guest ? "Show them out" : "End the loan", ACT_Q_END);
	row->a = grant->cursor;
	row->danger = true;
}

/* Which agents may use a window, or (with none) the windows on a desktop:
 * every one, and each that has a cursor now. */
static void add_let_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_toplevel *toplevel, const struct qoo_let *let) {
	int action = toplevel ? ACT_WIN_LET : ACT_DESK_LET;
	add_header(sheet, toplevel ? "Agents that can use it" :
		"Agents in all its windows");
	struct sheet_row *row = add_item(sheet, "let-all", "Every agent", action);
	row->check = let->all;
	row->stay = true;
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
		if (!cursor || !grant->own_cursor || grant->view || grant->guest) {
			continue;
		}
		char id[48];
		snprintf(id, sizeof(id), "let-%u", cursor->id);
		row = add_item(sheet, id, cursor->name, action);
		row->b = (int)cursor->id;
		row->stay = true;
		row->swatch = true;
		memcpy(row->color, cursor->color, sizeof(row->color));
		bool given = false;
		for (int i = 0; i < QOO_MAX_LET; i++) {
			given = given || let->grants[i] == grant->id;
		}
		/* (What it may do for another reason is not taken away here.) */
		enum qoo_may may = toplevel ? qoo_grant_may(grant, toplevel) :
			grant->all_windows ? QOO_MAY_ALL : QOO_MAY_NOT;
		const char *why = may == QOO_MAY_ALL ? "may use every window" :
			may == QOO_MAY_STARTED ? "it opened it" :
			may == QOO_MAY_DESKTOP ? "may use all on this desktop" : "";
		row->check = given || let->all || may != QOO_MAY_NOT;
		row->disabled = !given && row->check;
		snprintf(row->value, sizeof(row->value), "%s", given ? "" : why);
	}
}

static void color_of(struct sheet_row *row, uint32_t rgb) {
	row->swatch = rgb != 0;
	row->color[0] = ((rgb >> 16) & 0xff) / 255.0f;
	row->color[1] = ((rgb >> 8) & 0xff) / 255.0f;
	row->color[2] = (rgb & 0xff) / 255.0f;
}

/* "Main", or "desktop 2". */
static void desktop_called(struct qoo_output *output, int d, char *text,
		size_t size, bool capital) {
	char label[40];
	qoo_desktop_label(output, d, label, sizeof(label));
	if (output->desktop_names[d][0] || output->desktop_owner[d]) {
		snprintf(text, size, "%s", label);
	} else {
		snprintf(text, size, "%s %s", capital ? "Desktop" : "desktop", label);
	}
}

/* Which desktops a qooer can use, in words. */
static void kept_to(struct qoo_cursor *about, struct qoo_output *output,
		char *text, size_t size) {
	if (!output || !qoo_cursor_kept(about, output)) {
		snprintf(text, size, "All of them");
		return;
	}
	size_t n = (size_t)snprintf(text, size, "Only ");
	bool first = true;
	for (int d = 0; d < output->ndesktops && n < size; d++) {
		if (qoo_desktop_open_to(output, d, about)) {
			char name[48];
			desktop_called(output, d, name, sizeof(name), false);
			n += (size_t)snprintf(text + n, size - n, "%s%s", first ? "" : ", ", name);
			first = false;
		}
	}
}

/* The others who look at this desktop, for the menu of a window (what they
 * see of it) or of the desktop itself. */
static void say_seen(struct sheet_row *row, struct qoo_server *server,
		uint32_t audience, uint32_t window) {
	const char *sight = qoo_audience_sight(server, audience, window);
	snprintf(row->value, sizeof(row->value), "%s",
		!strcmp(sight, "hidden") ? "Nothing" :
		!strcmp(sight, "box") ? "A grey box" :
		!strcmp(sight, "use") ? "Can use it" : "All of it");
	row->stay = true;
}

static void add_seen_rows(struct qoo_sheet *sheet, struct qoo_output *output,
		int desktop, uint32_t window) {
	uint32_t audience = 0;
	const char *name;
	bool first = true;
	while (output && qoo_audience_next(output, desktop, &audience, &name)) {
		if (first) {
			add_header(sheet, window ? "What others see of it" : "Others who look at it");
			first = false;
		}
		char id[48], label[96];
		if (!window) {
			/* (All those that nothing was said about, now or later.) */
			snprintf(id, sizeof(id), "seen-rest-%u", audience);
			snprintf(label, sizeof(label), "%s sees by default", name);
			struct sheet_row *rest = add_item(sheet, id, label, ACT_SEEN_REST);
			rest->b = (int)audience;
			say_seen(rest, output->server, audience, 0);
		}
		snprintf(id, sizeof(id), "seen-%u", audience);
		snprintf(label, sizeof(label), window ? "%s" : "End %s's view", name);
		struct sheet_row *row = add_item(sheet, id, label,
			window ? ACT_WIN_SEEN : ACT_SEEN_END);
		row->b = (int)audience;
		if (window) {
			say_seen(row, output->server, audience, window);
		} else {
			row->danger = true;
		}
	}
}

static bool build_desktop_menu(struct qoo_sheet *sheet,
		struct qoo_server *server) {
	struct qoo_output *output = qoo_output_by_name(server, sheet->output);
	int d = sheet->desktop;
	if (!output || d < 0 || d >= output->ndesktops) {
		return false;
	}
	if (output->desktop_names[d][0]) {
		snprintf(sheet->title, sizeof(sheet->title), "%s  ·  desktop %d",
			output->desktop_names[d], d + 1);
	} else {
		snprintf(sheet->title, sizeof(sheet->title), "Desktop %d", d + 1);
	}
	struct sheet_row *row = add_item(sheet, "go", "Go to this desktop", ACT_DESK_GO);
	row->disabled = d == output->desktop;
	add_item(sheet, "rename", "Rename…", ACT_DESK_RENAME);
	row = add_item(sheet, "colour", "Colour", ACT_DESK_COLOR);
	row->stay = true;
	color_of(row, output->desktop_color[d]);
	snprintf(row->value, sizeof(row->value), "%s",
		output->desktop_color[d] ? "" : "none");
	row = add_item(sheet, "infinite", "Infinite: no edges, zoom in and out",
		ACT_DESK_INFINITE);
	row->check = output->planes[d].on;
	row->disabled = output->desktop_owner[d] != 0;
	if (output->planes[d].on && d == output->desktop) {
		add_item(sheet, "fit", output->planes[d].zoom == 1 ? "See all of it" :
			"Back to 100%", ACT_DESK_FIT);
	}
	row = add_item(sheet, "add", "New desktop after this one", ACT_DESK_ADD);
	row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	if (output->desktop_owner[d]) {
		row = add_item(sheet, "remove", "Leave full screen", ACT_WIN_FULL);
		row->a = output->desktop_owner[d];
	} else {
		row = add_item(sheet, "remove", "Remove this desktop", ACT_DESK_REMOVE);
		row->danger = true;
		row->disabled = output->ndesktops <= 1;
	}
	/* Who may use it: tick and untick. (Not yourself off the one you are
	 * looking at, and nobody off their last.) */
	if (qoo_cursor_count(server) > 1) {
		add_header(sheet, "Who can be on it");
		struct qoo_cursor *about, *by = sheet->launcher->cursor;
		wl_list_for_each(about, &server->cursors, link) {
			if (about->guest) {
				continue; // (see below, with the others who look at it)
			}
			char id[48], label[96];
			snprintf(id, sizeof(id), "open-%u", about->id);
			snprintf(label, sizeof(label), "%s%s", about->name,
				about == by ? "  (you)" : "");
			row = add_item(sheet, id, label, ACT_Q_OPEN);
			row->a = about->id;
			row->stay = true;
			row->check = qoo_desktop_open_to(output, d, about);
			row->swatch = true;
			memcpy(row->color, about->color, sizeof(row->color));
			row->disabled = about == by && d == output->desktop;
		}
	}
	/* (One made for a full-screen window: what goes for that window.) */
	struct qoo_toplevel *owner =
		qoo_toplevel_by_id(server, output->desktop_owner[d]);
	add_let_rows(sheet, server, owner, owner ? &owner->let : &output->desktop_let[d]);
	int seen = sheet->nrows;
	add_seen_rows(sheet, output, d, 0);
	int seen_end = sheet->nrows;
	add_sep(sheet);
	add_item(sheet, "share", "Share this screen with an agent…", ACT_OPEN_AGENTS);
	row = add_item(sheet, "settings", "Desktop settings…", ACT_OPEN_SETTINGS);
	row->b = PAGE_DESKTOPS;
	for (int i = 0; i < sheet->nrows; i++) {
		snprintf(sheet->rows[i].ref, sizeof(sheet->rows[i].ref), "%s", sheet->output);
		if (sheet->rows[i].action == ACT_DESK_LET) {
			sheet->rows[i].a = (uint32_t)sheet->rows[i].b; // (the cursor)
		}
		if (sheet->rows[i].action == ACT_WIN_LET) {
			sheet->rows[i].a = output->desktop_owner[d]; // (and b is the cursor)
		} else if (sheet->rows[i].action != ACT_OPEN_SETTINGS &&
				(i < seen || i >= seen_end)) {
			sheet->rows[i].b = d;
		}
	}
	return true;
}

/* A desktop of this screen has come, or gone: menus that are open go on being
 * about the one they were opened for. */
void qoo_sheet_renumber(struct qoo_output *output, int index, int by) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		struct qoo_sheet *sheet = cursor->launcher ? cursor->launcher->sheet : NULL;
		if (!sheet) {
			continue;
		}
		const char *screen = output->wlr_output->name;
		if (!strcmp(sheet->output, screen) && sheet->desktop >= index) {
			sheet->desktop = by < 0 && sheet->desktop == index ? -1 :
				sheet->desktop + by;
		}
		for (int i = 0; i < sheet->nrows; i++) {
			struct sheet_row *row = &sheet->rows[i];
			struct qoo_toplevel *window = row->action == ACT_WIN_SEND_DESK ?
				qoo_toplevel_by_id(output->server, row->a) : NULL;
			bool here = window ? window->output == output : !strcmp(row->ref, screen) &&
				((row->action >= ACT_DESK_GO && row->action <= ACT_DESK_LET) ||
				row->action == ACT_Q_OPEN || row->action == ACT_Q_ONLY ||
				row->action == ACT_Q_KEEP);
			if (!here || row->b < index) {
				continue;
			} else if (by < 0 && row->b == index) {
				row->action = ACT_NONE;
				row->disabled = true;
			} else {
				row->b += by;
			}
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
	struct sheet_row *row;
	if (!toplevel->fullscreen) {
		add_item(sheet, "maximize", toplevel->tile == QOO_TILE_MAXIMIZED ?
			"Restore" : "Maximize", ACT_WIN_MAX);
	}
	row = add_item(sheet, "fullscreen", "Full screen", ACT_WIN_FULL);
	row->check = toplevel->fullscreen;
	if (!toplevel->fullscreen) {
		row = row_add(sheet, ROW_SNAP, "snap", "");
		row->action = ACT_WIN_TILE;
		row->b = -1;
		for (int i = 0; i < SNAP_CELLS; i++) {
			if (snap_cells[i] == toplevel->tile) {
				row->b = i;
			}
		}
	}
	add_sep(sheet);
	row = add_item(sheet, "on-top", "Keep on top", ACT_WIN_TOP);
	row->check = toplevel->on_top;
	row = add_item(sheet, "every-desktop", "On every desktop", ACT_WIN_STICKY);
	row->check = toplevel->sticky;
	row->disabled = toplevel->fullscreen;
	struct qoo_output *output = toplevel->output;
	if (output && !toplevel->sticky && !toplevel->fullscreen) {
		add_sep(sheet);
		for (int d = 0; d < output->ndesktops; d++) {
			if (d == toplevel->desktop || output->desktop_owner[d] ||
					!may_do(server, by, ACT_WIN_SEND_DESK, toplevel->id, d, "")) {
				continue;
			}
			char id[48], label[96], name[40];
			qoo_desktop_label(output, d, name, sizeof(name));
			snprintf(id, sizeof(id), "send-%d", d + 1);
			snprintf(label, sizeof(label), output->desktop_names[d][0] ?
				"Move to %s" : "Move to desktop %s", name);
			row = add_item(sheet, id, label, ACT_WIN_SEND_DESK);
			row->b = d;
		}
		struct qoo_output *other;
		wl_list_for_each(other, &server->outputs, link) {
			if (other == output || !may_do(server, by, ACT_WIN_SEND_SCREEN,
					toplevel->id, 0, other->wlr_output->name)) {
				continue;
			}
			char id[48], label[96];
			snprintf(id, sizeof(id), "screen-%s", other->wlr_output->name);
			snprintf(label, sizeof(label), "Move to screen %s",
				other->wlr_output->name);
			row = add_item(sheet, id, label, ACT_WIN_SEND_SCREEN);
			snprintf(row->ref, sizeof(row->ref), "%s", other->wlr_output->name);
		}
	}
	if (!is_lent(server, by)) { // (an agent does not open things to itself)
		add_let_rows(sheet, server, toplevel, &toplevel->let);
		add_seen_rows(sheet, output, toplevel->sticky ? -1 : toplevel->desktop,
			toplevel->id);
	}
	add_sep(sheet);
	add_item(sheet, "minimize", "Minimize", ACT_WIN_MIN);
	row = add_item(sheet, "close", "Close", ACT_WIN_CLOSE);
	row->danger = true;
	for (int i = 0; i < sheet->nrows; i++) {
		row = &sheet->rows[i];
		row->a = toplevel->id;
		if (row->action != ACT_NONE &&
				!may_do(server, by, row->action, row->a, row->b, row->ref)) {
			row->disabled = true;
		}
	}
	return true;
}

static bool build_qooer_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_cursor *about = qoo_cursor_by_id(server, sheet->qooer);
	if (!about) {
		return false;
	}
	struct qoo_grant *grant = qoo_grant_for_cursor(server, about->id);
	if (grant) {
		snprintf(sheet->title, sizeof(sheet->title), grant->guest ?
			"Qooer %s  ·  a guest" : "Qooer %s  ·  lent to %s", about->name,
			grant->label);
	} else {
		snprintf(sheet->title, sizeof(sheet->title), "Qooer %s%s", about->name,
			about == by ? "  ·  you" : "");
	}
	struct sheet_row *row = add_item(sheet, "rename", "Rename…", ACT_Q_RENAME);
	row->a = about->id;
	row = add_item(sheet, "colour", "Change colour", ACT_Q_COLOR);
	row->a = about->id;
	row->stay = true;
	row->swatch = true;
	memcpy(row->color, about->color, sizeof(row->color));
	/* Where it is, and where it may go. */
	struct qoo_output *at = NULL;
	int on = qoo_cursor_desktop(about, &at);
	if (at && !about->guest) { // (a guest is where they look)
		char name[48], line[160], id[48];
		desktop_called(at, on, name, sizeof(name), false);
		snprintf(line, sizeof(line), "Desktops it can use  \xc2\xb7  it is on %s", name);
		add_header(sheet, line);
		if (!qoo_cursor_here(about) && qoo_desktop_open_to(at, on, by)) {
			snprintf(line, sizeof(line), "Go to %s, where it is", name);
			row = add_item(sheet, "go", line, ACT_DESK_GO);
			row->b = on;
			snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		}
		for (int d = 0; d < at->ndesktops; d++) {
			desktop_called(at, d, name, sizeof(name), true);
			snprintf(id, sizeof(id), "desk-%d", d + 1);
			row = add_item(sheet, id, name, ACT_Q_OPEN);
			row->a = about->id;
			row->b = d;
			row->stay = true;
			row->check = qoo_desktop_open_to(at, d, about);
			color_of(row, at->desktop_color[d]);
			row->disabled = about == by && d == at->desktop;
			snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		}
		desktop_called(at, on, name, sizeof(name), false);
		snprintf(line, sizeof(line), "Only %s", name);
		row = add_item(sheet, "only", line, ACT_Q_ONLY);
		row->a = about->id;
		row->b = on;
		row->stay = true;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		row = add_item(sheet, "all", "All of them", ACT_Q_ONLY);
		row->a = about->id;
		row->b = -1;
		row->stay = true;
		row->disabled = !qoo_cursor_kept(about, at);
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
	}
	if (grant) {
		add_sep(sheet);
		add_grant_rows(sheet, server, grant);
	} else if (qooer_removable(server, by, about)) {
		add_sep(sheet);
		row = add_item(sheet, "remove", "Remove", ACT_Q_REMOVE);
		row->a = about->id;
		row->danger = true;
	}
	add_sep(sheet);
	row = add_item(sheet, "settings", "Qooer settings…", ACT_OPEN_SETTINGS);
	row->b = PAGE_QOOERS;
	return true;
}

static bool build_panel_menu(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct qoo_output *output = qoo_output_by_name(server, sheet->output);
	if (!output) {
		return false;
	}
	sheet->title[0] = '\0';
	struct sheet_row *row = add_item(sheet, "apps", "Apps…", ACT_LAUNCHER);
	row = add_item(sheet, "add", "New desktop", ACT_DESK_ADD);
	snprintf(row->ref, sizeof(row->ref), "%s", sheet->output);
	row->b = output->ndesktops - 1;
	row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	add_sep(sheet);
	row = add_item(sheet, "settings", "Settings…", ACT_OPEN_SETTINGS);
	row->b = PAGE_GENERAL;
	if (qoo_lock_available(server)) {
		add_item(sheet, "lock", "Lock screen", ACT_LOCK);
	}
	return true;
}

static int open_windows(struct qoo_server *server) {
	int count = 0;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		count += toplevel->mapped;
	}
	return count;
}

static bool build_quit_menu(struct qoo_sheet *sheet, struct qoo_server *server) {
	int windows = open_windows(server);
	char line[160];
	snprintf(sheet->title, sizeof(sheet->title), "Quit qoo?");
	snprintf(line, sizeof(line), windows == 1 ? "One window is open. It closes, "
		"for everyone here." : "%d windows are open. They close, for everyone here.",
		windows);
	add_text(sheet, line);
	struct sheet_row *row = add_item(sheet, "quit", "Quit", ACT_QUIT);
	row->danger = true;
	add_item(sheet, "stay", "Stay", ACT_NONE);
	return true;
}

/* ---- the settings page --------------------------------------------------- */

/* (A setting with a variable of its own goes by that: what was in the
 * environment when qoo started comes before what was chosen here.) */
static const char *setting_or_env(struct qoo_server *server, const char *key,
		const char *env) {
	const char *value = env ? getenv(env) : qoo_setting_get(server, key);
	return value ? value : "";
}

static const char *mod_name(struct qoo_server *server) {
	return server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super";
}

static void build_general(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct sheet_row *row = add_item(sheet, "mod", "Shortcut key", ACT_SET_MOD);
	snprintf(row->value, sizeof(row->value), "%s", mod_name(server));
	row = add_field(sheet, "terminal", "Terminal",
		setting_or_env(server, "terminal", "QOO_TERMINAL"), "foot", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "terminal");
	row = add_field(sheet, "screenshot", "Screenshot",
		setting_or_env(server, "screenshot", "QOO_SCREENSHOT"),
		"the command Mod+Shift+S runs", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "screenshot");
	row = add_item(sheet, "lock_after", "Lock when nobody is here", ACT_SET_LOCK);
	double minutes = atof(setting_or_env(server, "lock_after", "QOO_LOCK_AFTER"));
	if (!qoo_lock_available(server)) {
		row->disabled = true;
		snprintf(row->value, sizeof(row->value), "no way to check a password");
	} else if (minutes > 0) {
		snprintf(row->value, sizeof(row->value), "After %g minute%s", minutes,
			minutes == 1 ? "" : "s");
	} else {
		snprintf(row->value, sizeof(row->value), "Never");
	}
	row = add_item(sheet, "look", "Background, clock and pointers…", ACT_OPEN_SETTINGS);
	row->b = PAGE_LOOK;
	add_text(sheet, "Type in a box and press Enter. What you choose here is kept "
		"in ~/.config/qoo/settings and comes back next time; your own "
		"~/.config/qoo/config still works, and anything set in the environment "
		"when qoo starts wins over both.");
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
	const char *picture = setting_or_env(server, "wallpaper", "QOO_WALLPAPER");
	bool pictured = picture[0] && !qoo_wallpaper_failed();
	struct sheet_row *row;
	char id[48];

	add_header(sheet, "Background");
	int current = qoo_backdrop_current(server);
	for (int i = 0; i < qoo_backdrop_count(); i++) {
		snprintf(id, sizeof(id), "backdrop-%s", qoo_backdrop_id(i));
		row = add_item(sheet, id, qoo_backdrop_label(i), ACT_SET_BACKDROP);
		snprintf(row->ref, sizeof(row->ref), "%s", qoo_backdrop_id(i));
		row->check = !pictured && i == current;
		row->swatch = true;
		qoo_backdrop_color(i, row->color);
	}
	add_header(sheet, "Or a picture");
	row = add_field(sheet, "wallpaper", "Picture file", picture,
		"a PNG or JPEG, such as ~/Pictures/hills.jpg", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "wallpaper");
	if (picture[0] && qoo_wallpaper_failed()) {
		add_text(sheet, "qoo could not read that file as a PNG or JPEG picture, "
			"so the style above is showing.");
	}
	if (npictures < 0) {
		find_pictures();
	}
	int n = npictures;
	for (int i = 0; i < n; i++) {
		const char *path = pictures[i].path, *name = strrchr(path, '/');
		snprintf(id, sizeof(id), "picture-%d", i + 1);
		row = add_item(sheet, id, name ? name + 1 : path, ACT_SET_PICTURE);
		row->b = i;
		row->check = pictured && !strcmp(picture, path);
	}
	add_text(sheet, n ? "Pictures in ~/Pictures, ~/Pictures/Wallpapers and "
		"/usr/share/backgrounds are listed here. A picture is scaled to cover "
		"each screen; choosing a style puts the picture away." :
		"Pictures put in ~/Pictures or ~/Pictures/Wallpapers are listed here. "
		"A picture is scaled to cover each screen; choosing a style puts the "
		"picture away.");

	add_header(sheet, "Clock");
	const char *hours = setting_or_env(server, "clock", "QOO_CLOCK");
	bool twelve = !strcmp(hours, "12");
	row = add_item(sheet, "clock", "Hours", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "clock");
	snprintf(row->hint, sizeof(row->hint), "%s", twelve ? "24" : "12");
	snprintf(row->value, sizeof(row->value), "%s", twelve ? "1 to 12, am and pm" :
		"0 to 23");
	row = add_item(sheet, "clock_date", "Show the date", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "clock_date");
	row->check = strcmp(setting_or_env(server, "clock_date", "QOO_CLOCK_DATE"), "off") != 0;
	snprintf(row->hint, sizeof(row->hint), "%s", row->check ? "off" : "on");

	add_header(sheet, "Movement");
	row = add_item(sheet, "animations", "Animations", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "animations");
	row->check = strcmp(setting_or_env(server, "animations", "QOO_ANIMATIONS"), "off") != 0;
	snprintf(row->hint, sizeof(row->hint), "%s", row->check ? "off" : "on");
	add_text(sheet, "Desktops slide past, and windows grow, shrink and fade as "
		"they open and close. Off, everything is simply where it goes.");

	add_header(sheet, "Pointers");
	static const int sizes[] = {24, 32, 48, 64};
	static const char *const size_names[] = {"Ordinary", "Large", "Larger", "Huge"};
	int size = atoi(setting_or_env(server, "cursor_size", "XCURSOR_SIZE"));
	size_t at = 0, nsizes = sizeof(sizes) / sizeof(sizes[0]);
	for (size_t i = 0; i < nsizes; i++) {
		if (size >= sizes[i]) {
			at = i;
		}
	}
	row = add_item(sheet, "cursor_size", "Size", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "cursor_size");
	snprintf(row->hint, sizeof(row->hint), "%d", sizes[(at + 1) % nsizes]);
	snprintf(row->value, sizeof(row->value), "%s", size_names[at]);
	add_text(sheet, "Every qooer's pointer changes at once. An app that draws "
		"its own pointer takes the new size the next time it is opened. Each "
		"qooer's colour and name are on the Qooers page, and each desktop's "
		"colour on the Desktops page.");
}

static void build_desktops(struct qoo_sheet *sheet, struct qoo_server *server) {
	struct qoo_output *output;
	struct sheet_row *every = add_item(sheet, "all-infinite",
		"Every desktop is infinite", ACT_DESK_ALL_INFINITE);
	every->check = qoo_plane_everywhere(server);
	char how[480];
	snprintf(how, sizeof(how), "An infinite desktop has no edges. Drag its empty "
		"part, or scroll there, to move about; %s and the wheel go closer and "
		"further away, and %s+0 shows all of it. The map in the corner says where "
		"everything is. Below, or in a desktop's right-click menu in the bar, it "
		"is for that one alone.", mod_name(server), mod_name(server));
	add_text(sheet, how);
	const char *map = setting_or_env(server, "minimap", "QOO_MINIMAP");
	bool always = !strcmp(map, "on"), never = !strcmp(map, "off");
	every = add_item(sheet, "minimap", "The map in the corner", ACT_SET_TO);
	snprintf(every->ref, sizeof(every->ref), "minimap");
	snprintf(every->hint, sizeof(every->hint), "%s", always ? "off" : never ? "auto" : "on");
	snprintf(every->value, sizeof(every->value), "%s", always ? "Always" :
		never ? "Never" : "While moving about");
	wl_list_for_each(output, &server->outputs, link) {
		char line[160], id[48];
		snprintf(line, sizeof(line), "%s  ·  %d×%d", output->wlr_output->name,
			output->box.width, output->box.height);
		add_header(sheet, line);
		for (int d = 0; d < output->ndesktops; d++) {
			snprintf(id, sizeof(id), "desk-%s-%d", output->wlr_output->name, d + 1);
			snprintf(line, sizeof(line), "Desktop %d%s", d + 1,
				d == output->desktop ? "  (showing)" : "");
			struct sheet_row *row;
			if (output->desktop_owner[d]) {
				row = add_item(sheet, id, line, ACT_NONE);
				row->disabled = true;
				snprintf(row->value, sizeof(row->value), "full screen: %.200s",
					output->desktop_names[d]);
				continue;
			}
			row = add_field(sheet, id, line, output->desktop_names[d],
				"a name, if you want one", ACT_DESK_NAME_SET);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			if (output->ndesktops > 1) {
				snprintf(row->tail, sizeof(row->tail), "Remove");
				row->tail_action = ACT_DESK_REMOVE;
			}
			snprintf(id, sizeof(id), "colour-%s-%d", output->wlr_output->name, d + 1);
			row = add_item(sheet, id, "    Its colour in the bar", ACT_DESK_COLOR);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			color_of(row, output->desktop_color[d]);
			snprintf(row->value, sizeof(row->value), "%s",
				output->desktop_color[d] ? "" : "none");
			snprintf(id, sizeof(id), "infinite-%s-%d", output->wlr_output->name, d + 1);
			row = add_item(sheet, id, "    Infinite", ACT_DESK_INFINITE);
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
			row->b = d;
			row->check = output->planes[d].on;
		}
		snprintf(id, sizeof(id), "add-%s", output->wlr_output->name);
		struct sheet_row *row = add_item(sheet, id, "+  New desktop", ACT_DESK_ADD);
		snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		row->b = output->ndesktops - 1;
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	char keys[480];
	snprintf(keys, sizeof(keys), "Every screen has its own row of desktops. "
		"Right-click one in the bar for the same things. %s+Ctrl+Left and Right "
		"switch, %s+Ctrl+1…9 go straight to one, and a window you are dragging "
		"comes along. %s+Ctrl+Up shows them all at once. On a touchpad, swipe "
		"with three fingers: sideways to switch, up to see them all.",
		mod_name(server), mod_name(server), mod_name(server));
	add_text(sheet, keys);
}

static void build_windows(struct qoo_sheet *sheet, struct qoo_server *server) {
	const char *mod = mod_name(server);
	char line[320];
	struct sheet_row *row = add_item(sheet, "fullscreen",
		"A full-screen app gets a desktop of its own", ACT_SET_FULLSCREEN);
	row->check = server->fullscreen_desktop;
	add_text(sheet, "As on a Mac: the app moves to a new desktop next to the "
		"one it was on, named after it, and that desktop goes when it leaves "
		"full screen. Switched off, it covers the desktop it is on. Either "
		"way, push the pointer against the top edge to get the bar back.");
	add_header(sheet, "Snapping");
	snprintf(line, sizeof(line), "Drag a window to a side for half the screen, "
		"to a corner for a quarter, to the top to fill it. %s+Left and Right "
		"take a half; from a half, %s+Up and Down take a quarter.", mod, mod);
	add_text(sheet, line);
	add_header(sheet, "Pinning");
	snprintf(line, sizeof(line), "%s+P keeps a window on top of the others. "
		"%s+Shift+P shows it on every desktop of its screen. Both are in the "
		"menu you get by right-clicking a title bar or a window's button in "
		"the bar.", mod, mod);
	add_text(sheet, line);
	add_header(sheet, "Also");
	snprintf(line, sizeof(line), "%s+Shift+F full screen  ·  %s+F maximize  ·  "
		"%s+M minimize  ·  %s+Q close  ·  %s+Tab next window  ·  %s+drag move, "
		"%s+right-drag resize", mod, mod, mod, mod, mod, mod, mod);
	add_text(sheet, line);
}

static void build_qooers(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	add_text(sheet, "A qooer is one pointer with its own keyboard, its own "
		"window in focus and its own clipboard: a person at the desk, someone "
		"watching from a browser, or a program you lent one to.");
	struct qoo_cursor *about;
	wl_list_for_each(about, &server->cursors, link) {
		char id[48], label[96];
		struct qoo_grant *grant = qoo_grant_for_cursor(server, about->id);
		add_sep(sheet);
		snprintf(id, sizeof(id), "name-%u", about->id);
		snprintf(label, sizeof(label), "Qooer %u%s", about->id,
			about == by ? "  (you)" : "");
		struct sheet_row *row = add_field(sheet, id, label, about->name, "",
			ACT_Q_NAME_SET);
		row->a = about->id;
		row->swatch = true;
		memcpy(row->color, about->color, sizeof(row->color));
		if (qooer_removable(server, by, about)) {
			snprintf(row->tail, sizeof(row->tail), "Remove");
			row->tail_action = ACT_Q_REMOVE;
		}
		snprintf(id, sizeof(id), "colour-%u", about->id);
		row = add_item(sheet, id, "Colour", ACT_Q_COLOR);
		row->a = about->id;
		row->swatch = true;
		memcpy(row->color, about->color, sizeof(row->color));
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(about, &at);
		if (at && !about->guest) {
			char where[48];
			desktop_called(at, on, where, sizeof(where), false);
			snprintf(id, sizeof(id), "desktops-%u", about->id);
			snprintf(label, sizeof(label), "Desktops it can use  \xc2\xb7  it is on %s", where);
			struct sheet_row *keep = add_item(sheet, id, label, ACT_Q_KEEP);
			keep->a = about->id;
			keep->b = on;
			snprintf(keep->ref, sizeof(keep->ref), "%s", at->wlr_output->name);
			kept_to(about, at, keep->value, sizeof(keep->value));
		}
		if (grant) {
			snprintf(row->value, sizeof(row->value), grant->guest ? "a guest" :
				"lent to %.180s (%s)", grant->label, grant->view ? "may look" :
				"may act");
			add_grant_rows(sheet, server, grant);
		} else {
			snprintf(row->value, sizeof(row->value), "%s",
				qoo_cursor_has_devices(about) ? "has a mouse or keyboard" :
				"nothing plugged into it");
		}
	}
	add_sep(sheet);
	add_item(sheet, "add", "+  New qooer", ACT_Q_ADD);
	char line[480];
	snprintf(line, sizeof(line), "To give a new qooer a mouse or keyboard, hold "
		"%s and press its number on that keyboard, or click with that mouse "
		"while holding it. A qooer is on one desktop at a time and is only "
		"seen there. Click “Desktops it can use” to keep one to the "
		"desktop it is on, or right-click its name in the bar to pick them "
		"one by one.", mod_name(server));
	add_text(sheet, line);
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

/*
 * Start the adapter for an install: for the task named, or with none, when
 * it lists the tasks there are and waits to be told a number. It is run as
 * it is, with no shell. What it prints goes to a file for the page to show,
 * and qoo holds the other end of its standard input: the adapter takes the
 * end of its input to mean the share is over.
 */
static void install_start(struct qoo_server *server, struct qoo_install *install,
		const char *task) {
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
	if (task && task[0]) {
		argv[argc++] = "-task";
		argv[argc++] = (char *)task;
	}
	const char *value = qoo_setting_get(server, "agent.name");
	if (value && value[0]) {
		snprintf(name, sizeof(name), "%s", value); // (room for " (SCREEN)" after it)
		argv[argc++] = "-name";
		argv[argc++] = name;
	}
	value = qoo_setting_get(server, "agent.screen");
	if (value && value[0]) {
		snprintf(screen, sizeof(screen), "%s", value);
		argv[argc++] = "-screen";
		argv[argc++] = screen;
	}
	value = qoo_setting_get(server, "agent.control");
	if (value && !strcmp(value, "on")) {
		argv[argc++] = "-control";
	}
	argv[argc] = NULL;
	install_log_path(server, install, log, sizeof(log));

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
		int out = open(log, O_WRONLY | O_CREAT | O_TRUNC, 0600);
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

static void build_agents(struct qoo_sheet *sheet, struct qoo_server *server) {
	installs_load(server);
	installs_poll(server);
	add_text(sheet, "An agent is a program you lend a qooer to. It gets a "
		"pointer of its own, so it works beside you and never takes yours, "
		"and qoo asks you first, with a question to press Allow on. A "
		"loan to a Controlplaine task is to every terminal in that task.");
	char program[600], line[320], id[48];
	bool found = agent_program(server, program, sizeof(program));
	struct sheet_row *row;

	add_header(sheet, "When lending");
	row = add_item(sheet, "agent.control", "Let it click and type", ACT_SET_FLAG);
	snprintf(row->ref, sizeof(row->ref), "agent.control");
	bool control = !strcmp(setting_or_env(server, "agent.control", NULL), "on");
	row->check = control;
	snprintf(row->value, sizeof(row->value), "%s", control ? "it may act" : "it may only look");
	row = add_item(sheet, "agent.desktop", "Keep it to the desktop that is showing",
		ACT_SET_FLAG);
	snprintf(row->ref, sizeof(row->ref), "agent.desktop");
	row->check = !strcmp(setting_or_env(server, "agent.desktop", NULL), "on");
	snprintf(row->value, sizeof(row->value), "%s", row->check ?
		"it stays on that one" : "it may use them all");
	row = add_item(sheet, "agent.windows", "Let it use every window", ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "agent.windows");
	row->check = qoo_access_chosen(server);
	snprintf(row->hint, sizeof(row->hint), "%s", row->check ? "own" : "all");
	snprintf(row->value, sizeof(row->value), "%s", row->check ? "yours too" :
		"only what it opens");
	row = add_item(sheet, "agent.apart", "Keep programs it starts in a container",
		ACT_SET_TO);
	snprintf(row->ref, sizeof(row->ref), "agent.apart");
	enum qoo_apart apart = qoo_apart_chosen(server);
	row->check = apart == QOO_APART_BOX;
	snprintf(row->hint, sizeof(row->hint), "%s", row->check ? "door" : "on");
	snprintf(row->value, sizeof(row->value), "%s", !row->check ?
		"they run as you, with your files" : !qoo_program_exists("docker") ?
		"needs Docker, which is not here" : "without your files or a network");
	row = add_item(sheet, "agent.screen", "Share", ACT_AGENT_SCREEN);
	const char *screen = setting_or_env(server, "agent.screen", NULL);
	snprintf(row->value, sizeof(row->value), "%s", screen[0] ? screen : "All screens");
	row = add_field(sheet, "agent.name", "Shown there as",
		setting_or_env(server, "agent.name", NULL), "Qoo", ACT_SET_KEY);
	snprintf(row->ref, sizeof(row->ref), "agent.name");
	add_text(sheet, "To let an agent use a window of yours, right-click the "
		"window's title; for all that is on a desktop, right-click the desktop "
		"in the bar.");
	add_text(sheet, "These apply the next time you lend: to change a loan, "
		"disconnect it and lend again. Closing qoo ends every loan.");

	add_header(sheet, "Controlplaine installs");
	if (!found) {
		snprintf(line, sizeof(line), "%.80s is not installed here. In "
			"Controlplaine, open Permissions and choose Share a Qoo desktop to "
			"get it.", agent_command(server));
		add_text(sheet, line);
	}
	for (int i = 0; i < server->ninstalls; i++) {
		struct qoo_install *install = &server->installs[i];
		bool running = install_running(server, install);
		char last[200];
		install_last_line(server, install, last, sizeof(last));
		snprintf(id, sizeof(id), "install-%d", i + 1);
		row = add_field(sheet, id, install->name, install->url, "https://…",
			ACT_INSTALL_URL);
		row->a = install->id;
		snprintf(row->tail, sizeof(row->tail), "Remove");
		row->tail_action = ACT_INSTALL_REMOVE;

		char tasks[AGENT_TASKS][96];
		int numbers[AGENT_TASKS];
		int ntasks = running && !strncmp(last, "Task number", 11) ?
			install_tasks(server, install, tasks, numbers) : 0;
		if (ntasks > 0) {
			/* It has listed its tasks and is waiting to be told which. */
			for (int t = 0; t < ntasks; t++) {
				snprintf(id, sizeof(id), "task-%d-%d", i + 1, t + 1);
				row = add_item(sheet, id, tasks[t], ACT_INSTALL_TASK);
				row->a = install->id;
				row->b = numbers[t];
				snprintf(row->value, sizeof(row->value), "%s%s",
					!strcmp(tasks[t], install->task) ? "last time · " : "",
					control ? "lend to click and type" : "lend to look only");
			}
			snprintf(id, sizeof(id), "stop-%d", i + 1);
			row = add_item(sheet, id, "Cancel", ACT_INSTALL_STOP);
			row->a = install->id;
		} else if (running) {
			snprintf(id, sizeof(id), "stop-%d", i + 1);
			row = add_item(sheet, id, "Disconnect", ACT_INSTALL_STOP);
			row->a = install->id;
			row->button = true;
			snprintf(row->value, sizeof(row->value), "%.200s",
				install->task[0] ? install->task : "running");
			snprintf(line, sizeof(line), "It says: %s",
				last[0] ? last : "nothing yet; asking the server.");
			add_text(sheet, line);
		} else {
			snprintf(id, sizeof(id), "lend-%d", i + 1);
			row = add_item(sheet, id, "Lend this desktop to a task…", ACT_INSTALL_LEND);
			row->a = install->id;
			row->disabled = !found;
			snprintf(row->value, sizeof(row->value), "asks it for its tasks");
			if (last[0]) {
				snprintf(line, sizeof(line), "It last said: %s", last);
				add_text(sheet, line);
			}
		}
		add_sep(sheet);
	}
	if (server->ninstalls < QOO_MAX_INSTALLS) {
		row = add_field(sheet, "new-name", "Add an install", server->install_draft_name,
			"what to call it: Production, Studio…", ACT_INSTALL_DRAFT);
		row->b = 0;
		row = add_field(sheet, "new-server", "at the address", server->install_draft_url,
			"https://…", ACT_INSTALL_DRAFT);
		row->b = 1;
		row = add_item(sheet, "add-install", server->install_pending.active ?
			"Asking it who it is…" : "Add", ACT_INSTALL_ADD);
		row->button = true;
		row->disabled = !server->install_draft_url[0] || server->install_pending.active;
		/* The ones the Controlplaine here is connected to, if asked for. */
		if (server->install_find == 0) {
			row = add_item(sheet, "find", "Find the installs this machine's "
				"Controlplaine knows", ACT_INSTALL_FIND);
			snprintf(row->value, sizeof(row->value), "asks it");
		} else if (server->install_find == 1) {
			row = add_item(sheet, "find", "Asking this machine's Controlplaine…",
				ACT_NONE);
			row->disabled = true;
		} else {
			row = add_item(sheet, "find", "Look again", ACT_INSTALL_FIND);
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
				row = add_item(sheet, id, line, ACT_INSTALL_SUGGEST);
				row->b = f;
				row->disabled = server->install_pending.active;
				snprintf(row->value, sizeof(row->value), "%.250s",
					server->install_found[f].url);
				offered++;
			}
			if (!offered) {
				add_text(sheet, "This machine's Controlplaine knows no others.");
			}
		}
	}
	if (server->install_note[0]) {
		row = row_add(sheet, ROW_TEXT, "note", server->install_note);
	}

	add_header(sheet, "Lent right now");
	struct qoo_grant *grant;
	bool any = false;
	wl_list_for_each(grant, &server->grants, link) {
		struct qoo_cursor *lent = qoo_cursor_by_id(server, grant->cursor);
		snprintf(id, sizeof(id), "lent-%u", grant->cursor);
		snprintf(line, sizeof(line), "%.200s", grant->label);
		row = add_item(sheet, id, line, ACT_NONE);
		row->disabled = true;
		snprintf(row->value, sizeof(row->value), "qooer %.30s, %s",
			lent ? lent->name : "?", grant->view ? "may look" : "may act");
		if (lent) {
			row->swatch = true;
			memcpy(row->color, lent->color, sizeof(row->color));
		}
		add_grant_rows(sheet, server, grant);
		add_sep(sheet);
		any = true;
	}
	if (!any) {
		add_text(sheet, "Nothing is lent.");
	}
}

static void build_about(struct qoo_sheet *sheet) {
	add_header(sheet, "qoo " QOO_VERSION);
	add_text(sheet, "A Wayland compositor where every cursor has its own focus.");
	char line[600];
	const char *p = qoo_changelog;
	while (*p) {
		const char *end = strchr(p, '\n');
		size_t len = end ? (size_t)(end - p) : strlen(p);
		if (len >= sizeof(line)) {
			len = sizeof(line) - 1;
		}
		memcpy(line, p, len);
		line[len] = '\0';
		p = end ? end + 1 : p + strlen(p);
		if (!strncmp(line, "## ", 3)) {
			add_header(sheet, line + 3);
		} else if (!strncmp(line, "- ", 2)) {
			char bullet[620];
			snprintf(bullet, sizeof(bullet), "•  %s", line + 2);
			add_text(sheet, bullet);
		} else if (line[0] && line[0] != '#') {
			add_text(sheet, line);
		}
	}
}

/* Make the rows again from how things are now. False: what it was about
 * has gone. */
static bool sheet_rebuild(struct qoo_launcher *launcher) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_server *server = cursor->server;
	if (sheet->kind == SHEET_PROMPT) {
		return true; // (its rows were made once, by whoever asked)
	}
	char keep[48] = "";
	if (sheet->selected >= 0 && sheet->selected < sheet->nrows) {
		snprintf(keep, sizeof(keep), "%s", sheet->rows[sheet->selected].id);
	}
	sheet->nrows = 0;
	bool ok = true;
	if (sheet->kind == SHEET_SETTINGS) {
		snprintf(sheet->title, sizeof(sheet->title), "Settings");
		switch (sheet->page) {
		case PAGE_DESKTOPS: build_desktops(sheet, server); break;
		case PAGE_WINDOWS: build_windows(sheet, server); break;
		case PAGE_QOOERS: build_qooers(sheet, server, cursor); break;
		case PAGE_AGENTS: build_agents(sheet, server); break;
		case PAGE_ABOUT: build_about(sheet); break;
		case PAGE_LOOK: build_look(sheet, server); break;
		default: build_general(sheet, server); break;
		}
	} else if (sheet->menu == MENU_DESKTOP) {
		ok = build_desktop_menu(sheet, server);
	} else if (sheet->menu == MENU_WINDOW) {
		ok = build_window_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_QOOER) {
		ok = build_qooer_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_QUIT) {
		ok = build_quit_menu(sheet, server);
	} else {
		ok = build_panel_menu(sheet, server);
	}
	sheet->drawn = 0xcbf29ce484222325u;
	const unsigned char *bytes = (const unsigned char *)sheet->rows;
	for (size_t i = 0; i < (size_t)sheet->nrows * sizeof(sheet->rows[0]); i++) {
		sheet->drawn = (sheet->drawn ^ bytes[i]) * 0x100000001b3u;
	}
	sheet->selected = -1;
	sheet->hover = -1;
	for (int i = 0; i < sheet->nrows && keep[0]; i++) {
		if (!strcmp(sheet->rows[i].id, keep) && row_selectable(&sheet->rows[i])) {
			sheet->selected = i;
		}
	}
	return ok;
}

/* ---- drawing ------------------------------------------------------------- */

static void sheet_layout(struct qoo_launcher *launcher, int *width, int *height) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct wlr_box area;
	qoo_output_usable_box(cursor->server, sheet->ax, sheet->ay, &area);
	if (area.width <= 0) {
		area.width = 1280;
		area.height = 720;
	}
	int w, h = 0;
	if (sheet->kind == SHEET_SETTINGS) {
		w = area.width - 16 < SETTINGS_W ? area.width - 16 : SETTINGS_W;
		h = area.height - 16 < SETTINGS_H ? area.height - 16 : SETTINGS_H;
		sheet->cx = SIDEBAR_W + 14;
		sheet->cy = 50;
		sheet->cw = w - sheet->cx - 14;
		sheet->ch = h - sheet->cy - 12;
	} else {
		w = sheet->kind == SHEET_PROMPT ? PROMPT_WIDTH : MENU_WIDTH;
		sheet->cx = PAD;
		sheet->cy = PAD + (sheet->title[0] ? TITLE_H : 0);
		sheet->cw = w - 2 * PAD;
	}
	int y = 0;
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		row->y = y;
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
			row->h = FIELD_H;
			break;
		case ROW_SNAP:
			row->h = SNAP_H;
			break;
		default:
			row->h = ITEM_H;
			break;
		}
		y += row->h;
	}
	sheet->content_h = y;
	if (sheet->kind != SHEET_SETTINGS) {
		int room = area.height - 16 - sheet->cy - PAD;
		sheet->ch = y < room ? y : room;
		h = sheet->cy + sheet->ch + PAD;
	}
	int max_scroll = sheet->content_h - sheet->ch;
	if (sheet->scroll > max_scroll) sheet->scroll = max_scroll;
	if (sheet->scroll < 0) sheet->scroll = 0;
	*width = w;
	*height = h;
}

/* Where a field's box is within its row. */
static void field_box(const struct qoo_sheet *sheet, const struct sheet_row *row,
		int *x, int *w) {
	int label_w = row->label[0] ? (sheet->kind == SHEET_SETTINGS ? 190 : 0) : 0;
	*x = 10 + label_w;
	*w = sheet->cw - *x - 10 - (row->tail[0] ? TAIL_W + 8 : 0);
}

static void snap_cell_box(const struct qoo_sheet *sheet, int cell, int *x, int *y) {
	int total = SNAP_CELLS * SNAP_CELL_W + (SNAP_CELLS - 1) * 5;
	*x = (sheet->cw - total) / 2 + cell * (SNAP_CELL_W + 5);
	*y = (SNAP_H - SNAP_CELL_H) / 2;
}

static void draw_row(cairo_t *cr, struct qoo_launcher *launcher, int index,
		double x, double y) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = &sheet->rows[index];
	const float *owner = launcher->cursor->color;
	int w = sheet->cw, tw, th;
	bool selected = index == sheet->selected;
	bool hover = index == sheet->hover && !selected;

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
	if (row->kind == ROW_SEP) {
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, x + 8, y + 4, w - 16, 1);
		cairo_fill(cr);
		return;
	}
	if (row->kind == ROW_SNAP) {
		for (int cell = 0; cell < SNAP_CELLS; cell++) {
			int cx, cy;
			snap_cell_box(sheet, cell, &cx, &cy);
			bool on = selected && cell == row->b;
			qoo_rounded_rect(cr, x + cx, y + cy, SNAP_CELL_W, SNAP_CELL_H, 4);
			cairo_set_source_rgba(cr, 1, 1, 1, on ? 0.20 : 0.09);
			cairo_fill(cr);
			struct wlr_box whole = {(int)(x + cx) + 2, (int)(y + cy) + 2,
				SNAP_CELL_W - 4, SNAP_CELL_H - 4}, part;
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
	const float *color = row->disabled ? faint_color : row->danger ? danger_color :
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
	double right = x + w - 12;
	if (row->tail[0]) {
		double bx = x + w - 8 - TAIL_W;
		qoo_rounded_rect(cr, bx, y + 6, TAIL_W, row->h - 12, 6);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_fill(cr);
		qoo_text_size(FONT_SMALL, row->tail, 0, &tw, &th);
		qoo_text_draw(cr, FONT_SMALL, row->tail, bx + (TAIL_W - tw) / 2.0,
			y + (row->h - th) / 2.0, TAIL_W, danger_color);
		right = bx - 8;
	}
	if (row->kind == ROW_FIELD) {
		int fx, fw;
		field_box(sheet, row, &fx, &fw);
		if (row->label[0] && sheet->kind == SHEET_SETTINGS) {
			qoo_text_draw(cr, FONT, row->label, lx, ty, fx - (int)(lx - x) - 8,
				text_color);
		}
		qoo_rounded_rect(cr, x + fx, y + 4, fw, row->h - 8, 6);
		cairo_set_source_rgba(cr, 0, 0, 0, 0.30);
		cairo_fill(cr);
		qoo_rounded_rect(cr, x + fx + 0.5, y + 4.5, fw - 1, row->h - 9, 6);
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
			cairo_rectangle(cr, tx, y, room, row->h);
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
	if (row->value[0]) {
		int room = (int)(right - lx) / 2 + 40;
		qoo_text_size(FONT_SMALL, row->value, room, &tw, NULL);
		qoo_text_draw(cr, FONT_SMALL, row->value, right - tw, ty + 1, room,
			row->disabled ? faint_color : dim_color);
		right -= tw + 12;
	}
	qoo_text_draw(cr, FONT, row->label, lx, ty, (int)(right - lx), color);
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
			qoo_output_usable_box(cursor->server, cursor->wlr_cursor->x,
				cursor->wlr_cursor->y, &area);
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
	cairo_t *cr = qoo_canvas_begin(w, h, &buffer);
	if (!cr) {
		return;
	}
	const float *owner = cursor->color;
	qoo_rounded_rect(cr, 0, 0, w, h, 12);
	cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 1.0);
	cairo_fill(cr);
	qoo_rounded_rect(cr, 2, 2, w - 4, h - 4, 10);
	cairo_set_source_rgba(cr, 0.12, 0.13, 0.16, 1.0);
	cairo_fill(cr);

	int tw, th;
	if (sheet->kind == SHEET_SETTINGS) {
		qoo_text_size(FONT_TITLE, "Ag", 0, &tw, &th);
		qoo_text_draw(cr, FONT_TITLE, sheet->title, 20, (46 - th) / 2.0 + 2,
			SIDEBAR_W - 20, text_color);
		qoo_text_draw(cr, FONT_TITLE, page_names[sheet->page], sheet->cx + 12,
			(46 - th) / 2.0 + 2, sheet->cw - 120, text_color);
		qoo_text_size(FONT_SMALL, "Esc closes", 0, &tw, &th);
		qoo_text_draw(cr, FONT_SMALL, "Esc closes", w - tw - 20, (46 - th) / 2.0 + 2,
			0, faint_color);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		cairo_rectangle(cr, SIDEBAR_W + 4, 12, 1, h - 24);
		cairo_fill(cr);
		for (int p = 0; p < PAGE_COUNT; p++) {
			double py = 50 + p * ITEM_H;
			if (p == sheet->page) {
				qoo_rounded_rect(cr, 10, py + 2, SIDEBAR_W - 14, ITEM_H - 4, 7);
				cairo_set_source_rgba(cr, owner[0], owner[1], owner[2], 0.28);
				cairo_fill(cr);
			}
			qoo_text_size(FONT, page_names[p], 0, &tw, &th);
			qoo_text_draw(cr, FONT, page_names[p], 22, py + (ITEM_H - th) / 2.0,
				SIDEBAR_W - 36, p == sheet->page ? text_color : dim_color);
		}
	} else if (sheet->title[0]) {
		qoo_text_size(FONT_HEAD, "Ag", 0, &tw, &th);
		qoo_text_draw(cr, FONT_HEAD, sheet->title, PAD + 12,
			PAD + (TITLE_H - th) / 2.0 - 1, w - 2 * PAD - 24, dim_color);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.08);
		cairo_rectangle(cr, PAD + 8, PAD + TITLE_H - 3, w - 2 * PAD - 16, 1);
		cairo_fill(cr);
	}

	cairo_save(cr);
	cairo_rectangle(cr, sheet->cx, sheet->cy, sheet->cw, sheet->ch);
	cairo_clip(cr);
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
		double track = sheet->ch - 8;
		double bar = track * sheet->ch / sheet->content_h;
		double at = (track - bar) * sheet->scroll / (sheet->content_h - sheet->ch);
		qoo_rounded_rect(cr, w - 9, sheet->cy + 4 + at, 4, bar, 2);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.22);
		cairo_fill(cr);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(launcher->node, buffer);
	wlr_buffer_drop(buffer);
}

/* ---- doing things -------------------------------------------------------- */

static void sheet_prompt(struct qoo_cursor *cursor, const char *title,
	const char *value, const char *hint, const char *note,
	const struct sheet_row *like);
static struct qoo_sheet *sheet_open(struct qoo_cursor *cursor,
	enum sheet_kind kind);

/* Do what a row is for. Returns false if the sheet is gone as a result. */
static bool sheet_run(struct qoo_launcher *launcher, int action,
		const struct sheet_row *from) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_server *server = cursor->server;
	struct sheet_row row = *from; // (the rows are about to be made again)
	bool keep = sheet->kind == SHEET_SETTINGS || row.stay;
	struct qoo_output *output = row.ref[0] ? qoo_output_by_name(server, row.ref) :
		NULL;
	struct qoo_toplevel *window = NULL;
	struct qoo_cursor *about = NULL;
	if (action >= ACT_WIN_MAX && action <= ACT_WIN_SEEN) {
		window = qoo_toplevel_by_id(server, row.a);
		/* (Asked again: things may have moved since the menu was made.) */
		if (!window || !window->mapped ||
				!may_do(server, cursor, action, row.a, row.b, row.ref)) {
			action = ACT_NONE;
		}
	} else if (action >= ACT_Q_RENAME && action <= ACT_Q_END) {
		about = qoo_cursor_by_id(server, row.a);
		if (!about) {
			action = ACT_NONE;
		}
	}
	struct qoo_grant *grant = about ? qoo_grant_for_cursor(server, about->id) : NULL;
	struct qoo_install *install = action >= ACT_INSTALL_URL &&
		action <= ACT_INSTALL_STOP ? install_by_id(server, row.a) : NULL;
	char text[300];

	switch (action) {
	/* The ones that open something else in this sheet's place. */
	case ACT_DESK_RENAME:
		if (output && row.b < output->ndesktops) {
			snprintf(text, sizeof(text), "Name for desktop %d", row.b + 1);
			row.action = ACT_DESK_NAME_SET;
			sheet_prompt(cursor, text, output->desktop_names[row.b], "",
				"Enter to keep it. Empty goes back to the number.", &row);
		} else {
			qoo_launcher_close(cursor);
		}
		return false;
	case ACT_Q_RENAME:
		snprintf(text, sizeof(text), "Name for qooer %u", about->id);
		row.action = ACT_Q_NAME_SET;
		sheet_prompt(cursor, text, about->name, "",
			"Enter to keep it. Empty goes back to the number.", &row);
		return false;
	case ACT_OPEN_AGENTS:
		qoo_setting_set(server, "agent.screen", output ? row.ref : NULL);
		qoo_settings_open(cursor, "agents");
		return false;
	case ACT_OPEN_SETTINGS:
		qoo_settings_open(cursor, page_ids[row.b >= 0 && row.b < PAGE_COUNT ?
			row.b : 0]);
		return false;
	case ACT_LAUNCHER:
		qoo_launcher_close(cursor);
		qoo_launcher_open(cursor);
		return false;
	case ACT_LOCK:
		qoo_launcher_close(cursor);
		qoo_lock(server);
		return false;

	case ACT_QUIT:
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
			int made = qoo_desktop_insert(output, row.b + 1, "", 0);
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
	case ACT_DESK_INFINITE:
		if (output && row.b < output->ndesktops) {
			bool on = !output->planes[row.b].on;
			if (qoo_plane_set(output, row.b, on) && on && sheet->kind == SHEET_MENU) {
				snprintf(text, sizeof(text), "Drag the empty desktop to move about. "
					"%s and the wheel go closer and further away, and %s+0 shows "
					"all of it.", mod_name(server), mod_name(server));
				qoo_notify_show(server, cursor, "This desktop has no edges now", text);
			}
		}
		break;
	case ACT_DESK_ALL_INFINITE:
		qoo_plane_set_all(server, !qoo_plane_everywhere(server));
		break;
	case ACT_DESK_FIT:
		qoo_plane_toggle(cursor, false);
		break;
	case ACT_DESK_LET:
	case ACT_WIN_LET: {
		/* (For the cursor the row is about; with none, for every agent.) */
		uint32_t who = action == ACT_WIN_LET ? (uint32_t)row.b : row.a;
		struct qoo_grant *to = who ? qoo_grant_for_cursor(server, who) : NULL;
		if (is_lent(server, cursor) || (who && !to)) {
			break;
		} else if (action == ACT_WIN_LET) {
			qoo_window_let(window, to, row.check != 1);
		} else if (output) {
			qoo_desktop_let(output, row.b, to, row.check != 1);
		}
		break;
	}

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
	case ACT_WIN_CLOSE:
		wlr_xdg_toplevel_send_close(window->xdg_toplevel);
		break;
	case ACT_WIN_SEND_DESK:
		qoo_toplevel_send_to_desktop(window, row.b);
		break;
	case ACT_WIN_SEND_SCREEN:
		if (output) {
			qoo_toplevel_send_to_output(window, output);
		}
		break;
	case ACT_WIN_SEEN:
		qoo_audience_turn(server, (uint32_t)row.b, window->id);
		break;
	case ACT_SEEN_REST:
		qoo_audience_turn(server, (uint32_t)row.b, 0);
		break;
	case ACT_SEEN_END:
		qoo_audience_close(server, (uint32_t)row.b);
		break;

	case ACT_Q_NAME_SET:
		qoo_cursor_set_name(about, row.value);
		break;
	case ACT_Q_COLOR:
		qoo_cursor_next_color(about);
		break;
	case ACT_Q_REMOVE:
		if (qooer_removable(server, cursor, about)) {
			uint32_t id = about->id;
			qoo_cursor_destroy(about);
			qoo_desktop_forget_cursor(server, id);
		}
		break;
	case ACT_Q_PAUSE:
		if (grant) {
			qoo_grant_set_paused(server, grant, !grant->paused);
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
	case ACT_Q_OPEN:
		if (output) {
			qoo_desktop_set_open(output, row.b, about,
				!qoo_desktop_open_to(output, row.b, about));
		}
		break;
	case ACT_Q_ONLY:
	case ACT_Q_KEEP:
		if (output) {
			int to = action == ACT_Q_KEEP && qoo_cursor_kept(about, output) ? -1 : row.b;
			/* "Only that desktop" means no other screen's either. */
			if (qoo_desktop_keep_to(about, output, to) && to >= 0 && grant &&
					grant->own_cursor) {
				qoo_grant_set_fence(server, grant, output);
			}
		}
		break;
	case ACT_Q_WINDOWS:
		if (grant && grant->own_cursor) {
			qoo_grant_set_all_windows(server, grant, !grant->all_windows);
		}
		break;
	case ACT_Q_END:
		if (grant) {
			qoo_grant_revoke(server, grant);
		}
		break;
	case ACT_Q_ADD:
		qoo_cursor_create(server, NULL, true);
		break;

	case ACT_SET_MOD:
		qoo_setting_set(server, "mod",
			server->mod == WLR_MODIFIER_ALT ? "super" : "alt");
		break;
	case ACT_SET_LOCK: {
		static const int steps[] = {0, 1, 5, 10, 30, 60};
		double minutes = atof(setting_or_env(server, "lock_after", "QOO_LOCK_AFTER"));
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
	case ACT_SET_FULLSCREEN:
		qoo_setting_set(server, "fullscreen",
			server->fullscreen_desktop ? "window" : "desktop");
		break;
	case ACT_SET_KEY:
		/* (An emptied box is a choice too, for "none" or "the usual one": it
		 * is kept, or the config file's would be back next time.) */
		qoo_setting_set(server, row.ref, row.value);
		break;
	case ACT_SET_TO:
		/* (The row carries what a click turns the setting to.) */
		qoo_setting_set(server, row.ref, row.hint);
		break;
	case ACT_SET_BACKDROP:
		qoo_setting_set(server, "backdrop", row.ref);
		qoo_setting_set(server, "wallpaper", "");
		break;
	case ACT_SET_PICTURE: {
		const char *path = row.b >= 0 && row.b < npictures ?
			pictures[row.b].path : "";
		const char *name = strrchr(path, '/');
		if (name && !strcmp(name + 1, row.label)) { // (still the one the row named)
			qoo_setting_set(server, "wallpaper", path);
		}
		break;
	}
	case ACT_SET_FLAG: {
		const char *now = qoo_setting_get(server, row.ref);
		if (row.b) {
			qoo_setting_set(server, row.ref, now && !strcmp(now, "off") ? NULL : "off");
			break;
		}
		qoo_setting_set(server, row.ref, now && !strcmp(now, "on") ? NULL : "on");
		break;
	}
	case ACT_AGENT_SCREEN: {
		const char *now = qoo_setting_get(server, "agent.screen");
		struct qoo_output *next = NULL, *each;
		bool after = !now || !now[0] || !qoo_output_by_name(server, now);
		wl_list_for_each(each, &server->outputs, link) {
			if (after) {
				next = each;
				break;
			}
			after = !strcmp(each->wlr_output->name, now);
		}
		qoo_setting_set(server, "agent.screen",
			next ? next->wlr_output->name : NULL);
		break;
	}
	case ACT_INSTALL_URL:
		if (install && !clean_url(text, sizeof(text), row.value)) {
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
		if (install) {
			install_start(server, install, NULL);
		}
		break;
	case ACT_INSTALL_TASK:
		if (install) {
			/* Its number in the list the adapter printed, to that same
			 * adapter, which knows exactly which task that was. The name is
			 * kept only to mark it in the list next time: a name is never
			 * handed to a new adapter in place of a choice. */
			snprintf(text, sizeof(text), "%d\n", row.b);
			install_say(install, text);
			snprintf(install->task, sizeof(install->task), "%.95s", row.label);
			installs_save(server);
		}
		break;
	case ACT_INSTALL_STOP:
		if (install) {
			install_stop(server, install, false);
		}
		break;
	case ACT_INSTALL_DRAFT:
		if (row.b) {
			snprintf(server->install_draft_url, sizeof(server->install_draft_url),
				"%.255s", row.value);
		} else {
			snprintf(server->install_draft_name, sizeof(server->install_draft_name),
				"%.47s", row.value);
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
		if (row.b >= 0 && row.b < server->ninstall_found) {
			install_add_begin(server, server->install_found[row.b].name,
				server->install_found[row.b].url, server->install_found[row.b].cpi);
		}
		break;
	default:
		break;
	}

	if (cursor->launcher != launcher) {
		return false; // (doing it put this away: its desktop went, say)
	}
	if (!keep) {
		qoo_launcher_close(cursor);
		return false;
	}
	if (!sheet_rebuild(launcher)) {
		qoo_launcher_close(cursor);
		return false;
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
	if (row->kind != ROW_FIELD || !row->dirty || sheet->kind == SHEET_PROMPT) {
		return true;
	}
	row->dirty = false;
	return sheet_run(launcher, row->action, row);
}

static void sheet_show(struct qoo_launcher *launcher, int index) {
	struct qoo_sheet *sheet = launcher->sheet;
	if (index < 0 || index >= sheet->nrows) {
		return;
	}
	struct sheet_row *row = &sheet->rows[index];
	if (row->y < sheet->scroll) {
		sheet->scroll = row->y;
	} else if (row->y + row->h > sheet->scroll + sheet->ch) {
		sheet->scroll = row->y + row->h - sheet->ch;
	}
}

static void sheet_step(struct qoo_launcher *launcher, int by) {
	struct qoo_sheet *sheet = launcher->sheet;
	int index = sheet->selected;
	for (int tries = 0; tries < sheet->nrows; tries++) {
		index += by;
		if (index < 0) index = sheet->nrows - 1;
		if (index >= sheet->nrows) index = 0;
		if (row_selectable(&sheet->rows[index])) {
			sheet->selected = index;
			if (sheet->rows[index].kind == ROW_SNAP && sheet->rows[index].b < 0) {
				sheet->rows[index].b = 0;
			}
			sheet_show(launcher, index);
			return;
		}
	}
}

static void sheet_set_page(struct qoo_launcher *launcher, int page) {
	struct qoo_sheet *sheet = launcher->sheet;
	sheet->page = (page % PAGE_COUNT + PAGE_COUNT) % PAGE_COUNT;
	npictures = -1;
	sheet->scroll = 0;
	sheet->selected = -1;
	sheet_rebuild(launcher);
	sheet->selected = -1;
	qoo_sheet_render(launcher);
}

bool qoo_sheet_key(struct qoo_launcher *launcher, xkb_keysym_t sym,
		const char *text) {
	struct qoo_sheet *sheet = launcher->sheet;
	struct sheet_row *row = sheet->selected >= 0 && sheet->selected < sheet->nrows ?
		&sheet->rows[sheet->selected] : NULL;
	bool field = row && row->kind == ROW_FIELD;
	size_t len = field ? strlen(row->value) : 0;
	switch (sym) {
	case XKB_KEY_Escape:
		qoo_launcher_close(launcher->cursor);
		return false;
	case XKB_KEY_Return:
	case XKB_KEY_KP_Enter:
		if (!row) {
			return true;
		}
		row->dirty = false;
		return sheet_run(launcher, row->action, row);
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
		if (row && row->kind == ROW_SNAP) {
			row->b = ((row->b < 0 ? 0 : row->b) +
				(sym == XKB_KEY_Right ? 1 : SNAP_CELLS - 1)) % SNAP_CELLS;
		} else if (sheet->kind == SHEET_SETTINGS && !field) {
			sheet_set_page(launcher, sheet->page + (sym == XKB_KEY_Right ? 1 : -1));
			return true;
		}
		break;
	case XKB_KEY_Page_Down:
	case XKB_KEY_Page_Up:
		qoo_sheet_scroll(launcher, sym == XKB_KEY_Page_Down ? 6 : -6);
		return true;
	case XKB_KEY_Delete:
		/* (Not from a box being typed in, where it would be meant for the
		 * text: "Remove" is a click there.) */
		if (row && row->tail_action && !field) {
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
			if (text[0] == ' ' && row) {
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
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		if (at >= row->y && at < row->y + row->h) {
			return i;
		}
	}
	return -1;
}

static int sheet_page_at(struct qoo_sheet *sheet, double x, double y) {
	if (sheet->kind != SHEET_SETTINGS || x < 8 || x >= SIDEBAR_W || y < 50) {
		return -1;
	}
	int page = ((int)y - 50) / ITEM_H;
	return page < PAGE_COUNT ? page : -1;
}

static int snap_cell_at(struct qoo_sheet *sheet, struct sheet_row *row, double x,
		double y) {
	for (int cell = 0; cell < SNAP_CELLS; cell++) {
		int cx, cy;
		snap_cell_box(sheet, cell, &cx, &cy);
		double rx = x - sheet->cx, ry = y - sheet->cy + sheet->scroll - row->y;
		if (rx >= cx - 2 && rx < cx + SNAP_CELL_W + 3 && ry >= cy - 4 &&
				ry < cy + SNAP_CELL_H + 4) {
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
	int page = sheet_page_at(sheet, x, y);
	if (page >= 0) {
		sheet_set_page(launcher, page);
		return;
	}
	int index = sheet_row_at(launcher, x, y);
	if (index < 0 || !row_selectable(&sheet->rows[index])) {
		return;
	}
	struct sheet_row *row = &sheet->rows[index];
	sheet->selected = index;
	if (row->tail_action && x >= sheet->cx + sheet->cw - 8 - TAIL_W) {
		sheet_run(launcher, row->tail_action, row);
	} else if (row->kind == ROW_SNAP) {
		int cell = snap_cell_at(sheet, row, x, y);
		if (cell >= 0) {
			row->b = cell;
			sheet_run(launcher, row->action, row);
		}
	} else if (row->kind == ROW_FIELD) {
		qoo_sheet_render(launcher); // typing goes here now
	} else {
		sheet_run(launcher, row->action, row);
	}
}

void qoo_sheet_motion(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_sheet *sheet = launcher->sheet;
	double x = lx - launcher->x, y = ly - launcher->y;
	int index = sheet_row_at(launcher, x, y);
	if (index >= 0 && !row_selectable(&sheet->rows[index])) {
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
		}
	}
	if (changed) {
		qoo_sheet_render(launcher);
	}
}

void qoo_sheet_scroll(struct qoo_launcher *launcher, int rows) {
	struct qoo_sheet *sheet = launcher->sheet;
	int max = sheet->content_h - sheet->ch;
	int scroll = sheet->scroll + rows * ITEM_H;
	if (scroll > max) scroll = max;
	if (scroll < 0) scroll = 0;
	if (scroll != sheet->scroll) {
		sheet->scroll = scroll;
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
	if (sheet->timer) {
		wl_event_source_remove(sheet->timer);
	}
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
	sheet->ax = (int)cursor->wlr_cursor->x;
	sheet->ay = (int)cursor->wlr_cursor->y;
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

static void sheet_prompt(struct qoo_cursor *cursor, const char *title,
		const char *value, const char *hint, const char *note,
		const struct sheet_row *like) {
	struct sheet_row keep = *like;
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_PROMPT);
	if (!sheet) {
		return;
	}
	snprintf(sheet->title, sizeof(sheet->title), "%s", title);
	struct sheet_row *row = add_field(sheet, "text", "", value, hint, keep.action);
	row->a = keep.a;
	row->b = keep.b;
	snprintf(row->ref, sizeof(row->ref), "%s", keep.ref);
	add_text(sheet, note);
	sheet->selected = 0;
	qoo_sheet_render(sheet->launcher);
}

void qoo_menu_desktop(struct qoo_cursor *cursor, struct qoo_output *output,
		int desktop) {
	if (is_lent(cursor->server, cursor)) {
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

void qoo_menu_window(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_WINDOW;
		sheet->window = toplevel->id;
		sheet_finish(cursor, sheet);
	}
}

void qoo_menu_qooer(struct qoo_cursor *cursor, struct qoo_cursor *about) {
	if (is_lent(cursor->server, cursor)) {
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
	if (is_lent(server, cursor)) {
		return;
	}
	if (open_windows(server) == 0) {
		wl_display_terminate(server->display);
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_MENU);
	if (sheet) {
		sheet->menu = MENU_QUIT;
		if (!sheet_rebuild(sheet->launcher)) {
			return;
		}
		sheet->selected = 1;
		qoo_sheet_render(sheet->launcher);
	}
}

void qoo_menu_panel(struct qoo_cursor *cursor, struct qoo_output *output) {
	if (is_lent(cursor->server, cursor)) {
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
	struct qoo_server *server = cursor->server;
	if (is_lent(server, cursor)) {
		return;
	}
	struct qoo_sheet *sheet = sheet_open(cursor, SHEET_SETTINGS);
	if (!sheet) {
		return;
	}
	for (int p = 0; p < PAGE_COUNT && page; p++) {
		if (!strcmp(page, page_ids[p])) {
			sheet->page = p;
		}
	}
	sheet->timer = wl_event_loop_add_timer(server->loop, sheet_handle_timer, sheet);
	wl_event_source_timer_update(sheet->timer, 1500);
	sheet_finish(cursor, sheet);
}

/* ---- for the control socket ---------------------------------------------- */

void qoo_sheet_describe(struct qoo_launcher *launcher, FILE *out) {
	struct qoo_sheet *sheet = launcher->sheet;
	static const char *const kinds[] = {"menu", "prompt", "settings"};
	static const char *const rows[] = {"header", "text", "separator", "item",
		"field", "snap"};
	fprintf(out, "{\"cursor\":%u,\"kind\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
		"\"height\":%d,\"selected\":%d,\"title\":", launcher->cursor->id,
		kinds[sheet->kind], launcher->x, launcher->y, launcher->width,
		launcher->height, sheet->selected);
	qoo_json_string(out, sheet->title);
	if (sheet->kind == SHEET_SETTINGS) {
		fprintf(out, ",\"page\":\"%s\",\"pages\":[", page_ids[sheet->page]);
		for (int p = 0; p < PAGE_COUNT; p++) {
			fprintf(out, "%s{\"id\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
				"\"height\":%d}", p ? "," : "", page_ids[p], launcher->x + 10,
				launcher->y + 50 + p * ITEM_H, SIDEBAR_W - 14, ITEM_H);
		}
		fputc(']', out);
	}
	fputs(",\"rows\":[", out);
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *row = &sheet->rows[i];
		int y = sheet->cy + row->y - sheet->scroll;
		bool visible = y >= sheet->cy && y + row->h <= sheet->cy + sheet->ch;
		fprintf(out, "%s{\"kind\":\"%s\",\"id\":", i ? "," : "", rows[row->kind]);
		qoo_json_string(out, row->id);
		fputs(",\"label\":", out);
		qoo_json_string(out, row->label);
		fputs(",\"value\":", out);
		qoo_json_string(out, row->value);
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"visible\":%s,"
			"\"enabled\":%s", launcher->x + sheet->cx, launcher->y + y, sheet->cw,
			row->h, visible ? "true" : "false", row->disabled ? "false" : "true");
		if (row->check >= 0) {
			fprintf(out, ",\"on\":%s", row->check ? "true" : "false");
		}
		if (row->tail[0]) {
			fprintf(out, ",\"tail\":{\"label\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
				"\"height\":%d}", row->tail,
				launcher->x + sheet->cx + sheet->cw - 8 - TAIL_W, launcher->y + y,
				TAIL_W, row->h);
		}
		if (row->kind == ROW_SNAP) {
			fputs(",\"cells\":[", out);
			for (int cell = 0; cell < SNAP_CELLS; cell++) {
				int cx, cy;
				snap_cell_box(sheet, cell, &cx, &cy);
				fprintf(out, "%s{\"tile\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,"
					"\"height\":%d}", cell ? "," : "",
					qoo_tile_name(snap_cells[cell]), launcher->x + sheet->cx + cx,
					launcher->y + y + cy, SNAP_CELL_W, SNAP_CELL_H);
			}
			fputc(']', out);
		}
		fputc('}', out);
	}
	fputs("]}", out);
}
