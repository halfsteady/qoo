/*
 * Who may do what with which window.
 *
 * It is the same for people and for agents: a window is not there for them, or is a
 * grey box, or they see it; and then they may move (and resize) it, click and type in
 * it, and close it, each for itself. It can be said for a person, for a desktop and
 * for a window; for one of them by name, or for everybody. What is nearest to the
 * window counts:
 *
 *   what was said of this person and this window
 *   what they have opened themselves: all, where they may open apps
 *   what was said of this window, for everybody
 *   what was said of this person on this desktop
 *   what was said of this desktop, for everybody
 *   what this person may do in general
 *
 * Where nothing was said of the window by an admin, whoever has opened it says what others
 * may do with it, for everybody or for one of them by name (`shared`). That takes away from
 * what they may do there; all it can add is that somebody who may type there may also move
 * and close this one. What it is to begin with, each of them says for all that they open
 * (`gives`); it goes with the window from then on.
 *
 * So a box is a box, also of what they have opened there before that was said.
 * To open apps is said of a desktop, or of a person in general, which counts where
 * nothing was said of the desktop: those are theirs then, though they may do no more
 * than look at the others. What comes of a window that they were let use, where they may open
 * none, is theirs because that is said of it as it comes (toplevel.c).
 *
 * An admin may do everything, whatever was said: of everybody, or of them
 * before they were one (which counts again once they are none, and until then
 * nothing more can be said of them). A dialog goes
 * with the window it belongs to. Somebody who only looks (a loan "to look
 * only") never gets further than seeing. And there are outsiders: those who
 * were let in to see something in particular. What is opened for everybody is
 * not opened to them, though what is closed to everybody is; and so it is with a
 * dialog, which can show a good deal more than its window (all files there are).
 *
 * It goes by the person, and not by what they are called or by the number of
 * their cursor, which the next one may be given: a new loan starts afresh.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "qoo.h"

/* The words for them, also in what is kept. The first six are for most of what is said:
 * "use" is to see it, to click and type, and to open apps there. Any others are added to
 * the last of those that is in it, with a "+": "see+move", "use+move". */
static const struct {
	const char *word;
	enum qoo_level level;
} names[] = {{"default", QOO_UNSAID}, {"nothing", QOO_NOTHING}, {"box", QOO_BOX},
	{"see", QOO_SEE}, {"use", QOO_USE | QOO_OPEN}, {"all", QOO_ALL}, {"move", QOO_MOVE},
	{"type", QOO_USE}, {"close", QOO_CLOSE}, {"open", QOO_OPEN}};
#define NAMES ((int)(sizeof(names) / sizeof(names[0])))

static int base_of(enum qoo_level level) {
	int base = 0;
	for (int i = 1; i < 6; i++) {
		base = qoo_has(level, names[i].level) ? i : base;
	}
	return base;
}

const char *qoo_level_name(enum qoo_level level) {
	static char joined[QOO_ALL + 1][32]; // (each is made once, and stays)
	int base = base_of(level);
	if (names[base].level == level) {
		return names[base].word;
	}
	char *name = joined[level & QOO_ALL];
	if (!name[0]) {
		int n = snprintf(name, sizeof(joined[0]), "%s", names[base].word);
		for (int i = 6; i < NAMES; i++) {
			if (qoo_has(level, names[i].level) && !qoo_has(names[base].level, names[i].level)) {
				n += snprintf(name + n, sizeof(joined[0]) - (size_t)n, "+%s", names[i].word);
			}
		}
	}
	return name;
}

/* By its name; -1: it is none. */
int qoo_level_by_name(const char *name) {
	int level = 0;
	do {
		size_t n = strcspn(name, "+");
		int i = 0;
		while (i < NAMES && (strlen(names[i].word) != n || strncmp(names[i].word, name, n))) {
			i++;
		}
		if (i == NAMES || (i == 0 && (level || name[n]))) {
			return -1;
		}
		level |= names[i].level;
		name += n;
	} while (*name++);
	return level;
}

/* ---- what was said -------------------------------------------------------- */

static enum qoo_level said(const struct qoo_access *access, uint32_t who, bool parent,
		bool *limited) {
	if (!who) {
		return access->everyone;
	}
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (access->of[i].who == who) {
			if (limited) *limited = access->of[i].limited &&
				(parent || access->of[i].level == access->of[i].inherited);
			return parent ? access->of[i].inherited : access->of[i].level;
		}
	}
	return QOO_UNSAID;
}

enum qoo_level qoo_access_said(const struct qoo_access *access, uint32_t who) {
	return said(access, who, false, NULL);
}

/* Of everybody, with no `who`. False: there are too many already. */
static bool say(struct qoo_access *access, uint32_t who, enum qoo_level level,
		enum qoo_level inherited, bool limited) {
	if (!who) {
		access->everyone = level;
		access->limited = limited;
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
		access->of[slot].inherited = inherited;
		access->of[slot].limited = limited;
	}
	return level == QOO_UNSAID || slot >= 0;
}

bool qoo_access_say(struct qoo_access *access, uint32_t who, enum qoo_level level) {
	return say(access, who, level, level, false);
}

bool qoo_access_limit(struct qoo_access *access, uint32_t who, enum qoo_level level) {
	enum qoo_level was = qoo_access_said(access, who);
	return (was && !(was & ~level)) ||
		say(access, who, was ? was & level : level, was ? was & level : level, true);
}

/* A late activation can change who opened it. Remove what came from
 * the first cursor, without lifting a limit from an earlier match. */
void qoo_access_keep_limits(struct qoo_access *access) {
	if (!access->limited) access->everyone = QOO_UNSAID;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (!access->of[i].limited) access->of[i].who = 0;
		else access->of[i].level = access->of[i].inherited;
	}
}

bool qoo_access_none(const struct qoo_access *access) {
	bool none = access->everyone == QOO_UNSAID;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		none = none && !access->of[i].who;
	}
	return none;
}

/* Is anything said there that counts? What was said of somebody who is an admin by
 * now does not, for as long as they are one. */
bool qoo_access_counts(struct qoo_server *server, const struct qoo_access *access) {
	bool any = access->everyone != QOO_UNSAID;
	for (int i = 0; i < QOO_MAX_ACCESS && !any; i++) {
		struct qoo_person *who = access->of[i].who ?
			qoo_person_by_id(server, access->of[i].who) : NULL;
		any = access->of[i].who && !(who && who->admin);
	}
	return any;
}

/* ---- what follows from it ------------------------------------------------- */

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

/* To open apps is something for a desktop. Of a window it says nothing, and goes with
 * using it: so "use" and "all" are the same there as anywhere. */
static enum qoo_level of_window(enum qoo_level level) {
	return qoo_has(level, QOO_USE) ? level | QOO_OPEN : level & ~(QOO_OPEN & ~QOO_NOTHING);
}

static enum qoo_level at_most(struct qoo_person *who, enum qoo_level level) {
	return level & who->most;
}

/* A dialog goes with the window it belongs to: that is the one that is shared. */
struct qoo_toplevel *qoo_window_whole(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *parent;
	for (int depth = 0; depth < 16 && (parent = qoo_toplevel_parent(toplevel)); depth++) {
		toplevel = parent;
	}
	return toplevel;
}

/* How far whoever has opened it lets somebody: what they said of them, or else of all.
 * (Unsaid: nothing, or it is their own.) */
enum qoo_level qoo_window_lets(struct qoo_person *who, struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *whole = qoo_window_whole(toplevel);
	enum qoo_level level = qoo_access_said(&whole->shared, who->id);
	level = level ? level : whole->shared.everyone;
	return whole->opened_by == who->id ? QOO_UNSAID : of_window(level);
}

/* What somebody may do there, and with that. (Whoever may type in it can have it end by
 * that: so they can be let close it, or put it elsewhere, whether or not they may do that
 * with everything else there.) */
static enum qoo_level could(enum qoo_level level) {
	return qoo_has(level, QOO_USE) ? level | QOO_MOVE | QOO_CLOSE : level;
}

static enum qoo_level as_shared(struct qoo_person *who, struct qoo_toplevel *toplevel,
		enum qoo_level level, enum qoo_why *why) {
	enum qoo_level lets = qoo_window_lets(who, toplevel);
	enum qoo_level now = lets ? at_most(who, could(level) & lets) : level;
	*why = now != level ? QOO_WHY_SHARED : *why;
	return now;
}

/* What was said for everybody, as far as that goes for them. */
static enum qoo_level for_all(struct qoo_person *who, enum qoo_level level) {
	if (who->admin) {
		return QOO_UNSAID;
	} else if (!who->outside || !(level & ~who->level)) {
		return level;
	}
	/* (What it opens is not opened to them; what it closes is closed.) */
	return who->level & ~level ? level & who->level : QOO_UNSAID;
}

/* ---- kept to a desktop, for a while ----------------------------------------- */

