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
#include <wlr/types/wlr_output.h>
#include <wlr/types/wlr_output_layout.h>
#include <wlr/types/wlr_pointer.h>
#include <wlr/types/wlr_primary_selection.h>
#include <wlr/types/wlr_scene.h>
#include <wlr/types/wlr_seat.h>
#include <wlr/types/wlr_virtual_keyboard_v1.h>
#include <wlr/types/wlr_virtual_pointer_v1.h>
#include <wlr/types/wlr_xcursor_manager.h>
#include <wlr/types/wlr_xdg_decoration_v1.h>
#include <wlr/types/wlr_xdg_shell.h>
#include <wlr/util/box.h>
#include <wlr/util/log.h>
#include <xkbcommon/xkbcommon.h>

#define QOO_BORDER 3
#define QOO_TITLEBAR 26
#define QOO_CONTROL_WIDTH 30  // one title bar button
#define QOO_PANEL_HEIGHT 34
#define QOO_MAX_FORWARDED_BUTTONS 8
#define QOO_MAX_SWALLOWED_KEYS 8
#define QOO_SPAWN_TABLE 64

struct qoo_server;
struct qoo_cursor;
struct qoo_cseat;
struct qoo_toplevel;
struct qoo_device;
struct qoo_launcher;
struct qoo_panel;

enum qoo_cursor_mode {
	QOO_MODE_PASSTHROUGH,
	QOO_MODE_MOVE,
	QOO_MODE_RESIZE,
};

enum qoo_hit_part {
	QOO_HIT_NONE,
	QOO_HIT_SURFACE,
	QOO_HIT_TITLEBAR,
	QOO_HIT_BORDER,
};

/* The buttons at the right of a title bar. */
enum qoo_control {
	QOO_CONTROL_NONE,
	QOO_CONTROL_MINIMIZE,
	QOO_CONTROL_MAXIMIZE,
	QOO_CONTROL_CLOSE,
};

/* Where a window sits when it is not floating freely. */
enum qoo_tile {
	QOO_TILE_NONE,
	QOO_TILE_MAXIMIZED,
	QOO_TILE_LEFT,
	QOO_TILE_RIGHT,
};

struct qoo_hit {
	struct qoo_toplevel *toplevel;
	enum qoo_hit_part part;
	struct wlr_surface *surface;
	struct wlr_scene_node *node;
	double sx, sy;
	uint32_t edges;
	enum qoo_control control;
};

struct qoo_server {
	struct wl_display *display;
	struct wl_event_loop *loop;
	struct wlr_backend *backend;
	struct wlr_session *session; // NULL when headless
	struct wlr_renderer *renderer;
	struct wlr_allocator *allocator;

	struct wlr_scene *scene;
	struct wlr_scene_output_layout *scene_layout;
	/* Bottom to top: wallpaper, windows, panel, launchers, cursor tags. */
	struct wlr_scene_tree *layer_bg;
	struct wlr_scene_tree *layer_windows;
	struct wlr_scene_tree *layer_panel;
	struct wlr_scene_tree *layer_popups;
	struct wlr_scene_tree *layer_overlay;
	struct wlr_scene_rect *bg_rect;
	struct wlr_scene_buffer *wallpaper;

	int panel_height; // 0 when the panel is switched off
	struct wl_event_source *panel_idle;
	struct wl_event_source *clock_timer;

	struct wlr_output_layout *output_layout;
	struct wl_list outputs; // qoo_output.link
	struct wl_listener new_output;
	struct wl_listener layout_change;

	struct wlr_xdg_shell *xdg_shell;
	struct wl_listener new_xdg_toplevel;
	struct wl_listener new_xdg_popup;
	struct wlr_xdg_decoration_manager_v1 *decoration_mgr;
	struct wl_listener new_decoration;
	struct wl_list toplevels; // qoo_toplevel.link, topmost first
	uint32_t next_toplevel_id;

