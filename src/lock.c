/*
 * The lock screen. While locked, every screen is covered, no app receives
 * input from any cursor, and every keyboard types into one password field.
 *
 * The password is the user's login password, checked through PAM in a child
 * process (so a slow or hanging PAM module cannot freeze the desktop).
 * QOO_LOCK_PASSWORD replaces PAM, for demos and tests.
 */
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef HAVE_PAM
#include <security/pam_appl.h>
#endif

#include <wlr/types/wlr_idle_notify_v1.h>

#include "qoo.h"
#include "audience.h"

#define LOCK_MAX_PASSWORD 255

struct lock_view {
	struct wl_list link;
	struct qoo_output *output;
	struct wlr_scene_buffer *cover; // the whole screen: drawn once
	struct wlr_scene_buffer *node;  // what is on it: drawn for every key
	int width, height;
	double scale;
};

#define PANEL_W 640
#define PANEL_H 380
#define CHECK_LIMIT_MS 60000 // for a password check that never comes back

struct qoo_lock {
	struct qoo_server *server;
	char *fixed_password; // QOO_LOCK_PASSWORD, or NULL to use PAM
	char user[64];
	bool have_user;

	struct wl_list views;
	char password[LOCK_MAX_PASSWORD + 1];
	int len;
	uint32_t typed_at; // the one own view for this attempt, or 0 if ambiguous
	const char *message;
	bool failed;
	bool checking;
	int check_fd;
	pid_t check_pid;
	uint32_t check_since;
	bool caps;           // Caps Lock, on the keyboard last typed on
	char drawn_clock[16]; // the time on the screen now
	struct wl_event_source *check_source;

	struct wl_event_source *tick;
	int after_ms;          // lock after this long without input; 0 = never
	uint64_t seen_seq;
	uint32_t active_at;
};

/* What covers a screen. If there is no picture to be had, plain colour does:
 * whatever happens, nothing behind it shows. */
static void lock_draw_cover(struct lock_view *view, int w, int h) {
	struct wlr_buffer *buffer;
	cairo_t *cr = qoo_canvas_begin(w, h, &buffer);
	if (!cr) {
		return;
	}
	cairo_pattern_t *bg = cairo_pattern_create_linear(0, 0, 0, h);
	cairo_pattern_add_color_stop_rgb(bg, 0, 0.055, 0.065, 0.095);
	cairo_pattern_add_color_stop_rgb(bg, 1, 0.030, 0.035, 0.050);
	cairo_set_source(cr, bg);
	cairo_paint(cr);
	cairo_pattern_destroy(bg);
	cairo_pattern_t *glow = cairo_pattern_create_radial(w / 2.0, h * 0.42, 0,
		w / 2.0, h * 0.42, h * 0.7);
	cairo_pattern_add_color_stop_rgba(glow, 0, 0.22, 0.30, 0.55, 0.30);
	cairo_pattern_add_color_stop_rgba(glow, 1, 0.22, 0.30, 0.55, 0);
	cairo_set_source(cr, glow);
	cairo_paint(cr);
	cairo_pattern_destroy(glow);
	qoo_canvas_end(cr);
	qoo_scene_set_buffer(view->cover, buffer);
	pixman_region32_t opaque;
	pixman_region32_init_rect(&opaque, 0, 0, w, h);
	wlr_scene_buffer_set_opaque_region(view->cover, &opaque);
	pixman_region32_fini(&opaque);
	wlr_buffer_drop(buffer);
	view->width = w;
	view->height = h;
	view->scale = qoo_draw_scale();
}

static bool layout_words(struct qoo_server *server, char *text, size_t size);

