/*
 * Notifications. qoo is the desktop's notification service
 * (org.freedesktop.Notifications on the session bus), so `notify-send` and
 * every app that uses libnotify shows up here. Each notification is tinted
 * with the colour of the cursor whose program sent it and appears on that
 * cursor's screen.
 *
 * Without a session bus the service is simply absent; notifications sent
 * through the control socket still work.
 */
#include <glib.h>
#include <linux/input-event-codes.h>
#include <math.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/types/wlr_xdg_activation_v1.h>
#ifdef HAVE_SDBUS
#include <systemd/sd-bus.h>
#endif

#include "qoo.h"
#include "audience.h"
#include "sound.h"

#define TOAST_GAP 8
#define TOAST_MARGIN 12
#define TOAST_VISIBLE 4       // per screen; the rest wait their turn
#define TOAST_DEFAULT_MS 6000
#define NOTICE_PRESS_MS 5000  // how long the app can take to choose its window
#define MOVED_MS 10000 // (there is something to choose)
#define TOAST_MOST 60         // kept at once, across all screens

/* A question has two buttons, and takes no click in its first moments where
 * it is: it may have come up under a pointer that was about to press on
 * something else. */
#define QUESTION_LINES 14
#define QUESTION_SETTLE_MS 500

struct toast {
	struct wl_list link; // qoo_notify.toasts, oldest first
	struct qoo_notify *notify;
	uint32_t id;
	uint64_t version;
	uint64_t client; // the sending connection, if known, as in its history entry
	uint32_t last_opening;
	char *app, *icon, *summary, *body;
	uint32_t cursor_id;
	uint32_t source; // cursor serial, as its number may be used again
	float color[4];
	bool has_color;
	bool default_action;
	char *opens; // qoo's own: a file that a click on it opens
	cairo_surface_t *picture; // ... and that in small, in place of an icon
	bool question; // qoo's own (qoo_notify_ask): with buttons to answer it,
	struct qoo_toplevel *move; // only while drawing or pressing a private move card
	int button_h;
	bool signin; // the question at the door, also a way to People on an admin’s own screen
	bool window_request; // ... for a window: what that is called is not for everybody
	char *about;   // whom it is about (or NULL), whose letter it has,
	char no[24], yes[24]; // and what is on the buttons
	uint32_t there_since; // when it came to where it is, as big as it is
	struct wlr_box there;
	int timeout_ms; // 0: stays until dismissed
	int unread_ms, reading_ms; // remaining time out of sight and in sight
	uint32_t since;
	bool reading;
	struct qoo_output *output;
	struct wl_event_source *timer;
	struct wlr_scene_buffer *node;
	struct wlr_box box;
	bool shown;
	bool off_monitor; // never fall back to a monitor, even after the sender goes
	bool urgent; // it cannot wait: its app says so, or qoo answers somebody
	bool quiet;  // whoever it is for does not want to be disturbed: only in their list
	bool banner_expired; // the card went away, but the app asked us to keep the action
	pid_t self; // the program that said it of itself (qoo_notify_self), or 0
	struct notify_bus *bus; // where it came from; NULL: the control socket
#ifdef HAVE_SDBUS
	sd_bus_track *sender; // the app listening for the default action, until it leaves
#endif
};

/*
 * A message bus qoo answers notifications on. Usually just the session bus;
 * a container of apps has a bus of its own, which qoo joins as well
 * (`qooctl notify-bus`).
 */
struct notify_bus {
	struct wl_list link;
	struct qoo_notify *notify;
#ifdef HAVE_SDBUS
	sd_bus *bus;
#endif
	struct wl_event_source *source;
	char *path;       // NULL for the session bus
	bool foreign_pids; // its process ids are another namespace's: not ours to read
};

struct qoo_notify {
	struct qoo_server *server;
	struct wl_list toasts;
	struct wl_list buses;
	uint32_t next_id;
	uint64_t version;
};

enum close_reason {
	CLOSE_EXPIRED = 1,
	CLOSE_DISMISSED = 2,
	CLOSE_REQUESTED = 3,
};

static void notify_layout(struct qoo_notify *notify);
static void banners_changed(struct qoo_server *server, struct toast *arrival);

/* ---- drawing ----------------------------------------------------------- */

static struct qoo_output *toast_output(struct toast *toast);

/* As wide as they are, or as there is room for. */
static int toast_width(struct toast *toast) {
	struct qoo_output *output = toast_output(toast);
	int room = output ? output->usable.width - 2 * TOAST_MARGIN : 0;
	return room <= 0 || room > TOAST_WIDTH ? TOAST_WIDTH : room < 200 ? 200 : room;
}

/* Where a question's buttons are, from its corner: 0 to refuse, 1 to allow. */
static struct wlr_box question_button(struct toast *toast, int which) {
	const int pad = 12, gap = 8, width = (toast->box.width - 2 * pad - 4 - gap) / 2;
	if (toast->move && !toast->yes[0]) {
		return (struct wlr_box){pad + 4, toast->box.height - pad - toast->button_h,
			which ? 0 : 2 * width + gap, toast->button_h};
	}
	return (struct wlr_box){pad + 4 + which * (width + gap),
		toast->box.height - pad - toast->button_h, width, toast->button_h};
}

static int button_height(struct toast *toast) {
	struct qoo_output *output = toast_output(toast);
	return output && qoo_phone_area(&output->usable) ? 40 : 30;
}

/* Twice as fine as it is there, for screens that show that. */
static void picture_draw(cairo_t *cr, cairo_surface_t *picture, double x, double y) {
	double w = cairo_image_surface_get_width(picture) / 2.0;
	double h = cairo_image_surface_get_height(picture) / 2.0;
	x += (QOO_SMALL_W / 2 - w) / 2;
	y += (QOO_SMALL_H / 2 - h) / 2;
	cairo_save(cr);
	qoo_rounded_rect(cr, x, y, w, h, fmin(3, fmin(w, h) / 2));
	cairo_clip_preserve(cr);
	cairo_save(cr);
	cairo_translate(cr, x, y);
	cairo_scale(cr, 0.5, 0.5);
	cairo_set_source_surface(cr, picture, 0, 0);
	cairo_paint(cr);
	cairo_restore(cr);
	cairo_set_source_rgba(cr, 1, 1, 1, 0.25);
	cairo_set_line_width(cr, 1);
	cairo_stroke(cr);
	cairo_restore(cr);
}

static void toast_draw(struct toast *toast, int wide, double scale, bool show_open) {
	const int pad = 12, icon = toast->picture ? QOO_SMALL_H / 2 : 32;
	int text_x = pad + 4 + (toast->picture ? QOO_SMALL_W / 2 : icon) + 10;
	int text_w = wide - text_x - pad - (toast->move ? 32 : 0);
	bool has_app = toast->app && toast->app[0];
	bool has_body = toast->body && toast->body[0];
	/* (A question is shown whole: nothing that is being agreed to may be
	 * behind an ellipsis.) */
	int lines = toast->question ? QUESTION_LINES : 4;
	int tw, app_w = 0, app_h = 0, summary_h = 0, body_h = 0;
	if (has_app) {
		qoo_text_size("Sans 8", toast->app, text_w, &app_w, &app_h);
	}
	qoo_text_size("Sans Bold 10", toast->summary, text_w, &tw, &summary_h);
	if (has_body) {
		body_h = qoo_text_block(NULL, "Sans 9", toast->body, 0, 0, text_w, lines, NULL);
	}
	int text_h = app_h + (has_app ? 2 : 0) + summary_h + (has_body ? 3 + body_h : 0);
	if (!toast->move) toast->button_h = toast->question ? button_height(toast) : 0;
	int height = (text_h > icon ? text_h : icon) + 2 * pad +
		(toast->question ? toast->button_h + pad : 0);

	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(scale, wide, height, &buffer);
	if (!cr) {
		return;
	}
	qoo_card(cr, 0, 0, wide, height, QOO_CARD);
	/* Whose it is: a bar in the sending cursor's colour. */
	qoo_rounded_rect(cr, 6, 8, 4, height - 16, 2);
	if (toast->has_color) {
		cairo_set_source_rgba(cr, toast->color[0], toast->color[1],
			toast->color[2], 1.0);
	} else {
		cairo_set_source_rgba(cr, 1, 1, 1, 0.22);
	}
	cairo_fill(cr);

	if (toast->picture) picture_draw(cr, toast->picture, pad + 4, pad);
	else if (toast->move) qoo_window_icon(cr, toast->move, pad + 4, pad, icon);
	else qoo_icon_draw(cr, toast->icon, has_app ? toast->app :
		toast->about ? toast->about : toast->summary,
		pad + 4, pad, icon);

	const float dim[4] = {0.62f, 0.65f, 0.72f, 1.0f};
	const float white[4] = {0.95f, 0.96f, 0.98f, 1.0f};
	const float soft[4] = {0.80f, 0.82f, 0.87f, 1.0f};
	int y = pad + ((text_h < icon) ? (icon - text_h) / 2 : 0);
	if (has_app) {
		int room = text_w;
		if (show_open) {
			int w, h;
			qoo_text_size("Sans Bold 8", "Open", 0, &w, &h);
			if (app_w + pad + w <= room) {
				qoo_text_draw(cr, "Sans Bold 8", "Open", text_x + room - w, y, 0, white);
				room -= pad + w;
			}
		}
		qoo_text_draw(cr, "Sans 8", toast->app, text_x, y, room, dim);
		y += app_h + 2;
	}
	qoo_text_draw(cr, "Sans Bold 10", toast->summary, text_x, y, text_w, white);
	y += summary_h + 3;
	if (has_body) {
		qoo_text_block(cr, "Sans 9", toast->body, text_x, y, text_w, lines, soft);
	}
	if (toast->move) qoo_text_draw(cr, "Sans 14", "×", wide - 29, 7, 24, soft);
	toast->box.width = wide;
	toast->box.height = height;
	for (int i = 0; toast->question && i < 2; i++) {
		struct wlr_box box = question_button(toast, i);
		if (!box.width) continue;
		const char *label = i ? toast->yes : toast->no;
		int th;
		qoo_rounded_rect(cr, box.x + 0.5, box.y + 0.5, box.width - 1,
			box.height - 1, 7);
		if (i) {
			cairo_set_source_rgba(cr, 0.27, 0.49, 0.93, 1);
		} else {
			cairo_set_source_rgba(cr, 1, 1, 1, 0.09);
		}
		cairo_fill(cr);
		qoo_text_size("Sans Bold 9", label, box.width, &tw, &th);
		qoo_text_draw(cr, "Sans Bold 9", label, box.x + (box.width - tw) / 2,
			box.y + (box.height - th) / 2, box.width, white);
	}
	qoo_canvas_end(cr);

	qoo_scene_set_buffer(toast->node, buffer);
	wlr_buffer_drop(buffer);
}

static void toast_render(struct toast *toast) {
	if (!toast->off_monitor) toast_draw(toast, toast_width(toast), 1, false);
}

/* The screen a toast belongs on, if that screen is still around. */
static struct qoo_output *toast_output(struct toast *toast) {
	if (toast->off_monitor) return NULL;
	struct qoo_server *server = toast->notify->server;
	struct qoo_output *output, *last = NULL;
	wl_list_for_each(output, &server->outputs, link) {
		if (!qoo_output_enabled(output)) {
			continue;
		}
		if (output == toast->output) {
			return output;
		}
		last = output; // (the list is newest first: this ends on the oldest)
	}
	return last;
}

/* Give a question its whole reading time. Also give up after that much time
 * out of sight in all, so one that never fits cannot hold up the next. */
