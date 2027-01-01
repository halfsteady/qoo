#include <errno.h>
#include <getopt.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <unistd.h>

#include "viewer.h"

#define LINGER_SECONDS 60 // without a window, before we take it that was all
#define DOOR_TRIES 50     // for one that is just starting, or ending

/* Forget what the host said about its apps, and let their windows go. */
static void forget_all(struct viewer *viewer) {
	struct app *app, *next;
	wl_list_for_each_safe(app, next, &viewer->apps, link) {
		app_destroy(app);
	}
}

static bool keep(char **to, struct wire_str from) {
	char *text = strndup(from.text, wire_str_fit(from, 255));
	if (!text) {
		return false;
	}
	free(*to);
	*to = text;
	return true;
}

void put_words(FILE *to, const char *text, size_t length) {
	for (size_t i = 0; i < length; i++) {
		unsigned char c = (unsigned char)text[i];
		fputc(c < 0x20 || c == 0x7f ? ' ' : c, to);
	}
}

/* What the Mac says, fit to be shown to people. Good until the next call. */
static const char *words(struct wire_str from) {
	static char text[300];
	size_t length = wire_str_fit(from, sizeof(text) - 1);
	for (size_t i = 0; i < length; i++) {
		unsigned char c = (unsigned char)from.text[i];
		text[i] = c < 0x20 || c == 0x7f ? ' ' : from.text[i];
	}
	text[length] = '\0';
	return text;
}

/* ---- what the host says ------------------------------------------------------ */

static bool met(struct viewer *viewer, struct wire_in body) {
	struct wire_hello hello;
	if (!wire_get_hello(body, &hello)) {
		return false;
	}
	if (hello.major != WIRE_MAJOR) {
		say("the Mac speaks version %u of the protocol, this is version %u: "
			"update the older one", hello.major, WIRE_MAJOR);
		link_bye(viewer->link, WIRE_BYE_VERSION, "this is version 1");
		return false;
	}
	viewer->met = true;
	handoffs_met(viewer, hello.features);
	if (!viewer->lost) {
		fprintf(stderr, "qoo-mac: connected to %s\n", words(hello.program));
	}
	reach_ping(viewer); // (answered after the list of its apps)
	return true;
}

/* What is new in it. */
static void say_status(struct viewer *viewer, const struct wire_status *status) {
	struct wire_status before = viewer->said;
	viewer->said = *status;
	if (!status->capture && before.capture) {
		say("Qoo Mac Host may not see windows yet. At the Mac, allow it Screen "
			"Recording: System Settings, Privacy & Security");
	}
	if (status->input == before.input) {
		// (known)
	} else if (status->input == WIRE_INPUT_ALLOWED) {
		say("you can type and click in its windows now");
	} else if (status->input == WIRE_INPUT_NEVER && before.input == WIRE_INPUT_ALLOWED &&
			viewer->told) {
		say("typing and clicking from here was switched off at the Mac");
	} else if (status->input == WIRE_INPUT_NEVER) {
		fprintf(stderr, "qoo-mac: this is only for looking: the Mac's host does "
			"not type or click\n");
	} else if (status->input == WIRE_INPUT_FORBIDDEN) {
		say("Qoo Mac Host may not type and click yet. At the Mac, allow it "
			"Accessibility: System Settings, Privacy & Security");
	}
	if (status->session && status->session != before.session) {
		fprintf(stderr, "qoo-mac: the Mac is %s\n",
			status->session == 1 ? "locked" : "asleep");
	}
}

