/* Small cairo-backed buffers: text labels and the coloured cursor arrows. */
#include <cairo.h>
#include <drm_fourcc.h>
#include <math.h>
#include <pango/pangocairo.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/interfaces/wlr_buffer.h>

#include "qoo.h"
#include "shell.h"

#define KEPT 160 // pictures that many show, at most

struct qoo_buffer {
	struct wlr_buffer base;
	cairo_surface_t *surface;
	int width, height; // in layout units; the pixels are draw_scale times that
	uint32_t number;   // no other has it: where one was in memory, another may be
	/* What it was drawn with, when it can be drawn again with more points to it.
	 * Those pictures are there for as long as somebody holds on to them. */
	void (*draw)(cairo_t *cr, const void *with);
	void *with;
	struct qoo_buffer *fine[QOO_FINEST + 1]; // by how many points there are to one
	struct qoo_buffer *of; // or it is one of those itself, of this
	int times;
};

/* Everything the compositor draws itself is rendered at the scale of the
 * densest screen, so it stays sharp on HiDPI displays. */
static double draw_scale = 1.0;

struct qoo_held qoo_drawn_held;

static size_t held(const struct qoo_buffer *buffer) {
	return (size_t)cairo_image_surface_get_stride(buffer->surface) * (size_t)buffer->base.height;
}

void qoo_draw_set_scale(double scale) {
	draw_scale = scale >= 1.0 ? scale : 1.0;
}

double qoo_draw_scale(void) {
	return draw_scale;
}

static void buffer_destroy(struct wlr_buffer *wlr_buffer) {
	struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
	if (buffer->of) {
		buffer->of->fine[buffer->times] = NULL;
	}
	for (int i = 0; i <= QOO_FINEST; i++) {
		if (buffer->fine[i]) {
			buffer->fine[i]->of = NULL;
		}
	}
	qoo_drawn_held.n--;
	qoo_drawn_held.bytes -= held(buffer);
	wlr_buffer_finish(wlr_buffer);
	cairo_surface_destroy(buffer->surface);
	free(buffer->with);
	free(buffer);
}

static bool buffer_begin_data_ptr_access(struct wlr_buffer *wlr_buffer,
		uint32_t flags, void **data, uint32_t *format, size_t *stride) {
	struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
	if (flags & WLR_BUFFER_DATA_PTR_ACCESS_WRITE) {
		return false;
	}
	*data = cairo_image_surface_get_data(buffer->surface);
	*stride = cairo_image_surface_get_stride(buffer->surface);
	*format = DRM_FORMAT_ARGB8888;
	return true;
}

static void buffer_end_data_ptr_access(struct wlr_buffer *wlr_buffer) {
}

static const struct wlr_buffer_impl buffer_impl = {
	.destroy = buffer_destroy,
	.begin_data_ptr_access = buffer_begin_data_ptr_access,
	.end_data_ptr_access = buffer_end_data_ptr_access,
};

/* A width x height image (layout units). Draw on it in those units: the
 * surface carries the scale. */
static struct qoo_buffer *buffer_create(int width, int height) {
	struct qoo_buffer *buffer = calloc(1, sizeof(*buffer));
	if (!buffer) {
		return NULL;
	}
	int pw = (int)ceil(width * draw_scale), ph = (int)ceil(height * draw_scale);
	static uint32_t numbers;
	numbers += numbers == UINT32_MAX ? 2 : 1; // (0 is that of no picture)
	buffer->number = numbers;
	buffer->width = width;
	buffer->height = height;
	buffer->surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, pw, ph);
	if (cairo_surface_status(buffer->surface) != CAIRO_STATUS_SUCCESS) {
		cairo_surface_destroy(buffer->surface);
		free(buffer);
		return NULL;
	}
	cairo_surface_set_device_scale(buffer->surface, draw_scale, draw_scale);
	wlr_buffer_init(&buffer->base, &buffer_impl, pw, ph);
	qoo_drawn_held.n++;
	qoo_drawn_held.made++;
	qoo_drawn_held.bytes += held(buffer);
	return buffer;
}

