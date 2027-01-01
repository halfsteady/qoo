/*
 * Which mouse is whose.
 *
 * A mouse that moves gets a cursor of its own, so two people at one machine can each have
 * one (input.c). But one person can have two mice without knowing it:
 *   - The window that shows a virtual machine is a tablet to it, and a mouse as well. Which
 *     of them moves changes with a key or a click in that window.
 *   - A laptop has a touchpad, and often a stick between its keys.
 *   - A mouse that goes to sleep, or is on a switch between two machines, comes back as
 *     another device. After a change of virtual terminal all of them do.
 *   - A shortcut sends a mouse or a keyboard to a cursor that was not there before.
 * So what is part of the machine shares one cursor, whatever comes back goes to the cursor
 * it had, and for a mouse that is plugged in besides another one it is asked, once, whether
 * that is one more person. What is said is kept ("mouse.N" in the settings), and with it
 * how that mouse is set (mice.c). No cursor comes without a word about where it is from,
 * and a way to undo that.
 */
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <linux/input.h>
#include <wlr/backend/drm.h>
#include <wlr/backend/libinput.h>
#include <wlr/backend/session.h>

#include "shell.h"
#include "qoo.h"

#define KEPT_MOST 16 // mice of which it is known whose they are
#define PLUGS_MOST 64
#define LINGER_MS 10000 // a cursor waits that long for its mouse or keyboard
#define ASK_MS 120000

/* A mouse or a keyboard at this machine: one that is here, or was. */
struct qoo_plug {
	struct wl_list link; // the last to come is the first
	enum qoo_device_kind kind;
	char model[80]; // its maker's and its own number, and its name
	char at[64];    // where it is plugged in, which tells two of the same kind apart
	bool part;      // of the machine itself: nobody has plugged it in
	bool window;    // of the window in which another computer shows this machine
	bool passed_on; // what is done there, too, by way of a program here (tools/qoo-spice)
	bool made;      // by a program here, that or another
	bool radio;     // over Bluetooth
	uint32_t hand;  // mice with the same number are one person's (0: nobody has said)
	uint32_t serial; // of the cursor it had when it went
	char words[160]; // how it was set by somebody (mice.c), or ""
	struct qoo_device *device; // while it is here
	ino_t node;      // what stands for it in /sys until it goes, and for no other
};

#define HAND_PART 1 // whoever has what is part of the machine

static uint32_t hand_of(const struct qoo_plug *plug) {
	return plug->hand ? plug->hand : plug->part ? HAND_PART : 0;
}

/* ---- which one it is --------------------------------------------------- */

static void read_line(const char *dir, const char *name, char *text, size_t size) {
	char path[PATH_MAX + 32];
	snprintf(path, sizeof(path), "%s/%s", dir, name);
	FILE *file = fopen(path, "r");
	text[0] = '\0';
	if (file) {
		if (fgets(text, (int)size, file)) {
			text[strcspn(text, "\n")] = '\0';
		}
		fclose(file);
	}
}

/* Is it on a bus that nobody plugs anything into? */
static bool inside(unsigned bus) {
	return bus && bus != BUS_USB && bus != BUS_BLUETOOTH && bus != BUS_RS232 &&
		bus != BUS_GAMEPORT && bus != BUS_PARPORT;
}

#define SPICE_MAKER 0x716f // tools/qoo-spice

/* The makers of what a virtual machine has instead of hands: it comes from the window that
 * shows the machine. (QEMU, VirtualBox, VMware, Parallels, Apple.) */
static bool of_a_window(unsigned vendor, const char *name) {
	return vendor == 0x0627 || vendor == 0x80ee || vendor == 0x0e0f || vendor == 0x203a ||
		(vendor == 0x05ac && strstr(name, "Virtual USB")) || strstr(name, "VMware");
}

/* Or it is most likely from there, by its name. (And what runs in the machine for SPICE makes
 * one more tablet, as tools/qoo-spice does.) */
static bool imagined(unsigned vendor, const char *name) {
	return of_a_window(vendor, name) || vendor == SPICE_MAKER ||
		strcasestr(name, "virtual") || strcasestr(name, "spice vdagent");
}

/* Has a program on this machine made it (/dev/uinput, /dev/uhid)? Then it can call itself
 * whatever it likes. (Bluetooth's mice come that way as well.) */
