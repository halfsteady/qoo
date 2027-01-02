/*
 * A script, and what it draws. The script says what there is to see, as a tree; here that
 * is laid out, compared with what there was, and only what looks different is painted.
 *
 * Several people can be in it at once. Each points at something of their own, and what
 * they do is told to the script with who it was.
 */
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon.h>

#include "ops.h"
#include "rt.h"

#define SLICE_MS 1500    // a script that takes longer than this is stuck
#define MEMORY (48 << 20)
#define NODES 6000

extern struct scene *paint_scene;

/* ---- what a prop is called, and where it goes ---- */

enum prop { P_NONE, P_W, P_H, P_MINW, P_MAXW, P_MINH, P_MAXH, P_FLEX, P_GROW, P_SHRINK, P_SELF, P_ALIGN,
	P_JUSTIFY, P_GAP, P_GAPX, P_GAPY, P_P, P_PX, P_PY, P_PT, P_PR, P_PB, P_PL, P_M, P_MX, P_MY, P_MT, P_MR, P_MB, P_ML,
	P_BG, P_ANGLE, P_RADIUS, P_BORDER, P_BORDERW, P_OPACITY, P_SHADOW, P_TOP, P_RIGHT, P_BOTTOM, P_LEFT, P_WRAP,
	P_COLS, P_FLOW, P_SCROLL, P_CLIP, P_CONTROL, P_RATIO, P_ONCLICK, P_ONHOVER, P_ONDRAG, P_ONMOVE, P_ONCHANGE, P_ONSUBMIT,
	P_ONSCROLL, P_TIP, P_CURSOR, P_DISABLED, P_QUIET, P_LINES, P_CUT, P_FROM, P_LINEHEIGHT, P_NAME, P_SIZE, P_STROKE, P_FILL, P_SRC,
	P_FIT, P_DRAW, P_LIVE, P_VALUE, P_HINT, P_MANY, P_HUG, P_EACH, P_SECRET, P_HEAVY, P_MONO, P_FOCUS, P_FONTSIZE, P_COLOR, P_IGNORE, PROPS };

#define ON(kind) (1 << (kind))
#define ALL 0x3f
#define TYPE (ON(N_TEXT))
static const struct { const char *name; enum prop prop; int kinds; } props[] = {
	{"w", P_W, ALL}, {"width", P_W, ALL}, {"h", P_H, ALL}, {"height", P_H, ALL}, {"minW", P_MINW, ALL}, {"maxW", P_MAXW, ALL},
	{"minWidth", P_MINW, ALL}, {"maxWidth", P_MAXW, ALL}, {"minHeight", P_MINH, ALL}, {"maxHeight", P_MAXH, ALL},
	{"minH", P_MINH, ALL}, {"maxH", P_MAXH, ALL}, {"flex", P_FLEX, ALL}, {"grow", P_GROW, ALL}, {"shrink", P_SHRINK, ALL},
	{"self", P_SELF, ALL}, {"alignSelf", P_SELF, ALL}, {"align", P_ALIGN, ALL}, {"justify", P_JUSTIFY, ALL},
	{"gap", P_GAP, ON(N_BOX)}, {"gapX", P_GAPX, ON(N_BOX)}, {"gapY", P_GAPY, ON(N_BOX)},
	{"p", P_P, ALL}, {"px", P_PX, ALL}, {"py", P_PY, ALL}, {"pt", P_PT, ALL}, {"pr", P_PR, ALL}, {"pb", P_PB, ALL}, {"pl", P_PL, ALL},
	{"m", P_M, ALL}, {"mx", P_MX, ALL}, {"my", P_MY, ALL}, {"mt", P_MT, ALL}, {"mr", P_MR, ALL}, {"mb", P_MB, ALL}, {"ml", P_ML, ALL},
	{"padding", P_P, ALL}, {"margin", P_M, ALL},
	{"bg", P_BG, ALL}, {"background", P_BG, ALL}, {"angle", P_ANGLE, ALL}, {"radius", P_RADIUS, ALL}, {"border", P_BORDER, ALL}, {"borderW", P_BORDERW, ALL},
	{"borderWidth", P_BORDERW, ALL}, {"opacity", P_OPACITY, ALL}, {"shadow", P_SHADOW, ALL},
	{"top", P_TOP, ALL}, {"right", P_RIGHT, ALL}, {"bottom", P_BOTTOM, ALL}, {"left", P_LEFT, ALL},
	{"wrap", P_WRAP, ON(N_BOX)}, {"cols", P_COLS, ON(N_BOX)}, {"flow", P_FLOW, ON(N_BOX)}, {"scroll", P_SCROLL, ON(N_BOX)}, {"clip", P_CLIP, ON(N_BOX)},
	{"control", P_CONTROL, ON(N_BOX)},
	{"ratio", P_RATIO, ALL}, {"aspect", P_RATIO, ALL}, {"onClick", P_ONCLICK, ALL}, {"onHover", P_ONHOVER, ALL}, {"onDrag", P_ONDRAG, ALL},
	{"onMove", P_ONMOVE, ALL}, {"onChange", P_ONCHANGE, ON(N_EDIT)}, {"onSubmit", P_ONSUBMIT, ON(N_EDIT)}, {"onScroll", P_ONSCROLL, ON(N_BOX)},
	{"tip", P_TIP, ALL}, {"title", P_TIP, ALL}, {"cursor", P_CURSOR, ALL}, {"disabled", P_DISABLED, ALL}, {"quiet", P_QUIET, ALL},
	{"lines", P_LINES, TYPE}, {"cut", P_CUT, TYPE}, {"from", P_FROM, ON(N_BOX)}, {"lineHeight", P_LINEHEIGHT, TYPE}, {"name", P_NAME, ON(N_ICON)}, {"size", P_SIZE, ON(N_ICON) | ON(N_BOX) | ON(N_CANVAS) | ON(N_IMAGE)},
	{"stroke", P_STROKE, ON(N_ICON)}, {"fill", P_FILL, ON(N_ICON)}, {"src", P_SRC, ON(N_IMAGE)}, {"fit", P_FIT, ON(N_IMAGE)},
	{"draw", P_DRAW, ON(N_CANVAS)}, {"live", P_LIVE, ON(N_CANVAS)}, {"value", P_VALUE, ON(N_EDIT)}, {"placeholder", P_HINT, ON(N_EDIT)}, {"many", P_MANY, ON(N_EDIT)},
	{"mono", P_MONO, ON(N_EDIT)}, {"hug", P_HUG, ON(N_EDIT)}, {"each", P_EACH, ON(N_EDIT)}, {"secret", P_SECRET, ON(N_EDIT)}, {"heavy", P_HEAVY, ON(N_EDIT)}, {"focus", P_FOCUS, ON(N_EDIT)}, {"fontSize", P_FONTSIZE, ON(N_EDIT)}, {"color", P_COLOR, ON(N_EDIT)},
	/* These have been seen to already (prelude.js). */
	{"key", P_IGNORE, ALL}, {"children", P_IGNORE, ALL}, {"size", P_IGNORE, TYPE}, {"weight", P_IGNORE, TYPE}, {"color", P_IGNORE, TYPE | ON(N_ICON)},
	{"font", P_IGNORE, TYPE | ON(N_EDIT)}, {"strike", P_IGNORE, TYPE}, {"italic", P_IGNORE, TYPE}, {"underline", P_IGNORE, TYPE},
	{"upper", P_IGNORE, TYPE}, {"tabular", P_IGNORE, TYPE},
};

static const char *const kind_names[NKINDS] = {"a box (Col, Row, Box, Grid, Scroll)", "Text", "Icon", "Image", "Canvas", "Input"};

/* ---- small things ---- */

void scene_warn(struct scene *scene, const char *fmt, ...) {
	char line[400];
	va_list args;
	va_start(args, fmt);
	vsnprintf(line, sizeof(line), fmt, args);
	va_end(args);
	if (scene->warned.n > 8000 || (scene->warned.s && strstr(scene->warned.s, line))) return;
	str_fmt(&scene->warned, "%s\n", line);
}

static void fail(struct scene *scene) { // the script has thrown something
	JSContext *ctx = scene->ctx;
	JSValue e = JS_GetException(ctx);
	struct str all = {0};
	const char *what = JS_ToCString(ctx, e);
	str_puts(&all, what ? what : "it stopped");
	if (what) JS_FreeCString(ctx, what);
	JSValue stack = JS_IsObject(e) ? JS_GetPropertyStr(ctx, e, "stack") : JS_UNDEFINED;
	if (JS_IsString(stack)) {
		const char *s = JS_ToCString(ctx, stack);
		/* Where in the widget it was. (Lines of the prelude mean nothing to anybody.) */
		for (const char *line = s; line && *line;) {
			const char *end = strchrnul(line, '\n');
			if (memmem(line, end - line, "widget.jsx", 10)) str_fmt(&all, "\n%.*s", (int)(end - line), line);
			line = *end ? end + 1 : end;
		}
		if (s) JS_FreeCString(ctx, s);
	}
	JS_FreeValue(ctx, stack);
	JS_FreeValue(ctx, e);
	free(scene->error);
	scene->error = all.s;
}

static int stuck(JSContext *ctx, void *data) {
	struct scene *scene = data;
	return scene->slice_until && now_ms() > scene->slice_until;
}

static double began;
static void slice(struct scene *scene, bool on) {
	theme.accent = scene->accent; // (there can be two scenes: what `accent` means is up to each)
	if (on) {
		began = now_ms();
		scene->slice_until = began + SLICE_MS;
	} else {
		scene->slice_until = 0;
		scene->spent += now_ms() - began;
	}
}

static JSValue api_call(struct scene *scene, const char *name, int argc, JSValue *argv) {
	JSValue fn = JS_GetPropertyStr(scene->ctx, scene->api, name);
	JSValue v = JS_Call(scene->ctx, fn, JS_UNDEFINED, argc, argv);
	JS_FreeValue(scene->ctx, fn);
	return v;
}

static void jobs(struct scene *scene) { // promises
	JSContext *ctx;
	for (int i = 0; i < 1000 && JS_IsJobPending(scene->rt); i++) {
		if (JS_ExecutePendingJob(scene->rt, &ctx) < 0) {
			JSValue e = JS_GetException(ctx);
			const char *s = JS_ToCString(ctx, e);
			scene_warn(scene, "in a promise: %s", s ? s : "?");
			if (s) JS_FreeCString(ctx, s);
			JS_FreeValue(ctx, e);
		}
	}
}

/* ---- native: what the prelude may ask for ---- */

static struct scene *of(JSContext *ctx) {
	return JS_GetContextOpaque(ctx);
}

static JSValue n_say(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	struct scene *scene = of(ctx);
	const char *s = JS_ToCString(ctx, argv[0]);
	if (s && scene->hooks.say) scene->hooks.say(scene->hooks.data, s);
	if (s) JS_FreeCString(ctx, s);
	return JS_UNDEFINED;
}

static JSValue n_dirty(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	of(ctx)->dirty = true;
	if (!argc || !JS_ToBool(ctx, argv[0])) of(ctx)->due = true; // (else it is the time of day)
	return JS_UNDEFINED;
}

static JSValue n_frame(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	if (argc && JS_ToBool(ctx, argv[0])) of(ctx)->animation = true;
	else of(ctx)->smooth = true;
	return JS_UNDEFINED;
}

static JSValue n_redraw(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	of(ctx)->redraw = true;
	return JS_UNDEFINED;
}

static JSValue n_now(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	return JS_NewFloat64(ctx, now_ms());
}

static JSValue n_warn(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	const char *s = JS_ToCString(ctx, argv[0]);
	if (s) {
		scene_warn(of(ctx), "%s", s);
		JS_FreeCString(ctx, s);
	}
	return JS_UNDEFINED;
}

static JSValue n_log(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	const char *s = JS_ToCString(ctx, argv[0]);
	if (s) {
		if (getenv("QOO_WIDGET_LOG")) fprintf(stderr, "widget: %s\n", s);
		JS_FreeCString(ctx, s);
	}
	return JS_UNDEFINED;
}

static JSValue n_copy(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	struct scene *scene = of(ctx);
	const char *s = JS_ToCString(ctx, argv[0]);
	/* (Only for somebody who is doing something in it, to what that one has copied.) */
	if (s && scene->acting && scene->hooks.copy) scene->hooks.copy(scene->hooks.data, scene->acting, s);
	if (s) JS_FreeCString(ctx, s);
	return JS_UNDEFINED;
}

/* What can be read on it: white, or nearly black. */
static JSValue n_ink(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	const char *s = JS_ToCString(ctx, argv[0]);
	struct rgba c = {0, 0, 0, 1};
	if (s) {
		color_parse(s, &c);
		JS_FreeCString(ctx, s);
	}
	return JS_NewString(ctx, 0.299f * c.r + 0.587f * c.g + 0.114f * c.b > 0.58f ? "#12141a" : "#ffffff");
}

