/*
 * Control socket. One text command per line in, one line of JSON out.
 *
 * This is how a program (a test, a script, an AI agent) gets a cursor of its
 * own: it creates one, then moves, clicks and types with it, with its own
 * focus, without disturbing anyone else's. See tools/qooctl.
 */
#include <errno.h>
#include <fcntl.h>
#include <glib.h>
#include <linux/input-event-codes.h>
#include <png.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include "qoo.h"
#include "sound.h"

/* Keep the original offer and authority through every piece, including a
 * last reply which may still be waiting to go out after we free the PNG. */
struct ipc_picture {
	uint32_t cursor, serial, owner, locks;
	uint32_t grant, revision, audience, audience_revision;
	uint64_t generation;
	bool answer;
	struct wl_event_source *timer;
	char *bytes;
	size_t size, at;
};

struct ipc_client {
	struct wl_list link;
	struct qoo_server *server;
	int fd;
	struct wl_event_source *source;
	char buf[16384];
	size_t len;
	uint32_t grant; // not 0: this connection may only act as a shared cursor
	bool bound;     // ...and that share ends when this connection does
	bool widget_final; // the hub asks for where its widgets are when qoo ends
	/* A reply it has not read all of yet. qoo does not wait for it, and does
	 * nothing more for it until it has. */
	char *unsent;
	size_t unsent_len, unsent_at;
	struct wl_event_source *unsent_timer;
	/* It is a share's, and was let do what it asked last. How things stood
	 * then: if that has changed since, it gets no more of the answer. */
	bool asked;
	uint32_t asked_revision, asked_locks;
	/* A picture being made, and the reply it goes into. (And where it is in
	 * `unsent`.) */
	struct qoo_shot_job *shot;
	char *shot_reply, *shot_path;
	uint32_t shot_audience; // not 0: it is what they see, sent back
	size_t unsent_from, unsent_to;
	/* A picture asked for while things are on the move there: asked again
	 * in a moment, when they have arrived. */
	struct wl_event_source *again_timer;
	char *again;
	int waited;
	int wait; // for so long (ms), before that
	struct qoo_picked *picked; // what somebody is choosing, or that is being made, for it
	/* A long text on its way to an app, a stretch at a time. */
	struct wl_event_source *type_timer;
	uint32_t type_cursor, type_serial, type_gen;
	int typed; // characters of it, so far
	uint32_t type_theirs; // (as in arg_typist)
	bool type_locked; // it began as the password, or it did not
	uint32_t type_in; // the one that has the window: another, in a home on a monitor
	/* What is on a clipboard, being read; or put there, in several pieces. */
	struct qoo_clip_read *clip;
	struct ipc_picture picture;
	char *clip_data;
	size_t clip_size, clip_capacity;
	uint32_t clip_serial; // (of the cursor it is for)
	uint32_t clip_theirs;
	uint32_t draft_revision, draft_locks, draft_audience;
	bool draft_png;
	uint64_t clip_generation; // the offer an agent asked for
	bool clip_answer, draft_lost;
	char *type_text;
	size_t type_at;
	bool type_ok;
	bool handed; // it is a line between two clipboards now (cliplink.c)
	/* A drag on its way: the button is down, the pointer travels a step at
	 * a time, and the answer is owed when the button comes up. */
	struct wl_event_source *drag_timer;
	uint32_t drag_cursor, drag_button;
	double drag_x, drag_y, drag_to_x, drag_to_y;
	int drag_step;
	/* It wants to know what is different when it is done, and that is its answer
	 * till then. */
	bool after_asked;
	struct qoo_after *after;
	struct wl_event_source *after_timer;
	char *after_reply;
};

/* A drag takes about a quarter of a second, as a hand's would: an app
 * that moves its own window, or starts a drag-and-drop, does so by asking
 * for it while the button is still held, which it cannot if press, travel
 * and release all reach it at once. */
#define DRAG_STEPS 12
#define DRAG_STEP_MS 16

/* A long text is typed a stretch at a time, so that the app can keep up:
 * handed ten thousand keys at once it cannot read them fast enough, and is
 * disconnected for it. Anything shorter than a stretch goes at once. */
#define TYPE_STRETCH 128
#define TYPE_STEP_MS 8

/* How often it is looked whether a window has come of what a share has started. */
#define LAUNCHED_MS 40

/* A program that takes nothing of its answer for this long is let go. */
#define UNSENT_MS 10000

static void reply_error(FILE *out, const char *message) {
	fputs("{\"ok\":false,\"error\":", out);
	qoo_json_string(out, message);
	fputc('}', out);
}

/* Not allowed, and nothing was done: said the way a lent cursor's other
 * refusals are, so that a program can tell. */
static void reply_refused(FILE *out, const char *code, const char *message) {
	fputs("{\"ok\":false,\"error\":", out);
	qoo_json_string(out, message);
	fprintf(out, ",\"code\":\"%s\",\"dispatched\":false}", code);
}

/* What it goes by is not so any more. `about` says which of that: a frame, the bar in
 * it, where the keys go (focus), or something it has started (launch). */
static void reply_stale(FILE *out, const char *about, const char *message, bool begun) {
	fputs("{\"ok\":false,\"error\":", out);
	qoo_json_string(out, message);
	fprintf(out, ",\"code\":\"stale_ref\",\"about\":\"%s\",\"dispatched\":%s}", about,
		begun ? "true" : "false");
}

static void reply_denied(FILE *out, const char *message) {
	reply_refused(out, "denied", message);
}

/* It could be done, and not at this moment. */
static void reply_busy(FILE *out, const char *message) {
	reply_refused(out, "busy", message);
}

/* A press is refused, rather than coming to nothing, on what is not this
 * cursor's to use. */
static bool barred(struct qoo_cursor *cursor, double x, double y, uint32_t button, bool held,
		FILE *out) {
	const char *why = qoo_cursor_barred(cursor, x, y, button, held);
	if (why && (!strcmp(why, QOO_BAR_OLD) || !strcmp(why, QOO_NOT_IN_PICTURE) ||
			!strcmp(why, QOO_MENU_OLD))) {
		reply_stale(out, !strcmp(why, QOO_BAR_OLD) ? "bar" : "frame", why, false);
	} else if (why) {
		reply_refused(out, !strcmp(why, QOO_OTHERS_MENU) || !strcmp(why, QOO_NOT_THERE) ?
			"busy" : "denied", why);
	}
	return why != NULL;
}

/* Is the same thing there, to press? (These are compared, and not looked into: one of
 * them may be gone.) */
static bool same_there(const struct qoo_hit *a, const struct qoo_hit *b) {
	return a->part == b->part && a->toplevel == b->toplevel && a->layer == b->layer &&
		a->launcher_owner == b->launcher_owner && a->toast_id == b->toast_id;
}

/* Where a cursor has come to: on the screens, or on the one of its own. */
static void write_place(FILE *out, struct qoo_cursor *cursor) {
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	fprintf(out, "{\"ok\":true,\"x\":%d,\"y\":%d}", (int)x, (int)y);
}

static bool barred_here(struct qoo_cursor *cursor, uint32_t button, bool held, FILE *out) {
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	return barred(cursor, x, y, button, held, out);
}

static void write_cursor(FILE *out, struct qoo_cursor *cursor) {
	fprintf(out, "{\"id\":%u,\"name\":", cursor->id);
	qoo_json_string(out, cursor->name);
	fprintf(out, ",\"x\":%d,\"y\":%d,\"color\":\"#%02x%02x%02x\",\"persistent\":%s",
		(int)cursor->wlr_cursor->x, (int)cursor->wlr_cursor->y,
		(int)(cursor->color[0] * 255 + 0.5f), (int)(cursor->color[1] * 255 + 0.5f),
		(int)(cursor->color[2] * 255 + 0.5f), cursor->persistent ? "true" : "false");
	if (cursor->focus) {
		fprintf(out, ",\"focus\":%u", cursor->focus->id);
	} else {
		fputs(",\"focus\":null", out);
	}
	struct qoo_grant *grant = qoo_grant_for_cursor(cursor->server, cursor->id);
	if (grant) {
		fputs(",\"shared\":", out);
		qoo_grant_write(cursor->server, out, grant, false);
	} else {
		fputs(",\"shared\":null", out);
	}
	if (cursor->own) { // (x and y are on the desk; this is on their own screen)
		fprintf(out, ",\"own\":{\"audience\":%u,\"x\":%d,\"y\":%d}", cursor->guest,
			(int)cursor->guest_x, (int)cursor->guest_y);
	}
	if (cursor->visits) { // (in somebody's own desktop there, for whoever is at it)
		fputs(",\"on_monitor\":", out);
		qoo_json_string(out, qoo_visit_monitor(cursor));
	}
	/* The pointer image showing: one of qoo's, or the app's own. */
	fprintf(out, ",\"shape\":\"%s\"", cursor->shape < 0 ? "app" :
		qoo_shape_name((enum qoo_shape)cursor->shape));
	/* Where it is: the desktop it is on, and whether that one is showing
	 * (it is drawn, and can act, only while it is). */
	struct qoo_output *screen = NULL;
	int desktop = qoo_cursor_desktop(cursor, &screen);
	if (screen) {
		fputs(",\"output\":", out);
		qoo_home_location(out, screen);
		fprintf(out, ",\"desktop\":%d", desktop + 1);
	} else {
		fputs(",\"output\":null,\"desktop\":0", out);
	}
	fprintf(out, ",\"here\":%s,\"live\":%s", qoo_cursor_here(cursor) ? "true" : "false",
		qoo_cursor_live(cursor) ? "true" : "false");
	fprintf(out, ",\"launcher\":%s", cursor->launcher ? "true" : "false");
	if (!cursor->server->ipc_cursor && cursor->exit_note) {
		fputs(",\"exit_note\":", out);
		qoo_exit_note_describe(cursor, out);
	}
	fputs(",\"devices\":[", out);
	struct qoo_device *device;
	bool first = true;
	wl_list_for_each(device, &cursor->server->devices, link) {
		if (device->cursor == cursor && !device->synthetic) {
			fprintf(out, "%s%u", first ? "" : ",", device->id);
			first = false;
		}
	}
	fputs("]}", out);
}

/* A window of which this share may only know that it is there, and where. */
static void write_box(FILE *out, struct qoo_toplevel *toplevel) {
	struct wlr_box box;
	struct qoo_map map;
	qoo_toplevel_frame_box(toplevel, &box);
	qoo_toplevel_map(toplevel, &map);
	qoo_map_box(&map, &box);
	fprintf(out, "{\"id\":%u,\"box\":true,\"title\":\"\",\"app_id\":\"\",\"usable\":false,"
		"\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"output\":", toplevel->id, box.x,
		box.y, box.width, box.height);
	qoo_home_location(out, toplevel->output);
	fprintf(out, ",\"desktop\":%d,\"visible\":%s,\"focused_by\":[]}", toplevel->desktop + 1,
		qoo_toplevel_visible(toplevel) && qoo_toplevel_with(toplevel,
			toplevel->server->ipc_cursor) ? "true" : "false");
}

/* Where a window is, for a pointer that is to go there: as it is seen, which
 * on an infinite desktop can be smaller or bigger than the app has made it. */
static void write_window(FILE *out, struct qoo_toplevel *toplevel) {
	struct wlr_box box, content, seen;
	struct qoo_map map;
	qoo_toplevel_frame_box(toplevel, &box);
	int title = qoo_toplevel_titlebar(toplevel), b = qoo_toplevel_border(toplevel);
	content = (struct wlr_box){box.x + b, box.y + b + title, toplevel->content_w,
		toplevel->content_h};
	qoo_toplevel_map(toplevel, &map);
	qoo_map_box(&map, &box);
	qoo_map_box(&map, &content);
	bool in_view = toplevel->output &&
		wlr_box_intersection(&seen, &box, &toplevel->output->box);
	fprintf(out, "{\"id\":%u,\"title\":", toplevel->id);
	qoo_json_string(out, toplevel->xdg_toplevel->title);
	fputs(",\"app_id\":", out);
	qoo_json_string(out, toplevel->xdg_toplevel->app_id);
	if (toplevel->started_by[0]) {
		fputs(",\"started_by\":", out);
		qoo_json_string(out, toplevel->started_by);
	}
	/* For an agent: may it use this one? For anyone else: which may, besides
	 * the one that started it. */
	if (toplevel->server->ipc_cursor) {
		fprintf(out, ",\"usable\":%s", qoo_may_use(toplevel->server->ipc_cursor,
			toplevel) ? "true" : "false");
		struct qoo_cursor *by = toplevel->server->ipc_cursor;
		fputc(',', out);
		qoo_level_write(out, qoo_level_of(by->who, toplevel, NULL), true);
	} else if (!qoo_access_none(&toplevel->access)) {
		fputs(",\"open_to\":", out);
		qoo_access_cursors(toplevel->server, out, &toplevel->access);
		fputs(",\"access\":", out);
		qoo_access_write(out, &toplevel->access);
	}
	struct qoo_toplevel *of = qoo_toplevel_parent(toplevel);
	if (!toplevel->server->ipc_cursor && of) { // (it is a dialog of that one)
		fprintf(out, ",\"parent\":%u", of->id);
	}
	if (!toplevel->server->ipc_cursor && toplevel->opened_by) {
		fprintf(out, ",\"opened_by\":%u", toplevel->opened_by);
	}
	if (!toplevel->server->ipc_cursor && !qoo_access_none(&toplevel->shared)) {
		fputs(",\"shared\":", out);
		qoo_access_write(out, &toplevel->shared);
	}
	fprintf(out, ",\"pid\":%d,\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d",
		(int)toplevel->cseat->pid, box.x, box.y, box.width, box.height);
	fprintf(out, ",\"content\":{\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d}"
		",\"scale\":%.4g,\"in_view\":%s", content.x, content.y, content.width,
		content.height, map.zoom, in_view ? "true" : "false");
	fprintf(out, ",\"minimized\":%s,\"tile\":\"%s\",\"fullscreen\":%s,"
		"\"on_top\":%s,\"every_desktop\":%s,\"responding\":%s",
		toplevel->minimized ? "true" : "false", qoo_tile_name(toplevel->tile),
		toplevel->fullscreen ? "true" : "false",
		toplevel->on_top ? "true" : "false", toplevel->sticky ? "true" : "false",
		qoo_responds(toplevel) ? "true" : "false");
	if (qoo_handoff_away(toplevel)) {
		fputs(",\"on_mac\":true", out);
	}
	if (toplevel->widget) {
		fputs(",\"widget\":true", out);
	}
	if (!toplevel->server->ipc_cursor) { // (not a lent cursor's business)
		char *where = qoo_widget_where(toplevel);
		if (where) {
			fputs(",\"kept\":", out);
			qoo_json_string(out, where);
			free(where);
		}
		if (toplevel->widget && toplevel->page[0]) {
			fputs(",\"page\":", out);
			qoo_json_string(out, toplevel->page);
		}
		fputs(",\"seen_by\":", out);
		qoo_json_string(out, toplevel->seen_by);
	}
	fputs(",\"output\":", out);
	qoo_home_location(out, toplevel->output);
	/* (Visible to whoever asks: a program sees the desktop it is on.) */
	struct qoo_cursor *asking = toplevel->server->ipc_cursor;
	fprintf(out, ",\"desktop\":%d,\"visible\":%s", toplevel->desktop + 1,
		(asking && qoo_cursor_roams(asking) ?
			qoo_toplevel_visible(toplevel) && qoo_toplevel_with(toplevel, asking) :
			qoo_toplevel_showing(toplevel)) ? "true" : "false");
	fputs(",\"focused_by\":[", out);
	struct qoo_cursor *cursor;
	bool first = true;
	wl_list_for_each(cursor, &toplevel->server->cursors, link) {
		if (cursor->focus == toplevel) {
			fprintf(out, "%s%u", first ? "" : ",", cursor->id);
			first = false;
		}
	}
	fputs("]}", out);
}

/* Undo \n, \t and \\ escapes in place. */
static void unescape(char *s) {
	char *w = s;
	for (; *s; s++) {
		if (*s == '\\' && s[1]) {
			s++;
			*w++ = *s == 'n' ? '\n' : *s == 't' ? '\t' : *s == 'e' ? 0x1b :
				*s == 'b' ? '\b' : *s;
		} else {
			*w++ = *s;
		}
	}
	*w = '\0';
}

/* Split off the next space-delimited word; returns "" at the end. */
char *qoo_next_word(char **rest) {
	char *s = *rest;
	while (*s == ' ') s++;
	char *word = s;
	while (*s && *s != ' ') s++;
	if (*s) {
		*s++ = '\0'; // exactly one separator, so free text keeps its spaces
	}
	*rest = s;
	return word;
}

static struct qoo_cursor *arg_cursor(struct qoo_server *server, char **rest,
		FILE *out) {
	char *word = qoo_next_word(rest);
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, (uint32_t)atoi(word));
	if (!cursor) {
		reply_error(out, "no such cursor");
	}
	return cursor;
}

/* The cursor of somebody with a screen of their own, for what they do themselves: it
 * counts only when what they do with a mouse and a keyboard would. NULL, and why. (While
 * the screen is locked their keyboard is for the password, as everybody's is.) */
static struct qoo_cursor *their_cursor(struct qoo_server *server, uint32_t id,
		const char **why) {
	struct qoo_audience *audience = qoo_audience_by_id(server, id);
	struct qoo_cursor *cursor = audience ? qoo_audience_cursor(audience) : NULL;
	struct qoo_grant *grant = cursor ? qoo_grant_for_cursor(server, cursor->id) : NULL;
	bool password = server->locked && grant && cursor->own && !grant->paused;
	*why = !cursor ? "nobody has a screen of their own by that number" :
		!password && (!qoo_guest_heard(cursor) || qoo_audience_waits(audience)) ?
		"nothing they do counts now" : NULL;
	return *why ? NULL : cursor;
}

/* The same as arg_cursor; or "audience=ID" for one of those (`theirs`, or 0), or
 * "viewer=NAME" for whoever looks at the main screen by the program that has connected
 * from a socket of that name. */
static struct qoo_cursor *arg_typist(struct qoo_server *server, char **rest,
		uint32_t *theirs, FILE *out) {
	*theirs = 0;
	if (!strncmp(*rest, "viewer=", 7) && !server->ipc_cursor) {
		struct qoo_cursor *cursor = qoo_viewer_cursor(server, qoo_next_word(rest) + 7);
		if (!cursor) {
			reply_error(out, "that viewer is not here, or not yet");
		}
		return cursor;
	} else if (strncmp(*rest, "audience=", 9) || server->ipc_cursor) {
		return arg_cursor(server, rest, out);
	}
	const char *why;
	*theirs = (uint32_t)strtoul(qoo_next_word(rest) + 9, NULL, 10);
	struct qoo_cursor *cursor = their_cursor(server, *theirs, &why);
	if (!cursor) {
		reply_error(out, why);
	}
	return cursor;
}

