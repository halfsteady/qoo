/*
 * Pictures that people take.
 *
 * A key darkens the screen of whoever pressed it, and they show what they want a
 * picture of: an area they drag over, a window they click, or all of it. It goes on
 * their clipboard and into a file in Pictures, and a notification says so. Another key
 * takes all of the screen at once.
 *
 * Everybody chooses for themselves. Two people at one monitor can both be at it, each
 * with what they have chosen lit, while others work on. On a screen of one's own it is
 * in that picture, and nobody else sees it.
 *
 * What is in the picture is what they see, as it is at that moment, without the
 * pointers and without what is there to choose with (see qoo_shot_clean). A window
 * that they may not see is a grey box in it, as in every picture that qoo hands out.
 *
 * It is also how an app gets a picture, or a screen to share (portal.c): somebody
 * chooses that here, and the app has no more than what they chose.
 */
#include <errno.h>
#include <fcntl.h>
#include <glib.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <wlr/util/region.h>

#include "audience.h"
#include "shell.h"

#define LINE 2     // round what is lit
#define CLICK 6    // a press that goes no farther than this is a click
#define NOTE_PAD 12
#define NOTE_GAP 24
#define NOTE_BUTTON 44
#define DARK 0.42f
#define APP_MS 60000

struct qoo_pick {
	struct qoo_cursor *cursor;
	enum qoo_pick_what what;
	struct qoo_picked *picked; // who hears of it; NULL: it is their own
	/* Where: a monitor, or (then `output` is NULL) their own screen. */
	struct qoo_output *output;
	struct qoo_audience *audience;
	struct wl_event_source *timer; // an app does not wait for ever
	bool pressed, dragged;
	bool waits;            // what is lit is another one: to be seen with the next picture
	double from_x, from_y; // where they pressed
	struct wlr_box lit;    // what they would have
	uint32_t window;       // which is that window, or 0
	struct wlr_scene_tree *tree;
	struct wlr_scene_rect *edge[4];
	struct wlr_scene_rect **dark; // (one of those on a screen has all of these)
	int ndark;
	struct wlr_scene_buffer *note;
	char *noted;
	int note_w, note_h;
	struct wlr_box buttons[2]; // relative to the hint, while choosing by touch
	int action; // the button held, from 1
};

static struct wlr_box all_of(struct qoo_pick *pick) {
	return pick->output ? pick->output->box :
		(struct wlr_box){0, 0, pick->audience->width, pick->audience->height};
}

static bool beside(struct qoo_pick *a, struct qoo_pick *b) {
	return a->output == b->output && a->audience == b->audience;
}

/* ---- what it looks like --------------------------------------------------- */