static void question_visible(struct toast *toast, bool visible) {
	if (!toast->question || toast->timeout_ms <= 0 || visible == toast->reading) {
		return;
	}
	uint32_t now = qoo_now_msec();
	int *left = toast->reading ? &toast->reading_ms : &toast->unread_ms;
	uint32_t used = now - toast->since;
	if (used >= (uint32_t)*left) {
		return; // the timer is due already
	}
	*left -= (int)used;
	toast->reading = visible;
	toast->since = now;
	if (visible) {
		toast->there_since = now;
	}
	wl_event_source_timer_update(toast->timer, visible ? toast->reading_ms : toast->unread_ms);
}

/* Count where it actually was, even if its cursor or screen has gone. */
static void changed_at(struct toast *toast, const struct wlr_box *box) {
	struct qoo_server *server = toast->notify->server;
	struct qoo_output *output;
	struct wlr_box part;
	if (server->locked) {
		return;
	}
	wl_list_for_each(output, &server->outputs, link) {
		if (!output->going && wlr_box_intersection(&part, &output->box, box)) {
			qoo_arrange_changed(server, output);
		}
	}
}

static bool can_answer(struct qoo_cursor *cursor) {
	return !cursor->guest && qoo_cursor_admin(cursor) &&
		!qoo_grant_for_cursor(cursor->server, cursor->id);
}

/* A viewer may have left their cursor behind. Count the mice and keyboards at this
 * monitor, including a viewer's, but not those on screens of their own. With nobody
 * there, leave the question up as usual for whoever comes to the machine. */
static bool hide_questions(struct qoo_output *output) {
	bool somebody = false, admin = false;
	struct qoo_device *device;
	wl_list_for_each(device, &output->server->devices, link) {
		struct qoo_cursor *cursor = device->cursor;
		if (device->synthetic || !cursor || cursor->guest || qoo_cursor_output(cursor) != output) {
			continue;
		}
		cursor->question_screen = output->serial;
		admin = admin || can_answer(cursor);
		somebody = true;
	}
	return somebody && !admin;
}

static bool has_question(struct qoo_notify *notify) {
	if (!notify || wl_list_empty(&notify->toasts)) return false;
	struct toast *first = wl_container_of(notify->toasts.next, first, link);
	return first->question; // questions are always first
}

/* A device came or went, a cursor changed hands, or a pointer crossed to another
 * monitor. Leave the layout alone on ordinary motion. */
void qoo_notify_people(struct qoo_server *server, struct qoo_cursor *moved) {
	if (!moved) {
		qoo_cliplink_follow(server);
	}
	if (!has_question(server->notify)) return;
	if (moved) {
		if (server->outputs.next == server->outputs.prev) return;
		struct qoo_output *at = qoo_cursor_output(moved);
		if (!at || moved->question_screen == at->serial || !qoo_cursor_has_devices(moved)) return;
	}
	notify_layout(server->notify);
}

static void notify_layout(struct qoo_notify *notify) {
	struct qoo_server *server = notify->server;
	struct qoo_output *output;
	struct toast *toast;
	wl_list_for_each(toast, &notify->toasts, link) {
		if (!toast_output(toast)) {
			question_visible(toast, false);
			wlr_scene_node_set_enabled(&toast->node->node, false);
		}
	}
	wl_list_for_each(output, &server->outputs, link) {
		bool hide = has_question(notify) && hide_questions(output);
		struct wlr_box area = output->usable;
		int y = area.y + TOAST_MARGIN, shown = 0;
		wl_list_for_each(toast, &notify->toasts, link) {
			if (toast_output(toast) != output) {
				continue;
			}
			if (toast->box.width != toast_width(toast) ||
					(toast->question && toast->button_h != button_height(toast))) {
				toast_render(toast); // (it is on another screen, or that has another size)
			}
			bool was = toast->node->node.enabled;
			bool fits = !toast->quiet && area.width > 0 && shown < TOAST_VISIBLE &&
				(!toast->question || area.width >= toast->box.width + 2 * TOAST_MARGIN) &&
				y + toast->box.height <= area.y + area.height;
			/* Absence alone buys no extra time. A lock or lack of room still does.
			 * A hidden card takes neither a place in the stack nor a press. */
			question_visible(toast, fits && !server->locked);
			if (toast->question && hide) fits = false;
			if (fits) {
				toast->box.x = area.x + area.width - toast->box.width - TOAST_MARGIN;
				toast->box.y = y;
				/* (Made narrower, a question has one answer where the other was: what
				 * is on its way to that is no answer.) */
				if (!was || !wlr_box_equal(&toast->box, &toast->there)) {
					if (was) {
						changed_at(toast, &toast->there);
					}
					changed_at(toast, &toast->box);
					toast->there_since = qoo_now_msec();
					toast->there = toast->box;
				} else if (!toast->shown) {
					changed_at(toast, &toast->box); // replaced in place
				}
				/* (It comes in from the side it is at, and makes room for others. If there
				 * is a screen on that side it is not on it meanwhile.) */
				struct qoo_output *beside = qoo_output_at(server, area.x + area.width + 1,
					toast->box.y);
				qoo_glide(output, toast->node, toast->box.x, toast->box.y, !was,
					beside && beside != output ? TOAST_MARGIN : 28, 0);
				y += toast->box.height + TOAST_GAP;
				shown++;
				if (!toast->shown && toast->timeout_ms > 0 && !toast->question) {
					/* The clock starts when it can actually be read. */
					wl_event_source_timer_update(toast->timer, toast->timeout_ms);
				}
			} else if (was) {
				changed_at(toast, &toast->there);
			}
			toast->shown = toast->shown || fits;
			wlr_scene_node_set_enabled(&toast->node->node, fits);
			qoo_lift(toast->node, QOO_SHADE_HIGH, QOO_CARD, output->usable.y);
		}
	}
}

/* Screens changed, or the drawing scale did. */
void qoo_notify_relayout(struct qoo_server *server, bool redraw) {
	struct qoo_notify *notify = server->notify;
	if (!notify) {
		return;
	}
	if (redraw) {
		struct toast *toast;
		wl_list_for_each(toast, &notify->toasts, link) {
			toast_render(toast);
		}
	}
	notify_layout(notify);
}

/* ---- D-Bus signals ----------------------------------------------------- */

static void notify_emit_closed(struct notify_bus *bus, uint32_t id,
		uint32_t reason) {
#ifdef HAVE_SDBUS
	if (bus) {
		sd_bus_emit_signal(bus->bus, "/org/freedesktop/Notifications",
			"org.freedesktop.Notifications", "NotificationClosed", "uu", id,
			reason);
		/* (What does not go out at once goes when there is room: notify_bus_ready.) */
		wl_event_source_fd_update(bus->source, WL_EVENT_READABLE | WL_EVENT_WRITABLE);
	}
#endif
}

static void notify_emit_action(struct notify_bus *bus, uint32_t id) {
#ifdef HAVE_SDBUS
	if (bus) {
		sd_bus_emit_signal(bus->bus, "/org/freedesktop/Notifications",
			"org.freedesktop.Notifications", "ActionInvoked", "us", id,
			"default");
		wl_event_source_fd_update(bus->source, WL_EVENT_READABLE | WL_EVENT_WRITABLE);
	}
#endif
}

/* ---- toasts ------------------------------------------------------------ */

