/*
 * A desktop as somebody else sees it.
 *
 * What a screen shows is for whoever sits at it. An audience is one more
 * picture of a desktop, made for somebody who may not see all of it. Each
 * window on it is one of three things to them: shown; a box, which says that
 * there is something and where, and nothing about what; or hidden, which it
 * is until somebody says otherwise. They look at it from where they like,
 * near by or far off, whatever the people at the screen are looking at.
 *
 * The picture is a scene of its own, and everything in it was put there on
 * purpose: copies of what is in the windows that are shown (anim.c), a plain
 * frame round each, boxes, and the background. The panel, notifications,
 * pointers and anything that is yet to be thought of are not in it because
 * nobody put them there, and not because somebody remembered to take them
 * out. (A frame on the screen has the colours of whoever is in that window:
 * they would see somebody turn to one that is hidden.) The menus of a window
 * go with it. A dialog is a window like any other: hidden, until shown.
 *
 * An audience only looks. It knows windows by numbers of its own, counted
 * from the ones it was let see, so that there are no gaps to wonder about.
 *
 * To watch it live there is a door for each audience: a socket of its own. A
 * program that comes in there (a VNC server, say) finds one screen, theirs,
 * and the means to picture it. No seat, no other screen, no list of windows:
 * qoo does not let on that there is anything else. When the audience ends,
 * whoever came in there is shown out. No other audience ever gets its number
 * or its door, so what was meant for one cannot end up with the next. A strict
 * one shows them out each time they are to see less, too: what they had been
 * sent and not yet read is not worth much then. It goes on, with all that was
 * said of it, behind another door.
 *
 * What it does not do: keep a program that runs in the session from looking
 * for itself. Any of those can picture the screens.
 */
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "shell.h"

#define LOOK_MS 100      // how often to see whether anything has changed
#define ZOOM_LEAST 0.05
#define ZOOM_MOST 2.0
#define FIT_MARGIN 48

enum sight { SIGHT_HIDDEN, SIGHT_BOX, SIGHT_SHOWN };
static const char *const sight_names[] = {"hidden", "box", "shown", NULL};

struct right { // what was said about one window
	uint32_t id;
	enum sight sight;
};

struct item { // what there is of one window in the picture
	uint32_t id, handle;
	enum sight sight;
	struct wlr_box frame; // on the desktop
	int border, bar;      // how much of that is the frame's
	struct wlr_scene_tree *tree;
	struct wlr_scene_rect *edge[4];
	struct wlr_scene_rect *face; // of a box; or what the title is on
	struct qoo_piece title;
	uint64_t title_sum;
	struct qoo_mirror *mirror; // what is in it
	uint64_t sum;
};

struct watcher { // a program that came in by their door
	struct wl_list link;
	struct qoo_audience *audience;
	struct wl_client *client;
	struct wl_listener destroy;
};

struct qoo_audience {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	char name[64];
	struct qoo_output *output; // whose desktop it is; NULL: that has gone
	int desktop;
	int width, height;

	uint32_t revision; // goes up when they are to see less than before
	enum sight others; // the windows nothing was said about
	struct right *right;
	int nright;
	struct { uint32_t id, handle; } *known;
	int nknown;

	/* Where it is looked at from: the place in the middle, and how big. */
	double x, y, zoom;

	struct wlr_output *wlr_output; // displayed by nothing
	struct wlr_scene *scene;
	struct wlr_scene_output *scene_output;
	struct wlr_scene_buffer *wallpaper;
	struct wlr_scene_tree *windows;
	struct item *item; // from the back to the front
	int nitem;
	struct wlr_buffer *shown;
	bool dirty, behind; // (behind: the last picture could not be made)
	struct wl_event_source *timer;
	struct wl_listener frame, commit;

	void *keeper; // the connection it ends with, if it was made to
	bool strict;  // whoever watches is shown out when they are to see less
	char *door; // the path of the socket
	int door_fd;
	struct wl_event_source *door_source;
	struct wl_list watchers;
};

static double within(double v, double low, double high) {
	return v < low ? low : v > high ? high : v;
}

struct qoo_audience *qoo_audience_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->id == id) {
			return audience;
		}
	}
	return NULL;
}

/* Is what they saw then still theirs to see? */
bool qoo_audience_current(struct qoo_server *server, uint32_t id, uint32_t revision) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	return audience && audience->revision == revision && !server->locked;
}

uint32_t qoo_audience_revision(struct qoo_audience *audience) {
	return audience->revision;
}

/* ---- what they may see ---------------------------------------------------- */

static enum sight sight_of(struct qoo_audience *audience, uint32_t window) {
	for (int i = 0; i < audience->nright; i++) {
		if (audience->right[i].id == window) {
			return audience->right[i].sight;
		}
	}
	return audience->others;
}

