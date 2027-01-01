/*
 * The pointer that a monitor draws by itself.
 *
 * Pointers are part of the picture: there are several, each in its colour and with a name,
 * and whoever looks at a screen from elsewhere has to see them all. So a mouse that moves
 * makes new pictures. In a virtual machine that is slow to look at: the picture goes to the
 * host, through its window and onto its screen, and the pointer trails the hand.
 *
 * But a graphics card can lay one small image over the picture (its cursor plane), and move
 * that alone. A virtual machine's hands it to the host, which shows it where the hand is, as
 * it does with its own. One pointer of each monitor can be there: that of somebody at this
 * machine's own mouse. All the others are drawn as ever, and so is this one
 *
 *   - while anybody else takes pictures of that screen (a viewer, a recording, grim): they
 *     get what was drawn, and nothing that lies over it. (A picture that qoo takes itself
 *     has it painted in: see qoo_hw_image().)
 *   - if the card will not have it: its image may be too large, 64 points is usual.
 *   - while it is where something else has put it, and not that mouse. A virtual machine's
 *     window shows it where the hand is, wherever we say.
 *
 * Its name goes while it moves, and is back once it rests: it would take a picture for every
 * step again, for the one person who knows whose pointer that is.
 */
#include <stdlib.h>
#include <string.h>
#include <wlr/backend/drm.h>
#include <wlr/interfaces/wlr_output.h>
#include <wlr/util/transform.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

#include "qoo.h"

#define WATCHED_MS 1000 // after a picture somebody took: another may follow
#define YIELD_MS 3000   // it has rested so long when another mouse on that screen moves
#define REFUSED_MS 5000 // and with the same image not for so long
#define TAG_MS 600      // it has rested so long when its name is back

/* Does it pay here? What a virtual machine's screen shows goes a long way. (On a real one
 * the picture is there as soon as the pointer is.) */
static bool wanted(struct wlr_output *output) {
	const char *said = getenv("QOO_HW_CURSOR");
	if (said && (!strcmp(said, "0") || !strcmp(said, "off"))) {
		return false;
	} else if (said && (!strcmp(said, "1") || !strcmp(said, "on"))) {
		return true;
	}
	drmVersion *driver = drmGetVersion(wlr_backend_get_drm_fd(output->backend));
	bool virtual = driver && !strcmp(driver->name, "virtio_gpu");
	drmFreeVersion(driver);
	return virtual;
}

void qoo_hw_init(struct qoo_output *output) {
	output->hw_can = wlr_output_is_drm(output->wlr_output) && wanted(output->wlr_output);
}

/* Which of the card's screens this is. 0: it does not say. */
static uint32_t crtc_of(struct wlr_output *output) {
	int fd = wlr_backend_get_drm_fd(output->backend);
	uint32_t crtc = 0;
	drmModeConnector *plug = drmModeGetConnectorCurrent(fd, wlr_drm_connector_get_id(output));
	drmModeEncoder *encoder = plug ? drmModeGetEncoder(fd, plug->encoder_id) : NULL;
	if (encoder) {
		crtc = encoder->crtc_id;
		drmModeFreeEncoder(encoder);
	}
	if (plug) {
		drmModeFreeConnector(plug);
	}
	return crtc;
}

static void set_there(struct qoo_output *output, struct wlr_buffer *image) {
	if (image) {
		wlr_buffer_lock(image);
	}
	wlr_buffer_unlock(output->hw_there);
	output->hw_there = image;
	output->hw_told = false;
}

/* It is part of the picture again. */
static void let_go(struct qoo_output *output) {
	struct qoo_cursor *cursor = output->hw;
	set_there(output, NULL);
	output->hw = NULL;
	output->hw_is = NULL;
	wlr_output_lock_software_cursors(output->wlr_output, true);
	qoo_hw_rested(cursor);
}

static void take(struct qoo_output *output, struct qoo_cursor *cursor) {
	struct wlr_output *o = output->wlr_output;
	wlr_output_lock_software_cursors(o, false);
	if (o->software_cursor_locks == 0) {
		/* (The first to have its image set from here on gets it.) */
		qoo_cursor_image_again(cursor);
		if (o->hardware_cursor) {
			output->hw = cursor;
			output->hw_is = o->hardware_cursor;
			output->hw_crtc = crtc_of(o);
			return;
		}
		output->hw_refused = qoo_cursor_image(cursor); // (it is asked with another one)
		output->hw_refused_at = qoo_now_msec();
	}
	wlr_output_lock_software_cursors(o, true);
}

static bool fits(struct qoo_output *output, struct qoo_cursor *cursor) {
	const void *image = qoo_cursor_image(cursor);
	bool refused = image == output->hw_refused &&
		qoo_now_msec() - output->hw_refused_at < REFUSED_MS;
	return cursor->by_hand && cursor->shown && !cursor->in_view && !cursor->guest &&
		qoo_cursor_output(cursor) == output &&
		(cursor == output->hw || (image && !refused));
}

/* Whose it is to be: whoever's moved last. But whoever has it keeps it until they have left
 * theirs alone for a while: with two hands at work it would go to and fro. */
static struct qoo_cursor *pick(struct qoo_output *output) {
	struct qoo_cursor *cursor, *last = NULL;
	struct qoo_cursor *has = output->hw && fits(output, output->hw) ? output->hw : NULL;
	wl_list_for_each(cursor, &output->server->cursors, link) {
		if (fits(output, cursor) &&
				(!last || (int32_t)(cursor->by_hand - last->by_hand) > 0)) {
			last = cursor;
		}
	}
	return has && last->by_hand - has->by_hand < YIELD_MS ? has : last;
}

