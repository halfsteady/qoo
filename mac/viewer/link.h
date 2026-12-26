/*
 * One connection to a Mac: bytes in and out without ever waiting, messages
 * put together from their parts, and what is urgent (a key, a click) sent
 * ahead of what is long (a clipboard).
 */
#ifndef QOO_MAC_LINK_H
#define QOO_MAC_LINK_H

#include <sys/types.h>
#include <wayland-server-core.h>

#include "wire.h"

struct link;

struct link_handler {
	/* A whole message. False: it makes no sense, and that is the end. */
	bool (*message)(void *data, uint16_t kind, uint32_t id, struct wire_in body);
	/* The connection is over, and the link is gone. `broken`: it just stopped;
	 * otherwise what came made no sense. `status`: what the program at the other
	 * end exited with, if there was one and it ended by itself, or -1. */
	void (*closed)(void *data, const char *why, bool broken, int status);
};

/* Through a socket on this machine. */
struct link *link_to_socket(struct wl_event_loop *loop, const char *path,
	const struct link_handler *handler, void *data);
/* Through a program's input and output (ssh). What it says of itself goes where this
 * program's own words go, or, `quiet`, nowhere. */
struct link *link_to_program(struct wl_event_loop *loop, char *const argv[], bool quiet,
	const struct link_handler *handler, void *data);
/* Says why, as far as that goes without waiting. (link_destroy is still to
 * come.) A message that makes no sense is answered like this by itself. */
void link_bye(struct link *link, enum wire_bye reason, const char *text);
/* What comes from now on is not read. */
void link_deafen(struct link *link);
void link_destroy(struct link *link);

/* Start a message, fill it in with wire_put_*, and send it. */
struct wire_out *link_begin(struct link *link, enum wire_kind kind, uint32_t id);
void link_send(struct link *link);
/* A send for something long, that anything else may overtake. */
struct wire_out *link_begin_bulk(struct link *link, enum wire_kind kind, uint32_t id);
void link_send_bulk(struct link *link);

#endif
