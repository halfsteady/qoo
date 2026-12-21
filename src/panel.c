/*
 * The panel: a bar along the top of each screen.
 *
 *   [Apps] 1 2 3 4  [window] [window] ...    (1) (2) (agent)   Sun 20 Dec 14:05
 *
 * It is shared by every cursor but acts for the one that clicks it: "Apps"
 * opens that cursor's launcher, a window button focuses that window for that
 * cursor. The numbers are this screen's desktops; the window buttons are the
 * windows on the desktop it is showing. Window buttons are underlined in the colours of the cursors
 * focused on them, so the bar also shows who is working where.
 */
#include <linux/input-event-codes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "shell.h"

#define PANEL_MAX_ITEMS 96
#define PANEL_FONT "Sans 10"
#define PANEL_BUTTON_H 26
#define PANEL_WINDOW_MAX 210
#define PANEL_WINDOW_MIN 56

enum panel_item_kind {
	PANEL_APPS,
	PANEL_WINDOW,
	PANEL_CURSOR,
	PANEL_CLOCK,
	PANEL_DESKTOP, // id: its number, from 1
};

struct panel_item {
	enum panel_item_kind kind;
	uint32_t id;
	struct wlr_box box; // layout coordinates
};

struct qoo_panel {
	struct qoo_server *server;
	struct qoo_output *output;
	struct wlr_scene_buffer *node;
	struct wlr_box box;
	struct panel_item items[PANEL_MAX_ITEMS];
	int nitems;
};

static const float color_text[4] = {0.92f, 0.93f, 0.95f, 1.0f};
static const float color_dim[4] = {0.62f, 0.64f, 0.69f, 1.0f};

static void panel_add_item(struct qoo_panel *panel, enum panel_item_kind kind,
		uint32_t id, int x, int y, int w, int h) {
	if (panel->nitems >= PANEL_MAX_ITEMS) {
		return;
	}
	struct panel_item *item = &panel->items[panel->nitems++];
	item->kind = kind;
	item->id = id;
	item->box = (struct wlr_box){panel->box.x + x, panel->box.y + y, w, h};
}

static void clock_text(char *buf, size_t size) {
	time_t now = time(NULL);
	struct tm tm;
	localtime_r(&now, &tm);
	strftime(buf, size, "%a %-d %b  %H:%M", &tm);
}

/* The windows on the desktop this screen is showing, in the order they
 * were opened, so buttons do not jump around. */
static int panel_windows(struct qoo_panel *panel, struct qoo_toplevel **out,
		int max) {
	int n = 0;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &panel->server->toplevels, link) {
		if (toplevel->mapped && n < max && qoo_toplevel_on_current(toplevel) &&
				(toplevel->output == panel->output || !toplevel->output)) {
			out[n++] = toplevel;
		}
	}
	for (int i = 1; i < n; i++) {
		struct qoo_toplevel *t = out[i];
		int j = i - 1;
		for (; j >= 0 && out[j]->id > t->id; j--) {
			out[j + 1] = out[j];
		}
		out[j + 1] = t;
	}
	return n;
}

static void draw_mouse_glyph(cairo_t *cr, double x, double y) {
	cairo_set_line_width(cr, 1.2);
	qoo_rounded_rect(cr, x + 0.5, y + 0.5, 7, 11, 3.5);
	cairo_stroke(cr);
	cairo_move_to(cr, x + 4, y + 2.5);
	cairo_line_to(cr, x + 4, y + 5);
	cairo_stroke(cr);
}

static void draw_keyboard_glyph(cairo_t *cr, double x, double y) {
	cairo_set_line_width(cr, 1.2);
	qoo_rounded_rect(cr, x + 0.5, y + 1.5, 14, 9, 2);
	cairo_stroke(cr);
	for (int i = 0; i < 3; i++) {
		cairo_rectangle(cr, x + 3.5 + i * 3.5, y + 4, 1.5, 1.5);
	}
	cairo_rectangle(cr, x + 4.5, y + 7, 6, 1.2);
	cairo_fill(cr);
}

