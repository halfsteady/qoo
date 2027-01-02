/* The rows of each menu, and checks made again when a row is used. */
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "sheet.h"
#include "sound.h"

#define WINDOWS_MOST 8 // single windows, in the menu of somebody

/* ---- what the rows say --------------------------------------------------- */

bool sheet_is_lent(struct qoo_cursor *cursor) {
	return qoo_lent(cursor) != NULL;
}

/* What a row of the window menu does, may this cursor do that? For one that is
 * lent the control socket's own rules decide, about the same thing put as a
 * command, so that the menu is no way round them. */
bool sheet_may_do(struct qoo_server *server, struct qoo_cursor *cursor,
		int action, uint32_t window, int b, const char *ref) {
	struct qoo_grant *grant = qoo_lent(cursor);
	if (action == ACT_WIN_LEVEL || action == ACT_WIN_UNSAY) {
		return !grant && qoo_cursor_admin(cursor);
	} else if (action == ACT_WIN_SHARE) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, window);
		return !grant && toplevel && (qoo_window_sharer(cursor->who, toplevel) ||
			(qoo_cursor_admin(cursor) && toplevel->output && toplevel->output->home &&
			toplevel == qoo_window_whole(toplevel) && !qoo_home_untold(cursor, toplevel)));
	} else if (action == ACT_WIN_NEAR) { // (it is only how they look at it)
		return qoo_own_near_can(cursor, qoo_toplevel_by_id(server, window));
	} else if (action == ACT_WIN_KILL) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, window);
		return toplevel && !qoo_responds(toplevel) && qoo_force_count(cursor, toplevel);
	} else if (!grant) {
		struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, window);
		struct qoo_output *to = action == ACT_WIN_SEND_SCREEN ? qoo_output_by_name(server, ref) :
			action == ACT_WIN_SEND_PLACE ? sheet_screen_of(server, ref) : toplevel ? toplevel->output : NULL;
		if (toplevel && !qoo_window_carry(cursor, toplevel, to)) {
			return false;
		}
		/* (Nor is anything put where they may not be themselves.) */
		return toplevel && qoo_may(cursor, toplevel, action == ACT_WIN_CLOSE ||
			action == ACT_WIN_FORCE || action == ACT_WIDGET ? QOO_CLOSE : QOO_MOVE) &&
			(action != ACT_WIN_STICKY || toplevel->sticky || !qoo_cursor_restricted(cursor)) &&
			(action != ACT_WIN_SEND_DESK || qoo_desktop_open_to(to, b, cursor)) &&
			(action != ACT_WIN_SEND_PLACE || (to && b >= 0 && b < to->ndesktops &&
			!to->desktop_owner[b] && qoo_desktop_open_to(to, b, cursor))) &&
			(action != ACT_WIN_SEND_SCREEN || !to ||
			qoo_desktop_open_to(to, qoo_output_front(to), cursor));
	}
	char line[120];
	switch (action) {
	case ACT_WIN_MAX:
	case ACT_WIN_TILE: snprintf(line, sizeof(line), "tile %u", window); break;
	case ACT_WIN_FULL: snprintf(line, sizeof(line), "fullscreen %u", window); break;
	case ACT_WIN_TOP: snprintf(line, sizeof(line), "pin %u top", window); break;
	case ACT_WIN_STICKY: snprintf(line, sizeof(line), "pin %u desktops", window); break;
	case ACT_WIN_MIN: snprintf(line, sizeof(line), "minimize %u", window); break;
	case ACT_WIDGET: // (what it does itself, and is asked to as whoever chose it)
	case ACT_WIN_CLOSE: snprintf(line, sizeof(line), "close %u", window); break;
	case ACT_WIN_SEND_DESK:
		snprintf(line, sizeof(line), "send %u desktop %d", window, b + 1);
		break;
	case ACT_WIN_SEND_SCREEN:
		snprintf(line, sizeof(line), "send %u screen %s", window, ref);
		break;
	default: return false;
	}
	const char *code;
	return qoo_grant_check(server, grant->id, line, &code) == NULL;
}

static void add_grant_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_grant *grant, struct qoo_cursor *lent, bool self) {
	struct sheet_row *row;
	if (!self) { // (or they could not undo it)
		row = sheet_add_item(sheet, "pause", "Paused", ACT_Q_PAUSE);
		row->a = lent->who->id;
		row->check = grant->paused;
		row->stay = true;
	}
	if (grant->own_cursor && !grant->guest &&
			wl_list_length(&server->outputs) > 1) {
		row = sheet_add_item(sheet, "screen", "Kept to", ACT_Q_SCREEN);
		row->a = lent->who->id;
		row->stay = true;
		if (lent->fence && lent->fence->home) {
			qoo_home_words(lent->fence, sheet->launcher->cursor, row->value, sizeof(row->value), true);
		} else {
			snprintf(row->value, sizeof(row->value), "%s",
				lent->fence ? lent->fence->wlr_output->name : "Any screen");
		}
	}
	if (self) {
		row = sheet_add_item(sheet, "end", "Leave", ACT_Q_END);
		row->a = lent->who->id;
		row->danger = true;
	}
}

/* That they are to go, and what comes of it. */
static void add_out_row(struct qoo_sheet *sheet, struct qoo_person *who, enum qoo_out how) {
	bool here = how == QOO_OUT_REMOVE || how == QOO_OUT_LAST;
	char note[160];
	struct sheet_row *row = sheet_add_item(sheet, here ? "remove" : "end", qoo_out_label(who, how), ACT_Q_OUT);
	row->a = who->id;
	row->b = (int)how;
	row->danger = true;
	row->disabled = how == QOO_OUT_LAST;
	qoo_out_note(sheet->launcher->cursor, who, how, note, sizeof(note));
	if (note[0]) {
		sheet_add_text(sheet, note);
	}
}

/* ---- who may do what ------------------------------------------------------ */

/* What there is to switch for somebody, with `level` as it is now. */
void sheet_offer(struct sheet_row *row, enum qoo_level level, bool window) {
	row->ncans = row->nchoices = qoo_cans_of(window, row->cans);
	row->level = level;
	row->on = 0;
	for (int cell = 0; cell < row->ncans; cell++) {
		snprintf(row->choice[cell], sizeof(row->choice[0]), "%s", qoo_cans[row->cans[cell]].word);
		row->on |= qoo_level_on_for(level, row->cans[cell]) ? 1u << cell : 0;
	}
}

/* A row that says what somebody may do, and lets that be said: `level` it is now,
 * `said` in so many words or because of something else. What was said can be taken
 * back; what they may do is then as it would be. */
static struct sheet_row *add_level(struct qoo_sheet *sheet, const char *id,
		const char *label, int action, enum qoo_level level, bool said) {
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, id, label, action, none);
	row->levels = LEVELS;
	sheet_offer(row, level, action == ACT_WIN_LEVEL);
	row->implied = !said;
	if (said) {
		snprintf(row->tail, sizeof(row->tail), "Reset");
		row->tail_action = action == ACT_WIN_LEVEL ? ACT_WIN_UNSAY : ACT_DESK_UNSAY;
		row->plain_tail = true;
	}
	return row;
}

void sheet_who_is(struct sheet_row *row, struct qoo_person *who) {
	row->a = who->id;
	row->swatch = true;
	row->agent = who->agent;
	memcpy(row->color, who->color, sizeof(row->color));
	for (int cell = 0; cell < row->ncans; cell++) {
		const char *why = qoo_can_never(who, row->cans[cell], row->action == ACT_WIN_LEVEL);
		if (why) {
			row->not |= 1u << cell;
			snprintf(row->never, sizeof(row->never), "%s", why);
		}
	}
}

/* What somebody may do unless something else was said. */
static struct sheet_row *add_usual(struct qoo_sheet *sheet, const char *id,
		const char *label, struct qoo_person *who) {
	static const char *const none[] = {NULL};
	struct sheet_row *row = sheet_add_choice(sheet, id, label, ACT_Q_LEVEL, none);
	enum qoo_level level = who->level & who->most;
	row->levels = LEVELS_OWN;
	sheet_offer(row, level, false);
	sheet_who_is(row, who);
	snprintf(row->hint, sizeof(row->hint), "%s · %s  ›",
		who->entry == QOO_ENTRY_OUT ? "If let in" : "Permissions", qoo_level_short(level));
	return row;
}

/* Is there anything to say about them: are they here, or known by name? */
static bool is_somebody(struct qoo_person *who) {
	return (who->stays && who->entry == QOO_ENTRY_IN) || qoo_person_cursor(who) || qoo_audience_of(who);
}

/* In words, why somebody may do with a window what they may. */
static const char *why_words(enum qoo_why why) {
	return why == QOO_WHY_OPENED ? "opened it" :
		why == QOO_WHY_WINDOW_ALL ? "as for everyone" : why == QOO_WHY_DESKTOP ||
		why == QOO_WHY_DESKTOP_ALL ? "as on this desktop" :
		why == QOO_WHY_SHARED ? "as it is shared" : why == QOO_WHY_PERSON ? "by default" : why == QOO_WHY_KEPT ? "for now" : "";
}

/* Everybody, and then one by one: what they may do with a window or, with none,
 * with what is on a desktop. (Of an admin there is nothing to say.) */
