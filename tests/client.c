/*
 * A Wayland program that does what a test tells it to: windows, menus and
 * panels, and nothing by itself. For what no ordinary program does on demand,
 * such as opening a window late, or for somebody else.
 *
 *     client FIFO LOG [APP-ID [leaves|hands]]
 *
 * It reads commands from FIFO, one to a line, and says in LOG what it hears.
 *
 *     new NAME [PARENT|- [TOKEN]] [tag=VALUE ...] [of=HANDLE] [first=WHAT] [size=WxH]
 *                                  open a window (for the launch with TOKEN)
 *                                  SSD- asks for a frame, FULL for full screen,
 *                                  MAX- to maximize as soon as it maps; first=max
 *                                  asks for that before it is there, first=min to
 *                                  be minimized, first=fixed to disallow resizing;
 *                                  size= is what it takes by itself,
 *                                  or less with a third x, if that does not fit
 *     modal NAME [off]             it has to be answered before its parent is used
 *     tag NAME VALUE               set a tag on a window already open
 *     notice [NAME]                send an Open action, show NAME if given on the reply
 *     leave-bus                    disconnect the sender but keep the windows
 *     activate NAME TOKEN          ask for that window to be shown
 *     next NAME key|click NEW      open NEW when n is typed, or a button is
 *                                  let go, in NAME
 *     menu NAME PARENT [at=X,Y [size=WxH]]
 *                                  open a menu that takes the keyboard; or, with a
 *                                  place in that window, one that does not and comes
 *                                  out to the bottom right of it, or as far that way
 *                                  as there is room
 *     menu-to NAME TOKEN X Y W H   have it come out there from now on, and be that large
 *     shut NAME                    close that menu for good, as most apps do (hide keeps it)
 *     panel NAME LAYER             a panel that can be typed in, on that layer
 *     hide-pointer NAME           ask for no pointer over this window
 *     through NAME                 from now on clicks go to what is under it
 *     hide NAME, show NAME         take a window away, and bring it back
 *     pings off|on                 hold the answer to a ping, or send it
 *     drop NAME                    end it for good: nothing of it is left
 *     call NAME TITLE              have another title from now on (_ is a space)
 *     full NAME                    ask to fill the screen
 *     frames NAME RRGGBB N [idle|paced|then RRGGBB]
 *                                  draw N times, waiting for the next frame each time (idle only waits).
 *                                  With paced, report callback times and wait even to answer a resize
 *                                  With then, draw the new colour on the last callback
 *     dots NAME FROM N             draw N times without waiting, one dot more each
 *     sharp NAME                   draw it twice as sharp
 *     opaque NAME [oversized|partial]  draw in ARGB and say which of it is opaque
 *     round NAME R                 draw it with corners that are so round
 *     clear NAME [empty]           draw it see-through, with no region or an empty one
 *     viewport NAME                from the next frame, fit twice as many pixels each way
 *     spot NAME X Y W H RRGGBB [frame|whole]  draw that much of it in another colour,
 *                                  and say that only that is new. With frame, report
 *                                  when it is time to draw the next one; with whole,
 *                                  say that all of it is new, as some apps always do
 *     plain NAME                   draw all of it, without any of those
 *     torn NAME                    draw it, and take its memory away before anybody looks
 *     geometry NAME X Y W H        the part of the surface that is the window
 *     part NAME PARENT X Y W H RRGGBB  a surface of its own, in a window
 *     swap NAME RRGGBB             take that away, and at once put another there
 *     gone NAME                    take it away, and draw nothing after that
 *     carry NAME                   drag a text out of it, from the next press on
 *     env NAME                     say what is in the environment
 *     keys -                       from now on say which keys, by their numbers, and
 *                                  with what held: "struck NAME 46 down 4"
 *     hands - VERSION              have it said whose hands those are ("hands 1 person"), and from
 *                                  version 2 on which keyboard is a Mac's ("command 1")
 *     handoffs -                   as mac/viewer does: is that to be had? ("handoffs on", "off"
 *                                  or "none")
 *     handoff NAME PART            that part of the window shows one of a Mac's, which can be
 *                                  used there: says "placed NAME ...", "unplaced NAME", "asked ..."
 *     state NAME N                 how it is with that (QOO_HANDOFF_V1_STATE)
 *     number - DIGITS              have a number shown that is compared with a Mac's; none: no more
 *     leave-it -                   let go of all that
 *     name NAME                    name that window to other programs: says the handle
 *     of NAME HANDLE               it is a dialog of the window with that handle
 *     timed NAME RRGGBB            draw it, and say when that was on the screen
 *     quiet MS                     say when nobody has done anything for so long
 *     take NAME, drink NAME N [all]  ask for a paste, and read none of it yet; then a
 *                                  piece of the Nth of those, or the rest of it
 */
#define _GNU_SOURCE
#include <fcntl.h>
#include <poll.h>
#include <stdarg.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>
#include <wayland-client.h>
#ifdef HAVE_SDBUS
#include <systemd/sd-bus.h>
#endif
#include "activation.h"
#include "dialog.h"
#include "fractional.h"
#include "foreign.h"
#include "hands.h"
#include "idle.h"
#include "idling.h"
#include "layer.h"
#include "presentation.h"
#include "primary.h"
#include "shell.h"
#include "tag.h"
#include "decoration.h"
#include "kde.h"
#include "viewporter.h"

#define KEY_N 49

struct surface {
	struct surface *next;
	char name[64], opens_by_key[64], opens_by_click[64];
	bool carried; // from the next press on
	uint32_t icon; // colour of the next drag icon, or zero
	bool maximize; // after the first buffer
	bool hiding;  // what it is asked until that is through is about nothing any more
	struct wl_surface *wl;
	struct wp_fractional_scale_v1 *fractional;
	struct xdg_surface *xdg;
	struct xdg_toplevel *toplevel;
	struct zxdg_toplevel_decoration_v1 *bar;
	struct org_kde_kwin_server_decoration *kde;
	struct xdg_popup *popup;
	struct xdg_dialog_v1 *dialog;
	bool fixed; // ignores requests to resize, like a dialog already at its minimum
	bool fits; // it takes no more than it is told there is
	int width, height;
	uint32_t color, final_color;
	struct spot { int x, y, w, h; uint32_t color; } spot[128];
	int nspot, frames, round;
	bool idle, paced;
	uint32_t pending_configure;
	struct surface *parent; // of a part of a window
	struct wl_subsurface *sub;
	struct qoo_handoff_v1 *handoff;
	struct wp_viewport *viewport;
	int x, y;
	struct zwlr_layer_surface_v1 *layer; // if it is a panel
};

static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct wl_subcompositor *parts;
static struct wp_viewporter *viewporter;
static struct wp_fractional_scale_manager_v1 *scales;
static struct xdg_wm_base *shell;
static struct xdg_wm_dialog_v1 *dialogs;
static struct zxdg_decoration_manager_v1 *decorations;
static struct org_kde_kwin_server_decoration_manager *kde;
static struct wl_seat *seat;
static struct xdg_activation_v1 *activation;
static struct xdg_toplevel_tag_manager_v1 *tags;
static uint32_t hands; // the number of that global
static bool viewer; // it asks for that from the beginning
static struct zwlr_layer_shell_v1 *layers;
static struct zwp_idle_inhibit_manager_v1 *idle;
static struct wl_data_device_manager *clipboards;
static struct wl_data_device *clipboard;
static struct wl_data_offer *copied; // what there is to paste
static struct surface *surfaces, *pointed, *typing;
static const char *app_id = "client";
static uint32_t last_serial, remembered, entered;
static struct wl_pointer *mouse;
static int at_x, at_y; // the pointer, in what it is on
static FILE *out;

static void say(const char *format, ...) {
	va_list args;
	va_start(args, format);
	vfprintf(out, format, args);
	va_end(args);
	fputc('\n', out);
	fflush(out);
}

/* A client that pastes from its own selection until cancelled. */
static struct zwp_primary_selection_device_manager_v1 *manager;
static struct zwp_primary_selection_device_v1 *primary;
static struct zwp_primary_selection_offer_v1 *selection;
static struct zwp_primary_selection_source_v1 *native;
static struct wl_display *connection;

static void primary_send(void *data, struct zwp_primary_selection_source_v1 *source,
		const char *type, int fd) {
	say("sending-primary %s", (char *)data);
	if (write(fd, data, strlen(data)) < 0) say("closed");
	close(fd);
}

static void primary_cancel(void *data, struct zwp_primary_selection_source_v1 *source) {
	if (native == source) native = NULL;
	say("cancel-primary %s", (char *)data);
	zwp_primary_selection_source_v1_destroy(source);
	free(data);
}

static const struct zwp_primary_selection_source_v1_listener primary_source = {
	primary_send, primary_cancel,
};

static void select_text(uint32_t serial, const char *words) {
	struct zwp_primary_selection_source_v1 *source = NULL;
	if (*words) {
		native = source = zwp_primary_selection_device_manager_v1_create_source(manager);
		zwp_primary_selection_source_v1_add_listener(source, &primary_source, strdup(words));
		zwp_primary_selection_source_v1_offer(source, "text/plain");
		zwp_primary_selection_source_v1_offer(source, "text/plain;charset=utf-8"); // (for GTK)
	}
	zwp_primary_selection_device_v1_set_selection(primary, source, serial);
}

static void primary_type(void *data, struct zwp_primary_selection_offer_v1 *offer,
		const char *type) {}
static const struct zwp_primary_selection_offer_v1_listener types = {primary_type};