/* Is there anything of this window on that desktop, for them? */
static bool sees(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	return audience->output && toplevel->mapped && !toplevel->minimized &&
		toplevel->output == audience->output &&
		(toplevel->desktop == audience->desktop || toplevel->sticky) &&
		sight_of(audience, toplevel->id) != SIGHT_HIDDEN;
}

static uint32_t handle_of(struct qoo_audience *audience, uint32_t window) {
	for (int i = 0; i < audience->nknown; i++) {
		if (audience->known[i].id == window) {
			return audience->known[i].handle;
		}
	}
	audience->known = realloc(audience->known,
		(size_t)(audience->nknown + 1) * sizeof(*audience->known));
	int n = audience->nknown++;
	audience->known[n].id = window;
	audience->known[n].handle = (uint32_t)n + 1;
	return (uint32_t)n + 1;
}

/* ---- the picture ---------------------------------------------------------- */

static void item_clear(struct item *item) {
	qoo_mirror_destroy(item->mirror);
	if (item->tree) {
		wlr_scene_node_destroy(&item->tree->node); // (and all that is in it)
	}
	*item = (struct item){0};
}

static void items_clear(struct qoo_audience *audience) {
	for (int i = 0; i < audience->nitem; i++) {
		item_clear(&audience->item[i]);
	}
	free(audience->item);
	audience->item = NULL;
	audience->nitem = 0;
}

/* From a window's place now to its place on the desktop, which stays the same
 * while the people at the screen move their view of it. */
static void place_of(struct qoo_audience *audience, struct qoo_toplevel *toplevel,
		struct wlr_box *frame) {
	double gone_x = 0, gone_y = 0;
	qoo_toplevel_frame_box(toplevel, frame);
	if (qoo_toplevel_on_plane(toplevel)) {
		qoo_plane_gone(audience->output, audience->desktop, &gone_x, &gone_y);
	}
	frame->x += (int)gone_x - audience->output->box.x;
	frame->y += (int)gone_y - audience->output->box.y;
}

static void corner_of(struct qoo_audience *audience, const struct item *item,
		double *x, double *y) {
	*x = audience->width / 2.0 + (item->frame.x - audience->x) * audience->zoom;
	*y = audience->height / 2.0 + (item->frame.y - audience->y) * audience->zoom;
}

/* Where in the picture it is. (What they are told goes by this as well.) */
static struct wlr_box spot_of(struct qoo_audience *audience, const struct item *item) {
	double x, y;
	corner_of(audience, item, &x, &y);
	int l = (int)round(x), t = (int)round(y);
	int w = (int)round(x + item->frame.width * audience->zoom) - l;
	int h = (int)round(y + item->frame.height * audience->zoom) - t;
	return (struct wlr_box){l, t, w < 4 ? 4 : w, h < 4 ? 4 : h};
}

static void rect_place(struct wlr_scene_rect *rect, int x, int y, int w, int h) {
	wlr_scene_node_set_position(&rect->node, x, y);
	wlr_scene_rect_set_size(rect, w > 0 ? w : 0, h > 0 ? h : 0);
}

static void item_place(struct qoo_audience *audience, struct item *item) {
	double zoom = audience->zoom, x, y;
	struct wlr_box spot = spot_of(audience, item);
	corner_of(audience, item, &x, &y);
	int b = (int)round(item->border * zoom);
	b = item->border > 0 && b < 1 ? 1 : b;
	rect_place(item->edge[0], spot.x, spot.y, spot.width, b);
	rect_place(item->edge[1], spot.x, spot.y + spot.height - b, spot.width, b);
	rect_place(item->edge[2], spot.x, spot.y + b, b, spot.height - 2 * b);
	rect_place(item->edge[3], spot.x + spot.width - b, spot.y + b, b,
		spot.height - 2 * b);
	int face = item->mirror ?
		(int)round(y + (item->border + item->bar) * zoom) - spot.y - b :
		spot.height - 2 * b;
	rect_place(item->face, spot.x + b, spot.y + b, spot.width - 2 * b,
		item->mirror && item->bar == 0 ? 0 : face);
	if (item->mirror) {
		struct wlr_box all = {0, 0, audience->width, audience->height};
		/* (An app that draws its own title bar has none of ours: nowhere.) */
		qoo_piece_place(&item->title, x + (item->border + 8) * zoom,
			y + (item->border + (item->bar - item->title.h) / 2) * zoom, zoom,
			item->bar > 0 ? 1 : 0, &all);
		qoo_mirror_place(item->mirror, x + item->border * zoom,
			y + (item->border + item->bar) * zoom, zoom, zoom, 1, &all);
	}
}

/* What the title of a shown window looks like goes by this. */
static uint64_t title_sum(struct qoo_toplevel *toplevel) {
	uint64_t sum = 0xcbf29ce484222325u ^ (uint32_t)toplevel->content_w;
	for (const char *c = qoo_toplevel_title(toplevel); *c; c++) {
		sum = (sum ^ (unsigned char)*c) * 0x100000001b3u;
	}
	return sum;
}

