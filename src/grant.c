/*
 * Sharing a cursor. A share lends one cursor to a program outside (an AI
 * agent, through whatever runs it): the program gets a secret, and a
 * control-socket connection that presents it can act as that cursor and
 * nothing else. It cannot quit or lock qoo, change screens, or touch
 * anybody else's cursor; the person at the desk can pause or end the share
 * from the panel.
 *
 * It uses the windows that were opened for it, and others once a person has
 * opened them to it: see access.c. It sees what is showing, as anyone would,
 * unless it is kept to one screen (a fence), which its cursor then cannot
 * leave, or off some desktops: what is elsewhere is not its to see either.
 *
 * That is about windows, not about the account. The programs it starts are
 * another matter: see door.c.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <time.h>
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

void qoo_grant_mark(struct qoo_server *server, struct qoo_grant *grant, char *mark,
		size_t size) {
	snprintf(mark, size, "%08x-%u", qoo_epoch(server), grant->id);
}

struct qoo_grant *qoo_grant_by_mark(struct qoo_server *server, const char *mark) {
	struct qoo_grant *grant;
	wl_list_for_each(grant, &server->grants, link) {
		char its[32];
		qoo_grant_mark(server, grant, its, sizeof(its));
		if (!strcmp(its, mark)) {
			return grant;
		}
	}
	return NULL;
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

/* The loan of a cursor that is a program's. (Whoever has a screen of their own
 * is a person, though what they have is ended and paused in the same way.) */
struct qoo_grant *qoo_lent(struct qoo_cursor *cursor) {
	return cursor && !cursor->own ? qoo_grant_for_cursor(cursor->server, cursor->id) :
		NULL;
}

/* A cursor that is no person's doing, but a program's. */
bool qoo_cursor_program(struct qoo_cursor *cursor) {
	return qoo_cursor_roams(cursor) && !cursor->own;
}

/* Share `cursor`, or with none a new cursor made for the purpose: that is an
 * agent's, or if that is said, somebody's whom qoo knows already. */
struct qoo_grant *qoo_grant_create(struct qoo_server *server,
		struct qoo_cursor *cursor, struct qoo_person *who, const char *label, bool view) {
	if (cursor && qoo_grant_for_cursor(server, cursor->id)) {
		return NULL; // one share per cursor
	}
	unsigned char random[20];
	if (getrandom(random, sizeof(random), 0) != (ssize_t)sizeof(random)) {
		return NULL;
	}
	struct qoo_grant *grant = calloc(1, sizeof(*grant));
	qoo_handoff_cancel(server);
	if (!grant) {
		return NULL;
	}
	for (size_t i = 0; i < sizeof(random); i++) {
		snprintf(grant->token + i * 2, 3, "%02x", random[i]);
	}
	qoo_text_copy(grant->label, sizeof(grant->label),
		label && *label ? label : "shared");
	if (!cursor) {
		/* An agent's name on the screen is short: "task @ somewhere" is the
		 * task. Anybody else is called what they are called. */
		char whole[sizeof(grant->label)], name[sizeof(cursor->name)];
		snprintf(whole, sizeof(whole), "%s", who ? who->name : grant->label);
		char *at = who ? NULL : strstr(whole, " @ ");
		if (at && at > whole) {
			*at = '\0';
		}
		qoo_text_copy(name, who ? sizeof(name) : 32, whole);
		if (!who) {
			who = qoo_person_new(server, name);
			who->agent = true;
			qoo_person_lent(who, qoo_level_chosen(server, true), view);
		}
		cursor = qoo_cursor_create(server, who, name, true);
		grant->own_cursor = true;
	} else {
		/* What a person had open (Settings, say) is not lent along. */
		qoo_launcher_close(cursor);
		qoo_primary_drop(cursor); // an existing cursor changes hands
	}
	grant->id = ++server->next_grant_id;
	grant->revision = 1;
	grant->view = view;
	grant->apart = qoo_apart_chosen(server);
	qoo_apart_folder(server, grant);
	grant->cursor = cursor->id;
	wl_list_insert(server->grants.prev, &grant->link);
	qoo_cursor_tag(cursor);
	qoo_sleep_schedule(qoo_cursor_output(cursor));
	wlr_log(WLR_INFO, "cursor %u shared with \"%s\" (share %u)", cursor->id,
		grant->label, grant->id);
	if (!grant->own_cursor) qoo_notify_people(server, NULL);
	qoo_panel_update(server);
	return grant;
}

/* End a share. A cursor that was made for it goes with it. */
void qoo_grant_revoke(struct qoo_server *server, struct qoo_grant *grant) {
	if (grant->guest) {
		qoo_audience_close(server, grant->guest); // (they are shown out)
		return;
	}
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	bool remove = grant->own_cursor && cursor &&
		(cursor->guest || qoo_cursor_count(server) > 1);
	qoo_window_cancel(server, grant->id, 0);
	wlr_log(WLR_INFO, "share %u (\"%s\") ended", grant->id, grant->label);
	wl_list_remove(&grant->link);
	if (cursor && !remove) qoo_cursor_tag(cursor);
	qoo_door_over(server, grant->id);
	bool agents = grant->own_cursor;
	free(grant);
	if (remove) {
		qoo_cursor_destroy(cursor); // (and whoever it stood for)
	} else if (cursor && agents) {
		/* The only one there is. It is for whoever comes to the desk now. */
		struct qoo_person *who = cursor->who;
		cursor->who = qoo_person_at(server, cursor->id);
		qoo_person_gone(who);
	}
	if (!remove && cursor && cursor->fence) {
		cursor->fence = NULL; // its own again: the whole desktop
		qoo_cursor_keep_on(cursor, NULL);
	}
	if (!agents) qoo_notify_people(server, NULL);
	qoo_views_sync(server);
	qoo_panel_update(server);
}

