/* A sleeping monitor is still part of the desktop. Only its scan-out stops. */
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <wlr/backend/drm.h>
#include <wlr/backend/headless.h>

#include "qoo.h"

bool qoo_output_enabled(struct qoo_output *output) {
	return output->sleeping || output->wlr_output->enabled;
}

int qoo_sleep_minutes(struct qoo_server *server) {
	const char *value = qoo_setting_get(server, "sleep_after");
	if (!value) return 0;
	if (!strcmp(value, "5")) return 5;
	if (!strcmp(value, "10")) return 10;
	if (!strcmp(value, "30")) return 30;
	return 0;
}

/* Build the whole picture, including anything covering it now (the lock,
 * for instance). A shot takes the buffer without committing it to the
 * monitor. On wake the mode and the new picture go out together. */
static bool picture(struct qoo_output *output, struct wlr_output_mode *mode,
		bool wake) {
	struct wlr_output *o = output->wlr_output;
	struct wlr_scene_output *scene =
		wlr_scene_get_scene_output(output->server->scene, o);
	if (!scene) {
		return false;
	}
	if (output->visit && !qoo_visit_ready(output->visit)) {
		if (!wake) {
			return false;
		}
		wlr_log(WLR_ERROR, "%s waking with the last picture of the visit", o->name);
	}
	struct wlr_output_state state;
	wlr_output_state_init(&state);
	wlr_output_state_set_enabled(&state, true);
	if (mode) {
		wlr_output_state_set_mode(&state, mode);
	}
	qoo_shades_follow(output->server);
	wlr_damage_ring_add_whole(&scene->damage_ring);
	bool ok = wlr_scene_output_build_state(scene, &state, NULL) && state.buffer;
	if (ok && wake) {
		ok = wlr_output_commit_state(o, &state);
	} else if (ok) {
		if (output->shown) {
			wlr_buffer_unlock(output->shown);
		}
		output->shown = wlr_buffer_lock(state.buffer);
	}
	wlr_output_state_finish(&state);
	return ok;
}

bool qoo_sleep_picture(struct qoo_output *output) {
	return picture(output, output->wlr_output->current_mode, false);
}

static bool active(struct qoo_server *server) {
	return !server->session || server->session->active;
}

static bool wake(struct qoo_output *output) {
	if (!output->sleeping) {
		return true;
	}
	if (!active(output->server) || output->going) {
		return false;
	}
	qoo_panel_flush(output->server);
	qoo_plane_tick(output);
	struct wlr_output *o = output->wlr_output;
	if (!picture(output, o->current_mode, true)) {
		struct wlr_output_mode *preferred = wlr_output_preferred_mode(o);
		if (!preferred || !picture(output, preferred, true)) {
			wlr_log(WLR_ERROR, "%s did not wake, will retry at next input", o->name);
			return false;
		}
	}
	output->sleeping = false;
	qoo_screen_woke(output);
	return true;
}

/* Return whether this input was for waking the monitors. */
bool qoo_sleep_input(struct qoo_server *server) {
	bool slept = false;
	uint32_t now = qoo_now_msec();
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		output->last_local = now;
		if (output->sleeping) {
			slept = true;
			wake(output);
		}
	}
	return slept;
}

bool qoo_sleep_hold(struct qoo_output *output, bool hold) {
	if (hold) {
		if (!qoo_output_enabled(output) || !wake(output)) {
			return false;
		}
		output->viewers++;
	} else if (output->viewers && !--output->viewers) {
		output->last_local = qoo_now_msec();
	}
	return true;
}

/* Own already paces the surfaces it mirrors. A program on the desktop
 * itself has no output to pace it while the monitor sleeps. Answer frame
 * requests there, without rendering a desktop that nobody has asked for. */
static void frame_done(struct wlr_scene_buffer *buffer, int x, int y, void *data) {
	if (!buffer->primary_output) {
		wlr_scene_buffer_send_frame_done(buffer, data);
	}
}

static bool working(struct qoo_output *output) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		struct qoo_grant *loan = qoo_lent(cursor);
		struct qoo_output *at = NULL;
		if (loan && !loan->paused && !loan->guest &&
				qoo_cursor_desktop(cursor, &at) == output->desktop && at == output) {
			return true;
		}
	}
	return false;
}

