#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <wlr/backend/headless.h>

#include "qoo.h"

static void output_frame(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, frame);
	struct wlr_scene_output *scene_output = wlr_scene_get_scene_output(
		output->server->scene, output->wlr_output);
	wlr_scene_output_commit(scene_output, NULL);

	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	wlr_scene_output_send_frame_done(scene_output, &now);
}

static void output_request_state(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, request_state);
	const struct wlr_output_event_request_state *event = data;
	wlr_output_commit_state(output->wlr_output, event->state);
}

static void output_destroy(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, destroy);
	qoo_panel_output_destroy(output);
	wl_list_remove(&output->frame.link);
	wl_list_remove(&output->request_state.link);
	wl_list_remove(&output->destroy.link);
	wl_list_remove(&output->link);
	free(output);
}

static void server_new_output(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, new_output);
	struct wlr_output *wlr_output = data;

	wlr_output_init_render(wlr_output, server->allocator, server->renderer);

	struct wlr_output_state state;
	wlr_output_state_init(&state);
	wlr_output_state_set_enabled(&state, true);
	struct wlr_output_mode *mode = wlr_output_preferred_mode(wlr_output);
	if (mode != NULL) {
		wlr_output_state_set_mode(&state, mode);
	} else if (wlr_output_is_headless(wlr_output)) {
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
	output->frame.notify = output_frame;
	wl_signal_add(&wlr_output->events.frame, &output->frame);
	output->request_state.notify = output_request_state;
	wl_signal_add(&wlr_output->events.request_state, &output->request_state);
	output->destroy.notify = output_destroy;
	wl_signal_add(&wlr_output->events.destroy, &output->destroy);
	wl_list_insert(&server->outputs, &output->link);

	struct wlr_output_layout_output *l_output =
		wlr_output_layout_add_auto(server->output_layout, wlr_output);
	struct wlr_scene_output *scene_output =
		wlr_scene_output_create(server->scene, wlr_output);
	wlr_scene_output_layout_add_output(server->scene_layout, l_output,
		scene_output);
}

static void server_layout_change(struct wl_listener *listener, void *data) {
	struct qoo_server *server = wl_container_of(listener, server, layout_change);
	struct wlr_box box;
	wlr_output_layout_get_box(server->output_layout, NULL, &box);
	wlr_scene_node_set_position(&server->bg_rect->node, box.x, box.y);
	wlr_scene_rect_set_size(server->bg_rect, box.width, box.height);
	qoo_wallpaper_update(server);
	qoo_panel_layout(server);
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
	wlr_output_layout_get_box(server->output_layout, output, box);
	if (box->height > server->panel_height) {
		box->y += server->panel_height;
		box->height -= server->panel_height;
	}
}

void qoo_output_init(struct qoo_server *server) {
	wl_list_init(&server->outputs);
	server->output_layout = wlr_output_layout_create(server->display);
	server->new_output.notify = server_new_output;
	wl_signal_add(&server->backend->events.new_output, &server->new_output);

	server->scene = wlr_scene_create();
	server->scene_layout =
		wlr_scene_attach_output_layout(server->scene, server->output_layout);
	server->layer_bg = wlr_scene_tree_create(&server->scene->tree);
	server->layer_windows = wlr_scene_tree_create(&server->scene->tree);
	server->layer_panel = wlr_scene_tree_create(&server->scene->tree);
	server->layer_popups = wlr_scene_tree_create(&server->scene->tree);
	server->layer_overlay = wlr_scene_tree_create(&server->scene->tree);

	const float bg[4] = {0.11f, 0.12f, 0.15f, 1.0f};
	server->bg_rect = wlr_scene_rect_create(server->layer_bg, 0, 0, bg);

	qoo_panel_init(server);

	server->layout_change.notify = server_layout_change;
	wl_signal_add(&server->output_layout->events.change, &server->layout_change);
}
