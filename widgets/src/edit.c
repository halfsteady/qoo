/*
 * Text fields. Several people can be in one at a time, each with a caret of their own in
 * their own colour: what one types moves the carets that come after it, and no other.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon-keysyms.h>

#include "rt.h"

/* Where in `kept` what is in it is. */
uint64_t edit_key_of(struct node *n, struct person *who) {
	return n->each && who ? (n->id * 0x9e3779b97f4a7c15ull) ^ (((uint64_t)who->id << 1 | 1) * 0xc2b2ae3d27d4eb4full) : n->id;
}

/* What is in it: what the widget says, or if it says nothing, what was typed. */
const char *edit_text(struct scene *scene, struct node *n, struct person *who) {
	struct kept *kept = scene_kept(scene, edit_key_of(n, who), false);
	if (kept && kept->own && kept->text) return kept->text;
	return n->text ? n->text : "";
}

static float inner_w(struct node *n) { return fmaxf(n->w - n->pad[1] - n->pad[3], 1); }

/* Do they write there, or have they begun to? */
static bool writes(struct scene *scene, struct node *n, struct person *p) {
	return (p->typing && p->edit.node == n->id) || edit_text(scene, n, p)[0];
}

/* Where somebody's text is. With several at a time in one where each writes something of their
 * own, they are beside each other. Returns how many there are. */
static int place_of(struct scene *scene, struct node *n, struct person *who, float *x, float *w) {
	*x = n->x + n->pad[3];
	*w = inner_w(n);
	if (!n->each || !scene || !who) return 1;
	int count = 0, at = 0;
	for (int i = 0; i < scene->npeople; i++) {
		struct person *p = &scene->people[i];
		if (p == who) at = count;
		count += p == who || writes(scene, n, p);
	}
	float gap = count > 1 ? 14 : 0, one = fmaxf((*w - gap * (count - 1)) / count, 1);
	*x += at * (one + gap);
	*w = one;
	return count;
}
static float inner_h(struct node *n) { return fmaxf(n->h - n->pad[0] - n->pad[2], 1); }

static int prev_char(const char *s, int at) {
	if (at <= 0) return 0;
	do at--; while (at > 0 && (s[at] & 0xc0) == 0x80);
	return at;
}

static int next_char(const char *s, int at) {
	if (!s[at]) return at;
	do at++; while ((s[at] & 0xc0) == 0x80);
	return at;
}

static bool wordy(char c) {
	return (c & 0x80) || (c >= '0' && c <= '9') || ((c | 32) >= 'a' && (c | 32) <= 'z') || c == '_' || c == '\'';
}

static int prev_word(const char *s, int at) {
	while (at > 0 && !wordy(s[prev_char(s, at)])) at = prev_char(s, at);
	while (at > 0 && wordy(s[prev_char(s, at)])) at = prev_char(s, at);
	return at;
}

static int next_word(const char *s, int at) {
	while (s[at] && !wordy(s[at])) at = next_char(s, at);
	while (s[at] && wordy(s[at])) at = next_char(s, at);
	return at;
}

static void clamp(struct edit *e, const char *text) {
	int n = strlen(text);
	if (e->caret > n) e->caret = n;
	if (e->mark > n) e->mark = n;
	while (e->caret > 0 && (text[e->caret] & 0xc0) == 0x80) e->caret--;
	while (e->mark > 0 && (text[e->mark] & 0xc0) == 0x80) e->mark--;
}

/* How far what is in it has been moved, to show the caret of whoever typed last. */
static void reveal(struct scene *scene, struct person *who, struct node *n) {
	struct kept *kept = scene_kept(scene, edit_key_of(n, who), true);
	float left, wide;
	place_of(scene, n, who, &left, &wide);
	PangoLayout *layout = edit_layout(n, edit_text(scene, n, who), wide);
	PangoRectangle at;
	pango_layout_get_cursor_pos(layout, who->edit.caret, &at, NULL);
	int tw, th;
	pango_layout_get_pixel_size(layout, &tw, &th);
	float from, to, room, all;
	if (n->many) {
		from = at.y / (float)PANGO_SCALE;
		to = from + at.height / (float)PANGO_SCALE;
		room = inner_h(n);
		all = th;
	} else {
		from = at.x / (float)PANGO_SCALE;
		to = from + 2;
		room = wide;
		all = tw + 2;
	}
	if (to - kept->scrolled > room) kept->scrolled = to - room;
	if (from - kept->scrolled < 0) kept->scrolled = from;
	kept->scrolled = fmaxf(0, fminf(kept->scrolled, fmaxf(all - room, 0)));
	g_object_unref(layout);
}

