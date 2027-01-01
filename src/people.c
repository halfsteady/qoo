/*
 * Qooers: everybody who is here, or has been.
 *
 * A qooer is a person, or an agent (a program that was lent a cursor, which is
 * the same thing with a label on it). They have a name, a colour, and what they
 * may do (access.c). Whoever sits at the main screen is an admin until an admin
 * says otherwise: they may do everything, and say what the others may.
 *
 * One who has come in by a screen of their own is known by their name from then
 * on, and what was said of them is still so when they come again. There is no
 * sign-in: a name is only a name. Those at the main screen are known by the
 * number of their cursor, and an agent lasts as long as its loan.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

struct qoo_person *qoo_person_by_id(struct qoo_server *server, uint32_t id) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->id == id) {
			return who;
		}
	}
	return NULL;
}

/* One who is known by name. */
struct qoo_person *qoo_person_by_name(struct qoo_server *server, const char *name) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->stays && !strcmp(who->name, name)) {
			return who;
		}
	}
	return NULL;
}

/* A name as it can be shown and kept: one line, and none of the signs that the
 * settings are written with. (What comes out of it stays as it is, if it is put in
 * again: whoever looks for a name finds the one that was kept.) */
void qoo_person_clean(char *to, size_t size, const char *from) {
	char plain[128];
	qoo_text_copy(plain, sizeof(plain), from);
	size_t n = 0;
	for (const char *p = plain; *p; p++) {
		/* (Nor what cannot be seen, or turns the rest around: U+200B to F,
		 * U+2028 to E, U+2060 to F, U+FEFF. A name is not to look like
		 * somebody else's.) */
		unsigned char b = (unsigned char)p[0], c = b ? (unsigned char)p[1] : 0,
			d = c ? (unsigned char)p[2] : 0;
		if ((b == 0xe2 && c == 0x80 && ((d >= 0x8b && d <= 0x8f) || (d >= 0xa8 && d <= 0xae))) ||
				(b == 0xe2 && c == 0x81 && d >= 0xa0 && d <= 0xaf) ||
				(b == 0xef && c == 0xbb && d == 0xbf)) {
			p += 2;
			continue;
		}
		if (!strchr("|,=\"\\", *p) && !(*p == ' ' && (n == 0 || plain[n - 1] == ' '))) {
			plain[n++] = *p;
		}
	}
	plain[n] = '\0';
	qoo_text_copy(to, size, plain); // (which cuts no letter in two)
	n = strlen(to);
	if (n > 0 && to[n - 1] == ' ') { // (it may be cut short after a word)
		to[n - 1] = '\0';
	}
}

/* As it is said where a cursor is lent. "own": the windows it opens are its own, and the
 * others to see. -1: it is no such word. */
int qoo_level_lent(const char *how) {
	return !strcmp(how, "own") ? (int)(QOO_SEE | QOO_OPEN) : qoo_level_by_name(how);
}

/* What those who come may do, as chosen in Qooers: agents, or people. */
enum qoo_level qoo_level_chosen(struct qoo_server *server, bool agent) {
	const char *how = qoo_setting_get(server, agent ? "agent.windows" : "people.level");
	if (agent && (!how || !how[0])) {
		how = getenv("QOO_AGENT_WINDOWS");
	}
	int level = how ? agent ? qoo_level_lent(how) : qoo_level_by_name(how) : -1;
	return level > QOO_UNSAID ? (enum qoo_level)level :
		server->settings_unread ? QOO_NOTHING : QOO_USUAL; // (it may have been a limit)
}

struct qoo_person *qoo_person_new(struct qoo_server *server, const char *name) {
	struct qoo_person *who = calloc(1, sizeof(*who));
	who->server = server;
	who->id = ++server->next_person_id;
	snprintf(who->name, sizeof(who->name), "%s", name);
	qoo_cursor_palette(who->id, who->color);
	who->level = QOO_ALL;
	who->most = QOO_ALL;
	wl_list_insert(server->people.prev, &who->link);
	return who;
}

