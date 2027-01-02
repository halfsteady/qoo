/* What audience.c and own.c both know of a picture that somebody has. */
#ifndef QOO_AUDIENCE_H
#define QOO_AUDIENCE_H

#include "shell.h"

#define FIT_MARGIN 48

struct item { // what there is of one window in the picture
	uint32_t id, handle;
	enum qoo_level sight; // (no more than seeing: that is all there is to see)
	bool use;
	struct wlr_box frame; // on the desktop
	bool pinned;          // on every one, and so on the glass (see aim)
	int border, bar;      // how much of that is the frame's
	struct wlr_scene_tree *tree;
	struct wlr_scene_rect *edge[4];
	struct wlr_scene_rect *face; // of a box; or what the title is on
	struct qoo_piece title;
	uint64_t title_sum;
	struct qoo_mirror *mirror; // what is in it
};

struct shown { // a picture as it is, or drawn finer
	uint32_t number;          // which one (qoo_buffer_number)
	struct wlr_buffer *fine;  // held on to
};

struct other { // somebody else's pointer, with their name
	uint32_t id;
	struct wlr_scene_buffer *image, *tag;
	struct shown drawn, named;
	struct qoo_mirror *carried;
};

struct fitted_window { // one that filled their phone, and where in it they were (struct near)
	uint32_t id;
	double top, at;
};

/* A window they have brought up to themselves (own.c): as wide as their screen,
 * for as long as they are in it. Only they see it like that; and where they
 * looked from before is kept beside it, to go back to. */
struct near {
	uint32_t id;     // 0: none
	uint32_t parent; // where to go on when it is closed, or 0
	uint32_t about;  // the widget that a question is about, if that is what it is, or 0
	uint32_t then;   // the one that is next, when it need not stay any more; 0: as it is
	double top;      // how far down in it the picture begins, if it is higher
	double at;       // and where in it they pressed last: that stays in sight
	int height;      // height of the upright phone before Type, or 0
	double old_top, old_zoom; // how they saw it then
	bool pressed;    // since it was put in its place
	uint32_t still;  // until then it stays where it is, whatever happens
	bool held;       // it is that picture they pressed, and not the bar or a menu
	double x, y, zoom; // where that is
	struct wl_event_source *timer;
};

struct watcher { // a program that came in by their door
	bool away, waiting; // hidden, or back and waiting for a fresh capture
	struct wl_event_source *wake; // let the windows draw before the first capture
	struct wl_event_source *hangup; // a new connection waiting to be let in
	int fd;
	struct wl_list link;
	struct qoo_audience *audience;
	struct wl_client *client;
	struct wl_listener destroy;
};

#define BANNER_LIMIT 3
struct banner {
	/* A move has no notification or history entry. Only its mover sees it. */
	uint32_t window, opening, screen, mover;
	int at;
	bool share;
	bool show_open;
	const char *exposure;
	char desktop[180]; // the last title drawn for a visit or move
	uint32_t id;
	uint64_t version;
	struct wlr_scene_buffer *node;
	int dense;
};

struct qoo_audience {
	struct wl_list link;
	struct qoo_server *server;
	uint32_t id;
	char name[64];
	struct qoo_person *who;    // and what they may do goes by that (access.c)
	struct qoo_output *output; // whose desktop it is; NULL: that has gone
	int desktop;
	int width, height;
	bool coarse; // the primary pointer in the browser is a finger
	int dense; // so many points of the picture to one of those, each way

	uint32_t revision; // goes up when they are to see less than before
	/* What the windows are called that they have seen: by numbers of their own, which
	 * say nothing of how many others there are. (None is used again.) */
	struct { uint32_t id, handle; } *known;
	int nknown;
	uint32_t handles;

	/* Where it is looked at from: the place in the middle (which is at mx, my
	 * of the picture), and how big. */
	double x, y, zoom, mx, my;
	double rest_x, rest_y; // of their moving it: less than a point, and still to come

	struct wlr_output *wlr_output; // displayed by nothing
	struct wlr_scene *scene;
	struct wlr_scene_output *scene_output;
	struct wlr_scene_rect *ground;
	struct wlr_scene_buffer *wallpaper;
	struct wlr_scene_tree *windows;
	struct wlr_scene_tree *icons;
	struct qoo_mirror *carried;
	struct wlr_scene_buffer *pointer; // their own, if they have one
	struct shown pointer_shown;
	struct item *item; // from the back to the front
	int nitem;
	struct wlr_buffer *shown;
	uint32_t prompted; // an app may need a frame to answer, even while asleep
	bool dirty, behind; // (behind: the last picture could not be made)
	struct wl_event_source *timer;
	struct wl_listener frame, commit;

