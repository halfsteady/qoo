/*
 * A widget on the desktop: its window, who is in it, and what surrounds it when it is new
 * (the bar with Keep and Dismiss, see js/chrome.jsx). The chrome is a script of our own,
 * in a place of its own: what a widget draws can look like it, but cannot press it.
 *
 * Nothing is drawn that has not changed, and nothing at all while nobody can see it.
 */
#include <errno.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <wayland-client.h>
#include <xkbcommon/xkbcommon.h>

#include "fractional-scale-client.h"
#include "qoo-widget-client.h"
#include "rt.h"
#include "viewporter-client.h"
#include "xdg-decoration-client.h"
#include "xdg-shell-client.h"

#define ROUND 18
#define BUFFERS 3
#define GAP 8 // between the widget and what is below it
#define WIDEST 3840
#define HIGHEST 3400
#define MOST_PIXELS 12e6f // of a picture of it: 48 MB, and there are three (qoo has a lid on it too)

struct buffer { struct wl_buffer *wl; cairo_surface_t *surface; void *data; size_t size; int w, h; bool busy; cairo_region_t *stale; };

struct scene;
static struct win {
	struct wl_display *display;
	struct wl_compositor *compositor;
	struct wl_shm *shm;
	struct wl_seat *seat;
	struct wl_pointer *pointer;
	struct wl_keyboard *keyboard;
	struct xdg_wm_base *shell;
	struct wp_viewporter *viewporter;
	struct wp_fractional_scale_manager_v1 *scales;
	struct zxdg_decoration_manager_v1 *decorations;
	struct qoo_widget_manager_v1 *qoo;

	struct wl_surface *surface;
	struct xdg_surface *xdg;
	struct xdg_toplevel *toplevel;
	struct wp_viewport *viewport;
	struct qoo_widget_v1 *widget;
	struct wl_callback *frame;
	struct buffer buffers[BUFFERS];
	struct { cairo_surface_t *surface; cairo_region_t *stale; int w, h; } under; // a picture of all that is under what moves
	bool configured, quit, shown, asked_frame, frame_ready;
	int why; // it ends, see ENDS_LOST
	float scale;           // pixels to a point
	float fine;            // the same, as it was asked for
	float cw, ch;          // the widget's own part of it
	float below, wide;     // what the chrome wants beneath that, and at least how wide
	float w, h;            // all of it
	int asked_w, asked_h;
	bool resized;          // it is as big as somebody made it, not as big as it asks for
	double size_at, frame_at;

	struct scene *scene, *chrome;
	const char *prelude, *chrome_js;
	struct options *options;
	char *start;           // what the hub said when it began
	struct str in;
	int hub;
	struct xkb_context *xkb;
	struct xkb_keymap *keymap;
	struct xkb_state *keys;
	uint32_t serial;
	uint32_t repeat_sym, repeat_mods; char repeat_text[16]; double repeat_at;
	bool no_ups;           // an older qoo does not say that a key comes up
	struct { uint32_t who, sym; double until; } down[16]; // then it is up when it comes no more
	uint32_t paster;
	bool paste_chrome;
	struct { uint32_t who; bool chrome, typing_chrome, taken; } with[MOST_PEOPLE]; // which of the two each is in
	int nwith;
	struct { char text[160]; float x, y; double at; uint32_t who; } tip;
	bool scrolls;          // what qoo has been told of that
	bool was_error;
} win = {.scale = 1, .fine = 1, .hub = -1};

/* ---- to the hub ---- */

static void hub_line(const char *kind, const char *line) {
	if (win.hub < 0) return;
	struct str out = {0};
	str_puts(&out, kind);
	str_puts(&out, " ");
	for (const char *p = line; *p; p++) str_add(&out, *p == '\n' || *p == '\r' ? " " : p, 1);
	str_puts(&out, "\n");
	for (size_t at = 0; at < out.n;) {
		ssize_t n = write(win.hub, out.s + at, out.n - at);
		if (n < 0 && errno == EAGAIN) {
			struct pollfd p = {.fd = win.hub, .events = POLLOUT};
			poll(&p, 1, 1000);
		} else if (n <= 0) {
			break;
		} else {
			at += n;
		}
	}
	free(out.s);
}

/* With who was doing something in it, which is known here and not from what it says. */
static void say_as(const char *kind, struct scene *scene, const char *line) {
	char head[24];
	snprintf(head, sizeof(head), "%s %u", kind, scene && scene->acting ? scene->acting->id : 0);
	hub_line(head, line);
}
static void say_widget(void *data, const char *line) { say_as("w", data, line); }
static void say_chrome(void *data, const char *line) { say_as("c", data, line); }

static void report(const char *when) {
	char *all = scene_report(win.scene, false);
	struct str line = {0};
	str_fmt(&line, "{\"op\":\"%s\",\"report\":%s}", when, all);
	hub_line("r", line.s);
	free(line.s);
	free(all);
}

/* ---- buffers ---- */

static void damage_px(int x, int y, int w, int h, bool under) {
	cairo_rectangle_int_t r = {x, y, w, h};
	if (under) {
		if (win.under.stale) cairo_region_union_rectangle(win.under.stale, &r);
		return;
	}
	for (int i = 0; i < BUFFERS; i++) if (win.buffers[i].stale) cairo_region_union_rectangle(win.buffers[i].stale, &r);
}

static void buffer_done(void *data, struct wl_buffer *wl) {
	((struct buffer *)data)->busy = false;
}
static const struct wl_buffer_listener buffer_listener = {buffer_done};

static void buffer_free(struct buffer *b) {
	if (b->wl) wl_buffer_destroy(b->wl);
	if (b->surface) cairo_surface_destroy(b->surface);
	if (b->data) munmap(b->data, b->size);
	if (b->stale) cairo_region_destroy(b->stale);
	*b = (struct buffer){0};
}

static struct buffer *buffer_get(int w, int h) {
	struct buffer *b = NULL;
	for (int i = 0; i < BUFFERS && !b; i++) { // one that is there already, rather than another
		if (win.buffers[i].wl && !win.buffers[i].busy) b = &win.buffers[i];
	}
	for (int i = 0; i < BUFFERS && !b; i++) if (!win.buffers[i].wl) b = &win.buffers[i];
	if (!b) return NULL;
	if (b->wl && b->w == w && b->h == h) return b;
	buffer_free(b);
	int stride = w * 4;
	size_t size = (size_t)stride * h;
	int fd = memfd_create("qoo-widget", MFD_CLOEXEC);
	if (fd < 0 || ftruncate(fd, size)) {
		if (fd >= 0) close(fd);
		return NULL;
	}
	b->data = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	if (b->data == MAP_FAILED) {
		b->data = NULL;
		close(fd);
		return NULL;
	}
	b->size = size;
	struct wl_shm_pool *pool = wl_shm_create_pool(win.shm, fd, size);
	b->wl = wl_shm_pool_create_buffer(pool, 0, w, h, stride, WL_SHM_FORMAT_ARGB8888);
	wl_shm_pool_destroy(pool);
	close(fd);
	wl_buffer_add_listener(b->wl, &buffer_listener, b);
	b->surface = cairo_image_surface_create_for_data(b->data, CAIRO_FORMAT_ARGB32, w, h, stride);
	b->w = w;
	b->h = h;
	cairo_rectangle_int_t all = {0, 0, w, h};
	b->stale = cairo_region_create_rectangle(&all);
	return b;
}

