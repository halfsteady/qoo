/* Ask local apps once. Keep dispatching their questions and their answers
 * until everyone has closed their windows, or somebody stops the exit. */
#include <stdlib.h>
#include <string.h>

#include "shell.h"

enum phase { IDLE, CLOSING, POWER, TERMINALS, LEAVING, CANCELLED };

struct qoo_exit {
	enum phase phase;
	enum qoo_exit_action action;
	struct wl_event_source *timer;
	uint32_t by, serial, person, began, active, grace, timeout, generation;
	bool script, shown, raised;
	const char *reason;
	GArray *stopped; // which windows were still open when it was cancelled
};

static bool admin(struct qoo_cursor *c) {
	return c && !c->server->locked && c->who && c->who->admin &&
		!qoo_cursor_program(c) && !qoo_lent(c);
}

static struct qoo_cursor *requester(struct qoo_server *server) {
	struct qoo_exit *e = server->exiting;
	struct qoo_cursor *c = qoo_cursor_by_id(server, e->by);
	return admin(c) && c->serial == e->serial && c->who->id == e->person ? c : NULL;
}

static bool agent(struct qoo_toplevel *w) {
	struct qoo_person *who = qoo_person_by_id(w->server, w->opened_by);
	return w->loan || w->started_by[0] || (who && who->agent);
}

/* A client's connection, not its title, tells us it is a viewer.
 * Never forward a close to the Mac. Managed widgets come back by
 * themselves. A window laid there by hand is still a local window. */
static bool local(struct qoo_toplevel *w) {
	return w->mapped && !(w->widget && (w->hands || w->comes_back)) &&
		!qoo_hands_client(w->cseat->client);
}

static bool root(struct qoo_toplevel *w) {
	if (!local(w)) return false;
	struct qoo_toplevel *p = qoo_toplevel_parent(w);
	return !p || !local(p);
}

/* Decide once per map, before sending the first close. A client changing
 * its app id while we wait must never get a second close. */
static int terminals(struct qoo_server *server, bool mark) {
	struct qoo_app_list *entries = NULL;
	struct qoo_toplevel *w;
	int n = 0;
	wl_list_for_each(w, &server->toplevels, link) {
		if (!root(w)) continue;
		bool terminal = qoo_terminal_app(w->xdg_toplevel->app_id, &entries);
		if (terminal) n++;
		if (mark) w->terminal_opening = terminal ? w->opening : 0;
	}
	qoo_apps_free(entries);
	return n;
}

int qoo_exit_terminals(struct qoo_server *server) {
	return terminals(server, false);
}

static bool deferred(struct qoo_toplevel *w) {
	return w->terminal_opening && w->terminal_opening == w->opening;
}

static bool waits(struct qoo_toplevel *w) {
	return root(w) && !deferred(w) && !(w->server->exiting->shown && agent(w));
}

/* A hand-placed widget gets an ordinary close, never a request to remove it. */
static void ask_close(struct qoo_toplevel *w) {
	if (w->widget) wlr_xdg_toplevel_send_close(w->xdg_toplevel);
	else qoo_toplevel_close(w, NULL);
}

/* Show even a dialog the app hasn't marked modal. Only a modal one
 * prevents asking the main window to close in the first place. */
static struct qoo_toplevel *question(struct qoo_toplevel *w) {
	struct qoo_toplevel *other;
	wl_list_for_each(other, &w->server->toplevels, link) {
		if (other != w && local(other) && qoo_window_whole(other) == w) return other;
	}
	return w;
}

static bool known(struct qoo_cursor *c, struct qoo_toplevel *w) {
	return c && qoo_may_find(c, w);
}

/* No document titles or paths on another person's screen or in a script. */
static void label(struct qoo_cursor *c, struct qoo_toplevel *w, char text[160]) {
	if (!known(c, w)) {
		strcpy(text, "another person");
		return;
	}
	const char *id = w->xdg_toplevel->app_id;
	const char *name = id && id[0] ? qoo_app_name_for_id(w->server, id) : NULL;
	if (!name) name = id && id[0] ? id : "An app";
	struct qoo_person *who = qoo_person_by_id(w->server, w->opened_by);
	if (who && who != c->who) {
		snprintf(text, 160, "%s: ", who->name);
	} else {
		text[0] = '\0';
	}
	size_t at = strlen(text);
	qoo_text_copy(text + at, 160 - at, name);
}