/* `from` to `to` becomes `text`; everybody's caret stays where it was in the words.
 * (One at the very place stays before it: so two who begin at the same place do not mix.) */
static void replace(struct scene *scene, struct person *who, struct node *n, int from, int to, const char *text) {
	const char *was = edit_text(scene, n, who);
	int len = strlen(was), add = strlen(text);
	if (len - (to - from) + add > 256 * 1024) return;
	char *now = malloc(len - (to - from) + add + 1);
	memcpy(now, was, from);
	memcpy(now + from, text, add);
	strcpy(now + from + add, was + to);
	for (int i = 0; i < scene->npeople; i++) {
		struct person *p = &scene->people[i];
		if (p->edit.node != n->id || (n->each && p != who)) continue;
		int *of[] = {&p->edit.caret, &p->edit.mark};
		for (int k = 0; k < 2; k++) {
			if (p == who) *of[k] = from + add;
			else if (*of[k] > to || (*of[k] == to && to > from)) *of[k] += add - (to - from);
			else if (*of[k] > from) *of[k] = from;
		}
	}
	struct kept *kept = scene_kept(scene, edit_key_of(n, who), true);
	free(kept->text);
	kept->text = now;
	kept->person = n->each ? who->id : 0;
	kept->own = true; // (until the widget has had its say: see scene_update)
	who->edit.goal = -1;
	uint64_t id = n->id;
	if (!JS_IsUndefined(n->on[ON_CHANGE])) {
		JSValue arg = JS_NewString(scene->ctx, now);
		JSValue fn = JS_DupValue(scene->ctx, n->on[ON_CHANGE]);
		scene_call(scene, fn, who, 1, &arg);
		JS_FreeValue(scene->ctx, fn);
	}
	if ((n = scene_node(scene, id))) {
		reveal(scene, who, n);
		scene_damage(scene, n->x, n->y, n->w, n->h);
	}
}

void edit_insert(struct scene *scene, struct person *who, struct node *n, const char *text) {
	if (n->off) return;
	clamp(&who->edit, edit_text(scene, n, who));
	char *clean = NULL;
	if (!n->many && strpbrk(text, "\r\n")) {
		clean = strdup(text);
		for (char *p = clean; *p; p++) if (*p == '\n' || *p == '\r') *p = ' ';
		text = clean;
	}
	int a = who->edit.caret, b = who->edit.mark;
	replace(scene, who, n, a < b ? a : b, a < b ? b : a, text);
	free(clean);
}

void edit_place(struct scene *scene, struct person *who, struct node *n, float x, float y, bool extend, int clicks) {
	const char *text = edit_text(scene, n, who);
	struct kept *kept = scene_kept(scene, edit_key_of(n, who), true);
	float left, wide;
	place_of(scene, n, who, &left, &wide);
	PangoLayout *layout = edit_layout(n, text, wide);
	x -= left - (n->many ? 0 : kept->scrolled);
	if (n->many) {
		y -= n->y + n->pad[0] - kept->scrolled;
	} else {
		y = 1;
	}
	int at, more;
	pango_layout_xy_to_index(layout, x * PANGO_SCALE, y * PANGO_SCALE, &at, &more);
	while (more-- > 0) at = next_char(text, at);
	g_object_unref(layout);
	who->edit.caret = at;
	if (!extend) who->edit.mark = at;
	who->edit.goal = -1;
	if (clicks == 2 && !n->secret) {
		int a = at, b = at;
		while (a > 0 && wordy(text[prev_char(text, a)])) a = prev_char(text, a);
		while (text[b] && wordy(text[b])) b = next_char(text, b);
		who->edit.mark = a;
		who->edit.caret = b;
	} else if (clicks >= 3) {
		int a = at, b = at;
		while (a > 0 && text[a - 1] != '\n') a--;
		while (text[b] && text[b] != '\n') b++;
		who->edit.mark = a;
		who->edit.caret = b;
	}
	scene_damage(scene, n->x, n->y, n->w, n->h);
}

static int up_down(struct scene *scene, struct person *who, struct node *n, int by) {
	const char *text = edit_text(scene, n, who);
	PangoLayout *layout = edit_layout(n, text, inner_w(n));
	int line, x, at, more;
	pango_layout_index_to_line_x(layout, who->edit.caret, FALSE, &line, &x);
	if (who->edit.goal < 0) who->edit.goal = x;
	line += by;
	if (line < 0) {
		at = 0;
	} else if (line >= pango_layout_get_line_count(layout)) {
		at = strlen(text);
	} else {
		pango_layout_line_x_to_index(pango_layout_get_line_readonly(layout, line), who->edit.goal, &at, &more);
		while (more-- > 0) at = next_char(text, at);
	}
	g_object_unref(layout);
	return at;
}