static bool made_here(const char *dir) {
	char path[PATH_MAX];
	return !realpath(dir, path) || !strncmp(path, "/sys/devices/virtual/", 21);
}

/* A USB port says whether what is in it can be taken out, if the machine's maker did. And
 * what a program has made (/dev/uinput) is in no port at all. */
static bool built_in(const char *dir) {
	char path[PATH_MAX], said[16];
	if (!realpath(dir, path)) {
		return false;
	} else if (!strncmp(path, "/sys/devices/virtual/input/", 27)) {
		return true;
	}
	for (char *end; (end = strrchr(path, '/')) && end - path > 12; *end = '\0') { // (/sys/devices)
		read_line(path, "removable", said, sizeof(said));
		if (said[0]) {
			return !strcmp(said, "fixed");
		}
	}
	return false;
}

static void identify(struct qoo_plug *plug, unsigned bus, unsigned vendor, unsigned product,
		const char *at, const char *name, bool made) {
	snprintf(plug->model, sizeof(plug->model), "%04x:%04x:%s", vendor, product, name);
	snprintf(plug->at, sizeof(plug->at), "%s", at);
	for (char *p = plug->model; *p; p++) { // (what is between two parts of a setting)
		*p = *p == '|' ? ' ' : *p;
	}
	for (char *p = plug->at; *p; p++) {
		*p = *p == '|' ? ' ' : *p;
	}
	plug->part = inside(bus) || imagined(vendor, name);
	/* (These two are for who is to share a clipboard with another computer, so they are to be
	 * certain. "Virtual" in a name is not enough: a laptop has "Intel Virtual Buttons".) */
	plug->window = !made && of_a_window(vendor, name);
	plug->passed_on = made && vendor == SPICE_MAKER;
	plug->radio = bus == BUS_BLUETOOTH;
	plug->made = made && !plug->radio; // (a program passes those on, and there is a real one behind it)
}

/* For the tests, which have no devices: a program that connects as
 * "qoo-plug:BUS:VENDOR:PRODUCT:PORT:NAME" has that one in its hands. (In a port that begins
 * with "made" it is as if a program had made it.) */
static bool pretended(struct qoo_device *device, struct qoo_plug *plug) {
	struct sockaddr_un at = {0};
	socklen_t size = sizeof(at) - 1;
	unsigned bus, vendor, product;
	char port[64], name[64];
	return getenv("QOO_TEST_LOCAL_INPUT") && device->by && !device->guest &&
		!getpeername(wl_client_get_fd(device->by), (struct sockaddr *)&at, &size) &&
		at.sun_family == AF_UNIX && !at.sun_path[0] &&
		sscanf(at.sun_path + 1, "qoo-plug:%x:%x:%x:%63[^:]:%63[^\n]", &bus, &vendor, &product,
			port, name) == 5 && (identify(plug, bus, vendor, product, port, name,
			!strncmp(port, "made", 4)), true);
}

static ino_t node_of(const struct qoo_device *device) {
	struct stat is;
	char path[80];
	snprintf(path, sizeof(path), "/sys/class/input/%s/", libinput_device_get_sysname(
		wlr_libinput_get_device_handle(device->wlr_device)));
	return stat(path, &is) ? 0 : is.st_ino;
}

static bool found_out(struct qoo_device *device, struct qoo_plug *plug) {
	plug->kind = device->kind;
	if (!wlr_input_device_is_libinput(device->wlr_device)) {
		return pretended(device, plug);
	}
	struct libinput_device *its = wlr_libinput_get_device_handle(device->wlr_device);
	char dir[128], bus[16], at[64];
	snprintf(dir, sizeof(dir), "/sys/class/input/%s/device", libinput_device_get_sysname(its));
	read_line(dir, "id/bustype", bus, sizeof(bus));
	unsigned on = (unsigned)strtoul(bus, NULL, 16);
	/* (Over Bluetooth, "phys" is this machine's end of it.) */
	read_line(dir, on == BUS_BLUETOOTH ? "uniq" : "phys", at, sizeof(at));
	const char *name = device->wlr_device->name;
	identify(plug, on, libinput_device_get_id_vendor(its), libinput_device_get_id_product(its), at,
		name ? name : "", made_here(dir));
	plug->part = plug->part || built_in(dir);
	plug->node = node_of(device);
	return true;
}

/* ---- what is kept ------------------------------------------------------- */

