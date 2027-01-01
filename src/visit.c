/*
 * A desktop of somebody's own on a monitor.
 *
 * What people have at home is not among the desktops of the monitors, and is drawn for
 * those who are there on a screen of their own (own.c). An admin can go there from a
 * monitor as well. That then shows such a screen, all over: a picture of the home as an
 * admin has it, with a bar of its own, and with a cursor that is in it ("the one inside").
 * Whatever an admin does at the monitor with a mouse or a keyboard, that one does. So
 * there is one way in which a home is seen and used, and this is no other.
 *
 * Meanwhile the monitor is on a desktop that is there for nothing else (QOO_VISIT), and
 * the one it showed goes on as any that is out of sight: an agent there works on, and has
 * pictures of what it did have pictures of. That is also why nothing about a home can
 * end up in the picture of somebody who is kept off it: they are not at this desktop, and
 * the monitor is all that this is put on.
 *
 * It ends as soon as the monitor shows another desktop, whoever wanted that and however;
 * and with whoever came here first, when they leave the monitor.
 */
#include <math.h>
#include <stdlib.h>

#include "audience.h"

struct qoo_visit {
	struct qoo_output *output;     // the monitor
	uint32_t audience;             // the picture there is on it
	struct wlr_scene_buffer *pane; // (and where that is)
	int back;                      // the desktop it showed
	uint32_t driver; // whose hands the one inside has: who used a mouse or a key last
};

/* An admin at the monitors, and not a program, a guest, or somebody on a screen of their
 * own. */
static bool at_desk(struct qoo_cursor *cursor) {
	return cursor && !cursor->guest && !cursor->fence && qoo_cursor_admin(cursor) &&
		!qoo_grant_for_cursor(cursor->server, cursor->id);
}

bool qoo_visit_may(struct qoo_cursor *cursor) {
	return at_desk(cursor);
}

static struct qoo_audience *picture_of(struct qoo_visit *visit) {
	return qoo_audience_by_id(visit->output->server, visit->audience);
}

static struct qoo_cursor *inside(struct qoo_visit *visit) {
	struct qoo_audience *audience = visit ? picture_of(visit) : NULL;
	return audience ? qoo_audience_cursor(audience) : NULL;
}

/* Is it at a monitor that shows somebody's own desktop, and on that? */
static struct qoo_visit *visit_of(struct qoo_cursor *cursor) {
	struct qoo_output *output = cursor && !cursor->away && !cursor->guest ?
		qoo_cursor_output(cursor) : NULL;
	return output && output->visit && at_desk(cursor) ? output->visit : NULL;
}

/* The one inside stands for them then: they are not to be seen twice. */
bool qoo_visit_covers(struct qoo_cursor *cursor) {
	return visit_of(cursor) != NULL;
}

/* (And of the same name, too: then there is no more to say of them.) */
bool qoo_visit_hides(struct qoo_cursor *cursor) {
	struct qoo_cursor *in = inside(visit_of(cursor));
	return in && in->who == cursor->who;
}

/* Is there one at this place on the monitors? */
bool qoo_visit_at(struct qoo_server *server, double lx, double ly) {
	struct qoo_output *output = qoo_output_at(server, lx, ly);
	return output && output->visit;
}

/* The desktop that is actually on the monitor, including a full-screen
 * window at home. */
int qoo_visit_desktop(struct qoo_output *output, struct qoo_output **home) {
	struct qoo_cursor *cursor = output ? inside(output->visit) : NULL;
	*home = NULL;
	return cursor ? qoo_cursor_desktop(cursor, home) : 0;
}

struct qoo_output *qoo_visit_home(struct qoo_output *output) {
	struct qoo_output *home;
	qoo_visit_desktop(output, &home);
	return home && home->home ? home : NULL;
}

/* On which one is it? */
const char *qoo_visit_monitor(struct qoo_cursor *cursor) {
	return cursor->visits ? cursor->visits->output->wlr_output->name : "";
}

/* May they go to desktops that are somebody's own, if those are open to them? On a screen
 * of their own, or as an admin at a monitor. */
bool qoo_goes_home(struct qoo_cursor *cursor) {
	return cursor && (cursor->own || at_desk(cursor));
}

/* The desktop of a screen that what comes to it is put on: the one it shows, or the one
 * it goes back to. */
int qoo_output_front(struct qoo_output *output) {
	return output->visit ? output->visit->back : output->desktop;
}

/* ---- whose hands these are -------------------------------------------------- */