static void note_draw(struct qoo_pick *pick, const char *text, bool buttons) {
	struct wlr_box all = all_of(pick);
	int most = all.width - 2 * NOTE_GAP - 2 * NOTE_PAD, w, h;
	if (pick->noted && !strcmp(pick->noted, text)) {
		return;
	}
	free(pick->noted);
	pick->noted = strdup(text);
	qoo_text_size("Sans 10", text, 0, &w, &h);
	if (w > most) {
		w = most < 80 ? 80 : most;
	}
	h = qoo_text_block(NULL, "Sans 10", text, 0, 0, w + 1, 4, NULL);
	pick->note_w = w + 2 * NOTE_PAD + 1;
	pick->note_h = h + 2 * (NOTE_PAD - 4);
	if (buttons) pick->note_h += NOTE_BUTTON + 8;
	memset(pick->buttons, 0, sizeof(pick->buttons));
	struct wlr_buffer *buffer;
	cairo_t *cr = pick->audience ? qoo_canvas_begin_at(pick->audience->dense,
		pick->note_w, pick->note_h, &buffer) :
		qoo_canvas_begin(pick->note_w, pick->note_h, &buffer);
	if (!cr) {
		return;
	}
	const float white[4] = {0.95f, 0.96f, 0.98f, 1};
	qoo_rounded_rect(cr, 0.5, 0.5, pick->note_w - 1, pick->note_h - 1, 9);
	cairo_set_source_rgba(cr, 0.125, 0.135, 0.175, 0.96);
	cairo_fill_preserve(cr);
	const float *color = pick->cursor->color;
	cairo_set_source_rgba(cr, color[0], color[1], color[2], 0.9);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
	qoo_text_block(cr, "Sans 10", text, NOTE_PAD, NOTE_PAD - 4, w + 1, 4, white);
	if (buttons) {
		const char *words[] = {"Whole screen", "Cancel"};
		int wide = (pick->note_w - 24) / 2;
		for (int i = 0; i < 2; i++) {
			struct wlr_box b = {8 + i * (wide + 8), h + 16, wide, NOTE_BUTTON};
			pick->buttons[i] = b;
			qoo_rounded_rect(cr, b.x, b.y, b.width, b.height, 7);
			cairo_set_source_rgba(cr, 1, 1, 1, 0.12);
			cairo_fill(cr);
			int tw, th;
			qoo_text_size("Sans Bold 10", words[i], 0, &tw, &th);
			qoo_text_draw(cr, "Sans Bold 10", words[i], b.x + (wide - tw) / 2,
				b.y + (NOTE_BUTTON - th) / 2, 0, white);
		}
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(pick->note, buffer);
	wlr_buffer_drop(buffer);
}

/* What they can do, at the foot of the screen; how big it is, while they drag. */
static void note_place(struct qoo_pick *pick, int before) {
	struct wlr_box all = all_of(pick);
	char size[48];
	int x, y;
	if (pick->dragged) {
		/* (In what the picture will have: on a fine screen that is more.) */
		double fine = pick->output ? pick->output->wlr_output->scale : pick->audience->dense;
		snprintf(size, sizeof(size), "%d × %d", (int)(pick->lit.width * fine),
			(int)(pick->lit.height * fine));
		note_draw(pick, size, false);
		x = pick->lit.x + pick->lit.width - pick->note_w;
		y = pick->lit.y + pick->lit.height + 8;
		if (y + pick->note_h > all.y + all.height) {
			y = pick->lit.y + pick->lit.height - pick->note_h - 8; // (then in it)
		}
		if (x < all.x) {
			x = all.x;
		}
	} else {
		bool touch = pick->what == QOO_PICK_PICTURE && qoo_own_touch(pick->cursor);
		note_draw(pick, touch ? "Drag over an area, or tap a window." : pick->what == QOO_PICK_SCREEN ?
			"Click the screen to share.  Esc: cancel" : pick->what == QOO_PICK_COLOR ?
			"An app asks for a colour: click it.  Esc: cancel" :
			"Drag over an area, or click a window.  Enter: whole screen.  Esc: cancel", touch);
		x = all.x + (all.width - pick->note_w) / 2;
		y = all.y + all.height - NOTE_GAP - (before + 1) * (pick->note_h + 8);
	}
	wlr_scene_node_set_position(&pick->note->node, x, y);
}

static void dark_place(struct qoo_pick *pick, const pixman_region32_t *region) {
	int n = 0;
	const pixman_box32_t *rects = pixman_region32_rectangles(region, &n);
	if (n > pick->ndark) {
		struct wlr_scene_rect **more = realloc(pick->dark, (size_t)n * sizeof(*more));
		if (!more) {
			return;
		}
		pick->dark = more;
		const float color[4] = {0, 0, 0, DARK};
		while (pick->ndark < n) {
			struct wlr_scene_rect *rect = wlr_scene_rect_create(pick->tree, 0, 0, color);
			wlr_scene_node_lower_to_bottom(&rect->node);
			pick->dark[pick->ndark++] = rect;
		}
	}
	for (int i = 0; i < pick->ndark; i++) {
		wlr_scene_node_set_enabled(&pick->dark[i]->node, i < n);
		if (i < n) {
			wlr_scene_node_set_position(&pick->dark[i]->node, rects[i].x1, rects[i].y1);
			wlr_scene_rect_set_size(pick->dark[i], rects[i].x2 - rects[i].x1,
				rects[i].y2 - rects[i].y1);
		}
	}
}

static void edges_place(struct qoo_pick *pick) {
	/* (Outside of what is lit, as far as there is a screen there.) */
	struct wlr_box all = all_of(pick), in = pick->lit, box;
	in.x -= LINE;
	in.y -= LINE;
	in.width += 2 * LINE;
	in.height += 2 * LINE;
	bool any = !wlr_box_empty(&pick->lit) && wlr_box_intersection(&box, &in, &all) &&
		box.width > 2 * LINE && box.height > 2 * LINE;
	const struct wlr_box side[4] = {
		{box.x, box.y, box.width, LINE},
		{box.x, box.y + box.height - LINE, box.width, LINE},
		{box.x, box.y + LINE, LINE, box.height - 2 * LINE},
		{box.x + box.width - LINE, box.y + LINE, LINE, box.height - 2 * LINE},
	};
	for (int i = 0; i < 4; i++) {
		wlr_scene_node_set_enabled(&pick->edge[i]->node, any);
		if (any) {
			wlr_scene_node_set_position(&pick->edge[i]->node, side[i].x, side[i].y);
			wlr_scene_rect_set_size(pick->edge[i], side[i].width, side[i].height);
		}
	}
}

/* All there is on that screen of this: what nobody there has chosen is dark. */
static void redraw(struct qoo_server *server, struct qoo_output *output,
		struct qoo_audience *audience) {
	struct qoo_pick where = {.output = output, .audience = audience};
	struct wlr_box all = all_of(&where);
	pixman_region32_t dark, none;
	pixman_region32_init_rect(&dark, all.x, all.y, (unsigned)all.width, (unsigned)all.height);
	pixman_region32_init(&none);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_pick *pick = cursor->pick;
		if (pick && beside(pick, &where) && !wlr_box_empty(&pick->lit)) {
			pixman_region32_t lit;
			pixman_region32_init_rect(&lit, pick->lit.x, pick->lit.y,
				(unsigned)pick->lit.width, (unsigned)pick->lit.height);
			pixman_region32_subtract(&dark, &dark, &lit);
			pixman_region32_fini(&lit);
		}
	}
	int before = 0;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_pick *pick = cursor->pick;
		if (pick && beside(pick, &where)) {
			dark_place(pick, before ? &none : &dark);
			edges_place(pick);
			note_place(pick, before++);
		}
	}
	pixman_region32_fini(&dark);
	pixman_region32_fini(&none);
}

