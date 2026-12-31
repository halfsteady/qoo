/*
 * What is chosen for each screen: how many points it has, how large things are on it, how
 * it is turned and how often a second it is drawn. It is kept in `output.NAME`, in the same
 * words as an `output` line of the config file, and a change goes back by itself unless
 * somebody who can see it says that it is right.
 *
 * And the screen of a virtual machine, which is as large as the window that shows it. The
 * host says so to the graphics card, and the kernel has another preferred mode then, and
 * says that something has changed. wlroots looks at what is plugged in when it hears that,
 * and not at the modes of a screen that was there already: so they are read here.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/backend/drm.h>
#include <wlr/backend/headless.h>
#include <wlr/backend/session.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include "sheet.h"

/* A window that is being pulled larger says so many times. The last one counts. */
#define SETTLE_MS 200
#define KEEP_SECONDS 10
#define WORDS 200

/* A change that somebody is asked about. */
struct qoo_trial {
	char before[WORDS]; // how it was
	char keep[WORDS];   // what is kept if they say so
	uint32_t by, by_serial;
	int left; // seconds
	struct wl_event_source *tick;
};

/* ---- in words ------------------------------------------------------------- */

static const struct {
	const char *word;
	int args, about; // how many words follow it, and of which of these it is (it is on, or off)
} kinds[] = {{"mode", 1, 0}, {"scale", 1, 1}, {"transform", 1, 2}, {"pos", 2, 3}, {"on", 0, 4},
	{"off", 0, 4}};
#define KINDS (sizeof(kinds) / sizeof(kinds[0]))

/* `line` with what `words` say in place of what it said of the same things. */
static void words_merge(char *line, size_t size, const char *words) {
	char all[2 * WORDS + 2], part[KINDS][64] = {{0}}, *rest = NULL;
	snprintf(all, sizeof(all), "%s %s", line, words);
	for (char *word = strtok_r(all, " \t", &rest); word; word = strtok_r(NULL, " \t", &rest)) {
		for (size_t k = 0; k < KINDS; k++) {
			if (strcmp(word, kinds[k].word)) continue;
			char *said = part[kinds[k].about];
			size_t n = (size_t)snprintf(said, sizeof(part[0]), "%.20s", word);
			for (int i = 0; i < kinds[k].args && (word = strtok_r(NULL, " \t", &rest)); i++) {
				n += (size_t)snprintf(said + n, sizeof(part[0]) - n, " %.20s", word);
			}
			break;
		}
		if (!word) break;
	}
	size_t n = 0;
	line[0] = '\0';
	for (size_t k = 0; k < KINDS; k++) {
		if (part[k][0] && n < size) {
			n += (size_t)snprintf(line + n, size - n, "%s%s", n ? " " : "", part[k]);
		}
	}
}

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
				cursor->by_hand = 0; // (the mouse itself is where it was)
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
	const char *error = qoo_output_change(output, words);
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

const char *qoo_screen_setting(const char *key) {
	return !strncmp(key, "output.", 7) && key[7] ? key + 7 : NULL;
}

static const char *kept(struct qoo_output *output) {
	char key[96];
	snprintf(key, sizeof(key), "output.%s", output->wlr_output->name);
	const char *words = qoo_setting_get(output->server, key);
	return words ? words : "";
}

/* All of it at once, for one change of the picture; or if that cannot be, what can. (There is
 * another monitor on that connector now, say, which has no such mode.) */
static void apply(struct qoo_output *output, const char *words) {
	const char *error = words[0] ? qoo_output_change(output, words) : NULL;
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
		qoo_output_change(output, one);
		if (!word) break;
	}
}

/* `output.NAME` was set from outside of the page, or forgotten. */
void qoo_screen_obey(struct qoo_server *server, const char *name) {
	struct qoo_output *output = qoo_output_by_name(server, name);
	if (!output) {
		return;
	}
	qoo_screen_settle(output);
	if (!kept(output)[0]) {
		if (qoo_screen_asks(output, NULL, NULL, NULL)) {
			apply(output, "mode auto");
		}
		apply(output, "scale 1 transform normal");
		qoo_output_rules(output);
	}
	apply(output, kept(output));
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
		if (output->trial) {
			snprintf(words, sizeof(words), "%s", output->trial->before);
		} else {
			words_now(output, words, sizeof(words));
		}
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
	qoo_screen_settle(output);
	if (output->follow) {
		wl_list_remove(&output->card_change.link);
		wl_event_source_remove(output->follow);
		output->follow = NULL;
	}
}