static void hands_save(struct qoo_server *server) {
	int n = 0;
	char key[16], value[340];
	struct qoo_plug *plug;
	wl_list_for_each(plug, &server->plugs, link) {
		if ((plug->hand || plug->words[0]) && n < KEPT_MOST) {
			snprintf(key, sizeof(key), "mouse.%d", ++n);
			snprintf(value, sizeof(value), "%u|%s|%s%s%s", plug->hand, plug->model, plug->at,
				plug->words[0] ? "|" : "", plug->words);
			qoo_setting_put(server, key, value);
		}
	}
	while (n < KEPT_MOST) {
		snprintf(key, sizeof(key), "mouse.%d", ++n);
		qoo_setting_put(server, key, NULL);
	}
	qoo_settings_save(server);
}

void qoo_devices_init(struct qoo_server *server) {
	wl_list_init(&server->plugs);
	for (int i = 1; i <= KEPT_MOST; i++) {
		char key[16];
		snprintf(key, sizeof(key), "mouse.%d", i);
		const char *value = qoo_setting_get(server, key);
		struct qoo_plug *plug = value ? calloc(1, sizeof(*plug)) : NULL;
		if (!plug) {
			continue;
		}
		plug->kind = QOO_DEVICE_POINTER;
		/* (Where it is plugged in may be nothing, so this is no work for sscanf.) */
		char *copy = strdup(value), *rest = copy;
		const char *part[4] = {"", "", "", ""};
		for (int p = 0; p < 4 && rest; p++) {
			part[p] = strsep(&rest, "|");
		}
		plug->hand = (uint32_t)strtoul(part[0], NULL, 10);
		qoo_text_copy(plug->model, sizeof(plug->model), part[1]);
		qoo_text_copy(plug->at, sizeof(plug->at), part[2]);
		qoo_text_copy(plug->words, sizeof(plug->words), part[3]);
		free(copy);
		if (!plug->model[0]) {
			free(plug);
			continue;
		}
		wl_list_insert(server->plugs.prev, &plug->link);
	}
}

/* ---- coming and going --------------------------------------------------- */

static bool is_mouse(const struct qoo_device *device) {
	return device->plug && device->kind == QOO_DEVICE_POINTER;
}

/* A person's cursor at this machine's own screen: no guest's, and no program's. */
bool qoo_cursor_local(struct qoo_cursor *cursor) {
	return !cursor->guest && !cursor->own && !qoo_grant_dedicated(cursor->server, cursor);
}

/* Does another computer show this machine in a window? Not where qoo is a program among others,
 * and not on a machine with a screen of its own, whatever is part of that. A program that makes
 * itself a tablet does not make it so, not even with the name of ours. */
bool qoo_machine_shown(struct qoo_server *server) {
	struct qoo_plug *plug;
	wl_list_for_each(plug, &server->plugs, link) {
		if (plug->window) {
			return true;
		}
	}
	return false;
}

/* The cursor of whoever sits at that window. It is one person, with one clipboard there. If
 * their keyboard and their pointer are with different cursors here, it is the one that has the
 * keyboard: that is where they copy and paste. Until a key was pressed nobody has it, and
 * it is the one that has the pointer. While all of that is away, because another terminal is in
 * front, it is the one that had it. */
static struct qoo_cursor *window_cursor(struct qoo_server *server) {
	static const enum qoo_device_kind kinds[] = {QOO_DEVICE_KEYBOARD, QOO_DEVICE_POINTER};
	for (int i = 0; i < 4; i++) {
		bool here = i < 2;
		struct qoo_plug *plug;
		wl_list_for_each(plug, &server->plugs, link) {
			if (plug->kind != kinds[i % 2] || !(plug->window || plug->passed_on) ||
					here != (plug->device != NULL)) {
				continue;
			} else if (here && plug->device->cursor) {
				return plug->device->cursor;
			}
			struct qoo_cursor *cursor;
			wl_list_for_each(cursor, &server->cursors, link) {
				if (!here && plug->serial && cursor->serial == plug->serial) {
					return cursor;
				}
			}
		}
	}
	return NULL;
}

/* Is this one the mouse or the keyboard of that window itself? (What a program here passes
 * on from there is not: another program could make itself one like it.) */
bool qoo_device_of_window(const struct qoo_device *device) {
	return device && device->plug && device->plug->window && device->plug->device == device &&
		!device->guest && !device->shut && !device->synthetic;
}