bool host_message(void *data, uint16_t kind, uint32_t id, struct wire_in body) {
	struct viewer *viewer = data;
	struct window *window;
	struct app *app;
	struct instance *instance;
	if (!viewer->met) {
		return kind == WIRE_HELLO && met(viewer, body);
	}
	switch (kind) {
	case WIRE_BYE: {
		uint8_t reason = wire_u8(&body);
		struct wire_str text = wire_str(&body);
		if (body.bad) {
			return false;
		}
		/* (Also one that waits for a first share, if that is stopped while it starts.) */
		bool known = viewer->known || viewer->staying;
		bool waits = reason == WIRE_BYE_DONE && viewer->stay && known;
		if (!viewer->lost && text.length) {
			const char *why = words(text);
			size_t length = strlen(why);
			length -= waits && length && why[length - 1] == '.';
			say(waits ? "%.*s. Its windows come back by themselves if it starts "
				"again in the next ten minutes" : "%.*s", (int)length, why);
		} else if (!viewer->lost) {
			fprintf(stderr, "qoo-mac: the Mac says goodbye\n");
		}
		link_deafen(viewer->link);
		if (reason == WIRE_BYE_NOT_ALLOWED && known) {
			viewer->parted = true; // (it is busy, or nothing is shared: that may change)
		} else if (waits) {
			viewer->parted = true;
			viewer->staying = STAY_SECONDS;
		} else {
			viewer->status = reason != WIRE_BYE_DONE;
			viewer->done = true;
		}
		return true;
	}
	case WIRE_STATUS: {
		struct wire_status status;
		if (!wire_get_status(body, &status)) {
			return false;
		}
		bool typing = status.input == WIRE_INPUT_ALLOWED &&
			viewer->said.input != WIRE_INPUT_ALLOWED;
		// A change while the line was down may be said just once, before PONG.
		say_status(viewer, &status);
		viewer->told = true;
		viewer->blind = !status.capture;
		clips_allowed(viewer, status.clipboard);
		apps_trouble(viewer, status.session == 0 ? NULL :
			status.session == 1 ? "the Mac is locked" : "the Mac is asleep");
		if (typing && !status.session) {
			apps_can_type(viewer);
		}
		return true;
	}
	case WIRE_APP: {
		struct wire_app about;
		bool more = !app_by_id(viewer, id);
		if (!id || !wire_get_app(body, &about) ||
				!(app = app_know(viewer, id, about.bundle)) ||
				!keep(&app->bundle, about.bundle) || !keep(&app->name, about.name)) {
			return false;
		}
		app->running = about.running;
		if (viewer->listed) {
			app_listed_late(app);
			viewer->refresh = more ? REFRESH_SECONDS : viewer->refresh;
		}
		return true;
	}
	case WIRE_APP_GONE:
		if ((app = app_by_id(viewer, id))) {
			app_destroy(app);
			orders_icon_settled(viewer, id);
			viewer->refresh = viewer->listed ? REFRESH_SECONDS : 0;
		}
		return id;
	case WIRE_WINDOW: {
		struct wire_window about;
		return id && wire_get_window(body, &about) &&
			(!app_asked_for(viewer, about.app) || window_told(viewer, id, &about));
	}
	case WIRE_WINDOW_GONE:
		if ((window = window_by_id(viewer, id))) {
			window_destroy(window);
		}
		return id;
	case WIRE_PICTURE: {
		struct wire_picture picture;
		if (!id || !wire_get_picture(body, &picture)) {
			return false;
		}
		if ((window = window_by_id(viewer, id))) {
			window_picture(window, &picture);
		}
		return true;
	}
	case WIRE_ASK: {
		uint8_t what = wire_u8(&body);
		uint32_t sequence = wire_u32(&body);
		if (!body.bad && (window = window_by_id(viewer, id))) {
			window->instance->app->asks = true;
			window_ask(window, what, sequence);
		}
		return id && !body.bad;
	}
	case WIRE_POINTER: {
		struct wire_pointer pointer;
		if (!id || !wire_get_pointer(body, &pointer)) {
			return false;
		}
		if ((instance = instance_by_id(viewer, id))) {
			shape_told(instance, &pointer);
		}
		return true;
	}
	case WIRE_NOTICE: {
		struct wire_notice_text notice;
		if (!wire_get_notice(body, &notice)) {
			return false;
		}
		if ((window = window_by_id(viewer, id))) {
			window->said |= 1 << WIRE_RESULT_NO_TURN; // (it knows better than we do)
			say_of(window->instance->app->bundle, "%s", words(notice.text));
		} else {
			say("%s", words(notice.text));
		}
		return true;
	}
	case WIRE_RESULT: {
		struct wire_outcome outcome;
		if (!id || !wire_get_result(body, &outcome)) {
			return false;
		}
		if ((window = window_by_id(viewer, id)) && !handoff_result(window, &outcome)) {
			window_result(window, outcome.result);
		}
		return true;
	}
	case WIRE_HANDOFF_STATE: {
		struct wire_handoff_state state;
		if (viewer->handoff && (!id || !wire_get_handoff_state(body, &state))) {
			return false;
		}
		if (viewer->handoff && (window = window_by_id(viewer, id))) {
			handoff_told(window, &state);
		}
		return true;
	}
	case WIRE_MATCH: {
		struct wire_match match;
		if (viewer->handoff && (id || !wire_get_match(body, &match))) {
			return false;
		}
		if (viewer->handoff) {
			number_told(viewer, &match);
		}
		return true;
	}
	case WIRE_CARET: {
		struct wire_caret caret;
		if (!id || !wire_get_caret(body, &caret)) {
			return false;
		}
		if ((window = window_by_id(viewer, id))) {
			caret_told(window, &caret);
		}
		return true;
	}
	case WIRE_PONG:
		viewer->pongs = wire_u64(&body);
		if (!body.bad && !viewer->listed) {
			reach_done(viewer);
			orders_ready(viewer);
		}
		return !body.bad;
	case WIRE_APP_ICON:
		if ((app = app_by_id(viewer, id))) {
			app_icon(app, body);
			orders_icon_settled(viewer, id);
		}
		return id;
	case WIRE_CLIP: {
		uint32_t serial = wire_u32(&body);
		uint8_t what = wire_u8(&body);
		if (!id || body.bad || !serial || what < WIRE_CLIP_TEXT || what >= WIRE_CLIP_COUNT) {
			return false;
		}
		/* (Its text cannot be pasted in qoo yet, only in Mac apps.) */
		if ((instance = instance_by_id(viewer, id))) {
			clip_copied(instance, serial);
		}
		return true;
	}
	case WIRE_CLIP_GET: {
		uint32_t serial = wire_u32(&body);
		if (!id || body.bad || !serial) {
			return false;
		}
		clip_wanted(viewer, id, serial);
		return true;
	}
	case WIRE_CLIP_DATA:
		return true; // (we have asked for none)
	default:
		return kind & WIRE_MAY_SKIP;
	}
}

