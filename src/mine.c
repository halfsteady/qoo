/*
 * "Mine": what somebody has open, on whichever desktop it is, with a live picture of each
 * window and who else may use it; what others may do with one of them; and what they may do
 * with all that is opened from now on. Admins have what everybody has open there as well.
 *
 * It is made of the same pieces as the Qooers app, which it is one with as far as pointers
 * and keys are concerned (qooers.c), and it keeps nothing either: what others may do is in
 * access.c.
 */
#include <glib.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "qooers.h"

#define MOST 256
#define PAD 7      // around the picture on a card
#define CARD_TEXT 48
#define SHORT 260 // less high than this, there are no pictures
#define AGAIN_MS 500

enum { EVERYTHING, APPS, WIDGETS };

/* ---- whose it is, and who else may use it ----------------------------------- */

static struct qoo_cursor *by_of(const struct qoo_qooers *app) {
	return app->launcher->cursor;
}

static const char *called(const struct qoo_qooers *app, struct qoo_person *who) {
	return who == by_of(app)->who ? "you" : who ? qoo_person_called(who) : "admins";
}

/* Is that something somebody has opened, and not what belongs to it, or qoo's own list of
 * widgets, or the question whether one of them may have something? */
static bool whole(struct qoo_toplevel *window) {
	return window->mapped && window == qoo_window_whole(window) &&
		!(window->hands && !window->widget) && !qoo_widget_asks(window);
}

static bool theirs(const struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_cursor *by = by_of(app);
	return whole(window) && qoo_sees(by, window) && !qoo_home_untold(by, window) &&
		(window->opened_by == by->who->id || (app->tab == TAB_ALL && qoo_cursor_admin(by)));
}

/* May they say who may use it? An admin of all of them. (Not of one that has since been
 * closed to them: the page has its title on it.) */
bool qoo_mine_may_share(struct qoo_cursor *by, struct qoo_toplevel *window) {
	return whole(window) && qoo_sees(by, window) && !qoo_home_untold(by, window) &&
		(qoo_cursor_admin(by) || qoo_window_sharer(by->who, window));
}

/* The one that is to be said something of, if it is still there and theirs to say. */
static struct qoo_toplevel *shared_window(const struct qoo_qooers *app) {
	struct qoo_toplevel *window = app->share ?
		qoo_toplevel_by_id(by_of(app)->server, app->share) : NULL;
	return window && qoo_mine_may_share(by_of(app), window) ? window : NULL;
}

/* Whom there is something to say of: not whoever has opened it, and no admin. */
static bool other(struct qoo_person *who, uint32_t owner) {
	return who->id != owner && !who->admin && who->entry == QOO_ENTRY_IN && qoo_page_somebody(who);
}

/* How far that goes: nothing, a box, to look, to use it. */
static int reach(enum qoo_level level) {
	return qoo_has(level, QOO_USE) ? 3 : qoo_has(level, QOO_SEE) ? 2 : qoo_has(level, QOO_BOX);
}

/* Who else may use it, in a few words that fit on a card. Returns how far that goes. */
static int who_words(const struct qoo_qooers *app, struct qoo_toplevel *window, char *text,
		size_t size) {
	static const char *const all[] = {"", "Everyone sees a grey box", "Everyone looks",
		"Everyone uses it"}, *const one_does[] = {"not %.24s", "%.24s sees a box",
		"%.24s looks", "%.24s uses it"};
	struct qoo_server *server = window->server;
	struct qoo_person *owner = qoo_person_by_id(server, window->opened_by), *who, *one = NULL;
	int usual = reach(qoo_level_everyone(window)), n = 0, most = 0, its = 0;
	wl_list_for_each(who, &server->people, link) {
		int is = other(who, window->opened_by) ? reach(qoo_level_of(who, window, NULL)) : usual;
		/* (A guest has what was said of them, and nothing of what is for everybody.) */
		if (is != usual && !(who->outside && is < usual)) {
			n++;
			one = who;
			its = is;
			most = is > most ? is : most;
		}
	}
	if (!usual && !n) {
		if (!owner || owner->admin) {
			qoo_text_copy(text, size, "Admins only");
		} else {
			snprintf(text, size, "%.40s and admins", owner == by_of(app)->who ? "You" : qoo_person_called(owner));
		}
	} else if (!usual && n == 1) {
		snprintf(text, size, "%.30s and %.30s", qoo_person_called(one), called(app, owner));
	} else if (!usual) {
		snprintf(text, size, "%d others and %.30s", n, called(app, owner));
	} else {
		char but[48] = "";
		if (n == 1) {
			snprintf(but, sizeof(but), one_does[its], qoo_person_called(one));
		} else if (n) {
			snprintf(but, sizeof(but), "%d exceptions", n);
		}
		snprintf(text, size, "%s%s%s", all[usual], n ? ", " : "", but);
	}
	return usual ? usual : most;
}

/* ---- all of them -------------------------------------------------------------- */

static bool found(const struct qoo_qooers *app, struct qoo_toplevel *window) {
	return qoo_page_matches(app, qoo_toplevel_title(window)) ||
		qoo_page_matches(app, qoo_page_app_of(window));
}

static int by_number(const void *a, const void *b) {
	const struct qoo_toplevel *x = *(struct qoo_toplevel *const *)a, *y = *(struct qoo_toplevel *const *)b;
	return x->id < y->id ? -1 : x->id > y->id;
}

/* Some of them, side by side. Returns where they end. */
static int add_cards(struct qoo_qooers *app, struct qoo_toplevel **some, int n, bool many, int x, int y,
		int w) {
	int across = w >= 860 && many ? 5 : w >= 620 ? 4 : w >= 460 ? 3 : 2, gap = app->narrow ? 10 : 12;
	int each = (w - (across - 1) * gap) / across, high = app->view[PANE_PAGE].height < SHORT ?
		CARD_TEXT + 6 : (each - 2 * PAD) * 56 / 100 + PAD + CARD_TEXT;
	for (int i = 0; i < n; i++) {
		struct qoo_toplevel *window = some[i];
		char id[48], words[128];
		snprintf(id, sizeof(id), "card-%u", window->id);
		int far = who_words(app, window, words, sizeof(words));
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_SHOT, DO_CARD, id, qoo_toplevel_title(window),
			x + i % across * (each + gap), y + i / across * (high + gap), each, high);
		qoo_text_copy(p->note, sizeof(p->note), words);
		p->window = window->id;
		p->on = window->id == app->picked;
		p->said = window->minimized;
		p->n = far;
	}
	return y + (n + across - 1) / across * (high + gap);
}

/* All of those that go under one heading, taken out of the list. */
static int add_group(struct qoo_qooers *app, struct qoo_toplevel **all, int n, bool (*in)(
		struct qoo_toplevel *window, const void *what), const void *what, const char *name,
		struct qoo_person *who, int x, int y, int w) {
	struct qoo_toplevel *some[MOST];
	int k = 0;
	for (int i = 0; i < n; i++) {
		if (all[i] && in(all[i], what)) {
			some[k++] = all[i];
			all[i] = NULL;
		}
	}
	if (!k) {
		return y;
	}
	char line[160];
	int in_by = 0;
	snprintf(line, sizeof(line), "%.120s  ·  %d", name, k);
	if (who) {
		qoo_page_add(app, PANE_PAGE, LOOK_FACE, DO_NOTHING, "", name, x, y, 22, 22)->who = who->id;
		in_by = 30;
	}
	return add_cards(app, some, k, n > 8, x, qoo_page_head(app, PANE_PAGE, line, x + in_by, y, w - in_by) + 2,
		w) + 6;
}

static bool on_every(struct qoo_toplevel *window, const void *what) {
	return window->sticky;
}

static bool on_place(struct qoo_toplevel *window, const void *what) {
	const struct place *at = what;
	return window->output == at->output && qoo_ordinary_number(at->output, window->desktop) ==
		qoo_ordinary_number(at->output, at->desktop);
}

