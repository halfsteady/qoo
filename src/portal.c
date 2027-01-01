/*
 * Apps that ask for the screen.
 *
 * An app that wants a picture of the screen, or a colour from it, or to share it (a call
 * in a browser), asks the desktop: through xdg-desktop-portal, which is the same for
 * every desktop, and has somebody to ask on each of them (qoo-portals.conf says whom).
 * For pictures and colours that is qoo itself, here. For sharing it is the program that
 * does this for desktops like this one (xdg-desktop-portal-wlr), and that asks which
 * screen it is to be with "qooctl ask-share".
 *
 * No app gets any of it by itself. Whoever is at the desk is asked, sees what for, and
 * chooses the part or the screen themselves (pick.c). An agent cannot answer for them,
 * and has its own pictures, with no more in those than it may see (see "shot").
 */
#include <stdlib.h>
#include <string.h>
#ifdef HAVE_SDBUS
#include <glib.h>
#include <systemd/sd-bus.h>
#endif

#include "shell.h"

#define ASK_MS 60000

/* One question at a time: an app that goes on asking does not fill the screen. */
static struct {
	uint32_t note;            // the question that is up, or 0
	struct qoo_picked *picked; // who hears of it
	bool share;
} asked;

/* What an app wants, asked of whoever is at the desk. `name`: what it is called, if that
 * is known. `picked` hears what came of it. */
void qoo_screen_ask(struct qoo_server *server, const char *name, bool share,
		struct qoo_picked *picked) {
	if (asked.note || server->locked) {
		qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "somebody is being asked already");
		return;
	}
	char title[160];
	snprintf(title, sizeof(title), share ? "%.100s wants to see your screen" :
		"%.100s wants a picture of your screen", name && *name ? name : "An app");
	asked.share = share;
	asked.picked = picked;
	picked->app = true;
	asked.note = qoo_notify_ask(server, NULL, share ? "Don’t share" : "Refuse",
		share ? "Share" : "Choose…", title, share ?
		"It sees all that is on it from then on, until sharing is stopped in the app." :
		"You choose which part of it. The app gets that and no more.", ASK_MS);
	if (!asked.note) {
		asked.picked = NULL;
		qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "nobody can be asked");
	}
}

/* They have said what they want with that question. */
void qoo_screen_answer(struct qoo_cursor *by, uint32_t note, bool allow) {
	if (!note || note != asked.note) {
		return;
	}
	struct qoo_picked *picked = asked.picked;
	bool share = asked.share;
	asked.note = 0;
	asked.picked = NULL;
	if (!allow) {
		qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "refused");
		return;
	}
	struct qoo_output *output, *only = NULL;
	int count = 0;
	wl_list_for_each(output, &by->server->outputs, link) {
		if (qoo_output_enabled(output) && !wlr_box_empty(&output->box)) {
			only = output;
			count++;
		}
	}
	if (share && count == 1) {
		snprintf(picked->screen, sizeof(picked->screen), "%s", only->wlr_output->name);
		qoo_picked_answer(picked, QOO_PICK_DONE, NULL, NULL);
	} else {
		qoo_pick_start(by, share ? QOO_PICK_SCREEN : QOO_PICK_PICTURE, picked);
	}
}

/* The question has gone, answered or not. */
void qoo_screen_closed(struct qoo_server *server, uint32_t note) {
	if (note && note == asked.note) {
		struct qoo_picked *picked = asked.picked;
		asked.note = 0;
		asked.picked = NULL;
		qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "nobody said yes");
	}
}

/* And so has whoever asked. */
void qoo_screen_ask_gone(struct qoo_picked *picked) {
	if (asked.note && asked.picked == picked) {
		qoo_notify_dismiss(picked->server, asked.note);
	}
}

/* ---- on the bus ------------------------------------------------------------ */

#ifdef HAVE_SDBUS

#define DOOR "/org/freedesktop/portal/desktop"
#define NAME "org.freedesktop.impl.portal.desktop.qoo"
enum { SAID_YES, SAID_NO, SAID_NOTHING }; // (as the portal has them)

struct request {
	struct wl_list link;
	sd_bus_message *call; // to be answered
	sd_bus_slot *slot;    // where the portal can take it back
	struct qoo_picked *picked;
	bool color;
};

static struct wl_list requests;
static struct qoo_server *serves;

static void request_free(struct request *request) {
	wl_list_remove(&request->link);
	sd_bus_slot_unref(request->slot);
	sd_bus_message_unref(request->call);
	free(request);
}

static int reply(sd_bus_message *call, uint32_t said, const char *key, const char *type,
		const char *uri, const double *color) {
	sd_bus_message *m = NULL;
	int r = sd_bus_message_new_method_return(call, &m);
	if (r >= 0) r = sd_bus_message_append(m, "u", said);
	if (r >= 0) r = sd_bus_message_open_container(m, 'a', "{sv}");
	if (r >= 0 && key) {
		r = sd_bus_message_open_container(m, 'e', "sv");
		if (r >= 0) r = sd_bus_message_append(m, "s", key);
		if (r >= 0) r = sd_bus_message_open_container(m, 'v', type);
		if (r >= 0) r = uri ? sd_bus_message_append(m, type, uri) :
			sd_bus_message_append(m, type, color[0], color[1], color[2]);
		if (r >= 0) r = sd_bus_message_close_container(m);
		if (r >= 0) r = sd_bus_message_close_container(m);
	}
	if (r >= 0) r = sd_bus_message_close_container(m);
	if (r >= 0) r = sd_bus_send(NULL, m, NULL);
	if (r >= 0) qoo_notify_bus_sent(serves, sd_bus_message_get_bus(call));
	sd_bus_message_unref(m);
	return r;
}

