/*
 * "Use on this Mac" (protocol/qoo-hands-v1.xml, qoo_handoff_v1).
 *
 * qoo can be in a virtual machine on a Mac, and show windows of that same Mac. Whoever sits
 * there can have one of them on the Mac itself. That changes what is in front on somebody's
 * computer, so it is for nobody else to ask: not for a guest in a browser, not for an agent,
 * not for a person at a screen of their own, and for no program. To the one that shows those
 * windows they all look alike. So qoo draws what is to be pressed, sees who presses it with
 * what, and only then tells that program (and of nothing else: not that a button went down).
 *
 *   - It was the mouse or the keyboard of the window that shows this machine. Not whose
 *     cursor it is counts, but which device it came from: others can be on that cursor. What
 *     came in by a program of ours (tools/qoo-spice's tablet) is none of them: a program
 *     can make another like it.
 *   - It was that one all the time, and everything else was as it is, from when it went down
 *     until it was let go of. A device that is pulled out lets go of things, too: that is none.
 *   - It was seen: what lies over it takes no click that was for that, nor for this.
 *   - With the keyboard it takes a key of qoo's own first, which says so on the window. Return
 *     alone is the app's. And nothing else is held, or done, until that.
 *
 * Whoever switches all of this on does it in the same way (qoo_handoff_switch_on). Else it would
 * come down to a click in Settings, and any program can have one made. It is written down nowhere,
 * and is off again when qoo starts: a program could write that as well.
 *
 * It is told where its picture is on the screen, too. So not every program finds this.
 */
#include <libgen.h>
#include <limits.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <wlr/backend/drm.h>
#include <wlr/backend/session.h>

#include "qoo-hands-v1-protocol.h"
#include "shell.h"
#include "sheet.h"

#define REST_MS 120   // it has been where it is for so long when that is said
#define ARMED_MS 6000 // so long Return is for this, after the key for it
#define SURE_MS 50    // a button or a key that comes up because its device goes: that is over by then
#define STILL 6       // a mouse that goes as far as this does not click
#define HEIGHT 22     // of what is to be pressed
#define BESIDE 72     // so much is left free at either side: a Mac's own buttons are there
#define FONT "Sans 9"

/* Where a picture is on the screen, in points. */
struct place {
	uint32_t output, scale; // (in 120ths)
	int x, y, width, height, output_w, output_h;
};

enum how { NOWHERE, MOVES, RESTS };

/* What is drawn to be pressed. */
struct press {
	double scale;
	int width, words; // (words: which of them fit, -1 for none)
	uint32_t state;
	bool armed, over, down;
	float color[4]; // of whoever is on it, or has armed it
};

struct qoo_handoff {
	struct wl_list link;
	struct qoo_server *server;
	struct wl_resource *resource;
	struct wlr_surface *window, *picture; // NULL: it has gone
	struct wl_listener window_gone, picture_gone;
	struct qoo_toplevel *toplevel; // NULL: it is none yet, or no more
	uint32_t state;
	bool dimmed;

	enum how how;
	struct place at;
	uint32_t since; // it is there since then
	bool said;      // and the program knows

	struct wlr_scene_buffer *node; // what is to be pressed
	struct press drawn;
	struct wlr_box box; // and where that is, from the corner of the picture
};

struct manager {
	struct wl_list link;
	struct wl_resource *resource;
};

static struct wl_list all = {&all, &all}, managers = {&managers, &managers};
static struct wl_global *global;
static struct wl_event_source *timer;
static struct wl_event_source *sure, *switches; // to see whether it was a click, at the end
static bool chosen;  // somebody at that window has switched it on, since qoo started
static bool enabled; // as the programs know it

/* What somebody is at: they hold it down, or have armed it. */
static struct {
	struct qoo_handoff *of; // NULL: nobody
	struct qoo_device *device;
	uint32_t device_id, cursor, serial, locks;
	struct place at;
	double x, y;   // where the mouse was then, and where it was when it let go
	int64_t slept; // how long this machine had been asleep
	bool keyboard; // it is armed, and waits for Return
	bool down;     // ... which is down
	bool held;     // (not one that was down by then, however often its keyboard says so)
	bool done;     // it was let go of, there:
	double at_x, at_y; // (in the picture)
	uint32_t until;
} hand;

/* Who is switching it on: the same, until that is certain. */
static struct {
	uint32_t device, cursor, serial, locks; // (device: 0, nobody)
} switching;

/* The button that went down on it: that it comes up is not to be heard of either, whatever
 * has become of it meanwhile. */
static struct {
	struct qoo_device *device;
	uint32_t button;
} swallowed;

static void draw(struct qoo_handoff *h);

static void again(int ms) {
	if (timer) { // (not when qoo ends)
		wl_event_source_timer_update(timer, ms);
	}
}

/* ---- when there is such a thing --------------------------------------------- */

/* The one screen that is seen in the window of another computer. NULL: there are several, and
 * then none of them is certain to be that; or it is none that anybody could see there. */
struct qoo_output *qoo_handoff_output(struct qoo_server *server) {
	struct qoo_output *output, *found = NULL;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->home || output->going || wlr_box_empty(&output->box) ||
				!qoo_output_enabled(output)) {
			continue;
		} else if (found) {
			return NULL;
		}
		found = output;
	}
	/* (One in memory is looked at from elsewhere. The tests have no others.) */
	bool real = found && (wlr_output_is_drm(found->wlr_output) || getenv("QOO_TEST_LOCAL_INPUT"));
	return real && qoo_window_hands(server) ? found : NULL;
}