static bool of_person(struct qoo_toplevel *window, const void *what) {
	return window->opened_by == ((const struct qoo_person *)what)->id;
}

static bool of_any(struct qoo_toplevel *window, const void *what) {
	return true;
}

static struct qoo_output *here(struct qoo_cursor *by, int *desktop) {
	struct qoo_output *at = NULL;
	*desktop = qoo_cursor_desktop(by, &at);
	return at && !wlr_box_empty(&at->box) ? at : NULL;
}

/* Can they have it where they are? */
static bool can_bring(struct qoo_cursor *by, struct qoo_toplevel *window) {
	int on;
	struct qoo_output *at = here(by, &on);
	return at && !at->desktop_owner[on] && !window->sticky && !window->fullscreen &&
		qoo_window_carry(by, window, at) &&
		(window->output != at || window->desktop != on) && qoo_desktop_open_to(at, on, by) &&
		qoo_may(by, window, QOO_MOVE);
}

/* What there is to do with the one that is chosen, whatever is scrolled above it. */
static void add_foot(struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_cursor *by = by_of(app), *each;
	bool own = window->opened_by == by->who->id;
	const struct { bool there; enum does does; const char *id, *label; int how; } does[] = {
		{qoo_may(by, window, QOO_CLOSE), DO_WIN_CLOSE, "close-it", "Close", DANGER},
		{qoo_mine_may_share(by, window), DO_WIN_SHARE, "share", own || app->narrow ? "Share…" :
			"Who may use it…", PLAIN},
		{can_bring(by, window), DO_WIN_BRING, "bring", app->narrow ? "Bring" : "Bring it here", PLAIN},
		{qoo_may_find(by, window), DO_WIN_GO, "go", "Go to it", STRONG},
	};
	int right = app->w - EDGE, top = app->h - FOOT_H, y = top + (FOOT_H - qoo_page_button_height(app)) / 2;
	int all = 0;
	for (size_t i = 0; i < sizeof(does) / sizeof(does[0]); i++) {
		all += does[i].there ? qoo_page_button_width(app, does[i].label) + GAP : 0;
	}
	for (size_t i = 0; i < sizeof(does) / sizeof(does[0]); i++) {
		int w = qoo_page_button_width(app, does[i].label);
		if (!does[i].there || (does[i].does == DO_WIN_BRING && all - GAP > app->w - 2 * EDGE)) {
			continue; // (there is no room for all: one can go there as well)
		}
		right -= w;
		qoo_page_button(app, PANE_FRAME, does[i].does, does[i].id, does[i].label, does[i].how, right, y, w)
			->window = window->id;
		right -= GAP;
	}
	if (right - EDGE - 8 < 90) {
		return;
	}
	char where[160] = "", in[80] = "";
	int n = 0;
	if (window->output) {
		qoo_page_desktop_name(app, window->output, window->desktop, where, 100);
	}
	wl_list_for_each(each, &by->server->cursors, link) {
		if (each->focus == window && each != by) {
			n++;
			snprintf(in, sizeof(in), "  ·  %.40s is in it", qoo_cursor_called(each));
		}
	}
	if (n > 1) {
		snprintf(in, sizeof(in), "  ·  %d are in it", n);
	}
	size_t len = strlen(where);
	snprintf(where + len, sizeof(where) - len, "%s", window->minimized ? "  ·  put away" : in);
	int w = right - EDGE - 8;
	qoo_page_add(app, PANE_FRAME, LOOK_TITLE, DO_NOTHING, "chosen", qoo_toplevel_title(window), EDGE + 2,
		top + 8, w, 21);
	qoo_page_add(app, PANE_FRAME, LOOK_TITLE, DO_NOTHING, "chosen-where", where, EDGE + 2, top + 30, w, 17)
		->n = 2;
}

/* Only apps or only widgets, and a field to find one. Returns where that ends. */
static int add_controls(struct qoo_qooers *app, enum pane pane, int total, int widgets, int x, int y, int w) {
	bool kinds = widgets && widgets < total;
	const struct { const char *id, *label; int n; } chips[] = {{"kind-all", "All", total},
		{"kind-apps", "Apps", total - widgets}, {"kind-widgets", "Widgets", widgets}};
	char label[3][40];
	int h = qoo_page_button_height(app), at = x, sum = 0;
	for (int i = 0; i < 3; i++) {
		snprintf(label[i], sizeof(label[i]), "%s  %d", chips[i].label, chips[i].n);
		sum += qoo_page_button_width(app, label[i]) + GAP;
	}
	for (int i = 0; kinds && i < 3; i++) {
		const char *said = sum - GAP > w ? chips[i].label : label[i];
		int each = qoo_page_button_width(app, said);
		struct piece *p = qoo_page_button(app, pane, DO_KIND, chips[i].id, said,
			app->kind == i ? PLAIN : QUIET, at, y, each);
		p->desktop = i;
		p->on = app->kind == i;
		at += each + GAP;
	}
	if (app->searchable) {
		if (kinds && x + w - at < 150) { // (under them)
			y += h + GAP;
			at = x;
		}
		int room = x + w - at, wide = room > 260 && !app->narrow ? 260 : room;
		qoo_page_find(app, pane, x + w - wide, y, wide);
	}
	return y + h;
}

static void build_all(struct qoo_qooers *app, struct qoo_server *server) {
	struct wlr_box *view = &app->view[PANE_PAGE];
	struct qoo_toplevel *all[MOST], *window, *chosen = NULL;
	int n = 0, widgets = 0, total = 0;
	wl_list_for_each(window, &server->toplevels, link) {
		if (theirs(app, window)) {
			total++;
			widgets += window->widget;
		}
	}
	app->kind = widgets && widgets < total ? app->kind : EVERYTHING; // (they are all of one kind)
	app->searchable = total >= 10;
	if (!app->searchable) {
		app->find[0] = '\0';
	}
	wl_list_for_each(window, &server->toplevels, link) {
		if (theirs(app, window) && n < MOST && found(app, window) &&
				!(app->kind == APPS && window->widget) && !(app->kind == WIDGETS && !window->widget)) {
			all[n++] = window;
			chosen = window->id == app->picked ? window : chosen;
		}
	}
	/* (As they were opened: they stay where they are while others are used.) */
	qsort(all, (size_t)n, sizeof(all[0]), by_number);

	int x = app->narrow ? EDGE : 20, w = view->width - 2 * x, y = 12;
	bool kinds = widgets && widgets < total;
	bool some = kinds || app->searchable, little = view->height < SHORT;
	if (some && !little) {
		int end = add_controls(app, PANE_FRAME, total, widgets, view->x + x, view->y + 10, w);
		view->height -= end + 4 - view->y;
		view->y = end + 4;
	}
	y = little ? 4 : y;
	if (!chosen) { // (there is always one, for the keys and for what is at the foot)
		app->picked = 0;
	}
	/* (On a main screen, for somebody who is not at it as an admin.) */
	int home = 0;
	wl_list_for_each(window, &server->toplevels, link) {
		home += app->tab == TAB_ALL && !app->find[0] && whole(window) && qoo_home_untold(by_of(app), window);
	}
	const char *untold = !home ? NULL :
		"Windows on personal desktops are hidden because others can see this screen.";
	if (!n) {
		if (some && little) {
			y = add_controls(app, PANE_PAGE, total, widgets, x, y, w);
		}
		y = qoo_page_text(app, PANE_PAGE, app->find[0] ? "No matching windows." : app->tab == TAB_ALL ?
			untold ? "Nothing is open on the shared desktops." : "Nothing is open." :
			"Nothing of yours is open. Windows you open on any desktop appear here. "
			"Choose one to share it.", x, y + 6, w);
		if (untold) {
			qoo_page_text(app, PANE_PAGE, untold, x, y + 8, w);
		}
		return;
	}
	struct qoo_person *me = by_of(app)->who, *who;
	int first = app->n;
	if (app->tab == TAB_ALL) {
		char name[80];
		snprintf(name, sizeof(name), "%.60s, you", qoo_person_called(me));
		y = add_group(app, all, n, of_person, me, name, me, x, y, w);
		wl_list_for_each(who, &server->people, link) {
			y = add_group(app, all, n, of_person, who, qoo_person_called(who), who, x, y, w);
		}
		y = add_group(app, all, n, of_any, NULL, "Nobody’s", NULL, x, y, w);
		if (untold) {
			y = qoo_page_text(app, PANE_PAGE, untold, x, y + 4, w) + 8;
		}
	} else {
		struct place places[MOST_PLACES + 1];
		struct qoo_output *own = qoo_home_of(me);
		int k = own ? 1 : 0;
		places[0] = (struct place){own, 0};
		k += qoo_page_places(server, places + k, MOST_PLACES);
		y = add_group(app, all, n, on_every, NULL, "On every desktop", NULL, x, y, w);
		for (int i = 0; i < k; i++) {
			char name[96];
			qoo_page_desktop_name(app, places[i].output, places[i].desktop, name, sizeof(name));
			y = add_group(app, all, n, on_place, &places[i], name, NULL, x, y, w);
		}
		y = add_group(app, all, n, of_any, NULL, "Elsewhere", NULL, x, y, w);
	}
	for (int i = first; i < app->n && !chosen; i++) {
		if (app->pieces[i].does == DO_CARD) {
			app->pieces[i].on = true;
			app->picked = app->pieces[i].window;
			chosen = qoo_toplevel_by_id(server, app->picked);
		}
	}
	if (chosen) {
		add_foot(app, chosen);
	}
	if (some && little) { // (after what there is: one can type to find something from anywhere)
		add_controls(app, PANE_PAGE, total, widgets, x, y, w);
	}
	app->full[PANE_PAGE] += 6;
}

