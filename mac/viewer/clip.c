/*
 * The clipboard. In qoo it belongs to a cursor, and whichever cursor uses a Mac
 * app shows that app its own. The Mac is told that there is something, not what;
 * it gets the text only for a cmd-V that somebody has just typed.
 */
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <time.h>
#include <unistd.h>

#include "viewer.h"

#define TEXT_MAX (1u << 20)
#define FETCHES_MAX 4
#define PASTE_MS 2000 // after cmd-V, for the text to get there (the host waits for half of that)
#define COPY_MS 3000  // after cmd-C, for the host to say that there is a copy

/* What was copied on the Mac is known by this, wherever it is pasted. */
#define MARK "application/x-qoo-mac-copy;v="
#define MARK_FORM MARK "%016" PRIx64 ";i=%" PRIu32 ";c=%" PRIu32

struct offer {
	struct wl_data_offer *offer;
	const char *text;  // the best of the types that are text, or NULL
	uint64_t secret;   // of the connection to the Mac it was copied through
	uint32_t instance, copy; // and which copy that is there; or 0
};

/* Text on its way from whoever has copied it. */
struct fetch {
	struct clip *clip;
	struct wl_list link;
	uint32_t serial;
	int64_t until; // when what was typed for it is no reason any more
	int fd;
	struct wl_event_source *readable, *late;
	uint8_t *data;
	size_t size;
};

struct clip {
	struct instance *instance;
	struct wl_data_device *device;
	struct offer *fresh, *selection, *dragged;
	uint32_t serial;      // the CLIP that told the Mac of the selection; 0: not told
	/* What somebody has typed is good for one answer each, and not for long. */
	uint32_t paste;       // cmd-V, for the text in this CLIP; 0: no
	bool copy;            // cmd-C
	int64_t paste_until, copy_until;
	struct wl_list fetches;
	struct wl_data_source *copied; // what we have put on qoo's clipboard
};

