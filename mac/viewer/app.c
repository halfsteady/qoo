/* The Mac's apps, and for each that runs a connection to the compositor. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "cursor-shape-v1-client.h"
#include "single-pixel-buffer-v1-client.h"
#include "viewer.h"
#include "viewporter-client.h"
#include "xdg-activation-v1-client.h"
#include "xdg-shell-client.h"

#define TOKEN_MS 1000 // for an app that runs to open the window it was asked for

struct app *app_by_id(struct viewer *viewer, uint32_t id) {
	struct app *app;
	wl_list_for_each(app, &viewer->apps, link) {
		if (app->id == id) {
			return app;
		}
	}
	return NULL;
}

struct app *app_know(struct viewer *viewer, uint32_t id) {
	struct app *app = app_by_id(viewer, id);
	if (!app && (app = calloc(1, sizeof(*app)))) {
		app->viewer = viewer;
		app->id = id;
		wl_list_insert(viewer->apps.prev, &app->link);
	}
	return app;
}

void app_destroy(struct app *app) {
	struct instance *instance, *next;
	wl_list_for_each_safe(instance, next, &app->viewer->instances, link) {
		if (instance->app == app) {
			instance_destroy(instance);
		}
	}
	wl_list_remove(&app->link);
	if (app->token_timer) {
		wl_event_source_remove(app->token_timer);
	}
	free(app->token);
	free(app->icon);
	free(app->bundle);
	free(app->name);
	free(app);
}

static bool same(const char *one, const char *other) {
	return one && other && !strcasecmp(one, other);
}

/* ---- which apps ------------------------------------------------------------------ */

/* A bundle id means that one, whatever the names of others. */
struct app *app_find(struct viewer *viewer, const char *name, bool *unclear) {
	struct app *app, *found = NULL;
	*unclear = false;
	wl_list_for_each(app, &viewer->apps, link) {
		if (same(app->bundle, name)) {
			*unclear = false;
			return app;
		}
		if (same(app->name, name)) {
			*unclear = found;
			found = found ? found : app;
		}
	}
	return *unclear ? NULL : found;
}

void app_listed_late(struct app *app) {
	struct viewer *viewer = app->viewer;
	for (int i = 0; i < viewer->wanted_count; i++) {
		struct wanted *wanted = &viewer->wanted[i];
		if (!wanted->bundle && !wanted->unclear &&
				app_find(viewer, wanted->name, &wanted->unclear) == app) {
			wanted->bundle = strdup(app->bundle);
		}
		/* (Not started: it is long since somebody asked, and it may have been
		 * quit, or updated.) */
		if (same(app->bundle, wanted->bundle)) {
			app_ask_for(app, false, NULL);
		}
	}
}

bool app_asked_for(struct viewer *viewer, uint32_t id) {
	struct app *app = app_by_id(viewer, id);
	return !viewer->quiet && (viewer->all || !app || app->shown);
}

static int by_name(const void *a, const void *b) {
	const struct app *one = *(struct app *const *)a, *other = *(struct app *const *)b;
	int order = strcasecmp(one->name, other->name);
	return order ? order : strcmp(one->bundle, other->bundle);
}

void apps_print(struct viewer *viewer, FILE *to) {
	size_t count = 0, i;
	struct app **apps = calloc((size_t)wl_list_length(&viewer->apps) + 1, sizeof(*apps)), *app;
	if (!apps) {
		return;
	}
	wl_list_for_each(app, &viewer->apps, link) {
		apps[count++] = app;
	}
	qsort(apps, count, sizeof(*apps), by_name);
	for (i = 0; i < count; i++) {
		put_words(to, apps[i]->name, strlen(apps[i]->name));
		fputc('\t', to);
		put_words(to, apps[i]->bundle, strlen(apps[i]->bundle));
		fputs(apps[i]->running ? "\trunning\n" : "\t-\n", to);
	}
	free(apps);
}

void app_icon(struct app *app, struct wire_in body) {
	size_t size = (size_t)(body.end - body.at);
	uint8_t *icon = size > 0 ? malloc(size) : NULL;
	free(app->icon);
	app->icon = icon;
	app->icon_size = icon ? size : 0;
	if (icon) {
		memcpy(icon, body.at, size);
	}
}