/* ---- drawing ---- */

static void frame_done(void *data, struct wl_callback *callback, uint32_t time) {
	wl_callback_destroy(callback);
	win.frame = NULL;
	win.frame_ready = true;
	if (win.asked_frame) {
		win.asked_frame = false;
		hub_line("r", "{\"op\":\"frame\"}");
	}
}
static const struct wl_callback_listener frame_listener = {frame_done};

/* The hub can ask qoo where to put a question as soon as it hears "shown".
 * Wait for qoo to handle the first commit, even on a desktop out of sight
 * where the next frame callback might never come. */
static void first_commit(void *data, struct wl_callback *callback, uint32_t serial) {
	wl_callback_destroy(callback);
	report("shown");
}
static const struct wl_callback_listener first_listener = {first_commit};

static void commit_frame(void) {
	win.frame = wl_surface_frame(win.surface);
	win.frame_at = now_ms();
	wl_callback_add_listener(win.frame, &frame_listener, NULL);
	wl_surface_commit(win.surface);
}

static bool wants_frame(struct scene *scene) {
	return scene && !scene->error && (scene->animation || scene->smooth);
}

static void to_px(cairo_region_t **damage, bool under) { // what a scene has to paint again
	int n = cairo_region_num_rectangles(*damage);
	for (int i = 0; i < n; i++) {
		cairo_rectangle_int_t r;
		cairo_region_get_rectangle(*damage, i, &r);
		int x1 = floorf(r.x * win.scale) - 1, y1 = floorf(r.y * win.scale) - 1;
		int x2 = ceilf((r.x + r.width) * win.scale) + 1, y2 = ceilf((r.y + r.height) * win.scale) + 1;
		damage_px(x1, y1, x2 - x1, y2 - y1, under);
	}
	if (!n) return;
	cairo_region_destroy(*damage);
	*damage = cairo_region_create();
}

static cairo_rectangle_int_t to_points(cairo_rectangle_int_t r) {
	int x = floorf(r.x / win.scale), y = floorf(r.y / win.scale);
	return (cairo_rectangle_int_t){x, y, ceilf((r.x + r.width) / win.scale) - x, ceilf((r.y + r.height) / win.scale) - y};
}

static void tip_paint(cairo_t *cr) {
	struct run run = {0, strlen(win.tip.text), 12, 500, 0, {1, 1, 1, 0.95f}};
	struct node n = {.kind = N_TEXT, .text = win.tip.text, .runs = &run, .nruns = 1};
	float w, h;
	text_size(&n, -1, &w, &h);
	if (w > win.w - 24) w = win.w - 24;
	float x = fmaxf(4, fminf(win.tip.x - w / 2 - 8, win.w - w - 20)), y = win.tip.y + 22;
	if (y + h + 14 > win.h) y = fmaxf(2, win.tip.y - h - 20);
	const float r[4] = {7, 7, 7, 7};
	rounded(cr, x, y, w + 16, h + 10, r);
	cairo_set_source_rgba(cr, 0.04, 0.045, 0.06, 0.96);
	cairo_fill(cr);
	cairo_move_to(cr, x + 8, y + 5);
	pango_cairo_show_layout(cr, text_layout(&n, w));
	g_object_unref(n.layout);
}

/* One piece of it: what is under that which moves, the rest over the picture of that, or all.
 * (`round`: what lies on the card is cut off where that is round.) */
static void piece(cairo_t *cr, cairo_rectangle_int_t r, enum part part, bool round) {
	cairo_save(cr);
	cairo_rectangle(cr, r.x, r.y, r.width, r.height);
	cairo_clip(cr);
	if (part == PART_OVER) {
		cairo_save(cr);
		cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
		cairo_set_source_surface(cr, win.under.surface, 0, 0);
		cairo_paint(cr);
		cairo_restore(cr);
	}
	cairo_scale(cr, roundf(win.w * win.scale) / win.w, roundf(win.h * win.scale) / win.h);
	cairo_rectangle_int_t only = to_points(r);
	bool clear = win.scene->clear || !win.scene->root;
	if (part != PART_OVER) paint_card(cr, win.cw, win.ch, win.options->framed ? 0 : ROUND, clear);
	if (!win.scene->error) {
		cairo_save(cr);
		const float round_[4] = {ROUND, ROUND, ROUND, ROUND};
		if (round) rounded(cr, 0, 0, win.cw, win.ch, round_);
		else cairo_rectangle(cr, 0, 0, win.cw, win.ch);
		cairo_clip(cr);
		scene_paint(win.scene, cr, &only, part);
		cairo_restore(cr);
	}
	if (part != PART_UNDER) {
		if (win.chrome) scene_paint(win.chrome, cr, &only, PART_ALL);
		if (win.tip.text[0] && win.tip.at < 0) tip_paint(cr);
	}
	cairo_restore(cr);
}

/* (To cut everything off along a curve takes longer than to draw it: that is done for the four
 * corners by themselves, after all of it.) */
static int pieces(cairo_surface_t *to, cairo_region_t *todo, enum part part) {
	/* (Many small ones are one large one sooner than one thinks.) */
	int n = cairo_region_num_rectangles(todo);
	if (n > 12) {
		cairo_rectangle_int_t r;
		cairo_region_get_extents(todo, &r);
		cairo_region_union_rectangle(todo, &r);
		n = 1;
	}
	cairo_t *cr = cairo_create(to);
	for (int i = 0; i < n; i++) {
		cairo_rectangle_int_t r;
		cairo_region_get_rectangle(todo, i, &r);
		piece(cr, r, part, false);
		if (win.scene->clear || win.options->framed || win.scene->error) continue;
		int k = ceilf(ROUND * win.scale) + 1, right = floorf(win.cw * win.scale) - k + 1, low = floorf(win.ch * win.scale) - k + 1;
		for (int c = 0; c < 4; c++) {
			cairo_rectangle_int_t corner = {c % 2 ? right : 0, c / 2 ? low : 0, k, k};
			cairo_region_t *both = cairo_region_create_rectangle(&corner);
			cairo_region_intersect_rectangle(both, &r);
			cairo_region_get_extents(both, &corner);
			cairo_region_destroy(both);
			if (corner.width > 0 && corner.height > 0) piece(cr, corner, part, true);
		}
	}
	cairo_destroy(cr);
	cairo_surface_flush(to);
	return n;
}

/* A picture of what is under the canvas that moves, as it is now: false if there is none. */
static bool under(int pw, int ph) {
	if (win.under.surface && (win.under.w != pw || win.under.h != ph || !scene_live(win.scene))) {
		cairo_surface_destroy(win.under.surface);
		cairo_region_destroy(win.under.stale);
		win.under.surface = NULL;
		win.under.stale = NULL;
	}
	if (!scene_live(win.scene)) return false;
	if (!win.under.surface) {
		cairo_surface_t *surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, pw, ph);
		if (cairo_surface_status(surface) != CAIRO_STATUS_SUCCESS) {
			cairo_surface_destroy(surface);
			return false;
		}
		win.under.surface = surface;
		win.under.w = pw;
		win.under.h = ph;
		cairo_rectangle_int_t all = {0, 0, pw, ph};
		win.under.stale = cairo_region_create_rectangle(&all);
	}
	if (cairo_region_is_empty(win.under.stale)) return true;
	cairo_rectangle_int_t all = {0, 0, pw, ph};
	cairo_region_intersect_rectangle(win.under.stale, &all);
	pieces(win.under.surface, win.under.stale, PART_UNDER);
	cairo_region_destroy(win.under.stale);
	win.under.stale = cairo_region_create();
	return true;
}

