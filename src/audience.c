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
 * An audience only looks, unless it was made to do more: then a window can be
 * one more thing to them, which is theirs to use (guest.c).
 *
 * The picture is a scene of its own, and everything in it was put there on
 * purpose: copies of what is in the windows that are shown (anim.c), a plain
 * frame round each, boxes, and the background. The panel, notifications,
 * pointers and anything that is yet to be thought of are not in it because
 * nobody put them there, and not because somebody remembered to take them
 * out. (A frame on the screen has the colours of whoever is in that window:
 * they would see somebody turn to one that is hidden.) The menus of a window
 * go with it. A dialog is a window like any other: hidden, until shown. (To
 * somebody with a screen of their own it goes with its window: access.c.)
 *
 * It knows windows by numbers of its own, counted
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

#include <wlr/render/pixman.h>
#include <wlr/types/wlr_fractional_scale_v1.h>

#include "audience.h"
#include "shell.h"

#define LOOK_MS 100      // how often to see whether anything has changed
#define WAKE_MS 48       // a browser can need three turns to catch up (the first is now)
#define AWAY_MS 5000     // a glance at another tab is no reason to leave a game

/* (What the levels of access.c are called for an audience.) */
static const char *sight_name(enum qoo_level level) {
	return level == QOO_NOTHING ? "hidden" : level == QOO_SEE ? "shown" : qoo_level_name(level);
}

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

/* The cursor of somebody with a screen of their own; NULL: of nobody. */
struct qoo_cursor *qoo_audience_cursor(struct qoo_audience *audience) {
	return audience->own ? audience->cursor : NULL;
}

/* Is there nowhere for them to be? */
bool qoo_audience_waits(struct qoo_audience *audience) {
	return qoo_own_waits(audience);
}

/* ---- what they may see ---------------------------------------------------- */

static enum qoo_level sight_of(struct qoo_audience *audience,
		struct qoo_toplevel *toplevel) {
	return qoo_level_of(audience->who, toplevel, NULL);
}

/* What there is of it to see. */
static enum qoo_level look_of(struct qoo_audience *audience,
		struct qoo_toplevel *toplevel) {
	enum qoo_level sight = sight_of(audience, toplevel);
	return sight > QOO_SEE ? QOO_SEE : sight;
}

/* Is there anything of this window on that desktop, for them? */
static bool sees(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	return !qoo_own_waits(audience) && toplevel->mapped && !toplevel->minimized &&
		toplevel->output == audience->output &&
		(toplevel->desktop == audience->desktop || toplevel->sticky) &&
		sight_of(audience, toplevel) > QOO_NOTHING;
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
	return audience->known[n].handle = ++audience->handles;
}

/* That window is no more, and nobody will ask for it. */
void qoo_audiences_forget(struct qoo_server *server, uint32_t window) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		for (int i = 0; i < audience->nknown; i++) {
			if (audience->known[i].id == window) {
				audience->known[i] = audience->known[--audience->nknown];
				break;
			}
		}
	}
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

/* Is it on the glass there: on every desktop, and this one is infinite? (For a
 * guest it is where it is for the people at the screen.) */
static bool pinned(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	return audience->own && toplevel->sticky &&
		qoo_plane_on(audience->output, audience->desktop);
}

/* What a window is looked at from: the same as all the rest, or, on the glass,
 * as a desktop with edges is. */
static struct own_view aim(struct qoo_audience *audience, bool glass) {
	struct own_view view = {.x = audience->x, .y = audience->y, .zoom = audience->zoom};
	if (glass) {
		qoo_own_glass(audience, &audience->output->usable, &view);
	}
	return view;
}

static void corner_of(struct qoo_audience *audience, const struct item *item,
		double *x, double *y) {
	struct own_view from = aim(audience, item->pinned);
	*x = audience->mx + (item->frame.x - from.x) * from.zoom;
	*y = audience->my + (item->frame.y - from.y) * from.zoom;
}

/* Where in the picture it is. (What they are told goes by this as well.) */
static struct wlr_box spot_of(struct qoo_audience *audience, const struct item *item) {
	double x, y, zoom = aim(audience, item->pinned).zoom;
	corner_of(audience, item, &x, &y);
	int l = (int)round(x), t = (int)round(y);
	int w = (int)round(x + item->frame.width * zoom) - l;
	int h = (int)round(y + item->frame.height * zoom) - t;
	return (struct wlr_box){l, t, w < 4 ? 4 : w, h < 4 ? 4 : h};
}

static void rect_place(struct wlr_scene_rect *rect, int x, int y, int w, int h) {
	wlr_scene_node_set_position(&rect->node, x, y);
	wlr_scene_rect_set_size(rect, w > 0 ? w : 0, h > 0 ? h : 0);
}

