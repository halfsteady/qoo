/*
 * Who may do what with which window.
 *
 * There is one ladder, for people and for agents: nothing, a grey box, see,
 * use (click and type in it), all (move, resize and close it as well). It can
 * be said for a person, for a desktop and for a window; for one of them by
 * name, or for everybody. What is nearest to the window counts:
 *
 *   what was said of this person and this window
 *   what they have opened themselves: all
 *   what was said of this window, for everybody
 *   what was said of this person on this desktop
 *   what was said of this desktop, for everybody
 *   what this person may do in general
 *
 * An admin may do everything, whatever was said for everybody. A dialog goes
 * with the window it belongs to. Somebody who only looks (a loan "to look
 * only") never gets further than seeing. And there are outsiders: those who
 * were let in to see something in particular. What is opened for everybody is
 * not opened to them, though what is closed to everybody is.
 *
 * It goes by the person, and not by what they are called or by the number of
 * their cursor, which the next one may be given: a new loan starts afresh.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

static const char *const level_names[] = {"default", "nothing", "box", "see",
	"use", "all", NULL};

const char *qoo_level_name(enum qoo_level level) {
	return level_names[level];
}

/* By its name; -1: it is none. */
int qoo_level_by_name(const char *name) {
	for (int i = 0; level_names[i]; i++) {
		if (!strcmp(level_names[i], name)) {
			return i;
		}
	}
	return -1;
}

/* ---- what was said -------------------------------------------------------- */

enum qoo_level qoo_access_said(const struct qoo_access *access, uint32_t who) {
	if (!who) {
		return access->everyone;
	}
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (access->of[i].who == who) {
			return access->of[i].level;
		}
	}
	return QOO_UNSAID;
}

/* Of everybody, with no `who`. False: there are too many already. */
bool qoo_access_say(struct qoo_access *access, uint32_t who, enum qoo_level level) {
	if (!who) {
		access->everyone = level;
		return true;
	}
	int slot = -1;
	for (int i = QOO_MAX_ACCESS - 1; i >= 0; i--) {
		if (access->of[i].who == who) {
			access->of[i].who = 0;
		}
		slot = access->of[i].who ? slot : i;
	}
	if (level != QOO_UNSAID && slot >= 0) {
		access->of[slot].who = who;
		access->of[slot].level = level;
		access->of[slot].kept = false;
	}
	return level == QOO_UNSAID || slot >= 0;
}

/* Keep somebody off for now, or no longer: then what was said of them before is
 * so again. (There is to be room.) */
void qoo_access_keep_off(struct qoo_access *access, uint32_t who, bool off) {
	bool kept = qoo_access_kept_off(access, who);
	enum qoo_level was = qoo_access_said(access, who);
	for (int i = 0; kept && i < QOO_MAX_ACCESS; i++) {
		was = access->of[i].who == who ? access->of[i].was : was;
	}
	if (kept == off || !who) {
		return;
	}
	qoo_access_say(access, who, off ? QOO_NOTHING : was);
	for (int i = 0; off && i < QOO_MAX_ACCESS; i++) {
		if (access->of[i].who == who) {
			access->of[i].kept = true;
			access->of[i].was = was;
		}
	}
}

/* Is somebody off this one only because they are kept to another? */
bool qoo_access_kept_off(const struct qoo_access *access, uint32_t who) {
	bool kept = false;
	for (int i = 0; who && i < QOO_MAX_ACCESS; i++) {
		kept = kept || (access->of[i].who == who && access->of[i].kept);
	}
	return kept;
}

/* Can something be said of them here, or are there too many already? */
bool qoo_access_room(const struct qoo_access *access, uint32_t who) {
	bool room = !who;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		room = room || !access->of[i].who || access->of[i].who == who;
	}
	return room;
}

bool qoo_access_none(const struct qoo_access *access) {
	bool none = access->everyone == QOO_UNSAID;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		none = none && !access->of[i].who;
	}
	return none;
}

/* ---- what follows from it ------------------------------------------------- */

/* The window that a dialog belongs to. */
static struct qoo_toplevel *parent_of(struct qoo_toplevel *toplevel) {
	struct wlr_xdg_toplevel *parent = toplevel->xdg_toplevel->parent;
	struct wlr_scene_tree *tree = parent ? parent->base->data : NULL;
	struct qoo_toplevel *above = tree ? tree->node.data : NULL;
	return above && above->kind == QOO_NODE_TOPLEVEL ? above : NULL;
}