static void cursor_devices(struct qoo_cursor *cursor, bool *mouse,
		bool *keyboard) {
	*mouse = *keyboard = false;
	struct qoo_device *device;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor != cursor || device->synthetic) {
			continue;
		}
		if (device->kind == QOO_DEVICE_POINTER) {
			*mouse = true;
		} else {
			*keyboard = true;
		}
	}
}

static void panel_render(struct qoo_panel *panel) {
	struct qoo_server *server = panel->server;
	int w = panel->box.width, h = panel->box.height;
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(w, h, &buffer);
	if (!cr) {
		return;
	}
	panel->nitems = 0;

	cairo_set_source_rgba(cr, 0.075, 0.080, 0.105, 0.95);
	cairo_paint(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
	cairo_rectangle(cr, 0, h - 1, w, 1);
	cairo_fill(cr);

	int by = (h - PANEL_BUTTON_H) / 2;
	int th, tw;
	qoo_text_size(PANEL_FONT, "Ag", 0, &tw, &th);
	double ty = (h - th) / 2.0;

	/* Apps button. */
	int x = 6;
	qoo_text_size(PANEL_FONT, "Apps", 0, &tw, NULL);
	int apps_w = 12 + 12 + 7 + tw + 12;
	qoo_rounded_rect(cr, x, by, apps_w, PANEL_BUTTON_H, 7);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.10);
	cairo_fill(cr);
	cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, 1.0);
	for (int row = 0; row < 3; row++) {
		for (int col = 0; col < 3; col++) {
			cairo_rectangle(cr, x + 12 + col * 4.5, h / 2.0 - 6 + row * 4.5, 3, 3);
		}
	}
	cairo_fill(cr);
	qoo_text_draw(cr, PANEL_FONT, "Apps", x + 12 + 12 + 7, ty, 0, color_text);
	panel_add_item(panel, PANEL_APPS, 0, x, 0, apps_w, h);
	x += apps_w + 10;

	/* This screen's desktops: the one showing is lit, ones with windows on
	 * them are marked with a dot. */
	{
		struct qoo_output *output = panel->output;
		bool occupied[QOO_MAX_DESKTOPS] = {false};
		struct qoo_toplevel *toplevel;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			if (toplevel->output == panel->output && toplevel->desktop >= 0 &&
					toplevel->desktop < QOO_MAX_DESKTOPS) {
				occupied[toplevel->desktop] = true;
			}
		}
		for (int d = 0; d < output->ndesktops; d++) {
			bool current = d == output->desktop;
			char label[160];
			qoo_desktop_label(output, d, label, sizeof(label));
			/* A number gets a square; a name gets the room it needs. */
			int dw = 24;
			qoo_text_size(PANEL_FONT, label, 0, &tw, NULL);
			if (output->desktop_names[d][0] || output->desktop_owner[d]) {
				dw = (tw > 96 ? 96 : tw) + 16;
			}
			if (current) {
				qoo_rounded_rect(cr, x, by, dw, PANEL_BUTTON_H, 7);
				cairo_set_source_rgba(cr, 1, 1, 1, 0.16);
				cairo_fill(cr);
			}
			if (tw > dw - 8) {
				tw = dw - 8;
			}
			qoo_text_draw(cr, PANEL_FONT, label, x + (dw - tw) / 2.0, ty - 1,
				dw - 8, current || occupied[d] ? color_text : color_dim);
			if (occupied[d]) {
				cairo_arc(cr, x + dw / 2.0, by + PANEL_BUTTON_H - 4.5, 1.6, 0, 6.2832);
				cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, current ? 0.95 : 0.60);
				cairo_fill(cr);
			}
			panel_add_item(panel, PANEL_DESKTOP, (uint32_t)d + 1, x, 0, dw, h);
			x += dw + 2;
		}
		x += 8;
	}

	/* Right side, laid out from the edge inwards: clock, then cursors. */
	char clock[64];
	clock_text(clock, sizeof(clock));
	qoo_text_size(PANEL_FONT, clock, 0, &tw, NULL);
	int right = w - 14 - tw;
	qoo_text_draw(cr, PANEL_FONT, clock, right, ty, 0, color_text);
	panel_add_item(panel, PANEL_CLOCK, 0, right, 0, tw, h);
	right -= 14;

	int ncursors = wl_list_length(&server->cursors);
	struct qoo_cursor *cursor;
	wl_list_for_each_reverse(cursor, &server->cursors, link) {
		bool mouse, keyboard;
		cursor_devices(cursor, &mouse, &keyboard);
		char name[40];
		snprintf(name, sizeof(name), "%s", cursor->name);
		qoo_text_size(PANEL_FONT, name, 110, &tw, NULL);
		int pill_w = 9 + 9 + 6 + tw + (mouse ? 13 : 0) + (keyboard ? 20 : 0) + 10;
		if (right - pill_w < x + 60 && ncursors > 1) {
			break; // no room; windows matter more than a long cursor list
		}
		int px = right - pill_w;
		qoo_rounded_rect(cr, px, by + 1, pill_w, PANEL_BUTTON_H - 2,
			(PANEL_BUTTON_H - 2) / 2.0);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		cairo_fill(cr);
		struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
		cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
			cursor->color[2], 1.0);
		if (grant && grant->paused) {
			/* Lent to a program, and stopped for now: a pause sign. */
			cairo_rectangle(cr, px + 9 + 0.5, h / 2.0 - 4.5, 3, 9);
			cairo_rectangle(cr, px + 9 + 5.5, h / 2.0 - 4.5, 3, 9);
			cairo_fill(cr);
		} else {
			cairo_arc(cr, px + 9 + 4.5, h / 2.0, grant ? 3.0 : 4.5, 0, 6.2832);
			cairo_fill(cr);
			if (grant) {
				/* Lent to a program: a ring around its dot. */
				cairo_arc(cr, px + 9 + 4.5, h / 2.0, 5.6, 0, 6.2832);
				cairo_set_line_width(cr, 1.4);
				cairo_stroke(cr);
			}
		}
		double cx = px + 9 + 9 + 6;
		cx += qoo_text_draw(cr, PANEL_FONT, name, cx, ty, 110, color_text);
		cairo_set_source_rgba(cr, 0.92, 0.93, 0.95, 0.70);
		if (mouse) {
			draw_mouse_glyph(cr, cx + 6, h / 2.0 - 6);
			cx += 13;
		}
		if (keyboard) {
			draw_keyboard_glyph(cr, cx + 6, h / 2.0 - 6);
		}
		panel_add_item(panel, PANEL_CURSOR, cursor->id, px, 0, pill_w, h);
		right = px - 6;
	}
	right -= 6;

	/* Windows fill what is left in the middle. */
	struct qoo_toplevel *windows[64];
	int n = panel_windows(panel, windows, 64);
	int avail = right - x;
	if (n > 0 && avail > PANEL_WINDOW_MIN) {
		int gap = 5;
		int bw = (avail - (n - 1) * gap) / n;
		if (bw > PANEL_WINDOW_MAX) bw = PANEL_WINDOW_MAX;
		if (bw < PANEL_WINDOW_MIN) bw = PANEL_WINDOW_MIN;
		for (int i = 0; i < n && x + bw <= right; i++) {
			struct qoo_toplevel *toplevel = windows[i];
			struct qoo_cursor *latest = NULL;
			int focused = 0;
			wl_list_for_each(cursor, &server->cursors, link) {
				if (cursor->focus != toplevel) {
					continue;
				}
				focused++;
				if (!latest || cursor->focus_seq > latest->focus_seq) {
					latest = cursor;
				}
			}
			qoo_rounded_rect(cr, x, by, bw, PANEL_BUTTON_H, 7);
			if (latest) {
				cairo_set_source_rgba(cr, latest->color[0], latest->color[1],
					latest->color[2], 0.24);
			} else {
				cairo_set_source_rgba(cr, 1, 1, 1,
					toplevel->minimized ? 0.025 : 0.065);
			}
			cairo_fill(cr);

			const char *title = qoo_toplevel_title(toplevel);
			const char *app_id = toplevel->xdg_toplevel->app_id;
			cairo_save(cr);
			if (toplevel->minimized) {
				cairo_push_group(cr);
			}
			qoo_icon_draw(cr, qoo_icon_for_app_id(server, app_id),
				app_id && app_id[0] ? app_id : title,
				x + 6, h / 2.0 - 9, 18);
			if (toplevel->minimized) {
				cairo_pop_group_to_source(cr);
				cairo_paint_with_alpha(cr, 0.45);
			}
			cairo_restore(cr);
			if (bw > 60) {
				qoo_text_draw(cr, PANEL_FONT, title, x + 30, ty, bw - 30 - 8,
					toplevel->minimized ? color_dim : color_text);
			}

			/* One underline segment per cursor focused here. */
			if (focused > 0) {
				double seg = (bw - 16.0) / focused, sx = x + 8;
				wl_list_for_each(cursor, &server->cursors, link) {
					if (cursor->focus != toplevel) {
						continue;
					}
					qoo_rounded_rect(cr, sx + 1, by + PANEL_BUTTON_H - 3,
						seg - 2, 3, 1.5);
					cairo_set_source_rgba(cr, cursor->color[0], cursor->color[1],
						cursor->color[2], 1.0);
					cairo_fill(cr);
					sx += seg;
				}
			}
			panel_add_item(panel, PANEL_WINDOW, toplevel->id, x, 0, bw, h);
			x += bw + gap;
		}
	}

	qoo_canvas_end(cr);
	qoo_scene_set_buffer(panel->node, buffer);
	wlr_buffer_drop(buffer);
}