/* It is said once, of the person: these are where they may be, and all others are
 * closed, whatever else is said of those; also ones that are not there yet, and
 * those of a screen that is plugged in later. So there is nothing to put back
 * when it is over. */

/* Which of a screen's ordinary desktops that is, or goes with. */
static int ordinary(struct qoo_output *output, int desktop) {
	int n = -1;
	for (int d = 0; d <= desktop && d < output->ndesktops; d++) {
		n += !output->desktop_owner[d];
	}
	return n > 0 ? n : 0;
}

static struct qoo_keep *keep_on(struct qoo_person *who, const char *screen) {
	for (int i = 0; i < who->nkeeps; i++) {
		if (!strcmp(who->keep[i].screen, screen)) {
			return &who->keep[i];
		}
	}
	return NULL;
}

/* Is somebody off that one because they are being kept to another? */
bool qoo_kept_off(struct qoo_person *who, struct qoo_output *output, int desktop) {
	if (who->admin || !who->nkeeps || !output || desktop < 0) {
		return false;
	}
	struct qoo_keep *keep = keep_on(who, output->wlr_output->name);
	return !keep || !(keep->on & 1u << ordinary(output, desktop));
}

/* To that one (as well, if they are being kept to others already). */
void qoo_kept_to(struct qoo_person *who, struct qoo_output *output, int desktop) {
	if (output->home) return; // only monitors go in the public list
	struct qoo_keep *keep = keep_on(who, output->wlr_output->name);
	if (!keep && who->nkeeps < QOO_MAX_KEEPS) {
		keep = &who->keep[who->nkeeps++];
		*keep = (struct qoo_keep){0};
		snprintf(keep->screen, sizeof(keep->screen), "%s", output->wlr_output->name);
	}
	if (keep) { // (more screens than that: they are closed)
		keep->on |= 1u << ordinary(output, desktop);
	}
	qoo_kept_save(who->server);
}

void qoo_kept_no_more(struct qoo_person *who) {
	who->nkeeps = 0;
	qoo_kept_save(who->server);
}

/* An ordinary desktop is put in at `index`, or taken away from there. */
void qoo_kept_renumber(struct qoo_output *output, int index, int by) {
	int at = 0;
	for (int d = 0; d < index; d++) {
		at += !output->desktop_owner[d];
	}
	struct qoo_person *who;
	wl_list_for_each(who, &output->server->people, link) {
		struct qoo_keep *keep = keep_on(who, output->wlr_output->name);
		if (keep) {
			uint32_t before = keep->on & ((1u << at) - 1);
			keep->on = before | (by > 0 ? (keep->on & ~before) << 1 :
				keep->on >> at >> 1 << at);
		}
	}
	qoo_kept_save(output->server);
}

/* "n:Alex=HEADLESS-1:2|c:2=HEADLESS-1:1+3,HDMI-A-1:0", from 1; 0: none. */
void qoo_kept_save(struct qoo_server *server) {
	char *text = NULL;
	size_t size;
	FILE *out = open_memstream(&text, &size);
	if (!out) {
		return;
	}
	bool any = false;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (!who->nkeeps || !(who->seat || who->stays)) {
			continue;
		}
		fputs(any ? "|" : "", out);
		if (who->seat) {
			fprintf(out, "c:%u=", who->seat);
		} else {
			fprintf(out, "n:%s=", who->name);
		}
		for (int i = 0; i < who->nkeeps; i++) {
			fprintf(out, "%s%s:", i ? "," : "", who->keep[i].screen);
			const char *plus = "";
			for (int d = 0; d < 32; d++) {
				if (who->keep[i].on & 1u << d) {
					fprintf(out, "%s%d", plus, d + 1);
					plus = "+";
				}
			}
			fputs(plus[0] ? "" : "0", out);
		}
		any = true;
	}
	const char *saved = qoo_setting_get(server, "kept");
	if (fclose(out) == 0 && text && strcmp(saved ? saved : "", text)) {
		qoo_setting_set(server, "kept", any ? text : NULL);
	}
	free(text);
}

/* All of it, or -1. */
static int number(const char *text) {
	size_t n = strspn(text, "0123456789");
	return n > 0 && n < 4 && !text[n] ? atoi(text) : -1;
}

/* (What cannot be read there, in a file that was damaged or written by hand, lets
 * nobody onto anything: they were being kept, and are, until it is said that they
 * are no longer.) */
void qoo_kept_load(struct qoo_server *server) {
	const char *saved = qoo_setting_get(server, "kept");
	char *copy = saved ? strdup(saved) : NULL, *rest = copy, *said;
	while ((said = strsep(&rest, "|"))) {
		char *screens = strchr(said, '='), *one;
		if (screens) {
			*screens++ = '\0';
		}
		int seat = !strncmp(said, "c:", 2) ? number(said + 2) : 0;
		struct qoo_person *who = !strncmp(said, "n:", 2) ?
			qoo_person_by_name(server, said + 2) :
			seat > 0 ? qoo_person_at(server, (uint32_t)seat) : NULL;
		while (who && (one = strsep(&screens, ","))) {
			char *desktops = strrchr(one, ':');
			if (!desktops || desktops == one || who->nkeeps >= QOO_MAX_KEEPS) {
				continue;
			}
			*desktops++ = '\0';
			if (qoo_home_name(one)) continue;
			struct qoo_keep *keep = &who->keep[who->nkeeps++];
			*keep = (struct qoo_keep){0};
			snprintf(keep->screen, sizeof(keep->screen), "%s", one);
			for (char *n; (n = strsep(&desktops, "+"));) {
				int d = number(n);
				keep->on |= d > 0 && d <= QOO_MAX_DESKTOPS ? 1u << (d - 1) : 0;
			}
		}
		if (who && !who->nkeeps) {
			who->keep[who->nkeeps++] = (struct qoo_keep){.screen = "?"}; // (no screen's name)
		}
	}
	free(copy);
}

/* ---- what they may do ------------------------------------------------------ */

