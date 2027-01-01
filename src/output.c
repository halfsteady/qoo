#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <wlr/backend/headless.h>
#include <wlr/backend/multi.h>
#include <wlr/types/wlr_output_management_v1.h>

#include "shell.h"

/* The furthest a screen may be put from the corner, either way. */
#define OUTPUT_FAR 50000

/* How often in a row a refused picture is tried again: over two seconds, less and less
 * often. The first time after 2 ms: some cards say that the picture before is on the screen,
 * and still refuse the next one at that moment. (Then it is in time for the same frame.) */
#define REFUSED_MOST 10

static void output_manager_publish(struct qoo_server *server);

static int output_again(void *data) {
	struct qoo_output *output = data;
	output->asked = 0;
	wlr_output_schedule_frame(output->wlr_output);
	return 0;
}

/* Is there anything new in its picture? (A screen can be due for another reason: its pointer
 * has moved, or somebody has asked for a frame. That is what `needs_frame` says.) */
bool qoo_output_changed(struct qoo_output *output) {
	struct wlr_scene_output *scene_output = wlr_scene_get_scene_output(
		output->server->scene, output->wlr_output);
	bool due = output->wlr_output->needs_frame;
	output->wlr_output->needs_frame = false;
	bool changed = scene_output && wlr_scene_output_needs_frame(scene_output);
	output->wlr_output->needs_frame = due;
	return changed;
}

/* Show what is new on this screen, if anything is. False: it was refused. */
bool qoo_output_draw(struct qoo_output *output) {
	struct wlr_scene_output *scene_output = wlr_scene_get_scene_output(
		output->server->scene, output->wlr_output);
	qoo_match_settle(output);
	if (!scene_output || !wlr_scene_output_needs_frame(scene_output)) {
		return true;
	}
	uint64_t began = qoo_now_usec(), points = 0;
	qoo_shades_follow(output->server);
	qoo_hw_settle(output);
	bool still = output->hw && output->shown && !qoo_output_changed(output);
	if (still && qoo_hw_move(output)) {
		output->wlr_output->needs_frame = false;
		return true;
	}
	struct wlr_output_state state;
	wlr_output_state_init(&state);
	bool ok = true;
	if (still) {
		/* The pointer that the monitor draws itself is another one, and nothing else. */
		wlr_output_state_set_buffer(&state, output->shown);
		qoo_damage_nothing(&state);
	} else {
		qoo_given_wait(output->given, &scene_output->damage_ring.current);
		ok = wlr_scene_output_build_state(scene_output, &state, NULL);
		points = ok ? qoo_region_points(&state.damage) : 0;
		output->cost.copied += qoo_given_add(output->given, ok ? &state : NULL);
	}
	if (ok) {
		uint64_t asked = qoo_now_usec();
		ok = wlr_output_commit_state(output->wlr_output, &state);
		qoo_stats_asked(output, asked, ok);
	}
	wlr_output_state_finish(&state);
	if (ok) {
		qoo_stats_drawn(output, began, points);
		qoo_hw_shown(output);
	}
	return ok;
}

/* Ask for a frame then, if none is asked for sooner. */
static void output_later(struct qoo_output *output, uint64_t now, uint64_t then) {
	if (!output->asked || then < output->asked) {
		output->asked = then;
		wl_event_source_timer_update(output->again, (int)((then - now) / 1000) + 1);
	}
}

/* With a picture comes the time for the next one. There is none when only that pointer has
 * moved, or nothing at all, and whoever asked for a frame (what is about to move, an app that
 * waits for its turn) would be asked again at once, thousands of times a second. So there is no
 * whole round then: if it was the pointer, it goes where it is, and for everybody else that is
 * soon enough when a picture could have been; and if not, a quarter of that time after the
 * last. (What begins to move is not to wait for all of it.) */
static bool output_only_pointer(struct qoo_output *output, uint64_t now) {
	uint64_t whole = output->told + qoo_output_period(output);
	if (!output->hw || !output->shown || now >= whole) {
		return false;
	}
	qoo_hw_settle(output);
	uint64_t moves = output->cost.pointers;
	if (!output->hw || qoo_output_changed(output) || qoo_plane_waits(output) ||
			!qoo_hw_move(output)) {
		return false;
	}
	bool moved = output->cost.pointers != moves;
	if (!moved && now >= output->turn) {
		return false;
	}
	output->wlr_output->needs_frame = false;
	output_later(output, now, moved ? whole : output->turn);
	return true;
}

