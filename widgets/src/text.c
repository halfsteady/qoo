/* Text: which type, how big it comes out, and what is cut off. */
#include <fontconfig/fontconfig.h>
#include <math.h>
#include <pango/pangofc-fontmap.h>
#include <stdio.h>
#include <string.h>

#include "rt.h"

static PangoContext *context;

bool text_init(const char *assets) {
	char path[4096];
	snprintf(path, sizeof(path), "%s/InterVariable.ttf", assets);
	bool there = FcConfigAppFontAddFile(FcConfigGetCurrent(), (const FcChar8 *)path);
	PangoFontMap *map = pango_cairo_font_map_get_default();
	pango_cairo_font_map_set_resolution(PANGO_CAIRO_FONT_MAP(map), 72); // a point is a point
	context = pango_font_map_create_context(map);
	/* The same words are as wide at every size they are seen at. */
	cairo_font_options_t *options = cairo_font_options_create();
	cairo_font_options_set_hint_style(options, CAIRO_HINT_STYLE_NONE);
	cairo_font_options_set_hint_metrics(options, CAIRO_HINT_METRICS_OFF);
	cairo_font_options_set_antialias(options, CAIRO_ANTIALIAS_GRAY);
	pango_cairo_context_set_font_options(context, options);
	cairo_font_options_destroy(options);
	pango_context_set_round_glyph_positions(context, FALSE);
	return there;
}

PangoFontDescription *text_font(int family, float size, int weight, bool italic) {
	static const char *const families[] = {"Inter Variable, Inter, sans-serif",
		"JetBrains Mono, DejaVu Sans Mono, monospace", "Source Serif 4, Noto Serif, DejaVu Serif, serif"};
	PangoFontDescription *font = pango_font_description_new();
	if (family < 0 || family > 2) family = 0;
	size = fminf(fmaxf(size, 0.1f), 4000);
	weight = weight < 1 ? 400 : weight > 1000 ? 1000 : weight;
	pango_font_description_set_family_static(font, families[family]);
	pango_font_description_set_absolute_size(font, size * PANGO_SCALE);
	pango_font_description_set_weight(font, weight);
	if (italic) pango_font_description_set_style(font, PANGO_STYLE_ITALIC);
	return font;
}

static void attr(PangoAttrList *list, PangoAttribute *a, const struct run *run) {
	a->start_index = run->start;
	a->end_index = run->end;
	pango_attr_list_insert(list, a);
}

/* What is left of the line Pango puts behind the "…", which looks like a space in a name
 * that has none there. So the line is made shorter by that. */
static void close_up(PangoLayout *layout) {
	PangoLayoutLine *line = pango_layout_is_ellipsized(layout) ? pango_layout_get_line_readonly(layout, 0) : NULL;
	for (GSList *l = line ? line->runs : NULL; l; l = l->next) {
		PangoGlyphItem *run = l->data;
		if (!(run->item->analysis.flags & PANGO_ANALYSIS_FLAG_IS_ELLIPSIS) || !run->glyphs->num_glyphs) continue;
		PangoGlyphInfo *last = &run->glyphs->glyphs[run->glyphs->num_glyphs - 1];
		PangoRectangle box;
		pango_font_get_glyph_extents(run->item->analysis.font, last->glyph, NULL, &box);
		int more = last->geometry.width - box.width;
		if (more > 0) pango_layout_set_width(layout, pango_layout_get_width(layout) - more);
		return;
	}
}

