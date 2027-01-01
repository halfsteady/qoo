/*
 * While the apps are being asked to close, the keys and the rest of the
 * screen stay theirs. One note on a monitor, and one in each person's own
 * picture. What it can say, and what they may do, comes from exit.c.
 */
#include <stdlib.h>
#include <string.h>

#include "audience.h"

enum { PAD = 12, GAP = 6, SHOW_W = 66, LINE = 22, SETTLE_MS = 500 };
enum choice { SHOW, CANCEL, ASK, ANYWAY, WAIT };

struct button {
	struct wlr_box box;
	enum choice choice;
	uint32_t id;
	char label[48];
};

struct line {
	int y, width;
	char words[216];
};

/* Also the hit map. All positions in the card are relative to its corner. */
struct card {
	struct wlr_box box;
	int dense;
	uint32_t generation;
	bool confirm;
	int nlines, nbuttons;
	struct line lines[7]; // heading, pending action, up to four windows, and how many more
	struct button buttons[6]; // a Show for each, Not now, and the override
};

struct qoo_exit_note {
	struct wlr_scene_buffer *node;
	struct card card;
	uint32_t since;
};

static void button(struct card *card, enum choice choice, uint32_t id, const char *label,
		int x, int y, int width, int height) {
	struct button *b = &card->buttons[card->nbuttons++];
	b->choice = choice;
	b->id = id;
	b->box = (struct wlr_box){x, y, width, height};
	qoo_text_copy(b->label, sizeof(b->label), label);
}

static void line(struct card *card, int y, int width, const char *words) {
	struct line *l = &card->lines[card->nlines++];
	l->y = y;
	l->width = width;
	qoo_text_copy(l->words, sizeof(l->words), words);
	g_strdelimit(l->words, "\r\n\t", ' ');
}

static void layout(struct card *card, const struct qoo_exit_waiting *info, int rows,
		int high, bool confirm) {
	const struct qoo_blocker *first = info->rows;
	int width = card->box.width - 2 * PAD, y = PAD;
	char title[216], words[216], anyway[48];
	snprintf(anyway, sizeof(anyway), "%s anyway%s", info->action, confirm ? "" : "…");
	if (confirm) {
		snprintf(title, sizeof(title), "%s?", anyway);
	} else if (info->save_failed) {
		strcpy(title, "Could not save the session");
	} else if (!info->requester) {
		snprintf(title, sizeof(title), "%s", info->about);
	} else if (info->count == 1 && first->absent[0]) {
		snprintf(title, sizeof(title), "%s’s window is open, and %s isn’t here.", first->absent, first->absent);
	} else if (info->count == 1 && !strcmp(first->label, "another person")) {
		snprintf(title, sizeof(title), "Waiting for another person to close a window");
	} else if (info->count == 1) {
		snprintf(title, sizeof(title), "Waiting for %s to close", first->label);
	} else {
		snprintf(title, sizeof(title), "Waiting for %d windows to close", info->count);
	}
	card->confirm = confirm;
	line(card, y, width, title);
	y += LINE;
	if (confirm || info->count == 1) {
		if (info->save_failed) {
			strcpy(words, "Window places won’t be remembered.");
		} else if (confirm) {
			snprintf(words, sizeof(words), "Unsaved changes may be lost.");
		} else if (!info->requester) {
			snprintf(words, sizeof(words), "%s is still open.", first->label);
		} else if (first->absent[0]) {
			snprintf(words, sizeof(words), "%s", info->after);
		} else {
			snprintf(words, sizeof(words), "%s %s", info->after, first->hung ?
				"It is not responding." : "It may be asking something.");
		}
		line(card, y, width, words);
		y += LINE;
	} else {
		if (info->requester) {
			line(card, y, width, info->after);
			y += LINE;
		}
		for (int i = 0; i < rows; i++) {
			const struct qoo_blocker *row = &info->rows[i];
			snprintf(words, sizeof(words), "%s%s", row->label,
				row->absent[0] ? " (not here)" : row->hung ? " (not responding)" : "");
			line(card, y + (high - 16) / 2, width - (row->show ? SHOW_W + GAP : 0), words);
			if (row->show) {
				button(card, SHOW, row->id, "Show", PAD + width - SHOW_W, y, SHOW_W, high);
			}
			y += high + 2;
		}
		if (info->count > rows) {
			snprintf(words, sizeof(words), "and %d more", info->count - rows);
			line(card, y, width, words);
			y += LINE;
		}
	}
	bool show = !confirm && info->count == 1 && first->show;
	if (info->admin || show) {
		y += GAP;
		int x = PAD;
		if (show) {
			button(card, SHOW, first->id, "Show", x, y, SHOW_W, high);
			x += SHOW_W + GAP;
		}
		if (info->admin && !info->requester) {
			button(card, CANCEL, 0, "Not now", x, y, PAD + width - x, high);
		} else if (info->admin) {
			/* The same press again should keep waiting, never confirm. */
			int rest = PAD + width - x - GAP;
			int left = (rest - (show ? SHOW_W + GAP : 0)) / 2;
			button(card, confirm ? ANYWAY : CANCEL, 0, confirm ? anyway : "Not now",
				x, y, left, high);
			button(card, confirm ? WAIT : ASK, 0, confirm ? (info->save_failed ? "Back" : "Keep waiting") : anyway,
				x + left + GAP, y, rest - left, high);
		}
		y += high;
	}
	card->box.height = y + PAD;
}