/* A mouse can say a thousand times a second where it is: with each picture of that screen is
 * often enough. */
void qoo_picks_draw(struct qoo_server *server, struct qoo_output *output,
		struct qoo_audience *audience) {
	struct qoo_pick where = {.output = output, .audience = audience};
	struct qoo_cursor *cursor;
	bool waits = false;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->pick && cursor->pick->waits && beside(cursor->pick, &where)) {
			cursor->pick->waits = false;
			waits = true;
		}
	}
	if (waits) {
		redraw(server, output, audience);
	}
}

/* While a picture is taken they are not there. */
void qoo_picks_show(struct qoo_server *server, bool on) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->pick) {
			wlr_scene_node_set_enabled(&cursor->pick->tree->node, on);
		}
	}
}

/* ---- who hears of it ------------------------------------------------------ */

struct taken { // a picture that is being made
	struct qoo_server *server;
	uint32_t cursor, serial;
	struct qoo_shot_job *job;
	struct qoo_picked *picked;
	char *path;
	int width, height;
};

/* Not of a picture of their own, which is for nobody else (NULL). */
void qoo_picked_answer(struct qoo_picked *picked, enum qoo_pick_state state,
		const char *path, const char *why) {
	if (!picked) {
		return;
	}
	picked->state = state;
	picked->path = path ? strdup(path) : NULL;
	snprintf(picked->why, sizeof(picked->why), "%s", why ? why : "");
	if (picked->left) { // (whoever asked has gone)
		qoo_picked_drop(picked);
	} else if (picked->done) {
		picked->done(picked);
	}
}