static void item_place(struct qoo_audience *audience, struct item *item) {
	double zoom = aim(audience, item->pinned).zoom, x, y;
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
		if (item->title.node) qoo_piece_place(&item->title, x + (item->border + 8) * zoom,
			y + (item->border + (item->bar - item->title.h) / 2) * zoom, zoom,
			item->bar > 0 ? 1 : 0, &all);
		qoo_mirror_place(item->mirror, x + item->border * zoom,
			y + (item->border + item->bar) * zoom, zoom, zoom, 1, &all);
		/* (A line that would be thinner than it is shown has what is in the window under it:
		 * that can end where the line is. Any other is behind, as menus go over it.) */
		bool thin = item->border > 0 && item->border * zoom < 1;
		bool over = item->tree->children.prev == &item->edge[3]->node.link;
		for (int i = 0; i < 4 && thin != over; i++) {
			if (thin) {
				wlr_scene_node_raise_to_top(&item->edge[i]->node);
			} else {
				wlr_scene_node_lower_to_bottom(&item->edge[i]->node);
			}
		}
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
	static const float edge_use[4] = {0.36f, 0.62f, 0.95f, 1}; // (they can work in it)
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
	bool use = !audience->own && audience->input && qoo_has(sight_of(audience, toplevel), QOO_USE);
	if (use != item->use) {
		item->use = use;
		for (int i = 0; i < 4; i++) {
			wlr_scene_rect_set_color(item->edge[i], use ? edge_use : edge);
		}
	}
	item->border = item->sight == QOO_SEE ? toplevel->border_w : 1;
	item->bar = item->sight == QOO_SEE ? toplevel->title_h : 0;
	if (item->sight != QOO_SEE) {
		return made;
	}
	if (audience->own) { // (all of it, just as it is)
		item->border = item->bar = 0;
		item->mirror = qoo_mirror_keep(item->mirror, item->tree, &toplevel->tree->node,
			audience->dense * aim(audience, item->pinned).zoom, QOO_COPY_ALL);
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
	item->mirror = qoo_mirror_keep(item->mirror, item->tree, &toplevel->surface_tree->node, 1,
		QOO_COPY_APP);
	return made;
}

/* A person can carry something off the desktop they took it from.
 * Their right to see it still goes by its source. For everyone else,
 * require the source in the picture too, as before. */
void qoo_audience_icon(struct qoo_audience *audience, struct qoo_cursor *by,
		struct qoo_mirror **copy, double x, double y) {
	struct qoo_cseat *cs = by ? by->pointer_cseat : NULL;
	struct qoo_toplevel *w = cs ? cs->drag_window : NULL;
	bool allowed = false;
	if (w && w->mapped && !qoo_own_waits(audience) && look_of(audience, w) == QOO_SEE) {
		if (audience->own && by == audience->cursor) {
			allowed = qoo_sees(by, w);
		} else if (sees(audience, w)) {
			for (int i = 0; i < audience->nitem; i++) {
				struct item *item = &audience->item[i];
				if (item->id == w->id && item->sight == QOO_SEE) {
					allowed = true;
					break;
				}
			}
		}
	}
	if (allowed && cs->pointer_owner == by && cs->drag_icon && cs->drag_icon->node.enabled &&
			!audience->server->locked && !audience->paused) {
		*copy = qoo_mirror_keep(*copy, audience->icons, &cs->drag_icon->node, 1,
			QOO_COPY_ALL);
		qoo_mirror_place(*copy, x, y, 1, 1, 1, NULL);
		return;
	}
	qoo_mirror_destroy(*copy);
	*copy = NULL;
}

/* A window on a monitor takes its scale from the scene as usual. On a
 * desktop kept going out of sight the scene sees only its shadow output.
 * Ask for the detail that somebody looking at the window can use. */
static int wanted_density(struct qoo_toplevel *window, double normal) {
	if (!window->mapped || window->widget || window->server->locked ||
			qoo_toplevel_on_current(window)) {
		return 0;
	}
	/* foot resizes a floating window to whole cells on a change of scale,
	 * even if configured to keep the same size. Leave its grid alone. */
	const char *id = window->xdg_toplevel->app_id;
	if (id && (!strcmp(id, "foot") || !strcmp(id, "footclient"))) return 0;
	double best = normal;
	struct qoo_audience *a;
	wl_list_for_each(a, &window->server->audiences, link) {
		if (!a->own || a->paused || a->leaving || a->dense <= normal ||
				!sees(a, window) || look_of(a, window) != QOO_SEE) continue;
		struct item item = {.pinned = pinned(a, window)};
		if (item.pinned && a->near.id) continue;
		place_of(a, window, &item.frame);
		struct wlr_box box = spot_of(a, &item), screen = {0, 0, a->width, a->height};
		if (wlr_box_intersection(&box, &box, &screen)) {
			best = fmax(best, fmin(a->dense, a->dense * aim(a, item.pinned).zoom));
		}
	}
	int scale = lround(fmin(best, 3) * 120);
	return scale > lround(normal * 120) ? scale : 0;
}

static void prefer_density(struct wlr_surface *surface, int x, int y, void *data) {
	double scale = *(double *)data;
	wlr_fractional_scale_v1_notify_scale(surface, scale);
	wlr_surface_set_preferred_buffer_scale(surface, ceil(scale));
}

static int density_tick(void *data) {
	struct qoo_server *server = data;
	uint32_t now = qoo_now_msec();
	bool again = false;
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->own && audience->dense > 1) {
			again = true;
			break;
		}
	}
	struct qoo_toplevel *w;
	wl_list_for_each(w, &server->toplevels, link) {
		double normal = w->output ? w->output->wlr_output->scale : 1;
		int want = wanted_density(w, normal);
		if (want != w->want_density) {
			w->want_density = want;
			w->density_since = now;
		}
		/* Wait out a turn of the phone. Keep the sharper buffers for a
		 * short absence, but hand a visible window straight back. */
		int before = w->density;
		if (qoo_toplevel_on_current(w) || now - w->density_since >=
				(want > before ? 300u : 3000u)) {
			w->density = want;
		}
		if (before || w->density) {
			/* Include new popups and subsurfaces. Both wlroots setters
			 * suppress repeats of the same preference. */
			double scale = w->density ? w->density / 120.0 : normal;
			wlr_xdg_surface_for_each_surface(w->xdg_toplevel->base, prefer_density, &scale);
		}
		again |= want || w->density;
	}
	if (again) {
		wl_event_source_timer_update(server->density_timer, LOOK_MS);
	} else {
		wl_event_source_remove(server->density_timer);
		server->density_timer = NULL;
	}
	return 0;
}

/* Make the picture what it should be, as things are. */
static void refresh(struct qoo_audience *audience) {
	struct qoo_server *server = audience->server;
	audience->dirty = false;
	if (audience->own) {
		qoo_own_aim(audience);
		if (audience->dense > 1 && !server->density_timer) {
			server->density_timer = wl_event_loop_add_timer(server->loop, density_tick, server);
			if (server->density_timer) wl_event_source_timer_update(server->density_timer, LOOK_MS);
		}
	}
	bool dark = server->locked || !audience->output;
	wlr_scene_node_set_enabled(&audience->wallpaper->node, !dark);
	if (dark) {
		items_clear(audience);
		qoo_audience_icon(audience, NULL, &audience->carried, 0, 0);
		if (audience->own) {
			qoo_own_drawn(audience, true);
		}
		return;
	}
	struct item *old = audience->item;
	int nold = audience->nitem, last = -1;
	audience->item = calloc((size_t)wl_list_length(&server->toplevels) + 1,
		sizeof(*audience->item));
	audience->nitem = 0;
	bool again = false; // the order from here on is another one
	int count = wl_list_length(&server->toplevels), at = 0;
	struct qoo_toplevel *each, *order[count + 1];
	wl_list_for_each(each, &server->toplevels, link) {
		if (!sees(audience, each) || (audience->near.id && pinned(audience, each))) {
			continue; // (what is on the glass would lie over what they look at)
		}
		order[at++] = each;
	}
	qoo_toplevels_ask_first(order, at, true);
	for (int i = 0; i < at / 2; i++) { // (from here on, the one at the back is first)
		each = order[i];
		order[i] = order[at - 1 - i];
		order[at - 1 - i] = each;
	}
	if (audience->near.id) {
		struct qoo_toplevel *over[count + 1]; // (and that lies over all the rest)
		int low = 0, high = 0;
		for (int i = 0; i < at; i++) {
			if (qoo_own_lifts(audience, order[i])) {
				over[high++] = order[i];
			} else {
				order[low++] = order[i];
			}
		}
		memcpy(order + low, over, (size_t)high * sizeof(*over));
	}
	for (int i = 0; i < at; i++) {
		struct qoo_toplevel *toplevel = order[i];
		struct item *item = &audience->item[audience->nitem++];
		enum qoo_level sight = look_of(audience, toplevel);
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
		item->pinned = pinned(audience, toplevel);
		place_of(audience, toplevel, &item->frame);
		again = item_make(audience, item, toplevel) || again;
		if (sight == QOO_SEE) {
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
	if (audience->own) {
		qoo_own_drawn(audience, false);
	} else {
		struct qoo_grant *g = qoo_guest_grant(server, audience->id);
		struct qoo_cursor *by = g ? qoo_cursor_by_id(server, g->cursor) : NULL;
		if (!audience->pointer->node.enabled || (by && by->guest != audience->id)) by = NULL;
		qoo_audience_icon(audience, by, &audience->carried,
			by ? by->guest_x : 0, by ? by->guest_y : 0);
	}
}

void qoo_audience_refresh(struct qoo_audience *audience) {
	refresh(audience);
}

void qoo_audience_frame(struct qoo_audience *audience, struct qoo_toplevel *toplevel,
		struct wlr_box *frame) {
	place_of(audience, toplevel, frame);
}

bool qoo_audience_sees(struct qoo_audience *audience, struct qoo_toplevel *toplevel) {
	return sees(audience, toplevel);
}

struct wlr_box qoo_audience_spot_of(struct qoo_audience *audience, const struct item *item) {
	return spot_of(audience, item);
}

/* And where a window is in their picture, if they see it there. */
bool qoo_audience_finds(struct qoo_audience *audience, struct qoo_toplevel *toplevel,
		struct wlr_box *spot) {
	for (int i = 0; i < audience->nitem; i++) {
		if (audience->item[i].id == toplevel->id && audience->item[i].sight == QOO_SEE) {
			*spot = spot_of(audience, &audience->item[i]);
			return true;
		}
	}
	return false;
}

/* The apps that are seen here and on no screen can go on to their next
 * picture. (The others are told by the screen they are on.) */
static bool frame_done(struct wlr_scene_node *node, bool on_screen,
		struct timespec *now, struct wlr_scene_output *waking) {
	bool sent = false;
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_node *child;
		wl_list_for_each(child, &wlr_scene_tree_from_node(node)->children, link) {
			if (child->enabled) {
				sent |= frame_done(child, on_screen, now, waking);
			}
		}
	} else if (node->type == WLR_SCENE_NODE_BUFFER) {
		struct wlr_scene_buffer *buffer = wlr_scene_buffer_from_node(node);
		struct wlr_scene_surface *surface = wlr_scene_surface_try_from_buffer(buffer);
		if (surface && (!on_screen || !buffer->primary_output || buffer->primary_output == waking) &&
				!wl_list_empty(&surface->surface->current.frame_callback_list)) {
			sent = true;
			wlr_surface_send_frame_done(surface->surface, now);
		}
	}
	return sent;
}

/* The picture as things are, now, and not when the next one is due. */
bool qoo_audience_present(struct qoo_audience *audience) {
	qoo_shades_follow(audience->server);
	qoo_picks_draw(audience->server, NULL, audience);
	refresh(audience);
	audience->behind = !wlr_scene_output_commit(audience->scene_output, NULL);
	return !audience->behind && audience->shown;
}

/* The keeper may speak for its own picture senders. Anybody else
 * watching, including a new connection, still needs a picture. */
static bool can_sleep(struct qoo_audience *audience) {
	return audience->own && audience->keeper && !audience->visiting &&
		audience->server->capture_global;
}

/* While waking, the apps run at full speed but the sender needn't
 * see their intermediate pictures. Another viewer can still watch. */
enum pace { ASLEEP, WAKING, WATCHING };

static enum pace pace(struct qoo_audience *audience) {
	if (!can_sleep(audience)) return WATCHING;
	enum pace state = ASLEEP;
	struct watcher *watcher;
	wl_list_for_each(watcher, &audience->watchers, link) {
		if (watcher->away) continue;
		if (!watcher->wake) return WATCHING;
		state = WAKING;
	}
	return state;
}

static bool sleeping(struct qoo_audience *audience) {
	return pace(audience) == ASLEEP;
}

/* Only slow a shadow when every cursor keeping it alive belongs to a sleeping
 * screen. A loan, a visit or another audience on the desktop wins. */
static bool quiet(struct qoo_shadow *shadow) {
	struct qoo_server *server = shadow->server;
	struct qoo_audience *a;
	wl_list_for_each(a, &server->audiences, link) {
		if (a->output == shadow->output && a->desktop == shadow->desktop &&
				(a->prompted || !sleeping(a))) {
			return false;
		}
	}
	bool found = false;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->away_output != shadow->output || cursor->away_desktop != shadow->desktop ||
				qoo_cursor_view(cursor) != shadow) continue;
		a = qoo_audience_by_id(server, cursor->guest);
		if (!a || a->cursor != cursor || a->output != shadow->output ||
				a->desktop != shadow->desktop) {
			return false;
		}
		found = true;
	}
	return found;
}