static void add_who_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_person *by, struct qoo_toplevel *toplevel, struct qoo_output *output,
		int desktop) {
	int action = toplevel ? ACT_WIN_LEVEL : ACT_DESK_LEVEL;
	const struct qoo_access *access = toplevel ? &toplevel->access :
		&output->desktop_access[desktop];
	struct qoo_person *owner = output && output->home ? qoo_home_owner(output) : NULL;
	bool home = output && output->home;
	sheet_add_header(sheet, toplevel ? "Who may do what with it" : home ? "Share this desktop" :
		"Who may do what on it");
	enum qoo_level usual = toplevel ? qoo_level_everyone(toplevel) : qoo_level_chosen(server, false);
	enum qoo_level all = toplevel ? qoo_window_said(by, toplevel, 0) : access->everyone;
	all = home && all == QOO_NOTHING ? QOO_UNSAID : all; // (which it is by itself)
	struct sheet_row *row = add_level(sheet, "who-everyone", "Everyone", action,
		access->everyone ? access->everyone : usual, all != QOO_UNSAID);
	row->window = toplevel ? toplevel->id : 0;
	if (home && access->everyone <= QOO_NOTHING) {
		snprintf(row->value, sizeof(row->value), "not shared");
	}
	struct qoo_person *who;
	/* (Nothing said for everyone: then it is what they all may, if that is the
	 * same for all.) */
	enum qoo_level first = QOO_UNSAID;
	wl_list_for_each(who, &server->people, link) {
		if (who == by || !is_somebody(who) || all || who->admin || home ||
				who->outside) { // (a guest has what was said of them, and no more)
			continue;
		}
		enum qoo_level level = toplevel ? qoo_level_of(who, toplevel, NULL) :
			qoo_level_on(who, output, desktop, NULL);
		if (!first) {
			sheet_offer(row, level, toplevel != NULL);
		} else if (level != first) {
			/* Each switch changes the default. Showing them all off would
			 * mean pressing See to turn it on could hide the window. */
			sheet_offer(row, usual, toplevel != NULL);
			snprintf(row->value, sizeof(row->value), "default · varies by person");
			break;
		}
		first = level;
	}
	bool admins = false;
	wl_list_for_each(who, &server->people, link) {
		if (who == by || !is_somebody(who) || (home && !who->admin &&
				(who == owner || who->agent || who->outside))) {
			continue; // (an agent is lent a cursor there, and a guest shown a desktop)
		} else if (who->admin) {
			admins = true;
			continue;
		}
		char id[48];
		enum qoo_why why;
		enum qoo_level said = toplevel ? qoo_window_said(by, toplevel, who->id) :
			qoo_access_said(access, who->id);
		enum qoo_level level = toplevel ? qoo_level_of(who, toplevel, &why) :
			qoo_level_on(who, output, desktop, &why);
		said = why == QOO_WHY_KEPT ? QOO_UNSAID : said; // (it does not count for now)
		snprintf(id, sizeof(id), "who-%u", who->id);
		row = add_level(sheet, id, who->name, action, level, said != QOO_UNSAID);
		sheet_who_is(row, who);
		row->window = toplevel ? toplevel->id : 0;
		snprintf(row->value, sizeof(row->value), "%s", said ? "" :
			home && level <= QOO_NOTHING ? "not shared" :
			!toplevel && why == QOO_WHY_DESKTOP_ALL ? "as for everyone" : why_words(why));
	}
	if (admins) {
		char line[200] = "Admins";
		if (owner && owner != by && !owner->admin) {
			snprintf(line, sizeof(line), "%.90s and admins", qoo_person_called(owner));
		}
		strcat(line, " may do everything, whatever it says here.");
		sheet_add_text(sheet, line);
	}
}

void sheet_color_of(struct sheet_row *row, uint32_t rgb) {
	row->swatch = rgb != 0;
	row->color[0] = ((rgb >> 16) & 0xff) / 255.0f;
	row->color[1] = ((rgb >> 8) & 0xff) / 255.0f;
	row->color[2] = (rgb & 0xff) / 255.0f;
}

/* The screen that is called that, if it is on; or the desktop of somebody's own. (What is
 * called that is only for finding it again. It is not to be read by anybody.) */
struct qoo_output *sheet_screen_of(struct qoo_server *server, const char *name) {
	struct qoo_output *output = qoo_place_by_name(server, name);
	return output && !wlr_box_empty(&output->box) ? output : NULL;
}

/* The one that a list or menu hangs from. Somebody with a screen of their own has
 * another before them when they have been moved to that. */
struct qoo_output *sheet_hangs_from(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = sheet_screen_of(server, sheet->output), *at = NULL;
	if (by && by->own) {
		qoo_cursor_desktop(by, &at);
		return at == output ? output : NULL;
	}
	return output;
}

/* Is that desktop the one that whoever asks has before them? (Somebody with a
 * screen of their own, or a program that is kept to a desktop, may be on another
 * than the main screen shows.) */
static bool before_them(struct qoo_cursor *by, struct qoo_output *output, int d) {
	struct qoo_output *at = NULL;
	return by && (by->own || qoo_cursor_view(by)) ? qoo_cursor_desktop(by, &at) == d && at == output :
		d == output->desktop && !(by && output->home); // (at a monitor: see visit.c)
}

/* The percentage belongs to one view. Check again at the press, in case
 * the bar has not yet caught up with a change of screen or desktop. */
bool sheet_zoom_here(const struct qoo_sheet *sheet, struct qoo_cursor *by) {
	if (!by || !by->own || by->server->locked || sheet->kind != SHEET_MENU ||
			sheet->menu != MENU_ZOOM || sheet->launcher->cursor != by) {
		return false;
	}
	struct qoo_output *output = sheet_screen_of(by->server, sheet->output);
	int d = sheet->desktop;
	return output && !output->going && output->serial == sheet->zoom_screen &&
		qoo_plane_on(output, d) && before_them(by, output, d) &&
		qoo_desktop_open_to(output, d, by);
}

static bool build_zoom(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	if (!sheet_zoom_here(sheet, by)) {
		return false;
	}
	struct sheet_row *in = sheet_add_item(sheet, "zoom-in", "Zoom in", ACT_ZOOM_IN);
	struct sheet_row *out = sheet_add_item(sheet, "zoom-out", "Zoom out", ACT_ZOOM_OUT);
	in->stay = out->stay = true;
	in->disabled = !qoo_own_can_step(by, 1);
	out->disabled = !qoo_own_can_step(by, -1);
	sheet_add_item(sheet, "zoom-reset", "100%", ACT_ZOOM_RESET);
	sheet_add_item(sheet, "zoom-all", "Show all", ACT_ZOOM_ALL);
	return true;
}

/* A snapshot. A new message does not slide a different action under a finger. */
static bool build_notices(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	uint64_t versions[QOO_RECENT];
	int count = qoo_notice_open(by, versions);
	snprintf(sheet->title, sizeof(sheet->title), "Notifications");
	if (!by->who->agent && !sheet_is_lent(by)) {
		struct sheet_row *quiet = sheet_add_item(sheet, "quiet", "Do not disturb", ACT_QUIET);
		quiet->check = by->who->quiet;
	}
	if (!count) {
		sheet_add_text(sheet, "No recent notifications");
		return true;
	}
	sheet->through = versions[0];
	sheet_add_item(sheet, "clear", "Clear all", ACT_CLEAR_NOTICES);
	for (int i = 0; i < count; i++) {
		char id[32];
		snprintf(id, sizeof(id), "notice-%d", i + 1);
		sheet_add_sep(sheet);
		struct sheet_row *row = sheet_add_item(sheet, id, "", ACT_NOTICE);
		row->notice = versions[i];
		qoo_notice_read(by, row->notice, &row->press);
		qoo_notice_time(by, row->notice, row->value, sizeof(row->value));
		row->disabled = row->press != NOTICE_CLICK && row->press != NOTICE_VISIT;
		row->fresh = qoo_notice_fresh(by, row->notice, sheet->news);
		row->cross = true;
		snprintf(row->tail, sizeof(row->tail), "×");
		row->tail_action = ACT_NOTICE_REMOVE;
	}
	return true;
}

/* The widgets on a desktop: they have no name in the bar, and one can be under a window. */
static void add_widget_rows(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by, struct qoo_output *output, int desktop) {
	bool any = false;
	struct qoo_toplevel *toplevel;
	wl_list_for_each_reverse(toplevel, &server->toplevels, link) {
		if (!toplevel->widget || qoo_widget_asks(toplevel) || !toplevel->mapped || toplevel->output != output ||
				(toplevel->desktop != desktop && !toplevel->sticky) || !qoo_sees(by, toplevel)) {
			continue;
		}
		if (!any) {
			sheet_add_header(sheet, "Widgets here");
		}
		any = true;
		char id[48];
		snprintf(id, sizeof(id), "widget-%u", toplevel->id);
		struct sheet_row *row = sheet_add_item(sheet, id, qoo_toplevel_title(toplevel), ACT_LIST_MENU);
		row->window = toplevel->id;
		row->disabled = !qoo_may_touch(by, toplevel);
	}
	if (qoo_widgets_there(server) && !sheet_is_lent(by) && by &&
			qoo_may_open_on(by->who, output, desktop)) {
		if (!any) {
			sheet_add_sep(sheet);
		}
		sheet_add_item(sheet, "widget-add", "Add a widget…", ACT_WIDGET_ADD);
	}
}

