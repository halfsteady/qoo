/*
 * Showing somebody out, whoever they are.
 *
 * It is one thing to whoever does it: that one is to go. What there is to do depends on how
 * they are here. An agent has been lent a cursor. Others look from elsewhere: by a link, on
 * a screen of their own, or at the main one. And somebody at this machine has nothing but a
 * mouse, which would make the next cursor as soon as it is moved: so that, and the keyboard,
 * go to whoever has shown them out. Nobody is left at a machine without either.
 *
 * The menu of somebody in the bar, their page in Qooers and `qooctl cursor-remove` all come
 * here.
 */
#include <stdio.h>

#include "shell.h"
#include "qoo.h"

/* Do they only look at this machine's screen from elsewhere? */
bool qoo_cursor_views(struct qoo_cursor *cursor) {
	struct qoo_device *device;
	bool any = false;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor == cursor && !device->synthetic) {
			if (device->plug || !device->by) {
				return false;
			}
			any = true;
		}
	}
	return any;
}

/* Who gets what is left behind: whoever removes them, or was last at this machine. */
static struct qoo_cursor *heir(struct qoo_cursor *about, struct qoo_cursor *by) {
	struct qoo_cursor *cursor, *best = NULL;
	if (by && by != about && qoo_cursor_local(by)) {
		return by;
	}
	wl_list_for_each(cursor, &about->server->cursors, link) {
		if (cursor != about && qoo_cursor_local(cursor) && (!best ||
				qoo_cursor_has_devices(cursor) > qoo_cursor_has_devices(best) ||
				(qoo_cursor_has_devices(cursor) == qoo_cursor_has_devices(best) &&
				cursor->pointer_seq > best->pointer_seq))) {
			best = cursor;
		}
	}
	return best;
}

/* How `by` can show them out, now. */
enum qoo_out qoo_out_how(struct qoo_cursor *by, struct qoo_person *who) {
	struct qoo_cursor *about = qoo_person_cursor(who);
	struct qoo_grant *grant = about ? qoo_grant_for_cursor(who->server, about->id) : NULL;
	if (by->who == who || !qoo_cursor_admin(by)) {
		return QOO_OUT_NO;
	} else if (grant && !grant->guest) {
		return QOO_OUT_LOAN;
	} else if (qoo_person_head(who)) {
		return QOO_OUT_NO;
	} else if (who->account[0] && !qoo_person_named(who)) {
		return who->entry == QOO_ENTRY_IN ? QOO_OUT_STAY : QOO_OUT_NO;
	} else if (grant || qoo_audience_of(who)) {
		return QOO_OUT_GUEST;
	} else if (!about || !qoo_cursor_local(about)) {
		return QOO_OUT_NO;
	}
	return qoo_cursor_views(about) ? QOO_OUT_VIEWER : heir(about, by) ? QOO_OUT_REMOVE : QOO_OUT_LAST;
}

/* What that is called, to whoever is about to do it. */
const char *qoo_out_label(struct qoo_person *who, enum qoo_out how) {
	return how == QOO_OUT_LOAN ? "End the loan" : how == QOO_OUT_REMOVE || how == QOO_OUT_LAST ?
		"Remove" : how != QOO_OUT_STAY || qoo_person_cursor(who) || qoo_audience_of(who) ?
		"Show out" : "Keep out";
}

/* And what comes of it, where that is not plain from the word. */
void qoo_out_note(struct qoo_cursor *by, struct qoo_person *who, enum qoo_out how, char *text, size_t size) {
	struct qoo_cursor *about = qoo_person_cursor(who), *to;
	struct qoo_device *device;
	struct qoo_toplevel *window;
	bool out = about || qoo_audience_of(who), mouse = false, keys = false, windows = false;
	text[0] = '\0';
	switch (how) {
	case QOO_OUT_NO:
	case QOO_OUT_LOAN:
		break;
	case QOO_OUT_LAST:
		snprintf(text, size, "This is the only pointer at this machine, so it stays.");
		break;
	case QOO_OUT_STAY:
		snprintf(text, size, "If you %s, they stay out until you let them in again.",
			out ? "show them out" : "keep them out");
		break;
	case QOO_OUT_VIEWER:
	case QOO_OUT_GUEST:
		snprintf(text, size, "If you show them out, %s.", how == QOO_OUT_VIEWER || who->stays ?
			"they can come back by the same address" : "their link stops working");
		break;
	case QOO_OUT_REMOVE:
		wl_list_for_each(device, &who->server->devices, link) {
			bool its = device->cursor == about && !device->synthetic;
			mouse = mouse || (its && device->kind == QOO_DEVICE_POINTER);
			keys = keys || (its && device->kind == QOO_DEVICE_KEYBOARD);
		}
		wl_list_for_each(window, &who->server->toplevels, link) {
			windows = windows || (window->mapped && window->opened_by == who->id);
		}
		if (mouse || keys || windows) {
			to = heir(about, by); // (there is one: else it would be QOO_OUT_LAST)
			snprintf(text, size, "Removing them gives %s%s%s%s%s%s%s%s.", to == by ? "you their " : "their ",
				mouse ? "mouse" : "", mouse && keys && windows ? ", " : mouse && keys ? " and " : "",
				keys ? "keyboard" : "", windows && (mouse || keys) ? " and " : "", windows ? "windows" : "",
				to == by ? "" : " to ", to == by ? "" : qoo_cursor_called(to));
		}
		break;
	}
}

