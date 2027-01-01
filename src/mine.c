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
	if (about(app, of, &window, &who) && who) {
		snprintf(title, size, "%.60s and %.90s", qoo_person_called(who),
			window ? qoo_toplevel_title(window) : "what I open");
		if (who->outside) {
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
static int add_everyone(struct qoo_qooers *app, struct qoo_toplevel *window, int x, int y, int w) {
	enum qoo_can which[QOO_CANS];
	struct piece of = {.window = window ? window->id : 0};
	int n = qoo_cans_of(true, which), across = w >= 900 ? 5 : w >= 560 ? 3 : w >= 400 ? 2 : 1;
	int each = (w - (across - 1) * GAP) / across, note = 0;
	const char *no = settled(app, window, NULL) ? "" : NULL;
	enum qoo_level level = level_for(app, window, NULL);
	for (int i = 0; i < n; i++) {
		int h = qoo_text_block(NULL, FONT_SMALL, qoo_cans[which[i]].says, 0, 0, each - SWITCH_ROOM, 3, NULL);
		note = h > note ? h : note;
	}
	int h = 11 + qoo_page_high(FONT) + note + 11;
	for (int i = 0; i < n; i++) {
		struct piece *p = qoo_page_switch(app, PANE_PAGE, DO_LET, "all", which[i], level, no,
			x + i % across * (w + GAP) / across, y + i / across * (h + GAP), each, h);
		p->window = of.window;
		if (no) {
			qoo_text_copy(p->note, sizeof(p->note), qoo_cans[which[i]].says);
		}
	}
	return y + (n + across - 1) / across * (h + GAP);
}

/* And then one by one, each with what they may do, which can be made another. */
static int add_others(struct qoo_qooers *app, struct qoo_toplevel *window, int x, int y, int w) {
	struct qoo_server *server = by_of(app)->server;
	struct qoo_person *who, *me = by_of(app)->who;
	uint32_t owner = window ? window->opened_by : me->id;
	struct qoo_output *home = window && window->output && window->output->home ? window->output : NULL;
	int n = 0, h = app->touch ? 56 : 46, face = 30;
	wl_list_for_each(who, &server->people, link) {
		if (!other(who, owner) || (home && !qoo_desktop_open_to_person(home, 0, who))) {
			continue;
		} else if (n++ == 0) {
			y = qoo_page_head(app, PANE_PAGE, home ? "People with desktop access" : "By person", x, y, w);
		}
		char id[48], label[80];
		enum qoo_level level = level_for(app, window, who);
		bool said = said_of(app, window, who) != QOO_UNSAID, fixed = settled(app, window, who);
		/* (Of a guest there is nothing that follows from what is said for all.) */
		snprintf(label, sizeof(label), "%s%s", said || app->narrow || fixed || who->outside ? "" :
			"as everyone: ", qoo_level_short(level));
		if (!said && !fixed && !who->outside && window && level != level_for(app, window, NULL)) {
			snprintf(label, sizeof(label), "%s%s", app->narrow ? "" : "on this desktop: ",
				qoo_level_short(level)); // (an admin lets them do less than all others)
		}
		int chip = qoo_page_chip_width(label), room = w - face - 12 - chip - 12;
		qoo_page_add(app, PANE_PAGE, LOOK_LINE, DO_NOTHING, "", "", x, y, w, 1);
		qoo_page_add(app, PANE_PAGE, LOOK_FACE, DO_NOTHING, "", qoo_person_called(who), x,
			y + (h - face) / 2 + 1, face, face)->who = who->id;
		int top = y + (h - 36) / 2 + 1;
		snprintf(id, sizeof(id), "name-%u", who->id);
		qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, qoo_person_called(who), x + face + 12, top,
			room, 20);
		const char *status = fixed ? "Set by an admin" : !qoo_page_here(who) ? "not here now" :
			who->agent ? "agent" : who->outside ? "a guest" : "here now";
		qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "", status, x + face + 12, top + 20, room, 16)
			->n = 2;
		snprintf(id, sizeof(id), "let-%u", who->id);
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_CHIP, DO_ASK_LET, id, label, x + w - chip,
			y + (h - qoo_page_chip_height(app)) / 2 + 1, chip, qoo_page_chip_height(app));
		snprintf(p->note, sizeof(p->note), "%s", qoo_level_name(level));
		p->who = who->id;
		p->window = window ? window->id : 0;
		p->n = (int)level;
		p->said = said;
		p->off = fixed;
		y += h;
	}
	return y + (n ? 12 : 0);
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