static void none_named(struct scene *scene) { // (what said who they are is not there any more)
	for (int i = 0; i < scene->npeople; i++) scene_named(scene, &scene->people[i], false);
}

static double sooner(double a, double b) { return a <= 0 ? b : b <= 0 ? a : fmin(a, b); }

/* Out of sight no frame comes, and nothing is drawn. But an alarm in it is to go
 * off there as well. So what a timer has changed is looked at once a second at most,
 * and a clock that has gone on every five. (0: nothing to look at.) */
static double unseen_at(void) {
	struct scene *of[] = {win.scene, win.chrome};
	double at = 0;
	for (int i = 0; i < 2 && win.frame; i++) {
		if (of[i] && of[i]->dirty) at = sooner(at, win.frame_at + (of[i]->due ? 1000 : 5000));
	}
	return at;
}

static void draw(void) {
	double at = unseen_at();
	bool unseen = at > 0 && now_ms() >= at;
	if (!win.configured || (win.frame && !unseen)) return;
	win.scene->unseen = unseen;
	if (win.chrome) win.chrome->unseen = unseen;
	bool any = scene_update(win.scene);
	if (win.chrome) any |= scene_update(win.chrome);
	win.scene->unseen = false;
	if (win.chrome) win.chrome->unseen = false;
	bool scrolls = win.widget && (any || !win.shown) ? scene_scrolls(win.scene) || (win.chrome && scene_scrolls(win.chrome)) : win.scrolls;
	if (scrolls != win.scrolls) qoo_widget_v1_set_scrolls(win.widget, win.scrolls = scrolls);
	if (!!win.scene->error != win.was_error) {
		win.was_error = win.scene->error;
		if (win.was_error) none_named(win.scene);
		report(win.was_error ? "failed" : "well");
	}
	if (unseen) {
		win.frame_at = now_ms();
		return; // (it is painted once somebody sees it)
	}
	if (!any && win.shown) return;
	int pw = roundf(win.w * win.scale), ph = roundf(win.h * win.scale);
	struct buffer *b = buffer_get(pw, ph);
	if (!b) return; // (all are being looked at: once one comes back)
	to_px(&win.scene->damage, false);
	to_px(&win.scene->under, true);
	if (win.chrome) to_px(&win.chrome->damage, false);
	cairo_rectangle_int_t all = {0, 0, pw, ph};
	for (int i = 0; i < BUFFERS; i++) if (win.buffers[i].stale) cairo_region_intersect_rectangle(win.buffers[i].stale, &all);
	cairo_region_t *todo = b->stale;
	if (cairo_region_is_empty(todo)) return;
	int n = pieces(b->surface, todo, under(pw, ph) ? PART_OVER : PART_ALL);
	for (int i = 0; i < n; i++) {
		cairo_rectangle_int_t r;
		cairo_region_get_rectangle(todo, i, &r);
		wl_surface_damage_buffer(win.surface, r.x, r.y, r.width, r.height);
	}
	cairo_region_destroy(b->stale);
	b->stale = cairo_region_create();
	b->busy = true;
	if (win.viewport) wp_viewport_set_destination(win.viewport, ceilf(win.w), ceilf(win.h));
	wl_surface_attach(win.surface, b->wl, 0, 0);
	commit_frame();
	if (!win.shown) {
		win.shown = true;
		wl_callback_add_listener(wl_display_sync(win.display), &first_listener, NULL);
	}
}

/* ---- how big it is ---- */

static void everything_again(void) {
	damage_px(0, 0, 1 << 20, 1 << 20, false);
	damage_px(0, 0, 1 << 20, 1 << 20, true);
	scene_damage_all(win.scene);
	if (win.chrome) scene_damage_all(win.chrome);
}

static bool scale_fits(void) { // as fine as was asked for, unless that takes too much
	float most = sqrtf(MOST_PIXELS / (win.w * win.h)), scale = win.viewport ? fminf(win.fine, most) : win.fine;
	bool other = scale != win.scale;
	win.scale = scale;
	return other;
}

static void sizes(void) { // of all of it, from that of the widget
	win.cw = fminf(fmaxf(win.cw, 24), WIDEST);
	win.ch = fminf(fmaxf(win.ch, 24), HIGHEST);
	win.w = ceilf(fmaxf(win.cw, win.wide));
	win.h = ceilf(win.ch + win.below);
	scale_fits();
	scene_size(win.scene, win.cw, win.ch);
	if (win.chrome) scene_size(win.chrome, win.w, win.h);
	if (win.toplevel) xdg_toplevel_set_min_size(win.toplevel, win.wide > 48 ? win.wide : 48, 48 + (int)win.below);
	everything_again();
}

static float wants(const char *json, const char *name) {
	const char *p = strstr(json, name);
	return p ? fminf(fmaxf(atof(p + strlen(name)), 0), 690) : 0;
}

/* ---- chrome ---- */

static void chrome_copy(void *data, struct person *who, const char *text);
static void chrome_paste(void *data, struct person *who);
static void shape(void *data, struct person *who, const char *name);
static void tip(void *data, struct person *who, struct node *node);
static void named(void *data, struct person *who, bool on);
static void tip_hide(void);

static void chrome_tell(const char *json) { // "null": there is none
	if (!win.options->app) tip_hide(); // (what it was about may not be under the pointer any more)
	if (!strncmp(json, "null", 4)) {
		if (!win.chrome) return;
		scene_free(win.chrome);
		win.chrome = NULL;
		for (int i = 0; i < win.nwith; i++) win.with[i].chrome = win.with[i].typing_chrome = false;
		win.below = win.wide = 0;
		sizes();
		return;
	}
	if (win.options->app) { // (it is all chrome)
		struct str line = {0};
		str_fmt(&line, "{\"op\":\"settings\",\"value\":{\"now\":%s}}", json);
		scene_tell(win.scene, line.s);
		free(line.s);
		return;
	}
	if (!win.chrome) {
		if (!win.chrome_js) return;
		win.chrome = scene_new(win.prelude, true);
		win.chrome->hooks = (struct hooks){say_chrome, shape, chrome_copy, chrome_paste, tip, NULL, win.chrome};
		if (!scene_load(win.chrome, win.chrome_js, "chrome.jsx")) {
			fprintf(stderr, "chrome: %s\n", win.chrome->error);
			return;
		}
		for (int i = 0; i < win.scene->npeople; i++) { // who is here
			struct person *from = &win.scene->people[i], *to = scene_person(win.chrome, from->id);
			memcpy(to->name, from->name, sizeof(to->name));
			memcpy(to->as, from->as, sizeof(to->as));
			to->color = from->color;
			to->agent = from->agent;
			to->away = from->away;
			to->typing = from->typing;
		}
		scene_size(win.chrome, win.w, win.h);
	}
	struct str line = {0};
	str_fmt(&line, "{\"op\":\"settings\",\"value\":{\"now\":%s}}", json);
	scene_tell(win.chrome, line.s);
	free(line.s);
	/* How much room it wants below the widget: it says so itself, in points. */
	win.below = wants(json, "\"below\": ");
	win.wide = wants(json, "\"wide\": ");
	sizes();
}

