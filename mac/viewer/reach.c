/* Getting to the Mac, noticing when it no longer answers, and trying again. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "viewer.h"

#define PINGS_MISSED 8
#define LOGIN_SECONDS 120 // for ssh, which may be asking for a password
#define PAUSE_MAX_MS 30000
#define STAY_PAUSE_MS 5000 // while somebody may be starting it again at the Mac
#define NOT_SHARED 1      // what the host's end of the line exits with then (ssh: 255)
#define TRIES_TOLD 3      // before it goes on without a word about each
#define HELD_SECONDS 10   // and then the next break counts as a new one
#define NAMED_SECONDS 5   // for the host to name the windows it had before
#define CHOSEN_SECONDS 60 // and for somebody there to choose them

/* As one word for the shell on the Mac: ssh hands it all it is given as a line. */
static char *shell_word(const char *text) {
	char *word = malloc(4 * strlen(text) + 3), *end = word;
	if (!word) {
		return NULL;
	}
	*end++ = '\'';
	for (; *text; text++) {
		if (*text == '\'') {
			end = stpcpy(end, "'\\''");
		} else {
			*end++ = *text;
		}
	}
	strcpy(end, "'");
	return word;
}

/* How to get to the Mac may be kept with qoo's own settings, in the way ssh
 * writes such things down. Then ssh reads that and nothing else. */
static const char *own_ssh_config(void) {
	static char path[1024];
	const char *config = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
	int length = config && config[0] == '/' ?
		snprintf(path, sizeof(path), "%s/qoo/mac.ssh", config) : home && home[0] == '/' ?
		snprintf(path, sizeof(path), "%s/.config/qoo/mac.ssh", home) : -1;
	return length > 0 && length < (int)sizeof(path) && access(path, R_OK) == 0 ? path : NULL;
}

static void say_hello(struct viewer *viewer) {
	struct wire_out *out = link_begin(viewer->link, WIRE_V_HELLO, 0);
	wire_put_u32(out, WIRE_MAGIC);
	wire_put_u16(out, WIRE_MAJOR);
	wire_put_u16(out, WIRE_MINOR);
	wire_put_str(out, "qoo-mac " QOO_VERSION);
	wire_put_f32(out, 0); // (the size of the screen: not known yet)
	wire_put_f32(out, 0);
	viewer->first_scale = viewer->scale > 0 ? viewer->scale : viewer->quiet ? 1 : screens_scale();
	wire_put_f32(out, (float)viewer->first_scale);
	wire_put_u8(out, 1);
	wire_put_u8(out, WIRE_H264);
	if (handoff_offered(viewer)) {
		wire_put_u32(out, WIRE_FEATURE_HANDOFF);
	}
	link_send(viewer->link);
}

/* Opening Mac windows may come before the Mac starts sharing. The door
 * has no socket to answer then, just as ssh can have no host to start. */
static bool wait_to_share(struct viewer *viewer) {
	if (!viewer->stay || viewer->known || viewer->quiet || viewer->met) {
		return false;
	}
	if (!viewer->staying) {
		viewer->staying = STAY_SECONDS;
		say(viewer->paired ?
			"it is not here yet. Open Qoo Mac Host there and choose what to share. "
			"Its windows open here by themselves in the next ten minutes" :
			"it shares nothing yet. In the Qoo menu at the Mac choose More, Share My Apps "
			"via SSH. Its windows open here by themselves in the next ten minutes");
	}
	viewer->parted = true;
	return true;
}

bool reach(struct viewer *viewer) {
	viewer->met = viewer->listed = false;
	viewer->pings = viewer->pongs = 0;
	viewer->sequence = 0;
	clips_start(viewer);
	if (viewer->socket) {
		viewer->patience = PINGS_MISSED;
		viewer->link = link_to_socket(viewer->loop, viewer->socket, &host_handler, viewer);
		if (!viewer->link && viewer->paired && (errno == ENOENT || errno == ECONNREFUSED)) {
			return wait_to_share(viewer);
		}
	} else {
		char *program = shell_word(viewer->program);
		const char *config = own_ssh_config();
		char *ssh[16] = { "ssh", viewer->tries < TRIES_TOLD ? "-T" : "-Tq",
			"-o", "ServerAliveInterval=5", "-o", "ConnectTimeout=15" };
		char **word = ssh + 6;
		if (config) {
			*word++ = "-F";
			*word++ = (char *)config;
		}
		*word++ = "--";
		*word++ = viewer->mac;
		*word++ = program;
		*word++ = "--stdio";
		viewer->patience = LOGIN_SECONDS;
		viewer->link = program ?
			link_to_program(viewer->loop, ssh, viewer->tries >= TRIES_TOLD,
				&host_handler, viewer) : NULL;
		free(program);
	}
	if (viewer->link) {
		say_hello(viewer);
	}
	return viewer->link;
}

void reach_done(struct viewer *viewer) {
	viewer->listed = true;
	viewer->known = !viewer->quiet;
	if (viewer->lost) {
		fprintf(stderr, "qoo-mac: connected again\n");
		viewer->lost = false;
		viewer->staying = viewer->away = 0;
		viewer->back = 1;
		apps_show_again(viewer);
	}
}

/* ---- when the line breaks ---------------------------------------------------- */

static void parted(struct viewer *viewer, const char *why, bool again) {
	if (!viewer->lost || viewer->tries < TRIES_TOLD) {
		fprintf(stderr, "qoo-mac: the connection to the Mac is over: %s\n", why);
	}
	viewer->link = NULL;
	if (again && (viewer->known || viewer->staying)) {
		viewer->parted = true;
	} else {
		if (viewer->socket || viewer->met) {
			say_apart("the connection is over: %s", why);
		} else {
			say_apart("it cannot be reached. Is it on and awake, with Remote Login "
				"switched on? In a terminal this says more: qoo-mac %s", viewer->mac);
		}
		viewer->status = 1;
		viewer->done = true;
	}
}