/* ---- what others may do with it --------------------------------------------------- */

/* Where nothing else is said, a window of theirs is for others to do that with. */
static enum qoo_level usual(struct qoo_server *server) {
	return qoo_level_chosen(server, false) & ~(QOO_OPEN & ~QOO_NOTHING);
}

/* What was said of that one (none: of everybody), by whoever this one is; about the window or,
 * with none, about all that they open. */
static enum qoo_level said_of(const struct qoo_qooers *app, struct qoo_toplevel *window,
		struct qoo_person *who) {
	struct qoo_cursor *by = by_of(app);
	uint32_t id = who ? who->id : 0;
	return window ? qoo_window_said(by->who, window, id) : qoo_access_said(&by->who->gives, id);
}

/* And what follows from all that is said. */
static enum qoo_level level_for(const struct qoo_qooers *app, struct qoo_toplevel *window,
		struct qoo_person *who) {
	enum qoo_level said = said_of(app, window, who);
	if (window) {
		return who ? qoo_level_of(who, window, NULL) : qoo_level_everyone(window);
	}
	/* A guest or a loan may allow less than the default for new windows. */
	return who ? (said ? said : level_for(app, NULL, NULL)) & who->most :
		said ? said : usual(by_of(app)->server);
}

/* An admin has said what somebody may do with this one: that is not for others to change. */
static bool settled(const struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who) {
	return window && !qoo_cursor_admin(by_of(app)) &&
		((window->access.everyone && !window->access.limited) ||
			(who && qoo_access_said(&window->access, who->id)));
}

static bool let(struct qoo_qooers *app, struct qoo_toplevel *window, uint32_t who, enum qoo_level level) {
	struct qoo_cursor *by = by_of(app);
	bool done = window ? qoo_share_window(by->who, window, who, level, false) :
		qoo_person_give(by->who, who, level);
	if (!done) {
		qoo_notify_show(by->server, by, "That was not done", QOO_WINDOW_FULL);
	} else if (!window) {
		app->copied[0] = '\0'; // (the new rules have not been applied to open windows)
	}
	return done;
}

/* What one of the pieces is about: false, if that is not there any more. */
static bool about(const struct qoo_qooers *app, const struct piece *p, struct qoo_toplevel **window,
		struct qoo_person **who) {
	*window = p->window ? qoo_toplevel_by_id(by_of(app)->server, p->window) : NULL;
	*who = p->who ? qoo_person_by_id(by_of(app)->server, p->who) : NULL;
	return (*window ? qoo_mine_may_share(by_of(app), *window) : !p->window) && (*who || !p->who);
}

/* Why that cannot be switched for them, if it cannot. */
const char *qoo_mine_never(struct qoo_qooers *app, const struct piece *of, enum qoo_can can) {
	struct qoo_toplevel *window;
	struct qoo_person *who;
	if (!about(app, of, &window, &who)) {
		return "It is not there any more";
	} else if (settled(app, window, who)) {
		return "Set by an admin";
	}
	const char *no = qoo_can_never(who, can, true);
	return no || !window || !who || qoo_cursor_admin(by_of(app)) || can == QOO_CAN_BOX ||
		qoo_has(qoo_level_could(who, window), qoo_cans[can].level) ? no : "An admin does not let them";
}

void qoo_mine_asks(struct qoo_qooers *app, const struct piece *of, char *title, size_t size,
		char *undo, size_t undo_size) {
	struct qoo_toplevel *window;
	struct qoo_person *who;
	if (about(app, of, &window, &who)) {
		snprintf(title, size, "%.60s and %.90s", who ? qoo_person_called(who) : "Everyone else",
			window ? qoo_toplevel_title(window) : "what I open");
		if (!who) {
			undo[0] = '\0'; // (there is nothing that it would be as)
		} else if (who->outside) {
			snprintf(undo, undo_size, "As they were invited");
		} else if (window) {
			snprintf(undo, undo_size, "Use the default for this window");
		} else {
			snprintf(undo, undo_size, "As everyone: %s", qoo_level_short(level_for(app, NULL, NULL)));
		}
	}
}

void qoo_mine_say(struct qoo_qooers *app, const struct piece *of, bool undo, enum qoo_can can) {
	struct qoo_toplevel *window;
	struct qoo_person *who;
	if (about(app, of, &window, &who) && !settled(app, window, who) &&
			(undo || !qoo_mine_never(app, of, can))) {
		let(app, window, who ? who->id : 0, undo ? QOO_UNSAID :
			qoo_level_switch(level_for(app, window, who), can));
	}
}

/* Everyone, with a switch for each thing that can be done. */
static int add_everyone(struct qoo_qooers *app, int x, int y, int w) {
	enum qoo_can which[QOO_CANS];
	int n = qoo_cans_of(true, which), across = w >= 900 ? 5 : w >= 560 ? 3 : w >= 400 ? 2 : 1;
	int each = (w - (across - 1) * GAP) / across, note = 0;
	for (int i = 0; i < n; i++) {
		int h = qoo_text_block(NULL, FONT_SMALL, qoo_cans[which[i]].says, 0, 0, each - SWITCH_ROOM, 3, NULL);
		note = h > note ? h : note;
	}
	int h = 11 + qoo_page_high(FONT) + note + 11;
	for (int i = 0; i < n; i++) {
		qoo_page_switch(app, PANE_PAGE, DO_LET, "all", which[i], level_for(app, NULL, NULL), NULL,
			x + i % across * (w + GAP) / across, y + i / across * (h + GAP), each, h);
	}
	return y + (n + across - 1) / across * (h + GAP);
}