/* (By what was said, also of an admin: a window that opens elsewhere takes it along.) */
static enum qoo_level desktop_level(struct qoo_person *who, const struct qoo_access *access,
		enum qoo_why *why) {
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

/* What somebody may do with what is on a desktop, unless something else was
 * said of a window there. */
enum qoo_level qoo_level_on(struct qoo_person *who, struct qoo_output *output,
		int desktop, enum qoo_why *why) {
	enum qoo_why spare;
	why = why ? why : &spare;
	if (who->admin) {
		*why = QOO_WHY_ADMIN;
		return at_most(who, QOO_ALL);
	}
	if (qoo_kept_off(who, output, desktop)) {
		*why = QOO_WHY_KEPT;
		return QOO_NOTHING;
	}
	if (output && output->home) {
		struct qoo_person *owner = qoo_home_owner(output);
		*why = QOO_WHY_DESKTOP;
		if (!owner || who->outside) return QOO_NOTHING;
		if (who->agent) {
			struct qoo_cursor *c = qoo_person_cursor(who);
			return c && c->fence == output ? at_most(who, who->level) : QOO_NOTHING;
		}
		if (who == owner) return QOO_ALL;
	}
	return desktop_level(who, qoo_desktop_access(output, desktop), why);
}

/* What was said of the ordinary desktops of a screen that is not here, for the windows
 * that wait for it. */
struct qoo_away {
	struct qoo_away *next;
	char screen[32];
	struct qoo_access desktop[QOO_MAX_DESKTOPS];
};

static bool read_desktops(struct qoo_server *server, const char *screen, int first,
	int count, struct qoo_access *access);

static struct qoo_away *away_of(struct qoo_server *server, const char *screen) {
	struct qoo_away *away = server->away;
	while (away && strcmp(away->screen, screen)) {
		away = away->next;
	}
	return away;
}

/* A screen goes, and its windows wait elsewhere for it. */
void qoo_access_away(struct qoo_output *output) {
	struct qoo_server *server = output->server;
	const char *name = output->wlr_output->name;
	/* (Not of those that no window waits for any more.) */
	for (struct qoo_away **at = &server->away; *at;) {
		bool waits = false;
		struct qoo_toplevel *toplevel;
		wl_list_for_each(toplevel, &server->toplevels, link) {
			waits = waits || !strcmp(toplevel->home.screen, (*at)->screen);
		}
		if (waits && strcmp((*at)->screen, name)) {
			at = &(*at)->next;
			continue;
		}
		struct qoo_away *gone = *at;
		*at = gone->next;
		free(gone);
	}
	struct qoo_away *away = calloc(1, sizeof(*away));
	if (!away) {
		return; // (what is kept of it is read, then)
	}
	snprintf(away->screen, sizeof(away->screen), "%s", name);
	for (int d = 0, n = 0; d < output->ndesktops; d++) {
		if (!output->desktop_owner[d]) {
			away->desktop[n++] = output->desktop_access[d];
		}
	}
	away->next = server->away;
	server->away = away;
}

/* What was said of the desktop whose word counts for a window. One that is on every
 * desktop is not on any of them. One that is only here until its screen is back was not
 * put here by anybody: what was said of where it belongs goes on counting. */
struct qoo_access *qoo_window_around(struct qoo_toplevel *toplevel) {
	const char *screen = toplevel->home.screen;
	if (toplevel->output && toplevel->output->home) {
		return qoo_desktop_access(toplevel->output, toplevel->desktop);
	} else if (toplevel->sticky) {
		return NULL;
	} else if (!screen[0]) {
		return qoo_desktop_access(toplevel->output, toplevel->desktop);
	}
	int number = toplevel->home.desktop;
	struct qoo_output *off = qoo_output_by_name(toplevel->server, screen);
	if (off) { // (only switched off: what is said of it can still change)
		return qoo_desktop_access(off, qoo_ordinary_desktop(off, number));
	}
	struct qoo_away *away = away_of(toplevel->server, screen);
	if (!away && (away = calloc(1, sizeof(*away)))) { // (it was not here in this run)
		snprintf(away->screen, sizeof(away->screen), "%s", screen);
		read_desktops(toplevel->server, screen, 0, QOO_MAX_DESKTOPS, away->desktop);
		away->next = toplevel->server->away;
		toplevel->server->away = away;
	}
	return away && number >= 0 && number < QOO_MAX_DESKTOPS ? &away->desktop[number] : NULL;
}

static enum qoo_level level_around(struct qoo_person *who, struct qoo_toplevel *toplevel,
		enum qoo_why *why) {
	enum qoo_why spare;
	why = why ? why : &spare;
	const char *screen = toplevel->home.screen;
	if (toplevel->output && toplevel->output->home) {
		return qoo_level_on(who, toplevel->output, toplevel->desktop, why);
	}
	if (toplevel->sticky || !screen[0] || who->admin) {
		return qoo_level_on(who, toplevel->sticky || screen[0] ? NULL : toplevel->output,
			toplevel->desktop, why);
	}
	if (who->nkeeps) {
		struct qoo_keep *keep = keep_on(who, screen);
		int number = toplevel->home.desktop;
		if (!keep || number < 0 || number >= QOO_MAX_DESKTOPS || !(keep->on & 1u << number)) {
			*why = QOO_WHY_KEPT;
			return QOO_NOTHING;
		}
	}
	return desktop_level(who, qoo_window_around(toplevel), why);
}

/* May they open apps where this is the level, for that reason? */
static bool may_open(struct qoo_person *who, enum qoo_level level, enum qoo_why why) {
	return qoo_has(level, QOO_OPEN);
}

/* Have they opened it, where that makes it theirs? */
bool qoo_window_own(struct qoo_person *who, struct qoo_toplevel *toplevel) {
	enum qoo_why why;
	enum qoo_level level = level_around(who, toplevel, &why);
	return toplevel->opened_by == who->id && may_open(who, level, why);
}

/* (`bare`: whatever they are let do by whoever has opened it.) */
static enum qoo_level level_of(struct qoo_person *who, struct qoo_toplevel *toplevel,
		enum qoo_why *why, bool bare) {
	enum qoo_why spare;
	why = why ? why : &spare;
	enum qoo_level level = QOO_UNSAID, all = QOO_UNSAID, most = QOO_ALL;
	enum qoo_level ceiling = QOO_ALL;
	int depth = 0;
	if (who->admin) {
		*why = QOO_WHY_ADMIN;
		return at_most(who, QOO_ALL);
	}
	if (toplevel->output && toplevel->output->home &&
			qoo_level_on(who, toplevel->output, toplevel->desktop, why) <= QOO_NOTHING) {
		return QOO_NOTHING;
	}
	for (struct qoo_toplevel *at = toplevel; at && depth < 16;
			at = qoo_toplevel_parent(at), depth++) {
		bool limited = false;
		level = said(&at->access, who->id, at != toplevel, &limited);
		if (limited && level) {
			most &= level;
			level = QOO_UNSAID;
		}
		*why = QOO_WHY_WINDOW;
		if (!level && qoo_window_own(who, at)) {
			/* (A dialog that came of what they did is theirs for as long as they may use
			 * the window it belongs to. After that it is no way into that one.) */
			struct qoo_toplevel *of = qoo_toplevel_parent(at);
			enum qoo_level there = of ? level_of(who, of, why, bare) : QOO_ALL;
			if (!qoo_has(there, QOO_USE)) {
				return there & most;
			}
			level = QOO_ALL;
			*why = QOO_WHY_OPENED;
		}
		if (level && (at == toplevel || !who->outside)) {
			if (level & ~most) {
				*why = QOO_WHY_WINDOW;
				level &= most;
			}
			return at_most(who, level);
		}
		most &= level ? level : QOO_ALL; // (what its window is not, it is not)
		if (!all) {
			enum qoo_level everyone = for_all(who, at->access.everyone);
			if (!at->access.limited) all = everyone;
			else if (everyone) ceiling &= everyone;
		}
	}
	*why = QOO_WHY_WINDOW_ALL;
	level = all ? at_most(who, all) : level_around(who, toplevel, why);
	if (!all) {
		level = bare ? at_most(who, could(level)) : as_shared(who, toplevel, level, why);
	}
	if (level & ~ceiling) {
		*why = QOO_WHY_WINDOW_ALL;
		level &= ceiling;
	}
	if (level & ~most) {
		*why = QOO_WHY_WINDOW;
		level &= most;
	}
	return level;
}

/* What somebody may do with a window, and why. */
enum qoo_level qoo_level_of(struct qoo_person *who, struct qoo_toplevel *toplevel,
		enum qoo_why *why) {
	return of_window(level_of(who, toplevel, why, false));
}

/* And the most that whoever has opened it can let them do. */
enum qoo_level qoo_level_could(struct qoo_person *who, struct qoo_toplevel *toplevel) {
	return of_window(level_of(who, toplevel, NULL, true));
}

/* What everybody may do with it of whom nothing was said anywhere: what an admin has said of
 * it, or what may be done there and whoever has opened it lets them. */
enum qoo_level qoo_level_everyone(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *whole = qoo_window_whole(toplevel);
	struct qoo_access *around = qoo_window_around(whole);
	enum qoo_level level = around && around->everyone ? around->everyone :
		qoo_level_chosen(toplevel->server, false);
	if (whole->access.everyone && !whole->access.limited) {
		return of_window(whole->access.everyone);
	}
	level = whole->shared.everyone ? could(level) & whole->shared.everyone : level;
	return of_window(whole->access.everyone ? level & whole->access.everyone : level);
}

/* Only ordinary windows, with no parent. Of what was said there, what holds somebody
 * back is kept: more than they have anyway would be a grant, and so would a personal
 * exception above the rule for everybody, even on an open desktop. What came back as
 * a limit stays one, whatever they may do around it just now. */
void qoo_window_limits(struct qoo_toplevel *w, struct qoo_access *limits) {
	if (qoo_access_none(&w->access)) return;
	/* (On a desktop of somebody's own nobody else may do anything. What was said of the
	 * window still holds when it is sent to one that is for all.) */
	bool home = w->output && w->output->home;
	struct qoo_access *desk = home ? NULL : qoo_window_around(w);
	enum qoo_level usual = of_window(desk && desk->everyone ? desk->everyone :
		qoo_level_chosen(w->server, false));
	enum qoo_level all = w->access.everyone;
	if (all && (w->access.limited || usual & ~all)) qoo_access_limit(limits, 0, all);
	struct { struct qoo_person *who; enum qoo_level level; bool grant; } own[QOO_MAX_ACCESS];
	int n = 0;
	struct qoo_person *who;
	wl_list_for_each(who, &w->server->people, link) {
		bool opened = qoo_window_own(who, w), limited = false;
		enum qoo_why spare;
		enum qoo_level base = of_window(opened ? at_most(who, QOO_ALL) :
			home ? desktop_level(who, NULL, &spare) : level_around(who, w, NULL));
		enum qoo_level group = opened ? QOO_UNSAID : for_all(who, all);
		enum qoo_level level = said(&w->access, who->id, true, &limited);
		/* (What came back as a limit does not keep the rule for everybody off them.) */
		if ((!level || limited) && group && base & ~group && (!level || level & ~group)) {
			qoo_access_limit(limits, 0, group);
		}
		if (level && (limited || base & ~level) && n < QOO_MAX_ACCESS) {
			own[n].who = who;
			own[n].level = level;
			own[n++].grant = !limited && group && level & ~group;
		}
	}
	/* (Where the rule for everybody is not kept, as it holds nobody else back, an
	 * exception to it is all that says what they may not do.) */
	for (int i = 0; i < n; i++) {
		if (!own[i].grant || !limits->everyone) {
			qoo_access_limit(limits, own[i].who->id, own[i].level);
		}
	}
}

bool qoo_may(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
		enum qoo_level level) {
	/* (And of what is in a picture of their own, what is there.) */
	return !cursor || ((!cursor->guest || cursor->own || qoo_audience_has(cursor->server,
		cursor->guest, toplevel)) && qoo_has(qoo_level_of(cursor->who, toplevel, NULL), level));
}

bool qoo_may_use(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	return qoo_may(cursor, toplevel, QOO_USE);
}

/* Is there anything they may do with it, other than look? */
bool qoo_may_touch(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel) {
	return qoo_may(cursor, toplevel, QOO_USE) || qoo_may(cursor, toplevel, QOO_MOVE) ||
		qoo_may(cursor, toplevel, QOO_CLOSE);
}

/* May it open apps where it is? (One who may do no more than look opens
 * nothing, unless they may use what they open themselves.) */
bool qoo_may_open(struct qoo_cursor *cursor) {
	if (!cursor || !cursor->who) {
		return true;
	}
	struct qoo_output *output = NULL;
	int desktop = qoo_cursor_desktop(cursor, &output);
	return qoo_may_open_on(cursor->who, output, desktop);
}

bool qoo_may_open_on(struct qoo_person *who, struct qoo_output *output, int desktop) {
	enum qoo_why why;
	enum qoo_level level = qoo_level_on(who, output, desktop, &why);
	return may_open(who, level, why);
}

/* Is there anything that is not this cursor's to use, as things are in
 * general? (Notifications, and other programs' bars, go by that.) */
bool qoo_held(struct qoo_cursor *cursor) {
	return cursor && cursor->who && !cursor->who->admin &&
		!qoo_has(at_most(cursor->who, cursor->who->level), QOO_USE);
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
		qoo_widget_person(cursor, false);
		qoo_launcher_obey(cursor);
		qoo_primary_obey(cursor);
		struct qoo_toplevel *focus = cursor->focus;
		struct qoo_layer *layer = cursor->layer_focus;
		bool typing = focus && !qoo_may_use(cursor, focus);
		bool in_layer = layer && !qoo_may_use_layer(cursor, layer);
		bool holding = cursor->grabbed && !qoo_may(cursor, cursor->grabbed, QOO_MOVE);
		if (!typing && !in_layer && !holding && !pressed_on_other(cursor)) {
			continue;
		}
		qoo_grant_narrowed(server, cursor->id); // (a drag or a text under way ends)
		cursor->snap = QOO_TILE_NONE; // (what it was moving stays where it is)
		cursor->trails = false;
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
	bool less = who->had && who->had[0].level &
		~at_most(who, who->admin ? QOO_ALL : who->level);
	for (int i = 1; who->had && who->had[i].window; i++) {
		struct qoo_toplevel *toplevel =
			qoo_toplevel_by_id(who->server, who->had[i].window);
		less = less || (toplevel && who->had[i].level & ~qoo_level_of(who, toplevel, NULL));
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
	qoo_widgets_obey(server);
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	qoo_panel_update(server);
}

static bool window_say(struct qoo_toplevel *toplevel, uint32_t who,
		enum qoo_level level, enum qoo_level inherited, bool limited) {
	level = of_window(level);
	inherited = of_window(inherited);
	qoo_access_before(toplevel->server);
	bool done = say(&toplevel->access, who, level, inherited, limited);
	if (done && level == inherited) qoo_reopen_access_changed(toplevel);
	qoo_access_after(toplevel->server);
	qoo_toplevel_refresh_focus(toplevel); // (its title says so)
	return done;
}

/* False: there are too many already, or they are an admin. */
bool qoo_window_say(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level) {
	struct qoo_person *of = who ? qoo_person_by_id(toplevel->server, who) : NULL;
	return !(of && of->admin && level) && window_say(toplevel, who, level, level, false);
}

/* The question was about just this one. Leave even an earlier restriction
 * on its dialogs in force, also for those that have yet to open. */
bool qoo_window_allow_one(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level) {
	bool limited = false;
	enum qoo_level inherited = said(&toplevel->access, who, true, &limited);
	return who && window_say(toplevel, who, level, inherited, limited);
}

/* ---- what they share ------------------------------------------------------- */

/* May they say who else may use it? It is theirs, and no agent's or visitor's. (An admin
 * may of every window: that is qoo_window_say.) */
bool qoo_window_sharer(struct qoo_person *who, struct qoo_toplevel *toplevel) {
	return who && !who->agent && !who->outside && who->entry == QOO_ENTRY_IN &&
		toplevel == qoo_window_whole(toplevel) && qoo_window_own(who, toplevel);
}

static bool same(const struct qoo_access *a, const struct qoo_access *b) {
	bool so = a->everyone == b->everyone;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		so = so && (!a->of[i].who || qoo_access_said(b, a->of[i].who) == a->of[i].level) &&
			(!b->of[i].who || qoo_access_said(a, b->of[i].who) == b->of[i].level);
	}
	return so;
}

/* What whoever has opened it shares of all that they open. */
static struct qoo_access gives_of(struct qoo_toplevel *toplevel) {
	struct qoo_person *owner = toplevel->opened_by ?
		qoo_person_by_id(toplevel->server, toplevel->opened_by) : NULL;
	return owner ? owner->gives : (struct qoo_access){0};
}

static bool not_as_opened(struct qoo_toplevel *toplevel) {
	return toplevel->shared.everyone != gives_of(toplevel).everyone;
}

/* Has everybody something else of it than of what they open today, without a word about it?
 * (They have changed that since, and what was open keeps what it had.) */
bool qoo_window_older(struct qoo_toplevel *toplevel) {
	return !toplevel->share_said && not_as_opened(toplevel);
}

/* With that one, or with everybody. False: there are too many already. */
bool qoo_window_share(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level) {
	level = of_window(level);
	if (who && who == toplevel->opened_by) {
		return true; // (it is theirs, whatever is said)
	}
	qoo_access_before(toplevel->server);
	bool done = qoo_access_say(&toplevel->shared, who, level);
	if (done) {
		if (!who) toplevel->share_said = not_as_opened(toplevel);
		toplevel->boxed = false;
		qoo_reopen_access_changed(toplevel);
	}
	qoo_access_after(toplevel->server);
	qoo_toplevel_refresh_focus(toplevel); // (its title says so)
	return done;
}

/* What one of them has said of it, as an admin or as whoever has opened it. */
enum qoo_level qoo_window_said(struct qoo_person *by, struct qoo_toplevel *toplevel, uint32_t who) {
	enum qoo_level level = by->admin ? qoo_access_said(&toplevel->access, who) : QOO_UNSAID;
	return level || !qoo_window_sharer(by, toplevel) ? level : qoo_access_said(&toplevel->shared, who);
}

/* Would anybody have something else if this were what is said of it by admins? */
static bool matters(struct qoo_toplevel *toplevel, const struct qoo_access *access) {
	struct qoo_access was = toplevel->access;
	bool other = false;
	struct qoo_person *who;
	wl_list_for_each(who, &toplevel->server->people, link) {
		enum qoo_level now = qoo_level_of(who, toplevel, NULL);
		toplevel->access = *access;
		other = other || now != qoo_level_of(who, toplevel, NULL);
		toplevel->access = was;
	}
	enum qoo_level all = qoo_level_everyone(toplevel);
	toplevel->access = *access;
	other = other || all != qoo_level_everyone(toplevel);
	toplevel->access = was;
	return other;
}

/* And they say this. What an admin says of what they have opened themselves is said as its
 * owner, which is so again when it is opened another time; and as an admin too only where
 * that is not enough, as it is more than somebody may do there. (Of an agent or a guest
 * nothing is kept: that is an admin's to say, as ever.) False: as above. */
static bool admin_let(struct qoo_person *by, struct qoo_toplevel *toplevel, uint32_t who,
		enum qoo_level level) {
	struct qoo_server *server = toplevel->server;
	struct qoo_person *of = who ? qoo_person_by_id(server, who) : NULL;
	level = of_window(level);
	if (!qoo_window_sharer(by, toplevel) || (of && (of->admin || of->agent || of->outside))) {
		return !(of && of->admin && level) && qoo_access_say(&toplevel->access, who, level);
	}
	struct qoo_access shared = toplevel->shared, access = toplevel->access;
	bool done = qoo_access_say(&toplevel->shared, who, level);
	qoo_access_say(&toplevel->access, who, QOO_UNSAID);
	struct qoo_access as_admin = toplevel->access;
	bool room = qoo_access_say(&as_admin, who, level);
	/* (For everybody, that would come before what they have said of single people.) */
	for (int i = 0; i < QOO_MAX_ACCESS && !who; i++) {
		uint32_t one = shared.of[i].who;
		if (one && !qoo_access_said(&as_admin, one)) {
			room = qoo_access_say(&as_admin, one, shared.of[i].level) && room;
		}
	}
	if (done && level && matters(toplevel, &as_admin)) {
		done = room;
		toplevel->access = as_admin;
	}
	if (!done) {
		toplevel->shared = shared;
		toplevel->access = access;
	} else {
		if (!who) toplevel->share_said = not_as_opened(toplevel);
		toplevel->boxed = false;
	}
	return done;
}

bool qoo_window_let(struct qoo_person *by, struct qoo_toplevel *toplevel, uint32_t who,
		enum qoo_level level) {
	if (!by->admin) return qoo_window_share(toplevel, who, level);
	qoo_access_before(toplevel->server);
	bool done = admin_let(by, toplevel, who, level);
	if (done) qoo_reopen_access_changed(toplevel);
	qoo_access_after(toplevel->server);
	qoo_toplevel_refresh_focus(toplevel);
	return done;
}

/* Stop sharing or go back to the usual rule. Clear the exceptions with
 * the same authority as for one switch, then save and show only the result. */
bool qoo_window_let_all(struct qoo_person *by, struct qoo_toplevel *toplevel,
		enum qoo_level level) {
	if (!by->admin) {
		struct qoo_access all = {.everyone = level};
		qoo_window_share_like(toplevel, &all);
		return true;
	}
	struct qoo_server *server = toplevel->server;
	qoo_access_before(server);
	bool done = admin_let(by, toplevel, 0, level);
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (qoo_window_said(by, toplevel, who->id)) {
			admin_let(by, toplevel, who->id, QOO_UNSAID);
		}
	}
	qoo_reopen_access_changed(toplevel);
	qoo_access_after(server);
	qoo_toplevel_refresh_focus(toplevel);
	return done;
}