/* A screen is there: it is set as the config file says, then as was chosen in Settings, and
 * if it was here before, as it was. */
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
	apply(output, kept(output));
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
			qoo_output_change(other, "off");
			break;
		}
	}
}

/* ---- keep this? -------------------------------------------------------------- */

static bool at_page(struct qoo_cursor *cursor) {
	struct qoo_sheet *sheet = cursor && cursor->launcher ? cursor->launcher->sheet : NULL;
	return sheet && sheet->kind == SHEET_SETTINGS && sheet->page == PAGE_SCREENS;
}

static void pages_follow(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (at_page(cursor)) {
			sheet_catch_up(cursor->launcher->sheet);
		}
	}
}

/* It is as it is: nothing goes back any more. */
void qoo_screen_settle(struct qoo_output *output) {
	if (output->trial) {
		wl_event_source_remove(output->trial->tick);
		free(output->trial);
		output->trial = NULL;
	}
}

static void go_back(struct qoo_output *output) {
	char words[WORDS];
	snprintf(words, sizeof(words), "%s", output->trial->before);
	qoo_screen_settle(output);
	const char *error = change(output, words);
	if (error) {
		wlr_log(WLR_ERROR, "%s: back to %s: %s", output->wlr_output->name, words, error);
	}
}

static void keep(struct qoo_output *output, const char *words) {
	char key[96], line[WORDS];
	snprintf(key, sizeof(key), "output.%s", output->wlr_output->name);
	snprintf(line, sizeof(line), "%s", words); // (which may be what the trial holds)
	qoo_screen_settle(output);
	qoo_setting_put(output->server, key, line);
	qoo_settings_save(output->server);
}

static int trial_tick(void *data) {
	struct qoo_output *output = data;
	struct qoo_trial *trial = output->trial;
	struct qoo_server *server = output->server;
	struct qoo_cursor *by = qoo_cursor_by_id(server, trial->by);
	if (--trial->left <= 0 || !by || by->serial != trial->by_serial || !at_page(by) ||
			!qoo_cursor_admin(by)) {
		go_back(output);
	} else {
		wl_event_source_timer_update(trial->tick, 1000);
	}
	pages_follow(server);
	return 0;
}

/* Settings is closed, or at another page: nobody is there to be asked. */
void sheet_screens_left(struct qoo_cursor *cursor) {
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		if (output->trial && output->trial->by == cursor->id) {
			wl_event_source_timer_update(output->trial->tick, 1);
		}
	}
}

/* Change it, and ask whether that is right. Returns what was wrong. */
static const char *try(struct qoo_output *output, struct qoo_cursor *by, const char *words) {
	struct wlr_output *o = output->wlr_output;
	char before[WORDS], line[WORDS];
	snprintf(line, sizeof(line), "%s", output->trial ? output->trial->keep : kept(output));
	words_merge(line, sizeof(line), words);
	words_now(output, before, sizeof(before));
	int width = o->width, height = o->height, refresh = o->refresh;
	float scale = o->scale;
	enum wl_output_transform transform = o->transform;
	const char *error = change(output, words);
	if (error) {
		return error;
	}
	if (!output->trial && o->width == width && o->height == height && o->scale == scale &&
			o->transform == transform && abs(o->refresh - refresh) < 1000) {
		keep(output, line); // (nothing to be seen: from now on it stays so)
		return NULL;
	}
	struct qoo_trial *trial = output->trial;
	if (!trial) {
		trial = output->trial = calloc(1, sizeof(*trial));
		snprintf(trial->before, sizeof(trial->before), "%s", before);
		trial->tick = wl_event_loop_add_timer(output->server->loop, trial_tick, output);
	}
	snprintf(trial->keep, sizeof(trial->keep), "%s", line);
	trial->by = by->id;
	trial->by_serial = by->serial;
	trial->left = KEEP_SECONDS;
	wl_event_source_timer_update(trial->tick, 1000);
	return NULL;
}

/* ---- the page ------------------------------------------------------------------ */

/* For a screen that takes any size. (Of those shapes a Mac's own screen has none quite:
 * above it is the strip beside its camera.) */