/* Who it is, and below that in small how things stand with them. */
static void add_name(struct qoo_qooers *app, struct qoo_person *who, const char *status, int x, int y,
		int w, int h) {
	char id[48];
	int face = 30, left = x + face + 12, top = y + (h - 36) / 2 + 1;
	const char *name = who ? qoo_person_called(who) : "Everyone else";
	qoo_page_add(app, PANE_PAGE, LOOK_FACE, DO_NOTHING, "", name, x, y + (h - face) / 2 + 1, face, face)
		->who = who ? who->id : 0;
	snprintf(id, sizeof(id), "name-%u", who ? who->id : 0);
	qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, name, left, top, x + w - left, 20);
	snprintf(id, sizeof(id), "status-%u", who ? who->id : 0);
	qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, status, left, top + 20, x + w - left, 16)->n = 2;
}

/* And then one by one, each with what they may do, which can be made another. */
static int add_others(struct qoo_qooers *app, int x, int y, int w) {
	struct qoo_person *who, *me = by_of(app)->who;
	int n = 0, h = app->touch ? 56 : 46;
	wl_list_for_each(who, &me->server->people, link) {
		if (!other(who, me->id)) {
			continue;
		} else if (n++ == 0) {
			y = qoo_page_head(app, PANE_PAGE, "By person", x, y, w);
		}
		char id[48], label[80];
		enum qoo_level level = level_for(app, NULL, who);
		bool said = said_of(app, NULL, who) != QOO_UNSAID;
		/* (Of a guest there is nothing that follows from what is said for all.) */
		snprintf(label, sizeof(label), "%s%s", said || app->narrow || who->outside ? "" : "as everyone: ",
			qoo_level_short(level));
		int chip = qoo_page_chip_width(label);
		qoo_page_add(app, PANE_PAGE, LOOK_LINE, DO_NOTHING, "", "", x, y, w, 1);
		add_name(app, who, !qoo_page_here(who) ? "not here now" : who->agent ? "agent" :
			who->outside ? "a guest" : "here now", x, y, w - chip - 12, h);
		snprintf(id, sizeof(id), "let-%u", who->id);
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_CHIP, DO_ASK_LET, id, label, x + w - chip,
			y + (h - qoo_page_chip_height(app)) / 2 + 1, chip, qoo_page_chip_height(app));
		snprintf(p->note, sizeof(p->note), "%s", qoo_level_name(level));
		p->who = who->id;
		p->n = (int)level;
		p->said = said;
		y += h;
	}
	return y + (n ? 12 : 0);
}

/* ---- what others may do with one window ------------------------------------------------ */

/* What there is to choose with one press: what one gets to with the switches as well. All
 * else that can hold is set with those, under More. */
static const struct { enum qoo_can can; const char *label; } choices[] = {{QOO_CAN_BOX, "Grey box"},
	{QOO_CAN_SEE, "View only"}, {QOO_CAN_TYPE, "Click & type"}};
#define CHOICES ((int)(sizeof(choices) / sizeof(choices[0])))
#define MARK 16 // room for the mark before the one that holds

/* Which of them that is; -1: none. (To open apps says nothing of a window.) */
static int chosen(enum qoo_level level) {
	for (int i = 0; i < CHOICES; i++) {
		if ((level | QOO_OPEN) == (qoo_cans[choices[i].can].level | QOO_OPEN)) {
			return i;
		}
	}
	return -1;
}

/* Why they cannot be given that, if they cannot: one of the switches that are between what
 * they have and that is not to be touched. (Of several the last, which is more than the others.) */
static const char *never(struct qoo_qooers *app, const struct piece *of, enum qoo_level now,
		enum qoo_level then) {
	enum qoo_can which[QOO_CANS];
	int n = qoo_cans_of(true, which);
	const char *no = NULL;
	for (int i = 0; i < n; i++) {
		const char *why = qoo_level_on_for(now, which[i]) == qoo_level_on_for(then, which[i]) ? NULL :
			qoo_mine_never(app, of, which[i]);
		no = why ? why : no;
	}
	return no;
}

static void choose(struct qoo_qooers *app, const struct piece *p) {
	struct qoo_toplevel *window;
	struct qoo_person *who;
	enum qoo_level level = (enum qoo_level)p->n;
	if (about(app, p, &window, &who) && window && !(who && who->admin) && !settled(app, window, who) &&
			!never(app, p, level_for(app, window, who), level)) {
		let(app, window, who ? who->id : 0, level);
	}
}

static bool by_finger(const struct qoo_qooers *app) {
	return app->touch || app->narrow;
}

/* (A finger needs a little more than the other buttons have.) */
static int press_height(const struct qoo_qooers *app) {
	return by_finger(app) ? 44 : 32;
}

static struct piece *add_choice(struct qoo_qooers *app, enum pane pane, enum look look, enum does does,
		const char *id, const char *label, const struct piece *of, enum qoo_level level, int x, int y,
		int w, int h) {
	struct piece *p = qoo_page_add(app, pane, look, does, id, label, x, y, w, h);
	qoo_text_copy(p->note, sizeof(p->note), qoo_level_name(level));
	p->who = of->who;
	p->window = of->window;
	p->n = (int)level;
	return p;
}

/* One of those that can be chosen, for the one it is about. */
static struct piece *add_which(struct qoo_qooers *app, enum pane pane, enum look look, int i,
		const struct piece *of, enum qoo_level now, int x, int y, int w, int h) {
	char id[48];
	enum qoo_level level = qoo_cans[choices[i].can].level;
	snprintf(id, sizeof(id), "set-%u-%s", of->who, qoo_cans[choices[i].can].name);
	struct piece *p = add_choice(app, pane, look, DO_CHOOSE, id, choices[i].label, of, level, x, y, w, h);
	const char *no = never(app, of, now, level);
	p->on = i == chosen(now);
	p->off = no != NULL;
	if (no) {
		qoo_text_copy(p->note, sizeof(p->note), no);
	}
	return p;
}

/* The way to the switches says what holds, if that is none of those. */
static int more_words(enum qoo_level now, char *label, size_t size) {
	snprintf(label, size, "%s  ›", chosen(now) < 0 ? qoo_level_short(now) : "More");
	return qoo_page_wide("Sans 10", label);
}

static struct piece *add_more(struct qoo_qooers *app, enum pane pane, enum does does, const char *id,
		const struct piece *of, enum qoo_level now, int x, int y, int w, int h) {
	char label[48];
	more_words(now, label, sizeof(label));
	struct piece *p = add_choice(app, pane, LOOK_CHOICE, does, id, label, of, now, x, y, w, h);
	p->on = chosen(now) < 0;
	return p;
}

/* What comes up where there is no room for all of them, under what is there already. Returns
 * where it ends. */
int qoo_mine_choices(struct qoo_qooers *app, const struct piece *of, enum qoo_level now, bool as_all, int y,
		int w) {
	for (int i = 0; i < CHOICES; i++, y += 44) {
		struct piece *p = add_which(app, PANE_PICK, LOOK_OPTION, i, of, now, 6, y, w - 12, 44);
		p->on = p->on && !as_all;
		if (!p->off) {
			qoo_text_copy(p->note, sizeof(p->note), qoo_cans[choices[i].can].says);
		}
	}
	add_more(app, PANE_PICK, DO_MORE, "more", of, now, 10, y + 4, w - 20, press_height(app));
	return y + 4 + press_height(app);
}

/* How wide they are: each has room for its mark, and the last for the longest word there is
 * for what somebody may do. So nothing moves under a finger when something else holds. */
static int widths(const struct qoo_qooers *app, int each[CHOICES + 1]) {
	static const enum qoo_level most[] = {QOO_MOVE | QOO_USE, QOO_MOVE | QOO_CLOSE, QOO_USE | QOO_CLOSE, QOO_ALL};
	int all = 0, last = 0;
	for (int i = 0; i < CHOICES; i++) {
		each[i] = qoo_page_wide("Sans 10", choices[i].label) + MARK + 12;
		all += each[i] + GAP;
	}
	for (size_t i = 0; i < sizeof(most) / sizeof(most[0]); i++) {
		char word[48];
		int wide = more_words(most[i], word, sizeof(word));
		last = wide > last ? wide : last;
	}
	each[CHOICES] = last + MARK + 12;
	return all - GAP;
}