/* How many minutes a place is ahead of UTC at that time; nothing, if there is no such place. */
static JSValue n_zone(JSContext *ctx, JSValueConst this, int argc, JSValueConst *argv) {
	const char *name = JS_ToCString(ctx, argv[0]);
	double ms = 0;
	JS_ToFloat64(ctx, &ms, argv[1]);
	char path[200], tz[100];
	bool fine = name && name[0] && strlen(name) < 80 && !strstr(name, "..") && name[0] != '/' &&
		strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_+-/") == strlen(name);
	snprintf(path, sizeof(path), "/usr/share/zoneinfo/%s", fine ? name : "");
	snprintf(tz, sizeof(tz), ":%s", fine ? name : "");
	JS_FreeCString(ctx, name);
	FILE *file = fine ? fopen(path, "rb") : NULL;
	char magic[4] = "";
	fine = file && fread(magic, 1, 4, file) == 4 && !memcmp(magic, "TZif", 4);
	if (file) fclose(file);
	if (!fine) return JS_UNDEFINED;
	const char *was = getenv("TZ");
	char *own = was ? strdup(was) : NULL;
	time_t at = fabs(ms) < 8.64e15 ? floor(ms / 1000) : 0;
	struct tm tm;
	setenv("TZ", tz, 1);
	tzset();
	bool known = fabs(ms) < 8.64e15 && localtime_r(&at, &tm);
	long ahead = known ? tm.tm_gmtoff / 60 : 0;
	if (own) setenv("TZ", own, 1);
	else unsetenv("TZ");
	tzset();
	free(own);
	return known ? JS_NewInt32(ctx, ahead) : JS_UNDEFINED;
}

/* The paths of an icon, as a canvas takes them. */
static JSValue n_icon(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	const char *name = JS_ToCString(ctx, argv[0]);
	if (!name) return JS_EXCEPTION;
	const char *path = icon_path(name);
	if (!path) {
		const char *near = icon_near(name);
		scene_warn(of(ctx), "there is no icon \"%s\"%s%s%s", name, near ? ": there is \"" : "", near ? near : "", near ? "\"" : "");
	}
	JS_FreeCString(ctx, name);
	return JS_NewString(ctx, path ? path : "");
}

static JSValue person_js(struct scene *scene, struct person *who);

void scene_named(struct scene *scene, struct person *who, bool on) {
	if (who->named == on || !scene->hooks.named) return;
	who->named = on;
	scene->hooks.named(scene->hooks.data, who, on);
}

/* Whether the widget says itself who this one is, who points at it. */
static JSValue n_named(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	struct scene *scene = of(ctx);
	uint32_t id;
	if (JS_ToUint32(ctx, &id, argv[0])) return JS_EXCEPTION;
	for (int i = 0; i < scene->npeople; i++)
		if (scene->people[i].id == id && scene->people[i].in) scene_named(scene, &scene->people[i], JS_ToBool(ctx, argv[1]) > 0);
	return JS_UNDEFINED;
}

/* Everybody who points at something in it, and where that is. */
static JSValue n_pointers(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	struct scene *scene = of(ctx);
	JSValue all = JS_NewArray(ctx);
	for (int i = 0, n = 0; i < scene->npeople; i++) {
		struct person *who = &scene->people[i];
		if (!who->in) continue;
		JSValue o = JS_NewObject(ctx);
		JS_SetPropertyStr(ctx, o, "by", person_js(scene, who));
		JS_SetPropertyStr(ctx, o, "x", JS_NewFloat64(ctx, who->x));
		JS_SetPropertyStr(ctx, o, "y", JS_NewFloat64(ctx, who->y));
		JS_SetPropertyStr(ctx, o, "down", JS_NewBool(ctx, who->press != 0));
		JS_SetPropertyUint32(ctx, all, n++, o);
	}
	return all;
}

static const JSCFunctionListEntry natives[] = {
	JS_CFUNC_DEF("say", 1, n_say), JS_CFUNC_DEF("dirty", 1, n_dirty), JS_CFUNC_DEF("frame", 0, n_frame),
	JS_CFUNC_DEF("now", 0, n_now), JS_CFUNC_DEF("zone", 2, n_zone), JS_CFUNC_DEF("warn", 1, n_warn), JS_CFUNC_DEF("log", 1, n_log), JS_CFUNC_DEF("copy", 1, n_copy), JS_CFUNC_DEF("ink", 1, n_ink),
	JS_CFUNC_DEF("redraw", 0, n_redraw), JS_CFUNC_DEF("icon", 1, n_icon), JS_CFUNC_DEF("pointers", 0, n_pointers), JS_CFUNC_DEF("named", 2, n_named),
};

/* ---- the 2D context of a canvas ---- */

static struct str *ops;
static float ctx_font[4];

static void op_put(int op) {
	uint8_t b = op;
	if (ops->n < 4 << 20) str_add(ops, (const char *)&b, 1);
}

static void op_num(double v) {
	float f = v;
	if (ops->n < 4 << 20) str_add(ops, (const char *)&f, 4);
}

static void op_text(const char *s) {
	uint32_t n = strlen(s);
	if (ops->n + n > 4 << 20) n = 0;
	str_add(ops, (const char *)&n, 4);
	str_add(ops, s, n);
}

static double arg(JSContext *ctx, int argc, JSValueConst *argv, int i) {
	double v = 0;
	if (i < argc && JS_ToFloat64(ctx, &v, argv[i])) JS_FreeValue(ctx, JS_GetException(ctx));
	return v;
}

static JSValue c_op(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv, int op) {
	if (!ops) return JS_UNDEFINED;
	if (op == OP_ARC || op == OP_ELLIPSE) { // (the last one is a yes or no)
		op_put(op);
		int n = op_args[op];
		for (int i = 0; i < n - 1; i++) op_num(arg(ctx, argc, argv, i));
		op_num(argc >= n ? JS_ToBool(ctx, argv[n - 1]) : 0);
	} else if (op == OP_ROUND) {
		op_put(op);
		for (int i = 0; i < 4; i++) op_num(arg(ctx, argc, argv, i));
		double r[4] = {0};
		if (argc > 4 && JS_IsArray(argv[4])) {
			int64_t n = 0;
			JS_GetLength(ctx, argv[4], &n);
			for (int i = 0; i < 4; i++) {
				JSValue v = n ? JS_GetPropertyUint32(ctx, argv[4], n == 1 ? 0 : n == 2 ? i % 2 : i < n ? i : 1) : JS_UNDEFINED;
				JS_ToFloat64(ctx, &r[i], v);
				JS_FreeValue(ctx, v);
			}
		} else {
			r[0] = r[1] = r[2] = r[3] = arg(ctx, argc, argv, 4);
		}
		for (int i = 0; i < 4; i++) op_num(r[i]);
	} else if (op == OP_TEXT || op == OP_STROKETEXT) {
		const char *s = argc ? JS_ToCString(ctx, argv[0]) : NULL;
		op_put(op);
		for (int i = 1; i < 4; i++) op_num(arg(ctx, argc, argv, i));
		op_text(s ? s : "");
		if (s) JS_FreeCString(ctx, s);
	} else if (op == OP_FILL || op == OP_STROKE) {
		/* (A path of its own can come with it: a text in SVG's way of writing them.) */
		const char *s = argc && JS_IsString(argv[0]) ? JS_ToCString(ctx, argv[0]) : NULL;
		if (s && !strcmp(s, "evenodd")) {
			op = OP_FILL_ODD;
		} else if (s && s[0] && strcmp(s, "nonzero")) {
			op_put(OP_BEGIN);
			op_put(OP_PATH);
			op_text(s);
		}
		if (s) JS_FreeCString(ctx, s);
		op_put(op);
	} else if (op == OP_DASH) {
		op_put(op);
		op_num(0);
		int64_t n = 0;
		if (argc && JS_IsArray(argv[0])) JS_GetLength(ctx, argv[0], &n);
		if (n > 16) n = 16;
		op_num(n);
		for (int i = 0; i < n; i++) {
			double d = 0;
			JSValue v = JS_GetPropertyUint32(ctx, argv[0], i);
			JS_ToFloat64(ctx, &d, v);
			JS_FreeValue(ctx, v);
			op_num(d);
		}
	} else {
		op_put(op);
		for (int i = 0; i < op_args[op]; i++) op_num(arg(ctx, argc, argv, i));
	}
	return JS_UNDEFINED;
}

/* "600 14px sans-serif", "italic 14px mono" */
static void font_parse(const char *s, float out[4]) {
	out[0] = 10, out[1] = 400, out[2] = 0, out[3] = strstr(s, "italic") != NULL;
	if (strstr(s, "bold")) out[1] = 700;
	for (const char *p = s; *p;) {
		if ((*p >= '0' && *p <= '9') || *p == '.') {
			char *end;
			float v = strtof(p, &end);
			if (!strncmp(end, "px", 2) || !strncmp(end, "pt", 2)) out[0] = v;
			else if (v >= 100 && v <= 900) out[1] = v;
			p = end;
		} else {
			p++;
		}
	}
	if (strstr(s, "mono") || strstr(s, "ourier")) out[2] = 1;
	else if (strstr(s, "serif") && !strstr(s, "sans")) out[2] = 2;
	else if (strstr(s, "eorgia") || strstr(s, "imes")) out[2] = 2;
	/* Each size there was stays in the caches of Pango and Cairo, 40 KB or so, until there
	 * are a thousand of them. One that grows or shrinks goes by these: 8, 8.25, … 16, 16.5, … */
	int twice;
	float part = frexpf(out[0], &twice);
	out[0] = ldexpf(roundf(part * 64) / 64, twice);
}

static JSValue c_set(JSContext *ctx, JSValueConst self, JSValueConst value, int op) {
	if (!ops) return JS_UNDEFINED;
	if ((op == OP_FILLCOLOR || op == OP_STROKECOLOR) && JS_IsObject(value)) { // a gradient
		op_put(op == OP_FILLCOLOR ? OP_FILLGRAD : OP_STROKEGRAD);
		JSValue g = JS_GetPropertyStr(ctx, value, "at"), stops = JS_GetPropertyStr(ctx, value, "stops");
		for (int i = 0; i < 7; i++) {
			double d = 0;
			JSValue v = JS_GetPropertyUint32(ctx, g, i);
			JS_ToFloat64(ctx, &d, v);
			JS_FreeValue(ctx, v);
			op_num(d);
		}
		int64_t n = 0;
		if (JS_IsArray(stops)) JS_GetLength(ctx, stops, &n);
		if (n > 32) n = 32;
		op_num(n);
		for (int i = 0; i < n; i++) {
			JSValue stop = JS_GetPropertyUint32(ctx, stops, i);
			JSValue at = JS_GetPropertyUint32(ctx, stop, 0), color = JS_GetPropertyUint32(ctx, stop, 1);
			double d = 0;
			JS_ToFloat64(ctx, &d, at);
			const char *s = JS_ToCString(ctx, color);
			struct rgba c = {1, 1, 1, 1};
			if (s && !color_parse(s, &c)) scene_warn(of(ctx), "there is no colour \"%s\"", s);
			if (s) JS_FreeCString(ctx, s);
			op_num(d);
			op_num(c.r), op_num(c.g), op_num(c.b), op_num(c.a);
			JS_FreeValue(ctx, at);
			JS_FreeValue(ctx, color);
			JS_FreeValue(ctx, stop);
		}
		JS_FreeValue(ctx, g);
		JS_FreeValue(ctx, stops);
		return JS_UNDEFINED;
	}
	const char *s = JS_ToCString(ctx, value);
	if (!s) {
		JS_FreeValue(ctx, JS_GetException(ctx));
		return JS_UNDEFINED;
	}
	switch (op) {
	case OP_FILLCOLOR: case OP_STROKECOLOR: {
		struct rgba c;
		if (!color_parse(s, &c)) {
			scene_warn(of(ctx), "there is no colour \"%s\"", s);
			break;
		}
		op_put(op);
		op_num(c.r), op_num(c.g), op_num(c.b), op_num(c.a);
		break;
	}
	case OP_WIDTH: case OP_ALPHA:
		op_put(op);
		op_num(strtod(s, NULL));
		break;
	case OP_CAP:
		op_put(op);
		op_num(!strcmp(s, "round") ? 1 : !strcmp(s, "square") ? 2 : 0);
		break;
	case OP_JOIN:
		op_put(op);
		op_num(!strcmp(s, "round") ? 1 : !strcmp(s, "bevel") ? 2 : 0);
		break;
	case OP_ALIGN:
		op_put(op);
		op_num(!strcmp(s, "center") ? 1 : !strcmp(s, "right") || !strcmp(s, "end") ? 2 : 0);
		break;
	case OP_BASELINE:
		op_put(op);
		op_num(!strcmp(s, "middle") ? 1 : !strcmp(s, "top") || !strcmp(s, "hanging") ? 2 : !strcmp(s, "bottom") ? 3 : 0);
		break;
	case OP_FONT:
		font_parse(s, ctx_font);
		op_put(op);
		for (int i = 0; i < 4; i++) op_num(ctx_font[i]);
		break;
	}
	JS_FreeCString(ctx, s);
	return JS_UNDEFINED;
}

static JSValue c_get(JSContext *ctx, JSValueConst self, int op) {
	return op == OP_ALPHA || op == OP_WIDTH ? JS_NewInt32(ctx, 1) : JS_NewString(ctx, "");
}