/* When who is there changes, not on every frame. A client may already be
 * waiting for a callback, with no more damage to schedule a frame for it. */
void qoo_audience_clocks(struct qoo_server *server) {
	if (server->views_syncing) return; // once at the end of qoo_views_sync
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &server->shadows, link) {
		bool before = shadow->quiet;
		shadow->quiet = quiet(shadow);
		if (before && !shadow->quiet && shadow->wlr_output) {
			wlr_output_schedule_frame(shadow->wlr_output);
		}
	}
}

/* Give apps a second at the usual rate to answer an input or configure,
 * or draw what the next shot should see. The picture itself stays asleep. */
void qoo_audience_prompt(struct qoo_output *output, int desktop) {
	if (!output) return;
	bool any = false;
	struct qoo_audience *a;
	wl_list_for_each(a, &output->server->audiences, link) {
		if (a->output != output || a->desktop != desktop || !sleeping(a)) continue;
		a->prompted = qoo_now_msec();
		if (!a->prompted) a->prompted = 1;
		wlr_output_schedule_frame(a->wlr_output);
		any = true;
	}
	struct qoo_shadow *shadow = any ? qoo_view_of(output, desktop) : NULL;
	if (shadow && shadow->wlr_output) {
		shadow->quiet = false;
		wlr_output_schedule_frame(shadow->wlr_output);
	}
}

void qoo_audience_input(struct qoo_cursor *cursor) {
	if (wl_list_empty(&cursor->server->audiences)) return;
	struct qoo_output *output;
	int desktop = qoo_cursor_desktop(cursor, &output);
	qoo_audience_prompt(output, desktop);
}

static bool pace_mirrors(struct qoo_audience *audience, struct timespec *now,
		struct wlr_scene_output *waking) {
	bool sent = false;
	for (int i = 0; i < audience->nitem; i++) {
		struct qoo_toplevel *toplevel = audience->item[i].mirror ?
			qoo_toplevel_by_id(audience->server, audience->item[i].id) : NULL;
		if (toplevel) {
			/* (Switched off, it still names the screen it was last on.) */
			int x, y;
			sent |= frame_done(&toplevel->tree->node,
				wlr_scene_node_coords(&toplevel->tree->node, &x, &y), now, waking);
		}
	}
	return sent;
}

/* The first look in each second serves all the sleeping screens together.
 * Even mirrors of the same surface get one turn before the app can draw again. */
static void quiet_tick(struct qoo_server *server) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	if (server->quiet_second == now.tv_sec) return;
	server->quiet_second = now.tv_sec;
	struct qoo_shadow *shadow;
	wl_list_for_each(shadow, &server->shadows, link) {
		if (shadow->quiet && shadow->scene_output) {
			wlr_scene_output_send_frame_done(shadow->scene_output, &now);
		}
	}
	struct qoo_audience *a;
	wl_list_for_each(a, &server->audiences, link) {
		if (!a->prompted && sleeping(a)) pace_mirrors(a, &now, NULL);
	}
}

/* The last viewer to leave starts the wait. The first one back ends it
 * immediately, even if both happen between two looks. A shot or somebody
 * else working on the same desktop says nothing about this person. */
static void watchers_changed(struct qoo_audience *a) {
	qoo_audience_clocks(a->server);
	if (!a->cursor) return;
	if (!sleeping(a)) {
		a->asleep_at = 0;
		qoo_widget_away(a->cursor, false);
	} else if (!a->asleep_at && !a->cursor->widget_away) {
		a->asleep_at = qoo_now_msec();
		if (!a->asleep_at) a->asleep_at = 1;
	}
}

static void first_picture(struct qoo_audience *audience) {
	/* Even on a still desktop, get a whole new frame to this viewer. */
	struct wlr_output *output = audience->wlr_output;
	pixman_region32_t all;
	pixman_region32_init_rect(&all, 0, 0, output->width, output->height);
	struct wlr_output_event_damage event = {.output = output, .damage = &all};
	wl_signal_emit_mutable(&output->events.damage, &event);
	pixman_region32_fini(&all);
	audience->dirty = true;
	wlr_output_schedule_frame(output);
}

static bool let_in(struct watcher *watcher);

static void stop_wake(struct watcher *watcher) {
	if (watcher->wake) {
		wl_event_source_remove(watcher->wake);
		watcher->wake = NULL;
	}
}

static int awake(void *data) {
	struct watcher *watcher = data;
	stop_wake(watcher);
	first_picture(watcher->audience);
	if (!watcher->client) let_in(watcher);
	return 0;
}

/* Before adding the first viewer, while we still know who was asleep.
 * Give waiting surfaces their turn now, including those on the shadow.
 * A browser can have several old frames queued behind that one. */
static void wake(struct watcher *watcher) {
	struct qoo_audience *a = watcher->audience;
	if (a->server->locked || a->prompted || !sleeping(a)) return;
	struct qoo_shadow *shadow = qoo_view_of(a->output, a->desktop);
	if (!shadow || !shadow->quiet) return;
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	if (!pace_mirrors(a, &now, shadow->scene_output)) return;
	watcher->wake = wl_event_loop_add_timer(a->server->loop, awake, watcher);
	if (watcher->wake && wl_event_source_timer_update(watcher->wake, WAKE_MS) < 0) {
		stop_wake(watcher);
	}
}

