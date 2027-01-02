/*
 * qoo-widget FILE: runs one widget.
 *
 *   --shot OUT.png   draw it once, without a window, and write a picture of it
 *   --check          run it for a moment and say what is wrong with it, as JSON
 *   --sample         with what the file has put ready to be looked at (`sample`)
 *   --size WxH, --scale N, --light, --store JSON, --settings JSON
 *   --hub FD         the hub, which gets it what it asks for (see ../hub)
 */
#include <fontconfig/fontconfig.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "rt.h"

char *game_js;
static const char *assets = "/opt/qoo-widgets/share"; // (where they are in the container)

/* In a bundle they are beside it. */
static void assets_find(void) {
	static char beside[4096];
	const char *said = getenv("QOO_WIDGETS_SHARE");
	ssize_t n = readlink("/proc/self/exe", beside, sizeof(beside) - 64);
	if (said) {
		assets = said;
	} else if (n > 0) {
		beside[n] = 0;
		char *end = strrchr(beside, '/');
		strcpy(end ? end : beside, "/../share/qoo-widgets");
		if (!access(beside, R_OK)) assets = beside;
	}
}

void theme_set(struct scene *scene, const char *accent, bool light) {
	theme.light = light;
	struct rgba c;
	if (scene && accent && accent[0] && strcmp(accent, "accent") && color_parse(accent, &c)) scene->accent = c;
}

/* What the file asks for, of a few things that are needed before it is drawn. */
bool meta_read(struct scene *scene, float *w, float *h, bool *clear) {
	if (!scene->meta) return false;
	JSContext *ctx = scene->ctx;
	JSValue m = JS_ParseJSON(ctx, scene->meta, strlen(scene->meta), "meta");
	JSValue size = JS_GetPropertyStr(ctx, m, "size"), accent = JS_GetPropertyStr(ctx, m, "accent"), look = JS_GetPropertyStr(ctx, m, "look");
	if (JS_IsArray(size)) {
		float *to[] = {w, h};
		for (int i = 0; i < 2; i++) {
			double d = 0;
			JSValue v = JS_GetPropertyUint32(ctx, size, i);
			if (!JS_ToFloat64(ctx, &d, v) && d >= 24 && d <= 4000) *to[i] = d;
			JS_FreeValue(ctx, v);
		}
	}
	const char *s = JS_IsString(accent) ? JS_ToCString(ctx, accent) : NULL;
	if (s) {
		theme_set(scene, s, theme.light);
		JS_FreeCString(ctx, s);
	}
	s = JS_IsString(look) ? JS_ToCString(ctx, look) : NULL;
	*clear = s && !strcmp(s, "clear");
	if (s) JS_FreeCString(ctx, s);
	JS_FreeValue(ctx, look);
	JS_FreeValue(ctx, accent);
	JS_FreeValue(ctx, size);
	JS_FreeValue(ctx, m);
	return true;
}

/* If there is too little memory it is this that goes, and not what somebody works with. */
static void expendable(void) {
	FILE *f = fopen("/proc/self/oom_score_adj", "w");
	if (!f) return;
	fputs("900", f);
	fclose(f);
}

static cairo_status_t png_out(void *file, const unsigned char *data, unsigned n) {
	return fwrite(data, 1, n, file) == n ? CAIRO_STATUS_SUCCESS : CAIRO_STATUS_WRITE_ERROR;
}

struct out {
	int fd;
	bool asked; // it has said something: an answer may come
};

static void say_out(void *data, const char *line) {
	struct out *to = data;
	int fd = to->fd;
	if (fd < 0) return;
	to->asked = true;
	struct str out = {0};
	str_puts(&out, "w 0 ");
	for (const char *p = line; *p; p++) str_add(&out, *p == '\n' || *p == '\r' ? " " : p, 1); // (one line is one thing)
	str_puts(&out, "\n");
	for (size_t at = 0; at < out.n;) {
		ssize_t n = write(fd, out.s + at, out.n - at);
		if (n <= 0) break;
		at += n;
	}
	free(out.s);
}