/* Make what there is of a window, or as much of it as is out of date. True
 * if it is new. */
static bool item_make(struct qoo_audience *audience, struct item *item,
		struct qoo_toplevel *toplevel) {
	/* (The same for every window, whoever is in it, and whatever.) */
	static const float edge[4] = {0.42f, 0.45f, 0.52f, 1};
	static const float face[4] = {0.20f, 0.22f, 0.27f, 1};
	static const float name[4] = {0.92f, 0.93f, 0.95f, 1};
	bool made = !item->tree;
	if (made) {
		item->tree = wlr_scene_tree_create(audience->windows);
		item->face = wlr_scene_rect_create(item->tree, 0, 0, face);
		for (int i = 0; i < 4; i++) {
			item->edge[i] = wlr_scene_rect_create(item->tree, 0, 0, edge);
		}
	}
	item->border = item->sight == SIGHT_SHOWN ? toplevel->border_w : 1;
	item->bar = item->sight == SIGHT_SHOWN ? toplevel->title_h : 0;
	if (item->sight != SIGHT_SHOWN) {
		return made;
	}
	uint64_t sum = title_sum(toplevel);
	if (made || sum != item->title_sum) {
		item->title_sum = sum;
		int room = toplevel->content_w - 16;
		qoo_piece_set(&item->title, item->tree, room < 24 ? NULL :
			qoo_draw_text(qoo_toplevel_title(toplevel), "Sans 10", name, NULL,
				room, 0, 0));
	}
	sum = qoo_mirror_sum(&toplevel->surface_tree->node, 0);
	if (made || sum != item->sum) {
		item->sum = sum;
		qoo_mirror_destroy(item->mirror);
		item->mirror = qoo_mirror_create(item->tree, &toplevel->surface_tree->node);
	}
	return made;
}

/* Make the picture what it should be, as things are. */
static void refresh(struct qoo_audience *audience) {
	struct qoo_server *server = audience->server;
	audience->dirty = false;
	bool dark = server->locked || !audience->output;
	wlr_scene_node_set_enabled(&audience->wallpaper->node, !dark);
	if (dark) {
		items_clear(audience);
		return;
	}
	struct item *old = audience->item;
	int nold = audience->nitem, last = -1;
	audience->item = calloc((size_t)wl_list_length(&server->toplevels) + 1,
		sizeof(*audience->item));
	audience->nitem = 0;
	bool again = false; // the order from here on is another one
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		if (!sees(audience, toplevel)) {
			continue;
		}
		struct item *item = &audience->item[audience->nitem++];
		enum sight sight = sight_of(audience, toplevel->id);
		int k = 0;
		while (k < nold && (old[k].id != toplevel->id || old[k].sight != sight)) {
			k++;
		}
		if (k < nold) {
			*item = old[k];
			old[k] = (struct item){0};
			again = again || k < last;
			last = k;
		}
		item->id = toplevel->id;
		item->sight = sight;
		place_of(audience, toplevel, &item->frame);
		again = item_make(audience, item, toplevel) || again;
		if (sight == SIGHT_SHOWN) {
			item->handle = handle_of(audience, item->id);
		}
		if (again) {
			wlr_scene_node_raise_to_top(&item->tree->node);
		}
		item_place(audience, item);
	}
	for (int k = 0; k < nold; k++) {
		item_clear(&old[k]);
	}
	free(old);
}

/* The apps that are seen here and on no screen can go on to their next
 * picture. (The others are told by the screen they are on.) */
static void frame_done(struct wlr_scene_node *node, bool on_screen,
		struct timespec *now) {
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_node *child;
		wl_list_for_each(child, &wlr_scene_tree_from_node(node)->children, link) {
			if (child->enabled) {
				frame_done(child, on_screen, now);
			}
		}
	} else if (node->type == WLR_SCENE_NODE_BUFFER) {
		struct wlr_scene_buffer *buffer = wlr_scene_buffer_from_node(node);
		struct wlr_scene_surface *surface = wlr_scene_surface_try_from_buffer(buffer);
		if (surface && !(on_screen && buffer->primary_output)) {
			wlr_surface_send_frame_done(surface->surface, now);
		}
	}
}

/* The picture as things are, now, and not when the next one is due. */
static bool present(struct qoo_audience *audience) {
	refresh(audience);
	audience->behind = !wlr_scene_output_commit(audience->scene_output, NULL);
	return !audience->behind && audience->shown;
}

