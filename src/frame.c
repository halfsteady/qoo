/*
 * What is drawn around a window: its title, a mark for everybody who is in it, and its
 * buttons. An app that draws its own title bar knows nothing of who is in it, or of what
 * was said of the window here: that is on a tab at its top left corner then, where the
 * bar of any other window has the same.
 */
#include <math.h>
#include <pango/pango.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "shell.h"

#define FONT "Sans 10"
#define FONT_TAB "Sans 9"
#define MARK 16      // a mark, each way
#define MARK_GAP 4
#define MARKS_MOST 5 // then "+3"
#define TAB_ABOVE 22 // as much of a tab as is above the frame
#define TAB_HANGS 6  // and of a mark that hangs down into the window, where nothing is above it
#define CORNER 32    // no app rounds off more than that (a window of a Mac comes near it)

static const float color_bar[4] = {0.16f, 0.17f, 0.20f, 1.0f};
static const float color_bar_active[4] = {0.21f, 0.22f, 0.27f, 1.0f};
static const float color_title[4] = {0.92f, 0.93f, 0.95f, 1.0f};
static const float color_title_dim[4] = {0.60f, 0.62f, 0.66f, 1.0f};
static const float color_said[4] = {0.70f, 0.72f, 0.77f, 1.0f};
static const float color_ink[4] = {0.05f, 0.05f, 0.07f, 1.0f}; // (as a pointer's name has it)

static void paint(cairo_t *cr, const float color[4], double alpha) {
	cairo_set_source_rgba(cr, color[0], color[1], color[2], color[3] * alpha);
}

/* A new picture for one of its nodes. It is held on to, so that it can be copied: the
 * scene lets go of it once it has been drawn. */
static void show(struct wlr_scene_buffer *node, struct wlr_buffer **held,
		struct wlr_buffer *buffer) {
	qoo_scene_set_buffer(node, buffer);
	if (buffer) {
		wlr_buffer_lock(buffer);
		wlr_buffer_drop(buffer);
	}
	wlr_buffer_unlock(*held);
	*held = buffer;
}

/* ---- the buttons ----------------------------------------------------------- */

struct controls {
	bool plane;  // (an infinite desktop has nothing to fill: there it is two of them)
	bool active;
	struct {
		float color[4]; // of whoever is on it
		int on;         // 1: they are; 2: and press it
	} at[3];
};

/* Title bar buttons are dropped on windows too narrow to hold them. */
bool qoo_frame_has_controls(struct qoo_toplevel *toplevel) {
	return qoo_toplevel_titlebar(toplevel) > 0 && toplevel->content_w >= 170;
}

/* The one so many places from the left. */
static enum qoo_control control_at(bool plane, int place) {
	static const enum qoo_control all[2][3] = {
		{QOO_CONTROL_MINIMIZE, QOO_CONTROL_MAXIMIZE, QOO_CONTROL_CLOSE},
		{QOO_CONTROL_NONE, QOO_CONTROL_MINIMIZE, QOO_CONTROL_CLOSE},
	};
	return all[plane][place];
}

static void controls_draw(cairo_t *cr, const void *with) {
	static const float red[4] = {0.87f, 0.27f, 0.25f, 1}, white[4] = {1, 1, 1, 1};
	const struct controls *controls = with;
	const double half = 4.5, cy = QOO_TITLEBAR / 2.0;
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	for (int i = 0; i < 3; i++) {
		enum qoo_control what = control_at(controls->plane, i);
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
	} kept[2][2];
	struct wlr_buffer **buffer = &kept[controls->plane][controls->active].buffer;
	double *scale = &kept[controls->plane][controls->active].scale;
	if (!*buffer || *scale != qoo_draw_scale()) {
		if (*buffer) {
			wlr_buffer_unlock(*buffer);
		}
		*scale = qoo_draw_scale();
		*buffer = qoo_draw_with(3 * QOO_CONTROL_WIDTH, QOO_TITLEBAR, controls_draw,
			controls, sizeof(*controls));
		if (*buffer) {
			wlr_buffer_lock(*buffer); // kept for the life of the compositor
			wlr_buffer_drop(*buffer);
		}
	}
	return *buffer;
}

void qoo_frame_controls(struct qoo_toplevel *toplevel) {
	struct controls controls = {.plane = toplevel->controls_plane,
		.active = qoo_toplevel_focus_count(toplevel) > 0};
	bool still = true;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->over_window != toplevel->id || !cursor->over_control) {
			continue;
		}
		int i = control_at(controls.plane, 0) == cursor->over_control ? 0 :
			control_at(controls.plane, 1) == cursor->over_control ? 1 : 2;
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
			QOO_TITLEBAR, controls_draw, &controls, sizeof(controls)));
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
	}
	if (window) {
		qoo_frame_controls(toplevel);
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
	float color[4];
	int said_w, name_x, name_w; // (0: no room for that)
	char words[]; // what is said of it, and after that its title
};

