/*
 * What is running here, for whoever asks: the windows on every desktop, the widgets, the
 * agents and the people and where they are, what goes on without a window, and in one line
 * how the machine is doing.
 *
 * The list in the bar (sheet.c) and "qooctl running" are the same list. Nothing in it has
 * a rule of its own: a window is in it for who would find it by searching in Apps, what is
 * said about somebody is what is said in Qooers, and what has no window is there for admins
 * and for who started it. An agent finds what it could find elsewhere, and itself.
 *
 * What it takes to look (reading /proc) is done only when somebody asks, and not again
 * within a second of that, however many people have it open.
 */
#include <dirent.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "sheet.h"

/* ---- the machine ---------------------------------------------------------- */

struct machine {
	double cpu; // how much of it is in use, from 0 to 1; less than 0: not known yet
	double used, total; // of its memory, in bytes
	int battery;        // in percent, or -1
	bool charging, network;
};

/* (The tests have a machine of their own in a folder.) */
static bool read_line(const char *path, char *line, size_t size) {
	const char *root = getenv("QOO_MACHINE_ROOT");
	char whole[512];
	snprintf(whole, sizeof(whole), "%s%s", root ? root : "", path);
	FILE *f = fopen(whole, "re");
	line[0] = '\0';
	if (!f) return false;
	bool any = fgets(line, (int)size, f) != NULL;
	fclose(f);
	line[strcspn(line, "\n")] = '\0';
	return any;
}

/* Goes through what there is in a folder of /sys. */
static DIR *open_sys(const char *path) {
	const char *root = getenv("QOO_MACHINE_ROOT");
	char whole[512];
	snprintf(whole, sizeof(whole), "%s%s", root ? root : "", path);
	return opendir(whole);
}

/* The battery that the machine runs on: how full it is in percent, or -1 if there is none.
 * (A mouse has one too, and says so.) */
int qoo_battery(bool *charging) {
	int level = -1;
	*charging = false;
	DIR *dir = open_sys("/sys/class/power_supply");
	for (struct dirent *entry; dir && level < 0 && (entry = readdir(dir));) {
		char path[400], line[64];
		if (entry->d_name[0] == '.') continue;
		snprintf(path, sizeof(path), "/sys/class/power_supply/%s/type", entry->d_name);
		if (!read_line(path, line, sizeof(line)) || strcmp(line, "Battery")) continue;
		snprintf(path, sizeof(path), "/sys/class/power_supply/%s/scope", entry->d_name);
		if (read_line(path, line, sizeof(line)) && !strcmp(line, "Device")) continue;
		snprintf(path, sizeof(path), "/sys/class/power_supply/%s/capacity", entry->d_name);
		if (!read_line(path, line, sizeof(line))) continue;
		level = atoi(line);
		level = level < 0 ? 0 : level > 100 ? 100 : level;
		snprintf(path, sizeof(path), "/sys/class/power_supply/%s/status", entry->d_name);
		read_line(path, line, sizeof(line));
		*charging = !strcmp(line, "Charging") || !strcmp(line, "Full");
	}
	if (dir) closedir(dir);
	return level;
}

/* The light behind the machine's own screen: how bright it is, and how bright it can be.
 * False: it has none that can be told to (a desktop computer, or a virtual one). Where
 * several say that they are it, the one that the machine's own firmware has knows best. */
bool qoo_backlight(char *name, size_t size, int *now, int *most) {
	static const char *const best[] = {"raw", "platform", "firmware"};
	int found = -1;
	DIR *dir = open_sys("/sys/class/backlight");
	for (struct dirent *entry; dir && (entry = readdir(dir));) {
		char path[400], line[64];
		int kind = 0, is, can;
		if (entry->d_name[0] == '.') continue;
		snprintf(path, sizeof(path), "/sys/class/backlight/%s/type", entry->d_name);
		read_line(path, line, sizeof(line));
		for (int i = 1; i < 3; i++) kind = strcmp(line, best[i]) ? kind : i;
		snprintf(path, sizeof(path), "/sys/class/backlight/%s/max_brightness", entry->d_name);
		can = read_line(path, line, sizeof(line)) ? atoi(line) : 0;
		snprintf(path, sizeof(path), "/sys/class/backlight/%s/brightness", entry->d_name);
		is = read_line(path, line, sizeof(line)) ? atoi(line) : -1;
		if (can > 0 && is >= 0 && kind > found) {
			found = kind;
			snprintf(name, size, "%s", entry->d_name);
			*now = is > can ? can : is;
			*most = can;
		}
	}
	if (dir) closedir(dir);
	return found >= 0;
}

