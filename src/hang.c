/*
 * Apps that have stopped answering. Whoever goes to a window, or presses something there or
 * closes it, has its app asked whether it still hears us (a ping of xdg-shell, of which a
 * healthy one notices nothing). If there is no answer for a few seconds its windows say so and
 * are dimmed, and what closes them asks first whether to force it to quit. The moment it
 * answers all of that is over.
 *
 * While it lasts its window is like one that somebody may move and not use: clicks in it are
 * kept from the app. They would all be done at once when it is back.
 *
 * The time is counted here, in ticks, and not left to wlroots: that forgets the question when
 * the time is up, and then takes no answer to it. (And a machine that was asleep for an hour
 * has not waited for an hour: it is one tick.)
 */
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "shell.h"

#ifndef SO_PEERPIDFD
#define SO_PEERPIDFD 77
#endif

enum { PATIENCE = 10, FAREWELL = 4 }; // ticks, till it counts as hanging; and to be gone

bool qoo_responds(const struct qoo_toplevel *toplevel) {
	return !toplevel->cseat->hung;
}

/* ---- how it looks ---------------------------------------------------------- */

static bool lets_through(struct wlr_scene_buffer *buffer, double *sx, double *sy) {
	return false; // (what is under it is what is pointed at)
}

static struct wlr_scene_buffer *lay(struct wlr_scene_tree *over, struct wlr_buffer *buffer) {
	struct wlr_scene_buffer *node = wlr_scene_buffer_create(over, NULL);
	if (node) {
		node->point_accepts_input = lets_through;
		qoo_scene_set_buffer(node, buffer);
	}
	wlr_buffer_drop(buffer);
	return node;
}

/* A part of the veil: a corner that is so round, or (0) what is laid out over all the rest. */
struct veil {
	int round;
	bool right, bottom;
};

static void veil_draw(cairo_t *cr, const void *with) {
	const struct veil *veil = with;
	double r = veil->round;
	cairo_set_source_rgba(cr, 0.07, 0.08, 0.10, 0.55);
	if (veil->round) {
		cairo_translate(cr, veil->right ? r : 0, veil->bottom ? r : 0);
		cairo_scale(cr, veil->right ? -1 : 1, veil->bottom ? -1 : 1);
		qoo_rounded_rect(cr, 0, 0, 4 * r, 4 * r, r);
		cairo_fill(cr);
	} else {
		cairo_paint(cr);
	}
}

static void veil_lay(struct wlr_scene_tree *over, int round, bool right, bool bottom,
		struct wlr_box at) {
	if (at.width <= 0 || at.height <= 0) {
		return;
	}
	struct veil veil;
	memset(&veil, 0, sizeof(veil)); // (they are compared as they are in memory)
	veil.round = round;
	veil.right = right;
	veil.bottom = bottom;
	int size = round ? round : 8;
	struct wlr_buffer *buffer = qoo_drawn(size, size, veil_draw, &veil, sizeof(veil));
	struct wlr_scene_buffer *node = buffer ? wlr_scene_buffer_create(over, NULL) : NULL;
	if (!node) {
		return;
	}
	node->point_accepts_input = lets_through;
	qoo_scene_set_buffer(node, buffer);
	if (!round) {
		/* (Made larger, its edges would fade: what is shown is the middle of it.) */
		struct wlr_fbox middle = {buffer->width / 4.0, buffer->height / 4.0,
			buffer->width / 2.0, buffer->height / 2.0};
		wlr_scene_buffer_set_source_box(node, &middle);
		wlr_scene_buffer_set_dest_size(node, at.width, at.height);
	}
	wlr_scene_node_set_position(&node->node, at.x, at.y);
}

/* A veil over what the app has drawn, as round as that is, and the words, if there is no title
 * bar to say it or that does not. (`brief`: where there is no room for them, if not NULL.) */