/* ---- whose window it is --------------------------------------------------------- */

/* qoo gives a program it starts a token that says for which cursor. The window
 * that comes of it says the token, and is that cursor's, although it is an app
 * and a qoo-mac that somebody else started long ago. */
static void token_used(struct app *app, struct window *window) {
	struct instance *instance = window->instance;
	if (instance->activation) {
		xdg_activation_v1_activate(instance->activation, app->token, window->surface);
	}
	free(app->token);
	app->token = NULL;
	wl_event_source_timer_update(app->token_timer, 0);
}

void app_window_opens(struct app *app, struct window *window) {
	if (app->token && window->toplevel) {
		token_used(app, window);
	}
}

/* No window opened, so what was meant is one that is there. */
static int token_waits(void *data) {
	struct app *app = data;
	struct instance *instance;
	wl_list_for_each(instance, &app->viewer->instances, link) {
		struct window *window;
		wl_list_for_each(window, &instance->windows, link) {
			if (instance->app == app && window->toplevel && app->token) {
				token_used(app, window);
			}
		}
	}
	return 0; // (or there is none yet, and it is still starting)
}

void app_ask_for(struct app *app, bool start, const char *token) {
	struct link *link = app->viewer->link;
	if (!link || (app->shown && !start)) {
		return;
	}
	if (token && token[0]) {
		if (!app->token_timer) {
			app->token_timer = wl_event_loop_add_timer(app->viewer->loop, token_waits, app);
		}
		free(app->token);
		app->token = strdup(token);
		wl_event_source_timer_update(app->token_timer, TOKEN_MS);
	}
	app->shown = true;
	struct wire_out *out = link_begin(link, start ? WIRE_V_OPEN : WIRE_V_SHOW, app->id);
	if (!start) {
		wire_put_u8(out, 1);
	}
	link_send(link);
}

/* ---- one that runs --------------------------------------------------------------- */

struct instance *instance_by_id(struct viewer *viewer, uint32_t id) {
	struct instance *instance;
	wl_list_for_each(instance, &viewer->instances, link) {
		if (instance->id == id) {
			return instance;
		}
	}
	return NULL;
}

struct instance *instance_know(struct app *app, uint32_t id) {
	struct instance *instance = instance_by_id(app->viewer, id);
	if (!instance && (instance = calloc(1, sizeof(*instance)))) {
		instance->viewer = app->viewer;
		instance->id = id;
		instance->app = app;
		instance->shape = WP_CURSOR_SHAPE_DEVICE_V1_SHAPE_DEFAULT;
		wl_list_init(&instance->windows);
		wl_list_insert(app->viewer->instances.prev, &instance->link);
	}
	return instance;
}

static void wm_ping(void *data, struct xdg_wm_base *wm, uint32_t serial) {
	xdg_wm_base_pong(wm, serial);
}

static const struct xdg_wm_base_listener wm_listener = { .ping = wm_ping };

static void registry_global(void *data, struct wl_registry *registry,
		uint32_t name, const char *interface, uint32_t version) {
	struct instance *instance = data;
	struct {
		const struct wl_interface *interface;
		uint32_t version;
		void **to;
	} wanted[] = {
		{ &wl_compositor_interface, 4, (void **)&instance->compositor },
		{ &wl_subcompositor_interface, 1, (void **)&instance->subcompositor },
		{ &wl_shm_interface, 1, (void **)&instance->shm },
		{ &wl_seat_interface, 8, (void **)&instance->seat },
		{ &wp_viewporter_interface, 1, (void **)&instance->viewporter },
		{ &wp_single_pixel_buffer_manager_v1_interface, 1, (void **)&instance->pixels },
		{ &wp_cursor_shape_manager_v1_interface, 1, (void **)&instance->shapes },
		{ &xdg_wm_base_interface, 3, (void **)&instance->wm },
		{ &xdg_activation_v1_interface, 1, (void **)&instance->activation },
	};
	for (size_t i = 0; i < sizeof(wanted) / sizeof(wanted[0]); i++) {
		if (!*wanted[i].to && !strcmp(interface, wanted[i].interface->name)) {
			*wanted[i].to = wl_registry_bind(registry, name, wanted[i].interface,
				version < wanted[i].version ? version : wanted[i].version);
		}
	}
}