/* One goes, and `to` is still there. One of those at this machine always is, whatever is
 * unplugged. */
static void leave_to(struct qoo_cursor *about, struct qoo_cursor *to) {
	struct qoo_server *server = about->server;
	struct qoo_cursor *cursor;
	bool stays = false;
	qoo_cursor_destroy(about);
	wl_list_for_each(cursor, &server->cursors, link) {
		stays = stays || (cursor->persistent && qoo_cursor_local(cursor));
	}
	to->persistent = to->persistent || !stays;
}

/* Take the cursor of somebody at this machine away. `by` is who does it, or NULL (the control
 * socket). NULL, or why not. */
const char *qoo_cursor_remove(struct qoo_cursor *about, struct qoo_cursor *by) {
	struct qoo_server *server = about->server;
	struct qoo_cursor *to = heir(about, by);
	struct qoo_person *who;
	int admins = 0;
	bool mouse = false;
	wl_list_for_each(who, &server->people, link) {
		admins += who != about->who && who->admin && qoo_person_cursor(who);
	}
	if (!to) {
		return "cannot remove the last cursor";
	} else if (about->who->admin && !admins) {
		return "there has to be one admin here";
	}
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		mouse = mouse || (device->plug && device->cursor == about && device->kind == QOO_DEVICE_POINTER);
	}
	char name[48];
	snprintf(name, sizeof(name), "%s", qoo_cursor_called(about));
	uint32_t seat = about->who->seat;
	about->persistent = true; // (it goes when all is done, and not with the last of its mice)
	qoo_devices_give(about, to, by != NULL);
	leave_to(about, to);
	qoo_person_removed(server, seat);
	if (by && mouse) {
		char text[96];
		snprintf(text, sizeof(text), "%s was removed", name);
		qoo_notify_show(server, by, text, to == by ? "The mouse moves your pointer now. Your page in "
			"Qooers can give it one of its own again." : "The mouse moves another pointer now.");
	}
	return NULL;
}

/* Somebody looks at the main screen from elsewhere: hang up on what shows it to them. If it
 * shows it to others too, what they do has no effect until they connect again. */
static void hang_up(struct qoo_cursor *about) {
	struct qoo_server *server = about->server;
	uint32_t serial = about->serial; // (it goes with the last of what it has)
	for (;;) {
		struct qoo_device *device, *its = NULL;
		wl_list_for_each(device, &server->devices, link) {
			if (device->cursor && device->cursor->serial == serial && !device->synthetic) {
				its = device;
			}
		}
		if (!its) {
			break;
		}
		bool shared = false;
		wl_list_for_each(device, &server->devices, link) {
			shared = shared || (device->by == its->by && device->cursor &&
				device->cursor->serial != serial);
		}
		if (shared) {
			qoo_device_shut(its);
		} else {
			wl_client_destroy(its->by);
		}
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->serial == serial) { // (one that stays without: the first, say)
			struct qoo_cursor *to = heir(cursor, NULL);
			if (to) {
				leave_to(cursor, to);
			}
			break;
		}
	}
}

/* `how` is what was offered: if it is something else by now, nothing is done. */
bool qoo_out_do(struct qoo_cursor *by, struct qoo_person *who, enum qoo_out how) {
	struct qoo_server *server = by->server;
	struct qoo_cursor *about = qoo_person_cursor(who);
	struct qoo_grant *grant = about ? qoo_grant_for_cursor(server, about->id) : NULL;
	if (how == QOO_OUT_NO || how == QOO_OUT_LAST || qoo_out_how(by, who) != how) {
		return false;
	} else if (how == QOO_OUT_STAY) {
		return qoo_person_enter(who, QOO_ENTRY_OUT);
	} else if (how == QOO_OUT_REMOVE) {
		return !qoo_cursor_remove(about, by);
	} else if (how == QOO_OUT_VIEWER) {
		hang_up(about);
	} else if (grant) {
		qoo_grant_end_by(by, grant);
	} else {
		qoo_audience_close(server, qoo_audience_of(who));
	}
	return true;
}