static bool usable(struct qoo_server *server) {
	return chosen && (!server->session || server->session->active) && qoo_handoff_output(server);
}

/* Is it in use on the Mac? Then nothing that is done to it here gets anywhere. */
bool qoo_handoff_away(const struct qoo_toplevel *toplevel) {
	return enabled && toplevel->handoff && toplevel->handoff->state == QOO_HANDOFF_V1_STATE_AWAY;
}

/* ---- where it is ------------------------------------------------------------ */

static void find_window(struct qoo_handoff *h) {
	struct wlr_xdg_toplevel *is = h->window && !h->toplevel ?
		wlr_xdg_toplevel_try_from_wlr_surface(h->window) : NULL;
	struct wlr_scene_tree *tree = is ? is->base->data : NULL;
	struct qoo_toplevel *toplevel = tree ? tree->node.data : NULL;
	if (toplevel && toplevel->kind == QOO_NODE_TOPLEVEL && !toplevel->handoff) {
		h->toplevel = toplevel;
		toplevel->handoff = h;
	}
}

struct search {
	struct wlr_surface *picture;
	struct wlr_box box;
	bool whole;
};

static void look_at(struct wlr_scene_buffer *buffer, int x, int y, void *data) {
	struct search *search = data;
	struct wlr_scene_surface *is = wlr_scene_surface_try_from_buffer(buffer);
	if (is && is->surface == search->picture) {
		search->box = (struct wlr_box){x, y, buffer->dst_width, buffer->dst_height};
		search->whole = buffer->dst_width == is->surface->current.width &&
			buffer->dst_height == is->surface->current.height; // (nothing is cut off)
	}
}

static bool in_hand(struct qoo_toplevel *toplevel) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->grabbed == toplevel &&
				(cursor->mode == QOO_MODE_MOVE || cursor->mode == QOO_MODE_RESIZE)) {
			return true;
		}
	}
	return false;
}

/* (That another window lies over a part of it changes nothing about where it is.) */
static enum how where(struct qoo_handoff *h, struct place *at) {
	struct qoo_server *server = h->server;
	struct qoo_toplevel *toplevel = h->toplevel;
	struct qoo_output *output = enabled && toplevel && h->picture ? qoo_handoff_output(server) : NULL;
	memset(at, 0, sizeof(*at));
	if (!output || server->locked || output->sleeping || output->visit || toplevel->output != output ||
			!qoo_toplevel_visible(toplevel) || qoo_toplevel_view(toplevel) ||
			output->wlr_output->transform != WL_OUTPUT_TRANSFORM_NORMAL ||
			qoo_plane_on(output, output->desktop) || qoo_overview_open_on(output)) {
		return NOWHERE;
	}
	struct search search = {.picture = h->picture};
	wlr_scene_node_for_each_buffer(&toplevel->tree->node, look_at, &search);
	struct wlr_box *box = &search.box;
	*at = (struct place){.output = output->serial,
		.scale = (uint32_t)lround(output->wlr_output->scale * 120),
		.x = box->x - output->box.x, .y = box->y - output->box.y,
		.width = box->width, .height = box->height,
		.output_w = output->box.width, .output_h = output->box.height};
	if (!search.whole || wlr_box_empty(box) || at->x < 0 || at->y < 0 ||
			at->x + at->width > at->output_w || at->y + at->height > at->output_h) {
		return NOWHERE;
	}
	return toplevel->hidden || output->slide || qoo_anim_busy(output) || in_hand(toplevel) ?
		MOVES : RESTS;
}

static bool same(const struct place *one, const struct place *other) {
	return !memcmp(one, other, sizeof(*one));
}

static void unsay(struct qoo_handoff *h) {
	if (hand.of == h) {
		qoo_handoff_cancel(h->server);
	}
	if (h->said) {
		h->said = false;
		qoo_handoff_v1_send_unplaced(h->resource);
	}
}

/* (Also for the sake of what it is: the veil over what is in use elsewhere.) */
static void dim(struct qoo_handoff *h) {
	bool away = h->toplevel && qoo_handoff_away(h->toplevel);
	if (h->toplevel && h->dimmed != away) {
		h->dimmed = away;
		qoo_toplevel_dim(h->toplevel);
	}
}

struct look {
	const struct wlr_scene_node *at, *own; // what is looked for, and the window that it is on
	const struct wlr_scene_node *hands;    // what is drawn of the cursors: none of it counts
	struct qoo_server *server;
	struct wlr_box box;
	bool past, covered;
};

static bool counts(struct wlr_scene_node *node, const struct look *look, bool own) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &look->server->cursors, link) {
		if (cursor->halo && &cursor->halo->node == node) { // (round a pointer)
			return false;
		}
	}
	if (node->type == WLR_SCENE_NODE_RECT) {
		return !own && wlr_scene_rect_from_node(node)->color[3] > 0;
	}
	struct wlr_scene_buffer *buffer = wlr_scene_buffer_from_node(node);
	const struct qoo_part *part = node->data;
	/* (Of its own window only a menu: the corners of a frame are mostly nothing. And a shadow
	 * hides nothing.) */
	return buffer->buffer && buffer->opacity > 0 &&
		(wlr_scene_surface_try_from_buffer(buffer) || (!own && !(part && node != look->at &&
			part->kind == QOO_PART_SHADE)));
}