/* It is kept to the next screen: at first to any, then to each in turn. */
void qoo_grant_next_fence(struct qoo_server *server, struct qoo_grant *grant) {
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	if (!grant->own_cursor || !cursor) {
		return;
	}
	struct qoo_output *next = NULL, *each;
	bool after = cursor->fence == NULL;
	wl_list_for_each(each, &server->outputs, link) {
		if (after) {
			next = each;
			break;
		}
		after = each == cursor->fence;
	}
	qoo_grant_set_fence(server, grant, next);
}

/* "Only that desktop", or with -1 no longer. That means no other screen's either. */
void qoo_grant_keep_only(struct qoo_cursor *cursor, struct qoo_output *output, int desktop) {
	struct qoo_server *server = cursor->server;
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
	if (!qoo_desktop_keep_to(cursor, output, desktop)) {
		return;
	} else if (grant && grant->own_cursor && desktop >= 0 && !cursor->fence) {
		qoo_grant_set_fence(server, grant, output);
		grant->fence_kept = cursor->fence != NULL;
	} else if (grant && desktop < 0 && grant->fence_kept) {
		qoo_grant_set_fence(server, grant, NULL);
	}
}

/* Somebody ends it by hand: their own, perhaps. */
void qoo_grant_end_by(struct qoo_cursor *by, struct qoo_grant *grant) {
	if (by->guest && by->guest == grant->guest) {
		qoo_audience_leave(by->server, by->guest);
	} else {
		qoo_grant_revoke(by->server, grant);
	}
}

void qoo_grant_set_paused(struct qoo_server *server, struct qoo_grant *grant,
		bool paused) {
	grant->paused = paused;
	grant->revision++; // what it saw before no longer counts
	if (paused) {
		qoo_window_cancel(server, grant->id, 0);
	}
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	if (grant->guest) {
		qoo_audience_set_paused(server, grant->guest, paused);
	}
	if (cursor && grant->guest) {
		qoo_guest_let_go(cursor);
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	} else if (paused && cursor) {
		/* Let go of anything it was holding. */
		qoo_launcher_close(cursor); // (nobody else could, and it is in the way)
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_drop_buttons(cursor);
		qoo_synth_release(cursor);
	} else if (cursor) {
		qoo_sleep_schedule(qoo_cursor_output(cursor));
	}
	qoo_widgets_again(server);
	qoo_panel_update(server);
}

/* A desktop has been closed to a cursor that is shared: what the share saw
 * before may show it, and no longer counts. */
void qoo_grant_narrowed(struct qoo_server *server, uint32_t cursor) {
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor);
	if (grant) {
		grant->revision++;
	}
}

/* Keep a share to one screen, or with none let it go anywhere again. */
void qoo_grant_set_fence(struct qoo_server *server, struct qoo_grant *grant,
		struct qoo_output *output) {
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, grant->cursor);
	/* A loan made in a home is for that one desktop for its whole life. */
	if (!cursor || cursor->fence == output || grant->guest ||
			(cursor->fence && cursor->fence->home) ||
			(output && output->home && (!grant->own_cursor || !cursor->who->agent ||
				!qoo_home_owner(output)))) {
		return;
	}
	cursor->fence = output;
	grant->fence_kept = false;
	grant->revision++; // what it saw before may not be its to act on now
	qoo_cursor_keep_on(cursor, output);
	if (output && cursor->away && cursor->away_output != output) {
		/* It was on a desktop of another screen: it is on what this one shows. */
		qoo_cursor_park(cursor);
		cursor->away = false;
		cursor->away_output = NULL;
	}
	cursor->in_view = false; // (looked at afresh)
	if (cursor->sprite) {
		wlr_scene_node_set_enabled(&cursor->sprite->node, false);
	}
	if (output) {
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_release_buttons(cursor);
		if (output->home) {
			qoo_cursor_put(cursor, output, 0);
		} else if (qoo_cursor_output(cursor) != output) {
			qoo_cursor_warp(cursor, output->box.x + output->box.width / 2.0,
				output->box.y + output->box.height / 2.0, qoo_now_msec());
		}
		qoo_grant_fence_sweep(server);
	}
	qoo_views_sync(server);
	if (output && output->home) {
		qoo_cursor_warp(cursor, output->box.width / 2.0,
			output->box.height / 2.0, qoo_now_msec());
	}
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
		qoo_cursor_keep_on(cursor, NULL);
		qoo_grant_revoke(server, found);
	}
	struct qoo_cursor *cursor; // (a fence with no share: there is none, but be sure)
	wl_list_for_each(cursor, &server->cursors, link) {
		if (cursor->fence == output) {
			cursor->fence = NULL;
			qoo_cursor_keep_on(cursor, NULL);
		}
	}
	if (server->ask.state == QOO_ASK_PENDING &&
			!strcmp(server->ask.terms.screen, output->wlr_output->name)) {
		server->ask.state = QOO_ASK_DENIED; // (that nobody has said)
		qoo_notify_dismiss(server, server->ask.toast);
	}
}