static void lock_render(struct qoo_lock *lock) {
	struct qoo_server *server = lock->server;
	char clock[16], date[64];
	time_t now = time(NULL);
	struct tm tm;
	localtime_r(&now, &tm);
	qoo_clock_brief(server, clock, sizeof(clock));
	strftime(date, sizeof(date), "%A %-d %B", &tm);

	snprintf(lock->drawn_clock, sizeof(lock->drawn_clock), "%s", clock);

	struct lock_view *view;
	wl_list_for_each(view, &lock->views, link) {
		struct wlr_box box;
		wlr_output_layout_get_box(server->output_layout,
			view->output->wlr_output, &box);
		if (box.width <= 0 || box.height <= 0) {
			continue;
		}
		if (box.width != view->width || box.height != view->height ||
				view->scale != qoo_draw_scale()) {
			lock_draw_cover(view, box.width, box.height);
		}
		wlr_scene_node_set_position(&view->cover->node, box.x, box.y);
		int w = PANEL_W, top = (box.height - PANEL_H) / 2;
		struct wlr_buffer *buffer;
		cairo_t *cr = qoo_canvas_begin(PANEL_W, PANEL_H, &buffer);
		if (!cr) {
			continue;
		}

		const float white[4] = {0.96f, 0.97f, 0.99f, 1.0f};
		const float dim[4] = {0.66f, 0.69f, 0.76f, 1.0f};
		const float warn[4] = {0.98f, 0.62f, 0.52f, 1.0f};
		int tw, th;
		int y = PANEL_H / 2 - 150;
		qoo_text_size("Sans Bold 68", clock, 0, &tw, &th);
		qoo_text_draw(cr, "Sans Bold 68", clock, (w - tw) / 2.0, y, 0, white);
		y += th + 2;
		qoo_text_size("Sans 15", date, 0, &tw, &th);
		qoo_text_draw(cr, "Sans 15", date, (w - tw) / 2.0, y, 0, dim);
		y += th + 44;

		if (lock->have_user) {
			qoo_text_size("Sans Bold 12", lock->user, 0, &tw, &th);
			qoo_text_draw(cr, "Sans Bold 12", lock->user, (w - tw) / 2.0, y, 0,
				white);
			y += th + 10;
		}

		/* The password field: one dot per character typed. */
		int fw = 320, fh = 42, fx = (w - fw) / 2;
		qoo_rounded_rect(cr, fx, y, fw, fh, 10);
		cairo_set_source_rgba(cr, 1, 1, 1, 0.07);
		cairo_fill_preserve(cr);
		cairo_set_source_rgba(cr, 1, 1, 1, lock->len > 0 ? 0.34 : 0.16);
		cairo_set_line_width(cr, 1);
		cairo_stroke(cr);
		int dots = 0;
		for (int i = 0; i < lock->len; i++) {
			if (((unsigned char)lock->password[i] & 0xc0) != 0x80) {
				dots++; // count characters, not bytes
			}
		}
		if (dots > 24) {
			dots = 24;
		}
		double gap = 12, start = w / 2.0 - (dots - 1) * gap / 2.0;
		cairo_set_source_rgba(cr, white[0], white[1], white[2], 0.95);
		for (int i = 0; i < dots; i++) {
			cairo_arc(cr, start + i * gap, y + fh / 2.0, 3.2, 0, 6.2832);
			cairo_fill(cr);
		}
		y += fh + 14;

		const char *message = lock->message ? lock->message : lock->caps ?
			"Caps Lock is on" : "Type your password, then press Enter";
		qoo_text_size("Sans 10", message, 0, &tw, &th);
		qoo_text_draw(cr, "Sans 10", message, (w - tw) / 2.0, y, 0,
			lock->failed || (!lock->message && lock->caps) ? warn : dim);
		char layout[160];
		if (layout_words(server, layout, sizeof(layout))) {
			y += th + 8;
			qoo_text_size("Sans 10", layout, 0, &tw, &th);
			qoo_text_draw(cr, "Sans 10", layout, (w - tw) / 2.0, y, 0, dim);
		}
		qoo_canvas_end(cr);

		wlr_scene_node_set_position(&view->node->node,
			box.x + (box.width - PANEL_W) / 2, box.y + top);
		qoo_scene_set_buffer(view->node, buffer);
		wlr_buffer_drop(buffer);
	}
}

