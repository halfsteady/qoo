/* The icons: one table, looked up by name, and SVG's way of writing down a path. */
#include <ctype.h>
#include <fcntl.h>
#include <math.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include "rt.h"

struct icon { const char *name, *path; };
static struct icon *icons;
static int nicons;

/* (Its pages are read when they are needed, and are the same ones for all widgets.) */
bool icons_init(const char *assets) {
	char path[4096];
	snprintf(path, sizeof(path), "%s/icons.txt", assets);
	size_t size = 0;
	char *all = read_file(path, &size);
	if (!all) return false;
	for (size_t i = 0; i < size; i++) nicons += all[i] == '\n';
	icons = calloc(nicons, sizeof(*icons));
	int k = 0;
	for (char *line = all; k < nicons && *line; k++) {
		char *tab = strchr(line, '\t'), *end = strchr(line, '\n');
		if (!tab || !end) break;
		*tab = *end = '\0';
		icons[k] = (struct icon){line, tab + 1};
		line = end + 1;
	}
	nicons = k;
	return k > 0;
}

static int by_name(const void *a, const void *b) {
	return strcmp(((const struct icon *)a)->name, ((const struct icon *)b)->name);
}

static const char *find(const char *name) {
	struct icon key = {name, NULL}, *found = bsearch(&key, icons, nicons, sizeof(*icons), by_name);
	return found ? found->path : NULL;
}

const char *icon_path(const char *name) {
	/* What some were called before, or are called elsewhere. */
	static const char *const other[][2] = {{"home", "house"}, {"edit", "pencil"}, {"edit-2", "pencil"},
		{"trash-2", "trash"}, {"alert-triangle", "triangle-alert"}, {"alert-circle", "circle-alert"},
		{"check-circle", "circle-check"}, {"check-circle-2", "circle-check"}, {"x-circle", "circle-x"},
		{"plus-circle", "circle-plus"}, {"minus-circle", "circle-minus"}, {"help-circle", "circle-question-mark"},
		{"play-circle", "circle-play"}, {"pause-circle", "circle-pause"}, {"check-square", "square-check"},
		{"more-horizontal", "ellipsis"}, {"more-vertical", "ellipsis-vertical"}, {"unlock", "lock-open"},
		{"bar-chart", "chart-no-axes-column"}, {"bar-chart-2", "chart-no-axes-column"}, {"bar-chart-3", "chart-column"},
		{"line-chart", "chart-line"}, {"pie-chart", "chart-pie"}, {"area-chart", "chart-area"},
		{"loader-2", "loader-circle"}, {"close", "x"}, {"add", "plus"}, {"remove", "minus"}, {"delete", "trash"},
		{"refresh", "refresh-cw"}, {"gear", "settings"}, {"cog", "settings"}, {"time", "clock"}, {"music-note", "music"},
		{"fire", "flame"}, {"water", "droplet"}, {"like", "thumbs-up"}, {"favorite", "heart"}, {"location", "map-pin"},
		{"notification", "bell"}, {"email", "mail"}, {"grid", "layout-grid"}, {"twitter", "bird"}, {"layout", "panels-top-left"}};
	const char *path = find(name);
	for (size_t i = 0; !path && i < COUNT(other); i++) {
		if (!strcmp(other[i][0], name)) path = find(other[i][1]);
	}
	return path;
}

const char *icon_near(const char *name) {
	const char *best = NULL;
	size_t score = 0;
	for (int i = 0; i < nicons; i++) {
		size_t n = 0;
		while (name[n] && name[n] == icons[i].name[n]) n++;
		if (strstr(icons[i].name, name)) n += 10;
		if (n > score) score = n, best = icons[i].name;
	}
	return score >= 3 ? best : NULL;
}

static double number(const char **s) {
	while (isspace((unsigned char)**s) || **s == ',') (*s)++;
	char *end;
	/* ("1.5.5" is two of them, and so is "1-2": strtod sees to both.) */
	double v = strtod(*s, &end);
	if (end == *s && **s) (*s)++;
	else *s = end;
	return v;
}

static double flag(const char **s) { // may stand right before the next number
	while (isspace((unsigned char)**s) || **s == ',') (*s)++;
	double v = **s == '1';
	if (**s) (*s)++;
	return v;
}