/* What was said of a desktop. One that was made for a full-screen window goes
 * with the desktop that window came from, the nearest ordinary one before it:
 * NULL if there is none. */
struct qoo_access *qoo_desktop_access(struct qoo_output *output, int desktop) {
	if (!output || desktop < 0 || desktop >= output->ndesktops) {
		return NULL;
	}
	while (desktop >= 0 && output->desktop_owner[desktop]) {
		desktop--;
	}
	return desktop >= 0 ? &output->desktop_access[desktop] : NULL;
}

static enum qoo_level at_most(struct qoo_person *who, enum qoo_level level) {
	return level > who->most ? who->most : level;
}

/* What was said for everybody, as far as that goes for them. */
static enum qoo_level for_all(struct qoo_person *who, enum qoo_level level) {
	return who->admin || (who->outside && level > who->level) ? QOO_UNSAID : level;
}

/* What somebody may do with what is on a desktop, unless something else was
 * said of a window there. */
enum qoo_level qoo_level_on(struct qoo_person *who, struct qoo_output *output,
		int desktop, enum qoo_why *why) {
	enum qoo_why spare;
	why = why ? why : &spare;
	struct qoo_access *access = qoo_desktop_access(output, desktop);
	enum qoo_level level = access ? qoo_access_said(access, who->id) : QOO_UNSAID;
	*why = QOO_WHY_DESKTOP;
	if (!level && who->admin) {
		level = QOO_ALL;
		*why = QOO_WHY_ADMIN;
	}
	if (!level && access) {
		level = for_all(who, access->everyone);
		*why = QOO_WHY_DESKTOP_ALL;
	}
	if (!level) {
		level = who->level;
		*why = QOO_WHY_PERSON;
	}
	return at_most(who, level);
}

/* What somebody may do with a window, and why. */
enum qoo_level qoo_level_of(struct qoo_person *who, struct qoo_toplevel *toplevel,
		enum qoo_why *why) {
	enum qoo_why spare;
	why = why ? why : &spare;
	enum qoo_level level = QOO_UNSAID, all = QOO_UNSAID;
	int depth = 0;
	for (struct qoo_toplevel *at = toplevel; at && depth < 16;
			at = parent_of(at), depth++) {
		level = qoo_access_said(&at->access, who->id);
		*why = QOO_WHY_WINDOW;
		if (!level && at->opened_by == who->id) {
			level = QOO_ALL;
			*why = QOO_WHY_OPENED;
		}
		if (level) {
			return at_most(who, level);
		}
		all = all ? all : for_all(who, at->access.everyone);
	}
	if (all) {
		*why = QOO_WHY_WINDOW_ALL;
		return at_most(who, all);
	}
	/* (One that is on every desktop is not on any of them; and one that is
	 * here because its screen has gone was not put here by anybody.) */
	bool loose = toplevel->sticky || toplevel->home.screen[0];
	return qoo_level_on(who, loose ? NULL : toplevel->output, toplevel->desktop, why);
}

bool qoo_may(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		enum qoo_level level) {
	/* (And of what is in a picture of their own, what is there.) */
	return !cursor || ((!cursor->guest || cursor->own || qoo_audience_has(cursor->server,
		cursor->guest, toplevel)) && qoo_level_of(cursor->who, toplevel, NULL) >= level);
}

bool qoo_may_use(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	return qoo_may(cursor, toplevel, QOO_USE);
}

/* May it open apps where it is? (One who may do no more than look opens
 * nothing, unless they may use what they open themselves.) */
bool qoo_may_open(struct qoo_cursor *cursor) {
	if (!cursor || !cursor->who || cursor->who->opens) {
		return true;
	}
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	return qoo_level_on(cursor->who, output, desktop, NULL) >= QOO_USE;
}

/* Is there anything that is not this cursor's to use, as things are in
 * general? (Notifications, and other programs' bars, go by that.) */
bool qoo_held(struct qoo_cursor *cursor) {
	return cursor && cursor->who && !cursor->who->admin &&
		at_most(cursor->who, cursor->who->level) < QOO_USE;
}

/* A bar, a launcher, or whatever else another program shows around the windows
 * or behind them. */