/* Is it still plugged in? One that is pulled out lets go of all there is on it, as if somebody
 * had, and qoo hears that before it hears that it has gone. But by then the kernel has it no
 * more: it takes that away before it ends what qoo reads. */
bool qoo_device_there(const struct qoo_device *device) {
	if (!device->plug) {
		return false;
	} else if (!wlr_input_device_is_libinput(device->wlr_device)) {
		const char *dir = getenv("XDG_RUNTIME_DIR"); // (one that a test pretends to have)
		char path[PATH_MAX];
		snprintf(path, sizeof(path), "%s/qoo-pulled-out", dir ? dir : "");
		return access(path, F_OK);
	}
	return device->plug->node && node_of(device) == device->plug->node;
}

/* The mouse or the keyboard of that window which has this cursor do what it does now, and is
 * there. 0: it is no such thing. A program has it do that, or a guest, or nobody. */
uint32_t qoo_hand(struct qoo_cursor *cursor) {
	const struct qoo_device *device = cursor->server->acting;
	return qoo_device_of_window(device) && device->cursor == cursor && qoo_device_there(device) ?
		device->id : 0;
}

/* Is there one of those, this moment? (That there was one says enough for what is to come back
 * to somebody, and nothing of who is there now.) */
bool qoo_window_hands(struct qoo_server *server) {
	struct qoo_plug *plug;
	wl_list_for_each(plug, &server->plugs, link) {
		if (plug->window && plug->device) {
			return true;
		}
	}
	return false;
}

/* Is it theirs? While it is on loan it is the program's. */
bool qoo_cursor_at_machine(struct qoo_cursor *cursor) {
	return window_cursor(cursor->server) == cursor && qoo_cursor_local(cursor) &&
		!qoo_lent(cursor);
}

/* Does somebody who is known to be another person have a mouse on that cursor now? */
static bool taken(struct qoo_cursor *cursor, struct qoo_device *by) {
	struct qoo_device *other;
	wl_list_for_each(other, &cursor->server->devices, link) {
		if (is_mouse(by) && is_mouse(other) && other->cursor == cursor && hand_of(by->plug) &&
				hand_of(other->plug) && hand_of(by->plug) != hand_of(other->plug)) {
			return true;
		}
	}
	return false;
}

/* It is here. If it was before, it goes on where it was. */
void qoo_device_came(struct qoo_device *device) {
	struct qoo_server *server = device->server;
	struct qoo_plug is = {0}, *plug, *same = NULL;
	if (!found_out(device, &is)) {
		qoo_keyboard_lay(device);
		return;
	}
	wl_list_for_each(plug, &server->plugs, link) {
		if (plug->device || plug->kind != is.kind || strcmp(plug->model, is.model)) {
			continue;
		} else if (!strcmp(plug->at, is.at)) {
			same = plug;
			break;
		}
		same = same ? same : plug; // (in another port, then)
	}
	if (same) {
		wl_list_remove(&same->link);
		is.hand = same->hand;
		is.serial = same->serial;
		snprintf(is.words, sizeof(is.words), "%s", same->words);
	} else if (!(same = calloc(1, sizeof(*same)))) {
		return;
	}
	*same = is;
	same->device = device;
	device->plug = same;
	wl_list_insert(&server->plugs, &same->link);
	qoo_handoff_soon(server); // (whether anybody is at a window of another computer)
	qoo_mouse_came(device);
	qoo_keyboard_lay(device);

	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (same->serial && cursor->serial == same->serial && qoo_cursor_local(cursor)) {
			if (!taken(cursor, device)) {
				qoo_device_assign(device, cursor);
			}
			break;
		}
	}
	int most = PLUGS_MOST;
	struct qoo_plug *next;
	wl_list_for_each_safe(plug, next, &server->plugs, link) {
		if (--most < 0 && !plug->device) {
			wl_list_remove(&plug->link);
			free(plug);
		}
	}
}

static int linger_done(void *data) {
	struct qoo_cursor *cursor = data;
	struct qoo_server *server = cursor->server;
	if (cursor->persistent || qoo_cursor_has_devices(cursor)) {
		wl_event_source_remove(cursor->linger);
		cursor->linger = NULL;
	} else if (server->session && !server->session->active) {
		wl_event_source_timer_update(cursor->linger, LINGER_MS); // (another terminal is in front)
	} else {
		qoo_cursor_destroy(cursor);
	}
	return 0;
}