static void dim(struct qoo_toplevel *toplevel, const char *say, const char *brief) {
	int w = toplevel->content_w, h = toplevel->content_h;
	toplevel->veil = wlr_scene_tree_create(toplevel->surface_tree);
	if (!toplevel->veil) {
		return;
	}
	wlr_scene_node_place_above(&toplevel->veil->node, &toplevel->content_tree->node);
	int high[2]; // so much of it is beside a round corner, at the top and at the bottom
	for (int k = 0; k < 2; k++) {
		int r[2];
		for (int i = 0; i < 2; i++) {
			const struct qoo_edges *e = &toplevel->edges;
			r[i] = e->under[2 * k + i] ? e->round[2 * k + i] - QOO_BORDER : 0;
		}
		high[k] = r[0] > r[1] ? r[0] : r[1];
		int y = k ? h - high[k] : 0;
		for (int i = 0; i < 2; i++) {
			int x = i ? w - r[1] : 0;
			veil_lay(toplevel->veil, r[i], i, k, (struct wlr_box){x, k ? h - r[i] : 0, r[i], r[i]});
			veil_lay(toplevel->veil, 0, false, false,
				(struct wlr_box){x, k ? y : r[i], r[i], high[k] - r[i]});
		}
		veil_lay(toplevel->veil, 0, false, false, (struct wlr_box){r[0], y, w - r[0] - r[1], high[k]});
	}
	veil_lay(toplevel->veil, 0, false, false, (struct wlr_box){0, high[0], w, h - high[0] - high[1]});
	if (say) {
		static const float white[4] = {0.93f, 0.94f, 0.96f, 1.0f};
		int whole, tall;
		qoo_text_size("Sans Bold 12", say, 0, &whole, &tall);
		say = brief && whole > w - 16 ? brief : say;
		struct wlr_buffer *words = qoo_draw_text(say, "Sans Bold 12", white, NULL,
			w > 16 ? w - 16 : 1, 0, 0);
		int width = 0, height = 0;
		if (words) {
			qoo_buffer_size(words, &width, &height);
			struct wlr_scene_buffer *node = lay(toplevel->veil, words);
			if (node) {
				wlr_scene_node_set_position(&node->node, (w - width) / 2, (h - height) / 2);
			}
		}
	}
}

/* A veil over it, if there is a reason for one now: its app hangs, or it is in use on the Mac
 * that it is of (handoff.c). An unmapped window is absent from show() when the app starts
 * answering again. */
void qoo_hang_veil(struct qoo_toplevel *toplevel) {
	if (toplevel->veil) {
		wlr_scene_node_destroy(&toplevel->veil->node);
		toplevel->veil = NULL;
	}
	if (!toplevel->mapped || toplevel->widget) {
		return;
	} else if (!qoo_responds(toplevel)) {
		dim(toplevel, qoo_toplevel_titlebar(toplevel) == 0 ? "Not responding" : NULL, NULL);
	} else if (qoo_handoff_away(toplevel)) {
		dim(toplevel, "In use on the Mac", "On the Mac");
	}
}

/* (Those who look at a copy of a window do not see that by themselves. And what is under a
 * pointer there is something else now.) */
static void veiled(struct qoo_server *server) {
	qoo_plane_touch_all(server);
	qoo_audience_touch(server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

void qoo_toplevel_dim(struct qoo_toplevel *toplevel) {
	qoo_hang_veil(toplevel);
	veiled(toplevel->server);
}

static void show(struct qoo_cseat *cs) {
	struct qoo_server *server = cs->server;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		if (toplevel->cseat != cs || toplevel->widget) {
			continue;
		}
		qoo_hang_veil(toplevel);
		qoo_toplevel_refresh_focus(toplevel);
	}
	/* (And a question that was asked may have answered itself.) */
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_launcher_follow(cursor);
	}
	veiled(server);
}

/* ---- asking ---------------------------------------------------------------- */

static bool waits(struct qoo_cseat *cs) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &cs->server->toplevels, link) {
		if (toplevel->cseat == cs && toplevel->xdg_toplevel->base->client->ping_serial) {
			return true;
		}
	}
	return false;
}

static void ask(struct qoo_cseat *cs) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &cs->server->toplevels, link) {
		if (toplevel->cseat == cs && toplevel->mapped && !toplevel->widget) {
			cs->unanswered = 1;
			wlr_xdg_surface_ping(toplevel->xdg_toplevel->base);
			return;
		}
	}
}