/* "all|CURSOR on|off": everybody (NULL), or the agent that has that cursor. (For
 * people, and for less than all or nothing, there is `person`.) */
static bool arg_agent(struct qoo_server *server, char **rest, struct qoo_person **who,
		bool *on, FILE *out) {
	char *which = qoo_next_word(rest), *how = qoo_next_word(rest);
	struct qoo_cursor *cursor = strcmp(which, "all") ?
		qoo_cursor_by_id(server, (uint32_t)atoi(which)) : NULL;
	*who = cursor ? cursor->who : NULL;
	*on = !strcmp(how, "on");
	const char *wrong = !*on && strcmp(how, "off") ? "say who (all, or a cursor), and "
		"on or off" : strcmp(which, "all") && !(cursor && cursor->who->agent) ?
		"that cursor is not lent to an agent" : NULL;
	if (wrong) {
		reply_error(out, wrong);
	}
	return !wrong;
}

/* What that comes to: everything, or what it was opened to is taken back. (What
 * has been closed to somebody by name stays closed.) */
static bool say_on(struct qoo_access *access, struct qoo_person *who, bool on,
		enum qoo_level *level) {
	*level = on ? QOO_ALL : QOO_UNSAID;
	return on || qoo_has(qoo_access_said(access, who ? who->id : 0), QOO_USE);
}

/* And with "all off", from each it was opened to by name. The next of those. */
static struct qoo_person *still_open(struct qoo_server *server,
		struct qoo_access *access) {
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (access->of[i].who && qoo_has(access->of[i].level, QOO_USE)) {
			return qoo_person_by_id(server, access->of[i].who);
		}
	}
	return NULL;
}

/* A place, or an amount: a plain number. */
static bool arg_number(char **rest, double *value, FILE *out) {
	if (qoo_number(qoo_next_word(rest), value)) {
		return true;
	}
	reply_error(out, "that takes numbers");
	return false;
}

/* The same where it may be left out, and is then nothing. */
static bool arg_optional(char **rest, double *value, FILE *out) {
	while (**rest == ' ') (*rest)++;
	*value = 0;
	return !**rest || arg_number(rest, value, out);
}

#define MENU_OPEN "a menu is open in another window of that app, and has its keys"
#define UNTYPABLE "some of that is not text that can be typed"

static int characters(const char *text, size_t bytes) {
	int n = 0;
	for (size_t i = 0; i < bytes; i++) {
		n += (text[i] & 0xc0) != 0x80;
	}
	return n;
}

/* Why something that was under way had to stop: one of the codes, or that what it went
 * by is not so any more, which is said as "stale_ref" and with what that was. */
#define SHARE_OLD "share" // what is seen and may be done has changed
#define KEYS_OLD "focus"

static const char *stopped_words(const char *code, char *words, size_t size) {
	bool old = !strcmp(code, SHARE_OLD) || !strcmp(code, KEYS_OLD);
	snprintf(words, size, old ? "\"code\":\"stale_ref\",\"about\":\"%s\"" :
		"\"code\":\"%s\"", code);
	return words;
}

/* What became of a text that was not typed to its end. */
static void typing_cut(char *reply, size_t size, const char *code, int typed) {
	char words[60];
	snprintf(reply, size, "{\"ok\":false,\"error\":\"the typing was cut short%s\","
		"%s,\"dispatched\":true,\"typed\":%d}",
		!strcmp(code, KEYS_OLD) ? ": the keys go somewhere else now" :
		!strcmp(code, "busy") ? ": " MENU_OPEN : "",
		stopped_words(code, words, sizeof(words)), typed);
}

static bool ipc_client_busy(struct ipc_client *client);
static int ipc_drag_step(void *data);
static int ipc_type_step(void *data);
static void ipc_shot_done(void *data, bool ok, const char *base64, size_t size);
static void ipc_clip_done(void *data, const char *words, const char *why);

#define NO_CLIP "there is no text on that clipboard"
#define NO_PNG "there is no PNG on that clipboard"
#define PNG_PIECE (48 * 1024)
#define PNG_IDLE_MS 30000

static void draft_drop(struct ipc_client *client) {
	free(client->clip_data);
	client->clip_data = NULL;
	client->draft_png = false;
	client->clip_capacity = client->clip_size = 0;
}

/* An agent may have several connections. Reserve at most eight full texts
 * or one full picture across all of them. Reclaim idle invalid drafts.
 * People may have eight full pictures on their way, all of them together. */
static bool draft_room(struct ipc_client *client, size_t capacity) {
	struct ipc_client *other;
	if (!client->grant) {
		size_t room = 8 * (size_t)(QOO_CLIP_PNG_MOST + 1);
		if (!client->draft_png) return true;
		wl_list_for_each(other, &client->server->ipc_clients, link) {
			if (other == client || other->grant || !other->draft_png) continue;
			room -= other->clip_capacity; // (each had room when it took that)
		}
		return capacity <= room;
	}
	size_t left = 8 * (QOO_CLIP_MOST + 1);
	wl_list_for_each(other, &client->server->ipc_clients, link) {
		if (other == client || !other->grant || !other->clip_data) {
			continue;
		}
		struct qoo_grant *grant = qoo_grant_by_id(other->server, other->grant);
		if (!grant || grant->revision != other->draft_revision ||
				other->draft_locks != other->server->locks) {
			draft_drop(other);
			other->draft_lost = true;
			continue;
		}
		if (other->clip_capacity > left) {
			return false;
		}
		left -= other->clip_capacity;
	}
	return capacity <= left;
}

/* Each piece is a complete base64 string. GLib skips stray characters, so
 * check the alphabet and padding before decoding in the command buffer. */
static bool png_piece(char *piece, size_t *size) {
	static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
	size_t n = strlen(piece), digits = strspn(piece, alphabet);
	if (!n || n % 4 || n - digits > 2 || strspn(piece + digits, "=") != n - digits) return false;
	gsize decoded;
	g_base64_decode_inplace(piece, &decoded);
	*size = decoded;
	return decoded == n / 4 * 3 - (n - digits);
}

/* Check the PNG envelope without decompressing pixels or metadata here.
 * Only uploads declare a size and have a dimension limit. */
static bool png_complete(const char *data, size_t size, const char *count) {
	const png_byte *p = (const png_byte *)data;
	if (count && (!*count || count[strspn(count, "0123456789")] ||
			strtoul(count, NULL, 10) != size)) return false;
	if (size < 33 || png_sig_cmp(p, 0, 8) ||
			png_get_uint_32(p + 8) != 13 || memcmp(p + 12, "IHDR", 4)) return false;
	uint32_t width = png_get_uint_32(p + 16), height = png_get_uint_32(p + 20);
	if (!width || !height || (count && (width > 4096 || height > 4096)) ||
			p[26] || p[27] || p[28] > 1) return false;
	unsigned depth = p[24], color = p[25];
	if (color != 0 && color != 2 && color != 3 && color != 4 && color != 6) return false;
	if (depth != 8 && !(depth == 16 && color != 3) &&
			!((color == 0 || color == 3) && (depth == 1 || depth == 2 || depth == 4))) return false;
	bool pixels = false;
	for (size_t at = 33; size - at >= 12;) {
		size_t n = png_get_uint_32(p + at);
		if (n > size - at - 12 || !memcmp(p + at + 4, "IHDR", 4)) return false;
		if (n && !memcmp(p + at + 4, "IDAT", 4)) pixels = true;
		if (!memcmp(p + at + 4, "IEND", 4)) return pixels && !n && at + 12 == size;
		at += n + 12;
	}
	return false;
}

static int picture_drop(void *data) {
	struct ipc_picture *picture = data;
	if (picture->timer) wl_event_source_remove(picture->timer);
	picture->timer = NULL;
	free(picture->bytes);
	picture->bytes = NULL;
	return 0;
}

/* Count jobs still reading their pipes too. At most four full pictures
 * (32 MiB), with at most half of that held by agents. */
static bool picture_room(struct ipc_client *client) {
	int total = 0, agents = 0;
	struct ipc_client *other;
	wl_list_for_each(other, &client->server->ipc_clients, link) {
		if (other->picture.timer) {
			total++;
			if (other->grant) agents++;
		}
	}
	return total < 4 && (!client->grant || agents < 2);
}

static bool picture_current(struct ipc_client *client) {
	struct ipc_picture *p = &client->picture;
	struct qoo_server *server = client->server;
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, p->cursor);
	if (!cursor || cursor->serial != p->serial || server->locked || server->locks != p->locks) {
		return false;
	}
	struct qoo_cursor *owner = qoo_clip_owner(cursor);
	if (owner->serial != p->owner || owner->clip_generation != p->generation) return false;
	if (p->audience) {
		/* Pausing a guest changes the loan even if their view stays the same. */
		struct qoo_grant *guest = qoo_grant_for_cursor(server, cursor->id);
		const char *why;
		return guest && guest->id == p->grant && guest->revision == p->revision &&
			qoo_audience_current(server, p->audience, p->audience_revision) &&
			their_cursor(server, p->audience, &why) == cursor;
	}
	if (!client->grant) return true;
	struct qoo_grant *loan = qoo_grant_by_id(server, client->grant);
	return owner == cursor && loan && loan->id == p->grant &&
		loan->revision == p->revision && qoo_clip_readable(cursor, loan);
}

static void picture_piece(struct ipc_client *client, FILE *out) {
	struct ipc_picture *p = &client->picture;
	size_t n = p->size - p->at;
	bool more = n > PNG_PIECE;
	if (more && wl_event_source_timer_update(p->timer, PNG_IDLE_MS) < 0) {
		picture_drop(p);
		reply_error(out, "could not wait for the next piece");
		return;
	}
	if (more) n = PNG_PIECE;
	char *encoded = g_base64_encode((const guchar *)p->bytes + p->at, n);
	fprintf(out, "{\"ok\":true,\"size\":%zu,\"data\":\"%s\",\"more\":%s}",
		p->size, encoded, more ? "true" : "false");
	g_free(encoded);
	p->answer = true;
	p->at += n;
	if (!more) picture_drop(p);
}

static void ipc_picture_done(void *data, char *png, size_t size, const char *why);

static const char *draft_append(struct ipc_client *client, const char *piece, size_t n) {
	size_t most = client->draft_png ? QOO_CLIP_PNG_MOST : QOO_CLIP_MOST;
	if (n > most - client->clip_size) {
		return client->draft_png ? "that picture is too large" : "that is too much text";
	}
	size_t need = client->clip_size + n + 1;
	if (need > client->clip_capacity) {
		size_t more = client->clip_capacity ? client->clip_capacity : 4096;
		while (more < need) more *= 2;
		if (more > most + 1) more = most + 1;
		if (!draft_room(client, more)) {
			return !client->draft_png ? "too much text waiting for agents" : client->grant ?
				"too much waiting for agents" : "other pictures are on their way. Try again in a moment";
		}
		char *data = realloc(client->clip_data, more);
		if (!data) return "out of memory";
		client->clip_data = data;
		client->clip_capacity = more;
	}
	memcpy(client->clip_data + client->clip_size, piece, n);
	client->clip_size += n;
	client->clip_data[client->clip_size] = '\0';
	return NULL;
}

/* screenshot CURSOR [choose|whole|window ID|area X Y WIDTH HEIGHT]
 * What the keys do for that cursor: onto its clipboard, and into a file, whose name is
 * the answer. That comes when there is one; or when they have thought better of it. */
static void screenshot(struct qoo_server *server, char *rest, FILE *out) {
	struct ipc_client *client = server->ipc_current;
	struct qoo_picked *picked = client->picked;
	if (!picked) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *what = qoo_next_word(&rest);
		struct wlr_box box = {0};
		struct qoo_toplevel *window = NULL;
		bool choose = !*what || !strcmp(what, "choose"), whole = !strcmp(what, "whole");
		if (!strcmp(what, "window")) {
			window = qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		}
		bool area = !strcmp(what, "area") && sscanf(rest, "%d %d %d %d", &box.x, &box.y,
			&box.width, &box.height) == 4 && box.width > 0 && box.height > 0;
		if (!choose && !whole && !window && !area) {
			reply_error(out, "usage: screenshot CURSOR [choose | whole | window ID | "
				"area X Y WIDTH HEIGHT]");
			return;
		}
		if (qoo_lent(cursor)) {
			reply_error(out, "that cursor is lent: it has its pictures with \"shot\"");
			return;
		}
		picked = client->picked = qoo_picked_create(server, NULL, NULL);
		if (!picked) {
			reply_error(out, "could not take the picture");
			return;
		}
		if (choose) {
			qoo_pick_start(cursor, QOO_PICK_PICTURE, picked);
		} else if (whole) {
			qoo_pick_whole(cursor, picked);
		} else {
			qoo_pick_part(cursor, window, &box, picked);
		}
	}
	if (picked->state == QOO_PICK_CHOOSING) {
		client->wait = 30;
		return;
	}
	client->picked = NULL;
	if (picked->state == QOO_PICK_NOT) {
		reply_error(out, picked->why);
	} else {
		fputs("{\"ok\":true,\"path\":", out);
		if (picked->path) {
			qoo_json_string(out, picked->path);
		} else {
			fputs("null", out);
		}
		fprintf(out, ",\"width\":%d,\"height\":%d}", picked->width, picked->height);
	}
	qoo_picked_drop(picked);
}

/* ask-share: an app wants to share a screen. Which one, if whoever is at the desk lets it? */
static void ask_share(struct qoo_server *server, FILE *out) {
	struct ipc_client *client = server->ipc_current;
	if (!client->picked) {
		client->picked = qoo_picked_create(server, NULL, NULL);
		if (!client->picked) {
			reply_error(out, "nobody can be asked");
			return;
		}
		qoo_screen_ask(server, NULL, true, client->picked);
	}
	struct qoo_picked *picked = client->picked;
	if (picked->state == QOO_PICK_CHOOSING) {
		client->wait = 50;
		return;
	}
	client->picked = NULL;
	if (picked->state == QOO_PICK_DONE) {
		fputs("{\"ok\":true,\"screen\":", out);
		qoo_json_string(out, picked->screen);
		fputc('}', out);
	} else {
		reply_error(out, picked->why);
	}
	qoo_picked_drop(picked);
}

static pid_t ipc_pid(struct qoo_server *server) {
	struct ucred from = {0};
	socklen_t size = sizeof(from);
	struct ipc_client *client = server->ipc_current;
	return client && getsockopt(client->fd, SOL_SOCKET, SO_PEERCRED, &from, &size) == 0 ?
		from.pid : 0;
}