/* Is there a network that it is connected to? (Not a bridge or a tunnel: what goes through
 * those goes through a real one too. In a container the real one is called eth0.) */
static bool network_on(void) {
	bool on = false;
	const char *root = getenv("QOO_MACHINE_ROOT");
	DIR *dir = open_sys("/sys/class/net");
	for (struct dirent *entry; dir && !on && (entry = readdir(dir));) {
		char path[512], line[16];
		if (entry->d_name[0] == '.' || !strcmp(entry->d_name, "lo")) continue;
		snprintf(path, sizeof(path), "%s/sys/class/net/%s/device", root ? root : "", entry->d_name);
		if (access(path, F_OK) && strncmp(entry->d_name, "eth", 3)) continue;
		snprintf(path, sizeof(path), "/sys/class/net/%s/carrier", entry->d_name);
		on = read_line(path, line, sizeof(line)) && !strcmp(line, "1");
	}
	if (dir) closedir(dir);
	return on;
}

static void read_memory(struct machine *m) {
	const char *root = getenv("QOO_MACHINE_ROOT");
	char path[512], line[160];
	snprintf(path, sizeof(path), "%s/proc/meminfo", root ? root : "");
	FILE *f = fopen(path, "re");
	double total = 0, available = 0;
	for (int found = 0; f && found < 2 && fgets(line, sizeof(line), f);) {
		found += sscanf(line, "MemTotal: %lf", &total) == 1 ||
			sscanf(line, "MemAvailable: %lf", &available) == 1;
	}
	if (f) fclose(f);
	m->total = total * 1024;
	m->used = total > available ? (total - available) * 1024 : 0;
}

/* How busy the processor is takes two looks. After a while in which nobody looked, the
 * one before says nothing of now. */
enum { LOOK_MS = 1500, LOOK_AGAIN_MS = 500, LOOK_OLD_MS = 10000 };

static const struct machine *machine_now(void) {
	static struct machine m;
	static uint32_t at;
	static double all_then, idle_then;
	static bool looked;
	uint32_t now = qoo_now_msec(), since = now - at;
	if (looked && since < (m.cpu < 0 ? LOOK_AGAIN_MS : LOOK_MS)) {
		return &m;
	}
	double v[8] = {0}, all = 0;
	char line[256];
	read_line("/proc/stat", line, sizeof(line));
	sscanf(line, "cpu %lf %lf %lf %lf %lf %lf %lf %lf", &v[0], &v[1], &v[2], &v[3], &v[4],
		&v[5], &v[6], &v[7]);
	for (int i = 0; i < 8; i++) all += v[i];
	double idle = v[3] + v[4], share = -1;
	if (looked && since < LOOK_OLD_MS && all > all_then) {
		share = 1 - (idle - idle_then) / (all - all_then);
		share = share < 0 ? 0 : share > 1 ? 1 : share;
	}
	m.cpu = share;
	read_memory(&m);
	m.battery = qoo_battery(&m.charging);
	m.network = network_on();
	all_then = all;
	idle_then = idle;
	at = now;
	looked = true;
	return &m;
}

/* ---- what has no window --------------------------------------------------- */

struct behind {
	pid_t pid;
	uint32_t cursor; // whose doing it is, or 0
	bool start;      // it is started with qoo,
	bool ours;       // or by qoo when it was needed, as what runs the widgets
	bool windowed;
	char name[64];
};

#define BEHIND_MOST 96