bool qoo_may_use_layer(struct qoo_cursor *cursor, struct qoo_layer *layer) {
	return !(cursor && cursor->guest) && // (nor is it in their picture)
		(!qoo_held(cursor) || layer->lent_to == cursor->id);
}

/* ---- making it so --------------------------------------------------------- */

/* Is it holding a button down on something that is not its to use? */
static bool pressed_on_other(struct qoo_cursor *cursor) {
	struct wlr_surface *surface = cursor->grab_surface;
	if (!surface) {
		return false;
	}
	struct qoo_toplevel *toplevel = qoo_toplevel_of_surface(surface);
	struct wlr_layer_surface_v1 *layer =
		wlr_layer_surface_v1_try_from_wlr_surface(wlr_surface_get_root_surface(surface));
	return (toplevel && !qoo_may_use(cursor, toplevel)) || (layer && layer->data &&
		!qoo_may_use_layer(cursor, layer->data));
}

/* Something may have been taken from somebody that they have in their hands. */
void qoo_access_sweep(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		struct qoo_toplevel *focus = cursor->focus;
		struct qoo_layer *layer = cursor->layer_focus;
		bool typing = focus && !qoo_may_use(cursor, focus);
		bool in_layer = layer && !qoo_may_use_layer(cursor, layer);
		bool holding = cursor->grabbed && !qoo_may(cursor, cursor->grabbed, QOO_ALL);
		if (!typing && !in_layer && !holding && !pressed_on_other(cursor)) {
			continue;
		}
		qoo_grant_narrowed(server, cursor->id); // (a drag or a text under way ends)
		cursor->snap = QOO_TILE_NONE; // (what it was moving stays where it is)
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_drop_buttons(cursor);
		if (in_layer) {
			qoo_synth_release(cursor);
			qoo_cursor_set_layer_focus(cursor, NULL);
		}
		if (typing) {
			qoo_synth_release(cursor);
			qoo_cursor_forget_toplevel(cursor, focus);
			qoo_toplevel_refresh_focus(focus);
		}
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
}

/* What somebody may do with each window; of 0, in general. */
struct qoo_had {
	uint32_t window;
	enum qoo_level level;
};

/* Something is about to be said: remember what everybody may do now. */
void qoo_access_before(struct qoo_server *server) {
	size_t n = (size_t)wl_list_length(&server->toplevels) + 2; // (the last: none)
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		free(who->had);
		who->had = calloc(n, sizeof(*who->had));
		who->had[0].level = at_most(who, who->admin ? QOO_ALL : who->level);
		struct qoo_toplevel *toplevel;
		int i = 1;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			who->had[i++] = (struct qoo_had){toplevel->id,
				qoo_level_of(who, toplevel, NULL)};
		}
	}
}

/* May they do less than before with anything? */
static bool has_less(struct qoo_person *who) {
	bool less = who->had && who->had[0].level >
		at_most(who, who->admin ? QOO_ALL : who->level);
	for (int i = 1; who->had && who->had[i].window; i++) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(who->server, who->had[i].window);
		less = less || (toplevel && who->had[i].level > qoo_level_of(who, toplevel, NULL));
	}
	free(who->had);
	who->had = NULL;
	return less;
}

/* It was said: whatever follows from it is so when this is done. What those who
 * may do less than before have seen till now no longer counts. */
void qoo_access_after(struct qoo_server *server) {
	qoo_desktops_obey(server);
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		struct qoo_cursor *cursor = qoo_person_cursor(who);
		bool less = has_less(who);
		if (less && cursor) {
			qoo_grant_narrowed(server, cursor->id);
		}
		qoo_audience_settle(server, who, less);
	}
	qoo_access_sweep(server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	qoo_panel_update(server);
}

bool qoo_window_say(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level) {
	qoo_access_before(toplevel->server);
	bool done = qoo_access_say(&toplevel->access, who, level);
	qoo_access_after(toplevel->server);
	qoo_toplevel_refresh_focus(toplevel); // (its title says so)
	return done;
}

/* Somebody has gone for good: their places are free for others. */
void qoo_access_forget(struct qoo_server *server, uint32_t who) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		toplevel->opened_by = toplevel->opened_by == who ? 0 : toplevel->opened_by;
		if (qoo_access_said(&toplevel->access, who)) {
			qoo_access_say(&toplevel->access, who, QOO_UNSAID);
			qoo_toplevel_refresh_focus(toplevel);
		}
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < QOO_MAX_DESKTOPS; d++) {
			qoo_access_say(&output->desktop_access[d], who, QOO_UNSAID);
		}
	}
}

