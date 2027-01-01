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

#include "qooers.h"

static const char *const tab_names[TABS] = {"People", "Permissions", "Somebody new", "Open now",
	"Everybody’s", "What I open"};
static const char *const tab_ids[TABS] = {"people", "table", "new", "open", "all", "gives"};
static const char *const look_names[] = {"tab", "close", "header", "title", "text", "line",
	"person", "face", "button", "chip", "card", "picture", "switch", "window", "cell",
	"option", "field", "plate", "shot", "choice"};

static uint64_t mixed(uint64_t sum, const void *of, size_t size) { // (FNV-1a)
	const unsigned char *bytes = of;
	for (size_t i = 0; i < size; i++) {
		sum = (sum ^ bytes[i]) * 0x100000001b3u;
	}
	return sum;
}

int qoo_page_wide(const char *font, const char *text) {
	int w;
	qoo_text_size(font, text, 0, &w, NULL);
	return w;
}

int qoo_page_high(const char *font) {
	int h;
	qoo_text_size(font, "Ag", 0, NULL, &h);
	return h;
}

/* Of a heading that may take more than one line. Its first is where that of a short one is. */
static int heading_height(const char *text, int width) {
	return qoo_text_block(NULL, FONT_SMALL, text, 0, 0, width, 8, NULL) + 22 - qoo_page_high(FONT_SMALL);
}

/* ---- what there is to say of somebody ------------------------------------- */

bool qoo_page_here(struct qoo_person *who) {
	return qoo_person_cursor(who) || qoo_audience_of(who);
}

