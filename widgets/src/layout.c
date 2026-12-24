/*
 * Where everything goes: flexbox, as far as widgets need it, and a little more forgiving.
 * What does not fit gets smaller before it runs over, down to what it takes to be read.
 *
 * First sizes are asked for (size_of, which remembers what it said), then, from the
 * outside in, everything gets its place (arrange).
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "rt.h"

#define INF 1e9f
#define KNOWN(v) ((v) < INF / 2)

static float share(struct length l, float of) {
	if (l.v == AUTO) return AUTO;
	if (!l.share) return l.v;
	return KNOWN(of) ? l.v * of / 100 : AUTO;
}

static float bounded(float v, struct length low, struct length high, float of) {
	float a = share(low, of), b = share(high, of);
	if (b != AUTO && v > b) v = b;
	if (a != AUTO && v < a) v = a;
	return v < 0 ? 0 : v;
}

static bool placed(const struct node *n) { // by where it says, not by those before it
	return n->at[0].v != AUTO || n->at[1].v != AUTO || n->at[2].v != AUTO || n->at[3].v != AUTO;
}

#define PADX(n) ((n)->pad[1] + (n)->pad[3])
#define PADY(n) ((n)->pad[0] + (n)->pad[2])
#define MARX(n) ((n)->mar[1] + (n)->mar[3])
#define MARY(n) ((n)->mar[0] + (n)->mar[2])

static void size_of(struct node *n, float aw, float ah, bool fw, bool fh, float *w, float *h);

/* The least it can do with. */
static float least_w(struct node *n) {
	if (n->least >= 0) return n->least;
	float v = 0;
	if (n->width.v != AUTO && !n->width.share) {
		v = n->width.v;
	} else if (n->kind == N_TEXT) {
		v = text_least(n);
	} else if (n->kind == N_ICON) {
		v = n->size;
	} else if (n->kind == N_EDIT) {
		v = 48;
	} else if (n->kind == N_BOX) {
		int i = 0;
		for (struct node *c = n->first; c; c = c->next) {
			if (placed(c)) continue;
			float l = least_w(c) + MARX(c);
			if (n->flow == FLOW_ROW && !n->wrap) v += l + (i++ ? n->gap : 0);
			else if (n->flow == FLOW_GRID) v = fmaxf(v, l * n->cols + n->gap * (n->cols - 1));
			else v = fmaxf(v, l);
		}
		v += PADX(n);
	}
	if (n->minw.v != AUTO && !n->minw.share) v = fmaxf(v, n->minw.v);
	if (n->maxw.v != AUTO && !n->maxw.share) v = fminf(v, n->maxw.v);
	return n->least = v;
}

static float least_h(struct node *n, float w) {
	float v = 0;
	if (n->height.v != AUTO && !n->height.share) {
		v = n->height.v;
	} else if (n->kind == N_TEXT) {
		float tw, th;
		text_size(n, KNOWN(w) ? w - PADX(n) : -1, &tw, &th);
		v = th;
		if (n->lines > 1) {
			PangoLayout *l = text_layout(n, KNOWN(w) ? w - PADX(n) : -1);
			int count = pango_layout_get_line_count(l);
			if (count > 1) v = th / fminf(count, n->lines);
		}
		v += PADY(n);
	} else if (n->kind == N_ICON) {
		v = n->size;
	} else if (n->kind == N_EDIT) {
		v = 20;
	} else if (n->kind == N_BOX && !n->scroll) {
		float inner = KNOWN(w) ? w - PADX(n) : INF;
		int i = 0;
		for (struct node *c = n->first; c; c = c->next) {
			if (placed(c)) continue;
			float l = least_h(c, n->flow == FLOW_COL || n->flow == FLOW_STACK ? inner : INF) + MARY(c);
			if (n->flow == FLOW_COL) v += l + (i++ ? n->gap : 0);
			else if (n->flow == FLOW_GRID) v = i++ % n->cols ? v : v + l + (i > 1 ? n->gap2 : 0);
			else v = fmaxf(v, l);
		}
		v += PADY(n);
	}
	if (n->minh.v != AUTO && !n->minh.share) v = fmaxf(v, n->minh.v);
	if (n->maxh.v != AUTO && !n->maxh.share) v = fminf(v, n->maxh.v);
	return v;
}

