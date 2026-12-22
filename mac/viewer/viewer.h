/*
 * qoo-mac shows the windows of Mac apps as ordinary Wayland windows.
 *
 *   main.c    the program: options, the Mac's messages, who gets them
 *   link.c    the connection; wire.c the bytes on it
 *   order.c   what people ask of it: show this app, list them all
 *   door.c    a later qoo-mac handing that over; launcher.c launcher entries
 *   app.c     the Mac's apps, and each one that runs: a Wayland connection
 *   input.c   what its pointer and keyboard do, told to the Mac
 *   window.c  one window: its frame of surfaces and its size
 *   video.c   pictures; keys.c keys
 *
 * Every running Mac app has a connection of its own because that is what qoo
 * gives a focus, a pointer and a clipboard to. To qoo they are as separate as
 * any two programs, though one process holds them all.
 */
#ifndef QOO_MAC_VIEWER_H
#define QOO_MAC_VIEWER_H

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <wayland-client.h>
#include <wayland-server-core.h>
#include <xkbcommon/xkbcommon.h>

#include "door.h"
#include "keys.h"
#include "launcher.h"
#include "link.h"
#include "video.h"

/* An app somebody named, by its name or its bundle id. */
struct wanted {
	char *name;
	char *bundle; // of the app it is, once that is known
	bool unclear; // there are several of that name
};

/* Something asked for: with the command line, or by a later qoo-mac. */
struct order {
	struct wl_list link;
	struct viewer *viewer;
	struct request request;
	struct caller *caller; // NULL: the command line
	uint32_t *icons;       // of these apps, still to come from the Mac
	int icon_count;
	struct wl_event_source *patience; // for those
};

struct viewer {
	struct wl_event_loop *loop;
	struct link *link; // NULL: not connected
	enum command_key command;
	double scale;      // pixels asked for, for each point
	bool quiet;        // it shows no windows: it was only asked for a list
	bool all;          // every app is shown
	struct wanted *wanted; // or these
	int wanted_count;
	struct door *door;
	struct wl_list orders; // struct order: those not yet carried out
	struct launcher launcher; // how to start us again
	bool listed;       // the host has named all its apps
	int linger, idle;  // seconds without a window: how many are enough, so far
	bool opened;       // there has been a window
	struct wl_list apps; // struct app
	struct wl_list instances; // struct instance
	int wake_fd;       // some window has a picture
	bool met;          // the host has said who it is
	int patience;      // seconds left for it to do so
	uint64_t pings, pongs;
	uint32_t sequence; // of the last press, key or scroll
	int status;        // what to exit with
	bool done;
};

/* What the host says of an app, running or not. */
struct app {
	struct viewer *viewer;
	struct wl_list link;
	uint32_t id;
	char *bundle, *name;
	bool running;
	bool shown; // its windows have been asked for
	uint8_t *icon; // PNG, as it came
	size_t icon_size;
	char *token; // whoever asked for it gets the next window
	struct wl_event_source *token_timer;
};

/* An app that runs, and its connection while it has windows. */
struct instance {
	struct viewer *viewer;
	struct wl_list link;
	uint32_t id;
	struct app *app;

	struct wl_display *display; // NULL: no windows
	struct wl_event_source *source;
	struct wl_registry *registry;
	struct wl_compositor *compositor;
	struct wl_subcompositor *subcompositor;
	struct wl_shm *shm;
	struct wp_viewporter *viewporter;
	struct wp_single_pixel_buffer_manager_v1 *pixels;
	struct xdg_wm_base *wm;
	struct wp_cursor_shape_manager_v1 *shapes;
	struct xdg_activation_v1 *activation;
	struct wl_seat *seat;
	struct wl_list windows; // struct window
	struct input *input;
	uint8_t shape;          // of the pointer, as the Mac app wants it
	bool failed;            // the connection broke; end it when it is safe
	bool behind;            // it does not take all we have to say
};

struct image_buffer {
	struct window *window;
	struct wl_buffer *buffer;
	struct video_image *image; // while the compositor has it
	unsigned made;             // which memory it was made for
};

struct window {
	struct instance *instance;
	struct wl_list link;
	uint32_t id;
	struct window *parent;      // NULL also when it has gone
	uint32_t parent_id;         // as the Mac told it
	uint8_t role, can;
	char *title;
	double x, y;                // from the parent, for a menu
	double width, height;       // what the Mac says it is
	uint32_t geometry;          // its count of changes to that
	double min_width, min_height, max_width, max_height;

