/*
 * How loud or how bright it is, over everything on a screen for a moment: what a key that
 * changes that has to show for it.
 *
 * It is of the machine, so everybody at that monitor sees it, whoever pressed the key. There
 * is one at a time on each: the next press changes what it says and where its bar ends, and
 * leaves it where it is. It is over the lock screen as well, as the keys work there, and
 * under the pointers. Nothing in it can be pressed: a click goes to what is behind it.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "shell.h"
#include "sound.h"

#define LEVEL_W 292
#define LEVEL_H 56
#define LEVEL_BELOW 72 // from the bottom of the screen
#define LEVEL_BAR 168
#define LEVEL_MS 1200

struct level {
	struct wl_list link;
	struct qoo_output *output;
	struct wl_listener gone; // that screen is
	struct wlr_scene_buffer *node;
	struct wl_event_source *timer;
	enum qoo_level_of what;
	int percent;
	bool off;
};

static struct wl_list levels;

/* ---- what they look like, here and in the bar --------------------------------- */

static void cut_off(cairo_t *cr, double x, double y, double size) {
	/* (With some room about the line, whatever is behind it.) */
	for (int cut = 1; cut >= 0; cut--) {
		cairo_move_to(cr, x + size * 0.14, y + size * 0.14);
		cairo_line_to(cr, x + size * 0.86, y + size * 0.86);
		cairo_set_operator(cr, cut ? CAIRO_OPERATOR_DEST_OUT : CAIRO_OPERATOR_OVER);
		cairo_set_line_width(cr, size * (cut ? 0.26 : 0.09));
		cairo_stroke(cr);
	}
}

/* A loudspeaker in a square of that size: the louder, the more comes out of it. */
void qoo_draw_speaker(cairo_t *cr, double x, double y, double size, int level, bool muted,
		const float color[4]) {
	double s = size, cy = y + s / 2;
	cairo_save(cr);
	cairo_push_group(cr);
	cairo_new_path(cr);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], color[3]);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_move_to(cr, x + s * 0.07, cy - s * 0.13);
	cairo_line_to(cr, x + s * 0.22, cy - s * 0.13);
	cairo_line_to(cr, x + s * 0.44, cy - s * 0.32);
	cairo_line_to(cr, x + s * 0.44, cy + s * 0.32);
	cairo_line_to(cr, x + s * 0.22, cy + s * 0.13);
	cairo_line_to(cr, x + s * 0.07, cy + s * 0.13);
	cairo_close_path(cr);
	cairo_set_line_width(cr, s * 0.07);
	cairo_fill_preserve(cr);
	cairo_stroke(cr);
	int waves = level <= 0 ? 0 : level < 50 ? 1 : 2;
	cairo_set_line_width(cr, s * 0.085);
	for (int i = 0; i < waves; i++) {
		cairo_new_path(cr);
		cairo_arc(cr, x + s * 0.44, cy, s * (0.24 + 0.19 * i), -0.75, 0.75);
		cairo_stroke(cr);
	}
	if (muted) cut_off(cr, x, y, s);
	cairo_pop_group_to_source(cr);
	cairo_paint(cr);
	cairo_restore(cr);
}

void qoo_draw_microphone(cairo_t *cr, double x, double y, double size, bool muted,
		const float color[4]) {
	double s = size, cx = x + s / 2;
	cairo_save(cr);
	cairo_push_group(cr);
	cairo_new_path(cr);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], color[3]);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	qoo_rounded_rect(cr, cx - s * 0.14, y + s * 0.08, s * 0.28, s * 0.50, s * 0.14);
	cairo_fill(cr);
	cairo_set_line_width(cr, s * 0.085);
	cairo_arc(cr, cx, y + s * 0.45, s * 0.27, 0.05, M_PI - 0.05);
	cairo_stroke(cr);
	cairo_move_to(cr, cx, y + s * 0.73);
	cairo_line_to(cr, cx, y + s * 0.90);
	cairo_stroke(cr);
	if (muted) cut_off(cr, x, y, s);
	cairo_pop_group_to_source(cr);
	cairo_paint(cr);
	cairo_restore(cr);
}

static void draw_sun(cairo_t *cr, double x, double y, double size, const float color[4]) {
	double cx = x + size / 2, cy = y + size / 2;
	cairo_save(cr);
	cairo_new_path(cr);
	cairo_set_source_rgba(cr, color[0], color[1], color[2], color[3]);
	cairo_arc(cr, cx, cy, size * 0.19, 0, 2 * M_PI);
	cairo_fill(cr);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_set_line_width(cr, size * 0.085);
	for (int i = 0; i < 8; i++) {
		double dx = cos(i * M_PI / 4), dy = sin(i * M_PI / 4);
		cairo_move_to(cr, cx + dx * size * 0.31, cy + dy * size * 0.31);
		cairo_line_to(cr, cx + dx * size * 0.43, cy + dy * size * 0.43);
	}
	cairo_stroke(cr);
	cairo_restore(cr);
}

/* ---- on a screen --------------------------------------------------------------- */

