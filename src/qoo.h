/*
 * qoo — a Wayland compositor where every cursor has its own focus.
 *
 * Vocabulary used throughout the code:
 *
 *   cursor  A qoo cursor is one independent "hand" on the desktop: a pointer
 *           position, the input devices that drive it (mice, keyboards, or a
 *           program talking to the control socket), and its own keyboard
 *           focus. Several cursors coexist; none can steal another's focus.
 *
 *   desktop Every screen has its own row of desktops and shows one of them.
 *           A window lives on one desktop of one screen. People at
 *           different screens (real ones, or virtual ones seen remotely)
 *           switch desktops without disturbing each other.
 *
 *   cseat   A "client seat". Wayland apps expect exactly one seat (one
 *           pointer + one keyboard). Instead of teaching apps about several
 *           cursors, qoo gives every app its own private wl_seat and decides,
 *           moment to moment, which cursor is driving it. Two cursors in two
 *           apps never touch each other; two cursors in the same app share
 *           that app's one seat (most recent wins).
 */
#ifndef QOO_H
#define QOO_H

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/types.h>
#include <time.h>
#include <wayland-server-core.h>
#include <wlr/backend.h>
#include <wlr/render/allocator.h>
#include <wlr/render/wlr_renderer.h>
#include <wlr/types/wlr_buffer.h>
#include <wlr/types/wlr_compositor.h>
#include <wlr/types/wlr_cursor.h>
#include <wlr/types/wlr_cursor_shape_v1.h>
#include <wlr/types/wlr_data_device.h>
#include <wlr/types/wlr_input_device.h>
#include <wlr/types/wlr_keyboard.h>
#include <wlr/types/wlr_layer_shell_v1.h>
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_pointer.h>
#include <wlr/types/wlr_primary_selection.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_server_decoration.h>
#include <wlr/types/wlr_virtual_pointer_v1.h>
#include <wlr/types/wlr_xdg_decoration_v1.h>
#include <wlr/types/wlr_xdg_foreign_registry.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <wlr/util/box.h>
#include <wlr/util/log.h>
#include <xkbcommon/xkbcommon.h>

#define QOO_BORDER 3
#define QOO_CONTROL_WIDTH 30  // one title bar button
#define QOO_BESIDE 5 // from so far outside its frame a window can be resized
#define QOO_PANEL_HEIGHT 34
#define QOO_SCROLL_MS 350 // how long two steps can be part of one gesture
#define QOO_PANEL_NARROW 640 // less than this, and there are lists only
#define QOO_MAX_FORWARDED_BUTTONS 8
#define QOO_RECENT_WINDOWS 64
#define QOO_MAX_SWALLOWED_KEYS 8
#define QOO_MAX_SENT_KEYS 8
#define QOO_SPAWN_TABLE 64
#define QOO_MAX_DESKTOPS 12
#define QOO_VISIT UINT32_MAX // the owner of a desktop with no window (visit.c)
#define QOO_MAX_PEOPLE 64
#define QOO_MAX_ACCESS QOO_MAX_PEOPLE
#define QOO_PEOPLE_SLOTS (QOO_MAX_PEOPLE + 1) // one spare for the owner if all are protected
#define QOO_GONE_SCREENS 8
#define QOO_MAX_PARKED 8

struct qoo_server;
struct qoo_cursor;
struct qoo_cseat;
struct qoo_toplevel;
struct qoo_device;
struct qoo_launcher;
struct qoo_panel;
struct qoo_layer;
struct qoo_lock;
struct qoo_notify;
struct qoo_output;
struct qoo_plane;

/* How a desktop is seen on its screen: a point p of it is at x + p * zoom. */
struct qoo_map {
	double x, y, zoom;
};

#define ZOOM_LEAST 0.05
#define ZOOM_MOST 2.0

/* A person's place on the desktop stays with it when their screen goes. */
struct own_view {
	uint32_t who;
	bool fitted; // all there was fitted in the picture, and not moved since
	double x, y, zoom;
};

/* A desktop without edges: how far the middle of the view has come from
 * where it began (whole points, and what is left over), and how big things
 * are in it (plane.c). */
struct qoo_plane_state {
	bool on;
	double x, y, rest_x, rest_y, zoom;
	struct own_view own[QOO_PEOPLE_SLOTS];
};

/* From the config file: settings for a screen, by name ("*" = every one). */
struct qoo_output_rule {
	struct wl_list link;
	char *name;
	char *settings;
};

struct qoo_kv {
	char *key, *value;
};

struct qoo_autostart {
	struct wl_list link;
	char *command;
	pid_t pid; // what it was started as
};

/* Scene nodes point back at the window or layer surface they belong to;
 * both structs begin with this tag so the two can be told apart. */
enum qoo_node_kind {
	QOO_NODE_TOPLEVEL = 1,
	QOO_NODE_LAYER,
};

enum qoo_cursor_mode {
	QOO_MODE_PASSTHROUGH,
	QOO_MODE_TITLE, // held still, possibly the first of two clicks
	QOO_MODE_MOVE,
	QOO_MODE_RESIZE,
	QOO_MODE_PAN, // an infinite desktop, or a place on its map, is in its hand
	QOO_MODE_CONTROL, // it holds one of the buttons of a title bar down
};

enum qoo_hit_part {
	QOO_HIT_NONE,
	QOO_HIT_SURFACE,
	QOO_HIT_TITLEBAR,
	QOO_HIT_BORDER,
	QOO_HIT_LAUNCHER, // a cursor's launcher (hit.launcher_owner)
	QOO_HIT_PANEL,
	QOO_HIT_EXIT,
	QOO_HIT_TOAST,    // a notification (hit.toast_id)
	QOO_HIT_OVERVIEW, // the view of all desktops
	QOO_HIT_MAP,      // the map of an infinite desktop
	QOO_HIT_BARRED,   // something that is not this cursor's to use
};

/* The buttons at the right of a title bar. */
enum qoo_control {
	QOO_CONTROL_NONE,
	QOO_CONTROL_MINIMIZE,
	QOO_CONTROL_MAXIMIZE,
	QOO_CONTROL_CLOSE,
	QOO_CONTROL_HANDOFF, // (not in the bar: "Use on this Mac", handoff.c)
};

/* Where the marks of those who are in a window are (frame.c). */
enum qoo_marks {
	QOO_MARKS_NONE,
	QOO_MARKS_BAR,  // in the title bar that qoo draws
	QOO_MARKS_TAB,  // on a tab above the frame
	QOO_MARKS_HANG, // at its very top, hanging down into it
};

/* Where a window sits when it is not floating freely. */
enum qoo_tile {
	QOO_TILE_NONE,
	QOO_TILE_MAXIMIZED,
	QOO_TILE_LEFT,
	QOO_TILE_RIGHT,
	QOO_TILE_TOP_LEFT,
	QOO_TILE_TOP_RIGHT,
	QOO_TILE_BOTTOM_LEFT,
	QOO_TILE_BOTTOM_RIGHT,
	/* (settings.reopen has them by number: more of them go here.) */
	QOO_TILE_TOP,
	QOO_TILE_BOTTOM,
	QOO_TILE_LEFT_THIRD,
	QOO_TILE_MIDDLE_THIRD,
	QOO_TILE_RIGHT_THIRD,
	QOO_TILE_COUNT,
};

/* A cursor lent to a program outside (grant.c). */
/* How what a lent cursor starts is kept from what is the person's (door.c). */
enum qoo_apart {
	QOO_APART_OPEN, // it is not: it runs as the person, like anything of theirs
	QOO_APART_DOOR, // it is only given a door of its own
	QOO_APART_BOX,  // ... and a container that holds nothing else
};

/* What somebody may do with a window: a set, in which each is there or not (access.c).
 * Whoever may do something with it sees it, and what is said has the first bit, so what
 * two rules have in common is something that is said, too. The bits are in this order so
 * that whoever sees it has QOO_SEE or more, and who sees something is there, QOO_BOX. */
enum qoo_level {
	QOO_UNSAID = 0,                // nothing was said: as in general
	QOO_NOTHING = 1 << 0,          // it is not there, for them
	QOO_OPEN = QOO_NOTHING | 1 << 1, // of a desktop, or in general: open apps there
	QOO_BOX = QOO_NOTHING | 1 << 2, // something is there
	QOO_SEE = QOO_BOX | 1 << 3,
	QOO_MOVE = QOO_SEE | 1 << 4,   // move, resize, tile it, and put it away
	QOO_USE = QOO_SEE | 1 << 5,    // click and type in it
	QOO_CLOSE = QOO_SEE | 1 << 6,
	QOO_ALL = QOO_MOVE | QOO_USE | QOO_CLOSE | QOO_OPEN,
};

static inline bool qoo_has(enum qoo_level level, enum qoo_level what) {
	return (level & what) == what;
}
/* What anybody may do of whom, of what and where nothing else was said: everything, but to
 * close what others have opened. */
#define QOO_USUAL (QOO_MOVE | QOO_USE | QOO_OPEN)

/* What was said of a window, or of what is on a desktop: for everybody, and
 * for some by name (0: nobody in that place). */
struct qoo_access {
	enum qoo_level everyone;
	bool limited; // remembered restrictions can only lower what is allowed now
	struct {
		uint32_t who;
		enum qoo_level level, inherited; // what applies here and to dialogs
		bool limited;
	} of[QOO_MAX_ACCESS];
};

/* Why somebody may do what they may. */
enum qoo_why {
	QOO_WHY_WINDOW,      // it was said of them, of this window
	QOO_WHY_OPENED,      // they opened it
	QOO_WHY_ADMIN,
	QOO_WHY_WINDOW_ALL,  // it was said of this window, for everybody
	QOO_WHY_DESKTOP,     // of them, on this desktop
	QOO_WHY_DESKTOP_ALL, // of this desktop, for everybody
	QOO_WHY_PERSON,      // it is what they may do in general
	QOO_WHY_SHARED,      // whoever has opened it lets them do just that
	QOO_WHY_KEPT,        // they are being kept to another desktop, for now
};

/* Somebody who is here, or was: a person or an agent (people.c). */
/* The desktops of one screen that somebody is being kept to, for now: by bit, of
 * the ordinary ones. */
#define QOO_MAX_KEEPS 8
struct qoo_keep {
	char screen[32];
	uint32_t on;
};

/* Somebody who signs in: may they come in, or is that still to be said? */
enum qoo_entry {
	QOO_ENTRY_IN,
	QOO_ENTRY_ASKED,
	QOO_ENTRY_OUT,
};

/* What keyboards write with, in the order they were chosen (layouts.c). */
#define QOO_LAYOUTS 4 // (a keymap has room for no more)
#define QOO_LAYOUT_WORDS 240
struct qoo_layouts {
	struct qoo_layout {
		char name[24], variant[32]; // "gr", "polytonic"
	} all[QOO_LAYOUTS];
	int n;
};

enum qoo_shortcut_style { QOO_SHORTCUTS_UNSAID, QOO_SHORTCUTS_QOO, QOO_SHORTCUTS_MAC };

struct qoo_person {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	char name[40];
	float color[4];
	bool agent;  // a program, that was lent a cursor
	bool admin;  // may do everything, and say what others may
	bool owner;  // this machine is theirs, says who signs them in: always an admin
	bool vouched; // at the main screen by a browser that is the owner's, for as long as that is there
	uint64_t enrollment; // lasting identity, independent of the display name
	bool stays;  // known by name: what was said of them outlasts their visit
	uint32_t seat; // at the main screen, by the number of their cursor
	bool outside;  // what is open to everybody is not open to them
	char account[40];     // who they are, if that was proved (signin.c); or ""
	char login[64];       // and what that is called, to be read by people
	enum qoo_entry entry; // and whether they may come in
	uint32_t asked, asked_at; // the notification that asks about it, and since when
	enum qoo_level level; // in general
	enum qoo_level most;  // and never more than this
	struct qoo_keep keep[QOO_MAX_KEEPS]; // where they are kept to, and nowhere
	int nkeeps;                          // else (0: they are not being kept)
	struct qoo_access gives; // what others may do with what they open, to begin with
	bool sends_open;         // and what goes from their Home to a shared desktop keeps that there
	enum qoo_shortcut_style shortcuts; // what their keyboard has (mackeys.c)
	char layouts[QOO_LAYOUT_WORDS]; // and what is on it, if they type on another computer
	struct qoo_had *had; // what they may do, before something was said (access.c)
	struct qoo_history *history; // recent notifications, only while known here
	bool quiet; // and no cards for them: they do not want to be disturbed
	char was_on[32];     // the screen whose desktop their own screen was at
	int was_at;          // last, and which one that was: where they come back to
	bool back_asked;     // whether to open again what was open: once in a session
	bool back_passed;    // and they want to hear no more of what others had open
};

/* Something a share has started, until it has asked what became of it (launched.c). */
#define QOO_RECEIPTS 16

struct qoo_receipt {
	uint32_t number;  // its name is made of that (0: there is nothing here)
	uint32_t launch;  // which one it was (0: its window has opened)
	uint32_t window, opening; // that window, if the share may see it, and when it opened
	uint32_t revision, locks; // how things stood then
	uint64_t began;
};

enum qoo_launched {
	QOO_LAUNCH_UNKNOWN, QOO_LAUNCH_WAITING, QOO_LAUNCH_MATCHED, QOO_LAUNCH_UNCONFIRMED,
};

/* An agent has asked for one window, as it was opened then. (A refusal is kept for a
 * minute, also when it has heard it.) */
struct qoo_window_request {
	char name[48];
	uint32_t window, opening, toast, revision, locks;
	enum qoo_level from, to;
	uint64_t finished; // when it was answered
	bool allowed, collected;
	bool withdrawn; // it went by itself: nobody has said no
};

/* What an agent can say of itself: that it works, that it waits for a person, or
 * that it has nothing to do. */
enum qoo_doing { QOO_DOING_UNSAID, QOO_DOING_WORK, QOO_DOING_WAIT, QOO_DOING_IDLE };

struct qoo_grant {
	struct wl_list link;
	uint32_t id;
	char token[41];   // the secret that proves a connection may use it
	char label[64];   // who it was shared with
	uint32_t cursor;
	bool own_cursor;  // the cursor was made for this share and ends with it
	bool used;        // the adapter has checked on the loan or a command has come
	bool paused;
	bool view;         // it may look, and nothing else
	bool fence_kept;   // it is kept to a screen only for as long as to a desktop
	uint32_t guest;    // the audience whose guest it stands for, if it does (guest.c)
	enum qoo_apart apart;
	char folder[96];  // ... and where they find their files (door.c)
	uint32_t revision; // goes up when it is paused or resumed, kept to a
	                   // screen, or kept off a desktop or a window it had
	pid_t pid;                 // the program that asked for it, if one did
	struct qoo_receipt receipts[QOO_RECEIPTS];
	uint32_t launched;         // how many of those there have been
	struct qoo_window_request requests[QOO_RECEIPTS];
	uint32_t requested;
	uint32_t clip_reads, clip_writes; // completed reads and sets, including clears
	bool clip_last_read;
	enum qoo_doing doing;      // what the agent says it is doing,
	char does[128];            // in its own words,
	time_t does_since;         // and since when
};

/* What an agent is lent: as is usual, or as was chosen for one loan. */
struct qoo_terms {
	bool view;       // to look only,
	enum qoo_level level; // or what it may do with the windows
	enum qoo_apart apart; // where its programs run
	char screen[32]; // the one screen it is kept to ("": any)
	int desktop;     // and the one desktop of that (-1: any; -2: that has gone)
	char name[48];   // what this desktop is called there
};

/* A Controlplaine server that an agent can come from. */
#define QOO_MAX_INSTALLS 12

struct qoo_install {
	uint32_t id;     // for as long as qoo runs
	char name[48];
	char url[256];
	char task[96];   // what it was last lent to
	char cpi[72];    // who it said it was when it was added ("": not asked)
	pid_t pid;       // its adapter, while one is running
	int in;          // what that adapter listens to (0: none)
	bool chosen;     // it has been told which task
	uint32_t loan;   // which grant came of it, even after it has ended
	bool failed;     // its adapter hung up before using the loan
	bool allowed;    // and that is a yes to what it asks next, for a while
	uint32_t allowed_at;
	struct qoo_terms terms; // and to what
};

/* Someone at the desk is being asked whether to lend a cursor (grant.c). */
enum qoo_ask_state { QOO_ASK_NONE, QOO_ASK_PENDING, QOO_ASK_ALLOWED, QOO_ASK_DENIED };
struct qoo_ask {
	uint32_t id;
	enum qoo_ask_state state;
	uint32_t toast; // the notification that asks
	uint32_t grant; // the share that came of it
	struct qoo_terms terms; // what it asks for
	void *asker;    // the connection that asked, while it is still there
	bool collected; // the asker has been told the answer was yes (or uses what it got)
	char label[64];
	pid_t pid;
};

/* The pointer images qoo draws (pointer.c). */
enum qoo_shape {
	QOO_SHAPE_ARROW,
	QOO_SHAPE_TEXT,
	QOO_SHAPE_VERTICAL_TEXT,
	QOO_SHAPE_POINTER,
	QOO_SHAPE_GRAB,
	QOO_SHAPE_GRABBING,
	QOO_SHAPE_MOVE,
	QOO_SHAPE_RESIZE_EW,
	QOO_SHAPE_RESIZE_NS,
	QOO_SHAPE_RESIZE_NWSE,
	QOO_SHAPE_RESIZE_NESW,
	QOO_SHAPE_COL_RESIZE,
	QOO_SHAPE_ROW_RESIZE,
	QOO_SHAPE_CROSSHAIR,
	QOO_SHAPE_CELL,
	QOO_SHAPE_WAIT,
	QOO_SHAPE_PROGRESS,
	QOO_SHAPE_NOT_ALLOWED,
	QOO_SHAPE_HELP,
	QOO_SHAPE_CONTEXT_MENU,
	QOO_SHAPE_COPY,
	QOO_SHAPE_ALIAS,
	QOO_SHAPE_ZOOM_IN,
	QOO_SHAPE_ZOOM_OUT,
	QOO_SHAPE_COUNT,
};

/* A desktop that is not on its screen but is kept going, for a program's
 * cursor that is working there (view.c). */
struct qoo_shadow {
	struct wl_list link;
	struct qoo_server *server;
	struct qoo_output *output; // the screen whose desktop it is
	int desktop;
	int slot;
	uint32_t serial;  // its own (one that comes later has another)
	uint32_t arrange; // which of those changes was the last one here
	uint32_t bar;     // ... and in its bar
	int dx, dy; // from where things would be on the screen to where they are drawn
	bool wanted, covered;
	bool quiet; // only sleeping own screens keep this desktop going
	struct wlr_output *wlr_output; // shown to nobody
	struct wlr_scene_output *scene_output;
	struct wlr_scene_tree *windows; // its windows' parent, at (dx, dy)
	struct wlr_scene_buffer *wallpaper;
	int wall_w, wall_h;
	struct qoo_panel *panel;
	struct wlr_buffer *shown; // the picture it last drew
	struct wl_listener frame, commit, destroy;
};

struct qoo_hit {
	struct qoo_toplevel *toplevel;
	struct qoo_toplevel *barred; // what is there, if that is not its to use
	enum qoo_hit_part part;
	struct wlr_surface *surface;
	struct wlr_scene_node *node;
	double sx, sy;
	uint32_t edges;
	enum qoo_control control;
	bool whole; // a title, and all of the window is that: they may not click in it
	struct qoo_layer *layer;           // surface belongs to a layer-shell client
	struct qoo_cursor *launcher_owner;
	uint32_t toast_id;
};

struct qoo_server {
	struct qoo_exit *exiting;
	struct qoo_reopen *reopen;
	struct qoo_sizes *sizes;
	struct wl_event_source *hang_timer; // which runs while an app owes us an answer (hang.c),
	bool hang_on;
	int hang_ms; // a tenth of the time it has for that
	struct wl_display *display;
	struct wl_event_loop *loop;
	struct wlr_backend *backend;
	struct wlr_backend *headless; // where virtual screens are made
	/* What is moving (anim.c). */
	struct wl_list anims, effects;
	struct wl_event_source *anim_timer;
	uint32_t anim_round;
	int keep_still; // while above 0, a screen that turns is not seen to
	struct wl_listener new_surface;     // (plane.c)
	struct wl_event_source *edge_timer; // a window held against an edge