static void output_frame(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, frame);
	struct wlr_scene_output *scene_output = wlr_scene_get_scene_output(
		output->server->scene, output->wlr_output);
	if (!scene_output || output->sleeping) {
		return; // switched off
	}
	uint64_t began = qoo_now_usec(), pictures = output->cost.pictures;
	qoo_cursors_catch_up(output->server);
	qoo_picks_draw(output->server, output, NULL);
	if (output_only_pointer(output, began)) {
		return;
	}
	output->cost.due++;
	qoo_anim_frame(output);
	qoo_plane_tick(output);
	qoo_handoff_follow(output->server);
	/* A monitor can be busy still with the picture before (EBUSY). What was to be seen
	 * is not lost, but nothing else asks for a frame until something changes again. Not
	 * for ever: on another console every one is refused, until this one is back. */
	bool ok = qoo_output_draw(output);
	uint32_t period = qoo_output_period(output);
	output->turn = ok && output->hw && output->cost.pictures == pictures ? began + period / 4 : 0;
	if (ok) {
		output->refused = 0;
	} else if (output->refused < REFUSED_MOST) {
		wl_event_source_timer_update(output->again, 2 << output->refused++);
	}

	/* (The apps' turn is once for each picture that there could have been. After one that there
	 * was, it is this.) */
	if (output->turn && began < output->told + period) {
		output_later(output, began, output->told + period);
		return;
	}
	output->told = output->turn ? began : 0;
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	wlr_scene_output_send_frame_done(scene_output, &now);
	qoo_plane_frame_done(output, &now);
}

static void output_present(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, present);
	const struct wlr_output_event_present *event = data;
	if (event->presented) {
		qoo_stats_shown(output, (uint64_t)event->when.tv_sec * 1000000 +
			(uint64_t)event->when.tv_nsec / 1000);
	}
}

/* Keep hold of the picture each screen is showing. */
static void output_commit(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, commit);
	const struct wlr_output_event_commit *event = data;
	if (event->state->committed & (WLR_OUTPUT_STATE_ENABLED | WLR_OUTPUT_STATE_MODE |
			WLR_OUTPUT_STATE_SCALE | WLR_OUTPUT_STATE_TRANSFORM)) {
		qoo_hw_reset(output);
	}
	if (!(event->state->committed & WLR_OUTPUT_STATE_BUFFER)) {
		return;
	}
	qoo_given_shown(output->given, event->state->buffer);
	if (output->shown) {
		wlr_buffer_unlock(output->shown);
	}
	output->shown = event->state->buffer ?
		wlr_buffer_lock(event->state->buffer) : NULL;
}

static void output_request_state(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, request_state);
	const struct wlr_output_event_request_state *event = data;
	if (!output->sleeping) {
		wlr_output_commit_state(output->wlr_output, event->state);
	}
}

static void output_unplace(struct qoo_output *output);

static void output_destroy(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, destroy);
	struct qoo_server *server = output->server;
	qoo_picks_drop(server, output);
	output->going = true; // (nothing starts to move on it from here)
	qoo_match_output_gone(output);
	qoo_screen_gone(output);
	qoo_anim_output_gone(output);
	/* Out of the desktop first: while it is part of it, a window being
	 * dragged could be put back on it, and what a window uncovers would
	 * start being shown on it, just as it is taken apart. */
	output_unplace(output);
	qoo_desktop_output_gone(output); // its windows move to a screen that is left
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		if (device->output == output->wlr_output) {
			device->output = NULL;
			if (device->cursor) {
				wlr_cursor_map_input_to_output(device->cursor->wlr_cursor,
					device->wlr_device, NULL);
			}
		}
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->kept_on == output) {
			qoo_cursor_keep_on(cursor, NULL);
		}
	}
	qoo_foreign_output_destroy(server, output->wlr_output);
	qoo_layer_output_destroy(output);
	qoo_panel_output_destroy(output);
	if (output->shown) {
		wlr_buffer_unlock(output->shown);
	}
	qoo_hw_output_gone(output);
	qoo_given_destroy(output->given);
	if (output->wallpaper) {
		wlr_scene_node_destroy(&output->wallpaper->node);
	}
	wl_event_source_remove(output->again);
	wl_list_remove(&output->present.link);
	wl_list_remove(&output->frame.link);
	wl_list_remove(&output->commit.link);
	wl_list_remove(&output->request_state.link);
	wl_list_remove(&output->destroy.link);
	wl_list_remove(&output->link);
	output->wlr_output->data = NULL;
	free(output);
	qoo_notify_relayout(server, false);
	qoo_lock_layout(server);
	output_manager_publish(server);
}

/* Put a screen into the desktop, at (x, y) or wherever there is room. */
static void output_place(struct qoo_output *output, bool positioned, int x,
		int y) {
	struct qoo_server *server = output->server;
	struct wlr_output_layout_output *l_output = positioned ?
		wlr_output_layout_add(server->output_layout, output->wlr_output, x, y) :
		wlr_output_layout_add_auto(server->output_layout, output->wlr_output);
	if (l_output && !wlr_scene_get_scene_output(server->scene, output->wlr_output)) {
		struct wlr_scene_output *scene_output =
			wlr_scene_output_create(server->scene, output->wlr_output);
		wlr_scene_output_layout_add_output(server->scene_layout, l_output,
			scene_output);
	}
}