/* True: it was for the field. */
bool edit_key(struct scene *scene, struct person *who, struct node *n, uint32_t sym, const char *typed, uint32_t mods) {
	const char *text = edit_text(scene, n, who);
	struct edit *e = &who->edit;
	clamp(e, text);
	bool ctrl = mods & MOD_CTRL, shift = mods & MOD_SHIFT;
	int a = e->caret < e->mark ? e->caret : e->mark, b = e->caret < e->mark ? e->mark : e->caret, to = -1;
	float goal = -1;
	switch (sym) {
	case XKB_KEY_Left: to = ctrl ? prev_word(text, e->caret) : a != b && !shift ? a : prev_char(text, e->caret); break;
	case XKB_KEY_Right: to = ctrl ? next_word(text, e->caret) : a != b && !shift ? b : next_char(text, e->caret); break;
	case XKB_KEY_Up: case XKB_KEY_Down:
		if (!n->many) return false;
		to = up_down(scene, who, n, sym == XKB_KEY_Up ? -1 : 1);
		goal = e->goal;
		break;
	case XKB_KEY_Home:
		for (to = ctrl || !n->many ? 0 : e->caret; !ctrl && n->many && to > 0 && text[to - 1] != '\n';) to--;
		break;
	case XKB_KEY_End:
		for (to = ctrl || !n->many ? (int)strlen(text) : e->caret; text[to] && text[to] != '\n';) to++;
		break;
	case XKB_KEY_BackSpace:
		if (a == b && ctrl && shift) { // (the line up to here, as elsewhere)
			while (a > 0 && text[a - 1] != '\n') a--;
		} else if (a == b) {
			a = ctrl ? prev_word(text, a) : prev_char(text, a);
		}
		if (a != b) replace(scene, who, n, a, b, "");
		return true;
	case XKB_KEY_Delete:
		if (a == b) b = ctrl ? next_word(text, b) : next_char(text, b);
		if (a != b) replace(scene, who, n, a, b, "");
		return true;
	case XKB_KEY_Return: case XKB_KEY_KP_Enter:
		if (n->many && !ctrl) {
			replace(scene, who, n, a, b, "\n");
		} else if (!JS_IsUndefined(n->on[ON_SUBMIT])) {
			JSValue arg = JS_NewString(scene->ctx, text), fn = JS_DupValue(scene->ctx, n->on[ON_SUBMIT]);
			struct kept *mine = n->each ? scene_kept(scene, edit_key_of(n, who), false) : NULL;
			if (mine) { // (theirs is said, and they can go on with the next)
				free(mine->text);
				mine->text = NULL;
				mine->scrolled = 0;
				*e = (struct edit){.node = n->id};
				scene_damage(scene, n->x, n->y, n->w, n->h);
			}
			scene_call(scene, fn, who, 1, &arg);
			JS_FreeValue(scene->ctx, fn);
		}
		return true;
	case XKB_KEY_Tab:
		if (!n->many) return false;
		replace(scene, who, n, a, b, "\t");
		return true;
	case XKB_KEY_Escape:
		who->edit.node = 0;
		scene_damage(scene, n->x, n->y, n->w, n->h);
		return true;
	}
	if (to >= 0) {
		e->caret = to;
		if (!shift) e->mark = to;
		e->goal = goal;
		reveal(scene, who, n);
		scene_damage(scene, n->x, n->y, n->w, n->h);
		return true;
	}
	if (ctrl && !(mods & MOD_ALT)) {
		uint32_t c = sym | 32;
		if (c == 'a') {
			e->mark = 0;
			e->caret = strlen(text);
			scene_damage(scene, n->x, n->y, n->w, n->h);
		} else if ((c == 'c' || c == 'x') && a != b && !n->secret) {
			char *part = strndup(text + a, b - a);
			if (scene->hooks.copy) scene->hooks.copy(scene->hooks.data, who, part);
			free(part);
			if (c == 'x') replace(scene, who, n, a, b, "");
		} else if (c == 'v') {
			if (scene->hooks.paste) scene->hooks.paste(scene->hooks.data, who);
		} else {
			return false;
		}
		return true;
	}
	if ((mods & MOD_ALT) && !ctrl) return false; // (a shortcut, and no letter)
	if (typed && (unsigned char)typed[0] >= ' ' && typed[0] != 127) {
		replace(scene, who, n, a, b, typed);
		return true;
	}
	return false;
}