/* For the one inside: who is at the mouse. NULL: nobody, or it is not one of those. */
struct qoo_cursor *qoo_visit_driver(struct qoo_cursor *cursor) {
	struct qoo_visit *visit = cursor ? cursor->visits : NULL;
	struct qoo_cursor *driver = visit ? qoo_cursor_by_id(cursor->server, visit->driver) : NULL;
	return visit && visit->output->visit == visit && visit_of(driver) == visit ? driver : NULL;
}

/* They have used something: it is their hand from now on. False: somebody else at that
 * monitor is holding something there, and has it until they let go. */
bool qoo_visit_drive(struct qoo_cursor *cursor) {
	struct qoo_visit *visit = visit_of(cursor);
	if (!visit || visit->driver == cursor->id) {
		return visit != NULL;
	}
	struct qoo_cursor *in = inside(visit), *before = qoo_visit_driver(in);
	if (before && before->passed) {
		return false;
	}
	visit->driver = cursor->id;
	if (in) {
		qoo_clip_turn(in); // (what they paste there is what they have copied)
	}
	if (before && before->shape != QOO_SHAPE_ARROW) {
		qoo_cursor_default_image(before);
	}
	return true;
}

/* Whose keys are these? The one inside has them, but for somebody who has gone on typing
 * in a window on another monitor. */
struct qoo_cursor *qoo_visit_typing(struct qoo_cursor *cursor) {
	struct qoo_visit *visit = visit_of(cursor);
	struct qoo_cursor *in = visit && !cursor->server->locked ? inside(visit) : NULL;
	bool elsewhere = cursor && cursor->focus && cursor->focus->output != qoo_cursor_output(cursor);
	return in && !elsewhere && !cursor->layer_focus ? in : cursor;
}

/* The one inside that has a button of theirs, for as long as they hold it. */
static struct qoo_cursor *holding(struct qoo_cursor *cursor) {
	struct qoo_cursor *in;
	wl_list_for_each(in, &cursor->server->cursors, link) {
		if (cursor->passed && in->visits && in->serial == cursor->passed_to) {
			return in;
		}
	}
	return NULL;
}

/* The one inside, if they would be over that at this place on the monitors, and where that
 * is for it. NULL: there it is something of the monitor's own. */
struct qoo_cursor *qoo_visit_there(struct qoo_cursor *cursor, double *lx, double *ly) {
	struct qoo_server *server = cursor->server;
	struct qoo_output *output = qoo_output_at(server, *lx, *ly);
	struct qoo_hit hit;
	if (!output || !output->visit || server->locked || !at_desk(cursor) ||
			qoo_notify_at(server, *lx, *ly) || qoo_layer_hit_test(server,
			ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, *lx, *ly, &hit)) {
		return NULL;
	}
	*lx -= output->box.x;
	*ly -= output->box.y;
	return inside(output->visit);
}

/* The one inside, if it is that which their pointer is over (or was, when they pressed a
 * button that is still down). NULL: it is on something of the monitor's own. */
struct qoo_cursor *qoo_visit_under(struct qoo_cursor *cursor) {
	if (cursor->guest || cursor->server->locked) {
		return NULL;
	} else if (cursor->passed) {
		return holding(cursor);
	}
	double lx = cursor->wlr_cursor->x, ly = cursor->wlr_cursor->y;
	return visit_of(cursor) && cursor->buttons_down == 0 && cursor->mode == QOO_MODE_PASSTHROUGH ?
		qoo_visit_there(cursor, &lx, &ly) : NULL;
}

/* What is under the pointer of the one inside is told by the pointer of who moves it. */
void qoo_visit_shape(struct qoo_cursor *in) {
	struct qoo_cursor *driver = qoo_visit_driver(in);
	if (driver && in->shape >= 0 && driver->shape != in->shape) {
		qoo_cursor_set_shape(driver, (enum qoo_shape)in->shape);
	}
}

/* Their pointer is there: so is that of the one inside. */
void qoo_visit_point(struct qoo_cursor *cursor, struct qoo_cursor *in, uint32_t time) {
	struct qoo_visit *visit = in->visits;
	if (cursor->pointer_cseat || cursor->in) {
		qoo_cursor_leave_cseat(cursor);
	}
	bool now = cursor->pointer_seq == cursor->server->seq; // (it is they who have just moved)
	if (!visit || (visit->driver != cursor->id && !(now && qoo_visit_drive(cursor)))) {
		if (cursor->shape != QOO_SHAPE_ARROW) {
			qoo_cursor_default_image(cursor);
		}
		return; // (somebody else at the same monitor has it in hand)
	}
	const struct wlr_box *box = &visit->output->box;
	in->guest_x = fmax(0, fmin(box->width - 1, cursor->wlr_cursor->x - box->x));
	in->guest_y = fmax(0, fmin(box->height - 1, cursor->wlr_cursor->y - box->y));
	in->pointer_seq = cursor->pointer_seq;
	if (in->shape < 0 && cursor->shape >= 0) {
		qoo_cursor_leave_cseat(in); // (they are new here: the app is to say again what it shows)
	}
	qoo_cursor_update_pointer(in, time);
	qoo_visit_shape(in);
}