/* The size of one of our images in layout units. */
void qoo_buffer_size(struct wlr_buffer *wlr_buffer, int *width, int *height) {
	if (wlr_buffer && wlr_buffer->impl == &buffer_impl) {
		struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
		*width = buffer->width;
		*height = buffer->height;
	} else {
		*width = wlr_buffer ? wlr_buffer->width : 0;
		*height = wlr_buffer ? wlr_buffer->height : 0;
	}
}

/* Which of our images it is. 0: none of ours. */
uint32_t qoo_buffer_number(struct wlr_buffer *wlr_buffer) {
	if (!wlr_buffer || wlr_buffer->impl != &buffer_impl) {
		return 0;
	}
	struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
	return buffer->number;
}

/* Show one of our images in a scene node at its intended size. */
void qoo_scene_set_buffer(struct wlr_scene_buffer *node,
		struct wlr_buffer *buffer) {
	wlr_scene_buffer_set_buffer(node, buffer);
	int width, height;
	qoo_buffer_size(buffer, &width, &height);
	wlr_scene_buffer_set_dest_size(node, width, height);
}

/* The same where only so much of it is another picture than the one that is shown. */
void qoo_scene_set_part(struct wlr_scene_buffer *node, struct wlr_buffer *buffer,
		const pixman_region32_t *fresh) {
	wlr_scene_buffer_set_buffer_with_damage(node, buffer, fresh);
}

void qoo_rounded_rect(cairo_t *cr, double x, double y, double w, double h,
		double r) {
	cairo_new_sub_path(cr);
	cairo_arc(cr, x + w - r, y + r, r, -1.5708, 0);
	cairo_arc(cr, x + w - r, y + h - r, r, 0, 1.5708);
	cairo_arc(cr, x + r, y + h - r, r, 1.5708, 3.14159);
	cairo_arc(cr, x + r, y + r, r, 3.14159, 4.71239);
	cairo_close_path(cr);
}

/* The ground of what comes up over windows and is nobody's in particular: a notification,
 * the volume, the map. (A menu is somebody's: qoo_popup_frame.) */
void qoo_card(cairo_t *cr, double x, double y, double w, double h, double r) {
	qoo_rounded_rect(cr, x + 0.5, y + 0.5, w - 1, h - 1, r - 0.5);
	cairo_set_source_rgba(cr, 0.12, 0.13, 0.16, 0.97);
	cairo_fill_preserve(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.11);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
}

static void buffer_draw(struct qoo_buffer *buffer,
		void (*draw)(cairo_t *cr, const void *with), const void *with) {
	cairo_t *cr = cairo_create(buffer->surface);
	draw(cr, with);
	cairo_destroy(cr);
	cairo_surface_flush(buffer->surface);
}

/* A picture that can be drawn again where there are more points for it. `with` is
 * copied, and is all that `draw` goes by. */
struct wlr_buffer *qoo_draw_with(int width, int height,
		void (*draw)(cairo_t *cr, const void *with), const void *with, size_t size) {
	struct qoo_buffer *buffer = buffer_create(width > 0 ? width : 1,
		height > 0 ? height : 1);
	if (!buffer) {
		return NULL;
	}
	buffer_draw(buffer, draw, with);
	buffer->with = malloc(size);
	if (buffer->with) {
		memcpy(buffer->with, with, size);
		buffer->draw = draw;
	}
	return &buffer->base;
}

/* As that, but whoever asks for the same gets the same picture: there is one of each for as
 * long as somebody shows it, and a good deal longer. If there are too many, the one goes that
 * was asked for longest ago. Whoever holds on to it has to lock it. (`with` is compared as it
 * is in memory: there may be nothing in it by chance.) */