struct qoo_picked *qoo_picked_create(struct qoo_server *server,
		void (*done)(struct qoo_picked *picked), void *data) {
	struct qoo_picked *picked = calloc(1, sizeof(*picked));
	if (picked) {
		picked->server = server;
		picked->done = done;
		picked->data = data;
	}
	return picked;
}

/* Nobody waits for it any more. If they are still choosing, they are done with that. */
void qoo_picked_drop(struct qoo_picked *picked) {
	if (!picked) {
		return;
	}
	if (picked->state == QOO_PICK_CHOOSING && !picked->left) {
		picked->left = true;
		if (picked->by) {
			qoo_pick_end(picked->by);
		} else {
			qoo_screen_ask_gone(picked);
		} // (or the picture is being made: it goes with that)
		return;
	}
	free(picked->path);
	free(picked);
}

/* ---- the picture ---------------------------------------------------------- */

/* A file for it, that nothing else is called; NULL: there can be none. */
static char *file_for(void) {
	const char *home = g_get_home_dir();
	const char *said = g_get_user_special_dir(G_USER_DIRECTORY_PICTURES);
	char *dir = said && strcmp(said, home) ? g_strdup(said) :
		g_build_filename(home, "Pictures", NULL);
	char *path = NULL, name[64];
	time_t now = time(NULL);
	struct tm tm;
	bool ok = g_mkdir_with_parents(dir, 0755) == 0 && localtime_r(&now, &tm) &&
		strftime(name, sizeof(name), "Screenshot %Y-%m-%d %H-%M-%S", &tm) > 0;
	for (int i = 1; ok && i < 100; i++) {
		char *file = i == 1 ? g_strdup_printf("%s/%s.png", dir, name) :
			g_strdup_printf("%s/%s (%d).png", dir, name, i);
		int fd = open(file, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
		if (fd >= 0) {
			close(fd);
			path = strdup(file);
		}
		ok = fd < 0 && errno == EEXIST; // (then the next number)
		g_free(file);
	}
	g_free(dir);
	return path;
}

/* It was asked for by an app: for that alone, and gone when the next one is. (Where
 * only this user can read, and which is empty after they log out.) */
static char *file_for_app(void) {
	static char *last;
	static unsigned count;
	const char *dir = getenv("XDG_RUNTIME_DIR");
	if (last) {
		unlink(last);
		free(last);
		last = NULL;
	}
	if (!dir || asprintf(&last, "%s/qoo-picture-%d-%u.png", dir, (int)getpid(), ++count) < 0) {
		return last = NULL;
	}
	/* (Made here, so that nobody else can read it, whatever is usual for files.) */
	int fd = open(last, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
	if (fd < 0) {
		free(last);
		return last = NULL;
	}
	close(fd);
	return strdup(last);
}

static void picture_done(void *data, bool ok, const char *png, size_t size) {
	struct taken *taken = data;
	struct qoo_server *server = taken->server;
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, taken->cursor);
	if (cursor && cursor->serial != taken->serial) {
		cursor = NULL;
	}
	const char *path = ok ? taken->path : NULL;
	int w = 0, h = 0;
	const uint32_t *small = qoo_shot_small(taken->job, &w, &h);
	if (taken->picked) {
		taken->picked->width = taken->width;
		taken->picked->height = taken->height;
		taken->picked->color = small ? small[0] : 0;
	}
	bool app = taken->picked && taken->picked->app;
	/* (Without room for the file there can still be one to paste.) */
	bool copied = !app && cursor && png && size && !server->locked &&
		qoo_clip_set_picture(cursor, png, size);
	if (!ok && taken->path) {
		unlink(taken->path);
	}
	if (cursor && !app && (path || copied)) {
		char *file = path ? g_path_get_basename(path) : NULL;
		/* Without a file opener, say where to find it instead of offering a click. */
		bool opens = path && qoo_program_exists("xdg-open");
		if (path && !opens) {
			char *dir = g_path_get_dirname(path);
			char *folder = g_path_get_basename(dir);
			char *where = g_build_filename(folder, file, NULL);
			g_free(folder);
			g_free(dir);
			g_free(file);
			file = where;
		}
		qoo_notify_picture(server, cursor, !path ? "Screenshot copied" :
			copied ? "Screenshot saved and copied" : "Screenshot saved",
			file ? file : taken->path ? "There was no room to save it." : "",
			opens ? path : NULL, small, w, h);
		g_free(file);
	} else if (cursor && !app) {
		qoo_notify_show(server, cursor, "No screenshot", "The picture could not be taken.");
	}
	qoo_picked_answer(taken->picked, ok && (path || copied || app) ? QOO_PICK_DONE : QOO_PICK_NOT, path,
		"the picture could not be taken");
	free(taken->path);
	free(taken);
}

/* The picture of that part (NULL: all) of the screen there. */
static void take(struct qoo_cursor *cursor, struct qoo_output *output,
		struct qoo_audience *audience, const struct wlr_box *part, bool color,
		struct qoo_picked *picked) {
	struct taken *taken = calloc(1, sizeof(*taken));
	const char *why = "The picture could not be taken.";
	if (picked) {
		picked->by = NULL;
	}
	if (taken) {
		taken->server = cursor->server;
		taken->cursor = cursor->id;
		taken->serial = cursor->serial;
		taken->picked = picked;
		/* (Somebody who opens no apps here has no files here either.) */
		taken->path = color ? NULL : picked && picked->app ? file_for_app() :
			qoo_may_open(cursor) ? file_for() : NULL;
		taken->job = qoo_shot_clean(cursor, output, audience, part, taken->path,
			&taken->width, &taken->height, picture_done, taken, &why);
		if (taken->job) {
			return;
		}
		if (taken->path) {
			unlink(taken->path);
		}
		free(taken->path);
		free(taken);
	}
	if (!picked || !picked->app) {
		qoo_notify_show(cursor->server, cursor, "No screenshot", why);
	}
	qoo_picked_answer(picked, QOO_PICK_NOT, NULL, why);
}

/* ---- choosing ------------------------------------------------------------- */

/* The screen that they are at. False if they are at none. */
static bool screen_of(struct qoo_cursor *cursor, struct qoo_output **output,
		struct qoo_audience **audience) {
	*output = NULL;
	*audience = NULL;
	if (cursor->server->locked || !qoo_cursor_live(cursor) || qoo_lent(cursor)) {
		return false;
	}
	if (cursor->own) {
		*audience = qoo_audience_by_id(cursor->server, cursor->guest);
		return *audience && (*audience)->cursor == cursor && cursor->glass;
	}
	*output = cursor->guest ? NULL : qoo_cursor_output(cursor);
	return *output && qoo_output_enabled(*output) && !(*output)->sleeping;
}

/* The window at that place, and where it is there. */
static struct qoo_toplevel *window_at(struct qoo_pick *pick, struct wlr_box *box) {
	struct qoo_cursor *cursor = pick->cursor;
	struct qoo_hit hit;
	qoo_cursor_hit(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y, &hit);
	struct qoo_toplevel *toplevel = hit.toplevel ? hit.toplevel : hit.barred;
	if (!toplevel || !qoo_sees(cursor, toplevel)) {
		return NULL;
	}
	if (pick->audience) {
		return qoo_audience_finds(pick->audience, toplevel, box) ? toplevel : NULL;
	}
	struct qoo_map map;
	qoo_toplevel_frame_box(toplevel, box);
	qoo_toplevel_map(toplevel, &map);
	qoo_map_box(&map, box);
	return toplevel;
}

static double between(double v, double low, double high) {
	return v < low ? low : v > high ? high : v;
}

/* What is lit goes by where they are. */
static void follow(struct qoo_pick *pick) {
	if (pick->action) return;
	struct qoo_cursor *cursor = pick->cursor;
	struct wlr_box all = all_of(pick), lit = all;
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	if (pick->pressed && pick->what == QOO_PICK_PICTURE && !pick->dragged) {
		pick->dragged = fabs(x - pick->from_x) >= CLICK || fabs(y - pick->from_y) >= CLICK;
	}
	if (pick->dragged) {
		x = between(x, all.x, all.x + all.width);
		y = between(y, all.y, all.y + all.height);
		/* (A hand is between two points as often as not: to the nearest.) */
		int l = (int)lround(fmin(x, pick->from_x)), t = (int)lround(fmin(y, pick->from_y));
		lit = (struct wlr_box){l, t, (int)lround(fmax(x, pick->from_x)) - l,
			(int)lround(fmax(y, pick->from_y)) - t};
	} else if (pick->what == QOO_PICK_PICTURE && !pick->pressed) {
		struct wlr_box box;
		struct qoo_toplevel *toplevel = window_at(pick, &box);
		pick->window = toplevel ? toplevel->id : 0;
		if (toplevel && !wlr_box_intersection(&lit, &box, &all)) {
			lit = all;
		}
	} else if (pick->what == QOO_PICK_PICTURE) {
		lit = pick->lit; // (what they pressed on)
	} // (a screen, or a colour as it is there: all of it)
	bool first = !pick->noted;
	if (!wlr_box_equal(&lit, &pick->lit) || first || pick->dragged) {
		pick->lit = lit;
		pick->waits = true;
		wlr_output_schedule_frame(pick->audience ? pick->audience->wlr_output :
			pick->output->wlr_output);
	}
	if (first) {
		qoo_picks_draw(cursor->server, pick->output, pick->audience);
	}
}

static void tree_make(struct qoo_pick *pick) {
	struct qoo_server *server = pick->cursor->server;
	const float *color = pick->cursor->color;
	pick->tree = wlr_scene_tree_create(pick->audience ? pick->cursor->glass :
		server->layer_drags);
	for (int i = 0; i < 4; i++) {
		pick->edge[i] = wlr_scene_rect_create(pick->tree, 0, 0, color);
	}
	pick->note = wlr_scene_buffer_create(pick->tree, NULL);
}

/* Done with it, one way or the other. Who hears of it, if somebody does, is for the caller. */
static struct qoo_picked *put_away(struct qoo_cursor *cursor) {
	struct qoo_pick *pick = cursor->pick;
	struct qoo_picked *picked = pick->picked;
	struct qoo_output *output = pick->output;
	struct qoo_audience *audience = pick->audience;
	cursor->pick = NULL;
	wlr_scene_node_destroy(&pick->tree->node);
	if (pick->timer) {
		wl_event_source_remove(pick->timer);
	}
	free(pick->dark);
	free(pick->noted);
	free(pick);
	redraw(cursor->server, output, audience); // (somebody else may still be choosing there)
	/* Whatever is under it is told of it again, and says what it is to look like. */
	qoo_cursor_leave_cseat(cursor);
	qoo_cursor_default_image(cursor);
	if (picked) {
		picked->by = NULL;
	}
	return picked;
}

void qoo_pick_end(struct qoo_cursor *cursor) {
	if (cursor->pick) {
		qoo_picked_answer(put_away(cursor), QOO_PICK_NOT, NULL, "cancelled");
	}
}

static void finish(struct qoo_cursor *cursor, bool whole) {
	struct qoo_pick *pick = cursor->pick;
	struct qoo_output *output = pick->output;
	struct qoo_audience *audience = pick->audience;
	struct wlr_box lit = pick->lit;
	enum qoo_pick_what what = pick->what;
	struct qoo_picked *picked = put_away(cursor);
	if (what == QOO_PICK_COLOR) {
		double x, y;
		qoo_cursor_glass(cursor, &x, &y);
		lit = (struct wlr_box){(int)floor(x), (int)floor(y), 1, 1};
		take(cursor, output, audience, &lit, true, picked);
	} else if (what == QOO_PICK_SCREEN) {
		if (picked) {
			snprintf(picked->screen, sizeof(picked->screen), "%s",
				output ? output->wlr_output->name : "");
		}
		qoo_picked_answer(picked, QOO_PICK_DONE, NULL, NULL);
	} else {
		take(cursor, output, audience, whole ? NULL : &lit, false, picked);
	}
}

static int waited(void *data) {
	struct qoo_cursor *cursor = data;
	qoo_pick_end(cursor);
	qoo_cursor_update_pointer(cursor, qoo_now_msec());
	return 0;
}

/* They are to choose. `picked` hears what came of it; NULL: it is a picture for
 * themselves. Asked again while they are at it, that ends it. */
bool qoo_pick_start(struct qoo_cursor *cursor, enum qoo_pick_what what,
		struct qoo_picked *picked) {
	struct qoo_output *output;
	struct qoo_audience *audience;
	if (cursor->pick && !picked) {
		qoo_pick_end(cursor);
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
		return false;
	}
	struct qoo_pick *pick = NULL;
	if (cursor->pick || !screen_of(cursor, &output, &audience) ||
			!(pick = calloc(1, sizeof(*pick)))) {
		qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "nobody is there to choose");
		return false;
	}
	qoo_cursor_end_interactive(cursor);
	*pick = (struct qoo_pick){.cursor = cursor, .what = what, .picked = picked,
		.output = output, .audience = audience};
	if (picked) {
		picked->by = cursor;
	}
	if (picked && picked->app) {
		pick->timer = wl_event_loop_add_timer(cursor->server->loop, waited, cursor);
		wl_event_source_timer_update(pick->timer, APP_MS);
	}
	tree_make(pick);
	cursor->pick = pick;
	qoo_cursor_set_shape(cursor, QOO_SHAPE_CROSSHAIR);
	follow(pick);
	return true;
}

