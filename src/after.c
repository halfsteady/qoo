/*
 * What is different after something an agent did.
 *
 * It clicks on Open, and wants to know whether there is a dialog now that it can
 * type in. For that it need not have a picture: "after 500 click 3 420 180" does
 * the click, and its answer says what is different when that has come to rest, or
 * when half a second is over.
 *
 * It is a comparison, and no more. That a window has appeared does not say that it
 * is there because of the click; that nothing has does not say that the click came
 * to nothing, or that nothing is about to. What it is told of is what it is told
 * of anyway (`windows`, `me`), on the desktop that its cursor is on; and what
 * happens out of its sight does not make the answer come any sooner.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "qoo.h"

/* As a window was then, for whoever has that cursor. */
struct seen {
	uint32_t id, opening;
	bool here;      // on the desktop it is on, and not put away
	uint64_t title; // in short
};

struct look {
	struct seen *windows;
	int n;
	int desktop;
	uint32_t output; // the screen it is on, by its serial
	uint32_t focus, focus_gen;
	uint32_t types; // the window that the keys go to: none while a menu has them
	const char *keys_to; // a constant
	bool failed; // there was no room for it
};

struct qoo_after {
	uint64_t until, began;
	struct look before, last;
	struct look from; // what is waited for is what is different from this
	bool input; // it is done with the pointer or with keys
};

/* How long from one look to the next. */
#define LOOK_MS 40

static uint64_t now_ms(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (uint64_t)now.tv_sec * 1000 + (uint64_t)now.tv_nsec / 1000000;
}

static uint64_t in_short(const char *text) { // (FNV-1a)
	uint64_t sum = 0xcbf29ce484222325;
	for (; text && *text; text++) {
		sum = (sum ^ (unsigned char)*text) * 0x100000001b3;
	}
	return sum;
}

static bool is_here(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	return !toplevel->minimized && qoo_toplevel_visible(toplevel) &&
		qoo_toplevel_with(toplevel, cursor);
}

/* How things are for that cursor now. */
static void look(struct qoo_cursor *cursor, struct look *look) {
	struct qoo_toplevel *toplevel;
	free(look->windows);
	struct qoo_output *output = NULL;
	*look = (struct look){.keys_to = qoo_cursor_keys_to(cursor)};
	look->desktop = qoo_cursor_desktop(cursor, &output);
	look->output = output ? output->serial : 0;
	look->focus = cursor->focus &&
		qoo_level_told(cursor, cursor->focus) >= QOO_SEE ? cursor->focus->id : 0;
	look->focus_gen = cursor->focus_gen;
	look->types = strcmp(look->keys_to, "window") ? 0 : look->focus;
	int most = wl_list_length(&cursor->server->toplevels);
	look->windows = calloc((size_t)most + 1, sizeof(*look->windows));
	look->failed = !look->windows;
	wl_list_for_each(toplevel, &cursor->server->toplevels, link) {
		enum qoo_level level = qoo_level_told(cursor, toplevel);
		if (look->windows && toplevel->mapped && level > QOO_NOTHING) {
			look->windows[look->n++] = (struct seen){.id = toplevel->id,
				.opening = toplevel->opening, .here = is_here(cursor, toplevel),
				.title = level >= QOO_SEE ? in_short(toplevel->xdg_toplevel->title) : 0};
		}
	}
}

static struct seen *find(struct look *look, struct seen *as) {
	for (int i = 0; i < look->n; i++) {
		if (look->windows[i].id == as->id && look->windows[i].opening == as->opening) {
			return &look->windows[i];
		}
	}
	return NULL;
}

/* What a window is called counts for the one the keys go to, or went to: others
 * can have a clock in theirs. */
static bool counts(struct look *a, struct look *b, struct seen *window) {
	return window->id == a->types || window->id == b->types;
}

/* Is that all the same? */
static bool same(struct look *a, struct look *b) {
	if (a->focus != b->focus || a->keys_to != b->keys_to || a->desktop != b->desktop ||
			a->output != b->output) {
		return false;
	}
	for (int side = 0; side < 2; side++) {
		struct look *one = side ? b : a, *other = side ? a : b;
		for (int i = 0; i < one->n; i++) {
			struct seen *window = &one->windows[i], *as = find(other, window);
			if (window->here != (as && as->here) || (window->here && counts(a, b, window) &&
					window->title != as->title)) {
				return false;
			}
		}
	}
	return true;
}

/* It is about to do something, and wants to know what is different within `ms`
 * after that. */
struct qoo_after *qoo_after_begin(struct qoo_cursor *cursor, int ms, bool input) {
	struct qoo_after *after = calloc(1, sizeof(*after));
	if (after) {
		after->until = (uint64_t)ms;
		after->input = input;
		look(cursor, &after->before);
	}
	return after;
}

/* It is over when something is different and has stayed as it is from one look to the
 * next (what came and went again is none of what is waited for), or when the time is.
 * (Where the keys went by the click itself is set aside; and if they are back where they
 * were before it, nothing is different either.) */