/* From the lowest up: what comes after it is over it. */
static void look_over(struct wlr_scene_node *node, int x, int y, bool own, struct look *look) {
	if (!node->enabled || node == look->hands || look->covered) {
		return;
	} else if (node == look->at) {
		look->past = true;
		return;
	}
	x += node->x;
	y += node->y;
	own = own || node == look->own;
	struct wlr_box box = {x, y, 0, 0}, both;
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_node *child;
		wl_list_for_each(child, &wlr_scene_tree_from_node(node)->children, link) {
			look_over(child, x, y, own, look);
		}
		return;
	} else if (node->type == WLR_SCENE_NODE_RECT) {
		box.width = wlr_scene_rect_from_node(node)->width;
		box.height = wlr_scene_rect_from_node(node)->height;
	} else {
		struct wlr_scene_buffer *buffer = wlr_scene_buffer_from_node(node);
		struct wlr_buffer *of = buffer->buffer;
		box.width = buffer->dst_width ? buffer->dst_width : of ? of->width : 0;
		box.height = buffer->dst_height ? buffer->dst_height : of ? of->height : 0;
	}
	look->covered = look->past && wlr_box_intersection(&both, &box, &look->box) &&
		counts(node, look, own);
}

/* Can whoever is at it see what there is to press: with the mouse that place on it, with the
 * keyboard all of it? It does not matter whether what is over it would take a click. */
static bool seen(struct qoo_handoff *h, const struct wlr_box *box) {
	struct qoo_server *server = h->server;
	qoo_cursors_catch_up(server); // (a window that a mouse carries may be over it by now)
	struct look look = {.at = &h->node->node, .own = &h->toplevel->tree->node,
		.hands = &server->layer_overlay->node, .server = server, .box = *box};
	look_over(&server->scene->tree.node, 0, 0, false, &look);
	return look.past && !look.covered;
}

static bool seen_at(struct qoo_handoff *h, double x, double y) {
	return h->node && h->toplevel && seen(h, &(struct wlr_box){(int)floor(x), (int)floor(y), 1, 1});
}

static bool seen_all(struct qoo_handoff *h) {
	if (!h->node || !h->toplevel || !h->toplevel->output) {
		return false;
	}
	struct wlr_box *screen = &h->toplevel->output->box;
	return seen(h, &(struct wlr_box){screen->x + h->at.x + h->box.x, screen->y + h->at.y + h->box.y,
		h->box.width, h->box.height});
}

/* Is it still where it was? If not, that is said at once; where it is now, once it stays. */
static void follow(struct qoo_handoff *h) {
	struct place at;
	find_window(h);
	enum how how = where(h, &at);
	uint32_t now = qoo_now_msec();
	if (how != h->how || !same(&at, &h->at)) {
		h->how = how;
		h->at = at;
		h->since = now;
		unsay(h);
	} else if (how == RESTS && !h->said && now - h->since >= REST_MS) {
		h->said = true;
		qoo_handoff_v1_send_placed(h->resource, at.output, at.x, at.y, at.width, at.height,
			at.output_w, at.output_h, at.scale);
	}
	dim(h);
	draw(h);
	if (hand.of == h && !(hand.keyboard ? seen_all(h) : seen_at(h, hand.x, hand.y))) {
		qoo_handoff_cancel(h->server); // (something has come over it)
	}
	if (how != NOWHERE && !h->said) {
		again(REST_MS / 2);
	}
}

/* Something on the screens may be elsewhere now: before each picture of them, and where there
 * is none of it. */
void qoo_handoff_follow(struct qoo_server *server) {
	if (wl_list_empty(&managers) && wl_list_empty(&all)) {
		return;
	}
	bool now = usable(server);
	if (now != enabled) {
		enabled = now;
		struct manager *manager;
		wl_list_for_each(manager, &managers, link) {
			qoo_handoff_manager_v1_send_enabled(manager->resource, now);
		}
	}
	struct qoo_handoff *h;
	wl_list_for_each(h, &all, link) {
		follow(h);
	}
	if (hand.of && hand.keyboard && !hand.done && (int32_t)(qoo_now_msec() - hand.until) >= 0) {
		qoo_handoff_cancel(server);
	}
	qoo_match_follow(server);
}

/* The same once all of it is done. (What is behind something else can go elsewhere without a new
 * picture of the screen.) */
void qoo_handoff_soon(struct qoo_server *server) {
	if (!wl_list_empty(&managers) || !wl_list_empty(&all)) {
		again(1);
	}
}

static int tick(void *data) {
	qoo_handoff_follow(data);
	if (hand.of && hand.keyboard) {
		again(REST_MS);
	}
	return 0;
}

/* ---- what is to be pressed -------------------------------------------------- */

/* (The longest that fits.) */
static const char *const words[3][2] = {
	{"Use on this Mac", "Use on Mac"},
	{"Press Return to use it on this Mac", "Press Return"},
	{"Waiting for the Mac…", "Waiting…"},
};

static int about(const struct press *press) {
	return press->state == QOO_HANDOFF_V1_STATE_WAITING ? 2 : press->armed ? 1 : 0;
}

/* The one that has room there, or -1; and how wide all of it is then. (Asked before every
 * picture, so they are measured once.) */
static int fitting(const struct press *press, int room, int *width) {
	static struct {
		double scale;
		int width[3][2];
	} known;
	if (known.scale != press->scale) {
		for (int i = 0; i < 6; i++) {
			int height;
			qoo_text_size(FONT, words[i / 2][i % 2], 0, &known.width[i / 2][i % 2], &height);
		}
		known.scale = press->scale;
	}
	for (int i = 0; i < 2; i++) {
		*width = known.width[about(press)][i] + 28 + 10; // (the sign before it, and the end)
		if (*width <= room) {
			return i;
		}
	}
	*width = 30;
	return -1;
}

