/*
 * "Use on this Mac": ../README.md, "Going over to the Mac".
 *
 * qoo may run in a virtual machine on the very Mac whose windows are shown here. Then whoever
 * sits there can have the real window instead of its picture. qoo draws what is pressed for
 * that, and says who pressed it (../../protocol/qoo-hands-v1.xml, qoo_handoff_v1); the host
 * does it, and says how it went. What is done here is to tell each of them what the other one
 * says, and to keep quiet meanwhile:
 *
 *   - Where the picture is: only while that is certain, and it is the picture of the window
 *     as the host knows it now, and it has been on the screen there, where it is.
 *   - From when it was asked for until the window is back nothing that is done in it here
 *     goes to the Mac. It is not kept for later either.
 *   - What the host says counts for the one request that it names, if that is still the one.
 *     That the Mac does not have it, it can say at any time, and nothing that is late makes
 *     up for that.
 *
 * And the number that somebody at the Mac compares, to say which window there is this one. It
 * is there before any window of the Mac's is, so that has a line of its own to qoo.
 */
#include <errno.h>
#include <stdlib.h>
#include <string.h>

#include "presentation-time-client.h"
#include "qoo-hands-v1-client.h"
#include "viewer.h"

#define NUMBER_MS 60000

struct picture {
	uint32_t number, geometry; // (0: none)
	int width, height;
};

/* Whether this picture has been seen: qoo says so later. */
struct feedback {
	struct wl_list link;
	struct window *window;
	struct wp_presentation_feedback *is;
	struct picture of;
};

struct place {
	uint32_t output;
	int32_t x, y, width, height, output_width, output_height;
	uint32_t output_scale; // (in 120ths)
};

struct handoff {
	struct qoo_handoff_v1 *qoo;
	struct wl_list feedbacks;
	struct picture seen; // the last one that was
	bool placed;
	struct place at;     // as qoo says
	bool valid;          // the Mac knows where it is
	struct place told;
	uint32_t told_geometry, revision;
	uint8_t state;       // enum wire_handoff, as the host says (but never that it is pending)
	uint8_t shown;       // and as qoo knows it
	uint32_t open;       // the request that counts, or 0: there is none, or it was taken back
	bool settled;        // the host has said how it is since then
	uint32_t last, late; // the last one there was; and one before it that had no result by then
	int result;          // of the last one: enum wire_result, or -1 as long as there is none
	uint32_t serial;     // qoo's number for it
	bool held;           // nothing goes to the Mac from it
	bool again;          // and then the keys go there only once somebody types anew
};

struct room {
	struct viewer *viewer;
	struct wl_display *display;
	struct wl_registry *registry;
	struct qoo_handoff_manager_v1 *manager; // NULL: not for us, or an older qoo
	struct wl_event_source *source, *late;
	bool on, behind, failed;
	uint32_t newest, shown, matching; // of the numbers; 0: none (matching: also if it is not shown)
};

/* ---- what the Mac is told of a window ------------------------------------------ */

static int whole(double v) {
	return v < 1 ? 1 : (int)(v + 0.5);
}

static bool on(const struct window *window) {
	const struct viewer *viewer = window->instance->viewer;
	return viewer->link && viewer->handoff && window->id && window->handoff &&
		window->instance->handoffs_on && !viewer->trouble;
}

/* Is it certain where its picture is, and which one that is? */
static bool certain(const struct window *window) {
	const struct handoff *h = window->handoff;
	return on(window) && h->placed && h->seen.number && !window->resting &&
		h->seen.geometry == window->geometry &&
		h->seen.geometry == window->picture_geometry &&
		h->seen.width == h->at.width && h->seen.height == h->at.height;
}

/* Say where it is, or that it is nowhere. Only if that is news, or to be `sure`. */
static void tell_place(struct window *window, bool sure) {
	struct handoff *h = window->handoff;
	bool valid = certain(window);
	if (!on(window) && !(h->valid && window->id && window->instance->viewer->link)) {
		h->valid = false; // (nobody to tell, or who has been told nothing)
		return;
	} else if (valid == h->valid && !(valid && (sure || h->told_geometry != h->seen.geometry ||
			memcmp(&h->told, &h->at, sizeof(h->at))))) {
		return;
	}
	h->valid = valid;
	h->told = h->at;
	h->told_geometry = h->seen.geometry;
	struct link *link = window->instance->viewer->link;
	struct wire_out *out = link_begin(link, WIRE_V_PLACE, window->id);
	wire_put_u32(out, ++h->revision);
	wire_put_u8(out, valid);
	if (valid) {
		wire_put_u32(out, h->at.output);
		wire_put_u32(out, h->seen.geometry);
		wire_put_f32(out, (float)h->at.x);
		wire_put_f32(out, (float)h->at.y);
		wire_put_f32(out, (float)h->at.width);
		wire_put_f32(out, (float)h->at.height);
		wire_put_f32(out, (float)h->at.output_width);
		wire_put_f32(out, (float)h->at.output_height);
		wire_put_f32(out, (float)(h->at.output_scale / 120.0));
	}
	link_send(link);
}