static JSValue c_measure(JSContext *ctx, JSValueConst self, int argc, JSValueConst *argv) {
	const char *s = argc ? JS_ToCString(ctx, argv[0]) : NULL;
	struct run run = {0, s ? strlen(s) : 0, ctx_font[0], ctx_font[1], ctx_font[2], {1, 1, 1, 1}, .italic = ctx_font[3]};
	struct node node = {.kind = N_TEXT, .text = (char *)(s ? s : ""), .runs = &run, .nruns = 1};
	/* (To the point: what is put beside it is.) */
	PangoRectangle box;
	pango_layout_get_extents(text_layout(&node, -1), NULL, &box);
	g_object_unref(node.layout);
	if (s) JS_FreeCString(ctx, s);
	JSValue v = JS_NewObject(ctx);
	JS_SetPropertyStr(ctx, v, "width", JS_NewFloat64(ctx, box.width / (double)PANGO_SCALE));
	JS_SetPropertyStr(ctx, v, "actualBoundingBoxAscent", JS_NewFloat64(ctx, ctx_font[0] * 0.75));
	JS_SetPropertyStr(ctx, v, "actualBoundingBoxDescent", JS_NewFloat64(ctx, ctx_font[0] * 0.22));
	return v;
}

#define DRAWS(name, n, op) JS_CFUNC_MAGIC_DEF(name, n, c_op, op)
#define SETS(name, op) JS_CGETSET_MAGIC_DEF(name, c_get, c_set, op)
static const JSCFunctionListEntry context_2d[] = {
	DRAWS("beginPath", 0, OP_BEGIN), DRAWS("moveTo", 2, OP_MOVE), DRAWS("lineTo", 2, OP_LINE), DRAWS("arc", 6, OP_ARC),
	DRAWS("ellipse", 8, OP_ELLIPSE), DRAWS("arcTo", 5, OP_ARCTO), DRAWS("rect", 4, OP_RECT), DRAWS("roundRect", 5, OP_ROUND),
	DRAWS("bezierCurveTo", 6, OP_CURVE), DRAWS("quadraticCurveTo", 4, OP_QUAD), DRAWS("closePath", 0, OP_CLOSE),
	DRAWS("fill", 0, OP_FILL), DRAWS("stroke", 0, OP_STROKE), DRAWS("fillRect", 4, OP_FILLRECT), DRAWS("strokeRect", 4, OP_STROKERECT),
	DRAWS("clearRect", 4, OP_CLEARRECT), DRAWS("fillText", 4, OP_TEXT), DRAWS("strokeText", 4, OP_STROKETEXT), DRAWS("save", 0, OP_SAVE),
	DRAWS("restore", 0, OP_RESTORE), DRAWS("translate", 2, OP_TRANSLATE), DRAWS("rotate", 1, OP_ROTATE), DRAWS("scale", 2, OP_SCALE),
	DRAWS("transform", 6, OP_MATRIX), DRAWS("setTransform", 6, OP_SETMATRIX), DRAWS("clip", 0, OP_CLIP), DRAWS("setLineDash", 1, OP_DASH),
	JS_CFUNC_DEF("measureText", 1, c_measure),
	SETS("fillStyle", OP_FILLCOLOR), SETS("strokeStyle", OP_STROKECOLOR), SETS("lineWidth", OP_WIDTH), SETS("lineCap", OP_CAP),
	SETS("lineJoin", OP_JOIN), SETS("globalAlpha", OP_ALPHA), SETS("font", OP_FONT), SETS("textAlign", OP_ALIGN), SETS("textBaseline", OP_BASELINE),
};
static const char gradients[] = "(c) => { const g = (...at) => ({ at, stops: [], addColorStop(o, s) { this.stops.push([o, s]); } });"
	"c.createLinearGradient = (x0, y0, x1, y1) => g(0, x0, y0, 0, x1, y1, 0);"
	"c.createRadialGradient = (x0, y0, r0, x1, y1, r1) => g(1, x0, y0, r0, x1, y1, r1);"
	"c.resetTransform = () => c.setTransform(1, 0, 0, 1, 0, 0); return c; }";

/* ---- from the script's tree to ours ---- */

struct node *node_new(enum kind kind) {
	struct node *n = calloc(1, sizeof(*n));
	n->kind = kind;
	n->width.v = n->height.v = n->minw.v = n->maxw.v = n->minh.v = n->maxh.v = AUTO;
	for (int i = 0; i < 4; i++) n->at[i].v = AUTO;
	n->shrink = 1;
	n->opacity = 1;
	n->bg_angle = 180;
	n->size = kind == N_ICON ? 18 : 13.5f;
	n->stroke = 2;
	n->cols = 1;
	n->least = -1;
	n->draw = JS_UNDEFINED;
	for (int i = 0; i < ONS; i++) n->on[i] = JS_UNDEFINED;
	return n;
}

void node_add(struct node *parent, struct node *child) {
	child->parent = parent;
	if (parent->last) parent->last->next = child;
	else parent->first = child;
	parent->last = child;
}

void node_free(JSContext *ctx, struct node *n) {
	if (!n) return;
	for (struct node *c = n->first, *next; c; c = next) {
		next = c->next;
		node_free(ctx, c);
	}
	for (int i = 0; i < ONS; i++) JS_FreeValue(ctx, n->on[i]);
	JS_FreeValue(ctx, n->draw);
	if (n->layout) g_object_unref(n->layout);
	image_drop(n->image);
	free(n->text);
	free(n->runs);
	free(n->ops);
	free(n->hint);
	free(n->tip);
	free(n->cursor);
	free(n);
}

static float to_num(JSContext *ctx, JSValue v) {
	double d = 0;
	if (JS_ToFloat64(ctx, &d, v)) JS_FreeValue(ctx, JS_GetException(ctx));
	return isfinite(d) ? d : 0;
}

static struct length to_length(struct scene *scene, JSValue v, const char *name) {
	if (JS_IsNumber(v)) return (struct length){to_num(scene->ctx, v), false};
	struct length l = {AUTO, false};
	const char *s = JS_ToCString(scene->ctx, v);
	if (!s) return l;
	char *end;
	float f = strtof(s, &end);
	if (!strcmp(s, "full")) l = (struct length){100, true};
	else if (end != s && *end == '%') l = (struct length){f, true};
	else if (end != s && (!*end || !strcmp(end, "px"))) l = (struct length){f, false};
	else if (strcmp(s, "auto")) scene_warn(scene, "%s=\"%s\": it is a number of points, or \"50%%\"", name, s);
	JS_FreeCString(scene->ctx, s);
	return l;
}

static enum place to_place(struct scene *scene, JSValue v, const char *name) {
	static const struct { const char *name; enum place is; } places[] = {{"start", PLACE_START}, {"left", PLACE_START},
		{"top", PLACE_START}, {"flex-start", PLACE_START}, {"center", PLACE_CENTER}, {"middle", PLACE_CENTER}, {"end", PLACE_END},
		{"right", PLACE_END}, {"bottom", PLACE_END}, {"flex-end", PLACE_END}, {"stretch", PLACE_STRETCH}, {"between", PLACE_BETWEEN},
		{"space-between", PLACE_BETWEEN}, {"around", PLACE_AROUND}, {"space-around", PLACE_AROUND}, {"evenly", PLACE_AROUND},
		{"space-evenly", PLACE_AROUND}, {"baseline", PLACE_AROUND}};
	const char *s = JS_ToCString(scene->ctx, v);
	enum place is = PLACE_NONE;
	for (size_t i = 0; s && i < COUNT(places); i++) if (!strcmp(places[i].name, s)) is = places[i].is;
	if (s && !is) scene_warn(scene, "%s=\"%s\": it is start, center, end, stretch, baseline (align) or between (justify)", name, s);
	if (s) JS_FreeCString(scene->ctx, s);
	return is;
}

static struct rgba to_color(struct scene *scene, JSValue v) {
	struct rgba c = {0, 0, 0, 0};
	const char *s = JS_ToCString(scene->ctx, v);
	if (s && !color_parse(s, &c)) scene_warn(scene, "there is no colour \"%s\": use text, dim, faint, accent, surface, raised, line, good, warn, bad or #rrggbb", s);
	if (s) JS_FreeCString(scene->ctx, s);
	return c;
}

static char *to_text(JSContext *ctx, JSValue v) {
	const char *s = JS_ToCString(ctx, v);
	char *copy = s ? strdup(s) : NULL;
	if (s) JS_FreeCString(ctx, s);
	return copy;
}

static uint64_t mix(uint64_t sum, const void *data, size_t n) {
	const uint8_t *p = data;
	while (n--) sum = (sum ^ *p++) * 0x100000001b3ull;
	return sum;
}
#define SEED 0xcbf29ce484222325ull

