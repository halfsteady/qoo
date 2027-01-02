/*
 * What is drawn around a window: a line in the colour of whoever is in it, with a shadow
 * behind that; its title, a mark for everybody who is in it, and its buttons. An app that
 * draws its own title bar knows nothing of who is in it, or of what was said of the window
 * here: that is on a tab at its top left corner then, a part of that line, where the bar
 * of any other window has the same.
 *
 * The corners are round. They are pictures of a corner of the frame that lie over what the
 * app has drawn: no more of it is behind them than a few points of its own corner, and
 * nothing has to be cut out of it. Where the app has a round corner itself, ours goes
 * around that, and is as round as it takes.
 */
#include <math.h>
#include <pango/pango.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <drm_fourcc.h>
#include <wlr/render/wlr_texture.h>

#include "shell.h"

#define FONT "Sans 10"
#define FONT_TAB "Sans 9"
#define MARK 16      // a mark, each way
#define MARK_GAP 4
#define TAB_ABOVE 22 // as much of a tab as is above the frame
#define TAB_IN 10    // and how far it is from the corner
#define TAB_FOOT 6   // it widens so much to the right, where it stands on the frame
#define TAB_CHIP 26  // as much of it as is one person's
#define TAB_HANGS 6  // as much of a mark as hangs down into the window, where nothing is above it
#define APP_ROUND 12 // the corner of an app that did not show which it has
#define APP_MOST 32  // no app rounds off more than that (a window of a Mac comes near it)

static const float color_bar[4] = {0.15f, 0.16f, 0.19f, 1.0f};
static const float color_bar_active[4] = {0.21f, 0.22f, 0.27f, 1.0f};
static const float color_edge[4] = {0.31f, 0.32f, 0.37f, 1.0f};   // of a window nobody is in
static const float color_lining[4] = {0.07f, 0.07f, 0.09f, 1.0f}; // within somebody's line
static const float color_title[4] = {0.92f, 0.93f, 0.95f, 1.0f};
static const float color_title_dim[4] = {0.60f, 0.62f, 0.66f, 1.0f};
static const float color_said[4] = {0.70f, 0.72f, 0.77f, 1.0f};
static const float color_hangs[4] = {1.0f, 0.77f, 0.42f, 1.0f}; // (it does not respond)
static const float color_ink[4] = {0.05f, 0.05f, 0.07f, 1.0f}; // (as a pointer's name has it)

static void paint(cairo_t *cr, const float color[4], double alpha) {
	cairo_set_source_rgba(cr, color[0], color[1], color[2], color[3] * alpha);
}

/* A picture for one of its nodes that others may show too. It is held on to, so that it can
 * be copied: the scene lets go of it once it has been drawn. */
static void show_kept(struct wlr_scene_buffer *node, struct wlr_buffer **held,
		struct wlr_buffer *buffer) {
	qoo_scene_set_buffer(node, buffer);
	if (buffer) {
		wlr_buffer_lock(buffer);
	}
	wlr_buffer_unlock(*held);
	*held = buffer;
}

/* A new one, for that node only. */
static void show(struct wlr_scene_buffer *node, struct wlr_buffer **held,
		struct wlr_buffer *buffer) {
	show_kept(node, held, buffer);
	if (buffer) {
		wlr_buffer_drop(buffer);
	}
}

/* ---- how all of them look -------------------------------------------------- */

static struct qoo_look look = {.bar = 28, .round = 10, .ring = 2, .shadows = true};

const struct qoo_look *qoo_look(void) {
	return &look;
}

/* Which of these words a setting has; the first, if none of them. */
static int word_of(const char *setting, const char *const *words) {
	const char *value = getenv(setting);
	for (int i = 0; value && words[i]; i++) {
		if (!strcmp(value, words[i])) {
			return i;
		}
	}
	return 0;
}

void qoo_look_read(void) {
	static const char *const bars[] = {"regular", "compact", "large", NULL};
	static const char *const corners[] = {"round", "slight", "square", NULL};
	static const char *const accents[] = {"regular", "subtle", "strong", NULL};
	static const char *const shadows[] = {"on", "off", NULL};
	static const char *const sides[] = {"right", "left", NULL};
	look = (struct qoo_look){
		.bar = (int[]){28, 24, 34}[word_of("QOO_TITLE_BARS", bars)],
		.round = (int[]){10, 5, 0}[word_of("QOO_CORNERS", corners)],
		.ring = (int[]){2, 1, 3}[word_of("QOO_ACCENT", accents)],
		.shadows = !word_of("QOO_SHADOWS", shadows),
		.left = word_of("QOO_TITLE_BUTTONS", sides),
	};
}

void qoo_look_changed(struct qoo_server *server) {
	struct qoo_look was = look;
	qoo_look_read();
	if (!memcmp(&was, &look, sizeof(was))) {
		return;
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		qoo_toplevel_relook(toplevel, look.bar - was.bar);
	}
	qoo_plane_touch_all(server); // (and whoever looks at a copy of them)
	qoo_audience_touch(server);
}

/* ---- the buttons ----------------------------------------------------------- */

struct controls {
	bool plane;  // (an infinite desktop has nothing to fill: there it is two of them)
	bool active;
	bool left;   // the end of the bar they are at
	int height;
	struct {
		float color[4]; // of whoever is on it
		int on;         // 1: they are; 2: and press it
	} at[3];
};

/* Title bar buttons are dropped on windows too narrow to hold them. */
bool qoo_frame_has_controls(struct qoo_toplevel *toplevel) {
	return qoo_toplevel_titlebar(toplevel) > 0 && toplevel->content_w >= 170;
}

/* The one so many places from the left: the one that closes it is at the end of the bar. */
static enum qoo_control control_at(bool left, bool plane, int place) {
	static const enum qoo_control all[2][2][3] = {
		{{QOO_CONTROL_MINIMIZE, QOO_CONTROL_MAXIMIZE, QOO_CONTROL_CLOSE},
			{QOO_CONTROL_NONE, QOO_CONTROL_MINIMIZE, QOO_CONTROL_CLOSE}},
		{{QOO_CONTROL_CLOSE, QOO_CONTROL_MINIMIZE, QOO_CONTROL_MAXIMIZE},
			{QOO_CONTROL_CLOSE, QOO_CONTROL_MINIMIZE, QOO_CONTROL_NONE}},
	};
	return all[left][plane][place];
}

