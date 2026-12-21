/*
 * Sharing a cursor. A share lends one cursor to a program outside (an AI
 * agent, through whatever runs it): the program gets a secret, and a
 * control-socket connection that presents it can act as that cursor and
 * nothing else. It cannot quit or lock qoo, change screens, or touch
 * anybody else's cursor; the person at the desk can pause or end the share
 * from the panel.
 *
 * What a share does NOT limit: the cursor is on the desktop like anyone
 * else, so it can click and type in whatever is showing there. A share can
 * be kept to one screen (a fence): then its cursor cannot leave that screen,
 * and windows elsewhere are not its to see, click or type in. That keeps it
 * out of other people's windows, not out of the account: a terminal on its
 * own screen is still a terminal.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <unistd.h>

#include "qoo.h"

struct qoo_grant *qoo_grant_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		if (grant->id == id) {
			return grant;
		}
	}
	return NULL;
}

/* Compare every byte, so that timing says nothing about a near miss. */
static bool same_secret(const char *a, const char *b) {
	size_t la = strlen(a), lb = strlen(b);
	unsigned char diff = la != lb;
	for (size_t i = 0; i < la && i < lb; i++) {
		diff |= (unsigned char)(a[i] ^ b[i]);
	}
	return diff == 0;
}

struct qoo_grant *qoo_grant_by_token(struct qoo_server *server,
		const char *token) {
	struct qoo_grant *grant, *found = NULL;
	wl_list_for_each(grant, &server->grants, link) {
		if (same_secret(grant->token, token)) {
			found = grant;
		}
	}
	return found;
}

struct qoo_grant *qoo_grant_for_cursor(struct qoo_server *server,
		uint32_t cursor) {
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		if (grant->cursor == cursor) {
			return grant;
		}
	}
	return NULL;
}

/* Share `cursor`, or with none a new cursor made for the purpose. */
struct qoo_grant *qoo_grant_create(struct qoo_server *server,
		struct qoo_cursor *cursor, const char *label, bool view) {
	if (cursor && qoo_grant_for_cursor(server, cursor->id)) {
		return NULL; // one share per cursor
	}
	unsigned char random[20];
	if (getrandom(random, sizeof(random), 0) != (ssize_t)sizeof(random)) {
		return NULL;
	}
	struct qoo_grant *grant = calloc(1, sizeof(*grant));
	if (!grant) {
		return NULL;
	}
	for (size_t i = 0; i < sizeof(random); i++) {
		snprintf(grant->token + i * 2, 3, "%02x", random[i]);
	}
	snprintf(grant->label, sizeof(grant->label), "%s",
		label && *label ? label : "shared");
	if (!cursor) {
		/* Its name on the screen is short: "task @ somewhere" is the task. */
		char whole[sizeof(grant->label)], name[32];
		snprintf(whole, sizeof(whole), "%s", grant->label);
		char *at = strstr(whole, " @ ");
		if (at && at > whole) {
			*at = '\0';
		}
		snprintf(name, sizeof(name), "%.31s", whole);
		cursor = qoo_cursor_create(server, name, true);
		grant->own_cursor = true;
		qoo_desktop_forget_cursor(server, cursor->id); // (a new one: nothing left over)
	}
	grant->id = ++server->next_grant_id;
	grant->revision = 1;
	grant->view = view;
	grant->cursor = cursor->id;
	wl_list_insert(server->grants.prev, &grant->link);
	wlr_log(WLR_INFO, "cursor %u shared with \"%s\" (share %u)", cursor->id,
		grant->label, grant->id);
	qoo_panel_update(server);
	return grant;
}

/* End a share. A cursor that was made for it goes with it. */
void qoo_grant_revoke(struct qoo_server *server, struct qoo_grant *grant) {
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	bool remove = grant->own_cursor && cursor &&
		wl_list_length(&server->cursors) > 1;
	wlr_log(WLR_INFO, "share %u (\"%s\") ended", grant->id, grant->label);
	wl_list_remove(&grant->link);
	free(grant);
	if (remove) {
		uint32_t id = cursor->id;
		qoo_cursor_destroy(cursor);
		qoo_desktop_forget_cursor(server, id);
	} else if (cursor && cursor->fence) {
		cursor->fence = NULL; // its own again: the whole desktop
		wlr_cursor_map_to_output(cursor->wlr_cursor, NULL);
	}
	qoo_views_sync(server);
	qoo_panel_update(server);
}