struct wlr_buffer *qoo_drawn(int width, int height,
		void (*draw)(cairo_t *cr, const void *with), const void *with, size_t size) {
	static struct {
		struct qoo_buffer *buffer;
		size_t size;
		uint64_t asked;
	} kept[KEPT];
	static double scale; // of all of them
	static uint64_t turn;
	static int n;
	if (scale != draw_scale) {
		while (n > 0) {
			wlr_buffer_unlock(&kept[--n].buffer->base);
		}
		scale = draw_scale;
	}
	int at = 0; // the place for a new one, if there is no other
	for (int i = 0; i < n; i++) {
		struct qoo_buffer *buffer = kept[i].buffer;
		if (buffer->draw == draw && buffer->width == width && buffer->height == height &&
				kept[i].size == size && !memcmp(buffer->with, with, size)) {
			kept[i].asked = ++turn;
			return &buffer->base;
		}
		at = kept[i].asked < kept[at].asked ? i : at;
	}
	struct wlr_buffer *made = qoo_draw_with(width, height, draw, with, size);
	if (!made) {
		return NULL;
	}
	wlr_buffer_lock(made);
	wlr_buffer_drop(made);
	if (n < KEPT) {
		at = n++;
	} else {
		wlr_buffer_unlock(&kept[at].buffer->base); // (whoever shows it still has it)
	}
	kept[at].buffer = wl_container_of(made, kept[at].buffer, base);
	kept[at].size = size;
	kept[at].asked = ++turn;
	return made;
}

/* The same picture with so many points to one, for a screen that has them: let go of
 * it with wlr_buffer_unlock(). NULL: there is none that would be sharper. */
struct wlr_buffer *qoo_buffer_fine(struct wlr_buffer *wlr_buffer, double scale) {
	if (!wlr_buffer || wlr_buffer->impl != &buffer_impl) {
		return NULL;
	}
	struct qoo_buffer *buffer = wl_container_of(wlr_buffer, buffer, base);
	int times = scale > QOO_FINEST ? QOO_FINEST : (int)ceil(scale - 0.1);
	if (!buffer->draw || times * buffer->width <= wlr_buffer->width) {
		return NULL;
	}
	struct qoo_buffer *fine = buffer->fine[times];
	if (fine) {
		return wlr_buffer_lock(&fine->base);
	}
	double was = draw_scale;
	draw_scale = times;
	fine = buffer_create(buffer->width, buffer->height);
	if (fine) {
		buffer_draw(fine, buffer->draw, buffer->with);
	}
	draw_scale = was;
	if (!fine) {
		return NULL;
	}
	fine->of = buffer;
	fine->times = times;
	buffer->fine[times] = fine;
	wlr_buffer_lock(&fine->base);
	wlr_buffer_drop(&fine->base); // (gone with the last who holds on to it)
	return &fine->base;
}

struct text {
	float fg[4], bg[4];
	bool pill;
	int max_width, pad_x, pad_y, width, height;
	char words[]; // the font, and after it the text
};

/* Letters in shades of one colour, not with a red and a blue side: they are on grounds of
 * every colour, on screens of every kind, and shown larger and smaller. And each where it
 * belongs, not at the next whole point: that is a wide gap here and none there, on a
 * screen that has more pixels than points. */
static PangoLayout *layout_create(cairo_t *cr) {
	static cairo_font_options_t *options;
	if (!options) {
		options = cairo_font_options_create();
		cairo_font_options_set_antialias(options, CAIRO_ANTIALIAS_GRAY);
		cairo_font_options_set_hint_metrics(options, CAIRO_HINT_METRICS_OFF);
	}
	PangoLayout *layout = pango_cairo_create_layout(cr);
	PangoContext *context = pango_layout_get_context(layout);
	pango_cairo_context_set_font_options(context, options);
	pango_context_set_round_glyph_positions(context, FALSE);
	pango_layout_context_changed(layout);
	return layout;
}