/* The one that is so far from the left edge of what is in the window; or none. */
enum qoo_control qoo_frame_control_at(struct qoo_toplevel *toplevel, double x) {
	x -= look.left ? 0 : toplevel->content_w - 3 * QOO_CONTROL_WIDTH;
	return !qoo_frame_has_controls(toplevel) || x < 0 || x >= 3 * QOO_CONTROL_WIDTH ?
		QOO_CONTROL_NONE : control_at(look.left, toplevel->controls_plane,
			(int)(x / QOO_CONTROL_WIDTH));
}

static void controls_draw(cairo_t *cr, const void *with) {
	static const float red[4] = {0.87f, 0.27f, 0.25f, 1}, white[4] = {1, 1, 1, 1};
	const struct controls *controls = with;
	const double half = 4.5, cy = controls->height / 2.0;
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	for (int i = 0; i < 3; i++) {
		enum qoo_control what = control_at(controls->left, controls->plane, i);
		int on = controls->at[i].on;
		double cx = (i + 0.5) * QOO_CONTROL_WIDTH;
		if (what == QOO_CONTROL_NONE) {
			continue;
		}
		if (on) {
			bool close = what == QOO_CONTROL_CLOSE;
			qoo_rounded_rect(cr, cx - 13, cy - 10, 26, 20, 5);
			paint(cr, close ? red : controls->at[i].color, close ? (on > 1 ? 1 : 0.8) :
				on > 1 ? 0.7 : 0.35);
			cairo_fill(cr);
		}
		paint(cr, on ? white : controls->active ? color_title : color_title_dim, 1);
		cairo_set_line_width(cr, 1.4);
		if (what == QOO_CONTROL_MINIMIZE) {
			cairo_move_to(cr, cx - half, cy + 3.5);
			cairo_line_to(cr, cx + half, cy + 3.5);
		} else if (what == QOO_CONTROL_MAXIMIZE) {
			qoo_rounded_rect(cr, cx - half, cy - half, 2 * half, 2 * half, 1.5);
		} else {
			cairo_move_to(cr, cx - half, cy - half);
			cairo_line_to(cr, cx + half, cy + half);
			cairo_move_to(cr, cx + half, cy - half);
			cairo_line_to(cr, cx - half, cy + half);
		}
		cairo_stroke(cr);
	}
}

/* With nobody on one of them they are the same picture for all windows. */
static struct wlr_buffer *controls_still(const struct controls *controls) {
	static struct {
		struct wlr_buffer *buffer;
		double scale;
		struct qoo_look look;
	} kept[2][2];
	struct wlr_buffer **buffer = &kept[controls->plane][controls->active].buffer;
	double *scale = &kept[controls->plane][controls->active].scale;
	struct qoo_look *by = &kept[controls->plane][controls->active].look;
	if (!*buffer || *scale != qoo_draw_scale() || by->bar != look.bar || by->left != look.left) {
		if (*buffer) {
			wlr_buffer_unlock(*buffer);
		}
		*scale = qoo_draw_scale();
		*by = look;
		*buffer = qoo_draw_with(3 * QOO_CONTROL_WIDTH, look.bar, controls_draw,
			controls, sizeof(*controls));
		if (*buffer) {
			wlr_buffer_lock(*buffer); // kept for the life of the compositor
			wlr_buffer_drop(*buffer);
		}
	}
	return *buffer;
}

void qoo_frame_controls(struct qoo_toplevel *toplevel) {
	static const struct qoo_part ends[2] = {
		{.kind = QOO_PART_BUTTONS, .side = 1}, {.kind = QOO_PART_BUTTONS}};
	toplevel->controls->node.data = (void *)&ends[look.left];
	struct controls controls = {.plane = toplevel->controls_plane,
		.active = qoo_toplevel_focus_count(toplevel) > 0, .left = look.left, .height = look.bar};
	bool still = true;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->over_window != toplevel->id || !cursor->over_control ||
				cursor->over_control == QOO_CONTROL_HANDOFF) {
			continue;
		}
		int i = control_at(look.left, controls.plane, 0) == cursor->over_control ? 0 :
			control_at(look.left, controls.plane, 1) == cursor->over_control ? 1 : 2;
		int on = cursor->over_pressed ? 2 : 1;
		if (on >= controls.at[i].on) {
			controls.at[i].on = on;
			memcpy(controls.at[i].color, cursor->color, sizeof(cursor->color));
		}
		still = false;
	}
	if (still) {
		qoo_scene_set_buffer(toplevel->controls, controls_still(&controls));
		wlr_buffer_unlock(toplevel->held.controls);
		toplevel->held.controls = NULL;
	} else {
		show(toplevel->controls, &toplevel->held.controls, qoo_draw_with(3 * QOO_CONTROL_WIDTH,
			look.bar, controls_draw, &controls, sizeof(controls)));
	}
}

/* That cursor is on this button of that window now, or on none (NULL). */
void qoo_frame_over(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		enum qoo_control control, bool pressed) {
	uint32_t window = toplevel && control ? toplevel->id : 0, was = cursor->over_window;
	if (window == was && (!window || (control == cursor->over_control &&
			pressed == cursor->over_pressed))) {
		return;
	}
	cursor->over_window = window;
	cursor->over_control = control;
	cursor->over_pressed = pressed;
	struct qoo_toplevel *left = was && was != window ?
		qoo_toplevel_by_id(cursor->server, was) : NULL;
	if (left) {
		qoo_frame_controls(left);
		qoo_handoff_draw(left);
	}
	if (window) {
		qoo_frame_controls(toplevel);
		qoo_handoff_draw(toplevel);
	}
}

/* ---- what is said of it ---------------------------------------------------- */

static void add(char *said, size_t size, const char *more) {
	size_t length = strlen(said);
	snprintf(said + length, size - length, "%s%s", length ? "  ·  " : "", more);
}

/* What whoever looks at it should know of it, before what it calls itself: a long title
 * cannot push that out. "" for most. */