static void toast_destroy(struct toast *toast, enum close_reason reason) {
	struct qoo_notify *notify = toast->notify;
	struct notify_bus *bus = toast->bus;
	uint32_t id = toast->id;
	bool window_request = toast->window_request;
	if (toast->node->node.enabled) {
		changed_at(toast, &toast->there);
		qoo_fade_out(toast_output(toast), toast->node);
	}
	wl_list_remove(&toast->link);
	wl_event_source_remove(toast->timer);
	wlr_scene_node_destroy(&toast->node->node);
	free(toast->app);
	free(toast->icon);
	free(toast->summary);
	free(toast->body);
#ifdef HAVE_SDBUS
	sd_bus_track_unref(toast->sender);
#endif
	free(toast->about);
	free(toast->opens);
	if (toast->picture) {
		cairo_surface_destroy(toast->picture);
	}
	free(toast);
	if (window_request) {
		qoo_window_answer(notify->server, id, false);
	}
	qoo_grant_ask_closed(notify->server, id);
	qoo_signin_closed(notify->server, id);
	qoo_screen_closed(notify->server, id);
	notify_emit_closed(bus, id, reason);
	notify_layout(notify);
	banners_changed(notify->server, NULL);
	qoo_notices_changed(notify->server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &notify->server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

static int toast_expire(void *data) {
	struct toast *t = data;
	if ((t->off_monitor || t->quiet) && !t->timeout_ms) {
		t->banner_expired = true;
		banners_changed(t->notify->server, NULL);
	} else {
		toast_destroy(t, CLOSE_EXPIRED);
	}
	return 0;
}

static struct toast *toast_by_id(struct qoo_notify *notify, uint32_t id) {
	struct toast *toast;
	wl_list_for_each(toast, &notify->toasts, link) {
		if (toast->id == id) {
			return toast;
		}
	}
	return NULL;
}

/* Bodies may carry simple markup (<b>, <a href>, &amp;): show plain text. */
static char *plain_text(const char *in) {
	static const struct { const char *entity; char ch; } entities[] = {
		{"&amp;", '&'}, {"&lt;", '<'}, {"&gt;", '>'}, {"&quot;", '"'},
		{"&apos;", '\''},
	};
	char *out = malloc(strlen(in) + 1), *o = out;
	for (const char *p = in; *p;) {
		if (*p == '<') {
			const char *end = strchr(p, '>');
			if (end && end - p < 200 && (p[1] == '/' ||
					(p[1] >= 'a' && p[1] <= 'z') || (p[1] >= 'A' && p[1] <= 'Z'))) {
				p = end + 1;
				continue;
			}
		} else if (*p == '&') {
			bool matched = false;
			for (size_t i = 0; i < sizeof(entities) / sizeof(entities[0]); i++) {
				size_t len = strlen(entities[i].entity);
				if (!strncmp(p, entities[i].entity, len)) {
					*o++ = entities[i].ch;
					p += len;
					matched = true;
					break;
				}
			}
			if (matched) {
				continue;
			}
		}
		*o++ = *p++;
	}
	*o = '\0';
	return out;
}

/* What an app sent, up to a length anybody would read. */
static char *clamped(const char *text, size_t most) {
	size_t size = strnlen(text ? text : "", most) + 1;
	char *copy = malloc(size);
	qoo_text_copy(copy, size, text);
	return copy;
}

/* A person keeps their own copies. No client, cursor, window or output
 * pointer outlives the event. An id can be replaced while still live. */
struct notice_place {
	uint32_t output;
	int desktop;
	bool home;
};

struct notice_target {
	bool gone;
	struct qoo_toplevel *only;
};

struct notice {
	uint64_t version;
	uint32_t id, last_opening, agent;
	bool go; // it is about its place
	bool ended; // keep only the subject's ID for replacement, no name or action
	uint32_t window; // a particular opening, without any of the app's other windows
	enum qoo_level level; // a sharing update only makes sense while this is current
	uint64_t client;
	time_t when;
	struct notice_place *places;
	int nplaces;
	bool seen; // they have pressed its card, or put it away
	char icon[256]; // as its card had, and what it goes by without one:
	char name[64];
	char text[2416]; // clamped app, summary and body, with separators
};

struct qoo_history {
	int count;
	uint64_t opened; // through this version, including an empty list
	struct notice recent[QOO_RECENT]; // newest first
};

/* Is there a history of theirs? What comes while the screen is locked is kept in it. */
static bool keeps(struct qoo_cursor *by) {
	/* Lending an existing cursor does not lend its person's history. */
	return by && (!by->guest || by->own) && (!qoo_lent(by) || by->who->agent);
}

/* And may anything of it be read or changed now? */
static bool personal(struct qoo_cursor *by) {
	return keeps(by) && !by->server->locked;
}

void qoo_history_free(struct qoo_history *h) {
	for (int i = 0; h && i < h->count; i++) {
		free(h->recent[i].places);
	}
	free(h);
}

static bool allowed_here(struct qoo_cursor *by, const struct notice_place *place,
		bool direct, bool act) {
	struct qoo_output *out;
	struct wl_list *places = place->home ? &by->server->homes : &by->server->outputs;
	wl_list_for_each(out, places, link) {
		if (out->serial != place->output) {
			continue;
		}
		/* Even an admin's monitor is shared. A home is read only on a
		 * screen of one's own or by an agent lent in that home. */
		if (out->home && (!qoo_home_owner(out) || (!by->own && by->fence != out))) {
			return false;
		}
		int d = place->desktop;
		if (out->going || wlr_box_empty(&out->box) || !qoo_desktop_named_to(out, d, by) ||
				!qoo_has(qoo_level_on(by->who, out, d, NULL), act ? QOO_USE : QOO_SEE)) {
			return false;
		}
		/* A message to one cursor, with no window. On a shared monitor
		 * keep the names of private desktops off other desktops too. */
		if (direct && !by->own && (out != qoo_cursor_output(by) || d != out->desktop)) {
			struct qoo_access *access = qoo_desktop_access(out, d);
			if (!access || qoo_access_counts(by->server, access) || out->desktop_owner[d]) {
				return false;
			}
			struct qoo_person *who;
			wl_list_for_each(who, &by->server->people, link) {
				if (who->seat && qoo_level_on(who, out, d, NULL) < QOO_SEE) {
					return false;
				}
			}
		}
		return true;
	}
	return false;
}

/* That they may come to somebody's own desktop is told for as long as they may: also if
 * they may do no more there than open their own apps, or see that something is there. */
static struct qoo_output *invited(struct qoo_cursor *by, const struct notice *n) {
	const struct notice_place *place = n->places;
	struct qoo_output *out;
	struct wl_list *places = place->home ? &by->server->homes : &by->server->outputs;
	wl_list_for_each(out, places, link) {
		if (out->serial == place->output && by->own && (!out->home || qoo_home_owner(out)) &&
				qoo_desktop_named_to(out, place->desktop, by) &&
				(!n->level || n->level == qoo_level_on(by->who, out, place->desktop, NULL))) {
			return out;
		}
	}
	return NULL;
}

/* The sender identified a client. Every mapped window must be
 * readable, even one that opened later. Only an opening that existed
 * at arrival can keep the message alive or be visited from it. */
static bool client_visible(struct qoo_cursor *by, uint64_t client, uint32_t last_opening,
		bool act, struct notice_target *target) {
	if (!client) return true;
	struct qoo_toplevel *w, *original = NULL;
	int count = 0;
	wl_list_for_each(w, &by->server->toplevels, link) {
		if (!w->mapped || !w->cseat || w->cseat->notice_client != client) continue;
		if (!qoo_may_find(by, w) || (act && !qoo_may_use(by, w)) ||
				((w->loan || w->cseat->door) && w->opened_by != by->who->id)) {
			return false;
		}
		count++;
		if ((int32_t)(last_opening - w->opening) >= 0) original = w;
	}
	if (target) {
		target->gone = !original;
		target->only = count == 1 ? original : NULL;
	}
	return original != NULL;
}

/* Is it for them, whether or not the screen is locked at the moment? */
static bool is_for(struct qoo_cursor *by, const struct notice *n, bool act,
		struct notice_target *target) {
	if (!keeps(by) || n->agent != (by->who->agent ? by->serial : 0)) {
		return false;
	} else if (n->ended) {
		return by->own;
	} else if (n->go) {
		return invited(by, n) != NULL;
	} else if (n->window) {
		struct qoo_toplevel *w = qoo_toplevel_by_id(by->server, n->window);
		if (!by->own || !w || w->opening != n->last_opening || !qoo_may_find(by, w) ||
				n->level != qoo_level_of(by->who, w, NULL)) return false;
		if (target) target->only = w;
		return true;
	}
	for (int i = 0; i < n->nplaces; i++) {
		if (!allowed_here(by, &n->places[i], !n->client, act)) return false;
	}
	return client_visible(by, n->client, n->last_opening, act, target);
}

static bool readable(struct qoo_cursor *by, const struct notice *n, bool act,
		struct notice_target *target) {
	return personal(by) && is_for(by, n, act, target);
}

static void drop_notice(struct qoo_history *h, int i) {
	free(h->recent[i].places);
	h->count--;
	memmove(h->recent + i, h->recent + i + 1, (size_t)(h->count - i) * sizeof(*h->recent));
	h->recent[h->count] = (struct notice){0};
}

static void forget_version(struct qoo_server *server, uint64_t version) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		struct qoo_history *h = who->history;
		for (int i = 0; h && i < h->count; i++) {
			if (h->recent[i].version == version) {
				drop_notice(h, i);
				qoo_panel_notices(qoo_person_cursor(who));
				break;
			}
		}
	}
}

/* One more for a person, before the others. It takes `n->places` over. */
static void keep(struct qoo_person *who, const struct notice *n) {
	struct qoo_history *h = who->history;
	if (!h) {
		h = who->history = calloc(1, sizeof(*h));
	}
	if (!h) {
		free(n->places);
		return;
	}
	if (h->count == QOO_RECENT) {
		free(h->recent[h->count - 1].places);
	} else {
		h->count++;
	}
	memmove(h->recent + 1, h->recent, (size_t)(h->count - 1) * sizeof(*n));
	h->recent[0] = *n;
	qoo_panel_notices(qoo_person_cursor(who));
}

/* What is before it in the list. (A picture whose name is longer than anybody's is left out:
 * it has a letter then.) */
static void picture_of(struct notice *n, const struct toast *toast) {
	if (strlen(toast->icon) < sizeof(n->icon)) strcpy(n->icon, toast->icon);
	qoo_text_copy(n->name, sizeof(n->name), toast->app[0] ? toast->app : toast->summary);
}

static void remember(struct toast *toast, struct qoo_cursor *from, pid_t pid,
		const struct qoo_toplevel *of) {
	struct qoo_server *server = toast->notify->server;
	if (toast->version) {
		forget_version(server, toast->version);
	}
	toast->version = ++toast->notify->version;
	/* Decide before checking who may keep a copy. Even when locked or
	 * after the cursor has left, a window in a home sends no banner
	 * to a monitor. Replacing it cannot make it public either. */
	struct qoo_cseat *client = NULL;
	struct qoo_output *home = NULL;
	bool known = true;
	if (of) {
		client = of->cseat; // (one process may have a connection for each of its apps)
	} else if (toast->bus || pid > 0) {
		known = qoo_notice_origin(server, pid, &client, &home);
	}
	struct qoo_toplevel *w;
	struct qoo_output *out = NULL;
	int d = from ? qoo_cursor_desktop(from, &out) : 0;
	if (home) {
		out = home;
		d = 0;
	} else if (!client && out && out->visit && d == out->desktop) {
		/* A message for the monitor cursor belongs with the desktop
		 * it returns to. The temporary visit is never in history. */
		d = qoo_output_front(out);
	}
	bool private = (out && out->home) || (from && from->own && !from->visits);
	if (client) {
		wl_list_for_each(w, &server->toplevels, link) {
			if (w->mapped && w->cseat == client && w->output && w->output->home) {
				private = true;
				break;
			}
		}
	}
	if (private || (!known && (client || (pid > 0 && qoo_pid_orphan(server, pid))))) {
		toast->off_monitor = true;
	}
	/* A banner can outlive its sender and be replaced in place, even
	 * when nobody gets a copy in their history. */
	if (client && !client->notice_client) client->notice_client = toast->version;
	toast->client = client ? client->notice_client : 0;
	toast->last_opening = server->openings;
	/* Of what nobody here has started there is a card on the monitor, for whoever is at
	 * it. The admins there can read it again. */
	bool stray = !from && !toast->off_monitor;
	if (stray ? client && !known : !keeps(from) || !known || (toast->off_monitor && !private)) return;
	struct notice n = {.version = toast->version, .id = toast->id, .client = toast->client,
		.when = time(NULL), .last_opening = toast->last_opening,
		.agent = from && from->who->agent ? from->serial : 0};
	if (!client && !out && !stray) return;
	size_t limit = client ? (size_t)wl_list_length(&server->toplevels) + 1 : 1;
	n.places = calloc(limit, sizeof(*n.places));
	if (!n.places) return;
	if (client) {
		wl_list_for_each(w, &server->toplevels, link) {
			if (!w->mapped || w->cseat != client) continue;
			n.places[n.nplaces++] = (struct notice_place){
				w->output ? w->output->serial : 0, w->desktop, w->output && w->output->home};
		}
	}
	if (out && (!client || out->home)) {
		n.places[n.nplaces++] = (struct notice_place){out->serial, d, out->home != 0};
	}
	snprintf(n.text, sizeof(n.text), "%s%s%s%s%s", toast->app,
		toast->app[0] ? " · " : "", toast->summary, toast->body[0] ? "\n" : "", toast->body);
	picture_of(&n, toast);
	struct qoo_cursor *by;
	wl_list_for_each(by, &server->cursors, link) {
		bool theirs = by == from || (client && !n.agent && !by->who->agent) ||
			(stray && !client && !by->own && !by->who->agent && qoo_cursor_admin(by));
		if (!theirs || !is_for(by, &n, false, NULL)) {
			continue;
		}
		struct qoo_history *h = by->who->history;
		if (h && h->count && h->recent[0].version == n.version) {
			continue;
		}
		size_t bytes = (size_t)n.nplaces * sizeof(*n.places);
		struct notice copy = n;
		copy.places = malloc(bytes);
		if (!copy.places) continue;
		memcpy(copy.places, n.places, bytes);
		keep(by->who, &copy);
	}
	free(n.places);
}

/* A word to one person about a desktop of somebody else's own, on no screen but theirs and
 * for as long as they may go there. There is one of these for each such desktop. */
void qoo_notice_home(struct qoo_cursor *by, struct qoo_output *home, const char *summary,
		const char *body) {
	struct qoo_notify *notify = by->server->notify;
	if (!notify || !personal(by) || !by->own) {
		return;
	}
	struct qoo_history *h = by->who->history;
	for (int i = 0; h && i < h->count; i++) {
		if (h->recent[i].go && h->recent[i].places[0].output == home->serial) {
			forget_version(by->server, h->recent[i].version);
			break;
		}
	}
	struct notice n = {.version = ++notify->version, .when = time(NULL), .go = true,
		.last_opening = by->server->openings, .agent = by->who->agent ? by->serial : 0,
		.places = calloc(1, sizeof(*n.places)), .nplaces = 1};
	if (!n.places) {
		return;
	}
	n.places[0] = (struct notice_place){home->serial, 0, true};
	snprintf(n.text, sizeof(n.text), "%s\n%s", summary, body);
	qoo_text_copy(n.name, sizeof(n.name), summary);
	keep(by->who, &n);
	qoo_notices_changed(by->server);
}

void qoo_notices_renumber(struct qoo_output *output, int index, int by) {
	struct qoo_person *who;
	wl_list_for_each(who, &output->server->people, link) {
		struct qoo_history *h = who->history;
		for (int i = 0; h && i < h->count; i++) {
			struct notice *n = &h->recent[i];
			for (int j = 0; j < n->nplaces; j++) {
				struct notice_place *p = &n->places[j];
				if (p->output == output->serial && p->desktop >= index) {
					p->desktop = by < 0 && p->desktop == index ? -1 : p->desktop + by;
				}
			}
		}
	}
}

/* How many there are that they have not had before them: since they last opened the list,
 * and without those whose card they have pressed. */
