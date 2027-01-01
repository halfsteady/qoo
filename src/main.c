#include <getopt.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <wlr/types/wlr_ext_image_capture_source_v1.h>
#include <wlr/types/wlr_ext_image_copy_capture_v1.h>
#include <wlr/types/wlr_fractional_scale_v1.h>
#include <wlr/types/wlr_presentation_time.h>
#include <wlr/types/wlr_primary_selection_v1.h>
#include <wlr/types/wlr_screencopy_v1.h>
#include <wlr/types/wlr_single_pixel_buffer_v1.h>
#include <wlr/types/wlr_subcompositor.h>
#include <wlr/types/wlr_viewporter.h>
#include <wlr/types/wlr_xdg_output_v1.h>

#include "qoo.h"

/* Leave the event loop free between font searches. */
struct popup_fonts {
	struct wl_event_source *timer;
	int next;
};

static int prepare_font(void *data) {
	struct popup_fonts *fonts = data;
	if (qoo_prepare_popup_font(fonts->next++) &&
			wl_event_source_timer_update(fonts->timer, 60) == 0) {
		return 0;
	}
	wl_event_source_remove(fonts->timer);
	fonts->timer = NULL;
	return 0;
}

static int handle_signal(int signal_number, void *data) {
	struct qoo_server *server = data;
	wl_display_terminate(server->display);
	return 0;
}

static void usage(const char *argv0) {
	printf("Usage: %s [-s startup-command] [-d]\n"
		"\n"
		"  -s CMD   run CMD once the compositor is up (as cursor 1)\n"
		"  -d       verbose logging\n"
		"\n"
		"Settings live in ~/.config/qoo/config (see README); each of these\n"
		"environment variables overrides its setting there:\n"
		"  QOO_MOD=super|alt         modifier for compositor bindings (default super)\n"
		"  QOO_SHORTCUTS=qoo|mac     the shortcuts that people start with (default qoo)\n"
		"  QOO_TERMINALS=LIST        more apps where Cmd+C is Ctrl+Shift+C, by their app ids\n"
		"  QOO_TERMINAL=CMD          terminal for Mod+Return (default: the best there is)\n"
		"  XKB_DEFAULT_LAYOUT=LIST   what keyboards write, e.g. us,gr (with XKB_DEFAULT_VARIANT\n"
		"                            and XKB_DEFAULT_OPTIONS)\n"
		"  QOO_KEY_REPEAT=N|off      how often a second a key that is held comes (default 30)\n"
		"  QOO_KEY_DELAY=MS          and after how long (default 400)\n"
		"  QOO_SCREENSHOT=CMD        run by Print and Mod+Shift+S instead of qoo's own way\n"
		"  QOO_WALLPAPER=FILE        desktop background: a PNG or JPEG picture\n"
		"  QOO_BACKDROP=NAME         or a generated one: dusk (default) ocean forest ember\n"
		"                            plum slate mist night\n"
		"  QOO_CLOCK=12|24           the panel's clock (default 24)\n"
		"  QOO_CLOCK_DATE=off        the time without the date\n"
		"  QOO_ANIMATIONS=off        nothing slides, grows or fades (or fast, or relaxed;\n"
		"                            default on)\n"
		"  QOO_MOTION=less           things fade in place instead of moving\n"
		"  QOO_SHADOWS=off           no shadows around windows\n"
		"  QOO_CORNERS=slight|square less round corners, or none (default round)\n"
		"  QOO_TITLE_BARS=compact|large  lower title bars, or higher ones (default regular)\n"
		"  QOO_TITLE_BUTTONS=left    the buttons of a title bar at its left end\n"
		"  QOO_ACCENT=subtle|strong  a thinner line in your colour around a window, or a\n"
		"                            thicker one (default regular)\n"
		"  QOO_INFINITE=on           desktops are infinite unless told otherwise\n"
		"  QOO_MINIMAP=on|off        the map of an infinite desktop: always, or never\n"
		"  QOO_PANEL=off             no panel\n"
		"  QOO_POINTERS=shared       every mouse drives cursor 1 (default: one cursor per mouse)\n"
		"  QOO_HW_CURSOR=0|1         the monitor draws your pointer: never, or also if this is\n"
		"                            no virtual machine (default: only in one)\n"
		"  QOO_DESKTOPS=N            desktops on each screen, 1 to %d (default 4)\n"
		"  QOO_VIRTUAL_SCREENS=LIST  screens with no monitor, e.g. \"1920x1080 1280x720\"\n"
		"  QOO_LOCK_AFTER=MINUTES    lock the screen after this long without input\n"
		"  QOO_LOCK_PASSWORD=TEXT    unlock with this instead of the login password (demos)\n"
		"  QOO_AUTOSTART_APPS=off    leave ~/.config/autostart and /etc/xdg/autostart alone\n"
		"  QOO_JOINING=on            people can come in from a browser, with a sign-in\n"
		"  QOO_SHARE_CLIPBOARD=off   in a virtual machine: a clipboard apart from the computer's\n"
		"                            that shows it\n"
		"  QOO_MAC_HANDOFF=on        in a virtual machine on a Mac: windows of that Mac can be\n"
		"                            used on the Mac itself\n"
		"  QOO_CONFIG=FILE           read this config file instead\n"
		"  QOO_STARTUP=CMD           the same; with -s as well, both are run\n"
		"  QOO_HEADLESS_SIZE=WxH     size of the headless output (default 1920x1080)\n",
		argv0, QOO_MAX_DESKTOPS);
}