/* Take a switched-off screen out of the desktop. */
static void output_unplace(struct qoo_output *output) {
	output->sleeping = false;
	struct qoo_server *server = output->server;
	qoo_anim_output_gone(output);
	struct wlr_scene_output *scene_output =
		wlr_scene_get_scene_output(server->scene, output->wlr_output);
	if (scene_output) {
		wlr_scene_output_destroy(scene_output);
	}
	wlr_output_layout_remove(server->output_layout, output->wlr_output);
}

static int enabled_outputs(struct qoo_server *server) {
	int count = 0;
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		count += qoo_output_enabled(output) ? 1 : 0;
	}
	return count;
}

struct qoo_output *qoo_output_at(struct qoo_server *server, double lx,
		double ly) {
	struct wlr_output *output =
		wlr_output_layout_output_at(server->output_layout, lx, ly);
	if (!output) {
		double cx, cy;
		wlr_output_layout_closest_point(server->output_layout, NULL, lx, ly,
			&cx, &cy);
		output = wlr_output_layout_output_at(server->output_layout, cx, cy);
	}
	return output ? output->data : NULL;
}

/* ---- virtual screens --------------------------------------------------- */

static void find_headless(struct wlr_backend *backend, void *data) {
	struct qoo_server *server = data;
	if (wlr_backend_is_headless(backend)) {
		server->headless = backend;
	}
}

/* Make sure there is somewhere to create screens that have no monitor. */
void qoo_output_setup_virtual(struct qoo_server *server) {
	if (!wlr_backend_is_multi(server->backend)) {
		return;
	}
	wlr_multi_for_each_backend(server->backend, find_headless, server);
	if (!server->headless) {
		server->headless = wlr_headless_backend_create(server->loop);
		if (server->headless &&
				!wlr_multi_backend_add(server->backend, server->headless)) {
			wlr_backend_destroy(server->headless);
			server->headless = NULL;
		}
	}
}

const char *qoo_output_add_virtual(struct qoo_server *server, int width,
		int height, const char *name, struct qoo_output **added) {
	if (!server->headless) {
		return "virtual screens are not available in this session";
	}
	if (width < 320 || height < 200 || width > 8192 || height > 8192) {
		return "a virtual screen wants a size from 320x200 to 8192x8192";
	}
	/* (One that is called what an earlier one was is that one, come back: the
	 * windows that were on it return to it.) */
	if (qoo_home_name(name)) return "That name is reserved for personal desktops.";
	if (name && (strlen(name) > 30 || strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
			"abcdefghijklmnopqrstuvwxyz0123456789-_") != strlen(name))) {
		return "a screen's name is letters, digits and dashes, 30 at most";
	}
	if (name && qoo_output_by_name(server, name)) {
		return "there is a screen of that name";
	}
	if (!qoo_view_room(server, width, height, NULL)) {
		return QOO_NO_ROOM;
	}
	server->adding_virtual = true;
	server->adding_name = name;
	struct wlr_output *wlr_output =
		wlr_headless_add_output(server->headless, width, height);
	server->adding_virtual = false;
	server->adding_name = NULL;
	if (!wlr_output || !wlr_output->data) {
		return "the virtual screen could not be created";
	}
	if (added) {
		*added = wlr_output->data;
	}
	return NULL;
}

const char *qoo_output_remove_virtual(struct qoo_output *output) {
	if (!wlr_output_is_headless(output->wlr_output)) {
		return "that is a real screen; switch it off instead (output NAME off)";
	}
	int others = 0;
	struct qoo_output *other;
	wl_list_for_each(other, &output->server->outputs, link) {
		others += other != output && qoo_output_enabled(other) ? 1 : 0;
	}
	if (others == 0) {
		return "this is the only screen that is on";
	}
	wlr_output_destroy(output->wlr_output);
	return NULL;
}

struct qoo_output *qoo_output_by_name(struct qoo_server *server,
		const char *name) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (!strcmp(output->wlr_output->name, name)) {
			return output;
		}
	}
	return NULL;
}

static const struct {
	const char *name;
	enum wl_output_transform transform;
} transforms[] = {
	{"normal", WL_OUTPUT_TRANSFORM_NORMAL}, {"90", WL_OUTPUT_TRANSFORM_90},
	{"180", WL_OUTPUT_TRANSFORM_180}, {"270", WL_OUTPUT_TRANSFORM_270},
	{"flipped", WL_OUTPUT_TRANSFORM_FLIPPED},
	{"flipped-90", WL_OUTPUT_TRANSFORM_FLIPPED_90},
	{"flipped-180", WL_OUTPUT_TRANSFORM_FLIPPED_180},
	{"flipped-270", WL_OUTPUT_TRANSFORM_FLIPPED_270},
};