static void primary_offer(void *data, struct zwp_primary_selection_device_v1 *device,
		struct zwp_primary_selection_offer_v1 *offer) {
	zwp_primary_selection_offer_v1_add_listener(offer, &types, NULL);
}

static void primary_given(void *data, struct zwp_primary_selection_device_v1 *device,
		struct zwp_primary_selection_offer_v1 *offer) {
	if (selection) zwp_primary_selection_offer_v1_destroy(selection);
	selection = offer;
	say("primary %s", offer ? "offered" : "none");
}

static const struct zwp_primary_selection_device_v1_listener primary_listener = {
	primary_offer, primary_given,
};

static void middle(void) {
	int ends[2];
	char got[200] = "";
	if (native) {
		snprintf(got, sizeof(got), "%s",
			(char *)zwp_primary_selection_source_v1_get_user_data(native));
	} else if (selection && pipe(ends) == 0) {
		zwp_primary_selection_offer_v1_receive(selection, "text/plain", ends[1]);
		close(ends[1]);
		wl_display_flush(connection);
		struct pollfd poller = {ends[0], POLLIN, 0};
		if (poll(&poller, 1, 1500) > 0 && read(ends[0], got, sizeof(got) - 1) < 0) {
			say("cannot read");
		}
		close(ends[0]);
	}
	say("middle %s", got[0] ? got : "nothing");
}

static const char *name_of(struct surface *surface) {
	return surface ? surface->name : "?";
}

static struct surface *by_name(const char *name) {
	struct surface *surface = surfaces;
	while (surface && strcmp(surface->name, name)) {
		surface = surface->next;
	}
	return surface;
}

static struct surface *by_wl(struct wl_surface *wl) {
	struct surface *surface = surfaces;
	while (surface && surface->wl != wl) {
		surface = surface->next;
	}
	return surface;
}

/* ---- what is shown -------------------------------------------------------- */

static void surface_output(void *data, struct wl_surface *wl, struct wl_output *output) {}
static void surface_transform(void *data, struct wl_surface *wl, uint32_t transform) {}
static void buffer_scale(void *data, struct wl_surface *wl, int32_t scale) {
	say("scale %s %d", name_of(data), scale);
}
static const struct wl_surface_listener surface_listener = {
	.enter = surface_output, .leave = surface_output,
	.preferred_buffer_scale = buffer_scale, .preferred_buffer_transform = surface_transform,
};

static void fractional_scale(void *data, struct wp_fractional_scale_v1 *object, uint32_t scale) {
	say("fractional %s %u", name_of(data), scale);
}
static const struct wp_fractional_scale_v1_listener fractional_listener = {fractional_scale};

static void surface_create(struct surface *surface) {
	surface->wl = wl_compositor_create_surface(compositor);
	wl_surface_add_listener(surface->wl, &surface_listener, surface);
	if (scales) {
		surface->fractional = wp_fractional_scale_manager_v1_get_fractional_scale(scales, surface->wl);
		wp_fractional_scale_v1_add_listener(surface->fractional, &fractional_listener, surface);
	}
}

static void surface_drop(struct surface *surface) {
	if (surface->fractional) wp_fractional_scale_v1_destroy(surface->fractional);
	wl_surface_destroy(surface->wl);
	surface->fractional = NULL;
	surface->wl = NULL;
}

static struct surface *surface_new(const char *name, int width, int height) {
	struct surface *surface = calloc(1, sizeof(*surface));
	snprintf(surface->name, sizeof(surface->name), "%s", name);
	surface->width = width;
	surface->height = height;
	surface->color = 0xff336699;
	surface_create(surface);
	surface->next = surfaces;
	surfaces = surface;
	return surface;
}

/* (Nobody looks at it any more: another is drawn each time.) */
static void buffer_release(void *data, struct wl_buffer *buffer) {
	wl_buffer_destroy(buffer);
}
static const struct wl_buffer_listener buffer_listener = {buffer_release};

static bool torn;

enum fill { XRGB, OPAQUE, OVERSIZED, PARTIAL, EMPTY, CLEAR, ROUND };

/* `scale` times as sharp: then its right half has another colour. With so many
 * `dots`, the last of which is said to be new. */
static void paint(struct surface *surface, int scale, int dots, enum fill fill) {
	int density = surface->viewport ? 2 * scale : scale;
	int width = surface->width * density, height = surface->height * density;
	int corner = 21; // left transparent when only part is opaque
	int stride = width * 4, size = stride * height;
	int fd = memfd_create("client", MFD_CLOEXEC);
	if (fd < 0 || ftruncate(fd, size) < 0) {
		exit(1);
	}
	uint32_t *pixels = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	for (int i = 0; i < size / 4; i++) {
		int x = i % width, y = i / width, dot = (y - 10) / 20 * 14 + (x - 10) / 20;
		bool on = x >= 10 && y >= 10 && x < 290 && dot < dots;
		bool clear = fill == CLEAR || fill == EMPTY ||
			(fill == PARTIAL && x < corner * density && y < corner * density);
		if (fill == ROUND) {
			double r = surface->round * density, dx = r - 0.5 - (x < width / 2 ? x : width - 1 - x),
				dy = r - 0.5 - (y < height / 2 ? y : height - 1 - y);
			clear = dx > 0 && dy > 0 && dx * dx + dy * dy > r * r;
		}
		pixels[i] = clear ? 0 : on ? 0xffffffff - (uint32_t)dot * 0x000a0000 :
			scale > 1 && x >= width / 2 ? 0xff996633 : surface->color;
		for (int s = 0; s < surface->nspot; s++) {
			struct spot *spot = &surface->spot[s];
			if (x >= spot->x && x < spot->x + spot->w && y >= spot->y && y < spot->y + spot->h) {
				pixels[i] = spot->color;
			}
		}
	}
	munmap(pixels, size);
	struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, size);
	struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, width, height, stride,
		fill == XRGB ? WL_SHM_FORMAT_XRGB8888 : WL_SHM_FORMAT_ARGB8888);
	wl_buffer_add_listener(buffer, &buffer_listener, NULL);
	wl_shm_pool_destroy(pool);
	if (torn) {
		wl_display_roundtrip(connection); // (whoever draws it has it by now)
		if (ftruncate(fd, 0) < 0) exit(1);
	}
	close(fd);
	wl_surface_attach(surface->wl, buffer, 0, 0);
	wl_surface_set_buffer_scale(surface->wl, scale);
	if (fill == CLEAR || fill == ROUND) {
		wl_surface_set_opaque_region(surface->wl, NULL);
	} else if (fill != XRGB) {
		struct wl_region *region = wl_compositor_create_region(compositor);
		if (fill == OVERSIZED) {
			wl_region_add(region, -10, -10, surface->width + 20, surface->height + 20);
		} else if (fill != EMPTY) {
			wl_region_add(region, 0, 0, surface->width, surface->height);
			if (fill == PARTIAL) wl_region_subtract(region, 0, 0, corner, corner);
		}
		wl_surface_set_opaque_region(surface->wl, region);
		wl_region_destroy(region);
	}
	if (dots < 0) { // (only the last of the spots)
		struct spot *spot = &surface->spot[surface->nspot - 1];
		wl_surface_damage(surface->wl, spot->x, spot->y, spot->w, spot->h);
	} else if (dots > 0) {
		wl_surface_damage(surface->wl, 10 + (dots - 1) % 14 * 20, 10 + (dots - 1) / 14 * 20, 20, 20);
	} else {
		wl_surface_damage(surface->wl, 0, 0, surface->width, surface->height);
	}
	wl_surface_commit(surface->wl);
}

static void draw(struct surface *surface) {
	paint(surface, 1, 0, XRGB);
}

static void next_frame(struct surface *surface);

static void painted(void *data, struct wl_callback *callback, uint32_t time) {
	struct surface *surface = data;
	wl_callback_destroy(callback);
	if (surface->paced) {
		say("painted %s %u", surface->name, time);
	} else {
		say("painted %s", surface->name);
	}
	if (surface->pending_configure && surface->wl) {
		xdg_surface_ack_configure(surface->xdg, surface->pending_configure);
		surface->pending_configure = 0;
		if (surface->frames == 1) draw(surface);
	}
	if (--surface->frames > 0 && surface->wl) {
		next_frame(surface);
	} else if (surface->final_color && surface->wl) {
		surface->color = surface->final_color;
		surface->final_color = 0;
		draw(surface);
	}
}

static void request_frame(struct surface *surface) {
	static const struct wl_callback_listener listener = {painted};
	wl_callback_add_listener(wl_surface_frame(surface->wl), &listener, surface);
}

static void next_frame(struct surface *surface) {
	request_frame(surface);
	if (surface->idle) {
		wl_surface_commit(surface->wl); // (it asks for its turn, and has nothing new then)
	} else {
		draw(surface);
	}
}

static uint32_t color_of(const char *word) {
	return 0xff000000 | (uint32_t)strtoul(word, NULL, 16);
}

/* Shown with what it is a part of. */
static void part_show(struct surface *part) {
	if (!part->wl) surface_create(part);
	part->sub = wl_subcompositor_get_subsurface(parts, part->wl, part->parent->wl);
	wl_subsurface_set_desync(part->sub);
	wl_subsurface_set_position(part->sub, part->x, part->y);
	draw(part);
	wl_surface_commit(part->parent->wl);
}

static void part_drop(struct surface *part) {
	if (part->viewport) {
		wp_viewport_destroy(part->viewport);
		part->viewport = NULL;
	}
	wl_subsurface_destroy(part->sub);
	part->sub = NULL;
	surface_drop(part);
}

