/* One editable line per open popup. Rows and pieces are rebuilt as results
 * change, so keep byte positions and the last drawn text, never a row pointer. */
#include <math.h>
#include <pango/pangocairo.h>
#include <string.h>

#include "shell.h"

static void cancel(struct qoo_field *f) {
	if (f->paste) qoo_clip_read_end(f->paste);
	f->paste = NULL;
}

void qoo_field_clear(struct qoo_launcher *launcher) {
	struct qoo_field *f = &launcher->field;
	cancel(f);
	g_clear_object(&f->layout);
	*f = (struct qoo_field){0};
}

static struct qoo_field *focus(struct qoo_launcher *launcher, const char *id, const char *value) {
	struct qoo_field *f = &launcher->field;
	if (strcmp(id, f->id) || strcmp(value, f->value)) {
		qoo_field_clear(launcher);
		g_strlcpy(f->id, id, sizeof(f->id));
		g_strlcpy(f->value, value, sizeof(f->value));
		f->caret = f->anchor = strlen(f->value);
	}
	return f;
}

void qoo_field_describe(struct qoo_launcher *launcher, FILE *out, const char *id) {
	struct qoo_field *f = &launcher->field;
	if (f->id[0] && !strcmp(id, f->id)) {
		fprintf(out, ",\"caret\":%d,\"anchor\":%d", f->caret, f->anchor);
	}
}

/* A cursor position is between whole letters, including a base with
 * combining marks or the several characters that can make one emoji. */
static int step(const char *value, int pos, int by, bool word) {
	PangoLogAttr at[sizeof(((struct qoo_field *)0)->value) + 4];
	int n = g_utf8_strlen(value, -1), i = g_utf8_pointer_to_offset(value, value + pos);
	pango_get_log_attrs(value, -1, -1, NULL, at, n + 1);
	while (by < 0 ? i > 0 : i < n) {
		i += by;
		if (at[i].is_cursor_position && (!word || (by < 0 ? at[i].is_word_start : at[i].is_word_end))) break;
	}
	return g_utf8_offset_to_pointer(value, i) - value;
}

static void paste_done(void *data, const char *words, const char *why) {
	struct qoo_launcher *launcher = data;
	launcher->field.paste = NULL;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_grant *loan = qoo_lent(cursor);
	if (why || !words || cursor->server->locked ||
			launcher->field.generation != qoo_clip_generation(cursor) ||
			(loan ? loan->id : 0) != launcher->field.loan ||
			(loan && (loan->revision != launcher->field.revision || !qoo_clip_readable(cursor, loan)))) return;
	if (loan) qoo_clip_record(cursor->server, loan, true);
	/* Keep one more character to know whether the last letter fits in full. */
	char line[sizeof(launcher->field.value) + 4];
	int n = 0, keep = 0;
	while (*words && n < (int)sizeof(launcher->field.value)) {
		gunichar c = g_utf8_get_char_validated(words, -1);
		if (c == (gunichar)-1 || c == (gunichar)-2) {
			words++;
			continue;
		}
		words = g_utf8_next_char(words);
		if (c == '\r' && *words == '\n') words++;
		if (c == '\r' || c == '\n' || c == 0x85 || c == 0x2028 || c == 0x2029) {
			if (n) line[n++] = ' '; // keep only between lines
			continue;
		}
		if (c == '\t') c = ' ';
		if ((g_unichar_isprint(c) && g_unichar_type(c) != G_UNICODE_FORMAT) || c == 0x200c || c == 0x200d) {
			n += g_unichar_to_utf8(c, line + n);
			keep = n;
		}
	}
	line[keep] = '\0';
	if (keep) qoo_launcher_insert(launcher, line);
}

