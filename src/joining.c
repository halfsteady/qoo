/*
 * Coming in from a browser, switched on and off.
 *
 * qoo itself lets nobody in from elsewhere. That is what scripts/qoo-share opens: the page,
 * and the way in to it, where Tailscale says who somebody is. scripts/qoo-at-login has it do
 * that as soon as this machine has an address there, and again when that is another one. So
 * all there is here is the switch (`joining`): on, that is started, now and each time qoo
 * starts; off, it is stopped, and whoever came that way is gone.
 *
 * How it goes is for them to say, by `address` on the control socket: where others can come
 * in, or why they cannot yet. Sharing that somebody has begun without the switch (at login,
 * or by hand) is said there too, and is stopped by it all the same.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "shell.h"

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

/* Why nobody can come in although it is on, or NULL. */
const char *qoo_joining_trouble(struct qoo_server *server) {
	return server->address[0] || !wanted() ? NULL :
		server->address_why[0] ? server->address_why : "Starting…";
}

/* Who may switch it: an admin at the machine. Somebody who is here by a browser would
 * shut themselves out, and could not undo that. */
bool qoo_joining_may(struct qoo_cursor *cursor) {
	return qoo_cursor_admin(cursor) && qoo_cursor_local(cursor) && !qoo_lent(cursor);
}

static void start(struct qoo_server *server) {
	server->address_why[0] = '\0';
	if (!qoo_program_exists("qoo-at-login") || !qoo_program_exists("qoo-share")) {
		snprintf(server->address_why, sizeof(server->address_why), "qoo-share is not installed here.");
		return;
	}
	qoo_spawn(server, NULL, "exec qoo-at-login share");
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
		server->address_why[0] = '\0';
		if (qoo_program_exists("qoo-share")) {
			qoo_spawn(server, NULL, "exec qoo-share stop");
		}
	} else if (!server->address[0]) {
		start(server);
	}
}