static bool can_show(struct qoo_cursor *c, struct qoo_toplevel *w) {
	return known(c, w) && qoo_may_use(c, w);
}

bool qoo_exit_waiting(struct qoo_cursor *c, struct qoo_exit_waiting *info) {
	struct qoo_exit *e = c->server->exiting;
	if (!e || e->phase != CLOSING || !e->shown || !c->who || c->server->locked ||
			qoo_cursor_program(c) || qoo_lent(c)) return false;
	struct qoo_cursor *driver = c->visits ? qoo_visit_driver(c) : c;
	if (!driver || driver->who != c->who) return false;
	*info = (struct qoo_exit_waiting){
		.action = e->action == QOO_EXIT_QUIT ? "Quit" :
			e->action == QOO_EXIT_OFF ? "Shut down" : "Restart",
		.about = e->action == QOO_EXIT_QUIT ? "Qoo is about to quit." :
			e->action == QOO_EXIT_OFF ? "The computer is about to shut down." :
			e->action == QOO_EXIT_REBOOT ? "The computer is about to restart." :
			"Qoo is about to restart.",
		.after = e->action == QOO_EXIT_QUIT ? "Qoo quits after that." :
			e->action == QOO_EXIT_OFF ? "The computer shuts down after that." :
			e->action == QOO_EXIT_REBOOT ? "The computer restarts after that." :
			"Qoo restarts after that.",
		.requester = requester(c->server) == driver, .admin = admin(c) && admin(driver),
		.generation = e->generation * 31 + c->server->openings,
	};
	struct qoo_toplevel *w;
	wl_list_for_each(w, &c->server->toplevels, link) {
		if (!waits(w) || (!info->requester && w->opened_by != c->who->id)) continue;
		info->generation = info->generation * 31 + w->opening;
		if (info->count++ >= 4) continue;
		struct qoo_blocker *row = &info->rows[info->count - 1];
		label(c, w, row->label);
		struct qoo_person *who = qoo_person_by_id(c->server, w->opened_by);
		if (who && who != c->who && !qoo_person_cursor(who) && !qoo_audience_of(who)) {
			if (known(c, w)) qoo_text_copy(row->absent, sizeof(row->absent), who->name);
			info->generation++;
			continue;
		}
		struct qoo_toplevel *front = question(w);
		if (w->id && known(c, w) && can_show(c, front)) {
			row->id = w->id;
			row->hung = front->cseat->hung;
			row->show = !info->requester || !qoo_toplevel_with(front, c) ||
				!qoo_toplevel_visible(front) || c->focus != front || !qoo_plane_in_view(c, front);
		}
	}
	return info->count != 0;
}

static void cancel(struct qoo_server *server, const char *reason) {
	struct qoo_exit *e = server->exiting;
	e->stopped = g_array_new(false, false, sizeof(uint32_t));
	struct qoo_toplevel *w;
	wl_list_for_each(w, &server->toplevels, link) {
		if (waits(w)) g_array_append_val(e->stopped, w->opening);
	}
	e->phase = CANCELLED;
	e->reason = reason;
	wl_event_source_timer_update(e->timer, 0);
	qoo_exit_notes(server);
	qoo_reopen_thaw(server);
}

void qoo_exit_locked(struct qoo_server *server) {
	if (server->exiting && server->exiting->phase == CLOSING) cancel(server, "locked");
}

/* A terminal can hang up a job as soon as it gets a close. Nothing
 * can cancel the exit from here, including a refusal by logind. */
static void finish(struct qoo_server *server, bool now) {
	struct qoo_exit *e = server->exiting;
	if (!now) {
		bool first = e->phase != TERMINALS;
		if (first) e->began = qoo_now_msec();
		uint32_t elapsed = qoo_now_msec() - e->began;
		bool any = false;
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			if (!deferred(w) || !root(w)) continue;
			if (first) ask_close(w);
			any = true;
		}
		if (any && elapsed < e->grace) {
			e->phase = TERMINALS;
			wl_event_source_timer_update(e->timer, MIN(25u, e->grace - elapsed));
			return;
		}
	}
	e->phase = LEAVING;
	server->restart = e->action == QOO_EXIT_RESTART;
	wl_display_terminate(server->display);
}