static void xdg_configure(void *data, struct xdg_surface *xdg, uint32_t serial) {
	struct surface *surface = data;
	if (surface->hiding) {
		return;
	}
	if (surface->paced && surface->frames > 0) {
		surface->pending_configure = serial;
		return;
	}
	xdg_surface_ack_configure(xdg, serial);
	draw(surface);
	if (surface->maximize) {
		surface->maximize = false;
		xdg_toplevel_set_maximized(surface->toplevel);
	}
}
static const struct xdg_surface_listener xdg_listener = {xdg_configure};

static void toplevel_configure(void *data, struct xdg_toplevel *toplevel,
		int32_t width, int32_t height, struct wl_array *states) {
	struct surface *surface = data;
	if (!surface->fixed && width > 0 && height > 0) {
		surface->width = width;
		surface->height = height;
	}
	bool resizing = false;
	uint32_t *state;
	wl_array_for_each(state, states) {
		resizing = resizing || *state == XDG_TOPLEVEL_STATE_RESIZING;
	}
	say("size %s %d %d%s", surface->name, width, height, resizing ? " resizing" : "");
}
static void toplevel_bounds(void *data, struct xdg_toplevel *toplevel, int32_t width,
		int32_t height) {
	struct surface *surface = data;
	say("most %s %d %d", surface->name, width, height);
	if (surface->fits) {
		surface->width = surface->width > width ? width : surface->width;
		surface->height = surface->height > height ? height : surface->height;
	}
}
static void toplevel_close(void *data, struct xdg_toplevel *toplevel) {
	say("close %s", name_of(data));
}
static void toplevel_buttons(void *data, struct xdg_toplevel *toplevel, struct wl_array *all) {
	uint32_t *each;
	fprintf(out, "buttons %s", name_of(data));
	wl_array_for_each(each, all) {
		fprintf(out, " %s", *each == XDG_TOPLEVEL_WM_CAPABILITIES_WINDOW_MENU ? "menu" :
			*each == XDG_TOPLEVEL_WM_CAPABILITIES_MAXIMIZE ? "maximize" :
			*each == XDG_TOPLEVEL_WM_CAPABILITIES_MINIMIZE ? "minimize" : "fullscreen");
	}
	say("");
}
static const struct xdg_toplevel_listener toplevel_listener = {
	.configure = toplevel_configure, .close = toplevel_close,
	.configure_bounds = toplevel_bounds, .wm_capabilities = toplevel_buttons,
};

/* Who draws the title bar: what qoo says to that, both ways. */
static void bar_configure(void *data, struct zxdg_toplevel_decoration_v1 *bar, uint32_t mode) {
	say("bar %s %s", name_of(data),
		mode == ZXDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE ? "qoo" : "own");
}
static const struct zxdg_toplevel_decoration_v1_listener bar_listener = {bar_configure};

static void kde_mode(void *data, struct org_kde_kwin_server_decoration *bar, uint32_t mode) {
	say("bar %s %s", name_of(data),
		mode == ORG_KDE_KWIN_SERVER_DECORATION_MANAGER_MODE_SERVER ? "qoo" : "own");
}
static const struct org_kde_kwin_server_decoration_listener kde_listener = {kde_mode};

static void kde_default(void *data, struct org_kde_kwin_server_decoration_manager *manager,
		uint32_t mode) {
	say("bars %s", mode == ORG_KDE_KWIN_SERVER_DECORATION_MANAGER_MODE_SERVER ? "qoo" : "own");
}
static const struct org_kde_kwin_server_decoration_manager_listener kde_manager_listener = {
	kde_default,
};

static void bar_wanted(struct surface *surface, bool own) {
	if (surface->bar) {
		zxdg_toplevel_decoration_v1_set_mode(surface->bar, own ?
			ZXDG_TOPLEVEL_DECORATION_V1_MODE_CLIENT_SIDE :
			ZXDG_TOPLEVEL_DECORATION_V1_MODE_SERVER_SIDE);
	} else if (surface->kde) {
		org_kde_kwin_server_decoration_request_mode(surface->kde, own ?
			ORG_KDE_KWIN_SERVER_DECORATION_MANAGER_MODE_CLIENT :
			ORG_KDE_KWIN_SERVER_DECORATION_MANAGER_MODE_SERVER);
	}
}

/* What is said of a window with KEY=, or NULL. */
static const char *said_of(char **more, int count, const char *key) {
	for (int i = 0; i < count; i++) {
		if (!strncmp(more[i], key, strlen(key))) {
			return more[i] + strlen(key);
		}
	}
	return NULL;
}

static struct zxdg_importer_v2 *importer;
static void ungrouped(void *data, struct zxdg_imported_v2 *imported) {
	say("alone %s", name_of(data));
}
static const struct zxdg_imported_v2_listener of_listener = {.destroyed = ungrouped};

static void belongs_to(struct surface *surface, const char *handle) {
	struct zxdg_imported_v2 *of = zxdg_importer_v2_import_toplevel(importer, handle);
	zxdg_imported_v2_add_listener(of, &of_listener, surface);
	zxdg_imported_v2_set_parent_of(of, surface->wl);
}

static void window_new(const char *name, const char *parent, const char *token,
		char **more, int count) {
	int width = 300, height = 200;
	const char *size = said_of(more, count, "size="), *first = said_of(more, count, "first=");
	if (size) {
		sscanf(size, "%dx%d", &width, &height);
	}
	struct surface *surface = surface_new(name, width, height), *of = by_name(parent);
	surface->fits = size && size[strlen(size) - 1] == 'x';
	/* (KDE-: as GTK does it, before there is a window. OWN: it is to draw it itself.) */
	if (kde && !strncmp(name, "KDE-", 4)) {
		surface->kde = org_kde_kwin_server_decoration_manager_create(kde, surface->wl);
		org_kde_kwin_server_decoration_add_listener(surface->kde, &kde_listener, surface);
		bar_wanted(surface, !strncmp(name, "KDE-OWN", 7));
	}
	surface->xdg = xdg_wm_base_get_xdg_surface(shell, surface->wl);
	xdg_surface_add_listener(surface->xdg, &xdg_listener, surface);
	surface->toplevel = xdg_surface_get_toplevel(surface->xdg);
	xdg_toplevel_add_listener(surface->toplevel, &toplevel_listener, surface);
	xdg_toplevel_set_title(surface->toplevel, name);
	xdg_toplevel_set_app_id(surface->toplevel, app_id);
	for (int i = 0; i < count; i++) {
		if (!strncmp(more[i], "of=", 3)) {
			belongs_to(surface, more[i] + 3);
		} else if (tags && !strncmp(more[i], "tag=", 4)) {
			xdg_toplevel_tag_manager_v1_set_toplevel_tag(tags, surface->toplevel, more[i] + 4);
		}
	}
	if (decorations && !strncmp(name, "SSD-", 4)) {
		surface->bar = zxdg_decoration_manager_v1_get_toplevel_decoration(decorations,
			surface->toplevel);
		zxdg_toplevel_decoration_v1_add_listener(surface->bar, &bar_listener, surface);
		if (!strncmp(name, "SSD-OWN", 7)) {
			bar_wanted(surface, true);
		}
	}
	surface->maximize = !strncmp(name, "MAX-", 4);
	if (!strncmp(name, "FULL", 4)) {
		xdg_toplevel_set_fullscreen(surface->toplevel, NULL);
	}
	if (first && !strcmp(first, "max")) {
		xdg_toplevel_set_maximized(surface->toplevel);
	} else if (first && !strcmp(first, "fixed")) {
		surface->fixed = true;
		xdg_toplevel_set_min_size(surface->toplevel, width, height);
		xdg_toplevel_set_max_size(surface->toplevel, width, height);
	} else if (first && !strcmp(first, "min")) {
		xdg_toplevel_set_minimized(surface->toplevel);
	}
	if (of) {
		xdg_toplevel_set_parent(surface->toplevel, of->toplevel);
	}
	if (token[0]) {
		xdg_activation_v1_activate(activation, token, surface->wl);
	}
	wl_surface_commit(surface->wl);
}

static void popup_configure(void *data, struct xdg_popup *popup, int32_t x,
		int32_t y, int32_t width, int32_t height) {
	struct surface *surface = data;
	surface->width = width;
	surface->height = height;
	say("popup %s %d %d %d %d", surface->name, x, y, width, height);
}
static void popup_moved(void *data, struct xdg_popup *popup, uint32_t token) {
	say("repositioned %s %u", name_of(data), token);
}
static void popup_done(void *data, struct xdg_popup *popup) {
	say("done %s", name_of(data));
}
static const struct xdg_popup_listener popup_listener = {
	.configure = popup_configure, .popup_done = popup_done, .repositioned = popup_moved,
};

static struct xdg_positioner *comes_out(int x, int y, int width, int height) {
	struct xdg_positioner *where = xdg_wm_base_create_positioner(shell);
	xdg_positioner_set_size(where, width, height);
	xdg_positioner_set_anchor_rect(where, x, y, 1, 1);
	xdg_positioner_set_anchor(where, XDG_POSITIONER_ANCHOR_BOTTOM_RIGHT);
	xdg_positioner_set_gravity(where, XDG_POSITIONER_GRAVITY_BOTTOM_RIGHT);
	xdg_positioner_set_constraint_adjustment(where,
		XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_SLIDE_X |
		XDG_POSITIONER_CONSTRAINT_ADJUSTMENT_SLIDE_Y);
	return where;
}