/* ---- a new version of it, or another widget ---- */

static char called[200]; // what somebody calls it, whatever it says itself (see 'N')

static void title(void) { // it is called what it says it is
	if (!win.toplevel || win.options->app) return;
	if (called[0]) xdg_toplevel_set_title(win.toplevel, called);
	if (called[0] || !win.scene->meta) return;
	JSContext *ctx = win.scene->ctx;
	JSValue m = JS_ParseJSON(ctx, win.scene->meta, strlen(win.scene->meta), "meta"), name = JS_GetPropertyStr(ctx, m, "name");
	const char *s = JS_IsString(name) ? JS_ToCString(ctx, name) : NULL;
	if (s) {
		char most[120];
		snprintf(most, sizeof(most), "%s", s);
		for (int n = strlen(most); n == sizeof(most) - 1 && n > 0 && (most[n - 1] & 0x80); n--) most[n - 1] = '\0'; // (no half letters)
		xdg_toplevel_set_title(win.toplevel, most);
		JS_FreeCString(ctx, s);
	}
	JS_FreeValue(ctx, name);
	JS_FreeValue(ctx, m);
}

static bool load(const char *source) {
	struct scene *old = win.scene, *new = scene_new(win.prelude, win.options->app);
	new->hooks = (struct hooks){win.options->app ? say_chrome : say_widget, shape, chrome_copy, chrome_paste, tip, named, new};
	float w = 300, h = 200;
	if (scene_load(new, source, "widget.jsx")) meta_read(new, &w, &h, &new->clear);
	if (old) { // it goes on with what is in it by now, and not with what it once began with
		scene_save(old);
		char *held = scene_held(old);
		if (held) {
			free(win.start);
			win.start = held;
		}
	}
	if (win.start) scene_start(new, win.start);
	if (old) { // the same people are in it
		for (int i = 0; i < old->npeople; i++) {
			struct person *from = &old->people[i], *to = scene_person(new, from->id);
			memcpy(to->name, from->name, sizeof(to->name));
			memcpy(to->as, from->as, sizeof(to->as));
			to->color = from->color;
			to->agent = from->agent;
			to->away = from->away;
			to->typing = from->typing;
			to->in = from->in;
			to->x = from->x;
			to->y = from->y;
			scene_known(new, to);
		}
		none_named(old);
		scene_free(old);
	}
	win.scene = new;
	title();
	if (!win.resized) {
		win.cw = w;
		win.ch = h;
	}
	return !new->error;
}

/* ---- the hub ---- */

static cairo_status_t png_to(void *to, const unsigned char *data, unsigned n) {
	str_add(to, (const char *)data, n);
	return CAIRO_STATUS_SUCCESS;
}

static void base64(struct str *to, const char *data, size_t n) {
	static const char digits[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	for (size_t i = 0; i < n; i += 3) {
		uint32_t v = 0;
		for (int k = 0; k < 3; k++) v = v << 8 | (i + k < n ? (unsigned char)data[i + k] : 0);
		char four[4];
		for (int k = 0; k < 4; k++) four[k] = i + k <= n ? digits[v >> (18 - 6 * k) & 63] : '=';
		str_add(to, four, 4);
	}
}

/* What there is to be seen of it now, without what is around it: for a list of all of them. */
static void picture(const char *size) {
	float w = 0, h = 0;
	if (sscanf(size, "%f %f", &w, &h) != 2 || !(w >= 8 && h >= 8 && w <= 2000 && h <= 2000)) return;
	float k = fminf(fminf(w / win.cw, h / win.ch), 2);
	cairo_surface_t *surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, ceilf(win.cw * k), ceilf(win.ch * k));
	cairo_t *cr = cairo_create(surface);
	cairo_rectangle_int_t all = {0, 0, ceilf(win.cw), ceilf(win.ch)};
	const float round_[4] = {ROUND, ROUND, ROUND, ROUND};
	cairo_scale(cr, k, k);
	paint_card(cr, win.cw, win.ch, ROUND, win.scene->clear || !win.scene->root);
	if (!win.scene->error) {
		if (!win.scene->clear) rounded(cr, 0, 0, win.cw, win.ch, round_);
		else cairo_rectangle(cr, 0, 0, win.cw, win.ch);
		cairo_clip(cr);
		scene_paint(win.scene, cr, &all, PART_ALL);
	}
	cairo_destroy(cr);
	struct str png = {0}, line = {0};
	cairo_surface_write_to_png_stream(surface, png_to, &png);
	cairo_surface_destroy(surface);
	str_puts(&line, "{\"op\":\"picture\",\"data\":\"");
	base64(&line, png.s, png.n);
	str_puts(&line, "\"}");
	hub_line("r", line.s);
	free(png.s);
	free(line.s);
}

/* How it ends if nobody has told it to: the hub writes that number down. */
enum { ENDS_LOST = 5, ENDS_ALONE = 6 };

/* qoo is not there any more, or did not like something and says what. */
static int lost(void) {
	const struct wl_interface *what = NULL;
	uint32_t id = 0;
	wl_display_dispatch_pending(win.display); // (that may be the last that came)
	/* (If nothing could be sent any more, what qoo said before that has not been read yet.) */
	while (!wl_display_get_error(win.display) && wl_display_prepare_read(win.display) == 0) {
		struct pollfd there = {.fd = wl_display_get_fd(win.display), .events = POLLIN};
		if (poll(&there, 1, 0) <= 0 || !(there.revents & POLLIN)) {
			wl_display_cancel_read(win.display);
			break;
		}
		if (wl_display_read_events(win.display) < 0) break;
		wl_display_dispatch_pending(win.display);
	}
	int error = wl_display_get_error(win.display);
	if (error != EPROTO) {
		fprintf(stderr, "widget: its line to qoo is gone: %s\n", strerror(error ? error : EPIPE));
	} else {
		uint32_t code = wl_display_get_protocol_error(win.display, &what, &id);
		fprintf(stderr, "widget: qoo has shown it out: %s#%u, error %u\n", what ? what->name : "something", id, code);
	}
	return ENDS_LOST;
}

