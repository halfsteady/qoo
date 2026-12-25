/*
 * The Qooers app: everybody who is here, was here or asks to come in, and what each of
 * them may do, all in one place. It is for admins, and like a sheet it is shown where a
 * cursor's launcher goes and belongs to that cursor.
 *
 * It keeps nothing: what somebody may do is in access.c and people.c, and what is changed
 * here goes through the same functions as in the menus. It is made of pieces, each at its
 * place in one of a few panes, and all of them are made anew whenever something changes.
 */
#include <glib.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <xkbcommon/xkbcommon.h>

#include "shell.h"

#define MOST_W 1120
#define MOST_H 700
#define HEAD_H 46
#define FOOT_H 56
#define LIST_W 330
#define NARROW 720 // less wide than this, the list and what it is about take turns
#define EDGE 14
#define GAP 8
#define FONT "Sans 11"
#define FONT_BOLD "Sans Bold 11"
#define FONT_SMALL "Sans 9"
#define FONT_NAME "Sans Bold 16"

static const float text_color[4] = {0.93f, 0.94f, 0.96f, 1.0f};
static const float dim_color[4] = {0.62f, 0.65f, 0.71f, 1.0f};
static const float faint_color[4] = {0.44f, 0.47f, 0.52f, 1.0f};
static const float gold_color[4] = {0.96f, 0.77f, 0.38f, 1.0f};
static const float agent_color[4] = {1.00f, 0.71f, 0.42f, 1.0f};
static const float danger_color[4] = {1.00f, 0.55f, 0.51f, 1.0f};
static const float dark_color[4] = {0.08f, 0.09f, 0.11f, 1.0f};

enum tab { TAB_PEOPLE, TAB_TABLE, TAB_NEW, TABS };
static const char *const tab_names[TABS] = {"People", "Who may what", "Somebody new"};
static const char *const tab_ids[TABS] = {"people", "table", "new"};

enum pane { PANE_FRAME, PANE_LIST, PANE_TOP, PANE_PAGE, PANE_PICK, PANES };

enum look { LOOK_TAB, LOOK_CLOSE, LOOK_HEAD, LOOK_TITLE, LOOK_TEXT, LOOK_LINE, LOOK_PERSON,
	LOOK_FACE, LOOK_BUTTON, LOOK_CHIP, LOOK_CARD, LOOK_PICTURE, LOOK_SWITCH, LOOK_WINDOW,
	LOOK_CELL, LOOK_OPTION, LOOK_FIELD, LOOK_PLATE };
static const char *const look_names[] = {"tab", "close", "header", "title", "text", "line",
	"person", "face", "button", "chip", "card", "picture", "switch", "window", "cell",
	"option", "field", "plate"};

enum does { DO_NOTHING, DO_TAB, DO_CLOSE, DO_BACK, DO_PERSON, DO_LET_IN, DO_KEEP_OUT, DO_END,
	DO_FORGET, DO_GO, DO_RENAME, DO_COLOR, DO_PAUSE, DO_MORE, DO_ADMIN, DO_OPENS, DO_LEVEL,
	DO_ASK_DESK, DO_ASK_WINDOW, DO_ASK_LEVEL, DO_PICK, DO_COLUMNS, DO_INVITE, DO_LEND,
	DO_DROP, DO_COPY, DO_NEW_ENTRY, DO_NEW_PEOPLE, DO_NEW_AGENTS, DO_ADD, DO_NAME, DO_MAKE,
	DO_FIND, DO_CLEAR_FIND };

enum aside { ASIDE_NONE, ASIDE_INVITE, ASIDE_MAKE }; // instead of somebody's page

enum { PLAIN, STRONG, QUIET, DANGER }; // buttons

struct piece {
	enum pane pane;
	enum look look;
	enum does does;
	char id[48], label[160], note[256];
	struct wlr_box box; // from the corner of its pane, as if nothing had been scrolled
	uint32_t who, window; // whom it is about (0: everybody), and which window
	char screen[40];
	int desktop, n;
	bool on, said, off;
	uint64_t shows; // stands for the windows in a picture
};

struct qoo_qooers {
	struct qoo_launcher *launcher;
	struct wl_event_source *timer;
	enum tab tab;
	uint32_t who;  // whom the page is about (0: nobody, `left` has gone)
	char left[48]; // and what they were called
	bool page;     // and that is what there is to see, where there is room for just one
	enum aside aside; // or how somebody new comes here, or what a new account is called
	struct piece *pieces;
	int n, room;
	char lit[48];  // the piece that is pointed at,
	bool keys;     // or that the keys are at
	double key_x, key_y; // where the pointer was when they used the keys
	uint32_t moved; // when something else came to be where the pointer is
	struct wlr_box view[PANES];
	int scroll[PANES], full[PANES];
	int w, h, ax, ay;
	bool touch, narrow, placed;
	int table_scroll;
	int first, columns; // of the table: where it begins, and how many there is room for
	uint64_t drawn;
	char copied[200]; // the address of this place, as it was then
	bool searchable;
	char find[64]; // the same name on the list and in the table
	bool typing;   // a new name
	char text[40];
	char was[40];  // (they may be called something else by now)
	struct piece asks; // what there is a list of levels for (DO_NOTHING: there is none)
};

/* The levels of access.c. For somebody in general there is one more: to look at what is
 * there, and use what they open themselves. */
static const struct {
	enum qoo_level level;
	bool opens;
	const char *word, *name, *says;
} rungs[] = {
	{QOO_NOTHING, false, "Nothing", "nothing", "It is not there for them"},
	{QOO_BOX, false, "Box", "box", "A grey box, not what is in it"},
	{QOO_SEE, false, "Look", "see", "They see it"},
	{QOO_SEE, true, "Own apps", "own", "They look, and use what they open"},
	{QOO_USE | QOO_OPEN, false, "Use", "use", "They click, scroll and type"},
	{QOO_ALL, false, "All", "all", "They move and close it too"},
};
#define RUNGS 6
#define RUNG_OWN 3

static uint64_t mixed(uint64_t sum, const void *of, size_t size) { // (FNV-1a)
	const unsigned char *bytes = of;
	for (size_t i = 0; i < size; i++) {
		sum = (sum ^ bytes[i]) * 0x100000001b3u;
	}
	return sum;
}

static int wide(const char *font, const char *text) {
	int w;
	qoo_text_size(font, text, 0, &w, NULL);
	return w;
}

static int high(const char *font) {
	int h;
	qoo_text_size(font, "Ag", 0, NULL, &h);
	return h;
}

/* Of a heading that may take more than one line. Its first is where that of a short one is. */
static int heading_height(const char *text, int width) {
	return qoo_text_block(NULL, FONT_SMALL, text, 0, 0, width, 8, NULL) + 22 - high(FONT_SMALL);
}

/* ---- what there is to say of somebody ------------------------------------- */

static bool is_here(struct qoo_person *who) {
	return qoo_person_cursor(who) || qoo_audience_of(who);
}

/* Is there anything to say about them: are they here, or known by name? */
static bool is_somebody(struct qoo_person *who) {
	return is_here(who) || (who->stays && who->entry == QOO_ENTRY_IN);
}

/* (The owner's screen of this machine is nobody by itself.) */
static bool is_main(struct qoo_person *who) {
	return qoo_person_head(who) && !who->owner;
}

static const char *tag_of(struct qoo_person *who) {
	return who->owner ? "owner" : who->admin ? "admin" : who->agent ? "agent" :
		who->outside ? "guest" : qoo_person_named(who) ? "named" : "";
}

static struct qoo_grant *lent_to(struct qoo_person *who) {
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	return cursor ? qoo_grant_for_cursor(who->server, cursor->id) : NULL;
}

static const char *app_of(struct qoo_toplevel *window) {
	const char *id = window->xdg_toplevel->app_id;
	const char *name = id ? qoo_app_name_for_id(window->server, id) : NULL;
	return name ? name : id ? id : qoo_toplevel_title(window);
}

/* Where they are, and at what. */
static void whereabouts(struct qoo_person *who, struct qoo_cursor *by, char *text, size_t size) {
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	struct qoo_grant *grant = lent_to(who);
	struct qoo_output *at = NULL;
	int on = cursor ? qoo_cursor_desktop(cursor, &at) : 0;
	char where[64] = "", in[80] = "";
	if (at) {
		qoo_desktop_words(at, on, by, where, sizeof(where), true);
	}
	if (cursor && cursor->focus && !is_main(who)) {
		snprintf(in, sizeof(in), "in %.70s", app_of(cursor->focus));
	}
	const char *how = who->entry == QOO_ENTRY_OUT ? "Is not let in" : !is_here(who) ?
		"Not here now" : grant && grant->paused ? "paused" : cursor && cursor == by ?
		"you" : is_main(who) ? "only the owner can join it" : in[0] ? in :
		grant && grant->view ? "looks only" : qoo_audience_of(who) ? "own screen" :
		cursor && !qoo_cursor_has_devices(cursor) && !who->agent ? "no mouse or keyboard" : "";
	const char *from = grant && who->agent ? strstr(grant->label, " @ ") : NULL;
	char line[240];
	snprintf(line, sizeof(line), "%s%s%s%s%s%.60s", where, where[0] && how[0] ? "  ·  " : "", how,
		who->nkeeps && !who->admin ? "  ·  kept there" : "", from ? "  ·  from " : "", from ? from + 3 : "");
	qoo_text_copy(text, size, line);
}

static int rung_for(enum qoo_level level, bool opens) {
	return level == QOO_SEE && opens ? RUNG_OWN : qoo_has(level, QOO_ALL) ? 5 :
		qoo_has(level, QOO_USE) ? 4 : level >= QOO_SEE ? 2 : level >= QOO_BOX ? 1 : 0;
}

/* What they may do in general. */
static int rung_of(struct qoo_person *who) {
	return rung_for(who->level & who->most, who->opens);
}

/* On how many of the ordinary desktops there is something for them. */
static int desktops_for(struct qoo_person *who) {
	int n = 0;
	struct qoo_output *output;
	wl_list_for_each(output, &who->server->outputs, link) {
		for (int d = 0; d < output->ndesktops; d++) {
			n += !output->desktop_owner[d] && qoo_level_on(who, output, d, NULL) > QOO_NOTHING;
		}
	}
	return n;
}

/* That in a word. (Somebody who may do nothing but on one desktop is there for that one.) */
static void rung_words(struct qoo_person *who, char *text, size_t size) {
	int n = rung_of(who) == 0 && !who->outside ? desktops_for(who) : 0;
	if (n) {
		snprintf(text, size, n == 1 ? "%d desktop" : "%d desktops", n);
	} else {
		snprintf(text, size, "%s", rungs[rung_of(who)].word);
	}
}

/* On a desktop. (With nobody: everybody of whom nothing else was said.) */
static int rung_on(struct qoo_server *server, struct qoo_person *who, struct qoo_output *output,
		int desktop, bool *said, enum qoo_why *why) {
	const struct qoo_access *access = &output->desktop_access[desktop];
	*why = QOO_WHY_PERSON;
	if (!who) {
		*said = access->everyone != QOO_UNSAID;
		return rung_for(*said ? access->everyone : qoo_level_chosen(server, false), false);
	}
	enum qoo_level level = qoo_level_on(who, output, desktop, why);
	*said = *why == QOO_WHY_DESKTOP;
	return rung_for(level, *why == QOO_WHY_PERSON && who->opens);
}

/* Why that cannot be said of them, if it cannot. */
static const char *never(struct qoo_person *who, int rung, bool window) {
	if (!who) {
		return NULL;
	} else if (rungs[rung].level & ~who->most || (rungs[rung].opens && !qoo_has(who->most, QOO_USE))) {
		return "It was lent to look only";
	} else if (who->seat && (rungs[rung].level == QOO_BOX ||
			(window && rungs[rung].level == QOO_NOTHING))) {
		return "The main screen looks the same to all";
	}
	return NULL;
}

/* May what this one is be changed by whoever has this open? */
static bool can_change(struct qoo_qooers *app, struct qoo_person *who) {
	return !who || (who != app->launcher->cursor->who && !qoo_person_head(who));
}

/* And what they may do? (An admin may do everything. To limit them is to make them none.) */
static bool can_limit(struct qoo_qooers *app, struct qoo_person *who) {
	return !who || (can_change(app, who) && !who->admin);
}

/* ---- the pieces ------------------------------------------------------------ */

static struct piece *add(struct qoo_qooers *app, enum pane pane, enum look look, enum does does,
		const char *id, const char *label, int x, int y, int w, int h) {
	static struct piece spare;
	struct piece *p = &spare;
	if (app->n == app->room) {
		int room = app->room ? 2 * app->room : 128;
		struct piece *more = realloc(app->pieces, (size_t)room * sizeof(*more));
		if (more) {
			app->pieces = more;
			app->room = room;
		}
	}
	if (app->n < app->room) {
		p = &app->pieces[app->n++];
	}
	memset(p, 0, sizeof(*p)); // (all of it: it is compared with what it was)
	p->pane = pane;
	p->look = look;
	p->does = does;
	snprintf(p->id, sizeof(p->id), "%s", id);
	qoo_text_copy(p->label, sizeof(p->label), label);
	p->box = (struct wlr_box){x, y, w, h};
	if (y + h > app->full[pane]) {
		app->full[pane] = y + h;
	}
	return p;
}

static int button_width(struct qoo_qooers *app, const char *label) {
	return wide("Sans Bold 10", label) + (app->touch ? 32 : 26);
}

static int button_height(const struct qoo_qooers *app) {
	return app->touch ? 42 : 32;
}

static struct piece *add_button(struct qoo_qooers *app, enum pane pane, enum does does,
		const char *id, const char *label, int how, int x, int y, int w) {
	struct piece *p = add(app, pane, LOOK_BUTTON, does, id, label, x, y, w, button_height(app));
	p->n = how;
	return p;
}

/* As many lines as it takes. Returns where it ends. */
static int add_text(struct qoo_qooers *app, enum pane pane, const char *text, int x, int y, int w) {
	int h = qoo_text_block(NULL, FONT_SMALL, text, 0, 0, w, 8, NULL);
	add(app, pane, LOOK_TEXT, DO_NOTHING, "", "", x, y, w, h);
	qoo_text_copy(app->pieces[app->n - 1].note, sizeof(app->pieces[0].note), text);
	return y + h;
}

static int add_head(struct qoo_qooers *app, enum pane pane, const char *text, int x, int y, int w) {
	add(app, pane, LOOK_HEAD, DO_NOTHING, "", text, x, y, w, 22);
	return y + 26;
}

