/*
 * Virtual keyboards: a keyboard that a program is, as a VNC server is one for
 * whoever is at its other end (zwp_virtual_keyboard_v1).
 *
 * wlroots has these as well, but reads the keymap in the memory the program
 * shares, for as long as it goes on. If that is less than the program said, or
 * it takes some of it away meanwhile, qoo is killed, and every window with it.
 * Here it is copied first.
 *
 * And a program knows which keys are pressed, but not always what is written on them: a VNC
 * server takes every keyboard for an American one. Whoever is at its other end can say what
 * they have (layouts.c). Then only the keys count, and the rest is worked out here.
 */
#include <errno.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>
#include <wlr/interfaces/wlr_keyboard.h>

#include "qoo.h"
#include "virtual-keyboard-unstable-v1-protocol.h"

#define KEYMAP_MOST (1024 * 1024) // (one is some 60 KB)

struct vkbd {
	struct wlr_keyboard keyboard;
	bool has_keymap;
	struct xkb_keymap *its; // the one the program has
	bool ours;              // but its keys write what qoo says
};

static const struct wlr_keyboard_impl keyboard_impl = {
	.name = "qoo-virtual",
};

/* What is in that file, up to `size`, as a string of our own. */
static char *text_of(int fd, uint32_t size) {
	struct stat stat;
	if (size == 0 || size > KEYMAP_MOST || fstat(fd, &stat) < 0 ||
			!S_ISREG(stat.st_mode)) { // (anything else could keep us waiting)
		return NULL;
	}
	char *text = calloc(1, (size_t)size + 1);
	size_t have = 0;
	while (text && have < size) {
		ssize_t got = pread(fd, text + have, size - have, (off_t)have);
		if (got > 0) {
			have += (size_t)got;
		} else if (got == 0) {
			break; // (there is no more of it than that)
		} else if (errno != EINTR) {
			free(text); // (half a keymap is none)
			return NULL;
		}
	}
	return text;
}

static void handle_keymap(struct wl_client *client, struct wl_resource *resource,
		uint32_t format, int32_t fd, uint32_t size) {
	struct vkbd *vkbd = wl_resource_get_user_data(resource);
	char *text = vkbd && format == WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 ?
		text_of(fd, size) : NULL;
	close(fd);
	if (!vkbd) {
		return;
	}
	struct xkb_context *context = text ? xkb_context_new(XKB_CONTEXT_NO_FLAGS) : NULL;
	struct xkb_keymap *keymap = context ? xkb_keymap_new_from_string(context, text,
		XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
	free(text);
	if (keymap && (vkbd->ours || wlr_keyboard_set_keymap(&vkbd->keyboard, keymap))) {
		vkbd->has_keymap = true;
		xkb_keymap_unref(vkbd->its);
		vkbd->its = xkb_keymap_ref(keymap);
	} else {
		wl_client_post_implementation_error(client, "that is not a keymap");
	}
	xkb_keymap_unref(keymap);
	xkb_context_unref(context);
}

/* Its keys write this from now on. (NULL: what the program says, again.) */
void qoo_vkbd_keymap(struct wlr_keyboard *keyboard, struct xkb_keymap *keymap) {
	struct vkbd *vkbd = wl_container_of(keyboard, vkbd, keyboard);
	if (keymap || vkbd->ours) {
		vkbd->ours = keymap != NULL;
		if (keymap || vkbd->its) {
			wlr_keyboard_set_keymap(keyboard, keymap ? keymap : vkbd->its);
		}
	}
}

/* The keyboard, if it may be typed on. */
static struct vkbd *ready(struct wl_resource *resource) {
	struct vkbd *vkbd = wl_resource_get_user_data(resource);
	if (vkbd && !vkbd->has_keymap) {
		wl_resource_post_error(resource, ZWP_VIRTUAL_KEYBOARD_V1_ERROR_NO_KEYMAP,
			"a keyboard has a keymap first, and keys then");
		return NULL;
	}
	return vkbd;
}

static void handle_key(struct wl_client *client, struct wl_resource *resource,
		uint32_t time, uint32_t key, uint32_t state) {
	struct vkbd *vkbd = ready(resource);
	if (vkbd && (state == WL_KEYBOARD_KEY_STATE_PRESSED ||
			state == WL_KEYBOARD_KEY_STATE_RELEASED)) {
		struct wlr_keyboard_key_event event = {
			.time_msec = time,
			.keycode = key,
			.update_state = vkbd->ours, // (else it says itself which modifiers are down)
			.state = state,
		};
		wlr_keyboard_notify_key(&vkbd->keyboard, &event);
	}
}

static void handle_modifiers(struct wl_client *client, struct wl_resource *resource,
		uint32_t depressed, uint32_t latched, uint32_t locked, uint32_t group) {
	struct vkbd *vkbd = ready(resource);
	const struct qoo_device *device = vkbd ? vkbd->keyboard.base.data : NULL;
	if (vkbd && !vkbd->ours) {
		wlr_keyboard_notify_modifiers(&vkbd->keyboard, depressed, latched, locked,
			group);
	} else if (device && qoo_device_pretended(device)) { // (a test may say them without the keys)
		wlr_keyboard_notify_modifiers(&vkbd->keyboard, depressed, latched, locked,
			vkbd->keyboard.modifiers.group);
	}
}

static void handle_destroy(struct wl_client *client, struct wl_resource *resource) {
	wl_resource_destroy(resource);
}

static const struct zwp_virtual_keyboard_v1_interface vkbd_impl = {
	.keymap = handle_keymap,
	.key = handle_key,
	.modifiers = handle_modifiers,
	.destroy = handle_destroy,
};

static void vkbd_gone(struct wl_resource *resource) {
	struct vkbd *vkbd = wl_resource_get_user_data(resource);
	if (vkbd) {
		wlr_keyboard_finish(&vkbd->keyboard); // (input.c hears of it)
		xkb_keymap_unref(vkbd->its);
		free(vkbd);
	}
}

static void handle_create(struct wl_client *client, struct wl_resource *manager,
		struct wl_resource *seat, uint32_t id) {
	struct wl_resource *resource = wl_resource_create(client,
		&zwp_virtual_keyboard_v1_interface, wl_resource_get_version(manager), id);
	if (!resource) {
		wl_client_post_no_memory(client);
		return;
	}
	/* (Of a seat that has gone it is nobody's, and does nothing.) */
	struct wlr_seat_client *of = wlr_seat_client_from_resource(seat);
	struct vkbd *vkbd = of ? calloc(1, sizeof(*vkbd)) : NULL;
	wl_resource_set_implementation(resource, &vkbd_impl, vkbd, vkbd_gone);
	if (vkbd) {
		wlr_keyboard_init(&vkbd->keyboard, &keyboard_impl, "qoo-virtual-keyboard");
		qoo_vkbd_new(wl_resource_get_user_data(manager), &vkbd->keyboard, of->seat,
			resource);
	}
}

static const struct zwp_virtual_keyboard_manager_v1_interface manager_impl = {
	.create_virtual_keyboard = handle_create,
};

static void manager_bind(struct wl_client *client, void *data, uint32_t version,
		uint32_t id) {
	struct wl_resource *resource = wl_resource_create(client,
		&zwp_virtual_keyboard_manager_v1_interface, (int)version, id);
	if (resource) {
		wl_resource_set_implementation(resource, &manager_impl, data, NULL);
	} else {
		wl_client_post_no_memory(client);
	}
}

void qoo_vkbd_init(struct qoo_server *server) {
	wl_global_create(server->display, &zwp_virtual_keyboard_manager_v1_interface, 1,
		server, manager_bind);
}