static void press_draw(cairo_t *cr, const void *with) {
	static const float ink[4] = {0.92f, 0.93f, 0.95f, 1};
	const struct press *press = with;
	double w = press->width, x = press->words < 0 ? (w - 12) / 2 : 10;
	/* (It hangs down from the edge of the picture.) */
	qoo_rounded_rect(cr, 0.5, -10, w - 1, HEIGHT + 9.5, 7);
	cairo_set_source_rgba(cr, 0.13, 0.14, 0.17, 0.96);
	cairo_fill_preserve(cr);
	if (press->over || press->armed) {
		cairo_set_source_rgba(cr, press->color[0], press->color[1], press->color[2],
			press->down ? 0.6 : 0.3);
		cairo_fill_preserve(cr);
	}
	if (press->armed) {
		cairo_set_source_rgba(cr, press->color[0], press->color[1], press->color[2], 1);
	} else {
		cairo_set_source_rgba(cr, 0.42, 0.44, 0.50, 1);
	}
	cairo_set_line_width(cr, press->armed ? 2 : 1);
	cairo_stroke(cr);

	/* A window, and out of it. */
	double y = (HEIGHT - 12) / 2.0;
	cairo_set_source_rgba(cr, ink[0], ink[1], ink[2], ink[3]);
	cairo_set_line_width(cr, 1.3);
	cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
	cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
	cairo_move_to(cr, x + 5, y + 2);
	cairo_line_to(cr, x + 1, y + 2);
	cairo_line_to(cr, x + 1, y + 11);
	cairo_line_to(cr, x + 10, y + 11);
	cairo_line_to(cr, x + 10, y + 7);
	cairo_move_to(cr, x + 5.5, y + 6.5);
	cairo_line_to(cr, x + 11, y + 1);
	cairo_move_to(cr, x + 7.5, y + 1);
	cairo_line_to(cr, x + 11, y + 1);
	cairo_line_to(cr, x + 11, y + 4.5);
	cairo_stroke(cr);
	if (press->words >= 0) {
		const char *say = words[about(press)][press->words];
		int width, height;
		qoo_text_size(FONT, say, 0, &width, &height);
		qoo_text_draw(cr, FONT, say, x + 18, (HEIGHT - height) / 2.0, 0, ink);
	}
}

static void undraw(struct qoo_handoff *h) {
	if (h->node) {
		wlr_scene_node_destroy(&h->node->node);
		h->node = NULL;
		qoo_audience_touch(h->server);
	}
	memset(&h->drawn, 0, sizeof(h->drawn));
}

/* On the picture, in the middle of its upper edge: a Mac's window has its buttons at the left
 * there and those of its app at the right. */
static void draw(struct qoo_handoff *h) {
	bool there = h->toplevel && enabled && h->how != NOWHERE &&
		(h->state == QOO_HANDOFF_V1_STATE_OFFERED || h->state == QOO_HANDOFF_V1_STATE_WAITING) &&
		h->at.width >= 60 && h->at.height >= 2 * HEIGHT && qoo_responds(h->toplevel);
	if (!there) {
		if (hand.of == h) {
			qoo_handoff_cancel(h->server);
		}
		undraw(h);
		return;
	}
	struct qoo_toplevel *toplevel = h->toplevel;
	struct press press;
	memset(&press, 0, sizeof(press)); // (they are compared as they are in memory)
	press.scale = qoo_draw_scale();
	press.state = h->state;
	press.armed = hand.of == h && hand.keyboard;
	press.down = hand.of == h && hand.down;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &h->server->cursors, link) {
		bool over = cursor->over_window == toplevel->id &&
			cursor->over_control == QOO_CONTROL_HANDOFF && qoo_cursor_at_machine(cursor) &&
			h->state == QOO_HANDOFF_V1_STATE_OFFERED;
		if (press.armed ? cursor->id == hand.cursor : over) {
			press.over = over;
			memcpy(press.color, cursor->color, sizeof(press.color));
		}
	}
	press.words = fitting(&press, h->at.width - 2 * BESIDE, &press.width);
	if (!h->node) {
		static const struct qoo_part part = {.kind = QOO_PART_HANDOFF};
		h->node = wlr_scene_buffer_create(toplevel->surface_tree, NULL);
		if (!h->node) {
			return;
		}
		h->node->node.data = (void *)&part;
		wlr_scene_node_place_above(&h->node->node, &toplevel->marks->node);
	}
	h->box = (struct wlr_box){(h->at.width - press.width) / 2, 0, press.width, HEIGHT};
	struct wlr_box *screen = &toplevel->output->box;
	wlr_scene_node_set_position(&h->node->node,
		screen->x + h->at.x + h->box.x - toplevel->tree->node.x - toplevel->surface_tree->node.x,
		screen->y + h->at.y - toplevel->tree->node.y - toplevel->surface_tree->node.y);
	if (memcmp(&press, &h->drawn, sizeof(press))) {
		struct wlr_buffer *buffer = qoo_draw_with(press.width, HEIGHT, press_draw, &press,
			sizeof(press));
		qoo_scene_set_buffer(h->node, buffer);
		if (buffer) {
			wlr_buffer_drop(buffer);
		}
		h->drawn = press;
	}
}

void qoo_handoff_draw(struct qoo_toplevel *toplevel) {
	if (toplevel->handoff) {
		draw(toplevel->handoff);
	}
}

/* Is that what there is to press on this window? */
bool qoo_handoff_is(const struct qoo_toplevel *toplevel, const struct wlr_scene_node *node) {
	return toplevel->handoff && toplevel->handoff->node && &toplevel->handoff->node->node == node;
}

