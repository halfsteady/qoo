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
#include <time.h>

#include "qoo.h"

/* A window that takes longer than this to open is not waited for. And there is three
 * times as long to ask: whoever has started two things asks for one at a time. */
static uint64_t wait_ms(void) {
	const char *wait = getenv("QOO_LAUNCHED_MS"); // (for the tests)
	return wait ? (uint64_t)atoi(wait) : 10000;
}

static uint64_t expires_ms(void) {
	return 3 * wait_ms();
}

/* (qoo_now_msec() begins anew after 49 days, and somebody may ask then.) */
static uint64_t now_ms(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (uint64_t)now.tv_sec * 1000 + (uint64_t)now.tv_nsec / 1000000;
}

/* There is something, and it can be asked about still. (What a share saw before it was
 * paused, or before the screen was locked, does not count any more.) */
static bool receipt_good(struct qoo_server *server, struct qoo_grant *grant,
		struct qoo_receipt *receipt) {
	return receipt->number && now_ms() - receipt->began < expires_ms() &&
		receipt->revision == grant->revision && receipt->locks == server->locks;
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
	struct qoo_receipt *receipt = NULL;
	for (int i = 0; i < QOO_RECEIPTS && !receipt; i++) {
		if (!receipt_good(server, grant, &grant->receipts[i])) {
			receipt = &grant->receipts[i];
		}
	}
	if (!receipt) { // (it has started a lot, and has not asked)
		fputs(",\"launch\":null,\"state\":\"started\",\"tracking\":\"unavailable\"", out);
		return;
	}
	*receipt = (struct qoo_receipt){.number = ++grant->launched, .launch = launch->number,
		.began = now_ms(), .revision = grant->revision, .locks = server->locks};
	char name[48];
	receipt_name(grant, receipt, name, sizeof(name), qoo_epoch(server));
	fprintf(out, ",\"launch\":\"%s\",\"state\":\"started\",\"wait_ms\":%u,"
		"\"expires_ms\":%u", name, (unsigned)wait_ms(), (unsigned)expires_ms());
}

/* Does somebody wait for the window that comes of it? */
bool qoo_launched_awaits(struct qoo_server *server, uint32_t launch) {
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		for (int i = 0; launch && i < QOO_RECEIPTS; i++) {
			struct qoo_receipt *receipt = &grant->receipts[i];
			if (receipt->launch == launch && receipt_good(server, grant, receipt) &&
					now_ms() - receipt->began < wait_ms()) {
				return true;
			}
		}
	}
	return false;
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
			if (now_ms() - receipt->began < wait_ms() && qoo_level_told(
					qoo_cursor_by_id(server, grant->cursor), toplevel) >= QOO_SEE) {
				receipt->window = toplevel->id;
				receipt->opening = toplevel->opening;
			}
		}
	}
}

/* Asking the person at the desk for more of one window. The receipt is the
 * share's, even if the connection that asked has gone away. */
static bool recent(const struct qoo_window_request *request, uint64_t now) {
	return request->name[0] && (request->toast || now - request->finished < 60000);
}

/* After so many that came to nothing within a minute, it leaves its person alone. */
#define MOST_REFUSED 3

/* What somebody else has written stays on its own line, in its own quotation marks,
 * and the way round it is read. */
static void one_line(char *to, size_t size, const char *from) {
	qoo_text_copy(to, size, from);
	unsigned char *s = (unsigned char *)to;
	for (; *s; s++) {
		if (*s < 32 || *s == 127) {
			*s = ' ';
		} else if (s[0] == 0xc2 && s[1] >= 0x80 && s[1] <= 0x9f) {
			memset(s, ' ', 2);
		} else if (s[0] == 0xe2 && s[1] == 0x80 && s[2] >= 0x9c && s[2] <= 0x9f) {
			memcpy(s, " \" ", 3);
		} else if (s[0] == 0xe2 && ((s[1] == 0x80 && s[2] >= 0x8b && s[2] <= 0x8f) ||
				(s[1] == 0x80 && s[2] >= 0xa8 && s[2] <= 0xae) ||
				(s[1] == 0x81 && s[2] >= 0xa0 && s[2] <= 0xaf))) {
			memset(s, ' ', 3);
		}
	}
}