static void share_as(struct qoo_toplevel *toplevel, const struct qoo_access *like, bool said,
		bool boxed) {
	struct qoo_access as = *like; // (it may be of the one that is changed)
	qoo_access_say(&as, toplevel->opened_by, QOO_UNSAID);
	if (toplevel->mapped) qoo_access_before(toplevel->server);
	toplevel->shared = as;
	toplevel->share_said = said && not_as_opened(toplevel);
	toplevel->boxed = boxed;
	if (!toplevel->mapped) return;
	qoo_reopen_access_changed(toplevel);
	qoo_access_after(toplevel->server);
	qoo_toplevel_refresh_focus(toplevel);
}

/* As it is said there, all of it. */
void qoo_window_share_like(struct qoo_toplevel *toplevel, const struct qoo_access *like) {
	share_as(toplevel, like, true, false);
}

/* The same, but they have not said it of this window. */
void qoo_window_share_unsaid(struct qoo_toplevel *toplevel, const struct qoo_access *like, bool boxed) {
	if (boxed) toplevel->before_box = gives_of(toplevel); // (what it was in another run is not known)
	share_as(toplevel, like, false, boxed);
}

/* On a desktop of somebody's own only those have it who may come there. What was said of the
 * others is not so there, and of those it is no more than they may do on it. */