int qoo_notices_new(struct qoo_cursor *by) {
	struct qoo_history *h = personal(by) ? by->who->history : NULL;
	int count = 0;
	for (int i = 0; h && i < h->count; i++) {
		const struct notice *n = &h->recent[i];
		if (n->version <= h->opened) break;
		count += !n->seen && readable(by, n, false, NULL);
	}
	return count;
}

int qoo_notice_open(struct qoo_cursor *by, uint64_t versions[QOO_RECENT]) {
	struct qoo_history *h = personal(by) ? by->who->history : NULL;
	int count = 0;
	for (int i = 0; h && i < h->count; i++) {
		if (readable(by, &h->recent[i], false, NULL)) {
			versions[count++] = h->recent[i].version;
		}
	}
	if (h) {
		h->opened = by->server->notify->version;
		if (by->own) banners_changed(by->server, NULL);
		qoo_panel_notices(by);
	}
	return count;
}

static struct notice *notice_of(struct qoo_cursor *by, uint64_t version) {
	struct qoo_history *h = personal(by) ? by->who->history : NULL;
	for (int i = 0; h && i < h->count; i++) {
		if (h->recent[i].version == version) {
			return &h->recent[i];
		}
	}
	return NULL;
}

/* A click belongs to the reader, who need not be the person who started the
 * app. Keep no pointer to them or to a window while the app chooses one.
 * Leave token->data for launches. wlroots owns the token and expires it. */
struct notice_press {
	struct wl_listener destroy;
	uint64_t version;
	uint32_t cursor, serial, person, when;
};

static void press_destroy(struct wl_listener *listener, void *data) {
	struct notice_press *press = wl_container_of(listener, press, destroy);
	wl_list_remove(&listener->link);
	free(press);
}

static bool may_follow(struct qoo_cursor *by) {
	return personal(by) && !by->who->agent && !qoo_lent(by);
}

void qoo_notify_activate(struct qoo_toplevel *w, struct wlr_xdg_activation_token_v1 *token) {
	struct wl_listener *listener = wl_signal_get(&token->events.destroy, press_destroy);
	if (!listener) return;
	struct notice_press *press = wl_container_of(listener, press, destroy);
	struct qoo_cursor *by = qoo_cursor_by_id(w->server, press->cursor);
	struct notice *n = NULL;
	if (by && by->serial == press->serial && by->who->id == press->person &&
			may_follow(by) && qoo_now_msec() - press->when < NOTICE_PRESS_MS) {
		n = notice_of(by, press->version);
	}
	press_destroy(listener, NULL); // even a refused request spends the click
	if (n && n->client && w->mapped && w->cseat && w->cseat->notice_client == n->client &&
			(int32_t)(n->last_opening - w->opening) >= 0 && readable(by, n, false, NULL)) {
		qoo_desktop_visit(by, w);
	}
}

#ifdef HAVE_SDBUS
/* Tell only the sender. If there is just one window we go there ourselves:
 * the app gets the signal as usual but cannot take us there a second time. */
static void send_token(struct toast *toast, struct qoo_cursor *by, const char *sender, bool only) {
	struct wlr_xdg_activation_token_v1 *token =
		wlr_xdg_activation_token_v1_create(by->server->activation);
	if (!token) return;
	if (!only) {
		struct notice_press *press = calloc(1, sizeof(*press));
		if (!press) {
			wlr_xdg_activation_token_v1_destroy(token);
			return;
		}
		*press = (struct notice_press){.version = toast->version, .cursor = by->id,
			.serial = by->serial, .person = by->who->id, .when = qoo_now_msec()};
		press->destroy.notify = press_destroy;
		wl_signal_add(&token->events.destroy, &press->destroy);
	}
	sd_bus_message *signal = NULL;
	if (sd_bus_message_new_signal(toast->bus->bus, &signal, "/org/freedesktop/Notifications",
				"org.freedesktop.Notifications", "ActivationToken") < 0 ||
			sd_bus_message_set_destination(signal, sender) < 0 ||
			sd_bus_message_append(signal, "us", toast->id, wlr_xdg_activation_token_v1_get_name(token)) < 0 ||
			sd_bus_send(NULL, signal, NULL) < 0) {
		wlr_xdg_activation_token_v1_destroy(token);
	}
	sd_bus_message_unref(signal);
}
#endif

/* Up to where they had read, to say which ones are new in the list that is about to open. */
uint64_t qoo_notices_opened(struct qoo_cursor *by) {
	return personal(by) && by->who->history ? by->who->history->opened : 0;
}

bool qoo_notice_fresh(struct qoo_cursor *by, uint64_t version, uint64_t since) {
	struct notice *n = notice_of(by, version);
	return n && !n->seen && version > since;
}

static void notice_seen(struct qoo_cursor *by, uint64_t version) {
	struct notice *n = notice_of(by, version);
	if (n && !n->seen) {
		n->seen = true;
		qoo_panel_notices(by);
	}
}

/* The scene node belongs to this picture. Dropping it leaves any entry
 * in the person's notification history alone. */
static void banner_drop(struct qoo_audience *a, int i) {
	struct banner *b = a->banners + i;
	if (b->node) wlr_scene_node_destroy(&b->node->node);
	a->nbanners--;
	memmove(b, b + 1, (size_t)(a->nbanners - i) * sizeof(*b));
	a->banners[a->nbanners] = (struct banner){0};
}

/* An ordinary desktop can move or be renamed while the invitation is up.
 * Look it up after the desktop list has settled, not during renumbering. */
static bool visit_title(struct qoo_cursor *by, const struct notice *n, char *title, size_t size) {
	if (!n->go || n->ended || n->places->home) return false;
	struct qoo_output *out = invited(by, n);
	if (!out) return false;
	qoo_desktop_words(out, n->places->desktop, by, title, size, true);
	return true;
}

static bool sees_signin(struct qoo_cursor *by) {
	return by && by->own && qoo_cursor_admin(by) && !by->server->locked && !qoo_lent(by);
}

/* Unlike a notification, a move belongs to this one picture. Look up
 * the same opening in the same place both to draw it and to act on it. */
static struct qoo_toplevel *moved_window(struct qoo_audience *a, struct banner *b) {
	struct qoo_cursor *by = a->cursor;
	struct qoo_toplevel *w = qoo_toplevel_by_id(a->server, b->window);
	return by && by->own && !a->visiting && by->who->id == b->mover &&
		!by->who->agent && !qoo_lent(by) && qoo_may_find(by, w) &&
		w->opening == b->opening && w->output->serial == b->screen && w->desktop == b->at &&
		(a->output != w->output || a->desktop != w->desktop) ? w : NULL;
}

static struct toast move_card(struct banner *b, struct qoo_toplevel *w) {
	struct toast card = {.move = w, .question = true, .node = b->node, .summary = b->desktop,
		.button_h = 40, .box = {0, 0, b->node->dst_width, b->node->dst_height}, .no = "Go to it"};
	if (b->share) strcpy(card.yes, "Share…");
	return card;
}

static void draw_move(struct qoo_audience *a, struct banner *b, struct qoo_toplevel *w, int width) {
	char name[128], title[sizeof(b->desktop)], body[128];
	qoo_desktop_words(w->output, w->desktop, a->cursor, name, sizeof(name), true);
	snprintf(title, sizeof(title), "Moved to %s", name);
	const char *exposure = qoo_window_exposure(w, true);
	bool share = qoo_mine_may_share(a->cursor, qoo_window_whole(w));
	if (b->node->dst_width == width && b->dense == a->dense && !strcmp(b->desktop, title) &&
			b->exposure == exposure && b->share == share) return;
	b->share = share;
	b->exposure = exposure;
	b->dense = a->dense;
	qoo_text_copy(b->desktop, sizeof(b->desktop), title);
	struct toast card = move_card(b, w);
	qoo_text_copy(body, sizeof(body), exposure);
	card.body = body;
	toast_draw(&card, width, a->dense, false);
}

static int move_expire(void *data) {
	struct qoo_audience *a = data;
	for (int i = 0; i < a->nbanners; i++) {
		if (a->banners[i].window) {
			banner_drop(a, i);
			qoo_banners_layout(a);
			break;
		}
	}
	return 0;
}

void qoo_banner_moved(struct qoo_cursor *by, struct qoo_toplevel *w) {
	struct qoo_audience *a = by->own ? qoo_audience_by_id(by->server, by->guest) : NULL;
	if (!a || a->cursor != by || !a->people || !a->server->notify) return;
	struct banner b = {.window = w->id, .opening = w->opening, .screen = w->output->serial,
		.at = w->desktop, .mover = by->who->id};
	if (!moved_window(a, &b)) return;
	if (!a->move_timer) a->move_timer = wl_event_loop_add_timer(a->server->loop, move_expire, a);
	if (!a->move_timer) return;
	move_expire(a);
	/* First, so the actions fit even with another banner on a short screen. */
	if (a->nbanners == BANNER_LIMIT) banner_drop(a, 0);
	memmove(a->banners + 1, a->banners, (size_t)a->nbanners * sizeof(b));
	do b.id = ++a->server->notify->next_id; while (!b.id);
	a->banners[0] = b;
	a->nbanners++;
	wl_event_source_timer_update(a->move_timer, MOVED_MS);
	qoo_banners_layout(a);
}

void qoo_banners_layout(struct qoo_audience *a) {
	struct wlr_box area = {.width = a->width, .height = a->height};
	a->banners_hidden = a->cursor->launcher != NULL;
	int y = qoo_own_bar(a->cursor) + TOAST_MARGIN;
	for (int i = 0; i < a->nbanners;) {
		struct banner *b = a->banners + i;
		int width = a->width - 2 * TOAST_MARGIN;
		if (width > TOAST_WIDTH && (b->window || !qoo_phone_area(&area))) width = TOAST_WIDTH;
		struct qoo_toplevel *w = b->window ? moved_window(a, b) : NULL;
		struct toast *t = b->window ? NULL : toast_by_id(a->server->notify, b->id);
		struct notice *n = t ? notice_of(a->cursor, b->version) : NULL;
		bool visible = t && !t->banner_expired && t->version == b->version &&
			(t->signin ? sees_signin(a->cursor) : n && n->version > a->cursor->who->history->opened &&
			(t->urgent || !a->cursor->who->quiet) && readable(a->cursor, n, false, NULL));
		if (!w && !visible) {
			banner_drop(a, i);
			continue;
		}
		if (!b->node) {
			b->node = wlr_scene_buffer_create(a->over, NULL);
			wlr_scene_node_place_below(&b->node->node, &a->people->node);
		}
		char title[sizeof(b->desktop)];
		bool visit = n && visit_title(a->cursor, n, title, sizeof(title));
		enum qoo_notice_action action = NOTICE_NONE;
		if (t && t->default_action) qoo_notice_read(a->cursor, b->version, &action);
		bool show_open = action == NOTICE_CLICK;
		if (w) {
			if (width > 96) draw_move(a, b, w, width);
		} else if (width > 96 && (b->node->dst_width != width || b->dense != a->dense ||
				b->show_open != show_open || (visit && strcmp(b->desktop, title)))) {
			struct toast copy = *t;
			if (t->signin) {
				snprintf(title, sizeof(title), "%s wants to come in", t->about);
				copy.question = false;
				copy.summary = title;
				copy.body = NULL;
			} else if (visit) {
				qoo_text_copy(b->desktop, sizeof(b->desktop), title);
				copy.summary = b->desktop;
			}
			copy.node = b->node;
			toast_draw(&copy, width, a->dense, show_open);
			b->show_open = show_open;
			b->dense = a->dense;
		}
		int h = b->node->dst_height;
		wlr_scene_node_set_position(&b->node->node, a->width - TOAST_MARGIN - width, y);
		wlr_scene_node_set_enabled(&b->node->node, !a->banners_hidden &&
			width > 96 && h && y + h + TOAST_MARGIN <= a->height);
		y += h + TOAST_GAP;
		i++;
	}
}

