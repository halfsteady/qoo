/*
 * Switching the computer off, or having it start again: asked of logind, the
 * way it lends qoo the screen. It is offered only where qoo runs on the
 * machine's own screen and logind says that this session may, and nothing here
 * waits for an answer: what logind said last is what counts. How bright that
 * screen is, is logind's to change as well.
 */
#include <poll.h>
#include <stdlib.h>
#include <string.h>

#include "shell.h"

#ifdef HAVE_SDBUS
#include <systemd/sd-bus.h>

#define LOGIND "org.freedesktop.login1", "/org/freedesktop/login1", \
	"org.freedesktop.login1.Manager"

static const char *const ways[QOO_POWERS] = {"PowerOff", "Reboot"};
static const char *const may[QOO_POWERS] = {"CanPowerOff", "CanReboot"};

static struct {
	struct qoo_server *server;
	sd_bus *bus;
	struct wl_event_source *source;
	char *address; // (for the tests: a logind that only says it does it)
	bool can[QOO_POWERS];
	bool asked;    // it has been told to, and has not answered
	uint32_t by;   // whose doing that is
	/* How bright it is to be: one thing at a time, whatever a key that is held says. */
	char light[128];
	int brightness;
	bool lighting, again; // it has been told, and is to be told once more
} power;

static void power_close(void) {
	if (power.source) wl_event_source_remove(power.source);
	power.source = NULL;
	if (power.bus) {
		sd_bus_close(power.bus);
		sd_bus_unref(power.bus);
	}
	power.bus = NULL;
	if (power.asked) qoo_exit_power_done(power.server, false);
	power.asked = power.lighting = power.again = false;
	memset(power.can, 0, sizeof(power.can));
}

static int power_ready(int fd, uint32_t mask, void *data) {
	int r;
	while ((r = sd_bus_process(power.bus, NULL)) > 0) {
	}
	/* (What does not go out at once is sent when there is room: a system bus that hangs
	 * must not have everybody's screen hang with it.) */
	int events = r < 0 ? r : sd_bus_get_events(power.bus);
	if (events < 0 || (mask & (WL_EVENT_HANGUP | WL_EVENT_ERROR))) {
		power_close();
		return 0;
	}
	wl_event_source_fd_update(power.source, WL_EVENT_READABLE |
		(events & POLLOUT ? WL_EVENT_WRITABLE : 0));
	return 0;
}

static int heard_can(sd_bus_message *m, void *data, sd_bus_error *e) {
	const char *word = NULL;
	/* ("challenge" is a password, asked for by a program that is not there.) */
	*(bool *)data = !sd_bus_message_is_method_error(m, NULL) &&
		sd_bus_message_read(m, "s", &word) > 0 && !strcmp(word, "yes");
	return 0;
}

static int heard_done(sd_bus_message *m, void *data, sd_bus_error *e) {
	struct qoo_server *server = power.server;
	const sd_bus_error *error = sd_bus_message_get_error(m);
	power.asked = false;
	qoo_exit_power_done(server, !error);
	if (error) {
		wlr_log(WLR_ERROR, "logind: %s", error->message ? error->message : error->name);
		qoo_notify_show(server, qoo_cursor_by_id(server, power.by), data ?
			"This computer was not restarted" : "This computer was not shut down",
			error->message ? error->message : "The system refused.");
	}
	return 0;
}

static void say_brightness(void);

static int heard_brightness(sd_bus_message *m, void *data, sd_bus_error *e) {
	const sd_bus_error *error = sd_bus_message_get_error(m);
	power.lighting = false;
	if (error) {
		wlr_log(WLR_INFO, "logind: %s", error->message ? error->message : error->name);
	}
	if (power.again) say_brightness();
	return 0;
}

static void say_brightness(void) {
	power.again = false;
	power.lighting = sd_bus_call_method_async(power.bus, NULL, "org.freedesktop.login1",
		"/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
		"SetBrightness", heard_brightness, NULL, "ssu", "backlight", power.light,
		(uint32_t)power.brightness) >= 0;
}

