/*
 * How a mouse or a touchpad moves, scrolls and clicks.
 *
 * libinput does most of it, and says of each device which of it that one has. What somebody
 * has chosen is kept with the device (devices.c), in words: "speed 0.5 natural on". Of what
 * nobody has said anything it is as libinput has it, but for a touchpad: that scrolls the way
 * the fingers go, as on a Mac, and a tap is a click.
 *
 * How far a turn of the wheel goes is the one thing that libinput leaves to us.
 *
 * Only what is plugged in here can be set. The pointer of somebody who looks from elsewhere
 * comes from a mouse there, and has been through all of this once already.
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/backend/libinput.h>
#include <wlr/types/wlr_pointer.h>

#include "shell.h"
#include "qoo.h"

enum knob { SPEED, ACCELERATION, NATURAL, LEFT, MIDDLE, TAP, CLICK, TYPING, SCROLL, KNOBS };
_Static_assert(KNOBS == QOO_KNOBS, "a place for each of them");

static const struct {
	const char *word;
	double least, most;     // a number between these, or
	const char *off, *on;   // one of two words
} knobs[KNOBS] = {
	[SPEED] = {"speed", -1, 1},
	[ACCELERATION] = {"acceleration", .off = "off", .on = "on"},
	[NATURAL] = {"natural", .off = "off", .on = "on"},
	[LEFT] = {"left", .off = "off", .on = "on"},
	[MIDDLE] = {"middle", .off = "off", .on = "on"},
	[TAP] = {"tap", .off = "off", .on = "on"},
	[CLICK] = {"click", .off = "corner", .on = "fingers"},
	[TYPING] = {"typing", .off = "off", .on = "on"}, // (that it rests meanwhile)
	[SCROLL] = {"scroll", 0.1, 10},
};

/* ---- of a real one --------------------------------------------------------------- */

static struct libinput_device *real(const struct qoo_device *device) {
	return wlr_input_device_is_libinput(device->wlr_device) ?
		wlr_libinput_get_device_handle(device->wlr_device) : NULL;
}

static bool real_has(struct libinput_device *d, enum knob knob) {
	const uint32_t both = LIBINPUT_CONFIG_ACCEL_PROFILE_FLAT | LIBINPUT_CONFIG_ACCEL_PROFILE_ADAPTIVE,
		ways = LIBINPUT_CONFIG_CLICK_METHOD_BUTTON_AREAS | LIBINPUT_CONFIG_CLICK_METHOD_CLICKFINGER;
	switch (knob) {
	case SPEED: return libinput_device_config_accel_is_available(d);
	case ACCELERATION: return (libinput_device_config_accel_get_profiles(d) & both) == both;
	case NATURAL: return libinput_device_config_scroll_has_natural_scroll(d);
	case LEFT: return libinput_device_config_left_handed_is_available(d);
	case MIDDLE: return libinput_device_config_middle_emulation_is_available(d);
	case TAP: return libinput_device_config_tap_get_finger_count(d) > 0;
	case CLICK: return (libinput_device_config_click_get_methods(d) & ways) == ways;
	case TYPING: return libinput_device_config_dwt_is_available(d);
	default: return true;
	}
}

/* (`usual`: as it comes, and not as it is.) */
static double real_get(struct libinput_device *d, enum knob knob, bool usual) {
	switch (knob) {
	case SPEED: return usual ? libinput_device_config_accel_get_default_speed(d) :
		libinput_device_config_accel_get_speed(d);
	case ACCELERATION: return (usual ? libinput_device_config_accel_get_default_profile(d) :
		libinput_device_config_accel_get_profile(d)) != LIBINPUT_CONFIG_ACCEL_PROFILE_FLAT;
	case NATURAL: return usual ? libinput_device_config_scroll_get_default_natural_scroll_enabled(d) :
		libinput_device_config_scroll_get_natural_scroll_enabled(d);
	case LEFT: return usual ? libinput_device_config_left_handed_get_default(d) :
		libinput_device_config_left_handed_get(d);
	case MIDDLE: return (usual ? libinput_device_config_middle_emulation_get_default_enabled(d) :
		libinput_device_config_middle_emulation_get_enabled(d)) == LIBINPUT_CONFIG_MIDDLE_EMULATION_ENABLED;
	case TAP: return (usual ? libinput_device_config_tap_get_default_enabled(d) :
		libinput_device_config_tap_get_enabled(d)) == LIBINPUT_CONFIG_TAP_ENABLED;
	case CLICK: return (usual ? libinput_device_config_click_get_default_method(d) :
		libinput_device_config_click_get_method(d)) == LIBINPUT_CONFIG_CLICK_METHOD_CLICKFINGER;
	case TYPING: return (usual ? libinput_device_config_dwt_get_default_enabled(d) :
		libinput_device_config_dwt_get_enabled(d)) == LIBINPUT_CONFIG_DWT_ENABLED;
	default: return 1;
	}
}

