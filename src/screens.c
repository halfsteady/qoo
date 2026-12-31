/*
 * How a screen is while it is there, and again when it comes back; and the screen of a
 * virtual machine, which is as large as the window that shows it. The host says so to the
 * graphics card, and the kernel has another preferred mode then, and says that something has
 * changed. wlroots looks at what is plugged in when it hears that, and not at the modes of a
 * screen that was there already: so they are read here.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/backend/drm.h>
#include <wlr/backend/headless.h>
#include <wlr/backend/session.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include "qoo.h"

/* A window that is being pulled larger says so many times. The last one counts. */
#define SETTLE_MS 200
#define WORDS 200

/* ---- in words ------------------------------------------------------------- */

static const struct {
	const char *word;
	int args; // how many words follow it
} kinds[] = {{"mode", 1}, {"scale", 1}, {"transform", 1}, {"pos", 2}, {"on", 0}, {"off", 0}};
#define KINDS (sizeof(kinds) / sizeof(kinds[0]))

/* How it is now, as qoo_output_configure() takes it. */
static void words_now(struct qoo_output *output, char *line, size_t size) {
	struct wlr_output *o = output->wlr_output;
	if (!qoo_output_enabled(output)) {
		snprintf(line, size, "off");
		return;
	}
	char mode[48];
	if (output->fixed || !qoo_screen_asks(output, NULL, NULL, NULL)) {
		snprintf(mode, sizeof(mode), "%dx%d", o->width, o->height);
	} else {
		snprintf(mode, sizeof(mode), "auto");
	}
	if (output->hz > 0) {
		size_t n = strlen(mode);
		snprintf(mode + n, sizeof(mode) - n, "@%.3f", output->hz);
	}
	int n = snprintf(line, size, "mode %s scale %.4f transform %s", mode, o->scale,
		qoo_transform_name(o->transform));
	struct wlr_output_layout_output *at =
		wlr_output_layout_get(output->server->output_layout, o);
	if (at && !at->auto_configured && n > 0 && (size_t)n < size) {
		snprintf(line + n, size - (size_t)n, " pos %d %d", at->x, at->y);
	}
}

/* ---- what the screen itself asks for --------------------------------------- */

/* The size it would have if nobody had chosen one, and how often a second (in thousandths).
 * False: it has none, as one without a monitor. */
bool qoo_screen_asks(struct qoo_output *output, int *width, int *height, int *mhz) {
	int w = output->asks_w, h = output->asks_h, rate = output->asks_mhz;
	if (!w) {
		struct wlr_output_mode *mode = wlr_output_preferred_mode(output->wlr_output);
		if (!mode) {
			return false;
		}
		w = mode->width;
		h = mode->height;
		rate = mode->refresh;
	}
	if (width) *width = w;
	if (height) *height = h;
	if (mhz) *mhz = rate;
	return true;
}

/* (`look`: at what is plugged in, too, which can take a while with a real monitor.) */
static drmModeConnector *connector_of(struct wlr_output *o, int *fd, bool look) {
	if (!wlr_output_is_drm(o) || wlr_drm_backend_get_parent(o->backend)) {
		return NULL; // (or it is on a second graphics card, whose file this is not)
	}
	*fd = wlr_backend_get_drm_fd(o->backend);
	uint32_t id = wlr_drm_connector_get_id(o);
	return *fd < 0 ? NULL : look ? drmModeGetConnector(*fd, id) : drmModeGetConnectorCurrent(*fd, id);
}

/* Is that a window on somebody else's computer? Then it takes any size. */
bool qoo_screen_is_window(struct wlr_output *o) {
	int fd;
	drmModeConnector *connector = connector_of(o, &fd, false);
	if (!connector) {
		return false;
	}
	bool window = connector->connector_type == DRM_MODE_CONNECTOR_VIRTUAL;
	for (int i = 0; !window && i < connector->count_props; i++) { // (VirtualBox calls it VGA)
		drmModePropertyRes *prop = drmModeGetProperty(fd, connector->props[i]);
		window = prop && !strcmp(prop->name, "hotplug_mode_update") && connector->prop_values[i];
		drmModeFreeProperty(prop);
	}
	drmModeFreeConnector(connector);
	return window;
}

/* So does one that has no monitor. */
bool qoo_screen_any_size(struct qoo_output *output) {
	return output->any_size || wl_list_empty(&output->wlr_output->modes);
}