	void *keeper; // the connection it ends with, if it was made to
	bool strict;  // whoever watches is shown out when they are to see less
	bool input;   // they may have a pointer and a keyboard, and use windows
	bool lost;    // what it looked at has just gone, and nobody was told yet
	bool leaving; // it ends as soon as its viewer has been listened to
	bool paused;  // but nothing of it is heard, whoever comes, until it is over
	char *door; // the path of the socket
	int door_fd;
	struct wl_event_source *door_source;
	bool waiting_for_frame; // leave the viewer connected until the lock picture is safe
	struct wl_list watchers;
	uint32_t asleep_at; // since the last viewer left or put the page away

	/* A screen of somebody's own (own.c): what there is on it besides. */
	bool own;
	bool visiting;           // it is on a monitor, for an admin who is there (visit.c)
	struct qoo_visit *visit; // and that is still so
	struct qoo_cursor *cursor;     // theirs, for as long as there is this
	struct wl_event_source *home_size; // let a resize settle before moving windows
	struct wlr_scene_tree *over;   // all that is in front of the windows
	struct wlr_scene_rect *side[4]; // round a desktop that ends in the picture
	struct qoo_ring *snap;         // where the window they carry would go
	struct banner banners[BANNER_LIMIT]; // a move first, then oldest first, only in this picture
	int nbanners;
	struct wl_event_source *move_timer;
	bool banners_hidden;
	struct wlr_scene_tree *people;
	struct wlr_scene_buffer *notice;
	int noticed; // which message it says (own.c)
	struct other *other;           // the pointers of others who are there
	int nother;
	struct near near;
	struct fitted_window previous[4]; // what filled their phone before this one
	int nprevious;
	uint32_t home_near; // the window fitted on their phone when they left Home
	bool moved;
};

/* audience.c */
bool qoo_audience_sees(struct qoo_audience *audience, struct qoo_toplevel *toplevel);
void qoo_audience_icon(struct qoo_audience *audience, struct qoo_cursor *by,
	struct qoo_mirror **copy, double x, double y);
void qoo_audience_refresh(struct qoo_audience *audience);
bool qoo_audience_present(struct qoo_audience *audience);
bool qoo_visit_asleep(struct qoo_visit *visit);
struct wlr_box qoo_audience_spot_of(struct qoo_audience *audience, const struct item *item);
bool qoo_audience_finds(struct qoo_audience *audience, struct qoo_toplevel *toplevel,
	struct wlr_box *spot);
void qoo_audience_frame(struct qoo_audience *audience, struct qoo_toplevel *toplevel,
	struct wlr_box *frame);

/* lock.c */
enum qoo_lock_hint { QOO_LOCK_QUIET, QOO_LOCK_TYPED, QOO_LOCK_REJECTED };
enum qoo_lock_hint qoo_lock_hint(struct qoo_audience *audience);
void qoo_lock_forget_view(struct qoo_audience *audience);

/* notify.c */
void qoo_banners_layout(struct qoo_audience *audience);
uint32_t qoo_banner_at(struct qoo_audience *audience, double x, double y);

/* own.c */
bool qoo_own_begin(struct qoo_audience *audience);
void qoo_own_end(struct qoo_audience *audience);
void qoo_own_aim(struct qoo_audience *audience);
bool qoo_own_lifts(struct qoo_audience *audience, struct qoo_toplevel *toplevel);
void qoo_own_glass(struct qoo_audience *audience, const struct wlr_box *box,
	struct own_view *view);
void qoo_own_resize(struct qoo_audience *audience, int width, int height, int dense, bool coarse);
void qoo_own_drawn(struct qoo_audience *audience, bool dark);
bool qoo_own_home_hint(struct qoo_audience *audience);
bool qoo_own_waits(struct qoo_audience *audience);
void qoo_own_people(struct qoo_audience *audience);
void qoo_own_renumber(struct qoo_audience *audience, struct qoo_output *output,
	int index, int by);

#endif