static void commit(struct qoo_server *server, bool now) {
	struct qoo_exit *e = server->exiting;
	wl_event_source_timer_update(e->timer, 0);
	e->phase = LEAVING;
	e->reason = NULL;
	if (e->shown) qoo_exit_notes(server);
	if (e->action == QOO_EXIT_OFF || e->action == QOO_EXIT_REBOOT) {
		struct qoo_cursor *c = requester(server);
		enum qoo_power what = e->action == QOO_EXIT_OFF ? QOO_POWER_OFF : QOO_REBOOT;
		if (!c || !qoo_power_can(server, what)) {
			cancel(server, "power unavailable");
			return;
		}
		e->phase = POWER;
		/* The bus can stop answering without closing its socket. */
		wl_event_source_timer_update(e->timer, 30000);
		qoo_power_do(c, what);
		return;
	}
	finish(server, now);
}

void qoo_exit_power_done(struct qoo_server *server, bool ok) {
	struct qoo_exit *e = server->exiting;
	if (!e || e->phase != POWER) return;
	wl_event_source_timer_update(e->timer, 0);
	if (!ok) {
		cancel(server, "power request failed");
		return;
	}
	finish(server, false);
}

void qoo_exit_answer(struct qoo_cursor *c, uint32_t id, bool anyway) {
	struct qoo_server *server = c->server;
	struct qoo_exit_waiting info;
	if (!qoo_exit_waiting(c, &info)) return;
	if (id) {
		int i = 0;
		while (i < info.count && i < 4 && info.rows[i].id != id) i++;
		if (i >= info.count || i >= 4 || !info.rows[i].show) return;
		struct qoo_toplevel *w = qoo_toplevel_by_id(server, id);
		if (!w || !waits(w) || (!info.requester && w->opened_by != c->who->id) ||
				!known(c, w)) return;
		struct qoo_toplevel *front = question(w);
		if (can_show(c, front)) {
			if (info.requester) server->exiting->raised = true;
			qoo_desktop_visit(c, front);
		}
	} else if (info.admin && (!anyway || info.requester)) {
		if (anyway) commit(server, false);
		else cancel(server, "not now");
	}
}

void qoo_exit_input(struct qoo_toplevel *w, struct qoo_cursor *c) {
	struct qoo_exit *e = c->server->exiting;
	if (!e || e->phase != CLOSING || !w || !c->who || c->who->agent ||
			qoo_cursor_program(c) || qoo_lent(c)) return;
	struct qoo_toplevel *whole = qoo_window_whole(w);
	if (waits(whole) && !agent(whole)) e->active = qoo_now_msec();
}

static int poll_windows(void *data) {
	struct qoo_server *server = data;
	struct qoo_exit *e = server->exiting;
	if (e->phase == TERMINALS) {
		finish(server, false);
		return 0;
	}
	if (e->phase == POWER) {
		qoo_power_finish(); // drop the pending call, including a late reply
		return 0;
	}
	if (e->phase != CLOSING) return 0;
	struct qoo_cursor *c = requester(server);
	if (server->locked || (!c && !e->script)) {
		cancel(server, server->locked ? "locked" : "permission changed");
		return 0;
	}
	uint32_t now = qoo_now_msec();
	e->shown |= now - e->began >= e->grace;
	struct qoo_toplevel *w, *ask = NULL;
	bool any = false;
	wl_list_for_each(w, &server->toplevels, link) {
		if (!waits(w)) continue;
		any = true;
		if (e->shown && !e->raised && c && !ask && w->opened_by == c->who->id) {
			struct qoo_toplevel *front = question(w);
			if (front != w && can_show(c, front)) ask = front;
		}
	}
	if (!any) {
		commit(server, false);
	} else if (now - e->active >= e->timeout) {
		cancel(server, "timeout");
	} else {
		if (ask) {
			e->raised = true;
			qoo_desktop_visit(c, ask);
		}
		if (e->shown) qoo_exit_notes(server);
		wl_event_source_timer_update(e->timer, e->shown ? 100 : 25);
	}
	return 0;
}

/* Shorter intervals allow the same clock and event path in tests. */
static uint32_t interval(const char *name, int usual) {
	const char *text = getenv(name);
	int ms = text ? atoi(text) : 0;
	return ms > 0 && ms < usual ? ms : usual;
}