/* Is there anything to say about them: are they here, or known by name? */
bool qoo_page_somebody(struct qoo_person *who) {
	return qoo_page_here(who) || (who->stays && who->entry == QOO_ENTRY_IN);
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

const char *qoo_page_app_of(struct qoo_toplevel *window) {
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
	if (at && at->home && qoo_home_owner(at) == who) {
		snprintf(where, sizeof(where), "At home");
	} else if (at) {
		qoo_desktop_words(at, on, by, where, sizeof(where), true);
	}
	if (cursor && cursor->focus && !is_main(who)) {
		snprintf(in, sizeof(in), "in %.70s", qoo_page_app_of(cursor->focus));
	}
	char does[160] = "";
	bool says = grant && who->agent && by && qoo_grant_doing_words(grant, by, does, sizeof(does));
	const char *how = who->entry == QOO_ENTRY_OUT ? "Is not let in" : !qoo_page_here(who) ?
		"Not here now" : grant && grant->paused ? "paused" : cursor && cursor == by ?
		"you" : is_main(who) ? "owner only" : says ? does : in[0] ? in :
		!cursor || (grant && grant->view) ? "Look only" : cursor->own ? "own screen" :
		cursor && !qoo_cursor_has_devices(cursor) && !who->agent ? "no mouse or keyboard" : "";
	const char *from = grant && who->agent ? strstr(grant->label, " @ ") : NULL;
	char line[400];
	snprintf(line, sizeof(line), "%s%s%s%s%s%.60s", where, where[0] && how[0] ? "  ·  " : "", how,
		who->nkeeps && !who->admin ? "  ·  kept there" : "", from ? "  ·  from " : "", from ? from + 3 : "");
	qoo_text_copy(text, size, line);
}

/* What they may do in general. */
static enum qoo_level usually(struct qoo_person *who) {
	return who->level & who->most;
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
static void usual_words(struct qoo_person *who, char *text, size_t size) {
	int n = usually(who) == QOO_NOTHING && !who->outside ? desktops_for(who) : 0;
	if (n) {
		snprintf(text, size, n == 1 ? "%d desktop" : "%d desktops", n);
	} else {
		snprintf(text, size, "%s", qoo_level_short(usually(who)));
	}
}

/* On a desktop. (With nobody: everybody of whom nothing else was said.) */
static enum qoo_level level_there(struct qoo_server *server, struct qoo_person *who,
		struct qoo_output *output, int desktop, bool *said, enum qoo_why *why) {
	enum qoo_level all = output->desktop_access[desktop].everyone;
	*why = QOO_WHY_PERSON;
	if (!who) {
		*said = all != QOO_UNSAID;
		return *said ? all : qoo_level_chosen(server, false);
	}
	enum qoo_level level = qoo_level_on(who, output, desktop, why);
	*said = *why == QOO_WHY_DESKTOP;
	return level;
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

struct piece *qoo_page_add(struct qoo_qooers *app, enum pane pane, enum look look, enum does does,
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

int qoo_page_button_width(struct qoo_qooers *app, const char *label) {
	return qoo_page_wide("Sans Bold 10", label) + (app->touch ? 32 : 26);
}

int qoo_page_button_height(const struct qoo_qooers *app) {
	return app->touch ? 42 : 32;
}

struct piece *qoo_page_button(struct qoo_qooers *app, enum pane pane, enum does does,
		const char *id, const char *label, int how, int x, int y, int w) {
	struct piece *p = qoo_page_add(app, pane, LOOK_BUTTON, does, id, label, x, y, w, qoo_page_button_height(app));
	p->n = how;
	return p;
}

/* As many lines as it takes. Returns where it ends. */
int qoo_page_text(struct qoo_qooers *app, enum pane pane, const char *text, int x, int y, int w) {
	int h = qoo_text_block(NULL, FONT_SMALL, text, 0, 0, w, 8, NULL);
	qoo_page_add(app, pane, LOOK_TEXT, DO_NOTHING, "", "", x, y, w, h);
	qoo_text_copy(app->pieces[app->n - 1].note, sizeof(app->pieces[0].note), text);
	return y + h;
}

int qoo_page_head(struct qoo_qooers *app, enum pane pane, const char *text, int x, int y, int w) {
	qoo_page_add(app, pane, LOOK_HEAD, DO_NOTHING, "", text, x, y, w, 22);
	return y + 26;
}

void qoo_page_desktop(struct piece *p, struct qoo_output *output, int desktop) {
	snprintf(p->screen, sizeof(p->screen), "%s", output->wlr_output->name);
	p->desktop = desktop;
}

void qoo_page_desktop_name(struct qoo_qooers *app, struct qoo_output *output, int desktop,
		char *name, size_t size) {
	char words[96];
	struct qoo_cursor *by = app->launcher->cursor;
	if (app->mine && output->home && qoo_home_owner(output) == by->who && !desktop) {
		qoo_desktop_label(output, desktop, words, sizeof(words)); // as in their own bar
	} else {
		qoo_desktop_words(output, desktop, by, words, sizeof(words), true);
	}
	bool more = !output->home && wl_list_length(&output->server->outputs) > 1;
	snprintf(name, size, "%s%s%s%s", words, qoo_plane_on(output, desktop) &&
		!strcasestr(words, "infini") ? " ∞" : "", more ? " · " : "",
		more ? output->wlr_output->name : "");
}

/* The screens in the order they are in, and their ordinary desktops: those made for a
 * full-screen window go with the one that window came from. */
int qoo_page_places(struct qoo_server *server, struct place *all, int most) {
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
static bool window_on(struct qoo_toplevel *w, struct qoo_output *output, int desktop) {
	return w->mapped && !w->minimized && w->output == output &&
		(w->sticky || w->desktop == desktop);
}

/* ---- the list ---------------------------------------------------------------- */

/* Keep at least one whole name in view below the fixed part. On a short
 * screen the controls scroll with the names, leaving only column headings
 * fixed. Return the space the controls now take in the scrolling pane. */
static int pin_top(struct qoo_qooers *app, enum pane pane, int start, int headings, int row) {
	struct wlr_box *view = &app->view[pane], *top = &app->view[PANE_TOP];
	*top = *view;
	int scrolls = 0;
	if (app->full[PANE_TOP] + row > view->height) {
		scrolls = headings < app->n ? app->pieces[headings].box.y : app->full[PANE_TOP];
		for (int i = start; i < headings; i++) app->pieces[i].pane = pane;
		for (int i = headings; i < app->n; i++) app->pieces[i].box.y -= scrolls;
		app->full[PANE_TOP] -= scrolls;
	}
	top->height = app->full[PANE_TOP];
	view->y += top->height;
	view->height -= top->height;
	return scrolls;
}

static int name_height(const struct qoo_qooers *app) {
	return app->touch ? 62 : 54;
}

static int add_person(struct qoo_qooers *app, struct qoo_person *who, int y) {
	char id[48], line[160];
	int w = app->view[PANE_LIST].width - 2 * 10, h = name_height(app);
	bool asks = who->entry == QOO_ENTRY_ASKED;
	snprintf(id, sizeof(id), "person-%u", who->id);
	struct piece *p = qoo_page_add(app, PANE_LIST, LOOK_PERSON, asks ? DO_NOTHING : DO_PERSON, id,
		qoo_person_called(who), 10, y, w, h);
	p->who = who->id;
	p->on = !asks && !app->aside && who->id == app->who && !app->narrow;
	if (asks) {
		qoo_text_copy(p->note, sizeof(p->note), who->login);
		p->said = true; // (it is to be seen)
		int in = qoo_page_button_width(app, "Let in"), out = qoo_page_button_width(app, "Keep out");
		char rights[160];
		qoo_signin_rights(who->level, rights, sizeof(rights));
		int lines = qoo_text_block(NULL, FONT_SMALL, rights, 0, 0, w - 20, 8, NULL);
		int by = y + h + lines + 4, x = 10 + w - 8 - in;
		p->box.height = by - y + qoo_page_button_height(app) + 8;
		snprintf(id, sizeof(id), "rights-%u", who->id);
		p = qoo_page_add(app, PANE_LIST, LOOK_TEXT, DO_NOTHING, id, "", 20, y + h - 4, w - 20, lines);
		qoo_text_copy(p->note, sizeof(p->note), rights);
		snprintf(id, sizeof(id), "in-%u", who->id);
		p = qoo_page_button(app, PANE_LIST, DO_LET_IN, id, "Let in", STRONG, x, by, in);
		p->who = who->id;
		snprintf(id, sizeof(id), "out-%u", who->id);
		p = qoo_page_button(app, PANE_LIST, DO_KEEP_OUT, id, "Keep out", QUIET, x - out - 4, by, out);
		p->who = who->id;
		return by + qoo_page_button_height(app) + 14;
	}
	whereabouts(who, app->launcher->cursor, line, sizeof(line));
	qoo_text_copy(p->note, sizeof(p->note), line);
	if (!who->admin) {
		usual_words(who, p->screen, sizeof(p->screen));
	}
	return y + h + 2;
}

/* Looking for a person by any part of the name on the screen. */
bool qoo_name_matches(const char *find, const char *text) {
	if (!find[0]) return true;
	char *name = g_utf8_casefold(text, -1);
	char *part = g_utf8_casefold(find, -1);
	bool found = strstr(name, part) != NULL;
	g_free(part);
	g_free(name);
	return found;
}

bool qoo_page_matches(const struct qoo_qooers *app, const char *text) {
	return qoo_name_matches(app->find, text);
}

static bool matches(const struct qoo_qooers *app, struct qoo_person *who) {
	return qoo_page_matches(app, qoo_person_called(who));
}

void qoo_page_find(struct qoo_qooers *app, enum pane pane, int x, int y, int w) {
	int clear = app->find[0] ? qoo_page_button_width(app, "Clear") + GAP : 0;
	qoo_page_add(app, pane, LOOK_FIELD, DO_FIND, "find", app->find, x, y, w - clear, qoo_page_button_height(app));
	if (clear) {
		qoo_page_button(app, pane, DO_CLEAR_FIND, "clear-find", "Clear", QUIET, x + w - clear + GAP, y, clear - GAP);
	}
}

static void no_match(struct qoo_qooers *app, enum pane pane, int x, int y, int w) {
	qoo_page_add(app, pane, LOOK_HEAD, DO_NOTHING, "no-match", "No matching names", x, y + 6, w, 22);
}

/* What was lent to an agent that is not here yet, or did not come. */
static int add_begun(struct qoo_qooers *app, struct qoo_server *server, int y) {
	struct qoo_loan loans[QOO_MAX_INSTALLS];
	int n = qoo_loans_begun(server, loans, QOO_MAX_INSTALLS), w = app->view[PANE_LIST].width - 2 * 10;
	if (n > 0) {
		y = qoo_page_head(app, PANE_LIST, "Being lent", 18, y + 8, w - 16);
	}
	for (int i = 0; i < n; i++) {
		char id[48];
		int h = name_height(app);
		snprintf(id, sizeof(id), "loan-%u", loans[i].install);
		struct piece *p = qoo_page_add(app, PANE_LIST, LOOK_PERSON, DO_NOTHING, id, loans[i].what, 10, y, w, h);
		qoo_text_copy(p->note, sizeof(p->note), loans[i].says);
		p->said = true;
		p->window = loans[i].install;
		const char *label = loans[i].pid ? "End it" : "Clear";
		int bw = qoo_page_button_width(app, label);
		p->n = bw + 16;
		snprintf(id, sizeof(id), "drop-%u", loans[i].install);
		p = qoo_page_button(app, PANE_LIST, DO_DROP, id, label, QUIET, 10 + w - 8 - bw,
			y + (h - qoo_page_button_height(app)) / 2, bw);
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
	int first = 10, w = list->width;
	if (app->searchable) {
		int start = app->n;
		qoo_page_find(app, PANE_TOP, EDGE, GAP, w - 2 * EDGE);
		first += pin_top(app, PANE_LIST, start, app->n, name_height(app));
	}
	int y = first;
	for (int part = ASKED; part <= AWAY; part++) {
		bool any = false;
		struct qoo_person *who;
		wl_list_for_each(who, &server->people, link) {
			int is = who->entry == QOO_ENTRY_ASKED ? ASKED : qoo_page_here(who) ? HERE :
				qoo_person_named(who) ? NAMED : AWAY;
			if (is != part || (part == AWAY && !who->stays) || !matches(app, who)) {
				continue;
			} else if (!any) {
				y = qoo_page_head(app, PANE_LIST, heads[part], 18, y + (y > first ? 8 : 0), w - 36);
				any = true;
			}
			y = add_person(app, who, y);
		}
		if (part == HERE && !app->find[0]) {
			y = add_begun(app, server, y);
		}
	}
	if (y == first && app->find[0]) no_match(app, PANE_LIST, 18, y, w - 36);
	app->full[PANE_LIST] += 8;
	/* (At the foot, whatever is scrolled above them.) */
	bool owned = qoo_people_owned(server);
	int x = list->x + EDGE, by = list->y + list->height + (FOOT_H - qoo_page_button_height(app)) / 2;
	int invite = qoo_page_wide("Sans Bold 10", "Invite…"), lend = qoo_page_wide("Sans Bold 10", "Lend to an agent…");
	int make = owned ? qoo_page_wide("Sans Bold 10", "New…") : 0;
	int room = list->width - 2 * EDGE - (owned ? 2 : 1) * GAP;
	int pad = (room - make - invite - lend) / (owned ? 3 : 2);
	if (owned) {
		struct piece *p = qoo_page_button(app, PANE_FRAME, DO_NAME, "new-named", "New…", PLAIN, x, by, make + pad);
		p->on = app->aside == ASIDE_MAKE;
		x += make + pad + GAP;
	}
	struct piece *p = qoo_page_button(app, PANE_FRAME, DO_INVITE, "invite", "Invite…", STRONG, x, by, invite + pad);
	p->on = app->aside == ASIDE_INVITE;
	x += invite + pad + GAP;
	qoo_page_button(app, PANE_FRAME, DO_LEND, "lend", "Lend to an agent…", PLAIN, x, by, list->x + list->width - EDGE - x);
}

/* ---- the page of somebody ------------------------------------------------------ */

/* One of the things that are switched on or off for somebody. */
struct piece *qoo_page_switch(struct qoo_qooers *app, enum pane pane, enum does does, const char *id,
		enum qoo_can can, enum qoo_level level, const char *no, int x, int y, int w, int h) {
	char name[48];
	snprintf(name, sizeof(name), "%s-%s", id, qoo_cans[can].name);
	struct piece *p = qoo_page_add(app, pane, LOOK_SWITCH, does, name, qoo_cans[can].label, x, y, w, h);
	qoo_text_copy(p->note, sizeof(p->note), no ? no : qoo_cans[can].says);
	p->n = (int)can;
	p->on = qoo_level_on_for(level, can);
	p->off = no != NULL;
	return p;
}

/* What a switch is for. (To let a person open apps is more than it looks. For an agent it
 * says so where it is lent a cursor: there it can be shut in.) */
static const char *says(enum qoo_can can, bool agent) {
	return can == QOO_CAN_OPEN && !agent ?
		"They run as you, with your files and sign-ins" : qoo_cans[can].says;
}

/* All of them, side by side where there is room. */
static int add_switches(struct qoo_qooers *app, enum does does, const char *id, uint32_t of,
		enum qoo_level level, int x, int y, int w) {
	struct qoo_person *who = of ? qoo_person_by_id(app->launcher->cursor->server, of) : NULL;
	enum qoo_can which[QOO_CANS];
	int n = qoo_cans_of(false, which), across = w >= 690 ? 3 : w >= 400 ? 2 : 1;
	int each = (w - (across - 1) * GAP) / across, note = 0;
	bool agent = does == DO_NEW_AGENTS || (who && who->agent);
	const char *no[QOO_CANS];
	for (int i = 0; i < n; i++) {
		no[i] = does == DO_NEW_AGENTS ? qoo_agent_never(level, which[i]) :
			qoo_can_never(who, which[i], false);
		int h = qoo_text_block(NULL, FONT_SMALL, no[i] ? no[i] : says(which[i], agent), 0, 0,
			each - SWITCH_ROOM, 3, NULL);
		note = h > note ? h : note;
	}
	int h = 11 + qoo_page_high(FONT) + note + 11;
	for (int i = 0; i < n; i++) {
		struct piece *p = qoo_page_switch(app, PANE_PAGE, does, id, which[i], level, no[i],
			x + i % across * (w + GAP) / across, y + i / across * (h + GAP), each, h);
		qoo_text_copy(p->note, sizeof(p->note), no[i] ? no[i] : says(which[i], agent));
		p->who = of;
	}
	return y + (n + across - 1) / across * (h + GAP) - GAP;
}

int qoo_page_option(struct qoo_qooers *app, enum does does, const char *id, const char *label,
		const char *note, uint32_t who, bool on, int x, int y, int w) {
	int h = 12 + qoo_page_high(FONT) + qoo_text_block(NULL, FONT_SMALL, note, 0, 0, w - SWITCH_ROOM, 3, NULL) + 12;
	struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_SWITCH, does, id, label, x, y, w, h);
	qoo_text_copy(p->note, sizeof(p->note), note);
	p->who = who;
	p->on = on;
	return y + h;
}

int qoo_page_chip_height(struct qoo_qooers *app) {
	return app->touch ? 40 : 25;
}

int qoo_page_chip_width(const char *label) {
	return qoo_page_wide(FONT_SMALL, label) + 34;
}

static int add_desktops(struct qoo_qooers *app, struct qoo_person *who, int x, int y, int w) {
	struct qoo_server *server = who->server;
	struct place all[MOST_PLACES];
	int n = qoo_page_places(server, all, MOST_PLACES);
	int across = w / 164 > 4 ? 4 : w / 164 < 2 ? 2 : w / 164;
	int each = (w - (across - 1) * 12 + across - 1) / across, pic = each * 54 / 100, line = qoo_page_high(FONT_SMALL) + 2,
		tall = pic + 6 + line + 6 + qoo_page_chip_height(app) + 16;
	for (int i = 0; i < n; i++) {
		char id[48], name[96];
		struct qoo_output *output = all[i].output;
		int d = all[i].desktop, px = x + i % across * (w - each) / (across - 1), py = y + i / across * tall;
		bool said;
		enum qoo_why why;
		enum qoo_level level = level_there(server, who, output, d, &said, &why);
		bool only = output->link.next == &server->outputs && output->link.prev == &server->outputs;
		snprintf(id, sizeof(id), only ? "pic-%.0s%d" : "pic-%.30s-%d", output->wlr_output->name, d + 1);
		qoo_page_desktop_name(app, output, d, name, sizeof(name));
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_PICTURE, DO_ASK_DESK, id, name, px, py, each, pic);
		p->who = who->id;
		p->n = (int)level;
		p->said = said;
		qoo_page_desktop(p, output, d);
		struct qoo_toplevel *window;
		wl_list_for_each(window, &server->toplevels, link) {
			if (window_on(window, output, d)) {
				struct wlr_box box;
				qoo_toplevel_frame_box(window, &box);
				int of[] = {(int)window->id, (int)window->opened_by, qoo_level_of(who, window, NULL)};
				p->shows = mixed(mixed(p->shows, &box, sizeof(box)), of, sizeof(of));
			}
		}
		const char *word = why == QOO_WHY_KEPT ? "Kept off" : qoo_level_short(level);
		int chip = qoo_page_chip_width(word);
		snprintf(id, sizeof(id), only ? "desk-%.0s%d" : "desk-%.30s-%d", output->wlr_output->name, d + 1);
		p = qoo_page_add(app, PANE_PAGE, LOOK_CHIP, DO_ASK_DESK, id, word, px, py + pic + 12 + line,
			chip, qoo_page_chip_height(app));
		snprintf(p->note, sizeof(p->note), "%s", qoo_level_name(level));
		p->who = who->id;
		p->n = (int)level;
		p->said = said;
		qoo_page_desktop(p, output, d);
		qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "", name, px, py + pic + 6, each, line);
		/* (Where that comes from. Without it one cannot see which of two choices counts. Beside
		 * a long one there may be no room: the one that is set here has a colour too.) */
		const char *from = why == QOO_WHY_KEPT ? "for now" : said ? "set here" :
			why == QOO_WHY_DESKTOP_ALL ? "as for all" : "as above";
		if (qoo_page_wide(FONT_SMALL, from) <= each - chip - 8) {
			snprintf(id, sizeof(id), only ? "why-%.0s%d" : "why-%.30s-%d", output->wlr_output->name, d + 1);
			p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, from,
				px + chip + 8, py + pic + 12 + line, each - chip - 8, qoo_page_chip_height(app));
			p->n = 2;
		}
	}
	return y + (n + across - 1) / across * tall;
}

/* The windows that are not as everything around them is, and those they have opened. */
static int add_windows(struct qoo_qooers *app, struct qoo_person *who, int x, int y, int w) {
	struct qoo_toplevel *window;
	int n = 0;
	wl_list_for_each(window, &who->server->toplevels, link) {
		bool said = qoo_window_said(app->launcher->cursor->who, window, who->id) != QOO_UNSAID;
		if (!window->mapped || (!said && window->opened_by != who->id) ||
				qoo_home_untold(app->launcher->cursor, window)) {
			continue;
		} else if (n == 0) {
			y = qoo_page_head(app, PANE_PAGE, "Single windows", x, y, w);
			y = qoo_page_text(app, PANE_PAGE, "Window settings take priority. A personal desktop must also be shared with them.",
				x, y - 5, w) + 6;
		}
		char id[48], name[96] = "", note[256];
		enum qoo_why why;
		int h = app->touch ? 48 : 38;
		enum qoo_level level = qoo_level_of(who, window, &why);
		struct qoo_person *opened = qoo_person_by_id(who->server, window->opened_by);
		if (window->output) {
			qoo_page_desktop_name(app, window->output, window->desktop, name, sizeof(name));
		}
		if (why == QOO_WHY_OPENED) {
			opened = NULL; // (what they may do with it says so)
		}
		snprintf(note, sizeof(note), "%s%s%.60s%s", name, opened ? "  ·  " : "",
			!opened ? "" : opened == app->launcher->cursor->who ? "you" : qoo_person_called(opened),
			opened ? " opened it" : "");
		char word[48];
		snprintf(word, sizeof(word), "%s%s", qoo_level_short(level), why == QOO_WHY_OPENED ? who->agent ?
			", it is its own" : ", it is theirs" : why == QOO_WHY_DESKTOP ? ", as its desktop" :
			why == QOO_WHY_DESKTOP_ALL || why == QOO_WHY_WINDOW_ALL ? ", as everybody" :
			why == QOO_WHY_SHARED && !said ? ", as it is shared" : why == QOO_WHY_PERSON ? ", as above" : "");
		int chip = qoo_page_chip_width(word);
		snprintf(id, sizeof(id), "title-%u", window->id);
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_WINDOW, DO_NOTHING, id,
			qoo_toplevel_title(window), x, y, w - chip - 10, h);
		qoo_text_copy(p->note, sizeof(p->note), note);
		p->window = window->id;
		snprintf(id, sizeof(id), "win-%u", window->id);
		p = qoo_page_add(app, PANE_PAGE, LOOK_CHIP, DO_ASK_WINDOW, id, word, x + w - chip,
			y + (h - qoo_page_chip_height(app)) / 2, chip, qoo_page_chip_height(app));
		snprintf(p->note, sizeof(p->note), "%s", qoo_level_name(level));
		p->who = who->id;
		p->window = window->id;
		p->n = (int)level;
		p->said = said;
		y += h;
		n++;
	}
	return y + (n ? 10 : 0);
}

/* How to end their being here, or to let them be. */
static void add_door(struct qoo_qooers *app, struct qoo_person *who, int *x, int y) {
	enum qoo_out how = qoo_out_how(app->launcher->cursor, who);
	bool in = can_change(app, who) && who->account[0] && !qoo_person_named(who) && who->entry != QOO_ENTRY_IN;
	if (how == QOO_OUT_NO && !in) {
		return;
	}
	const char *label = in ? "Let in" : qoo_out_label(who, how);
	int w = qoo_page_button_width(app, label);
	*x -= w;
	struct piece *p = qoo_page_button(app, PANE_PAGE, in ? DO_LET_IN : DO_OUT, "door", label,
		in ? STRONG : DANGER, *x, y, w);
	p->who = who->id;
	p->desktop = (int)how;
	p->off = how == QOO_OUT_LAST;
	*x -= GAP;
}

/* The mice and keyboards somebody has at this machine: that is where a pointer comes from. */
static int add_devices(struct qoo_qooers *app, struct qoo_person *who, int x, int y, int w) {
	struct qoo_cursor *about = qoo_person_cursor(who);
	struct qoo_device *device;
	int mice = 0, n = 0, h = app->touch ? 48 : 38;
	wl_list_for_each(device, &who->server->devices, link) {
		mice += device->plug && device->cursor == about && device->kind == QOO_DEVICE_POINTER;
	}
	for (int kind = 0; kind < 2; kind++) {
		wl_list_for_each(device, &who->server->devices, link) {
			bool keys = device->kind == QOO_DEVICE_KEYBOARD;
			if (!about || !device->plug || device->cursor != about || keys != (kind == 1)) {
				continue;
			} else if (n++ == 0) {
				y = qoo_page_head(app, PANE_PAGE, "Mouse and keyboard", x, y, w);
			}
			char id[48], line[160];
			int bw = !keys && mice > 1 && !who->server->shared_pointer ?
				qoo_page_button_width(app, "Own pointer") : 0;
			snprintf(id, sizeof(id), "device-%u", device->id);
			snprintf(line, sizeof(line), "%s  ·  %.100s", keys ? "Keyboard" : "Mouse",
				qoo_device_called(device));
			struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, line, x, y,
				w - bw - (bw ? GAP : 0), h);
			if (bw) { // (it is somebody else's after all)
				snprintf(id, sizeof(id), "alone-%u", device->id);
				p = qoo_page_button(app, PANE_PAGE, DO_ALONE, id, "Own pointer", QUIET, x + w - bw,
					y + (h - qoo_page_button_height(app)) / 2, bw);
				p->who = who->id;
				p->window = device->id;
			}
			y += h;
		}
	}
	return y + (n ? 14 : 0);
}