static void level_draw(struct level *level, const char *instead) {
	static const float text[4] = {0.94f, 0.95f, 0.97f, 1}, dim[4] = {0.62f, 0.64f, 0.69f, 1};
	struct wlr_box *box = &level->output->box;
	int w = LEVEL_W < box->width - 16 ? LEVEL_W : box->width - 16, h = LEVEL_H, tw, th;
	struct wlr_buffer *buffer;
	cairo_t *cr = w > 0 ? qoo_canvas_begin(w, h, &buffer) : NULL;
	if (!cr) {
		return;
	}
	qoo_rounded_rect(cr, 0.5, 0.5, w - 1, h - 1, 14);
	cairo_set_source_rgba(cr, 0.10, 0.11, 0.14, 0.96);
	cairo_fill_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.12);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
	const float *color = level->off || instead ? dim : text;
	double ix = 18, iy = (h - 24) / 2.0;
	if (level->what == QOO_LEVEL_SPEAKER) {
		qoo_draw_speaker(cr, ix, iy, 24, level->percent, level->off || instead, color);
	} else if (level->what == QOO_LEVEL_MICROPHONE) {
		qoo_draw_microphone(cr, ix, iy, 24, level->off || instead, color);
	} else {
		draw_sun(cr, ix, iy, 24, color);
	}
	char words[16];
	snprintf(words, sizeof(words), "%d%%", level->percent);
	const char *says = instead ? instead : level->off ? "Muted" : words;
	if (instead) {
		qoo_text_size("Sans 11", says, w - 74, &tw, &th);
		qoo_text_draw(cr, "Sans 11", says, 58, (h - th) / 2.0, w - 74, text);
	} else {
		double left = 58, bar = w - LEVEL_W + LEVEL_BAR, full = level->percent / 100.0;
		full = bar * (full > 1 ? 1 : full);
		qoo_rounded_rect(cr, left, h / 2.0 - 3, bar, 6, 3);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.16);
		cairo_fill(cr);
		if (level->percent > 0) {
			qoo_rounded_rect(cr, left, h / 2.0 - 3, full < 6 ? 6 : full, 6, 3);
			cairo_set_source_rgba(cr, color[0], color[1], color[2], level->off ? 0.55 : 0.95);
			cairo_fill(cr);
		}
		qoo_text_size("Sans 10", says, 0, &tw, &th);
		qoo_text_draw(cr, "Sans 10", says, w - 14 - tw, (h - th) / 2.0, 0, color);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(level->node, buffer);
	wlr_buffer_drop(buffer);
	int y = box->height - h - LEVEL_BELOW;
	wlr_scene_node_set_position(&level->node->node, box->x + (box->width - w) / 2,
		box->y + (y > 8 ? y : 8));
}

static void level_end(struct level *level) {
	wl_event_source_remove(level->timer);
	wlr_scene_node_destroy(&level->node->node);
	wl_list_remove(&level->gone.link);
	wl_list_remove(&level->link);
	free(level);
}

static int level_over(void *data) {
	level_end(data);
	return 0;
}

static void level_gone(struct wl_listener *listener, void *data) {
	struct level *level = wl_container_of(listener, level, gone);
	level_end(level);
}

/* `off`: it is muted. `instead`: there is none, and this is what there is to say. */
void qoo_level_show(struct qoo_output *output, enum qoo_level_of what, int percent, bool off,
		const char *instead) {
	struct level *level = NULL, *each;
	if (!output || output->home || wlr_box_empty(&output->box)) {
		return;
	}
	if (!levels.next) wl_list_init(&levels);
	wl_list_for_each(each, &levels, link) {
		level = each->output == output ? each : level;
	}
	bool there = level != NULL;
	if (!level) {
		level = calloc(1, sizeof(*level));
		level->output = output;
		level->timer = wl_event_loop_add_timer(output->server->loop, level_over, level);
		level->node = wlr_scene_buffer_create(output->server->layer_lock, NULL);
		level->gone.notify = level_gone;
		wl_signal_add(&output->wlr_output->events.destroy, &level->gone);
		wl_list_insert(&levels, &level->link);
	}
	level->what = what;
	level->percent = percent;
	level->off = off;
	wlr_scene_node_raise_to_top(&level->node->node); // (the lock screen may have come since)
	level_draw(level, instead);
	wl_event_source_timer_update(level->timer, LEVEL_MS);
	if (!there) qoo_fade_in(output, level->node);
}

/* It is something else now, by whoever's hand: what is up says so too. */
void qoo_level_follow(enum qoo_level_of what, int percent, bool off) {
	struct level *level;
	if (!levels.next) {
		return;
	}
	wl_list_for_each(level, &levels, link) {
		if (level->what == what && (level->percent != percent || level->off != off)) {
			level->percent = percent;
			level->off = off;
			level_draw(level, NULL);
		}
	}
}

void qoo_level_finish(void) {
	struct level *level, *next;
	if (!levels.next) {
		return;
	}
	wl_list_for_each_safe(level, next, &levels, link) {
		level_end(level);
	}
}

/* For the control socket and tests: what is up, and where. */
void qoo_level_describe(FILE *out) {
	static const char *const names[] = {"volume", "microphone", "brightness"};
	struct level *level;
	const char *comma = "";
	fputc('[', out);
	if (levels.next) {
		wl_list_for_each(level, &levels, link) {
			fprintf(out, "%s{\"output\":\"%s\",\"of\":\"%s\",\"percent\":%d,\"off\":%s,"
				"\"x\":%d,\"y\":%d}", comma, level->output->wlr_output->name,
				names[level->what], level->percent, level->off ? "true" : "false",
				level->node->node.x, level->node->node.y);
			comma = ",";
		}
	}
	fputc(']', out);
}