/* ---- which picture is seen ------------------------------------------------------------- */

static void feedback_free(struct feedback *feedback) {
	wl_list_remove(&feedback->link);
	wp_presentation_feedback_destroy(feedback->is);
	free(feedback);
}

static void feedback_output(void *data, struct wp_presentation_feedback *is,
		struct wl_output *output) {
}

static void feedback_presented(void *data, struct wp_presentation_feedback *is, uint32_t high,
		uint32_t low, uint32_t nsec, uint32_t refresh, uint32_t count_high, uint32_t count_low,
		uint32_t flags) {
	struct feedback *feedback = data;
	struct window *window = feedback->window;
	window->handoff->seen = feedback->of;
	feedback_free(feedback);
	tell_place(window, false);
}

static void feedback_discarded(void *data, struct wp_presentation_feedback *is) {
	feedback_free(data);
}

static const struct wp_presentation_feedback_listener feedback_listener = {
	.sync_output = feedback_output,
	.presented = feedback_presented,
	.discarded = feedback_discarded,
};

/* Its picture is committed next. (Also once more the one from before: when nobody has seen
 * that, this takes its place.) */
void handoff_draws(struct window *window) {
	struct handoff *h = window->handoff;
	if (!h || !window->instance->viewer->handoff || !window->showing ||
			window->showing == h->seen.number) {
		return;
	}
	struct feedback *feedback = calloc(1, sizeof(*feedback));
	if (!feedback) {
		return;
	}
	feedback->window = window;
	feedback->of = (struct picture){ window->showing, window->picture_geometry,
		whole(window->picture_width), whole(window->picture_height) };
	feedback->is = wp_presentation_feedback(window->instance->presentation, window->picture);
	wp_presentation_feedback_add_listener(feedback->is, &feedback_listener, feedback);
	wl_list_insert(&h->feedbacks, &feedback->link);
}

static void forget_pictures(struct handoff *h) {
	struct feedback *feedback, *next;
	wl_list_for_each_safe(feedback, next, &h->feedbacks, link) {
		feedback_free(feedback);
	}
	h->seen = (struct picture){0};
}

void handoff_faded(struct window *window) {
	if (window->handoff) {
		forget_pictures(window->handoff);
		handoff_follow(window);
	}
}

/* ---- and what is so here -------------------------------------------------------- */

/* (It is over once both are there: what came of it, and how it is now. Unless nothing did.) */
static bool pending(const struct handoff *h) {
	return h->open && (h->result < 0 || (h->result == WIRE_RESULT_PASSED_ON && !h->settled));
}

static uint8_t now(const struct window *window) {
	const struct handoff *h = window->handoff;
	return !on(window) ? WIRE_HANDOFF_NONE :
		h->state == WIRE_HANDOFF_AWAY ? WIRE_HANDOFF_AWAY :
		pending(h) ? WIRE_HANDOFF_PENDING : h->state;
}

static void hold(struct window *window) {
	struct handoff *h = window->handoff;
	if (!h->held) {
		input_withhold(window->instance->input, window); // (while it can still be said)
		h->held = h->again = true;
	}
}

static void settle(struct window *window) {
	struct handoff *h = window->handoff;
	uint8_t state = now(window);
	if (state >= WIRE_HANDOFF_PENDING) {
		hold(window);
	} else {
		h->held = false;
	}
	if (state != h->shown) {
		h->shown = state;
		qoo_handoff_v1_set_state(h->qoo, state); // (the numbers are the same)
	}
}

void handoff_follow(struct window *window) {
	if (window->handoff) {
		tell_place(window, false);
		settle(window);
	}
}

bool handoff_holds(const struct window *window) {
	return window->handoff && window->handoff->held;
}

bool handoff_waits(const struct window *window) {
	return window->handoff && window->handoff->again;
}

bool handoff_resume(struct window *window) {
	bool again = handoff_waits(window) && !handoff_holds(window);
	if (again) {
		window->handoff->again = false;
	}
	return again;
}