	/* Screens that have gone, and which desktop each was showing. */
	struct {
		char screen[32];
		int desktop;
	} gone[QOO_GONE_SCREENS];
	int gone_next;
	unsigned headless_count;      // how many screens without a monitor there have been
	bool adding_virtual;
	const char *adding_name; // what it is to be called, or NULL
	/* Desktops kept going out of sight (view.c). */
	struct wlr_backend *view_backend;
	struct wl_listener view_new_output;
	struct wlr_output **view_making;
	bool view_no_room;         // for the last screen that was asked for
	struct wl_list people; // qoo_person.link: whoever is here, or was
	uint32_t next_person_id;
	char owners[24][36];   // viewers of the main screen that are the owner's, by name
	unsigned nowners;      // (how many there were: the oldest one goes first)
	struct wl_list audiences; // qoo_audience.link: other people's pictures
	struct wl_event_source *density_timer;
	time_t quiet_second; // one tick for all the sleeping screens
	struct wl_list captures;  // capture.link: how those get to them
	struct wl_global *capture_global; // partial copies for viewers
	uint32_t next_audience_id;
	bool audience_coming; // a client is being let in by an audience's own door
	struct wl_list shadows; // qoo_shadow.link
	bool views_syncing, views_again;
	uint32_t view_arrange; // counts changes to what is where out of sight, all of them
	uint32_t outputs_made; // how many screens there have been
	int desktops;                 // how many a screen starts with
	struct qoo_kv *kv;            // settings chosen while running (config.c)
	int nkv;
	bool settings_unread;         // there is a file of them, and it could not be read
	bool fullscreen_desktop;      // a full-screen window gets a desktop of its own
	bool any_full_top;            // some screen has a full-screen window on top
	/* Controlplaine installs to lend this desktop to (lend.c). */
	struct qoo_install installs[QOO_MAX_INSTALLS];
	int ninstalls;
	uint32_t install_ids;
	bool installs_loaded;
	char install_draft_name[48], install_draft_url[256]; // one being added
	pid_t agent_dying[QOO_MAX_INSTALLS]; // adapters asked to stop
	/* An install being added, while it is asked who it is; and the ones
	 * this machine's Controlplaine knows, when asked for. */
	struct {
		bool active;
		pid_t pid;
		char name[48], url[256], expect[72];
	} install_pending;
	struct {
		char name[48], url[256], cpi[72];
	} install_found[QOO_MAX_INSTALLS];
	int ninstall_found;
	int install_find;             // 0 not asked, 1 asking, 2 answered
	pid_t install_find_pid;
	char install_note[240];       // what came of the last of those
	struct wl_event_source *agent_reaper;
	struct wl_event_source *log_timer;
	struct wlr_session *session; // NULL when headless
	struct wl_listener sleep_active;
	struct wl_event_source *sleep_timer, *sleep_frame;
	bool sleep_pending;
	unsigned test_sleep_ms;
	uint32_t typing_at; // when anybody last typed in a window, or 0
	struct qoo_away *away; // what was said of the desktops of screens that are not here
	struct wlr_renderer *renderer;
	struct wlr_allocator *allocator;

	struct wlr_scene *scene;
	struct wlr_scene_output_layout *scene_layout;
	/* Bottom to top: wallpaper, [shell background, bottom], what is drawn of
	 * infinite desktops, windows, their maps, copies on the move, [shell
	 * top], panel, launchers, notifications, [shell overlay], lock screen,
	 * cursor tags. The bracketed ones hold layer-shell clients. */
	struct wlr_scene_tree *layer_bg;
	struct wlr_scene_tree *layer_shell_tree[4]; // by zwlr_layer_shell_v1_layer
	struct wlr_scene_tree *layer_plane; // the grid, and copies at another size
	struct wlr_scene_tree *layer_windows;
	struct wlr_scene_tree *layer_map;
	struct wlr_scene_tree *layer_panel;
	struct wlr_scene_tree *layer_stage; // copies on the move, and the overview
	struct wlr_scene_tree *layer_popups;
	struct wlr_scene_tree *layer_visit; // somebody's own desktop, all over a monitor
	struct wlr_scene_tree *layer_toasts;
	struct wlr_scene_tree *layer_drags; // above windows, below the lock, pointers and names
	struct wlr_scene_tree *layer_lock;
	struct wlr_scene_tree *layer_overlay;

	struct wlr_layer_shell_v1 *layer_shell;
	struct wl_listener new_layer_surface;
	struct wl_list layers; // qoo_layer.link
	struct wlr_scene_rect *bg_rect;

	int panel_height; // 0 when the panel is switched off
	struct wl_event_source *panel_idle;
	bool panel_all;   // (then: every bar, and what else says the same things)
	bool panel_named; // (then: what a window is called, wherever that is said)
	bool panel_who;   // (then: who is in which window)
	struct wl_event_source *order_idle; // the windows are to be put in order
	struct wl_event_source *clock_timer;

	struct wlr_output_layout *output_layout;
	struct wl_list outputs; // qoo_output.link
	struct qoo_home_store *home_store;
	struct wl_list homes;   // qoo_output.link, never in the monitor layout
	struct wl_listener new_output;
	struct wl_listener layout_change;
	struct wlr_output_manager_v1 *output_mgr; // display settings programs
	struct wl_listener output_mgr_apply;
	struct wl_listener output_mgr_test;
	struct wl_list output_rules; // qoo_output_rule.link
	struct wl_list screens_were; // how those were that have gone (screens.c)
	struct wl_list autostart;    // qoo_autostart.link

	struct wlr_foreign_toplevel_manager_v1 *foreign_mgr; // window list for bars
	struct wlr_xdg_foreign_registry *named; // windows that others may have dialogs for
	struct wlr_xdg_activation_v1 *activation;
	struct wl_listener request_activate;
	struct wlr_idle_inhibit_manager_v1 *idle_inhibit;
	struct wlr_idle_notifier_v1 *idle_notify;
	struct wl_listener new_inhibitor;

	bool can_restart, restart; // the launcher understands exit 85, and it was asked for
	bool locked; // the lock screen is up: no app gets input from anyone
	uint32_t locks; // how often it has been
	struct wl_list grants; // qoo_grant.link: cursors shared with programs
	uint32_t next_grant_id;
	struct wl_list doors;  // qoo_door.link: where their programs come in
	struct qoo_door *door_coming; // set only while one does
	uint32_t epoch;        // different every time qoo starts
	struct qoo_device *acting; // whose event is being dealt with (NULL: a program's, or none)
	uint32_t token_rev;    // the share revision that tokens being made carry
	struct qoo_output *ipc_fence; // the one screen the running command may see
	struct qoo_cursor *ipc_cursor; // the lent cursor the running command acts as
	struct qoo_output *ipc_frame; // it goes by a picture of that screen,
	bool ipc_bar_old;             // in which the bar is another one,
	bool ipc_menu_old;            // or what its own menu does
	void *ipc_current;     // the control connection whose command is running
	struct qoo_ask ask;
	struct qoo_lock *lock;
	struct qoo_notify *notify;

	struct wlr_xdg_shell *xdg_shell;
	struct wl_listener new_xdg_toplevel;
	struct wl_listener new_xdg_popup;
	struct wlr_xdg_decoration_manager_v1 *decoration_mgr;
	struct wl_listener new_decoration;
	struct wlr_server_decoration_manager *old_decoration_mgr;
	struct wl_listener new_old_decoration;
	struct wl_list toplevels; // qoo_toplevel.link, topmost first
	uint32_t next_toplevel_id;

	struct wlr_cursor_shape_manager_v1 *cursor_shape_mgr;
	struct wl_listener request_set_shape;

	struct wl_list cursors; // qoo_cursor.link
	struct wl_list pastes; // text which is still on its way to an app
	size_t paste_bytes;
	struct wl_list cseats;  // qoo_cseat.link
	struct wl_client *seat_for_client; // set only while a cseat's global is being created
	struct wl_listener client_created;
	struct wl_listener create_transient_seat;

	struct wl_list devices; // qoo_device.link
	struct wl_list plugs;   // qoo_plug.link: those at this machine, also when they have gone
	uint32_t next_device_id;
	struct wl_listener new_input;
	struct wlr_virtual_pointer_manager_v1 *vptr_mgr;
	struct wl_listener new_vptr;

	struct xkb_keymap *keymap;            // default keymap for physical + synthetic keyboards
	struct wlr_keyboard idle_keyboard;    // never emits keys; gives every seat a keymap
	struct qoo_layouts layouts;           // what is in that keymap (layouts.c)
	uint32_t typed_on;                    // the keyboard that was, last
	bool shared_pointer;                  // policy: every mouse drives cursor 1
	uint32_t mod;                         // WLR_MODIFIER_* used for compositor bindings
	const char *terminal_cmd; // or "": there is none (qoo_terminal_now looks again)
	bool terminal_gone;       // the one that was chosen is not installed
	char address[200];  // where others can come in, if whoever opened that has said so
	bool address_signs; // and they sign in there
	char address_macs[20]; // what that share reported when it started
	char address_why[200]; // or why nobody can come in yet, if it has said that
	bool settings_unsaved;
	const char *screenshot_cmd; // instead of qoo's own way (pick.c), or NULL

	uint64_t seq; // activity clock: bumped on every focus/key/pointer event

	/* What has been started, by whom. A launch has a number of its own: that
	 * of a cursor is given to the next one when it has gone. */
	struct qoo_launch {
		uint32_t number;
		uint64_t home; // where a delayed first window or message belongs
		pid_t pid;
		uint32_t cursor_id;
		uint32_t time;  // when
		bool used;      // a window has come of it
		bool boxed;     // it went into an agent's container
		bool orphan; // (the cursor that started it has gone)
		char what[192]; // the command, and the app's names if it was one
		char reopen_id[128]; // only for a desktop entry picked from Apps
		uint32_t reopen_person;
	} spawns[QOO_SPAWN_TABLE];
	int spawn_next;
	uint32_t launches;
	uint32_t openings; // how many windows have opened
	uint32_t cursors_made;

	int ipc_fd;
	char *ipc_path;
	struct wl_event_source *ipc_source;
	struct wl_list ipc_clients;
	struct qoo_cliplink *cliplink; // to the computer that shows this one (cliplink.c)
	uint64_t clip_order; // counts copies, everybody's
};

#define QOO_LATES 5 // (how many steps there are in what stats.c counts)
#define QOO_ASKED 7

struct qoo_output {
	struct wl_list link;
	struct qoo_server *server;
	struct wlr_output *wlr_output;
	struct qoo_panel *panel;
	struct wlr_box box;    // where it is in the layout (empty: switched off)
	uint64_t home;         // enrollment, zero on a public output
	char home_backdrop[16]; // a built-in style, or the usual background
	bool home_new;         // no window has ever been here
	bool sleeping;         // monitor dark, still in the layout
	unsigned viewers;      // watching this screen itself
	uint32_t last_local;
	/* How many points it has (screens.c). */
	bool any_size;         // a window on another computer: it takes any size
	bool fixed;            // somebody has chosen one, or it is what the screen asks for
	double hz;             // how often a second they chose, or 0
	int asks_w, asks_h, asks_mhz; // the size of that window, when it last said
	bool behind;           // ... which was while the screen was off
	bool was_off;          // and is to be again, when there is another one
	struct wl_event_source *follow;
	struct wl_listener card_change;
	struct qoo_trial *trial; // it goes back to how it was, unless they say "Keep it"
	struct wlr_box usable; // what the panel and layer-shell bars leave free
	int desktop;           // the one it is showing, from 0
	int ndesktops;         // how many it has
	char desktop_names[QOO_MAX_DESKTOPS][32];  // "" = known by its number
	/* A desktop made for one full-screen window, which goes when that window
	 * leaves full screen: the window's id, else 0. (QOO_VISIT: the last one, under what
	 * is seen of somebody's own.) */
	uint32_t desktop_owner[QOO_MAX_DESKTOPS];
	uint32_t desktop_color[QOO_MAX_DESKTOPS]; // 0: none; else 0xff000000 | rgb
	struct qoo_plane_state planes[QOO_MAX_DESKTOPS]; // the infinite ones
	struct qoo_plane *plane; // what is drawn of the one showing
	/* Who may do what with whatever is on each (access.c). For whom it is
	 * nothing, they are kept off it. */
	struct qoo_access desktop_access[QOO_MAX_DESKTOPS];
	bool covered;          // a full-screen window is on top: no panel, no bars
	bool full_top;         // (...unless a pointer at the top edge is asking for it)
	bool peek;
	struct wlr_buffer *shown; // the picture on it now (for screenshots)
	struct qoo_given *given;  // what of it the graphics card has (buffers.c)
	struct qoo_cost {         // what it has taken to draw it so far (stats.c)
		uint64_t due;         // so often it was its turn
		uint64_t pictures;    // ... and there was one to draw
		uint64_t pointers;    // ... or only the pointer, that it draws itself, to move
		uint64_t points;      // new in those pictures, all together
		uint64_t copied;      // bytes of them that went to the card
		uint64_t us, worst;   // the time they took, and the one that took longest
		uint32_t lately;      // how long one takes, as the last few went (us)
		uint32_t slow_at;     // they came late then (ms), or 0
		/* What was waited for, by enum qoo_waiting: how often and how long (us) until a picture
		 * with it was on its way, and until the monitor showed that. */
		uint64_t waits[2], waited[2], sent[2], shows[2], shown[2];
		/* A card can refuse a picture, being busy still. How often; the first of those in a row
		 * that is waiting now (us); how many were taken after that, and how long it was (us, and
		 * by lates[]). And how long after the monitor had said that the one before is on it
		 * the card was asked: [0] for those that it took, [1] for those that it refused. */
		uint64_t refused, refused_at, taken, late, late_least, late_most, flipped;
		uint32_t lates[QOO_LATES + 1], asked[2][QOO_ASKED + 1];
	} cost;
	/* The one pointer that the monitor draws itself, over the picture (hwcursor.c). */
	bool hw_can;
	struct qoo_cursor *hw;          // NULL: all of them are in the picture
	struct wlr_output_cursor *hw_is; // ... which wlroots knows as that
	uint32_t hw_crtc;               // ... and the card
	struct wlr_buffer *hw_there;    // the image that the card has now
	int hw_x, hw_y;                 // ... and where, if it was told since it has that
	bool hw_told;
	const void *hw_refused;         // an image it did not take, and when
	uint32_t hw_refused_at;
	bool hw_watched;                // somebody takes pictures of this screen; or did, then
	uint32_t hw_watched_at;
	struct wl_event_source *again; // a frame is asked for then: the screen refused a picture,
	int refused;              // ... so many times in a row; or without one there is no
	uint64_t turn, told;      // next round before then (us), nor for the apps, who had theirs then
	uint64_t asked;           // when that is, unless it is for a picture that was refused
	uint32_t arrange;         // counts changes to what is where on it
	uint32_t bar;             // ... and to what is where in its bar
	struct wlr_scene_buffer *wallpaper;
	uint64_t wallpaper_id;    // which background that is
	uint32_t serial;          // no other has had it
	bool going;               // it is being taken away: nothing starts on it
	struct qoo_slide *slide;  // it is turning from one desktop to another
	struct qoo_late {
		uint32_t at, since;      // when it drew last, and how long it has been like this
		int frames, of, row;     // so many pictures of what moves now, and of those late
		int again, level;        // so often in a row; and how much less is moved for that
	} late;                      // how well it keeps up (anim.c)
	struct qoo_overview *overview; // all its desktops are being looked at
	struct qoo_visit *visit;  // it shows a desktop of somebody's own (visit.c)
	struct qoo_cursor *swiping;
	struct wl_listener frame, present;
	struct wl_listener commit;
	struct wl_listener request_state;
	struct wl_listener destroy;
};

/* While a person holds an app drag over the bar or one of its lists. */
struct qoo_dwell {
	struct wl_event_source *timer;
	uint32_t screen, id, since;
	int kind;
	bool row, pending;
};

/* A gesture can outlive the visit or desktop where it began. */
struct qoo_gesture {
	uint32_t cursor, output;
	int desktop;
};

/* One independent pointer + keyboard focus. */
/* Where in a window somebody types, as far as can be seen from here (typing.c). */
#define QOO_TYPING_PARTS 4
struct qoo_rows { // what each row of points was like, in a part of the window
	const struct wlr_surface *surface; // (only to know it by)
	int count;
	uint64_t *sum;
};
struct qoo_typing {
	uint32_t window;
	uint32_t at, keys; // when the last key went to it, and how many have
	uint32_t asked; // when a page last wanted to know, to show that part
	bool known, seen; // (they pressed there, and it has drawn there since)
	double y;   // from the top of its frame, in points of its own
	double far; // or there, if that is seen for the next key as well (0: nowhere)
	uint32_t far_key;
	struct qoo_rows rows[QOO_TYPING_PARTS];
};

struct qoo_cursor {
	struct qoo_exit_note *exit_note;
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	uint32_t serial; // (the number above goes to another when this one has gone)
	struct qoo_person *who; // whose it is: never none
	char name[40]; // (as long as theirs can be)
	float color[4];
	bool persistent; // survives having no devices (cursor 1, control-socket cursors)
	struct wl_event_source *linger; // its mouse has gone: how long it waits for that
	uint32_t question; // the notification that asks whether it is one more person's,
	uint32_t came_from; // and the serial of the one whose mouse or keyboard it got (or 0)

	struct wlr_cursor *wlr_cursor;
	struct wl_listener motion;
	struct wl_listener motion_absolute;
	struct wl_listener button;
	struct wl_listener axis;
	struct wl_listener frame;
	struct wl_listener swipe_begin;
	struct wl_listener swipe_update;
	struct wl_listener swipe_end;
	struct wl_listener pinch_begin;
	struct wl_listener pinch_update;
	struct wl_listener pinch_end;
	struct {
		bool on;
		struct qoo_output *output;
		struct qoo_gesture own;
		char way, was; // 'x' or 'y'; overview 'o'pen or 'c'losed to begin with
		double dx, dy, vx, vy;
		uint32_t time;
	} swipe;

	/* Keyboard focus: the window this cursor types into. */
	struct qoo_toplevel *focus;
	/* A layer-shell surface (another program's launcher or bar) that has
	 * taken this cursor's keyboard for now; the window focus is kept. */
	struct qoo_layer *layer_focus;
	uint64_t focus_seq, key_seq, pointer_seq;
	uint32_t active_at; // when programs were last told that somebody is here (foreign.c)
	double scrolled; // over its launcher, short of a whole row so far
	struct qoo_overview *scroll_overview;
	double overview_scroll;
	uint32_t focus_gen; // counts changes to where this cursor's keys go
	uint32_t recent[QOO_RECENT_WINDOWS]; // what it has been in, the last one first
	int nrecent;
	struct qoo_switcher *switcher; // while it goes through them (switcher.c)
	uint32_t menu_gen;  // and to what a click in its launcher or menu does
	uint32_t unheard;   // ... and those an app did not get, for a menu in another window
	/* A lent cursor may be kept to one screen: it cannot leave it, and the
	 * windows on other screens are not its to see, click or type in. */
	struct qoo_output *fence;

	/* Pointer: the client seat this cursor is currently driving, if any. */
	struct qoo_cseat *pointer_cseat;
	struct qoo_toplevel *in; // or the widget it is in, that has no need of one
	bool widget_away; // nobody has looked at their own screen for a while
	uint32_t buttons_down;
	uint32_t forwarded[QOO_MAX_FORWARDED_BUTTONS];
	int nforwarded;
	/* Implicit grab: while a button is held, motion stays on this surface. */
	struct wlr_surface *grab_surface;
	struct wlr_scene_node *grab_node;
	struct wl_listener grab_node_destroy;

	uint32_t desktop_click_time; // for double-click on the empty desktop
	uint32_t title_click_time;   // for double-click on a title bar
	struct qoo_toplevel *title_click_toplevel;
	double click_x, click_y;     // where the first click of a pair landed
	double press_x, press_y;     // where the button now held went down

	/* Where it is. A qooer is on one desktop of its screen, and is seen and
	 * can act only while that desktop is up. When someone else turns the
	 * screen to another desktop it stays behind ("away") until its own is
	 * shown again, or, if it has a mouse or keyboard, until it uses them. */
	bool away;
	struct qoo_output *away_output;
	int away_desktop;
	uint32_t question_screen; // monitor serial when questions were last laid out
	uint32_t desks; // the serial of the last screen it was on that is not somebody's own
	enum qoo_level before_share; // effective access before a change in a menu
	bool comes_in; // they could go to the home that something is being said of (home.c)
	bool shown;                  // it can do things, and its pointer is drawn
	struct qoo_output *kept_on;  // its pointer stays on this screen (NULL: on any)
	bool in_view;                // ...on a desktop kept going out of sight
	struct wlr_scene_buffer *sprite; // its pointer there (no screen draws one)
	/* The panel item under it (-1: none), and the note about it. */
	int hover_kind;
	uint32_t hover_id;
	struct qoo_output *hover_output;
	struct qoo_dwell dwell;
	struct wlr_scene_buffer *tip;
	struct qoo_mini *tip_mini; // the desktop it is about, in small
	uint64_t tip_said; // what it says and where, in short
	uint32_t tip_gone; // when the last one went
	/* The window that they pressed and may not use, where, and until when they
	 * are told so there. (0: none.) */
	uint32_t refused, refused_till;
	enum qoo_level refused_to; // what they may not do with it: use, move or close
	bool refused_handoff;      // ... or have it on the Mac that it is of (handoff.c)
	uint32_t held_whole; // pressed as something to take, and not to click in
	/* The title bar button it is on, or holds down (QOO_MODE_CONTROL), and of which
	 * window (0: none). */
	uint32_t over_window, held_window;
	enum qoo_control over_control, held_control;
	bool over_pressed;
	double refused_x, refused_y;
	struct wl_event_source *tip_timer;
	/* Someone is pointing at its name in the panel: a ring shows where it is. */
	bool located;
	struct wlr_scene_buffer *halo;

	/* This cursor's app launcher, while open. It takes this cursor's keys. */
	struct qoo_launcher *launcher;

	struct qoo_pick *pick; // choosing what to take a picture of (pick.c)

	/* The infinite desktop it is moving about (QOO_MODE_PAN). */
	struct qoo_output *pan_output;
	int pan_desktop;
	bool pan_map, pan_moved; // by its map; it has been moved
	double pan_x, pan_y;     // where the pointer was
	uint32_t pan_scrolled;   // when it last moved one with the wheel
	uint32_t ctrl_scrolled;  // last step of a Ctrl+wheel gesture
	bool ctrl_zoom;          // it began on the desktop, outside an app
	struct qoo_gesture pinch;
	double pinch_from;       // how big things were when two fingers went down
	bool edging;             // it holds a window against the edge of one
	bool grab_plane;         // what it pressed (grab_surface) is on one