static void told_at_home(struct qoo_toplevel *toplevel, struct qoo_access *told) {
	struct qoo_output *home = toplevel->output;
	if (!qoo_home_shared(home)) {
		*told = (struct qoo_access){0};
		return;
	}
	if (told->everyone > QOO_NOTHING && home->desktop_access[0].everyone <= QOO_NOTHING) {
		told->everyone = QOO_UNSAID;
	}
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		struct qoo_person *who = told->of[i].who ?
			qoo_person_by_id(toplevel->server, told->of[i].who) : NULL;
		if (who && qoo_desktop_open_to_person(home, 0, who)) {
			told->of[i].level = qoo_level_of(who, toplevel, NULL);
		} else {
			told->of[i].who = 0;
		}
	}
}

/* What is out of the ordinary with it, for its title: what was said by admins, and by
 * whoever has opened it if that is not so of all they open. */
static void told_anywhere(struct qoo_toplevel *toplevel, struct qoo_access *told) {
	*told = toplevel->access;
	struct qoo_person *owner = qoo_person_by_id(toplevel->server, toplevel->opened_by);
	if (!owner || same(&toplevel->shared, &owner->gives)) {
		return;
	}
	told->everyone = told->everyone ? told->everyone : toplevel->shared.everyone;
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		uint32_t who = toplevel->shared.of[i].who;
		if (who && !qoo_access_said(told, who)) {
			qoo_access_say(told, who, toplevel->shared.of[i].level);
		}
	}
}

void qoo_window_told(struct qoo_toplevel *toplevel, struct qoo_access *told) {
	told_anywhere(toplevel, told);
	if (toplevel->output && toplevel->output->home) {
		told_at_home(toplevel, told);
	}
}

/* Do they keep something of it from anybody? */
bool qoo_window_kept_back(struct qoo_toplevel *toplevel) {
	const struct qoo_access *shared = &qoo_window_whole(toplevel)->shared;
	bool back = shared->everyone && !qoo_has(shared->everyone, QOO_SEE);
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		back = back || (shared->of[i].who && !qoo_has(shared->of[i].level, QOO_SEE));
	}
	return back;
}

/* (The titles of what they have open say what is not as with the rest.) */
static void tell_titles(struct qoo_person *owner) {
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &owner->server->toplevels, link) {
		if (toplevel->mapped && toplevel->opened_by == owner->id) {
			qoo_toplevel_refresh_focus(toplevel);
		}
	}
}

/* ---- out of their own desktop ---------------------------------------------- */

/* Can it leave its owner's Home as a grey box? Not if they have said what everybody may do
 * with it, or an admin has: that goes on counting where it comes to. (Nor a dialog whose window went
 * before it, and is shared by now.) */
bool qoo_window_can_box(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *whole = qoo_window_whole(toplevel);
	struct qoo_person *owner = toplevel->output && toplevel->output->home ?
		qoo_home_owner(toplevel->output) : NULL;
	return owner && owner->id == whole->opened_by && whole->output == toplevel->output &&
		!whole->share_said && (!whole->access.everyone || whole->access.limited);
}

/* And does it, if nothing is said of this one? */
bool qoo_window_box_first(struct qoo_toplevel *toplevel) {
	return qoo_window_can_box(toplevel) && !qoo_home_owner(toplevel->output)->sends_open;
}

/* What others would have of it on a desktop for all, by what its owner says. */
enum qoo_level qoo_window_goes_as(struct qoo_toplevel *toplevel) {
	const struct qoo_toplevel *whole = qoo_window_whole(toplevel);
	enum qoo_level level = whole->access.everyone && !whole->access.limited ?
		whole->access.everyone : whole->shared.everyone;
	level = level ? level : QOO_ALL;
	return qoo_window_box_first(toplevel) ? level & QOO_BOX : level;
}

static void box(struct qoo_toplevel *toplevel, const struct qoo_access *as) {
	/* (It can be one already, at home, for a dialog that went before it.) */
	struct qoo_access was = toplevel->boxed ? toplevel->before_box : toplevel->shared;
	qoo_window_share_unsaid(toplevel, as, true);
	toplevel->before_box = was;
}

/* It is about to go to a desktop for all. There others see that something is there, until
 * its owner says more. What they had said of one person counts there too, and whoever has
 * less than that of it has no more by this. */
void qoo_window_left_home(struct qoo_toplevel *toplevel, bool first) {
	if (!first || !qoo_window_can_box(toplevel)) return;
	struct qoo_toplevel *whole = qoo_window_whole(toplevel);
	const struct qoo_access *has = &whole->shared, *gives = &qoo_home_owner(toplevel->output)->gives;
	struct qoo_access as = {.everyone = has->everyone ? has->everyone & QOO_BOX : QOO_BOX};
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		uint32_t who = has->of[i].who;
		enum qoo_level level = has->of[i].level;
		if (who && (!(level & ~QOO_BOX) || level != qoo_access_said(gives, who))) {
			qoo_access_say(&as, who, level);
		}
	}
	box(whole, &as);
	if (whole != toplevel) box(toplevel, &as); // (should it be let go by that)
}

/* It is at Home again, and nothing was said of it on the way: it is as it was. (Not while a
 * dialog of it is still elsewhere, or it is the dialog and the window is.) */
void qoo_window_back_home(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *whole = qoo_window_whole(toplevel), *each;
	struct qoo_person *owner = toplevel->output && toplevel->output->home ?
		qoo_home_owner(toplevel->output) : NULL;
	if (!owner || owner->id != whole->opened_by || !whole->boxed) return;
	wl_list_for_each(each, &toplevel->server->toplevels, link) {
		if (qoo_window_whole(each) == whole && each->output != toplevel->output) return;
	}
	wl_list_for_each(each, &toplevel->server->toplevels, link) {
		if (each->boxed && qoo_window_whole(each) == whole) {
			qoo_window_share_unsaid(each, &each->before_box, false);
		}
	}
}

/* A dialog has been closed: that may have been all of a window that was still elsewhere. (Not
 * when an app only lets go of one. It could take it back, and that would show it.) */
void qoo_windows_back_home(struct qoo_server *server) {
	struct qoo_toplevel *each;
	wl_list_for_each(each, &server->toplevels, link) {
		if (each->boxed && each->output && each->output->home) qoo_window_back_home(each);
	}
}