/* A true result consumes the key. Only a change of text needs committing. */
bool qoo_field_key(struct qoo_launcher *launcher, const char *id, char *value, size_t size,
		xkb_keysym_t sym, const char *text) {
	struct qoo_field *f = focus(launcher, id, value);
	int left = MIN(f->caret, f->anchor), right = MAX(f->caret, f->anchor), end = strlen(value);
	uint32_t mods = launcher->mods;
	bool shift = mods & WLR_MODIFIER_SHIFT;
	bool cmd = (mods & WLR_MODIFIER_LOGO) && launcher->mac;
	bool ctrl = mods & WLR_MODIFIER_CTRL;
	bool word = ctrl || (launcher->mac && (mods & WLR_MODIFIER_ALT));
	f->clicked = 0;
	f->changed = false;
	struct qoo_cursor *cursor = launcher->cursor;
	struct qoo_grant *loan = qoo_lent(cursor);
	if (ctrl || cmd) {
		if (sym == XKB_KEY_a) {
			cancel(f);
			f->anchor = 0;
			f->caret = end;
			return true;
		}
		if (sym == XKB_KEY_v) {
			cancel(f);
			if (loan && !qoo_clip_readable(cursor, loan)) return true;
			f->generation = qoo_clip_generation(cursor);
			f->loan = loan ? loan->id : 0;
			f->revision = loan ? loan->revision : 0;
			const char *why;
			f->paste = qoo_clip_read(launcher->cursor, paste_done, launcher, &why);
			return true;
		}
		if (sym == XKB_KEY_c || sym == XKB_KEY_x) {
			if (left == right || (loan && !qoo_clip_allowed(cursor, loan))) return true;
			char *copy = g_strndup(value + left, right - left);
			bool copied = qoo_clip_set(launcher->cursor, copy);
			g_free(copy);
			if (copied && loan) {
				cursor->clip_grant = loan->id;
				qoo_clip_record(cursor->server, loan, false);
			}
			if (!copied || sym == XKB_KEY_c) return true;
			sym = XKB_KEY_Delete;
		}
	}
	if (sym == XKB_KEY_Left || sym == XKB_KEY_Right || sym == XKB_KEY_Home || sym == XKB_KEY_End) {
		bool back = sym == XKB_KEY_Left || sym == XKB_KEY_Home;
		cancel(f);
		if (cmd || sym == XKB_KEY_Home || sym == XKB_KEY_End) f->caret = back ? 0 : end;
		else if (!shift && left != right) f->caret = back ? left : right;
		else f->caret = step(value, f->caret, back ? -1 : 1, word);
		if (!shift) f->anchor = f->caret;
		return true;
	}
	int n = 0;
	if (sym == XKB_KEY_BackSpace || sym == XKB_KEY_Delete) {
		if (left == right) {
			if (sym == XKB_KEY_BackSpace) left = cmd ? 0 : step(value, left, -1, word);
			else right = step(value, right, 1, word);
		}
	} else if (text && (unsigned char)*text >= 0x20 && *text != 0x7f) {
		n = strlen(text);
		int room = size - 1 - (end - right + left);
		if (n > room) {
			int next = room + 1;
			while ((text[next] & 0xc0) == 0x80) next++;
			n = step(text, next, -1, false);
			if (!n) return true;
		}
	} else {
		return false;
	}
	cancel(f);
	memmove(value + left + n, value + right, end - right + 1);
	if (n) memcpy(value + left, text, n);
	f->changed = strcmp(value, f->value) != 0;
	strcpy(f->value, value);
	f->caret = f->anchor = left + n;
	/* Inserting a base before combining marks can join the two sides. */
	if (f->caret && f->caret < (int)strlen(value)) {
		f->caret = f->anchor = step(value, step(value, f->caret, -1, false), 1, false);
	}
	return true;
}