/* A cursor is going away: so is its share. */
void qoo_grant_cursor_gone(struct qoo_server *server, uint32_t cursor) {
	struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor);
	if (grant) {
		qoo_window_cancel(server, grant->id, 0);
		wl_list_remove(&grant->link);
		qoo_door_over(server, grant->id);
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
	fputs("\"screen\":", out);
	qoo_home_location(out, cursor ? cursor->fence : NULL);
	fputs(",\"label\":", out);
	qoo_json_string(out, grant->label);
	if (with_token) {
		fprintf(out, ",\"token\":\"%s\"", grant->token);
	}
	if (grant->guest) { // (what they may use: `audiences`)
		fprintf(out, ",\"audience\":%u}", grant->guest);
		return;
	}
	if (!grant->view) {
		/* (In the words of before there was more to it than that; then all.) */
		fprintf(out, ",\"windows\":\"%s\"", !cursor || !qoo_held(cursor) ? "all" : "own");
	}
	if (cursor) {
		fprintf(out, ",\"person\":%u,", cursor->who->id);
		qoo_level_write(out, cursor->who->admin ? QOO_ALL : cursor->who->level, false);
	}
	if (grant->clip_reads || grant->clip_writes) {
		fprintf(out, ",\"clipboard\":{\"reads\":%u,\"writes\":%u,\"last\":\"%s\"}",
			grant->clip_reads, grant->clip_writes, grant->clip_last_read ? "read" : "write");
	}
	qoo_apart_write(server, out, grant);
	fputc('}', out);
}

/*
 * What an agent says it is doing. Nobody checks that, and nothing depends on it:
 * it is there to be read, in Qooers, over its name in the bar, and by widgets.
 */
static const char *const doings[] = {"", "working", "waiting", "idle"};

/* False: that is none of the words for it. ("": it says nothing any more.) */
bool qoo_grant_says(struct qoo_server *server, struct qoo_grant *grant, const char *doing,
		const char *text) {
	for (size_t i = 0; i < sizeof(doings) / sizeof(doings[0]); i++) {
		if (strcmp(doing, doings[i])) {
			continue;
		}
		char line[sizeof(grant->does)];
		qoo_text_copy(line, sizeof(line), i ? text : "");
		for (char *c = line; *c; c++) { // (one line of it, wherever that is shown)
			*c = (unsigned char)*c < ' ' || *c == 0x7f ? ' ' : *c;
		}
		if (grant->doing == i && !strcmp(grant->does, line)) {
			return true; // (it still is: since when is as it was)
		}
		grant->doing = (enum qoo_doing)i;
		memcpy(grant->does, line, sizeof(line));
		grant->does_since = time(NULL);
		qoo_panel_update(server);
		return true;
	}
	return false;
}

void qoo_grant_write_doing(FILE *out, struct qoo_grant *grant) {
	if (!grant->doing) {
		fputs("null", out);
		return;
	}
	fprintf(out, "{\"state\":\"%s\",\"text\":", doings[grant->doing]);
	qoo_json_string(out, grant->does);
	fprintf(out, ",\"since\":%lld}", (long long)grant->does_since);
}

/* The same for people to read, if it is for this one to know: it can be about what is on
 * a desktop that is closed to them. */
bool qoo_grant_doing_words(struct qoo_grant *grant, struct qoo_cursor *by, char *text, size_t size) {
	struct qoo_cursor *cursor = qoo_cursor_by_id(by->server, grant->cursor);
	struct qoo_output *at = NULL;
	int on = cursor ? qoo_cursor_desktop(cursor, &at) : 0;
	if (!grant->doing || !(qoo_cursor_admin(by) || (at && qoo_desktop_open_to(at, on, by)))) {
		return false;
	}
	static const char *const alone[] = {"", "working", "waits for somebody", "nothing to do now"};
	snprintf(text, size, "%s%s", grant->does[0] && grant->doing == QOO_DOING_WAIT ? "waits: " : "",
		grant->does[0] ? grant->does : alone[grant->doing]);
	return true;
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

/* Something is not where it was on a desktop that is kept going out of sight. (No
 * number is used twice, so also not for one that is put away and is back.) */
void qoo_view_changed(struct qoo_shadow *view) {
	view->arrange = ++view->server->view_arrange;
}

void qoo_views_changed(struct qoo_server *server) {
	struct qoo_shadow *view;
	wl_list_for_each(view, &server->shadows, link) {
		qoo_view_changed(view);
	}
}

/* Something on this screen (every screen, with none given) is no longer
 * where a picture of it shows it: a window, a launcher, a notification. */
void qoo_arrange_changed(struct qoo_server *server, struct qoo_output *output) {
	qoo_widgets_look(server);
	if (output) {
		output->arrange++;
		qoo_plane_touch(output);
		qoo_audience_touch(server);
		return;
	}
	qoo_arrange_changed_screens(server);
	qoo_audience_touch(server);
	qoo_views_changed(server); // (and on the desktops out of sight)
}

/* Something of the shell's changed on the screens: what is out of sight,
 * where a program may be working, is as it was. */
void qoo_arrange_changed_screens(struct qoo_server *server) {
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		output->arrange++;
		qoo_plane_touch(output);
	}
	qoo_handoff_soon(server);
}