static PangoLayout *text_lay(cairo_t *cr, const struct text *text) {
	PangoLayout *layout = layout_create(cr);
	PangoFontDescription *desc = pango_font_description_from_string(text->words);
	pango_layout_set_font_description(layout, desc);
	pango_font_description_free(desc);
	pango_layout_set_text(layout, text->words + strlen(text->words) + 1, -1);
	if (text->max_width > 0) {
		int inner = text->max_width - 2 * text->pad_x;
		pango_layout_set_width(layout, (inner > 1 ? inner : 1) * PANGO_SCALE);
		pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_END);
	}
	return layout;
}

static void text_draw(cairo_t *cr, const void *with) {
	const struct text *text = with;
	if (text->pill) {
		double r = text->height / 2.0 < 6 ? text->height / 2.0 : 6;
		qoo_rounded_rect(cr, 0, 0, text->width, text->height, r);
		cairo_set_source_rgba(cr, text->bg[0], text->bg[1], text->bg[2], text->bg[3]);
		cairo_fill(cr);
	}
	cairo_set_source_rgba(cr, text->fg[0], text->fg[1], text->fg[2], text->fg[3]);
	cairo_move_to(cr, text->pad_x, text->pad_y);
	PangoLayout *layout = text_lay(cr, text);
	pango_cairo_show_layout(cr, layout);
	g_object_unref(layout);
}

/*
 * Render one line of text. With bg set, the text sits on a rounded pill of
 * that colour. max_width (>0) ellipsizes. Returns a buffer the caller owns
 * (wlr_buffer_drop() it once it has been handed to the scene).
 */
struct wlr_buffer *qoo_draw_text(const char *text, const char *font,
		const float fg[4], const float *bg, int max_width, int pad_x,
		int pad_y) {
	size_t size = sizeof(struct text) + strlen(font) + strlen(text) + 2;
	struct text *with = calloc(1, size);
	if (!with) {
		return NULL;
	}
	memcpy(with->fg, fg, sizeof(with->fg));
	if (bg) {
		memcpy(with->bg, bg, sizeof(with->bg));
		with->pill = true;
	}
	with->max_width = max_width;
	with->pad_x = pad_x;
	with->pad_y = pad_y;
	strcpy(with->words, font);
	strcpy(with->words + strlen(font) + 1, text);

	cairo_surface_t *probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
	cairo_t *cr = cairo_create(probe);
	PangoLayout *layout = text_lay(cr, with);
	int tw = 0, th = 0;
	pango_layout_get_pixel_size(layout, &tw, &th);
	g_object_unref(layout);
	cairo_destroy(cr);
	cairo_surface_destroy(probe);
	with->width = tw + 2 * pad_x > 1 ? tw + 2 * pad_x : 1;
	with->height = th + 2 * pad_y > 1 ? th + 2 * pad_y : 1;
	struct wlr_buffer *buffer =
		qoo_draw_with(with->width, with->height, text_draw, with, size);
	free(with);
	return buffer;
}

/* ---- free-form drawing (panel, launcher, wallpaper) ------------------- */

/* Start drawing a width x height image. Finish with qoo_canvas_end(), then
 * hand *buffer to the scene and wlr_buffer_drop() it. */
cairo_t *qoo_canvas_begin(int width, int height, struct wlr_buffer **buffer) {
	struct qoo_buffer *qbuf = buffer_create(width > 0 ? width : 1,
		height > 0 ? height : 1);
	if (!qbuf) {
		*buffer = NULL;
		return NULL;
	}
	*buffer = &qbuf->base;
	return cairo_create(qbuf->surface);
}

/* The same for a screen that may be denser than the others (somebody's own). */
cairo_t *qoo_canvas_begin_at(double scale, int width, int height,
		struct wlr_buffer **buffer) {
	double was = draw_scale;
	draw_scale = scale > was ? scale : was;
	cairo_t *cr = qoo_canvas_begin(width, height, buffer);
	draw_scale = was;
	return cr;
}