static void menu_new(const char *name, struct surface *parent, char **more, int count) {
	int x, y, width = 120, height = 100;
	const char *at = said_of(more, count, "at="), *size = said_of(more, count, "size=");
	bool loose = at && sscanf(at, "%d,%d", &x, &y) == 2;
	if (size) {
		sscanf(size, "%dx%d", &width, &height);
	}
	struct surface *surface = surface_new(name, width, height);
	surface->xdg = xdg_wm_base_get_xdg_surface(shell, surface->wl);
	xdg_surface_add_listener(surface->xdg, &xdg_listener, surface);
	struct xdg_positioner *where = loose ? comes_out(x, y, width, height) :
		xdg_wm_base_create_positioner(shell);
	if (!loose) {
		xdg_positioner_set_size(where, surface->width, surface->height);
		xdg_positioner_set_anchor_rect(where, 10, 10, 1, 1);
	}
	surface->popup = xdg_surface_get_popup(surface->xdg, parent->xdg, where);
	xdg_positioner_destroy(where);
	if (parent->layer) {
		zwlr_layer_surface_v1_get_popup(parent->layer, surface->popup);
	}
	xdg_popup_add_listener(surface->popup, &popup_listener, surface);
	if (!loose) {
		xdg_popup_grab(surface->popup, seat, last_serial);
	}
	wl_surface_commit(surface->wl);
}

static void layer_configure(void *data, struct zwlr_layer_surface_v1 *layer,
		uint32_t serial, uint32_t width, uint32_t height) {
	zwlr_layer_surface_v1_ack_configure(layer, serial);
	draw(data);
}
static void layer_closed(void *data, struct zwlr_layer_surface_v1 *layer) {
	say("close %s", name_of(data));
}
static const struct zwlr_layer_surface_v1_listener layer_listener = {
	layer_configure, layer_closed,
};

static void panel_new(const char *name, const char *layer) {
	static const char *const names[] = {"background", "bottom", "top", "overlay"};
	uint32_t which = 0;
	while (which < 3 && strcmp(names[which], layer)) {
		which++;
	}
	struct surface *surface = surface_new(name, 400, 200);
	struct zwlr_layer_surface_v1 *shown = zwlr_layer_shell_v1_get_layer_surface(
		layers, surface->wl, NULL, which, name);
	zwlr_layer_surface_v1_add_listener(shown, &layer_listener, surface);
	surface->layer = shown;
	zwlr_layer_surface_v1_set_size(shown, surface->width, surface->height);
	zwlr_layer_surface_v1_set_anchor(shown, which ? ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM :
		ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP);
	zwlr_layer_surface_v1_set_keyboard_interactivity(shown,
		ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_ON_DEMAND);
	wl_surface_commit(surface->wl);
}

/* (What has been said of it is still heard, by its name: its memory stays.) */
static void surface_end(struct surface *surface) {
	struct surface **at = &surfaces;
	while (*at != surface) {
		at = &(*at)->next;
	}
	*at = surface->next;
	typing = typing == surface ? NULL : typing;
	pointed = pointed == surface ? NULL : pointed;
	if (surface->sub) {
		part_drop(surface);
		return;
	}
	if (surface->viewport) wp_viewport_destroy(surface->viewport);
	if (surface->handoff) qoo_handoff_v1_destroy(surface->handoff);
	if (surface->dialog) xdg_dialog_v1_destroy(surface->dialog);
	if (surface->bar) zxdg_toplevel_decoration_v1_destroy(surface->bar);
	if (surface->kde) org_kde_kwin_server_decoration_release(surface->kde);
	if (surface->popup) xdg_popup_destroy(surface->popup);
	if (surface->toplevel) xdg_toplevel_destroy(surface->toplevel);
	if (surface->xdg) xdg_surface_destroy(surface->xdg);
	if (surface->layer) zwlr_layer_surface_v1_destroy(surface->layer);
	if (surface->wl) surface_drop(surface);
}

/* ---- what is heard -------------------------------------------------------- */

static void open_next(char *name) {
	if (name[0]) {
		window_new(name, "", "", NULL, 0);
		name[0] = '\0';
	}
}

static void keyboard_keymap(void *data, struct wl_keyboard *keyboard,
		uint32_t format, int32_t fd, uint32_t size) {
	close(fd);
}
static bool say_keys;
static uint32_t held_now;
static void keyboard_enter(void *data, struct wl_keyboard *keyboard,
		uint32_t serial, struct wl_surface *wl, struct wl_array *keys) {
	typing = by_wl(wl);
	say("typing %s", name_of(typing));
	uint32_t *key;
	wl_array_for_each(key, keys) {
		if (say_keys) say("struck %s %u already", name_of(typing), *key);
	}
}
static void keyboard_leave(void *data, struct wl_keyboard *keyboard,
		uint32_t serial, struct wl_surface *wl) {
	say("nottyping %s", name_of(typing));
	typing = NULL;
}
static void keyboard_key(void *data, struct wl_keyboard *keyboard,
		uint32_t serial, uint32_t time, uint32_t key, uint32_t state) {
	last_serial = serial;
	say("key %s %s", name_of(typing), state ? "down" : "up");
	if (say_keys) {
		say("struck %s %u %s %u", name_of(typing), key, state ? "down" : "up", held_now);
	}
	if (state && key == KEY_N && typing) {
		open_next(typing->opens_by_key);
	}
}
static void keyboard_modifiers(void *data, struct wl_keyboard *keyboard,
		uint32_t serial, uint32_t depressed, uint32_t latched, uint32_t locked,
		uint32_t group) {
	static uint32_t group_now;
	held_now = depressed | latched;
	say("held %u", depressed);
	if (group != group_now) say("layout %u", group);
	group_now = group;
}
static void keyboard_repeat(void *data, struct wl_keyboard *keyboard,
		int32_t rate, int32_t delay) {
	say("repeats %d %d", rate, delay);
}
static const struct wl_keyboard_listener keyboard_listener = {
	keyboard_keymap, keyboard_enter, keyboard_leave, keyboard_key,
	keyboard_modifiers, keyboard_repeat,
};

static void carry(struct surface *from, uint32_t serial);

static void pointer_enter(void *data, struct wl_pointer *pointer, uint32_t serial,
		struct wl_surface *wl, wl_fixed_t x, wl_fixed_t y) {
	pointed = by_wl(wl);
	mouse = pointer;
	entered = serial;
	at_x = wl_fixed_to_int(x);
	at_y = wl_fixed_to_int(y);
	say("enter %s", name_of(pointed));
	say("came %s %d %d", name_of(pointed), at_x, at_y);
}
static void pointer_leave(void *data, struct wl_pointer *pointer, uint32_t serial,
		struct wl_surface *wl) {
	say("leave %s", name_of(pointed));
	pointed = NULL;
}
static void pointer_motion(void *data, struct wl_pointer *pointer, uint32_t time,
		wl_fixed_t x, wl_fixed_t y) {
	at_x = wl_fixed_to_int(x);
	at_y = wl_fixed_to_int(y);
}
static void pointer_button(void *data, struct wl_pointer *pointer, uint32_t serial,
		uint32_t time, uint32_t button, uint32_t state) {
	last_serial = serial;
	say("button %s %s", name_of(pointed), state ? "down" : "up");
	say("at %s %d %d", name_of(pointed), at_x, at_y);
	if (state && button == 0x112 && primary) middle();
	if (state && pointed && pointed->carried) {
		pointed->carried = false;
		carry(pointed, serial);
	}
	if (!state && pointed) {
		open_next(pointed->opens_by_click);
	}
}
static void pointer_axis(void *data, struct wl_pointer *pointer, uint32_t time,
		uint32_t axis, wl_fixed_t value) {
	say("scroll %s", name_of(pointed));
	say("turned %d", wl_fixed_to_int(value));
}
static void pointer_frame(void *data, struct wl_pointer *pointer) {
}
static void pointer_source(void *data, struct wl_pointer *pointer, uint32_t source) {
}
static void pointer_stop(void *data, struct wl_pointer *pointer, uint32_t time,
		uint32_t axis) {
}
static void pointer_discrete(void *data, struct wl_pointer *pointer, uint32_t axis,
		int32_t steps) {
}
static const struct wl_pointer_listener pointer_listener = {
	pointer_enter, pointer_leave, pointer_motion, pointer_button, pointer_axis,
	pointer_frame, pointer_source, pointer_stop, pointer_discrete,
};

static void seat_capabilities(void *data, struct wl_seat *which, uint32_t has) {
	static struct wl_pointer *pointer;
	static struct wl_keyboard *keyboard;
	if ((has & WL_SEAT_CAPABILITY_POINTER) && !pointer) {
		pointer = wl_seat_get_pointer(which);
		wl_pointer_add_listener(pointer, &pointer_listener, NULL);
	}
	if ((has & WL_SEAT_CAPABILITY_KEYBOARD) && !keyboard) {
		keyboard = wl_seat_get_keyboard(which);
		wl_keyboard_add_listener(keyboard, &keyboard_listener, NULL);
	}
}
static void seat_name(void *data, struct wl_seat *which, const char *name) {
}
static const struct wl_seat_listener seat_listener = {seat_capabilities, seat_name};

/* The clipboard: "copy WINDOW TEXT [TYPES]", and "paste WINDOW [TYPE]" says what comes.
 * "later WINDOW TEXT" copies for what was done last before "remember WINDOW". After
 * "slowly WINDOW" whoever asks for it gets no end of it before "rest WINDOW TEXT",
 * and after "quickly WINDOW" all of it again. */
