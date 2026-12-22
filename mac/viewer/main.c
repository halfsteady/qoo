#include <errno.h>
#include <getopt.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <unistd.h>

#include "viewer.h"

#define PING_MS 1000
#define PINGS_MISSED 8
#define LOGIN_SECONDS 120 // for ssh, which may be asking for a password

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

/* What the Mac says, for whoever reads this. */
static void quote(const char *before, struct wire_str text) {
	fprintf(stderr, "qoo-mac: %s", before);
	put_words(stderr, text.text, text.length);
	fputc('\n', stderr);
}

/* ---- what the host says ------------------------------------------------------ */

static void send_ping(struct viewer *viewer) {
	wire_put_u64(link_begin(viewer->link, WIRE_V_PING, 0), ++viewer->pings);
	link_send(viewer->link);
}

static bool met(struct viewer *viewer, struct wire_in body) {
	struct wire_hello hello;
	if (!wire_get_hello(body, &hello)) {
		return false;
	}
	if (hello.major != WIRE_MAJOR) {
		fprintf(stderr, "qoo-mac: the Mac speaks version %u of the protocol, "
			"this is version %u: update the older one\n", hello.major, WIRE_MAJOR);
		link_bye(viewer->link, WIRE_BYE_VERSION, "this is version 1");
		return false;
	}
	viewer->met = true;
	quote("connected to ", hello.program);
	if (!viewer->wanted_count && !viewer->list) {
		wire_put_u8(link_begin(viewer->link, WIRE_V_SHOW, 0), 1);
		link_send(viewer->link);
	}
	send_ping(viewer); // (answered after the list of its apps)
	return true;
}

static void say_status(const struct wire_status *status) {
	if (!status->capture) {
		fprintf(stderr, "qoo-mac: the Mac does not let its host see windows: allow "
			"it Screen Recording in System Settings, Privacy & Security\n");
	}
	if (status->input == WIRE_INPUT_NEVER) {
		fprintf(stderr, "qoo-mac: this is only for looking: the Mac's host does "
			"not type or click\n");
	} else if (status->input == WIRE_INPUT_FORBIDDEN) {
		fprintf(stderr, "qoo-mac: the Mac does not let its host type and click: "
			"allow it Accessibility in System Settings, Privacy & Security\n");
	}
	if (status->session) {
		fprintf(stderr, "qoo-mac: the Mac is %s\n",
			status->session == 1 ? "locked" : "asleep");
	}
}

static bool on_message(void *data, uint16_t kind, uint32_t id, struct wire_in body) {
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
		quote(text.length ? "the Mac says goodbye: " : "the Mac says goodbye", text);
		viewer->status = reason != WIRE_BYE_DONE;
		viewer->done = true;
		link_deafen(viewer->link);
		return true;
	}
	case WIRE_STATUS: {
		struct wire_status status;
		if (!wire_get_status(body, &status)) {
			return false;
		}
		say_status(&status);
		return true;
	}
	case WIRE_APP: {
		struct wire_app about;
		if (!id || !wire_get_app(body, &about) || !(app = app_know(viewer, id)) ||
				!keep(&app->bundle, about.bundle) || !keep(&app->name, about.name)) {
			return false;
		}
		app->running = about.running;
		if (viewer->listed) {
			app_listed_late(app);
		}
		return true;
	}
	case WIRE_APP_GONE:
		if ((app = app_by_id(viewer, id))) {
			app_destroy(app);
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
			/* (Own pictures: later. 34 is the last shape there is.) */
			instance->shape = pointer.shape <= 34 ? pointer.shape : 1;
			input_shape(instance->input);
		}
		return true;
	}
	case WIRE_NOTICE: {
		struct wire_notice_text notice;
		if (!wire_get_notice(body, &notice)) {
			return false;
		}
		quote("from the Mac: ", notice.text);
		return true;
	}
	case WIRE_RESULT: {
		struct wire_outcome outcome;
		if (!id || !wire_get_result(body, &outcome)) {
			return false;
		}
		if ((window = window_by_id(viewer, id))) {
			window_result(window, outcome.result);
		}
		return true;
	}
	case WIRE_PONG:
		viewer->pongs = wire_u64(&body);
		if (!body.bad && !viewer->listed) {
			viewer->listed = true;
			apps_listed(viewer);
		}
		return !body.bad;
	case WIRE_APP_ICON:
	case WIRE_CLIP:
	case WIRE_CLIP_GET:
	case WIRE_CLIP_DATA:
		return true; // later
	default:
		return kind & WIRE_MAY_SKIP;
	}
}

static void on_closed(void *data, const char *why) {
	struct viewer *viewer = data;
	fprintf(stderr, "qoo-mac: the connection to the Mac is over: %s\n", why);
	viewer->link = NULL;
	viewer->status = 1;
	viewer->done = true;
}

static const struct link_handler handler = { .message = on_message, .closed = on_closed };