	struct wlr_xcursor_manager *xcursor_mgr;
	struct wlr_cursor_shape_manager_v1 *cursor_shape_mgr;
	struct wl_listener request_set_shape;

	struct wl_list cursors; // qoo_cursor.link
	struct wl_list cseats;  // qoo_cseat.link
	struct wl_client *seat_for_client; // set only while a cseat's global is being created
	struct wl_listener client_created;
	struct wl_listener create_transient_seat;

	struct wl_list devices; // qoo_device.link
	uint32_t next_device_id;
	struct wl_listener new_input;
	struct wlr_virtual_keyboard_manager_v1 *vkbd_mgr;
	struct wl_listener new_vkbd;
	struct wlr_virtual_pointer_manager_v1 *vptr_mgr;
	struct wl_listener new_vptr;

	struct xkb_keymap *keymap;            // default keymap for physical + synthetic keyboards
	struct wlr_keyboard idle_keyboard;    // never emits keys; gives every seat a keymap
	bool shared_pointer;                  // policy: every mouse drives cursor 1
	uint32_t mod;                         // WLR_MODIFIER_* used for compositor bindings
	const char *terminal_cmd;
	const char *screenshot_cmd;

	uint64_t seq; // activity clock: bumped on every focus/key/pointer event

	struct {
		pid_t pid;
		uint32_t cursor_id;
	} spawns[QOO_SPAWN_TABLE];
	int spawn_next;

	int ipc_fd;
	char *ipc_path;
	struct wl_event_source *ipc_source;
	struct wl_list ipc_clients;
};

struct qoo_output {
	struct wl_list link;
	struct qoo_server *server;
	struct wlr_output *wlr_output;
	struct qoo_panel *panel;
	struct wl_listener frame;
	struct wl_listener request_state;
	struct wl_listener destroy;
};

/* One independent pointer + keyboard focus. */
struct qoo_cursor {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	char name[32];
	float color[4];
	bool persistent; // survives having no devices (cursor 1, control-socket cursors)

	struct wlr_cursor *wlr_cursor;
	struct wl_listener motion;
	struct wl_listener motion_absolute;
	struct wl_listener button;
	struct wl_listener axis;
	struct wl_listener frame;

	/* Keyboard focus: the window this cursor types into. */
	struct qoo_toplevel *focus;
	uint64_t focus_seq, key_seq, pointer_seq;

	/* Pointer: the client seat this cursor is currently driving, if any. */
	struct qoo_cseat *pointer_cseat;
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

	/* This cursor's app launcher, while open. It takes this cursor's keys. */
	struct qoo_launcher *launcher;

	enum qoo_cursor_mode mode;
	struct qoo_toplevel *grabbed;
	double grab_x, grab_y;
	struct wlr_box grab_box;
	uint32_t resize_edges;
	/* While dragging a window against a screen edge: where it would land. */
	enum qoo_tile snap;
	struct wlr_scene_rect *snap_rect;

	struct wlr_buffer *arrow;         // this cursor's coloured arrow
	struct wlr_scene_buffer *tag;     // little name tag that follows the arrow

	struct qoo_device *last_pointer;  // most recently used devices
	struct qoo_device *last_keyboard;
	struct wlr_keyboard *synth;       // keyboard driven by the control socket

	/* This cursor's clipboard (see clipboard.c). */
	struct wlr_data_source *clip;
	struct wl_listener clip_destroy;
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

	struct qoo_cursor *pointer_owner;
	struct qoo_cursor *keyboard_owner;
	struct wlr_data_source *offered_clip; // real source behind the current selection proxy

	struct wl_listener client_destroy;
	struct wl_listener request_set_cursor;
	struct wl_listener request_set_selection;
	struct wl_listener request_set_primary_selection;
	struct wl_listener request_start_drag;
};

struct qoo_toplevel {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	struct wlr_xdg_toplevel *xdg_toplevel;
	struct qoo_cseat *cseat;
	bool mapped;