static bool slowly;
static char copy_how[32];
static struct wl_data_source *offering;
static struct wl_data_source *mine; // it pastes that by itself, as apps do, until it is told
static const char *mine_text;
static int taken[20], ntaken;
static bool refuse_drop, read_drop, twice_drop, keep_drop;
static struct surface *over; // what is dragged now
static struct wl_data_offer *carried; // that
static struct wl_data_source *carrying; // and where it comes from
static int held = -1;
static void source_target(void *data, struct wl_data_source *source,
		const char *type) {
}
static void source_send(void *data, struct wl_data_source *source,
		const char *type, int32_t fd) {
	say("asked-for %s", type);
	if (!strcmp(copy_how, "stall") && held < 0) {
		held = fd; // never answer this request, still serve the next
		say("stalled %s", type);
		return;
	}
	if (!strcmp(copy_how, "stall-html") && !strcmp(type, "text/html")) {
		held = fd;
		say("stalled %s", type);
		return;
	}
	if (!strcmp(copy_how, "once")) {
		usleep(300000); // (see the test)
	}
	if (!strcmp(type, "text/html")) {
		if (write(fd, "html ", 5) < 0) say("closed");
	}
	if (!strcmp(copy_how, "many")) {
		char piece[4096];
		memset(piece, 'x', sizeof(piece));
		for (int left = atoi(data); left > 0;) {
			ssize_t n = write(fd, piece, left > 4096 ? 4096 : left);
			if (n <= 0) break;
			left -= (int)n;
		}
	} else if (write(fd, data, strlen(data)) < 0) {
		say("cannot send");
	}
	if (!strcmp(copy_how, "nul") || !strcmp(copy_how, "inside")) {
		if (write(fd, "\0X", !strcmp(copy_how, "nul") ? 1 : 2) < 0) say("closed");
	} else if (!strcmp(copy_how, "drip")) {
		for (int i = 0; i < 100; i++) {
			usleep(30000);
			if (write(fd, "x", 1) != 1) break;
		}
	}
	if (slowly) {
		held = fd;
		say("sending");
		return;
	}
	close(fd);
	if (!strcmp(copy_how, "once")) _exit(0);
}
/* Selection changes can arrive on every focus change. Leaving an old
 * offer alive keeps its Wayland resource in the compositor as well. */
static void selection_changed(struct wl_data_offer *offer) {
	if (copied && copied != offer) {
		wl_data_offer_destroy(copied);
	}
	copied = offer;
}

static void source_cancelled(void *data, struct wl_data_source *source) {
	if (source == carrying) { // (and not what was copied, once something else is)
		say("cancelled");
		wl_data_source_destroy(source);
		carrying = NULL;
	} else {
		say("let-go %s", (char *)data);
		if (source == mine) {
			mine = NULL;
			selection_changed(NULL); // (what there is now it has yet to hear)
		}
	}
}
static void source_dropped(void *data, struct wl_data_source *source) {
	say("performed");
}
static void source_finished(void *data, struct wl_data_source *source) {
	say("finished");
	wl_data_source_destroy(source);
	carrying = NULL;
}
static void source_action(void *data, struct wl_data_source *source, uint32_t action) {
}
static const struct wl_data_source_listener source_listener = {
	source_target, source_send, source_cancelled, source_dropped, source_finished,
	source_action,
};
static void offer_type(void *data, struct wl_data_offer *offer, const char *type) {
	say("offered %s", type);
}
static void offer_actions(void *data, struct wl_data_offer *offer, uint32_t actions) {
}
static void offer_action(void *data, struct wl_data_offer *offer, uint32_t action) {
	if (offer == carried && action == WL_DATA_DEVICE_MANAGER_DND_ACTION_COPY) say("ready-copy");
}
static const struct wl_data_offer_listener offer_listener = {
	offer_type, offer_actions, offer_action,
};
static void clipboard_offer(void *data, struct wl_data_device *device,
		struct wl_data_offer *offer) {
	wl_data_offer_add_listener(offer, &offer_listener, NULL);
}
static void clipboard_enter(void *data, struct wl_data_device *device,
		uint32_t serial, struct wl_surface *wl, wl_fixed_t x, wl_fixed_t y,
		struct wl_data_offer *offer) {
	over = by_wl(wl);
	carried = offer;
	if (offer) {
		wl_data_offer_accept(offer, serial, refuse_drop ? NULL : "text/plain");
		wl_data_offer_set_actions(offer, WL_DATA_DEVICE_MANAGER_DND_ACTION_COPY,
			WL_DATA_DEVICE_MANAGER_DND_ACTION_COPY);
	}
	say("over %s", name_of(over));
}
static void clipboard_leave(void *data, struct wl_data_device *device) {
	say("out %s", name_of(over));
}
static void clipboard_motion(void *data, struct wl_data_device *device,
		uint32_t time, wl_fixed_t x, wl_fixed_t y) {
}
static void clipboard_drop(void *data, struct wl_data_device *device) {
	say("dropped %s", name_of(over));
	if (carried && !keep_drop) {
		if (twice_drop) { // as GTK does
			wl_data_offer_accept(carried, 0, "text/plain");
		}
		if (read_drop) {
			int ends[2];
			if (pipe(ends) == 0) {
				wl_data_offer_receive(carried, "text/plain", ends[1]);
				close(ends[1]);
				wl_display_flush(connection);
				struct pollfd p = {ends[0], POLLIN, 0};
				char buf[80] = "";
				if (poll(&p, 1, 1500) > 0 && read(ends[0], buf, sizeof(buf) - 1) > 0) {
					say("received %s", buf);
				}
				close(ends[0]);
			}
		}
		wl_data_offer_finish(carried);
		wl_data_offer_destroy(carried);
		carried = NULL;
	}
}
static void clipboard_selection(void *data, struct wl_data_device *device,
		struct wl_data_offer *offer) {
	selection_changed(offer);
}
static const struct wl_data_device_listener clipboard_listener = {
	clipboard_offer, clipboard_enter, clipboard_leave, clipboard_motion,
	clipboard_drop, clipboard_selection,
};

static void carry(struct surface *from, uint32_t serial) {
	struct wl_data_source *source =
		wl_data_device_manager_create_data_source(clipboards);
	wl_data_source_add_listener(source, &source_listener, strdup("carried"));
	wl_data_source_offer(source, "text/plain");
	wl_data_source_set_actions(source, WL_DATA_DEVICE_MANAGER_DND_ACTION_COPY);
	struct surface *icon = from->icon ? surface_new("drag-icon", 72, 32) : NULL;
	wl_data_device_start_drag(clipboard, source, from->wl, icon ? icon->wl : NULL, serial);
	if (icon) {
		icon->color = from->icon;
		wl_surface_offset(icon->wl, -8, -8);
		draw(icon);
		from->icon = 0;
	}
	carrying = source;
}

static void copy(const char *text, const char *mime, const char *how, uint32_t serial) {
	struct wl_data_source *source =
		wl_data_device_manager_create_data_source(clipboards);
	mine_text = strdup(text);
	wl_data_source_add_listener(source, &source_listener, (void *)mine_text);
	offering = mine = source;
	snprintf(copy_how, sizeof(copy_how), "%s", how);
	char types[200], *rest = types;
	snprintf(types, sizeof(types), "%s", *mime ? mime : "text/plain");
	for (const char *type; (type = strsep(&rest, ","));) {
		wl_data_source_offer(source, type);
	}
	wl_data_device_set_selection(clipboard, source, serial);
}

/* Ask for a paste, check it has started, then do not read any of it. */
static void take(struct wl_display *display) {
	int ends[2];
	if (!copied || ntaken == 20 || pipe(ends) < 0) return;
	fcntl(ends[0], F_SETPIPE_SZ, 4096);
	wl_data_offer_receive(copied, "text/plain", ends[1]);
	close(ends[1]);
	wl_display_flush(display);
	struct pollfd fd = {ends[0], POLLIN, 0};
	if (poll(&fd, 1, 1500) > 0 && (fd.revents & POLLIN)) {
		taken[ntaken++] = ends[0];
		say("taking %d", ntaken);
	} else {
		close(ends[0]);
	}
}

static void paste(struct wl_display *display, const char *type) {
	int ends[2];
	char got[200] = "";
	if (mine) {
		snprintf(got, sizeof(got), "%s", mine_text);
	} else if (copied && pipe(ends) == 0) {
		wl_data_offer_receive(copied, *type ? type : "text/plain", ends[1]);
		close(ends[1]);
		wl_display_flush(display);
		struct pollfd fd = {ends[0], POLLIN, 0};
		if (poll(&fd, 1, 1000) > 0 && read(ends[0], got, sizeof(got) - 1) < 0) {
			say("cannot read");
		}
		close(ends[0]);
	}
	say("pasted %s", got[0] ? got : "nothing");
}

/* All of it, of whatever kind, into a file: "save WINDOW TYPE FILE". */
static void save(struct wl_display *display, const char *type, const char *path) {
	int ends[2];
	long size = 0;
	FILE *file = copied && pipe(ends) == 0 ? fopen(path, "wb") : NULL;
	if (file) {
		wl_data_offer_receive(copied, type, ends[1]);
		close(ends[1]);
		wl_display_flush(display);
		struct pollfd fd = {ends[0], POLLIN, 0};
		char got[65536];
		ssize_t n;
		while (poll(&fd, 1, 2000) > 0 && (n = read(ends[0], got, sizeof(got))) > 0) {
			size += (long)fwrite(got, 1, (size_t)n, file);
		}
		close(ends[0]);
		fclose(file);
	}
	say("saved %ld", size);
}

static bool hold_ping;
static uint32_t pending_ping;
static void shell_ping(void *data, struct xdg_wm_base *which, uint32_t serial) {
	if (hold_ping) pending_ping = serial;
	else xdg_wm_base_pong(which, serial);
}
static const struct xdg_wm_base_listener shell_listener = {shell_ping};