/* Screens came or went, or the drawing scale changed. */
void qoo_lock_layout(struct qoo_server *server) {
	struct qoo_lock *lock = server->lock;
	if (!lock || !server->locked) {
		return;
	}
	/* Drop views whose screen is gone; add views for new screens. */
	struct lock_view *view, *tmp;
	wl_list_for_each_safe(view, tmp, &lock->views, link) {
		bool found = false;
		struct qoo_output *output;
		wl_list_for_each(output, &server->outputs, link) {
			found = found || output == view->output;
		}
		if (!found) {
			wlr_scene_node_destroy(&view->node->node);
			wlr_scene_node_destroy(&view->cover->node);
			wl_list_remove(&view->link);
			free(view);
		}
	}
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		bool found = false;
		wl_list_for_each(view, &lock->views, link) {
			found = found || view->output == output;
		}
		if (!found) {
			view = calloc(1, sizeof(*view));
			view->output = output;
			view->cover = wlr_scene_buffer_create(server->layer_lock, NULL);
			view->node = wlr_scene_buffer_create(server->layer_lock, NULL);
			wl_list_insert(&lock->views, &view->link);
		}
	}
	lock_render(lock);
}

/* A keyboard is at another layout. */
void qoo_lock_layouts(struct qoo_server *server) {
	if (server->lock && server->locked) {
		lock_render(server->lock);
	}
}

/* The screens are covered or uncovered: make every app and cursor notice. */
static void lock_resync(struct qoo_server *server) {
	qoo_notify_relayout(server, false);
	struct qoo_cseat *cs;
	wl_list_for_each(cs, &server->cseats, link) {
		qoo_cseat_sync_keyboard(cs, -1);
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_cursor_update_pointer(cursor, qoo_now_msec());
	}
	qoo_widgets_again(server);
	qoo_panel_update(server);
}

bool qoo_lock_available(struct qoo_server *server) {
	struct qoo_lock *lock = server->lock;
	if (!lock) {
		return false;
	}
#ifdef HAVE_PAM
	return lock->fixed_password || lock->have_user;
#else
	return lock->fixed_password != NULL;
#endif
}

/* The layout it has, if there is more than one that a password could be typed with. */
static bool layout_words(struct qoo_server *server, char *text, size_t size) {
	struct qoo_cursor *cursor = qoo_cursor_most_recent(server);
	struct qoo_device *kb = cursor ? qoo_layout_keyboard(cursor) : NULL;
	if (!kb || kb->layouts.n < 2) {
		return false;
	}
	char called[80];
	qoo_layout_called(&kb->layouts.all[kb->layout], called, sizeof(called));
	snprintf(text, size, "%s  \u00b7  %s for the next layout", called,
		qoo_layout_keys(server, cursor));
	return true;
}

/* Is Caps Lock on, on the keyboard somebody was last typing on? */
static bool cursor_caps(struct qoo_server *server) {
	struct qoo_cursor *cursor = qoo_cursor_most_recent(server);
	return cursor && (wlr_keyboard_get_modifiers(qoo_cursor_keyboard(cursor)) &
		WLR_MODIFIER_CAPS);
}

bool qoo_lock(struct qoo_server *server) {
	struct qoo_lock *lock = server->lock;
	if (server->locked) {
		return true;
	}
	if (!qoo_lock_available(server)) {
		wlr_log(WLR_ERROR, "lock: no way to check a password here "
			"(no PAM user; set QOO_LOCK_PASSWORD)");
		qoo_notify_show(server, NULL, "The screen cannot be locked here",
			"There is no way to check a password: this user has no login "
			"password that qoo can verify.");
		return false;
	}
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		qoo_launcher_close(cursor);
		qoo_pick_end(cursor);
		qoo_primary_drop(cursor);
		qoo_cursor_end_interactive(cursor);
		qoo_cursor_leave_cseat(cursor);
		qoo_drag_forget(cursor);
	}
	server->locked = true;
	server->locks++;
	qoo_exit_locked(server);
	qoo_handoff_follow(server);
	qoo_window_cancel(server, 0, 0);
	struct qoo_output *output;
	wl_list_for_each(output, &server->outputs, link) {
		qoo_anim_output_gone(output); // (nothing goes on behind it)
	}
	qoo_arrange_changed(server, NULL);
	lock->len = 0;
	lock->typed_at = 0;
	lock->message = NULL;
	lock->failed = false;
	lock->caps = cursor_caps(server);
	qoo_lock_layout(server);
	lock_resync(server);
	qoo_audiences_locked(server);
	wlr_log(WLR_INFO, "screen locked");
	return true;
}