static void said_of(struct qoo_toplevel *toplevel, char *said, size_t size) {
	char part[160];
	said[0] = '\0';
	if (!qoo_responds(toplevel)) {
		add(said, size, "Not responding");
	}
	if (toplevel->started_by[0]) {
		snprintf(part, sizeof(part), "Started by %.40s", toplevel->started_by);
		add(said, size, part);
	}
	/* (An app of ours that is only for whoever opened it, as the list of widgets is, says
	 * so only once somebody else was let in.) */
	struct qoo_access access;
	qoo_window_told(toplevel, &access);
	if (toplevel->hands && !toplevel->widget && access.limited) {
		access.everyone = QOO_UNSAID;
	}
	if (qoo_access_counts(toplevel->server, &access)) {
		char to[80];
		qoo_access_words(toplevel->server, &access, to, sizeof(to));
		snprintf(part, sizeof(part), "%s%s", to, strlen(to) + 1 == sizeof(to) ? "…" : "");
		add(said, size, part);
	}
	if (toplevel->seen_by[0]) {
		snprintf(part, sizeof(part), "Seen by %s", toplevel->seen_by);
		add(said, size, part);
	}
	if (toplevel->on_top) {
		add(said, size, "On top");
	}
	if (toplevel->sticky) {
		add(said, size, "On every desktop");
	}
}

struct title {
	float color[4], said[4];
	int said_w, name_x, name_w; // (0: no room for that)
	char words[]; // what is said of it, and after that its title
};

static void title_draw(cairo_t *cr, const void *with) {
	const struct title *title = with;
	const char *name = title->words + strlen(title->words) + 1;
	if (title->said_w) {
		qoo_text_draw(cr, FONT, title->words, 0, 0, title->said_w, title->said);
	}
	if (title->name_w) {
		qoo_text_name(cr, FONT, name, title->name_x, 0, title->name_w, title->color);
	}
}

/* How much of the bar the buttons take, at that end. */
static int controls_room(struct qoo_toplevel *toplevel, bool left) {
	return !qoo_frame_has_controls(toplevel) || look.left != left ? 0 :
		(left && toplevel->controls_plane ? 2 : 3) * QOO_CONTROL_WIDTH;
}

/* From `x` on, in as much as there is to its right. */
static void title_put(struct qoo_toplevel *toplevel, const char *said, int x) {
	int room = toplevel->content_w + QOO_BORDER - x - 8 -
		controls_room(toplevel, false);
	struct wlr_buffer *buffer = NULL;
	if (qoo_toplevel_titlebar(toplevel) > 0 && room >= 24) {
		const char *name = qoo_toplevel_title(toplevel);
		size_t size = sizeof(struct title) + strlen(said) + strlen(name) + 2;
		struct title *title = calloc(1, size);
		int height = 0, said_h = 0;
		if (!title) {
			return;
		}
		strcpy(title->words, said);
		strcpy(title->words + strlen(said) + 1, name);
		memcpy(title->color, qoo_toplevel_focus_count(toplevel) > 0 ? color_title :
			color_title_dim, sizeof(title->color));
		memcpy(title->said, qoo_responds(toplevel) ? color_said : color_hangs,
			sizeof(title->said));
		if (said[0]) {
			qoo_text_size(FONT, said, room, &title->said_w, &said_h);
			title->name_x = title->said_w + 14;
		}
		qoo_text_size(FONT, name, 0, &title->name_w, &height);
		if (title->name_w > room - title->name_x) {
			title->name_w = room - title->name_x >= 24 ? room - title->name_x : 0;
		}
		height = height > said_h ? height : said_h;
		buffer = qoo_draw_with(title->name_w ? title->name_x + title->name_w : title->said_w,
			height, title_draw, title, size);
		free(title);
		wlr_scene_node_set_position(&toplevel->title->node, x,
			QOO_BORDER + (look.bar - height) / 2);
	}
	show(toplevel->title, &toplevel->held.title, buffer);
}

/* ---- who is in it ---------------------------------------------------------- */

struct marks {
	enum qoo_marks way;
	float edge[4], face[4], tells[4];
	int width, height, count, more, said_x;
	struct {
		float color[4];
		char text[8];
	} mark[QOO_MARKS_MOST];
	char said[]; // (on a tab only)
};

/* As much of a name as a mark has room for: how it begins, or a number. */
static void letter_of(const char *name, char *text, size_t size) {
	size_t digits = strspn(name, "0123456789");
	if (digits) {
		snprintf(text, size, "%.*s", digits > 2 ? 2 : (int)digits, name);
		return;
	}
	gunichar first = g_utf8_get_char_validated(name, -1);
	int length = first == (gunichar)-1 || first == (gunichar)-2 || !first ? 0 :
		g_unichar_to_utf8(g_unichar_toupper(first), text);
	text[length] = '\0';
}

static void mark_draw(cairo_t *cr, const char *text, double x, double y) {
	int w, h;
	qoo_text_size("Sans Bold 8", text, 0, &w, &h);
	qoo_text_draw(cr, "Sans Bold 8", text, x + (MARK - w) / 2.0, y + (MARK - h) / 2.0, 0,
		color_ink);
}

/* The outline of a tab that is `w` wide and stands on the frame at TAB_ABOVE, so much
 * within its edge. */
static void tab_path(cairo_t *cr, double left, double w, double in, double foot) {
	const double r = 8 - in, h = TAB_ABOVE;
	cairo_new_path(cr);
	cairo_move_to(cr, left, foot);
	cairo_arc(cr, left + r, in + r, r, M_PI, 1.5 * M_PI);
	cairo_arc(cr, w - in - r, in + r, r, 1.5 * M_PI, 2 * M_PI);
	cairo_arc_negative(cr, w + TAB_FOOT, h - TAB_FOOT, TAB_FOOT + in, M_PI, M_PI / 2);
	cairo_line_to(cr, w + TAB_FOOT, foot);
	cairo_close_path(cr);
}

/* It is as solid as the line it stands on, and that is a part of it: in each one's colour
 * as far as they are named there. */