/* Read again what it asks for. True: that is something else. */
static bool ask_again(struct qoo_output *output) {
	int fd;
	drmModeConnector *connector = connector_of(output->wlr_output, &fd, true);
	const drmModeModeInfo *best = NULL;
	for (int i = 0; connector && i < connector->count_modes; i++) {
		if ((connector->modes[i].type & DRM_MODE_TYPE_PREFERRED) && !best) {
			best = &connector->modes[i];
		}
	}
	bool other = best && (best->hdisplay != output->asks_w || best->vdisplay != output->asks_h);
	if (best && best->htotal && best->vtotal) {
		output->asks_w = best->hdisplay;
		output->asks_h = best->vdisplay;
		output->asks_mhz = (int)lround(best->clock * 1e6 / best->htotal / best->vtotal);
	}
	drmModeFreeConnector(connector);
	return other;
}

/* When one screen gets larger, those that somebody has put to the right of it or below it
 * make room, or come closer. (The others are put in a row by themselves.) */
static void others_follow(struct qoo_output *output, const struct wlr_box *was) {
	struct wlr_output_layout *layout = output->server->output_layout;
	struct wlr_box now;
	wlr_output_layout_get_box(layout, output->wlr_output, &now);
	int dw = now.width - was->width, dh = now.height - was->height;
	if (wlr_box_empty(&now) || wlr_box_empty(was) || (!dw && !dh)) {
		return;
	}
	struct qoo_output *other;
	wl_list_for_each(other, &output->server->outputs, link) {
		struct wlr_output_layout_output *at = wlr_output_layout_get(layout, other->wlr_output);
		if (other == output || !at || at->auto_configured) {
			continue;
		}
		int x = at->x + (at->x >= was->x + was->width ? dw : 0);
		int y = at->y + (at->y >= was->y + was->height ? dh : 0);
		if (x != at->x || y != at->y) {
			wlr_output_layout_add(layout, other->wlr_output, x, y);
		}
	}
}

/* The pointers of people stay where they were on the glass, which is where their hands are:
 * twice as large, the same place is at half as many points. */
#define HANDS 32
struct hands {
	uint32_t serial[HANDS];
	double x[HANDS], y[HANDS]; // from 0 to 1
	int n;
};

static void hands_note(struct qoo_output *output, const struct wlr_box *box, struct hands *hands) {
	struct qoo_cursor *cursor;
	hands->n = 0;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		double x = cursor->wlr_cursor->x, y = cursor->wlr_cursor->y;
		if (hands->n < HANDS && !cursor->own && !cursor->guest && !qoo_lent(cursor) &&
				wlr_box_contains_point(box, x, y)) {
			hands->serial[hands->n] = cursor->serial;
			hands->x[hands->n] = (x - box->x) / box->width;
			hands->y[hands->n++] = (y - box->y) / box->height;
		}
	}
}

static void hands_stay(struct qoo_output *output, const struct hands *hands) {
	struct wlr_box box;
	wlr_output_layout_get_box(output->server->output_layout, output->wlr_output, &box);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		for (int i = 0; i < hands->n && !wlr_box_empty(&box); i++) {
			if (hands->serial[i] == cursor->serial) {
				wlr_cursor_warp_closest(cursor->wlr_cursor, NULL,
					box.x + hands->x[i] * box.width, box.y + hands->y[i] * box.height);
				qoo_cursor_update_pointer(cursor, qoo_now_msec());
			}
		}
	}
}

static const char *change(struct qoo_output *output, const char *words) {
	struct wlr_box was, now;
	struct hands hands;
	struct wlr_output_layout *layout = output->server->output_layout;
	wlr_output_layout_get_box(layout, output->wlr_output, &was);
	hands_note(output, &was, &hands);
	const char *error = qoo_output_configure(output, words);
	if (!error) {
		others_follow(output, &was);
		wlr_output_layout_get_box(layout, output->wlr_output, &now);
		if (now.width != was.width || now.height != was.height) {
			hands_stay(output, &hands);
		}
	}
	return error;
}

/* The window that shows this machine has another size: so has its screen, unless somebody has
 * chosen one. */
static int follow(void *data) {
	struct qoo_output *output = data;
	bool other = ask_again(output);
	if (!other && !output->behind) {
		return 0;
	}
	if (output->fixed || !output->wlr_output->enabled || output->sleeping) {
		output->behind = !output->fixed; // (when it is on again)
		return 0;
	}
	output->behind = false;
	struct wlr_output *o = output->wlr_output;
	if (o->width == output->asks_w && o->height == output->asks_h) {
		return 0;
	}
	char words[32] = "mode auto";
	if (output->hz > 0) {
		snprintf(words, sizeof(words), "mode auto@%.3f", output->hz);
	}
	const char *error = change(output, words);
	wlr_log(error ? WLR_ERROR : WLR_INFO, "%s: its window is %dx%d now%s%s", o->name,
		output->asks_w, output->asks_h, error ? ": " : "", error ? error : "");
	return 0;
}

static void card_changed(struct wl_listener *listener, void *data) {
	struct qoo_output *output = wl_container_of(listener, output, card_change);
	const struct wlr_device_change_event *event = data;
	if (event->type == WLR_DEVICE_HOTPLUG) {
		wl_event_source_timer_update(output->follow, SETTLE_MS);
	}
}