/* Without a window: run it until nothing comes any more, or for so long. */
static void settle(struct scene *scene, struct out *to, double ms) {
	int hub = to->fd;
	double frame_at = 0;
	double until = now_ms() + ms, quiet = now_ms() + (hub < 0 ? 0 : 400);
	struct str in = {0};
	for (;;) {
		for (int i = 0; i < 40 && (scene->dirty || scene->smooth) && !scene->error; i++) {
			if (scene->smooth) scene->dirty = true; // (something is on its way: let it arrive)
			scene_update(scene);
			if (scene->smooth) usleep(20000);
		}
		double now = now_ms(), left = fmin(until, quiet) - now;
		if (left <= 0 || scene->error) break;
		double next = scene_next(scene);
		if (!to->asked && !scene->animation && !scene->dirty && (next <= 0 || next > left)) break; // (nothing can come)
		if (scene->animation && !frame_at) frame_at = now + 16; // simulate a screen
		if (frame_at) left = fmin(left, fmax(0, frame_at - now));
		struct pollfd p = {.fd = hub, .events = POLLIN};
		poll(&p, hub >= 0, ceil(next > 0 ? fmin(next, left) : left));
		if (p.revents & POLLIN) {
			char part[65536];
			ssize_t n = read(hub, part, sizeof(part));
			if (n <= 0) break;
			str_add(&in, part, n);
			if (hub_take(&in, scene)) quiet = now_ms() + 400;
		} else if (p.revents) {
			break;
		}
		bool frame = frame_at && now_ms() >= frame_at;
		if (frame) frame_at = 0;
		scene_wake(scene, frame);
	}
	free(in.s);
}

/* What the hub sends: a letter, and what it is about. Uses up what is whole of it. */
int hub_take(struct str *in, struct scene *scene) {
	size_t at = 0;
	int took = 0;
	while (at < in->n) {
		char *line = in->s + at, *end = memchr(line, '\n', in->n - at);
		if (!end) break;
		size_t next = end + 1 - in->s;
		if (line[0] == 'I') { // I SIZE URL, and then the picture
			char *url;
			size_t n = strtoul(line + 1, &url, 10);
			if (in->n - next < n) break;
			*end = '\0';
			while (*url == ' ') url++;
			image_fill(url, in->s + next, n);
			scene->dirty = true;
			next += n;
		} else if (line[0] == '{') {
			*end = '\0';
			scene_tell(scene, line);
		} else if (line[0] == 'S') {
			*end = '\0';
			scene_start(scene, line + 1);
			scene->dirty = true;
		}
		at = next;
		took++;
	}
	memmove(in->s, in->s + at, in->n - at);
	in->n -= at;
	return took;
}