static void registry_gone(void *data, struct wl_registry *registry, uint32_t name) {
	// (nothing we use goes away while the compositor is there)
}

static const struct wl_registry_listener registry_listener = {
	.global = registry_global,
	.global_remove = registry_gone,
};

static int instance_readable(int fd, uint32_t mask, void *data) {
	struct instance *instance = data;
	/* (Room to write is for instance_tend; reading then would wait.) */
	if ((mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR)) || (mask & WL_EVENT_READABLE &&
			wl_display_dispatch(instance->display) < 0)) {
		instance->failed = true;
	}
	return 0;
}

static void instance_disconnect(struct instance *instance) {
	struct window *window, *next;
	wl_list_for_each_safe(window, next, &instance->windows, link) {
		window_destroy(window);
	}
	input_destroy(instance->input);
	instance->input = NULL;
	if (instance->source) {
		wl_event_source_remove(instance->source);
		instance->source = NULL;
	}
#define DROP(what, how) if (instance->what) { how(instance->what); instance->what = NULL; }
	DROP(seat, wl_seat_release)
	DROP(activation, xdg_activation_v1_destroy)
	DROP(shapes, wp_cursor_shape_manager_v1_destroy)
	DROP(pixels, wp_single_pixel_buffer_manager_v1_destroy)
	DROP(viewporter, wp_viewporter_destroy)
	DROP(wm, xdg_wm_base_destroy)
	DROP(shm, wl_shm_destroy)
	DROP(subcompositor, wl_subcompositor_destroy)
	DROP(compositor, wl_compositor_destroy)
	DROP(registry, wl_registry_destroy)
	DROP(display, wl_display_disconnect)
#undef DROP
	instance->failed = instance->behind = false;
}

bool instance_connect(struct instance *instance) {
	if (instance->display) {
		return !instance->failed;
	}
	instance->display = wl_display_connect(NULL);
	if (!instance->display) {
		fprintf(stderr, "qoo-mac: no compositor to show %s on: %s\n",
			instance->app->name ? instance->app->name : "a window", strerror(errno));
		return false;
	}
	instance->registry = wl_display_get_registry(instance->display);
	wl_registry_add_listener(instance->registry, &registry_listener, instance);
	if (wl_display_roundtrip(instance->display) < 0 || !instance->compositor ||
			!instance->subcompositor || !instance->shm || !instance->viewporter ||
			!instance->pixels || !instance->wm || !instance->seat) {
		fprintf(stderr, "qoo-mac: the compositor lacks something we need\n");
		instance_disconnect(instance);
		return false;
	}
	xdg_wm_base_add_listener(instance->wm, &wm_listener, instance);
	instance->input = input_create(instance);
	instance->source = wl_event_loop_add_fd(instance->viewer->loop,
		wl_display_get_fd(instance->display), WL_EVENT_READABLE, instance_readable, instance);
	return true;
}

void instance_tend(struct instance *instance) {
	if (!instance->display) {
		if (!instance->app->running) {
			instance_destroy(instance);
		}
		return;
	}
	bool behind = false;
	if (wl_display_dispatch_pending(instance->display) < 0) {
		instance->failed = true;
	} else if (wl_display_flush(instance->display) < 0) {
		behind = errno == EAGAIN;
		instance->failed = !behind;
	}
	if (behind != instance->behind) {
		instance->behind = behind;
		wl_event_source_fd_update(instance->source,
			WL_EVENT_READABLE | (behind ? WL_EVENT_WRITABLE : 0));
	}
	if (instance->failed) {
		fprintf(stderr, "qoo-mac: lost the compositor (%s)\n",
			instance->app->name ? instance->app->name : "?");
		instance->viewer->status = 1;
		instance->viewer->done = true; // it has gone for all of them
	} else if (wl_list_empty(&instance->windows)) {
		instance_disconnect(instance);
	}
}

void instance_destroy(struct instance *instance) {
	instance_disconnect(instance);
	wl_list_remove(&instance->link);
	free(instance);
}