/* Before a picture is drawn: is a pointer to be in it that was not, or no more? */
void qoo_hw_settle(struct qoo_output *output) {
	struct wlr_output *o = output->wlr_output;
	if (!output->hw_can) {
		return;
	}
	if (output->hw && o->hardware_cursor != output->hw_is) {
		let_go(output); // (its image was too large, or the screen was off)
	}
	uint32_t now = qoo_now_msec();
	if (o->attach_render_locks > 0) { // (everybody who takes pictures of it does that)
		output->hw_watched = true;
		output->hw_watched_at = now;
	} else if (now - output->hw_watched_at > WATCHED_MS) {
		output->hw_watched = false;
	}
	struct qoo_cursor *best = output->hw_watched ? NULL : pick(output);
	if (best == output->hw) {
		return;
	}
	if (output->hw) {
		let_go(output);
	}
	if (best) {
		take(output, best);
	}
}

/* A screen has another size, or there is one more or less: the same place is not under the
 * same hand any more, until that moves. */
static void no_hand(struct qoo_server *server) {
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		cursor->by_hand = 0;
	}
}

/* This screen has another mode, or is off: the card has forgotten its pointer. (The next
 * picture settles it.) */
void qoo_hw_reset(struct qoo_output *output) {
	if (output->hw) {
		let_go(output);
	}
	no_hand(output->server);
}

void qoo_hw_cursor_gone(struct qoo_cursor *cursor) {
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		if (output->hw == cursor) {
			let_go(output);
		}
	}
}

void qoo_hw_output_gone(struct qoo_output *output) {
	struct qoo_cursor *cursor = output->hw;
	output->hw = NULL;
	set_there(output, NULL);
	if (cursor) {
		qoo_hw_rested(cursor);
	}
	no_hand(output->server);
}

/* The image that lies over this screen now, and where its corner is in the picture. NULL:
 * there is none, all there is to see has been drawn. */
struct wlr_buffer *qoo_hw_image(struct qoo_output *output, int *x, int *y) {
	struct wlr_output *o = output->wlr_output;
	struct wlr_output_cursor *is = o->hardware_cursor;
	if (!is || !is->enabled || !is->visible || !o->cursor_front_buffer) {
		return NULL;
	}
	int width, height;
	wlr_output_transformed_resolution(o, &width, &height);
	enum wl_output_transform back = wlr_output_transform_invert(o->transform);
	struct wlr_box at = {.x = (int)is->x, .y = (int)is->y},
		hot = {.x = is->hotspot_x, .y = is->hotspot_y};
	wlr_box_transform(&at, &at, back, width, height);
	wlr_box_transform(&hot, &hot, back, o->cursor_front_buffer->width,
		o->cursor_front_buffer->height);
	*x = at.x - hot.x;
	*y = at.y - hot.y;
	return o->cursor_front_buffer;
}

/* What the monitor shows is up to date, with this pointer over it. */
void qoo_hw_shown(struct qoo_output *output) {
	int x, y;
	set_there(output, output->hw ? qoo_hw_image(output, &x, &y) : NULL);
}

/* There is nothing new but the place of the pointer: tell the card. (wlroots tells it only
 * together with a picture, and the kernel has all of that sent to the host again then, for
 * most versions of it. In a large window that is as much work as drawing was.) False: there
 * is more to it. */
bool qoo_hw_move(struct qoo_output *output) {
	int x, y;
	struct wlr_buffer *image = qoo_hw_image(output, &x, &y);
	if (!image || image != output->hw_there || !output->hw_crtc) {
		return false;
	} else if (output->hw_told && x == output->hw_x && y == output->hw_y) {
		return true; // (it is there)
	} else if (drmModeMoveCursor(wlr_backend_get_drm_fd(output->wlr_output->backend),
			output->hw_crtc, x, y) != 0) {
		return false;
	}
	output->hw_told = true;
	output->hw_x = x;
	output->hw_y = y;
	output->cost.pointers++;
	qoo_stats_seen(output);
	return true;
}

/* This mouse moves it. */
void qoo_hw_by_hand(struct qoo_cursor *cursor, const struct qoo_device *device) {
	if (!device->virtual_device) {
		cursor->by_hand = qoo_now_msec() | 1; // (0: none has)
	}
}

/* ---- its name ------------------------------------------------------------------ */

static int rested(void *data) {
	qoo_hw_rested(data);
	return 0;
}

/* It is somewhere else than it was. */
void qoo_hw_moved(struct qoo_cursor *cursor) {
	struct qoo_output *output;
	wl_list_for_each(output, &cursor->server->outputs, link) {
		if (output->hw != cursor) {
			continue;
		}
		if (!cursor->tag_timer) {
			cursor->tag_timer = wl_event_loop_add_timer(cursor->server->loop, rested, cursor);
		}
		if (cursor->tag_timer && wl_event_source_timer_update(cursor->tag_timer, TAG_MS) == 0) {
			cursor->tag_off = true;
			qoo_cursor_tag(cursor);
		}
		return;
	}
}

void qoo_hw_rested(struct qoo_cursor *cursor) {
	if (cursor->tag_off) {
		cursor->tag_off = false;
		qoo_cursor_tag(cursor);
	}
}
