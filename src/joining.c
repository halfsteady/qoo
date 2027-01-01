/*
 * Coming in from a browser, switched on and off.
 *
 * qoo itself lets nobody in from elsewhere. That is what scripts/qoo-share opens: the page,
 * and the way in to it, where Tailscale says who somebody is. scripts/qoo-at-login has it do
 * that as soon as this machine has an address there, and again when that is another one. So
 * all there is here is the switch (`joining`): on, that is started, now and each time qoo
 * starts; off, all sharing of this session is stopped, and whoever came by it is gone.
 *
 * How it goes is for them to say, by `address` on the control socket: where others can come
 * in, or why they cannot yet. Sharing that somebody has begun without the switch (at login,
 * or by hand) is stopped by it all the same: where it says "off", nobody can come in.
 */
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "shell.h"

/* The two that are started from here, while they run. They take turns: one that shares,
 * begun while one that stops is at work, would be stopped with the rest. */
static struct errand {
	int fd; // a handle to its process
	struct wl_event_source *ends; // or NULL: it does not run
} sharing, stopping;
static uint32_t begun; // when `sharing` was

static bool wanted(void) {
	const char *how = getenv("QOO_JOINING"); // (the setting: see config.c)
	return how && !strcmp(how, "on");
}

/* Is there something to switch? */
bool qoo_joining_offered(struct qoo_server *server) {
	return server->address[0] || wanted() ||
		(qoo_program_exists("qoo-at-login") && qoo_program_exists("qoo-share"));
}

bool qoo_joining_on(struct qoo_server *server) {
	return server->address[0] || wanted();
}

/* Count a personal screen once, and each viewer of the main screen by
 * its pointer, even before it moves or if it shares a local cursor. */
bool qoo_joining_guests(struct qoo_server *server, char *line, size_t size) {
	const char *names[2];
	int n = 0;
	struct qoo_cursor *c;
	wl_list_for_each(c, &server->cursors, link) {
		if (!c->own || c->visits || c->who->agent) continue;
		if (n < 2) names[n] = qoo_person_called(c->who);
		n++;
	}
	struct qoo_device *d;
	wl_list_for_each(d, &server->devices, link) {
		if (d->kind != QOO_DEVICE_POINTER || !d->by || d->plug || d->guest || d->shut) continue;
		if (n < 2) names[n] = d->cursor && qoo_cursor_views(d->cursor) ?
			qoo_cursor_called(d->cursor) : "Someone at the main screen";
		n++;
	}
	if (line && n == 1) snprintf(line, size, "%s has to leave.", names[0]);
	if (line && n == 2) snprintf(line, size, "%s and %s have to leave.", names[0], names[1]);
	if (line && n > 2) snprintf(line, size, "%s, %s and %d other%s have to leave.",
		names[0], names[1], n - 2, n == 3 ? "" : "s");
	return n > 0;
}

/* Why nobody can come in although it is on, or NULL. */
const char *qoo_joining_trouble(struct qoo_server *server) {
	return !qoo_joining_on(server) ? NULL : server->address_why[0] ? server->address_why :
		server->address[0] ? NULL :
		/* (It ends at once if another is at it, begun at login: that one is as quick.) */
		sharing.ends || stopping.ends || qoo_now_msec() - begun < 10000 ? "Starting…" :
		"It was stopped. Turn this off and on again to start it.";
}

/* Was it from elsewhere that this cursor was last moved, or last typed with? Somebody at the
 * machine and somebody who looks at its screen in a browser can be at the same one. (What a
 * program makes for somebody elsewhere is a device of its connection to qoo. All that the
 * kernel has is at the machine, and belongs to no connection: a tablet that a program has
 * made there too, as qoo-spice does in a virtual machine.) */
static bool from_elsewhere(const struct qoo_cursor *cursor) {
	const struct qoo_device *last = cursor->last_pointer, *keys = cursor->last_keyboard;
	if (keys && (!last || cursor->key_seq > cursor->pointer_seq)) {
		last = keys;
	}
	return last && last->by && !last->plug;
}