static void audience_frame(struct wl_listener *listener, void *data) {
	struct qoo_audience *audience = wl_container_of(listener, audience, frame);
	if (audience->dirty) {
		refresh(audience);
	}
	audience->behind = !wlr_scene_output_commit(audience->scene_output, NULL);
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	for (int i = 0; i < audience->nitem; i++) {
		struct qoo_toplevel *toplevel = audience->item[i].mirror ?
			qoo_toplevel_by_id(audience->server, audience->item[i].id) : NULL;
		if (toplevel) {
			/* (Switched off, it still names the screen it was last on.) */
			int x, y;
			frame_done(&toplevel->tree->node,
				wlr_scene_node_coords(&toplevel->tree->node, &x, &y), &now);
		}
	}
}

static void audience_commit(struct wl_listener *listener, void *data) {
	struct qoo_audience *audience = wl_container_of(listener, audience, commit);
	const struct wlr_output_event_commit *event = data;
	if (!(event->state->committed & WLR_OUTPUT_STATE_BUFFER)) {
		return;
	}
	if (audience->shown) {
		wlr_buffer_unlock(audience->shown);
	}
	audience->shown = event->state->buffer ?
		wlr_buffer_lock(event->state->buffer) : NULL;
}

/* Whoever sits at the screen can tell from a window's title who else is
 * shown it. */
static void tell_owner(struct qoo_server *server) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		char names[sizeof(toplevel->seen_by)] = "";
		size_t n = 0;
		struct qoo_audience *audience;
		wl_list_for_each(audience, &server->audiences, link) {
			if (n < sizeof(names) && sees(audience, toplevel) &&
					sight_of(audience, toplevel->id) == SIGHT_SHOWN) {
				n += (size_t)snprintf(names + n, sizeof(names) - n, "%s%s",
					n > 0 ? ", " : "", audience->name[0] ? audience->name : "somebody");
			}
		}
		if (strcmp(names, toplevel->seen_by)) {
			memcpy(toplevel->seen_by, names, sizeof(names));
			qoo_toplevel_refresh_focus(toplevel);
		}
	}
}

static bool door_make(struct qoo_audience *audience);

static int audience_look(void *data) {
	struct qoo_audience *audience = data;
	refresh(audience); // (if it is another picture now, a frame follows)
	tell_owner(audience->server);
	if (!audience->door) {
		if (present(audience)) { // (shown out, and nothing to be let in to till now)
			door_make(audience);
		}
	} else if (audience->behind) {
		wlr_output_schedule_frame(audience->wlr_output);
	}
	wl_event_source_timer_update(audience->timer, LOOK_MS);
	return 0;
}

/* Something is not where it was, or came, or went: look at once. */
void qoo_audience_touch(struct qoo_server *server) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		if (!audience->dirty) {
			audience->dirty = true;
			wl_event_source_timer_update(audience->timer, 1);
		}
	}
}

/* An app has drawn. Those who see that window have a new picture due, and
 * nobody else hears of it. */
void qoo_audience_drawn(struct qoo_server *server, struct wlr_surface *surface) {
	if (wl_list_empty(&server->audiences)) {
		return;
	}
	struct wlr_surface *root = wlr_surface_get_root_surface(surface);
	struct wlr_xdg_popup *popup;
	while ((popup = wlr_xdg_popup_try_from_wlr_surface(root)) && popup->parent) {
		root = wlr_surface_get_root_surface(popup->parent); // (a menu of it)
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->xdg_toplevel->base->surface != root) {
			continue;
		}
		struct qoo_audience *audience;
		wl_list_for_each(audience, &server->audiences, link) {
			if (sees(audience, toplevel) &&
					sight_of(audience, toplevel->id) == SIGHT_SHOWN) {
				audience->dirty = true;
				wlr_output_schedule_frame(audience->wlr_output);
			}
		}
		return;
	}
}

/* ---- where it is looked at from ------------------------------------------- */

static void view_home(struct qoo_audience *audience) {
	audience->x = audience->width / 2.0;
	audience->y = audience->height / 2.0;
	audience->zoom = 1;
}

/* All they can see, and going by nothing else: a window that is hidden far
 * off does not make them stand further back. */
static void view_fit(struct qoo_audience *audience) {
	refresh(audience);
	view_home(audience);
	double l = INFINITY, t = INFINITY, r = -INFINITY, b = -INFINITY;
	for (int i = 0; i < audience->nitem; i++) {
		struct wlr_box *frame = &audience->item[i].frame;
		l = fmin(l, frame->x);
		t = fmin(t, frame->y);
		r = fmax(r, frame->x + frame->width);
		b = fmax(b, frame->y + frame->height);
	}
	if (r > l && b > t) {
		audience->x = (l + r) / 2;
		audience->y = (t + b) / 2;
		audience->zoom = within(fmin((audience->width - 2 * FIT_MARGIN) / (r - l),
			(audience->height - 2 * FIT_MARGIN) / (b - t)), ZOOM_LEAST, 1);
	}
}