static void panel_idle_render(void *data) {
	struct qoo_server *server = data;
	server->panel_idle = NULL;
	qoo_foreign_sync(server); // third-party taskbars show the same things
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->panel) {
			panel_render(output->panel);
		}
	}
}

/* Something the panel shows has changed; redraw it once things settle. */
void qoo_panel_update(struct qoo_server *server) {
	if (server->panel_idle) {
		return;
	}
	server->panel_idle =
		wl_event_loop_add_idle(server->loop, panel_idle_render, server);
}

/* Screens came or went: give each one a panel across its top edge. */
void qoo_panel_layout(struct qoo_server *server) {
	if (server->panel_height == 0) {
		return;
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		struct wlr_box box;
		wlr_output_layout_get_box(server->output_layout, output->wlr_output, &box);
		if (box.width <= 0 || box.height <= 0) {
			continue;
		}
		if (!output->panel) {
			struct qoo_panel *panel = calloc(1, sizeof(*panel));
			panel->server = server;
			panel->output = output;
			panel->node = wlr_scene_buffer_create(server->layer_panel, NULL);
			output->panel = panel;
			qoo_panel_covered(output);
		}
		output->panel->box =
			(struct wlr_box){box.x, box.y, box.width, server->panel_height};
		wlr_scene_node_set_position(&output->panel->node->node, box.x, box.y);
	}
	qoo_panel_update(server);
}