/* What the program calls itself; of a shell that only waits for one, that one. */
static void name_of(pid_t pid, char *name, size_t size) {
	char path[96], line[64];
	for (int depth = 0; depth < 3; depth++) {
		snprintf(path, sizeof(path), "/proc/%d/comm", (int)pid);
		FILE *f = fopen(path, "re");
		if (!f || !fgets(line, sizeof(line), f)) line[0] = '\0';
		if (f) fclose(f);
		line[strcspn(line, "\n")] = '\0';
		if (line[0]) snprintf(name, size, "%s", line);
		if (strcmp(line, "sh") && strcmp(line, "dash") && strcmp(line, "bash")) return;
		snprintf(path, sizeof(path), "/proc/%d/task/%d/children", (int)pid, (int)pid);
		f = fopen(path, "re");
		int child = 0;
		if (f) {
			if (fscanf(f, "%d", &child) != 1) child = 0;
			fclose(f);
		}
		if (child <= 1) return;
		pid = child;
	}
}

static struct behind *behind_of(struct behind *list, int n, pid_t pid) {
	for (int i = 0; i < n; i++) {
		if (list[i].pid == pid) return &list[i];
	}
	return NULL;
}

/* The programs qoo has started that are still going, and those that are connected to it,
 * without any window. */
static int behind_now(struct qoo_server *server, const struct behind **found) {
	static struct behind list[BEHIND_MOST];
	static int n;
	static uint32_t at;
	static bool looked;
	*found = list;
	if (looked && qoo_now_msec() - at < 1000) {
		return n;
	}
	looked = true;
	at = qoo_now_msec();
	n = 0;
	pid_t self = getpid();
	struct qoo_autostart *entry;
	wl_list_for_each(entry, &server->autostart, link) {
		if (n < BEHIND_MOST && entry->pid > 1 && qoo_parent_pid(entry->pid) == self) {
			list[n++] = (struct behind){.pid = entry->pid, .start = true};
		}
	}
	for (int i = 0; i < QOO_SPAWN_TABLE && n < BEHIND_MOST; i++) {
		const struct qoo_launch *launch = &server->spawns[i];
		if (launch->pid > 1 && !behind_of(list, n, launch->pid) &&
				qoo_parent_pid(launch->pid) == self) {
			list[n++] = (struct behind){.pid = launch->pid, .cursor = launch->cursor_id,
				.ours = !launch->cursor_id && !launch->orphan};
		}
	}
	/* (Those have come of what was started, or are something that somebody else did. What
	 * comes in by a door is an agent's, or a person's screen, and is theirs.) */
	int started = n;
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &server->cseats, link) {
		struct qoo_toplevel *w;
		bool windowed = false;
		wl_list_for_each(w, &server->toplevels, link) {
			windowed = windowed || (w->mapped && w->cseat == cs);
		}
		bool known = false;
		int depth = 0;
		for (pid_t p = cs->pid; p > 1 && p != self && depth < 32; p = qoo_parent_pid(p), depth++) {
			struct behind *of = behind_of(list, started, p);
			if (of) {
				of->windowed = of->windowed || windowed;
				known = true;
			}
		}
		if (!known && !windowed && !cs->door && !cs->widget && !cs->going && cs->pid > 1 &&
				cs->pid != self && n < BEHIND_MOST && !behind_of(list, n, cs->pid)) {
			list[n++] = (struct behind){.pid = cs->pid};
		}
	}
	int kept = 0;
	for (int i = 0; i < n; i++) {
		if (list[i].windowed) continue;
		list[kept] = list[i];
		snprintf(list[kept].name, sizeof(list[kept].name), "a program");
		name_of(list[kept].pid, list[kept].name, sizeof(list[kept].name));
		kept++;
	}
	n = kept;
	return n;
}

/* ---- the list ------------------------------------------------------------- */

enum part { WINDOWS, WIDGETS, AGENTS, PEOPLE, BEHIND, PARTS };

struct thing {
	enum part part;
	int place; // in the order of the screens and the desktops on each
	struct qoo_toplevel *window;
	struct qoo_person *who;
	const struct behind *behind;
};

struct things {
	struct thing *all;
	int n, room;
};