static void handle_command(struct qoo_server *server, char *line, FILE *out) {
	char *rest = line;
	char *cmd = qoo_next_word(&rest);
	uint32_t now = qoo_now_msec();
	qoo_plane_flush(server); // (things are where the last command put them)

	if (!strcmp(cmd, "cursors")) {
		fputs("{\"ok\":true,\"cursors\":[", out);
		struct qoo_cursor *cursor;
		bool first = true;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (!first) fputc(',', out);
			first = false;
			write_cursor(out, cursor);
		}
		fputs("]}", out);
	} else if (!strcmp(cmd, "windows")) {
		fputs("{\"ok\":true,\"windows\":[", out);
		struct qoo_toplevel *toplevel;
		bool first = true;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			enum qoo_level level = qoo_level_told(server->ipc_cursor, toplevel);
			if (level == QOO_NOTHING) {
				continue;
			}
			if (!first) fputc(',', out);
			first = false;
			if (level == QOO_BOX) {
				write_box(out, toplevel);
			} else {
				write_window(out, toplevel);
			}
		}
		fputs("]}", out);
	} else if (!strcmp(cmd, "stats")) {
		/* stats [leaks]: how much there is of everything, and what drawing costs. (Not for
		 * a lent cursor: it says how busy everybody is.) */
		qoo_stats_describe(server, !strcmp(qoo_next_word(&rest), "leaks"), out);
	} else if (!strcmp(cmd, "running")) {
		/* running [CURSOR]: what is in the list of that name for them; or for an agent
		 * itself, and else for who is at the main screen. */
		char *which = qoo_next_word(&rest);
		struct qoo_cursor *by = which[0] ? qoo_cursor_by_id(server, (uint32_t)atoi(which)) :
			server->ipc_cursor;
		struct qoo_cursor *cursor;
		wl_list_for_each(cursor, &server->cursors, link) {
			if (!by && !which[0] && !cursor->own && !cursor->guest && !cursor->who->agent &&
					qoo_cursor_admin(cursor)) {
				by = cursor;
			}
		}
		if (!by) {
			reply_error(out, "no such cursor");
			return;
		}
		qoo_running_describe(by, out);
	} else if (!strcmp(cmd, "volume") || !strcmp(cmd, "mute") || !strcmp(cmd, "media")) {
		/* volume [mic] [N | +N | -N] | volume output|input ID | mute [mic] on|off|toggle |
		 * media play-pause|play|pause|stop|next|previous: how loud the machine is, and what
		 * it plays. (Not for a lent cursor: see grant.c.) */
		const char *error = qoo_sound_command(cmd, rest);
		if (error) {
			reply_error(out, error);
			return;
		}
		qoo_sound_describe(out);
	} else if (!strcmp(cmd, "devices")) {
		fputs("{\"ok\":true,\"devices\":[", out);
		struct qoo_device *device;
		bool first = true;
		wl_list_for_each(device, &server->devices, link) {
			if (device->synthetic) {
				continue;
			}
			if (!first) fputc(',', out);
			first = false;
			fprintf(out, "{\"id\":%u,\"kind\":\"%s\",\"name\":", device->id,
				device->kind == QOO_DEVICE_KEYBOARD ? "keyboard" : "pointer");
			qoo_json_string(out, device->wlr_device->name);
			fputs(",\"called\":", out);
			qoo_json_string(out, qoo_device_called(device));
			fprintf(out, ",\"virtual\":%s", device->virtual_device ? "true" : "false");
			if (device->kind == QOO_DEVICE_KEYBOARD) {
				qoo_layouts_write(device, out);
			} else {
				qoo_mouse_write(device, out);
			}
			if (device->cursor) {
				fprintf(out, ",\"cursor\":%u}", device->cursor->id);
			} else {
				fputs(",\"cursor\":null}", out);
			}
		}
		fputs("]}", out);
	} else if (!strcmp(cmd, "device")) {
		/* device ID [KEY VALUE…]: how a mouse is from now on ("natural on speed 0.5"), or
		 * which of its layouts a keyboard is at ("layout gr", "layout next"). */
		uint32_t id = (uint32_t)strtoul(qoo_next_word(&rest), NULL, 10);
		struct qoo_device *device, *that = NULL;
		wl_list_for_each(device, &server->devices, link) {
			that = device->id == id && !device->synthetic ? device : that;
		}
		const char *wrong = !that ? "there is no such device" : !rest[0] ?
			"usage: device ID KEY VALUE [KEY VALUE…]" : that->kind == QOO_DEVICE_POINTER ?
			qoo_mouse_set(that, rest) : qoo_layout_turn(that, rest);
		if (wrong) {
			reply_error(out, wrong);
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "share")) {
		/* share new|CURSOR [LABEL]: lend a cursor (a new one, or this one)
		 * to a program, which gets the secret in the reply. */
		char *which = qoo_next_word(&rest);
		struct qoo_cursor *cursor = NULL;
		bool view = !strcmp(which, "ask-view") || !strcmp(which, "new-view");
		/* "screen=NAME" before the label keeps the share to that screen, and
		 * "apart=on|off" says whether what it starts is kept apart from what
		 * is the person's, "windows=own|all" which windows it may use (both
		 * else as chosen in Settings), and "folder=NAME" that what it starts
		 * finds that folder, from an earlier loan. */
		struct qoo_output *screen = NULL;
		enum qoo_apart apart = qoo_apart_chosen(server);
		char folder[48] = "", about = 0;
		enum qoo_level level = qoo_level_chosen(server, true);
		bool said = false, apart_said = false;
		while (*rest == ' ') rest++;
		while (strcmp(which, "asked") && (!strncmp(rest, "screen=", 7) ||
				!strncmp(rest, "apart=", 6) || !strncmp(rest, "folder=", 7) ||
				!strncmp(rest, "windows=", 8))) {
			about = rest[0];
			char *value = strchr(qoo_next_word(&rest), '=') + 1;
			if (about == 's') {
				bool home = !strncmp(value, "home:", 5) &&
					(!strcmp(which, "new") || !strcmp(which, "new-view"));
				screen = home ? qoo_place_by_name(server, value) :
					qoo_output_by_name(server, value);
				if (!screen || (home && !qoo_home_owner(screen)) || wlr_box_empty(&screen->box)) {
					reply_error(out, "no such screen, or it is off (see outputs)");
					return;
				}
			} else if (about == 'w') {
				int asked = qoo_level_lent(value);
				if (asked <= QOO_BOX && !(asked > 0 && qoo_has((enum qoo_level)asked, QOO_OPEN))) {
					reply_error(out, "windows is own, use, all, or what it may do, as in "
						"see+move+type");
					return;
				}
				level = (enum qoo_level)asked;
				said = true;
			} else if (about == 'f') {
				/* (Not for one who asks: the question does not say so.) */
				if (!qoo_folder_name(value) || !strncmp(which, "ask", 3)) {
					reply_error(out, "folder=NAME is one plain word, and for "
						"share new only");
					return;
				}
				snprintf(folder, sizeof(folder), "%s", value);
			} else if (!strcmp(value, "off")) {
				apart_said = true;
				apart = QOO_APART_OPEN;
			} else if (strcmp(value, "on")) {
				reply_error(out, "apart is on or off");
				return;
			} else {
				apart_said = true;
				apart = QOO_APART_BOX;
			}
			while (*rest == ' ') rest++;
		}
		if (!strcmp(which, "ask") || !strcmp(which, "ask-view")) {
			/* share ask LABEL: put the question to whoever is at the desk;
			 * "share asked" then says how it went, with the share and its
			 * secret once it is allowed. (ask-view: to look only.) The
			 * question lasts no longer than the connection that asked. After a
			 * no, that LABEL is "busy" for a minute. */
			unescape(rest);
			pid_t pid = ipc_pid(server);
			/* (It may be the one that somebody has just told to, on the page that
			 * says all that the question would. Then that is what it is lent, and
			 * the question has been answered; unless it asks for something else.) */
			struct qoo_terms asks = {.view = view, .level = level, .apart = apart,
				.desktop = -1}, told;
			snprintf(asks.screen, sizeof(asks.screen), "%s",
				screen ? screen->wlr_output->name : "");
			bool sent = qoo_lend_terms(server, pid, &told);
			bool answered = sent && told.desktop >= -1 &&
				view == told.view && (!said || level == told.level) &&
				(!apart_said || apart == told.apart) &&
				(!screen || !strcmp(told.screen, asks.screen));
			/* (Whoever has sent it has not had enough of it.) */
			unsigned wait = sent ? 0 : qoo_grant_ask_wait(rest);
			if (wait) {
				char why[120];
				snprintf(why, sizeof(why), "that was refused, or not answered, a moment ago: "
					"ask again in %u seconds, if at all", wait);
				reply_busy(out, why);
				return;
			}
			if (!qoo_grant_ask(server, rest, answered ? &told : &asks, pid,
					answered)) {
				reply_error(out, server->locked ? "the screen is locked" :
					qoo_grant_ask_unheard(server) ?
					"another request has its answer, and has not taken it yet" :
					"another request is already waiting for an answer");
				return;
			}
			qoo_lend_asked(server, pid);
			fputs("{\"ok\":true,\"request\":", out);
			qoo_grant_ask_write(server, out, true);
			fputc('}', out);
			return;
		} else if (!strcmp(which, "asked")) {
			fputs("{\"ok\":true,\"request\":", out);
			qoo_grant_ask_write(server, out, false);
			fputc('}', out);
			return;
		}
		if (strcmp(which, "new") && strcmp(which, "new-view")) {
			cursor = qoo_cursor_by_id(server, (uint32_t)atoi(which));
			if (!cursor) {
				reply_error(out, "usage: share new|new-view|ask|ask-view|CURSOR [screen=NAME] "
					"[windows=own|use|all] [apart=on|off] [folder=NAME] [LABEL]");
				return;
			}
			if (screen || (said && level != QOO_ALL)) {
				/* (A cursor with a mouse of its own goes where the mouse goes,
				 * and whose click it is cannot be told.) */
				reply_error(out, "only a cursor made for the share can be kept to a "
					"screen, or to its own windows");
				return;
			}
		}
		unescape(rest);
		struct qoo_grant *grant = qoo_grant_create(server, cursor, NULL, rest, view);
		if (!grant) {
			reply_error(out, "that cursor is already shared");
			return;
		}
		grant->apart = apart;
		if (grant->own_cursor) {
			qoo_person_lent(qoo_cursor_by_id(server, grant->cursor)->who, level, view);
		}
		if (folder[0]) {
			snprintf(grant->folder, sizeof(grant->folder), "%s", folder);
		}
		if (screen) {
			qoo_grant_set_fence(server, grant, screen);
		}
		fputs("{\"ok\":true,\"share\":", out);
		qoo_grant_write(server, out, grant, true);
		fputc('}', out);
	} else if (!strcmp(cmd, "shares")) {
		fputs("{\"ok\":true,\"shares\":[", out);
		struct qoo_grant *grant;
		/* The adapter checks on its loan once the service is connected.
		 * Somebody else listing shares tells us nothing about that. */
		pid_t pid = ipc_pid(server);
		bool first = true;
		wl_list_for_each(grant, &server->grants, link) {
			if (pid > 0 && pid == grant->pid) {
				grant->used = true;
			}
			if (!first) fputc(',', out);
			first = false;
			qoo_grant_write(server, out, grant, false);
		}
		fputs("]}", out);
	} else if (!strcmp(cmd, "unshare") || !strcmp(cmd, "share-pause") ||
			!strcmp(cmd, "share-screen") || !strcmp(cmd, "share-windows")) {
		struct qoo_grant *grant =
			qoo_grant_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		if (!grant) {
			reply_error(out, "no such share");
			return;
		}
		if (!strcmp(cmd, "unshare")) {
			if (!grant->used && grant->pid > 0 && grant->pid == ipc_pid(server)) {
				qoo_loan_failed(server, grant->id);
			}
			qoo_grant_revoke(server, grant);
		} else if (!strcmp(cmd, "share-screen")) {
			/* share-screen ID NAME|any: keep it to one screen, or let it go. */
			struct qoo_cursor *its = qoo_cursor_by_id(server, grant->cursor);
			if (its && its->fence && its->fence->home) {
				reply_error(out, "this share stays in its home");
				return;
			}
			char *name = qoo_next_word(&rest);
			struct qoo_output *screen = qoo_output_by_name(server, name);
			if (strcmp(name, "any") && (!screen || wlr_box_empty(&screen->box))) {
				reply_error(out, "no such screen, or it is off (see outputs)");
				return;
			}
			if (screen && !grant->own_cursor) {
				reply_error(out, "only a cursor made for the share can be kept to a screen");
				return;
			}
			qoo_grant_set_fence(server, grant, screen);
		} else if (!strcmp(cmd, "share-windows")) {
			/* share-windows ID own|all: only the ones it opens and those that
			 * are opened to it, or every one. */
			char *which = qoo_next_word(&rest);
			if ((strcmp(which, "own") && strcmp(which, "all")) || !grant->own_cursor) {
				reply_error(out, grant->own_cursor ? "usage: share-windows ID own|all" :
					"only a cursor made for the share can be kept to its own windows");
				return;
			}
			struct qoo_cursor *its = qoo_cursor_by_id(server, grant->cursor);
			if (!grant->guest && its) {
				bool all = !strcmp(which, "all");
				qoo_person_level(its->who, all ? QOO_ALL : grant->view ? QOO_SEE :
					QOO_SEE | QOO_OPEN);
			}
		} else {
			qoo_grant_set_paused(server, grant, strcmp(qoo_next_word(&rest), "off"));
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "shot")) {
		/* shot screen NAME | window ID | cursor ID  [most=N] [FILE]
		 * A picture of a screen, of a window as it shows on its screen, or
		 * of the screen a cursor is on: into FILE, or back as base64. With
		 * most=N, its longer side has no more than so many pixels. */
		char *kind = qoo_next_word(&rest), *which = qoo_next_word(&rest);
		while (*rest == ' ') rest++;
		int most = 0;
		if (!strncmp(rest, "most=", 5)) {
			const char *number = qoo_next_word(&rest) + 5;
			size_t digits = strspn(number, "0123456789");
			most = number[digits] || digits > 6 ? 0 : atoi(number);
			if (most < 16) {
				reply_error(out, "most=N wants a number, 16 to 999999");
				return;
			}
			while (*rest == ' ') rest++;
		}
		const char *path = *rest ? rest : NULL;
		struct qoo_output *output = NULL;
		struct qoo_shadow *view = NULL; // a desktop out of sight, pictured
		struct wlr_box box, *crop = NULL;
		if (!strcmp(kind, "screen")) {
			output = qoo_output_by_name(server, which);
			/* (For a program: that screen as it is for its cursor.) */
			if (output && server->ipc_cursor &&
					qoo_cursor_output(server->ipc_cursor) == output) {
				view = qoo_cursor_view(server->ipc_cursor);
			}
		} else if (!strcmp(kind, "audience")) {
			/* (What somebody else sees: a picture of its own.) */
			struct ipc_client *client = server->ipc_current;
			struct qoo_audience *audience =
				qoo_audience_by_id(server, (uint32_t)atoi(which));
			int width, height;
			client->shot = audience ? qoo_audience_shot(audience, most, path, &width,
				&height, ipc_shot_done, client) : NULL;
			if (!client->shot) {
				reply_error(out, audience ? "could not take the picture" :
					"no such audience");
				return;
			}
			if (asprintf(&client->shot_reply, "{\"audience\":%d,\"width\":%d,"
					"\"height\":%d", atoi(which), width, height) < 0) {
				client->shot_reply = NULL;
			}
			client->shot_path = path ? strdup(path) : NULL;
			client->shot_audience = path ? 0 : (uint32_t)atoi(which);
			client->asked_revision = qoo_audience_revision(audience);
			client->asked_locks = server->locks;
			return;
		} else if (!strcmp(kind, "cursor")) {
			struct qoo_cursor *cursor =
				qoo_cursor_by_id(server, (uint32_t)atoi(which));
			view = cursor ? qoo_cursor_view(cursor) : NULL;
			output = view ? view->output : cursor ? qoo_cursor_output(cursor) : NULL;
		} else if (!strcmp(kind, "window")) {
			struct qoo_toplevel *toplevel =
				qoo_toplevel_by_id(server, (uint32_t)atoi(which));
			if (toplevel && qoo_toplevel_visible(toplevel)) {
				output = toplevel->output;
				view = qoo_toplevel_view(toplevel);
				struct qoo_map map;
				qoo_toplevel_frame_box(toplevel, &box);
				qoo_toplevel_map(toplevel, &map);
				qoo_map_box(&map, &box);
				crop = &box;
				struct wlr_box seen;
				if (output && !wlr_box_intersection(&seen, &box, &output->box)) {
					reply_error(out, "that window is out of view on its infinite "
						"desktop (view CURSOR to WINDOW, or focus it, brings it in)");
					return;
				}
			}
		}
		if (!output || (output->home && !view) || (view && view->output != output)) {
			reply_error(out, "usage: shot screen NAME | window ID | cursor ID | "
				"audience ID [most=N] [FILE]  (a window must be showing)");
			return;
		}
		struct ipc_client *client = server->ipc_current;
		if (!view && server->ipc_cursor && (qoo_overview_open_on(output) ||
				((qoo_cursor_restricted(server->ipc_cursor) ||
				qoo_hides_any(server->ipc_cursor)) && qoo_panel_previews(output)))) {
			/* (All desktops are on it, the ones closed to this share too.) */
			fputs("{\"ok\":false,\"error\":\"somebody is looking through the "
				"desktops of that screen; it can be seen again when they are done\","
				"\"code\":\"away\",\"dispatched\":false}", out);
			return;
		}
		if (!view && (qoo_anim_busy(output) || output->slide)) {
			if (++client->waited <= 25) {
				client->wait = 20; // (half a second at the most)
				return;
			}
			qoo_anim_settle(server, output); // (an overview on its way out goes)
		}
		if (!qoo_shot_ready(output, view)) {
			if (++client->waited <= 25) {
				client->wait = 20;
			} else {
				reply_error(out, "that screen shows nothing new, and so there is no picture");
			}
			return;
		}
		struct wlr_box taken;
		int width, height;
		client->shot = qoo_shot(output, view, server->ipc_cursor, crop, most, path, &taken, &width, &height,
			ipc_shot_done, client);
		if (!client->shot) {
			reply_error(out, "could not take the picture");
			return;
		}
		/* A point (px, py) of the picture is at x + px / scale,
		 * y + py / scale on the desktop. The answer follows when the
		 * picture is ready; the frame it names is the one it shows. */
		char frame[96];
		qoo_frame_token_for(output, view, frame, sizeof(frame));
		size_t length;
		FILE *reply = open_memstream(&client->shot_reply, &length);
		if (reply) {
			fputs("{\"output\":", reply);
			qoo_home_location(reply, output);
			fprintf(reply, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
				"\"scale\":%g,\"frame\":\"%s\"", taken.x, taken.y, width, height,
				taken.width > 0 ? (double)width / taken.width : 1.0, frame);
			fclose(reply);
		}
		client->shot_path = path ? strdup(path) : NULL;
	} else if (!strcmp(cmd, "screenshot")) {
		screenshot(server, rest, out);
	} else if (!strcmp(cmd, "ask-share")) {
		ask_share(server, out);
	} else if (!strcmp(cmd, "people")) {
		qoo_people_write(server, out);
	} else if (!strcmp(cmd, "person")) {
		const char *why = qoo_person_command(server, rest, out);
		if (why) {
			reply_error(out, why);
		}
	} else if (!strcmp(cmd, "audiences")) {
		qoo_audience_write_all(server, out);
	} else if (!strcmp(cmd, "audience")) {
		const char *why = qoo_audience_command(server, rest, out);
		if (why) {
			reply_error(out, why);
		}
	} else if (!strcmp(cmd, "shape")) {
		/* Show a pointer image until the cursor next moves (for looking). */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		qoo_cursor_set_shape(cursor, qoo_shape_from_name(qoo_next_word(&rest)));
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "cursor-new")) {
		unescape(rest);
		struct qoo_cursor *cursor = qoo_cursor_create(server, NULL, rest, true);
		fputs("{\"ok\":true,\"cursor\":", out);
		write_cursor(out, cursor);
		fputc('}', out);
	} else if (!strcmp(cmd, "cursor-remove")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		const char *why = NULL;
		if (cursor->own) {
			qoo_audience_close(server, cursor->guest); // (their screen goes too)
		} else if (qoo_cursor_local(cursor)) {
			why = qoo_cursor_remove(cursor, NULL);
		} else {
			uint32_t seat = cursor->who->seat;
			qoo_cursor_destroy(cursor);
			qoo_person_removed(server, seat);
		}
		if (why) {
			reply_error(out, why);
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "move") || !strcmp(cmd, "move-rel")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		double x, y;
		if (!arg_number(&rest, &x, out) || !arg_number(&rest, &y, out)) return;
		if (!strcmp(cmd, "move-rel")) {
			double at_x, at_y;
			qoo_cursor_glass(cursor, &at_x, &at_y);
			x += at_x;
			y += at_y;
		}
		qoo_cursor_warp(cursor, x, y, now);
		qoo_reopen_ask(cursor);
		write_place(out, cursor);
	} else if (!strcmp(cmd, "button")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *which = qoo_next_word(&rest);
		char *action = qoo_next_word(&rest);
		uint32_t button = !strcmp(which, "right") ? BTN_RIGHT :
			!strcmp(which, "middle") ? BTN_MIDDLE : BTN_LEFT;
		if (strcmp(action, "up") && barred_here(cursor, button, !strcmp(action, "down"), out)) {
			return;
		}
		if (!strcmp(action, "down") || !action[0] || !strcmp(action, "click")) {
			qoo_cursor_button(cursor, now, button, WL_POINTER_BUTTON_STATE_PRESSED);
			qoo_cursor_frame(cursor);
		}
		if (!strcmp(action, "up") || !action[0] || !strcmp(action, "click")) {
			qoo_cursor_button(cursor, now, button, WL_POINTER_BUTTON_STATE_RELEASED);
			qoo_cursor_frame(cursor);
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "click") || !strcmp(cmd, "drag") ||
			!strcmp(cmd, "scroll-at")) {
		/* Go somewhere and act there, as one step that nothing can come
		 * between:
		 *   click CURSOR X Y [left|right|middle [COUNT]]
		 *   drag CURSOR X Y TO_X TO_Y [left|right|middle]
		 *   scroll-at CURSOR X Y DOWN [RIGHT] */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		/* (All of it is read before any of it is done.) */
		double x, y, to_x = 0, to_y = 0, amounts[2] = {0};
		if (!arg_number(&rest, &x, out) || !arg_number(&rest, &y, out)) return;
		if (!strcmp(cmd, "drag") && (!arg_number(&rest, &to_x, out) ||
				!arg_number(&rest, &to_y, out))) return;
		if (!strcmp(cmd, "scroll-at") && (!arg_optional(&rest, &amounts[0], out) ||
				!arg_optional(&rest, &amounts[1], out))) return;
		char *which = strcmp(cmd, "scroll-at") ? qoo_next_word(&rest) : NULL;
		uint32_t button = !which ? 0 : !strcmp(which, "right") ? BTN_RIGHT :
			!strcmp(which, "middle") ? BTN_MIDDLE : BTN_LEFT;
		bool drag = !strcmp(cmd, "drag");
		if (barred(cursor, x, y, button, drag, out)) return;
		if (drag) { // (it may end on another screen, but not in a bar that is another)
			struct qoo_hit end;
			qoo_cursor_hit_there(cursor, to_x, to_y, &end);
			if (end.part == QOO_HIT_PANEL && barred(cursor, to_x, to_y, button, true, out)) {
				return;
			}
		}
		struct qoo_hit meant, there, still;
		qoo_cursor_hit_there(cursor, x, y, &meant);
		qoo_cursor_warp(cursor, x, y, now);
		qoo_cursor_hit_there(cursor, x, y, &there);
		if (server->ipc_frame && !same_there(&meant, &there)) {
			/* (The bar comes out from the edge when a pointer gets there.) */
			reply_stale(out, "frame", "something came out there as the pointer arrived, "
				"and nothing was pressed; look again", true);
			return;
		}
		if (!strcmp(cmd, "scroll-at")) {
			for (int axis = 0; axis < 2; axis++) {
				if (amounts[axis] != 0) {
					qoo_cursor_axis(cursor, now, axis == 0 ?
						WL_POINTER_AXIS_VERTICAL_SCROLL :
						WL_POINTER_AXIS_HORIZONTAL_SCROLL, amounts[axis] * 15,
						(int32_t)(amounts[axis] * 120), WL_POINTER_AXIS_SOURCE_WHEEL,
						WL_POINTER_AXIS_RELATIVE_DIRECTION_IDENTICAL);
				}
			}
			qoo_cursor_frame(cursor);
		} else {
			int count = !drag ? atoi(qoo_next_word(&rest)) : 1;
			count = count < 1 ? 1 : count > 3 ? 3 : count;
			struct ipc_client *client = server->ipc_current;
			if (drag) {
				/* Press now; ipc_drag_step does the rest and answers. */
				qoo_cursor_button(cursor, now, button,
					WL_POINTER_BUTTON_STATE_PRESSED);
				qoo_cursor_frame(cursor);
				client->drag_cursor = cursor->id;
				client->drag_button = button;
				client->drag_x = x;
				client->drag_y = y;
				client->drag_to_x = to_x;
				client->drag_to_y = to_y;
				client->drag_step = 0;
				client->drag_timer =
					wl_event_loop_add_timer(server->loop, ipc_drag_step, client);
				wl_event_source_timer_update(client->drag_timer, DRAG_STEP_MS);
				return;
			}
			int pressed = 0;
			for (; pressed < count; pressed++, now += 12) {
				if (pressed > 0) { // (the first may have put away what was there)
					qoo_cursor_hit_there(cursor, x, y, &still);
					if (!same_there(&there, &still)) break;
				}
				qoo_cursor_button(cursor, now, button,
					WL_POINTER_BUTTON_STATE_PRESSED);
				qoo_cursor_frame(cursor);
				qoo_cursor_button(cursor, now + 9, button,
					WL_POINTER_BUTTON_STATE_RELEASED);
				qoo_cursor_frame(cursor);
			}
			if (pressed < count) {
				qoo_cursor_glass(cursor, &x, &y);
				fprintf(out, "{\"ok\":true,\"x\":%d,\"y\":%d,\"pressed\":%d}", (int)x, (int)y, pressed);
				return;
			}
		}
		write_place(out, cursor);
	} else if (!strcmp(cmd, "scroll")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		/* scroll CURSOR DOWN [RIGHT]: wheel clicks, negative for up / left */
		double amount, across;
		if (!arg_optional(&rest, &amount, out) || !arg_optional(&rest, &across, out)) return;
		if (barred_here(cursor, 0, false, out)) return;
		if (amount != 0 || across == 0) {
			qoo_cursor_axis(cursor, now, WL_POINTER_AXIS_VERTICAL_SCROLL,
				amount * 15, (int32_t)(amount * 120), WL_POINTER_AXIS_SOURCE_WHEEL,
				WL_POINTER_AXIS_RELATIVE_DIRECTION_IDENTICAL);
		}
		if (across != 0) {
			qoo_cursor_axis(cursor, now, WL_POINTER_AXIS_HORIZONTAL_SCROLL,
				across * 15, (int32_t)(across * 120), WL_POINTER_AXIS_SOURCE_WHEEL,
				WL_POINTER_AXIS_RELATIVE_DIRECTION_IDENTICAL);
		}
		qoo_cursor_frame(cursor);
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "key")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *combo = qoo_next_word(&rest);
		char *action = qoo_next_word(&rest);
		int mode = !strcmp(action, "down") ? 1 : !strcmp(action, "up") ? 2 : 0;
		bool unheard;
		if (qoo_synth_combo(cursor, combo, mode, &unheard)) {
			if (unheard) {
				reply_busy(out, MENU_OPEN);
				return;
			}
			fputs("{\"ok\":true}", out);
		} else {
			reply_error(out, "unknown key");
		}
	} else if (!strcmp(cmd, "clip")) {
		/* clip CURSOR: the text on its clipboard. clip CURSOR set TEXT, after as
		 * many of clip CURSOR more TEXT as it takes: put it there. For a picture,
		 * png-more BASE64 for each piece, then png-set BYTES for the whole.
		 * formats lists the choices. png-read, then png-next while more. */
		uint32_t theirs;
		struct qoo_cursor *cursor = arg_typist(server, &rest, &theirs, out);
		struct ipc_client *client = server->ipc_current;
		if (!cursor) return;
		if (server->locked || !client) {
			reply_error(out, "not while the screen is locked");
			return;
		}
		struct qoo_grant *loan = qoo_grant_by_id(server, client->grant);
		if (client->grant && (!qoo_clip_allowed(cursor, loan) || cursor != server->ipc_cursor)) {
			reply_refused(out, "denied", "only the agent's own clipboard");
			return;
		}
		char *what = qoo_next_word(&rest);
		struct ipc_picture *p = &client->picture;
		if (!strcmp(what, "png-next")) {
			if (!p->bytes || p->serial != cursor->serial || p->audience != theirs ||
					!picture_current(client)) {
				reply_error(out, NO_PNG);
			} else {
				picture_piece(client, out);
			}
			return;
		}
		bool formats = !strcmp(what, "formats");
		if (formats || !strcmp(what, "png-read")) {
			picture_drop(p);
			struct qoo_cursor *owner = qoo_clip_owner(cursor);
			if (loan && (owner != cursor || !qoo_clip_readable(cursor, loan))) {
				reply_error(out, NO_PNG);
				return;
			}
			struct qoo_grant *grant = theirs ? qoo_grant_for_cursor(server, cursor->id) : loan;
			*p = (struct ipc_picture){.cursor = cursor->id, .serial = cursor->serial,
				.owner = owner->serial, .generation = owner->clip_generation,
				.locks = server->locks, .audience = theirs, .grant = grant ? grant->id : 0,
				.revision = grant ? grant->revision : 0};
			if (theirs) {
				p->audience_revision = qoo_audience_revision(qoo_audience_by_id(server, theirs));
			}
			if (formats) {
				struct wlr_data_source *clip = owner->clip;
				fprintf(out, "{\"ok\":true,\"png\":%s,\"text\":%s}",
					clip && qoo_clip_type(clip, "image/png") ? "true" : "false",
					clip && qoo_clip_type(clip, "text/plain") ? "true" : "false");
				p->answer = true;
				return;
			}
			if (!picture_room(client)) {
				reply_busy(out, "too many pictures being read");
				return;
			}
			p->timer = wl_event_loop_add_timer(server->loop, picture_drop, p);
			const char *why = "could not wait for the picture";
			if (p->timer) {
				client->clip = qoo_clip_read_picture(cursor, ipc_picture_done, client, &why);
			}
			if (!client->clip) {
				picture_drop(p);
				reply_error(out, why);
			}
			return;
		}
		if (!what[0]) {
			if (loan && !qoo_clip_readable(cursor, loan)) {
				reply_error(out, NO_CLIP);
				return;
			}
			client->clip_generation = cursor->clip_generation;
			client->clip_theirs = theirs;
			const char *why = NULL;
			client->clip = qoo_clip_read(cursor, ipc_clip_done, client, &why);
			if (!client->clip) {
				reply_error(out, why);
			}
			return;
		}
		bool png = !strcmp(what, "png-more") || !strcmp(what, "png-set");
		bool set = !strcmp(what, "set") || !strcmp(what, "png-set");
		if (!png && !set && strcmp(what, "more")) {
			reply_error(out, "usage: clip CURSOR [formats | png-read | png-next | "
				"set|more TEXT | png-more BASE64 | png-set BYTES]");
			return;
		}
		if (loan && (client->draft_lost || (client->clip_data &&
				(client->draft_revision != loan->revision || client->draft_locks != server->locks ||
				client->clip_serial != cursor->serial)))) {
			draft_drop(client);
			client->draft_lost = false;
			reply_stale(out, "share", png ? "the share changed. Send the picture again" :
				"the share changed. Send the text again", false);
			return;
		}
		if (client->clip_data && client->draft_png != png) {
			draft_drop(client);
			reply_error(out, "send either text or a picture at one time");
			return;
		}
		if (client->draft_png && (client->clip_serial != cursor->serial ||
				client->draft_locks != server->locks || client->draft_audience != theirs ||
				(theirs && !qoo_audience_current(server, theirs, client->draft_revision)))) {
			draft_drop(client);
			reply_error(out, "the screen or cursor changed. Send the picture again");
			return;
		}
		if (client->clip_serial != cursor->serial) {
			draft_drop(client);
			client->clip_serial = cursor->serial;
		}
		client->draft_png = png;
		client->draft_locks = server->locks;
		client->draft_audience = theirs;
		if (loan) client->draft_revision = loan->revision;
		if (png && theirs) {
			client->draft_revision = qoo_audience_revision(qoo_audience_by_id(server, theirs));
		}
		const char *error = NULL;
		if (png && set) {
			if (!png_complete(client->clip_data, client->clip_size, rest)) {
				error = "incomplete or invalid PNG picture (maximum 4096 by 4096)";
			}
		} else if (png) {
			size_t n;
			error = png_piece(rest, &n) ? draft_append(client, rest, n) : "invalid base64 picture data";
		} else {
			unescape(rest);
			error = draft_append(client, rest, strlen(rest));
		}
		if (!error && set) {
			bool ok = png ? qoo_clip_set_picture(cursor, client->clip_data, client->clip_size) :
				qoo_clip_set(cursor, client->clip_data);
			if (!ok) {
				error = "out of memory";
			} else if (loan) {
				if (cursor->clip) {
					cursor->clip_grant = loan->id;
				}
				qoo_clip_record(server, loan, false);
			}
		}
		if (set || error) {
			draft_drop(client);
		}
		if (error) {
			reply_error(out, error);
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "clip-link")) {
		/* What this connection is from now on: see cliplink.c. Everybody's copies go
		 * through there, so it is for nobody who has a share. */
		struct ipc_client *client = server->ipc_current;
		const char *why = !client || client->grant ? "not for a shared cursor" :
			qoo_cliplink_refuses(server);
		if (why) {
			reply_error(out, why);
			return;
		}
		client->handed = true;
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "typing")) {
		/* What would it be typed in, and how far down their picture is that? */
		uint32_t theirs;
		struct qoo_cursor *cursor = arg_typist(server, &rest, &theirs, out);
		if (!cursor) return;
		qoo_typing_write(cursor, out);
	} else if (!strcmp(cmd, "type")) {
		uint32_t theirs;
		bool looks = !strncmp(rest, "viewer=", 7);
		struct qoo_cursor *cursor = arg_typist(server, &rest, &theirs, out);
		if (!cursor) return;
		struct qoo_cursor *in = qoo_visit_typing(cursor); // (whose window it is)
		unescape(rest);
		if ((theirs || looks) && !server->locked && !in->launcher &&
				!qoo_cursor_typing_target(in, NULL)) { // (locked, it is the password)
			reply_error(out, "they are in no window to type in");
			return;
		} else if (server->ipc_cursor && !cursor->launcher &&
				!qoo_cursor_typing_target(cursor, NULL)) {
			reply_denied(out, "this cursor is in no window, and its keys go nowhere: "
				"focus one it may use, or open one");
			return;
		} else if (qoo_cursor_unheard(in)) {
			reply_busy(out, MENU_OPEN);
			return;
		}
		bool ok = true, aside;
		size_t typed = qoo_synth_type(cursor, rest, TYPE_STRETCH, &ok, &aside);
		struct ipc_client *client = server->ipc_current;
		if (rest[typed] && aside) {
			char reply[240];
			typing_cut(reply, sizeof(reply), KEYS_OLD, characters(rest, typed));
			fputs(reply, out);
			return;
		} else if (rest[typed] && (client->type_text = strdup(rest + typed))) {
			/* ipc_type_step does the rest, and answers. */
			client->type_cursor = cursor->id;
			client->type_serial = cursor->serial;
			client->type_theirs = theirs;
			client->type_locked = server->locked;
			client->type_in = in->serial;
			client->type_gen = in->focus_gen;
			client->typed = characters(rest, typed);
			client->type_at = 0;
			client->type_ok = ok;
			client->type_timer =
				wl_event_loop_add_timer(server->loop, ipc_type_step, client);
			wl_event_source_timer_update(client->type_timer, TYPE_STEP_MS);
			return;
		}
		if (ok) {
			fputs("{\"ok\":true}", out);
		} else {
			reply_error(out, UNTYPABLE);
		}
	} else if (!strcmp(cmd, "focus")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *word = qoo_next_word(&rest);
		struct qoo_toplevel *toplevel = NULL;
		if (strcmp(word, "none")) {
			toplevel = qoo_toplevel_by_id(server, (uint32_t)atoi(word));
			if (!toplevel) {
				reply_error(out, "no such window");
				return;
			}
		}
		qoo_cursor_set_focus(cursor, toplevel);
		if (toplevel && cursor->focus != toplevel && qoo_cursor_roams(cursor)) {
			/* (On a desktop it may not go to, or put away on another screen.) */
			reply_denied(out, "that window is out of this cursor's reach");
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "spawn")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		unescape(rest);
		const char *trouble = qoo_may_open(cursor) ? qoo_apart_trouble(server, cursor) :
			"they may look here, and not open anything";
		if (trouble) {
			reply_denied(out, trouble);
			return;
		}
		pid_t pid = qoo_spawn(server, cursor, rest);
		fprintf(out, "{\"ok\":%s,\"pid\":%d}", pid > 0 ? "true" : "false", (int)pid);
	} else if (!strcmp(cmd, "ask-window") || !strcmp(cmd, "window-answer")) {
		/* ask-window ID [see|use|all [REASON]]: an agent would like to do more with a
		 * window than it may, and the person at the desk is asked. The answer to that
		 * is a name for the question. window-answer NAME: what was said? It is heard
		 * once, and waited for. */
		struct ipc_client *client = server->ipc_current;
		struct qoo_cursor *cursor = server->ipc_cursor;
		struct qoo_grant *grant = cursor && client ?
			qoo_grant_by_id(server, client->grant) : NULL;
		if (!grant) {
			reply_denied(out, "only an agent with its own cursor may ask for a window");
			return;
		}
		char *name = qoo_next_word(&rest);
		if (!strcmp(cmd, "window-answer")) {
			struct qoo_window_request *r = qoo_window_result(server, grant, name);
			if (!r || *rest) {
				reply_stale(out, "request", "no such request any more", false);
			} else if (r->toast) {
				client->wait = LAUNCHED_MS;
			} else {
				fprintf(out, "{\"ok\":true,\"request\":\"%s\",\"state\":\"%s\"}",
					r->name, r->allowed ? "allowed" : "refused");
				r->collected = true;
			}
			return;
		}
		unsigned long id = strtoul(name, NULL, 10);
		struct qoo_toplevel *w = id && id <= UINT32_MAX &&
			strspn(name, "0123456789") == strlen(name) ?
			qoo_toplevel_by_id(server, (uint32_t)id) : NULL;
		enum qoo_level from = w && w->mapped ? qoo_level_told(cursor, w) : QOO_NOTHING;
		if (from < QOO_BOX) {
			reply_denied(out, "there is no such window");
			return;
		}
		char *word = qoo_next_word(&rest);
		int asked = word[0] ? qoo_level_by_name(word) : QOO_USE | QOO_OPEN;
		if (asked < QOO_SEE) {
			reply_error(out, "usage: ask-window ID [see|use|all [REASON]]");
			return;
		}
		enum qoo_level to = from | (enum qoo_level)asked;
		while (*rest == ' ') rest++;
		if (to == from || to & ~cursor->who->most || (grant->view && to > QOO_SEE)) {
			reply_denied(out, to == from ? "you may do that already" :
				"that is more than this share can have");
			return;
		}
		if (strlen(rest) > 120) {
			reply_error(out, "the reason is too long: 120 bytes at most");
			return;
		}
		const char *why = NULL;
		const char *request = qoo_window_ask(server, grant, w, to, rest, &why);
		if (!request) {
			reply_busy(out, why);
		} else {
			fprintf(out, "{\"ok\":true,\"request\":\"%s\",\"state\":\"pending\"}", request);
		}
	} else if (!strcmp(cmd, "launched")) {
		/* launched CURSOR LAUNCH: which window came of what a share has started?
		 * It is asked once, and answered when that is known, or is not going to be. */
		struct ipc_client *client = server->ipc_current;
		struct qoo_grant *grant = server->ipc_cursor && client ?
			qoo_grant_by_id(server, client->grant) : NULL;
		if (!arg_cursor(server, &rest, out)) return;
		char *name = qoo_next_word(&rest);
		uint32_t window = 0;
		switch (grant ? qoo_launched_look(server, grant, name, &window) :
				QOO_LAUNCH_UNKNOWN) {
		case QOO_LAUNCH_UNKNOWN:
			reply_stale(out, "launch", "nothing is known by that name, or not any more", false);
			break;
		case QOO_LAUNCH_WAITING:
			client->wait = LAUNCHED_MS;
			break;
		case QOO_LAUNCH_MATCHED:
			fprintf(out, "{\"ok\":true,\"launch\":\"%s\",\"state\":\"matched\","
				"\"window\":%u}", name, window);
			break;
		case QOO_LAUNCH_UNCONFIRMED:
			fprintf(out, "{\"ok\":true,\"launch\":\"%s\",\"state\":\"unconfirmed\"}", name);
			break;
		}
	} else if (!strcmp(cmd, "attach")) {
		struct qoo_device *device =
			qoo_device_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		if (!device || device->synthetic || device->guest) {
			reply_error(out, "no such device");
			return;
		}
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		if (qoo_grant_dedicated(server, cursor)) {
			reply_error(out, "that cursor is lent to a program and takes no devices");
			return;
		}
		qoo_device_assign(device, cursor);
		qoo_devices_settle(server);
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "close")) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		if (!toplevel) {
			reply_error(out, "no such window");
			return;
		}
		if (toplevel->widget) {
			qoo_widget_chosen(toplevel, server->ipc_cursor, "remove");
		} else {
			qoo_toplevel_close(toplevel, NULL); // (nobody there to answer a question)
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "place")) {
		/* place WINDOW X Y: with its corner there, by the numbers that windows gives. */
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		double x, y;
		if (!toplevel || !toplevel->mapped || !toplevel->output) {
			reply_error(out, "no such window");
			return;
		} else if (!qoo_number(qoo_next_word(&rest), &x) || !qoo_number(qoo_next_word(&rest), &y)) {
			reply_error(out, "usage: place WINDOW X Y");
			return;
		} else if (toplevel->fullscreen) {
			reply_error(out, "that window is full screen");
			return;
		}
		/* (Out of sight it could be anywhere; and one that is lent a cursor could not carry
		 * it off its screen either.) */
		if ((server->ipc_cursor || qoo_toplevel_view(toplevel)) &&
				!wlr_box_contains_point(&toplevel->output->box, x, y)) {
			reply_error(out, "that place is not on its screen");
			return;
		}
		struct wlr_box box;
		struct qoo_map map;
		qoo_toplevel_set_tile(toplevel, QOO_TILE_NONE);
		qoo_toplevel_frame_box(toplevel, &box);
		qoo_toplevel_map(toplevel, &map);
		wlr_scene_node_set_position(&toplevel->tree->node, (int)round((x - map.x) / map.zoom),
			(int)round((y - map.y) / map.zoom));
		qoo_toplevel_update_visibility(toplevel);
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "widget")) {
		/* widget WINDOW on [KEPT] | off: lay a window on the desktop (where it was, by
		 * what `windows` said of it then), or have it be one again.
		 * widget WINDOW choose WHAT: as from its menu.
		 * widget WINDOW above on|off: above the windows, while something is decided. */
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		char *what = qoo_next_word(&rest);
		if (!toplevel || !toplevel->mapped) {
			reply_error(out, "no such window");
			return;
		} else if (!strcmp(what, "on") || !strcmp(what, "off")) {
			if (toplevel->hands) {
				reply_error(out, "that is for it to say");
				return;
			}
			unescape(rest);
			qoo_widget_set(toplevel, !strcmp(what, "on"), rest);
		} else if (!strcmp(what, "choose") && toplevel->widget && rest[0]) {
			qoo_widget_chosen(toplevel, NULL, qoo_next_word(&rest));
		} else if (!strcmp(what, "above") && (!strcmp(rest, "on") || !strcmp(rest, "off"))) {
			if (!qoo_widget_above(toplevel, !strcmp(rest, "on"))) {
				reply_error(out, "that is no widget of the program that runs them");
				return;
			}
		} else {
			reply_error(out, "usage: widget WINDOW on|off, above on|off, or choose WHAT");
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "widgets")) {
		/* widgets CURSOR: those that one can find, and where they are; and what the desktops
		 * are called that one may know.
		 * widgets CURSOR visit|bring WINDOW: they go to it, or it comes to them. */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *what = qoo_next_word(&rest);
		qoo_widgets_find(server, cursor, what, (uint32_t)atoi(qoo_next_word(&rest)), out);
	} else if (!strcmp(cmd, "widget-acted")) {
		/* widget-acted PID CURSOR: has that one just pressed something in a window of the
		 * widget that is this process? (0: was it chosen from its menu by `widget`?) Each
		 * press is answered for once. And may they do everything with it? */
		int pid = atoi(qoo_next_word(&rest));
		uint32_t person = (uint32_t)strtoul(qoo_next_word(&rest), NULL, 10);
		bool all, acted = qoo_widget_acted(server, pid, person, &all);
		fprintf(out, "{\"ok\":true,\"acted\":%s,\"all\":%s}", acted ? "true" : "false",
			all ? "true" : "false");
	} else if (!strcmp(cmd, "widget-door")) {
		/* widget-door [KEPT]: where the program that runs the widgets has them come in,
		 * and a ticket for one of which this is known (see `restore` in the protocol).
		 * `home`: that leads to a desktop of somebody's own, and home=THAT is what to keep
		 * of it. If KEPT names one that there is not, there is no ticket. */
		const char *door = qoo_widget_door();
		char home[17];
		if (!door) {
			reply_error(out, "there is no door for widgets");
			return;
		}
		unescape(rest);
		if (!qoo_widget_home(server, rest, home)) {
			reply_error(out, "there is no such desktop");
			return;
		}
		fputs("{\"ok\":true,\"path\":", out);
		qoo_json_string(out, door);
		if (home[0]) {
			fprintf(out, ",\"home\":\"%s\"", home);
		}
		const char *ticket = rest[0] ? qoo_widget_ticket(rest) : NULL;
		if (ticket) {
			fprintf(out, ",\"ticket\":\"%s\"", ticket);
		}
		fputc('}', out);
	} else if (!strcmp(cmd, "widget-way")) {
		/* widget-way CURSOR: where an agent that was lent this cursor finds the program that
		 * runs the widgets (which is started, if it does not run), and whether it may add one
		 * where it is now. That program takes its secret, and asks here who it is. */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		const char *path = qoo_widgets_there(server) ? qoo_widgets_path() : NULL;
		if (!cursor) return;
		if (!path) {
			reply_error(out, "there are no widgets here");
			return;
		}
		bool runs = false;
		struct ipc_client *client;
		wl_list_for_each(client, &server->ipc_clients, link) {
			runs = runs || client->widget_final;
		}
		if (!runs) {
			qoo_widgets_run(server);
		}
		struct qoo_output *at = NULL;
		int on = qoo_cursor_desktop(cursor, &at);
		// (version: of what can be asked there)
		fputs("{\"ok\":true,\"version\":1,\"path\":", out);
		qoo_json_string(out, path);
		fprintf(out, ",\"adds\":%s", at && qoo_may_open(cursor) ? "true" : "false");
		if (at && at->home) {
			struct qoo_person *owner = qoo_home_owner(at);
			fprintf(out, ",\"place\":{\"home\":\"person:%u\"}", owner ? owner->id : 0);
		} else if (at) {
			fputs(",\"place\":{\"output\":", out);
			qoo_json_string(out, at->wlr_output->name);
			fprintf(out, ",\"desktop\":%d}", qoo_ordinary_number(at, on) + 1);
		}
		fputc('}', out);
	} else if (!strcmp(cmd, "doing")) {
		/* doing CURSOR working|waiting|idle [TEXT]: what the agent that was lent this cursor
		 * says of itself. (waiting: for a person.) doing CURSOR: nothing any more. */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		struct qoo_grant *grant = qoo_grant_for_cursor(server, cursor->id);
		char *doing = qoo_next_word(&rest);
		unescape(rest);
		if (!grant || grant->guest) {
			reply_error(out, "that cursor is not lent to an agent");
		} else if (!qoo_grant_says(server, grant, doing, rest)) {
			reply_error(out, "usage: doing CURSOR [working|waiting|idle [TEXT]]");
		} else {
			fputs("{\"ok\":true}", out);
		}
	} else if (!strcmp(cmd, "widget-page")) {
		/* widget-page [KEPT]: the next window of a browser that has the mark this answers
		 * with in QOO_WIDGET_PAGE is a page, and goes where that says, before anybody sees
		 * it. (Without KEPT none is awaited any more.) Of KEPT, page=NAME is what `windows`
		 * will call it, for whoever runs the widgets to find it again.
		 * widget-page came: which one was it? 0: none yet. */
		unescape(rest);
		if (!strcmp(rest, "came")) {
			fprintf(out, "{\"ok\":true,\"window\":%u}", qoo_widget_page_window());
			return;
		}
		char home[17];
		bool there = qoo_widget_home(server, rest, home);
		const char *mark = qoo_widget_page(there ? rest : NULL);
		if (!there || !mark) {
			reply_error(out, there ? "that cannot be done now" : "there is no such desktop");
			return;
		}
		fprintf(out, "{\"ok\":true,\"mark\":\"%s\"", mark);
		if (home[0]) {
			fprintf(out, ",\"home\":\"%s\"", home);
		}
		fputc('}', out);
	} else if (!strcmp(cmd, "window-open")) {
		/* window-open WINDOW all|CURSOR on|off: may every agent, or the one
		 * with that cursor, use this window? */
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		struct qoo_person *who;
		bool on;
		if (!toplevel || !toplevel->mapped) {
			reply_error(out, "no such window");
		} else if (arg_agent(server, &rest, &who, &on, out)) {
			enum qoo_level level;
			bool done = !say_on(&toplevel->access, who, on, &level) ||
				qoo_window_say(toplevel, who ? who->id : 0, level);
			struct qoo_person *each_who;
			while (!who && !on && (each_who = still_open(server, &toplevel->access))) {
				qoo_window_say(toplevel, each_who->id, QOO_UNSAID);
			}
			if (done) {
				/* Who can use it now, for whatever reason. */
				fputs("{\"ok\":true,\"usable_by\":[", out);
				struct qoo_grant *each;
				bool first = true;
				wl_list_for_each(each, &server->grants, link) {
					if (each->own_cursor && !each->view && qoo_may_use(
							qoo_cursor_by_id(server, each->cursor), toplevel)) {
						fprintf(out, "%s%u", first ? "" : ",", each->cursor);
						first = false;
					}
				}
				fputs("]}", out);
			} else {
				reply_error(out, "it is open to as many as can be already");
			}
		}
	} else if (!strcmp(cmd, "tips")) {
		qoo_panel_tips(server, out);
	} else if (!strcmp(cmd, "desktop-add") || !strcmp(cmd, "desktop-remove") ||
			!strcmp(cmd, "desktop-name") || !strcmp(cmd, "desktop-color") ||
			!strcmp(cmd, "desktop-open") || !strcmp(cmd, "desktop-use") ||
			!strcmp(cmd, "desktop-infinite")) {
		/* desktop-add OUTPUT [AFTER] [name]; desktop-remove OUTPUT N;
		 * desktop-name OUTPUT N [name]; desktop-color OUTPUT N [#rrggbb|next];
		 * desktop-open OUTPUT N CURSOR on|off (off: that cursor is kept
		 * off it); desktop-use OUTPUT N all|CURSOR on|off (every agent, or
		 * that one, may use the windows on it); desktop-infinite OUTPUT N|all on|off|toggle */
		struct qoo_output *output = qoo_place_by_name(server, qoo_next_word(&rest));
		if (!output) {
			reply_error(out, "no such output");
			return;
		}
		if (!strcmp(cmd, "desktop-add")) {
			int after = output->ndesktops;
			if (rest[0] >= '0' && rest[0] <= '9') {
				after = atoi(qoo_next_word(&rest));
			}
			unescape(rest);
			int made = qoo_desktop_insert(output, after, rest, 0);
			if (made < 0) {
				reply_error(out, "that screen has as many desktops as it can");
				return;
			}
			fprintf(out, "{\"ok\":true,\"desktop\":%d}", made + 1);
			return;
		}
		if (!strcmp(cmd, "desktop-infinite")) {
			char *number = qoo_next_word(&rest), *how = qoo_next_word(&rest);
			bool all = !strcmp(number, "all"), toggle = !strcmp(how, "toggle");
			if (!toggle && strcmp(how, "on") && strcmp(how, "off")) {
				reply_error(out, "usage: desktop-infinite OUTPUT N|all on|off|toggle");
				return;
			}
			int first = all ? 0 : atoi(number) - 1;
			int last = all ? output->ndesktops - 1 : first;
			if (first < 0 || last >= output->ndesktops) {
				reply_error(out, "no such desktop");
				return;
			}
			for (int d = first; d <= last; d++) {
				if (!qoo_plane_set(output, d, toggle ? !qoo_plane_on(output, d) :
						!strcmp(how, "on")) && !all) {
					reply_error(out, "that desktop belongs to a full-screen window");
					return;
				}
			}
			qoo_desktop_describe(server, out);
			return;
		}
		int which = atoi(qoo_next_word(&rest)) - 1;
		if (which < 0 || which >= output->ndesktops) {
			reply_error(out, "no such desktop");
			return;
		}
		if (!strcmp(cmd, "desktop-name")) {
			unescape(rest);
			qoo_desktop_set_name(output, which, rest);
		} else if (!strcmp(cmd, "desktop-color")) {
			char *color = qoo_next_word(&rest);
			unsigned rgb = 0;
			if (!strcmp(color, "next")) {
				qoo_desktop_next_color(output, which);
			} else if (!color[0] || !strcmp(color, "none")) {
				qoo_desktop_set_color(output, which, 0);
			} else if (strlen(color) == 7 && sscanf(color, "#%6x", &rgb) == 1) {
				qoo_desktop_set_color(output, which, rgb);
			} else {
				reply_error(out, "usage: desktop-color OUTPUT N [#rrggbb|next|none]");
				return;
			}
		} else if (!strcmp(cmd, "desktop-open")) {
			struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
			if (!cursor) return;
			char *open = qoo_next_word(&rest);
			if (strcmp(open, "on") && strcmp(open, "off")) {
				reply_error(out, "usage: desktop-open OUTPUT N CURSOR on|off");
				return;
			}
			if (!qoo_desktop_set_open(output, which, cursor, !strcmp(open, "on"))) {
				int left = 0;
				for (int d = 0; d < output->ndesktops; d++) {
					left += qoo_desktop_open_to(output, d, cursor);
				}
				reply_error(out, cursor->who->admin ?
					"an admin may be on every desktop" : left <= 1 ?
					"a cursor keeps at least one desktop of a screen" :
					"too many cursors are kept off that desktop already");
				return;
			}
		} else if (!strcmp(cmd, "desktop-use")) {
			struct qoo_person *who, *each;
			bool on;
			enum qoo_level level;
			if (!arg_agent(server, &rest, &who, &on, out)) return;
			struct qoo_access *access = &output->desktop_access[which];
			bool done = !output->desktop_owner[which] && (!say_on(access, who, on, &level) ||
				!qoo_desktop_change(output, which, who, level));
			while (done && !who && !on && (each = still_open(server, access))) {
				qoo_desktop_change(output, which, each, QOO_UNSAID);
			}
			if (!done) {
				reply_error(out, output->desktop_owner[which] ? "that one is a "
					"full-screen window's: open the window (window-open), or the "
					"desktop it came from" : "it is open to as many as can be already");
				return;
			}
		} else if (output->desktop_owner[which] ||
				!qoo_desktop_remove(output, which)) {
			reply_error(out, output->desktop_owner[which] ?
				"that desktop belongs to a full-screen window" :
				"a screen keeps one desktop");
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "set")) {
		/* set KEY [VALUE]: change a setting now and keep it (no value:
		 * forget it). settings: what has been set this way. */
		char *key = qoo_next_word(&rest);
		if (!key[0] || strchr(key, '=')) {
			reply_error(out, "usage: set KEY [VALUE]");
			return;
		}
		if (!strcmp(key, "mac_handoff")) {
			/* (No setting that is kept. It lets somebody change what is in front on another
			 * computer: handoff.c.) */
			if (rest[0] && strcmp(rest, "off")) {
				reply_error(out, "that is switched on in Settings, by whoever is at that Mac");
				return;
			}
			qoo_handoff_switch_off(server);
			fputs("{\"ok\":true}", out);
			return;
		}
		if (rest[0] && !qoo_setting_known(key)) {
			reply_error(out, "there is no setting of that name");
			return;
		}
		unescape(rest);
		const char *screen = qoo_screen_setting(key);
		struct qoo_output *output = screen ? qoo_output_by_name(server, screen) : NULL;
		const char *refused = output && rest[0] ? qoo_output_configure(output, rest) :
			rest[0] ? qoo_layouts_refused(key, rest) : NULL;
		if (refused) {
			reply_error(out, refused);
			return;
		}
		qoo_setting_set(server, key, rest[0] ? rest : NULL);
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "settings")) {
		qoo_settings_describe(server, out);
	} else if (!strcmp(cmd, "autostart")) {
		/* What starts with qoo. (One is switched off with "set autostart.ID off".) */
		qoo_autostart_write(server, out);
	} else if (!strcmp(cmd, "cursor-name") || !strcmp(cmd, "cursor-color")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		if (!strcmp(cmd, "cursor-name")) {
			unescape(rest);
			if (!qoo_cursor_set_name(cursor, rest)) {
				reply_error(out, "somebody else is called that");
				return;
			}
		} else {
			unsigned r, g, b;
			if (sscanf(rest, "#%2x%2x%2x", &r, &g, &b) != 3) {
				reply_error(out, "usage: cursor-color CURSOR #rrggbb");
				return;
			}
			const float rgb[3] = {r / 255.0f, g / 255.0f, b / 255.0f};
			qoo_cursor_set_color(cursor, rgb);
		}
		fputs("{\"ok\":true,\"cursor\":", out);
		write_cursor(out, cursor);
		fputc('}', out);
	} else if (!strcmp(cmd, "address")) {
		/* address [URL [signin] | none | failed [WHY]]: where this can be joined with a
		 * browser (to be shown to whoever wants to invite somebody), for as long as qoo
		 * runs; or why it cannot be yet, or for now: an address that there is stays, and
		 * counts again once that is over (failed, and no WHY). */
		char *url = qoo_next_word(&rest);
		bool failed = !strcmp(url, "failed");
		size_t plain = 0;
		while (url[plain] > ' ' && url[plain] < 0x7f) {
			plain++;
		}
		if (failed) {
			qoo_text_line(server->address_why, sizeof(server->address_why), rest);
		} else if (url[0] && strcmp(url, "none") && ((strncmp(url, "http://", 7) && strncmp(url, "https://", 8)) ||
				url[plain] || plain >= sizeof(server->address))) {
			reply_error(out, "usage: address [URL [signin] | none | failed [WHY]] (http:// or https://)");
			return;
		} else if (url[0]) {
			snprintf(server->address, sizeof(server->address), "%s", strcmp(url, "none") ? url : "");
			server->address_why[0] = '\0';
			server->address_signs = !strcmp(qoo_next_word(&rest), "signin");
			snprintf(server->address_macs, sizeof(server->address_macs), "%s",
				server->address_signs ? qoo_next_word(&rest) : "");
		}
		fputs("{\"ok\":true,\"address\":", out);
		qoo_json_string(out, server->address);
		fprintf(out, ",\"signin\":%s", server->address_signs ? "true" : "false");
		const char *why = qoo_joining_trouble(server);
		if (why) {
			fputs(",\"why\":", out);
			qoo_json_string(out, why);
		}
		fputc('}', out);
	} else if (!strcmp(cmd, "sheet")) {
		/* sheet CURSOR settings [PAGE] | qooers [PAGE | PERSON] | mine [PAGE | WINDOW] | running |
		 * sound | notifications | desktop OUTPUT N |
		 * window ID | qooer ID | person ID | panel OUTPUT | close: what a right click or the
		 * launcher would open for that cursor. */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *what = qoo_next_word(&rest);
		if (!strcmp(what, "settings")) {
			char *page = qoo_next_word(&rest);
			qoo_settings_open(cursor, page[0] ? page : NULL);
		} else if (!strcmp(what, "qooers")) {
			char *page = qoo_next_word(&rest);
			qoo_qooers_open(cursor, page, (uint32_t)strtoul(page, NULL, 10));
		} else if (!strcmp(what, "mine")) {
			char *page = qoo_next_word(&rest);
			qoo_mine_open(cursor, page, (uint32_t)strtoul(page, NULL, 10));
		} else if (!strcmp(what, "running") || !strcmp(what, "notifications") ||
				!strcmp(what, "sound")) {
			double x, y;
			qoo_cursor_glass(cursor, &x, &y);
			if (what[0] == 's') {
				qoo_menu_sound(cursor, (int)x, (int)y);
			} else if (what[0] == 'r') {
				qoo_menu_running(cursor, (int)x, (int)y);
			} else {
				qoo_menu_notices(cursor, (int)x, (int)y);
			}
		} else if (!strcmp(what, "desktop") || !strcmp(what, "panel")) {
			struct qoo_output *output = qoo_output_by_name(server, qoo_next_word(&rest));
			if (!output) {
				reply_error(out, "no such output");
				return;
			}
			if (!strcmp(what, "panel")) {
				qoo_menu_panel(cursor, output);
			} else {
				qoo_menu_desktop(cursor, output, atoi(qoo_next_word(&rest)) - 1);
			}
		} else if (!strcmp(what, "window")) {
			struct qoo_toplevel *toplevel =
				qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
			if (!toplevel || !toplevel->mapped) {
				reply_error(out, "no such window");
				return;
			}
			qoo_menu_window(cursor, toplevel);
		} else if (!strcmp(what, "qooer")) {
			struct qoo_cursor *about =
				qoo_cursor_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
			if (!about) {
				reply_error(out, "no such cursor");
				return;
			}
			qoo_menu_qooer(cursor, about->who);
		} else if (!strcmp(what, "person")) {
			struct qoo_person *about =
				qoo_person_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
			if (!about) {
				reply_error(out, "there is nobody with that number (see people)");
				return;
			}
			qoo_menu_qooer(cursor, about);
		} else {
			qoo_launcher_close(cursor);
		}
		fprintf(out, "{\"ok\":true,\"open\":%s}", cursor->launcher ? "true" : "false");
	} else if (!strcmp(cmd, "pin")) {
		/* pin WINDOW top|desktops [on|off]: keep it above other windows, or
		 * on every desktop of its screen (no word: the other way round). */
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		char *what = qoo_next_word(&rest), *how = qoo_next_word(&rest);
		bool top = !strcmp(what, "top");
		if (!toplevel || !toplevel->mapped || (!top && strcmp(what, "desktops"))) {
			reply_error(out, toplevel ? "usage: pin WINDOW top|desktops [on|off]" :
				"no such window");
			return;
		}
		bool now = top ? toplevel->on_top : toplevel->sticky;
		bool want = !strcmp(how, "on") ? true : !strcmp(how, "off") ? false : !now;
		if (top) {
			qoo_toplevel_set_on_top(toplevel, want);
		} else {
			qoo_toplevel_set_sticky(toplevel, want);
		}
		fprintf(out, "{\"ok\":true,\"on_top\":%s,\"every_desktop\":%s}",
			toplevel->on_top ? "true" : "false", toplevel->sticky ? "true" : "false");
	} else if (!strcmp(cmd, "fullscreen")) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		if (!toplevel) {
			reply_error(out, "no such window");
			return;
		}
		char *how = qoo_next_word(&rest);
		qoo_toplevel_set_fullscreen(toplevel, !strcmp(how, "on") ? true :
			!strcmp(how, "off") ? false : !toplevel->fullscreen,
			server->ipc_cursor && qoo_cursor_roams(server->ipc_cursor));
		fprintf(out, "{\"ok\":true,\"fullscreen\":%s}",
			toplevel->fullscreen ? "true" : "false");
	} else if (!strcmp(cmd, "minimize") || !strcmp(cmd, "tile")) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		if (!toplevel) {
			reply_error(out, "no such window");
			return;
		}
		if (!strcmp(cmd, "minimize")) {
			if (*qoo_next_word(&rest)) {
				reply_error(out, "minimize WINDOW (focus CURSOR WINDOW brings it back)");
				return;
			}
			qoo_toplevel_set_minimized(toplevel, true);
		} else {
			qoo_toplevel_set_tile(toplevel, qoo_tile_by_name(qoo_next_word(&rest)));
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "launcher")) {
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *action = qoo_next_word(&rest);
		if (!strcmp(action, "open")) {
			qoo_launcher_open(cursor);
		} else if (!strcmp(action, "close")) {
			qoo_launcher_close(cursor);
		} else if (!strcmp(action, "toggle")) {
			qoo_launcher_toggle(cursor);
		}
		fputs("{\"ok\":true,\"launcher\":", out);
		if (cursor->launcher) {
			qoo_launcher_describe(cursor, out);
		} else {
			fputs("null", out);
		}
		fputc('}', out);
	} else if (!strcmp(cmd, "panel")) {
		struct qoo_cursor *own = server->ipc_cursor ? NULL :
			qoo_cursor_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		qoo_panel_describe(server, own && own->own ? own : NULL, out);
	} else if (!strcmp(cmd, "lock")) {
		if (!qoo_lock(server)) {
			reply_error(out, "no way to check a password here "
				"(set QOO_LOCK_PASSWORD, or run as a user PAM knows)");
			return;
		}
		qoo_lock_describe(server, out);
	} else if (!strcmp(cmd, "locked")) {
		qoo_lock_describe(server, out);
	} else if (!strcmp(cmd, "notify")) {
		/* notify CURSOR|0|window:ID|self[:APP] SUMMARY[\nBODY] (window: for those who
		 * may find it; self: what a program says of itself, or of its window APP) */
		char *word = qoo_next_word(&rest);
		struct qoo_cursor *cursor = NULL;
		struct qoo_toplevel *window = NULL;
		struct ucred from = {0};
		if (!strcmp(word, "self") || !strncmp(word, "self:", 5)) {
			struct ipc_client *client = server->ipc_current;
			socklen_t size = sizeof(from);
			if (!client || getsockopt(client->fd, SOL_SOCKET, SO_PEERCRED, &from,
					&size) != 0 || from.pid <= 0) {
				reply_error(out, "it is not known which program that is");
				return;
			}
		} else if (!strncmp(word, "window:", 7)) {
			window = qoo_toplevel_by_id(server, (uint32_t)atoi(word + 7));
			if (!window || !window->mapped) {
				reply_error(out, "no such window");
				return;
			}
		} else if (strcmp(word, "0")) {
			cursor = qoo_cursor_by_id(server, (uint32_t)atoi(word));
			if (!cursor) {
				reply_error(out, "no such cursor");
				return;
			}
		}
		unescape(rest);
		char *body = strchr(rest, '\n');
		if (body) {
			*body++ = '\0';
		}
		uint32_t id = from.pid > 0 ? qoo_notify_self(server, from.pid,
				word[4] ? word + 5 : NULL, rest, body) :
			window ? qoo_notify_from(window, rest, body) :
			qoo_notify_tell(server, cursor, rest, body);
		fprintf(out, "{\"ok\":true,\"id\":%u}", id);
	} else if (!strcmp(cmd, "notify-bus")) {
		/* notify-bus /path/to/a/bus/socket: be the notification service
		 * there too (a container of apps has a session bus of its own). */
		unescape(rest);
		const char *error = qoo_notify_add_bus(server, rest);
		if (error) {
			reply_error(out, error);
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "notifications")) {
		qoo_notify_describe(server, out);
	} else if (!strcmp(cmd, "dismiss")) {
		qoo_notify_dismiss(server, (uint32_t)atoi(qoo_next_word(&rest)));
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "layers")) {
		qoo_layer_describe(server, out);
	} else if (!strcmp(cmd, "outputs")) {
		qoo_output_describe(server, out);
	} else if (!strcmp(cmd, "output")) {
		/* output NAME mode 1920x1080@60 scale 2 pos 0 0 transform 90 on|off */
		struct qoo_output *output = qoo_output_by_name(server, qoo_next_word(&rest));
		if (!output) {
			reply_error(out, "no such screen (see outputs)");
			return;
		}
		const char *error = qoo_output_configure(output, rest);
		if (error) {
			reply_error(out, error);
			return;
		}
		qoo_output_describe(server, out);
	} else if (!strcmp(cmd, "output-add")) {
		/* output-add [WIDTHxHEIGHT [NAME]]: a virtual screen, to view
		 * remotely */
		int width = 1920, height = 1080;
		char *size = qoo_next_word(&rest);
		if (*size && sscanf(size, "%dx%d", &width, &height) != 2) {
			reply_error(out, "output-add wants WIDTHxHEIGHT");
			return;
		}
		struct qoo_output *added = NULL;
		const char *name = qoo_next_word(&rest);
		const char *error = qoo_output_add_virtual(server, width, height,
			*name ? name : NULL, &added);
		if (error) {
			reply_error(out, error);
			return;
		}
		fprintf(out, "{\"ok\":true,\"name\":\"%s\"}", added->wlr_output->name);
	} else if (!strcmp(cmd, "output-remove")) {
		struct qoo_output *output = qoo_output_by_name(server, qoo_next_word(&rest));
		if (!output) {
			reply_error(out, "no such screen (see outputs)");
			return;
		}
		const char *error = qoo_output_remove_virtual(output);
		if (error) {
			reply_error(out, error);
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "home-backdrop")) {
		struct qoo_output *home = qoo_place_by_name(server, qoo_next_word(&rest));
		if (!qoo_home_backdrop(home, qoo_next_word(&rest))) {
			reply_error(out, "usage: home-backdrop home:PERSON [STYLE]");
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "homes")) {
		struct qoo_cursor *by = server->ipc_cursor;
		if (*rest) {
			by = arg_cursor(server, &rest, out);
			if (!by) return;
		}
		qoo_homes_describe(server, by, out);
	} else if (!strcmp(cmd, "desktops")) {
		qoo_desktop_describe(server, out);
	} else if (!strcmp(cmd, "overview")) {
		/* overview [CURSOR on|off|toggle]: all the desktops of the screen that
		 * cursor is at; and how things stand with it */
		while (*rest == ' ') rest++;
		if (*rest) {
			struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
			if (!cursor) return;
			char *how = qoo_next_word(&rest);
			struct qoo_output *output = qoo_cursor_output(cursor);
			if (qoo_cursor_roams(cursor) || !output) {
				reply_error(out, "that is for people's own cursors");
				return;
			} else if (!strcmp(how, "on")) {
				qoo_overview_open(cursor);
			} else if (!strcmp(how, "off")) {
				qoo_overview_close(output);
			} else if (!strcmp(how, "toggle")) {
				qoo_overview_toggle(cursor);
			} else {
				reply_error(out, "usage: overview [CURSOR on|off|toggle]");
				return;
			}
		}
		qoo_overview_describe(server, out);
	} else if (!strcmp(cmd, "swipe")) {
		/* swipe CURSOR begin [FINGERS] | by DX DY | end | cancel: what fingers
		 * on a touchpad do, for trying it without one */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *what = qoo_next_word(&rest);
		double dx, dy;
		if (!strcmp(what, "begin")) {
			if (!arg_optional(&rest, &dx, out)) return;
			qoo_swipe_begin(cursor, dx >= 1 && dx <= 10 ? (uint32_t)dx : 3);
		} else if (!strcmp(what, "by")) {
			if (!arg_number(&rest, &dx, out) || !arg_number(&rest, &dy, out)) return;
			qoo_swipe_update(cursor, dx, dy);
		} else if (!strcmp(what, "end") || !strcmp(what, "cancel")) {
			qoo_swipe_end(cursor, what[0] == 'c');
		} else {
			reply_error(out, "usage: swipe CURSOR begin [FINGERS] | by DX DY | end | cancel");
			return;
		}
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "view")) {
		/* view CURSOR [pan DX DY | zoom in|out|N [X Y] | fit | reset |
		 * to WINDOW]: of the infinite desktop that cursor is on; and how it
		 * stands. (near [WINDOW] | back: on a screen of their own, any.) */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		const char *why = qoo_plane_command(cursor, rest);
		if (why) {
			reply_error(out, why);
			return;
		}
		qoo_plane_describe(cursor, out);
	} else if (!strcmp(cmd, "pinch")) {
		/* pinch CURSOR begin | by SCALE [DX DY] | end: two fingers on a
		 * touchpad (SCALE: how far apart they are, 1 being where they began) */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		char *what = qoo_next_word(&rest);
		double scale = 1, dx = 0, dy = 0;
		if (!strcmp(what, "by") && (!arg_number(&rest, &scale, out) ||
				!arg_optional(&rest, &dx, out) || !arg_optional(&rest, &dy, out))) {
			return;
		} else if (strcmp(what, "by") && strcmp(what, "begin") && strcmp(what, "end")) {
			reply_error(out, "usage: pinch CURSOR begin | by SCALE [DX DY] | end");
			return;
		}
		qoo_plane_pinch(cursor, what[0] == 'e' ? 'e' : what[1] == 'e' ? 'b' : 'u',
			scale, dx, dy);
		fputs("{\"ok\":true}", out);
	} else if (!strcmp(cmd, "desktop")) {
		/* desktop CURSOR N|next|prev [take], home [PERSON], or
		 * screen NAME N to visit a particular monitor from one's own screen. */
		struct qoo_cursor *cursor = arg_cursor(server, &rest, out);
		if (!cursor) return;
		struct qoo_output *output = qoo_cursor_output(cursor);
		if (!output) {
			reply_error(out, "that cursor is not on any screen");
			return;
		}
		char *which = qoo_next_word(&rest);
		if (!strcmp(which, "home")) {
			char *person = qoo_next_word(&rest);
			struct qoo_person *who = *person ? qoo_person_by_id(server,
				(uint32_t)strtoul(person, NULL, 10)) : cursor->who;
			bool ok = !strncmp(person, "archive:", 8) ?
				qoo_home_archive_visit(cursor, (uint32_t)strtoul(person + 8, NULL, 10)) :
				qoo_home_visit(cursor, who);
			if (!ok) {
				reply_denied(out, "That home is not available on this screen.");
				return;
			}
			qoo_homes_describe(server, cursor, out);
			return;
		}
		if (!strcmp(which, "screen") && cursor->own) {
			output = qoo_output_by_name(server, qoo_next_word(&rest));
			if (!output || wlr_box_empty(&output->box)) {
				reply_error(out, "no such screen, or it is off (see outputs)");
				return;
			}
			which = qoo_next_word(&rest);
		}
		/* (From the one showing; for a program's cursor, from the one it is on.) */
		int on = qoo_cursor_roams(cursor) ? qoo_cursor_desktop(cursor, NULL) :
			qoo_output_front(output);
		int target = !strcmp(which, "next") ? on + 1 :
			!strcmp(which, "prev") ? on - 1 : atoi(which) - 1;
		if (target < 0 || target >= output->ndesktops) {
			reply_error(out, "no such desktop");
			return;
		}
		if (!qoo_desktop_open_to(output, target, cursor)) {
			reply_denied(out, "that desktop is not open to this cursor");
			return;
		}
		bool take = !strcmp(qoo_next_word(&rest), "take");
		if (take && cursor->focus && !qoo_may(cursor, cursor->focus, QOO_MOVE)) {
			reply_denied(out, "the window that this cursor is in is not for it to move");
			return;
		}
		qoo_desktop_go(output, target, cursor, take);
		qoo_desktop_describe(server, out);
	} else if (!strcmp(cmd, "send")) {
		/* send WINDOW desktop N | send WINDOW screen NAME */
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		if (!toplevel || !toplevel->mapped) {
			reply_error(out, "no such window");
			return;
		}
		char *where = qoo_next_word(&rest), *which = qoo_next_word(&rest);
		if (!strcmp(where, "desktop")) {
			int target = atoi(which) - 1;
			if (target < 0 || !toplevel->output ||
					target >= toplevel->output->ndesktops) {
				reply_error(out, "no such desktop");
				return;
			}
			qoo_toplevel_send_to_desktop(toplevel, target);
		} else if (!strcmp(where, "screen")) {
			struct qoo_output *output = qoo_place_by_name(server, which);
			if (!output || wlr_box_empty(&output->box)) {
				reply_error(out, "no such screen, or it is off (see outputs)");
				return;
			}
			qoo_toplevel_send_to_output(toplevel, output);
		} else {
			reply_error(out, "send WINDOW desktop N, or send WINDOW screen NAME");
			return;
		}
		fputs("{\"ok\":true,\"window\":", out);
		write_window(out, toplevel);
		fputc('}', out);
	} else if (!strcmp(cmd, "quit")) {
		char *what = qoo_next_word(&rest);
		bool restart = !strcmp(what, "restart");
		if (restart) what = qoo_next_word(&rest);
		bool status = !restart && !strcmp(what, "status");
		bool now = !strcmp(what, "now");
		if (server->ipc_cursor) {
			reply_error(out, "not allowed");
			return;
		}
		if ((*what && !now && !status) || *qoo_next_word(&rest)) {
			reply_error(out, "quit [restart] [now] or quit status");
			return;
		}
		const char *why = status ? NULL : qoo_exit_begin(server, NULL,
			restart ? QOO_EXIT_RESTART : QOO_EXIT_QUIT, now);
		if (why) reply_error(out, why);
		else qoo_exit_status(server, out);
	} else {
		reply_error(out, "unknown command");
	}
}