/* Are they an admin, whoever comes to the main screen for that cursor? The first one is:
 * there has to be somebody who can say what the others may. And so are those who come
 * after, unless it was said the last time that they are not. (Settings from before that
 * was kept: something was said of them, which was not meant for an admin.) */
static bool seat_admin(struct qoo_server *server, uint32_t seat) {
	char key[24];
	snprintf(key, sizeof(key), "seat.%u", seat);
	const char *saved = seat > 1 ? qoo_setting_get(server, key) : "admin";
	return saved ? !strcmp(saved, "admin") : !qoo_access_saved_at(server, seat);
}

static void seat_save(struct qoo_server *server, uint32_t seat, const char *what) {
	char key[24];
	snprintf(key, sizeof(key), "seat.%u", seat);
	if (seat > 1 && (what || qoo_setting_get(server, key))) {
		qoo_setting_set(server, key, what);
	}
}

/* Whoever has the cursor with that number at the main screen. It is the same
 * one each time, as far as can be told: what was said of number 2 is so for the
 * next one who is given it. */
struct qoo_person *qoo_person_at(struct qoo_server *server, uint32_t seat) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->seat == seat) {
			return who;
		}
	}
	char name[16];
	snprintf(name, sizeof(name), "%u", seat);
	who = qoo_person_new(server, name);
	who->seat = seat;
	who->admin = seat_admin(server, seat);
	return who;
}

/* Their cursor has gone, or their loan, or their picture. */
void qoo_person_gone(struct qoo_person *who) {
	if (who && who->vouched && !qoo_person_cursor(who)) {
		qoo_person_vouched(who, false);
	}
	if (who && who->stays && !qoo_audience_any(who)) {
		/* (The last of those who are known: the first has been gone longest.) */
		wl_list_remove(&who->link);
		wl_list_insert(who->server->people.prev, &who->link);
		qoo_people_save(who->server);
	}
	if (who && !who->stays && !who->seat && !qoo_person_cursor(who) &&
			!qoo_audience_any(who)) {
		qoo_access_forget(who->server, who->id);
		wl_list_remove(&who->link);
		free(who->had);
		qoo_history_free(who->history);
		free(who);
	}
}

/* Taken away by somebody, who meant it: the next one who is given that number
 * at the main screen is somebody else. (One whose mouse was pulled out may
 * come again, and is still who they were.) */
void qoo_person_removed(struct qoo_server *server, uint32_t seat) {
	struct qoo_person *who, *next;
	wl_list_for_each_safe(who, next, &server->people, link) {
		if (seat && who->seat == seat && !qoo_person_cursor(who)) {
			qoo_often_forget(server, who);
			who->seat = 0;
			qoo_person_gone(who);
			struct qoo_output *output;
			wl_list_for_each(output, &server->outputs, link) {
				qoo_desktops_save(output);
			}
			qoo_access_removed(server, seat);
			qoo_kept_save(server);
			qoo_gives_save(server);
			seat_save(server, seat, NULL);
			char key[32];
			snprintf(key, sizeof(key), "qooer.%u", seat);
			if (qoo_setting_get(server, key)) {
				qoo_setting_set(server, key, NULL);
			}
			qoo_reopen_removed(server, seat);
			return;
		}
	}
}

/* The cursor somebody has now, if they are here. (While they are in somebody's own desktop
 * on a monitor there are two: theirs is the one that they had before.) */
struct qoo_cursor *qoo_person_cursor(struct qoo_person *who) {
	struct qoo_cursor *cursor, *in = NULL;
	wl_list_for_each(cursor, &who->server->cursors, link) {
		if (cursor->who == who && !cursor->visits) {
			return cursor;
		}
		in = cursor->who == who ? cursor : in;
	}
	return in;
}

/* ---- those who are known by name ------------------------------------------ */