/* ---- keeping it ------------------------------------------------------------ */

/* What was said of a screen's ordinary desktops, for another run: "*=see",
 * "c:2=nothing" for the one with that cursor at the main screen, "n:Name=use".
 * (Not of agents, who come and go.) */
void qoo_desktop_access_save(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	char *value = NULL, key[96];
	size_t size = 0;
	FILE *out = open_memstream(&value, &size);
	bool any = false, first = true;
	for (int d = 0; d < output->ndesktops; d++) {
		if (output->desktop_owner[d]) {
			continue;
		}
		const struct qoo_access *access = &output->desktop_access[d];
		fputs(first ? "" : "|", out);
		first = false;
		const char *comma = "";
		if (access->everyone) {
			fprintf(out, "*=%s", qoo_level_name(access->everyone));
			comma = ",";
			any = true;
		}
		for (int i = 0; i < QOO_MAX_ACCESS; i++) {
			struct qoo_person *who = access->of[i].who ?
				qoo_person_by_id(server, access->of[i].who) : NULL;
			if (!who || !(who->seat || who->stays)) {
				continue;
			}
			fputs(comma, out);
			if (who->seat) {
				fprintf(out, "c:%u", who->seat);
			} else {
				fprintf(out, "n:%s", who->name);
			}
			fprintf(out, "=%s", qoo_level_name(access->of[i].level));
			if (access->of[i].kept) { // (what is to be so again, after)
				fprintf(out, "<%s", qoo_level_name(access->of[i].was));
			}
			comma = ",";
			any = true;
		}
	}
	fclose(out);
	snprintf(key, sizeof(key), "desktop_access.%s", output->wlr_output->name);
	qoo_setting_set(server, key, any ? value : NULL);
	free(value);
	/* (What there was before.) */
	snprintf(key, sizeof(key), "desktop_closed.%s", output->wlr_output->name);
	qoo_setting_set(server, key, NULL);
	snprintf(key, sizeof(key), "desktop_use.%s", output->wlr_output->name);
	qoo_setting_set(server, key, NULL);
}

/* Somebody who is known by name is called something else from now on, or (NULL)
 * is not known any more. So it is in what is remembered of the desktops, and of
 * those of screens that are not here just now. */
void qoo_access_renamed(struct qoo_server *server, const char *was, const char *name) {
	static const char desktops[] = "desktop_access.";
	char its[64];
	int n = snprintf(its, sizeof(its), "n:%s=", was);
	for (int i = 0; i < server->nkv; i++) {
		char key[96], *text = NULL, *said;
		size_t size;
		if (strncmp(server->kv[i].key, desktops, sizeof(desktops) - 1) ||
				!strstr(server->kv[i].value, its)) {
			continue;
		}
		snprintf(key, sizeof(key), "%s", server->kv[i].key);
		char *copy = strdup(server->kv[i].value), *rest = copy, *row;
		FILE *out = copy ? open_memstream(&text, &size) : NULL;
		bool any = false, changed = false;
		for (int d = 0; out && (row = strsep(&rest, "|")); d++) {
			fputs(d ? "|" : "", out);
			bool first = true;
			while ((said = strsep(&row, ","))) {
				bool this = !strncmp(said, its, (size_t)n);
				changed = changed || this;
				if (!said[0] || (this && !name)) {
					continue;
				}
				fputs(first ? "" : ",", out);
				if (this) {
					fprintf(out, "n:%s=%s", name, said + n);
				} else {
					fputs(said, out);
				}
				first = false;
				any = true;
			}
		}
		if (out && fclose(out) == 0 && text && changed) {
			qoo_setting_set(server, key, any ? text : NULL);
			i = -1; // (they are in another order now)
		}
		free(text);
		free(copy);
	}
}