static void prop_set(struct scene *scene, struct node *n, enum prop p, JSValue v, const char *name) {
	JSContext *ctx = scene->ctx;
	switch (p) {
	case P_W: n->width = to_length(scene, v, name); break;
	case P_H: n->height = to_length(scene, v, name); break;
	case P_MINW: n->minw = to_length(scene, v, name); break;
	case P_MAXW: n->maxw = to_length(scene, v, name); break;
	case P_MINH: n->minh = to_length(scene, v, name); break;
	case P_MAXH: n->maxh = to_length(scene, v, name); break;
	case P_FLEX: case P_GROW: n->grow = JS_IsBool(v) ? JS_ToBool(ctx, v) : to_num(ctx, v); break;
	case P_SHRINK: n->shrink = to_num(ctx, v); break;
	case P_SELF: n->self = to_place(scene, v, name); break;
	case P_ALIGN:
		if (n->kind == N_TEXT) {
			enum place a = to_place(scene, v, name);
			n->halign = a == PLACE_CENTER ? PANGO_ALIGN_CENTER : a == PLACE_END ? PANGO_ALIGN_RIGHT : PANGO_ALIGN_LEFT;
		} else {
			n->align = to_place(scene, v, name);
			if (n->kind == N_EDIT) n->halign = n->align == PLACE_CENTER ? PANGO_ALIGN_CENTER : n->align == PLACE_END ? PANGO_ALIGN_RIGHT : PANGO_ALIGN_LEFT;
		}
		break;
	case P_JUSTIFY: n->justify = to_place(scene, v, name); break;
	case P_GAP: n->gap = n->gap2 = to_num(ctx, v); break;
	case P_GAPX: *(n->flow == FLOW_COL ? &n->gap2 : &n->gap) = to_num(ctx, v); break;
	case P_GAPY: *(n->flow == FLOW_COL ? &n->gap : &n->gap2) = to_num(ctx, v); break;
	case P_P: n->pad[0] = n->pad[1] = n->pad[2] = n->pad[3] = to_num(ctx, v); break;
	case P_PX: n->pad[1] = n->pad[3] = to_num(ctx, v); break;
	case P_PY: n->pad[0] = n->pad[2] = to_num(ctx, v); break;
	case P_PT: case P_PR: case P_PB: case P_PL: n->pad[p - P_PT] = to_num(ctx, v); break;
	case P_M: n->mar[0] = n->mar[1] = n->mar[2] = n->mar[3] = to_num(ctx, v); break;
	case P_MX: n->mar[1] = n->mar[3] = to_num(ctx, v); break;
	case P_MY: n->mar[0] = n->mar[2] = to_num(ctx, v); break;
	case P_MT: case P_MR: case P_MB: case P_ML: n->mar[p - P_MT] = to_num(ctx, v); break;
	case P_BG:
		if (JS_IsArray(v)) {
			int64_t k = 0;
			JS_GetLength(ctx, v, &k);
			for (n->nbg = 0; n->nbg < k && n->nbg < (int)COUNT(n->bg); n->nbg++) {
				JSValue c = JS_GetPropertyUint32(ctx, v, n->nbg);
				n->bg[n->nbg] = to_color(scene, c);
				JS_FreeValue(ctx, c);
			}
		} else {
			n->bg[0] = to_color(scene, v);
			n->nbg = n->bg[0].a > 0;
		}
		break;
	case P_ANGLE: n->bg_angle = to_num(ctx, v); break;
	case P_RADIUS:
		if (JS_IsArray(v)) {
			for (int i = 0; i < 4; i++) {
				JSValue c = JS_GetPropertyUint32(ctx, v, i);
				n->radius[i] = to_num(ctx, c);
				JS_FreeValue(ctx, c);
			}
		} else {
			const char *s = JS_IsString(v) ? JS_ToCString(ctx, v) : NULL;
			float r = s && !strcmp(s, "full") ? 999 : to_num(ctx, v);
			if (s) JS_FreeCString(ctx, s);
			n->radius[0] = n->radius[1] = n->radius[2] = n->radius[3] = fmaxf(r, 0);
		}
		break;
	case P_BORDER:
		n->edge = JS_IsBool(v) ? color_named("line") : to_color(scene, v);
		if (!n->edge_w) n->edge_w = n->edge.a > 0 ? 1 : 0;
		break;
	case P_BORDERW: n->edge_w = to_num(ctx, v); break;
	case P_OPACITY: n->opacity = fminf(fmaxf(to_num(ctx, v), 0), 1); break;
	case P_SHADOW: n->shadow = JS_IsBool(v) ? (JS_ToBool(ctx, v) ? 8 : 0) : fminf(to_num(ctx, v), 40); break;
	case P_TOP: case P_RIGHT: case P_BOTTOM: case P_LEFT: n->at[p - P_TOP] = to_length(scene, v, name); break;
	case P_WRAP: n->wrap = JS_ToBool(ctx, v); break;
	case P_COLS: n->cols = fmaxf(to_num(ctx, v), 1); break;
	case P_FLOW: n->flow = to_num(ctx, v); break;
	case P_SCROLL: n->scroll = JS_ToBool(ctx, v); break;
	case P_CLIP: n->clip = JS_ToBool(ctx, v); break;
	case P_CONTROL: n->control = JS_ToBool(ctx, v); break;
	case P_RATIO: n->ratio = to_num(ctx, v); break;
	case P_ONCLICK: case P_ONHOVER: case P_ONDRAG: case P_ONMOVE: case P_ONCHANGE: case P_ONSUBMIT: case P_ONSCROLL: {
		int which = p - P_ONCLICK;
		if (!JS_IsFunction(ctx, v)) {
			scene_warn(scene, "%s is not a function: %s={() => …}", name, name);
			break;
		}
		JS_FreeValue(ctx, n->on[which]);
		n->on[which] = JS_DupValue(ctx, v);
		break;
	}
	case P_TIP: free(n->tip); n->tip = to_text(ctx, v); break;
	case P_CURSOR: free(n->cursor); n->cursor = to_text(ctx, v); break;
	case P_DISABLED: n->off = JS_ToBool(ctx, v); break;
	case P_QUIET: n->quiet = JS_ToBool(ctx, v); break;
	case P_LINES: n->lines = to_num(ctx, v); break;
	case P_CUT: {
		const char *s = JS_ToCString(ctx, v);
		n->middle = s && !strcmp(s, "middle");
		if (s && !n->middle && strcmp(s, "end")) scene_warn(scene, "cut=\"%s\": it is middle or end", s);
		if (s) JS_FreeCString(ctx, s);
		break;
	}
	case P_FROM: {
		const char *s = JS_ToCString(ctx, v);
		if (s) n->from = mix(SEED, s, strlen(s));
		if (s) JS_FreeCString(ctx, s);
		break;
	}
	case P_LINEHEIGHT: n->line_h = to_num(ctx, v); if (n->line_h > 4) n->line_h = 0; break;
	case P_NAME: {
		const char *s = JS_ToCString(ctx, v);
		n->icon = s ? icon_path(s) : NULL;
		if (s && !n->icon) {
			const char *near = icon_near(s);
			scene_warn(scene, "there is no icon \"%s\"%s%s%s", s, near ? ": there is \"" : "", near ? near : "", near ? "\"" : "");
			n->icon = icon_path("circle");
		}
		if (s) JS_FreeCString(ctx, s);
		break;
	}
	case P_SIZE:
		n->size = to_num(ctx, v);
		if (n->kind != N_ICON) n->width = n->height = (struct length){n->size, false};
		break;
	case P_STROKE: n->stroke = to_num(ctx, v); break;
	case P_FILL: n->fit = JS_ToBool(ctx, v); break;
	case P_SRC: {
		const char *s = JS_ToCString(ctx, v);
		if (s && s[0]) {
			struct image *image = n->image = image_get(s);
			if (!image->surface && image->retry_at >= 0 && scene->hooks.say) {
				double now = now_ms();
				if (now >= image->retry_at) {
					JSValue m = JS_NewObject(ctx);
					if (image->retry_at) JS_SetPropertyStr(ctx, m, "fresh", JS_NewBool(ctx, true));
					image_wait(image, true);
					JS_SetPropertyStr(ctx, m, "op", JS_NewString(ctx, "image"));
					JS_SetPropertyStr(ctx, m, "url", JS_NewString(ctx, s));
					JSValue j = JS_JSONStringify(ctx, m, JS_UNDEFINED, JS_UNDEFINED);
					const char *line = JS_ToCString(ctx, j);
					if (line) scene->hooks.say(scene->hooks.data, line);
					if (line) JS_FreeCString(ctx, line);
					JS_FreeValue(ctx, j);
					JS_FreeValue(ctx, m);
				}
				if (!scene->image_at || image->retry_at < scene->image_at) scene->image_at = image->retry_at;
			}
		}
		if (s) JS_FreeCString(ctx, s);
		break;
	}
	case P_FIT: {
		const char *s = JS_ToCString(ctx, v);
		n->fit = s && (!strcmp(s, "contain") || !strcmp(s, "inside"));
		if (s) JS_FreeCString(ctx, s);
		break;
	}
	case P_DRAW:
		if (JS_IsFunction(ctx, v)) n->draw = JS_DupValue(ctx, v);
		break;
	case P_LIVE: n->live = JS_ToBool(ctx, v); break;
	case P_VALUE: n->text = to_text(ctx, v); n->given = true; break;
	case P_HINT: n->hint = to_text(ctx, v); break;
	case P_MANY: n->many = JS_ToBool(ctx, v); break;
	case P_HUG: n->hug = JS_ToBool(ctx, v); break;
	case P_EACH: n->each = JS_ToBool(ctx, v); break;
	case P_SECRET: n->secret = JS_ToBool(ctx, v); break;
	case P_HEAVY: n->heavy = to_num(ctx, v); break;
	case P_MONO: n->mono = JS_ToBool(ctx, v); break;
	case P_FOCUS: n->focus = JS_ToBool(ctx, v); break;
	case P_FONTSIZE: n->size = to_num(ctx, v); break;
	case P_COLOR:
		n->runs = calloc(1, sizeof(*n->runs));
		n->nruns = 1;
		n->runs[0].color = to_color(scene, v);
		break;
	default: break;
	}
}

static void props_read(struct scene *scene, struct node *n, JSValue from) {
	JSContext *ctx = scene->ctx;
	JSPropertyEnum *own;
	uint32_t count;
	if (JS_GetOwnPropertyNames(ctx, &own, &count, from, JS_GPN_STRING_MASK | JS_GPN_ENUM_ONLY)) return;
	/* (`flow` says what the others mean, and `p` comes before `pt`.) */
	for (int pass = 0; pass < 3; pass++) {
		for (uint32_t i = 0; i < count; i++) {
			size_t k = 0, other = COUNT(props);
			for (; k < COUNT(props); k++) {
				if (scene->atoms[k] != own[i].atom) continue;
				if (props[k].kinds & ON(n->kind)) break;
				other = k;
			}
			enum prop p = k < COUNT(props) ? props[k].prop : P_NONE;
			int when = p == P_FLOW ? 0 : p == P_P || p == P_M || p == P_GAP || p == P_PX || p == P_PY || p == P_MX || p == P_MY || p == P_NONE ? 1 : 2;
			if (when != pass) continue;
			if (p == P_PX || p == P_PY || p == P_MX || p == P_MY) { // (after `p`, before `pt`)
				bool later = false;
				for (uint32_t m = i + 1; m < count; m++) {
					for (size_t q = 0; q < COUNT(props); q++) {
						if (scene->atoms[q] == own[m].atom && (props[q].prop == P_P || props[q].prop == P_M)) later = true;
					}
				}
				if (later) { // put them the right way round
					JSPropertyEnum t = own[i];
					memmove(&own[i], &own[i + 1], (count - i - 1) * sizeof(*own));
					own[count - 1] = t;
					i--;
					continue;
				}
			}
			const char *name = JS_AtomToCString(ctx, own[i].atom);
			if (p == P_NONE) {
				if (other < COUNT(props)) scene_warn(scene, "%s takes no %s", kind_names[n->kind], name);
				else scene_warn(scene, "there is no prop \"%s\" (on %s)", name, kind_names[n->kind]);
			} else if (p != P_IGNORE) {
				JSValue v = JS_GetProperty(ctx, from, own[i].atom);
				if (!JS_IsUndefined(v) && !JS_IsNull(v)) prop_set(scene, n, p, v, name);
				JS_FreeValue(ctx, v);
			}
			JS_FreeCString(ctx, name);
		}
	}
	JS_FreePropertyEnum(ctx, own, count);
	if (n->middle) n->lines = 1;
}

static double prop_num(JSContext *ctx, JSValue o, const char *name) {
	JSValue v = JS_GetPropertyStr(ctx, o, name);
	double d = 0;
	JS_ToFloat64(ctx, &d, v);
	JS_FreeValue(ctx, v);
	return d;
}

/* A whole number from LOW to HIGH, whatever the script says. */
static int prop_int(JSContext *ctx, JSValue o, const char *name, int low, int high) {
	double d = prop_num(ctx, o, name);
	return d >= low && d <= high ? (int)d : low;
}

static bool prop_bool(JSContext *ctx, JSValue o, const char *name) {
	JSValue v = JS_GetPropertyStr(ctx, o, name);
	bool b = JS_ToBool(ctx, v);
	JS_FreeValue(ctx, v);
	return b;
}

static void runs_read(struct scene *scene, struct node *n, JSValue list) {
	JSContext *ctx = scene->ctx;
	int64_t count = 0;
	JS_GetLength(ctx, list, &count);
	if (count > 500) count = 500;
	n->runs = calloc(count ? count : 1, sizeof(*n->runs));
	n->nruns = count;
	struct str text = {0};
	str_puts(&text, "");
	for (int i = 0; i < count; i++) {
		JSValue r = JS_GetPropertyUint32(ctx, list, i), s = JS_GetPropertyStr(ctx, r, "s"), c = JS_GetPropertyStr(ctx, r, "color");
		const char *is = JS_ToCString(ctx, s);
		struct run *run = &n->runs[i];
		run->start = text.n;
		if (is) str_puts(&text, is);
		if (is) JS_FreeCString(ctx, is);
		run->end = text.n;
		run->size = fmaxf(prop_num(ctx, r, "size"), 1);
		run->weight = prop_int(ctx, r, "weight", 0, 1000);
		run->font = prop_int(ctx, r, "font", 0, 2);
		run->strike = prop_bool(ctx, r, "strike");
		run->italic = prop_bool(ctx, r, "italic");
		run->underline = prop_bool(ctx, r, "underline");
		run->tabular = prop_bool(ctx, r, "tabular");
		run->spaced = prop_bool(ctx, r, "spaced");
		run->link = prop_int(ctx, r, "link", 0, 1 << 30);
		run->color = JS_IsUndefined(c) || JS_IsNull(c) ? color_named("text") : to_color(scene, c);
		JS_FreeValue(ctx, c);
		JS_FreeValue(ctx, s);
		JS_FreeValue(ctx, r);
	}
	n->text = text.s;
}

static void tree_read(struct scene *scene, struct node *parent, JSValue list, int *count) {
	JSContext *ctx = scene->ctx;
	int64_t len = 0;
	JS_GetLength(ctx, list, &len);
	for (int i = 0; i < len; i++) {
		if (++*count > NODES) {
			scene_warn(scene, "there is too much in it: only %d parts are drawn", NODES);
			return;
		}
		JSValue o = JS_GetPropertyUint32(ctx, list, i);
		struct node *n = node_new(prop_int(ctx, o, "k", 0, NKINDS - 1));
		JSValue id = JS_GetPropertyStr(ctx, o, "id"), p = JS_GetPropertyStr(ctx, o, "p");
		const char *s = JS_ToCString(ctx, id);
		if (s) {
			n->id = mix(SEED, s, strlen(s));
			JS_FreeCString(ctx, s);
		}
		JSValue r = JS_GetPropertyStr(ctx, o, "r"), c = JS_GetPropertyStr(ctx, o, "c");
		if (n->kind == N_TEXT || n->kind == N_ICON) runs_read(scene, n, r);
		if (JS_IsObject(p)) props_read(scene, n, p);
		if (JS_IsArray(c)) tree_read(scene, n, c, count);
		node_add(parent, n);
		JS_FreeValue(ctx, r);
		JS_FreeValue(ctx, c);
		JS_FreeValue(ctx, p);
		JS_FreeValue(ctx, id);
		JS_FreeValue(ctx, o);
	}
}

/* ---- comparing it with what there was ---- */

struct table { struct node **at; size_t size; };

static void table_add(struct table *t, struct node *n) {
	for (size_t i = n->id & (t->size - 1);; i = (i + 1) & (t->size - 1)) {
		if (!t->at[i]) {
			t->at[i] = n;
			break;
		}
	}
	for (struct node *c = n->first; c; c = c->next) table_add(t, c);
}

static struct node *table_get(struct table *t, uint64_t id) {
	if (!t->size) return NULL;
	for (size_t i = id & (t->size - 1); t->at[i]; i = (i + 1) & (t->size - 1)) {
		if (t->at[i]->id == id) return t->at[i];
	}
	return NULL;
}

static int node_count(struct node *n) {
	int k = 1;
	for (struct node *c = n->first; c; c = c->next) k += node_count(c);
	return k;
}

static uint64_t words_sum(struct node *n) {
	uint64_t sum = mix(SEED, n->text ? n->text : "", n->text ? strlen(n->text) : 0);
	for (int i = 0; i < n->nruns; i++) {
		struct run *r = &n->runs[i];
		sum = mix(sum, &r->start, sizeof(int) * 2);
		sum = mix(sum, &r->size, sizeof(float));
		int v[] = {r->weight, r->font, r->strike, r->italic, r->underline, r->tabular, r->spaced};
		sum = mix(sum, v, sizeof(v));
		sum = mix(sum, &r->color, sizeof(r->color));
	}
	float v[] = {n->lines, n->halign, n->line_h, n->middle};
	return mix(sum, v, sizeof(v));
}