static void about_desktop(struct piece *p, struct qoo_output *output, int desktop) {
	snprintf(p->screen, sizeof(p->screen), "%s", output->wlr_output->name);
	p->desktop = desktop;
}

static void desktop_name(struct qoo_qooers *app, struct qoo_output *output, int desktop,
		char *name, size_t size) {
	char words[64];
	qoo_desktop_words(output, desktop, app->launcher->cursor, words, sizeof(words), true);
	bool more = wl_list_length(&output->server->outputs) > 1;
	snprintf(name, size, "%s%s%s%s", words, qoo_plane_on(output, desktop) &&
		!strcasestr(words, "infini") ? " ∞" : "", more ? " · " : "",
		more ? output->wlr_output->name : "");
}

/* The screens in the order they are in, and their ordinary desktops: those made for a
 * full-screen window go with the one that window came from. */
struct place {
	struct qoo_output *output;
	int desktop;
};

static int places(struct qoo_server *server, struct place *all, int most) {
	int n = 0;
	struct qoo_output *output;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		for (int d = 0; d < output->ndesktops && !wlr_box_empty(&output->box) && n < most; d++) {
			if (!output->desktop_owner[d]) {
				all[n++] = (struct place){output, d};
			}
		}
	}
	return n;
}
#define MOST_PLACES (4 * QOO_MAX_DESKTOPS)

static bool window_on(struct qoo_toplevel *w, struct qoo_output *output, int desktop) {
	return w->mapped && !w->minimized && w->output == output &&
		(w->sticky || w->desktop == desktop);
}

/* ---- the list ---------------------------------------------------------------- */

static int add_person(struct qoo_qooers *app, struct qoo_person *who, int y) {
	char id[48], line[160];
	int w = app->view[PANE_LIST].width - 2 * 10, h = app->touch ? 62 : 54;
	bool asks = who->entry == QOO_ENTRY_ASKED;
	snprintf(id, sizeof(id), "person-%u", who->id);
	struct piece *p = add(app, PANE_LIST, LOOK_PERSON, asks ? DO_NOTHING : DO_PERSON, id,
		qoo_person_called(who), 10, y, w, h);
	p->who = who->id;
	p->on = !asks && !app->aside && who->id == app->who && !app->narrow;
	if (asks) {
		qoo_text_copy(p->note, sizeof(p->note), who->login);
		p->said = true; // (it is to be seen)
		int in = button_width(app, "Let in"), out = button_width(app, "Keep out");
		int by = y + (h - button_height(app)) / 2, x = 10 + w - 8 - in;
		p->n = in + out + 24;
		if (w - p->n < 170) { // (there is no room for them beside the name)
			by = y + h - 2;
			h += button_height(app) + 8;
			p->box.height = h;
			p->n = 8;
		}
		snprintf(id, sizeof(id), "in-%u", who->id);
		p = add_button(app, PANE_LIST, DO_LET_IN, id, "Let in", STRONG, x, by, in);
		p->who = who->id;
		snprintf(id, sizeof(id), "out-%u", who->id);
		p = add_button(app, PANE_LIST, DO_KEEP_OUT, id, "Keep out", QUIET, x - out - 4, by, out);
		p->who = who->id;
		app->full[PANE_LIST] = y + h;
		return y + h + 6;
	}
	whereabouts(who, app->launcher->cursor, line, sizeof(line));
	qoo_text_copy(p->note, sizeof(p->note), line);
	if (!who->admin) {
		rung_words(who, p->screen, sizeof(p->screen));
	}
	return y + h + 2;
}

/* Looking for a person by any part of the name on the screen. */
static bool matches(const struct qoo_qooers *app, struct qoo_person *who) {
	if (!app->find[0]) return true;
	char *name = g_utf8_casefold(qoo_person_called(who), -1);
	char *part = g_utf8_casefold(app->find, -1);
	bool found = strstr(name, part) != NULL;
	g_free(part);
	g_free(name);
	return found;
}

static void add_find(struct qoo_qooers *app, enum pane pane, int x, int y, int w) {
	int clear = app->find[0] ? button_width(app, "Clear") + GAP : 0;
	add(app, pane, LOOK_FIELD, DO_FIND, "find", app->find, x, y, w - clear, button_height(app));
	if (clear) {
		add_button(app, pane, DO_CLEAR_FIND, "clear-find", "Clear", QUIET, x + w - clear + GAP, y, clear - GAP);
	}
}

static void no_match(struct qoo_qooers *app, enum pane pane, int x, int y, int w) {
	add(app, pane, LOOK_HEAD, DO_NOTHING, "no-match", "No matching names", x, y + 6, w, 22);
}

/* What was lent to an agent that is not here yet, or did not come. */
static int add_begun(struct qoo_qooers *app, struct qoo_server *server, int y) {
	struct qoo_loan loans[QOO_MAX_INSTALLS];
	int n = qoo_loans_begun(server, loans, QOO_MAX_INSTALLS), w = app->view[PANE_LIST].width - 2 * 10;
	if (n > 0) {
		y = add_head(app, PANE_LIST, "Being lent", 18, y + 8, w - 16);
	}
	for (int i = 0; i < n; i++) {
		char id[48];
		int h = app->touch ? 62 : 54;
		snprintf(id, sizeof(id), "loan-%u", loans[i].install);
		struct piece *p = add(app, PANE_LIST, LOOK_PERSON, DO_NOTHING, id, loans[i].what, 10, y, w, h);
		qoo_text_copy(p->note, sizeof(p->note), loans[i].says);
		p->said = true;
		p->window = loans[i].install;
		const char *label = loans[i].pid ? "End it" : "Clear";
		int bw = button_width(app, label);
		p->n = bw + 16;
		snprintf(id, sizeof(id), "drop-%u", loans[i].install);
		p = add_button(app, PANE_LIST, DO_DROP, id, label, QUIET, 10 + w - 8 - bw,
			y + (h - button_height(app)) / 2, bw);
		p->window = loans[i].install;
		p->shows = (uint64_t)loans[i].pid;
		y += h + 6;
	}
	return y;
}

static void build_list(struct qoo_qooers *app, struct qoo_server *server) {
	enum { ASKED, HERE, NAMED, AWAY };
	static const char *const heads[] = {"Want to come in", "Here now", "Named accounts", "Been here"};
	struct wlr_box *list = &app->view[PANE_LIST];
	int y = 10, w = list->width;
	if (app->searchable) {
		add_find(app, PANE_FRAME, list->x + EDGE, list->y + GAP, w - 2 * EDGE);
		list->y += button_height(app) + GAP;
		list->height -= button_height(app) + GAP;
	}
	for (int part = ASKED; part <= AWAY; part++) {
		bool any = false;
		struct qoo_person *who;
		wl_list_for_each(who, &server->people, link) {
			int is = who->entry == QOO_ENTRY_ASKED ? ASKED : is_here(who) ? HERE :
				qoo_person_named(who) ? NAMED : AWAY;
			if (is != part || (part == AWAY && !who->stays) || !matches(app, who)) {
				continue;
			} else if (!any) {
				y = add_head(app, PANE_LIST, heads[part], 18, y + (y > 10 ? 8 : 0), w - 36);
				any = true;
			}
			y = add_person(app, who, y);
		}
		if (part == HERE && !app->find[0]) {
			y = add_begun(app, server, y);
		}
	}
	if (y == 10 && app->find[0]) no_match(app, PANE_LIST, 18, y, w - 36);
	app->full[PANE_LIST] += 8;
	/* (At the foot, whatever is scrolled above them.) */
	bool owned = qoo_people_owned(server);
	int x = list->x + EDGE, by = list->y + list->height + (FOOT_H - button_height(app)) / 2;
	int invite = wide("Sans Bold 10", "Invite…"), lend = wide("Sans Bold 10", "Lend to an agent…");
	int make = owned ? wide("Sans Bold 10", "New…") : 0;
	int room = list->width - 2 * EDGE - (owned ? 2 : 1) * GAP;
	int pad = (room - make - invite - lend) / (owned ? 3 : 2);
	if (owned) {
		struct piece *p = add_button(app, PANE_FRAME, DO_NAME, "new-named", "New…", PLAIN, x, by, make + pad);
		p->on = app->aside == ASIDE_MAKE;
		x += make + pad + GAP;
	}
	struct piece *p = add_button(app, PANE_FRAME, DO_INVITE, "invite", "Invite…", STRONG, x, by, invite + pad);
	p->on = app->aside == ASIDE_INVITE;
	x += invite + pad + GAP;
	add_button(app, PANE_FRAME, DO_LEND, "lend", "Lend to an agent…", PLAIN, x, by, list->x + list->width - EDGE - x);
}

/* ---- the page of somebody ------------------------------------------------------ */

/* What there is to choose from, side by side or in as many lines as it takes. */
static int add_ladder(struct qoo_qooers *app, enum does does, const char *id, uint32_t of,
		const int *which, int count, int pick, int x, int y, int w) {
	struct qoo_person *who = of ? qoo_person_by_id(app->launcher->cursor->server, of) : NULL;
	int across = w >= count * 96 + (count - 1) * GAP ? count : w >= 420 ? 3 : 2;
	int each = (w - (across - 1) * GAP) / across, note = 0;
	for (int i = 0; i < count; i++) {
		const char *no = never(who, which[i], false);
		int h = qoo_text_block(NULL, FONT_SMALL, no ? no : rungs[which[i]].says, 0, 0,
			each - 20, 4, NULL);
		note = h > note ? h : note;
	}
	int h = 12 + high(FONT_BOLD) + 3 + note + 11;
	for (int i = 0; i < count; i++) {
		char name[48];
		snprintf(name, sizeof(name), "%s-%s", id, rungs[which[i]].name);
		const char *no = never(who, which[i], false);
		struct piece *p = add(app, PANE_PAGE, LOOK_CARD, does, name, rungs[which[i]].word,
			x + i % across * (w + GAP) / across, y + i / across * (h + GAP), each, h);
		qoo_text_copy(p->note, sizeof(p->note), no ? no : rungs[which[i]].says);
		p->who = of;
		p->n = which[i];
		p->on = which[i] == pick;
		p->off = no != NULL;
	}
	return y + (count + across - 1) / across * (h + GAP) - GAP;
}

static int add_switch(struct qoo_qooers *app, enum does does, const char *id, const char *label,
		const char *note, uint32_t who, bool on, int x, int y, int w) {
	int h = 12 + high(FONT) + qoo_text_block(NULL, FONT_SMALL, note, 0, 0, w - 90, 3, NULL) + 12;
	struct piece *p = add(app, PANE_PAGE, LOOK_SWITCH, does, id, label, x, y, w, h);
	qoo_text_copy(p->note, sizeof(p->note), note);
	p->who = who;
	p->on = on;
	return y + h;
}

static int chip_height(struct qoo_qooers *app) {
	return app->touch ? 36 : 25;
}

static int chip_width(const char *label) {
	return wide(FONT_SMALL, label) + 34;
}

static int add_desktops(struct qoo_qooers *app, struct qoo_person *who, int x, int y, int w) {
	struct qoo_server *server = who->server;
	struct place all[MOST_PLACES];
	int n = places(server, all, MOST_PLACES);
	int across = w / 164 > 4 ? 4 : w / 164 < 2 ? 2 : w / 164;
	int each = (w - (across - 1) * 12 + across - 1) / across, pic = each * 54 / 100, line = high(FONT_SMALL) + 2,
		tall = pic + 8 + chip_height(app) + line + 14;
	for (int i = 0; i < n; i++) {
		char id[48], name[96];
		struct qoo_output *output = all[i].output;
		int d = all[i].desktop, px = x + i % across * (w - each) / (across - 1), py = y + i / across * tall;
		bool said;
		enum qoo_why why;
		int rung = rung_on(server, who, output, d, &said, &why);
		bool only = output->link.next == &server->outputs && output->link.prev == &server->outputs;
		snprintf(id, sizeof(id), only ? "pic-%.0s%d" : "pic-%.30s-%d", output->wlr_output->name, d + 1);
		desktop_name(app, output, d, name, sizeof(name));
		struct piece *p = add(app, PANE_PAGE, LOOK_PICTURE, DO_ASK_DESK, id, name, px, py, each, pic);
		p->who = who->id;
		p->n = rung;
		p->said = said;
		about_desktop(p, output, d);
		struct qoo_toplevel *window;
		wl_list_for_each(window, &server->toplevels, link) {
			if (window_on(window, output, d)) {
				struct wlr_box box;
				qoo_toplevel_frame_box(window, &box);
				int of[] = {(int)window->id, (int)window->opened_by, qoo_level_of(who, window, NULL)};
				p->shows = mixed(mixed(p->shows, &box, sizeof(box)), of, sizeof(of));
			}
		}
		const char *word = why == QOO_WHY_KEPT ? "Kept off" : rungs[rung].word;
		int chip = chip_width(word);
		snprintf(id, sizeof(id), only ? "desk-%.0s%d" : "desk-%.30s-%d", output->wlr_output->name, d + 1);
		p = add(app, PANE_PAGE, LOOK_CHIP, DO_ASK_DESK, id, word, px + each - chip, py + pic + 8,
			chip, chip_height(app));
		snprintf(p->note, sizeof(p->note), "%s", rungs[rung].name);
		p->who = who->id;
		p->n = rung;
		p->said = said;
		about_desktop(p, output, d);
		add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "", name, px, py + pic + 8, each - chip - 6,
			chip_height(app));
		/* (Where that comes from. Without it one cannot see which of two choices counts.) */
		snprintf(id, sizeof(id), only ? "why-%.0s%d" : "why-%.30s-%d", output->wlr_output->name, d + 1);
		p = add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, why == QOO_WHY_KEPT ? "for now" :
			said ? "set for this desktop" : why == QOO_WHY_DESKTOP_ALL ? "as everybody there" :
			"as above", px, py + pic + 8 + chip_height(app), each, line);
		p->n = 2;
	}
	return y + (n + across - 1) / across * tall;
}