	enum qoo_cursor_mode mode;
	struct qoo_toplevel *grabbed;
	double grab_x, grab_y;
	struct wlr_box grab_box;
	bool lifted; // held partly under the panel to get at the bottom
	bool grab_above; // its title was out of sight then, above what was to be seen
	bool by_mouse;   // its mouse is moved just now
	bool trails;     // ... and what it carries is to follow (qoo_cursors_catch_up)
	uint32_t resize_edges;
	/* While dragging a window against a screen edge: where it would land. */
	enum qoo_tile snap;
	struct qoo_ring *snap_ring;

	/* This cursor's pointer images, in its colour, drawn when first needed. */
	struct wlr_buffer *images[QOO_SHAPE_COUNT];
	int hot[QOO_SHAPE_COUNT][2];
	int shape;                        // the one showing; -1: an app's own image
	struct wlr_surface *app_image;    // ... which is this (NULL: it shows none)
	int app_hot[2];
	struct wl_listener app_image_commit, app_image_destroy;
	uint32_t by_hand;                 // when a mouse of this machine moved it last, or 0
	struct wlr_scene_buffer *tag;     // little name tag that follows the arrow
	bool quiet;                       // the full-screen app hides this person's pointer
	bool tag_off;                     // ... but not now: it is on the move (hwcursor.c)
	struct wl_event_source *tag_timer;
	double tag_x, tag_y;              // where the pointer was when it was put there
	struct wlr_buffer *label;         // (held on to, so that it can be copied)

	struct qoo_device *last_pointer;  // most recently used devices
	struct qoo_device *last_keyboard;
	struct qoo_typing typing;
	struct wlr_keyboard *synth;       // keyboard driven by the control socket

	/* This cursor's clipboard (see clipboard.c). */
	struct wlr_data_source *clip;
	struct wl_listener clip_destroy;
	struct qoo_cseat *clip_from; // the app it was copied in
	uint32_t clip_grant, clip_window; // only an attributable offer, or that loan's set
	uint64_t clip_generation;
	uint64_t clip_order; // when that was, among all of them (0: never)
	struct qoo_clip_keep *clip_keep; // a bounded read of what the app offers

	struct qoo_primary *primary;
	uint64_t primary_generation;

	/* A guest's: the audience they are, and where they point in the picture
	 * they have. (What wlr_cursor says is for others to see.) */
	uint32_t guest;
	double guest_x, guest_y;
	/* It is not only a picture that they have but a screen of their own (own.c).
	 * What is in front of the windows for them is drawn there: `glass`. */
	bool own;
	/* It is in somebody's own desktop on a monitor, for whoever is at that (visit.c). For
	 * them: how many buttons that they hold it has, and which one that is. */
	struct qoo_visit *visits;
	uint32_t passed, passed_to;
	struct wlr_scene_tree *glass; // NULL: over the screens, as for all others
	struct qoo_panel *panel;      // the bar there
};

/* The serials an app was given with what one cursor did there, up to where another one
 * did something: with one of them it says later what it was asked to copy. */
#define QOO_TOLD 16
struct qoo_told {
	uint32_t first, last, at; // (and when the last one was)
	uint32_t copy_first, copy_last; // latest copy gesture in this run, including releases
	uint32_t who;             // the serial of the cursor
	uint64_t clip;            // which of its clipboards that one had then
};

struct qoo_primary_event {
	uint32_t who, first, last, at, window, opening, locks, grant, revision;
	uint64_t generation;
};

/* The private wl_seat of one client. */
struct qoo_cseat {
	struct wl_list link;
	struct qoo_server *server;
	struct wl_client *client;
	struct wlr_seat *seat;
	pid_t pid;
	/* A transient seat is only a handle for grouping a remote viewer's
	 * devices; it is not any app's seat and is not in server->cseats. */
	bool transient;
	struct qoo_door *door; // it came in by a share's own door, not the front
	bool widget; // or by the widgets'
	bool ticketed; // ... and has shown the one ticket that is for it

	struct qoo_cursor *pointer_owner;
	struct qoo_cursor *keyboard_owner;
	uint32_t reopen_launch; // other windows of the same launch
	bool had_window; // it has opened one before: an app that is running
	uint64_t left_home; // the home (or 0) that its last window to go was on,
	uint32_t left_by, left_at; // whose that was, and when
	uint64_t notice_client; // a notification can outlast the connection
	uint32_t pressed_at; // when a button was last pressed in it
	/* Does it still answer? For how many ticks it has not, and how long ago it was made to
	 * quit; whether it is to be asked again; whether it has been too long (hang.c). */
	int unanswered, ending;
	bool ask_again, hung;
	/* The cursor that last did something there that can open a window. */
	uint32_t acted_by, acted_at;
	uint32_t copy_grant, copy_revision, copy_locks, copy_window;
	struct qoo_told told[QOO_TOLD];
	unsigned int ntold; // how many there have been (the last is at ntold - 1)
	struct qoo_primary_event primary_events[QOO_TOLD];
	unsigned primary_next;
	uint32_t primary_by; // whose middle press this seat was offered text for
	bool guests; // the last to do anything at all there was a guest
	bool user;   // ... or anybody who may click and type in it, and no more
	struct wlr_data_source *offered_clip; // real source behind the current selection proxy
	uint32_t offered_at; // and its serial

	/* A native grab on this seat, and at most one foreign offer per direction. */
	struct qoo_toplevel *drag_window;
	struct wlr_scene_tree *drag_icon;
	struct wl_listener icon_gone, icon_commit;
	uint32_t drag_grant, drag_revision;
	bool keys_missed; // some went up or down in the middle of a drag
	bool going; // its client is
	struct wl_listener drag_end;
	struct qoo_drop *outgoing, *incoming;

	/* Somebody there has a Mac's shortcuts and holds Command: the key of Ctrl that the app
	 * has been told is down, for as long as it has the keyboard where it is now (0: none). */
	uint32_t command_as;
	struct wl_listener keyboard_focus;

	struct wl_listener client_destroy;
	struct wl_listener request_set_cursor;
	struct wl_listener request_set_selection;
	struct wl_listener request_set_primary_selection;
	struct wl_listener request_start_drag;
};

/* What a leaf of a window's tree is, for whoever makes a copy of it (its node's `data`;
 * NULL: something of the app's, or a picture of ours like any other). */
enum qoo_part_kind {
	QOO_PART_FACE,   // a plain surface
	QOO_PART_LINE,   // the outer line of the frame: whose the window is
	QOO_PART_LINING, // between that and what is in the window
	QOO_PART_CORNER,
	QOO_PART_MARKS,  // who is in it, and what was said of it
	QOO_PART_TITLE,
	QOO_PART_HANDOFF, // "Use on this Mac"
	QOO_PART_BUTTONS, // (`side`: at the right end of the title bar)
	QOO_PART_SHADE,  // the shadow around it
};

struct qoo_part {
	enum qoo_part_kind kind;
	const float *color; // what it is meant to have, also while it is hidden behind a copy
	int side;           // of a line: 0 to 3 for top, bottom, left and right; of a corner: which
	int lining;         // how thick that is, within a line
	int cut[2];         // and how much shorter the line is at either end, for the corners
	                    // (-1: another part of it goes on there); or how round a corner is
	bool under;         // that corner is behind one of the app's
};

/* The shadow of one thing (shade.c). */
enum qoo_shade {
	QOO_SHADE_NONE,
	QOO_SHADE_LOW,
	QOO_SHADE_HIGH, // of what is in front: somebody is in it, or it has just come up
};

struct qoo_shade_around {
	struct wlr_scene_tree *tree;
	struct wlr_scene_buffer **piece;
	int n;
	enum qoo_shade kind;
	int width, height, round[4];
	struct wlr_box seen; // the part of it that there is, from the corner of what casts it
	double scale;
	double dense; // on a screen of somebody's own: how many of its points are one (else 0)
	float opacity;
};

#define QOO_MARKS_MOST 5 // so many people are told apart on one window; then "+3"

struct qoo_toplevel {
	enum qoo_node_kind kind; // must be first
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	struct wlr_xdg_toplevel *xdg_toplevel;
	struct qoo_cseat *cseat;
	bool mapped;
	/* The launch that asked for this window, when that is known (see
	 * qoo_spawn); whether there is no doubt left whose doing it was; and when
	 * it appeared. */
	uint32_t asked_by;
	bool asked;
	uint32_t mapped_at;
	uint32_t opening;  // which one that was, of all that have opened
	uint32_t launches; // and how many things had been started before it
	/* The loan it was opened for (0: a person's), and whom that was to. */
	uint32_t loan;
	char started_by[64];
	uint32_t opened_by;       // the person or agent whose own it is, by that
	struct qoo_access access; // and what was said of it
	struct qoo_access shared; // and what they let others do with it, as far as others may
	bool share_said; // of everybody they have said that of this one: it did not come with it
	bool boxed; // it left their Home as a grey box, and nothing was said of it since
	struct qoo_access before_box; // what it was until then
	char reopen_id[128];
	char reopen_tag[129]; // a hint for its place within a launch, never for who it belongs to
	uint32_t terminal_opening; // map whose close is deferred until exit is certain
	bool closing; // somebody asked this window to close
	bool tag_closed; // the first tag or the first map, whichever came first
	uint32_t reopen_group; // exact launch of the process with these tagged windows
	bool reopen_process; // a direct start can span Wayland connections
	bool reopen_extra; // position only, never another offer
	uint32_t reopened; // the launch that placed it, if any
	bool widget;             // it lies on the desktop, below the windows (widget.c)
	bool comes_back;         // ... where the program that laid it there will have it again
	char page[32];           // ... which of its pages that program says this is
	struct qoo_hands *hands; // several people are in it at once, each by themselves

	int density, want_density; // extra detail requested for a screen of one's own, in 120ths
	uint32_t density_since;
	struct wlr_box counted; // where it was when a picture of that was last made old

	/* tree is the outer frame; surface_tree holds the client's content. */
	struct wlr_scene_tree *veil; // over what it shows, while its app does not respond
	struct qoo_handoff *handoff; // it is one of a Mac's (handoff.c)
	struct wlr_scene_tree *tree;
	struct wlr_scene_tree *surface_tree;
	struct wlr_scene_tree *content_tree; // just the toplevel, without its popups
	struct wlr_scene_tree *behind; // the frame, but for its corners and the marks
	bool behind_waits; // (it is off while more is said of what is in it)
	/* The frame, from outside: its shadow; a line in the colour of whoever is in it
	 * (top and bottom in as many parts as there are people, then the sides); the
	 * lining; and the corners, which are pictures. */
	struct qoo_shade_around shade;
	struct wlr_scene_rect *line[2 * QOO_MARKS_MOST + 2];
	struct wlr_scene_rect *lining[4];
	struct wlr_scene_rect *titlebar;
	struct wlr_scene_buffer *corner[4];
	struct qoo_part line_is[2 * QOO_MARKS_MOST + 2], lining_is[4], corner_is[4], bar_is;
	float ring[QOO_MARKS_MOST][4]; // whose it is, from left to right
	int nring;
	struct qoo_edges {
		double scale;
		int width, height; // of all of it
		int round[4], thick, nring; // how round each corner is, and how thick the line
		int under[4]; // the app has a round one there: ours is behind it
		int size[4];  // of the picture of that corner
		float ring[QOO_MARKS_MOST][4], lining[4];
	} edges; // what there is of those now
	int app_round[4];         // how round the corners are that the app has drawn
	uint32_t round_read;      // when that was looked at; 0: not yet
	bool round_twice;         // and again, once it had settled
	uint64_t round_shape;     // what it was made of then
	struct wlr_scene_buffer *marks;     // who is in it
	enum qoo_marks marks_way;
	struct wlr_scene_buffer *title;
	struct wlr_scene_buffer *controls; // minimize / maximize / close
	bool controls_plane;               // (without the middle one)
	struct {
		struct wlr_buffer *corner[4], *marks, *title, *controls;
	} held; // the pictures of those
	int content_w, content_h; // size the frame was last laid out for
	int most_w, most_h; // how large the app was last told that can be
	/* How large it was at first, by itself, and once it was open (sizes.c); and whether
	 * there was no other of that app. */
	int own_w, own_h, opened_w, opened_h;
	bool opened_maximized, alone;
	/* The sides that stay put while it is resized from the others, and the
	 * request whose answer will be the last to go by them. */
	uint32_t anchored, anchor_serial;
	int anchor_right, anchor_bottom;
	int title_h, border_w;
	float frame_color[4];
	bool hidden; // not drawn: a copy of it is, on its way here
	bool planar; // it lies on an infinite desktop, perhaps far off the screen
	int tile_x, tile_y; // tiled there: where the screenful is that it is part of

	struct wlr_xdg_toplevel_decoration_v1 *decoration;
	struct wl_listener decoration_destroy;
	struct wl_listener decoration_request_mode;
	bool ssd; // qoo draws its title bar

	bool minimized;
	enum qoo_tile tile;
	struct wlr_box saved; // frame box from before it was tiled
	bool fullscreen;       // the whole screen, no frame, over the panel
	bool on_top;           // pinned above the windows that are not
	bool sticky;           // pinned to every desktop of its screen
	char seen_by[96];      // the audiences that are shown it, by name
	struct wlr_box unfull; // frame box from before it went full screen
	/* A smaller home brought it within reach. Return it unless it has moved. */
	struct {
		uint64_t home;
		int x, y, from_x, from_y;
	} fitted;

	/* The screen and desktop it lives on. It is on screen only while that
	 * desktop is the one its screen is showing. */
	struct qoo_output *output;
	int desktop;
	/* Where it was when its screen went (switched off or unplugged),
	 * to be put back when that screen returns. Places are from the desktop's
	 * origin, and the desktop is counted among the ordinary ones. */
	struct {
		char screen[32]; // "" = it is where it was put
		int desktop;
		int x, y; // where it floats, also when freed while it waits
		bool plane;
		struct wlr_box saved, unfull;
		int tile_x, tile_y;
		enum qoo_tile tile;
		bool fullscreen;
	} home;
	/* Cursors that were typing here when its desktop was put away; they
	 * get this window back when the desktop returns. */
	uint32_t parked[QOO_MAX_PARKED];
	int nparked;

	struct wl_listener map;
	struct wl_listener unmap;
	struct wl_listener commit;
	struct wl_listener destroy;
	struct wl_listener request_move;
	struct wl_listener request_resize;
	struct wl_listener request_maximize;
	struct wl_listener request_minimize;
	struct wl_listener request_fullscreen;
	struct wl_listener request_menu;
	struct wl_listener set_title;
	struct wl_listener set_parent;

	/* Its entry in the window list that taskbars read (foreign.c). */
	struct wlr_foreign_toplevel_handle_v1 *foreign;
	struct wlr_output *foreign_output;
	struct wl_listener foreign_activate;
	struct wl_listener foreign_close;
	struct wl_listener foreign_minimize;
	struct wl_listener foreign_maximize;
};

/* A surface from a layer-shell client: a bar, wallpaper, notification or
 * launcher drawn by some other program. */
struct qoo_layer {
	enum qoo_node_kind kind; // must be first
	struct wl_list link;
	struct qoo_server *server;
	struct wlr_layer_surface_v1 *layer_surface;
	struct wlr_scene_layer_surface_v1 *scene;
	struct qoo_cseat *cseat;
	struct qoo_output *output;
	bool mapped;
	/* The lent cursor whose program this is, if one started it. While that
	 * cursor works on a desktop out of sight, this is out of sight too. */
	uint32_t lent_to;
	bool put_away;
	/* What there was of it when a picture of that was last made old. */
	struct wlr_box counted;
	int counted_in;
	struct wl_listener map;
	struct wl_listener unmap;
	struct wl_listener commit;
	struct wl_listener destroy;
	struct wl_listener new_popup;
};

enum qoo_device_kind {
	QOO_DEVICE_POINTER,
	QOO_DEVICE_KEYBOARD,
};

#define QOO_GUEST_HEARS 5 // the events of a guest's pointer
#define QOO_KNOBS 9 // what there is to set about a mouse (mice.c)

struct qoo_device {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	enum qoo_device_kind kind;
	struct wlr_input_device *wlr_device;
	/* Devices that share a group (the nodes of one physical device, or one
	 * remote-desktop client) start out on the same cursor. */
	void *group;
	bool virtual_device;
	struct wl_client *by; // the program that made it, if one did
	bool owners; // and that shows the main screen to whoever this machine belongs to
	bool synthetic;
	bool shut; // whoever has it was shown out: it does nothing
	uint32_t guest; // it came in by this audience's door, and moves no other cursor
	struct wl_listener guest_on[QOO_GUEST_HEARS], guest_going;
	uint32_t guest_in; // while it goes: the window they typed in
	const struct wl_client *guest_by; // which of those who look at that screen
	struct wlr_output *output; // a remote viewer's pointer stays on its screen
	bool absolute; // it says where on a screen, as a tablet does, and not how far
	bool watching; // a viewer on a transient seat holds the monitor awake
	struct qoo_cursor *cursor; // NULL: a keyboard waiting for its first key press
	struct qoo_plug *plug; // which one it is, of those at this machine (devices.c)
	struct wl_listener destroy;

	struct wlr_keyboard *keyboard;
	struct qoo_layouts layouts; // what qoo has it write (none: whoever has made it says so),
	int layout;                 // and with which of them it does now
	struct wl_listener key;
	struct wl_listener modifiers;
	uint32_t swallowed[QOO_MAX_SWALLOWED_KEYS];
	int nswallowed;
	struct qoo_sent {  // with a Mac's shortcuts: a key that is down, and
		uint32_t code, as; // which one the app was told of instead,
		uint32_t held, mods; // with what down here, and there
		uint32_t focus_gen; // (of its cursor: it was in that app then)
	} sent[QOO_MAX_SENT_KEYS]; // the last one last
	int nsent;
	uint32_t held[WLR_KEYBOARD_KEYS_CAP]; // on a guest's: the keys that are down
	int nheld;

	double scroll; // a mouse: how far what is under it goes, against what it says (0: as far)
	double pretends[QOO_KNOBS]; // and how one that a test pretends to have is set (mice.c)

	/* An unassigned pointer listens for its first event ("waking"). */
	bool waking;
	struct wl_listener wake_motion;
	struct wl_listener wake_motion_absolute;
	struct wl_listener wake_button;
	struct wl_listener wake_axis;
};

/* config.c */
void qoo_config_load(struct qoo_server *server);
void qoo_config_say(struct qoo_server *server);
const char *qoo_setting_get(struct qoo_server *server, const char *key);
const char *qoo_desktop_setting_screen(const char *key);
void qoo_copy_desktop_settings(struct qoo_output *out, const char *from);
bool qoo_setting_known(const char *key);
/* Stored lists without live setting callbacks. Put every row, then save once. */
void qoo_setting_put(struct qoo_server *server, const char *key, const char *value);
void qoo_settings_save(struct qoo_server *server);
void qoo_setting_set(struct qoo_server *server, const char *key,
	const char *value);
void qoo_settings_describe(struct qoo_server *server, FILE *out);

void qoo_settings_path(char *path, size_t size);
int qoo_save_private(const char *path, const char *text, size_t size); // zero or errno
bool qoo_save_state(const char *path, const char *tmp, const char *text);