/* What was measured of the same words can be used again. */
static void inherit(struct table *old, struct node *n) {
	struct node *was = table_get(old, n->id);
	if (was && was->kind == n->kind) {
		if ((n->scroll || was->scroll) && n->from == was->from) n->scrolled = was->scrolled; // (that all of it scrolls turns out with its layout only)
		if (n->kind == N_TEXT && was->layout && words_sum(was) == words_sum(n)) {
			n->layout = was->layout;
			n->layout_w = was->layout_w;
			was->layout = NULL;
		}
	}
	for (struct node *c = n->first; c; c = c->next) inherit(old, c);
}

static void sum_up(struct scene *scene, struct node *n, uint64_t above) {
	uint64_t sum = above;
	float box[] = {n->x, n->y, n->w, n->h, n->clip_x, n->clip_y, n->clip_w, n->clip_h, n->edge_w, n->opacity, n->shadow,
		n->bg_angle, n->scroll ? n->scrolled : 0, n->scroll ? n->full : 0, n->pad[0], n->pad[3], n->size, n->stroke, n->fit};
	sum = mix(sum, box, sizeof(box));
	sum = mix(sum, n->radius, sizeof(n->radius));
	sum = mix(sum, n->bg, sizeof(n->bg[0]) * n->nbg);
	if (n->edge_w > 0) sum = mix(sum, &n->edge, sizeof(n->edge));
	if (n->kind == N_TEXT || n->kind == N_ICON || n->kind == N_EDIT) {
		uint64_t w = words_sum(n);
		sum = mix(sum, &w, sizeof(w));
	}
	if (n->kind == N_EDIT) {
		for (int i = n->each ? 0 : -1; i < (n->each ? scene->npeople : 0); i++) {
			const char *text = edit_text(scene, n, i < 0 ? NULL : &scene->people[i]);
			sum = mix(sum, text, strlen(text));
		}
		if (n->hint) sum = mix(sum, n->hint, strlen(n->hint));
		sum = mix(sum, &n->off, 1);
	}
	sum = mix(sum, &n->icon, sizeof(n->icon));
	if (n->image) sum = mix(sum, &n->image->surface, sizeof(void *));
	n->sum = sum; // (what a canvas has drawn is looked at by itself)
	uint64_t in = n->opacity < 1 ? mix(above, &n->opacity, sizeof(float)) : above;
	for (struct node *c = n->first; c; c = c->next) sum_up(scene, c, in);
}

static void damage(struct scene *scene, float x, float y, float w, float h, bool live) {
	cairo_rectangle_int_t r = {floorf(x), floorf(y), 0, 0}, all = {0, 0, ceilf(scene->w), ceilf(scene->h)};
	r.width = ceilf(x + w) - r.x;
	r.height = ceilf(y + h) - r.y;
	if (r.width <= 0 || r.height <= 0) return;
	cairo_region_union_rectangle(scene->damage, &r);
	cairo_region_intersect_rectangle(scene->damage, &all);
	if (live) return;
	cairo_region_union_rectangle(scene->under, &r);
	cairo_region_intersect_rectangle(scene->under, &all);
}

void scene_damage(struct scene *scene, float x, float y, float w, float h) {
	damage(scene, x, y, w, h, false);
}

void scene_damage_all(struct scene *scene) {
	scene_damage(scene, 0, 0, scene->w, scene->h);
}

static void damage_node(struct scene *scene, struct node *n) {
	float more = fmaxf(n->shadow * 2 + 2, n->scroll ? 8 : 0), x = fmaxf(n->x - more, n->clip_x), y = fmaxf(n->y - more, n->clip_y);
	float x2 = fminf(n->x + n->w + more, n->clip_x + n->clip_w), y2 = fminf(n->y + n->h + more, n->clip_y + n->clip_h);
	scene_damage(scene, x, y, x2 - x, y2 - y);
}

static size_t alike(const uint8_t *a, size_t na, const uint8_t *b, size_t nb) { // up to the start of an op
	size_t i = 0, end = na < nb ? na : nb;
	while (i < end) {
		int op = a[i];
		if (op != b[i] || op <= 0 || op >= OPS) return i;
		size_t n = 1;
		if (op_args[op] >= 0) {
			n += op_args[op] * 4;
		} else {
			uint32_t k = 0;
			float f = 0;
			size_t head = op == OP_TEXT || op == OP_STROKETEXT ? 12 : op == OP_DASH ? 4 : op == OP_PATH ? 0 : 28;
			if (i + 1 + head + 4 > end) return i;
			memcpy(&k, a + i + 1 + head, 4);
			memcpy(&f, a + i + 1 + head, 4);
			if ((op == OP_DASH || op == OP_FILLGRAD || op == OP_STROKEGRAD) && !(f >= 0 && f <= 32)) return i; // (it was cut off)
			n += head + 4 + (op == OP_DASH ? (size_t)f * 4 : op == OP_FILLGRAD || op == OP_STROKEGRAD ? (size_t)f * 20 : k);
		}
		if (i + n > end || memcmp(a + i, b + i, n)) return i;
		i += n;
	}
	return i;
}

/* What is to be painted again when a canvas has other things in it than before. */
static void damage_ops(struct scene *scene, struct node *is, const uint8_t *ops, size_t nops) {
	if (is->nops == nops && (!nops || !memcmp(is->ops, ops, nops))) return;
	size_t from = alike(ops, nops, is->ops, is->nops);
	float x1 = 1e9f, y1 = 1e9f, x2 = -1e9f, y2 = -1e9f;
	ops_extents(ops, nops, from, &x1, &y1, &x2, &y2);
	ops_extents(is->ops, is->nops, from, &x1, &y1, &x2, &y2);
	x1 = fmaxf(is->x + x1 - 2, fmaxf(is->x, is->clip_x));
	y1 = fmaxf(is->y + y1 - 2, fmaxf(is->y, is->clip_y));
	x2 = fminf(is->x + x2 + 2, fminf(is->x + is->w, is->clip_x + is->clip_w));
	y2 = fminf(is->y + y2 + 2, fminf(is->y + is->h, is->clip_y + is->clip_h));
	damage(scene, x1, y1, x2 - x1, y2 - y1, is->live);
}

static void compare(struct scene *scene, struct table *old, struct table *new, struct node *was, struct node *is) {
	if (is) {
		struct node *before = table_get(old, is->id);
		bool same = before && before->kind == is->kind && before->sum == is->sum;
		if (!same) {
			damage_node(scene, is);
			if (before) damage_node(scene, before);
		} else if (is->kind == N_CANVAS) {
			damage_ops(scene, is, before->ops, before->nops);
		}
		for (struct node *c = is->first; c; c = c->next) compare(scene, old, new, NULL, c);
	}
	if (was) {
		if (!table_get(new, was->id)) damage_node(scene, was);
		for (struct node *c = was->first; c; c = c->next) compare(scene, old, new, c, NULL);
	}
}

static struct table table_of(struct node *root) {
	struct table t = {0};
	if (!root) return t;
	for (t.size = 64; t.size < (size_t)node_count(root) * 2;) t.size *= 2;
	t.at = calloc(t.size, sizeof(*t.at));
	table_add(&t, root);
	return t;
}

static void canvas_draw(struct scene *scene, struct node *n, JSValue ctx2d) {
	struct str out = {0};
	ops = &out;
	ctx_font[0] = 10, ctx_font[1] = 400, ctx_font[2] = 0, ctx_font[3] = 0;
	JSContext *ctx = scene->ctx;
	JSValue args[] = {n->draw, ctx2d, JS_NewFloat64(ctx, n->w), JS_NewFloat64(ctx, n->h), JS_NewFloat64(ctx, n->x), JS_NewFloat64(ctx, n->y)};
	JSValue v = api_call(scene, "canvas", 6, args);
	if (JS_IsException(v)) fail(scene);
	JS_FreeValue(ctx, v);
	ops = NULL;
	free(n->ops);
	n->ops = (uint8_t *)out.s;
	n->nops = out.n;
}

static void canvases(struct scene *scene, struct table *old, struct node *n, JSValue ctx2d) {
	struct node *was = n->kind == N_CANVAS ? table_get(old, n->id) : NULL;
	bool there = was && was->kind == N_CANVAS && was->ops;
	if (n->kind == N_CANVAS && scene->unseen) n->stale = scene->missed = true;
	/* (The very same function, as useCallback gives it: it draws the same.) */
	if (there && (n->stale || (!was->stale && !n->live && !scene->recolored && was->w == n->w && was->h == n->h &&
			JS_IsStrictEqual(scene->ctx, was->draw, n->draw)))) {
		free(n->ops);
		n->ops = malloc(was->nops + 1);
		memcpy(n->ops, was->ops, was->nops);
		n->nops = was->nops;
	} else if (n->kind == N_CANVAS && !n->stale && !JS_IsUndefined(n->draw) && n->w >= 1 && n->h >= 1) {
		canvas_draw(scene, n, ctx2d);
	}
	for (struct node *c = n->first; c && !scene->error; c = c->next) canvases(scene, old, c, ctx2d);
}

/* Only the canvases that say they are live: nothing else is run or laid out again. */
static void redraw(struct scene *scene, struct node *n, JSValue ctx2d) {
	if (n->live && !JS_IsUndefined(n->draw) && n->w >= 1 && n->h >= 1) {
		uint8_t *was = n->ops;
		size_t size = n->nops;
		n->ops = NULL;
		canvas_draw(scene, n, ctx2d);
		damage_ops(scene, n, was, size);
		free(was);
	}
	for (struct node *c = n->first; c && !scene->error; c = c->next) redraw(scene, c, ctx2d);
}

struct node *scene_node(struct scene *scene, uint64_t id) {
	struct node *n = scene->root;
	while (n) { // (there are few of them, and it is asked for seldom)
		if (n->id == id) return n;
		if (n->first) {
			n = n->first;
			continue;
		}
		while (n && !n->next) n = n->parent;
		if (n) n = n->next;
	}
	return NULL;
}

struct kept *scene_kept(struct scene *scene, uint64_t id, bool make) {
	for (int i = 0; i < scene->nkept; i++) {
		if (scene->kept[i].id == id) return &scene->kept[i];
	}
	if (!make) return NULL;
	scene->kept = realloc(scene->kept, (scene->nkept + 1) * sizeof(*scene->kept));
	struct kept *k = &scene->kept[scene->nkept++];
	*k = (struct kept){.id = id};
	return k;
}

static void edits_settle(struct scene *scene, struct table *old, struct node *n) {
	if (n->kind == N_EDIT) {
		struct kept *k = scene_kept(scene, n->id, false);
		if (k && n->given) k->own = false; // what the widget says of it counts
		if (n->focus && !table_get(old, n->id)) {
			for (int i = 0; i < scene->npeople; i++) {
				if (scene->people[i].typing) scene->people[i].edit = (struct edit){.node = n->id, .caret = n->text ? strlen(n->text) : 0};
			}
		}
	}
	for (struct node *c = n->first; c; c = c->next) edits_settle(scene, old, c);
}

static void look_again(struct scene *scene, struct person *who);
static void drag_on(struct scene *scene, struct person *who);
static void up_to_date(struct scene *scene);

bool scene_update(struct scene *scene) {
	JSContext *ctx = scene->ctx;
	if (scene->missed && !scene->unseen) {
		scene->missed = false;
		scene->dirty = true;
	}
	for (int turn = 0; scene->dirty && !scene->error && turn < 8; turn++) {
		scene->dirty = scene->due = false;
		scene->smooth = false;
		scene->renders++;
		slice(scene, true);
		JSValue list = api_call(scene, "render", 0, NULL);
		if (JS_IsException(list)) {
			fail(scene);
			slice(scene, false);
			scene_damage_all(scene);
			break;
		}
		struct node *root = node_new(N_BOX);
		root->id = 1;
		root->flow = FLOW_STACK;
		int count = 0;
		scene->image_at = 0;
		tree_read(scene, root, list, &count);
		JS_FreeValue(ctx, list);
		struct table old = table_of(scene->root);
		inherit(&old, root);
		edits_settle(scene, &old, root);
		layout_run(root, scene->w, scene->h);
		JSValue ctx2d = JS_GetPropertyStr(ctx, scene->api, "ctx2d");
		canvases(scene, &old, root, ctx2d);
		scene->recolored = false;
		JS_FreeValue(ctx, ctx2d);
		if (scene->error) scene_damage_all(scene);
		sum_up(scene, root, SEED);
		struct table new = table_of(root);
		compare(scene, &old, &new, scene->root, root);
		node_free(ctx, scene->root);
		scene->root = root;
		free(old.at);
		free(new.at);
		if (!scene->error) {
			JSValue v = api_call(scene, "after", 0, NULL);
			if (JS_IsException(v)) {
				fail(scene);
				scene_damage_all(scene);
			}
			JS_FreeValue(ctx, v);
			jobs(scene);
		}
		slice(scene, false);
		for (int i = 0; i < scene->npeople; i++) if (scene->people[i].in) look_again(scene, &scene->people[i]);
		for (int i = 0; i < scene->npeople && !scene->error; i++) drag_on(scene, &scene->people[i]);
	}
	if (scene->redraw && !scene->unseen && scene->root && !scene->error) {
		slice(scene, true);
		JSValue ctx2d = JS_GetPropertyStr(ctx, scene->api, "ctx2d");
		scene->redraw = false; // (what it asks for while it draws is for the next time)
		redraw(scene, scene->root, ctx2d);
		JS_FreeValue(ctx, ctx2d);
		if (scene->error) scene_damage_all(scene);
		slice(scene, false);
	}
	return !cairo_region_is_empty(scene->damage);
}