/* ---- other programs, and what is on the screen when ------------------------ */

static struct zxdg_exporter_v2 *exporter;
static struct wp_presentation *presentation;
static struct ext_idle_notifier_v1 *idling;

static void named(void *data, struct zxdg_exported_v2 *exported, const char *handle) {
	say("named %s %s", name_of(data), handle);
}
static const struct zxdg_exported_v2_listener named_listener = {.handle = named};

static void timed_on(void *data, struct wp_presentation_feedback *feedback,
		struct wl_output *output) {
}
static void timed_shown(void *data, struct wp_presentation_feedback *feedback,
		uint32_t hi, uint32_t lo, uint32_t nsec, uint32_t refresh, uint32_t seq_hi,
		uint32_t seq_lo, uint32_t flags) {
	say("shown %s %u.%09u", name_of(data), lo, nsec);
	wp_presentation_feedback_destroy(feedback);
}
static void timed_never(void *data, struct wp_presentation_feedback *feedback) {
	say("never %s", name_of(data));
	wp_presentation_feedback_destroy(feedback);
}
static const struct wp_presentation_feedback_listener timed_listener = {
	timed_on, timed_shown, timed_never,
};

static void quiet_since(void *data, struct ext_idle_notification_v1 *notice) {
	say("quiet");
}
static void quiet_over(void *data, struct ext_idle_notification_v1 *notice) {
	say("back");
}
static const struct ext_idle_notification_v1_listener quiet_listener = {
	quiet_since, quiet_over,
};

static void hands_pointer(void *data, struct qoo_hands_v1 *of, uint32_t cursor, uint32_t kind) {
}
static void hands_keyboard(void *data, struct qoo_hands_v1 *of, uint32_t cursor, uint32_t kind) {
	say("hands %u %s", cursor, kind == QOO_HANDS_V1_KIND_PERSON ? "person" :
		kind == QOO_HANDS_V1_KIND_AGENT ? "agent" : "unknown");
}
static void hands_command(void *data, struct qoo_hands_v1 *of, uint32_t mac) {
	say("command %u", mac);
}
static const struct qoo_hands_v1_listener hands_listener = {
	hands_pointer, hands_keyboard, hands_command,
};

/* As what shows the windows of a Mac does. Ordinary programs never ask for it. */
static void hands_ask(struct wl_registry *registry, uint32_t version) {
	struct qoo_hands_manager_v1 *all = wl_registry_bind(registry, hands,
		&qoo_hands_manager_v1_interface, version);
	qoo_hands_v1_add_listener(qoo_hands_manager_v1_get_hands(all), &hands_listener, NULL);
}

static struct qoo_handoff_manager_v1 *handoffs;

static void handoffs_enabled(void *data, struct qoo_handoff_manager_v1 *of, uint32_t yes) {
	say("handoffs %s", yes ? "on" : "off");
}
static const struct qoo_handoff_manager_v1_listener handoffs_listener = {handoffs_enabled};

static void handoff_placed(void *data, struct qoo_handoff_v1 *of, uint32_t output, int32_t x,
		int32_t y, int32_t width, int32_t height, int32_t output_width, int32_t output_height,
		uint32_t output_scale) {
	say("placed %s %u %d %d %d %d %d %d %u", name_of(data), output, x, y, width, height,
		output_width, output_height, output_scale);
}
static void handoff_unplaced(void *data, struct qoo_handoff_v1 *of) {
	say("unplaced %s", name_of(data));
}
static void handoff_asked(void *data, struct qoo_handoff_v1 *of, uint32_t serial,
		uint32_t cursor, wl_fixed_t x, wl_fixed_t y) {
	say("asked %s %u %u %d %d", name_of(data), serial, cursor, wl_fixed_to_int(x),
		wl_fixed_to_int(y));
}
static const struct qoo_handoff_v1_listener handoff_listener = {
	handoff_placed, handoff_unplaced, handoff_asked,
};

static void registry_global(void *data, struct wl_registry *registry,
		uint32_t number, const char *what, uint32_t version) {
	if (!strcmp(what, wl_compositor_interface.name)) {
		compositor = wl_registry_bind(registry, number, &wl_compositor_interface, 6);
	} else if (!strcmp(what, wl_shm_interface.name)) {
		shm = wl_registry_bind(registry, number, &wl_shm_interface, 1);
	} else if (!strcmp(what, wl_subcompositor_interface.name)) {
		parts = wl_registry_bind(registry, number, &wl_subcompositor_interface, 1);
	} else if (!strcmp(what, wp_fractional_scale_manager_v1_interface.name)) {
		scales = wl_registry_bind(registry, number, &wp_fractional_scale_manager_v1_interface, 1);
	} else if (!strcmp(what, wp_viewporter_interface.name)) {
		viewporter = wl_registry_bind(registry, number, &wp_viewporter_interface, 1);
	} else if (!strcmp(what, xdg_wm_dialog_v1_interface.name)) {
		dialogs = wl_registry_bind(registry, number, &xdg_wm_dialog_v1_interface, 1);
	} else if (!strcmp(what, xdg_wm_base_interface.name)) {
		shell = wl_registry_bind(registry, number, &xdg_wm_base_interface,
			version < 5 ? version : 5);
		xdg_wm_base_add_listener(shell, &shell_listener, NULL);
	} else if (!strcmp(what, wl_seat_interface.name)) {
		seat = wl_registry_bind(registry, number, &wl_seat_interface, 5);
		wl_seat_add_listener(seat, &seat_listener, NULL);
	} else if (!strcmp(what, xdg_activation_v1_interface.name)) {
		activation = wl_registry_bind(registry, number, &xdg_activation_v1_interface, 1);
	} else if (!strcmp(what, zxdg_decoration_manager_v1_interface.name)) {
		decorations = wl_registry_bind(registry, number, &zxdg_decoration_manager_v1_interface, 1);
	} else if (!strcmp(what, org_kde_kwin_server_decoration_manager_interface.name)) {
		kde = wl_registry_bind(registry, number,
			&org_kde_kwin_server_decoration_manager_interface, 1);
		org_kde_kwin_server_decoration_manager_add_listener(kde, &kde_manager_listener, NULL);
	} else if (!strcmp(what, xdg_toplevel_tag_manager_v1_interface.name)) {
		tags = wl_registry_bind(registry, number, &xdg_toplevel_tag_manager_v1_interface, 1);
	} else if (!strcmp(what, qoo_hands_manager_v1_interface.name)) {
		hands = number;
		if (viewer) {
			hands_ask(registry, 1);
		}
	} else if (!strcmp(what, qoo_handoff_manager_v1_interface.name)) {
		handoffs = wl_registry_bind(registry, number, &qoo_handoff_manager_v1_interface, 1);
		qoo_handoff_manager_v1_add_listener(handoffs, &handoffs_listener, NULL);
	} else if (!strcmp(what, zwlr_layer_shell_v1_interface.name)) {
		layers = wl_registry_bind(registry, number, &zwlr_layer_shell_v1_interface, 4);
	} else if (!strcmp(what, zwp_idle_inhibit_manager_v1_interface.name)) {
		idle = wl_registry_bind(registry, number, &zwp_idle_inhibit_manager_v1_interface, 1);
	} else if (!strcmp(what, ext_idle_notifier_v1_interface.name)) {
		idling = wl_registry_bind(registry, number, &ext_idle_notifier_v1_interface, 1);
	} else if (!strcmp(what, zxdg_exporter_v2_interface.name)) {
		exporter = wl_registry_bind(registry, number, &zxdg_exporter_v2_interface, 1);
	} else if (!strcmp(what, zxdg_importer_v2_interface.name)) {
		importer = wl_registry_bind(registry, number, &zxdg_importer_v2_interface, 1);
	} else if (!strcmp(what, wp_presentation_interface.name)) {
		presentation = wl_registry_bind(registry, number, &wp_presentation_interface, 1);
	} else if (!strcmp(what, zwp_primary_selection_device_manager_v1_interface.name)) {
		manager = wl_registry_bind(registry, number,
			&zwp_primary_selection_device_manager_v1_interface, 1);
	} else if (!strcmp(what, wl_data_device_manager_interface.name)) {
		clipboards = wl_registry_bind(registry, number, &wl_data_device_manager_interface, 3);
	}
}
static void registry_gone(void *data, struct wl_registry *registry, uint32_t number) {
}
static const struct wl_registry_listener registry_listener = {
	registry_global, registry_gone,
};

#ifdef HAVE_SDBUS
/* One outstanding notification. With no window named, let the test decide
 * when and where to use the token, if at all. */
#define NOTICES "org.freedesktop.Notifications"
#define NOTICE_PATH "/org/freedesktop/Notifications"
static sd_bus *bus;
static uint32_t notice_id;
static char open_name[64], open_token[256];

static int notice_signal(sd_bus_message *m, void *data, sd_bus_error *error) {
	uint32_t id;
	const char *member = sd_bus_message_get_member(m), *value;
	if (sd_bus_message_read(m, "u", &id) <= 0 || id != notice_id) return 0;
	if (!strcmp(member, "NotificationClosed")) {
		say("%s %u", member, id);
	} else if (sd_bus_message_read(m, "s", &value) > 0) {
		say("%s %u %s", member, id, value);
		if (!strcmp(member, "ActivationToken")) {
			snprintf(open_token, sizeof(open_token), "%s", value);
		} else if (!strcmp(member, "ActionInvoked") && !strcmp(value, "default")) {
			struct surface *window = by_name(open_name);
			if (*open_token && window) xdg_activation_v1_activate(activation, open_token, window->wl);
		}
	}
	return 0;
}