/* Where what somebody may do with it comes from, in short. */
static const char *whence(const struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who) {
	return said_of(app, window, who) ? "own setting" : who->outside ? "as invited" :
		level_for(app, window, who) != level_for(app, window, NULL) ? "on this desktop" : "as everyone";
}

/* How things stand with them, in short. (Under "Been here" it is known that they are not.) */
static void status_of(const struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who,
		bool away, char *text, size_t size) {
	if (who && who->admin) {
		snprintf(text, size, "Admin · can do everything");
	} else if (settled(app, window, who)) {
		snprintf(text, size, "Set by an admin");
	} else if (!who) {
		snprintf(text, size, "Default for this window");
	} else if (away) {
		snprintf(text, size, "%s", whence(app, window, who));
		text[0] = g_ascii_toupper(text[0]);
	} else {
		snprintf(text, size, "%s · %s", !qoo_page_here(who) ? "Not here now" : who->agent ? "Agent" :
			who->outside ? "Guest" : "Here now", whence(app, window, who));
	}
}

#define FACE 42 // what comes before a name

/* All there is to choose for the one it is about, beside the name; or, where there is no room
 * for that, in a line below it, and the switches beside the name. Returns where that ends. */
static int add_all(struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who,
		const struct piece *of, enum qoo_level level, char *status, size_t size, int x, int y, int w) {
	int each[CHOICES + 1], all = widths(app, each), more = each[CHOICES], h = press_height(app);
	int line = h + 14, beside = y + (line - h) / 2 + 1, spare = (w - all - GAP - more - FACE - 150) / (CHOICES + 1);
	bool under = spare < 0;
	char id[48], word[48];
	if (under) {
		spare = (w - all) / CHOICES;
		more = more_words(level, word, sizeof(word)) + MARK + 24;
		if (FACE + qoo_page_wide(FONT_SMALL, status) + 12 + more > w) {
			status_of(app, window, who, true, status, size); // (then the shorter one)
		}
	} else {
		spare = spare > 12 ? 12 : spare;
		more += spare;
		all += CHOICES * spare;
	}
	int cx = under ? x : x + w - more - GAP - all, cy = under ? y + line : beside;
	add_name(app, who, status, x, y, (under ? w - more : cx - x) - 12, line);
	for (int i = 0; i < CHOICES; i++) {
		int wide = under && i == CHOICES - 1 ? x + w - cx : each[i] + spare;
		add_which(app, PANE_PAGE, LOOK_CHOICE, i, of, level, cx, cy, wide, h);
		cx += wide + GAP;
	}
	snprintf(id, sizeof(id), "let-%u", of->who);
	add_more(app, PANE_PAGE, DO_ASK_LET, id, of, level, x + w - more, beside, more, h)->said =
		said_of(app, window, who) != QOO_UNSAID;
	return under ? cy + h + 10 : y + line;
}

/* One button that says what holds, and has the choices come up. (Or, where an admin has said
 * so, no more than what that is.) */
static int add_one(struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who,
		const struct piece *of, enum qoo_level level, const char *status, int x, int y, int w) {
	bool fixed = settled(app, window, who);
	const char *word = chosen(level) < 0 ? qoo_level_short(level) : choices[chosen(level)].label;
	int wide = fixed ? qoo_page_wide(FONT_SMALL, word) + 12 : qoo_page_wide("Sans 10", word) + 44;
	int h = press_height(app), line = h + 14, beside = y + (line - h) / 2 + 1;
	bool under = FACE + qoo_page_wide(FONT_SMALL, status) + 12 + wide > w;
	char id[48];
	snprintf(id, sizeof(id), "let-%u", of->who);
	add_name(app, who, status, x, y, under ? w : w - wide - 12, line);
	struct piece *p = add_choice(app, PANE_PAGE, fixed ? LOOK_CHIP : LOOK_CHOICE, DO_ASK_CHOICE, id, word, of,
		level, under ? x : x + w - wide, under ? y + line : beside, under ? w : wide, h);
	p->said = said_of(app, window, who) != QOO_UNSAID;
	p->off = fixed;
	return y + line + (under ? h + 10 : 0);
}

/* Somebody, or all others, and what they may do with it: to be chosen in one press, or with one
 * more (`brief`). */
static int add_row(struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who, bool away,
		bool brief, int x, int y, int w) {
	struct piece of = {.who = who ? who->id : 0, .window = window->id};
	enum qoo_level level = level_for(app, window, who);
	int each[CHOICES + 1];
	char status[96];
	status_of(app, window, who, away, status, sizeof(status));
	if (y > 4) { // (not right under the head)
		qoo_page_add(app, PANE_PAGE, LOOK_LINE, DO_NOTHING, "", "", x, y, w, 1);
	}
	if (who && who->admin) {
		int line = by_finger(app) ? 50 : 46;
		add_name(app, who, status, x, y, w, line);
		return y + line;
	}
	return settled(app, window, who) || brief || widths(app, each) > w ?
		add_one(app, window, who, &of, level, status, x, y, w) :
		add_all(app, window, who, &of, level, status, sizeof(status), x, y, w);
}

/* Is there something to say of them, on the page of that window? (Of an admin only that they
 * are here. The owner's screen of this machine is nobody by itself.) */
static bool listed(const struct qoo_qooers *app, struct qoo_toplevel *window, struct qoo_person *who) {
	struct qoo_output *home = window->output && window->output->home ? window->output : NULL;
	bool admin = who->admin && who->entry == QOO_ENTRY_IN && qoo_page_here(who) && who != by_of(app)->who &&
		who->id != window->opened_by && (who->owner || !qoo_person_head(who));
	return (admin || other(who, window->opened_by)) && !(home && !qoo_desktop_open_to_person(home, 0, who));
}

static bool has_place(const struct qoo_qooers *app, int n, uint32_t who) {
	bool has = false;
	for (int i = 0; i < n; i++) {
		has = has || app->places[i] == who;
	}
	return has;
}

/* Whoever is here while the page is open has a place on it, in the order in which they came, and
 * keeps it when they go: a finger may be on its way to what is beside their name. */
static void keep_places(struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_person *who;
	int n = 0;
	for (int i = 0; i < app->nplaces && app->places_of == window->id; i++) {
		if (qoo_person_by_id(window->server, app->places[i])) {
			app->places[n++] = app->places[i];
		}
	}
	app->places_of = window->id;
	wl_list_for_each(who, &window->server->people, link) {
		if (n < QOO_PEOPLE_SLOTS && qoo_page_here(who) && listed(app, window, who) &&
				!has_place(app, n, who->id)) {
			app->places[n++] = who->id;
		}
	}
	app->nplaces = n;
}

/* Those who are here, first of them whom one can let do something. */
static int add_here(struct qoo_qooers *app, struct qoo_toplevel *window, int x, int y, int w) {
	int first = y;
	keep_places(app, window);
	for (int admins = 0; admins < 2; admins++) {
		for (int i = 0; i < app->nplaces; i++) {
			struct qoo_person *who = qoo_person_by_id(window->server, app->places[i]);
			if (who->admin == (admins == 1) && listed(app, window, who)) {
				y = add_row(app, window, who, false, false, x, y, w);
			}
		}
	}
	return y > first ? y : qoo_page_text(app, PANE_PAGE, window->output && window->output->home ?
		"Nobody else with access is here now." : "Nobody else is here now.", x, y + 8, w) + 12;
}