static const char *viewer(struct qoo_audience *audience, char *rest, FILE *out) {
	if (!can_sleep(audience) || audience->keeper != audience->server->ipc_current) {
		return "only the keeper of this screen can put it to sleep";
	}
	char *name = qoo_next_word(&rest), *what = qoo_next_word(&rest);
	struct watcher *watcher;
	wl_list_for_each(watcher, &audience->watchers, link) {
		if (!qoo_came_from(watcher->fd, name)) continue;
		if (!strcmp(what, "away")) {
			stop_wake(watcher);
			watcher->away = true;
			watcher->waiting = false;
			watchers_changed(audience);
			if (!watcher->client && !let_in(watcher)) return "no such viewer";
		} else if (!strcmp(what, "front")) {
			wake(watcher);
			watcher->away = false;
			watcher->waiting = true;
			watchers_changed(audience);
			if (!watcher->wake) first_picture(audience);
		} else if (strcmp(what, "ready")) {
			return "expected away, front or ready";
		}
		fprintf(out, "{\"ok\":true,\"ready\":%s%s}", watcher->waiting ? "false" : "true",
			watcher->wake ? ",\"waking\":true" : "");
		return NULL;
	}
	return "no such viewer";
}

static void audience_frame(struct wl_listener *listener, void *data) {
	struct qoo_audience *audience = wl_container_of(listener, audience, frame);
	qoo_shades_follow(audience->server);
	qoo_picks_draw(audience->server, NULL, audience);
	if (audience->dirty) {
		refresh(audience);
	} else if (audience->moved) {
		qoo_own_people(audience); // (that is all that is another)
	}
	enum pace viewers = pace(audience);
	if (viewers != WATCHING || (audience->visit && qoo_visit_asleep(audience->visit))) {
		/* As for a shadow, pace the apps without drawing a buffer.
		 * Damage stays until somebody asks or the monitor wakes. */
		if (audience->wlr_output->needs_frame) {
			struct wlr_output_state state;
			wlr_output_state_init(&state);
			wlr_output_commit_state(audience->wlr_output, &state);
			wlr_output_state_finish(&state);
		}
	} else {
		audience->behind = !wlr_scene_output_commit(audience->scene_output, NULL);
	}
	if (viewers != ASLEEP || audience->prompted) {
		struct timespec now;
		clock_gettime(CLOCK_MONOTONIC, &now);
		pace_mirrors(audience, &now, NULL);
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
	if (audience->visit) {
		qoo_visit_drawn(audience->visit, audience->shown,
			event->state->committed & WLR_OUTPUT_STATE_DAMAGE ? &event->state->damage : NULL);
	}
}

/* Whoever sits at the screen can tell from a window's title which outsiders are
 * shown it. (Those who are at home here see what there is.) */
static void tell_owner(struct qoo_server *server) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		char names[sizeof(toplevel->seen_by)] = "";
		size_t n = 0;
		struct qoo_audience *audience;
		wl_list_for_each(audience, &server->audiences, link) {
			if (n < sizeof(names) && audience->who->outside &&
					sees(audience, toplevel) && look_of(audience, toplevel) == QOO_SEE) {
				n += (size_t)snprintf(names + n, sizeof(names) - n, "%s%s%s",
					n > 0 ? ", " : "", audience->name[0] ? audience->name : "somebody",
					qoo_has(sight_of(audience, toplevel), QOO_USE) ? " (may use it)" : "");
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
	if (audience->prompted && qoo_now_msec() - audience->prompted >= 1000) {
		audience->prompted = 0;
		qoo_audience_clocks(audience->server);
	}
	if (audience->asleep_at && qoo_now_msec() - audience->asleep_at >= AWAY_MS) {
		audience->asleep_at = 0;
		qoo_widget_away(audience->cursor, true);
	}
	quiet_tick(audience->server);
	if (!audience->door && !audience->visiting) {
		if (qoo_audience_present(audience)) { // (shown out, and nothing to be let in to till now)
			door_make(audience);
		}
	} else if (audience->waiting_for_frame) {
		wl_event_source_fd_update(audience->door_source, WL_EVENT_READABLE);
	} else if (audience->behind) {
		wlr_output_schedule_frame(audience->wlr_output);
	}
	wl_event_source_timer_update(audience->timer, LOOK_MS);
	return 0;
}

/* Something is not where it was, or came, or went: look at once. */
void qoo_audience_touch(struct qoo_server *server) {
	if (!wl_list_empty(&server->audiences)) {
		qoo_widgets_look(server);
	}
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
					look_of(audience, toplevel) == QOO_SEE) {
				audience->dirty = true;
				wlr_output_schedule_frame(audience->wlr_output);
			}
		}
		return;
	}
}

/* ---- where it is looked at from ------------------------------------------- */

static void view_home(struct qoo_audience *audience) {
	audience->x = audience->mx = audience->width / 2.0;
	audience->y = audience->my = audience->height / 2.0;
	audience->zoom = 1;
}

/* All they can see, and going by nothing else: a window that is hidden far
 * off does not make them stand further back. */
static void view_fit(struct qoo_audience *audience) {
	refresh(audience);
	double mx = audience->mx, my = audience->my;
	view_home(audience);
	audience->mx = mx;
	audience->my = my;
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
			(2 * (audience->height - audience->my) - 2 * FIT_MARGIN) / (b - t)),
			ZOOM_LEAST, 1);
	}
}


/* ---- their door ------------------------------------------------------------ */

static void watcher_drop(struct watcher *watcher) {
	stop_wake(watcher);
	if (watcher->hangup) wl_event_source_remove(watcher->hangup);
	if (!watcher->client) close(watcher->fd);
	qoo_lock_forget_view(watcher->audience);
	if (watcher->client) wl_list_remove(&watcher->destroy.link);
	wl_list_remove(&watcher->link);
	watchers_changed(watcher->audience);
	free(watcher);
}

static void watcher_destroy(struct wl_listener *listener, void *data) {
	struct watcher *watcher = wl_container_of(listener, watcher, destroy);
	watcher_drop(watcher);
}

static int left_early(int fd, uint32_t mask, void *data) {
	watcher_drop(data);
	return 0;
}