static void build_share(struct qoo_qooers *app, struct qoo_toplevel *window) {
	struct qoo_person *owner = qoo_person_by_id(window->server, window->opened_by);
	bool mine = owner == by_of(app)->who, fixed = settled(app, window, NULL);
	int x = app->narrow ? EDGE : 22, w = app->view[PANE_PAGE].width - 2 * x, y = 12;
	int back = qoo_page_button_width(app, "‹  All"), h = qoo_page_button_height(app);
	char title[200];
	snprintf(title, sizeof(title), mine ? "Share %.150s" : "Who may use %.150s",
		qoo_toplevel_title(window));
	qoo_page_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, back);
	struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "share-title", title,
		x + back + 14, y, w - back - 14, h);
	p->n = 3;
	p->window = window->id;
	y += h + 14;
	if (!mine) {
		snprintf(title, sizeof(title), owner ? "%.60s opened this window and has full control." :
			"The person who opened this window is no longer listed.", owner ? qoo_person_called(owner) : "");
		y = qoo_page_text(app, PANE_PAGE, title, x, y, w) + 10;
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
		snprintf(title, sizeof(title), shut ?
			"This window is on %.100s. Only the desktop owner and admins have access." :
			"These settings apply to people with access to %.100s.", whose);
		y = qoo_page_text(app, PANE_PAGE, title, x, y, w) + 14;
		if (manage && shut) {
			const char *note = window->fullscreen ? "Leave full screen to move just this window." :
				"No shared desktop is available for this window.";
			if (qoo_window_can_move_out(by_of(app), window)) {
				const char *label = "Move just this window…";
				qoo_page_button(app, PANE_PAGE, DO_WIN_MENU, "move", label, STRONG, x, y,
					qoo_page_button_width(app, label))->window = window->id;
				y += h + 8;
				note = "Choose a shared desktop. Other windows stay here.";
			}
			y = qoo_page_text(app, PANE_PAGE, note, x, y, w) + 20;
		}
		if (manage) {
			const char *label = shut ? "Share the whole desktop…" : "Manage desktop access…";
			qoo_page_button(app, PANE_PAGE, DO_HOME_WHO, "home-who", label, PLAIN, x, y,
				qoo_page_button_width(app, label))->window = window->id;
			y += h + 8;
			y = qoo_page_text(app, PANE_PAGE, "Sharing includes widgets. You can limit each window separately.", x, y, w) + 14;
		}
	}
	if (shut) {
		app->full[PANE_PAGE] += 12;
		add_last(app, "This desktop is private.", DO_NOTHING, "", "", window->id);
		return;
	}
	bool some = home && home->desktop_access[0].everyone <= QOO_NOTHING; // (single people come there)
	if (!some) {
		y = qoo_page_head(app, PANE_PAGE, "Everyone", x, y, w);
	}
	if (fixed) {
		y = qoo_page_text(app, PANE_PAGE, "An admin controls sharing for this window.", x, y - 5, w) + 8;
	}
	y = some ? y : add_everyone(app, window, x, y, w) + 10;
	y = add_others(app, window, x, y, w);
	qoo_page_text(app, PANE_PAGE, "Admins always have full control.", x, y, w);
	app->full[PANE_PAGE] += 12;
	if (!fixed && !home && boxed(app, window)) {
		add_last(app, window->shared.everyone == QOO_BOX ? "Others see a grey box." :
			"Others can’t see it.", DO_SHARE_BACK, "share-back",
			qoo_access_none(&owner->gives) ? "Share with everyone" : "Share as usual", window->id);
		return;
	}
	bool only = only_theirs(app, window);
	add_last(app, fixed ? "Only an admin can change these settings." :
		!only ? "Changes apply immediately." : !owner || owner->admin ? "Admins only." :
		mine ? "You and admins have access." : "Only the owner and admins have access.",
		fixed ? DO_NOTHING : only ? DO_SHARE_BACK : DO_STOP, only ? "share-back" : "stop",
		only ? some ? "Share with them" : "Share with everyone" : home ?
		"Stop sharing this window" : "Stop sharing", window->id);
}

static void build_gives(struct qoo_qooers *app) {
	int x = app->narrow ? EDGE : 22, w = app->view[PANE_PAGE].width - 2 * x, y = 14;
	y = qoo_page_head(app, PANE_PAGE, "What others can do in new windows", x, y, w);
	y = add_everyone(app, NULL, x, y, w) + 10;
	y = add_others(app, NULL, x, y, w);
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

void qoo_mine_build(struct qoo_qooers *app, struct qoo_server *server) {
	struct wlr_box *view = &app->view[PANE_PAGE];
	*view = (struct wlr_box){2, HEAD_H, app->w - 4, app->h - HEAD_H - FOOT_H - 1};
	qoo_page_add(app, PANE_FRAME, LOOK_LINE, DO_NOTHING, "", "", 2, app->h - FOOT_H - 1, app->w - 4, 1);
	struct qoo_toplevel *window = shared_window(app);
	if (app->share && !window) { // (it has closed, or is not theirs to say)
		app->share = 0;
		app->page = false;
		app->scroll[PANE_PAGE] = app->table_scroll;
	}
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