static void from_hub(void) {
	char part[65536];
	ssize_t n = read(win.hub, part, sizeof(part));
	if (n < 0 && (errno == EAGAIN || errno == EINTR)) return;
	if (n <= 0) { // it has gone, and so does this: the next one starts it again
		win.quit = true;
		win.why = ENDS_ALONE;
		return;
	}
	str_add(&win.in, part, n);
	size_t at = 0;
	while (at < win.in.n) {
		char *line = win.in.s + at, *end = memchr(line, '\n', win.in.n - at);
		if (!end) break;
		size_t next = end + 1 - win.in.s, more = 0;
		if (line[0] == 'I' || line[0] == 'L' || line[0] == 'M') {
			more = strtoul(line + 1, NULL, 10);
			if (win.in.n - next < more) break;
		}
		*end = '\0';
		switch (line[0]) {
		case '{':
			scene_tell(win.scene, line);
			break;
		case 'I': { // I SIZE URL, and a picture
			char *url = strchr(line + 2, ' ');
			if (url) {
				image_fill(url + 1, win.in.s + next, more);
				win.scene->dirty = true;
				if (win.chrome) win.chrome->dirty = true;
			}
			break;
		}
		case 'L': { // L SIZE, and what it is from now on
			char *source = strndup(win.in.s + next, more);
			load(source);
			free(source);
			win.was_error = false; // (it is another one)
			sizes();
			if (win.shown) report("loaded");
			break;
		}
		case 'M': { // M SIZE, and what there is in its menu
			char *items = strndup(win.in.s + next, more);
			if (win.widget) qoo_widget_v1_set_menu(win.widget, items);
			free(items);
			break;
		}
		case 'N': // N NAME, or nothing: as it says itself
			snprintf(called, sizeof(called), "%s", line[1] ? line + 2 : "");
			title();
			break;
		case 'S': // what it starts with
			free(win.start);
			win.start = strdup(line + 1);
			scene_start(win.scene, win.start);
			win.scene->dirty = true;
			break;
		case 'F': // refresh the gallery only when the compositor wants a frame
			win.asked_frame = true;
			if (!win.frame) commit_frame();
			break;
		case 'P': // are you there?
			hub_line("r", "{\"op\":\"pong\"}");
			break;
		case 'B':
			chrome_tell(line + 1);
			break;
		case 'T': { // T dark|light COLOUR
			char mode[16] = "", color[32] = "";
			sscanf(line + 1, "%15s %31s", mode, color);
			theme_set(win.chrome, color, !strcmp(mode, "light"));
			win.scene->recolored = true;
			if (win.chrome) win.chrome->recolored = true;
			win.scene->dirty = true;
			if (win.chrome) win.chrome->dirty = true;
			everything_again();
			break;
		}
		case 'R':
			report("report");
			break;
		case 'V': // V WIDTH HEIGHT: how does it look now? (no larger than that)
			picture(line + 1);
			break;
		case 'Q':
			win.quit = true;
			break;
		}
		at = next + more;
	}
	memmove(win.in.s, win.in.s + at, win.in.n - at);
	win.in.n -= at;
	if (win.in.room > 1 << 20 && win.in.n < 1 << 16) { // (a picture has come through)
		win.in.s = realloc(win.in.s, win.in.room = 1 << 16);
	}
}

/* ---- people ---- */

#define WITH(who) (&win.with[with_index(who)])
static int with_index(uint32_t who) {
	for (int i = 0; i < win.nwith; i++) if (win.with[i].who == who) return i;
	int i = win.nwith < MOST_PEOPLE ? win.nwith++ : MOST_PEOPLE - 1;
	memset(&win.with[i], 0, sizeof(win.with[i]));
	win.with[i].who = who;
	return i;
}

static bool on_chrome(float x, float y) {
	if (!win.chrome || !win.chrome->root) return false;
	if (y > win.ch) return true;
	for (struct node *n = node_at(win.chrome->root, x, y); n && n != win.chrome->root; n = n->parent) {
		if (n->nbg || n->kind == N_EDIT || !JS_IsUndefined(n->on[ON_CLICK])) return true;
	}
	return false;
}

static void tip_hide(void) {
	if (win.tip.text[0] && win.tip.at < 0) everything_again();
	win.tip.text[0] = '\0';
}

static void tip(void *data, struct person *who, struct node *node) {
	const char *text = node ? node->tip : NULL;
	if (!text || !who->in || who->press) {
		if (win.tip.who == who->id) tip_hide();
		return;
	}
	if (!strncmp(win.tip.text, text, sizeof(win.tip.text) - 1)) return;
	tip_hide();
	snprintf(win.tip.text, sizeof(win.tip.text), "%s", text);
	win.tip.who = who->id;
	win.tip.x = node->x + node->w / 2;
	win.tip.y = who->y;
	win.tip.at = now_ms() + 600; // (below 0: it is there)
}

static void shape(void *data, struct person *who, const char *name) {
	if (win.widget) qoo_widget_v1_set_shape(win.widget, who->id, name);
}

static void named(void *data, struct person *who, bool on) {
	if (win.widget && qoo_widget_v1_get_version(win.widget) >= QOO_WIDGET_V1_SET_NAMED_SINCE_VERSION) qoo_widget_v1_set_named(win.widget, who->id, on);
}

static int text_fd(const char *text, size_t n) {
	int fd = memfd_create("qoo-widget-text", MFD_CLOEXEC);
	if (fd >= 0 && write(fd, text, n) != (ssize_t)n) {
		close(fd);
		return -1;
	}
	return fd;
}

static char *own_copy; // without qoo there is no other
static void chrome_copy(void *data, struct person *who, const char *text) {
	size_t n = strlen(text);
	int fd = win.widget ? text_fd(text, n) : -1;
	if (fd >= 0) {
		qoo_widget_v1_copy(win.widget, who->id, fd, n);
		close(fd);
	} else {
		free(own_copy);
		own_copy = strdup(text);
	}
}

static void chrome_paste(void *data, struct person *who) {
	win.paste_chrome = data == win.chrome;
	if (win.widget) qoo_widget_v1_paste(win.widget, who->id);
	else if (own_copy) scene_paste(data, who, own_copy);
}

static void act_motion(uint32_t id, float x, float y) {
	struct person *who = scene_person(win.scene, id);
	bool chrome = on_chrome(x, y), held = who->press || (win.chrome && scene_person(win.chrome, id)->press);
	if (chrome != WITH(id)->chrome && !held) {
		scene_leave(WITH(id)->chrome ? win.chrome : win.scene, scene_person(WITH(id)->chrome ? win.chrome : win.scene, id));
		WITH(id)->chrome = chrome;
	}
	struct scene *scene = WITH(id)->chrome && win.chrome ? win.chrome : win.scene;
	who = scene_person(scene, id);
	scene_enter(scene, who, x, y);
	/* Who takes hold of a button and moves away means the widget, and not the button. */
	if (scene == win.scene && win.widget && !win.options->app && who->press && !who->dragging && who->button == BTN_LEFT &&
			hypotf(x - who->press_x, y - who->press_y) > 8) {
		struct node *n = scene_node(scene, who->press);
		if (n && n->kind != N_EDIT) {
			scene_leave(scene, who);
			qoo_widget_v1_move(win.widget, id);
		}
	}
}

static void act_leave(uint32_t id) {
	scene_leave(win.scene, scene_person(win.scene, id));
	if (win.chrome) scene_leave(win.chrome, scene_person(win.chrome, id));
	WITH(id)->chrome = false;
	if (win.tip.who == id) tip_hide();
}

static uint32_t edges(float x, float y) { // of the widget, where it can be made larger
	const float near = 9;
	uint32_t e = 0;
	if (x < near) e |= XDG_TOPLEVEL_RESIZE_EDGE_LEFT;
	if (x > win.cw - near) e |= XDG_TOPLEVEL_RESIZE_EDGE_RIGHT;
	if (y < near) e |= XDG_TOPLEVEL_RESIZE_EDGE_TOP;
	if (y > win.ch - near && y <= win.ch) e |= XDG_TOPLEVEL_RESIZE_EDGE_BOTTOM;
	/* (A corner is easier to hit than two edges.) */
	const float far = 22;
	if (x > win.cw - far && y > win.ch - far && y <= win.ch) e = XDG_TOPLEVEL_RESIZE_EDGE_BOTTOM_RIGHT;
	return e;
}