/* ---- the program -------------------------------------------------------------- */

static int on_wake(int fd, uint32_t mask, void *data) {
	struct viewer *viewer = data;
	uint64_t count;
	if (read(fd, &count, sizeof(count)) < 0) {
		return 0;
	}
	struct instance *instance;
	wl_list_for_each(instance, &viewer->instances, link) {
		struct window *window;
		wl_list_for_each(window, &instance->windows, link) {
			window_check_video(window);
		}
	}
	return 0;
}

static struct wl_event_source *clock_timer;

static int on_second(void *data) {
	reach_second(data);
	wl_event_source_timer_update(clock_timer, 1000);
	return 0;
}

static int on_signal(int number, void *data) {
	struct viewer *viewer = data;
	viewer->done = true;
	return 0;
}

static const char USAGE[] =
	"usage: qoo-mac [options] MAC [APP...]\n"
	"       qoo-mac [options] --socket PATH [APP...]\n"
	"\n"
	"Shows the windows of a Mac's apps as windows here. MAC is anything ssh\n"
	"knows: a name from ~/.ssh/config, or user@host. APP is the name of an app or\n"
	"its bundle id, such as Notes or com.apple.Notes; it is started if it does not\n"
	"run. Without one, the windows of every app are shown. If a qoo-mac for this\n"
	"Mac is running already, that one shows them.\n"
	"\n"
	"  -l, --list           print the Mac's apps: name, bundle id, running or -\n"
	"  -L, --launcher       put the Mac's apps, or those named, in the launcher\n"
	"      --no-launcher    take them out again\n"
	"      --menu           put one entry for this Mac in the launcher: what it\n"
	"                       shares, whatever that is, and wait for it with --stay.\n"
	"                       The Mac's apps join it each time the Mac is connected\n"
	"      --label NAME     show this beside a paired Mac (--menu --socket PATH)\n"
	"      --paired         a socket set up by qoo-door. Quit when it is unpaired\n"
	"  -c, --command KEY    which key is Command: alt (default), super or ctrl\n"
	"  -s, --scale N        pixels for each point, 0.5 to 4 (else as many as the\n"
	"                       screen has where the window is)\n"
	"  -p, --program PATH   where the host is on the Mac, if ssh does not find\n"
	"                       qoo-mac-host there: from /, or from your home folder\n"
	"                       (a name without a / is looked for as a command)\n"
	"      --socket PATH    a socket on this machine instead of ssh\n"
	"      --stay           while nothing is shared at the Mac, or when that is\n"
	"                       stopped there, wait ten minutes for it to be started\n"
	"      --notify         say what goes wrong in a notification, too: for a\n"
	"                       start without a terminal, as from the launcher\n"
	"  -h, --help\n"
	"      --version\n"
	"\n"
	"~/.config/qoo/mac.ssh, if it is there, is read by ssh in place of its own\n"
	"settings: how to get to the Mac is then kept with those of qoo.\n";