/* ---- who presses it --------------------------------------------------------- */

/* With that, this cursor may ask for it there, as things are. */
static bool may(struct qoo_cursor *cursor, struct qoo_device *device, struct qoo_handoff *h) {
	struct qoo_server *server = h->server;
	return enabled && usable(server) && h->said && h->node && h->toplevel &&
		h->state == QOO_HANDOFF_V1_STATE_OFFERED && !server->locked && qoo_device_of_window(device) &&
		qoo_device_there(device) && device->cursor == cursor && qoo_cursor_at_machine(cursor) &&
		qoo_cursor_live(cursor) && qoo_may_use(cursor, h->toplevel) && !cursor->launcher &&
		!cursor->pick;
}

/* (As far as anybody can hold a key that is not one: Caps Lock changes nothing.) */
static bool modified(struct qoo_cursor *cursor) {
	return qoo_cursor_mods(cursor) & (WLR_MODIFIER_SHIFT | WLR_MODIFIER_CTRL | WLR_MODIFIER_ALT |
		WLR_MODIFIER_LOGO);
}

/* A machine that goes to sleep lets go of every key and button there is. */
static int64_t asleep(void) {
	struct timespec all, awake;
	clock_gettime(CLOCK_BOOTTIME, &all);
	clock_gettime(CLOCK_MONOTONIC, &awake);
	return (all.tv_sec - awake.tv_sec) * (int64_t)1000 + (all.tv_nsec - awake.tv_nsec) / 1000000;
}

static int sure_ms(void) {
	const char *ms = getenv("QOO_HANDOFF_SURE_MS"); // (for the tests)
	return ms && atoi(ms) > 0 ? atoi(ms) : SURE_MS;
}

static void begin(struct qoo_cursor *cursor, struct qoo_device *device, struct qoo_handoff *h,
		bool keyboard) {
	qoo_handoff_cancel(h->server);
	memset(&hand, 0, sizeof(hand));
	hand.of = h;
	hand.device = device;
	hand.device_id = device->id;
	hand.cursor = cursor->id;
	hand.serial = cursor->serial;
	hand.locks = h->server->locks;
	hand.at = h->at;
	hand.x = cursor->wlr_cursor->x;
	hand.y = cursor->wlr_cursor->y;
	hand.slept = asleep();
	hand.keyboard = keyboard;
	hand.down = !keyboard;
}

/* What they were at comes to nothing. (Nothing of it is made up for: what went down and was
 * kept from the app stays that way.) */
void qoo_handoff_cancel(struct qoo_server *server) {
	struct qoo_handoff *h = hand.of;
	hand.of = NULL;
	if (h) {
		if (sure) {
			wl_event_source_timer_update(sure, 0);
		}
		draw(h);
	}
}

/* A device goes, or goes to another cursor. */
void qoo_handoff_device(struct qoo_device *device, bool gone) {
	if (hand.of && hand.device == device) {
		qoo_handoff_cancel(device->server);
	}
	switching.device = switching.device == device->id ? 0 : switching.device;
	if (gone && swallowed.device == device) {
		swallowed.device = NULL;
	}
}

/* The same cursor does something else with its keyboard or its mouse, or types elsewhere. (Once
 * they have let go of it that is what comes next.) */
void qoo_handoff_disturb(struct qoo_cursor *cursor) {
	if (hand.of && hand.cursor == cursor->id && !hand.done) {
		qoo_handoff_cancel(cursor->server);
	}
}

static struct qoo_handoff *typed_in(struct qoo_cursor *cursor) {
	return cursor && cursor->focus && !cursor->layer_focus ? cursor->focus->handoff : NULL;
}

static struct qoo_handoff *under(struct qoo_cursor *cursor, double x, double y) {
	struct qoo_hit hit;
	qoo_cursor_hit(cursor, x, y, &hit);
	struct qoo_handoff *h = hit.control == QOO_CONTROL_HANDOFF && hit.toplevel ?
		hit.toplevel->handoff : NULL;
	return h && seen_at(h, x, y) ? h : NULL;
}

/* Is everything as it was when it went down? (hand.x, y: where the mouse let go of it.) */
static bool unchanged(struct qoo_cursor *cursor, struct qoo_device *device) {
	struct qoo_handoff *h = hand.of;
	struct place at;
	int64_t slept = asleep() - hand.slept; // (two clocks: a hair apart)
	return hand.down && hand.device == device && hand.device_id == device->id &&
		hand.cursor == cursor->id && hand.serial == cursor->serial &&
		hand.locks == h->server->locks && slept < 20 && slept > -20 && may(cursor, device, h) &&
		(hand.keyboard ? typed_in(cursor) == h && seen_all(h) : under(cursor, hand.x, hand.y) == h) &&
		where(h, &at) == RESTS && same(&at, &hand.at) && same(&at, &h->at);
}

/* It was let go of. But a device that is pulled out lets go of all there is on it, as if
 * somebody had: first that, and then it goes. What the kernel says of it tells the one from the
 * other (qoo_device_there), but for the moment in between. So it was a click if the device is
 * there a little later as well, and all the rest. */
static void finish(struct qoo_cursor *cursor, struct qoo_device *device, double x, double y) {
	if (!unchanged(cursor, device) || modified(cursor) || !sure) {
		qoo_handoff_cancel(cursor->server);
		return;
	}
	hand.done = true;
	hand.at_x = x;
	hand.at_y = y;
	wl_event_source_timer_update(sure, sure_ms());
}