/* The windows that are not as everything around them is, and those they have opened. */
static int add_windows(struct qoo_qooers *app, struct qoo_person *who, int x, int y, int w) {
	struct qoo_toplevel *window;
	int n = 0;
	wl_list_for_each(window, &who->server->toplevels, link) {
		bool said = qoo_access_said(&window->access, who->id) != QOO_UNSAID;
		if (!window->mapped || (!said && window->opened_by != who->id)) {
			continue;
		} else if (n == 0) {
			y = add_head(app, PANE_PAGE, "Single windows", x, y, w);
			y = add_text(app, PANE_PAGE, "What is set for a window counts most, on any desktop.",
				x, y - 5, w) + 6;
		}
		char id[48], name[96] = "", note[256];
		enum qoo_why why;
		int h = app->touch ? 48 : 38, rung = rung_for(qoo_level_of(who, window, &why), false);
		struct qoo_person *opened = qoo_person_by_id(who->server, window->opened_by);
		if (window->output) {
			desktop_name(app, window->output, window->desktop, name, sizeof(name));
		}
		if (why == QOO_WHY_OPENED) {
			opened = NULL; // (what they may do with it says so)
		}
		snprintf(note, sizeof(note), "%s%s%.60s%s", name, opened ? "  ·  " : "",
			!opened ? "" : opened == app->launcher->cursor->who ? "you" : qoo_person_called(opened),
			opened ? " opened it" : "");
		char word[48];
		snprintf(word, sizeof(word), "%s%s", rungs[rung].word, why == QOO_WHY_OPENED ? who->agent ?
			", it is its own" : ", it is theirs" : why == QOO_WHY_DESKTOP ? ", as its desktop" :
			why == QOO_WHY_DESKTOP_ALL || why == QOO_WHY_WINDOW_ALL ? ", as everybody" :
			why == QOO_WHY_PERSON ? ", as above" : "");
		int chip = chip_width(word);
		snprintf(id, sizeof(id), "title-%u", window->id);
		struct piece *p = add(app, PANE_PAGE, LOOK_WINDOW, DO_NOTHING, id,
			qoo_toplevel_title(window), x, y, w - chip - 10, h);
		qoo_text_copy(p->note, sizeof(p->note), note);
		p->window = window->id;
		snprintf(id, sizeof(id), "win-%u", window->id);
		p = add(app, PANE_PAGE, LOOK_CHIP, DO_ASK_WINDOW, id, word, x + w - chip,
			y + (h - chip_height(app)) / 2, chip, chip_height(app));
		snprintf(p->note, sizeof(p->note), "%s", rungs[rung].name);
		p->who = who->id;
		p->window = window->id;
		p->n = rung;
		p->said = said;
		y += h;
		n++;
	}
	return y + (n ? 10 : 0);
}

/* How to end their being here, or to let them be. */
static void add_door(struct qoo_qooers *app, struct qoo_person *who, int *x, int y) {
	struct qoo_grant *grant = lent_to(who);
	enum does does = DO_NOTHING;
	const char *label = "";
	int how = DANGER;
	if (!can_change(app, who)) {
		return;
	} else if (grant) {
		does = DO_END;
		label = grant->guest ? "Show out" : "End the loan";
	} else if (who->account[0] && !qoo_person_named(who)) {
		does = who->entry == QOO_ENTRY_IN ? DO_KEEP_OUT : DO_LET_IN;
		label = who->entry != QOO_ENTRY_IN ? "Let in" : is_here(who) ? "Show out" : "Keep out";
		how = who->entry == QOO_ENTRY_IN ? DANGER : STRONG;
	} else if (qoo_audience_of(who)) {
		does = DO_END;
		label = "Show out";
	}
	if (does) {
		int w = button_width(app, label);
		*x -= w;
		struct piece *p = add_button(app, PANE_PAGE, does, "door", label, how, *x, y, w);
		p->who = who->id;
		*x -= GAP;
	}
}

/* Where they are, if that is not where whoever looks is already. */
static struct qoo_output *elsewhere(struct qoo_qooers *app, struct qoo_person *who, int *desktop) {
	struct qoo_cursor *by = app->launcher->cursor, *cursor = qoo_person_cursor(who);
	struct qoo_output *at = NULL, *here = NULL;
	*desktop = cursor ? qoo_cursor_desktop(cursor, &at) : 0;
	return at && !who->outside && qoo_desktop_open_to(at, *desktop, by) &&
		(qoo_cursor_desktop(by, &here) != *desktop || here != at) ? at : NULL;
}

static void build_page(struct qoo_qooers *app, struct qoo_person *who) {
	struct qoo_cursor *by = app->launcher->cursor, *about = qoo_person_cursor(who);
	bool self = by->who == who, head = qoo_person_head(who), change = can_change(app, who);
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	const char *they = who->agent ? "it" : "they";
	char line[256], where[160];
	int right = x + w, face = 50, by_top = y + (face - button_height(app)) / 2, desktop;
	if (app->narrow) { // (then what is to be done with them is above their name)
		add_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, button_width(app, "‹  All"));
		by_top = y;
		y += button_height(app) + 14;
	}
	add_door(app, who, &right, by_top);
	struct qoo_output *at = elsewhere(app, who, &desktop);
	if (at) {
		const char *go = who->agent ? "Go to it" : "Go to them";
		int bw = button_width(app, go);
		right -= bw;
		struct piece *p = add_button(app, PANE_PAGE, DO_GO, "go", go, PLAIN, right, by_top, bw);
		p->who = who->id;
		about_desktop(p, at, desktop);
	}
	struct piece *p = add(app, PANE_PAGE, LOOK_FACE, DO_NOTHING, "", qoo_person_called(who), x, y, face, face);
	p->who = who->id;
	int name_w = (app->narrow ? x + w : right - 12) - x - face - 15;
	if (app->typing) {
		p = add(app, PANE_PAGE, LOOK_FIELD, DO_NOTHING, "name", app->text, x + face + 15, y,
			name_w > 260 ? 260 : name_w, 30);
	} else {
		p = add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "name", qoo_person_called(who), x + face + 15, y,
			name_w, 28);
		p->who = who->id;
		p->n = 1; // (as large as names of pages are)
	}
	whereabouts(who, by, where, sizeof(where));
	const char *login = qoo_person_named(who) ? "Named account" : who->login;
	snprintf(line, sizeof(line), "%s%s%s", login, login[0] ? "  ·  " : "", where);
	p = add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "about", line, x + face + 15, y + 30, name_w, 18);
	p->n = 2;
	y += face + 20;

	if (self || head) {
		y = add_text(app, PANE_PAGE, self ? "This is you. You are an admin: you may do and change "
			"everything." : who->owner ? "This machine is theirs. They are always an admin, and only "
			"they can open the admin screen." : "The admin screen of this machine. Only whoever it "
			"belongs to can open it, and what is done there is done as admin.", x, y, w) + 18;
	} else {
		snprintf(line, sizeof(line), who->entry == QOO_ENTRY_OUT ? "What %.40s may do, if let in" :
			"What %.40s may do in general", qoo_person_called(who));
		y = add_head(app, PANE_PAGE, line, x, y, w);
		static const int which[] = {0, 1, 2, 3, 4, 5};
		if (!who->admin) {
			y = add_ladder(app, DO_LEVEL, "level", who->id, which, RUNGS, rung_of(who), x, y, w) + GAP;
			if (who->level < QOO_SEE && qoo_has(who->most, QOO_USE) && !who->outside) {
				y = add_switch(app, DO_OPENS, "opens", "Open apps all the same",
					"Those they open are theirs, and they use them.", who->id, who->opens, x, y, w) + GAP;
			}
		}
		if (!who->agent && !who->outside && who->entry == QOO_ENTRY_IN) {
			y = add_switch(app, DO_ADMIN, "admin", "Admin", "May do everything, and change what "
				"others may. Not open the admin screen: that is the owner’s.", who->id, who->admin,
				x, y, w) + GAP;
		}
		y += 10;
	}
	bool limits = can_limit(app, who);
	if (limits && !who->outside) {
		y = add_head(app, PANE_PAGE, "On each desktop", x, y, w);
		y = add_text(app, PANE_PAGE, "What is set for a desktop counts there, instead of what is above.",
			x, y - 5, w) + 8;
		if (who->nkeeps) {
			snprintf(line, sizeof(line), "For now %s %s kept to a desktop, and off all others. "
				"More… has a way to end that.", they, who->agent ? "is" : "are");
			y = add_text(app, PANE_PAGE, line, x, y - 2, w) + 8;
		}
		y = add_desktops(app, who, x, y, w) + 4;
	}
	if (limits) {
		y = add_windows(app, who, x, y, w);
	}
	/* The rest, which is seldom needed. */
	struct qoo_grant *grant = lent_to(who);
	const struct { bool there; enum does does; const char *id, *label; int how; } last[] = {
		{(about && !is_main(who)) || qoo_person_named(who), DO_RENAME, "rename", "Rename", QUIET},
		{about != NULL, DO_COLOR, "colour", "Change colour", QUIET},
		{grant && change, DO_PAUSE, "pause", grant && grant->paused ? "Go on" : "Pause", QUIET},
		{!about && who->stays && !who->owner && !qoo_audience_of(who), DO_FORGET, "forget",
			qoo_person_named(who) ? "Remove this account" : "Forget them", QUIET},
		{change && is_somebody(who), DO_MORE, "more", "More…", QUIET},
	};
	int lx = x;
	y += 4;
	for (size_t i = 0; i < sizeof(last) / sizeof(last[0]); i++) {
		int bw = last[i].there ? button_width(app, last[i].label) : 0;
		if (!bw) {
			continue;
		} else if (lx > x && lx + bw > x + w) {
			lx = x;
			y += button_height(app) + GAP;
		}
		p = add_button(app, PANE_PAGE, last[i].does, last[i].id, last[i].label, last[i].how, lx, y, bw);
		p->who = who->id;
		lx += bw + GAP;
	}
	app->full[PANE_PAGE] += 18;
}

/* They were here a moment ago. */
static void build_gone(struct qoo_qooers *app) {
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	if (app->narrow) {
		add_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, button_width(app, "‹  All"));
		y += button_height(app) + 14;
	}
	char line[96];
	snprintf(line, sizeof(line), "%s has gone", app->left);
	struct piece *p = add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "gone", line, x, y, w, 28);
	p->n = 1;
	add_text(app, PANE_PAGE, "Choose somebody in the list to see what they may do.", x, y + 34, w);
}

/* How somebody comes here who has not been yet. */
static void build_invite(struct qoo_qooers *app, struct qoo_server *server) {
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	if (app->narrow) {
		add_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, button_width(app, "‹  All"));
		y += button_height(app) + 14;
	}
	w = w > 560 ? 560 : w;
	struct piece *p = add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "invite-title", "Invite somebody",
		x, y, w, 28);
	p->n = 1;
	y += 40;
	const char *address = server->address;
	bool signs = address[0] ? server->address_signs : qoo_people_owned(server);
	const char *const steps[][2] = {
		{address[0] ? "1.  They open this in a browser" : "1.  Send them the link you use yourself",
			"They open it in a browser."},
		{signs ? "2.  They are signed in to Tailscale" : "2.  They say what they are called", signs ?
			"Somebody who is not on your tailnet: share this machine with them, in Tailscale’s "
			"admin console under Machines." : "And have a screen of their own at once. Anybody who "
			"can reach the address can do that."},
		{!signs ? "3.  You say what they may do" : qoo_signin_open(server) ? "3.  They come in at once" :
			"3.  You let them in", signs && !qoo_signin_open(server) ? "They are at the top of the list "
			"here, under Want to come in, and a question comes up on the admin screen." :
			"They are in the list here. What they may do at first is under Somebody new."},
	};
	for (int i = 0; i < 3; i++) {
		char id[48];
		snprintf(id, sizeof(id), "step-%d", i + 1);
		add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, steps[i][0], x, y, w, 24);
		if (i == 0 && address[0]) {
			int h = qoo_text_block(NULL, FONT, address, 0, 0, w - 22, 6, NULL);
			p = add(app, PANE_PAGE, LOOK_TEXT, DO_NOTHING, "address", "", x + 22, y + 30, w - 22, h);
			qoo_text_copy(p->note, sizeof(p->note), address);
			p->on = true;
			y += h - 18;
			const char *copy = strcmp(app->copied, address) ? "Copy it" : "Copied, here in qoo";
			p = add_button(app, PANE_PAGE, DO_COPY, "copy", copy, PLAIN, x + 22, y + 58,
				button_width(app, copy));
			qoo_text_copy(p->note, sizeof(p->note), address);
			y += 58 + button_height(app) + 20;
			continue;
		}
		y = add_text(app, PANE_PAGE, steps[i][1], x + 22, y + 26, w - 22) + 18;
	}
}

/* One more account for the owner, by its name. */
static void build_make(struct qoo_qooers *app, struct qoo_cursor *by) {
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	if (app->narrow) {
		add_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, button_width(app, "‹  All"));
		y += button_height(app) + 14;
	}
	w = w > 560 ? 560 : w;
	struct piece *p = add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "make-title", "New named account",
		x, y, w, 28);
	p->n = 1;
	char line[256];
	snprintf(line, sizeof(line), "It has a screen and rights of its own: one for work, say, that has only "
		"the desktops for that. %s can come in as it, on the page where %s a screen.",
		qoo_person_head(by->who) ? "Only you" : "Only the owner",
		qoo_person_head(by->who) ? "you choose" : "they choose");
	y = add_text(app, PANE_PAGE, line, x, y + 38, w) + 18;
	y = add_head(app, PANE_PAGE, "What it is called", x, y, w);
	int bw = button_width(app, "Make it"), room = w - bw - GAP;
	app->typing = true;
	add(app, PANE_PAGE, LOOK_FIELD, DO_NOTHING, "make-name", app->text, x, y, room > 260 ? 260 : room,
		button_height(app));
	p = add_button(app, PANE_PAGE, DO_MAKE, "make", "Make it", STRONG, x + (room > 260 ? 260 : room) + GAP, y, bw);
	p->off = !app->text[0];
	add_text(app, PANE_PAGE, "What it may do is next.", x, y + button_height(app) + 12, w);
}

/* ---- the table -------------------------------------------------------------------- */

