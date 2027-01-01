/*
 * What there is, and what drawing costs: "qooctl stats".
 *
 * All of qoo runs for days. What comes and goes in that time, windows and people and
 * menus, may leave nothing behind, and that shows in no single picture: a few hundred
 * bytes for each notification are hundreds of megabytes in a year, and a node that is
 * left in the scene is looked at for every picture from then on. So there is one place
 * that counts all of it, and tests/growth.py goes by it: it does everything there is to do
 * a thousand times and wants these numbers to be what they were.
 *
 * The other half is about speed: how many pictures a screen has had, how much of them was
 * new and how long they took, for tests/speed.py; and for whoever is about to set something
 * in motion, whether that screen can keep up (qoo_output_slow()).
 */
#include <dirent.h>
#include <malloc.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <wlr/backend/session.h>

#include "audience.h"
#include "qoo.h"

#if defined(__SANITIZE_ADDRESS__) // (what sanitizer/*_interface.h say, where there are none)
size_t __sanitizer_get_current_allocated_bytes(void);
int __lsan_do_recoverable_leak_check(void);
#endif

#define SLOW_MS 10000 // a screen that could not keep up is left in peace for so long

/* Up to so long (us) each of them counts, and in one more what took longer. */
static const uint32_t lates[QOO_LATES] = {2500, 5000, 10000, 17000, 34000};
static const uint32_t asked[QOO_ASKED] = {100, 200, 400, 1000, 2000, 5000, 10000};

uint64_t qoo_now_usec(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (uint64_t)now.tv_sec * 1000000 + (uint64_t)now.tv_nsec / 1000;
}

/* ---- drawing ------------------------------------------------------------------- */

uint64_t qoo_region_points(const pixman_region32_t *region) {
	int n;
	const pixman_box32_t *box = pixman_region32_rectangles(region, &n);
	uint64_t points = 0;
	for (; n > 0; n--, box++) {
		points += (uint64_t)(box->x2 - box->x1) * (uint64_t)(box->y2 - box->y1);
	}
	return points;
}

/* From one picture of this monitor to the next (us). */
uint32_t qoo_output_period(const struct qoo_output *output) {
	int mhz = output->wlr_output->refresh;
	return mhz <= 0 ? 16667 : (uint32_t)(1000000000LL / mhz);
}

/* How long there is for one. More than 60 a second need not be reached. */
static uint32_t time_for_one(const struct qoo_output *output) {
	uint32_t period = qoo_output_period(output);
	return period < 16667 ? 16667 : period;
}

/* What is waited for: the first that a hand did, and the first that an app drew, since the
 * picture before (us, by the clock above). 0: nothing. */
static uint64_t since[2];

void qoo_stats_since(enum qoo_waiting what) {
	if (!since[what]) {
		since[what] = qoo_now_usec();
	}
}

/* It is on its way to this screen now. (What took longer than this had nothing to be seen of
 * it, and came with something else.) */
void qoo_stats_seen(struct qoo_output *output) {
	uint64_t now = qoo_now_usec();
	for (int i = 0; i < 2; i++) {
		if (since[i] && now - since[i] < 100000) {
			output->cost.waits[i]++;
			output->cost.waited[i] += now - since[i];
			output->cost.sent[i] = since[i];
		}
		since[i] = 0;
	}
}

static void count_in(uint32_t *counts, const uint32_t *up_to, int n, uint64_t us) {
	int i = 0;
	while (i < n && us > up_to[i]) {
		i++;
	}
	counts[i]++;
}

/* The card was asked then to show a picture, and has taken it, or not. (On another console it
 * refuses all of them, for as long as that takes: this is not about that.) */
void qoo_stats_asked(struct qoo_output *output, uint64_t when, bool taken) {
	struct qoo_cost *cost = &output->cost;
	const struct wlr_session *session = output->server->session;
	if (session && !session->active) {
		cost->refused_at = 0;
		return;
	}
	if (cost->flipped) {
		count_in(cost->asked[!taken], asked, QOO_ASKED, when - cost->flipped);
	}
	if (!taken) {
		cost->refused++;
		cost->refused_at = cost->refused_at ? cost->refused_at : when;
		return;
	}
	cost->flipped = 0;
	if (cost->refused_at) {
		uint64_t late = when - cost->refused_at;
		cost->late += late;
		cost->late_least = !cost->taken || late < cost->late_least ? late : cost->late_least;
		cost->late_most = late > cost->late_most ? late : cost->late_most;
		count_in(cost->lates, lates, QOO_LATES, late);
		cost->taken++;
		cost->refused_at = 0;
	}
}