/* What can be done with a widget, besides what goes for any window: what it says itself. */
static void add_widget_items(struct qoo_sheet *sheet, struct qoo_toplevel *toplevel) {
	const char *menu = qoo_widget_menu(toplevel);
	char *copy = menu ? strdup(menu) : NULL, *rest = copy, *line;
	bool any = false;
	for (int most = 24; most > 0 && (line = strsep(&rest, "\n")); most--) { // (qoo's own have to fit)
		char *label = strchr(line, '=');
		if (!label || !label[1]) {
			continue;
		}
		*label++ = '\0';
		char id[48];
		snprintf(id, sizeof(id), "do-%s", line);
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_WIDGET);
		snprintf(row->ref, sizeof(row->ref), "%s", line);
		any = true;
	}
	free(copy);
	if (any) {
		sheet_add_sep(sheet);
	}
	sheet_add_item(sheet, "every-desktop", "On every desktop", ACT_WIN_STICKY)->check =
		toplevel->sticky;
	sheet_add_item(sheet, "on-top", "Above the windows", ACT_WIN_TOP)->check = toplevel->on_top;
	if (!toplevel->hands) {
		struct sheet_row *row = sheet_add_item(sheet, "do-window", "A window again", ACT_WIDGET);
		snprintf(row->ref, sizeof(row->ref), "window");
	}
}

/* Which of the built-in backgrounds a desktop of somebody's own has: -1, the one that all
 * have. */
int sheet_backdrop_of(struct qoo_output *home) {
	for (int i = 0; home->home_backdrop[0] && i < qoo_backdrop_count(); i++) {
		if (!strcmp(qoo_backdrop_id(i), home->home_backdrop)) {
			return i;
		}
	}
	return -1;
}

static bool build_desktop_menu(struct qoo_sheet *sheet,
		struct qoo_server *server, struct qoo_cursor *by) {
	struct qoo_output *output = sheet_screen_of(server, sheet->output);
	int d = sheet->desktop;
	if (!output || d < 0 || d >= output->ndesktops) {
		return false;
	}
	bool home = output->home && !output->desktop_owner[d];
	bool manage = home && qoo_home_owner(output) && qoo_home_manage(by, output);
	sheet->home_of = output->home && qoo_home_owner(output) ? qoo_home_owner(output)->id : 0;
	if (output->home) {
		char called[80], whose[128];
		qoo_desktop_words(output, d, by, called, sizeof(called), true);
		qoo_home_words(output, by, whose, sizeof(whose), true);
		bool same = !strcmp(called, whose);
		if (!same) {
			qoo_home_words(output, by, whose, sizeof(whose), false);
		}
		snprintf(sheet->title, sizeof(sheet->title), "%.40s%s%.80s", same ? "" : called, same ? "" :
			"  ·  ", whose);
	} else if (output->desktop_names[d][0]) {
		snprintf(sheet->title, sizeof(sheet->title), "%s  ·  desktop %d",
			output->desktop_names[d], d + 1);
	} else {
		snprintf(sheet->title, sizeof(sheet->title), "Desktop %d", d + 1);
	}
	bool own = by && by->own, admin = qoo_cursor_admin(by);
	bool there = before_them(by, output, d);
	/* (Whoever is there already and has nothing to say about it gets the way back.) */
	struct qoo_output *back = output->home && !manage && there && own ? qoo_home_of(by->who) : NULL;
	struct qoo_output *main = there && by && by->visits ? qoo_cursor_desks(by) : NULL;
	struct sheet_row *row = sheet_add_item(sheet, back || main ? "back" : "go", main ? "Back to the main screen" :
		back ? "Back to your own desktop" : there ? "You’re here" : "Go to this desktop", ACT_DESK_GO);
	row->disabled = there && !back && !main;
	if (home && !manage && qoo_home_owner(output)) {
		char line[120];
		snprintf(line, sizeof(line), "Shared with you  ·  %s",
			qoo_level_short(qoo_level_on(by->who, output, d, NULL)));
		sheet_add_text(sheet, line);
	} else if (home && manage && qoo_home_owner(output) == by->who && !qoo_home_shared(output)) {
		sheet_add_text(sheet, "Only you and admins can see what is here.");
	}
	if (output->home ? manage : admin) {
		if (!output->home || qoo_home_owner(output) == by->who) {
			sheet_add_item(sheet, "rename", "Rename…", ACT_DESK_RENAME); // (only they see what it is called)
		}
		row = sheet_add_item(sheet, "colour", "Colour", ACT_DESK_COLOR);
		row->stay = true;
		sheet_color_of(row, output->desktop_color[d]);
		snprintf(row->value, sizeof(row->value), "%s",
			output->desktop_color[d] ? "" : "none");
		row = sheet_add_item(sheet, "infinite", "Infinite: no edges, zoom in and out",
			ACT_DESK_INFINITE);
		row->check = output->planes[d].on;
		row->disabled = output->desktop_owner[d] != 0;
	}
	if (manage) {
		row = sheet_add_item(sheet, "background", "Background", ACT_DESK_BACKDROP);
		row->stay = true;
		int style = sheet_backdrop_of(output);
		snprintf(row->value, sizeof(row->value), "%s", style < 0 ? "as everywhere" :
			qoo_backdrop_label(style));
	}
	if (output->planes[d].on && there) {
		double zoom = own ? qoo_own_zoom(by) : output->planes[d].zoom;
		sheet_add_item(sheet, "fit", zoom == 1 ? "See all of it" : "Back to 100%",
			ACT_DESK_FIT);
	}
	if (admin && !output->home) {
		row = sheet_add_item(sheet, "add", "New desktop after this one", ACT_DESK_ADD);
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	if (!admin || home) {
		// (how the desktops are is for an admin to say, and one's own stays)
	} else if (output->desktop_owner[d]) {
		row = sheet_add_item(sheet, "remove", "Leave full screen", ACT_WIN_FULL);
		row->a = output->desktop_owner[d];
	} else {
		row = sheet_add_item(sheet, "remove", "Remove this desktop", ACT_DESK_REMOVE);
		row->danger = true;
		row->disabled = !qoo_desktop_removable(output, d);
	}
	/* (One made for a full-screen window: what goes for that window.) */
	struct qoo_toplevel *owner =
		qoo_toplevel_by_id(server, output->desktop_owner[d]);
	if (manage || (admin && !home && (owner || !output->desktop_owner[d]))) {
		add_who_rows(sheet, server, by->who, owner, output, d);
	}
	add_widget_rows(sheet, server, by, output, d);
	sheet_add_sep(sheet);
	if (admin && (!output->home || qoo_home_owner(output))) {
		sheet_add_item(sheet, "share", "Lend a cursor to an agent…", ACT_OPEN_AGENTS);
	}
	if (!output->home) {
		sheet_add_item(sheet, "settings", admin ? "Desktop settings…" : "Who is here…", ACT_OPEN_SETTINGS);
	}
	for (int i = 0; i < sheet->nrows; i++) {
		row = &sheet->rows[i];
		snprintf(row->ref, sizeof(row->ref), "%s", sheet->output);
		row->b = row->action == ACT_OPEN_SETTINGS ? PAGE_DESKTOPS : d;
		if (row->action == ACT_WIN_FULL) {
			row->window = row->a;
		} else if (!strcmp(row->id, "back")) {
			snprintf(row->ref, sizeof(row->ref), "%s", (main ? main : back)->wlr_output->name);
			row->b = main ? qoo_output_front(main) : 0;
		}
	}
	return true;
}

/* How many windows are there, for the end of its row. */
static void windows_there(struct sheet_row *row, struct qoo_cursor *by, struct qoo_output *output,
		int desktop) {
	int n = qoo_desktop_count(by, output, desktop, row->value, sizeof(row->value));
	enum qoo_level level = output->home && by && by->who != qoo_home_owner(output) ?
		qoo_level_on(by->who, output, desktop, NULL) : QOO_ALL;
	if (!qoo_has(level, QOO_MOVE) && !qoo_has(level, QOO_USE) && !qoo_has(level, QOO_CLOSE) &&
			!qoo_has(level, QOO_OPEN)) {
		snprintf(row->value + n, sizeof(row->value) - (size_t)n, "  ·  %s",
			qoo_has(level, QOO_SEE) ? "look only" : "a grey box");
	}
}

/* A row for each desktop of a screen, or of somebody's own. Returns which row of all is of
 * the one that they have before them, if one of these is, and else `here`. */
static int add_places(struct qoo_sheet *sheet, struct qoo_cursor *by, struct qoo_output *output,
		int here) {
	for (int d = 0; d < output->ndesktops; d++) {
		if (!qoo_desktop_open_to(output, d, by)) {
			continue;
		}
		char id[48], label[160];
		snprintf(id, sizeof(id), !output->home ? "desktop-%d" : qoo_home_owner(output) == by->who ?
			"home-%d" : "visit-%d", d + 1);
		if (output->home && !output->desktop_owner[d] && qoo_home_owner(output) == by->who) {
			qoo_desktop_label(output, d, label, sizeof(label));
		} else {
			qoo_desktop_words(output, d, by, label, sizeof(label), true);
		}
		here = before_them(by, output, d) ? sheet->nrows : here;
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_DESK_GO);
		row->b = d;
		snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		sheet_color_of(row, output->desktop_color[d]);
		windows_there(row, by, output, d);
	}
	return here;
}

static void add_sound(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	int level;
	bool muted;
	if (by && qoo_sound_may(by) && qoo_sound_now(&level, &muted)) {
		sheet_add_item(sheet, "sound", "Sound…", ACT_SOUND);
	}
}

/* A screen of their own may have neither a Print key nor a keyboard. */
static void add_screenshot(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	if (by && by->own && !sheet_is_lent(by)) {
		sheet_add_item(sheet, "screenshot", "Take a screenshot…", ACT_SCREENSHOT);
	}
}

/* Which layout they type with, if there is another. */
static void add_layout_row(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_device *kb = by ? qoo_layout_keyboard(by) : NULL;
	if (kb && kb->layouts.n > 1) {
		struct sheet_row *row = sheet_add_item(sheet, "layout", "Keyboard", ACT_LAYOUT_NEXT);
		qoo_layout_called(&kb->layouts.all[kb->layout], row->value, sizeof(row->value));
		row->stay = true;
	}
}