/* The panel steps aside for a full-screen window. */
void qoo_panel_covered(struct qoo_output *output) {
	if (output->panel) {
		wlr_scene_node_set_enabled(&output->panel->node->node, !output->covered);
	}
}

void qoo_panel_output_destroy(struct qoo_output *output) {
	if (!output->panel) {
		return;
	}
	wlr_scene_node_destroy(&output->panel->node->node);
	free(output->panel);
	output->panel = NULL;
}

static struct qoo_panel *panel_at(struct qoo_server *server, double lx,
		double ly) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		if (output->panel && !output->covered &&
				wlr_box_contains_point(&output->panel->box, lx, ly)) {
			return output->panel;
		}
	}
	return NULL;
}

bool qoo_panel_contains(struct qoo_server *server, double lx, double ly) {
	return panel_at(server, lx, ly) != NULL;
}

static bool panel_is_frontmost(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		if (qoo_toplevel_visible(other)) {
			return other == toplevel;
		}
	}
	return false;
}

void qoo_panel_click(struct qoo_cursor *cursor, uint32_t button, double lx,
		double ly) {
	struct qoo_server *server = cursor->server;
	struct qoo_panel *panel = panel_at(server, lx, ly);
	if (!panel) {
		return;
	}
	for (int i = 0; i < panel->nitems; i++) {
		struct panel_item *item = &panel->items[i];
		if (!wlr_box_contains_point(&item->box, lx, ly)) {
			continue;
		}
		if (item->kind == PANEL_APPS && button == BTN_LEFT) {
			qoo_launcher_toggle(cursor);
		} else if (item->kind == PANEL_CURSOR && button == BTN_RIGHT) {
			struct qoo_cursor *about = qoo_cursor_by_id(server, item->id);
			if (about) {
				qoo_menu_qooer(cursor, about);
			}
			return;
		} else if (item->kind == PANEL_DESKTOP && button == BTN_RIGHT) {
			qoo_menu_desktop(cursor, panel->output, (int)item->id - 1);
			return;
		} else if (item->kind == PANEL_WINDOW && button == BTN_RIGHT) {
			struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, item->id);
			if (toplevel) {
				qoo_menu_window(cursor, toplevel);
			}
			return;
		} else if (item->kind == PANEL_CURSOR) {
			/* A cursor lent to a program: click its pill to stop it and to
			 * let it carry on, middle-click to end the loan. (Not something
			 * a lent cursor can do for itself or another.) */
			struct qoo_grant *grant = qoo_grant_for_cursor(server, item->id);
			if (!grant || qoo_grant_for_cursor(server, cursor->id)) {
				break;
			}
			if (button == BTN_LEFT) {
				qoo_grant_set_paused(server, grant, !grant->paused);
			} else if (button == BTN_MIDDLE) {
				qoo_grant_revoke(server, grant);
			}
			return; // (the panel has been redrawn; its items are new)
		} else if (item->kind == PANEL_DESKTOP && button == BTN_LEFT) {
			qoo_desktop_go(panel->output, (int)item->id - 1, cursor, false);
		} else if (item->kind == PANEL_WINDOW) {
			struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, item->id);
			if (!toplevel) {
				return;
			}
			if (button == BTN_MIDDLE) {
				wlr_xdg_toplevel_send_close(toplevel->xdg_toplevel);
			} else if (button != BTN_LEFT) {
				return;
			} else if (cursor->focus == toplevel && panel_is_frontmost(toplevel)) {
				/* Clicking the button of the window I am already in, and
				 * can see, tucks it away, unless someone else is working
				 * in it too. */
				if (qoo_toplevel_focus_count(toplevel) == 1) {
					qoo_toplevel_set_minimized(toplevel, true);
				}
			} else {
				qoo_cursor_set_focus(cursor, toplevel); // restores and raises
			}
		}
		return;
	}
	if (button == BTN_RIGHT) {
		qoo_menu_panel(cursor, panel->output); // (the empty part of the bar)
	}
}