/* The same, of what is on the screens here, if anything is. */
void qoo_arrange_changed_at(struct qoo_server *server, const struct wlr_box *box) {
	struct qoo_output *output;
	struct wlr_box part;
	wl_list_for_each(output, &server->outputs, link) {
		if (wlr_box_intersection(&part, &output->box, box)) {
			output->arrange++;
			qoo_plane_touch(output);
		}
	}
}

void qoo_arrange_changed_of(struct qoo_toplevel *toplevel) {
	qoo_widget_moved(toplevel);
	qoo_frame_moved(toplevel);
	struct qoo_shadow *view = qoo_toplevel_view(toplevel);
	if (view) {
		qoo_view_changed(view);
		qoo_audience_touch(toplevel->server);
		return;
	}
	/* (Minimized, or on a desktop that is not showing, it is in no picture of a screen:
	 * but for the map of an infinite desktop, and all desktops at once.) */
	bool seen = toplevel->tree->node.enabled || !wlr_box_empty(&toplevel->counted) ||
		qoo_toplevel_on_plane(toplevel);
	if (toplevel->output && (seen || toplevel->output->overview)) {
		qoo_arrange_changed_by_window(toplevel);
	} // (else it is on no screen, or not yet)
}

/* The screens it is on, and was when it was last counted. (It can be over the edge of
 * its own, and on the one beside that.) */
void qoo_arrange_changed_by_window(struct qoo_toplevel *toplevel) {
	struct wlr_box now, part;
	qoo_toplevel_frame_box(toplevel, &now);
	struct qoo_output *output;
	wl_list_for_each(output, &toplevel->server->outputs, link) {
		if (output == toplevel->output || (!qoo_toplevel_on_plane(toplevel) &&
				wlr_box_intersection(&part, &output->box, &now)) ||
				wlr_box_intersection(&part, &output->box, &toplevel->counted)) {
			output->arrange++;
			qoo_plane_touch(output);
		}
	}
	/* (On an infinite desktop, or one out of sight, it is on none but its own.) */
	struct wlr_scene_node *node = &toplevel->tree->node;
	toplevel->counted = node->enabled && node->parent == toplevel->server->layer_windows ?
		now : (struct wlr_box){0};
	qoo_handoff_soon(toplevel->server);
	qoo_audience_touch(toplevel->server);
}

/* A name for what is where: on a screen, or (with a view) on one of its
 * desktops that is kept going out of sight. */
void qoo_frame_token_for(struct qoo_output *output, struct qoo_shadow *view,
		char *token, size_t size) {
	struct qoo_cursor *asks = output->server->ipc_cursor;
	uint32_t menu = asks ? asks->menu_gen : 0;
	char home[32];
	const char *name = output->wlr_output->name;
	if (output->home) {
		snprintf(home, sizeof(home), "home.%u", output->serial);
		name = home;
	}
	if (view) {
		/* (Letters, digits and ._:- only, as for a screen: programs check.) */
		snprintf(token, size, "F%08x-%s.d%d-%u-%u-%u.%u", qoo_epoch(output->server),
			name, view->desktop + 1,
			view->arrange, output->server->token_rev, view->bar, menu);
		return;
	}
	snprintf(token, size, "F%08x-%s-%u-%u-%u.%u", qoo_epoch(output->server),
		name, output->arrange, output->server->token_rev, output->bar, menu);
}

void qoo_frame_token(struct qoo_output *output, char *token, size_t size) {
	qoo_frame_token_for(output, NULL, token, size);
}

/* The bar changes more often than all else (it says where everybody is), and matters
 * only to who presses something in it: that is noted, and is no reason by itself. So
 * is what their own menu does. */
static bool frame_is(struct qoo_server *server, const char *current, const char *token) {
	const char *bar = strrchr(current, '-');
	size_t n = (size_t)(bar - current) + 1;
	if (strncmp(current, token, n)) {
		return false;
	}
	const char *menu = strchr(current + n, '.'), *was = strchr(token + n, '.');
	size_t digits = (size_t)(menu - current) - n;
	server->ipc_bar_old = !was || (size_t)(was - token) - n != digits ||
		strncmp(current + n, token + n, digits) != 0;
	server->ipc_menu_old = !was || strcmp(menu, was) != 0;
	return true;
}