/* For now they are kept to a desktop, or can be. */
static int add_kept(struct qoo_qooers *app, struct qoo_person *who, int x, int y, int w) {
	struct qoo_cursor *about = qoo_person_cursor(who);
	struct qoo_output *at = NULL;
	int on = about ? qoo_cursor_desktop(about, &at) : 0, kept = 0;
	const char *they = who->agent ? "it" : "them";
	char line[160], name[96];
	for (int i = 0; i < who->nkeeps; i++) {
		kept += __builtin_popcount(who->keep[i].on);
	}
	if (who->nkeeps) {
		snprintf(line, sizeof(line), "For now %s kept to a desktop, and off all others.",
			who->agent ? "it is" : "they are");
		y = qoo_page_text(app, PANE_PAGE, line, x, y - 2, w) + 8;
	}
	int bx = x;
	bool can = at && !at->home && kept != 1;
	if (can) {
		qoo_page_desktop_name(app, at, on, name, sizeof(name));
		snprintf(line, sizeof(line), "Keep %s to %.90s", they, name);
		int bw = qoo_page_button_width(app, line);
		struct piece *p = qoo_page_button(app, PANE_PAGE, DO_KEEP, "only", line, QUIET, x, y, bw < w ? bw : w);
		p->who = who->id;
		qoo_page_desktop(p, at, on);
		bx += bw + GAP;
	}
	if (who->nkeeps && about) {
		int bw = qoo_page_button_width(app, "Remove this limit");
		if (bx > x && bx + bw > x + w) {
			bx = x;
			y += qoo_page_button_height(app) + GAP;
		}
		struct piece *p = qoo_page_button(app, PANE_PAGE, DO_KEEP, "all", "Remove this limit", QUIET, bx, y, bw);
		p->who = who->id;
		p->desktop = -1;
	}
	return y + (can || (who->nkeeps && about) ? qoo_page_button_height(app) + 14 : 0);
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
	char line[256], where[160];
	int right = x + w, face = 50, by_top = y + (face - qoo_page_button_height(app)) / 2, desktop;
	if (app->narrow) { // (then what is to be done with them is above their name)
		qoo_page_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, qoo_page_button_width(app, "‹  All"));
		by_top = y;
		y += qoo_page_button_height(app) + 14;
	}
	add_door(app, who, &right, by_top);
	struct qoo_output *at = elsewhere(app, who, &desktop);
	if (at) {
		const char *go = who->agent ? "Go to it" : "Go to them";
		int bw = qoo_page_button_width(app, go);
		right -= bw;
		struct piece *p = qoo_page_button(app, PANE_PAGE, DO_GO, "go", go, PLAIN, right, by_top, bw);
		p->who = who->id;
		qoo_page_desktop(p, at, desktop);
	}
	struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_FACE, DO_NOTHING, "", qoo_person_called(who), x, y, face, face);
	p->who = who->id;
	int name_w = (app->narrow ? x + w : right - 12) - x - face - 15;
	if (app->typing) {
		p = qoo_page_add(app, PANE_PAGE, LOOK_FIELD, DO_NOTHING, "name", app->text, x + face + 15, y,
			name_w > 260 ? 260 : name_w, 30);
	} else {
		p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "name", qoo_person_called(who), x + face + 15, y,
			name_w, 28);
		p->who = who->id;
		p->n = 1; // (as large as names of pages are)
	}
	whereabouts(who, by, where, sizeof(where));
	const char *login = qoo_person_named(who) ? "Named account" : who->login;
	snprintf(line, sizeof(line), "%s%s%s", login, login[0] ? "  ·  " : "", where);
	p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "about", line, x + face + 15, y + 30, name_w, 18);
	p->n = 2;
	y += face + 20;
	qoo_out_note(by, who, qoo_out_how(by, who), line, sizeof(line));
	if (line[0]) {
		y = qoo_page_text(app, PANE_PAGE, line, x, y - 4, w) + 14;
	}
	if (!self && !head) {
		y = add_devices(app, who, x, y, w);
	}
	if (self || head) {
		y = qoo_page_text(app, PANE_PAGE, self ? "This is you. You are an admin: you may do and change "
			"everything." : who->owner ? "This machine is theirs. They are always an admin, and only "
			"they can open the admin screen." : "The admin screen of this machine. Only whoever it "
			"belongs to can open it, and what is done there is done as admin.", x, y, w) + 18;
		y = add_devices(app, who, x, y, w);
	} else {
		y = qoo_page_head(app, PANE_PAGE, who->entry == QOO_ENTRY_OUT ?
			"Permissions if let in" : "General permissions", x, y, w);
		if (!who->admin) {
			y = add_switches(app, DO_LEVEL, "level", who->id, usually(who), x, y, w) + GAP;
		}
		if (!who->agent && !who->outside && who->entry == QOO_ENTRY_IN) {
			y = qoo_page_option(app, DO_ADMIN, "admin", "Admin", "Can do everything and change "
				"other people’s permissions. Only the owner can open the admin screen.", who->id, who->admin,
				x, y, w) + GAP;
		}
		y += 10;
	}
	bool limits = can_limit(app, who);
	if (limits && !who->outside) {
		y = qoo_page_head(app, PANE_PAGE, "On each desktop", x, y, w);
		y = qoo_page_text(app, PANE_PAGE, "What is set for a desktop counts there, instead of what is above.",
			x, y - 5, w) + 8;
		y = add_kept(app, who, x, y, w);
		y = add_desktops(app, who, x, y, w) + 4;
	}
	if (limits) {
		y = add_windows(app, who, x, y, w);
	}
	/* The rest, which is seldom needed. */
	struct qoo_grant *grant = lent_to(who);
	struct qoo_output *own = qoo_goes_home(by) ? qoo_home_of(who) : NULL, *here = NULL;
	bool there = own && (at == own || (qoo_cursor_desktop(by, &here) == 0 && here == own));
	bool goes = !about && who->stays && !who->owner && !qoo_audience_of(who);
	if (goes && qoo_homes_stuck(by->server)) {
		y = qoo_page_text(app, PANE_PAGE, QOO_HOMES_STUCK, x, y, w) + 8;
	}
	if (grant && (grant->clip_reads || grant->clip_writes)) {
		snprintf(line, sizeof(line), "Text taken from its clipboard: %u×, put there: %u×",
			grant->clip_reads, grant->clip_writes);
		y = qoo_page_text(app, PANE_PAGE, line, x, y, w) + 10;
	}
	bool fence = grant && change && grant->own_cursor && !grant->guest && wl_list_length(&by->server->outputs) > 1;
	if (fence && about->fence && about->fence->home) {
		qoo_home_words(about->fence, by, where, sizeof(where), true);
	} else {
		snprintf(where, sizeof(where), "%s", about && about->fence ? about->fence->wlr_output->name : "any screen");
	}
	snprintf(line, sizeof(line), "Kept to: %.80s", where);
	const struct { bool there; enum does does; const char *id, *label; int how; } last[] = {
		{own && !there && qoo_desktop_open_to(own, 0, by), DO_GO, "home", self ? "Go to your own desktop" :
			"Go to their own desktop", QUIET},
		{(about && !is_main(who)) || qoo_person_named(who), DO_RENAME, "rename", "Rename", QUIET},
		{about != NULL, DO_COLOR, "colour", "Change colour", QUIET},
		{grant && change, DO_PAUSE, "pause", grant && grant->paused ? "Go on" : "Pause", QUIET},
		{goes && !qoo_homes_stuck(by->server), DO_FORGET, "forget",
			qoo_person_named(who) ? "Remove this account" : "Forget them", QUIET},
		{fence, DO_FENCE, "screen", line, QUIET},
	};
	int lx = x;
	y += 4;
	for (size_t i = 0; i < sizeof(last) / sizeof(last[0]); i++) {
		int bw = last[i].there ? qoo_page_button_width(app, last[i].label) : 0;
		if (!bw) {
			continue;
		} else if (lx > x && lx + bw > x + w) {
			lx = x;
			y += qoo_page_button_height(app) + GAP;
		}
		p = qoo_page_button(app, PANE_PAGE, last[i].does, last[i].id, last[i].label, last[i].how, lx, y, bw);
		p->who = who->id;
		if (last[i].does == DO_PAUSE) p->on = grant->paused;
		if (last[i].does == DO_GO) {
			qoo_page_desktop(p, own, 0);
		}
		lx += bw + GAP;
	}
	app->full[PANE_PAGE] += 18;
}

/* They were here a moment ago. */
static void build_gone(struct qoo_qooers *app) {
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	if (app->narrow) {
		qoo_page_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, qoo_page_button_width(app, "‹  All"));
		y += qoo_page_button_height(app) + 14;
	}
	char line[96];
	snprintf(line, sizeof(line), "%s has gone", app->left);
	struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "gone", line, x, y, w, 28);
	p->n = 1;
	qoo_page_text(app, PANE_PAGE, "Choose somebody in the list to see what they may do.", x, y + 34, w);
}

/* How somebody comes here who has not been yet. */
static void build_invite(struct qoo_qooers *app, struct qoo_server *server) {
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	if (app->narrow) {
		qoo_page_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, qoo_page_button_width(app, "‹  All"));
		y += qoo_page_button_height(app) + 14;
	}
	w = w > 560 ? 560 : w;
	struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "invite-title", "Invite somebody",
		x, y, w, 28);
	p->n = 1;
	y += 40;
	const char *address = server->address;
	/* (Not with a link that somebody may have from elsewhere, and nothing here knows of.) */
	const char *trouble = qoo_joining_trouble(server);
	bool offered = qoo_joining_offered(server);
	if (!offered && !qoo_joining_guests(server, NULL, 0)) {
		qoo_page_text(app, PANE_PAGE, "This computer does not share its screen yet. Sharing is explained "
			"in the README under “Everybody with a screen of their own”.", x, y, w);
		return;
	}
	if ((!address[0] || trouble) && offered) {
		qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "closed", address[0] ?
			"Nobody can come in just now" : "Nobody can come in yet", x, y, w, 24);
		y = qoo_page_text(app, PANE_PAGE, trouble ? trouble : "Turn this on, and people can join from a "
			"browser, each with a pointer and a keyboard of their own. They sign in with Tailscale, and "
			"you let them in.", x, y + 26, w) + 14;
		if (trouble && qoo_joining_guests(server, NULL, 0)) {
			y = qoo_page_text(app, PANE_PAGE, "Turning it off ends sharing for everyone here.", x, y, w) + 14;
		}
		if (!qoo_joining_may(app->launcher->cursor)) {
			qoo_page_text(app, PANE_PAGE, "Change this at the machine", x, y, w);
			return;
		}
		const char *label = trouble ? "Turn it off" : "Turn on joining from a browser";
		if (!trouble && qoo_page_button_width(app, label) > w) label = "Turn it on";
		p = qoo_page_button(app, PANE_PAGE, DO_JOINING, "joining", label,
			trouble ? PLAIN : STRONG, x, y, qoo_page_button_width(app, label));
		qoo_text_copy(p->note, sizeof(p->note), trouble ? "off" : "on");
		return;
	}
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
		qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, id, steps[i][0], x, y, w, 24);
		if (i == 0 && address[0]) {
			int h = qoo_text_block(NULL, FONT, address, 0, 0, w - 22, 6, NULL);
			p = qoo_page_add(app, PANE_PAGE, LOOK_TEXT, DO_NOTHING, "address", "", x + 22, y + 30, w - 22, h);
			qoo_text_copy(p->note, sizeof(p->note), address);
			p->on = true;
			y += h - 18;
			const char *copy = strcmp(app->copied, address) ? "Copy it" : "Copied, here in qoo";
			p = qoo_page_button(app, PANE_PAGE, DO_COPY, "copy", copy, PLAIN, x + 22, y + 58,
				qoo_page_button_width(app, copy));
			qoo_text_copy(p->note, sizeof(p->note), address);
			y += 58 + qoo_page_button_height(app) + 20;
			continue;
		}
		y = qoo_page_text(app, PANE_PAGE, steps[i][1], x + 22, y + 26, w - 22) + 18;
	}
}