static void build_table(struct qoo_qooers *app, struct qoo_server *server) {
	struct place all[MOST_PLACES];
	int n = places(server, all, MOST_PLACES);
	int x = app->narrow ? EDGE : 24, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 10 : 18;
	int names = app->narrow ? w * 34 / 100 : 236, least = app->narrow ? 66 : 104;
	int room = (w - names) / (least + GAP);
	app->columns = room - 1 < n ? room - 1 : n;
	app->columns = app->columns < 1 ? 1 : app->columns;
	if (app->first > n - app->columns) app->first = n - app->columns;
	if (app->first < 0) app->first = 0;
	int each = (w - names) / (app->columns + 1) - GAP;
	/* What each column is stays where it is, however far down the names go. */
	struct wlr_box *page = &app->view[PANE_PAGE], *top = &app->view[PANE_TOP];
	*top = *page;
	// Leave space for two whole rows on a phone on its side.
	int gap = page->height < 330 ? 2 : GAP;
	if (page->height < 330) y = 6;
	y = add_text(app, PANE_TOP, "What is set for a desktop counts more than what is set in general. "
		"What is set for a window counts most.", x, y, w) + gap;
	bool beside = app->searchable && n > app->columns && w >= 540;
	int find_w = beside ? w - 280 : w;
	if (find_w > 360) find_w = 360;
	if (app->searchable) {
		add_find(app, PANE_TOP, x, y, find_w);
		if (!beside) y += button_height(app) + gap;
	}
	if (n > app->columns) { // (the others are to the left and right of those)
		int bw = app->touch ? 46 : 38;
		struct piece *p = add_button(app, PANE_TOP, DO_COLUMNS, "before", "‹", QUIET,
			x + w - 2 * bw - GAP, y, bw);
		p->desktop = -1;
		p->off = app->first == 0;
		p = add_button(app, PANE_TOP, DO_COLUMNS, "after", "›", QUIET, x + w - bw, y, bw);
		p->desktop = 1;
		p->off = app->first + app->columns >= n;
		char line[80];
		if (app->columns > 1) {
			snprintf(line, sizeof(line), "Desktops %d to %d of %d", app->first + 1,
				app->first + app->columns, n);
		} else {
			snprintf(line, sizeof(line), "Desktop %d of %d", app->first + 1, n);
		}
		int skip = beside ? find_w + 2 * GAP : 0;
		p = add(app, PANE_TOP, LOOK_TITLE, DO_NOTHING, "which", line, x + skip, y,
			w - skip - 2 * bw - 2 * GAP, button_height(app));
		p->n = 2;
		y += button_height(app) + gap;
	}
	int heading = 22;
	add(app, PANE_TOP, LOOK_HEAD, DO_NOTHING, "column-0", app->narrow ? "General" : "In general",
		x + names + GAP, y, each, 22);
	for (int c = 0; c < app->columns && c < n; c++) {
		char id[48], name[96];
		const struct place *at = &all[app->first + c];
		desktop_name(app, at->output, at->desktop, name, sizeof(name));
		snprintf(id, sizeof(id), "column-%d", app->first + c + 1);
		// Leave room for the rows on a short screen. The picker has the full name.
		int h = heading_height(name, each);
		if (h > page->height / 6) h = 22;
		add(app, PANE_TOP, LOOK_HEAD, DO_NOTHING, id, name, x + names + GAP + (c + 1) * (each + GAP),
			y, each, h);
		if (h > heading) heading = h;
	}
	top->height = app->full[PANE_TOP] = y + heading + 4;
	page->y += top->height;
	page->height -= top->height;
	y = 2;
	int h = app->touch ? 48 : 42;
	struct wl_list *link = server->people.next;
	bool last = false;
	while (!last) {
		struct qoo_person *who = NULL;
		if (link == &server->people) {
			if (app->find[0]) break; // A search must not offer to change everybody else.
			last = true; // (whoever is not in it)
		} else {
			who = wl_container_of(link, who, link);
			link = link->next;
			if (!is_somebody(who) || who->outside || !matches(app, who)) {
				continue;
			}
		}
		char id[48];
		uint32_t of = who ? who->id : 0;
		snprintf(id, sizeof(id), "row-%u", of);
		struct piece *p = add(app, PANE_PAGE, LOOK_PERSON, who ? DO_PERSON : DO_NOTHING, id,
			who ? qoo_person_called(who) : app->narrow ? "Others" : "Everybody else", x, y, names, h);
		p->who = of;
		p->n = -1; // (no more than the name)
		if (who && who->admin) { // (the same everywhere, and nothing to press)
			int columns = 1 + (app->columns < n ? app->columns : n);
			snprintf(id, sizeof(id), "cell-%u", of);
			p = add(app, PANE_PAGE, LOOK_CELL, DO_NOTHING, id, "Everything", x + names + GAP, y,
				columns * (each + GAP) - GAP, h);
			snprintf(p->note, sizeof(p->note), "%s", rungs[RUNGS - 1].name);
			p->who = of;
			p->n = RUNGS - 1;
			p->off = true;
			y += h + GAP;
			continue;
		}
		for (int c = -1; c < app->columns && c < n; c++) {
			const struct place *at = c < 0 ? NULL : &all[app->first + c];
			bool said = true;
			enum qoo_why why = QOO_WHY_PERSON;
			int rung = at ? rung_on(server, who, at->output, at->desktop, &said, &why) :
				!who ? rung_for(qoo_level_chosen(server, false), false) : rung_of(who);
			snprintf(id, sizeof(id), "cell-%u-%d", of, at ? app->first + c + 1 : 0);
			p = add(app, PANE_PAGE, LOOK_CELL, at ? DO_ASK_DESK : DO_ASK_LEVEL, id, why == QOO_WHY_KEPT ?
				"Kept off" : rungs[rung].word, x + names + GAP + (c + 1) * (each + GAP), y, each, h);
			snprintf(p->note, sizeof(p->note), "%s", rungs[rung].name);
			p->who = of;
			p->n = rung;
			p->said = at ? said : false;
			p->on = !at;
			p->off = !can_limit(app, who);
			if (at) {
				about_desktop(p, at->output, at->desktop);
			}
		}
		y += h + GAP;
	}
	if (y == 2) {
		no_match(app, PANE_PAGE, x, y, w);
	} else {
		add_text(app, PANE_PAGE, "Press a square to change it. A frame marks a setting for that desktop.", x, y + 6, w);
	}
	app->full[PANE_PAGE] += 16;
}

/* ---- somebody new ------------------------------------------------------------------ */

/* What an agent may do, unless something else is said when it is lent a cursor. */
static int agents_rung(struct qoo_server *server) {
	const char *acts = qoo_setting_get(server, "agent.control");
	enum qoo_level level = qoo_level_chosen(server, true);
	return acts && !strcmp(acts, "off") ? 2 : level == QOO_SEE ? RUNG_OWN : rung_for(level, false);
}

static void build_new(struct qoo_qooers *app, struct qoo_server *server) {
	static const char *const entry[2][3] = {
		{"Ask me first", "ask", "A question comes up on the admin screen, and in the list here"},
		{"Let them in", "in", "They come in at once, and may do what is said below"}};
	static const int people[] = {0, 1, 2, 4, 5}, agents[] = {2, 3, 4, 5};
	int x = app->narrow ? EDGE : 24, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	w = w > 760 ? 760 : w;
	y = add_head(app, PANE_PAGE, "Somebody who signs in", x, y, w);
	int each = (w - GAP) / 2, note = 0;
	for (int i = 0; i < 2; i++) {
		int h = qoo_text_block(NULL, FONT_SMALL, entry[i][2], 0, 0, each - 20, 4, NULL);
		note = h > note ? h : note;
	}
	for (int i = 0; i < 2; i++) {
		char id[48];
		snprintf(id, sizeof(id), "entry-%s", entry[i][1]);
		struct piece *p = add(app, PANE_PAGE, LOOK_CARD, DO_NEW_ENTRY, id, entry[i][0],
			x + i * (each + GAP), y, each, 26 + high(FONT_BOLD) + note);
		qoo_text_copy(p->note, sizeof(p->note), entry[i][2]);
		p->n = i;
		p->on = qoo_signin_open(server) == (i == 1);
	}
	y += 26 + high(FONT_BOLD) + note + 22;
	y = add_head(app, PANE_PAGE, "What somebody new may do", x, y, w);
	y = add_ladder(app, DO_NEW_PEOPLE, "new", 0, people, 5,
		rung_for(qoo_level_chosen(server, false), false), x, y, w) + 22;
	y = add_head(app, PANE_PAGE, "What an agent may do, if you say nothing else when you lend", x, y, w);
	y = add_ladder(app, DO_NEW_AGENTS, "agents", 0, agents, 4, agents_rung(server), x, y, w) + 22;
	y = add_text(app, PANE_PAGE, "What is said of somebody, of a desktop or of a window comes before "
		"this. And what somebody has opened is theirs.", x, y, w) + 22;
	y = add_head(app, PANE_PAGE, "Another mouse or keyboard at this machine", x, y, w);
	add_button(app, PANE_PAGE, DO_ADD, "add", "+  A qooer for it", QUIET, x, y,
		button_width(app, "+  A qooer for it"));
	y += button_height(app) + 8;
	char line[256];
	snprintf(line, sizeof(line), "Then hold %s and press its number on that keyboard, or click with "
		"that mouse while holding it.", server->mod == WLR_MODIFIER_ALT ? "Alt" : "Super");
	add_text(app, PANE_PAGE, line, x, y, w);
	app->full[PANE_PAGE] += 18;
}

/* ---- the list of levels that comes up for one of them -------------------------------- */

static void build_pick(struct qoo_qooers *app) {
	struct qoo_server *server = app->launcher->cursor->server;
	const struct piece *of = &app->asks;
	struct qoo_person *who = of->who ? qoo_person_by_id(server, of->who) : NULL;
	struct qoo_output *output = of->screen[0] ? qoo_output_by_name(server, of->screen) : NULL;
	struct qoo_toplevel *window = of->window ? qoo_toplevel_by_id(server, of->window) : NULL;
	const struct piece *from = NULL;
	for (int i = 0; i < app->n; i++) {
		from = !strcmp(app->pieces[i].id, of->id) ? &app->pieces[i] : from;
	}
	/* (What it was about may have gone.) */
	if (!from || from->off || (of->who && !who) || (of->does == DO_ASK_DESK && (!output ||
			of->desktop >= output->ndesktops || output->desktop_owner[of->desktop])) ||
			(of->does == DO_ASK_WINDOW && (!window || !window->mapped))) {
		app->asks.does = DO_NOTHING;
		return;
	}
	struct piece at = *from; // (they move when there are more)
	char title[176], name[96] = "", undo[96] = "";
	if (output) {
		desktop_name(app, output, of->desktop, name, sizeof(name));
	}
	snprintf(title, sizeof(title), "%.60s%s%.90s", who ? qoo_person_called(who) : "Everybody else",
		of->does == DO_ASK_LEVEL ? ", in general" : of->does == DO_ASK_WINDOW ? " and " : " on ",
		of->does == DO_ASK_WINDOW ? qoo_toplevel_title(window) : name);
	/* What follows, if nothing is said of this alone. */
	bool can_undo = of->does != DO_ASK_LEVEL;
	if (of->does == DO_ASK_DESK) {
		enum qoo_level all = output->desktop_access[of->desktop].everyone;
		int rung = who && all && !(who->outside && all > who->level) ?
			rung_for(all, false) : who ? rung_of(who) :
			rung_for(qoo_level_chosen(server, false), false);
		snprintf(undo, sizeof(undo), "%s: %s", who && all ? "As for everybody else there" :
			"As in general", rungs[rung].word);
	} else if (can_undo) {
		snprintf(undo, sizeof(undo), who && qoo_window_own(who, window) ? "It is theirs: All" :
			"As the desktop it is on");
	}
	int w = 330, row = app->touch ? 50 : 44, y = 8;
	w = w > app->w - 16 ? app->w - 16 : w;
	add(app, PANE_PICK, LOOK_PLATE, DO_NOTHING, "plate", "", 0, 0, w, 10);
	int plate = app->n - 1;
	int heading = heading_height(title, w - 28);
	add(app, PANE_PICK, LOOK_HEAD, DO_NOTHING, "pick-title", title, 14, y, w - 28, heading);
	y += heading + 4;
	if (can_undo) {
		struct piece *p = add(app, PANE_PICK, LOOK_OPTION, DO_PICK, "pick-undo", undo, 6, y, w - 12, 34);
		p->n = -1;
		p->on = !at.said;
		y += 36;
	}
	for (int i = 0; i < RUNGS; i++) {
		if (i == RUNG_OWN && (of->does != DO_ASK_LEVEL || !who)) {
			continue;
		}
		char id[48];
		const char *no = never(who, i, of->does == DO_ASK_WINDOW);
		snprintf(id, sizeof(id), "pick-%s", rungs[i].name);
		struct piece *p = add(app, PANE_PICK, LOOK_OPTION, DO_PICK, id, rungs[i].word, 6, y, w - 12, row);
		qoo_text_copy(p->note, sizeof(p->note), no ? no : rungs[i].says);
		p->n = i;
		p->on = i == at.n && (at.said || !can_undo);
		p->off = no != NULL;
		y += row;
	}
	y += 8;
	app->pieces[plate].box.height = y;
	app->full[PANE_PICK] = y;
	/* Under what it is about or, where there is no room, over it or beside it. */
	const struct wlr_box *view = &app->view[at.pane];
	int px = view->x + at.box.x + at.box.width - w, py = view->y + at.box.y - app->scroll[at.pane];
	int below = py + at.box.height + 4;
	int h = y > app->h - 16 ? app->h - 16 : y;
	int top = below + h <= app->h - 8 ? below : py - 4 - h >= 8 ? py - 4 - h : app->h - 8 - h;
	app->view[PANE_PICK] = (struct wlr_box){px < 8 ? 8 : px, top, w, h};
}

/* ---- all of it ---------------------------------------------------------------------- */

static void clamp(struct qoo_qooers *app) {
	for (int p = 0; p < PANES; p++) {
		if (p == PANE_LIST && !app->view[p].height) {
			continue; // Back on a phone returns to the same place in the list.
		}
		if (p == PANE_PICK && app->asks.does && !app->view[p].height) {
			continue; // (that is not made yet: it goes by where the others are)
		}
		int most = app->full[p] - app->view[p].height;
		if (app->scroll[p] > most) app->scroll[p] = most;
		if (app->scroll[p] < 0) app->scroll[p] = 0;
	}
}