/* How far down the line is that its first words stand on. */
static float baseline(struct node *n) {
	if (n->kind == N_TEXT) {
		return n->pad[0] + pango_layout_get_baseline(text_layout(n, n->w - PADX(n) + 0.5f)) / (float)PANGO_SCALE;
	}
	if (n->kind == N_BOX && n->first && !placed(n->first)) {
		struct node *c = n->first;
		float w, h;
		size_of(c, n->w - PADX(n), INF, false, false, &w, &h);
		c->w = w;
		c->h = h;
		return n->pad[0] + baseline(c);
	}
	return n->h;
}

struct item { struct node *n; float base, main, cross, least, most; bool stuck; };

/* Those of one line share the room there is along it. */
static void divide(struct item *items, int n, float room, float gap) {
	float left = room - gap * (n - 1), grow = 0;
	for (int i = 0; i < n; i++) {
		left -= items[i].base;
		grow += items[i].n->grow;
		items[i].main = items[i].base;
		items[i].stuck = false;
	}
	bool more = left > 0;
	if (more && grow <= 0) return;
	for (int round = 0; round < n + 1; round++) {
		float weight = 0, free = room - gap * (n - 1);
		for (int i = 0; i < n; i++) {
			struct item *it = &items[i];
			free -= it->stuck ? it->main : it->base;
			if (!it->stuck) weight += more ? it->n->grow : it->n->shrink * it->base;
		}
		if (weight <= 0) break;
		float over = 0;
		for (int i = 0; i < n; i++) {
			struct item *it = &items[i];
			if (it->stuck) continue;
			float want = it->base + free * (more ? it->n->grow : it->n->shrink * it->base) / weight;
			it->main = fminf(fmaxf(want, it->least), it->most);
			over += it->main - want;
		}
		if (fabsf(over) < 0.01f) break;
		bool any = false;
		for (int i = 0; i < n; i++) {
			struct item *it = &items[i];
			if (it->stuck) continue;
			float want = it->base + free * (more ? it->n->grow : it->n->shrink * it->base) / weight;
			if (over > 0 ? it->main > want : it->main < want) it->stuck = any = true;
		}
		if (!any) break;
	}
}

static enum place across(struct node *n, struct node *c) {
	return c->self ? c->self : n->align ? n->align : PLACE_STRETCH;
}

/* A column or a row, in the room there is (inside of what surrounds it). Says how much it
 * takes; with `put`, everything in it gets its place. */