/* From the ends of an arc to its middle (SVG, F.6.5). */
static void arc(cairo_t *cr, double x1, double y1, double rx, double ry, double turn, bool large,
		bool sweep, double x2, double y2) {
	rx = fabs(rx);
	ry = fabs(ry);
	if (rx < 1e-6 || ry < 1e-6 || (x1 == x2 && y1 == y2)) {
		cairo_line_to(cr, x2, y2);
		return;
	}
	double c = cos(turn), s = sin(turn), dx = (x1 - x2) / 2, dy = (y1 - y2) / 2;
	double x = c * dx + s * dy, y = -s * dx + c * dy;
	double big = x * x / (rx * rx) + y * y / (ry * ry);
	if (big > 1) rx *= sqrt(big), ry *= sqrt(big);
	double under = rx * rx * y * y + ry * ry * x * x;
	double k = sqrt(fmax(0, (rx * rx * ry * ry - under) / under)) * (large == sweep ? -1 : 1);
	double cx = k * rx * y / ry, cy = -k * ry * x / rx;
	double from = atan2((y - cy) / ry, (x - cx) / rx), to = atan2((-y - cy) / ry, (-x - cx) / rx);
	cairo_matrix_t was;
	cairo_get_matrix(cr, &was);
	cairo_translate(cr, c * cx - s * cy + (x1 + x2) / 2, s * cx + c * cy + (y1 + y2) / 2);
	cairo_rotate(cr, turn);
	cairo_scale(cr, rx, ry);
	if (sweep) cairo_arc(cr, 0, 0, 1, from, to);
	else cairo_arc_negative(cr, 0, 0, 1, from, to);
	cairo_set_matrix(cr, &was);
}

void path_draw(cairo_t *cr, const char *s) {
	char what = 0;
	double x = 0, y = 0, sx = 0, sy = 0, cx = 0, cy = 0; // here, where it began, the last handle
	char last = 0;
	while (*s) {
		while (isspace((unsigned char)*s) || *s == ',') s++;
		if (!*s) break;
		if (*s == '|') { // another one: it begins at the corner again
			s++;
			x = y = 0;
			what = last = 0;
			continue;
		}
		if (isalpha((unsigned char)*s)) what = *s++;
		else if (what == 'M') what = 'L';
		else if (what == 'm') what = 'l';
		if (!what) return;
		bool rel = islower((unsigned char)what);
		double ox = rel ? x : 0, oy = rel ? y : 0, a[6];
		switch (toupper((unsigned char)what)) {
		case 'M':
			x = ox + number(&s), y = oy + number(&s);
			cairo_move_to(cr, sx = x, sy = y);
			break;
		case 'L':
			x = ox + number(&s), y = oy + number(&s);
			cairo_line_to(cr, x, y);
			break;
		case 'H':
			x = ox + number(&s);
			cairo_line_to(cr, x, y);
			break;
		case 'V':
			y = oy + number(&s);
			cairo_line_to(cr, x, y);
			break;
		case 'C': case 'S':
			if (toupper((unsigned char)what) == 'C') {
				a[0] = ox + number(&s), a[1] = oy + number(&s);
			} else {
				bool on = last == 'C' || last == 'S';
				a[0] = on ? 2 * x - cx : x, a[1] = on ? 2 * y - cy : y;
			}
			for (int i = 2; i < 6; i++) a[i] = (i % 2 ? oy : ox) + number(&s);
			cairo_curve_to(cr, a[0], a[1], a[2], a[3], a[4], a[5]);
			cx = a[2], cy = a[3], x = a[4], y = a[5];
			break;
		case 'Q': case 'T':
			if (toupper((unsigned char)what) == 'Q') {
				cx = ox + number(&s), cy = oy + number(&s);
			} else {
				bool on = last == 'Q' || last == 'T';
				cx = on ? 2 * x - cx : x, cy = on ? 2 * y - cy : y;
			}
			a[0] = ox + number(&s), a[1] = oy + number(&s);
			cairo_curve_to(cr, x + (cx - x) * 2 / 3, y + (cy - y) * 2 / 3, a[0] + (cx - a[0]) * 2 / 3,
				a[1] + (cy - a[1]) * 2 / 3, a[0], a[1]);
			x = a[0], y = a[1];
			break;
		case 'A':
			a[0] = number(&s), a[1] = number(&s), a[2] = number(&s) * M_PI / 180;
			a[3] = flag(&s), a[4] = flag(&s);
			cx = ox + number(&s), cy = oy + number(&s);
			arc(cr, x, y, a[0], a[1], a[2], a[3], a[4], cx, cy);
			x = cx, y = cy;
			break;
		case 'Z':
			cairo_close_path(cr);
			x = sx, y = sy;
			break;
		default:
			return;
		}
		last = toupper((unsigned char)what);
	}
}