static struct thing *add(struct things *things, enum part part) {
	if (things->n == things->room) {
		things->room = things->room ? things->room * 2 : 64;
		things->all = realloc(things->all, (size_t)things->room * sizeof(*things->all));
	}
	struct thing *thing = &things->all[things->n++];
	*thing = (struct thing){.part = part};
	return thing;
}

static int in_order(const void *a, const void *b) {
	const struct thing *one = a, *two = b;
	if (one->part != two->part) return (int)one->part - (int)two->part;
	if (one->place != two->place) return one->place - two->place;
	uint32_t is = one->window ? one->window->id : 0, then = two->window ? two->window->id : 0;
	return is < then ? -1 : is > then; // (as they were opened: it stays put while they work)
}

static int place_of(struct qoo_server *server, struct qoo_toplevel *w) {
	struct wl_list *lists[] = {&server->outputs, &server->homes};
	int place = 0;
	for (int i = 0; i < 2; i++) {
		struct qoo_output *output;
		wl_list_for_each(output, lists[i], link) {
			if (output == w->output) return place + w->desktop;
			place += output->ndesktops + 1;
		}
	}
	return place;
}

/* Is that something somebody has opened, and not what belongs to it, or qoo's own list of
 * widgets, or the question whether one of them may have something? */
static bool whole(struct qoo_toplevel *w) {
	return w->mapped && w == qoo_window_whole(w) && !(w->hands && !w->widget) &&
		!qoo_widget_asks(w);
}

static bool overseer(struct qoo_cursor *by) {
	return qoo_cursor_admin(by) && !sheet_is_lent(by) && !by->who->agent;
}

static void look(struct qoo_cursor *by, struct things *things) {
	struct qoo_server *server = by->server;
	struct qoo_toplevel *w;
	wl_list_for_each(w, &server->toplevels, link) {
		if (whole(w) && qoo_may_find(by, w)) {
			struct thing *thing = add(things, w->widget ? WIDGETS : WINDOWS);
			thing->window = w;
			thing->place = place_of(server, w);
		}
	}
	bool lent = sheet_is_lent(by) || by->who->agent;
	struct qoo_person *who;
	wl_list_for_each(who, &server->people, link) {
		if ((lent ? who == by->who : qoo_person_cursor(who) || qoo_audience_of(who))) {
			struct thing *thing = add(things, who->agent ? AGENTS : PEOPLE);
			thing->who = who;
			thing->place = things->n; // (as they came)
		}
	}
	const struct behind *behind;
	int n = behind_now(server, &behind);
	for (int i = 0; i < n; i++) {
		if (overseer(by) || (behind[i].cursor == by->id && !behind[i].start)) {
			struct thing *thing = add(things, BEHIND);
			thing->behind = &behind[i];
			thing->place = things->n;
		}
	}
	if (things->n) qsort(things->all, (size_t)things->n, sizeof(*things->all), in_order);
}

/* "Desktop 2", and of which screen if there are several. */
static void where_words(struct qoo_cursor *by, struct qoo_toplevel *w, char *text, size_t size) {
	qoo_found_where(by, w, text, size);
	size_t len = strlen(text);
	if (!w->output->home && !(w->widget && w->sticky) &&
			wl_list_length(&by->server->outputs) > 1) {
		snprintf(text + len, size - len, " of %s", w->output->wlr_output->name);
	}
}

/* Whose doing it is that it runs. */
static void behind_words(struct qoo_cursor *by, const struct behind *b, char *text, size_t size) {
	struct qoo_cursor *cursor = b->cursor ? qoo_cursor_by_id(by->server, b->cursor) : NULL;
	snprintf(text, size, "%s", b->start ? "starts with qoo" : b->ours ? "part of qoo" :
		!cursor ? "" : cursor == by ? "you" : qoo_cursor_called(cursor));
}

/* ---- in the bar ----------------------------------------------------------- */