/* Something is being done for it that takes time, or it has not read the
 * last answer: what it asks next waits its turn. */
static bool ipc_client_busy(struct ipc_client *client) {
	return client->drag_timer || client->shot || client->type_timer || client->clip ||
		client->again || client->after_reply || client->unsent || client->widget_final;
}

/* What to listen for on its connection, as things are. */
static void ipc_client_listen(struct ipc_client *client) {
	wl_event_source_fd_update(client->source,
		(ipc_client_busy(client) ? 0 : WL_EVENT_READABLE) |
		(client->unsent ? WL_EVENT_WRITABLE : 0));
}

static void ipc_type_end(struct ipc_client *client) {
	if (client->type_timer) {
		wl_event_source_remove(client->type_timer);
		client->type_timer = NULL;
	}
	free(client->type_text);
	client->type_text = NULL;
}

static void ipc_after_end(struct ipc_client *client) {
	qoo_after_free(client->after);
	client->after = NULL;
	free(client->after_reply);
	client->after_reply = NULL;
}

static void ipc_client_close(struct ipc_client *client) {
	qoo_grant_ask_gone(client->server, client);
	if (client->server->ipc_current == client) {
		client->server->ipc_current = NULL;
	}
	if (client->shot) {
		qoo_shot_forget(client->shot);
		client->shot = NULL;
	}
	qoo_picked_drop(client->picked);
	free(client->shot_reply);
	free(client->shot_path);
	free(client->unsent);
	if (client->unsent_timer) {
		wl_event_source_remove(client->unsent_timer);
	}
	ipc_type_end(client);
	if (client->clip) {
		qoo_clip_read_end(client->clip);
	}
	picture_drop(&client->picture);
	draft_drop(client);
	free(client->again);
	if (client->again_timer) {
		wl_event_source_remove(client->again_timer);
	}
	ipc_after_end(client);
	if (client->after_timer) {
		wl_event_source_remove(client->after_timer);
	}
	/* A lent cursor whose program has gone must not be left mid-drag, or
	 * with a key held. */
	struct qoo_grant *grant = client->grant ?
		qoo_grant_by_id(client->server, client->grant) : NULL;
	struct qoo_cursor *lent = grant ?
		qoo_cursor_by_id(client->server, grant->cursor) : NULL;
	if (lent) {
		qoo_cursor_drop_buttons(lent);
		qoo_synth_release(lent);
	}
	if (client->drag_timer) {
		struct qoo_cursor *dragging =
			qoo_cursor_by_id(client->server, client->drag_cursor);
		wl_event_source_remove(client->drag_timer);
		client->drag_timer = NULL;
		if (dragging) {
			qoo_cursor_release_buttons(dragging);
		}
	}
	if (grant && client->bound) {
		/* A bound adapter may also leave just by closing. A loan ended
		 * by somebody here is already gone when that happens. */
		if (!grant->used) {
			qoo_loan_failed(client->server, grant->id);
		}
		qoo_grant_revoke(client->server, grant); // it asked for that: "bind"
	}
	qoo_audience_left(client->server, client);
	wl_event_source_remove(client->source);
	close(client->fd);
	wl_list_remove(&client->link);
	free(client);
}