/* One more account for the owner, by its name. */
static void build_make(struct qoo_qooers *app, struct qoo_cursor *by) {
	int x = app->narrow ? EDGE : 26, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	if (app->narrow) {
		qoo_page_button(app, PANE_PAGE, DO_BACK, "back", "‹  All", QUIET, x, y, qoo_page_button_width(app, "‹  All"));
		y += qoo_page_button_height(app) + 14;
	}
	w = w > 560 ? 560 : w;
	struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_TITLE, DO_NOTHING, "make-title", "New named account",
		x, y, w, 28);
	p->n = 1;
	char line[256];
	snprintf(line, sizeof(line), "A named account has its own screen and permissions. "
		"%s can use it from the list of screens.", qoo_person_head(by->who) ? "Only you" : "Only the owner");
	y = qoo_page_text(app, PANE_PAGE, line, x, y + 38, w) + 18;
	y = qoo_page_head(app, PANE_PAGE, "Account name", x, y, w);
	int bw = qoo_page_button_width(app, "Create"), room = w - bw - GAP;
	app->typing = true;
	qoo_page_add(app, PANE_PAGE, LOOK_FIELD, DO_NOTHING, "make-name", app->text, x, y, room > 260 ? 260 : room,
		qoo_page_button_height(app));
	p = qoo_page_button(app, PANE_PAGE, DO_MAKE, "make", "Create", STRONG, x + (room > 260 ? 260 : room) + GAP, y, bw);
	p->off = !app->text[0];
	qoo_page_text(app, PANE_PAGE, "You can set permissions next.", x, y + qoo_page_button_height(app) + 12, w);
}

/* ---- the table -------------------------------------------------------------------- */

static int table_row_height(const struct qoo_qooers *app) {
	return app->touch ? 48 : 42;
}

static void build_table(struct qoo_qooers *app, struct qoo_server *server) {
	struct place all[MOST_PLACES];
	int n = qoo_page_places(server, all, MOST_PLACES);
	int x = app->narrow ? EDGE : 24, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 10 : 18;
	int names = app->narrow ? w * 34 / 100 : 236, least = app->narrow ? 66 : 104;
	int room = (w - names) / (least + GAP);
	app->columns = room - 1 < n ? room - 1 : n;
	app->columns = app->columns < 1 ? 1 : app->columns;
	if (app->first > n - app->columns) app->first = n - app->columns;
	if (app->first < 0) app->first = 0;
	int each = (w - names) / (app->columns + 1) - GAP;
	/* What each column is stays where it is, however far down the names go. */
	struct wlr_box *page = &app->view[PANE_PAGE];
	int start = app->n;
	// Leave space for two whole rows on a phone on its side.
	int gap = page->height < 330 ? 2 : GAP;
	if (page->height < 330) y = 6;
	y = qoo_page_text(app, PANE_TOP, "Window settings come first, then desktop settings, then general ones.", x, y, w) + gap;
	bool beside = app->searchable && n > app->columns && w >= 540;
	int find_w = beside ? w - 280 : w;
	if (find_w > 360) find_w = 360;
	if (app->searchable) {
		qoo_page_find(app, PANE_TOP, x, y, find_w);
		if (!beside) y += qoo_page_button_height(app) + gap;
	}
	if (n > app->columns) { // (the others are to the left and right of those)
		int bw = app->touch ? 46 : 38;
		struct piece *p = qoo_page_button(app, PANE_TOP, DO_COLUMNS, "before", "‹", QUIET,
			x + w - 2 * bw - GAP, y, bw);
		p->desktop = -1;
		p->off = app->first == 0;
		p = qoo_page_button(app, PANE_TOP, DO_COLUMNS, "after", "›", QUIET, x + w - bw, y, bw);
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
		p = qoo_page_add(app, PANE_TOP, LOOK_TITLE, DO_NOTHING, "which", line, x + skip, y,
			w - skip - 2 * bw - 2 * GAP, qoo_page_button_height(app));
		p->n = 2;
		y += qoo_page_button_height(app) + gap;
	}
	int headings = app->n;
	qoo_page_add(app, PANE_TOP, LOOK_HEAD, DO_NOTHING, "column-0", app->narrow ? "General" : "In general",
		x + names + GAP, y, each, 22);
	for (int c = 0; c < app->columns && c < n; c++) {
		char id[48], name[96];
		const struct place *at = &all[app->first + c];
		qoo_page_desktop_name(app, at->output, at->desktop, name, sizeof(name));
		snprintf(id, sizeof(id), "column-%d", app->first + c + 1);
		// Leave room for the rows on a short screen. The picker has the full name.
		int h = heading_height(name, each);
		if (h > page->height / 6) h = 22;
		qoo_page_add(app, PANE_TOP, LOOK_HEAD, DO_NOTHING, id, name, x + names + GAP + (c + 1) * (each + GAP),
			y, each, h);
	}
	app->full[PANE_TOP] += 4;
	int h = table_row_height(app), first_row = 2 + pin_top(app, PANE_PAGE, start, headings, 2 + h);
	y = first_row;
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
			if (!qoo_page_somebody(who) || who->outside || !matches(app, who)) {
				continue;
			}
		}
		char id[48];
		uint32_t of = who ? who->id : 0;
		snprintf(id, sizeof(id), "row-%u", of);
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_PERSON, who ? DO_PERSON : DO_NOTHING, id,
			who ? qoo_person_called(who) : app->narrow ? "Others" : "Everybody else", x, y, names, h);
		p->who = of;
		p->n = -1; // (no more than the name)
		if (who && who->admin) { // (the same everywhere, and nothing to press)
			int columns = 1 + (app->columns < n ? app->columns : n);
			snprintf(id, sizeof(id), "cell-%u", of);
			p = qoo_page_add(app, PANE_PAGE, LOOK_CELL, DO_NOTHING, id, "Everything", x + names + GAP, y,
				columns * (each + GAP) - GAP, h);
			snprintf(p->note, sizeof(p->note), "%s", qoo_level_name(QOO_ALL));
			p->who = of;
			p->n = QOO_ALL;
			p->off = true;
			y += h + GAP;
			continue;
		}
		for (int c = -1; c < app->columns && c < n; c++) {
			const struct place *at = c < 0 ? NULL : &all[app->first + c];
			bool said = true;
			enum qoo_why why = QOO_WHY_PERSON;
			enum qoo_level level = at ? level_there(server, who, at->output, at->desktop, &said, &why) :
				who ? usually(who) : qoo_level_chosen(server, false);
			snprintf(id, sizeof(id), "cell-%u-%d", of, at ? app->first + c + 1 : 0);
			p = qoo_page_add(app, PANE_PAGE, LOOK_CELL, at ? DO_ASK_DESK : DO_ASK_LEVEL, id, why == QOO_WHY_KEPT ?
				"Kept off" : qoo_level_short(level), x + names + GAP + (c + 1) * (each + GAP), y, each, h);
			snprintf(p->note, sizeof(p->note), "%s", qoo_level_name(level));
			p->who = of;
			p->n = (int)level;
			p->said = at ? said : false;
			p->on = !at;
			p->off = !can_limit(app, who);
			if (at) {
				qoo_page_desktop(p, at->output, at->desktop);
			}
		}
		y += h + GAP;
	}
	if (y == first_row) {
		no_match(app, PANE_PAGE, x, y, w);
	} else {
		qoo_page_text(app, PANE_PAGE, "Press a square to change it. A frame marks a setting for that desktop.", x, y + 6, w);
	}
	app->full[PANE_PAGE] += 16;
}

/* ---- somebody new ------------------------------------------------------------------ */

static void build_new(struct qoo_qooers *app, struct qoo_server *server) {
	static const char *const entry[2][3] = {
		{"Ask me first", "ask", "A question comes up on the admin screen, and in the list here"},
		{"Let them in", "in", "They come in at once, and may do what is said below"}};
	int x = app->narrow ? EDGE : 24, w = app->view[PANE_PAGE].width - 2 * x, y = app->narrow ? 12 : 20;
	w = w > 760 ? 760 : w;
	y = qoo_page_head(app, PANE_PAGE, "Somebody who signs in", x, y, w);
	int each = (w - GAP) / 2, note = 0;
	for (int i = 0; i < 2; i++) {
		int h = qoo_text_block(NULL, FONT_SMALL, entry[i][2], 0, 0, each - 20, 4, NULL);
		note = h > note ? h : note;
	}
	for (int i = 0; i < 2; i++) {
		char id[48];
		snprintf(id, sizeof(id), "entry-%s", entry[i][1]);
		struct piece *p = qoo_page_add(app, PANE_PAGE, LOOK_CARD, DO_NEW_ENTRY, id, entry[i][0],
			x + i * (each + GAP), y, each, 26 + qoo_page_high(FONT_BOLD) + note);
		qoo_text_copy(p->note, sizeof(p->note), entry[i][2]);
		p->n = i;
		p->on = qoo_signin_open(server) == (i == 1);
	}
	y += 26 + qoo_page_high(FONT_BOLD) + note + 22;
	y = qoo_page_head(app, PANE_PAGE, "What somebody new may do", x, y, w);
	y = add_switches(app, DO_NEW_PEOPLE, "new", 0, qoo_level_chosen(server, false), x, y, w) + 22;
	y = qoo_page_head(app, PANE_PAGE, "Default permissions for agents", x, y, w);
	y = add_switches(app, DO_NEW_AGENTS, "agents", 0, qoo_agents_level(server), x, y, w) + 22;
	y = qoo_page_text(app, PANE_PAGE, "Settings for a person, desktop or window override these defaults. "
		"People control the apps they open.", x, y, w) + 22;
	y = qoo_page_head(app, PANE_PAGE, "Another mouse or keyboard at this machine", x, y, w);
	qoo_page_button(app, PANE_PAGE, DO_ADD, "add", "+  A qooer for it", QUIET, x, y,
		qoo_page_button_width(app, "+  A qooer for it"));
	y += qoo_page_button_height(app) + 8;
	char line[256];
	snprintf(line, sizeof(line), "A mouse gets a pointer of its own when it first moves. For a keyboard, "
		"hold %s and press the number of its qooer on it.",
		qoo_chord_send(server, app->launcher->cursor, false));
	qoo_page_text(app, PANE_PAGE, line, x, y, w);
	app->full[PANE_PAGE] += 18;
}

/* ---- switches and questions --------------------------------------------------- */