static char *settings_word(char **rest) {
	char *p = *rest;
	while (*p == ' ' || *p == '\t') {
		p++;
	}
	char *word = p;
	while (*p && *p != ' ' && *p != '\t') {
		p++;
	}
	if (*p) {
		*p++ = '\0';
	}
	*rest = p;
	return word;
}

/*
 * Change a screen's settings. `settings` is a list of words:
 *   mode WxH[@Hz]   mode auto[@Hz]   scale N   pos X Y
 *   transform normal|90|180|270|flipped...   on | off
 * Returns NULL on success, or what was wrong. Nothing changes on failure.
 */
const char *qoo_output_change(struct qoo_output *output, const char *settings) {
	struct qoo_server *server = output->server;
	struct wlr_output *wlr_output = output->wlr_output;
	char *copy = strdup(settings), *rest = copy;
	const char *error = NULL;
	bool positioned = false, enable = qoo_output_enabled(output);
	bool sized = false, automatic = false, any = qoo_screen_any_size(output);
	double hz = 0;
	int x = 0, y = 0;
	struct wlr_output_state state;
	wlr_output_state_init(&state);

	for (char *word; !error && *(word = settings_word(&rest));) {
		if (!strcmp(word, "mode")) {
			int width = 0, height = 0, theirs = 0;
			char *size = settings_word(&rest);
			automatic = !strncmp(size, "auto", 4) && (!size[4] || size[4] == '@');
			hz = 0;
			if (automatic ? size[4] && sscanf(size + 5, "%lf", &hz) != 1 :
					sscanf(size, "%dx%d@%lf", &width, &height, &hz) < 2) {
				error = "mode wants WIDTHxHEIGHT, WIDTHxHEIGHT@HZ or auto";
				break;
			}
			if (automatic && !qoo_screen_asks(output, &width, &height, &theirs)) {
				error = "this screen asks for no size of its own";
				break;
			}
			if (width < 16 || height < 16 || width > 16384 || height > 16384 ||
					!(hz >= 0 && hz <= 1000)) {
				error = "mode wants WIDTHxHEIGHT, WIDTHxHEIGHT@HZ or auto";
				break;
			}
			sized = true;
			/* A window on another computer may ask for as many pictures a second as that
			 * one shows. Here the processor draws them, so it is 60 unless they say. */
			double near = hz > 0 ? hz : any ? 60 : theirs / 1000.0;
			/* One of the screen's own modes if it has it; closest refresh. */
			struct wlr_output_mode *mode, *best = NULL;
			wl_list_for_each(mode, &wlr_output->modes, link) {
				if (mode->width != width || mode->height != height) {
					continue;
				}
				if (!best || (near > 0 ?
						fabs(mode->refresh / 1000.0 - near) < fabs(best->refresh / 1000.0 - near) :
						mode->refresh > best->refresh)) {
					best = mode;
				}
			}
			if (best && any && fabs(best->refresh / 1000.0 - near) >= 1) {
				best = NULL;
			}
			if (any && !qoo_view_room(server, width, height, wlr_output)) {
				error = QOO_NO_ROOM;
			} else if (best) {
				wlr_output_state_set_mode(&state, best);
			} else if (any) {
				wlr_output_state_set_custom_mode(&state, width, height, (int)(near * 1000));
			} else {
				error = "this screen has no such mode (see qooctl outputs)";
			}
		} else if (!strcmp(word, "scale")) {
			double scale = atof(settings_word(&rest));
			if (!(scale >= 0.5 && scale <= 4)) { // (nor "nan")
				error = "scale wants a number from 0.5 to 4";
				break;
			}
			/* Fractional scales are sent to apps in 120ths. */
			wlr_output_state_set_scale(&state, (float)(round(scale * 120) / 120));
		} else if (!strcmp(word, "pos") || !strcmp(word, "position")) {
			double px, py;
			/* (Farther out than that is where desktops out of sight are
			 * drawn, see view.c.) */
			if (!qoo_number(settings_word(&rest), &px) ||
					!qoo_number(settings_word(&rest), &py) ||
					fabs(px) > OUTPUT_FAR || fabs(py) > OUTPUT_FAR) {
				error = "pos wants X Y, no more than 50000 either way";
				break;
			}
			x = (int)px;
			y = (int)py;
			positioned = true;
		} else if (!strcmp(word, "transform")) {
			char *name = settings_word(&rest);
			size_t i, n = sizeof(transforms) / sizeof(transforms[0]);
			for (i = 0; i < n && strcmp(transforms[i].name, name); i++) {
			}
			if (i == n) {
				error = "transform wants normal, 90, 180, 270 or flipped[-90|-180|-270]";
				break;
			}
			wlr_output_state_set_transform(&state, transforms[i].transform);
		} else if (!strcmp(word, "on") || !strcmp(word, "enable")) {
			enable = true;
		} else if (!strcmp(word, "off") || !strcmp(word, "disable")) {
			enable = false;
		} else {
			error = "unknown setting (mode, scale, pos, transform, on, off)";
		}
	}
	if (!error && !enable && qoo_output_enabled(output) && enabled_outputs(server) <= 1) {
		error = "this is the only screen that is on";
	}
	if (!error) {
		if (enable && !wlr_output->enabled &&
				!(state.committed & WLR_OUTPUT_STATE_MODE) &&
				!wl_list_empty(&wlr_output->modes)) {
			/* Coming back on: a real screen needs to be told its mode. */
			struct wlr_output_mode *mode = (output->sleeping || output->fixed) &&
				wlr_output->current_mode ?
				wlr_output->current_mode : wlr_output_preferred_mode(wlr_output);
			if (any && !wlr_output->current_mode && wlr_output->width > 0) {
				wlr_output_state_set_custom_mode(&state, wlr_output->width,
					wlr_output->height, wlr_output->refresh);
			} else if (mode) {
				wlr_output_state_set_mode(&state, mode);
			}
		}
		wlr_output_state_set_enabled(&state, enable);
		if (!wlr_output_commit_state(wlr_output, &state)) {
			error = "the screen refused those settings";
		}
	}
	wlr_output_state_finish(&state);
	free(copy);
	if (error) {
		return error;
	}
	if (sized) {
		output->fixed = !automatic;
		output->hz = hz;
	}
	output->was_off = false;
	output->sleeping = false;
	output->last_local = qoo_now_msec();
	if (!enable) {
		output_unplace(output);
	} else if (positioned ||
			!wlr_output_layout_get(server->output_layout, wlr_output)) {
		output_place(output, positioned, x, y);
	}
	if (enable) {
		qoo_screen_woke(output);
	}
	return NULL;
}