static bool draw(struct qoo_exit_note *note, const struct card *card) {
	struct wlr_buffer *buffer;
	int w = card->box.width, h = card->box.height;
	cairo_t *cr = qoo_canvas_begin_at(card->dense, w, h, &buffer);
	if (!cr) return false;
	const float white[4] = {0.95f, 0.96f, 0.98f, 1};
	const float soft[4] = {0.80f, 0.82f, 0.87f, 1};
	qoo_card(cr, 0, 0, w, h, QOO_CARD);
	for (int i = 0; i < card->nlines; i++) {
		const struct line *l = &card->lines[i];
		cairo_save(cr);
		cairo_rectangle(cr, PAD, l->y, l->width, LINE);
		cairo_clip(cr);
		qoo_text_name(cr, i ? "Sans 9" : "Sans Bold 10", l->words,
			PAD, l->y, l->width, i ? soft : white);
		cairo_restore(cr);
	}
	for (int i = 0; i < card->nbuttons; i++) {
		const struct button *b = &card->buttons[i];
		struct wlr_box at = b->box;
		qoo_rounded_rect(cr, at.x, at.y, at.width, at.height, 7);
		if (b->choice == ANYWAY) {
			cairo_set_source_rgb(cr, 0.73, 0.21, 0.19);
		} else if (b->choice == SHOW || b->choice == WAIT) {
			cairo_set_source_rgb(cr, 0.21, 0.39, 0.76);
		} else {
			cairo_set_source_rgba(cr, 1, 1, 1, 0.11);
		}
		cairo_fill(cr);
		int tw, th;
		qoo_text_size("Sans Bold 9", b->label, at.width, &tw, &th);
		qoo_text_draw(cr, "Sans Bold 9", b->label, at.x + (at.width - tw) / 2,
			at.y + (at.height - th) / 2, at.width, white);
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(note->node, buffer);
	wlr_buffer_drop(buffer);
	return true;
}

/* A dialog can be anywhere, also in a view that has been panned or zoomed. */
static bool clear_of_questions(struct qoo_server *server, struct qoo_audience *own,
		const struct wlr_box *box) {
	struct qoo_toplevel *w;
	wl_list_for_each(w, &server->toplevels, link) {
		if (!w->mapped || w->widget || !qoo_toplevel_parent(w)) continue;
		struct wlr_box frame, part;
		if (own) {
			if (!qoo_audience_finds(own, w, &frame)) continue;
		} else {
			if (!qoo_toplevel_showing(w)) continue;
			struct qoo_map map;
			qoo_toplevel_frame_box(w, &frame);
			qoo_toplevel_map(w, &map);
			qoo_map_box(&map, &frame);
		}
		if (wlr_box_intersection(&part, &frame, box)) return false;
	}
	return true;
}

static bool place(struct qoo_cursor *cursor, struct qoo_audience *own,
		const struct qoo_exit_waiting *info, bool confirm, struct card *card) {
	struct wlr_box area;
	qoo_cursor_glass_area(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y, &area);
	if (area.width < 240 || area.height <= 0 || info->count < 1) return false;
	bool touch = qoo_touch_area(cursor, &area) || area.width < 378;
	int high = touch ? 44 : 32, margin = touch ? 0 : PAD;
	/* Keep a person's name and a long app name together when there is room. */
	bool long_name = info->count == 1 && (g_utf8_strlen(info->rows[0].label, -1) > 20 ||
		info->rows[0].absent[0] || strlen(info->after) > 26);
	int width = touch ? area.width : MIN(area.width - 2 * margin, long_name ? 420 : 354);
	for (int rows = MIN(info->count, 4); rows > 0; rows--) {
		memset(card, 0, sizeof(*card));
		card->generation = info->generation;
		card->dense = own ? own->dense : 1;
		card->box.width = width;
		layout(card, info, rows, high, confirm);
		if (card->box.height + 2 * margin <= area.height) {
			/* Start below the bar on a phone. On a monitor leave the
			 * top right for notifications and try the bottom right first. */
			for (int i = 0; i < (touch ? 2 : 4); i++) {
				bool bottom = touch ? i == 1 : i < 2;
				card->box.x = area.x + (i & 1 ? margin : area.width - width - margin);
				card->box.y = area.y + (bottom ? area.height - card->box.height - margin : margin);
				if (clear_of_questions(cursor->server, own, &card->box)) return true;
			}
		}
		if (confirm) break;
	}
	/* A question fitted to a phone may take up every corner. Leave a way
	 * to cancel in the bar, until there is room for the whole note again. */
	if (!info->admin) return false;
	struct qoo_output *out = own ? NULL : qoo_cursor_output(cursor);
	int top = out ? out->box.y : 0;
	if (area.y - top < high) return false;
	card->box = (struct wlr_box){area.x + area.width - width, top, width, high};
	if (!clear_of_questions(cursor->server, own, &card->box)) return false;
	card->confirm = false;
	card->nbuttons = card->nlines = 0;
	line(card, (high - 16) / 2, width - 112, "Waiting for windows to close");
	button(card, CANCEL, 0, "Not now", width - 90, 0, 90, high);
	return true;
}

void qoo_exit_note_drop(struct qoo_cursor *cursor) {
	struct qoo_exit_note *note = cursor->exit_note;
	if (!note) return;
	cursor->exit_note = NULL;
	if (!cursor->own) qoo_arrange_changed_at(cursor->server, &note->card.box);
	wlr_scene_node_destroy(&note->node->node);
	free(note);
}

static void display(struct qoo_cursor *cursor, struct qoo_audience *own,
		const struct qoo_exit_waiting *info, bool confirm) {
	struct qoo_exit_note *note = cursor->exit_note;
	struct card card;
	if (!info || cursor->launcher || !place(cursor, own, info, confirm, &card)) {
		qoo_exit_note_drop(cursor);
		return;
	}
	if (note && !memcmp(&note->card, &card, sizeof(card))) return;
	if (!note) {
		note = calloc(1, sizeof(*note));
		if (!note) return;
		note->node = wlr_scene_buffer_create(own ? cursor->glass : cursor->server->layer_popups, NULL);
		if (!note->node) {
			free(note);
			return;
		}
		cursor->exit_note = note;
	} else if (!own) {
		qoo_arrange_changed_at(cursor->server, &note->card.box);
	}
	if (!draw(note, &card)) {
		qoo_exit_note_drop(cursor);
		return;
	}
	note->card = card;
	note->since = qoo_now_msec();
	wlr_scene_node_set_position(&note->node->node, card.box.x, card.box.y);
	if (!own) qoo_arrange_changed_at(cursor->server, &card.box);
}

static bool confirming(struct qoo_cursor *cursor, const struct qoo_exit_waiting *info) {
	struct qoo_exit_note *note = cursor->exit_note;
	return note && note->card.confirm && info->admin && info->generation == note->card.generation;
}

/* Also called as each person's picture is made, before it goes to them. */
void qoo_exit_note_follow(struct qoo_cursor *cursor) {
	struct qoo_audience *own = qoo_audience_by_id(cursor->server, cursor->guest);
	struct qoo_exit_waiting info;
	if (!own || !cursor->glass || !own->over->node.enabled || !qoo_exit_waiting(cursor, &info) ||
			(!cursor->visits && !qoo_guest_heard(cursor))) {
		qoo_exit_note_drop(cursor);
		return;
	}
	display(cursor, own, &info, confirming(cursor, &info));
}

/* On a shared monitor the person who asked comes first. Another cursor
 * cannot answer their note. Each separate view has its own answers. */
void qoo_exit_notes(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->own) {
			qoo_exit_note_follow(cursor);
		} else if (cursor->exit_note && (!qoo_cursor_output(cursor) || !qoo_cursor_here(cursor))) {
			qoo_exit_note_drop(cursor);
		}
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct qoo_cursor *by = NULL;
		struct qoo_exit_waiting best = {0};
		wl_list_for_each_reverse(cursor, &server->cursors, link) {
			if (cursor->own || qoo_cursor_output(cursor) != output) continue;
			struct qoo_exit_waiting info;
			if (!server->locked && !output->visit && qoo_output_enabled(output) && qoo_cursor_local(cursor) &&
					qoo_cursor_here(cursor) && qoo_exit_waiting(cursor, &info) &&
					(!by || (!best.requester && (info.requester || (info.admin && !best.admin))))) {
				if (by) qoo_exit_note_drop(by);
				by = cursor;
				best = info;
			} else {
				qoo_exit_note_drop(cursor);
			}
		}
		if (by) display(by, NULL, &best, confirming(by, &best));
	}
}