/* It is on again: whatever its window has done in the meantime counts now. */
void qoo_screen_woke(struct qoo_output *output) {
	if (output->behind && output->follow) {
		wl_event_source_timer_update(output->follow, 1);
	}
}

/* ---- what is kept ----------------------------------------------------------- */

/* All of it at once, for one change of the picture; or if that cannot be, what can. (There is
 * another monitor on that connector now, say, which has no such mode.) */
static void apply(struct qoo_output *output, const char *words) {
	const char *error = words[0] ? qoo_output_configure(output, words) : NULL;
	if (!error) {
		return;
	}
	wlr_log(WLR_ERROR, "%s: %s: %s", output->wlr_output->name, words, error);
	char line[WORDS], one[80], *rest = NULL;
	snprintf(line, sizeof(line), "%s", words);
	for (char *word = strtok_r(line, " \t", &rest); word; word = strtok_r(NULL, " \t", &rest)) {
		int args = 0;
		for (size_t k = 0; k < KINDS; k++) {
			if (!strcmp(word, kinds[k].word)) args = kinds[k].args;
		}
		size_t n = (size_t)snprintf(one, sizeof(one), "%s", word);
		for (; args > 0 && n < sizeof(one) && (word = strtok_r(NULL, " \t", &rest)); args--) {
			n += (size_t)snprintf(one + n, sizeof(one) - n, " %s", word);
		}
		qoo_output_configure(output, one);
		if (!word) break;
	}
}

/* How a screen was when it went: another console was shown, or its cable came out. What has
 * been said of it only for now, by a command or a program, is so again when it is back. */
struct was {
	struct wl_list link;
	char *name, *monitor, *words;
};

static void monitor_of(struct wlr_output *o, char *text, size_t size) {
	snprintf(text, size, "%s/%s/%s", o->make ? o->make : "", o->model ? o->model : "",
		o->serial ? o->serial : "");
}

static struct was *was_find(struct qoo_server *server, const char *name) {
	struct was *was;
	wl_list_for_each(was, &server->screens_were, link) {
		if (!strcmp(was->name, name)) {
			return was;
		}
	}
	return NULL;
}

static void was_free(struct was *was) {
	wl_list_remove(&was->link);
	free(was->name);
	free(was->monitor);
	free(was->words);
	free(was);
}

void qoo_screen_gone(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	struct wlr_output *o = output->wlr_output;
	if (wlr_output_is_drm(o)) {
		char monitor[256], words[WORDS];
		monitor_of(o, monitor, sizeof(monitor));
		words_now(output, words, sizeof(words));
		struct was *was = was_find(server, o->name);
		if (was) {
			was_free(was);
		}
		was = calloc(1, sizeof(*was));
		was->name = strdup(o->name);
		was->monitor = strdup(monitor);
		was->words = strdup(words);
		wl_list_insert(&server->screens_were, &was->link);
	}
	if (output->follow) {
		wl_list_remove(&output->card_change.link);
		wl_event_source_remove(output->follow);
		output->follow = NULL;
	}
}

/* A screen is there: it is set as the config file says, and if it was here before, as it was. */
void qoo_screen_added(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	struct wlr_output *o = output->wlr_output;
	if (output->any_size && server->session) {
		int fd = wlr_backend_get_drm_fd(o->backend);
		struct wlr_device *card;
		wl_list_for_each(card, &server->session->devices, link) {
			if (card->fd == fd) {
				output->follow = wl_event_loop_add_timer(server->loop, follow, output);
				output->card_change.notify = card_changed;
				wl_signal_add(&card->events.change, &output->card_change);
				break;
			}
		}
		ask_again(output);
	}
	qoo_output_rules(output);
	if (output->any_size && !output->fixed && output->hz <= 0 && o->enabled &&
			(o->width != output->asks_w || o->height != output->asks_h || o->refresh > 61000)) {
		apply(output, "mode auto"); // (which is drawn less often than its window may ask)
	}
	struct was *was = was_find(server, o->name);
	char monitor[256], now[WORDS];
	monitor_of(o, monitor, sizeof(monitor));
	words_now(output, now, sizeof(now));
	if (was && !strcmp(was->monitor, monitor) && strcmp(was->words, now)) {
		apply(output, was->words);
		/* (One that was off cannot be while there is no other yet.) */
		output->was_off = !strcmp(was->words, "off") && o->enabled;
	}
	if (was) {
		was_free(was);
	}
	struct qoo_output *other;
	wl_list_for_each(other, &server->outputs, link) {
		if (other != output && other->was_off) {
			other->was_off = false;
			qoo_output_configure(other, "off");
			break;
		}
	}
}