/* One of them is to look different: it is made anew where it is up. */
static void banners_redraw(struct qoo_server *server, uint32_t id) {
	struct qoo_audience *a;
	wl_list_for_each(a, &server->audiences, link) {
		for (int i = 0; i < a->nbanners; i++) {
			if (a->banners[i].id == id) {
				a->banners[i].dense = 0;
				qoo_banners_layout(a);
				break;
			}
		}
	}
}

static bool same_sender(struct toast *a, struct toast *b) {
	if (a == b) return true;
	if (a->signin || b->signin) return false;
	if (a->self || b->self) return a->self == b->self;
	if (a->client || b->client) return a->client == b->client;
	return a->source == b->source && !strcmp(a->app, b->app);
}

static void banners_changed(struct qoo_server *server, struct toast *arrival) {
	struct qoo_audience *a;
	wl_list_for_each(a, &server->audiences, link) {
		if (!a->own || a->visiting || !a->cursor || !a->people) continue;
		if (arrival && (arrival->signin ? sees_signin(a->cursor) :
				arrival->off_monitor && (arrival->urgent || !a->cursor->who->quiet) &&
				notice_of(a->cursor, arrival->version))) {
			int i = 0;
			for (; i < a->nbanners; i++) {
				struct toast *old = toast_by_id(server->notify, a->banners[i].id);
				if (old && same_sender(old, arrival)) break;
			}
			if (i == a->nbanners && i == BANNER_LIMIT) {
				banner_drop(a, 0);
				i--;
			}
			if (i == a->nbanners) {
				a->nbanners++;
			} else if (a->banners[i].node) {
				wlr_scene_node_destroy(&a->banners[i].node->node);
			}
			a->banners[i] = (struct banner){.id = arrival->id, .version = arrival->version};
		}
		if (a->nbanners) qoo_banners_layout(a);
	}
}

/* One arrival per question. It leaves with that question, without putting
 * the name, login or buttons into anybody's notification history. */
void qoo_banner_signin(struct qoo_server *server, uint32_t id) {
	struct toast *t = id ? toast_by_id(server->notify, id) : NULL;
	if (!t || !t->about) return;
	t->signin = true;
	t->version = ++server->notify->version;
	banners_changed(server, t);
}

uint32_t qoo_banner_at(struct qoo_audience *a, double x, double y) {
	if (!a->nbanners || a->cursor->launcher || !a->over->node.enabled) return 0;
	for (int i = 0; i < a->nbanners; i++) {
		struct banner *b = a->banners + i;
		struct wlr_scene_buffer *node = b->node;
		struct wlr_box box = {node->node.x, node->node.y, node->dst_width, node->dst_height};
		if (node->node.enabled && wlr_box_contains_point(&box, x, y)) return b->id;
	}
	return 0;
}

void qoo_banner_press(struct qoo_cursor *by, uint32_t id, uint32_t button) {
	struct qoo_audience *a = qoo_audience_by_id(by->server, by->guest);
	if (!a || a->cursor != by) return;
	for (int i = 0; i < a->nbanners; i++) {
		if (a->banners[i].id != id) continue;
		struct banner *b = &a->banners[i];
		if (b->window) {
			struct qoo_toplevel *w = moved_window(a, b);
			struct toast card = move_card(b, w);
			double x = by->guest_x - b->node->node.x, y = by->guest_y - b->node->node.y;
			struct wlr_box go = question_button(&card, 0), share = question_button(&card, 1);
			move_expire(a); // the × and the rest of the card simply dismiss it
			if (w && button == BTN_LEFT) {
				if (wlr_box_contains_point(&go, x, y)) qoo_desktop_visit(by, w);
				else if (wlr_box_contains_point(&share, x, y) &&
						qoo_mine_may_share(by, qoo_window_whole(w))) {
					qoo_mine_open(by, NULL, qoo_window_whole(w)->id);
				}
			}
			return;
		}
		uint64_t version = b->version;
		notice_seen(by, version);
		banner_drop(a, i);
		qoo_banners_layout(a);
		struct notice_target target = {0};
		struct notice *n = notice_of(by, version);
		struct toast *t = toast_by_id(by->server->notify, id);
		if (button != BTN_LEFT || !t || t->version != version) return;
		if (t->signin) {
			if (sees_signin(by)) qoo_qooers_open(by, "people", 0);
			return;
		}
		if (!n || !readable(by, n, false, &target)) return;
		/* A reader can go and look. Only a person allowed to use the
		 * app may ask it to act, just as in Notifications. */
		if (n->go || n->window) {
			qoo_notice_press(by, version, NOTICE_VISIT);
			return;
		}
		enum qoo_notice_action action;
		if (t->default_action && qoo_notice_read(by, version, &action) && action == NOTICE_CLICK) {
			qoo_notice_press(by, version, NOTICE_CLICK);
		} else if (target.only) {
			qoo_desktop_visit(by, target.only);
		}
		return;
	}
}

void qoo_notice_time(struct qoo_cursor *by, uint64_t version, char *buf, size_t size) {
	const struct notice *n = notice_of(by, version);
	*buf = '\0';
	if (!n || !readable(by, n, false, NULL)) return;
	struct tm then, today;
	time_t now = time(NULL);
	if (!localtime_r(&n->when, &then) || !localtime_r(&now, &today)) return;
	bool date = today.tm_year != then.tm_year || today.tm_yday != then.tm_yday;
	const char *hours = getenv("QOO_CLOCK");
	bool twelve = hours && !strcmp(hours, "12");
	strftime(buf, size, date ? (twelve ? "%-d %b %-I:%M %p" : "%-d %b %H:%M") :
		(twelve ? "%-I:%M %p" : "%H:%M"), &then);
}

/* Only an already open list has a row for a window that closed.
 * Keep the place, reveal no old text and never follow a reused id. */
static const char *notice_text(struct qoo_cursor *by, const struct notice *n,
		enum qoo_notice_action *action, struct notice_target *target) {
	if (action) *action = NOTICE_NONE;
	if (!n || !readable(by, n, false, target)) {
		if (target->gone && action) *action = NOTICE_GONE;
		return target->gone ? "Window closed" : NULL;
	}
	if (n->ended) return n->text;
	if (action && (n->go || n->window)) {
		*action = NOTICE_VISIT;
	} else if (action) {
		struct toast *t = toast_by_id(by->server->notify, n->id);
		if (!t || t->version != n->version) {
			if (target->only) *action = NOTICE_VISIT;
		} else if (t->cursor_id && !t->question && (target->only || t->default_action) &&
				qoo_notify_may(by, t->id) && readable(by, n, true, NULL)) {
			*action = NOTICE_CLICK;
		}
	}
	return n->text;
}

const char *qoo_notice_read(struct qoo_cursor *by, uint64_t version,
		enum qoo_notice_action *action) {
	struct notice_target target = {0};
	struct notice *n = notice_of(by, version);
	const char *text = notice_text(by, n, action, &target);
	char title[180];
	if (text && visit_title(by, n, title, sizeof(title))) {
		char *body = strchr(n->text, '\n');
		size_t len = strlen(title);
		if (body && (body != n->text + len || memcmp(n->text, title, len)) &&
				len + strlen(body) < sizeof(n->text)) {
			memmove(n->text + len, body, strlen(body) + 1);
			memcpy(n->text, title, len);
		}
	}
	return text;
}

void qoo_notice_press(struct qoo_cursor *by, uint64_t version,
		enum qoo_notice_action expected) {
	const struct notice *n = notice_of(by, version);
	enum qoo_notice_action action;
	struct notice_target target = {0};
	if (!notice_text(by, n, &action, &target) || action != expected) {
		return;
	}
	if (action == NOTICE_CLICK) {
		qoo_notify_click(by, n->id, BTN_LEFT, 0, 0);
	} else if (action == NOTICE_VISIT && n->go) {
		struct qoo_output *out = invited(by, n);
		if (out) qoo_desktop_go(out, n->places->desktop, by, false);
	} else if (action == NOTICE_VISIT) {
		/* readable checked this opening and qoo_may_find. Visit checks
		 * again and gives no focus to someone who may only look. */
		qoo_desktop_visit(by, target.only);
	}
}

/* Leave messages that came after the list opened. */
void qoo_notices_clear(struct qoo_cursor *by, uint64_t through) {
	struct qoo_history *h = personal(by) ? by->who->history : NULL;
	while (h && h->count && h->recent[h->count - 1].version <= through) {
		free(h->recent[h->count - 1].places);
		h->recent[--h->count] = (struct notice){0};
	}
}

/* Or only that one. */
void qoo_notice_remove(struct qoo_cursor *by, uint64_t version) {
	struct qoo_history *h = personal(by) ? by->who->history : NULL;
	for (int i = 0; h && i < h->count; i++) {
		if (h->recent[i].version == version) {
			drop_notice(h, i);
			if (by->own) banners_changed(by->server, NULL);
			qoo_panel_notices(by);
			return;
		}
	}
}

/* Its picture, as on its card, if there is anything of it to read. */
void qoo_notice_icon(cairo_t *cr, struct qoo_cursor *by, uint64_t version, double x, double y,
		double size) {
	const struct notice *n = notice_of(by, version);
	bool told = n && readable(by, n, false, NULL);
	qoo_icon_draw(cr, told ? n->icon : NULL, told ? n->name : "–", x, y, size);
}

/* No card for this one: it is in the list, and what a click on it does can wait there for as
 * long as it would have. (A question is for whoever can answer, and is not put off.) */
static void hush(struct toast *toast) {
	if (toast->question || toast->urgent || toast->quiet) return;
	toast->quiet = true;
	if (!toast->off_monitor) {
		wl_event_source_timer_update(toast->timer, toast->timeout_ms > 0 ? toast->timeout_ms :
			TOAST_DEFAULT_MS);
	}
}

/* Do not disturb, or do again. What has come until then stays in the list only. */
void qoo_quiet_set(struct qoo_cursor *by, bool on) {
	struct qoo_server *server = by->server;
	if (by->who->quiet == on) return;
	by->who->quiet = on;
	struct toast *toast;
	if (on && server->notify) {
		wl_list_for_each(toast, &server->notify->toasts, link) {
			if (toast->source ? toast->source == by->serial : qoo_at_the_desk(server) == by) hush(toast);
		}
		notify_layout(server->notify);
		banners_changed(server, NULL);
	}
	qoo_panel_notices(by);
}

/* At the limit, a sender makes room in its own messages first, oldest
 * waiting one first. For a new sender prefer one already seen. */
static void notify_make_room(struct qoo_notify *notify, struct notify_bus *bus,
		uint32_t source, const char *app) {
	if (wl_list_length(&notify->toasts) < TOAST_MOST) {
		return;
	}
	struct toast *toast, *oldest = NULL;
	int best = -1;
	wl_list_for_each(toast, &notify->toasts, link) {
		if (toast->question) {
			continue;
		}
		bool own = toast->source == source && toast->bus == bus && !strcmp(toast->app, app);
		int score = own ? 2 + !toast->node->node.enabled : toast->shown;
		if (score > best) {
			oldest = toast;
			best = score;
		}
	}
	if (oldest) {
		toast_destroy(oldest, CLOSE_EXPIRED);
	}
}

/* Who was the last to do something at the main screen: a person who can answer, if there
 * is one, and not an agent that has just clicked on another screen. */