static void flow(struct node *n, float w, float h, bool put, float *tw, float *th) {
	bool row = n->flow == FLOW_ROW;
	float along = row ? w : h, side = row ? h : w;
	int count = 0;
	for (struct node *c = n->first; c; c = c->next) count += !placed(c);
	*tw = *th = 0;
	if (!count) return;
	struct item few[24], *items = count <= 24 ? few : calloc(count, sizeof(*items));
	int k = 0;
	for (struct node *c = n->first; c; c = c->next) {
		if (placed(c)) continue;
		struct item *it = &items[k++];
		*it = (struct item){.n = c};
		float mx = MARX(c), my = MARY(c), cw = share(c->width, w), ch = share(c->height, h);
		if (cw != AUTO) cw = bounded(cw, c->minw, c->maxw, w);
		if (ch != AUTO) ch = bounded(ch, c->minh, c->maxh, h);
		if (c->ratio > 0 && cw == AUTO && ch != AUTO) cw = ch * c->ratio;
		if (c->ratio > 0 && ch == AUTO && cw != AUTO) ch = cw / c->ratio;
		bool wide = across(n, c) == PLACE_STRETCH;
		if (row) {
			float most = share(c->maxw, w);
			it->most = most == AUTO ? INF : most + mx;
			it->least = (cw != AUTO && c->shrink <= 0 ? cw : fminf(least_w(c), cw != AUTO ? cw : INF)) + mx;
			if (cw != AUTO) {
				it->base = cw + mx;
			} else if (c->grow > 0 && KNOWN(w)) {
				it->base = 0;
				if (c->minw.v != AUTO) it->least = fmaxf(it->least, share(c->minw, w) + mx);
			} else {
				float iw, ih;
				size_of(c, INF, ch != AUTO ? ch : side - my, false, ch != AUTO, &iw, &ih);
				it->base = bounded(iw, c->minw, c->maxw, w) + mx;
			}
		} else {
			float most = share(c->maxh, h), iw, ih, room = side - mx;
			it->most = most == AUTO ? INF : most + my;
			if (cw != AUTO) room = cw;
			else if (KNOWN(room)) room = bounded(room, (struct length){AUTO, false}, c->maxw, w);
			it->least = (ch != AUTO && c->shrink <= 0 ? ch : ch != AUTO ? fminf(ch, least_h(c, room)) :
				put || KNOWN(h) ? least_h(c, room) : 0) + my;
			if (ch != AUTO) {
				it->base = ch + my;
			} else if (c->grow > 0 && KNOWN(h)) {
				it->base = 0;
			} else {
				size_of(c, room, INF, KNOWN(room) && (cw != AUTO || (wide && KNOWN(side))), false, &iw, &ih);
				it->base = bounded(ih, c->minh, c->maxh, h) + my;
			}
		}
		if (it->base > it->most) it->base = it->most;
	}
	/* The lines (one, unless it wraps). */
	float gap = n->gap, line_gap = n->gap2, line_at = 0, longest = 0;
	for (int from = 0; from < count;) {
		int to = count;
		if (n->wrap && KNOWN(along)) {
			float used = items[from].base;
			for (to = from + 1; to < count && used + gap + items[to].base <= along + 0.01f; to++) {
				used += gap + items[to].base;
			}
		}
		int in = to - from;
		struct item *line = items + from;
		if (KNOWN(along)) {
			divide(line, in, along, gap);
		} else {
			for (int i = 0; i < in; i++) line[i].main = line[i].base;
		}
		float used = gap * (in - 1), deep = 0, rise = 0;
		bool on_line = false;
		for (int i = 0; i < in; i++) {
			struct node *c = line[i].n;
			float mx = MARX(c), my = MARY(c);
			float cw = share(c->width, w), ch = share(c->height, h), iw, ih;
			bool wide = across(n, c) == PLACE_STRETCH;
			if (row) {
				float mw = line[i].main - mx;
				if (ch == AUTO && c->ratio > 0) ch = mw / c->ratio;
				if (ch != AUTO) line[i].cross = bounded(ch, c->minh, c->maxh, h);
				else if (wide && KNOWN(h) && !n->wrap) line[i].cross = bounded(h - my, c->minh, c->maxh, h);
				else {
					size_of(c, mw, KNOWN(h) ? h - my : INF, true, false, &iw, &ih);
					line[i].cross = bounded(ih, c->minh, c->maxh, h);
				}
				c->w = mw;
				c->h = line[i].cross;
				line[i].cross += my;
				if (across(n, c) == PLACE_AROUND) { // (that is baseline, here)
					on_line = true;
					rise = fmaxf(rise, baseline(c) + c->mar[0]);
				}
			} else {
				float mh = line[i].main - my;
				if (cw == AUTO && c->ratio > 0) cw = mh * c->ratio;
				if (cw != AUTO) line[i].cross = bounded(cw, c->minw, c->maxw, w);
				else if (wide && KNOWN(w)) line[i].cross = bounded(w - mx, c->minw, c->maxw, w);
				else {
					size_of(c, KNOWN(w) ? w - mx : INF, mh, false, true, &iw, &ih);
					line[i].cross = bounded(iw, c->minw, c->maxw, w);
				}
				c->h = mh;
				c->w = line[i].cross;
				line[i].cross += mx;
			}
			used += line[i].main;
			deep = fmaxf(deep, line[i].cross);
		}
		if (on_line) {
			for (int i = 0; i < in; i++) {
				struct node *c = line[i].n;
				if (across(n, c) == PLACE_AROUND) deep = fmaxf(deep, rise - baseline(c) + c->h + c->mar[2]);
			}
		}
		if (put) {
			bool only = !n->wrap;
			float depth = only && KNOWN(side) ? side : deep;
			float free = KNOWN(along) ? along - used : 0, at = 0, between = gap;
			if (free < 0) free = 0;
			switch (n->justify) {
			case PLACE_CENTER: at = free / 2; break;
			case PLACE_END: at = free; break;
			case PLACE_BETWEEN: if (in > 1) between += free / (in - 1); break;
			case PLACE_AROUND: between += free / in; at = free / in / 2; break;
			default: break;
			}
			for (int i = 0; i < in; i++) {
				struct node *c = line[i].n;
				float spare = depth - line[i].cross, off = 0;
				enum place a = across(n, c);
				if (a == PLACE_CENTER) off = spare / 2;
				else if (a == PLACE_END) off = spare;
				else if (a == PLACE_AROUND && row) off = rise - baseline(c) - c->mar[0];
				else if (a == PLACE_STRETCH && n->wrap && row && share(c->height, h) == AUTO) {
					c->h = bounded(depth - MARY(c), c->minh, c->maxh, h);
				}
				c->x = (row ? at : line_at + off) + c->mar[3];
				c->y = (row ? line_at + off : at) + c->mar[0];
				at += line[i].main + between;
			}
		}
		longest = fmaxf(longest, used);
		line_at += deep + line_gap;
		from = to;
	}
	line_at -= line_gap;
	*tw = row ? longest : line_at;
	*th = row ? line_at : longest;
	if (items != few) free(items);
}