static void tab_draw(cairo_t *cr, const struct marks *marks) {
	int w = marks->width - TAB_FOOT, h = marks->height, x = 0;
	bool anybody = marks->count > 0;
	tab_path(cr, 0, w, 0, h);
	paint(cr, marks->edge, 1);
	cairo_fill_preserve(cr);
	cairo_save(cr);
	cairo_clip(cr);
	for (int i = 0; i < marks->count; i++, x += TAB_CHIP) {
		cairo_rectangle(cr, x, 0, i + 1 < marks->count || marks->more || marks->said[0] ?
			TAB_CHIP : w, h);
		paint(cr, marks->mark[i].color, 1);
		cairo_fill(cr);
		mark_draw(cr, marks->mark[i].text, x + (TAB_CHIP - MARK) / 2.0,
			1 + (TAB_ABOVE - MARK) / 2.0);
	}
	cairo_restore(cr);
	if (marks->more || marks->said[0]) {
		/* (With nobody in it the frame is of that colour as well: it has no floor.) */
		double in = anybody ? look.ring : 1;
		if (anybody) {
			cairo_rectangle(cr, x, in, w - x - in, TAB_ABOVE - in);
			cairo_clip(cr);
		}
		tab_path(cr, anybody ? 0 : in, w, in, h);
		paint(cr, marks->face, 1);
		cairo_fill(cr);
		cairo_reset_clip(cr);
	}
	int tw, th;
	if (marks->more) {
		char more[16];
		snprintf(more, sizeof(more), "+%d", marks->more);
		qoo_text_size("Sans Bold 8", more, 0, &tw, &th);
		qoo_text_draw(cr, "Sans Bold 8", more, x + (TAB_CHIP - tw) / 2.0,
			1 + (TAB_ABOVE - th) / 2.0, 0, color_said);
	}
	if (marks->said[0]) {
		qoo_text_size(FONT_TAB, marks->said, 0, &tw, &th);
		qoo_text_draw(cr, FONT_TAB, marks->said, marks->said_x, 1 + (TAB_ABOVE - th) / 2.0,
			w - marks->said_x - 7, marks->tells);
	}
}

static void marks_draw(cairo_t *cr, const void *with) {
	const struct marks *marks = with;
	int h = marks->height, x = 0, y = 0;
	if (marks->way == QOO_MARKS_TAB) {
		tab_draw(cr, marks);
		return;
	}
	for (int i = 0; i < marks->count; i++, x += MARK + MARK_GAP) {
		if (marks->way == QOO_MARKS_HANG) {
			qoo_rounded_rect(cr, x, -8, MARK, h + 8, 4);
		} else {
			qoo_rounded_rect(cr, x, y, MARK, MARK, 4);
		}
		paint(cr, marks->mark[i].color, 1);
		cairo_fill(cr);
		if (marks->way != QOO_MARKS_HANG) {
			mark_draw(cr, marks->mark[i].text, x, y);
		}
	}
	if (marks->more && marks->way != QOO_MARKS_HANG) {
		char more[16];
		snprintf(more, sizeof(more), "+%d", marks->more);
		int tw, th;
		qoo_text_size("Sans Bold 8", more, 0, &tw, &th);
		qoo_text_draw(cr, "Sans Bold 8", more, x, y + (MARK - th) / 2.0, 0, color_said);
	}
}

/* In the bar qoo draws; or on a tab above the frame of an app that draws its own; or, if
 * there is no room above that, at the very top of it: no app has anything there. */
static enum qoo_marks way_of(struct qoo_toplevel *toplevel) {
	if (toplevel->widget || toplevel->fullscreen) {
		return QOO_MARKS_NONE;
	} else if (toplevel->ssd) {
		return QOO_MARKS_BAR;
	} else if (toplevel->tile != QOO_TILE_NONE) {
		return QOO_MARKS_HANG;
	}
	return toplevel->output && !qoo_toplevel_on_plane(toplevel) &&
		toplevel->tree->node.y - TAB_ABOVE < toplevel->output->usable.y ?
		QOO_MARKS_HANG : QOO_MARKS_TAB;
}

/* They are drawn, and the title after them. */
static void marks_put(struct qoo_toplevel *toplevel) {
	char said[640];
	said_of(toplevel, said, sizeof(said));
	toplevel->marks_way = way_of(toplevel);
	enum qoo_marks way = toplevel->marks_way;
	size_t size = sizeof(struct marks) + (way == QOO_MARKS_TAB ? strlen(said) : 0) + 1;
	struct marks *marks = calloc(1, size);
	if (!marks) {
		return;
	}
	marks->way = way;
	int all = qoo_toplevel_focus_count(toplevel);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->focus == toplevel && marks->count < QOO_MARKS_MOST) {
			memcpy(marks->mark[marks->count].color, cursor->color, sizeof(cursor->color));
			letter_of(qoo_cursor_called(cursor), marks->mark[marks->count].text,
				sizeof(marks->mark[0].text));
			marks->count++;
		}
	}
	marks->more = all - marks->count;
	marks->width = marks->count ? marks->count * (MARK + MARK_GAP) - MARK_GAP : 0;
	marks->height = MARK;
	if (marks->more) {
		marks->width += MARK_GAP + 20;
	}
	int x = QOO_BORDER + 6 + controls_room(toplevel, true),
		y = QOO_BORDER + (look.bar - MARK) / 2;
	if (way == QOO_MARKS_TAB && (marks->count || said[0])) {
		strcpy(marks->said, said);
		memcpy(marks->edge, all ? toplevel->frame_color : color_edge, sizeof(marks->edge));
		memcpy(marks->face, all ? color_bar_active : color_bar, sizeof(marks->face));
		memcpy(marks->tells, qoo_responds(toplevel) ? color_said : color_hangs,
			sizeof(marks->tells));
		marks->width = (marks->count + (marks->more > 0)) * TAB_CHIP;
		if (said[0]) {
			int tw, th;
			qoo_text_size(FONT_TAB, said, 0, &tw, &th);
			marks->said_x = marks->width + 9;
			marks->width = marks->said_x + tw + 10;
		}
		int most = toplevel->content_w + 2 * QOO_BORDER - 2 * TAB_IN - TAB_FOOT;
		marks->width = (marks->width < most ? marks->width : most) + TAB_FOOT;
		marks->height = TAB_ABOVE + (all ? look.ring : 1);
		x = TAB_IN;
		y = -TAB_ABOVE;
	} else if (way == QOO_MARKS_HANG) {
		marks->height = QOO_BORDER + TAB_HANGS;
		y = 0;
	}
	bool any = way != QOO_MARKS_NONE && marks->width > 0;
	struct wlr_scene_node *node = &toplevel->marks->node;
	if (!any) { // (they go first, or come last: what is not there can be changed for nothing)
		wlr_scene_node_set_enabled(node, false);
	}
	wlr_scene_node_set_position(node, x - QOO_BORDER, y - QOO_BORDER - toplevel->title_h);
	show(toplevel->marks, &toplevel->held.marks, any ? qoo_draw_with(marks->width,
		marks->height, marks_draw, marks, size) : NULL);
	wlr_scene_node_set_enabled(node, any);
	title_put(toplevel, said, x + (any && way == QOO_MARKS_BAR ? marks->width + 8 : 2));
	free(marks);
}