/* The same, said by a command or a program: that is how it is to be, and what was being
 * tried on the Screens page does not go back. */
const char *qoo_output_configure(struct qoo_output *output, const char *settings) {
	const char *error = qoo_output_change(output, settings);
	if (!error) {
		qoo_screen_settle(output);
	}
	return error;
}

/* Settings from the config file for a screen with this name, if any. */
void qoo_output_rules(struct qoo_output *output) {
	struct qoo_output_rule *rule;
	wl_list_for_each(rule, &output->server->output_rules, link) {
		if (strcmp(rule->name, output->wlr_output->name) && strcmp(rule->name, "*")) {
			continue;
		}
		const char *error = qoo_output_change(output, rule->settings);
		if (error) {
			wlr_log(WLR_ERROR, "config: output %s %s: %s", rule->name,
				rule->settings, error);
		}
	}
}

const char *qoo_transform_name(enum wl_output_transform transform) {
	size_t t, n = sizeof(transforms) / sizeof(transforms[0]);
	for (t = 0; t < n - 1 && transforms[t].transform != transform; t++) {
	}
	return transforms[t].name;
}

void qoo_output_describe(struct qoo_server *server, FILE *out) {
	fputs("{\"ok\":true,\"outputs\":[", out);
	bool first = true;
	struct qoo_output *output;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		if (server->ipc_fence && output != server->ipc_fence) {
			continue;
		}
		struct wlr_output *o = output->wlr_output;
		struct wlr_box box = {0};
		wlr_output_layout_get_box(server->output_layout, o, &box);
		fprintf(out, "%s{\"name\":\"%s\",\"enabled\":%s,\"x\":%d,\"y\":%d,"
			"\"width\":%d,\"height\":%d,\"mode\":{\"width\":%d,\"height\":%d,"
			"\"refresh\":%.3f},\"scale\":%.4g,\"transform\":\"%s\","
			"\"usable\":{\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d},"
			"\"virtual\":%s,\"any_size\":%s,\"automatic\":%s,\"desktop\":%d,\"modes\":[",
			first ? "" : ",", o->name, qoo_output_enabled(output) ? "true" : "false",
			box.x, box.y, box.width, box.height, o->width, o->height, o->refresh / 1000.0,
			o->scale, qoo_transform_name(o->transform), output->usable.x, output->usable.y,
			output->usable.width, output->usable.height,
			wlr_output_is_headless(o) ? "true" : "false",
			qoo_screen_any_size(output) ? "true" : "false",
			!output->fixed && qoo_screen_asks(output, NULL, NULL, NULL) ? "true" : "false",
			output->desktop + 1);
		first = false;
		struct wlr_output_mode *mode;
		bool first_mode = true;
		wl_list_for_each(mode, &o->modes, link) {
			fprintf(out, "%s{\"width\":%d,\"height\":%d,\"refresh\":%.3f,"
				"\"preferred\":%s}", first_mode ? "" : ",", mode->width,
				mode->height, mode->refresh / 1000.0,
				mode->preferred ? "true" : "false");
			first_mode = false;
		}
		fputs("]", out);
		if (output->hw_can) { // (whose pointer the monitor draws itself)
			fprintf(out, ",\"hardware_pointer\":%u", output->hw ? output->hw->id : 0);
		}
		if (qoo_match_how(output)) {
			fprintf(out, ",\"number\":\"%s\"", qoo_match_how(output));
		}
		fputs(output->sleeping ? ",\"sleeping\":true}" : "}", out);
	}
	fputs("]}", out);
}