/* On top of each other. */
static void stack(struct node *n, float w, float h, bool put, float *tw, float *th) {
	*tw = *th = 0;
	for (struct node *c = n->first; c; c = c->next) {
		if (placed(c)) continue;
		float mx = MARX(c), my = MARY(c), cw = share(c->width, w), ch = share(c->height, h);
		if (c->ratio > 0 && cw != AUTO && ch == AUTO) ch = cw / c->ratio;
		if (c->ratio > 0 && ch != AUTO && cw == AUTO) cw = ch * c->ratio;
		enum place across = c->self ? c->self : n->align, down = n->justify;
		bool fw = cw != AUTO, fh = ch != AUTO;
		if (!fw && !across && KNOWN(w)) cw = w - mx, fw = true;
		if (!fh && !down && put) ch = h - my, fh = true;
		if (fw) cw = bounded(cw, c->minw, c->maxw, w);
		if (fh) ch = bounded(ch, c->minh, c->maxh, h);
		float iw, ih;
		size_of(c, fw ? cw : KNOWN(w) ? w - mx : INF, fh ? ch : KNOWN(h) ? h - my : INF, fw, fh, &iw, &ih);
		c->w = fw ? cw : bounded(iw, c->minw, c->maxw, w);
		c->h = fh ? ch : bounded(ih, c->minh, c->maxh, h);
		if (put) {
			float dx = w - c->w - mx, dy = h - c->h - my;
			c->x = c->mar[3] + (across == PLACE_CENTER ? dx / 2 : across == PLACE_END ? dx : 0);
			c->y = c->mar[0] + (down == PLACE_CENTER ? dy / 2 : down == PLACE_END ? dy : 0);
		}
		*tw = fmaxf(*tw, c->w + mx);
		*th = fmaxf(*th, c->h + my);
	}
}

static void grid(struct node *n, float w, float h, bool put, float *tw, float *th) {
	int cols = n->cols > 0 ? n->cols : 1, count = 0;
	for (struct node *c = n->first; c; c = c->next) count += !placed(c);
	*tw = *th = 0;
	if (!count) return;
	float cell = 0, iw, ih;
	if (KNOWN(w)) {
		cell = (w - n->gap * (cols - 1)) / cols;
	} else {
		for (struct node *c = n->first; c; c = c->next) {
			if (placed(c)) continue;
			float cw = share(c->width, INF);
			if (cw == AUTO) size_of(c, INF, INF, false, false, &cw, &ih);
			cell = fmaxf(cell, cw + MARX(c));
		}
	}
	int rows = (count + cols - 1) / cols;
	float *deep = calloc(rows, sizeof(*deep)), sum = n->gap2 * (rows - 1);
	int i = 0;
	for (struct node *c = n->first; c; c = c->next) {
		if (placed(c)) continue;
		float ch = share(c->height, h);
		if (ch == AUTO && c->ratio > 0) ch = (cell - MARX(c)) / c->ratio;
		if (ch == AUTO) size_of(c, cell - MARX(c), INF, true, false, &iw, &ch);
		ch = bounded(ch, c->minh, c->maxh, h);
		deep[i / cols] = fmaxf(deep[i / cols], ch + MARY(c));
		i++;
	}
	for (int r = 0; r < rows; r++) sum += deep[r];
	/* Told to fill a place, its rows do. */
	float extra = put && n->grow > 0 && h > sum && n->align != PLACE_START ? (h - sum) / rows : 0;
	if (put) {
		float y = 0;
		i = 0;
		for (struct node *c = n->first; c; c = c->next) {
			if (placed(c)) continue;
			int r = i / cols, k = i % cols;
			if (!k && i) y += deep[r - 1] + extra + n->gap2;
			float depth = deep[r] + extra;
			float cw = share(c->width, cell), ch = share(c->height, h);
			if (ch == AUTO && c->ratio > 0) ch = (cell - MARX(c)) / c->ratio;
			enum place across = c->self ? c->self : n->align;
			c->w = cw != AUTO ? cw : cell - MARX(c);
			c->h = ch != AUTO ? ch : depth - MARY(c);
			c->x = k * (cell + n->gap) + c->mar[3] + (across == PLACE_CENTER ? (cell - MARX(c) - c->w) / 2 : 0);
			c->y = y + c->mar[0] + (ch != AUTO && across != PLACE_START ? (depth - MARY(c) - c->h) / 2 : 0);
			i++;
		}
	}
	free(deep);
	*tw = cell * cols + n->gap * (cols - 1);
	*th = sum;
}