/* Is something else said of single people than what others have of it on a desktop for all? */
bool qoo_window_mixed(struct qoo_toplevel *toplevel) {
	struct qoo_toplevel *whole = qoo_window_whole(toplevel);
	struct qoo_access gives = gives_of(whole);
	bool first = qoo_window_box_first(toplevel);
	enum qoo_level all = qoo_window_goes_as(toplevel);
	struct qoo_person *who;
	wl_list_for_each(who, &toplevel->server->people, link) {
		if (who->admin || who->id == whole->opened_by) continue;
		enum qoo_level said = qoo_access_said(&whole->access, who->id);
		if (!said) {
			said = qoo_access_said(&whole->shared, who->id);
			if (first && (said & ~QOO_BOX) && said == qoo_access_said(&gives, who->id)) said = QOO_UNSAID;
		}
		if (said && said != all) return true;
	}
	return false;
}

void qoo_person_sends(struct qoo_person *owner, bool open) {
	owner->sends_open = open;
	qoo_gives_save(owner->server);
}

/* It is theirs from now on (0: nobody's), and was that one's before. What they let others do
 * with all that they open is so for this one; or what was said of it, if it is theirs still. */
void qoo_window_opened(struct qoo_toplevel *toplevel, uint32_t by, uint32_t was) {
	toplevel->opened_by = by;
	if (by != was) {
		struct qoo_person *who = by ? qoo_person_by_id(toplevel->server, by) : NULL;
		toplevel->shared = who ? who->gives : (struct qoo_access){0};
		toplevel->share_said = toplevel->boxed = false;
	}
}

/* What they open from now on is for others to do that with, or for that one. False: there are
 * too many already. */
bool qoo_person_give(struct qoo_person *owner, uint32_t who, enum qoo_level level) {
	bool done = who == owner->id || qoo_access_say(&owner->gives, who, of_window(level));
	qoo_gives_save(owner->server);
	/* What is open keeps what it had, also when it is opened again: that has to be said now.
	 * (One of them saves the offers for all.) */
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &owner->server->toplevels, link) {
		if (toplevel->mapped && toplevel->reopen_id[0] && toplevel->opened_by == owner->id) {
			qoo_reopen_access_changed(toplevel);
			break;
		}
	}
	tell_titles(owner);
	return done;
}

/* Count just the settings that Apply would replace. An admin's rules
 * stay in place. A window with no sharing settings needs no warning. */
int qoo_sharing_exceptions(struct qoo_person *owner) {
	int count = 0;
	struct qoo_toplevel *window;
	wl_list_for_each(window, &owner->server->toplevels, link) {
		if (window->mapped && qoo_window_sharer(owner, window) &&
				!qoo_access_none(&window->shared) && !same(&window->shared, &owner->gives)) {
			count++;
		}
	}
	return count;
}

/* And what they have open is so, too. How many that are. (Not what an admin has said
 * something else of: there it is their word that counts, and it stays.) */
int qoo_person_give_now(struct qoo_person *owner) {
	int n = 0;
	qoo_access_before(owner->server);
	struct qoo_toplevel *toplevel, *remember = NULL;
	wl_list_for_each(toplevel, &owner->server->toplevels, link) {
		if (toplevel->mapped && qoo_window_sharer(owner, toplevel)) {
			toplevel->shared = owner->gives;
			toplevel->share_said = toplevel->boxed = false;
			if (toplevel->reopen_id[0]) remember = toplevel;
			n++;
		}
	}
	/* One remembered window saves the offers for all of them. */
	if (remember) qoo_reopen_access_changed(remember);
	qoo_access_after(owner->server);
	tell_titles(owner);
	return n;
}

/* Is there something they share by themselves, or that is said of them in what others do? */
bool qoo_gives_named(struct qoo_person *who) {
	struct qoo_person *each;
	wl_list_for_each(each, &who->server->people, link) {
		if (qoo_access_said(&each->gives, who->id)) {
			return true;
		}
	}
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &who->server->toplevels, link) {
		if (toplevel->mapped && qoo_access_said(&toplevel->shared, who->id)) {
			return true;
		}
	}
	return !qoo_access_none(&who->gives);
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
			qoo_access_say(&toplevel->shared, who, QOO_UNSAID);
		qoo_access_say(&toplevel->before_box, who, QOO_UNSAID);
	}
	struct qoo_person *other;
	wl_list_for_each(other, &server->people, link) {
		qoo_access_say(&other->gives, who, QOO_UNSAID);
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->homes, link) {
		qoo_access_say(&output->desktop_access[0], who, QOO_UNSAID);
	}
	wl_list_for_each(output, &server->outputs, link) {
		for (int d = 0; d < QOO_MAX_DESKTOPS; d++) {
			qoo_access_say(&output->desktop_access[d], who, QOO_UNSAID);
		}
	}
}

/* ---- keeping it ------------------------------------------------------------ */

/* What somebody who is known for longer than they are here is called where things are
 * kept: "c:2" for the one with that cursor at the main screen, "n:Name". */
void qoo_person_key(FILE *out, struct qoo_person *who) {
	if (who->seat) {
		fprintf(out, "c:%u", who->seat);
	} else {
		fprintf(out, "n:%s", who->name);
	}
}

struct qoo_person *qoo_person_of_key(struct qoo_server *server, const char *key) {
	int seat = !strncmp(key, "c:", 2) ? number(key + 2) : 0;
	return !strncmp(key, "n:", 2) && key[2] ? qoo_person_by_name(server, key + 2) :
		seat > 0 ? qoo_person_at(server, (uint32_t)seat) : NULL;
}

/* What was said of one thing: "*=see,c:2=nothing". False: nothing that is kept. */
bool qoo_access_keep(struct qoo_server *server, FILE *out, const struct qoo_access *access) {
	bool any = access->everyone != QOO_UNSAID;
	if (any) {
		fprintf(out, "*=%s", qoo_level_name(access->everyone));
	}
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		struct qoo_person *who = access->of[i].who ?
			qoo_person_by_id(server, access->of[i].who) : NULL;
		if (!who || !(who->seat || who->stays)) {
			continue;
		}
		fputs(any ? "," : "", out);
		qoo_person_key(out, who);
		fprintf(out, "=%s", qoo_level_name(access->of[i].level));
		any = true;
	}
	return any;
}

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
		fputs(first ? "" : "|", out);
		first = false;
		any |= qoo_access_keep(server, out, &output->desktop_access[d]);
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

/* Is that one of those in what is kept under such a key? */
static bool kept_there(struct qoo_server *server, const char *key, const char *its) {
	size_t n = strlen(its);
	for (int i = 0; i < server->nkv; i++) {
		const char *value = server->kv[i].value, *at = value;
		bool this = !strncmp(server->kv[i].key, key, strlen(key));
		for (; this && (at = strstr(at, its)); at++) {
			if ((at == value || at[-1] == '|' || at[-1] == ',') &&
					(its[n - 1] == '=' || !at[n] || strchr("|,", at[n]))) {
				return true;
			}
		}
	}
	return false;
}

/* Was something said of them by name on any desktop, also of a screen that is not
 * here just now? */
bool qoo_access_saved(struct qoo_server *server, const char *name) {
	char its[64];
	snprintf(its, sizeof(its), "n:%s=", name);
	return kept_there(server, "desktop_access.", its);
}

/* Or of whoever has the cursor with that number at the main screen: or are they being
 * kept to a desktop? */
bool qoo_access_saved_at(struct qoo_server *server, uint32_t seat) {
	char its[32];
	snprintf(its, sizeof(its), "c:%u=", seat);
	if (kept_there(server, "desktop_access.", its) || kept_there(server, "kept", its)) {
		return true;
	}
	/* (As it was kept before there were people: "|2,3||".) */
	snprintf(its, sizeof(its), "%u", seat);
	return kept_there(server, "desktop_closed.", its);
}

/* Rename or forget an entry on every saved desktop, including those of
 * monitors that are not connected. The old lists hold just the numbers,
 * the others have a prefix ending in '='. */