static int is_sure(void *data) {
	static uint32_t serial;
	struct qoo_server *server = data;
	struct qoo_handoff *h = hand.of;
	struct qoo_cursor *cursor = h && hand.done ? qoo_cursor_by_id(server, hand.cursor) : NULL;
	bool good = cursor && unchanged(cursor, hand.device); // (a device that goes takes it along)
	qoo_handoff_cancel(server);
	if (good) {
		qoo_handoff_v1_send_asked(h->resource, ++serial, cursor->id,
			wl_fixed_from_double(hand.at_x), wl_fixed_from_double(hand.at_y));
	}
	return 0;
}

/* A button of that very mouse, before it is anything else. True: it was for this, and nobody is to
 * hear of it. */
bool qoo_handoff_button(struct qoo_cursor *cursor, struct qoo_device *device, uint32_t button,
		bool pressed) {
	if (wl_list_empty(&all)) {
		return false;
	}
	bool ours = swallowed.device == device && swallowed.button == button;
	if (!pressed && ours) {
		swallowed.device = NULL;
		struct qoo_handoff *h = hand.of;
		if (h && !hand.keyboard && !hand.done) {
			double x = cursor->wlr_cursor->x, y = cursor->wlr_cursor->y;
			if (fabs(x - hand.x) >= STILL || fabs(y - hand.y) >= STILL || !h->toplevel->output) {
				qoo_handoff_cancel(cursor->server);
			} else {
				struct wlr_box *screen = &h->toplevel->output->box;
				hand.x = x;
				hand.y = y;
				finish(cursor, device, x - screen->x - h->at.x, y - screen->y - h->at.y);
			}
		}
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
		return true;
	}
	qoo_handoff_disturb(cursor);
	struct qoo_handoff *h = pressed && button == BTN_LEFT && !swallowed.device &&
		!cursor->buttons_down && cursor->mode == QOO_MODE_PASSTHROUGH && !modified(cursor) ?
		under(cursor, cursor->wlr_cursor->x, cursor->wlr_cursor->y) : NULL;
	if (!h || !may(cursor, device, h)) {
		return ours; // (down twice?)
	}
	swallowed.device = device;
	swallowed.button = button;
	begin(cursor, device, h, false);
	draw(h);
	return true;
}

/* It went somewhere. */
void qoo_handoff_motion(struct qoo_cursor *cursor) {
	if (hand.of && !hand.done && hand.cursor == cursor->id &&
			(fabs(cursor->wlr_cursor->x - hand.x) >= STILL ||
			fabs(cursor->wlr_cursor->y - hand.y) >= STILL)) {
		qoo_handoff_cancel(cursor->server);
	}
}

/* Would the key for it do anything? (Were all of it seen.) */
bool qoo_handoff_can(struct qoo_cursor *cursor) {
	struct qoo_handoff *h = typed_in(cursor);
	return h && cursor->last_keyboard && h->said && h->node &&
		h->state == QOO_HANDOFF_V1_STATE_OFFERED && qoo_cursor_at_machine(cursor) &&
		qoo_device_of_window(cursor->last_keyboard);
}

static bool is_down(struct wlr_keyboard *kb, xkb_keysym_t sym) {
	bool down = false;
	for (size_t i = 0; i < kb->num_keycodes; i++) {
		down = down || qoo_key_sym(kb, kb->keycodes[i]) == sym;
	}
	return down;
}

/* That key: what there is to press on the window they type in takes the next Return. */
bool qoo_handoff_arm(struct qoo_cursor *cursor, struct qoo_device *device) {
	struct qoo_handoff *h = typed_in(cursor);
	if (!h || !may(cursor, device, h) || !seen_all(h)) {
		return false;
	}
	begin(cursor, device, h, true);
	hand.held = is_down(device->keyboard, XKB_KEY_Return);
	hand.until = qoo_now_msec() + ARMED_MS;
	draw(h);
	again(REST_MS);
	return true;
}

/* A key of that very keyboard, before it is anything else. True: it was for this. */
bool qoo_handoff_key(struct qoo_cursor *cursor, struct qoo_device *device, uint32_t keycode,
		bool pressed) {
	struct qoo_handoff *h = hand.of;
	if (!h || hand.done || hand.cursor != cursor->id) {
		return false;
	} else if (!hand.keyboard) {
		if (pressed) {
			qoo_handoff_cancel(cursor->server); // (they do something else)
		}
		return false;
	}
	xkb_keysym_t sym = qoo_key_sym(device->keyboard, keycode);
	bool its = device == hand.device && device->id == hand.device_id && typed_in(cursor) == h;
	if (!pressed) {
		if (its && sym == XKB_KEY_Return) {
			hand.held = false;
		}
		if (!its || sym != XKB_KEY_Return || !hand.down) {
			return false; // (they let go of what armed it, say, or of a Return that was the app's)
		}
		finish(cursor, device, h->box.x + h->box.width / 2.0, h->box.y + h->box.height / 2.0);
		return true;
	}
	/* (The only one that is down: what armed it was let go of, and nothing else is held.) */
	bool alone = device->keyboard->num_keycodes == 1 && !modified(cursor);
	bool other = its && sym == XKB_KEY_Return && hand.held; // (the app's, say)
	if (its && sym == XKB_KEY_Return && !hand.down && !other && alone && may(cursor, device, h) &&
			seen_all(h)) {
		hand.down = true;
		draw(h);
		return true;
	}
	/* (Whatever becomes of it, a Return that was meant for this is not for the app.) */
	qoo_handoff_cancel(cursor->server);
	return its && !other && (sym == XKB_KEY_Return || sym == XKB_KEY_Escape) && !modified(cursor);
}