/* False: it is not for them any more. */
static bool build(struct qoo_qooers *app) {
	struct qoo_cursor *by = app->launcher->cursor;
	struct qoo_server *server = by->server;
	if (!qoo_cursor_admin(by) || qoo_lent(by)) {
		return false;
	}
	struct wlr_box area;
	qoo_cursor_glass_area(by, app->ax, app->ay, &area);
	if (area.width <= 0) {
		area = (struct wlr_box){0, 0, 1280, 720};
	}
	app->touch = qoo_phone_area(&area);
	app->w = area.width - 16 < MOST_W ? area.width - 16 : MOST_W;
	app->h = area.height - 16 < MOST_H ? area.height - 16 : MOST_H;
	app->narrow = app->w < NARROW;
	/* Whoever it is about may have gone. Then it says that, and not what somebody else may
	 * do: a click or a key that was on its way was not meant for them. */
	struct qoo_person *who = qoo_person_by_id(server, app->who), *each;
	if (who && who->entry != QOO_ENTRY_ASKED && (is_here(who) || who->stays)) {
		snprintf(app->left, sizeof(app->left), "%s", qoo_person_called(who));
	} else if (app->left[0]) {
		app->typing = false;
		app->who = 0;
		who = NULL;
	} else {
		who = NULL;
		wl_list_for_each(each, &server->people, link) {
			if (is_here(each) && (!who || (who == by->who || qoo_person_head(who)))) {
				who = each;
			}
		}
		who = who ? who : by->who;
		app->who = who->id;
		app->scroll[PANE_PAGE] = 0;
	}
	int people = 0;
	wl_list_for_each(each, &server->people, link) {
		if (each->stays || is_here(each)) people++;
	}
	app->searchable = people >= 10;
	if (!app->searchable) app->find[0] = '\0';
	app->n = 0;
	memset(app->full, 0, sizeof(app->full));
	memset(app->view, 0, sizeof(app->view));
	bool list = app->tab == TAB_PEOPLE && !(app->narrow && app->page);
	int side = !list ? 0 : app->narrow ? app->w - 4 : app->w < 900 ? 290 : LIST_W;
	int under = app->h - HEAD_H - 2;
	app->view[PANE_FRAME] = (struct wlr_box){0, 0, app->w, app->h};
	app->view[PANE_LIST] = (struct wlr_box){2, HEAD_H, side, list ? under - FOOT_H : 0};
	app->view[PANE_PAGE] = (struct wlr_box){2 + side, HEAD_H, app->w - 4 - side,
		app->narrow && list ? 0 : under};

	/* The names of the pages, and the way out. (On a phone there may be no Escape key.) */
	int x = 16, closes = app->touch ? 44 : 34;
	int title = wide("Sans Bold 13", "Qooers"), all = 0, gap = app->narrow ? 14 : 22;
	for (int t = 0; t < TABS; t++) {
		all += wide(FONT, tab_names[t]) + gap;
	}
	if (x + title + gap + all + closes <= app->w) {
		struct piece *p = add(app, PANE_FRAME, LOOK_TITLE, DO_NOTHING, "title", "Qooers", x, 0, title + 2, HEAD_H);
		p->n = 3;
		x += title + gap;
	}
	int spare = app->w - closes - x - all;
	for (int t = 0; t < TABS; t++) {
		char id[48];
		int tw = wide(FONT, tab_names[t]);
		tw = spare < 0 ? tw + spare / TABS : tw; // (there is not even room for those)
		snprintf(id, sizeof(id), "tab-%s", tab_ids[t]);
		struct piece *p = add(app, PANE_FRAME, LOOK_TAB, DO_TAB, id, tab_names[t], x - gap / 2, 0,
			tw + gap, HEAD_H);
		p->n = t;
		p->on = t == (int)app->tab;
		x += tw + gap;
	}
	add(app, PANE_FRAME, LOOK_CLOSE, DO_CLOSE, "close", "", app->w - closes - 4, (HEAD_H - closes) / 2,
		closes, closes);

	if (app->tab == TAB_TABLE) {
		build_table(app, server);
	} else if (app->tab == TAB_NEW) {
		build_new(app, server);
	} else {
		if (list) {
			build_list(app, server);
		}
		if (!app->narrow || app->page) {
			if (app->aside == ASIDE_INVITE) {
				build_invite(app, server);
			} else if (app->aside == ASIDE_MAKE) {
				build_make(app, by);
			} else if (who && list && !app->typing && !matches(app, who)) {
				// Never offer to change somebody who is hidden by the search.
				add_text(app, PANE_PAGE, "Choose a name to see what they may do.",
					26, 20, app->view[PANE_PAGE].width - 52);
			} else if (who) {
				build_page(app, who);
			} else {
				build_gone(app);
			}
		}
	}
	clamp(app);
	if (app->asks.does) {
		build_pick(app);
		clamp(app);
	}
	app->drawn = 0xcbf29ce484222325u;
	app->drawn = mixed(app->drawn, app->pieces, (size_t)app->n * sizeof(app->pieces[0]));
	app->drawn = mixed(app->drawn, app->view, sizeof(app->view));
	app->drawn = mixed(app->drawn, app->scroll, sizeof(app->scroll));
	wl_list_for_each(each, &server->people, link) {
		app->drawn = mixed(app->drawn, each->color, sizeof(each->color));
	}
	return true;
}

/* ---- drawing ---------------------------------------------------------------------------- */

static void fill(cairo_t *cr, const struct wlr_box *b, double r, double red, double green, double blue,
		double alpha) {
	qoo_rounded_rect(cr, b->x, b->y, b->width, b->height, r);
	cairo_set_source_rgba(cr, red, green, blue, alpha);
	cairo_fill(cr);
}

static void frame(cairo_t *cr, const struct wlr_box *b, double r, double width, const float *c, double alpha) {
	qoo_rounded_rect(cr, b->x + width / 2, b->y + width / 2, b->width - width, b->height - width, r);
	cairo_set_source_rgba(cr, c[0], c[1], c[2], alpha);
	cairo_set_line_width(cr, width);
	cairo_stroke(cr);
}

/* In the middle of a line that is as high as the box. */
static int line_in(cairo_t *cr, const char *font, const char *text, double x, const struct wlr_box *b,
		int room, const float *color) {
	return qoo_text_draw(cr, font, text, x, b->y + (b->height - high(font)) / 2.0, room, color);
}

/* (Of nobody in particular, with no name: a question mark.) */
static void draw_face(cairo_t *cr, struct qoo_person *who, const char *name, double x, double y, double size,
		bool away) {
	static const float nobody[3] = {0.93f, 0.82f, 0.34f};
	const float *c = who ? who->color : name ? agent_color : nobody;
	cairo_push_group(cr);
	cairo_new_path(cr);
	cairo_arc(cr, x + size / 2, y + size / 2, size / 2, 0, 2 * M_PI);
	cairo_set_source_rgb(cr, c[0], c[1], c[2]);
	cairo_fill(cr);
	if (who && is_main(who)) {
		cairo_save(cr);
		cairo_translate(cr, x + size / 2, y + size / 2);
		cairo_scale(cr, size / 24, size / 24);
		cairo_set_source_rgb(cr, dark_color[0], dark_color[1], dark_color[2]);
		qoo_draw_shield(cr, -5.5, -6);
		cairo_restore(cr);
	} else {
		char letter[8] = "?", font[32];
		if (name && name[0]) {
			int n = 1;
			while (((unsigned char)name[n] & 0xc0) == 0x80 && n < 6) {
				n++;
			}
			snprintf(letter, sizeof(letter), "%.*s", n, name);
			if (letter[0] >= 'a' && letter[0] <= 'z') {
				letter[0] -= 'a' - 'A';
			}
		}
		snprintf(font, sizeof(font), "Sans Bold %d", (int)(size * 0.36));
		int w, h;
		qoo_text_size(font, letter, 0, &w, &h);
		qoo_text_draw(cr, font, letter, x + (size - w) / 2, y + (size - h) / 2, 0, dark_color);
	}
	cairo_pop_group_to_source(cr);
	cairo_paint_with_alpha(cr, away ? 0.42 : 1);
}

static int draw_tag(cairo_t *cr, struct qoo_person *who, double x, double middle) {
	const char *tag = tag_of(who);
	if (!tag[0]) {
		return 0;
	}
	const float *c = who->agent || who->outside ? agent_color : who->admin ? gold_color : dim_color;
	int w, h;
	qoo_text_size("Sans 8", tag, 0, &w, &h);
	qoo_rounded_rect(cr, x, middle - 8.5, w + 14, 17, 8.5);
	cairo_set_source_rgba(cr, c[0], c[1], c[2], 0.17);
	cairo_fill(cr);
	qoo_text_draw(cr, "Sans 8", tag, x + 7, middle - h / 2.0, 0, c);
	return w + 14;
}

static int tag_width(struct qoo_person *who) {
	const char *tag = who ? tag_of(who) : "";
	return tag[0] ? wide("Sans 8", tag) + 14 + 7 : 0;
}

static void draw_person(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b) {
	struct qoo_person *who = p->who ? qoo_person_by_id(app->launcher->cursor->server, p->who) : NULL;
	bool brief = p->n < 0, tight = brief && app->narrow;
	struct wlr_box line = *b; // (of a card with buttons below it, that is the rest)
	if (p->said && p->n == 8) {
		line.height -= button_height(app) + 8;
	}
	if (p->on) {
		fill(cr, b, 9, 0.15, 0.25, 0.37, 1);
	} else if (p->said) {
		fill(cr, b, 9, 0.17, 0.19, 0.23, 1);
		frame(cr, b, 9, 1, text_color, 0.14);
	}
	int size = tight ? 22 : 32;
	double x = b->x + (brief ? 2 : 9);
	draw_face(cr, who, who || p->window ? p->label : NULL, x, line.y + (line.height - size) / 2.0, size, who && !is_here(who) && !p->said);
	x += size + (tight ? 6 : 11);
	int right = b->x + b->width - 8;
	if (!brief && !p->said && p->screen[0]) {
		const char *word = p->screen; // (what they may do)
		int w = wide(FONT_SMALL, word) + 16;
		struct wlr_box chip = {right - w, line.y + (line.height - 22) / 2, w, 22};
		fill(cr, &chip, 7, 1, 1, 1, 0.07);
		line_in(cr, FONT_SMALL, word, chip.x + 8, &chip, 0, dim_color);
		right -= w + 8;
	} else if (p->said) {
		right -= p->n;
	}
	int tag = tight ? 0 : tag_width(who), room = right - (int)x - tag;
	int w, h = high(FONT), small = high(FONT_SMALL);
	qoo_text_size(tight ? "Sans 10" : FONT, p->label, room, &w, NULL);
	double top = brief ? line.y + (line.height - h) / 2.0 : line.y + (line.height - h - small - 1) / 2.0;
	qoo_text_name(cr, tight ? "Sans 10" : FONT, p->label, x, top, room, text_color);
	if (tag && who) {
		draw_tag(cr, who, x + w + 7, top + h / 2.0 + 0.5);
	}
	if (!brief) {
		qoo_text_draw(cr, FONT_SMALL, p->note, x, top + h + 1, right - (int)x, dim_color);
	}
}

/* A desktop, with what this one would find there. */
static void draw_picture(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b) {
	struct qoo_server *server = app->launcher->cursor->server;
	struct qoo_person *who = qoo_person_by_id(server, p->who);
	struct qoo_output *output = qoo_output_by_name(server, p->screen);
	if (!who || !output || p->desktop >= output->ndesktops) {
		return;
	}
	if (p->n == 0) {
		fill(cr, b, 8, 0.15, 0.155, 0.175, 1);
		frame(cr, b, 8, 1, text_color, 0.10);
	}
	enum { MOST = 40 };
	struct qoo_back items[MOST + 1];
	int n = 0;
	items[0] = (struct qoo_back){.plane = false, .screen = {0, 0, output->box.width, output->box.height}};
	struct qoo_toplevel *window;
	wl_list_for_each_reverse(window, &server->toplevels, link) { // (the one on top last)
		enum qoo_level level = window_on(window, output, p->desktop) && n < MOST ?
			qoo_level_of(who, window, NULL) : QOO_NOTHING;
		if (level <= QOO_NOTHING) {
			continue;
		}
		struct qoo_back *it = &items[n++];
		struct qoo_person *opened = qoo_person_by_id(server, window->opened_by);
		*it = (struct qoo_back){.name = app_of(window), .color = {0.55f, 0.58f, 0.64f},
			.plane = qoo_plane_on(output, p->desktop), .blank = level == QOO_BOX,
			.screen = {0, 0, output->box.width, output->box.height}};
		it->icon = window->xdg_toplevel->app_id ?
			qoo_icon_for_app_id(server, window->xdg_toplevel->app_id) : NULL;
		if (opened && !it->blank) {
			memcpy(it->color, opened->color, sizeof(it->color));
		}
		qoo_toplevel_frame_box(window, &it->box);
		it->box.x -= output->box.x;
		it->box.y -= output->box.y;
	}
	if (n > 0 || p->n > 0) {
		qoo_back_picture(cr, items, 0, n, -1, b->x, b->y, b->width, b->height);
	} else {
		int w;
		qoo_text_size(FONT_SMALL, "Not there for them", b->width - 12, &w, NULL);
		line_in(cr, FONT_SMALL, "Not there for them", b->x + (b->width - w) / 2.0, b, b->width - 12, faint_color);
	}
}

