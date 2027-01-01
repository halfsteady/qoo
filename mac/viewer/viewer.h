/*
 * qoo-mac shows the windows of Mac apps as ordinary Wayland windows.
 *
 *   main.c    the program: options, the Mac's messages, who gets them
 *   reach.c   getting to the Mac, and to it again when the line breaks
 *   link.c    the connection; wire.c the bytes on it
 *   order.c   what people ask of it: show this app, list them all
 *   door.c    a later qoo-mac handing that over; launcher.c launcher entries
 *   say.c     words for people, also when nobody reads a terminal
 *   app.c     the Mac's apps, and each one that runs: a Wayland connection
 *   input.c   what its pointer and keyboard do, told to the Mac
 *   window.c  one window: its frame of surfaces and its size
 *   video.c   pictures; keys.c keys
 *   handoff.c using a window on the Mac itself, where that is the one we are on
 *
 * Every running Mac app has a connection of its own because that is what qoo
 * gives a focus, a pointer and a clipboard to. To qoo they are as separate as
 * any two programs, though one process holds them all.
 */
#ifndef QOO_MAC_VIEWER_H
#define QOO_MAC_VIEWER_H

#include <stdbool.h>
#include <stdint.h>
#include <time.h>
#include <stdio.h>
#include <wayland-client.h>
#include <wayland-server-core.h>
#include <xkbcommon/xkbcommon.h>

#include "door.h"
#include "keys.h"
#include "launcher.h"
#include "link.h"
#include "say.h"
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
	bool ours;             // nobody asked: the launcher is kept as the Mac is
};

#define STAY_SECONDS 600  // (viewer.staying)
#define AWAY_SECONDS 1800 // (viewer.away: then its windows go)
#define REFRESH_SECONDS 2 // (viewer.refresh: there may be more of them)

struct viewer {
	struct wl_event_loop *loop;
	const char *socket;  // where the Mac is: this, or
	char *mac;           // what ssh calls it
	const char *program; // and the host's name there
	struct link *link; // NULL: not connected
	enum command_key command;
	double scale;      // pixels asked for, for each point; 0: as many as the screen has
	double first_scale; // what the host was told to begin with, this time
	bool quiet;        // it shows no windows: it was only asked for a list
	bool all;          // every app is shown
	time_t all_since;
	struct wanted *wanted; // or these
	int wanted_count;
	struct door *door;
	struct wl_list orders; // struct order: those not yet carried out
	struct launcher launcher; // how to start us again
	int refresh;       // seconds until its entries are looked after; 0: not needed
	bool listed;       // the host has named all its apps
	int linger, idle;  // seconds without a window: how many are enough, so far
	bool opened;       // there has been a window
	struct wl_list apps; // struct app
	struct wl_list instances; // struct instance
	int wake_fd;       // some window has a picture
	bool met;          // the host has said who it is
	int patience;      // seconds left for it to do so
	bool known;        // the line has worked: if it breaks it is worth mending
	bool parted;       // it has just broken
	bool lost;         // and is being mended; meanwhile all windows are grey
	bool paired;       // the door keeps its launcher entry until it is unpaired
	bool stay;         // wait for sharing to be started at the Mac, or started again
	int staying;       // seconds left for that; 0: there is no need
	int away, enough;  // seconds that it has been out of reach, and how many are enough
	int tries;         // to mend it, since it last held for a while
	struct wl_event_source *again; // the next one
	int back;          // seconds since it was; 0: every window has been found
	const char *trouble; // what is wrong with the Mac, for the titles; or NULL
	bool blind;        // macOS does not let the host see any window yet
	struct wire_status said; // of this, people have been told
	bool told;         // (there has been one)
	uint64_t pings, pongs;
	uint32_t sequence; // of the last press, key or scroll
	uint8_t clipboard; // enum wire_clipboard: what is switched on at the Mac
	uint32_t clips;    // the last CLIP
	bool handoff;      // windows can be used on the Mac itself: both sides know how
	struct room *room; // for the number that goes with it; NULL: qoo has none of that
	uint64_t secret;   // so that we know what was copied through this connection
	int status;        // what to exit with
	bool done;
};