bool qoo_exit_note_at(struct qoo_cursor *cursor, double x, double y) {
	if (cursor->own) {
		return cursor->exit_note && wlr_box_contains_point(&cursor->exit_note->card.box, x, y);
	}
	struct qoo_cursor *other;
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (other->exit_note && !other->own &&
				wlr_box_contains_point(&other->exit_note->card.box, x, y)) return true;
	}
	return false;
}

void qoo_exit_note_press(struct qoo_cursor *cursor, double x, double y) {
	struct qoo_exit_note *note = cursor->exit_note;
	if (!note || cursor->launcher) return;
	struct qoo_exit_waiting info;
	if (!qoo_exit_waiting(cursor, &info) || info.generation != note->card.generation) return;
	struct card *card = &note->card;
	for (int i = 0; i < card->nbuttons; i++) {
		struct button *b = &card->buttons[i];
		if (!wlr_box_contains_point(&b->box, x - card->box.x, y - card->box.y)) continue;
		if (b->choice == SHOW) {
			if (b->id) qoo_exit_answer(cursor, b->id, false);
		} else if (info.admin) {
			if (b->choice == ASK || b->choice == WAIT) {
				struct qoo_audience *own = cursor->own ?
					qoo_audience_by_id(cursor->server, cursor->guest) : NULL;
				display(cursor, own, &info, b->choice == ASK);
			} else if (b->choice == CANCEL) {
				qoo_exit_answer(cursor, 0, false);
			} else if (card->confirm && qoo_now_msec() - note->since >= SETTLE_MS) {
				/* A double tap, or a press already on its way to where
				 * the question just moved, is not an answer. */
				qoo_exit_answer(cursor, 0, true);
			}
		}
		return;
	}
}