static int add_away(struct qoo_qooers *app, struct qoo_toplevel *window, int x, int y, int w) {
	struct qoo_person *who;
	int n = 0;
	wl_list_for_each(who, &window->server->people, link) {
		if (!has_place(app, app->nplaces, who->id) && listed(app, window, who)) {
			y = n++ ? y : qoo_page_head(app, PANE_PAGE, "Been here", x, y + 10, w);
			y = add_row(app, window, who, true, by_finger(app), x, y, w);
		}
	}
	return y;
}

/* Is it nobody else's? */
static bool only_theirs(const struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_person *who;
	wl_list_for_each(who, &window->server->people, link) {
		if (other(who, window->opened_by) && qoo_level_of(who, window, NULL) > QOO_NOTHING) {
			return false;
		}
	}
	return level_for(app, window, NULL) <= QOO_NOTHING;
}

/* Is it a grey box to others, as what comes from the Home of whoever reads this, who shares
 * more of what they open than that? (With everybody; or, of what is so for now, with
 * somebody.) */
static bool boxed(const struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_person *me = by_of(app)->who;
	bool more = !me->gives.everyone || qoo_has(me->gives.everyone, QOO_SEE);
	for (int i = 0; window->boxed && !more && i < QOO_MAX_ACCESS; i++) {
		more = me->gives.of[i].who && qoo_has(me->gives.of[i].level, QOO_SEE);
	}
	return more && window->opened_by == me->id &&
		(window->boxed || window->shared.everyone == QOO_BOX);
}

/* A word at the foot of the page, and the one thing there is to press there. */
static void add_last(struct qoo_qooers *app, const char *words, enum does does, const char *id,
		const char *label, uint32_t window) {
	int top = app->h - FOOT_H, right = app->w - EDGE;
	if (does) {
		int w = qoo_page_button_width(app, label);
		right -= w;
		qoo_page_button(app, PANE_FRAME, does, id, label, PLAIN, right,
			top + (FOOT_H - qoo_page_button_height(app)) / 2, w)->window = window;
		right -= 12;
	}
	int x = app->narrow ? EDGE : 22, room = right - x;
	int h = room > 60 ? qoo_text_block(NULL, FONT_SMALL, words, 0, 0, room, 3, NULL) : FOOT_H;
	if (h < FOOT_H - 4) {
		qoo_page_text(app, PANE_FRAME, words, x, top + (FOOT_H - h) / 2, room);
	}
}

/* The same where one window is shared: it has all been done by then, so there is a way out.
 * What else there is to press stands beside that, with `id`. */
static void add_done(struct qoo_qooers *app, const char *words, enum does does, const char *id,
		const char *label, uint32_t window) {
	int w = qoo_page_button_width(app, "Done") + 14, h = press_height(app);
	int right = app->w - EDGE - w, y = app->h - FOOT_H + (FOOT_H - h) / 2;
	qoo_page_button(app, PANE_FRAME, DO_CLOSE, "done", "Done", STRONG, right, y, w)->box.height = h;
	if (does) {
		w = qoo_page_button_width(app, label);
		right -= w + GAP;
		struct piece *p = qoo_page_button(app, PANE_FRAME, does, id, label, PLAIN, right, y, w);
		p->box.height = h;
		p->window = window;
	}
	int x = app->narrow ? EDGE : 22, room = right - 12 - x;
	h = qoo_text_block(NULL, FONT_SMALL, words, 0, 0, room, 3, NULL);
	qoo_page_text(app, PANE_FRAME, words, x, app->h - FOOT_H + (FOOT_H - h) / 2, room);
}

/* What it is about. By finger that is at the head of it all, where the pages are named otherwise:
 * there the room is for the people. Returns where the rest begins. */
static int add_title(struct qoo_qooers *app, struct qoo_toplevel *window, bool mine, int x, int y, int w) {
	char title[200], where[100] = "";
	snprintf(title, sizeof(title), mine ? "Share %.150s" : "Who may use %.150s", qoo_toplevel_title(window));
	struct piece *p;
	if (by_finger(app)) {
		int size = 44, left = 4 + size + 8, right = app->w - size - 12;
		qoo_page_add(app, PANE_FRAME, LOOK_CLOSE, DO_BACK, "back", "All", 4, (HEAD_H - size) / 2, size, size);
		if (window->output && !app->narrow) {
			qoo_page_desktop_name(app, window->output, window->desktop, where, sizeof(where));
			int wide = qoo_page_wide(FONT_SMALL, where);
			right -= wide + 8;
			qoo_page_add(app, PANE_FRAME, LOOK_TITLE, DO_NOTHING, "share-where", where, right, 0, wide + 2,
				HEAD_H)->n = 2;
			right -= 12;
		}
		p = qoo_page_add(app, PANE_FRAME, LOOK_TITLE, DO_NOTHING, "share-title", title, left, 0, right - left,
			HEAD_H);
		y = 4;
	} else {
		int back = qoo_page_button_width(app, "‹  All"), h = qoo_page_button_height(app);
		qoo_page_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, back);
		p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "share-title", title, x + back + 14, y,
			w - back - 14, h);
		y += h + 14;
	}
	p->n = 3;
	p->window = window->id;
	return y;
}

/* One that is on a desktop nobody else may come to: first something has to change about that. */
static int add_private(struct qoo_qooers *app, struct qoo_toplevel *window, int x, int y, int w) {
	const char *note = window->fullscreen ? "Leave full screen to move just this window." :
		"No shared desktop is available for this window.";
	if (qoo_window_can_move_out(by_of(app), window)) {
		const char *label = "Move just this window…";
		qoo_page_button(app, PANE_PAGE, DO_WIN_MENU, "move", label, STRONG, x, y,
			qoo_page_button_width(app, label))->window = window->id;
		y += qoo_page_button_height(app) + 8;
		note = "Choose a shared desktop. Other windows stay here.";
	}
	return qoo_page_text(app, PANE_PAGE, note, x, y, w) + 20;
}

static void build_share(struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_person *owner = qoo_person_by_id(window->server, window->opened_by);
	bool mine = owner == by_of(app)->who, fixed = settled(app, window, NULL);
	int x = app->narrow ? EDGE : 22, w = app->view[PANE_PAGE].width - 2 * x;
	int y = add_title(app, window, mine, x, 12, w);
	char line[200];
	if (!mine) {
		snprintf(line, sizeof(line), owner ? "%.60s opened this window and has full control." :
			"The person who opened this window is no longer listed.", owner ? qoo_person_called(owner) : "");
		y = qoo_page_text(app, PANE_PAGE, line, x, y + 4, w) + 10;
	}
	/* (On a desktop of somebody's own nobody has it who may not come there. What is said
	 * here takes from that, and never adds to it.) */
	struct qoo_output *home = window->output && window->output->home ? window->output : NULL;
	bool shut = home && !qoo_home_shared(home), manage = home && qoo_home_manage(by_of(app), home);
	if (home) {
		char whose[140];
		if (qoo_home_owner(home) == by_of(app)->who) {
			qoo_desktop_label(home, 0, whose, sizeof(whose));
		} else {
			qoo_home_words(home, by_of(app), whose, sizeof(whose), false);
		}
		snprintf(line, sizeof(line), shut ?
			"This window is on %.100s. Only the desktop owner and admins have access." :
			"These settings apply to people with access to %.100s.", whose);
		y = qoo_page_text(app, PANE_PAGE, line, x, y + 4, w) + (shut ? 14 : 8);
	}
	if (shut && manage) {
		y = add_private(app, window, x, y, w);
	}
	if (fixed && !shut) {
		y = qoo_page_text(app, PANE_PAGE, "An admin controls sharing for this window.", x, y + 4, w) + 8;
	}
	bool some = home && home->desktop_access[0].everyone <= QOO_NOTHING; // (single people come there)
	bool box = !home && boxed(app, window), only = !box && only_theirs(app, window);
	enum does does = fixed || shut ? DO_NOTHING : box || only ? DO_SHARE_BACK : DO_STOP;
	const char *id = box || only ? "share-back" : "stop", *label = box && !qoo_access_none(&owner->gives) ?
		"Share as usual" : box || (only && !some) ? "Share with everyone" : only ? "Share with them" : home ?
		"Stop sharing this window" : "Stop sharing";
	if (!shut) {
		y = add_here(app, window, x, y, w);
		/* (With a finger it takes a second press: what is for everybody is not to happen in passing.) */
		y = some ? y : add_row(app, window, NULL, false, by_finger(app), x, y, w);
		if (does && app->narrow) { // (there is no room for it at the foot)
			struct piece *p = qoo_page_button(app, PANE_PAGE, does, id, label, PLAIN, x, y + 6,
				qoo_page_button_width(app, label));
			p->box.height = press_height(app);
			p->window = window->id;
			y += 6 + p->box.height + 8;
		}
		y = add_away(app, window, x, y, w) + 12;
	}
	if (manage) {
		label = shut ? "Share the whole desktop…" : "Manage desktop access…";
		qoo_page_button(app, PANE_PAGE, DO_HOME_WHO, "home-who", label, PLAIN, x, y,
			qoo_page_button_width(app, label))->window = window->id;
		y = qoo_page_text(app, PANE_PAGE, "Sharing includes widgets. You can limit each window separately.", x,
			y + qoo_page_button_height(app) + 8, w);
	}
	app->full[PANE_PAGE] += 12;
	add_done(app, shut ? "This desktop is private." : fixed ? "Only an admin can change these settings." :
		"Changes apply immediately. Admins keep full control.", app->narrow ? DO_NOTHING : does, id, label,
		window->id);
}