int main(int argc, char *argv[]) {
	char *startup_cmd = NULL;
	enum wlr_log_importance verbosity = WLR_INFO;
	int c;
	while ((c = getopt(argc, argv, "s:dh")) != -1) {
		switch (c) {
		case 's':
			startup_cmd = optarg;
			break;
		case 'd':
			verbosity = WLR_DEBUG;
			break;
		default:
			usage(argv[0]);
			return c == 'h' ? 0 : 1;
		}
	}
	wlr_log_init(verbosity, NULL);

	/* These are asked for further down. But a library may start a thread before that (Pango
	 * does, for the fonts), and one that does not hold them back is given them in our
	 * place, and all of qoo dies of it. A thread starts with what is held back here. */
	sigset_t ours;
	sigemptyset(&ours);
	sigaddset(&ours, SIGINT);
	sigaddset(&ours, SIGTERM);
	sigprocmask(SIG_BLOCK, &ours, NULL);

	struct qoo_server server = {0};
	server.ipc_fd = -1;
	const char *restart = getenv("QOO_CAN_RESTART");
	server.can_restart = restart && !strcmp(restart, "1");
	/* What desktop files go by that are for some desktops only. (Started from within
	 * another desktop, it is still not that one.) */
	const char *desktop = getenv("XDG_CURRENT_DESKTOP");
	if (!desktop || !qoo_word_in(desktop, "qoo", ":")) {
		setenv("XDG_CURRENT_DESKTOP", "qoo:wlroots", 1);
	}
	unsetenv("QOO_CAN_RESTART"); // Only this qoo has the launcher waiting for it.
	wl_list_init(&server.pastes);
	qoo_config_load(&server); // fills in environment variables not already set
	const char *mod = getenv("QOO_MOD");
	server.mod = mod && !strcmp(mod, "alt") ? WLR_MODIFIER_ALT : WLR_MODIFIER_LOGO;
	qoo_terminal_now(&server);
	const char *screenshot = getenv("QOO_SCREENSHOT");
	server.screenshot_cmd = screenshot && screenshot[0] ? screenshot : NULL;
	const char *fullscreen = getenv("QOO_FULLSCREEN");
	server.fullscreen_desktop = !fullscreen || strcmp(fullscreen, "window");
	const char *pointers = getenv("QOO_POINTERS");
	server.shared_pointer = pointers && !strcmp(pointers, "shared");

	server.display = wl_display_create();
	/* An app that is busy for a moment is not cut off for being behind with
	 * its events (the default leaves room for a second or so of mouse). */
	wl_display_set_default_max_buffer_size(server.display, 1024 * 1024);
	server.loop = wl_display_get_event_loop(server.display);
	server.backend = wlr_backend_autocreate(server.loop, &server.session);
	if (!server.backend) {
		wlr_log(WLR_ERROR, "failed to create backend");
		return 1;
	}
	qoo_people_init(&server);
	qoo_desktop_init(&server);
	server.renderer = qoo_renderer_create(server.backend);
	if (!server.renderer) {
		wlr_log(WLR_ERROR, "failed to create renderer");
		return 1;
	}
	wlr_renderer_init_wl_display(server.renderer, server.display);
	server.allocator = qoo_allocator_create(server.backend, server.renderer);
	if (!server.allocator) {
		wlr_log(WLR_ERROR, "failed to create allocator");
		return 1;
	}

	qoo_output_setup_virtual(&server);

	/* Must be in place before any client can connect. */
	qoo_input_init(&server);
	qoo_cseat_init(&server);

	struct wlr_compositor *compositor =
		wlr_compositor_create(server.display, 6, server.renderer);
	wlr_subcompositor_create(server.display);
	wlr_data_device_manager_create(server.display);
	wlr_primary_selection_v1_device_manager_create(server.display);
	wlr_viewporter_create(server.display);
	wlr_single_pixel_buffer_manager_v1_create(server.display);
	wlr_fractional_scale_manager_v1_create(server.display, 1);
	/* When a picture was really on the screen (the scene says so): a player keeps the
	 * sound to it. */
	wlr_presentation_create(server.display, server.backend, 2);

	qoo_anim_init(&server);
	qoo_plane_init(&server, compositor);
	qoo_output_init(&server);
	wlr_xdg_output_manager_v1_create(server.display, server.output_layout);
	/* Screen capture: screenshots (grim) and remote viewing (wayvnc). */
	wlr_screencopy_manager_v1_create(server.display);
	wlr_ext_image_copy_capture_manager_v1_create(server.display, 1);
	wlr_ext_output_image_capture_source_manager_v1_create(server.display, 1);
	qoo_capture_init(&server);

	qoo_toplevel_init(&server);
	qoo_hang_init(&server);
	qoo_layer_init(&server);
	qoo_foreign_init(&server);
	qoo_lock_init(&server);
	qoo_pointer_init();

	const char *socket = wl_display_add_socket_auto(server.display);
	if (!socket) {
		wlr_log(WLR_ERROR, "failed to open a Wayland socket");
		wlr_backend_destroy(server.backend);
		return 1;
	}
	if (!wlr_backend_start(server.backend)) {
		wlr_log(WLR_ERROR, "failed to start backend");
		wlr_backend_destroy(server.backend);
		wl_display_destroy(server.display);
		return 1;
	}

	/* Screens that exist only to be looked at from elsewhere. */
	const char *virtual_screens = getenv("QOO_VIRTUAL_SCREENS");
	for (const char *p = virtual_screens; p && *p;) {
		int width = 0, height = 0, used = 0;
		if (sscanf(p, " %dx%d%n", &width, &height, &used) < 2) {
			wlr_log(WLR_ERROR, "virtual_screens: expected WIDTHxHEIGHT, got \"%s\"", p);
			break;
		}
		const char *error = qoo_output_add_virtual(&server, width, height, NULL, NULL);
		if (error) {
			wlr_log(WLR_ERROR, "virtual_screens: %s", error);
		}
		p += used;
	}

	/* Cursor 1 always exists. */
	struct qoo_cursor *first = qoo_cursor_create(&server, NULL, NULL, true);

	setenv("WAYLAND_DISPLAY", socket, true);
	/* What apps go by: which desktop this is (the second name is for what knows
	 * this kind of compositor, and not qoo), and that it is no X11. A login at the
	 * console says "tty" of itself, or another desktop's name. */
	setenv("XDG_CURRENT_DESKTOP", "qoo:wlroots", true);
	setenv("XDG_SESSION_DESKTOP", "qoo", true);
	setenv("XDG_SESSION_TYPE", "wayland", true);
	unsetenv("DISPLAY");
	if (!qoo_ipc_init(&server, socket)) {
		wlr_log(WLR_ERROR, "control socket unavailable");
	}
	qoo_homes_init(&server);
	qoo_widgets_init(&server, compositor);
	qoo_hands_init(&server);
	qoo_handoff_init(&server);

	struct sigaction ignore = {.sa_handler = SIG_IGN, .sa_flags = SA_NOCLDWAIT};
	sigaction(SIGCHLD, &ignore, NULL);
	signal(SIGPIPE, SIG_IGN);
	struct wl_event_source *asked[] = {
		wl_event_loop_add_signal(server.loop, SIGINT, handle_signal, &server),
		wl_event_loop_add_signal(server.loop, SIGTERM, handle_signal, &server),
	};

	qoo_notify_init(&server);
	qoo_config_say(&server);
	qoo_homes_say(&server, NULL);
	qoo_log_init(&server);

	struct qoo_autostart *entry;
	wl_list_for_each(entry, &server.autostart, link) {
		entry->pid = qoo_spawn(&server, first, entry->command);
	}
	const char *startups[] = {getenv("QOO_STARTUP"), startup_cmd};
	pid_t startup[2] = {0};
	for (int i = 0; i < 2; i++) {
		if (startups[i] && startups[i][0]) {
			startup[i] = qoo_spawn(&server, first, startups[i]);
		}
	}
	qoo_autostart_begin(&server, first, startup[0]);
	unsetenv("QOO_STARTUP"); // (not for the programs qoo starts)
	unsetenv("QOO_BY"); // (and these are about a qoo that this one may run in)
	unsetenv("QOO_LOAN");
	unsetenv("QOO_SESSION");
	qoo_reopen_init(&server);
	qoo_widgets_start(&server);
	qoo_joining_begin(&server);

	wlr_log(WLR_INFO, "qoo running: WAYLAND_DISPLAY=%s QOO_SOCKET=%s", socket,
		server.ipc_path ? server.ipc_path : "(none)");
	qoo_sleep_init(&server);
	qoo_power_init(&server);
	qoo_svg_init(&server);
	qoo_sound_init(&server);
	struct popup_fonts fonts = {0};
	fonts.timer = wl_event_loop_add_timer(server.loop, prepare_font, &fonts);
	if (fonts.timer) {
		wl_event_source_timer_update(fonts.timer, 200);
	}
	wl_display_run(server.display);
	/* (Before anything is taken down: most of it is left to the kernel, see below, and what is
	 * looked for here is what was lost along the way.) */
	qoo_stats_leaks();
	for (size_t i = 0; i < sizeof(asked) / sizeof(asked[0]); i++) {
		if (asked[i]) {
			wl_event_source_remove(asked[i]);
		}
	}
	if (fonts.timer) {
		wl_event_source_remove(fonts.timer);
	}
	qoo_exit_finish(&server);
	qoo_sleep_finish(&server);
	qoo_power_finish();
	qoo_svg_finish();
	qoo_sound_finish();
	qoo_reopen_finish(&server);
	qoo_hang_finish(&server);
	qoo_handoff_finish();
	qoo_homes_finish(&server);

	qoo_agent_stop(&server);
	qoo_audience_finish(&server);
	qoo_door_finish(&server);
	qoo_widgets_finish();
	qoo_ipc_finish(&server);
	wl_display_destroy_clients(server.display);
	/* The display is never torn down (see below), so remove its socket by
	 * hand rather than leave a dead one for the next program to find. */
	const char *runtime_dir = getenv("XDG_RUNTIME_DIR");
	if (runtime_dir) {
		char path[512];
		snprintf(path, sizeof(path), "%s/%s", runtime_dir, socket);
		unlink(path);
		snprintf(path, sizeof(path), "%s/%s.lock", runtime_dir, socket);
		unlink(path);
	}
	/* Hand the screen and input devices back (matters on real hardware);
	 * the process is exiting, so the kernel reclaims everything else. */
	wl_list_remove(&server.new_input.link);
	wl_list_remove(&server.new_output.link);
	wlr_backend_destroy(server.backend);
	_exit(server.restart ? 85 : 0);
}