static void say_hello(struct viewer *viewer) {
	struct wire_out *out = link_begin(viewer->link, WIRE_V_HELLO, 0);
	wire_put_u32(out, WIRE_MAGIC);
	wire_put_u16(out, WIRE_MAJOR);
	wire_put_u16(out, WIRE_MINOR);
	wire_put_str(out, "qoo-mac " QOO_VERSION);
	wire_put_f32(out, 0); // (the size of the screen: not known yet)
	wire_put_f32(out, 0);
	wire_put_f32(out, (float)viewer->scale);
	wire_put_u8(out, 1);
	wire_put_u8(out, WIRE_H264);
	link_send(viewer->link);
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

static struct wl_event_source *ping_timer;

static int on_ping(void *data) {
	struct viewer *viewer = data;
	if (viewer->link && viewer->met) {
		if (viewer->pings - viewer->pongs >= PINGS_MISSED) {
			link_destroy(viewer->link);
			on_closed(viewer, "the Mac does not answer");
			return 0;
		}
		send_ping(viewer);
	} else if (viewer->link && --viewer->patience <= 0) {
		link_destroy(viewer->link);
		on_closed(viewer, "nothing there speaks our language");
		return 0;
	}
	wl_event_source_timer_update(ping_timer, PING_MS);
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
	"run. Without one, the windows of every app are shown.\n"
	"\n"
	"  -l, --list           print the Mac's apps: name, bundle id, running or -\n"
	"  -c, --command KEY    which key is Command: alt (default), super or ctrl\n"
	"  -s, --scale N        pixels for each point, 0.5 to 4 (default 1)\n"
	"  -p, --program PATH   where the host is on the Mac, if ssh does not find\n"
	"                       qoo-mac-host there: from /, or from your home folder\n"
	"                       (a name without a / is looked for as a command)\n"
	"      --socket PATH    a socket on this machine instead of ssh\n"
	"  -h, --help\n"
	"      --version\n";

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

int main(int argc, char *argv[]) {
	struct viewer viewer = { .command = COMMAND_ALT, .scale = 1 };
	const char *socket = NULL;
	const char *program = "qoo-mac-host";
	enum { SOCKET = 256, VERSION };
	static const struct option options[] = {
		{ "list", no_argument, NULL, 'l' },
		{ "command", required_argument, NULL, 'c' },
		{ "program", required_argument, NULL, 'p' },
		{ "scale", required_argument, NULL, 's' },
		{ "socket", required_argument, NULL, SOCKET },
		{ "help", no_argument, NULL, 'h' },
		{ "version", no_argument, NULL, VERSION },
		{ 0 },
	};
	int option;
	while ((option = getopt_long(argc, argv, "lc:p:s:h", options, NULL)) != -1) {
		char *end;
		switch (option) {
		case 'l':
			viewer.list = true;
			break;
		case 'c':
			if (!command_key_from_name(optarg, &viewer.command)) {
				fprintf(stderr, "qoo-mac: --command is alt, super or ctrl\n");
				return 2;
			}
			break;
		case 'p':
			program = optarg;
			break;
		case 's':
			viewer.scale = strtod(optarg, &end);
			if (*end || !(viewer.scale >= 0.5 && viewer.scale <= 4)) {
				fprintf(stderr, "qoo-mac: --scale is a number from 0.5 to 4\n");
				return 2;
			}
			break;
		case SOCKET:
			socket = optarg;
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
	char *mac = socket || optind == argc ? NULL : argv[optind++];
	viewer.wanted_count = argc - optind;
	if ((!socket && (!mac || mac[0] == '-')) || (viewer.list && viewer.wanted_count)) {
		fputs(USAGE, stderr);
		return 2;
	}
	viewer.wanted = calloc((size_t)viewer.wanted_count + 1, sizeof(*viewer.wanted));
	if (!viewer.wanted) {
		return 1;
	}
	for (int i = 0; i < viewer.wanted_count; i++) {
		viewer.wanted[i].name = argv[optind + i];
	}

	wl_list_init(&viewer.apps);
	wl_list_init(&viewer.instances);
	viewer.loop = wl_event_loop_create();
	viewer.wake_fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	struct wl_event_source *sources[] = {
		wl_event_loop_add_fd(viewer.loop, viewer.wake_fd, WL_EVENT_READABLE,
			on_wake, &viewer),
		wl_event_loop_add_signal(viewer.loop, SIGINT, on_signal, &viewer),
		wl_event_loop_add_signal(viewer.loop, SIGTERM, on_signal, &viewer),
		ping_timer = wl_event_loop_add_timer(viewer.loop, on_ping, &viewer),
	};
	signal(SIGPIPE, SIG_IGN);
	wl_event_source_timer_update(ping_timer, PING_MS);

	if (socket) {
		viewer.patience = PINGS_MISSED;
		viewer.link = link_to_socket(viewer.loop, socket, &handler, &viewer);
	} else {
		char *word = shell_word(program);
		char *ssh[] = { "ssh", "-T", "-o", "ServerAliveInterval=5", "--",
			mac, word, "--stdio", NULL };
		viewer.patience = LOGIN_SECONDS;
		viewer.link = word ? link_to_program(viewer.loop, ssh, &handler, &viewer) : NULL;
		free(word);
	}
	if (!viewer.link) {
		fprintf(stderr, "qoo-mac: cannot reach %s: %s\n",
			socket ? socket : mac, strerror(errno));
		free(viewer.wanted);
		return 1;
	}
	say_hello(&viewer);
	while (!viewer.done) {
		struct instance *instance, *next;
		wl_list_for_each_safe(instance, next, &viewer.instances, link) {
			instance_tend(instance);
		}
		wl_event_loop_dispatch_idle(viewer.loop);
		if (viewer.done || wl_event_loop_dispatch(viewer.loop, -1) < 0) {
			break;
		}
	}
	if (viewer.link) {
		link_bye(viewer.link, WIRE_BYE_DONE, "");
	}
	link_destroy(viewer.link);
	viewer.link = NULL; // (windows that close have nobody to tell)
	forget_all(&viewer);
	for (int i = 0; i < viewer.wanted_count; i++) {
		free(viewer.wanted[i].bundle);
	}
	free(viewer.wanted);
	for (size_t i = 0; i < sizeof(sources) / sizeof(sources[0]); i++) {
		wl_event_source_remove(sources[i]);
	}
	wl_event_loop_destroy(viewer.loop);
	close(viewer.wake_fd);
	return viewer.status;
}