/* How much of a window's title there is to say under the name of its app, which is not said
 * twice: nothing of one that is only that, and not " - Mousepad" at the end of another. */
static size_t title_under(const char *title, const char *app) {
	static const char *const between[] = {" - ", " — ", " – "};
	size_t all = strlen(title), name = strlen(app);
	if (!strcasecmp(title, app)) {
		return 0;
	}
	for (size_t i = 0; i < sizeof(between) / sizeof(between[0]); i++) {
		size_t rest = name + strlen(between[i]);
		if (all > rest && !strcasecmp(title + all - name, app) &&
				!strncmp(title + all - rest, between[i], rest - name)) {
			return all - rest;
		}
	}
	return all;
}

/* What the bar has no room for (panel.c): the desktops of a screen, */
static bool build_desktop_list(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = by && by->own ? qoo_cursor_desks(by) : sheet_hangs_from(sheet, server, by);
	if (!output || strcmp(output->wlr_output->name, sheet->output)) {
		return false;
	}
	int here = -1;
	struct sheet_row *row;
	struct qoo_output *own = by && by->own ? qoo_home_of(by->who) : NULL, *at = NULL;
	if (own) { // (theirs is the first, as in the bar)
		here = add_places(sheet, by, own, here);
	}
	if (by && by->own) {
		qoo_cursor_desktop(by, &at);
	}
	bool theirs = at && at->home && at != own;
	here = theirs ? add_places(sheet, by, at, here) : here;
	if (by && qoo_homes_for(by, NULL, 0) > theirs) {
		sheet_add_item(sheet, "homes", "Desktops of others…", ACT_LIST_HOMES);
	}
	if (sheet->nrows) {
		sheet_add_sep(sheet);
	}
	here = add_places(sheet, by, output, here);
	if (here >= 0 && !sheet_is_lent(by)) {
		sheet_add_sep(sheet);
		struct qoo_output *on = sheet_screen_of(server, sheet->rows[here].ref);
		row = sheet_add_item(sheet, "this", own && on == own ? "Settings and sharing…" : on && on->home &&
			!qoo_home_manage(by, on) ? "About this desktop…" : qoo_cursor_admin(by) ?
			"More for this desktop…" : "This desktop and people…", ACT_LIST_DESKTOP);
		row->b = sheet->rows[here].b;
		snprintf(row->ref, sizeof(row->ref), "%s", sheet->rows[here].ref);
		// A home's settings are for sharing it. The people are reached separately.
		if (on && on->home) {
			sheet_add_item(sheet, "people", qoo_cursor_admin(by) ? "All qooers…" : "Who is here…", ACT_OPEN_QOOERS);
		}
	}
	sheet_add_item(sheet, "notices", "Notifications…", ACT_NOTICES);
	sheet_add_item(sheet, "running", "Running…", ACT_RUNNING);
	add_sound(sheet, by);
	add_layout_row(sheet, by);
	add_screenshot(sheet, by);
	if (qoo_cursor_admin(by) && !sheet_is_lent(by)) {
		row = sheet_add_item(sheet, "add", "New desktop", ACT_DESK_ADD);
		row->b = output->ndesktops - 1;
		row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	}
	for (int i = 0; i < sheet->nrows; i++) {
		if (!sheet->rows[i].ref[0]) {
			snprintf(sheet->rows[i].ref, sizeof(sheet->rows[i].ref), "%s", sheet->output);
		}
	}
	sheet->here = here;
	return sheet->nrows > 0;
}

/* those that are somebody else's own and that they may go to, */
static bool build_home_list(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_output *homes[SHEET_MAX_ROWS - 8];
	int most = (int)(sizeof(homes) / sizeof(homes[0])), n = qoo_homes_for(by, homes, most);
	sheet->here = -1;
	if (!n) {
		return false;
	}
	snprintf(sheet->title, sizeof(sheet->title), "Desktops of others");
	if (n >= 10 || sheet->find[0]) {
		struct sheet_row *field = sheet_add_field(sheet, "find", "", sheet->find, "Find people", ACT_NONE);
		if (sheet->find[0]) {
			strcpy(field->tail, "Clear");
			field->tail_action = ACT_CLEAR_FIND;
			field->plain_tail = true;
		}
	}
	for (int i = 0; i < n && i < most; i++) {
		if (!qoo_name_matches(sheet->find, qoo_home_owner_name(homes[i]))) continue;
		struct qoo_person *owner = qoo_home_owner(homes[i]);
		char id[48];
		snprintf(id, sizeof(id), owner ? "home-of-%u" : "home-left-%u", owner ? owner->id :
			homes[i]->serial);
		if (before_them(by, homes[i], qoo_cursor_desktop(by, NULL))) {
			sheet->here = sheet->nrows;
		}
		struct sheet_row *row = sheet_add_item(sheet, id, qoo_home_owner_name(homes[i]), ACT_DESK_GO);
		snprintf(row->ref, sizeof(row->ref), "%s", homes[i]->wlr_output->name);
		windows_there(row, by, homes[i], 0);
		if (owner) {
			row->swatch = true;
			memcpy(row->color, owner->color, sizeof(row->color));
		}
	}
	if (n > most) {
		sheet_add_text(sheet, "There are more. The page of somebody in Qooers has a way to theirs.");
	} else if (sheet->find[0] && sheet->nrows == 1) {
		sheet_add_text(sheet, "No desktops match that name.");
	} else if (!qoo_cursor_admin(by)) {
		sheet_add_text(sheet, "These are shared with you.");
	}
	return true;
}

/* and the windows on the one that they have before them. */
static bool build_window_list(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_toplevel *windows[QOO_LISTED_MAX];
	/* (Of the bar it hangs from, wherever their pointer has gone since.) */
	struct qoo_output *output = sheet_hangs_from(sheet, by->server, by);
	int n = output ? qoo_panel_list(by, output, windows, QOO_LISTED_MAX) : 0;
	sheet->here = -1;
	for (int i = 0; i < n; i++) {
		const char *app_id = windows[i]->xdg_toplevel->app_id, *title = windows[i]->xdg_toplevel->title;
		const char *app = qoo_app_name_in_apps(by->server, app_id);
		char id[48];
		snprintf(id, sizeof(id), "window-%u", windows[i]->id);
		sheet->here = by->focus == windows[i] ? sheet->nrows : sheet->here;
		struct sheet_row *row = sheet_add_item(sheet, id, app ? app : qoo_toplevel_title(windows[i]),
			ACT_LIST_WINDOW);
		if (app && title) {
			g_autofree char *under = g_strndup(title, title_under(title, app));
			qoo_text_copy(row->title, sizeof(row->title), under);
		}
		row->window = windows[i]->id;
		row->disabled = !qoo_may_touch(by, windows[i]);
		snprintf(row->app, sizeof(row->app), "%s", app_id && app_id[0] ? app_id : "?");
		snprintf(row->value, sizeof(row->value), "%s", row->disabled ? "View only" :
			windows[i]->minimized ? "Minimized" : by->focus == windows[i] ? "Active" : "");
		if (row->disabled) {
			continue;
		}
		snprintf(row->tail, sizeof(row->tail), "Actions");
		row->tail_action = ACT_LIST_MENU;
		row->plain_tail = true;
	}
	return n > 0;
}

static void terms_renumber(struct qoo_terms *terms, struct qoo_output *output,
		int index, int by) {
	if (terms->desktop >= index && !strcmp(terms->screen, output->wlr_output->name)) {
		terms->desktop = by < 0 && terms->desktop == index ? -2 : terms->desktop + by;
	}
}

/* A desktop of this screen has come, or gone: menus that are open go on being
 * about the one they were opened for. */
void qoo_sheet_renumber(struct qoo_output *output, int index, int by) {
	qoo_notices_renumber(output, index, by);
	struct qoo_cursor *cursor;
	for (int i = 0; i < output->server->ninstalls; i++) {
		terms_renumber(&output->server->installs[i].terms, output, index, by);
	}
	wl_list_for_each(cursor, &output->server->cursors, link) {
		struct qoo_sheet *sheet = cursor->launcher ? cursor->launcher->sheet : NULL;
		if (!sheet) {
			continue;
		}
		terms_renumber(&sheet->terms, output, index, by);
		const char *screen = output->wlr_output->name;
		if (!strcmp(sheet->output, screen) && sheet->desktop >= index) {
			if (sheet->kind == SHEET_MENU && sheet->menu == MENU_ZOOM) {
				sheet->desktop = -1; // the bar will close it on the next redraw
			} else {
				sheet->desktop = by < 0 && sheet->desktop == index ? -1 :
					sheet->desktop + by;
			}
		}
		for (int i = 0; i < sheet->nrows; i++) {
			struct sheet_row *row = &sheet->rows[i];
			struct qoo_toplevel *window = row->action == ACT_WIN_SEND_DESK ?
				qoo_toplevel_by_id(output->server, row->a) : NULL;
			bool here = window ? window->output == output : !strcmp(row->ref, screen) &&
				((row->action >= ACT_DESK_GO && row->action <= ACT_DESK_LEVEL) ||
				row->action == ACT_LIST_DESKTOP || row->action == ACT_WIDGET_ADD ||
				row->action == ACT_Q_DESK || row->action == ACT_Q_ONLY ||
				row->action == ACT_WIN_SEND_PLACE);
			if (!here || row->b < index) {
				continue;
			} else if (by < 0 && row->b == index) {
				row->action = ACT_NONE;
				row->disabled = true;
			} else {
				row->b += by;
			}
			if (sheet->menu == MENU_DESKTOPS && row->action == ACT_DESK_GO) {
				/* (By which it is known when the list is made again.) */
				char *number = strrchr(row->id, '-');
				if (number) {
					snprintf(number + 1, sizeof(row->id) - (size_t)(number + 1 - row->id), "%d", row->b + 1);
				}
			} else if (sheet->menu == MENU_DESKTOPS && row->action == ACT_NONE) {
				row->id[0] = '\0';
			}
		}
	}
}