/* ---- their door ------------------------------------------------------------ */

static void watcher_destroy(struct wl_listener *listener, void *data) {
	struct watcher *watcher = wl_container_of(listener, watcher, destroy);
	wl_list_remove(&watcher->destroy.link);
	wl_list_remove(&watcher->link);
	free(watcher);
}

/* Is this what that client may find here? The answer for every program there
 * is, about everything qoo offers. */
bool qoo_audience_lets(struct qoo_server *server, const struct wl_client *client,
		const struct wl_global *global) {
	const char *what = wl_global_get_interface(global)->name;
	struct wlr_output *screen = !strcmp(what, "wl_output") ?
		wl_global_get_user_data(global) : NULL;
	if (server->audience_coming) {
		return false; // (not looked at yet)
	}
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		struct watcher *watcher;
		wl_list_for_each(watcher, &audience->watchers, link) {
			if (watcher->client == client) {
				static const char *const means[] = {"wl_shm",
					"zwlr_screencopy_manager_v1",
					"ext_image_copy_capture_manager_v1",
					"ext_output_image_capture_source_manager_v1", NULL};
				bool found = screen && screen == audience->wlr_output;
				for (int i = 0; means[i]; i++) {
					found = found || !strcmp(what, means[i]);
				}
				return found;
			}
		}
	}
	wl_list_for_each(audience, &server->audiences, link) {
		if (screen && screen == audience->wlr_output) {
			return false; // (a screen to them, and to nobody else)
		}
	}
	return true;
}

static int door_open(int fd, uint32_t mask, void *data) {
	struct qoo_audience *audience = data;
	struct qoo_server *server = audience->server;
	int client_fd = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
	struct watcher *watcher = client_fd >= 0 ? calloc(1, sizeof(*watcher)) : NULL;
	if (!watcher) {
		if (client_fd >= 0) {
			close(client_fd);
		}
		return 0;
	}
	server->audience_coming = true; // (it is not one more app: no seat for it)
	watcher->client = wl_client_create(server->display, client_fd);
	server->audience_coming = false;
	if (!watcher->client) {
		close(client_fd);
		free(watcher);
		return 0;
	}
	watcher->audience = audience;
	watcher->destroy.notify = watcher_destroy;
	wl_client_add_destroy_listener(watcher->client, &watcher->destroy);
	wl_list_insert(&audience->watchers, &watcher->link);
	return 0;
}

static void door_shut(struct qoo_audience *audience) {
	struct watcher *watcher, *tmp;
	wl_list_for_each_safe(watcher, tmp, &audience->watchers, link) {
		wl_client_destroy(watcher->client);
	}
	if (audience->door_source) {
		wl_event_source_remove(audience->door_source);
		audience->door_source = NULL;
	}
	if (audience->door_fd >= 0) {
		close(audience->door_fd);
		audience->door_fd = -1;
		unlink(audience->door);
	}
	free(audience->door);
	audience->door = NULL;
}

static bool door_make(struct qoo_audience *audience) {
	struct qoo_server *server = audience->server;
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	size_t stem = server->ipc_path ? strlen(server->ipc_path) : 0;
	stem -= stem > 5 && !strcmp(server->ipc_path + stem - 5, ".sock") ? 5 : 0;
	/* (The epoch is another one each time qoo is started.) */
	int len = snprintf(addr.sun_path, sizeof(addr.sun_path),
		"%.*s-audience-%08x-%u-%u", (int)stem, stem ? server->ipc_path : "",
		qoo_epoch(server), audience->id, audience->revision);
	if (!stem || len < 0 || (size_t)len >= sizeof(addr.sun_path)) {
		return false;
	}
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	if (fd < 0) {
		return false;
	}
	unlink(addr.sun_path);
	mode_t before = umask(0177); // (as for the control socket)
	bool bound = bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0;
	umask(before);
	if (!bound || listen(fd, 8) < 0) {
		close(fd);
		return false;
	}
	audience->door_fd = fd;
	audience->door = strdup(addr.sun_path);
	audience->door_source = wl_event_loop_add_fd(server->loop, fd, WL_EVENT_READABLE,
		door_open, audience);
	return true;
}

/* What they may see has changed since it was at that revision: make it so. */
static bool settle(struct qoo_audience *audience, uint32_t revision) {
	bool out = audience->strict && audience->revision != revision;
	if (out) {
		door_shut(audience);
	}
	/* (Never in before it is so: if it could not be made so, they wait at
	 * no door until it can, see audience_look.) */
	return present(audience) && (!out || door_make(audience));
}

/* ---- coming and going ----------------------------------------------------- */

static void wallpaper(struct qoo_audience *audience) {
	struct wlr_buffer *buffer = qoo_wallpaper_draw(audience->server,
		audience->width, audience->height);
	if (buffer) {
		qoo_scene_set_buffer(audience->wallpaper, buffer);
	}
}