static void on_closed(void *data, const char *why, bool broken, int status) {
	struct viewer *viewer = data;
	/* (Once it is known, a line that breaks is mended anyway.) */
	if ((status == NOT_SHARED || (viewer->paired && broken)) && wait_to_share(viewer)) {
		viewer->link = NULL;
		return;
	}
	parted(data, why, broken);
}

const struct link_handler host_handler = { .message = host_message, .closed = on_closed };

static int try_again(void *data) {
	struct viewer *viewer = data;
	if (!viewer->link && !reach(viewer)) {
		viewer->parted = true;
	}
	return 0;
}

void reach_tend(struct viewer *viewer) {
	if (!viewer->parted) {
		return;
	}
	viewer->parted = false;
	link_destroy(viewer->link); // (there is one if it said goodbye)
	viewer->link = NULL;
	if (viewer->paired && !launcher_has_mac(viewer->socket)) {
		viewer->done = true;
		return;
	}
	// Even an attempt cut short before PONG can have named some apps.
	if (viewer->met) {
		apps_lost(viewer);
	}
	viewer->met = viewer->listed = viewer->blind = false;
	viewer->back = 0;
	if (!viewer->lost) {
		fprintf(stderr, viewer->staying ? "qoo-mac: waiting for sharing to be "
			"started at the Mac\n" : "qoo-mac: trying to reach the Mac "
			"again; until then its windows are grey\n");
		viewer->lost = true;
	}
	if (viewer->staying) {
		apps_clear(viewer); // (who stops it wants to see them gone)
	}
	orders_refuse(viewer);
	int pause = viewer->tries < 5 ? 1000 << viewer->tries : PAUSE_MAX_MS;
	if (viewer->staying && pause > STAY_PAUSE_MS) {
		pause = STAY_PAUSE_MS;
	}
	viewer->tries++;
	if (!viewer->again) {
		viewer->again = wl_event_loop_add_timer(viewer->loop, try_again, viewer);
	}
	wl_event_source_timer_update(viewer->again, pause);
}

void reach_hurry(struct viewer *viewer) {
	if (viewer->lost && !viewer->link && viewer->again) {
		wl_event_source_timer_update(viewer->again, 1);
	}
}

/* ---- every second ------------------------------------------------------------ */

void reach_ping(struct viewer *viewer) {
	wire_put_u64(link_begin(viewer->link, WIRE_V_PING, 0), ++viewer->pings);
	link_send(viewer->link);
}

/* The apps somebody named have no window left, and have not had one for a
 * while: there is no reason to keep the Mac busy with us. (Nor to try to reach
 * it, if somebody has closed all the grey ones.) */
static void see_if_that_was_all(struct viewer *viewer) {
	struct instance *instance;
	/* (Somebody may be on the way to System Settings to allow it.) */
	bool windows = viewer->quiet || viewer->blind || viewer->staying ||
		(viewer->trouble && !viewer->lost) ||
		!wl_list_empty(&viewer->orders) ||
		(!viewer->lost && (viewer->all || !viewer->listed));
	wl_list_for_each(instance, &viewer->instances, link) {
		windows = windows || !wl_list_empty(&instance->windows);
	}
	viewer->idle = windows ? 0 : viewer->idle + 1;
	/* (An app that is still starting gets twice as long.) */
	if (viewer->idle > (viewer->opened ? 1 : 2) * viewer->linger) {
		fprintf(stderr, "qoo-mac: no windows left; that was all\n");
		viewer->done = true;
	}
}

/* Those of an app that the host has named go first: that is all there is of
 * it. (On a locked Mac, or without the permission to see windows, nothing is
 * named, so that time does not count.) */
static void see_what_is_missing(struct viewer *viewer) {
	if (viewer->back && !viewer->trouble && !viewer->blind) {
		viewer->back++;
		if (viewer->back > CHOSEN_SECONDS) {
			apps_sweep(viewer, true);
			viewer->back = 0;
		} else if (viewer->back > NAMED_SECONDS) {
			apps_sweep(viewer, false);
		}
	}
}

void reach_second(struct viewer *viewer) {
	// It can be unpaired even while it is away, between two tries.
	if (viewer->paired && viewer->lost && !launcher_has_mac(viewer->socket)) {
		viewer->done = true;
		return;
	}
	if (viewer->link && viewer->met) {
		if (viewer->pings - viewer->pongs >= PINGS_MISSED) {
			link_destroy(viewer->link);
			parted(viewer, "the Mac does not answer", true);
			return;
		}
		if (viewer->pongs > HELD_SECONDS) {
			viewer->tries = 0;
		}
		reach_ping(viewer);
	} else if (viewer->link && --viewer->patience <= 0) {
		link_destroy(viewer->link);
		parted(viewer, "nothing there speaks our language", true);
		return;
	}
	if (viewer->staying && !--viewer->staying) {
		say("nothing was shared in ten minutes. Choose Mac windows in Apps to try again");
		viewer->done = true;
	}
	/* A Mac that is off or far away should not leave its last pictures here for good. */
	viewer->away = viewer->lost && !viewer->staying ? viewer->away + 1 : 0;
	if (viewer->away >= viewer->enough) {
		say("it has been out of reach for half an hour, so its windows are closed here. "
			"Nothing was closed at the Mac. Open them again from Apps when it is back");
		viewer->status = 1;
		viewer->done = true;
	}
	if (viewer->refresh && !--viewer->refresh) {
		order_refresh(viewer);
	}
	see_what_is_missing(viewer);
	see_if_that_was_all(viewer);
}
