/*
 * One qoo-mac for each Mac.
 *
 * The first one listens on a socket in the user's runtime folder. A later one
 * for the same Mac hands over what it was asked, says what comes back, and is
 * done: starting Notes and then Safari from a launcher makes one connection to
 * the Mac, not two that throw each other out.
 */
#ifndef QOO_MAC_DOOR_H
#define QOO_MAC_DOOR_H

#include <stdbool.h>
#include <stdio.h>
#include <wayland-server-core.h>

enum request_kind {
	REQUEST_OPEN = 'o',     // these apps, or all if none is named
	REQUEST_LIST = 'l',     // say which there are
	REQUEST_LAUNCHER = 'e', // make launcher entries for them
};

struct request {
	enum request_kind kind;
	char *token;  // of xdg-activation: whose doing it is. "" if nobody's
	char **names; // of apps
	int count;
};

bool request_add(struct request *request, const char *name);
void request_free(struct request *request);

struct door;
struct caller; // somebody at the door who waits for an answer

/* Each `asked` gets one door_answer, at once or later, or is `gone`. What was
 * asked is then the handler's: to be freed with request_free. */
struct door_handler {
	void (*asked)(void *data, struct request *request, struct caller *caller);
	void (*gone)(void *data, struct caller *caller); // it waits no longer
};
void door_answer(struct caller *caller, int status, const char *out, const char *err);

/* Be the one for this Mac. NULL: another is, or (errno says) it cannot be. */
struct door *door_open(struct wl_event_loop *loop, const char *mac,
	const struct door_handler *handler, void *data);
void door_close(struct door *door); // (whoever still waits is `gone`)

/* Hand it to the one that is running. What it says goes to stdout and stderr.
 * Negative: there is none, or it went without an answer; otherwise what to
 * exit with. */
int door_hand_over(const char *mac, const struct request *request);

#endif