/* Send as much as it will take now. (An error is left to be found out: the
 * connection is reported as hung up next.) */
static size_t ipc_write(struct ipc_client *client, const char *data, size_t size) {
	size_t sent = 0;
	while (sent < size) {
		ssize_t n = send(client->fd, data + sent, size - sent,
			MSG_NOSIGNAL | MSG_DONTWAIT);
		if (n < 0 && errno == EINTR) {
			continue;
		} else if (n < 0 && errno != EAGAIN) {
			return size; // (nobody there to read it)
		} else if (n <= 0) {
			break;
		}
		sent += (size_t)n;
	}
	return sent;
}

static int ipc_unsent_long(void *data) {
	wlr_log(WLR_INFO, "a program on the control socket does not read its answer");
	ipc_client_close(data);
	return 0;
}

/* Answer a program. One that does not read is not waited for: the rest is
 * kept until it does, or for a while. (There is one answer at a time to
 * keep.) */
static void ipc_send(struct ipc_client *client, const char *reply, size_t size) {
	size_t sent = client->unsent ? 0 : ipc_write(client, reply, size);
	if (sent == size) {
		return;
	}
	size_t left = client->unsent_len - client->unsent_at;
	char *keep = malloc(left + size - sent);
	if (!keep) {
		return;
	}
	if (left > 0) {
		memcpy(keep, client->unsent + client->unsent_at, left);
	}
	memcpy(keep + left, reply + sent, size - sent);
	free(client->unsent);
	client->unsent = keep;
	client->unsent_len = left + size - sent;
	client->unsent_at = 0;
	if (!client->unsent_timer) {
		client->unsent_timer = wl_event_loop_add_timer(client->server->loop,
			ipc_unsent_long, client);
	}
	wl_event_source_timer_update(client->unsent_timer, UNSENT_MS);
}

