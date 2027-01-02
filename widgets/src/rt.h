/* A widget, from its file to what is on the screen. See ../README.md. */
#ifndef QOO_WIDGET_RT_H
#define QOO_WIDGET_RT_H

#include <cairo.h>
#include <pango/pangocairo.h>
#include <quickjs.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
#define AUTO (-1e9f) // a length that was not given

struct str { char *s; size_t n, room; };
void str_add(struct str *to, const char *s, size_t n);
void str_puts(struct str *to, const char *s);
void str_fmt(struct str *to, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

/* jsx.c: the file as it was written, to plain JavaScript, line for line. NULL: it cannot
 * be read, and `error` says why and where. */
char *jsx_compile(const char *source, struct str *error);

struct rgba { float r, g, b, a; };

/* theme.c */
struct theme { struct rgba accent; bool light; };
extern struct theme theme;
bool color_parse(const char *name, struct rgba *out);
struct rgba color_named(const char *name);

/* ---- the tree of what there is to draw ---- */

enum kind { N_BOX, N_TEXT, N_ICON, N_IMAGE, N_CANVAS, N_EDIT, NKINDS };
enum flow { FLOW_COL, FLOW_ROW, FLOW_STACK, FLOW_GRID };
enum place { PLACE_NONE, PLACE_START, PLACE_CENTER, PLACE_END, PLACE_STRETCH, PLACE_BETWEEN,
	PLACE_AROUND };

struct length { float v; bool share; }; // points, or a share (of 100) of what is around it

struct run { // of text in one style
	int start, end;
	float size;
	int weight, font; // (0 sans, 1 mono, 2 serif)
	struct rgba color;
	bool strike, italic, underline, tabular, spaced;
	int link; // (which of the links in it this is; 0: none)
};

enum { ON_CLICK, ON_HOVER, ON_DRAG, ON_MOVE, ON_CHANGE, ON_SUBMIT, ON_SCROLL, ON_LONG, ONS };

struct measured { float aw, ah; bool fw, fh; float w, h; };

struct node {
	enum kind kind;
	uint64_t id; // the same from one time to the next, as long as it is the same thing
	struct node *parent, *first, *last, *next;

	/* what was asked for */
	enum flow flow;
	enum place align, justify, self;
	struct length width, height, minw, maxw, minh, maxh, at[4]; // top right bottom left
	float pad[4], mar[4], gap, gap2, grow, shrink, ratio;
	int cols;
	bool wrap, scroll, clip, control, quiet, off, blocks;
	uint64_t from; // it scrolls from its top again when this is another
	struct rgba bg[3], edge;
	int nbg;
	float bg_angle, radius[4], edge_w, opacity, shadow;

	char *text;
	struct run *runs;
	int nruns, lines;
	bool middle; // what does not fit is left out there, and not at the end
	PangoAlignment halign;
	float size, stroke, line_h;
	const char *icon;
	struct image *image;
	int fit;
	uint8_t *ops; // a canvas: what its function did
	size_t nops;
	JSValue draw;
	bool live;    // it is drawn again by itself, without the rest (redraw)
	bool stale;   // what it did is from before: nobody has seen it since

	char *hint; // an edit: what stands there when it is empty
	bool many, mono, given, focus;
	bool hug;  // it is as high as what is in it
	bool each; // everybody writes something of their own in it
	bool secret; // what is in it is for nobody to read
	int heavy; // how bold that is
	char *cursor, *tip;
	JSValue on[ONS];

	/* and what came of it */
	float x, y, w, h;       // from the corner of the widget
	float full, scrolled;   // of a scroll: how high what is in it is, and how far it went
	float clip_x, clip_y, clip_w, clip_h;
	uint64_t sum;           // of all that makes it look as it does
	PangoLayout *layout;
	float layout_w;
	struct measured seen[6];
	int nseen;
	float least;
};

struct node *node_new(enum kind kind);
void node_add(struct node *parent, struct node *child);
void node_free(JSContext *ctx, struct node *node);

/* layout.c */
void layout_run(struct node *root, float w, float h);
struct node *node_at(struct node *root, float x, float y);

/* text.c */
bool text_init(const char *assets);
PangoLayout *text_layout(struct node *node, float width); // -1: as wide as it likes
void text_size(struct node *node, float width, float *w, float *h);
float text_least(struct node *node);
PangoLayout *edit_layout(struct node *node, const char *text, float width);
PangoFontDescription *text_font(int family, float size, int weight, bool italic);

/* icons.c */
bool icons_init(const char *assets);
const char *icon_path(const char *name);
const char *icon_near(const char *name); // one that is called something like it
void path_draw(cairo_t *cr, const char *path);

/* image.c */
struct image {
	char *url;
	cairo_surface_t *surface;
	int w, h, users, attempts;
	double retry_at; // zero before the first request, negative for broken inline data
	struct image *next, **link;
};
struct image *image_get(const char *url);
void image_drop(struct image *image);
void image_wait(struct image *image, bool pending);
void image_fill(const char *url, const void *data, size_t n);

/* paint.c */
struct person;
/* What moves is painted over a picture of all that is under it: that, or the rest. */
enum part { PART_ALL, PART_UNDER, PART_OVER };
void paint_tree(cairo_t *cr, struct node *root, const cairo_rectangle_int_t *only, enum part part, struct node *live);
void paint_card(cairo_t *cr, float w, float h, float radius, bool clear);
void paint_ops(cairo_t *cr, const uint8_t *ops, size_t n);
void rounded(cairo_t *cr, float x, float y, float w, float h, const float r[4]);
void ops_extents(const uint8_t *ops, size_t n, size_t from, float *x1, float *y1, float *x2, float *y2);

/* scene.c: a script and what it draws */
#define MOST_PEOPLE 32
struct edit { // where somebody is in a text field
	uint64_t node;
	int caret, mark; // in bytes
	float goal;      // which column up and down go for
};

struct person {
	uint32_t id;
	char name[64], as[20]; // (the second: who they are, also with another number)
	struct rgba color;
	bool agent, away, in;
	bool named;           // the widget says itself who that is: their name is not beside their pointer
	float x, y;
	uint64_t over, press; // what they point at, and what they hold down
	float press_x, press_y;
	uint32_t button;
	bool dragging, moved;
	float (*path)[2]; int npath; // where they went that the widget was not told yet
	bool typing;          // the keyboard is with this widget
	struct edit edit;
	uint32_t click_at; int clicks;
	const char *shape;
};

struct kept { uint64_t id; float scrolled; char *text; bool own; uint32_t person; }; // of nodes, from one time to the next

struct scene {
	JSRuntime *rt;
	JSContext *ctx;
	JSValue api; // what prelude.js hands back
	struct node *root;
	float w, h;
	bool due; // something in it has made it dirty, and not only the time of day
	bool unseen, missed; // nobody sees it now: so its canvases were not drawn
	bool dirty, redraw, clear, trusted, recolored, gamed;
	struct rgba accent;
	char *error;
	cairo_region_t *damage, *under; // in points (the second: not what a live canvas alone has changed)
	struct kept *kept;
	int nkept;
	bool animation, smooth; // callbacks or a useSmooth render on the next frame
	double slice_until, image_at;
	int renders;
	double spent; // ms in the script
	struct str warned;
	char *meta;     // what `widget` in the file says
	JSAtom *atoms;  // of what props are called
	struct person people[MOST_PEOPLE];
	int npeople;
	struct person *acting; // who is doing something, while the script is told of it
	struct hooks {
		void (*say)(void *data, const char *line); // to the hub
		void (*shape)(void *data, struct person *who, const char *shape);
		void (*copy)(void *data, struct person *who, const char *text);
		void (*paste)(void *data, struct person *who);
		void (*tip)(void *data, struct person *who, struct node *node);
		void (*named)(void *data, struct person *who, bool on);
		void *data;
	} hooks;
};

struct scene *scene_new(const char *prelude, bool trusted);
bool scene_load(struct scene *scene, const char *source, const char *name);
void scene_start(struct scene *scene, const char *json); // settings, what was saved…
void scene_size(struct scene *scene, float w, float h);
bool scene_update(struct scene *scene); // run and lay out what has changed: is there anything to paint?
void scene_paint(struct scene *scene, cairo_t *cr, const cairo_rectangle_int_t *only, enum part part);
struct node *scene_live(struct scene *scene); // the first canvas that is drawn by itself, if what is under it can stay
void scene_tell(struct scene *scene, const char *json); // from the hub
void scene_wake(struct scene *scene, bool frame);
void scene_free(struct scene *scene);
void scene_damage_all(struct scene *scene);
double scene_next(struct scene *scene); // ms until it wants to be called (0: it does not)
char *scene_held(struct scene *scene);
void scene_save(struct scene *scene);   // whatever it has not told the hub yet
char *scene_report(struct scene *scene, bool try_small); // try_small resizes a disposable scene

struct person *scene_person(struct scene *scene, uint32_t id);
void scene_enter(struct scene *scene, struct person *who, float x, float y);
void scene_leave(struct scene *scene, struct person *who); // (what they held down is not let go of, but gone)
void scene_gone(struct scene *scene, uint32_t id);
void scene_known(struct scene *scene, struct person *who); // who that is has been said
void scene_named(struct scene *scene, struct person *who, bool on);
bool scene_scrolls(struct scene *scene);
bool scene_button(struct scene *scene, struct person *who, uint32_t button, bool down, uint32_t time);
bool scene_scroll(struct scene *scene, struct person *who, float dx, float dy);
void scene_focus(struct scene *scene, struct person *who, bool on);
bool scene_key(struct scene *scene, struct person *who, uint32_t sym, const char *text, uint32_t mods);
void scene_key_up(struct scene *scene, struct person *who, uint32_t sym);
void scene_paste(struct scene *scene, struct person *who, const char *text);
void scene_warn(struct scene *scene, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

enum { MOD_SHIFT = 1, MOD_CTRL = 2, MOD_ALT = 4 };

/* edit.c */
const char *edit_text(struct scene *scene, struct node *node, struct person *who); // (who: if everybody has one of their own)
uint64_t edit_key_of(struct node *node, struct person *who);
void edit_place(struct scene *scene, struct person *who, struct node *node, float x, float y, bool extend, int clicks);
bool edit_key(struct scene *scene, struct person *who, struct node *node, uint32_t sym, const char *text, uint32_t mods);
void edit_insert(struct scene *scene, struct person *who, struct node *node, const char *text);
void edit_paint(struct scene *scene, cairo_t *cr, struct node *node);
struct kept *scene_kept(struct scene *scene, uint64_t id, bool make);
struct node *scene_node(struct scene *scene, uint64_t id);
void scene_call(struct scene *scene, JSValue fn, struct person *who, int argc, JSValue *argv);
void scene_damage(struct scene *scene, float x, float y, float w, float h);

/* sandbox.c */
bool sandbox(const char *assets); // from here on: no files but typefaces, no network, no programs

/* main.c */
extern char *game_js; // js/game.jsx: for a widget that is a game
void theme_set(struct scene *scene, const char *accent, bool light);
bool meta_read(struct scene *scene, float *w, float *h, bool *clear);
int hub_take(struct str *in, struct scene *scene);

/* window.c */
struct options { float w, h; int hub; const char *source, *store, *settings, *assets; bool open, app, framed; };
int window_run(struct options *options, const char *prelude, const char *chrome);

double now_ms(void);
char *read_file(const char *path, size_t *size);

#endif