static void title_draw(cairo_t *cr, const void *with) {
	const struct title *title = with;
	const char *name = title->words + strlen(title->words) + 1;
	if (title->said_w) {
		qoo_text_draw(cr, FONT, title->words, 0, 0, title->said_w, color_said);
	}
	if (title->name_w) {
		qoo_text_name(cr, FONT, name, title->name_x, 0, title->name_w, title->color);
	}
}

/* From `x` on, in as much as there is to its right. */
static void title_put(struct qoo_toplevel *toplevel, const char *said, int x) {
	int room = toplevel->content_w + QOO_BORDER - x - 8 -
		(qoo_frame_has_controls(toplevel) ? 3 * QOO_CONTROL_WIDTH : 0);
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
			QOO_BORDER + (QOO_TITLEBAR - height) / 2);
	}
	show(toplevel->title, &toplevel->held.title, buffer);
}

/* ---- who is in it ---------------------------------------------------------- */

struct marks {
	enum qoo_marks way;
	float edge[4], face[4];
	int width, height, count, more, said_x;
	struct {
		float color[4];
		char text[8];
	} mark[MARKS_MOST];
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

static void marks_draw(cairo_t *cr, const void *with) {
	const struct marks *marks = with;
	int w = marks->width, h = marks->height, x = 0, y = 0;
	if (marks->way == QOO_MARKS_TAB) {
		/* (Its lower corners are below the edge of the picture.) */
		qoo_rounded_rect(cr, 0, 0, w, h + 8, 7);
		paint(cr, marks->edge, 1);
		cairo_fill(cr);
		qoo_rounded_rect(cr, 2, 2, w - 4, h + 6, 5);
		paint(cr, marks->face, 1);
		cairo_fill(cr);
		x = y = 4;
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
	if (marks->said[0]) {
		int tw, th;
		qoo_text_size(FONT_TAB, marks->said, 0, &tw, &th);
		qoo_text_draw(cr, FONT_TAB, marks->said, marks->said_x, 2 + (h - 2 - th) / 2.0,
			w - marks->said_x - 7, color_said);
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
		if (cursor->focus == toplevel && marks->count < MARKS_MOST) {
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
	int x = QOO_BORDER + 6, y = QOO_BORDER + (QOO_TITLEBAR - MARK) / 2;
	if (way == QOO_MARKS_TAB && (marks->count || said[0])) {
		strcpy(marks->said, said);
		memcpy(marks->edge, toplevel->frame_color, sizeof(marks->edge));
		memcpy(marks->face, all ? color_bar_active : color_bar, sizeof(marks->face));
		marks->width += 8;
		if (said[0]) {
			int tw, th;
			qoo_text_size(FONT_TAB, said, 0, &tw, &th);
			marks->said_x = marks->count ? marks->width + 2 : 9;
			marks->width = marks->said_x + tw + 9;
		}
		int most = toplevel->content_w + 2 * QOO_BORDER;
		marks->width = marks->width < most ? marks->width : most;
		marks->height = TAB_ABOVE;
		x = 0;
		y = -TAB_ABOVE;
	} else if (way == QOO_MARKS_HANG) {
		marks->height = QOO_BORDER + TAB_HANGS;
		y = 0;
	}
	bool any = way != QOO_MARKS_NONE && marks->width > 0;
	show(toplevel->marks, &toplevel->held.marks, any ? qoo_draw_with(marks->width,
		marks->height, marks_draw, marks, size) : NULL);
	wlr_scene_node_set_enabled(&toplevel->marks->node, any);
	wlr_scene_node_set_position(&toplevel->marks->node, x, y);
	/* (A menu of the app's may stick out above it, over a tab. What hangs down is over
	 * what the app has drawn.) */
	if (way == QOO_MARKS_HANG) {
		wlr_scene_node_place_above(&toplevel->marks->node, &toplevel->surface_tree->node);
	} else {
		wlr_scene_node_place_below(&toplevel->marks->node, &toplevel->surface_tree->node);
	}
	title_put(toplevel, said, x + (any && way == QOO_MARKS_BAR ? marks->width + 8 : 2));
	free(marks);
}

/* Where the tab is, or what hangs down, among the windows. False: there is none. */
bool qoo_frame_tab(struct qoo_toplevel *toplevel, struct wlr_box *box) {
	struct wlr_scene_node *node = &toplevel->marks->node;
	if (toplevel->marks_way == QOO_MARKS_BAR || !node->enabled) {
		return false;
	}
	*box = (struct wlr_box){toplevel->tree->node.x + node->x, toplevel->tree->node.y + node->y};
	qoo_buffer_size(toplevel->marks->buffer, &box->width, &box->height);
	return true;
}

/* ---- all of it ------------------------------------------------------------- */

/* An app that draws its own title bar has round corners, as a rule. The frame goes up to
 * them, instead of around a gap. (How round they are nobody says. But the app is drawn over
 * this, so it may be too much, and not too little.) */
struct corner {
	float color[4];
	bool right, bottom;
};

static void corner_draw(cairo_t *cr, const void *with) {
	const struct corner *corner = with;
	double x = corner->right ? 0 : CORNER, y = corner->bottom ? 0 : CORNER;
	cairo_set_fill_rule(cr, CAIRO_FILL_RULE_EVEN_ODD);
	cairo_rectangle(cr, 0, 0, CORNER, CORNER);
	cairo_new_sub_path(cr);
	cairo_arc(cr, x, y, CORNER, 0, 2 * M_PI);
	paint(cr, corner->color, 1);
	cairo_fill(cr);
}

static void corners_put(struct qoo_toplevel *toplevel) {
	bool any = !toplevel->ssd && !toplevel->widget && !toplevel->fullscreen &&
		toplevel->tile == QOO_TILE_NONE && toplevel->content_w >= 2 * CORNER &&
		toplevel->content_h >= 2 * CORNER;
	/* (While it is being resized they are only somewhere else.) */
	bool same = toplevel->held.corner[0] && toplevel->held.scale == qoo_draw_scale() &&
		!memcmp(toplevel->held.color, toplevel->frame_color, sizeof(toplevel->held.color));
	for (int i = 0; i < 4; i++) {
		struct wlr_scene_buffer *node = toplevel->corner[i];
		struct corner corner = {.right = i & 1, .bottom = i & 2};
		wlr_scene_node_set_enabled(&node->node, any);
		if (!any) {
			continue;
		}
		wlr_scene_node_set_position(&node->node, QOO_BORDER + (corner.right ?
			toplevel->content_w - CORNER : 0), QOO_BORDER + (corner.bottom ?
			toplevel->content_h - CORNER : 0));
		if (!same) {
			memcpy(corner.color, toplevel->frame_color, sizeof(corner.color));
			show(node, &toplevel->held.corner[i],
				qoo_draw_with(CORNER, CORNER, corner_draw, &corner, sizeof(corner)));
		}
	}
	if (any) {
		memcpy(toplevel->held.color, toplevel->frame_color, sizeof(toplevel->held.color));
		toplevel->held.scale = qoo_draw_scale();
	}
}

/* (Before what the app draws is there: it goes over this.) */
void qoo_frame_make(struct qoo_toplevel *toplevel) {
	for (int i = 0; i < 4; i++) {
		toplevel->corner[i] = wlr_scene_buffer_create(toplevel->tree, NULL);
	}
	toplevel->marks = wlr_scene_buffer_create(toplevel->tree, NULL);
	toplevel->title = wlr_scene_buffer_create(toplevel->tree, NULL);
	toplevel->controls = wlr_scene_buffer_create(toplevel->tree, NULL);
	wlr_scene_node_set_enabled(&toplevel->controls->node, false);
}

void qoo_frame_free(struct qoo_toplevel *toplevel) {
	wlr_buffer_unlock(toplevel->held.title);
	wlr_buffer_unlock(toplevel->held.marks);
	wlr_buffer_unlock(toplevel->held.controls);
	for (int i = 0; i < 4; i++) {
		wlr_buffer_unlock(toplevel->held.corner[i]);
	}
}

/* (All of it: what is switched off just now may be on again when it is seen.) */
void qoo_frame_opacity(struct qoo_toplevel *toplevel, float opacity) {
	for (int i = 0; i < 4; i++) {
		wlr_scene_buffer_set_opacity(toplevel->corner[i], opacity);
	}
	wlr_scene_buffer_set_opacity(toplevel->marks, opacity);
	wlr_scene_buffer_set_opacity(toplevel->title, opacity);
	wlr_scene_buffer_set_opacity(toplevel->controls, opacity);
}

/* Its bar is that colour while somebody is in it. */
const float *qoo_frame_bar(struct qoo_toplevel *toplevel) {
	return qoo_toplevel_focus_count(toplevel) > 0 ? color_bar_active : color_bar;
}

/* Who is in it, what is said of it, or how wide it is: something of that is new. */
void qoo_frame_draw(struct qoo_toplevel *toplevel) {
	marks_put(toplevel);
	corners_put(toplevel);
	qoo_frame_controls(toplevel);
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