void qoo_audience_repaint(struct qoo_server *server) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		wallpaper(audience);
	}
}

static void audience_end(struct qoo_audience *audience) {
	door_shut(audience); // (while it is still known whose they are)
	wl_list_remove(&audience->link);
	items_clear(audience);
	if (audience->timer) {
		wl_event_source_remove(audience->timer);
	}
	if (audience->wlr_output) {
		wl_list_remove(&audience->frame.link);
		wl_list_remove(&audience->commit.link);
		wlr_output_destroy(audience->wlr_output); // (its scene output goes too)
	}
	if (audience->scene) {
		wlr_scene_node_destroy(&audience->scene->tree.node);
	}
	if (audience->shown) {
		wlr_buffer_unlock(audience->shown);
	}
	tell_owner(audience->server);
	wlr_log(WLR_INFO, "audience %u (\"%s\") ended", audience->id, audience->name);
	free(audience->right);
	free(audience->known);
	free(audience);
}

static struct qoo_audience *audience_new(struct qoo_output *output, int desktop,
		const char *name) {
	struct qoo_server *server = output->server;
	struct qoo_audience *audience = calloc(1, sizeof(*audience));
	audience->server = server;
	audience->id = ++server->next_audience_id;
	snprintf(audience->name, sizeof(audience->name), "%s", name);
	audience->output = output;
	audience->desktop = desktop;
	audience->width = output->box.width;
	audience->height = output->box.height;
	view_home(audience);
	audience->door_fd = -1;
	wl_list_init(&audience->watchers);
	wl_list_insert(server->audiences.prev, &audience->link);
	audience->wlr_output = qoo_view_output(server, audience->width, audience->height);
	if (!audience->wlr_output) {
		audience_end(audience);
		return NULL;
	}
	audience->frame.notify = audience_frame;
	wl_signal_add(&audience->wlr_output->events.frame, &audience->frame);
	audience->commit.notify = audience_commit;
	wl_signal_add(&audience->wlr_output->events.commit, &audience->commit);
	/* (All it is called to them. Which audience they are is not in it.) */
	wlr_output_set_name(audience->wlr_output, "desktop");
	wlr_output_set_description(audience->wlr_output, "desktop");

	audience->scene = wlr_scene_create();
	struct wlr_scene_tree *root = &audience->scene->tree;
	const float dark[4] = {0.11f, 0.12f, 0.15f, 1};
	wlr_scene_rect_create(root, audience->width, audience->height, dark);
	audience->wallpaper = wlr_scene_buffer_create(root, NULL);
	audience->windows = wlr_scene_tree_create(root);
	audience->scene_output =
		wlr_scene_output_create(audience->scene, audience->wlr_output);
	wallpaper(audience);

	struct wlr_output_state state;
	wlr_output_state_init(&state);
	wlr_output_state_set_enabled(&state, true);
	wlr_output_state_set_custom_mode(&state, audience->width, audience->height, 60000);
	bool ok = wlr_output_commit_state(audience->wlr_output, &state);
	wlr_output_state_finish(&state);
	audience->timer = wl_event_loop_add_timer(server->loop, audience_look, audience);
	/* (There is a picture before there is a way in to it.) */
	if (!ok || !audience->timer || !present(audience) || !door_make(audience)) {
		audience_end(audience);
		return NULL;
	}
	wl_event_source_timer_update(audience->timer, LOOK_MS);
	wlr_output_create_global(audience->wlr_output, server->display);
	wlr_log(WLR_INFO, "audience %u (\"%s\") looks at desktop %d of %s", audience->id,
		audience->name, desktop + 1, output->wlr_output->name);
	return audience;
}

/* The desktops of a screen are numbered another way from now on, or (by 0)
 * the screen is going. Theirs is still the same one, or it has gone. */
void qoo_audience_renumber(struct qoo_output *output, int index, int by) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &output->server->audiences, link) {
		if (audience->output != output) {
			continue;
		}
		if (by == 0 || (by < 0 && audience->desktop == index)) {
			audience->output = NULL;
			audience->revision++;
			settle(audience, audience->revision - 1);
		} else if (audience->desktop > index || (by > 0 && audience->desktop == index)) {
			audience->desktop += by;
		}
	}
}

void qoo_audience_init(struct qoo_server *server) {
	wl_list_init(&server->audiences);
}

/* A connection to the control socket has gone, and with it the audiences that
 * were to last as long as it. */
void qoo_audience_left(struct qoo_server *server, void *keeper) {
	struct qoo_audience *audience, *tmp;
	wl_list_for_each_safe(audience, tmp, &server->audiences, link) {
		if (audience->keeper == keeper) {
			audience_end(audience);
		}
	}
}