static void act_button(uint32_t id, uint32_t button, bool down, uint32_t time) {
	struct scene *scene = WITH(id)->chrome && win.chrome ? win.chrome : win.scene;
	struct person *who = scene_person(scene, id);
	tip_hide();
	if (down && win.chrome) { // the keyboard goes where they press
		struct scene *other = scene == win.chrome ? win.scene : win.chrome;
		WITH(id)->typing_chrome = scene == win.chrome;
		scene_person(other, id)->edit.node = 0;
		scene_damage_all(other);
	}
	uint32_t e = down && button == BTN_LEFT && scene == win.scene && !win.options->app ? edges(who->x, who->y) : 0;
	if (e && who->over) { // something of the widget's own may be right at the edge
		struct node *n = scene_node(scene, who->over);
		if (n && (n->w < win.cw - 4 || n->h < win.ch - 4)) e = 0;
	}
	if (!e && scene_button(scene, who, button, down, time)) return;
	if (!down) return;
	if (button == BTN_LEFT) {
		if (win.widget) {
			if (e) qoo_widget_v1_resize(win.widget, id, e);
			else if (!win.options->app) qoo_widget_v1_move(win.widget, id);
		} else if (win.seat) {
			if (e) xdg_toplevel_resize(win.toplevel, win.seat, win.serial, e);
			else if (!win.options->app) xdg_toplevel_move(win.toplevel, win.seat, win.serial);
		}
	} else if (button == BTN_RIGHT && win.widget && !win.options->app) {
		qoo_widget_v1_menu(win.widget, id);
	}
}

static void act_scroll(uint32_t id, float dx, float dy) {
	struct scene *scene = WITH(id)->chrome && win.chrome ? win.chrome : win.scene;
	scene_scroll(scene, scene_person(scene, id), dx, dy);
}

static void act_focus(uint32_t id, bool on) {
	scene_focus(win.scene, scene_person(win.scene, id), on);
	if (win.chrome) scene_focus(win.chrome, scene_person(win.chrome, id), on);
}

static void act_key(uint32_t id, uint32_t sym, const char *text, uint32_t mods) {
	struct scene *scene = WITH(id)->typing_chrome && win.chrome ? win.chrome : win.scene;
	if (win.chrome && scene == win.scene && scene_person(win.chrome, id)->edit.node) scene = win.chrome;
	tip_hide();
	scene_key(scene, scene_person(scene, id), sym, text, mods);
}

static void act_key_up(uint32_t id, uint32_t sym) { // (whichever of the two it went down in)
	scene_key_up(win.scene, scene_person(win.scene, id), sym);
	if (win.chrome) scene_key_up(win.chrome, scene_person(win.chrome, id), sym);
}

/* With a qoo that does not say when a key comes up: it does when it comes no more. (Of several
 * only the last one does.) */
static void down_for_now(uint32_t id, uint32_t sym) {
	int at = -1;
	for (int i = 0; i < (int)COUNT(win.down); i++) {
		if (win.down[i].until && win.down[i].who == id && win.down[i].sym == sym) {
			win.down[i].until = now_ms() + 120;
			return;
		}
		if (!win.down[i].until) at = i;
	}
	if (at >= 0) win.down[at].who = id, win.down[at].sym = sym, win.down[at].until = now_ms() + 600;
}

static double downs(void) { // when the next of them is over (0: none is down)
	double next = 0, now = now_ms();
	for (int i = 0; i < (int)COUNT(win.down); i++) {
		if (!win.down[i].until) continue;
		if (now >= win.down[i].until) {
			win.down[i].until = 0;
			act_key_up(win.down[i].who, win.down[i].sym);
		} else if (!next || win.down[i].until < next) {
			next = win.down[i].until;
		}
	}
	return next;
}

/* ---- from qoo ---- */