/* For the control socket and tests. */
void qoo_panel_describe(struct qoo_server *server, FILE *out) {
	static const char *kinds[] = {"apps", "window", "cursor", "clock", "desktop"};
	fprintf(out, "{\"ok\":true,\"height\":%d,\"items\":[", server->panel_height);
	struct qoo_output *output;
	bool first = true;
	wl_list_for_each(output, &server->outputs, link) {
		struct qoo_panel *panel = output->panel;
		for (int i = 0; panel && !output->covered &&
				(!server->ipc_fence || output == server->ipc_fence) && i < panel->nitems; i++) {
			struct panel_item *item = &panel->items[i];
			fprintf(out, "%s{\"kind\":\"%s\",\"id\":%u,\"x\":%d,\"y\":%d,"
				"\"width\":%d,\"height\":%d,\"output\":\"%s\"}", first ? "" : ",",
				kinds[item->kind], item->id, item->box.x, item->box.y,
				item->box.width, item->box.height, output->wlr_output->name);
			first = false;
		}
	}
	fputs("]}", out);
}

static int clock_tick(void *data) {
	struct qoo_server *server = data;
	qoo_panel_update(server);
	time_t now = time(NULL);
	wl_event_source_timer_update(server->clock_timer,
		(int)(60 - now % 60) * 1000 + 50);
	return 0;
}

void qoo_panel_init(struct qoo_server *server) {
	const char *setting = getenv("QOO_PANEL");
	if (setting && (!strcmp(setting, "off") || !strcmp(setting, "0"))) {
		server->panel_height = 0;
		return;
	}
	server->panel_height = QOO_PANEL_HEIGHT;
	server->clock_timer = wl_event_loop_add_timer(server->loop, clock_tick, server);
	clock_tick(server);
}