/* Returns the name of the question, or NULL and why there is none. */
const char *qoo_window_ask(struct qoo_server *server, struct qoo_grant *grant,
		struct qoo_toplevel *window, enum qoo_level to, const char *reason,
		const char **why_not) {
	if (window->output && window->output->home) {
		*why_not = "a question about a home cannot go to the main screen";
		return NULL;
	}
	struct qoo_window_request *slot = NULL;
	uint64_t now = now_ms();
	int refused = 0;
	for (int i = 0; i < QOO_RECEIPTS; i++) {
		struct qoo_window_request *r = &grant->requests[i];
		if (!recent(r, now) || (r->collected && (r->allowed || r->withdrawn))) {
			slot = r;
		} else if (r->toast) {
			*why_not = "you have asked for a window already, and there is no answer yet";
			return NULL;
		} else if (!r->allowed && !r->withdrawn && r->window == window->id) {
			*why_not = "that was refused, or not answered: ask again in a minute, if at all";
			return NULL;
		}
		refused += recent(r, now) && !r->allowed && !r->withdrawn;
	}
	if (refused >= MOST_REFUSED) {
		*why_not = "nothing that you asked for in the last minute was allowed: do without";
		return NULL;
	} else if (!slot) {
		*why_not = "you have asked for a great many windows: ask again in a minute";
		return NULL;
	}
	char agent[64], title[80], why[121], body[768], wants[200];
	one_line(agent, sizeof(agent), grant->label);
	one_line(title, sizeof(title), qoo_toplevel_title(window));
	one_line(why, sizeof(why), reason);
	enum qoo_level from = qoo_level_told(server->ipc_cursor, window);
	char named[100];
	snprintf(named, sizeof(named), "“%s”", title);
	if (to == QOO_SEE) {
		snprintf(wants, sizeof(wants), "see %s. It could not click or type there", named);
	} else { // (what is new for it)
		size_t n = (size_t)snprintf(wants, sizeof(wants), "%s%s", from >= QOO_SEE ? "" : "see ",
			from >= QOO_SEE ? "" : named);
		n += (size_t)snprintf(wants + n, sizeof(wants) - n, "%s", n ? ", and to " : "");
		qoo_level_words(QOO_SEE | (to & ~from), from >= QOO_SEE ? named : "it", "it",
			wants + n, sizeof(wants) - n);
	}
	/* (What it says for itself comes last: that pushes nothing out of sight.) */
	snprintf(body, sizeof(body), "“%s” wants to %s.\n"
		"That is for this window only, until it closes or the share ends.\n"
		"Leave this alone to refuse.%s%s%s", agent, wants,
		why[0] ? "\nIt says: “" : "", why, why[0] ? "”" : "");
	uint32_t toast = qoo_notify_window(server, agent, to == QOO_SEE ?
		"Let an agent see a window?" : "Let an agent use a window?", body);
	if (!toast) {
		*why_not = "the person at the desk is being asked something else: ask again soon";
		return NULL;
	}
	*slot = (struct qoo_window_request){
		.window = window->id, .opening = window->opening, .toast = toast,
		.revision = grant->revision, .locks = server->locks,
		.from = from, .to = to,
	};
	snprintf(slot->name, sizeof(slot->name), "W%08x-%u-%u",
		qoo_epoch(server), grant->id, ++grant->requested);
	return slot->name;
}

struct qoo_window_request *qoo_window_result(struct qoo_server *server,
		struct qoo_grant *grant, const char *name) {
	uint64_t now = now_ms();
	for (int i = 0; i < QOO_RECEIPTS; i++) {
		struct qoo_window_request *r = &grant->requests[i];
		if (recent(r, now) && !r->collected && r->revision == grant->revision &&
				r->locks == server->locks && !strcmp(r->name, name)) {
			return r;
		}
	}
	return NULL;
}

void qoo_window_answer(struct qoo_server *server, uint32_t toast, bool allow) {
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		for (int i = 0; i < QOO_RECEIPTS; i++) {
			struct qoo_window_request *r = &grant->requests[i];
			if (!toast || r->toast != toast) {
				continue;
			}
			r->toast = 0;
			r->finished = now_ms();
			struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
			struct qoo_toplevel *w = qoo_toplevel_by_id(server, r->window);
			if (allow && !server->locked && !grant->paused && cursor && cursor->who &&
					w && w->mapped && w->opening == r->opening &&
					grant->revision == r->revision && server->locks == r->locks &&
					qoo_level_told(cursor, w) == r->from && r->from >= QOO_BOX &&
					r->to != r->from && !(r->to & ~cursor->who->most)) {
				r->allowed = qoo_window_allow_one(w, cursor->who->id, r->to);
			}
			return;
		}
	}
}

/* At most one such question is up. A zero means any share or any window. */
void qoo_window_cancel(struct qoo_server *server, uint32_t id, uint32_t window) {
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		if (id && id != grant->id) {
			continue;
		}
		for (int i = 0; i < QOO_RECEIPTS; i++) {
			struct qoo_window_request *r = &grant->requests[i];
			if (r->toast && (!window || window == r->window)) {
				r->withdrawn = true;
				qoo_notify_dismiss(server, r->toast);
				return;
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
	if (!receipt || !receipt_good(server, grant, receipt)) {
		return QOO_LAUNCH_UNKNOWN;
	}
	struct qoo_toplevel *toplevel = receipt->window ?
		qoo_toplevel_by_id(server, receipt->window) : NULL;
	if (toplevel && toplevel->mapped && toplevel->opening == receipt->opening &&
			qoo_level_told(qoo_cursor_by_id(server, grant->cursor), toplevel) >= QOO_SEE) {
		*window = toplevel->id;
		receipt->number = 0;
		return QOO_LAUNCH_MATCHED;
	} else if (now_ms() - receipt->began < wait_ms()) {
		return QOO_LAUNCH_WAITING;
	}
	receipt->number = 0;
	return QOO_LAUNCH_UNCONFIRMED;
}