static void update_saved(struct qoo_server *server, const char *its, const char *name) {
	bool old = !strchr(its, '=');
	const char *desktops = old ? "desktop_closed." : "desktop_access.";
	size_t n = strlen(its);
	bool save = false;
	/* Deleting a setting moves the last one into its place. */
	for (int i = server->nkv - 1; i >= 0; i--) {
		char *text = NULL, *said;
		size_t size;
		if (strncmp(server->kv[i].key, desktops, strlen(desktops)) ||
				!strstr(server->kv[i].value, its)) {
			continue;
		}
		char *copy = strdup(server->kv[i].value), *rest = copy, *row;
		FILE *out = copy ? open_memstream(&text, &size) : NULL;
		bool any = false, changed = false;
		for (int d = 0; out && (row = strsep(&rest, "|")); d++) {
			fputs(d ? "|" : "", out);
			bool first = true;
			while ((said = strsep(&row, ","))) {
				bool this = old ? !strcmp(said, its) : !strncmp(said, its, n);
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
			qoo_setting_put(server, server->kv[i].key, any ? text : NULL);
			save = true;
		}
		free(text);
		free(copy);
	}
	if (save) qoo_settings_save(server);
}

void qoo_access_renamed(struct qoo_server *server, const char *was, const char *name) {
	char its[64];
	snprintf(its, sizeof(its), "n:%s=", was);
	update_saved(server, its, name);
}

void qoo_access_removed(struct qoo_server *server, uint32_t seat) {
	char its[32];
	snprintf(its, sizeof(its), "c:%u=", seat);
	update_saved(server, its, NULL);
	snprintf(its, sizeof(its), "%u", seat);
	update_saved(server, its, NULL);
}

static bool load_one(struct qoo_server *server, struct qoo_access *access, char *said, bool old) {
	char *is = strchr(said, '=');
	int level = old ? QOO_NOTHING : is ? qoo_level_by_name(is + 1) : -1;
	if (is) *is = '\0';
	if (level <= QOO_UNSAID) return false;
	if (!strcmp(said, "*")) return qoo_access_say(access, 0, level);
	int seat = number(!old && !strncmp(said, "c:", 2) ? said + 2 : said);
	struct qoo_person *who = !strncmp(said, "n:", 2) ?
		qoo_person_by_name(server, said + 2) :
		seat > 0 ? qoo_person_at(server, seat) : NULL;
	if (!who && !strncmp(said, "n:", 2) && said[2]) {
		/* A valid row can outlive the person it was about. */
		char name[sizeof(who->name)];
		qoo_person_clean(name, sizeof(name), said + 2);
		return !strcmp(name, said + 2);
	}
	return who && qoo_access_say(access, who->id, level);
}

/* What a window was limited to in another run: no more than that, whatever else is said. */
void qoo_access_kept(struct qoo_server *server, struct qoo_access *access, char *words) {
	struct qoo_access was = {0};
	char *said;
	while ((said = strsep(&words, ","))) {
		if (*said && !load_one(server, &was, said, false)) {
			wlr_log(WLR_ERROR, "a limit of a widget is not known: %s", said);
		}
	}
	if (was.everyone) {
		qoo_access_limit(access, 0, was.everyone);
	}
	for (int i = 0; i < QOO_MAX_ACCESS; i++) {
		if (was.of[i].who) {
			qoo_access_limit(access, was.of[i].who, was.of[i].level);
		}
	}
}

/* What they shared it with in another run. (It gives nobody anything: so nothing has to be
 * held back of it, and it can be changed as before.) */
static void shared_kept(struct qoo_server *server, struct qoo_access *shared, char *words) {
	*shared = (struct qoo_access){0};
	char *said;
	bool all = true;
	while ((said = strsep(&words, ","))) {
		if (*said && !load_one(server, shared, said, false)) {
			wlr_log(WLR_ERROR, "it is not known with whom a window was shared: %s", said);
			all = false;
		}
	}
	if (!all) { // (it was a limit of some kind, whatever else is said there)
		qoo_access_say(shared, 0, QOO_NOTHING);
	}
}

void qoo_window_shared_kept(struct qoo_toplevel *toplevel, char *words, bool boxed, bool unsaid) {
	/* (Nobody is told: it is only just being put there, and whoever does that tells them.) */
	shared_kept(toplevel->server, &toplevel->shared, words);
	toplevel->boxed = boxed;
	if (boxed) toplevel->before_box = gives_of(toplevel);
	toplevel->share_said = !boxed && !unsaid && not_as_opened(toplevel);
}

/* Who shows what leaves their Home at once: their names, with a "|" between. */
static void sends_save(struct qoo_server *server) {
	char *text = NULL;
	size_t size;
	FILE *out = open_memstream(&text, &size);
	if (!out) {
		return;
	}
	bool any = false;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if ((who->seat || who->stays) && who->sends_open) {
			fputs(any ? "|" : "", out);
			qoo_person_key(out, who);
			any = true;
		}
	}
	const char *saved = qoo_setting_get(server, "sends_open");
	if (fclose(out) == 0 && text && strcmp(saved ? saved : "", text)) {
		qoo_setting_set(server, "sends_open", any ? text : NULL);
	}
	free(text);
}

/* What each of those who are known lets others do with what they open:
 * "n:Alex=*=see,c:2=nothing|c:1=*=nothing". (There is no "=" in a name.) */
void qoo_gives_save(struct qoo_server *server) {
	char *text = NULL;
	size_t size;
	FILE *out = open_memstream(&text, &size);
	if (!out) {
		return;
	}
	bool any = false;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if ((who->seat || who->stays) && !qoo_access_none(&who->gives)) {
			fputs(any ? "|" : "", out);
			qoo_person_key(out, who);
			fputc('=', out);
			qoo_access_keep(server, out, &who->gives);
			any = true;
		}
	}
	const char *saved = qoo_setting_get(server, "gives");
	if (fclose(out) == 0 && text && strcmp(saved ? saved : "", text)) {
		qoo_setting_set(server, "gives", any ? text : NULL);
	}
	free(text);
	sends_save(server);
	qoo_shortcut_styles_save(server);
	qoo_person_layouts_save(server);
}

/* (What cannot be read of somebody's gives nothing of theirs to anybody: it was a limit of
 * some kind, and they can say again what it is.) */
void qoo_gives_load(struct qoo_server *server) {
	const char *saved = qoo_setting_get(server, "sends_open");
	char *copy = saved ? strdup(saved) : NULL, *rest = copy, *of;
	while ((of = strsep(&rest, "|"))) {
		struct qoo_person *who = qoo_person_of_key(server, of);
		if (who) who->sends_open = true;
	}
	free(copy);
	saved = qoo_setting_get(server, "gives");
	copy = rest = saved ? strdup(saved) : NULL;
	while ((of = strsep(&rest, "|"))) {
		char *words = strchr(of, '='), *said;
		if (words) {
			*words++ = '\0';
		}
		struct qoo_person *who = qoo_person_of_key(server, of);
		if (!who) continue;
		bool all = words && *words;
		while ((said = strsep(&words, ","))) {
			if (*said && !load_one(server, &who->gives, said, false)) {
				wlr_log(WLR_ERROR, "what %s shares is not known: %s", who->name, said);
				all = false;
			}
		}
		if (!all) {
			qoo_access_say(&who->gives, 0, QOO_NOTHING);
		}
	}
	free(copy);
}

/* The same rules apply to a screen that is away. Read just the row
 * needed for a returning window, or every row for an attached screen. */
static bool read_desktops(struct qoo_server *server, const char *screen, int first,
		int count, struct qoo_access *access) {
	char key[96];
	snprintf(key, sizeof(key), "desktop_access.%s", screen);
	const char *saved = qoo_setting_get(server, key);
	bool old = !saved;
	if (old) {
		snprintf(key, sizeof(key), "desktop_closed.%s", screen);
		saved = qoo_setting_get(server, key);
	}
	if (!saved) return true;
	char *copy = strdup(saved), *rest = copy, *row;
	if (!copy) {
		for (int i = 0; i < count; i++) {
			access[i] = (struct qoo_access){.everyone = QOO_NOTHING};
		}
		return false;
	}
	bool ok = true;
	for (int d = 0; d < first + count && (row = strsep(&rest, "|")); d++) {
		if (d < first || !*row) continue;
		char *said;
		while ((said = strsep(&row, ","))) {
			if (!load_one(server, &access[d - first], said, old)) {
				/* A damaged row closes just this desktop. A named
				 * exception would take precedence over that limit. */
				access[d - first] = (struct qoo_access){.everyone = QOO_NOTHING};
				wlr_log(WLR_ERROR, "cannot read desktop %d of %s in %s", d + 1, screen, key);
				ok = false;
				break;
			}
		}
	}
	free(copy);
	return ok;
}

void qoo_desktop_access_load(struct qoo_output *output) {
	memset(output->desktop_access, 0, sizeof(output->desktop_access));
	read_desktops(output->server, output->wlr_output->name, 0,
		output->ndesktops, output->desktop_access);
}

/* Keep the old desktop's restrictions with a window that must open
 * elsewhere. Never extend a person's list of permitted screens. */