/* (Where something around it is see-through, all of that is painted as one.) */
static struct node *live_in(struct node *n) {
	if (n->opacity < 0.999f) return NULL;
	if (n->live && n->nops) return n;
	struct node *found = NULL;
	for (struct node *c = n->first; c && !found; c = c->next) found = live_in(c);
	return found;
}

struct node *scene_live(struct scene *scene) {
	return scene->root && !scene->error ? live_in(scene->root) : NULL;
}

void scene_paint(struct scene *scene, cairo_t *cr, const cairo_rectangle_int_t *only, enum part part) {
	if (!scene->root) return;
	paint_scene = scene;
	theme.accent = scene->accent;
	paint_tree(cr, scene->root, only, part, part == PART_ALL ? NULL : scene_live(scene));
	paint_scene = NULL;
}

/* ---- what somebody does ---- */

/* The script hears of a person by their number: `gone`, or `up` with a key (none: all of them). */
static void tell_id(struct scene *scene, const char *what, uint32_t id, const char *key) {
	if (scene->error) return;
	JSContext *ctx = scene->ctx;
	JSValue args[] = {JS_NewUint32(ctx, id), key ? JS_NewString(ctx, key) : JS_NULL};
	slice(scene, true);
	JSValue v = api_call(scene, what, 2, args);
	if (JS_IsException(v)) JS_FreeValue(ctx, JS_GetException(ctx));
	JS_FreeValue(ctx, v);
	jobs(scene);
	slice(scene, false);
	JS_FreeValue(ctx, args[1]);
}

struct person *scene_person(struct scene *scene, uint32_t id) {
	for (int i = 0; i < scene->npeople; i++) if (scene->people[i].id == id) return &scene->people[i];
	int at = scene->npeople;
	if (at == MOST_PEOPLE) { // the place of one who is not here
		for (at = 0; at < MOST_PEOPLE - 1 && (scene->people[at].in || scene->people[at].typing);) at++;
		tell_id(scene, "gone", scene->people[at].id, NULL);
		free(scene->people[at].path);
	} else {
		scene->npeople++;
	}
	scene->people[at] = (struct person){.id = id, .color = theme.accent, .edit.goal = -1};
	snprintf(scene->people[at].name, sizeof(scene->people[at].name), "Somebody");
	return &scene->people[at];
}

static JSValue person_js(struct scene *scene, struct person *who) {
	JSContext *ctx = scene->ctx;
	JSValue o = JS_NewObject(ctx);
	char color[8];
	snprintf(color, sizeof(color), "#%02x%02x%02x", (int)(who->color.r * 255 + 0.5f), (int)(who->color.g * 255 + 0.5f), (int)(who->color.b * 255 + 0.5f));
	JS_SetPropertyStr(ctx, o, "id", JS_NewUint32(ctx, who->id));
	JS_SetPropertyStr(ctx, o, "name", JS_NewString(ctx, who->name));
	JS_SetPropertyStr(ctx, o, "color", JS_NewString(ctx, color));
	JS_SetPropertyStr(ctx, o, "agent", JS_NewBool(ctx, who->agent));
	/* (An older qoo does not say it: then somebody of the same name is taken to be them.) */
	char as[80];
	snprintf(as, sizeof(as), who->as[0] ? "%s" : "~%s", who->as[0] ? who->as : who->name);
	JS_SetPropertyStr(ctx, o, "who", JS_NewString(ctx, as));
	return o;
}

void scene_known(struct scene *scene, struct person *who) {
	if (scene->error) return;
	if (who->away) { // The game hears they have left, but they keep what they were writing.
		tell_id(scene, "gone", who->id, NULL);
		return;
	}
	JSContext *ctx = scene->ctx;
	JSValue by = person_js(scene, who);
	slice(scene, true);
	JSValue v = api_call(scene, "known", 1, &by);
	if (JS_IsException(v)) JS_FreeValue(ctx, JS_GetException(ctx));
	JS_FreeValue(ctx, v);
	jobs(scene);
	slice(scene, false);
	JS_FreeValue(ctx, by);
}

/* Calls it with what there is to say, and last of all with who it was. (The arguments are
 * used up.) */
void scene_call(struct scene *scene, JSValue fn, struct person *who, int argc, JSValue *argv) {
	JSContext *ctx = scene->ctx;
	JSValue args[6], by = person_js(scene, who), event = JS_UNDEFINED;
	int n = 0;
	args[n++] = fn;
	args[n++] = by;
	for (int i = 0; i < argc && n < 5; i++) args[n++] = argv[i];
	bool made = !argc || !JS_IsObject(argv[argc - 1]);
	if (made) {
		event = JS_NewObject(ctx);
		args[n++] = event;
	} else {
		event = argv[argc - 1];
	}
	JS_SetPropertyStr(ctx, event, "by", JS_DupValue(ctx, by));
	scene->acting = who;
	slice(scene, true);
	JSValue v = api_call(scene, "event", n, args);
	scene->acting = NULL;
	if (JS_IsException(v)) { // (it goes on: nothing is lost by it but this one thing)
		char *was = scene->error;
		scene->error = NULL;
		fail(scene);
		scene_warn(scene, "when somebody did something: %s", scene->error);
		if (getenv("QOO_WIDGET_LOG")) fprintf(stderr, "widget: %s\n", scene->error);
		free(scene->error);
		scene->error = was;
	}
	JS_FreeValue(ctx, v);
	jobs(scene);
	slice(scene, false);
	if (made) JS_FreeValue(ctx, event);
	for (int i = 0; i < argc; i++) JS_FreeValue(ctx, argv[i]);
	JS_FreeValue(ctx, by);
}

static struct node *asks(struct node *n, int which) { // it, or what it is in, that wants to know
	while (n && (JS_IsUndefined(n->on[which]) || n->off)) n = n->parent;
	return n;
}

/* Which link in a text they point at (0: none), and whether there are any. */
static int link_at(struct person *who, struct node *n, bool *any) {
	*any = false;
	for (int i = 0; n->kind == N_TEXT && i < n->nruns; i++) if (n->runs[i].link) *any = true;
	int at, after;
	if (!*any || !pango_layout_xy_to_index(text_layout(n, fmaxf(n->w - n->pad[1] - n->pad[3], 0) + 0.5f),
			(who->x - n->x - n->pad[3]) * PANGO_SCALE, (who->y - n->y - n->pad[0]) * PANGO_SCALE, &at, &after)) return 0;
	for (int i = 0; i < n->nruns; i++) if (at >= n->runs[i].start && at < n->runs[i].end) return n->runs[i].link;
	return 0;
}

static JSValue place_js(struct scene *scene, struct person *who, struct node *n) {
	JSContext *ctx = scene->ctx;
	JSValue e = JS_NewObject(ctx);
	JS_SetPropertyStr(ctx, e, "x", JS_NewFloat64(ctx, who->x - n->x));
	JS_SetPropertyStr(ctx, e, "y", JS_NewFloat64(ctx, who->y - n->y));
	JS_SetPropertyStr(ctx, e, "w", JS_NewFloat64(ctx, n->w));
	JS_SetPropertyStr(ctx, e, "h", JS_NewFloat64(ctx, n->h));
	return e;
}

static void tell_node(struct scene *scene, struct person *who, struct node *n, int which, JSValue arg) {
	JSValue fn = JS_DupValue(scene->ctx, n->on[which]);
	scene_call(scene, fn, who, 1, &arg);
	JS_FreeValue(scene->ctx, fn);
}

static void light_up(struct scene *scene, uint64_t id) {
	struct node *n = id ? scene_node(scene, id) : NULL;
	if (n && !JS_IsUndefined(n->on[ON_CLICK])) damage_node(scene, n);
}

/* What they are pointing at now, which can be another thing although they have not moved. */
static void look_again(struct scene *scene, struct person *who) {
	struct node *at = who->in ? node_at(scene->root, who->x, who->y) : NULL, *n = at;
	while (n && n->kind != N_EDIT && (n->off || (JS_IsUndefined(n->on[ON_CLICK]) && JS_IsUndefined(n->on[ON_HOVER]) &&
			JS_IsUndefined(n->on[ON_DRAG]) && JS_IsUndefined(n->on[ON_MOVE])))) n = n->parent;
	uint64_t id = n ? n->id : 0;
	if (id != who->over) {
		uint64_t was = who->over;
		who->over = id;
		light_up(scene, was);
		light_up(scene, id);
		struct node *old = was ? asks(scene_node(scene, was), ON_HOVER) : NULL, *new = asks(n, ON_HOVER);
		if (old != new) {
			uint64_t to = new ? new->id : 0;
			if (old) tell_node(scene, who, old, ON_HOVER, JS_NewBool(scene->ctx, false));
			if (to && (new = scene_node(scene, to))) tell_node(scene, who, new, ON_HOVER, JS_NewBool(scene->ctx, true));
		}
		old = was ? scene_node(scene, was) : NULL;
		if (old && !JS_IsUndefined(old->on[ON_MOVE])) tell_node(scene, who, old, ON_MOVE, JS_NULL);
	}
	struct node *tip = at;
	while (tip && !tip->tip) tip = tip->parent;
	if (scene->hooks.tip) scene->hooks.tip(scene->hooks.data, who, tip);
	const char *shape = "default";
	if (n && n->cursor) shape = n->cursor;
	else if (n && n->kind == N_EDIT) shape = "text";
	else if (n && !JS_IsUndefined(n->on[ON_CLICK])) {
		bool any;
		shape = link_at(who, n, &any) || !any || !n->quiet ? "pointer" : "default";
	}
	else if (n && !JS_IsUndefined(n->on[ON_DRAG])) shape = "crosshair";
	if ((!who->shape || strcmp(who->shape, shape)) && scene->hooks.shape) scene->hooks.shape(scene->hooks.data, who, shape);
	who->shape = !strcmp(shape, "text") ? "text" : !strcmp(shape, "pointer") ? "pointer" : !strcmp(shape, "default") ? "default" : NULL;
}

static void drag(struct scene *scene, struct person *who, struct node *n, const char *phase, bool taken) {
	JSContext *ctx = scene->ctx;
	JSValue e = place_js(scene, who, n);
	JS_SetPropertyStr(ctx, e, "phase", JS_NewString(ctx, phase));
	JS_SetPropertyStr(ctx, e, "dx", JS_NewFloat64(ctx, who->x - who->press_x));
	JS_SetPropertyStr(ctx, e, "dy", JS_NewFloat64(ctx, who->y - who->press_y));
	JS_SetPropertyStr(ctx, e, "button", JS_NewInt32(ctx, who->button == 0x111 ? 2 : 0));
	if (taken) JS_SetPropertyStr(ctx, e, "cancelled", JS_NewBool(ctx, true));
	JSValue path = JS_NewArray(ctx);
	for (int i = 0; i < who->npath || !i; i++) {
		JSValue at = JS_NewArray(ctx);
		JS_SetPropertyUint32(ctx, at, 0, JS_NewFloat64(ctx, (who->npath ? who->path[i][0] : who->x) - n->x));
		JS_SetPropertyUint32(ctx, at, 1, JS_NewFloat64(ctx, (who->npath ? who->path[i][1] : who->y) - n->y));
		JS_SetPropertyUint32(ctx, path, i, at);
	}
	JS_SetPropertyStr(ctx, e, "path", path);
	who->npath = 0;
	tell_node(scene, who, n, ON_DRAG, e);
}

/* A pointer can move many times between two frames. The widget hears of it once it is as it
 * became by the last time, of all of the way at once. */
#define PATH_MOST 256
static void drag_on(struct scene *scene, struct person *who) {
	struct node *n = who->dragging && who->npath ? scene_node(scene, who->press) : NULL;
	if (n) drag(scene, who, n, "move", false);
	who->npath = 0;
}

void scene_enter(struct scene *scene, struct person *who, float x, float y) {
	who->in = true;
	who->x = x;
	who->y = y;
	if (!scene->root || scene->error) return;
	if (who->press) {
		struct node *n = scene_node(scene, who->press);
		if (hypotf(x - who->press_x, y - who->press_y) > 4) who->moved = true;
		if (n && n->kind == N_EDIT) {
			edit_place(scene, who, n, x, y, true, 1);
		} else if (n && who->dragging) {
			if (!who->path) who->path = malloc(PATH_MOST * sizeof(*who->path));
			if (who->npath == PATH_MOST) {
				up_to_date(scene);
				drag_on(scene, who);
			}
			who->path[who->npath][0] = x;
			who->path[who->npath++][1] = y;
			if (!scene->dirty) drag_on(scene, who);
		}
		return;
	}
	look_again(scene, who);
	struct node *n = who->over ? scene_node(scene, who->over) : NULL;
	if (n && !JS_IsUndefined(n->on[ON_MOVE])) tell_node(scene, who, n, ON_MOVE, place_js(scene, who, n));
}

void scene_leave(struct scene *scene, struct person *who) {
	who->in = who->named = false; // (the second ends with that by itself)
	uint64_t was = who->press;
	who->press = 0;
	if (!scene->root || scene->error) return;
	struct node *n = was && who->dragging ? scene_node(scene, was) : NULL;
	who->dragging = false;
	if (n) drag(scene, who, n, "end", true);
	if (was) light_up(scene, was);
	look_again(scene, who);
}