void qoo_people_save(struct qoo_server *server) {
	char key[32], value[320], more[160];
	int n = 0;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->stays && n < QOO_PEOPLE_SLOTS) {
			snprintf(key, sizeof(key), "person.%d", ++n);
			qoo_signin_save(who, more, sizeof(more));
			snprintf(value, sizeof(value), "%s|%s|#%02x%02x%02x%s", who->name,
				qoo_level_name(who->level), (int)(who->color[0] * 255),
				(int)(who->color[1] * 255), (int)(who->color[2] * 255),
				more);
			qoo_setting_put(server, key, value);
		}
	}
	/* A row may have moved up past a gap. Remove its old copy too. */
	while (n < QOO_PEOPLE_SLOTS) {
		snprintf(key, sizeof(key), "person.%d", ++n);
		qoo_setting_put(server, key, NULL);
	}
	qoo_homes_save(server);
	qoo_settings_save(server);
}

static void people_load(struct qoo_server *server) {
	for (int n = 1; n <= QOO_PEOPLE_SLOTS; n++) {
		char key[32], name[64];
		snprintf(key, sizeof(key), "person.%d", n);
		const char *saved = qoo_setting_get(server, key);
		const char *bar = saved ? strchr(saved, '|') : NULL;
		if (!bar) {
			continue;
		}
		snprintf(name, sizeof(name), "%.*s", (int)(bar - saved), saved);
		/* Only the old name|#rrggbb form meant everything. Read a whole
		 * level word, never just the part that looks familiar. */
		const char *color = strchr(bar + 1, '|');
		bool old = !color && bar[1] == '#' && strlen(bar + 2) == 6 &&
			strspn(bar + 2, "0123456789abcdefABCDEF") == 6;
		char level[32] = "";
		size_t len = strcspn(bar + 1, "|");
		if (len < sizeof(level)) {
			memcpy(level, bar + 1, len);
		}
		unsigned r = 128, g = 128, b = 128;
		if (color || old) {
			sscanf((color ? color : bar) + 1, "#%2x%2x%2x", &r, &g, &b);
		}
		if (name[0] && !qoo_person_by_name(server, name)) {
			struct qoo_person *who = qoo_person_new(server, name);
			who->color[0] = r / 255.0f;
			who->color[1] = g / 255.0f;
			who->color[2] = b / 255.0f;
			int at = old ? QOO_ALL : qoo_level_by_name(level);
			who->level = at > QOO_UNSAID ? (enum qoo_level)at : QOO_SEE;
			const char *more = color ? strchr(color + 1, '|') : NULL;
			while (more) {
				char word[80];
				const char *next = strchr(++more, '|');
				snprintf(word, sizeof(word), "%.*s", next ? (int)(next - more) :
					(int)strlen(more), more);
				if (at > QOO_UNSAID && !strcmp(word, "opens")) { // (it was a word of its own once)
					who->level |= QOO_OPEN;
				}
				qoo_signin_load(who, word);
				more = next;
			}
			qoo_signin_loaded(who);
			who->stays = true;
		}
	}
}

/* Of how many desktops and windows was something said about them by name? */
int qoo_person_exceptions(struct qoo_person *who) {
	int n = 0;
	struct qoo_output *output;
	wl_list_for_each(output, &who->server->homes, link) {
		n += qoo_access_said(&output->desktop_access[0], who->id) != QOO_UNSAID;
	}
	wl_list_for_each(output, &who->server->outputs, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			n += !output->desktop_owner[d] &&
				qoo_access_said(&output->desktop_access[d], who->id) != QOO_UNSAID;
		}
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &who->server->toplevels, link) {
		n += toplevel->mapped && qoo_access_said(&toplevel->access, who->id) != QOO_UNSAID;
	}
	return n;
}

/* A customized home or one with windows or invitations isn't an
 * unused name. Only an explicit Forget may retire it. */
static bool has_home_contents(struct qoo_person *who) {
	struct qoo_output *out = qoo_home_of(who);
	if (!out) return false;
	if (out->desktop_names[0][0] || out->desktop_color[0] || out->home_backdrop[0] ||
			out->planes[0].on != qoo_plane_usual() ||
			out->desktop_access[0].everyone != QOO_NOTHING) return true;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (out->desktop_access[0].of[i].who) return true;
	}
	return qoo_home_has_windows(out);
}

/* There are as many as can be remembered: forget the one who has been gone for
 * the longest, of those about whom nobody has said anything; or else of those who
 * have asked to come in and were not answered. (They can ask again. Whoever waits at the
 * door now does not lose their place there: the question about them is still up.) */
