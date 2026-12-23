/*
 * What became of a program that an agent started.
 *
 * A program that was started need not open a window soon, or at all; and the one
 * that opens it may be another, which has been running all along. So whoever acts
 * for an agent is given a name for what was started, and can ask once which window
 * came of it. The answer is one that carries the token of that very launch (see
 * qoo_spawn_app), or none. What is only likely (the same name, the same process, the
 * next window there was) is left for the agent to look at: it would type there.
 *
 * That it was not told of a window says nothing. One that is not for it to see is
 * as good as none, and it hears that no sooner and no differently.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

/* A window that takes longer than this to open is not waited for. And there is three
 * times as long to ask: whoever has started two things asks for one at a time. */
static uint32_t wait_ms(void) {
	const char *wait = getenv("QOO_LAUNCHED_MS"); // (for the tests)
	return wait ? (uint32_t)atoi(wait) : 10000;
}

static uint32_t expires_ms(void) {
	return 3 * wait_ms();
}

/* How much of a window whoever has this cursor is told of (NULL: the person at the
 * desk): nothing, that there is one, or what it is. */
enum qoo_level qoo_level_told(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	if (!cursor) {
		return QOO_ALL;
	} else if ((cursor->fence && toplevel->output != cursor->fence) ||
			(toplevel->output && !qoo_desktop_open_to(toplevel->output,
			toplevel->desktop, cursor))) {
		return QOO_NOTHING; // (on another screen, or a desktop it is kept off)
	}
	return qoo_level_of(cursor->who, toplevel, NULL);
}

static void receipt_name(struct qoo_grant *grant, struct qoo_receipt *receipt,
		char *name, size_t size, uint32_t epoch) {
	snprintf(name, size, "L%08x-%u-%u", epoch, grant->id, receipt->number);
}

/* Its cursor has just started something, by what it was let do: the words about
 * that which go into the answer. `before` is what server->launches was. */
void qoo_launched_write(struct qoo_server *server, struct qoo_grant *grant,
		uint32_t before, FILE *out) {
	struct qoo_launch *launch = server->launches != before ?
		qoo_launch_by_number(server, server->launches) : NULL;
	if (!launch || launch->cursor_id != grant->cursor) {
		return;
	}
	uint32_t now = qoo_now_msec();
	struct qoo_receipt *receipt = NULL;
	for (int i = 0; i < QOO_RECEIPTS && !receipt; i++) {
		struct qoo_receipt *at = &grant->receipts[i];
		if (!at->number || now - at->time >= expires_ms()) {
			receipt = at;
		}
	}
	if (!receipt) { // (it has started a lot, and has not asked)
		fputs(",\"launch\":null,\"state\":\"started\",\"tracking\":\"unavailable\"", out);
		return;
	}
	*receipt = (struct qoo_receipt){.number = ++grant->launched, .launch = launch->number,
		.time = launch->time, .revision = grant->revision, .locks = server->locks};
	char name[48];
	receipt_name(grant, receipt, name, sizeof(name), qoo_epoch(server));
	fprintf(out, ",\"launch\":\"%s\",\"state\":\"started\",\"wait_ms\":%u,"
		"\"expires_ms\":%u", name, wait_ms(), expires_ms());
}

/* That window has opened, and is where it is going to be: it came of that launch. */
void qoo_launched_window(struct qoo_toplevel *toplevel, uint32_t launch) {
	struct qoo_server *server = toplevel->server;
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		for (int i = 0; i < QOO_RECEIPTS; i++) {
			struct qoo_receipt *receipt = &grant->receipts[i];
			if (!receipt->number || receipt->launch != launch) {
				continue;
			}
			receipt->launch = 0; // (it is one window, or none)
			if (qoo_now_msec() - receipt->time < wait_ms() && qoo_level_told(
					qoo_cursor_by_id(server, grant->cursor), toplevel) >= QOO_SEE) {
				receipt->window = toplevel->id;
				receipt->mapped_at = toplevel->mapped_at;
			}
		}
	}
}

/* Which window came of what it calls by that name? Once that has been said, or it is
 * too late, there is nothing by that name. */
enum qoo_launched qoo_launched_look(struct qoo_server *server, struct qoo_grant *grant,
		const char *name, uint32_t *window) {
	struct qoo_receipt *receipt = NULL;
	for (int i = 0; i < QOO_RECEIPTS && !receipt; i++) {
		char its[48];
		receipt_name(grant, &grant->receipts[i], its, sizeof(its), qoo_epoch(server));
		if (grant->receipts[i].number && !strcmp(its, name)) {
			receipt = &grant->receipts[i];
		}
	}
	if (!receipt) {
		return QOO_LAUNCH_UNKNOWN;
	}
	uint32_t age = qoo_now_msec() - receipt->time;
	if (age >= expires_ms() || receipt->revision != grant->revision ||
			receipt->locks != server->locks) {
		receipt->number = 0;
		return QOO_LAUNCH_UNKNOWN;
	}
	struct qoo_toplevel *toplevel = receipt->window ?
		qoo_toplevel_by_id(server, receipt->window) : NULL;
	if (toplevel && toplevel->mapped && toplevel->mapped_at == receipt->mapped_at &&
			qoo_level_told(qoo_cursor_by_id(server, grant->cursor), toplevel) >= QOO_SEE) {
		*window = toplevel->id;
		receipt->number = 0;
		return QOO_LAUNCH_MATCHED;
	} else if (age < wait_ms()) {
		return QOO_LAUNCH_WAITING;
	}
	receipt->number = 0;
	return QOO_LAUNCH_UNCONFIRMED;
}