static const struct size {
	int w, h;
	const char *what;
} usual[] = {
	{3840, 2160, NULL}, {3456, 2234, "MacBook Pro 16-inch"}, {3024, 1964, "MacBook Pro 14-inch"},
	{2880, 1800, NULL}, {2560, 1600, NULL}, {2560, 1440, NULL}, {1920, 1200, NULL},
	{1920, 1080, NULL}, {1728, 1117, "MacBook Pro 16-inch, halved"}, {1680, 1050, NULL},
	{1600, 900, NULL}, {1512, 982, "MacBook Pro 14-inch, halved"}, {1440, 900, NULL},
	{1280, 800, NULL}, {1280, 720, NULL},
};

static const double scales[CHOICES] = {1, 1.25, 1.5, 1.75, 2, 3};
static const char *const scale_names[CHOICES + 1] =
	{"100%", "125%", "150%", "175%", "200%", "300%", NULL};
static const char *const turns[] = {"normal", "90", "180", "270"};
static const char *const turn_names[] = {"None", "90°", "180°", "270°", NULL};
#define MOST_SIZES 32
#define SMALL_W 600 // with less than this in sight, Settings itself can hardly be used
#define SMALL_H 360

static const char *shape(int w, int h) {
	static const struct {
		double ratio;
		const char *name;
	} shapes[] = {{16.0 / 10, "16:10"}, {16.0 / 9, "16:9"}, {4.0 / 3, "4:3"}, {5.0 / 4, "5:4"},
		{3.0 / 2, "3:2"}, {64.0 / 27, "21:9"}, {43.0 / 18, "21:9"}, {32.0 / 9, "32:9"}};
	for (size_t i = 0; i < sizeof(shapes) / sizeof(shapes[0]); i++) {
		if (fabs((double)w / h - shapes[i].ratio) < 0.012) {
			return shapes[i].name;
		}
	}
	return "";
}

static int larger_first(const void *a, const void *b) {
	const struct size *x = a, *y = b;
	return x->w != y->w ? y->w - x->w : y->h - x->h;
}

static int sizes_add(struct size *sizes, int n, int w, int h, const char *what) {
	for (int i = 0; i < n; i++) {
		if (sizes[i].w == w && sizes[i].h == h) {
			return n;
		}
	}
	if (n < MOST_SIZES) {
		sizes[n++] = (struct size){w, h, what};
	}
	return n;
}

static struct sheet_row *for_screen(struct sheet_row *row, struct qoo_output *output) {
	snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
	return row;
}

/* The sizes that there are for one screen, on a page of their own. */
static void build_sizes(struct qoo_sheet *sheet, struct qoo_output *output) {
	struct wlr_output *o = output->wlr_output;
	char line[160], id[48];
	bool any = qoo_screen_any_size(output);
	for_screen(sheet_add_item(sheet, "sizes-back", "‹  All screens", ACT_SCREEN_BACK), output);
	snprintf(line, sizeof(line), "Resolution of %s", o->name);
	sheet_add_header(sheet, line);
	int w, h;
	struct sheet_row *row;
	bool asks = qoo_screen_asks(output, &w, &h, NULL);
	if (asks) {
		row = for_screen(sheet_add_item(sheet, "size-auto", output->any_size ?
			"Follow the window" : "Automatic", ACT_SCREEN_SIZE), output);
		snprintf(row->hint, sizeof(row->hint), "mode auto");
		snprintf(row->value, sizeof(row->value), output->any_size ? "%d×%d now" :
			"%d×%d, the screen’s own", w, h);
		row->mark = output->fixed ? 1 : 2;
	}
	struct size sizes[MOST_SIZES];
	int n = sizes_add(sizes, 0, o->width, o->height, NULL);
	if (any) {
		for (size_t i = 0; i < sizeof(usual) / sizeof(usual[0]); i++) {
			n = sizes_add(sizes, n, usual[i].w, usual[i].h, usual[i].what);
		}
	} else {
		struct wlr_output_mode *mode;
		wl_list_for_each(mode, &o->modes, link) {
			n = sizes_add(sizes, n, mode->width, mode->height, NULL);
		}
	}
	qsort(sizes, (size_t)n, sizeof(sizes[0]), larger_first);
	for (int i = 0; i < n; i++) {
		const struct size *s = &sizes[i];
		snprintf(id, sizeof(id), "size-%dx%d", s->w, s->h);
		snprintf(line, sizeof(line), "%d×%d", s->w, s->h);
		row = for_screen(sheet_add_item(sheet, id, line, ACT_SCREEN_SIZE), output);
		snprintf(row->hint, sizeof(row->hint), "mode %dx%d", s->w, s->h);
		const char *what = shape(s->w, s->h);
		for (size_t k = 0; any && k < sizeof(usual) / sizeof(usual[0]); k++) {
			if (usual[k].what && usual[k].w == s->w && usual[k].h == s->h) what = usual[k].what;
		}
		snprintf(row->value, sizeof(row->value), "%s", what);
		row->mark = (output->fixed || !asks) && s->w == o->width && s->h == o->height ? 2 : 1;
	}
	if (any) {
		for_screen(sheet_add_field(sheet, "size-typed", "Another size", sheet->typed,
			"such as 1440x900, then Enter", ACT_SCREEN_TYPED), output);
		if (sheet->no_size) {
			sheet_add_text(sheet, "A size is two numbers, such as 1440x900: from 640x400 to 8192x8192.");
		}
	}
	if (output->any_size) {
		sheet_add_text(sheet, "This screen is a window on another computer. If it follows the "
			"window, it has as many points as that has, whenever its size changes. With a "
			"resolution of its own the picture is made larger or smaller to fit.");
	}
}