static void machine_row(struct qoo_sheet *sheet) {
	const struct machine *m = machine_now();
	struct sheet_row *row = sheet_add_row(sheet, ROW_METERS, "machine", "");
	char cpu[16] = "…", battery[48] = "";
	const double gb = 1024.0 * 1024 * 1024;
	if (m->cpu >= 0) snprintf(cpu, sizeof(cpu), "%.0f%%", m->cpu * 100);
	if (m->battery >= 0) {
		snprintf(battery, sizeof(battery), METER_GAP "Battery %d%%%s", m->battery,
			m->charging ? ", charging" : "");
	}
	snprintf(row->value, sizeof(row->value), "Processor %s" METER_GAP "Memory %.1f of %.1f GB%s"
		METER_GAP "Network %s", cpu, m->used / gb, m->total / gb, battery, m->network ? "on" : "off");
}

/* How a window is, in a word: the first of these that is so. (Whatever else can be wrong
 * with one, as that it does not answer, belongs before them, and in "state" below.) */
static const char *state_of(struct qoo_cursor *by, struct qoo_toplevel *w) {
	return !qoo_may_touch(by, w) ? "view only" : w->minimized ? "minimized" : "";
}

static void window_row(struct qoo_sheet *sheet, struct qoo_cursor *by, struct qoo_toplevel *w,
		const char *where) {
	char id[48];
	snprintf(id, sizeof(id), "%s-%u", w->widget ? "widget" : "window", w->id);
	struct sheet_row *row = sheet_add_item(sheet, id, qoo_toplevel_title(w), ACT_RUN_GO);
	const char *app_id = w->xdg_toplevel->app_id;
	row->window = w->id;
	snprintf(row->app, sizeof(row->app), "%s", w->widget ? "qoo-widgets" : app_id && app_id[0] ?
		app_id : "?");
	struct qoo_person *of = w->opened_by && w->opened_by != by->who->id && overseer(by) ?
		qoo_person_by_id(by->server, w->opened_by) : NULL;
	const char *state = state_of(by, w);
	snprintf(row->value, sizeof(row->value), "%s", w->widget ? where : state[0] ? state :
		of ? qoo_person_called(of) : "");
	if (sheet_may_do(by->server, by, ACT_WIN_CLOSE, w->id, 0, "")) {
		snprintf(row->tail, sizeof(row->tail), "×");
		row->tail_action = ACT_RUN_CLOSE;
		row->cross = true;
	}
}

static void person_row(struct qoo_sheet *sheet, struct qoo_cursor *by, struct qoo_person *who) {
	char id[48];
	snprintf(id, sizeof(id), "person-%u", who->id);
	bool opens = overseer(by) || who == by->who;
	struct sheet_row *row = sheet_add_item(sheet, id, qoo_person_called(who),
		opens ? ACT_Q_MORE : ACT_NONE);
	sheet_who_is(row, who);
	row->disabled = !opens;
	sheet_about_words(who, by, "", true, row->value, sizeof(row->value));
}

bool sheet_build_running(struct qoo_sheet *sheet, struct qoo_cursor *by) {
	/* So many of each, for the list to end somewhere: the rest are where the last rows go. */
	static const int most[PARTS] = {90, 16, 12, 12, 12};
	static const char *const heads[PARTS] = {"", "Widgets", "Agents", "People",
		"In the background"};
	if (by->server->locked) return false;
	struct things things = {0};
	look(by, &things);
	snprintf(sheet->title, sizeof(sheet->title), "Running");
	machine_row(sheet);
	int shown[PARTS] = {0}, there[PARTS] = {0};
	int place = -1;
	for (int i = 0; i < things.n; i++) {
		struct thing *thing = &things.all[i];
		enum part part = thing->part;
		bool last = i + 1 == things.n || things.all[i + 1].part != part;
		char where[200] = "";
		/* (They know that they are here themselves.) */
		if (thing->who != by->who || !thing->who) {
			there[part]++;
			if (thing->window) where_words(by, thing->window, where, sizeof(where));
			if (there[part] <= most[part]) {
				if (part == WINDOWS ? thing->place != place : !shown[part]) {
					sheet_add_header(sheet, part == WINDOWS ? where : heads[part]);
					place = thing->place;
				}
				shown[part]++;
				if (thing->window) {
					window_row(sheet, by, thing->window, where);
				} else if (thing->who) {
					person_row(sheet, by, thing->who);
				} else {
					char id[48];
					snprintf(id, sizeof(id), "program-%d", (int)thing->behind->pid);
					struct sheet_row *row = sheet_add_item(sheet, id, thing->behind->name, ACT_NONE);
					row->disabled = true;
					behind_words(by, thing->behind, row->value, sizeof(row->value));
				}
			}
		}
		if (last && there[part] > shown[part]) {
			char more[48];
			snprintf(more, sizeof(more), "and %d more", there[part] - shown[part]);
			sheet_add_text(sheet, more);
		}
	}
	if (!there[WINDOWS]) sheet_add_text(sheet, "No windows are open");
	if (!sheet_is_lent(by)) {
		sheet_add_sep(sheet);
		sheet_add_item(sheet, "mine", "Mine…", ACT_OPEN_MINE);
		sheet_add_item(sheet, "qooers", qoo_cursor_admin(by) ? "All qooers…" : "Who is here…",
			ACT_OPEN_QOOERS);
	}
	free(things.all);
	return true;
}