static int frame(void *data) {
	struct qoo_server *server = data;
	server->sleep_pending = false;
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (!output->sleeping || !working(output)) {
			continue;
		}
		struct wlr_scene_output *scene =
			wlr_scene_get_scene_output(server->scene, output->wlr_output);
		if (scene) {
			qoo_plane_tick(output);
			wlr_scene_output_for_each_buffer(scene, frame_done, &now);
			qoo_plane_frame_done(output, &now);
		}
	}
	return 0;
}

void qoo_sleep_schedule(struct qoo_output *output) {
	if (!output || !output->sleeping) {
		return;
	}
	struct qoo_server *server = output->server;
	if (server->sleep_frame && !server->sleep_pending && working(output)) {
		server->sleep_pending = true;
		wl_event_source_timer_update(server->sleep_frame, 16);
	}
}

static int check_idle(void *data) {
	struct qoo_server *server = data;
	unsigned delay = qoo_sleep_minutes(server) * 60000;
	if (!delay) {
		return 0;
	}
	if (server->test_sleep_ms) {
		delay = server->test_sleep_ms;
	}
	uint32_t now = qoo_now_msec();
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_output *o = output->wlr_output;
		bool monitor = wlr_output_is_drm(o) ||
			(server->test_sleep_ms && wlr_output_is_headless(o));
		if (!monitor || !active(server) || !o->enabled || output->viewers ||
				now - output->last_local < delay || qoo_idle_inhibited(server, output)) {
			continue;
		}
		qoo_anim_settle(server, output);
		struct wlr_output_state state;
		wlr_output_state_init(&state);
		wlr_output_state_set_enabled(&state, false);
		output->sleeping = true;
		qoo_handoff_soon(output->server);
		if (!wlr_output_commit_state(o, &state)) {
			output->sleeping = false;
			output->last_local = now;
			wlr_log(WLR_ERROR, "%s refused to sleep", o->name);
		} else {
			/* wlroots drops the swapchain on disable. A viewer can ask
			 * for buffer formats before making its pointer (which wakes
			 * us). Test a new swapchain now, without enabling scan-out. */
			if (output->shown) {
				wlr_buffer_unlock(output->shown);
				output->shown = NULL;
			}
			wlr_output_state_set_enabled(&state, true);
			wlr_output_configure_primary_swapchain(o, &state, &o->swapchain);
			qoo_sleep_schedule(output);
		}
		wlr_output_state_finish(&state);
	}
	wl_event_source_timer_update(server->sleep_timer, server->test_sleep_ms ? 40 : 1000);
	return 0;
}

void qoo_sleep_changed(struct qoo_server *server) {
	qoo_sleep_input(server);
	if (server->sleep_timer) {
		wl_event_source_timer_update(server->sleep_timer, qoo_sleep_minutes(server) ? 1 : 0);
	}
}

static void session_active(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, sleep_active);
	qoo_handoff_soon(server);
	if (active(server)) {
		qoo_sleep_input(server);
	}
}

void qoo_sleep_init(struct qoo_server *server) {
	const char *test = getenv("QOO_TEST_SLEEP_MS");
	if (!server->session && test && atoi(test) > 0) {
		server->test_sleep_ms = atoi(test);
	}
	if (server->session) {
		server->sleep_active.notify = session_active;
		wl_signal_add(&server->session->events.active, &server->sleep_active);
	}
	server->sleep_frame = wl_event_loop_add_timer(server->loop, frame, server);
	server->sleep_timer = wl_event_loop_add_timer(server->loop, check_idle, server);
	qoo_sleep_changed(server);
}

void qoo_sleep_finish(struct qoo_server *server) {
	if (server->sleep_frame) {
		wl_event_source_remove(server->sleep_frame);
		server->sleep_frame = NULL;
	}
	if (server->sleep_timer) {
		wl_event_source_remove(server->sleep_timer);
		server->sleep_timer = NULL;
	}
	if (server->session) {
		wl_list_remove(&server->sleep_active.link);
	}
	qoo_sleep_input(server);
}