bool qoo_carry_desktop_limits(struct qoo_server *server, const char *screen, int number,
		struct qoo_person *owner, struct qoo_output *out, int desk, struct qoo_access *limits) {
	struct qoo_access source = {0};
	if (!read_desktops(server, screen, number, 1, &source)) return false;
	struct qoo_access *dest = qoo_desktop_access(out, desk);
	enum qoo_level usual = qoo_level_chosen(server, false);
	/* With no known destination, carry only rules for the old
	 * desktop. A person's usual access follows them already. */
	enum qoo_level before = of_window(source.everyone ? source.everyone : out ? usual : QOO_ALL);
	enum qoo_level after = of_window(dest && dest->everyone ? dest->everyone : out ? usual : QOO_ALL);
	if (after & ~before) qoo_access_limit(limits, 0, before);
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if (who == owner) continue; // they opened it on the old desktop too
		enum qoo_why why;
		enum qoo_level was = of_window(desktop_level(who, &source, &why));
		if (who->nkeeps) {
			struct qoo_keep *keep = keep_on(who, screen);
			if (!keep || !(keep->on & (1u << number))) {
				was = QOO_NOTHING;
				why = QOO_WHY_KEPT;
			}
		}
		enum qoo_level now = of_window(out ? qoo_level_on(who, out, desk, NULL) : QOO_ALL);
		if (!(now & ~was) || (!out && (why == QOO_WHY_PERSON || why == QOO_WHY_ADMIN))) continue;
		uint32_t id = why == QOO_WHY_DESKTOP_ALL ? 0 : who->id;
		if (!qoo_access_limit(limits, id, was)) return false;
	}
	return true;
}

/* ---- telling ---------------------------------------------------------------- */

/* By cursor, for programs that go by those: the ones something is open to for
 * use ("all" if that was said of everybody). */
void qoo_access_cursors(struct qoo_server *server, FILE *out,
		const struct qoo_access *access) {
	if (qoo_has(access->everyone, QOO_USE)) {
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
		if (id && qoo_has(access->of[i].level, QOO_USE)) {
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

const struct qoo_can_words qoo_cans[QOO_CANS] = {
	{QOO_SEE, "see", "See", "See", "What is in a window"},
	{QOO_MOVE, "move", "Move", "Move & resize", "Also tile, minimize and pin"},
	{QOO_USE, "type", "Type", "Click & type", "Work in the window"},
	{QOO_CLOSE, "close", "Close", "Close", "By the window’s X, a key or a menu"},
	{QOO_OPEN, "open", "Open", "Open apps", "Control the apps they open"},
	{QOO_BOX, "box", "Grey box", "Show a grey box", "Hide window contents"},
};

/* Is that one on? (A grey box is for where they see nothing else.) */
bool qoo_level_on_for(enum qoo_level level, enum qoo_can can) {
	return qoo_has(level, qoo_cans[can].level) && !(can == QOO_CAN_BOX && level >= QOO_SEE);
}

/* The ones there are to switch, whatever is on: each stays in its place under the pointer.
 * (To open apps is not something for a window.) */
int qoo_cans_of(bool window, enum qoo_can which[QOO_CANS]) {
	int n = 0;
	for (int can = 0; can < QOO_CANS; can++) {
		if (!(can == QOO_CAN_OPEN && window)) {
			which[n++] = (enum qoo_can)can;
		}
	}
	return n;
}

/* With that one switched. What needs to be seen brings that along, and goes with it. A
 * box is in place of it, in one go: in between there would be nothing, and who finds
 * nothing on a desktop is taken off it. */
enum qoo_level qoo_level_switch(enum qoo_level level, enum qoo_can can) {
	enum qoo_level open = level & QOO_OPEN;
	if (!qoo_level_on_for(level, can)) {
		return can == QOO_CAN_BOX ? QOO_BOX | open : level | qoo_cans[can].level;
	}
	return can == QOO_CAN_SEE || can == QOO_CAN_BOX ? QOO_NOTHING | open :
		(level & ~qoo_cans[can].level) | (qoo_cans[can].level & (can == QOO_CAN_OPEN ?
			QOO_NOTHING : QOO_SEE));
}

/* As in terms_switch: a loan must at least let the agent see windows
 * or open apps of its own. */
const char *qoo_agent_never(enum qoo_level level, enum qoo_can can) {
	return can == QOO_CAN_OPEN && level < QOO_SEE ?
		"Turn on See before turning off Open" : NULL;
}

/* Why that cannot be switched for them, if it cannot. */
const char *qoo_can_never(struct qoo_person *who, enum qoo_can can, bool window) {
	return !who ? NULL :
		who->outside && qoo_has(who->most, QOO_USE) && (can == QOO_CAN_OPEN ||
			!qoo_has(who->most, qoo_cans[can].level)) ? "A guest only clicks and types" :
		!qoo_has(who->most, qoo_cans[can].level) ?
			(who->agent ? "This agent can look only" : "This guest can look only") :
		who->seat && (can == QOO_CAN_BOX || (window && can == QOO_CAN_SEE)) ?
		"The main screen looks the same to all" : NULL;
}

/* For programs: `level` is one of the words there have always been, the last that is in it;
 * and `can` is all of it. */
void qoo_level_write(FILE *out, enum qoo_level level, bool window) {
	fprintf(out, "\"level\":\"%s\",\"can\":[", names[base_of(level)].word);
	const char *comma = "";
	for (int can = 0; can < QOO_CANS; can++) {
		if (qoo_level_on_for(level, (enum qoo_can)can) && !(can == QOO_CAN_OPEN && window)) {
			fprintf(out, "%s\"%s\"", comma, qoo_cans[can].name);
			comma = ",";
		}
	}
	fputc(']', out);
}

/* All of it, as short as it goes. */
const char *qoo_level_short(enum qoo_level level) {
	bool open = qoo_has(level, QOO_OPEN);
	if (level < QOO_SEE) {
		return level >= QOO_BOX ? open ? "Box, own apps" : "Grey box" :
			open ? "Own apps only" : "Nothing";
	}
	static const char *const words[] = {"Look only", "Move", "Type", "All but close", "Close",
		"Move, close", "Type, close", "Everything"};
	int which = qoo_has(level, QOO_MOVE) | qoo_has(level, QOO_USE) << 1 | qoo_has(level, QOO_CLOSE) << 2;
	return which == 0 && open ? "Look, own apps" : words[which];
}

/* What that lets somebody do, in a sentence: "click and type in windows, and move and
 * resize them". `it` is what `what` is called the second time. */
void qoo_level_words(enum qoo_level level, const char *what, const char *it, char *text,
		size_t size) {
	bool move = qoo_has(level, QOO_MOVE), close = qoo_has(level, QOO_CLOSE);
	const char *frame = move && close ? "move, resize and close" :
		move ? "move and resize" : close ? "close" : NULL;
	if (qoo_has(level, QOO_MOVE | QOO_USE | QOO_CLOSE)) {
		snprintf(text, size, "control %s", what);
	} else if (level < QOO_SEE) {
		snprintf(text, size, "%s", level < QOO_BOX ? "see no windows" :
			"see grey boxes where the windows are");
	} else if (qoo_has(level, QOO_USE)) {
		snprintf(text, size, frame ? "click and type in %s, and %s %s" :
			"click and type in %s", what, frame, it);
	} else {
		snprintf(text, size, "%s %s", frame ? frame : "look at", what);
	}
}

/* The same in a word or two: "use and move it". */
static void in_short(enum qoo_level level, char *text, size_t size) {
	bool use = qoo_has(level, QOO_USE), move = qoo_has(level, QOO_MOVE),
		close = qoo_has(level, QOO_CLOSE);
	snprintf(text, size, "%s%s%s%s%s%s", use ? "use" : "", use && move ? close ? ", " : " and " : "",
		move ? "move" : "", (use || move) && close ? " and " : "", close ? "close" : "",
		use || move || close ? " it" : "look");
}

/* For a window's title: what is out of the ordinary. "" if nothing is, or if
 * there is nothing (NULL) that it could be said of. */
void qoo_access_words(struct qoo_server *server, const struct qoo_access *access,
		char *text, size_t size) {
	text[0] = '\0';
	if (!access) {
		return;
	}
	char can[40], said[96];
	size_t n = 0;
	for (int i = 0; i < QOO_MAX_ACCESS && n + 1 < size; i++) {
		struct qoo_person *who = access->of[i].who ?
			qoo_person_by_id(server, access->of[i].who) : NULL;
		if (who && !who->admin) {
			enum qoo_level level = access->of[i].level;
			in_short(level, can, sizeof(can));
			snprintf(said, sizeof(said), level < QOO_BOX ? "not %s" : level < QOO_SEE ?
				"%s sees a box" : qoo_has(level, QOO_MOVE | QOO_USE | QOO_CLOSE) ?
				"%s can do everything" : "%s can %s", who->name, can);
			n += (size_t)snprintf(text + n, size - n, "%s%s", n ? ", " : "", said);
		}
	}
	if (access->everyone && n + 1 < size) {
		in_short(access->everyone, can, sizeof(can));
		snprintf(said, sizeof(said), access->everyone < QOO_BOX ? "nobody else sees it" :
			access->everyone < QOO_SEE ? "a grey box to others" : qoo_has(access->everyone,
			QOO_MOVE | QOO_USE | QOO_CLOSE) ? "everybody can do everything" : "others can %s", can);
		snprintf(text + n, size - n, "%s%s", n ? ", " : "", said);
	}
}