static void inside(struct node *n, float w, float h, bool put, float *tw, float *th) {
	if (n->flow == FLOW_STACK) stack(n, w, h, put, tw, th);
	else if (n->flow == FLOW_GRID) grid(n, w, h, put, tw, th);
	else flow(n, w, h, put, tw, th);
}

/* How big it would be, with so much room (fw, fh: just that, neither more nor less). */
static void size_of(struct node *n, float aw, float ah, bool fw, bool fh, float *w, float *h) {
	if (fw && fh) {
		*w = aw;
		*h = ah;
		return;
	}
	for (int i = 0; i < n->nseen; i++) {
		struct measured *m = &n->seen[i];
		if (m->aw == aw && m->ah == ah && m->fw == fw && m->fh == fh) {
			*w = m->w;
			*h = m->h;
			return;
		}
	}
	float iw = fmaxf(aw - PADX(n), 0), ih = fmaxf(ah - PADY(n), 0), cw = 0, ch = 0;
	if (!KNOWN(aw)) iw = INF;
	if (!KNOWN(ah)) ih = INF;
	switch (n->kind) {
	case N_BOX:
		inside(n, iw, n->scroll || !fh ? INF : ih, false, &cw, &ch);
		break;
	case N_TEXT:
		text_size(n, KNOWN(iw) ? iw : -1, &cw, &ch);
		break;
	case N_ICON:
		cw = ch = n->size;
		break;
	case N_IMAGE:
		if (n->image && n->image->w) {
			cw = n->image->w;
			ch = n->image->h;
			if (cw > iw) ch *= iw / cw, cw = iw;
		}
		break;
	case N_EDIT:
		cw = KNOWN(iw) ? iw : 160;
		ch = n->many ? 60 : ceilf(n->size * 1.5f);
		if (n->many && n->hug) {
			PangoLayout *layout = edit_layout(n, n->text ? n->text : "", cw);
			int high;
			pango_layout_get_pixel_size(layout, NULL, &high);
			g_object_unref(layout);
			ch = fmaxf(high, ceilf(n->size * 1.5f));
		}
		break;
	default:
		cw = KNOWN(iw) ? iw : 100;
		ch = 100;
		break;
	}
	*w = fw ? aw : fminf(cw + PADX(n), KNOWN(aw) ? aw : INF);
	*h = fh ? ah : ch + PADY(n);
	if (n->kind == N_BOX && n->scroll && KNOWN(ah) && *h > ah) *h = ah;
	struct measured *m = &n->seen[n->nseen < (int)COUNT(n->seen) ? n->nseen++ : (int)COUNT(n->seen) - 1];
	*m = (struct measured){aw, ah, fw, fh, *w, *h};
}