/* What the host says of an app, running or not.
 *
 * An app, an instance or a window whose id is 0 is one from before the line
 * broke, that the host has not named again: its numbers are new each time. */
struct app {
	struct viewer *viewer;
	struct wl_list link;
	uint32_t id;
	char *bundle, *name;
	bool running;
	bool shown; // its windows have been asked for
	bool asks;         // the host says itself when a press moves a window of it
	uint8_t *icon; // PNG, as it came
	size_t icon_size;
	char *token; // whoever asked for it gets the next window
	struct wl_event_source *token_timer;
};

/* An app that runs, and its connection while it has windows. */
struct instance {
	struct viewer *viewer;
	struct wl_list link;
	uint32_t id, was; // (now, and before the line broke)
	struct app *app;

	struct wl_display *display; // NULL: no windows
	struct wl_event_source *source;
	struct wl_registry *registry;
	struct wl_compositor *compositor;
	struct wl_subcompositor *subcompositor;
	struct wl_shm *shm;
	struct wp_viewporter *viewporter;
	struct wp_fractional_scale_manager_v1 *scales; // NULL: nobody says how sharp a screen is
	struct wp_single_pixel_buffer_manager_v1 *pixels;
	struct xdg_wm_base *wm;
	struct wp_cursor_shape_manager_v1 *shapes;
	struct qoo_hands_manager_v1 *hands; // NULL: nobody says who does what
	struct qoo_handoff_manager_v1 *handoffs; // NULL: none of its windows can go over
	struct wp_presentation *presentation;
	bool handoffs_on;       // (it is switched on in qoo)
	struct xdg_activation_v1 *activation;
	struct xdg_toplevel_tag_manager_v1 *tags;
	struct wl_seat *seat;
	struct wl_data_device_manager *clipboards;
	struct wl_list windows; // struct window
	struct input *input;
	struct clip *clip;      // NULL: there are none here
	uint8_t shape;          // of the pointer, as the Mac app wants it
	struct drawing *drawing; // its own, if it has had one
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
	uint32_t id, was;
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
	struct wp_fractional_scale_v1 *sharp;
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
	double scale;               // of the screen it is on; 0: not known yet
	int asked_width, asked_height; // of the Mac, with `serial`
	double asked_scale;
	uint32_t serial;
	double offset_x, offset_y;  // of the picture in the box

	struct video *video;
	struct image_buffer buffers[VIDEO_IMAGES];
	struct video_image *next;   // decoded, not on screen
	struct video_image *current; // keep it for a fade even if the compositor lets go early
	bool released;
	struct wl_callback *frame;  // the picture in front of it is not yet shown
	uint32_t came;              // the last one that did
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
	uint32_t typed;             // when it had the keys last: qoo's number for that. (Each app
	                            // has its own line to qoo, and what comes by one can be
	                            // read before what was sent earlier by another.)
	struct caret *caret;        // NULL: the Mac has never said where it is
	struct handoff *handoff;    // NULL: it cannot be used on the Mac from here
};

/* app.c */
struct app *app_by_id(struct viewer *viewer, uint32_t id);
struct app *app_know(struct viewer *viewer, uint32_t id, struct wire_str bundle);
void app_destroy(struct app *app); // (and all that run of it)
/* Which app is meant by a name or a bundle id. NULL: none, or several. */
struct app *app_find(struct viewer *viewer, const char *name, bool *unclear);
/* Show it, and `start` it, or have it open a window. The window that comes of
 * that is for whoever has this token (NULL: nobody in particular). */