static int tick(void *data) {
	struct qoo_server *server = data;
	bool more = false;
	struct qoo_cseat *cs, *tmp;
	wl_list_for_each_safe(cs, tmp, &server->cseats, link) {
		if (cs->ending && ++cs->ending > FAREWELL) {
			wl_client_destroy(cs->client); // (it could not be stopped: we let go of it)
			continue;
		}
		if (cs->unanswered && !waits(cs)) {
			cs->unanswered = 0;
			if (cs->hung) {
				cs->hung = false;
				show(cs);
			}
			if (cs->ask_again) {
				cs->ask_again = false;
				ask(cs);
			}
		} else if (cs->unanswered && !cs->hung && ++cs->unanswered > PATIENCE) {
			cs->hung = true;
			show(cs);
		}
		more = more || cs->unanswered || cs->ending;
	}
	server->hang_on = more;
	if (more) {
		wl_event_source_timer_update(server->hang_timer, server->hang_ms);
	}
	return 0;
}

static void start(struct qoo_server *server) {
	if (server->hang_timer && !server->hang_on) {
		server->hang_on = true;
		wl_event_source_timer_update(server->hang_timer, server->hang_ms);
	}
}

/* Somebody is at work there: is the app? (Once in a tick at most: it is not to be woken for
 * each key.) */
void qoo_hang_ask(struct qoo_cseat *cs) {
	if (cs->unanswered) {
		cs->ask_again = true; // (it may have answered the last time and not do so now)
		return;
	}
	ask(cs);
	if (cs->unanswered) {
		start(cs->server);
	}
}

/* ---- making it quit -------------------------------------------------------- */

static bool of_process(struct qoo_toplevel *other, struct qoo_toplevel *toplevel) {
	return other->cseat == toplevel->cseat ||
		(toplevel->cseat->pid > 1 && other->cseat->pid == toplevel->cseat->pid);
}

/* How many windows go with it if this one's app is forced to quit; 0: that is not for this
 * cursor to do. It takes all of them, so it is for who may close all of them. An agent has
 * no part in it: what it started itself it can stop itself. */
int qoo_force_count(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (!cursor || qoo_lent(cursor) || (cursor->guest && !cursor->own) ||
			toplevel->cseat->pid == getpid()) {
		return 0;
	}
	int count = 0;
	struct qoo_toplevel *other;
	wl_list_for_each(other, &toplevel->server->toplevels, link) {
		if (!other->mapped || !of_process(other, toplevel)) {
			continue;
		}
		if (other->widget || !qoo_may(cursor, other, QOO_CLOSE) || qoo_home_untold(cursor, other)) {
			return 0;
		}
		count++;
	}
	return count;
}

/* The process at the other end, by a handle to it: its number can be another's by now, if it
 * left its line to a child and is gone. (An old kernel has no such handles.) */
static bool stop(struct qoo_cseat *cs) {
	int fd = -1;
	socklen_t size = sizeof(fd);
	if (cs->pid <= 1) {
		return false; // (it is somewhere that has no numbers here)
	}
	if (getsockopt(wl_client_get_fd(cs->client), SOL_SOCKET, SO_PEERPIDFD, &fd, &size) == 0 &&
			fd >= 0) {
		bool done = syscall(SYS_pidfd_send_signal, fd, SIGKILL, NULL, 0) == 0;
		close(fd);
		return done;
	}
	return errno == ENOPROTOOPT && kill(cs->pid, SIGKILL) == 0;
}

/* (Asked again whether they may: it was a question, and that takes time to answer.) */
bool qoo_force_quit(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	struct qoo_cseat *cs = toplevel->cseat;
	if (qoo_responds(toplevel) || !qoo_force_count(cursor, toplevel)) {
		return false;
	}
	bool done = stop(cs);
	wlr_log(WLR_INFO, "Forcing process %d to quit%s", (int)cs->pid, done ? "" : ": cutting it off");
	/* Its windows go when its end of the line does. If that takes long, ours goes. */
	cs->ending = done ? 1 : FAREWELL;
	start(cs->server);
	return true;
}

/* ---------------------------------------------------------------------------- */

void qoo_hang_init(struct qoo_server *server) {
	const char *ms = getenv("QOO_NOT_RESPONDING_MS"); // (for the tests)
	int all = ms ? atoi(ms) : 5000;
	server->hang_ms = all >= PATIENCE * 10 ? all / PATIENCE : 10;
	server->hang_timer = wl_event_loop_add_timer(server->loop, tick, server);
	server->xdg_shell->ping_timeout = INT32_MAX;
}

void qoo_hang_finish(struct qoo_server *server) {
	if (server->hang_timer) {
		wl_event_source_remove(server->hang_timer);
		server->hang_timer = NULL;
	}
}