static void ipc_run_line(struct ipc_client *client, char *line);
static bool ipc_client_run(struct ipc_client *client);
static const char *ipc_stopped(struct ipc_client *client, struct qoo_cursor *cursor);
static void ipc_after_say(struct ipc_client *client, const char *answer,
	struct qoo_grant *grant, struct qoo_cursor *cursor);

/* It has done something, and that is a while ago: is anything different? */
static int ipc_after_look(void *data) {
	struct ipc_client *client = data;
	struct qoo_server *server = client->server;
	struct qoo_grant *grant = qoo_grant_by_id(server, client->grant);
	struct qoo_cursor *cursor = grant ? qoo_cursor_by_id(server, grant->cursor) : NULL;
	bool known = !ipc_stopped(client, cursor); // (what it may see is what it was)
	int wait = known ? qoo_after_look(client->after, cursor) : 0;
	if (wait > 0) {
		wl_event_source_timer_update(client->after_timer, wait);
		return 0;
	}
	ipc_after_say(client, client->after_reply, grant, known ? cursor : NULL);
	ipc_client_run(client);
	return 0;
}

/* That answer, and what is different (NULL: that is not for it to know, or there was no
 * memory for that). */
static void ipc_after_say(struct ipc_client *client, const char *answer,
		struct qoo_grant *grant, struct qoo_cursor *cursor) {
	struct qoo_server *server = client->server;
	char *reply = NULL;
	size_t size = 0;
	FILE *out = open_memstream(&reply, &size);
	if (!out) {
		ipc_send(client, answer, strlen(answer));
		ipc_after_end(client);
		return;
	}
	fwrite(answer, 1, strcspn(answer, "\n") - 1, out);
	fputs(",\"after\":", out);
	if (cursor && client->after) {
		server->token_rev = grant->revision;
		qoo_after_write(client->after, cursor, out);
		server->token_rev = 0;
	} else {
		fputs("{\"state\":\"unknown\"}", out);
	}
	fputs("}\n", out);
	fclose(out);
	ipc_after_end(client);
	ipc_send(client, reply, size);
	free(reply);
}