static void notice(const char *name) {
	sd_bus_message *reply = NULL;
	snprintf(open_name, sizeof(open_name), "%s", name);
	*open_token = '\0';
	if (!bus && (sd_bus_open_user(&bus) < 0 ||
			sd_bus_match_signal(bus, NULL, NOTICES, NOTICE_PATH, NOTICES, NULL, notice_signal, NULL) < 0)) {
		say("cannot listen");
		return;
	}
	if (sd_bus_call_method(bus, NOTICES, NOTICE_PATH, NOTICES, "Notify", NULL, &reply,
			"susssasa{sv}i", app_id, 0U, "", "Mail", "", 2, "default", "Open", 0, 0) >= 0 &&
			sd_bus_message_read(reply, "u", &notice_id) > 0) {
		say("sent %u", notice_id);
	}
	sd_bus_message_unref(reply);
}
#endif

/* ---- being told ----------------------------------------------------------- */

static void obey(struct wl_display *display, char *line) {
	char *word[8] = {"", "", "", "", "", "", "", ""};
	int count = 0;
	for (char *at = strtok(line, " "); at && count < 8; at = strtok(NULL, " ")) {
		word[count++] = at;
	}
	/* The FIFO can be ready before the Wayland socket. Dispatch the latest
	 * input serial for a popup grab, or the clipboard offer for a paste. */
	if (!strcmp(word[0], "menu") || !strcmp(word[0], "paste") || !strcmp(word[0], "take") ||
			!strcmp(word[0], "save")) {
		wl_display_roundtrip(display);
	}
	struct surface *it = by_name(word[1]);
	if (!strcmp(word[0], "new")) {
		int first = count;
		while (first > 2 && strchr(word[first - 1], '=')) first--;
		window_new(word[1], first > 2 ? word[2] : "", first > 3 ? word[3] : "",
			word + first, count - first);
#ifdef HAVE_SDBUS
	} else if (!strcmp(word[0], "notice")) {
		notice(word[1]);
	} else if (!strcmp(word[0], "leave-bus")) {
		bus = sd_bus_flush_close_unref(bus);
#endif
	} else if (!strcmp(word[0], "env")) {
		const char *value = getenv(word[1]);
		say("env %s %s", word[1], value ? value : "");
	} else if (!strcmp(word[0], "name") && exporter) {
		zxdg_exported_v2_add_listener(zxdg_exporter_v2_export_toplevel(exporter, it->wl),
			&named_listener, it);
	} else if (!strcmp(word[0], "of") && importer) {
		belongs_to(it, word[2]);
	} else if (!strcmp(word[0], "timed") && presentation) {
		wp_presentation_feedback_add_listener(wp_presentation_feedback(presentation, it->wl),
			&timed_listener, it);
		it->color = color_of(word[2]);
		draw(it);
	} else if (!strcmp(word[0], "quiet") && idling) {
		ext_idle_notification_v1_add_listener(ext_idle_notifier_v1_get_idle_notification(idling,
			(uint32_t)atoi(word[1]), seat), &quiet_listener, NULL);
	} else if (!strcmp(word[0], "tell")) { // (qoo itself, through its control socket)
		struct sockaddr_un at = {.sun_family = AF_UNIX};
		char said[600], back[600];
		const char *path = getenv("QOO_SOCKET");
		snprintf(at.sun_path, sizeof(at.sun_path), "%s", path ? path : "");
		int length = snprintf(said, sizeof(said), "notify %s %s\n", word[1], word[2]);
		int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
		if (fd >= 0 && !connect(fd, (struct sockaddr *)&at, sizeof(at)) &&
				write(fd, said, (size_t)length) == length && read(fd, back, sizeof(back) - 1) > 0) {
			say("told");
		}
		if (fd >= 0) close(fd);
	} else if (!strcmp(word[0], "pings")) {
		hold_ping = !strcmp(word[1], "off");
		if (!hold_ping && pending_ping) {
			xdg_wm_base_pong(shell, pending_ping);
			pending_ping = 0;
		}
	} else if (!strcmp(word[0], "keys")) {
		say_keys = true;
	} else if (!strcmp(word[0], "hands") && hands) {
		hands_ask(wl_display_get_registry(display), (uint32_t)atoi(word[2]));
	} else if (!strcmp(word[0], "handoffs")) {
		if (!handoffs) say("handoffs none");
	} else if (!strcmp(word[0], "number") && handoffs) {
		if (*word[2]) {
			qoo_handoff_manager_v1_show_number(handoffs, word[2]);
		} else {
			qoo_handoff_manager_v1_hide_number(handoffs);
		}
	} else if (!strcmp(word[0], "leave-it") && handoffs) {
		qoo_handoff_manager_v1_destroy(handoffs);
		handoffs = NULL;
	} else if (!strcmp(word[0], "panel") && layers) {
		panel_new(word[1], word[2]);
	} else if (!strcmp(word[0], "part") && parts && by_name(word[2])) {
		struct surface *part = surface_new(word[1], atoi(word[5]), atoi(word[6]));
		part->parent = by_name(word[2]);
		part->x = atoi(word[3]);
		part->y = atoi(word[4]);
		part->color = color_of(word[7]);
		part_show(part);
	} else if (!strcmp(word[0], "menu") && by_name(word[2])) {
		menu_new(word[1], by_name(word[2]), word + 3, count - 3);
	} else if (!it) {
		say("cannot %s", word[0]);
		return;
	} else if (!strcmp(word[0], "handoff") && handoffs && by_name(word[2])) {
		it->handoff = qoo_handoff_manager_v1_get_handoff(handoffs, it->wl, by_name(word[2])->wl);
		qoo_handoff_v1_add_listener(it->handoff, &handoff_listener, it);
	} else if (!strcmp(word[0], "state") && it->handoff) {
		qoo_handoff_v1_set_state(it->handoff, (uint32_t)atoi(word[2]));
	} else if (!strcmp(word[0], "menu-to") && it->popup) {
		xdg_popup_reposition(it->popup, comes_out(atoi(word[3]), atoi(word[4]),
			atoi(word[5]), atoi(word[6])), (uint32_t)atoi(word[2]));
	} else if (!strcmp(word[0], "tag") && tags && it->toplevel) {
		xdg_toplevel_tag_manager_v1_set_toplevel_tag(tags, it->toplevel, word[2]);
	} else if (!strcmp(word[0], "modal") && dialogs && it->toplevel) {
		if (!it->dialog) {
			it->dialog = xdg_wm_dialog_v1_get_xdg_dialog(dialogs, it->toplevel);
		}
		(*word[2] ? xdg_dialog_v1_unset_modal : xdg_dialog_v1_set_modal)(it->dialog);
	} else if (!strcmp(word[0], "activate")) {
		xdg_activation_v1_activate(activation, word[2], it->wl);
	} else if (!strcmp(word[0], "next")) {
		snprintf(!strcmp(word[2], "key") ? it->opens_by_key : it->opens_by_click,
			sizeof(it->opens_by_key), "%s", word[3]);
	} else if (!strcmp(word[0], "child")) {
		struct surface *of = by_name(word[2]);
		xdg_toplevel_set_parent(it->toplevel, of ? of->toplevel : NULL);
	} else if (!strcmp(word[0], "geometry") && it->toplevel) {
		xdg_surface_set_window_geometry(it->xdg, atoi(word[2]), atoi(word[3]),
			atoi(word[4]), atoi(word[5]));
		wl_surface_commit(it->wl);
	} else if (!strcmp(word[0], "decorate") && (it->bar || it->kde)) {
		bar_wanted(it, !strcmp(word[2], "own"));
	} else if (!strcmp(word[0], "window-menu") && it->toplevel) {
		wl_display_roundtrip(display); // (the press may not be here yet)
		xdg_toplevel_show_window_menu(it->toplevel, seat, last_serial, at_x, at_y);
	} else if (!strcmp(word[0], "size")) { // (by itself, and at once)
		it->width = atoi(word[2]);
		it->height = atoi(word[3]);
		draw(it);
	} else if (!strcmp(word[0], "cover-bar") && it->layer) {
		zwlr_layer_surface_v1_set_exclusive_zone(it->layer, -1);
		zwlr_layer_surface_v1_set_anchor(it->layer,
			ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP | ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT);
		wl_surface_commit(it->wl);
	} else if (!strcmp(word[0], "through")) {
		struct wl_region *none = wl_compositor_create_region(compositor);
		wl_surface_set_input_region(it->wl, none);
		wl_region_destroy(none);
		wl_surface_commit(it->wl);
	} else if (!strcmp(word[0], "edge") && it->layer) {
		zwlr_layer_surface_v1_set_anchor(it->layer, !strcmp(word[2], "top") ?
			ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP : ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM);
		wl_surface_commit(it->wl);
	} else if (!strcmp(word[0], "call")) {
		for (char *at = word[2]; (at = strchr(at, '_')); ) {
			*at = ' ';
		}
		xdg_toplevel_set_title(it->toplevel, word[2]);
	} else if (!strcmp(word[0], "hide-pointer") && it == pointed && mouse) {
		wl_pointer_set_cursor(mouse, entered, NULL, 0, 0);
	} else if (!strcmp(word[0], "hide")) {
		wl_surface_attach(it->wl, NULL, 0, 0);
		wl_surface_commit(it->wl);
		it->hiding = true;
		wl_display_roundtrip(display);
		it->hiding = false;
	} else if (!strcmp(word[0], "shut") && it->popup) {
		xdg_popup_destroy(it->popup);
		wl_display_roundtrip(display); // (who has left it is said by its name)
		xdg_surface_destroy(it->xdg);
		surface_drop(it);
		it->popup = NULL;
		it->xdg = NULL;
		it->name[0] = '\0';
	} else if (!strcmp(word[0], "drop") && it) {
		surface_end(it);
		wl_display_roundtrip(display);
	} else if (!strcmp(word[0], "show")) {
		xdg_toplevel_set_title(it->toplevel, it->name);
		xdg_toplevel_set_app_id(it->toplevel, app_id);
		wl_surface_commit(it->wl);
	} else if (!strcmp(word[0], "dots")) { // (one after the other, waiting for nothing)
		for (int from = atoi(word[2]), i = from; i < from + atoi(word[3]); i++) {
			paint(it, 1, i, XRGB);
		}
	} else if (!strcmp(word[0], "spot") && it->nspot < 128) {
		it->spot[it->nspot++] = (struct spot){atoi(word[2]), atoi(word[3]), atoi(word[4]),
			atoi(word[5]), color_of(word[6])};
		if (!strcmp(word[7], "frame")) {
			it->frames = 1;
			request_frame(it);
		}
		paint(it, 1, !strcmp(word[7], "whole") ? 0 : -1, XRGB);
	} else if (!strcmp(word[0], "plain")) {
		it->nspot = 0;
		draw(it);
	} else if (!strcmp(word[0], "torn")) {
		torn = true;
		draw(it);
		torn = false;
	} else if (!strcmp(word[0], "swap") && it->sub) {
		part_drop(it);
		it->color = color_of(word[2]);
		part_show(it);
	} else if (!strcmp(word[0], "gone") && it->sub) {
		part_drop(it);
	} else if (!strcmp(word[0], "sharp")) {
		paint(it, 2, 0, XRGB);
	} else if (!strcmp(word[0], "viewport") && viewporter && !it->viewport) {
		it->viewport = wp_viewporter_get_viewport(viewporter, it->wl);
		wp_viewport_set_destination(it->viewport, it->width, it->height);
	} else if (!strcmp(word[0], "opaque")) {
		paint(it, 1, 0, !strcmp(word[2], "oversized") ? OVERSIZED :
			!strcmp(word[2], "partial") ? PARTIAL : OPAQUE);
	} else if (!strcmp(word[0], "round")) {
		it->round = atoi(word[2]);
		paint(it, 1, 0, ROUND);
	} else if (!strcmp(word[0], "clear")) {
		paint(it, 1, 0, !strcmp(word[2], "empty") ? EMPTY : CLEAR);
	} else if (!strcmp(word[0], "frames")) {
		it->color = color_of(word[2]);
		it->frames = atoi(word[3]);
		it->idle = !strcmp(word[4], "idle");
		it->paced = !strcmp(word[4], "paced");
		it->final_color = !strcmp(word[4], "then") ? color_of(word[5]) : 0;
		next_frame(it);
	} else if (!strcmp(word[0], "full")) {
		xdg_toplevel_set_fullscreen(it->toplevel, NULL);
	} else if (!strcmp(word[0], "drops")) {
		refuse_drop = !strcmp(word[2], "refuse");
		twice_drop = !strcmp(word[2], "twice");
		read_drop = twice_drop || !strcmp(word[2], "read");
		keep_drop = !strcmp(word[2], "keep");
	} else if (!strcmp(word[0], "finish") && carried) { // what it kept
		wl_data_offer_finish(carried);
		wl_data_offer_destroy(carried);
		carried = NULL;
	} else if (!strcmp(word[0], "icon")) {
		it->icon = color_of(word[2]);
	} else if (!strcmp(word[0], "no-icon") && it->wl) {
		surface_drop(it);
	} else if (!strcmp(word[0], "carry-now") && clipboards) {
		carry(it, last_serial);
	} else if (!strcmp(word[0], "carry") && clipboards) {
		it->carried = true;
	} else if (!strcmp(word[0], "awake") && idle) { // (as a film does)
		zwp_idle_inhibit_manager_v1_create_inhibitor(idle, it->wl);
		wl_surface_commit(it->wl);
	} else if (!strcmp(word[0], "notify")) {
		pid_t child = fork();
		if (!child) {
			execlp("notify-send", "notify-send", "-t", "0", word[2], (char *)NULL);
			_exit(127);
		}
		if (child > 0) waitpid(child, NULL, 0);
	} else if (!strcmp(word[0], "copy") && clipboard) {
		wl_display_roundtrip(display); // include the latest key or button
		copy(word[2], word[3], word[4], last_serial);
	} else if (!strcmp(word[0], "select") && primary) {
		wl_display_roundtrip(display); // (as below: the click may not be here yet)
		select_text(last_serial, word[2]);
	} else if (!strcmp(word[0], "selected") && primary) {
		select_text(remembered, word[2]);
	} else if (!strcmp(word[0], "remember")) {
		wl_display_roundtrip(display); // (what was done before this may not be here yet)
		remembered = last_serial;
	} else if (!strcmp(word[0], "later") && clipboard) {
		if (*word[2]) {
			copy(word[2], "", "", remembered);
		} else {
			wl_data_device_set_selection(clipboard, NULL, remembered);
			mine = NULL;
		}
	} else if (!strcmp(word[0], "withdraw") && offering) {
		wl_data_source_destroy(offering); // still holding the write end
		offering = mine = NULL;
	} else if (!strcmp(word[0], "take")) {
		take(display);
	} else if (!strcmp(word[0], "waiting")) {
		for (int i = 0; i < ntaken; i++) {
			struct pollfd fd = {taken[i], 0, 0};
			poll(&fd, 1, 0);
			say("pipe %d %s", i + 1, fd.revents & POLLHUP ? "closed" : "open");
		}
	} else if (!strcmp(word[0], "drink") && atoi(word[2]) > 0 && atoi(word[2]) <= ntaken) {
		static char some[65536]; // (one piece, or all of it)
		size_t all = 0;
		ssize_t n;
		do {
			n = read(taken[atoi(word[2]) - 1], some, 4096);
			all += n > 0 ? (size_t)n : 0;
		} while (n > 0 && word[3] && !strcmp(word[3], "all"));
		say("drank %zu", all);
	} else if (!strcmp(word[0], "slowly")) {
		slowly = true;
	} else if (!strcmp(word[0], "quickly")) {
		slowly = false;
	} else if (!strcmp(word[0], "rest") && held >= 0) {
		if (write(held, word[2], strlen(word[2])) < 0) {
			say("nobody reads");
		}
		close(held);
		held = -1;
	} else if (!strcmp(word[0], "paste") && clipboard) {
		paste(display, word[2]);
	} else if (!strcmp(word[0], "save") && clipboard) {
		save(display, word[2], word[3]);
	} else {
		say("cannot %s", word[0]);
		return;
	}
	/* Another client may paste or click the resized panel as soon as
	 * this is acknowledged. Wait until qoo has received the change. */
	if (!strcmp(word[0], "select") || !strcmp(word[0], "later") || !strcmp(word[0], "activate") ||
			(!strcmp(word[0], "size") && it->layer)) {
		wl_display_roundtrip(display);
	}
	say("did %s", word[0]);
}