/* hang.c */
void qoo_hang_init(struct qoo_server *server);
void qoo_hang_finish(struct qoo_server *server);
void qoo_hang_ask(struct qoo_cseat *cs);
bool qoo_responds(const struct qoo_toplevel *toplevel);
void qoo_toplevel_dim(struct qoo_toplevel *toplevel); // (or no more, as things are)
int qoo_force_count(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_force_quit(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);

/* sizes.c */
void qoo_sizes_init(struct qoo_server *server, const char *base);
void qoo_sizes_finish(struct qoo_server *server);
bool qoo_sizes_snapshot(struct qoo_server *server);
bool qoo_sizes_save(struct qoo_server *server);
void qoo_sizes_changed(struct qoo_server *server);
void qoo_sizes_forgotten(struct qoo_server *server, uint32_t who, const char *person);
bool qoo_sizes_find(struct qoo_toplevel *w, bool first, int *width, int *height,
	bool *maximized);
void qoo_sizes_note(struct qoo_toplevel *w);

/* exit.c and exitnote.c */
enum qoo_exit_action { QOO_EXIT_QUIT, QOO_EXIT_RESTART, QOO_EXIT_OFF, QOO_EXIT_REBOOT };
struct qoo_exit_waiting {
	const char *action, *after, *about;
	bool admin, requester, save_failed;
	uint32_t generation;
	int count;
	struct qoo_blocker {
		uint32_t id;
		char label[160], absent[40];
		bool show, hung;
	} rows[4];
};
bool qoo_exit_waiting(struct qoo_cursor *cursor, struct qoo_exit_waiting *info);
void qoo_exit_answer(struct qoo_cursor *cursor, uint32_t id, bool anyway);
void qoo_exit_notes(struct qoo_server *server);
void qoo_exit_note_describe(struct qoo_cursor *cursor, FILE *out);
void qoo_exit_note_follow(struct qoo_cursor *cursor);
void qoo_exit_note_drop(struct qoo_cursor *cursor);
bool qoo_exit_note_at(struct qoo_cursor *cursor, double x, double y);
void qoo_exit_note_press(struct qoo_cursor *cursor, double x, double y);
void qoo_exit_note_private(struct qoo_cursor *cursor, pixman_region32_t *hidden);
const char *qoo_exit_begin(struct qoo_server *server, struct qoo_cursor *by,
	enum qoo_exit_action action, bool now);
int qoo_exit_terminals(struct qoo_server *server);
void qoo_exit_status(struct qoo_server *server, FILE *out);
void qoo_exit_finish(struct qoo_server *server);
void qoo_exit_locked(struct qoo_server *server);
void qoo_exit_input(struct qoo_toplevel *w, struct qoo_cursor *cursor);
void qoo_exit_power_done(struct qoo_server *server, bool ok);
bool qoo_hands_client(struct wl_client *client);

/* reopen.c */
struct qoo_app;
void qoo_reopen_init(struct qoo_server *server);
bool qoo_reopen_freeze(struct qoo_server *server, bool without_save);
void qoo_reopen_closing(struct qoo_toplevel *w);
unsigned qoo_reopen_thaw(struct qoo_server *server);
bool qoo_reopen_frozen(struct qoo_server *server);
void qoo_reopen_finish(struct qoo_server *server);
bool qoo_reopen_key(char key[44], struct qoo_person *who);
bool qoo_reopen_known(struct qoo_server *server, char *key, uint32_t *id);
bool qoo_reopen_word(const char *s, size_t size);
bool qoo_reopen_ordinary(struct qoo_toplevel *w);
bool qoo_reopen_read(const char *path, char *text, size_t size);
void qoo_reopen_changed(struct qoo_server *server);
void qoo_reopen_renumber(struct qoo_output *out, int index, int by);
void qoo_reopen_plane(struct qoo_output *out, int desktop, bool on);
int qoo_reopen_count(struct qoo_cursor *cursor);
void qoo_reopen_answer(struct qoo_cursor *cursor, bool all);
void qoo_reopen_forget(struct qoo_cursor *cursor);
bool qoo_launch_process(struct qoo_launch *launch, pid_t pid);
bool qoo_agent_started(struct qoo_server *server, pid_t pid);
pid_t qoo_parent_pid(pid_t pid);
void qoo_reopen_forgotten(struct qoo_server *server, uint32_t id);
void qoo_reopen_removed(struct qoo_server *server, uint32_t seat);

/* often.c */
void qoo_often_forget(struct qoo_server *server, struct qoo_person *who);

void qoo_reopen_ask(struct qoo_cursor *cursor);
uint32_t qoo_reopen_start(struct qoo_cursor *cursor, const struct qoo_app *app, bool several);
void qoo_reopen_terminal(struct qoo_cursor *cursor);

/* power.c: this computer's own switch */
enum qoo_power { QOO_POWER_OFF, QOO_REBOOT, QOO_POWERS };
void qoo_power_init(struct qoo_server *server);
void qoo_power_finish(void);
void qoo_power_look(struct qoo_server *server);
bool qoo_power_can(struct qoo_server *server, enum qoo_power what);
void qoo_power_do(struct qoo_cursor *by, enum qoo_power what);
bool qoo_power_lights(struct qoo_server *server);
int qoo_power_brightness(struct qoo_server *server, int by);

/* sound.c (and what is only for that: sound.h) */
void qoo_sound_init(struct qoo_server *server);
void qoo_sound_finish(void);
bool qoo_media_key(struct qoo_device *device, uint32_t keycode);

/* svg.c */
void qoo_svg_init(struct qoo_server *server);
void qoo_svg_finish(void);

/* terminal.c */
const char *qoo_terminal_now(struct qoo_server *server);
char *qoo_terminal_alone(const char *command);
char *qoo_terminal_boxed(const char *terminal, const char *command);

#define QOO_REOPEN_MS 30000 // that long an app may take to come (as its token may)
void qoo_reopen_access_changed(struct qoo_toplevel *w);
void qoo_reopen_limits(struct qoo_toplevel *w, struct qoo_launch *launch);
void qoo_reopen_gone(struct qoo_toplevel *w);
bool qoo_reopen_guessed(struct qoo_server *server, struct qoo_launch *launch);
bool qoo_reopen_mapped(struct qoo_toplevel *w, struct qoo_cursor *cursor,
	struct qoo_launch *launch, bool by_name);

/* lock.c: the lock screen */
void qoo_lock_init(struct qoo_server *server);
bool qoo_lock(struct qoo_server *server);
bool qoo_lock_available(struct qoo_server *server);
void qoo_lock_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
	struct wlr_keyboard_key_event *event);
void qoo_lock_layout(struct qoo_server *server);
void qoo_lock_layouts(struct qoo_server *server);
void qoo_lock_describe(struct qoo_server *server, FILE *out);
void qoo_lock_set_after(struct qoo_server *server, double minutes);

/* notify.c: notifications */
struct wlr_xdg_activation_token_v1;
void qoo_notify_activate(struct qoo_toplevel *w, struct wlr_xdg_activation_token_v1 *token);
void qoo_notify_init(struct qoo_server *server);
void qoo_history_free(struct qoo_history *h);
uint32_t qoo_notify_ask(struct qoo_server *server, const char *about,
	const char *no, const char *yes, const char *summary,
	const char *body, int timeout_ms);
uint32_t qoo_notify_window(struct qoo_server *server, const char *who, const char *summary,
	const char *body);
void qoo_notify_private(struct qoo_cursor *cursor, pixman_region32_t *hidden);
void qoo_banner_signin(struct qoo_server *server, uint32_t id);
uint32_t qoo_notify_from(struct qoo_toplevel *toplevel, const char *summary,
	const char *body);
uint32_t qoo_notify_self(struct qoo_server *server, pid_t pid, const char *about,
	const char *summary, const char *body);
void qoo_notify_picture(struct qoo_server *server, struct qoo_cursor *cursor,
	const char *summary, const char *body, const char *path, const uint32_t *small,
	int width, int height);
uint32_t qoo_notify_show(struct qoo_server *server, struct qoo_cursor *cursor,
	const char *summary, const char *body);
uint32_t qoo_notify_tell(struct qoo_server *server, struct qoo_cursor *cursor,
	const char *summary, const char *body);
const char *qoo_notify_add_bus(struct qoo_server *server, const char *path);
void qoo_notify_dismiss(struct qoo_server *server, uint32_t id);
struct qoo_cursor *qoo_at_the_desk(struct qoo_server *server);
void qoo_notify_click(struct qoo_cursor *cursor, uint32_t id, uint32_t button,
	double lx, double ly);
uint32_t qoo_notify_at(struct qoo_server *server, double lx, double ly);
void qoo_banner_moved(struct qoo_cursor *by, struct qoo_toplevel *window);
void qoo_banner_press(struct qoo_cursor *cursor, uint32_t id, uint32_t button);
bool qoo_notify_may(struct qoo_cursor *cursor, uint32_t id);
void qoo_notify_forget_cursor(struct qoo_server *server, uint32_t cursor);
void qoo_notify_relayout(struct qoo_server *server, bool redraw);
void qoo_notify_people(struct qoo_server *server, struct qoo_cursor *moved);
void qoo_notify_describe(struct qoo_server *server, FILE *out);

/* sleep.c */
void qoo_sleep_init(struct qoo_server *server);
void qoo_sleep_finish(struct qoo_server *server);
int qoo_sleep_minutes(struct qoo_server *server);
void qoo_sleep_changed(struct qoo_server *server);
bool qoo_sleep_hold(struct qoo_output *output, bool hold);
bool qoo_sleep_input(struct qoo_server *server);
bool qoo_sleep_picture(struct qoo_output *output);
void qoo_sleep_schedule(struct qoo_output *output);

/* output.c */
bool qoo_output_enabled(struct qoo_output *output);
bool qoo_output_changed(struct qoo_output *output);
bool qoo_output_draw(struct qoo_output *output);
void qoo_output_init(struct qoo_server *server);
/* Personal desktops. The server's homes are qoo_outputs on a separate
 * list. An archived home has a nonzero home but no current owner. */
struct qoo_output *qoo_home_of(struct qoo_person *who);
struct qoo_output *qoo_cursor_desks(struct qoo_cursor *cursor);
int qoo_homes_for(struct qoo_cursor *by, struct qoo_output **homes, int most);
void qoo_home_words(struct qoo_output *home, struct qoo_cursor *by, char *text, size_t size,
	bool capital);
const char *qoo_home_owner_name(struct qoo_output *home);
bool qoo_home_shared(struct qoo_output *home);
void qoo_home_used(struct qoo_output *out);
bool qoo_homes_stuck(struct qoo_server *server);
#define QOO_HOMES_STUCK "Nobody can be forgotten now: the file with everybody’s own desktops " \
	"(settings.homes) cannot be read, and they would be in it still."
bool qoo_home_untold(struct qoo_cursor *reader, struct qoo_toplevel *window);
bool qoo_window_carry(struct qoo_cursor *by, struct qoo_toplevel *window, struct qoo_output *to);
struct qoo_person *qoo_home_owner(struct qoo_output *output);
bool qoo_home_visit(struct qoo_cursor *cursor, struct qoo_person *who);
bool qoo_home_archive_visit(struct qoo_cursor *cursor, uint32_t serial);
bool qoo_home_manage(struct qoo_cursor *cursor, struct qoo_output *output);
struct qoo_output *qoo_place_by_name(struct qoo_server *server, const char *name);
bool qoo_home_name(const char *name);
bool qoo_home_backdrop(struct qoo_output *out, const char *id);
bool qoo_home_has_windows(struct qoo_output *out);
void qoo_home_location(FILE *out, struct qoo_output *output);
struct qoo_person *qoo_enrolled(struct qoo_server *server, uint64_t id);
void qoo_homes_init(struct qoo_server *server);
void qoo_homes_finish(struct qoo_server *server);
struct qoo_output *qoo_home_host(struct qoo_server *server, uint64_t id);
struct qoo_output *qoo_home_create(struct qoo_server *server, uint64_t id);
void qoo_home_letting(struct qoo_output *home);
void qoo_home_let(struct qoo_output *home);
bool qoo_home_size_valid(int width, int height);
bool qoo_home_resize(struct qoo_output *out, int width, int height, int bar);
bool qoo_view_home_room(struct qoo_output *out, int width, int height);
bool qoo_own_touch(struct qoo_cursor *cursor);
int qoo_own_bar(struct qoo_cursor *cursor);
void qoo_own_match_home(struct qoo_cursor *cursor, struct qoo_output *out);
const char *qoo_homes_records(struct qoo_server *server, bool views);
bool qoo_homes_update(struct qoo_server *server, bool views, const char *records, bool later);
void qoo_homes_tick(struct qoo_server *server);
struct qoo_output *qoo_reopen_home(struct qoo_server *server, struct qoo_launch *launch);
void qoo_homes_freeze(struct qoo_server *server, bool frozen);
bool qoo_homes_save(struct qoo_server *server);
void qoo_homes_save_later(struct qoo_server *server);
void qoo_homes_say(struct qoo_server *server, struct qoo_cursor *cursor);
struct qoo_output *qoo_home_make(struct qoo_person *who);
void qoo_home_forget(struct qoo_person *who);
void qoo_homes_describe(struct qoo_server *server, struct qoo_cursor *by, FILE *out);

struct qoo_output *qoo_output_by_name(struct qoo_server *server,
	const char *name);
const char *qoo_output_configure(struct qoo_output *output,
	const char *settings);
const char *qoo_output_change(struct qoo_output *output, const char *settings);
void qoo_output_rules(struct qoo_output *output);
const char *qoo_transform_name(enum wl_output_transform transform);
void qoo_output_describe(struct qoo_server *server, FILE *out);
void qoo_output_usable_box(struct qoo_server *server, double lx, double ly,
	struct wlr_box *box);
/* The screen under a point, or the nearest one. */
struct qoo_output *qoo_output_at(struct qoo_server *server, double lx,
	double ly);
/* Virtual screens: no monitor behind them, but they can be viewed remotely. */
void qoo_output_setup_virtual(struct qoo_server *server);
const char *qoo_output_add_virtual(struct qoo_server *server, int width,
	int height, const char *name, struct qoo_output **added);
const char *qoo_output_remove_virtual(struct qoo_output *output);

/* screens.c: what is chosen for each screen, and what it asks for itself */
void qoo_screen_added(struct qoo_output *output);
void qoo_screen_gone(struct qoo_output *output);
void qoo_screen_woke(struct qoo_output *output);
void qoo_screen_settle(struct qoo_output *output);
bool qoo_screen_is_window(struct wlr_output *wlr_output);
bool qoo_screen_any_size(struct qoo_output *output);
bool qoo_screen_asks(struct qoo_output *output, int *width, int *height, int *mhz);
/* The screen that a setting is about ("output.NAME"), or NULL. */
const char *qoo_screen_setting(const char *key);
void qoo_screen_obey(struct qoo_server *server, const char *name);

/* desktop.c: desktops, and which screen a window belongs to */
void qoo_desktop_init(struct qoo_server *server);
void qoo_desktop_output_init(struct qoo_output *output);
void qoo_desktop_label(struct qoo_output *output, int desktop, char *label,
	size_t size);
void qoo_desktop_words(struct qoo_output *output, int desktop,
	struct qoo_cursor *reader, char *text, size_t size, bool capital);
void qoo_desktop_set_name(struct qoo_output *output, int desktop,
	const char *name);
int qoo_desktop_insert(struct qoo_output *output, int index, const char *name,
	uint32_t owner);
bool qoo_desktop_remove(struct qoo_output *output, int index);
bool qoo_desktop_cover(struct qoo_output *output, struct qoo_cursor *by);
void qoo_desktop_uncover(struct qoo_output *output, int desktop, struct qoo_cursor *by);
bool qoo_desktop_removable(struct qoo_output *output, int index);
struct qoo_output *qoo_cursor_output(struct qoo_cursor *cursor);
bool qoo_toplevel_on_current(struct qoo_toplevel *toplevel);
bool qoo_toplevel_place(struct qoo_toplevel *toplevel, bool *moved);
void qoo_toplevel_update_visibility(struct qoo_toplevel *toplevel);
/* Show another desktop on a screen. `by` (may be NULL) asked for it; with
 * `take`, the window that cursor is in comes along. */
void qoo_desktop_go(struct qoo_output *output, int desktop,
	struct qoo_cursor *by, bool take);
void qoo_toplevel_send_to_desktop(struct qoo_toplevel *toplevel, int desktop);
void qoo_toplevel_send_to_output(struct qoo_toplevel *toplevel,
	struct qoo_output *output);
void qoo_toplevel_send_to(struct qoo_toplevel *toplevel, struct qoo_output *output, int desktop);
void qoo_toplevel_send_out(struct qoo_toplevel *toplevel, struct qoo_output *output, int desktop,
	bool box);
void qoo_toplevel_send_direction(struct qoo_toplevel *toplevel,
	enum wlr_direction direction);
/* A window is being dragged: it belongs to the screen it is dragged onto. */
void qoo_toplevel_follow(struct qoo_toplevel *toplevel, double lx, double ly);
void qoo_desktop_layout_changed(struct qoo_server *server);
void qoo_desktop_output_gone(struct qoo_output *output);
void qoo_desktop_describe(struct qoo_server *server, FILE *out);
void qoo_desktops_save(struct qoo_output *output);
void qoo_desktops_obey(struct qoo_server *server);

/* layer.c: surfaces from layer-shell clients */
void qoo_layer_init(struct qoo_server *server);
void qoo_layer_arrange(struct qoo_output *output);
void qoo_layer_covered(struct qoo_output *output);
void qoo_layer_sync_lent(struct qoo_server *server);
void qoo_layer_cursor_gone(struct qoo_server *server, uint32_t id);
void qoo_layer_output_destroy(struct qoo_output *output);
void qoo_layer_describe(struct qoo_server *server, FILE *out);
bool qoo_layer_hit_test(struct qoo_server *server, int shell_layer, double lx,
	double ly, struct qoo_hit *hit);

/* anim.c */
typedef void (*qoo_anim_step)(void *data, double t);
typedef void (*qoo_anim_done)(void *data);
struct qoo_effect;
void qoo_anim_init(struct qoo_server *server);
bool qoo_anim_on(void);
bool qoo_anim_can(struct qoo_output *output);
/* How long things take, in milliseconds: quick is what answers right where somebody is,
 * short what appears or goes, medium what is seen to go from one place to another. */
enum qoo_pace { QOO_QUICK = 100, QOO_SHORT = 160, QOO_MEDIUM = 240 };
enum qoo_way {
	QOO_COMES,  // to where it is wanted: fast at first, and gently to a stop
	QOO_LEAVES, // out of the way (in four fifths of the time)
	QOO_GOES,   // from here to there
};
bool qoo_anim_less(struct qoo_output *output);
const char *qoo_anim_how(struct qoo_output *output);
void qoo_anim_again(struct qoo_server *server);
void qoo_anim_frame(struct qoo_output *output);
struct qoo_anim *qoo_anim_go(struct qoo_output *output, double ms, enum qoo_way way,
	qoo_anim_step step, qoo_anim_done done, void *data);
struct qoo_anim *qoo_anim_start(struct qoo_output *output, int ms,
	qoo_anim_step step, qoo_anim_done done, void *data);
void qoo_anim_finish(struct qoo_anim *anim);
void qoo_anim_cancel(struct qoo_anim *anim);
void qoo_anim_tick(struct qoo_server *server);
bool qoo_anim_busy(struct qoo_output *output);
void qoo_anim_settle(struct qoo_server *server, struct qoo_output *output);
void qoo_anim_output_gone(struct qoo_output *output);
void qoo_effects_drop_on(struct qoo_output *output);
void qoo_effect_open(struct qoo_toplevel *toplevel);
void qoo_effect_close(struct qoo_toplevel *toplevel);
void qoo_effect_tuck(struct qoo_toplevel *toplevel, bool away);
void qoo_effect_reshape(struct qoo_toplevel *toplevel);
void qoo_effect_reshape_to(struct qoo_toplevel *toplevel, const struct wlr_box *box);
void qoo_effect_drop(struct qoo_toplevel *toplevel);
void qoo_fade_in(struct qoo_output *output, struct wlr_scene_buffer *node);
void qoo_fade_out(struct qoo_output *output, struct wlr_scene_buffer *node);
void qoo_glide(struct qoo_output *output, struct wlr_scene_buffer *node, int x, int y,
	bool anew, int dx, int dy);
void qoo_slide(struct qoo_output *output, int from, int to);
void qoo_slide_hold(struct qoo_output *output, double pos);
void qoo_slide_return(struct qoo_output *output);
void qoo_slide_drop(struct qoo_output *output);

/* plane.c: infinite desktops */
struct own_view *qoo_plane_own(struct qoo_output *output, int desktop,
	uint32_t who, bool make);
void qoo_plane_init(struct qoo_server *server, struct wlr_compositor *compositor);
bool qoo_plane_on(struct qoo_output *output, int desktop);
void qoo_plane_bring_in(struct wlr_box *frame, const struct wlr_box *all,
	const struct wlr_box *room);
bool qoo_plane_set(struct qoo_output *output, int desktop, bool on);
void qoo_plane_set_all(struct qoo_server *server, bool on);
bool qoo_plane_usual(void);
bool qoo_plane_everywhere(struct qoo_server *server);
bool qoo_toplevel_full_apart(struct qoo_toplevel *toplevel);
bool qoo_toplevel_on_plane(struct qoo_toplevel *toplevel);
void qoo_plane_map(struct qoo_output *output, int desktop, struct qoo_map *map);
void qoo_toplevel_map(struct qoo_toplevel *toplevel, struct qoo_map *map);
void qoo_plane_gone(struct qoo_output *output, int desktop, double *x, double *y);
uint64_t qoo_surface_number(struct wlr_surface *surface);
bool qoo_surface_drawn(struct wlr_surface *surface, uint32_t since,
	pixman_region32_t *where);
void qoo_map_box(const struct qoo_map *map, struct wlr_box *box);
void qoo_map_back(const struct qoo_map *map, struct wlr_box *box);
void qoo_plane_point(struct qoo_cursor *cursor, double lx, double ly, double *x,
	double *y);
void qoo_plane_point_for(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
	double lx, double ly, double *x, double *y);