/* That is its answer, now or, if it was done and there is more to be said, soon. */
static void ipc_reply(struct ipc_client *client, const char *reply, size_t size) {
	struct qoo_grant *grant = client->after_asked ?
		qoo_grant_by_id(client->server, client->grant) : NULL;
	struct qoo_cursor *cursor = grant ?
		qoo_cursor_by_id(client->server, grant->cursor) : NULL;
	static const char done[] = "{\"ok\":true";
	client->after_asked = false;
	if (!cursor || strncmp(reply, done, sizeof(done) - 1) || ipc_stopped(client, cursor)) {
		ipc_after_end(client);
		ipc_send(client, reply, size);
		return;
	}
	int wait = client->after ? qoo_after_done(client->after, cursor) : 0;
	if (wait > 0) {
		client->after_reply = strdup(reply);
		if (!client->after_timer) {
			client->after_timer = wl_event_loop_add_timer(client->server->loop,
				ipc_after_look, client);
		}
		if (client->after_reply && client->after_timer &&
				!wl_event_source_timer_update(client->after_timer, wait)) {
			return;
		}
		cursor = NULL; // (there is no waiting for it)
	}
	ipc_after_say(client, reply, grant, cursor);
}

/* "after MS COMMAND", for what does something: takes the first two words off, and
 * says how long that is. -1: it is not that; -2: it is, and no good. */
static int after_ms(char **line) {
	static const char *const doing[] = {"click", "button", "drag", "scroll", "scroll-at",
		"key", "type", "focus", "spawn", "close", "minimize", "fullscreen", "tile",
		"place", "send", NULL};
	if (strncmp(*line, "after ", 6)) {
		return -1;
	}
	char *end;
	long ms = strtol(*line + 6, &end, 10);
	if (end == *line + 6 || *end != ' ' || ms < 0 || ms > 2000) {
		return -2;
	}
	*line = end + 1;
	size_t len = strcspn(*line, " ");
	for (int i = 0; doing[i]; i++) {
		if (strlen(doing[i]) == len && !strncmp(*line, doing[i], len)) {
			return (int)ms;
		}
	}
	return -2;
}

/* Is that done with the pointer, or with keys? */
static bool is_input(const char *line) {
	static const char *const with[] = {"click", "button", "drag", "scroll", "scroll-at",
		"key", "type", NULL};
	size_t len = strcspn(line, " ");
	for (int i = 0; with[i]; i++) {
		if (strlen(with[i]) == len && !strncmp(line, with[i], len)) {
			return true;
		}
	}
	return false;
}

static int ipc_again(void *data) {
	struct ipc_client *client = data;
	char *line = client->again;
	client->again = NULL;
	if (line) {
		ipc_run_line(client, line);
		free(line);
		ipc_client_run(client);
	}
	return 0;
}

static void ipc_run_line(struct ipc_client *client, char *line) {
	qoo_cursors_catch_up(client->server);
	client->server->ipc_current = client;
	client->asked = false;
	client->clip_answer = false;
	client->picture.answer = false;
	client->shot_audience = 0;
	char *whole = strdup(line); // (it is taken apart below)
	char *reply = NULL;
	size_t size = 0;
	FILE *out = open_memstream(&reply, &size);
	struct qoo_server *server = client->server;
	if (!strncmp(line, "as ", 3)) {
		/* as SECRET: from here on this connection is a shared cursor's, and
		 * can do only what that share allows. There is no way back. */
		struct qoo_grant *grant = qoo_grant_by_token(server, line + 3);
		if (grant) {
			draft_drop(client); // (nothing started under an earlier authority)
			client->draft_lost = false;
			client->grant = grant->id;
			server->ask.collected |= server->ask.grant == grant->id;
			fputs("{\"ok\":true,\"share\":", out);
			qoo_grant_write(server, out, grant, false);
			fputc('}', out);
		} else {
			if (!client->grant) {
				client->grant = UINT32_MAX; // (a wrong secret earns nothing)
			}
			reply_error(out, "no such share");
		}
	} else if (client->grant) {
		/* "guard frame=F focus=K <command>": do it only if the screen is
		 * still arranged as in the picture that gave F, and this cursor's
		 * keys still go where they went when K was given. */
		const char *frame = NULL, *focus = NULL;
		if (!strncmp(line, "guard ", 6)) {
			line += 6;
			for (;;) {
				while (*line == ' ') line++;
				const char **which = !strncmp(line, "frame=", 6) ? &frame :
					!strncmp(line, "focus=", 6) ? &focus : NULL;
				if (!which) break;
				*which = line + 6;
				while (*line && *line != ' ') line++;
				if (*line) *line++ = '\0';
			}
		}
		int after = after_ms(&line);
		if (frame || focus) {
			/* (First what is to be done yet: a bar that is to be drawn, a menu that
			 * goes with its window. What is said to be as it was is as it is then.) */
			qoo_panel_flush(server);
		}
		const char *code = "denied", *about = NULL;
		const char *why = after == -2 ? "after MS COMMAND, with up to 2000 ms, and a command "
			"that does something (click, key, type, ...)" :
			qoo_grant_check(server, client->grant, line, &code);
		struct qoo_grant *grant = qoo_grant_by_id(server, client->grant);
		/* The tokens it is given, and the ones it gives back, carry the
		 * share's revision: a pause puts everything it saw out of date. */
		server->token_rev = grant ? grant->revision : 0;
		struct qoo_cursor *cursor =
			grant ? qoo_cursor_by_id(server, grant->cursor) : NULL;
		server->ipc_fence = cursor ? cursor->fence : NULL;
		server->ipc_cursor = cursor;
		/* It is on a desktop that is not showing and is not kept going out
		 * of sight (a person's own cursor that was shared, whose person is
		 * elsewhere; or one that could not be kept going): it can ask how
		 * things stand, and no more, until it shows again. */
		if (!why && cursor && (!qoo_cursor_live(cursor) || qoo_overview_at(cursor))) {
			size_t len = strcspn(line, " ");
			static const char *const still[] = {"me", "bind", "windows",
				"desktops", "outputs", "panel", "running", "desktop", "doing", "widget-way", NULL};
			bool allowed = false;
			for (int i = 0; still[i]; i++) {
				allowed = allowed || (strlen(still[i]) == len &&
					!strncmp(line, still[i], len));
			}
			if (!allowed) {
				code = "away";
				why = "this cursor's desktop is not the one showing; it carries on when it is";
			}
		}
		char token[96] = "";
		if (!why && cursor) {
			qoo_focus_token(cursor, token, sizeof(token));
			server->ipc_bar_old = server->ipc_menu_old = false;
			server->ipc_frame = NULL;
			if (frame && !qoo_frame_current(server, frame)) {
				code = "stale_ref";
				about = "frame";
				why = "the screen is not arranged as it was in that picture; look again";
			} else if (focus && strcmp(focus, token)) {
				code = "stale_ref";
				about = "focus";
				why = "this cursor's keys no longer go where they did; look again";
			}
		}
		if (!why && cursor && strcmp(line, "bind")) {
			grant->used = true;
		}
		client->asked = !why && cursor && !grant->paused && !server->locked;
		client->asked_revision = server->token_rev;
		client->asked_locks = server->locks;
		if (about) {
			reply_stale(out, about, why, false);
		} else if (why || !cursor) {
			fputs("{\"ok\":false,\"error\":", out);
			qoo_json_string(out, why ? why : "this share has ended");
			/* (Refused before anything was done: nothing moved, nothing
			 * was pressed.) */
			fprintf(out, ",\"code\":\"%s\",\"dispatched\":false}", why ? code : "ended");
		} else if (!strcmp(line, "bind")) {
			/* From now on this share lasts only as long as this connection:
			 * a program that crashes does not leave its cursor behind. */
			client->bound = true;
			fputs("{\"ok\":true,\"bound\":true}", out);
		} else if (!strcmp(line, "me")) {
			/* Who am I: with the token for where my keys go now. */
			fputs("{\"ok\":true,\"cursor\":", out);
			write_cursor(out, cursor);
			fputs(",\"screen\":", out);
			qoo_home_location(out, cursor->fence);
			fprintf(out, ",\"focus_ref\":\"%s\",\"keys_to\":\"%s\",\"launcher\":%s,"
				"\"epoch\":\"%08x\",\"paused\":%s,\"locked\":%s,\"revision\":%u,\"bound\":%s}", token,
				qoo_cursor_keys_to(cursor), cursor->launcher ? "true" : "false", qoo_epoch(server),
				grant->paused ? "true" : "false", server->locked ? "true" : "false",
				grant->revision, client->bound ? "true" : "false");
		} else {
			uint32_t before = server->launches;
			client->after_asked = after >= 0;
			client->after = after >= 0 ? qoo_after_begin(cursor, after,
				is_input(line)) : NULL;
			handle_command(server, line, out);
			if (server->launches != before && !ipc_client_busy(client)) {
				fseek(out, -1, SEEK_CUR); // (the bracket at its end)
				qoo_launched_write(server, grant, before, out);
				fputc('}', out);
			}
		}
		server->token_rev = 0;
		server->ipc_fence = NULL;
		server->ipc_cursor = NULL;
		server->ipc_frame = NULL;
		server->ipc_bar_old = server->ipc_menu_old = false;
	} else if (!strcmp(line, "widget-door final")) {
		client->widget_final = true; // (answered once, on the way out)
	} else {
		/* Someone at the desk speaking for a cursor: it comes over to the
		 * desktop that is showing, as it would for its own mouse. */
		char word[16] = "";
		unsigned id = 0;
		static const char *const acting[] = {"move", "move-rel", "button",
			"scroll", "key", "type", "focus", "spawn", "launcher", "click", "screenshot",
			"drag", "scroll-at", "sheet", "overview", "swipe", "view", "pinch",
			NULL};
		if (sscanf(line, "%15s %u", word, &id) == 2) {
			struct qoo_cursor *cursor = qoo_cursor_by_id(server, id);
			for (int i = 0; cursor && acting[i]; i++) {
				if (!strcmp(word, acting[i])) {
					qoo_cursor_arrive(cursor);
				}
			}
		}
		handle_command(server, line, out);
	}
	fputc('\n', out);
	fclose(out);
	/* Any other command or a refused continuation abandons the rest. */
	if (client->picture.bytes && !client->picture.answer) picture_drop(&client->picture);
	if (client->wait && whole) {
		client->again = whole;
		whole = NULL;
		if (!client->again_timer) {
			client->again_timer =
				wl_event_loop_add_timer(server->loop, ipc_again, client);
		}
		wl_event_source_timer_update(client->again_timer, client->wait);
	} else {
		client->waited = 0;
	}
	client->wait = 0;
	free(whole);
	if (!ipc_client_busy(client)) { // (what takes time answers when it is done)
		ipc_reply(client, reply, size);
	}
	free(reply);
}