struct qoo_cursor *qoo_at_the_desk(struct qoo_server *server) {
	struct qoo_cursor *cursor, *best = NULL;
	uint64_t last = 0;
	wl_list_for_each(cursor, &server->cursors, link) {
		uint64_t seq = cursor->key_seq > cursor->pointer_seq ?
			cursor->key_seq : cursor->pointer_seq;
		if ((!best || seq > last) && can_answer(cursor)) {
			best = cursor;
			last = seq;
		}
	}
	return best ? best : qoo_cursor_most_recent(server);
}

/*
 * Show a notification (or replace the one with id `replaces`, if that came
 * from the same bus: nobody rewrites another's, and least of all qoo's own
 * questions). `cursor` is the cursor it belongs to, and `of` the window it is
 * about, if that is known. Returns its id.
 */
static uint32_t notify_show(struct qoo_notify *notify, struct notify_bus *bus,
		struct qoo_cursor *cursor, uint32_t replaces, const char *app,
		const char *icon, const char *summary, const char *body, int timeout_ms,
		bool default_action, bool question, pid_t pid, const struct qoo_toplevel *of, pid_t self,
		struct notice *direct, bool urgent) {
	struct qoo_server *server = notify->server;
	struct toast *toast = replaces ? toast_by_id(notify, replaces) : NULL;
	if (toast && (toast->bus != bus || toast->question)) {
		toast = NULL;
	}
	char *name = clamped(app, 100);
	uint32_t source = cursor ? cursor->serial : 0;
	if (!toast) {
		notify_make_room(notify, bus, source, name);
		toast = calloc(1, sizeof(*toast));
		toast->notify = notify;
		toast->id = ++notify->next_id;
		if (toast->id == 0) {
			toast->id = ++notify->next_id;
		}
		toast->node = wlr_scene_buffer_create(server->layer_toasts, NULL);
		wlr_scene_node_set_enabled(&toast->node->node, false);
		toast->timer = wl_event_loop_add_timer(server->loop, toast_expire, toast);
		/* (A question does not wait behind whatever else is up.) */
		struct wl_list *after = question ? &notify->toasts : notify->toasts.prev;
		if (question && !wl_list_empty(&notify->toasts)) {
			struct toast *first = wl_container_of(after->next, first, link);
			if (first->window_request) {
				after = &first->link;
			}
		}
		wl_list_insert(after, &toast->link);
	} else {
		free(toast->app);
		free(toast->icon);
		free(toast->summary);
		free(toast->body);
		toast->shown = false; // restart its clock
	}
	toast->source = source;
	toast->self = self;
	toast->banner_expired = false;
	toast->app = name;
	toast->icon = clamped(icon, 1000);
	char *full = clamped(summary && summary[0] ? summary : "Notification", 300);
	toast->summary = (question || direct) ? strdup(full) : plain_text(full);
	free(full);
	full = clamped(body, 2000);
	toast->body = (question || direct) ? strdup(full) : plain_text(full);
	free(full);
	toast->default_action = default_action;
	toast->question = question;
	toast->urgent = urgent;
	toast->bus = bus;
	toast->timeout_ms = timeout_ms < 0 ? TOAST_DEFAULT_MS : timeout_ms;
	if (question) {
		toast->since = qoo_now_msec();
		toast->unread_ms = toast->reading_ms = toast->timeout_ms;
	}
	wl_event_source_timer_update(toast->timer, question ? toast->timeout_ms : 0);
	toast->has_color = cursor != NULL;
	toast->cursor_id = cursor ? cursor->id : 0;
	if (!question) {
		if (direct) {
			toast->off_monitor = true;
			direct->id = toast->id;
			direct->version = toast->version = ++notify->version;
			direct->when = time(NULL);
			snprintf(direct->text, sizeof(direct->text), "%s\n%s", toast->summary, toast->body);
			picture_of(direct, toast);
			keep(cursor->who, direct);
		} else {
			remember(toast, cursor, pid, of);
		}
		if (toast->off_monitor) {
			/* Its clock starts here, even if nobody may read it yet.
			 * A replacement may still have a public card on the screen. */
			if (toast->node->node.enabled) {
				changed_at(toast, &toast->there);
				wlr_scene_node_set_enabled(&toast->node->node, false);
			}
			wl_event_source_timer_update(toast->timer, toast->timeout_ms > 0 ?
				toast->timeout_ms : TOAST_DEFAULT_MS);
		}
		qoo_notices_changed(server);
	}
	if (cursor) {
		memcpy(toast->color, cursor->color, sizeof(toast->color));
	} else {
		cursor = qoo_at_the_desk(server);
	}
	struct wlr_output *wlr_output = cursor ? wlr_output_layout_output_at(
		server->output_layout, cursor->wlr_cursor->x, cursor->wlr_cursor->y) : NULL;
	toast->output = wlr_output ? wlr_output->data : NULL;
	toast->quiet = false;
	if (cursor && cursor->who->quiet) hush(toast);
	toast_render(toast);
	notify_layout(notify);
	if (!question) banners_changed(server, toast);
	return toast->id;
}

/* Use the same words as the switches. Open apps is a desktop setting only.
 * If somebody was typing or dragging, explain why that stopped. */
static void share_words(char *body, size_t size, enum qoo_level was,
		enum qoo_level level, bool window) {
	enum qoo_can which[QOO_CANS];
	int count = qoo_cans_of(window, which);
	const char *lost = qoo_has(was, QOO_USE) && !qoo_has(level, QOO_USE) ? "Typing is off. " :
		qoo_has(was, QOO_MOVE) && !qoo_has(level, QOO_MOVE) ? "Moving is off. " : "";
	char words[128] = "";
	size_t n = 0;
	for (int i = 0; i < count && n < sizeof(words); i++) {
		enum qoo_can can = which[i];
		if (!qoo_level_on_for(level, can)) continue;
		/* Seeing and opening apps are independent. Distinguish either from both. */
		if (can == QOO_CAN_SEE && (window || level != (QOO_SEE | QOO_OPEN))) continue;
		n += (size_t)snprintf(words + n, sizeof(words) - n, "%s%s", n ? ", " : "", qoo_cans[can].label);
	}
	snprintf(body, size, "%s%s  ·  %s", lost, n ? words : "Look only",
		window ? "Press to view the window." : "Press to visit.");
}

/* A change made in a menu. Compare what the person can actually do, rather
 * than the switch that was pressed. One card per subject, on their own screen. */
static void sharing(struct qoo_person *by, struct qoo_toplevel *window,
		struct qoo_output *out, int desktop, bool before) {
	struct qoo_server *server = by->server;
	struct qoo_cursor *c;
	wl_list_for_each(c, &server->cursors, link) {
		if (!server->notify || !c->own || c->visits || c->who == by || c->who->agent ||
				c->who->admin || !personal(c)) continue;
		enum qoo_level level = window ? qoo_level_of(c->who, window, NULL) :
			qoo_level_on(c->who, out, desktop, NULL);
		if (before) {
			c->before_share = level;
			continue;
		}
		if (level == c->before_share || !c->before_share) continue;
		struct qoo_history *h = c->who->history;
		for (int i = 0; h && i < h->count; i++) {
			struct notice *old = &h->recent[i];
			if (window ? old->window == window->id : old->go &&
					old->places->output == out->serial && old->places->desktop == desktop) {
				forget_version(server, old->version);
				break;
			}
		}
		struct notice n = {.level = level};
		char title[180], body[200];
		if (window) {
			n.window = window->id;
			n.last_opening = window->opening;
			n.ended = !qoo_may_find(c, window);
			if (n.ended && (!qoo_has(c->before_share, QOO_SEE) || qoo_has(level, QOO_SEE))) continue;
		} else {
			n.go = true;
			n.places = calloc(1, sizeof(*n.places));
			if (!n.places) continue;
			n.nplaces = 1;
			n.places[0] = (struct notice_place){out->serial, desktop, out->home != 0};
			n.ended = !qoo_desktop_named_to(out, desktop, c);
		}
		if (n.ended) {
			qoo_text_copy(title, sizeof(title), window ? "Window access changed" : "Desktop sharing ended");
			qoo_text_copy(body, sizeof(body), !window ? "You no longer have access to that desktop." :
				level == QOO_BOX ? "The window now appears as a grey box." : "You can no longer see that window.");
		} else {
			if (window) {
				qoo_text_copy(title, sizeof(title), qoo_toplevel_title(window));
			} else if (out->home) {
				snprintf(title, sizeof(title), "%.100s shares their desktop with you",
					qoo_person_called(qoo_home_owner(out)));
			} else {
				qoo_desktop_words(out, desktop, c, title, sizeof(title), true);
			}
			share_words(body, sizeof(body), c->before_share, level, window != NULL);
		}
		notify_show(server->notify, NULL, c, 0, "Sharing", "", title, body, -1,
			false, false, 0, NULL, 0, &n, false);
	}
}

bool qoo_share_window(struct qoo_person *by, struct qoo_toplevel *window, uint32_t who,
		enum qoo_level level, bool reset) {
	sharing(by, window, NULL, 0, true);
	bool done = reset ? qoo_window_let_all(by, window, level) : qoo_window_let(by, window, who, level);
	if (done) sharing(by, window, NULL, 0, false);
	return done;
}

/* As with all that they open: whoever had less of it until now hears of it. */
void qoo_share_window_usual(struct qoo_person *by, struct qoo_toplevel *window) {
	sharing(by, window, NULL, 0, true);
	qoo_window_share_like(window, &by->gives);
	sharing(by, window, NULL, 0, false);
}

const char *qoo_share_desktop(struct qoo_cursor *by, struct qoo_output *output, int desktop,
		struct qoo_person *who, enum qoo_level level) {
	sharing(by->who, NULL, output, desktop, true);
	const char *why = qoo_desktop_change(output, desktop, who, level);
	if (!why) sharing(by->who, NULL, output, desktop, false);
	return why;
}

/* A notification that asks something of whoever is at the desk, about somebody
 * if `about` is a name, and stays up for a given time. */
uint32_t qoo_notify_ask(struct qoo_server *server, const char *about,
		const char *no, const char *yes, const char *summary,
		const char *body, int timeout_ms) {
	if (!server->notify) {
		return 0;
	}
	uint32_t id = notify_show(server->notify, NULL, NULL, 0, "", "",
		summary, body, timeout_ms, false, true, 0, NULL, 0, NULL, false);
	struct toast *toast = toast_by_id(server->notify, id);
	if (toast) {
		toast->about = about ? strdup(about) : NULL;
		snprintf(toast->no, sizeof(toast->no), "%s", no);
		snprintf(toast->yes, sizeof(toast->yes), "%s", yes);
		toast_render(toast);
	}
	return id;
}

/* An agent asks for a window. That takes no other question's place. */
uint32_t qoo_notify_window(struct qoo_server *server, const char *who, const char *summary,
		const char *body) {
	struct qoo_notify *notify = server->notify;
	if (!notify || wl_list_length(&notify->toasts) >= TOAST_MOST) {
		return 0;
	}
	struct toast *toast;
	wl_list_for_each(toast, &notify->toasts, link) {
		if (toast->question) {
			return 0;
		}
	}
	const char *wait = getenv("QOO_QUESTION_MS");
	int ms = wait ? atoi(wait) : 0;
	uint32_t id = qoo_notify_ask(server, who, "Refuse", "Allow",
		summary, body, ms > 0 ? ms : 45000);
	toast = toast_by_id(notify, id);
	if (toast) {
		toast->window_request = true;
	}
	return toast ? id : 0;
}

/* Is there a picture on it that somebody took, and this viewer is not that one? What they
 * could see may not be for everybody, also if it has gone from the screen since. */
static bool others_picture(struct qoo_cursor *cursor, const struct toast *toast) {
	return toast->picture && toast->source != cursor->serial && !qoo_cursor_admin(cursor);
}

/* Cover questions about windows, messages from apps this viewer cannot see, and the pictures
 * that others took. */