static void lock_unlock(struct qoo_lock *lock) {
	struct qoo_server *server = lock->server;
	explicit_bzero(lock->password, sizeof(lock->password));
	lock->len = 0;
	struct lock_view *view, *tmp;
	wl_list_for_each_safe(view, tmp, &lock->views, link) {
		wlr_scene_node_destroy(&view->node->node);
		wlr_scene_node_destroy(&view->cover->node);
		wl_list_remove(&view->link);
		free(view);
	}
	server->locked = false;
	qoo_arrange_changed(server, NULL);
	lock->active_at = qoo_now_msec();
	lock_resync(server);
	wlr_log(WLR_INFO, "screen unlocked");
}

static void lock_result(struct qoo_lock *lock, bool ok) {
	lock->checking = false;
	if (ok) {
		lock_unlock(lock);
		return;
	}
	explicit_bzero(lock->password, sizeof(lock->password));
	lock->len = 0;
	lock->failed = true;
	lock->message = "That password is not right";
	lock_render(lock);
}

#ifdef HAVE_PAM
static int lock_conversation(int count, const struct pam_message **messages,
		struct pam_response **responses, void *data) {
	const char *password = data;
	struct pam_response *reply = calloc(count, sizeof(*reply));
	if (!reply) {
		return PAM_BUF_ERR;
	}
	for (int i = 0; i < count; i++) {
		if (messages[i]->msg_style == PAM_PROMPT_ECHO_OFF ||
				messages[i]->msg_style == PAM_PROMPT_ECHO_ON) {
			reply[i].resp = strdup(password);
		}
	}
	*responses = reply;
	return PAM_SUCCESS;
}

static const char *lock_pam_service(void) {
	const char *service = getenv("QOO_PAM_SERVICE");
	if (service && service[0]) {
		return service;
	}
	return access("/etc/pam.d/qoo", R_OK) == 0 ? "qoo" : "login";
}

static int lock_check_done(int fd, uint32_t mask, void *data) {
	struct qoo_lock *lock = data;
	char verdict = 'n';
	ssize_t n = read(fd, &verdict, 1);
	if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
		return 0;
	}
	wl_event_source_remove(lock->check_source);
	lock->check_source = NULL;
	close(lock->check_fd);
	lock->check_fd = -1;
	lock_result(lock, n == 1 && verdict == 'y');
	return 0;
}

/* Stop waiting for a check: Escape was pressed, or it has taken too long. */
static void lock_check_stop(struct qoo_lock *lock, const char *why) {
	wl_event_source_remove(lock->check_source);
	lock->check_source = NULL;
	kill(lock->check_pid, SIGKILL); // (its end of the pipe is open: it lives)
	close(lock->check_fd);
	lock->check_fd = -1;
	lock->typed_at = 0;
	lock_result(lock, false);
	lock->message = why;
	lock_render(lock);
}

static bool lock_check_pam(struct qoo_lock *lock) {
	int fds[2];
	if (pipe2(fds, O_CLOEXEC) < 0) {
		return false;
	}
	pid_t pid = fork();
	if (pid < 0) {
		close(fds[0]);
		close(fds[1]);
		return false;
	}
	if (pid == 0) {
		close(fds[0]);
		signal(SIGCHLD, SIG_DFL); // PAM waits for its own helper
		struct pam_conv conv = {lock_conversation, lock->password};
		pam_handle_t *pam = NULL;
		int result = pam_start(lock_pam_service(), lock->user, &conv, &pam);
		if (result == PAM_SUCCESS) {
			result = pam_authenticate(pam, 0);
			pam_end(pam, result);
		}
		char verdict = result == PAM_SUCCESS ? 'y' : 'n';
		if (write(fds[1], &verdict, 1) < 0) {
			_exit(1);
		}
		_exit(0);
	}
	close(fds[1]);
	lock->check_fd = fds[0];
	lock->check_pid = pid;
	lock->check_since = qoo_now_msec();
	lock->check_source = wl_event_loop_add_fd(lock->server->loop, fds[0],
		WL_EVENT_READABLE, lock_check_done, lock);
	return true;
}
#endif