	/* tree is the outer frame; surface_tree holds the client's content. */
	struct wlr_scene_tree *tree;
	struct wlr_scene_tree *surface_tree;
	struct wlr_scene_rect *border[4];
	struct wlr_scene_rect *titlebar;
	struct wlr_scene_buffer *title;
	struct wlr_scene_tree *chips;
	struct wlr_scene_buffer *controls; // minimize / maximize / close
	int content_w, content_h; // size the frame was last laid out for
	int title_h;

	struct wlr_xdg_toplevel_decoration_v1 *decoration;
	struct wl_listener decoration_destroy;
	struct wl_listener decoration_request_mode;
	bool ssd;

	bool minimized;
	enum qoo_tile tile;
	struct wlr_box saved; // frame box from before it was tiled

	struct wl_listener map;
	struct wl_listener unmap;
	struct wl_listener commit;
	struct wl_listener destroy;
	struct wl_listener request_move;
	struct wl_listener request_resize;
	struct wl_listener request_maximize;
	struct wl_listener request_minimize;
	struct wl_listener request_fullscreen;
	struct wl_listener set_title;
};

enum qoo_device_kind {
	QOO_DEVICE_POINTER,
	QOO_DEVICE_KEYBOARD,
};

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
	bool synthetic;
	struct qoo_cursor *cursor; // NULL: a keyboard waiting for its first key press
	struct wl_listener destroy;

	struct wlr_keyboard *keyboard;
	struct wl_listener key;
	struct wl_listener modifiers;
	uint32_t swallowed[QOO_MAX_SWALLOWED_KEYS];
	int nswallowed;

	/* An unassigned pointer listens for its first event ("waking"). */
	bool waking;
	struct wl_listener wake_motion;
	struct wl_listener wake_motion_absolute;
	struct wl_listener wake_button;
};

/* output.c */
void qoo_output_init(struct qoo_server *server);
void qoo_output_usable_box(struct qoo_server *server, double lx, double ly,
	struct wlr_box *box);

/* wallpaper.c */
void qoo_wallpaper_update(struct qoo_server *server);

/* panel.c: the bar along the top of each screen */
void qoo_panel_init(struct qoo_server *server);
void qoo_panel_layout(struct qoo_server *server);
void qoo_panel_update(struct qoo_server *server);
void qoo_panel_output_destroy(struct qoo_output *output);
bool qoo_panel_contains(struct qoo_server *server, double lx, double ly);
void qoo_panel_click(struct qoo_cursor *cursor, uint32_t button, double lx,
	double ly);
void qoo_panel_describe(struct qoo_server *server, FILE *out);

/* launcher.c: each cursor's own app launcher */
void qoo_launcher_open(struct qoo_cursor *cursor);
void qoo_launcher_close(struct qoo_cursor *cursor);
void qoo_launcher_toggle(struct qoo_cursor *cursor);
bool qoo_launcher_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
	struct wlr_keyboard_key_event *event);
struct qoo_cursor *qoo_launcher_at(struct qoo_server *server, double lx,
	double ly);
void qoo_launcher_motion(struct qoo_cursor *owner, double lx, double ly);
void qoo_launcher_click(struct qoo_cursor *owner, double lx, double ly);
void qoo_launcher_scroll(struct qoo_cursor *owner, int rows);
void qoo_launcher_describe(struct qoo_cursor *cursor, FILE *out);

/* draw.c */
struct wlr_buffer *qoo_draw_text(const char *text, const char *font,
	const float fg[4], const float *bg, int max_width, int pad_x, int pad_y);
struct wlr_buffer *qoo_draw_arrow(const float color[4]);

/* cseat.c */
void qoo_cseat_init(struct qoo_server *server);
struct qoo_cseat *qoo_cseat_for_client(struct qoo_server *server,
	struct wl_client *client);