void qoo_page_confirm(struct qoo_qooers *app, const struct piece *p, const char *question,
		const char *label) {
	app->asks = *p;
	qoo_text_copy(app->question, sizeof(app->question), question);
	qoo_text_copy(app->yes, sizeof(app->yes), label);
	app->scroll[PANE_PICK] = 0;
	strcpy(app->lit, "cancel");
	app->keys = true;
	qoo_cursor_glass(app->launcher->cursor, &app->key_x, &app->key_y);
}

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
	bool ending = of->does == DO_JOINING;
	char leaving[160];
	/* (What it was about may have gone.) */
	if (!from || from->off || from->does != of->does || (of->who && !who) ||
			(ending && (!app->launcher->ending_sharing || strcmp(from->note, "off") ||
				!qoo_joining_guests(server, leaving, sizeof(leaving)))) ||
			(of->does == DO_FORGET && (!who || from->who != of->who || strcmp(who->name, of->note))) ||
			(of->does == DO_ASK_DESK && (!output ||
			of->desktop >= output->ndesktops || output->desktop_owner[of->desktop])) ||
			(of->window && (!window || !window->mapped))) {
		app->asks.does = DO_NOTHING;
		return;
	}
	struct piece at = *from; // (they move when there are more)
	char title[176], name[96] = "", undo[96] = "";
	if (output) {
		qoo_page_desktop_name(app, output, of->desktop, name, sizeof(name));
	}
	snprintf(title, sizeof(title), "%.60s%s%.90s", who ? qoo_person_called(who) : "Everybody else",
		of->does == DO_ASK_LEVEL ? ", in general" : of->does == DO_ASK_WINDOW ? " and " : " on ",
		of->does == DO_ASK_WINDOW ? qoo_toplevel_title(window) : name);
	/* What follows, if nothing is said of this alone. */
	bool confirm = ending || of->does == DO_FORGET || of->does == DO_GIVE_NOW;
	bool can_undo = !confirm && of->does != DO_ASK_LEVEL;
	bool let = of->does == DO_ASK_LET || of->does == DO_ASK_CHOICE;
	bool few = of->does == DO_ASK_CHOICE && !of->on; // (and then all the switches)
	if (confirm) {
		qoo_text_copy(title, sizeof(title), app->question);
	} else if (let) {
		qoo_mine_asks(app, of, title, sizeof(title), undo, sizeof(undo));
		can_undo = undo[0] != '\0';
	} else if (of->does == DO_ASK_DESK) {
		enum qoo_level all = output->desktop_access[of->desktop].everyone;
		enum qoo_level level = who && all && !(who->outside && (all & ~who->level)) ? all & who->most :
			who ? usually(who) : qoo_level_chosen(server, false);
		snprintf(undo, sizeof(undo), "%s: %s", who && all ? "As for everybody else there" :
			"As in general", qoo_level_short(level));
	} else if (can_undo) {
		snprintf(undo, sizeof(undo), who && qoo_window_own(who, window) ? "It is theirs: Everything" :
			"As the desktop it is on");
	}
	int w = 330, row = app->touch ? 50 : 44, y = 8;
	w = w > app->w - 16 ? app->w - 16 : w;
	/* On a short screen leave room beside the button. A second tap there must not end sharing. */
	int right = app->view[at.pane].x + at.box.x + at.box.width + 4;
	if (ending && app->h < 400) w = MIN(w, MAX(150, app->w - right - 8));
	qoo_page_add(app, PANE_PICK, LOOK_PLATE, DO_NOTHING, "plate", "", 0, 0, w, 10);
	int plate = app->n - 1;
	int heading = heading_height(title, w - 28);
	qoo_page_add(app, PANE_PICK, LOOK_HEAD, DO_NOTHING, "pick-title", title, 14, y, w - 28, heading);
	y += heading + 4;
	if (confirm) {
		if (ending) y = qoo_page_text(app, PANE_PICK, leaving, 14, y, w - 28) + 8;
		qoo_page_button(app, PANE_PICK, DO_CANCEL, "cancel", ending ? "Keep sharing" : "Cancel", PLAIN, 10, y, w - 20);
		y += qoo_page_button_height(app) + GAP;
		qoo_page_button(app, PANE_PICK, DO_CONFIRM, "confirm", app->yes,
			ending || of->does == DO_FORGET ? DANGER : STRONG, 10, y, w - 20);
		y += qoo_page_button_height(app);
	} else if (can_undo) {
		int h = app->touch ? 40 : 34;
		struct piece *p = qoo_page_add(app, PANE_PICK, LOOK_OPTION, DO_PICK, "pick-undo", undo, 6, y, w - 12, h);
		p->n = -1;
		p->on = !at.said;
		y += h + 2;
	}
	enum qoo_can which[QOO_CANS];
	bool single = of->does == DO_ASK_WINDOW || let;
	int n = confirm || few ? 0 : qoo_cans_of(single, which);
	if (few) {
		y = qoo_mine_choices(app, of, (enum qoo_level)at.n, can_undo && !at.said, y, w);
	}
	for (int i = 0; i < n; i++, y += row) {
		qoo_page_switch(app, PANE_PICK, DO_PICK, "pick", which[i], (enum qoo_level)at.n,
			let ? qoo_mine_never(app, of, which[i]) :
			qoo_can_never(who, which[i], single), 6, y, w - 12, row);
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
	bool over = top < below && top + h > py;
	if (ending && over) px = app->w - w - 8;
	/* (Nor is a second tap to choose something there.) */
	if (let && over && view->x + at.box.x - 8 - w >= 8) px = view->x + at.box.x - 8 - w;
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

/* Is that page one of this app's, for them? */
static bool has_tab(const struct qoo_qooers *app, int tab, bool admin) {
	return app->mine == (tab >= TAB_OPEN) && (tab != TAB_ALL || admin);
}

/* What it is called, and each of its pages. */
static void add_tabs(struct qoo_qooers *app, bool admin, int closes) {
	int x = 16;
	const char *name = app->mine ? "Mine" : "Qooers";
	int title = qoo_page_wide("Sans Bold 13", name), all = 0, gap = app->narrow ? 14 : 22, tabs = 0;
	for (int t = 0; t < TABS; t++) {
		if (has_tab(app, t, admin)) {
			all += qoo_page_wide(FONT, tab_names[t]) + gap;
			tabs++;
		}
	}
	if (x + title + gap + all + closes <= app->w) {
		struct piece *p = qoo_page_add(app, PANE_FRAME, LOOK_TITLE, DO_NOTHING, "title", name, x, 0, title + 2, HEAD_H);
		p->n = 3;
		x += title + gap;
	}
	int spare = app->w - closes - x - all;
	for (int t = 0; t < TABS; t++) {
		if (!has_tab(app, t, admin)) {
			continue;
		}
		char id[48];
		int tw = qoo_page_wide(FONT, tab_names[t]);
		tw = spare < 0 ? tw + spare / tabs : tw; // (there is not even room for those)
		snprintf(id, sizeof(id), "tab-%s", tab_ids[t]);
		struct piece *p = qoo_page_add(app, PANE_FRAME, LOOK_TAB, DO_TAB, id, tab_names[t], x - gap / 2, 0,
			tw + gap, HEAD_H);
		p->n = t;
		p->on = t == (int)app->tab;
		x += tw + gap;
	}
}

/* False: it is not for them any more. */
static bool build(struct qoo_qooers *app) {
	struct qoo_cursor *by = app->launcher->cursor;
	struct qoo_server *server = by->server;
	bool admin = qoo_cursor_admin(by);
	if (!(admin || app->mine) || qoo_lent(by) || (by->guest && !by->own)) {
		return false;
	}
	app->tab = app->tab == TAB_ALL && !admin ? TAB_OPEN : app->tab;
	struct wlr_box area;
	qoo_cursor_glass_area(by, app->ax, app->ay, &area);
	if (area.width <= 0) {
		area = (struct wlr_box){0, 0, 1280, 720};
	}
	app->touch = qoo_touch_area(by, &area);
	app->w = area.width - 16 < MOST_W ? area.width - 16 : MOST_W;
	app->h = area.height - 16 < MOST_H ? area.height - 16 : MOST_H;
	app->narrow = app->w < NARROW;
	/* Whoever it is about may have gone. Then it says that, and not what somebody else may
	 * do: a click or a key that was on its way was not meant for them. */
	struct qoo_person *who = qoo_person_by_id(server, app->who), *each;
	if (app->mine) {
		who = NULL; // (it is about windows)
	} else if (who && who->entry != QOO_ENTRY_ASKED && (qoo_page_here(who) || who->stays)) {
		snprintf(app->left, sizeof(app->left), "%s", qoo_person_called(who));
	} else if (app->left[0]) {
		app->typing = false;
		app->who = 0;
		who = NULL;
	} else {
		who = NULL;
		wl_list_for_each(each, &server->people, link) {
			if (qoo_page_here(each) && (!who || (who == by->who || qoo_person_head(who)))) {
				who = each;
			}
		}
		who = who ? who : by->who;
		app->who = who->id;
		app->scroll[PANE_PAGE] = 0;
	}
	int people = 0;
	wl_list_for_each(each, &server->people, link) {
		if (each->stays || qoo_page_here(each)) people++;
	}
	if (!app->mine) { // (there it goes by how many windows there are)
		app->searchable = people >= 10;
		if (!app->searchable) app->find[0] = '\0';
	}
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
	int closes = app->touch ? 44 : 34;
	if (!app->mine || !qoo_mine_shares(app)) {
		add_tabs(app, admin, closes);
	}
	qoo_page_add(app, PANE_FRAME, LOOK_CLOSE, DO_CLOSE, "close", "", app->w - closes - 4, (HEAD_H - closes) / 2,
		closes, closes);

	if (app->mine) {
		qoo_mine_build(app, server);
	} else if (app->tab == TAB_TABLE) {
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
				qoo_page_text(app, PANE_PAGE, "Choose a name to see what they may do.",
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

void qoo_page_fill(cairo_t *cr, const struct wlr_box *b, double r, double red, double green, double blue,
		double alpha) {
	qoo_rounded_rect(cr, b->x, b->y, b->width, b->height, r);
	cairo_set_source_rgba(cr, red, green, blue, alpha);
	cairo_fill(cr);
}

void qoo_page_frame(cairo_t *cr, const struct wlr_box *b, double r, double width, const float *c, double alpha) {
	qoo_rounded_rect(cr, b->x + width / 2, b->y + width / 2, b->width - width, b->height - width, r);
	cairo_set_source_rgba(cr, c[0], c[1], c[2], alpha);
	cairo_set_line_width(cr, width);
	cairo_stroke(cr);
}

/* In the middle of a line that is as high as the box. */
int qoo_page_line(cairo_t *cr, const char *font, const char *text, double x, const struct wlr_box *b,
		int room, const float *color) {
	return qoo_text_draw(cr, font, text, x, b->y + (b->height - qoo_page_high(font)) / 2.0, room, color);
}

/* Black or white, whichever has more contrast with the circle as drawn. */
static const float *face_ink(const float fill[3]) {
	static const float black[4] = {0, 0, 0, 1}, white[4] = {1, 1, 1, 1};
	static const double weight[3] = {0.2126, 0.7152, 0.0722};
	double light = 0;
	for (int i = 0; i < 3; i++) {
		double c = fill[i];
		light += weight[i] * (c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4));
	}
	return (light + 0.05) / 0.05 > 1.05 / (light + 0.05) ? black : white;
}

/* (Of nobody in particular, with no name: a question mark.) */
void qoo_page_face(cairo_t *cr, struct qoo_person *who, const char *name, double x, double y, double size,
		bool away) {
	static const float nobody[3] = {0.93f, 0.82f, 0.34f};
	const float *c = who ? who->color : name ? agent_color : nobody;
	/* Mute the circle against the popup background, leaving the initial opaque. */
	static const float background[3] = {0.12f, 0.13f, 0.16f};
	float fill[3];
	for (int i = 0; i < 3; i++) {
		fill[i] = away ? 0.42f * c[i] + 0.58f * background[i] : c[i];
	}
	const float *ink = face_ink(fill);
	cairo_new_path(cr);
	cairo_arc(cr, x + size / 2, y + size / 2, size / 2, 0, 2 * M_PI);
	cairo_set_source_rgb(cr, fill[0], fill[1], fill[2]);
	cairo_fill(cr);
	if (who && is_main(who)) {
		cairo_save(cr);
		cairo_translate(cr, x + size / 2, y + size / 2);
		cairo_scale(cr, size / 24, size / 24);
		cairo_set_source_rgb(cr, ink[0], ink[1], ink[2]);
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
		qoo_text_draw(cr, font, letter, x + (size - w) / 2, y + (size - h) / 2, 0, ink);
	}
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
	return tag[0] ? qoo_page_wide("Sans 8", tag) + 14 + 7 : 0;
}

static void draw_person(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b) {
	struct qoo_person *who = p->who ? qoo_person_by_id(app->launcher->cursor->server, p->who) : NULL;
	bool brief = p->n < 0, tight = brief && app->narrow;
	struct wlr_box line = *b; // (of a card with buttons below it, that is the rest)
	if (p->said && !p->window) {
		line.height = app->touch ? 62 : 54;
	}
	if (p->on) {
		qoo_page_fill(cr, b, 9, 0.15, 0.25, 0.37, 1);
	} else if (p->said) {
		qoo_page_fill(cr, b, 9, 0.17, 0.19, 0.23, 1);
		qoo_page_frame(cr, b, 9, 1, text_color, 0.14);
	}
	int size = tight ? 22 : 32;
	double x = b->x + (brief ? 2 : 9);
	qoo_page_face(cr, who, who || p->window ? p->label : NULL, x, line.y + (line.height - size) / 2.0, size, who && !qoo_page_here(who) && !p->said);
	x += size + (tight ? 6 : 11);
	int right = b->x + b->width - 8;
	if (!brief && !p->said && p->screen[0]) {
		const char *word = p->screen; // (what they may do)
		int w = qoo_page_wide(FONT_SMALL, word) + 16;
		struct wlr_box chip = {right - w, line.y + (line.height - 22) / 2, w, 22};
		qoo_page_fill(cr, &chip, 7, 1, 1, 1, 0.07);
		qoo_page_line(cr, FONT_SMALL, word, chip.x + 8, &chip, 0, dim_color);
		right -= w + 8;
	} else if (p->said) {
		right -= p->n;
	}
	int tag = tight ? 0 : tag_width(who), room = right - (int)x - tag;
	int w, h = qoo_page_high(FONT), small = qoo_page_high(FONT_SMALL);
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
	if (p->n < (int)QOO_BOX) {
		qoo_page_fill(cr, b, 8, 0.15, 0.155, 0.175, 1);
		qoo_page_frame(cr, b, 8, 1, text_color, 0.10);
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
		*it = (struct qoo_back){.name = qoo_page_app_of(window), .color = {0.55f, 0.58f, 0.64f},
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
	if (n > 0 || p->n >= (int)QOO_BOX) {
		qoo_back_picture(cr, items, 0, n, -1, b->x, b->y, b->width, b->height);
	} else {
		int w;
		qoo_text_size(FONT_SMALL, "Not there for them", b->width - 12, &w, NULL);
		qoo_page_line(cr, FONT_SMALL, "Not there for them", b->x + (b->width - w) / 2.0, b, b->width - 12, faint_color);
	}
}

/* At the end of a button that has more come up. */
static void draw_down(cairo_t *cr, const struct wlr_box *b) {
	double cx = b->x + b->width - 14, cy = b->y + b->height / 2.0;
	cairo_set_source_rgb(cr, dim_color[0], dim_color[1], dim_color[2]);
	cairo_set_line_width(cr, 1.3);
	cairo_move_to(cr, cx - 3.5, cy - 1.5);
	cairo_line_to(cr, cx, cy + 2);
	cairo_line_to(cr, cx + 3.5, cy - 1.5);
	cairo_stroke(cr);
}

static void draw_piece(cairo_t *cr, struct qoo_qooers *app, const struct piece *p, const struct wlr_box *b,
		bool lit) {
	/* (Nothing, a box, to look; and then the more, the bluer.) */
	static const double shades[][3] = {{0.14, 0.145, 0.165}, {0.20, 0.21, 0.235}, {0.17, 0.205, 0.265},
		{0.17, 0.25, 0.345}, {0.17, 0.29, 0.44}, {0.17, 0.35, 0.56}};
	static const float blue[4] = {0.42f, 0.64f, 1.0f, 1.0f};
	struct qoo_server *server = app->launcher->cursor->server;
	const float *own = app->launcher->cursor->color;
	double radius = 8;
	int w;
	switch (p->look) {
	case LOOK_TAB:
		qoo_text_size(FONT, p->label, b->width, &w, NULL);
		qoo_page_line(cr, FONT, p->label, b->x + (b->width - w) / 2.0, b, b->width, p->on || lit ? text_color : dim_color);
		if (p->on) {
			cairo_set_source_rgb(cr, own[0], own[1], own[2]);
			cairo_rectangle(cr, b->x + (b->width - w) / 2.0 - 2, b->y + b->height - 2, w + 4, 2);
			cairo_fill(cr);
		}
		return;
	case LOOK_CLOSE: {
		double mx = b->x + b->width / 2.0, my = b->y + b->height / 2.0;
		if (lit || app->touch) {
			qoo_page_fill(cr, &(struct wlr_box){b->x + 4, b->y + 4, b->width - 8, b->height - 8}, 7, 1, 1, 1,
				lit ? 0.14 : 0.08);
		}
		cairo_set_source_rgb(cr, dim_color[0], dim_color[1], dim_color[2]);
		cairo_set_line_width(cr, 1.6);
		if (p->does == DO_BACK) {
			cairo_move_to(cr, mx + 2.5, my - 5.5);
			cairo_line_to(cr, mx - 3, my);
			cairo_line_to(cr, mx + 2.5, my + 5.5);
		} else {
			cairo_move_to(cr, mx - 4.5, my - 4.5);
			cairo_line_to(cr, mx + 4.5, my + 4.5);
			cairo_move_to(cr, mx + 4.5, my - 4.5);
			cairo_line_to(cr, mx - 4.5, my + 4.5);
		}
		cairo_stroke(cr);
		return;
	}
	case LOOK_HEAD:
		if (b->height > 22) {
			qoo_text_block(cr, FONT_SMALL, p->label, b->x, b->y + (22 - qoo_page_high(FONT_SMALL)) / 2.0,
				b->width, 8, dim_color);
		} else {
			qoo_text_name(cr, FONT_SMALL, p->label, b->x, b->y + (b->height - qoo_page_high(FONT_SMALL)) / 2.0,
				b->width, dim_color);
		}
		return;
	case LOOK_TITLE: {
		const char *font = p->n == 1 ? FONT_NAME : p->n == 2 ? FONT_SMALL : p->n == 3 ? "Sans Bold 13" : FONT;
		struct qoo_person *who = p->n == 1 && p->who ? qoo_person_by_id(server, p->who) : NULL;
		int tag = tag_width(who);
		w = qoo_text_name(cr, font, p->label, b->x, b->y + (b->height - qoo_page_high(font)) / 2.0,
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
		qoo_page_fill(cr, b, 0, 1, 1, 1, 0.08);
		return;
	case LOOK_PERSON:
		draw_person(cr, app, p, b);
		radius = 9;
		break;
	case LOOK_FACE: {
		struct qoo_person *who = qoo_person_by_id(server, p->who);
		if (p->who) {
			qoo_page_face(cr, who, p->label, b->x, b->y, b->width, who && !qoo_page_here(who));
			return;
		}
		qoo_page_fill(cr, b, b->width / 2.0, 1, 1, 1, 0.14); // (all others)
		for (int i = -1; i < 2; i++) {
			cairo_new_path(cr);
			cairo_arc(cr, b->x + b->width / 2.0 + 7 * i, b->y + b->height / 2.0, 2, 0, 2 * M_PI);
			cairo_set_source_rgb(cr, text_color[0], text_color[1], text_color[2]);
			cairo_fill(cr);
		}
		return;
	}
	case LOOK_BUTTON: {
		const float *color = p->off ? faint_color : p->n == DANGER ? danger_color :
			p->n == QUIET ? dim_color : text_color;
		if (p->n == STRONG) {
			qoo_page_fill(cr, b, 8, 0.29, 0.50, 0.94, 1);
		} else if (p->n == DANGER) {
			qoo_page_fill(cr, b, 8, 0.23, 0.15, 0.16, 1);
		} else {
			qoo_page_fill(cr, b, 8, 1, 1, 1, p->n == QUIET ? 0.055 : 0.11);
		}
		const char *font = p->n == QUIET ? "Sans 10" : "Sans Bold 10";
		qoo_text_size(font, p->label, b->width - 8, &w, NULL);
		qoo_page_line(cr, font, p->label, b->x + (b->width - w) / 2.0, b, b->width - 8, color);
		break;
	}
	case LOOK_CHIP: {
		if (p->off) { // (a limit an admin set, not a choice)
			qoo_page_line(cr, FONT_SMALL, p->label, b->x + 10, b, b->width - 12, dim_color);
			return;
		}
		if (p->said) {
			qoo_page_fill(cr, b, 8, 0.15, 0.25, 0.37, 1);
		} else {
			qoo_page_fill(cr, b, 8, 1, 1, 1, 0.07);
		}
		qoo_page_line(cr, FONT_SMALL, p->label, b->x + 10, b, b->width - 26, p->said ? text_color : dim_color);
		draw_down(cr, b);
		break;
	}
	case LOOK_CHOICE: {
		const float *color = p->off ? faint_color : text_color;
		bool down = p->does == DO_ASK_CHOICE;
		if (p->on) {
			qoo_page_fill(cr, b, 8, 0.15, 0.25, 0.37, 1);
			qoo_page_frame(cr, b, 8, 1.5, blue, 0.85);
		} else {
			qoo_page_fill(cr, b, 8, 1, 1, 1, p->off ? 0.03 : 0.09);
		}
		qoo_text_size("Sans 10", p->label, b->width - 8, &w, NULL);
		double tx = down ? b->x + 14 : b->x + (b->width - w - (p->on ? 16 : 0)) / 2.0;
		if (p->on) {
			double cy = b->y + b->height / 2.0;
			cairo_move_to(cr, tx, cy + 0.5);
			cairo_line_to(cr, tx + 3.5, cy + 4);
			cairo_line_to(cr, tx + 10, cy - 4);
			cairo_set_source_rgb(cr, color[0], color[1], color[2]);
			cairo_set_line_width(cr, 1.8);
			cairo_stroke(cr);
			tx += 16;
		}
		qoo_page_line(cr, "Sans 10", p->label, tx, b, b->x + b->width - tx - 4, color);
		if (down) {
			draw_down(cr, b);
		}
		break;
	}
	case LOOK_CARD:
		if (p->on) {
			qoo_page_fill(cr, b, 9, 0.15, 0.25, 0.37, 1);
			qoo_page_frame(cr, b, 9, 1.5, blue, 0.85);
		} else {
			qoo_page_fill(cr, b, 9, 1, 1, 1, p->off ? 0.02 : 0.05);
		}
		qoo_text_draw(cr, FONT_BOLD, p->label, b->x + 10, b->y + 11, b->width - 16,
			p->off ? faint_color : text_color);
		qoo_text_block(cr, FONT_SMALL, p->note, b->x + 10, b->y + 14 + qoo_page_high(FONT_BOLD), b->width - 20, 4,
			p->off ? faint_color : dim_color);
		radius = 9;
		break;
	case LOOK_PICTURE:
		draw_picture(cr, app, p, b);
		break;
	case LOOK_SWITCH: {
		bool page = p->pane != PANE_PICK; // (in what came up there is one line for each)
		double top = page ? b->y + 11 : b->y + (b->height - qoo_page_high(FONT) - qoo_page_high(FONT_SMALL)) / 2.0;
		if (page) {
			qoo_page_fill(cr, b, 9, 1, 1, 1, p->off ? 0.02 : 0.05);
		}
		qoo_text_draw(cr, FONT, p->label, b->x + 12, top, b->width - SWITCH_ROOM, p->off ? dim_color : text_color);
		if (page) {
			qoo_text_block(cr, FONT_SMALL, p->note, b->x + 12, top + 1 + qoo_page_high(FONT), b->width - SWITCH_ROOM, 3,
				dim_color);
		} else {
			qoo_text_draw(cr, FONT_SMALL, p->note, b->x + 12, top + qoo_page_high(FONT), b->width - SWITCH_ROOM,
				dim_color);
		}
		struct wlr_box track = {b->x + b->width - 52, b->y + (b->height - 22) / 2, 40, 22};
		if (p->on) {
			qoo_page_fill(cr, &track, 11, 0.29, 0.50, 0.94, p->off ? 0.4 : 1);
		} else {
			qoo_page_fill(cr, &track, 11, 1, 1, 1, 0.16);
		}
		cairo_new_path(cr);
		cairo_arc(cr, track.x + (p->on ? 29 : 11), track.y + 11, 8, 0, 2 * M_PI);
		cairo_set_source_rgba(cr, 0.95, 0.96, 0.98, p->off ? 0.5 : 1);
		cairo_fill(cr);
		break;
	}
	case LOOK_WINDOW: {
		struct qoo_toplevel *window = qoo_toplevel_by_id(server, p->window);
		qoo_page_fill(cr, &(struct wlr_box){b->x, b->y, app->view[PANE_PAGE].width - 2 * p->box.x, 1}, 0, 1, 1, 1, 0.07);
		if (window) {
			const char *id = window->xdg_toplevel->app_id;
			qoo_icon_draw(cr, id ? qoo_icon_for_app_id(server, id) : NULL, qoo_page_app_of(window), b->x,
				b->y + (b->height - 20) / 2.0, 20);
		}
		int room = b->width - 31;
		qoo_text_size(FONT, p->label, room, &w, NULL);
		int note = qoo_page_wide(FONT_SMALL, p->note);
		w = w > room - 60 && note ? (room > note + 90 ? room - note - 12 : room * 6 / 10) : w;
		qoo_page_line(cr, FONT, p->label, b->x + 31, b, w, text_color);
		qoo_page_line(cr, FONT_SMALL, p->note, b->x + 31 + w + 12, b, room - w - 12, dim_color);
		return;
	}
	case LOOK_CELL: {
		if (p->off) { // (nothing to press: it only says so)
			qoo_page_fill(cr, b, 9, 1, 1, 1, 0.045);
		} else {
			enum qoo_level level = (enum qoo_level)p->n;
			const double *shade = shades[level < QOO_BOX ? 0 : level < QOO_SEE ? 1 : 2 +
				qoo_has(level, QOO_MOVE) + qoo_has(level, QOO_USE) + qoo_has(level, QOO_CLOSE)];
			qoo_page_fill(cr, b, 9, shade[0], shade[1], shade[2], p->said || p->on ? 1 : 0.35);
		}
		if (p->said) {
			qoo_page_frame(cr, b, 8, 2, blue, 0.9);
		}
		bool bold = p->said || p->on;
		const float *ink = p->off ? dim_color : text_color;
		const char *font = bold ? "Sans Bold 10" : "Sans 10";
		int room = b->width - 6;
		w = qoo_page_wide(font, p->label);
		if (w > room) {
			font = bold ? "Sans Bold 8" : "Sans 8";
			w = qoo_page_wide(font, p->label);
		}
		if (w > room && strchr(p->label, ' ')) {
			/* On a phone the end of “All but close” is the important part. */
			font = bold ? "Sans Bold 9" : "Sans 9";
			int h = qoo_text_block(NULL, font, p->label, 0, 0, room, 2, NULL);
			qoo_text_block(cr, font, p->label, b->x + 4, b->y + (b->height - h) / 2.0, room, 2, ink);
		} else {
			qoo_page_line(cr, font, p->label, b->x + (b->width - (w < room ? w : room)) / 2.0, b, room, ink);
		}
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
			qoo_page_line(cr, FONT, p->label, b->x + 34, b, room, text_color);
		} else {
			double top = b->y + (b->height - qoo_page_high(FONT) - qoo_page_high(FONT_SMALL)) / 2.0;
			qoo_text_draw(cr, FONT, p->label, b->x + 34, top, room, p->off ? faint_color : text_color);
			qoo_text_draw(cr, FONT_SMALL, p->note, b->x + 34, top + qoo_page_high(FONT), room,
				p->off ? faint_color : dim_color);
		}
		break;
	}
	case LOOK_FIELD:
		qoo_page_fill(cr, b, 7, 0.08, 0.09, 0.11, 1);
		bool editing = p->does != DO_FIND || (lit && app->keys && !app->typing);
		qoo_page_frame(cr, b, 7, 1.5, own, editing ? 1 : lit ? 0.65 : 0.24);
		if (p->does == DO_FIND && !p->label[0]) {
			qoo_page_line(cr, FONT, app->mine ? "Find a window" : "Find people", b->x + 14, b, b->width - 22, dim_color);
		}
		if (editing && !app->asks.does) {
			qoo_field_draw(app->launcher, cr, p->id, FONT, p->label, b->x + 10, b->y + 3,
				b->width - 22, b->height - 6, text_color);
			wlr_box_intersection(&app->launcher->field.box, b, &app->view[p->pane]);
		} else {
			qoo_page_line(cr, FONT, p->label, b->x + 10, b, b->width - 22, text_color);
		}
		return;
	case LOOK_SHOT:
		qoo_mine_draw(cr, app, p, b);
		break;
	case LOOK_PLATE:
		qoo_page_fill(cr, b, 11, 0.155, 0.17, 0.205, 1);
		qoo_page_frame(cr, b, 11, 1, text_color, 0.20);
		return;
	}
	if (lit && p->does && !p->off) {
		qoo_page_fill(cr, b, radius, 1, 1, 1, 0.07);
		if (app->keys) {
			qoo_page_frame(cr, b, radius, 2, own, 1);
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
	qoo_popup_frame(cr, app->w, app->h, own);
	cairo_save(cr);
	qoo_rounded_rect(cr, 2, 2, app->w - 4, app->h - 4, 10);
	cairo_clip(cr);
	qoo_page_fill(cr, &(struct wlr_box){2, 2, app->w - 4, HEAD_H - 2}, 0, 0.10, 0.105, 0.125, 1);
	qoo_page_fill(cr, &(struct wlr_box){2, HEAD_H - 1, app->w - 4, 1}, 0, 1, 1, 1, 0.08);
	const struct wlr_box *list = &app->view[PANE_LIST];
	if (list->height) {
		if (!app->narrow) {
			qoo_page_fill(cr, &(struct wlr_box){list->x + list->width - 1, HEAD_H, 1, app->h - HEAD_H - 2}, 0, 1, 1, 1, 0.08);
		}
		qoo_page_fill(cr, &(struct wlr_box){list->x, list->y + list->height, list->width - 1, 1}, 0, 1, 1, 1,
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
	if (app->mine) {
		qoo_mine_live(app, false);
	}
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
		if (p->box.y + p->box.height + 12 > *scroll + view) *scroll = p->box.y + p->box.height + 12 - view;
		int above = MIN(30, MAX(0, view - p->box.height));
		if (p->box.y - above < *scroll) *scroll = p->box.y - above;
		clamp(app);
	}
}

/* A person can move between groups while the keys are still on them. */
static void follow_keys(struct qoo_qooers *app) {
	const struct piece *p = piece_named(app, app->lit);
	if (!p && app->keys && app->tab == TAB_TABLE &&
			(!strcmp(app->lit, "before") || !strcmp(app->lit, "after"))) {
		/* At the last group of desktops only the way back is still in reach. */
		p = piece_named(app, !strcmp(app->lit, "after") ? "before" : "after");
		if (p) strcpy(app->lit, p->id);
	}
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

/* One of the switches that came up was pressed; or what was said is taken back. */
static void say(struct qoo_qooers *app, const struct piece *p) {
	struct qoo_cursor *by = app->launcher->cursor;
	struct qoo_server *server = by->server;
	struct piece of = app->asks;
	struct qoo_person *who = of.who ? qoo_person_by_id(server, of.who) : NULL;
	enum qoo_can can = (enum qoo_can)p->n;
	bool undo = p->n < 0;
	if (undo) {
		app->asks.does = DO_NOTHING;
	}
	if (of.does == DO_ASK_LET || of.does == DO_ASK_CHOICE) {
		qoo_mine_say(app, &of, undo, can);
		return;
	}
	if ((of.who && !who) || !can_limit(app, who) ||
			(!undo && qoo_can_never(who, can, of.does == DO_ASK_WINDOW))) {
		return;
	}
	enum qoo_level level = undo ? QOO_UNSAID :
		qoo_level_switch(who ? usually(who) : qoo_level_chosen(server, false), can);
	if (of.does == DO_ASK_LEVEL && who && level) {
		qoo_person_level(who, level);
	} else if (of.does == DO_ASK_LEVEL && !who && level) {
		qoo_setting_set(server, "people.level", qoo_level_name(level));
	} else if (of.does == DO_ASK_DESK) {
		struct qoo_output *output = qoo_output_by_name(server, of.screen);
		if (output && of.desktop < output->ndesktops && !output->desktop_owner[of.desktop]) {
			bool said;
			enum qoo_why from;
			level = undo ? level : qoo_level_switch(level_there(server, who, output, of.desktop,
				&said, &from), can);
			const char *why = qoo_share_desktop(by, output, of.desktop, who, level);
			if (why) refused(by, why);
		}
	} else if (of.does == DO_ASK_WINDOW && who) {
		struct qoo_toplevel *window = qoo_toplevel_by_id(server, of.window);
		if (window && window->mapped && !qoo_share_window(by->who, window, who->id, undo ? level :
				qoo_level_switch(qoo_level_of(who, window, NULL), can), false)) {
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
		if (app->pieces[i].does == DO_LEVEL && !app->pieces[i].off) {
			snprintf(app->lit, sizeof(app->lit), "%s", app->pieces[i].id);
			show(app);
			return anew(launcher);
		}
	}
	return true;
}

static void back_to_list(struct qoo_qooers *app) {
	if (app->mine) {
		app->picked = app->share ? app->share : app->picked;
		app->share = 0;
		app->page = false;
		app->scroll[PANE_PAGE] = app->table_scroll;
		snprintf(app->lit, sizeof(app->lit), "card-%u", app->picked);
		return;
	}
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
	if (app->tab == TAB_TABLE || app->mine) app->scroll[PANE_PAGE] = 0;
	app->picked = 0; // (the first that is found)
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
	if (!(app->mine || qoo_cursor_admin(by)) || p.does == DO_CLOSE) {
		qoo_launcher_close(by);
		return false;
	}
	if (app->typing) {
		name_done(app, true);
		if (by->launcher != launcher) {
			return false;
		}
	}
	/* A second admin can press the same switch before the next update.
	 * Change only a choice still offered in the state that was shown. */
	if (p.look == LOOK_SWITCH && !app->mine && p.does != DO_ADMIN) {
		if (!build(app)) {
			qoo_launcher_close(by);
			return false;
		}
		const struct piece *now = piece_named(app, p.id);
		if (!now || now->does != p.does || now->who != p.who || now->on != p.on) {
			follow_keys(app);
			qoo_qooers_render(launcher);
			return true;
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
		if (app->mine) {
			app->share = 0;
			app->copied[0] = '\0';
		}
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
	case DO_JOINING:
		if (qoo_joining_press(launcher, !strcmp(p.note, "off"), false)) {
			qoo_page_confirm(app, &p, "End sharing for everyone?", "End sharing");
		}
		break;
	case DO_ALONE: {
		struct qoo_device *device = qoo_device_by_id(server, p.window);
		if (device && device->plug && about && device->cursor == about) {
			struct qoo_cursor *alone = qoo_device_alone(device);
			app->who = alone->who->id; // (what they may do is next)
			app->scroll[PANE_PAGE] = 0;
		}
		break;
	}
	case DO_KEEP: {
		struct qoo_output *output = p.screen[0] ? qoo_output_by_name(server, p.screen) : NULL;
		if (about && can_limit(app, who) && (output || p.desktop < 0)) {
			qoo_grant_keep_only(about, output, p.desktop);
		}
		break;
	}
	case DO_FENCE:
		if (change && grant) {
			qoo_grant_next_fence(server, grant);
		}
		break;
	case DO_LET_IN:
	case DO_KEEP_OUT:
		if (change && !qoo_person_enter(who, p.does == DO_LET_IN ? QOO_ENTRY_IN : QOO_ENTRY_OUT)) {
			refused(by, "They are the only admin.");
		} else if (change) {
			if (keys && p.pane == PANE_LIST) { // (the question has become a name)
				snprintf(app->lit, sizeof(app->lit), "person-%u", p.who);
			}
			if (p.does == DO_LET_IN && !app->narrow) {
				app->who = who->id; // (what they may do is next)
				app->aside = ASIDE_NONE;
				app->scroll[PANE_PAGE] = 0;
			}
		}
		break;
	case DO_OUT:
		if (who && !qoo_out_do(by, who, (enum qoo_out)p.desktop) && who->entry == QOO_ENTRY_IN &&
				p.desktop == QOO_OUT_STAY) {
			refused(by, "They are the only admin.");
		}
		break;
	case DO_FORGET:
		if (change) {
			char label[64], question[72];
			snprintf(label, sizeof(label), "%s %s", qoo_person_named(who) ? "Remove" : "Forget", who->name);
			snprintf(question, sizeof(question), "%s?", label);
			qoo_text_copy(p.note, sizeof(p.note), who->name);
			qoo_page_confirm(app, &p, question, label);
		}
		break;
	case DO_CANCEL:
	case DO_CONFIRM: {
		struct piece of = app->asks;
		app->asks.does = DO_NOTHING;
		strcpy(app->lit, of.id);
		if (p.does == DO_CANCEL) {
			break;
		}
		if (of.does == DO_JOINING) {
			qoo_joining_press(launcher, true, true);
		} else if (of.does == DO_FORGET) {
			who = qoo_person_by_id(server, of.who);
			if (who && can_change(app, who) && !strcmp(who->name, of.note)) {
				qoo_person_forget(who);
			}
		} else if (app->mine && of.does == DO_GIVE_NOW) {
			of.does = DO_GIVE_CONFIRM;
			if (!qoo_mine_run(app, &of)) {
				return false;
			}
		}
		break;
	}
	case DO_GO: {
		struct qoo_output *output = qoo_place_by_name(server, p.screen);
		int desktop;
		bool theirs = output && output->home && qoo_goes_home(by) && p.desktop == 0 && who &&
			qoo_home_owner(output) == who && qoo_desktop_open_to(output, 0, by);
		if (theirs && !strcmp(p.id, "home")) { // (whether they are there or not)
			qoo_launcher_close(by);
			qoo_desktop_go(output, 0, by, false);
			return false;
		}
		if (who && output && elsewhere(app, who, &desktop) == output && desktop == p.desktop) {
			qoo_launcher_close(by);
			qoo_desktop_go(output, desktop, by, false);
			if (about && about->focus && about->focus->output == output &&
					about->focus->desktop == desktop) {
				qoo_plane_reveal(qoo_visit_typing(by), about->focus); // (on an infinite one they can be anywhere)
			}
			return false;
		}
		break;
	}
	case DO_RENAME:
		if (about || (who && qoo_person_named(who))) {
			app->typing = true;
			qoo_text_copy(app->text, sizeof(app->text), who->name);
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
		if (change && grant && grant->paused == p.on) {
			qoo_grant_set_paused(server, grant, !p.on);
		}
		break;
	case DO_ADMIN:
		if (change && !who->agent && !who->outside && who->admin == p.on && !qoo_person_admin(who, !p.on)) {
			refused(by, "They are the only admin.");
		}
		break;
	case DO_LEVEL:
		if (who && can_limit(app, who) && !qoo_can_never(who, (enum qoo_can)p.n, false)) {
			qoo_person_level(who, qoo_level_switch(usually(who), (enum qoo_can)p.n));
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
	case DO_ASK_LET:
	case DO_ASK_CHOICE:
	case DO_MORE:
		if (p.does != DO_MORE) {
			app->asks = p;
		}
		app->asks.on = p.does == DO_MORE; // (all of the switches, in place of the few choices)
		app->scroll[PANE_PICK] = 0;
		app->lit[0] = '\0';
		break;
	case DO_PICK:
		if (p.n < 0) { // (the switches stay, for the next one)
			snprintf(app->lit, sizeof(app->lit), "%s", app->asks.id);
		}
		say(app, &p);
		break;
	case DO_COLUMNS:
		app->first += p.desktop * app->columns;
		break;
	case DO_NEW_ENTRY:
		qoo_setting_set(server, "people.new", p.n ? "in" : "ask");
		break;
	case DO_NEW_PEOPLE:
		qoo_setting_set(server, "people.level", qoo_level_name(
			qoo_level_switch(qoo_level_chosen(server, false), (enum qoo_can)p.n)));
		break;
	case DO_NEW_AGENTS:
		qoo_agents_switch(server, (enum qoo_can)p.n);
		break;
	case DO_ADD:
		qoo_cursor_create(server, NULL, NULL, true);
		app->tab = TAB_PEOPLE;
		app->page = false;
		break;
	default:
		if (app->mine && !qoo_mine_run(app, &p)) {
			return false;
		}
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
			bool first = app->mine && !app->asks.does && !app->share ? p->on && p->does == DO_CARD :
				app->asks.does || app->tab != TAB_PEOPLE ? p->on && p->look != LOOK_TAB :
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
		if (app->mine && dy && was->pane == PANE_PAGE && p->pane != PANE_PAGE) {
			far += 2000; // (all that there is on the page comes before what is around it)
		}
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

/* The window that the keys are at is the one that is chosen. */
static void choose(struct qoo_qooers *app) {
	const struct piece *p = app->mine ? piece_named(app, app->lit) : NULL;
	app->picked = p && p->does == DO_CARD ? p->window : app->picked;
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
	int step = h > 60 ? h - 60 : h;
	/* Where only one name fits, page to the next one. Allow for the search
	 * field and group headings, whose heights differ from the names. */
	if ((pane == PANE_LIST || (app->tab == TAB_TABLE && pane == PANE_PAGE)) &&
			h < 2 * (pane == PANE_LIST ? name_height(app) : table_row_height(app)) + GAP) {
		for (int i = 0; i < app->n; i++) {
			const struct piece *p = &app->pieces[by > 0 ? i : app->n - 1 - i];
			if (p->pane != pane || p->look != LOOK_PERSON || p->box.height > h) continue;
			int to = p->box.y - before;
			if (by > 0 ? to + p->box.height > h : to < 0) {
				step = abs(to);
				break;
			}
		}
	}
	app->scroll[pane] += by * step;
	clamp(app);
	if (app->scroll[pane] == before) return;
	bool same = was && was->pane == pane;
	int x = same ? was->box.x : 0, y = same ? was->box.y - before : 0, least = 0;
	for (int i = 0; i < app->n; i++) {
		const struct piece *p = &app->pieces[i];
		int top = p->box.y - app->scroll[pane], end = top + p->box.height;
		if (p->pane != pane || !in_reach(app, p)) continue;
		if (p->does == DO_CARD) { // (they are large: half of one will do, it is brought into sight)
			if ((end < h ? end : h) - (top > 0 ? top : 0) < p->box.height / 2) continue;
		} else if (top < 0 || end > h) {
			continue;
		}
		if (!same && p->does != DO_PERSON && p->does != DO_CARD) continue;
		int distance = abs(top - y) + abs(p->box.x - x);
		if (!best || distance < least) {
			best = p;
			least = distance;
		}
	}
	snprintf(app->lit, sizeof(app->lit), "%s", best ? best->id : "");
}

/* One key. False if it has closed as a result. */
bool qoo_qooers_key(struct qoo_launcher *launcher, xkb_keysym_t sym, const char *text) {
	struct qoo_qooers *app = launcher->qooers;
	qoo_cursor_glass(launcher->cursor, &app->key_x, &app->key_y);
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
		}
		return !qoo_field_key(launcher, app->aside == ASIDE_MAKE ? "make-name" : "name",
			app->text, sizeof(app->text), sym, text) || anew(launcher);
	}
	app->keys = true;
	// Only a visible field can take the keys. A name editor or picker has them first.
	if (sym == XKB_KEY_Escape && app->aside == ASIDE_INVITE && !app->asks.does) {
		/* Leave the list and its search just as they were under Invite. */
		back_to_list(app);
		return anew(launcher);
	}
	if (app->searchable && !app->asks.does && piece_named(app, "find")) {
		bool field = !strcmp(app->lit, "find");
		if (field && (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter || sym == XKB_KEY_Down)) {
			for (int i = 0; i < app->n; i++) {
				struct piece *p = &app->pieces[i];
				if ((p->does != DO_PERSON && p->does != DO_CARD) || !in_reach(app, p)) continue;
				if (sym != XKB_KEY_Down) {
					struct piece to = *p;
					to.on = true; // (there, and not only chosen)
					return run(launcher, &to);
				}
				strcpy(app->lit, p->id);
				show(app);
				choose(app);
				return anew(launcher);
			}
			return true;
		}
		if (qoo_field_find(launcher, app->find, sizeof(app->find), field, sym, text)) {
			if (launcher->field.changed) {
				find_changed(app);
				return anew(launcher);
			}
			strcpy(app->lit, "find");
			follow_keys(app);
			qoo_qooers_render(launcher);
			return true;
		}
	}
	switch (sym) {
	case XKB_KEY_Escape:
		if (app->asks.does) {
			snprintf(app->lit, sizeof(app->lit), "%s", app->asks.id);
			app->asks.does = DO_NOTHING;
		} else if (app->page && (app->narrow || app->mine)) {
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
		if (!p && app->mine && app->picked && !app->share) { // (the one that is chosen)
			char id[48];
			snprintf(id, sizeof(id), "card-%u", app->picked);
			p = piece_named(app, id);
		}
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
		choose(app);
		return anew(launcher);
	default:
		return true;
	}
	show(app);
	choose(app);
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

/* Start a drag in the search box even before the first key was typed. */
bool qoo_qooers_find_at(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_qooers *app = launcher->qooers;
	const struct piece *p = piece_at(launcher, lx, ly);
	if (!p || p->does != DO_FIND || app->typing || app->aside) return false;
	strcpy(app->lit, "find");
	app->keys = true;
	qoo_cursor_glass(launcher->cursor, &app->key_x, &app->key_y);
	qoo_qooers_render(launcher);
	return qoo_field_point(launcher, lx, ly, false);
}

void qoo_qooers_click(struct qoo_launcher *launcher, double lx, double ly) {
	struct qoo_qooers *app = launcher->qooers;
	const struct piece *p = piece_at(launcher, lx, ly);
	uint32_t now = qoo_now_msec();
	/* (Where a window is shared, a second tap is never for what the first has put there: "Share
	 * with everyone" comes in the place of "Stop sharing".) */
	bool again = app->share && now - app->tapped < 500 && fabs(lx - app->tap_x) < 24 &&
		fabs(ly - app->tap_y) < 24 && p && strcmp(p->id, app->tap);
	app->keys = false;
	/* (What they were about to press has just made way for something else.) */
	if (again || (p && app->moved && now - app->moved < 500 && p->does != DO_PERSON &&
			p->does != DO_TAB && p->does != DO_BACK && p->does != DO_CLOSE)) {
		return;
	} else if (p) {
		snprintf(app->tap, sizeof(app->tap), "%s", p->id);
		app->tapped = now;
		app->tap_x = lx;
		app->tap_y = ly;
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
	if (app->keys && !strcmp(id, "find") && !strcmp(app->lit, id)) return;
	if (strcmp(id, app->lit) || app->keys) {
		snprintf(app->lit, sizeof(app->lit), "%s", id);
		app->keys = false;
		qoo_qooers_render(launcher);
	}
}

void qoo_qooers_scroll(struct qoo_launcher *launcher, int pixels) {
	struct qoo_qooers *app = launcher->qooers;
	double x, y;
	qoo_cursor_glass(launcher->cursor, &x, &y);
	double at = launcher->pressed ? launcher->cursor->press_x : x;
	const struct wlr_box *list = &app->view[PANE_LIST];
	enum pane pane = app->asks.does ? PANE_PICK : list->height && (!app->view[PANE_PAGE].height ||
		at - launcher->x < list->x + list->width) ? PANE_LIST : PANE_PAGE;
	int was = app->scroll[pane];
	app->scroll[pane] += pixels;
	clamp(app);
	if (app->scroll[pane] != was) {
		const struct piece *p = piece_at(launcher, x, y);
		snprintf(app->lit, sizeof(app->lit), "%s", p ? p->id : "");
		app->keys = false;
		anew(launcher);
	}
}

/* ---- coming and going -------------------------------------------------------------------------- */

/* Stands for where each of the things is that are there to be pressed (even if not just now). */
static uint64_t where_all(struct qoo_qooers *app) {
	uint64_t sum = mixed(0xcbf29ce484222325u, app->scroll, sizeof(app->scroll));
	sum = mixed(sum, app->view, sizeof(app->view));
	for (int i = 0; i < app->n; i++) {
		const struct piece *p = &app->pieces[i];
		if (p->does && (!app->asks.does || p->pane == PANE_PICK)) {
			sum = mixed(mixed(sum, p->id, sizeof(p->id)), &p->box, sizeof(p->box));
		}
	}
	return sum;
}

/* Things are not as they were when it was drawn. */
void qoo_qooers_follow(struct qoo_launcher *launcher) {
	struct qoo_qooers *app = launcher->qooers;
	uint64_t drawn = app->drawn, where = where_all(app);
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
		/* (Of a finger on its way there is nothing to see: so none of it counts just then.) */
		app->moved = app->share && where_all(app) != where ? qoo_now_msec() : app->moved;
		qoo_qooers_render(launcher);
	}
}

static int handle_timer(void *data) {
	struct qoo_qooers *app = data;
	wl_event_source_timer_update(app->timer, app->mine ? LIVE_MS : 1500);
	if (app->mine) {
		qoo_mine_live(app, true);
		if (++app->ticks % 6) {
			return 0;
		}
	}
	qoo_qooers_follow(app->launcher);
	return 0;
}

/* It is somewhere else in the scene: what lies over it goes along. */
void qoo_qooers_placed(struct qoo_launcher *launcher) {
	if (launcher->qooers->mine) {
		qoo_mine_live(launcher->qooers, false);
	}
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
	qoo_mine_free(app);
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

/* With what is on `tab` of it (NULL: the first one), and about that person or window. */
static void app_open(struct qoo_cursor *cursor, bool mine, const char *tab, uint32_t who,
		uint32_t window, uint32_t picked) {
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
	app->mine = mine;
	app->who = who;
	app->page = who != 0;
	app->share = window;
	if (picked) { // Keep the moved card in view, even after a long list of other windows.
		app->picked = picked;
		app->keys = true;
		snprintf(app->lit, sizeof(app->lit), "card-%u", picked);
	}
	app->tab = mine ? TAB_OPEN : TAB_PEOPLE;
	for (int t = 0; t < TABS && tab; t++) {
		if (!strcmp(tab, tab_ids[t]) && has_tab(app, t, qoo_cursor_admin(cursor))) {
			app->tab = t;
		}
	}
	app->timer = wl_event_loop_add_timer(cursor->server->loop, handle_timer, app);
	wl_event_source_timer_update(app->timer, mine ? LIVE_MS : 1500);
	anew(launcher);
}

/* What they have open; or who may use that window. */
void qoo_mine_open(struct qoo_cursor *cursor, const char *tab, uint32_t window) {
	if (!qoo_lent(cursor) && (!cursor->guest || cursor->own)) {
		app_open(cursor, true, tab, 0, window, 0);
	}
}

/* A move from Mine leaves them on their desktop, with the destination and Go to it in sight. */
void qoo_mine_moved(struct qoo_cursor *cursor, struct qoo_toplevel *window) {
	if (!qoo_lent(cursor) && qoo_may_find(cursor, window)) {
		app_open(cursor, true, window->opened_by == cursor->who->id ? NULL : "all", 0, 0, window->id);
	}
}

/* On that page, and about that person, if it says so. */
void qoo_qooers_open(struct qoo_cursor *cursor, const char *tab, uint32_t who) {
	if (qoo_lent(cursor)) {
		return;
	} else if (!qoo_cursor_admin(cursor)) {
		qoo_settings_open(cursor, "qooers"); // (who is here)
		return;
	}
	app_open(cursor, false, tab, who, 0, 0);
}

/* ---- for the control socket --------------------------------------------------------------------- */

void qoo_qooers_describe(struct qoo_launcher *launcher, FILE *out) {
	struct qoo_qooers *app = launcher->qooers;
	fprintf(out, "{\"cursor\":%u,\"kind\":\"%s\",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,"
		"\"title\":\"%s\",\"page\":\"%s\",\"person\":%u,\"window\":%u,\"alone\":%s,\"at\":",
		launcher->cursor->id, app->mine ? "mine" : "qooers",
		launcher->x, launcher->y, launcher->width, launcher->height, app->mine ? "Mine" : "Qooers",
		tab_ids[app->tab], app->who, app->share,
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
		if (p->look == LOOK_FIELD) qoo_field_describe(launcher, out, p->id);
		fputs(",\"label\":", out);
		qoo_json_string(out, p->label);
		fputs(",\"value\":", out);
		qoo_json_string(out, p->note);
		fprintf(out, ",\"x\":%d,\"y\":%d,\"width\":%d,\"height\":%d,\"visible\":%s,\"enabled\":%s,"
			"\"on\":%s,\"said\":%s,\"who\":%u,\"may\":\"%s\"}", launcher->x + view->x + p->box.x, launcher->y + y,
			p->box.width, p->box.height, visible ? "true" : "false", in_reach(app, p) ? "true" : "false",
			p->on ? "true" : "false", p->said ? "true" : "false", p->who, p->look == LOOK_PERSON ? p->screen : "");
	}
	fputs("]}", out);
}