static void load_one(struct qoo_output *output, int desktop, char *said, bool old) {
	struct qoo_server *server = output->server;
	char *is = strchr(said, '='), *was = is ? strchr(is, '<') : NULL;
	if (was) {
		*was++ = '\0';
	}
	int level = old ? QOO_NOTHING : is ? qoo_level_by_name(is + 1) : -1;
	if (is) {
		*is = '\0';
	}
	uint32_t seat = (uint32_t)strtoul(old ? said : said + 2 * !strncmp(said, "c:", 2),
		NULL, 10);
	struct qoo_person *who = !strncmp(said, "n:", 2) ?
		qoo_person_by_name(server, said + 2) :
		seat > 0 && seat < 1000 ? qoo_person_at(server, seat) : NULL;
	if (level > QOO_UNSAID && (who || !strcmp(said, "*"))) {
		struct qoo_access *access = &output->desktop_access[desktop];
		int before = was && who ? qoo_level_by_name(was) : -1;
		if (before >= 0 && qoo_access_room(access, who->id)) {
			qoo_access_say(access, who->id, (enum qoo_level)before);
			qoo_access_keep_off(access, who->id, true);
		} else {
			qoo_access_say(access, who ? who->id : 0, (enum qoo_level)level);
		}
	}
}

void qoo_desktop_access_load(struct qoo_output *output) {
	memset(output->desktop_access, 0, sizeof(output->desktop_access));
	char key[96];
	snprintf(key, sizeof(key), "desktop_access.%s", output->wlr_output->name);
	const char *saved = qoo_setting_get(output->server, key);
	bool old = !saved;
	if (old) {
		/* (Only cursors that were kept off a desktop, by their numbers.) */
		snprintf(key, sizeof(key), "desktop_closed.%s", output->wlr_output->name);
		saved = qoo_setting_get(output->server, key);
	}
	char *copy = saved ? strdup(saved) : NULL, *rest = copy, *row;
	for (int d = 0; d < output->ndesktops && (row = strsep(&rest, "|")); d++) {
		char *said;
		while ((said = strsep(&row, ","))) {
			if (said[0]) {
				load_one(output, d, said, old);
			}
		}
	}
	free(copy);
}

/* ---- telling ---------------------------------------------------------------- */

/* By cursor, for programs that go by those: the ones something is open to for
 * use ("all" if that was said of everybody), or closed to. */
void qoo_access_cursors(struct qoo_server *server, FILE *out,
		const struct qoo_access *access, bool open) {
	if (open && access->everyone >= QOO_USE) {
		fputs("\"all\"", out);
		return;
	}
	bool first = true;
	fputc('[', out);
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		struct qoo_person *who = access->of[i].who ?
			qoo_person_by_id(server, access->of[i].who) : NULL;
		struct qoo_cursor *cursor = who ? qoo_person_cursor(who) : NULL;
		uint32_t id = cursor ? cursor->id : who ? who->seat : 0;
		if (id && (open ? access->of[i].level >= QOO_USE :
				access->of[i].level == QOO_NOTHING)) {
			fprintf(out, "%s%u", first ? "" : ",", id);
			first = false;
		}
	}
	fputc(']', out);
}

/* {"everyone":"see","people":{"3":"use"}} */
void qoo_access_write(FILE *out, const struct qoo_access *access) {
	fputs("{\"everyone\":", out);
	qoo_json_string(out, qoo_level_name(access->everyone));
	fputs(",\"people\":{", out);
	bool first = true;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (access->of[i].who) {
			fprintf(out, "%s\"%u\":\"%s\"", first ? "" : ",", access->of[i].who,
				qoo_level_name(access->of[i].level));
			first = false;
		}
	}
	fputs("}}", out);
}

/* For a window's title: what is out of the ordinary. "" if nothing is, or if
 * there is nothing (NULL) that it could be said of. */
void qoo_access_words(struct qoo_server *server, const struct qoo_access *access,
		char *text, size_t size) {
	static const char *const words[] = {"", "nobody sees it", "a grey box to others",
		"others can look", "others can use it", "everybody can do everything"};
	if (!access) {
		text[0] = '\0';
		return;
	}
	size_t n = (size_t)snprintf(text, size, "%s", words[access->everyone]);
	static const char *const one[] = {"", "not %s", "%s sees a box", "%s can look",
		"%s can use it", "%s can do everything"};
	for (int i = 0; i < QOO_MAX_ACCESS && n + 1 < size; i++) {
		struct qoo_person *who = access->of[i].who ?
			qoo_person_by_id(server, access->of[i].who) : NULL;
		if (who) {
			char said[96];
			snprintf(said, sizeof(said), one[access->of[i].level], who->name);
			n += (size_t)snprintf(text + n, size - n, "%s%s", n ? ", " : "", said);
		}
	}
}