/* One that begins as a copy of another of ours, for what is new in only a part of it. */
cairo_t *qoo_canvas_over(struct wlr_buffer *wlr_buffer, struct wlr_buffer **buffer) {
	*buffer = NULL;
	if (!wlr_buffer || wlr_buffer->impl != &buffer_impl) {
		return NULL;
	}
	struct qoo_buffer *of = wl_container_of(wlr_buffer, of, base);
	double was = draw_scale, other;
	cairo_surface_get_device_scale(of->surface, &draw_scale, &other);
	cairo_t *cr = qoo_canvas_begin(of->width, of->height, buffer);
	draw_scale = was;
	struct qoo_buffer *to = cr ? wl_container_of(*buffer, to, base) : NULL;
	if (to) {
		cairo_surface_flush(to->surface);
		memcpy(cairo_image_surface_get_data(to->surface),
			cairo_image_surface_get_data(of->surface), held(of));
		cairo_surface_mark_dirty(to->surface);
	}
	return cr;
}

/* Only what is from `x` on, and so wide, is to be drawn now, and as if nothing were there yet:
 * that much is added to `fresh`, in points of the picture. */
void qoo_canvas_part(cairo_t *cr, int x, int width, pixman_region32_t *fresh) {
	double scale, other;
	cairo_surface_t *surface = cairo_get_target(cr);
	cairo_surface_get_device_scale(surface, &scale, &other);
	int from = (int)floor(x * scale), to = (int)ceil((x + width) * scale);
	int w = cairo_image_surface_get_width(surface), h = cairo_image_surface_get_height(surface);
	from = from > 0 ? from : 0;
	to = to < w ? to : w;
	if (to > from) {
		pixman_region32_union_rect(fresh, fresh, from, 0, (unsigned)(to - from), (unsigned)h);
	}
	cairo_rectangle(cr, from / scale, 0, (to - from) / scale, h / scale);
	cairo_clip(cr);
	cairo_set_operator(cr, CAIRO_OPERATOR_CLEAR);
	cairo_paint(cr);
	cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
}

/* Are the two the same, point for point? */
bool qoo_same_picture(struct wlr_buffer *one, struct wlr_buffer *two) {
	if (!one || !two || one->impl != &buffer_impl || two->impl != &buffer_impl) {
		return one == two;
	}
	struct qoo_buffer *a = wl_container_of(one, a, base), *b = wl_container_of(two, b, base);
	return one->width == two->width && one->height == two->height && held(a) == held(b) &&
		!memcmp(cairo_image_surface_get_data(a->surface), cairo_image_surface_get_data(b->surface),
			held(a));
}

void qoo_canvas_end(cairo_t *cr) {
	cairo_surface_t *surface = cairo_get_target(cr);
	cairo_destroy(cr);
	cairo_surface_flush(surface);
}

PangoLayout *qoo_text_layout(cairo_t *cr, const char *font, const char *text,
		int max_width) {
	PangoLayout *layout = layout_create(cr);
	PangoFontDescription *desc = pango_font_description_from_string(font);
	pango_layout_set_font_description(layout, desc);
	pango_font_description_free(desc);
	pango_layout_set_text(layout, text, -1);
	if (max_width > 0) {
		pango_layout_set_width(layout, max_width * PANGO_SCALE);
		pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_END);
	}
	return layout;
}

void qoo_text_size(const char *font, const char *text, int max_width,
		int *width, int *height) {
	static cairo_surface_t *probe;
	if (!probe) {
		probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
	}
	cairo_t *cr = cairo_create(probe);
	PangoLayout *layout = qoo_text_layout(cr, font, text, max_width);
	pango_layout_get_pixel_size(layout, width, height);
	g_object_unref(layout);
	cairo_destroy(cr);
}

/* Pango widens its middle ellipsis to fill the line. Keep its cluster-safe
 * cut, but typeset a real ellipsis. Prefer a nearby whole word on either side. */