static int time_left(struct qoo_after *after, bool still) {
	uint64_t at = now_ms(), left = at < after->until ? after->until - at : 0;
	if (!left || after->before.failed || after->last.failed ||
			(still && !same(&after->from, &after->last) &&
			!same(&after->before, &after->last))) {
		return 0;
	}
	return left < LOOK_MS ? (int)left : LOOK_MS;
}

/* It is done: the time runs from here. Returns how long it is until the next look, 0 if
 * this was the last. */
int qoo_after_done(struct qoo_after *after, struct qoo_cursor *cursor) {
	after->began = now_ms();
	after->until += after->began;
	look(cursor, &after->last);
	/* (That the keys go to what was clicked, or back to a window from a menu that a
	 * Return has closed, is no reason to stop there: it is what comes of it that is
	 * waited for. A menu that has opened is, and a window that has gone; and so is
	 * where the keys go after a command for that.) */
	after->from = after->before; // (with the windows of that)
	if (after->input && strcmp(after->last.keys_to, "launcher")) {
		after->from.focus = after->last.focus;
		after->from.keys_to = after->last.keys_to;
	}
	return time_left(after, false);
}

/* One more look. Returns how long it is until the next one, 0 if this was the last. */
int qoo_after_look(struct qoo_after *after, struct qoo_cursor *cursor) {
	struct look now = {0};
	look(cursor, &now);
	bool still = same(&after->last, &now);
	free(after->last.windows);
	after->last = now;
	return time_left(after, still);
}

static void write_seen(FILE *out, struct qoo_server *server, struct qoo_cursor *cursor,
		uint32_t id, bool app) {
	struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, id);
	fprintf(out, "{\"id\":%u", id);
	if (toplevel && qoo_level_told(cursor, toplevel) < QOO_SEE) {
		fputs(",\"box\":true", out);
	} else if (toplevel) {
		fputs(",\"title\":", out);
		qoo_json_string(out, toplevel->xdg_toplevel->title);
		if (app) {
			fputs(",\"app_id\":", out);
			qoo_json_string(out, toplevel->xdg_toplevel->app_id);
		}
	}
	fputc('}', out);
}

/* What is different from before it did that, as it was at the last look. */
void qoo_after_write(struct qoo_after *after, struct qoo_cursor *cursor, FILE *out) {
	struct qoo_server *server = cursor->server;
	struct look *was = &after->before, *now = &after->last;
	if (was->failed || now->failed) {
		fputs("{\"state\":\"unknown\"}", out);
		return;
	}
	bool different = !same(was, now);
	fprintf(out, "{\"state\":\"%s\",\"ms\":%d", different ? "changed" : "unchanged",
		(int)(now_ms() - after->began));
	if (was->desktop != now->desktop || was->output != now->output) {
		/* (All that is there is new then: that is for a look at it.) */
		struct qoo_output *output = NULL;
		int desktop = qoo_cursor_desktop(cursor, &output);
		fputs(",\"output\":", out);
		if (output) {
			qoo_json_string(out, output->wlr_output->name);
		} else {
			fputs("null", out);
		}
		fprintf(out, ",\"desktop\":%d}", desktop + 1);
		return;
	} else {
		static const char *const words[] = {"appeared", "hidden", "gone", "titles"};
		for (int what = 0; what < 4; what++) {
			struct look *from = what == 0 || what == 3 ? now : was;
			bool first = true;
			for (int i = 0; i < from->n; i++) {
				struct seen *window = &from->windows[i];
				struct seen *as = find(from == now ? was : now, window);
				bool is = window->here && (what == 0 ? !as || !as->here :
					what == 1 ? as && !as->here : what == 2 ? !as :
					as && as->here && counts(was, now, window) && as->title != window->title);
				if (!is) {
					continue;
				} else if (first) {
					fprintf(out, ",\"%s\":[", words[what]);
				} else {
					fputc(',', out);
				}
				first = false;
				if (what == 1 || what == 2) {
					fprintf(out, "%u", window->id);
				} else {
					write_seen(out, server, cursor, window->id, what == 0);
				}
			}
			if (!first) {
				fputc(']', out);
			}
		}
	}
	/* (Also if they went elsewhere and are back: the old name for that is no good.) */
	if (was->focus != now->focus || was->keys_to != now->keys_to ||
			was->focus_gen != now->focus_gen) {
		char token[96];
		qoo_focus_token(cursor, token, sizeof(token));
		fprintf(out, now->focus ? ",\"focus\":%u" : ",\"focus\":null", now->focus);
		fprintf(out, ",\"keys_to\":\"%s\",\"focus_ref\":\"%s\"", now->keys_to, token);
	}
	fputc('}', out);
}

void qoo_after_free(struct qoo_after *after) {
	if (after) {
		free(after->before.windows);
		free(after->last.windows);
		free(after);
	}
}