/* ---- who switches it on ------------------------------------------------------- */

/* The keys go to the row that was chosen with them, in Settings that nobody else has opened or
 * done anything in; or the mouse of that window was moved there, and clicks. (Not that the
 * pointer, or the row, came to be there.) What another program passes on from that window
 * (tools/qoo-spice) is not enough for this either: it stays on. */
static bool by_hand(struct qoo_launcher *launcher, uint32_t id) {
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_device *device = id ? qoo_device_by_id(cursor->server, id) : NULL;
	return device && launcher->by_hand && launcher->sheet && qoo_cursor_at_machine(cursor) &&
		qoo_cursor_admin(cursor) && (device->kind == QOO_DEVICE_KEYBOARD ?
			launcher->sheet->picked_by == id : launcher->pressed_by == id);
}

/* False: it was nobody who may. True: it is on in a moment, if it was. */
bool qoo_handoff_switch_on(struct qoo_launcher *launcher) {
	struct qoo_cursor *cursor = launcher->cursor;
	uint32_t id = qoo_hand(cursor);
	if (!switches || !by_hand(launcher, id)) {
		return false;
	}
	switching.device = id;
	switching.cursor = cursor->id;
	switching.serial = cursor->serial;
	switching.locks = cursor->server->locks;
	wl_event_source_timer_update(switches, sure_ms());
	return true;
}

static void switched(struct qoo_server *server, bool on) {
	switching.device = 0;
	chosen = on;
	qoo_handoff_cancel(server);
	qoo_handoff_follow(server);
}

/* (Anybody who is here, and any program, can have that.) */
void qoo_handoff_switch_off(struct qoo_server *server) {
	switched(server, false);
}

static int is_switched(void *data) {
	struct qoo_server *server = data;
	struct qoo_cursor *cursor = switching.device ? qoo_cursor_by_id(server, switching.cursor) : NULL;
	struct qoo_device *device = cursor ? qoo_device_by_id(server, switching.device) : NULL;
	switching.device = 0;
	if (device && qoo_device_of_window(device) && qoo_device_there(device) &&
			device->cursor == cursor && cursor->serial == switching.serial &&
			server->locks == switching.locks && !server->locked && qoo_cursor_at_machine(cursor) &&
			qoo_cursor_admin(cursor)) {
		switched(server, true);
		if (qoo_settings_shown(cursor)) {
			sheet_catch_up(cursor->launcher->sheet);
		}
	}
	return 0;
}

/* ---- the programs that show a Mac's windows --------------------------------- */

/* Is it mac/viewer, as far as can be told? It goes by the name of its file; and it is none of an
 * agent's, and in no box of its own, where that name could be anybody's. (A program of the
 * same person that means to be taken for it will be. What it learns then is where its own
 * windows are, which the control socket tells it as well.) */
static bool its_viewer(struct qoo_server *server, const struct wl_client *client) {
	struct qoo_cseat *cs = qoo_cseat_for_client(server, (struct wl_client *)client);
	if (!cs || cs->door || cs->widget || cs->pid <= 1) {
		return false;
	}
	char link[64], path[PATH_MAX];
	snprintf(link, sizeof(link), "/proc/%d/exe", (int)cs->pid);
	ssize_t length = readlink(link, path, sizeof(path) - 1);
	if (length <= 0) {
		return false;
	}
	path[length] = '\0';
	char *gone = strstr(path, " (deleted)"); // (there is a newer one since)
	if (gone) {
		*gone = '\0';
	}
	struct stat here, there;
	snprintf(link, sizeof(link), "/proc/%d/ns/mnt", (int)cs->pid);
	return !strcmp(basename(path), "qoo-mac") && !stat("/proc/self/ns/mnt", &here) &&
		!stat(link, &there) && here.st_ino == there.st_ino && here.st_dev == there.st_dev &&
		!qoo_agent_started(server, cs->pid);
}

/* Who finds it at all: see global_filter in cseat.c. */
bool qoo_handoff_lets(struct qoo_server *server, const struct wl_client *client,
		const struct wl_global *what) {
	return !global || what != global || its_viewer(server, client);
}

static void window_gone(struct qoo_handoff *h) {
	if (h->toplevel) {
		undraw(h);
		h->toplevel->handoff = NULL;
		if (h->dimmed) {
			h->dimmed = false;
			qoo_toplevel_dim(h->toplevel);
		}
		h->toplevel = NULL;
	}
	h->how = NOWHERE;
	unsay(h);
}

void qoo_handoff_window_gone(struct qoo_toplevel *toplevel) {
	if (toplevel->handoff) {
		toplevel->handoff->dimmed = false; // (nothing of it is to be drawn any more)
		window_gone(toplevel->handoff);
	}
}

static void handle_window_gone(struct wl_listener *listener, void *data) {
	struct qoo_handoff *h = wl_container_of(listener, h, window_gone);
	window_gone(h);
	wl_list_remove(&h->window_gone.link);
	wl_list_init(&h->window_gone.link);
	h->window = NULL;
}

static void handle_picture_gone(struct wl_listener *listener, void *data) {
	struct qoo_handoff *h = wl_container_of(listener, h, picture_gone);
	wl_list_remove(&h->picture_gone.link);
	wl_list_init(&h->picture_gone.link);
	h->picture = NULL;
	follow(h);
}

static void handoff_gone(struct wl_resource *resource) {
	struct qoo_handoff *h = wl_resource_get_user_data(resource);
	h->said = false; // (there is nobody to tell)
	h->state = QOO_HANDOFF_V1_STATE_NONE;
	window_gone(h);
	wl_list_remove(&h->window_gone.link);
	wl_list_remove(&h->picture_gone.link);
	wl_list_remove(&h->link);
	free(h);
}