/* Where the tab is, or what hangs down, among the windows. False: there is none. */
bool qoo_frame_tab(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	struct wlr_scene_node *node = &toplevel->marks->node;
	if (toplevel->marks_way == QOO_MARKS_BAR || !node->enabled) {
		return false;
	}
	*box = (struct wlr_box){toplevel->tree->node.x + node->x + QOO_BORDER,
		toplevel->tree->node.y + node->y + QOO_BORDER + toplevel->title_h};
	qoo_buffer_size(toplevel->marks->buffer, &box->width, &box->height);
	if (toplevel->marks_way == QOO_MARKS_TAB) { // (less what it stands on)
		box->width -= TAB_FOOT;
		box->height = TAB_ABOVE;
	}
	return true;
}

/* ---- what of it is behind the window ---------------------------------------- */

/* Its shadow, its line and lining, and its bar are in a tree of their own. What is said of a
 * part that can be seen has the scene work out again what can be seen of everything there is,
 * and somebody who goes to another window changes some thirty things about each of the two. So
 * that tree is off while they are, and the scene works it out twice. (Nothing of the app's is
 * in it, and no picture is drawn meanwhile.) */
static void behind_off(struct qoo_toplevel *toplevel) {
	wlr_scene_node_set_enabled(&toplevel->behind->node, false);
}

static void behind_on(struct qoo_toplevel *toplevel) {
	if (!toplevel->behind_waits) {
		wlr_scene_node_set_enabled(&toplevel->behind->node, true);
	}
}

/* ---- its edges -------------------------------------------------------------- */

/* A part of the frame. It remembers its colour, for a copy that is drawn of it while it is
 * hidden itself. */
static void part_paint(struct qoo_toplevel *toplevel, struct wlr_scene_rect *part,
		const float *color) {
	static const float none[4] = {0};
	((struct qoo_part *)part->node.data)->color = color;
	wlr_scene_rect_set_color(part, toplevel->hidden ? none : color);
}

/* One of the corners of a frame, as big each way as it is round. Behind a round corner of
 * the app's it is filled up to there. */
struct corner {
	float ring[4], lining[4];
	int round, size, thick;
	bool right, bottom, under;
};

static void corner_draw(cairo_t *cr, const void *with) {
	const struct corner *corner = with;
	const double r = corner->round, size = corner->size;
	cairo_translate(cr, corner->right ? size : 0, corner->bottom ? size : 0);
	cairo_scale(cr, corner->right ? -1 : 1, corner->bottom ? -1 : 1);
	cairo_set_fill_rule(cr, CAIRO_FILL_RULE_EVEN_ODD);
	/* (Two edges that meet are not both let through: the lining goes on under the line.) */
	double from = corner->thick < QOO_BORDER ? corner->thick - 0.5 : 0;
	qoo_rounded_rect(cr, from, from, 2 * size + 2 * r, 2 * size + 2 * r, r - from);
	if (!corner->under) {
		qoo_rounded_rect(cr, QOO_BORDER, QOO_BORDER, 2 * size + 2 * r, 2 * size + 2 * r,
			r - QOO_BORDER);
	}
	paint(cr, corner->thick < QOO_BORDER ? corner->lining : corner->ring, 1);
	cairo_fill(cr);
	qoo_rounded_rect(cr, 0, 0, 2 * size + 2 * r, 2 * size + 2 * r, r);
	qoo_rounded_rect(cr, corner->thick, corner->thick, 2 * size + 2 * r, 2 * size + 2 * r,
		r - corner->thick);
	paint(cr, corner->ring, 1);
	cairo_fill(cr);
}

/* What is within the frame there is the app's to click on. */
static bool corner_hit(struct wlr_scene_buffer *buffer, double *sx, double *sy) {
	const struct qoo_part *is = buffer->node.data;
	const double r = is->cut[0];
	double x = is->side & 1 ? buffer->dst_width - *sx : *sx,
		y = is->side & 2 ? buffer->dst_height - *sy : *sy;
	return x < QOO_BORDER || y < QOO_BORDER ||
		(x < r && y < r && hypot(r - x, r - y) > r - QOO_BORDER);
}

/* One end of the first or last line of what is in a window: how much can be seen through,
 * for each half point of it from the corner on. */
struct glance {
	int x, y;         // where that is, from the corner of its surface
	bool right;       // it is the right end
	double clear[2 * APP_MOST];
	double in;        // so far within the window is the line of points that was looked at
};

/* (A window can be made of several of them: an app that shows pictures may have those on
 * one of their own, over an empty one.) */
static void glance_at(struct wlr_surface *surface, int sx, int sy, void *data) {
	struct glance *glance = data;
	struct wlr_texture *texture = surface->buffer ? surface->buffer->texture : NULL;
	int w = surface->current.width, h = surface->current.height;
	int x = glance->x - sx, y = glance->y - sy;
	struct wlr_fbox src;
	if (!texture || w <= 0 || h <= 0 || y < 0 || y >= h ||
			surface->current.transform != WL_OUTPUT_TRANSFORM_NORMAL) {
		return;
	}
	wlr_surface_get_buffer_source_box(surface, &src);
	double by_x = src.width / w, by_y = src.height / h;
	int row = (int)(src.y + (y + 0.5) * by_y);
	int from = (int)(src.x + fmax(x, 0) * by_x), to = (int)ceil(src.x + fmin(x + APP_MOST, w) * by_x);
	from = from < 0 ? 0 : from;
	to = to > (int)texture->width ? (int)texture->width : to;
	uint32_t points[APP_MOST * 4 + 2];
	if (to <= from || to - from > (int)(sizeof(points) / sizeof(points[0])) || row < 0 ||
			row >= (int)texture->height ||
			!wlr_texture_read_pixels(texture, &(struct wlr_texture_read_pixels_options){
				.data = points, .format = DRM_FORMAT_ARGB8888,
				.stride = (uint32_t)(to - from) * 4,
				.src_box = {from, row, to - from, 1}})) {
		return;
	}
	double in = (row + 0.5 - src.y) / by_y - y;
	glance->in = in;
	for (int i = 0; i < 2 * APP_MOST; i++) {
		double at = x + (glance->right ? APP_MOST - (i + 0.5) / 2 : (i + 0.5) / 2);
		int point = (int)(src.x + at * by_x) - from;
		if (at >= 0 && at < w && point >= 0 && point < to - from) {
			glance->clear[i] *= 1 - (points[point] >> 24) / 255.0;
		}
	}
}