/* The monitor began to show it then, if it says so. */
void qoo_stats_shown(struct qoo_output *output, uint64_t when) {
	output->cost.flipped = qoo_now_usec();
	for (int i = 0; i < 2; i++) {
		if (output->cost.sent[i] && when > output->cost.sent[i]) {
			output->cost.shows[i]++;
			output->cost.shown[i] += when - output->cost.sent[i];
		}
		output->cost.sent[i] = 0;
	}
}

/* There is a new picture on this screen, with so many points that were not there. */
void qoo_stats_drawn(struct qoo_output *output, uint64_t began, uint64_t points) {
	struct qoo_cost *cost = &output->cost;
	uint64_t us = qoo_now_usec() - began;
	cost->pictures++;
	cost->points += points;
	cost->us += us;
	cost->worst = us > cost->worst ? us : cost->worst;
	/* (One that took long, when something else had the processor, says little. Four of them
	 * in a row do.) */
	uint32_t one = us > 1000000 ? 1000000 : (uint32_t)us;
	qoo_stats_seen(output);
	cost->lately = cost->lately - cost->lately / 4 + one / 4;
	if (cost->lately > time_for_one(output)) {
		cost->slow_at = qoo_now_msec() | 1;
	}
}

/* Pictures of all of this screen have been coming late: something that moves across it
 * would be seen to jerk, and is better left out. (By the time that drawing took, so it says
 * nothing of a screen on which little has been new so far.) */
bool qoo_output_slow(const struct qoo_output *output) {
	return output->cost.slow_at && qoo_now_msec() - output->cost.slow_at < SLOW_MS;
}

/* ---- what there is --------------------------------------------------------------- */

static int nodes(struct wlr_scene_node *node) {
	int n = 1;
	if (node->type == WLR_SCENE_NODE_TREE) {
		struct wlr_scene_node *child;
		wl_list_for_each(child, &wlr_scene_tree_from_node(node)->children, link) {
			n += nodes(child);
		}
	}
	return n;
}

/* The Wayland objects of all programs, by what they are. */
struct objects {
	int all, kinds;
	struct {
		const char *kind;
		int n;
	} of[96];
};

static enum wl_iterator_result count_one(struct wl_resource *resource, void *data) {
	struct objects *objects = data;
	const char *kind = wl_resource_get_class(resource);
	int i = 0;
	while (i < objects->kinds && strcmp(objects->of[i].kind, kind)) {
		i++;
	}
	if (i == objects->kinds && i < (int)(sizeof(objects->of) / sizeof(objects->of[0]))) {
		objects->of[objects->kinds++].kind = kind;
	}
	if (i < objects->kinds) {
		objects->of[i].n++;
	}
	objects->all++;
	return WL_ITERATOR_CONTINUE;
}

/* How many files (sockets, pictures, timers, ...) this process has open. */
static int files(void) {
	DIR *dir = opendir("/proc/self/fd");
	int n = -3; // ".", ".." and this
	while (dir && readdir(dir)) {
		n++;
	}
	if (dir) {
		closedir(dir);
	}
	return dir ? n : -1;
}

/* Memory from malloc() that is in use. */
static size_t heap(void) {
#if defined(__SANITIZE_ADDRESS__)
	return __sanitizer_get_current_allocated_bytes();
#elif defined(__GLIBC__)
	struct mallinfo2 info = mallinfo2();
	return info.uordblks + info.hblkhd;
#else
	return 0;
#endif
}

/* Is there memory that nothing points to any more? Only the build with the sanitizers knows,
 * and only when it is told to look (ASAN_OPTIONS=detect_leaks=1): it says which. */
bool qoo_stats_leaks(void) {
#if defined(__SANITIZE_ADDRESS__)
	/* (It has a child of its own to do that, and wants to hear of its end.) */
	struct sigaction was, usual = {.sa_handler = SIG_DFL};
	sigaction(SIGCHLD, &usual, &was);
	bool lost = __lsan_do_recoverable_leak_check() != 0;
	sigaction(SIGCHLD, &was, NULL);
	return lost;
#else
	return false;
#endif
}

/* "2.5":3,"5":0,...,"more":1 (up to so many ms: so often) */
static void write_counts(FILE *out, const uint32_t *counts, const uint32_t *up_to, int n) {
	for (int i = 0; i < n; i++) {
		fprintf(out, "\"%g\":%u,", up_to[i] / 1e3, counts[i]);
	}
	fprintf(out, "\"more\":%u", counts[n]);
}