/* Is that still how things are, for the cursor that is asking (if one is)? */
bool qoo_frame_current(struct qoo_server *server, const char *token) {
	char current[96];
	struct qoo_shadow *view = server->ipc_cursor ?
		qoo_cursor_view(server->ipc_cursor) : NULL;
	if (view) {
		qoo_frame_token_for(view->output, view, current, sizeof(current));
		server->ipc_frame = view->output;
		return frame_is(server, current, token);
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		qoo_frame_token(output, current, sizeof(current));
		if (!wlr_box_empty(&output->box) && frame_is(server, current, token)) {
			server->ipc_frame = output;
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

/* Who has asked for a cursor and was not let, by what they say they are called. After a no
 * (or no answer, which is one) nobody is asked about that one again for a minute; and after
 * three questions that it took back itself before there was an answer. A program that is
 * started again has the same name, so that gets it nothing. This is manners and no wall: one
 * that gives another name is another one, and two of the same name wait for each other. */
#define BACK_MOST 3
static struct asked {
	char label[64];
	uint64_t at; // when it last came to nothing
	bool no;
	int back; // so many were taken back
} asked[8];

/* (Not by qoo_now_msec, which begins again after 49 days: what is from then would count.) */
static uint64_t asked_now(void) {
	return qoo_now_usec() / 1000;
}

static uint64_t asked_wait(void) {
	const char *wait = getenv("QOO_ASK_AGAIN_MS"); // (for the tests)
	return wait ? (uint64_t)atoi(wait) : 60000;
}

static bool asked_lately(const struct asked *one) {
	return one->label[0] && asked_now() - one->at < asked_wait();
}

static struct asked *asked_by(const char *label) {
	for (size_t i = 0; i < sizeof(asked) / sizeof(asked[0]); i++) {
		if (asked_lately(&asked[i]) && !strcmp(asked[i].label, label)) {
			return &asked[i];
		}
	}
	return NULL;
}

static void asked_note(const char *label, bool no) {
	struct asked *one = asked_by(label);
	if (!one) { // (in place of the one that was longest ago)
		one = &asked[0];
		for (size_t i = 1; i < sizeof(asked) / sizeof(asked[0]); i++) {
			if (asked[i].at < one->at) { // (never: 0)
				one = &asked[i];
			}
		}
		*one = (struct asked){0};
		snprintf(one->label, sizeof(one->label), "%s", label);
	}
	one->at = asked_now();
	one->no = one->no || no;
	one->back += !no;
}

/* What it is called in the question, and here. What cannot be seen makes no other name of it:
 * space before, after, or more than one. */
static void asked_label(char *to, size_t size, const char *label) {
	char line[256];
	qoo_text_line(line, sizeof(line), label ? label : "");
	size_t n = 0;
	for (const char *s = line; *s; s++) {
		if (*s != ' ' || (n > 0 && line[n - 1] != ' ')) {
			line[n++] = *s;
		}
	}
	line[n - (n > 0 && line[n - 1] == ' ')] = '\0';
	qoo_text_copy(to, size, line[0] ? line : "an agent");
}

/* So many seconds until somebody can be asked about that one again, or 0. */
unsigned qoo_grant_ask_wait(const char *label) {
	char name[sizeof(asked[0].label)];
	asked_label(name, sizeof(name), label);
	struct asked *one = asked_by(name);
	return one && (one->no || one->back >= BACK_MOST) ?
		(unsigned)((asked_wait() - (asked_now() - one->at)) / 1000) + 1 : 0;
}

/*
 * Asking first. A program that acts for the person (the bridge to an agent
 * service) can have qoo put the question on the desktop instead of deciding
 * itself: a notification with a button for yes and one for no. A lent
 * cursor's click does not count, and leaving it alone refuses.
 */
bool qoo_grant_ask(struct qoo_server *server, const char *label,
		const struct qoo_terms *terms, pid_t pid, bool answered) {
	struct qoo_ask *ask = &server->ask;
	bool view = terms->view;
	enum qoo_level level = terms->level;
	if (ask->state == QOO_ASK_PENDING || server->locked) {
		return false;
	} else if (qoo_grant_ask_unheard(server)) {
		/* (There is one answer at a time. In place of a yes that whoever asked has
		 * not heard of, they would be told of another; and nobody of that share.) */
		if (ask->asker != server->ipc_current) {
			return false;
		}
		qoo_grant_revoke(server, qoo_grant_by_id(server, ask->grant));
		ask->state = QOO_ASK_DENIED;
	}
	char body[800], where[200] = "";
	asked_label(ask->label, sizeof(ask->label), label);
	ask->terms = *terms;
	if (terms->screen[0]) {
		snprintf(where, sizeof(where), " Only screen %s: it cannot leave it or "
			"see the others.", terms->screen);
	}
	const char *keep = qoo_setting_get(server, "agent.desktop");
	if (keep && !strcmp(keep, "on")) {
		snprintf(where + strlen(where), sizeof(where) - strlen(where),
			" Only the desktop showing now: it stays on that one, and carries on"
			" there while you are on another.");
	}
	if (view) {
		snprintf(body, sizeof(body), "“%s” wants to watch this desktop. It will "
			"get pictures of the screens and the list of windows. It cannot "
			"click or type.%s\n"
			"Leave this alone to refuse.",
			ask->label, where);
	} else {
		snprintf(body, sizeof(body), "“%s” wants a cursor of its own here.%s\n"
			"It can see: the desktops it may be on, your windows included.\n"
			"It can use: %s.\n"
			"Its programs: %s.\n"
			"Leave this alone to refuse.",
			ask->label, where, level == QOO_ALL ? "every window it can see" :
			qoo_has(level, QOO_USE) ? "every window it can see, by clicking and typing in it" :
			"the windows it opens, and those you open to it",
			terms->apart == QOO_APART_BOX ? "in a container, without your files or a network" :
			"run as you, with your files and network");
	}
	const char *wait = getenv("QOO_QUESTION_MS"); // (for the tests)
	/* (Somebody has just said yes to this one, where it said the same.) */
	uint32_t toast = answered ? 0 : qoo_notify_ask(server, NULL, "Refuse", "Allow", view ?
		"Let an agent watch this desktop?" : "Lend a cursor to an agent?", body,
		wait ? atoi(wait) : 45000);
	if (!toast && !answered) {
		return false;
	}
	ask->id++;
	ask->state = QOO_ASK_PENDING;
	ask->toast = toast;
	ask->grant = 0;
	ask->asker = server->ipc_current;
	ask->pid = pid;
	ask->collected = false;
	if (answered) {
		qoo_grant_ask_answer(server, 0, true);
	}
	return true;
}

/* There was a yes, and the one who asked is still there, and has not been told. */
bool qoo_grant_ask_unheard(struct qoo_server *server) {
	struct qoo_ask *ask = &server->ask;
	return ask->state == QOO_ASK_ALLOWED && !ask->collected && ask->asker &&
		qoo_grant_by_id(server, ask->grant);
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
		ask->state = QOO_ASK_DENIED;
		asked_note(ask->label, false);
		qoo_notify_dismiss(server, ask->toast);
	} else if (ask->state == QOO_ASK_ALLOWED && !ask->collected) {
		struct qoo_grant *grant = qoo_grant_by_id(server, ask->grant);
		if (grant) {
			qoo_grant_revoke(server, grant);
		}
		ask->state = QOO_ASK_DENIED;
	}
}

/* Someone at the desk has answered the question. */
void qoo_grant_ask_answer(struct qoo_server *server, uint32_t toast, bool allow) {
	struct qoo_ask *ask = &server->ask;
	if (ask->state != QOO_ASK_PENDING || ask->toast != toast) {
		return;
	}
	if (allow) {
		const struct qoo_terms *terms = &ask->terms;
		/* Only terms already agreed in the lender's own picture can
		 * name a home. Its fence keeps it to that single desktop. */
		struct qoo_output *screen = terms->screen[0] ?
			qoo_place_by_name(server, terms->screen) : NULL;
		if (screen && screen->home && (toast || terms->desktop != 0 ||
				!qoo_home_owner(screen))) {
			screen = NULL;
		}
		struct qoo_grant *grant = terms->screen[0] && !screen ? NULL :
			qoo_grant_create(server, NULL, NULL, ask->label, terms->view);
		if (grant) {
			grant->apart = terms->apart; // (as the question said)
			grant->pid = ask->pid;
			qoo_loan_came(server, grant);
			qoo_person_lent(qoo_cursor_by_id(server, grant->cursor)->who, terms->level,
				terms->view);
		}
		if (grant && screen) {
			qoo_grant_set_fence(server, grant, screen);
		}
		/* Lent to one desktop: it is kept to that. Or, where nobody said which,
		 * to the one that is showing, on its screen, or on each screen if it
		 * has the run of them. */
		const char *keep = qoo_setting_get(server, "agent.desktop");
		struct qoo_cursor *lent = grant ? qoo_cursor_by_id(server, grant->cursor) : NULL;
		if (lent && terms->desktop != -1 && !(screen && screen->home)) {
			if (!screen || terms->desktop < 0 ||
					!qoo_desktop_keep_to(lent, screen, terms->desktop)) {
				qoo_grant_revoke(server, grant); // (not lent further than that)
				grant = NULL;
			}
		} else if (lent && toast && keep && !strcmp(keep, "on")) {
			qoo_desktop_keep_to(lent, screen, -2);
		}
		ask->state = grant ? QOO_ASK_ALLOWED : QOO_ASK_DENIED;
		ask->grant = grant ? grant->id : 0;
		struct asked *before = asked_by(ask->label);
		if (before) {
			*before = (struct asked){0};
		}
	} else {
		ask->state = QOO_ASK_DENIED;
		asked_note(ask->label, true);
	}
}

/* The question went away unanswered: that is a no. */
void qoo_grant_ask_closed(struct qoo_server *server, uint32_t toast) {
	struct qoo_ask *ask = &server->ask;
	if (ask->state == QOO_ASK_PENDING && ask->toast == toast) {
		ask->state = QOO_ASK_DENIED;
		asked_note(ask->label, true);
	}
}

/* (The first reply is always that it is waiting, also where somebody had said
 * yes before it was asked: how it went is for the one who comes back for it,
 * and what nobody comes for is undone.) */
void qoo_grant_ask_write(struct qoo_server *server, FILE *out, bool first) {
	struct qoo_ask *ask = &server->ask;
	enum qoo_ask_state state = first ? QOO_ASK_PENDING : ask->state;
	static const char *const states[] = {"none", "pending", "allowed", "denied"};
	struct qoo_grant *grant = state == QOO_ASK_ALLOWED ?
		qoo_grant_by_id(server, ask->grant) : NULL;
	fprintf(out, "{\"id\":%u,\"state\":\"%s\",\"access\":\"%s\"", ask->id,
		states[state], ask->terms.view ? "view" : "act");
	if (qoo_home_name(ask->terms.screen)) {
		fputs(",\"screen\":", out);
		qoo_home_location(out, qoo_place_by_name(server, ask->terms.screen));
	} else if (ask->terms.screen[0]) {
		fprintf(out, ",\"screen\":\"%s\"", ask->terms.screen);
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

/* The window a command is about, by where its number is: NULL if it is not
 * about one. */
static const char *command_window(char *const *word) {
	static const char *const about[] = {"close", "minimize", "tile", "place",
		"fullscreen", "pin", "send", NULL};
	for (int i = 0; about[i]; i++) {
		if (!strcmp(word[0], about[i])) {
			return word[1];
		}
	}
	return !strcmp(word[0], "focus") || (!strcmp(word[0], "shot") &&
		!strcmp(word[1], "window")) ? word[2] : NULL;
}

/* Kept to one screen: nothing off it by name, by number or by place. */
static const char *check_fence(struct qoo_server *server,
		struct qoo_output *fence, char *const *word) {
	const char *window = command_window(word);
	struct qoo_toplevel *toplevel = window ?
		qoo_toplevel_by_id(server, (uint32_t)atoi(window)) : NULL;
	if (toplevel && toplevel->output != fence) {
		return "that window is not on this share's screen";
	}
	if (fence->home && (!strcmp(word[0], "desktop") || !strcmp(word[0], "send"))) {
		return "this share and its windows stay in this home";
	}
	if (!strcmp(word[0], "send") && strcmp(word[2], "desktop")) {
		return "this share is kept to its screen, and so are its windows";
	}
	if (!strcmp(word[0], "shot") && !strcmp(word[1], "screen") &&
			(fence->home || strcmp(word[2], fence->wlr_output->name))) {
		return "that is not this share's screen";
	}
	int points = !strcmp(word[0], "drag") ? 2 : !strcmp(word[0], "move") ||
		!strcmp(word[0], "click") || !strcmp(word[0], "scroll-at") ? 1 : 0;
	for (int i = 0; i < points; i++) {
		double x, y;
		if (qoo_number(word[2 + 2 * i], &x) && qoo_number(word[3 + 2 * i], &y) &&
				!wlr_box_contains_point(&fence->box, x, y)) {
			return "that place is not on this share's screen";
		}
	}
	return NULL;
}

/* Kept off some desktops: nothing on those, no picture of them, and no
 * sending things there. */
static const char *check_desktops(struct qoo_server *server,
		struct qoo_cursor *self, char *const *word) {
	const char *window = command_window(word);
	struct qoo_toplevel *toplevel = window ?
		qoo_toplevel_by_id(server, (uint32_t)atoi(window)) : NULL;
	struct qoo_output *on = toplevel ? toplevel->output : NULL;
	if (on && !qoo_desktop_open_to(on, toplevel->desktop, self)) {
		return "that window is on a desktop this share is kept off";
	}
	if (self->who->agent && !strcmp(word[2], "home") &&
			(!strcmp(word[0], "send") || !strcmp(word[0], "desktop"))) {
		return "this share may not go to a home";
	}
	if (!strcmp(word[0], "send") && !strcmp(word[2], "desktop") && on &&
			!qoo_desktop_open_to(on, atoi(word[3]) - 1, self)) {
		return "this share is kept off that desktop";
	}
	bool picture = !strcmp(word[0], "shot") && !strcmp(word[1], "screen");
	if (picture || (!strcmp(word[0], "send") && !strcmp(word[2], "screen"))) {
		/* Another screen is as it is showing; its own, as this cursor has it. */
		struct qoo_output *screen = picture ? qoo_output_by_name(server, word[2]) :
			qoo_place_by_name(server, word[3]);
		if (screen && !(picture && qoo_cursor_output(self) == screen) &&
				!qoo_desktop_open_to(screen, screen->desktop, self)) {
			return "this share is kept off the desktop that is showing there";
		}
	}
	if (!strcmp(word[0], "pin") && !strcmp(word[2], "desktops") &&
			qoo_cursor_restricted(self)) {
		return "this share is kept to its desktops, and so are its windows";
	}
	return NULL;
}

/* Is it kept to a screen, or off any desktop of any screen? */
bool qoo_cursor_restricted(struct qoo_cursor *cursor) {
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		if (qoo_cursor_kept(cursor, output)) {
			return true;
		}
	}
	return cursor->fence != NULL;
}

static bool one_of(const char *word, const char *const *list) {
	for (int i = 0; list[i]; i++) {
		if (!strcmp(word, list[i])) {
			return true;
		}
	}
	return false;
}

/* What this share may do with that window: look at it, go to it to click and
 * type there, and whatever is done to the window itself, each more than the
 * one before. */
static const char *check_window(struct qoo_server *server, struct qoo_cursor *self,
		char *const *word) {
	const char *window = command_window(word);
	struct qoo_toplevel *toplevel = window ?
		qoo_toplevel_by_id(server, (uint32_t)atoi(window)) : NULL;
	if (!toplevel) {
		return NULL;
	}
	enum qoo_level level = qoo_level_of(self->who, toplevel, NULL);
	if (level == QOO_NOTHING) {
		return "there is no such window"; // (it is not told that there is one)
	} else if (!strcmp(word[0], "shot")) {
		return level < QOO_SEE ? "that window is not this share's to see" : NULL;
	} else if (level <= QOO_SEE || (!strcmp(word[0], "focus") && !qoo_has(level, QOO_USE))) {
		return QOO_NOT_ITS;
	} else if (!strcmp(word[0], "focus")) {
		return NULL;
	} else if (!strcmp(word[0], "close")) {
		return qoo_has(level, QOO_CLOSE) ? NULL : QOO_NOT_TO_CLOSE;
	}
	return qoo_has(level, QOO_MOVE) ? NULL : QOO_NOT_TO_MOVE;
}

/* `word` is the command and what follows it, "" where there is no more. */
static const char *check_words(struct qoo_server *server,
		struct qoo_grant *grant, char *const *word) {
	struct qoo_cursor *self = qoo_cursor_by_id(server, grant->cursor);
	/* The request checks the same visibility as windows, including a box.
	 * An answer belongs to this share alone. Neither command acts on the window. */
	if (!strcmp(word[0], "ask-window") || !strcmp(word[0], "window-answer")) {
		return self && grant->own_cursor && !grant->guest && self->who &&
			self->who->agent && !self->who->stays && !self->who->seat ? NULL :
			"only an agent with its own cursor may ask for a window";
	}
	const char *why = NULL;
	if (self && self->fence) {
		why = check_fence(server, self->fence, word);
	}
	if (self && !why) {
		why = check_desktops(server, self, word);
	}
	if (self && !why) {
		why = check_window(server, self, word);
	}
	if (why) {
		return why;
	}
	if (!strcmp(word[0], "running")) { // (what it would find there, and no other's)
		return !word[1][0] || (uint32_t)atoi(word[1]) == grant->cursor ? NULL :
			"a shared cursor can only act as itself";
	}
	if (grant->view) {
		/* Only looking: what there is, and pictures of it. */
		static const char *const looking[] = {"windows", "desktops", "outputs",
			"panel", NULL};
		if (one_of(word[0], looking)) {
			return NULL;
		}
		if (strcmp(word[0], "shot")) {
			return "this share may look, and nothing else";
		}
	}
	if (!strcmp(word[0], "clip")) {
		char number[16];
		snprintf(number, sizeof(number), "%u", grant->cursor);
		return qoo_clip_allowed(self, grant) && !strcmp(word[1], number) ? NULL :
			"only an acting agent with its own cursor can use its clipboard";
	}
	/* Things it does as its own cursor: the first word names the cursor. */
	static const char *const as_cursor[] = {"move", "move-rel", "button",
		"scroll", "key", "type", "focus", "spawn", "desktop", "launcher",
		"click", "drag", "scroll-at", "view", "pinch", "launched", "widget-way", NULL};
	if (one_of(word[0], as_cursor)) {
		return (uint32_t)atoi(word[1]) == grant->cursor ? NULL :
			"a shared cursor can only act as itself";
	}
	/* Looking around, and handling windows the way anyone at the desk can. */
	static const char *const plain[] = {"windows", "desktops", "outputs",
		"panel", "close", "minimize", "tile", "place", "fullscreen", "pin", "send", NULL};
	if (one_of(word[0], plain)) {
		return NULL;
	}
	if (!strcmp(word[0], "shot")) {
		if (strncmp(word[3], "most=", 5) ? word[3][0] : word[4][0]) {
			return "a shared cursor gets its pictures in the reply, not in a file";
		}
		if (!strcmp(word[1], "cursor") && (uint32_t)atoi(word[2]) != grant->cursor) {
			return "a shared cursor can only act as itself";
		}
		if (strcmp(word[1], "cursor") && strcmp(word[1], "window") &&
				strcmp(word[1], "screen")) {
			return "not something a shared cursor can do"; // (another's picture)
		}
		return NULL;
	}
	return "not something a shared cursor can do";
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
	} else if (!strncmp(line, "doing ", 6)) {
		/* (Also while it is paused: else what is read here is what it did before.) */
		*code = "denied";
		return !grant->guest && (uint32_t)strtoul(line + 6, NULL, 10) == grant->cursor ? NULL :
			"a shared cursor can only speak for itself";
	} else if (grant->paused) {
		*code = "paused";
		return "this share is paused";
	} else if (server->locked) {
		*code = "locked";
		return "the screen is locked";
	}
	*code = "denied";
	/* Taken apart by the very function the command itself is, and none of it
	 * cut short: what is allowed here has to be what is then done. */
	char *copy = strdup(line), *rest = copy;
	if (!copy) {
		return "out of memory";
	}
	char *word[6];
	for (int i = 0; i < 6; i++) {
		word[i] = qoo_next_word(&rest);
	}
	const char *why = check_words(server, grant, word);
	free(copy);
	return why;
}