void qoo_audience_finish(struct qoo_server *server) {
	struct qoo_audience *audience, *tmp;
	wl_list_for_each_safe(audience, tmp, &server->audiences, link) {
		audience_end(audience);
	}
}

/* A picture of what they see, as of now. (Not an older one, if this one
 * cannot be made.) */
struct qoo_shot_job *qoo_audience_shot(struct qoo_audience *audience,
		const char *path, int *width, int *height, qoo_shot_done done, void *data) {
	if (!present(audience)) {
		return NULL;
	}
	struct wlr_box all = {0, 0, audience->width, audience->height}, taken;
	return qoo_shot_of(audience->server, audience->wlr_output, audience->shown, &all,
		NULL, path, &taken, width, height, done, data);
}

/* ---- the control socket ---------------------------------------------------- */

/* What they see, and nothing they do not: this is for them. */
static void write_seen(struct qoo_audience *audience, FILE *out) {
	refresh(audience);
	fprintf(out, "{\"ok\":true,\"width\":%d,\"height\":%d,\"zoom\":%.4g,\"there\":%s,"
		"\"windows\":[", audience->width, audience->height, audience->zoom,
		audience->output && !audience->server->locked ? "true" : "false");
	for (int i = audience->nitem - 1; i >= 0; i--) { // (the one in front first)
		struct item *item = &audience->item[i];
		struct qoo_toplevel *toplevel = item->sight == SIGHT_SHOWN ?
			qoo_toplevel_by_id(audience->server, item->id) : NULL;
		fputs(i < audience->nitem - 1 ? ",{" : "{", out);
		if (toplevel) {
			fprintf(out, "\"id\":%u,\"title\":", item->handle);
			qoo_json_string(out, toplevel->xdg_toplevel->title ?
				toplevel->xdg_toplevel->title : "");
			fputs(",\"app_id\":", out);
			qoo_json_string(out, toplevel->xdg_toplevel->app_id ?
				toplevel->xdg_toplevel->app_id : "");
			fputc(',', out);
		} else {
			fputs("\"box\":true,", out);
		}
		struct wlr_box spot = spot_of(audience, item);
		fprintf(out, "\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}", spot.x,
			spot.y, spot.width, spot.height);
	}
	fputs("]}", out);
}

static void write_audience(struct qoo_audience *audience, FILE *out) {
	fprintf(out, "{\"id\":%u,\"revision\":%u,\"name\":", audience->id,
		audience->revision);
	qoo_json_string(out, audience->name);
	fputs(",\"output\":", out);
	if (audience->output) {
		qoo_json_string(out, audience->output->wlr_output->name);
		fprintf(out, ",\"desktop\":%d", audience->desktop + 1);
	} else {
		fputs("null,\"desktop\":null", out);
	}
	fputs(",\"socket\":", out);
	qoo_json_string(out, audience->door ? audience->door : "");
	fprintf(out, ",\"bound\":%s,\"strict\":%s,\"watching\":%d,\"width\":%d,"
		"\"height\":%d,\"others\":\"%s\",\"windows\":{",
		audience->keeper ? "true" : "false", audience->strict ? "true" : "false",
		wl_list_length(&audience->watchers), audience->width, audience->height,
		sight_names[audience->others]);
	bool first = true;
	for (int i = 0; i < audience->nright; i++) {
		if (qoo_toplevel_by_id(audience->server, audience->right[i].id)) {
			fprintf(out, "%s\"%u\":\"%s\"", first ? "" : ",", audience->right[i].id,
				sight_names[audience->right[i].sight]);
			first = false;
		}
	}
	fputs("}}", out);
}

void qoo_audience_write_all(struct qoo_server *server, FILE *out) {
	fputs("{\"ok\":true,\"audiences\":[", out);
	struct qoo_audience *audience;
	bool first = true;
	wl_list_for_each(audience, &server->audiences, link) {
		if (!first) {
			fputc(',', out);
		}
		first = false;
		write_audience(audience, out);
	}
	fputs("]}", out);
}

/* A window that has gone needs no more said about it. */
static void rights_prune(struct qoo_audience *audience) {
	int n = 0;
	for (int i = 0; i < audience->nright; i++) {
		if (qoo_toplevel_by_id(audience->server, audience->right[i].id)) {
			audience->right[n++] = audience->right[i];
		}
	}
	audience->nright = n;
}

/* (Of window 0: of every one that nothing else was said about.) */
static void right_set(struct qoo_audience *audience, uint32_t window,
		enum sight sight) {
	audience->revision += sight < sight_of(audience, window);
	if (!window) {
		audience->others = sight;
		return;
	}
	rights_prune(audience);
	int i = 0;
	while (i < audience->nright && audience->right[i].id != window) {
		i++;
	}
	if (i == audience->nright) {
		audience->right = realloc(audience->right,
			(size_t)(i + 1) * sizeof(*audience->right));
		audience->nright++;
	}
	audience->right[i] = (struct right){window, sight};
}

