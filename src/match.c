/*
 * A number that somebody at a Mac compares with the one that their Mac shows: so they know
 * which window there is this machine (handoff.c). It is for whoever is at the glass. In a
 * picture of this screen that somebody else looks at it would say nothing, or the wrong thing.
 *
 * So it is in no picture that anybody takes, as with the pointer that a monitor draws itself
 * (hwcursor.c): a viewer in a browser, a recording, a screenshot, and qoo's own. Whoever takes
 * one locks the output for that before it is drawn. Then the number is not drawn, nor for a
 * while after; the screen says why. Screens of somebody's own and what a guest sees are
 * pictures that are put together by themselves, and nobody puts it there (audience.c).
 *
 * It is in no log, no title, no clipboard, no setting, and in nothing that the control socket
 * says.
 */
#include <stdlib.h>
#include <string.h>

#include "shell.h"

#define SHOWN_MS 60000
#define WATCHED_MS 1000 // after a picture somebody took: another may follow

#define WIDTH 460 // (less where the screen is that narrow)
#define LEAST 240
#define HEIGHT 190

static struct {
	struct qoo_output *output; // NULL: there is none
	void *owner;
	char digits[7];
	struct wlr_scene_buffer *node, *instead;
	struct wlr_box on; // how that screen was then
	double scale;
	struct wl_event_source *timer;
	uint32_t until, watched_at;
	bool watched;
} number;

struct on_card {
	const char *digits;
	int width;
};

static void card(cairo_t *cr, const struct on_card *on) {
	qoo_card(cr, 0, 0, on->width, HEIGHT, QOO_CARD);
}

/* In the middle, with the first of these words that there is room for. */
static void centred(cairo_t *cr, const struct on_card *on, const char *font, const char *text,
		const char *shorter, double y, const float *color) {
	int width, height, most = on->width - 24;
	qoo_text_size(font, text, 0, &width, &height);
	if (width > most && shorter) {
		text = shorter;
		qoo_text_size(font, text, 0, &width, &height);
	}
	qoo_text_draw(cr, font, text, width > most ? 12 : (on->width - width) / 2.0, y,
		width > most ? most : 0, color);
}

static const float ink[4] = {0.95f, 0.96f, 0.97f, 1}, dim[4] = {0.70f, 0.72f, 0.77f, 1};

static void number_draw(cairo_t *cr, const void *with) {
	const struct on_card *on = with;
	const char *digits = on->digits;
	char apart[] = {digits[0], digits[1], digits[2], ' ', digits[3], digits[4], digits[5], '\0'};
	card(cr, on);
	centred(cr, on, "Sans Bold 12", "Does your Mac show the same number?", "The same as on your Mac?",
		20, ink);
	centred(cr, on, on->width < WIDTH ? "Sans Bold 40" : "Sans Bold 56", apart, NULL,
		on->width < WIDTH ? 64 : 52, ink);
	centred(cr, on, "Sans 10", "If not, choose another window there, or cancel.",
		"If not, cancel it there.", 152, dim);
	explicit_bzero(apart, sizeof(apart));
}

static void instead_draw(cairo_t *cr, const void *with) {
	const struct on_card *on = with;
	card(cr, on);
	centred(cr, on, "Sans Bold 12", "Somebody is looking at this screen", "Somebody looks at this screen",
		62, ink);
	centred(cr, on, "Sans 10", "The number for your Mac is here once nobody takes pictures of it.",
		"So the number is not shown yet.", 96, dim);
}

/* (Not one that qoo keeps to draw again at another scale: what it is drawn from is forgotten.) */
static struct wlr_scene_buffer *lay(struct qoo_output *output,
		void (*draw)(cairo_t *cr, const void *with), const char *digits) {
	struct on_card on = {digits, output->box.width - 16};
	on.width = on.width > WIDTH ? WIDTH : on.width < LEAST ? LEAST : on.width;
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(output->wlr_output->scale, on.width, HEIGHT, &buffer);
	if (!cr) {
		return NULL;
	}
	draw(cr, &on);
	qoo_canvas_end(cr);
	struct wlr_scene_buffer *node = wlr_scene_buffer_create(output->server->layer_drags, NULL);
	if (node) {
		qoo_scene_set_buffer(node, buffer);
		wlr_scene_buffer_set_dest_size(node, on.width, HEIGHT);
		wlr_scene_node_set_position(&node->node, output->box.x + (output->box.width - on.width) / 2,
			output->box.y + (output->box.height - HEIGHT) / 2);
		wlr_scene_node_set_enabled(&node->node, false);
	}
	wlr_buffer_drop(buffer);
	return node;
}