static bool power_open(void) {
	int r;
	if (power.bus) {
		return true;
	} else if (power.address) {
		r = sd_bus_new(&power.bus);
		if (r >= 0) r = sd_bus_set_address(power.bus, power.address);
		if (r >= 0) r = sd_bus_set_bus_client(power.bus, true);
		if (r >= 0) r = sd_bus_start(power.bus);
	} else {
		r = sd_bus_open_system(&power.bus);
	}
	if (r < 0) {
		wlr_log(WLR_INFO, "logind: cannot reach the system bus (%s)", strerror(-r));
		power_close();
		return false;
	}
	power.source = wl_event_loop_add_fd(power.server->loop, sd_bus_get_fd(power.bus),
		WL_EVENT_READABLE, power_ready, NULL);
	return true;
}

/* Others may have logged in since, or have something running that must not be cut short. */
void qoo_power_look(struct qoo_server *server) {
	if (!power.server || !power_open()) {
		return;
	}
	for (int i = 0; i < QOO_POWERS; i++) {
		sd_bus_call_method_async(power.bus, NULL, LOGIND, may[i], heard_can, &power.can[i], NULL);
	}
	power_ready(-1, 0, NULL);
}

bool qoo_power_can(struct qoo_server *server, enum qoo_power what) {
	return power.bus && power.can[what];
}

void qoo_power_do(struct qoo_cursor *by, enum qoo_power what) {
	if (!qoo_power_can(by->server, what) || power.asked) {
		qoo_exit_power_done(by->server, false);
		return;
	}
	power.by = by->id;
	power.asked = sd_bus_call_method_async(power.bus, NULL, LOGIND, ways[what], heard_done,
		what == QOO_REBOOT ? &power : NULL, "b", 0) >= 0;
	if (!power.asked) qoo_exit_power_done(by->server, false);
	power_ready(-1, 0, NULL);
}

/* Is there a screen here that can be brighter or darker? */
bool qoo_power_lights(struct qoo_server *server) {
	char name[sizeof(power.light)];
	int now, most;
	return power.server && qoo_backlight(name, sizeof(name), &now, &most);
}

/* A step brighter or darker, in percent. Returns how bright it is then, or -1: there is
 * nothing here that could be. It never goes dark altogether: nobody could see how to get it
 * back. */
int qoo_power_brightness(struct qoo_server *server, int by) {
	char name[sizeof(power.light)];
	int now, most;
	if (!power.server || !qoo_backlight(name, sizeof(name), &now, &most) || !power_open()) {
		return -1;
	}
	if (power.lighting && !strcmp(name, power.light)) {
		now = power.brightness; // (it is on its way there)
	}
	int percent = (int)(((int64_t)now * 100 + most / 2) / most);
	percent = by > 0 ? (percent / by + 1) * by : (percent - 1) / -by * -by;
	percent = percent < 1 ? 1 : percent > 100 ? 100 : percent;
	int to = (int)((int64_t)most * percent / 100);
	if (to == now && percent < 100 && percent > 1) { // (some have only a few steps)
		to += by > 0 ? 1 : -1;
	}
	power.brightness = to < 1 ? 1 : to;
	snprintf(power.light, sizeof(power.light), "%s", name);
	if (power.lighting) {
		power.again = true;
	} else {
		say_brightness();
		power_ready(-1, 0, NULL);
	}
	return (int)(((int64_t)power.brightness * 100 + most / 2) / most);
}

void qoo_power_init(struct qoo_server *server) {
	const char *address = getenv("QOO_TEST_POWER");
	if (address && address[0]) {
		power.address = strdup(address);
		unsetenv("QOO_TEST_POWER");
	} else if (!server->session) {
		return; // (a window on another desktop, or no screen at all)
	}
	power.server = server;
	qoo_power_look(server);
}

void qoo_power_finish(void) {
	power_close();
}
#else
void qoo_power_look(struct qoo_server *server) {
}

bool qoo_power_can(struct qoo_server *server, enum qoo_power what) {
	return false;
}

void qoo_power_do(struct qoo_cursor *by, enum qoo_power what) {
}

bool qoo_power_lights(struct qoo_server *server) {
	return false;
}

int qoo_power_brightness(struct qoo_server *server, int by) {
	return -1;
}

void qoo_power_init(struct qoo_server *server) {
}

void qoo_power_finish(void) {
}
#endif