void qoo_audience_captured(struct wl_client *client, struct wlr_output *output) {
	struct wl_listener *listener = wl_client_get_destroy_listener(client, watcher_destroy);
	if (!listener) return;
	struct watcher *watcher = wl_container_of(listener, watcher, destroy);
	if (!watcher->wake && watcher->audience->wlr_output == output) watcher->waiting = false;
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
				/* (Of the seats there are they find the one made for them, see
				 * global_filter. There is no clipboard here.) */
				static const char *const hands[] = {"wl_seat",
					"zwlr_virtual_pointer_manager_v1",
					"zwp_virtual_keyboard_manager_v1", NULL};
				for (int i = 0; means[i]; i++) {
					found = found || !strcmp(what, means[i]);
				}
				/* (There are two of these: theirs is the one that copies less.) */
				found = found && (global == server->capture_global || !server->capture_global ||
					strcmp(what, "ext_output_image_capture_source_manager_v1"));
				for (int i = 0; hands[i] && audience->input; i++) {
					found = found || !strcmp(what, hands[i]);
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
	/* On a main screen in memory the door can use the same partial
	 * copies. Its cursors too are all in the picture (output.c). */
	if (server->capture_global && !strcmp(what, "ext_output_image_capture_source_manager_v1") &&
			qoo_paints(server->renderer) && qoo_viewer_line(client)) {
		return global == server->capture_global;
	}
	return global != server->capture_global;
}

static bool let_in(struct watcher *watcher) {
	struct qoo_audience *audience = watcher->audience;
	struct qoo_server *server = audience->server;
	if (watcher->hangup) {
		wl_event_source_remove(watcher->hangup);
		watcher->hangup = NULL;
	}
	server->audience_coming = true; // (it is not one more app: no seat for it)
	watcher->client = wl_client_create(server->display, watcher->fd);
	server->audience_coming = false;
	if (!watcher->client) {
		watcher_drop(watcher);
		return false;
	}
	watcher->destroy.notify = watcher_destroy;
	wl_client_add_destroy_listener(watcher->client, &watcher->destroy);
	if (audience->input) qoo_cseat_handle(server, watcher->client);
	return true;
}

static int door_open(int fd, uint32_t mask, void *data) {
	struct qoo_audience *audience = data;
	struct qoo_server *server = audience->server;
	/* The last frame may have been made for somebody typing. If a new
	 * picture must wait for a buffer, leave the connection in the queue.
	 * The next audience_look lets us try again, without a busy loop. */
	if (audience->waiting_for_frame || sleeping(audience) || (server->locked && audience->own)) {
		qoo_lock_forget_view(audience);
		if (!qoo_audience_present(audience)) {
			audience->waiting_for_frame = true;
			wl_event_source_fd_update(audience->door_source, 0);
			return 0;
		}
		audience->waiting_for_frame = false;
	}
	int client_fd = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
	struct watcher *watcher = client_fd >= 0 ? calloc(1, sizeof(*watcher)) : NULL;
	if (!watcher) {
		if (client_fd >= 0) {
			close(client_fd);
		}
		return 0;
	}
	watcher->audience = audience;
	watcher->fd = client_fd;
	wake(watcher);
	wl_list_insert(&audience->watchers, &watcher->link);
	watchers_changed(audience);
	wlr_output_schedule_frame(audience->wlr_output);
	/* A new sender can ask for pixels as soon as it gets its globals.
	 * Until then watch only for a disconnect, leaving its requests queued. */
	if (watcher->wake) {
		watcher->hangup = wl_event_loop_add_fd(server->loop, client_fd, 0, left_early, watcher);
		if (watcher->hangup) return 0;
		stop_wake(watcher);
	}
	let_in(watcher);
	return 0;
}

static void door_shut(struct qoo_audience *audience) {
	struct qoo_grant *grant = qoo_guest_grant(audience->server, audience->id);
	struct qoo_cursor *guest = grant ?
		qoo_cursor_by_id(audience->server, grant->cursor) : NULL;
	if (guest) {
		qoo_guest_let_go(guest); // (what they are holding comes to nothing)
	}
	struct watcher *watcher, *tmp;
	wl_list_for_each_safe(watcher, tmp, &audience->watchers, link) {
		if (watcher->client) wl_client_destroy(watcher->client);
		else watcher_drop(watcher);
	}
	if (audience->door_source) {
		audience->waiting_for_frame = false;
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
		if (bound) {
			unlink(addr.sun_path);
		}
		close(fd);
		return false;
	}
	audience->door_fd = fd;
	audience->door = strdup(addr.sun_path);
	audience->door_source = wl_event_loop_add_fd(server->loop, fd, WL_EVENT_READABLE,
		door_open, audience);
	return true;
}

/* What they may see is not what it was, or is less than that: make it so. */
static bool settle(struct qoo_audience *audience, bool less) {
	bool out = audience->strict && less;
	audience->revision += less;
	/* (What they may not use they let go of, and now: what they do next may
	 * be here already.) */
	qoo_access_sweep(audience->server);
	if (out) {
		door_shut(audience);
	}
	/* (Never in before it is so: if it could not be made so, they wait at
	 * no door until it can, see audience_look.) */
	bool done = qoo_audience_present(audience) && (!out || door_make(audience));
	qoo_guest_look(audience->server, audience->id);
	return done;
}

/* ---- coming and going ----------------------------------------------------- */

void qoo_audience_wallpaper(struct qoo_audience *audience) {
	struct wlr_buffer *buffer = qoo_wallpaper_draw(audience->server, audience->output,
		audience->width, audience->height);
	if (buffer) {
		qoo_scene_set_buffer(audience->wallpaper, buffer);
		qoo_wallpaper_tidy();
	}
}

void qoo_audience_repaint(struct qoo_server *server) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		qoo_audience_wallpaper(audience);
	}
}

static void audience_end(struct qoo_audience *audience) {
	if (audience->visit) { // (the monitor has something else to show, first)
		qoo_visit_back(audience->visit);
	}
	door_shut(audience); // (while it is still known whose they are)
	if (audience->own) {
		qoo_own_end(audience);
	}
	qoo_mirror_destroy(audience->carried);
	wl_list_remove(&audience->link);
	qoo_audience_clocks(audience->server);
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
	struct qoo_person *who = audience->who;
	free(audience->known);
	free(audience);
	qoo_person_gone(who); // (unless they are known by name)
}

/* As large as they are, and as dense. */
static bool size_set(struct qoo_audience *audience, int width, int height, int dense) {
	struct wlr_output_state state;
	wlr_output_state_init(&state);
	wlr_output_state_set_enabled(&state, true);
	wlr_output_state_set_custom_mode(&state, width * dense, height * dense, 60000);
	wlr_output_state_set_scale(&state, (float)dense);
	bool ok = wlr_output_commit_state(audience->wlr_output, &state);
	wlr_output_state_finish(&state);
	return ok;
}

static struct qoo_audience *audience_new(struct qoo_output *output, int desktop,
		struct qoo_person *who, const char *name, bool input, bool own, struct qoo_visit *visit,
		int width, int height, int dense, bool coarse) {
	struct qoo_server *server = output->server;
	struct qoo_audience *audience = calloc(1, sizeof(*audience));
	audience->server = server;
	audience->id = ++server->next_audience_id;
	snprintf(audience->name, sizeof(audience->name), "%s", name);
	audience->who = who;
	audience->output = output;
	audience->desktop = desktop;
	audience->input = input;
	audience->own = own;
	audience->visit = visit;
	audience->visiting = visit != NULL;
	audience->coarse = coarse;
	audience->width = width;
	audience->height = height;
	audience->dense = dense;
	view_home(audience);
	audience->door_fd = -1;
	wl_list_init(&audience->watchers);
	wl_list_insert(server->audiences.prev, &audience->link);
	audience->wlr_output = qoo_view_output(server, width * dense, height * dense);
	if (!audience->wlr_output) {
		audience->visit = NULL;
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
	audience->ground = wlr_scene_rect_create(root, audience->width, audience->height, dark);
	audience->wallpaper = wlr_scene_buffer_create(root, NULL);
	audience->windows = wlr_scene_tree_create(root);
	audience->icons = wlr_scene_tree_create(root);
	audience->pointer = wlr_scene_buffer_create(root, NULL);
	wlr_scene_node_set_enabled(&audience->pointer->node, false);
	audience->scene_output =
		wlr_scene_output_create(audience->scene, audience->wlr_output);
	qoo_audience_wallpaper(audience);

	bool ok = size_set(audience, width, height, dense);
	audience->timer = wl_event_loop_add_timer(server->loop, audience_look, audience);
	ok = ok && (!own || qoo_own_begin(audience));
	/* (There is a picture before there is a way in to it.) */
	if (!ok || !audience->timer || !qoo_audience_present(audience) || (!visit && !door_make(audience))) {
		audience->visit = NULL; // (it has not begun)
		audience_end(audience);
		return NULL;
	}
	wl_event_source_timer_update(audience->timer, LOOK_MS);
	qoo_audience_clocks(server);
	if (!visit) { // (that one is seen where it is, and nobody comes in for it)
		wlr_output_create_global(audience->wlr_output, server->display);
	}
	wlr_log(WLR_INFO, "audience %u (\"%s\") looks at desktop %d of %s", audience->id,
		audience->name, desktop + 1, output->wlr_output->name);
	return audience;
}

/* A home, for an admin at a monitor (visit.c). */
struct qoo_audience *qoo_audience_visit(struct qoo_visit *visit, struct qoo_output *home,
		int desktop, struct qoo_person *who, int width, int height, int dense) {
	return audience_new(home, desktop, who, who->name, true, true, visit, width, height, dense, false);
}

/* The desktops of a screen are numbered another way from now on, or (by 0)
 * the screen is going. Theirs is still the same one, or it has gone. */
void qoo_audience_renumber(struct qoo_output *output, int index, int by) {
	struct qoo_audience *audience;
	struct qoo_person *who; // (and where whoever has left would come back to)
	wl_list_for_each(who, &output->server->people, link) {
		if (by != 0 && !strcmp(who->was_on, output->wlr_output->name)) {
			if (by < 0 && who->was_at == index) {
				who->was_on[0] = '\0';
			} else if (who->was_at > index || (by > 0 && who->was_at == index)) {
				who->was_at += by;
			}
		}
	}
	wl_list_for_each(audience, &output->server->audiences, link) {
		if (audience->own) {
			qoo_own_renumber(audience, output, index, by);
			continue; // (it is where its cursor is)
		}
		if (audience->output != output) {
			continue;
		}
		if (by == 0 || (by < 0 && audience->desktop == index)) {
			audience->output = NULL;
			audience->lost = true; // (told once all is in its new place)
		} else if (audience->desktop > index || (by > 0 && audience->desktop == index)) {
			audience->desktop += by;
		}
	}
}

/* Everything has its new number: show those out who were on what has gone. */
void qoo_audiences_lost(struct qoo_server *server) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->lost) {
			audience->lost = false;
			settle(audience, true);
		}
	}
}