static void lock_submit(struct qoo_lock *lock) {
	if (lock->checking || lock->len == 0) {
		return;
	}
	if (lock->fixed_password) {
		/* Compare every byte, whatever the outcome. */
		size_t want = strlen(lock->fixed_password);
		unsigned char diff = want != (size_t)lock->len;
		for (int i = 0; i < lock->len; i++) {
			diff |= (unsigned char)lock->password[i] ^
				(unsigned char)lock->fixed_password[i % (want ? want : 1)];
		}
		lock_result(lock, diff == 0 && want > 0);
		return;
	}
#ifdef HAVE_PAM
	lock->checking = true;
	lock->failed = false;
	lock->message = "Checking\u2026";
	lock_render(lock);
	if (!lock_check_pam(lock)) {
		lock_result(lock, false);
	}
#endif
}

/* There is one input field for all keyboards. Only show feedback where
 * a single viewer has made the entire attempt, including the submission. */
static uint32_t private_view(struct qoo_cursor *cursor) {
	struct qoo_audience *a = cursor->own ? qoo_audience_by_id(cursor->server, cursor->guest) : NULL;
	return a && a->cursor == cursor && !a->visiting && wl_list_length(&a->watchers) == 1 ?
		a->id : 0;
}

void qoo_lock_forget_view(struct qoo_audience *a) {
	struct qoo_lock *lock = a->server->lock;
	if (lock && lock->typed_at == a->id) lock->typed_at = 0;
}

enum qoo_lock_hint qoo_lock_hint(struct qoo_audience *a) {
	struct qoo_lock *lock = a->server->lock;
	if (!lock || !a->server->locked || lock->typed_at != a->id) return QOO_LOCK_QUIET;
	if (lock->failed && lock->message) return QOO_LOCK_REJECTED;
	return lock->len ? QOO_LOCK_TYPED : QOO_LOCK_QUIET;
}

/* A key pressed on any keyboard while the screen is locked. */
void qoo_lock_key(struct qoo_cursor *cursor, struct wlr_keyboard *kb,
		struct wlr_keyboard_key_event *event) {
	struct qoo_lock *lock = cursor->server->lock;
	if (!lock) {
		return;
	}
	uint32_t code = event->keycode + 8;
	xkb_keysym_t sym = xkb_state_key_get_one_sym(kb->xkb_state, code);
	bool caps = wlr_keyboard_get_modifiers(kb) & WLR_MODIFIER_CAPS;
	if (sym == XKB_KEY_Caps_Lock) {
		caps = !caps; // (what it will be once this key has done its work)
	}
	bool caps_changed = caps != lock->caps;
	lock->caps = caps;
	if (lock->checking) {
#ifdef HAVE_PAM
		if (sym == XKB_KEY_Escape && lock->check_source) {
			lock_check_stop(lock, NULL);
		}
#endif
		return;
	}
	bool ctrl = wlr_keyboard_get_modifiers(kb) & WLR_MODIFIER_CTRL;
	if (sym == XKB_KEY_Return || sym == XKB_KEY_KP_Enter) {
		if (lock->len && lock->typed_at != private_view(cursor)) lock->typed_at = 0;
		lock_submit(lock);
		return;
	}
	if (sym == XKB_KEY_Escape || (ctrl && qoo_key_sym(kb, event->keycode) == XKB_KEY_u)) {
		explicit_bzero(lock->password, sizeof(lock->password));
		lock->len = 0;
	} else if (sym == XKB_KEY_BackSpace) {
		if (lock->typed_at != private_view(cursor)) lock->typed_at = 0;
		while (lock->len > 0) {
			unsigned char byte = (unsigned char)lock->password[--lock->len];
			lock->password[lock->len] = '\0';
			if ((byte & 0xc0) != 0x80) {
				break; // removed a whole character
			}
		}
	} else if (!ctrl) {
		char text[16];
		int n = xkb_state_key_get_utf8(kb->xkb_state, code, text, sizeof(text));
		if (n <= 0 || n >= (int)sizeof(text) || (unsigned char)text[0] < 0x20 ||
				text[0] == 0x7f || lock->len + n > LOCK_MAX_PASSWORD) {
			if (caps_changed) {
				lock_render(lock);
			}
			return;
		}
		uint32_t here = private_view(cursor);
		if (!lock->len) lock->typed_at = here;
		else if (lock->typed_at != here) lock->typed_at = 0;
		memcpy(lock->password + lock->len, text, n);
		lock->len += n;
		lock->password[lock->len] = '\0';
	} else {
		return;
	}
	lock->failed = false;
	lock->message = NULL;
	lock_render(lock);
}