static void real_set(struct libinput_device *d, enum knob knob, double value) {
	bool on = value != 0;
	enum libinput_config_status done = LIBINPUT_CONFIG_STATUS_SUCCESS;
	switch (knob) {
	case SPEED: done = libinput_device_config_accel_set_speed(d, value); break;
	case ACCELERATION: done = libinput_device_config_accel_set_profile(d, on ?
		LIBINPUT_CONFIG_ACCEL_PROFILE_ADAPTIVE : LIBINPUT_CONFIG_ACCEL_PROFILE_FLAT); break;
	case NATURAL: done = libinput_device_config_scroll_set_natural_scroll_enabled(d, on); break;
	case LEFT: done = libinput_device_config_left_handed_set(d, on); break;
	case MIDDLE: done = libinput_device_config_middle_emulation_set_enabled(d, on ?
		LIBINPUT_CONFIG_MIDDLE_EMULATION_ENABLED : LIBINPUT_CONFIG_MIDDLE_EMULATION_DISABLED); break;
	case TAP: done = libinput_device_config_tap_set_enabled(d, on ?
		LIBINPUT_CONFIG_TAP_ENABLED : LIBINPUT_CONFIG_TAP_DISABLED); break;
	case CLICK: done = libinput_device_config_click_set_method(d, on ?
		LIBINPUT_CONFIG_CLICK_METHOD_CLICKFINGER : LIBINPUT_CONFIG_CLICK_METHOD_BUTTON_AREAS); break;
	case TYPING: done = libinput_device_config_dwt_set_enabled(d, on ?
		LIBINPUT_CONFIG_DWT_ENABLED : LIBINPUT_CONFIG_DWT_DISABLED); break;
	default: break;
	}
	if (done != LIBINPUT_CONFIG_STATUS_SUCCESS) {
		wlr_log(WLR_ERROR, "%s: %s: %s", libinput_device_get_name(d), knobs[knob].word,
			libinput_config_status_to_str(done));
	}
}

/* ---- of any ---------------------------------------------------------------------------- */

/* Is it a touchpad? (A test says so by what its device is called.) */
bool qoo_mouse_touchpad(const struct qoo_device *device) {
	struct libinput_device *d = real(device);
	return d ? real_has(d, TAP) : qoo_device_pretended(device) &&
		strcasestr(qoo_device_called((struct qoo_device *)device), "touchpad");
}

/* Is there anything to set about it? */
bool qoo_mouse_settable(const struct qoo_device *device) {
	return device->kind == QOO_DEVICE_POINTER && (real(device) || qoo_device_pretended(device));
}

static bool has(const struct qoo_device *device, enum knob knob) {
	struct libinput_device *d = real(device);
	if (d) {
		return real_has(d, knob);
	}
	return qoo_mouse_settable(device) && (qoo_mouse_touchpad(device) ? knob != MIDDLE :
		knob != TAP && knob != CLICK && knob != TYPING &&
		(!strcasestr(qoo_device_called((struct qoo_device *)device), "tablet") ||
		knob >= NATURAL));
}

static double usual(const struct qoo_device *device, enum knob knob) {
	if ((knob == NATURAL || knob == TAP) && qoo_mouse_touchpad(device)) {
		return 1;
	}
	struct libinput_device *d = real(device);
	return d ? real_get(d, knob, true) : knob == ACCELERATION || knob == TYPING || knob == SCROLL;
}

static double get(const struct qoo_device *device, enum knob knob) {
	struct libinput_device *d = real(device);
	return knob == SCROLL ? device->scroll > 0 ? device->scroll : 1 : d ? real_get(d, knob, false) :
		device->pretends[knob];
}

static void set(struct qoo_device *device, enum knob knob, double value) {
	struct libinput_device *d = real(device);
	if (knob == SCROLL) {
		device->scroll = value;
	} else if (d) {
		if (real_get(d, knob, false) != value) {
			real_set(d, knob, value);
		}
	} else {
		device->pretends[knob] = value;
	}
}

/* ---- in words ------------------------------------------------------------------------------ */

static int knob_of(const char *word) {
	for (int k = 0; k < KNOBS; k++) {
		if (!strcmp(knobs[k].word, word)) {
			return k;
		}
	}
	return -1;
}

static bool read_value(enum knob knob, const char *word, double *value) {
	if (knobs[knob].on) {
		*value = !strcmp(word, knobs[knob].on);
		return *value || !strcmp(word, knobs[knob].off);
	}
	char *end;
	*value = strtod(word, &end);
	return end > word && !*end && isfinite(*value) && *value >= knobs[knob].least &&
		*value <= knobs[knob].most;
}

static void write_value(enum knob knob, double value, char *text, size_t size) {
	if (knobs[knob].on) {
		snprintf(text, size, "%s", value ? knobs[knob].on : knobs[knob].off);
	} else {
		snprintf(text, size, "%.4g", value);
	}
}

