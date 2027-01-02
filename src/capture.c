/*
 * How a screen gets to somebody looking through the door: the source that
 * their VNC server captures (ext_output_image_capture_source_manager_v1).
 *
 * wlroots has one as well, and that is what everybody else finds. It copies the
 * whole picture each time, also when only a pointer has moved; on the screen of a
 * phone that is ten megabytes, up to sixty times a second. Here only what is new is
 * copied, and what that buffer has missed since it was filled last.
 */
#include <drm_fourcc.h>
#include <stdlib.h>
#include <string.h>
#include <wlr/interfaces/wlr_buffer.h>
#include <wlr/interfaces/wlr_ext_image_capture_source_v1.h>
#include <wlr/types/wlr_ext_image_copy_capture_v1.h>

#include "ext-image-capture-source-v1-protocol.h"
#include "qoo.h"

struct capture {
	struct wlr_ext_image_capture_source_v1 base;
	struct wlr_ext_image_capture_source_v1_cursor pointer; // never there: see below
	struct wlr_output *output;
	int started;
	struct wl_listener commit, destroy;
	struct wl_list link; // qoo_server.captures
};

struct capture_frame {
	struct wlr_ext_image_capture_source_v1_frame_event base;
	struct wlr_buffer *buffer;
	const struct timespec *when;
};

/* ---- copying --------------------------------------------------------------- */

static bool four_bytes(uint32_t format) {
	return format == DRM_FORMAT_XRGB8888 || format == DRM_FORMAT_ARGB8888 ||
		format == DRM_FORMAT_XBGR8888 || format == DRM_FORMAT_ABGR8888;
}

/* That much of a picture into another. False: it has to be done the long way (they
 * are not alike, or are not in memory that can be read as it is). */
static bool copy_part(struct wlr_buffer *to, struct wlr_buffer *from,
		const pixman_region32_t *part) {
	void *into, *of;
	uint32_t into_format, of_format;
	size_t into_stride, of_stride;
	if (to->width != from->width || to->height != from->height ||
			!wlr_buffer_begin_data_ptr_access(from, WLR_BUFFER_DATA_PTR_ACCESS_READ,
				&of, &of_format, &of_stride)) {
		return false;
	}
	bool done = wlr_buffer_begin_data_ptr_access(to, WLR_BUFFER_DATA_PTR_ACCESS_WRITE,
		&into, &into_format, &into_stride);
	if (done) {
		bool alike = into_format == of_format && four_bytes(of_format);
		int n = 0;
		const pixman_box32_t *box = pixman_region32_rectangles(part, &n);
		for (int i = 0; i < n && alike; i++) {
			int x1 = box[i].x1 > 0 ? box[i].x1 : 0, y1 = box[i].y1 > 0 ? box[i].y1 : 0;
			int x2 = box[i].x2 < to->width ? box[i].x2 : to->width;
			int y2 = box[i].y2 < to->height ? box[i].y2 : to->height;
			for (int y = y1; y < y2 && x1 < x2; y++) {
				memcpy((char *)into + (size_t)y * into_stride + (size_t)x1 * 4,
					(const char *)of + (size_t)y * of_stride + (size_t)x1 * 4,
					(size_t)(x2 - x1) * 4);
			}
		}
		wlr_buffer_end_data_ptr_access(to);
		done = alike;
	}
	wlr_buffer_end_data_ptr_access(from);
	return done;
}

/* ---- the source ------------------------------------------------------------- */

static void capture_start(struct wlr_ext_image_capture_source_v1 *source, bool cursors) {
	struct capture *capture = wl_container_of(source, capture, base);
	capture->started++;
	wlr_output_lock_attach_render(capture->output, true);
}

static void capture_stop(struct wlr_ext_image_capture_source_v1 *source) {
	struct capture *capture = wl_container_of(source, capture, base);
	if (capture->started > 0) {
		capture->started--;
		wlr_output_lock_attach_render(capture->output, false);
	}
}

static void capture_schedule(struct wlr_ext_image_capture_source_v1 *source) {
	struct capture *capture = wl_container_of(source, capture, base);
	wlr_output_update_needs_frame(capture->output);
}

static void capture_copy(struct wlr_ext_image_capture_source_v1 *source,
		struct wlr_ext_image_copy_capture_frame_v1 *frame,
		struct wlr_ext_image_capture_source_v1_frame_event *event) {
	struct capture *capture = wl_container_of(source, capture, base);
	struct capture_frame *of = wl_container_of(event, of, base);
	/* (Of the buffer: what is new, and what they say it has missed.) */
	if (copy_part(frame->buffer, of->buffer, &frame->buffer_damage) ||
			wlr_ext_image_copy_capture_frame_v1_copy_buffer(frame, of->buffer,
				capture->output->renderer)) {
		struct wl_client *client = wl_resource_get_client(frame->resource);
		wlr_ext_image_copy_capture_frame_v1_ready(frame, capture->output->transform,
			of->when);
		qoo_audience_captured(client, capture->output);
	}
}

/* A VNC server asks for the pointer as well, to give it to a viewer apart. Here it is
 * in the picture, and that one stays empty. (wlroots does not ask whether there is
 * one: without it, qoo would end.) */
static struct wlr_ext_image_capture_source_v1_cursor *capture_pointer(
		struct wlr_ext_image_capture_source_v1 *source, struct wlr_seat *seat) {
	struct capture *capture = wl_container_of(source, capture, base);
	return &capture->pointer;
}