const char *qoo_exit_begin(struct qoo_server *server, struct qoo_cursor *by,
		enum qoo_exit_action action, bool now) {
	if ((!by && server->ipc_cursor) || (by && !admin(by))) return "not allowed";
	if (by && by->visits) {
		struct qoo_cursor *driver = qoo_visit_driver(by);
		if (!admin(driver) || driver->who != by->who) return "not allowed";
		by = driver;
	}
	if (server->locked && !(action == QOO_EXIT_QUIT && now)) return "the screen is locked";
	if ((action == QOO_EXIT_OFF && !qoo_power_can(server, QOO_POWER_OFF)) ||
			(action == QOO_EXIT_REBOOT && !qoo_power_can(server, QOO_REBOOT))) return "power unavailable";
	if (action == QOO_EXIT_RESTART && !server->can_restart)
		return "restart is available at console login and with ./dev hw";
	struct qoo_exit *e = server->exiting;
	if (!e) {
		e = calloc(1, sizeof(*e));
		if (!e) return "cannot start closing";
		e->timer = wl_event_loop_add_timer(server->loop, poll_windows, server);
		if (!e->timer) {
			free(e);
			return "cannot wait for windows";
		}
		server->exiting = e;
	}
	if (e->phase == LEAVING) return NULL;
	if (e->phase == POWER) return "waiting for the computer";
	if (now) {
		e->action = action;
		commit(server, true);
		return NULL;
	}
	if (e->phase == CLOSING || e->phase == TERMINALS)
		return e->action == action ? NULL : "already closing for another action";

	struct qoo_cursor *c = by ? by : qoo_cursor_by_id(server, 1);
	g_clear_pointer(&e->stopped, g_array_unref);
	*e = (struct qoo_exit){
		.phase = CLOSING, .action = action, .timer = e->timer, .script = !by,
		.by = c ? c->id : 0, .serial = c ? c->serial : 0, .person = c && c->who ? c->who->id : 0,
		.generation = e->generation + 1,
		.grace = interval("QOO_EXIT_GRACE_MS", 2000),
		.timeout = interval("QOO_EXIT_TIMEOUT_MS", 60000),
	};
	struct qoo_toplevel *w;
	terminals(server, true);
	bool saved = false;
	wl_list_for_each(w, &server->toplevels, link) {
		if (!root(w)) continue;
		if (!saved && !qoo_reopen_freeze(server)) {
			cancel(server, "could not save the session");
			return e->reason;
		}
		saved = true;
		if (!deferred(w) && !qoo_toplevel_asks(w, NULL)) {
			ask_close(w);
			qoo_reopen_closing(w);
		}
	}
	e->began = e->active = qoo_now_msec();
	poll_windows(server);
	return NULL;
}

void qoo_exit_status(struct qoo_server *server, FILE *out) {
	struct qoo_exit *e = server->exiting;
	enum phase phase = e ? e->phase : IDLE;
	fputs("{\"ok\":true,\"quit\":{\"state\":", out);
	qoo_json_string(out, phase == IDLE ? "idle" : phase == LEAVING ? "quitting" :
		phase == CANCELLED ? "cancelled" : "waiting");
	if (e && e->reason) {
		fputs(",\"reason\":", out);
		qoo_json_string(out, e->reason);
	}
	fputs(",\"windows\":[", out);
	if (phase == CLOSING || phase == CANCELLED) {
		struct qoo_cursor *c = requester(server);
		struct qoo_toplevel *w;
		bool first = true;
		wl_list_for_each(w, &server->toplevels, link) {
			if (!waits(w)) continue;
			if (phase == CANCELLED) {
				guint i = 0;
				while (i < e->stopped->len && g_array_index(e->stopped, uint32_t, i) != w->opening) i++;
				if (i == e->stopped->len) continue;
			}
			char name[160];
			label(c, w, name);
			if (!first) fputc(',', out);
			qoo_json_string(out, name);
			first = false;
		}
	}
	fputs("]}}", out);
}

void qoo_exit_finish(struct qoo_server *server) {
	if (!server->exiting) return;
	wl_event_source_remove(server->exiting->timer);
	g_clear_pointer(&server->exiting->stopped, g_array_unref);
	free(server->exiting);
	server->exiting = NULL;
}