/* ---- for the control socket ----------------------------------------------- */

void qoo_running_describe(struct qoo_cursor *by, FILE *out) {
	static const char *const names[PARTS] = {"windows", "widgets", "agents", "people",
		"background"};
	const struct machine *m = machine_now();
	fputs("{\"ok\":true,\"machine\":{\"cpu\":", out);
	if (m->cpu < 0) {
		fputs("null", out);
	} else {
		fprintf(out, "%.3f", m->cpu);
	}
	fprintf(out, ",\"memory\":{\"used\":%.0f,\"total\":%.0f},\"battery\":", m->used, m->total);
	if (m->battery < 0) {
		fputs("null", out);
	} else {
		fprintf(out, "{\"level\":%d,\"charging\":%s}", m->battery, m->charging ? "true" : "false");
	}
	fprintf(out, ",\"network\":%s}", m->network ? "true" : "false");
	struct things things = {0};
	look(by, &things);
	int i = 0;
	for (int part = 0; part < PARTS; part++) {
		fprintf(out, ",\"%s\":[", names[part]);
		for (const char *comma = ""; i < things.n && (int)things.all[i].part == part; i++) {
			struct thing *thing = &things.all[i];
			char words[256];
			fprintf(out, "%s{", comma);
			comma = ",";
			if (thing->window) {
				struct qoo_toplevel *w = thing->window;
				fprintf(out, "\"id\":%u,\"title\":", w->id);
				qoo_json_string(out, qoo_toplevel_title(w));
				fputs(",\"app_id\":", out);
				qoo_json_string(out, w->xdg_toplevel->app_id);
				where_words(by, w, words, sizeof(words));
				fputs(",\"where\":", out);
				qoo_json_string(out, words);
				fprintf(out, ",\"minimized\":%s,\"usable\":%s,\"state\":\"%s\"",
					w->minimized ? "true" : "false", qoo_may_touch(by, w) ? "true" : "false",
					state_of(by, w));
				if (w->opened_by && (overseer(by) || w->opened_by == by->who->id)) {
					fprintf(out, ",\"opened_by\":%u", w->opened_by);
				}
			} else if (thing->who) {
				struct qoo_cursor *cursor = qoo_person_cursor(thing->who);
				fprintf(out, "\"person\":%u,\"name\":", thing->who->id);
				qoo_json_string(out, qoo_person_called(thing->who));
				if (cursor) fprintf(out, ",\"cursor\":%u", cursor->id);
				sheet_about_words(thing->who, by, "", true, words, sizeof(words));
				fputs(",\"about\":", out);
				qoo_json_string(out, words);
			} else {
				fprintf(out, "\"pid\":%d,\"name\":", (int)thing->behind->pid);
				qoo_json_string(out, thing->behind->name);
				behind_words(by, thing->behind, words, sizeof(words));
				fputs(",\"about\":", out);
				qoo_json_string(out, words);
			}
			fputc('}', out);
		}
		fputc(']', out);
	}
	fputc('}', out);
	free(things.all);
}