void app_ask_for(struct app *app, bool start, const char *token);
bool apps_go_to(struct viewer *viewer, const char *token);
void app_icon(struct app *app, struct wire_in body);
/* A window of it opens: whoever asked for it is to have it. */
void app_window_opens(struct app *app, struct window *window);
void apps_print(struct viewer *viewer, FILE *to);
/* It names one more, or one again: ask for that if it is one we want. */
void app_listed_late(struct app *app);
/* False: the host sends windows of an app that nobody asked for. */
bool app_asked_for(struct viewer *viewer, uint32_t id);
struct instance *instance_by_id(struct viewer *viewer, uint32_t id);
/* The one that this window is of, new or not. */
struct instance *instance_know(struct app *app, uint32_t window,
	const struct wire_window *about);
bool instance_connect(struct instance *instance); // (does nothing if it is)
/* Of the screens there are, the sharpest: pixels for each point. */
double screens_scale(void);
void instance_destroy(struct instance *instance);
/* Between turns of the loop: read what is waiting, send what is written, and
 * let go of connections nobody needs. */
void instance_tend(struct instance *instance);
/* The line has broken: what the host said counts no more, and its windows stay
 * as they are, but grey. */
void apps_lost(struct viewer *viewer);
/* It is mended: ask for the same apps as before. */
void apps_show_again(struct viewer *viewer);
/* What has not been named again goes; with `all`, also of apps that the host
 * does not name either. */
void apps_sweep(struct viewer *viewer, bool all);
/* All windows go at once: they were taken back at the Mac. */
void apps_clear(struct viewer *viewer);
/* Say in every title what is wrong with the Mac, or NULL: nothing. */
void apps_trouble(struct viewer *viewer, const char *trouble);
/* Typing and clicking was switched on at the Mac: what went before counts no more. */
void apps_can_type(struct viewer *viewer);

/* reach.c */
extern const struct link_handler host_handler; // (its `message` is main.c's)
bool host_message(void *data, uint16_t kind, uint32_t id, struct wire_in body);
/* Connect. False: errno says why not. */
bool reach(struct viewer *viewer);
/* The host has said it all: we are connected. */
void reach_done(struct viewer *viewer);
/* Somebody is waiting for the Mac: do not wait for the next try. */
void reach_hurry(struct viewer *viewer);
void reach_ping(struct viewer *viewer);
void reach_second(struct viewer *viewer); // (to be called each)
/* Between turns of the loop: see to a line that broke. */
void reach_tend(struct viewer *viewer);

/* order.c */
/* Carried out as soon as the host has named its apps. Takes the request. */
bool order_take(struct viewer *viewer, struct request *request, struct caller *caller);
void orders_ready(struct viewer *viewer); // (now it has)
/* If this Mac has its entry in the launcher, its apps are there with it: those
 * it has now. */
void order_refresh(struct viewer *viewer);
/* The Mac cannot be reached: tell those who wait at the door. */
void orders_refuse(struct viewer *viewer);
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
/* What the host says of a window, new or not. False: that cannot be. (Or one
 * from before the line broke: then that goes on.) */
bool window_told(struct viewer *viewer, uint32_t id, const struct wire_window *about);
void window_picture(struct window *window, const struct wire_picture *picture);
/* `sequence`: of the press it comes from. */
void window_ask(struct window *window, enum wire_ask what, uint32_t sequence);
void window_result(struct window *window, enum wire_result result);
void window_check_video(struct window *window);
/* It has to do without the Mac: what it shows turns grey. */
void window_fade(struct window *window);
void window_lost(struct window *window); // (and is no longer known there)
/* How much this window, from before the line broke, is like that one: 0 not. */
int window_like(const struct window *window, uint32_t id, const struct wire_window *about);
void window_title(struct window *window);
void window_destroy(struct window *window);
/* The window a menu, or a menu of a menu, belongs to. */
struct window *window_root(struct window *window);

/* input.c */
struct input *input_create(struct instance *instance);
void input_destroy(struct input *input);
void input_forget(struct input *input, struct window *window);
/* The Mac no longer knows what is held down here. */
void input_lost(struct input *input);
void input_found(struct input *input, struct window *window); // (after that)
bool input_has_keys(struct input *input); // what is typed goes to one of its windows
bool input_types_in(struct input *input, const struct window *window); // to this one
/* The Mac is locked or asleep: it lets go of everything, and until it is in use
 * again it is told nothing. */