static void shorten_name(PangoLayout *layout) {
	pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_MIDDLE);
	if (!pango_layout_is_ellipsized(layout)) return;
	PangoLayoutLine *line = pango_layout_get_line_readonly(layout, 0);
	for (GSList *run = line->runs; run; run = run->next) {
		PangoItem *item = ((PangoGlyphItem *)run->data)->item;
		if (!(item->analysis.flags & PANGO_ANALYSIS_FLAG_IS_ELLIPSIS)) continue;

		const char *text = pango_layout_get_text(layout);
		int n;
		const PangoLogAttr *at = pango_layout_get_log_attrs_readonly(layout, &n);
		int left = g_utf8_pointer_to_offset(text, text + item->offset);
		int right = g_utf8_pointer_to_offset(text, text + item->offset + item->length);
		for (int i = left; i > 0 && left - i <= 3; i--) {
			if (at[i].is_word_end) { left = i; break; }
		}
		for (int i = right; i < n - 1 && i - right <= 3; i++) {
			if (at[i].is_word_start) { right = i; break; }
		}
		while (left && at[left - 1].is_white) left--;
		while (right < n - 1 && at[right].is_white) right++;
		int bytes = g_utf8_offset_to_pointer(text, left) - text;
		char *name = g_strdup_printf("%.*s…%s", bytes, text, g_utf8_offset_to_pointer(text, right));
		pango_layout_set_text(layout, name, -1);
		g_free(name);
		return;
	}
}

/* Draw one line of text with its top-left at (x, y). Returns its width. */
static int draw_line(cairo_t *cr, const char *font, const char *text, double x,
		double y, int max_width, const float rgba[4], bool keep_end) {
	PangoLayout *layout = qoo_text_layout(cr, font, text, max_width);
	if (keep_end && max_width > 0) shorten_name(layout);
	int width = 0, height = 0;
	pango_layout_get_pixel_size(layout, &width, &height);
	cairo_set_source_rgba(cr, rgba[0], rgba[1], rgba[2], rgba[3]);
	cairo_move_to(cr, x, y);
	pango_cairo_show_layout(cr, layout);
	g_object_unref(layout);
	return width;
}

int qoo_text_draw(cairo_t *cr, const char *font, const char *text, double x,
		double y, int max_width, const float rgba[4]) {
	return draw_line(cr, font, text, x, y, max_width, rgba, false);
}

/* Names that begin alike may only differ at the end. */
int qoo_text_name(cairo_t *cr, const char *font, const char *text, double x,
		double y, int max_width, const float rgba[4]) {
	return draw_line(cr, font, text, x, y, max_width, rgba, true);
}

/* The words of somebody else's menu, in “these”, are in bold. */
static void bold_said(PangoLayout *layout, const char *text) {
	PangoAttrList *bold = pango_attr_list_new();
	const char *from = text, *to;
	while ((from = strstr(from, "“")) && (to = strstr(from, "”"))) {
		PangoAttribute *said = pango_attr_weight_new(PANGO_WEIGHT_BOLD);
		said->start_index = from + strlen("“") - text;
		said->end_index = to - text;
		pango_attr_list_insert(bold, said);
		from = to;
	}
	pango_layout_set_attributes(layout, bold);
	pango_attr_list_unref(bold);
}

/*
 * Draw a paragraph, wrapped to `width` and cut off (with an ellipsis) after
 * max_lines. Returns its height. With cr NULL it only measures.
 */
enum { KEEP_END = 1, SAID_BOLD = 2 };
static int text_block(cairo_t *cr, const char *font, const char *text, double x,
		double y, int width, int max_lines, const float *rgba, int how) {
	static cairo_surface_t *probe;
	cairo_t *use = cr;
	if (!use) {
		if (!probe) {
			probe = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, 1, 1);
		}
		use = cairo_create(probe);
	}
	PangoLayout *layout = qoo_text_layout(use, font, text, width);
	pango_layout_set_wrap(layout, PANGO_WRAP_WORD_CHAR);
	pango_layout_set_height(layout, -max_lines);
	if (how & KEEP_END) pango_layout_set_ellipsize(layout, PANGO_ELLIPSIZE_MIDDLE);
	if (how & SAID_BOLD) bold_said(layout, text);
	int w = 0, h = 0;
	pango_layout_get_pixel_size(layout, &w, &h);
	if (cr) {
		cairo_set_source_rgba(cr, rgba[0], rgba[1], rgba[2], rgba[3]);
		cairo_move_to(cr, x, y);
		pango_cairo_show_layout(cr, layout);
	} else {
		cairo_destroy(use);
	}
	g_object_unref(layout);
	return h;
}