/* The screen has just been locked, and there is nothing to see for anybody. Of a
 * strict one, nobody is still being sent what there was. */
void qoo_audiences_locked(struct qoo_server *server) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->strict) {
			settle(audience, true);
		} else {
			struct watcher *watcher, *tmp;
			wl_list_for_each_safe(watcher, tmp, &audience->watchers, link) {
				if (!watcher->wake) continue;
				if (!watcher->client && !qoo_audience_present(audience)) {
					watcher_drop(watcher);
				} else {
					awake(watcher);
				}
			}
		}
	}
}

/* The one that is this person's; 0: they have none. (What an admin sees on a monitor is no
 * screen of theirs.) */
uint32_t qoo_audience_of(struct qoo_person *who) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &who->server->audiences, link) {
		if (audience->who == who && !audience->visiting) {
			return audience->id;
		}
	}
	return 0;
}

/* Is there one that is theirs in any way? Then they are not to go. */
bool qoo_audience_any(struct qoo_person *who) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &who->server->audiences, link) {
		if (audience->who == who) {
			return true;
		}
	}
	return false;
}

/* It was said what they may do (see qoo_access_after). */
void qoo_audience_settle(struct qoo_server *server, struct qoo_person *who, bool less) {
	struct qoo_audience *audience;
	bool any = false;
	wl_list_for_each(audience, &server->audiences, link) {
		if (audience->who == who) {
			settle(audience, less);
			any = true;
		}
	}
	if (any) {
		tell_owner(server);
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
	if (server->density_timer) wl_event_source_remove(server->density_timer);
}

/* A picture of what they see, as of now. (Not an older one, if this one
 * cannot be made.) */
struct qoo_shot_job *qoo_audience_shot(struct qoo_audience *audience,
		int most, const char *path, int *width, int *height, qoo_shot_done done, void *data) {
	if (!qoo_audience_present(audience)) {
		return NULL;
	}
	qoo_audience_prompt(audience->output, audience->desktop);
	struct wlr_box all = {0, 0, audience->width, audience->height}, taken;
	return qoo_shot_of(audience->server, audience->wlr_output, NULL, audience->shown, &all,
		NULL, NULL, most, path, false, &taken, width, height, done, data);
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
		struct qoo_toplevel *toplevel = item->sight == QOO_SEE ?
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
		if (item->use) {
			fputs("\"use\":true,", out);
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
		qoo_home_location(out, audience->output);
		fprintf(out, ",\"desktop\":%d", audience->desktop + 1);
	} else {
		fputs("null,\"desktop\":null", out);
	}
	fputs(",\"socket\":", out);
	qoo_json_string(out, audience->door ? audience->door : "");
	fprintf(out, ",\"input\":%s,\"paused\":%s,\"guest\":",
		audience->input ? "true" : "false", audience->paused ? "true" : "false");
	struct qoo_grant *grant = qoo_guest_grant(audience->server, audience->id);
	if (grant) {
		fprintf(out, "{\"cursor\":%u,\"share\":%u,\"paused\":%s}", grant->cursor,
			grant->id, grant->paused ? "true" : "false");
	} else {
		fputs("null", out);
	}
	if (can_sleep(audience)) fprintf(out, ",\"sleeping\":%s", sleeping(audience) ? "true" : "false");
	if (audience->coarse) fputs(",\"touch\":true", out);
	fprintf(out, ",\"bound\":%s,\"strict\":%s,\"watching\":%d,\"width\":%d,"
		"\"height\":%d,\"dense\":%d,\"others\":\"%s\",\"windows\":{",
		audience->keeper ? "true" : "false", audience->strict ? "true" : "false",
		wl_list_length(&audience->watchers), audience->width, audience->height,
		audience->dense, sight_name(audience->who->level));
	bool first = true;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &audience->server->toplevels, link) {
		enum qoo_level said = qoo_access_said(&toplevel->access, audience->who->id);
		if (said) {
			fprintf(out, "%s\"%u\":\"%s\"", first ? "" : ",", toplevel->id,
				sight_name(said));
			first = false;
		}
	}
	fprintf(out, "},\"person\":%u,\"own\":%s,\"on_monitor\":%s,\"waiting\":%s,\"cursor\":",
		audience->who->id, audience->own ? "true" : "false", audience->visiting ? "true" : "false",
		qoo_own_waits(audience) ? "true" : "false"); // (for a desktop open to them)
	fprintf(out, audience->cursor ? "%u}" : "null}",
		audience->cursor ? audience->cursor->id : 0);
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

void qoo_audience_close(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience) {
		audience_end(audience);
	}
}

static void leave(void *data) {
	struct qoo_server *server = data;
	struct qoo_audience *audience, *tmp;
	wl_list_for_each_safe(audience, tmp, &server->audiences, link) {
		if (audience->leaving) {
			audience_end(audience);
		}
	}
}

/* The same, said by somebody there, with the mouse or a key: their viewer is
 * being listened to at this moment, and is hung up on when that is done. */
void qoo_audience_leave(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience && !audience->leaving) {
		audience->leaving = true;
		wl_event_loop_add_idle(server->loop, leave, server);
	}
}

/* ---- for their guest (guest.c) --------------------------------------------- */

/* Whose guest is a program that makes a pointer or a keyboard? 0: nobody's. */
uint32_t qoo_audience_let_act(struct qoo_server *server, struct wl_client *client) {
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		struct watcher *watcher;
		wl_list_for_each(watcher, &audience->watchers, link) {
			if (watcher->client == client && audience->input) {
				return audience->id;
			}
		}
	}
	return 0;
}

struct qoo_person *qoo_audience_person(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	return audience ? audience->who : NULL;
}

/* A guest who is paused stays so when they go and come again, which is another
 * loan. */
void qoo_audience_set_paused(struct qoo_server *server, uint32_t id, bool paused) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience) {
		audience->paused = paused;
	}
}

bool qoo_audience_paused(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	return !audience || audience->paused;
}

const char *qoo_audience_name(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	return audience && audience->name[0] ? audience->name : "guest";
}

void qoo_audience_size(struct qoo_server *server, uint32_t id, int *width, int *height) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience) {
		*width = audience->width;
		*height = audience->height;
	}
}

/* The desktop they look at. False: it has gone. */
bool qoo_audience_place(struct qoo_server *server, uint32_t id,
		struct qoo_output **output, int *desktop) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (!audience || !audience->output) {
		return false;
	}
	*output = audience->output;
	*desktop = audience->desktop;
	return true;
}