/* Run the whole lines that have arrived, up to one that takes time. False
 * if that was the end of the connection. */
static bool ipc_client_run(struct ipc_client *client) {
	char *start = client->buf, *nl;
	while (!ipc_client_busy(client) &&
			(nl = memchr(start, '\n', client->len - (size_t)(start - client->buf)))) {
		*nl = '\0';
		if (nl > start && nl[-1] == '\r') {
			nl[-1] = '\0';
		}
		ipc_run_line(client, start);
		start = nl + 1;
		if (client->handed) {
			if (!client->unsent) {
				qoo_cliplink_open(client->server, client->fd, start,
					client->len - (size_t)(start - client->buf));
			}
			ipc_client_close(client);
			return false;
		}
	}
	size_t remaining = client->len - (size_t)(start - client->buf);
	memmove(client->buf, start, remaining);
	client->len = remaining;
	if (!ipc_client_busy(client) && client->len >= sizeof(client->buf) - 1) {
		static const char long_line[] =
			"{\"ok\":false,\"error\":\"that line is too long\"}\n";
		ipc_send(client, long_line, sizeof(long_line) - 1);
		ipc_client_close(client);
		return false;
	}
	ipc_client_listen(client);
	return true;
}

/* Something that took time is done: answer, and go on with what the program
 * sent meanwhile (which may end it). */
static void ipc_client_answer(struct ipc_client *client, const char *reply) {
	ipc_reply(client, reply, strlen(reply));
	ipc_client_run(client);
}

/* What a share may see and do can change while something takes its time: a
 * drag, a long text, a picture that is made, an answer that is read slowly.
 * Why that has to stop, or NULL to go on. (Something that was changed and
 * changed back has changed.) */
static const char *ipc_withheld(struct ipc_client *client) {
	struct qoo_server *server = client->server;
	if (client->shot_audience) { // (for somebody else, and theirs has changed)
		return server->locked ? "locked" : server->locks == client->asked_locks &&
			qoo_audience_current(server, client->shot_audience, client->asked_revision) ?
			NULL : SHARE_OLD;
	}
	if (!client->asked) {
		return NULL;
	}
	struct qoo_grant *grant = qoo_grant_by_id(server, client->grant);
	return !grant ? "ended" : grant->paused ? "paused" : server->locked ? "locked" :
		grant->revision != client->asked_revision ||
		server->locks != client->asked_locks ? SHARE_OLD : NULL;
}

/* The same for what a cursor is in the middle of doing. */
static const char *ipc_stopped(struct ipc_client *client, struct qoo_cursor *cursor) {
	const char *code = ipc_withheld(client);
	return code ? code : !cursor ? "ended" : client->server->locked ? "locked" :
		!qoo_cursor_live(cursor) ? "away" : NULL; // (its desktop was put away)
}

static int ipc_drag_step(void *data) {
	struct ipc_client *client = data;
	struct qoo_server *server = client->server;
	struct qoo_cursor *cursor = qoo_cursor_by_id(server, client->drag_cursor);
	const char *code = ipc_stopped(client, cursor);
	uint32_t now = qoo_now_msec();
	int step = ++client->drag_step;
	if (!code && step <= DRAG_STEPS) {
		qoo_cursor_warp(cursor,
			client->drag_x + (client->drag_to_x - client->drag_x) * step / DRAG_STEPS,
			client->drag_y + (client->drag_to_y - client->drag_y) * step / DRAG_STEPS,
			now);
		qoo_cursor_frame(cursor);
		/* (and a moment at the end, for whatever is under it to catch up) */
		wl_event_source_timer_update(client->drag_timer,
			step < DRAG_STEPS ? DRAG_STEP_MS : DRAG_STEP_MS * 3);
		return 0;
	}
	if (cursor) {
		qoo_cursor_button(cursor, now, client->drag_button,
			WL_POINTER_BUTTON_STATE_RELEASED);
		qoo_cursor_frame(cursor);
	}
	wl_event_source_remove(client->drag_timer);
	client->drag_timer = NULL;
	char reply[200];
	if (code) {
		char words[60];
		snprintf(reply, sizeof(reply), "{\"ok\":false,\"error\":\"the drag was cut short\","
			"%s,\"dispatched\":true}\n", stopped_words(code, words, sizeof(words)));
	} else {
		double x, y;
		qoo_cursor_glass(cursor, &x, &y);
		snprintf(reply, sizeof(reply), "{\"ok\":true,\"x\":%d,\"y\":%d}\n", (int)x, (int)y);
	}
	ipc_client_answer(client, reply);
	return 0;
}

/* The next stretch of a long text. It is for the window the keys were going
 * to when it began: if they go somewhere else by now, it stops. */
static int ipc_type_step(void *data) {
	struct ipc_client *client = data;
	struct qoo_cursor *cursor = qoo_cursor_by_id(client->server, client->type_cursor);
	if (cursor && cursor->serial != client->type_serial) {
		cursor = NULL; // (another one, that has its number now)
	}
	const char *code = ipc_stopped(client, cursor), *why;
	if (!code && client->type_theirs &&
			!their_cursor(client->server, client->type_theirs, &why)) {
		code = "paused";
	}
	struct qoo_cursor *in = cursor ? qoo_visit_typing(cursor) : NULL;
	if (!code && (in->serial != client->type_in || in->focus_gen != client->type_gen ||
			client->type_locked != client->server->locked)) {
		code = KEYS_OLD;
	}
	if (!code && qoo_cursor_unheard(in)) {
		code = "busy";
	}
	uint32_t before = client->server->launches;
	if (!code) {
		const char *rest = client->type_text + client->type_at;
		bool aside;
		size_t typed = qoo_synth_type(cursor, rest, TYPE_STRETCH, &client->type_ok, &aside);
		client->type_at += typed;
		client->typed += characters(rest, typed);
		if (rest[typed] && aside) {
			code = KEYS_OLD;
		} else if (rest[typed]) {
			wl_event_source_timer_update(client->type_timer, TYPE_STEP_MS);
			return 0;
		}
	}
	char cut[240];
	if (code) {
		typing_cut(cut, sizeof(cut), code, client->typed);
	} else {
		snprintf(cut, sizeof(cut), "%s", client->type_ok ? "{\"ok\":true}" :
			"{\"ok\":false,\"error\":\"" UNTYPABLE "\"}");
	}
	char *reply = NULL;
	size_t size = 0;
	FILE *out = open_memstream(&reply, &size);
	fwrite(cut, 1, strlen(cut) - 1, out);
	struct qoo_grant *grant = qoo_grant_by_id(client->server, client->grant);
	if (grant) {
		qoo_launched_write(client->server, grant, before, out);
	}
	fputs("}\n", out);
	fclose(out);
	ipc_type_end(client);
	ipc_client_answer(client, reply);
	free(reply);
	return 0;
}

/* (After what has been said of it already, or with nothing before it.) */
static void write_withheld(FILE *out, const char *code) {
	char words[60];
	fprintf(out, "\"ok\":false,\"error\":\"%s\",%s,\"dispatched\":false}\n",
		!strcmp(code, "locked") ? "not while the screen is locked" :
		"what may be seen there changed while the picture was on its way",
		stopped_words(code, words, sizeof(words)));
}

/* The rest of an answer that has only been sent in part: not any more, if
 * the share has changed. A picture ends there, and the answer says so. (If
 * all of it has gone, so may the few words after it.) Any other answer has
 * no such end: false, and that is the end of the connection. */
static bool ipc_cut(struct ipc_client *client) {
	if (client->picture.answer) return picture_current(client);
	const char *code = ipc_withheld(client);
	if (client->clip_answer) {
		struct qoo_grant *loan = qoo_grant_by_id(client->server, client->grant);
		struct qoo_cursor *cursor = loan ? qoo_cursor_by_id(client->server, loan->cursor) : NULL;
		return !code && qoo_clip_readable(cursor, loan) &&
			cursor->clip_generation == client->clip_generation;
	}
	if (!code || (client->unsent_to > 0 && client->unsent_at >= client->unsent_to)) {
		return true;
	}
	char *end = NULL;
	size_t size = 0;
	FILE *out = client->unsent_to > 0 ? open_memstream(&end, &size) : NULL;
	if (!out) {
		return false;
	}
	if (client->unsent_at < client->unsent_from) {
		fwrite(client->unsent + client->unsent_at, 1,
			client->unsent_from - client->unsent_at, out);
	}
	fputs("\",", out);
	write_withheld(out, code);
	fclose(out);
	free(client->unsent);
	client->unsent = end;
	client->unsent_len = size;
	client->unsent_at = client->unsent_from = client->unsent_to = 0;
	client->asked = false; // (what is left is not from the desktop)
	client->shot_audience = 0;
	return true;
}

static void ipc_picture_done(void *data, char *png, size_t size, const char *why) {
	struct ipc_client *client = data;
	struct ipc_picture *p = &client->picture;
	client->clip = NULL;
	p->bytes = png;
	p->size = size;
	if (!picture_current(client)) {
		why = NO_PNG;
	} else if (!why && !png_complete(png, size, NULL)) {
		why = "incomplete or invalid PNG picture";
	}
	char *reply = NULL;
	size_t length = 0;
	FILE *out = open_memstream(&reply, &length);
	if (why) {
		picture_drop(p);
		reply_error(out, why);
	} else {
		picture_piece(client, out);
		if (p->answer && client->grant) {
			qoo_clip_record(client->server, qoo_grant_by_id(client->server, client->grant), true);
		}
	}
	fputc('\n', out);
	fclose(out);
	ipc_client_answer(client, reply);
	free(reply);
}

/* What was on the clipboard is here, or is not to be had. */
static void ipc_clip_done(void *data, const char *words, const char *why) {
	struct ipc_client *client = data;
	client->clip = NULL; // (it ends itself)
	if (client->grant) {
		struct qoo_grant *loan = qoo_grant_by_id(client->server, client->grant);
		struct qoo_cursor *cursor = loan ? qoo_cursor_by_id(client->server, loan->cursor) : NULL;
		if (ipc_withheld(client) || !qoo_clip_readable(cursor, loan) ||
				cursor->clip_generation != client->clip_generation) {
			why = NO_CLIP;
		} else if (!why) {
			client->clip_answer = true; // (check again if the reply does not fit)
			qoo_clip_record(client->server, loan, true);
		}
	} else if (client->server->locked) {
		why = "not while the screen is locked";
	} else if (client->clip_theirs && !why) {
		their_cursor(client->server, client->clip_theirs, &why);
	}
	char *reply = NULL;
	size_t length = 0;
	FILE *out = open_memstream(&reply, &length);
	if (why) {
		reply_error(out, why);
	} else {
		fputs("{\"ok\":true,\"text\":", out);
		qoo_json_string(out, words);
		fputc('}', out);
	}
	fputc('\n', out);
	fclose(out);
	ipc_client_answer(client, reply);
	free(reply);
}

/* The picture is ready. */
static void ipc_shot_done(void *data, bool ok, const char *base64, size_t size) {
	struct ipc_client *client = data;
	const char *code = ipc_withheld(client);
	char *reply = NULL;
	size_t length = 0, from = 0;
	FILE *out = open_memstream(&reply, &length);
	if (code) {
		client->asked = false;
		client->shot_audience = 0;
		fputc('{', out);
		write_withheld(out, code);
	} else if (!ok || !client->shot_reply) {
		reply_error(out, "could not take the picture");
		fputc('\n', out);
	} else {
		/* (Whether it is ok comes last: that is known when it is all sent.) */
		fputs(client->shot_reply, out);
		if (client->shot_path) {
			fputs(",\"path\":", out);
			qoo_json_string(out, client->shot_path);
		} else {
			fputs(",\"png\":\"", out);
			fflush(out);
			from = length;
			fwrite(base64, 1, size, out);
			fputc('"', out);
		}
		fputs(",\"ok\":true}\n", out);
	}
	fclose(out);
	client->shot = NULL;
	free(client->shot_reply);
	free(client->shot_path);
	client->shot_reply = client->shot_path = NULL;
	ipc_send(client, reply, length);
	free(reply);
	if (client->unsent && from) {
		size_t sent = length - client->unsent_len; // (it was all that was waiting)
		client->unsent_from = from > sent ? from - sent : 0;
		client->unsent_to = from + size > sent ? from + size - sent : 0;
		if (client->unsent_to == 0) {
			client->asked = false; // (all of it has gone: so may the words after it)
			client->shot_audience = 0;
		}
	}
	ipc_client_run(client);
}

static int ipc_client_event(int fd, uint32_t mask, void *data) {
	struct ipc_client *client = data;
	if (client->unsent && (mask & WL_EVENT_WRITABLE)) {
		if (!ipc_cut(client)) {
			ipc_client_close(client);
			return 0;
		}
		size_t sent = ipc_write(client, client->unsent + client->unsent_at,
			client->unsent_len - client->unsent_at);
		client->unsent_at += sent;
		if (sent > 0) {
			wl_event_source_timer_update(client->unsent_timer, UNSENT_MS);
		}
		if (client->unsent_at >= client->unsent_len) {
			free(client->unsent);
			client->unsent = NULL;
			client->unsent_len = client->unsent_at = 0;
			client->unsent_from = client->unsent_to = 0;
			wl_event_source_timer_update(client->unsent_timer, 0);
			if (!ipc_client_run(client)) {
				return 0;
			}
		}
	}
	bool gone = mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR);
	/* (One that says something and leaves at once is still heard: all of it
	 * is read before the connection is closed.) */
	while (!ipc_client_busy(client) && (gone || (mask & WL_EVENT_READABLE))) {
		ssize_t n = recv(fd, client->buf + client->len,
			sizeof(client->buf) - 1 - client->len, MSG_DONTWAIT);
		if (n < 0 && errno == EINTR) {
			continue;
		} else if (n < 0 && errno == EAGAIN) {
			break;
		} else if (n <= 0) {
			gone = true;
			break;
		}
		client->len += (size_t)n;
		client->buf[client->len] = '\0';
		if (!ipc_client_run(client)) {
			return 0;
		}
		if (!gone) {
			break; // (others get their turn)
		}
	}
	if (gone) {
		ipc_client_close(client);
	}
	return 0;
}

static int ipc_accept(int fd, uint32_t mask, void *data) {
	struct qoo_server *server = data;
	int client_fd = accept4(fd, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
	if (client_fd < 0) {
		return 0;
	}
	struct ipc_client *client = calloc(1, sizeof(*client));
	if (!client) {
		close(client_fd);
		return 0;
	}
	client->server = server;
	client->fd = client_fd;
	client->source = wl_event_loop_add_fd(server->loop, client_fd,
		WL_EVENT_READABLE, ipc_client_event, client);
	wl_list_insert(&server->ipc_clients, &client->link);
	return 0;
}

/* Is somebody there, at that socket? */
static bool answers(const char *path) {
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	if (!path || strlen(path) >= sizeof(addr.sun_path)) {
		return false;
	}
	strcpy(addr.sun_path, path);
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	bool there = fd >= 0 && (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0 || errno == EAGAIN);
	if (fd >= 0) {
		close(fd);
	}
	return there;
}

bool qoo_ipc_init(struct qoo_server *server, const char *socket_name) {
	wl_list_init(&server->ipc_clients);
	const char *runtime = getenv("XDG_RUNTIME_DIR");
	if (!runtime) {
		return false;
	}
	struct sockaddr_un addr = {.sun_family = AF_UNIX};
	int len = snprintf(addr.sun_path, sizeof(addr.sun_path), "%s/qoo-%s.sock",
		runtime, socket_name);
	if (len < 0 || (size_t)len >= sizeof(addr.sun_path)) {
		return false;
	}
	server->ipc_fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
	if (server->ipc_fd < 0) {
		return false;
	}
	/* Started in another qoo, this one is not what people join there: it has the same
	 * settings, and would want the same port. */
	if (answers(getenv("QOO_SOCKET"))) {
		setenv("QOO_JOINING", "off", 1);
	}
	unlink(addr.sun_path);
	/* (Whoever can open it is at the desk: its owner, and nobody else,
	 * wherever XDG_RUNTIME_DIR may be.) */
	mode_t before = umask(0177);
	bool bound = bind(server->ipc_fd, (struct sockaddr *)&addr, sizeof(addr)) == 0;
	umask(before);
	if (!bound || listen(server->ipc_fd, 64) < 0) {
		close(server->ipc_fd);
		server->ipc_fd = -1;
		return false;
	}
	server->ipc_path = strdup(addr.sun_path);
	server->ipc_source = wl_event_loop_add_fd(server->loop, server->ipc_fd,
		WL_EVENT_READABLE, ipc_accept, server);
	setenv("QOO_SOCKET", server->ipc_path, 1);
	return true;
}

void qoo_ipc_finish(struct qoo_server *server) {
	qoo_cliplink_finish(server);
	qoo_joining_finish();
	/* The last change of home or sharing may still be on its way. Give the hub the
	 * final places on its own connection, never via the widgets themselves. */
	struct ipc_client *client;
	wl_list_for_each(client, &server->ipc_clients, link) {
		if (!client->widget_final || client->grant) {
			continue;
		}
		char *lines = NULL;
		size_t size = 0;
		FILE *out = open_memstream(&lines, &size);
		if (!out) continue;
		fputs("{\"ok\":true,\"widgets\":[", out);
		bool first = true;
		struct qoo_toplevel *w;
		wl_list_for_each(w, &server->toplevels, link) {
			if (!w->hands && !w->page[0]) {
				continue;
			}
			char *place = qoo_widget_where(w);
			if (place) {
				if (!first) fputc(',', out);
				first = false;
				struct wlr_box box;
				qoo_toplevel_frame_box(w, &box);
				fprintf(out, "{\"id\":%u,\"pid\":%d,\"width\":%d,\"height\":%d,\"kept\":",
					w->id, (int)w->cseat->pid, box.width, box.height);
				qoo_json_string(out, place);
				fputc('}', out);
				free(place);
			}
		}
		fputs("]}\n", out);
		fclose(out);
		/* No more turns around the event loop to send what did not fit. */
		if (size > 65536) {
			int room = size;
			setsockopt(client->fd, SOL_SOCKET, SO_SNDBUF, &room, sizeof(room));
		}
		if (ipc_write(client, lines, size) < size) {
			wlr_log(WLR_ERROR, "could not send the final places of the widgets");
		}
		free(lines);
	}
	if (server->ipc_path) {
		unlink(server->ipc_path);
		free(server->ipc_path);
		server->ipc_path = NULL;
	}
}