/* `who`: only what is theirs. */
static void paint_text(struct scene *scene, cairo_t *cr, struct node *n, struct person *who) {
	const char *text = scene ? edit_text(scene, n, who) : n->text ? n->text : "";
	struct kept *kept = scene ? scene_kept(scene, edit_key_of(n, who), false) : NULL;
	float w, h = inner_h(n), x, y = n->y + n->pad[0];
	int beside = place_of(scene, n, who, &x, &w);
	bool empty = !text[0], in = false;
	PangoLayout *layout = edit_layout(n, empty && n->hint ? n->hint : text, w);
	int tw, th;
	pango_layout_get_pixel_size(layout, &tw, &th);
	float off = kept ? fmaxf(0, fminf(kept->scrolled, fmaxf(n->many ? th - h : tw + 2 - w, 0))) : 0;
	cairo_save(cr);
	cairo_rectangle(cr, x - 2, n->y, w + 4, n->h);
	cairo_clip(cr);
	float left = n->many ? x : x - off, top = n->many ? y - off : y + (h - th) / 2;
	for (int i = 0; scene && i < scene->npeople; i++) { // what each has marked
		struct person *p = &scene->people[i];
		if (!p->typing || p->edit.node != n->id || (who && p != who)) continue;
		in = true;
		clamp(&p->edit, text);
		if (empty || p->edit.caret == p->edit.mark) continue;
		int a = p->edit.caret < p->edit.mark ? p->edit.caret : p->edit.mark;
		int b = p->edit.caret < p->edit.mark ? p->edit.mark : p->edit.caret;
		cairo_set_source_rgba(cr, p->color.r, p->color.g, p->color.b, 0.35);
		PangoLayoutIter *it = pango_layout_get_iter(layout);
		do {
			PangoLayoutLine *line = pango_layout_iter_get_line_readonly(it);
			int from = line->start_index, to = from + line->length;
			if (b < from || a > to) continue;
			PangoRectangle box;
			pango_layout_iter_get_line_extents(it, NULL, &box);
			int *ranges, k;
			pango_layout_line_get_x_ranges(line, a > from ? a : from, b < to ? b : to, &ranges, &k);
			for (int r = 0; r < k; r++) {
				float x1 = (ranges[2 * r] - (n->many ? 0 : 0)) / (float)PANGO_SCALE;
				float x2 = ranges[2 * r + 1] / (float)PANGO_SCALE;
				cairo_rectangle(cr, left + x1, top + box.y / (float)PANGO_SCALE, fmaxf(x2 - x1, 3), box.height / (float)PANGO_SCALE);
				cairo_fill(cr);
			}
			g_free(ranges);
		} while (pango_layout_iter_next_line(it));
		pango_layout_iter_free(it);
	}
	struct rgba c = empty ? color_named("faint") : n->off ? color_named("dim") : n->nruns ? n->runs[0].color : color_named("text");
	if (empty && n->nruns) { // (what can be read there in its own colour can be, fainter)
		c = n->runs[0].color;
		c.a *= 0.45;
	}
	cairo_set_source_rgba(cr, c.r, c.g, c.b, c.a);
	cairo_move_to(cr, left, top);
	pango_cairo_show_layout(cr, layout);
	for (int i = 0; in && i < scene->npeople; i++) {
		struct person *p = &scene->people[i];
		if (!p->typing || p->edit.node != n->id || (who && p != who)) continue;
		PangoRectangle at;
		pango_layout_get_cursor_pos(layout, empty ? 0 : p->edit.caret, &at, NULL);
		cairo_set_source_rgba(cr, p->color.r, p->color.g, p->color.b, 1);
		cairo_rectangle(cr, left + at.x / (float)PANGO_SCALE - 0.5, top + at.y / (float)PANGO_SCALE, 2, at.height / (float)PANGO_SCALE);
		cairo_fill(cr);
	}
	cairo_restore(cr);
	g_object_unref(layout);
	if (beside > 1) { // (whose it is)
		cairo_set_source_rgba(cr, who->color.r, who->color.g, who->color.b, 0.8);
		cairo_rectangle(cr, x, top + th + 2, w, 1.5);
		cairo_fill(cr);
	}
}

void edit_paint(struct scene *scene, cairo_t *cr, struct node *n) {
	bool any = false;
	for (int i = 0; scene && n->each && i < scene->npeople; i++) {
		if (!writes(scene, n, &scene->people[i])) continue;
		paint_text(scene, cr, n, &scene->people[i]);
		any = true;
	}
	if (!any) paint_text(scene, cr, n, NULL);
}