/* A point of their picture: where on the desktop that is, or on the glass. */
static void point_of(struct qoo_audience *audience, bool glass, double px, double py,
		double *x, double *y) {
	struct own_view from = aim(audience, glass);
	*x = from.x + (px - audience->mx) / from.zoom;
	*y = from.y + (py - audience->my) / from.zoom;
}

/* The same as windows have it, whose places change when the people at the
 * screen move their view (see place_of). */
void qoo_audience_spot(struct qoo_server *server, uint32_t id, double px, double py,
		double *x, double *y) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	*x = *y = 0;
	if (audience && audience->output) {
		double gone_x, gone_y;
		qoo_plane_gone(audience->output, audience->desktop, &gone_x, &gone_y);
		point_of(audience, false, px, py, x, y);
		*x += audience->output->box.x - (int)gone_x;
		*y += audience->output->box.y - (int)gone_y;
	}
}

/* And as one of the windows has it: that may be on the glass. */
void qoo_audience_spot_for(struct qoo_server *server, uint32_t id,
		struct qoo_toplevel *toplevel, double px, double py, double *x, double *y) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience && audience->output && pinned(audience, toplevel)) {
		point_of(audience, true, px, py, x, y);
		*x += audience->output->box.x;
		*y += audience->output->box.y;
	} else {
		qoo_audience_spot(server, id, px, py, x, y);
	}
}

/* And among the parts of one window, wherever that is drawn. */
void qoo_audience_among(struct qoo_server *server, uint32_t id,
		struct qoo_toplevel *toplevel, double px, double py, double *x, double *y) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	*x = *y = 0;
	if (audience && audience->output) {
		struct wlr_box frame;
		int at_x, at_y;
		place_of(audience, toplevel, &frame);
		point_of(audience, pinned(audience, toplevel), px, py, x, y);
		wlr_scene_node_coords(&toplevel->tree->node, &at_x, &at_y);
		*x += at_x - frame.x;
		*y += at_y - frame.y;
	}
}

/* Is it in their picture, as things are, for them to do something with? */
bool qoo_audience_has(struct qoo_server *server, uint32_t id,
		struct qoo_toplevel *toplevel) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	return audience && audience->input && !server->locked && sees(audience, toplevel);
}

/* What is at a point of their picture: a part of a window they may use, or
 * something in the way of it, or nothing. */
void qoo_audience_at(struct qoo_server *server, uint32_t id, double px, double py,
		struct qoo_hit *hit) {
	*hit = (struct qoo_hit){0};
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (!audience) {
		return;
	}
	if (audience->dirty) {
		refresh(audience);
	}
	for (int i = audience->nitem - 1; i >= 0; i--) {
		struct item *item = &audience->item[i];
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, item->id);
		if (toplevel && item->mirror) {
			/* (A menu can stick out of its window.) */
			double x, y, sx, sy;
			qoo_audience_among(server, id, toplevel, px, py, &x, &y);
			struct wlr_scene_node *node =
				wlr_scene_node_at(&toplevel->surface_tree->node, x, y, &sx, &sy);
			struct wlr_scene_surface *surface = node &&
				node->type == WLR_SCENE_NODE_BUFFER ? wlr_scene_surface_try_from_buffer(
				wlr_scene_buffer_from_node(node)) : NULL;
			if (surface) {
				hit->part = QOO_HIT_BARRED;
				if (qoo_audience_has(server, id, toplevel) &&
						qoo_has(sight_of(audience, toplevel), QOO_USE)) {
					hit->part = QOO_HIT_SURFACE;
					hit->toplevel = toplevel;
					hit->surface = surface->surface;
					hit->node = node;
					hit->sx = sx;
					hit->sy = sy;
				}
				return;
			}
		}
		struct wlr_box spot = spot_of(audience, item);
		if (wlr_box_contains_point(&spot, px, py)) {
			hit->part = QOO_HIT_BARRED;
			return;
		}
	}
}

/* Their own pointer is in their picture. (Nobody else's is.) */
void qoo_audience_pointer(struct qoo_cursor *cursor) {
	struct qoo_audience *audience = qoo_audience_by_id(cursor->server, cursor->guest);
	if (audience && audience->own) {
		return; // (own.c)
	}
	if (!audience || !audience->pointer) {
		return;
	}
	int shape = qoo_cursor_drawn(cursor);
	struct wlr_buffer *image = cursor->images[shape];
	if (image && qoo_buffer_number(image) != audience->pointer_shown.number) {
		qoo_scene_set_buffer(audience->pointer, image);
		audience->pointer_shown.number = qoo_buffer_number(image);
	}
	qoo_audience_icon(audience, image ? cursor : NULL, &audience->carried,
		cursor->guest_x, cursor->guest_y);
	wlr_scene_node_set_enabled(&audience->pointer->node, image != NULL);
	wlr_scene_node_set_position(&audience->pointer->node,
		(int)cursor->guest_x - cursor->hot[shape][0],
		(int)cursor->guest_y - cursor->hot[shape][1]);
}

/* They have none any more. */
void qoo_audience_pointer_gone(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	if (audience && audience->pointer) {
		qoo_audience_icon(audience, NULL, &audience->carried, 0, 0);
		wlr_scene_buffer_set_buffer(audience->pointer, NULL);
		wlr_scene_node_set_enabled(&audience->pointer->node, false);
		audience->pointer_shown.number = 0;
	}
}

/* Their screen has another size from now on. Returns why not, or NULL. */
const char *qoo_audience_resize(struct qoo_audience *audience, int width, int height,
		int dense, bool coarse) {
	if (!qoo_view_room(audience->server, width * dense, height * dense, audience->wlr_output)) {
		return QOO_NO_ROOM;
	}
	if (!size_set(audience, width, height, dense)) {
		return "their screen could not be made that big";
	}
	qoo_audience_prompt(audience->output, audience->desktop);
	qoo_own_resize(audience, width, height, dense, coarse);
	wlr_scene_rect_set_size(audience->ground, width, height);
	qoo_audience_wallpaper(audience);
	return NULL;
}

/* ---- being told ------------------------------------------------------------- */

#define USAGE "usage: audience new|new-bound|new-strict [input=on] OUTPUT DESKTOP [NAME] | " \
	"audience new|new-bound screen=WIDTHxHEIGHT[@DENSE][+touch] NAME | " \
	"audience new|new-bound person=ID screen=WIDTHxHEIGHT[@DENSE][+touch] | " \
	"audience ID size WIDTHxHEIGHT[@DENSE][+touch] | " \
	"audience ID end | " \
	"audience ID window WINDOW|others hidden|box|shown|use | " \
	"audience ID view home|fit|X Y ZOOM | audience ID see"

/* "1280x800": as big as a screen can be. */
/* A number of up to five digits, and what comes after it. */
static bool size_part(const char **at, char after, int *value) {
	int digits = (int)strspn(*at, "0123456789");
	if (digits < 1 || digits > 5 || (*at)[digits] != after) {
		return false;
	}
	*value = atoi(*at);
	*at += digits + (after != '\0');
	return true;
}

static bool size_of(const char *word, int *width, int *height, int *dense, bool *coarse) {
	const char *suffix = strchr(word, '+');
	if (suffix && strcmp(suffix, "+touch")) return false;
	*coarse = suffix != NULL;
	char end = suffix ? '+' : '\0';
	*dense = 1;
	return size_part(&word, 'x', width) && (strchr(word, '@') ?
		size_part(&word, '@', height) && size_part(&word, end, dense) :
		size_part(&word, end, height)) && *dense >= 1 && *dense <= 3 &&
		*width >= 320 && *width <= 7680 / *dense &&
		*height >= 240 && *height <= 4320 / *dense;
}
#define SIZES "a screen is from 320x240 to 7680x4320, or WIDTHxHEIGHT@2 (or @3) with as " \
	"many times that in points"