int qoo_text_block(cairo_t *cr, const char *font, const char *text, double x,
		double y, int width, int max_lines, const float *rgba) {
	return text_block(cr, font, text, x, y, width, max_lines, rgba, 0);
}

/* All of it, with what is in “quotes” in bold. */
int qoo_text_said(cairo_t *cr, const char *font, const char *text, double x, double y,
		int width, const float *rgba) {
	return text_block(cr, font, text, x, y, width, INT_MAX, rgba, SAID_BOLD);
}

int qoo_text_name_block(cairo_t *cr, const char *font, const char *text, double x,
		double y, int width, int max_lines, const float *rgba) {
	return text_block(cr, font, text, x, y, width, max_lines, rgba, KEEP_END);
}

/* 11 by 12: what an admin does, and what is theirs. */
void qoo_draw_shield(cairo_t *cr, double x, double y) {
	cairo_new_path(cr);
	cairo_move_to(cr, x + 5.5, y);
	cairo_curve_to(cr, x + 7.5, y + 1.6, x + 9.2, y + 2, x + 11, y + 2);
	cairo_curve_to(cr, x + 11.2, y + 7.4, x + 9.4, y + 10.6, x + 5.5, y + 12.4);
	cairo_curve_to(cr, x + 1.6, y + 10.6, x - 0.2, y + 7.4, x, y + 2);
	cairo_curve_to(cr, x + 1.8, y + 2, x + 3.5, y + 1.6, x + 5.5, y);
	cairo_close_path(cr);
	cairo_fill(cr);
}

/* A rounded tile carrying the first letter of a name, tinted by the name:
 * the stand-in for an app that has no icon. */
void qoo_draw_letter_tile(cairo_t *cr, const char *name, double x, double y,
		double size) {
	static const float tints[][3] = {
		{0.33f, 0.55f, 0.90f}, {0.90f, 0.52f, 0.25f}, {0.32f, 0.70f, 0.48f},
		{0.82f, 0.40f, 0.62f}, {0.58f, 0.47f, 0.88f}, {0.80f, 0.68f, 0.25f},
		{0.28f, 0.68f, 0.72f}, {0.85f, 0.38f, 0.36f},
	};
	if (!name || !name[0]) {
		name = "?";
	}
	unsigned hash = 5381;
	for (const char *p = name; *p; p++) {
		hash = hash * 33 + (unsigned char)*p;
	}
	const float *tint = tints[hash % (sizeof(tints) / sizeof(tints[0]))];
	qoo_rounded_rect(cr, x, y, size, size, size / 4);
	cairo_set_source_rgb(cr, tint[0], tint[1], tint[2]);
	cairo_fill(cr);

	char letter[8] = {0};
	size_t len = 1;
	unsigned char first = (unsigned char)name[0];
	if (first >= 0xf0) len = 4;
	else if (first >= 0xe0) len = 3;
	else if (first >= 0xc0) len = 2;
	memcpy(letter, name, strnlen(name, len));
	if (letter[0] >= 'a' && letter[0] <= 'z') {
		letter[0] -= 32;
	}
	char font[32];
	snprintf(font, sizeof(font), "Sans Bold %d", (int)(size * 0.42));
	int tw, th;
	qoo_text_size(font, letter, 0, &tw, &th);
	const float white[4] = {1, 1, 1, 0.96f};
	qoo_text_draw(cr, font, letter, x + (size - tw) / 2.0, y + (size - th) / 2.0,
		0, white);
}