/* They are not here any more. */
void scene_gone(struct scene *scene, uint32_t id) {
	for (int i = 0; i < scene->npeople; i++) {
		struct person *who = &scene->people[i];
		if (who->id != id) continue;
		scene_leave(scene, who);
		scene_focus(scene, who, false);
		for (int k = 0; k < scene->nkept;) { // (what they had begun to write goes with them)
			if (scene->kept[k].person != id) {
				k++;
				continue;
			}
			free(scene->kept[k].text);
			scene->kept[k] = scene->kept[--scene->nkept];
			scene_damage_all(scene);
		}
		free(who->path);
		for (; i + 1 < scene->npeople; i++) scene->people[i] = scene->people[i + 1];
		scene->npeople--;
		tell_id(scene, "gone", id, NULL);
	}
}

static bool scrolls(struct scene *scene, struct node *n) {
	if ((n->scroll || n == scene->root) && n->full - n->h > 0.5f) return true;
	if (n->kind == N_EDIT && n->many) return true;
	for (struct node *c = n->first; c; c = c->next) if (scrolls(scene, c)) return true;
	return false;
}
bool scene_scrolls(struct scene *scene) { return scene->root && !scene->error && scrolls(scene, scene->root); }

/* False: that is nothing the widget wants, and it can be taken hold of there. */
/* What somebody does is answered by the widget as it is after what was done before: two
 * keys can come between two frames, and the second is not for what the first one changed. */
static void up_to_date(struct scene *scene) {
	if (scene->dirty && scene->root && !scene->error) scene_update(scene);
}

bool scene_button(struct scene *scene, struct person *who, uint32_t button, bool down, uint32_t time) {
	up_to_date(scene);
	if (!scene->root || scene->error) return false;
	if (down) {
		struct node *n = who->over ? scene_node(scene, who->over) : NULL;
		if (who->edit.node && (!n || n->id != who->edit.node)) {
			struct node *e = scene_node(scene, who->edit.node);
			who->edit.node = 0;
			if (e) damage_node(scene, e);
		}
		if (!n) return false;
		who->clicks = time - who->click_at < 400 && hypotf(who->x - who->press_x, who->y - who->press_y) < 5 ? who->clicks + 1 : 1;
		who->click_at = time;
		who->press_x = who->x;
		who->press_y = who->y;
		who->button = button;
		who->moved = who->dragging = false;
		if (n->kind == N_EDIT) {
			if (n->off) return false;
			who->press = n->id;
			who->edit.node = n->id;
			edit_place(scene, who, n, who->x, who->y, false, who->clicks);
			return true;
		}
		struct node *d = asks(n, ON_DRAG), *c = asks(n, ON_CLICK);
		/* (A button on a card that can be dragged is a button.) */
		for (struct node *up = c && button == 0x110 ? c->parent : NULL; d && up; up = up->parent) if (up == d) d = NULL;
		if (d && (!c || c == d || d->parent != c)) {
			who->press = d->id;
			who->dragging = true;
			drag(scene, who, d, "start", false);
			return true;
		}
		if (!c || button != 0x110) return false;
		who->press = c->id;
		light_up(scene, c->id);
		return true;
	}
	uint64_t was = who->press;
	if (!was || button != who->button) return false;
	if (who->npath) {
		drag_on(scene, who);
		up_to_date(scene);
	}
	who->press = 0;
	struct node *n = scene_node(scene, was);
	bool dragged = who->dragging;
	who->dragging = false;
	if (n && n->kind != N_EDIT) {
		if (dragged) drag(scene, who, n, "end", false);
		light_up(scene, was);
		n = scene_node(scene, was);
		bool still = n && who->in && who->x >= n->x && who->y >= n->y && who->x < n->x + n->w && who->y < n->y + n->h;
		if (still && (!dragged || !who->moved) && !JS_IsUndefined(n->on[ON_CLICK])) {
			JSValue e = place_js(scene, who, n);
			JS_SetPropertyStr(scene->ctx, e, "count", JS_NewInt32(scene->ctx, who->clicks));
			bool any;
			int link = link_at(who, n, &any);
			if (any) JS_SetPropertyStr(scene->ctx, e, "link", JS_NewInt32(scene->ctx, link));
			tell_node(scene, who, n, ON_CLICK, e);
		}
	}
	look_again(scene, who);
	return true;
}

bool scene_scroll(struct scene *scene, struct person *who, float dx, float dy) {
	if (!scene->root || scene->error) return false;
	struct node *at = node_at(scene->root, who->x, who->y);
	for (struct node *n = at; n; n = n->parent) {
		float *to = NULL, most = 0;
		if (n->scroll || n == scene->root) {
			to = &n->scrolled;
			most = n->full - n->h;
		} else if (n->kind == N_EDIT && n->many) {
			PangoLayout *layout = edit_layout(n, edit_text(scene, n, who), n->w - n->pad[1] - n->pad[3]);
			int h;
			pango_layout_get_pixel_size(layout, NULL, &h);
			g_object_unref(layout);
			to = &scene_kept(scene, n->id, true)->scrolled;
			most = h - (n->h - n->pad[0] - n->pad[2]);
		}
		if (!to || most <= 0.5f) continue;
		float v = fminf(fmaxf(*to + dy, 0), most);
		if (v == *to) return true; // (at its end: the desktop does not take over)
		*to = v;
		if (n->kind != N_EDIT) {
			layout_run(scene->root, scene->w, scene->h);
			sum_up(scene, scene->root, SEED);
			look_again(scene, who);
		}
		damage_node(scene, n);
		return true;
	}
	return false;
}

static struct node *wants_focus(struct node *n) { // the field that is there to be typed in
	if (n->kind == N_EDIT && n->focus && !n->off) return n;
	for (struct node *c = n->first; c; c = c->next) {
		struct node *found = wants_focus(c);
		if (found) return found;
	}
	return NULL;
}

void scene_focus(struct scene *scene, struct person *who, bool on) {
	if (!on && who->typing) tell_id(scene, "up", who->id, NULL);
	who->typing = on;
	struct node *n = who->edit.node ? scene_node(scene, who->edit.node) : NULL;
	if (!n && on && scene->root && (n = wants_focus(scene->root))) {
		who->edit = (struct edit){.node = n->id, .caret = strlen(edit_text(scene, n, who))};
	}
	if (n) damage_node(scene, n);
}

/* What a key is called that does not write anything. */
static const char *key_name(uint32_t sym) {
	static const struct { uint32_t sym; const char *name; } keys[] = {{XKB_KEY_Left, "ArrowLeft"}, {XKB_KEY_Right, "ArrowRight"},
		{XKB_KEY_Up, "ArrowUp"}, {XKB_KEY_Down, "ArrowDown"}, {XKB_KEY_Return, "Enter"}, {XKB_KEY_KP_Enter, "Enter"}, {XKB_KEY_Escape, "Escape"},
		{XKB_KEY_BackSpace, "Backspace"}, {XKB_KEY_Delete, "Delete"}, {XKB_KEY_Tab, "Tab"}, {XKB_KEY_Home, "Home"}, {XKB_KEY_End, "End"},
		{XKB_KEY_Page_Up, "PageUp"}, {XKB_KEY_Page_Down, "PageDown"}};
	for (size_t i = 0; i < COUNT(keys); i++) if (keys[i].sym == sym) return keys[i].name;
	return NULL;
}

/* And any key, for as long as it is held: the same with Shift as without it. */
static void key_held(uint32_t sym, char name[16]) {
	const char *is = key_name(sym);
	if (is) snprintf(name, 16, "%s", is);
	else if (xkb_keysym_to_utf8(xkb_keysym_to_lower(sym), name, 16) <= 0) name[0] = '\0';
}

void scene_key_up(struct scene *scene, struct person *who, uint32_t sym) {
	char name[16];
	key_held(sym, name);
	if (name[0]) tell_id(scene, "up", who->id, name);
}

bool scene_key(struct scene *scene, struct person *who, uint32_t sym, const char *text, uint32_t mods) {
	up_to_date(scene);
	if (!scene->root || scene->error) return false;
	struct node *n = who->edit.node ? scene_node(scene, who->edit.node) : NULL;
	if (n && n->kind == N_EDIT && edit_key(scene, who, n, sym, text, mods)) return true;
	if (n) return false;
	char name[64] = "", held[16];
	if (key_name(sym)) snprintf(name, sizeof(name), "%s", key_name(sym));
	else if ((mods & MOD_CTRL) && sym > ' ' && sym < 127) snprintf(name, sizeof(name), "%c", (char)sym); // (its text is none that can be read)
	key_held(sym, held);
	if (!name[0] && text) snprintf(name, sizeof(name), "%s", text);
	if (!name[0]) return false;
	JSContext *ctx = scene->ctx;
	JSValue e = JS_NewObject(ctx), by = person_js(scene, who);
	JS_SetPropertyStr(ctx, e, "key", JS_NewString(ctx, name));
	JS_SetPropertyStr(ctx, e, "held", JS_NewString(ctx, held));
	JS_SetPropertyStr(ctx, e, "shift", JS_NewBool(ctx, mods & MOD_SHIFT));
	JS_SetPropertyStr(ctx, e, "ctrl", JS_NewBool(ctx, mods & MOD_CTRL));
	JS_SetPropertyStr(ctx, e, "by", JS_DupValue(ctx, by));
	JSValue args[] = {by, e};
	slice(scene, true);
	scene->acting = who;
	JSValue v = api_call(scene, "key", 2, args);
	scene->acting = NULL;
	bool used = JS_ToBool(ctx, v) == 1;
	if (JS_IsException(v)) JS_FreeValue(ctx, JS_GetException(ctx));
	JS_FreeValue(ctx, v);
	jobs(scene);
	slice(scene, false);
	JS_FreeValue(ctx, by);
	JS_FreeValue(ctx, e);
	return used;
}

void scene_paste(struct scene *scene, struct person *who, const char *text) {
	up_to_date(scene);
	struct node *n = scene->root && who->edit.node ? scene_node(scene, who->edit.node) : NULL;
	if (n && n->kind == N_EDIT) edit_insert(scene, who, n, text);
}

/* ---- its life ---- */

struct scene *scene_new(const char *prelude, bool trusted) {
	struct scene *scene = calloc(1, sizeof(*scene));
	scene->trusted = trusted;
	scene->accent = (struct rgba){0.42f, 0.62f, 1.0f, 1.0f};
	scene->damage = cairo_region_create();
	scene->under = cairo_region_create();
	scene->rt = JS_NewRuntime();
	JS_SetMemoryLimit(scene->rt, MEMORY);
	JS_SetMaxStackSize(scene->rt, 512 * 1024);
	JS_SetInterruptHandler(scene->rt, stuck, scene);
	JSContext *ctx = scene->ctx = JS_NewContext(scene->rt);
	JS_SetContextOpaque(ctx, scene);
	scene->atoms = calloc(COUNT(props), sizeof(JSAtom));
	for (size_t i = 0; i < COUNT(props); i++) scene->atoms[i] = JS_NewAtom(ctx, props[i].name);
	struct str error = {0};
	char *code = jsx_compile(prelude, &error);
	if (!code) {
		fprintf(stderr, "prelude: %s\n", error.s);
		abort();
	}
	JSValue make = JS_Eval(ctx, code, strlen(code), "prelude.js", JS_EVAL_TYPE_GLOBAL);
	free(code);
	JSValue native = JS_NewObject(ctx);
	JS_SetPropertyFunctionList(ctx, native, natives, COUNT(natives));
	JS_SetPropertyStr(ctx, native, "trusted", JS_NewBool(ctx, trusted));
	scene->api = JS_Call(ctx, make, JS_UNDEFINED, 1, &native);
	if (JS_IsException(scene->api) || JS_IsException(make)) {
		fail(scene);
		fprintf(stderr, "prelude: %s\n", scene->error);
		abort();
	}
	JS_FreeValue(ctx, make);
	JS_FreeValue(ctx, native);
	JSValue ctx2d = JS_NewObject(ctx), more = JS_Eval(ctx, gradients, strlen(gradients), "canvas", JS_EVAL_TYPE_GLOBAL);
	JS_SetPropertyFunctionList(ctx, ctx2d, context_2d, COUNT(context_2d));
	JS_FreeValue(ctx, JS_Call(ctx, more, JS_UNDEFINED, 1, &ctx2d));
	JS_FreeValue(ctx, more);
	JS_SetPropertyStr(ctx, scene->api, "ctx2d", ctx2d);
	scene->dirty = true;
	return scene;
}