static bool make_room(struct qoo_server *server) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if ((who->level == qoo_level_chosen(server, false) || who->level == QOO_ALL) && !who->admin &&
				!who->account[0] && !has_home_contents(who) && qoo_person_exceptions(who) == 0 &&
				!who->nkeeps && !who->asked && !qoo_gives_named(who) &&
				!qoo_access_saved(server, who->name) && qoo_person_forget(who)) {
			return true;
		}
	}
	wl_list_for_each(who, &server->people, link) {
		if (who->entry == QOO_ENTRY_ASKED && !who->asked && qoo_person_forget(who)) {
			return true;
		}
	}
	return false;
}

/* Somebody with that name: the one who was here, or a new one. NULL: that is
 * no name, or there are too many. */
struct qoo_person *qoo_person_known(struct qoo_server *server, const char *name, bool owner) {
	char clean[sizeof(((struct qoo_person *)0)->name)];
	qoo_person_clean(clean, sizeof(clean), name);
	struct qoo_person *who = clean[0] ? qoo_person_by_name(server, clean) : NULL;
	if (who || !clean[0]) {
		return who;
	}
	int n = 0;
	wl_list_for_each(who, &server->people, link) {
		n += who->stays;
	}
	if (n >= QOO_MAX_PEOPLE && !make_room(server) && !(owner && n < QOO_PEOPLE_SLOTS)) {
		return NULL;
	}
	who = qoo_person_new(server, clean);
	who->level = qoo_level_chosen(server, false);
	who->stays = true;
	qoo_people_save(server);
	return who;
}

/* Forget somebody who is not here. */
bool qoo_person_forget(struct qoo_person *who) {
	struct qoo_server *server = who->server;
	if (!who->stays || who->owner || qoo_person_cursor(who) || qoo_audience_of(who) ||
			qoo_homes_stuck(server)) {
		return false;
	}
	char name[sizeof(who->name)];
	snprintf(name, sizeof(name), "%s", who->name);
	if (who->asked) {
		qoo_notify_dismiss(server, who->asked);
	}
	uint32_t id = who->id;
	qoo_often_forget(server, who);
	qoo_home_forget(who);
	who->stays = false;
	qoo_person_gone(who);
	qoo_reopen_forgotten(server, id);
	qoo_people_save(server);
	qoo_access_renamed(server, name, NULL);
	qoo_kept_save(server);
	qoo_gives_save(server);
	qoo_panel_update(server);
	return true;
}

/* ---- what they may do ----------------------------------------------------- */

/* In general. */
void qoo_person_level(struct qoo_person *who, enum qoo_level level) {
	qoo_access_before(who->server);
	who->level = level;
	qoo_people_save(who->server);
	qoo_access_after(who->server);
}

/* An agent has just been lent a cursor: to do that, or to `view` only. */
void qoo_person_lent(struct qoo_person *who, enum qoo_level level, bool view) {
	who->level = view ? QOO_SEE : level;
	who->most = view ? QOO_SEE : QOO_ALL;
}

/* Is it known whose machine this is? (Only with a sign-in.) */
bool qoo_people_owned(struct qoo_server *server) {
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who->owner) {
			return true;
		}
	}
	return false;
}

/* The one whose machine it is, or who is at the main screen, which is then only
 * theirs to join: an admin for good, whatever another admin says. */
bool qoo_person_head(struct qoo_person *who) {
	return who->owner || who->vouched || (who->seat == 1 && qoo_people_owned(who->server));
}

/* What somebody is called, wherever that is read. (Whoever is at the main screen has no
 * more than a number until somebody gives them a name. Where that screen is the owner's,
 * and theirs alone, the number would say nothing.) */
const char *qoo_person_called(struct qoo_person *who) {
	return who->seat == 1 && qoo_people_owned(who->server) &&
		who->name[strspn(who->name, "0123456789")] == '\0' ? "Main screen" : who->name;
}

const char *qoo_cursor_called(struct qoo_cursor *cursor) {
	return cursor->who && cursor->who->seat ? qoo_person_called(cursor->who) : cursor->name;
}