/* Who may switch it: an admin at the machine. Somebody who is here by a browser would
 * shut themselves out, and could not undo that; also at the main screen, where they have a
 * cursor like anybody else, or the one of somebody at the machine. So this is asked when it is
 * pressed, too: by then it may be another hand. */
bool qoo_joining_may(struct qoo_cursor *cursor) {
	return qoo_cursor_admin(cursor) && qoo_cursor_local(cursor) && !qoo_lent(cursor) &&
		!qoo_cursor_views(cursor) && !from_elsewhere(cursor);
}

/* A switch or an answer in either place. True asks the caller to show the question. */
bool qoo_joining_press(struct qoo_launcher *launcher, bool off, bool confirmed) {
	struct qoo_cursor *by = launcher->cursor;
	struct qoo_server *server = by->server;
	bool asked = launcher->ending_sharing;
	launcher->ending_sharing = false;
	if (!qoo_joining_may(by) || off != qoo_joining_on(server)) return false;
	bool here = off && qoo_joining_guests(server, NULL, 0);
	if (confirmed && (!asked || !here)) return false;
	launcher->ending_sharing = here && !confirmed;
	if (!launcher->ending_sharing) qoo_setting_set(server, "joining", off ? "off" : "on");
	return launcher->ending_sharing;
}

static void forget(struct errand *errand) {
	if (errand->ends) {
		wl_event_source_remove(errand->ends);
		close(errand->fd);
		errand->ends = NULL;
	}
}

static void run(struct qoo_server *server, struct errand *errand, const char *command,
		wl_event_loop_fd_func_t done) {
	forget(errand);
	pid_t pid = qoo_spawn(server, NULL, command);
	errand->fd = pid > 0 ? (int)syscall(SYS_pidfd_open, pid, 0) : -1;
	if (errand->fd >= 0) {
		errand->ends = wl_event_loop_add_fd(server->loop, errand->fd, WL_EVENT_READABLE, done, server);
	}
}

static int sharing_over(int fd, uint32_t mask, void *data) {
	struct qoo_server *server = data;
	forget(&sharing);
	if (qoo_now_msec() - begun > 5000) { // (or there is one that was at it before, and has said why)
		server->address_why[0] = '\0';
	}
	return 0;
}

static void start(struct qoo_server *server) {
	begun = qoo_now_msec();
	if (!qoo_program_exists("qoo-at-login") || !qoo_program_exists("qoo-share")) {
		snprintf(server->address_why, sizeof(server->address_why), "qoo-share is not installed here.");
		return;
	}
	run(server, &sharing, "exec qoo-at-login share", sharing_over);
}

static int stopping_over(int fd, uint32_t mask, void *data) {
	struct qoo_server *server = data;
	forget(&stopping);
	if (wanted() && !server->address[0]) {
		start(server); // (it was switched on again meanwhile)
	}
	return 0;
}

/* qoo has started. */
void qoo_joining_begin(struct qoo_server *server) {
	if (wanted()) {
		start(server);
	}
}

/* The setting is another one. */
void qoo_joining_changed(struct qoo_server *server) {
	if (!wanted()) {
		/* The address may outlast the switch until the stop finishes. */
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (cursor->launcher) cursor->launcher->ending_sharing = false;
		}
		server->address_why[0] = '\0';
		if (sharing.ends) { // (it may not have got to where the other one finds it)
			syscall(SYS_pidfd_send_signal, sharing.fd, SIGTERM, NULL, 0);
			forget(&sharing);
		}
		if (!stopping.ends && qoo_program_exists("qoo-share")) {
			run(server, &stopping, "exec qoo-share stop", stopping_over);
		}
	} else if (!stopping.ends && !sharing.ends && !server->address[0]) {
		start(server);
	}
}

void qoo_joining_finish(void) {
	forget(&sharing);
	forget(&stopping);
}