PangoLayout *text_layout(struct node *n, float width) {
	if (n->layout && n->layout_w == width) return n->layout;
	if (!n->layout) {
		n->layout = pango_layout_new(context);
		pango_layout_set_text(n->layout, n->text, -1);
		PangoAttrList *list = pango_attr_list_new();
		for (int i = 0; i < n->nruns; i++) {
			struct run *r = &n->runs[i];
			PangoFontDescription *font = text_font(r->font, r->size, r->weight, r->italic);
			attr(list, pango_attr_font_desc_new(font), r);
			pango_font_description_free(font);
			attr(list, pango_attr_foreground_new(r->color.r * 65535, r->color.g * 65535, r->color.b * 65535), r);
			attr(list, pango_attr_foreground_alpha_new(fmaxf(r->color.a, 0.001f) * 65535), r);
			if (r->strike) attr(list, pango_attr_strikethrough_new(TRUE), r);
			if (r->underline) attr(list, pango_attr_underline_new(PANGO_UNDERLINE_SINGLE), r);
			if (r->tabular) attr(list, pango_attr_font_features_new("tnum=1"), r);
			/* (Large type is set closer, small capitals further apart.) */
			float apart = r->spaced ? r->size * 0.06f : r->size >= 22 && !r->font ? -r->size * 0.022f : 0;
			if (apart) attr(list, pango_attr_letter_spacing_new(apart * PANGO_SCALE), r);
		}
		pango_layout_set_attributes(n->layout, list);
		pango_attr_list_unref(list);
		pango_layout_set_alignment(n->layout, n->halign);
		pango_layout_set_wrap(n->layout, PANGO_WRAP_WORD_CHAR);
		if (n->line_h > 0) pango_layout_set_line_spacing(n->layout, n->line_h);
		if (n->middle) {
			pango_layout_set_ellipsize(n->layout, PANGO_ELLIPSIZE_MIDDLE); // (of one line: Pango does no more)
		} else if (n->lines > 0) {
			pango_layout_set_ellipsize(n->layout, PANGO_ELLIPSIZE_END);
			pango_layout_set_height(n->layout, -n->lines);
		}
	}
	pango_layout_set_width(n->layout, width < 0 ? -1 : (int)ceilf(width * PANGO_SCALE));
	if (n->middle) close_up(n->layout);
	n->layout_w = width;
	return n->layout;
}

void text_size(struct node *n, float width, float *w, float *h) {
	PangoRectangle box;
	pango_layout_get_extents(text_layout(n, width), NULL, &box);
	*w = ceilf(box.width / (float)PANGO_SCALE);
	*h = ceilf(box.height / (float)PANGO_SCALE);
	/* (A layout as wide as it may be is that wide, also when its lines are aligned.) */
	if (width >= 0 && *w > ceilf(width)) *w = ceilf(width);
}

/* The longest word: less, and it is cut in the middle. What may be cut off can do with a
 * few letters. */
float text_least(struct node *n) {
	float w, h, whole;
	text_size(n, -1, &whole, &h);
	if (n->lines > 0) return fminf(whole, (n->nruns ? n->runs[0].size : 14) * 2.2f);
	if (!strpbrk(n->text, " \n-")) return whole;
	pango_layout_set_wrap(text_layout(n, 0), PANGO_WRAP_WORD);
	n->layout_w = -2;
	text_size(n, 0.01f, &w, &h);
	PangoRectangle box;
	pango_layout_get_extents(n->layout, NULL, &box);
	w = ceilf(box.width / (float)PANGO_SCALE);
	pango_layout_set_wrap(n->layout, PANGO_WRAP_WORD_CHAR);
	n->layout_w = -2;
	return fminf(w, whole);
}

/* What is in a text field. (The caller lets go of it.) */
PangoLayout *edit_layout(struct node *n, const char *text, float width) {
	PangoLayout *layout = pango_layout_new(context);
	PangoFontDescription *font = text_font(n->mono ? 1 : 0, n->size, n->heavy ? n->heavy : 400, false);
	pango_layout_set_font_description(layout, font);
	pango_font_description_free(font);
	pango_layout_set_text(layout, text, -1);
	if (n->secret && text != n->hint) { // (as long as it is, byte for byte: so a caret is where it was)
		char *stars = strdup(text);
		memset(stars, '*', strlen(stars));
		pango_layout_set_text(layout, stars, -1);
		free(stars);
	}
	if (n->many) {
		pango_layout_set_width(layout, ceilf(width * PANGO_SCALE));
		pango_layout_set_wrap(layout, PANGO_WRAP_WORD_CHAR);
		pango_layout_set_line_spacing(layout, 1.2);
		pango_layout_set_alignment(layout, n->halign);
	} else {
		pango_layout_set_single_paragraph_mode(layout, TRUE);
	}
	return layout;
}