/* Same destinations in Mine and in the ordinary window menu. */
static bool destination(struct qoo_cursor *by, struct qoo_toplevel *window,
		struct qoo_output *desks, int d) {
	return sheet_may_do(by->server, by, ACT_WIN_SEND_PLACE, window->id, d, desks->wlr_output->name);
}

bool qoo_window_can_move_out(struct qoo_cursor *by, struct qoo_toplevel *window) {
	if (!by->own || !window->output || !window->output->home || window->sticky ||
			window->fullscreen) return false;
	struct qoo_output *desks = qoo_cursor_desks(by);
	for (int d = 0; desks && d < desks->ndesktops; d++) {
		if (destination(by, window, desks, d)) return true;
	}
	return false;
}

/* What others will have of it on a desktop for all, before it goes there; or have, once it
 * has gone. */
const char *qoo_window_exposure(struct qoo_toplevel *window, bool gone) {
	static const char *const words[4][2] = {
#define BOTH(words) {words, words " Some people have settings of their own."}
		BOTH("People there can’t see this window until you share it."),
		BOTH("People there see a grey box until you share this window."),
		BOTH("People there may see or use this window as soon as you move it."),
		BOTH("People there may see or use this window now."),
#undef BOTH
	};
	enum qoo_level as = qoo_window_goes_as(window);
	return words[qoo_has(as, QOO_SEE) ? 2 + gone : qoo_has(as, QOO_BOX)][qoo_window_mixed(window)];
}

static void add_destinations(struct qoo_sheet *sheet, struct qoo_cursor *by,
		struct qoo_toplevel *window, struct qoo_output *desks) {
	bool said = false;
	for (int d = 0; desks && d < desks->ndesktops; d++) {
		if (!destination(by, window, desks, d)) continue;
		char id[48], label[96];
		qoo_desktop_words(desks, d, by, label, sizeof(label), true);
		snprintf(id, sizeof(id), "out-%d", d + 1);
		if (!said && sheet->moving) {
			sheet_add_header(sheet, "Move to a shared desktop");
			sheet_add_text(sheet, qoo_window_exposure(window, false));
			said = true;
		}
		struct sheet_row *row = sheet_add_item(sheet, id, label, ACT_WIN_SEND_PLACE);
		row->a = row->window = window->id;
		row->b = d;
		snprintf(row->ref, sizeof(row->ref), "%s", desks->wlr_output->name);
		if (sheet->moving && !qoo_may_open_on(by->who, desks, d)) {
			snprintf(row->value, sizeof(row->value), "Limited control");
		}
	}
}

/* With no sheet, stop at the first destination. Offer Move only when
 * they can actually put the window somewhere else. */
static bool window_places(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by, struct qoo_toplevel *toplevel) {
	struct sheet_row *row;
	int before = sheet ? sheet->nrows : 0;
	struct qoo_output *output = toplevel->output;
	if (output && !toplevel->sticky && !toplevel->fullscreen) {
		for (int d = 0; d < output->ndesktops; d++) {
			if (d == toplevel->desktop || output->desktop_owner[d] ||
					!sheet_may_do(server, by, ACT_WIN_SEND_DESK, toplevel->id, d, "")) {
				continue;
			}
			if (!sheet) return true;
			char id[48], label[96];
			qoo_desktop_words(output, d, by, label, sizeof(label), true);
			snprintf(id, sizeof(id), "send-%d", d + 1);
			row = sheet_add_item(sheet, id, label, ACT_WIN_SEND_DESK);
			row->b = d;
		}
		/* (To a desktop of their own, and from there to the ones in the bar.) */
		struct qoo_output *own = by && by->own ? qoo_home_of(by->who) : NULL, *other,
			*desks = by && by->own && output->home ? qoo_cursor_desks(by) : NULL;
		if (own && own != output && sheet_may_do(server, by, ACT_WIN_SEND_PLACE, toplevel->id, 0,
				own->wlr_output->name)) {
			if (!sheet) return true;
			char label[96];
			qoo_desktop_words(own, 0, by, label, sizeof(label), true);
			row = sheet_add_item(sheet, "send-home", label, ACT_WIN_SEND_PLACE);
			snprintf(row->ref, sizeof(row->ref), "%s", own->wlr_output->name);
		}
		if (sheet) {
			add_destinations(sheet, by, toplevel, desks);
		} else if (desks && qoo_window_can_move_out(by, toplevel)) {
			return true;
		}
		wl_list_for_each(other, &server->outputs, link) {
			if (other == output || other == desks || !sheet_may_do(server, by, ACT_WIN_SEND_SCREEN,
					toplevel->id, 0, other->wlr_output->name)) {
				continue;
			}
			if (!sheet) return true;
			char id[48], label[96];
			snprintf(id, sizeof(id), "screen-%s", other->wlr_output->name);
			snprintf(label, sizeof(label), "Screen %s", other->wlr_output->name);
			row = sheet_add_item(sheet, id, label, ACT_WIN_SEND_SCREEN);
			snprintf(row->ref, sizeof(row->ref), "%s", other->wlr_output->name);
		}
	}
	return sheet && sheet->nrows > before;
}

static void add_window_actions(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by, struct qoo_toplevel *toplevel) {
	struct sheet_row *row;
	/* (On an infinite desktop there is no side of a screen to be put against, and
	 * nothing to maximize to. What it is all the same can be undone.) */
	struct qoo_output *at = NULL;
	int on = by && toplevel->sticky ? qoo_cursor_desktop(by, &at) : 0;
	bool plane = qoo_toplevel_on_plane(toplevel) || (!toplevel->fullscreen && at &&
		qoo_plane_on(at, on)); // (one on every desktop is on that too)
	if (by && by->own && (qoo_own_near(by) == toplevel->id ||
			qoo_own_near_can(by, toplevel))) {
		bool back = qoo_own_near(by) == toplevel->id;
		sheet_add_item(sheet, "near", back ? "Restore previous view" : "Fit to my screen",
			ACT_WIN_NEAR)->b = back; // (what it does is what it says)
		sheet_add_sep(sheet);
	}
	/* A window switch alone cannot invite somebody onto a personal desktop.
	 * Mine offers both the move and the desktop, then the people who can visit. */
	bool share = by && sheet_may_do(server, by, ACT_WIN_SHARE, toplevel->id, 0, "");
	bool permissions = !sheet_is_lent(by) && qoo_cursor_admin(by) &&
		!(share && toplevel->output && toplevel->output->home);
	if (share && !permissions) {
		sheet_add_item(sheet, "share", "Share this window…", ACT_WIN_SHARE);
	}
	if (window_places(NULL, server, by, toplevel)) {
		sheet_add_item(sheet, "move", "Move to…", ACT_PLACES);
	}
	if (by && by->own) { // (the rest is no matter of their own screen)
		sheet_add_header(sheet, "For everyone who sees it");
	}
	if (toplevel->widget) {
		add_widget_items(sheet, toplevel);
	}
	if (!toplevel->widget && !toplevel->fullscreen && (!plane || toplevel->tile == QOO_TILE_MAXIMIZED)) {
		sheet_add_item(sheet, "maximize", toplevel->tile == QOO_TILE_MAXIMIZED ?
			"Restore" : "Maximize", ACT_WIN_MAX);
	}
	if (!toplevel->widget) {
		sheet_add_item(sheet, "fullscreen", toplevel->fullscreen ? "Leave full screen" :
			qoo_toplevel_full_apart(toplevel) ? "Full screen, on a separate desktop" :
			"Full screen", ACT_WIN_FULL);
	}
	if (!toplevel->widget && !toplevel->fullscreen && !plane) {
		row = sheet_add_row(sheet, ROW_SNAP, "snap", "");
		row->action = ACT_WIN_TILE;
		row->b = -1;
		row->thirds = qoo_toplevel_thirds(toplevel);
		for (int i = 0; i < sheet_snaps(row); i++) {
			if (sheet_snap(row, i) == toplevel->tile) {
				row->b = i;
			}
		}
	}
	if (!toplevel->widget && (!plane || toplevel->on_top)) {
		sheet_add_sep(sheet);
		row = sheet_add_item(sheet, "on-top", "Keep on top", ACT_WIN_TOP);
		row->check = toplevel->on_top;
	}
	if (toplevel->sticky && !toplevel->widget) {
		row = sheet_add_item(sheet, "every-desktop", "On every desktop", ACT_WIN_STICKY);
		row->check = true;
		row->disabled = toplevel->fullscreen;
	}
	if (permissions) {
		sheet_add_sep(sheet);
		add_who_rows(sheet, server, by->who, toplevel, NULL, 0);
	}
	sheet_add_sep(sheet);
	if (!toplevel->widget) {
		sheet_add_item(sheet, "minimize", "Minimize", ACT_WIN_MIN);
		row = qoo_responds(toplevel) || sheet_is_lent(by) ?
			sheet_add_item(sheet, "close", "Close", ACT_WIN_CLOSE) :
			sheet_add_item(sheet, "force-quit", "Force quit…", ACT_WIN_FORCE);
	} else {
		row = sheet_add_item(sheet, "remove", "Remove", ACT_WIDGET);
		snprintf(row->ref, sizeof(row->ref), "remove");
	}
	row->danger = true;
}