void qoo_grant_set_paused(struct qoo_server *server, struct qoo_grant *grant,
		bool paused) {
	grant->paused = paused;
	grant->revision++; // what it saw before no longer counts
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	if (paused && cursor) {
		/* Let go of anything it was holding. */
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_release_buttons(cursor);
	}
	qoo_panel_update(server);
}

/* Keep a share to one screen, or with none let it go anywhere again. */
void qoo_grant_set_fence(struct qoo_server *server, struct qoo_grant *grant,
		struct qoo_output *output) {
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	if (!cursor || cursor->fence == output) {
		return;
	}
	cursor->fence = output;
	grant->revision++; // what it saw before may not be its to act on now
	wlr_cursor_map_to_output(cursor->wlr_cursor,
		output ? output->wlr_output : NULL);
	if (output && cursor->away && cursor->away_output != output) {
		/* It was on a desktop of another screen: it is on what this one shows. */
		qoo_cursor_park(cursor);
		cursor->away = false;
		cursor->away_output = NULL;
	}
	cursor->in_view = false; // (looked at afresh, and mapped as it should be)
	if (cursor->sprite) {
		wlr_scene_node_set_enabled(&cursor->sprite->node, false);
	}
	if (output) {
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_release_buttons(cursor);
		if (qoo_cursor_output(cursor) != output) {
			qoo_cursor_warp(cursor, output->box.x + output->box.width / 2.0,
				output->box.y + output->box.height / 2.0, qoo_now_msec());
		}
		qoo_grant_fence_sweep(server);
	}
	qoo_views_sync(server);
	qoo_cursor_default_image(cursor);
	qoo_panel_update(server);
}

/* A window that has left a fenced cursor's screen is no longer its to type
 * in, and a launcher it had open there goes with it. */
void qoo_grant_fence_sweep(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *focus = cursor->focus;
		if (cursor->fence && focus && focus->output != cursor->fence) {
			qoo_cursor_forget_toplevel(cursor, focus);
			qoo_toplevel_refresh_focus(focus);
		}
	}
}

/* A screen is going away. A share that was kept to it has nowhere left to
 * be, and is not let loose on the others: it ends. */
void qoo_grant_output_gone(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	for (;;) {
		struct qoo_grant *grant, *found = NULL;
		wl_list_for_each(grant, &server->grants, link) {
			struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
			if (cursor && cursor->fence == output) {
				found = grant;
				break;
			}
		}
		if (!found) {
			break;
		}
		struct qoo_cursor *cursor = qoo_cursor_by_id(server, found->cursor);
		cursor->fence = NULL;
		wlr_cursor_map_to_output(cursor->wlr_cursor, NULL);
		qoo_grant_revoke(server, found);
	}
	struct qoo_cursor *cursor; // (a fence with no share: there is none, but be sure)
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->fence == output) {
			cursor->fence = NULL;
			wlr_cursor_map_to_output(cursor->wlr_cursor, NULL);
		}
	}
	if (server->ask.state == QOO_ASK_PENDING &&
			!strcmp(server->ask.screen, output->wlr_output->name)) {
		qoo_notify_dismiss(server, server->ask.toast); // (which makes it a no)
	}
}

/* A cursor is going away: so is its share. */
void qoo_grant_cursor_gone(struct qoo_server *server, uint32_t cursor) {
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor);
	if (grant) {
		wl_list_remove(&grant->link);
		free(grant);
	}
}