int main(int argc, char **argv) {
	const char *file = NULL, *shot = NULL, *store = "{}", *settings = "{}";
	float w = 300, h = 200, scale = 1, aw = 0, ah = 0;
	bool check = false, free_ = false, sample = false;
	double wait = 0;
	int hub = -1;
	const char *app = NULL;
	assets_find();
	for (int i = 1; i < argc; i++) {
		const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : "";
		if (!strcmp(a, "--shot")) shot = v, i++;
		else if (!strcmp(a, "--check")) check = true;
		else if (!strcmp(a, "--sample")) sample = true;
		else if (!strcmp(a, "--size")) sscanf(v, "%fx%f", &aw, &ah), i++;
		else if (!strcmp(a, "--scale")) scale = atof(v), i++;
		else if (!strcmp(a, "--wait")) wait = atof(v), i++;
		else if (!strcmp(a, "--light")) theme.light = true;
		else if (!strcmp(a, "--store")) store = v, i++;
		else if (!strcmp(a, "--settings")) settings = v, i++;
		else if (!strcmp(a, "--hub")) hub = atoi(v), i++;
		else if (!strcmp(a, "--app")) app = v, i++; // one of our own (js/NAME.jsx), which may tell the hub what to do
		else if (!strcmp(a, "--free")) free_ = true; // (for looking for mistakes: no sandbox)
		else file = a;
	}
	signal(SIGPIPE, SIG_IGN);
	expendable();
	char path[4096];
	const char *js = getenv("QOO_WIDGETS_JS");
	snprintf(path, sizeof(path), "%s/prelude.js", js ? js : assets);
	char *prelude = read_file(path, NULL);
	snprintf(path, sizeof(path), "%s/chrome.jsx", js ? js : assets);
	char *chrome = read_file(path, NULL);
	snprintf(path, sizeof(path), "%s/game.jsx", js ? js : assets);
	game_js = read_file(path, NULL);
	char *source = file ? read_file(file, NULL) : NULL;
	if (app) {
		snprintf(path, sizeof(path), "%s/%s.jsx", js ? js : assets, app);
		source = read_file(path, NULL);
	}
	if (!prelude || (file && !source)) {
		fprintf(stderr, "qoo-widget: cannot read %s\n", prelude ? file : "prelude.js");
		return 1;
	}
	if (!icons_init(assets) || !text_init(assets)) {
		fprintf(stderr, "qoo-widget: no icons or typeface in %s\n", assets);
		return 1;
	}
	if (!shot && !check) {
		struct options options = {.w = aw, .h = ah, .hub = hub, .source = source, .store = store, .settings = settings,
			.assets = assets, .open = free_, .app = app, .framed = app && !strcmp(app, "gallery")};
		return window_run(&options, prelude, chrome);
	}
	FILE *out = shot ? fopen(shot, "wb") : NULL; // (it could not be opened later)
	if (!free_ && !sandbox(assets)) return 1;
	struct scene *scene = scene_new(prelude, false);
	struct out to = {.fd = hub};
	scene->hooks = (struct hooks){.say = say_out, .data = &to};
	if (source && scene_load(scene, source, "widget.jsx")) meta_read(scene, &w, &h, &scene->clear);
	if (aw > 0) w = aw;
	if (ah > 0) h = ah;
	struct str start = {0};
	if (hub >= 0) { // (what is in it comes that way: there can be much of it)
		char part[65536], *end = NULL;
		for (ssize_t n; !end && (n = read(hub, part, sizeof(part))) > 0;) {
			str_add(&start, part, n);
			end = memchr(start.s + start.n - n, '\n', n);
		}
		if (end && start.s[0] == 'S') {
			start.s[0] = ' ';
			*end = '\0'; // (nothing comes after it before something is asked for)
		} else {
			start.n = 0;
			hub = to.fd = -1;
		}
	}
	if (!start.n) str_fmt(&start, "{\"store\":%s,\"settings\":%s,\"still\":true,\"sample\":%s}", store, settings, sample ? "true" : "false");
	scene_start(scene, start.s);
	scene_size(scene, w, h);
	settle(scene, &to, wait > 0 ? wait : hub >= 0 ? 6000 : 1);
	if (out) {
		w = fminf(w, 4000);
		h = fminf(h, 4000);
		scale = fminf(scale, sqrtf(16e6f / (w * h)));
		cairo_surface_t *surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, ceil(w * scale), ceil(h * scale));
		cairo_t *cr = cairo_create(surface);
		cairo_scale(cr, scale, scale);
		paint_card(cr, w, h, 18, scene->clear);
		cairo_rectangle_int_t all = {0, 0, ceilf(w), ceilf(h)};
		const float corners[4] = {18, 18, 18, 18};
		if (!scene->clear) {
			rounded(cr, 0, 0, w, h, corners);
			cairo_clip(cr);
		}
		scene_paint(scene, cr, &all, PART_ALL);
		cairo_destroy(cr);
		cairo_surface_write_to_png_stream(surface, png_out, out);
		cairo_surface_destroy(surface);
		fclose(out);
	}
	char *report = scene_report(scene, check);
	if (check) puts(report);
	else if (scene->error) fprintf(stderr, "%s\n", scene->error);
	bool bad = scene->error;
	free(report);
	scene_free(scene);
	return bad;
}