/* What `words` say of each. Returns what is wrong with them, and goes on: what was kept by
 * another qoo, or by hand, is not all lost for one word. */
static const char *read_words(const char *words, double *value, bool *said, bool *unsaid) {
	const char *wrong = NULL;
	char *copy = strdup(words), *rest = NULL;
	for (char *word = strtok_r(copy, " \t", &rest); word; word = strtok_r(NULL, " \t", &rest)) {
		int knob = knob_of(word);
		char *how = knob < 0 ? NULL : strtok_r(NULL, " \t", &rest);
		double number;
		if (knob < 0) {
			wrong = "there is no such thing to set about a mouse: it is speed, acceleration, "
				"natural, left, middle, tap, click, typing or scroll";
		} else if (how && unsaid && !strcmp(how, "default")) {
			unsaid[knob] = true;
			said[knob] = false;
		} else if (!how || !read_value((enum knob)knob, how, &number)) {
			wrong = knobs[knob].on ? knob == CLICK ? "a right click is with two fingers or in the "
				"corner: click fingers|corner|default" : "that is on, off or default" : knob == SPEED ?
				"the speed is a number from -1 to 1, or default" :
				"that is a number from 0.1 to 10, or default";
		} else {
			value[knob] = number;
			said[knob] = true;
			if (unsaid) unsaid[knob] = false;
		}
	}
	free(copy);
	return wrong;
}

static void apply(struct qoo_device *device) {
	double value[KNOBS];
	bool said[KNOBS] = {false};
	read_words(qoo_device_words(device), value, said, NULL);
	for (int k = 0; k < KNOBS; k++) {
		if (has(device, (enum knob)k)) {
			set(device, (enum knob)k, said[k] ? value[k] : usual(device, (enum knob)k));
		}
	}
}

/* It is here (again). */
void qoo_mouse_came(struct qoo_device *device) {
	if (qoo_mouse_settable(device)) {
		apply(device);
	}
}

/* How it is now. False: that is nothing for this one. */
bool qoo_mouse_get(struct qoo_device *device, const char *what, char *value, size_t size) {
	int knob = knob_of(what);
	if (knob < 0 || !qoo_mouse_settable(device) || !has(device, (enum knob)knob)) {
		return false;
	}
	write_value((enum knob)knob, get(device, (enum knob)knob), value, size);
	return true;
}

/* "speed 0.5 natural on": at once, and from now on. All of it, or, with a reason, none. */
const char *qoo_mouse_set(struct qoo_device *device, const char *words) {
	double value[KNOBS], now[KNOBS];
	bool said[KNOBS] = {false}, unsaid[KNOBS] = {false}, before[KNOBS] = {false};
	if (!qoo_mouse_settable(device)) {
		return "that one is on another computer, and is set there";
	}
	const char *wrong = read_words(words, value, said, unsaid);
	for (int k = 0; k < KNOBS && !wrong; k++) {
		if ((said[k] || unsaid[k]) && !has(device, (enum knob)k)) {
			wrong = "this one has nothing like that";
		}
	}
	if (wrong) {
		return wrong;
	}
	read_words(qoo_device_words(device), now, before, NULL);
	char line[160] = "";
	size_t n = 0;
	for (int k = 0; k < KNOBS && n < sizeof(line); k++) {
		if (!said[k] && (unsaid[k] || !before[k])) {
			continue;
		}
		char text[24];
		write_value((enum knob)k, said[k] ? value[k] : now[k], text, sizeof(text));
		n += (size_t)snprintf(line + n, sizeof(line) - n, "%s%s %s", n ? " " : "", knobs[k].word, text);
	}
	qoo_device_say(device, line);
	apply(device);
	return NULL;
}

/* How far that goes, of what it says. */
double qoo_mouse_scroll(const struct wlr_pointer *pointer) {
	const struct qoo_device *device = pointer ? pointer->base.data : NULL;
	return device && device->scroll > 0 ? device->scroll : 1;
}

/* For the control socket. (null: there is nothing to set.) */
void qoo_mouse_write(struct qoo_device *device, FILE *out) {
	if (!qoo_mouse_settable(device)) {
		fputs(",\"settings\":null", out);
		return;
	}
	fprintf(out, ",\"touchpad\":%s,\"settings\":{", qoo_mouse_touchpad(device) ? "true" : "false");
	bool first = true;
	for (int k = 0; k < KNOBS; k++) {
		if (!has(device, (enum knob)k)) {
			continue;
		}
		double value = get(device, (enum knob)k);
		fprintf(out, "%s\"%s\":", first ? "" : ",", knobs[k].word);
		first = false;
		if (!knobs[k].on) {
			fprintf(out, "%.4g", value);
		} else if (k == CLICK) {
			fprintf(out, "\"%s\"", value ? knobs[k].on : knobs[k].off);
		} else {
			fputs(value ? "true" : "false", out);
		}
	}
	fputc('}', out);
}