/* It has gone (from the list of them too). A cursor that nothing else moves does not go with
 * it at once: true if that waits for it to come back. */
bool qoo_device_went(struct qoo_device *device) {
	struct qoo_plug *plug = device->plug;
	struct qoo_cursor *cursor = device->cursor;
	if (!plug) {
		return false;
	}
	plug->device = NULL;
	qoo_handoff_soon(device->server);
	plug->serial = cursor ? cursor->serial : plug->serial;
	if (!cursor || cursor->persistent || qoo_cursor_has_devices(cursor)) {
		return false;
	} else if (!cursor->linger) {
		cursor->linger = wl_event_loop_add_timer(device->server->loop, linger_done, cursor);
	}
	const char *ms = getenv("QOO_LINGER_MS"); // (for the tests)
	return cursor->linger && !wl_event_source_timer_update(cursor->linger,
		ms && atoi(ms) > 0 ? atoi(ms) : LINGER_MS);
}

/* ---- where it points ---------------------------------------------------- */

/* A tablet is a picture of one screen, and a virtual machine's is the window that shows it: the
 * screen that it is named for (by udev, WL_OUTPUT), or else this machine's first. */
static struct qoo_output *pictured(struct qoo_server *server, const char *name) {
	struct qoo_output *output, *to = NULL;
	wl_list_for_each_reverse(output, &server->outputs, link) { // (the first is the last)
		if (output->going || wlr_box_empty(&output->box)) {
			continue;
		} else if (name && !strcmp(name, output->wlr_output->name)) {
			return output;
		} else if (!to || (wlr_output_is_drm(output->wlr_output) && !wlr_output_is_drm(to->wlr_output))) {
			to = output;
		}
	}
	return to;
}

/* Left to itself it would be spread over all screens together, and with one more of them
 * (one that somebody only looks at, say) the pointer would not be under the hand. */
void qoo_device_map(struct qoo_device *device) {
	if (!device->plug || !device->absolute || !device->cursor) {
		return;
	}
	struct qoo_output *to = pictured(device->server,
		wlr_pointer_from_input_device(device->wlr_device)->output_name);
	wlr_cursor_map_input_to_output(device->cursor->wlr_cursor, device->wlr_device,
		to ? to->wlr_output : NULL);
}

/* The screen that the pointer of tools/qoo-spice is on, or NULL. */
struct qoo_output *qoo_machine_output(struct qoo_server *server) {
	const char *name = NULL;
	struct qoo_plug *plug;
	wl_list_for_each(plug, &server->plugs, link) {
		if (plug->passed_on && plug->device && plug->kind == QOO_DEVICE_POINTER) {
			name = wlr_pointer_from_input_device(plug->device->wlr_device)->output_name;
		}
	}
	return pictured(server, name);
}

/* The screens are others now, or elsewhere. */
void qoo_devices_map(struct qoo_server *server) {
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		qoo_device_map(device);
	}
	qoo_cliplink_screens(server);
}

/* It has said where it is, and not how far it has gone. */
void qoo_device_absolute(struct qoo_device *device) {
	if (device && !device->absolute) {
		device->absolute = true;
		qoo_device_map(device);
		qoo_cliplink_screens(device->server);
	}
}

/* ---- whose it is -------------------------------------------------------- */

/* The cursor of whoever has this mouse too, if they are using another. */
struct qoo_cursor *qoo_device_shares(struct qoo_device *device) {
	uint32_t hand = is_mouse(device) ? hand_of(device->plug) : 0;
	struct qoo_device *other;
	wl_list_for_each(other, &device->server->devices, link) {
		if (hand && other != device && other->cursor && is_mouse(other) &&
				hand_of(other->plug) == hand) {
			return other->cursor;
		}
	}
	return NULL;
}

/* What moves one cursor now is one person's, and what moves another is somebody else's:
 * somebody has said so. */