/* A screen of their own for somebody who is known by that name from then on. If
 * they have one it is that one: they have come in twice. */
static const char *own_screen(struct qoo_server *server, bool bound, const char *size,
		const char *signed_as, const char *name, FILE *out) {
	int width, height, dense;
	bool coarse;
	if (!size_of(size, &width, &height, &dense, &coarse)) {
		return SIZES;
	}
	struct qoo_person *who;
	if (signed_as) { // (who has proved to be that: see signin.c)
		who = qoo_person_by_id(server, (uint32_t)strtoul(signed_as, NULL, 10));
		if (!who || !who->account[0] || who->entry != QOO_ENTRY_IN) {
			return "they have not been let in";
		}
	} else {
		/* (Two that differ only in what cannot be kept are not to be one person.) */
		char clean[sizeof(who->name)];
		qoo_person_clean(clean, sizeof(clean), name);
		if (!clean[0] || strcmp(clean, name)) {
			return QOO_NO_NAME;
		}
		who = qoo_person_known(server, name, false);
		if (!who) {
			return "too many people are known here: one has to be forgotten first (see people)";
		} else if (who->account[0]) {
			return "That name is somebody's who signs in. Choose another one.";
		}
	}
	struct qoo_audience *audience = qoo_audience_by_id(server, qoo_audience_of(who));
	bool there = audience != NULL;
	if (!audience) {
		/* Where they were; or what the main screen shows, if that is for them;
		 * or the first that is. (Of the screens, the one there was first.) */
		bool first = !qoo_home_of(who);
		struct qoo_output *home = qoo_home_make(who);
		if (!home) return "A home could not be made.";
		struct qoo_output *output, *on = first ? home :
			who->was_on[0] ? qoo_place_by_name(server, who->was_on) : NULL;
		int desktop = first ? 0 : who->was_at;
		struct qoo_output *any = NULL;
		if (!on || wlr_box_empty(&on->box) || desktop >= on->ndesktops ||
				qoo_level_on(who, on, desktop, NULL) <= QOO_NOTHING) {
			on = NULL;
			desktop = -1;
		}
		wl_list_for_each_reverse(output, &server->outputs, link) {
			any = any || wlr_box_empty(&output->box) ? any : output;
			for (int i = -1; i < output->ndesktops && desktop < 0; i++) {
				int d = i < 0 ? qoo_output_front(output) : i;
				if (!wlr_box_empty(&output->box) && output->desktop_owner[d] != QOO_VISIT &&
						qoo_level_on(who, output, d, NULL) > QOO_NOTHING) {
					on = output;
					desktop = d;
				}
			}
		}
		if (!on && qoo_desktop_open_to_person(home, 0, who)) {
			on = home;
			desktop = 0;
		}
		if (!on && any) { // (none is: they wait where the screen is, and see nothing)
			on = any;
			desktop = qoo_output_front(any);
		}
		audience = on ? audience_new(on, desktop, who, who->name, true, true, NULL, width,
			height, dense, coarse) : NULL;
		if (!audience) {
			return !on ? "there is no screen now" : server->view_no_room ?
				QOO_NO_ROOM : "a picture for them could not be made";
		}
		qoo_homes_say(server, audience->cursor);
		audience->keeper = bound ? server->ipc_current : NULL;
		watchers_changed(audience);
	}
	fprintf(out, "{\"ok\":true,\"joined\":%s,", there ? "true" : "false");
	if (bound && qoo_own_home_hint(audience)) fputs("\"home_hint\":true,", out);
	fputs("\"audience\":", out);
	write_audience(audience, out);
	fputc('}', out);
	qoo_panel_update(server);
	return NULL;
}

/* Why not, or NULL when it is done and answered. */
const char *qoo_audience_command(struct qoo_server *server, char *rest, FILE *out) {
	char *which = qoo_next_word(&rest);
	bool strict = !strcmp(which, "new-strict");
	if (strict || !strcmp(which, "new") || !strcmp(which, "new-bound")) {
		char *word = qoo_next_word(&rest);
		/* (Before the size, and so never what somebody typed as their name.) */
		const char *signed_as = !strncmp(word, "person=", 7) ? word + 7 : NULL;
		word = signed_as ? qoo_next_word(&rest) : word;
		if (!strncmp(word, "screen=", 7)) {
			while (*rest == ' ') rest++;
			return own_screen(server, which[3], word + 7, signed_as, rest, out);
		} else if (signed_as) {
			return USAGE;
		}
		bool input = !strcmp(word, "input=on");
		if (input || !strcmp(word, "input=off")) {
			word = qoo_next_word(&rest);
		}
		struct qoo_output *output = qoo_output_by_name(server, word);
		int desktop = atoi(qoo_next_word(&rest)) - 1;
		if (!output || wlr_box_empty(&output->box) || desktop < 0 ||
				desktop >= output->ndesktops) {
			return USAGE;
		}
		while (*rest == ' ') rest++;
		/* (Nothing is open to them but what is said to be.) */
		struct qoo_person *who = qoo_person_new(server, rest[0] ? rest : "guest");
		who->outside = true;
		who->level = QOO_NOTHING;
		who->most = input ? QOO_USE | QOO_OPEN : QOO_SEE;
		struct qoo_audience *audience = audience_new(output, desktop, who, rest, input,
			false, NULL, output->box.width, output->box.height, 1, false);
		if (!audience) {
			return server->view_no_room ? QOO_NO_ROOM :
				"a picture for them could not be made";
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
	if (!strcmp(what, "viewer")) {
		return viewer(audience, rest, out);
	} else if (!strcmp(what, "see")) {
		write_seen(audience, out);
		return NULL;
	} else if (!strcmp(what, "end")) {
		audience_end(audience);
	} else if (!strcmp(what, "size")) {
		int width, height, dense;
		bool coarse;
		if (!audience->own || !size_of(qoo_next_word(&rest), &width, &height, &dense, &coarse)) {
			return audience->own ? SIZES : "theirs is as big as the screen it is a picture of";
		}
		const char *why = audience->visiting ? "that is as big as the monitor it is on" :
			qoo_audience_resize(audience, width, height, dense, coarse);
		if (why) {
			return why;
		}
	} else if (!strcmp(what, "window")) {
		char *window = qoo_next_word(&rest), *how = qoo_next_word(&rest);
		int sight = !strcmp(how, "hidden") ? QOO_NOTHING : !strcmp(how, "shown") ? QOO_SEE :
			qoo_level_by_name(how);
		if (sight <= QOO_UNSAID || !strcmp(how, "nothing") || !strcmp(how, "see")) {
			return USAGE;
		}
		bool others = !strcmp(window, "others");
		struct qoo_toplevel *toplevel = others ? NULL :
			qoo_toplevel_by_id(server, (uint32_t)atoi(window));
		if (sight > QOO_SEE && !audience->input) {
			return "they only look: an audience that may use windows is made with input=on";
		} else if (others && sight > QOO_SEE && audience->who->outside) {
			return "that is said of one window at a time: new ones are never theirs "
				"to use from the start";
		} else if (others) {
			qoo_person_level(audience->who, (enum qoo_level)sight);
		} else if (!toplevel || !toplevel->mapped) {
			return "no such window";
		} else if (!qoo_window_say(toplevel, audience->who->id, (enum qoo_level)sight)) {
			return "something was said of too many there already";
		}
		/* (At once: when this is answered, that is what there is to see.) */
		if (audience->behind || !audience->door) {
			return "that is so from now on, but their picture could not be made yet";
		}
	} else if (!strcmp(what, "view")) {
		char *how = qoo_next_word(&rest);
		double x, y, zoom;
		if (audience->own) {
			return "where they look is theirs to say (see: view CURSOR)";
		} else if (!strcmp(how, "home")) {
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
		qoo_guest_look(server, audience->id); // (they point at something else now)
	} else {
		return USAGE;
	}
	fputs("{\"ok\":true}", out);
	return NULL;
}