/* All that can change how round it is, without looking at what is drawn. */
static void shape_of(struct wlr_surface *surface, int sx, int sy, void *data) {
	uint64_t *sum = data;
	int n;
	const pixman_box32_t *part = pixman_region32_rectangles(&surface->opaque_region, &n);
	const int about[6] = {sx, sy, surface->current.width, surface->current.height,
		surface->buffer != NULL, n};
	for (int i = 0; i < 6; i++) {
		*sum = (*sum ^ (uint32_t)about[i]) * 0x100000001b3u;
	}
	for (int i = 0; i < n && i < 8; i++) {
		*sum = (*sum ^ ((uint64_t)(uint32_t)part[i].x1 << 32 | (uint32_t)part[i].y1)) * 0x100000001b3u;
		*sum = (*sum ^ ((uint64_t)(uint32_t)part[i].x2 << 32 | (uint32_t)part[i].y2)) * 0x100000001b3u;
	}
}

/* How round the corners are that an app has drawn: by how much of the first line of
 * points can be seen through there. (Nobody says. What is drawn behind an app reaches
 * farther than that, in case.) */
static void app_corners(struct qoo_toplevel *toplevel) {
	struct wlr_surface *surface = toplevel->xdg_toplevel->base->surface;
	struct wlr_box geo = toplevel->xdg_toplevel->base->geometry;
	uint32_t now = qoo_now_msec();
	uint64_t shape = 0xcbf29ce484222325u;
	wlr_surface_for_each_surface(surface, shape_of, &shape);
	bool other = !toplevel->round_read || toplevel->round_shape != shape;
	bool again = !other && !toplevel->round_twice && now - toplevel->round_read > 400;
	if ((!other && !again) || !surface->buffer) {
		return;
	}
	toplevel->round_shape = shape;
	toplevel->round_read = now ? now : 1;
	toplevel->round_twice = again;
	if (geo.width <= 0 || geo.height <= 0) {
		geo = (struct wlr_box){0, 0, surface->current.width, surface->current.height};
	}
	for (int i = 0; i < 4; i++) {
		toplevel->app_round[i] = 0;
		if (geo.width < 2 * APP_MOST) {
			continue;
		}
		struct glance glance = {.right = i & 1, .in = 0.5,
			.x = i & 1 ? geo.x + geo.width - APP_MOST : geo.x,
			.y = i & 2 ? geo.y + geo.height - 1 : geo.y};
		for (int k = 0; k < 2 * APP_MOST; k++) {
			glance.clear[k] = 1;
		}
		wlr_surface_for_each_surface(surface, glance_at, &glance);
		double through = 0, in = i & 2 ? 1 - glance.in : glance.in;
		for (int k = 0; k < 2 * APP_MOST && glance.clear[k] > 0.03; k++) {
			through += (glance.clear[k] < 0.25 ? glance.clear[k] : 1) / 2;
		}
		/* (From the edge of a circle to where it is so far in: that gives how large it is.) */
		in = in > 0.1 ? in : 0.1;
		double round_as = through < 1 ? 0 : through + in + sqrt(2 * through * in);
		toplevel->app_round[i] = through > APP_MOST - 1.5 ? APP_ROUND :
			round_as > APP_MOST ? APP_MOST : (int)lround(round_as);
	}
}

/* What there should be of its edges, as things are. */
static void edges_of(struct qoo_toplevel *toplevel, struct qoo_edges *edges) {
	int b = qoo_toplevel_border(toplevel);
	memset(edges, 0, sizeof(*edges)); // (they are compared as they are in memory)
	edges->width = toplevel->content_w + 2 * b;
	edges->height = toplevel->content_h + toplevel->title_h + 2 * b;
	edges->thick = b == 0 ? 0 : toplevel->nring > 0 ? look.ring : 1;
	edges->nring = toplevel->nring > 0 ? toplevel->nring : 1;
	edges->scale = qoo_draw_scale();
	memcpy(edges->ring[0], color_edge, sizeof(edges->ring[0]));
	for (int i = 0; i < toplevel->nring; i++) {
		memcpy(edges->ring[i], toplevel->ring[i], sizeof(edges->ring[i]));
	}
	memcpy(edges->lining, toplevel->nring > 0 ? color_lining : color_bar, sizeof(edges->lining));
	/* (Where it fills a part of the screen its corners are in those of the screen.) */
	if (b == 0 || toplevel->tile != QOO_TILE_NONE) {
		return;
	}
	if (!toplevel->ssd) {
		app_corners(toplevel);
	}
	for (int i = 0; i < 4; i++) {
		int own = toplevel->ssd ? 0 : toplevel->app_round[i];
		edges->under[i] = own >= 4;
		edges->round[i] = edges->under[i] ? own + QOO_BORDER : look.round;
		if (edges->width < 3 * edges->round[i] || edges->height < 3 * edges->round[i]) {
			edges->round[i] = 0;
			edges->under[i] = false;
		}
		/* (It may be rounder than it seemed. But what is behind one is not to be seen at
		 * the next one, or beyond the window.) */
		int half = (edges->width < edges->height ? edges->width : edges->height) / 2;
		edges->size[i] = !edges->under[i] ? edges->round[i] :
			half < APP_MOST + QOO_BORDER ? half : APP_MOST + QOO_BORDER;
	}
}

static void line_put(struct qoo_toplevel *toplevel, int n, int side, struct wlr_box box,
		int lining, int from, int to, const float *color) {
	struct wlr_scene_rect **line = &toplevel->line[n];
	struct qoo_part *is = &toplevel->line_is[n];
	*is = (struct qoo_part){.kind = QOO_PART_LINE, .side = side, .lining = lining,
		.cut = {from, to}};
	if (!*line) {
		*line = wlr_scene_rect_create(toplevel->behind, 0, 0, color);
		if (!*line) {
			return;
		}
		(*line)->node.data = is;
		wlr_scene_node_place_below(&(*line)->node, &toplevel->titlebar->node);
	}
	wlr_scene_node_set_position(&(*line)->node, box.x, box.y);
	wlr_scene_rect_set_size(*line, box.width > 0 ? box.width : 0, box.height > 0 ? box.height : 0);
	part_paint(toplevel, *line, color);
}