void qoo_grant_write(struct qoo_server *server, FILE *out,
		struct qoo_grant *grant, bool with_token) {
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	fprintf(out, "{\"id\":%u,\"cursor\":%u,\"access\":\"%s\",\"paused\":%s,"
		"\"revision\":%u,", grant->id, grant->cursor,
		grant->view ? "view" : "act", grant->paused ? "true" : "false",
		grant->revision);
	if (cursor && cursor->fence) {
		fprintf(out, "\"screen\":\"%s\",", cursor->fence->wlr_output->name);
	} else {
		fputs("\"screen\":null,", out);
	}
	fputs("\"label\":\"", out);
	for (const char *c = grant->label; *c; c++) {
		if (*c == '"' || *c == '\\') {
			fputc('\\', out);
		}
		fputc((unsigned char)*c < 0x20 ? ' ' : *c, out);
	}
	fputc('"', out);
	if (with_token) {
		fprintf(out, ",\"token\":\"%s\"", grant->token);
	}
	fputc('}', out);
}

/* Is this cursor one that was made to be lent? Such a cursor is the
 * program's alone: no mouse or keyboard is ever attached to it. */
bool qoo_grant_dedicated(struct qoo_server *server, struct qoo_cursor *cursor) {
	struct qoo_grant *grant = cursor ? qoo_grant_for_cursor(server, cursor->id) : NULL;
	return grant && grant->own_cursor;
}

uint32_t qoo_epoch(struct qoo_server *server) {
	while (server->epoch == 0) {
		if (getrandom(&server->epoch, sizeof(server->epoch), 0) < 0) {
			server->epoch = (uint32_t)getpid() ^ qoo_now_msec();
		}
	}
	return server->epoch;
}

/*
 * Tokens that let a program say "as it was when I looked". A program looks
 * (a picture, a list of windows), thinks for a while, then acts; in between
 * a window may have moved under the point it means to click, or its window
 * may have closed and its keys now go somewhere else. It passes the tokens
 * back with the action ("guard frame=... focus=... <command>") and the
 * action is refused if either no longer holds.
 */

/* Something on this screen (every screen, with none given) is no longer
 * where a picture of it shows it: a window, a launcher, a notification. */
void qoo_arrange_changed(struct qoo_server *server, struct qoo_output *output) {
	if (output) {
		output->arrange++;
		return;
	}
	wl_list_for_each(output, &server->outputs, link) {
		output->arrange++;
	}
	server->view_arrange++; // (and on the desktops out of sight)
}

/* Something of the shell's changed on the screens: what is out of sight,
 * where a program may be working, is as it was. */
void qoo_arrange_changed_screens(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		output->arrange++;
	}
}

/* A cursor changed something where it is (a menu of its own, a window it
 * is dragging): that is the screens, or the desktops out of sight. */
void qoo_arrange_changed_by(struct qoo_cursor *cursor) {
	if (qoo_cursor_view(cursor)) {
		cursor->server->view_arrange++;
	} else {
		qoo_arrange_changed_screens(cursor->server);
	}
}

void qoo_arrange_changed_of(struct qoo_toplevel *toplevel) {
	if (qoo_toplevel_view(toplevel)) {
		toplevel->server->view_arrange++;
	} else if (toplevel->output) {
		toplevel->output->arrange++;
	} else {
		qoo_arrange_changed_screens(toplevel->server);
	}
}

/* A name for what is where: on a screen, or (with a view) on one of its
 * desktops that is kept going out of sight. */
void qoo_frame_token_for(struct qoo_output *output, struct qoo_shadow *view,
		char *token, size_t size) {
	if (view) {
		/* (Letters, digits and ._:- only, as for a screen: programs check.) */
		snprintf(token, size, "F%08x-%s.d%d-%u-%u", qoo_epoch(output->server),
			output->wlr_output->name, view->desktop + 1,
			output->server->view_arrange, output->server->token_rev);
		return;
	}
	snprintf(token, size, "F%08x-%s-%u-%u", qoo_epoch(output->server),
		output->wlr_output->name, output->arrange, output->server->token_rev);
}

void qoo_frame_token(struct qoo_output *output, char *token, size_t size) {
	qoo_frame_token_for(output, NULL, token, size);
}

/* Is that still how things are, for the cursor that is asking (if one is)? */
bool qoo_frame_current(struct qoo_server *server, const char *token) {
	char current[96];
	struct qoo_shadow *view = server->ipc_cursor ?
		qoo_cursor_view(server->ipc_cursor) : NULL;
	if (view) {
		qoo_frame_token_for(view->output, view, current, sizeof(current));
		return !strcmp(current, token);
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		qoo_frame_token(output, current, sizeof(current));
		if (!wlr_box_empty(&output->box) && !strcmp(current, token)) {
			return true;
		}
	}
	return false;
}