void qoo_notify_private(struct qoo_cursor *cursor, pixman_region32_t *hidden) {
	struct qoo_server *server = cursor->server;
	if (!server->notify) {
		return;
	}
	struct toast *toast;
	wl_list_for_each(toast, &server->notify->toasts, link) {
		if (toast->node->node.enabled && (toast->window_request || others_picture(cursor, toast) ||
				!client_visible(cursor, toast->client, toast->last_opening, false, NULL))) {
			struct wlr_box b = toast->there;
			pixman_region32_union_rect(hidden, hidden, b.x, b.y, b.width, b.height);
		}
	}
}

/* What a window has to say, said for it by whoever runs it. It is for those who may find
 * that window, as if its program had sent it on the bus. */
uint32_t qoo_notify_from(struct qoo_toplevel *toplevel, const char *summary,
		const char *body) {
	struct qoo_server *server = toplevel->server;
	struct qoo_person *owner = qoo_person_by_id(server, toplevel->opened_by);
	return server->notify ? notify_show(server->notify, NULL, owner ? qoo_person_cursor(owner) :
		NULL, 0, "", "", summary, body, -1, false, false, toplevel->cseat->pid, toplevel, 0, NULL,
		false) : 0;
}

/* What qoo itself has to say: mostly why something was not done that they asked for just
 * now. That has a card also for who does not want to be disturbed. */
uint32_t qoo_notify_show(struct qoo_server *server, struct qoo_cursor *cursor,
		const char *summary, const char *body) {
	return server->notify ? notify_show(server->notify, NULL, cursor, 0, "", "",
		summary, body, -1, false, false, 0, NULL, 0, NULL, true) : 0;
}

/* And what a program says through the control socket. */
uint32_t qoo_notify_tell(struct qoo_server *server, struct qoo_cursor *cursor,
		const char *summary, const char *body) {
	return server->notify ? notify_show(server->notify, NULL, cursor, 0, "", "",
		summary, body, -1, false, false, 0, NULL, 0, NULL, false) : 0;
}

/* A picture that they took: in small, and a click opens it (if there is a file). */
void qoo_notify_picture(struct qoo_server *server, struct qoo_cursor *cursor,
		const char *summary, const char *body, const char *path, const uint32_t *small,
		int width, int height) {
	uint32_t id = server->notify ? notify_show(server->notify, NULL, cursor, 0, "", "",
		summary, body, -1, path != NULL, false, 0, NULL, 0, NULL, true) : 0;
	struct toast *toast = id ? toast_by_id(server->notify, id) : NULL;
	if (!toast) {
		return;
	}
	toast->opens = path ? strdup(path) : NULL;
	cairo_surface_t *picture = small && width > 0 ?
		cairo_image_surface_create(CAIRO_FORMAT_RGB24, width, height) : NULL;
	if (picture && cairo_surface_status(picture) == CAIRO_STATUS_SUCCESS) {
		cairo_surface_flush(picture);
		for (int y = 0; y < height; y++) {
			memcpy(cairo_image_surface_get_data(picture) +
				y * cairo_image_surface_get_stride(picture),
				small + y * width, (size_t)width * sizeof(*small));
		}
		cairo_surface_mark_dirty(picture);
		toast->picture = picture;
	} else if (picture) {
		cairo_surface_destroy(picture);
	}
	toast_render(toast);
	notify_layout(server->notify);
	banners_redraw(server, id);
}

/* What a program says of itself through the control socket, as if it had come on
 * the bus: for whoever the window belongs to that it is about, or else for whoever
 * started it. `about` is what that window's program calls itself, or an icon if it
 * is about none of them ("" or NULL: neither). A program has one of these up at a
 * time: what it says next takes the place of what it said before. */
uint32_t qoo_notify_self(struct qoo_server *server, pid_t pid, const char *about,
		const char *summary, const char *body) {
	if (!server->notify || pid <= 0) {
		return 0;
	}
	struct qoo_toplevel *w, *of = NULL;
	wl_list_for_each(w, &server->toplevels, link) {
		const char *app = w->xdg_toplevel->app_id;
		if (!w->mapped || !w->cseat || w->cseat->pid != pid) {
			continue;
		}
		if (about && app && !strcmp(app, about)) {
			of = w;
			break;
		}
		of = of ? of : w;
	}
	struct qoo_person *owner = of ? qoo_person_by_id(server, of->opened_by) : NULL;
	struct qoo_cursor *cursor = owner ? qoo_person_cursor(owner) : of ? NULL :
		qoo_cursor_for_pid(server, pid, NULL);
	const char *icon = about && about[0] ? qoo_icon_for_app_id(server, about) : NULL;
	uint32_t before = 0;
	struct toast *toast;
	wl_list_for_each(toast, &server->notify->toasts, link) {
		before = toast->self == pid ? toast->id : before;
	}
	/* (With nothing of its own on any desktop it is a message to whoever started it.) */
	return notify_show(server->notify, NULL, cursor, before, "", icon ? icon : "",
		summary, body, -1, false, false, cursor && !of ? 0 : pid, of, pid, NULL, false);
}

/* Put a notification away. */
void qoo_notify_dismiss(struct qoo_server *server, uint32_t id) {
	struct qoo_notify *notify = server->notify;
	struct toast *toast = notify ? toast_by_id(notify, id) : NULL;
	if (toast) {
		toast_destroy(toast, CLOSE_DISMISSED);
	}
}

/* With what there is here for such files, or else where it is. */
static void open_file(struct qoo_cursor *cursor, const char *path) {
	if (!qoo_may_open(cursor)) {
		return;
	}
	char *file = g_shell_quote(path), *dir = g_path_get_dirname(path);
	char *folder = g_shell_quote(dir), *command;
	if (asprintf(&command, "xdg-open %s || xdg-open %s", file, folder) >= 0) {
		qoo_spawn(cursor->server, cursor, command);
		free(command);
	}
	g_free(folder);
	g_free(dir);
	g_free(file);
}

/* A click on a notification does what it stands for, and puts it away; with
 * another button it only puts it away. */
void qoo_notify_click(struct qoo_cursor *cursor, uint32_t id, uint32_t button,
		double lx, double ly) {
	struct qoo_notify *notify = cursor->server->notify;
	struct toast *toast = notify ? toast_by_id(notify, id) : NULL;
	if (!toast) {
		return;
	}
	struct notice_target target = {0};
	struct qoo_toplevel *visit = NULL;
	if (toast->question) {
		bool pressed = false, allow = false;
		for (int i = 0; button == BTN_LEFT && i < 2; i++) {
			struct wlr_box box = question_button(toast, i);
			if (wlr_box_contains_point(&box, lx - toast->box.x, ly - toast->box.y)) {
				pressed = true;
				allow = i == 1;
			}
		}
		/* (A lent cursor does not get to answer for the person; nor does
		 * somebody who has no say in who may do what.) */
		if ((!pressed && button != BTN_RIGHT) || !toast->node->node.enabled ||
				!can_answer(cursor) ||
				qoo_now_msec() - toast->there_since < QUESTION_SETTLE_MS) {
			return;
		}
		if (toast->window_request) {
			if (cursor->guest || cursor->own || cursor->server->locked) {
				return;
			}
			qoo_window_answer(cursor->server, id, allow);
		} else {
			qoo_grant_ask_answer(cursor->server, id, allow);
			qoo_screen_answer(cursor, id, allow);
		}
		if (pressed) { // (else it is only put away, and they go on waiting)
			qoo_signin_answer(cursor->server, id, allow);
			qoo_device_answer(cursor, id, allow);
		}
	} else if (button == BTN_LEFT && toast->default_action &&
			client_visible(cursor, toast->client, toast->last_opening, true, &target)) {
		/* A sender with no original window left may still be listening.
		 * Let the card go without asking that program to act. */
		if (toast->opens) {
			open_file(cursor, toast->opens);
		} else {
			/* A helper can have left the bus with the window it spoke for still open. */
			if (toast->client && may_follow(cursor)) {
				visit = target.only;
#ifdef HAVE_SDBUS
				const char *sender = toast->sender ? sd_bus_track_first(toast->sender) : NULL;
				if (sender && cursor->server->activation) {
					send_token(toast, cursor, sender, visit != NULL);
				}
#endif
			}
			notify_emit_action(toast->bus, id);
		}
	}
	notice_seen(cursor, toast->version);
	toast_destroy(toast, CLOSE_DISMISSED);
	if (visit) qoo_desktop_visit(cursor, visit);
}

/* A cursor goes: its number may be another's next, and these are not. */
void qoo_notify_forget_cursor(struct qoo_server *server, uint32_t cursor) {
	struct toast *toast;
	if (!server->notify) {
		return;
	}
	wl_list_for_each(toast, &server->notify->toasts, link) {
		if (toast->cursor_id == cursor) {
			toast->cursor_id = 0;
		}
	}
}

/* May this cursor press it? An agent that is held to its own windows may not,
 * but for what is said to it: the rest is the person's, and so are the apps
 * that would act on it. */
bool qoo_notify_may(struct qoo_cursor *cursor, uint32_t id) {
	struct qoo_notify *notify = cursor->server->notify;
	struct toast *toast = notify ? toast_by_id(notify, id) : NULL;
	/* (Of an app that has closed since there is nothing left to keep anybody from: its
	 * card is to be put away like any other.) */
	struct notice_target target = {0};
	return toast && (!qoo_held(cursor) || toast->cursor_id == cursor->id) &&
		(client_visible(cursor, toast->client, toast->last_opening, true, &target) || target.gone);
}

/* Is there one up on that monitor? */
bool qoo_notify_up(struct qoo_server *server, struct qoo_output *output) {
	struct toast *toast;
	if (!server->notify) return false;
	wl_list_for_each(toast, &server->notify->toasts, link) {
		if (toast->node->node.enabled && toast_output(toast) == output) return true;
	}
	return false;
}

/* The id of the notification under a point, or 0. */
uint32_t qoo_notify_at(struct qoo_server *server, double lx, double ly) {
	struct qoo_notify *notify = server->notify;
	if (!notify) {
		return 0;
	}
	struct toast *toast;
	wl_list_for_each(toast, &notify->toasts, link) {
		if (toast->node->node.enabled &&
				wlr_box_contains_point(&toast->box, lx, ly)) {
			return toast->id;
		}
	}
	return 0;
}

void qoo_notify_describe(struct qoo_server *server, FILE *out) {
	struct qoo_notify *notify = server->notify;
	fprintf(out, "{\"ok\":true,\"service\":%s,\"buses\":%d,\"notifications\":[",
		notify && !wl_list_empty(&notify->buses) ? "true" : "false",
		notify ? wl_list_length(&notify->buses) : 0);
	bool first = true;
	struct toast *toast;
	if (notify) {
		wl_list_for_each(toast, &notify->toasts, link) {
			if (toast->off_monitor) continue;
			if (!first) fputc(',', out);
			first = false;
			fprintf(out, "{\"id\":%u,\"app\":", toast->id);
			qoo_json_string(out, toast->app);
			fputs(",\"summary\":", out);
			qoo_json_string(out, toast->summary);
			fputs(",\"body\":", out);
			qoo_json_string(out, toast->body);
			if (toast->cursor_id) {
				fprintf(out, ",\"cursor\":%u", toast->cursor_id);
			} else {
				fputs(",\"cursor\":null", out);
			}
			struct qoo_output *output = toast_output(toast);
			fputs(",\"output\":", out);
			if (output && output->home) {
				qoo_home_location(out, output);
			} else {
				qoo_json_string(out, output ? output->wlr_output->name : "");
			}
			fprintf(out, ",\"visible\":%s,\"x\":%d,\"y\":%d,\"width\":%d,"
				"\"height\":%d", toast->node->node.enabled ? "true" : "false",
				toast->box.x, toast->box.y, toast->box.width, toast->box.height);
			for (int i = 0; toast->question && i < 2; i++) {
				struct wlr_box box = question_button(toast, i);
				fprintf(out, "%s{\"id\":\"%s\",\"text\":", i ? "," : ",\"buttons\":[",
					i ? "allow" : "refuse");
				qoo_json_string(out, i ? toast->yes : toast->no);
				fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}%s",
					toast->box.x + box.x, toast->box.y + box.y, box.width, box.height,
					i ? "]" : "");
			}
			fputc('}', out);
		}
	}
	fputs("]}", out);
}