void qoo_devices_settle(struct qoo_server *server) {
	struct qoo_device *device, *before;
	bool changed = false;
	if (server->shared_pointer) {
		return; // (all of them move the first one, whoever has them)
	}
	wl_list_for_each(device, &server->devices, link) {
		if (!is_mouse(device) || !device->cursor) {
			continue;
		}
		uint32_t hand = hand_of(device->plug), theirs = 0;
		wl_list_for_each(before, &server->devices, link) {
			if (before == device) {
				break;
			} else if (!is_mouse(before) || !before->cursor) {
				continue;
			} else if (before->cursor == device->cursor) {
				theirs = hand_of(before->plug);
			} else if (hand_of(before->plug) == hand) {
				hand = 0;
			}
		}
		hand = theirs ? theirs : hand;
		struct qoo_plug *plug;
		for (uint32_t n = HAND_PART + 1; !hand; n++) {
			bool taken = false;
			wl_list_for_each(plug, &server->plugs, link) {
				taken = taken || plug->hand == n;
			}
			hand = taken ? 0 : n;
		}
		if (hand != hand_of(device->plug)) {
			device->plug->hand = hand;
			changed = true;
		}
	}
	if (changed) {
		hands_save(server);
	}
}

/* The mice and keyboards of `from` are `to`'s from now on, and, if that is meant, what it has
 * opened. (A cursor that nothing moves any more goes, unless it is to stay.) */
void qoo_devices_give(struct qoo_cursor *from, struct qoo_cursor *to, bool windows) {
	struct qoo_server *server = from->server;
	struct qoo_toplevel *window;
	uint32_t whose = windows ? from->who->id : 0, serial = from->serial;
	qoo_access_before(server);
	wl_list_for_each(window, &server->toplevels, link) {
		if (whose && window->opened_by == whose) {
			qoo_window_opened(window, to->who->id, whose);
			qoo_toplevel_redraw(window);
		}
	}
	qoo_access_after(server);
	struct qoo_device *device;
again: // (`from` may have gone with the one before, and the keyboard of its programs with it)
	wl_list_for_each(device, &server->devices, link) {
		if (!device->synthetic && !device->guest && device->cursor &&
				device->cursor->serial == serial) {
			qoo_device_assign(device, to);
			goto again;
		}
	}
}

/* What it is called, to be read by people. */
const char *qoo_device_called(struct qoo_device *device) {
	const char *name = device->plug && !wlr_input_device_is_libinput(device->wlr_device) ?
		device->plug->model + 10 : device->wlr_device->name;
	size_t maker = name ? strcspn(name, " ") : 0;
	if (maker && name[maker] && !strncmp(name + maker + 1, name, maker + 1)) {
		name += maker + 1; // ("QEMU QEMU USB Mouse")
	}
	return name && name[0] ? name : device->kind == QOO_DEVICE_KEYBOARD ? "A keyboard" : "A mouse";
}

/* Where it is from, for whoever asks which one it is. */
const char *qoo_device_where(const struct qoo_device *device) {
	const struct qoo_plug *plug = device->plug;
	if (device->synthetic) {
		return "It told qoo to press that";
	} else if (!plug) {
		return device->by ? "From a program connected to qoo, like a browser" :
			"From the window that qoo is in";
	}
	return plug->passed_on ? "Made by a program here, for the window that shows this machine" :
		plug->made ? "Made by a program on this machine" :
		plug->window ? "Plugged in by the window that shows this machine" :
		plug->radio ? "Connected to this machine by Bluetooth" :
		plug->part ? "Part of this machine" : "Plugged in to this machine";
}

/* Is that one of a test's? */
bool qoo_device_pretended(const struct qoo_device *device) {
	return device->plug && device->virtual_device;
}

/* Does it come from the window that shows this machine on another? */
bool qoo_device_imagined(const struct qoo_device *device) {
	return device->plug && imagined((unsigned)strtoul(device->plug->model, NULL, 16),
		device->plug->model + 10);
}

const char *qoo_device_words(const struct qoo_device *device) {
	return device->plug ? device->plug->words : "";
}

/* From now on, and the next time that it comes. */
void qoo_device_say(struct qoo_device *device, const char *words) {
	if (device->plug) {
		qoo_text_copy(device->plug->words, sizeof(device->plug->words), words);
		hands_save(device->server);
	}
}

/* ---- one more person? ---------------------------------------------------- */

/* A mouse has got a cursor of its own because another one has the first. Unless it is known
 * whose they are, say so, and how to undo it. */