void input_pause(struct input *input);
void input_resume(struct input *input);
void input_say_focus(struct input *input); // (once more)
void input_shape(struct input *input);
/* The last press or key: what qoo wants to see before a menu may take the
 * clicks. 0: none. */
uint32_t input_press_serial(struct input *input);
/* The same of the press the Mac knows by this number, if it is still down. */
uint32_t input_drag_serial(struct input *input, uint32_t sequence);
/* qoo has taken over a drag: as far as the Mac goes, the button is up. */
void input_drop_buttons(struct input *input);

/* Nothing more goes to the Mac from this window: what is held in it is let go of. */
void input_withhold(struct input *input, struct window *window);

/* handoff.c */
/* Before the host is met: would qoo have it? And then: does the host? */
bool handoff_offered(struct viewer *viewer);
void handoffs_met(struct viewer *viewer, uint32_t features);
void handoffs_lost(struct viewer *viewer); // (with the line to the Mac)
void handoffs_tend(struct viewer *viewer); // between turns of the loop
void handoffs_finish(struct viewer *viewer);
void handoff_listen(struct instance *instance);
void handoff_open(struct window *window); // (does nothing if it is, or cannot be)
void handoff_lost(struct window *window);
void handoff_close(struct window *window);
void handoff_draws(struct window *window); // its picture is about to be committed
void handoff_faded(struct window *window); // and that is not the Mac's any more
void handoff_locked(struct window *window); // nor is anything else, until it says so anew
void handoff_follow(struct window *window); // something about it has changed
void handoff_told(struct window *window, const struct wire_handoff_state *told);
/* False: that is not about this. */
bool handoff_result(struct window *window, const struct wire_outcome *outcome);
/* Nothing that is done in it here goes to the Mac. */
bool handoff_holds(const struct window *window);
/* It did not, and the Mac does not take its keys again before somebody types anew. That they
 * do now: true, once. */
bool handoff_waits(const struct window *window);
bool handoff_resume(struct window *window);
/* A number to compare with the one on the Mac. (What is in it is gone then.) */
void number_told(struct viewer *viewer, struct wire_match *match);
void number_forget(struct viewer *viewer);

/* caret.c */
void caret_told(struct window *window, const struct wire_caret *at);
/* Put it where it belongs now, or away. True: that is seen with the next commit of
 * the window's surface. */
bool caret_place(struct window *window);
void caret_update(struct window *window); // (that, and the commit)
void caret_destroy(struct window *window);

/* shape.c */
void shape_told(struct instance *instance, const struct wire_pointer *pointer);
/* The picture that is the pointer, and which point of it points. NULL: it is a
 * shape with a name. */
struct wl_surface *shape_drawing(struct instance *instance, int *hot_x, int *hot_y);
void shape_forget(struct instance *instance);

/* clip.c */
struct clip *clip_create(struct instance *instance);
void clip_destroy(struct clip *clip);
/* Tell the Mac what would be pasted there now, if it is to know that and does
 * not yet. */
void clip_tell(struct clip *clip);
/* This has been typed, and the Mac knows: it may be cmd-V or cmd-C. */
void clip_typed(struct clip *clip, uint32_t letter, uint8_t held);
/* The keys go elsewhere, or the Mac is locked: what was typed before that is no
 * reason any more to give the Mac anything, or to take a copy from it. */
void clip_forbid(struct clip *clip);
/* The Mac asks for the text; and it says that this app has copied something. */
void clip_wanted(struct viewer *viewer, uint32_t instance, uint32_t serial);
void clip_copied(struct instance *instance, uint32_t serial);
void clip_lost(struct clip *clip);
void clips_start(struct viewer *viewer); // (with each connection)
void clips_allowed(struct viewer *viewer, uint8_t clipboard);

#endif