/* ---- wlr-output-management: wlr-randr, wdisplays, kanshi --------------- */

/* Tell display-settings programs what the screens look like now. */
static void output_manager_publish(struct qoo_server *server) {
	struct wlr_output_configuration_v1 *config =
		wlr_output_configuration_v1_create();
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_output_configuration_head_v1 *head =
			wlr_output_configuration_head_v1_create(config, output->wlr_output);
		struct wlr_box box;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output, &box);
		head->state.enabled = qoo_output_enabled(output) && !wlr_box_empty(&box);
		head->state.x = box.x;
		head->state.y = box.y;
	}
	wlr_output_manager_v1_set_configuration(server->output_mgr, config);
}

static void output_manager_apply(struct qoo_server *server,
		struct wlr_output_configuration_v1 *config, bool test_only) {
	bool ok = true;
	struct wlr_output_configuration_head_v1 *head;
	/* Everything is checked first, so a bad request changes nothing. It must
	 * leave a screen on, and none of them out of all reach. */
	int left_on = 0;
	struct qoo_output *each;
	wl_list_for_each(each, &server->outputs, link) {
		bool on = qoo_output_enabled(each);
		wl_list_for_each(head, &config->heads, link) {
			if (head->state.output == each->wlr_output) {
				on = head->state.enabled;
			}
		}
		left_on += on;
	}
	ok = left_on > 0;
	wl_list_for_each(head, &config->heads, link) {
		if (head->state.enabled && (abs(head->state.x) > OUTPUT_FAR ||
				abs(head->state.y) > OUTPUT_FAR)) {
			ok = false;
		}
		struct wlr_output_state state;
		wlr_output_state_init(&state);
		wlr_output_head_v1_state_apply(&head->state, &state);
		ok = ok && wlr_output_test_state(head->state.output, &state);
		wlr_output_state_finish(&state);
	}
	/* The ones that are to be on go first, so that windows on one that goes
	 * off have somewhere to go. */
	for (int pass = 0; ok && !test_only && pass < 2; pass++) {
		wl_list_for_each(head, &config->heads, link) {
			struct wlr_output *wlr_output = head->state.output;
			if (head->state.enabled != (pass == 0)) {
				continue;
			}
			struct qoo_output *output = wlr_output->data;
			struct wlr_output_state state;
			wlr_output_state_init(&state);
			wlr_output_head_v1_state_apply(&head->state, &state);
			/* (They say all of it each time, also when only something else is to change.) */
			struct wlr_output_mode *mode = head->state.mode;
			bool same = !head->state.enabled || (mode ? mode == wlr_output->current_mode :
				head->state.custom_mode.width == wlr_output->width &&
				head->state.custom_mode.height == wlr_output->height &&
				head->state.custom_mode.refresh == wlr_output->refresh);
			bool committed = wlr_output_commit_state(wlr_output, &state);
			wlr_output_state_finish(&state);
			ok = ok && committed;
			if (!committed || !output) {
				continue;
			}
			qoo_screen_settle(output);
			if (!same) {
				int width = 0, height = 0;
				qoo_screen_asks(output, &width, &height, NULL);
				output->fixed = !mode || !mode->preferred || mode->width != width ||
					mode->height != height;
				output->hz = wlr_output->refresh / 1000.0;
			}
			output->was_off = false;
			output->sleeping = false;
			output->last_local = qoo_now_msec();
			if (head->state.enabled) {
				output_place(output, true, head->state.x, head->state.y);
			} else {
				output_unplace(output);
			}
		}
	}
	if (ok) {
		wlr_output_configuration_v1_send_succeeded(config);
	} else {
		wlr_output_configuration_v1_send_failed(config);
	}
	wlr_output_configuration_v1_destroy(config);
	if (!test_only) {
		output_manager_publish(server);
	}
}

static void server_output_mgr_apply(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, output_mgr_apply);
	output_manager_apply(server, data, false);
}

static void server_output_mgr_test(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, output_mgr_test);
	output_manager_apply(server, data, true);
}