/* ---- the D-Bus service ------------------------------------------------- */

#ifdef HAVE_SDBUS
static int method_capabilities(sd_bus_message *m, void *data, sd_bus_error *e) {
	sd_bus_message *reply = NULL;
	int r = sd_bus_message_new_method_return(m, &reply);
	if (r >= 0) r = sd_bus_message_open_container(reply, 'a', "s");
	if (r >= 0) r = sd_bus_message_append(reply, "s", "body");
	if (r >= 0) r = sd_bus_message_append(reply, "s", "actions");
	if (r >= 0) r = sd_bus_message_close_container(reply);
	if (r >= 0) r = sd_bus_send(NULL, reply, NULL);
	sd_bus_message_unref(reply);
	return r;
}

static int method_server_information(sd_bus_message *m, void *data,
		sd_bus_error *e) {
	return sd_bus_reply_method_return(m, "ssss", "qoo", "qoo", "0.2", "1.2");
}

static int method_notify(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct notify_bus *bus = data;
	struct qoo_notify *notify = bus->notify;
	struct qoo_server *server = notify->server;
	const char *app, *icon, *summary, *body;
	uint32_t replaces;
	int r = sd_bus_message_read(m, "susss", &app, &replaces, &icon, &summary,
		&body);
	if (r < 0) {
		return r;
	}
	/* Actions come as (key, label) pairs; "default" is what a click does. */
	bool default_action = false;
	r = sd_bus_message_enter_container(m, 'a', "s");
	if (r < 0) {
		return r;
	}
	const char *word;
	for (int i = 0; (r = sd_bus_message_read(m, "s", &word)) > 0; i++) {
		if (i % 2 == 0 && !strcmp(word, "default")) {
			default_action = true;
		}
	}
	if (r < 0 || (r = sd_bus_message_exit_container(m)) < 0) {
		return r;
	}
	uint8_t urgency = 1;
	const char *image = NULL, *entry = NULL; // (its picture, and the app's .desktop file)
	r = sd_bus_message_enter_container(m, 'a', "{sv}");
	if (r < 0) {
		return r;
	}
	while ((r = sd_bus_message_enter_container(m, 'e', "sv")) > 0) {
		const char *key;
		if ((r = sd_bus_message_read(m, "s", &key)) < 0) {
			return r;
		}
		if (!strcmp(key, "urgency") &&
				sd_bus_message_enter_container(m, 'v', "y") > 0) {
			sd_bus_message_read(m, "y", &urgency);
			sd_bus_message_exit_container(m);
		} else if ((!strcmp(key, "image-path") || !strcmp(key, "image_path") ||
				!strcmp(key, "desktop-entry")) &&
				sd_bus_message_enter_container(m, 'v', "s") > 0) {
			sd_bus_message_read(m, "s", key[0] == 'i' ? &image : &entry);
			sd_bus_message_exit_container(m);
		} else if ((r = sd_bus_message_skip(m, "v")) < 0) {
			return r;
		}
		if ((r = sd_bus_message_exit_container(m)) < 0) {
			return r;
		}
	}
	if (r < 0 || (r = sd_bus_message_exit_container(m)) < 0) {
		return r;
	}
	int32_t timeout;
	if ((r = sd_bus_message_read(m, "i", &timeout)) < 0) {
		return r;
	}
	if (timeout < 0 && urgency >= 2) {
		timeout = 0; // critical: stays until dismissed
	}

	/* (Which of them there is, is up to the app, or to what it uses for this.) */
	if (image && qoo_icon(image)) {
		icon = image;
	} else if (entry && entry[0] && !qoo_icon(icon)) {
		icon = qoo_icon_for_app_id(server, entry);
	}

	/* Whose program is this? */
	struct qoo_cursor *cursor = NULL;
	sd_bus_creds *creds = NULL;
	pid_t pid = 0;
	if (!bus->foreign_pids &&
			sd_bus_query_sender_creds(m, SD_BUS_CREDS_PID, &creds) >= 0) {
		if (sd_bus_creds_get_pid(creds, &pid) >= 0 && pid > 0) {
			cursor = qoo_cursor_for_pid(server, pid, NULL);
		}
		sd_bus_creds_unref(creds);
	}
	uint32_t id = notify_show(notify, bus, cursor, replaces, app, icon, summary,
		body, timeout, default_action, false, pid, NULL, 0, NULL, urgency >= 2);
	struct toast *toast = toast_by_id(notify, id);
	if (toast) {
		toast->sender = sd_bus_track_unref(toast->sender);
		if (default_action && toast->client &&
				sd_bus_track_new(bus->bus, &toast->sender, NULL, NULL) >= 0) {
			sd_bus_track_add_sender(toast->sender, m);
		}
	}
	return sd_bus_reply_method_return(m, "u", id);
}

static int method_close(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct notify_bus *bus = data;
	struct qoo_notify *notify = bus->notify;
	uint32_t id;
	int r = sd_bus_message_read(m, "u", &id);
	if (r < 0) {
		return r;
	}
	r = sd_bus_reply_method_return(m, "");
	struct toast *toast = toast_by_id(notify, id);
	if (toast && toast->bus == bus) {
		toast_destroy(toast, CLOSE_REQUESTED);
	}
	return r;
}

static const sd_bus_vtable notify_vtable[] = {
	SD_BUS_VTABLE_START(0),
	SD_BUS_METHOD("GetCapabilities", "", "as", method_capabilities,
		SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("Notify", "susssasa{sv}i", "u", method_notify,
		SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("CloseNotification", "u", "", method_close,
		SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_METHOD("GetServerInformation", "", "ssss", method_server_information,
		SD_BUS_VTABLE_UNPRIVILEGED),
	SD_BUS_SIGNAL("NotificationClosed", "uu", 0),
	SD_BUS_SIGNAL("ActivationToken", "us", 0),
	SD_BUS_SIGNAL("ActionInvoked", "us", 0),
	SD_BUS_VTABLE_END,
};

static void notify_bus_close(struct notify_bus *bus) {
	struct toast *toast;
	wl_list_for_each(toast, &bus->notify->toasts, link) {
		if (toast->bus == bus) {
			toast->sender = sd_bus_track_unref(toast->sender);
			toast->bus = NULL; // nobody left to tell about it
		}
	}
	if (bus->source) {
		wl_event_source_remove(bus->source);
	}
	if (bus->bus && !bus->path) {
		qoo_portal_close();
	}
	if (bus->bus) {
		qoo_media_bus_gone(bus->bus);
		sd_bus_close(bus->bus);
		sd_bus_unref(bus->bus);
	}
	wl_list_remove(&bus->link);
	free(bus->path);
	free(bus);
}

static int notify_bus_ready(int fd, uint32_t mask, void *data) {
	struct notify_bus *bus = data;
	int r;
	while ((r = sd_bus_process(bus->bus, NULL)) > 0) {
	}
	r = r < 0 ? r : sd_bus_get_events(bus->bus);
	if (r < 0 || (mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR))) {
		wlr_log(WLR_INFO, "notifications: %s went away",
			bus->path ? bus->path : "the session bus");
		notify_bus_close(bus);
		return 0;
	}
	/* (A bus that hangs must not have everybody's screen hang with it.) */
	wl_event_source_fd_update(bus->source, WL_EVENT_READABLE |
		(r & POLLOUT ? WL_EVENT_WRITABLE : 0));
	return 0;
}

/* Something was sent on that bus, and not from within notify_bus_ready. What does not go out at
 * once goes when there is room: a bus that reads nothing is not waited for. */
void qoo_notify_bus_sent(struct qoo_server *server, sd_bus *on) {
	struct notify_bus *bus;
	wl_list_for_each(bus, &server->notify->buses, link) {
		if (bus->bus == on && bus->source) {
			wl_event_source_fd_update(bus->source, WL_EVENT_READABLE | WL_EVENT_WRITABLE);
		}
	}
}

/* Become the notification service on a bus: the session bus (path NULL), or
 * the bus whose socket is at `path`. Returns NULL on success. */
static const char *notify_bus_open(struct qoo_notify *notify, const char *path) {
	sd_bus *sdbus = NULL;
	int r;
	if (path) {
		struct notify_bus *known;
		wl_list_for_each(known, &notify->buses, link) {
			if (known->path && !strcmp(known->path, path)) {
				return NULL; // already there
			}
		}
		char address[600];
		snprintf(address, sizeof(address), "unix:path=%s", path);
		r = sd_bus_new(&sdbus);
		if (r >= 0) r = sd_bus_set_address(sdbus, address);
		if (r >= 0) r = sd_bus_set_bus_client(sdbus, true);
		if (r >= 0) r = sd_bus_start(sdbus);
	} else {
		r = sd_bus_open_user(&sdbus);
	}
	if (r < 0) {
		sd_bus_unref(sdbus);
		wlr_log(WLR_INFO, "notifications: cannot reach %s (%s)",
			path ? path : "the session bus", strerror(-r));
		return "cannot connect to that bus";
	}
	struct notify_bus *bus = calloc(1, sizeof(*bus));
	bus->notify = notify;
	bus->bus = sdbus;
	bus->path = path ? strdup(path) : NULL;
	bus->foreign_pids = path != NULL;
	wl_list_insert(&notify->buses, &bus->link);
	r = sd_bus_add_object_vtable(sdbus, NULL, "/org/freedesktop/Notifications",
		"org.freedesktop.Notifications", notify_vtable, bus);
	if (r >= 0) {
		r = sd_bus_request_name(sdbus, "org.freedesktop.Notifications", 0);
	}
	bool others = r < 0;
	if (others) {
		wlr_log(WLR_INFO, "notifications: another notification service is "
			"already running on %s (%s); leaving them to it",
			path ? path : "the session bus", strerror(-r));
		if (path) {
			notify_bus_close(bus);
			return "another notification service owns that bus";
		}
	}
	if (!path) {
		qoo_portal_open(notify->server, sdbus);
	}
	bus->source = wl_event_loop_add_fd(notify->server->loop, sd_bus_get_fd(sdbus),
		WL_EVENT_READABLE, notify_bus_ready, bus);
	qoo_media_bus(notify->server, sdbus, bus->source, bus->foreign_pids); // (what plays is on it, too)
	notify_bus_ready(-1, 0, bus);
	if (others) {
		return "another notification service owns that bus";
	}
	wlr_log(WLR_INFO, "notifications: serving org.freedesktop.Notifications on %s",
		path ? path : "the session bus");
	return NULL;
}
#endif

/* Also answer notifications on the bus whose socket is at `path`. */
const char *qoo_notify_add_bus(struct qoo_server *server, const char *path) {
#ifdef HAVE_SDBUS
	return server->notify ? notify_bus_open(server->notify, path) :
		"notifications are off";
#else
	return "this build has no D-Bus support";
#endif
}

void qoo_notify_init(struct qoo_server *server) {
	struct qoo_notify *notify = calloc(1, sizeof(*notify));
	notify->server = server;
	wl_list_init(&notify->toasts);
	wl_list_init(&notify->buses);
	server->notify = notify;
#ifdef HAVE_SDBUS
	notify_bus_open(notify, NULL);
#endif
}