/* All of the screen they are at, now. */
void qoo_pick_whole(struct qoo_cursor *cursor, struct qoo_picked *picked) {
	struct qoo_output *output;
	struct qoo_audience *audience;
	qoo_pick_end(cursor);
	if (screen_of(cursor, &output, &audience)) {
		take(cursor, output, audience, NULL, false, picked);
	} else {
		qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "that cursor is at no screen");
	}
}

/* That part of it: a window (`box` is not used), or an area. */
void qoo_pick_part(struct qoo_cursor *cursor, struct qoo_toplevel *window,
		const struct wlr_box *box, struct qoo_picked *picked) {
	struct qoo_pick where = {.cursor = cursor};
	struct wlr_box part, spot;
	qoo_pick_end(cursor);
	const char *why = "that cursor is at no screen";
	if (screen_of(cursor, &where.output, &where.audience)) {
		struct wlr_box all = all_of(&where);
		bool there = true;
		why = window ? "that window is not on that cursor's screen" :
			"that is no part of that cursor's screen";
		if (window && where.audience) {
			there = qoo_audience_finds(where.audience, window, &spot);
		} else if (window) {
			struct qoo_map map;
			there = qoo_toplevel_visible(window) && !qoo_toplevel_view(window) &&
				window->output == where.output && qoo_sees(cursor, window);
			qoo_toplevel_frame_box(window, &spot);
			qoo_toplevel_map(window, &map);
			qoo_map_box(&map, &spot);
		} else {
			spot = *box;
		}
		if (there && wlr_box_intersection(&part, &spot, &all)) {
			take(cursor, where.output, where.audience, &part, false, picked);
			return;
		}
	}
	qoo_picked_answer(picked, QOO_PICK_NOT, NULL, why);
}