/* ---- what the Mac says ------------------------------------------------------------ */

/* A click that does nothing is a riddle, unless someone says why. */
static void explain(struct window *window, uint8_t result) {
	struct app *app = window->instance->app;
	const char *name = app->name ? app->name : "this app";
	switch (result) {
	case WIRE_RESULT_NO_TURN:
		say_of(app->bundle, "the Mac did not bring %s to the front. Try again, or go to it "
			"there", name);
		break;
	case WIRE_RESULT_OLD_PICTURE:
		say_of(app->bundle, "the window of %s has just changed. Try again", name);
		break;
	case WIRE_RESULT_UNSUPPORTED:
		say_of(app->bundle, "this window of %s cannot be brought to the front from here. Go "
			"to it on the Mac", name);
		break;
	case WIRE_RESULT_DROPPED:
		say_of(app->bundle, "going to %s on the Mac was called off. Nothing has changed "
			"there", name);
		break;
	default:
		break;
	}
}

/* The Mac does not have it for that any more. What was asked for is not waited for either, and
 * what still comes of it changes nothing. */
static void revoke(struct window *window) {
	struct handoff *h = window->handoff;
	if (h) {
		h->open = 0;
		h->state = WIRE_HANDOFF_NONE;
		settle(window);
	}
}

static void revoke_all(struct viewer *viewer) {
	struct instance *instance;
	wl_list_for_each(instance, &viewer->instances, link) {
		struct window *window;
		wl_list_for_each(window, &instance->windows, link) {
			revoke(window);
		}
	}
}

/* Can the host have one for that now? Not while somebody there is still to compare the number,
 * nor while the Mac is locked: what it says then is not for afterwards. */
static bool can_offer(const struct viewer *viewer) {
	return viewer->handoff && !viewer->trouble && !(viewer->room && viewer->room->matching);
}

void handoff_told(struct window *window, const struct wire_handoff_state *told) {
	const struct viewer *viewer = window->instance->viewer;
	struct handoff *h = window->handoff;
	if (!h || !viewer->handoff) {
		return;
	} else if (!told->sequence && told->state == WIRE_HANDOFF_NONE) {
		revoke(window);
		return;
	}
	bool fits = told->sequence ?
		/* (That it was asked for we know. And from the Mac it only ever comes back.) */
		told->sequence == h->open && told->state != WIRE_HANDOFF_PENDING &&
			!(h->settled && told->state >= h->state) :
		/* (If it was said before the host knew of the request it is not about now.) */
		told->state == WIRE_HANDOFF_OFFERED && !(h->open && h->result < 0 && !h->settled);
	if (fits && can_offer(viewer)) {
		h->state = told->state;
		h->settled = true;
		settle(window);
	}
}

bool handoff_result(struct window *window, const struct wire_outcome *outcome) {
	struct handoff *h = window->handoff;
	if (!h || (outcome->sequence != h->last && outcome->sequence != h->late)) {
		return false;
	}
	if (outcome->sequence == h->last && h->result < 0) {
		h->result = outcome->result;
		explain(window, outcome->result);
		settle(window);
	}
	return true;
}

/* The Mac is locked, or asleep. What it had agreed to is over, and what was on the screen until
 * now says nothing of what will be. */
void handoff_locked(struct window *window) {
	if (window->handoff) {
		forget_pictures(window->handoff);
		revoke(window);
	}
}

/* ---- what qoo says ----------------------------------------------------------------- */

static void qoo_placed(void *data, struct qoo_handoff_v1 *qoo, uint32_t output, int32_t x,
		int32_t y, int32_t width, int32_t height, int32_t output_width,
		int32_t output_height, uint32_t output_scale) {
	struct window *window = data;
	struct handoff *h = window->handoff;
	h->placed = true;
	h->at = (struct place){ output, x, y, width, height, output_width, output_height,
		output_scale };
	/* (What has been seen was seen elsewhere, perhaps. So once more, as it is.) */
	forget_pictures(h);
	if (window->mapped && window->showing) {
		wl_surface_damage_buffer(window->picture, 0, 0, INT32_MAX, INT32_MAX);
		handoff_draws(window);
		wl_surface_commit(window->picture);
		wl_surface_commit(window->surface);
	}
	tell_place(window, false);
}

static void qoo_unplaced(void *data, struct qoo_handoff_v1 *qoo) {
	struct window *window = data;
	window->handoff->placed = false;
	tell_place(window, false);
}