static void build_gives(struct qoo_qooers *app) {
	int x = app->narrow ? EDGE : 22, w = app->view[PANE_PAGE].width - 2 * x, y = 14;
	y = qoo_page_head(app, PANE_PAGE, "What others can do in new windows", x, y, w);
	y = add_everyone(app, x, y, w) + 10;
	y = add_others(app, x, y, w);
	if (qoo_home_of(by_of(app)->who)) {
		y = qoo_page_head(app, PANE_PAGE, "Windows you move out of Home", x, y, w);
		y = qoo_page_option(app, DO_SENDS, "sends-box", "Show a grey box first",
			"Others see no more on a shared desktop until you share the window.", 0,
			!by_of(app)->who->sends_open, x, y, w) + 14;
	}
	qoo_page_text(app, PANE_PAGE, "Desktop permissions still apply. Admins always have full control.", x, y, w);
	app->full[PANE_PAGE] += 12;
	int n = 0;
	struct qoo_toplevel *window;
	wl_list_for_each(window, &by_of(app)->server->toplevels, link) {
		n += whole(window) && qoo_window_sharer(by_of(app)->who, window);
	}
	add_last(app, app->copied[0] ? app->copied : n ? "Open windows keep their settings." :
		"Applies to new windows.", n ? DO_GIVE_NOW : DO_NOTHING, "give-now",
		app->narrow ? "Apply to open windows" : "Apply to open windows too", 0);
}

/* Is it about one window, if that is still there? Returns whether that is what its head says. */
bool qoo_mine_shares(struct qoo_qooers *app) {
	if (app->share && !shared_window(app)) { // (it has closed, or is not theirs to say)
		app->share = 0;
		app->page = false;
		app->scroll[PANE_PAGE] = app->table_scroll;
	}
	app->places_of = app->share ? app->places_of : 0;
	return app->share && by_finger(app);
}

void qoo_mine_build(struct qoo_qooers *app, struct qoo_server *server) {
	struct wlr_box *view = &app->view[PANE_PAGE];
	*view = (struct wlr_box){2, HEAD_H, app->w - 4, app->h - HEAD_H - FOOT_H - 1};
	qoo_page_add(app, PANE_FRAME, LOOK_LINE, DO_NOTHING, "", "", 2, app->h - FOOT_H - 1, app->w - 4, 1);
	struct qoo_toplevel *window = shared_window(app);
	if (app->tab == TAB_GIVES) {
		build_gives(app);
	} else if (window) {
		app->searchable = false;
		build_share(app, window);
	} else {
		build_all(app, server);
	}
}

/* ---- drawing --------------------------------------------------------------------- */

static struct wlr_box picture_of(const struct wlr_box *card) {
	return (struct wlr_box){card->x + PAD, card->y + PAD, card->width - 2 * PAD,
		card->height - PAD - CARD_TEXT};
}

/* A card. (The picture on it is put there after: qoo_mine_live.) */
void qoo_mine_draw(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b) {
	static const float blue[4] = {0.42f, 0.64f, 1.0f, 1.0f};
	static const double dots[][3] = {{0.44, 0.47, 0.52}, {0.62, 0.65, 0.71}, {0.96, 0.82, 0.36},
		{0.36, 0.62, 0.98}};
	struct qoo_server *server = by_of(app)->server;
	struct qoo_toplevel *window = qoo_toplevel_by_id(server, p->window);
	struct wlr_box pic = picture_of(b);
	if (p->on) {
		qoo_page_fill(cr, b, 9, 0.15, 0.25, 0.37, 1);
		qoo_page_frame(cr, b, 9, 1.5, blue, 0.85);
	} else {
		qoo_page_fill(cr, b, 9, 1, 1, 1, 0.055);
	}
	bool shown = pic.height > 40;
	if (shown) {
		qoo_page_fill(cr, &pic, 4, 0.085, 0.09, 0.11, 1);
	}
	const char *id = window ? window->xdg_toplevel->app_id : NULL;
	const char *icon = id ? qoo_icon_for_app_id(server, id) : NULL, *name = window ?
		qoo_page_app_of(window) : "";
	if (shown) {
		qoo_icon_draw(cr, icon, name, pic.x + pic.width / 2.0 - 16, pic.y + pic.height / 2.0 - 16, 32);
	}
	int top = b->y + b->height - CARD_TEXT + 6, x = b->x + PAD + 2, room = b->width - 2 * PAD - 4;
	qoo_icon_draw(cr, icon, name, x, top + 2, 15);
	qoo_text_name(cr, "Sans Bold 10", p->label, x + 21, top, room - 21, text_color);
	const double *dot = dots[p->n < 0 || p->n > 3 ? 0 : p->n];
	cairo_new_path(cr);
	cairo_arc(cr, x + 7.5, top + 27, 3.6, 0, 2 * M_PI);
	cairo_set_source_rgb(cr, dot[0], dot[1], dot[2]);
	cairo_fill(cr);
	char words[300];
	snprintf(words, sizeof(words), "%s%s", p->said ? "Put away  ·  " : "", p->note);
	qoo_text_draw(cr, FONT_SMALL, words, x + 21, top + 27 - qoo_page_high(FONT_SMALL) / 2, room - 21,
		dim_color);
}

/* ---- the live pictures --------------------------------------------------------------- */

/* What is in a window is shown on its card as it is now, by a copy that is as large as the
 * card has room for (anim.c). They lie over what is drawn, and go with it. */
struct qoo_live {
	uint32_t window;
	uint64_t sum;
	struct qoo_mirror *mirror;
	bool used;
};

static struct qoo_live *live_of(struct qoo_qooers *app, uint32_t window) {
	for (int i = 0; i < app->nlive; i++) {
		if (app->live[i].window == window) {
			return &app->live[i];
		}
	}
	struct qoo_live *more = realloc(app->live, (size_t)(app->nlive + 1) * sizeof(*more));
	if (!more) {
		return NULL;
	}
	app->live = more;
	app->live[app->nlive] = (struct qoo_live){.window = window};
	return &app->live[app->nlive++];
}

/* As they are now. (Also what has only moved, with the page or with all of it.) What is on
 * no screen is told to draw, `again` and again, for as long as this one shows it. */