void qoo_stats_describe(struct qoo_server *server, bool leaks, FILE *out) {
	struct objects objects = {0};
	int clients = 0, scene = nodes(&server->scene->tree.node), own = 0;
	struct wl_client *client;
	wl_client_for_each(client, wl_display_get_client_list(server->display)) {
		clients++;
		wl_client_for_each_resource(client, count_one, &objects);
	}
	struct qoo_audience *audience;
	wl_list_for_each(audience, &server->audiences, link) {
		scene += nodes(&audience->scene->tree.node);
		own++;
	}
	struct timespec cpu;
	clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &cpu);
	fprintf(out, "{\"ok\":true,\"drawn_by\":\"%s\",\"ms\":%.3f,\"cpu_ms\":%.3f,\"heap\":%zu,\"pictures\":{\"n\":%d,"
		"\"bytes\":%zu},\"drawn\":{\"n\":%d,\"bytes\":%zu,\"made\":%llu},"
		"\"wallpaper\":{\"bytes\":%zu},\"nodes\":%d,\"clients\":%d,"
		"\"objects\":%d,\"files\":%d,\"windows\":%d,\"cursors\":%d,\"audiences\":%d,"
		"\"connections\":%d,\"kinds\":{", qoo_paints(server->renderer) ? "processor" : "card",
		(double)qoo_now_usec() / 1e3,
		(double)cpu.tv_sec * 1e3 + (double)cpu.tv_nsec / 1e6, heap(), qoo_pictures_held.n,
		qoo_pictures_held.bytes, qoo_drawn_held.n, qoo_drawn_held.bytes,
		(unsigned long long)qoo_drawn_held.made, qoo_wallpaper_source_bytes(), scene, clients, objects.all,
		files(), wl_list_length(&server->toplevels), wl_list_length(&server->cursors), own,
		wl_list_length(&server->ipc_clients));
	for (int i = 0; i < objects.kinds; i++) {
		fprintf(out, "%s\"%s\":%d", i ? "," : "", objects.of[i].kind, objects.of[i].n);
	}
	fputs("},\"screens\":[", out);
	struct qoo_output *output;
	bool first = true;
	wl_list_for_each_reverse(output, &server->outputs, link) {
		const struct qoo_cost *cost = &output->cost;
		fprintf(out, "%s{\"name\":", first ? "" : ",");
		first = false;
		qoo_json_string(out, output->wlr_output->name);
		fprintf(out, ",\"due\":%llu,\"pictures\":%llu,\"pointers\":%llu,\"points\":%llu,"
			"\"copied\":%llu,\"ms\":%.3f,\"worst_ms\":%.3f,\"slow\":%s",
			(unsigned long long)cost->due, (unsigned long long)cost->pictures,
			(unsigned long long)cost->pointers, (unsigned long long)cost->points,
			(unsigned long long)cost->copied, (double)cost->us / 1e3, (double)cost->worst / 1e3,
			qoo_output_slow(output) ? "true" : "false");
		for (int i = 0; i < 2; i++) {
			fprintf(out, ",\"%s\":{\"n\":%llu,\"ms\":%.3f,\"shown\":%llu,\"shown_ms\":%.3f}",
				i == QOO_HAND ? "hand" : "app", (unsigned long long)cost->waits[i],
				(double)cost->waited[i] / 1e3, (unsigned long long)cost->shows[i],
				(double)cost->shown[i] / 1e3);
		}
		fprintf(out, ",\"refused\":{\"n\":%llu,\"taken\":%llu,\"ms\":%.3f,\"least_ms\":%.3f,"
			"\"most_ms\":%.3f,\"up_to_ms\":{", (unsigned long long)cost->refused,
			(unsigned long long)cost->taken, (double)cost->late / 1e3,
			(double)cost->late_least / 1e3, (double)cost->late_most / 1e3);
		write_counts(out, cost->lates, lates, QOO_LATES);
		fputs("}},\"after_flip\":{\"taken\":{", out);
		write_counts(out, cost->asked[0], asked, QOO_ASKED);
		fputs("},\"refused\":{", out);
		write_counts(out, cost->asked[1], asked, QOO_ASKED);
		fputs("}}}", out);
	}
	fputc(']', out);
	if (leaks) {
		fprintf(out, ",\"leaks\":%s", qoo_stats_leaks() ? "true" : "false");
	}
	fputc('}', out);
}