static void request_done(struct qoo_picked *picked) {
	struct request *request = picked->data;
	char *uri = picked->path ? g_filename_to_uri(picked->path, NULL, NULL) : NULL;
	bool yes = picked->state == QOO_PICK_DONE;
	if (yes && request->color) {
		const double rgb[3] = {((picked->color >> 16) & 255) / 255.0,
			((picked->color >> 8) & 255) / 255.0, (picked->color & 255) / 255.0};
		reply(request->call, SAID_YES, "color", "(ddd)", NULL, rgb);
	} else if (yes && uri) {
		reply(request->call, SAID_YES, "uri", "s", uri, NULL);
	} else {
		reply(request->call, yes ? SAID_NOTHING : SAID_NO, NULL, NULL, NULL, NULL);
	}
	g_free(uri);
	request_free(request);
	qoo_picked_drop(picked);
}

static int request_close(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct request *request = data;
	int r = sd_bus_reply_method_return(m, "");
	struct qoo_picked *picked = request->picked;
	picked->done = NULL; // (nobody is left to hear of it)
	reply(request->call, SAID_NO, NULL, NULL, NULL, NULL);
	request_free(request);
	qoo_picked_drop(picked);
	return r;
}

static const sd_bus_vtable request_vtable[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_METHOD("Close", "", "", request_close, SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_VTABLE_END,
};

/* What the app is called: by the window that it asks from, or as the portal knows it. */
static const char *name_of(const char *app_id, const char *window) {
	struct qoo_toplevel *toplevel = !strncmp(window, "wayland:", 8) ?
		qoo_toplevel_by_handle(serves, window + 8) : NULL;
	const char *id = toplevel ? toplevel->xdg_toplevel->app_id : app_id;
	const char *name = id && *id ? qoo_app_name_for_id(serves, id) : NULL;
	return name ? name : toplevel ? qoo_toplevel_title(toplevel) : id;
}

static int ask(sd_bus_message *m, bool color) {
	const char *handle, *app_id, *window;
	int r = sd_bus_message_read(m, "oss", &handle, &app_id, &window);
	if (r < 0) {
		return r;
	}
	struct request *request = calloc(1, sizeof(*request));
	struct qoo_picked *picked = request ? qoo_picked_create(serves, request_done, request) : NULL;
	if (!picked) {
		free(request);
		return reply(m, SAID_NOTHING, NULL, NULL, NULL, NULL);
	}
	request->call = sd_bus_message_ref(m);
	request->picked = picked;
	request->color = color;
	wl_list_insert(&requests, &request->link);
	sd_bus_add_object_vtable(sd_bus_message_get_bus(m), &request->slot, handle,
		"org.freedesktop.impl.portal.Request", request_vtable, request);
	if (color) {
		/* (Their click on one point is the answer: there is no question before it.) */
		struct qoo_cursor *by = qoo_at_the_desk(serves);
		picked->app = true;
		if (by) {
			qoo_pick_start(by, QOO_PICK_COLOR, picked);
		} else {
			qoo_picked_answer(picked, QOO_PICK_NOT, NULL, "nobody is there");
		}
	} else {
		qoo_screen_ask(serves, name_of(app_id, window), false, picked);
	}
	return 1;
}

static int method_screenshot(sd_bus_message *m, void *data, sd_bus_error *e) {
	return ask(m, false);
}

static int method_color(sd_bus_message *m, void *data, sd_bus_error *e) {
	return ask(m, true);
}

/* The first version: with that the portal leaves it to qoo to ask, each time. */
static int property_version(sd_bus *bus, const char *path, const char *interface,
		const char *property, sd_bus_message *m, void *data, sd_bus_error *e) {
	return sd_bus_message_append(m, "u", 1);
}

static const sd_bus_vtable screenshot_vtable[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_METHOD("Screenshot", "ossa{sv}", "ua{sv}", method_screenshot,
		SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("PickColor", "ossa{sv}", "ua{sv}", method_color,
		SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_PROPERTY("version", "u", property_version, 0, SD_BUS_VTABLE_PROPERTY_CONST),
	SD_BUS_VTABLE_END,
};

void qoo_portal_open(struct qoo_server *server, struct sd_bus *bus) {
	serves = server;
	wl_list_init(&requests);
	int r = sd_bus_add_object_vtable(bus, NULL, DOOR,
		"org.freedesktop.impl.portal.Screenshot", screenshot_vtable, NULL);
	if (r >= 0) {
		r = sd_bus_request_name(bus, NAME, 0);
	}
	if (r < 0) {
		wlr_log(WLR_INFO, "apps cannot ask for pictures here (%s)", strerror(-r));
	}
}

/* The bus has gone, and whoever asked over it. */
void qoo_portal_close(void) {
	struct request *request, *next;
	if (!serves) {
		return;
	}
	wl_list_for_each_safe(request, next, &requests, link) {
		struct qoo_picked *picked = request->picked;
		picked->done = NULL;
		request_free(request);
		qoo_picked_drop(picked);
	}
	serves = NULL;
}
#endif