/* Names where this cursor's keys go now. */
void qoo_focus_token(struct qoo_cursor *cursor, char *token, size_t size) {
	snprintf(token, size, "K%08x-%u-%u-%u", qoo_epoch(cursor->server), cursor->id,
		cursor->focus_gen, cursor->server->token_rev);
}

/*
 * Asking first. A program that acts for the person (the bridge to an agent
 * service) can have qoo put the question on the desktop instead of deciding
 * itself: a notification that someone at the desk clicks to allow. A lent
 * cursor's click does not count, and leaving it alone refuses.
 */
bool qoo_grant_ask(struct qoo_server *server, const char *label, bool view,
		struct qoo_output *screen) {
	struct qoo_ask *ask = &server->ask;
	if (ask->state == QOO_ASK_PENDING || server->locked) {
		return false;
	}
	char body[480], where[200] = "";
	snprintf(ask->label, sizeof(ask->label), "%s", label && *label ? label : "an agent");
	snprintf(ask->screen, sizeof(ask->screen), "%s",
		screen ? screen->wlr_output->name : "");
	if (screen) {
		snprintf(where, sizeof(where), " Only screen %s: it cannot leave it or "
			"see the others.", ask->screen);
	}
	const char *keep = qoo_setting_get(server, "agent.desktop");
	if (keep && !strcmp(keep, "on")) {
		snprintf(where + strlen(where), sizeof(where) - strlen(where),
			" Only the desktop showing now: it stays on that one, and carries on"
			" there while you are on another.");
	}
	if (view) {
		snprintf(body, sizeof(body), "\"%s\" wants to watch this desktop. It will "
			"get pictures of the screens and the list of windows. It cannot "
			"click or type.%s\n"
			"Click to allow. Right-click, or leave this alone, to refuse.",
			ask->label, where);
	} else {
		snprintf(body, sizeof(body), "\"%s\" wants a cursor of its own here. It will be "
			"able to see this desktop, and click and type in its windows.%s\n"
			"Click to allow. Right-click, or leave this alone, to refuse.",
			ask->label, where);
	}
	uint32_t toast = qoo_notify_ask(server, view ? "Let an agent watch this desktop?" :
		"Lend a cursor to an agent?", body, 45000);
	if (!toast) {
		return false;
	}
	ask->id++;
	ask->state = QOO_ASK_PENDING;
	ask->toast = toast;
	ask->grant = 0;
	ask->view = view;
	ask->asker = server->ipc_current;
	ask->collected = false;
	return true;
}

/* The connection that asked has gone. Nobody is left to take the answer:
 * the question is withdrawn, and a yes it never heard of is undone. */
void qoo_grant_ask_gone(struct qoo_server *server, void *asker) {
	struct qoo_ask *ask = &server->ask;
	if (!asker || ask->asker != asker) {
		return;
	}
	ask->asker = NULL;
	if (ask->state == QOO_ASK_PENDING) {
		qoo_notify_dismiss(server, ask->toast); // (which makes it a no)
	} else if (ask->state == QOO_ASK_ALLOWED && !ask->collected) {
		struct qoo_grant *grant = qoo_grant_by_id(server, ask->grant);
		if (grant) {
			qoo_grant_revoke(server, grant);
		}
		ask->state = QOO_ASK_DENIED;
	}
}