static void pointer_start(struct wlr_ext_image_capture_source_v1 *source, bool cursors) {
}

static void pointer_none(struct wlr_ext_image_capture_source_v1 *source) {
}

static void pointer_copy(struct wlr_ext_image_capture_source_v1 *source,
		struct wlr_ext_image_copy_capture_frame_v1 *frame,
		struct wlr_ext_image_capture_source_v1_frame_event *event) {
	wlr_ext_image_copy_capture_frame_v1_fail(frame,
		EXT_IMAGE_COPY_CAPTURE_FRAME_V1_FAILURE_REASON_UNKNOWN);
}

static const struct wlr_ext_image_capture_source_v1_interface pointer_impl = {
	.start = pointer_start,
	.stop = pointer_none,
	.schedule_frame = pointer_none,
	.copy_frame = pointer_copy,
};

static const struct wlr_ext_image_capture_source_v1_interface capture_impl = {
	.start = capture_start,
	.stop = capture_stop,
	.schedule_frame = capture_schedule,
	.copy_frame = capture_copy,
	.get_pointer_cursor = capture_pointer,
};

static void capture_size(struct capture *capture) {
	struct wlr_output *output = capture->output;
	if (output->enabled &&
			wlr_output_configure_primary_swapchain(output, NULL, &output->swapchain)) {
		wlr_ext_image_capture_source_v1_set_constraints_from_swapchain(&capture->base,
			output->swapchain, output->renderer);
	}
}

static void capture_commit(struct wl_listener *listener, void *data) {
	struct capture *capture = wl_container_of(listener, capture, commit);
	const struct wlr_output_event_commit *event = data;
	uint32_t what = event->state->committed;
	/* A viewer may have arrived while the monitor was asleep. */
	if (what & (WLR_OUTPUT_STATE_ENABLED | WLR_OUTPUT_STATE_MODE | WLR_OUTPUT_STATE_RENDER_FORMAT)) {
		capture_size(capture);
	}
	if (!(what & WLR_OUTPUT_STATE_BUFFER) || !event->state->buffer) {
		return;
	}
	pixman_region32_t all;
	pixman_region32_init_rect(&all, 0, 0, (unsigned)event->state->buffer->width,
		(unsigned)event->state->buffer->height);
	struct capture_frame frame = {
		.base.damage = what & WLR_OUTPUT_STATE_DAMAGE ? &event->state->damage : &all,
		.buffer = event->state->buffer,
		.when = event->when,
	};
	wl_signal_emit_mutable(&capture->base.events.frame, &frame.base);
	pixman_region32_fini(&all);
}

static void capture_destroy(struct wl_listener *listener, void *data) {
	struct capture *capture = wl_container_of(listener, capture, destroy);
	wlr_ext_image_capture_source_v1_cursor_finish(&capture->pointer);
	wlr_ext_image_capture_source_v1_finish(&capture->base);
	wl_list_remove(&capture->commit.link);
	wl_list_remove(&capture->destroy.link);
	wl_list_remove(&capture->link);
	free(capture);
}

static struct capture *capture_of(struct qoo_server *server, struct wlr_output *output) {
	struct capture *capture;
	wl_list_for_each(capture, &server->captures, link) {
		if (capture->output == output) {
			return capture;
		}
	}
	capture = calloc(1, sizeof(*capture));
	if (!capture) {
		return NULL;
	}
	wlr_ext_image_capture_source_v1_init(&capture->base, &capture_impl);
	wlr_ext_image_capture_source_v1_cursor_init(&capture->pointer, &pointer_impl);
	capture->output = output;
	capture->commit.notify = capture_commit;
	wl_signal_add(&output->events.commit, &capture->commit);
	capture->destroy.notify = capture_destroy;
	wl_signal_add(&output->events.destroy, &capture->destroy);
	wl_list_insert(&server->captures, &capture->link);
	capture_size(capture);
	return capture;
}

/* ---- where they ask for it --------------------------------------------------- */

static void handle_create(struct wl_client *client, struct wl_resource *resource,
		uint32_t id, struct wl_resource *output_resource) {
	struct qoo_server *server = wl_resource_get_user_data(resource);
	struct wlr_output *output = wlr_output_from_resource(output_resource);
	struct capture *capture = output ? capture_of(server, output) : NULL;
	/* (A screen that has gone: a source that nothing comes from.) */
	wlr_ext_image_capture_source_v1_create_resource(capture ? &capture->base : NULL,
		client, id);
}

static void handle_destroy(struct wl_client *client, struct wl_resource *resource) {
	wl_resource_destroy(resource);
}

static const struct ext_output_image_capture_source_manager_v1_interface manager_impl = {
	.create_source = handle_create,
	.destroy = handle_destroy,
};

static void manager_bind(struct wl_client *client, void *data, uint32_t version,
		uint32_t id) {
	struct wl_resource *resource = wl_resource_create(client,
		&ext_output_image_capture_source_manager_v1_interface, (int)version, id);
	if (!resource) {
		wl_client_post_no_memory(client);
		return;
	}
	wl_resource_set_implementation(resource, &manager_impl, data, NULL);
}

void qoo_capture_init(struct qoo_server *server) {
	wl_list_init(&server->captures);
	server->capture_global = wl_global_create(server->display,
		&ext_output_image_capture_source_manager_v1_interface, 1, server, manager_bind);
}