static bool build_window_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_toplevel *toplevel = qoo_toplevel_by_id(server, sheet->window);
	if (!toplevel || !toplevel->mapped) {
		return false;
	}
	snprintf(sheet->title, sizeof(sheet->title), "%s", qoo_toplevel_title(toplevel));
	if (sheet->moving) {
		if (!qoo_window_can_move_out(by, toplevel)) return false;
		add_destinations(sheet, by, toplevel, qoo_cursor_desks(by));
		if (sheet_may_do(server, by, ACT_WIN_SHARE, toplevel->id, 0, "")) {
			sheet_add_sep(sheet);
			struct sheet_row *back = sheet_add_item(sheet, "back", "‹  Back to sharing", ACT_WIN_SHARE);
			back->window = toplevel->id;
		}
		return true;
	}
	struct sheet_row *row;
	if (sheet->places) {
		/* Let the title take them back. All four usual destinations then
		 * fit under the warning even on a phone held sideways. */
		row = sheet_add_item(sheet, "back", "", ACT_PLACES);
		snprintf(row->label, sizeof(row->label), "‹  Back  ·  %s", sheet->title);
		if (toplevel->output && toplevel->output->home) sheet_add_text(sheet, qoo_window_exposure(toplevel, false));
		if (!window_places(sheet, server, by, toplevel)) return false;
	} else {
		add_window_actions(sheet, server, by, toplevel);
	}
	for (int i = 0; i < sheet->nrows; i++) {
		row = &sheet->rows[i];
		if (row->action == ACT_WIN_LEVEL || row->action == ACT_PLACES) continue;
		row->a = row->window = toplevel->id;
		if (row->action != ACT_NONE &&
				!sheet_may_do(server, by, row->action, row->a, row->b, row->ref)) {
			row->disabled = true;
		}
	}
	return true;
}

/* What there is to say about somebody in a word or two: where they are, what
 * they are here for. */
void sheet_about_words(struct qoo_person *who, struct qoo_cursor *by, const char *more,
		bool brief, char *text, size_t size) {
	struct qoo_cursor *cursor = qoo_person_cursor(who);
	struct qoo_grant *grant = cursor ?
		qoo_grant_for_cursor(who->server, cursor->id) : NULL;
	struct qoo_output *at = NULL;
	int on = cursor ? qoo_cursor_desktop(cursor, &at) : 0;
	char where[96] = "";
	if (at && at->home && qoo_home_owner(at) == who) {
		snprintf(where, sizeof(where), "At home");
	} else if (at) {
		qoo_desktop_words(at, on, by, where, sizeof(where), true);
	}
	const char *screen = at && !at->home && wl_list_length(&who->server->outputs) > 1 ?
		at->wlr_output->name : NULL;
	char does[160] = "";
	if (grant && who->agent) {
		qoo_grant_doing_words(grant, by, does, sizeof(does));
	}
	const char *how = grant && grant->paused ? "paused" :
		!cursor && qoo_audience_of(who) ? "Look only" :
		who->owner ? (brief ? "owner" : "owner of this machine") :
		qoo_person_head(who) ? "the admin screen" :
		who->admin ? (brief ? "admin" : "admin: can change permissions") :
		does[0] ? does : who->agent ? grant && grant->view ? "looks only" : "" :
		!qoo_audience_of(who) && cursor && !qoo_cursor_has_devices(cursor) ?
		"no mouse or keyboard" : "";
	const char *from = grant && who->agent ? strstr(grant->label, " @ ") : NULL;
	/* (The end of it may be cut off: what tells the least is there.) */
	snprintf(text, size, "%s%s%s%s%s%s%s%s%s%s", who->entry == QOO_ENTRY_OUT ?
		"Is not let in" : !cursor && !qoo_audience_of(who) ? "Not here now" : where, screen ? " of " : "", screen ? screen : "",
		where[0] && how[0] ? "  ·  " : "", how,
		who->nkeeps && !who->admin ? "  ·  kept there" : "", more,
		from ? "  ·  from " : "", from ? from + 3 : "",
		!who->admin && cursor && cursor->own ? "  ·  own screen" : "");
}

static bool build_qooer_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_person *who = qoo_person_by_id(server, sheet->qooer);
	if (!who || (!who->stays && !is_somebody(who))) {
		return false;
	}
	struct qoo_cursor *about = qoo_person_cursor(who);
	struct qoo_grant *grant = about ? qoo_grant_for_cursor(server, about->id) : NULL;
	bool admin = qoo_cursor_admin(by), self = about == by;
	snprintf(sheet->title, sizeof(sheet->title), "%s%s", qoo_person_called(who), self ? "  ·  you" :
		who->agent ? "  ·  agent" : who->outside ? "  ·  a guest" : "");
	struct sheet_row *row;
	if (sheet->forget[0]) {
		if (!admin || strcmp(sheet->forget, who->name) || about || qoo_audience_of(who) ||
				!who->stays || who->owner || qoo_homes_stuck(server)) {
			return false;
		}
		char label[64];
		snprintf(label, sizeof(label), "%s %s", qoo_person_named(who) ? "Remove" : "Forget", who->name);
		snprintf(sheet->title, sizeof(sheet->title), "%s?", label);
		sheet_add_item(sheet, "cancel", "Cancel", ACT_NONE);
		row = sheet_add_item(sheet, "confirm", label, ACT_Q_FORGET_CONFIRM);
		row->a = who->id;
		row->danger = true;
		return true;
	}
	if (admin && grant && (grant->clip_reads || grant->clip_writes)) {
		char summary[112];
		snprintf(summary, sizeof(summary), "Text taken from its clipboard: %u×, put there: %u×",
			grant->clip_reads, grant->clip_writes);
		sheet_add_text(sheet, summary);
	}
	if (about && (admin || self)) {
		row = sheet_add_item(sheet, "rename", "Rename…", ACT_Q_RENAME);
		row->a = who->id;
		row = sheet_add_item(sheet, "colour", "Change colour", ACT_Q_COLOR);
		row->a = who->id;
		row->stay = true;
		row->swatch = true;
		memcpy(row->color, who->color, sizeof(row->color));
	}
	if (qoo_person_named(who) && (admin || self)) {
		sheet_add_text(sheet, "A named account. Only the owner can come in as this one.");
	} else if (who->account[0] && (admin || self)) {
		sheet_add_text(sheet, who->login);
	}
	/* Where they are, and where they may go. */
	int screens = wl_list_length(&server->outputs);
	struct qoo_output *at = NULL;
	int on = about ? qoo_cursor_desktop(about, &at) : 0;
	char name[96], line[160], id[48];
	if (at && !before_them(by, at, on) && !who->outside &&
			qoo_desktop_open_to(at, on, by)) {
		qoo_desktop_words(at, on, by, name, sizeof(name), false);
		snprintf(line, sizeof(line), "Go to %s, where %s", name,
			who->agent ? "it is" : "they are");
		row = sheet_add_item(sheet, "go", line, ACT_DESK_GO);
		row->b = on;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
	}
	struct qoo_output *own = qoo_home_of(who);
	if (own && qoo_goes_home(by) && own != at && !before_them(by, own, 0) && qoo_desktop_open_to(own, 0, by)) {
		row = sheet_add_item(sheet, "home", self ? "Go to your own desktop" : "Go to their own desktop", ACT_DESK_GO);
		snprintf(row->ref, sizeof(row->ref), "%s", own->wlr_output->name);
	}
	bool head = qoo_person_head(who);
	if (admin && !self && head) {
		sheet_add_text(sheet, who->owner ? "This machine is theirs. They are always an admin, and "
			"only they can join the main screen." : "The main screen of this machine. Only whoever "
			"it belongs to can join it, and what is done there is an admin's doing.");
	} else if (admin && !self && who->account[0] && !qoo_person_named(who) &&
			who->entry != QOO_ENTRY_IN) {
		row = sheet_add_item(sheet, "enter", "Let in", ACT_Q_ENTER);
		row->a = who->id;
		row->stay = true;
	}
	if (admin && !self && !head) {
		sheet_add_header(sheet, who->agent ? "What it may do" : who->entry == QOO_ENTRY_IN ?
			"What they may do" : "What they may do once they are let in");
		if (!who->agent && !who->outside && who->entry == QOO_ENTRY_IN) {
			row = sheet_add_item(sheet, "admin", "Admin: may do everything",
				ACT_Q_ADMIN);
			row->a = who->id;
			row->stay = true;
			row->check = who->admin;
		}
		if (!who->admin) {
			row = add_usual(sheet, "level", "By default", who);
			row->swatch = row->agent = false;
		}
	}
	/* (An admin may be anywhere, and do everything there: that is all there is to it.) */
	bool limits = admin && !self && !who->admin;
	if (limits && at && at->home && who->nkeeps) {
		row = sheet_add_item(sheet, "all", "Remove the limit to one desktop", ACT_Q_ONLY);
		row->a = who->id;
		row->b = -1;
		row->stay = true;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
	} else if (limits && at && !at->home && !who->outside) {
		qoo_desktop_words(at, on, by, name, sizeof(name), false);
		snprintf(line, sizeof(line), "Keep %s to %s", who->agent ? "it" : "them", name);
		row = sheet_add_item(sheet, "only", line, ACT_Q_ONLY);
		row->a = who->id;
		row->b = on;
		row->stay = true;
		snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		int kept = 0;
		for (int i = 0; i < who->nkeeps; i++) {
			kept += __builtin_popcount(who->keep[i].on);
		}
		if (kept == 1) { // (which is so already, and is not to be done again)
			snprintf(row->label, sizeof(row->label), "Kept to %s%s%s for now", name,
				screens > 1 ? " of " : "", screens > 1 ? at->wlr_output->name : "");
			row->disabled = true;
		}
		if (who->nkeeps) {
			row = sheet_add_item(sheet, "all", "Remove this limit", ACT_Q_ONLY);
			row->a = who->id;
			row->b = -1;
			row->stay = true;
			snprintf(row->ref, sizeof(row->ref), "%s", at->wlr_output->name);
		}
	}
	/* (The screen they are at first; the others after it.) */
	struct qoo_output *first = at && !at->home ? at : by && by->own ? qoo_cursor_desks(by) : by ?
		qoo_cursor_output(by) : NULL, *output;
	for (int s = -1; limits && !who->outside && s < screens; s++) {
		int nth = 0;
		struct qoo_output *one;
		output = s < 0 ? first : NULL;
		wl_list_for_each_reverse(one, &server->outputs, link) {
			output = nth++ == s && one != first && !wlr_box_empty(&one->box) ? one : output;
		}
		if (!output) {
			continue;
		}
		snprintf(line, sizeof(line), "On each desktop%s%s", screens > 1 ? " of " : "",
			screens > 1 ? output->wlr_output->name : "");
		sheet_add_header(sheet, line);
		for (int d = 0; d < output->ndesktops; d++) {
			if (output->desktop_owner[d]) {
				continue; // (that goes with the one its window came from)
			}
			enum qoo_why why;
			enum qoo_level level = qoo_level_on(who, output, d, &why);
			bool said = why != QOO_WHY_KEPT &&
				qoo_access_said(&output->desktop_access[d], who->id) != QOO_UNSAID;
			qoo_desktop_words(output, d, by, name, sizeof(name), true);
			if (output == first) {
				snprintf(id, sizeof(id), "desk-%d", d + 1);
			} else {
				snprintf(id, sizeof(id), "desk-%.32s-%d", output->wlr_output->name, d + 1);
			}
			row = add_level(sheet, id, name, ACT_Q_DESK, level, said);
			sheet_who_is(row, who);
			row->agent = false;
			row->b = d;
			sheet_color_of(row, output->desktop_color[d]);
			bool here = output == at && d == on;
			snprintf(row->value, sizeof(row->value), "%s%s%s", here ?
				who->agent ? "it is here" : "they are here" : "",
				here && !said ? "  ·  " : "",
				said ? "" :
				why == QOO_WHY_DESKTOP_ALL ? "as for everyone" : why_words(why));
			snprintf(row->ref, sizeof(row->ref), "%s", output->wlr_output->name);
		}
	}
	/* The windows that are not as everything around them is, and why. */
	struct qoo_toplevel *toplevel;
	int n = 0;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		bool said = (by ? qoo_window_said(by->who, toplevel, who->id) :
			qoo_access_said(&toplevel->access, who->id)) != QOO_UNSAID;
		if (!limits || !toplevel->mapped || n > WINDOWS_MOST ||
				(!said && toplevel->opened_by != who->id) || qoo_home_untold(by, toplevel)) {
			continue;
		} else if (n++ == 0) {
			sheet_add_header(sheet, "Single windows");
		} else if (n > WINDOWS_MOST) {
			sheet_add_text(sheet, "There are more. What is said of a window is in its own menu.");
			continue;
		}
		enum qoo_why why;
		enum qoo_level level = qoo_level_of(who, toplevel, &why);
		snprintf(id, sizeof(id), "win-%u", toplevel->id);
		row = add_level(sheet, id, qoo_toplevel_title(toplevel), ACT_WIN_LEVEL, level, said);
		sheet_who_is(row, who);
		row->swatch = row->agent = false;
		row->window = toplevel->id;
		snprintf(row->value, sizeof(row->value), "%s", said ? "" : why_words(why));
	}
	sheet_add_sep(sheet);
	enum qoo_out how = by ? qoo_out_how(by, who) : QOO_OUT_NO;
	if (grant && admin) {
		add_grant_rows(sheet, server, grant, about, self);
	}
	if (how != QOO_OUT_NO) {
		add_out_row(sheet, who, how);
	}
	if (admin && !about && who->stays && !who->owner && !qoo_audience_of(who)) {
		row = sheet_add_item(sheet, "forget", qoo_person_named(who) ? "Remove this account" : "Forget them",
			ACT_Q_FORGET);
		row->a = who->id;
		row->danger = true;
		row->disabled = qoo_homes_stuck(server);
		if (row->disabled) {
			sheet_add_text(sheet, QOO_HOMES_STUCK);
		}
	}
	sheet_add_sep(sheet);
	row = sheet_add_item(sheet, "settings", admin ? "All qooers…" : "Who is here…",
		ACT_OPEN_QOOERS);
	row->a = who->id;
	return true;
}