/* A click on a notification: was it the question, and what is the answer? */
bool qoo_grant_ask_click(struct qoo_cursor *cursor, uint32_t toast,
		uint32_t button) {
	struct qoo_server *server = cursor->server;
	struct qoo_ask *ask = &server->ask;
	if (ask->state != QOO_ASK_PENDING || ask->toast != toast) {
		return false;
	}
	if (qoo_grant_for_cursor(server, cursor->id)) {
		return true; // a lent cursor does not get to answer for the person
	}
	if (button == 0x110 /* BTN_LEFT */) {
		struct qoo_output *screen = ask->screen[0] ?
			qoo_output_by_name(server, ask->screen) : NULL;
		struct qoo_grant *grant = ask->screen[0] && !screen ? NULL :
			qoo_grant_create(server, NULL, ask->label, ask->view);
		if (grant && screen) {
			qoo_grant_set_fence(server, grant, screen);
		}
		/* Lent "to the desktop that is showing": it is kept to that one, on
		 * its screen, or on each screen if it has the run of them. */
		const char *keep = qoo_setting_get(server, "agent.desktop");
		struct qoo_cursor *lent = grant ? qoo_cursor_by_id(server, grant->cursor) : NULL;
		if (lent && keep && !strcmp(keep, "on")) {
			struct qoo_output *output;
			wl_list_for_each(output, &server->outputs, link) {
				if (!wlr_box_empty(&output->box) && (!screen || output == screen)) {
					qoo_desktop_keep_to(lent, output, output->desktop);
				}
			}
		}
		ask->state = grant ? QOO_ASK_ALLOWED : QOO_ASK_DENIED;
		ask->grant = grant ? grant->id : 0;
	} else {
		ask->state = QOO_ASK_DENIED;
	}
	return false; // (and the notification is put away as usual)
}

/* The question went away unanswered: that is a no. */
void qoo_grant_ask_closed(struct qoo_server *server, uint32_t toast) {
	struct qoo_ask *ask = &server->ask;
	if (ask->state == QOO_ASK_PENDING && ask->toast == toast) {
		ask->state = QOO_ASK_DENIED;
	}
}

void qoo_grant_ask_write(struct qoo_server *server, FILE *out) {
	struct qoo_ask *ask = &server->ask;
	static const char *const states[] = {"none", "pending", "allowed", "denied"};
	struct qoo_grant *grant = ask->state == QOO_ASK_ALLOWED ?
		qoo_grant_by_id(server, ask->grant) : NULL;
	fprintf(out, "{\"id\":%u,\"state\":\"%s\",\"access\":\"%s\"", ask->id,
		states[ask->state], ask->view ? "view" : "act");
	if (ask->screen[0]) {
		fprintf(out, ",\"screen\":\"%s\"", ask->screen);
	} else {
		fputs(",\"screen\":null", out);
	}
	if (ask->state == QOO_ASK_PENDING) {
		fprintf(out, ",\"notification\":%u", ask->toast);
	}
	if (grant) {
		if (server->ipc_current && server->ipc_current == ask->asker) {
			ask->collected = true;
		}
		fputs(",\"share\":", out);
		qoo_grant_write(server, out, grant, true);
	}
	fputc('}', out);
}

/* May a connection holding this share run this command line? Returns NULL
 * if so, else why not, with a word for it in *code. */