void qoo_mine_live(struct qoo_qooers *app, bool again) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	struct qoo_launcher *launcher = app->launcher;
	struct wlr_scene_node *node = &launcher->node->node;
	const struct wlr_box *view = &app->view[PANE_PAGE];
	for (int i = 0; i < app->nlive; i++) {
		app->live[i].used = false;
	}
	for (int i = 0; i < app->n; i++) {
		const struct piece *p = &app->pieces[i];
		if (p->look != LOOK_SHOT) {
			continue;
		}
		struct wlr_box b = {view->x + p->box.x, view->y + p->box.y - app->scroll[PANE_PAGE], p->box.width,
			p->box.height};
		struct wlr_box pic = picture_of(&b), seen;
		struct qoo_toplevel *window = wlr_box_intersection(&seen, &pic, view) ?
			qoo_toplevel_by_id(by_of(app)->server, p->window) : NULL;
		if (!window || !theirs(app, window)) {
			continue; // (what is in it is for them only for as long as they see it)
		}
		if (!app->live_tree) {
			app->live_tree = wlr_scene_tree_create(node->parent);
			if (!app->live_tree) {
				return;
			}
			/* Show the pictures together, once the page is in place. */
			wlr_scene_node_set_enabled(&app->live_tree->node, false);
		}
		struct qoo_live *live = live_of(app, window->id);
		if (!live) {
			continue;
		}
		live->used = true;
		if (again && !qoo_toplevel_visible(window)) {
			wlr_surface_send_frame_done(window->xdg_toplevel->base->surface, &now);
		}
		uint64_t sum = qoo_mirror_sum(&window->tree->node, 0xcbf29ce484222325u);
		if (!live->mirror || sum != live->sum) {
			live->mirror = qoo_mirror_keep(live->mirror, app->live_tree, &window->tree->node, 1,
				QOO_COPY_NEAR);
			live->sum = sum;
		} else if (again) {
			continue; // (the card can only have moved when the page was drawn)
		}
		/* As wide as the picture, from its top; a small one is not made larger. */
		struct wlr_box frame;
		qoo_toplevel_frame_box(window, &frame);
		double scale = frame.width > pic.width ? (double)pic.width / frame.width : 1;
		double w = frame.width * scale, h = frame.height * scale;
		qoo_mirror_place(live->mirror, pic.x + (pic.width - w) / 2,
			pic.y + (h < pic.height ? (pic.height - h) / 2 : 0), scale, scale, 1, &seen);
	}
	for (int i = 0; i < app->nlive; i++) {
		if (!app->live[i].used) {
			qoo_mirror_destroy(app->live[i].mirror);
			app->live[i--] = app->live[--app->nlive];
		}
	}
	if (app->live_tree) {
		wlr_scene_node_set_position(&app->live_tree->node, node->x, node->y);
		wlr_scene_node_place_above(&app->live_tree->node, node);
		wlr_scene_node_set_enabled(&app->live_tree->node, node->enabled && !app->asks.does);
	}
}

void qoo_mine_free(struct qoo_qooers *app) {
	if (app->live_tree) {
		wlr_scene_node_set_enabled(&app->live_tree->node, false);
	}
	for (int i = 0; i < app->nlive; i++) {
		qoo_mirror_destroy(app->live[i].mirror);
	}
	free(app->live);
	if (app->live_tree) {
		wlr_scene_node_destroy(&app->live_tree->node);
	}
}

/* ---- doing things ------------------------------------------------------------------------ */

static bool go(struct qoo_cursor *by, struct qoo_toplevel *window) {
	qoo_launcher_close(by);
	qoo_desktop_visit(by, window);
	return false;
}

/* False: it has closed as a result. */
bool qoo_mine_run(struct qoo_qooers *app, const struct piece *p) {
	struct qoo_cursor *by = by_of(app);
	struct qoo_server *server = by->server;
	struct qoo_toplevel *window = p->window ? qoo_toplevel_by_id(server, p->window) : NULL;
	if (p->window && (!window || !whole(window) || (window->opened_by != by->who->id &&
			!qoo_cursor_admin(by)))) {
		return true; // (it went just now: the page says so)
	}
	uint32_t now = qoo_now_msec();
	switch (p->does) {
	case DO_KIND:
		app->kind = p->desktop;
		app->scroll[PANE_PAGE] = 0;
		break;
	case DO_CARD: // (twice, or with Enter: there)
		if (p->on && (app->keys || (app->pressed && now - app->pressed < AGAIN_MS)) &&
				qoo_may_find(by, window)) {
			return go(by, window);
		}
		app->picked = window->id;
		app->pressed = app->keys ? 0 : now ? now : 1;
		break;
	case DO_WIN_GO:
		if (qoo_may_find(by, window)) {
			return go(by, window);
		}
		break;
	case DO_WIN_BRING:
		if (can_bring(by, window)) {
			qoo_launcher_close(by);
			qoo_toplevel_bring(window, by);
			return false;
		}
		break;
	case DO_WIN_SHARE:
		app->share = window->id;
		app->table_scroll = app->scroll[PANE_PAGE];
		app->scroll[PANE_PAGE] = 0;
		app->page = true; // (Escape is back to all of them)
		app->lit[0] = '\0';
		break;
	case DO_HOME_WHO:
		if (window->output && qoo_home_manage(by, window->output)) {
			struct qoo_output *home = window->output;
			qoo_launcher_close(by);
			qoo_menu_desktop(by, home, 0);
			return false;
		}
		break;
	case DO_WIN_MENU:
		qoo_launcher_close(by);
		qoo_menu_move_out(by, window);
		return false;
	case DO_WIN_CLOSE:
		if (qoo_may(by, window, QOO_CLOSE)) {
			if (qoo_toplevel_close(window, by)) {
				return false; // (there is a question about it in place of this)
			}
		}
		break;
	case DO_SENDS:
		qoo_person_sends(by->who, !by->who->sends_open);
		break;
	case DO_CHOOSE:
		choose(app, p);
		if (app->asks.does) { // (that was all there was to ask)
			snprintf(app->lit, sizeof(app->lit), "%s", app->asks.id);
			app->asks.does = DO_NOTHING;
		}
		break;
	case DO_LET:
		qoo_mine_say(app, p, false, (enum qoo_can)p->n);
		break;
	case DO_STOP:
	case DO_SHARE_BACK:
		if (qoo_mine_may_share(by, window) && !settled(app, window, NULL)) {
			struct qoo_output *at = window->output;
			if (p->does == DO_SHARE_BACK && !(at && at->home) && boxed(app, window)) {
				qoo_share_window_usual(by->who, window);
				break;
			}
			/* (Those who may come to a desktop of somebody's own have it by that.) */
			enum qoo_level level = p->does == DO_STOP ? QOO_NOTHING : at && at->home &&
				at->desktop_access[0].everyone <= QOO_NOTHING ? QOO_UNSAID : usual(server);
			if (!qoo_share_window(by->who, window, 0, level, true)) {
				qoo_notify_show(server, by, "That was not done", QOO_WINDOW_FULL);
			}
		}
		break;
	case DO_GIVE_NOW:
	case DO_GIVE_CONFIRM: {
		int count = qoo_sharing_exceptions(by->who);
		if (count && (p->does != DO_GIVE_CONFIRM || count != p->n)) {
			char question[160];
			snprintf(question, sizeof(question), count == 1 ?
				"Apply to all open windows? This replaces the sharing settings for 1 window." :
				"Apply to all open windows? This replaces the sharing settings for %d windows.", count);
			struct piece ask = *p;
			ask.does = DO_GIVE_NOW;
			ask.n = count;
			qoo_page_confirm(app, &ask, question, "Apply");
			break;
		}
		int n = qoo_person_give_now(by->who);
		snprintf(app->copied, sizeof(app->copied), n == 1 ? "Done. Updated 1 window." :
			"Done. Updated %d windows.", n);
		break;
	}
	default:
		break;
	}
	return true;
}