/* This changes when somebody at the desk does something. What a guest does
 * (guest.c) is no reason to leave it open. */
static uint64_t last_done(struct qoo_server *server) {
	uint64_t seq = 0;
	struct qoo_cursor *cursor;
	wl_list_for_each(cursor, &server->cursors, link) {
		if (!cursor->guest || cursor->own) {
			seq = cursor->focus_seq > seq ? cursor->focus_seq : seq;
			seq = cursor->key_seq > seq ? cursor->key_seq : seq;
			seq = cursor->pointer_seq > seq ? cursor->pointer_seq : seq;
		}
	}
	return seq;
}

/* Every few seconds: keep the clock right, and lock an idle desktop. */
static int lock_tick(void *data) {
	struct qoo_lock *lock = data;
	struct qoo_server *server = lock->server;
	uint32_t now = qoo_now_msec();
	uint64_t done = last_done(server);
	bool film = qoo_idle_inhibited(server, NULL);
	if (server->idle_notify) { // (what waits for nobody to be here waits for its end too)
		wlr_idle_notifier_v1_set_inhibited(server->idle_notify, film);
	}
	if (done != lock->seen_seq || film) {
		lock->seen_seq = done;
		lock->active_at = now;
	}
	if (server->locked) {
#ifdef HAVE_PAM
		if (lock->check_source && now - lock->check_since > CHECK_LIMIT_MS) {
			lock_check_stop(lock, "Checking that took too long. Try again");
		}
#endif
		char clock[16];
		qoo_clock_brief(server, clock, sizeof(clock));
		if (strcmp(clock, lock->drawn_clock)) {
			lock_render(lock);
		}
	} else if (lock->after_ms > 0 && (int)(now - lock->active_at) >= lock->after_ms) {
		qoo_lock(server);
	}
	wl_event_source_timer_update(lock->tick, 5000);
	return 0;
}

/* Lock after this many minutes without anyone doing anything; 0: never. */
void qoo_lock_set_after(struct qoo_server *server, double minutes) {
	if (server->lock) {
		server->lock->after_ms = minutes > 0 ? (int)(minutes * 60000) : 0;
		server->lock->active_at = qoo_now_msec();
	}
}

void qoo_lock_describe(struct qoo_server *server, FILE *out) {
	struct qoo_lock *lock = server->lock;
	fprintf(out, "{\"ok\":true,\"locked\":%s,\"available\":%s,\"entered\":%d,"
		"\"failed\":%s,\"checking\":%s,\"clock\":\"%s\",\"after_seconds\":%d}",
		server->locked ? "true" : "false",
		qoo_lock_available(server) ? "true" : "false",
		lock ? lock->len : 0, lock && lock->failed ? "true" : "false",
		lock && lock->checking ? "true" : "false",
		lock && server->locked ? lock->drawn_clock : "",
		lock ? lock->after_ms / 1000 : 0);
}

void qoo_lock_init(struct qoo_server *server) {
	struct qoo_lock *lock = calloc(1, sizeof(*lock));
	lock->server = server;
	lock->check_fd = -1;
	wl_list_init(&lock->views);
	const char *fixed = getenv("QOO_LOCK_PASSWORD");
	lock->fixed_password = fixed && fixed[0] ? strdup(fixed) : NULL;
	unsetenv("QOO_LOCK_PASSWORD"); // (no business of the programs qoo starts)
	struct passwd *pw = getpwuid(getuid());
	if (pw && pw->pw_name) {
		snprintf(lock->user, sizeof(lock->user), "%s", pw->pw_name);
		lock->have_user = true;
	}
	const char *after = getenv("QOO_LOCK_AFTER"); // minutes
	if (after && atof(after) > 0) {
		lock->after_ms = (int)(atof(after) * 60000);
	}
	lock->active_at = qoo_now_msec();
	lock->tick = wl_event_loop_add_timer(server->loop, lock_tick, lock);
	wl_event_source_timer_update(lock->tick, 5000);
	server->lock = lock;
}