void qoo_exit_note_private(struct qoo_cursor *cursor, pixman_region32_t *hidden) {
	struct qoo_cursor *other;
	wl_list_for_each(other, &cursor->server->cursors, link) {
		if (!other->exit_note || other->own || (other == cursor && !qoo_lent(cursor))) continue;
		struct wlr_box b = other->exit_note->card.box;
		pixman_region32_union_rect(hidden, hidden, b.x, b.y, b.width, b.height);
	}
}

void qoo_exit_note_describe(struct qoo_cursor *cursor, FILE *out) {
	if (!cursor->exit_note || cursor->server->ipc_cursor || cursor->server->locked) {
		fputs("null", out);
		return;
	}
	const struct card *card = &cursor->exit_note->card;
	fprintf(out, "{\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"title\":",
		card->box.x, card->box.y, card->box.width, card->box.height);
	qoo_json_string(out, card->lines[0].words);
	fputs(",\"lines\":[", out);
	for (int i = 0; i < card->nlines; i++) {
		if (i) fputc(',', out);
		qoo_json_string(out, card->lines[i].words);
	}
	fputs("],\"buttons\":[", out);
	for (int i = 0; i < card->nbuttons; i++) {
		const struct button *b = &card->buttons[i];
		fprintf(out, "%s{\"label\":", i ? "," : "");
		qoo_json_string(out, b->label);
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}",
			card->box.x + b->box.x, card->box.y + b->box.y, b->box.width, b->box.height);
	}
	fputs("]}", out);
}