static int64_t now_ms(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/* ---- telling the Mac --------------------------------------------------------- */

static bool pasting(const struct viewer *viewer) {
	return viewer->link && !viewer->trouble && viewer->clipboard & WIRE_CLIPBOARD_PASTE;
}

void clip_typed(struct clip *clip, uint32_t letter, uint8_t held) {
	if (!clip || !pasting(clip->instance->viewer)) {
		return;
	}
	held &= (uint8_t)~WIRE_CAPS;
	if (letter == 'v' && (held & (WIRE_COMMAND | WIRE_CONTROL)) == WIRE_COMMAND) {
		clip->paste = clip->serial;
		clip->paste_until = now_ms() + PASTE_MS;
	} else if ((letter == 'c' || letter == 'x') && held == WIRE_COMMAND) {
		clip->copy = true;
		clip->copy_until = now_ms() + COPY_MS;
	}
}

void clip_tell(struct clip *clip) {
	if (!clip || clip->serial || !clip->instance->id || !pasting(clip->instance->viewer) ||
			!input_has_keys(clip->instance->input)) {
		return;
	}
	struct viewer *viewer = clip->instance->viewer;
	const struct offer *offer = clip->selection;
	bool ours = offer && offer->copy && offer->secret == viewer->secret;
	clip->serial = ++viewer->clips;
	struct wire_out *out = link_begin(viewer->link, WIRE_V_CLIP, clip->instance->id);
	wire_put_u32(out, clip->serial);
	wire_put_u8(out, offer && offer->text ? WIRE_CLIP_TEXT :
		ours ? WIRE_CLIP_THERE : WIRE_CLIP_NOTHING);
	wire_put_u32(out, ours ? offer->instance : 0);
	wire_put_u32(out, ours ? offer->copy : 0);
	link_send(viewer->link);
}

static void answer(struct viewer *viewer, uint32_t instance, uint32_t serial,
		enum wire_clip_result result, const uint8_t *data, size_t size) {
	if (!viewer->link || !instance) {
		return;
	}
	struct wire_out *out = link_begin_bulk(viewer->link, WIRE_V_CLIP_DATA, instance);
	wire_put_u32(out, serial);
	wire_put_u8(out, (uint8_t)result);
	wire_put_bytes(out, data, size);
	link_send_bulk(viewer->link);
}

/* ---- the text ------------------------------------------------------------------ */

static void fetch_free(struct fetch *fetch) {
	wl_list_remove(&fetch->link);
	wl_event_source_remove(fetch->readable);
	wl_event_source_remove(fetch->late);
	close(fetch->fd);
	free(fetch->data);
	free(fetch);
}

static void fetch_done(struct fetch *fetch, enum wire_clip_result result) {
	struct instance *instance = fetch->clip->instance;
	/* (The timer is late when we are.) */
	if (result == WIRE_CLIP_HERE && (now_ms() >= fetch->until ||
			!wire_is_text(fetch->data, fetch->size))) {
		result = WIRE_CLIP_GONE;
	}
	answer(instance->viewer, instance->id, fetch->serial, result, fetch->data,
		result == WIRE_CLIP_HERE ? fetch->size : 0);
	fetch_free(fetch);
}

static int fetch_late(void *data) {
	fetch_done(data, WIRE_CLIP_GONE);
	return 0;
}

static int fetch_readable(int fd, uint32_t mask, void *data) {
	struct fetch *fetch = data;
	ssize_t got = read(fd, fetch->data + fetch->size, TEXT_MAX + 1 - fetch->size);
	if (got < 0 && (errno == EAGAIN || errno == EINTR)) {
		return 0;
	}
	if (got <= 0) {
		fetch_done(fetch, got < 0 ? WIRE_CLIP_GONE : WIRE_CLIP_HERE);
		return 0;
	}
	fetch->size += (size_t)got;
	if (fetch->size > TEXT_MAX) {
		fetch_done(fetch, WIRE_CLIP_TOO_LARGE);
	}
	return 0;
}

void clip_forbid(struct clip *clip) {
	if (!clip) {
		return;
	}
	clip->paste = 0;
	clip->copy = false;
	struct fetch *fetch, *next;
	wl_list_for_each_safe(fetch, next, &clip->fetches, link) {
		fetch_done(fetch, WIRE_CLIP_GONE);
	}
}

static bool fetch_begin(struct clip *clip, int64_t until) {
	int ends[2];
	struct fetch *fetch = calloc(1, sizeof(*fetch));
	uint8_t *data = malloc(TEXT_MAX + 1);
	if (!fetch || !data || pipe2(ends, O_CLOEXEC) != 0) {
		free(fetch);
		free(data);
		return false;
	}
	/* (Only ours: whoever writes into the other end may not expect that.) */
	fcntl(ends[0], F_SETFL, O_NONBLOCK);
	wl_data_offer_receive(clip->selection->offer, clip->selection->text, ends[1]);
	close(ends[1]);
	struct wl_event_loop *loop = clip->instance->viewer->loop;
	fetch->clip = clip;
	fetch->serial = clip->serial;
	fetch->until = until;
	fetch->fd = ends[0];
	fetch->data = data;
	fetch->readable = wl_event_loop_add_fd(loop, ends[0], WL_EVENT_READABLE,
		fetch_readable, fetch);
	fetch->late = wl_event_loop_add_timer(loop, fetch_late, fetch);
	int64_t left = until - now_ms();
	wl_event_source_timer_update(fetch->late, left > 1 ? (int)left : 1);
	wl_list_insert(&clip->fetches, &fetch->link);
	return true;
}

void clip_wanted(struct viewer *viewer, uint32_t id, uint32_t serial) {
	struct instance *instance = instance_by_id(viewer, id);
	struct clip *clip = instance ? instance->clip : NULL;
	bool typed = clip && clip->paste == serial && now_ms() < clip->paste_until;
	if (typed) {
		clip->paste = 0;
	}
	if (!typed || serial != clip->serial || !clip->selection || !clip->selection->text ||
			wl_list_length(&clip->fetches) >= FETCHES_MAX ||
			!fetch_begin(clip, clip->paste_until)) {
		answer(viewer, id, serial, WIRE_CLIP_GONE, NULL, 0);
	}
}

/* ---- what qoo offers ------------------------------------------------------------- */

static void offer_free(struct offer **offer) {
	if (*offer) {
		wl_data_offer_destroy((*offer)->offer);
		free(*offer);
		*offer = NULL;
	}
}

static void offer_type(void *data, struct wl_data_offer *it, const char *type) {
	struct offer *offer = data;
	static const char *const best[] = { // (the first is)
		"text/plain;charset=utf-8", "UTF8_STRING", "text/plain",
	};
	for (size_t i = 0; i < sizeof(best) / sizeof(best[0]); i++) {
		if (offer->text == best[i]) {
			break;
		}
		if (!strcmp(type, best[i])) {
			offer->text = best[i];
			break;
		}
	}
	uint64_t secret;
	uint32_t instance, copy;
	if (sscanf(type, MARK "%16" SCNx64 ";i=%" SCNu32 ";c=%" SCNu32, &secret,
			&instance, &copy) == 3) {
		offer->secret = secret;
		offer->instance = instance;
		offer->copy = copy;
	}
}

static void offer_source_actions(void *data, struct wl_data_offer *it, uint32_t actions) {
}

static void offer_action(void *data, struct wl_data_offer *it, uint32_t action) {
}

static const struct wl_data_offer_listener offer_listener = {
	.offer = offer_type,
	.source_actions = offer_source_actions,
	.action = offer_action,
};

static void device_offer(void *data, struct wl_data_device *device,
		struct wl_data_offer *it) {
	struct clip *clip = data;
	offer_free(&clip->fresh);
	clip->fresh = calloc(1, sizeof(*clip->fresh));
	if (!clip->fresh) {
		wl_data_offer_destroy(it);
		return;
	}
	clip->fresh->offer = it;
	wl_data_offer_add_listener(it, &offer_listener, clip->fresh);
}

/* The new one is this. */
static void take(struct clip *clip, struct offer **as, struct wl_data_offer *it) {
	offer_free(as);
	if (it && clip->fresh && clip->fresh->offer == it) {
		*as = clip->fresh;
		clip->fresh = NULL;
	}
}

static void device_selection(void *data, struct wl_data_device *device,
		struct wl_data_offer *it) {
	struct clip *clip = data;
	clip_forbid(clip);
	take(clip, &clip->selection, it);
	clip->serial = 0;
	clip_tell(clip);
}

/* (Nothing can be dropped on a Mac window yet.) */
static void device_enter(void *data, struct wl_data_device *device, uint32_t serial,
		struct wl_surface *surface, wl_fixed_t x, wl_fixed_t y, struct wl_data_offer *it) {
	struct clip *clip = data;
	take(clip, &clip->dragged, it);
}

static void device_leave(void *data, struct wl_data_device *device) {
	struct clip *clip = data;
	offer_free(&clip->dragged);
}

static void device_motion(void *data, struct wl_data_device *device, uint32_t time,
		wl_fixed_t x, wl_fixed_t y) {
}

static void device_drop(void *data, struct wl_data_device *device) {
	device_leave(data, device);
}

static const struct wl_data_device_listener device_listener = {
	.data_offer = device_offer,
	.enter = device_enter,
	.leave = device_leave,
	.motion = device_motion,
	.drop = device_drop,
	.selection = device_selection,
};

/* ---- what was copied on the Mac ----------------------------------------------------- */

static void source_target(void *data, struct wl_data_source *source, const char *type) {
}

static void source_send(void *data, struct wl_data_source *source, const char *type,
		int32_t fd) {
	close(fd); // (the mark is all there is to it)
}

static void source_cancelled(void *data, struct wl_data_source *source) {
	struct clip *clip = data;
	if (clip->copied == source) {
		clip->copied = NULL;
	}
	wl_data_source_destroy(source);
}

static void source_nothing(void *data, struct wl_data_source *source) {
}

static void source_action(void *data, struct wl_data_source *source, uint32_t action) {
}

static const struct wl_data_source_listener source_listener = {
	.target = source_target,
	.send = source_send,
	.cancelled = source_cancelled,
	.dnd_drop_performed = source_nothing,
	.dnd_finished = source_nothing,
	.action = source_action,
};

void clip_copied(struct instance *instance, uint32_t serial) {
	struct clip *clip = instance->clip;
	struct viewer *viewer = instance->viewer;
	if (!clip || !clip->copy || !pasting(viewer) || now_ms() > clip->copy_until) {
		return;
	}
	clip->copy = false;
	struct wl_data_source *source =
		wl_data_device_manager_create_data_source(instance->clipboards);
	char mark[sizeof(MARK_FORM) + 32];
	snprintf(mark, sizeof(mark), MARK_FORM, viewer->secret, instance->id, serial);
	wl_data_source_add_listener(source, &source_listener, clip);
	wl_data_source_offer(source, mark);
	wl_data_device_set_selection(clip->device, source, input_press_serial(instance->input));
	if (clip->copied) {
		wl_data_source_destroy(clip->copied);
	}
	clip->copied = source;
}

/* ---- its life ---------------------------------------------------------------------- */

struct clip *clip_create(struct instance *instance) {
	struct clip *clip = instance->clipboards ? calloc(1, sizeof(*clip)) : NULL;
	if (clip) {
		clip->instance = instance;
		wl_list_init(&clip->fetches);
		clip->device = wl_data_device_manager_get_data_device(instance->clipboards,
			instance->seat);
		wl_data_device_add_listener(clip->device, &device_listener, clip);
	}
	return clip;
}

static void clip_stop(struct clip *clip) {
	struct fetch *fetch, *next;
	wl_list_for_each_safe(fetch, next, &clip->fetches, link) {
		fetch_free(fetch);
	}
	if (clip->copied) { // (from here on nobody can paste it)
		wl_data_source_destroy(clip->copied);
		clip->copied = NULL;
	}
}

void clip_destroy(struct clip *clip) {
	if (!clip) {
		return;
	}
	clip_stop(clip);
	offer_free(&clip->fresh);
	offer_free(&clip->selection);
	offer_free(&clip->dragged);
	wl_data_device_release(clip->device);
	free(clip);
}

void clip_lost(struct clip *clip) {
	if (clip) {
		clip_stop(clip);
		clip->serial = clip->paste = 0;
		clip->copy = false;
	}
}

void clips_start(struct viewer *viewer) {
	viewer->clips = 0;
	viewer->clipboard = 0;
	if (getrandom(&viewer->secret, sizeof(viewer->secret), 0) != sizeof(viewer->secret)) {
		abort();
	}
}

void clips_allowed(struct viewer *viewer, uint8_t clipboard) {
	bool before = viewer->clipboard & WIRE_CLIPBOARD_PASTE;
	viewer->clipboard = clipboard;
	struct instance *instance;
	wl_list_for_each(instance, &viewer->instances, link) {
		if (!(clipboard & WIRE_CLIPBOARD_PASTE)) {
			clip_forbid(instance->clip);
		} else if (instance->clip && !before) {
			instance->clip->serial = 0;
		}
		clip_tell(instance->clip);
	}
}