static bool build_panel_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_output *output = qoo_output_by_name(server, sheet->output);
	if (!output) {
		return false;
	}
	sheet->title[0] = '\0';
	struct sheet_row *row = sheet_add_item(sheet, "apps", "Apps…", ACT_LAUNCHER);
	row->disabled = !qoo_may_open(by);
	sheet_add_item(sheet, "mine", "Mine…", ACT_OPEN_MINE);
	sheet_add_item(sheet, "running", "Running…", ACT_RUNNING);
	sheet_add_item(sheet, "notices", "Notifications…", ACT_NOTICES);
	add_sound(sheet, by);
	add_layout_row(sheet, by);
	add_screenshot(sheet, by);
	if (!qoo_cursor_admin(by)) {
		sheet_add_item(sheet, "settings", "Who is here…", ACT_OPEN_QOOERS);
		return true;
	}
	row = sheet_add_item(sheet, "add", "New desktop", ACT_DESK_ADD);
	snprintf(row->ref, sizeof(row->ref), "%s", sheet->output);
	row->b = output->ndesktops - 1;
	row->disabled = output->ndesktops >= QOO_MAX_DESKTOPS;
	sheet_add_sep(sheet);
	row = sheet_add_item(sheet, "settings", "Settings…", ACT_OPEN_SETTINGS);
	row->b = PAGE_GENERAL;
	if (qoo_lock_available(server)) {
		sheet_add_item(sheet, "lock", "Lock screen", ACT_LOCK);
	}
	return true;
}

int sheet_open_windows(struct qoo_server *server) {
	int count = 0;
	struct qoo_toplevel *toplevel;
	wl_list_for_each(toplevel, &server->toplevels, link) {
		count += toplevel->mapped && !(toplevel->widget && (toplevel->hands || toplevel->comes_back));
	}
	return count;
}

static bool build_quit_menu(struct qoo_sheet *sheet, struct qoo_server *server) {
	int windows = sheet_open_windows(server);
	char line[160];
	bool off = qoo_power_can(server, QOO_POWER_OFF), again = qoo_power_can(server, QOO_REBOOT);
	snprintf(sheet->title, sizeof(sheet->title), "%s", off ? "Quit or shut down?" : "Quit qoo?");
	if (windows) {
		const char *mode = qoo_setting_get(server, "reopen");
		bool reopen = server->can_restart && server->reopen && (!mode || strcmp(mode, "off"));
		snprintf(line, sizeof(line), windows == 1 ? "One window will close for everyone." :
			"%d windows will close for everyone.", windows);
		sheet_add_text(sheet, line);
		sheet_add_text(sheet, reopen ? "Apps can ask you to save first. You can reopen them afterwards." :
			"Apps can ask you to save first.");
		int terminals = qoo_exit_terminals(server);
		if (terminals) {
			snprintf(line, sizeof(line), terminals == 1 ?
				"One terminal is open. What runs in it will be stopped." :
				"%d terminals are open. What runs in them will be stopped.", terminals);
			sheet_add_text(sheet, line);
		}
	}
	if (server->can_restart) {
		sheet_add_text(sheet, "Restart qoo brings the screen back automatically.");
		sheet_add_item(sheet, "restart", "Restart qoo", ACT_RESTART)->danger = true;
	}
	struct sheet_row *row = sheet_add_item(sheet, "quit", off || again ? "Quit qoo" : "Quit",
		ACT_QUIT);
	row->danger = true;
	if (off || again) {
		sheet_add_sep(sheet);
	}
	if (off) {
		row = sheet_add_item(sheet, "shut-down", "Shut down the computer", ACT_POWER);
		row->b = QOO_POWER_OFF;
		row->danger = true;
	}
	if (again) {
		row = sheet_add_item(sheet, "reboot", "Restart the computer", ACT_POWER);
		row->b = QOO_REBOOT;
		row->danger = true;
	}
	if (off || again) {
		sheet_add_sep(sheet);
	}
	sheet_add_item(sheet, "stay", "Stay", ACT_NONE);
	return true;
}

static bool build_force_menu(struct qoo_sheet *sheet, struct qoo_server *server,
		struct qoo_cursor *by) {
	struct qoo_toplevel *window = qoo_toplevel_by_id(server, sheet->window);
	if (!window || !window->mapped || qoo_responds(window)) {
		return false;
	}
	const char *id = window->xdg_toplevel->app_id;
	const char *app = id ? qoo_app_name_for_id(server, id) : NULL;
	char name[64], line[240];
	qoo_text_copy(name, sizeof(name), app ? app : qoo_toplevel_title(window));
	snprintf(sheet->title, sizeof(sheet->title), "%s is not responding", name);
	int count = qoo_force_count(by, window);
	if (count) {
		if (count > 1) {
			char all[24] = "both";
			if (count > 2) snprintf(all, sizeof(all), "all %d", count);
			snprintf(line, sizeof(line), "Force quit closes %s windows of %s. "
				"What was not saved is lost.", all, name);
		}
		sheet_add_text(sheet, count > 1 ? line : "If you force it to quit, what was not saved is lost.");
		struct sheet_row *row = sheet_add_item(sheet, "force-quit", "Force quit", ACT_WIN_KILL);
		row->danger = true;
		row->a = row->window = window->id;
	} else {
		sheet_add_text(sheet, "It cannot be forced to quit from here. It may come back by itself.");
	}
	sheet_add_item(sheet, "wait", "Wait", ACT_NONE);
	return true;
}

