/* What people ask of qoo-mac, and what they are told. */
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

#include "viewer.h"

#define ICONS_MS 15000 // for the Mac to send them all

/* What an order says, until it is all said. */
struct answer {
	FILE *out, *err;
	char *out_text, *err_text;
	size_t out_size, err_size;
};

static bool answer_begin(struct answer *answer) {
	*answer = (struct answer){0};
	answer->out = open_memstream(&answer->out_text, &answer->out_size);
	answer->err = open_memstream(&answer->err_text, &answer->err_size);
	return answer->out && answer->err;
}

static void answer_drop(struct answer *answer) {
	fclose(answer->out);
	fclose(answer->err);
	free(answer->out_text);
	free(answer->err_text);
}

static void order_free(struct order *order) {
	wl_list_remove(&order->link);
	if (order->patience) {
		wl_event_source_remove(order->patience);
	}
	request_free(&order->request);
	free(order->icons);
	free(order);
}

static void order_done(struct order *order, struct answer *answer, int status) {
	struct viewer *viewer = order->viewer;
	fclose(answer->out);
	fclose(answer->err);
	if (order->ours) {
		fputs(answer->err_text, stderr); // (nothing somebody has to know of)
	} else if (order->caller) {
		door_answer(order->caller, status, answer->out_text, answer->err_text);
	} else {
		fputs(answer->out_text, stdout);
		say_lines(answer->err_text);
		viewer->status = status;
		viewer->done = viewer->done || order->request.kind != REQUEST_OPEN;
	}
	free(answer->out_text);
	free(answer->err_text);
	order_free(order);
}

static void say_unclear(struct viewer *viewer, const char *name, FILE *err) {
	fprintf(err, "qoo-mac: the Mac has several apps called %s. Name one by its "
		"bundle id:\n", name);
	struct app *app;
	wl_list_for_each(app, &viewer->apps, link) {
		if (app->id && app->name && !strcasecmp(app->name, name)) {
			fputs("  ", err);
			put_words(err, app->bundle, strlen(app->bundle));
			fputc('\n', err);
		}
	}
}

/* The app somebody means, or a word about why there is none. */
static struct app *find(struct order *order, const char *name, bool *unclear, FILE *err) {
	struct app *app = app_find(order->viewer, name, unclear);
	if (!app && *unclear) {
		say_unclear(order->viewer, name, err);
	} else if (!app) {
		fprintf(err, "qoo-mac: the Mac has no app called %s, or does not share it "
			"(qoo-mac --list MAC says what it does)\n", name);
	}
	return app;
}

/* Remember it, for when the Mac takes the app away and brings it back. */
static void want(struct viewer *viewer, const char *name, struct app *app, bool unclear) {
	for (int i = 0; app && i < viewer->wanted_count; i++) {
		if (viewer->wanted[i].bundle && !strcasecmp(viewer->wanted[i].bundle, app->bundle)) {
			return;
		}
	}
	struct wanted *all = realloc(viewer->wanted,
		(size_t)(viewer->wanted_count + 1) * sizeof(*all));
	if (!all) {
		return;
	}
	viewer->wanted = all;
	all[viewer->wanted_count++] = (struct wanted){ .name = strdup(name),
		.bundle = app ? strdup(app->bundle) : NULL, .unclear = unclear };
}

static bool names_none(struct viewer *viewer);

static void open_apps(struct order *order, struct answer *answer) {
	struct viewer *viewer = order->viewer;
	struct request *request = &order->request;
	int found = 0;
	if (!request->count && !viewer->all) {
		viewer->all = true;
		viewer->all_since = time(NULL);
		wire_put_u8(link_begin(viewer->link, WIRE_V_SHOW, 0), 1);
		link_send(viewer->link);
	} else if (!request->count && !apps_go_to(viewer, request->token) &&
			time(NULL) - viewer->all_since > 3) { // (else they are still coming)
		fprintf(answer->err, names_none(viewer) ? "qoo-mac: nothing is open that the Mac shares\n" :
			"qoo-mac: none of the apps that the Mac shares has a window open. Open one at "
			"the Mac, or choose the app in Apps\n");
	}
	for (int i = 0; i < request->count; i++) {
		bool unclear;
		struct app *app = find(order, request->names[i], &unclear, answer->err);
		bool twice = false;
		for (int j = 0; app && j < i; j++) {
			bool other;
			twice = twice || app_find(viewer, request->names[j], &other) == app;
		}
		/* (Whoever asked through the door has been told it is not there; for
		 * the command line it is still waited for.) */
		if (app || !order->caller) {
			want(viewer, request->names[i], app, unclear);
		}
		if (app && !twice) {
			found++;
			app_ask_for(app, true, request->token);
		}
	}
	viewer->idle = 0;
	order_done(order, answer, request->count && !found);
}