static void set_admin(struct qoo_person *who, bool admin) {
	qoo_access_before(who->server);
	who->admin = admin;
	qoo_notify_people(who->server, NULL);
	qoo_access_after(who->server);
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &who->server->toplevels, link) {
		if (qoo_access_said(&toplevel->access, who->id) || qoo_access_said(&toplevel->shared, who->id)) {
			qoo_toplevel_refresh_focus(toplevel); // (its title says so, or does no longer)
		}
	}
}

/* Whoever has that place at the main screen is the owner of this machine, by a browser:
 * an admin while they are there, whatever was said of somebody else who had that number.
 * That is not kept: the next one there may be anybody. */
void qoo_person_vouched(struct qoo_person *who, bool here) {
	if (!who || who->vouched == here || (here && (!who->seat || who->agent || who->outside))) {
		return;
	}
	who->vouched = here;
	bool admin = here || seat_admin(who->server, who->seat);
	if (who->admin != admin) {
		set_admin(who, admin);
	}
}

/* Make somebody an admin, or not one. There is always one left here: false, when
 * this is the last. */
bool qoo_person_admin(struct qoo_person *who, bool admin) {
	if (admin ? who->outside : qoo_person_head(who)) {
		return false;
	} else if (who->vouched) {
		return true; // (they are, and it is not to be kept for others)
	}
	int others = 0;
	struct qoo_person *other;
	wl_list_for_each(other, &who->server->people, link) {
		others += other != who && other->admin && qoo_person_cursor(other);
	}
	if (!admin && who->admin && others == 0 && qoo_person_cursor(who)) {
		return false;
	}
	set_admin(who, admin && !who->agent && who->entry == QOO_ENTRY_IN);
	if (who->account[0]) { // (of anybody else it is not certain, the next time)
		qoo_people_save(who->server);
	}
	seat_save(who->server, who->seat, who->admin ? "admin" : "plain");
	return who->admin == admin;
}

/* Is it an admin's? (None at all: that is the control socket, or qoo.) */
bool qoo_cursor_admin(struct qoo_cursor *cursor) {
	return !cursor || !cursor->who || cursor->who->admin;
}

/* They have another name or colour from now on, wherever that is shown. */
void qoo_person_like(struct qoo_person *who, const char *name, const float color[4]) {
	char was[sizeof(who->name)];
	snprintf(was, sizeof(was), "%s", who->name);
	if (name) {
		qoo_text_copy(who->name, sizeof(who->name), name);
	}
	memcpy(who->color, color, sizeof(who->color));
	if (who->stays) {
		qoo_people_save(who->server);
		if (strcmp(was, who->name)) { // (what was said of them is kept by name)
			qoo_access_renamed(who->server, was, who->name);
			qoo_kept_save(who->server);
			qoo_gives_save(who->server);
		}
	}
}

/* Another name for somebody, here or not. (Nothing at all is none: they keep theirs.) False:
 * somebody else who is known is called that. */
bool qoo_person_rename(struct qoo_person *who, const char *name) {
	char clean[sizeof(who->name)];
	qoo_person_clean(clean, sizeof(clean), name);
	if (!clean[0] && qoo_person_named(who)) {
		return true; // A blank cursor label would give the account the cursor's number.
	}
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	if (cursor) {
		return qoo_cursor_set_name(cursor, name);
	}
	struct qoo_person *known = qoo_person_by_name(who->server, clean);
	if (clean[0] && !known) {
		qoo_person_like(who, clean, who->color);
		qoo_panel_update(who->server);
	}
	return !known || known == who;
}

/* ---- the control socket ---------------------------------------------------- */

#define THEIRS "this machine is theirs: they are an admin, and stay one"
#define ADMINS_MAY "they are an admin, and may do everything (see: person ID admin off)"