static void draw_piece(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b,
		bool lit) {
	static const double levels[RUNGS][3] = {{0.14, 0.145, 0.165}, {0.20, 0.21, 0.235}, {0.17, 0.205, 0.265},
		{0.17, 0.25, 0.345}, {0.17, 0.29, 0.44}, {0.17, 0.35, 0.56}};
	static const float blue[4] = {0.42f, 0.64f, 1.0f, 1.0f};
	struct qoo_server *server = app->launcher->cursor->server;
	const float *own = app->launcher->cursor->color;
	double radius = 8;
	int w;
	switch (p->look) {
	case LOOK_TAB:
		qoo_text_size(FONT, p->label, b->width, &w, NULL);
		line_in(cr, FONT, p->label, b->x + (b->width - w) / 2.0, b, b->width, p->on || lit ? text_color : dim_color);
		if (p->on) {
			cairo_set_source_rgb(cr, own[0], own[1], own[2]);
			cairo_rectangle(cr, b->x + (b->width - w) / 2.0 - 2, b->y + b->height - 2, w + 4, 2);
			cairo_fill(cr);
		}
		return;
	case LOOK_CLOSE: {
		double mx = b->x + b->width / 2.0, my = b->y + b->height / 2.0;
		if (lit || app->touch) {
			fill(cr, &(struct wlr_box){b->x + 4, b->y + 4, b->width - 8, b->height - 8}, 7, 1, 1, 1,
				lit ? 0.14 : 0.08);
		}
		cairo_set_source_rgb(cr, dim_color[0], dim_color[1], dim_color[2]);
		cairo_set_line_width(cr, 1.6);
		cairo_move_to(cr, mx - 4.5, my - 4.5);
		cairo_line_to(cr, mx + 4.5, my + 4.5);
		cairo_move_to(cr, mx + 4.5, my - 4.5);
		cairo_line_to(cr, mx - 4.5, my + 4.5);
		cairo_stroke(cr);
		return;
	}
	case LOOK_HEAD:
		if (b->height > 22) {
			qoo_text_block(cr, FONT_SMALL, p->label, b->x, b->y + (22 - high(FONT_SMALL)) / 2.0,
				b->width, 8, dim_color);
		} else {
			qoo_text_name(cr, FONT_SMALL, p->label, b->x, b->y + (b->height - high(FONT_SMALL)) / 2.0,
				b->width, dim_color);
		}
		return;
	case LOOK_TITLE: {
		const char *font = p->n == 1 ? FONT_NAME : p->n == 2 ? FONT_SMALL : p->n == 3 ? "Sans Bold 13" : FONT;
		struct qoo_person *who = p->n == 1 && p->who ? qoo_person_by_id(server, p->who) : NULL;
		int tag = tag_width(who);
		w = qoo_text_name(cr, font, p->label, b->x, b->y + (b->height - high(font)) / 2.0,
			b->width - tag, p->n == 2 ? dim_color : text_color);
		if (tag) {
			qoo_text_size(font, p->label, b->width - tag, &w, NULL);
			draw_tag(cr, who, b->x + w + 9, b->y + b->height / 2.0 + 1);
		}
		return;
	}
	case LOOK_TEXT:
		qoo_text_block(cr, p->on ? FONT : FONT_SMALL, p->note, b->x, b->y, b->width, 8,
			p->on ? text_color : dim_color);
		return;
	case LOOK_LINE:
		fill(cr, b, 0, 1, 1, 1, 0.08);
		return;
	case LOOK_PERSON:
		draw_person(cr, app, p, b);
		radius = 9;
		break;
	case LOOK_FACE: {
		struct qoo_person *who = qoo_person_by_id(server, p->who);
		draw_face(cr, who, p->label, b->x, b->y, b->width, who && !is_here(who));
		return;
	}
	case LOOK_BUTTON: {
		const float *color = p->off ? faint_color : p->n == DANGER ? danger_color :
			p->n == QUIET ? dim_color : text_color;
		if (p->n == STRONG) {
			fill(cr, b, 8, 0.29, 0.50, 0.94, 1);
		} else if (p->n == DANGER) {
			fill(cr, b, 8, 0.23, 0.15, 0.16, 1);
		} else {
			fill(cr, b, 8, 1, 1, 1, p->n == QUIET ? 0.055 : 0.11);
		}
		const char *font = p->n == QUIET ? "Sans 10" : "Sans Bold 10";
		qoo_text_size(font, p->label, b->width - 8, &w, NULL);
		line_in(cr, font, p->label, b->x + (b->width - w) / 2.0, b, b->width - 8, color);
		break;
	}
	case LOOK_CHIP: {
		if (p->said) {
			fill(cr, b, 8, 0.15, 0.25, 0.37, 1);
		} else {
			fill(cr, b, 8, 1, 1, 1, 0.07);
		}
		line_in(cr, FONT_SMALL, p->label, b->x + 10, b, b->width - 26, p->said ? text_color : dim_color);
		double cx = b->x + b->width - 14, cy = b->y + b->height / 2.0;
		cairo_set_source_rgb(cr, dim_color[0], dim_color[1], dim_color[2]);
		cairo_set_line_width(cr, 1.3);
		cairo_move_to(cr, cx - 3.5, cy - 1.5);
		cairo_line_to(cr, cx, cy + 2);
		cairo_line_to(cr, cx + 3.5, cy - 1.5);
		cairo_stroke(cr);
		break;
	}
	case LOOK_CARD:
		if (p->on) {
			fill(cr, b, 9, 0.15, 0.25, 0.37, 1);
			frame(cr, b, 9, 1.5, blue, 0.85);
		} else {
			fill(cr, b, 9, 1, 1, 1, p->off ? 0.02 : 0.05);
		}
		qoo_text_draw(cr, FONT_BOLD, p->label, b->x + 10, b->y + 11, b->width - 16,
			p->off ? faint_color : text_color);
		qoo_text_block(cr, FONT_SMALL, p->note, b->x + 10, b->y + 14 + high(FONT_BOLD), b->width - 20, 4,
			p->off ? faint_color : dim_color);
		radius = 9;
		break;
	case LOOK_PICTURE:
		draw_picture(cr, app, p, b);
		break;
	case LOOK_SWITCH: {
		fill(cr, b, 9, 1, 1, 1, 0.05);
		qoo_text_draw(cr, FONT, p->label, b->x + 12, b->y + 11, b->width - 90, text_color);
		qoo_text_block(cr, FONT_SMALL, p->note, b->x + 12, b->y + 12 + high(FONT), b->width - 90, 3, dim_color);
		struct wlr_box track = {b->x + b->width - 52, b->y + (b->height - 22) / 2, 40, 22};
		if (p->on) {
			fill(cr, &track, 11, 0.29, 0.50, 0.94, 1);
		} else {
			fill(cr, &track, 11, 1, 1, 1, 0.16);
		}
		cairo_new_path(cr);
		cairo_arc(cr, track.x + (p->on ? 29 : 11), track.y + 11, 8, 0, 2 * M_PI);
		cairo_set_source_rgb(cr, 0.95, 0.96, 0.98);
		cairo_fill(cr);
		break;
	}
	case LOOK_WINDOW: {
		struct qoo_toplevel *window = qoo_toplevel_by_id(server, p->window);
		fill(cr, &(struct wlr_box){b->x, b->y, app->view[PANE_PAGE].width - 2 * p->box.x, 1}, 0, 1, 1, 1, 0.07);
		if (window) {
			const char *id = window->xdg_toplevel->app_id;
			qoo_icon_draw(cr, id ? qoo_icon_for_app_id(server, id) : NULL, app_of(window), b->x,
				b->y + (b->height - 20) / 2.0, 20);
		}
		int room = b->width - 31;
		qoo_text_size(FONT, p->label, room, &w, NULL);
		int note = wide(FONT_SMALL, p->note);
		w = w > room - 60 && note ? (room > note + 90 ? room - note - 12 : room * 6 / 10) : w;
		line_in(cr, FONT, p->label, b->x + 31, b, w, text_color);
		line_in(cr, FONT_SMALL, p->note, b->x + 31 + w + 12, b, room - w - 12, dim_color);
		return;
	}
	case LOOK_CELL: {
		if (p->off) { // (nothing to press: it only says so)
			fill(cr, b, 9, 1, 1, 1, 0.045);
		} else {
			fill(cr, b, 9, levels[p->n][0], levels[p->n][1], levels[p->n][2], 1);
		}
		if (p->said) {
			frame(cr, b, 8, 2, blue, 0.9);
		}
		const char *font = p->said || p->on ? "Sans Bold 10" : "Sans 10";
		if (wide(font, p->label) > b->width - 8) {
			font = p->said || p->on ? "Sans Bold 8" : "Sans 8";
		}
		qoo_text_size(font, p->label, b->width - 6, &w, NULL);
		line_in(cr, font, p->label, b->x + (b->width - w) / 2.0, b, b->width - 6, p->n == 0 ? faint_color : p->said || p->on ? text_color : dim_color);
		radius = 9;
		break;
	}
	case LOOK_OPTION: {
		double cx = b->x + 17, cy = b->y + b->height / 2.0;
		cairo_new_path(cr);
		cairo_arc(cr, cx, cy, 6.5, 0, 2 * M_PI);
		if (p->on) {
			cairo_set_source_rgb(cr, 0.29, 0.50, 0.94);
			cairo_fill(cr);
			cairo_arc(cr, cx, cy, 2.5, 0, 2 * M_PI);
			cairo_set_source_rgb(cr, 1, 1, 1);
			cairo_fill(cr);
		} else {
			cairo_set_source_rgba(cr, 1, 1, 1, p->off ? 0.12 : 0.30);
			cairo_set_line_width(cr, 1.3);
			cairo_stroke(cr);
		}
		int room = b->width - 44;
		if (!p->note[0]) {
			line_in(cr, FONT, p->label, b->x + 34, b, room, text_color);
		} else {
			double top = b->y + (b->height - high(FONT) - high(FONT_SMALL)) / 2.0;
			qoo_text_draw(cr, FONT, p->label, b->x + 34, top, room, p->off ? faint_color : text_color);
			qoo_text_draw(cr, FONT_SMALL, p->note, b->x + 34, top + high(FONT), room,
				p->off ? faint_color : dim_color);
		}
		break;
	}
	case LOOK_FIELD:
		fill(cr, b, 7, 0.08, 0.09, 0.11, 1);
		bool editing = p->does != DO_FIND || (lit && app->keys && !app->typing);
		frame(cr, b, 7, 1.5, own, editing ? 1 : lit ? 0.65 : 0.24);
		if (p->does == DO_FIND && !p->label[0]) {
			line_in(cr, FONT, "Find people", b->x + 14, b, b->width - 22, dim_color);
		}
		// Editing happens at the end. Keep the last letter and caret together.
		w = wide(FONT, p->label);
		cairo_save(cr);
		cairo_rectangle(cr, b->x + 10, b->y, b->width - 20, b->height);
		cairo_clip(cr);
		int shift = w > b->width - 22 ? w - (b->width - 22) : 0;
		line_in(cr, FONT, p->label, b->x + 10 - shift, b, 0, text_color);
		cairo_restore(cr);
		if (!editing) return;
		w -= shift;
		cairo_set_source_rgb(cr, text_color[0], text_color[1], text_color[2]);
		cairo_rectangle(cr, b->x + 11 + (p->label[0] ? w : 0), b->y + 7, 1.3, b->height - 14);
		cairo_fill(cr);
		return;
	case LOOK_PLATE:
		fill(cr, b, 11, 0.155, 0.17, 0.205, 1);
		frame(cr, b, 11, 1, text_color, 0.20);
		return;
	}
	if (lit && p->does && !p->off) {
		fill(cr, b, radius, 1, 1, 1, 0.07);
		if (app->keys) {
			frame(cr, b, radius, 2, own, 1);
		}
	}
}

void qoo_qooers_render(struct qoo_launcher *launcher) {
	struct qoo_qooers *app = launcher->qooers;
	struct qoo_cursor *cursor = launcher->cursor;
	if (!app->placed || app->w != launcher->width || app->h != launcher->height) {
		struct wlr_box area;
		qoo_cursor_glass_area(cursor, app->ax, app->ay, &area);
		qoo_popup_place(launcher, area.x + (area.width - app->w) / 2, area.y + (area.height - app->h) / 2,
			app->w, app->h);
		app->placed = true;
	}
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin_at(qoo_own_dense(cursor), app->w, app->h, &buffer);
	if (!cr) {
		return;
	}
	const float *own = cursor->color;
	fill(cr, &(struct wlr_box){0, 0, app->w, app->h}, 12, own[0], own[1], own[2], 1);
	fill(cr, &(struct wlr_box){2, 2, app->w - 4, app->h - 4}, 10, 0.12, 0.13, 0.16, 1);
	cairo_save(cr);
	qoo_rounded_rect(cr, 2, 2, app->w - 4, app->h - 4, 10);
	cairo_clip(cr);
	fill(cr, &(struct wlr_box){2, 2, app->w - 4, HEAD_H - 2}, 0, 0.10, 0.105, 0.125, 1);
	fill(cr, &(struct wlr_box){2, HEAD_H - 1, app->w - 4, 1}, 0, 1, 1, 1, 0.08);
	const struct wlr_box *list = &app->view[PANE_LIST];
	if (list->height) {
		if (!app->narrow) {
			fill(cr, &(struct wlr_box){list->x + list->width - 1, HEAD_H, 1, app->h - HEAD_H - 2}, 0, 1, 1, 1, 0.08);
		}
		fill(cr, &(struct wlr_box){list->x, list->y + list->height, list->width - 1, 1}, 0, 1, 1, 1,
			app->full[PANE_LIST] > list->height ? 0.10 : 0);
	}
	cairo_restore(cr);
	for (int pane = 0; pane < PANES; pane++) {
		const struct wlr_box *view = &app->view[pane];
		if (wlr_box_empty(view)) {
			continue;
		}
		if (pane == PANE_PICK) { // (what is under it waits)
			qoo_rounded_rect(cr, 2, 2, app->w - 4, app->h - 4, 10);
			cairo_set_source_rgba(cr, 0.05, 0.055, 0.07, 0.45);
			cairo_fill(cr);
		}
		cairo_save(cr);
		cairo_rectangle(cr, view->x, view->y, view->width, view->height);
		cairo_clip(cr);
		for (int i = 0; i < app->n; i++) {
			const struct piece *p = &app->pieces[i];
			struct wlr_box b = {view->x + p->box.x, view->y + p->box.y - app->scroll[pane], p->box.width,
				p->box.height};
			if ((int)p->pane == pane && b.y < view->y + view->height && b.y + b.height > view->y) {
				draw_piece(cr, app, p, &b, app->lit[0] && !strcmp(p->id, app->lit));
			}
		}
		cairo_restore(cr);
		if (pane != PANE_FRAME && pane != PANE_TOP && app->full[pane] > view->height) {
			double bar = (double)(view->height - 8) * view->height / app->full[pane];
			double at = (view->height - 8 - bar) * app->scroll[pane] / (app->full[pane] - view->height);
			qoo_rounded_rect(cr, view->x + view->width - 7, view->y + 4 + at, 4, bar, 2);
			cairo_set_source_rgba(cr, 1, 1, 1, 0.22);
			cairo_fill(cr);
		}
	}
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(launcher->node, buffer);
	wlr_buffer_drop(buffer);
	qoo_popup_changed(launcher);
}

/* ---- doing things --------------------------------------------------------------------------- */

static bool in_reach(struct qoo_qooers *app, const struct piece *p) {
	return p->does && !p->off && (!app->asks.does || p->pane == PANE_PICK);
}

static struct piece *piece_named(struct qoo_qooers *app, const char *id) {
	for (int i = 0; i < app->n && id[0]; i++) {
		if (!strcmp(app->pieces[i].id, id) && in_reach(app, &app->pieces[i])) {
			return &app->pieces[i];
		}
	}
	return NULL;
}