/* ---- launcher entries --------------------------------------------------------- */

static bool still_there(void *data, const char *bundle) {
	struct viewer *viewer = data;
	struct app *app;
	wl_list_for_each(app, &viewer->apps, link) {
		if (app->id && !strcmp(app->bundle, bundle)) {
			return true;
		}
	}
	return false;
}

static bool meant(struct order *order, struct app *app) {
	bool unclear;
	if (!app->id) {
		return false; // (it was there before the line broke)
	}
	for (int i = 0; i < order->request.count; i++) {
		if (app_find(order->viewer, order->request.names[i], &unclear) == app) {
			return true;
		}
	}
	return !order->request.count;
}

static void write_entries(struct order *order) {
	struct viewer *viewer = order->viewer;
	struct answer answer;
	if (!answer_begin(&answer)) {
		return;
	}
	int lock = launcher_lock(true, answer.err);
	if (lock < 0 || (order->ours && !launcher_has_mac(viewer->launcher.mac))) {
		if (lock >= 0) close(lock);
		order_done(order, &answer, lock < 0);
		return;
	}
	bool unclear;
	int made = 0, missed = 0;
	for (int i = 0; i < order->request.count; i++) {
		find(order, order->request.names[i], &unclear, answer.err);
	}
	struct app *app;
	wl_list_for_each(app, &viewer->apps, link) {
		if (meant(order, app)) {
			bool good = launcher_add(&viewer->launcher, app->bundle, app->name,
				app->icon, app->icon_size, answer.err);
			made += good;
			missed += !good;
		}
	}
	int gone = order->request.count ? 0 :
		launcher_sweep(viewer->launcher.mac, still_there, viewer);
	close(lock);
	fprintf(answer.out, "%d app%s of %s in the launcher", made, made == 1 ? "" : "s",
		viewer->launcher.mac);
	if (gone) {
		fprintf(answer.out, ", %d no longer there taken out", gone);
	}
	fputc('\n', answer.out);
	if (missed) {
		fprintf(answer.err, "qoo-mac: %d could not be put there\n", missed);
	}
	order_done(order, &answer, !made && !gone);
}

static int icons_late(void *data) {
	write_entries(data); // (without the pictures that did not come)
	return 0;
}

static void ask_icons(struct order *order) {
	struct viewer *viewer = order->viewer;
	struct app *app;
	order->icons = calloc((size_t)wl_list_length(&viewer->apps) + 1, sizeof(*order->icons));
	wl_list_for_each(app, &viewer->apps, link) {
		if (order->icons && !app->icon && meant(order, app)) {
			order->icons[order->icon_count++] = app->id;
			link_begin(viewer->link, WIRE_V_ICON, app->id);
			link_send(viewer->link);
		}
	}
	if (!order->icon_count) {
		write_entries(order);
		return;
	}
	order->patience = wl_event_loop_add_timer(viewer->loop, icons_late, order);
	wl_event_source_timer_update(order->patience, ICONS_MS);
}

void orders_icon_settled(struct viewer *viewer, uint32_t app) {
	struct order *order, *next;
	wl_list_for_each_safe(order, next, &viewer->orders, link) {
		for (int i = 0; i < order->icon_count; i++) {
			if (order->icons[i] == app) {
				order->icons[i] = order->icons[--order->icon_count];
				if (!order->icon_count) {
					write_entries(order);
				}
				break;
			}
		}
	}
}

/* The Mac names no apps: maybe none are shared any more, or somebody there
 * chooses each time. Which it is we do not know, so nothing is taken out. */
static void refuse_entries(struct order *order, struct answer *answer) {
	fprintf(answer->err, "qoo-mac: the Mac names no apps, so none were put in the "
		"launcher. What is in there stays; --no-launcher takes it out\n");
	order_done(order, answer, 1);
}

