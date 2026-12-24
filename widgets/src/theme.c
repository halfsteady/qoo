/* The names colours go by. */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "rt.h"

struct theme theme;

static const struct { const char *name; struct rgba dark, light; } names[] = {
	{"text",    {0.945f, 0.953f, 0.973f, 1.00f}, {0.10f, 0.11f, 0.14f, 1.00f}},
	{"dim",     {0.945f, 0.953f, 0.973f, 0.62f}, {0.10f, 0.11f, 0.14f, 0.64f}},
	{"faint",   {0.945f, 0.953f, 0.973f, 0.38f}, {0.10f, 0.11f, 0.14f, 0.42f}},
	{"surface", {0.090f, 0.098f, 0.122f, 0.90f}, {0.98f, 0.98f, 0.99f, 0.94f}},
	{"raised",  {1.000f, 1.000f, 1.000f, 0.085f}, {0.05f, 0.07f, 0.12f, 0.065f}},
	{"line",    {1.000f, 1.000f, 1.000f, 0.12f}, {0.05f, 0.07f, 0.12f, 0.12f}},
	{"good",    {0.300f, 0.820f, 0.540f, 1.00f}, {0.07f, 0.60f, 0.33f, 1.00f}},
	{"warn",    {0.980f, 0.740f, 0.300f, 1.00f}, {0.78f, 0.50f, 0.03f, 1.00f}},
	{"bad",     {1.000f, 0.440f, 0.440f, 1.00f}, {0.84f, 0.20f, 0.22f, 1.00f}},
	{"white",   {1, 1, 1, 1}, {1, 1, 1, 1}},
	{"black",   {0, 0, 0, 1}, {0, 0, 0, 1}},
	{"transparent", {0, 0, 0, 0}, {0, 0, 0, 0}},
	{"none",    {0, 0, 0, 0}, {0, 0, 0, 0}},
	/* What people also call them. */
	{"fill",    {1.000f, 1.000f, 1.000f, 0.085f}, {0.05f, 0.07f, 0.12f, 0.065f}},
	{"card",    {1.000f, 1.000f, 1.000f, 0.085f}, {0.05f, 0.07f, 0.12f, 0.065f}},
	{"border",  {1.000f, 1.000f, 1.000f, 0.12f}, {0.05f, 0.07f, 0.12f, 0.12f}},
	{"muted",   {0.945f, 0.953f, 0.973f, 0.62f}, {0.10f, 0.11f, 0.14f, 0.64f}},
	{"background", {0.090f, 0.098f, 0.122f, 0.90f}, {0.98f, 0.98f, 0.99f, 0.94f}},
	{"red",     {1.000f, 0.420f, 0.420f, 1}, {0.84f, 0.20f, 0.22f, 1}},
	{"orange",  {1.000f, 0.620f, 0.300f, 1}, {0.85f, 0.42f, 0.05f, 1}},
	{"yellow",  {0.980f, 0.830f, 0.350f, 1}, {0.75f, 0.56f, 0.02f, 1}},
	{"green",   {0.300f, 0.820f, 0.540f, 1}, {0.07f, 0.60f, 0.33f, 1}},
	{"teal",    {0.250f, 0.800f, 0.780f, 1}, {0.03f, 0.55f, 0.55f, 1}},
	{"blue",    {0.420f, 0.640f, 1.000f, 1}, {0.13f, 0.38f, 0.90f, 1}},
	{"purple",  {0.700f, 0.550f, 1.000f, 1}, {0.45f, 0.27f, 0.85f, 1}},
	{"pink",    {1.000f, 0.520f, 0.740f, 1}, {0.82f, 0.20f, 0.50f, 1}},
	{"gray",    {0.600f, 0.630f, 0.690f, 1}, {0.45f, 0.48f, 0.54f, 1}},
	{"grey",    {0.600f, 0.630f, 0.690f, 1}, {0.45f, 0.48f, 0.54f, 1}},
};

static int hex(char c) {
	return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
}

/* "accent", "#rgb", "#rrggbb", "#rrggbbaa", "rgb(1, 2, 3)", "rgba(1, 2, 3, 0.5)", and any
 * of them with "/40" behind it: so much of it, of a hundred. */
bool color_parse(const char *s, struct rgba *out) {
	const char *slash = strchr(s, '/');
	size_t n = slash ? (size_t)(slash - s) : strlen(s);
	*out = (struct rgba){0.5f, 0.5f, 0.55f, 0.3f}; // (what nobody knows is at least no black hole)
	if (s[0] == '#') {
		int v[8], k = 0;
		for (size_t i = 1; i < n && k < 8; i++, k++) {
			if ((v[k] = hex(s[i])) < 0) return false;
		}
		if (k == 3 || k == 4) {
			*out = (struct rgba){v[0] / 15.f, v[1] / 15.f, v[2] / 15.f, k == 4 ? v[3] / 15.f : 1};
		} else if (k == 6 || k == 8) {
			*out = (struct rgba){(v[0] * 16 + v[1]) / 255.f, (v[2] * 16 + v[3]) / 255.f, (v[4] * 16 + v[5]) / 255.f,
				k == 8 ? (v[6] * 16 + v[7]) / 255.f : 1};
		} else {
			return false;
		}
	} else if (!strncmp(s, "rgb", 3) && strchr(s, '(')) {
		char *p = (char *)strchr(s, '(') + 1;
		float v[4] = {0, 0, 0, 1};
		for (int i = 0; i < 4 && *p && *p != ')'; i++) {
			v[i] = strtof(p, &p);
			if (*p == '%') p++, v[i] = i < 3 ? v[i] * 2.55f : v[i] / 100;
			while (*p == ',' || *p == ' ' || *p == '/') p++;
		}
		*out = (struct rgba){v[0] / 255, v[1] / 255, v[2] / 255, v[3]};
		return true;
	} else if (n == 6 && !memcmp(s, "accent", 6)) {
		*out = theme.accent;
	} else {
		size_t i = 0;
		while (i < COUNT(names) && (strlen(names[i].name) != n || memcmp(names[i].name, s, n))) i++;
		if (i == COUNT(names)) return false;
		*out = theme.light ? names[i].light : names[i].dark;
	}
	if (slash) {
		float share = strtof(slash + 1, NULL);
		out->a *= share > 1 ? share / 100 : share;
	}
	return true;
}

struct rgba color_named(const char *name) {
	struct rgba c;
	color_parse(name, &c);
	return c;
}