/* Where this program is, for a launcher to start. */
static const char *ourselves(void) {
	static char path[1024];
	ssize_t length = readlink("/proc/self/exe", path, sizeof(path) - 1);
	path[length > 0 ? length : 0] = '\0';
	return length > 0 ? path : "qoo-mac";
}

/* The door of this Mac is ours, or whoever has it did what was asked and said
 * what to exit with (`*status`). NULL and a negative status: neither, which is
 * no reason not to go on. */
static struct door *door_or_status(struct viewer *viewer, const char *mac,
		const struct request *request, int *status) {
	*status = -1;
	for (int i = 0; i < DOOR_TRIES; i++) {
		struct door *door = door_open(viewer->loop, mac, &order_door, viewer);
		if (door || errno) {
			return door;
		}
		*status = door_hand_over(mac, request);
		if (*status >= 0) {
			return NULL;
		}
		usleep(100000);
	}
	return NULL;
}

int main(int argc, char *argv[]) {
	struct viewer viewer = { .command = COMMAND_ALT,
		.linger = LINGER_SECONDS, .enough = AWAY_SECONDS, .program = "qoo-mac-host",
		.said = { .capture = true, .input = WIRE_INPUT_ALLOWED } }; // (as it should be)
	struct request request = { .kind = REQUEST_OPEN };
	const char *words[12] = { ourselves() }; // to start us again
	int nwords = 1;
	bool no_launcher = false, menu = false, notify = false;
	const char *label = NULL;
	enum { SOCKET = 256, VERSION, NO_LAUNCHER, MENU, LABEL, PAIRED, NOTIFY, STAY };
	static const struct option options[] = {
		{ "list", no_argument, NULL, 'l' },
		{ "launcher", no_argument, NULL, 'L' },
		{ "no-launcher", no_argument, NULL, NO_LAUNCHER },
		{ "menu", no_argument, NULL, MENU },
		{ "label", required_argument, NULL, LABEL },
		{ "paired", no_argument, NULL, PAIRED },
		{ "command", required_argument, NULL, 'c' },
		{ "notify", no_argument, NULL, NOTIFY },
		{ "program", required_argument, NULL, 'p' },
		{ "scale", required_argument, NULL, 's' },
		{ "socket", required_argument, NULL, SOCKET },
		{ "stay", no_argument, NULL, STAY },
		{ "help", no_argument, NULL, 'h' },
		{ "version", no_argument, NULL, VERSION },
		{ 0 },
	};
	int option;
	while ((option = getopt_long(argc, argv, "lLc:p:s:h", options, NULL)) != -1) {
		char *end;
		switch (option) {
		case 'l':
			request.kind = REQUEST_LIST;
			break;
		case 'L':
			request.kind = REQUEST_LAUNCHER;
			break;
		case NO_LAUNCHER:
			no_launcher = true;
			break;
		case MENU:
			menu = viewer.stay = true;
			break;
		case LABEL:
			label = optarg;
			break;
		case PAIRED:
			viewer.paired = true;
			break;
		case NOTIFY:
			notify = true;
			break;
		case 'c':
			if (!command_key_from_name(optarg, &viewer.command)) {
				fprintf(stderr, "qoo-mac: --command is alt, super or ctrl\n");
				return 2;
			}
			break;
		case 'p':
			viewer.program = optarg;
			break;
		case 's':
			viewer.scale = strtod(optarg, &end);
			if (*end || !(viewer.scale >= 0.5 && viewer.scale <= 4)) {
				fprintf(stderr, "qoo-mac: --scale is a number from 0.5 to 4\n");
				return 2;
			}
			break;
		case SOCKET:
			viewer.socket = optarg;
			break;
		case STAY:
			viewer.stay = true;
			break;
		case VERSION:
			puts("qoo-mac " QOO_VERSION);
			return 0;
		case 'h':
			fputs(USAGE, stdout);
			return 0;
		default:
			fputs(USAGE, stderr);
			return 2;
		}
	}
	/* (A name that looks like an option would be one to ssh.) */
	viewer.mac = viewer.socket || optind == argc ? NULL : argv[optind++];
	int names = argc - optind;
	if ((!viewer.socket && (!viewer.mac || viewer.mac[0] == '-')) ||
			(names && (request.kind == REQUEST_LIST || no_launcher || menu)) ||
			(label && (!menu || !viewer.socket || !*label || strlen(label) > 512)) ||
			(viewer.paired && !viewer.socket) ||
			(menu && (no_launcher || request.kind != REQUEST_OPEN))) {
		fputs(USAGE, stderr);
		return 2;
	}
	const char *whose = viewer.socket ? viewer.socket : viewer.mac;
	if (notify) {
		say_with_notifications(viewer.mac);
	}
	if (no_launcher) {
		int lock = launcher_lock(false, stderr);
		if (lock < 0 && errno != ENOENT) return 1;
		int gone = lock < 0 ? 0 : launcher_sweep(whose, NULL, NULL);
		printf("%d app%s of %s taken out of the launcher\n", gone,
			gone == 1 ? "" : "s", whose);
		if (lock >= 0) {
			launcher_drop_mac(whose);
			close(lock);
		}
		return 0;
	}
	for (int i = 0; i < names; i++) {
		if (!request_add(&request, argv[optind + i])) {
			fprintf(stderr, "qoo-mac: that is too many apps\n");
			return 2;
		}
	}
	/* (Ours alone: nothing that we start is to use it too.) */
	const char *token = getenv("XDG_ACTIVATION_TOKEN");
	request.token = strdup(token ? token : "");
	unsetenv("XDG_ACTIVATION_TOKEN");
	unsetenv("DESKTOP_STARTUP_ID");
	const char *linger = getenv("QOO_MAC_LINGER"); // (for the tests)
	if (linger && atoi(linger) > 0) {
		viewer.linger = atoi(linger);
	}
	const char *away = getenv("QOO_MAC_AWAY"); // (for the tests, too)
	if (away && atoi(away) > 0) {
		viewer.enough = atoi(away);
	}
	char scale[32];
	snprintf(scale, sizeof(scale), "--scale=%g", viewer.scale);
	const char *option_words[] = {
		"--notify", // (nobody would see what we say)
		viewer.stay ? "--stay" : NULL,
		viewer.paired || label ? "--paired" : NULL,
		viewer.command == COMMAND_SUPER ? "--command=super" :
			viewer.command == COMMAND_CTRL ? "--command=ctrl" : NULL,
		viewer.scale > 0 ? scale : NULL,
		strcmp(viewer.program, "qoo-mac-host") ? "--program" : NULL,
		strcmp(viewer.program, "qoo-mac-host") ? viewer.program : NULL,
		viewer.socket ? "--socket" : NULL, whose,
	};
	for (size_t i = 0; i < sizeof(option_words) / sizeof(option_words[0]); i++) {
		if (option_words[i]) {
			words[nwords++] = option_words[i];
		}
	}
	viewer.launcher = (struct launcher){ .mac = whose, .words = words };
	if ((menu || request.kind == REQUEST_LAUNCHER) &&
			!launcher_possible(&viewer.launcher, stderr)) {
		request_free(&request);
		return 1;
	}
	if (menu) {
		int lock = launcher_lock(true, stderr);
		bool good = lock >= 0 && launcher_add_mac(&viewer.launcher, label, stderr);
		if (lock >= 0) close(lock);
		if (good) {
			printf("\"Mac windows\" is in the launcher, for %s\n", whose);
		}
		request_free(&request);
		return !good;
	}
	viewer.quiet = request.kind != REQUEST_OPEN;

	wl_list_init(&viewer.apps);
	wl_list_init(&viewer.orders);
	wl_list_init(&viewer.instances);
	viewer.loop = wl_event_loop_create();
	viewer.wake_fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	struct wl_event_source *sources[] = {
		wl_event_loop_add_fd(viewer.loop, viewer.wake_fd, WL_EVENT_READABLE,
			on_wake, &viewer),
		wl_event_loop_add_signal(viewer.loop, SIGINT, on_signal, &viewer),
		wl_event_loop_add_signal(viewer.loop, SIGTERM, on_signal, &viewer),
		clock_timer = wl_event_loop_add_timer(viewer.loop, on_second, &viewer),
	};
	signal(SIGPIPE, SIG_IGN);
	wl_event_source_timer_update(clock_timer, 1000);

	/* Who only wants to know something need not be the one the next asks. */
	int status = viewer.quiet ? door_hand_over(whose, &request) : -1;
	if (!viewer.quiet) {
		viewer.door = door_or_status(&viewer, whose, &request, &status);
	}
	viewer.status = status >= 0 ? status : 0;
	viewer.done = status >= 0;
	if (viewer.done) {
		request_free(&request);
	} else {
		order_take(&viewer, &request, NULL);
	}

	if (!viewer.done && !reach(&viewer)) {
		say("cannot reach %s: %s", whose, strerror(errno));
		viewer.status = 1;
		viewer.done = true;
	}
	while (!viewer.done) {
		reach_tend(&viewer);
		struct instance *instance, *next;
		wl_list_for_each_safe(instance, next, &viewer.instances, link) {
			instance_tend(instance);
		}
		handoffs_tend(&viewer);
		wl_event_loop_dispatch_idle(viewer.loop);
		if (viewer.parted) {
			continue;
		}
		if (viewer.done || wl_event_loop_dispatch(viewer.loop, -1) < 0) {
			break;
		}
	}
	if (viewer.link) {
		link_bye(viewer.link, WIRE_BYE_DONE, "");
	}
	link_destroy(viewer.link);
	viewer.link = NULL; // (windows that close have nobody to tell)
	door_close(viewer.door);
	orders_forget(&viewer);
	forget_all(&viewer);
	handoffs_finish(&viewer);
	for (int i = 0; i < viewer.wanted_count; i++) {
		free(viewer.wanted[i].name);
		free(viewer.wanted[i].bundle);
	}
	free(viewer.wanted);
	for (size_t i = 0; i < sizeof(sources) / sizeof(sources[0]); i++) {
		wl_event_source_remove(sources[i]);
	}
	if (viewer.again) {
		wl_event_source_remove(viewer.again);
	}
	wl_event_loop_destroy(viewer.loop);
	close(viewer.wake_fd);
	return viewer.status;
}