/* A button of theirs: whose is it? The cursor itself, or the one inside; or NULL: nobody's,
 * as what it was pressed in has gone, or somebody else has the one inside in hand. */
struct qoo_cursor *qoo_visit_button(struct qoo_cursor *cursor, bool pressed, uint32_t time) {
	if (!pressed) {
		if (!cursor->passed) {
			return cursor;
		}
		struct qoo_cursor *in = holding(cursor);
		cursor->passed--;
		return in;
	}
	qoo_cursor_arrive(cursor);
	struct qoo_cursor *in = qoo_visit_under(cursor);
	if (!in) {
		return cursor->passed ? NULL : cursor; // (what they had pressed is gone)
	} else if (!qoo_visit_drive(cursor)) {
		return NULL;
	}
	if (cursor->focus) {
		qoo_cursor_set_focus_quiet(cursor, NULL); // (it is there that they type now)
	}
	qoo_visit_point(cursor, in, time);
	cursor->passed++;
	cursor->passed_to = in->serial;
	return in;
}

/* They hold nothing any more. */
void qoo_visit_let_go(struct qoo_cursor *cursor) {
	if (cursor->passed) {
		struct qoo_cursor *in = holding(cursor);
		cursor->passed = 0;
		if (in) {
			qoo_cursor_release_buttons(in);
		}
	}
}

/* ---- the picture ------------------------------------------------------------- */

bool qoo_visit_asleep(struct qoo_visit *visit) {
	return visit->output->sleeping;
}

/* A shot of a sleeping monitor or the first picture on waking needs
 * everything that changed in the home while the monitor was dark. */
bool qoo_visit_ready(struct qoo_visit *visit) {
	struct qoo_audience *audience = picture_of(visit);
	return audience && qoo_audience_present(audience);
}

/* There is a new one. (`damage`: what is another in it; NULL: all of it may be.) */
void qoo_visit_drawn(struct qoo_visit *visit, struct wlr_buffer *buffer,
		const pixman_region32_t *damage) {
	if (!visit->pane || !buffer) {
		return;
	}
	const struct wlr_box *box = &visit->output->box;
	bool same = visit->pane->dst_width == box->width && visit->pane->dst_height == box->height;
	wlr_scene_buffer_set_buffer_with_damage(visit->pane, buffer, same ? damage : NULL);
	if (!same) {
		pixman_region32_t all;
		pixman_region32_init_rect(&all, 0, 0, (unsigned)box->width, (unsigned)box->height);
		wlr_scene_buffer_set_dest_size(visit->pane, box->width, box->height);
		wlr_scene_buffer_set_opaque_region(visit->pane, &all);
		pixman_region32_fini(&all);
	}
}

/* As many points as the monitor has, or more. */
static int dense_for(struct qoo_output *output) {
	double scale = ceil((double)output->wlr_output->scale - 0.01);
	return scale < 1 ? 1 : scale > 3 ? 3 : (int)scale;
}

/* The monitors are where they are now, and as large. */
void qoo_visits_layout(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct qoo_visit *visit = output->visit;
		struct qoo_audience *audience = visit ? picture_of(visit) : NULL;
		if (!audience || wlr_box_empty(&output->box)) {
			continue;
		}
		wlr_scene_node_set_position(&visit->pane->node, output->box.x, output->box.y);
		int width = output->box.width, height = output->box.height, dense = dense_for(output);
		if ((audience->width != width || audience->height != height || audience->dense != dense) &&
				qoo_audience_resize(audience, width, height, dense, false)) {
			qoo_desktop_uncover(output, visit->back, NULL); // (there is no room for that)
		}
	}
}

/* ---- coming and going --------------------------------------------------------- */

/* `by` goes to that desktop of a home, at the monitor where they are. Returns the one
 * inside, or NULL. */