/* ---- what they do --------------------------------------------------------- */

void qoo_pick_move(struct qoo_cursor *cursor) {
	struct qoo_pick *pick = cursor->pick;
	struct qoo_output *output, *before = pick->output;
	struct qoo_audience *audience;
	if (!screen_of(cursor, &output, &audience) || audience != pick->audience) {
		qoo_pick_end(cursor); // (what they were looking at is not there any more)
		return;
	}
	if (output != before && !pick->pressed) { // on to another screen
		pick->output = output;
		free(pick->noted);
		pick->noted = NULL;
		redraw(cursor->server, before, NULL);
	}
	follow(pick);
}

static int action_at(struct qoo_pick *pick, double x, double y) {
	for (int i = 0; i < 2; i++) {
		if (wlr_box_contains_point(&pick->buttons[i],
				x - pick->note->node.x, y - pick->note->node.y)) return i + 1;
	}
	return 0;
}

static bool pressed(struct qoo_cursor *cursor, uint32_t button, bool down) {
	struct qoo_pick *pick = cursor->pick;
	if (down) {
		if (button == BTN_RIGHT) {
			qoo_pick_end(cursor);
		} else if (button == BTN_LEFT && !pick->pressed) {
			qoo_pick_move(cursor);
			if (cursor->pick) {
				pick->pressed = true;
				qoo_cursor_glass(cursor, &pick->from_x, &pick->from_y);
				pick->action = action_at(pick, pick->from_x, pick->from_y);
			}
		}
		return true;
	}
	if (button != BTN_LEFT || !pick->pressed) {
		return false; // (it went down before this began)
	}
	if (pick->action) {
		double x, y;
		qoo_cursor_glass(cursor, &x, &y);
		if (pick->action != action_at(pick, x, y)) {
			pick->pressed = false;
			pick->action = 0;
			follow(pick);
		} else if (pick->action == 1) {
			finish(cursor, true);
		} else {
			qoo_pick_end(cursor);
		}
		return true;
	}
	follow(pick);
	if (pick->dragged && (pick->lit.width < CLICK / 2 || pick->lit.height < CLICK / 2)) {
		pick->pressed = pick->dragged = false; // (a line is no picture)
		follow(pick);
		return true;
	}
	finish(cursor, !pick->dragged && !pick->window);
	return true;
}

/* False: that button is none of its business. */
bool qoo_pick_button(struct qoo_cursor *cursor, uint32_t button, bool down) {
	bool taken = pressed(cursor, button, down);
	if (!cursor->pick) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec()); // (on to what is there)
	}
	return taken;
}

void qoo_pick_key(struct qoo_cursor *cursor, xkb_keysym_t sym) {
	if (sym == XKB_KEY_Escape) {
		qoo_pick_end(cursor);
	} else if ((sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter || sym == XKB_KEY_space) &&
			cursor->pick->what == QOO_PICK_PICTURE) {
		finish(cursor, true);
	} else if (sym == XKB_KEY_Print) {
		qoo_pick_end(cursor); // (the key that began it)
	}
	if (!cursor->pick) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* The screens are others now, or one of them has gone: what was being chosen there
 * was of what there was. NULL: all of them. */
void qoo_picks_drop(struct qoo_server *server, struct qoo_output *output) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->pick && (!output || cursor->pick->output == output)) {
			qoo_pick_end(cursor);
		}
	}
}