bool qoo_plane_in_view(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_plane_area(struct qoo_cursor *cursor, struct wlr_box *area);
void qoo_plane_area_for(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
	bool now, struct wlr_box *area);
struct wlr_scene_tree *qoo_plane_tree(struct qoo_output *output);
bool qoo_plane_copying(struct qoo_output *output);
bool qoo_plane_near(struct qoo_toplevel *toplevel);
void qoo_plane_touch(struct qoo_output *output);
void qoo_plane_sync(struct qoo_output *output);
void qoo_plane_touch_all(struct qoo_server *server);
void qoo_plane_tick(struct qoo_output *output);
bool qoo_plane_waits(struct qoo_output *output);
void qoo_plane_flush(struct qoo_server *server);
void qoo_plane_frame_done(struct qoo_output *output, struct timespec *now);
void qoo_plane_settle(struct qoo_output *output);
void qoo_plane_output_gone(struct qoo_output *output);
bool qoo_plane_movable(struct qoo_cursor *cursor);
void qoo_plane_step(struct qoo_cursor *cursor, int by, bool here);
void qoo_plane_toggle(struct qoo_cursor *cursor, bool here);
bool qoo_plane_nudge(struct qoo_cursor *cursor, int dx, int dy);
void qoo_plane_reveal(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_plane_grab(struct qoo_cursor *cursor);
void qoo_plane_drag(struct qoo_cursor *cursor);
void qoo_plane_let_go(struct qoo_cursor *cursor);
void qoo_plane_edge(struct qoo_cursor *cursor);
bool qoo_plane_scroll(struct qoo_cursor *cursor, enum wl_pointer_axis orientation,
	double delta, bool wheel, uint32_t mods, bool empty);
void qoo_plane_pinch(struct qoo_cursor *cursor, char what, double scale, double dx,
	double dy);
bool qoo_plane_map_at(struct qoo_server *server, double lx, double ly);
void qoo_plane_map_motion(struct qoo_cursor *cursor);
void qoo_plane_map_press(struct qoo_cursor *cursor, uint32_t button);
void qoo_plane_write(struct qoo_output *output, int desktop, FILE *out);
void qoo_plane_describe(struct qoo_cursor *cursor, FILE *out);
const char *qoo_plane_command(struct qoo_cursor *cursor, char *rest);

/* overview.c */
void qoo_overview_open(struct qoo_cursor *cursor);
void qoo_overview_close(struct qoo_output *output);
void qoo_overview_toggle(struct qoo_cursor *cursor);
void qoo_overview_drop(struct qoo_output *output);
bool qoo_overview_open_on(struct qoo_output *output);
void qoo_overview_update(struct qoo_server *server);
bool qoo_overview_follow(struct qoo_output *output);
struct qoo_output *qoo_overview_at(struct qoo_cursor *cursor);
void qoo_overview_motion(struct qoo_cursor *cursor, double lx, double ly);
void qoo_overview_press(struct qoo_cursor *cursor, uint32_t button, double lx,
	double ly);
void qoo_overview_release(struct qoo_cursor *cursor);
void qoo_overview_let_go(struct qoo_cursor *cursor);
void qoo_overview_unmap(struct qoo_toplevel *toplevel);
void qoo_overview_renumber(struct qoo_output *output, int index, int by);
void qoo_overview_scroll(struct qoo_cursor *cursor, double delta);
void qoo_overview_key(struct qoo_cursor *cursor, xkb_keysym_t sym, bool shift);
void qoo_overview_describe(struct qoo_server *server, FILE *out);
struct qoo_toplevel *qoo_desktop_full(struct qoo_output *output, int desktop);
void qoo_swipe_begin(struct qoo_cursor *cursor, uint32_t fingers);
void qoo_swipe_update(struct qoo_cursor *cursor, double dx, double dy);
void qoo_swipe_end(struct qoo_cursor *cursor, bool cancelled);

/* wallpaper.c */
void qoo_wallpaper_update(struct qoo_server *server);
void qoo_wallpaper_tidy(void);
int qoo_backdrop_count(void);
const char *qoo_backdrop_id(int i);
const char *qoo_backdrop_label(int i);
void qoo_backdrop_color(int i, float rgb[3]);
int qoo_backdrop_current(struct qoo_server *server);
bool qoo_wallpaper_failed(void);
bool qoo_wallpaper_can_read(const char *path);

/* panel.c: the bar along the top of each screen */
void qoo_panel_init(struct qoo_server *server);
void qoo_panel_layout(struct qoo_server *server);
void qoo_panel_update(struct qoo_server *server);
void qoo_panel_named(struct qoo_toplevel *toplevel);
void qoo_panel_who(struct qoo_server *server);
void qoo_panel_output_destroy(struct qoo_output *output);
void qoo_panel_covered(struct qoo_output *output);
bool qoo_panel_button_box(struct qoo_toplevel *toplevel, struct wlr_box *box);
bool qoo_panel_previews(struct qoo_output *output);
void qoo_panel_own(struct qoo_cursor *cursor, struct wlr_scene_tree *parent, int width);
void qoo_panel_own_end(struct qoo_cursor *cursor);
void qoo_panel_not_for(struct qoo_cursor *cursor, struct qoo_output *output,
	struct qoo_shadow *view, pixman_region32_t *hidden);
int qoo_panel_list(struct qoo_cursor *cursor, struct qoo_output *output,
	struct qoo_toplevel **out, int max);
void qoo_panel_tips_drop(struct qoo_output *output);
bool qoo_panel_contains(struct qoo_server *server, struct qoo_shadow *view,
	double lx, double ly);
void qoo_panel_click(struct qoo_cursor *cursor, uint32_t button, double lx,
	double ly);
void qoo_panel_describe(struct qoo_server *server, struct qoo_cursor *own, FILE *out);
void qoo_panel_hover(struct qoo_cursor *cursor);
void qoo_panel_drag_end(struct qoo_cursor *cursor);
void qoo_panel_refused_handoff(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_panel_refused(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
	enum qoo_level what);
void qoo_panel_cursor_gone(struct qoo_cursor *cursor);
void qoo_clock_brief(struct qoo_server *server, char *buf, size_t size);
void qoo_panel_tips(struct qoo_server *server, FILE *out);
#define QOO_HALO_SIZE 92 // the ring that shows where a qooer is

/* launcher.c: each cursor's own app launcher */
bool qoo_prepare_popup_font(int index);
void qoo_launcher_open(struct qoo_cursor *cursor);
void qoo_launcher_close(struct qoo_cursor *cursor);
void qoo_launcher_toggle(struct qoo_cursor *cursor);
bool qoo_launcher_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
	struct wlr_keyboard_key_event *event);
struct qoo_cursor *qoo_launcher_at(struct qoo_server *server,
	struct qoo_shadow *view, double lx,
	double ly);
void qoo_launcher_motion(struct qoo_cursor *owner, double lx, double ly);
#define QOO_LAUNCHER_AIMED 16 // a mouse that went so far is where somebody wants it
void qoo_launcher_went(struct qoo_cursor *cursor, double far);
void qoo_launcher_click(struct qoo_cursor *owner, double lx, double ly);
void qoo_launcher_scroll(struct qoo_cursor *owner, int rows);
void qoo_launcher_describe(struct qoo_cursor *cursor, FILE *out);

/* switcher.c: from window to window, for as long as a key is held */
void qoo_switcher_used(struct qoo_cursor *cursor, struct qoo_toplevel *w);
void qoo_switcher_open(struct qoo_cursor *cursor, struct qoo_device *device, uint32_t held,
	bool back, bool same, uint32_t keycode);
struct qoo_cursor *qoo_switcher_of(struct qoo_device *device);
void qoo_switcher_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb, uint32_t keycode);
void qoo_switcher_key_up(struct qoo_device *device, uint32_t keycode);
void qoo_switcher_held(struct qoo_device *device, uint32_t mods);
void qoo_switcher_drop(struct qoo_cursor *cursor);
bool qoo_switcher_has(struct qoo_cursor *cursor, bool same);

/* draw.c */
struct wlr_buffer *qoo_draw_text(const char *text, const char *font,
	const float fg[4], const float *bg, int max_width, int pad_x, int pad_y);

/* text.c: text and numbers from outside */
void qoo_json_string(FILE *out, const char *s);
void qoo_text_copy(char *to, size_t size, const char *from);
void qoo_text_line(char *to, size_t size, const char *from);
bool qoo_number(const char *word, double *value);

/* grant.c: sharing a cursor with a program */
struct qoo_grant *qoo_grant_by_id(struct qoo_server *server, uint32_t id);
struct qoo_grant *qoo_grant_by_token(struct qoo_server *server,
	const char *token);
struct qoo_grant *qoo_grant_for_cursor(struct qoo_server *server,
	uint32_t cursor);
struct qoo_grant *qoo_grant_create(struct qoo_server *server,
	struct qoo_cursor *cursor, struct qoo_person *who, const char *label, bool view);
void qoo_grant_revoke(struct qoo_server *server, struct qoo_grant *grant);
void qoo_grant_end_by(struct qoo_cursor *by, struct qoo_grant *grant);
void qoo_grant_set_paused(struct qoo_server *server, struct qoo_grant *grant,
	bool paused);
void qoo_grant_cursor_gone(struct qoo_server *server, uint32_t cursor);
void qoo_grant_set_fence(struct qoo_server *server, struct qoo_grant *grant,
	struct qoo_output *output);
void qoo_grant_next_fence(struct qoo_server *server, struct qoo_grant *grant);
void qoo_grant_keep_only(struct qoo_cursor *cursor, struct qoo_output *output, int desktop);
void qoo_grant_fence_sweep(struct qoo_server *server);
/* What is in QOO_LOAN for the programs of a loan, and whose that is. */
void qoo_grant_mark(struct qoo_server *server, struct qoo_grant *grant, char *mark,
	size_t size);
struct qoo_grant *qoo_grant_by_mark(struct qoo_server *server, const char *mark);


/* access.c: who may do what with which window */
#define QOO_NOT_ITS "that window is not this qooer's to use: it may use the ones " \
	"it opens, and those a person has opened to it (with a right click on the " \
	"window's title, on a desktop in the bar, or on its own name there)"
#define QOO_OTHERS_MENU "somebody else's launcher or menu is open there, and a click on it does " \
	"nothing: wait for it to close, or use another place"
#define QOO_BAR_OLD "what is in the bar is not where it was in that picture; look again"
#define QOO_MENU_OLD "what is in that menu is not what it was in that picture; look again"
#define QOO_NOT_IN_PICTURE "that place is on another screen than the one in that picture"
#define QOO_NOT_TO_MOVE "this qooer may not move, resize or put away that window"
#define QOO_NOT_TO_CLOSE "this qooer may not close that window"
#define QOO_NOT_TO_TYPE "this qooer may not click, scroll or type in that window"
#define QOO_NOT_THERE "that app is not responding: it takes no clicks until it does"
#define QOO_ON_THE_MAC "that window is in use on the Mac: it takes no clicks here until it is back"
#define QOO_AT_THE_MAC "only whoever is at that Mac can do this, with its own mouse or keyboard"
struct qoo_grant *qoo_lent(struct qoo_cursor *cursor);
bool qoo_cursor_program(struct qoo_cursor *cursor);
const char *qoo_level_name(enum qoo_level level);
void qoo_level_write(FILE *out, enum qoo_level level, bool window);
int qoo_level_by_name(const char *name);
int qoo_level_lent(const char *how);
/* Each of the things that is switched on or off for somebody, as it is offered in the
 * menus, in Qooers and where a cursor is lent. */
enum qoo_can { QOO_CAN_SEE, QOO_CAN_MOVE, QOO_CAN_TYPE, QOO_CAN_CLOSE, QOO_CAN_OPEN,
	QOO_CAN_BOX, QOO_CANS };
extern const struct qoo_can_words {
	enum qoo_level level;
	const char *name, *word, *label, *says;
} qoo_cans[QOO_CANS];
int qoo_cans_of(bool window, enum qoo_can which[QOO_CANS]);
bool qoo_level_on_for(enum qoo_level level, enum qoo_can can);
enum qoo_level qoo_level_switch(enum qoo_level level, enum qoo_can can);
const char *qoo_level_short(enum qoo_level level);
const char *qoo_agent_never(enum qoo_level level, enum qoo_can can);
const char *qoo_can_never(struct qoo_person *who, enum qoo_can can, bool window);
void qoo_level_words(enum qoo_level level, const char *what, const char *it, char *text,
	size_t size);
enum qoo_level qoo_access_said(const struct qoo_access *access, uint32_t who);
bool qoo_access_say(struct qoo_access *access, uint32_t who, enum qoo_level level);
void qoo_person_key(FILE *out, struct qoo_person *who);
struct qoo_person *qoo_person_of_key(struct qoo_server *server, const char *key);
bool qoo_access_keep(struct qoo_server *server, FILE *out, const struct qoo_access *access);
void qoo_access_kept(struct qoo_server *server, struct qoo_access *access, char *words);
bool qoo_access_saved(struct qoo_server *server, const char *name);
bool qoo_access_saved_at(struct qoo_server *server, uint32_t seat);
bool qoo_kept_off(struct qoo_person *who, struct qoo_output *output, int desktop);
void qoo_kept_to(struct qoo_person *who, struct qoo_output *output, int desktop);
void qoo_kept_no_more(struct qoo_person *who);
void qoo_kept_renumber(struct qoo_output *output, int index, int by);
void qoo_kept_save(struct qoo_server *server);
void qoo_kept_load(struct qoo_server *server);
void qoo_access_renamed(struct qoo_server *server, const char *was, const char *name);
void qoo_access_removed(struct qoo_server *server, uint32_t seat);
void qoo_access_keep_limits(struct qoo_access *access);
bool qoo_access_limit(struct qoo_access *access, uint32_t who, enum qoo_level level);
void qoo_window_limits(struct qoo_toplevel *w, struct qoo_access *limits);
bool qoo_access_none(const struct qoo_access *access);
bool qoo_access_counts(struct qoo_server *server, const struct qoo_access *access);
struct qoo_access *qoo_desktop_access(struct qoo_output *output, int desktop);
/* The same of the desktop that a window belongs to, wherever it is just now. */
struct qoo_access *qoo_window_around(struct qoo_toplevel *toplevel);
void qoo_access_away(struct qoo_output *output);
enum qoo_level qoo_level_on(struct qoo_person *who, struct qoo_output *output,
	int desktop, enum qoo_why *why);
enum qoo_level qoo_level_of(struct qoo_person *who, struct qoo_toplevel *toplevel,
	enum qoo_why *why);
enum qoo_level qoo_level_could(struct qoo_person *who, struct qoo_toplevel *toplevel);
enum qoo_level qoo_level_everyone(struct qoo_toplevel *toplevel);
bool qoo_may(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
	enum qoo_level level);
bool qoo_may_use(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_may_touch(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_may_open(struct qoo_cursor *cursor);
bool qoo_may_open_on(struct qoo_person *who, struct qoo_output *output, int desktop);
bool qoo_window_own(struct qoo_person *who, struct qoo_toplevel *toplevel);
bool qoo_may_use_layer(struct qoo_cursor *cursor, struct qoo_layer *layer);
bool qoo_held(struct qoo_cursor *cursor);
void qoo_access_sweep(struct qoo_server *server);
void qoo_access_before(struct qoo_server *server);
void qoo_access_after(struct qoo_server *server);
#define QOO_WINDOW_FULL "The list of permissions for this window is full. Remove one before adding another."
bool qoo_window_say(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level);
bool qoo_window_allow_one(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level);
struct qoo_toplevel *qoo_window_whole(struct qoo_toplevel *toplevel);
bool qoo_window_sharer(struct qoo_person *who, struct qoo_toplevel *toplevel);
enum qoo_level qoo_window_lets(struct qoo_person *who, struct qoo_toplevel *toplevel);
bool qoo_window_share(struct qoo_toplevel *toplevel, uint32_t who, enum qoo_level level);
enum qoo_level qoo_window_said(struct qoo_person *by, struct qoo_toplevel *toplevel, uint32_t who);
void qoo_window_told(struct qoo_toplevel *toplevel, struct qoo_access *told);
bool qoo_window_kept_back(struct qoo_toplevel *toplevel);
bool qoo_window_let(struct qoo_person *by, struct qoo_toplevel *toplevel, uint32_t who,
	enum qoo_level level);
bool qoo_window_let_all(struct qoo_person *by, struct qoo_toplevel *toplevel, enum qoo_level level);
void qoo_window_share_like(struct qoo_toplevel *toplevel, const struct qoo_access *like);
void qoo_window_share_unsaid(struct qoo_toplevel *toplevel, const struct qoo_access *like, bool boxed);
bool qoo_window_older(struct qoo_toplevel *toplevel);
void qoo_window_shared_kept(struct qoo_toplevel *toplevel, char *words, bool boxed, bool unsaid);
void qoo_window_opened(struct qoo_toplevel *toplevel, uint32_t by, uint32_t was);
bool qoo_window_can_box(struct qoo_toplevel *toplevel);
bool qoo_window_box_first(struct qoo_toplevel *toplevel);
enum qoo_level qoo_window_goes_as(struct qoo_toplevel *toplevel);
void qoo_window_left_home(struct qoo_toplevel *toplevel, bool box);
void qoo_window_back_home(struct qoo_toplevel *toplevel);
void qoo_windows_back_home(struct qoo_server *server);
bool qoo_window_mixed(struct qoo_toplevel *toplevel);
void qoo_person_sends(struct qoo_person *owner, bool open);
bool qoo_person_give(struct qoo_person *owner, uint32_t who, enum qoo_level level);
int qoo_sharing_exceptions(struct qoo_person *owner);
int qoo_person_give_now(struct qoo_person *owner);
bool qoo_gives_named(struct qoo_person *who);
void qoo_gives_save(struct qoo_server *server);
void qoo_gives_load(struct qoo_server *server);
void qoo_access_forget(struct qoo_server *server, uint32_t who);
void qoo_access_write(FILE *out, const struct qoo_access *access);
void qoo_access_cursors(struct qoo_server *server, FILE *out,
	const struct qoo_access *access);
void qoo_desktop_access_save(struct qoo_output *output);
bool qoo_carry_desktop_limits(struct qoo_server *server, const char *screen, int number,
	struct qoo_person *owner, struct qoo_output *out, int desk, struct qoo_access *limits);
void qoo_desktop_access_load(struct qoo_output *output);
void qoo_access_words(struct qoo_server *server, const struct qoo_access *access,
	char *text, size_t size);

/* people.c: whoever is here, or was */
#define QOO_NO_NAME "That name cannot be used. A name has up to 39 letters (fewer if they are " \
	"not plain ones), and none of | , = \" \\"
void qoo_people_init(struct qoo_server *server);
void qoo_people_save(struct qoo_server *server);

/* Those who have proved who they are (signin.c). */
struct qoo_person *qoo_person_by_account(struct qoo_server *server,
	const char *account);
struct qoo_person *qoo_person_signed(struct qoo_server *server, char *rest,
	const char **why);
struct qoo_person *qoo_person_make(struct qoo_server *server, const char *name,
	const char **why);
bool qoo_person_named(const struct qoo_person *who);
bool qoo_person_enter(struct qoo_person *who, enum qoo_entry entry);
bool qoo_signin_open(struct qoo_server *server);
void qoo_signin_rights(enum qoo_level level, char *text, size_t size);
void qoo_signin_answer(struct qoo_server *server, uint32_t toast, bool allow);
void qoo_signin_closed(struct qoo_server *server, uint32_t toast);
void qoo_signin_save(struct qoo_person *who, char *text, size_t size);
void qoo_signin_load(struct qoo_person *who, const char *word);
void qoo_signin_loaded(struct qoo_person *who);
void qoo_signin_write(struct qoo_person *who, FILE *out);
struct qoo_person *qoo_person_by_id(struct qoo_server *server, uint32_t id);
struct qoo_person *qoo_person_by_name(struct qoo_server *server, const char *name);
struct qoo_person *qoo_person_new(struct qoo_server *server, const char *name);
struct qoo_person *qoo_person_at(struct qoo_server *server, uint32_t seat);
struct qoo_person *qoo_person_known(struct qoo_server *server, const char *name, bool owner);
void qoo_person_gone(struct qoo_person *who);
void qoo_person_removed(struct qoo_server *server, uint32_t seat);
int qoo_person_exceptions(struct qoo_person *who);
bool qoo_person_forget(struct qoo_person *who);
void qoo_person_clean(char *to, size_t size, const char *from);
struct qoo_cursor *qoo_person_cursor(struct qoo_person *who);
enum qoo_level qoo_level_chosen(struct qoo_server *server, bool agent);
void qoo_person_level(struct qoo_person *who, enum qoo_level level);
void qoo_person_lent(struct qoo_person *who, enum qoo_level level, bool view);
bool qoo_person_admin(struct qoo_person *who, bool admin);
void qoo_person_vouched(struct qoo_person *who, bool here);
bool qoo_people_owned(struct qoo_server *server);
bool qoo_person_head(struct qoo_person *who);
const char *qoo_person_called(struct qoo_person *who);
const char *qoo_cursor_called(struct qoo_cursor *cursor);
bool qoo_cursor_admin(struct qoo_cursor *cursor);
void qoo_person_like(struct qoo_person *who, const char *name, const float color[4]);
bool qoo_person_rename(struct qoo_person *who, const char *name);
void qoo_people_write(struct qoo_server *server, FILE *out);
const char *qoo_person_command(struct qoo_server *server, char *rest, FILE *out);

void qoo_grant_narrowed(struct qoo_server *server, uint32_t cursor);
void qoo_grant_output_gone(struct qoo_output *output);
bool qoo_grant_says(struct qoo_server *server, struct qoo_grant *grant, const char *doing,
	const char *text);
void qoo_grant_write_doing(FILE *out, struct qoo_grant *grant);
bool qoo_grant_doing_words(struct qoo_grant *grant, struct qoo_cursor *by, char *text, size_t size);
void qoo_grant_write(struct qoo_server *server, FILE *out,
	struct qoo_grant *grant, bool with_token);
const char *qoo_grant_check(struct qoo_server *server, uint32_t grant_id,
	const char *line, const char **code);
bool qoo_grant_dedicated(struct qoo_server *server, struct qoo_cursor *cursor);
uint32_t qoo_epoch(struct qoo_server *server);
void qoo_arrange_changed(struct qoo_server *server, struct qoo_output *output);
void qoo_arrange_changed_of(struct qoo_toplevel *toplevel);
void qoo_arrange_changed_by_window(struct qoo_toplevel *toplevel);
void qoo_arrange_changed_screens(struct qoo_server *server);
void qoo_arrange_changed_at(struct qoo_server *server, const struct wlr_box *box);
void qoo_view_changed(struct qoo_shadow *view);
void qoo_views_changed(struct qoo_server *server);
void qoo_frame_token_for(struct qoo_output *output, struct qoo_shadow *view,
	char *token, size_t size);
void qoo_frame_token(struct qoo_output *output, char *token, size_t size);
bool qoo_frame_current(struct qoo_server *server, const char *token);
void qoo_focus_token(struct qoo_cursor *cursor, char *token, size_t size);
unsigned qoo_grant_ask_wait(const char *label);
bool qoo_grant_ask(struct qoo_server *server, const char *label,
	const struct qoo_terms *terms, pid_t pid, bool answered);
bool qoo_grant_ask_unheard(struct qoo_server *server);
void qoo_grant_ask_gone(struct qoo_server *server, void *asker);
void qoo_grant_ask_write(struct qoo_server *server, FILE *out, bool first);
void qoo_grant_ask_answer(struct qoo_server *server, uint32_t toast, bool allow);
void qoo_grant_ask_closed(struct qoo_server *server, uint32_t toast);

/* door.c: what a lent cursor starts */
bool qoo_door_lets(const struct wl_global *global);
struct qoo_cursor *qoo_door_cursor(struct qoo_door *door);
uint32_t qoo_door_grant(struct qoo_door *door);
bool qoo_door_boxed(struct qoo_door *door);
const char *qoo_door_label(struct qoo_door *door);
void qoo_door_left(struct qoo_door *door);
void qoo_door_over(struct qoo_server *server, uint32_t grant);
void qoo_door_finish(struct qoo_server *server);
struct qoo_door *qoo_door_for(struct qoo_server *server, struct qoo_cursor *cursor,
	bool *open);
void qoo_door_exec(struct qoo_door *door, const char *cmd);
const char *qoo_apart_name(enum qoo_apart apart);
enum qoo_apart qoo_apart_chosen(struct qoo_server *server);
const char *qoo_apart_trouble(struct qoo_server *server, struct qoo_cursor *cursor);
bool qoo_folder_name(const char *name);
void qoo_apart_folder(struct qoo_server *server, struct qoo_grant *grant);
void qoo_apart_write(struct qoo_server *server, FILE *out, struct qoo_grant *grant);

/* shot.c: pictures of a screen */
struct qoo_shot_job;
struct qoo_audience;
typedef void (*qoo_shot_done)(void *data, bool ok, const char *base64,
	size_t size);
struct qoo_shot_job *qoo_shot(struct qoo_output *output, struct qoo_shadow *view,
	struct qoo_cursor *cursor,
	const struct wlr_box *crop, int most, const char *path, struct wlr_box *taken,
	int *width, int *height, qoo_shot_done done, void *data);
struct qoo_shot_job *qoo_shot_of(struct qoo_server *server, struct wlr_output *on,
	struct qoo_output *screen, struct wlr_buffer *shown, const struct wlr_box *box, const struct wlr_box *crop,
	const pixman_region32_t *hidden, int most,
	const char *path, bool raw, struct wlr_box *taken, int *width, int *height,
	qoo_shot_done done, void *data);
struct qoo_shot_job *qoo_shot_clean(struct qoo_cursor *cursor, struct qoo_output *output,
	struct qoo_audience *audience, const struct wlr_box *crop, const char *path,
	int *width, int *height, qoo_shot_done done, void *data, const char **why);
#define QOO_SMALL_W 112 // as big as a small one of it can be
#define QOO_SMALL_H 80
const uint32_t *qoo_shot_small(struct qoo_shot_job *job, int *width, int *height);
bool qoo_sees(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_hides_any(struct qoo_cursor *cursor);
void qoo_shot_forget(struct qoo_shot_job *job);

/* pick.c: pictures that people take */
enum qoo_pick_what {
	QOO_PICK_PICTURE, // an area, a window or the screen
	QOO_PICK_SCREEN,  // which screen: there is no picture of it
	QOO_PICK_COLOR,   // one point, for what colour that is
};
enum qoo_pick_state { QOO_PICK_CHOOSING, QOO_PICK_DONE, QOO_PICK_NOT };
struct qoo_picked { // what came of it, for whoever asked
	struct qoo_server *server;
	enum qoo_pick_state state;
	bool app;                // an app did: the picture is for that alone
	char *path, screen[64];  // the file, if there is one; or the name of the screen
	int width, height;
	uint32_t color;          // XRGB8888
	char why[96];            // there is nothing, if so
	void (*done)(struct qoo_picked *picked); // NULL: they look at `state`
	void *data;
	struct qoo_cursor *by;   // who is choosing
	bool left;
};
struct qoo_picked *qoo_picked_create(struct qoo_server *server,
	void (*done)(struct qoo_picked *picked), void *data);
void qoo_picked_answer(struct qoo_picked *picked, enum qoo_pick_state state,
	const char *path, const char *why);
void qoo_picked_drop(struct qoo_picked *picked);
bool qoo_pick_start(struct qoo_cursor *cursor, enum qoo_pick_what what,
	struct qoo_picked *picked);
void qoo_pick_whole(struct qoo_cursor *cursor, struct qoo_picked *picked);
void qoo_pick_part(struct qoo_cursor *cursor, struct qoo_toplevel *window,
	const struct wlr_box *box, struct qoo_picked *picked);
void qoo_pick_end(struct qoo_cursor *cursor);
void qoo_pick_move(struct qoo_cursor *cursor);
bool qoo_pick_button(struct qoo_cursor *cursor, uint32_t button, bool down);
void qoo_pick_key(struct qoo_cursor *cursor, xkb_keysym_t sym);
void qoo_picks_draw(struct qoo_server *server, struct qoo_output *output,
	struct qoo_audience *audience);
void qoo_picks_show(struct qoo_server *server, bool on);
void qoo_picks_drop(struct qoo_server *server, struct qoo_output *output);

/* portal.c: apps that ask for the screen */
void qoo_screen_ask(struct qoo_server *server, const char *name, bool share,
	struct qoo_picked *picked);
void qoo_screen_answer(struct qoo_cursor *by, uint32_t note, bool allow);
void qoo_screen_closed(struct qoo_server *server, uint32_t note);
void qoo_screen_ask_gone(struct qoo_picked *picked);
struct sd_bus;
void qoo_portal_open(struct qoo_server *server, struct sd_bus *bus);
void qoo_notify_bus_sent(struct qoo_server *server, struct sd_bus *bus);
void qoo_portal_close(void);

/* visit.c: a desktop of somebody's own, on a monitor */
struct qoo_visit;
bool qoo_visit_may(struct qoo_cursor *cursor);
bool qoo_visit_covers(struct qoo_cursor *cursor);
bool qoo_visit_at(struct qoo_server *server, double lx, double ly);
struct qoo_output *qoo_visit_home(struct qoo_output *output);
int qoo_visit_desktop(struct qoo_output *output, struct qoo_output **home);
int qoo_output_front(struct qoo_output *output);
const char *qoo_visit_monitor(struct qoo_cursor *cursor);
bool qoo_visit_hides(struct qoo_cursor *cursor);
bool qoo_goes_home(struct qoo_cursor *cursor);
struct qoo_cursor *qoo_visit_driver(struct qoo_cursor *cursor);
bool qoo_visit_drive(struct qoo_cursor *cursor);
struct qoo_cursor *qoo_visit_there(struct qoo_cursor *cursor, double *lx, double *ly);
struct qoo_cursor *qoo_visit_typing(struct qoo_cursor *cursor);

/* ---- typing.c ---- */

void qoo_typing_pressed(struct qoo_cursor *cursor, const struct qoo_hit *hit);
void qoo_typing_key(struct qoo_cursor *cursor);
void qoo_typing_forget(struct qoo_cursor *cursor);
void qoo_typing_drawn(struct qoo_server *server, struct wlr_surface *surface);
void qoo_typing_write(struct qoo_cursor *cursor, FILE *out);
bool qoo_typing_shown(struct qoo_cursor *cursor);

struct qoo_cursor *qoo_visit_under(struct qoo_cursor *cursor);
void qoo_visit_shape(struct qoo_cursor *in);
void qoo_visit_point(struct qoo_cursor *cursor, struct qoo_cursor *in, uint32_t time);
struct qoo_cursor *qoo_visit_button(struct qoo_cursor *cursor, bool pressed, uint32_t time);
void qoo_visit_let_go(struct qoo_cursor *cursor);
void qoo_visit_drawn(struct qoo_visit *visit, struct wlr_buffer *buffer,
	const pixman_region32_t *damage);
void qoo_visits_layout(struct qoo_server *server);
struct qoo_cursor *qoo_visit_begin(struct qoo_cursor *by, struct qoo_output *home, int desktop);
void qoo_visit_over(struct qoo_output *output);
void qoo_visit_back(struct qoo_visit *visit);
bool qoo_visit_ready(struct qoo_visit *visit);
void qoo_visit_stray(struct qoo_visit *visit);
bool qoo_visit_go(struct qoo_cursor *by, struct qoo_output *output, int desktop);
void qoo_visit_leave(struct qoo_cursor *cursor);
void qoo_visit_renumber(struct qoo_output *output, int index, int by);

/* audience.c: a desktop as somebody else sees it, who may not see it all */
struct qoo_audience *qoo_audience_visit(struct qoo_visit *visit, struct qoo_output *home,
	int desktop, struct qoo_person *who, int width, int height, int dense);
const char *qoo_audience_resize(struct qoo_audience *audience, int width, int height, int dense, bool coarse);
bool qoo_audience_any(struct qoo_person *who);
void qoo_audience_init(struct qoo_server *server);
void qoo_audience_finish(struct qoo_server *server);
void qoo_audience_left(struct qoo_server *server, void *keeper);
bool qoo_audience_lets(struct qoo_server *server, const struct wl_client *client,
	const struct wl_global *global);
void qoo_audience_touch(struct qoo_server *server);
void qoo_audience_clocks(struct qoo_server *server);
void qoo_audience_prompt(struct qoo_output *output, int desktop);
void qoo_audience_input(struct qoo_cursor *cursor);
void qoo_audiences_forget(struct qoo_server *server, uint32_t window);
bool qoo_audience_next(struct qoo_output *output, int desktop, uint32_t *id,
	const char **name);
struct qoo_person *qoo_audience_person(struct qoo_server *server, uint32_t id);
uint32_t qoo_audience_of(struct qoo_person *who);
void qoo_audience_settle(struct qoo_server *server, struct qoo_person *who, bool less);
void qoo_audience_close(struct qoo_server *server, uint32_t id);
void qoo_audience_leave(struct qoo_server *server, uint32_t id);
void qoo_audience_drawn(struct qoo_server *server, struct wlr_surface *surface);
void qoo_audience_captured(struct wl_client *client, struct wlr_output *output);
void qoo_audience_repaint(struct qoo_server *server);
void qoo_audience_wallpaper(struct qoo_audience *audience);
void qoo_audience_renumber(struct qoo_output *output, int index, int by);
struct qoo_audience *qoo_audience_by_id(struct qoo_server *server, uint32_t id);
uint32_t qoo_audience_revision(struct qoo_audience *audience);
struct qoo_cursor *qoo_audience_cursor(struct qoo_audience *audience);
bool qoo_audience_waits(struct qoo_audience *audience);
bool qoo_audience_current(struct qoo_server *server, uint32_t id, uint32_t revision);
struct qoo_shot_job *qoo_audience_shot(struct qoo_audience *audience,
	int most, const char *path, int *width, int *height, qoo_shot_done done, void *data);
void qoo_audience_write_all(struct qoo_server *server, FILE *out);
const char *qoo_audience_command(struct qoo_server *server, char *rest, FILE *out);
uint32_t qoo_audience_let_act(struct qoo_server *server, struct wl_client *client);
void qoo_audience_set_paused(struct qoo_server *server, uint32_t id, bool paused);
bool qoo_audience_paused(struct qoo_server *server, uint32_t id);
const char *qoo_audience_name(struct qoo_server *server, uint32_t id);
void qoo_audience_size(struct qoo_server *server, uint32_t id, int *width, int *height);
bool qoo_audience_place(struct qoo_server *server, uint32_t id,
	struct qoo_output **output, int *desktop);
void qoo_audience_spot(struct qoo_server *server, uint32_t id, double px, double py,
	double *x, double *y);
void qoo_audience_spot_for(struct qoo_server *server, uint32_t id,
	struct qoo_toplevel *toplevel, double px, double py, double *x, double *y);
void qoo_audience_among(struct qoo_server *server, uint32_t id,
	struct qoo_toplevel *toplevel, double px, double py, double *x, double *y);
void qoo_audience_at(struct qoo_server *server, uint32_t id, double px, double py,
	struct qoo_hit *hit);
bool qoo_audience_has(struct qoo_server *server, uint32_t id,
	struct qoo_toplevel *toplevel);
void qoo_audience_pointer(struct qoo_cursor *cursor);
void qoo_audience_pointer_gone(struct qoo_server *server, uint32_t id);

/* guest.c: somebody who looks from elsewhere, and may use some of it */
void qoo_guest_take(struct qoo_device *device, uint32_t audience,
	struct wl_resource *resource);
void qoo_guest_left(struct qoo_device *device);
struct qoo_grant *qoo_guest_grant(struct qoo_server *server, uint32_t audience);
bool qoo_guest_heard(struct qoo_cursor *cursor);
void qoo_guest_let_go(struct qoo_cursor *cursor);
void qoo_guest_look(struct qoo_server *server, uint32_t audience);
void qoo_guest_place(struct qoo_cursor *cursor);

/* own.c: a screen of one's own */
void qoo_cursor_glass(struct qoo_cursor *cursor, double *x, double *y);
void qoo_cursor_glass_area(struct qoo_cursor *cursor, double x, double y,
	struct wlr_box *area);
void qoo_own_place(struct qoo_cursor *cursor);
void qoo_own_hit(struct qoo_cursor *cursor, struct qoo_hit *hit);
bool qoo_own_beside(struct qoo_cursor *cursor, struct qoo_hit *hit);
void qoo_own_moved(struct qoo_cursor *cursor);
void qoo_own_snap(struct qoo_cursor *cursor, const struct wlr_box *area);
void qoo_own_area(struct qoo_cursor *cursor, bool now, struct wlr_box *area);
void qoo_own_spot(struct qoo_cursor *cursor, double *x, double *y);
struct qoo_toplevel *qoo_own_after(struct qoo_cursor *cursor, struct qoo_toplevel *gone,
	bool *lost);
void qoo_own_lost(struct qoo_cursor *cursor);
void qoo_own_typed(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel, double y);
void qoo_own_meant(struct qoo_cursor *cursor);
bool qoo_own_in_view(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_own_forget(struct qoo_output *output, int desktop);
void qoo_own_pan(struct qoo_cursor *cursor, double dx, double dy);
double qoo_own_zoom(struct qoo_cursor *cursor);
double qoo_own_dense(struct qoo_cursor *cursor);
uint32_t qoo_own_near(struct qoo_cursor *cursor);
bool qoo_own_near_can(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_own_opened(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_own_shown(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_own_fill(struct qoo_cursor *cursor, int *width, int *height);
void qoo_own_near_set(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_own_pressed(struct qoo_cursor *cursor, bool down);
void qoo_own_focused(struct qoo_cursor *cursor);
bool qoo_own_can_step(struct qoo_cursor *cursor, int by);
void qoo_own_reset(struct qoo_cursor *cursor, bool all);
struct qoo_cursor *qoo_own_gesture(struct qoo_cursor *cursor,
	struct qoo_gesture *place, bool begin);
void qoo_own_pinch(struct qoo_cursor *cursor, double zoom, double dx, double dy);
void qoo_own_adjacent(struct qoo_cursor *cursor, int by);
void qoo_own_step(struct qoo_cursor *cursor, int by, bool here);
void qoo_own_toggle(struct qoo_cursor *cursor, bool here);
bool qoo_own_nudge(struct qoo_cursor *cursor, int dx, int dy);
void qoo_own_reveal(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_own_scroll(struct qoo_cursor *cursor, enum wl_pointer_axis orientation,
	double delta, bool wheel, uint32_t mods, bool empty);
bool qoo_own_edge(struct qoo_cursor *cursor, bool go);
void qoo_own_write(struct qoo_cursor *cursor, FILE *out);
const char *qoo_own_command(struct qoo_cursor *cursor, const char *what, char *rest);
void qoo_guest_hit(struct qoo_cursor *cursor, struct qoo_hit *hit);
void qoo_guest_on(struct qoo_cursor *cursor, struct wlr_surface *surface,
	struct wlr_scene_node *node, double *sx, double *sy);

/* stats.c: what there is, and what drawing costs */
uint64_t qoo_now_usec(void);
uint64_t qoo_region_points(const pixman_region32_t *region);
enum qoo_waiting { QOO_HAND, QOO_APP };
void qoo_stats_since(enum qoo_waiting what);
void qoo_stats_seen(struct qoo_output *output);
uint32_t qoo_output_period(const struct qoo_output *output);
void qoo_stats_shown(struct qoo_output *output, uint64_t when);
void qoo_stats_asked(struct qoo_output *output, uint64_t when, bool taken);
void qoo_stats_drawn(struct qoo_output *output, uint64_t began, uint64_t points);
bool qoo_output_slow(const struct qoo_output *output);
bool qoo_stats_leaks(void);
void qoo_stats_describe(struct qoo_server *server, bool leaks, FILE *out);

/* paint.c: drawing them with the processor, on several of its cores */
struct wlr_renderer *qoo_renderer_create(struct wlr_backend *backend);
bool qoo_paints(const struct wlr_renderer *renderer);
void qoo_texture_pad(struct wlr_texture *texture);
void qoo_share_work(void (*work)(void *data, int i), void *data, int n, uint64_t points);

/* buffers.c: memory for the pictures of screens */
extern struct qoo_held {
	int n;
	size_t bytes;
	uint64_t made; // (since qoo began; not counted for the pictures of screens)
} qoo_pictures_held, qoo_drawn_held; // those, and what draw.c makes
struct wlr_allocator *qoo_allocator_create(struct wlr_backend *backend,
	struct wlr_renderer *renderer);
struct wlr_allocator *qoo_allocator_over(struct wlr_allocator *card);
struct qoo_given *qoo_given_create(struct wlr_output *output);
void qoo_given_destroy(struct qoo_given *given);
void qoo_given_wait(struct qoo_given *given, const pixman_region32_t *fresh);
const pixman_region32_t *qoo_given_need(struct wlr_buffer *base);
bool qoo_pictures_checked(void);
bool qoo_given_strips(struct wlr_buffer *base, const pixman_region32_t *drawn);
void qoo_given_strip(int top, int bottom);
void qoo_given_strips_end(void);
void qoo_damage_nothing(struct wlr_output_state *state);
uint64_t qoo_given_add(struct qoo_given *given, struct wlr_output_state *state);
void qoo_given_shown(struct qoo_given *given, const struct wlr_buffer *buffer);

/* hwcursor.c: the pointer that a monitor draws by itself */
void qoo_hw_init(struct qoo_output *output);
void qoo_hw_settle(struct qoo_output *output);
void qoo_hw_reset(struct qoo_output *output);
void qoo_hw_cursor_gone(struct qoo_cursor *cursor);
void qoo_hw_output_gone(struct qoo_output *output);
struct wlr_buffer *qoo_hw_image(struct qoo_output *output, int *x, int *y);
void qoo_hw_shown(struct qoo_output *output);
bool qoo_hw_move(struct qoo_output *output);
void qoo_hw_by_hand(struct qoo_cursor *cursor, const struct qoo_device *device);
void qoo_hw_moved(struct qoo_cursor *cursor);
void qoo_hw_rested(struct qoo_cursor *cursor);

/* view.c: desktops that carry on while they are not on their screen */
void qoo_view_init(struct qoo_server *server);
#define QOO_NO_ROOM "there is no memory left for a screen of that size"
bool qoo_view_room(struct qoo_server *server, int width, int height,
	struct wlr_output *instead);
struct wlr_output *qoo_view_output(struct qoo_server *server, int width, int height);
void qoo_views_sync(struct qoo_server *server);
void qoo_views_renumber(struct qoo_output *output, int index, int by);
void qoo_audiences_lost(struct qoo_server *server);
void qoo_audiences_locked(struct qoo_server *server);
void qoo_views_repaint(struct qoo_server *server);
void qoo_views_covered(struct qoo_server *server);
struct qoo_shadow *qoo_view_of(struct qoo_output *output, int desktop);
struct qoo_shadow *qoo_cursor_view(struct qoo_cursor *cursor);
struct qoo_shadow *qoo_toplevel_view(struct qoo_toplevel *toplevel);
bool qoo_cursor_roams(struct qoo_cursor *cursor);
bool qoo_cursor_live(struct qoo_cursor *cursor);
bool qoo_toplevel_with(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor);
struct qoo_toplevel *qoo_toplevel_from_node(struct wlr_scene_node *node);
struct qoo_toplevel *qoo_toplevel_of_surface(struct wlr_surface *surface);
bool qoo_toplevel_in_reach(struct qoo_toplevel *toplevel,
	struct qoo_cursor *cursor);
void qoo_panel_view_layout(struct qoo_shadow *shadow);
void qoo_panel_view_destroy(struct qoo_shadow *shadow);
void qoo_launcher_replace(struct qoo_cursor *cursor);
void qoo_launcher_refit(struct qoo_cursor *cursor);
void qoo_launcher_obey(struct qoo_cursor *cursor);
void qoo_launcher_follow(struct qoo_cursor *cursor);
void qoo_launcher_redraw(struct qoo_cursor *cursor);
void qoo_launcher_let_go(struct qoo_cursor *cursor);
struct wlr_buffer *qoo_wallpaper_draw(struct qoo_server *server, struct qoo_output *output,
	int width, int height);
bool qoo_toplevel_apply_view(struct qoo_toplevel *toplevel);
void qoo_toplevel_restack(struct qoo_server *server);
void qoo_toplevel_hide(struct qoo_toplevel *toplevel, bool hidden);
bool qoo_toplevel_showing(struct qoo_toplevel *toplevel);
void qoo_toplevel_claim(struct qoo_toplevel *toplevel, struct qoo_launch *launch);
void qoo_toplevel_bring(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor);
bool qoo_toplevel_close(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor);
struct qoo_launch *qoo_launch_by_number(struct qoo_server *server, uint32_t number);
enum qoo_level qoo_level_told(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
const char *qoo_window_ask(struct qoo_server *server, struct qoo_grant *grant,
	struct qoo_toplevel *window, enum qoo_level to, const char *reason,
	const char **why_not);
struct qoo_window_request *qoo_window_result(struct qoo_server *server,
	struct qoo_grant *grant, const char *name);
void qoo_window_answer(struct qoo_server *server, uint32_t toast, bool allow);
void qoo_window_cancel(struct qoo_server *server, uint32_t grant, uint32_t window);
void qoo_launched_write(struct qoo_server *server, struct qoo_grant *grant,
	uint32_t before, FILE *out);
bool qoo_launched_awaits(struct qoo_server *server, uint32_t launch);
void qoo_launched_window(struct qoo_toplevel *toplevel, uint32_t launch);
/* after.c: what is different after something an agent did */
struct qoo_after;
struct qoo_after *qoo_after_begin(struct qoo_cursor *cursor, int ms, bool input);
int qoo_after_done(struct qoo_after *after, struct qoo_cursor *cursor);
int qoo_after_look(struct qoo_after *after, struct qoo_cursor *cursor);
void qoo_after_write(struct qoo_after *after, struct qoo_cursor *cursor, FILE *out);
void qoo_after_free(struct qoo_after *after);
enum qoo_launched qoo_launched_look(struct qoo_server *server, struct qoo_grant *grant,
	const char *name, uint32_t *window);
void qoo_cseat_acted(struct qoo_cseat *cs, struct qoo_cursor *cursor);
void qoo_cseat_drop_keys(struct qoo_cseat *cs, struct qoo_cursor *cursor);
struct qoo_cursor *qoo_cseat_actor(struct qoo_cseat *cs);
void qoo_cseat_by(struct qoo_cseat *cs, struct qoo_cursor *cursor);
bool qoo_app_has_window(struct qoo_server *server, const char *id, const char *wm_class);
void qoo_cursor_put(struct qoo_cursor *cursor, struct qoo_output *output,
	int desktop);

/* pointer.c: the pointer images */
void qoo_pointer_init(void);
double qoo_pointer_zoom(void);
void qoo_pointer_set_size(int size);
enum qoo_shape qoo_shape_from_name(const char *name);
const char *qoo_shape_name(enum qoo_shape shape);
enum qoo_shape qoo_shape_for_edges(uint32_t edges);
struct wlr_buffer *qoo_draw_shape(enum qoo_shape shape, const float color[4],
	int *hot_x, int *hot_y);
void qoo_draw_set_scale(double scale);
double qoo_draw_scale(void);
void qoo_buffer_size(struct wlr_buffer *buffer, int *width, int *height);
uint32_t qoo_buffer_number(struct wlr_buffer *buffer);
void qoo_scene_set_buffer(struct wlr_scene_buffer *node,
	struct wlr_buffer *buffer);
void qoo_scene_set_part(struct wlr_scene_buffer *node, struct wlr_buffer *buffer,
	const pixman_region32_t *fresh);
bool qoo_same_picture(struct wlr_buffer *one, struct wlr_buffer *two);

/* widget.c: windows that lie on the desktop */
void qoo_widgets_init(struct qoo_server *server, struct wlr_compositor *compositor);
void qoo_widgets_start(struct qoo_server *server);
void qoo_widgets_finish(void);
const char *qoo_widget_door(void);
const char *qoo_widget_ticket(const char *kept);
bool qoo_widget_home(struct qoo_server *server, const char *kept, char id[17]);
const char *qoo_widget_page(const char *kept);
uint32_t qoo_widget_page_window(void);
bool qoo_widget_page_awaited(struct qoo_toplevel *toplevel);
void qoo_widget_page_came(struct qoo_toplevel *toplevel, const char *mark);
bool qoo_widget_acted(struct qoo_server *server, int pid, uint32_t person, bool *all);
bool qoo_widget_above(struct qoo_toplevel *toplevel, bool on);
bool qoo_widget_bring(struct qoo_toplevel *toplevel, struct qoo_cursor *by);
bool qoo_widget_asks(struct qoo_toplevel *toplevel);
void qoo_widget_visited(struct qoo_toplevel *toplevel, struct qoo_cursor *by);
void qoo_widget_past(struct qoo_cursor *by, struct qoo_toplevel *pressed);
void qoo_widgets_find(struct qoo_server *server, struct qoo_cursor *by, const char *what,
	uint32_t id, FILE *out);
void qoo_widgets_again(struct qoo_server *server);
bool qoo_widget_coming(void);
bool qoo_widget_lets(const struct wl_global *global);
bool qoo_widget_global(const struct wl_global *global);
struct qoo_toplevel *qoo_widget_of(struct wlr_surface *surface);
void qoo_widget_motion(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel, double x,
	double y);
void qoo_widget_leave(struct qoo_cursor *cursor);
bool qoo_widget_names(struct qoo_cursor *cursor);
void qoo_widget_button(struct qoo_cursor *cursor, uint32_t time, uint32_t button, bool down);
void qoo_widget_scroll(struct qoo_cursor *cursor, enum wl_pointer_axis axis, double delta);
bool qoo_widget_still(struct qoo_toplevel *toplevel);
struct qoo_app_key;
bool qoo_widget_typing(struct qoo_cursor *cursor);
bool qoo_widget_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
	const struct wlr_keyboard_key_event *event, const struct qoo_app_key *key);
void qoo_widget_focused(struct qoo_toplevel *toplevel);
void qoo_widget_person(struct qoo_cursor *cursor, bool gone);
void qoo_widget_away(struct qoo_cursor *cursor, bool away);
struct qoo_cursor *qoo_widget_asker(struct qoo_toplevel *toplevel);
void qoo_widget_limits(struct qoo_toplevel *toplevel);
bool qoo_widget_put(struct qoo_toplevel *toplevel);
void qoo_widget_moved(struct qoo_toplevel *toplevel);
void qoo_widgets_obey(struct qoo_server *server);
void qoo_widget_sized(struct qoo_toplevel *toplevel);
void qoo_widget_align(struct qoo_toplevel *toplevel, struct wlr_box *box);
void qoo_widgets_look(struct qoo_server *server);
void qoo_widget_set(struct qoo_toplevel *toplevel, bool on, const char *restore);
char *qoo_widget_where(struct qoo_toplevel *toplevel);
void qoo_widget_closed(struct qoo_toplevel *toplevel, bool gone);
const char *qoo_widget_menu(struct qoo_toplevel *toplevel);
void qoo_widget_chosen(struct qoo_toplevel *toplevel, struct qoo_cursor *cursor,
	const char *what);
bool qoo_widgets_there(struct qoo_server *server);
void qoo_widgets_open(struct qoo_cursor *cursor, struct qoo_output *output, int desktop);
const char *qoo_widgets_path(void);
void qoo_widgets_run(struct qoo_server *server);

/* cseat.c */
void qoo_cseat_init(struct qoo_server *server);

/* hands.c */
void qoo_hands_init(struct qoo_server *server);
void qoo_hands_point(struct qoo_cseat *cs, struct qoo_cursor *cursor);
void qoo_hands_type(struct qoo_cseat *cs, struct qoo_cursor *cursor);
bool qoo_hands_mac(const struct qoo_cseat *cs);
void qoo_cseat_handle(struct qoo_server *server, struct wl_client *client);
struct qoo_cseat *qoo_cseat_for_client(struct qoo_server *server,
	struct wl_client *client);
struct qoo_cseat *qoo_cseat_for_surface(struct qoo_server *server,
	struct wlr_surface *surface);
/* Recompute which cursor types into this client. skip_key (a keycode, or -1)
 * is left out of the pressed-keys list because it is about to be sent. */
void qoo_cseat_sync_keyboard(struct qoo_cseat *cs, int skip_key);
void qoo_cseat_tell_mods(struct qoo_cseat *cs, struct qoo_cursor *cursor);
void qoo_cseat_command(struct qoo_cseat *cs, uint32_t as);
void qoo_cseat_set_keyboard(struct qoo_cseat *cs, struct qoo_cursor *cursor, struct wlr_keyboard *kb);
void *qoo_seat_group(struct wlr_seat *seat, struct wl_client *client);

/* handoff.c */
struct wl_global;
void qoo_handoff_init(struct qoo_server *server);
void qoo_handoff_finish(void);
bool qoo_handoff_on(void);
bool qoo_handoff_switch_on(struct qoo_launcher *launcher);
void qoo_handoff_switch_off(struct qoo_server *server);
bool qoo_handoff_lets(struct qoo_server *server, const struct wl_client *client,
	const struct wl_global *what);
struct qoo_output *qoo_handoff_output(struct qoo_server *server);
void qoo_handoff_follow(struct qoo_server *server);
void qoo_handoff_soon(struct qoo_server *server);
void qoo_handoff_draw(struct qoo_toplevel *toplevel);
bool qoo_handoff_is(const struct qoo_toplevel *toplevel, const struct wlr_scene_node *node);
bool qoo_handoff_away(const struct qoo_toplevel *toplevel);
void qoo_handoff_window_gone(struct qoo_toplevel *toplevel);
bool qoo_handoff_button(struct qoo_cursor *cursor, struct qoo_device *device, uint32_t button,
	bool pressed);
void qoo_handoff_motion(struct qoo_cursor *cursor);
bool qoo_handoff_can(struct qoo_cursor *cursor);
bool qoo_handoff_arm(struct qoo_cursor *cursor, struct qoo_device *device);
bool qoo_handoff_key(struct qoo_cursor *cursor, struct qoo_device *device, uint32_t keycode,
	bool pressed);
void qoo_handoff_cancel(struct qoo_server *server);
void qoo_handoff_disturb(struct qoo_cursor *cursor);
void qoo_handoff_device(struct qoo_device *device, bool gone);

/* match.c */
void qoo_match_show(struct qoo_server *server, void *owner, const char digits[6]);
void qoo_match_hide(struct qoo_server *server, void *owner);
void qoo_match_follow(struct qoo_server *server);
void qoo_match_settle(struct qoo_output *output);
void qoo_match_cover(struct qoo_output *output);
void qoo_match_output_gone(struct qoo_output *output);
const char *qoo_match_how(const struct qoo_output *output);

/* cursor.c */
struct qoo_cursor *qoo_cursor_create(struct qoo_server *server,
	struct qoo_person *who, const char *name, bool persistent);
void qoo_cursor_palette(uint32_t n, float color[4]);
void qoo_cursor_destroy(struct qoo_cursor *cursor);
void qoo_cursor_release_buttons(struct qoo_cursor *cursor);
struct qoo_cursor *qoo_cursor_by_id(struct qoo_server *server, uint32_t id);
void qoo_cursor_hit(struct qoo_cursor *cursor, double lx, double ly, struct qoo_hit *hit);
void qoo_cursor_mark(struct qoo_cursor *cursor, char *mark, size_t size);
struct qoo_cursor *qoo_cursor_by_mark(struct qoo_server *server, const char *mark);
struct wlr_keyboard *qoo_cursor_keyboard(struct qoo_cursor *cursor);
void qoo_cursor_set_focus(struct qoo_cursor *cursor,
	struct qoo_toplevel *toplevel);
/* The same without bringing the window forward or changing desktops. */
void qoo_cursor_set_focus_quiet(struct qoo_cursor *cursor,
	struct qoo_toplevel *toplevel);
void qoo_cursor_set_layer_focus(struct qoo_cursor *cursor,
	struct qoo_layer *layer);
/* capture.c */
void qoo_capture_init(struct qoo_server *server);

/* The client this cursor's keys currently go to, and which of its surfaces;
 * NULL while the keys are going to the launcher or nowhere. */
struct qoo_cseat *qoo_cursor_typing_target(struct qoo_cursor *cursor,
	struct wlr_surface **surface);
struct qoo_cursor *qoo_cursor_most_recent(struct qoo_server *server);
const char *qoo_cursor_barred(struct qoo_cursor *cursor, double lx, double ly,
	uint32_t button, bool held);
bool qoo_hit_settle(struct qoo_cursor *cursor, struct qoo_hit *hit);
bool qoo_cursor_unheard(struct qoo_cursor *cursor);
const char *qoo_cursor_keys_to(struct qoo_cursor *cursor);
void qoo_cursor_hit_there(struct qoo_cursor *cursor, double lx, double ly,
	struct qoo_hit *hit);
void qoo_panel_flush(struct qoo_server *server);
void qoo_bars_changed(struct qoo_output *output);
bool qoo_shot_ready(struct qoo_output *output, struct qoo_shadow *view);
bool qoo_cursor_kept_from(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
int qoo_cursor_count(struct qoo_server *server);
struct qoo_cursor *qoo_cursor_first(struct qoo_server *server);
bool qoo_came_from(int fd, const char *name);
bool qoo_viewer_line(const struct wl_client *client);
struct qoo_cursor *qoo_viewer_cursor(struct qoo_server *server, const char *name);
bool qoo_viewer_owner(struct qoo_server *server, const char *name);
void qoo_vkbd_init(struct qoo_server *server);
void qoo_vkbd_keymap(struct wlr_keyboard *keyboard, struct xkb_keymap *keymap);
void qoo_vkbd_new(struct qoo_server *server, struct wlr_keyboard *keyboard,
	struct wlr_seat *seat, struct wl_resource *resource);
void qoo_cursor_drop_buttons(struct qoo_cursor *cursor);
void qoo_cursor_update_pointer(struct qoo_cursor *cursor, uint32_t time);
void qoo_cursor_menu_gone(struct qoo_server *server, struct wlr_surface *menu);
void qoo_cursor_leave_cseat(struct qoo_cursor *cursor);
void qoo_cursor_default_image(struct qoo_cursor *cursor);
void qoo_cursor_app_image(struct qoo_cursor *cursor, struct wlr_surface *surface,
	int hot_x, int hot_y);
const void *qoo_cursor_image(struct qoo_cursor *cursor);
void qoo_cursor_image_again(struct qoo_cursor *cursor);
void qoo_cursor_tag(struct qoo_cursor *cursor);
void qoo_cursor_set_shape(struct qoo_cursor *cursor, enum qoo_shape shape);
enum qoo_shape qoo_cursor_drawn(struct qoo_cursor *cursor);
void qoo_cursor_redraw(struct qoo_cursor *cursor);
void qoo_cursor_warp(struct qoo_cursor *cursor, double lx, double ly,
	uint32_t time);
void qoo_cursor_button(struct qoo_cursor *cursor, uint32_t time,
	uint32_t button, enum wl_pointer_button_state state);
void qoo_cursor_axis(struct qoo_cursor *cursor, uint32_t time,
	enum wl_pointer_axis orientation, double delta, int32_t delta_discrete,
	enum wl_pointer_axis_source source,
	enum wl_pointer_axis_relative_direction direction);
void qoo_cursor_frame(struct qoo_cursor *cursor);
void qoo_cursor_begin_interactive(struct qoo_cursor *cursor,
	struct qoo_toplevel *toplevel, enum qoo_cursor_mode mode, uint32_t edges);
void qoo_cursor_end_interactive(struct qoo_cursor *cursor);
void qoo_cursors_catch_up(struct qoo_server *server);
void qoo_cursor_forget_toplevel(struct qoo_cursor *cursor,
	struct qoo_toplevel *toplevel);
bool qoo_cursor_has_devices(struct qoo_cursor *cursor);

/* input.c */
void qoo_input_init(struct qoo_server *server);
bool qoo_pointer_activity(struct wlr_pointer *pointer,
	const struct wlr_pointer_button_event *button);
struct qoo_device *qoo_device_by_id(struct qoo_server *server, uint32_t id);
void qoo_device_assign(struct qoo_device *device, struct qoo_cursor *cursor);
void qoo_child_signals(void);
const char *qoo_program_of(const char *cmd, size_t *len);
bool qoo_word_in(const char *list, const char *word, const char *between);
void qoo_autostart_begin(struct qoo_server *server, struct qoo_cursor *cursor, pid_t after);
void qoo_autostart_write(struct qoo_server *server, FILE *out);
void qoo_screenshot(struct qoo_cursor *cursor, bool whole);
pid_t qoo_spawn(struct qoo_server *server, struct qoo_cursor *cursor,
	const char *cmd);
/* The same, for an app from the launcher: `names` is what its windows may
 * call themselves (its desktop file's name, its window class). */
pid_t qoo_spawn_app(struct qoo_server *server, struct qoo_cursor *cursor,
	const char *cmd, const char *names);
struct wlr_keyboard *qoo_cursor_synth_keyboard(struct qoo_cursor *cursor);
size_t qoo_synth_type(struct qoo_cursor *cursor, const char *utf8, int max,
	bool *ok, bool *aside);
void qoo_synth_release(struct qoo_cursor *cursor);
bool qoo_key_kept(struct qoo_cursor *cursor, uint32_t keycode);
bool qoo_synth_combo(struct qoo_cursor *cursor, const char *combo,
	int action /* 0 press+release, 1 down, 2 up */, bool *unheard);
uint32_t qoo_now_msec(void);
void qoo_device_waits(struct qoo_device *device);
void qoo_device_shut(struct qoo_device *device);

/* devices.c: which mouse is whose */
void qoo_devices_init(struct qoo_server *server);
bool qoo_cursor_local(struct qoo_cursor *cursor);
void qoo_device_came(struct qoo_device *device);
bool qoo_device_went(struct qoo_device *device);
void qoo_device_absolute(struct qoo_device *device);
void qoo_device_map(struct qoo_device *device);
void qoo_devices_map(struct qoo_server *server);
struct qoo_output *qoo_machine_output(struct qoo_server *server);
void qoo_device_sent(struct qoo_device *device, struct qoo_cursor *from, const char *undo);
struct qoo_cursor *qoo_device_shares(struct qoo_device *device);
void qoo_device_ask(struct qoo_device *device, struct qoo_cursor *cursor);
void qoo_device_answer(struct qoo_cursor *by, uint32_t toast, bool mine);
void qoo_devices_settle(struct qoo_server *server);
void qoo_devices_give(struct qoo_cursor *from, struct qoo_cursor *to, bool windows);
struct qoo_cursor *qoo_device_alone(struct qoo_device *device);
void qoo_devices_cursor_gone(struct qoo_cursor *cursor);
bool qoo_machine_shown(struct qoo_server *server);
bool qoo_device_of_window(const struct qoo_device *device);
bool qoo_device_there(const struct qoo_device *device);
uint32_t qoo_hand(struct qoo_cursor *cursor);
bool qoo_window_hands(struct qoo_server *server);
bool qoo_cursor_at_machine(struct qoo_cursor *cursor);
const char *qoo_device_called(struct qoo_device *device);
const char *qoo_device_where(const struct qoo_device *device);
bool qoo_device_pretended(const struct qoo_device *device);
bool qoo_device_imagined(const struct qoo_device *device);
const char *qoo_device_words(const struct qoo_device *device);
void qoo_device_say(struct qoo_device *device, const char *words);

/* mice.c: how a mouse or a touchpad moves, scrolls and clicks */
void qoo_mouse_came(struct qoo_device *device);
bool qoo_mouse_settable(const struct qoo_device *device);
bool qoo_mouse_touchpad(const struct qoo_device *device);
bool qoo_mouse_get(struct qoo_device *device, const char *what, char *value, size_t size);
const char *qoo_mouse_set(struct qoo_device *device, const char *words);
double qoo_mouse_scroll(const struct wlr_pointer *pointer);
void qoo_mouse_write(struct qoo_device *device, FILE *out);

/* layouts.c: what the keys write, and how fast they repeat */
void qoo_layouts_init(struct qoo_server *server);
void qoo_layouts_changed(struct qoo_server *server);
const char *qoo_layouts_refused(const char *key, const char *value);
bool qoo_layouts_read(const char *names, const char *variants, struct qoo_layouts *to);
void qoo_layouts_words(const struct qoo_layouts *layouts, char *text, size_t size);
void qoo_layouts_choose(struct qoo_server *server, const struct qoo_layouts *layouts);
void qoo_keyboard_lay(struct qoo_device *device);
bool qoo_keyboard_here(const struct qoo_device *device);
bool qoo_layout_follow(struct qoo_device *device);
void qoo_layout_use(struct qoo_device *device, int which);
const char *qoo_layout_turn(struct qoo_device *device, char *words);
bool qoo_layout_chord(struct qoo_device *device, uint32_t keycode);
const char *qoo_layout_keys(struct qoo_server *server, struct qoo_cursor *cursor);
struct qoo_device *qoo_layout_keyboard(struct qoo_cursor *cursor);
struct qoo_device *qoo_layout_here(struct qoo_server *server, bool *differ);
void qoo_layout_typed(struct qoo_device *device);
void qoo_layout_called(const struct qoo_layout *layout, char *text, size_t size);
void qoo_layout_brief(const struct qoo_layouts *layouts, int which, char *text, size_t size);
int qoo_layouts_find(const char *text, struct qoo_layout *found, int most);
const char *qoo_keyboard_option(const char *const *kind, char *text, size_t size);
void qoo_keyboard_option_set(struct qoo_server *server, const char *const *kind, const char *option);
void qoo_repeat_chosen(int *rate, int *delay);
void qoo_repeat_own(const struct wlr_keyboard *kb, int *delay, int *every);
const char *qoo_layouts_of_person(struct qoo_person *who, const char *words);
void qoo_person_layouts_save(struct qoo_server *server);
void qoo_shortcut_styles_save(struct qoo_server *server);
void qoo_person_keyboards_load(struct qoo_server *server);
void qoo_layouts_write(struct qoo_device *device, FILE *out);

/* inputs.c: their page in Settings */
bool qoo_layout_next(struct qoo_cursor *cursor);
bool qoo_types_from_afar(const struct qoo_cursor *cursor);

/* trying.c: and the part of it that shows what arrives */
bool qoo_trying_key(struct qoo_device *device, struct qoo_cursor *by, uint32_t keycode, bool pressed);
void qoo_trying_mouse(struct qoo_device *device, uint32_t button);

/* showout.c: showing somebody out, whoever they are */
enum qoo_out {
	QOO_OUT_NO,     // it is not for them to do, or there is nobody there
	QOO_OUT_REMOVE, // somebody at this machine
	QOO_OUT_LAST,   // the same, and nobody else is
	QOO_OUT_VIEWER, // at the main screen, from elsewhere
	QOO_OUT_LOAN,   // an agent, or a cursor that was lent to a program
	QOO_OUT_GUEST,  // by a link, or on a screen of their own
	QOO_OUT_STAY,   // the same, signed in: they do not come back until they are let in
};
bool qoo_cursor_views(struct qoo_cursor *cursor);
enum qoo_out qoo_out_how(struct qoo_cursor *by, struct qoo_person *who);
const char *qoo_out_label(struct qoo_person *who, enum qoo_out how);
void qoo_out_note(struct qoo_cursor *by, struct qoo_person *who, enum qoo_out how, char *text, size_t size);
bool qoo_out_do(struct qoo_cursor *by, struct qoo_person *who, enum qoo_out how);
const char *qoo_cursor_remove(struct qoo_cursor *about, struct qoo_cursor *by);

/* keys.c */
xkb_keysym_t qoo_key_sym(struct wlr_keyboard *kb, uint32_t keycode);
int qoo_key_digit(struct wlr_keyboard *kb, uint32_t keycode);
bool qoo_writes_latin(struct xkb_keymap *keymap, xkb_layout_index_t layout);
uint32_t qoo_key_group(struct wlr_keyboard *kb);

/* mackeys.c: a Mac's shortcuts */
struct qoo_app_key {
	uint32_t code, mods; // which key, and what is held with it (WLR_MODIFIER_*)
	bool drop;           // none at all
	bool modifier;       // it is one of those itself
};
bool qoo_person_mac(struct qoo_server *server, const struct qoo_person *who);
bool qoo_mac_keyboard(const struct qoo_device *device);
bool qoo_mac_command(const struct qoo_device *device, uint32_t keycode);
bool qoo_mac_as_it_is(struct qoo_cursor *cursor);
bool qoo_mac_words(struct qoo_server *server, struct qoo_cursor *cursor);
const char *qoo_chord_mod(struct qoo_server *server, struct qoo_cursor *cursor);
const char *qoo_chord_desktop(struct qoo_server *server, struct qoo_cursor *cursor);
const char *qoo_chord_send(struct qoo_server *server, struct qoo_cursor *cursor, bool make);
const char *qoo_shortcut_style_name(enum qoo_shortcut_style style);
int qoo_shortcut_style_by_name(const char *name);
void qoo_person_shortcuts(struct qoo_person *who, enum qoo_shortcut_style style);
struct qoo_app_key qoo_mac_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb, uint32_t keycode);
uint32_t qoo_command_as(struct qoo_cursor *cursor);
void qoo_app_mods(struct qoo_cursor *cursor, struct wlr_keyboard_modifiers *mods);
bool qoo_mac_chord(struct qoo_cursor *cursor, uint32_t keycode, uint32_t *mods, xkb_keysym_t *sym,
	int *digit);
uint32_t qoo_cursor_mods(struct qoo_cursor *cursor);

/* toplevel.c */
void qoo_toplevel_init(struct qoo_server *server);
void qoo_frame_hit(struct qoo_toplevel *toplevel, double lx, double ly,
	struct qoo_hit *hit);
bool qoo_hit_test(struct qoo_server *server, struct qoo_shadow *view,
	double lx, double ly, struct qoo_hit *hit);
bool qoo_hit_beside(struct qoo_server *server, struct qoo_shadow *view,
	double lx, double ly, struct qoo_hit *hit);
void qoo_toplevel_refresh_focus(struct qoo_toplevel *toplevel);
void qoo_toplevel_entered(struct qoo_toplevel *toplevel);
void qoo_toplevel_redraw(struct qoo_toplevel *toplevel);
void qoo_toplevel_raise(struct qoo_toplevel *toplevel);
bool qoo_toplevel_belongs(struct qoo_toplevel *toplevel, struct qoo_toplevel *to);
bool qoo_toplevel_over(struct qoo_toplevel *toplevel);
struct qoo_toplevel *qoo_toplevel_asks(struct qoo_toplevel *toplevel,
	struct qoo_cursor *cursor);
int qoo_toplevels_in_order(struct qoo_server *server, struct qoo_toplevel **order);
void qoo_toplevels_ask_first(struct qoo_toplevel **order, int n, bool anywhere);
struct qoo_toplevel *qoo_toplevel_parent(struct qoo_toplevel *toplevel);
void qoo_toplevel_frame_box(struct qoo_toplevel *toplevel, struct wlr_box *box);
int qoo_toplevel_move_top(struct qoo_toplevel *toplevel, const struct wlr_box *area);
void qoo_toplevel_floating_box(struct qoo_toplevel *toplevel, struct wlr_box *box);
/* Recover the position before a smaller home moved this window into
 * reach. Leaves x and y alone off a home, on a home that hasn't shrunk,
 * or if the window has since been moved by hand. */
void qoo_home_original(struct qoo_toplevel *w, int *x, int *y);
void qoo_toplevel_resize(struct qoo_toplevel *toplevel, const struct wlr_box *box,
	uint32_t edges);
void qoo_toplevel_set_frame_box(struct qoo_toplevel *toplevel,
	const struct wlr_box *box);
void qoo_toplevel_set_tile(struct qoo_toplevel *toplevel, enum qoo_tile tile);
void qoo_toplevel_toggle_maximize(struct qoo_toplevel *toplevel);
void qoo_toplevel_set_fullscreen(struct qoo_toplevel *toplevel, bool fullscreen,
	bool aside);
void qoo_toplevel_set_on_top(struct qoo_toplevel *toplevel, bool on_top);
void qoo_toplevel_set_sticky(struct qoo_toplevel *toplevel, bool sticky);
void qoo_tile_box(const struct wlr_box *area, enum qoo_tile tile,
	struct wlr_box *box);
const char *qoo_tile_name(enum qoo_tile tile);
enum qoo_tile qoo_tile_by_name(const char *name);
bool qoo_toplevel_thirds(struct qoo_toplevel *toplevel);
enum qoo_tile qoo_toplevel_step(struct qoo_toplevel *toplevel, int dx, int dy);
void qoo_desktop_sweep(struct qoo_server *server);
void qoo_desktop_drop_strays(struct qoo_server *server);
void qoo_desktop_output_added(struct qoo_output *output);
int qoo_ordinary_number(struct qoo_output *output, int desktop);
int qoo_ordinary_desktop(struct qoo_output *output, int number);
bool qoo_desktop_open_to(struct qoo_output *output, int desktop,
	struct qoo_cursor *cursor);
bool qoo_desktop_open_to_person(struct qoo_output *output, int desktop,
	struct qoo_person *who);
bool qoo_desktop_set_open(struct qoo_output *output, int desktop,
	struct qoo_cursor *cursor, bool open);
bool qoo_cursor_kept(struct qoo_cursor *cursor, struct qoo_output *output);
bool qoo_desktop_named_to(struct qoo_output *output, int desktop, struct qoo_cursor *cursor);
bool qoo_desktop_count_for(struct qoo_output *output, int desktop,
	struct qoo_cursor *by, struct qoo_cursor *reader);
bool qoo_cursor_restricted(struct qoo_cursor *cursor);
bool qoo_desktop_keep_to(struct qoo_cursor *cursor, struct qoo_output *output,
	int desktop);
/* NULL on success, otherwise the reason to give the person who asked. */
const char *qoo_desktop_change(struct qoo_output *output, int desktop, struct qoo_person *who,
	enum qoo_level level);
void qoo_desktop_set_color(struct qoo_output *output, int desktop, uint32_t color);
void qoo_desktop_next_color(struct qoo_output *output, int desktop);
bool qoo_cursor_here(struct qoo_cursor *cursor);
int qoo_cursor_desktop(struct qoo_cursor *cursor, struct qoo_output **output);
void qoo_cursor_arrive(struct qoo_cursor *cursor);
void qoo_cursor_park(struct qoo_cursor *cursor);
void qoo_cursor_unpark(struct qoo_cursor *cursor);

/* What windows look like: one choice for everybody (Settings, Appearance). */
struct qoo_look {
	int bar;      // how high the title bar is that qoo draws
	int round;    // the corners of a window, where the app has not rounded them itself
	int ring;     // how thick the line is in the colour of whoever is in it
	int shadows;  // 1: there are
	int left;     // 1: the buttons are at the left end of the title bar
};
const struct qoo_look *qoo_look(void);
void qoo_look_read(void);
void qoo_look_changed(struct qoo_server *server);
void qoo_toplevel_relook(struct qoo_toplevel *toplevel, int taller);

/* shade.c */
void qoo_shade_reach(enum qoo_shade kind, int *side, int *top, int *bottom);
void qoo_shade_set(struct qoo_shade_around *shade, struct wlr_scene_tree *parent,
	enum qoo_shade kind, int width, int height, const int round[4], const struct wlr_box *room);
const struct wlr_box *qoo_shade_room(struct qoo_server *server, enum qoo_shade kind,
	const struct wlr_box *box, struct wlr_box *room);
void qoo_shades_follow(struct qoo_server *server);
void qoo_shade_opacity(struct qoo_shade_around *shade, float opacity);
void qoo_shade_forget(struct qoo_shade_around *shade);
bool qoo_not_there(struct wlr_scene_buffer *buffer, double *sx, double *sy);
void qoo_lift(struct wlr_scene_buffer *node, enum qoo_shade kind, int round, int from);
void qoo_lift_pass(struct wlr_scene_buffer *node, struct wlr_scene_buffer *to);

/* ring.c */
struct qoo_ring *qoo_ring_create(struct wlr_scene_tree *parent);
void qoo_ring_destroy(struct qoo_ring *ring, bool gone);
struct wlr_scene_node *qoo_ring_node(struct qoo_ring *ring);
void qoo_ring_place(struct qoo_ring *ring, const struct wlr_box *box, int round, int thick,
	const float *color, float tint, double alpha, const struct wlr_box *clip);
void qoo_ring_hide(struct qoo_ring *ring);

/* frame.c */
void qoo_frame_layout(struct qoo_toplevel *toplevel, int w, int t, int b, bool anew);
void qoo_frame_shade(struct qoo_toplevel *toplevel);
void qoo_frame_whose(struct qoo_toplevel *toplevel);
void qoo_frame_hide(struct qoo_toplevel *toplevel);
enum qoo_control qoo_frame_control_at(struct qoo_toplevel *toplevel, double x);
void qoo_frame_make(struct qoo_toplevel *toplevel);
void qoo_frame_free(struct qoo_toplevel *toplevel);
void qoo_frame_draw(struct qoo_toplevel *toplevel);
void qoo_frame_make_over(struct qoo_toplevel *toplevel);
void qoo_frame_titled(struct qoo_toplevel *toplevel);
void qoo_frame_moved(struct qoo_toplevel *toplevel);
void qoo_frame_controls(struct qoo_toplevel *toplevel);
void qoo_frame_over(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel,
	enum qoo_control control, bool pressed);
bool qoo_frame_has_controls(struct qoo_toplevel *toplevel);
bool qoo_frame_tab(struct qoo_toplevel *toplevel, struct wlr_box *box);

/* Right-click menus and the settings page (sheet.c). */
void qoo_sheet_renumber(struct qoo_output *output, int index, int by);
void qoo_qooers_renumber(struct qoo_output *output, int index);
void qoo_qooers_open(struct qoo_cursor *cursor, const char *tab, uint32_t who);
void qoo_mine_moved(struct qoo_cursor *cursor, struct qoo_toplevel *window);
bool qoo_mine_may_share(struct qoo_cursor *by, struct qoo_toplevel *window);
void qoo_mine_open(struct qoo_cursor *cursor, const char *tab, uint32_t window);
enum qoo_level qoo_agents_level(struct qoo_server *server);
void qoo_agents_switch(struct qoo_server *server, enum qoo_can can);
void qoo_menu_desktop(struct qoo_cursor *cursor, struct qoo_output *output,
	int desktop);
const char *qoo_window_exposure(struct qoo_toplevel *window, bool gone);
bool qoo_window_can_move_out(struct qoo_cursor *by, struct qoo_toplevel *window);
void qoo_menu_move_out(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_menu_window(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
bool qoo_menu_force(struct qoo_cursor *cursor, struct qoo_toplevel *toplevel);
void qoo_menu_zoom(struct qoo_cursor *cursor, struct qoo_output *output, int x, int y);
enum qoo_list { QOO_LIST_WINDOWS, QOO_LIST_DESKTOPS, QOO_LIST_HOMES };
void qoo_menu_list(struct qoo_cursor *cursor, struct qoo_output *output, enum qoo_list list,
	int x, int y);
#define QOO_LISTED_MAX 160 // as many windows as a list has room for
void qoo_menu_qooer(struct qoo_cursor *cursor, struct qoo_person *about);
void qoo_menu_notices(struct qoo_cursor *cursor, int x, int y);
void qoo_menu_running(struct qoo_cursor *cursor, int x, int y);
void qoo_menu_sound(struct qoo_cursor *cursor, int x, int y);
void qoo_running_describe(struct qoo_cursor *by, FILE *out);
bool qoo_lend_terms(struct qoo_server *server, pid_t pid, struct qoo_terms *terms);
void qoo_lend_asked(struct qoo_server *server, pid_t pid);
void qoo_loan_came(struct qoo_server *server, struct qoo_grant *grant);
void qoo_loan_failed(struct qoo_server *server, uint32_t loan);
void qoo_menu_panel(struct qoo_cursor *cursor, struct qoo_output *output);
void qoo_menu_quit(struct qoo_cursor *cursor);
void qoo_menu_power(struct qoo_cursor *cursor, enum qoo_power what);
void qoo_settings_open(struct qoo_cursor *cursor, const char *page);
void qoo_agent_stop(struct qoo_server *server);
bool qoo_agent_logs(struct qoo_server *server);

/* log.c */
void qoo_log_init(struct qoo_server *server);
void qoo_log_watch(struct qoo_server *server);
void qoo_log_cut(const char *path, size_t most);
bool qoo_cursor_set_name(struct qoo_cursor *cursor, const char *name);
void qoo_cursor_keep_on(struct qoo_cursor *cursor, struct qoo_output *output);
void qoo_cursor_tags_fade(struct qoo_server *server);
void qoo_cursor_set_color(struct qoo_cursor *cursor, const float rgb[3]);
void qoo_cursor_next_color(struct qoo_cursor *cursor);
void qoo_covered_update(struct qoo_server *server);
int qoo_toplevel_border(struct qoo_toplevel *toplevel);
int qoo_toplevel_titlebar(struct qoo_toplevel *toplevel);
void qoo_toplevel_reflow(struct qoo_server *server);
void qoo_toplevel_refit(struct qoo_toplevel *toplevel);
void qoo_toplevel_float_for_drag(struct qoo_toplevel *toplevel, double lx);
void qoo_toplevel_set_minimized(struct qoo_toplevel *toplevel, bool minimized);
bool qoo_toplevel_visible(struct qoo_toplevel *toplevel);
const char *qoo_toplevel_title(struct qoo_toplevel *toplevel);
struct qoo_toplevel *qoo_toplevel_by_id(struct qoo_server *server, uint32_t id);
int qoo_toplevel_focus_count(struct qoo_toplevel *toplevel);
bool qoo_notice_origin(struct qoo_server *server, pid_t pid,
	struct qoo_cseat **client, struct qoo_output **home);
/* The cursor a process belongs to: the one that launched it (or one of its
 * ancestors), or the one typing in the terminal it was started from. */
bool qoo_pid_orphan(struct qoo_server *server, pid_t pid);
struct qoo_cursor *qoo_cursor_for_pid(struct qoo_server *server, pid_t pid,
	struct qoo_cseat *self);
struct qoo_cursor *qoo_cseat_owner_cursor(struct qoo_cseat *cs, bool certain);

/* foreign.c: what other programs may know and ask about windows */
void qoo_foreign_init(struct qoo_server *server);
struct qoo_toplevel *qoo_toplevel_by_handle(struct qoo_server *server, const char *handle);
void qoo_foreign_sync(struct qoo_server *server);
void qoo_foreign_unmap(struct qoo_toplevel *toplevel);
void qoo_foreign_output_destroy(struct qoo_server *server,
	struct wlr_output *output);
bool qoo_idle_inhibited(struct qoo_server *server, struct qoo_output *output);
void qoo_active(struct qoo_cursor *cursor);

/* drag.c */
void qoo_drag_keys(struct qoo_cseat *cs);
bool qoo_drag_in_hand(struct qoo_cursor *by);
bool qoo_drag_turn(struct qoo_cursor *by);
void qoo_drag_start(struct qoo_cseat *cs, struct wlr_seat_request_start_drag_event *event);
void qoo_drag_icon_move(struct qoo_cursor *by);
bool qoo_drag_motion(struct qoo_cursor *by, struct qoo_cseat *to,
	struct wlr_surface *surface, double sx, double sy, uint32_t time);
void qoo_drag_release(struct qoo_cursor *by, struct qoo_hit *hit, uint32_t time, uint32_t button);
void qoo_drag_busy(struct qoo_cseat *cs);
void qoo_drag_unmap(struct qoo_toplevel *w);
void qoo_drag_forget(struct qoo_cursor *by);
void qoo_drag_disconnect(struct qoo_cseat *cs);
void qoo_cursor_drag_ended(struct qoo_cursor *cursor);

/* PRIMARY uses separate serials, selection and offers. */
void qoo_primary_told(struct qoo_cseat *cs, struct qoo_cursor *by,
	uint32_t first, uint32_t last);
void qoo_primary_request(struct qoo_cseat *cs, struct wlr_primary_selection_source *source,
	uint32_t serial);
void qoo_primary_focus(struct qoo_cseat *cs, struct qoo_cursor *by);
void qoo_primary_near(struct qoo_cseat *cs, struct qoo_cursor *here, bool take);
void qoo_primary_paste(struct qoo_cseat *cs, struct qoo_cursor *by);
void qoo_primary_drop(struct qoo_cursor *by);
void qoo_primary_obey(struct qoo_cursor *by);

/* clipboard.c */
struct qoo_cursor *qoo_cseat_user(struct qoo_cseat *cs);
enum qoo_copy_input { QOO_COPY_OTHER, QOO_COPY_POSSIBLE, QOO_COPY_RELEASE };
void qoo_cseat_told(struct qoo_cseat *cs, struct qoo_cursor *cursor,
	uint32_t before, enum qoo_copy_input input);
void qoo_clip_request(struct qoo_cseat *cs, struct wlr_data_source *source,
	uint32_t serial);
void qoo_clip_offer(struct qoo_cseat *cs, struct qoo_cursor *cursor);
void qoo_clip_paste(struct qoo_cseat *cs, struct qoo_cursor *cursor);
void qoo_clip_turn(struct qoo_cursor *cursor);
struct qoo_cursor *qoo_clip_owner(struct qoo_cursor *cursor);
uint64_t qoo_clip_generation(struct qoo_cursor *cursor);
void qoo_clip_drop(struct qoo_cursor *cursor);
void qoo_clip_others(struct qoo_cseat *cs, struct qoo_cursor *here);
void qoo_clip_record(struct qoo_server *server, struct qoo_grant *grant, bool read);
bool qoo_clip_allowed(struct qoo_cursor *cursor, struct qoo_grant *grant);
bool qoo_clip_readable(struct qoo_cursor *cursor, struct qoo_grant *grant);
#define QOO_CLIP_MOST (1024 * 1024) // of text, to or from outside
#define QOO_CLIP_PNG_MOST (8 * 1024 * 1024)
struct qoo_clip_read;
typedef void (*qoo_clip_done)(void *data, const char *words, const char *why);
bool qoo_clip_set(struct qoo_cursor *cursor, const char *words);
bool qoo_clip_set_picture(struct qoo_cursor *cursor, const void *png, size_t size);
struct qoo_clip_read *qoo_clip_read(struct qoo_cursor *cursor, qoo_clip_done done,
	void *data, const char **why);
/* The callback takes ownership of the bytes on success. */
typedef void (*qoo_clip_picture_done)(void *data, char *png, size_t size, const char *why);
struct qoo_clip_read *qoo_clip_read_picture(struct qoo_cursor *cursor, qoo_clip_picture_done done,
	void *data, const char **why);
void qoo_clip_read_end(struct qoo_clip_read *read);
bool qoo_clip_is_text(const char *type);
const char *qoo_clip_type(struct wlr_data_source *source, const char *type);
bool qoo_clip_secret(struct wlr_data_source *source);
bool qoo_clip_add_type(struct wlr_data_source *source, const char *type);
void qoo_clip_put(struct qoo_cursor *cursor, struct wlr_data_source *source);

/* cliplink.c: one clipboard with the computer that shows this one in a window */
const char *qoo_cliplink_refuses(struct qoo_server *server);
void qoo_cliplink_open(struct qoo_server *server, int with, const char *come, size_t size);
void qoo_cliplink_copied(struct qoo_cursor *cursor);
void qoo_cliplink_follow(struct qoo_server *server);
void qoo_cliplink_changed(struct qoo_server *server);
void qoo_cliplink_screens(struct qoo_server *server);
void qoo_cliplink_finish(struct qoo_server *server);

/* joining.c: coming in from a browser, switched on and off */
bool qoo_joining_offered(struct qoo_server *server);
bool qoo_joining_on(struct qoo_server *server);
bool qoo_joining_guests(struct qoo_server *server, char *line, size_t size);
const char *qoo_joining_trouble(struct qoo_server *server);
bool qoo_joining_may(struct qoo_cursor *cursor);
void qoo_joining_begin(struct qoo_server *server);
void qoo_joining_changed(struct qoo_server *server);
void qoo_joining_finish(void);

/* ipc.c */
char *qoo_next_word(char **rest);
bool qoo_ipc_init(struct qoo_server *server, const char *socket_name);
void qoo_ipc_finish(struct qoo_server *server);

#endif