/*
 * The shell (panel, title bars, launcher, cursors...) is drawn at the scale
 * of the densest screen. When that changes, everything is drawn again.
 */
static void output_update_draw_scale(struct qoo_server *server) {
	double scale = 1.0;
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (qoo_output_enabled(output) && output->wlr_output->scale > scale) {
			scale = output->wlr_output->scale;
		}
	}
	if (scale == qoo_draw_scale()) {
		return;
	}
	qoo_draw_set_scale(scale);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (qoo_settings_shown(cursor)) {
			/* (That may be where it was chosen, and they are asked whether it is right.) */
			cursor->launcher->area = (struct wlr_box){0}; // so it is drawn again, below
		} else {
			qoo_launcher_close(cursor);
		}
		qoo_cursor_redraw(cursor);
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		qoo_toplevel_redraw(toplevel);
	}
	qoo_notify_relayout(server, true);
}

static void server_new_output(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_output);
	struct wlr_output *wlr_output = data;

	if (wlr_output_is_headless(wlr_output)) {
		/* Screens without a monitor are numbered as they come: 1, 2, 3.
		 * (Not by wlroots, which also counts the outputs that desktops out
		 * of sight are drawn on, so that a screen's name, by which its
		 * settings are kept, would depend on what had gone on before.) */
		char name[32];
		if (server->adding_name) {
			snprintf(name, sizeof(name), "%s", server->adding_name);
		} else {
			do {
				snprintf(name, sizeof(name), "HEADLESS-%u", ++server->headless_count);
			} while (qoo_output_by_name(server, name));
		}
		wlr_output_set_name(wlr_output, name);
	}
	if (qoo_home_name(wlr_output->name)) {
		wlr_log(WLR_ERROR, "Ignoring reserved output name %s", wlr_output->name);
		return;
	}
	wlr_output_init_render(wlr_output, server->allocator, server->renderer);
	/* Every cursor is drawn into the picture, not on the screen's one
	 * hardware cursor plane: there are several of them, and a screen
	 * capture (a remote viewer, a screenshot) has to show them all. A cursor
	 * on the plane would be left out of the picture and handed to each
	 * viewer as its own pointer instead. (There is one exception, and it sees
	 * to that: hwcursor.c.) */
	wlr_output_lock_software_cursors(wlr_output, true);

	struct wlr_output_state state;
	wlr_output_state_init(&state);
	wlr_output_state_set_enabled(&state, true);
	struct wlr_output_mode *mode = wlr_output_preferred_mode(wlr_output);
	if (mode != NULL) {
		wlr_output_state_set_mode(&state, mode);
	} else if (wlr_output_is_headless(wlr_output) && !server->adding_virtual) {
		int width = 1920, height = 1080;
		const char *size = getenv("QOO_HEADLESS_SIZE");
		if (size) {
			sscanf(size, "%dx%d", &width, &height);
		}
		wlr_output_state_set_custom_mode(&state, width, height, 60000);
	}
	wlr_output_commit_state(wlr_output, &state);
	wlr_output_state_finish(&state);

	struct qoo_output *output = calloc(1, sizeof(*output));
	output->wlr_output = wlr_output;
	output->server = server;
	output->given = qoo_given_create(wlr_output);
	qoo_hw_init(output);
	output->serial = ++server->outputs_made;
	output->last_local = qoo_now_msec();
	output->any_size = qoo_screen_is_window(wlr_output);
	wlr_output->data = output;
	qoo_desktop_output_init(output);
	output->again = wl_event_loop_add_timer(server->loop, output_again, output);
	output->frame.notify = output_frame;
	wl_signal_add(&wlr_output->events.frame, &output->frame);
	output->present.notify = output_present;
	wl_signal_add(&wlr_output->events.present, &output->present);
	output->commit.notify = output_commit;
	wl_signal_add(&wlr_output->events.commit, &output->commit);
	output->request_state.notify = output_request_state;
	wl_signal_add(&wlr_output->events.request_state, &output->request_state);
	output->destroy.notify = output_destroy;
	wl_signal_add(&wlr_output->events.destroy, &output->destroy);
	wl_list_insert(&server->outputs, &output->link);

	output_place(output, false, 0, 0);
	qoo_screen_added(output);
	qoo_desktop_output_added(output);
}