static void arrange(struct node *n, float x, float y, const float clip[4]) {
	/* On whole points, so that edges are sharp. */
	float x2 = roundf(x + n->w), y2 = roundf(y + n->h);
	n->x = roundf(x);
	n->y = roundf(y);
	n->w = x2 - n->x;
	n->h = y2 - n->y;
	float c1 = clip[0], c2 = clip[1], c3 = clip[2], c4 = clip[3];
	n->clip_x = c1;
	n->clip_y = c2;
	n->clip_w = c3 - c1;
	n->clip_h = c4 - c2;
	if (n->kind != N_BOX) return;
	float w = fmaxf(n->w - PADX(n), 0), h = fmaxf(n->h - PADY(n), 0), tw, th;
	if (n->scroll) {
		inside(n, w, INF, false, &tw, &th);
		n->full = th + PADY(n);
		inside(n, w, fmaxf(th, h), true, &tw, &th);
		float most = fmaxf(n->full - n->h, 0);
		n->scrolled = fminf(fmaxf(n->scrolled, 0), most);
	} else {
		inside(n, w, h, true, &tw, &th);
		n->full = th + PADY(n);
	}
	if (n->scroll || n->clip) {
		c1 = fmaxf(c1, n->x);
		c2 = fmaxf(c2, n->y);
		c3 = fmaxf(fminf(c3, n->x + n->w), c1);
		c4 = fmaxf(fminf(c4, n->y + n->h), c2);
	}
	const float in[4] = {c1, c2, c3, c4};
	for (struct node *c = n->first; c; c = c->next) {
		if (placed(c)) {
			float l = share(c->at[3], n->w), r = share(c->at[1], n->w);
			float t = share(c->at[0], n->h), b = share(c->at[2], n->h);
			float cw = share(c->width, n->w), ch = share(c->height, n->h), iw, ih;
			bool fw = cw != AUTO, fh = ch != AUTO;
			if (!fw && l != AUTO && r != AUTO) cw = n->w - l - r, fw = true;
			if (!fh && t != AUTO && b != AUTO) ch = n->h - t - b, fh = true;
			size_of(c, fw ? cw : n->w, fh ? ch : INF, fw, fh, &iw, &ih);
			c->w = bounded(iw, c->minw, c->maxw, n->w);
			c->h = bounded(ih, c->minh, c->maxh, n->h);
			c->x = l != AUTO ? l : r != AUTO ? n->w - r - c->w : n->pad[3];
			c->y = t != AUTO ? t : b != AUTO ? n->h - b - c->h : n->pad[0];
			arrange(c, n->x + c->x + c->mar[3] - (r != AUTO && l == AUTO ? c->mar[1] : 0), n->y + c->y + c->mar[0], in);
		} else {
			arrange(c, n->x + n->pad[3] + c->x, n->y + n->pad[0] + c->y - (n->scroll ? n->scrolled : 0), in);
		}
	}
}

void layout_run(struct node *root, float w, float h) {
	root->w = w;
	root->h = h;
	const float all[4] = {0, 0, w, h};
	arrange(root, 0, 0, all);
	/* What does not fit, however small it is made, can be scrolled to. */
	for (struct node *c = root->first; c; c = c->next) {
		if (c->kind == N_BOX && !c->scroll && !placed(c) && c->full > c->h + 1) root->scroll = true;
	}
	if (root->scroll) {
		root->w = w;
		root->h = h;
		arrange(root, 0, 0, all);
	}
}

/* Is there something to it: does it want to know of a press, or hide what is behind it?
 * (Words or a drawing laid over something else let a press through.) */
static bool solid(struct node *n) {
	if (n->kind == N_EDIT || n->scroll || n->tip || n->cursor) return true;
	for (int i = 0; i < ONS; i++) if (!JS_IsUndefined(n->on[i])) return true;
	for (int i = 0; i < n->nbg; i++) if (n->bg[i].a > 0.02f) return true;
	return false;
}

struct node *node_at(struct node *n, float x, float y) {
	if (x < n->clip_x || y < n->clip_y || x >= n->clip_x + n->clip_w || y >= n->clip_y + n->clip_h) return NULL;
	struct node *found = NULL, *plain = NULL;
	for (struct node *c = n->first; c; c = c->next) {
		struct node *in = node_at(c, x, y);
		if (in && solid(in)) found = in; // (the last one is on top)
		else if (in) plain = in;
	}
	if (found) return found;
	if (plain && !solid(n)) return plain;
	return x >= n->x && y >= n->y && x < n->x + n->w && y < n->y + n->h ? n : NULL;
}