const char *qoo_grant_check(struct qoo_server *server, uint32_t grant_id,
		const char *line, const char **code) {
	struct qoo_grant *grant = qoo_grant_by_id(server, grant_id);
	if (!grant) {
		*code = "ended";
		return "this share has ended";
	} else if (!strcmp(line, "me") || !strcmp(line, "bind")) {
		return NULL; // it may always ask how things stand, or tie itself down
	} else if (grant->paused) {
		*code = "paused";
		return "this share is paused";
	} else if (server->locked) {
		*code = "locked";
		return "the screen is locked";
	}
	*code = "denied";
	char cmd[32] = "", first[64] = "", second[64] = "", third[8] = "";
	sscanf(line, "%31s %63s %63s %7s", cmd, first, second, third);

	/* Kept to one screen: nothing off it by name, by number or by place. */
	struct qoo_cursor *self = qoo_cursor_by_id(server, grant->cursor);
	struct qoo_output *fence = self ? self->fence : NULL;
	if (fence) {
		const char *window = NULL;
		if (!strcmp(cmd, "close") || !strcmp(cmd, "minimize") ||
				!strcmp(cmd, "tile") || !strcmp(cmd, "fullscreen") ||
				!strcmp(cmd, "pin") || !strcmp(cmd, "send")) {
			window = first;
		} else if (!strcmp(cmd, "focus") ||
				(!strcmp(cmd, "shot") && !strcmp(first, "window"))) {
			window = second;
		}
		struct qoo_toplevel *toplevel = window ?
			qoo_toplevel_by_id(server, (uint32_t)atoi(window)) : NULL;
		if (toplevel && toplevel->output != fence) {
			return "that window is not on this share's screen";
		}
		if (!strcmp(cmd, "send") && !strcmp(second, "screen")) {
			return "this share is kept to its screen, and so are its windows";
		}
		if (!strcmp(cmd, "shot") && !strcmp(first, "screen") &&
				strcmp(second, fence->wlr_output->name)) {
			return "that is not this share's screen";
		}
		if (!strcmp(cmd, "move") || !strcmp(cmd, "click") ||
				!strcmp(cmd, "drag") || !strcmp(cmd, "scroll-at")) {
			double at[4] = {0};
			int n = sscanf(line, "%*s %*s %lf %lf %lf %lf", &at[0], &at[1],
				&at[2], &at[3]);
			int points = !strcmp(cmd, "drag") ? 2 : 1;
			for (int i = 0; i < points && n >= 2 * (i + 1); i++) {
				if (!wlr_box_contains_point(&fence->box, at[2 * i], at[2 * i + 1])) {
					return "that place is not on this share's screen";
				}
			}
		}
	}

	/* Kept off some desktops: nothing on those, and no sending things there. */
	if (self) {
		const char *window = NULL;
		if (!strcmp(cmd, "close") || !strcmp(cmd, "minimize") ||
				!strcmp(cmd, "tile") || !strcmp(cmd, "fullscreen") ||
				!strcmp(cmd, "pin") || !strcmp(cmd, "send")) {
			window = first;
		} else if (!strcmp(cmd, "focus") ||
				(!strcmp(cmd, "shot") && !strcmp(first, "window"))) {
			window = second;
		}
		struct qoo_toplevel *toplevel = window ?
			qoo_toplevel_by_id(server, (uint32_t)atoi(window)) : NULL;
		if (toplevel && toplevel->output && !qoo_desktop_open_to(toplevel->output,
				toplevel->desktop, self)) {
			return "that window is on a desktop this share is kept off";
		}
		if (!strcmp(cmd, "send") && !strcmp(second, "desktop") && toplevel &&
				toplevel->output && !qoo_desktop_open_to(toplevel->output,
					atoi(third) - 1, self)) {
			return "this share is kept off that desktop";
		}
		struct qoo_output *at = NULL;
		qoo_cursor_desktop(self, &at);
		if (!strcmp(cmd, "pin") && !strcmp(second, "desktops") && at &&
				qoo_cursor_kept(self, at)) {
			return "this share is kept to its desktops, and so are its windows";
		}
	}

	if (grant->view) {
		/* Only looking: what there is, and pictures of it. */
		static const char *const looking[] = {"windows", "desktops", "outputs",
			"panel", NULL};
		for (int i = 0; looking[i]; i++) {
			if (!strcmp(cmd, looking[i])) {
				return NULL;
			}
		}
		if (strcmp(cmd, "shot")) {
			return "this share may look, and nothing else";
		}
	}
	/* Things it does as its own cursor: the first word names the cursor. */
	static const char *const as_cursor[] = {"move", "move-rel", "button",
		"scroll", "key", "type", "focus", "spawn", "desktop", "launcher",
		"click", "drag", "scroll-at", NULL};
	for (int i = 0; as_cursor[i]; i++) {
		if (!strcmp(cmd, as_cursor[i])) {
			return (uint32_t)atoi(first) == grant->cursor ? NULL :
				"a shared cursor can only act as itself";
		}
	}
	/* Looking around, and handling windows the way anyone at the desk can. */
	static const char *const plain[] = {"me", "windows", "desktops", "outputs",
		"panel", "close", "minimize", "tile", "fullscreen", "pin", "send", NULL};
	for (int i = 0; plain[i]; i++) {
		if (!strcmp(cmd, plain[i])) {
			return NULL;
		}
	}
	if (!strcmp(cmd, "shot")) {
		if (third[0]) {
			return "a shared cursor gets its pictures in the reply, not in a file";
		}
		if (!strcmp(first, "cursor") && (uint32_t)atoi(second) != grant->cursor) {
			return "a shared cursor can only act as itself";
		}
		return NULL;
	}
	return "not something a shared cursor can do";
}