/* Bring the one the keys are at into sight. */
static void show(struct qoo_qooers *app) {
	const struct piece *p = piece_named(app, app->lit);
	if (p) {
		int *scroll = &app->scroll[p->pane], view = app->view[p->pane].height;
		if (p->box.y - 30 < *scroll) *scroll = p->box.y - 30;
		if (p->box.y + p->box.height + 12 > *scroll + view) *scroll = p->box.y + p->box.height + 12 - view;
		clamp(app);
	}
}

/* A person can move between groups while the keys are still on them. */
static void follow_keys(struct qoo_qooers *app) {
	const struct piece *p = piece_named(app, app->lit);
	if (!p) {
		app->lit[0] = '\0';
	} else if (app->keys && !app->typing && (p->box.y < app->scroll[p->pane] ||
			p->box.y + p->box.height > app->scroll[p->pane] + app->view[p->pane].height)) {
		show(app);
	}
}

/* Made again, and drawn. False if it has closed as a result. */
static bool anew(struct qoo_launcher *launcher) {
	if (!build(launcher->qooers)) {
		qoo_launcher_close(launcher->cursor);
		return false;
	}
	follow_keys(launcher->qooers);
	qoo_qooers_render(launcher);
	return true;
}

static void refused(struct qoo_cursor *by, const char *why) {
	qoo_notify_show(by->server, by, "That was not done", why);
}

/* What was picked in the list of levels (or taken back). */
static void say(struct qoo_qooers *app, const struct piece *p) {
	struct qoo_cursor *by = app->launcher->cursor;
	struct qoo_server *server = by->server;
	struct piece of = app->asks;
	struct qoo_person *who = of.who ? qoo_person_by_id(server, of.who) : NULL;
	enum qoo_level level = p->n < 0 ? QOO_UNSAID : rungs[p->n].level;
	app->asks.does = DO_NOTHING;
	if ((of.who && !who) || !can_limit(app, who) ||
			(p->n >= 0 && never(who, p->n, of.does == DO_ASK_WINDOW))) {
		return;
	}
	if (of.does == DO_ASK_LEVEL && who && level) {
		qoo_person_level(who, level, rungs[p->n].opens);
	} else if (of.does == DO_ASK_LEVEL && !who && level) {
		qoo_setting_set(server, "people.level", qoo_level_name(level));
	} else if (of.does == DO_ASK_DESK) {
		struct qoo_output *output = qoo_output_by_name(server, of.screen);
		if (output && of.desktop < output->ndesktops && !output->desktop_owner[of.desktop]) {
			const char *why = qoo_desktop_change(output, of.desktop, who, level);
			if (why) refused(by, why);
		}
	} else if (of.does == DO_ASK_WINDOW && who) {
		struct qoo_toplevel *window = qoo_toplevel_by_id(server, of.window);
		if (window && window->mapped && !qoo_window_say(window, who->id, level)) {
			refused(by, QOO_WINDOW_FULL);
		}
	}
}

static void name_done(struct qoo_qooers *app, bool keep) {
	struct qoo_cursor *by = app->launcher->cursor;
	struct qoo_person *who = qoo_person_by_id(by->server, app->who);
	app->typing = false;
	if (app->aside != ASIDE_MAKE && keep && who && strcmp(app->text, app->was) &&
			!qoo_person_rename(who, app->text)) {
		refused(by, "Somebody else is known by that name.");
	}
}

/* An account of that name; and what it may do is next. */
static void make(struct qoo_qooers *app) {
	struct qoo_cursor *by = app->launcher->cursor;
	char name[sizeof(app->text)];
	qoo_person_clean(name, sizeof(name), app->text); // (a space too many is no reason)
	struct qoo_person *was = qoo_person_by_name(by->server, name);
	const char *why = "Somebody is called that already. Choose another name.";
	struct qoo_person *who = was ? NULL : qoo_person_make(by->server, name, &why);
	if (!who) {
		refused(by, why);
		return;
	}
	app->who = who->id;
	app->find[0] = '\0';
	app->left[0] = '\0';
	app->aside = ASIDE_NONE;
	app->typing = false;
	app->page = true;
	app->scroll[PANE_PAGE] = 0;
}

/* The keys are at what somebody may do: that is what one is there for. */
static bool to_levels(struct qoo_launcher *launcher) {
	struct qoo_qooers *app = launcher->qooers;
	for (int i = 0; i < app->n; i++) {
		if (app->pieces[i].does == DO_LEVEL && app->pieces[i].on) {
			snprintf(app->lit, sizeof(app->lit), "%s", app->pieces[i].id);
			show(app);
			return anew(launcher);
		}
	}
	return true;
}

static void back_to_list(struct qoo_qooers *app) {
	if (app->keys) {
		if (app->aside) {
			strcpy(app->lit, app->aside == ASIDE_MAKE ? "new-named" : "invite");
		} else {
			snprintf(app->lit, sizeof(app->lit), "person-%u", app->who);
		}
	}
	app->page = false;
	app->aside = ASIDE_NONE;
}

static void find_changed(struct qoo_qooers *app) {
	strcpy(app->lit, "find");
	app->scroll[PANE_LIST] = app->table_scroll = 0;
	if (app->tab == TAB_TABLE) app->scroll[PANE_PAGE] = 0;
	if (app->tab == TAB_PEOPLE) {
		app->page = false;
		app->aside = ASIDE_NONE;
	}
}

/* Do what a piece is for. False if it has closed as a result. (What it does may have this
 * made again on the way, so it goes by a copy; and whoever has it open may be no admin by now.) */
static bool run(struct qoo_launcher *launcher, const struct piece *from) {
	struct qoo_qooers *app = launcher->qooers;
	struct qoo_cursor *by = launcher->cursor;
	struct qoo_server *server = by->server;
	struct piece p = *from;
	bool keys = app->keys;
	if (!qoo_cursor_admin(by) || p.does == DO_CLOSE) {
		qoo_launcher_close(by);
		return false;
	}
	if (app->typing) {
		name_done(app, true);
		if (by->launcher != launcher) {
			return false;
		}
	}
	struct qoo_person *who = p.who ? qoo_person_by_id(server, p.who) : NULL;
	struct qoo_cursor *about = who ? qoo_person_cursor(who) : NULL;
	struct qoo_grant *grant = who ? lent_to(who) : NULL;
	bool change = who && can_change(app, who);
	if (app->tab == TAB_TABLE) app->table_scroll = app->scroll[PANE_PAGE];
	switch (p.does) {
	case DO_CLEAR_FIND:
		app->find[0] = '\0';
		find_changed(app);
		break;
	case DO_FIND:
		app->aside = ASIDE_NONE;
		app->keys = true;
		qoo_cursor_glass(by, &app->key_x, &app->key_y);
		break;
	case DO_TAB:
		if (!app->who) {
			app->left[0] = '\0';
		}
		app->tab = p.n;
		app->page = false;
		app->aside = ASIDE_NONE;
		app->scroll[PANE_PAGE] = app->tab == TAB_TABLE ? app->table_scroll : 0;
		break;
	case DO_BACK:
		back_to_list(app);
		break;
	case DO_PERSON:
		if (who) {
			app->scroll[PANE_PAGE] = app->tab == TAB_PEOPLE && who->id == app->who && !app->aside ?
				app->scroll[PANE_PAGE] : 0;
			app->tab = TAB_PEOPLE;
			app->who = who->id;
			app->page = true;
			app->aside = ASIDE_NONE;
		}
		break;
	case DO_INVITE:
	case DO_NAME: {
		enum aside to = p.does == DO_NAME ? ASIDE_MAKE : ASIDE_INVITE;
		app->aside = app->narrow || app->aside != to ? to : ASIDE_NONE;
		app->copied[0] = app->text[0] = '\0';
		app->page = app->aside != ASIDE_NONE;
		app->scroll[PANE_PAGE] = 0;
		break;
	}
	case DO_MAKE:
		make(app);
		break;
	case DO_LEND:
		qoo_settings_open(by, "agents"); // (which takes this one's place)
		return false;
	case DO_DROP:
		qoo_loan_drop(server, p.window, (pid_t)p.shows);
		break;
	case DO_COPY:
		qoo_clip_set(by, p.note);
		snprintf(app->copied, sizeof(app->copied), "%.199s", p.note);
		break;
	case DO_MORE:
		if (who) {
			qoo_menu_qooer(by, who);
			return false;
		}
		break;
	case DO_LET_IN:
	case DO_KEEP_OUT:
		if (change && !qoo_person_enter(who, p.does == DO_LET_IN ? QOO_ENTRY_IN : QOO_ENTRY_OUT)) {
			refused(by, "They are the only admin.");
		} else if (change && p.does == DO_LET_IN && !app->narrow) {
			app->who = who->id; // (what they may do is next)
			app->aside = ASIDE_NONE;
			app->scroll[PANE_PAGE] = 0;
		}
		break;
	case DO_END:
		if (change && grant) {
			qoo_grant_end_by(by, grant);
		} else if (change && qoo_audience_of(who)) {
			qoo_audience_close(server, qoo_audience_of(who));
		}
		break;
	case DO_FORGET:
		if (change) {
			qoo_person_forget(who);
		}
		break;
	case DO_GO: {
		struct qoo_output *output = qoo_output_by_name(server, p.screen);
		int desktop;
		if (who && output && elsewhere(app, who, &desktop) == output && desktop == p.desktop) {
			qoo_launcher_close(by);
			qoo_desktop_go(output, desktop, by, false);
			if (about && about->focus && about->focus->output == output &&
					about->focus->desktop == desktop) {
				qoo_plane_reveal(by, about->focus); // (on an infinite one they can be anywhere)
			}
			return false;
		}
		break;
	}
	case DO_RENAME:
		if (about || (who && qoo_person_named(who))) {
			app->typing = true;
			snprintf(app->text, sizeof(app->text), "%s", who->name);
			snprintf(app->was, sizeof(app->was), "%s", app->text);
			app->scroll[PANE_PAGE] = 0;
		}
		break;
	case DO_COLOR:
		if (about) {
			qoo_cursor_next_color(about);
		}
		break;
	case DO_PAUSE:
		if (change && grant) {
			qoo_grant_set_paused(server, grant, !grant->paused);
		}
		break;
	case DO_ADMIN:
		if (change && !who->agent && !who->outside && !qoo_person_admin(who, !who->admin)) {
			refused(by, "They are the only admin.");
		}
		break;
	case DO_OPENS:
		if (who && can_limit(app, who) && qoo_has(who->most, QOO_USE) && !who->outside) {
			qoo_person_level(who, who->level, !who->opens);
		}
		break;
	case DO_LEVEL:
		if (who && can_limit(app, who) && !never(who, p.n, false)) {
			qoo_person_level(who, rungs[p.n].level, rungs[p.n].opens);
		}
		break;
	case DO_ASK_DESK:
	case DO_ASK_WINDOW:
	case DO_ASK_LEVEL:
		if (!p.who || (who && can_limit(app, who))) {
			app->asks = p;
			app->scroll[PANE_PICK] = 0;
			app->lit[0] = '\0';
		}
		break;
	case DO_PICK:
		snprintf(app->lit, sizeof(app->lit), "%s", app->asks.id);
		say(app, &p);
		break;
	case DO_COLUMNS:
		app->first += p.desktop * app->columns;
		break;
	case DO_NEW_ENTRY:
		qoo_setting_set(server, "people.new", p.n ? "in" : "ask");
		break;
	case DO_NEW_PEOPLE:
		qoo_setting_set(server, "people.level", qoo_level_name(rungs[p.n].level));
		break;
	case DO_NEW_AGENTS:
		qoo_agents_usually(server, p.n == 2 ? 0 : p.n == RUNG_OWN ? 1 : p.n == 4 ? 2 : 3);
		break;
	case DO_ADD:
		qoo_cursor_create(server, NULL, NULL, true);
		app->tab = TAB_PEOPLE;
		app->page = false;
		break;
	default:
		break;
	}
	if (by->launcher != launcher || !anew(launcher)) {
		return false;
	}
	app->moved = 0; // (what is where now is by their own doing)
	return keys && p.does == DO_PERSON ? to_levels(launcher) : true;
}

/* The next one in that direction, as it is on the screen. */
static void step(struct qoo_qooers *app, int dx, int dy) {
	const struct piece *was = piece_named(app, app->lit), *best = NULL;
	struct wlr_box from = {0};
	if (was) {
		from = was->box;
		from.x += app->view[was->pane].x;
		from.y += app->view[was->pane].y - app->scroll[was->pane];
	}
	double least = 0;
	for (int i = 0; i < app->n; i++) {
		const struct piece *p = &app->pieces[i];
		if (!in_reach(app, p) || p == was) {
			continue;
		}
		double x = app->view[p->pane].x + p->box.x, y = app->view[p->pane].y + p->box.y - app->scroll[p->pane];
		if (!was) { // (whom it is about, or what it is now)
			bool first = app->asks.does || app->tab != TAB_PEOPLE ? p->on && p->look != LOOK_TAB :
				p->does == DO_PERSON && (p->on || app->narrow);
			if (first || (!best && p->pane != PANE_FRAME)) {
				best = p;
				if (first) break;
			}
			continue;
		}
		double ahead = dx ? dx * (x + p->box.width / 2.0 - from.x - from.width / 2.0) :
			dy * (y + p->box.height / 2.0 - from.y - from.height / 2.0);
		double off = dx ? fmax(0, fmax(from.y - (y + p->box.height), y - (from.y + from.height))) :
			fmax(0, fmax(from.x - (x + p->box.width), x - (from.x + from.width)));
		double beside = dx ? fabs(y - from.y) : fabs(x - from.x);
		double far = ahead + 4 * off + 0.2 * beside + (off > 0 ? 300 : 0); // (what is in line comes first)
		/* (Sideways there is only what is in line, or the other half of the app.) */
		if (dx && off > 0 && !((was->pane == PANE_LIST && p->pane == PANE_PAGE) ||
				(was->pane == PANE_PAGE && p->pane == PANE_LIST))) {
			continue;
		}
		if (ahead > 4 && (!best || far < least)) {
			best = p;
			least = far;
		}
	}
	if (best) {
		snprintf(app->lit, sizeof(app->lit), "%s", best->id);
	}
}