static void server_layout_change(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, layout_change);
	struct wlr_box box;
	wlr_output_layout_get_box(server->output_layout, NULL, &box);
	struct qoo_output *moved;
	wl_list_for_each(moved, &server->outputs, link) {
		qoo_anim_output_gone(moved); // (what is moving is for the screens as they were)
	}
	qoo_picks_drop(server, NULL);
	wlr_scene_node_set_position(&server->bg_rect->node, box.x, box.y);
	wlr_scene_rect_set_size(server->bg_rect, box.width, box.height);
	output_update_draw_scale(server);
	qoo_wallpaper_update(server);
	qoo_panel_layout(server);
	qoo_desktop_layout_changed(server); // windows stay with their screens
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		wlr_output_layout_get_box(server->output_layout, output->wlr_output,
			&output->usable);
		if (output->usable.height > server->panel_height) {
			output->usable.y += server->panel_height;
			output->usable.height -= server->panel_height;
		}
		qoo_layer_arrange(output); // narrows it further if bars reserve space
		qoo_plane_touch(output);
	}
	qoo_toplevel_reflow(server);
	qoo_notify_relayout(server, false);
	qoo_lock_layout(server);
	output_manager_publish(server);
	qoo_devices_map(server);
	/* No cursor is left behind on a part of the desktop that is gone. */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->fence && cursor->fence->home) continue;
		cursor->by_hand = 0; // (the screens may be elsewhere now, under the same mouse)
		wlr_cursor_warp_closest(cursor->wlr_cursor, NULL, cursor->wlr_cursor->x,
			cursor->wlr_cursor->y);
		qoo_launcher_refit(cursor);
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	qoo_visits_layout(server);
	qoo_views_sync(server); // (desktops out of sight are as big as their screens)
	qoo_arrange_changed(server, NULL); // (nothing need have moved for that)
}

/* The part of the screen under (lx, ly) that windows may use: all of it
 * except the panel. In layout coordinates. */
void qoo_output_usable_box(struct qoo_server *server, double lx, double ly,
		struct wlr_box *box) {
	struct wlr_output *output =
		wlr_output_layout_output_at(server->output_layout, lx, ly);
	if (!output) {
		/* Off every screen (a window dragged partly out): use the nearest. */
		double cx, cy;
		wlr_output_layout_closest_point(server->output_layout, NULL, lx, ly,
			&cx, &cy);
		output = wlr_output_layout_output_at(server->output_layout, cx, cy);
	}
	struct qoo_output *qoo_output = output ? output->data : NULL;
	if (qoo_output && qoo_output->usable.width > 0) {
		*box = qoo_output->usable;
		return;
	}
	wlr_output_layout_get_box(server->output_layout, output, box);
	if (box->height > server->panel_height) {
		box->y += server->panel_height;
		box->height -= server->panel_height;
	}
}

void qoo_output_init(struct qoo_server *server) {
	wl_list_init(&server->outputs);
	wl_list_init(&server->homes);
	wl_list_init(&server->screens_were);
	server->output_layout = wlr_output_layout_create(server->display);
	server->new_output.notify = server_new_output;
	wl_signal_add(&server->backend->events.new_output, &server->new_output);

	server->scene = wlr_scene_create();
	server->scene_layout =
		wlr_scene_attach_output_layout(server->scene, server->output_layout);
	struct wlr_scene_tree *root = &server->scene->tree;
	server->layer_bg = wlr_scene_tree_create(root);
	server->layer_shell_tree[ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND] =
		wlr_scene_tree_create(root);
	server->layer_shell_tree[ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM] =
		wlr_scene_tree_create(root);
	server->layer_plane = wlr_scene_tree_create(root);
	server->layer_windows = wlr_scene_tree_create(root);
	server->layer_map = wlr_scene_tree_create(root);
	server->layer_stage = wlr_scene_tree_create(root);
	server->layer_shell_tree[ZWLR_LAYER_SHELL_V1_LAYER_TOP] =
		wlr_scene_tree_create(root);
	server->layer_panel = wlr_scene_tree_create(root);
	server->layer_popups = wlr_scene_tree_create(root);
	server->layer_visit = wlr_scene_tree_create(root);
	server->layer_toasts = wlr_scene_tree_create(root);
	server->layer_shell_tree[ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY] =
		wlr_scene_tree_create(root);
	server->layer_drags = wlr_scene_tree_create(root);
	server->layer_lock = wlr_scene_tree_create(root);
	server->layer_overlay = wlr_scene_tree_create(root);
	qoo_view_init(server);

	const float bg[4] = {0.11f, 0.12f, 0.15f, 1.0f};
	server->bg_rect = wlr_scene_rect_create(server->layer_bg, 0, 0, bg);

	qoo_panel_init(server);

	server->output_mgr = wlr_output_manager_v1_create(server->display);
	server->output_mgr_apply.notify = server_output_mgr_apply;
	wl_signal_add(&server->output_mgr->events.apply, &server->output_mgr_apply);
	server->output_mgr_test.notify = server_output_mgr_test;
	wl_signal_add(&server->output_mgr->events.test, &server->output_mgr_test);

	server->layout_change.notify = server_layout_change;
	wl_signal_add(&server->output_layout->events.change, &server->layout_change);
}