/* ---- orders ---------------------------------------------------------------------- */

/* (Without those from before the line broke.) */
static bool names_none(struct viewer *viewer) {
	struct app *app;
	wl_list_for_each(app, &viewer->apps, link) {
		if (app->id) {
			return false;
		}
	}
	return true;
}

static void carry_out(struct order *order) {
	struct viewer *viewer = order->viewer;
	struct answer answer;
	if (!answer_begin(&answer)) {
		return;
	}
	if (order->request.kind == REQUEST_LAUNCHER) {
		/* (The entries start us as we were started, not whoever asks.) */
		if (!launcher_possible(&viewer->launcher, answer.err)) {
			order_done(order, &answer, 1);
		} else if (!order->ours && names_none(viewer)) {
			refuse_entries(order, &answer);
		} else {
			answer_drop(&answer);
			ask_icons(order);
		}
		return;
	}
	bool named = order->request.count || order->request.kind != REQUEST_OPEN;
	if (named && names_none(viewer)) {
		fprintf(answer.err, "qoo-mac: the Mac names no apps. If somebody there "
			"chooses what is shown, leave the names out\n");
	}
	if (order->request.kind == REQUEST_OPEN) {
		open_apps(order, &answer);
	} else {
		apps_print(viewer, answer.out);
		order_done(order, &answer, 0);
	}
}

void orders_ready(struct viewer *viewer) {
	struct order *order, *next;
	wl_list_for_each_safe(order, next, &viewer->orders, link) {
		carry_out(order);
	}
	/* (Of the apps somebody named there is none, and nobody else wants any.) */
	bool any = viewer->all || viewer->quiet;
	for (int i = 0; i < viewer->wanted_count; i++) {
		any = any || viewer->wanted[i].bundle;
	}
	viewer->done = viewer->done || !any;
	// Leave entries alone on an empty greeting. An explicit APP_GONE later
	// can still remove the last app.
	viewer->refresh = names_none(viewer) ? 0 : REFRESH_SECONDS;
}

bool order_take(struct viewer *viewer, struct request *request, struct caller *caller) {
	struct order *order = calloc(1, sizeof(*order));
	if (!order) {
		request_free(request);
		return false;
	}
	order->viewer = viewer;
	order->request = *request;
	order->caller = caller;
	wl_list_insert(viewer->orders.prev, &order->link);
	if (viewer->listed) {
		carry_out(order);
	} else {
		reach_hurry(viewer);
	}
	return true;
}

void order_refresh(struct viewer *viewer) {
	if (viewer->quiet || !viewer->listed ||
			!launcher_has_mac(viewer->launcher.mac)) {
		return;
	}
	struct order *order = calloc(1, sizeof(*order));
	if (order) {
		order->viewer = viewer;
		order->ours = true;
		order->request.kind = REQUEST_LAUNCHER;
		wl_list_insert(viewer->orders.prev, &order->link);
		carry_out(order);
	}
}

void orders_refuse(struct viewer *viewer) {
	struct order *order, *next;
	wl_list_for_each_safe(order, next, &viewer->orders, link) {
		struct answer answer;
		if (order->ours) {
			order_free(order); // (it is done again once the Mac is back)
		} else if (order->caller && answer_begin(&answer)) {
			fprintf(answer.err, viewer->staying ? "qoo-mac: still waiting for "
				"sharing to be started at %s\n" : "qoo-mac: %s cannot be reached now\n",
				viewer->socket ? viewer->socket : viewer->mac);
			order_done(order, &answer, 1);
		}
	}
}

static void on_asked(void *data, struct request *request, struct caller *caller) {
	if (!order_take(data, request, caller)) {
		door_answer(caller, 1, "", "qoo-mac: out of memory\n");
	}
}

static void on_gone(void *data, struct caller *caller) {
	struct viewer *viewer = data;
	struct order *order, *next;
	wl_list_for_each_safe(order, next, &viewer->orders, link) {
		if (order->caller == caller) {
			order_free(order);
		}
	}
}

const struct door_handler order_door = { .asked = on_asked, .gone = on_gone };

void orders_forget(struct viewer *viewer) {
	struct order *order, *next;
	wl_list_for_each_safe(order, next, &viewer->orders, link) {
		order_free(order);
	}
}