/* ---- the menus ------------------------------------------------------------- */

/* Who looks at that desktop (or, by -1, at any of that screen): the one after
 * `id`, or the first after 0. */
bool qoo_audience_next(struct qoo_output *output, int desktop, uint32_t *id,
		const char **name) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &output->server->audiences, link) {
		if (audience->id > *id && audience->output == output &&
				(desktop < 0 || audience->desktop == desktop)) {
			*id = audience->id;
			*name = audience->name[0] ? audience->name : "Somebody";
			return true;
		}
	}
	return false;
}

const char *qoo_audience_sight(struct qoo_server *server, uint32_t id, uint32_t window) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	return sight_names[audience ? sight_of(audience, window) : SIGHT_HIDDEN];
}

/* Hidden, a box, shown, and hidden again: a window, or with 0 all those that
 * nothing else was said about. (By way of the box: one click too
 * many does not show anybody what is in it.) */
void qoo_audience_turn(struct qoo_server *server, uint32_t id, uint32_t window) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience && (!window || qoo_toplevel_by_id(server, window))) {
		uint32_t revision = audience->revision;
		right_set(audience, window, (sight_of(audience, window) + 1) % 3);
		settle(audience, revision);
		tell_owner(server);
	}
}

void qoo_audience_close(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience) {
		audience_end(audience);
	}
}

#define USAGE "usage: audience new|new-bound|new-strict OUTPUT DESKTOP [NAME] | " \
	"audience ID end | " \
	"audience ID window WINDOW|others hidden|box|shown | " \
	"audience ID view home|fit|X Y ZOOM | audience ID see"

/* Why not, or NULL when it is done and answered. */
const char *qoo_audience_command(struct qoo_server *server, char *rest, FILE *out) {
	char *which = qoo_next_word(&rest);
	bool strict = !strcmp(which, "new-strict");
	if (strict || !strcmp(which, "new") || !strcmp(which, "new-bound")) {
		struct qoo_output *output = qoo_output_by_name(server, qoo_next_word(&rest));
		int desktop = atoi(qoo_next_word(&rest)) - 1;
		if (!output || wlr_box_empty(&output->box) || desktop < 0 ||
				desktop >= output->ndesktops) {
			return USAGE;
		}
		while (*rest == ' ') rest++;
		struct qoo_audience *audience = audience_new(output, desktop, rest);
		if (!audience) {
			return "a picture for them could not be made";
		}
		if (which[3]) { // (it lasts as long as the connection that asked for it)
			audience->keeper = server->ipc_current;
			audience->strict = strict;
		}
		fputs("{\"ok\":true,\"audience\":", out);
		write_audience(audience, out);
		fputc('}', out);
		return NULL;
	}
	struct qoo_audience *audience = qoo_audience_by_id(server, (uint32_t)atoi(which));
	if (!audience) {
		return which[0] ? "no such audience" : USAGE;
	}
	char *what = qoo_next_word(&rest);
	if (!strcmp(what, "see")) {
		write_seen(audience, out);
		return NULL;
	} else if (!strcmp(what, "end")) {
		audience_end(audience);
	} else if (!strcmp(what, "window")) {
		char *window = qoo_next_word(&rest), *how = qoo_next_word(&rest);
		uint32_t revision = audience->revision;
		int sight = 0;
		while (sight_names[sight] && strcmp(sight_names[sight], how)) {
			sight++;
		}
		if (!sight_names[sight]) {
			return USAGE;
		}
		if (!strcmp(window, "others")) {
			right_set(audience, 0, sight);
		} else if (qoo_toplevel_by_id(server, (uint32_t)atoi(window))) {
			right_set(audience, (uint32_t)atoi(window), sight);
		} else {
			return "no such window";
		}
		/* (At once: when this is answered, that is what there is to see.) */
		bool ok = settle(audience, revision);
		tell_owner(server);
		if (!ok) {
			return "that is so from now on, but their picture could not be made yet";
		}
	} else if (!strcmp(what, "view")) {
		char *how = qoo_next_word(&rest);
		double x, y, zoom;
		if (!strcmp(how, "home")) {
			view_home(audience);
		} else if (!strcmp(how, "fit")) {
			view_fit(audience);
		} else if (qoo_number(how, &x) && qoo_number(qoo_next_word(&rest), &y) &&
				qoo_number(qoo_next_word(&rest), &zoom)) {
			audience->x = within(x, -1e6, 1e6);
			audience->y = within(y, -1e6, 1e6);
			audience->zoom = within(zoom, ZOOM_LEAST, ZOOM_MOST);
		} else {
			return USAGE;
		}
		refresh(audience);
	} else {
		return USAGE;
	}
	fputs("{\"ok\":true}", out);
	return NULL;
}