/* The line around it, and what is within that, from corner to corner. */
static void lines_put(struct qoo_toplevel *toplevel) {
	const struct qoo_edges *e = &toplevel->edges;
	int w = e->width, h = e->height, t = e->thick, lining = t ? QOO_BORDER - t : 0, n = 0;
	const int *r = e->round;
	for (int side = 0; side < 2; side++) {
		int from = r[2 * side], to = w - r[2 * side + 1], y = side ? h - t : 0;
		for (int i = 0; i < e->nring; i++) {
			int l = i ? i * w / e->nring : from, to_i = i + 1 < e->nring ? (i + 1) * w / e->nring : to;
			line_put(toplevel, n++, side, (struct wlr_box){l, y, to_i - l, t}, lining,
				i ? -1 : from, i + 1 < e->nring ? -1 : w - to, toplevel->edges.ring[i]);
		}
	}
	for (int side = 0; side < 2; side++) {
		int from = r[side] > t ? r[side] : t, to = h - (r[2 + side] > t ? r[2 + side] : t);
		line_put(toplevel, n++, 2 + side, (struct wlr_box){side ? w - t : 0, from, t, to - from},
			lining, from, h - to, toplevel->edges.ring[side ? e->nring - 1 : 0]);
	}
	for (int i = 0; i < 2 * QOO_MARKS_MOST + 2; i++) {
		if (toplevel->line[i]) {
			wlr_scene_node_set_enabled(&toplevel->line[i]->node, i < n);
		}
	}
	for (int i = 0; i < 4; i++) {
		int a = r[i == 0 ? 0 : i == 1 ? 2 : i == 2 ? 0 : 1], z = r[i == 0 ? 1 : i == 1 ? 3 : i == 2 ? 2 : 3];
		int least = i < 2 ? t : QOO_BORDER;
		a = a > least ? a : least;
		z = z > least ? z : least;
		struct wlr_box box = i < 2 ? (struct wlr_box){a, i ? h - QOO_BORDER : t, w - a - z, lining} :
			(struct wlr_box){i == 2 ? t : w - QOO_BORDER, a, lining, h - a - z};
		wlr_scene_node_set_enabled(&toplevel->lining[i]->node, lining > 0);
		wlr_scene_node_set_position(&toplevel->lining[i]->node, box.x, box.y);
		wlr_scene_rect_set_size(toplevel->lining[i], box.width > 0 ? box.width : 0,
			box.height > 0 ? box.height : 0);
		toplevel->lining_is[i].side = i;
		toplevel->lining_is[i].lining = lining;
		part_paint(toplevel, toplevel->lining[i], toplevel->edges.lining);
	}
}

static void corners_put(struct qoo_toplevel *toplevel, const struct qoo_edges *was) {
	const struct qoo_edges *e = &toplevel->edges;
	bool same = was->scale == e->scale && was->thick == e->thick && was->nring == e->nring &&
		!memcmp(was->ring, e->ring, sizeof(e->ring)) && !memcmp(was->lining, e->lining, sizeof(e->lining));
	for (int i = 0; i < 4; i++) {
		struct wlr_scene_buffer *node = toplevel->corner[i];
		struct corner corner;
		memset(&corner, 0, sizeof(corner)); // (they are compared as they are in memory)
		corner.right = i & 1;
		corner.bottom = i & 2;
		corner.under = e->under[i];
		corner.round = e->round[i];
		corner.size = e->size[i];
		corner.thick = e->thick;
		wlr_scene_node_set_enabled(&node->node, corner.round > 0);
		if (!corner.round) {
			show(node, &toplevel->held.corner[i], NULL);
			continue;
		}
		/* (Of one that lies over it only as much is in front as is not the app's. And
		 * the line is as clear there as elsewhere if what is in it is dimmed.) */
		if (corner.under && !toplevel->corner_is[i].under) {
			wlr_scene_node_place_below(&node->node, &toplevel->content_tree->node);
		} else if (!corner.under && toplevel->corner_is[i].under) {
			wlr_scene_node_place_above(&node->node, toplevel->veil ? &toplevel->veil->node :
				&toplevel->content_tree->node);
		}
		toplevel->corner_is[i].cut[0] = corner.round;
		toplevel->corner_is[i].under = corner.under;
		wlr_scene_node_set_position(&node->node,
			corner.right ? e->width - QOO_BORDER - corner.size : -QOO_BORDER,
			(corner.bottom ? e->height - corner.size : 0) - QOO_BORDER - toplevel->title_h);
		if (!same || !toplevel->held.corner[i] || was->round[i] != e->round[i] ||
				was->under[i] != e->under[i] || was->size[i] != e->size[i]) {
			memcpy(corner.ring, e->ring[corner.right ? e->nring - 1 : 0], sizeof(corner.ring));
			memcpy(corner.lining, e->lining, sizeof(corner.lining));
			/* (All windows whose edges are alike have the same four.) */
			show_kept(node, &toplevel->held.corner[i], qoo_drawn(corner.size, corner.size,
				corner_draw, &corner, sizeof(corner)));
			wlr_scene_buffer_set_opacity(node, toplevel->hidden ? 0 : 1);
		}
	}
}

/* Its shadow, as it and the screens are. None of it is on a screen that the window is not on.
 * (Of an infinite desktop there may be copies to be seen, which are elsewhere and cut off
 * where their screen ends.) */
void qoo_frame_shade(struct qoo_toplevel *toplevel) {
	const struct qoo_edges *e = &toplevel->edges;
	struct qoo_output *output = toplevel->output;
	enum qoo_shade shade = !look.shadows || !e->thick || toplevel->tile == QOO_TILE_MAXIMIZED ?
		QOO_SHADE_NONE : toplevel->nring > 0 ? QOO_SHADE_HIGH : QOO_SHADE_LOW;
	struct wlr_box box = {toplevel->tree->node.x, toplevel->tree->node.y, e->width, e->height}, room;
	bool copied = false;
	if (qoo_toplevel_on_plane(toplevel)) {
		struct qoo_map map;
		qoo_plane_map(output, toplevel->desktop, &map);
		copied = map.zoom != 1 || (toplevel->desktop == output->desktop && qoo_plane_copying(output));
	}
	toplevel->shade.opacity = toplevel->hidden ? 0 : 1;
	qoo_shade_set(&toplevel->shade, toplevel->behind, shade, e->width, e->height, e->round,
		!output || output->home || copied ? NULL :
			qoo_shade_room(toplevel->server, shade, &box, &room));
}

/* Everything around it that goes by how big it is, what state it is in, and who is there. */
static void edges_put(struct qoo_toplevel *toplevel) {
	struct qoo_edges was = toplevel->edges;
	edges_of(toplevel, &toplevel->edges);
	if (!memcmp(&toplevel->edges, &was, sizeof(was))) {
		qoo_frame_shade(toplevel);
		return;
	}
	behind_off(toplevel);
	qoo_frame_shade(toplevel);
	lines_put(toplevel);
	behind_on(toplevel);
	corners_put(toplevel, &was);
}