static double rate_now(struct qoo_output *output) {
	return round(output->wlr_output->refresh / 1000.0);
}

/* How often a second it can be drawn at the size it has: the most first. */
static int rates(struct qoo_output *output, double *rate) {
	struct wlr_output *o = output->wlr_output;
	int n = 0, mhz = 0;
	if (output->any_size) {
		qoo_screen_asks(output, NULL, NULL, &mhz);
		double theirs = round(mhz / 1000.0);
		if (theirs > 60) rate[n++] = theirs;
		if (rate_now(output) != 60 && rate_now(output) != theirs) rate[n++] = rate_now(output);
		rate[n++] = 60;
		return n;
	}
	struct wlr_output_mode *mode;
	wl_list_for_each(mode, &o->modes, link) {
		if (mode->width != o->width || mode->height != o->height) continue;
		double hz = round(mode->refresh / 1000.0);
		int at = 0;
		while (at < n && rate[at] > hz) at++;
		if ((at < n && rate[at] == hz) || at == CHOICES) continue;
		if (n == CHOICES) n--;
		memmove(&rate[at + 1], &rate[at], (size_t)(n - at) * sizeof(rate[0]));
		rate[at] = hz;
		n++;
	}
	return n;
}

static void looks_like(struct qoo_output *output, double scale, char *text, size_t size) {
	int w, h;
	wlr_output_transformed_resolution(output->wlr_output, &w, &h);
	snprintf(text, size, "Looks like %d×%d", (int)(w / scale), (int)(h / scale));
}

/* What another scale would come to, while the pointer or the keys are at it. */
const char *sheet_scale_note(const struct qoo_sheet *sheet, const struct sheet_row *row) {
	static char text[64];
	struct qoo_output *output = qoo_output_by_name(sheet->launcher->cursor->server, row->ref);
	if (!output || row->cell < 0 || row->cell >= row->nchoices) {
		return row->value;
	}
	looks_like(output, scales[row->cell], text, sizeof(text));
	return text;
}