/* A monitor is before everybody. What others had open is said there if whoever sits at it
 * may see everything anyhow. */
static bool may_be_told(struct qoo_cursor *cursor) {
	struct qoo_person *who;
	wl_list_for_each(who, &cursor->server->people, link) {
		if (who->seat && !who->admin && !cursor->own) {
			return false;
		}
	}
	return true;
}

/* Where it was has a new name or number, or has become infinite, while they look at it.
 * The rows stay in the order that they have, and what has been opened goes with what was
 * on the same desktop. */
static void back_follow(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	struct qoo_back *now = calloc(SHEET_MAX_ROWS / 2, sizeof(*now));
	int count = now ? qoo_reopen_list(cursor, now, SHEET_MAX_ROWS / 2) : 0;
	for (int from = 0, to; from < sheet->nback; from = to) {
		const struct qoo_back *there = NULL;
		int at = sheet->back[from].at;
		for (to = from; to < sheet->nback && sheet->back[to].at == at; to++) {
			struct qoo_back *b = &sheet->back[to];
			for (int i = 0; i < count; i++) {
				if (now[i].offer == b->offer && !strcmp(now[i].id, b->id)) {
					*b = now[i];
					there = b;
					break;
				}
			}
			b->done = there != b;
		}
		for (int i = from; i < to; i++) {
			struct qoo_back *b = &sheet->back[i];
			if (!there) {
				b->at = -2 - from; // (all opened: its number may be another's by now)
			} else if (b->done) {
				b->at = there->at;
				b->plane = there->plane;
				memcpy(b->desktop, there->desktop, sizeof(b->desktop));
			}
		}
	}
	free(now);
}

/* What was open before a restart: the first thing they see after it (qoo_reopen_ask), or
 * from Apps. What has been opened since stays where it is, and says so. */
static bool build_back(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	int mine = 0, all = 0, hidden = 0;
	bool told = may_be_told(cursor);
	if (!sheet->back) {
		sheet->back = calloc(SHEET_MAX_ROWS / 2, sizeof(*sheet->back));
		sheet->nback = sheet->back ? qoo_reopen_list(cursor, sheet->back,
			SHEET_MAX_ROWS / 2) : 0;
	} else {
		back_follow(sheet, cursor);
	}
	for (int i = 0; i < sheet->nback; i++) {
		struct qoo_back *b = &sheet->back[i];
		if (b->home) {
			struct qoo_output *out = qoo_home_host(cursor->server, b->home);
			if (!out || !qoo_home_owner(out) || !qoo_desktop_open_to(out, 0, cursor) ||
					!qoo_may_open_on(cursor->who, out, 0)) return false;
			/* No live offer left in this group to refresh the invitation list. */
			if (b->at < 0) qoo_home_words(out, cursor, b->desktop, sizeof(b->desktop), false);
		}
		all += !b->done;
		mine += !b->done && b->mine;
	}
	if (!all) {
		return false;
	}
	const char *name = cursor->who->name;
	bool named = !cursor->who->seat || name[strspn(name, "0123456789")] != '\0';
	snprintf(sheet->title, sizeof(sheet->title), !sheet->returned ? "Reopen apps" :
		named ? "Welcome back, %s" : "Welcome back", name);
	bool one_owner = false;
	for (int i = 0, desk = -1; i < sheet->nback; i++) {
		struct qoo_back *b = &sheet->back[i];
		char id[48];
		if (!b->mine && !told) {
			hidden += !b->done;
			continue;
		}
		if (b->at != desk) {
			desk = b->at;
			sheet_add_sep(sheet);
			/* Only compare the rows this person can see. */
			one_owner = b->owner != 0;
			for (int j = i + 1; j < sheet->nback && sheet->back[j].at == desk; j++) {
				const struct qoo_back *other = &sheet->back[j];
				if ((other->mine || told) && other->owner != b->owner) one_owner = false;
			}
			struct sheet_row *heading = sheet_add_row(sheet, ROW_HEADER, "", b->desktop);
			heading->back = i + 1;
			heading->one_owner = one_owner;
		}
		snprintf(id, sizeof(id), "window-%d", i + 1);
		struct sheet_row *row = sheet_add_item(sheet, id, b->name, ACT_BACK_ONE);
		if (b->windows > 1) {
			qoo_text_copy(row->label, sizeof(row->label) - 16, b->name);
			size_t used = strlen(row->label);
			snprintf(row->label + used, sizeof(row->label) - used, ", %d windows", b->windows);
		}
		row->back = i + 1;
		row->one_owner = one_owner;
		row->disabled = b->done;
		snprintf(row->value, sizeof(row->value), "%s%s", b->done ? "Opened" : b->whose,
			!b->done && b->minimized ? " · minimized" : "");
		memcpy(row->color, b->color, sizeof(row->color));
	}
	sheet_add_sep(sheet);
	if (hidden) {
		char line[80];
		snprintf(line, sizeof(line), "And %d that others had open", hidden);
		sheet_add_text(sheet, line);
	}
	/* (The same buttons for as long as it is open: none is to move under a hand.) */
	char own[24], every[24];
	const char *words[4] = {"Not now"};
	int n = 1, theirs = 0;
	for (int i = 0; i < sheet->nback; i++) {
		theirs += sheet->back[i].mine;
	}
	bool both = theirs && theirs < sheet->nback;
	if (both) {
		snprintf(own, sizeof(own), "Only mine (%d)", mine);
		words[n++] = own;
	}
	snprintf(every, sizeof(every), both ? "Open everything (%d)" : sheet->nback == 1 ?
		"Open it" : "Open all (%d)", all);
	words[n++] = every;
	struct sheet_row *row = sheet_add_choice(sheet, "answer", "", ACT_BACK, words);
	row->foot = true;
	row->stay = false;
	row->not = both && !mine ? 1u << 1 : 0;
	return true;
}

/* Build the parent first, even while looking at the list. This keeps the
 * same eligibility, defaults and unavailable choices as the wider sheet. */
void sheet_permission_list(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	struct qoo_person *who = qoo_person_by_id(by->server, sheet->permissions);
	struct sheet_row model = {0};
	for (int i = 0; i < sheet->nrows; i++) {
		struct sheet_row *r = &sheet->rows[i];
		if (r->action == ACT_Q_LEVEL && r->a == sheet->permissions &&
				!strcmp(r->id, sheet->permission_row)) {
			model = *r;
			break;
		}
	}
	sheet->nrows = 0;
	sheet_add_item(sheet, "permission-back", "‹  Back", ACT_PERMISSION_BACK);
	if (!who || !qoo_cursor_admin(by) || by->who == who || who->admin ||
			model.levels != LEVELS_OWN || model.disabled) {
		sheet_add_text(sheet, "These permissions are no longer available.");
		return;
	}
	char heading[128];
	snprintf(heading, sizeof(heading), who->entry == QOO_ENTRY_OUT ?
		"If %s is let in" : "Permissions for %s", who->name);
	sheet_add_header(sheet, heading);
	for (int i = 0; i < model.ncans; i++) {
		char id[48];
		const struct qoo_can_words *can = &qoo_cans[model.cans[i]];
		snprintf(id, sizeof(id), "permission-%s", can->name);
		struct sheet_row *r = sheet_add_item(sheet, id, can->label, ACT_PERMISSION);
		r->a = who->id;
		r->b = (int)model.cans[i];
		r->check = (model.on >> i) & 1;
		r->stay = true;
		r->disabled = model.not & (1u << i);
		snprintf(r->value, sizeof(r->value), "%s", r->disabled ? model.never : can->says);
	}
	sheet_add_text(sheet, "Window and desktop rules can change this.");
}

bool sheet_build_menu(struct qoo_sheet *sheet, struct qoo_cursor *cursor) {
	struct qoo_server *server = cursor->server;
	if (sheet->menu == MENU_NOTICES) {
		return build_notices(sheet, cursor);
	} else if (sheet->menu == MENU_ZOOM) {
		return build_zoom(sheet, cursor);
	} else if (sheet->menu == MENU_DESKTOP) {
		return build_desktop_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_WINDOW) {
		return build_window_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_QOOER) {
		return build_qooer_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_QUIT) {
		return build_quit_menu(sheet, server);
	} else if (sheet->menu == MENU_FORCE) {
		return build_force_menu(sheet, server, cursor);
	} else if (sheet->menu == MENU_BACK) {
		return build_back(sheet, cursor);
	} else if (sheet->menu == MENU_DESKTOPS) {
		return build_desktop_list(sheet, server, cursor);
	} else if (sheet->menu == MENU_HOMES) {
		return build_home_list(sheet, cursor);
	} else if (sheet->menu == MENU_WINDOWS) {
		return build_window_list(sheet, cursor);
	} else if (sheet->menu == MENU_RUNNING) {
		return sheet_build_running(sheet, cursor);
	} else if (sheet->menu == MENU_SOUND) {
		return sheet_build_sound(sheet, cursor);
	} else if (sheet->menu == MENU_SITE) {
		return sheet_build_site(sheet, cursor);
	} else {
		return build_panel_menu(sheet, server, cursor);
	}
}