static void destroy(struct wl_client *client, struct wl_resource *resource) {
	wl_resource_destroy(resource);
}

static void set_state(struct wl_client *client, struct wl_resource *resource, uint32_t state) {
	struct qoo_handoff *h = wl_resource_get_user_data(resource);
	if (state > QOO_HANDOFF_V1_STATE_AWAY) {
		struct manager *manager;
		wl_list_for_each(manager, &managers, link) {
			if (wl_resource_get_client(manager->resource) == client) {
				wl_resource_post_error(manager->resource, QOO_HANDOFF_MANAGER_V1_ERROR_STATE,
					"there is no state %u", state);
				return;
			}
		}
		wl_client_post_implementation_error(client, "there is no state %u", state);
		return;
	}
	if (h->state != state) {
		h->state = state;
		if (hand.of == h) {
			qoo_handoff_cancel(h->server);
		}
		follow(h);
	}
}

static const struct qoo_handoff_v1_interface handoff_impl = {
	.destroy = destroy, .set_state = set_state};

static void get_handoff(struct wl_client *client, struct wl_resource *resource, uint32_t id,
		struct wl_resource *window, struct wl_resource *picture) {
	struct qoo_server *server = wl_resource_get_user_data(resource);
	struct wlr_surface *of = wlr_surface_from_resource(window);
	struct qoo_handoff *h;
	wl_list_for_each(h, &all, link) {
		if (h->window == of) {
			wl_resource_post_error(resource, QOO_HANDOFF_MANAGER_V1_ERROR_SURFACE,
				"that window has one");
			return;
		}
	}
	if (!wlr_xdg_toplevel_try_from_wlr_surface(of)) {
		wl_resource_post_error(resource, QOO_HANDOFF_MANAGER_V1_ERROR_SURFACE,
			"that is no window");
		return;
	}
	h = calloc(1, sizeof(*h));
	struct wl_resource *made = h ? wl_resource_create(client, &qoo_handoff_v1_interface,
		wl_resource_get_version(resource), id) : NULL;
	if (!made) {
		free(h);
		wl_client_post_no_memory(client);
		return;
	}
	h->server = server;
	h->resource = made;
	h->window = of;
	h->picture = wlr_surface_from_resource(picture);
	h->window_gone.notify = handle_window_gone;
	wl_signal_add(&h->window->events.destroy, &h->window_gone);
	h->picture_gone.notify = handle_picture_gone;
	wl_signal_add(&h->picture->events.destroy, &h->picture_gone);
	wl_list_insert(&all, &h->link);
	wl_resource_set_implementation(made, &handoff_impl, h, handoff_gone);
	follow(h);
}

static void show_number(struct wl_client *client, struct wl_resource *resource,
		const char *digits) {
	struct qoo_server *server = wl_resource_get_user_data(resource);
	if (strlen(digits) != 6 || strspn(digits, "0123456789") != 6) {
		wl_resource_post_error(resource, QOO_HANDOFF_MANAGER_V1_ERROR_DIGITS,
			"that is no number of six digits");
		return;
	}
	if (enabled && usable(server) && !server->locked) {
		qoo_match_show(server, resource, digits);
	}
}

static void hide_number(struct wl_client *client, struct wl_resource *resource) {
	qoo_match_hide(wl_resource_get_user_data(resource), resource);
}

static const struct qoo_handoff_manager_v1_interface manager_impl = {.destroy = destroy,
	.get_handoff = get_handoff, .show_number = show_number, .hide_number = hide_number};

static void manager_gone(struct wl_resource *resource) {
	struct qoo_server *server = wl_resource_get_user_data(resource);
	struct manager *manager, *next;
	wl_list_for_each_safe(manager, next, &managers, link) {
		if (manager->resource == resource) {
			wl_list_remove(&manager->link);
			free(manager);
		}
	}
	qoo_match_hide(server, resource);
}

static void manager_bind(struct wl_client *client, void *data, uint32_t version, uint32_t id) {
	struct manager *manager = calloc(1, sizeof(*manager));
	struct wl_resource *resource = manager ? wl_resource_create(client,
		&qoo_handoff_manager_v1_interface, (int)version, id) : NULL;
	if (!resource) {
		free(manager);
		wl_client_post_no_memory(client);
		return;
	}
	manager->resource = resource;
	wl_list_insert(&managers, &manager->link);
	wl_resource_set_implementation(resource, &manager_impl, data, manager_gone);
	bool was = enabled;
	qoo_handoff_follow(data); // (that tells all of them, if it is news)
	if (enabled == was) {
		qoo_handoff_manager_v1_send_enabled(resource, enabled);
	}
}

/* Its switch: settings.c, and above. */
bool qoo_handoff_on(void) {
	return chosen;
}

void qoo_handoff_init(struct qoo_server *server) {
	timer = wl_event_loop_add_timer(server->loop, tick, server);
	sure = wl_event_loop_add_timer(server->loop, is_sure, server);
	switches = wl_event_loop_add_timer(server->loop, is_switched, server);
	global = wl_global_create(server->display, &qoo_handoff_manager_v1_interface, 1, server,
		manager_bind);
}

void qoo_handoff_finish(void) {
	if (timer) {
		wl_event_source_remove(timer);
		timer = NULL;
	}
	if (sure) {
		wl_event_source_remove(sure);
		sure = NULL;
	}
	if (switches) {
		wl_event_source_remove(switches);
		switches = NULL;
	}
}