static void write_person(struct qoo_person *who, FILE *out) {
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	struct qoo_grant *grant = cursor ? qoo_grant_for_cursor(who->server, cursor->id) : NULL;
	fprintf(out, "{\"id\":%u,\"name\":", who->id);
	qoo_json_string(out, who->name);
	fputs(",\"called\":", out); // (as it is read on the screen: for other programs that show it)
	qoo_json_string(out, qoo_person_called(who));
	fprintf(out, ",\"color\":\"#%02x%02x%02x\",\"agent\":%s,\"admin\":%s,\"owner\":%s,"
		"\"most\":\"%s\",\"opens\":%s,\"known\":%s,\"named\":%s,", (int)(who->color[0] * 255),
		(int)(who->color[1] * 255), (int)(who->color[2] * 255),
		who->agent ? "true" : "false", who->admin ? "true" : "false", who->owner ? "true" : "false",
		qoo_level_name(who->most), qoo_has(who->level, QOO_OPEN) ? "true" : "false",
		who->stays ? "true" : "false", qoo_person_named(who) ? "true" : "false");
	qoo_level_write(out, who->level, false);
	fputs(",\"gives\":", out);
	if (qoo_access_none(&who->gives)) {
		fputs("null", out);
	} else {
		qoo_access_write(out, &who->gives);
	}
	fprintf(out, ",\"sends\":\"%s\",\"shortcuts\":\"%s\"", who->sends_open ? "open" : "box",
		qoo_shortcut_style_name(who->shortcuts));
	fputs(",\"layouts\":", out);
	qoo_json_string(out, who->layouts);
	fputs(",\"kept\":", out);
	for (int i = 0; i < who->nkeeps; i++) {
		fputs(i ? "," : "{", out);
		qoo_json_string(out, who->keep[i].screen);
		const char *open = ":[";
		for (int d = 0; d < QOO_MAX_DESKTOPS; d++) { // (of the ordinary ones)
			if (who->keep[i].on & 1u << d) {
				fprintf(out, "%s%d", open, d + 1);
				open = ",";
			}
		}
		fputs(open[0] == ':' ? ":[]" : "]", out);
	}
	fputs(who->nkeeps ? "}" : "null", out);
	qoo_signin_write(who, out);
	fputs(",\"audience\":", out);
	uint32_t audience = qoo_audience_of(who);
	fprintf(out, audience ? "%u" : "null", audience);
	if (!cursor) {
		fputs(",\"here\":false,\"cursor\":null}", out);
		return;
	}
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	fprintf(out, ",\"here\":true,\"cursor\":%u,\"share\":", cursor->id);
	fprintf(out, grant ? "%u" : "null", grant ? grant->id : 0);
	if (qoo_own_touch(cursor)) fputs(",\"touch\":true", out);
	if (grant && !grant->guest) {
		fprintf(out, ",\"paused\":%s,\"doing\":", grant->paused ? "true" : "false");
		qoo_grant_write_doing(out, grant);
	}
	if (output) {
		char name[48];
		qoo_desktop_label(output, desktop, name, sizeof(name));
		/* (Is that a desktop that whoever comes in next may be on, whoever
		 * that is? Not if it is closed to somebody, for whatever reason: it may
		 * be them. An agent does not come in that way, nor does a guest.) */
		struct qoo_access *access = qoo_desktop_access(output, desktop);
		bool open = !output->desktop_owner[desktop] && (access && access->everyone ?
			access->everyone : qoo_level_chosen(who->server, false)) > QOO_NOTHING;
		struct qoo_person *any;
		wl_list_for_each(any, &who->server->people, link) {
			open = open && (any->agent || any->outside ||
				qoo_level_on(any, output, desktop, NULL) > QOO_NOTHING);
		}
		fprintf(out, ",\"desktop_open\":%s", open ? "true" : "false");
		fputs(",\"output\":", out);
		qoo_home_location(out, output);
		fprintf(out, ",\"desktop\":%d,\"desktop_name\":", desktop + 1);
		qoo_json_string(out, name);
		fputc('}', out);
	} else {
		fputs(",\"output\":null,\"desktop\":null}", out);
	}
}

void qoo_people_write(struct qoo_server *server, FILE *out) {
	fprintf(out, "{\"ok\":true,\"new\":\"%s\",\"people\":[",
		qoo_signin_open(server) ? "in" : "ask");
	struct qoo_person *who;
	bool first = true;
	wl_list_for_each(who, &server->people, link) {
		if (who->seat && !qoo_person_cursor(who)) {
			continue; // (a number, and nobody who has it)
		}
		fputs(first ? "" : ",", out);
		first = false;
		write_person(who, out);
	}
	fputs("]}", out);
}