static void next(struct qoo_qooers *app, int by) {
	int at = -1;
	for (int i = 0; i < app->n; i++) {
		at = in_reach(app, &app->pieces[i]) && !strcmp(app->pieces[i].id, app->lit) ? i : at;
	}
	for (int i = 0, k = at < 0 && by < 0 ? 0 : at; i < app->n; i++) {
		k = (k + by + app->n) % app->n;
		if (in_reach(app, &app->pieces[k])) {
			snprintf(app->lit, sizeof(app->lit), "%s", app->pieces[k].id);
			return;
		}
	}
}

/* Page through the pane in use. Keep the keys in the same column, near
 * the same place on the screen, so the next arrow carries on from there. */
static void page_by(struct qoo_qooers *app, int by) {
	const struct piece *was = piece_named(app, app->lit), *best = NULL;
	bool list = !app->view[PANE_PAGE].height || (was && (was->pane == PANE_LIST ||
		(was->does == DO_FIND && app->tab == TAB_PEOPLE)));
	enum pane pane = app->asks.does ? PANE_PICK : list ? PANE_LIST : PANE_PAGE;
	int before = app->scroll[pane], h = app->view[pane].height;
	app->scroll[pane] += by * (h > 60 ? h - 60 : h);
	clamp(app);
	if (app->scroll[pane] == before) return;
	bool same = was && was->pane == pane;
	int x = same ? was->box.x : 0, y = same ? was->box.y - before : 0, least = 0;
	for (int i = 0; i < app->n; i++) {
		const struct piece *p = &app->pieces[i];
		int top = p->box.y - app->scroll[pane];
		if (p->pane != pane || !in_reach(app, p) || top < 0 || top + p->box.height > h) continue;
		if (!same && p->does != DO_PERSON) continue;
		int distance = abs(top - y) + abs(p->box.x - x);
		if (!best || distance < least) {
			best = p;
			least = distance;
		}
	}
	snprintf(app->lit, sizeof(app->lit), "%s", best ? best->id : "");
}

/* Back up by a whole character, also for a name in another alphabet. */
static void erase_last(char *text) {
	char *last = g_utf8_find_prev_char(text, text + strlen(text));
	if (last) *last = '\0';
}

/* One key. False if it has closed as a result. */
bool qoo_qooers_key(struct qoo_launcher *launcher, xkb_keysym_t sym, const char *text) {
	struct qoo_qooers *app = launcher->qooers;
	qoo_cursor_glass(launcher->cursor, &app->key_x, &app->key_y);
	size_t len = strlen(app->text);
	if (app->typing) {
		bool enter = sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter;
		if (enter && app->aside == ASIDE_MAKE) {
			make(app);
			app->keys = true;
			return launcher->cursor->launcher == launcher && anew(launcher) &&
				(app->aside || to_levels(launcher));
		} else if (enter || sym == XKB_KEY_Escape) {
			name_done(app, enter);
			if (app->aside) back_to_list(app);
			return launcher->cursor->launcher == launcher && anew(launcher);
		} else if (sym == XKB_KEY_BackSpace) {
			erase_last(app->text);
		} else if (text && (unsigned char)text[0] >= 0x20 && text[0] != 0x7f &&
				len + strlen(text) < sizeof(app->text)) {
			strcat(app->text, text);
		} else {
			return true;
		}
		return anew(launcher);
	}
	app->keys = true;
	// Only a visible field can take the keys. A name editor or picker has them first.
	if (app->searchable && !app->asks.does && piece_named(app, "find")) {
		bool field = !strcmp(app->lit, "find");
		if (field && (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter || sym == XKB_KEY_Down)) {
			for (int i = 0; i < app->n; i++) {
				struct piece *p = &app->pieces[i];
				if (p->does != DO_PERSON || !in_reach(app, p)) continue;
				if (sym != XKB_KEY_Down) return run(launcher, p);
				strcpy(app->lit, p->id);
				show(app);
				return anew(launcher);
			}
			return true;
		}
		bool changed = true;
		if (sym == XKB_KEY_Escape && app->find[0]) {
			app->find[0] = '\0';
		} else if (sym == XKB_KEY_BackSpace && app->find[0]) {
			erase_last(app->find);
		} else if (text && (unsigned char)text[0] >= 0x20 && text[0] != 0x7f &&
				(sym != XKB_KEY_space || field)) {
			if (strlen(app->find) + strlen(text) < sizeof(app->find)) strcat(app->find, text);
		} else {
			changed = false;
		}
		if (changed) {
			find_changed(app);
			return anew(launcher);
		}
	}
	switch (sym) {
	case XKB_KEY_Escape:
		if (app->asks.does) {
			snprintf(app->lit, sizeof(app->lit), "%s", app->asks.id);
			app->asks.does = DO_NOTHING;
		} else if (app->narrow && app->page) {
			back_to_list(app);
		} else {
			qoo_launcher_close(launcher->cursor);
			return false;
		}
		break;
	case XKB_KEY_Return:
	case XKB_KEY_KP_Enter:
	case XKB_KEY_space: {
		const struct piece *p = piece_named(app, app->lit);
		return p ? run(launcher, p) : true;
	}
	case XKB_KEY_Left: step(app, -1, 0); break;
	case XKB_KEY_Right: step(app, 1, 0); break;
	case XKB_KEY_Up: step(app, 0, -1); break;
	case XKB_KEY_Down: step(app, 0, 1); break;
	case XKB_KEY_Tab: next(app, 1); break;
	case XKB_KEY_ISO_Left_Tab: next(app, -1); break;
	case XKB_KEY_Page_Down:
	case XKB_KEY_Page_Up:
		page_by(app, sym == XKB_KEY_Page_Down ? 1 : -1);
		return anew(launcher);
	default:
		return true;
	}
	show(app);
	return anew(launcher);
}

/* (Held, a key goes on from one to the next, or types; it does nothing twice.) */
bool qoo_qooers_repeats(struct qoo_launcher *launcher, xkb_keysym_t sym) {
	return launcher->qooers->typing || (sym != XKB_KEY_space && sym != XKB_KEY_KP_Enter);
}

static struct piece *piece_at(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_qooers *app = launcher->qooers;
	double x = lx - launcher->x, y = ly - launcher->y;
	for (int i = app->n - 1; i >= 0; i--) { // (what was put on something else comes after it)
		struct piece *p = &app->pieces[i];
		const struct wlr_box *view = &app->view[p->pane];
		double px = x - view->x, py = y - view->y + app->scroll[p->pane];
		if (in_reach(app, p) && x >= view->x && x < view->x + view->width && y >= view->y &&
				y < view->y + view->height && px >= p->box.x && px < p->box.x + p->box.width &&
				py >= p->box.y && py < p->box.y + p->box.height) {
			return p;
		}
	}
	return NULL;
}

void qoo_qooers_click(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_qooers *app = launcher->qooers;
	const struct piece *p = piece_at(launcher, lx, ly);
	app->keys = false;
	/* (What they were about to press has just made way for something else.) */
	if (p && app->moved && qoo_now_msec() - app->moved < 500 && p->does != DO_PERSON &&
			p->does != DO_TAB && p->does != DO_BACK && p->does != DO_CLOSE) {
		return;
	} else if (p) {
		snprintf(app->lit, sizeof(app->lit), "%s", p->id);
		run(launcher, p);
		return;
	}
	const struct wlr_box *pick = &app->view[PANE_PICK];
	double x = lx - launcher->x, y = ly - launcher->y;
	if (app->asks.does && !(x >= pick->x && x < pick->x + pick->width && y >= pick->y &&
			y < pick->y + pick->height)) {
		app->asks.does = DO_NOTHING; // (beside it: they want none of those)
		anew(launcher);
	} else if (app->typing) {
		name_done(app, true);
		if (launcher->cursor->launcher == launcher) {
			anew(launcher);
		}
	}
}

void qoo_qooers_motion(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_qooers *app = launcher->qooers;
	// A new screen also refreshes the pointer, even when it hasn't moved.
	if (app->keys && lx == app->key_x && ly == app->key_y) return;
	const struct piece *p = piece_at(launcher, lx, ly);
	const char *id = p ? p->id : "";
	if (strcmp(id, app->lit) || app->keys) {
		snprintf(app->lit, sizeof(app->lit), "%s", id);
		app->keys = false;
		qoo_qooers_render(launcher);
	}
}

void qoo_qooers_scroll(struct qoo_launcher *launcher, int rows) {
	struct qoo_qooers *app = launcher->qooers;
	double x, y;
	qoo_cursor_glass(launcher->cursor, &x, &y);
	x -= launcher->x;
	const struct wlr_box *list = &app->view[PANE_LIST];
	enum pane pane = app->asks.does ? PANE_PICK : list->height && (!app->view[PANE_PAGE].height ||
		x < list->x + list->width) ? PANE_LIST : PANE_PAGE;
	int was = app->scroll[pane];
	app->scroll[pane] += rows * 32;
	clamp(app);
	if (app->scroll[pane] != was) {
		const struct piece *p = piece_at(launcher, x + launcher->x, y);
		snprintf(app->lit, sizeof(app->lit), "%s", p ? p->id : "");
		app->keys = false;
		anew(launcher);
	}
}

/* ---- coming and going -------------------------------------------------------------------------- */

/* Things are not as they were when it was drawn. */
void qoo_qooers_follow(struct qoo_launcher *launcher) {
	struct qoo_qooers *app = launcher->qooers;
	uint64_t drawn = app->drawn;
	double x, y;
	qoo_cursor_glass(launcher->cursor, &x, &y);
	const struct piece *p = piece_at(launcher, x, y);
	char was[sizeof(p->id)] = "";
	if (p) {
		snprintf(was, sizeof(was), "%s", p->id);
	}
	if (!build(app)) {
		qoo_launcher_close(launcher->cursor);
	} else if (app->drawn != drawn) {
		if (!app->keys) {
			p = piece_at(launcher, x, y);
			snprintf(app->lit, sizeof(app->lit), "%s", p ? p->id : "");
			app->moved = strcmp(app->lit, was) ? qoo_now_msec() : app->moved;
		} else {
			follow_keys(app);
		}
		qoo_qooers_render(launcher);
	}
}

static int handle_timer(void *data) {
	struct qoo_qooers *app = data;
	wl_event_source_timer_update(app->timer, 1500);
	qoo_qooers_follow(app->launcher);
	return 0;
}

/* The screen it is on has another size. */
void qoo_qooers_refit(struct qoo_launcher *launcher) {
	launcher->qooers->placed = false;
	anew(launcher);
}

/* Desktops from that one on have other numbers: what was being asked about one of them is
 * asked no more. */
void qoo_qooers_renumber(struct qoo_output *output, int index) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		struct qoo_qooers *app = cursor->launcher ? cursor->launcher->qooers : NULL;
		if (app && app->asks.does == DO_ASK_DESK && app->asks.desktop >= index &&
				!strcmp(app->asks.screen, output->wlr_output->name)) {
			app->asks.does = DO_NOTHING;
		}
	}
}

void qoo_qooers_opened_at(const struct qoo_qooers *app, double *x, double *y) {
	*x = app->ax;
	*y = app->ay;
}

/* Clicked away from: a name that was typed is kept. */
void qoo_qooers_leave(struct qoo_cursor *cursor) {
	if (cursor->launcher && cursor->launcher->qooers && cursor->launcher->qooers->typing) {
		name_done(cursor->launcher->qooers, true);
	}
}

void qoo_qooers_free(struct qoo_qooers *app) {
	wl_event_source_remove(app->timer);
	free(app->pieces);
	free(app);
}

/* It says what everybody may do and has the titles of windows: that is an admin's to know. */
bool qoo_qooers_shows(const struct qoo_qooers *app, struct qoo_cursor *reader) {
	return reader == app->launcher->cursor || qoo_cursor_admin(reader);
}

/* Stands for what a click in it does. */
uint64_t qoo_qooers_does(const struct qoo_qooers *app) {
	return app->drawn;
}

/* On that page, and about that person, if it says so. */
void qoo_qooers_open(struct qoo_cursor *cursor, const char *tab, uint32_t who) {
	if (qoo_lent(cursor)) {
		return;
	} else if (!qoo_cursor_admin(cursor)) {
		qoo_settings_open(cursor, "qooers"); // (who is here)
		return;
	}
	struct qoo_launcher *launcher = qoo_popup_create(cursor);
	if (!launcher) {
		return;
	}
	struct qoo_qooers *app = calloc(1, sizeof(*app));
	app->launcher = launcher;
	launcher->qooers = app;
	double x, y;
	qoo_cursor_glass(cursor, &x, &y);
	app->ax = (int)x;
	app->ay = (int)y;
	app->who = who;
	app->page = who != 0;
	for (int t = 0; t < TABS && tab; t++) {
		if (!strcmp(tab, tab_ids[t])) {
			app->tab = t;
		}
	}
	app->timer = wl_event_loop_add_timer(cursor->server->loop, handle_timer, app);
	wl_event_source_timer_update(app->timer, 1500);
	anew(launcher);
}

/* ---- for the control socket --------------------------------------------------------------------- */

void qoo_qooers_describe(struct qoo_launcher *launcher, FILE *out) {
	struct qoo_qooers *app = launcher->qooers;
	fprintf(out, "{\"cursor\":%u,\"kind\":\"qooers\",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
		"\"title\":\"Qooers\",\"page\":\"%s\",\"person\":%u,\"alone\":%s,\"at\":", launcher->cursor->id,
		launcher->x, launcher->y, launcher->width, launcher->height, tab_ids[app->tab], app->who,
		app->narrow ? "true" : "false");
	qoo_json_string(out, app->lit);
	fputs(",\"rows\":[", out);
	for (int i = 0; i < app->n; i++) {
		const struct piece *p = &app->pieces[i];
		const struct wlr_box *view = &app->view[p->pane];
		int y = view->y + p->box.y - app->scroll[p->pane];
		bool visible = y >= view->y && y + p->box.height <= view->y + view->height;
		fprintf(out, "%s{\"kind\":\"%s\",\"id\":", i ? "," : "", look_names[p->look]);
		qoo_json_string(out, p->id);
		fputs(",\"label\":", out);
		qoo_json_string(out, p->label);
		fputs(",\"value\":", out);
		qoo_json_string(out, p->note);
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"visible\":%s,\"enabled\":%s,"
			"\"on\":%s,\"said\":%s,\"may\":\"%s\"}", launcher->x + view->x + p->box.x, launcher->y + y,
			p->box.width, p->box.height, visible ? "true" : "false", in_reach(app, p) ? "true" : "false",
			p->on ? "true" : "false", p->said ? "true" : "false", p->look == LOOK_PERSON ? p->screen : "");
	}
	fputs("]}", out);
}