static void qoo_asked(void *data, struct qoo_handoff_v1 *qoo, uint32_t serial, uint32_t cursor,
		wl_fixed_t x, wl_fixed_t y) {
	struct window *window = data;
	struct handoff *h = window->handoff;
	if (serial == h->serial || !cursor || now(window) != WIRE_HANDOFF_OFFERED) {
		return; // (the host has taken it back meanwhile: that is seen)
	}
	h->serial = serial;
	if (!certain(window)) {
		explain(window, WIRE_RESULT_OLD_PICTURE);
		return;
	}
	hold(window);
	tell_place(window, true);
	h->late = h->last && h->result < 0 ? h->last : h->late;
	h->open = h->last = ++window->instance->viewer->sequence;
	h->result = -1;
	h->settled = false;
	h->state = WIRE_HANDOFF_NONE; // (until the host says how it is then)
	struct link *link = window->instance->viewer->link;
	struct wire_out *out = link_begin(link, WIRE_V_HANDOFF, window->id);
	wire_put_u32(out, cursor);
	wire_put_u8(out, 1); // (a person: qoo says it of nobody else)
	wire_put_u32(out, h->last);
	wire_put_u32(out, h->revision);
	wire_put_u32(out, h->seen.geometry);
	wire_put_u32(out, h->seen.number);
	wire_put_f32(out, (float)wl_fixed_to_double(x));
	wire_put_f32(out, (float)wl_fixed_to_double(y));
	link_send(link);
	settle(window);
}

static const struct qoo_handoff_v1_listener handoff_listener = {
	.placed = qoo_placed,
	.unplaced = qoo_unplaced,
	.asked = qoo_asked,
};

static void instance_enabled(void *data, struct qoo_handoff_manager_v1 *manager, uint32_t yes) {
	struct instance *instance = data;
	instance->handoffs_on = yes;
	struct window *window;
	wl_list_for_each(window, &instance->windows, link) {
		handoff_follow(window);
	}
}

static const struct qoo_handoff_manager_v1_listener instance_listener = {
	.enabled = instance_enabled };

void handoff_listen(struct instance *instance) {
	if (instance->handoffs) {
		qoo_handoff_manager_v1_add_listener(instance->handoffs, &instance_listener, instance);
	}
}

/* ---- one window's ---------------------------------------------------------------------------- */

void handoff_open(struct window *window) {
	struct instance *instance = window->instance;
	if (window->handoff || !window->toplevel || !instance->viewer->handoff ||
			!instance->handoffs || !instance->presentation) {
		return;
	}
	struct handoff *h = window->handoff = calloc(1, sizeof(*h));
	if (h) {
		wl_list_init(&h->feedbacks);
		h->qoo = qoo_handoff_manager_v1_get_handoff(instance->handoffs, window->surface,
			window->picture);
		qoo_handoff_v1_add_listener(h->qoo, &handoff_listener, window);
	}
}

/* All of it was between us and that connection. */
void handoff_lost(struct window *window) {
	struct handoff *h = window->handoff;
	if (h) {
		forget_pictures(h);
		h->valid = false;
		h->revision = h->last = h->late = 0;
		revoke(window);
		h->again = false;
	}
}

void handoff_close(struct window *window) {
	if (window->handoff) {
		forget_pictures(window->handoff);
		qoo_handoff_v1_destroy(window->handoff->qoo);
		free(window->handoff);
		window->handoff = NULL;
	}
}

/* ---- the number ------------------------------------------------------------------------------ */

static void number_drop(struct room *room) {
	if (room->shown) {
		room->shown = 0;
		qoo_handoff_manager_v1_hide_number(room->manager);
	}
}

/* Nobody is to compare it any more. */
static void number_over(struct room *room) {
	number_drop(room);
	if (room->matching) {
		room->matching = 0;
		wl_event_source_timer_update(room->late, 0);
	}
}

static int number_late(void *data) {
	number_over(data);
	return 0;
}

/* (One that was there, or that was taken back before it came, never is again.) */
void number_told(struct viewer *viewer, struct wire_match *match) {
	struct room *room = viewer->room;
	bool fresh = room && viewer->handoff && match->generation > room->newest;
	if (fresh) {
		room->newest = match->generation;
	}
	if (fresh && match->show) {
		number_drop(room);
		revoke_all(viewer); // (that was agreed with the one before)
		room->matching = match->generation;
		const char *ms = getenv("QOO_MAC_NUMBER_MS"); // (for the tests)
		wl_event_source_timer_update(room->late, ms && atoi(ms) > 0 ? atoi(ms) : NUMBER_MS);
		if (room->on && !viewer->trouble) {
			room->shown = match->generation;
			qoo_handoff_manager_v1_show_number(room->manager, match->digits);
		}
	} else if (!match->show && room && match->generation == room->matching) {
		number_over(room);
	}
	explicit_bzero(match->digits, sizeof(match->digits));
}