struct qoo_cursor *qoo_visit_begin(struct qoo_cursor *by, struct qoo_output *home, int desktop) {
	struct qoo_server *server = by->server;
	struct qoo_output *output = qoo_cursor_output(by);
	if (!at_desk(by) || server->locked || !output || output->going || wlr_box_empty(&output->box) ||
			!home->home || !qoo_desktop_open_to(home, desktop, by)) {
		return NULL;
	}
	qoo_cursor_arrive(by);
	struct qoo_cursor *in = inside(output->visit);
	if (in) { // (from one home to another)
		qoo_visit_drive(by);
		qoo_desktop_go(home, desktop, in, false);
		return in;
	}
	if (output->ndesktops >= QOO_MAX_DESKTOPS) {
		qoo_notify_show(server, NULL, "There are too many desktops here", "To show one of "
			"somebody’s own, this screen needs room for one more. Remove one first.");
		return NULL;
	}
	struct qoo_visit *visit = calloc(1, sizeof(*visit));
	if (!visit) {
		return NULL;
	}
	visit->output = output;
	visit->driver = by->id;
	visit->back = output->desktop;
	qoo_launcher_close(by);
	qoo_cursor_end_interactive(by);
	struct qoo_audience *audience = qoo_audience_visit(visit, home, desktop, by->who,
		output->box.width, output->box.height, dense_for(output));
	if (!audience) {
		free(visit);
		qoo_notify_show(server, NULL, "That desktop cannot be shown here now",
			"There is no memory left for one more picture of this size.");
		return NULL;
	}
	visit->audience = audience->id;
	visit->pane = wlr_scene_buffer_create(server->layer_visit, NULL);
	wlr_scene_node_set_position(&visit->pane->node, output->box.x, output->box.y);
	qoo_visit_drawn(visit, audience->shown, NULL);
	qoo_overview_drop(output);
	qoo_panel_tips_drop(output);
	output->visit = visit;
	qoo_desktop_cover(output, by);
	in = inside(output->visit);
	if (in) {
		in->desks = output->serial; // (whose desktops are in its bar)
		qoo_clip_turn(in);
		qoo_cursor_update_pointer(by, qoo_now_msec());
		qoo_panel_update(server);
	}
	return in;
}

/* The monitor is about to show something else: nothing of it is left there. The one
 * inside may be who is doing this at the moment, so its end comes a little later. */
void qoo_visit_over(struct qoo_output *output) {
	struct qoo_visit *visit = output->visit;
	if (!visit) {
		return;
	}
	struct qoo_audience *audience = picture_of(visit);
	struct qoo_cursor *in = inside(visit);
	output->visit = NULL;
	if (in) {
		in->visits = NULL;
		qoo_guest_let_go(in);
	}
	wlr_scene_node_destroy(&visit->pane->node);
	if (audience) {
		audience->visit = NULL;
		qoo_audience_leave(output->server, audience->id);
	}
	free(visit);
}

/* Its picture is ending, or shows no home any more: back to the desktop from before. */
void qoo_visit_back(struct qoo_visit *visit) {
	qoo_desktop_uncover(visit->output, visit->back, NULL);
}

static void look(void *data) {
	struct qoo_server *server = data;
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->visit && !qoo_visit_home(output)) {
			qoo_visit_back(output->visit);
		}
	}
}

/* The one inside was put on another desktop, as that one is not open to it any more. (It
 * is said while the desktops are being gone through.) */
void qoo_visit_stray(struct qoo_visit *visit) {
	wl_event_loop_add_idle(visit->output->server->loop, look, visit->output->server);
}

/* `by` wants that desktop: is it here that it is seen to? The one inside goes nowhere but
 * from home to home, and whoever is at the monitor goes to a home by way of one. */
bool qoo_visit_go(struct qoo_cursor *by, struct qoo_output *output, int desktop) {
	if (by->visits && !output->home) {
		struct qoo_visit *visit = by->visits;
		struct qoo_cursor *driver = qoo_visit_driver(by);
		if (output == visit->output) {
			qoo_desktop_uncover(output, desktop, driver);
		} else if (driver) {
			qoo_desktop_go(output, desktop, driver, false);
		}
		return true;
	} else if (output->home && at_desk(by)) {
		qoo_visit_begin(by, output, desktop);
		return true;
	}
	return false;
}

/* This cursor is going. What it came to see goes from the monitor with it. */
void qoo_visit_leave(struct qoo_cursor *cursor) {
	if (cursor->guest) {
		return;
	}
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		struct qoo_audience *audience = output->visit ? picture_of(output->visit) : NULL;
		if (audience && audience->who == cursor->who) {
			qoo_visit_back(output->visit);
		}
	}
}

/* The desktops of a monitor have other numbers now. */
void qoo_visit_renumber(struct qoo_output *output, int index, int by) {
	struct qoo_visit *visit = output->visit;
	if (visit && by > 0 && visit->back >= index) {
		visit->back++;
	} else if (visit && by < 0 && visit->back >= index && visit->back > 0) {
		visit->back--;
	}
}