static void q_person(void *data, struct qoo_widget_v1 *w, uint32_t id, const char *name, uint32_t color, uint32_t flags) {
	for (int i = 0; i < 2; i++) {
		struct scene *scene = i ? win.chrome : win.scene;
		if (!scene) continue;
		struct person *p = scene_person(scene, id);
		snprintf(p->name, sizeof(p->name), "%s", name);
		p->color = (struct rgba){(color >> 16 & 255) / 255.f, (color >> 8 & 255) / 255.f, (color & 255) / 255.f, 1};
		p->agent = flags & QOO_WIDGET_V1_FLAG_AGENT;
		p->away = flags & QOO_WIDGET_V1_FLAG_AWAY;
		scene_known(scene, p);
	}
}
static void q_known(void *data, struct qoo_widget_v1 *w, uint32_t id, const char *as) {
	for (int i = 0; i < 2; i++) {
		struct scene *scene = i ? win.chrome : win.scene;
		if (!scene) continue;
		struct person *p = scene_person(scene, id);
		snprintf(p->as, sizeof(p->as), "%s", as);
		scene_known(scene, p);
	}
}
static void q_motion(void *data, struct qoo_widget_v1 *w, uint32_t id, wl_fixed_t x, wl_fixed_t y) {
	act_motion(id, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void q_leave(void *data, struct qoo_widget_v1 *w, uint32_t id) { act_leave(id); }
static void q_button(void *data, struct qoo_widget_v1 *w, uint32_t id, uint32_t time, uint32_t button, uint32_t down) { act_button(id, button, down, time); }
static void q_scroll(void *data, struct qoo_widget_v1 *w, uint32_t id, wl_fixed_t dx, wl_fixed_t dy) {
	act_scroll(id, wl_fixed_to_double(dx), wl_fixed_to_double(dy));
}
static void q_focus(void *data, struct qoo_widget_v1 *w, uint32_t id, uint32_t on) { act_focus(id, on); }
static void q_key(void *data, struct qoo_widget_v1 *w, uint32_t id, uint32_t sym, const char *text, uint32_t mods) {
	act_key(id, sym, text, mods);
	if (win.no_ups) down_for_now(id, sym);
}
static void q_key_up(void *data, struct qoo_widget_v1 *w, uint32_t id, uint32_t sym) { act_key_up(id, sym); }

static void q_gone(void *data, struct qoo_widget_v1 *w, uint32_t id) {
	act_leave(id);
	scene_gone(win.scene, id);
	if (win.chrome) scene_gone(win.chrome, id);
	for (int i = 0; i < win.nwith; i++) if (win.with[i].who == id) win.with[i--] = win.with[--win.nwith];
	for (int i = 0; i < (int)COUNT(win.down); i++) if (win.down[i].who == id) win.down[i].until = 0;
}

static void q_kept(void *data, struct qoo_widget_v1 *w, const char *what) {
	struct str line = {0};
	str_puts(&line, "{\"op\":\"kept\",\"kept\":\"");
	for (const char *p = what; *p; p++) {
		if (*p == '\n') str_puts(&line, "\\n");
		else if ((unsigned char)*p < ' ') continue;
		else {
			if (*p == '"' || *p == '\\') str_puts(&line, "\\");
			str_add(&line, p, 1);
		}
	}
	str_puts(&line, "\"}");
	hub_line("r", line.s);
	free(line.s);
}

static void rescale(float scale) {
	scale = fminf(fmaxf(scale, 0.25f), 6);
	if (!win.viewport && scale != roundf(scale)) return;
	win.fine = scale;
	if (scale_fits()) everything_again();
}
static void q_scale(void *data, struct qoo_widget_v1 *w, uint32_t scale) { rescale(scale / 120.f); }
static void q_chosen(void *data, struct qoo_widget_v1 *w, uint32_t id, const char *what) {
	struct str line = {0};
	str_fmt(&line, "%u {\"op\":\"chosen\",\"what\":\"%.*s\"}", id, (int)strcspn(what, "\"\\\n"), what);
	hub_line("c", line.s);
	free(line.s);
}
static void q_pasted(void *data, struct qoo_widget_v1 *w, uint32_t id, int32_t fd, uint32_t size) {
	if (size > 0 && size <= 1 << 20) {
		char *text = calloc(1, size + 1);
		if (pread(fd, text, size, 0) == (ssize_t)size) {
			struct scene *scene = win.paste_chrome && win.chrome ? win.chrome : win.scene;
			scene_paste(scene, scene_person(scene, id), text);
		}
		free(text);
	}
	close(fd);
}
static const struct qoo_widget_v1_listener qoo_listener = {q_person, q_gone, q_motion, q_leave, q_button, q_scroll, q_focus, q_key, q_scale, q_chosen, q_pasted, q_kept,
	q_key_up, q_known};

/* ---- from any other compositor: one person, with a seat ---- */

static void p_enter(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s, wl_fixed_t x, wl_fixed_t y) {
	win.serial = serial;
	act_motion(1, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void p_leave(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) { act_leave(1); }
static void p_motion(void *data, struct wl_pointer *p, uint32_t time, wl_fixed_t x, wl_fixed_t y) {
	act_motion(1, wl_fixed_to_double(x), wl_fixed_to_double(y));
}
static void p_button(void *data, struct wl_pointer *p, uint32_t serial, uint32_t time, uint32_t button, uint32_t down) {
	win.serial = serial;
	act_button(1, button, down, time);
}
static void p_axis(void *data, struct wl_pointer *p, uint32_t time, uint32_t axis, wl_fixed_t v) {
	float d = wl_fixed_to_double(v) * 2.5f;
	act_scroll(1, axis ? d : 0, axis ? 0 : d);
}
static void p_frame(void *data, struct wl_pointer *p) {}
static void p_source(void *data, struct wl_pointer *p, uint32_t source) {}
static void p_stop(void *data, struct wl_pointer *p, uint32_t time, uint32_t axis) {}
static void p_discrete(void *data, struct wl_pointer *p, uint32_t axis, int32_t n) {}
static const struct wl_pointer_listener pointer_listener = {p_enter, p_leave, p_motion, p_button, p_axis, p_frame, p_source, p_stop, p_discrete};

static void k_keymap(void *data, struct wl_keyboard *k, uint32_t format, int32_t fd, uint32_t size) {
	char *map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
	if (map != MAP_FAILED) {
		win.keymap = xkb_keymap_new_from_string(win.xkb, map, XKB_KEYMAP_FORMAT_TEXT_V1, 0);
		win.keys = win.keymap ? xkb_state_new(win.keymap) : NULL;
		munmap(map, size);
	}
	close(fd);
}
static void k_enter(void *data, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) { act_focus(1, true); }
static void k_leave(void *data, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) {
	win.repeat_at = 0;
	act_focus(1, false);
}
static void k_key(void *data, struct wl_keyboard *k, uint32_t serial, uint32_t time, uint32_t key, uint32_t down) {
	if (!win.keys) return;
	uint32_t sym = xkb_state_key_get_one_sym(win.keys, key + 8);
	if (!down) {
		if (sym == win.repeat_sym) win.repeat_at = 0;
		act_key_up(1, sym);
		return;
	}
	char text[16] = "";
	xkb_state_key_get_utf8(win.keys, key + 8, text, sizeof(text));
	uint32_t mods = (xkb_state_mod_name_is_active(win.keys, XKB_MOD_NAME_SHIFT, XKB_STATE_MODS_EFFECTIVE) > 0 ? MOD_SHIFT : 0) |
		(xkb_state_mod_name_is_active(win.keys, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_EFFECTIVE) > 0 ? MOD_CTRL : 0) |
		(xkb_state_mod_name_is_active(win.keys, XKB_MOD_NAME_ALT, XKB_STATE_MODS_EFFECTIVE) > 0 ? MOD_ALT : 0);
	win.repeat_sym = sym;
	win.repeat_mods = mods;
	memcpy(win.repeat_text, text, sizeof(text));
	win.repeat_at = now_ms() + 450;
	act_key(1, sym, text, mods);
}
static void k_mods(void *data, struct wl_keyboard *k, uint32_t serial, uint32_t a, uint32_t b, uint32_t c, uint32_t group) {
	if (win.keys) xkb_state_update_mask(win.keys, a, b, c, 0, 0, group);
}
static void k_repeat(void *data, struct wl_keyboard *k, int32_t rate, int32_t delay) {}
static const struct wl_keyboard_listener keyboard_listener = {k_keymap, k_enter, k_leave, k_key, k_mods, k_repeat};

static void s_caps(void *data, struct wl_seat *seat, uint32_t caps) {
	if (win.qoo) return;
	if (caps & WL_SEAT_CAPABILITY_POINTER && !win.pointer) {
		win.pointer = wl_seat_get_pointer(seat);
		wl_pointer_add_listener(win.pointer, &pointer_listener, NULL);
	}
	if (caps & WL_SEAT_CAPABILITY_KEYBOARD && !win.keyboard) {
		win.xkb = xkb_context_new(XKB_CONTEXT_NO_DEFAULT_INCLUDES);
		win.keyboard = wl_seat_get_keyboard(seat);
		wl_keyboard_add_listener(win.keyboard, &keyboard_listener, NULL);
	}
}
static void s_name(void *data, struct wl_seat *seat, const char *name) {}
static const struct wl_seat_listener seat_listener = {s_caps, s_name};

/* ---- the window ---- */

static void shell_ping(void *data, struct xdg_wm_base *shell, uint32_t serial) { xdg_wm_base_pong(shell, serial); }
static const struct xdg_wm_base_listener shell_listener = {shell_ping};

static void x_configure(void *data, struct xdg_surface *xdg, uint32_t serial) {
	xdg_surface_ack_configure(xdg, serial);
	win.configured = true;
	if (win.asked_w > 0 && win.asked_h > 0 && (win.asked_w != win.w || win.asked_h != win.h)) {
		if (win.asked_w != win.w) win.cw = win.asked_w;
		win.ch = win.asked_h - win.below;
		win.resized = true;
		sizes();
		win.size_at = now_ms() + 700; // (once it stays so, the hub hears of it)
	}
	win.asked_w = win.asked_h = 0;
}
static const struct xdg_surface_listener xdg_listener = {x_configure};

static void t_configure(void *data, struct xdg_toplevel *t, int32_t w, int32_t h, struct wl_array *states) {
	win.asked_w = w;
	win.asked_h = h;
}
static void t_close(void *data, struct xdg_toplevel *t) {
	hub_line("c", "0 {\"op\":\"closed\"}");
	win.quit = true;
}
static void t_bounds(void *data, struct xdg_toplevel *t, int32_t w, int32_t h) {}
static void t_can(void *data, struct xdg_toplevel *t, struct wl_array *caps) {}
static const struct xdg_toplevel_listener toplevel_listener = {t_configure, t_close, t_bounds, t_can};

static void f_scale(void *data, struct wp_fractional_scale_v1 *f, uint32_t scale) {
	if (!win.widget) rescale(scale / 120.f); // (qoo says it itself, and with how near one is)
	else if (!win.shown) rescale(scale / 120.f);
}
static const struct wp_fractional_scale_v1_listener scale_listener = {f_scale};

static void global(void *data, struct wl_registry *reg, uint32_t name, const char *interface, uint32_t version) {
#define TAKE(what, to, v) else if (!strcmp(interface, what##_interface.name)) to = wl_registry_bind(reg, name, &what##_interface, version < v ? version : v)
	if (0) ;
	TAKE(wl_compositor, win.compositor, 5);
	TAKE(wl_shm, win.shm, 1);
	TAKE(xdg_wm_base, win.shell, 4);
	TAKE(wp_viewporter, win.viewporter, 1);
	TAKE(wp_fractional_scale_manager_v1, win.scales, 1);
	TAKE(zxdg_decoration_manager_v1, win.decorations, 1);
	TAKE(qoo_widget_manager_v1, win.qoo, 2);
	else if (!strcmp(interface, wl_seat_interface.name) && !win.seat) {
		win.seat = wl_registry_bind(reg, name, &wl_seat_interface, version < 5 ? version : 5);
	}
}
static void global_gone(void *data, struct wl_registry *reg, uint32_t name) {}
static const struct wl_registry_listener registry_listener = {global, global_gone};

int window_run(struct options *options, const char *prelude, const char *chrome) {
	win.options = options;
	win.prelude = prelude;
	win.chrome_js = chrome;
	win.hub = options->hub;
	win.resized = options->w > 0;
	win.cw = options->w;
	win.ch = options->h;
	win.display = wl_display_connect(NULL);
	if (!win.display) {
		fprintf(stderr, "qoo-widget: there is no Wayland compositor here (WAYLAND_DISPLAY)\n");
		return 1;
	}
	struct wl_registry *registry = wl_display_get_registry(win.display);
	wl_registry_add_listener(registry, &registry_listener, NULL);
	wl_display_roundtrip(win.display);
	if (!win.compositor || !win.shm || !win.shell) {
		fprintf(stderr, "qoo-widget: this compositor cannot show windows\n");
		return 1;
	}
	if (!options->open && !sandbox(options->assets)) return 1;
	xdg_wm_base_add_listener(win.shell, &shell_listener, NULL);
	if (win.seat && !win.qoo) wl_seat_add_listener(win.seat, &seat_listener, NULL);

	struct str start = {0};
	str_fmt(&start, "{\"store\":%s,\"settings\":%s}", options->store, options->settings);
	win.start = start.s;
	load(options->source ? options->source : "export const widget = {name: \"Widget\", size: [320, 220]}; export default () => null");
	sizes();
	win.surface = wl_compositor_create_surface(win.compositor);
	win.xdg = xdg_wm_base_get_xdg_surface(win.shell, win.surface);
	xdg_surface_add_listener(win.xdg, &xdg_listener, NULL);
	win.toplevel = xdg_surface_get_toplevel(win.xdg);
	xdg_toplevel_add_listener(win.toplevel, &toplevel_listener, NULL);
	const char *id = getenv("QOO_WIDGET_ID"), *title = getenv("QOO_WIDGET_TITLE");
	char app[200];
	snprintf(app, sizeof(app), options->framed ? "qoo.widgets" : "qoo.widget.%s", id ? id : "one");
	xdg_toplevel_set_app_id(win.toplevel, app);
	xdg_toplevel_set_title(win.toplevel, title ? title : "Widget");
	xdg_toplevel_set_min_size(win.toplevel, 48, 48);
	if (win.qoo) {
		win.widget = qoo_widget_manager_v1_get_widget(win.qoo, win.toplevel);
		qoo_widget_v1_add_listener(win.widget, &qoo_listener, NULL);
		win.no_ups = qoo_widget_v1_get_version(win.widget) < QOO_WIDGET_V1_KEY_UP_SINCE_VERSION;
		const char *kept = getenv("QOO_WIDGET_KEPT"); // (where it was, or is to come)
		if (kept) qoo_widget_v1_restore(win.widget, kept);
	}
	if (win.decorations) { // (an app of ours is a window like any other; what lies on the desktop has nothing around it)
		zxdg_toplevel_decoration_v1_set_mode(zxdg_decoration_manager_v1_get_toplevel_decoration(win.decorations, win.toplevel),
			options->app ? ZXDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE : ZXDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE);
	}
	if (win.viewporter) win.viewport = wp_viewporter_get_viewport(win.viewporter, win.surface);
	if (win.scales) wp_fractional_scale_v1_add_listener(wp_fractional_scale_manager_v1_get_fractional_scale(win.scales, win.surface), &scale_listener, NULL);
	wl_surface_commit(win.surface);

	while (!win.quit) {
		if (wl_display_dispatch_pending(win.display) < 0) break;
		double up_at = win.no_ups ? downs() : 0;
		draw();
		// Even without damage, let the compositor pace animation and pause it out of sight.
		if (win.shown && !win.frame && (wants_frame(win.scene) || wants_frame(win.chrome))) commit_frame();
		if (wl_display_flush(win.display) < 0 && errno != EAGAIN) break;
		/* How long it can sleep. */
		double now = now_ms(), wait = 0;
		if (!win.scene->error) wait = sooner(wait, scene_next(win.scene));
		if (win.chrome) wait = sooner(wait, scene_next(win.chrome));
		if (unseen_at() > 0) wait = sooner(wait, fmax(unseen_at() - now, 1));
		if (win.repeat_at > 0) wait = sooner(wait, fmax(win.repeat_at - now, 1));
		if (win.size_at > 0) wait = sooner(wait, fmax(win.size_at - now, 1));
		if (up_at > 0) wait = sooner(wait, fmax(up_at - now, 1));
		if (win.tip.text[0] && win.tip.at > 0) wait = sooner(wait, fmax(win.tip.at - now, 1));
		if (!!win.scene->error != win.was_error && !win.frame) wait = 1; // (that went wrong just now)
		struct pollfd fds[2] = {{.fd = wl_display_get_fd(win.display), .events = POLLIN}, {.fd = win.hub, .events = POLLIN}};
		while (wl_display_prepare_read(win.display) != 0) wl_display_dispatch_pending(win.display);
		int n = poll(fds, win.hub >= 0 ? 2 : 1, wait > 0 ? (int)ceil(fmin(wait, 3600e3)) : -1);
		if (fds[0].revents & POLLIN) wl_display_read_events(win.display);
		else wl_display_cancel_read(win.display);
		if (fds[0].revents & (POLLERR | POLLHUP)) break;
		if (n > 0 && win.hub >= 0 && fds[1].revents) from_hub();
		wl_display_dispatch_pending(win.display);
		scene_wake(win.scene, win.frame_ready);
		if (win.chrome) scene_wake(win.chrome, win.frame_ready);
		win.frame_ready = false;
		now = now_ms();
		if (win.repeat_at > 0 && now >= win.repeat_at) {
			win.repeat_at = now + 33;
			act_key(1, win.repeat_sym, win.repeat_text, win.repeat_mods);
		}
		if (win.size_at > 0 && now >= win.size_at) {
			char line[100];
			snprintf(line, sizeof(line), "{\"op\":\"size\",\"w\":%d,\"h\":%d}", (int)win.cw, (int)win.ch);
			hub_line("r", line);
			win.size_at = 0;
		}
		if (win.tip.text[0] && win.tip.at > 0 && now >= win.tip.at) {
			win.tip.at = -1;
			everything_again();
		}
	}
	scene_save(win.scene);
	return win.quit ? win.why : lost();
}