void number_forget(struct viewer *viewer) {
	if (viewer->room) {
		number_over(viewer->room);
	}
}

/* ---- the line to qoo for it ---------------------------------------------------------------------- */

static void room_enabled(void *data, struct qoo_handoff_manager_v1 *manager, uint32_t yes) {
	struct room *room = data;
	room->on = yes;
	if (!yes) {
		number_drop(room); // (qoo has done that already)
	}
}

static const struct qoo_handoff_manager_v1_listener room_listener = { .enabled = room_enabled };

static void room_global(void *data, struct wl_registry *registry, uint32_t name,
		const char *interface, uint32_t version) {
	struct room *room = data;
	if (!room->manager && !strcmp(interface, qoo_handoff_manager_v1_interface.name)) {
		room->manager = wl_registry_bind(registry, name, &qoo_handoff_manager_v1_interface, 1);
		qoo_handoff_manager_v1_add_listener(room->manager, &room_listener, room);
	}
}

static void room_global_gone(void *data, struct wl_registry *registry, uint32_t name) {
}

static const struct wl_registry_listener room_registry = {
	.global = room_global,
	.global_remove = room_global_gone,
};

static int room_readable(int fd, uint32_t mask, void *data) {
	struct room *room = data;
	if ((mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR)) || (mask & WL_EVENT_READABLE &&
			wl_display_dispatch(room->display) < 0)) {
		room->failed = true;
	}
	return 0;
}

static void room_close(struct viewer *viewer) {
	struct room *room = viewer->room;
	viewer->room = NULL;
	if (!room) {
		return;
	}
	if (room->source) {
		wl_event_source_remove(room->source);
	}
	if (room->late) {
		wl_event_source_remove(room->late);
	}
	if (room->manager) {
		qoo_handoff_manager_v1_destroy(room->manager);
	}
	wl_registry_destroy(room->registry);
	wl_display_disconnect(room->display);
	free(room);
}

bool handoff_offered(struct viewer *viewer) {
	struct room *room = viewer->room;
	if (room || viewer->quiet) {
		return room;
	}
	struct wl_display *display = wl_display_connect(NULL);
	room = display ? calloc(1, sizeof(*room)) : NULL;
	if (!room) {
		if (display) {
			wl_display_disconnect(display);
		}
		return false;
	}
	viewer->room = room;
	room->viewer = viewer;
	room->display = display;
	room->registry = wl_display_get_registry(display);
	wl_registry_add_listener(room->registry, &room_registry, room);
	bool good = wl_display_roundtrip(display) >= 0 && room->manager &&
		wl_display_roundtrip(display) >= 0; // (with that it says whether it is switched on)
	room->late = wl_event_loop_add_timer(viewer->loop, number_late, room);
	room->source = wl_event_loop_add_fd(viewer->loop, wl_display_get_fd(display),
		WL_EVENT_READABLE, room_readable, room);
	if (!good || !room->late || !room->source) {
		room_close(viewer);
	}
	return viewer->room;
}

void handoffs_met(struct viewer *viewer, uint32_t features) {
	viewer->handoff = viewer->room && features & WIRE_FEATURE_HANDOFF;
	if (!viewer->handoff) {
		room_close(viewer);
	} else {
		viewer->room->newest = 0; // (they are counted anew)
	}
}

void handoffs_lost(struct viewer *viewer) {
	number_forget(viewer);
	viewer->handoff = false;
}

void handoffs_tend(struct viewer *viewer) {
	struct room *room = viewer->room;
	if (!room) {
		return;
	}
	bool behind = false;
	if (wl_display_dispatch_pending(room->display) < 0) {
		room->failed = true;
	} else if (wl_display_flush(room->display) < 0) {
		behind = errno == EAGAIN;
		room->failed = !behind;
	}
	if (behind != room->behind) {
		room->behind = behind;
		wl_event_source_fd_update(room->source,
			WL_EVENT_READABLE | (behind ? WL_EVENT_WRITABLE : 0));
	}
	if (room->failed) {
		room_close(viewer); // (windows that are open notice it themselves)
	}
}

void handoffs_finish(struct viewer *viewer) {
	room_close(viewer);
}