/* Its bar is `w` wide and `t` high, and is so far from its edges (`b`). */
void qoo_frame_layout(struct qoo_toplevel *toplevel, int w, int t, int b, bool anew) {
	toplevel->behind_waits = true; // (to be switched on once, after all of this)
	edges_put(toplevel);
	wlr_scene_node_set_enabled(&toplevel->titlebar->node, t > 0);
	wlr_scene_node_set_enabled(&toplevel->title->node, t > 0);
	wlr_scene_node_set_position(&toplevel->titlebar->node, b, b);
	wlr_scene_rect_set_size(toplevel->titlebar, w, t);
	wlr_scene_node_set_enabled(&toplevel->controls->node, qoo_frame_has_controls(toplevel));
	wlr_scene_node_set_position(&toplevel->controls->node,
		look.left ? b : b + w - 3 * QOO_CONTROL_WIDTH, b);
	if (anew) {
		qoo_frame_draw(toplevel);
	}
	toplevel->behind_waits = false;
	behind_on(toplevel);
}

/* Who is in it has changed: whose colours it has, and whose marks. */
void qoo_frame_whose(struct qoo_toplevel *toplevel) {
	struct qoo_cursor *cursor;
	toplevel->nring = 0;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->focus == toplevel && toplevel->nring < QOO_MARKS_MOST) {
			memcpy(toplevel->ring[toplevel->nring++], cursor->color, sizeof(cursor->color));
		}
	}
	toplevel->behind_waits = true;
	edges_put(toplevel);
	part_paint(toplevel, toplevel->titlebar, toplevel->nring > 0 ? color_bar_active : color_bar);
	qoo_frame_draw(toplevel);
	toplevel->behind_waits = false;
	behind_on(toplevel);
}

/* It is not to be seen for a while (`hidden`), or it is again. */
void qoo_frame_hide(struct qoo_toplevel *toplevel) {
	behind_off(toplevel);
	for (int i = 0; i < 2 * QOO_MARKS_MOST + 2; i++) {
		if (toplevel->line[i]) {
			part_paint(toplevel, toplevel->line[i], toplevel->line_is[i].color);
		}
	}
	for (int i = 0; i < 4; i++) {
		part_paint(toplevel, toplevel->lining[i], toplevel->lining_is[i].color);
	}
	part_paint(toplevel, toplevel->titlebar, toplevel->bar_is.color);
	/* (All of it: what is switched off just now may be on again when it is seen.) */
	float opacity = toplevel->hidden ? 0 : 1;
	for (int i = 0; i < 4; i++) {
		wlr_scene_buffer_set_opacity(toplevel->corner[i], opacity);
	}
	wlr_scene_buffer_set_opacity(toplevel->marks, opacity);
	wlr_scene_buffer_set_opacity(toplevel->title, opacity);
	wlr_scene_buffer_set_opacity(toplevel->controls, opacity);
	qoo_shade_opacity(&toplevel->shade, opacity);
	behind_on(toplevel);
}

/* ---- all of it ------------------------------------------------------------- */

static struct wlr_scene_rect *face_make(struct qoo_toplevel *toplevel, struct qoo_part *is,
		enum qoo_part_kind kind) {
	*is = (struct qoo_part){.kind = kind, .color = color_bar};
	struct wlr_scene_rect *rect = wlr_scene_rect_create(toplevel->behind, 0, 0, color_bar);
	rect->node.data = is;
	return rect;
}

/* (Before what the app draws is there: it goes over this.) */
void qoo_frame_make(struct qoo_toplevel *toplevel) {
	toplevel->behind = wlr_scene_tree_create(toplevel->tree);
	for (int i = 0; i < 4; i++) {
		toplevel->lining[i] = face_make(toplevel, &toplevel->lining_is[i], QOO_PART_LINING);
	}
	toplevel->titlebar = face_make(toplevel, &toplevel->bar_is, QOO_PART_FACE);
	static const struct qoo_part title = {.kind = QOO_PART_TITLE};
	toplevel->title = wlr_scene_buffer_create(toplevel->behind, NULL);
	toplevel->title->node.data = (void *)&title;
	toplevel->controls = wlr_scene_buffer_create(toplevel->behind, NULL);
	wlr_scene_node_set_enabled(&toplevel->controls->node, false);
}

/* And its corners, and the marks, among what the app draws: they are over the window, and
 * under its menus. */
void qoo_frame_make_over(struct qoo_toplevel *toplevel) {
	static const struct qoo_part marks = {.kind = QOO_PART_MARKS};
	for (int i = 0; i < 4; i++) {
		toplevel->corner_is[i] = (struct qoo_part){.kind = QOO_PART_CORNER, .side = i};
		toplevel->corner[i] = wlr_scene_buffer_create(toplevel->surface_tree, NULL);
		toplevel->corner[i]->node.data = &toplevel->corner_is[i];
		toplevel->corner[i]->point_accepts_input = corner_hit;
		wlr_scene_node_set_enabled(&toplevel->corner[i]->node, false);
	}
	toplevel->marks = wlr_scene_buffer_create(toplevel->surface_tree, NULL);
	toplevel->marks->node.data = (void *)&marks;
}

void qoo_frame_free(struct qoo_toplevel *toplevel) {
	wlr_buffer_unlock(toplevel->held.title);
	wlr_buffer_unlock(toplevel->held.marks);
	wlr_buffer_unlock(toplevel->held.controls);
	for (int i = 0; i < 4; i++) {
		wlr_buffer_unlock(toplevel->held.corner[i]);
	}
	qoo_shade_forget(&toplevel->shade);
}

/* Who is in it, what is said of it, or how wide it is: something of that is new. */
void qoo_frame_draw(struct qoo_toplevel *toplevel) {
	marks_put(toplevel);
	qoo_frame_controls(toplevel);
	qoo_handoff_draw(toplevel);
}

/* It calls itself something else now. */
void qoo_frame_titled(struct qoo_toplevel *toplevel) {
	if (toplevel->ssd) {
		marks_put(toplevel);
	}
}

/* It is somewhere else now: there may be room above it, or none any more. */
void qoo_frame_moved(struct qoo_toplevel *toplevel) {
	if (!toplevel->ssd && toplevel->mapped && toplevel->marks_way != way_of(toplevel)) {
		marks_put(toplevel);
	}
}