static void build_screen(struct qoo_sheet *sheet, struct qoo_output *output) {
	struct wlr_output *o = output->wlr_output;
	char line[160], id[48];
	bool headless = wlr_output_is_headless(o);
	snprintf(line, sizeof(line), "%s%s%s", o->name, headless || o->model ? "  ·  " : "",
		headless ? "no monitor" : o->model ? o->model : "");
	sheet_add_header(sheet, line);
	struct sheet_row *row;
	if (!qoo_output_enabled(output)) {
		snprintf(id, sizeof(id), "on-%s", o->name);
		row = for_screen(sheet_add_item(sheet, id, "Switch it on", ACT_SCREEN_ON), output);
		snprintf(row->value, sizeof(row->value), "off");
		return;
	}
	if (output->trial) {
		static const char *const answers[] = {"Keep it", "Go back", NULL};
		snprintf(id, sizeof(id), "keep-%s", o->name);
		row = for_screen(sheet_add_choice(sheet, id, "Is this right?", ACT_SCREEN_KEEP, answers),
			output);
		snprintf(row->value, sizeof(row->value), "It goes back by itself in %d s",
			output->trial->left);
	}
	snprintf(id, sizeof(id), "size-%s", o->name);
	row = for_screen(sheet_add_item(sheet, id, "Resolution…", ACT_SCREEN_SIZES), output);
	bool asks = qoo_screen_asks(output, NULL, NULL, NULL);
	snprintf(row->value, sizeof(row->value), "%d×%d%s", o->width, o->height,
		output->fixed || !asks ? "" : output->any_size ? "  ·  follows the window" : "  ·  automatic");

	snprintf(id, sizeof(id), "scale-%s", o->name);
	row = for_screen(sheet_add_choice(sheet, id, "Scale", ACT_SCREEN_SCALE, scale_names), output);
	looks_like(output, o->scale, row->value, sizeof(row->value));
	int w, h;
	wlr_output_transformed_resolution(o, &w, &h);
	for (int i = 0; i < row->nchoices; i++) {
		if (fabs(o->scale - scales[i]) < 0.005) {
			row->pick = i;
		} else if (scales[i] > 1 && (w / scales[i] < SMALL_W || h / scales[i] < SMALL_H)) {
			row->not |= 1u << i;
		}
	}
	if (row->pick < 0) {
		snprintf(line, sizeof(line), "%.0f%%, looks like %d×%d", o->scale * 100,
			(int)(w / o->scale), (int)(h / o->scale));
		snprintf(row->value, sizeof(row->value), "%s", line);
	}
	snprintf(row->never, sizeof(row->never), "Too little would fit");

	snprintf(id, sizeof(id), "turn-%s", o->name);
	row = for_screen(sheet_add_choice(sheet, id, "Rotation", ACT_SCREEN_TURN, turn_names), output);
	for (int i = 0; i < row->nchoices; i++) {
		if (!strcmp(turns[i], qoo_transform_name(o->transform))) row->pick = i;
	}

	double rate[CHOICES + 1];
	int n = headless ? 0 : rates(output, rate);
	if (n > 1) {
		snprintf(id, sizeof(id), "rate-%s", o->name);
		row = for_screen(sheet_add_choice(sheet, id, "Refresh rate", ACT_SCREEN_RATE,
			(const char *const[]){NULL}), output);
		for (int i = 0; i < n; i++) {
			snprintf(row->choice[i], sizeof(row->choice[i]), "%.0f Hz", rate[i]);
			if (rate[i] == rate_now(output)) row->pick = i;
		}
		row->nchoices = n;
		if (output->any_size) {
			snprintf(row->value, sizeof(row->value), "More is smoother, and more work");
		}
	}
}

void sheet_build_screens(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = sheet->sizes[0] ? qoo_output_by_name(server, sheet->sizes) : NULL;
	bool admin = qoo_cursor_admin(by);
	if (output && admin && qoo_output_enabled(output)) {
		build_sizes(sheet, output);
		return;
	}
	sheet->sizes[0] = '\0';
	if (by->own) {
		char how[240];
		snprintf(how, sizeof(how), qoo_compact_bar(by, sheet->launcher->area.width) ?
			"It is as large as what your browser shows of it, and changes when you turn your "
			"phone or resize the window. Pinch to see things larger or smaller." :
			"It is as large as the window of your browser, and changes with it. Use %s and the "
			"wheel to see things larger or smaller.", qoo_chord_mod(server, by));
		sheet_add_header(sheet, "Your own screen");
		sheet_add_text(sheet, how);
		if (!admin) {
			return;
		}
	}
	wl_list_for_each_reverse(output, &server->outputs, link) {
		build_screen(sheet, output);
	}
	sheet_add_text(sheet, "What you choose is kept for each screen. To put screens beside each "
		"other or switch one off, use a program such as wdisplays, or qooctl output.");
}

static bool digits(const char **p, int *value) {
	const char *from = *p;
	*value = 0;
	while (**p >= '0' && **p <= '9' && *value < 100000) {
		*value = *value * 10 + *(*p)++ - '0';
	}
	return *p > from;
}

/* Two numbers with something between them: 1440x900, 1440 × 900, 1440 by 900. */
static bool typed_size(const char *text, int *width, int *height) {
	const char *p = text + strspn(text, " ");
	if (!digits(&p, width)) return false;
	size_t gap = strcspn(p, "0123456789");
	if (!gap || gap > 6) return false;
	p += gap;
	return digits(&p, height) && !p[strspn(p, " ")] &&
		*width >= 640 && *height >= 400 && *width <= 8192 && *height <= 8192;
}

