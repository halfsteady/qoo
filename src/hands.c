/*
 * Whose hands a program has in its windows (protocol/qoo-hands-v1.xml). Several cursors
 * use one program by the one seat it has (cseat.c). One that passes on what they do, as
 * the windows of Mac apps do, has to know whether that was a person or an agent; and it has
 * a use for the keys of a Mac as they are, which other programs have not (mackeys.c).
 */
#include <stdlib.h>

#include "qoo-hands-v1-protocol.h"
#include "qoo.h"

struct hands {
	struct wl_list link;
	struct wl_client *client;
	struct wl_resource *resource;
	struct told { uint32_t cursor, kind; } points, types; // (cursor 0: nothing was said yet)
	bool mac; // what it was told of the keyboard
};

static struct wl_list all;

/* A viewer forwarding input also forwards requests to close a window.
 * Replacing this compositor must not close the original at the other end. */
bool qoo_hands_client(struct wl_client *client) {
	struct hands *hands;
	wl_list_for_each(hands, &all, link) {
		if (hands->client == client) return true;
	}
	return false;
}

static struct told told_of(struct qoo_cursor *cursor) {
	/* (Also a person's own cursor, for as long as it is lent to do more than look.) */
	struct qoo_grant *grant = qoo_lent(cursor);
	bool agent = (cursor->who && cursor->who->agent) || (grant && !grant->view && !grant->guest);
	return (struct told){cursor->id, agent ? QOO_HANDS_V1_KIND_AGENT :
		cursor->who ? QOO_HANDS_V1_KIND_PERSON : QOO_HANDS_V1_KIND_UNKNOWN};
}

static bool knows_macs(const struct hands *hands) {
	return wl_resource_get_version(hands->resource) >= QOO_HANDS_V1_COMMAND_SINCE_VERSION;
}

static void tell(struct hands *hands, struct told *told, struct qoo_cursor *cursor,
		void (*send)(struct wl_resource *, uint32_t, uint32_t)) {
	struct told now = told_of(cursor);
	if (told->cursor != now.cursor || told->kind != now.kind) {
		*told = now;
		send(hands->resource, now.cursor, now.kind);
	}
}

/* It is their pointer that this program has now, or still. To be said before it is told of
 * anything they do with it. */
void qoo_hands_point(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	struct hands *hands;
	wl_list_for_each(hands, &all, link) {
		if (hands->client == cs->client && cursor) {
			tell(hands, &hands->points, cursor, qoo_hands_v1_send_pointer);
		}
	}
}

void qoo_hands_type(struct qoo_cseat *cs, struct qoo_cursor *cursor) {
	struct hands *hands;
	wl_list_for_each(hands, &all, link) {
		if (hands->client == cs->client && cursor) {
			bool mac = qoo_mac_keyboard(cursor->last_keyboard);
			if (mac != hands->mac && knows_macs(hands)) {
				hands->mac = mac;
				qoo_hands_v1_send_command(hands->resource, mac);
			}
			tell(hands, &hands->types, cursor, qoo_hands_v1_send_keyboard);
		}
	}
}

/* Does this program take a Mac's keys as they are? */
bool qoo_hands_mac(const struct qoo_cseat *cs) {
	struct hands *hands;
	wl_list_for_each(hands, &all, link) {
		if (cs && hands->client == cs->client && knows_macs(hands)) {
			return true;
		}
	}
	return false;
}

static void hands_gone(struct wl_resource *resource) {
	struct hands *hands = wl_resource_get_user_data(resource);
	wl_list_remove(&hands->link);
	free(hands);
}

static void destroy(struct wl_client *client, struct wl_resource *resource) {
	wl_resource_destroy(resource);
}

static const struct qoo_hands_v1_interface hands_impl = {.destroy = destroy};

static void get_hands(struct wl_client *client, struct wl_resource *manager, uint32_t id) {
	struct qoo_server *server = wl_resource_get_user_data(manager);
	struct hands *hands = calloc(1, sizeof(*hands));
	struct wl_resource *resource = hands ? wl_resource_create(client, &qoo_hands_v1_interface,
		wl_resource_get_version(manager), id) : NULL;
	if (!resource) {
		free(hands);
		wl_client_post_no_memory(client);
		return;
	}
	hands->client = client;
	hands->resource = resource;
	wl_list_insert(&all, &hands->link);
	wl_resource_set_implementation(resource, &hands_impl, hands, hands_gone);
	struct qoo_cseat *cs = qoo_cseat_for_client(server, client);
	if (cs) { // (somebody may be in its windows already)
		qoo_hands_point(cs, cs->pointer_owner);
		qoo_hands_type(cs, cs->keyboard_owner);
	}
}

static const struct qoo_hands_manager_v1_interface manager_impl = {
	.destroy = destroy, .get_hands = get_hands};

static void manager_bind(struct wl_client *client, void *data, uint32_t version, uint32_t id) {
	struct wl_resource *resource = wl_resource_create(client, &qoo_hands_manager_v1_interface,
		(int)version, id);
	if (!resource) {
		wl_client_post_no_memory(client);
		return;
	}
	wl_resource_set_implementation(resource, &manager_impl, data, NULL);
}

void qoo_hands_init(struct qoo_server *server) {
	wl_list_init(&all);
	wl_global_create(server->display, &qoo_hands_manager_v1_interface, 2, server, manager_bind);
}