void qoo_field_draw(struct qoo_launcher *launcher, cairo_t *cr, const char *id, const char *font,
		const char *value, double x, double y, int width, int height, const float *ink) {
	struct qoo_field *f = focus(launcher, id, value);
	f->seen = true;
	g_clear_object(&f->layout);
	f->layout = qoo_text_layout(cr, font, value, 0);
	PangoRectangle strong;
	pango_layout_get_cursor_pos(f->layout, f->caret, &strong, NULL);
	int w, h;
	pango_layout_get_pixel_size(f->layout, &w, &h);
	double caret = strong.x / (double)PANGO_SCALE;
	width = MAX(1, width);
	f->scroll = CLAMP(f->scroll, caret - width, caret);
	f->scroll = CLAMP(f->scroll, 0, MAX(0, w - width));
	f->box = (struct wlr_box){x - 9, y, width + 20, height};
	f->origin = x - f->scroll;
	cairo_save(cr);
	cairo_rectangle(cr, x - 1, y, width + 4, height);
	cairo_clip(cr);
	if (f->anchor != f->caret) {
		int *ranges, n;
		pango_layout_line_get_x_ranges(pango_layout_get_line_readonly(f->layout, 0),
			MIN(f->anchor, f->caret), MAX(f->anchor, f->caret), &ranges, &n);
		cairo_set_source_rgba(cr, 0.25, 0.55, 1, 0.58);
		for (int i = 0; i < n * 2; i += 2) {
			cairo_rectangle(cr, f->origin + ranges[i] / (double)PANGO_SCALE, y + 2,
				(ranges[i + 1] - ranges[i]) / (double)PANGO_SCALE, height - 4);
		}
		cairo_fill(cr);
		g_free(ranges);
	}
	cairo_set_source_rgba(cr, ink[0], ink[1], ink[2], ink[3]);
	cairo_move_to(cr, f->origin, y + (height - h) / 2.0);
	pango_cairo_show_layout(cr, f->layout);
	const float *color = launcher->cursor->color;
	cairo_set_source_rgb(cr, color[0], color[1], color[2]);
	cairo_rectangle(cr, f->origin + caret - 1, y + 3, 1.5, height - 6);
	cairo_fill(cr);
	cairo_restore(cr);
}

bool qoo_field_point(struct qoo_launcher *launcher, double x, double y, bool extend) {
	struct qoo_field *f = &launcher->field;
	x -= launcher->x;
	y -= launcher->y;
	if (!f->layout || (!extend && !wlr_box_contains_point(&f->box, x, y))) return false;
	cancel(f);
	int i, trailing;
	bool inside = pango_layout_xy_to_index(f->layout, (x - f->origin) * PANGO_SCALE, 0, &i, &trailing);
	f->caret = g_utf8_offset_to_pointer(f->value + i, trailing) - f->value;
	if (!extend) f->anchor = f->caret;
	uint32_t now = qoo_now_msec();
	if (!extend && !launcher->pressed && inside && f->clicked && now - f->clicked < 400 &&
			fabs(x - f->click_x) < 5 && fabs(y - f->click_y) < 5 &&
			g_unichar_isalnum(g_utf8_get_char(f->value + i))) {
		f->caret = step(f->value, i, 1, true);
		f->anchor = step(f->value, f->caret, -1, true);
		f->clicked = 0;
	} else {
		f->clicked = extend || launcher->pressed ? 0 : now;
		f->click_x = x;
		f->click_y = y;
	}
	return true;
}

bool qoo_field_find(struct qoo_launcher *launcher, char *find, size_t size, bool field,
		xkb_keysym_t sym, const char *text) {
	if (sym == XKB_KEY_Escape && find[0]) {
		find[0] = '\0';
		launcher->field.changed = true;
		return true;
	}
	if (!field && !((sym == XKB_KEY_BackSpace && find[0]) ||
			(text && *text && sym != XKB_KEY_space) ||
			(sym == XKB_KEY_v && (launcher->mods & (WLR_MODIFIER_CTRL | WLR_MODIFIER_LOGO))))) return false;
	return qoo_field_key(launcher, "find", find, size, sym, text);
}