void sheet_run_screen(struct qoo_sheet *sheet, int action, const struct sheet_row *row) {
	struct qoo_cursor *cursor = sheet->launcher->cursor;
	struct qoo_server *server = cursor->server;
	struct qoo_output *output = qoo_output_by_name(server, row->ref);
	const char *error = NULL;
	char words[96] = "";
	if (action == ACT_SCREEN_BACK || !output) {
		sheet->sizes[0] = sheet->typed[0] = '\0';
		sheet->scroll = 0;
		return;
	}
	bool chose = row->cell >= 0 && row->cell < row->nchoices;
	sheet->no_size = false;
	switch (action) {
	case ACT_SCREEN_SIZES:
		snprintf(sheet->sizes, sizeof(sheet->sizes), "%s", row->ref);
		sheet->scroll = 0;
		return;
	case ACT_SCREEN_ON:
		error = qoo_output_configure(output, "on");
		if (!error && strstr(kept(output), "off")) {
			char line[WORDS];
			snprintf(line, sizeof(line), "%s", kept(output));
			words_merge(line, sizeof(line), "on");
			keep(output, line);
		}
		break;
	case ACT_SCREEN_KEEP:
		if (output->trial && row->cell == 0) {
			keep(output, output->trial->keep);
		} else if (output->trial) {
			go_back(output);
		}
		return;
	case ACT_SCREEN_SIZE:
	case ACT_SCREEN_TYPED: {
		int w, h;
		if (action == ACT_SCREEN_SIZE) {
			snprintf(words, sizeof(words), "%s", row->hint);
		} else if (!row->value[0]) {
			return;
		} else if (typed_size(row->value, &w, &h)) {
			snprintf(words, sizeof(words), "mode %dx%d", w, h);
		} else {
			qoo_text_copy(sheet->typed, sizeof(sheet->typed), row->value); // (to be put right)
			sheet->no_size = true;
			return;
		}
		if (output->hz > 0) { // (they have chosen that, too)
			size_t n = strlen(words);
			snprintf(words + n, sizeof(words) - n, "@%g", output->hz);
		}
		sheet->sizes[0] = sheet->typed[0] = '\0';
		sheet->scroll = 0;
		break;
	}
	case ACT_SCREEN_SCALE:
		if (chose) snprintf(words, sizeof(words), "scale %g", scales[row->cell]);
		break;
	case ACT_SCREEN_TURN:
		if (chose) snprintf(words, sizeof(words), "transform %s", turns[row->cell]);
		break;
	case ACT_SCREEN_RATE: {
		int hz = chose ? atoi(row->choice[row->cell]) : 0;
		if (hz && output->any_size && !output->fixed) {
			snprintf(words, sizeof(words), "mode auto@%d", hz);
		} else if (hz) {
			snprintf(words, sizeof(words), "mode %dx%d@%d", output->wlr_output->width,
				output->wlr_output->height, hz);
		}
		break;
	}
	}
	if (words[0]) {
		error = try(output, cursor, words);
	}
	if (error) {
		qoo_notify_show(server, cursor, "That was not done", error);
	}
}

/* Where the keys are next: at the question, or at what the list came from. */
void sheet_screen_ran(struct qoo_launcher *launcher, int action, const struct sheet_row *row) {
	struct qoo_sheet *sheet = launcher->sheet;
	char ask[104], from[104];
	snprintf(ask, sizeof(ask), "keep-%s", row->ref);
	snprintf(from, sizeof(from), "size-%s", row->ref);
	int at = -1, width, height;
	sheet_layout(launcher, &width, &height);
	for (int i = 0; i < sheet->nrows; i++) {
		const struct sheet_row *r = &sheet->rows[i];
		if (sheet->no_size && r->action == ACT_SCREEN_TYPED) {
			sheet_show(launcher, i + 1); // (what is wrong with it)
			return;
		}
		if (!strcmp(r->id, ask)) {
			at = i;
			break;
		} else if (sheet->sizes[0] ? action == ACT_SCREEN_SIZES && r->mark == 2 :
				(action == ACT_SCREEN_BACK || action == ACT_SCREEN_KEEP ||
				action == ACT_SCREEN_SIZE || action == ACT_SCREEN_TYPED) && !strcmp(r->id, from)) {
			at = i;
		}
	}
	if (at >= 0) {
		sheet->selected = at;
		sheet->rows[at].cell = -1;
		/* (With what the screen is called above it.) */
		sheet_show(launcher, at > 0 && sheet->rows[at - 1].kind == ROW_HEADER ? at - 1 : at);
		sheet_show(launcher, at);
	}
}