int main(int argc, char **argv) {
	signal(SIGPIPE, SIG_IGN); // (whoever pastes may be gone)
	out = argc > 2 ? fopen(argv[2], "a") : NULL;
	struct wl_display *display = out ? wl_display_connect(NULL) : NULL;
	if (!display) {
		return 1;
	}
	app_id = argc > 3 ? argv[3] : app_id;
	viewer = argc > 4 && !strcmp(argv[4], "hands");
	if (argc > 4 && !strcmp(argv[4], "leaves")) { // (it goes, and a child of it goes on)
		if (fork() != 0) {
			_exit(0);
		}
		say("pid %d", (int)getpid());
	}
	wl_registry_add_listener(wl_display_get_registry(display), &registry_listener, NULL);
	wl_display_roundtrip(display);
	wl_display_roundtrip(display);
	connection = display;
	if (clipboards && seat) {
		clipboard = wl_data_device_manager_get_data_device(clipboards, seat);
		wl_data_device_add_listener(clipboard, &clipboard_listener, NULL);
	}
	if (manager && seat) {
		primary = zwp_primary_selection_device_manager_v1_get_device(manager, seat);
		zwp_primary_selection_device_v1_add_listener(primary, &primary_listener, NULL);
	}
	mkfifo(argv[1], 0600);
	int fifo = open(argv[1], O_RDWR | O_NONBLOCK | O_CLOEXEC);
	if (fifo < 0 || !compositor || !shm || !shell || !seat || !activation) {
		return 1;
	}
	say("ready");
	char line[1024];
	size_t length = 0;
	struct pollfd fds[] = {{wl_display_get_fd(display), POLLIN, 0}, {fifo, POLLIN, 0}, {-1, POLLIN, 0}};
	while (wl_display_flush(display) >= 0 && poll(fds, 3, -1) >= 0) {
		if (fds[0].revents && wl_display_dispatch(display) < 0) {
			break;
		}
		char character;
		while ((fds[1].revents & POLLIN) && read(fifo, &character, 1) == 1) {
			if (character != '\n' && length < sizeof(line) - 1) {
				line[length++] = character;
				continue;
			}
			line[length] = '\0';
			length = 0;
			obey(display, line);
		}
#ifdef HAVE_SDBUS
		if (bus) {
			while (sd_bus_process(bus, NULL) > 0) {}
		}
		fds[2].fd = bus ? sd_bus_get_fd(bus) : -1;
#endif
	}
	say("gone");
	return 0;
}