#define USAGE "usage: person new NAME | person named NAME | person signed [owner] ACCOUNT LOGIN NAME | " \
	"person viewer NAME | " \
	"person ID|everyone window WINDOW LEVEL | " \
	"person ID|everyone desktop OUTPUT N LEVEL | person ID level LEVEL | " \
	"person ID|everyone shared WINDOW LEVEL | person ID gives ID|everyone LEVEL | person ID gives now | " \
	"person ID sends box|open | person ID shortcuts qoo|mac|default | " \
	"person ID layouts us,gr|default | " \
	"person ID admin on|off | person ID opens on|off | person ID enter on|off | person ID forget  (LEVEL: see, move, type, close, " \
	"open, with a + between; or nothing, box, all, default, or use, which is see+type+open)"

/* Why not, or NULL when it is done and answered. */
const char *qoo_person_command(struct qoo_server *server, char *rest, FILE *out) {
	char *which = qoo_next_word(&rest);
	struct qoo_person *who = NULL;
	if (!strcmp(which, "new") || !strcmp(which, "named") || !strcmp(which, "signed")) {
		const char *why = NULL;
		if (!strcmp(which, "signed")) {
			who = qoo_person_signed(server, rest, &why);
		} else if (!strcmp(which, "named")) {
			who = qoo_person_make(server, rest, &why);
		} else {
			char clean[sizeof(who->name)];
			qoo_person_clean(clean, sizeof(clean), rest);
			if (!clean[0]) return QOO_NO_NAME;
			who = qoo_person_known(server, clean, false);
			why = "Too many people are known here. In Qooers, one who is not here can be forgotten.";
		}
		if (!who) {
			return why;
		}
		fputs("{\"ok\":true,\"person\":", out);
		write_person(who, out);
		fputc('}', out);
		return NULL;
	}
	if (!strcmp(which, "viewer")) { // (said by the door, before that program is started)
		if (!qoo_viewer_owner(server, qoo_next_word(&rest))) return "a viewer has no such name";
		fputs("{\"ok\":true}", out);
		return NULL;
	}
	bool all = !strcmp(which, "everyone");
	who = all ? NULL : qoo_person_by_id(server, (uint32_t)strtoul(which, NULL, 10));
	if (!all && !who) {
		return which[0] ? "there is nobody with that number (see people)" : USAGE;
	}
	uint32_t id = who ? who->id : 0;
	char *what = qoo_next_word(&rest);
	if (!strcmp(what, "window")) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		int level = qoo_level_by_name(qoo_next_word(&rest));
		if (!toplevel || !toplevel->mapped) {
			return "no such window";
		} else if (level < 0) {
			return USAGE;
		} else if (who && who->admin && level) {
			return ADMINS_MAY;
		} else if (!qoo_window_say(toplevel, id, (enum qoo_level)level)) {
			return QOO_WINDOW_FULL;
		}
	} else if (!strcmp(what, "desktop")) {
		struct qoo_output *output = qoo_place_by_name(server, qoo_next_word(&rest));
		int desktop = atoi(qoo_next_word(&rest)) - 1;
		int level = qoo_level_by_name(qoo_next_word(&rest));
		if (!output || desktop < 0 || desktop >= output->ndesktops || level < 0) {
			return output && level >= 0 ? "no such desktop" : USAGE;
		} else if (who && who->admin && level) {
			return ADMINS_MAY;
		}
		const char *why = qoo_desktop_change(output, desktop, who, (enum qoo_level)level);
		if (why) return why;
	} else if (!strcmp(what, "shared")) { // (as whoever has opened it would say it)
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(server, (uint32_t)atoi(qoo_next_word(&rest)));
		int level = qoo_level_by_name(qoo_next_word(&rest));
		if (!toplevel || !toplevel->mapped || toplevel != qoo_window_whole(toplevel)) {
			return "no such window";
		} else if (level < 0) {
			return USAGE;
		} else if (!qoo_window_share(toplevel, id, (enum qoo_level)level)) {
			return QOO_WINDOW_FULL;
		}
	} else if (who && !strcmp(what, "gives")) {
		char *whom = qoo_next_word(&rest);
		if (!strcmp(whom, "now")) {
			fprintf(out, "{\"ok\":true,\"windows\":%d}", qoo_person_give_now(who));
			return NULL;
		}
		bool to_all = !strcmp(whom, "everyone");
		struct qoo_person *to = to_all ? NULL :
			qoo_person_by_id(server, (uint32_t)strtoul(whom, NULL, 10));
		int level = qoo_level_by_name(qoo_next_word(&rest));
		if ((!to_all && !to) || level < 0) {
			return USAGE;
		} else if (!qoo_person_give(who, to ? to->id : 0, (enum qoo_level)level)) {
			return QOO_WINDOW_FULL;
		}
	} else if (who && !strcmp(what, "sends")) { // (from their Home to a desktop for all)
		char *how = qoo_next_word(&rest);
		if (strcmp(how, "box") && strcmp(how, "open")) {
			return USAGE;
		}
		qoo_person_sends(who, !strcmp(how, "open"));
	} else if (who && !strcmp(what, "shortcuts")) { // (what their own keyboard has)
		int style = qoo_shortcut_style_by_name(qoo_next_word(&rest));
		if (style < 0) {
			return USAGE;
		}
		qoo_person_shortcuts(who, (enum qoo_shortcut_style)style);
	} else if (who && !strcmp(what, "layouts")) { // (what is on it, if that is on another computer)
		char *words = qoo_next_word(&rest);
		if (!words[0]) {
			return USAGE;
		}
		const char *why = qoo_layouts_of_person(who, strcmp(words, "default") ? words : NULL);
		if (why) return why;
	} else if (who && !strcmp(what, "level")) {
		int level = qoo_level_by_name(qoo_next_word(&rest));
		if (level <= QOO_UNSAID) {
			return USAGE;
		}
		qoo_person_level(who, (enum qoo_level)level);
	} else if (who && !strcmp(what, "admin")) {
		char *how = qoo_next_word(&rest);
		if (strcmp(how, "on") && strcmp(how, "off")) {
			return USAGE;
		} else if (!qoo_person_admin(who, !strcmp(how, "on"))) {
			return who->agent ? "an agent is never an admin" :
				who->outside ? "a guest is never an admin" : qoo_person_head(who) ? THEIRS :
				who->entry != QOO_ENTRY_IN ? "they have not been let in" :
				"there has to be one admin here";
		}
	} else if (who && !strcmp(what, "enter")) {
		char *how = qoo_next_word(&rest);
		if (strcmp(how, "on") && strcmp(how, "off")) {
			return USAGE;
		} else if (!who->account[0] || qoo_person_named(who)) {
			return "that is for somebody who signs in";
		}
		if (!qoo_person_enter(who, !strcmp(how, "on") ? QOO_ENTRY_IN : QOO_ENTRY_OUT)) {
			return qoo_person_head(who) ? THEIRS : "there has to be one admin here";
		}
	} else if (who && !strcmp(what, "opens")) {
		char *how = qoo_next_word(&rest);
		if (strcmp(how, "on") && strcmp(how, "off")) {
			return USAGE;
		}
		qoo_person_level(who, !strcmp(how, "on") ? who->level | QOO_OPEN :
			who->level & ~(QOO_OPEN & ~QOO_NOTHING));
	} else if (who && !strcmp(what, "forget")) {
		if (!qoo_person_forget(who)) {
			return who->owner ? THEIRS : qoo_homes_stuck(who->server) ? QOO_HOMES_STUCK :
				"they are here, or are not known by name";
		}
	} else {
		return USAGE;
	}
	fputs("{\"ok\":true}", out);
	return NULL;
}

void qoo_people_init(struct qoo_server *server) {
	wl_list_init(&server->people);
	people_load(server);
	qoo_kept_load(server);
	qoo_gives_load(server);
	qoo_person_keyboards_load(server);
}