struct qoo_cseat *qoo_cseat_for_surface(struct qoo_server *server,
	struct wlr_surface *surface);
/* Recompute which cursor types into this client. skip_key (a keycode, or -1)
 * is left out of the pressed-keys list because it is about to be sent. */
void qoo_cseat_sync_keyboard(struct qoo_cseat *cs, int skip_key);
void *qoo_seat_group(struct wlr_seat *seat, struct wl_client *client);

/* cursor.c */
struct qoo_cursor *qoo_cursor_create(struct qoo_server *server,
	const char *name, bool persistent);
void qoo_cursor_destroy(struct qoo_cursor *cursor);
struct qoo_cursor *qoo_cursor_by_id(struct qoo_server *server, uint32_t id);
struct wlr_keyboard *qoo_cursor_keyboard(struct qoo_cursor *cursor);
void qoo_cursor_set_focus(struct qoo_cursor *cursor,
	struct qoo_toplevel *toplevel);
void qoo_cursor_update_pointer(struct qoo_cursor *cursor, uint32_t time);
void qoo_cursor_leave_cseat(struct qoo_cursor *cursor);
void qoo_cursor_default_image(struct qoo_cursor *cursor);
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
void qoo_cursor_forget_toplevel(struct qoo_cursor *cursor,
	struct qoo_toplevel *toplevel);
bool qoo_cursor_has_devices(struct qoo_cursor *cursor);

/* input.c */
void qoo_input_init(struct qoo_server *server);
struct qoo_device *qoo_device_by_id(struct qoo_server *server, uint32_t id);
void qoo_device_assign(struct qoo_device *device, struct qoo_cursor *cursor);
pid_t qoo_spawn(struct qoo_server *server, struct qoo_cursor *cursor,
	const char *cmd);
struct wlr_keyboard *qoo_cursor_synth_keyboard(struct qoo_cursor *cursor);
bool qoo_synth_type(struct qoo_cursor *cursor, const char *utf8);
bool qoo_synth_combo(struct qoo_cursor *cursor, const char *combo,
	int action /* 0 press+release, 1 down, 2 up */);
uint32_t qoo_now_msec(void);

/* toplevel.c */
void qoo_toplevel_init(struct qoo_server *server);
bool qoo_hit_test(struct qoo_server *server, double lx, double ly,
	struct qoo_hit *hit);
void qoo_toplevel_refresh_focus(struct qoo_toplevel *toplevel);
void qoo_toplevel_raise(struct qoo_toplevel *toplevel);
void qoo_toplevel_frame_box(struct qoo_toplevel *toplevel, struct wlr_box *box);
void qoo_toplevel_set_frame_box(struct qoo_toplevel *toplevel,
	const struct wlr_box *box);
void qoo_toplevel_set_tile(struct qoo_toplevel *toplevel, enum qoo_tile tile);
void qoo_toplevel_toggle_maximize(struct qoo_toplevel *toplevel);
void qoo_toplevel_float_for_drag(struct qoo_toplevel *toplevel, double lx);
void qoo_toplevel_set_minimized(struct qoo_toplevel *toplevel, bool minimized);
bool qoo_toplevel_visible(struct qoo_toplevel *toplevel);
const char *qoo_toplevel_title(struct qoo_toplevel *toplevel);
struct qoo_toplevel *qoo_toplevel_by_id(struct qoo_server *server, uint32_t id);
int qoo_toplevel_focus_count(struct qoo_toplevel *toplevel);

/* clipboard.c */
void qoo_clip_request(struct qoo_cseat *cs, struct wlr_data_source *source,
	uint32_t serial);
void qoo_clip_offer(struct qoo_cseat *cs, struct qoo_cursor *cursor);
void qoo_clip_drop(struct qoo_cursor *cursor);

/* ipc.c */
bool qoo_ipc_init(struct qoo_server *server, const char *socket_name);
void qoo_ipc_finish(struct qoo_server *server);

#endif