static void show(void) {
	if (number.node) {
		wlr_scene_node_set_enabled(&number.node->node, !number.watched);
	}
	if (number.instead) {
		wlr_scene_node_set_enabled(&number.instead->node, number.watched);
	}
}

static void undraw(void) {
	if (number.node) {
		wlr_scene_node_destroy(&number.node->node);
	}
	if (number.instead) {
		wlr_scene_node_destroy(&number.instead->node);
	}
	number.node = number.instead = NULL;
}

static bool draw(void) {
	undraw();
	number.on = number.output->box;
	number.scale = number.output->wlr_output->scale;
	number.node = lay(number.output, number_draw, number.digits);
	number.instead = lay(number.output, instead_draw, NULL);
	show();
	return number.node && number.instead;
}

static void forget(void) {
	undraw();
	if (number.timer) {
		wl_event_source_remove(number.timer);
	}
	explicit_bzero(&number, sizeof(number));
}

/* (While it is hidden nothing may be new on that screen, and then nobody asks.) */
static int tick(void *data) {
	qoo_match_follow(data);
	if (number.output) {
		qoo_match_settle(number.output);
		wl_event_source_timer_update(number.timer, WATCHED_MS / 4);
	}
	return 0;
}

static uint32_t shown_ms(void) {
	const char *ms = getenv("QOO_MATCH_MS"); // (for the tests)
	return ms ? (uint32_t)atoi(ms) : SHOWN_MS;
}

void qoo_match_show(struct qoo_server *server, void *owner, const char digits[6]) {
	struct qoo_output *output = qoo_handoff_output(server);
	bool watched = number.output == output && number.watched;
	uint32_t watched_at = number.watched_at;
	forget();
	if (!output) {
		return;
	}
	number.output = output;
	number.owner = owner;
	memcpy(number.digits, digits, 6);
	number.until = qoo_now_msec() + shown_ms();
	number.watched = watched;
	number.watched_at = watched_at;
	number.timer = wl_event_loop_add_timer(server->loop, tick, server);
	if (!number.timer || !draw()) {
		forget(); // (one that would stay for ever, say)
		return;
	}
	wl_event_source_timer_update(number.timer, WATCHED_MS / 4);
	qoo_match_settle(output);
}

/* (Only whoever had it shown.) */
void qoo_match_hide(struct qoo_server *server, void *owner) {
	if (number.output && number.owner == owner) {
		forget();
	}
}

/* Is there still a screen for it, and a reason? */
void qoo_match_follow(struct qoo_server *server) {
	if (number.output && (server->locked || !qoo_handoff_on() ||
			qoo_handoff_output(server) != number.output ||
			(int32_t)(qoo_now_msec() - number.until) >= 0)) {
		forget();
	} else if (number.output && (number.scale != number.output->wlr_output->scale ||
			memcmp(&number.on, &number.output->box, sizeof(number.on)))) {
		/* (The window over there has another size, say.) */
		if (!draw()) {
			forget();
		}
	}
}

static void watch(bool now) {
	if (now) {
		number.watched_at = qoo_now_msec();
	} else if (qoo_now_msec() - number.watched_at <= WATCHED_MS) {
		return;
	}
	if (number.watched != now) {
		number.watched = now;
		show();
	}
}

/* Before that screen is drawn: is it for anybody but whoever is at it? (Everybody who takes
 * pictures of an output locks it so; see qoo_hw_settle().) */
void qoo_match_settle(struct qoo_output *output) {
	if (number.output == output) {
		watch(output->wlr_output->attach_render_locks > 0);
	}
}

/* A picture of ours is about to be taken of that screen, and it is drawn for that. */
void qoo_match_cover(struct qoo_output *output) {
	if (number.output == output) {
		watch(true);
	}
}

/* Is there one on that screen: "up", or "hidden" while somebody takes pictures of it? NULL: no.
 * (Nobody is told which.) */
const char *qoo_match_how(const struct qoo_output *output) {
	return number.output != output ? NULL : number.watched ? "hidden" : "up";
}

/* That screen goes. */
void qoo_match_output_gone(struct qoo_output *output) {
	if (number.output == output) {
		forget();
	}
}