	/* The surface qoo knows is a plain rectangle; the picture lies on it. */
	struct wl_surface *surface, *picture;
	struct wl_subsurface *sub;
	struct wp_viewport *surface_view, *picture_view;
	struct wl_buffer *plain, *clear; // what is under the picture
	struct xdg_surface *xdg;
	struct xdg_toplevel *toplevel;
	struct xdg_popup *popup;
	uint32_t repositioned;

	bool configured, mapped;
	int box_width, box_height;  // the surface, as it is
	int told_width, told_height; // by qoo; 0: as we like
	bool held_to_size;          // (tiled, full screen: not ours to change)
	bool resizing, fullscreen;
	int asked_width, asked_height; // of the Mac, with `serial`
	uint32_t serial;
	double offset_x, offset_y;  // of the picture in the box

	struct video *video;
	struct image_buffer buffers[VIDEO_IMAGES];
	struct video_image *next;   // decoded, not on screen
	struct wl_callback *frame;  // the picture in front of it is not yet shown
	uint32_t showing, showing_usec, picture_serial, picture_geometry;
	double picture_width, picture_height, picture_corner;
	struct wl_event_source *patience; // for the first picture
	struct wl_event_source *unseen;   // a picture nobody has seen for so long
	bool resting;               // nobody sees it, and the Mac knows
	bool redrawing;             // the Mac was asked for a key picture
	uint32_t key_number;        // of the last one that came
	int failures;               // to get a picture, one after another
	struct wl_event_source *retry;
	uint8_t said;               // what we told people of it, once
};

/* app.c */
struct app *app_by_id(struct viewer *viewer, uint32_t id);
struct app *app_know(struct viewer *viewer, uint32_t id);
void app_destroy(struct app *app); // (and all that run of it)
/* Which app is meant by a name or a bundle id. NULL: none, or several. */
struct app *app_find(struct viewer *viewer, const char *name, bool *unclear);
/* Show it, and `start` it, or have it open a window. The window that comes of
 * that is for whoever has this token (NULL: nobody in particular). */
void app_ask_for(struct app *app, bool start, const char *token);
void app_icon(struct app *app, struct wire_in body);
/* A window of it opens: whoever asked for it is to have it. */
void app_window_opens(struct app *app, struct window *window);
void apps_print(struct viewer *viewer, FILE *to);
/* It names one more, or one again: ask for that if it is one we want. */
void app_listed_late(struct app *app);
/* False: the host sends windows of an app that nobody asked for. */
bool app_asked_for(struct viewer *viewer, uint32_t id);
struct instance *instance_by_id(struct viewer *viewer, uint32_t id);
struct instance *instance_know(struct app *app, uint32_t id);
bool instance_connect(struct instance *instance); // (does nothing if it is)
void instance_destroy(struct instance *instance);
/* Between turns of the loop: read what is waiting, send what is written, and
 * let go of connections nobody needs. */
void instance_tend(struct instance *instance);

/* order.c */
/* Carried out as soon as the host has named its apps. Takes the request. */
bool order_take(struct viewer *viewer, struct request *request, struct caller *caller);
void orders_ready(struct viewer *viewer); // (now it has)
/* This app's icon is there, or will never be. */
void orders_icon_settled(struct viewer *viewer, uint32_t app);
void orders_forget(struct viewer *viewer);
extern const struct door_handler order_door;

/* main.c */
/* Words from the Mac, without what would do something to a terminal. */
void put_words(FILE *to, const char *text, size_t length);

/* window.c */
struct window *window_by_id(struct viewer *viewer, uint32_t id);
struct window *window_by_surface(struct instance *instance, struct wl_surface *surface);
/* What the host says of a window, new or not. False: that cannot be. */
bool window_told(struct viewer *viewer, uint32_t id, const struct wire_window *about);
void window_picture(struct window *window, const struct wire_picture *picture);
/* `sequence`: of the press it comes from. */
void window_ask(struct window *window, enum wire_ask what, uint32_t sequence);
void window_result(struct window *window, enum wire_result result);
void window_check_video(struct window *window);
void window_destroy(struct window *window);
/* The window a menu, or a menu of a menu, belongs to. */
struct window *window_root(struct window *window);

/* input.c */
struct input *input_create(struct instance *instance);
void input_destroy(struct input *input);
void input_forget(struct input *input, struct window *window);
void input_shape(struct input *input);
/* The last press or key: what qoo wants to see before a menu may take the
 * clicks. 0: none. */
uint32_t input_press_serial(struct input *input);
/* The same of the press the Mac knows by this number, if it is still down. */
uint32_t input_drag_serial(struct input *input, uint32_t sequence);
/* qoo has taken over a drag: as far as the Mac goes, the button is up. */
void input_drop_buttons(struct input *input);

#endif