void qoo_device_ask(struct qoo_device *device, struct qoo_cursor *cursor) {
	struct qoo_server *server = device->server;
	struct qoo_device *other;
	bool known = true, besides = false;
	wl_list_for_each(other, &server->devices, link) {
		if (is_mouse(other) && (other == device || other->cursor)) {
			besides = besides || other != device;
			known = known && hand_of(other->plug);
		}
	}
	if (!is_mouse(device) || !besides || known) {
		return;
	}
	char body[300];
	snprintf(body, sizeof(body), "%.80s has moved, and has a pointer of its own now: %s. If it is "
		"yours as well, it can move the pointer you have.", qoo_device_called(device),
		qoo_cursor_called(cursor));
	cursor->question = qoo_notify_ask(server, qoo_cursor_called(cursor), "Somebody else’s",
		"It is mine", "A second mouse: is it yours too?", body, ASK_MS);
}

/* A shortcut has sent it to a cursor that was only made for it. For whoever did not mean
 * that, say what has happened, with a way back: a button, and the keys, if there are any
 * (`undo`, a sentence). */
void qoo_device_sent(struct qoo_device *device, struct qoo_cursor *from, const char *undo) {
	struct qoo_server *server = device->server;
	struct qoo_cursor *to = device->cursor;
	bool keys = device->kind == QOO_DEVICE_KEYBOARD;
	char body[300];
	snprintf(body, sizeof(body), "A shortcut has sent it to a new pointer: %s. %s%s%s",
		qoo_cursor_called(to), keys ? "What you type goes there now." :
		"The other one stays where it is.", undo[0] ? " " : "", undo);
	to->came_from = from->serial;
	to->question = qoo_notify_ask(server, qoo_cursor_called(to), "Leave it so", "Put it back",
		keys ? "The keyboard has moved" : "The mouse has moved", body, ASK_MS);
}

struct joining {
	struct qoo_server *server;
	uint32_t from, to; // the serials of two cursors
};

static void join(void *data) {
	struct joining *joining = data;
	struct qoo_cursor *cursor, *from = NULL, *to = NULL;
	wl_list_for_each(cursor, &joining->server->cursors, link) {
		from = cursor->serial == joining->from ? cursor : from;
		to = cursor->serial == joining->to ? cursor : to;
	}
	if (from && to) {
		qoo_devices_give(from, to, true);
	}
	free(joining);
}

/* Somebody has answered. */
void qoo_device_answer(struct qoo_cursor *by, uint32_t toast, bool mine) {
	struct qoo_server *server = by->server;
	struct qoo_cursor *cursor, *asked = NULL, *to = NULL;
	wl_list_for_each(cursor, &server->cursors, link) {
		asked = toast && cursor->question == toast ? cursor : asked;
	}
	if (!asked) {
		return;
	}
	asked->question = 0; // (it puts itself away)
	if (!mine) {
		qoo_devices_settle(server);
		return;
	}
	/* It is the one of whoever says so, unless they have said it with the new one. */
	struct qoo_device *device;
	wl_list_for_each(device, &server->devices, link) {
		if (is_mouse(device) && device->cursor && device->cursor != asked && (!to ||
				device->cursor == by || (to != by && device->cursor->pointer_seq > to->pointer_seq))) {
			to = device->cursor;
		}
	}
	wl_list_for_each(cursor, &server->cursors, link) { // (or the one it was taken from)
		to = asked->came_from && cursor->serial == asked->came_from ? cursor : to;
	}
	struct joining *joining = to ? calloc(1, sizeof(*joining)) : NULL;
	if (joining) {
		*joining = (struct joining){server, asked->serial, to->serial};
		/* (Not yet: this is a click of the very cursor that goes, or can be.) */
		wl_event_loop_add_idle(server->loop, join, joining);
	}
}

/* Give this mouse a cursor to itself. */
struct qoo_cursor *qoo_device_alone(struct qoo_device *device) {
	struct qoo_cursor *cursor = qoo_cursor_create(device->server, NULL, NULL, false);
	cursor->pointer_seq = ++device->server->seq; // (as if it had just moved)
	qoo_device_assign(device, cursor);
	return cursor;
}

/* A cursor goes. */
void qoo_devices_cursor_gone(struct qoo_cursor *cursor) {
	if (cursor->linger) {
		wl_event_source_remove(cursor->linger);
		cursor->linger = NULL;
	}
	if (cursor->question) {
		uint32_t question = cursor->question;
		cursor->question = 0;
		qoo_notify_dismiss(cursor->server, question);
	}
}