bool scene_load(struct scene *scene, const char *source, const char *name) {
	JSContext *ctx = scene->ctx;
	struct str error = {0};
	char *code = jsx_compile(source, &error);
	if (!code) {
		free(scene->error);
		scene->error = error.s;
		return false;
	}
	if (game_js && !scene->gamed && strstr(source, "<Game")) { // (few are one, and the others start sooner without)
		scene->gamed = true;
		char *kit = jsx_compile(game_js, &error);
		JSValue make = kit ? JS_Eval(ctx, kit, strlen(kit), "game.jsx", JS_EVAL_TYPE_GLOBAL) : JS_ThrowInternalError(ctx, "game.jsx: %s", error.s);
		JSValue inside = JS_GetPropertyStr(ctx, scene->api, "inside"), made = JS_IsException(make) ? JS_EXCEPTION : JS_Call(ctx, make, JS_UNDEFINED, 1, &inside);
		bool well = !JS_IsException(made);
		if (!well) fail(scene);
		JS_FreeValue(ctx, made);
		JS_FreeValue(ctx, inside);
		JS_FreeValue(ctx, make);
		free(kit);
		if (!well) {
			free(code);
			return false;
		}
	}
	slice(scene, true);
	JSValue module = JS_Eval(ctx, code, strlen(code), name, JS_EVAL_TYPE_MODULE | JS_EVAL_FLAG_COMPILE_ONLY);
	free(code);
	if (JS_IsException(module)) {
		fail(scene);
		slice(scene, false);
		return false;
	}
	JSModuleDef *def = JS_VALUE_GET_PTR(module);
	JSValue done = JS_EvalFunction(ctx, module);
	jobs(scene);
	if (JS_IsException(done) || JS_PromiseState(ctx, done) == JS_PROMISE_REJECTED) {
		if (!JS_IsException(done)) JS_Throw(ctx, JS_PromiseResult(ctx, done));
		fail(scene);
		JS_FreeValue(ctx, done);
		slice(scene, false);
		return false;
	}
	JS_FreeValue(ctx, done);
	JSValue ns = JS_GetModuleNamespace(ctx, def), v = api_call(scene, "load", 1, &ns);
	JS_FreeValue(ctx, ns);
	slice(scene, false);
	if (JS_IsException(v)) {
		fail(scene);
		return false;
	}
	free(scene->meta);
	scene->meta = to_text(ctx, v);
	JS_FreeValue(ctx, v);
	return true;
}

static void api_json(struct scene *scene, const char *name, const char *json) {
	JSContext *ctx = scene->ctx;
	JSValue v = JS_ParseJSON(ctx, json, strlen(json), "hub");
	if (JS_IsException(v)) {
		JS_FreeValue(ctx, JS_GetException(ctx));
		return;
	}
	slice(scene, true);
	JSValue r = api_call(scene, name, 1, &v);
	if (JS_IsException(r)) {
		fail(scene);
		scene_damage_all(scene);
	}
	JS_FreeValue(ctx, r);
	JS_FreeValue(ctx, v);
	jobs(scene);
	slice(scene, false);
}

void scene_start(struct scene *scene, const char *json) { api_json(scene, "start", json); }
void scene_tell(struct scene *scene, const char *json) { api_json(scene, "tell", json); }

/* One of ours that a script can have got at: it comes to an end, and does not fail unseen. */
static JSValue call_well(struct scene *scene, const char *name, int argc, JSValue *argv) {
	slice(scene, true);
	JSValue v = api_call(scene, name, argc, argv);
	if (JS_IsException(v)) {
		fail(scene);
		scene_damage_all(scene);
		v = JS_UNDEFINED;
	}
	slice(scene, false);
	return v;
}

void scene_size(struct scene *scene, float w, float h) {
	if (scene->w == w && scene->h == h) return;
	scene->w = w;
	scene->h = h;
	JSValue args[] = {JS_NewFloat64(scene->ctx, w), JS_NewFloat64(scene->ctx, h)};
	JS_FreeValue(scene->ctx, call_well(scene, "size", 2, args));
	scene->dirty = true;
	scene_damage_all(scene);
}

/* Ms from now until it wants to be called (0: not at all). */
double scene_next(struct scene *scene) {
	if (scene->error) return 0;
	JSValue v = call_well(scene, "next", 0, NULL);
	double d = 0;
	JS_ToFloat64(scene->ctx, &d, v);
	JS_FreeValue(scene->ctx, v);
	if (scene->image_at) {
		double retry = fmax(1, scene->image_at - now_ms());
		if (d <= 0 || retry < d) return retry;
	}
	return d;
}

void scene_wake(struct scene *scene, bool frame) {
	if (scene->error) return;
	if (scene->image_at && now_ms() >= scene->image_at) {
		scene->image_at = 0;
		scene->dirty = true;
	}
	slice(scene, true);
	JSValue ready = JS_NewBool(scene->ctx, frame && scene->animation);
	if (frame) {
		scene->animation = false;
		if (scene->smooth) scene->dirty = true;
	}
	JSValue v = api_call(scene, "wake", 1, &ready);
	if (JS_IsException(v)) {
		fail(scene);
		scene_damage_all(scene);
	}
	JS_FreeValue(scene->ctx, v);
	jobs(scene);
	slice(scene, false);
}

void scene_save(struct scene *scene) {
	JS_FreeValue(scene->ctx, call_well(scene, "save", 0, NULL));
}

/* What is in it, for another version of it: {"store":…,"settings":…}. */
char *scene_held(struct scene *scene) {
	JSValue v = call_well(scene, "held", 0, NULL);
	char *all = JS_IsString(v) ? to_text(scene->ctx, v) : NULL;
	JS_FreeValue(scene->ctx, v);
	return all;
}

/* ---- what a check finds ---- */

static bool control_label(struct node *n) {
	for (struct node *p = n->parent; p; p = p->parent) if (p->control) return true;
	return false;
}

static void look_over(struct scene *scene, struct node *n, JSValue list, int *count) {
	if (*count >= 12 || n->opacity <= 0) return;
	char line[400] = "", what[80] = "";
	const char *of = n->text && n->text[0] ? n->text : n->first && n->first->text ? n->first->text : "";
	snprintf(what, sizeof(what), "%s%s%.40s%s", n->kind == N_TEXT ? "the text" : n->kind == N_BOX ? "a box" : kind_names[n->kind],
		of[0] ? " \"" : "", of, of[0] ? "\"" : "");
	if (n->kind == N_TEXT && n->text[0]) {
		float w, h;
		text_size(n, fmaxf(n->w - n->pad[1] - n->pad[3], 0) + 0.5f, &w, &h);
		if (h > n->h - n->pad[0] - n->pad[2] + 2.5f) {
			snprintf(line, sizeof(line), "%s is squeezed: it needs %.0f in height and has %.0f", what, h, n->h);
		} else if (n->lines == 1 && pango_layout_is_ellipsized(n->layout) && strlen(n->text) < 14 &&
				n->w > 0 && n->x < n->clip_x + n->clip_w && !control_label(n)) {
			snprintf(line, sizeof(line), "%s is cut off: there are only %.0f points for it", what, n->w);
		}
	} else if (n->kind == N_BOX && !n->scroll && !n->clip && n != scene->root && n->parent != scene->root && n->full > n->h + 3) {
		snprintf(line, sizeof(line), "%s has more in it than fits: that needs %.0f in height and has %.0f", what, n->full, n->h);
	} else if ((n->kind == N_CANVAS || n->kind == N_IMAGE) && (n->w < 4 || n->h < 4)) {
		snprintf(line, sizeof(line), "%s has no room (%.0f × %.0f): give it w and h, or flex={1} in a Col that has height", what, n->w, n->h);
	}
	if (line[0]) JS_SetPropertyUint32(scene->ctx, list, (*count)++, JS_NewString(scene->ctx, line));
	for (struct node *c = n->first; c; c = c->next) look_over(scene, c, list, count);
}

/* Scroll can reveal more below, never more at either side. Look at the actual
 * words (a Text may have spare room) and whole controls, including their edges.
 * Only measurements go back to the maker: the words can come from somebody's store. */
static void check_sides(struct scene *scene, struct node *n, JSValue list, int *count, int limit) {
	if (*count >= limit || n->opacity <= 0) return;
	float left = n->x, right = left + n->w;
	char why[200] = "";
	if (n->kind == N_TEXT && n->text[0]) {
		float room = fmaxf(n->w - n->pad[1] - n->pad[3], 0);
		PangoLayout *layout = text_layout(n, room + 0.5f);
		PangoRectangle box;
		pango_layout_get_extents(layout, NULL, &box);
		left += n->pad[3] + box.x / (float)PANGO_SCALE;
		right = left + box.width / (float)PANGO_SCALE;
		if (pango_layout_is_ellipsized(layout) && control_label(n)) {
			float w, h;
			text_size(n, -1, &w, &h);
			snprintf(why, sizeof(why), "a button label is cut off with … (it needs %.0f points and has %.0f)", w, room);
		}
	}
	bool button = n->control || !JS_IsUndefined(n->on[ON_CLICK]);
	/* Some rows extend their hit area with padding and equal negative
	 * margins. Losing just that padding still leaves the whole row in view. */
	if (button && !n->control && n->kind == N_BOX) {
		left += fminf(n->pad[3], fmaxf(0, -n->mar[3]));
		right -= fminf(n->pad[1], fmaxf(0, -n->mar[1]));
	}
	if (!why[0] && (button || n->kind != N_BOX) && right > left && n->h > 0 &&
			(left < n->clip_x - 1.5f || right > n->clip_x + n->clip_w + 1.5f)) {
		if (!button && (n->kind == N_IMAGE || n->kind == N_CANVAS)) {
			for (struct node *p = n->parent; p; p = p->parent) if (p->clip) return; // a deliberate crop
		}
		snprintf(why, sizeof(why), "%s is cut off at the %s (it spans %.0f to %.0f, the visible area %.0f to %.0f)",
			button ? "a button" : kind_names[n->kind], left < n->clip_x - 1.5f ? "left" : "right",
			left, right, n->clip_x, n->clip_x + n->clip_w);
	}
	if (why[0]) {
		char line[320];
		snprintf(line, sizeof(line), "At %.0f × %.0f, %.0f points from the top, %s.", scene->w, scene->h, n->y, why);
		JS_SetPropertyUint32(scene->ctx, list, (*count)++, JS_NewString(scene->ctx, line));
		return; // one finding for a button, not another for every child
	}
	for (struct node *c = n->first; c; c = c->next) check_sides(scene, c, list, count, limit);
}

char *scene_report(struct scene *scene, bool try_small) {
	JSContext *ctx = scene->ctx;
	JSValue o = JS_NewObject(ctx), warned = JS_NewArray(ctx), layout = JS_NewArray(ctx), sides = JS_NewArray(ctx);
	int n = 0;
	for (const char *s = scene->warned.s; s && *s;) {
		const char *end = strchrnul(s, '\n');
		JS_SetPropertyUint32(ctx, warned, n++, JS_NewStringLen(ctx, s, end - s));
		s = *end ? end + 1 : end;
	}
	n = 0;
	if (scene->root && !scene->error) {
		if (scene->root->full > scene->h + 1.5f) {
			char line[200];
			snprintf(line, sizeof(line), "it is higher than its place: it needs %.0f and has %.0f (put what can be long in a <Scroll flex={1}>, or make size bigger)",
				scene->root->full, scene->h);
			JS_SetPropertyUint32(ctx, layout, n++, JS_NewString(ctx, line));
		}
		look_over(scene, scene->root, layout, &n);
	}
	JS_SetPropertyStr(ctx, o, "needs", JS_NewFloat64(ctx, scene->root ? scene->root->full : 0));
	JS_SetPropertyStr(ctx, o, "ms", JS_NewFloat64(ctx, scene->spent));
	JS_SetPropertyStr(ctx, o, "renders", JS_NewInt32(ctx, scene->renders));
	int cuts = 0;
	if (scene->root && !scene->error) {
		check_sides(scene, scene->root, sides, &cuts, 4);
		if (try_small) {
			/* The picture and measurements above are of the opening size. Render
			 * again so that components using width or useSize can change shape. */
			scene->hooks.say = NULL;
			scene_size(scene, floorf(scene->w * 0.75f), floorf(scene->h * 0.75f));
			scene_update(scene);
			if (!scene->error) check_sides(scene, scene->root, sides, &cuts, cuts + 4);
		}
	}
	for (int i = 0; i < cuts; i++) JS_SetPropertyUint32(ctx, layout, n++, JS_GetPropertyUint32(ctx, sides, i));
	JS_SetPropertyStr(ctx, o, "error", scene->error ? JS_NewString(ctx, scene->error) : JS_NULL);
	JS_SetPropertyStr(ctx, o, "warnings", warned);
	JS_SetPropertyStr(ctx, o, "layout", layout);
	JS_SetPropertyStr(ctx, o, "sides", sides);
	JSValue meta = scene->meta ? JS_ParseJSON(ctx, scene->meta, strlen(scene->meta), "meta") : JS_UNDEFINED;
	if (JS_IsException(meta)) JS_FreeValue(ctx, JS_GetException(ctx));
	else JS_SetPropertyStr(ctx, o, "widget", meta);
	JSValue j = JS_JSONStringify(ctx, o, JS_UNDEFINED, JS_UNDEFINED);
	char *s = to_text(ctx, j);
	JS_FreeValue(ctx, j);
	JS_FreeValue(ctx, o);
	return s ? s : strdup("{}");
}

void scene_free(struct scene *scene) {
	node_free(scene->ctx, scene->root);
	JS_FreeValue(scene->ctx, scene->api);
	for (int i = 0; i < scene->nkept; i++) free(scene->kept[i].text);
	free(scene->kept);
	free(scene->error);
	free(scene->warned.s);
	cairo_region_destroy(scene->damage);
	cairo_region_destroy(scene->under);
	for (size_t i = 0; i < COUNT(props); i++) JS_FreeAtom(scene->ctx, scene->atoms[i]);
	free(scene->atoms);
	free(scene->meta);
	JS_FreeContext(scene->ctx);
	JS_FreeRuntime(scene->rt);
	free(scene);
}
