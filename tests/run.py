#!/usr/bin/env python3
"""End-to-end tests for qoo. Run with ./dev test (inside the dev container).

Each test starts a fresh headless compositor, drives cursors through the
control socket exactly as an agent would, and checks what the applications
actually received. Screenshots land in tests/out/.
"""
import asyncio
import contextlib
import fcntl
import gc
import glob
import gzip
import http.client
import importlib.machinery
import importlib.util
import json
import os
import queue
import re
import select
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import traceback
import types
import urllib.parse
import urllib.request

# A test run as a script and helpers importing run must see the same OUT.
if __name__ == "__main__":
    sys.modules["run"] = sys.modules[__name__]

# Keep the same names available to scripts importing run.
from support import (
    ROOT, script, qooctl, wait_for, Vnc, Session, read, expect_file, answer, inside, panel_item, sheet,
    sheet_row, person, press, CAN, MAY, may, pick, switch, reset, row_in_view, click_row, qooers,
    chosen_of, right_click, desktop_names, frame_of, panel_windows, arrange_and_carry,
    drawing_and_palette, recent_dot, desktops, desktops_of, near, shot_pixel, shot_image, Reopening,
    one_replacement, delayed_scribble, ask_as, take, put, seen_by, steady, Guest, Wire, overview,
    settled, middle, start_carry, ICON, drag_picture, has_icon, drop_carried, infinite, look, place, RED,
    red_terminal, Image_open, at_once, lend, screen_name, Told, titled, usable, refused, no_admin, level,
    mine_rows, Browser, shared_start, Own, Desk, homes, home_size, wait_for_home_size, tap, ids, where,
    at_desk_pick, at_desk_visit, app_banner, view_of, Asked, tailscale, the_door, started_by,
    certificate, Serving, items, find_rows, in_picture, watched,
)
from cases.input import (
    test_starts, test_two_cursors_two_focuses, test_click_does_not_steal_focus,
    test_two_cursors_one_window, test_close_returns_focus, test_vnc_viewers_get_their_own_cursor,
    test_one_vnc_server_many_viewers, test_bindings_act_for_their_own_cursor,
    test_a_shared_pointer_moves_alone, test_move_a_keyboard_between_cursors, test_title_press,
    test_keyboard_layout_switch, test_pointer_images, test_typing_text, test_typed_for_where_it_began,
    test_nothing_is_left_held, test_a_click_is_for_what_was_there, test_who_is_shown_a_pointer,
    differs_below, test_what_is_in_a_hand_that_is_gone, test_a_screen_goes_from_under_a_pointer,
    test_keys_stay_out_of_another_windows_menu, test_keys_to_a_panel, test_no_key_goes_out_of_sight,
    test_a_pointer_that_an_app_hides, test_the_keys_go_to_what_is_in_front,
)
from cases.windows import (
    test_new_windows_at_an_edge, test_move_window_with_two_cursors, test_gtk_app, test_window_controls,
    test_full_screen, test_snap_and_pin, test_arrange_then_full_screen, windows_in_turn,
    test_windows_in_turn, test_windows_in_turn_on_a_phone, test_fit_then_go_back,
    test_full_screen_desktop, test_resize_keeps_the_other_sides, test_in_front_over_the_edge,
    test_window_geometry_keeps_the_title_clear, test_closing_window_keeps_its_clip,
    test_a_launch_is_good_for_a_window_it_opened, launch_for_window,
    test_late_activation_of_a_maximized_window, test_two_wait_for_one_launch,
    test_asking_late_about_a_launch, test_an_apps_name_takes_no_window_from_a_person,
    test_a_new_window_is_for_who_asked_for_it, test_a_full_screen_window_goes_with_its_desktop,
    test_bring_what_fills_a_side, test_a_launch_among_many, test_a_thin_frame_is_beside_what_is_in_it,
    test_a_thin_frame_at_the_edge, test_a_dialog_stays_in_front, test_a_dialog_and_who_is_beside_it,
    test_all_of_them_move, test_a_free_window_they_may_use, test_in_front_where_it_is_drawn,
    test_the_one_they_asked_for,
)
from cases.clipboard import (
    test_each_cursor_has_its_own_clipboard, test_two_people_copy_in_one_app, test_primary,
    test_an_agents_program_and_what_is_selected, test_middle_click_in_terminals,
    test_middle_click_in_one_editor, test_copy_then_close_the_editor,
    test_keep_copy_when_the_writer_exits, test_clipboard_at_restart, test_copy_outlives_its_source,
    test_not_everything_is_read_of_each_copy, test_copy_while_the_first_never_answers,
    test_what_is_not_saved, test_no_extra_read_through_a_door, test_what_is_held_of_a_copy,
    test_a_copy_that_cannot_be_held, test_the_app_copies_later, test_an_agent_and_a_late_copy,
    test_a_terminal_copies_when_it_is_done, test_a_person_pastes_into_an_agents_program,
    test_text_from_outside, test_an_agents_clipboard, test_what_an_agent_copied,
    test_an_agents_copy_in_flight, test_clipboard_drafts_are_bounded, test_text_at_the_end_of_a_pipe,
    test_text_that_keeps_coming, test_many_pastes_in_progress, test_text_that_is_cut_short,
    test_a_copy_starts_in_its_place,
)
from cases.notices import (
    test_notifications, test_recent_notifications, test_two_notice_actions, test_recent_from_apps,
    test_recent_window_access, test_recent_desktop_access, test_banner_follows_the_apps_windows,
    test_banner_action_needs_permission_to_use_the_app, test_recent_several_windows,
    test_a_notification_waits_its_turn, test_a_question_has_time_to_be_read, desk_mouse,
    test_a_question_needs_an_admin, test_a_question_without_an_admin_times_out,
    test_a_question_when_an_admin_disconnects, test_a_window_question_needs_an_admin_on_that_screen,
    test_a_notification_moved_under_a_click, test_a_notification_changes_one_picture,
    test_nobody_else_answers_the_question, test_a_question_there_is_no_room_for,
    test_a_question_that_moves_under_a_click, test_an_agent_presses_no_notification_of_a_persons,
    test_window_sharing_notice, test_notify_self, test_dismiss_after_last_window,
    test_card_of_an_app_that_has_closed, test_banner_on_a_shared_desktop, test_signin_banner,
    test_three_banners, test_own_app_banner, test_shared_home_app_banner,
)
from cases.menus import (
    test_panel, test_launcher_belongs_to_one_cursor, test_desktop_menu, test_taskbar_window_actions,
    test_a_search_in_somebody_elses_picture, test_private_sheets, test_desktop_menu_widget_visibility,
    test_only_the_desktops_in_the_list_count, test_a_press_on_somebody_elses_launcher,
    test_tile_selection_when_the_keyboard_opens, test_tile_on_a_phone, test_tiles_with_many_apps,
    test_qoos_own_apps_are_one_press_away, shortcut_keys, find_shortcuts, test_shortcuts_in_apps,
    test_shortcuts_on_my_screen, test_launcher_runs_commands, test_a_launcher_comes_into_sight,
    test_a_list_changes_where_nobody_sees_it, test_a_bar_under_a_pointer_that_rests,
    test_a_bar_where_another_screen_was, test_a_bar_that_is_drawn_again,
    test_minimized_window_in_the_bar, test_panel_app_letters, test_panel_after_an_app_arrives,
    test_large_icons, test_back_where_there_is_no_room, test_sliding_a_list, test_sheets_on_a_phone,
    test_question_buttons_on_a_phone, test_the_bar_says_if_there_are_apps, test_a_full_window_list,
    test_a_bar_with_little_room, test_the_bar_on_a_phone_turned_sideways,
    test_a_main_screen_with_little_room, test_a_bar_has_a_way_to_everything,
    test_a_list_goes_on_being_of_what_there_is, test_a_list_is_of_the_bar_it_hangs_from,
    test_a_list_begins_where_they_are, test_a_choice_stays_what_somebody_chose,
    test_a_menu_of_a_screen_that_goes, test_what_is_picked_can_be_seen,
    test_a_pause_is_for_a_key_that_is_held_too, test_what_is_open_stays_when_the_screen_turns,
    test_find_a_window_or_start_an_app, test_find_what_can_be_said_in_public,
    test_find_only_what_i_can_see, test_what_was_found_changes, test_find_on_an_infinite_desktop,
    test_what_is_closed_is_not_told, test_open_an_app_on_a_phone,
)
from cases.desktops import (
    test_last_ordinary_desktop, test_desktop_directions, test_virtual_screens_at_startup,
    test_two_screens, files_equal, test_a_program_works_out_of_sight, test_desktops,
    test_qooers_stay_on_their_desktop, test_screens_have_their_own_desktops, test_virtual_screens,
    test_overview, test_two_people_in_the_overview, test_the_overview_with_somebody_elsewhere,
    test_overview_and_screens, test_who_is_swiping_and_where, test_overview_scroll_by_two,
    test_a_window_halfway_across, test_swiping, test_animations, test_desktop_preview,
    test_the_size_of_a_desktop_preview, test_a_screen_goes_with_things_on_it, test_move_just_one_window,
    test_one_window_destinations, test_find_the_moved_window,
    test_desktops_go_while_somebody_is_away_or_moving, test_what_is_carried_in_the_overview_is_closed,
    test_carried_while_desktops_go, test_carried_to_a_screen_with_edges,
)
from cases.infinite import (
    test_infinite_desktop, test_ctrl_wheel_on_an_infinite_desktop, test_infinite_desktop_zoom,
    test_fit_all_in_the_bar, test_infinite_desktop_menus, test_infinite_desktop_has_bounds,
    test_infinite_desktop_map, test_infinite_desktop_and_back, test_infinite_desktops_are_remembered,
    test_infinite_views_finish_while_moving, test_infinite_views_renumbered,
    test_infinite_views_when_panning_stops, test_infinite_views_are_kept,
    test_infinite_views_with_damaged_reopen_file, test_infinite_views_by_person,
    test_infinite_views_at_capacity, test_infinite_views_left_over, test_infinite_views_damaged,
    test_infinite_desktop_full_screen_and_pins, test_infinite_desktop_tiles, test_infinite_desktop_edges,
    test_infinite_desktop_and_a_lent_cursor, test_infinite_desktop_in_the_overview,
    test_infinite_desktop_glides, test_two_people_on_an_infinite_desktop,
    test_full_screen_from_an_infinite_desktop, test_an_infinite_desktop_on_ones_own_screen,
    test_an_infinite_desktop_becomes_ordinary_in_use, test_a_pin_on_an_infinite_screen_of_ones_own,
    test_an_infinite_desktop_when_ones_screen_turns, test_a_window_on_every_infinite_desktop,
    test_near_on_an_infinite_desktop,
)
from cases.drag import (
    drag_pair, drag_over, SECOND_ICON, test_drag_icon_follows_and_is_private,
    test_drag_icon_over_an_agents_work, test_drag_icon_on_a_scaled_plane,
    test_drag_icon_in_a_private_view, test_drag_icon_for_a_guest, test_drag_icon_cursor_removed,
    test_drag_icon_on_a_background_desktop, test_drag_to_another_app, test_drag_on_other_screens,
    test_drag_over_window_buttons, test_drag_desktop_removed_under_pointer,
    test_drag_source_exits_over_bar, test_drag_through_the_desktop_bar, click_after_drag,
    test_drag_by_desktop_keys, test_drag_on_a_screen_of_ones_own, test_drag_starts_over_the_bar,
    test_drag_over_a_covered_button, test_drag_scrolling_a_list, test_drag_released_on_the_bar,
    test_the_keyboard_after_a_drag, test_a_key_let_go_of_in_a_drag, test_a_drop_and_what_opens,
    test_a_drop_and_either_app_gone, test_drag_text_between_editors, two_drag_pairs,
    test_two_drags_when_the_screen_turns, test_two_drags_at_once, test_drag_loses_its_source,
    test_drag_and_lock, test_drag_needs_both_apps, test_a_drag_that_is_broken_off,
    test_a_drag_across_a_gap,
)

OUT = os.path.join(ROOT, "tests", "out")


def test_screenshot_shortcuts(s):
    """Both screenshot keys run the chosen command once, for the cursor that asked."""
    path = os.path.join(s.dir, "captures")
    two = s.new_cursor("second")
    s.cmd("move", 1, 350, 300)
    s.cmd("move", two, 950, 300)
    s.cmd("key", 1, "Print")
    expect_file(path, "1\n")
    s.cmd("key", two, "alt+shift+s")
    expect_file(path, f"1\n{two}\n")
    s.alive()


test_screenshot_shortcuts.config = 'screenshot = echo "$QOO_CURSOR" >> {dir}/captures\n'
test_screenshot_shortcuts.env = {"QOO_SCREENSHOT": None}


def test_screenshots_in_one_second(s):
    """Two shortcuts during the same second must leave two different files."""
    for name, script in (
            ("date", "echo 20261223-090000"),
            ("grim", f'{shutil.which("grim")} "$@" && echo captured >> "$HOME/done"')):
        path = os.path.join(s.dir, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + script + "\n")
        os.chmod(path, 0o755)
    q = Session(s.name + "-capture", env={"PATH": s.dir + ":" + s.env["PATH"], "QOO_SCREENSHOT": None})
    try:
        q.cmd("move", 1, 350, 300)
        pictures = os.path.join(q.dir, "Pictures")
        first = os.path.join(pictures, "qoo-20261223-090000.png")
        for n, key in enumerate(("Print", "alt+shift+s"), 1):
            if n == 2:
                q.cmd("launcher", 1, "open")
                settled(q)
            q.cmd("key", 1, key)
            expect_file(os.path.join(q.dir, "done"), "captured\n" * n)
            if n == 1:
                with open(first, "rb") as f:
                    original = f.read()
        shots = os.listdir(pictures)
        assert len(shots) == 2 and all(name.endswith(".png") for name in shots), shots
        with open(first, "rb") as f:
            assert f.read() == original and original.startswith(b"\x89PNG")
    finally:
        q.close()


def test_reopen_after_arranging(s):
    """Notes put away, a drawing and its palette on a second, infinite desktop.
    Going back and forth and restarting both preserve the arrangement."""
    home = Reopening(s)
    env = {**home.env, "QOO_CAN_RESTART": "1"}
    with contextlib.closing(Session(s.name + "-before", env=env)) as q:
        q.cmd("move", 1, 500, 400)
        notes = home.launch(q, "notebook")
        put(q, notes, 230, 180)
        notes_frame = frame_of(q.windows()[notes])
        arrange_and_carry(q, notes)
        q.cmd("key", 1, "alt+m")
        assert q.windows()[notes]["minimized"] and not q.cursors()[1]["focus"]

        view, frames = drawing_and_palette(q, home)
        q.cmd("key", 1, "alt+shift+e")
        click_row(q, "restart")
        assert q.proc.wait(timeout=5) == 85

    with home.session("after") as q:
        assert desktop_names(q)[1] == "Sketches" and infinite(q, 2) == view
        home.offer(q, 3)
        home.back(q)
        notes, sketch, palette = [titled(q, title + "_MARKER")["id"]
                                  for title in ("NOTEBOOK", "SCRIBBLE", "COLOURS")]
        assert q.windows()[notes]["minimized"] and q.windows()[notes]["desktop"] == 1
        q.cmd("desktop", 1, 2)
        settled(q)
        assert look(q) == view and set(panel_windows(q)) == {sketch, palette}
        assert [frame_of(q.windows()[win]) for win in (sketch, palette)] == frames, q.windows()
        q.cmd("desktop", 1, 1)
        settled(q)
        q.cmd("click", 1, *panel_item(q, "window", notes))
        wait_for(lambda: frame_of(q.windows()[notes]) == notes_frame, "the original notes")
        assert q.cursors()[1]["focus"] == notes and not q.windows()[notes]["minimized"]
        home.offer(q, 0)


def test_settings_remove_keys(s):
    """Reach Remove from a field, and leave it without removing anything."""
    key = lambda name: s.cmd("key", 1, name)

    def focus(page, name):
        s.cmd("sheet", 1, "settings", page)
        for _ in range(len(sheet(s)["rows"])):
            key("Tab")
            now = sheet(s)
            row = now["rows"][now["selected"]]
            if row["id"] == name:
                assert row["visible"] and not row["tail"]["at"], row
                return
        raise AssertionError(name)

    desk = "desk-HEADLESS-1-2"
    focus("desktops", desk)
    s.type(1, "Work")
    key("Delete")
    assert len(desktop_names(s)) == 4 and sheet_row(s, desk)["value"] == "Work"
    for leave in ("Left", "Escape"):
        key("Right")
        assert sheet_row(s, desk)["tail"]["at"]
        key(leave)
        assert not sheet_row(s, desk)["tail"]["at"]
    key("Right")
    key("Tab")
    key("Up")
    assert not sheet_row(s, desk)["tail"]["at"]
    key("Return")
    assert desktop_names(s) == ["", "Work", "", ""]
    key("Right")
    s.type(1, "s")
    key("Return")
    assert desktop_names(s) == ["", "Works", "", ""]
    key("Right")
    key("Return")
    assert desktop_names(s) == ["", "", ""]
    assert not sheet_row(s, desk)["tail"]["at"]
    key("Return")
    assert len(desktop_names(s)) == 3

    focus("agents", "install-2")
    key("Right")
    assert sheet_row(s, "install-2")["tail"]["at"]
    click_row(s, "install-2")
    assert not sheet_row(s, "install-2")["tail"]["at"]
    key("Right")
    key("Return")
    assert s.cmd("settings")["settings"]["installs"] == "1"


test_settings_remove_keys.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_settings_paging(s):
    """After paging with the keyboard the selection is still in sight."""
    alex = Own(s, "Alex", "390x844")
    s.cmd("person", alex.who, "admin", "on")
    c = alex.cursor
    s.cmd("sheet", c, "settings", "general")
    s.cmd("key", c, "Down")
    for key in ("Page_Down", "Page_Down", "Page_Up", "Page_Up"):
        s.cmd("key", c, key)
        now = sheet(s, c)
        assert now["selected"] >= 0, key
        row = now["rows"][now["selected"]]
        assert row["visible"], (key, row)

    # A wheel can also leave a switch or a Remove button out of sight.
    # Enter must not activate one, even with the pointer in the margin.
    def scroll_away():
        box = sheet(s, c)
        alex.cmd("scroll-at", box["x"] + box["width"] - 8, box["y"] + box["height"] // 2, 24)

    alex.cmd("sheet", "settings", "desktops")
    alex.cmd("move", *middle(sheet_row(s, "all-infinite", c)))
    assert sheet(s, c)["selected"] >= 0
    scroll_away()
    assert not sheet_row(s, "all-infinite", c)["visible"]
    alex.cmd("key", "Return")
    assert infinite(s) is None

    alex.cmd("sheet", "settings", "desktops")
    desk = "desk-HEADLESS-1-1"
    click_row(s, desk, c)
    s.type(c, "Work")
    alex.cmd("key", "Right")
    assert sheet_row(s, desk, c)["tail"]["at"]
    scroll_away()
    assert not sheet_row(s, desk, c)["visible"] and not sheet_row(s, desk, c)["tail"]["at"]
    alex.cmd("key", "Right")
    assert sheet_row(s, desk, c)["visible"] and sheet_row(s, desk, c)["tail"]["at"]
    scroll_away()
    alex.cmd("key", "Return")
    assert desktop_names(s) == ["Work", "", "", ""]

    # Only help text fits at the bottom of this page. When the switch
    # comes back into view it should have the keyboard again.
    s.cmd("audience", alex.id, "size", "390x480")
    s.cmd("sheet", c, "settings", "windows")
    s.cmd("key", c, "Down")
    s.cmd("key", c, "Page_Down")
    assert sheet(s, c)["selected"] < 0 and not sheet_row(s, "fullscreen", c)["visible"]
    s.cmd("key", c, "Page_Up")
    now = sheet(s, c)
    assert now["selected"] >= 0 and now["rows"][now["selected"]]["id"] == "fullscreen"


def test_settings_page(s):
    """Settings: a page drawn by qoo, for the cursor that opened it. What is
    chosen takes effect at once and is kept for next time."""
    adapter = os.path.join(s.dir, "adapter")
    said = os.path.join(s.dir, "adapter.txt")
    with open(adapter, "w") as f:
        f.write(f"""#!/bin/sh
# Like the real one: with no task it lists them and waits for a number; it
# runs until it is told to stop or its input ends.
task=
case " $* " in *' -task '*) task=given ;; esac
if [ -z "$task" ]; then
    echo 'Choose a task on http://127.0.0.1:1' >&2
    echo '  1  demo/main' >&2
    echo '  2  other/side' >&2
    printf 'Task number (Enter to cancel) ' >&2
    read n || {{ echo no task selected >&2; exit 1; }}
    [ "$n" = stop ] && exit 0
    echo >&2
    echo "$n" > {said}.number
fi
echo "$QOO_SOCKET" > {said}.sock
printf '%s\\n' "$@" > {said}
echo waiting for the desk >&2
while read line; do
    [ "$line" = stop ] && {{ echo stop > {said}.end; exit 0; }}
done
echo eof > {said}.end
""")
    os.chmod(adapter, 0o755)

    def settings():
        return s.cmd("settings")["settings"]

    def page(name):
        box = next(p for p in sheet(s)["pages"] if p["id"] == name)
        s.cmd("move", 1, box["x"] + box["width"] // 2, box["y"] + box["height"] // 2)
        s.cmd("button", 1, "left")
        assert sheet(s)["page"] == name
        time.sleep(0.2)
        s.screenshot(f"settings-{name}")

    # It is in the launcher like an app.
    s.cmd("launcher", 1, "open")
    s.type(1, "settings\n")
    page_now = sheet(s)
    assert page_now["kind"] == "settings" and page_now["page"] == "general", page_now
    assert [p["id"] for p in page_now["pages"]] == \
        ["general", "appearance", "desktops", "windows", "qooers", "about"]
    assert page_now["width"] == 880 and 0 < page_now["x"] and \
        page_now["x"] + page_now["width"] < 1600

    # General: a box is typed into and Enter keeps it.
    click_row(s, "terminal")
    s.type(1, "foot -T from-settings\n")
    wait_for(lambda: settings().get("terminal") == "foot -T from-settings", "the terminal to be kept")
    assert sheet_row(s, "terminal")["value"] == "foot -T from-settings"
    assert sheet_row(s, "mod")["value"] == "Alt"
    s.cmd("key", 1, "Escape")
    assert not s.cursors()[1]["launcher"]
    before = set(s.windows())
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - before, "a terminal from the new setting")
    win = new.pop()
    wait_for(lambda: s.windows()[win]["title"] == "from-settings", "the terminal that was asked for")

    # Mod+comma opens it too; the pages are down the side.
    s.cmd("key", 1, "alt+comma")
    assert sheet(s)["kind"] == "settings"
    page("desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "Work")
    s.cmd("key", 1, "Down")  # (moving on keeps what was typed, like Enter)
    wait_for(lambda: desktop_names(s) == ["", "Work", "", ""], "desktop 2 to be called Work")
    click_row(s, "add-HEADLESS-1")
    wait_for(lambda: len(desktop_names(s)) == 5, "a fifth desktop")
    click_row(s, "desk-HEADLESS-1-5", part="tail")
    wait_for(lambda: desktop_names(s) == ["", "Work", "", ""], "the fifth desktop to go")

    page("windows")
    assert sheet_row(s, "fullscreen")["on"] is True
    click_row(s, "fullscreen")
    assert sheet_row(s, "fullscreen")["on"] is False and settings()["fullscreen"] == "window"
    click_row(s, "fullscreen")
    assert settings()["fullscreen"] == "desktop"

    # Qooers: that is an app of its own. The rest about one of them is a menu:
    # a name, a colour, one fewer.
    def more(who):
        s.cmd("sheet", 1, "person", who)
        assert sheet(s)["kind"] == "menu"
    page("qooers")
    click_row(s, "qooers")
    me = person(s, 1)
    assert sheet(s)["kind"] == "qooers" and "you" in sheet_row(s, f"person-{me}")["value"]
    more(me)
    click_row(s, "rename")
    s.cmd("key", 1, "BackSpace")
    s.type(1, "Ann\n")
    wait_for(lambda: s.cursors()[1]["name"] == "Ann", "qooer 1 to be called Ann")
    was = s.cursors()[1]["color"]
    more(me)
    click_row(s, "colour")
    wait_for(lambda: s.cursors()[1]["color"] != was, "a new colour for qooer 1")
    assert settings()["qooer.1"] == "Ann|" + s.cursors()[1]["color"]
    assert "remove" not in [r["id"] for r in sheet(s)["rows"]]  # (nobody removes themselves)
    qooers(s, "new")
    click_row(s, "add")
    wait_for(lambda: len(s.cursors()) == 2, "a second qooer")
    more(person(s, max(s.cursors())))
    click_row(s, "remove")
    wait_for(lambda: len(s.cursors()) == 1, "the second qooer to go")

    # An agent is one of them. It can be paused and ended from here.
    lent = s.cmd("share", "new", "bot @ Studio")["share"]["cursor"]
    qooers(s, person(s, lent))
    row = sheet_row(s, f"person-{person(s, lent)}")
    assert row["label"] == "bot" and chosen_of(s, "level-") == may("own") and "from Studio" in row["value"], row
    more(person(s, lent))
    click_row(s, "pause")
    assert s.cursors()[lent]["shared"]["paused"] is True and sheet_row(s, "pause")["on"] is True
    click_row(s, "end")
    wait_for(lambda: lent not in s.cursors(), "the loan to end")

    # Agents: a Controlplaine install is added once, and asked for its tasks
    # whenever the desktop is to be lent.
    s.cmd("set", "agent.command", text=adapter)
    qooers(s)
    click_row(s, "lend")

    def ids():
        return [r["id"] for r in sheet(s)["rows"]]

    first = sheet_row(s, "install-1")  # (the one on this machine is there to start with)
    assert (first["label"], first["value"]) == ("This machine", "http://127.0.0.1:7710"), first
    click_row(s, "new-name")
    s.type(1, "Studio")
    s.cmd("key", 1, "Tab")
    s.type(1, "studio, upstairs\n")  # (not an address: nothing is added)
    click_row(s, "add-install")
    assert "install-2" not in ids() and sheet_row(s, "new-server")["value"] == "studio, upstairs"
    click_row(s, "new-server")
    for _ in "studio, upstairs":
        s.cmd("key", 1, "BackSpace")
    s.type(1, "https://cp.example/\n")
    click_row(s, "add-install")
    second = sheet_row(s, "install-2")  # (added although nothing answers there to say who it is)
    assert (second["label"], second["value"]) == ("Studio", "https://cp.example"), second
    assert settings()["install.2"] == "Studio|https://cp.example||" and settings()["installs"] == "2"
    assert "did not answer" in sheet_row(s, "note")["label"]
    assert sheet_row(s, "new-name")["value"] == "" and sheet_row(s, "new-server")["value"] == ""

    # Lending: the install's adapter is started, lists its tasks and waits.
    # What is lent is said on the same page, and it is a step of its own.
    click_row(s, "lend-2")
    tasks = lambda: [r["label"] for r in sheet(s)["rows"] if r["id"].startswith("task-")]
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks the install has")
    assert sheet_row(s, "lend-may")["pick"] == "see+open" and sheet_row(s, "lend-desktop")["pick"] == "All of them"
    assert not sheet_row(s, "lend-go")["enabled"]
    assert "Every terminal" in sheet_row(s, "lend-summary")["label"]
    click_row(s, "task-2")
    s.screenshot("lend")
    assert sheet_row(s, "task-2")["on"] and sheet_row(s, "lend-go")["label"] == "Lend to other/side"
    rows = sheet(s)["rows"]
    assert [r["id"] for r in rows[-2:]] == ["lend-summary", "lend-go"]
    words = rows[-2]["label"]
    assert "Every terminal in other/side" in words and "open its own apps" in words, words
    assert "all desktops on all screens" in words and "run as you" in words, words
    assert not os.path.exists(said)  # (nothing is lent by choosing)
    # To look only: another adapter, started for that. The choice of a task
    # stands. All this is for this loan, and only kept if that is asked for.
    before = settings()
    pick(s, "lend-may", "see")
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks again")
    assert sheet_row(s, "task-2")["on"] and sheet_row(s, "lend-may")["pick"] == "see"
    words = sheet_row(s, "lend-summary")["label"]
    assert "can look at windows" in words and "Programs" not in words, words
    press(s, "lend-may", "see")  # (with neither there would be nothing for it)
    assert sheet_row(s, "lend-may")["pick"] == "nothing+open"
    row = sheet_row(s, "lend-may")
    assert not next(c for c in row["cells"] if c["name"] == "open")["enabled"] and "See" in row["value"]
    press(s, "lend-may", "open")
    assert sheet_row(s, "lend-may")["pick"] == "nothing+open"
    pick(s, "lend-may", "all")
    wait_for(lambda: tasks() == ["demo/main", "other/side"], "the tasks once more")
    assert "control windows, and open its own apps" in sheet_row(s, "lend-summary")["label"]
    assert settings() == before
    click_row(s, "lend-keep")
    assert settings()["agent.control"] == "on" and settings()["agent.windows"] == "all"
    assert not sheet_row(s, "lend-keep")["enabled"] and "Saved" in sheet_row(s, "lend-keep")["label"]
    s.cmd("set", "agent.windows")
    s.cmd("set", "agent.screen", "BROWSER")
    click_row(s, "back")
    click_row(s, "back")
    click_row(s, "lend")  # (from the start, it is as it usually is)
    click_row(s, "lend-2")
    wait_for(tasks, "the tasks for that screen")
    assert sheet_row(s, "lend-screen")["pick"] == "HEADLESS-1"
    assert settings()["agent.screen"] == "BROWSER"
    assert "no such screen" in s.q.cmd("share", "ask", "screen=BROWSER", "agent")["error"]
    click_row(s, "back")
    wait_for(lambda: "lend-2" in ids(), "the installs again")
    click_row(s, "lend-2")
    wait_for(tasks, "the tasks once more")
    click_row(s, "task-2")
    assert "all desktops on HEADLESS-1" in sheet_row(s, "lend-summary")["label"]
    assert not os.path.exists(said)
    click_row(s, "lend-go")
    expect_file(said + ".number", "2\n")  # (told on its input, not started again)
    expect_file(said, "-server\nhttps://cp.example\n-screen\nHEADLESS-1\n-control\n")
    assert read(said + ".sock").strip() == s.env["QOO_SOCKET"]
    assert settings()["install.2"] == "Studio|https://cp.example|other/side|"
    # Then it is the list again, with what the adapter says for as long as
    # nobody has come of it.
    row = wait_for(lambda: (lambda r: r if "waiting for the desk" in r["value"] else None)(sheet_row(s, "loan-2")),
                   "the page to show what the adapter says")
    assert row["label"] == "other/side  ·  Studio" and sheet_row(s, "drop-2")["label"] == "End it", row

    # Each install has its own: another can be asked meanwhile, and put down.
    click_row(s, "lend")
    assert not sheet_row(s, "lend-2")["enabled"]
    click_row(s, "lend-1")
    wait_for(tasks, "the other install's tasks")
    click_row(s, "back")
    wait_for(lambda: "lend-1" in ids() and not tasks(), "the other install put down")
    click_row(s, "back")
    assert sheet_row(s, "drop-2")["label"] == "End it"
    time.sleep(0.5)
    if os.path.exists(said + ".end"):
        os.remove(said + ".end")
    click_row(s, "drop-2")
    expect_file(said + ".end", "stop\n")
    assert "loan-2" not in ids()

    # Next time the install is asked afresh, and the task it was lent to
    # last is chosen already. The adapter runs for as long as qoo keeps
    # its input open, not just until it has started.
    os.remove(said + ".end")
    os.remove(said + ".number")
    click_row(s, "lend")
    click_row(s, "lend-2")
    wait_for(tasks, "its tasks again")
    assert sheet_row(s, "task-2")["value"] == "last time" and sheet_row(s, "task-2")["on"]
    click_row(s, "task-1")
    click_row(s, "lend-go")
    expect_file(said + ".number", "1\n")
    time.sleep(1.0)
    assert sheet_row(s, "drop-2")["label"] == "End it" and not os.path.exists(said + ".end")
    click_row(s, "lend")

    # Taking an install away stops what it was doing.
    click_row(s, "install-2", part="tail")
    wait_for(lambda: "install-2" not in ids(), "the install to go")
    expect_file(said + ".end", "stop\n")
    assert settings()["installs"] == "1" and "install.2" not in settings()

    # An install says who it is when it is added, and the Controlplaine on
    # this machine can be asked which ones it knows.
    def site(port, cpi, name, peers=()):
        root = os.path.join(s.dir, f"site-{port}")
        os.makedirs(os.path.join(root, "api", "federation"))
        with open(os.path.join(root, "api", "health"), "w") as f:
            json.dump({"ok": True, "installation": {"name": name, "icon": "bolt"},
                       "installation_id": cpi, "owner_features": ["send_v1", "qoo_v1"]}, f)
        with open(os.path.join(root, "api", "federation", "peers"), "w") as f:
            json.dump({"peers": [{"installation_id": c, "alias": a, "created_at": "x",
                                  "origin": f"http://127.0.0.1:{p}"} for a, c, p in peers]}, f)
        s.helpers.append(subprocess.Popen(
            [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1",
             "--directory", root], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    site(8471, "cpi_here", "Here", [("Faraway", "cpi_far", 8472), ("Impostor", "cpi_other", 8472)])
    site(8472, "cpi_far", "Far Away Studio")
    time.sleep(0.5)
    s.cmd("set", "agent.local", text="http://127.0.0.1:8471")
    assert "suggest-1" not in ids()  # (nothing is asked until the person asks)
    click_row(s, "find")
    wait_for(lambda: [(r["label"], r["value"]) for r in sheet(s)["rows"] if r["id"].startswith("suggest-")] ==
             [("Add Faraway", "http://127.0.0.1:8472"), ("Add Impostor", "http://127.0.0.1:8472")],
             "the installs this machine's Controlplaine knows")
    # One that is not who the local Controlplaine says it is stays out.
    click_row(s, "suggest-2")
    wait_for(lambda: "not the install" in sheet_row(s, "note")["label"], "the impostor to be refused")
    assert "install-2" not in ids()
    click_row(s, "suggest-1")
    wait_for(lambda: "install-2" in ids(), "the install that was found")
    found = sheet_row(s, "install-2")
    assert (found["label"], found["value"]) == ("Faraway", "http://127.0.0.1:8472"), found
    assert settings()["install.2"] == "Faraway|http://127.0.0.1:8472||cpi_far"
    assert "suggest-1" not in ids()  # (it is in the list now; no need to offer it)
    # Typed with no name, it gets the name the install gives itself.
    click_row(s, "install-2", part="tail")
    wait_for(lambda: "install-2" not in ids(), "it to go again")
    click_row(s, "new-server")
    s.type(1, "http://127.0.0.1:8472\n")
    click_row(s, "add-install")
    wait_for(lambda: "install-2" in ids(), "the install typed in")
    assert sheet_row(s, "install-2")["label"] == "Far Away Studio"
    # Unencrypted is for this machine only.
    click_row(s, "new-server")
    s.type(1, "http://cp.example\n")
    click_row(s, "add-install")
    assert "Not added" in sheet_row(s, "note")["label"] and "install-3" not in ids()

    # About: the version, and what changed in each.
    page("about")
    headers = [r["label"] for r in sheet(s)["rows"] if r["kind"] == "header"]
    assert headers[0].startswith("qoo ") and not any(h.startswith("0.1.0") for h in headers), headers
    assert any(row["label"].startswith("•") for row in sheet(s)["rows"])
    click_row(s, "earlier")
    assert "earlier" not in ids()
    headers = [r["label"] for r in sheet(s)["rows"] if r["kind"] == "header"]
    assert any(h.startswith("0.1.0") for h in headers), headers
    said = [r["label"] for r in sheet(s)["rows"] if r["kind"] == "text"]
    assert not any("*" in line or "`" in line or line.startswith("  -") for line in said), said
    with open(os.path.join(ROOT, "CHANGELOG.md")) as f:
        news = [part.count("\n- ") for part in f.read().split("\n## ")[1:]]
    assert [int(line.split()[1]) for line in said if line.startswith("…and ")] == [n - 12 for n in news if n > 12], news

    # Left and Right turn the pages; a second cursor has its own.
    s.cmd("key", 1, "Right")
    assert sheet(s)["page"] == "general"
    other = s.new_cursor()
    assert s.cmd("sheet", other, "settings", "windows")["open"]
    assert sheet(s, other)["page"] == "windows" and sheet(s)["page"] == "general"
    s.cmd("key", other, "Escape")
    assert sheet(s, other) is None and sheet(s)["kind"] == "settings"
    s.cmd("key", 1, "Escape")

    # All of it is in one file, to be read next time.
    assert not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout
    kept = read(os.path.join(os.environ.get("XDG_CONFIG_HOME") or
                             os.path.join(s.dir, ".config"), "qoo", "settings"))
    assert "terminal = foot -T from-settings\n" in kept and "qooer.1 = Ann|" in kept and \
        "desktops.HEADLESS-1 = |Work||\n" in kept, kept
    s.alive()


def test_appearance(s):
    """Settings → Appearance: the background (a style, or a picture found in
    the usual places or typed), the clock, the size of the pointers."""
    from PIL import Image
    pictures = os.path.join(s.dir, "Pictures")
    os.makedirs(pictures)
    Image.new("RGB", (320, 180), (200, 40, 40)).save(os.path.join(pictures, "red.png"))
    Image.new("RGB", (4000, 2400), (40, 60, 200)).save(os.path.join(pictures, "blue.jpg"), quality=95)
    with open(os.path.join(pictures, "notes.jpg"), "w") as f:
        f.write("not a picture at all\n")
    with open(os.path.join(pictures, "words.txt"), "w") as f:
        f.write("nor this\n")
    settings = lambda: s.cmd("settings")["settings"]
    spot = 800, 600
    dusk = s.pixel("dusk", *spot)

    s.cmd("sheet", 1, "settings", "appearance")
    page = sheet(s)
    assert page["page"] == "appearance", page
    styles = [r["id"] for r in page["rows"] if r["id"].startswith("backdrop-")]
    assert styles[:3] == ["backdrop-dusk", "backdrop-ocean", "backdrop-forest"] and len(styles) == 8
    assert sheet_row(s, "backdrop-dusk")["on"] and not sheet_row(s, "backdrop-forest")["on"]
    # The pictures that are pictures, by what is in them and not their names.
    found = {r["label"]: r["id"] for r in page["rows"] if r["id"].startswith("picture-")}
    assert sorted(found) == ["blue.jpg", "red.png"], found

    # A style: at once, behind the page, and kept.
    click_row(s, "backdrop-forest")
    assert settings()["backdrop"] == "forest" and sheet_row(s, "backdrop-forest")["on"]
    assert not sheet_row(s, "backdrop-dusk")["on"]
    forest = s.pixel("forest", 60, 600)  # (beside the page)
    r, g, b = forest
    assert g > r and g > b, forest
    click_row(s, "backdrop-mist")
    assert min(s.pixel("mist", 60, 600)) > 120

    # A picture from the list: a JPEG far bigger than the screen...
    click_row(s, found["blue.jpg"])
    assert settings()["wallpaper"].endswith("/Pictures/blue.jpg")
    assert near(s.pixel("blue", 60, 600), (40, 60, 200), by=12)
    assert sheet_row(s, found["blue.jpg"])["on"] and not sheet_row(s, "backdrop-mist")["on"]
    # ...a PNG...
    click_row(s, found["red.png"])
    assert near(s.pixel("red", 60, 600), (200, 40, 40), by=4)
    # ...and one typed, with ~ for home.
    click_row(s, "wallpaper")
    for _ in range(80):
        s.cmd("key", 1, "BackSpace")
    s.type(1, "~/Pictures/blue.jpg\n")
    wait_for(lambda: near(s.pixel("typed", 60, 600), (40, 60, 200), by=12), "the typed picture")
    assert settings()["wallpaper"] == "~/Pictures/blue.jpg"
    # A file that is no picture: the style shows, and the page says why.
    click_row(s, "wallpaper")
    for _ in range(80):
        s.cmd("key", 1, "BackSpace")
    s.type(1, "~/Pictures/notes.jpg\n")
    wait_for(lambda: min(s.pixel("unreadable", 60, 600)) > 120, "the style to show instead")
    assert any("could not read" in r["label"] for r in sheet(s)["rows"])
    assert sheet_row(s, "backdrop-mist")["on"]
    # Choosing a style puts the picture away.
    click_row(s, "backdrop-dusk")
    assert settings()["wallpaper"] == "" and settings()["backdrop"] == "dusk"
    assert sheet_row(s, "wallpaper")["value"] == ""
    s.cmd("key", 1, "Escape")
    assert s.pixel("dusk-again", *spot) == dusk

    # The clock: 12 hours, no date.
    clock = lambda: next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    wide = clock()["width"]
    s.cmd("sheet", 1, "settings", "appearance")
    assert sheet_row(s, "clock")["value"] == "0 to 23" and sheet_row(s, "clock_date")["on"]
    click_row(s, "clock_date")
    assert settings()["clock_date"] == "off" and not sheet_row(s, "clock_date")["on"]
    wait_for(lambda: clock()["width"] < wide - 40, "the date to go from the bar")
    short = clock()["width"]
    click_row(s, "clock")
    assert settings()["clock"] == "12" and sheet_row(s, "clock")["value"].startswith("1 to 12")
    wait_for(lambda: clock()["width"] > short + 8, "am or pm in the bar")
    s.screenshot("twelve")
    click_row(s, "clock")
    click_row(s, "clock_date")
    # (Kept as chosen, not forgotten: the config file may say otherwise.)
    assert settings()["clock"] == "24" and settings()["clock_date"] == "on"
    wait_for(lambda: clock()["width"] == wide, "the clock as it was")

    # Pointers: bigger at once.
    assert sheet_row(s, "cursor_size")["value"] == "Ordinary"
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 500, 500)
    tag = 500 + 28 + 3, 500 + 52 + 7  # where its name tag is at twice the size
    assert not near(s.pixel("small", *tag), (66, 153, 255))
    s.cmd("sheet", 1, "settings", "appearance")
    click_row(s, "cursor_size")
    click_row(s, "cursor_size")
    assert settings()["cursor_size"] == "48" and sheet_row(s, "cursor_size")["value"] == "Larger"
    s.cmd("key", 1, "Escape")
    s.cmd("move", 1, 500, 500)
    assert near(s.pixel("big", *tag), (66, 153, 255))
    s.alive()


def test_settings_are_read_at_start(s):
    """What Settings kept last time is how qoo starts: under the environment,
    over the config file."""
    assert desktop_names(s) == ["Front", "", "Back"]
    assert s.cursors()[1]["name"] == "Zed" and s.cursors()[1]["color"] == "#102030"
    assert s.cmd("settings")["settings"]["terminal"] == "foot -T kept"
    # Colours, who is kept off which desktop, the background, the clock.
    assert desktops_of(s, "colors") == [None, "#34c28a", None]
    assert desktops_of(s, "closed") == [[], [], [7]]  # (cursor 1 is an admin's, who is off none)
    assert s.q.cmd("desktop", 1, 3)["ok"] and s.cmd("desktop", 1, 1)["ok"]
    r, g, b = s.pixel("ember", 300, 800)
    assert r > g and r > b, (r, g, b)
    clock = next(i for i in s.cmd("panel")["items"] if i["kind"] == "clock")
    assert 50 < clock["width"] < 90, clock  # (no date; am or pm, from the config file)
    before = set(s.windows())
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - before, "a terminal")
    win = new.pop()
    wait_for(lambda: s.windows()[win]["title"] == "kept", "the terminal Settings chose")
    # (fullscreen = window was kept: no desktop is made for a full-screen window)
    s.cmd("fullscreen", win, "on")
    wait_for(lambda: s.windows()[win]["fullscreen"], "full screen")
    assert len(desktop_names(s)) == 3
    s.alive()


test_settings_are_read_at_start.config = (
    "terminal = foot -T config\ndesktops = 6\nbackdrop = forest\nclock = 12\n")
test_settings_are_read_at_start.settings = (
    "desktops.HEADLESS-1 = Front||Back\nqooer.1 = Zed|#102030\n"
    "desktop_colors.HEADLESS-1 = |#34c28a|\ndesktop_closed.HEADLESS-1 = ||1,7\n"
    "backdrop = ember\nclock_date = off\n"
    "terminal = foot -T kept\nfullscreen = window\n")


def test_remote_viewers_use_the_shell(s):
    """Two remote viewers work the desktop with mouse and keyboard only,
    the way someone in a browser would: panel, launcher, title bar buttons."""
    one = s.vnc_server(5914, "-t")
    two = Vnc(5914)
    one.pointer(400, 400)
    two.pointer(1100, 500)
    c1, c2 = sorted(wait_for(lambda: len(s.cursors()) == 2 and s.cursors(), "two cursors"))

    # Viewer one: Apps button, search, Enter.
    one.click(*panel_item(s, "apps"))
    wait_for(lambda: s.cursors()[c1]["launcher"], "viewer one's launcher")
    assert not s.cursors()[c2]["launcher"]
    one.type("mousep")
    wait_for(lambda: s.cmd("launcher", c1)["launcher"]["query"] == "mousep", "the query")
    before = set(s.windows())
    one.type("\n")
    editor = wait_for(lambda: set(s.windows()) - before, "the editor").pop()
    assert s.cursors()[c1]["focus"] == editor and s.cursors()[c2]["focus"] is None

    # Viewer two: right-click the desktop, pick the terminal with the mouse.
    two.pointer(1300, 800)
    two.pointer(1300, 800, 4)
    two.pointer(1300, 800, 0)
    state = wait_for(lambda: s.cmd("launcher", c2)["launcher"], "viewer two's launcher")
    row = state["results"].index("Terminal")
    before = set(s.windows())
    two.click(state["x"] + 120, state["first_row_y"] + row * state["row_height"] + 20)
    term = wait_for(lambda: set(s.windows()) - before, "the terminal").pop()
    assert s.cursors()[c2]["focus"] == term and s.cursors()[c1]["focus"] == editor
    time.sleep(0.8)

    # Each types into their own window; viewer two then maximizes theirs.
    out = os.path.join(s.dir, "typed.txt")
    two.type(f"echo from-two > {out}\n")
    one.type("from one")
    expect_file(out, "from-two\n")
    w = s.windows()[term]
    two.click(w["x"] + w["width"] - 3 - 45, w["y"] + 3 + 13)
    wait_for(lambda: s.windows()[term]["tile"] == "maximized", "the terminal to maximize")
    assert s.cursors()[c1]["focus"] == editor
    time.sleep(0.3)
    s.screenshot("remote")

    # Viewer one's editor is now buried; its panel button brings it back up
    # (rather than minimizing it, as it would if it were already in front).
    one.click(*panel_item(s, "window", editor))
    wait_for(lambda: list(s.windows())[0] == editor, "the editor to come to the front")
    assert s.windows()[editor]["focused_by"] == [c1]
    assert not s.windows()[editor]["minimized"]
    one.type(" and back")
    assert s.cursors()[c2]["focus"] == term
    s.alive()


def test_layer_shell_clients(s):
    """Other people's desktop pieces work: a wallpaper program, a bar that
    reserves space, and a launcher that takes one cursor's keyboard only."""
    a, b, picked = (os.path.join(s.dir, n) for n in ("a.txt", "b.txt", "picked.txt"))
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)

    # A wallpaper program paints the desktop behind everything.
    s.cmd("spawn", 1, text="swaybg -c '#224466'")
    wait_for(lambda: [l for l in s.layers() if l["layer"] == "background" and l["mapped"]],
             "swaybg's surface")
    wait_for(lambda: s.pixel("wallpaper", 30, 880) == (0x22, 0x44, 0x66),
             "the desktop to show swaybg's colour")
    # qoo's own panel is still on top of it, and windows are in front.
    assert s.pixel("wallpaper", 30, 10) != (0x22, 0x44, 0x66)

    # A bar along the bottom reserves its strip: windows keep out of it.
    usable = s.outputs()["HEADLESS-1"]["usable"]
    assert (usable["y"], usable["height"]) == (34, 866), usable
    config = os.path.join(s.dir, "waybar.json")
    with open(config, "w") as f:
        json.dump({"layer": "top", "position": "bottom", "height": 30,
                   "modules-left": ["custom/label"], "modules-center": ["wlr/taskbar"],
                   "modules-right": ["clock"],
                   "custom/label": {"format": "a third-party bar"},
                   "clock": {"tooltip-format": "the time, from a bar's popup"},
                   "wlr/taskbar": {"format": "{title}", "on-click": "activate"}}, f)
    style = os.path.join(s.dir, "waybar.css")
    with open(style, "w") as f:
        f.write("* { font-family: sans-serif; font-size: 12px; }\n"
                "window#waybar { background: #a03060; color: white; }\n"
                "#taskbar button { min-width: 120px; padding: 0; margin: 0; }\n"
                "tooltip { background: #101010; } tooltip label { color: white; }\n")
    s.cmd("spawn", 1, text=f"waybar -c {config} -s {style}")
    bar = wait_for(lambda: [l for l in s.layers() if l["namespace"] == "waybar" and l["mapped"]],
                   "waybar", timeout=20)[0]
    assert bar["y"] + bar["height"] == 900 and bar["exclusive_zone"] > 0, bar
    usable = wait_for(lambda: (u := s.outputs()["HEADLESS-1"]["usable"])["height"] < 866 and u,
                      "the bar to reserve space")
    assert usable["y"] + usable["height"] == bar["y"], (usable, bar)
    s.cmd("tile", win_a["id"], "max")
    win = wait_for(lambda: (w := s.windows()[win_a["id"]])["height"] == usable["height"] and w,
                   "the maximized window to stop at the bar")
    assert win["y"] + win["height"] == bar["y"], win
    wait_for(lambda: s.pixel("bar", 300, 890) == (0xa0, 0x30, 0x60), "the bar to be drawn")
    s.cmd("tile", win_a["id"], "none")

    # The bar's taskbar lists qoo's windows. Clicking one focuses it for
    # the cursor that clicked, and for nobody else.
    time.sleep(0.5)
    chosen = set()
    for x in (740, 860):  # the two buttons, either side of the middle
        s.cmd("move", two, x, 885)
        s.cmd("button", two, "left")
        wait_for(lambda: s.cursors()[two]["focus"] not in chosen, f"a click at {x} to focus a window")
        chosen.add(s.cursors()[two]["focus"])
        assert s.cursors()[1]["focus"] == win_a["id"]
    assert chosen == {win_a["id"], win_b["id"]}, chosen
    s.screenshot("taskbar")
    s.click_window(two, win_b["id"])
    assert s.cursors()[two]["focus"] == win_b["id"]

    # The bar's own popups (here the clock's tooltip) open and close.
    def bar_popups():
        return [l for l in s.layers() if l["namespace"] == "waybar"][0]["popups"]
    assert bar_popups() == 0
    for x in (1570, 1574, 1578, 1582):
        s.cmd("move", two, x, 886)
        time.sleep(0.1)
    wait_for(lambda: bar_popups() == 1, "the clock's tooltip", timeout=6)
    s.screenshot("tooltip")
    s.cmd("move", two, 1100, 500)
    wait_for(lambda: bar_popups() == 0, "the tooltip to close", timeout=6)
    s.alive()

    # A launcher from another project asks for the keyboard. It gets the
    # keyboard of the cursor that started it; the other cursor keeps typing
    # into its own window.
    s.type(1, "before ")
    s.cmd("spawn", two, text=f"sh -c 'printf \"alpha\\nbeta\\ngamma\\n\" | fuzzel --dmenu > {picked}'")
    menu = wait_for(lambda: [l for l in s.layers() if l["keyboard"] == "exclusive" and l["mapped"]],
                    "fuzzel")[0]
    assert menu["typing"] == [two], menu
    time.sleep(0.3)
    s.type(two, "gam")
    s.type(1, "during ")
    s.screenshot("fuzzel")
    s.type(two, "\n")
    expect_file(picked, "gamma\n")
    wait_for(lambda: not [l for l in s.layers() if l["keyboard"] == "exclusive"], "fuzzel to go")
    # Its keyboard is back in its own window.
    s.type(two, "back\n")
    s.type(1, "after\n")
    expect_file(a, "before during after\n")
    expect_file(b, "back\n")
    assert s.cursors()[1]["focus"] == win_a["id"]
    assert s.cursors()[two]["focus"] == win_b["id"]
    s.alive()


test_layer_shell_clients.dbus = True  # (waybar wants a session bus)


def test_lock_screen(s):
    """Locked means locked for every cursor: no app hears a key or a click
    until the password is typed."""
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    two = s.new_cursor("guest")
    s.cmd("move", 1, 400, 300)
    win_a = s.terminal(1, a)
    s.cmd("move", two, 1100, 500)
    win_b = s.terminal(two, b)
    time.sleep(0.5)
    s.type(1, "one ")
    assert s.cmd("locked")["locked"] is False
    spot = s.windows()[win_b["id"]]["content"]
    spot = (spot["x"] + 60, spot["y"] + 400)  # inside window B, clear of the arrows
    before = s.pixel("unlocked", *spot)

    s.cmd("key", 1, "alt+l")
    state = s.cmd("locked")
    assert state["locked"] and state["available"], state
    covered = s.pixel("locked", *spot)
    assert covered != before, (spot, before, covered)  # the window is covered

    # Keys from either cursor go to the password field, not to the apps.
    s.type(two, "hunter2")
    s.type(1, "xy")
    assert s.cmd("locked")["entered"] == 9
    s.cmd("key", two, "BackSpace")
    assert s.cmd("locked")["entered"] == 8
    s.cmd("key", 1, "Escape")
    assert s.cmd("locked")["entered"] == 0
    # Clicks and shortcuts do nothing.
    s.click_window(two, win_a["id"])
    s.cmd("key", two, "alt+space")
    s.cmd("key", 1, "alt+q")
    s.cmd("move", 1, 30, 15)
    s.cmd("button", 1, "left")
    s.cmd("launcher", two, "open")  # (not even when asked through the socket)
    cursors = s.cursors()
    assert cursors[two]["focus"] == win_b["id"] and cursors[two]["launcher"] is False, cursors
    assert cursors[1]["launcher"] is False and len(s.windows()) == 2

    # A wrong password does not open it.
    s.type(two, "letmein\n")
    state = s.cmd("locked")
    assert state["locked"] and state["failed"] and state["entered"] == 0, state
    s.screenshot("wrong")

    # The right one does, from any keyboard; apps get their keyboards back.
    s.type(two, "open sesame\n")
    assert s.cmd("locked")["locked"] is False
    assert s.pixel("after", *spot) == before
    s.type(1, "two\n")
    s.type(two, "bee\n")
    expect_file(a, "one two\n")
    expect_file(b, "bee\n")
    s.alive()


test_lock_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_display_settings(s):
    """Screens can be resized, scaled and rotated: through qooctl, and by
    display-settings programs that speak wlr-output-management."""
    a = os.path.join(s.dir, "a.txt")
    win = s.terminal(1, a)
    s.cmd("tile", win["id"], "max")
    wait_for(lambda: s.windows()[win["id"]]["width"] == 1600, "maximize")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (1600, 900, 1), out

    # A new resolution: the panel and the maximized window follow.
    s.cmd("output", "HEADLESS-1", "mode", "1280x720")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"]) == (1280, 720), out
    wait_for(lambda: s.windows()[win["id"]]["width"] == 1280, "the window to follow")
    assert s.windows()[win["id"]]["height"] == 720 - 34
    from PIL import Image
    with Image.open(s.screenshot("720p")) as image:
        assert image.size == (1280, 720), image.size

    # HiDPI: at scale 2 the desktop is half as many points across, and the
    # screen still has all its pixels.
    s.cmd("output", "HEADLESS-1", "mode", "1600x900", "scale", "2")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (800, 450, 2), out
    wait_for(lambda: s.windows()[win["id"]]["width"] == 800, "the window to follow")
    clock = wait_for(lambda: [i for i in s.cmd("panel")["items"] if i["kind"] == "clock"
                              and 700 < i["x"] + i["width"] <= 800], "the panel to follow")
    with Image.open(s.screenshot("hidpi")) as image:
        assert image.size == (1600, 900), image.size
    time.sleep(0.3)
    s.type(1, "sharp\n")
    expect_file(a, "sharp\n")

    # A display-settings program sees the same thing and can change it.
    listing = s.run("wlr-randr")
    assert "HEADLESS-1" in listing and "Scale: 2.0" in listing, listing
    s.run("wlr-randr", "--output", "HEADLESS-1", "--scale", "1.5", "--transform", "90")
    out = s.outputs()["HEADLESS-1"]
    assert (out["scale"], out["transform"]) == (1.5, "90"), out
    assert (out["width"], out["height"]) == (600, 1066), out
    s.run("wlr-randr", "--output", "HEADLESS-1", "--scale", "1", "--transform", "normal")
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (1600, 900, 1), out

    # Nonsense is refused and changes nothing.
    for bad in (["mode", "banana"], ["scale", "40"], ["off"], ["wobble"]):
        reply = s.q.cmd("output", "HEADLESS-1", *bad)
        assert not reply["ok"], (bad, reply)
    assert s.q.cmd("output", "NOPE-1", "scale", "2")["ok"] is False
    assert s.outputs()["HEADLESS-1"]["width"] == 1600
    s.alive()


def test_config_file(s):
    """Settings come from the config file: screens, autostart, idle lock."""
    out = s.outputs()["HEADLESS-1"]
    assert (out["width"], out["height"], out["scale"]) == (640, 400, 2), out
    assert out["usable"]["y"] == 0 and s.cmd("panel")["items"] == [], out  # panel = off
    assert s.cmd("desktops")["count"] == 2
    # The autostart program is running, as cursor 1.
    win = wait_for(lambda: list(s.windows().values()), "the autostart window")[0]
    assert win["focused_by"] == [1], win
    time.sleep(0.5)
    s.type(1, "started\n")
    expect_file(os.path.join(s.dir, "auto.txt"), "started\n")
    # After a few seconds with no input the screen locks itself.
    assert s.cmd("locked")["after_seconds"] == 3
    wait_for(lambda: s.cmd("locked")["locked"], "the idle lock", timeout=20)
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False
    s.alive()


test_config_file.env = {"QOO_LOCK_PASSWORD": "pw"}
test_config_file.config = """
# a comment
output HEADLESS-1 mode 1280x800 scale 2   # trailing comment
lock_after = 0.05
panel = off
desktops = 2
autostart = foot -e sh -c 'cat > {dir}/auto.txt'
no_such_setting = 1
"""


def test_a_running_app_opens_a_window_for_whoever_asked(s):
    """Many apps are one program however often they are started: start one a
    second time and the one already running opens the window. That window is
    the doing of whoever started it the second time, not of whoever is using
    the app: it opens where they are, and is theirs to type in."""
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "mousepad")["id"]
    time.sleep(1.0)
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]

    # A program on a desktop out of sight starts the editor I have open.
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="mousepad --opening-mode=window")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert s.cursors()[1]["focus"] == mine and desktops_of(s, "current") == 1
    assert not windows[its]["visible"]  # (nothing came up in front of me)
    assert [w["id"] for w in agent.cmd("windows")["windows"] if w["visible"]] == [its]

    # A window I open in it myself is still mine, there and then...
    before = set(s.windows())
    s.cmd("key", 1, "ctrl+shift+n")
    new = wait_for(lambda: set(s.windows()) - before, "my new window").pop()
    time.sleep(0.3)
    assert (s.windows()[new]["desktop"], s.windows()[new]["focused_by"]) == (1, [1])
    # ...and someone else at the desk who starts it gets one of their own.
    two = s.new_cursor("guest")
    s.cmd("move", two, 1200, 600)
    before = set(s.windows())
    s.cmd("spawn", two, text="mousepad --opening-mode=window")
    theirs = wait_for(lambda: set(s.windows()) - before, "the guest's window").pop()
    time.sleep(0.3)
    assert s.windows()[theirs]["focused_by"] == [two] and s.cursors()[1]["focus"] == new
    # Kept off a desktop, the program is told so in a way it can act on.
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "off")
    reply = agent.cmd("desktop", cid, 3)
    assert (reply["ok"], reply["code"], reply["dispatched"]) == (False, "denied", False), reply
    s.alive()


test_a_running_app_opens_a_window_for_whoever_asked.dbus = True


def rename_saved_screen(home, old, new):
    """Simulate another connector between runs without changing the files' modes."""
    for path in (home.env["QOO_SETTINGS"], home.views, home.state):
        text = read(path)
        if old in text:
            with open(path, "w") as f:
                f.write(text.replace(old, new))


def test_reopen_screen_round_trip(s):
    """A new monitor takes a copy. Going back restores the original and both offers once."""
    home, out = Reopening(s), "HEADLESS-1"
    with home.session("browser") as q:
        q.cmd("desktop-name", out, 1, "Work")
        q.cmd("desktop-color", out, 1, "#34c28a")
        q.cmd("desktop-infinite", out, 1, "on")
        home.launch(q, "scribble")
        q.cmd("send", home.launch(q, "notebook"), "desktop", 2)
        alex = Own(q, "Alex")
        level(q, alex.cursor, "desktop", out, 2, "nothing")
        main = look(q, 1, "pan", 310, -80)
        own = look(q, alex.cursor, "pan", -230, 60)
    rename_saved_screen(home, out, "BROWSER")
    with home.session("monitor") as q:
        assert desktops_of(q, "names")[0] == "Work" and desktops_of(q, "colors")[0] == "#34c28a"
        alex = Own(q, "Alex")
        assert infinite(q) == main and view_of(q, alex) == own
        assert desktops_of(q, "access")[1]["people"][str(alex.who)] == "nothing"
        home.offer(q, 2)
        q.cmd("key", 1, "Return")
        click_row(q, "window-1")
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        q.cmd("desktop-name", out, 1, "Monitor")
        assert look(q, 1, "pan", 140, 0) != main
        assert look(q, alex.cursor, "pan", 0, 140) != own
    rows = [line.split("|") for line in read(home.state).splitlines()]
    assert sorted((row[1], row[-1]) for row in rows) == [("BROWSER", "notebook"), (out, "scribble")], rows
    rename_saved_screen(home, out, "MONITOR")
    rename_saved_screen(home, "BROWSER", out)
    with home.session("back") as q:
        assert desktops_of(q, "names")[0] == "Work" and infinite(q) == main
        assert view_of(q, Own(q, "Alex")) == own
        home.offer(q, 2)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        assert titled(q, "NOTEBOOK_MARKER")["desktop"] == 2
        assert len(q.windows()) == 2
        home.offer(q, 0)


def test_limits_while_a_screen_is_away(s):
    """A window that waits for its screen is for whom it was there, not for whom the desktop it is on now is."""
    q, out = s, screen_name(s)
    dock = q.cmd("output-add", "1280x720", "DOCK")["name"]
    robin, alex, kim = [Own(q, name, "1600x900") for name in ("Robin", "Alex", "Kim")]
    level(q, robin.cursor, "desktop", dock, 1, "see")
    level(q, alex.cursor, "desktop", dock, 1, "nothing")
    level(q, kim.cursor, "desktop", out, 1, "see")
    q.cmd("move", 1, 1700, 300)
    w = q.spawn_window(1, "foot -T bluebell -w 500x300 cat")["id"]
    assert q.windows()[w]["output"] == dock, q.windows()

    def seen(who):
        there = [n for n in who.see()["windows"] if n["title"] == "bluebell"]
        return there and ("use" if q.q.cmd("click", who.cursor, *who.spot("bluebell"))["ok"] else "see")
    for turn in range(2):
        q.cmd("output-remove", dock)
        wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
        assert (seen(robin), seen(alex), seen(kim)) == ("see", [], "use"), (turn, seen(robin), seen(alex), seen(kim))
        assert "access" not in q.windows()[w], q.windows()[w]
        q.cmd("output-add", "1280x720", dock)
        wait_for(lambda: q.windows()[w]["output"] == dock, "it to go home")
    # Put somewhere on purpose, it is for whom that is.
    q.cmd("output-remove", dock)
    wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
    q.cmd("send", w, "desktop", 2)
    for who in (robin, alex, kim):
        who.cmd("desktop", 2)
        assert seen(who) == "use", who
    # Whoever is kept to one desktop does not get what waits there for another.
    q.cmd("send", w, "desktop", 1)
    q.cmd("output-add", "1280x720", dock)
    q.cmd("send", w, "screen", dock)
    q.cmd("move", 1, 400, 300)
    kim.cmd("desktop", 1)
    q.cmd("sheet", 1, "person", kim.who)
    click_row(q, "only")
    assert q.cmd("settings")["settings"]["kept"] == f"n:Kim={out}:1"
    q.cmd("output-remove", dock)
    wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
    assert not seen(kim), q.windows()[w]


def may_click(q, cursor, w):
    """May they use that window, wherever it is? (With a cursor at the main screen, which reaches every one.)"""
    w = q.windows()[w]
    told = q.q.cmd("click", cursor, w["x"] + 40, w["y"] + 60)
    assert told["ok"] or refused(told, "denied"), told
    return told["ok"]


def test_limits_of_a_screen_that_is_off(s):
    """What is said of a desktop while its screen is switched off counts at once for what waits for it,
    and one that is put in or taken away there leaves each window with its own."""
    q, out = s, screen_name(s)
    dock = q.cmd("output-add", "1280x720", "DOCK")["name"]
    two = q.new_cursor("two")
    level(q, two, "admin", "off")
    q.cmd("move", 1, 1700, 300)
    w = q.spawn_window(1, "foot -T bluebell -w 500x300 cat")["id"]
    assert q.windows()[w]["output"] == dock, q.windows()
    may = lambda: may_click(q, two, w)
    assert may()
    def switch(to, where):
        q.cmd("output", dock, to)
        wait_for(lambda: q.windows()[w]["output"] == where, f"it to be on {where}")
    switch("off", out)
    assert may()
    level(q, two, "desktop", dock, 1, "nothing")
    assert not may()
    level(q, two, "desktop", dock, 1, "default")
    assert may()
    level(q, two, "desktop", dock, 1, "nothing")
    q.cmd("desktop-add", dock, 0)
    assert not may()
    switch("on", dock)
    assert q.windows()[w]["desktop"] == 2 and not may(), q.windows()[w]
    switch("off", out)
    q.cmd("desktop-remove", dock, 1)
    assert not may()
    switch("on", dock)
    assert q.windows()[w]["desktop"] == 1 and not may(), q.windows()[w]
    # The one it belongs to goes: it is on the one that is there then, and under the rules of that.
    switch("off", out)
    q.cmd("desktop-remove", dock, 1)
    assert may()
    switch("on", dock)
    assert may() and q.windows()[w]["desktop"] == 1, q.windows()[w]


def test_reopen_what_waited(s):
    """Quit while its screen is away, it comes again as one that belongs there: with what was said of
    that desktop, and on it, if the screen is back."""
    home, out = Reopening(s), "HEADLESS-1"
    two_may = lambda q, name: may_click(q, q.new_cursor("two"), titled(q, name + "_MARKER")["id"])
    with home.session("first") as q:
        q.cmd("desktop-name", out, 1, "Desk")  # (both have settings of their own)
        dock = q.cmd("output-add", "1280x720", "DOCK")["name"]
        two = q.new_cursor("two")
        level(q, two, "admin", "off")
        level(q, two, "desktop", dock, 1, "nothing")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "screen", dock)
        assert not may_click(q, two, w)
        q.cmd("output-remove", dock)
        wait_for(lambda: q.windows()[w]["output"] == out, "it to come here")
        assert not may_click(q, two, w)
    with home.session("away") as q:
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["output"] == out
        assert not two_may(q, "SCRIBBLE"), q.windows()
        # And one that was on every desktop is under the rules of none.
        q.cmd("output-add", "1280x720", dock)
        w = home.launch(q, "notebook")
        q.cmd("send", w, "screen", dock)
        q.cmd("pin", w, "desktops", "on")
        assert two_may(q, "NOTEBOOK")
    with home.session("pinned") as q:
        home.offer(q, 2)
        home.back(q)
        w, other = titled(q, "NOTEBOOK_MARKER"), titled(q, "SCRIBBLE_MARKER")
        q.cmd("focus", 1, other["id"])  # (they lie on top of each other)
        assert not two_may(q, "SCRIBBLE"), q.windows()  # (still)
        q.cmd("focus", 1, w["id"])
        assert w["output"] == out and "access" not in w, w
        assert two_may(q, "NOTEBOOK")


def test_reopen_freed_while_away(s):
    """A window freed from its tile while the screen is away goes back to its floating place."""
    home, dock = Reopening(s), "DOCK"
    with home.session("first") as q:
        q.cmd("desktop-name", "HEADLESS-1", 1, "Desk")
        q.cmd("output-add", "1280x720", dock)
        x = q.outputs()[dock]["x"]
        w = home.launch(q, "scribble")
        q.cmd("send", w, "screen", dock)
        put(q, w, x + 260, 120)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 640, "the right half")
        q.cmd("output", dock, "off")
        q.cmd("tile", w, "none")
        wait_for(lambda: place(q, w) == (260, 120), "the window to be free")
        settled(q)
    with home.session("away") as q:
        home.offer(q, 1)  # Leave the offer for when the screen is back.
    with home.session("back") as q:
        q.cmd("output-add", "1280x720", dock)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (q.outputs()[dock]["x"] + 260, 120), q.windows()[w]


def test_reopen_panned_while_away(s):
    """Where the windows were on the missing desktop, even if it is seen from elsewhere now."""
    home, dock = Reopening(s), "DOCK"
    with home.session("first") as q:
        q.cmd("desktop-name", "HEADLESS-1", 1, "Desk")
        q.cmd("output-add", "1280x720", dock)
        q.cmd("desktop-infinite", dock, 1, "on")
        x = q.outputs()[dock]["x"]
        for name, left in (("scribble", 260), ("colours", 420), ("notebook", 340)):
            q.cmd("move", 1, 400, 300)
            w = home.launch(q, name)
            q.cmd("send", w, "screen", dock)
            put(q, w, x + left, 120)
        q.cmd("move", 1, x + 600, 300)
        anchor = look(q, 1, "pan", 120, 40)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 640, "the right half")
        last = look(q, 1, "pan", 850, 90)
        assert place(q, w)[0] < x
        q.cmd("output-remove", dock)
        # A window first tiled here has no old tile anchor.
        q.cmd("tile", titled(q, "COLOURS_MARKER")["id"], "left")
    with home.session("away") as q:
        home.offer(q, 3)
    with home.session("back") as q:
        q.cmd("output-add", "1280x720", dock)
        x = q.outputs()[dock]["x"]
        q.cmd("move", 1, x + 500, 300)
        now = look(q, 1, "pan", -100, 75)
        q.cmd("move", 1, 400, 300)
        home.offer(q, 3)
        home.back(q)
        a, b, c = [titled(q, name + "_MARKER")["id"] for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
        wait_for(lambda: all(q.windows()[w]["width"] == 640 for w in (b, c)), "the tiles to come back")
        left, top = x - now["x"], -now["y"]
        assert place(q, a) == (left + 260, top + 120), q.windows()[a]
        panel = q.cmd("panel")["height"]
        assert place(q, b) == (left + anchor["x"] + 640, top + anchor["y"] + panel), q.windows()[b]
        assert place(q, c) == (left + last["x"], top + last["y"] + panel), q.windows()[c]
        q.cmd("tile", b, "none")
        assert place(q, b) == (left + 340, top + 120), q.windows()[b]
        q.cmd("tile", c, "none")
        assert place(q, c) == (left + 420, top + 120), q.windows()[c]


def test_return_to_a_panned_desktop(s):
    """Also without a restart, returning uses the floating place and the tile's own anchor."""
    dock = s.cmd("output-add", "1280x720", "DOCK")["name"]
    x = s.outputs()[dock]["x"]
    s.cmd("desktop-infinite", dock, 1, "on")
    s.cmd("move", 1, x + 400, 300)
    w = s.spawn_window(1, "foot -W 36x10 -e cat")["id"]
    put(s, w, x + 260, 120)
    s.cmd("tile", w, "right")
    wait_for(lambda: s.windows()[w]["width"] == 640, "the right half")
    look(s, 1, "pan", 850, 90)
    s.cmd("output-remove", dock)
    s.cmd("output-add", "1280x720", dock)
    x = s.outputs()[dock]["x"]
    s.cmd("move", 1, x + 400, 300)
    now = look(s)
    assert place(s, w) == (x + 640 - now["x"], s.cmd("panel")["height"] - now["y"]), s.windows()[w]
    s.cmd("output", dock, "off")
    s.cmd("tile", w, "none")
    s.cmd("output", dock, "on")
    assert place(s, w) == (s.outputs()[dock]["x"] + 260 - now["x"], 120 - now["y"]), s.windows()[w]
    s.cmd("move", 1, s.outputs()[dock]["x"] + 400, 300)
    look(s, 1, "pan", 850, 90)
    s.cmd("output", dock, "off")
    s.cmd("tile", w, "left")
    s.cmd("output", dock, "on")
    x = s.outputs()[dock]["x"]
    assert place(s, w) == (x, s.cmd("panel")["height"]), s.windows()[w]
    s.cmd("tile", w, "none")
    assert place(s, w) == (x + 260 - now["x"] - 850, 120 - now["y"] - 90), s.windows()[w]


def test_reopen_old_waiting_tile(s):
    """A tile saved while its screen was missing used to have no desktop coordinates."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    with open(home.state, "w") as f:
        f.write("c:1|HEADLESS-1|1|260 120 540 380 3 0|scribble\n")
    os.chmod(home.state, 0o600)
    with home.session("back") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] == 800, "the right half")
        q.cmd("tile", w, "none")
        assert place(q, w) == (260, 120), q.windows()[w]


def test_reopen_what_is_shared(s):
    """What somebody has said of their windows is so for them again when these are opened again,
    and they can still change it. So it is if somebody else has them opened again."""
    home = Reopening(s)
    for turn in ("theirs", "an admin's"):
        with home.session("old " + turn[:2]) as q:
            alex, kim = Own(q, "Alex" + turn[:2]), Own(q, "Kim" + turn[:2])
            for name in ("scribble", "notebook", "colours"):
                w = home.launch(q, name, alex.cursor)
                if name == "scribble":
                    q.cmd("person", "everyone", "shared", w, "nothing")
                    q.cmd("person", kim.who, "shared", w, "see+move")
                q.cmd("person", alex.who, "gives", "everyone", "box" if name == "notebook" else "see")
        with home.session("new " + turn[:2]) as q:
            alex, kim = Own(q, "Alex" + turn[:2]), Own(q, "Kim" + turn[:2])
            by = alex.cursor if turn == "theirs" else 1
            home.offer(q, 3, by)
            home.back(q, by)
            a, b, c = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
            assert {w["opened_by"] for w in (a, b, c)} == {alex.who}, (a, b, c)
            assert a["shared"] == {"everyone": "nothing", "people": {str(kim.who): "see+move"}}, a
            assert b["shared"]["everyone"] == "see" and c["shared"]["everyone"] == "box", (b, c)
            assert not [w for w in (a, b, c) if "access" in w], (a, b, c)
            sees = lambda: {w.get("title", "a box") for w in kim.see()["windows"]}
            assert sees() == {"SCRIBBLE_MARKER", "NOTEBOOK_MARKER", "a box"}
            q.cmd("person", "everyone", "shared", a["id"], "default")
            q.cmd("person", kim.who, "shared", a["id"], "default")
            q.cmd("close", b["id"])
            q.cmd("close", c["id"])
            wait_for(lambda: len(q.windows()) == 1, "the others to go")
            assert q.q.cmd("click", kim.cursor, *kim.spot("SCRIBBLE_MARKER"))["ok"]
            q.cmd("close", a["id"])
            wait_for(lambda: not q.windows(), "them to go")
            time.sleep(0.6)
        os.path.exists(home.state) and os.unlink(home.state)


def test_sharing_is_written_together(s):
    """Apply to open windows and Stop sharing each save the full result once.
    Only the windows picked from Apps are remembered."""
    home = Reopening(s)
    with home.session("sharing") as q:
        q.spawn_window(1, "foot -T temporary cat")
        a = home.launch(q, "scribble")
        home.launch(q, "notebook")
        q.spawn_window(1, "foot -T another cat")
        me = person(q, 1)
        q.cmd("person", me, "gives", "everyone", "box")
        with one_replacement(home.state):
            assert q.cmd("person", me, "gives", "now")["windows"] == 4
        assert read(home.state).count("|~box:*") == 2

        for name in ("Robin", "Kim"):
            who = q.cmd("person", "new", text=name)["person"]["id"]
            q.cmd("person", who, "shared", a, "see")
        assert read(home.state).count("|~see:n:") == 2
        q.cmd("sheet", 1, "mine", a)
        row_in_view(q, "stop")
        with one_replacement(home.state):
            click_row(q, "stop")
        assert q.windows()[a]["shared"] == {"everyone": "nothing", "people": {}}
        saved = read(home.state)
        assert "|~nothing:*" in saved and "|~box:*" in saved and "|~see:n:" not in saved, saved


def test_reopen_what_an_admin_shares(s):
    """An admin lets just one person use a window of theirs, on the page or in the window's
    menu: that person has it after a restart too, and nobody else."""
    home = Reopening(s)
    with home.session("old") as q:
        kim, robin = Own(q, "Kim"), Own(q, "Robin")
        a, b = home.launch(q, "scribble"), home.launch(q, "notebook")
        q.cmd("place", a, 60, 60)
        q.cmd("place", b, 700, 450) # (so that neither lies over the other)
        q.cmd("sheet", 1, "mine", a)
        click_row(q, "stop", 1)
        click_row(q, f"let-{kim.who}", 1)
        for can in ("see", "type"):
            click_row(q, f"pick-{can}", 1)
        assert mine_rows(q, 1, "let-")[f"let-{kim.who}"]["said"], mine_rows(q, 1)
        q.cmd("sheet", 1, "close")
        q.cmd("sheet", 1, "window", b)
        pick(q, "who-everyone", "nothing")
        pick(q, f"who-{kim.who}", "see")
        assert sheet_row(q, f"who-{kim.who}")["said"] and sheet_row(q, "who-everyone")["said"]
        assert not sheet_row(q, f"who-{robin.who}")["said"]
        q.cmd("sheet", 1, "close")
        for w, level in ((a, "use"), (b, "see")):
            now = q.windows()[w]
            assert "access" not in now and now["shared"] == {"everyone": "nothing", "people": {str(kim.who): level}}, now
        sees = lambda who: {w["title"] for w in who.see()["windows"]}
        assert sees(kim) == {"SCRIBBLE_MARKER", "NOTEBOOK_MARKER"} and not sees(robin)
    with home.session("new") as q:
        kim, robin = Own(q, "Kim"), Own(q, "Robin")
        home.offer(q, 2)
        home.back(q)
        now = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK")]
        assert sees(kim) == {"SCRIBBLE_MARKER", "NOTEBOOK_MARKER"} and not sees(robin), (now, kim.see(), read(home.state))
        assert q.q.cmd("click", kim.cursor, *kim.spot("SCRIBBLE_MARKER"))["ok"]


def test_an_admin_shares_more_than_there(s):
    """Where all others see boxes only, an admin can still let them use one window of
    their own there; and what they had said of one person stays so when it is for everyone."""
    kim, robin = Own(s, "Kim"), Own(s, "Robin")
    w = s.spawn_window(1, "foot -T paper -e cat")["id"]
    s.cmd("person", "everyone", "desktop", screen_name(s), 1, "box")
    sees = lambda who: [x.get("title", "a box") for x in who.see()["windows"]]
    row = lambda who: sheet_row(s, f"who-{who.who}")
    s.cmd("sheet", 1, "window", w)
    assert sees(kim) == sees(robin) == ["a box"]
    pick(s, f"who-{robin.who}", "nothing")
    assert row(robin)["said"] and not sees(robin)
    pick(s, "who-everyone", "see")
    wait_for(lambda: sees(kim) == ["paper"], "them to see it")
    assert not sees(robin) and row(robin)["said"] and not row(kim)["said"], sheet(s)
    pick(s, f"who-{kim.who}", "use")
    assert s.windows()[w]["access"]["people"][str(kim.who)] == "use", s.windows()[w]
    reset(s, f"who-{kim.who}")
    assert row(kim)["pick"] == "see" and not row(kim)["said"]
    reset(s, "who-everyone")
    reset(s, f"who-{robin.who}")
    now = s.windows()[w]
    assert "access" not in now and "shared" not in now and sees(kim) == ["a box"], now
    # As it is on a desktop that is open, nothing has to be said as an admin.
    s.cmd("person", "everyone", "desktop", screen_name(s), 1, "default")
    pick(s, "who-everyone", "see")
    now = s.windows()[w]
    assert "access" not in now and now["shared"]["everyone"] == "see" and sees(robin) == ["paper"], now
    # An admin says it of what others have opened as before.
    theirs = s.spawn_window(kim.cursor, "foot -T kims -e cat")["id"]
    s.cmd("sheet", 1, "window", theirs)
    pick(s, f"who-{robin.who}", "nothing")
    now = s.windows()[theirs]
    assert now["access"]["people"] == {str(robin.who): "nothing"} and "shared" not in now, now
    s.alive()


def test_reopen_what_is_shared_damaged(s):
    """What they had kept to themselves is not everybody's because it cannot be read any more."""
    home = Reopening(s)
    with home.session("old") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        for name in ("scribble", "notebook", "colours"):
            w = home.launch(q, name, alex.cursor)
            q.cmd("person", "everyone", "shared", w, "nothing" if name == "scribble" else "see")
            if name == "colours":
                q.cmd("person", kim.who, "shared", w, "see+move")
    saved = read(home.state)
    assert "|~nothing:*" in saved and saved.count("|~see:*") == 2 and "|~see+move:n:Kim" in saved, saved
    with open(home.state, "w") as f:
        f.write(saved.replace("|~nothing:*", "|~nothin:*").replace("|~see:*\n", "|~see\n")
            .replace("|~see+move:n:Kim", "|~see+mo:n:Kim"))
    with home.session("new") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        home.offer(q, 3, alex.cursor)
        home.back(q, alex.cursor)
        a, b, c = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
        assert a["shared"] == b["shared"] == {"everyone": "nothing", "people": {}}, (a, b)
        assert c["shared"] == {"everyone": "see", "people": {str(kim.who): "nothing"}}, c
        assert not kim.see()["windows"] and len(alex.see()["windows"]) == 3


def test_reopen_screen_limits(s):
    """Two desktops fall onto one, but their windows keep different limits."""
    home, out = Reopening(s), "HEADLESS-1"
    with home.session("old") as q:
        two = q.new_cursor("two")
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        level(q, two, "admin", "off")
        level(q, two, "desktop", out, 2, "nothing")
        q.cmd("person", alex, "desktop", out, 3, "box")
        level(q, "everyone", "desktop", out, 4, "see")
        for desk, app in enumerate(("scribble", "notebook", "colours"), 2):
            w = home.launch(q, app)
            q.cmd("send", w, "desktop", desk)
        q.cmd("person", alex, "window", w, "nothing")
    rename_saved_screen(home, out, "ABSENT")
    with open(home.env["QOO_SETTINGS"], "a") as f:
        f.write("desktops.HEADLESS-1=Front|Back\n")
    with home.session("new") as q:
        assert desktops_of(q, "names") == ["Front", "Back"]
        seat = str(person(q, q.new_cursor("two")))
        alex = str(person(q, "Alex"))
        home.offer(q, 3)
        home.back(q)
        a, b, c = [titled(q, name + "_MARKER") for name in ("SCRIBBLE", "NOTEBOOK", "COLOURS")]
        assert [w["desktop"] for w in (a, b, c)] == [2, 1, 1], q.windows()
        assert a["access"]["people"][seat] == "nothing", a
        assert b["access"]["people"][alex] == "box", b
        assert c["access"]["everyone"] == "see" and c["access"]["people"][alex] == "nothing", c
        seen, = Own(q, "Alex").see()["windows"]
        assert seen.get("box"), seen


def test_reopen_limits_of_long_names(s):
    """The longest name there can be, with the longest word for what they may do: all of it is kept."""
    home, name = Reopening(s), "Alexandra Constantina of the long names"
    assert len(name) == 39
    with home.session("old") as q:
        two = q.new_cursor("two")
        level(q, two, "admin", "off")
        long = q.cmd("person", "new", text=name)["person"]
        assert long["name"] == name
        w = home.launch(q, "scribble")
        q.cmd("person", long["id"], "window", w, "see+move+close")
    assert f"see+move+close:n:{name}" in read(home.state), read(home.state)
    with home.session("new") as q:
        long = str(person(q, name))
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["access"]["people"][long] == "see+move+close"


def test_reopen_screen_overrides(s):
    """An open destination cannot grant what the person's own rules kept closed."""
    home, out = Reopening(s), "HEADLESS-1"
    with home.session("old") as q:
        for name in ("Robin", "Alex", "Kim"):
            q.cmd("person", "new", text=name)
        q.cmd("person", person(q, "Robin"), "level", "nothing")
        q.cmd("person", person(q, "Kim"), "desktop", out, 2, "see")
        q.cmd("send", home.launch(q, "scribble"), "desktop", 2)
    rename_saved_screen(home, out, "OLD")
    with open(home.env["QOO_SETTINGS"], "a") as f:
        f.write("desktops.HEADLESS-1=Front\n"
                "desktop_access.HEADLESS-1=n:Robin=use,n:Kim=box\n"
                "kept=n:Alex=HEADLESS-1:1\n")
    with home.session("new") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["desktop"] == 1, w
        assert w["access"]["people"] == {str(person(q, n)): "nothing" for n in ("Robin", "Alex")}, w
        for name in ("Robin", "Alex"):
            assert not Own(q, name).see()["windows"]
        assert Own(q, "Kim").see()["windows"][0].get("box")


def test_reopen_screen_usual(s):
    """A manual launch and its siblings must not turn a person's usual level into a limit."""
    home = Reopening(s)
    with home.session("old") as q:
        q.cmd("set", "people.level", "use")
        robin = q.cmd("person", "new", text="Robin")["person"]
        assert robin["level"] == "use"
        home.launch(q, "notebook")
        home.launch(q, "scribble")
    rename_saved_screen(home, "HEADLESS-1", "OLD")
    with open(home.env["QOO_SETTINGS"], "a") as f:
        f.write("desktops.HEADLESS-1=Front|Back\n")
    with home.session("new") as q:
        home.offer(q, 2)
        manual = home.launch(q, "notebook")
        assert "access" not in q.windows()[manual], q.windows()
        app = delayed_scribble(home, q, 1, app_id="scribble")
        app.new("first")
        app.new("sibling")
        assert all("access" not in w for w in q.windows().values()), q.windows()
        home.offer(q, 0)


def test_reopen_screen_old_access(s):
    """An unreadable rule holds the offer back. Older seat numbers still work."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "notebook")
    rename_saved_screen(home, "HEADLESS-1", "OLD")
    for name, rule in (("bad", "desktop_access.OLD=broken"),
                       ("unknown", "desktop_access.OLD=n:Whoever=all"),
                       ("legacy", "desktop_closed.OLD=2")):
        with open(home.env["QOO_SETTINGS"], "w") as f:
            f.write("desktops.HEADLESS-1=Front|Back\n" + rule + "\n")
        with home.session(name) as q:
            if name == "bad":
                home.offer(q, 0)
                continue
            home.offer(q, 1)
            if name == "unknown":
                continue  # The rule concerns nobody here. Keep the offer for the next run.
            home.back(q)
            w = titled(q, "NOTEBOOK_MARKER")
            seat = str(person(q, q.new_cursor("two")))
            assert w["access"]["people"][seat] == "nothing", w


def test_reopen_screen_names(s):
    """Exact names win in either discovery order. Ambiguous replacements start fresh."""
    home = Reopening(s)
    settings = home.env["QOO_SETTINGS"]
    with open(settings, "w") as f:
        f.write("desktops.HEADLESS-2=Two\ndesktops.HEADLESS-1=One\n")
    with home.session("both", WLR_HEADLESS_OUTPUTS="2") as q:
        assert desktops_of(q, "names") == ["One"]
        assert desktops_of(q, "names", "HEADLESS-2") == ["Two"]
    with home.session("one") as q:
        assert desktops_of(q, "names") == ["One"]
    rename_saved_screen(home, "HEADLESS-1", "OLD")
    with home.session("neither") as q:
        assert desktops_of(q, "names") == [""] * 4
    with open(settings, "w") as f:
        f.write("desktops.OLD=Work\n")
    with home.session("two-new", WLR_HEADLESS_OUTPUTS="2") as q:
        assert all(desktops_of(q, "names", name) == [""] * 4 for name in q.outputs())


def test_reopen_apps(s):
    """Only launcher entries survive. Ask for them as they are today, where they were."""
    home = Reopening(s)
    home.entry("scribble", "FIRST", app_id="another-id")
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("tile", w, "left")
        q.cmd("send", w, "desktop", 2)
        other = home.launch(q, "notebook")
        put(q, other, 185, 125)
        q.cmd("pin", other, "top", "on")
        q.spawn_window(1, "foot -a outsider -T SPAWN_MARKER sleep 60")
        q.cmd("launcher", 1, "open")
        q.type(1, "foot -a command -T RUN_MARKER sleep 60")
        q.cmd("key", 1, "Return")
        titled(q, "RUN_MARKER")
        share, agent = lend(q, "helper")
        cid = share["cursor"]
        assert agent.cmd("launcher", cid, "open")["ok"]
        assert agent.cmd("type", cid, text="colours")["ok"]
        assert agent.cmd("key", cid, "Return")["ok"]
        titled(q, "COLOURS_MARKER")
    raw = read(home.state)
    assert os.stat(home.state).st_mode & 0o777 == 0o600
    assert sorted(line.split("|")[-1] for line in raw.splitlines()) == ["notebook", "scribble"], raw
    assert all(x not in raw for x in ("MARKER", "another-id", "sleep", "foot", "outsider", "command", "colours")), raw

    # An interrupted write may have left a partial temporary file.
    with open(home.state + ".new", "w") as f:
        f.write(raw[:20])
    home.entry("scribble", "TODAY")
    with home.session("second", QOO_HEADLESS_SIZE="1400x850") as q:
        assert not q.windows() and not q.notifications() and not sheet(q)
        home.offer(q, 2)
        home.back(q)
        w = titled(q, "TODAY")["id"]
        other = titled(q, "NOTEBOOK_MARKER")["id"]
        # A hidden terminal draws its new size when the desktop comes into view.
        assert q.cursors()[1]["desktop"] == 1 and q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 2)
        wait_for(lambda: q.windows()[w]["width"] == 700, "half of the new screen")
        windows = q.windows()
        assert set(windows) == {w, other}, windows
        assert (windows[w]["desktop"], windows[w]["tile"]) == (2, "left"), windows
        b = windows[other]
        assert (b["x"], b["y"], b["on_top"]) == (185, 125, True), b
        home.offer(q, 0)


def test_reopen_on_an_infinite_desktop(s):
    """The desktop holds the window still, even when the person goes elsewhere."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 1270, 210)
        look(q, 1, "zoom", 0.64)
        before = look(q, 1, "pan", 315, 125)
        was = place(q, w)
        assert was != (1270, 210)
    with home.session("same") as q:
        assert infinite(q) == before
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == was and infinite(q) == before
    with home.session("moved") as q:
        def start(command):
            with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={command}\n")
            home.offer(q, 1)
            home.back(q)

        app = Told(q, 1, start=start)
        look(q, 1, "zoom", 1)
        now = look(q, 1, "pan", -2000, 0)
        w = app.new("later")
        app.do("activate", "later", app.token())
        assert place(q, w) == (1270 - now["x"], 210 - now["y"]), q.windows()[w]
        assert infinite(q) == now and not q.windows()[w]["in_view"]
        assert q.cursors()[1]["focus"] != w


def test_reopen_on_an_infinite_desktop_of_ones_own(s):
    """Their screen can move independently of the windows and of the main view."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex", "1600x900")
        w = home.launch(q, "notebook", alex.cursor)
        put(q, w, 1110, 290)
        look(q, 1, "pan", 320, -90)
        theirs = look(q, alex.cursor, "pan", 420, -70)
    with home.session("again") as q:
        alex = Own(q, "Alex", "390x750")
        assert view_of(q, alex) == theirs
        here = look(q, alex.cursor, "pan", -1800, 0)
        main = look(q, 1, "pan", -190, 230)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")["id"]
        assert place(q, w) == (1110 - main["x"], 290 - main["y"])
        assert view_of(q, alex) == here and infinite(q) == main


def test_reopen_everything_on_an_infinite_desktop(s):
    """An admin brings back another person's window. Each keeps their own view."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex")
        w = home.launch(q, "notebook", alex.cursor)
        put(q, w, 1110, 290)
        robin = Own(q, "Robin")
        w = home.launch(q, "scribble", robin.cursor)
        put(q, w, 150, 130)
        look(q, 1, "pan", 320, -90)
        look(q, alex.cursor, "zoom", 0.64)
        theirs = look(q, alex.cursor, "pan", 420, -70)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "admin", "on")
        alex = Own(q, "Alex")
        assert view_of(q, alex) == theirs
        main = look(q, 1, "pan", -190, 230)
        look(q, robin.cursor, "zoom", 1.25)
        here = look(q, robin.cursor, "pan", -2300, 110)
        home.offer(q, 2, robin.cursor)
        robin.cmd("key", "Return")
        assert home.card(q, robin.cursor)[0] == {"Desktop 1": [("scribble", "You"), ("notebook", "Alex")]}
        click_row(q, "window-1", robin.cursor)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        settled(q)
        assert place(q, w) == (150 - main["x"], 130 - main["y"])
        assert view_of(q, robin) == here and view_of(q, alex) == theirs and infinite(q) == main
        assert home.card(q, robin.cursor)[0] == {"Desktop 1": [("scribble", "Opened"), ("notebook", "Alex")]}
        pick(q, "answer", "Open everything (1)", robin.cursor)
        w = titled(q, "NOTEBOOK_MARKER")["id"]
        assert not sheet(q, robin.cursor)
        assert q.windows()[w]["opened_by"] == alex.who
        assert place(q, w) == (1110 - main["x"], 290 - main["y"])
        assert view_of(q, robin) == here and view_of(q, alex) == theirs and infinite(q) == main


def test_reopen_infinite_tile(s):
    """Keep both the tile and the window's place when pulled free."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 300, 200)
        q.cmd("tile", w, "right")
        wait_for(lambda: q.windows()[w]["width"] == 800, "the right half")
        look(q, 1, "pan", 200, 0)
    with home.session("again") as q:
        now = look(q, 1, "pan", -100, 0)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] == 800, "the tile to come back")
        assert place(q, w) == (800 - now["x"], q.cmd("panel")["height"])
        q.cmd("tile", w, "none")
        assert place(q, w) == (300 - now["x"], 200)


def test_reopen_infinite_tile_picture(s):
    """A tile far from the other window looks just like one floating in the same place."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        height = 900 - q.cmd("panel")["height"]

    def card(name, box):
        with open(home.state, "w") as f:
            f.write("c:1|HEADLESS-1|1|120 120 540 380 0 8|notebook\n")
            f.write(f"c:1|HEADLESS-1|1|{box}|scribble\n")
        os.chmod(home.state, 0o600)
        with home.session(name) as q:
            home.offer(q, 2)
            q.cmd("key", 1, "Return")
            assert home.card(q)
            menu = sheet(q)
            x, y = menu["x"], menu["y"]
            return shot_image(q.cmd("shot", "screen", screen_name(q))).crop(
                (x, y, x + menu["width"], y + menu["height"])).tobytes()

    # The right half of a screenful starting at (4000, 2000).
    tile = card("tile", "150 130 510 360 3 8|4000 2000")
    assert tile == card("same", f"4800 2000 800 {height} 0 8")
    assert tile != card("near", "150 130 510 360 3 8|0 0")


def test_reopen_infinite_fullscreen(s):
    """A window put on its own desktop still belongs where it came from."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 245, 170)
        q.cmd("fullscreen", w, "on")
        assert q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 1)
        moved = look(q, 1, "pan", 270, 80)
        assert moved["x"] == 270
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (245 - moved["x"], 170 - moved["y"])


def test_reopen_infinite_near(s):
    """A phone already looking at one window stays on that window."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        alex = Own(q, "Alex", "390x750")
        home.launch(q, "notebook", alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex", "390x750")
        w = q.spawn_window(alex.cursor, "foot -T nearby sleep 60")["id"]
        alex.cmd("view", "near", w)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        titled(q, "NOTEBOOK_MARKER")
        settled(q)
        assert q.cmd("view", alex.cursor)["near"] == w


def test_reopen_desktop_inserted(s):
    """An inserted desktop takes the number, but not the apps, of the one after it."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-name", screen_name(q), 2, "Work")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        home.offer(q, 1)
        q.cmd("key", 1, "Return")
        assert "Work" in home.card(q)[0]
        q.cmd("desktop-add", screen_name(q), 1, "Break")
        assert desktop_names(q)[:3] == ["", "Break", "Work"]
        q.cmd("desktop-name", screen_name(q), 3, "Sketches")
        q.cmd("key", 1, "Return")
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 3


def test_reopen_desktop_removed(s):
    """A removed desktop takes its pending windows to the same neighbour as live ones."""
    home = Reopening(s)
    with home.session("first") as q:
        for i, name in enumerate(("scribble", "colours"), 2):
            w = home.launch(q, name)
            q.cmd("send", w, "desktop", i)
    with home.session("again") as q:
        q.cmd("desktop-remove", screen_name(q), 2)
        home.offer(q, 2)
        home.back(q)
        assert titled(q, "SCRIBBLE_MARKER")["desktop"] == 1
        assert titled(q, "COLOURS_MARKER")["desktop"] == 2


def test_reopen_now_infinite(s):
    """An ordinary window stays at its place when its desktop becomes infinite."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 150, 175)
    with home.session("again") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        main = look(q, 1, "pan", 320, 90)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (150 - main["x"], 175 - main["y"]), (main, place(q, w))
        assert infinite(q) == main


def test_reopen_now_ordinary(s):
    """The saved window fits a smaller screen when its desktop loses its infinite space."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 1270, 210)
        look(q, 1, "pan", 420, 130)
    with home.session("again", QOO_HEADLESS_SIZE="800x600") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "off")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        wait_for(lambda: q.windows()[w]["width"] <= 800, "resized")
        a = q.windows()[w]
        assert 0 <= a["x"] <= 800 - a["width"] and 34 <= a["y"] <= 600 - a["height"], a


def test_reopen_ordinary_after_pan(s):
    """A window already in view stays there when the desktop becomes ordinary."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "on")
        w = home.launch(q, "scribble")
        put(q, w, 510, 260)
        look(q, 1, "pan", 300, 80)
    with home.session("again") as q:
        q.cmd("desktop-infinite", screen_name(q), 1, "off")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (210, 180), place(q, w)


def test_reopen_remove_beside_fullscreen(s):
    """A full-screen desktop takes neither live windows nor offers from its neighbour."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        w = home.launch(q, "colours")
        q.cmd("fullscreen", w, "on")
        assert q.windows()[w]["desktop"] == 2
        q.cmd("desktop", 1, 3)
        live = home.launch(q, "notebook")
        q.cmd("desktop-remove", screen_name(q), 3)
        home.offer(q, 1)
        home.back(q)
        back = titled(q, "SCRIBBLE_MARKER")
        assert back["desktop"] == q.windows()[live]["desktop"] == 1


def test_reopen_unanswered_after_insert(s):
    """Inserting a desktop while an offer waits keeps the app on its original desktop."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        q.cmd("desktop-name", out, 2, text="Notes")
        q.cmd("desktop-infinite", out, 2, "on")
        q.cmd("desktop", 1, 2)
        w = home.launch(q, "scribble")
        assert q.windows()[w]["desktop"] == 2
        expected = look(q, 1, "pan", 265, -105)
        was = place(q, w)
    with home.session("insert") as q:
        q.cmd("desktop-add", out, 1, text="Other")
        assert infinite(q, 3) == expected
    with home.session("again") as q:
        assert desktop_names(q)[2] == "Notes" and infinite(q, 3) == expected
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert q.windows()[w]["desktop"] == 3 and place(q, w) == was, (q.windows()[w], read(home.state))


def test_reopen_infinite_old_file(s):
    """Flag 4 used the position on screen, with the pan already taken off."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 300, 0)
    with open(home.state, "w") as f:
        f.write("c:1|HEADLESS-1|1|-150 180 540 380 0 4|scribble\n")
    os.chmod(home.state, 0o600)
    with home.session("again") as q:
        assert infinite(q)["x"] == 300
        look(q, 1, "pan", 100, 50)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert place(q, w) == (-250, 130)


def reopen_before_activation(s, wrapper):
    """Some apps ask for focus only once their window has appeared."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("direct") as q:
        def reopen(command):
            with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={wrapper}{command}\n")
            home.offer(q, 1)
            home.back(q)

        app = Told(q, 1, start=reopen)
        w = app.new("later")
        assert q.windows()[w]["desktop"] == 2 and q.cursors()[1]["desktop"] == 1
        app.do("activate", "later", app.token())
        assert q.windows()[w]["desktop"] == 2 and q.cursors()[1]["desktop"] == 1


def test_reopen_late_activation(s):
    reopen_before_activation(s, "")


def test_reopen_wrapped_app(s):
    """Like qoo-app, a wrapper can start the app outside the launcher's process tree."""
    reopen_before_activation(s, "setsid -f ")


def test_reopen_tags(s):
    """One launch, in reverse order. A reused number can restore a position
    for a different document, once, even when none of the titles match."""
    home = Reopening(s)
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        first = app.new("Draft", "tag=one")
        second = app.new("Notes", "tag=two")
        q.cmd("send", first, "desktop", 2)
        q.cmd("place", second, 240, 170)
        q.cmd("send", second, "desktop", 3)
    assert len(read(home.state).splitlines()) == 1
    assert "Draft" not in read(home.state + ".places")
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1)
        other = app.new("Letter", "tag=two")
        first = app.new("Invoice", "tag=one")
        duplicate = app.new("Another", "tag=two")
        unknown = app.new("Untitled", "tag=three")
        windows = q.windows()
        assert windows[other]["desktop"] == 3 and place(q, other) == (240, 170), windows
        assert windows[first]["desktop"] == 2
        assert windows[duplicate]["desktop"] == windows[unknown]["desktop"] == 1
        home.offer(q, 0)


def test_reopen_tags_first_closed(s):
    """The first window of a launch may close while others stay open."""
    home = Reopening(s)
    with home.session("first", QOO_REOPEN_GONE_MS="0") as q:
        app = delayed_scribble(home, q, 1, count=0)
        first = app.new("First", "tag=one")
        q.cmd("send", app.new("Second", "tag=two"), "desktop", 2)
        app.do("hide", "First")
        wait_for(lambda: first not in q.windows(), "the first window to go")
        q.cmd("send", app.new("Last", "tag=three"), "desktop", 3)
    assert len(read(home.state).splitlines()) == 1 and "\tone\n" not in read(home.state + ".places")
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1)
        last = app.new("Last", "tag=three")
        second = app.new("Second", "tag=two")
        assert q.windows()[last]["desktop"] == 3 and q.windows()[second]["desktop"] == 2


def test_reopen_tags_own(s):
    """A matching string in another program cannot take the place, even
    from the same person's cursor or with the same app id."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor, count=0, app_id="scribble")
        app.new("Front", "tag=one")
        q.cmd("send", app.new("Back", "tag=two"), "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor, app_id="scribble")
        app.new("Front", "tag=one")
        sam = Own(q, "Sam")
        for viewer in (sam, alex):
            impostor = Told(q, viewer.cursor, "scribble")
            window = impostor.new("Other" + str(viewer.who), "tag=two")
            w = q.windows()[window]
            assert w["desktop"] == 1 and w["opened_by"] == viewer.who, w
        window = app.new("Back", "tag=two")
        w = q.windows()[window]
        assert w["desktop"] == 2 and w["opened_by"] == alex.who, w


def test_reopen_tags_home(s):
    """Two windows at Home keep their own corners. Forgetting their
    opener removes their tags immediately, before anyone rejoins."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        app = delayed_scribble(home, q, alex.cursor, count=0)
        q.cmd("place", app.new("Left", "tag=west"), 120, 140)
        q.cmd("place", app.new("Right", "tag=east"), 650, 320)
    assert not read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        alex = Own(q, "Alex", home=True)
        app = delayed_scribble(home, q, alex.cursor)
        right = app.new("Right", "tag=east")
        left = app.new("Left", "tag=west")
        assert place(q, left) == (120, 140) and place(q, right) == (650, 320), q.windows()
        for w in q.windows().values():
            assert w["home"] == w["opened_by"] == alex.who and w["output"] is None, w
    with home.session("forget") as q:
        assert "\twest\n" in read(path) and "\teast\n" in read(path)
        q.cmd("person", person(q, "Alex"), "forget")
        assert "\twest\n" not in read(path) and "\teast\n" not in read(path)
        home.offer(q, 0, Own(q, "Alex", home=True).cursor)


def test_reopen_tags_visibility(s):
    """A desktop that became more open while the app was starting
    cannot be chosen by a tag."""
    home = Reopening(s)
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("Front", "tag=one")
        q.cmd("send", app.new("Back", "tag=two"), "desktop", 2)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        app = delayed_scribble(home, q, 1)
        level(q, robin.cursor, "desktop", screen_name(q), 1, "nothing")
        app.new("Front", "tag=one")
        second = app.new("Back", "tag=two")
        assert q.windows()[second]["desktop"] == 1, q.windows()
        robin.cmd("desktop", 2)
        assert not robin.see()["windows"]


def test_reopen_tags_sharing(s):
    """What an admin kept back of the first window is so for all of its launch, and a
    companion undoes none of it, even if its number comes back first."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor, count=0)
        front = app.new("Front", "tag=one")
        back = app.new("Back", "tag=two")
        q.cmd("send", back, "desktop", 2)
        q.cmd("person", kim.who, "shared", back, "use")
        q.cmd("person", kim.who, "window", front, "nothing")
        assert "|nothing:n:Kim" in read(home.state)
        assert "\ttwo\n" in read(home.state + ".places")
    with home.session("again") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor)
        back = app.new("New", "tag=two")
        app.new("Another", "tag=one")
        assert q.windows()[back]["desktop"] == 2
        for w in q.windows().values():
            assert w["access"]["people"] == {str(kim.who): "nothing"}, w
        kim.cmd("desktop", 2)
        assert not kim.see()["windows"]
        q.cmd("set", "reopen", "off")
        assert not os.path.exists(home.state + ".places")


def test_reopen_tags_shared_one(s):
    """What was shared was one window. Those beside it stay as private as they were,
    whichever comes first, and also one that nobody knows."""
    home = Reopening(s)
    for turn, order in (("first", ("Note", "Letter")), ("again", ("Note", "Letter")), ("last", ("Letter", "Note"))):
        with home.session(turn) as q:
            alex, kim = Own(q, "Alex"), Own(q, "Kim")
            q.cmd("person", alex.who, "gives", "everyone", "nothing")
            app = delayed_scribble(home, q, alex.cursor, count=int(turn != "first"))
            windows = {title: app.new(title, "tag=" + title) for title in order}
            if turn == "first":
                q.cmd("person", kim.who, "shared", windows["Note"], "use")
            seen = lambda: [w["title"] for w in kim.see()["windows"]]
            assert seen() == ["Note"], (turn, seen(), read(home.state))
            app.new("Unknown", "tag=other")
            assert seen() == ["Note"], (turn, seen(), read(home.state))
            app.do("hide", "Unknown")


def test_reopen_tags_kept_back(s):
    """What was kept from somebody of a second window still is after a restart, and from
    the first moment. What was given of it is not: the number may be another document's."""
    home = Reopening(s)
    for turn, order in (("first", "abcde"), ("again", "edcba"), ("last", "caebd")):
        with home.session(turn) as q:
            alex, kim, sam = Own(q, "Alex"), Own(q, "Kim"), Own(q, "Sam")
            app = delayed_scribble(home, q, alex.cursor, count=int(turn != "first"))
            at = {which: app.new(which, "tag=" + which) for which in order}
            if turn == "first":
                q.cmd("person", "everyone", "shared", at["b"], "nothing")  # only Alex
                q.cmd("person", kim.who, "shared", at["c"], "nothing")
                q.cmd("person", sam.who, "window", at["d"], "see")
                q.cmd("person", kim.who, "shared", at["e"], "all")
            sees = lambda who: {w["title"] for w in who.see()["windows"]}
            assert sees(alex) == set("abcde"), (turn, sees(alex))
            assert sees(kim) == set("ade"), (turn, sees(kim), read(home.state + ".places"))
            assert sees(sam) == set("acde"), (turn, sees(sam), read(home.state + ".places"))
            now = {w["title"]: w for w in q.windows().values()}
            assert now["d"]["access"]["people"] == {str(sam.who): "see"}, (turn, now["d"])
            assert all("access" not in now[w] for w in "abce"), (turn, now)
            given = now["e"].get("shared", {"people": {}})["people"].get(str(kim.who), "")
            assert (given == "all") == (turn == "first"), (turn, now["e"])


def test_reopen_tags_kept_back_unread(s):
    """If it cannot be made out what was kept back, it is only for whoever opened it."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor, count=0)
        app.new("a", "tag=a")
        q.cmd("person", kim.who, "shared", app.new("b", "tag=b"), "see")
    assert "|~see:n:Kim\tb\n" in read(path), read(path)
    data = read(path).replace("~see:n:Kim", "~sew:n:Kim")
    with open(path, "w") as f:
        f.write(data)
    with home.session("again") as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        app = delayed_scribble(home, q, alex.cursor)
        app.new("b", "tag=b")
        app.new("a", "tag=a")
        assert [w["title"] for w in kim.see()["windows"]] == ["a"], q.windows()


def test_reopen_tags_into_home(s):
    """An own screen may put a companion back in its opener's private Home."""
    home = Reopening(s)
    for turn in ("first", "again"):
        with home.session(turn) as q:
            alex = Own(q, "Alex", home=True)
            alex.cmd("desktop", 1)
            app = delayed_scribble(home, q, alex.cursor, count=int(turn == "again"))
            app.new("Public", "tag=one")
            back = app.new("Private", "tag=two")
            if turn == "first":
                q.cmd("send", back, "screen", f"home:{alex.who}")
            assert q.windows()[back]["home"] == alex.who, q.windows()


def test_reopen_tags_protocol(s):
    """Only the first pre-map call can supply a hint, within 128 printable bytes."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("First", "tag=one", "tag=ignored")
        app.new("Longest", "tag=" + "a" * 128)
        app.new("Longer", "tag=" + "b" * 129, "tag=replaced")
        app.new("Unicode", "tag=café")
        app.new("Empty", "tag=", "tag=also-ignored")
        app.new("Late")
        app.do("tag", "Late", "late")
        app.new("Dialog", "First", "tag=child")
    assert os.stat(path).st_mode & 0o777 == 0o600
    version, *lines = read(path).splitlines()
    assert version == "v1" and sorted(row.rsplit("\t", 1)[-1] for row in lines) == ["a" * 128, "one"], lines


def test_reopen_tags_record(s):
    """An entire offer for somebody else is still just printable tag text."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("First", "tag=one")
        q.cmd("send", app.new("Second", "tag=two"), "desktop", 3)
    record = "c:2|HEADLESS-1|2|30 90 310 220 0 0|notebook|~use:c:1"
    data = read(path).replace("\tone\n", f"\t{record}\n")
    with open(path, "w") as f:
        f.write(data)
    with home.session("waiting") as q:
        home.offer(q, 1)
    assert read(path) == data and record not in read(home.state)
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1)
        second = app.new("Second", "tag=two")
        w = q.windows()[second]
        assert w["desktop"] == 3 and "shared" not in w, w


def test_reopen_tags_damaged(s):
    """Missing, newer and partly valid companions leave the old offer usable."""
    home = Reopening(s)
    path = home.state + ".places"
    with home.session("first") as q:
        app = delayed_scribble(home, q, 1, count=0)
        q.cmd("send", app.new("First", "tag=one"), "desktop", 2)
        q.cmd("send", app.new("Second", "tag=two"), "desktop", 3)
    good, places = read(home.state), read(path)
    assert "\ttwo\n" in places
    for case, contents in (("partial", places + "broken\n"), ("newer", "v2" + places[2:]), ("old", None)):
        with open(home.state, "w") as f:
            f.write(good)
        if contents is None:
            if os.path.exists(path):
                os.unlink(path)
        else:
            with open(path, "w") as f:
                f.write(contents)
            os.chmod(path, 0o600)
        with home.session(case) as q:
            app = delayed_scribble(home, q, 1)
            second = app.new("Second", "tag=two")
            assert q.windows()[second]["desktop"] == 2, (case, q.windows())
            home.offer(q, 0)


def test_reopen_tags_limit(s):
    """Even the last unanswered primary takes precedence over a second window."""
    home = Reopening(s)
    with open(home.state, "w") as f:
        for i in range(63):
            f.write(f"c:1|HEADLESS-1|1|20 80 300 200 0 0|waiting-{i}\n")
    os.chmod(home.state, 0o600)
    with home.session("full") as q:
        app = delayed_scribble(home, q, 1, count=0)
        app.new("First", "tag=one")
        app.new("Second", "tag=two")
    lines = read(home.state).splitlines()
    assert len(lines) == 64 and {line.split("|")[4] for line in lines} == (
        {"scribble"} | {f"waiting-{i}" for i in range(63)}), lines
    assert len(read(home.state + ".places").splitlines()[1:]) <= 1


def test_reopen_interrupted_launch(s):
    """A restart before the app shows anything leaves its place for another try."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    before = read(home.state)
    with home.session("waiting") as q:
        delayed_scribble(home, q, 1)
        assert not q.windows()
        home.offer(q, 0)  # the request is already in progress
    assert read(home.state) == before
    home.entry("scribble", "BACK")
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "BACK")["desktop"] == 2


def test_reopen_after_timeout(s):
    """A missed launch can be tried again from Apps. A late window gets no place."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    before = read(home.state)
    with home.session("waiting") as q:
        app = delayed_scribble(home, q, 1, app_id="scribble")
        home.offer(q, 0)
        time.sleep(30.1)  # lifetime of the launch and its token
        assert read(home.state) == before
        q.cmd("move", 1, 500, 300)
        assert not sheet(q)
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        w = app.new("late")
        assert q.windows()[w]["desktop"] == 1
        home.entry("scribble", "RETRY")
        home.offer(q, 1)
        home.back(q)
        assert titled(q, "RETRY")["desktop"] == 2
        home.offer(q, 0)


def test_reopen_closed_to_starter(s):
    """An app that opens elsewhere counts once, where it actually opened."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "nothing")
        wid = app.new("elsewhere")
        assert q.windows()[wid]["desktop"] == 1
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "default")
        home.offer(q, 0, alex.cursor)
    lines = read(home.state).splitlines()
    assert len(lines) == 1 and lines[0].split("|")[2] == "1", lines


def test_reopen_admin_leaves(s):
    """An admin reopening another person's app may leave before it shows up."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        sam = Own(q, "Sam")
        q.cmd("person", sam.who, "admin", "on")
        app = delayed_scribble(home, q, sam.cursor)
        q.cmd("audience", sam.id, "end")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] == alex.who and w["desktop"] == 2, w
        assert not w["focused_by"] and "open_to" not in w, w
        home.offer(q, 0)


def test_reopen_after_leaving(s):
    """The person who asked a slow app to start leaves before it opens a window."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
        q.cmd("person", "everyone", "window", w, "nothing")
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        wid = app.new("afterwards")
        assert q.windows()[wid]["access"]["everyone"] == "nothing"
        w = q.windows()[wid]
        assert not w["focused_by"] and q.cursors()[1]["desktop"] == 1
        assert (w["opened_by"], w["desktop"]) == (alex.who, 2), w
        home.offer(q, 0)
    with home.session("third") as q:
        home.offer(q, 1, Own(q, "Alex").cursor)


def test_reopen_two_answers(s):
    """Both open the card. The same app is opened by hand, then both answer together."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        alex = Own(q, "Alex")
        home.launch(q, "notebook", alex.cursor)
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        home.offer(q, 3)
        q.cmd("key", 1, "Return")
        assert home.card(q)
        home.launch(q, "notebook", alex.cursor)
        assert ("notebook", "Opened") in home.card(q)[0]["Desktop 1"], sheet(q)
        home.offer(q, 1, alex.cursor)
        alex.cmd("key", "Return")
        assert home.card(q, alex.cursor)
        q.q.sock.sendall(f"key {alex.cursor} Return\nkey 1 Return\n".encode())
        assert all(json.loads(q.q.file.readline())["ok"] for _ in range(2))
        wait_for(lambda: len(q.windows()) >= 3, "both answers")
        settled(q)
        assert not sheet(q) and not sheet(q, alex.cursor)
        windows = [(w["app_id"], w["opened_by"] == alex.who, w["desktop"]) for w in q.windows().values()]
        assert sorted(windows) == [("notebook", True, 1), ("scribble", False, 1), ("scribble", True, 2)], windows
        home.offer(q, 0)


def test_reopen_two_owners(s):
    """Two people bring back the same app on different desktops. If one leaves
    with both launches pending, the late window still belongs to that person."""
    home = Reopening(s)
    with home.session("first") as q:
        for name, desk in (("Alex", 2), ("Robin", 3)):
            visitor = Own(q, name)
            window = home.launch(q, "scribble", visitor.cursor)
            q.cmd("send", window, "desktop", desk)
    with home.session("together") as q:
        robin, alex = Own(q, "Robin"), Own(q, "Alex")
        for visitor in (robin, alex):
            home.offer(q, 1, visitor.cursor)
            visitor.cmd("key", "Return")
            assert home.card(q, visitor.cursor)
        q.q.sock.sendall(f"key {robin.cursor} Return\nkey {alex.cursor} Return\n".encode())
        assert all(json.loads(q.q.file.readline())["ok"] for _ in range(2))
        wait_for(lambda: len(q.windows()) >= 2, "both windows")
        settled(q)
        windows = list(q.windows().values())
        assert len(windows) == 2 and {(w["opened_by"], w["desktop"]) for w in windows} == {
            (robin.who, 3), (alex.who, 2)}, windows
        assert not sheet(q, robin.cursor) and not sheet(q, alex.cursor)
        home.offer(q, 0)
    with home.session("leaving") as q:
        alex, robin = Own(q, "Alex"), Own(q, "Robin")
        first = delayed_scribble(home, q, alex.cursor)
        second = delayed_scribble(home, q, robin.cursor)
        q.cmd("audience", alex.id, "end")
        home.offer(q, 0)
        there = second.new("Robin's")
        late = first.new("Alex's")
        windows = q.windows()
        assert (windows[there]["opened_by"], windows[there]["desktop"]) == (robin.who, 3), windows
        assert (windows[late]["opened_by"], windows[late]["desktop"]) == (alex.who, 2), windows
        assert not windows[late]["focused_by"] and alex.cursor not in q.cursors()
        home.offer(q, 0)
    with home.session("last") as q:
        home.offer(q, 2)
        for name in ("Alex", "Robin"):
            home.offer(q, 1, Own(q, name).cursor)


def test_reopen_window_limit(s):
    """Only one of two alike windows was hidden. Its limit can still be undone in Qooers."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        first = home.launch(q, "scribble")
        second = home.launch(q, "scribble")
        q.cmd("send", second, "desktop", 2)
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        q.cmd("person", alex, "level", "box")
        q.cmd("person", alex, "window", second, "use")
        assert read(home.state) and "Robin" not in read(home.state)
        q.cmd("person", robin, "window", first, "nothing")
    saved = read(home.state)
    assert saved.count("|nothing:n:Robin") == 1 and "Alex" not in saved, saved
    with home.session("again", crash=True) as q:
        robin = Own(q, "Robin")
        home.offer(q, 2)
        home.back(q)
        wait_for(lambda: {w["desktop"] for w in q.windows().values()} == {1, 2}, "both places")
        windows = {w["desktop"]: w for w in q.windows().values()}
        assert windows[1]["access"]["people"] == {str(robin.who): "nothing"}, windows
        assert "access" not in windows[2] and not robin.see()["windows"], windows
        row = f"win-{windows[1]['id']}"
        rows = qooers(q, robin.who)
        assert rows[row]["label"] == "Nothing" and f"win-{windows[2]['id']}" not in rows, rows
        click_row(q, row)
        click_row(q, "pick-undo")
        wait_for(lambda: any(w.get("title") == "SCRIBBLE_MARKER" for w in robin.see()["windows"]),
                 "Robin to see it again")
        assert all("access" not in w for w in q.windows().values()), q.windows()
    assert read(home.state) and "Robin" not in read(home.state), read(home.state)
    with home.session("last") as q:
        home.offer(q, 2)
        home.back(q)
        wait_for(lambda: len(q.windows()) == 2, "both windows")
        assert all("access" not in w for w in q.windows().values()), q.windows()


def test_reopen_window_limit_locked(s):
    """A limit set while locked survives a crash alongside an unanswered offer."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        other = home.launch(q, "scribble")
        q.cmd("send", other, "desktop", 2)
        q.cmd("person", "new", text="Robin")
    with home.session("locked", crash=True, QOO_LOCK_PASSWORD="open sesame") as q:
        home.offer(q, 2)
        w = home.launch(q, "scribble")
        home.offer(q, 1)
        robin = person(q, "Robin")
        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        q.cmd("person", robin, "window", w, "nothing")
    with home.session("again") as q:
        home.offer(q, 2)
        home.back(q)
        wait_for(lambda: {w["desktop"] for w in q.windows().values()} == {1, 2}, "both places")
        windows = {w["desktop"]: w for w in q.windows().values()}
        assert windows[1]["access"]["people"] == {str(person(q, "Robin")): "nothing"}, windows
        assert "access" not in windows[2], windows


def test_reopen_window_limit_save_failed(s):
    """If the next save fails, an older, less restricted offer cannot come back."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        w = home.launch(q, "scribble")
        q.cmd("person", "everyone", "window", w, "see")
        assert "|see:*" in read(home.state)
        with open(home.state + ".new", "x"):
            q.cmd("person", "everyone", "window", w, "nothing")
            assert not os.path.exists(home.state)
    with home.session("again") as q:
        home.offer(q, 0)


def test_reopen_window_limit_account(s):
    """An account keeps its limit with a different login. Names cannot cross accounts."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "signed", "ts:8", "robin@example.com", "Robin")["person"]["id"]
        q.cmd("person", robin, "enter", "on")
        q.cmd("person", robin, "level", "all")
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        q.cmd("person", robin, "window", w, "box")
        q.cmd("person", alex, "window", w, "nothing")
    saved = read(home.state)
    assert "|box:a:ts:8" in saved and "Robin" not in saved and "|nothing:n:Alex" in saved, saved
    with home.session("again") as q:
        robin = q.cmd("person", "signed", "ts:8", "new@example.com", "Robin")["person"]["id"]
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["access"]["people"] == {str(robin): "box", str(person(q, "Alex")): "nothing"}, w
    with home.session("others") as q:
        for account, name in (("ts:9", "Robin"), ("ts:10", "Alex")):
            q.cmd("person", person(q, name), "forget")
            other = q.cmd("person", "signed", account, name.lower() + "@example.com", name)["person"]
            assert other["name"] == name, other
            q.cmd("person", other["id"], "enter", "on")
            q.cmd("person", other["id"], "level", "all")
        home.offer(q, 1)
        home.back(q)
        assert "access" not in titled(q, "SCRIBBLE_MARKER"), q.windows()


def test_reopen_window_limit_damaged(s):
    """Bad limits and grants do not cost a good window or its other limits."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        alex = q.cmd("person", "new", text="Alex")["person"]["id"]
        q.cmd("person", alex, "level", "use")
        q.cmd("person", "everyone", "window", w, "see")
        q.cmd("person", robin, "window", w, "nothing")
    saved = read(home.state)
    assert "|see:*" in saved and "|nothing:n:Robin" in saved, saved
    with open(home.state, "w") as f:
        f.write(saved.replace("|see:*", "|bad:n:Alex|all:n:Alex|use:n:Alex|see:*"))
    with home.session("again") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["access"]["everyone"] == "see", w
        assert w["access"]["people"][str(person(q, "Robin"))] == "nothing", w
        alex = Own(q, "Alex")
        seen, = alex.see()["windows"]
        assert seen["title"] == "SCRIBBLE_MARKER" and "use" not in seen, seen
        q.cmd("person", alex.who, "level", "nothing")
        assert not alex.see()["windows"]


def test_reopen_window_limit_changed(s):
    """A limit saved last time cannot give them more than they have now."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        q.cmd("person", robin, "window", w, "see")
    assert "|see:n:Robin" in read(home.state), read(home.state)
    with home.session("again") as q:
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "nothing")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert not robin.see()["windows"], w
        assert robin.now()["home"] == robin.who, "with nothing shared left, they are at home"
        q.cmd("person", robin.who, "level", "all")
        robin.cmd("desktop", 1)
        seen, = robin.see()["windows"]
        assert seen["title"] == "SCRIBBLE_MARKER" and "use" not in seen, seen
        q.cmd("person", robin.who, "level", "nothing")
        assert not robin.see()["windows"], w
    with home.session("third") as q:
        robin = Own(q, "Robin", home=True)
        q.cmd("person", robin.who, "level", "all")
        robin.cmd("desktop", 1)
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")
        assert w["access"]["people"][str(robin.who)] == "see", w


def test_reopen_window_limit_overlap(s):
    """The same limit for everyone and for one person still applies to that person."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("set", "people.level", "see")
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "all")
        w = home.launch(q, "scribble")
        q.cmd("person", "everyone", "window", w, "see")
        q.cmd("person", robin.who, "window", w, "see")
        assert refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")
    with home.session("again") as q:
        robin = Own(q, "Robin")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")


def test_reopen_window_limit_mixed(s):
    """One person's limit from last time does not keep a lower one for everybody off them."""
    home = Reopening(s)
    tried = lambda q, robin: q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER"))
    with home.session("first") as q:
        q.cmd("set", "people.level", "see")
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "all")
        w = home.launch(q, "scribble")
        q.cmd("person", robin.who, "window", w, "use")
    for name in ("second", "third"):
        with home.session(name) as q:
            robin = Own(q, "Robin")
            home.offer(q, 1)
            home.back(q)
            w = titled(q, "SCRIBBLE_MARKER")
            if name == "second":
                assert tried(q, robin)["ok"], w
                q.cmd("person", "everyone", "window", w["id"], "see")
            assert refused(tried(q, robin), "denied"), (name, w)
            if name == "third":  # (and the one of their own is still there under it)
                q.cmd("person", "everyone", "window", w["id"], "all")
                assert q.windows()[w["id"]]["access"]["people"][str(robin.who)] == "use", q.windows()


def test_reopen_window_limit_exception(s):
    """More than everybody has, and less than they have elsewhere, is still no more than that."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("set", "people.level", "see")
        robin = Own(q, "Robin")
        q.cmd("person", robin.who, "level", "all")
        w = home.launch(q, "scribble")
        q.cmd("person", "everyone", "window", w, "see")
        q.cmd("person", robin.who, "window", w, "use")
    with home.session("again") as q:
        robin = Own(q, "Robin")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")
        assert w["access"]["people"] == {str(robin.who): "use"} and w["access"]["everyone"] == "default", w
        assert not refused(q.q.cmd("click", robin.cursor, *robin.spot("SCRIBBLE_MARKER")), "denied")
        shut = robin.spot("SCRIBBLE_MARKER", -18, 14)
        assert refused(q.q.cmd("click", robin.cursor, *shut), "denied"), "it can be closed by who may only use it"


def test_reopen_window_limit_first_frame(s):
    """A viewer is already watching when the first window and its sibling appear."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        robin = q.cmd("person", "new", text="Robin")["person"]["id"]
        q.cmd("person", robin, "window", w, "nothing")
    with home.session("again") as q:
        robin = Own(q, "Robin")
        app = delayed_scribble(home, q, 1, app_id="scribble")
        viewer = watched(q, robin)

        def hidden():
            assert not robin.see()["windows"]
            assert not any(i["kind"] == "window" for i in robin.cmd("panel")["items"])

        def no_blue(pixels):
            assert b"\x99\x66\x33" not in pixels, "the program's blue surface reached Robin"

        try:
            no_blue(viewer.seen)
            for name in ("secret", "sibling"):
                with open(app.fifo, "w") as f:
                    f.write(f"new {name}\n")

                def appeared():
                    hidden()
                    return next((w for w in q.windows().values() if w["title"] == name), None)
                w = wait_for(appeared, name)
                viewer.follow(check=no_blue)
                hidden()
                assert w["access"]["people"] == {str(robin.who): "nothing"}, w
            q.cmd("person", robin.who, "window", w["id"], "default")
            wait_for(lambda: robin.see()["windows"], "the sibling to be visible")
            viewer.follow()
            assert b"\x99\x66\x33" in viewer.seen
        finally:
            viewer.close()


def test_reopen_extra_window(s):
    """Picking just one of two windows should leave the other place available."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        app = delayed_scribble(home, q, 1, 2, "scribble")
        w = app.new("first")
        assert q.windows()[w]["desktop"] == 1
        assert home.card(q)
        app.new("also")
        assert home.card(q), "the extra window from the first launch took the second offer"
        home.offer(q, 1)


def test_reopen_token_over_guess(s):
    """An app already running opens a window just before the requested one arrives."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        put(q, w, 220, 170)
        q.cmd("send", w, "desktop", 2)
        q.cmd("person", "everyone", "window", w, "box")
    with home.session("again") as q:
        running = Told(q, 1, "scribble")
        running.new("existing")
        requested = delayed_scribble(home, q, 1)
        guess = running.new("other")
        assert q.windows()[guess]["desktop"] == 2
        assert q.windows()[guess]["access"]["everyone"] == "box"
        actual = requested.new("actual", "-", requested.token())
        assert q.windows()[actual]["desktop"] == 2, q.windows()[actual]
        assert place(q, actual) == (220, 170)
        assert q.windows()[guess]["desktop"] == 2
        for window in (guess, actual):
            assert q.windows()[window]["access"]["everyone"] == "box"
    assert read(home.state).count("|scribble|box:*\n") == 1, read(home.state)


def test_reopen_after_forgetting(s):
    """A new person with the same name cannot inherit a launch."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "forget")
        other = Own(q, "Alex")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert other.who != alex.who
        assert w["opened_by"] not in (alex.who, other.who) and w["desktop"] == 1, w
        home.offer(q, 0, other.cursor)
    assert not read(home.state), read(home.state)


def test_reopen_shown_out(s):
    """The window of somebody shown out gets no special placement or owner."""
    home = Reopening(s)
    with home.session("first") as q:
        who = q.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
        q.cmd("person", who, "enter", "on")
        q.cmd("person", who, "level", "all")
        screen = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=1200x760"))
        w = home.launch(q, "scribble", screen["cursor"])
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        who = q.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
        screen = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=1200x760"))
        app = delayed_scribble(home, q, screen["cursor"])
        q.cmd("person", who, "enter", "off")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] != who and w["desktop"] == 1, w
    assert not read(home.state), read(home.state)


def test_reopen_desktop_closed(s):
    """The person must still be allowed on the desktop when the app arrives."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "scribble", alex.cursor)
        q.cmd("send", w, "desktop", 2)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("person", alex.who, "desktop", screen_name(q), 2, "nothing")
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] != alex.who and w["desktop"] == 1, w


def test_reopen_no_focus_after_leaving(s):
    """Even on the visible desktop, a departed person's launch takes nobody's focus."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        home.launch(q, "scribble", alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex")
        focus = q.spawn_window(1, "foot -T staying sleep 60")["id"]
        app = delayed_scribble(home, q, alex.cursor)
        q.cmd("audience", alex.id, "end")
        q.cmd("focus", 1, focus)
        wid = app.new("afterwards")
        w = q.windows()[wid]
        assert w["opened_by"] == alex.who and not w["focused_by"], w
        assert q.cursors()[1]["focus"] == focus


def test_reopen_by_hand(s):
    """One row for all, and each window counts. Opening one oneself takes it off the list."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        home.launch(q, "scribble")
        w = home.launch(q, "notebook")
        q.cmd("person", "everyone", "window", w, "see")
    with home.session("second") as q:
        for left, name in ((3, "scribble"), (2, "notebook"), (1, "scribble")):
            home.offer(q, left)
            w = home.launch(q, name)
            if name == "notebook":
                assert q.windows()[w]["access"]["everyone"] == "see"
        home.offer(q, 0)
        assert len(q.windows()) == 3


def test_reopen_two_of_one_and_terminals(s):
    """Two windows of an app were two, each in its place; and terminals are most of what
    some people have open. (From Apps, or with the shortcut. Not one that ran a command.)"""
    home = Reopening(s)
    places = lambda q: sorted((w["app_id"], w["desktop"], w["x"], w["y"]) for w in q.windows().values())
    with home.session("first") as q:
        at = iter(((1, 150, 120), (2, 320, 180), (1, 420, 140), (3, 90, 210)))

        def put_next(w):
            desktop, x, y = next(at)
            put(q, w, x, y)
            q.cmd("send", w, "desktop", desktop)
        put_next(home.launch(q, "scribble"))
        put_next(home.launch(q, "scribble"))
        put_next(home.launch(q, "Terminal"))
        before = set(q.windows())
        q.cmd("key", 1, "alt+Return")
        put_next(wait_for(lambda: set(q.windows()) - before, "a terminal").pop())
        was = places(q)
        q.spawn_window(1, "foot sleep 60")
    assert len(read(home.state).splitlines()) == 4, read(home.state)
    with home.session("second") as q:
        home.offer(q, 4)
        home.back(q)
        wait_for(lambda: len(q.windows()) == 4, "all four")
        wait_for(lambda: places(q) == was, f"each in its place: {was}")
        assert q.cursors()[1]["desktop"] == 1


def test_reopen_windows_of_one_program(s):
    """Many apps are one program however often they are started, and it does not say which
    start a window came of. Two people have three windows of it, and get them back.
    (Started plainly when it runs, it only comes forward. That start may be the later one.)"""
    home = Reopening(s)
    own = os.path.join(s.dir, "one.sock")
    program = os.path.join(s.dir, "scribble")
    with open(program, "w") as f:
        f.write(f"""#!/bin/sh
[ "$1" = new ] || {{ sleep 0.4; [ ! -S {own} ] || exit 0; }}
(flock 9; [ -S {own} ] || {{ foot --server={own} 9>&- & until [ -S {own} ]; do sleep 0.05; done; }}) 9>{own}.lock
unset XDG_ACTIVATION_TOKEN DESKTOP_STARTUP_ID
exec footclient -s {own} -a scribble sleep 60
""")
    os.chmod(program, 0o755)
    with open(os.path.join(home.apps, "scribble.desktop"), "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName=scribble\nExec={program}\n"
                f"Actions=new-window;\n\n[Desktop Action new-window]\nName=New Window\nExec={program} new\n")

    def places(q, alex):
        return sorted((w["opened_by"] == alex.who, w["desktop"], w["x"], w["y"]) for w in q.windows().values())

    with home.session("first") as q:
        alex = Own(q, "Alex A")
        for cursor, desktop, x, y in ((1, 1, 150, 120), (alex.cursor, 2, 320, 180), (1, 3, 420, 140)):
            w = home.launch(q, "scribble", cursor)
            put(q, w, x, y)
            q.cmd("send", w, "desktop", desktop)
        windows = q.windows().values()
        assert len({w["pid"] for w in windows}) == 1, windows
        assert sorted(w["opened_by"] == alex.who for w in windows) == [False, False, True], windows
        was = places(q, alex)
    assert len(read(home.state).splitlines()) == 3, read(home.state)
    if os.path.exists(own):
        os.unlink(own)
    with home.session("second") as q:
        alex = Own(q, "Alex A")
        home.offer(q, 3)
        home.back(q, mine=True)
        wait_for(lambda: len(q.windows()) == 2, "two of them")
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        wait_for(lambda: len(q.windows()) == 3, "all three")
        time.sleep(0.5)
        assert places(q, alex) == was, (was, places(q, alex))


def test_reopen_after_a_crash(s):
    """Write only changes, a few seconds apart. A crash leaves an offer one can decline."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        w = home.launch(q, "scribble")
        first = wait_for(lambda: read(home.state), "a periodic save")
        stamp = os.stat(home.state).st_mtime_ns
        time.sleep(4.5)
        assert os.stat(home.state).st_mtime_ns == stamp
        put(q, w, 150, 130)
        put(q, w, 250, 150)
        assert read(home.state) == first
        wait_for(lambda: read(home.state) != first, "the new place to be saved")
    with home.session("second") as q:
        assert not q.windows()
        menu = home.offer(q, 1)
        q.cmd("click", 1, menu["x"] + menu["width"] - 28, menu["first_row_y"] + menu["row_height"] // 2)
        assert not q.windows()
        home.offer(q, 0)
    assert not os.path.exists(home.state)
    with home.session("third") as q:
        home.offer(q, 0)


def test_reopen_when_the_apps_go_first(s):
    """When a machine is turned off, the apps may be gone before qoo hears of it. Those are
    offered. One that was closed, with qoo going on for a while, is not."""
    home = Reopening(s)
    with home.session("first") as q:
        w = home.launch(q, "scribble")
        q.cmd("send", w, "desktop", 2)
        wait_for(lambda: "scribble" in read(home.state), "it to be saved")
        os.kill(q.windows()[w]["pid"], signal.SIGKILL)
        wait_for(lambda: not q.windows(), "it to go")
        time.sleep(4.5)  # (as long as it takes until it is looked at again)
        assert "scribble" in read(home.state)
    with home.session("second", QOO_REOPEN_GONE_MS="300") as q:
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "SCRIBBLE_MARKER")["id"]
        assert q.windows()[w]["desktop"] == 2
        q.cmd("close", w)
        wait_for(lambda: not q.windows(), "it to be closed")
        wait_for(lambda: not os.path.exists(home.state), "it to be forgotten")
    with home.session("third") as q:
        home.offer(q, 0)


def test_reopen_named_account(s):
    """Offers follow the named account across a restart. Removing the account
    takes its unanswered offer away, even when the name is used again."""
    home = Reopening(s)

    def arrive(q, who):
        return shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=900x680"))["cursor"]

    with home.session("first") as q:
        q.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
        work = q.cmd("person", "named", "Studio")["person"]
        home.launch(q, "scribble")
        home.launch(q, "notebook", arrive(q, work["id"]))
    key = "a:" + work["account"] + "|"
    assert key in read(home.state) and "Studio" not in read(home.state)
    with home.session("return", asks=True) as q:
        who = person(q, "Studio")
        cursor = arrive(q, who)
        q.cmd("move", cursor, 300, 300)
        wait_for(lambda: home.card(q, cursor), "the named account's question")
        assert sheet(q, cursor)["title"] == "Welcome back, Studio"
        assert home.card(q, cursor) == ({"Desktop 1": [("notebook", "You")]}, ["Not now", "Open it"])
        time.sleep(0.6)
        pick(q, "answer", "Open it", cursor)
        assert titled(q, "NOTEBOOK_MARKER")["opened_by"] == who
        home.offer(q, 0, cursor)
        home.offer(q, 1)
    with home.session("remove") as q:
        home.offer(q, 2)
        q.cmd("launcher", 1, "close")
        q.cmd("person", person(q, "Studio"), "forget")
        other = q.cmd("person", "named", "Studio")["person"]
        assert other["account"] != work["account"]
        home.offer(q, 0, arrive(q, other["id"]))
        home.offer(q, 1)
        home.back(q)
        titled(q, "SCRIBBLE_MARKER")
        assert len(q.windows()) == 1, q.windows()
    assert key not in read(home.state), read(home.state)


def test_reopen_number_as_account_name(s):
    """An account whose name is a number is still distinct from a seat."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
        who = q.cmd("person", "named", "314")["person"]["id"]
        cursor = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=900x680"))["cursor"]
        home.launch(q, "scribble")
        home.launch(q, "notebook", cursor)
    with home.session("return", asks=True) as q:
        q.cmd("move", 1, 500, 400)
        assert ("notebook", "314") in home.card(q)[0]["Desktop 1"], home.card(q)
        q.cmd("key", 1, "Escape")
        who = person(q, "314")
        cursor = shared_start(q, q.cmd("audience", "new", f"person={who}", "screen=900x680"))["cursor"]
        q.cmd("move", cursor, 300, 300)
        wait_for(lambda: home.card(q, cursor), "the numbered account's question")
        assert sheet(q, cursor)["title"] == "Welcome back, 314", sheet(q, cursor)


def test_reopen_after_somebody_is_removed(s):
    """Who is taken away from the main screen takes along what they had open: the next
    one with that number is somebody else."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        home.launch(q, "notebook", q.new_cursor())
    good = read(home.state)
    assert "\nc:2|" in "\n" + good, good
    with home.session("second") as q:
        second = q.new_cursor()
        q.cmd("person", person(q, second), "admin", "off")
        home.offer(q, 1, second)
        home.offer(q, 2)
        q.cmd("launcher", 1, "close")
        q.cmd("cursor-remove", second)
        third = q.new_cursor()
        assert third == second, q.cursors()
        q.cmd("person", person(q, third), "admin", "off")
        home.offer(q, 0, third)
        home.offer(q, 1)
    assert read(home.state) == "".join(row for row in good.splitlines(True) if row.startswith("c:1|"))


def test_reopen_somebody_forgotten(s):
    """A line about somebody nobody here knows says nothing of what others had open."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    good = read(home.state)
    with open(home.state, "w") as f:
        f.write(good + good.replace("c:1|", "n:Unknown|") + good.replace("c:1|", "a:ts:99|"))
    with home.session("second") as q:
        home.offer(q, 1)
        assert "Ignoring an invalid file" not in read(q.log.name)
    assert read(home.state) == good


def test_reopen_people(s):
    """A person can come back with another cursor and another screen. Admins can have everybody's."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
        alex = Own(q, "Alex A")
        alex.cmd("desktop", 2)
        w = home.launch(q, "notebook", alex.cursor)
        home.launch(q, "scribble", alex.cursor)
        assert q.windows()[w]["opened_by"] == alex.who and q.windows()[w]["desktop"] == 2
        q.cmd("audience", alex.id, "end")
        assert w in q.windows()
    with home.session("second") as q:
        robin = Own(q, "Robin")
        home.offer(q, 0, robin.cursor)
        share, agent = lend(q, "helper")
        cid = share["cursor"]
        offered = agent.cmd("launcher", cid, "open")["launcher"]["results"]
        assert not any(row.startswith("Reopen apps (") for row in offered), offered
        assert agent.cmd("launcher", cid, "close")["ok"]
        guest = Guest(q)
        assert guest.cursor and q.cmd("launcher", guest.cursor, "open")["launcher"] is None
        q.cmd("person", robin.who, "admin", "on")
        home.offer(q, 3, robin.cursor)
        home.offer(q, 3)
        home.back(q, mine=True)
        titled(q, "SCRIBBLE_MARKER")
        home.offer(q, 2)
        alex = Own(q, "Alex A", "640x480")
        alex.cmd("desktop", 1)
        level(q, alex.cursor, "desktop", screen_name(q), 2, "nothing")
        home.offer(q, 0, alex.cursor)
        level(q, alex.cursor, "desktop", screen_name(q), 2, "default")
        home.offer(q, 2, alex.cursor)
        home.back(q, alex.cursor)
        wait_for(lambda: len(q.windows()) == 3, "the same app for each person and another for Alex")
        theirs = [w for w in q.windows().values() if w["opened_by"] == alex.who]
        assert sorted((w["title"], w["desktop"]) for w in theirs) == [
            ("NOTEBOOK_MARKER", 2), ("SCRIBBLE_MARKER", 2)], theirs


def test_reopen_asks(s):
    """Whoever comes back after a restart is asked once, and sees what was open, where and
    whose. An admin can have everything back, and what somebody else had is still theirs."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-name", screen_name(q), 1, "Main")
        q.cmd("desktop-infinite", screen_name(q), 2, "on")
        home.launch(q, "scribble")
        w = home.launch(q, "notebook")
        q.cmd("send", w, "desktop", 2)
        alex = Own(q, "Alex")
        alex.cmd("desktop", 2)
        home.launch(q, "colours", alex.cursor)

    def press(q, name, cursor=1):
        time.sleep(0.6)
        pick(q, "answer", name, cursor)

    kept = read(home.state)
    with home.session("own", asks=True) as q:
        assert not sheet(q)
        q.cmd("move", 1, 500, 400)
        assert sheet(q)["title"] == "Welcome back", sheet(q)
        assert home.card(q) == ({"Main": [("scribble", "You")], "Desktop 2": [
            ("notebook", "You"), ("colours", "Alex")]}, ["Not now", "Only mine (2)", "Open everything (3)"])
        # Enter that was on its way is not an answer; nor is a press (see below).
        q.cmd("key", 1, "Return")
        assert home.card(q) and not q.windows()
        q.cmd("key", 1, "Down")
        now = sheet(q)
        assert now["rows"][now["selected"]]["id"] == "window-1"
        q.cmd("key", 1, "space")
        assert home.card(q) and not q.windows()
        press(q, "Only mine (2)")
        wait_for(lambda: len(q.windows()) == 2, "their own two")
        settled(q)
        assert sorted((w["title"], w["desktop"]) for w in q.windows().values()) == [
            ("NOTEBOOK_MARKER", 2), ("SCRIBBLE_MARKER", 1)]
        q.cmd("move", 1, 600, 500)
        assert not sheet(q)
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        # Alex is no admin, and is asked about the one that is theirs. They come by a phone,
        # where the first thing is a tap: it goes there and presses, all at once.
        alex = Own(q, "Alex", "390x750")
        phone = watched(q, alex)
        assert not sheet(q, alex.cursor)
        phone.pointer(60, 640, 1)
        phone.pointer(60, 640, 0)
        wait_for(lambda: home.card(q, alex.cursor), "the question")
        time.sleep(0.6)
        assert sheet(q, alex.cursor)["title"] == "Welcome back, Alex"
        assert home.card(q, alex.cursor) == ({"Desktop 2": [("colours", "You")]}, ["Not now", "Open it"])
        later = sheet_row(q, "answer", alex.cursor)["cells"][0]
        for pressed in (1, 0):
            phone.pointer(later["x"] + 20, later["y"] + later["height"] // 2, pressed)
        wait_for(lambda: not sheet(q, alex.cursor), "an answer by a tap")
        phone.close()
        alex.cmd("move", 320, 300)
        assert not sheet(q, alex.cursor)
        home.offer(q, 1, alex.cursor)
    assert read(home.state) == kept
    with home.session("everything", asks=True) as q:
        q.cmd("move", 1, 20, 700)
        q.cmd("button", 1, "left")
        assert home.card(q), sheet(q)
        robin = Own(q, "Robin")
        robin.cmd("move", 300, 300)
        assert not sheet(q, robin.cursor)  # (they had nothing open)
        alex = Own(q, "Alex")
        alex.cmd("move", 300, 300)
        assert home.card(q, alex.cursor)
        # One of them alone. The card stays, with everything where it was.
        time.sleep(0.6)
        before = sheet(q)
        click_row(q, "window-2")
        w = titled(q, "NOTEBOOK_MARKER")
        settled(q)
        assert w["desktop"] == 2 and len(q.windows()) == 1, q.windows()
        assert home.card(q) == ({"Main": [("scribble", "You")], "Desktop 2": [
            ("notebook", "Opened"), ("colours", "Alex")]}, ["Not now", "Only mine (1)", "Open everything (2)"])
        assert [row["y"] for row in sheet(q)["rows"]] == [row["y"] for row in before["rows"]]
        press(q, "Open everything (2)")
        wait_for(lambda: len(q.windows()) == 3, "everything")
        settled(q)
        assert not sheet(q, alex.cursor)  # (there is nothing left to ask)
        theirs = next(w for w in q.windows().values() if w["title"] == "COLOURS_MARKER")
        assert theirs["opened_by"] == alex.who and theirs["desktop"] == 2, theirs
        home.offer(q, 0)
    assert read(home.state) == kept
    # Many of them, on a phone that is held sideways: the buttons are there all the same.
    with open(home.state, "w") as f:
        f.write("".join(f"c:1|HEADLESS-1|{desk}|{40 * n} 60 500 380 0 0|scribble\n" for desk in (1, 2, 3)
                        for n in range(6)) + kept)
    with home.session("many", asks=True) as q:
        robin = Own(q, "Robin", "700x330")
        q.cmd("person", robin.who, "admin", "on")
        robin.cmd("move", 5, 300)
        menu, last = sheet(q, robin.cursor), sheet_row(q, "window-21", robin.cursor)
        foot = sheet_row(q, "answer", robin.cursor)
        assert foot["visible"] and not last["visible"] and foot["y"] + foot["height"] <= 330, menu
        assert [cell["name"] for cell in foot["cells"]] == ["Not now", "Open all (21)"], foot
        time.sleep(0.6)
        for _ in range(21):
            robin.cmd("key", "Down")
        last = sheet_row(q, "window-21", robin.cursor)
        assert last["visible"] and last["y"] + last["height"] <= foot["y"], (last, foot)
        assert sheet_row(q, "answer", robin.cursor)["y"] == foot["y"]
        pick(q, "answer", "Not now", robin.cursor)
        assert not sheet(q, robin.cursor) and not q.windows()
    with open(home.state, "w") as f:
        f.write(kept)
    with home.session("told", asks=True) as q:
        # Somebody at the main screen may not see everything: it is not said there what others had.
        q.cmd("cursor-new")
        q.cmd("person", person(q, 2), "admin", "off")
        q.cmd("move", 1, 500, 400)
        assert home.card(q)[0] == {"Main": [("scribble", "You")], "Desktop 2": [("notebook", "You")]}
        assert any(row["label"] == "And 1 that others had open" for row in sheet(q)["rows"]), sheet(q)
    with home.session("passed", asks=True) as q:
        # An admin may pass over everything, but not for the others.
        q.cmd("move", 1, 500, 400)
        q.cmd("key", 1, "Escape")
        home.offer(q, 3)
        q.cmd("key", 1, "Delete")
        home.offer(q, 0)
        home.offer(q, 1, Own(q, "Alex").cursor)
        q.cmd("sheet", 1, "settings", "general")
        assert sheet_row(q, "reopen")["pick"] == "Ask", sheet_row(q, "reopen")
        pick(q, "reopen", "In Apps")
        assert q.cmd("settings")["settings"]["reopen"] == "apps"
    with home.session("apps", asks=True) as q:
        alex = Own(q, "Alex")
        alex.cmd("move", 300, 300)
        assert not sheet(q, alex.cursor)
        home.offer(q, 1, alex.cursor)


def test_reopen_card_follows(s):
    """The desktops change while somebody looks at what was open: the card says where
    everything is by now, and its rows stay in the order that they were in."""
    home = Reopening(s)
    with home.session("first") as q:
        out = screen_name(q)
        for desktop, name in ((1, "Main"), (2, "Work"), (3, "Play")):
            q.cmd("desktop-name", out, desktop, name)
        for app, desktop in (("scribble", 1), ("notebook", 2), ("colours", 2), ("scribble", 3)):
            w = home.launch(q, app)
            q.cmd("send", w, "desktop", desktop)
    with home.session("again", asks=True) as q:
        q.cmd("move", 1, 500, 400)
        desks = lambda: home.card(q)[0]
        ids = lambda: [row["id"] for row in sheet(q)["rows"] if row["id"].startswith("window-")]
        assert desks() == {"Main": [("scribble", "You")], "Work": [("colours", "You"), ("notebook", "You")],
                           "Play": [("scribble", "You")]}
        order = ids()
        q.cmd("desktop-name", out, 2, "Sketches")
        assert list(desks()) == ["Main", "Sketches", "Play"], desks()
        # What has been opened goes with what else was there.
        time.sleep(0.6)
        click_row(q, "window-2")
        assert titled(q, "COLOURS_MARKER")["desktop"] == 2
        settled(q)
        q.cmd("desktop-name", out, 2, "Work")
        assert desks()["Work"] == [("colours", "Opened"), ("notebook", "You")], desks()
        # A desktop of which everything has been opened keeps the name it had, and is not
        # taken for the one that has its number now.
        click_row(q, "window-1")
        titled(q, "SCRIBBLE_MARKER")
        settled(q)
        q.cmd("desktop-remove", out, 1)
        assert desks() == {"Main": [("scribble", "Opened")], "Work": [("colours", "Opened"), ("notebook", "You")],
                           "Play": [("scribble", "You")]}, desks()
        assert ids() == order
        q.cmd("key", 1, "Escape")
        assert not sheet(q)


def test_reopen_signed_in(s):
    """The offer survives another person's session and follows the account when the login changes."""
    home = Reopening(s)

    def sign_in(q, login):
        who = q.cmd("person", "signed", "owner", "ts:7", login, "Sam")["person"]
        return shared_start(q, q.cmd("audience", "new", f"person={who['id']}", "screen=390x750"))["cursor"]

    with home.session("first") as q:
        cursor = sign_in(q, "sam@example.com")
        home.launch(q, "scribble", cursor)
    saved = read(home.state)
    assert "a:ts:7|" in saved and "example.com" not in saved and "Sam" not in saved, saved
    with home.session("another") as q:
        home.offer(q, 1)
        home.launch(q, "colours", Own(q, "Robin").cursor)
    with home.session("again") as q:
        cursor = sign_in(q, "new@example.com")
        home.offer(q, 2, cursor)
        q.cmd("key", cursor, "Delete")
        home.offer(q, 0, cursor)
        assert not q.windows()
        robin = Own(q, "Robin")
        home.offer(q, 1, robin.cursor)
        home.back(q, robin.cursor)
        titled(q, "COLOURS_MARKER")


def test_reopen_setting_and_lock(s):
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    with home.session("second", QOO_LOCK_PASSWORD="open sesame") as q:
        home.offer(q, 1)
        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        assert not sheet(q) and not q.cmd("launcher", 1, "open")["launcher"]
        q.cmd("key", 1, "Return")
        assert not q.windows() and not q.notifications()
        q.type(1, "open sesame\n")
        assert not q.cmd("locked")["locked"]
        home.offer(q, 1)
        q.cmd("key", 1, "Escape")
        q.cmd("sheet", 1, "settings", "general")
        row = sheet_row(q, "reopen")
        assert row["label"] == "Reopen apps" and row["pick"] == "Ask", row
        pick(q, "reopen", "Off")
        assert sheet_row(q, "reopen")["pick"] == "Off"
        q.cmd("sheet", 1, "close")
        home.offer(q, 0)
        home.launch(q, "notebook")
    assert not os.path.exists(home.state)
    with home.session("off") as q:
        assert q.cmd("settings")["settings"]["reopen"] == "off"
        home.offer(q, 0)
        q.cmd("set", "reopen", "on")
        home.launch(q, "colours")
    with home.session("on") as q:
        home.offer(q, 1)


def test_reopen_damaged(s):
    """Reject the whole file, even when the first line on its own would do."""
    home = Reopening(s)
    with home.session("first") as q:
        home.launch(q, "scribble")
    good = read(home.state)
    assert good.endswith("\n")
    for name, data, mode in (("truncated", good[:-1], 0o600),
                             ("extra", good + "bad\n", 0o600),
                             ("foreign", good.replace("c:1|", "z:1|"), 0o600),
                             ("invalid", good.replace("scribble", "../scribble"), 0o600),
                             ("large", good + "x" * 1000000, 0o600),
                             ("permissions", good, 0o644)):
        with open(home.state, "w") as f:
            f.write(data)
        os.chmod(home.state, mode)
        with home.session(name) as q:
            home.offer(q, 0)
            assert not q.windows() and not q.notifications()
            lines = [line for line in read(q.log.name).splitlines() if "reopen.c:" in line and "ERROR" in line]
            assert len(lines) == 1, lines


def test_picking_a_running_app_opens_another_window(s):
    """Picked from a launcher, an app that is already running opens a window
    for whoever picked it, where they are. Left to itself it might add a tab
    to a window someone else has, on a desktop the picker cannot see."""
    def pick(cursor, name):
        before = set(s.windows())
        s.cmd("launcher", cursor, "open")
        s.type(cursor, name)
        assert s.cmd("launcher", cursor)["launcher"]["results"][0].lower().startswith(name)
        s.cmd("key", cursor, "Return")
        new = wait_for(lambda: set(s.windows()) - before, f"a window from picking {name}")
        time.sleep(0.5)
        return new.pop()

    # An app of this test's own: it says how in its desktop file.
    apps = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(apps)
    with open(os.path.join(apps, "scribble.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Scribble\n"
                "Exec=foot -a scribble -T first sleep 60 %U\nActions=about;new-window;\n\n"
                "[Desktop Action about]\nName=About\nExec=foot -a scribble -T about sleep 60\n\n"
                "[Desktop Action new-window]\nName=New Window\n"
                "Exec=foot -a scribble -T another sleep 60\n")
    s.cmd("move", 1, 400, 300)
    one = pick(1, "scribble")
    two = pick(1, "scribble")
    assert [s.windows()[w]["title"] for w in (one, two)] == ["first", "another"], s.windows()

    # Mousepad says nothing, and by itself would add a tab; qoo knows how to ask.
    mine = pick(1, "mousepad")
    share = s.cmd("share", "new", "helper")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]
    before = set(s.windows())
    assert agent.cmd("launcher", cid, "open")["ok"]
    assert agent.cmd("type", cid, text="mousepad")["ok"]
    assert agent.cmd("key", cid, "Return")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "the program's window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert s.cursors()[1]["focus"] == mine and desktops_of(s, "current") == 1

    # And I, on my desktop, picking the app the program now has open too.
    again = pick(1, "mousepad")
    windows = s.windows()
    assert (windows[again]["desktop"], windows[again]["focused_by"]) == (1, [1]), windows[again]
    assert windows[its]["focused_by"] == [cid]

    # (That one is in my editor: it is open to the program because it started
    # it, which can be taken back. Nothing else of mine is.)
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    assert windows[its]["open_to"] == [cid] and usable() == {its}
    s.cmd("window-open", its, cid, "off")
    assert usable() == set()
    s.alive()


test_picking_a_running_app_opens_another_window.dbus = True


def test_picking_an_app_an_agent_has_running(s):
    """The other way about: an agent has the editor open, and I pick it. The
    window is mine, where I am, though it comes from the agent's program."""
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    s.cmd("move", 1, 400, 300)
    assert agent.cmd("desktop", cid, 2)["ok"] and agent.cmd("move", cid, 900, 500)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="mousepad")["ok"]
    its = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    time.sleep(1)
    before = set(s.windows())
    s.cmd("launcher", 1, "open")
    s.type(1, "mousepad\n")
    mine = wait_for(lambda: set(s.windows()) - before, "my window").pop()
    time.sleep(0.5)
    windows = s.windows()
    assert windows[its]["pid"] == windows[mine]["pid"]  # (the same program)
    assert (windows[mine]["desktop"], windows[mine]["focused_by"]) == (1, [1]), windows[mine]
    assert (windows[its]["desktop"], windows[its]["focused_by"]) == (2, [cid]), windows[its]
    assert windows[mine]["started_by"] == "helper"  # (whose program it is, it says)
    assert {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]} == {its}
    assert agent.raw(f"focus {cid} {mine}")["code"] == "denied"
    s.alive()


test_picking_an_app_an_agent_has_running.dbus = True


def test_shared_cursor(s):
    """A cursor lent to a program: its connection can be that cursor and
    nothing else, and the person at the desk can stop it."""
    sock = s.env["QOO_SOCKET"]
    share = s.cmd("share", "new", "claude")["share"]
    cid, secret = share["cursor"], share["token"]
    assert len(secret) == 40 and s.cursors()[cid]["name"] == "claude"
    assert s.cursors()[cid]["shared"] == {"id": share["id"], "cursor": cid, "access": "act",
                                          "paused": False, "revision": 1, "screen": None,
                                          "label": "claude", "windows": "own", "programs": "door",
                                          "person": person(s, cid), "level": "see", "can": ["see", "open"]}
    assert "token" not in json.dumps(s.cmd("shares")) and "token" not in json.dumps(s.cmd("cursors"))
    assert s.q.cmd("share", cid, "again")["ok"] is False  # one share per cursor

    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + secret)["ok"]
    assert agent.cmd("me")["cursor"]["id"] == cid

    # It works as itself: opens a terminal, types, looks at the screen.
    a = os.path.join(s.dir, "a.txt")
    assert agent.cmd("move", cid, 500, 400)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {a}'")["ok"]
    win = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    assert s.windows()[win]["focused_by"] == [cid]
    time.sleep(0.4)
    assert agent.cmd("type", cid, text="hello\n")["ok"]
    expect_file(a, "hello\n")
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win]
    shot = agent.cmd("shot", "cursor", cid)
    assert shot["ok"] and len(shot["png"]) > 1000 and shot["width"] == 1600
    assert agent.cmd("shot", "window", win)["ok"]

    # It cannot be anyone else, or run qoo.
    for words in (("move", 1, 5, 5), ("type", 1, "x"), ("key", 1, "a"), ("spawn", 1, "foot"),
                  ("shot", "cursor", 1), ("quit",), ("quit", "restart"), ("lock",), ("cursors",), ("cursor-new", "x"),
                  ("cursor-remove", 1), ("output-add",), ("output", "HEADLESS-1", "scale", 2),
                  ("share", "new", "more"), ("shares",), ("unshare", share["id"]),
                  ("share-pause", share["id"], "off"), ("notify", "x"), ("shape", cid, "text"),
                  ("shot", "cursor", cid, os.path.join(s.dir, "stolen.png")),
                  ("as", "x")):
        reply = agent.cmd(*words)
        assert reply["ok"] is False, (words, str(reply)[:200])
    assert "png" in agent.cmd("shot", "cursor", cid, " ")  # (no file name: no file)
    assert agent.raw("as " + secret)["ok"]  # (the "as x" above lost it nothing it had)
    assert not os.path.exists(os.path.join(s.dir, "stolen.png")) and not os.path.exists(" ")
    assert s.cursors()[1]["x"] != 5
    # Nor with the keys that quit and lock.
    assert agent.cmd("key", cid, "alt+shift+e")["ok"] and agent.cmd("key", cid, "alt+l")["ok"]
    s.alive()
    assert s.cmd("locked")["locked"] is False

    # "As it was when I looked": a picture names the arrangement it shows,
    # and an action guarded by that name is refused once things have moved.
    def refused(reply, code):
        return reply["ok"] is False and reply["code"] == code
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "move", cid, 520, 420)["ok"]
    assert agent.cmd("shot", "cursor", cid)["frame"] == frame  # (pointers moving is no change)
    assert agent.cmd("type", cid, text="typing changes nothing either\n")["ok"]
    assert agent.cmd("guard", f"frame={frame}", "button", cid, "left")["ok"]
    mine = s.windows()[win]
    other = s.terminal(1, os.path.join(s.dir, "other.txt"))["id"]  # a window appears
    reply = agent.cmd("guard", f"frame={frame}", "move", cid, 600, 400)
    assert refused(reply, "stale_ref") and s.cursors()[cid]["x"] == 520, reply
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert agent.cmd("guard", f"frame={frame}", "move", cid, 530, 420)["ok"]
    size = lambda: (s.windows()[win]["width"], s.windows()[win]["height"])
    before = size()
    s.cmd("tile", mine["id"], "left")  # a window moves
    wait_for(lambda: s.windows()[win]["x"] == 0 and size() != before, "the window to tile")
    assert refused(agent.cmd("guard", f"frame={frame}", "button", cid, "left"), "stale_ref")
    s.cmd("tile", mine["id"], "none")
    wait_for(lambda: size() == before, "it to be as it was")  # (it takes its time for that)
    assert refused(agent.cmd("guard", "frame=F00000000-HEADLESS-1-0", "move", cid, 1, 1), "stale_ref")

    # The same for typing: guarded by where its keys went when it looked.
    me = agent.cmd("me")
    key = me["focus_ref"]
    assert me["cursor"]["focus"] == win and me["launcher"] is False and len(me["epoch"]) == 8
    assert agent.cmd("guard", f"focus={key}", "type", cid, text="guarded\n")["ok"]
    expect_file(a, "hello\ntyping changes nothing either\nguarded\n")
    offered = agent.cmd("launcher", cid, "open")["launcher"]["results"]  # its keys now go to its launcher
    assert "Terminal" in offered and "Quit qoo" not in offered and "Lock screen" not in offered, offered
    assert "Quit qoo" in [t["name"] for t in s.cmd("launcher", 1, "open")["launcher"]["tiles"]]
    s.cmd("launcher", 1, "close")
    assert refused(agent.cmd("guard", f"focus={key}", "type", cid, text="rm -rf\n"), "stale_ref")
    assert agent.cmd("me")["launcher"] is True
    assert agent.cmd("launcher", cid, "close")["launcher"] is None
    assert agent.cmd("launcher", 1, "open")["ok"] is False and s.q.cmd("launcher", 1, "close")["ok"]
    key = agent.cmd("me")["focus_ref"]
    told = agent.cmd("guard", f"frame={agent.cmd('shot', 'cursor', cid)['frame']}", f"focus={key}",
                     "type", cid, text="both\n")
    assert told["ok"], told
    # Its window closes under it; its keys fall to the other window, and a
    # guarded line meant for the first is not typed there.
    s.cmd("window-open", other, cid, "on")
    assert agent.cmd("focus", cid, other)["ok"] and agent.cmd("focus", cid, win)["ok"]
    key = agent.cmd("me")["focus_ref"]
    agent.cmd("close", win)
    wait_for(lambda: win not in s.windows(), "the agent's window to close")
    assert s.cursors()[cid]["focus"] != win
    assert refused(agent.cmd("guard", f"focus={key}", "type", cid, text="for my own window\n"), "stale_ref")
    time.sleep(0.3)
    assert open(os.path.join(s.dir, "other.txt")).read() == ""
    s.cmd("close", other)
    wait_for(lambda: not s.windows(), "the windows to close")
    win = wait_for(lambda: agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat >> {a}'")["ok"] and
                   wait_for(lambda: list(s.windows()), "a new window"), "the agent's new window")[0]
    time.sleep(0.4)
    with open(a, "w"):
        pass
    agent.cmd("type", cid, text="hello\n")
    expect_file(a, "hello\n")
    assert refused(agent.cmd("quit"), "denied") and refused(agent.cmd("move", 1, 5, 5), "denied")

    # Going somewhere and acting there is one step, so nothing can move in
    # between and no button is left held: click, drag, scroll-at.
    box = s.windows()[win]
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    reply = agent.cmd("guard", f"frame={frame}", "click", cid, box["x"] + 200, box["y"] + 200, "left", 2)
    assert reply["ok"] and (reply["x"], reply["y"]) == (box["x"] + 200, box["y"] + 200), reply
    assert agent.cmd("guard", f"frame={frame}", "scroll-at", cid, box["x"] + 100, box["y"] + 100, 2)["ok"]
    assert agent.cmd("type", cid, text="clicked\n")["ok"]
    expect_file(a, "hello\nclicked\n")
    # A drag by its title bar moves the window (and so the picture is old).
    reply = agent.cmd("guard", f"frame={frame}", "drag", cid, box["x"] + 150, box["y"] + 12,
                      box["x"] + 250, box["y"] + 72)
    assert reply["ok"], reply
    wait_for(lambda: s.windows()[win]["x"] == box["x"] + 100, "the drag to move the window")
    assert s.windows()[win]["y"] == box["y"] + 60
    assert refused(agent.cmd("guard", f"frame={frame}", "click", cid, 5, 5), "stale_ref")
    agent.cmd("move", cid, box["x"] + 300, box["y"] + 200)  # the button is up again
    time.sleep(0.2)
    assert s.windows()[win]["x"] == box["x"] + 100
    # A program that goes away with a button held does not leave it held.
    box = s.windows()[win]
    gone = qooctl.Qoo(sock)
    assert gone.raw("as " + secret)["ok"]
    gone.cmd("move", cid, box["x"] + 150, box["y"] + 12)
    gone.cmd("button", cid, "left", "down")
    gone.sock.close()
    gone.file.close()
    time.sleep(0.2)
    agent.cmd("move", cid, box["x"] + 300, box["y"] + 200)
    time.sleep(0.2)
    assert s.windows()[win]["x"] == box["x"], (s.windows()[win], box)
    agent.cmd("click", cid, box["x"] + 200, box["y"] + 200)

    # The bridge can have qoo ask whoever is at the desk, on the desktop.
    asked = s.cmd("share", "ask", "Controlplaine")["request"]
    assert asked["state"] == "pending" and s.q.cmd("share", "ask", "another")["ok"] is False
    question = lambda: [n for n in s.notifications() if n["summary"] == "Lend a cursor to an agent?"]
    note = wait_for(question, "the question")[0]
    assert "Controlplaine" in note["body"], note
    s.screenshot("asking")
    # A click that was already on its way when it came up is not an answer...
    allow = {b["id"]: b for b in note["buttons"]}["allow"]
    s.cmd("click", 1, allow["x"] + 20, allow["y"] + 10)
    assert s.cmd("share", "asked")["request"] == asked and question()
    # ...nor is a lent cursor's, nor one that is on neither button.
    answer(s, cid, note, conn=agent)
    s.cmd("click", 1, note["x"] + 30, note["y"] + 20)
    assert s.cmd("share", "asked")["request"] == asked and question()
    answer(s, 1, note)
    said = s.cmd("share", "asked")["request"]
    assert said["id"] == asked["id"] and said["state"] == "allowed" and not question(), said
    assert said["share"]["label"] == "Controlplaine" and len(said["share"]["token"]) == 40
    assert s.cursors()[said["share"]["cursor"]]["name"] == "Controlplaine"
    s.cmd("unshare", said["share"]["id"])
    assert "share" not in s.cmd("share", "asked")["request"]
    # Refuse, or a right click, says no; so does letting it lapse. It counts
    # with a launcher of one's own open, too: Settings is, when lending.
    s.cmd("share", "ask", "Nobody")
    s.cmd("sheet", 1, "settings", "agents")
    answer(s, 1, wait_for(question, "a question to refuse")[0], "refuse")
    assert s.cmd("share", "asked")["request"]["state"] == "denied" and not question()
    s.cmd("key", 1, "Escape")
    again = s.cmd("share", "ask", "Someone")["request"]
    assert again["id"] == asked["id"] + 2
    note = wait_for(question, "the second question")[0]
    time.sleep(0.6)
    s.cmd("move", 1, note["x"] + 30, note["y"] + 20)
    s.cmd("button", 1, "right")
    said = s.cmd("share", "asked")["request"]
    assert said["state"] == "denied" and "share" not in said and not question(), said
    assert len(s.cmd("shares")["shares"]) == 1
    # The question lasts no longer than the connection that asked it: a
    # bridge that has gone cannot be handed a cursor by a late click.
    bridge = qooctl.Qoo(sock)
    assert bridge.cmd("share", "ask", "Gone")["request"]["state"] == "pending"
    wait_for(question, "the third question")
    bridge.sock.close()
    bridge.file.close()
    wait_for(lambda: not question(), "the question to be withdrawn")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"
    # ...nor keep one that was allowed before it heard so.
    bridge = qooctl.Qoo(sock)
    bridge.cmd("share", "ask", "Gone")
    answer(s, 1, wait_for(question, "the fourth question")[0])
    assert len(s.cmd("shares")["shares"]) == 2
    bridge.sock.close()
    bridge.file.close()
    wait_for(lambda: len(s.cmd("shares")["shares"]) == 1, "the unheard share to be undone")
    assert s.cmd("share", "asked")["request"]["state"] == "denied"

    # A share to watch only: pictures and lists, and no hands.
    asked = s.cmd("share", "ask-view", "Watcher")["request"]
    assert asked["access"] == "view" and asked["state"] == "pending"
    watching = lambda: [n for n in s.notifications() if n["summary"] == "Let an agent watch this desktop?"]
    note = wait_for(watching, "the question about watching")[0]
    assert note["id"] == asked["notification"] and "cannot click or type" in note["body"], note
    s.screenshot("asking-to-watch")
    answer(s, 1, note)
    seen = s.cmd("share", "asked")["request"]["share"]
    assert seen["access"] == "view" and s.cursors()[seen["cursor"]]["shared"]["access"] == "view"
    watcher = qooctl.Qoo(sock)
    assert watcher.raw("as " + seen["token"])["share"]["access"] == "view"
    wid = seen["cursor"]
    assert watcher.cmd("me")["cursor"]["id"] == wid and watcher.cmd("windows")["ok"]
    assert watcher.cmd("shot", "cursor", wid)["png"] and watcher.cmd("shot", "window", win)["png"]
    was = s.cursors()[wid]
    for words in (("move", wid, 5, 5), ("click", wid, 5, 5), ("key", wid, "Return"),
                  ("focus", wid, win), ("close", win), ("tile", win, "left"),
                  ("launcher", wid, "open"), ("desktop", wid, 2), ("shot", "cursor", cid)):
        assert refused(watcher.cmd(*words), "denied"), words
    assert refused(watcher.cmd("type", wid, text="x"), "denied")
    assert refused(watcher.cmd("spawn", wid, text="foot"), "denied")
    assert s.cursors()[wid] == was and win in s.windows()
    # A program can tie its share to its connection, so that a crash does
    # not leave a cursor behind. Others on the same share are not tied.
    other = qooctl.Qoo(sock)
    assert other.raw("as " + seen["token"])["ok"] and other.cmd("me")["bound"] is False
    other.sock.close()
    other.file.close()
    time.sleep(0.2)
    assert watcher.cmd("me")["ok"] and watcher.cmd("bind") == {"ok": True, "bound": True}
    assert watcher.cmd("me")["bound"] is True and refused(watcher.cmd("bind", "x"), "denied")
    watcher.sock.close()
    watcher.file.close()
    wait_for(lambda: wid not in s.cursors(), "the bound share to end with its connection")
    assert len(s.cmd("shares")["shares"]) == 1
    s.cmd("move", 1, 300, 300)

    # No mouse or keyboard is ever attached to a cursor made for a program:
    # not a new device looking for a home, and not by the keys that send
    # one's keyboard to cursor N.
    viewer = s.vnc_server(5941)
    viewer.pointer(900, 700)
    human = wait_for(lambda: [d for d in s.cmd("devices")["devices"] if d["cursor"]], "the viewer's devices")
    assert all(d["cursor"] not in (cid,) for d in human), human
    for sym, down in ((0xFFE9, 1), (ord(str(cid)), 1), (ord(str(cid)), 0), (0xFFE9, 0)):  # Alt+N
        viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
        time.sleep(0.05)
    time.sleep(0.3)
    devices = s.cmd("devices")["devices"]
    assert devices and all(d["cursor"] != cid for d in devices), devices
    assert s.q.cmd("attach", devices[0]["id"], cid)["ok"] is False
    viewer.close()
    s.helpers[-1].terminate()
    wait_for(lambda: len(s.cursors()) == 2, "the viewer's cursor to go")

    # A wrong secret gets a connection nothing, then or afterwards.
    stranger = qooctl.Qoo(sock)
    assert stranger.raw("as " + "0" * 40)["ok"] is False
    assert stranger.cmd("cursors")["ok"] is False and stranger.cmd("quit")["ok"] is False
    # qooctl takes the secret from the environment.
    run = lambda *words: json.loads(subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "qooctl"), *words],
        env={**s.env, "QOO_SHARE": secret}, capture_output=True, text=True).stdout)
    assert run("me")["cursor"]["id"] == cid and run("quit")["ok"] is False

    # The person at the desk clicks its pill in the panel: it stops...
    before = agent.cmd("me")
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    assert before["paused"] is False and before["locked"] is False and before["revision"] == 1
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left")
    assert s.cmd("shares")["shares"][0]["paused"] is True
    me = agent.cmd("me")  # (which it can still ask)
    assert me["ok"] and me["paused"] is True and me["revision"] == 2, me
    reply = agent.cmd("type", cid, text="while paused\n")
    assert reply["ok"] is False and reply["code"] == "paused", reply
    assert agent.cmd("shot", "cursor", cid)["ok"] is False
    s.screenshot("paused")
    # ...and carries on when clicked again. It cannot click that for itself.
    s.cmd("button", 1, "left")
    assert s.cmd("shares")["shares"][0]["paused"] is False
    # What it saw before the pause no longer counts, though nothing moved.
    me = agent.cmd("me")
    assert me["paused"] is False and me["revision"] == 3 and me["focus_ref"] != before["focus_ref"]
    assert refused(agent.cmd("guard", f"frame={frame}", "move", cid, 3, 3), "stale_ref")
    assert refused(agent.cmd("guard", f"focus={before['focus_ref']}", "type", cid, text="x"), "stale_ref")
    assert agent.cmd("guard", f"focus={me['focus_ref']}", "move", cid, x, y)["ok"]
    assert agent.cmd("button", cid, "left")["ok"]
    assert agent.cmd("button", cid, "middle")["ok"]
    assert s.cmd("shares")["shares"] == [{"id": share["id"], "cursor": cid, "access": "act",
                                          "paused": False, "revision": 3, "screen": None,
                                          "label": "claude", "windows": "own", "programs": "door",
                                          "person": person(s, cid), "level": "see", "can": ["see", "open"]}]
    assert agent.cmd("move", cid, 500, 400)["ok"] and agent.cmd("button", cid, "left")["ok"]
    assert agent.cmd("type", cid, text="again\n")["ok"]
    expect_file(a, "hello\nclicked\nagain\n")

    # Nothing gets through a locked screen.
    s.cmd("lock")
    reply = agent.cmd("shot", "cursor", cid)
    assert reply["ok"] is False and reply["code"] == "locked", reply
    assert agent.cmd("type", cid, text="pw\n")["ok"] is False
    assert agent.cmd("me")["locked"] is True and s.q.cmd("share", "ask", "x")["ok"] is False
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False and agent.cmd("me")["ok"]

    # A middle click on the pill ends the loan; its cursor goes with it.
    x, y = panel_item(s, "cursor", cid)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "middle")
    assert s.cmd("shares")["shares"] == [] and cid not in s.cursors()
    reply = agent.cmd("me")
    assert reply["ok"] is False and reply["code"] == "ended", reply
    assert qooctl.Qoo(sock).raw("as " + secret)["ok"] is False
    # An existing cursor can be lent as well; ending that leaves the cursor.
    two = s.new_cursor("guest")
    lent = s.cmd("share", two, "a helper")["share"]
    assert lent["label"] == "a helper" and lent["cursor"] == two
    s.cmd("unshare", lent["id"])
    assert two in s.cursors() and s.cursors()[two]["shared"] is None
    s.alive()


test_shared_cursor.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_share_kept_to_one_screen(s):
    """A share can be kept to one screen. Its cursor cannot leave that screen,
    and what is on the others is not its to see, click or type in."""
    sock = s.env["QOO_SOCKET"]
    a, b = os.path.join(s.dir, "a.txt"), os.path.join(s.dir, "b.txt")
    own = s.cmd("output-add", "1280x720")["name"]  # to the right, from x=1600
    s.cmd("move", 1, 500, 400)
    mine = s.terminal(1, a)["id"]
    time.sleep(0.3)

    def refused(reply, code="denied"):
        return reply["ok"] is False and reply["code"] == code

    assert s.q.cmd("share", "new", "screen=NOWHERE", "agent")["ok"] is False
    assert s.q.cmd("share", 1, f"screen={own}", "me")["ok"] is False  # (not a cursor with a mouse)
    assert s.cursors()[1]["shared"] is None
    share = s.cmd("share", "new", f"screen={own}", "agent")["share"]
    cid = share["cursor"]
    assert share["screen"] == own and share["label"] == "agent", share
    assert s.cursors()[cid]["output"] == own and s.cursors()[cid]["shared"]["screen"] == own
    agent = qooctl.Qoo(sock)
    assert agent.raw("as " + share["token"])["share"]["screen"] == own
    assert agent.cmd("me")["screen"] == own

    # It is told about its own screen and nothing else.
    assert [o["name"] for o in agent.cmd("outputs")["outputs"]] == [own]
    assert agent.cmd("windows")["windows"] == []
    assert [d["output"] for d in agent.cmd("desktops")["screens"]] == [own]
    assert {i["output"] for i in agent.cmd("panel")["items"]} == {own}
    assert agent.cmd("shot", "screen", own)["png"] and agent.cmd("shot", "cursor", cid)["png"]
    assert refused(agent.cmd("shot", "screen", "HEADLESS-1"))
    assert refused(agent.cmd("shot", "window", mine))

    # It cannot go to the other screen, or handle a window there.
    for words in (("move", cid, 500, 400), ("click", cid, 500, 400),
                  ("drag", cid, 1700, 300, 500, 400), ("scroll-at", cid, 500, 400, 1),
                  ("focus", cid, mine), ("close", mine), ("minimize", mine),
                  ("tile", mine, "left"), ("fullscreen", mine), ("send", mine, "desktop", 2)):
        assert refused(agent.cmd(*words)), words
    assert agent.cmd("move", cid, 1650, 300)["ok"]
    assert agent.cmd("move-rel", cid, -500, 0)["ok"]
    assert (s.cursors()[cid]["x"], s.cursors()[cid]["output"]) == (1600, own), s.cursors()[cid]
    w = s.windows()[mine]
    assert not w["minimized"] and w["tile"] == "none" and w["focused_by"] == [1]

    # What it opens is on its screen, and its to use.
    assert agent.cmd("move", cid, 2200, 350)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -e sh -c 'cat > {b}'")["ok"]
    win = wait_for(lambda: set(s.windows()) - before, "the agent's window").pop()
    assert s.windows()[win]["output"] == own
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [win]
    assert agent.cmd("type", cid, text="kept in\n")["ok"]
    expect_file(b, "kept in\n")

    # It cannot send that window off its screen, by command or by key.
    assert refused(agent.cmd("send", win, "screen", "HEADLESS-1"))
    assert agent.cmd("key", cid, "alt+shift+Left")["ok"]
    time.sleep(0.2)
    assert s.windows()[win]["output"] == own

    # If someone at the desk takes the window to another screen, the share's
    # keys stop going to it.
    s.cmd("send", win, "screen", "HEADLESS-1")
    assert s.windows()[win]["output"] == "HEADLESS-1"
    assert s.cursors()[cid]["focus"] is None and cid not in s.windows()[win]["focused_by"]
    assert refused(agent.cmd("type", cid, text="gone\n"))  # (it is in no window)
    assert refused(agent.cmd("focus", cid, win)) and agent.cmd("windows")["windows"] == []
    time.sleep(0.3)
    assert read(b) == "kept in\n"

    # A window of another screen that hangs over onto its own is still not
    # its to click or type in.
    w = s.windows()[mine]
    s.cmd("move", 1, w["x"] + 60, w["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, 1500, 300)
    s.cmd("button", 1, "left", "up")
    w = s.windows()[mine]
    assert w["output"] == "HEADLESS-1" and w["x"] + w["width"] > 1700, w
    assert agent.cmd("click", cid, 1660, w["y"] + 120)["ok"]
    assert s.cursors()[cid]["focus"] is None and s.windows()[mine]["focused_by"] == [1]
    assert refused(agent.cmd("type", cid, text="not mine\n"))
    time.sleep(0.3)
    assert read(a) == ""
    # Nor to look at: in its pictures there is a grey place, and beside it what it may see.
    grey, over, beside = (0x33, 0x38, 0x45), (1680, w["y"] + 120), (2700, 600)
    desk = s.cmd("shot", "screen", own)
    assert shot_pixel(desk, *over) != grey
    for what in (("screen", own), ("cursor", cid)):
        shot = agent.cmd("shot", *what)
        assert shot_pixel(shot, *over) == grey and shot_pixel(shot, *beside) == shot_pixel(desk, *beside), what

    # Whoever is at the desk can let it go anywhere, or keep it in again.
    revision = agent.cmd("me")["revision"]
    s.cmd("share-screen", share["id"], "any")
    assert s.cursors()[cid]["shared"]["screen"] is None and agent.cmd("me")["screen"] is None
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) != grey
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")  # (that window's desktop)
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) == grey
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "on")
    assert shot_pixel(agent.cmd("shot", "screen", own), *over) != grey
    revision = agent.cmd("me")["revision"] - 1
    assert agent.cmd("move", cid, 500, 400)["ok"] and s.cursors()[cid]["output"] == "HEADLESS-1"
    assert len(agent.cmd("outputs")["outputs"]) == 2
    s.cmd("share-screen", share["id"], own)
    assert s.cursors()[cid]["output"] == own and agent.cmd("me")["revision"] == revision + 2
    assert refused(agent.cmd("move", cid, 500, 400))
    assert s.q.cmd("share-screen", share["id"], "NOWHERE")["ok"] is False

    # Asking for one says which screen, and the answer keeps to it.
    asked = s.cmd("share", "ask", f"screen={own}", "Helper")["request"]
    assert asked["screen"] == own and asked["state"] == "pending"
    note = wait_for(lambda: [n for n in s.notifications()
                             if n["summary"] == "Lend a cursor to an agent?"], "the question")[0]
    assert f"Only screen {own}" in note["body"], note
    s.screenshot("asking-for-one-screen")
    answer(s, 1, note)
    helper = s.cmd("share", "asked")["request"]["share"]
    assert helper["screen"] == own and s.cursors()[helper["cursor"]]["output"] == own

    # The screen goes away: the shares kept to it end, and are not let loose
    # on the screens that are left.
    s.cmd("output-remove", own)
    wait_for(lambda: s.cmd("shares")["shares"] == [], "the shares to end with their screen")
    assert cid not in s.cursors() and helper["cursor"] not in s.cursors()
    assert refused(agent.cmd("me"), "ended")
    s.alive()


def test_pictures(s):
    """The control socket hands out pictures of a screen or a window."""
    import base64, io
    from PIL import Image
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    time.sleep(0.4)
    s.cmd("move", 1, 100, 800)

    # A whole screen, into a file. It matches what a capture program sees.
    path = os.path.join(s.dir, "screen.png")
    shot = s.cmd("shot", "screen", "HEADLESS-1", path)
    assert (shot["x"], shot["y"], shot["width"], shot["height"], shot["scale"]) == \
        (0, 0, 1600, 900, 1), shot
    with Image.open(path) as mine, Image.open(s.screenshot("grim")) as theirs:
        assert mine.size == (1600, 900)
        a, b = mine.convert("RGB"), theirs.convert("RGB")
        for spot in ((20, 12), (win["x"] + 30, win["y"] + 12), (800, 450), (104, 808), (1500, 880)):
            assert a.getpixel(spot) == b.getpixel(spot), (spot, a.getpixel(spot), b.getpixel(spot))

    # It is current: what was typed a moment ago is in it.
    c = win["content"]
    before = s.cmd("shot", "window", win["id"])
    s.type(1, "XXXXXXXXXXXXXXXXXXXX")
    time.sleep(0.3)
    after = s.cmd("shot", "window", win["id"])
    assert (after["x"], after["y"], after["width"], after["height"]) == \
        (win["x"], win["y"], win["width"], win["height"]), (after, win)
    assert after["png"] != before["png"]
    with Image.open(io.BytesIO(base64.b64decode(after["png"]))) as image:
        assert image.size == (win["width"], win["height"])
        # (the window's own corner, not the desktop's)
        whole = Image.open(path).convert("RGB")
        assert image.convert("RGB").getpixel((40, 12)) == whole.getpixel((win["x"] + 40, win["y"] + 12))

    # The screen a cursor is on; a window that is put away has no picture.
    assert s.cmd("shot", "cursor", 1, os.path.join(s.dir, "c.png"))["output"] == "HEADLESS-1"
    s.cmd("minimize", win["id"])
    assert s.q.cmd("shot", "window", win["id"])["ok"] is False
    assert s.q.cmd("shot", "screen", "NOPE")["ok"] is False
    s.alive()


def test_pictures_at_scale(s):
    """On a scaled screen a picture has every pixel, and says how to get
    from its pixels back to places on the desktop."""
    from PIL import Image
    path = os.path.join(s.dir, "screen.png")
    shot = s.cmd("shot", "screen", "HEADLESS-1", path)
    assert (shot["width"], shot["height"], shot["scale"]) == (1600, 900, 2), shot
    win = s.terminal(1, os.path.join(s.dir, "a.txt"))
    time.sleep(0.5)
    win = s.windows()[win["id"]]
    assert win["y"] + win["height"] <= 450, win  # (it opened at a size that fits)
    # Drag it half way off the bottom of the screen.
    s.cmd("move", 1, win["x"] + 60, win["y"] + 14)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, win["x"] + 60, win["y"] + 14 + 200)
    s.cmd("button", 1, "left", "up")
    win = s.windows()[win["id"]]
    assert win["y"] + win["height"] > 450, win
    shot = s.cmd("shot", "window", win["id"], path)
    assert (shot["x"], shot["y"]) == (win["x"], win["y"]), (shot, win)
    with Image.open(path) as image:
        # (only the part of the window that is on the 800x450 screen)
        assert image.size == (shot["width"], shot["height"]) == \
            (win["width"] * 2, (450 - win["y"]) * 2), (image.size, shot, win)
    s.alive()


test_pictures_at_scale.config = "output * scale 2\n"


# ---- robustness: what a program sends, or an app does, must not hurt anyone


def test_control_socket_takes_anything(s):
    """Nonsense, half a line, or not reading the answers: nothing anybody
    sends on the control socket stops the desktop."""
    # Numbers that are not numbers are refused, and nothing is done.
    before = s.cursors()[1]
    for line in ("move 1 nan nan", "move 1 inf 5", "move 1 1e300 -1e300", "move 1 5", "scroll 1 nan",
                 "click 1 nan 4", "drag 1 5 5 nan inf", "scroll-at 1 5 5 x",
                 "output HEADLESS-1 scale nan", "output HEADLESS-1 pos 2147483647 0",
                 "output HEADLESS-1 mode 800x600@nan"):
        assert s.q.raw(line)["ok"] is False, line
    after = s.cursors()[1]
    assert (after["x"], after["y"]) == (before["x"], before["y"]), (before, after)

    # A name that is cut off is not cut in the middle of a letter, and what
    # is not text at all does not break the answer.
    s.q.file.write(b"cursor-name 1 a" + "\u00e9".encode() * 30 + b"\n")
    s.q.file.flush()
    assert json.loads(s.q.file.readline())["ok"]
    assert s.cursors()[1]["name"] == "a" + "\u00e9" * 19
    s.q.file.write(b"cursor-name 1 x\xff\xfey\n")
    s.q.file.flush()
    assert json.loads(s.q.file.readline())["ok"] and s.cursors()[1]["name"] == "xy"

    # A program that asks for a lot and reads none of it waits by itself.
    deaf = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deaf.connect(s.env["QOO_SOCKET"])
    deaf.sendall(b"shot screen HEADLESS-1\n" * 60)
    slowest = 0
    for _ in range(40):
        began = time.time()
        s.cmd("cursors")
        slowest = max(slowest, time.time() - began)
        time.sleep(0.01)
    assert slowest < 0.1, f"the desktop stood still for {slowest:.2f} s"
    # ...and when it does read, every answer is there, whole and in order.
    answers = deaf.makefile("rb")
    for _ in range(60):
        reply = json.loads(answers.readline())
        assert reply["ok"] and len(reply["png"]) > 1000
    deaf.sendall(b"locked\n")
    assert json.loads(answers.readline())["ok"]
    deaf.sendall(b"shot screen HEADLESS-1\n" * 5)
    answers.close()
    deaf.close()  # (gone in the middle of a picture)

    # One that says something and leaves at once is still heard.
    brief = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    brief.connect(s.env["QOO_SOCKET"])
    brief.sendall(b"cursor-name 1 heard\n")
    brief.close()
    wait_for(lambda: s.cursors()[1]["name"] == "heard", "the last words to be acted on")
    # A line with no end is cut off, not kept.
    endless = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    endless.connect(s.env["QOO_SOCKET"])
    endless.settimeout(5)
    try:
        for _ in range(100):
            endless.sendall(b"x" * 65536)
        assert endless.recv(1) == b""
    except (BrokenPipeError, ConnectionResetError):
        pass
    assert oct(os.stat(s.env["QOO_SOCKET"]).st_mode & 0o777) == "0o600"
    # qooctl does not let the rest of an argument be a second command.
    s.run(sys.executable, os.path.join(ROOT, "tools", "qooctl"), "cursor-name", "1", "Bob\nquit")
    assert s.cursors()[1]["name"].startswith("Bob")
    s.alive()


def test_home_cards_at_the_monitor(s):
    """A seat joining a shared monitor changes the home windows that
    can be named or pictured there. Private admin screens are independent."""
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    app = Told(s, alex.cursor)
    paper = app.new("notebook")
    app.do("spot", "notebook", 0, 0, 300, 200, "22cc22")
    s.cmd("move", 1, 1500, 850)
    s.cmd("sheet", 1, "mine", "all")
    card = mine_rows(s, 1)[f"card-{paper}"]

    def green():
        pixel = shot_pixel(s.cmd("shot", "screen", screen_name(s)),
                           card["x"] + card["width"] // 2, card["y"] + 70)
        return near(pixel, (34, 204, 34), 8)

    wait_for(green, "the live card")
    pat = s.new_cursor("Pat")
    level(s, pat, "admin", "off")
    wait_for(lambda: not mine_rows(s, 1, "card-") and not green(), "the private card to go", timeout=2)
    for cursor in (1, sam.cursor):
        for what in (("mine", "all"), ("qooers", alex.who), ("person", alex.who)):
            s.cmd("sheet", cursor, *what)
            assert ("notebook" in json.dumps(sheet(s, cursor))) == (cursor == sam.cursor), what
            s.cmd("sheet", cursor, "close")
    level(s, pat, "desktop", f"home:{alex.who}", 1, "see")
    s.cmd("sheet", 1, "mine", "all")
    assert f"card-{paper}" in mine_rows(s, 1)
    level(s, pat, "window", paper, "box")
    wait_for(lambda: not mine_rows(s, 1, "card-"), "the window limit to apply", timeout=2)
    level(s, pat, "admin", "on")
    wait_for(lambda: f"card-{paper}" in mine_rows(s, 1), "all admins again", timeout=2)


def test_names_in_somebody_elses_picture(s):
    """What a desktop that is closed to an agent is called is nowhere in its pictures: not
    in the bar, beside a pointer, or in a menu that somebody has open. Nor is what a
    window on it is called. With nothing closed, nothing is covered."""
    from PIL import ImageChops
    out = screen_name(s)
    s.cmd("move", 1, 700, 500)
    app = Told(s, 1)
    there = app.new("NONO")
    s.cmd("send", there, "desktop", 2)
    share, agent = lend(s, "windows=all", "claude")
    c = share["cursor"]
    agent.cmd("move", c, 420, 560)
    same = lambda one, two: not ImageChops.difference(one, two).getbbox()
    whole = lambda: shot_image(s.cmd("shot", "screen", out))

    def called(name):
        s.cmd("desktop-name", out, 2, name)
        app.do("call", "NONO", name)
        titled(s, name)
        time.sleep(0.5)

    def told(what, show, hide=lambda: None):
        """The agent's picture with one name and with the other, and that these are in it."""
        seen, real = [], []
        for name in ("NONO", "ONON"):  # (as wide as each other)
            called(name)
            show()
            time.sleep(0.5)
            seen.append(agent.cmd("shot", "cursor", c))
            real.append(whole())
            hide()
        assert not same(*real), what
        if not seen[0]["ok"]:  # (while somebody looks at it in small there is none)
            assert all(r["code"] == "away" for r in seen), (what, seen)
            return False
        one, two = map(shot_image, seen)
        assert same(one.crop((0, 34, *one.size)), two.crop((0, 34, *two.size))) and \
            same(one.crop((0, 0, one.width // 2, 34)), two.crop((0, 0, one.width // 2, 34))), what
        return True
    closed = lambda: s.cmd("sheet", 1, "close")
    called("NONO")
    s.cmd("move", 1, 700, 500)
    time.sleep(0.4)
    assert same(shot_image(agent.cmd("shot", "cursor", c)), whole())  # (all of it is theirs to see)
    s.cmd("desktop-open", out, 2, c, "off")
    assert told("the bar", lambda: None)
    assert told("a menu", lambda: s.cmd("sheet", 1, "desktop", out, 2), closed)
    told("beside the pointer", lambda: s.cmd("move", 1, *panel_item(s, "desktop", 2)),
         lambda: s.cmd("move", 1, 700, 500))
    grey = (51, 56, 69)

    def covered(row_id):
        time.sleep(0.4)
        row = sheet_row(s, row_id)
        return shot_pixel(agent.cmd("shot", "cursor", c), row["x"] + 6, row["y"] + 6) == grey
    # The menu of a window that is theirs to use, but not there: and once they may go there.
    level(s, c, "window", there, "use")
    s.cmd("sheet", 1, "window", there)
    assert covered("close")
    s.cmd("desktop-open", out, 2, c, "on")
    assert not covered("close")
    closed()
    s.cmd("desktop-open", out, 2, c, "off")
    # On a small screen there is a list of them.
    s.cmd("send", there, "desktop", 3)
    s.cmd("output", out, "mode", "500x600")
    time.sleep(0.5)
    listed = lambda: s.cmd("click", 1, *panel_item(s, "desktops", 1))
    assert told("the list of them", listed, closed)
    # Nor how many windows there are, of which they do not know them all.
    s.cmd("desktop-open", out, 2, c, "on")
    listed()
    assert not covered("desktop-3")
    level(s, c, "window", there, "nothing")
    assert covered("desktop-3")
    s.alive()


def test_a_share_cannot_get_round_its_limits(s):
    """What a share is kept from it does not get by writing the command
    another way, by looking at the screen, or through a menu."""
    s.cmd("output-add", "1280x720")
    share = s.cmd("share", "new", "screen=HEADLESS-2", "agent")["share"]
    cid = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    before = set(s.windows())
    agent.cmd("spawn", cid, text="foot")
    own = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    assert s.windows()[own]["output"] == "HEADLESS-2"
    for line in (f"send {own} screen HEADLESS-1", f"send {own}\tx screen HEADLESS-1",
                 f"send  {own}  screen  HEADLESS-1", f"send {own} screen\tHEADLESS-1",
                 "shot screen HEADLESS-1", "shot  screen  HEADLESS-1", f"move {cid} 5 5",
                 f"drag {cid} 1700 300 5 5", f"scroll-at {cid} 5 5 1"):
        assert agent.raw(line)["ok"] is False, line
    assert s.windows()[own]["output"] == "HEADLESS-2"
    s.cmd("unshare", share["id"])

    # Kept off the desktop that is showing: no window list, no picture and
    # no bar of it, and its window titles are not in the list of desktops.
    share = s.cmd("share", "new", "agent")["share"]
    cid = share["cursor"]
    s.cmd("move", cid, 1700, 300)
    s.cmd("desktop-open", "HEADLESS-1", 1, cid, "off")
    s.cmd("move", 1, 400, 300)
    mine = s.spawn_window(1, "foot -T secret")
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert mine["id"] not in [w["id"] for w in agent.cmd("windows")["windows"]]
    assert agent.cmd("shot", "screen", "HEADLESS-1")["code"] == "denied"
    assert not [i for i in agent.cmd("panel")["items"] if i["output"] == "HEADLESS-1"]
    assert "secret" not in json.dumps([agent.cmd("panel"), agent.cmd("desktops"), agent.cmd("windows")])
    s.cmd("unshare", share["id"])

    # The menu of a window's title bar offers it only what the share allows,
    # and goes by how things are when a row is pressed.
    share = s.cmd("share", "new", "windows=all", "screen=HEADLESS-1", "agent")["share"]
    cid = share["cursor"]
    s.cmd("desktop-open", "HEADLESS-1", 2, cid, "off")
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    bar = mine["x"] + 60, mine["y"] + 12
    assert agent.cmd("click", cid, *bar, "right")["ok"]
    rows = {r["id"]: r for r in s.cmd("launcher", cid)["launcher"]["rows"]}
    assert "send-2" not in rows and "send-3" in rows and "screen-HEADLESS-2" not in rows, list(rows)
    assert "every-desktop" not in rows and rows["close"]["enabled"]
    s.cmd("send", mine["id"], "screen", "HEADLESS-2")
    agent.cmd("click", cid, rows["close"]["x"] + 40, rows["close"]["y"] + 10)
    time.sleep(0.4)
    assert mine["id"] in s.windows()
    s.cmd("unshare", share["id"])

    # What a person has open when they lend their own cursor is not lent.
    s.cmd("sheet", 1, "settings", "general")
    share = s.cmd("share", 1, "agent")["share"]
    assert not s.cursors()[1]["launcher"]
    s.cmd("unshare", share["id"])
    s.alive()


def shot_of(share):
    return f"shot cursor {share['cursor']}"


def fill(s, share):
    """How many answers to `me` a connection holds that nobody reads."""
    conn, held = ask_as(s, share), 0

    def waiting():
        return struct.unpack("i", fcntl.ioctl(conn, termios.FIONREAD, b"\0" * 4))[0]
    while True:
        before = waiting()
        conn.sendall(b"me\n")
        try:
            wait_for(lambda: waiting() > before, "one more", timeout=0.5, interval=0.001)
        except AssertionError:
            conn.close()
            return held
        held += 1


def test_a_picture_stops_with_its_share(s):
    """A picture takes a while to make and a while to send. If the share is
    stopped, or shut out of something, meanwhile, the program does not get it,
    nor the rest of one it has begun to read; and it is told why."""
    noise = "foot -W 300x90 -e sh -c 'head -c 60000 /dev/urandom | base64 -w 0; cat'"
    s.spawn_window(1, noise)
    time.sleep(0.5)

    def unlock():
        s.type(1, "open sesame\n")
        assert s.cmd("locked")["locked"] is False

    def change(what, share):
        if what == "ended":
            s.cmd("unshare", share["id"])
        elif what in ("paused", "resumed"):
            s.cmd("share-pause", share["id"], "on")
            if what == "resumed":
                s.cmd("share-pause", share["id"], "off")
        elif what == "closed":
            s.cmd("desktop-open", "HEADLESS-1", 1, share["cursor"], "off")
        elif what == "kept":
            s.cmd("share-screen", share["id"], "HEADLESS-1")
        elif what in ("locked", "unlocked"):
            s.cmd("lock")
            if what == "unlocked":
                unlock()

    first = s.cmd("share", "new", "first")["share"]
    conn = ask_as(s, first, shot_of(first))
    line = take(conn)
    reply, whole = json.loads(line), len(line)
    assert reply["ok"] is True and shot_image(reply).size == (1600, 900)
    assert whole > 1_000_000, whole  # (more than a connection holds)
    conn.close()

    for what in ("ended", "paused", "resumed", "closed", "kept", "locked", "unlocked"):
        for read in (0, 1, whole // 2):  # (while it is made; begun; half read)
            share = s.cmd("share", "new", what)["share"]
            conn = ask_as(s, share, shot_of(share))
            line = take(conn, read)
            change(what, share)
            line += take(conn)
            reply = json.loads(line)
            codes = [what if what in ("ended", "paused", "locked") else "stale_ref"]
            # (It may have been stopped there and then, before that was over.)
            codes += {"resumed": ["paused"], "unlocked": ["locked"]}.get(what, [])
            assert reply["ok"] is False and reply["code"] in codes, (what, read, line[-300:])
            assert reply["dispatched"] is False and reply["error"], line[-300:]
            assert len(line) < read + whole / 2, (what, read, len(line))
            # The connection goes on, and answers what is asked next.
            conn.sendall((shot_of(share) + "\n").encode())
            again = json.loads(take(conn))
            assert again["ok"] is (what not in ("ended", "paused", "locked")), (what, str(again)[:200])
            conn.close()
            if what == "locked":
                unlock()
            if what != "ended":
                s.cmd("unshare", share["id"])

    # When the last of the picture has gone out, it has gone out.
    share = s.cmd("share", "new", "late")["share"]
    conn = ask_as(s, share, shot_of(share))
    line = take(conn, whole - 2000)
    time.sleep(0.3)
    change("ended", share)
    assert json.loads(line + take(conn))["ok"] is True
    conn.close()

    # Nothing of it had: the connection was full of answers nobody read. What
    # is no picture cannot be cut short, and the connection ends instead.
    for words, what in (("shot", "paused"), ("shot", None), ("windows", "paused"), ("windows", None)):
        share = s.cmd("share", "new", "full")["share"]
        held = fill(s, share)
        assert held > 20, held
        conn = ask_as(s, share, *["me"] * held, shot_of(share) if words == "shot" else words)
        time.sleep(1)
        change(what, share)
        lines = conn.makefile("rb")
        assert all(json.loads(lines.readline())["cursor"] for _ in range(held))
        line = lines.readline()
        if what is None:
            assert json.loads(line)["ok"] is True
        elif words == "shot":
            reply = json.loads(line)
            assert reply["code"] == "paused" and not reply.get("png"), line[-300:]
        else:
            assert line == b"", line
        conn.close()
        s.cmd("unshare", share["id"])

    # A drag is not gone on with either after a pause, short as it may be.
    share = s.cmd("share", "new", "windows=all", "drag")["share"]
    conn = ask_as(s, share, f"drag {share['cursor']} 700 600 900 700")
    time.sleep(0.05)
    # (In one go: the drag does not come to its next step in between.)
    s.q.sock.sendall("".join(f"share-pause {share['id']} {how}\n" for how in ("on", "off")).encode())
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2))
    reply = json.loads(take(conn))
    assert reply["code"] == "stale_ref" and reply["dispatched"] is True, reply
    conn.close()
    s.alive()


test_a_picture_stops_with_its_share.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_a_program_that_does_not_read_is_let_go(s):
    """An answer nobody takes is not kept for ever, and one that is taken
    slowly is not cut off."""
    s.spawn_window(1, "foot -W 300x90 -e sh -c 'head -c 60000 /dev/urandom | base64 -w 0; cat'")
    time.sleep(0.5)
    share = s.cmd("share", "new", "sleeper")["share"]
    sleeper, slow = ask_as(s, share, shot_of(share)), ask_as(s, share, shot_of(share))
    line, began = b"", time.monotonic()
    while time.monotonic() - began < 12:
        line += take(slow, 80_000)
        time.sleep(1)
    assert json.loads(line + take(slow))["ok"] is True
    got = take(sleeper)
    assert got and not got.endswith(b"\n"), len(got)
    # (Its share has not ended: it did not say that it should with it.)
    assert [x["id"] for x in s.cmd("shares")["shares"]] == [share["id"]]
    s.alive()


def test_an_audience_sees_what_it_is_shown(s):
    """A picture of a desktop for somebody else: windows are hidden from them,
    boxes, or shown. What is hidden leaves no trace: the picture and what is
    said about it are the same, byte for byte, as when it is not there."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e sh -c 'echo shared; cat'")["id"]
    put(s, a, 100, 100)
    s.cmd("move", 1, 700, 800)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    told, blank = steady(s, bea)
    assert told["windows"] == [] and told["there"] is True
    s.cmd("audience", bea, "window", a, "shown")
    told, alone = steady(s, bea)
    assert [w["title"] for w in told["windows"]] == ["list"] and alone != blank
    assert (told["windows"][0]["x"], told["windows"][0]["y"], told["windows"][0]["id"]) == (100, 100, 1)

    # A window nobody spoke of: over the shared one, far off, and always drawing.
    b = s.spawn_window(1, "foot -T secret -W 40x10 -e sh -c 'while :; do date +%N; sleep 0.02; done'")["id"]
    put(s, b, 150, 130)
    c = s.spawn_window(1, "foot -T far -W 40x10 -e cat")["id"]
    put(s, c, 1000, 500)
    s.click_window(1, a, 5, 5)  # (whose keys go where is seen on the windows)
    s.cmd("move", 1, 700, 800)
    assert steady(s, bea) == (told, alone)
    s.cmd("audience", bea, "view", "fit")
    fitted = steady(s, bea)
    assert "secret" not in json.dumps(fitted[0]) and len(fitted[0]["windows"]) == 1
    s.cmd("close", c)
    s.cmd("close", b)
    wait_for(lambda: list(s.windows()) == [a], "them to close")
    s.cmd("audience", bea, "view", "home")
    assert steady(s, bea) == (told, alone)
    s.cmd("audience", bea, "view", "fit")
    assert steady(s, bea) == fitted
    s.cmd("audience", bea, "view", "home")

    # The next one it is shown has the number after the last it knew: no gap.
    d = s.spawn_window(1, "foot -T second -W 40x10 -e cat")["id"]
    put(s, d, 800, 400)
    s.cmd("audience", bea, "window", d, "shown")
    told = seen_by(s, bea)[0]
    assert [(w["id"], w["title"]) for w in told["windows"]] == [(2, "second"), (1, "list")]

    # A box says where, and nothing about what: two windows of one size, one
    # after the other, are the same to look at.
    s.cmd("audience", bea, "window", d, "box")
    s.click_window(1, a, 5, 5)
    s.cmd("move", 1, 700, 800)
    told, box = steady(s, bea)
    front = [w for w in told["windows"] if "box" in w]
    assert [sorted(w) for w in front] == [["box", "height", "width", "x", "y"]], told
    picture = shot_image({"ok": True, "png": box})
    assert picture.getpixel((820, 410)) == picture.getpixel((900, 480)) == (51, 56, 69), told
    s.cmd("close", d)
    wait_for(lambda: list(s.windows()) == [a], "it to close")
    e = s.spawn_window(1, "foot -T other -W 40x10 -e sh -c 'echo something else; cat'")["id"]
    put(s, e, 800, 400)
    s.cmd("audience", bea, "window", e, "box")
    s.click_window(1, a, 5, 5)
    s.cmd("move", 1, 700, 800)
    assert steady(s, bea) == (told, box)

    # Taken away, it is not in the very next picture.
    s.cmd("audience", bea, "window", a, "hidden")
    s.cmd("audience", bea, "window", e, "hidden")
    assert seen_by(s, bea)[1] == blank

    # New windows can be boxes from the start, or shown; and the screen being
    # locked is the end of all of it for as long.
    s.cmd("audience", bea, "window", "others", "box")
    f = s.spawn_window(1, "foot -T new -e cat")["id"]
    assert [w for w in seen_by(s, bea)[0]["windows"] if "title" in w or "id" in w] == []
    assert len(seen_by(s, bea)[0]["windows"]) == 1
    s.cmd("audience", bea, "window", f, "shown")
    s.cmd("audience", bea, "window", a, "shown")
    assert len(seen_by(s, bea)[0]["windows"]) == 2
    s.cmd("lock")
    locked = s.cmd("audience", bea, "see")
    assert locked["windows"] == [] and locked["there"] is False
    s.alive()


def test_an_audience_goes_its_own_way(s):
    """What somebody else sees of a desktop goes on while the screen shows
    another, moves its view, or has something in front; and it comes to an
    end with the desktop, or when it is told to."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T clock -W 50x12 -e sh -c 'while :; do date +%N; sleep 0.05; done'")["id"]
    put(s, a, 200, 150)
    aud = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]["id"]
    s.cmd("audience", aud, "window", a, "shown")

    def runs():
        # See it advance twice so that a final pending frame isn't enough.
        frames = {s.cmd("shot", "audience", aud)["png"]}

        def advancing():
            frames.add(s.cmd("shot", "audience", aud)["png"])
            return len(frames) >= 3

        return wait_for(advancing, "the clock to keep advancing", timeout=0.4)
    place = s.cmd("audience", aud, "see")["windows"]
    assert runs()

    # The people at the screen look elsewhere on it, and from further off.
    def at_rest():
        wait_for(lambda: not s.cmd("view", 1)["moving"], "their view to come to rest", timeout=0.5)

    s.cmd("view", 1, "pan", 700, -300)
    wait_for(lambda: s.windows()[a]["x"] != 200, "their view to move")
    at_rest()
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()
    s.cmd("view", 1, "zoom", 0.5)
    at_rest()
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()
    s.cmd("view", 1, "reset")
    s.cmd("view", 1, "to", a)
    at_rest()

    # Something covers it there; the screen turns to another desktop.
    cover = s.spawn_window(1, "foot -T cover -e cat")["id"]
    s.cmd("tile", cover, "full")
    time.sleep(0.4)
    assert [w["title"] for w in s.cmd("audience", aud, "see")["windows"]] == ["clock"] and runs()
    s.cmd("close", cover)
    s.cmd("desktop", 1, 2)
    time.sleep(0.4)
    assert s.cmd("audience", aud, "see")["windows"] == place and runs()

    # Their own view of it: where they like, how near they like.
    s.cmd("audience", aud, "view", 400, 300, 2)
    near = s.cmd("audience", aud, "see")
    assert near["zoom"] == 2 and near["windows"][0]["width"] == 2 * place[0]["width"]
    assert near["windows"][0]["x"] == 800 + (200 - 400) * 2 and runs()
    s.cmd("audience", aud, "view", "home")

    # Put away, it is not there; back, it is.
    s.cmd("minimize", a)
    wait_for(lambda: not s.cmd("audience", aud, "see")["windows"], "it to go")
    s.cmd("focus", 1, a)
    wait_for(lambda: s.cmd("audience", aud, "see")["windows"] == place, "it to be back")

    # Another desktop goes in before it, and it is still the same one.
    s.cmd("desktop-add", "HEADLESS-1")
    s.cmd("desktop", 1, 2)
    s.cmd("desktop-remove", "HEADLESS-1", 2)
    assert s.cmd("audiences")["audiences"][0]["desktop"] == 1
    # A program with a lent cursor has no business with any of this.
    share = s.cmd("share", "new", "agent")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    for words in (("audiences",), ("audience", aud, "see"), ("shot", "audience", aud),
                  ("audience", "new", "HEADLESS-1", 1), ("audience", aud, "end"),
                  ("audience", aud, "window", a, "shown")):
        assert agent.cmd(*words)["code"] == "denied", words
    for words in (("audience",), ("audience", 99, "see"), ("audience", aud, "window", 99, "shown"),
                  ("audience", aud, "window", a, "seen"), ("audience", aud, "view", 1, 2),
                  ("audience", aud, "view", "nan", 2, 1), ("audience", "new", "HEADLESS-9", 1),
                  ("audience", "new", "HEADLESS-1", 0), ("shot", "audience", 99)):
        assert s.q.cmd(*words)["ok"] is False, words

    # The desktop goes, and a second one with its screen: nothing to see.
    s.cmd("output-add", "1280x720")
    other = s.cmd("audience", "new", "HEADLESS-2", 1, "Jo")["audience"]["id"]
    s.cmd("audience", other, "window", "others", "shown")
    s.cmd("output-remove", "HEADLESS-2")
    assert s.cmd("audience", other, "see")["there"] is False
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    gone = s.cmd("audience", aud, "see")
    assert gone["there"] is False and gone["windows"] == []
    assert s.cmd("shot", "audience", aud)["png"]
    s.cmd("audience", other, "end")
    assert [x["id"] for x in s.cmd("audiences")["audiences"]] == [aud]
    s.cmd("audience", aud, "end")
    assert s.cmd("audiences")["audiences"] == []
    s.alive()


def test_an_audience_is_watched_live(s):
    """Each audience has a door of its own: whoever comes in there finds one
    screen, theirs, and nothing else of qoo, and is shown out at the end."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T secret -W 50x12 -e cat")["id"]
    put(s, b, 700, 300)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    kai = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    s.cmd("audience", bea["id"], "window", a, "shown")
    s.cmd("audience", kai["id"], "window", b, "shown")
    assert os.stat(bea["socket"]).st_mode & 0o777 == 0o600

    def finds(display):
        out = subprocess.run(["wayland-info"], env=dict(s.env, WAYLAND_DISPLAY=display),
                             check=True, timeout=20, capture_output=True, text=True).stdout
        return (sorted(re.findall(r"^interface: '(\w+)'", out, re.M)),
                re.findall(r"^\s+name: ([\w-]+)\s*$", out, re.M))
    everything, names = finds(s.env["WAYLAND_DISPLAY"])
    assert "wl_seat" in everything and names == ["HEADLESS-1", "seat0"], names
    for one in (bea, kai):
        assert finds(one["socket"]) == ([
            "ext_image_copy_capture_manager_v1", "ext_output_image_capture_source_manager_v1",
            "wl_output", "wl_shm", "zwlr_screencopy_manager_v1"], ["desktop"])
    app = subprocess.run(["foot", "-e", "true"], env=dict(s.env, WAYLAND_DISPLAY=bea["socket"]),
                         timeout=20, capture_output=True, text=True)
    assert app.returncode != 0 and len(s.windows()) == 2  # (it is no place for a program)

    def watch(one, port):
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port}"), "127.0.0.1", str(port)],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        return proc, Vnc(port)
    cursors = set(s.cursors())
    bea_vnc, bea_sees = watch(bea, 5971)
    kai_vnc, kai_sees = watch(kai, 5972)
    list_at, secret_at = (300, 200), (900, 400)

    def pixels(viewer):
        pixel, pointers = viewer.frame()
        assert not pointers, "a pointer came with it"
        return pixel(*list_at), pixel(*secret_at)
    dark = pixels(bea_sees)[0]
    assert pixels(kai_sees)[1] == dark and pixels(bea_sees)[1] != dark and pixels(kai_sees)[0] != dark
    assert set(s.cursors()) == cursors  # (nobody there has a cursor)
    assert [x["watching"] for x in s.cmd("audiences")["audiences"]] == [1, 1]
    s.cmd("audience", bea["id"], "window", b, "box")
    wait_for(lambda: pixels(bea_sees)[1] == (51, 56, 69), "the box to be there")
    s.cmd("audience", bea["id"], "window", a, "hidden")
    wait_for(lambda: pixels(bea_sees)[0] != dark, "the list to go")
    assert pixels(kai_sees)[1] == dark

    s.cmd("audience", bea["id"], "end")
    wait_for(lambda: bea_vnc.poll() is not None, "Bea's viewer to be shown out")
    assert not os.path.exists(bea["socket"]) and kai_vnc.poll() is None
    assert pixels(kai_sees)[1] == dark
    s.cmd("desktop", 1, 2)
    assert finds(s.env["WAYLAND_DISPLAY"])[1] == ["HEADLESS-1", "seat0"]
    s.cmd("lock")
    wait_for(lambda: pixels(kai_sees)[1] != dark, "it to go dark")
    s.alive()


def test_an_audience_keeps_running(s):
    """What is watched goes on by itself, with nobody asking qoo about it:
    behind another window, on a desktop that is not showing, and when
    somebody else who was watching has gone."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    blink = "while :; do printf \"\\033[41m\\033[2J\"; sleep 0.3; printf \"\\033[42m\\033[2J\"; sleep 0.3; done"
    a = s.spawn_window(1, f"foot -T blink -W 50x12 -e sh -c '{blink}'")["id"]
    put(s, a, 100, 100)
    seen = []
    for port in (5973, 5974):
        one = s.cmd("audience", "new", "HEADLESS-1", 1, str(port))["audience"]
        s.cmd("audience", one["id"], "window", a, "shown")
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port}"), "127.0.0.1", str(port)],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        seen.append((one["id"], Vnc(port)))

    def blinks(viewer):
        """Both of its colours are seen, and so on: it is not one old picture."""
        colours = []
        for _ in range(60):
            red, green, _blue = viewer.frame()[0](300, 200)
            colour = "red" if red > green else "green"
            if not colours or colours[-1] != colour:
                colours.append(colour)
            if len(colours) == 4:
                return True
            time.sleep(0.05)
        return False
    assert all(blinks(viewer) for _, viewer in seen)
    cover = s.spawn_window(1, "foot -T cover -e cat")["id"]
    s.cmd("tile", cover, "full")
    assert all(blinks(viewer) for _, viewer in seen), "it stopped behind a window"
    s.cmd("desktop", 1, 2)
    assert all(blinks(viewer) for _, viewer in seen), "it stopped with its desktop out of sight"
    s.cmd("audience", seen[0][0], "end")
    assert blinks(seen[1][1]), "it stopped when somebody else had gone"
    s.alive()


def test_a_number_is_of_one_window_only(s):
    """Those who watch have numbers of their own for the windows. One that is closed is
    forgotten, the others keep theirs, and no later one is taken for it."""
    s.cmd("move", 1, 500, 400)
    opened = lambda name: s.spawn_window(1, f"foot -T {name} -W 20x5 -e cat")["id"]
    made = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    s.cmd("audience", made, "window", "others", "shown")
    numbers = lambda: {w["title"]: w["id"] for w in s.cmd("audience", made, "see")["windows"]}
    ids = {name: opened(name) for name in ("one", "two", "three")}
    before = wait_for(lambda: len(numbers()) == 3 and numbers(), "all of them to be seen")
    given = set(before.values())
    assert len(given) == 3
    for n in range(4):
        s.cmd("close", ids["one"] if n == 0 else ids[f"new{n - 1}"])
        ids[f"new{n}"] = opened(f"new{n}")
        now = wait_for(lambda: len(numbers()) == 3 and f"new{n}" in numbers() and numbers(), "the new one to be seen")
        assert now[f"new{n}"] not in given and all(now[name] == before[name] for name in ("two", "three")), (before, now)
        given.add(now[f"new{n}"])
        s.cmd("minimize", ids["two"])  # (that is not the end of it)
        assert "focus CURSOR" in s.q.raw(f"minimize {ids['two']} off")["error"]
        s.cmd("focus", 1, ids["two"])
    s.alive()


def test_an_audience_is_told_what_it_sees(s):
    """What is said of a place is where it is in the picture, at any size;
    who is in which window does not show; and the views somebody asked for go
    when that program does."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    still = "sh -c 'printf \"\\033[?25l\"; cat'"  # (no caret: that is the app's to show)
    a = s.spawn_window(1, f"foot -T list -W 50x12 -e {still}")["id"]
    put(s, a, 101, 103)
    b = s.spawn_window(1, "foot -T secret -W 41x11 -e cat")["id"]
    put(s, b, 801, 407)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    face, edge = (51, 56, 69), (107, 115, 133)
    for sight in ("box", "shown"):
        s.cmd("audience", bea["id"], "window", a, sight)
        for zoom in (1, 0.5, 0.37, 0.05, 1.3):
            s.cmd("audience", bea["id"], "view", 500, 300, zoom)
            told, png = seen_by(s, bea["id"])
            w, = told["windows"]
            image = shot_image({"ok": True, "png": png}).convert("RGB")
            left, top = w["x"], w["y"]
            right, bottom = left + w["width"] - 1, top + w["height"] - 1
            for x, y in ((left, top), (right, top), (left, bottom), (right, bottom)):
                if 0 <= x < 1600 and 0 <= y < 900:
                    assert image.getpixel((x, y)) == edge, (sight, zoom, w, x, y, image.getpixel((x, y)))
            for x, y in ((left - 1, top), (right + 1, top), (left, bottom + 1), (left, top - 1)):
                if 0 <= x < 1600 and 0 <= y < 900:
                    assert image.getpixel((x, y)) not in (edge, face), (sight, zoom, w, x, y)

    # An app with a title bar of its own gets none from qoo, here either.
    c = s.spawn_window(1, "mousepad --disable-server")["id"]
    time.sleep(1)
    s.cmd("audience", bea["id"], "window", a, "hidden")
    s.cmd("audience", bea["id"], "view", "home")
    s.cmd("move", 1, 700, 850)
    blank = steady(s, bea["id"])[1]
    s.cmd("audience", bea["id"], "window", c, "shown")
    told, png = steady(s, bea["id"])
    w, = told["windows"]
    without, image = (shot_image({"ok": True, "png": p}).convert("RGB") for p in (blank, png))
    for part in ((0, 0, 1600, w["y"]), (0, w["y"] + w["height"], 1600, 900), (0, 0, w["x"], 900)):
        # (The app's own shadow falls there: that only makes it darker.)
        lighter = [n - o for n, o in zip(image.crop(part).tobytes(), without.crop(part).tobytes())]
        assert max(lighter) <= 3, ("something beside it", part, w, max(lighter))
    s.cmd("audience", bea["id"], "window", c, "hidden")
    s.cmd("close", c)
    wait_for(lambda: c not in s.windows(), "it to close")
    s.cmd("audience", bea["id"], "window", a, "shown")

    s.cmd("focus", 1, a)
    s.cmd("move", 1, 700, 850)
    before = steady(s, bea["id"])
    s.cmd("focus", 1, b)
    assert s.cursors()[1]["focus"] == b
    assert steady(s, bea["id"]) == before
    two = s.new_cursor("guest")
    s.cmd("focus", two, a)
    s.cmd("move", two, 720, 850)
    assert steady(s, bea["id"]) == before

    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    kept = keeper.cmd("audience", "new-bound", "HEADLESS-1", 1, "Kai")["audience"]
    assert kept["bound"] is True and bea["bound"] is False
    assert len(s.cmd("audiences")["audiences"]) == 2 and os.path.exists(kept["socket"])
    keeper.sock.close()
    del keeper
    wait_for(lambda: [x["id"] for x in s.cmd("audiences")["audiences"]] == [bea["id"]], "Kai's to go")
    assert not os.path.exists(kept["socket"])
    # No number, and no door, is ever somebody else's.
    s.cmd("audience", bea["id"], "end")
    third = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]
    assert third["id"] == 3 and third["socket"] not in (bea["socket"], kept["socket"])
    s.alive()


def test_a_strict_audience_starts_afresh(s):
    """When they are to see less, whoever watches a strict one is shown out at
    once, and comes in again by another door, to what is left. What was taken
    away in between stays away."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T notes -W 50x12 -e cat")["id"]
    put(s, b, 700, 300)
    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    bea = keeper.cmd("audience", "new-strict", "HEADLESS-1", 1, "Bea")["audience"]
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    assert bea["strict"] and bea["bound"] and not plain["strict"]

    def now(who=bea["id"]):
        return next(x for x in s.cmd("audiences")["audiences"] if x["id"] == who)
    port = [5980]

    def watch(one):
        port[0] += 1
        proc = subprocess.Popen(
            ["wayvnc", "-d", "-S", os.path.join(s.runtime, f"door-{port[0]}"), "127.0.0.1", str(port[0])],
            env=dict(s.env, WAYLAND_DISPLAY=one["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
        s.helpers.append(proc)
        return proc, Vnc(port[0])
    proc, viewer = watch(bea)
    kai, _ = watch(plain)
    background = viewer.frame()[0](300, 200)
    # More to see: they stay, and see it.
    for window in (a, b):
        s.cmd("audience", bea["id"], "window", window, "shown")
        s.cmd("audience", plain["id"], "window", window, "shown")
    wait_for(lambda: viewer.frame()[0](300, 200) != background, "the list")
    assert proc.poll() is None and now()["socket"] == bea["socket"]

    # Less, by a command and from the menu (all of it, to nothing).
    doors = [bea["socket"]]
    for take in (lambda: s.cmd("audience", bea["id"], "window", a, "box"),
                 lambda: (s.cmd("sheet", 1, "window", b), pick(s, f"who-{person(s, 'Bea')}", "nothing"))):
        take()
        wait_for(lambda: proc.poll() is not None, "them to be shown out")
        fresh = now()
        assert not os.path.exists(doors[-1]) and fresh["socket"] not in doors and fresh["watching"] == 0
        assert os.stat(fresh["socket"]).st_mode & 0o777 == 0o600
        doors.append(fresh["socket"])
        proc, viewer = watch(fresh)
        assert viewer.frame()[0](300, 200) == (51, 56, 69)
    s.cmd("sheet", 1, "close")
    assert now()["windows"] == {str(a): "box", str(b): "hidden"}
    assert viewer.frame()[0](900, 400) != (36, 36, 36)
    assert kai.poll() is None and now(plain["id"])["socket"] == plain["socket"]
    # The desktop goes: out, and what there is by the next door is dark.
    s.cmd("desktop-remove", "HEADLESS-1", 1)
    wait_for(lambda: proc.poll() is not None, "them to be shown out")
    assert now()["output"] is None and now()["socket"] not in doors
    keeper.sock.close()
    del keeper
    wait_for(lambda: [x["name"] for x in s.cmd("audiences")["audiences"]] == ["Kai"], "it to end")
    s.alive()


def test_a_program_at_the_door_says_anything(s):
    """What is at a guest's door, or in the session with a keyboard of its own,
    can say things that make no sense. It is hung up on, or they are not heard.
    Nobody else notices, and least of all does qoo end."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1200, 400)
    private = app.new("private")
    front = os.path.join(s.runtime, "wayland-0")
    made = s.cmd("audience", "new", "input=on", "HEADLESS-1", 1, "Bea")["audience"]
    s.cmd("audience", made["id"], "window", a, "use")

    for path in (front, made["socket"]):
        # A keymap in less memory than it says, of nonsense, of nothing, endless.
        for keymap, size in ((b"", 4096), (b"xkb_keymap {", 1 << 20), (b"/" * 4096, 4096), (b"x", 0),
                             (b"x", 0xffffffff)):
            wire = Wire(path)
            wire.keyboard(keymap, size)
            assert not wire.sync() and "keymap" in wire.errors[0], (path, size, wire.errors)
        # Keys before there is one.
        wire = Wire(path)
        wire.keyboard(None)
        wire.key(30, 1)
        assert not wire.sync() and "keymap" in wire.errors[0]
    s.alive()
    wait_for(lambda: list(s.cursors()) == [1], "all of them to be gone")

    # Wheels of two kinds in one go: over an app, at either door.
    wire = Wire(made["socket"])
    wire.mouse()
    wire.keyboard()
    w = next(w for w in s.cmd("audience", made["id"], "see")["windows"] if w.get("use"))
    at = round(w["x"] + 100), round(w["y"] + 100)
    wire.move(*at)
    assert wire.sync()
    app.listen()
    wire.wheels(0, 1)
    wire.wheels(2, 0)
    assert wire.sync()
    wait_for(lambda: app.heard("scroll") == ["scroll mine"] * 4, "the wheels")
    other = Wire(front)
    other.mouse()
    other.move(1200, 400)
    other.wheels(0, 1)
    assert other.sync()
    s.alive()

    # Keys that are neither up nor down (a button is up or down), and keys let go of that
    # were not down.
    s.cmd("move", 1, 1500, 850)
    app.listen()
    wire.button(7)
    wire.button(0)
    wire.button(0)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("button") == ["button mine down", "button mine up"], app.heard("button")
    app.listen()
    for state in (2, 0, 1, 2, 0, 0, 77):
        wire.key(30, state)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("key") == ["key mine down", "key mine up"], app.heard("key")
    # A menu of another window of that app hears none of it.
    s.click_window(1, private)
    app.do("menu", "pop", "private")
    app.listen()
    for state in (0, 1, 0, 2, 0):
        wire.key(30, state)
    assert wire.sync()
    time.sleep(0.2)
    assert app.heard("key") == [], app.heard("key")
    s.cmd("key", 1, "a")
    wait_for(lambda: app.heard("key"), "the person's own key")
    s.alive()


def test_a_guests_keys_are_let_go_of(s):
    """A guest holds a key in a window that a person is in too. Taken away, it
    does not go on and on there as if it were the person's."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    at = (s.windows()[a]["x"] + 200, s.windows()[a]["y"] + 150)
    bea = Guest(s)
    bea.may(a)

    def key(down, sym=ord("x")):
        bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, sym))
    # Both type there, by turns: nothing of this is heard of.
    s.cmd("click", 1, *at)
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    app.listen()
    for _ in range(3):
        bea.viewer.type("b")
        s.type(1, "p")
        time.sleep(0.1)
    wait_for(lambda: len(app.heard("key")) == 12, "all of the keys")
    assert app.heard("typing", "nottyping") == [], app.heard("typing", "nottyping")

    def taken(how):
        bea.click("mine")
        app.listen()
        key(1)
        wait_for(lambda: app.heard("key") == ["key mine down"], "the key")
        how()
        wait_for(lambda: app.heard("nottyping", "typing", "key") == ["key mine down", "nottyping mine", "typing mine"],
                 f"it to be let go of ({app.heard('nottyping', 'typing', 'key')})")
        assert 1 in s.windows()[a]["focused_by"]
        app.listen()
        s.type(1, "p")
        wait_for(lambda: app.heard("key") == ["key mine down", "key mine up"], "the person's own")
    share = bea.now()["guest"]["share"]
    taken(lambda: s.cmd("share-pause", share, "on"))
    key(0)
    s.cmd("share-pause", share, "off")
    taken(lambda: bea.may(a, "shown"))
    key(0)
    bea.may(a)
    taken(bea.viewer.close)
    bea.server.terminate()
    bea.come()
    taken(lambda: s.cmd("audience", bea.id, "end"))
    s.alive()


def test_a_guest_pastes_what_is_theirs(s):
    """What a person has copied in one app and could paste in another is not
    there for a guest's click in that other one, though they were in it all
    along. And the other way about."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    at = (s.windows()[a]["x"] + 200, s.windows()[a]["y"] + 150)
    s.cmd("move", 1, 1200, 400)
    vault = Told(s, 1, app_id="vault")
    b = vault.new("vault")
    bea = Guest(s)
    bea.may(a)

    def pasted(by=app, what="mine"):
        time.sleep(0.2)
        by.do("paste", what)
        return by.heard("pasted")[0]
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    s.click_window(1, b)
    vault.do("copy", "vault", "PASSWORD")
    s.cmd("click", 1, *at)
    said = pasted()
    assert said == "pasted PASSWORD", said  # (they may)
    bea.click("mine")
    assert pasted() == "pasted nothing"
    # A button that is down already while the person comes by, and then let go
    # of: that is what presses "Paste" in a menu.
    s.cmd("click", 1, *at)
    assert pasted() == "pasted PASSWORD"
    bea.viewer.pointer(*bea.spot("mine"), 4)
    assert pasted() == "pasted nothing"
    s.type(1, "p")
    assert pasted() == "pasted PASSWORD"
    bea.viewer.pointer(*bea.spot("mine"), 0)
    assert pasted() == "pasted nothing"
    app.do("copy", "mine", "theirs")
    s.cmd("move", 1, 800, 700)
    third = Told(s, 1, app_id="third")
    c = third.new("third")
    bea.may(c)
    at = (s.windows()[c]["x"] + 200, s.windows()[c]["y"] + 150)
    for _ in range(2):
        bea.click("third")
        assert pasted(third, "third") == "pasted theirs"
        s.cmd("click", 1, *at)
        assert pasted(third, "third") == "pasted PASSWORD"
    s.alive()


def test_a_guest_fills_no_screen(s):
    """A window does not fill the screen because of a guest: not a while after
    what they did, nor when a person is busy in the same app, nor as it opens."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1200, 400)
    b = app.new("other")
    bea = Guest(s)
    bea.may(a)

    def asks():
        app.do("full", "mine")
        time.sleep(0.2)
        full = s.windows()[a]["fullscreen"]
        if full:
            s.cmd("fullscreen", a)
            wait_for(lambda: not s.windows()[a]["fullscreen"], "it to be a window again")
        return full
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    time.sleep(2.3)
    assert not asks()
    s.click_window(1, b)
    bea.viewer.type("f")
    time.sleep(0.1)
    assert not asks()
    # (A person's doing does it.)
    s.click_window(1, b)
    assert asks()
    app.do("next", "mine", "click", "FULLnew")
    bea.click("mine")
    new = titled(s, "FULLnew")
    time.sleep(0.2)
    assert not s.windows()[new["id"]]["fullscreen"] and s.outputs()["HEADLESS-1"]["desktop"] == 1
    s.click_window(1, b)
    app.do("new", "FULLmine")
    wait_for(lambda: s.windows()[titled(s, "FULLmine")["id"]]["fullscreen"], "a person's")
    s.alive()


test_a_guest_fills_no_screen.config = "fullscreen = window\n"


def test_a_guests_film_does_not_keep_it_open(s):
    """The screen locks itself behind a film that a guest has started, and not
    behind one of a person's."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)
    bea.may(a)
    bea.click("mine")
    app.do("awake", "mine")
    wait_for(lambda: s.cmd("locked")["locked"], "it to lock", timeout=20)
    s.type(1, "pw\n")
    s.click_window(1, a)
    app.do("awake", "mine")
    time.sleep(11)  # (it looks every 5 seconds)
    assert not s.cmd("locked")["locked"]
    s.alive()


test_a_guests_film_does_not_keep_it_open.env = {"QOO_LOCK_PASSWORD": "pw", "QOO_LOCK_AFTER": "0.05"}


def test_a_guests_screen_goes(s):
    """The screen a guest is on is switched off, unplugged, or put where another
    is, with a window on it that fills it: qoo goes on answering."""
    s.q.sock.settimeout(10)
    for i, how in enumerate(("off", "remove", "pos")):
        name = s.cmd("output-add", "1280x720")["name"]
        box = s.outputs()[name]
        s.cmd("move", 1, box["x"] + 400, 300)
        film = s.spawn_window(1, f"foot -T film{i} -W 50x12 -e cat")["id"]
        assert s.windows()[film]["output"] == name
        made = s.cmd("audience", "new-strict", "input=on", name, 1, "Bea")["audience"]
        s.cmd("audience", made["id"], "window", film, "use")
        wire = Wire(made["socket"])
        wire.mouse()
        wire.keyboard()
        wire.move(200, 200, 1280, 720)
        assert wire.sync()
        s.cmd("fullscreen", film)
        wait_for(lambda: s.windows()[film]["fullscreen"], "it to fill the screen")
        if how == "pos":
            s.cmd("output", name, "pos", 0, 0)
            assert next(x for x in s.cmd("audiences")["audiences"] if x["id"] == made["id"])["output"] == name
            wire.move(300, 300, 1280, 720)
            assert wire.sync()
        else:
            s.cmd(*(("output-remove", name) if how == "remove" else ("output", name, "off")))
            now = next(x for x in s.cmd("audiences")["audiences"] if x["id"] == made["id"])
            assert now["output"] is None and now["guest"] is None, now
        s.cmd("audience", made["id"], "end")
        assert list(s.cursors()) == [1]
        s.alive()


def test_a_guest_changes_nothing_at_the_desk(s):
    """That a guest is there makes no difference to the person at the desk: a
    program's window is still for them, the bar stays away from what fills
    their screen, and their mouse is theirs."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    bea = Guest(s)
    bea.may(a)
    # A program from elsewhere opens a window: it is for the only one there is.
    helper = subprocess.Popen(["foot", "-T", "elsewhere", "-e", "cat"], env=dict(s.env), stdout=s.log,
                              stderr=subprocess.STDOUT)
    s.helpers.append(helper)
    window = titled(s, "elsewhere")
    wait_for(lambda: s.cursors()[1]["focus"] == window["id"], "it to be the person's")

    # The last of those at the desk stays, and so does what they have.
    front = Wire(os.path.join(s.runtime, "wayland-0"))
    front.mouse()
    front.move(700, 500)
    assert front.sync()
    assert len(s.cursors()[1]["devices"]) == 1
    assert s.q.cmd("cursor-remove", 1)["ok"] is False
    second = s.new_cursor("second")
    s.cmd("cursor-remove", 1)
    front.move(300, 200)
    assert front.sync()
    now = s.cursors()
    assert set(now) == {second, bea.cursor} and (now[second]["x"], now[second]["y"]) == (300, 200), now

    # The guest pushes against the top edge of a window that fills the screen.
    s.cmd("focus", second, window["id"])
    s.cmd("fullscreen", window["id"])
    wait_for(lambda: s.windows()[window["id"]]["fullscreen"], "it to fill the screen")
    s.cmd("move", second, 800, 500)
    time.sleep(0.5)
    before = s.pixel("before", 20, 10)
    bea.viewer.pointer(800, 0)
    time.sleep(0.2)
    s.cmd("move", second, 810, 510)
    time.sleep(0.5)
    assert s.pixel("after", 20, 10) == before
    s.cmd("move", second, 800, 0)  # (a person's does it)
    wait_for(lambda: s.pixel("bar", 20, 10) != before, "the bar")

    # A window that its app takes away and shows again has just opened.
    s.cmd("move", second, 800, 500)
    s.cmd("fullscreen", window["id"])
    app.do("hide", "mine")
    wait_for(lambda: a not in s.windows(), "it to go")
    with open(app.fifo, "w") as fifo:
        fifo.write("show mine\n")
    wait_for(lambda: a in s.windows(), "it to be back")
    assert s.cmd("audience", bea.id, "see")["windows"] == [] and str(a) not in bea.now()["windows"]
    s.alive()


test_a_guest_changes_nothing_at_the_desk.config = "fullscreen = window\n"


def test_a_guest_and_a_dialog(s):
    """A dialog of a window that a guest may use is a window of its own: they see of it
    what was said of all the others, and it is not theirs to use before that is said."""
    s.cmd("move", 1, 300, 200)
    app = Told(s, 1)
    main = app.new("letter")
    guest = Guest(s, "Robin")
    guest.may(main)
    sees = lambda: {w.get("title", "a box"): w for w in s.cmd("audience", guest.id, "see")["windows"]}
    for others in ("hidden", "box", "shown"):
        s.cmd("audience", guest.id, "window", "others", others)
        name = f"dialog-{others}"
        dialog = app.new(name, "letter")
        time.sleep(0.3)
        assert set(sees()) == {"letter"} | {"hidden": set(), "box": {"a box"}, "shown": {name}}[others], (others, sees())
        # They click where it is, and type: nothing of that gets there.
        w, letter, told = s.windows()[dialog], s.windows()[main], s.cmd("audience", guest.id, "see")
        there = guest.spot("letter", w["x"] - letter["x"] + 40, w["y"] - letter["y"] + 60)
        app.listen()
        guest.viewer.click(*there)
        guest.viewer.type("x")
        time.sleep(0.4)
        assert s.cursors()[guest.cursor]["focus"] != dialog and not [
            line for line in app.heard("button", "key") if name in line], (others, app.heard("button", "key"))
        if others == "shown":
            guest.may(dialog)
            guest.click(name)
            wait_for(lambda: s.cursors()[guest.cursor]["focus"] == dialog, "them to be in it")
        app.do("hide", name)
        wait_for(lambda: dialog not in s.windows(), "it to go")
    # But of a window that is not there for them, neither is a dialog.
    s.cmd("audience", guest.id, "window", main, "hidden")
    dialog = app.new("last", "letter")
    time.sleep(0.3)
    assert not sees(), sees()
    guest.may(dialog, "shown")
    assert set(sees()) == {"last"}
    s.alive()


def test_a_guest_uses_what_they_may(s):
    """A guest clicks and types in the windows they may use, where these are
    in their own picture, whatever a screen shows there and whoever else is
    at work. Nothing else takes anything from them."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    ours, mine, text = (os.path.join(s.dir, name) for name in ("ours", "mine", "text"))
    a = s.spawn_window(1, f"foot -T list -W 50x12 -e sh -c 'cat > {ours}'")["id"]
    put(s, a, 100, 100)
    looked = s.spawn_window(1, f"foot -T look -W 40x10 -e sh -c 'cat > {text}'")["id"]
    put(s, looked, 700, 500)
    b = s.spawn_window(1, f"foot -T secret -W 50x12 -e sh -c 'cat > {mine}'")["id"]
    put(s, b, 130, 140)  # (it covers most of the list)
    everyone = s.cursors()
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    assert plain["input"] is False and plain["guest"] is None
    bea = Guest(s)
    now = bea.now()
    assert now["input"] is True and now["guest"]["paused"] is False
    cid = bea.cursor
    assert cid not in everyone and s.cursors()[cid]["name"] == "Bea"
    assert s.cursors()[cid]["shared"]["audience"] == bea.id
    bea.may(looked, "shown")
    bea.may(a)
    told = s.cmd("audience", bea.id, "see")["windows"]
    assert [(w["title"], w.get("use")) for w in told] == [("look", None), ("list", True)]

    # They type in theirs, under a window they know nothing of, while the
    # person at the desk types in that one.
    s.click_window(1, b)
    order = [w["id"] for w in s.cmd("windows")["windows"]]
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    bea.viewer.type("from b")
    s.type(1, "my own")
    bea.viewer.type("ea\n")
    s.type(1, " words\n")
    expect_file(ours, "from bea\n")
    expect_file(mine, "my own words\n")
    assert [w["id"] for w in s.cmd("windows")["windows"]] == order  # (nothing came to the front)

    # What they only see takes nothing, nor does a frame, or the desktop.
    frame = s.windows()[a]
    for at in (bea.spot("look"), bea.spot("list", 60, 10), bea.spot("list", 200, 1), (1500, 850), (1500, 10)):
        bea.viewer.click(*at)
        bea.viewer.click(*at)
    bea.viewer.pointer(*bea.spot("list", 60, 10))
    bea.viewer.pointer(*bea.spot("list", 60, 10), 1)
    bea.viewer.pointer(900, 700, 1)
    bea.viewer.pointer(900, 700, 0)
    time.sleep(0.3)
    after = s.windows()
    assert set(after) == {a, b, looked} and s.cmd("panel")["items"]
    assert (after[a]["x"], after[a]["y"], after[a]["width"]) == (frame["x"], frame["y"], frame["width"])
    assert bea.focus() == a and 1 in after[b]["focused_by"]
    # Shortcuts are the app's to hear, and not qoo's.
    s.cmd("move", 1, 1500, 850)
    for sym in (0xFF0D, ord("q"), ord("2"), 0xFF09, ord("d")):
        for down, key in ((1, 0xFFE9), (1, sym), (0, sym), (0, 0xFFE9)):  # Alt and that
            bea.viewer.s.sendall(struct.pack("!BBxxI", 4, down, key))
            time.sleep(0.02)
    time.sleep(0.3)
    assert set(s.windows()) == {a, b, looked} and s.outputs()["HEADLESS-1"]["desktop"] == 1
    assert not any(c["launcher"] for c in s.cursors().values())

    # They look from elsewhere, and the desk does: it is still where they see it.
    for zoom in (0.4, 1.6):
        s.cmd("audience", bea.id, "view", 500, 350, zoom)
        before = len(read(ours))
        bea.click("look")
        bea.click("list", 60, 100)
        bea.viewer.type(f"at {zoom}\n")
        wait_for(lambda: read(ours)[before:].endswith(f"at {zoom}\n"), f"typing at {zoom}")
    s.cmd("audience", bea.id, "view", "home")
    s.cmd("move", 1, 1300, 800)
    s.cmd("drag", 1, 1300, 800, 500, 300)
    bea.click("list")
    bea.viewer.type("moved\n")
    wait_for(lambda: read(ours).endswith("moved\n"), "typing with the desk's view moved")
    s.cmd("desktop", 1, 2)
    bea.click("list", 100, 80)
    bea.viewer.type("alone\n")
    wait_for(lambda: read(ours).endswith("alone\n"), "typing on a desktop out of sight")
    s.cmd("desktop", 1, 1)
    bea.viewer.type("back\n")
    wait_for(lambda: read(ours).endswith("back\n"), "typing when it is showing again")
    assert read(text) == "" and read(mine) == "my own words\n"

    # They leave, and their cursor with them. The next one starts afresh.
    bea.server.terminate()
    wait_for(lambda: cid not in s.cursors() and bea.now()["guest"] is None, "the cursor to go")
    assert set(s.cursors()) == set(everyone) and s.cmd("shares")["shares"] == []
    bea.come()
    assert bea.focus() is None
    s.alive()


def test_a_guest_points_at_what_they_see(s):
    """A click of a guest's arrives where it is in their picture, to the point,
    from wherever they look and wherever the desk does. What is in the way there
    is in the way, and what they may only see does not even hear a pointer."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1100, 600)
    over = s.spawn_window(1, "foot -T over -W 30x8 -e cat")["id"]
    s.cmd("move", 1, 1500, 850)
    bea = Guest(s)
    w = s.windows()[a]
    edge = (w["content"]["x"] - w["x"], w["content"]["y"] - w["y"])

    def lands(x, y, off=2):
        """Press at (x, y) of what is in the window: where the app hears it."""
        app.listen()
        bea.viewer.click(*bea.spot("mine", x + edge[0], y + edge[1]))
        said = wait_for(lambda: app.heard("at"), "the press")[0].split()
        assert said[1] == "mine" and abs(int(said[2]) - x) <= off and abs(int(said[3]) - y) <= off, (said, x, y)
    # Only to be seen: they pass over it, press, and turn the wheel.
    bea.may(a, "shown")
    app.listen()
    at = bea.spot("mine", 100, 100)
    for buttons in (0, 1, 0, 8, 0):
        bea.viewer.pointer(*at, buttons)
    time.sleep(0.3)
    assert app.heard("enter", "button", "scroll", "at", "key") == []
    # Theirs to use, it hears all of that; and they hear when it is over.
    bea.may(a)
    wait_for(lambda: app.heard("enter") == ["enter mine"], "the pointer that is there already")
    bea.viewer.pointer(*at, 8)
    bea.viewer.pointer(*at)
    wait_for(lambda: app.heard("scroll"), "the wheel")
    bea.may(a, "shown")
    wait_for(lambda: app.heard("leave") == ["leave mine"], "the pointer to go")
    bea.may(a)

    lands(20, 30)
    lands(w["content"]["width"] - 15, w["content"]["height"] - 12)
    for x, y, zoom in ((500, 400, 0.4), (450, 350, 1.7), (900, 700, 0.8)):
        s.cmd("audience", bea.id, "view", x, y, zoom)
        lands(40, 50, 4 if zoom < 1 else 2)
        lands(200, 120, 4 if zoom < 1 else 2)
    s.cmd("audience", bea.id, "view", "home")
    # The desk looks at another part of it, then from further off, then away.
    pointer = lambda: tuple(s.cursors()[bea.cursor][k] for k in ("x", "y"))
    lands(100, 100)
    c = s.windows()[a]["content"]
    assert abs(pointer()[0] - c["x"] - 100) <= 2 and abs(pointer()[1] - c["y"] - 100) <= 2, (pointer(), c)
    s.cmd("drag", 1, 1400, 300, 1250, 200)
    lands(100, 100)
    c = s.windows()[a]["content"]
    assert abs(pointer()[0] - c["x"] - 100) <= 2 and abs(pointer()[1] - c["y"] - 100) <= 2, (pointer(), c)
    s.cmd("key", 1, "alt+minus")
    s.cmd("key", 1, "alt+minus")
    time.sleep(0.5)
    small = s.windows()[a]
    assert small["scale"] < 1
    lands(100, 100)
    assert abs(pointer()[0] - small["content"]["x"] - 100 * small["scale"]) <= 3, (pointer(), small)
    s.cmd("desktop", 1, 2)
    lands(120, 60)
    s.cmd("desktop", 1, 1)
    lands(60, 120)

    # A menu of the window can be used, where it sticks out as well.
    app.do("menu", "pop", "mine")
    app.listen()
    bea.viewer.click(*bea.spot("mine", edge[0] - 20, edge[1] - 20))
    assert wait_for(lambda: app.heard("button"), "the press")[0] == "button pop down"
    app.do("hide", "pop")

    # A box in front of it is in the way, and a window they know nothing of is not.
    s.cmd("key", 1, "alt+0")
    wait_for(lambda: s.windows()[a]["scale"] == 1, "the desk to be at full size")
    at = s.windows()[a]
    s.cmd("focus", 1, over)  # (to the front)
    put(s, over, at["x"] + 20, at["y"] + 20)
    lands(100, 100)
    s.cmd("audience", bea.id, "window", over, "box")
    app.listen()
    bea.viewer.click(*bea.spot("mine", 100, 100))
    time.sleep(0.3)
    assert app.heard("enter", "button", "at") == []
    s.cmd("audience", bea.id, "window", over, "hidden")
    lands(100, 100)
    # Nor does it come to the front for them, whoever asks.
    order = [w["id"] for w in s.cmd("windows")["windows"]]
    s.cmd("focus", bea.cursor, "none")
    s.cmd("focus", bea.cursor, a)
    assert bea.focus() == a and [w["id"] for w in s.cmd("windows")["windows"]] == order
    s.alive()


def test_a_guest_is_stopped_at_once(s):
    """What is taken from a guest they have let go of by then: a button that
    was down is no click, and no key arrives. The same when they are paused,
    sent away, or cut off."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 300, 250)
    app = Told(s, 1)
    a = app.new("mine")
    text = os.path.join(s.dir, "text")
    b = s.spawn_window(1, f"foot -T notes -W 40x10 -e sh -c 'cat > {text}'")["id"]
    put(s, b, 700, 400)
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)

    def press(title="mine"):
        """A button held on a window that opens another when it is let go."""
        app.do("next", "mine", "click", "clicked")
        bea.viewer.pointer(*bea.spot(title))
        bea.viewer.pointer(*bea.spot(title), 1)
        wait_for(lambda: s.cursors()[bea.cursor]["focus"] == a, "the press")

    def quiet():
        time.sleep(0.4)
        assert [w["title"] for w in s.windows().values() if w["title"] == "clicked"] == []
    # (That is what a click does when nothing is taken away.)
    bea.may(a)
    press()
    bea.viewer.pointer(*bea.spot("mine"))
    clicked = titled(s, "clicked")
    # And what opened is not theirs: not to see, nor to use.
    assert "open_to" not in clicked and [w["title"] for w in s.cmd("audience", bea.id, "see")["windows"]] == ["mine"]
    assert bea.focus() == a
    app.do("hide", "clicked")
    wait_for(lambda: clicked["id"] not in s.windows(), "it to go")

    for less in ("shown", "box", "hidden"):
        bea.may(a)
        press()
        at = bea.spot("mine")
        # (Both in one go: it is so by the time the first is done, and not only
        # when qoo gets round to it, with their next press in between.)
        s.q.file.write(f"audience {bea.id} window {a} {less}\ncursors\n".encode())
        s.q.file.flush()
        done, then = (json.loads(s.q.file.readline()) for _ in range(2))
        assert done["ok"] and [c["focus"] for c in then["cursors"] if c["id"] == bea.cursor] == [None], then
        bea.viewer.pointer(*at)
        quiet()
    # Paused, their pointer and keys do nothing, and their picture goes on.
    bea.may(a)
    bea.may(b)
    press()
    share = bea.now()["guest"]["share"]
    s.cmd("share-pause", share, "on")
    assert bea.now()["guest"]["paused"] is True and bea.focus() is None
    bea.viewer.pointer(*bea.spot("mine"))
    bea.click("notes")
    bea.viewer.type("paused\n")
    quiet()
    assert bea.focus() is None and read(text) == "" and bea.viewer.frame()
    # They cannot shake that off by going and coming again.
    bea.viewer.close()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    assert bea.now()["paused"] is True
    bea.server.terminate()
    bea.come()
    assert bea.now()["guest"]["paused"] is True and bea.now()["guest"]["share"] != share
    bea.click("notes")
    bea.viewer.type("again already\n")
    time.sleep(0.3)
    assert bea.focus() is None and read(text) == ""
    share = bea.now()["guest"]["share"]
    s.cmd("share-pause", share, "off")
    assert bea.now()["paused"] is False
    bea.click("notes")
    bea.viewer.type("again\n")
    expect_file(text, "again\n")
    # The window goes elsewhere, or away: their keys do not go to another.
    bea.may(a)
    s.cmd("focus", 1, "none")  # (nobody is in the other, which is theirs as well)
    s.cmd("minimize", b)
    assert bea.focus() is None
    bea.viewer.type("lost\n")
    s.cmd("minimize", b)
    time.sleep(0.2)
    assert read(text) == "again\n"
    # The line goes dead with a button down: theirs to the VNC server, or that
    # server's to qoo.
    press()
    bea.viewer.close()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    quiet()
    bea.server.kill()
    bea.come()
    press()
    bea.server.kill()
    wait_for(lambda: bea.now()["guest"] is None, "them to be gone")
    quiet()
    # Ending the loan, from the bar, shows them out.
    bea.come()
    press()
    s.cmd("move", 1, *panel_item(s, "cursor", bea.cursor))
    s.cmd("button", 1, "middle")
    wait_for(lambda: bea.now() is None and bea.server.poll() is not None, "them to be shown out")
    quiet()
    assert s.cmd("shares")["shares"] == [] and list(s.cursors()) == [1]
    s.alive()


def test_a_strict_guest_is_shown_out(s):
    """For a strict audience, less to do is less: whoever is there is shown
    out, and comes in again to what is left."""
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    keeper = qooctl.Qoo(s.env["QOO_SOCKET"])
    bea = Guest(s, how="new-strict", by=keeper)
    first = bea.now()
    assert first["strict"] and first["input"] and first["guest"]
    bea.may(a)
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    assert bea.server.poll() is None and bea.now()["socket"] == first["socket"]
    bea.may(a, "shown")
    wait_for(lambda: bea.server.poll() is not None, "them to be shown out")
    now = bea.now()
    assert now["guest"] is None and now["socket"] != first["socket"] and now["windows"] == {str(a): "shown"}
    bea.come()
    bea.click("list")
    assert bea.focus() is None
    # So is less of all the others, if there is one; and a lock. (More is not.)
    other = s.spawn_window(1, "foot -T other -W 50x12 -e cat")["id"]
    for word, out in (("box", False), ("shown", False), ("box", True), ("hidden", True)):
        was = bea.now()["socket"]
        s.cmd("audience", bea.id, "window", "others", word)
        if out:
            wait_for(lambda: bea.server.poll() is not None, f"them to be shown out for {word}")
            assert bea.now()["guest"] is None and bea.now()["socket"] != was
            bea.come()
        else:
            time.sleep(0.4)
            assert bea.server.poll() is None and bea.now()["socket"] == was, word
        assert len(s.cmd("audience", bea.id, "see")["windows"]) == (1 if word == "hidden" else 2), word
    was = bea.now()["socket"]
    s.cmd("lock")
    wait_for(lambda: bea.server.poll() is not None, "them to be shown out by the lock")
    assert bea.now()["guest"] is None and bea.now()["socket"] != was
    bea.come()
    assert bea.server.poll() is None and s.cmd("locked")["locked"]
    keeper.sock.close()
    del keeper, bea.by
    wait_for(lambda: s.cmd("audiences")["audiences"] == [] and list(s.cursors()) == [1], "it to end")
    s.alive()


test_a_strict_guest_is_shown_out.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_a_guest_is_nobody_at_the_desk(s):
    """A guest's mouse and keyboard move their own cursor or none: not the
    lock screen, not somebody else's cursor when theirs is gone, and they do
    not keep the screen from locking."""
    a = s.spawn_window(1, "foot -T list -W 50x12 -e cat")["id"]
    s.cmd("move", 1, 1400, 800)
    bea = Guest(s)
    bea.may(a)
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click")
    device = s.cursors()[bea.cursor]["devices"]
    assert len(device) == 2
    for one in device:
        assert s.q.cmd("attach", one, 1)["ok"] is False
    share = bea.now()["guest"]["share"]
    s.cmd("share-windows", share, "all")
    s.cmd("share-screen", share, "HEADLESS-1")
    assert s.cursors()[bea.cursor]["shared"]["screen"] is None
    assert s.q.cmd("window-open", a, bea.cursor, "on")["ok"] is False

    # They are busy, and the screen locks itself all the same.
    deadline = time.time() + 20
    while not s.cmd("locked")["locked"] and time.time() < deadline:
        bea.viewer.pointer(*bea.spot("list", 40 + int(time.time() * 20) % 200))
        bea.viewer.type("x")
    assert s.cmd("locked")["locked"], "a guest kept it open"
    bea.viewer.type("pw\n")
    bea.viewer.click(400, 300)
    time.sleep(0.3)
    state = s.cmd("locked")
    assert state["locked"] and state["entered"] == 0 and not state["failed"], state
    s.type(1, "pw\n")
    assert s.cmd("locked")["locked"] is False
    bea.click("list")
    wait_for(lambda: bea.focus() == a, "the click after that")

    # Their cursor is taken from them. What they have moves nothing now.
    s.cmd("move", 1, 1400, 800)
    s.cmd("cursor-remove", bea.cursor)
    before = s.cursors()
    bea.viewer.click(300, 300)
    bea.viewer.type("ls\n")
    time.sleep(0.3)
    after = s.cursors()
    assert list(after) == [1] and (after[1]["x"], after[1]["y"]) == (1400, 800), after
    assert after[1]["devices"] == before[1]["devices"] == [] and bea.now()["guest"] is None
    s.alive()


test_a_guest_is_nobody_at_the_desk.env = {"QOO_LOCK_PASSWORD": "pw", "QOO_LOCK_AFTER": "0.05"}


def test_a_guest_in_the_menus(s):
    """A guest is let use a window from its menu, and what they find at their
    door is a mouse and a keyboard, and no clipboard. A window that asks for
    more of the screen because of them does not get it."""
    s.cmd("move", 1, 500, 400)
    app = Told(s, 1)
    a = app.new("mine")
    s.cmd("move", 1, 1400, 800)
    plain = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]
    for words in (("window", a, "use"), ("window", "others", "use")):
        assert s.q.cmd("audience", plain["id"], *words)["ok"] is False
    bea = Guest(s)
    assert s.q.cmd("audience", bea.id, "window", "others", "use")["ok"] is False

    def finds(display):
        out = subprocess.run(["wayland-info"], env=dict(s.env, WAYLAND_DISPLAY=display),
                             check=True, timeout=20, capture_output=True, text=True).stdout
        return sorted(re.findall(r"^interface: '(\w+)'", out, re.M))
    looks = finds(plain["socket"])
    assert "wl_seat" not in looks
    assert sorted(set(finds(bea.now()["socket"])) - set(looks)) == [
        "wl_seat", "zwlr_virtual_pointer_manager_v1", "zwp_virtual_keyboard_manager_v1"]
    assert finds(bea.now()["socket"]).count("wl_seat") == 1

    # They are in the window's menu like everybody else, and get no further
    # than they may ever: one who only looks is not let click.
    row, other = f"who-{person(s, 'Bea')}", f"who-{person(s, 'Kai')}"
    s.cmd("sheet", 1, "window", a)
    can = lambda which: {c["name"] for c in sheet_row(s, which)["cells"] if c["enabled"]}
    assert can(row) == {"see", "type", "box"} and can(other) == {"see", "box"}
    assert sheet_row(s, row)["pick"] == "nothing" and not sheet_row(s, row)["said"]
    for level in ("box", "see", "use"):
        pick(s, row, level)
        wait_for(lambda: sheet_row(s, row)["pick"] == level, level)
        assert sheet_row(s, row)["said"]
        assert next(iter(bea.now()["windows"].values())) == {"see": "shown"}.get(level, level)
    press(s, row, "move")
    press(s, other, "type")
    assert sheet_row(s, row)["pick"] == "use" and sheet_row(s, other)["pick"] == "nothing"
    reset(s, row)
    wait_for(lambda: sheet_row(s, row)["pick"] == "nothing", "it to be taken back")
    assert not sheet_row(s, row)["said"]
    s.cmd("sheet", 1, "close")

    bea.may(a)
    s.screenshot("title")
    size = s.windows()[a]
    bea.click("mine")
    wait_for(lambda: bea.focus() == a, "the click")
    app.do("full", "mine")
    time.sleep(0.3)
    after = s.windows()[a]
    assert not after["fullscreen"] and after["width"] == size["width"]
    # From their name in the bar they can be shown out.
    s.cmd("move", 1, *panel_item(s, "cursor", bea.cursor))
    s.cmd("button", 1, "right")
    rows = [r["id"] for r in sheet(s)["rows"]]
    assert "pause" in rows and not [r for r in rows if r.startswith(("admin", "screen", "desk-", "only"))], rows
    s.screenshot("guest-menu")
    click_row(s, "end")
    wait_for(lambda: bea.now() is None and bea.server.poll() is not None, "them to be shown out")
    s.alive()


def test_an_audience_in_the_menus(s):
    """Right-click a window to choose what each of the others sees of it. The
    title says who is shown it, and a desktop's menu ends their view."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    a = s.spawn_window(1, "foot -T list -W 70x12 -e cat")["id"]
    put(s, a, 100, 100)
    b = s.spawn_window(1, "foot -T secret -W 50x12 -e cat")["id"]
    put(s, b, 800, 300)

    def rows(window):
        s.cmd("sheet", 1, "window", window)
        found = {r["label"]: r["pick"] for r in sheet(s)["rows"] if r["id"].startswith("who-")}
        s.cmd("sheet", 1, "close")
        return found
    assert rows(a) == {"Everyone": "use+move"}  # (nobody else is here)
    bea = s.cmd("audience", "new", "HEADLESS-1", 1, "Bea")["audience"]["id"]
    kai = s.cmd("audience", "new", "HEADLESS-1", 1, "Kai")["audience"]["id"]
    s.cmd("audience", "new", "HEADLESS-1", 2, "Elsewhere")
    assert rows(a) == {"Everyone": "use+move", "Bea": "nothing", "Kai": "nothing", "Elsewhere": "nothing"}, rows(a)
    row = f"who-{person(s, 'Bea')}"

    def seen(who):
        return [w.get("title", "box") for w in s.cmd("audience", who, "see")["windows"]]
    def by(window):
        return s.windows()[window]["seen_by"]
    right_click(s, 1, 400, 113)
    for value, sees, said in (("box", ["box"], ""), ("see", ["list"], "Bea"),
                              ("nothing", [], ""), ("box", ["box"], ""), ("see", ["list"], "Bea")):
        pick(s, row, value)
        wait_for(lambda: sheet_row(s, row)["pick"] == value, value)
        assert seen(bea) == sees and seen(kai) == [] and by(a) == said, (value, seen(bea), by(a))
    s.screenshot("menu")
    s.cmd("sheet", 1, "close")
    s.cmd("audience", kai, "window", a, "shown")
    assert by(a) == "Bea, Kai" and by(b) == ""
    # The bar has an eye on it, also for apps with a title bar of their own.
    def eye(window):
        x, y = panel_item(s, "window", window)
        item = next(i for i in s.cmd("panel")["items"] if i["kind"] == "window" and i["id"] == window)
        return min(s.pixel("title", item["x"] + item["width"] - 16, y)) > 150
    wait_for(lambda: eye(a), "the eye on it in the bar")
    assert not eye(b)
    # Off to another desktop, they are not shown it, and it does not say so.
    s.cmd("send", a, "desktop", 3)
    wait_for(lambda: by(a) == "", "it to be out of their sight")
    s.cmd("send", a, "desktop", 1)
    wait_for(lambda: by(a) == "Bea, Kai", "it to be back")
    # An agent is not told, and cannot choose.
    share = s.cmd("share", "new", "agent")["share"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.raw("as " + share["token"])["ok"]
    assert all("seen_by" not in w for w in agent.cmd("windows")["windows"])
    s.cmd("sheet", share["cursor"], "window", a)
    assert not [r for r in (sheet(s, share["cursor"]) or {"rows": []})["rows"] if r["id"].startswith("who-")]
    s.cmd("sheet", share["cursor"], "close")
    # The desktop's menu: what they see of whatever nothing was said about.
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
    assert sheet_row(s, row)["pick"] == "nothing" and sheet_row(s, row)["label"] == "Bea"
    pick(s, row, "box")
    wait_for(lambda: seen(bea) == ["list", "box"], "the other to be a box")
    pick(s, row, "see")
    wait_for(lambda: seen(bea) == ["list", "secret"], "it to be shown")
    assert sheet_row(s, row)["pick"] == "see" and by(b) == "Bea"
    s.screenshot("desktop-menu")
    late = s.spawn_window(1, "foot -T late -W 20x5 -e cat")["id"]
    wait_for(lambda: "late" in seen(bea), "a later one to be shown too")
    s.cmd("close", late)
    s.cmd("sheet", 1, "desktop", "HEADLESS-1", 1)
    pick(s, row, "nothing")
    wait_for(lambda: seen(bea) == ["list"], "only what was chosen to be left")
    assert seen(kai) == ["list"] and by(b) == ""
    # What is said of everyone is not said of those who are shown one thing.
    pick(s, "who-everyone", "all")
    time.sleep(0.2)
    assert seen(kai) == ["list"]
    s.cmd("sheet", 1, "person", person(s, "Bea"))
    click_row(s, "end")
    wait_for(lambda: [x["name"] for x in s.cmd("audiences")["audiences"]] == ["Kai", "Elsewhere"], "Bea's to end")
    assert by(a) == "Kai"
    s.alive()


def test_apps_cannot_stop_the_desktop(s):
    """An app that names a pipe as its icon, or an app list with a hidden
    entry, a missing program or two of the same name."""
    pipe = os.path.join(s.dir, "pipe.png")
    os.mkfifo(pipe)
    s.q.sock.settimeout(10)
    s.spawn_window(1, f"foot --app-id={pipe}")
    s.cmd("panel")
    s.cmd("set", "wallpaper", text=pipe)
    assert s.cmd("settings")["settings"]["wallpaper"] == pipe
    s.cmd("set", "wallpaper")
    system, own = os.path.join(s.dir, "system"), os.path.join(s.dir, ".local", "share")

    def app(where, name, **keys):
        os.makedirs(os.path.join(where, "applications"), exist_ok=True)
        with open(os.path.join(where, "applications", name), "w") as f:
            f.write("[Desktop Entry]\nType=Application\n" + "".join(f"{k}={v}\n" for k, v in keys.items()))
    app(own, "hidden.desktop", Name="Hidden here", Exec="true", Hidden="true")
    app(own, "renamed.desktop", Name="My name for it", Exec="true")
    app(system, "hidden.desktop", Name="Hidden here", Exec="true")
    app(system, "renamed.desktop", Name="Its own name", Exec="true")
    app(system, "one.desktop", Name="Calculator", Exec="one")
    app(system, "two.desktop", Name="Calculator", Exec="two")
    app(system, "gone.desktop", Name="Not installed", Exec="nope", TryExec="/nonexistent/nope")
    found = s.cmd("launcher", 1, "open")["launcher"]["results"]
    assert found.count("Calculator") == 2 and "My name for it" in found, found
    assert not {"Hidden here", "Its own name", "Not installed"} & set(found), found
    s.alive()


test_apps_cannot_stop_the_desktop.env = {"XDG_DATA_DIRS": "SYSTEM"}


def test_restart_qoo(s):
    """Only the person who may end the session can ask it to come back."""
    assert not s.q.cmd("quit", "restart", "later")["ok"]
    s.cmd("lock")
    assert s.cmd("locked")["locked"]
    assert not s.q.cmd("quit", "restart")["ok"]
    s.type(1, "open sesame")
    s.cmd("key", 1, "Return")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    other = s.new_cursor("Robin")
    s.cmd("person", person(s, other), "admin", "off")
    s.cmd("key", other, "alt+shift+e")
    assert not sheet(s, other)
    # Even without open windows there is a way to restart from the launcher.
    s.cmd("launcher", 1, "open")
    s.type(1, "quit")
    s.cmd("key", 1, "Return")
    rows = sheet(s)["rows"]
    assert [r["id"] for r in rows if r["id"] in ("quit", "restart")] == ["restart", "quit"]
    assert sheet_row(s, "restart")["label"] == "Restart qoo"
    click_row(s, "restart")
    assert s.proc.wait(timeout=5) == 85


test_restart_qoo.env = {"QOO_CAN_RESTART": "1", "QOO_LOCK_PASSWORD": "open sesame"}


def test_restart_with_windows(s):
    """Quitting with Enter stays Quit even with a restart row above it."""
    s.spawn_window(1, "foot")
    s.cmd("key", 1, "alt+shift+e")
    assert sheet_row(s, "restart")["enabled"]
    labels = [row["label"] for row in sheet(s)["rows"]]
    assert "One window will close for everyone." in labels, labels
    assert "You can reopen apps, but unsaved work will be lost." in labels, labels
    s.screenshot("restart")
    s.cmd("key", 1, "Escape")
    s.cmd("set", "reopen", "off")
    s.cmd("key", 1, "alt+shift+e")
    assert all("reopen" not in row["label"] for row in sheet(s)["rows"])
    s.cmd("key", 1, "Return")
    assert s.proc.wait(timeout=5) == 0


test_restart_with_windows.env = {"QOO_CAN_RESTART": "1"}


def test_no_restart_without_a_launcher(s):
    assert not s.q.cmd("quit", "restart")["ok"]
    s.alive()


def test_quit_counts_what_does_not_come_back(s):
    """An app that was laid on the desktop by hand is lost when qoo ends: that is said first."""
    w = s.spawn_window(1, "foot")["id"]
    s.cmd("widget", w, "on")
    s.cmd("key", 1, "alt+shift+e")
    s.alive()
    assert "One window" in sheet(s)["rows"][0]["label"], sheet(s)
    s.cmd("key", 1, "Escape")


def test_who_locks_and_who_quits(s):
    """Whoever is at the main screen can lock it from Apps, as with the keys. Only admins can end it."""
    names = lambda who: {t["name"] for t in s.cmd("launcher", who, "open")["launcher"]["tiles"]}
    two = s.new_cursor("Alex")
    assert {"Lock screen", "Quit qoo"} <= names(two), names(two)
    s.cmd("launcher", two, "close")
    s.cmd("person", person(s, two), "admin", "off")
    assert "Lock screen" in names(two) and "Quit qoo" not in names(two), names(two)
    s.type(two, "lock")
    s.cmd("key", two, "Return")
    wait_for(lambda: s.cmd("locked")["locked"], "it to be locked")


test_who_locks_and_who_quits.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_settings_page_is_careful(s):
    """Nothing done on the settings page loses what was typed, or a desktop,
    or takes qoo down with it."""
    settings = lambda: s.cmd("settings")["settings"]
    # The desktop I am looking at is removed while I am kept off the one its
    # windows go to: the page goes with it (and qoo does not).
    robin = s.new_cursor("Robin")
    s.cmd("person", person(s, 1), "admin", "off")
    s.cmd("desktop-open", "HEADLESS-1", 1, 1, "off")
    s.cmd("desktop", 1, 2)
    s.cmd("sheet", 1, "settings", "general")
    s.cmd("sheet", robin, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2", robin, part="tail")
    s.alive()
    s.cmd("person", person(s, 1), "admin", "on")
    s.cmd("cursor-remove", robin)
    s.cmd("desktop", 1, 1)
    s.cmd("launcher", 1, "close")
    # Delete, in a box, is not "remove this desktop".
    count = len(desktop_names(s))
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "Wrok")
    s.cmd("key", 1, "Delete")
    assert len(desktop_names(s)) == count
    # A click somewhere else keeps what was typed; Escape does not.
    s.cmd("click", 1, 5, 880)
    assert desktop_names(s)[1] == "Wrok" and s.cmd("launcher", 1)["launcher"] is None
    s.cmd("sheet", 1, "settings", "desktops")
    click_row(s, "desk-HEADLESS-1-2")
    s.type(1, "!")
    s.cmd("key", 1, "Escape")
    assert desktop_names(s)[1] == "Wrok"
    # Plain http is for this machine, by address and not by likeness.
    s.cmd("sheet", 1, "settings", "agents")
    for url in ("http://127.example.com", "http://127.0.0.1.evil.example", "http://10.0.0.1"):
        click_row(s, "new-server")
        for _ in range(40):
            s.cmd("key", 1, "BackSpace")
        s.type(1, url + "\n")
        click_row(s, "add-install")
        assert "Not added" in sheet_row(s, "note")["label"], url
    s.cmd("key", 1, "Escape")
    # A setting is one line of the file, whatever is in it, and has a name.
    s.cmd("set", "terminal", text="foot -T x\nmod = super")
    with open(os.path.join(s.dir, ".config", "qoo", "settings")) as f:
        lines = f.read().splitlines()
    assert "terminal = foot -T x mod = super" in lines and not [l for l in lines if l.startswith("mod")], lines
    assert s.q.cmd("set", "termnial", "kitty")["ok"] is False
    # It stays where it was opened when the pointer goes to another screen.
    s.cmd("output-add", "900x600")
    s.cmd("move", 1, 400, 300)
    s.cmd("sheet", 1, "settings", "general")
    was = {k: sheet(s)[k] for k in ("x", "y", "width", "height")}
    s.cmd("move", 1, 1700, 300)
    time.sleep(1.8)
    assert {k: sheet(s)[k] for k in was} == was
    s.alive()


def test_pictures_of_a_turned_screen(s):
    """On a screen that is turned, a picture is the way up it is seen."""
    import base64, io
    from PIL import Image
    s.cmd("output", "HEADLESS-1", "transform", 90)
    size = s.outputs()["HEADLESS-1"]
    win = s.spawn_window(1, "foot")
    time.sleep(0.5)
    win = s.windows()[win["id"]]
    path = s.screenshot("turned")
    shot = s.cmd("shot", "screen", "HEADLESS-1")
    part = s.cmd("shot", "window", win["id"])
    with Image.open(path) as theirs, Image.open(io.BytesIO(base64.b64decode(shot["png"]))) as mine, \
            Image.open(io.BytesIO(base64.b64decode(part["png"]))) as window:
        theirs, mine, window = (i.convert("RGB") for i in (theirs, mine, window))
        assert mine.size == (size["width"], size["height"]) == (900, 1600), (mine.size, size)
        assert window.size == (win["width"], win["height"])
        for spot in ((20, 12), (win["x"] + 30, win["y"] + 12), (450, 1500), (880, 20)):
            assert mine.getpixel(spot) == theirs.getpixel(spot), spot
        assert window.getpixel((30, 12)) == mine.getpixel((win["x"] + 30, win["y"] + 12))
    s.alive()


def test_a_picture_is_of_one_screen(s):
    """What comes, goes and moves on another screen, or in a list where nobody can see it,
    makes no picture old: an agent that acts by what it saw is not sent to look again and
    again for nothing. What does change there does."""
    from PIL import ImageChops
    a, b = "HEADLESS-1", s.cmd("output-add", "1280x720")["name"]  # (from x=1600)
    s.cmd("move", 1, 1900, 200)
    app = Told(s, 1)
    window = app.new("on-b")
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    mine = Told(s, cid, agent=agent)
    agent.cmd("move", cid, 300, 200)
    here = mine.new("on-a")
    w = s.windows()[here]
    assert w["output"] == a and s.windows()[window]["output"] == b, s.windows()
    spot = w["x"] + 100, w["y"] + 100
    look = lambda screen: agent.cmd("shot", "screen", screen)
    good = lambda frame: agent.raw(f"guard frame={frame} scroll-at {cid} {spot[0]} {spot[1]} 0")
    body = lambda shot: shot_image(shot).crop((0, 40, 1280, 720))

    def on_b(what, *steps):
        """Pictures of B are old by that, one after the other; and those of A are not."""
        for n, step in enumerate(steps):
            time.sleep(0.4)
            s.cmd("move", 1, 2500, 650)
            first, other = look(a), look(b)
            step()
            time.sleep(0.3)
            assert good(first["frame"])["ok"], (what, n)
            told = agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0")
            assert refused(told, "stale_ref") and told["about"] == "frame", (what, n, told)
            assert ImageChops.difference(body(other), body(look(b))).getbbox(), (what, n)
        agent.cmd("move", cid, *spot)

    on_b("a launcher", lambda: s.cmd("launcher", 1, "open"), lambda: s.cmd("launcher", 1, "close"))
    # What somebody types into theirs is not in it, and makes none of it old.
    s.cmd("launcher", 1, "open")
    time.sleep(0.4)
    other, menu = look(b), s.cmd("launcher", 1)["launcher"]
    s.cmd("type", 1, "zzzz no such")
    time.sleep(0.3)
    assert s.cmd("launcher", 1)["launcher"]["height"] < menu["height"]
    assert not ImageChops.difference(body(other), body(look(b))).getbbox()
    told = agent.raw(f"guard frame={other['frame']} scroll-at {cid} {menu['x'] - 60} {menu['y']} 0")
    assert told["ok"], (menu, told)
    s.cmd("launcher", 1, "close")
    on_b("settings", lambda: s.cmd("sheet", 1, "settings"), lambda: s.cmd("sheet", 1, "close"))
    x, y = s.windows()[window]["x"], s.windows()[window]["y"]
    term = s.terminal(1, os.path.join(s.dir, "x"))["id"]
    t = s.windows()[term]
    assert t["output"] == b, t
    on_b("a window", lambda: s.cmd("drag", 1, t["x"] + 60, t["y"] + 14, t["x"] + 120, t["y"] + 60),
         lambda: s.cmd("minimize", term), lambda: s.cmd("focus", 1, term), lambda: s.cmd("send", term, "desktop", 2),
         lambda: s.cmd("send", term, "desktop", 1), lambda: app.do("hide", "on-b"), lambda: app.new("another"))
    on_b("a panel", lambda: app.do("panel", "bar", "overlay"), lambda: app.do("size", "bar", 300, 200))
    # What goes on where nobody looks is in no picture: not of that screen either.
    for app_, name, where in ((app, "another", b), (mine, "on-a", a)):
        out_of = titled(s, name)["id"]
        s.cmd("send", out_of, "desktop", 3)
        time.sleep(0.4)
        frame = look(where)["frame"]
        app_.do("size", name, 250, 190)
        wait_for(lambda: s.windows()[out_of]["width"] < 270, "it to be smaller")
        x, y = (2500, 650) if where == b else spot
        assert agent.raw(f"guard frame={frame} scroll-at {cid} {x} {y} 0")["ok"], name
        s.cmd("send", out_of, "desktop", 1)
        time.sleep(0.4)
        told = agent.raw(f"guard frame={frame} scroll-at {cid} {x} {y} 0")
        assert refused(told, "stale_ref"), (name, told)
    # Also of one that was over the edge, and on both.
    edge = mine.new("edge")
    mine.do("size", "edge", 1000, 200)
    e = s.windows()[edge]
    s.cmd("key", 1, "alt", "down")
    s.cmd("drag", 1, e["x"] + 60, e["y"] + 60, 760, 460)
    s.cmd("key", 1, "alt", "up")
    e = s.windows()[edge]
    assert e["output"] == a and e["x"] + e["width"] > 1610, e
    assert agent.cmd("desktop", cid, 2)["ok"]
    s.cmd("send", edge, "desktop", 2)
    time.sleep(0.3)
    assert agent.cmd("desktop", cid, 1)["ok"]
    agent.cmd("move", cid, *spot)
    time.sleep(0.4)
    first, other = look(a), look(b)
    mine.do("size", "edge", 260, 200)
    wait_for(lambda: s.windows()[edge]["width"] < 280, "it to be smaller")
    assert good(first["frame"])["ok"], "of its own"
    assert agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0")["ok"], "of the next"
    agent.cmd("move", cid, *spot)
    # From here to there, both are others.
    first, other = look(a), look(b)
    s.cmd("send", term, "screen", a)
    time.sleep(0.4)
    assert refused(good(first["frame"]), "stale_ref")
    assert refused(agent.raw(f"guard frame={other['frame']} scroll-at {cid} 2500 650 0"), "stale_ref")
    # Its own menu, that was not there when it looked at the other screen: a click would only
    # put that away.
    s.cmd("minimize", term)
    time.sleep(0.4)
    first = look(a)
    agent.cmd("move", cid, 2500, 600)
    agent.cmd("launcher", cid, "open")
    told = agent.raw(f"guard frame={first['frame']} click {cid} {spot[0]} {spot[1]}")
    assert refused(told, "stale_ref") and told["about"] == "frame" and agent.cmd("me")["launcher"], told
    agent.cmd("launcher", cid, "close")
    s.alive()


def test_a_part_of_a_picture(s):
    """A picture of one window is that part of the picture of the screen, whichever way the
    screen is turned and however big things are on it; also with something in front of it
    that is not for whoever asks."""
    from PIL import ImageChops
    out = "HEADLESS-1"
    s.cmd("move", 1, 20, 880)
    under, over = (s.terminal(1, os.path.join(s.dir, name))["id"] for name in ("under", "over"))
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    level(s, cid, "window", over, "box")
    for turned in ("normal", 90, 180, 270, "flipped", "flipped-90", "flipped-180", "flipped-270"):
        for scale in (1, 1.5):
            s.cmd("output", out, "transform", turned)
            s.cmd("output", out, "scale", scale)
            # (One reaches out of the other to the right and below, and then to the left and above.)
            low, high = (120, 180), (20, 80)
            for window, (x, y) in ((over, low if scale == 1 else high), (under, high if scale == 1 else low)):
                s.cmd("focus", 1, window)
                put(s, window, x, y)
            s.cmd("focus", 1, over)
            time.sleep(0.4)
            whole, part = agent.cmd("shot", "screen", out), agent.cmd("shot", "window", under)
            all_of_it, piece = shot_image(whole), shot_image(part)
            assert abs(whole["scale"] - scale) < 0.01 and piece.size == (part["width"], part["height"]), (turned, scale)
            x, y = (int((part[k] - whole[k]) * whole["scale"]) for k in "xy")
            same = all_of_it.crop((x, y, x + piece.width, y + piece.height))
            assert not ImageChops.difference(piece, same).getbbox(), (turned, scale)
            grey = sum(n for n, color in piece.getcolors(1 << 20) if color == (0x33, 0x38, 0x45))
            assert 0.1 < grey / (piece.width * piece.height) < 0.95, (turned, scale, grey)
    s.alive()


def test_a_window_an_agent_had_is_let_go(s):
    """A screen goes, and with it the desktop out of sight where an agent was
    typing. Its window moves away from it, and no longer has its colour."""
    s.cmd("desktop", 1, 3)
    own = s.terminal(1, os.path.join(s.dir, "own"))["id"]  # (in use when it is back)
    s.cmd("tile", own, "right")
    s.cmd("desktop", 1, 1)
    s.cmd("output-add", "1280x720", "SIDE")
    side = s.outputs()["SIDE"]
    s.cmd("move", 1, side["x"] + 500, 300)
    win = s.terminal(1, os.path.join(s.dir, "w"))["id"]
    s.cmd("send", win, "desktop", 3)
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    lent = share["cursor"]
    s.cmd("focus", lent, "none")
    s.cmd("move", lent, side["x"] + 300, 300)
    s.cmd("desktop", lent, 3)
    s.cmd("focus", lent, win)
    assert s.cursors()[lent]["focus"] == win, s.cursors()[lent]
    s.cmd("move", 1, 700, 850)
    s.cmd("output-remove", "SIDE")
    assert s.cursors()[lent]["focus"] != win
    s.cmd("unshare", share["id"])
    assert lent not in s.cursors()
    home = s.windows()[win]
    s.cmd("overview", 1, "on")  # (which draws it in small)
    s.alive()
    s.cmd("overview", 1, "off")
    assert home["desktop"] == 3
    s.cmd("desktop", 1, 3)
    assert s.cursors()[1]["focus"] == own
    box = s.windows()[win]
    assert box["visible"]
    wait_for(lambda: near(s.pixel("let-go", box["x"] + 1, box["y"] + 100),
                          (69, 71, 82), 12), "a frame that is nobody's")


def test_a_desktop_is_closed_while_an_agent_types_in_it(s):
    """An agent on one screen has the keys of a window on another. When that
    desktop is closed to it, they do not go there any more."""
    out = os.path.join(s.dir, "far")
    win = s.terminal(1, out)["id"]
    s.cmd("output-add", "1280x720", "SIDE")
    side = s.outputs()["SIDE"]
    share = s.cmd("share", "new", "windows=all", "bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("focus", lent, win)["ok"]
    assert agent.cmd("move", lent, side["x"] + 300, 300)["ok"]
    assert agent.cmd("type", lent, text="open\n")["ok"]
    expect_file(out, "open\n")
    where = s.cursors()[lent]
    assert (where["output"], where["focus"]) == ("SIDE", win), where
    home = s.windows()[win]
    s.cmd("desktop-open", home["output"], home["desktop"], lent, "off")
    assert s.cursors()[lent]["focus"] != win, s.cursors()[lent]
    agent.cmd("type", lent, text="closed\n")
    s.cmd("focus", 1, win)
    s.type(1, "mine\n")
    expect_file(out, "open\nmine\n")


def test_a_screen_goes_from_under_an_agent(s):
    """An agent is on a desktop out of sight, of a screen that is unplugged. Its
    pointer was kept to that screen, and is not from then on: neither when the
    next one is plugged in, nor on a desktop of another one."""
    home = screen_name(s)
    for n in range(3):
        s.cmd("output-add", "1280x720", "SIDE")
        s.cmd("output-add", "1024x768", "THIRD")
        # Somebody with a screen of their own is on one of its desktops, too.
        who = s.cmd("person", "new", text=f"Alex {n}")["person"]["id"]
        s.cmd("person", who, "level", "nothing")
        s.cmd("person", who, "desktop", "SIDE", 2, "use")
        alex = Own(s, f"Alex {n}", home=True)
        assert not s.q.cmd("desktop", alex.cursor, "screen", home, 1)["ok"]
        alex.cmd("desktop", "screen", "SIDE", 2)
        alex.cmd("move", 300, 300)
        assert s.cursors()[alex.cursor]["output"] == "SIDE", s.cursors()
        share, agent = lend(s, f"agent {n}")
        s.cmd("move", share["cursor"], s.outputs()["SIDE"]["x"] + 300, 300)
        s.cmd("desktop", share["cursor"], 3)
        # (What the others show is not for it: it goes from one that is out of
        # sight to another.)
        for name in (home, "THIRD"):
            level(s, share["cursor"], "desktop", name, 1, "nothing")
        s.cmd("move", share["cursor"], s.outputs()["SIDE"]["x"] + 310, 310)
        at = s.cursors()[share["cursor"]]
        assert (at["output"], at["desktop"], at["here"]) == ("SIDE", 3, False), at
        s.cmd("output-remove", "SIDE")
        at = s.cursors()[share["cursor"]]
        assert at["output"] in (home, "THIRD") and at["desktop"] != 1 and not at["here"], at
        s.cmd("output-add", "800x600", "OTHER")
        for x in (100, 900, 1700, 2500):
            s.q.cmd("move", share["cursor"], x, 200)
        s.cmd("output-remove", "THIRD")
        s.cmd("output-remove", "OTHER")
        assert s.cursors()[share["cursor"]]["output"] == home
        s.cmd("unshare", share["id"])
        s.cmd("audience", alex.id, "end")
        s.alive()


def test_monitor_sleep_is_a_choice(s):
    out = screen_name(s)
    sleeping = lambda: s.outputs()[out].get("sleeping", False)
    s.cmd("sheet", 1, "settings", "general")
    assert sheet_row(s, "sleep_after")["pick"] == "Off"
    time.sleep(0.6)
    assert not sleeping()
    for minutes in (30, 10, 5):
        pick(s, "sleep_after", f"{minutes} min")
        assert s.cmd("settings")["settings"]["sleep_after"] == str(minutes)
    wait_for(sleeping, "the monitor to sleep")
    pick(s, "sleep_after", "Off")
    assert not sleeping()
    s.cmd("sheet", 1, "close")
    s.cmd("move", 1, 400, 300)
    app = Told(s, 1)
    win = app.new("film")
    app.do("awake", "film")
    side = s.cmd("output-add", "900x600")["name"]
    s.cmd("set", "sleep_after", 5)
    wait_for(lambda: s.outputs()[side].get("sleeping"), "the other monitor to sleep")
    assert not sleeping()
    cover = app.new("cover")
    s.cmd("fullscreen", cover, "on")
    wait_for(sleeping, "the film to be covered")
    s.cmd("fullscreen", cover, "off")
    s.cmd("minimize", cover)
    s.cmd("set", "sleep_after", 5)
    time.sleep(0.7)
    assert not sleeping()
    s.cmd("minimize", win)
    wait_for(sleeping, "the film to be out of sight")
    s.cmd("output", side, "off")
    assert not s.outputs()[side]["enabled"] and sleeping()
    assert not s.q.cmd("output", out, "off")["ok"]
    s.cmd("set", "sleep_after", 0)
    assert not sleeping() and not s.outputs()[side]["enabled"]
    s.cmd("output", side, "on")
    s.cmd("set", "sleep_after", 5)
    wait_for(lambda: sleeping() and s.outputs()[side].get("sleeping"), "both to sleep")
    s.cmd("output-remove", side)
    assert list(s.outputs()) == [out] and sleeping()
    s.cmd("output", out, "on")
    assert not sleeping()


test_monitor_sleep_is_a_choice.config = "fullscreen = window\n"
test_monitor_sleep_is_a_choice.env = {"QOO_TEST_SLEEP_MS": "400"}


def refusing_monitor(made):
    """With the busy file present, refuse a frame and record each try."""
    busy, told = os.path.join(made, "busy"), os.path.join(made, "told")
    with open(os.path.join(made, "refuse.c"), "w") as f:
        f.write(r"""#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
bool wlr_scene_output_commit(void *output, const void *options) {
	static bool (*real)(void *, const void *);
	if (!real) real = dlsym(RTLD_NEXT, "wlr_scene_output_commit");
	bool refused = !access(getenv("BUSY"), F_OK);
	FILE *told = fopen(getenv("TOLD"), "a");
	fputs(refused ? "refused\n" : "shown\n", told);
	fclose(told);
	return !refused && real(output, options);
}
""")
    library = os.path.join(made, "refuse.so")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", library, os.path.join(made, "refuse.c"), "-ldl"], check=True)

    def lines():
        with open(told) as f:
            return f.read().split()
    return busy, lines, {
        "LD_PRELOAD": library, "BUSY": busy, "TOLD": told,
        "ASAN_OPTIONS": os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"}


def test_a_picture_the_monitor_refuses(s):
    """A monitor that is busy for a moment still gets the last thing that changed."""
    busy, lines, env = refusing_monitor(s.dir)
    q = Session(s.name + "-busy", env=env)
    try:
        window = q.spawn_window(1, "foot -w 300x200")["id"]
        time.sleep(0.5)
        open(busy, "w").close()
        q.cmd("place", window, 1100, 600)
        wait_for(lambda: lines()[-1] == "refused", "the monitor to refuse")
        time.sleep(0.1)
        os.unlink(busy)
        wait_for(lambda: lines()[-1] == "shown", "what changed to be seen", timeout=2)
        # One that refuses for good is left in peace after a while...
        if time.time() % 60 > 55:
            time.sleep(60.2 - time.time() % 60)  # (the clock in the bar is something new, too)
        before = len(lines())
        open(busy, "w").close()
        q.cmd("place", window, 100, 100)
        time.sleep(3)
        tries = lines()[before:]
        assert 5 < len(tries) < 20 and set(tries) == {"refused"}, tries
        time.sleep(1)
        assert len(lines()) == before + len(tries), lines()[before:]
        # ...and has everything when it is back.
        os.unlink(busy)
        q.cmd("place", window, 140, 100)
        wait_for(lambda: lines()[-1] == "shown", "the screen to be back", timeout=2)
        q.alive()
    finally:
        q.close()


def test_pictures_for_a_monitor(s):
    """What a monitor shows is drawn in ordinary memory, and the graphics card is given it
    whole: to read there, as for all that one can see through, takes very long. A screen
    that is on no monitor has nothing on the card."""
    made = tempfile.mkdtemp(prefix="qoo-card-")
    library, told, full = (os.path.join(made, name) for name in ("card.so", "told", "full"))
    flags = subprocess.run(["pkg-config", "--cflags", "wlroots-0.19", "libdrm"],
                           capture_output=True, text=True, check=True).stdout.split()
    subprocess.run(["cc", "-g", "-Wall", "-shared", "-fPIC", "-DWLR_USE_UNSTABLE", *flags, "-o", library,
                    os.path.join(ROOT, "tests", "card.c"), "-ldl"], check=True)
    said = lambda: read(told).splitlines()
    shown = lambda: [line for line in said() if line in ("same", "differs", "none")]
    there = lambda: sum(line.startswith("made") for line in said()) - said().count("gone")

    def next_shown(do):
        before = len(shown())
        do()
        return wait_for(lambda: shown()[before:], "the monitor to show it")
    q = Session(s.name + "-card", env={
        "LD_PRELOAD": library, "TOLD": told, "FULL": full,
        "ASAN_OPTIONS": os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"})
    try:
        window = q.spawn_window(1, "foot -w 300x200")["id"]
        for x in (100, 400, 700):
            next_shown(lambda: q.cmd("place", window, x, 200))
        next_shown(lambda: q.cmd("launcher", 1, "open"))
        next_shown(lambda: q.cmd("launcher", 1, "close"))
        next_shown(lambda: q.cmd("overview", 1, "on"))
        next_shown(lambda: q.cmd("overview", 1, "off"))
        # Whoever looks at it from elsewhere has the same.
        q.screenshot("card")
        q.cmd("shot", "screen", "HEADLESS-1")
        assert set(shown()) == {"same"} and "read" not in said(), said()
        assert {line for line in said() if line.startswith("made")} == {"made 1600x900"}, said()
        assert 1 <= there() <= 4, said()
        # Screens that are on no monitor.
        before = len([line for line in said() if line.startswith("made")])
        alex = Own(q, "Alex", "1000x700")
        assert alex.picture().size == (1000, 700)
        q.cmd("output-add", "900x600")
        next_shown(lambda: q.cmd("place", window, 300, 300))
        assert not [line for line in said() if line in ("made 1000x700", "made 900x600")], said()
        assert len([line for line in said() if line.startswith("made")]) <= max(before, 4), said()
        # Another size: the ones from before go.
        next_shown(lambda: q.cmd("output", "HEADLESS-1", "mode", "1200x800"))
        next_shown(lambda: q.cmd("place", window, 320, 300))
        assert "made 1200x800" in said() and there() <= 4, said()
        # No room on the card for a while.
        open(full, "w").close()
        next_shown(lambda: q.cmd("output", "HEADLESS-1", "mode", "1100x700"))
        assert shown()[-1] == "none", said()
        q.screenshot("card-full")
        os.unlink(full)
        assert next_shown(lambda: q.cmd("place", window, 340, 300))[-1] == "same", said()
        assert "differs" not in said() and "read" not in said(), said()
        q.alive()
        q.cmd("quit")
        assert q.proc.wait(timeout=10) == 0
    finally:
        q.close()


def test_waking_a_monitor(s):
    """A key or button wakes without a press or a release at the app.
    The lock can still hear the first letter of the password."""
    out = screen_name(s)
    sleeping = lambda: s.outputs()[out].get("sleeping", False)
    wire = Wire(os.path.join(s.runtime, "wayland-0"))
    wire.mouse()
    wire.keyboard()
    wire.move(500, 350)
    assert wire.sync()
    app = Told(s, 1)
    win = app.new("paper")
    box = s.windows()[win]["content"]
    wire.move(box["x"] + 60, box["y"] + 60)
    assert wire.sync()
    s.cmd("set", "sleep_after", 5)
    for kind, send in (("key", lambda down: wire.key(30, down)), ("button", wire.button)):
        wait_for(sleeping, "the monitor to sleep")
        assert not s.cmd("locked")["locked"]
        app.listen()
        for i in range(2):
            send(1)
            send(0)
            assert wire.sync() and not sleeping()
            time.sleep(0.1)
            assert app.heard(kind) == [f"{kind} paper down", f"{kind} paper up"] * i
    wait_for(sleeping, "the monitor to sleep again")
    wire.move(450, 300)
    assert wire.sync() and not sleeping()
    s.cmd("lock")
    wait_for(sleeping, "the locked screen to sleep")
    for code in (30, 28):  # a, Return
        wire.key(code, 1)
        wire.key(code, 0)
    assert wire.sync() and not sleeping()
    wait_for(lambda: not s.cmd("locked")["locked"], "the first key to count")
    wire.line.close()


test_waking_a_monitor.env = {"QOO_TEST_SLEEP_MS": "650", "QOO_TEST_LOCAL_INPUT": "1",
                             "QOO_LOCK_PASSWORD": "a"}


def test_watching_a_sleeping_screen(s):
    """Each connection holds the main monitor until that viewer goes."""
    out = screen_name(s)
    sleeping = lambda: s.outputs()[out].get("sleeping", False)
    wait_for(sleeping, "the monitor to sleep")
    wire = Wire(os.path.join(s.runtime, "wayland-0"))
    wire.mouse()
    wire.move(200, 250)
    assert wire.sync() and sleeping()  # a virtual mouse alone cannot wake it
    wire.line.close()
    # Make the source before wayvnc can wake this output via its transient seat.
    wire = Wire(os.path.join(s.runtime, "wayland-0"), "qoo-viewer-" + os.urandom(12).hex())
    manager = wire.bind("ext_output_image_capture_source_manager_v1", 1)
    output = wire.bind("wl_output", 1)
    wire.say(manager, 0, "II", wire.id(), output)
    assert wire.sync() and sleeping(), wire.errors
    wire.line.close()
    app = Told(s, 1)
    win = app.new("page")
    box = s.windows()[win]["content"]
    spot = box["x"] + 60, box["y"] + 60
    app.do("spot", "page", 40, 40, 40, 40, "abc123")
    door, port = the_door(s)
    one = Browser(port, "screen=main")
    first = one.viewer()
    wait_for(lambda: first.frame()[0](*spot) == (0xab, 0xc1, 0x23), "the main screen")
    assert not sleeping()
    other = Browser(port, "screen=main")
    second = other.viewer()
    wait_for(lambda: second.frame()[0](*spot) == (0xab, 0xc1, 0x23), "the second viewer")
    one.close()
    time.sleep(0.8)
    assert not sleeping()
    other.close()
    wait_for(sleeping, "the last viewer to leave")
    viewer = s.vnc_server(5927, "-t", "-o", out)
    wait_for(lambda: viewer.frame()[0](*spot) == (0xab, 0xc1, 0x23), "the standalone screen")
    time.sleep(0.8)
    assert not sleeping()
    viewer.close()
    wait_for(sleeping, "the standalone viewer to leave")


test_watching_a_sleeping_screen.env = {"QOO_TEST_SLEEP_MS": "450"}
test_watching_a_sleeping_screen.settings = "sleep_after=5\n"


def test_an_own_screen_while_the_monitor_sleeps(s):
    """The same desktop is still there for an Own viewer and for a program
    asking for fresh pictures when the monitor stops displaying it."""
    out = screen_name(s)
    before = s.outputs()[out]
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    w = app.new("paper")
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "1600x900")
    alex.cmd("move", 1300, 750)
    wait_for(lambda: s.outputs()[out].get("sleeping"), "the monitor to sleep")
    now = s.outputs()[out]
    assert now["enabled"] and all(now[k] == before[k] for k in ("x", "y", "width", "height", "desktop"))
    assert s.windows()[w]["visible"]
    app.do("frames", "paper", "993366", 60)
    wait_for(lambda: len(app.heard("painted")) == 60, "60 frames on the same desktop")
    assert alex.pixel(*alex.spot("paper", 60, 60)) == (0x99, 0x33, 0x66)
    app.do("spot", "paper", 40, 40, 40, 40, "abcdef")
    assert shot_image(s.cmd("shot", "window", w)).getpixel((60, 60)) == (0xab, 0xcd, 0xef)
    assert s.outputs()[out]["sleeping"]

    s.cmd("audience", alex.id, "end")
    app.do("frames", "paper", "887766", 5)
    assert not app.heard("painted")  # no viewer, the app waits
    share, agent = lend(s, "helper")
    wait_for(lambda: len(app.heard("painted")) == 5, "an outstanding frame request")
    agent.cmd("move", 500, 350)
    movie = Told(s, share["cursor"], agent=agent)
    win = movie.new("movie")
    agent.cmd("move", 1400, 800)
    movie.do("frames", "movie", "336699", 60)
    wait_for(lambda: len(movie.heard("painted")) == 60, "60 frames for the agent")
    assert shot_image(agent.cmd("shot", "window", win)).getpixel((60, 60)) == (0x33, 0x66, 0x99)
    assert s.outputs()[out]["sleeping"]


test_an_own_screen_while_the_monitor_sleeps.env = {"QOO_TEST_SLEEP_MS": "800"}
test_an_own_screen_while_the_monitor_sleeps.settings = "sleep_after=5\n"


def test_the_only_screen_stays_on(s):
    """A program that arranges screens cannot leave none of them on."""
    ran = subprocess.run(["wlr-randr", "--output", "HEADLESS-1", "--off"], env=s.env,
                         capture_output=True, text=True, timeout=10)
    assert s.outputs()["HEADLESS-1"]["enabled"], ran
    s.cmd("output-add", "1280x720")
    subprocess.run(["wlr-randr", "--output", "HEADLESS-1", "--off"], env=s.env,
                   check=True, timeout=10)
    assert not s.outputs()["HEADLESS-1"]["enabled"]
    subprocess.run(["wlr-randr", "--output", "HEADLESS-2", "--off"], env=s.env,
                   capture_output=True, timeout=10)
    assert s.outputs()["HEADLESS-2"]["enabled"]


def test_a_desktop_paints_between_pictures(s):
    """An app out of sight gets its next frame even if nobody has asked for
    a picture. Each picture shows what it has drawn since the last one."""
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    agent.cmd("desktop", cid, 2)
    agent.cmd("move", cid, 600, 400)
    app = Told(s, cid, agent=agent)
    w = app.new("film")
    agent.cmd("move", cid, 1400, 800)

    def play(client, title):
        # Drawing again as soon as the compositor allows must not turn into
        # a busy loop. This output runs at 60 Hz.
        start = time.monotonic()
        client.do("frames", title, "993366", 60)
        wait_for(lambda: len(client.heard("painted")) >= 60, "60 frames out of sight")
        elapsed = time.monotonic() - start
        assert elapsed >= 0.8, elapsed
        time.sleep(1)
        assert len(client.heard("painted")) == 60

    play(app, "film")
    picture = lambda: shot_image(agent.cmd("shot", "window", w))
    assert picture().getpixel((60, 60)) == (0x99, 0x33, 0x66)
    app.do("spot", "film", 40, 40, 40, 40, "abcdef")
    app.do("spot", "film", 120, 40, 40, 40, "102030")
    now = picture()
    assert now.getpixel((60, 60)) == (0xab, 0xcd, 0xef)
    assert now.getpixel((140, 60)) == (0x10, 0x20, 0x30)
    assert now.getpixel((220, 60)) == (0x99, 0x33, 0x66)
    # The same clock for a screen of somebody's own without a viewer.
    alex = Own(s, "Alex")
    alex.cmd("desktop", 3)
    other = Told(s, alex.cursor)
    other.new("short")
    play(other, "short")
    assert desktops_of(s, "current") == 1


def test_a_picture_of_a_desktop_by_itself(s):
    """Two agents work on desktops out of sight, and a person on the screen. What one of
    them does makes nobody else's picture out of date, unless something comes to be
    there, or goes from there."""
    s.cmd("move", 1, 300, 300)
    s.cmd("desktop-name", "HEADLESS-1", 4, text="Far away")  # (wider than a number, in the bar)
    (one, first), (two, second) = lend(s, "one"), lend(s, "two")
    at = {first: one["cursor"], second: two["cursor"]}
    for desktop, agent in ((2, first), (3, second)):
        agent.cmd("desktop", at[agent], desktop)
        agent.cmd("move", at[agent], 900, 500)

    def opened(agent, cursor, title):
        before = set(s.windows())
        assert agent.cmd("spawn", cursor, text=f"foot -T {title} -W 30x8 -e cat")["ok"]
        new = wait_for(lambda: set(s.windows()) - before, title).pop()
        time.sleep(0.3)
        return new
    look = lambda agent: agent.cmd("shot", "cursor", at[agent])["frame"]
    press = lambda agent, frame, y: agent.raw(f"guard frame={frame} click {at[agent]} {1300 if y > 30 else 2} {y}")
    good = lambda agent, frame: press(agent, frame, 700)["ok"]
    bar = lambda agent, frame: press(agent, frame, 14)["ok"]  # (beside the first button)
    a = opened(first, at[first], "a")
    opened(second, at[second], "aside")
    frame = look(first)
    assert ".d2-" in frame, frame
    # The other one opens its launcher and a window, moves that and closes it; and so
    # does the person.
    for agent, cursor in ((second, at[second]), (s, 1)):
        agent.cmd("launcher", cursor, "open")
        agent.cmd("launcher", cursor, "close")
        w = opened(agent, cursor, "w")
        agent.cmd("tile", w, "left")
        agent.cmd("minimize", w)
        agent.cmd("focus", cursor, w)
        agent.cmd("close", w)
        wait_for(lambda: w not in s.windows(), "it to be closed")
        time.sleep(0.2)
        assert good(first, frame) and bar(first, frame), (agent is s, frame, look(first))
    # Something comes to it, from another one out of sight and from the screen; and goes.
    for agent, cursor in ((second, at[second]), (s, 1)):
        w = opened(agent, cursor, "w")
        frame, theirs = look(first), look(second)
        s.cmd("send", w, "desktop", 2)
        assert not good(first, frame) and good(second, theirs) == (agent is s)
        frame, theirs = look(first), look(second)
        s.cmd("send", w, "desktop", 3)
        assert not good(first, frame) and not good(second, theirs)
        s.cmd("close", w)
        wait_for(lambda: w not in s.windows(), "it to be closed")
    # Its own, as ever.
    for change in (lambda: first.cmd("tile", a, "left"), lambda: first.cmd("minimize", a),
                   lambda: first.cmd("focus", at[first], a), lambda: first.cmd("launcher", at[first], "open")):
        time.sleep(0.4)  # (until its program has done what it was last asked)
        frame = look(first)
        assert good(first, frame)
        frame = look(first)
        change()
        assert not good(first, frame), frame
    first.cmd("launcher", at[first], "close")
    # And on the screen, to somebody who is there: nothing of the others' is. (That one
    # of them is elsewhere for a while is only said in the bar.)
    three, third = lend(s, "three")
    at[third] = three["cursor"]
    third.cmd("move", at[third], 1300, 700)
    time.sleep(0.4)
    seen, frame = look(third), look(first)
    assert ".d" not in seen, seen
    w = opened(second, at[second], "w")
    second.cmd("tile", w, "right")
    second.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "it to be closed")
    time.sleep(0.2)
    assert good(third, seen) and bar(third, seen) and good(first, frame), (seen, look(third), frame, look(first))
    second.cmd("desktop", at[second], 4)
    time.sleep(0.2)
    assert good(third, seen) and good(first, frame), (seen, look(third), frame, look(first))
    told = press(third, seen, 14)
    assert refused(told, "stale_ref") and not told["dispatched"] and "in the bar" in told["error"], told
    second.cmd("desktop", at[second], 3)
    # What there is to press in the bar is somewhere else, or is something else: a
    # window that nobody sees goes from one to the other, a desktop has a longer name.
    # That is nothing to a click on anything else.
    b, c = opened(first, at[first], "b"), opened(second, at[second], "c")
    first.cmd("minimize", a)
    time.sleep(0.4)
    seen, frame, theirs = look(third), look(first), look(second)
    s.cmd("send", a, "desktop", 3)
    time.sleep(0.2)
    assert [bar(third, seen), bar(first, frame), bar(second, theirs)] == [True, False, False]
    told = first.raw(f"guard frame={frame} drag {at[first]} 1300 700 2 14")  # (nor is it let go of there)
    assert refused(told, "stale_ref") and "in the bar" in told["error"], told
    assert good(third, seen) and good(first, frame) and good(second, theirs)
    s.cmd("send", a, "desktop", 2)
    for change, same in ((lambda: s.cmd("cursor-color", 1, "#123456"), True),  # (how it looks is another matter)
                         (lambda: s.cmd("desktop-name", "HEADLESS-1", 1, text="A name that is longer"), False),
                         (lambda: s.cmd("desktop-add", "HEADLESS-1"), False),
                         (lambda: s.cmd("desktop", 1, 4), False), (lambda: s.cmd("desktop", 1, 1), False)):
        time.sleep(0.4)
        frame = look(first)
        change()
        time.sleep(0.4)
        assert good(first, frame) and bar(first, frame) == same, (frame, look(first))
    # The numbers are not used again: not for one that is put away, and is back.
    first.cmd("desktop", at[first], 4)
    frame = look(first)
    first.cmd("desktop", at[first], 5)  # (nothing is on either)
    first.cmd("desktop", at[first], 4)
    assert not good(first, frame) and good(first, look(first))
    # Its screen is as big as it was no more, with nothing on it that has to move.
    frame = look(first)
    s.cmd("output", "HEADLESS-1", "scale", 1.25)
    time.sleep(0.3)
    assert not good(first, frame)
    s.alive()


def test_a_picture_from_a_moment_ago(s):
    """What an agent presses is what was in its picture, also when that has changed in the
    same moment, on the screen beside it, or because its pointer came there."""
    s.cmd("move", 1, 700, 500)
    out = "HEADLESS-1"
    for n, name in ((2, "Work"), (3, "Work")):
        s.cmd("desktop-name", out, n, text=name)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    look = lambda: agent.cmd("shot", "cursor", cid)["frame"]
    stale = lambda told, about, begun=False: refused(told, "stale_ref") and (told["about"], told["dispatched"]) == (about, begun)
    where = lambda: s.cursors()[cid].get("desktop", 1)

    def button(kind, number):
        time.sleep(0.3)
        it = next(i for i in s.cmd("panel")["items"] if (i["kind"], i["id"]) == (kind, number))
        return f"{it['x'] + it['width'] // 2} {it['y'] + it['height'] // 2}"

    # The desktops get other numbers before anything is drawn of that; or they do, and
    # it looks as it did.
    at = button("desktop", 2)
    frame = look()
    told = at_once(s, share, f"desktop-add {out} 1 Inserted", f"guard frame={frame} click {cid} {at}")
    assert stale(told, "bar"), told
    s.cmd("desktop-remove", out, 2)
    at = button("desktop", 2)
    frame = look()
    told = at_once(s, share, f"desktop-remove {out} 2", f"desktop-add {out} 2 Work",
                   f"guard frame={frame} click {cid} {at}")
    assert stale(told, "bar"), told
    assert button("desktop", 2) == at
    # A window that is put away goes to another desktop, and its button to another bar.
    app = Told(s, 1)
    w = app.new("away")
    s.cmd("minimize", w)
    at = button("window", w)
    frame = look()
    told = at_once(s, share, f"send {w} desktop 2", f"guard frame={frame} click {cid} {at}")
    assert refused(told, "stale_ref") and s.windows()[w]["minimized"], told

    # The bar comes out from the edge as the pointer gets there: it was not in the picture.
    full = app.new("full")
    s.cmd("window-open", full, cid, "on")
    s.cmd("fullscreen", full, "on")
    time.sleep(0.4)
    assert agent.cmd("desktop", cid, s.windows()[full]["desktop"])["ok"]
    agent.cmd("move", cid, 700, 400)
    time.sleep(0.3)
    frame = look()
    told = agent.raw(f"guard frame={frame} click {cid} 20 0")
    assert stale(told, "frame", True) and not agent.cmd("me")["launcher"], told
    frame = look()
    assert agent.raw(f"guard frame={frame} click {cid} 20 10")["ok"] and agent.cmd("me")["launcher"]
    agent.cmd("launcher", cid, "close")
    frame = look()  # (to go away from there is not to be taken for something new)
    assert agent.raw(f"guard frame={frame} click {cid} 700 400")["ok"]
    s.cmd("fullscreen", full, "off")

    # A picture is good for its own screen. What is over the edge of one is on the other.
    second = s.cmd("output-add", "800x600")["name"]
    box = next(o for o in s.cmd("outputs")["outputs"] if o["name"] == second)
    x, y = box["x"] + 400, box["y"] + 300
    s.cmd("desktop", 1, 1)
    agent.cmd("desktop", cid, 1)
    time.sleep(0.4)
    shot = lambda name: agent.cmd("shot", "screen", name)["frame"]
    first, other = shot(out), shot(second)
    told = agent.raw(f"guard frame={first} click {cid} {x} {y}")
    assert stale(told, "frame") and "another screen" in told["error"], told
    assert agent.raw(f"guard frame={other} click {cid} {x} {y}")["ok"]
    agent.cmd("move", cid, 700, 400)
    s.cmd("move", 1, 700, 500)
    over = s.terminal(1, os.path.join(s.dir, "over.txt"))["id"]
    w = s.windows()[over]
    s.cmd("drag", 1, w["x"] + 60, w["y"] + 10, box["x"] - 60, 300)
    w = s.windows()[over]
    assert w["output"] == out and w["x"] < box["x"] < w["x"] + w["width"], (w, box)
    time.sleep(0.4)
    other = shot(second)
    s.cmd("close", over)
    wait_for(lambda: over not in s.windows(), "it to be closed")
    assert stale(agent.raw(f"guard frame={other} click {cid} {x} {y}"), "frame")

    # And where its keys go is said together with the name for that.
    agent.cmd("focus", cid, "none")
    assert agent.cmd("me")["keys_to"] == "nothing"
    mine = Told(s, cid, agent=agent).new("mine")
    me = agent.cmd("me")
    assert (me["keys_to"], me["cursor"]["focus"]) == ("window", mine), me
    agent.cmd("launcher", cid, "open")
    assert agent.cmd("me")["keys_to"] == "launcher"
    assert stale(agent.raw(f"guard focus={me['focus_ref']} type {cid} x"), "focus")
    s.alive()


def test_an_agent_whose_desktop_goes(s):
    """An agent is kept to one desktop, and that desktop is removed. It has
    nowhere to be then: it is not let in anywhere else."""
    secret = os.path.join(s.dir, "secret")
    win = s.terminal(1, secret)
    share = s.cmd("share", "new", text="bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("desktop", lent, 2)["ok"]
    before = set(s.windows())
    assert agent.cmd("spawn", lent, text="sh -c 'sleep 1; exec foot'")["ok"]
    for n in (1, 3, 4):
        s.cmd("desktop-open", "HEADLESS-1", n, lent, "off")
    s.cmd("desktop-remove", "HEADLESS-1", 2)
    # (What it started opens its window all the same, but not in its hands.)
    wait_for(lambda: set(s.windows()) - before, "the agent's late window")
    time.sleep(0.1)
    assert not s.cursors()[lent]["focus"], s.cursors()[lent]
    for words in (("shot", "cursor", lent), ("type", lent, "x"),
                  ("click", lent, win["x"] + 60, win["y"] + 80)):
        reply = agent.cmd(*words)
        assert not reply["ok"] and reply["code"] in ("away", "denied"), (words, reply)
    assert agent.cmd("windows")["windows"] == []
    assert read(secret) == ""
    # Many of them can be kept off a desktop, not just the first few.
    kept = []
    for i in range(12):
        kept.append(s.cmd("share", "new", text=f"bot {i}")["share"]["cursor"])
        s.cmd("desktop-open", "HEADLESS-1", 2, kept[-1], "off")
    assert set(kept) <= set(s.cmd("desktops")["screens"][0]["closed"][1])


def test_an_agents_programs_leave_the_keys_alone(s):
    """A program that takes the keyboard (a launcher) and was started by an
    agent out of sight gets that agent's keys, never the person's."""
    kept = os.path.join(s.dir, "kept")
    s.terminal(1, kept)
    share = s.cmd("share", "new", text="bot")["share"]
    lent = share["cursor"]
    agent = qooctl.Qoo(s.env["QOO_SOCKET"])
    assert agent.cmd("as", share["token"])["ok"]
    assert agent.cmd("desktop", lent, 2)["ok"]
    # (It comes back each time it is closed.)
    again = "for i in $(seq 40); do fuzzel; sleep 0.05; done"
    assert agent.cmd("spawn", lent, text=again)["ok"]
    time.sleep(1)
    s.type(1, "mine\n")
    expect_file(kept, "mine\n")
    s.cmd("unshare", share["id"])
    time.sleep(0.5)
    s.type(1, "still mine\n")
    expect_file(kept, "mine\nstill mine\n")
    s.alive()


def test_an_agent_uses_only_its_own_windows(s):
    """A lent cursor clicks, types and scrolls in the windows it opened. A
    person's it sees, and nothing it tries on one does anything."""
    text = os.path.join(s.dir, "mine")
    mine = s.terminal(1, text)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert share["windows"] == "own"
    seen = {w["id"]: w for w in agent.cmd("windows")["windows"]}
    assert seen[mine]["usable"] is False and "usable" not in s.windows()[mine]
    before = s.windows()[mine]
    c = before["content"]
    x, y = c["x"] + 60, c["y"] + 60

    def refused(*words, **more):
        reply = agent.raw(" ".join(str(w) for w in words) + (" " + more["text"] if more else ""))
        assert reply["ok"] is False and reply["code"] == "denied" and reply["dispatched"] is False, (words, reply)

    for words in (("focus", cid, mine), ("close", mine), ("minimize", mine), ("tile", mine, "left"),
                  ("fullscreen", mine), ("pin", mine, "top"), ("send", mine, "desktop", 2),
                  ("click", cid, x, y), ("drag", cid, x, y, x + 50, y + 50), ("scroll-at", cid, x, y, 3)):
        refused(*words)
    agent.cmd("move", cid, x, y)
    refused("button", cid, "left")
    refused("scroll", cid, 3)
    refused("type", cid, text="hello")
    # (Its title bar is no different; and the bar's button for it does nothing.)
    refused("click", cid, before["x"] + 60, before["y"] + 10)
    at = panel_item(s, "window", mine)
    for button in ("left", "middle", "right"):
        agent.cmd("move", cid, *at)
        agent.raw(f"button {cid} {button}")
    # Nor does somebody at the desk put it in there without opening it.
    assert s.q.raw(f"focus {cid} {mine}")["ok"] is False
    # Its own keys and shortcuts: none of them take it there.
    agent.raw(f"key {cid} alt+tab")
    agent.raw(f"key {cid} alt+q")
    time.sleep(0.4)
    after = s.windows()[mine]
    assert after == before, (before, after)
    assert s.cursors()[cid]["focus"] != mine and s.cursors()[1]["focus"] == mine

    # One of its own is as it always was; the two do not mix.
    its_text = os.path.join(s.dir, "its")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text=f"foot -T its -e sh -c 'cat > {its_text}'")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    assert s.windows()[its]["started_by"] == "claude"
    assert {w["id"]: w for w in agent.cmd("windows")["windows"]}[its]["usable"] is True
    wait_for(lambda: s.cursors()[cid]["focus"] == its, "it to be in its window")
    agent.cmd("type", cid, text="abc\n")
    s.type(1, "xyz\n")
    expect_file(its_text, "abc\n")
    expect_file(text, "xyz\n")
    agent.raw(f"key {cid} alt+tab")
    time.sleep(0.3)
    assert s.cursors()[cid]["focus"] == its
    # Among several, Tab passes over what is not its; and when one closes, the
    # next of its own has its keys.
    s.spawn_window(1, "foot -T between")
    assert agent.cmd("spawn", cid, text="foot -T its-too")["ok"]
    too = wait_for(lambda: [w["id"] for w in s.windows().values() if w["title"] == "its-too"], "its second")[0]
    wait_for(lambda: s.cursors()[cid]["focus"] == too, "it to be in its second")
    for expected in (its, too, its, too):
        agent.cmd("key", cid, "alt+tab")
        assert s.cursors()[cid]["focus"] == expected
    assert agent.cmd("close", too)["ok"]
    wait_for(lambda: too not in s.windows(), "its second to close")
    assert s.cursors()[cid]["focus"] == its
    # A person may use the agent's.
    s.click_window(1, its)
    wait_for(lambda: s.cursors()[1]["focus"] == its, "the person to be in it")

    # The question a person is asked says so.
    assert agent.cmd("close", its)["ok"]
    wait_for(lambda: its not in s.windows(), "it to close")
    s.alive()


def test_a_window_is_opened_to_an_agent(s):
    """One window can be opened to one agent or to every one, and closed again:
    what an agent is doing in it then stops at once."""
    text = os.path.join(s.dir, "mine")
    mine = s.terminal(1, text)["id"]
    other = s.spawn_window(1, "foot -T other")["id"]
    s.cmd("move", 1, 1500, 850)
    one, agent = lend(s, "one")
    two, second = lend(s, "two")
    a, b = one["cursor"], two["cursor"]
    usable = lambda who: {w["id"] for w in who.cmd("windows")["windows"] if w["usable"]}
    assert usable(agent) == usable(second) == set()
    s.cmd("window-open", mine, a, "on")
    assert s.windows()[mine]["open_to"] == [a] and usable(agent) == {mine} and usable(second) == set()
    assert "open_to" not in {w["id"]: w for w in agent.cmd("windows")["windows"]}[mine]
    assert agent.cmd("focus", a, mine)["ok"]
    assert second.raw(f"focus {b} {mine}")["code"] == "denied"
    agent.cmd("type", a, text="abc\n")
    expect_file(text, "abc\n")

    # Taken back while it types: the rest goes nowhere.
    s.cmd("window-open", mine, a, "off")
    assert s.cursors()[a]["focus"] is None or s.cursors()[a]["focus"] != mine
    assert agent.raw(f"type {a} more")["code"] == "denied"
    s.type(1, "")
    time.sleep(0.3)
    assert read(text) == "abc\n" and "open_to" not in s.windows()[mine]

    # Every agent, and whoever comes later.
    s.cmd("window-open", mine, "all", "on")
    assert s.windows()[mine]["open_to"] == "all"
    assert usable(agent) == usable(second) == {mine}
    three, third = lend(s, "three")
    assert usable(third) == {mine}
    s.cmd("window-open", mine, "all", "off")
    assert usable(agent) == usable(second) == usable(third) == set()

    # What one was given ends with its loan: the next has the same cursor
    # number, and nothing else of it.
    s.cmd("window-open", other, a, "on")
    s.cmd("unshare", one["id"])
    again, agent = lend(s, "one")
    assert again["cursor"] == a and usable(agent) == set() and "open_to" not in s.windows()[other]

    # Nobody does it for themselves, and only for agents.
    assert agent.raw(f"window-open {mine} all on")["ok"] is False
    assert agent.raw(f"share-windows {again['id']} all")["ok"] is False
    assert agent.raw(f"desktop-use {screen_name(s)} 1 all on")["ok"] is False
    assert usable(agent) == set()
    for wrong in (f"window-open {mine} 1 on", f"window-open {mine} all perhaps", "window-open 999 all on"):
        assert s.q.raw(wrong)["ok"] is False, wrong
    s.alive()


def test_a_desktop_is_opened_to_agents(s):
    """Whatever window is on a desktop can be opened, to one agent or all. A
    window that leaves it is not theirs any more."""
    out = screen_name(s)
    typed = os.path.join(s.dir, "typed")
    mine = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "one")
    _, second = lend(s, "two")
    cid = share["cursor"]
    usable = lambda who: {w["id"] for w in who.cmd("windows")["windows"] if w["usable"]}
    let = lambda: next(d for d in s.cmd("desktops")["screens"] if d["output"] == out)["open_to"]
    s.cmd("desktop-use", out, 1, cid, "on")
    assert let()[:2] == [[cid], []] and usable(agent) == {mine} and usable(second) == set()
    later = s.spawn_window(1, "foot -T later")["id"]
    assert usable(agent) == {mine, later}
    assert agent.cmd("focus", cid, mine)["ok"]

    # One that is on every desktop is on none in particular. (And a key that
    # comes right behind that does not get there.)
    s.q.file.write(f"pin {mine} desktops\nkey {cid} x\nkey {cid} Return\n".encode())
    s.q.file.flush()
    assert all(json.loads(s.q.file.readline())["ok"] for _ in range(3))
    wait_for(lambda: s.cursors()[cid]["focus"] != mine, "it to be let go")
    s.cmd("focus", 1, mine)
    s.type(1, "me\n")
    expect_file(typed, "me\n")
    s.cmd("move", 1, 1500, 850)
    assert usable(agent) == {later}
    s.cmd("pin", mine, "desktops")
    assert usable(agent) == {mine, later}

    # Moved to another desktop, by its owner, with the agent in it.
    assert agent.cmd("focus", cid, mine)["ok"]
    s.cmd("send", mine, "desktop", 2)
    wait_for(lambda: s.cursors()[cid]["focus"] != mine, "it to be let go")
    assert mine not in usable(agent)

    # It stays with the desktop, whatever its number; and with a window that
    # has gone full screen (which has a desktop to itself then).
    s.cmd("desktop-add", out)
    s.cmd("fullscreen", later)
    wait_for(lambda: s.windows()[later]["fullscreen"], "it to be full screen")
    assert later in usable(agent) and later not in usable(second)
    s.cmd("fullscreen", later)
    wait_for(lambda: not s.windows()[later]["fullscreen"], "it to be a window again")

    # For every agent, kept for the next time; for one, not.
    s.cmd("desktop-use", out, 1, "all", "on")
    assert usable(second) >= {later} and let()[0] == "all"
    assert s.cmd("settings")["settings"][f"desktop_access.{out}"].startswith("*=")
    s.cmd("desktop-use", out, 1, "all", "off")
    assert usable(second) == set() and "*=" not in s.cmd("settings")["settings"].get(f"desktop_access.{out}", "")
    s.alive()


def test_an_agent_may_use_every_window(s):
    """For a loan, or for all to come, as it used to be."""
    mine = s.spawn_window(1, "foot -T mine")["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "old", "hand")
    assert share["windows"] == "all" and share["label"] == "old hand"
    assert agent.cmd("focus", share["cursor"], mine)["ok"]
    s.cmd("share-windows", share["id"], "own")
    assert s.cursors()[share["cursor"]]["focus"] != mine
    assert agent.raw(f"focus {share['cursor']} {mine}")["code"] == "denied"
    s.cmd("share-windows", share["id"], "all")
    assert agent.cmd("focus", share["cursor"], mine)["ok"]
    s.cmd("set", "agent.windows", "all")
    assert lend(s, "new")[0]["windows"] == "all"
    assert lend(s, "windows=own", "newer")[0]["windows"] == "own"
    s.cmd("set", "agent.windows")
    assert lend(s, "newest")[0]["windows"] == "own"
    assert s.q.raw("share new windows=some x")["ok"] is False

    # A person's own cursor, lent: whose click it is cannot be told.
    lent = s.cmd("share", 1, "helper")["share"]
    assert lent["windows"] == "all"
    assert s.q.raw(f"share-windows {lent['id']} own")["ok"] is False
    s.alive()


def test_window_permissions_stay_under_the_keys(s):
    """Changing permissions checks what is under every pointer. A pointer
    that has not moved must not choose what the next Enter will do."""
    admin = Own(s, "Admin", "390x844")
    s.cmd("person", admin.who, "admin", "on")
    alex = Own(s, "Alex")
    w = s.spawn_window(alex.cursor, "foot -T report")["id"]
    c = admin.cursor
    s.cmd("sheet", c, "window", w)
    full = sheet_row(s, "fullscreen", c)
    admin.cmd("move", full["x"] + 50, full["y"] + 20)

    def selected():
        menu = sheet(s, c)
        return menu["rows"][menu["selected"]]["id"] if menu["selected"] >= 0 else None

    target = f"who-{alex.who}"
    for _ in range(30):
        if selected() == target:
            break
        admin.cmd("key", "Down")
    assert selected() == target
    admin.cmd("key", "Right")
    admin.cmd("key", "Return")
    assert sheet_row(s, target, c)["said"] and selected() == target, selected()
    admin.cmd("key", "Return")
    assert selected() == target and sheet_row(s, target, c)["cells"][0]["on"]


def test_everyone_switches_show_their_start(s):
    """With different permissions below, each switch for Everyone still shows
    which way pressing it will go. Reset brings those starting values back."""
    alex = Own(s, "Alex")
    kim = Own(s, "Kim")
    s.cmd("person", kim.who, "level", "see")
    w = s.spawn_window(1, "foot -T notes")["id"]

    def chosen():
        return {c["name"] for c in sheet_row(s, "who-everyone")["cells"] if c["on"]}

    for which, args in (("window", [w]), ("desktop", [screen_name(s), 1])):
        s.cmd("sheet", 1, which, *args)
        row = sheet_row(s, "who-everyone")
        assert not row["said"] and row["value"] and "tail" not in row
        usual = may("use+move", window=which == "window")
        assert chosen() == usual, row
        press(s, "who-everyone", "move")
        assert chosen() == usual - {"move"} and sheet_row(s, "who-everyone")["said"]
        reset(s, "who-everyone")
        assert chosen() == usual and not sheet_row(s, "who-everyone")["said"]
        assert sheet_row(s, f"who-{kim.who}")["pick"] == "see"
        assert sheet_row(s, f"who-{alex.who}")["pick"] != "see"


def test_the_menus_open_windows_to_agents(s):
    """A right click on a window, or on a desktop, says which agents can use
    it, and changes that."""
    out = screen_name(s)
    mine = s.spawn_window(1, "foot -T mine")["id"]
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("cursor-name", cid, "Claude")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text="foot -T its")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    row = f"who-{person(s, cid)}"
    s.cmd("sheet", 1, "window", mine)
    assert (sheet_row(s, row)["pick"], sheet_row(s, row)["said"]) == ("see", False) and sheet_row(s, row)["agent"]
    assert "tail" not in sheet_row(s, row)
    s.screenshot("window")
    pick(s, row, "use")
    wait_for(lambda: usable() == {mine, its}, "it to be opened")
    assert (sheet_row(s, row)["pick"], sheet_row(s, row)["said"]) == ("use", True)
    reset(s, row)
    wait_for(lambda: usable() == {its}, "it to be closed")
    pick(s, "who-everyone", "all")
    wait_for(lambda: usable() == {mine, its}, "it to be open to all")
    assert sheet_row(s, row)["pick"] == "all" and "everyone" in sheet_row(s, row)["value"]
    pick(s, row, "see")  # (what is said of one comes before what is said of all)
    wait_for(lambda: usable() == {its}, "it to be closed to that one")
    reset(s, row)
    wait_for(lambda: usable() == {mine, its}, "that to be taken back")
    reset(s, "who-everyone")
    wait_for(lambda: usable() == {its}, "it to be closed again")
    s.cmd("sheet", 1, "window", its)
    now = sheet_row(s, row)
    assert now["pick"] == "all" and not now["said"] and "opened" in now["value"], now
    s.cmd("sheet", 1, "desktop", out, 1)
    s.screenshot("desktop")
    pick(s, row, "use")
    wait_for(lambda: usable() == {mine, its}, "the desktop to be opened")
    # Open to it twice over: taking one away leaves the other, and it says so.
    s.cmd("window-open", mine, cid, "on")
    s.cmd("sheet", 1, "window", mine)
    now = sheet_row(s, row)
    assert now["said"] and now["value"] == ""
    reset(s, row)
    now = wait_for(lambda: (lambda r: r if r["value"] else None)(sheet_row(s, row)), "the reason")
    assert now["pick"] == "use" and not now["said"] and "desktop" in now["value"], now
    assert usable() == {mine, its}
    s.cmd("sheet", 1, "desktop", out, 1)
    reset(s, row)
    wait_for(lambda: usable() == {its}, "the desktop to be closed")
    # And the same about the agent: everywhere, and on each desktop.
    s.cmd("sheet", 1, "qooer", cid)
    s.screenshot("qooer")
    pick(s, "level", "all")
    wait_for(lambda: usable() == {mine, its}, "every window to be its")
    pick(s, "desk-1", "box")
    wait_for(lambda: usable() == set(), "but none on this desktop, not the one it opened either")
    reset(s, "desk-1")
    wait_for(lambda: usable() == {mine, its}, "every window again")
    s.cmd("sheet", 1, "close")

    # Its own menu, on its own window, has no such choice.
    s.cmd("share-windows", share["id"], "own")
    w = s.windows()[its]
    agent.cmd("move", cid, w["x"] + 60, w["y"] + 10)
    assert agent.cmd("button", cid, "right")["ok"]
    rows = wait_for(lambda: (sheet(s, cid) or {}).get("rows"), f"its menu: {s.windows()} {s.cursors()[cid]}")
    assert not [r["id"] for r in rows if r["id"].startswith("who-")], rows
    s.cmd("sheet", cid, "close")
    qooers(s, "new")
    s.screenshot("qooers")
    now = lambda: s.cmd("settings")["settings"]
    for kept in ("all", "use", "see+move", "own", "nothing+open"):
        switch(s, "agents-", kept)
        assert (now()["agent.windows"], now()["agent.control"]) == (kept, "on"), (kept, now())
    # One of the two it needs, or there would be nothing for it: with the last of them off
    # the other is on. Only to look is a loan of its own.
    row = sheet_row(s, "agents-open")
    assert not row["enabled"] and "See" in row["value"]
    assert chosen_of(s, "agents-") == {"open"}
    switch(s, "agents-", "see")
    assert sheet_row(s, "agents-open")["enabled"]
    assert now()["agent.control"] == "off"
    click_row(s, "agents-see")
    assert chosen_of(s, "agents-") == {"open"} and now()["agent.control"] == "on"
    switch(s, "agents-", "own")
    assert (now()["agent.windows"], now()["agent.control"]) == ("own", "on")
    for kept in ("see", "nothing", "box+open", "see+type+close"):
        switch(s, "new-", kept)
        assert set(s.cmd("person", "new", text=f"New {kept}")["person"]["can"]) == may(kept), kept
    assert now()["people.level"] == "see+type+close"
    s.alive()


def test_an_agents_dialogs_are_its_own(s):
    """What belongs to a window goes with it, and a guess from an app's name
    gives an agent nothing."""
    mine = s.spawn_window(1, "mousepad")["id"]
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("move", cid, 900, 500)
    s.cmd("window-open", mine, cid, "on")
    assert agent.cmd("focus", cid, mine)["ok"]
    known = set(s.windows())
    agent.cmd("key", cid, "ctrl+o")
    dialog = wait_for(lambda: set(s.windows()) - known, "the dialog").pop()
    usable = lambda: {w["id"] for w in agent.cmd("windows")["windows"] if w["usable"]}
    assert dialog in usable()
    s.cmd("window-open", mine, cid, "off")
    assert usable() == set()
    s.cmd("key", 1, "Escape")
    s.alive()


def test_an_agents_programs_have_a_door_of_their_own(s):
    """What a lent cursor starts can show windows, and that is all: it finds
    no pictures, no keyboard to type with, no list of windows, no bar to put
    over things and no control socket, and it is the agent's whatever it says."""
    s.spawn_window(1, "foot -T private")
    share, agent = lend(s, "claude")
    cid, seen = share["cursor"], os.path.join(s.dir, "seen")
    look = (f"sh -c 'wayland-info > {seen}.globals; grim {seen}.png 2> {seen}.grim; env > {seen}.env; "
            f"wlr-randr > {seen}.randr 2>&1; wtype hello 2> {seen}.wtype; echo done > {seen}.done'")
    assert agent.cmd("spawn", cid, text=look)["ok"]
    wait_for(lambda: os.path.exists(seen + ".done"), "it to have looked")
    found = set(re.findall(r"interface: '(\w+)'", read(seen + ".globals")))
    assert {"wl_compositor", "xdg_wm_base", "wl_seat", "wl_shm", "wl_output"} <= found, found
    assert not [g for g in found if re.search("capture|screencopy|virtual|toplevel|layer|"
                                              "output_manager|transient|inhibit|lock|qoo", g)], found
    assert not os.path.exists(seen + ".png") and read(seen + ".grim")
    assert "QOO_SOCKET" not in read(seen + ".env") and "-agent-" in read(seen + ".env")
    door = re.search("WAYLAND_DISPLAY=(.*)", read(seen + ".env")).group(1)
    assert os.stat(door).st_mode & 0o777 == 0o600
    # (Everybody else finds what they did before.)
    assert "zwlr_screencopy_manager_v1" in s.run("wayland-info")
    s.screenshot("others-can")

    # It says it is the person's, and that nobody started it: it is the
    # agent's all the same.
    before = set(s.windows())
    assert agent.cmd("spawn", cid, text="setsid -f env -u XDG_ACTIVATION_TOKEN -u DESKTOP_STARTUP_ID QOO_CURSOR=1 foot -T notes")["ok"]
    one = wait_for(lambda: set(s.windows()) - before, "its window").pop()
    assert s.windows()[one]["started_by"] == "claude"
    assert s.cursors()[cid]["focus"] == one and s.cursors()[1]["focus"] != one
    assert "started_by" not in s.windows()[s.cursors()[1]["focus"]]
    s.screenshot("title")

    # Ending the loan closes its door. The person can keep using its windows.
    still = os.path.join(s.dir, "still")
    assert agent.cmd("spawn", cid, text=f"foot -T second -e sh -c 'while :; do date +%N > {still}; sleep 0.1; done'")["ok"]
    two = wait_for(lambda: set(s.windows()) - before - {one}, "the second window").pop()
    s.cmd("unshare", share["id"])
    assert not os.path.exists(door)
    time.sleep(1)
    assert {one, two} <= set(s.windows())
    s.cmd("close", one)
    wait_for(lambda: one not in s.windows(), "the first to close")
    time.sleep(5.5)
    assert two in s.windows()
    s.cmd("close", two)
    wait_for(lambda: two not in s.windows(), "the second to close")
    s.alive()

    # Its screenshot key does nothing; asked for, its programs are the
    # person's as they used to be.
    share, agent = lend(s, "apart=off", "old", "hand")
    assert share["programs"] == "open" and share["label"] == "old hand"
    assert agent.cmd("spawn", share["cursor"], text=f"sh -c 'env > {seen}.open; echo done >> {seen}.open'")["ok"]
    wait_for(lambda: os.path.exists(seen + ".open") and "done" in read(seen + ".open"), "it to have looked")
    assert "QOO_SOCKET=" in read(seen + ".open") and "WAYLAND_DISPLAY=wayland-0" in read(seen + ".open")
    assert s.q.cmd("share", "new", "apart=maybe", "x")["ok"] is False
    s.alive()


APART_TOOLS = os.path.join(tempfile.gettempdir(), f"qoo-tools-{os.getpid()}")


def play_docker():
    """Put a script in Docker's place, and qoo-apart beside it. It writes down
    what is asked of it; its container takes a while to be made (as long as
    the file "slow" says) and a while more to be ready; and what it is to run
    in there it runs here, behind the door it was given. Returns a function:
    the calls of a kind so far, each as a list of words."""
    tools = APART_TOOLS
    with open(os.path.join(tools, "docker"), "w") as f:
        f.write(f"""#!/bin/sh
said=$(for word; do printf '%s\\n' "$word"; done; echo ----)
printf '%s\\n' "$said" >> {tools}/log
case "$1" in
inspect) [ -e {tools}/up ] && echo true ;;
ps) case "$*" in *name=*) [ ! -e {tools}/up ] || echo it ;; esac ;;
run)
	sleep "$(cat {tools}/slow 2>/dev/null || echo 0)"
	for word; do case "$word" in *,dst=/qoo/wayland) echo "$word" > {tools}/door ;; esac; done
	touch {tools}/up
	(sleep 0.6; touch {tools}/ready) >/dev/null 2>&1 & ;;
exec)
	while [ "$1" != sh ] && [ "$1" != test ]; do shift; done
	[ "$1" = test ] && {{ [ -e {tools}/ready ]; exit; }}
	[ -e {tools}/ready ] || {{ echo too early; exit 1; }}
	WAYLAND_DISPLAY=$(sed 's/.*"src=\\([^"]*\\)".*/\\1/' {tools}/door) exec "$@" ;;
rm)
	[ ! -e {tools}/stuck ] || {{ rm {tools}/stuck; exit 1; }}
	rm -f {tools}/up {tools}/ready ;;
esac
""")
    with open(os.path.join(tools, "flock"), "w") as f:
        f.write(f"""#!/bin/sh
[ ! -e {tools}/no-lock ] || {{ rm {tools}/no-lock; exit 1; }}
exec {shutil.which("flock")} "$@"
""")
    shutil.copy(os.path.join(ROOT, "scripts", "qoo-apart"), tools)
    for name in ("docker", "flock"):
        os.chmod(os.path.join(tools, name), 0o755)
    log = os.path.join(tools, "log")

    def calls(*kinds):
        text = read(log) if os.path.exists(log) else ""
        found = [c.splitlines() for c in text.split("----\n") if c]
        return [c for c in found if c[0] in kinds and "test" not in c]
    return calls


def test_windowless_job_outlives_loan(s):
    """A job outside a container can finish after its cursor has gone."""
    share, agent = lend(s, "worker")
    cid = share["cursor"]
    assert share["programs"] == "door"
    job = os.path.join(s.dir, "job")
    command = (f"echo ready > {job}; for n in $(seq 100); do "
               f"if test -f {job}.go; then echo done >> {job}; exit 0; fi; sleep .1; done")
    assert agent.cmd("spawn", cid, text=command)["ok"]
    expect_file(job, "ready\n")
    s.cmd("unshare", share["id"])
    assert cid not in s.cursors() and not s.windows()
    open(job + ".go", "w").close()
    expect_file(job, "ready\ndone\n")


def test_an_agents_container(s):
    """What an agent's container is made with, and that nothing is started
    where there is none to be had."""
    apps = os.path.join(APART_TOOLS, "applications")
    os.makedirs(apps)
    for name, program in (("Inside", "qoo-app inside"), ("Outside", "foot")):
        with open(os.path.join(apps, name + ".desktop"), "w") as f:
            f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec={program}\n")
    share, agent = lend(s, "apart=on", "Claude: the big task")
    cid = share["cursor"]
    assert share["programs"] == "apart"
    folders = s.dir + "/.local/share/qoo/agents/"
    assert share["files"].startswith(folders + "loans/Claude-the-big-task-2"), share
    assert s.dir not in json.dumps(agent.cmd("me")), "it was told where the person's home is"

    # No Docker: refused, and its keys and its launcher start nothing either.
    before = set(s.windows())
    said = agent.cmd("spawn", cid, text="foot")
    assert (said["ok"], said["code"], said["dispatched"]) == (False, "denied", False), said
    assert agent.cmd("key", cid, "alt+Return")["ok"]
    time.sleep(0.7)
    assert set(s.windows()) == before

    calls = play_docker()
    command = "qoo-app inside 'two words' \"$HOME\""
    assert agent.cmd("spawn", cid, text=command)["ok"]
    ran = wait_for(lambda: calls("exec"), "it to be run")[0]
    assert ran[-3:] == ["sh", "-c", command.removeprefix("qoo-app ")], ran
    made, = calls("run")
    name = made[made.index("--name") + 1]
    assert re.fullmatch(r"qoo-agent-[0-9a-f]{8}-%d" % share["id"], name) and ran[-4] == name
    # It is given its door and its folder, and nothing else that is here.
    door, folder = [made[i + 1] for i, word in enumerate(made) if word == "--mount"]
    assert re.fullmatch(r'type=bind,"src=[^"]*/qoo-wayland-0-agent-[0-9a-f]{8}-\d+",dst=/qoo/wayland', door), door
    assert folder == f'type=bind,"src={share["files"]}",dst=/home/agent' and "-v" not in made
    assert os.stat(share["files"]).st_mode & 0o777 == 0o700
    for words in ("--network none", "--dns-search .", "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only"):
        assert words in " ".join(made), words
    given = [made[i + 1] for i, word in enumerate(made) if word == "-e"]
    assert not [g for g in given + ran if g.startswith("QOO_")], given

    # Its terminal is the one in there, and its launcher has what is there.
    assert agent.cmd("key", cid, "alt+Return")["ok"]
    wait_for(lambda: [c for c in calls("exec") if c[-1] == "foot"], "the terminal")
    assert len(calls("run")) == 1
    agent.cmd("launcher", cid, "open")
    assert s.cmd("launcher", cid)["launcher"]["results"] == ["Inside", "Terminal"]
    agent.cmd("launcher", cid, "close")
    s.cmd("launcher", 1, "open")
    assert "Outside" in s.cmd("launcher", 1)["launcher"]["results"]
    s.cmd("launcher", 1, "close")
    s.cmd("unshare", share["id"])
    for w in [w for w in s.windows().values() if "started_by" in w]:
        s.cmd("close", w["id"])
    wait_for(lambda: ["rm", "-f", name] in calls("rm"), "it to be ended")

    # A loan to the same name does not find what that one left, unless it is
    # given a folder by the person, and nobody can ask for one.
    again = lend(s, "Claude: the big task")[0]
    assert again["files"].startswith(folders + "loans/") and again["files"] != share["files"]
    assert lend(s, "folder=site", "x")[0]["files"] == folders + "site" == lend(s, "folder=site", "y")[0]["files"]
    for words in (("new", "folder=../x"), ("new", "folder=loans"), ("new", "folder=a/b"), ("new", "folder="),
                  ("ask", "folder=site")):
        assert s.q.cmd("share", *words, "z")["ok"] is False, words

    # Settings: in one or not, for the next loan.
    s.cmd("set", "agent.apart", "on")
    adapter = os.path.join(APART_TOOLS, "adapter")
    with open(adapter, "w") as f:
        f.write("#!/bin/sh\nprintf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    for now, programs, then in (("In a container", "apart", "As you"), ("As you", "door", "In a container")):
        assert sheet_row(s, "lend-apart")["pick"] == now
        words = sheet_row(s, "lend-summary")["label"]
        if programs == "apart":
            assert "loan’s folder" in words and "external network" in words and "run as you" not in words
        else:
            assert "run as you" in words and "loan’s folder" not in words
        assert lend(s, "one")[0]["programs"] == programs
        pick(s, "lend-apart", then)
        assert lend(s, "one")[0]["programs"] == programs  # (that was for one loan)
        click_row(s, "lend-keep")
    assert sheet_row(s, "lend-apart")["pick"] == "In a container"
    s.alive()
    shutil.rmtree(APART_TOOLS)


def test_an_agents_container_is_ended_once(s):
    """Making a container, starting things in it and ending it, all at once:
    windows outlive the loan, a launch that comes late takes nothing with it,
    and the last window takes the container with it, once."""
    os.makedirs(APART_TOOLS)
    calls = play_docker()
    slow = os.path.join(APART_TOOLS, "slow")
    with open(slow, "w") as f:
        f.write("0.7")
    titles = lambda: {w["title"]: w["id"] for w in s.windows().values()}
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    # Two at once: one container, and neither goes in before it is ready.
    # (The first is one program that opens a window, and another after it.)
    own = os.path.join(s.dir, "foot.sock")
    for command in (f"foot --server={own} & until [ -S {own} ]; do sleep 0.1; done; "
                    f"footclient -s {own} -T one; sleep 1; footclient -s {own} -T two", "foot -T other"):
        assert agent.cmd("spawn", cid, text=command)["ok"]
    wait_for(lambda: {"one", "other"} <= set(titles()), "both windows")
    made, = calls("run")
    name = made[made.index("--name") + 1]
    lock = os.path.join(s.runtime, name + ".lock")

    # A launch that has to wait, until the loan has ended.
    with open(lock) as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert agent.cmd("spawn", cid, text="foot -T late")["ok"]
        time.sleep(0.4)
        s.cmd("unshare", share["id"])
        time.sleep(0.2)
    time.sleep(1)
    assert set(titles()) == {"one", "other"} and not calls("rm") and len(calls("exec")) == 2
    # From one window to the next there is none for a moment: that is no end.
    s.cmd("close", titles()["other"])
    s.cmd("close", titles()["one"])
    wait_for(lambda: set(titles()) == {"two"}, "the next window")
    time.sleep(5.2)
    assert set(titles()) == {"two"} and not calls("rm")
    s.cmd("close", titles()["two"])
    wait_for(lambda: calls("rm"), "it to be ended")

    # The loan ends while the container is still being made. (And the first
    # try at a turn fails, and then the first at removing it: neither is left
    # at that, and it is not removed out of turn, before it is there.)
    with open(slow, "w") as f:
        f.write("1.5")
    share, agent = lend(s, "claude")
    assert agent.cmd("spawn", share["cursor"], text="foot")["ok"]
    wait_for(lambda: len(calls("run")) == 2, "it to be under way")
    for fault in ("no-lock", "stuck"):
        open(os.path.join(APART_TOOLS, fault), "w").close()
    s.cmd("unshare", share["id"])
    second = calls("run")[1]
    ended = ["rm", "-f", second[second.index("--name") + 1]]
    wait_for(lambda: len(calls("rm")) == 3, "that one to be ended")
    time.sleep(0.5)
    assert calls("rm") == [["rm", "-f", name], ended, ended]
    assert not os.path.exists(os.path.join(APART_TOOLS, "up")) and len(calls("exec")) == 2
    assert not [f for f in os.listdir(s.runtime) if "agent" in f], os.listdir(s.runtime)
    s.alive()
    shutil.rmtree(APART_TOOLS)


test_an_agents_container.env = test_an_agents_container_is_ended_once.env = {
    "PATH": APART_TOOLS + ":" + os.environ.get("PATH", "/usr/bin:/bin"), "XDG_DATA_DIRS": APART_TOOLS,
    "QOO_AGENT_APART": "on"}


def test_an_agents_full_screen_turns_no_screen(s):
    """An agent's window may fill a screen, on a desktop of its own: whoever
    is looking at that screen goes on seeing what they saw, and typing in it."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    mine = app.new("mine")
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    agent.cmd("move", cid, 1100, 500)
    program = Told(s, cid, agent=agent)
    its = program.new("its")
    s.cmd("focus", 1, mine)

    def undisturbed(what):
        time.sleep(0.4)
        w = s.windows()[its]
        assert w["fullscreen"] and w["desktop"] == 2 and not w["visible"], (what, w)
        assert desktops(s)[screen_name(s)][0] == 1 and s.cursors()[1]["focus"] == mine, what
        app.listen()
        program.listen()
        s.type(1, "ab")
        wait_for(lambda: len(app.heard("key")) == 4, "the keys")
        assert not program.heard("key"), what
        assert agent.cmd("fullscreen", its, "off")["ok"]
        wait_for(lambda: s.windows()[its]["visible"], "it to be back")
        s.cmd("focus", 1, mine)

    assert agent.cmd("fullscreen", its, "on")["ok"]
    undisturbed("asked for")
    agent.cmd("focus", cid, its)
    agent.cmd("key", cid, "alt+shift+f")
    undisturbed("by its keys")
    agent.cmd("focus", cid, "none")
    program.do("full", "its")
    undisturbed("by its program")

    # What it is in the middle of there goes on.
    agent.cmd("focus", cid, its)
    agent.cmd("fullscreen", its, "on")
    program.listen()
    assert agent.cmd("type", cid, text="abc")["ok"]
    wait_for(lambda: len(program.heard("key")) == 6, "its own keys")

    # A person who has it fill the screen sees it do so.
    s.cmd("fullscreen", its, "off")
    s.cmd("fullscreen", its, "on")
    wait_for(lambda: s.windows()[its]["visible"], "it to be shown")
    s.cmd("fullscreen", its, "off")

    # And so does whoever is in it, whoever asks: they go on typing in it.
    for ask in (lambda: program.do("full", "its"), lambda: agent.cmd("fullscreen", its, "on")):
        s.cmd("focus", 1, its)
        ask()
        wait_for(lambda: s.windows()[its]["fullscreen"] and s.windows()[its]["visible"], "it to be shown")
        assert s.cursors()[1]["focus"] == its
        s.cmd("fullscreen", its, "off")
    s.alive()


def test_an_agent_inherits_nothing_of_a_cursors(s):
    """The number of a cursor that has gone is given to the next one. What
    the first had started is no business of an agent that gets it."""
    out = screen_name(s)
    second = s.new_cursor("second")
    late, slow, plain = [Told(s, second) for _ in range(3)]
    token = late.token()
    slow.new("slow")
    slow.do("hide", "slow")
    wait_for(lambda: len(s.windows()) == 0, "it to be out of sight")
    slow.do("activate", "slow", slow.token())
    s.cmd("cursor-remove", second)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert cid == second
    agent.cmd("desktop", cid, 3)

    windows = [late.new("late", "-", token), plain.new("plain")]
    slow.do("show", "slow")
    windows.append(titled(s, "slow")["id"])
    time.sleep(0.2)
    assert usable(agent) == set()
    for each in windows:
        w = s.windows()[each]
        assert w["desktop"] == 1 and cid not in w["focused_by"] and "started_by" not in w, w
        assert "open_to" not in w and agent.raw(f"focus {cid} {each}")["code"] == "denied"

    # Nor is a panel of such a program's.
    s.cmd("desktop-use", out, 1, "all", "off")
    plain.do("panel", "bar", "top")
    bar = wait_for(lambda: [each for each in s.layers() if each["mapped"]], "the panel")[0]
    agent.cmd("desktop", cid, 1)
    assert agent.raw(f"click {cid} {bar['x'] + 50} {bar['y'] + 50}")["code"] == "denied"
    assert agent.raw(f"type {cid} x")["code"] == "denied" and not s.layers()[0]["typing"]
    s.alive()


def test_what_came_of_what_an_agent_started(s):
    """An agent that has started something can ask once which window came of it. It is
    told of the one that says so itself, if it may see that; and of anything else no
    more than that nothing is known, and no sooner."""
    s.cmd("move", 1, 300, 300)
    (one, agent), (two, other) = lend(s, "one"), lend(s, "two")
    cid = one["cursor"]
    agent.cmd("desktop", cid, 2)
    gone = lambda reply: refused(reply, "stale_ref") and not reply["dispatched"] and "window" not in reply
    looks = []  # (what is asked, and when it was answered)

    def ask(name, by=one):
        """Ask on a connection of its own: what comes back is in the list."""
        line, told = qooctl.Qoo(s.env["QOO_SOCKET"]), []
        assert line.raw("as " + by["token"])["ok"]

        def wait():
            told.append(line.raw(f"launched {by['cursor']} {name}"))
            told.append(time.monotonic())
        looks.append(threading.Thread(target=wait, daemon=True))
        looks[-1].start()
        return told

    def start(by=agent, cursor=None):
        """Something that opens no window: what it is called, and what it was handed."""
        to = tempfile.mktemp(prefix="token-", dir=s.dir)
        reply = by.cmd("spawn", cursor or cid, text=f"sh -c 'echo $XDG_ACTIVATION_TOKEN > {to}'")
        assert reply["ok"] and reply["pid"] > 0 and reply["state"] == "started", reply
        assert reply["expires_ms"] == 3 * reply["wait_ms"] == 9000, reply
        return reply["launch"], wait_for(lambda: read(to).strip(), "the token"), time.monotonic()

    # An app that has been running all along opens two of them, the later one first.
    app = Told(s, 1)
    app.new("first")
    (a, for_a, _), (b, for_b, _) = start(), start()
    told_a = ask(a)
    window = app.new("b", "-", for_b)
    assert agent.cmd("launched", cid, b) == {"ok": True, "launch": b, "state": "matched", "window": window}
    assert gone(agent.raw(f"launched {cid} {b}")) and not told_a  # (it is said once)
    window = app.new("a", "-", for_a)
    wait_for(lambda: len(told_a) == 2, "the answer")
    assert told_a[0] == {"ok": True, "launch": a, "state": "matched", "window": window}, told_a
    # Or it says so when the window is there already.
    a, token, _ = start()
    window = app.new("later")
    told = ask(a)
    app.do("activate", "later", token)
    wait_for(lambda: len(told) == 2, "the answer")
    assert told[0]["window"] == window and s.windows()[window]["desktop"] == 2, told

    # What is not known, or not for it to know, is all the same: one that opens nothing,
    # one that says nothing, a window that was there before, one that has gone again,
    # and one that is on a desktop by now that it is kept off.
    before = app.new("before")
    time.sleep(3.2)  # (from then on it is not one that has just opened)
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "off")
    asked = []
    for what in ("nothing", "silent", "before", "gone", "elsewhere"):
        name, token, when = start()
        if what == "silent":
            app.new("silent")
        elif what == "before":
            app.do("activate", "before", token)
        elif what == "gone":
            app.new("gone", "-", token)
            app.do("hide", "gone")
            app.do("show", "gone")  # (which is another one, that nobody asked for)
        elif what == "elsewhere":
            s.cmd("send", app.new("elsewhere", "-", token), "desktop", 3)
        asked.append((what, name, when, ask(name)))
    for what, name, when, told in asked:
        wait_for(lambda: len(told) == 2, f"the answer about {what}")
        assert told[0] == {"ok": True, "launch": name, "state": "unconfirmed"}, (what, told)
        assert 2.6 < told[1] - when < 4.5, (what, told[1] - when)
        assert gone(agent.raw(f"launched {cid} {name}")), what

    # Nor is it named to somebody who is let do less with it by then, or see less of it.
    for word in ("box", "nothing"):
        name, token, _ = start()
        window = app.new("secret", "-", token)
        level(s, cid, "window", window, word)
        reply = agent.raw(f"launched {cid} {name}")
        assert gone(reply), reply
        assert "secret" not in json.dumps(agent.cmd("windows")), word
        app.do("hide", "secret")

    # Whoever it is not of hears the same as when there is no such thing.
    s.cmd("desktop-open", "HEADLESS-1", 3, cid, "on")
    name, token, _ = start()
    answers = [other.raw(f"launched {two['cursor']} {name}"), other.raw(f"launched {two['cursor']} L1-2-3"),
               agent.raw(f"launched {cid} {name[:-1]}")]
    assert all(gone(answer) for answer in answers) and len({answer["error"] for answer in answers}) == 1, answers
    assert refused(other.raw(f"launched {cid} {name}"), "denied")
    assert not s.q.raw(f"launched {cid} {name}")["ok"]
    # A pause ends it, and so does a lock: also when that is over again.
    told = ask(name)
    s.cmd("share-pause", one["id"], "on")
    wait_for(lambda: len(told) == 2, "the answer")
    assert refused(told[0], "paused"), told
    s.cmd("share-pause", one["id"], "off")
    app.new("paused", "-", token)
    assert gone(agent.raw(f"launched {cid} {name}"))

    # There is no end of what it can start, but of what it can ask about. That is its own
    # doing, and nobody else's; and it passes.
    names = [agent.cmd("spawn", cid, text="true") for _ in range(17)]
    assert all(reply["launch"] for reply in names[:16]) and len({r["launch"] for r in names[:16]}) == 16
    assert names[16]["ok"] and names[16]["launch"] is None and names[16]["tracking"] == "unavailable", names[16]
    assert other.cmd("spawn", two["cursor"], text="true")["launch"]
    time.sleep(9.2)
    assert agent.cmd("spawn", cid, text="true")["launch"]
    assert gone(agent.raw(f"launched {cid} {names[1]['launch']}"))
    # (Nor does what a pause has put an end to take up any room.)
    assert [agent.cmd("spawn", cid, text="true")["launch"] for _ in range(16)][15] is None
    s.cmd("share-pause", one["id"], "on")
    s.cmd("share-pause", one["id"], "off")
    # Nor is there anything to ask about when it has been let do something else since.
    out = screen_name(s)
    for words in (("share-screen", one["id"], out), ("share-screen", one["id"], "any"),
                  ("desktop-open", out, 4, cid, "off"), ("desktop-open", out, 4, cid, "on")):
        name, token, _ = start()
        s.cmd(*words)
        app.new("since", "-", token)
        reply = agent.raw(f"launched {cid} {name}")
        assert gone(reply), (words, reply)
        app.do("hide", "since")
    s.alive()


test_what_came_of_what_an_agent_started.env = {"QOO_LAUNCHED_MS": "3000"}


def test_what_is_different_afterwards(s):
    """An agent that does something can be told what is different when that has come to
    rest: which windows are there, or are not any more, and where its keys go. It hears
    of nothing it is not told of anyway, and that takes as long as nothing at all."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    app = Told(s, 1)
    letter, other = app.new("letter"), app.new("other")
    # (Each lies a little to the right of and below the one before.)
    place = lambda w: (s.windows()[w]["x"] + (12 if w == letter else 290), s.windows()[w]["y"] + (12 if w == letter else 190))
    agent.cmd("click", cid, *place(letter))
    ids = lambda told: [w["id"] for w in told]

    def then(what, ms, *words, by=agent):
        """Do that, and something else while it is waited for. What it said, and how long that took."""
        began, late = time.monotonic(), []
        if what:
            late.append(threading.Timer(0.15, what))
            late[0].start()
        reply = by.raw(f"after {ms} " + " ".join(str(w) for w in words))
        took = time.monotonic() - began
        for one in late:
            one.join()
        return reply, took

    def write(*words):
        with open(app.fifo, "w") as fifo:
            fifo.write(" ".join(str(w) for w in words) + "\n")

    # A click that opens something, in a window that it was not in: that it is in that one
    # now is not all there is to say.
    app.do("next", "other", "click", "dialog")
    reply, took = then(None, 2000, "click", cid, *place(other))
    dialog = titled(s, "dialog")["id"]
    after = reply["after"]
    assert reply["ok"] and (reply["x"], reply["y"]) == place(other) and took < 1.5, (reply, took)
    assert after["state"] == "changed" and after["appeared"] == [{"id": dialog, "title": "dialog", "app_id": "told"}], after
    me = agent.cmd("me")
    assert (after["focus"], after["keys_to"], after["focus_ref"]) == (dialog, "window", me["focus_ref"]), (after, me)
    assert "gone" not in after and "hidden" not in after and "titles" not in after, after
    # It goes on from there without another look.
    reply = agent.raw(f"guard focus={after['focus_ref']} after 100 key {cid} a")
    assert reply == {"ok": True, "after": {"state": "unchanged", "ms": reply["after"]["ms"]}}, reply
    assert 100 <= reply["after"]["ms"] < 300, reply
    # (Nor is it all there is if that takes its time.)
    reply, took = then(lambda: write("new", "late"), 2000, "click", cid, *place(letter))
    late = titled(s, "late")["id"]
    assert ids(reply["after"]["appeared"]) == [late] and reply["after"]["focus"] == s.cursors()[cid]["focus"], reply
    app.do("hide", "late")
    agent.cmd("focus", cid, dialog)
    # It is gone, or put away.
    reply, took = then(None, 2000, "minimize", other)
    assert reply["after"]["hidden"] == [other] and "gone" not in reply["after"] and took < 1.5, (reply, took)
    reply, took = then(lambda: write("hide", "dialog"), 2000, "key", cid, "Escape")
    after = reply["after"]
    assert after["gone"] == [dialog] and after["focus"] == s.cursors()[cid]["focus"] != dialog and took < 1.5, (after, took)
    agent.cmd("focus", cid, letter)
    # What the window is called that it types in; and not what another is.
    reply, took = then(lambda: write("call", "letter", "Draft_2"), 2000, "type", cid, "hello")
    assert reply["after"]["titles"] == [{"id": letter, "title": "Draft 2"}] and took < 1.5, (reply, took)
    s.cmd("focus", 1, other)
    assert s.windows()[other]["visible"] and s.cursors()[cid]["focus"] == letter
    reply, took = then(lambda: write("call", "other", "12:01"), 500, "type", cid, "hello")
    # (qoo counts whole milliseconds: by a finer clock it can be a part of one less.)
    assert reply["after"]["state"] == "unchanged" and took > 0.498, (reply, took)
    # Something is started: that is in the answer as it always is.
    reply, took = then(None, 2000, "spawn", cid, "foot", "-T", "started", "cat")
    assert reply["launch"] and reply["pid"] and ids(reply["after"]["appeared"]) == [titled(s, "started")["id"]], reply
    agent.cmd("focus", cid, letter)

    # Something comes and goes, and then there is what it was for.
    def in_turn():
        for n in range(4):  # (each for less than it takes from one look to the next)
            write("new", f"splash{n}")
            time.sleep(0.02)
            write("hide", f"splash{n}")
            time.sleep(0.07)
        time.sleep(0.3)
        write("new", "at-last")
    reply, took = then(in_turn, 2000, "key", cid, "g")
    last = titled(s, "at-last")["id"]
    assert ids(reply["after"]["appeared"]) == [last] and "gone" not in reply["after"], reply
    # A command for where the keys are to go has done all it does: that is not waited for. Nor
    # is a menu that opens. What is started from it is, though it closes at once.
    reply, took = then(None, 2000, "focus", cid, letter)
    assert reply["after"]["focus"] == letter and took < 0.5, (reply, took)
    apps = next(i for i in agent.cmd("panel")["items"] if i["kind"] == "apps")
    reply, took = then(None, 2000, "click", cid, apps["x"] + 10, apps["y"] + 10)
    assert reply["after"]["keys_to"] == "launcher" and took < 0.5, (reply, took)
    # (While a menu has them, it is not that window that it types in, whatever it is called.)
    reply, took = then(lambda: write("call", "letter", "Draft_3"), 500, "key", cid, "Down")
    assert reply["after"]["state"] == "unchanged" and took > 0.498, (reply, took)
    agent.cmd("type", cid, "foot -T picked -e cat")
    reply, took = then(None, 2000, "key", cid, "Return")
    assert ids(reply["after"]["appeared"]) == [titled(s, "picked")["id"]] and took < 1.5, (reply, took)
    # They went elsewhere and are back: what they were called there is no good now.
    agent.cmd("focus", cid, letter)
    ref = agent.cmd("me")["focus_ref"]
    there_and_back = lambda: (s.cmd("focus", cid, other), s.cmd("focus", cid, letter))
    reply, took = then(there_and_back, 400, "key", cid, "h")
    assert reply["after"]["state"] == "unchanged" and reply["after"]["focus_ref"] == agent.cmd("me")["focus_ref"] != ref, reply
    # Also where the click itself took them elsewhere: that they are back is nothing new, and
    # what it was for comes later.
    def back_and_then():
        s.cmd("focus", cid, letter)
        time.sleep(0.3)
        write("new", "at-length")
    agent.cmd("focus", cid, letter)
    reply, took = then(back_and_then, 2000, "click", cid, *place(other))
    assert ids(reply["after"]["appeared"]) == [titled(s, "at-length")["id"]], (reply, took)
    app.do("hide", "at-length")
    agent.cmd("focus", cid, letter)
    # On another desktop there is that, and where it is.
    reply, took = then(lambda: s.cmd("desktop", cid, 4), 2000, "key", cid, "i")
    assert reply["after"] == {"state": "changed", "ms": reply["after"]["ms"], "output": screen_name(s), "desktop": 4}, reply
    agent.cmd("focus", cid, letter)

    # At once, or not at all: one look, and no waiting.
    reply, took = then(None, 0, "click", cid, *place(letter))
    assert reply["after"]["state"] == "unchanged" and took < 0.2, (reply, took)
    # Out of its sight, nothing happens: on another desktop, or what is not there for it. Of
    # what it may only know is there, it is told that it is.
    agent.cmd("focus", cid, letter)
    first = set(s.windows())
    elsewhere = lambda: s.cmd("spawn", 1, text="foot -T far -e cat")
    s.cmd("desktop", 1, 3)
    reply, took = then(elsewhere, 700, "key", cid, "b")
    assert reply["after"]["state"] == "unchanged" and took > 0.69, (reply, took)
    far = titled(s, "far")
    assert far["desktop"] == 3 and len(s.windows()) == len(first) + 1
    s.cmd("desktop", 1, 1)
    for word in ("nothing", "box", "see"):
        level(s, cid, "window", far["id"], word)
        s.cmd("send", far["id"], "desktop", 3)
        agent.cmd("focus", cid, letter)
        reply, took = then(lambda: s.cmd("send", far["id"], "desktop", 1), 700, "key", cid, "c")
        assert s.windows()[far["id"]]["desktop"] == 1
        if word == "nothing":
            assert reply["after"]["state"] == "unchanged" and took > 0.69, (reply, took)
        else:
            assert took < 0.7 and reply["after"]["appeared"] == [
                {"id": far["id"], "box": True} if word == "box" else
                {"id": far["id"], "title": "far", "app_id": "foot"}], (reply, took)
    # (It may look at that one, and no more.)
    s.cmd("focus", 1, far["id"])
    far = s.windows()[far["id"]]
    reply, took = then(None, 1000, "click", cid, far["x"] + far["width"] - 40, far["y"] + far["height"] - 40)
    assert refused(reply, "denied") and "after" not in reply and took < 0.3, (reply, took)

    # What is not done is refused as it always is, and at once. So is what is no such thing.
    here = place(letter)
    for words, code in (((3000, "click", cid, *here), "denied"), (("x", "click", cid, *here), "denied"),
                        ((-1, "click", cid, *here), "denied"), ((500, "me"), "denied"), ((500, "after", 5, "me"), "denied"),
                        ((500, "launched", cid, "L1"), "denied"), ((500,), "denied"), ((500, "click", 1, *here), "denied")):
        reply, took = then(None, *words)
        assert not reply["ok"] and reply["code"] == code and "after" not in reply and took < 0.3, (words, reply)
    frame = agent.cmd("shot", "cursor", cid)["frame"]
    app.new("later")
    reply = agent.raw(f"guard frame={frame} after 1000 click {cid} {here[0]} {here[1]}")
    assert refused(reply, "stale_ref") and reply["about"] == "frame" and "after" not in reply, reply
    # Paused in the meantime, or somebody locks the screen: it is not told any more.
    agent.cmd("focus", cid, letter)
    reply, took = then(lambda: s.cmd("share-pause", share["id"], "on"), 2000, "key", cid, "d")
    assert reply == {"ok": True, "after": {"state": "unknown"}} and took < 1, (reply, took)
    s.cmd("share-pause", share["id"], "off")
    reply, took = then(lambda: s.cmd("lock"), 2000, "key", cid, "d")
    assert reply == {"ok": True, "after": {"state": "unknown"}} and took < 1, (reply, took)
    s.type(1, "pw\n")
    wait_for(lambda: agent.cmd("me")["ok"] and not agent.cmd("me")["locked"], "it to be unlocked")
    # And one that hangs up while it waits is no trouble to anybody.
    line = qooctl.Qoo(s.env["QOO_SOCKET"])
    line.raw("as " + share["token"])
    line.file.write(f"after 1000 key {cid} e\n".encode())
    line.file.flush()
    line.sock.close()
    del line
    # One after the other, on one connection; and another one can go on meanwhile.
    agent.file.write(f"after 300 key {cid} f\nme\n".encode())
    agent.file.flush()
    second = qooctl.Qoo(s.env["QOO_SOCKET"])
    second.raw("as " + share["token"])
    began = time.monotonic()
    assert second.cmd("me")["ok"] and time.monotonic() - began < 0.2
    assert json.loads(agent.file.readline())["after"]["state"] == "unchanged"
    assert json.loads(agent.file.readline())["cursor"]["id"] == cid
    agent.file.write(f"after 0 key {cid} f\nme\n".encode())
    agent.file.flush()
    assert json.loads(agent.file.readline())["after"]["state"] == "unchanged"
    assert json.loads(agent.file.readline())["cursor"]["id"] == cid
    s.alive()


test_what_is_different_afterwards.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_what_came_of_what_an_agent_picked(s):
    """It is the same for what an agent starts from its launcher: by a key, by a click, or
    by a text with a Return in it, also when that stops there."""
    s.cmd("move", 1, 300, 300)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    launcher = lambda: agent.cmd("launcher", cid)["launcher"]

    def came_of(reply):
        assert reply["state"] == "started", reply
        told = agent.cmd("launched", cid, reply["launch"])
        assert told["state"] == "matched", told
        w = s.windows()[told["window"]]
        assert w["app_id"] == "foot", w
        return w

    assert "launch" not in agent.cmd("launcher", cid, "open")
    assert "launch" not in agent.raw(f"type {cid} foo")
    assert "launch" not in agent.raw(f"key {cid} t")
    seen = {came_of(agent.raw(f"key {cid} Return"))["id"]}
    agent.cmd("launcher", cid, "open")
    seen.add(came_of(agent.raw(f"type {cid} foot\\n"))["id"])
    for ahead in ("", "\\b" * 150):
        agent.cmd("launcher", cid, "open")
        reply = agent.raw(f"type {cid} {ahead}foot\\nhello")
        assert reply["code"] == "stale_ref" and reply["dispatched"], reply
        seen.add(came_of(reply)["id"])
    agent.cmd("launcher", cid, "open")
    agent.raw(f"type {cid} foot")
    menu = launcher()
    reply = agent.raw(f"click {cid} {menu['x'] + 60} {menu['first_row_y'] + 10}")
    seen.add(came_of(reply)["id"])
    assert len(seen) == 5, seen
    # Nothing was started, or not by an agent.
    agent.cmd("launcher", cid, "open")
    agent.raw(f"type {cid} no-such-thing-at-all")
    assert "launch" not in agent.raw(f"key {cid} Return")
    agent.cmd("launcher", cid, "close")
    assert "launch" not in s.cmd("spawn", 1, text="true")
    # One that only looks on may ask nothing.
    _, watcher = lend(s, "watcher", how="new-view")
    assert refused(watcher.raw(f"launched {cid} L1-2-3"), "denied")
    s.alive()


def test_an_agent_is_put_out_of_a_panel(s):
    """Held to its own windows from now on, an agent that was typing in a
    panel, or holding a button down on it, no longer is. What draws the
    desktop is the desktop to it, and hears nothing."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    app.do("panel", "bar", "top")
    bar = wait_for(lambda: [each for each in s.layers() if each["mapped"]], "the panel")[0]
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    x, y = bar["x"] + 50, bar["y"] + 50
    app.listen()
    assert agent.cmd("click", cid, x, y)["ok"]
    wait_for(lambda: s.layers()[0]["typing"] == [cid], "it to be typing there")
    wait_for(lambda: "button bar up" in app.heard("button"), "the click to be over")
    app.listen()
    agent.cmd("button", cid, "left", "down")
    wait_for(lambda: app.heard("button"), "the press")
    app.listen()
    s.cmd("share-windows", share["id"], "own")
    wait_for(lambda: s.layers()[0]["typing"] == [], "it to be out")
    assert agent.raw(f"type {cid} abc")["code"] == "denied"
    agent.raw(f"button {cid} left up")
    assert agent.raw(f"click {cid} {x} {y}")["code"] == "denied"
    time.sleep(0.3)
    assert not app.heard("key", "enter") and app.heard("leave", "button")[:1] == ["leave bar"], app.heard("leave", "button")

    app.do("panel", "icons", "background")
    icons = wait_for(lambda: [each for each in s.layers() if each["namespace"] == "icons" and each["mapped"]],
                     "the desktop")[0]
    app.listen()
    agent.cmd("click", cid, icons["x"] + 50, icons["y"] + 50)
    assert agent.raw(f"type {cid} abc")["code"] == "denied"
    time.sleep(0.3)
    assert not app.heard("key", "enter", "button"), app.heard("key", "enter", "button")
    s.cmd("click", 1, icons["x"] + 50, icons["y"] + 50)  # (a person's click is)
    wait_for(lambda: "button icons up" in app.heard("button"), "the person's click")
    s.alive()


def test_what_is_taken_back_is_left_as_it_is(s):
    """An agent is stopped halfway: a click it had begun is not finished, and
    a window it was resizing is not left waiting for more."""
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    mine = app.new("mine")
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]

    def press():
        s.cmd("window-open", mine, cid, "on")
        c = s.windows()[mine]["content"]
        agent.cmd("move", cid, c["x"] + 30, c["y"] + 30)
        agent.cmd("button", cid, "left", "down")
        wait_for(lambda: "button mine down" in app.said(), "the press")
        time.sleep(0.1)
        app.listen()

    def not_clicked(what):
        wait_for(lambda: app.heard("leave"), "it to be out")
        time.sleep(0.2)
        assert app.heard("leave", "button")[0] == "leave mine", (what, app.heard("leave", "button"))
        assert "button mine up" not in app.heard("button"), what

    press()
    s.cmd("window-open", mine, cid, "off")
    not_clicked("the window")
    press()
    s.cmd("share-pause", share["id"], "on")
    not_clicked("a pause")
    s.cmd("share-pause", share["id"], "off")
    press()
    s.cmd("unshare", share["id"])
    not_clicked("the end of the loan")

    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("window-open", mine, cid, "on")
    w = s.windows()[mine]
    x, y = w["x"] + w["width"] - 1, w["y"] + w["height"] - 1
    app.listen()
    agent.cmd("move", cid, x, y)
    agent.cmd("button", cid, "left", "down")
    agent.cmd("move", cid, x + 60, y + 60)
    wait_for(lambda: [line for line in app.heard("size") if line.endswith("resizing")], "the resizing")
    s.cmd("window-open", mine, cid, "off")
    wait_for(lambda: not app.heard("size")[-1].endswith("resizing"), "it to be over")
    s.alive()


def test_a_right_is_for_where_a_person_put_it(s):
    """A window that is only on a desktop because its own screen has gone is
    not open with it. And a menu stays about the desktop it was opened for."""
    left, right = sorted(s.outputs(), key=lambda name: s.outputs()[name]["x"])
    s.cmd("move", 1, 2400, 400)
    app = Told(s, 1)
    mine = app.new("mine")
    assert s.windows()[mine]["output"] == right
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    s.cmd("desktop-use", left, 1, "all", "on")
    s.cmd("output", right, "off")
    wait_for(lambda: s.windows()[mine]["output"] == left, "it to move over")
    assert usable(agent) == set()
    s.cmd("output", right, "on")
    wait_for(lambda: s.windows()[mine]["output"] == right, "it to go back")
    assert usable(agent) == set()
    s.cmd("send", mine, "screen", left)
    assert usable(agent) == {mine}
    # (Closing it to one does not close it to all, and the answer says so.)
    assert s.cmd("window-open", mine, cid, "off")["usable_by"] == [cid]

    # The menu for desktop 3; and then there is one more before it.
    s.cmd("sheet", 1, "desktop", left, 3)
    row = next(c for c in sheet_row(s, f"who-{person(s, cid)}")["cells"] if c["name"] == "type")
    s.cmd("desktop-add", left, 1)
    s.cmd("click", 1, row["x"] + 20, row["y"] + 5)
    open_to = lambda: next(d["open_to"] for d in s.cmd("desktops")["screens"] if d["output"] == left)
    wait_for(lambda: open_to()[3] == [cid], "that one to be open")
    assert open_to() == ["all", [], [], [cid], []], open_to()
    s.cmd("desktop-remove", left, 4)
    time.sleep(0.2)
    assert open_to() == ["all", [], [], []], open_to()
    s.alive()


test_a_right_is_for_where_a_person_put_it.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_everybody_may_do_everything(s):
    """As it comes: whoever joins, and an agent that is lent a cursor, may use,
    move and close every window, until somebody says otherwise."""
    typed = os.path.join(s.dir, "typed")
    mine = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "claude")
    cid = share["cursor"]
    assert (share["level"], share["windows"]) == ("use", "all"), share
    assert set(share["can"]) == may("use+move"), share
    assert agent.cmd("focus", cid, mine)["ok"] and agent.cmd("type", cid, text="hello\n")["ok"]
    expect_file(typed, "hello\n")
    was = s.windows()[mine]
    assert agent.cmd("drag", cid, was["x"] + 100, was["y"] + 10, was["x"] + 150, was["y"] + 40)["ok"]
    assert (s.windows()[mine]["x"], s.windows()[mine]["y"]) == (was["x"] + 50, was["y"] + 30)
    known = s.cmd("person", "new", text="Alex Moreau")["person"]
    assert (known["level"], known["admin"], known["here"]) == ("use", False, False), known
    qooers(s, "new")
    assert chosen_of(s, "new-") == chosen_of(s, "agents-") == may("use+move")
    # To close what others have opened is the one thing that somebody has to say.
    reply = agent.cmd("close", mine)
    assert refused(reply) and "close" in reply["error"], reply
    click_row(s, "agents-close")
    assert s.cmd("settings")["settings"]["agent.windows"] == "all"
    s.cmd("sheet", 1, "close")
    s.cmd("person", share["person"], "level", "all")
    assert agent.cmd("close", mine)["ok"]
    wait_for(lambda: mine not in s.windows(), "it to be closed")
    s.alive()


test_everybody_may_do_everything.env = {"QOO_AGENT_WINDOWS": None}


def test_what_somebody_shares(s):
    """Whoever has opened a window says what others may do with it, all of them or one by name.
    That only takes away: from what they may do there anyway, and an admin's word on the window
    counts before it."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    share, agent = lend(s, "windows=all", "claude")
    typed = os.path.join(s.dir, "typed")
    w = s.spawn_window(alex.cursor, f"foot -T diary sh -c 'cat > {typed}'")["id"]
    assert s.windows()[w]["opened_by"] == alex.who and "shared" not in s.windows()[w]

    def seen(who):
        there = [n for n in who.see()["windows"] if n.get("title") == "diary" or n.get("box")]
        if not there or there[0].get("box"):
            return "box" if there else "nothing"
        return "use" if s.q.cmd("click", who.cursor, *who.spot("diary"))["ok"] else "see"
    told = lambda: next((set(n.get("can", ["box"])) for n in agent.cmd("windows")["windows"] if n["id"] == w), set())
    assert (seen(alex), seen(kim), told()) == ("use", "use", may("all", True)), (seen(alex), seen(kim), told())

    shared = lambda who, level: s.cmd("person", who, "shared", w, level)
    shared("everyone", "see")
    assert s.windows()[w]["shared"] == {"everyone": "see", "people": {}}
    assert (seen(alex), seen(kim), told()) == ("use", "see", {"see"})
    s.cmd("type", alex.cursor, text="mine\n")
    expect_file(typed, "mine\n")
    assert s.cmd("click", 1, s.windows()[w]["x"] + 40, s.windows()[w]["y"] + 60)["ok"], "an admin may do everything"
    shared(kim.who, "use")
    assert (seen(kim), told()) == ("use", {"see"})
    shared("everyone", "nothing")
    assert (seen(alex), seen(kim), told()) == ("use", "use", set())
    shared(kim.who, "default")
    assert (seen(alex), seen(kim), told()) == ("use", "nothing", set())
    shared("everyone", "box")
    assert (seen(alex), seen(kim)) == ("use", "box")

    # An admin's word on this window counts before it: for one of them, and for all.
    level(s, kim.cursor, "window", w, "use")
    assert (seen(kim), told()) == ("use", {"box"})
    level(s, kim.cursor, "window", w, "default")
    level(s, "everyone", "window", w, "see")
    assert (seen(alex), seen(kim), told()) == ("use", "see", {"see"})
    level(s, "everyone", "window", w, "default")
    assert (seen(kim), told()) == ("box", {"box"})

    # And nobody gets more of it than what they may do there.
    shared("everyone", "all")
    level(s, kim.cursor, "level", "see")
    level(s, share["cursor"], "desktop", screen_name(s), 1, "box")
    assert (seen(kim), told()) == ("see", {"box"})
    shared(kim.who, "all")
    assert seen(kim) == "see"
    level(s, kim.cursor, "level", "use")
    assert seen(kim) == "use"
    # (But that whoever may type in it may also move it, or close it, is for them to say.)
    def menu():
        s.cmd("sheet", kim.cursor, "window", w)
        return {r["id"] for r in sheet(s, kim.cursor)["rows"] if r["kind"] == "item" and r["enabled"]}
    assert {"minimize", "close"} <= menu()
    shared(kim.who, "use+move")
    assert menu() & {"minimize", "close"} == {"minimize"}
    shared(kim.who, "default")
    shared("everyone", "default")
    assert not menu() & {"minimize", "close"}
    s.cmd("sheet", kim.cursor, "close")
    # (Of the one whose it is there is nothing to say.)
    shared(alex.who, "nothing")
    assert seen(alex) == "use" and "shared" not in s.windows()[w]
    s.alive()


test_what_somebody_shares.env = {"QOO_AGENT_WINDOWS": None}


def test_mine_is_what_somebody_has_open(s):
    """Whoever is here finds all that they have opened, on every desktop, and who else may use
    it; goes there, has it come, or closes it. Admins have what is everybody's as well."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    desk = s.spawn_window(1, "foot -T desk -w 420x300 -e cat")["id"]
    put(s, desk, 1000, 100)
    notes = s.spawn_window(alex.cursor, "foot -T notes -w 420x300 -e cat")["id"]
    put(s, notes, 60, 100)
    plans = s.spawn_window(alex.cursor, "foot -T plans -w 420x300 -e cat")["id"]
    put(s, plans, 520, 100)
    s.cmd("send", plans, "desktop", 3)
    kims = s.spawn_window(kim.cursor, "foot -T kims -w 420x300 -e cat")["id"]
    put(s, kims, 60, 460)
    s.cmd("person", "everyone", "shared", plans, "nothing")
    alex.cmd("move", 1100, 700)
    alex.cmd("launcher", "open")
    tile = next(t for t in sheet(s, alex.cursor)["tiles"] if t["name"] == "Mine")
    alex.cmd("click", tile["x"] + tile["width"] // 2, tile["y"] + tile["height"] // 2)
    rows = lambda prefix="", who=alex: mine_rows(s, who.cursor, prefix)
    cards = lambda who=alex: {r["label"]: r["value"] for r in rows("card-", who).values()}
    assert cards() == {"notes": "Everyone uses it", "plans": "You and admins"}, cards()
    assert "tab-all" not in rows() and [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["kind"] == "header"] == \
        ["Desktop 1  ·  1", "Desktop 3  ·  1"], sheet(s, alex.cursor)
    s.cmd("person", kim.who, "shared", plans, "see")
    assert wait_for(lambda: cards()["plans"] == "Kim and you" and cards(), "Kim to be on it", timeout=4)
    s.cmd("person", "everyone", "shared", notes, "see")
    s.cmd("person", kim.who, "shared", notes, "use")
    wait_for(lambda: cards()["notes"] == "Everyone looks, Kim uses it", "that to be said", timeout=4)

    # With keys: from one to the next, and there with Enter.
    chosen = lambda: next(int(r["id"][5:]) for r in rows("card-").values() if r["on"])
    assert chosen() == notes
    alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    assert chosen() == plans and rows()["chosen"]["label"] == "plans", rows()
    alex.cmd("key", "Return")
    wait_for(lambda: sheet(s, alex.cursor) is None and s.cursors()[alex.cursor]["focus"] == plans, "them to be there")

    # It comes to where they are.
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, f"card-{notes}", alex.cursor)
    click_row(s, "bring", alex.cursor)
    wait_for(lambda: s.windows()[notes]["desktop"] == 3 and s.cursors()[alex.cursor]["focus"] == notes, "it to come")
    s.cmd("minimize", plans)
    s.cmd("sheet", alex.cursor, "mine")
    assert "bring" not in rows()
    # Twice is there: also what was put away.
    x, y = (lambda r: (r["x"] + 60, r["y"] + 60))(rows()[f"card-{plans}"])
    alex.cmd("click", x, y)
    assert sheet(s, alex.cursor) and chosen() == plans
    alex.cmd("click", x, y)
    wait_for(lambda: not s.windows()[plans]["minimized"] and sheet(s, alex.cursor) is None, "it to be back")
    # Closed from there; and what closes by itself goes from there.
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, f"card-{plans}", alex.cursor)
    click_row(s, "close-it", alex.cursor)
    wait_for(lambda: list(cards()) == ["notes"], "it to be closed", timeout=4)
    s.cmd("close", notes)
    wait_for(lambda: not cards(), "nothing to be left", timeout=4)
    assert any("Nothing of yours is open" in r["value"] for r in sheet(s, alex.cursor)["rows"]), sheet(s, alex.cursor)
    alex.cmd("key", "Escape")
    assert sheet(s, alex.cursor) is None

    # An admin has them all, by whose they are, and their own first.
    s.cmd("sheet", 1, "mine")
    assert list(mine_rows(s, 1, "card-")) == [f"card-{desk}"]
    click_row(s, "tab-all")
    told = mine_rows(s, 1)
    assert [i for i in told if i.startswith("card-")] == [f"card-{desk}", f"card-{kims}"], told
    level(s, "everyone", "window", desk, "nothing")
    wait_for(lambda: mine_rows(s, 1)[f"card-{desk}"]["value"] == "Admins only", "the admin exception")
    click_row(s, f"card-{kims}")
    click_row(s, "share")
    assert sheet(s)["window"] == kims and mine_rows(s, 1)["share-title"]["label"] == "Who may use kims", sheet(s)
    click_row(s, "all-type")
    assert "shared" not in s.windows()[kims] and s.windows()[kims]["access"]["everyone"] != "unsaid", s.windows()[kims]
    s.cmd("person", 1, "admin", "on")
    # Somebody else has nothing of theirs there, by no way.
    s.cmd("sheet", kim.cursor, "mine", "all")
    assert sheet(s, kim.cursor)["page"] == "open" and list(cards(kim)) == ["kims"]
    s.cmd("sheet", kim.cursor, "mine", desk)
    assert sheet(s, kim.cursor)["window"] == 0 and "share-title" not in rows(who=kim)
    # An agent has no such page.
    share, agent = lend(s, "windows=all", "claude")
    s.cmd("sheet", share["cursor"], "mine")
    assert sheet(s, share["cursor"]) is None
    s.alive()


def test_share_with_switches(s):
    """Whoever has opened it says with switches what others may do with it: all of them, or
    one. What an admin has said of it is not for them to change."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = s.spawn_window(alex.cursor, "foot -T diary -w 420x300 -e cat")["id"]
    put(s, w, 60, 100)
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    shared = lambda: s.windows()[w].get("shared", {"everyone": None, "people": {}})
    s.cmd("sheet", alex.cursor, "window", w)
    click_row(s, "share", alex.cursor)
    assert sheet(s, alex.cursor)["window"] == w
    ons = lambda: {i[4:] for i, r in rows("all-").items() if r["on"]}
    assert ons() == {"see", "move", "type"} and f"let-{alex.who}" not in rows(), rows()
    click_row(s, "all-type", alex.cursor)
    assert shared()["everyone"] == "see+move" and ons() == {"see", "move"}, shared()
    click_row(s, "all-see", alex.cursor) # (which takes along what needs it)
    assert ons() == set() and shared()["everyone"] == "nothing", shared()
    chip = lambda: rows()[f"let-{kim.who}"]
    assert chip()["label"] == "as everyone: Nothing" and not chip()["said"], chip()
    click_row(s, f"let-{kim.who}", alex.cursor)
    click_row(s, "pick-type", alex.cursor)
    click_row(s, "pick-close", alex.cursor)
    assert shared() == {"everyone": "nothing", "people": {str(kim.who): "use+close"}}, shared()
    alex.cmd("key", "Escape")
    assert chip()["said"] and chip()["label"] == "Type, close", chip()

    # An admin lets Kim only look there: then that is all there is to give.
    level(s, kim.cursor, "level", "see")
    alex.cmd("key", "Escape")
    s.cmd("sheet", alex.cursor, "mine", w)
    click_row(s, f"let-{kim.who}", alex.cursor)
    offs = lambda: {i for i, r in rows("pick-").items() if not r["enabled"]}
    assert {"pick-move", "pick-type", "pick-close"} <= offs() and "pick-see" not in offs(), rows("pick-")
    level(s, kim.cursor, "level", "use")
    wait_for(lambda: "pick-type" not in offs(), "it to be theirs to give", timeout=4)
    click_row(s, "pick-undo", alex.cursor)
    assert shared()["people"] == {} and not chip()["said"], shared()

    # What an admin says of this window counts, and is not theirs to change.
    level(s, "everyone", "window", w, "see")
    wait_for(lambda: all(not r["enabled"] for r in rows("all-").values()), "that to be so", timeout=4)
    assert "stop" not in rows() and "share-back" not in rows() and not chip()["enabled"], rows()
    assert any("Only an admin can change" in r["value"] for r in sheet(s, alex.cursor)["rows"])
    before = shared()
    row = rows()["all-type"]
    alex.cmd("click", row["x"] + 20, row["y"] + 20)
    assert shared() == before
    level(s, "everyone", "window", w, "default")

    # All of it at once, both ways.
    wait_for(lambda: "share-back" in rows(), "it to be theirs again", timeout=4)
    time.sleep(0.6) # (what has only just come under a pointer is not pressed)
    click_row(s, "share-back", alex.cursor)
    assert ons() == {"see", "move", "type"}, shared()
    s.cmd("person", kim.who, "shared", w, "see")
    click_row(s, "stop", alex.cursor)
    assert shared() == {"everyone": "nothing", "people": {}} and "stop" not in rows(), shared()
    # Escape goes to all of them, if they came from there.
    alex.cmd("key", "Escape")
    assert sheet(s, alex.cursor) is None
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, "share", alex.cursor)
    alex.cmd("key", "Escape")
    assert f"card-{w}" in rows()
    # It closes while they are at it.
    click_row(s, "share", alex.cursor)
    click_row(s, f"let-{kim.who}", alex.cursor)
    s.cmd("close", w)
    wait_for(lambda: sheet(s, alex.cursor)["window"] == 0 and not rows("pick-"), "the page to say so", timeout=4)
    alex.cmd("key", "Escape") # (there is nothing to go back to)
    assert sheet(s, alex.cursor) is None
    s.alive()


def test_mine_fixed_sharing_on_a_phone(s):
    """A disabled row on a small screen still explains who controls it."""
    alex = Own(s, "Alex", "390x844")
    kim = Own(s, "Kim")
    window = Told(s, alex.cursor).new("Notes")
    level(s, kim.cursor, "window", window, "see")
    s.cmd("sheet", alex.cursor, "mine", window)
    rows = lambda: mine_rows(s, alex.cursor)
    row = f"let-{kim.who}"
    assert not rows()[row]["enabled"] and rows()[row]["label"] == "Look only"
    assert any(r["label"] == "Set by an admin" for r in sheet(s, alex.cursor)["rows"])
    level(s, kim.cursor, "window", window, "default")
    wait_for(lambda: rows()[row]["enabled"], "the row to be available")
    assert not any(r["label"] == "Set by an admin" for r in sheet(s, alex.cursor)["rows"])


def test_mine_after_an_app_arrives(s):
    """Mac windows can arrive before the launcher entry that names the app."""
    editor = Told(s, 1, "org.example.Writer")
    first = editor.new("Untitled")
    second = editor.new("Field")
    other = Told(s, 1, "org.example.Other")
    for i in range(8):
        other.new(f"Other-{i}")

    def find():
        s.cmd("sheet", 1, "mine")
        s.type(1, "Field")
        found = set(mine_rows(s, 1, "card-"))
        s.cmd("sheet", 1, "close")
        return found

    assert find() == {f"card-{second}"}
    folder = os.path.join(s.dir, ".local", "share", "applications")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "qoo-mac.example.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Field Notes\nExec=true\nStartupWMClass=org.example.Writer\n")
    s.cmd("launcher", 1, "open")
    s.type(1, "Field Notes")
    assert "Field Notes" in sheet(s)["results"]
    s.cmd("launcher", 1, "close")
    assert find() == {f"card-{first}", f"card-{second}"}


def test_mine_with_many_windows(s):
    """There is a field to find one, the keys go through them all, and on the smallest screen
    there is one in sight, too."""
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "900x500")
    ids = []
    for i in range(12):
        ids.append(s.spawn_window(alex.cursor, f"foot -T win-{i} -w 320x220 -e cat")["id"])
        if i % 3:
            s.cmd("send", ids[-1], "desktop", 1 + i % 3)
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    chosen = lambda: [int(i[5:]) for i, r in rows("card-").items() if r["on"]]
    s.cmd("sheet", alex.cursor, "mine")
    assert len(rows("card-")) == 12 and "find" in rows() and "kind-all" not in rows()
    order = [int(i[5:]) for i in rows("card-")]
    assert chosen() == order[:1]
    # What is typed is what is looked for, and stays so.
    s.type(alex.cursor, "win-1")
    wait_for(lambda: len(rows("card-")) == 3, "those three")
    time.sleep(1.7)
    assert len(rows("card-")) == 3 and rows()["find"]["label"] == "win-1" and chosen() == [int(list(rows("card-"))[0][5:])]
    alex.cmd("key", "Escape")
    assert len(rows("card-")) == 12
    # Down goes through all rows of them, in sight, before it goes to what is under them.
    seen = []
    for _ in range(40):
        alex.cmd("key", "Down")
        at = sheet(s, alex.cursor)["at"]
        if not at.startswith("card-"):
            if at in ("go", "share", "bring", "close-it"):
                break
            continue
        assert rows()[at]["visible"] and chosen() == [int(at[5:])], (at, chosen())
        seen.append(at)
    assert int(seen[-1][5:]) in order[-4:] and len(seen) >= 3, seen
    for key in ("Prior", "Next", "Next", "Prior"):
        alex.cmd("key", key)
        at = sheet(s, alex.cursor)["at"]
        assert at.startswith("card-") and chosen() == [int(at[5:])], (key, at, chosen())
    alex.cmd("key", "Escape")
    # With nothing done first, Enter is for the one that is chosen.
    s.cmd("focus", alex.cursor, ids[4])
    s.cmd("sheet", alex.cursor, "mine")
    alex.cmd("key", "Return")
    wait_for(lambda: sheet(s, alex.cursor) is None and s.cursors()[alex.cursor]["focus"] == order[0], "them to be there")
    # A phone on its side, and a small one.
    for size in ("390x240", "320x600", "320x240"):
        s.cmd("audience", alex.id, "size", size)
        s.cmd("sheet", alex.cursor, "mine")
        page = sheet(s, alex.cursor)
        told = rows()
        first = told[f"card-{order[0]}"]
        assert first["visible"], (size, first)
        for r in page["rows"]:
            if r["kind"] in ("button", "shot", "field", "tab"):
                assert r["x"] >= page["x"] and r["x"] + r["width"] <= page["x"] + page["width"], (size, r)
        alex.cmd("key", "Next")
        at = sheet(s, alex.cursor)["at"]
        assert at.startswith("card-") and rows()[at]["y"] < page["y"] + page["height"], (size, at)
        alex.cmd("key", "Escape")
    s.alive()


def test_mine_lets_go_of_what_is_closed_to_them(s):
    """The page on which somebody shares a window has its title. When an admin closes the
    window to them, or the desktop it is on, that page goes, and with it what it says of it."""
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    app = Told(s, alex.cursor)
    w = app.new("diary")
    read_there = lambda: json.dumps(sheet(s, alex.cursor))
    for words in (("window", w, "nothing"), ("window", w, "box"), ("desktop", "HEADLESS-1", 1, "nothing")):
        alex.cmd("sheet", "mine", w)
        assert "Share diary" in read_there()
        level(s, alex.cursor, *words)
        app.do("call", "diary", "in_private")
        wait_for(lambda: s.windows()[w]["title"] == "in private", "its new title")
        assert "diary" not in read_there() and "in private" not in read_there(), (words, read_there())
        alex.cmd("sheet", "mine", w)
        assert "in private" not in read_there(), (words, read_there())
        level(s, alex.cursor, *words[:-1], "default")
        app.do("call", "diary", "diary")
        wait_for(lambda: s.windows()[w]["title"] == "diary", "its old title")
        alex.cmd("desktop", 1)
    alex.cmd("sheet", "mine", w)
    assert "Share diary" in read_there()
    s.alive()


def test_mine_while_people_go(s):
    """Somebody is renamed or forgotten while it is said what they may do; and whoever has the
    page open goes, with all of it."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = s.spawn_window(alex.cursor, "foot -T diary -w 420x300 -e cat")["id"]
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    s.cmd("person", kim.who, "shared", w, "see")
    s.cmd("person", alex.who, "gives", kim.who, "nothing")
    s.cmd("sheet", alex.cursor, "mine", w)
    click_row(s, f"let-{kim.who}", alex.cursor)
    s.cmd("cursor-name", kim.cursor, text="Kimberly")
    wait_for(lambda: rows()["pick-title"]["label"].startswith("Kimberly and"), "the new name", timeout=4)
    s.cmd("audience", kim.id, "end")
    wait_for(lambda: all(p["cursor"] is None for p in s.cmd("people")["people"] if p["id"] == kim.who), "them to have gone")
    s.cmd("person", kim.who, "forget")
    wait_for(lambda: not rows("pick-") and f"let-{kim.who}" not in rows(), "them to be off the page", timeout=4)
    again = Own(s, "Kimberly")
    wait_for(lambda: f"let-{again.who}" in rows(), "somebody of that name", timeout=4)
    assert not rows("pick-") and not rows()[f"let-{again.who}"]["said"], rows()
    assert not s.windows()[w].get("shared", {"people": {}})["people"], s.windows()[w]
    assert not next(p.get("gives") for p in s.cmd("people")["people"] if p["id"] == alex.who), "nothing is said of them"
    s.cmd("sheet", alex.cursor, "mine")
    time.sleep(0.4)
    s.cmd("audience", alex.id, "end")
    s.cmd("close", w)
    wait_for(lambda: w not in s.windows(), "it to go")
    time.sleep(0.5)
    s.alive()


def test_mine_with_a_guest_who_may_only_look(s):
    """A window may be for everyone to type in, but never a guest who may only look."""
    alex = Own(s, "Alex")
    s.cmd("audience", "new", "input=off", screen_name(s), 1, "Robin")
    guest = next(p["id"] for p in s.cmd("people")["people"] if p["name"] == "Robin")
    s.cmd("sheet", alex.cursor, "mine", "gives")
    rows = lambda: mine_rows(s, alex.cursor)
    assert rows()["all-type"]["on"] and rows()[f"let-{guest}"]["value"] == "see"
    click_row(s, f"let-{guest}", alex.cursor)
    assert rows()["pick-see"]["on"]
    for action in ("type", "move", "close"):
        switch = rows()[f"pick-{action}"]
        assert not switch["on"] and not switch["enabled"], switch
    click_row(s, "pick-see", alex.cursor)
    assert not rows()["pick-see"]["on"]
    click_row(s, "pick-undo", alex.cursor)
    assert rows()[f"let-{guest}"]["value"] == "see"


def test_apply_over_window_exceptions(s):
    """One warning covers only the windows whose own settings would change.
    Escape and the default button both keep those settings intact."""
    alex = Own(s, "Alex", "390x844")
    kim = Own(s, "Kim")
    one, two, plain = [s.spawn_window(alex.cursor, f"foot -T {title} -w 300x220 -e cat")["id"]
                       for title in ("one", "two", "plain")]
    s.cmd("person", alex.who, "gives", "everyone", "box")
    s.cmd("person", kim.who, "shared", one, "see")
    s.cmd("person", alex.who, "window", plain, "see")
    s.cmd("sheet", alex.cursor, "mine", "gives")
    click = lambda name: click_row(s, name, alex.cursor)
    page = lambda: sheet(s, alex.cursor)
    for key in ("Escape", "Return"):
        click("give-now")
        assert "1 window" in json.dumps(page()), page()
        alex.cmd("key", key)
        assert not mine_rows(s, alex.cursor, "confirm")
        assert s.windows()[one]["shared"]["people"] == {str(kim.who): "see"}
        assert "shared" not in s.windows()[plain]
    click("give-now")
    s.cmd("person", kim.who, "shared", two, "see")
    click("confirm")
    assert "2 windows" in json.dumps(page()), page()
    assert s.windows()[one]["shared"]["people"] == {str(kim.who): "see"}
    click("confirm")
    for w in (one, two, plain):
        assert s.windows()[w]["shared"] == {"everyone": "box", "people": {}}
    click("give-now")
    assert not mine_rows(s, alex.cursor, "confirm")


def test_what_i_open_from_now_on(s):
    """What somebody opens is for others as they say it is, from then on; and for what is
    open already when they want that."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    one = s.spawn_window(alex.cursor, "foot -T one -w 420x300 -e cat")["id"]
    put(s, one, 60, 100)
    rows = lambda prefix="": mine_rows(s, alex.cursor, prefix)
    gives = lambda: next(p.get("gives") for p in s.cmd("people")["people"] if p["id"] == alex.who)
    s.cmd("sheet", alex.cursor, "mine", "gives")
    assert {i[4:] for i, r in rows("all-").items() if r["on"]} == {"see", "move", "type"} and gives() is None, gives()
    click_row(s, "all-see", alex.cursor)
    click_row(s, f"let-{kim.who}", alex.cursor)
    click_row(s, "pick-see", alex.cursor)
    alex.cmd("key", "Escape")
    assert gives() == {"everyone": "nothing", "people": {str(kim.who): "see"}}, gives()
    assert "shared" not in s.windows()[one]
    alex.cmd("key", "Escape")
    two = s.spawn_window(alex.cursor, "foot -T two -w 420x300 -e cat")["id"]
    assert s.windows()[two]["shared"] == gives(), s.windows()[two]
    s.cmd("sheet", alex.cursor, "mine", "gives")
    click_row(s, "give-now", alex.cursor)
    assert s.windows()[one]["shared"] == gives(), s.windows()[one]
    done = lambda: any(r["value"].startswith("Done") for r in sheet(s, alex.cursor)["rows"])
    assert done()
    click_row(s, "all-see", alex.cursor)
    assert not done()
    assert s.windows()[one]["shared"] != gives()
    s.alive()


def test_mine_has_live_pictures(s):
    """The picture of a window on its card is as the window is now, on whichever desktop; and it
    is on nobody else's picture, nor there for whoever may not see it any more."""
    s.cmd("move", 1, 1500, 850)
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    s.cmd("person", person(s, 1), "admin", "on")
    paint = os.path.join(s.dir, "paint")
    os.mkfifo(paint)
    w = s.spawn_window(alex.cursor, f"foot -T paper -w 420x300 sh -c 'while :; do cat {paint}; done'")["id"]
    put(s, w, 60, 100)
    s.cmd("send", w, "desktop", 4)

    def color(which):
        with open(paint, "w") as f:
            f.write(f"\033[{which}m\033[2J\033[H")

    def middle(who, card):
        x, y = card["x"] + card["width"] // 2, card["y"] + 70
        picture = shot_image(s.cmd("shot", "audience", who.id) if who else s.cmd("shot", "screen", screen_name(s)))
        return picture.convert("RGB").getpixel((x, y))
    red, green = (lambda c: c[0] > 90 and c[1] < 60), (lambda c: c[1] > 90 and c[0] < 90)
    s.cmd("sheet", alex.cursor, "mine")
    card = mine_rows(s, alex.cursor)[f"card-{w}"]
    color("41")
    wait_for(lambda: red(middle(alex, card)), "it to be red on the card", timeout=5)
    color("42")
    wait_for(lambda: green(middle(alex, card)), "it to be green on the card", timeout=5)
    # Under the switches that come up there is none.
    click_row(s, "share", alex.cursor)
    time.sleep(0.4)
    assert not green(middle(alex, card))
    alex.cmd("key", "Escape")
    wait_for(lambda: green(middle(alex, card)), "it to be there again", timeout=5)
    # An admin takes it from them: then there is nothing of it on their page.
    level(s, alex.cursor, "window", w, "nothing")
    wait_for(lambda: not mine_rows(s, alex.cursor, "card-") and not green(middle(alex, card)), "it to be gone", timeout=5)
    level(s, alex.cursor, "window", w, "default")

    # On the main screen, whoever has a picture of it has none of this.
    s.cmd("sheet", 1, "mine", "all")
    card = mine_rows(s, 1)[f"card-{w}"]
    wait_for(lambda: green(middle(None, card)), "it to be on the main screen", timeout=5)
    share, agent = lend(s, "windows=all", "claude")
    seen = shot_image(agent.cmd("shot", "screen", screen_name(s))).convert("RGB")
    assert not green(seen.getpixel((card["x"] + card["width"] // 2, card["y"] + 70)))
    s.alive()


def test_a_dialog_is_shared_with_its_window(s):
    """A dialog is for whom its window is, also one that came of what they did in it while they
    still could."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    app = Told(s, alex.cursor)
    letter = app.new("letter")
    titles = lambda who: {w.get("title", "a box") for w in who.see()["windows"]}
    assert s.windows()[letter]["opened_by"] == alex.who and titles(kim) == {"letter"}
    s.cmd("click", kim.cursor, *kim.spot("letter"))
    theirs = app.new("theirs", "letter")
    wait_for(lambda: titles(kim) == {"letter", "theirs"}, "a dialog")
    for level_, sees in (("nothing", set()), ("box", {"a box"}), ("see", {"letter", "theirs"})):
        s.cmd("person", "everyone", "shared", letter, level_)
        assert titles(kim) == sees and titles(alex) == {"letter", "theirs"}, (level_, titles(kim))
        assert not s.q.cmd("focus", kim.cursor, theirs)["ok"] or s.cursors()[kim.cursor]["focus"] != theirs
    s.cmd("person", "everyone", "shared", letter, "default")
    # So it is with what an admin says.
    level(s, kim.cursor, "window", letter, "nothing")
    assert titles(kim) == set() and titles(alex) == {"letter", "theirs"}
    level(s, kim.cursor, "window", letter, "use")
    s.cmd("click", kim.cursor, *kim.spot("theirs"))
    assert s.cursors()[kim.cursor]["focus"] == theirs
    s.alive()


def test_what_somebody_opens_is_shared_so(s):
    """Each says for themselves what others may do with all that they open from then on, and it
    is kept. What is open already stays as it is, until they say otherwise."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    gives = lambda who, *words: s.cmd("person", who.who, "gives", *words)
    mine = lambda who: next(p for p in s.cmd("people")["people"] if p["id"] == who.who)["gives"]
    kept = lambda: s.cmd("settings")["settings"].get("gives")
    titles = lambda who: {w.get("title", "a box") for w in who.see()["windows"]}

    def opened(who, title, x):
        w = s.spawn_window(who.cursor, f"foot -T {title} -w 500x300 cat")["id"]
        put(s, w, x, 150)
        return w
    first = opened(alex, "first", 20)
    assert mine(alex) is None and kept() is None
    gives(alex, "everyone", "nothing")
    assert mine(alex) == {"everyone": "nothing", "people": {}} and kept() == "n:Alex=*=nothing"
    second = opened(alex, "second", 540)
    opened(kim, "third", 1060)
    assert titles(kim) == {"first", "third"} and titles(alex) == {"first", "second", "third"}
    gives(alex, kim.who, "see")
    assert kept() == "n:Alex=*=nothing,n:Kim=see"
    assert titles(kim) == {"first", "third"}
    assert gives(alex, "now")["windows"] == 2
    assert titles(kim) == {"first", "second", "third"}
    assert s.windows()[first]["shared"] == s.windows()[second]["shared"] == {
        "everyone": "nothing", "people": {str(kim.who): "see"}}
    assert not s.q.cmd("click", kim.cursor, *kim.spot("second"))["ok"]
    # It goes with their name, and with whoever is forgotten.
    s.cmd("cursor-name", kim.cursor, text="Kim Two")
    assert kept() == "n:Alex=*=nothing,n:Kim Two=see"
    s.cmd("audience", kim.id, "end")
    s.cmd("person", kim.who, "forget")
    assert kept() == "n:Alex=*=nothing" and s.windows()[first]["shared"]["people"] == {}
    # What they have open when they go for good is no more open than it was.
    s.cmd("audience", alex.id, "end")
    s.cmd("person", alex.who, "forget")
    assert kept() is None and "opened_by" not in s.windows()[second]
    robin = Own(s, "Robin")
    assert titles(robin) == {"third"}
    s.alive()


def test_unreadable_desktop_permissions(s):
    """A damaged row closes just that desktop, including after saving another
    row. No named permissions from either side of the error survive."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    for who in (alex, kim):
        assert not s.q.cmd("desktop", who.cursor, 2)["ok"]
        assert not s.q.cmd("desktop", who.cursor, 3)["ok"]
        who.cmd("desktop", 4)
    s.cmd("desktop", 1, 2)  # (an admin is still free to put things right)
    s.cmd("person", alex.who, "desktop", screen_name(s), 1, "see")
    assert s.cmd("settings")["settings"]["desktop_access.HEADLESS-1"] == \
        "n:Alex=see|*=nothing|*=nothing|*=see,n:Kim=use"


test_unreadable_desktop_permissions.settings = (
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\n"
    "desktop_access.HEADLESS-1=|*=see,n:Alex=all,n:Kim=bad|*=bad,n:Kim=use|*=see,n:Kim=use\n")


def test_incomplete_sharing_defaults(s):
    """A name with its sharing instructions missing is a limit. It still
    applies to new windows and survives an unrelated edit."""
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    w = s.spawn_window(alex.cursor, "foot -T private -w 500x300 cat")["id"]
    assert s.windows()[w].get("shared") == {"everyone": "nothing", "people": {}}
    assert "private" not in {item.get("title") for item in kim.see()["windows"]}
    s.cmd("person", kim.who, "gives", "everyone", "box")
    assert s.cmd("settings")["settings"]["gives"] == "n:Alex=*=nothing|n:Kim=*=box|n:Sam=*=see"


test_incomplete_sharing_defaults.settings = (
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Sam|all|#102030\n"
    "gives=n:Alex|n:Gone|n:Sam=*=see\n")


def test_what_is_shared_that_cannot_be_read(s):
    """What was kept of it and is damaged gives nobody anything, and says nothing of the others."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert people["Alex"]["gives"]["everyone"] == "nothing"
    assert people["Kim"]["gives"] == {"everyone": "see", "people": {str(people["Alex"]["id"]): "use"}}
    assert people["Robin"]["gives"] is None
    s.cmd("person", people["Robin"]["id"], "gives", "everyone", "see")
    assert s.cmd("settings")["settings"]["gives"] == \
        "n:Alex=*=nothing|n:Kim=*=see,n:Alex=use|n:Robin=*=see"
    s.alive()


test_what_is_shared_that_cannot_be_read.settings = (
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Robin|all|#102030\n"
    "gives=n:Alex=*=what|n:Kim=*=see,n:Alex=use,n:Nobody=see|n:Gone=*=see\n")


def test_each_thing_by_itself(s):
    """To move a window, to type in it and to close it are three things. Each of them can
    be said without the others, of somebody at a screen of their own and of an agent."""
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    for by, who in ((s.q, alex.cursor), (agent, share["cursor"])):
        for word in ("move", "type", "close"):
            typed = os.path.join(s.dir, f"{word}-{who}")
            window = s.spawn_window(1, f"foot -T paper sh -c 'cat > {typed}'")["id"]
            put(s, window, 300, 200)
            s.cmd("move", 1, 1500, 850)
            level(s, who, "window", window, "see+" + word)
            box = lambda: s.windows().get(window)
            where = box()

            def at(dx, dy):
                if by is s.q:
                    return alex.spot("paper", dx, dy)
                return where["x"] + dx + (where["width"] if dx < 0 else 0), where["y"] + dy
            told = [w for w in by.cmd("windows")["windows"] if w["id"] == window][0]
            if by is agent:
                assert told["can"] == ["see", word] and told["level"] == ("use" if word == "type" else "see"), told
                assert told["usable"] == (word == "type"), told
            # In it.
            reply = by.cmd("click", who, *at(100, 100))
            assert reply["ok"] == (word == "type"), (word, reply)
            assert word == "type" or "may not click" in reply["error"], (word, reply)
            by.cmd("type", who, text="here\n")
            if word == "type":
                expect_file(typed, "here\n")
            else:
                assert s.cursors()[who]["focus"] is None and not read(typed), word
            # With its frame, and from the keyboard.
            reply = by.cmd("drag", who, *at(100, 10), *at(160, 50))
            if word == "move":
                wait_for(lambda: box()["x"] > where["x"] + 20, f"it to be moved: {who} {reply}")
                where = box()
                # By any place of it, as they cannot click in it: also an app that draws its
                # own title can be moved then.
                by.cmd("drag", who, *at(150, 200), *at(210, 240))
                wait_for(lambda: box()["x"] > where["x"] + 20, "it to be moved by what is in it")
                where = box()
            else:
                time.sleep(0.1)
                assert (box()["x"], box()["y"]) == (where["x"], where["y"]), word
            if by is agent:
                reply = by.cmd("tile", window, "left")
                assert reply["ok"] == (word == "move"), (word, reply)
                assert word == "move" or "not move" in reply["error"], (word, reply)
                by.cmd("tile", window, "none")
                where = box()
            by.cmd("key", who, "alt+q")
            by.cmd("key", who, "alt+m")
            time.sleep(0.1)
            assert box() and not box()["minimized"], word
            # Its button, and its menu.
            s.cmd("sheet", who, "window", window)
            rows = [r["id"] for r in (sheet(s, who) or {"rows": []})["rows"] if r.get("enabled")]
            assert ("close" in rows, "minimize" in rows) == (word == "close", word == "move"), (word, rows)
            s.cmd("sheet", who, "close")
            by.cmd("click", who, *at(-18, 14))
            if word == "close":
                wait_for(lambda: box() is None, "it to be closed")
            else:
                time.sleep(0.1)
                assert box(), word
                s.cmd("close", window)
                wait_for(lambda: box() is None, "it to go")
    s.alive()


test_each_thing_by_itself.env = {"QOO_AGENT_WINDOWS": None}


def test_a_window_that_is_only_to_move(s):
    """Whoever may move a window and not click in it is told so when they try. From the bar
    it comes and goes, and their keys stay in their own. What they may not do with others,
    to close one, is said there as well."""
    s.cmd("move", 1, 500, 300)
    paper = s.spawn_window(1, "foot -T paper -w 420x320 -e cat")["id"]
    put(s, paper, 700, 100)
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex", "1600x900")
    wire = Wire(alex.told["socket"])
    wire.mouse()

    def click(x, y, which=0, to=None):
        wire.move(x, y)
        wire.button(1, which)
        if to:
            wire.move(*to)
        wire.button(0, which)
        assert wire.sync(), wire.errors
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    said = lambda: tip()["showing"] and tip()["text"]
    focus = lambda: s.cursors()[alex.cursor]["focus"]
    box = lambda: s.windows()[paper]
    known = set(s.windows())
    alex.cmd("move", 300, 300)
    alex.cmd("spawn", "foot -T own -w 420x320 -e cat")
    own = wait_for(lambda: set(s.windows()) - known, "their own").pop()
    wait_for(lambda: focus() == own, "them to be in it")
    put(s, own, 100, 100)
    # As it comes, all but to close it.
    click(*alex.spot("paper", -18, 14))
    assert wait_for(said, "them to be told") == "You cannot close this window\nAn admin can let you"
    assert focus() == paper and box()
    click(*alex.spot("own", 100, 100))
    level(s, "Alex", "window", paper, "see+move")
    click(*alex.spot("paper", 200, 150))
    assert wait_for(said, "them to be told what they can do") == "You can only move this window\n" \
        "An admin can let you use it\nWhat you type goes to “own”", tip()
    assert focus() == own
    s.screenshot("told")
    # Carried off, there is nothing to say. Twice in the same place is not the title twice.
    x, y = alex.spot("paper", 200, 150)
    where = box()
    alex.cmd("move", 60, 700)
    wait_for(lambda: not tip()["showing"], "the note to go", timeout=8)
    click(x, y, to=(x + 80, y + 40))
    wait_for(lambda: (box()["x"], box()["y"]) == (where["x"] + 80, where["y"] + 40), "it to be moved")
    assert not tip()["showing"] and focus() == own
    click(*alex.spot("paper", 200, 150))
    click(*alex.spot("paper", 200, 150))
    assert box()["tile"] == "none" and box()["width"] == where["width"]
    # Nor is once on the title and once just under it. (Where one ends and the other begins
    # is found by what is told: the title is theirs to click.)
    for under in range(22, 34):
        for dy in (under, under + 3):
            click(*alex.spot("paper", 200, dy))
        time.sleep(0.45)
        assert (box()["tile"] == "none") or under + 3 <= 28, under
        if box()["tile"] != "none":
            s.cmd("tile", paper, "none")
            wait_for(lambda: box()["width"] == where["width"], "it to be as it was")
    # What is taken from them while they hold it is no click, once they let go.
    wait_for(lambda: not tip()["showing"], "the note to go", timeout=8)
    wire.move(*alex.spot("paper", 200, 150))
    wire.button(1)
    assert wire.sync()
    level(s, "Alex", "window", paper, "see+close")
    level(s, "Alex", "window", paper, "see+move")
    wire.button(0)
    assert wire.sync()
    time.sleep(0.1)
    assert not tip()["showing"], tip()
    # In the bar: away, and there again in front of theirs.
    put(s, own, box()["x"] - 60, box()["y"] - 40)
    s.cmd("focus", 1, own)
    button = alex.item("window", paper)
    click(*button)
    assert not box()["minimized"] and focus() == own
    click(*button)
    wait_for(lambda: box()["minimized"], "it to be put away")
    click(*button)
    wait_for(lambda: not box()["minimized"] and focus() == own, "it to be there again")
    click(*button, which=2)
    assert "cannot close" in tip()["text"] and box()
    # To close it, and no more.
    level(s, "Alex", "window", paper, "see+close")
    where = box()
    click(*alex.spot("paper", 100, 10), to=alex.spot("paper", 200, 60))
    assert (box()["x"], box()["y"]) == (where["x"], where["y"]) and "cannot move" in tip()["text"], tip()
    click(*alex.spot("paper", 200, 150))
    assert "You can only close this window" in tip()["text"], tip()
    right = alex.spot("paper", 100, 12)
    click(*right, which=1)
    menu = wait_for(lambda: sheet(s, alex.cursor), "its menu")
    assert [r["id"] for r in menu["rows"] if r["kind"] == "item" and r["enabled"]] == ["close"], menu
    s.cmd("sheet", alex.cursor, "close")
    click(*button, which=2)
    wait_for(lambda: paper not in s.windows(), "it to be closed")
    s.alive()


def test_the_overview_asks_who_may(s):
    """All desktops at once, on a screen where somebody is who is no admin. They do with a
    window there what they may do with it elsewhere; the desktops are not theirs to add."""
    a = s.terminal(1, os.path.join(s.dir, "a.txt"))["id"]
    s.cmd("move", 1, 1500, 850)
    two = s.new_cursor("Extra")
    s.cmd("person", person(s, two), "admin", "off")
    desk = lambda: s.windows()[a]["desktop"]
    count = len(overview(s)["desktops"]) or 4

    def at(what):
        if not overview(s)["open"]:
            overview(s, two, "on")
        settled(s)
        view = overview(s)
        return middle(view["new"] if what == "new" else view["desktops"][what] if isinstance(what, int) else
                      {w["id"]: w for w in view["windows"]}[a])

    def carry(to):
        s.cmd("move", two, *at("it"))
        s.cmd("button", two, "left", "down")
        s.cmd("move", two, *at(to))
        s.cmd("button", two, "left", "up")
        settled(s)
    for may_do in ("see", "see+type", "see+close"):
        level(s, two, "window", a, may_do)
        carry(2)
        assert desk() == 1, may_do
        carry("new")
        s.cmd("move", two, *at("new"))
        s.cmd("button", two, "left")
        assert desk() == 1 and len(overview(s)["desktops"]) == count, may_do
        if may_do != "see+close":
            s.cmd("move", two, *at("it"))
            s.cmd("button", two, "middle")
            time.sleep(0.2)
            assert a in s.windows(), may_do
    level(s, two, "window", a, "see+move")
    carry("new")  # (there is no such desktop, and they make none)
    assert desk() == 1 and len(overview(s)["desktops"]) == count
    carry(2)
    assert desk() == 3
    s.cmd("overview", two, "off")
    s.cmd("desktop", 1, 3)
    level(s, two, "window", a, "see+close")
    s.cmd("move", two, *at("it"))
    s.cmd("button", two, "middle")
    wait_for(lambda: a not in s.windows(), "it to be closed")
    s.alive()


def every_level():
    """Each thing there is to say, by the switches that are on then."""
    some = ("move", "type", "close", "open")
    for n in range(1 << len(some)):
        on = [word for k, word in enumerate(some) if n >> k & 1]
        yield "+".join(["see", *on])
    yield from ("nothing", "nothing+open", "box", "box+open")


def test_what_is_said_is_kept_as_it_is(s):
    """Any of the switches with any others: said of somebody, of a desktop and of a window,
    it is so, and it is written down in words that say the same when they are read."""
    window = s.spawn_window(1, "foot -T paper -e cat")["id"]
    who = s.cmd("person", "new", text="Alex")["person"]["id"]
    out = screen_name(s)
    kept = lambda: s.cmd("settings")["settings"]
    words = set()
    for said in every_level():
        s.cmd("person", who, "level", said)
        got = next(p for p in s.cmd("people")["people"] if p["id"] == who)
        assert set(got["can"]) == may(said) and got["opens"] == ("open" in may(said)), (said, got)
        word = kept()["person.1"].split("|")[1]
        assert may(word) == may(said), (said, word)
        words.add(word)
        s.q.cmd("person", who, "desktop", out, 2, "default")
        s.cmd("person", who, "level", "see")
        s.cmd("person", who, "desktop", out, 2, said)
        word = kept()["desktop_access." + out].split("|")[1].split("=")[1]
        assert may(word) == may(said), (said, word)
        s.cmd("person", who, "window", window, said)
        word = s.windows()[window]["access"]["people"][str(who)]
        # (Whoever may type in it: there is nothing to open in a window.)
        assert may(word, True) == may(said, True), (said, word)
    assert len(words) == 20 and {"nothing", "box", "see", "use", "all"} < words, words
    for wrong in ("see+", "+see", "see+see+fly", "default+see", "see move", "SEE", "see+default"):
        assert not s.q.cmd("person", who, "level", *wrong.split(" "))["ok"] or wrong == "see move", wrong
    s.alive()


def test_what_was_kept_is_read(s):
    """After a restart it is so as well; what is there from before there were switches
    says what it said then. A broken desktop row closes that desktop."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    want = {"Alex": "see+move", "Robin": "own", "Kim": "all", "Lou": "nothing+open", "Jo": "box+open",
            "Sam": "see", "Max": "see", "Pat": "use"}
    for name, level in want.items():
        assert set(people[name]["can"]) == may(level), (name, people[name])
    assert set(s.cmd("person", "new", text="Late")["person"]["can"]) == may("see+type+close")
    share = s.cmd("share", "new", "claude")["share"]
    assert set(share["can"]) == {"open"}, share
    qooers(s, people["Alex"]["id"])
    assert chosen_of(s, "level-") == {"see", "move"}
    labels = [sheet_row(s, f"desk-{n}")["label"] for n in (1, 2, 3, 4)]
    assert labels == ["Close", "Box, own apps", "Nothing", "All but close"], labels
    s.cmd("sheet", 1, "close")
    s.cmd("person", people["Alex"]["id"], "desktop", screen_name(s), 3, "nothing")
    kept = s.cmd("settings")["settings"]["desktop_access." + screen_name(s)]
    assert kept == "*=see+close|n:Alex=box+open|*=nothing,n:Alex=nothing|n:Alex=use+move", kept
    s.alive()


test_what_was_kept_is_read.settings = (
    "desktop_access.HEADLESS-1=*=see+close|n:Alex=box+open|n:Alex=see+m0ve|n:Alex=use+move\n"
    "person.1=Alex|see+move|#102030\nperson.2=Robin|see|#102030|opens\nperson.3=Kim|all|#102030\n"
    "person.4=Lou|nothing+open|#102030\nperson.5=Jo|box|#102030|opens\nperson.6=Sam|see+fly|#102030\n"
    "person.7=Max|see+|#102030\nperson.8=Pat|use|#102030\n"
    "people.level=see+type+close\nagent.windows=nothing+open\n")
test_what_was_kept_is_read.env = {"QOO_AGENT_WINDOWS": None}


def test_how_much_of_a_window(s):
    """Nothing, a box, a look, typing, all of it: what each of those is, in
    what an agent is told, in the pictures it takes and in what it can do."""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    front = red_terminal(s, 1)
    put(s, front, 700, 500)
    s.cmd("move", 1, 300, 200)
    mine = app.new("letter")
    box = s.windows()[mine]
    s.cmd("move", 1, 1500, 850)
    share, agent = lend(s, "windows=all", "claude")
    cid = share["cursor"]
    inside = box["x"] + 60, box["y"] + 80
    bar = panel_item(s, "window", mine)
    grey = (0x33, 0x38, 0x45)

    def told():
        return next((w for w in agent.cmd("windows")["windows"] if w["id"] == mine), None)

    def picture(*at):
        return shot_pixel(agent.cmd("shot", "cursor", cid), *at)
    shown = picture(*inside)
    assert grey not in (shown, picture(*bar)) and told()["title"] == "letter"

    # Type: in it, and not with its frame.
    level(s, cid, "window", mine, "use")
    app.listen()
    assert agent.cmd("click", cid, *inside)["ok"] and s.cursors()[cid]["focus"] == mine
    wait_for(lambda: app.heard("button"), "the click")
    for words in (("close", mine), ("minimize", mine), ("tile", mine, "left"), ("send", mine, "desktop", 2),
                  ("fullscreen", mine, "on")):
        reply = agent.cmd(*words)
        assert refused(reply, "denied") and ("close" if words[0] == "close" else "move") in reply["error"], (words, reply)
    level(s, cid, "window", front, "use")
    red = s.windows()[front]  # (this one has a frame that qoo draws)
    for words in (("drag", cid, red["x"] + 100, red["y"] + 10, red["x"] + 200, red["y"] + 90),
                  ("click", cid, red["x"] + red["width"] - 18, red["y"] + 12)):
        reply = agent.cmd(*words)
        assert refused(reply, "denied") and ("not move" if words[0] == "drag" else "not close") in reply["error"], (words, reply)
    assert s.windows()[front]["x"] == red["x"]
    agent.cmd("key", cid, "alt+q")
    agent.cmd("key", cid, "alt+m")
    agent.cmd("key", cid, "alt+shift+f")
    time.sleep(0.2)
    now = s.windows()[mine]
    assert [now[k] for k in ("x", "y", "minimized", "fullscreen", "tile")] == \
        [box[k] for k in ("x", "y", "minimized", "fullscreen", "tile")], now

    # Look: it is in the pictures, and that is all.
    level(s, cid, "window", mine, "see")
    assert s.cursors()[cid]["focus"] != mine and not told()["usable"]
    assert refused(agent.cmd("focus", cid, mine), "denied") and refused(agent.cmd("click", cid, *inside), "denied")
    agent.cmd("move", cid, 1300, 800)  # (its pointer was there)
    assert picture(*inside) == shown and picture(*bar) != grey

    # A box: where it is, and not what it is called or what is in it.
    level(s, cid, "window", mine, "box")
    seen = told()
    assert "letter" not in json.dumps(seen) and (seen["x"], seen["y"]) == (box["x"], box["y"]), seen
    assert "letter" not in json.dumps(agent.cmd("panel")) + json.dumps(agent.cmd("desktops"))
    assert picture(*inside) == picture(box["x"] + 200, box["y"] + 10) == picture(*bar) == grey
    assert agent.cmd("shot", "window", mine)["ok"] is False
    # What is over it is there to be seen, and hides nothing of itself.
    s.cmd("focus", 1, front)
    put(s, front, box["x"] + 30, box["y"] + 60)
    over = box["x"] + 200, box["y"] + 200
    wait_for(lambda: picture(*over)[0] > 120 > picture(*over)[1], "the red one over it")
    assert picture(box["x"] + 10, box["y"] + 200) == grey
    # (Its own menu says what it is called.)
    s.cmd("move", 1, 1200, 200)
    s.cmd("sheet", 1, "window", mine)
    menu = sheet(s)
    assert picture(menu["x"] + 30, menu["y"] + 20) == grey
    s.cmd("sheet", 1, "close")
    s.cmd("move", 1, *bar)
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)
    wait_for(lambda: tip()["showing"], "the note about it")
    assert picture(bar[0], 60) == grey
    s.cmd("move", 1, 1500, 850)

    # Nothing: it is not there.
    level(s, cid, "window", mine, "nothing")
    assert told() is None and picture(box["x"] + 10, box["y"] + 200) == grey
    assert "no such window" in agent.cmd("focus", cid, mine)["error"]
    # Nobody else was meant: the person sees and uses it.
    assert min(s.pixel("person", box["x"] + 10, box["y"] + 200)) >= 0 and \
        s.pixel("person", box["x"] + 10, box["y"] + 200)[:3] != grey

    # And back; what it opens itself is always its own.
    level(s, cid, "window", mine, "default")
    assert told()["usable"]
    level(s, cid, "level", "nothing")
    assert told() is None and not agent.cmd("spawn", cid, text="foot -T its")["ok"]
    level(s, cid, "level", "box")
    assert "letter" not in json.dumps(told())
    assert not agent.cmd("spawn", cid, text="foot -T its")["ok"]
    level(s, cid, "level", "see")
    assert not agent.cmd("spawn", cid, text="foot -T its")["ok"]  # (to look is to look)
    level(s, cid, "opens", "on")
    known = set(s.windows())
    assert agent.cmd("spawn", cid, text="foot -T its")["ok"]
    its = wait_for(lambda: set(s.windows()) - known, "its window").pop()
    assert usable(agent) == {its, front}  # (that one it was let use by name)
    s.alive()


def test_a_box_is_a_box_for_their_own_windows(s):
    """What somebody has opened is theirs where they may open apps. Where they may only
    look, or see a box, that goes for their own windows as well, as soon as it is said."""
    out = screen_name(s)
    grey = (0x33, 0x38, 0x45)
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", f"foot -T letter sh -c 'stty -echo; cat > {typed}'")
    letter = wait_for(lambda: set(s.windows()) - known, "the window").pop()
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == letter, "it to be theirs")
    s.type(alex.cursor, "one\n")
    wait_for(lambda: read(typed) == "one\n", "the first line")
    inside = alex.spot("letter", 150, 150)
    def pixel():
        alex.cmd("move", inside[0] + 120, inside[1] + 90)  # (their pointer has a colour too)
        return alex.pixel(*inside)
    shown = pixel()
    assert shown != grey
    said = lambda *words: s.cmd("person", alex.who, *words)
    has = lambda: s.cursors()[alex.cursor]["focus"] == letter
    try_it = lambda: s.q.cmd("click", alex.cursor, *inside) and has()

    for rung in ("box", "see"):
        said("desktop", out, 1, rung)
        assert not has() and not try_it(), rung
        s.q.cmd("type", alex.cursor, text="no\n")
        s.q.cmd("key", alex.cursor, "alt+q")
        assert (pixel() == grey) == (rung == "box"), rung
        assert ("letter" in json.dumps(alex.see()["windows"])) == (rung == "see"), alex.see()
        # It is still said whose it is, and nothing is lost of it.
        assert s.windows()[letter]["opened_by"] == alex.who and read(typed) == "one\n"
        said("desktop", out, 1, "default")
        assert try_it() and pixel() == shown, rung
    # The same for what is said in general; and for what is said of that desktop for everybody.
    said("level", "see")
    assert not try_it()
    said("desktop", out, 1, "use")
    assert try_it()  # (they may open apps here: so it is theirs, all of it)
    x = s.windows()[letter]["x"]
    alex.cmd("drag", *alex.spot("letter", 100, 10), *alex.spot("letter", 160, 10))
    wait_for(lambda: s.windows()[letter]["x"] > x + 20, "it to be moved")
    inside = alex.spot("letter", 150, 150)
    said("desktop", out, 1, "default")
    said("level", "all")
    s.cmd("person", "everyone", "desktop", out, 1, "box")
    assert not try_it() and pixel() == grey
    # "Own apps" is said of them in general, so what is said of the desktop counts
    # more, of everybody or of them; and where nothing is said of it, those are theirs.
    said("level", "see")
    said("opens", "on")
    assert not try_it() and pixel() == grey
    s.cmd("person", "everyone", "desktop", out, 1, "default")
    assert try_it() and pixel() != grey
    for rung in ("box", "see"):
        said("desktop", out, 1, rung)
        known = set(s.windows())
        assert not try_it() and not alex.s.q.cmd("spawn", alex.cursor, "foot")["ok"], rung
        assert set(s.windows()) == known
    said("desktop", out, 1, "default")
    assert try_it()
    said("opens", "off")
    assert not try_it()
    said("level", "all")
    s.cmd("person", "everyone", "desktop", out, 1, "box")
    # What is said of the window itself counts more, as ever.
    said("window", letter, "use")
    assert try_it()
    said("window", letter, "default")
    s.cmd("person", "everyone", "desktop", out, 1, "default")
    # Their page says what counts for it, and why.
    page = lambda: qooers(s, alex.who)
    word = lambda: page()[f"win-{letter}"]["label"]
    assert word() == "Everything, it is theirs"
    said("desktop", out, 1, "box")
    s.screenshot("own-box")
    assert (word(), page()["desk-1"]["label"], page()["why-1"]["label"]) == \
        ("Grey box, as its desktop", "Grey box", "set here"), page()
    click_row(s, f"win-{letter}")
    assert next(r for r in sheet(s)["rows"] if r["id"] == "pick-undo")["label"] == "As the desktop it is on"
    switch(s, "pick-", "use")
    s.cmd("key", 1, "Escape")
    assert word() == "Type" and try_it()
    said("window", letter, "default")
    said("desktop", out, 1, "default")
    s.cmd("person", "everyone", "desktop", out, 1, "see")
    assert (word(), page()["why-1"]["label"]) == ("Look only, as everybody", "as for all"), page()
    s.cmd("person", "everyone", "desktop", out, 1, "default")
    said("level", "see")
    assert word() == "Look only, as above" and page()["why-1"]["label"] == "as above", page()
    said("level", "all")
    s.cmd("sheet", 1, "close")
    # On every desktop it is on none of them: what is said in general counts.
    s.cmd("pin", letter, "desktops", "on")
    said("desktop", out, 1, "box")
    assert try_it()
    said("level", "see")
    assert not try_it()
    s.alive()


def test_what_comes_of_a_window_they_may_use(s):
    """Somebody may only look, and use one window. What that one opens is theirs as well.
    What was started before they were limited, and comes late, is not."""
    out = screen_name(s)
    s.cmd("move", 1, 500, 300)
    shared = s.spawn_window(1, "foot -T shared")["id"]
    s.cmd("move", 1, 1500, 850)
    alex = Own(s, "Alex")
    said = lambda *words: s.cmd("person", alex.who, *words)

    def comes(command, by="shared"):
        known = set(s.windows())
        alex.cmd("click", *alex.spot(by, 150, 150))
        s.type(alex.cursor, command + "\n")
        return known

    said("level", "see")
    said("window", shared, "use")
    known = comes("foot -T second &")
    second = wait_for(lambda: set(s.windows()) - known, "the second one").pop()
    assert s.windows()[second]["opened_by"] == alex.who
    alex.cmd("click", *alex.spot("second", 100, 100))
    assert s.cursors()[alex.cursor]["focus"] == second
    s.cmd("close", second)
    wait_for(lambda: second not in s.windows(), "it to go")
    said("window", shared, "default")
    said("level", "all")
    known = comes("(sleep 1; foot -T late) &")
    said("desktop", out, 1, "box")
    late = wait_for(lambda: set(s.windows()) - known, "the late one").pop()
    time.sleep(0.2)
    assert "late" not in json.dumps(alex.see()["windows"]), alex.see()
    for w in alex.see()["windows"]:
        s.q.cmd("click", alex.cursor, w["x"] + w["width"] // 2, w["y"] + w["height"] // 2)
        assert s.cursors()[alex.cursor]["focus"] is None, w
    assert late in s.windows()
    s.alive()


def test_what_is_said_of_whom(s):
    """For everyone, or one by one; for a window, a desktop or everywhere. The
    nearest counts, and what is said of one before what is said of all."""
    out = screen_name(s)
    a = s.spawn_window(1, "foot -T a")["id"]
    s.cmd("move", 1, 1500, 850)
    share, one = lend(s, "windows=all", "one")
    other, two = lend(s, "windows=all", "two")
    first, second = share["cursor"], other["cursor"]
    can = lambda: (a in usable(one), a in usable(two))
    assert can() == (True, True)
    level(s, "everyone", "desktop", out, 1, "see")
    assert can() == (False, False)
    level(s, first, "desktop", out, 1, "use")
    assert can() == (True, False)
    level(s, "everyone", "window", a, "all")
    assert can() == (True, True)
    level(s, second, "window", a, "see")
    assert can() == (True, False)
    level(s, "everyone", "desktop", out, 1, "default")
    level(s, first, "desktop", out, 1, "default")
    level(s, "everyone", "window", a, "default")
    level(s, second, "window", a, "default")
    level(s, second, "level", "box")
    assert can() == (True, False)
    # One who was let look is not let more by it; and what is open to everyone is
    # not open to a guest from elsewhere, to whom each window is opened by itself.
    looks = s.cmd("share", "new-view", "three")["share"]
    three = qooctl.Qoo(s.env["QOO_SOCKET"])
    three.raw("as " + looks["token"])
    level(s, looks["cursor"], "level", "all")
    level(s, "everyone", "window", a, "all")
    assert [w["id"] for w in three.cmd("windows")["windows"]] == [a] and a not in usable(three)
    kim = s.cmd("audience", "new", "input=on", out, 1, "Kim")["audience"]["id"]
    assert not s.cmd("audience", kim, "see")["windows"]
    s.cmd("audience", kim, "window", a, "shown")
    assert len(s.cmd("audience", kim, "see")["windows"]) == 1
    s.cmd("audience", kim, "end")
    level(s, "everyone", "window", a, "default")
    # A person at the main screen is an admin, whom none of that is about.
    level(s, "everyone", "window", a, "see")
    s.cmd("focus", 1, a)
    assert s.cursors()[1]["focus"] == a and can() == (False, False)
    for words in (("0", "level", "all"), ("99", "level", "all"), ("everyone", "level", "all"), ("everyone",),
                  (person(s, first), "level", "some"), (person(s, first), "level", "default"),
                  (person(s, first), "admin", "on"), (person(s, 1), "admin", "off"), (person(s, first), "forget"),
                  (person(s, first), "window", 999, "see"), (person(s, first), "desktop", out, 9, "see"),
                  (person(s, first), "desktop", "nowhere", 1, "see"), (person(s, first), "opens", "perhaps")):
        assert s.q.cmd("person", *words)["ok"] is False, words
    # None of this is for a program to say.
    assert refused(one.cmd("person", person(s, first), "level", "all"), "denied")
    assert one.cmd("people")["ok"] is False
    s.alive()


def test_who_is_here_on_a_phone(s):
    """A viewer has no cursor. Only your own row opens a menu, with a tap
    anywhere in it or by going there with the keys."""
    alex = Own(s, "Alex", "390x844", home=True)
    s.cmd("audience", "new", "input=off", screen_name(s), 1, "Robin")
    c = alex.cursor
    for keys in (False, True):
        alex.cmd("sheet", "qooers")
        people = [r for r in sheet(s, c)["rows"] if r["id"].startswith("person-")]
        viewer = next(r for r in people if r["label"] == "Robin")
        assert viewer["value"] == "Look only", viewer
        assert [r["id"] for r in people if r["enabled"]] == [f"person-{alex.who}"]
        if keys:
            alex.cmd("key", "Tab")
            alex.cmd("key", "Return")
        else:
            click_row(s, f"person-{alex.who}", c)
        assert {"rename", "colour"} <= set(ids(s, alex))
        alex.cmd("key", "Escape")


def test_somebody_who_is_no_admin(s):
    """A second person at the main screen is held to what was said of them: with
    the mouse, in the menus, in the settings and with the keys."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T mine")["id"]
    box = s.windows()[a]
    two = s.new_cursor("Alex")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "level", "use")
    title = box["x"] + 100, box["y"] + 12
    s.cmd("click", two, box["x"] + 60, box["y"] + 90)
    assert s.cursors()[two]["focus"] == a
    s.q.cmd("drag", two, *title, title[0] + 100, title[1] + 80)
    s.cmd("key", two, "alt", "down")  # (with that held, a window is carried by any part of it)
    s.q.cmd("drag", two, box["x"] + 90, box["y"] + 90, box["x"] + 190, box["y"] + 150)
    s.cmd("key", two, "alt", "up")
    for chord in ("alt+q", "alt+m", "alt+f", "alt+Left"):
        s.cmd("key", two, chord)
    s.cmd("move", two, *title)
    assert "not move" in s.q.cmd("button", two, "right")["error"]
    time.sleep(0.2)
    now = s.windows()[a]
    assert (now["x"], now["y"], now["width"], now["minimized"]) == (box["x"], box["y"], box["width"], False), now
    assert not s.cursors()[two]["launcher"]
    # Settings: who is here, and nothing to say about them but their own name.
    s.cmd("sheet", two, "settings", "general")
    page = sheet(s, two)
    assert page["page"] == "qooers" and not [r for r in page["rows"] if r.get("cells")], page
    assert "tail" in sheet_row(s, f"person-{who}", two) and "tail" not in sheet_row(s, f"person-{person(s, 1)}", two)
    click_row(s, f"person-{who}", two, part="tail")
    assert {r["id"] for r in sheet(s, two)["rows"] if r["kind"] == "item"} == {"rename", "colour", "settings"}
    s.cmd("sheet", two, "close")
    # The one who may says how much, in that one's menu.
    s.cmd("sheet", 1, "person", who)
    s.screenshot("person")
    pick(s, "level", "see")
    wait_for(lambda: s.cursors()[two]["focus"] is None, "it to be put out of the window")
    s.q.cmd("click", two, box["x"] + 60, box["y"] + 90)
    before = set(s.windows())
    s.cmd("key", two, "alt+Return")
    s.cmd("key", two, "alt+space")
    s.cmd("sheet", 1, "person", who)
    time.sleep(0.3)
    assert s.cursors()[two]["focus"] is None and set(s.windows()) == before
    # (What there is to search is what they see. Nothing is started from there.)
    s.type(two, "foot")
    menu = sheet(s, two)
    assert menu["query"] == "foot" and not menu["results"] and menu["run_row"] == -1, menu
    s.cmd("key", two, "Return")
    time.sleep(0.3)
    assert s.cursors()[two]["focus"] is None and set(s.windows()) == before
    s.cmd("launcher", two, "close")
    pick(s, "level", "all")
    s.cmd("drag", two, *title, title[0] + 100, title[1] + 80)
    wait_for(lambda: (s.windows()[a]["x"], s.windows()[a]["y"]) == (box["x"] + 100, box["y"] + 80), "it to be moved")
    s.alive()


def test_nobody_is_stuck_on_a_closed_desktop(s):
    """Kept off the desktop they are on, somebody at the main screen goes to
    another; where others stay, they have the bar to leave by."""
    out = screen_name(s)
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T mine")["id"]
    box = s.windows()[a]
    two = s.new_cursor("Alex")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("move", two, 900, 600)
    s.cmd("person", who, "desktop", out, 1, "nothing")
    assert s.cmd("desktops")["screens"][0]["current"] == 1  # (the other one is on it still)
    # Nothing on it is theirs to touch...
    s.q.cmd("click", two, box["x"] + 60, box["y"] + 90)
    assert s.cursors()[two]["focus"] is None
    # ...and the way out is.
    s.cmd("click", two, *panel_item(s, "desktop", 2))
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[two]["here"]
    s.cmd("click", two, *panel_item(s, "desktop", 1))
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    s.cmd("person", who, "desktop", out, 1, "default")
    # Alone there: the screen turns.
    s.cmd("person", who, "admin", "on")
    s.cmd("person", person(s, 1), "admin", "off")
    for cursor in (1, two):
        s.cmd("desktop", cursor, 2)
    s.cmd("cursor-remove", two)
    other = s.new_cursor("Admin")
    s.cmd("cursor-remove", other)
    s.cmd("person", person(s, 1), "desktop", out, 2, "nothing")
    wait_for(lambda: s.cmd("desktops")["screens"][0]["current"] != 2, "the screen to turn")
    assert s.cursors()[1]["here"]
    # Never the last one they have.
    for d in (3, 4):
        s.cmd("person", person(s, 1), "desktop", out, d, "nothing")
    assert s.q.cmd("person", person(s, 1), "desktop", out, 1, "nothing")["ok"] is False
    s.alive()


def test_an_admin_is_not_limited(s):
    """An admin may do everything. Nothing can be said that takes any of it away, and
    what was said of them before they were one sleeps until they are none again."""
    out = screen_name(s)
    a = s.spawn_window(1, "foot -T mine")["id"]
    alex = Own(s, "Alex")
    kept = lambda: s.cmd("person", alex.who, "admin", "off")
    closed = lambda: [alex.cursor in ones for ones in desktops_of(s, "closed")]
    s.cmd("person", alex.who, "admin", "on")
    for words in (("desktop", out, 2, "nothing"), ("desktop", out, 2, "use"), ("window", a, "see")):
        told = s.q.cmd("person", alex.who, *words)
        assert told["ok"] is False and "admin" in told["error"], told
    assert "admin" in s.q.cmd("desktop-open", out, 2, alex.cursor, "off")["error"]
    # Nor is there anything about it in the menus: what is said there is for the others.
    s.cmd("sheet", 1, "person", alex.who)
    rows = {r["id"] for r in sheet(s)["rows"]}
    assert "admin" in rows and not [r for r in rows if r.startswith(("desk-", "win-", "only", "level", "opens"))], rows
    for about in (("window", a), ("desktop", out, 1)):
        s.cmd("sheet", 1, *about)
        rows = sheet(s)["rows"]
        assert [r["id"] for r in rows if r["id"].startswith("who-")] == ["who-everyone"], rows
        assert [r for r in rows if r["label"].startswith("Admins may do everything")], rows
    s.cmd("sheet", 1, "close")
    # What is said of everybody is not said of them, either.
    s.cmd("person", "everyone", "window", a, "nothing")
    assert [w["title"] for w in alex.see()["windows"]] == ["mine"]
    s.cmd("person", "everyone", "window", a, "default")
    # No admin, they are held to what is said of them; and that is there still
    # when they have been one for a while.
    kept()
    s.cmd("person", alex.who, "desktop", out, 2, "nothing")
    s.cmd("person", alex.who, "window", a, "box")
    assert closed() == [False, True, False, False] and alex.see()["windows"][0].get("box")
    s.cmd("person", alex.who, "admin", "on")
    assert closed() == [False] * 4 and alex.see()["windows"][0]["title"] == "mine"
    s.cmd("desktop", alex.cursor, 2)
    assert alex.desktop() == 2
    kept()
    assert closed() == [False, True, False, False] and alex.desktop() != 2
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("person", alex.who, "desktop", out, 2, "default")  # (to take it back is no limit)
    kept()
    assert closed() == [False] * 4
    # Kept to one desktop, and an admin: they may go anywhere.
    s.cmd("desktop", alex.cursor, 3)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    assert closed() == [True, True, False, True]
    click_row(s, "admin")
    assert closed() == [False] * 4 and not [r for r in sheet(s)["rows"] if r["id"] in ("only", "all")]
    s.cmd("desktop", alex.cursor, 1)
    assert alex.desktop() == 1
    # A guest is shown one thing, and is never an admin.
    s.cmd("sheet", 1, "close")
    guest = Guest(s)
    assert "guest" in s.q.cmd("person", person(s, guest.cursor), "admin", "on")["error"]
    s.alive()


def test_what_sleeps_is_not_told(s):
    """What was said of somebody who is an admin by now is not in a window's title, nor
    does it keep the window from being found; and it is both once they are none."""
    s.cmd("move", 1, 450, 350)
    w = s.spawn_window(1, "foot -T casebook sleep 600")["id"]
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "off")
    box = s.windows()[w]
    s.cmd("move", 1, 1500, 800)

    def title(name):
        s.cmd("focus", 1, w)
        return Image_open(s.screenshot(name)).crop((box["x"], box["y"],
            box["x"] + box["width"], box["y"] + 26)).tobytes()

    def found():
        s.cmd("send", w, "desktop", 2)
        rows = [r["title"] for r in find_rows(s, 1, "caseb")["windows"]]
        s.cmd("launcher", 1, "close")
        s.cmd("send", w, "desktop", 1)
        return rows
    plain = title("plain")
    assert found() == ["casebook"] and title("back") == plain
    s.cmd("person", alex.who, "window", w, "see")
    said = title("said")
    assert said != plain, "nothing in the title"
    assert found() == []
    for _ in range(2):
        s.cmd("person", alex.who, "admin", "on")
        assert title("asleep") == plain and found() == ["casebook"]
        for _ in range(2):  # (made anew for another reason, it is the same)
            s.cmd("pin", w, "top")
        assert title("anew") == plain
        s.cmd("person", alex.who, "admin", "off")
        assert title("again") == said and found() == []
    s.alive()


def test_who_is_no_admin_is_none_the_next_time(s):
    """Somebody with a mouse of their own at the main screen is no admin, and off a
    desktop. So it is after a restart. The first one there always is an admin."""
    home, out = Reopening(s), screen_name(s)
    admin = lambda q, c: next(p for p in q.cmd("people")["people"] if p["id"] == person(q, c))["admin"]
    with home.session("first") as q:
        two = q.new_cursor("two")
        q.cmd("person", person(q, two), "admin", "off")
        q.cmd("person", person(q, two), "desktop", out, 2, "nothing")
        three = q.new_cursor("three")
        q.cmd("person", person(q, three), "admin", "off")
    with open(home.env["QOO_SETTINGS"]) as f:
        text = f.read()
    with open(home.env["QOO_SETTINGS"], "w") as f:
        f.write(text.replace("|c:2=nothing", "c:1=nothing|c:2=nothing"))
    with home.session("again") as q:
        two, three = q.new_cursor("two"), q.new_cursor("three")
        assert [admin(q, c) for c in (1, two, three)] == [True, False, False]
        # (What was said of an admin, while that could be done, does not count.)
        assert desktops_of(q, "closed") == [[], [two], [], []] and q.cmd("desktops")["screens"][0]["current"] == 1
        q.cmd("person", person(q, three), "admin", "on")
        # Taken away on purpose: who has that number next is somebody else.
        q.cmd("cursor-remove", two)
        assert admin(q, q.new_cursor("another"))
    # Before that was kept, there was only what was said of them.
    with open(home.env["QOO_SETTINGS"], "w") as f:
        f.write("".join(line for line in text.splitlines(True) if not line.startswith("seat.")))
    with home.session("older") as q:
        assert [admin(q, q.new_cursor(name)) for name in ("two", "three")] == [False, True]


def test_the_main_screen_has_one_name(s):
    """Whoever is at the main screen is a number until they are given a name. Where that
    screen is its owner's alone it is called what it is, wherever that is read."""
    me, robin = person(s, 1), Own(s, "Robin")
    s.cmd("person", robin.who, "admin", "off")  # (who has the list in Settings; an admin has the app)
    pill = lambda: next(i for i in s.cmd("panel")["items"] if i["kind"] == "cursor" and i["id"] == 1)

    def names():
        s.cmd("sheet", 1, "person", me)
        menu = sheet(s)["title"].split("  ")[0]
        s.cmd("sheet", 1, "close")
        s.cmd("sheet", robin.cursor, "settings", "qooers")
        page = sheet_row(s, f"person-{me}", robin.cursor)["label"]
        s.cmd("sheet", robin.cursor, "close")
        s.cmd("move", 1, 700, 500)
        s.cmd("move", 1, *panel_item(s, "cursor", 1))
        tip = wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == 1)["text"], "the note")
        return menu, page, tip.split("\n")[0].removesuffix(" (you)")
    assert names() == ("1",) * 3
    narrow = pill()["width"]
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    assert names() == ("Main screen",) * 3 and pill()["width"] > narrow + 40
    s.screenshot("named")
    assert qooers(s, me)[f"person-{me}"]["label"] == "Main screen"
    s.cmd("sheet", 1, "close")
    s.cmd("cursor-name", 1, "Desk")
    assert names() == ("Desk",) * 3
    s.alive()


def test_nobody_is_left_behind_by_what_is_said_of_them(s):
    """What somebody may do in general is less from now on, and one desktop is
    open to them all the same: that is where they are then. So it is for those
    with a screen of their own, for agents and for the main screen."""
    out = screen_name(s)
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    for who, cursor in ((alex.who, alex.cursor), (person(s, share["cursor"]), share["cursor"])):
        s.cmd("desktop", cursor, 3)
        s.cmd("person", who, "desktop", out, 2, "use")
        assert s.cursors()[cursor]["desktop"] == 3
        s.cmd("person", who, "level", "nothing")
        assert s.cursors()[cursor]["desktop"] == 2, s.cursors()[cursor]
        assert s.q.cmd("desktop", cursor, 3)["ok"] is False or s.cursors()[cursor]["desktop"] == 2
    # Somebody who is no admin any more is held to it from then on.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("desktop", alex.cursor, 4)
    assert alex.desktop() == 4
    s.cmd("person", alex.who, "admin", "off")
    assert alex.desktop() == 2
    # The main screen turns, if all who are at it are kept off what it shows.
    robin = Own(s, "Robin")
    s.cmd("person", robin.who, "admin", "on")
    me = person(s, 1)
    s.cmd("person", me, "admin", "off")
    s.cmd("person", me, "desktop", out, 2, "see")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("person", me, "level", "nothing")
    assert s.cmd("desktops")["screens"][0]["current"] == 2
    s.alive()


def test_somebody_shows_themselves_out(s):
    """By their own hand, in their own menu and with their own mouse: which is
    being listened to just then. Or their cursor is removed by its number."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    for how in ("menu", "bar"):
        wire = Wire(alex.now()["socket"])
        wire.mouse()
        if how == "menu":
            s.cmd("sheet", alex.cursor, "qooer", alex.cursor)
            row = sheet_row(s, "end", alex.cursor)
            at, button = (row["x"] + row["width"] // 2, row["y"] + row["height"] // 2), 0x110
        else:
            at, button = alex.item("cursor", alex.cursor), 0x112
        # (All of it at once, and more after it.)
        wire.move(*at, 1200, 760)
        for state in (1, 0):
            wire.say(wire.pointer, 2, "III", 1, button, state)
            wire.say(wire.pointer, 4)
        try:
            for i in range(20):
                wire.move(300 + i, 300, 1200, 760)
            wire.sync()
        except OSError:
            pass  # (hung up on)
        s.alive()
        if how == "menu":
            wait_for(lambda: not s.cmd("audiences")["audiences"], "the screen to be gone")
            assert list(s.cursors()) == [1]
            alex = Own(s, "Alex")
    s.cmd("audiences")
    if not alex.now():
        alex = Own(s, "Alex")
    s.cmd("cursor-remove", alex.cursor)
    assert not s.cmd("audiences")["audiences"] and list(s.cursors()) == [1]
    again = Own(s, "Alex")
    assert again.who == alex.who and again.picture()
    s.alive()


def test_people_after_a_missing_row(s):
    """A gap or a broken line does not end the list. Saving compacts it,
    so an old copy at the far end cannot bring somebody back."""
    known = lambda q: {p["name"]: p for p in q.cmd("people")["people"] if p["known"]}
    assert set(known(s)) == {"Alex", "Sam", "Robin"}
    s.cmd("person", known(s)["Alex"]["id"], "level", "box")
    saved = read(s.env["QOO_SETTINGS"])
    assert saved.count("person.") == 3 and "person.65" not in saved
    again = Session("people-after-gap", settings=saved)
    try:
        levels = {name: p["level"] for name, p in known(again).items()}
        assert levels == {"Alex": "box", "Sam": "see", "Robin": "nothing"}, levels
    finally:
        again.close()


test_people_after_a_missing_row.settings = (
    "person.1=Alex|all|#102030\nperson.2=broken\nperson.3=Sam|see|#324567\n"
    "person.65=Robin|nothing|#987654\n")


def test_people_without_a_level(s):
    """Only the old name and colour together meant full access."""
    def check(q):
        people = {p["name"]: p for p in q.cmd("people")["people"] if p["known"]}
        assert people["Robin"]["level"] == "all"
        for name in ("Empty", "Short", "Extra", "Unknown", "Partial", "Missing"):
            assert set(people[name]["can"]) == may("see"), people[name]
        assert people["Robin"]["color"] == "#abcdef"
    check(s)
    s.cmd("person", "new", "Kim")
    again = Session("people-no-level", settings=read(s.env["QOO_SETTINGS"]))
    try:
        check(again)
    finally:
        again.close()


test_people_without_a_level.settings = (
    "person.1=Robin|#aBcDeF\nperson.2=Empty||\nperson.3=Short|#abc\n"
    "person.4=Extra|#123456|opens\nperson.5=Unknown|#12g456\n"
    "person.6=Partial|all?|#123456\nperson.7=Missing||#123456|opens\n")


def test_people_are_written_together(s):
    """One change in a list of people replaces the settings file just once."""
    people = [s.cmd("person", "new", text=f"Desk {n}")["person"] for n in range(6)]
    path = s.env["QOO_SETTINGS"]
    with one_replacement(path):
        s.cmd("person", people[2]["id"], "level", "see")
    saved = read(path)
    assert saved.count("person.") == len(people) and "Desk 2|see|" in saved
    s.alive()


test_people_are_written_together.settings = ""


def test_qooers_says_when_a_list_is_full(s):
    """A seat and a saved person can need separate rows. When the last
    row goes, the next change is explained, and can be retried."""
    other = s.new_cursor("Extra")
    who = person(s, other)
    s.cmd("person", who, "admin", "off")
    window = s.spawn_window(other, "foot -T Notes cat")["id"]
    out = screen_name(s)
    for n in range(64):
        saved = s.cmd("person", "new", text=f"Desk {n}")["person"]["id"]
        s.cmd("person", saved, "desktop", out, 2, "see")
        s.cmd("person", saved, "window", window, "see")

    def try_both():
        qooers(s, who)
        for row in ("desk-2", f"win-{window}"):
            click_row(s, row)
            click_row(s, "pick-close")
            s.cmd("key", 1, "Escape")
        s.cmd("sheet", 1, "close")

    try_both()
    notices = [n["body"] for n in s.notifications() if n["summary"] == "That was not done"]
    for what in ("window", "desktop"):
        assert any(what in notice and "full" in notice for notice in notices), notices
    assert str(who) not in s.windows()[window]["access"]["people"]
    s.cmd("person", saved, "forget")
    try_both()
    assert s.windows()[window]["access"]["people"][str(who)] == "use+move"
    assert f"c:{other}=use" in s.cmd("settings")["settings"]["desktop_access." + out]
    s.alive()


def test_many_named_accounts(s):
    """The last account still has its own rights after removing one in
    the middle, filling that place and starting again."""
    s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
    accounts = [s.cmd("person", "named", text=f"Desk {n}")["person"] for n in range(1, 64)]
    last = accounts[-1]
    out = screen_name(s)
    for account in accounts:
        s.cmd("person", account["id"], "desktop", out, 2, "see")
    assert "Too many" in s.q.cmd("person", "named", "Extra")["error"]
    assert s.cmd("person", "named", text=last["name"])["person"]["account"] == last["account"]
    removed = accounts[30]
    s.cmd("person", removed["id"], "forget")
    extra = s.cmd("person", "named", "Extra")["person"]
    s.cmd("person", extra["id"], "desktop", out, 2, "box")
    saved = read(s.env["QOO_SETTINGS"])
    assert removed["account"] not in saved
    again = Session("many-named", settings=saved)
    try:
        kept = {p["name"]: p["account"] for p in again.cmd("people")["people"] if p["named"]}
        assert len(kept) == 63 and removed["name"] not in kept
        assert kept[last["name"]] == last["account"] and kept["Extra"] == extra["account"]
        rights = again.cmd("settings")["settings"]["desktop_access." + out]
        assert f"n:{last['name']}=see" in rights and "n:Extra=box" in rights
    finally:
        again.close()


test_many_named_accounts.settings = ""


def test_first_owner_at_capacity(s):
    """A full list of people with individual settings still has room for
    the machine's first owner, without forgetting somebody to make space."""
    known = lambda q: {p["name"]: p for p in q.cmd("people")["people"] if p["known"]}
    before = known(s)
    assert len(before) == 64
    assert "name" in s.q.cmd("person", "new", text=" | ")["error"]
    assert "Too many" in s.q.cmd("person", "new", text="Extra")["error"]
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    assert owner["owner"] and owner["admin"]
    assert known(s).keys() == before.keys() | {"Owner"}
    assert "Too many" in s.q.cmd("person", "named", "Extra")["error"]
    assert "cannot be used" in s.q.cmd("person", "named", text=" | ")["error"]
    saved = read(s.env["QOO_SETTINGS"])
    again = Session("owner-at-capacity", settings=saved)
    try:
        assert known(again).keys() == known(s).keys()
        assert known(again)["Owner"]["owner"]
        assert all(known(again)[name]["level"] == "see" for name in before)
    finally:
        again.close()


test_first_owner_at_capacity.settings = "".join(
    f"person.{n}=Desk {n}|see|#778899\n" for n in range(1, 65))


def test_people_are_known_by_name(s):
    """What was said of somebody is so the next time; a name is one line, and
    whoever is forgotten is somebody new."""
    who = {p["name"]: p for p in s.cmd("people")["people"]}
    assert set(who) == {"1", "Alex", "Robin"}, who
    assert (who["Alex"]["level"], who["Alex"]["color"], who["Alex"]["known"]) == ("see", "#102030", True)
    assert who["Robin"]["level"] == "all" and not who["Robin"]["here"]
    settings = lambda: s.cmd("settings")["settings"]
    odd = s.cmd("person", "new", text="  Sam | the, \"first\"=  \u202e\ufeff")["person"]
    assert odd["name"] == "Sam the first" and settings()["person.3"].startswith("Sam the first|use+move|#")
    assert s.cmd("person", "new", text="Alex")["person"]["id"] == who["Alex"]["id"]
    s.cmd("person", odd["id"], "level", "box")
    s.cmd("person", who["Alex"]["id"], "desktop", screen_name(s), 2, "nothing")
    assert settings()["person.3"].startswith("Sam the first|box|")
    assert settings()["desktop_access." + screen_name(s)] == "*=see|n:Alex=nothing||"
    qooers(s, odd["id"])
    assert chosen_of(s, "level-") == {"box"}
    click_row(s, f"person-{who['Alex']['id']}")
    click_row(s, "forget")
    click_row(s, "confirm")
    assert "Alex" not in {p["name"] for p in s.cmd("people")["people"]}
    assert settings()["person.1"].startswith("Robin|") and "person.3" not in settings()
    assert settings()["desktop_access." + screen_name(s)] == "*=see|||"
    assert set(s.cmd("person", "new", text="Alex")["person"]["can"]) == may("use+move")
    assert s.q.cmd("person", "new", text=" | ")["ok"] is False
    for n in range(72):
        s.q.cmd("person", "new", text=f"Number {n}")
    assert len([p for p in s.cmd("people")["people"] if p["known"]]) == 64
    # One more: whoever has been gone longest is forgotten for it, if nobody
    # ever said anything about them.
    known = lambda: [p["name"] for p in s.cmd("people")["people"] if p["known"]]
    was = known()
    s.cmd("person", "new", text="One more")
    assert len(known()) == 64 and "One more" in known() and "Robin" not in known(), (was, known())
    # (Not the next two: one may only see boxes, one is kept off a desktop.)
    oldest = [p for p in s.cmd("people")["people"] if p["known"] and p["name"] != "Sam the first"][:2]
    s.cmd("person", oldest[0]["id"], "desktop", screen_name(s), 2, "nothing")
    s.cmd("person", "new", text="And one")
    assert len(known()) == 64 and {"And one", "Sam the first", oldest[0]["name"]} <= set(known()), known()
    assert oldest[1]["name"] not in known()
    for p in s.cmd("people")["people"]:
        if p["known"]:
            s.cmd("person", p["id"], "level", "see")
    assert s.q.cmd("person", "new", text="Too many")["ok"] is False and "Too many" not in known()
    s.alive()


test_people_are_known_by_name.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=*=see|||\n"
    "person.1=Alex|see|#102030\nperson.2=Robin|#102030\n")


def test_removing_a_place_forgets_its_name_and_colour(s):
    """Whoever is given the number next is somebody else."""
    two = s.new_cursor()
    before = s.cursors()[two]
    s.cmd("cursor-name", two, "Bench")
    s.cmd("cursor-color", two, "#123456")
    assert s.cmd("settings")["settings"][f"qooer.{two}"] == "Bench|#123456"
    s.cmd("cursor-remove", two)

    def check(q):
        assert q.new_cursor() == two
        now = q.cursors()[two]
        assert (now["name"], now["color"]) == (before["name"], before["color"]), now
        settings = q.cmd("settings")["settings"]
        assert f"qooer.{two}" not in settings and settings["qooer.3"] == "Desk|#102030"

    check(s)
    again = Session("removed-name", settings=read(s.env["QOO_SETTINGS"]))
    try:
        check(again)
    finally:
        again.close()


test_removing_a_place_forgets_its_name_and_colour.settings = "qooer.3=Desk|#102030\n"


def test_cursor_removed_while_a_monitor_is_away(s):
    """Removing a seat also removes its exceptions on unplugged monitors.
    A new mouse with the same number starts fresh."""
    def admin(q, cursor):
        who = person(q, cursor)
        return next(p["admin"] for p in q.cmd("people")["people"] if p["id"] == who)

    two = s.new_cursor("Second")
    assert two == 2 and not admin(s, two)
    s.cmd("cursor-remove", two)

    def check(q):
        settings = q.cmd("settings")["settings"]
        assert settings["desktop_access.HDMI-A-1"] == "n:c:2=see,c:20=box||*=see|", settings
        assert "desktop_access.DP-1" not in settings
        assert "desktop_access.HEADLESS-1" not in settings
        assert settings["desktop_closed.DP-2"] == "|20||12", settings
        assert "desktop_closed.DP-3" not in settings
        another = q.new_cursor("Another")
        assert another == two and admin(q, another)

    check(s)
    again = Session("removed-seat", settings=read(s.env["QOO_SETTINGS"]))
    try:
        check(again)
    finally:
        again.close()


test_cursor_removed_while_a_monitor_is_away.settings = (
    "person.1=c:2|see|#123456\ndesktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=|c:2=nothing||\n"
    "desktop_access.HDMI-A-1=n:c:2=see,c:2=use,c:20=box|c:2=see|*=see,c:2=nothing|\n"
    "desktop_access.DP-1=||c:2=see|\n"
    "desktop_closed.DP-2=2|2,20,2||12,2\ndesktop_closed.DP-3=||2|\n")


def test_what_was_closed_before_is_closed(s):
    """Settings from before there were people: a cursor that was kept off a
    desktop still is."""
    two = s.new_cursor("two")
    assert desktops_of(s, "closed") == [[], [two], [], []]
    s.cmd("person", person(s, two), "desktop", screen_name(s), 3, "nothing")
    settings = s.cmd("settings")["settings"]
    assert settings["desktop_access.HEADLESS-1"] == "|c:2=nothing|c:2=nothing|" and \
        "desktop_closed.HEADLESS-1" not in settings, settings
    s.alive()


test_what_was_closed_before_is_closed.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_closed.HEADLESS-1=|2||\nqooer.2=two|#34c759\n")


def test_lending_is_an_admin_page(s):
    """The shortcut to lending follows the same rule as Settings. Somebody
    who is not an admin gets Who is here, without inactive loan controls."""
    alex = Own(s, "Alex", "390x844")
    c = alex.cursor

    def rows():
        return {r["id"] for r in sheet(s, c)["rows"] if r["id"]}

    s.cmd("sheet", c, "settings", "qooers")
    usual = rows()
    assert usual and "lend" not in usual
    s.cmd("sheet", c, "settings", "agents")
    assert rows() == usual
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", c, "settings", "agents")
    assert "lend-1" in rows()
    s.cmd("person", alex.who, "admin", "off")
    wait_for(lambda: not sheet(s, c) or rows() == usual, "lending to go")


def test_lending_says_yes_once(s):
    """Pressing Lend, beside what is lent, is the answer to the question the
    adapter then asks: that one, for just that, and no other."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write(f"""#!{sys.executable}
import json, os, socket, sys
print("Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) ", end="", flush=True)
if not sys.stdin.readline().strip().isdigit():
    sys.exit(1)
line = socket.socket(socket.AF_UNIX)
line.connect(os.environ["QOO_SOCKET"])
wire = line.makefile("rw")
def cmd(text):
    wire.write(text + "\\n"); wire.flush()
    return json.loads(wire.readline())
how = open({s.dir + '/how'!r}).read()
for text in how.splitlines():
    reply = cmd(text)
    print(json.dumps(reply), file=open({s.dir + '/reply'!r}, "a"), flush=True)
print("\\nlent", flush=True)
import time
while not os.path.exists({s.dir + '/leave'!r}):
    time.sleep(0.05)
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)

    def ask(*how):
        for name in ("how", "reply"):
            with open(os.path.join(s.dir, name), "w") as f:
                f.write("\n".join(how) + "\n" if name == "how" else "")
        s.cmd("sheet", 1, "settings", "agents")
        click_row(s, "lend-1")
        click_row(s, "task-1")
        click_row(s, "lend-go")
        wait_for(lambda: len(read(os.path.join(s.dir, "reply")).splitlines()) == len(how), "its questions")
        return [json.loads(line).get("request", {}) for line in read(os.path.join(s.dir, "reply")).splitlines()]

    def over():
        for share in s.cmd("shares")["shares"]:
            s.cmd("unshare", share["id"])
        for n in s.notifications():
            s.cmd("dismiss", n["id"])
        for row in qooers(s):
            if row.startswith("drop-"):
                click_row(s, row)
        wait_for(lambda: not subprocess.run(["pgrep", "-f", adapter], capture_output=True).stdout, "it to end")
        s.cmd("sheet", 1, "close")
    first, again = ask("share ask demo/main @ Studio", "share ask another")
    assert first["state"] == "allowed" and first["share"]["level"] == "use" and first["share"]["token"], first
    assert again["state"] == "pending" and len(s.notifications()) == 1, again
    # It is in the list as itself, with where it came from.
    row = qooers(s)[f"person-{person(s, first['share']['cursor'])}"]
    assert row["label"] == "demo/main" and "from Studio" in row["value"], row
    coming = lambda: [r for r in sheet(s)["rows"] if r["id"].startswith(("loan-", "drop-"))]
    assert not coming()
    s.screenshot("lent")
    # Ended, it is not one that failed to come: it is ending, and then there is nothing of it.
    s.cmd("unshare", first["share"]["id"])
    wait_for(lambda: any("ending" in (r["value"] + r["label"]) for r in coming()), "it to be ending")
    with open(os.path.join(s.dir, "leave"), "w"):
        pass
    wait_for(lambda: not coming(), "nothing of it to be left")
    os.unlink(os.path.join(s.dir, "leave"))
    over()
    # Something else than what the page said is a question like any other.
    s.cmd("set", "agent.windows", "own")
    for how in ("share ask windows=all demo", "share ask-view demo", "share ask apart=on demo"):
        reply = ask(how)[0]
        assert reply["state"] == "pending" and not s.cmd("shares")["shares"], (how, reply)
        over()
    # And so is one from somebody else while the page is open.
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    assert qooctl.Qoo(s.env["QOO_SOCKET"]).cmd("share", "ask", "other")["request"]["state"] == "pending"
    s.cmd("sheet", 1, "close")
    s.alive()


test_lending_says_yes_once.env = {"QOO_AGENT_WINDOWS": None}


def check_page_script(page):
    # Only the location of noVNC changes when the door serves the script.
    original, count = re.subn(rb"/novnc/[0-9a-f]{16}/core/rfb\.js", b"/novnc/core/rfb.js", page)
    with open(os.path.join(ROOT, "collaboration", "door", "page", "page.js"), "rb") as file:
        assert count == 1 and original == file.read()


def test_door_page_files(s):
    """What the page asks for can be kept until the files change, compressed or plain."""
    page = shutil.copytree(os.path.join(ROOT, "collaboration", "door", "page"), os.path.join(s.dir, "page"))
    novnc = os.path.join(s.dir, "novnc")
    os.makedirs(os.path.join(novnc, "core"))
    rfb = shutil.copy("/usr/share/novnc/core/rfb.js", os.path.join(novnc, "core"))
    options = ("--page", page, "--novnc", novnc)
    door, port = the_door(s, *options)

    def get(path, encoding="identity", method="GET"):
        ask = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                     headers={"Accept-Encoding": encoding})
        with urllib.request.urlopen(ask, timeout=10) as reply:
            assert reply.status == 200, path
            return reply.read(), reply.headers

    def links():
        html = get("/")[0].decode()
        js = re.search(r'src="(/[0-9a-f]{16}/page\.js)"', html)[1]
        css = re.search(r'href="(/[0-9a-f]{16}/page\.css)"', html)[1]
        module = re.search(r"/novnc/[0-9a-f]{16}/core/rfb\.js", get(js)[0].decode())[0]
        told = json.loads(get("/api/here")[0])
        assert told["page"] == js and "reader" not in told
        return {"/page.js": js, "/page.css": css, "/novnc/core/rfb.js": module}

    old = links()
    for plain, path in {"/": "/", **old}.items():
        body, headers = get(plain)
        assert headers["Cache-Control"] == "no-cache", plain
        uncompressed, headers = get(path, "gzip;q=0")
        assert uncompressed == body and "Content-Encoding" not in headers, path
        assert headers["Vary"] == "Accept-Encoding", path
        cache = "no-cache" if path == "/" else "private, max-age=31536000, immutable"
        assert headers["Cache-Control"] == cache, path
        packed, headers = get(path, "br, gzip")
        assert headers["Cache-Control"] == cache and headers["Vary"] == "Accept-Encoding", path
        assert headers["Content-Encoding"] == "gzip" and gzip.decompress(packed) == body, path
        empty, headers = get(path, "gzip", "HEAD")
        assert not empty and headers["Content-Encoding"] == "gzip" and int(headers["Content-Length"]) == len(packed), path

    # A page left open across a change can still load its modules. The script
    # itself changes because it imports the new version of noVNC.
    door.terminate()
    door.wait(timeout=10)
    for name in (rfb, os.path.join(page, "page.css")):
        with open(name, "a") as file:
            file.write("\n/* changed */\n")
    door, port = the_door(s, *options)
    new = links()
    for plain, path in old.items():
        assert new[plain] != path, plain
        body, headers = get(path)
        assert headers["Cache-Control"] == "no-cache", path
        current = get(new[plain])[0]
        assert current == get(plain)[0]
        if plain == "/page.js":
            assert body != current and new[plain].encode() in body and b"Open qoo again" in body
            assert b"location.reload()" in body and b"sessionStorage" in body
        else:
            assert body == current, path
    s.alive()


def test_door_connection(s):
    """One connection serves several files and checks who may be told about people each time."""
    alex = "127.0.0.3"
    port, *_ = door_with_a_sign_in(s, {alex: machine(alex, 8, "alex@example.com", "Alex")})
    who = s.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
    s.cmd("person", who, "enter", "on")

    def get(line, path, connection):
        line.sendall(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: {connection}\r\n"
                     "Accept-Encoding: gzip\r\n\r\n".encode())
        with http.client.HTTPResponse(line) as reply:
            reply.begin()
            assert reply.status == 200 and reply.headers["Connection"] == connection, path
            if path == "/api/here":
                assert "Content-Encoding" not in reply.headers and reply.headers["Cache-Control"] == "no-store"
                return json.load(reply)
            return gzip.decompress(reply.read())

    with socket.create_connection(("127.0.0.1", port), 10, (alex, 0)) as line:
        assert b"Open my view" in get(line, "/", "keep-alive")
        check_page_script(get(line, "/page.js", "close"))
        assert line.recv(1) == b""
    with socket.create_connection(("127.0.0.1", port), 10, (alex, 0)) as line:
        told = get(line, "/api/here", "keep-alive")
        assert told["you"]["state"] == "in" and told["people"], told
        s.cmd("person", who, "enter", "off")
        told = get(line, "/api/here", "close")
        assert told["you"]["state"] == "out" and told["people"] == [], told
        assert line.recv(1) == b""
    # An ambiguous or unfinished request cannot become the next one.
    for extra, status in (("Content-Length: 1\r\n\r\nx", 400),
                          ("Content-Length: 0\r\nContent-Length: 0\r\n\r\n", 400),
                          ("Transfer-Encoding: chunked\r\n\r\n", 400),
                          ("\r\nGET /page", 200)):
        with socket.create_connection(("127.0.0.1", port), 10, (alex, 0)) as line:
            line.sendall(f"GET / HTTP/1.1\r\nHost: localhost\r\n{extra}".encode())
            with http.client.HTTPResponse(line) as reply:
                reply.begin()
                assert reply.status == status and reply.headers["Connection"] == "close", extra
                reply.read()
            assert line.recv(1) == b""
    s.alive()


def test_door_beside_macs(s):
    """With both doors, the first request chooses one for the whole connection."""
    owner, guest = "127.0.0.2", "127.0.0.3"
    macs = os.path.join(s.dir, "macs-door")
    other = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"),
                              "--gate", macs, "--macs", "/bin/true"], env=s.env, text=True,
                             stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(other)
    assert other.stdout.readline().strip() == f"qoo-door: {macs}"
    port, *_ = door_with_a_sign_in(s, {owner: machine(owner, 7, "me@example.com", "Sam"),
                                      guest: machine(guest, 8, "alex@example.com", "Alex")}, "--macs", macs)
    origin = f"http://127.0.0.1:{port}"

    def ask(path, status, source=owner, first=False, method="GET", **headers):
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10, source_address=(source, 0))) as line:
            if not first:
                line.request("GET", "/")
                page = line.getresponse()
                assert page.status == 200 and b"Open my view" in page.read() and line.sock
            line.request(method, path, headers=headers)
            reply = line.getresponse()
            body = reply.read()
            assert reply.status == status, (path, reply.status)
            if status == 307:
                assert reply.headers["Location"] == path and reply.headers["Cache-Control"] == "no-store" and not body
            else:
                assert "Location" not in reply.headers
            if path != "/api/here":
                assert reply.headers["Connection"] == "close"
            return body

    gate, door = script("qoo-gate"), script("qoo-door")
    for path in door.MAC_TARGETS | {"/mac?x", "/api/macs?x", "/mac/", "/mac.html", "/", "/ws", "/api/here"}:
        assert bool(gate.FOR_MACS.fullmatch(f"GET {path} HTTP/1.1\r\n".encode())) == (path in door.MAC_TARGETS)
    for path in (*door.MAC_PAGE, "/mac/app", "/api/macs"):
        ask(path, 307)
    assert b"/mac.js" in ask("/mac", 200, first=True)
    assert "macs" in json.loads(ask("/api/macs", 200, first=True))
    ask("/mac?x", 404)
    ask("/mac?x", 404, first=True)
    # No need to wait for the body to send the browser to the right door.
    ask("/api/macs", 307, method="POST", Origin=origin, **{"Content-Length": "40"})
    ask("/api/macs", 403, method="POST")
    ask("/mac", 403, Origin="http://elsewhere.example")
    ask("/api/macs", 421, Host="elsewhere.example")
    ask("/mac", 403, **{"Sec-Fetch-Site": "cross-site"})
    headers = {"Tailscale-User-Login": "me@example.com", "X-Forwarded-For": owner}
    ask("/api/macs", 403, guest, **headers)
    told = json.loads(ask("/api/here", 200, guest, **headers))
    assert told["you"]["login"] == "alex@example.com" and not told["you"]["owner"] and "macs" not in told
    s.alive()


def test_one_address(s):
    """scripts/qoo-door: one address that everybody comes in by, each with a
    browser of their own, and has a screen of their own or joins the main one."""
    import urllib.error
    import urllib.request
    door = os.path.join(ROOT, "scripts", "qoo-door")
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 500, 350)
    a = s.terminal(1, typed)["id"]
    server = subprocess.Popen([sys.executable, "-B", door, "--listen", "127.0.0.1:0", "--stay", "2", "--name",
                               "qoo.example", "--most", "4"], env=s.env, text=True,
                              stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(server)
    port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def get(path, host=f"127.0.0.1:{port}", method="GET"):
        ask = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Host": host}, method=method)
        try:
            with urllib.request.urlopen(ask, timeout=10) as reply:
                return reply.status, reply.read(), reply.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def fetch(path):
        return get(path)[0]

    # What there is to be had, and nothing else.
    status, page, headers = get("/")
    assert status == 200 and b"Open my view" in page and "script-src 'self'" in headers["Content-Security-Policy"]
    assert get("/novnc/core/rfb.js")[0] == 200 and get("/page.js")[2]["Content-Type"].startswith("text/javascript")
    for path in ("/README.md", "/../README.md", "/%2e%2e/README.md", "/novnc/core/../../../../etc/passwd",
                 "/novnc/core/%2e%2e/%2e%2e/vnc.html", "/novnc/vnc.html", "/novnc/core/", "//etc/passwd"):
        assert fetch(path) == 404, path
    assert get("/", method="POST")[0] == 405
    assert get("/vnc.html?autoconnect=1")[1] == page  # (where it was before)
    # By its own names only.
    assert get("/", "qoo.example")[0] == get("/", f"localhost:{port}")[0] == 200
    assert get("/", "elsewhere.example")[0] == get("/api/here", f"elsewhere.example:{port}")[0] == 421
    for headers in ({"Origin": "http://elsewhere.example"}, {"Origin": None}, {"Origin": "null"},
                    {"Origin": "http://127.0.0.1:1"}, {"Host": "elsewhere.example", "Origin": "http://elsewhere.example"}):
        assert Browser(port, "screen=main", **headers).status in (403, 421), headers
    assert Browser(port, "screen=main", Upgrade="").status == 400
    assert len(s.cursors()) == 1
    # Two people come in, and each looks at another desktop.
    alex = Browser(port, "screen=own&name=Alex&width=1000&height=700")
    assert alex.status == 101 and "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in alex.head
    alex = alex.viewer()
    robin = Browser(port, "screen=own&name=Robin%20B&width=800&height=600").viewer()
    assert (alex.width, alex.height, robin.width, robin.height) == (1000, 700, 800, 600)
    people = lambda: {p["name"]: p for p in json.loads(get("/api/here")[1])["people"]}
    wait_for(lambda: {"Alex", "Robin B"} <= set(people()), "them to be here", timeout=5)
    their = {p["name"]: p for p in s.cmd("people")["people"]}
    cursor, other = their["Alex"]["cursor"], their["Robin B"]["cursor"]
    for c in (cursor, other):
        s.cmd("desktop", c, 1)
    wait_for(lambda: people()["Alex"]["desktop"] == "Desktop 1", "Alex on the public desktop")
    assert people()["1"]["admin"] and not people()["Alex"]["admin"]
    wait_for(lambda: s.cursors()[cursor]["devices"] and s.cursors()[other]["devices"], "their mice")
    at = lambda who: s.cursors()[who]["desktop"]
    item = lambda who, n: next((i["x"] + 8, i["y"] + 12) for i in s.cmd("panel", who)["items"]
                               if (i["kind"], i["id"]) == ("desktop", n))
    alex.click(*item(cursor, 2))
    robin.click(*item(other, 3))
    wait_for(lambda: (at(cursor), at(other)) == (2, 3), "each to be where they went")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    robin.click(*item(other, 1))
    wait_for(lambda: at(other) == 1, "them to be back")
    told = s.cmd("audience", their["Robin B"]["audience"], "see")
    w = next(w for w in told["windows"] if w["id"] == a)
    robin.click(round(w["x"] + 60), round(w["y"] + 60))
    wait_for(lambda: s.cursors()[other]["focus"] == a, "them to be in it")
    robin.type("from afar\n")
    expect_file(typed, "from afar\n")
    # Their window gets another size, and so does what they see.
    size = lambda: next((x["width"], x["height"]) for x in s.cmd("audiences")["audiences"]
                        if x["id"] == their["Alex"]["audience"])
    alex.s.send(1, b"size 900x640")
    wait_for(lambda: size() == (900, 640), "the other size")
    # And as sharp as that one is, if it says so, but not without end.
    sharp = lambda: next(x["dense"] for x in s.cmd("audiences")["audiences"] if x["id"] == their["Alex"]["audience"])
    assert sharp() == 1
    for said, much in (("390x750@3", 3), ("390x750@2.625", 3), ("390x750@1.25", 1), ("1440x800@2", 2),
                       ("1900x1000@2", 1), ("900x640@9", 3), ("900x640", 1)):
        alex.s.send(1, b"size " + said.encode())
        wide = tuple(int(n) for n in said.split("@")[0].split("x"))
        wait_for(lambda: size() == wide and sharp() == much, f"{said}: {size(), sharp()}")
    # A second one at the same screen gets it as it is. It is as big as they
    # need when the first one leaves.
    second = Browser(port, "screen=own&name=Alex&width=700&height=500").viewer()
    assert (second.width, second.height) == (900, 640) == size()
    second.s.send(1, b"size 720x520")
    alex.s.send(1, b"size 880x620")
    wait_for(lambda: size() == (880, 620), "the size of the first")
    alex.close()
    wait_for(lambda: size() == (720, 520), "the size of the one who is left")
    alex = second
    for nonsense in (b"size 1x", b"size", b"\xff\xfe", b"end"):
        alex.s.send(1, nonsense)
        if nonsense == b"size 1x":
            assert "How big" in alex.s.reason()
            break
    # Gone for a moment, they find it as they left it; for longer, and it goes.
    alex = Browser(port, "screen=own&name=Alex&width=900&height=640").viewer()
    assert s.cursors()[cursor]["desktop"] == 2
    alex.close()
    wait_for(lambda: cursor not in s.cursors(), "them to have gone", timeout=8)
    assert other in s.cursors() and a in s.windows()
    # (And when they come back, it is to where they were.)
    alex = Browser(port, "screen=own&name=Alex&width=900&height=640").viewer()
    cursor = next(p for p in s.cmd("people")["people"] if p["name"] == "Alex")["cursor"]
    assert at(cursor) == 2
    # The main screen, with a cursor of their own there. (The first to come has
    # the one that nobody has in their hand.)
    known = set(s.cursors())
    first = Browser(port, "screen=main").viewer()
    first.pointer(500, 400)
    wait_for(lambda: (s.cursors()[1]["x"], s.cursors()[1]["y"]) == (500, 400), "the first one to be moved")
    guest = Browser(port, "screen=main").viewer()
    guest.pointer(300, 200)  # (it is there from when they first move)
    here = wait_for(lambda: set(s.cursors()) - known, "another cursor").pop()
    wait_for(lambda: (s.cursors()[here]["x"], s.cursors()[here]["y"]) == (300, 200), "it to be moved")
    guest.close()
    wait_for(lambda: here not in s.cursors(), "it to go with them")
    first.close()
    # Where they are is told to those who have not said who they are, unless
    # somebody is kept off it: that may be them.
    s.cmd("desktop-name", screen_name(s), 2, "Payroll")
    where = lambda: json.loads(get("/api/here")[1])
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("person", their["Robin B"]["id"], "desktop", screen_name(s), 2, "nothing")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    s.cmd("person", their["Robin B"]["id"], "desktop", screen_name(s), 2, "default")
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("person", their["Robin B"]["id"], "level", "nothing")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    s.cmd("person", their["Robin B"]["id"], "level", "all")
    wait_for(lambda: "Payroll" in str(where()), "the name of it")
    s.cmd("desktop", their["Robin B"]["cursor"], 1)  # (they were at home, with nothing else to see)
    s.cmd("sheet", 1, "person", their["Robin B"]["id"])  # (kept to another, for a while)
    click_row(s, "only")
    wait_for(lambda: "Payroll" not in str(where()), "it not to be told any more")
    click_row(s, "all")
    s.cmd("sheet", 1, "close")
    # What is wrong is said.
    for query, why in (("screen=own&name=&width=800&height=600", "called"), ("screen=other", "no such screen"),
                       ("screen=own&name=Sam&width=a&height=600", "big"),
                       ("screen=own&name=" + 40 * "x" + "&width=800&height=600", "too long"),
                       ("screen=own&name=a%2Cb&width=800&height=600", "cannot be used"),
                       ("screen=own&name=a%0Aquit&width=800&height=600", "name")):
        assert why in Browser(port, query).reason(), query
    serving = lambda: open(f"/proc/{server.pid}/task/{server.pid}/children").read().split()
    wait_for(lambda: len(serving()) == 2, "those who left to be done with")
    more = [Browser(port, "screen=own&name=Sam&width=800&height=600") for _ in range(2)]
    for one in more:
        one.viewer()
    assert "too many" in Browser(port, "screen=main").reason()
    # Shown out at the main screen, they are told so.
    s.cmd("audience", their["Robin B"]["audience"], "end")
    assert "closed at the main screen" in robin.s.reason()
    # And the door goes, with everybody who came by it.
    server.terminate()
    assert server.wait(10) == 0
    wait_for(lambda: len(s.cursors()) == 1 and not s.cmd("audiences")["audiences"], "them all to be gone")
    s.alive()


def test_homes_first_visit(s):
    """The first visit starts at home. Turning a desktop, joining twice and
    coming back leave the other screens where they are."""
    s.cmd("desktop", 1, 2)
    s.new_cursor("Pat")
    s.cmd("share", "new", "Helper")
    s.cmd("audience", "new", "HEADLESS-1", 2, "Bea")
    assert not homes(s)
    alex = Own(s, "Alex", home=True)
    assert alex.told["home"] == alex.who and alex.told["output"] is None
    assert s.cursors()[alex.cursor]["home"] == alex.who
    assert list(homes(s)) == [alex.who] and not s.q.cmd("desktop", 1, "home")["ok"]
    assert [o["name"] for o in s.cmd("outputs")["outputs"]] == ["HEADLESS-1"]
    [screen] = s.cmd("desktops")["screens"]
    assert screen["current"] == 2 and len(screen["names"]) == 4

    again = s.cmd("audience", "new", "screen=800x600", "Alex")
    assert again["joined"] and again["audience"]["id"] == alex.id and again["audience"]["home"] == alex.who
    alex.cmd("desktop", 3)
    assert alex.now()["output"] == "HEADLESS-1" and alex.desktop() == 3
    s.cmd("audience", alex.id, "end")
    back = Own(s, "Alex", home=True)
    assert back.who == alex.who and back.told["output"] == "HEADLESS-1" and back.desktop() == 3
    back.cmd("desktop", "home")
    assert back.now()["home"] == alex.who and s.cursors()[1]["desktop"] == 2
    s.cmd("audience", back.id, "end")
    assert Own(s, "Alex", home=True).told["home"] == alex.who


def test_homes_already_known(s):
    """A person known before this version can visit home and starts where they used to."""
    s.cmd("desktop", 1, 2)
    alex = Own(s, "Alex", home=True)
    assert alex.told["output"] == "HEADLESS-1" and alex.desktop() == 2
    assert set(homes(s, alex.cursor)) == {alex.who}
    alex.cmd("desktop", "home")
    assert alex.now()["home"] == alex.who


test_homes_already_known.settings = "person.1=Alex|all|#102030\n"


def test_homes_lending(s):
    """A cursor lent in a home works there for the whole loan. No home
    turns up on the list of monitors or in a public agent's pictures."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    public = s.spawn_window(1, "foot -T public -w 360x240 -e cat")["id"]
    mine = s.spawn_window(alex.cursor, "foot -T mine -w 360x240 -e cat")["id"]
    other = s.spawn_window(kim.cursor, "foot -T other -w 360x240 -e cat")["id"]
    here = f"home:{alex.who}"
    assert not s.q.cmd("share", 1, f"screen={here}")["ok"]
    assert not s.q.cmd("share", "new", "screen=home:0")["ok"]
    assert not s.q.cmd("shot", "screen", here)["ok"]
    share, agent = lend(s, f"screen={here}", "windows=all", "Helper")
    cid = share["cursor"]
    assert share["screen"] is None and share["home"] == alex.who
    me = agent.cmd("me")
    assert me["cursor"]["live"] and me["cursor"]["home"] == alex.who
    assert me["screen"] is None and "HOME-" not in str(me)
    assert agent.cmd("outputs")["outputs"] == []
    assert agent.cmd("desktops")["screens"] == []
    assert [w["id"] for w in agent.cmd("windows")["windows"]] == [mine]
    for kind, which in (("cursor", cid), ("window", mine)):
        shot = agent.cmd("shot", kind, which)
        assert shot["png"] and shot["output"] is None and shot["home"] == alex.who
        assert "HOME-" not in shot["frame"]
    for args in (("shot", "screen", "HEADLESS-1"), ("shot", "window", public),
                 ("shot", "window", other), ("focus", cid, other), ("desktop", cid, 1),
                 ("desktop", cid, "home", kim.who), ("send", mine, "screen", "HEADLESS-1"),
                 ("send", mine, "home", kim.who)):
        assert not agent.cmd(*args)["ok"], args
    for to in ("any", "HEADLESS-1"):
        assert not s.q.cmd("share-screen", share["id"], to)["ok"]

    # Dragging the title never carries it onto the monitor at those coordinates.
    assert agent.cmd("spawn", cid, text="foot -T helper -w 380x240 -e cat")["ok"]
    w = titled(s, "helper")
    assert w["home"] == alex.who and w["output"] is None
    assert agent.cmd("drag", cid, w["x"] + 60, w["y"] + 10, 160, 140)["ok"]
    moved = s.windows()[w["id"]]
    assert (moved["x"], moved["y"], moved["home"]) == (100, 130, alex.who)

    # Even an invitation to everybody does not send ordinary agents there.
    level(s, "everyone", "desktop", here, 1, "all")
    desk, ordinary = lend(s, "windows=all", "Desk")
    assert [w["id"] for w in ordinary.cmd("windows")["windows"]] == [public]
    assert not ordinary.cmd("shot", "window", mine)["ok"]
    assert not ordinary.cmd("desktop", desk["cursor"], "home", alex.who)["ok"]
    assert not ordinary.cmd("send", public, "home", alex.who)["ok"]
    assert not ordinary.cmd("send", public, "screen", here)["ok"]
    assert ordinary.cmd("shot", "screen", "HEADLESS-1")["png"]

    s.cmd("audience", alex.id, "end")
    assert agent.cmd("shot", "cursor", cid)["home"] == alex.who
    s.cmd("person", alex.who, "forget")
    assert agent.cmd("me")["code"] == "ended"
    assert cid not in s.cursors() and ordinary.cmd("me")["ok"]
    s.alive()


def test_homes_full_and_pinned(s):
    """Pins belong to this home, and full screen makes a row only there."""
    one = Own(s, "Alex", "1600x900", home=True)
    pin = s.spawn_window(one.cursor, "foot -T pinned -w 340x220 -e cat")["id"]
    s.cmd("pin", pin, "desktops", "on")
    assert one.spot("pinned")
    one.cmd("desktop", 1)
    assert not one.see()["windows"] and not s.windows()[pin]["visible"]
    one.cmd("desktop", "home")
    assert one.spot("pinned")
    full = s.spawn_window(one.cursor, "foot -T full -w 420x240 -e cat")["id"]
    public = s.cmd("desktops")
    for _ in range(2):
        one.cmd("key", "alt+shift+f")
        wait_for(lambda: s.windows()[full]["fullscreen"], "full screen at home")
        assert one.desktop() == 2 and s.windows()[full]["home"] == one.who
        assert s.cmd("desktops") == public and one.spot("full")
        one.cmd("key", "alt+shift+f")
        wait_for(lambda: one.desktop() == 1, "back to the ordinary row")
        assert one.spot("pinned") and one.spot("full")
    s.cmd("send", full, "screen", "HEADLESS-1")
    assert "home" not in s.windows()[full] and s.windows()[full]["visible"]
    assert not any(w.get("title") == "full" for w in one.see()["windows"])
    s.cmd("send", full, "screen", f"home:{one.who}")
    assert s.windows()[full]["home"] == one.who and one.spot("full")
    s.alive()


def test_homes_size_owner(s):
    """Only the owner's screen sizes the home. A visitor stays and sees it change."""
    alex = Own(s, "Alex", "1280x760", home=True)
    study = f"home:{alex.who}"
    s.cmd("desktop-infinite", study, 1, "off")
    wait_for_home_size(s, alex.who, 1280, 760)
    paper = Told(s, alex.cursor)
    w = paper.new("paper")
    s.cmd("place", w, 180, 160)
    kim = Own(s, "Kim", "1100x640", home=True)
    level(s, kim.cursor, "desktop", study, 1, "see")
    kim.cmd("desktop", "home", alex.who)
    s.cmd("audience", kim.id, "size", "1440x900")
    time.sleep(0.5)
    assert home_size(s, alex.who) == (1280, 760)
    assert kim.spot("paper")
    s.cmd("audience", alex.id, "size", "1920x1080")
    wait_for_home_size(s, alex.who, 1920, 1080)
    assert alex.see()["zoom"] == 1 and kim.see()["zoom"] == 0.75
    assert kim.now()["home"] == alex.who
    paper.do("spot", "paper", 0, 0, 300, 200, "336699", "frame")
    assert kim.pixel(*kim.spot("paper", 100, 100)) == (0x33, 0x66, 0x99)
    s.cmd("audience", alex.id, "end")
    assert kim.spot("paper")
    back = Own(s, "Alex", "1152x720", home=True)
    assert back.now()["home"] == alex.who
    wait_for_home_size(s, alex.who, 1152, 720)
    assert kim.now()["home"] == alex.who and kim.spot("paper")
    back.cmd("desktop", 1)
    s.cmd("audience", back.id, "size", "1366x768")
    back.cmd("desktop", "home")
    wait_for_home_size(s, alex.who, 1366, 768)
    assert back.see()["zoom"] == 1 and kim.spot("paper")


def test_homes_size_restart(s):
    """A phone keeps the usual size, or the one last used on a larger screen."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", "390x750@3", home=True)
        assert home_size(q, alex.who) == (1600, 900)
        q.cmd("audience", alex.id, "size", "1440x800")
        wait_for_home_size(q, alex.who, 1440, 800)
        q.cmd("audience", alex.id, "size", "390x750@3")
        time.sleep(0.5)
        assert home_size(q, alex.who) == (1440, 800)
    with home.session("again") as q:
        who = person(q, "Alex")
        assert home_size(q, who) == (1440, 800)
        phone = Own(q, "Alex", "390x750@3", home=True)
        assert phone.now()["home"] == who and home_size(q, who) == (1440, 800)


def test_homes_size_windows(s):
    """A resize fits the tiles, keeps ordinary windows reachable and respects a move."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    top = s.cmd("panel")["height"]
    app = Told(s, alex.cursor)
    floating, moved, tile, full = (app.new(name) for name in ("paper", "moved", "tile", "full"))
    s.cmd("place", floating, 1550, 800)
    s.cmd("place", moved, 1450, 750)
    s.cmd("tile", tile, "right")

    def box(window):
        w = s.windows()[window]
        return w["x"], w["y"], w["width"], w["height"]

    original = box(floating)
    for width, height in ((1280, 760), (1366, 768), (1920, 1080)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        wait_for_home_size(s, alex.who, width, height)
        wait_for(lambda: box(tile) == (width // 2, top, width // 2, height - top), "right half")
        x, y, w, h = box(floating)
        assert x < width and top <= y < height and (w, h) == original[2:]
        if width == 1280:
            s.cmd("place", moved, 120, 150)
    assert box(floating) == original and place(s, moved) == (120, 150)
    s.cmd("tile", tile, "max")
    s.cmd("fullscreen", full, "on")
    for width, height in ((1280, 760), (1920, 1080)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        wait_for_home_size(s, alex.who, width, height)
        area = (0, top, width, height - top)
        wait_for(lambda: box(full) == box(tile) == area, "full and maximized below the bar")
        assert alex.see()["zoom"] == 1
    s.cmd("fullscreen", full, "off")
    assert box(floating) == original


def test_homes_size_page(s):
    """A page moves temporarily and returns to its original saved position."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    mark = s.cmd("widget-page", text=f"by={alex.cursor}\npage=study\nwidth=400\nheight=300\n")["mark"]
    w = s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T StudyPage -w 400x300 -e cat")["id"]
    s.cmd("place", w, 1450, 720)
    kept = s.windows()[w]["kept"]
    s.cmd("audience", alex.id, "size", "1280x760")
    wait_for_home_size(s, alex.who, 1280, 760)
    assert place(s, w)[0] < 1280
    s.cmd("audience", alex.id, "size", "1920x1080")
    wait_for_home_size(s, alex.who, 1920, 1080)
    assert place(s, w) == (1450, 720) and s.windows()[w]["kept"] == kept


def test_homes_size_infinite(s):
    """A smaller view of an infinite home leaves distant windows and tiles alone."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    s.cmd("desktop-infinite", f"home:{alex.who}", 1, "on")
    app = Told(s, alex.cursor)
    a, b = app.new("paper"), app.new("tile")
    s.cmd("place", a, 1680, 900)
    s.cmd("tile", b, "right")
    wait_for(lambda: s.windows()[b]["width"] == 960, "tile on the plane")
    before = place(s, a), place(s, b)
    for width, height in ((1280, 760), (1920, 1080)):
        s.cmd("audience", alex.id, "size", f"{width}x{height}")
        wait_for_home_size(s, alex.who, width, height)
        assert (place(s, a), place(s, b)) == before and s.windows()[b]["width"] == 960


def test_homes_size_pixels(s):
    """On a 1920x1080 screen each app pixel fills one pixel of the picture."""
    alex = Own(s, "Alex", "1920x1080", home=True)
    s.cmd("desktop-infinite", f"home:{alex.who}", 1, "off")
    wait_for_home_size(s, alex.who, 1920, 1080)
    app = Told(s, alex.cursor)
    w = app.new("paper")
    s.cmd("place", w, 250, 200)
    alex.cmd("move", 1700, 960)
    app.do("spot", "paper", 60, 60, 9, 9, "000000", "frame")
    app.do("spot", "paper", 64, 64, 1, 1, "ffffff", "frame")
    c = s.windows()[w]["content"]
    x, y = c["x"] + 64, c["y"] + 64
    picture = alex.picture()
    assert picture.size == (1920, 1080) and alex.see()["zoom"] == 1
    assert picture.getpixel((x, y)) == (255, 255, 255)
    assert picture.crop((x - 4, y - 4, x + 5, y + 5)).getbbox() == (4, 4, 5, 5)


def test_homes_change_of_screen(s):
    """Only physical outputs come and go. A visitor can resize, lock and
    disconnect while on somebody else's desktop."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    s.cmd("person", kim.who, "admin", "on")
    kim.cmd("desktop", "home", alex.who)
    w = s.spawn_window(alex.cursor, "foot -T study -w 300x180 -e cat")["id"]
    assert kim.spot("study")
    assert not s.q.cmd("output-add", "1280x720", "HOME-test")["ok"]
    dock = s.cmd("output-add", "1280x720", "DOCK")["name"]
    assert "HOME-" not in s.run("wlr-randr")
    for size in ("390x750", "1280x720"):
        s.cmd("audience", kim.id, "size", size)
        assert kim.spot("study") and kim.now()["home"] == alex.who
    s.cmd("output-remove", dock)
    assert kim.spot("study") and s.windows()[w]["home"] == alex.who
    s.cmd("lock")
    for one in (alex, kim):
        assert not one.see()["windows"] and not one.see()["there"]
    s.type(1, "open sesame\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    assert kim.spot("study")
    s.cmd("audience", kim.id, "end")
    kim = Own(s, "Kim", home=True)
    assert kim.now()["home"] == alex.who and kim.spot("study")
    s.cmd("person", kim.who, "admin", "off")
    assert kim.now().get("home") != alex.who
    assert not any(w.get("title") == "study" for w in kim.see()["windows"])
    assert not s.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
    assert alex.spot("study") and s.windows()[w]["home"] == alex.who
    s.alive()


test_homes_change_of_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_homes_sleep(s):
    """A sleeping monitor does not stop an app at home."""
    one = Own(s, "Alex", "1600x900", home=True)
    app = Told(s, one.cursor)
    app.new("paper")
    one.cmd("move", 1300, 750)
    wait_for(lambda: s.outputs()["HEADLESS-1"].get("sleeping"), "the monitor to sleep")
    app.do("frames", "paper", "993366", 20)
    wait_for(lambda: len(app.heard("painted")) == 20, "frames at home")
    assert one.pixel(*one.spot("paper", 60, 60)) == (0x99, 0x33, 0x66)
    assert s.outputs()["HEADLESS-1"]["sleeping"]


test_homes_sleep.env = {"QOO_TEST_SLEEP_MS": "800"}
test_homes_sleep.settings = "sleep_after=5\n"


def test_homes_twenty(s):
    """Twenty homes, three pictures, still just one monitor."""
    assert len(homes(s)) == 20
    people = [Own(s, f"Person{i}", "800x600", home=True) for i in range(1, 4)]
    for one in people:
        one.cmd("desktop", "home")
        assert one.now()["home"] == one.who and one.picture().size == (800, 600)
        assert list(homes(s, one.cursor)) == [one.who]
    assert list(s.outputs()) == ["HEADLESS-1"] and len(homes(s)) == 20
    for one in people:
        s.cmd("audience", one.id, "end")
    assert len(homes(s)) == 20
    s.alive()


test_homes_twenty.settings = "".join(f"person.{i}=Person{i}|all|#123456\n" for i in range(1, 21))


def test_homes_notifications(s):
    """A message sent at home stays off the monitors, including after a
    move, a new monitor or a disconnected cursor. The owner keeps a copy."""
    alex = Own(s, "Alex", home=True)
    here = f"home:{alex.who}"
    desk, public = lend(s, "windows=all", "Desk")
    loan, helper = lend(s, f"screen={here}", "windows=all", "Helper")

    def corner(agent, share):
        shot = agent.cmd("shot", "cursor", share["cursor"])
        return shot_image(shot).crop((1260, 45, 1580, 105)).tobytes()

    before = corner(public, desk)
    mine = s.cmd("notify", alex.cursor, text="Private")
    s.cmd("notify", loan["cursor"], text="For helper")
    assert not s.notifications() and corner(public, desk) == before
    for agent in (public, helper):
        assert not agent.cmd("notifications")["ok"] and not agent.cmd("notices")["ok"]

    # A live banner at the desk does not appear in the home's shadow.
    home_before = corner(helper, loan)
    shared = s.cmd("notify", 1, text="At the desk")["id"]
    assert [n["id"] for n in s.notifications()] == [shared]
    assert corner(helper, loan) == home_before
    s.cmd("dismiss", shared)
    alex.cmd("desktop", 1)
    alex.cmd("click", *alex.item("clock"))
    rows = [r["label"] for r in sheet(s, alex.cursor)["rows"] if r["id"].startswith("notice-")]
    assert rows == ["Private"], rows
    alex.cmd("sheet", "close")
    s.cmd("audience", alex.id, "end")
    s.cmd("unshare", loan["id"])
    s.cmd("output-add", "1280x720")
    assert not s.notifications()
    s.cmd("dismiss", mine["id"])


def test_homes_notices_from_apps(s):
    """An app still in a home sends its messages there after the sender
    leaves. Losing access closes the list and hides its earlier text."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    app = Told(s, alex.cursor)
    app.new("Workshop")
    here = f"home:{alex.who}"
    level(s, kim.cursor, "desktop", here, 1, "see")
    alex.cmd("desktop", 1)
    app.do("notify", "Workshop", "InWorkshop")
    wait_for(lambda: recent_dot(s, kim), "a private notice for Kim")
    assert not s.notifications()
    kim.cmd("click", *kim.item("clock"))
    assert "InWorkshop" in sheet_row(s, "notice-1", kim.cursor)["label"]
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    wait_for(lambda: not sheet(s, kim.cursor), "the revoked notice to close")
    kim.cmd("click", *kim.item("clock"))
    assert "InWorkshop" not in json.dumps(sheet(s, kim.cursor))
    assert not s.notifications()
    s.cmd("click", 1, *panel_item(s, "clock"))
    assert "InWorkshop" not in json.dumps(sheet(s))


test_homes_notices_from_apps.dbus = True


def test_homes_archive(s):
    """After Forget an admin can still recover the window. Nobody inherits it."""
    alex, sam, kim = (Own(s, name, home=True) for name in ("Alex", "Sam", "Kim"))
    s.cmd("person", sam.who, "admin", "on")
    s.cmd("person", "everyone", "desktop", f"home:{alex.who}", 1, "all")
    w = s.spawn_window(alex.cursor, "foot -T retained -w 300x180 -e cat")["id"]
    kim.cmd("desktop", "home", alex.who)
    assert kim.spot("retained")
    s.cmd("audience", alex.id, "end")
    s.cmd("person", alex.who, "forget")
    archived = homes(s, sam.cursor)[0]["archive"]
    assert s.windows()[w]["archive"] == archived and s.windows()[w]["home"] == 0
    assert not kim.see()["windows"] and not homes(s, kim.cursor).get(0)
    new = Own(s, "Alex", home=True)
    assert not new.see()["windows"] and new.who != alex.who
    for one in (new, kim):
        assert not s.q.cmd("desktop", one.cursor, "home", f"archive:{archived}")["ok"]
    sam.cmd("desktop", "home", f"archive:{archived}")
    assert sam.spot("retained") and sam.now()["archive"] == archived
    s.cmd("send", w, "screen", "HEADLESS-1")
    assert s.windows()[w]["visible"] and s.windows()[w]["output"] == "HEADLESS-1"


def test_homes_slow_start(s):
    """The first window belongs to the home it was launched in, even
    if its owner has already moved back to the monitor or disconnected."""
    one = Own(s, "Alex", home=True)
    app = Told(s, one.cursor)
    one.cmd("desktop", 1)
    w = app.new("waiting")
    assert s.windows()[w]["home"] == one.who and not s.windows()[w]["visible"]
    assert one.now()["output"] == "HEADLESS-1"
    one.cmd("desktop", "home")
    assert one.spot("waiting")
    second = Told(s, one.cursor)
    s.cmd("audience", one.id, "end")
    w = second.new("late")
    assert s.windows()[w]["home"] == one.who and not s.windows()[w]["visible"]
    assert Own(s, "Alex", home=True).spot("late")


def test_homes_foreign(s):
    """An external taskbar only receives handles for public windows."""
    one = Own(s, "Alex", home=True)
    w = s.spawn_window(one.cursor, "foot -T HomeOnly -w 300x180 -e cat")["id"]
    s.spawn_window(1, "foot -T PublicTitle -w 300x180 -e cat")
    config, log = (os.path.join(s.dir, name) for name in ("taskbar.json", "protocol.log"))
    with open(config, "w") as f:
        json.dump({"position": "bottom", "modules-center": ["wlr/taskbar"],
                   "wlr/taskbar": {"all-outputs": True, "format": "{title}"}}, f)
    s.cmd("spawn", 1, text=f"WAYLAND_DEBUG=client waybar -c {config} 2>{log}")

    def events():
        return [l for l in read(log).splitlines() if "zwlr_foreign_toplevel_handle_v1" in l]

    wait_for(lambda: any("PublicTitle" in l for l in events()), "a public handle", timeout=15)
    assert not any("HomeOnly" in l for l in events())
    s.cmd("send", w, "screen", "HEADLESS-1")
    wait_for(lambda: any("HomeOnly" in l for l in events()), "a newly published handle")
    s.cmd("send", w, "screen", f"home:{one.who}")
    wait_for(lambda: any(".closed(" in l for l in events()), "the handle to close")


test_homes_foreign.dbus = True


def test_homes_invited_people_stay(s):
    """Making room for new names keeps the home and its invitations together."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    place = f"home:{alex.who}"
    s.cmd("desktop-name", place, 1, text="Study")
    s.cmd("desktop-open", place, 1, kim.cursor, "on")
    kim.cmd("desktop", "home", alex.who)
    for one in (alex, kim):
        s.cmd("audience", one.id, "end")
    for n in range(68):
        s.cmd("person", "new", text=f"New {n}")
    assert person(s, "Alex") == alex.who and person(s, "Kim") == kim.who
    assert Own(s, "Kim", home=True).now()["home"] == alex.who
    assert homes(s)[alex.who]["name"] == "Study"


def test_homes_limit_leaving(s):
    """A window sent out before restart keeps its limit on the monitor."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        alex = Own(q, "Alex", home=True)
        w = home.launch(q, "notebook", alex.cursor)
        level(q, "everyone", "window", w, "see")
        q.cmd("send", w, "screen", "HEADLESS-1")
    with home.session("again") as q:
        kim = Own(q, "Kim")
        home.offer(q, 1)
        home.back(q)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["output"] == "HEADLESS-1" and w["access"]["everyone"] == "see", w
        assert refused(q.q.cmd("click", kim.cursor, *kim.spot("NOTEBOOK_MARKER")))


def test_homes_limit_arriving(s):
    """A limit follows an app into a closed home, through restart and back out."""
    home = Reopening(s)
    with home.session("first", crash=True) as q:
        alex, kim = Own(q, "Alex"), Own(q, "Kim")
        w = home.launch(q, "notebook", alex.cursor)
        level(q, kim.cursor, "window", w, "nothing")
        q.cmd("send", w, "screen", f"home:{alex.who}")
    with home.session("again") as q:
        home.offer(q, 0)
        kim, alex = Own(q, "Kim"), Own(q, "Alex", home=True)
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["home"] == alex.who and w["access"]["people"] == {str(kim.who): "nothing"}, w
        q.cmd("send", w["id"], "screen", "HEADLESS-1")
        assert not kim.see()["windows"]
        level(q, kim.cursor, "window", w["id"], "default")
        assert kim.spot("NOTEBOOK_MARKER")


def test_homes_limit_after_revoke(s):
    """Withdrawing an invitation preserves the window limit, but not a grant."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = (Own(q, name, home=True) for name in ("Alex", "Kim"))
        study = f"home:{alex.who}"
        level(q, kim.cursor, "desktop", study, 1, "all")
        kim.cmd("desktop", "home", alex.who)
        w = home.launch(q, "notebook", alex.cursor)
        level(q, "everyone", "window", w, "see")
        level(q, kim.cursor, "window", w, "all")
        kim.cmd("click", *kim.spot("NOTEBOOK_MARKER"))
        level(q, kim.cursor, "desktop", study, 1, "nothing")
        assert not kim.see()["windows"]
    with home.session("again") as q:
        alex, kim = (Own(q, name, home=True) for name in ("Alex", "Kim"))
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["access"] == {"everyone": "see", "people": {}}, w
        assert refused(q.q.cmd("desktop", kim.cursor, "home", alex.who))
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "all")
        kim.cmd("desktop", "home", alex.who)
        assert refused(q.q.cmd("click", kim.cursor, *kim.spot("NOTEBOOK_MARKER")))


def test_homes_unwatched(s):
    """A home holds frame callbacks until somebody looks at it again."""
    alex = Own(s, "Alex", home=True)
    app = Told(s, alex.cursor)
    app.new("paper")
    alex.cmd("desktop", 1)
    clock = Told(s, 1)
    clock.new("clock")
    app.do("frames", "paper", "993366", 12)
    clock.do("frames", "clock", "336699", 20)
    wait_for(lambda: len(clock.heard("painted")) == 20, "frames on the monitor")
    assert not app.heard("painted")
    alex.cmd("desktop", "home")
    wait_for(lambda: len(app.heard("painted")) == 12, "frames to resume at home")


def test_homes_move_offer(s):
    """An explicit move updates the offer immediately in both directions."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex")
        w = home.launch(q, "notebook", alex.cursor)
        place = f"home:{alex.who}"
        q.cmd("send", w, "screen", place)
        private = home.env["QOO_SETTINGS"] + ".homes"
        assert "notebook" in read(private) and "notebook" not in read(home.state)
        q.cmd("send", w, "screen", "HEADLESS-1")
        assert "notebook" not in read(private) and "notebook" in read(home.state)
        q.cmd("send", w, "screen", place)
        assert "notebook" in read(private) and "notebook" not in read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        alex = Own(q, "Alex")
        home.offer(q, 1, alex.cursor)
        home.back(q, alex.cursor)
        assert titled(q, "NOTEBOOK_MARKER")["home"] == alex.who


def test_homes_backdrop(s):
    """The built-in style goes with this home and no other screen."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = (Own(q, name, "1600x900", home=True) for name in ("Alex", "Kim"))
        study = f"home:{alex.who}"
        level(q, kim.cursor, "desktop", study, 1, "see")
        before = alex.pixel(160, 360)
        assert not q.q.cmd("home-backdrop", study, "absent")["ok"]
        q.cmd("home-backdrop", study, "mist")
        after = alex.pixel(160, 360)
        assert after != before and kim.pixel(160, 360) == before
        assert homes(q)[alex.who]["backdrop"] == "mist"
        kim.cmd("desktop", "home", alex.who)
        assert kim.pixel(160, 360) == after
        kim.cmd("desktop", 1)
        assert kim.pixel(160, 360) == before
        assert "mist" not in read(home.env["QOO_SETTINGS"])
    with home.session("again") as q:
        alex = Own(q, "Alex", "1600x900", home=True)
        assert alex.pixel(160, 360) == after
        q.cmd("home-backdrop", f"home:{alex.who}")
        assert alex.pixel(160, 360) == before


def test_homes_admitted_later(s):
    """Waiting, admission, a first visit and being kept out can span restarts."""
    home = Reopening(s)
    with home.session("pending") as q:
        q.cmd("person", "signed", "ts:9", "alex@example.com", "Alex")
        assert not homes(q)
    with home.session("admit") as q:
        who = person(q, "Alex")
        assert not homes(q)
        q.cmd("person", who, "enter", "on")
        assert not homes(q)
    with home.session("first") as q:
        who = person(q, "Alex")
        assert not homes(q)
        a = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert a["home"] == who
        q.cmd("desktop-name", f"home:{who}", 1, text="Studio")
        q.cmd("person", who, "enter", "off")
        assert a["cursor"] not in q.cursors()
    with home.session("again") as q:
        who = person(q, "Alex")
        assert not q.q.cmd("audience", "new", f"person={who}", "screen=800x600")["ok"]
        q.cmd("person", who, "enter", "on")
        a = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert a["home"] == who and homes(q)[who]["name"] == "Studio"


def test_homes_invitation_after_forget(s):
    """An invitation is for one enrollment. A new Kim cannot use the old Kim's place."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "all")
        kim.cmd("desktop", "home", alex.who)
        q.cmd("cursor-name", alex.cursor, text="Alex Two")
        q.cmd("audience", kim.id, "end")
        q.cmd("person", kim.who, "forget")
    with home.session("again") as q:
        alex = Own(q, "Alex Two", home=True)
        kim = Own(q, "Kim", home=True)
        assert set(homes(q, kim.cursor)) == {kim.who}
        assert not q.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
        w = q.spawn_window(alex.cursor, "foot -T private -w 340x220 -e cat")["id"]
        level(q, kim.cursor, "window", w, "all")
        assert not q.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
        assert not kim.see()["windows"]


def test_homes_switches(s):
    """After restart Kim can move and Sam can close. Neither can type."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim, sam = (Own(q, name, home=True) for name in ("Alex", "Kim", "Sam"))
        study = f"home:{alex.who}"
        level(q, "everyone", "desktop", study, 1, "see+move")
        level(q, sam.cursor, "desktop", study, 1, "see+close")
        q.cmd("cursor-name", alex.cursor, text="Alex Two")
        q.cmd("cursor-name", sam.cursor, text="Sam Two")
    with home.session("again") as q:
        alex, kim, sam = (Own(q, name, "1600x900", home=True) for name in ("Alex Two", "Kim", "Sam Two"))
        w = q.spawn_window(alex.cursor, "foot -T paper -w 400x250 -e cat")["id"]
        q.cmd("place", w, 300, 200)
        for one in (kim, sam):
            one.cmd("desktop", "home", alex.who)
            assert not q.q.cmd("click", one.cursor, *one.spot("paper", 100, 100))["ok"]
        for one in (sam, kim):
            x, y = one.spot("paper", 100, 12)
            q.q.cmd("drag", one.cursor, x, y, x + 60, y + 40)
            assert place(q, w) == ((300, 200) if one is sam else (360, 240))
        denied = q.q.cmd("click", kim.cursor, *kim.spot("paper", -18, 14))
        assert denied["code"] == "denied" and w in q.windows()
        sam.cmd("click", *sam.spot("paper", -18, 14))
        wait_for(lambda: w not in q.windows(), "Sam to close the window")


def test_homes_reopen_full_and_pinned(s):
    """Reopening a pin and a full-screen window recreates no public row or offer."""
    home = Reopening(s)
    with home.session("first") as q:
        one = Own(q, "Alex", home=True)
        pin = home.launch(q, "notebook", one.cursor)
        q.cmd("pin", pin, "desktops", "on")
        full = home.launch(q, "scribble", one.cursor)
        q.cmd("fullscreen", full, "on")
        assert q.windows()[full]["desktop"] == 2
    assert not read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        one = Own(q, "Alex", home=True)
        home.offer(q, 2, one.cursor)
        home.back(q, one.cursor)
        pin = titled(q, "NOTEBOOK_MARKER")
        other = titled(q, "SCRIBBLE_MARKER")
        assert pin["every_desktop"] and pin["home"] == other["home"] == one.who
        assert other["desktop"] == 1 and not other["fullscreen"]
        one.cmd("desktop", 1)
        assert not one.see()["windows"]


def test_homes_atomic_save(s):
    """An open reader keeps the old snapshot. Restart after a crash gets the new one."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"] + ".homes"
    with home.session("first", crash=True) as q:
        alex = Own(q, "Alex", home=True)
        study = f"home:{alex.who}"
        q.cmd("desktop-name", study, 1, text="First")
        with open(path) as old:
            q.cmd("desktop-name", study, 1, text="Second")
            assert os.fstat(old.fileno()).st_ino != os.stat(path).st_ino
            assert "First" in old.read() and "Second" in read(path)
            assert os.stat(path).st_mode & 0o777 == 0o600
    with home.session("again") as q:
        assert homes(q)[person(q, "Alex")]["name"] == "Second"


def test_homes_single_writer(s):
    """While the private store is locked, a second session cannot read or replace it."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"] + ".homes"
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-name", f"home:{alex.who}", 1, text="First")
        good = read(path)
        with home.session("second") as other:
            second = Own(other, "Alex", home=True)
            assert not homes(other)[second.who]["name"]
            other.cmd("desktop-name", f"home:{second.who}", 1, text="Temporary")
        assert read(path) == good
    with home.session("again") as q:
        assert homes(q)[person(q, "Alex")]["name"] == "First"


def test_homes_reserved_records(s):
    """Old public files cannot supply a view or an offer for a reserved connector."""
    home = Reopening(s)
    with home.session("first") as q:
        q.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
        look(q, 1, "pan", 300, -170)
        home.launch(q, "scribble")
    for path in (home.views, home.state):
        text = read(path)
        assert "HEADLESS-1" in text
        with open(path, "w") as f:
            f.write(text.replace("HEADLESS-1", "HOME-0000000000000001"))
    with home.session("again") as q:
        home.offer(q, 0)
        assert look(q, 1)["x"] == 0
        one = Own(q, "Alex", home=True)
        home.offer(q, 0, one.cursor)
        assert not q.windows()
    assert "HOME-" not in read(home.state) + read(home.views)


def test_homes_widget_page(s):
    """A marked page requested from home arrives on that desktop from its first map."""
    alex, kim = (Own(s, name, home=True) for name in ("Alex", "Kim"))
    mark = s.cmd("widget-page", text=f"by={alex.cursor}\nnear=1\npage=study\nwidth=400\nheight=300\n")["mark"]
    w = s.spawn_window(1, f"env QOO_WIDGET_PAGE={mark} foot -T StudyPage -w 400x300 -e cat")
    assert w.get("widget") and w["page"] == "study" and w["opened_by"] == alex.who, w
    assert w["output"] is None and w["home"] == alex.who, w
    assert s.cmd("widget-page", "came")["window"] == w["id"]
    assert alex.spot("StudyPage") and not kim.see()["windows"]
    assert not any(w["id"] in row for row in s.cmd("desktops")["screens"][0]["windows"])
    assert not s.q.cmd("shot", "screen", f"home:{alex.who}")["ok"]
    alex.cmd("desktop", 1)
    assert not alex.see()["windows"]
    alex.cmd("desktop", "home")
    assert alex.spot("StudyPage")


def bar(s, one, *kinds):
    """The buttons of those kinds in somebody's bar: kind, number, and whose it is."""
    return [(i["kind"], i["id"], i.get("person")) for i in s.cmd("panel", one.cursor)["items"]
            if i["kind"] in kinds]


def test_homes_in_the_bar(s):
    """Home comes first in the bar, one press away and back. The homes of others are behind
    one button, for those who may go there. The main screen has only that, for an admin."""
    places = ("home", "desktop", "desktops", "homes")
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    four = [("desktop", n, None) for n in (1, 2, 3, 4)]
    assert bar(s, alex, *places) == [("home", 1, alex.who), *four]
    assert bar(s, sam, *places) == [("home", 1, sam.who), *four, ("homes", 0, None)]
    assert {i["kind"] for i in s.cmd("panel", 1)["items"]} & {"home", "homes"} == {"homes"}
    tap(alex, "desktop", 2)
    assert where(s, alex) == (None, 2) and bar(s, alex, *places) == [("home", 1, alex.who), *four]
    tap(alex, "home", 1)
    assert where(s, alex) == (alex.who, 1)

    # An admin has all of them, by name; and then the button says whose it is.
    s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")
    tap(sam, "homes")
    told = {r["id"]: (r["label"], r.get("value")) for r in sheet(s, sam.cursor)["rows"] if r["id"]}
    assert told == {f"home-of-{alex.who}": ("Alex", "1 window"), f"home-of-{kim.who}": ("Kim", "No windows")}, told
    click_row(s, f"home-of-{alex.who}", sam.cursor)
    assert where(s, sam) == (alex.who, 1)
    assert bar(s, sam, *places) == [("home", 1, sam.who), *four, ("homes", 1, alex.who)]
    tap(sam, "homes", 1)  # (the list again)
    click_row(s, f"home-of-{kim.who}", sam.cursor)
    assert where(s, sam) == (kim.who, 1)
    tap(sam, "desktop", 3)
    assert where(s, sam) == (None, 3)

    # Somebody else has the button once they were let in, and loses it with that.
    assert not bar(s, kim, "homes")
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
    assert bar(s, kim, "homes") == [("homes", 0, None)]
    tap(kim, "homes")
    assert ids(s, kim) == [f"home-of-{alex.who}"]
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "default")
    assert not bar(s, kim, "homes")
    wait_for(lambda: not sheet(s, kim.cursor) or not ids(s, kim), "nothing to choose in a list of nothing")
    assert where(s, kim) == (kim.who, 1)
    s.alive()


def test_home_with_only_a_widget(s):
    """A visitor with one visible widget should not be told the desktop is empty."""
    owner, visitor = [Own(s, name, home=True) for name in ("Alex", "testing")]
    widget = Told(s, owner.cursor).new("Clock")
    s.cmd("widget", widget, "on")
    level(s, visitor.cursor, "desktop", f"home:{owner.who}", 1, "see")

    def count():
        tap(visitor, "homes")
        value = sheet_row(s, f"home-of-{owner.who}", visitor.cursor)["value"]
        visitor.cmd("sheet", "close")
        return value
    assert count() == "1 widget  ·  look only"
    admin = Own(s, "Jo", home=True)
    level(s, admin.cursor, "admin", "on")
    admin.cmd("desktop", "home", owner.who)
    admin.cmd("move", *admin.item("homes", 1))
    tip = next(t["text"] for t in s.cmd("tips")["cursors"] if t["id"] == admin.cursor)
    assert "1 widget" in tip and "name it" not in tip, tip
    level(s, visitor.cursor, "window", widget, "nothing")
    assert count() == "No windows  ·  look only"


def test_others_menu_width(s):
    """Long names have room beside their details, or the details go underneath."""
    name = "Team 01 communications and operations"
    team = Own(s, name, home=True)
    for size, width in (("1280x800", 420), ("390x844", 374)):
        visitor = Own(s, "Sam" if width == 420 else "Kim", size, home=True)
        level(s, visitor.cursor, "desktop", f"home:{team.who}", 1, "see")
        if width == 420:
            tap(visitor, "homes")
        else:
            tap(visitor, "desktops", 1)
            click_row(s, "homes", visitor.cursor)
        menu = sheet(s, visitor.cursor)
        assert menu["width"] == width and menu["x"] >= 0, menu
        row = sheet_row(s, f"home-of-{team.who}", visitor.cursor)
        assert row["label"] == name and row["height"] > 40 and row["visible"], row
        click_row(s, row["id"], visitor.cursor)
        assert where(s, visitor) == (team.who, 1)


def test_find_others(s):
    """The search follows the list one may visit. An empty result never opens a desktop."""
    kim = Own(s, "Kim", "390x844", home=True)
    who = [person(s, f"Team {i:02d}") for i in range(1, 11)]
    share = lambda i, allow: level(s, kim.cursor, "desktop", f"home:{who[i]}", 1, "see" if allow else "default")
    for i in range(9):
        share(i, True)
    tap(kim, "desktops", 1)
    click_row(s, "homes", kim.cursor)
    assert "find" not in ids(s, kim)
    share(9, True)
    wait_for(lambda: "find" in ids(s, kim), "the tenth desktop")
    s.type(kim.cursor, "team 09")
    assert ids(s, kim) == ["find", f"home-of-{who[8]}"]
    share(8, False)
    wait_for(lambda: ids(s, kim) == ["find"], "no matches after sharing ends")
    kim.cmd("key", "Return")
    assert where(s, kim) == (kim.who, 1)
    kim.cmd("key", "Escape")
    assert "find" not in ids(s, kim) and len(ids(s, kim)) == 9
    share(8, True)
    click_row(s, "find", kim.cursor)
    s.type(kim.cursor, "10")
    click_row(s, "find", kim.cursor, "tail")
    assert len(ids(s, kim)) == 11
    s.type(kim.cursor, "09")
    kim.cmd("key", "Return")
    assert where(s, kim) == (who[8], 1)


test_find_others.settings = "".join(f"person.{i}=Team {i:02d}|all|#336699\n" for i in range(1, 11))


def test_home_menu_names(s):
    """An existing destination says why Go is unavailable. Another person's
    long name leaves room for the full description of their desktop."""
    name = "Alexandra Chen-Henderson Rodriguez"
    alex = Own(s, name, "390x844", home=True)
    tap(alex, "desktops", 1)
    click_row(s, "this", alex.cursor)
    here = sheet_row(s, "go", alex.cursor)
    assert not here["enabled"] and here["label"] == "You’re here", here
    s.cmd("sheet", 1, "person", alex.who)
    assert f"{name}’s own desktop" in sheet_row(s, "go")["label"]


def test_homes_menu(s):
    """How a home is, is for its owner and admins to say, in its menu; a visitor can only go
    there. Nobody can remove one, or make a second."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    home = lambda: homes(s)[alex.who]
    everything = {"rename", "colour", "infinite", "background"}
    tap(alex, "home", 1, "right")
    told = set(ids(s, alex))
    assert told == everything | {"who-everyone", f"who-{kim.who}"}, told
    assert sheet(s, alex.cursor)["title"] == "Your own desktop"
    pick(s, f"who-{kim.who}", "see", alex.cursor)
    assert set(homes(s, kim.cursor)) == {alex.who, kim.who}
    click_row(s, "background", alex.cursor)
    first = home()["backdrop"]
    assert first
    click_row(s, "background", alex.cursor)
    assert home()["backdrop"] not in (None, first)
    click_row(s, "infinite", alex.cursor)
    assert home()["infinite"]
    tap(alex, "home", 1, "right")
    click_row(s, "rename", alex.cursor)
    s.cmd("type", alex.cursor, text="Study")
    s.cmd("key", alex.cursor, "Return")
    assert home()["name"] == "Study"

    # A visitor: nothing to change, and what it is called is not for them.
    kim.cmd("desktop", "home", alex.who)
    tap(kim, "homes", 1, "right")
    page = sheet(s, kim.cursor)
    assert not set(ids(s, kim)) & (everything | {"add", "remove", "who-everyone"}), page
    assert page["title"] == "Alex’s own desktop" and "Study" not in json.dumps(page)
    s.cmd("key", kim.cursor, "Escape")

    # An admin has it all but the name, which they do not get to read; and nothing of it once
    # they are none, even with the menu open.
    s.cmd("person", kim.who, "admin", "on")
    tap(kim, "homes", 1, "right")
    everything.remove("rename")
    assert everything | {"who-everyone"} <= set(ids(s, kim))
    assert not {"rename", "add", "remove"} & set(ids(s, kim))
    s.cmd("person", kim.who, "admin", "off")
    if "infinite" in ids(s, kim):
        click_row(s, "infinite", kim.cursor)
    assert home()["infinite"] and home()["name"] == "Study"
    tap(kim, "homes", 1, "right")
    assert not set(ids(s, kim)) & everything
    s.cmd("key", kim.cursor, "Escape")

    # Or once nobody is there any more whose it is.
    s.cmd("person", kim.who, "admin", "on")
    s.cmd("audience", alex.id, "end")
    tap(kim, "homes", 1, "right")
    was = home()
    assert "colour" in ids(s, kim)
    s.cmd("person", alex.who, "forget")
    wait_for(lambda: not sheet(s, kim.cursor), "the menu of a home that is nobody's to go")
    tap(kim, "homes", 1, "right")
    assert not set(ids(s, kim)) & (everything | {"who-everyone"}), was
    s.alive()


def test_homes_carry(s):
    """A window goes home and back from its menu, or along with Mod+Ctrl+Shift. That is for
    whoever opened it, whoever's home it is on, and admins: others would lose it."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    place = lambda n=w: (s.windows()[n].get("home"), s.windows()[n]["desktop"])

    def menu(one, n=w):
        s.cmd("sheet", one.cursor, "window", n)
        return {i for i in ids(s, one) if i.startswith(("send-", "out-"))}
    assert place() == (alex.who, 1) and menu(alex) == {"out-1", "out-2", "out-3", "out-4"}
    click_row(s, "out-2", alex.cursor)
    assert place() == (None, 2) and where(s, alex) == (alex.who, 1), "it goes alone"
    alex.cmd("desktop", 2)
    assert "send-home" in menu(alex)
    s.cmd("sheet", alex.cursor, "close")

    # Not somebody else's window, by the menu or by the keys.
    kim.cmd("desktop", 2)
    kim.cmd("click", *kim.spot("notebook"))
    assert s.cursors()[kim.cursor]["focus"] == w
    assert {"send-1", "send-3"} <= menu(kim) and "send-home" not in menu(kim)
    s.cmd("sheet", kim.cursor, "close")
    s.cmd("key", kim.cursor, "alt+ctrl+shift+0")
    assert place() == (None, 2) and where(s, kim) == (None, 2)
    s.cmd("key", kim.cursor, "alt+ctrl+0")
    assert where(s, kim) == (kim.who, 1)

    # Their own: along the row and straight there, with the window or without.
    keys = lambda *names: [s.cmd("key", alex.cursor, "alt+ctrl+" + n) for n in names]
    alex.cmd("click", *alex.spot("notebook"))
    keys("shift+0")
    assert place() == where(s, alex) == (alex.who, 1) and s.cursors()[alex.cursor]["focus"] == w
    keys("Left")
    assert where(s, alex) == (alex.who, 1)
    keys("Right")
    assert where(s, alex) == (None, 1) and place() == (alex.who, 1)
    level(s, alex.cursor, "desktop", screen_name(s), 1, "nothing")
    keys("0", "shift+Right")  # (past the one that is not for them)
    assert place() == where(s, alex) == (None, 2)
    keys("shift+Left")
    assert place() == where(s, alex) == (alex.who, 1)
    keys("3")
    assert where(s, alex) == (None, 3)

    # What a visitor has opened there can be put out by whoever lives there. The visitor
    # takes nothing of theirs along.
    level(s, kim.cursor, "desktop", f"home:{alex.who}", 1, "all")
    kim.cmd("desktop", "home", alex.who)
    v = s.spawn_window(kim.cursor, "foot -T letters -w 300x200 -e cat")["id"]
    assert place(v) == (alex.who, 1) and not menu(kim, w)
    assert {"send-home", "out-2"} <= menu(kim, v)
    s.cmd("sheet", kim.cursor, "close")
    alex.cmd("desktop", "home")
    menu(alex, v)
    click_row(s, "out-3", alex.cursor)
    assert place(v) == (None, 3) and place() == (alex.who, 1)
    s.alive()


def test_homes_shared_with_somebody(s):
    """Whoever is let into a home hears of it on their own screen, once, and can go there from
    that; a visitor's menu says what they may do and has the way back."""
    alex, kim, sam = [Own(s, n, home=True) for n in ("Alex", "Kim", "Sam")]
    here = f"home:{alex.who}"
    notes = lambda one: [(r["id"], r["label"].split("\n")[0]) for r in sheet(s, one.cursor)["rows"]
        if r["id"].startswith("notice-")]

    def told(one):
        one.cmd("click", *one.item("clock"))
        rows = notes(one)
        one.cmd("sheet", "close")
        return [label for _, label in rows]
    tap(alex, "home", 1, "right")
    page = sheet(s, alex.cursor)["rows"]
    assert any("Only you and admins" in r["label"] for r in page), page
    assert next(r for r in page if r["id"] == "who-everyone")["value"] == "not shared"
    pick(s, f"who-{kim.who}", "see", alex.cursor)
    assert not any("Only you and admins" in r["label"] for r in sheet(s, alex.cursor)["rows"])
    pick(s, f"who-{kim.who}", "use", alex.cursor)  # (more than before is no news)
    alex.cmd("sheet", "close")
    want = "Alex shares their desktop with you"
    assert told(kim) == [want] and not told(sam) and not told(alex) and not s.notifications()

    # Taken back it is nowhere to be read, and then there is one again and not two.
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    assert not told(kim)
    level(s, "everyone", "desktop", here, 1, "see")
    assert told(sam) == [want]
    level(s, kim.cursor, "desktop", here, 1, "see")
    assert told(kim) == [want]

    # It is the way there, and the menu there the way back.
    kim.cmd("click", *kim.item("clock"))
    click_row(s, notes(kim)[0][0], kim.cursor)
    assert where(s, kim) == (alex.who, 1)
    tap(kim, "homes", 1, "right")
    rows = sheet(s, kim.cursor)["rows"]
    assert any(r["label"] == "Shared with you  ·  Look only" for r in rows), rows
    assert not [r for r in rows if r["id"] == "go"]
    click_row(s, "back", kim.cursor)
    assert where(s, kim) == (kim.who, 1)
    tap(kim, "homes", 0)
    row = next(r for r in sheet(s, kim.cursor)["rows"] if r["id"] == f"home-of-{alex.who}")
    assert row["value"] == "No windows  ·  look only", row
    kim.cmd("sheet", "close")

    # They hear of it also if they may do hardly anything there; and it is the way there.
    level(s, "everyone", "desktop", here, 1, "nothing")
    for little, words in (("box", "No windows  ·  a grey box"), ("open", "No windows")):
        level(s, kim.cursor, "desktop", here, 1, "nothing")
        assert not told(kim)
        level(s, kim.cursor, "desktop", here, 1, little)
        assert told(kim) == [want], little
        tap(kim, "homes", 0)
        assert sheet_row(s, f"home-of-{alex.who}", kim.cursor)["value"] == words
        kim.cmd("sheet", "close")
    kim.cmd("click", *kim.item("clock"))
    click_row(s, notes(kim)[0][0], kim.cursor)
    assert where(s, kim) == (alex.who, 1)
    kim.cmd("desktop", "home")
    level(s, "everyone", "desktop", here, 1, "see")
    level(s, kim.cursor, "desktop", here, 1, "see")

    # A menu that is about it does not outlive that.
    alex.cmd("desktop", "home")
    s.cmd("sheet", kim.cursor, "person", alex.who)
    assert "go" in ids(s, kim)
    level(s, kim.cursor, "desktop", here, 1, "nothing")
    wait_for(lambda: not sheet(s, kim.cursor), "the menu to go with it")
    s.cmd("sheet", kim.cursor, "person", alex.who)
    assert not {"go", "home"} & set(ids(s, kim))
    kim.cmd("sheet", "close")
    level(s, kim.cursor, "desktop", here, 1, "see")

    # Nobody hears of it at the main screen, and an admin could go there anyway.
    s.cmd("person", sam.who, "admin", "on")
    level(s, "everyone", "desktop", here, 1, "nothing")
    level(s, "everyone", "desktop", here, 1, "see")
    assert not s.notifications() and told(sam) in ([], [want])
    s.alive()


def test_home_invitation_on_a_phone(s):
    """The private card visits in one press. Changing the switches replaces its details."""
    owner = Own(s, "Alex", home=True)
    visitor = Own(s, "testing", "390x844", home=True)
    other = Own(s, "Jo", home=True)
    tap(owner, "home", 1, "right")
    row = f"who-{visitor.who}"
    press(s, row, "see", owner.cursor)
    assert recent_dot(s, visitor) and not recent_dot(s, other) and not s.notifications()
    visitor.cmd("click", 190, 80)
    assert where(s, visitor) == (owner.who, 1)
    press(s, row, "open", owner.cursor)
    tap(visitor, "clock")
    assert "See, Open apps" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    visitor.cmd("sheet", "close")
    press(s, row, "see", owner.cursor)
    tap(visitor, "clock")
    assert "\nOpen apps" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    visitor.cmd("sheet", "close")
    press(s, row, "type", owner.cursor)
    tap(visitor, "clock")
    assert "Click & type" in sheet_row(s, "notice-1", visitor.cursor)["label"]
    assert "notice-2" not in ids(s, visitor)
    visitor.cmd("sheet", "close")
    pick(s, row, "nothing", owner.cursor)
    assert where(s, visitor)[0] != owner.who
    tap(visitor, "clock")
    last = sheet_row(s, "notice-1", visitor.cursor)
    assert "Desktop sharing ended" in last["label"] and not last["enabled"], last
    assert "Alex" not in json.dumps(sheet(s, visitor.cursor))
    assert not recent_dot(s, other) and not s.notifications()


def test_home_invitation_behind_welcome(s):
    """An invitation waits behind Welcome back and outlives its banner and a lock."""
    home = Reopening(s)
    with home.session("first") as q:
        visitor = Own(q, "Kim", home=True)
        home.launch(q, "notebook", visitor.cursor)
    with home.session("back", asks=True, QOO_LOCK_PASSWORD="open sesame") as q:
        owner, visitor, other = [Own(q, name, home=True) for name in ("Alex", "Kim", "Jo")]
        c = visitor.cursor
        banner = lambda: app_banner(visitor.picture())
        empty = banner()
        visitor.cmd("move", 80, 500)
        assert sheet(q, c)["title"] == "Welcome back, Kim"
        behind = banner()
        tap(owner, "home", 1, "right")
        press(q, f"who-{visitor.who}", "see", owner.cursor)
        assert recent_dot(q, visitor) and not recent_dot(q, other) and not q.notifications()
        assert home.card(q, c) and banner() == behind
        time.sleep(6.5)  # The six-second banner expires behind the question.
        assert home.card(q, c) and banner() == behind
        pick(q, "answer", "Not now", c)
        assert not sheet(q, c) and not q.windows() and banner() == empty
        assert recent_dot(q, visitor) and where(q, visitor) == (visitor.who, 1)

        q.cmd("lock")
        assert q.cmd("locked")["locked"]
        q.type(1, "open sesame\n")
        assert not q.cmd("locked")["locked"]
        assert banner() == empty and recent_dot(q, visitor)
        assert not recent_dot(q, other) and not q.notifications()
        tap(visitor, "clock")
        note = sheet_row(q, "notice-1", c)
        assert note["enabled"] and "Alex" in note["label"] and "Look only" in note["label"], note
        click_row(q, "notice-1", c)
        assert where(q, visitor) == (owner.who, 1) and not recent_dot(q, visitor)


def test_shared_desktop_from_qooers(s):
    """A change on an ordinary desktop in Qooers reaches the person it is about."""
    visitor = Own(s, "testing", home=True)
    level(s, visitor.cursor, "desktop", screen_name(s), 2, "nothing")
    qooers(s, visitor.who)
    click_row(s, "desk-2")
    click_row(s, "pick-see")
    tap(visitor, "clock")
    note = sheet_row(s, "notice-1", visitor.cursor)
    assert note["enabled"] and "Look only" in note["label"], note
    click_row(s, "notice-1", visitor.cursor)
    assert where(s, visitor) == (None, 2) and not s.notifications()
    s.cmd("sheet", 1, "close")
    window = Told(s, 1).new("Notebook")
    level(s, visitor.cursor, "window", window, "see")
    assert f"win-{window}" in qooers(s, visitor.who)
    assert "personal desktop must also be shared" in json.dumps(sheet(s))


def test_desktop_invitation_follows_its_name(s):
    """The label and the destination change together, even with history open."""
    visitor = Own(s, "testing", home=True)
    out = screen_name(s)
    level(s, visitor.cursor, "desktop", out, 2, "nothing")
    # The card in the corner, which says it without anybody asking.
    card = lambda: app_banner(visitor.picture())
    empty = card()
    qooers(s, visitor.who)
    click_row(s, "desk-2")
    click_row(s, "pick-see")
    s.cmd("sheet", 1, "close")
    second = wait_for(lambda: (now := card()) != empty and now, "the card")
    s.cmd("desktop-add", out, 1)
    third = wait_for(lambda: (now := card()) not in (second, empty) and now, "the card to say Desktop 3")
    s.cmd("desktop-remove", out, 1)
    wait_for(lambda: card() == second, "the card to say Desktop 2 again")
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: card() == third, "the card to follow it once more")
    tap(visitor, "clock")

    def title():
        return sheet_row(s, "notice-1", visitor.cursor)["label"].splitlines()[0]

    def drawn():
        rows = visitor.picture()
        return rows.crop((rows.width - 420, 40, rows.width, 260)).tobytes()

    assert title() == "Desktop 3"
    before = drawn()
    s.cmd("desktop-name", out, 3, text="Workshop")
    assert title() == "Workshop"
    wait_for(lambda: drawn() != before, "the open list to say Workshop")
    s.cmd("desktop-name", out, 3)
    s.cmd("desktop-remove", out, 1)
    assert title() == "Desktop 2"
    click_row(s, "notice-1", visitor.cursor)
    assert where(s, visitor) == (None, 2)
    s.cmd("desktop-remove", out, 2)
    tap(visitor, "clock")
    assert not any(r["id"].startswith("notice-") for r in sheet(s, visitor.cursor)["rows"])


def test_homes_on_a_phone(s):
    """In a narrow bar the one button is of where they are, with home first in its list."""
    alex = Own(s, "Alex", "390x760", home=True)
    kim = Own(s, "Kim", home=True)
    s.cmd("person", alex.who, "admin", "on")
    places = ("home", "desktop", "desktops", "homes")
    assert bar(s, alex, *places) == [("desktops", 1, alex.who)]
    tap(alex, "desktops", 1)
    rows = ids(s, alex)
    assert rows[:3] == ["home-1", "homes", "desktop-1"], rows
    click_row(s, "desktop-3", alex.cursor)
    assert where(s, alex) == (None, 3) and bar(s, alex, *places) == [("desktops", 3, None)]
    tap(alex, "desktops", 3)
    click_row(s, "homes", alex.cursor)
    click_row(s, f"home-of-{kim.who}", alex.cursor)
    assert where(s, alex) == (kim.who, 1) and bar(s, alex, *places) == [("desktops", 1, kim.who)]
    tap(alex, "desktops", 1)
    rows = ids(s, alex)
    assert rows[:3] == ["home-1", "visit-1", "desktop-1"], rows
    click_row(s, "this", alex.cursor)
    assert sheet(s, alex.cursor)["title"] == "Kim’s own desktop"
    s.cmd("key", alex.cursor, "Escape")
    tap(alex, "desktops", 1)
    click_row(s, "home-1", alex.cursor)
    assert where(s, alex) == (alex.who, 1)
    s.alive()


def test_share_from_an_admins_home(s):
    """An admin starts from a private window. A visitor needs desktop access first."""
    owner, visitor = [Own(s, name, home=True) for name in ("Owner", "testing")]
    level(s, owner.cursor, "admin", "on")
    c = owner.cursor
    w = Told(s, c).new("Notebook")
    s.cmd("sheet", c, "window", w)
    assert f"who-{visitor.who}" not in ids(s, owner)
    click_row(s, "share", c)
    assert {"move", "home-who"} <= mine_rows(s, c).keys()
    click_row(s, "home-who", c)
    pick(s, f"who-{visitor.who}", "see", c)
    owner.cmd("sheet", "close")
    s.cmd("sheet", c, "window", w)
    click_row(s, "share", c)
    assert mine_rows(s, c)[f"let-{visitor.who}"]["value"] == "see"


def test_share_window_default(s):
    """A named visitor can inherit more than Everyone on a personal desktop."""
    owner, visitor = [Own(s, name, home=True) for name in ("Alex", "testing")]
    c = owner.cursor
    w = Told(s, c).new("Notes")
    level(s, visitor.cursor, "desktop", f"home:{owner.who}", 1, "use")
    s.cmd("sheet", c, "mine", w)
    click_row(s, f"let-{visitor.who}", c)
    assert mine_rows(s, c)["pick-undo"]["label"] == "Use the default for this window"
    assert mine_rows(s, c)["pick-type"]["on"]
    click_row(s, "pick-type", c)
    click_row(s, "pick-undo", c)
    assert not mine_rows(s, c)[f"let-{visitor.who}"]["said"]
    click_row(s, f"let-{visitor.who}", c)
    assert mine_rows(s, c)["pick-type"]["on"]


def test_homes_in_mine(s):
    """Mine has what is at home first. Sharing one of those starts with who may come there;
    then it can still be kept from them, or from one of them."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    robin = Own(s, "Robin", home=True)
    out = s.spawn_window(1, "foot -T public -w 300x200 -e cat")["id"]
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    assert out != w
    s.cmd("sheet", alex.cursor, "mine")
    page = sheet(s, alex.cursor)
    assert [r["label"] for r in page["rows"] if r["kind"] == "header"] == ["Home  ·  1"]
    assert mine_rows(s, alex.cursor)[f"card-{w}"]["value"] == "You and admins"
    click_row(s, "share", alex.cursor)
    assert not {"stop", "share-back", "all-see"} & set(mine_rows(s, alex.cursor))
    click_row(s, "home-who", alex.cursor)
    pick(s, f"who-{kim.who}", "use", alex.cursor)
    s.cmd("key", alex.cursor, "Escape")

    kim.cmd("desktop", "home", alex.who)
    seen = lambda: any(n.get("title") == "notebook" for n in kim.see()["windows"])
    assert seen()
    s.cmd("sheet", alex.cursor, "mine")
    click_row(s, "share", alex.cursor)
    page = mine_rows(s, alex.cursor)
    assert f"let-{kim.who}" in page and f"let-{robin.who}" not in page and "all-see" not in page, page
    click_row(s, "stop", alex.cursor)
    assert not seen()
    click_row(s, "share-back", alex.cursor)
    assert seen() and "shared" not in s.windows()[w], s.windows()[w]
    # (For everybody who may come there it is as with any other.)
    level(s, "everyone", "desktop", f"home:{alex.who}", 1, "see")
    page = mine_rows(s, alex.cursor)
    assert {"all-see", f"let-{robin.who}"} <= set(page), page
    s.alive()


def test_homes_stay_unnamed(s):
    """What somebody calls their home, and what qoo calls it itself, is in nobody else's bar,
    menus or lists, also not for an admin. What is open there an admin finds on the main
    screen as well, as long as all who are at that are admins."""
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    s.cmd("desktop-name", f"home:{alex.who}", 1, text="Hideaway")
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    said = {}

    def look(who, what, *words):
        s.cmd("sheet", who, *words)
        said[f"{who}: {what}"] = json.dumps([sheet(s, who), s.cmd("panel", who)], ensure_ascii=False)
        s.cmd("sheet", who, "close")
    for who in (1, sam.cursor):
        look(who, "qooers", "qooers", alex.who)
        look(who, "person", "person", alex.who)
        look(who, "mine", "mine")
    s.cmd("person", sam.who, "admin", "on")
    sam.cmd("desktop", "home", alex.who)
    look(sam.cursor, "window", "window", w)
    look(sam.cursor, "qooers there", "qooers", sam.who)
    look(sam.cursor, "person there", "person", sam.who)
    tap(sam, "homes", 1)
    said["list"] = json.dumps(sheet(s, sam.cursor), ensure_ascii=False)
    s.cmd("sheet", sam.cursor, "close")
    tap(sam, "homes", 1, "right")
    said["menu"] = json.dumps(sheet(s, sam.cursor), ensure_ascii=False)
    s.cmd("sheet", sam.cursor, "close")
    s.cmd("launcher", sam.cursor, "open")
    s.type(sam.cursor, "notebook")
    said["apps"] = json.dumps(sheet(s, sam.cursor), ensure_ascii=False)
    for what, text in said.items():
        assert "Hideaway" not in text and "HOME-" not in text, (what, text)
    assert "Alex’s own desktop" in said["apps"], said["apps"]
    for who in (1, sam.cursor):
        assert "notebook" in said[f"{who}: qooers"] and "notebook" in said[f"{who}: person"], said
    s.cmd("sheet", 1, "mine")
    click_row(s, "tab-all")
    assert "notebook" in json.dumps(sheet(s))
    s.cmd("sheet", 1, "close")

    def found(who=1):
        s.cmd("launcher", who, "open")
        s.type(who, "notebook")
        windows = [(w["title"], w["desktop"]) for w in sheet(s, who)["windows"]]
        s.cmd("launcher", who, "close")
        return windows
    assert found() == [("notebook", "Alex’s own desktop")]
    pat = s.new_cursor("Pat")
    s.cmd("person", person(s, pat), "admin", "off")
    assert found() == [] == found(pat), "somebody who may not go there can read this screen"
    s.alive()


def visiting_gestures(s, how):
    """Only the visitor's picture moves. The keys and horizontal swipe take the same route."""
    owner = Own(s, "Alex", home=True)
    home = f"home:{owner.who}"
    s.cmd("desktop-infinite", home, 1, "on")
    w = s.spawn_window(owner.cursor, "foot -T Letter -w 240x160 -e cat")["id"]
    original = place(s, w)
    if how == "monitor":
        one = Desk(s)
        at_desk_visit(s, one, owner.who)
        inside = one.visit()["id"]
        here = lambda: one.whose()
    else:
        one = Own(s, "Kim", home=True)
        if how == "admin":
            s.cmd("person", one.who, "admin", "on")
        else:
            level(s, one.cursor, "desktop", home, 1, how)
        one.cmd("desktop", "home", owner.who)
        inside = one.cursor
        here = lambda: where(s, one)[0]
    start = look(s, owner.cursor)
    one.cmd("move", 180, 170)
    # Touch and trackpad pinches in a browser arrive as Ctrl plus a wheel step.
    one.cmd("key", "ctrl", "down")
    one.cmd("scroll", -1)
    one.cmd("key", "ctrl", "up")
    was = look(s, inside)["zoom"]
    assert was > 1 and look(s, owner.cursor) == start
    one.cmd("pinch", "begin")
    one.cmd("pinch", "by", .8)
    one.cmd("pinch", "by", 1.25, 12, -4)
    one.cmd("pinch", "end")
    assert abs(look(s, inside)["zoom"] - was * 1.25) < .01
    assert look(s, owner.cursor) == start

    def swipe(dx, dy=0, end="end", fingers=3):
        one.cmd("swipe", "begin", fingers)
        one.cmd("swipe", "by", dx, dy)
        one.cmd("swipe", end)

    swipe(-260, end="cancel")
    swipe(-260, fingers=2)
    swipe(0, -220)
    assert here() == owner.who
    swipe(-260)
    assert here() is None and where(s, one)[1] == 1
    if how != "monitor":
        one.cmd("desktop", "home", owner.who)
        swipe(260)
        assert here() == one.who
        # An end meant for a previous visit cannot take the new picture along.
        one.cmd("desktop", "home", owner.who)
        one.cmd("swipe", "begin")
        one.cmd("swipe", "by", -260, 0)
        one.cmd("desktop", "home")
        one.cmd("swipe", "end")
        assert here() == one.who
    assert look(s, owner.cursor) == start and where(s, owner) == (owner.who, 1)
    assert place(s, w) == original and s.windows()[w]["home"] == owner.who


def test_gestures_visiting_at_the_monitor(s):
    visiting_gestures(s, "monitor")


def test_gestures_visiting_as_admin(s):
    visiting_gestures(s, "admin")


def test_gestures_visiting_to_use(s):
    visiting_gestures(s, "use")


def test_gestures_visiting_to_see(s):
    visiting_gestures(s, "see")
    share, agent = lend(s, "only looking", how="new-view")
    for command in ("swipe", "pinch"):
        assert refused(agent.cmd(command, share["cursor"], "begin"))


def test_visit_from_the_main_screen(s):
    """An admin at the monitor goes to somebody's own desktop there, works in it, and comes
    back: by the bar, by a key, and from its menu."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    out, desk = screen_name(s), Desk(s)
    typed = os.path.join(s.dir, "typed")
    w = s.spawn_window(alex.cursor, f"foot -T notebook -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    v = s.spawn_window(kim.cursor, "foot -T letters -w 420x300 -e cat")["id"]
    mine = s.spawn_window(1, "foot -T mine -w 420x300 -e cat")["id"]
    screens = lambda: s.cmd("desktops")["screens"][0]
    assert s.cursors()[1]["focus"] == mine and desk.visit() is None
    ours = {c["color"] for c in [s.cursors()[1]]}

    at_desk_visit(s, desk, alex.who)
    inside = desk.visit()
    assert (inside["name"], inside["home"], {inside["color"]}) == (s.cursors()[1]["name"], alex.who, ours)
    assert screens()["visit"] == [screens()["current"], alex.who] and screens()["made_for"][-1] == 0
    assert s.cursors()[1]["focus"] is None and s.windows()[mine]["desktop"] == 1
    assert where(s, alex) == (alex.who, 1) and s.cursors()[alex.cursor]["focus"] == w
    assert len(s.cmd("outputs")["outputs"]) == 1

    # Click, type, move: it is their window, and it is seen on their own screen too.
    desk.cmd("move", *desk.spot("notebook"))
    wait_for(lambda: s.cursors()[1]["shape"] == s.cursors()[inside["id"]]["shape"] == "text", "the app's own pointer")
    desk.cmd("button", "left")
    assert s.cursors()[inside["id"]]["focus"] == w
    s.type(1, "from the desk")
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(typed) and open(typed).read() == "from the desk\n", "what was typed")
    was = s.windows()[w]
    x, y = desk.spot("notebook", 200, 14)
    desk.cmd("move", x, y)
    desk.cmd("button", "left", "down")
    desk.cmd("move", x + 120, y - 90)
    desk.cmd("button", "left", "up")
    now = s.windows()[w]
    assert now["x"] > was["x"] + 60 and now["y"] < was["y"] - 40 and now["home"] == alex.who, (was, now)
    assert s.pixel("visit", *desk.spot("notebook", 200, 150)) == (0x24, 0x24, 0x24)

    # What is opened there is there.
    desk.cmd("move", 20, 880)
    desk.cmd("button", "right")
    assert sheet(s, inside["id"]) and not sheet(s)
    s.cmd("key", 1, "Escape")
    assert not sheet(s, inside["id"])
    s.cmd("key", 1, "alt+Return")
    new = wait_for(lambda: set(s.windows()) - {w, v, mine}, "a terminal").pop()
    assert (s.windows()[new]["home"], s.windows()[new]["desktop"]) == (alex.who, 1)
    s.cmd("close", new)

    # And back. (The bar has the desktops for all as well.)
    tap(desk, "desktop", 2)
    wait_for(lambda: desk.visit() is None, "the desktops for all")
    assert screens()["current"] == 2 and len(screens()["names"]) == 4 and "visit" not in screens()
    wait_for(lambda: len(s.cmd("audiences")["audiences"]) == 2, "that picture to go")
    at_desk_visit(s, desk, kim.who)
    at_desk_visit(s, desk, alex.who)  # (from one to the other)
    s.cmd("key", 1, "alt+ctrl+1")
    assert desk.visit() is None and screens()["current"] == 1
    assert s.cursors()[1]["focus"] == mine, "their window is as they left it"
    at_desk_visit(s, desk, alex.who)
    tap(desk, "homes", 1, "right")
    at_desk_pick(s, desk, "back")
    assert desk.visit() is None and screens()["current"] == 1
    # By name, too: where they are.
    tap(desk, "cursor", kim.cursor)
    assert desk.whose() == kim.who
    s.cmd("desktop", 1, "next")
    assert desk.visit() is None and screens()["current"] == 2
    assert s.outputs()[out]["enabled"] and s.cursors()[1]["color"] in ours
    s.alive()


def test_visit_found(s):
    """What is open on somebody's own desktop is found from the main screen: by its name in
    Apps, in *Mine*, and on their page in *Qooers*."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    s.cmd("launcher", 1, "open")
    s.type(1, "noteb")
    s.cmd("key", 1, "Return")
    assert desk.whose() == alex.who and desk.visit()["focus"] == w and not sheet(s)
    s.cmd("key", 1, "alt+ctrl+1")
    s.cmd("sheet", 1, "mine")
    click_row(s, "tab-all")
    click_row(s, f"card-{w}")
    click_row(s, "go")
    wait_for(lambda: desk.whose() == alex.who and desk.visit()["focus"] == w, "it by way of Mine")
    s.cmd("key", 1, "alt+ctrl+1")
    s.cmd("sheet", 1, "qooers", alex.who)
    click_row(s, "go")
    wait_for(lambda: desk.whose() == alex.who, "it by way of Qooers")
    s.cmd("key", 1, "alt+ctrl+1")
    alex.cmd("desktop", 3)
    s.cmd("sheet", 1, "qooers", alex.who)
    click_row(s, "home")
    wait_for(lambda: desk.whose() == alex.who, "their home while they are elsewhere")
    # Out of there with a window, and in with it again, by the keys.
    desk.cmd("click", *desk.spot("notebook"))
    s.cmd("key", 1, "alt+ctrl+shift+2")
    assert desk.visit() is None and s.windows()[w]["desktop"] == 2 and "home" not in s.windows()[w]
    assert s.cmd("desktops")["screens"][0]["current"] == 2 and s.cursors()[1]["focus"] == w
    s.alive()


def test_visit_two_at_the_desk(s):
    """Two admins at one monitor share what is on it. Whoever used the mouse last has it in
    hand, what one holds the other does not take, and what they copied stays apart."""
    alex = Own(s, "Alex", home=True)
    pat = s.new_cursor("Pat")
    one, two = Desk(s), Desk(s, pat)
    w = s.spawn_window(alex.cursor, "foot -T paper -w 420x300 -e cat")["id"]
    at_desk_visit(s, one, alex.who)
    inside = one.visit()["id"]
    two.cmd("move", 700, 500)
    assert two.visit() and two.visit()["id"] == inside
    at = lambda: (s.cursors()[inside]["own"]["x"], s.cursors()[inside]["own"]["y"])
    assert at() == (700, 500)
    s.cmd("move", 1, 640, 300)
    assert at() == (640, 300)

    # The one drags, the other only moves their own pointer meanwhile.
    was = s.windows()[w]
    x, y = one.spot("paper", 100, 14)
    s.cmd("move", 1, x, y)
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, x + 40, y + 40)
    two.cmd("move", 60, 800)
    two.cmd("button", "left")
    s.cmd("move", 1, x + 100, y + 60)
    s.cmd("button", 1, "left", "up")
    now = s.windows()[w]
    assert abs(now["x"] - was["x"]) > 50 and s.cursors()[inside]["focus"] == w, (was, now)

    # Each has their own clipboard there.
    s.cmd("clip", 1, "set", text="the first")
    s.cmd("clip", pat, "set", text="the second")
    typed = os.path.join(s.dir, "pasted")
    s.cmd("close", w)
    t = s.spawn_window(alex.cursor, f"foot -T notes -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    for who, desk in ((1, one), (pat, two), (1, one)):
        desk.cmd("click", *desk.spot("notes"))
        assert s.cursors()[inside]["focus"] == t
        s.cmd("key", who, "ctrl+shift+v")
        s.cmd("key", who, "Return")
        time.sleep(0.2)
    wait_for(lambda: open(typed).read() == "the first\nthe second\nthe first\n", "what each of them had copied")

    # Either may turn it back, for both; and the first who goes takes it along.
    s.cmd("key", pat, "alt+ctrl+3")
    assert one.visit() is None and two.visit() is None
    at_desk_visit(s, two, alex.who)
    s.cmd("move", 1, 500, 500)
    assert one.whose() == alex.who
    s.cmd("cursor-remove", pat)
    wait_for(lambda: one.visit() is None, "the desktops for all")
    assert len(s.cmd("desktops")["screens"][0]["names"]) == 4
    s.alive()


def test_visit_clipboard(s):
    """What is copied in somebody's own desktop at the monitor is there afterwards, and what
    was copied before can be pasted there."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    typed = os.path.join(s.dir, "typed")
    s.spawn_window(alex.cursor, f"foot -T notes -w 420x300 -e sh -c 'echo treasure; cat > {typed}'")
    s.cmd("clip", 1, "set", text="brought along")
    at_desk_visit(s, desk, alex.who)
    desk.cmd("click", *desk.spot("notes"))
    s.cmd("key", 1, "ctrl+shift+v")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(typed).read() == "brought along\n", "the paste")
    x, y = desk.spot("notes", 20, 36)
    desk.cmd("click", x, y, "left", 2)
    s.cmd("key", 1, "ctrl+shift+c")
    # (Asked for while it is being replaced, the one from before is gone.)
    wait_for(lambda: s.q.cmd("clip", 1).get("text") == "treasure", "what was copied")
    s.cmd("key", 1, "alt+ctrl+1")
    assert desk.visit() is None
    assert s.cmd("clip", 1)["text"] == "treasure"
    assert s.q.cmd("clip", alex.cursor).get("text") != "treasure"
    s.alive()


def test_visit_leaves_others_alone(s):
    """Meanwhile the desktop that the monitor showed goes on: an agent there works on and has
    pictures of that. Nobody but an admin gets to see what is on the monitor."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim")
    desk, out = Desk(s), screen_name(s)
    s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")
    share, agent = lend(s, "helper")
    cid = share["cursor"]
    typed = os.path.join(s.dir, "typed")
    a = s.terminal(cid, typed)["id"]
    notes = os.path.join(s.dir, "notes")
    pinned = s.terminal(1, notes)["id"]
    s.cmd("pin", pinned, "desktops", "on")
    kim.cmd("desktop", 1)
    at_desk_visit(s, desk, alex.who)
    assert s.cursors()[cid]["desktop"] == 1 and where(s, kim) == (None, 1)
    agent.cmd("focus", cid, a)
    agent.raw(f"type {cid} still here\\n")
    wait_for(lambda: open(typed).read() == "still here\n", "what the agent typed")
    seen = lambda who: {w.get("title") for w in who.cmd("windows")["windows"]}
    assert "notebook" not in seen(agent)
    from PIL import Image
    import base64, io
    dark = Image.open(io.BytesIO(base64.b64decode(agent.cmd("shot", "cursor", cid)["png"])))
    assert dark.size == (1600, 900)
    agent.cmd("desktop", cid, 2)
    assert f"{out}.d2-" in agent.cmd("shot", "screen", out)["frame"], "it is given the one that it is on"
    assert not agent.raw(f"desktop {cid} home {alex.who}")["ok"]
    assert "visit" not in agent.cmd("desktops")["screens"][0]
    assert "Alex" not in json.dumps(agent.cmd("desktops"), ensure_ascii=False)
    count = s.cmd("desktops")["screens"][0]["current"]
    assert not s.q.cmd("desktop", kim.cursor, count)["ok"], "that one is not for them"
    assert not bar(s, kim, "homes") and len(bar(s, kim, "desktop")) == 4

    # New windows and desktops are those of the monitor itself.
    v = s.spawn_window(cid, "foot -T new -w 300x200 -e cat")["id"]
    assert s.windows()[v]["desktop"] == 2
    s.cmd("desktop-add", out)
    now = s.cmd("desktops")["screens"][0]
    assert (len(now["names"]), now["current"], now["visit"]) == (6, 6, [6, alex.who]), now
    s.cmd("desktop-remove", out, 1)
    assert desk.whose() == alex.who and s.cmd("desktops")["screens"][0]["visit"] == [5, alex.who]
    # (What is on every desktop has none of their keys while it is behind that.)
    assert s.cursors()[desk.visit()["id"]]["focus"] != pinned
    s.cmd("key", 1, "z")
    desk.cmd("move", 40, 800)
    desk.cmd("button", "left")
    s.cmd("key", 1, "z")
    s.cmd("key", 1, "Return")
    time.sleep(0.3)
    assert open(notes).read() == ""
    s.cmd("key", 1, "alt+w")
    s.cmd("overview", 1, "on")
    assert not s.cmd("overview")["screens"][0]["open"] and desk.whose() == alex.who
    s.alive()


def test_visit_only_for_admins(s):
    """Somebody at the main screen who is no admin has no such button, and does nothing to a
    home that an admin has put there. Alone, they have the monitor back."""
    alex = Own(s, "Alex", home=True)
    pat = s.new_cursor("Pat")
    s.cmd("person", person(s, pat), "admin", "off")
    desk, other = Desk(s), Desk(s, pat)
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    assert not s.q.cmd("desktop", pat, "home", alex.who)["ok"] and desk.visit() is None
    tap(other, "homes")
    assert not sheet(s, pat), "the button is there for the admin, and does nothing for others"
    at_desk_visit(s, desk, alex.who)
    was = s.cursors()[desk.visit()["id"]]["own"]
    other.cmd("move", *desk.spot("notebook"))
    s.q.cmd("button", pat, "left")
    s.cmd("key", pat, "x")
    now = s.cursors()[desk.visit()["id"]]
    assert now["own"] == was and now["focus"] != w and s.cursors()[pat]["focus"] is None
    assert s.cursors()[pat]["shape"] == "not-allowed", s.cursors()[pat]
    # No admin any more: it is not for them either.
    s.cmd("key", pat, "alt+ctrl+2")
    assert desk.visit() is None and s.cmd("desktops")["screens"][0]["current"] == 2
    s.cmd("person", person(s, pat), "admin", "on")
    at_desk_visit(s, other, alex.who)
    s.cmd("person", person(s, pat), "admin", "off")
    wait_for(lambda: desk.visit() is None and "visit" not in s.cmd("desktops")["screens"][0], "the desktops for all")
    assert len(s.cmd("desktops")["screens"][0]["names"]) == 4
    wait_for(lambda: len(s.cmd("audiences")["audiences"]) == 1, "that picture to go")
    s.alive()


def test_visit_ends(s):
    """It is over when that home goes, when its picture is ended, and with qoo; and it goes on
    through a lock, a change of size and whatever its owner does."""
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    desk, out = Desk(s), screen_name(s)
    screen = lambda: s.cmd("desktops")["screens"][0]
    over = lambda: desk.visit() is None and "visit" not in screen() and len(screen()["names"]) == 4
    at_desk_visit(s, desk, alex.who)
    s.cmd("output", out, "mode", "1280x720")
    picture = lambda: next(a for a in s.cmd("audiences")["audiences"] if a["on_monitor"])
    wait_for(lambda: (picture()["width"], picture()["height"]) == (1280, 720), "a picture as large as the monitor")
    s.cmd("output", out, "mode", "1600x900", "scale", 2)
    wait_for(lambda: (picture()["width"], picture()["height"], picture()["dense"]) == (800, 450, 2), "a sharper one")
    s.cmd("output", out, "mode", "1600x900", "scale", 1)
    wait_for(lambda: picture()["width"] == 1600, "the first size")
    s.cmd("audience", alex.id, "end")
    assert desk.whose() == alex.who, "whether they are there or not"
    s.cmd("audience", desk.visit()["own"]["audience"], "end")
    assert over()
    at_desk_visit(s, desk, alex.who)
    assert not s.q.cmd("desktop-remove", out, 5)["ok"] and desk.whose() == alex.who
    s.cmd("desktop", 1, 1)
    assert over()

    # Whose it is was forgotten: an admin who is there stays, as on a screen of their own, and
    # when they leave there is nothing left to go to.
    at_desk_visit(s, desk, alex.who)
    s.cmd("person", alex.who, "forget")
    assert desk.visit() and desk.whose() not in (alex.who, kim.who)
    s.cmd("key", 1, "alt+ctrl+1")
    assert over()
    tap(desk, "homes")
    assert ids(s, desk) == [f"home-of-{kim.who}"]
    s.cmd("launcher", 1, "close")

    # From a home with a button down, a menu open, and a window that is full screen there.
    w = s.spawn_window(kim.cursor, "foot -T letters -w 420x300 -e cat")["id"]
    at_desk_visit(s, desk, kim.who)
    desk.cmd("move", *desk.spot("letters", 200, 14))
    desk.cmd("button", "left", "down")
    s.cmd("key", 1, "alt+ctrl+2")
    assert over()
    desk.cmd("button", "left", "up")
    desk.cmd("move", 800, 500)
    desk.cmd("button", "right")
    assert sheet(s), "their own buttons work"
    s.cmd("launcher", 1, "close")
    at_desk_visit(s, desk, kim.who)
    desk.cmd("click", *desk.spot("letters"))
    s.cmd("key", 1, "alt+shift+f")
    wait_for(lambda: s.cursors()[desk.visit()["id"]]["desktop"] == 2, "it on a desktop of its own there")
    assert desk.whose() == kim.who
    s.cmd("close", w)
    wait_for(lambda: s.cursors()[desk.visit()["id"]]["desktop"] == 1, "the one before it")
    s.cmd("person", kim.who, "level", "see")
    s.cmd("cursor-name", desk.visit()["id"], text="Desk")
    s.cmd("cursor-color", 1, "#123456")
    now = desk.visit()
    assert (now["name"], now["color"]) == ("Desk", "#123456") == (s.cursors()[1]["name"], s.cursors()[1]["color"])
    s.alive()


def test_visit_locked(s):
    """A lock covers somebody's own desktop on the monitor like all else there. The password is
    typed there, and afterwards it is on the monitor as before."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    typed = os.path.join(s.dir, "typed")
    w = s.spawn_window(alex.cursor, f"foot -T notebook -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    at_desk_visit(s, desk, alex.who)
    desk.cmd("click", *desk.spot("notebook"))
    spot = desk.spot("notebook", 200, 150)
    before = s.pixel("open", *spot)
    s.cmd("key", 1, "alt+l")
    assert s.cmd("locked")["locked"] and s.pixel("locked", *spot) != before
    s.type(1, "open")
    assert s.cmd("locked")["entered"] == 4
    desk.cmd("move", spot[0], spot[1] + 60)
    s.q.cmd("button", 1, "left")
    s.cmd("key", 1, "Escape")
    s.type(1, "open sesame\n")
    assert not s.cmd("locked")["locked"] and desk.whose() == alex.who
    wait_for(lambda: s.pixel("after", *spot) == before, "the picture of it again")
    assert desk.visit()["focus"] == w
    s.type(1, "and on")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(typed).read() == "and on\n", "what was typed after it, and only that")
    s.alive()


test_visit_locked.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_visit_full_screen_cursors(s):
    """The other mouse on this monitor is still here in a full-screen window."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    other = s.new_cursor("Pat")
    app = Told(s, alex.cursor)
    win = app.new("draft")
    at_desk_visit(s, desk, alex.who)
    desk.cmd("click", *desk.spot("draft"))
    inside = desk.visit()["id"]

    def width():
        return next(i["width"] for i in s.cmd("panel", inside)["items"]
                    if i["kind"] == "cursor" and i["id"] == other)

    s.cmd("move", other, 640, 400)
    assert s.cursors()[other]["here"]
    before = width()
    desk.cmd("key", "alt+shift+f")
    wait_for(lambda: s.windows()[win]["fullscreen"], "the home window to fill the monitor")
    s.cmd("click", other, 660, 440)
    assert desk.visit()["desktop"] != 1
    assert width() == before
    desk.cmd("key", "alt+shift+f")
    assert width() == before


def test_visit_notices(s):
    """Messages to the monitor cursor stay in its clock through a visit."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)

    def message(text):
        s.cmd("dismiss", s.cmd("notify", 1, text=text)["id"])

    def recent(cursor):
        desk.cmd("click", *desk.item("clock"))
        rows = [r["label"] for r in sheet(s, cursor)["rows"] if r["id"].startswith("notice-")]
        desk.cmd("key", "Escape")
        return rows

    message("Before")
    at_desk_visit(s, desk, alex.who)
    message("During")
    assert recent(desk.visit()["id"]) == ["During", "Before"]
    desk.cmd("key", "alt+ctrl+1")
    message("After")
    assert recent(1) == ["After", "During", "Before"]


def test_visit_panel(s):
    """The home button says how to return. A banner leaves the clock menu
    readable. A focused window has an underline even behind the count."""
    alex = Own(s, "Alex", "3384x1440", home=True)
    desk = Desk(s)
    at_desk_visit(s, desk, alex.who)
    inside = desk.visit()["id"]
    desk.cmd("move", *desk.item("homes", 1))
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == inside)
    wait_for(lambda: tip()["showing"], "the note on the home button")
    assert "numbered desktop" in tip()["text"], tip()
    banner = s.cmd("notify", 1, text="Meeting")["id"]
    desk.cmd("click", *desk.item("clock"))
    page = sheet(s, inside)
    assert page["title"] == "Notifications"
    assert page["x"] + page["width"] <= next(n["x"] for n in s.notifications() if n["id"] == banner)
    desk.cmd("key", "Escape")
    s.cmd("dismiss", banner)

    app = Told(s, alex.cursor)
    windows = [app.new(f"Draft-{n}") for n in range(24)]
    s.cmd("audience", alex.id, "end")
    desk.cmd("move", 500, 500)
    shown = [i["id"] for i in s.cmd("panel", inside)["items"] if i["kind"] == "window"]
    colour = bytes.fromhex(s.cursors()[inside]["color"][1:])

    def underlined():
        x, y = desk.item("windows")
        return near(shot_pixel(s.cmd("shot", "screen", screen_name(s)), x, y + 11), colour, 6)

    s.cmd("focus", inside, next(w for w in windows if w not in shown))
    wait_for(underlined, "a line under the count")
    s.cmd("focus", inside, shown[0])
    wait_for(lambda: not underlined(), "the line to follow focus")


def test_visit_asleep(s):
    """An app keeps its pace while a monitor sleeps. A shot and the first
    frame on wake must include changes made while the monitor was off."""
    desk = Desk(s)
    alex = Own(s, "Alex", "3384x1440", home=True)
    app = Told(s, alex.cursor)
    app.new("paper")
    at_desk_visit(s, desk, alex.who)
    s.cmd("audience", alex.id, "end")
    x, y = desk.spot("paper", 55, 60)
    output = screen_name(s)
    sleeping = lambda: s.outputs()[output].get("sleeping")
    s.cmd("set", "sleep_after", 5)
    wait_for(sleeping, "the monitor to sleep")
    app.do("frames", "paper", "993366", 12)
    wait_for(lambda: len(app.heard("painted")) == 12, "frame callbacks during sleep")
    pixel = lambda: shot_pixel(s.cmd("shot", "screen", output), x, y)
    assert pixel() == (0x99, 0x33, 0x66) and sleeping()
    app.do("frames", "paper", "336699", 3)
    wait_for(lambda: len(app.heard("painted")) == 3, "another picture while asleep")
    assert sleeping()
    s.cmd("set", "sleep_after", 0)
    assert not sleeping() and pixel() == (0x33, 0x66, 0x99)
    assert desk.whose() == alex.who


test_visit_asleep.env = {"QOO_TEST_SLEEP_MS": "550"}


def test_visit_drag_icon(s):
    """The pointer on a monitor belongs to the monitor, but the icon it carries
    must still move in the picture of the home, even if nobody else is there."""
    alex = Own(s, "Alex", "1600x900", home=True)
    paper = Told(s, alex.cursor)
    paper.new("draft")
    desk = Desk(s)
    at_desk_visit(s, desk, alex.who)
    s.cmd("audience", alex.id, "end")
    paper.do("icon", "draft", "f11bc5")
    start_carry(s, paper, "draft", desk.spot("draft", 90, 90))
    for x, y in [(550, 300), (780, 550)]:
        desk.cmd("move", x, y)
        wait_for(lambda: near(shot_pixel(s.cmd("shot", "screen", "HEADLESS-1"), x + 60, y + 5), ICON, 3),
                 "the drag icon to follow the monitor pointer")
    drag_picture(s, (550, 300), showing=False)
    desk.cmd("key", "Escape")
    desk.cmd("button", "left", "up")
    wait_for(lambda: not has_icon(shot_image(s.cmd("shot", "screen", "HEADLESS-1"))), "the icon to go")


def test_visit_drag(s):
    """What is dragged from one app to another in somebody's own desktop at the monitor gets
    there. If the desktop goes meanwhile the drag is off, and the mouse is free."""
    alex = Own(s, "Alex", home=True)
    desk = Desk(s)
    src, dst = Told(s, alex.cursor, "sender"), Told(s, alex.cursor, "receiver")
    a, b = src.new("from"), dst.new("to")
    s.cmd("place", a, 200, 200)
    s.cmd("place", b, 900, 300)
    dst.do("drops", "to", "read")
    alex.cmd("focus", a)  # (nothing is dropped where somebody else types)
    at_desk_visit(s, desk, alex.who)
    start_carry(s, src, "from", desk.spot("from", 80, 80))
    drop_carried(s, src, dst, desk.spot("to", 80, 80))
    dst.listen()
    start_carry(s, src, "from", desk.spot("from", 80, 80))
    s.cmd("key", 1, "alt+ctrl+1")
    assert desk.visit() is None
    wait_for(lambda: src.heard("cancelled"), "the drag to be off")
    s.cmd("button", 1, "left", "up")
    assert not dst.heard("dropped", "received")
    w = s.spawn_window(1, "foot -T mine -w 420x300 -e cat")["id"]
    s.cmd("focus", 1, "none")
    s.click_window(1, w)
    assert s.cursors()[1]["focus"] == w
    s.alive()


def test_visit_other_monitor(s):
    """On one of two monitors: the other is as it was, and who goes there types there."""
    alex = Own(s, "Alex", home=True)
    s.cmd("output-add", "1600x900")
    first, second = [o["name"] for o in sorted(s.cmd("outputs")["outputs"], key=lambda o: o["x"])]
    boxes = {o["name"]: o for o in s.cmd("outputs")["outputs"]}
    typed, theirs = os.path.join(s.dir, "typed"), os.path.join(s.dir, "theirs")
    s.spawn_window(alex.cursor, f"foot -T notebook -w 420x300 -e sh -c 'cat > {theirs}'")
    s.cmd("move", 1, boxes[second]["x"] + 700, 500)
    w = s.terminal(1, typed)["id"]
    s.cmd("move", 1, 700, 500)
    desk = Desk(s)
    s.cmd("desktop", 1, "home", alex.who)
    assert desk.whose() == alex.who and desk.visit()["on_monitor"] == first
    # They still type on the other one, until they click here.
    s.type(1, "there")
    desk.cmd("click", *desk.spot("notebook"))
    s.type(1, "here")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(theirs).read() == "here\n", "what was typed here")
    s.cmd("key", 1, "a", "down")
    s.cmd("click", 1, boxes[second]["x"] + 700, 500)
    s.cmd("key", 1, "a", "up")
    assert s.cursors()[1]["focus"] == w
    s.type(1, " again")
    s.cmd("key", 1, "Return")
    wait_for(lambda: open(typed).read() == "there again\n", "what was typed there")
    assert s.cmd("cursors") and next(c for c in s.cursors().values() if c.get("on_monitor"))["home"] == alex.who
    s.cmd("output", first, "off")
    wait_for(lambda: not [c for c in s.cursors().values() if c.get("on_monitor")], "it to go with its monitor")
    s.cmd("output", first, "on")
    assert all("visit" not in one and len(one["names"]) == 4 for one in s.cmd("desktops")["screens"])
    s.alive()


def test_homes_left_behind(s):
    """When somebody is forgotten, an admin finds what they had open in the list, can go there
    and send it out; there is nothing else to do with that desktop, and then it is gone."""
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    s.cmd("audience", alex.id, "end")
    s.cmd("person", alex.who, "forget")
    tap(sam, "homes")
    [row] = [r for r in sheet(s, sam.cursor)["rows"] if r["id"].startswith("home-")]
    assert (row["label"], row["value"]) == ("Left behind", "1 window"), row
    click_row(s, row["id"], sam.cursor)
    assert bar(s, sam, "homes") == [("homes", 1, 0)]
    tap(sam, "homes", 1, "right")
    assert ids(s, sam) == ["back"], sheet(s, sam.cursor)
    s.cmd("sheet", sam.cursor, "window", w)
    click_row(s, "out-2", sam.cursor)
    assert s.windows()[w]["desktop"] == 2 and s.windows()[w]["output"] == screen_name(s)
    tap(sam, "home", 1)
    assert where(s, sam) == (sam.who, 1) and not bar(s, sam, "homes")
    s.alive()


def test_homes_lend_page(s):
    """An admin who lends a cursor from the menu of a home lends it for that one, by whose it
    is, and never for another when that is no choice any more."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write("#!/bin/sh\nprintf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n"
                f"echo \"$line $*\" > {s.dir}/chosen\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    alex = Own(s, "Alex", home=True)
    sam = Own(s, "Sam", home=True)
    s.cmd("person", sam.who, "admin", "on")
    tap(sam, "homes")
    click_row(s, f"home-of-{alex.who}", sam.cursor)
    tap(sam, "homes", 1, "right")
    click_row(s, "share", sam.cursor)
    click_row(s, "lend-1", sam.cursor)
    assert sheet_row(s, "lend-desktop", sam.cursor)["pick"] == "This one"
    click_row(s, "task-1", sam.cursor)
    said = sheet_row(s, "lend-summary", sam.cursor)["label"]
    assert "on Alex’s own desktop only" in said and "HOME-" not in json.dumps(sheet(s, sam.cursor)), said
    row_in_view(s, "lend-go", sam.cursor)
    click_row(s, "lend-go", sam.cursor)
    wait_for(lambda: os.path.exists(os.path.join(s.dir, "chosen")), "the task to be chosen")
    s.alive()


test_homes_lend_page.settings = "installs=1\ninstall.1=Here|http://127.0.0.1:1||\n"


def test_homes_accounts(s):
    """The machine owner's screen, a named account and an admitted login each have a home."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "me@example.com", "Sam")["person"]["id"]
    named = s.cmd("person", "named", "Studio")["person"]["id"]
    waiting = s.cmd("person", "signed", "ts:8", "kim@example.com", "Kim")["person"]["id"]
    assert not homes(s)
    assert not s.q.cmd("audience", "new", f"person={waiting}", "screen=800x600")["ok"]
    for who in (owner, named, waiting):
        if who == waiting:
            assert set(homes(s)) == {owner, named}
            s.cmd("person", waiting, "enter", "on")
        one = s.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert one["home"] == one["person"] == who, one
    assert set(homes(s)) == {owner, named, waiting}
    assert not s.cursors()[1].get("home")


def test_homes_sharing(s):
    """By default only the owner and admins visit. What they allow on the
    desktop reaches windows too, up to what the opener chose to share."""
    alex = Own(s, "Alex", home=True)
    kim = Own(s, "Kim", home=True)
    admin = Own(s, "Sam", home=True)
    s.cmd("person", admin.who, "admin", "on")
    assert set(homes(s, admin.cursor)) == {alex.who, kim.who, admin.who}
    assert set(homes(s, kim.cursor)) == {kim.who}
    assert not s.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]
    assert kim.now()["home"] == kim.who
    level(s, alex.cursor, "level", "see")
    w = s.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
    record = s.windows()[w]
    assert record["home"] == alex.who and record["output"] is None and record["opened_by"] == alex.who
    shown = lambda one: any(i.get("title") == "notebook" for i in one.see()["windows"])
    admin.cmd("desktop", "home", alex.who)
    assert shown(admin) and shown(alex)
    place = f"home:{alex.who}"
    level(s, kim.cursor, "desktop", place, 1, "see")
    assert set(homes(s, kim.cursor)) == {kim.who, alex.who}
    kim.cmd("desktop", "home", alex.who)
    assert shown(kim) and not s.q.cmd("click", kim.cursor, *kim.spot("notebook"))["ok"]
    level(s, kim.cursor, "desktop", place, 1, "use")
    kim.cmd("click", *kim.spot("notebook"))
    assert s.cursors()[kim.cursor]["focus"] == w
    level(s, kim.cursor, "shared", w, "nothing")
    assert not shown(kim) and shown(admin) and shown(alex)
    level(s, kim.cursor, "shared", w, "default")
    assert shown(kim)
    level(s, kim.cursor, "desktop", place, 1, "default")
    assert not shown(kim) and set(homes(s, kim.cursor)) == {kim.who}
    level(s, "everyone", "desktop", place, 1, "see")
    kim.cmd("desktop", "home", alex.who)
    assert shown(kim)
    level(s, kim.cursor, "desktop", place, 1, "nothing")
    assert not shown(kim) and not s.q.cmd("desktop", kim.cursor, "home", alex.who)["ok"]


def test_homes_kept_and_customized(s):
    """A home has its own settings and cannot be removed. Being kept to
    a public desktop also keeps its owner away from home."""
    alex = Own(s, "Alex", home=True)
    place = f"home:{alex.who}"
    s.cmd("desktop-name", place, 1, text="Study")
    s.cmd("desktop-color", place, 1, "#34c28a")
    s.cmd("desktop-infinite", place, 1, "on")
    home = homes(s, alex.cursor)[alex.who]
    assert (home["name"], home["color"], home["infinite"]) == ("Study", "#34c28a", True), home
    assert not s.q.cmd("desktop-remove", place, 1)["ok"]
    assert alex.now()["home"] == alex.who and "Study" not in desktop_names(s)
    alex.cmd("desktop", 1)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    assert not s.q.cmd("desktop", alex.cursor, "home")["ok"]
    assert alex.now()["output"] == "HEADLESS-1"
    click_row(s, "all")
    alex.cmd("desktop", "home")
    assert alex.now()["home"] == alex.who


def test_homes_first_hint(s):
    """Only the owner sees the hint. It lasts across restarts until first use."""
    home = Reopening(s)

    def hint(one):
        # White letters above the middle of the picture, well away from the bar.
        one.cmd("move", 20, 90)
        image = one.picture()
        w, h = image.size
        band = image.crop((0, h // 2 - 78, w, h // 2 - 22))
        return sum(band.convert('L').histogram()[180:]) > 100

    with home.session("new") as q:
        alex = Own(q, "Alex", "390x760", home=True)
        assert hint(alex)
        kim = Own(q, "Kim", "390x760", home=True)
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
        kim.cmd("desktop", "home", alex.who)
        assert hint(alex) and not hint(kim)
    with home.session("still-new") as q:
        alex = Own(q, "Alex", home=True)
        assert hint(alex)
        alex.cmd("desktop", 1)
        assert not hint(alex)
        # A launcher app closed just before shutdown would put a welcome
        # card across the same part of the picture at the next pointer move.
        w = q.spawn_window(alex.cursor, "foot -T notebook -w 420x300 -e cat")["id"]
        q.cmd("send", w, "screen", f"home:{alex.who}")
        q.cmd("close", w)
        wait_for(lambda: not q.windows(), "the first app to close")
        alex.cmd("desktop", "home")
        assert not hint(alex)
    with home.session("used") as q:
        alex = Own(q, "Alex", "390x760", home=True)
        assert not hint(alex) and not sheet(q, alex.cursor)


def test_homes_reopen_minimized(s):
    """The card follows invitations, and both public and home windows stay put away."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        level(q, kim.cursor, "desktop", f"home:{alex.who}", 1, "see")
        q.cmd("minimize", home.launch(q, "notebook", alex.cursor))
        alex.cmd("desktop", 1)
        q.cmd("minimize", home.launch(q, "scribble", alex.cursor))
        alex.cmd("desktop", "home")
    with home.session("back", asks=True) as q:
        kim = Own(q, "Kim", "390x760", home=True)
        alex = Own(q, "Alex", "390x760", home=True)
        study = f"home:{alex.who}"
        alex.cmd("move", 20, 80)
        card = lambda: home.card(q, alex.cursor)[0]
        assert card() == {"Home, shared with Kim": [("notebook", "You · minimized")],
                          "Desktop 1": [("scribble", "You · minimized")]}, card()
        alex.cmd("key", "Return")
        assert not q.windows() and card()
        level(q, kim.cursor, "desktop", study, 1, "nothing")
        assert "Home" in card() and "Kim" not in str(card()), card()
        level(q, kim.cursor, "desktop", study, 1, "see")
        kim.cmd("desktop", "home", alex.who)
        assert "Home, shared with Kim" in card()
        time.sleep(0.6)
        pick(q, "answer", "Open all (2)", alex.cursor)
        wait_for(lambda: len(q.windows()) == 2, "both minimized windows")
        settled(q)
        assert all(w["minimized"] and not w["focused_by"] for w in q.windows().values()), q.windows()
        assert titled(q, "NOTEBOOK_MARKER")["home"] == alex.who
        assert not kim.see()["windows"] and not alex.see()["windows"]
        assert titled(q, "SCRIBBLE_MARKER")["output"] == "HEADLESS-1"
        alex.cmd("desktop", 1)
        assert not alex.see()["windows"]


def test_homes_reopen_visitor(s):
    """The visitor sees whose home, never its private label. The open card follows a revocation."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        place = f"home:{alex.who}"
        q.cmd("desktop-name", place, 1, text="Study")
        level(q, kim.cursor, "desktop", place, 1, "all")
        kim.cmd("desktop", "home", alex.who)
        home.launch(q, "notebook", kim.cursor)
        kim.cmd("desktop", 1)
        home.launch(q, "scribble", kim.cursor)
    with home.session("again", asks=True) as q:
        kim = Own(q, "Kim", home=True)
        kim.cmd("move", 20, 80)
        card = home.card(q, kim.cursor)
        assert "Alex’s own desktop" in card[0] and "Study" not in str(card), card
        level(q, kim.cursor, "desktop", f"home:{person(q, 'Alex')}", 1, "nothing")
        assert not home.card(q, kim.cursor)
        home.offer(q, 1, kim.cursor)
        home.back(q, kim.cursor)
        assert titled(q, "SCRIBBLE_MARKER") and len(q.windows()) == 1


def test_homes_reopen_and_views(s):
    """Only the two people at home can see the notebook. The main screen
    offers the public app, and its files have no trace of the home."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        study = f"home:{alex.who}"
        q.cmd("desktop-name", study, 1, text="Upstairs study")
        q.cmd("desktop-infinite", study, 1, "on")
        level(q, kim.cursor, "desktop", study, 1, "use")
        w = home.launch(q, "notebook", alex.cursor)
        q.cmd("person", "everyone", "shared", w, "nothing")
        q.cmd("person", kim.who, "shared", w, "see")
        look(q, alex.cursor, "zoom", 1.25)
        here = look(q, alex.cursor, "pan", 240, -120)
        q.cmd("cursor-name", kim.cursor, text="Kim Two")
        alex.cmd("desktop", 1)
        home.launch(q, "scribble", alex.cursor)
        alex.cmd("desktop", "home")
    settings = home.env["QOO_SETTINGS"]
    assert os.stat(settings + ".homes").st_mode & 0o777 == 0o600
    public = read(settings) + read(home.state) + read(home.views)
    assert "HOME-" not in public and "Upstairs study" not in public, public
    assert "notebook" not in read(home.state) and "scribble" in read(home.state)
    with home.session("again") as q:
        home.offer(q, 1)
        q.cmd("launcher", 1, "close")
        kim, alex = Own(q, "Kim Two", home=True), Own(q, "Alex", home=True)
        assert alex.now()["home"] == alex.who and view_of(q, alex) == here
        home.offer(q, 2, alex.cursor)
        home.back(q, alex.cursor)
        w = titled(q, "NOTEBOOK_MARKER")
        assert w["home"] == w["opened_by"] == alex.who and w["output"] is None, w
        assert w["shared"] == {"everyone": "nothing", "people": {str(kim.who): "see"}}, w
        assert titled(q, "SCRIBBLE_MARKER")["output"] == "HEADLESS-1"
        kim.cmd("desktop", "home", alex.who)
        assert any(w.get("title") == "NOTEBOOK_MARKER" for w in kim.see()["windows"])
        home.offer(q, 0, alex.cursor)


def test_homes_reopen_after_leaving(s):
    """Opening the same app in public leaves its private offer alone.
    Going back to the public desktop while it starts leaves it at home."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        home.launch(q, "scribble", alex.cursor)
    assert not read(home.state)
    with home.session("again") as q:
        home.offer(q, 0)
        alex = Own(q, "Alex")
        other = home.launch(q, "scribble", alex.cursor)
        assert q.windows()[other]["output"] == "HEADLESS-1"
        alex.cmd("desktop", "home")
        app = delayed_scribble(home, q, alex.cursor)
        alex.cmd("desktop", 1)
        wid = app.new("arrived")
        w = q.windows()[wid]
        assert w["home"] == alex.who and w["output"] is None, w
        assert alex.now()["output"] == "HEADLESS-1"


def test_homes_later_windows(s):
    """An app at home opens more windows after its owner has left, or while they are on a
    shared desktop: those are at home as well, and nobody at the monitor is given them."""
    typed = os.path.join(s.dir, "typed")
    mine = s.spawn_window(1, f"foot -T mine -w 420x300 -e sh -c 'cat > {typed}'")["id"]
    alex = Own(s, "Alex", home=True)
    app = Told(s, alex.cursor)
    first = app.new("diary")
    splash = Told(s, alex.cursor)
    splash.new("splash")

    def private(w, what):
        w = s.windows()[w]
        assert w["home"] == alex.who and w["output"] is None and not w["visible"], (what, w)
        assert s.cursors()[1]["focus"] == mine, what
        assert w["opened_by"] == alex.who, (what, w)

    s.cmd("focus", 1, mine)
    time.sleep(2.2)  # (what they last did in it is no sign any more)
    alex.cmd("desktop", 1)
    private(app.new("page"), "from a shared desktop")
    s.cmd("audience", alex.id, "end")
    private(app.new("later"), "after they have left")
    private(app.new("asks", "diary"), "a dialog")
    # The first window of a program that shows another one first, too.
    splash.do("hide", "splash")
    wait_for(lambda: all(w["title"] != "splash" for w in s.windows().values()), "it to go")
    private(splash.new("main"), "after a first one that has gone")
    s.type(1, "for me")
    s.cmd("key", 1, "Return")
    wait_for(lambda: os.path.exists(typed) and read(typed) == "for me\n", "what was typed")
    again = Own(s, "Alex", home=True)
    again.cmd("desktop", "home")
    there = {w.get("title") for w in again.see()["windows"]}
    assert there >= {"diary", "page", "later", "main"}, there
    # One that is on a shared desktop opens the next one there, as ever.
    public = Told(s, 1)
    public.new("board")
    more = public.new("more")
    assert s.windows()[more]["visible"] and s.windows()[first]["home"] == alex.who


def test_take_needs_the_right_to_move(s):
    """To take a window along to another desktop is to move it."""
    app = Told(s, 1)
    w = app.new("mine")
    share, agent = lend(s, "windows=all", "Helper")
    cid = share["cursor"]
    level(s, cid, "window", w, "see+use")
    assert agent.cmd("focus", cid, w)["ok"]
    assert refused(agent.cmd("desktop", cid, 2, "take"), "denied")
    assert s.windows()[w]["desktop"] == 1 and s.cursors()[cid]["desktop"] == 1
    assert agent.cmd("desktop", cid, 2)["ok"] and s.windows()[w]["desktop"] == 1
    assert agent.cmd("desktop", cid, 1)["ok"] and agent.cmd("focus", cid, w)["ok"]
    level(s, cid, "window", w, "see+move+use")
    assert agent.cmd("desktop", cid, 2, "take")["ok"]
    assert s.windows()[w]["desktop"] == 2 and s.cursors()[cid]["desktop"] == 2


def test_visit_leaves_what_others_hold(s):
    """Somebody drags a window as another one at that monitor goes to a home: it stays on
    its desktop, and is there afterwards."""
    alex, desk = Own(s, "Alex", home=True), Desk(s)
    w = s.spawn_window(1, "foot -T held -w 420x300 -e cat")["id"]
    two = s.new_cursor("Two")
    x, y = s.windows()[w]["x"], s.windows()[w]["y"]
    s.cmd("move", two, x + 200, y + 12)
    s.cmd("button", two, "left", "down")
    s.cmd("move", two, x + 260, y + 60)
    at_desk_visit(s, desk, alex.who)
    assert s.windows()[w]["desktop"] == 1 and not s.windows()[w]["visible"], s.windows()[w]
    s.cmd("button", two, "left", "up")
    desk.cmd("desktop", 1)
    wait_for(lambda: desk.visit() is None and s.windows()[w]["visible"], "the window on its desktop")
    assert s.windows()[w]["desktop"] == 1


def test_homes_and_no_shared_desktop(s):
    """Somebody with a desktop of their own can be kept off every shared one: they are at
    home then. And whoever was let into a home can be kept off that one again."""
    out = screen_name(s)
    alex, kim = Own(s, "Alex", home=True), Own(s, "Kim", home=True)
    alex.cmd("desktop", 2)
    count = len(s.cmd("desktops")["screens"][0]["windows"])
    for d in range(1, count + 1):
        s.cmd("person", alex.who, "desktop", out, d, "nothing")
    wait_for(lambda: alex.now()["home"] == alex.who, "Alex to be at home")
    assert s.cursors()[alex.cursor]["live"] and not s.q.cmd("desktop", alex.cursor, 1)["ok"]
    two = s.new_cursor("Two")
    who = person(s, two)
    s.cmd("person", who, "admin", "off")
    s.cmd("person", who, "desktop", f"home:{kim.who}", 1, "see")
    s.cmd("person", who, "desktop", f"home:{kim.who}", 1, "nothing")


def test_unplugged_while_visiting(s):
    """The other monitor shows somebody's own desktop as the one goes that somebody with a
    screen of their own was on: they are on a desktop that is open to them at once."""
    first = screen_name(s)
    second = s.cmd("output-add", "1280x720")["name"]
    alex, kim, desk = Own(s, "Alex", home=True), Own(s, "Kim", home=True), Desk(s)
    s.cmd("desktop", kim.cursor, "screen", first, 2)
    s.cmd("move", 1, 1900, 300)
    at_desk_visit(s, desk, alex.who)
    assert s.cursors()[1]["output"] == second and kim.now()["output"] == first
    s.cmd("output-remove", first)
    c = s.cursors()[kim.cursor]
    assert c["live"] and kim.now()["output"] == second and desk.visit(), (c, kim.now())
    shown = s.cmd("desktops")["screens"][0]
    assert not shown["made_for"][c["desktop"] - 1] and c["desktop"] != shown["current"], (c, shown)
    w = s.spawn_window(kim.cursor, "foot -T hers -w 420x300 -e cat")["id"]
    assert s.windows()[w]["desktop"] == c["desktop"] and kim.spot("hers")


def test_an_old_apps_list_locks_nothing(s):
    """Lock screen is for an admin when it is picked, not when the list was opened."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("launcher", "open")
    s.type(alex.cursor, "Lock screen")
    assert sheet(s, alex.cursor)["results"][0] == "Lock screen", sheet(s, alex.cursor)
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("key", alex.cursor, "Return")
    assert s.cmd("locked")["locked"] is False


test_an_old_apps_list_locks_nothing.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_view_to_nothing(s):
    """The view goes to no window that this cursor is not to know of."""
    w = s.spawn_window(1, "foot -T secret -w 420x300 -e cat")["id"]
    s.cmd("desktop-infinite", screen_name(s), 2, "on")
    s.cmd("send", w, "desktop", 2)
    share, agent = lend(s, "windows=all", "Helper")
    cid = share["cursor"]
    assert agent.cmd("desktop", cid, 2)["ok"]
    reply = agent.cmd("view", cid, "to", w)
    assert reply["ok"], reply
    level(s, cid, "window", w, "nothing")
    assert not agent.cmd("view", cid, "to", w)["ok"]


def test_settings_unread(s):
    """Settings that are there but cannot be opened are not written over, and nobody has
    more for it: those who come wait for an admin at the main screen."""
    home = Reopening(s)
    path = home.env["QOO_SETTINGS"]
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("person", alex.who, "level", "see")
        q.cmd("desktop-name", f"home:{alex.who}", 1, text="Study")
    good, homes_file = read(path), read(path + ".homes")
    assert "Alex" in good and "Study" in homes_file
    os.chmod(path, 0)
    with home.session("shut") as q:
        assert [n["summary"] for n in q.notifications()] == ["Your settings could not be read"]
        alex = Own(q, "Alex", home=True)
        assert not q.q.cmd("desktop", alex.cursor, 1)["ok"], "a shared desktop"
        q.cmd("set", "clock", "12")
        q.cmd("person", alex.who, "level", "use")
        q.cmd("desktop", alex.cursor, 1)
    os.chmod(path, 0o600)
    assert read(path) == good and read(path + ".homes") == homes_file
    with home.session("again") as q:
        alex = Own(q, "Alex", home=True)
        assert homes(q)[alex.who]["name"] == "Study"


def test_homes_slow_disk(s):
    """What moves at home is written without anybody waiting for the disk; what is taken
    away from somebody is there before it is said to be done."""
    home = Reopening(s)
    shim = os.path.join(s.dir, "slow")
    with open(shim + ".c", "w") as f:
        f.write("#include <time.h>\nint fsync(int fd) { (void)fd; struct timespec t = {0, 900000000};\n"
                "nanosleep(&t, 0); return 0; }\n")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", shim + ".so", shim + ".c"], check=True)
    asan = os.environ.get("ASAN_OPTIONS", "") + ":verify_asan_link_order=0"
    path = home.env["QOO_SETTINGS"] + ".homes"
    with home.session("slow", LD_PRELOAD=shim + ".so", ASAN_OPTIONS=asan) as q:
        alex = Own(q, "Alex", home=True)
        w = home.launch(q, "scribble", alex.cursor)
        time.sleep(5)
        was, longest = read(path), 0
        for i in range(90):
            if i % 6 == 0 and i < 60:
                q.cmd("place", w, 100 + i, 90)
            began = time.monotonic()
            q.cmd("windows")
            longest = max(longest, time.monotonic() - began)
            time.sleep(0.1)
        assert longest < 0.6, longest
        wait_for(lambda: re.search(r"HOME-\w+\|1\|154 ", read(path)), "the last place in the file", 12)
        assert read(path) != was
        q.cmd("person", "everyone", "desktop", f"home:{alex.who}", 1, "see")
        assert "|see|" in re.search("^home.*$", read(path), re.M)[0], read(path)
        q.cmd("person", "everyone", "desktop", f"home:{alex.who}", 1, "nothing")
        assert "|nothing|" in re.search("^home.*$", read(path), re.M)[0], read(path)
        q.cmd("place", w, 333, 90)
    assert re.search(r"HOME-\w+\|1\|333 ", read(path)), read(path)


def test_homes_unreadable(s):
    """Never interpret, overwrite or publish a home we cannot read."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-name", f"home:{alex.who}", 1, text="Study")
        home.launch(q, "scribble", alex.cursor)
    path = home.env["QOO_SETTINGS"] + ".homes"
    good = read(path)
    assert good.startswith("qoo-homes 1\n") and "Study" in good and "scribble" in good
    for name, text, mode in [("newer", good.replace("homes 1", "homes 2", 1), 0o600),
                             ("short", good[:-9], 0o600),
                             ("damaged", good.replace("Study", "Other"), 0o600),
                             ("mode", good, 0o644)]:
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)
        with home.session(name) as q:
            home.offer(q, 0)
            alex = Own(q, "Alex", home=True)
            home.offer(q, 0, alex.cursor)
            assert not homes(q)[alex.who]["name"] and not q.windows()
            q.cmd("desktop-name", f"home:{alex.who}", 1, text="Temporary")
            # Nobody is forgotten in one place and kept in the other.
            q.cmd("audience", alex.id, "end")
            refused = q.q.cmd("person", alex.who, "forget")
            assert not refused["ok"] and "cannot be read" in refused["error"], refused
            q.cmd("sheet", 1, "qooers", alex.who)
            assert "forget" not in ids(q, Desk(q)) and "cannot be read" in json.dumps(sheet(q))
        assert read(path) == text and "Alex" in read(home.env["QOO_SETTINGS"])
        assert not read(home.state) and "Study" not in read(home.env["QOO_SETTINGS"])


def test_homes_unbound(s):
    """If the profile has lost someone, not even an old invitation gets in."""
    home = Reopening(s)
    with home.session("first") as q:
        alex, kim = Own(q, "Alex", home=True), Own(q, "Kim", home=True)
        study = f"home:{alex.who}"
        q.cmd("desktop-name", study, 1, text="Study")
        q.cmd("person", "everyone", "desktop", study, 1, "all")
        kim.cmd("desktop", "home", alex.who)
        home.launch(q, "notebook", kim.cursor)
    path = home.env["QOO_SETTINGS"]
    profile = read(path).replace("= Alex|", "= Robin|")
    with open(path, "w") as f:
        f.write(profile + "\ndesktops.HOME-unknown=Study\n")
    with home.session("again") as q:
        assert homes(q)[0]["name"] == "Study"
        assert "desktops.HOME-unknown" not in q.cmd("settings")["settings"]
        for name in ("Kim", "Robin", "Alex"):
            one = Own(q, name, home=True)
            assert set(homes(q, one.cursor)) == {one.who}
            assert homes(q)[one.who]["name"] == ""
            home.offer(q, 0, one.cursor)


def test_homes_signed_again(s):
    """A remembered account keeps its renamed home. Re-admission starts fresh."""
    home = Reopening(s)
    with home.session("first") as q:
        who = q.cmd("person", "signed", "ts:7", "sam@example.com", "Sam")["person"]["id"]
        q.cmd("person", who, "enter", "on")
        screen = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        q.cmd("cursor-name", screen["cursor"], text="Sam Two")
        q.cmd("desktop-name", f"home:{who}", 1, text="Studio")
        q.cmd("desktop-color", f"home:{who}", 1, "#123456")
    with home.session("again") as q:
        who = person(q, "Sam Two")
        assert homes(q)[who]["name"] == "Studio" and homes(q)[who]["color"] == "#123456"
        q.cmd("person", who, "forget")
        who = q.cmd("person", "signed", "ts:7", "sam@example.com", "Sam Two")["person"]["id"]
        q.cmd("person", who, "enter", "on")
    with home.session("new") as q:
        who = person(q, "Sam Two")
        assert who not in homes(q)
        one = q.cmd("audience", "new", f"person={who}", "screen=800x600")["audience"]
        assert one["home"] == who and homes(q)[who]["name"] == ""


def test_homes_reopen_namesake(s):
    """A new person with the same name inherits neither a view nor an offer."""
    home = Reopening(s)
    with home.session("first") as q:
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-infinite", f"home:{alex.who}", 1, "on")
        home.launch(q, "notebook", alex.cursor)
        here = look(q, alex.cursor, "pan", 240, -120)
    with home.session("forget") as q:
        q.cmd("person", person(q, "Alex"), "forget")
        alex = Own(q, "Alex", home=True)
        q.cmd("desktop-infinite", f"home:{alex.who}", 1, "on")
        home.offer(q, 0, alex.cursor)
    with home.session("again") as q:
        alex = Own(q, "Alex", home=True)
        assert alex.now()["home"] == alex.who and view_of(q, alex) != here
        home.offer(q, 0, alex.cursor)


def test_a_screen_of_ones_own(s):
    """Two people at the same qoo, each at a screen of their own: they turn to
    another desktop, open apps and work there, and nobody else's screen turns.
    On the same desktop they see each other."""
    showing = lambda: s.cmd("desktops")["screens"][0]["current"]
    s.cmd("move", 1, 500, 350)
    shared = red_terminal(s, 1)
    alex, robin = Own(s, "Alex"), Own(s, "Robin", "800x600")
    assert alex.told["own"] and alex.desktop() == robin.desktop() == 1
    # As much as there is room for: all of the desktop, under their own bar.
    for one, size in ((alex, (1200, 760)), (robin, (800, 600))):
        assert one.picture().size == size
        assert near(one.pixel(*one.spot("foot", 80, 250)), RED), one.see()
        assert abs(one.see()["zoom"] - size[0] / 1600) < 0.002, one.see()
        assert one.item("desktop", 1) and one.item("window", shared) and one.item("cursor", 1)
    # One goes to another desktop, by the bar.
    alex.cmd("click", *alex.item("desktop", 2))
    assert (alex.desktop(), robin.desktop(), showing()) == (2, 1, 1)
    assert not alex.see()["windows"] and robin.see()["windows"]
    typed = os.path.join(s.dir, "typed")
    alex.cmd("move", 600, 400)
    known = set(s.windows())
    alex.cmd("spawn", f"foot -T letter sh -c 'stty -echo; cat > {typed}'")
    letter = wait_for(lambda: set(s.windows()) - known, "the window").pop()
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == letter, "it to be theirs")
    assert s.windows()[letter]["desktop"] == 2 and showing() == 1
    assert "started_by" not in s.windows()[letter]  # (that is said of programs)
    assert s.windows()[letter]["opened_by"] == alex.who
    wait_for(lambda: os.path.exists(typed), "the terminal")
    s.type(alex.cursor, "dear robin\n")
    expect_file(typed, "dear robin\n")
    s.type(1, "x")  # (and who is at the main screen types where they were)
    assert s.cursors()[1]["focus"] == shared
    # The other one comes along, and there they both are.
    robin.cmd("key", "alt+ctrl+Right")
    assert robin.desktop() == 2 and showing() == 1
    robin.cmd("move", *robin.spot("letter", 200, 100))
    robin.cmd("click", *robin.spot("letter", 200, 100))
    assert s.cursors()[robin.cursor]["focus"] == s.cursors()[alex.cursor]["focus"] == letter
    x, y = alex.spot("letter", 200, 100)
    seen = lambda: alex.picture().crop((x - 5, y - 5, x + 60, y + 50))
    with_robin = seen()
    robin.cmd("click", *robin.item("desktop", 1))
    wait_for(lambda: seen().tobytes() != with_robin.tobytes(), "their pointer to be gone from there")
    # The main screen can turn, and nobody goes with it.
    s.cmd("desktop", 1, 2)
    assert (showing(), alex.desktop(), robin.desktop()) == (2, 2, 1)
    assert near(robin.pixel(*robin.spot("foot", 80, 250)), RED)
    s.cmd("desktop", 1, 3)
    assert (alex.desktop(), robin.desktop()) == (2, 1)
    s.type(alex.cursor, "and again\n")
    expect_file(typed, "dear robin\nand again\n")
    # Who is known by a name has one screen; and what they had open stays.
    assert s.cmd("audience", "new", "screen=640x480", "Alex")["joined"]
    s.cmd("audience", alex.id, "size", "900x700")
    assert alex.picture().size == (900, 700) and alex.now()["width"] == 900
    s.cmd("audience", alex.id, "end")
    assert alex.cursor not in s.cursors() and letter in s.windows()
    back = Own(s, "Alex")
    assert back.who == alex.who
    for words in (("screen=10x10", "Sam"), ("screen=800", "Sam"), ("screen=800x600", ""), ("screen=99999x600", "Sam")):
        assert s.q.cmd("audience", "new", *words)["ok"] is False, words
    s.alive()


def test_a_screen_just_larger_than_the_desktop(s):
    """A little extra room leaves the letters sharp. The desktop stays
    centred, and with less room it is made smaller, unless that is by next to nothing."""
    from PIL import ImageChops
    s.cmd("move", 1, 600, 400)
    app = Told(s, 1)
    w = app.new("paper")
    s.cmd("tile", w, "max")
    wait_for(lambda: s.windows()[w]["width"] == 1920, "the whole desktop")
    alex = Own(s, "Alex", "1995x1290")

    def fit(width, scale):
        s.cmd("audience", alex.id, "size", f"{width}x1290")
        assert abs(alex.see()["zoom"] - scale) < 0.001, alex.see()
        x, y, wide, high = in_picture(alex, "paper")
        assert abs(2 * x + wide - width) <= 1 and wide == round(1920 * scale)
        assert x >= 0 and x + wide <= width and y >= 34 and y + high <= 1290

    for width in (1995, 2016, 2017, 1900, 1995):
        fit(width, 1 if 1920 <= width <= 2016 else width / 1920)
    s.cmd("audience", alex.id, "size", "1910x1290")
    assert alex.see()["zoom"] == 1
    fit(1995, 1)
    x, y, wide, high = in_picture(alex, "paper")
    assert (x, y, wide, high) == (38, 139, 1920, 1046)
    # Either edge is still in the app. Just outside, only the pointer moves.
    for px in (x + 12, x + wide - 12):
        app.listen()
        alex.cmd("click", px, 500)
        wait_for(lambda: "button paper up" in app.heard("button"), "a click by the edge")
    before = alex.picture()
    app.listen()
    alex.cmd("click", 10, 500)
    after = alex.picture()
    assert not app.heard("button")
    assert ImageChops.difference(before, after).crop((0, 490, x, 540)).getbbox()
    s.cmd("fullscreen", w, "on")
    wait_for(lambda: s.windows()[w]["height"] == 1080, "fullscreen")
    assert in_picture(alex, "paper") == (x, 122, 1920, 1080)
    s.cmd("fullscreen", w, "off")
    wait_for(lambda: s.windows()[w]["height"] == high, "the frame to return")
    # A title dragged into the extra space still snaps to that side.
    a = s.spawn_window(1, "foot -T Notes -w 500x300")["id"]
    alex.cmd("drag", *alex.spot("Notes", 100, 12), 10, 500)
    wait_for(lambda: s.windows()[a]["tile"] == "left" and s.windows()[a]["width"] == 960,
             "the left half")
    assert in_picture(alex, "Notes")[:3] == (x, y, 960), alex.see()
    # On an infinite desktop a pinned window keeps that size. The desktop
    # itself can still be enlarged by as little as the person asks.
    s.cmd("pin", a, "desktops", "on")
    pinned = in_picture(alex, "Notes")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex.cmd("view", "zoom", 1.03)
    assert alex.see()["zoom"] == 1.03
    assert in_picture(alex, "Notes") == pinned


test_a_screen_just_larger_than_the_desktop.env = {"QOO_HEADLESS_SIZE": "1920x1080"}


def test_windows_on_a_screen_of_ones_own(s):
    """A window's frame does there what it does at the main screen: it is
    carried by its title, made bigger by its edge, put against a side, and its
    buttons work. Menus and the list of apps open there, for them alone."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T one -w 500x300")["id"]
    box = lambda: s.windows()[a]
    alex = Own(s, "Alex", "1600x900")  # (as big as the desktop: a point is a point)
    assert alex.see()["zoom"] == 1
    was = box()
    assert alex.spot("one", 0, 0) == (was["x"], was["y"])
    alex.cmd("drag", *alex.spot("one", 100, 12), *alex.spot("one", 0, -100))
    assert (box()["x"], box()["y"]) == (was["x"] - 100, was["y"] + was["height"] - 112), (was, box())
    was = box()
    alex.cmd("drag", *alex.spot("one", -2, -2), was["x"] + was["width"] + 98, was["y"] + was["height"] + 30)
    wait_for(lambda: box()["width"] > was["width"] + 80 and box()["height"] > was["height"] + 15, "it to be bigger")
    # Against the side of the desktop: that half of it. It is said where first.
    alex.cmd("move", *alex.spot("one", 100, 12))
    alex.cmd("button", "left", "down")
    alex.cmd("move", 700, 400)
    plain = alex.pixel(60, 700)
    alex.cmd("move", 2, 400)
    assert alex.pixel(60, 700) != plain
    alex.cmd("button", "left", "up")
    wait_for(lambda: box()["tile"] == "left" and box()["width"] == 800, "it to take that half")
    alex.cmd("drag", *alex.spot("one", 100, 12), 700, 300)
    assert box()["tile"] == "none"
    # Its own menu, there and nowhere else.
    before = s.screenshot("before")
    right_click(s, alex.cursor, *alex.spot("one", 100, 12))
    menu = sheet(s, alex.cursor)
    assert menu and (menu["x"], menu["y"]) != (0, 0)
    look = alex.picture()
    assert look.getpixel((menu["x"] + 12, menu["y"] + 30)) != plain
    s.cmd("move", 1, 1500, 850)
    s.cmd("click", 1, menu["x"] + 20, menu["y"] + menu["height"] - 10)
    assert sheet(s, alex.cursor), "another's click closed it"
    click_row(s, "minimize", alex.cursor)
    assert box()["minimized"] and not alex.see()["windows"]
    alex.cmd("click", *alex.item("window", a))
    assert not box()["minimized"] and s.cursors()[alex.cursor]["focus"] == a
    # Apps, by the button and by the key.
    alex.cmd("click", *alex.item("apps"))
    assert s.cursors()[alex.cursor]["launcher"] and not s.cursors()[1]["launcher"]
    assert "Quit qoo" not in json.dumps(sheet(s, alex.cursor))
    alex.cmd("key", "Escape")
    alex.cmd("key", "alt+space")
    alex.cmd("type", "sett")
    alex.cmd("key", "Return")
    page = wait_for(lambda: (sheet(s, alex.cursor) or {}).get("page"), "the settings")
    assert page == "qooers"
    assert sheet(s, alex.cursor)["x"] + sheet(s, alex.cursor)["width"] <= 1600
    alex.cmd("key", "Escape")
    # What the bar says of something, and a desktop in small.
    alex.cmd("move", *alex.item("desktop", 2))
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)
    wait_for(lambda: tip()["showing"], "the note")
    assert "Desktop 2" in tip()["text"]
    right_click(s, alex.cursor, *alex.item("desktop", 2))
    assert sheet(s, alex.cursor)["title"]
    alex.cmd("key", "Escape")
    # The whole of a screen: a desktop of its own, and they go there.
    alex.cmd("click", *alex.spot("one", 100, 100))
    alex.cmd("key", "alt+shift+f")
    wait_for(lambda: box()["fullscreen"] and box()["width"] == 1600, "it to fill it")
    assert alex.desktop() == box()["desktop"] == 2 and s.cmd("desktops")["screens"][0]["current"] == 1
    wait_for(lambda: any(w.get("title") == "one" for w in alex.see()["windows"]), "it to be there")
    alex.cmd("key", "alt+shift+f")
    wait_for(lambda: not box()["fullscreen"] and box()["width"] < 1000, "it to be as it was")
    assert alex.desktop() == box()["desktop"] == 1
    # Closed by its button: once they may, as somebody else opened it.
    assert refused(s.q.cmd("click", alex.cursor, *alex.spot("one", -18, 14)))
    level(s, alex.cursor, "window", a, "all")
    alex.cmd("click", *alex.spot("one", -18, 14))
    wait_for(lambda: a not in s.windows(), "it to be closed")
    del before
    s.alive()


def test_why_a_click_does_nothing(s):
    """Who presses what is not theirs is told so there, for a moment, and where what they
    type goes. A program is told in its answer, and nobody else is told a title."""
    def titled(name, x, then):
        s.cmd("spawn", 1, text=f"foot -T {name} -w 420x320 sh -c '{then}'")
        its = wait_for(lambda: next((w["id"] for w in s.windows().values() if w["title"] == name), None), name)
        put(s, its, x, 100)
        return its
    a = titled("letter", 100, "sleep 1000")
    b = titled("notes", 700, "read line; printf \"\\\\033]2;sums\\\\a\"; sleep 1000")
    alex = Own(s, "Alex", "1600x900")
    wire = Wire(alex.told["socket"])
    wire.mouse()

    def click(x, y):
        wire.move(x, y)
        wire.button(1)
        wire.button(0)
        assert wire.sync(), wire.errors
    tip = lambda who=None: next(t for t in s.cmd("tips")["cursors"] if t["id"] == (who or alex.cursor))
    focus = lambda: s.cursors()[alex.cursor]["focus"]
    click(*alex.spot("notes", 100, 100))
    wait_for(lambda: focus() == b, "them to be in it")
    assert not tip()["showing"]
    level(s, "Alex", "window", a, "see")
    x, y = alex.spot("letter", 100, 100)
    plain = alex.pixel(x + 140, y + 24)
    click(x, y)
    told = wait_for(lambda: tip()["showing"] and tip()["text"], "them to be told")
    began = time.monotonic()
    assert told == "You can only look at this window\nAn admin can let you use it\n" \
        "What you type goes to “notes”" and focus() == b, told
    assert alex.pixel(x + 140, y + 24) != plain and not tip(1)["showing"]
    # It stays while they move about there, and says what is so now.
    wire.move(x + 30, y + 30)
    alex.cmd("key", "Return")
    wait_for(lambda: "“sums”" in tip()["text"] and tip()["showing"], "the new name")
    wait_for(lambda: not tip()["showing"], "it to go by itself", timeout=8)
    assert 2.5 < time.monotonic() - began < 6 and not tip()["text"]
    assert alex.pixel(x + 140, y + 24) == plain
    # A box; near the corner of the screen it is all on it still; and allowed, it goes.
    put(s, a, 1150, 540)
    level(s, "Alex", "window", a, "box")
    click(1590, 890)
    click(1540, 860)
    assert wait_for(lambda: tip()["showing"] and tip()["text"], "them to be told").startswith(
        "This window is not open to you\n")
    level(s, "Alex", "window", a, "use")
    wait_for(lambda: not tip()["text"], "it to be so no more", timeout=2)
    click(1540, 860)
    wait_for(lambda: focus() == a and not tip()["showing"], "them to be in it")
    # The buttons of the bar as well; at once, and not only after a while.
    level(s, "Alex", "window", a, "see")
    click(*alex.item("window", a))
    assert tip()["showing"] and "only look" in tip()["text"] and focus() != a
    level(s, "Alex", "window", a, "default")
    level(s, "Alex", "level", "see")
    level(s, "Alex", "opens", "off")
    click(*alex.item("apps"))
    assert tip()["showing"] and tip()["text"].startswith("You cannot open apps here")
    assert not s.cmd("launcher", alex.cursor)["launcher"]
    # It is there while they point at something else; what they are in is closed to them,
    # or what they pressed goes.
    level(s, "Alex", "window", b, "use")
    level(s, "Alex", "window", a, "see")
    put(s, a, 100, 100)
    click(*alex.spot("sums", 100, 100))
    click(*alex.spot("letter", 100, 100))
    assert "“sums”" in tip()["text"] and tip()["showing"]
    level(s, "Alex", "window", b, "see")
    assert "“sums”" not in tip()["text"] and "only look" in tip()["text"]
    alex.cmd("move", *alex.item("desktop", 2))
    wait_for(lambda: tip()["showing"] and tip()["text"].startswith("Desktop 2"), "that desktop")
    time.sleep(4)
    assert tip()["showing"] and tip()["text"].startswith("Desktop 2")
    click(*alex.spot("letter", 100, 100))
    assert "only look" in tip()["text"]
    s.cmd("close", a)
    wait_for(lambda: not tip()["showing"] and not tip()["text"], "it to go with its window", timeout=2)
    # At the main screen as well; without a title, which others would read there.
    first, here = (Wire(os.path.join(s.runtime, "wayland-0")) for _ in range(2))
    for mouse in (first, here):  # (the first is the cursor's that is here)
        mouse.mouse()
        mouse.move(1000, 350)
        assert mouse.sync()
    kim = wait_for(lambda: next((c for c in s.cursors() if c not in (1, alex.cursor)), None), "their cursor")
    s.cmd("focus", kim, b)
    no_admin(s, kim)
    level(s, kim, "window", b, "see")
    here.button(1)
    here.button(0)
    assert here.sync()
    wait_for(lambda: tip(kim)["showing"], "them to be told")
    assert tip(kim)["text"] == "You can only look at this window\nAn admin can let you use it"
    # Somebody who leaves in the middle of it.
    click(*alex.spot("sums", 100, 100))
    assert tip()["showing"]
    s.cmd("lock")
    told = s.q.cmd("shot", "audience", alex.id)
    assert refused(told, "locked") and "locked" in told["error"], told
    s.cmd("audience", alex.id, "end")
    s.alive()


test_why_a_click_does_nothing.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_the_percentage_on_ones_own_screen(s):
    """The percentage opens four choices. Only the person who taps sees a change."""
    out = screen_name(s)
    alex = Own(s, "Alex", "320x240@3")
    c = alex.cursor
    s.cmd("person", alex.who, "admin", "off")
    assert ("zoom", 0) not in items(s, c)
    s.cmd("desktop-name", out, 1, "Downloads and work in progress")
    for _ in range(8):
        s.cmd("desktop-add", out)
    s.cmd("desktop-infinite", out, 1, "on")
    robin = Own(s, "Robin")
    main, other = infinite(s), view_of(s, robin)

    def menu():
        alex.cmd("click", *alex.item("zoom"))
        rows = sheet(s, c)["rows"]
        assert [r["label"] for r in rows] == ["Zoom in", "Zoom out", "100%", "Show all"]
        assert all(r["visible"] for r in rows)
        return sheet(s, c)

    def choose(which):
        click_row(s, "zoom-" + which, c)

    def zoom():
        return view_of(s, alex)["zoom"]

    def near():
        return alex.cmd("view")["near"]

    for width, height, scale in ((320, 240, "@3"), (390, 750, ""), (750, 330, ""), (1440, 900, "")):
        s.cmd("audience", alex.id, "size", f"{width}x{height}{scale}")
        before = view_of(s, alex)
        m = menu()
        assert m["x"] >= 0 and m["x"] + m["width"] <= width
        assert m["y"] >= 34 and m["y"] + m["height"] <= height
        assert [r["height"] for r in m["rows"]] == [32 if width == 1440 else 40] * 4
        alex.cmd("key", "Escape")
        assert not sheet(s, c) and view_of(s, alex) == before

    alex.cmd("view", "reset")
    menu()
    alex.cmd("key", "Down")
    alex.cmd("key", "Return")
    assert zoom() == 1.25
    for which, limit in (("in", 2), ("out", 0.25)):
        first = sheet_row(s, "zoom-" + which, c)
        for _ in range(16):
            row = sheet_row(s, "zoom-" + which, c)
            assert (row["x"], row["y"]) == (first["x"], first["y"])
            if not row["enabled"]:
                break
            choose(which)
        assert not row["enabled"] and zoom() == limit, (row, zoom())
    choose("reset")
    assert not sheet(s, c) and zoom() == 1
    assert infinite(s) == main and view_of(s, robin) == other

    # Fit a window at exactly 100%. Reset must still take it out of Fit.
    s.cmd("move", 1, 450, 350)
    w = s.spawn_window(1, "foot -T notes -w 600x300 sh -c 'sleep 1000'")["id"]
    alex.cmd("focus", w)
    alex.cmd("view", "reset")
    width = in_picture(alex, "notes")[2]
    s.cmd("audience", alex.id, "size", f"{width}x750")
    alex.cmd("view", "near", w)
    assert near() == w and zoom() == 1
    menu()
    alex.cmd("key", "Escape")
    assert near() == w
    for _ in range(2):
        menu()
        choose("reset")
        assert not sheet(s, c) and zoom() == 1 and not near()
    # From far off, 100% is where the window is that they are in, not between all of them.
    look(s, 1, "pan", 900, 0)
    s.spawn_window(1, "foot -T far")
    alex.cmd("focus", w)
    menu()
    choose("all")
    menu()
    choose("reset")
    x, y, wide, high = in_picture(alex, "notes")
    assert zoom() == 1 and abs(x + wide / 2 - width / 2) <= 2, (x, wide, width)

    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("view", "near", w)
    for _ in range(2):
        menu()
        choose("all")
        assert not sheet(s, c) and not near() and zoom() < 1
        x, y, wide, high = in_picture(alex, "notes")
        assert x >= 0 and y >= 34 and x + wide <= 390 and y + high <= 750
    right_click(s, c, *alex.item("zoom"))
    assert sheet_row(s, "fit", c)
    alex.cmd("key", "Escape")
    menu()
    s.cmd("desktop-infinite", out, 1, "off")
    wait_for(lambda: not sheet(s, c) and ("zoom", 0) not in items(s, c), "zoom to go")
    s.cmd("desktop-remove", out, 12)  # room for the insertion before the second one
    s.cmd("desktop-infinite", out, 2, "on")
    alex.cmd("desktop", 2)
    menu()
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: not sheet(s, c), "the desktop to be renumbered")
    assert alex.desktop() == 3
    s.alive()


def test_a_pin_on_another_desktop_of_ones_own(s):
    """Work in the pin on desktop two without following the main screen to one."""
    s.cmd("move", 1, 800, 450)
    path = os.path.join(s.dir, "typed")
    pin = s.spawn_window(1, f"foot -T bluebell -w 500x300 -e sh -c 'cat > {path}'")["id"]
    s.cmd("pin", pin, "desktops", "on")
    alex = Own(s, "Alex", "1600x900")
    alex.cmd("desktop", 2)
    assert alex.item("window", pin)
    alex.cmd("click", *alex.spot("bluebell"))
    assert alex.desktop() == 2 and s.cursors()[alex.cursor]["focus"] == pin
    s.type(alex.cursor, "hello\n")
    expect_file(path, "hello\n")
    x, y = alex.spot("bluebell", 100, 12)
    alex.cmd("drag", x, y, x + 60, y - 30)
    assert alex.desktop() == 2 and alex.spot("bluebell", 100, 12) == (x + 60, y - 30)
    right_click(s, alex.cursor, x + 60, y - 30)
    assert sheet_row(s, "every-desktop", alex.cursor) and alex.desktop() == 2
    alex.cmd("key", "Escape")
    s.cmd("minimize", pin)
    assert find_rows(s, alex.cursor, "bluebell")["windows"][0]["minimized"]
    alex.cmd("key", "Return")
    assert alex.desktop() == 2 and s.cursors()[alex.cursor]["focus"] == pin
    assert not s.windows()[pin]["minimized"] and desktops_of(s, "current") == 1


def test_a_pin_is_absent_from_a_programs_background_desktop(s):
    """A program on desktop two sees and clicks only what is on its shadow."""
    pin = s.terminal(1, os.path.join(s.dir, "typed"))["id"]
    s.cmd("pin", pin, "desktops", "on")
    share, agent = lend(s, "windows=all", "helper")
    cid = share["cursor"]
    visible = lambda: next(w["visible"] for w in agent.cmd("windows")["windows"] if w["id"] == pin)
    assert visible() and agent.cmd("desktop", cid, 2)["ok"]
    assert not visible()
    c = s.windows()[pin]["content"]
    assert agent.cmd("click", cid, c["x"] + 50, c["y"] + 50)["ok"]
    assert not s.cursors()[cid]["focus"] and s.cursors()[cid]["desktop"] == 2
    assert desktops_of(s, "current") == 1


def test_the_screen_goes_with_a_pin_on_it(s):
    """The screen whose desktop somebody has on their own goes, and comes back, while
    their pointer is on what is on all its desktops."""
    s.cmd("move", 1, 500, 350)
    pin = red_terminal(s, 1)
    s.cmd("pin", pin, "desktops", "on")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    alex = Own(s, "Alex")
    x, y = alex.spot("foot", 60, 12)
    for held in (False, True):
        alex.cmd("move", x, y)
        if held:
            alex.cmd("button", "left", "down")
        at = s.cursors()[alex.cursor]["output"]
        s.cmd("output-remove", at)
        for dx in (0, 5, 40):
            alex.cmd("move", x + dx, y)
        assert alex.see()["ok"] and s.cursors()[alex.cursor]["output"] != at
        if held:
            alex.cmd("button", "left", "up")
        s.cmd("output-add", "1600x900")
        s.cmd("desktop-infinite", s.cursors()[alex.cursor]["output"], 1, "on")
        alex.cmd("desktop", 1)
        x, y = 300, 300
        assert alex.see()["ok"] and alex.picture()
    s.alive()


test_the_screen_goes_with_a_pin_on_it.env = {"WLR_HEADLESS_OUTPUTS": "2"}


def test_a_window_opens_again_in_ones_hand(s):
    """The same window number, another opening. It stays on its desktop."""
    app = Told(s, 1)
    a = app.new("again")
    before = desktop_names(s)
    overview(s, 1, "on")
    settled(s)
    view = overview(s)
    s.cmd("move", 1, *middle(view["windows"][0]))
    s.cmd("button", 1, "left", "down")
    s.cmd("move", 1, *middle(view["new"]))
    app.do("hide", "again")
    wait_for(lambda: a not in s.windows(), "the window to go")
    app.do("show", "again")
    assert titled(s, "again")["id"] == a
    s.cmd("button", 1, "left", "up")
    assert desktop_names(s) == before and s.windows()[a]["desktop"] == 1


def test_what_somebody_may_on_their_own_screen(s):
    """What is said of somebody goes for their own screen: what they see there,
    what they can do, and which desktops there are."""
    out = screen_name(s)
    s.cmd("move", 1, 800, 450)
    app = Told(s, 1)
    a = app.new("letter")
    front = red_terminal(s, 1)
    put(s, front, 100, 100)
    alex = Own(s, "Alex", "1600x900")
    box = s.windows()[a]
    inside = box["x"] + 200, box["y"] + 200
    titles = lambda: sorted(w.get("title", "a box") for w in alex.see()["windows"])
    shown = alex.pixel(*inside)
    assert titles() == ["foot", "letter"]
    level(s, "Alex", "window", a, "box")
    assert titles() == ["a box", "foot"] and alex.pixel(*inside) != shown
    alex.s.q.cmd("click", alex.cursor, *inside)
    assert s.cursors()[alex.cursor]["focus"] != a
    assert "letter" not in json.dumps(alex.see()) and ("window", a) not in \
        {(i["kind"], i["id"]) for i in s.cmd("panel", alex.cursor)["items"]}
    level(s, "Alex", "window", a, "nothing")
    assert titles() == ["foot"]
    level(s, "Alex", "window", a, "use")
    alex.cmd("click", *inside)
    assert s.cursors()[alex.cursor]["focus"] == a
    level(s, "Alex", "window", front, "use")
    assert "not move" in s.q.cmd("drag", alex.cursor, 200, 112, 300, 300)["error"]
    assert place(s, front) == (100, 100)
    # Only to look at, in general: and one desktop that is theirs.
    for w in (a, front):
        level(s, "Alex", "window", w, "default")
    level(s, "Alex", "level", "see")
    assert s.cursors()[alex.cursor]["focus"] is None and titles() == ["foot", "letter"]
    assert refused(s.q.cmd("click", alex.cursor, 300, 300))
    windows = set(s.windows())
    alex.cmd("key", "alt+Return")
    level(s, "Alex", "desktop", out, 2, "all")
    alex.cmd("click", *alex.item("desktop", 2))
    alex.cmd("key", "alt+Return")
    its = wait_for(lambda: set(s.windows()) - windows, "their window")
    assert len(its) == 1 and s.windows()[its.pop()]["desktop"] == 2
    # Kept off the one they are on, they are on another; it is not in their bar.
    level(s, "Alex", "desktop", out, 2, "nothing")
    assert alex.desktop() == 1 and s.cursors()[alex.cursor]["live"]
    names = lambda: [i["id"] for i in s.cmd("panel", alex.cursor)["items"] if i["kind"] == "desktop"]
    wait_for(lambda: names() == [1, 3, 4], "it to be gone from their bar")
    alex.cmd("key", "alt+ctrl+2")
    assert alex.desktop() == 1
    # They have no say over others, and may be given it.
    alex.cmd("sheet", "settings", "general")
    assert sheet(s, alex.cursor)["page"] == "qooers"
    alex.cmd("sheet", "close")
    s.cmd("person", alex.who, "admin", "on")
    assert alex.see()["windows"] and names() is not None
    alex.cmd("sheet", "settings", "general")
    assert sheet(s, alex.cursor)["page"] == "general"
    alex.cmd("sheet", "close")
    s.alive()


def test_no_room_for_one_more_screen(s):
    """Nobody who comes in takes all of the computer's memory for a screen: it is
    not made, they are told why, and everything else goes on."""
    s.cmd("move", 1, 400, 300)
    a = s.spawn_window(1, "foot -T a")["id"]
    big = s.cmd("audience", "new", "screen=1920x1080", "Alex")["audience"]["id"]
    full = lambda *words: "no memory left" in s.q.cmd(*words).get("error", "")
    assert full("audience", "new", "screen=1920x1080", "Robin")
    assert full("output-add", "1920x1080") and full("audience", big, "size", "3840x2160")
    assert full("output", "HEADLESS-1", "mode", "3840x2160")
    # A smaller one there is room for; and in place of its own, for another.
    small = s.cmd("audience", "new", "screen=320x240", "Robin")["audience"]["id"]
    s.cmd("audience", small, "size", "330x250")
    s.cmd("audience", big, "size", "1900x1080")
    s.cmd("audience", big, "end")
    s.cmd("audience", small, "size", "1920x1080")
    s.cmd("move", 1, 500, 350)
    s.screenshot("full")
    assert s.windows()[a]
    s.alive()


# Start on the public desktop so the budget measures the viewer without a home shadow.
test_no_room_for_one_more_screen.settings = "person.1=Alex|all|#102030\nperson.2=Robin|all|#405060\n"
test_no_room_for_one_more_screen.env = {"QOO_PICTURE_MEMORY": "66"}


def steepest(picture, box):
    """The most that two points side by side in there differ by: in a picture that has
    been made larger, it takes several to get from one colour to the other."""
    x, y, w, h = [int(n) for n in box]
    grey = picture.convert("L")
    return max(abs(grey.getpixel((i, j)) - grey.getpixel((i + 1, j)))
               for j in range(y, y + h) for i in range(x, x + w - 1))


def test_titles_are_as_sharp_as_the_screen(s):
    """On a sharp screen of somebody's own, what qoo draws at a window and what follows
    a pointer has as many points as that screen. Everywhere else it is as it was."""
    s.cmd("move", 1, 700, 450)
    names = os.path.join(s.dir, "names")
    os.mkfifo(names)
    # (Whoever reads may open it again before whoever wrote has closed it, and find nothing.)
    a = s.spawn_window(1, f"foot -T Notes -w 460x260 sh -c 'while [ -p {names} ]; do read n < {names} && printf \"\\033]2;%s\\007\" \"$n\"; done'")["id"]

    def call(name):
        with open(names, "w") as f:
            f.write(name + "\n")
        wait_for(lambda: s.windows()[a]["title"] == name, "its title to change")
    kim = s.cmd("cursor-new", "Kim")["cursor"]["id"]
    w = s.windows()[a]
    s.cmd("move", 1, 1580, 880)
    s.cmd("move", kim, w["x"] + 60, w["y"] + 80)
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    alex.cmd("move", 200, 700)
    wait_for(lambda: in_picture(alex, "Notes")[2] > 350, "Notes up close", timeout=0.8)
    x, y, w, h = in_picture(alex, "Notes")
    zoom = w / s.windows()[a]["width"]
    assert w > 350 and 0.75 < zoom < 1, (x, y, w, h)
    px, py = x + 60 * zoom, y + 80 * zoom
    parts = {"title": (x + 8, y + 6, 90, 24 * zoom), "buttons": (x + w - 100 * zoom, y + 6, 90 * zoom, 22 * zoom),
             "name": (px + 18, py + 29, 26, 10), "pointer": (px - 1, py - 1, 14, 18), "own": (194, 690, 16, 24)}

    def sharp(dense):
        s.cmd("audience", alex.id, "size", f"390x750@{dense}")

        def resized():
            seen = alex.picture()
            if seen.size == (390 * dense, 750 * dense):
                return seen
        seen = wait_for(resized, f"a picture at {dense}x", timeout=0.8)
        assert seen.size == (390 * dense, 750 * dense)
        return seen, {n: steepest(seen, [v * dense for v in box]) for n, box in parts.items()}
    from PIL import Image, ImageChops

    def main():
        with Image.open(s.screenshot("titles")) as image:
            return image.convert("RGB").crop((0, 34, *image.size))  # (without the clock)
    before = main()
    plain, once = sharp(1)
    assert min(once.values()) > 60, once
    for dense in (3, 2):
        _, fine = sharp(dense)
        assert all(fine[n] > once[n] * 0.7 for n in parts), (dense, once, fine)
    s.cmd("audience", alex.id, "size", "390x750@3")
    # It follows what the title is, and is not there twice.
    call("WWWWWWWW")
    time.sleep(0.5)
    seen = alex.picture()
    box = [v * 3 for v in parts["title"]]
    assert steepest(seen, box) > once["title"] * 0.7
    call("Notes")
    again, _ = sharp(1)
    assert again.tobytes() == plain.tobytes()
    differs = ImageChops.difference(main(), before).getbbox()
    assert not differs, differs
    s.alive()


def test_as_sharp_as_there_is_memory_for(s):
    """Somebody whose screen is sharp comes in all the same when there is not the
    memory for a picture like that: it is as sharp as there is."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "2"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    now = lambda: [(x["width"], x["height"], x["dense"]) for x in s.cmd("audiences")["audiences"]]
    # (A letter where the name would be is the name: what is said of the size is not.)
    alex = Browser(port, "screen=own&name=SIZE&width=430&height=850&scale=3").viewer()
    assert now() == [(430, 850, 2)] and (alex.width, alex.height) == (860, 1700), now()
    assert s.cmd("audiences")["audiences"][0]["name"] == "SIZE"
    alex.s.send(1, b"size 390x700@3")
    wait_for(lambda: now() == [(390, 700, 3)], "one there is room for")
    # Somebody else comes, and there is less; and when they are gone, there is more.
    alex.s.send(1, b"size 400x700")
    wait_for(lambda: now() == [(400, 700, 1)], "a small one")
    kim = Own(s, "Kim", "1000x700")
    first = lambda: next((x["width"], x["dense"]) for x in s.cmd("audiences")["audiences"] if x["name"] == "SIZE")
    alex.s.send(1, b"size 401x700@3")
    wait_for(lambda: first() in ((401, 1), (401, 2)), "one that is less sharp")
    s.cmd("audience", kim.id, "end")
    time.sleep(0.2)
    alex.s.send(1, b"size 401x700@3")
    wait_for(lambda: first() == (401, 3), "a sharp one")
    alex.s.send(1, b"size 1440x800@2")
    wait_for(lambda: now() == [(1440, 800, 1)], "one that is only large")
    for size in ("715827883x240@3", "99999999999x240", "320x2147483647@3", "7681x240", "2561x240@3", "320x1441@3",
                 "4294967616x240", "320x240@", "320x240@2x", "x240", "320x240x2"):
        assert not s.q.cmd("audience", "new", f"screen={size}", "Much")["ok"], size
    refused = Browser(port, "screen=own&name=Robin&width=1440&height=800&scale=x")
    assert "How big" in refused.reason()
    alex.close()
    s.alive()


# Start on the public desktop so the budget measures the viewer without a home shadow.
test_as_sharp_as_there_is_memory_for.settings = "person.1=SIZE|all|#102030\nperson.2=Kim|all|#405060\n"
test_as_sharp_as_there_is_memory_for.env = {"QOO_PICTURE_MEMORY": "66"}


def test_pictures_that_were_thrown_away(s):
    """A screen gets another size, or ends: the pictures it had are gone, and
    nothing of qoo's goes on pointing at them. (That is seen where memory is
    watched. Here, that all of it still works, whatever is where they were.)"""
    s.cmd("move", 1, 400, 300)
    red_terminal(s, 1)
    for n in range(12):
        size = ("1200x760", "800x600", "1200x760", "900x500")[n % 4]
        alex = Own(s, "Alex", size)
        for other in ("640x480", size):
            s.cmd("audience", alex.id, "size", other)
            time.sleep(0.02)
        s.cmd("output", "HEADLESS-1", "mode", ("1600x900", "1280x720")[n % 2])
        assert near(alex.pixel(*alex.spot("foot", 80, 250)), RED), n
        s.cmd("audience", alex.id, "end")
    s.alive()


def test_a_screen_is_fitted_one_at_a_time(s):
    """Three look at one screen, and qoo takes its time: it is made another size
    one request after another, never two at once, and ends as big as the window of
    the first who is still there."""
    door = script("qoo-door")
    asked, busy, no = [], [], ["3840x2160@1", "800x600@3"]

    class Slow:
        async def cmd(self, *words):
            assert not busy, (asked, words)
            busy.append(words)
            await asyncio.sleep(0.02)
            asked.append(words[-1])
            busy.clear()
            if words[-1] == "666x666@1":
                raise ConnectionError("gone")
            return {"ok": words[-1] not in no}

    async def look():
        it = door.Door.__new__(door.Door)
        it.qoo = Slow()
        screen = door.Screen({"id": 1, "socket": "x", "width": 1000, "height": 700, "dense": 1})
        for n, size in (("a", (900, 640, 1)), ("b", (720, 520, 2)), ("c", (390, 750, 3))):
            screen.wishes[n] = size
            it.fit(screen)
        await asyncio.sleep(0.01)
        for n in ("a", "b"):  # (while the first is under way)
            del screen.wishes[n]
            it.fit(screen)
        await screen.fit
        assert asked == ["900x640@1", "390x750@3"] and screen.size == (390, 750, 3), asked
        screen.wishes["d"] = (500, 500, 1)  # (not the first: nothing to be done)
        await it.fit(screen)
        assert len(asked) == 2
        screen.wishes = {"d": (666, 666, 1)}  # one that goes wrong is not the last
        try:
            await it.fit(screen)
            assert False
        except ConnectionError:
            screen.wishes = {"d": (640, 480, 1)}
        await it.fit(screen)
        assert screen.size == (640, 480, 1)
        # One that is refused is not asked for again; but another that was wished
        # meanwhile is seen to: as sharp as it can be had.
        asked.clear()
        screen.wishes = {"e": (3840, 2160, 1), "f": (800, 600, 3)}
        await it.fit(screen)
        assert asked == ["3840x2160@1"] and screen.size == (640, 480, 1), asked
        it.fit(screen)
        await asyncio.sleep(0.01)
        del screen.wishes["e"]
        await it.fit(screen)
        assert asked == ["3840x2160@1"] * 2 + ["800x600@3", "800x600@2"] and screen.size == (800, 600, 2), asked
        # Said once more, it is tried once more; and what they have is not made anew.
        asked.clear()
        await it.fit(screen)
        assert asked == ["800x600@3"] and screen.size == (800, 600, 2), asked
        no.remove("800x600@3")
        await it.fit(screen)
        assert asked == ["800x600@3"] * 2 and screen.size == (800, 600, 3), asked
        await it.fit(screen)
        assert len(asked) == 2, asked
        # Whoever wished it is gone while it is refused: it is not made less sharp
        # for them first.
        no.append("700x500@3")
        asked.clear()
        screen.wishes = {"g": (700, 500, 3), "h": (640, 480, 1)}
        it.fit(screen)
        await asyncio.sleep(0.01)
        del screen.wishes["g"]
        await it.fit(screen)
        assert asked == ["700x500@3", "640x480@1"] and screen.size == (640, 480, 1), asked

    asyncio.run(look())
    s.alive()


def machine(host, number, login, name="", **node):
    return {"Node": {"Addresses": [host + ("/128" if ":" in host else "/32")], **node},
            "UserProfile": {"ID": number, "LoginName": login, "DisplayName": name}}


def test_only_what_is_new_is_sent(s, dense=1):
    """On a screen of somebody's own a letter that is typed is sent as that, and not
    as the whole window anew. And whatever happens there, what a viewer has put
    together from all of it is what there is to see."""
    from PIL import Image, ImageChops
    import random
    from run import OUT
    chance = random.Random(int(os.environ.get("QOO_TEST_SEED", 4)))
    alex = Own(s, "Alex", f"1000x700@{dense}")
    # What is behind an app that can be seen through all at once is there.
    s.cmd("move", 1, 500, 350)
    app = Told(s, 1)
    app.new("app")
    s.cmd("move", 1, 1500, 850)
    wait_for(lambda: near(alex.pixel(*alex.spot("app", 150, 120)), (0x33, 0x66, 0x99)), "it to be drawn")
    app.do("clear", "app")
    assert max(alex.pixel(*alex.spot("app", 150, 120))) > 30, alex.pixel(*alex.spot("app", 150, 120))
    os.kill(next(w["pid"] for w in s.windows().values()), signal.SIGTERM)
    wait_for(lambda: not s.windows(), "it to go")
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-R", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    s.cmd("move", 1, 700, 420)
    big = s.cmd("spawn", 1, text="foot -o cursor.blink=no -W 110x32 sh -c 'stty -echo; cat'") and \
        wait_for(lambda: next(iter(s.windows().values()), None), "the window")
    s.cmd("move", 1, 1500, 850)
    alex.cmd("move", 20, 690)
    s.cmd("focus", 1, big["id"])
    time.sleep(0.5)
    viewer = Vnc(Guest.port)
    viewer.follow()

    def same(what):
        # (Not counting the bar, whose clock goes on; it is sent in rows of 64.)
        area = viewer.follow(below=64 * dense) / dense ** 2
        for _ in range(2):  # (or has it gone on just now? What is wrong stays wrong.)
            got = Image.frombuffer("RGB", (1000 * dense, 700 * dense), bytes(viewer.seen), "raw", "BGRX", 0, 1)
            off = ImageChops.difference(got, alex.picture()).point(lambda v: 255 if v > 2 else 0).getbbox()
            if not off:
                break
            viewer.follow()
        if off:
            got.save(os.path.join(OUT, "sent.png"))
            alex.picture().save(os.path.join(OUT, "there.png"))
        assert not off, (what, off)
        return area

    same("at first")
    for zoom in (None, 0.5, 0.83, 1.25):
        if zoom:
            alex.cmd("view", "zoom", zoom)
            same(f"zoom {zoom}")
        window = next(w for w in alex.see()["windows"])
        room = min(window["width"], 1000) * min(window["height"], 700)
        s.cmd("type", 1, text="a line\n")
        area = same(f"a line at {zoom}")
        assert 0 < area < room / 5, (zoom, area, room)
    # Drawn several times between two pictures; as sharp again, though no bigger;
    # and so that it can be seen through.
    s.cmd("move", 1, 1250, 500)
    app = Told(s, 1)
    app.new("app")
    window = next(w for w in s.windows().values() if w["title"] == "app")
    for zoom in (1, 0.7):
        alex.cmd("view", "zoom", zoom)
        alex.cmd("view", "to", window["id"])
        app.do("sharp", "app")
        same("sharp")
        assert near(alex.pixel(*alex.spot("app", -40, 100)), (0x99, 0x66, 0x33))
        for n in (1, 3, 7, 8, 9, 12, 30):
            app.do("show", "app")
            app.do("dots", "app", 1, 1)
            same("one dot")
            app.do("dots", "app", 2, n)
            same(f"{n} dots more at {zoom}")
        app.do("clear", "app")
        same("seen through")
        assert not near(alex.pixel(*alex.spot("app", 150, 150)), (0x33, 0x66, 0x99))
    os.kill(window["pid"], signal.SIGTERM)
    wait_for(lambda: len(s.windows()) == 1, "it to go")
    # Others come over it, and go; it is moved, and drawn in all the while.
    s.cmd("move", 1, 900, 500)
    small = s.spawn_window(1, "foot -o cursor.blink=no -W 40x10 sh -c 'stty -echo; cat'")["id"]
    for step in range(24 // dense):
        what = chance.choice(("type", "type", "move", "size", "view", "scroll", "two"))
        window = chance.choice((big["id"], small))
        s.cmd("focus", 1, window)
        if what == "type":
            s.cmd("type", 1, text=chance.choice(("x", "word ", "a whole line\n", "\n\n")))
        elif what in ("move", "size"):
            w = s.windows()[window]
            at = (w["x"] + 70, w["y"] + 12) if what == "move" else (w["x"] + w["width"] - 1, w["y"] + w["height"] - 1)
            if 0 < at[0] < 1600 and 40 < at[1] < 900:
                s.cmd("drag", 1, *at, chance.randrange(300, 1300), chance.randrange(200, 700))
            s.cmd("move", 1, 1500, 850)
        elif what == "view":
            alex.cmd("view", "zoom", chance.choice((0.4, 0.77, 1, 1.5)))
        elif what == "scroll":
            s.cmd("type", 1, text="\n".join(str(n) for n in range(30)) + "\n")
        elif what == "two":
            for one in (big["id"], small):
                s.cmd("focus", 1, one)
                s.cmd("type", 1, text="both ")
        same(f"step {step}: {what} {window}")
    viewer.close()
    s.alive()


def test_a_sharp_screen_too_gets_only_what_is_new(s):
    """The same with two points of the picture to each of their screen, each way."""
    test_only_what_is_new_is_sent(s, 2)


def test_copies_of_what_comes_and_goes(s):
    """Screens of people's own, and an infinite desktop from further away, show copies
    of the windows. Whatever an app does with the parts of its window, a copy is
    what the window is; and at the edge as well, where it is cut between two points."""
    from PIL import Image, ImageChops
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    under = Told(s, 1)
    under.new("under")
    s.cmd("move", 1, 640, 430)
    over = Told(s, 1)
    over.new("over")
    over.do("spot", "over", 0, 0, 300, 200, "ffffff")
    ids = {w["title"]: i for i, w in s.windows().items()}
    alex = Own(s, "Alex", "1000x700")
    s.cmd("move", 1, 1500, 850)
    alex.cmd("move", 990, 690)
    look(s, 1, "zoom", 0.7)
    alex.cmd("view", "zoom", 0.7)

    def colour(title, x, y):
        """Of that place in the app, on both."""
        w = s.windows()[ids[title]]
        c, z = w["content"], w["scale"]
        w = next(w for w in alex.see()["windows"] if w["title"] == title)
        far = alex.see()["zoom"]
        inset = (w["width"] / far - c["width"] / z) / 2, w["height"] / far - c["height"] / z
        side = (inset[0], inset[1] - inset[0])
        return s.pixel("main", int(c["x"] + x * z), int(c["y"] + y * z)), \
            alex.pixel(int(w["x"] + (side[0] + x) * far), int(w["y"] + (side[1] + y) * far))

    def shows(title, x, y, rgb, what):
        rgb = tuple(bytes.fromhex(rgb))
        try:
            wait_for(lambda: all(near(p, rgb, 6) for p in colour(title, x, y)), what, timeout=2)
        except AssertionError:
            raise AssertionError((what, rgb, colour(title, x, y))) from None

    shows("under", 20, 20, "336699", "the one below")
    shows("over", 20, 20, "ffffff", "the one above")
    # A part comes, has another put in its place at once, and goes, while nothing
    # else in the window is drawn; and what is above stays above.
    under.do("part", "part", "under", 100, 60, 180, 120, "aa2222")
    for n in range(12):
        rgb = f"{40 + n * 16:02x}aa{200 - n * 16:02x}"
        shows("under", 110, 70, "aa2222" if not n else rgb_was, f"part {n}")
        shows("over", 20, 20, "ffffff", f"what is above it {n}")
        under.do("swap", "part", rgb)
        rgb_was = rgb
    time.sleep(1.2)  # (until nothing is going on any more)
    under.do("gone", "part")
    shows("under", 110, 70, "336699", "after it has gone")
    shows("over", 20, 20, "ffffff", "what is above it, then")
    # Cut off at the edge, at any scale: what is drawn in the last of what is seen.
    os.kill(s.windows()[ids["under"]]["pid"], signal.SIGTERM)
    wait_for(lambda: len(s.windows()) == 1, "it to go")
    # (Not in the bar, where the clock goes on.)
    below = lambda: alex.picture().crop((0, 40, 1000, 700))
    look_at = lambda: next(w for w in alex.see()["windows"] if w["title"] == "over")
    for zoom, side in ((1.3, "right"), (1.3, "left"), (0.57, "right")):
        alex.cmd("view", "reset")
        alex.cmd("view", "to", ids["over"])
        alex.cmd("view", "zoom", zoom)
        alex.cmd("view", "pan", look_at()["x"] + (-820 if side == "right" else 150), 0)
        for step in range(2):
            alex.cmd("view", "pan", -1, 0)
            x = look_at()["x"]
            edge = int((1000 - x if side == "right" else -x) / zoom - 3)  # (less the frame)
            over.do("plain", "over")
            for n in range(-1, 2):
                # (A few pictures with little in them: after one that is new all over,
                # what is painted next is so too.)
                for k in range(5):
                    over.do("spot", "over", 150, 90 + k, 4, 1, f"{(edge * 5 + n * 40) % 255:02x}0000", "frame")
                over.do("spot", "over", edge + n, 0, 1, 200, ("ffff00", "00ffff")[n % 2], "frame")
                got = below()
                alex.cmd("view", "pan", 0, 30)  # (and so this is)
                alex.cmd("view", "pan", 0, -30)
                off = ImageChops.difference(got, below()).point(lambda v: 255 if v > 2 else 0).getbbox()
                assert not off, (zoom, side, x, edge + n, off)
    # And on a screen with twice as many points, close by: where what is seen of it
    # ends late within a point of the app.
    s.cmd("output", "HEADLESS-1", "scale", 2)
    for zoom in (1.87, 1.94):
        look(s, 1, "reset")
        look(s, 1, "to", ids["over"])
        s.cmd("move", 1, 30, 430)
        look(s, 1, "zoom", zoom)
        look(s, 1, "pan", s.windows()[ids["over"]]["x"] - 690, 0)
        w = s.windows()[ids["over"]]
        c = w["content"]
        edge, row = int((800 - c["x"]) / w["scale"]), 2 * (c["y"] + c["height"] // 2)

        def end():
            with Image.open(s.screenshot("end")) as image:
                return [image.convert("RGB").getpixel((x, row)) for x in range(1590, 1600)]
        assert 0 < edge < 100, (zoom, w)
        over.do("plain", "over")
        for n in (-1, 0):
            for k in range(5):
                over.do("spot", "over", 6, 90 + k, 4, 1, f"{(edge * 5 + n * 40) % 255:02x}0000", "frame")
            over.do("spot", "over", edge + n, 0, 1, 200, ("ffff00", "00ffff")[n % 2], "frame")
            got = end()
            look(s, 1, "pan", 0, 30)
            look(s, 1, "pan", 0, -30)
            assert got == end(), (zoom, edge + n, got, end())
    s.alive()


def test_a_smaller_picture_by_the_door(s):
    """A browser can unpack each piece of a picture by itself, and can also
    send compressed messages of its own, in pieces or all at once."""
    import zlib
    _, local = the_door(s)
    offer = "permessage-deflate; client_max_window_bits"
    direct = Browser(local, "screen=main", Sec_WebSocket_Extensions=offer)
    assert "Sec-WebSocket-Extensions" not in direct.head
    direct.close()
    port = door_with_a_sign_in(s, {
        host: machine(host, 7, "owner@example.invalid", "Owner") for host in ("127.0.0.2", "127.0.0.3")})[0]

    class Packed(Browser):
        packed = 0

        def message(self):
            first = self.exactly(1)[0]
            self.left = bytes([first]) + self.left
            kind, data = super().message()
            if first & 64:
                assert kind == 2
                plain = zlib.decompressobj(-15).decompress(data + b"\x00\x00\xff\xff")
                assert len(plain) >= 1024 and 10 * len(data) <= 9 * len(plain)
                self.packed += 1
                data = plain
            return kind, data

    def pack(data):
        compressor = zlib.compressobj(wbits=-15)
        return (compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH))[:-4]

    door = script("qoo-door")
    # A whole message at the existing limit still fits.
    full = bytes(door.FRAME_MOST)
    assert door.unpack_message(bytearray(pack(full))) == full

    async def pieces():
        web = door.Web(None, None, deflate=True)
        sent, packer = [], door.pack_picture
        loop = threading.get_ident()

        def elsewhere(data):
            assert threading.get_ident() != loop and len(data) >= 1024
            return packer(data)

        door.pack_picture = elsewhere

        async def write(kind, data):
            sent.append(kind)

        web.write = write
        await web.send(web.TEXT, bytes(2048))
        await web.send(web.BINARY, bytes(1023))
        await web.send(web.BINARY, bytes(1024))
        await web.send(web.BINARY, os.urandom(1900) + bytes(100))
        assert sent == [1, 2, 0x42, 2], sent
        door.pack_picture = packer

    asyncio.run(pieces())

    # Only a known round trip below 2 ms counts as near.
    gate = script("qoo-gate")
    for rtt, near in ((0, False), (1900, True), (2000, False), (3000, False)):
        assert gate.near(types.SimpleNamespace(getsockopt=lambda *_: struct.pack("=68xI", rtt))) == near
    assert not gate.near(types.SimpleNamespace(getsockopt=lambda *_: b""))
    # A fast direct TCP line costs less without packing. Recheck after a second.
    readings = iter((1900, 3000))
    line = types.SimpleNamespace(getsockopt=lambda *_: struct.pack("=68xI", next(readings)))
    web = door.Web(None, types.SimpleNamespace(get_extra_info=lambda name: line), deflate=True, direct=True)
    assert not web.worth_packing() and not web.worth_packing()
    web.measure = 0
    assert web.worth_packing()

    one = Packed(port, "screen=main", "127.0.0.2", Sec_WebSocket_Extensions=offer)
    assert "permessage-deflate; server_no_context_takeover; client_no_context_takeover" in one.head, one.head
    viewer = one.viewer()
    viewer.frame()
    assert one.packed > 1
    for x in (200, 500):
        move = pack(struct.pack("!BBHH", 5, 0, x, 300))
        one.send(0x42, move[:2], last=False)
        one.send(9, b"here")
        one.send(0, move[2:])
        assert one.message() == (10, b"here")
        wait_for(lambda: s.cursors()[1]["x"] == x, "a compressed pointer move")
        expected = s.pixel(f"pointer-{x}", x + 3, 309)

        def arrived():
            pixel, pointers = viewer.frame()
            assert not any(w or h for w, h in pointers)
            return pixel(x + 3, 309) == expected and pixel(203, 309) != pixel(503, 309)

        wait_for(arrived, "the pointer in the picture")
    # The size limit still holds when there is very little on the wire.
    one.send(0x42, pack(full + b"x"))
    one.reason()
    assert one.code == 1009, one.code
    nearby = Browser(port, "screen=main", "127.0.0.3", Sec_WebSocket_Extensions=offer)
    assert "Sec-WebSocket-Extensions" not in nearby.head
    nearby.viewer()
    nearby.close()
    for extension, kind, data in (("", 0x42, pack(b"abc")), (offer, 0x42, b"\xff"),
                                  (offer, 0x42, pack(b"hello")[:-1]), (offer, 0x49, b"")):
        other = Browser(port, "screen=main", "127.0.0.2", Sec_WebSocket_Extensions=extension)
        other.viewer()
        other.send(kind, data)
        other.reason()
        assert other.code == 1002, other.code
    for extension in ("", "permessage-deflate; unknown", "permessage-deflate; server_max_window_bits=10"):
        other = Browser(port, "screen=main", "127.0.0.2", Sec_WebSocket_Extensions=extension)
        assert "Sec-WebSocket-Extensions" not in other.head
        other.viewer()
        other.close()
    s.alive()


def test_the_picture_for_a_main_screen_viewer(s):
    """The door gets the same partial-copy source on the main screen as on
    a screen of one's own. Ordinary clients still get the usual source."""
    own = s.cmd("audience", "new", "screen=800x600", "Alex")["audience"]

    def source(display, line=None):
        env = dict(s.env, WAYLAND_DISPLAY=display)
        if line:
            env["WAYLAND_SOCKET"] = str(line.fileno())
        text = subprocess.run(["wayland-info"], env=env, pass_fds=[line.fileno()] if line else [],
                              check=True, capture_output=True, text=True, timeout=10).stdout
        found = [row for row in text.splitlines() if "'ext_output_image_capture_source_manager_v1'" in row]
        assert len(found) == 1, found
        return found[0]

    display = s.env["WAYLAND_DISPLAY"]
    viewer = source(own["socket"])
    assert source(display) != viewer
    with script("qoo-door").Door.line(s.env, "qoo-viewer-" + os.urandom(12).hex()) as line:
        assert source(display, line) == viewer
    s.alive()


def test_who_does_not_wait_at_the_door(s):
    """Somebody comes, and goes before their screen is there: they take up no place, and
    no screen is left behind. Who waits is not kept waiting for ever."""
    door, port = the_door(s, "--stay", "30", "--most", "4", "--slow", "2")
    come = lambda name: Browser(port, f"screen=own&name={name}&width=600&height=400")
    alex = come("Alex").viewer()
    here = lambda: [x["name"] for x in s.cmd("audiences")["audiences"]]
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        for n in range(9):  # (more than there is room for, if they were to stay)
            one = come(f"Kim{n}")
            one.close() if n % 2 else one.send(8, b"\x03\xe8")
            time.sleep(0.05)
        sam = come("Sam")
        began = time.monotonic()
        assert "too long" in sam.reason() and 1 < time.monotonic() - began < 5, sam.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    robin = come("Robin").viewer()  # (whose turn is after all of theirs)
    wait_for(lambda: sorted(here()) == ["Alex", "Robin"], "nothing to be left of them", timeout=5)
    made = {x["name"]: x["id"] for x in s.cmd("audiences")["audiences"]}
    assert made["Robin"] - made["Alex"] < 4, made  # (nor was one made for each of them first)
    assert len(started_by(door)) == 2, started_by(door)
    # Who was at their screen finds it as it was, also after such a visit.
    alex.close()
    again = come("Alex")
    again.close()
    time.sleep(1)
    assert "Alex" in here()
    come("Alex").viewer()
    s.alive()


def test_the_door_when_qoo_does_not_answer(s):
    """qoo hangs, and what sends the picture ends: whoever looked is told so, and not that
    all is well; and they do not take up a place. Nor does who comes back to a screen that
    is to have another size, for longer than anybody waits."""
    door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2")
    come = lambda size="600x400": Browser(port, "screen=own&name=Alex&width=%s&height=%s" % tuple(size.split("x")))
    alex = come()
    alex.viewer()
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        began = time.monotonic()
        for one in started_by(door):
            os.kill(one, signal.SIGKILL)
        assert "stopped" in alex.reason() and alex.code == 1012, (alex.why, alex.code)
        assert time.monotonic() - began < 5
        for _ in range(3):  # (there is room for one)
            again = come()
            began = time.monotonic()
            assert "too long" in again.reason() and time.monotonic() - began < 4, again.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    come().viewer()
    s.alive()


def test_an_agent_asks_for_a_window(s):
    """Only the agent that asked, and only the access the person chose."""
    app = Told(s, 1)
    a, b = app.new("notes"), app.new("other")
    share, agent = lend(s, "Robin")
    _, second = lend(s, "Alex")
    cid = share["cursor"]
    assert refused(s.q.raw(f"ask-window {a}"))
    level(s, cid, "window", a, "nothing")
    missing = agent.cmd("ask-window", 999999)
    assert refused(missing) and agent.cmd("ask-window", a) == missing
    assert not any(n.get("buttons") for n in s.notifications())
    level(s, cid, "window", a, "box")
    assert not agent.cmd("ask-window", a, "see", "a" * 121)["ok"]
    assert "usage" in agent.raw(f"ask-window {a} Read it")["error"]
    told = agent.raw(f"ask-window {a} see Read <b>notes</b>” \u202e“now")
    assert told["state"] == "pending" and "notes" not in str(told)
    ticket = told["request"]
    note = next(n for n in s.notifications() if n.get("buttons"))
    assert note["summary"] == "Let an agent see a window?" and note["body"].split("\n") == [
        "“Robin” wants to see “notes”. It could not click or type there.",
        "That is for this window only, until it closes or the share ends.", "Leave this alone to refuse.",
        'It says: “Read <b>notes</b> "      " now”'], note
    for by in (agent, second):
        assert refused(by.cmd("ask-window", b), "busy")
        image = shot_image(by.cmd("shot", "screen", "HEADLESS-1"))
        assert image.getpixel(middle(note)) == (51, 56, 69)
    assert refused(second.cmd("window-answer", ticket), "stale_ref")
    answer(s, 1, note)
    assert agent.cmd("window-answer", ticket)["state"] == "allowed"
    assert refused(agent.cmd("window-answer", ticket), "stale_ref")
    assert refused(agent.cmd("focus", cid, a))
    assert any(w["title"] == "notes" for w in agent.cmd("windows")["windows"])
    ticket = agent.cmd("ask-window", a)["request"]
    agent.sock.sendall(f"window-answer {ticket}\n".encode())
    note = next(n for n in s.notifications() if n.get("buttons"))
    assert note["summary"] == "Let an agent use a window?" and "wants to click and type in “notes”." in note["body"], note
    assert "It says" not in note["body"], note
    answer(s, 1, note)
    assert json.loads(agent.file.readline())["state"] == "allowed"
    assert agent.cmd("focus", cid, a)["ok"] and refused(agent.cmd("minimize", a))
    assert refused(agent.cmd("focus", cid, b))
    assert not next(w for w in second.cmd("windows")["windows"] if w["id"] == a)["usable"]
    ticket = agent.cmd("ask-window", a, "all")["request"]
    answer(s, 1, next(n for n in s.notifications() if n.get("buttons")))
    assert agent.cmd("window-answer", ticket)["state"] == "allowed"
    child = app.new("dialog", "notes")
    assert next(w for w in agent.cmd("windows")["windows"] if w["id"] == child)["box"]
    assert refused(agent.cmd("focus", cid, child))
    assert agent.cmd("minimize", a)["ok"]
    s.cmd("unshare", share["id"])
    again, later = lend(s, "Robin")
    assert refused(later.cmd("focus", again["cursor"], a))
    s.alive()


def test_nothing_is_allowed_by_a_question_going_away(s):
    """A refused, expired, withdrawn or out-of-date request gives nothing."""
    app = Told(s, 1)
    a, b, c, d = [app.new(name) for name in ("one", "two", "three", "four")]
    share, agent = lend(s, "Alex")
    cid = share["cursor"]
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    ask = lambda w: agent.cmd("ask-window", w)["request"]
    result = lambda name: agent.cmd("window-answer", name)
    s.cmd("share", "ask", "Another")
    loan = questions()[0]
    assert refused(agent.cmd("ask-window", a), "busy") and questions() == [loan]
    answer(s, 1, loan, "refuse")
    name = ask(a)
    answer(s, 1, questions()[0], "refuse")
    assert result(name)["state"] == "refused"
    assert refused(agent.cmd("ask-window", a, "all"), "busy")
    assert refused(agent.cmd("focus", cid, a))
    name = ask(b)
    app.do("hide", "two")
    wait_for(lambda: b not in s.windows() and not questions(), "the question to go")
    app.do("show", "two")
    assert titled(s, "two")["id"] == b
    assert result(name)["state"] == "refused" and refused(agent.cmd("focus", cid, b))
    name = ask(c)
    s.cmd("share-pause", share["id"], "on")
    assert not questions() and refused(agent.cmd("ask-window", c), "paused")
    s.cmd("share-pause", share["id"], "off")
    assert refused(result(name), "stale_ref")
    # (Nobody has said no to that: it can ask again.)
    name = ask(c)
    answer(s, 1, questions()[0], "refuse")
    assert result(name)["state"] == "refused" and "refused" in agent.cmd("ask-window", c)["error"]
    name = ask(d)
    level(s, cid, "window", d, "nothing")
    answer(s, 1, questions()[0])
    assert refused(result(name), "stale_ref")
    assert all(w["id"] != d for w in agent.cmd("windows")["windows"])
    # Three times no is enough for a while, whatever else it would like. Not for another one.
    e = app.new("five")
    told = agent.cmd("ask-window", e)
    assert refused(told, "busy") and "do without" in told["error"] and not questions(), told
    _, second = lend(s, "Robin")
    assert second.cmd("ask-window", e)["state"] == "pending"
    s.alive()


def test_who_can_ask_for_a_window(s):
    a = Told(s, 1).new("only")
    def connection(share):
        agent = qooctl.Qoo(s.env["QOO_SOCKET"])
        assert agent.raw("as " + share["token"])["ok"]
        return agent
    # (A program that has a person's own cursor would be asking for that person.)
    two = s.new_cursor("Kim")
    s.cmd("person", person(s, two), "level", "see")
    borrowed = s.cmd("share", two, "borrowed")["share"]
    told = connection(borrowed).cmd("ask-window", a)
    assert refused(told) and "its own cursor" in told["error"], told
    s.cmd("unshare", borrowed["id"])
    share = s.cmd("share", "new-view", "looking")["share"]
    agent = connection(share)
    level(s, share["cursor"], "window", a, "box")
    assert refused(agent.cmd("ask-window", a, "use"))
    name = agent.cmd("ask-window", a, "see")["request"]
    note = next(n for n in s.notifications() if n.get("buttons"))
    s.cmd("share", "ask", "Another")
    assert note in s.notifications()
    answer(s, 1, note)
    assert agent.cmd("window-answer", name)["state"] == "allowed"
    assert refused(agent.cmd("focus", share["cursor"], a))
    answer(s, 1, next(n for n in s.notifications() if n.get("buttons")), "refuse")
    s.alive()


def test_a_window_question_among_others(s):
    """Somebody signs in while an agent asks for a window: each question has its own answer,
    and is there until it has one. It is asked where a person is, not where an agent last
    was; and nobody answers it who has no say in that."""
    a, b = "HEADLESS-1", s.cmd("output-add", "390x600")["name"]
    window = Told(s, 1).new("letter")
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    guest = s.new_cursor("Kim")
    s.cmd("person", person(s, guest), "admin", "off")
    s.cmd("move", guest, 300, 700)
    s.cmd("move", 1, 1700, 500)
    share, agent = lend(s, "Robin")
    cid = share["cursor"]
    agent.cmd("move", cid, 500, 500)
    name = agent.raw(f"ask-window {window} use {'Because of this and that. ' * 4}")["request"]
    [first] = questions()
    assert first["output"] == b and first["visible"], first
    s.cmd("person", "signed", "ts:21", "kit@example.com", "Kit")
    first, second = questions()
    assert "Robin" in first["body"] and "Kit" in second["summary"] + second["body"], (first, second)
    # (On a screen as small as this there is room for one: the other waits for its turn.)
    assert first["visible"] and first["y"] + first["height"] <= 600, first
    answer(s, guest, first)
    assert len(questions()) == 2 and refused(agent.cmd("focus", cid, window), "denied")
    answer(s, cid, first, conn=agent)
    assert len(questions()) == 2 and refused(agent.cmd("focus", cid, window), "denied")
    answer(s, 1, first)
    assert agent.cmd("window-answer", name)["state"] == "allowed" and agent.cmd("focus", cid, window)["ok"]
    entry = lambda: next(p for p in s.cmd("people")["people"] if p["name"] == "Kit")["entry"]
    assert entry() == "asked", entry()
    second = wait_for(lambda: next((q for q in questions() if q["visible"]), None), "its turn")
    answer(s, 1, second)
    assert entry() == "in" and not questions()
    # What it is kept from by its screen, it is not told of: nor can it ask for that.
    s.cmd("unshare", share["id"])
    share, agent = lend(s, "screen=" + b, "Robin")
    assert refused(agent.cmd("ask-window", window)) and agent.cmd("ask-window", window) == agent.cmd("ask-window", 999)
    assert not questions()
    s.alive()


def test_a_window_question_times_out(s):
    """With no answer it is a no."""
    a = Told(s, 1).new("stays")
    share, agent = lend(s, "Alex")
    name = agent.cmd("ask-window", a)["request"]
    assert agent.cmd("window-answer", name)["state"] == "refused"
    assert refused(agent.cmd("focus", share["cursor"], a))
    assert refused(agent.cmd("ask-window", a), "busy")
    s.alive()


test_a_window_question_times_out.env = {"QOO_QUESTION_MS": "300"}


def test_a_window_question_ends_with_the_loan_or_lock(s):
    a = Told(s, 1).new("stays")
    questions = lambda: [n for n in s.notifications() if n.get("buttons")]
    for how in ("unshare", "lock"):
        share, agent = lend(s, "Alex")
        name = agent.cmd("ask-window", a)["request"]
        assert questions()
        if how == "unshare":
            s.cmd("unshare", share["id"])
            assert refused(agent.cmd("window-answer", name), "ended")
        else:
            s.cmd("lock")
            assert refused(agent.cmd("ask-window", a), "locked")
            s.type(1, "pw\n")
            assert refused(agent.cmd("window-answer", name), "stale_ref")
        assert not questions()
    s.alive()


test_a_window_question_ends_with_the_loan_or_lock.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_answers_and_who_they_are_for(s):
    """Two programs ask for a cursor, one after the other. The first is told what was said to
    it, also if it comes for that late: until then the second waits. A yes that is taken by
    nobody leaves nobody's cursor."""
    question = lambda: next((n for n in s.notifications() if n.get("buttons")), None)
    shares, cursors = len(s.cmd("shares")["shares"]), len(s.cursors())
    one, two = qooctl.Qoo(s.env["QOO_SOCKET"]), qooctl.Qoo(s.env["QOO_SOCKET"])
    first = one.cmd("share", "ask", "One")["request"]["id"]
    answer(s, 1, wait_for(question, "the first question"))
    told = two.raw("share ask Two")
    assert not told["ok"] and "not taken it" in told["error"], told
    assert two.cmd("share", "asked")["request"]["id"] == first
    told = one.cmd("share", "asked")["request"]
    assert (told["id"], told["state"], told["share"]["label"]) == (first, "allowed", "One"), told
    # It has it: the next one can ask, and that one is still there.
    assert two.cmd("share", "ask", "Two")["request"]["state"] == "pending"
    answer(s, 1, wait_for(question, "the second question"))
    assert len(s.cmd("shares")["shares"]) == shares + 2
    # It asks again instead of taking it: what it was lent, and never knew of, is no more.
    assert two.cmd("share", "ask", "Two again")["request"]["state"] == "pending"
    assert [x["label"] for x in s.cmd("shares")["shares"]][shares:] == ["One"]
    answer(s, 1, wait_for(question, "the third question"))
    two.sock.close(), two.file.close()
    wait_for(lambda: len(s.cmd("shares")["shares"]) == shares + 1, "that to be undone")
    # One that takes it by its name has it as well. And one that is taken back is no answer.
    two = qooctl.Qoo(s.env["QOO_SOCKET"])
    two.cmd("share", "ask", "Two")
    answer(s, 1, wait_for(question, "the fourth question"))
    s.cmd("unshare", s.cmd("shares")["shares"][-1]["id"])
    assert one.cmd("share", "ask", "One more")["request"]["state"] == "pending"
    answer(s, 1, wait_for(question, "the fifth question"), "refuse")
    s.cmd("unshare", told["share"]["id"])
    assert (len(s.cmd("shares")["shares"]), len(s.cursors())) == (shares, cursors)
    s.alive()


def test_who_waits_at_the_door_is_not_forgotten(s):
    """There are as many as can be known. Somebody new takes the place of one who asked to
    come in and has gone; not of one the question about whom is still there."""
    for n in range(63):
        s.cmd("person", s.cmd("person", "new", text=f"Known {n}")["person"]["id"], "level", "see")
    sign = lambda n: s.q.raw(f"person signed ts:{n} new{n}@example.com New {n}")
    entries = lambda: {p["login"]: p["entry"] for p in s.cmd("people")["people"] if p["login"]}
    asked = lambda: next((n for n in s.notifications() if n["summary"].startswith("Let ")), None)
    assert sign(1)["ok"] and entries() == {"new1@example.com": "asked"} and wait_for(asked, "the question")
    told = sign(2)
    assert not told["ok"] and "Too many" in told["error"] and entries() == {"new1@example.com": "asked"}, told
    s.cmd("move", 1, asked()["x"] + 20, asked()["y"] + 12)
    time.sleep(0.7)
    s.cmd("click", 1, asked()["x"] + 20, asked()["y"] + 12, "right")  # (put away, and not answered)
    wait_for(lambda: not asked(), "the question to go")
    assert sign(2)["ok"] and entries() == {"new2@example.com": "asked"}
    s.alive()


def test_a_picture_that_does_not_come(s):
    """What is to send the picture is there, and sends nothing, or only what it says to
    everybody. Whoever waits is told so, and takes up no place; nor does what they came
    for stay behind. If it ends with something of theirs unread, that is its end, and not
    qoo's."""
    how, stub = os.path.join(s.dir, "how"), os.path.join(s.dir, "stub")
    with open(stub, "w") as f:
        f.write(f"""#!/usr/bin/env python3
import os, signal, socket, sys, time
signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
how = open({how!r}).read()
line = socket.socket(socket.AF_UNIX)
if how == "nowhere":
    time.sleep(60)
line.bind(sys.argv[sys.argv.index("-u") + 1])
line.listen()
viewer = line.accept()[0]
if how != "silent":
    viewer.sendall(b"RFB 003.008\\n")
if how == "rude":
    viewer.sendall(bytes(100))
    viewer.recv(1000)
    viewer.recv(1000, socket.MSG_PEEK)
    viewer.close()
time.sleep(60)
""")
    os.chmod(stub, 0o755)
    door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2", "--wayvnc", stub)
    folder = lambda: glob.glob(os.path.join(tempfile.gettempdir(), "qoo-door-*", "[0-9]*"))
    for query in ("screen=own&name=Alex&width=600&height=400", "screen=main"):
        for said in ("silent", "greets", "nowhere"):
            with open(how, "w") as f:
                f.write(said)
            began = time.monotonic()
            one = Browser(port, query)  # (there is room for one)
            assert "too long" in one.reason() and one.code == 1013, (said, one.why)
            assert 1 < time.monotonic() - began < 5, said
            left = lambda: (started_by(door), [x["id"] for x in s.cmd("audiences")["audiences"]], folder())
            wait_for(lambda: not any(left()) or time.monotonic() - began > 6, "all of it to be gone")
            assert not any(left()), (query, said, left())
        with open(how, "w") as f:
            f.write("rude")
        one = Browser(port, query)
        one.send(2, bytes(12))
        while not one.message()[1].endswith(bytes(100)):
            pass
        for _ in range(5):
            one.send(2, bytes(3000))
        assert "stopped" in one.reason() and one.code == 1012, (one.code, one.why)
        wait_for(lambda: not started_by(door), "it to be gone")
        for screen in s.cmd("audiences")["audiences"]:  # (somebody saw it, so it would stay a while)
            s.cmd("audience", screen["id"], "end")
    s.alive()


def test_who_has_gone_from_the_main_screen(s):
    """The door asks now and then whether somebody may still be at the main screen. When
    they go, so does the question; and what becomes of it is nobody's trouble."""
    module, asked, lost = script("qoo-door", "scripts"), [], []
    module.LOOK_AGAIN = 0.05

    class Slow(module.Qoo):
        def __init__(self):
            self.turn, self.now = asyncio.Lock(), asyncio.Event()

        async def ask(self, line):
            asked.append(line)
            try:
                await self.now.wait()
                raise ConnectionError("qoo has stopped")
            finally:
                self.turn.release()

    async def main(*, held):
        asyncio.get_running_loop().set_exception_handler(lambda loop, what: lost.append(what["message"]))
        door = object.__new__(module.Door)
        door.qoo, door.options = Slow(), types.SimpleNamespace(main="X", display="")
        door.at_once = lambda *words: asyncio.sleep(0, {})

        async def show(*_):
            await door.qoo.now.wait()
        door.show = show
        web = types.SimpleNamespace(closed=True, close=lambda *_: asyncio.sleep(0))
        if held:
            await door.qoo.turn.acquire()
        there = asyncio.ensure_future(door.main(web, None, {"id": 7, "owner": True}))
        await asyncio.sleep(0.2)
        if held:  # (they go while others have their turn)
            there.cancel()
            await asyncio.gather(there, return_exceptions=True)
            door.qoo.turn.release()
        else:     # (the picture and the answer end in the same moment)
            door.qoo.now.set()
            await asyncio.gather(there, return_exceptions=True)
        await asyncio.sleep(0.1)
        assert not door.qoo.turn.locked()
        gc.collect()
        await asyncio.sleep(0)
    asyncio.run(main(held=True))
    assert not asked and not lost, (asked, lost)
    asyncio.run(main(held=False))
    assert asked == ["people"] and not lost, (asked, lost)


def test_a_screen_that_does_not_get_its_size(s):
    """Somebody comes back from another device, and qoo answers all but how big it is to
    be. They are told that it takes too long, and the next one is let in."""
    path, real = os.path.join(s.dir, "between.sock"), s.env["QOO_SOCKET"]
    held, free = threading.Event(), threading.Event()
    listening = socket.socket(socket.AF_UNIX)
    listening.bind(path)
    listening.listen()

    def between(browser):
        qoo = socket.socket(socket.AF_UNIX)
        qoo.connect(real)  # (and not what the door is told while it starts)

        def back():
            with contextlib.suppress(OSError):
                while data := qoo.recv(65536):
                    browser.sendall(data)
        threading.Thread(target=back, daemon=True).start()
        with contextlib.suppress(OSError):
            for line in browser.makefile("rb"):
                if held.is_set() and re.match(rb"audience \d+ size ", line):
                    free.wait(20)
                qoo.sendall(line)
        qoo.close()

    def all_of_them():
        with contextlib.suppress(OSError):
            while True:
                threading.Thread(target=between, args=(listening.accept()[0],), daemon=True).start()
    threading.Thread(target=all_of_them, daemon=True).start()
    s.env["QOO_SOCKET"] = path
    try:
        door, port = the_door(s, "--stay", "30", "--most", "1", "--slow", "2")
    finally:
        s.env["QOO_SOCKET"] = real
    come = lambda size: Browser(port, "screen=own&name=Alex&width=%d&height=%d" % size)
    first = come((600, 400))
    first.viewer()
    first.close()
    wait_for(lambda: not started_by(door), "it to be put away")
    held.set()
    second = come((390, 750))
    began = time.monotonic()
    assert "too long" in second.reason() and 1 < time.monotonic() - began < 4, second.why
    assert not started_by(door)
    held.clear()
    free.set()
    third = come((700, 500))
    third.viewer()
    wait_for(lambda: [(x["width"], x["height"]) for x in s.cmd("audiences")["audiences"]] == [(700, 500)],
             "it to be as big as the last of them")
    listening.close()
    s.alive()


def test_a_viewer_that_hangs(s):
    """The program that sends somebody their screen does not go on. What they say to the
    door itself is heard, however much is waiting; and it does not outlive them."""
    door, port = the_door(s, "--stay", "1", "--stuck", "3")
    come = lambda name: Browser(port, f"screen=own&name={name}&width=600&height=400")
    alex = come("Alex")
    alex.viewer()
    [slow] = started_by(door)
    robin = come("Robin")
    robin.viewer()
    os.kill(slow, signal.SIGSTOP)
    for n in range(3000):
        alex.send(2, struct.pack(">BBHH", 5, 0, n % 600, n % 400) * 40)
    began = time.monotonic()
    alex.send(1, b"here 1")
    while (said := alex.message())[0] != 1:
        pass
    assert json.loads(said[1])["ok"] and time.monotonic() - began < 2, said
    alex.close()
    wait_for(lambda: slow not in started_by(door), "it to be gone", timeout=8)
    [good] = started_by(door)
    # More than a program takes that hangs, with something in it or not: that is the
    # end of it, and they can come in again.
    memory = lambda: int(re.search(r"VmRSS:\s+(\d+)", read(f"/proc/{door.pid}/status"))[1]) // 1024
    before = memory()
    for much in (60, 0.6):  # (MB; a socket takes a little of it)
        kim = come("Kim")
        kim.viewer()
        [slow] = set(started_by(door)) - {good}
        os.kill(slow, signal.SIGSTOP)
        frame = bytes([0x82, 0xFE]) + struct.pack(">H", 60000) + bytes(60004)
        kim.line.settimeout(0.5)
        sent = 0
        with contextlib.suppress(OSError):
            while sent < much * 1e6:
                sent += kim.line.send(frame)
        assert (sent < 60e6 or much < 60) and memory() - before < 40, (sent, before, memory())
        wait_for(lambda: slow not in started_by(door), "it to be gone", timeout=12)
        kim.close()
    # What waits is counted by what it takes, also with nothing in it; and is in order.
    async def many():
        said = script("qoo-door", "scripts").Said()
        assert all([said.put(2, b"%03d" % n, 10000) for n in range(300)])
        assert said.put(1, b"words", 10000) and said.put(2, b"more", 10000)
        assert len(said.all) == 3
        assert await said.get() == (2, b"".join(b"%03d" % n for n in range(300)))
        assert [await said.get(), await said.get()] == [(1, b"words"), (2, b"more")] and said.size == 0
        assert sum(said.put(1, b"", 10000) for n in range(1000)) == len(said.all) < 100, len(said.all)
        assert not said.put(2, bytes(20000), 10000) and said.size <= 10000
    asyncio.run(many())
    # Nor does it outlive the door.
    [slow] = started_by(door)
    where = next(a for a in read(f"/proc/{slow}/cmdline").split("\0") if a.endswith(".ctl"))
    os.kill(slow, signal.SIGSTOP)
    robin.close()
    time.sleep(0.5)  # (it is asked to go, and does not)
    door.terminate()
    assert door.wait(10) == 0
    assert not os.path.exists(f"/proc/{slow}") and not os.path.exists(os.path.dirname(where))
    s.alive()


def test_one_of_two_tabs_is_closed(s):
    """Somebody has their screen open twice. That one of them is closed takes nothing out
    of their hand in the other."""
    app = Told(s, 1)
    s.cmd("move", 1, 600, 400)
    app.new("one")
    foot = s.terminal(1, os.path.join(s.dir, "typed"))["id"]
    door, port = the_door(s)
    come = lambda: Browser(port, "screen=own&name=Alex&width=1000&height=700").viewer()
    first, second = come(), come()
    alex = next(c for c in s.cursors().values() if c["name"] == "Alex")["id"]
    s.cmd("desktop", alex, 1)
    mine = next(x["id"] for x in s.cmd("audiences")["audiences"])
    place = lambda title: next(w for w in s.cmd("audience", mine, "see")["windows"] if w["title"] == title)
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    for by_mouse in (False, True):
        first.pointer(x - 5, y - 5)
        app.listen()
        second.pointer(x, y, 1)
        wait_for(lambda: app.heard("button"), "it to hear the button")
        if by_mouse:  # (the last to move, and with nothing in its hand)
            first.pointer(x + 4, y + 3)
            time.sleep(0.2)
        first.close()
        wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
        time.sleep(0.2)
        assert not [line for line in app.heard("leave", "button")[1:]], app.heard("leave", "button")
        second.pointer(x + 30, y + 20, 1)
        second.pointer(x + 30, y + 20, 0)
        wait_for(lambda: len(app.heard("button")) == 2, "it to hear that it is let go of")
        assert not app.heard("leave"), app.said()[app.at:]
        first = come()
    # The one that goes was typed in last: they go on in the other.
    w = place(s.windows()[foot]["title"])
    second.click(round(w["x"] + 60), round(w["y"] + 60))
    wait_for(lambda: s.cursors()[alex]["focus"] == foot, "them to be in it")
    first.type("fro")
    time.sleep(0.3)
    first.close()
    wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
    second.type("m both\n")
    expect_file(os.path.join(s.dir, "typed"), "from both\n")
    # It is closed with Ctrl+W, and goes with both of those down: what they drag in the
    # other goes on, and so do they in that window. The app does not hear that they are
    # let go of (which presses a button, if it is the space bar).
    first = come()
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    app.listen()
    second.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "it to hear the button")
    for sym in (0xFFE3, ord("w")):
        first.s.sendall(struct.pack("!BBxxI", 4, 1, sym))
    time.sleep(0.3)
    first.close()
    wait_for(lambda: len(started_by(door)) == 1, "the first to be gone")
    time.sleep(0.2)
    assert len(app.heard("button")) == 1 and not app.heard("leave"), app.said()[app.at:]
    assert app.heard("key") == ["key one down"] * 2, app.heard("key")
    assert s.cursors()[alex]["focus"] == titled(s, "one")["id"], "they are not in it any more"
    second.pointer(x + 10, y + 10, 0)
    wait_for(lambda: len(app.heard("button")) == 2, "it to hear that it is let go of")
    # What the one that goes does hold comes to nothing, and is no click.
    first = come()
    s.cmd("focus", alex, titled(s, "one")["id"])
    w = place("one")
    x, y = round(w["x"] + w["width"] / 2), round(w["y"] + w["height"] / 2)
    app.listen()
    first.pointer(x, y, 1)
    wait_for(lambda: app.heard("button"), "it to hear the button")
    first.close()
    wait_for(lambda: len(started_by(door)) == 1 and app.heard("leave"), "it to be let go of")
    kinds = [line.split()[0] for line in app.heard("leave", "button")]
    assert kinds.index("leave") == 1, kinds
    s.alive()


def test_whose_size_it_is(s):
    """Somebody has their screen on two devices. The first that is looked at says how
    big it is, and the other makes the best of it. One that is put away has no say, and
    is behind the other when it comes back; one that only came by another way is not."""
    door, port = the_door(s, "--stay", "3")
    come = lambda size, more="": Browser(port, f"screen=own&name=Alex&{size}{more}")
    now = lambda: [(x["width"], x["height"], x["dense"]) for x in s.cmd("audiences")["audiences"]]

    def is_(size, what):
        wait_for(lambda: now() == [size], f"{what}: {now()}")
        time.sleep(0.2)
        assert now() == [size], (what, now())

    def key(one):
        one.send(1, b"here 1")
        while (said := one.message())[0] != 1:
            pass
        return json.loads(said[1])["key"]
    desk = come("width=1200&height=700")
    is_((1200, 700, 1), "the first")
    phone = come("width=390&height=750&scale=3")
    is_((1200, 700, 1), "the first still")
    phone.send(1, b"size 750x390@3")
    is_((1200, 700, 1), "nor is it another when that is turned")
    desk.send(1, b"away")
    is_((750, 390, 3), "the one that is left")
    desk.send(1, b"size 1100x650")
    is_((750, 390, 3), "and it stays so")
    phone.send(1, b"away")
    is_((1100, 650, 1), "the other again")
    desk.send(1, b"away")
    is_((1100, 650, 1), "nobody: as it was")
    phone.send(1, b"size 390x750@3")
    is_((390, 750, 3), "the first to be back")
    desk.send(1, b"size 1200x700")
    # Its line is dead, and nobody knows yet. It is the same page, and turned meanwhile.
    was = key(phone)
    assert was != key(desk) and re.fullmatch(r"[0-9a-f]{24}", was)
    again = come("width=750&height=390&scale=3", "&again=" + was)
    is_((750, 390, 3), "the same page")
    wait_for(lambda: len(started_by(door)) == 2, "the old line to be done with")
    with contextlib.suppress(OSError):  # (whatever it says now)
        phone.send(1, b"size 320x240")
        phone.send(1, b"away")
    is_((750, 390, 3), "and not of the old line")
    assert key(again) != was
    other = come("width=500&height=500", "&again=" + was)  # (that is nobody's any more)
    is_((750, 390, 3), "of the one that was first")
    other.close()
    wait_for(lambda: len(started_by(door)) == 2, "that one to be done with")
    # The program that sends the picture has ended: that is no reason to leave.
    os.kill(max(started_by(door)), signal.SIGKILL)
    assert "stopped" in again.reason() and again.code == 1012, (again.why, again.code)
    is_((1200, 700, 1), "of the one that is left")
    s.cmd("audience", s.cmd("audiences")["audiences"][0]["id"], "end")
    assert "closed at the main screen" in desk.reason() and desk.code == 1000
    s.alive()


def test_a_line_that_is_asked_about(s):
    """A page that was away (a phone in a pocket) asks whether there is anybody at
    the other end. It hears so at once, and whether this is the screen it had."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "2"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def come(name="Alex"):
        one = Browser(port, f"screen=own&name={name}&width=1000&height=700")
        one.viewer()  # (who has seen nothing of it yet has nothing to come back to)
        return one
    main = Browser(port, "screen=main")

    def answer(who):
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    def here(who, number=""):
        who.send(1, f"here {number}".strip().encode())
        told = answer(who)
        assert told.pop("id", "") == number, told
        assert keys.setdefault(told.pop("key", who), who) is who  # (theirs alone)
        return told
    keys = {}

    assert here(main) == here(main, "7a") == {"to": "here", "ok": True, "screen": "main"}
    alex, robin = come(), come("Robin")
    first = here(alex)
    assert first["ok"] and first["to"] == "here" and first["screen"] == "own" and first["visit"]
    assert first["homeHint"] is True
    assert here(alex) == here(alex, "x" * 32) == first
    assert here(robin)["visit"] != first["visit"]
    # The hint describes each new connection, even when the screen is already in use.
    other = next(c["id"] for c in s.cursors().values() if c["name"] == "Robin")
    s.cmd("desktop", other, 1)
    joined = come("Robin")
    assert not here(joined).get("homeHint")
    joined.line.close()
    second = come()  # (another device of theirs: the same screen)
    assert here(second) == first
    # Whatever else takes its time: an app that is slow over what was copied, and
    # a qoo that is busy.
    cursor = next(c["id"] for c in s.cursors().values() if c["name"] == "Alex")
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        alex.send(1, b"clip something")
        began = time.monotonic()
        assert here(alex) == first and here(main)["ok"] and time.monotonic() - began < 1
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    assert answer(alex) == {"to": "clip", "ok": True}
    assert s.cmd("clip", cursor)["text"] == "something"
    # Away and back in time, it is the same one; later, another.
    for one in (alex, second):
        one.line.close()
    time.sleep(0.5)
    alex = come()
    assert here(alex) == first
    alex.line.close()
    wait_for(lambda: not any(a["name"] == "Alex" for a in s.cmd("audiences")["audiences"]), "it to end")
    alex = come()
    assert here(alex)["visit"] not in (first["visit"], here(robin)["visit"])
    # Nothing else is taken for it.
    for text in (b"here ", b"here now then", b"HERE", b" here", b"here " + b"x" * 33, b"here \xff", b"here 1\n"):
        alex.send(1, text)
    assert here(alex, "last")["ok"]  # (which is the first that is answered)
    alex.send(2, b"here")
    s.alive()


def test_a_door_without_the_main_screen(s):
    """With --no-main there are only screens of their own there: the main one is not
    offered, and not given to who asks for it all the same."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--no-main"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    told = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=10).read())
    assert told["ok"] and told["main"] is False, told
    for asked in ("screen=main", "screen=main&name=Sam", "", "screen=Main"):
        one = Browser(port, asked)
        assert one.recv(65536) == b"" and "no such screen" in one.why, (asked, one.why)
    # (Nor are there accounts of an owner's, where nobody signs in.)
    assert "yours" not in told
    for asked in ("new=Work", "as=0123456789abcdef"):
        assert "Only whoever this machine belongs to" in Browser(port, "screen=own&name=Sam&width=1000&height=700&" + asked).reason()
    assert not started_by(door) and set(s.cursors()) == {1} and not any(p["known"] for p in s.cmd("people")["people"])
    sam = Browser(port, "screen=own&name=Sam&width=1000&height=700").viewer()
    assert (sam.width, sam.height) == (1000, 700)
    s.alive()


def test_words_by_the_door(s):
    """Somebody with a screen of their own types any letter there is, and copies and
    pastes between that and the machine their browser is on. It is their own
    clipboard, and nobody else's."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    come = lambda name: Browser(port, f"screen=own&name={name}&width=1000&height=700")

    def tell(who, text):
        who.send(1, text.encode())
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    alex, robin = come("Alex"), come("Robin")
    alex.viewer(), robin.viewer()
    cursors = {c["name"]: c["id"] for c in s.cursors().values()}
    # Where no window is, there is nothing to type in, and it is said so.
    told = tell(alex, "type hello")
    assert told["to"] == "type" and not told["ok"] and "window" in told["error"], told
    typed = os.path.join(s.dir, "typed.txt")
    s.cmd("move", cursors["Alex"], 500, 350)
    s.terminal(cursors["Alex"], typed)
    words = "é ß € ñ Å 中文 🙂 e\u0301 \\n |x|"
    assert tell(alex, "type " + words + "\n") == {"to": "type", "ok": True}
    expect_file(typed, words + "\n")
    assert tell(alex, "type abX\b" + "c\r\n")["ok"]
    expect_file(typed, words + "\nabc\n")
    # On the clipboard, and into the app; and out again.
    assert not tell(alex, "copy")["ok"]
    assert tell(alex, "clip von zuhause: ä\tb")["ok"] and tell(robin, "clip other")["ok"]
    assert tell(alex, "copy") == {"to": "copy", "ok": True, "text": "von zuhause: ä\tb"}
    assert tell(robin, "copy")["text"] == "other" and not s.q.cmd("clip", 1)["ok"]
    s.cmd("key", cursors["Alex"], "ctrl+shift+v")
    assert tell(alex, "type \n")["ok"]
    expect_file(typed, words + "\nabc\nvon zuhause: ä\tb\n")
    many = "ab ü\n" * 20000
    assert tell(alex, "clip " + many)["ok"] and tell(alex, "copy")["text"] == many
    assert "too much" in tell(alex, "type " + "x" * 2001)["error"]
    assert "too much" in tell(alex, "clip " + "x" * (256 * 1024 + 1))["error"]
    # No command of its own can be made of it, whatever is in there.
    for text in ("copy\nquit", "type\nquit", "quit", "\nquit"):  # (that is nothing it knows)
        alex.send(1, text.encode())
    for text in ("type x\nquit\n", "clip x\nquit", "clip x\0y\x1bz", "copy audience=1"):
        assert tell(alex, text)["ok"], text
    assert tell(alex, "copy")["text"] == "xyz"
    assert s.cmd("cursors")["ok"]
    # While they are paused, or the screen is locked, there is none of it.
    share = next(x["guest"]["share"] for x in s.cmd("audiences")["audiences"] if x["name"] == "Alex")
    s.cmd("share-pause", share, "on")
    assert not tell(alex, "type x")["ok"] and not tell(alex, "copy")["ok"] and not tell(alex, "clip x")["ok"]
    s.cmd("share-pause", share, "off")
    assert tell(alex, "copy")["ok"]
    # An app that is slow to hand over what was copied holds up nothing else of
    # theirs. And with their window goes what is still to be typed.
    app = Told(s, cursors["Alex"])
    app.new("app")
    app.do("slowly", "app")
    s.cmd("key", cursors["Alex"], "a")
    app.do("copy", "app", "half")
    app.listen()
    alex.send(1, b"copy")
    wait_for(lambda: app.heard("sending"), "it to be asked")
    s.cmd("focus", cursors["Alex"], next(w["id"] for w in s.windows().values() if w["app_id"] == "foot"))
    assert tell(alex, "type there\n") == {"to": "type", "ok": True}
    app.do("rest", "app", "-whole")
    assert json.loads(alex.message()[1]) == {"to": "copy", "ok": True, "text": "half-whole"}
    before = len(wait_for(lambda: read(typed).endswith("there\n") and read(typed), "what was typed"))
    for _ in range(8):
        alex.send(1, b"type " + (b"y" * 99 + b"\n") * 20)
    alex.send(8, b"\x03\xe8")  # (goodbye)
    time.sleep(1.5)
    assert len(read(typed)) - before < 8000, len(read(typed)) - before
    assert tell(robin, "copy")["text"] == "other"
    s.alive()


def test_door_at_restart(s):
    """Only an explicit restart names the previous session to a returning page."""
    env = dict(s.env, QOO_SCREEN_SESSION="second", QOO_RESTARTED_FROM="first")
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"),
                             "--listen", "127.0.0.1:0"], env=env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
    told = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/here", timeout=10).read())
    assert told["restartedFrom"] == "first" and told["session"] == "second"
    one = Browser(port, "screen=main")
    viewer = one.viewer()
    one.send(1, b"here")
    while True:
        kind, data = one.message()
        if kind == 1:
            assert json.loads(data)["session"] == "second"
            break


def test_words_at_the_main_screen(s):
    """At the main screen as well they type any letter there is, and copy and paste: each
    with the cursor that is theirs there, whatever others at that screen do."""
    door = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--listen",
                             "127.0.0.1:0", "--stay", "1"], env=s.env, text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(door)
    port = int(door.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def tell(who, text):
        who.send(1, text.encode())
        while True:
            kind, data = who.message()
            if kind == 1:
                return json.loads(data)

    one, two = Browser(port, "screen=main"), Browser(port, "screen=main")
    first, second = one.viewer(), two.viewer()
    cursors = lambda: {c["id"]: (round(c["x"]), round(c["y"])) for c in s.cursors().values()}
    # Whoever is there first has the cursor there is, and the next one another: also if
    # they have not moved anything yet. (Its server may still be at it when it says it is.)
    wait_for(lambda: "not yet" not in tell(one, "copy")["error"], "the first to be there")
    assert list(cursors()) == [1]
    told = tell(one, "type hello")
    assert told["to"] == "type" and not told["ok"] and "window" in told["error"], told
    wait_for(lambda: tell(two, "clip of the other")["ok"], "the other to be there")
    assert len(cursors()) == 2
    other = max(cursors())
    first.pointer(300, 300)
    second.pointer(900, 500)
    wait_for(lambda: cursors() == {1: (300, 300), other: (900, 500)}, "each to move their own")
    typed, theirs = os.path.join(s.dir, "typed.txt"), os.path.join(s.dir, "theirs.txt")
    s.terminal(1, typed)
    s.terminal(other, theirs)
    words = "é ß € 中文 🙂 \\n |x|"
    assert tell(one, "type " + words + "\n") == {"to": "type", "ok": True}
    assert tell(two, "type abX\bc\r\n")["ok"]
    expect_file(typed, words + "\n")
    expect_file(theirs, "abc\n")
    assert tell(one, "clip von zuhause: ä")["ok"]
    assert tell(one, "copy") == {"to": "copy", "ok": True, "text": "von zuhause: ä"}
    assert tell(two, "copy")["text"] == "of the other"
    s.cmd("key", 1, "ctrl+shift+v")
    assert tell(one, "type \n")["ok"]
    expect_file(typed, words + "\nvon zuhause: ä\n")
    # It is as big as it is, and none of it is a command of theirs.
    before = s.cmd("outputs")
    for text in ("size 640x480", "away", "quit", "\nquit"):
        one.send(1, text.encode())
    assert tell(one, "clip x\nquit")["ok"] and tell(one, "copy")["text"] == "x\nquit"
    assert s.cmd("outputs") == before
    # A name that nobody has, or only a part of one, is nobody's.
    for name in ("", "qoo-viewer-", "x"):
        assert not s.q.cmd("clip", "viewer=" + name)["ok"], name
    # The screen is unlocked by typing, and by nothing else.
    s.cmd("lock")
    assert not tell(one, "copy")["ok"] and not tell(one, "clip y")["ok"]
    assert tell(one, "type wrong\n")["ok"]
    assert tell(one, "type open sesame\n")["ok"]
    wait_for(lambda: tell(one, "copy")["ok"], "it to be unlocked")
    assert tell(one, "copy")["text"] == "x\nquit"
    # Who has gone has no cursor there.
    one.send(8, b"\x03\xe8")
    assert tell(two, "copy")["text"] == "of the other"
    s.alive()


test_words_at_the_main_screen.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_who_is_at_the_other_end(s):
    """scripts/qoo-gate knows whose machine an address is, as Tailscale has it;
    and that it is nobody's if that is not certain."""
    gate = script("qoo-gate")
    known = {host: machine(host, *who) for host, who in {
        "100.64.0.2": (7, "me@example.com", "Sam"), "fd7a:115c:a1e0::2": (7, "me@example.com", "Sam"),
        "100.64.0.3": (8, "me@example.com"), "100.64.0.1": (7, "me@example.com"), "192.0.2.1": (7, "me@example.com"),
        "100.64.0.7": (9, "tagged-devices"), "100.64.0.10": (0, "me@example.com"),
        "100.64.0.11": ("7", "me@example.com"), "100.64.0.12": (True, "me@example.com")}.items()}
    known["100.64.0.4"] = machine("100.64.0.4", 7, "me@example.com", Tags=["tag:server"])
    known["100.64.0.5"] = machine("100.64.0.6", 7, "me@example.com")
    known["100.64.0.8"] = {"Node": {"Addresses": ["100.64.0.8/32"]}}
    path = os.path.join(s.dir, "tailscaled")
    asked = tailscale(path, known)
    tell = lambda host: asyncio.run(gate.who_is(path, host, 5))
    me = {"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True}
    assert tell("100.64.0.2") == tell("::ffff:100.64.0.2") == tell("fd7a:115c:a1e0::2") == me
    # The same login, and yet somebody else.
    assert tell("100.64.0.3") == {"account": "ts:8", "login": "me@example.com", "name": "", "owner": False}
    # This machine, one with a tag, one that passes on what is another's, those that
    # are no person's, one that is not all told, and those from elsewhere.
    for host in ("100.64.0.1", "fd7a:115c:a1e0::1", "100.64.0.4", "100.64.0.5", "100.64.0.7", "100.64.0.8", "100.64.0.9",
                 "100.64.0.10", "100.64.0.11", "100.64.0.12", "192.0.2.1", "127.0.0.1", "172.17.0.1", "::1", "", "x"):
        told = tell(host)
        assert told["account"] is None and told["why"], (host, told)
    assert not any("192.0.2" in said or "127.0.0.1" in said for said in asked.said)
    assert asyncio.run(gate.who_is(os.path.join(s.dir, "none"), "100.64.0.2", 5))["account"] is None
    # An address has to be of an interface here, to be sure where it comes in.
    try:
        assert gate.brought_by("127.0.0.1") is None and not gate.brought_by("100.64.0.1")
    except OSError as error:
        assert "does not have the address" in str(error)
    # A way in that could not be opened anew is tried again, until it can be.
    tried = []

    async def again():
        way = gate.Way(gate.Gate(None), "127.0.0.1", 0)
        await way.open()
        gate.brought_by = lambda host: ("lo", 2)
        listen = gate.listen

        async def not_yet(*words):
            tried.append(words)
            if len(tried) < 3:
                raise OSError("taken")
            return await listen(*words)
        gate.listen = not_yet
        for _ in range(5):
            await way.look()
        assert len(tried) == 3 and not way.server.done(), tried
        held = way.line
        await way.close()
        assert held.fileno() == -1  # even before the accept task first runs

    asyncio.run(again())
    wrong = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-gate"), "--tailscaled", path,
                            "--listen", "100.64.0.1:0", "--door", path], capture_output=True, text=True, timeout=20)
    assert wrong.returncode and "does not have the address" in wrong.stderr, wrong
    s.alive()


def test_the_gate_closes(s):
    """Reopening the listener frees the old socket. Stopping the gate closes
    those waiting for a first byte or a TLS handshake, leaving unrelated work alone."""
    gate = script("qoo-gate")
    name, host = "qoo.example.invalid", "127.0.0.1"
    pair, _ = certificate(s, name, 1)
    path = os.path.join(s.dir, "tailscaled")
    tailscale(path, {}, pairs={name: pair})
    on = os.path.join(s.dir, "on")
    open(on, "w").close()
    chosen = types.SimpleNamespace(listen=[(host, 0)], certificate=name, tailscaled=path, watch=[on])
    opened, greeting = [], asyncio.Event()
    original = gate.Way.open

    async def opened_here(way):
        await original(way)
        opened.append(way.line)
        if len(opened) == 1:
            gate.brought_by = lambda host: ("lo", 2)

    async def end():
        before = asyncio.all_tasks()
        peek = gate.first_byte

        async def first_byte(line):
            byte = await peek(line)
            if byte == gate.HELLO:
                greeting.set()
            return byte

        gate.Way.open = opened_here
        gate.first_byte = first_byte
        server = asyncio.create_task(gate.run(chosen))
        while len(opened) < 2:
            await asyncio.sleep(0.01)
        assert opened[0].fileno() == -1
        at = opened[1].getsockname()
        with socket.create_connection(at, 2) as silent, socket.create_connection(at, 2) as hello:
            hello.sendall(b"\x16\x03")
            await greeting.wait()
            os.unlink(on)
            await server
            assert silent.recv(1) == hello.recv(1) == b""
        assert opened[-1].fileno() == -1
        assert asyncio.all_tasks() == before

    asyncio.run(asyncio.wait_for(end(), 8))
    s.alive()


def door_with_a_sign_in(s, known, *more, **as_tailscale):
    """What people come in by who are known to Tailscale. Returns its port, what asks it who
    is there, both programs, and the file it ends with."""
    door, alive = os.path.join(s.dir, "door"), os.path.join(s.dir, "on")
    open(alive, "w").close()
    tailscale(os.path.join(s.dir, "tailscaled"), known, **as_tailscale)
    inside = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "qoo-door"), "--gate", door,
                               "--stay", "1", "--name", "qoo.example.invalid",
                               *(["--macs-beside"] if "--macs" in more else [])], env=s.env, text=True,
                              stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(inside)
    assert inside.stdout.readline().strip() == f"qoo-door: {door}" and os.stat(door).st_mode & 0o077 == 0
    # (Here everybody comes from an address of this machine, so those have to do.)
    server = subprocess.Popen([sys.executable, "-B", "-c", """
import importlib.machinery, importlib.util, ipaddress, sys
loader = importlib.machinery.SourceFileLoader("gate", sys.argv.pop(1))
gate = importlib.util.module_from_spec(importlib.util.spec_from_loader("gate", loader))
loader.exec_module(gate)
gate.THEIRS.append(ipaddress.ip_network("127.0.0.0/8"))
gate.brought_by = lambda host: ("lo", len(open(sys.argv[-1]).read()))
# These connections are all local. Simulate one near device and one farther away.
gate.near = lambda line: line.getpeername()[0] == "127.0.0.3"
gate.FIRST, gate.RENEW, gate.AGAIN = 1, 0.5, 0.5
gate.main()""", os.path.join(ROOT, "scripts", "qoo-gate"), "--listen", "127.0.0.1:0", "--door", door,
                               "--tailscaled", os.path.join(s.dir, "tailscaled"), *more, "--while", alive],
                              text=True, stdout=subprocess.PIPE, stderr=s.log)
    s.helpers.append(server)
    port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))

    def here(come_from, before=b""):
        line = socket.create_connection(("127.0.0.1", port), timeout=10, source_address=(come_from, 0))
        line.sendall(before)
        line.sendall(f"GET /api/here HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nTailscale-User-Login: me@example.com\r\n"
                     "X-Forwarded-For: 127.0.0.2\r\nConnection: close\r\n\r\n".encode())
        said = b""
        while more := line.recv(65536):
            said += more
        return json.loads(said.partition(b"\r\n\r\n")[2])
    return port, here, inside, server, alive


def test_owner_at_the_main_screen(s):
    """The owner is an admin there by a browser, whatever was said of somebody else who had
    that place: for as long as they are there, and nothing of it is kept."""
    port, here, inside, server, alive = door_with_a_sign_in(s, {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam")})
    alex = Own(s, "Alex", home=True)
    at = lambda: {p["cursor"]: p for p in s.cmd("people")["people"] if p["here"] and p["cursor"]}

    def comes():
        """Somebody with a mouse of their own, and the cursor they are given."""
        before, wire = set(at()), Wire(os.path.join(s.runtime, "wayland-0"))
        wire.mouse()
        wire.move(400, 300)
        return wire, max(wait_for(lambda: set(at()) - before, "another mouse"))

    def saved():
        with open(os.path.join(s.dir, ".config", "qoo", "settings")) as file:
            return [line for line in file if line.startswith("seat.")]

    # (The first mouse is that of whoever is there already.)
    first = Wire(os.path.join(s.runtime, "wayland-0"))
    first.mouse()
    first.move(300, 300)
    wait_for(lambda: round(s.cursors()[1]["x"]) == 300, "the first mouse")
    wire, two = comes()
    s.cmd("person", at()[two]["id"], "admin", "off")
    before = saved()
    assert before == [f"seat.{two} = plain\n"], before
    wire.line.close()
    wait_for(lambda: two not in at(), "them to be gone")
    # Whoever comes next has that place as it was left.
    wire, again = comes()
    assert again == two and not at()[two]["admin"]
    wire.line.close()
    wait_for(lambda: two not in at(), "them to be gone")
    mine = Browser(port, "screen=main", come_from="127.0.0.2")
    view = mine.viewer()
    view.pointer(500, 400)
    wait_for(lambda: two in at(), "the owner at the main screen")
    assert at()[two]["admin"], at()
    assert [at()[one]["called"] for one in (1, two)] == ["Main screen", str(two)]  # (two, and not one name)
    # So the homes of others are theirs to go to, by the button for it.
    desk = Desk(s, two)
    at_desk_visit(s, desk, alex.who)
    # Nobody takes it from them; and it is not kept for whoever is there next.
    assert not s.q.cmd("person", at()[two]["id"], "admin", "off")["ok"]
    assert s.q.cmd("person", at()[two]["id"], "admin", "on")["ok"] and saved() == before
    mine.close()
    wait_for(lambda: two not in at(), "the owner to leave")
    wire, again = comes()
    assert again == two and not at()[two]["admin"] and saved() == before
    for name in ("", "qoo-viewer-", "x" * 35):
        assert not s.q.cmd("person", "viewer", name)["ok"], name


def test_signing_in_at_the_door(s):
    """With a sign-in, the page is told who somebody is by where they come from.
    What they say themselves counts for nothing."""
    port, here, inside, server, alive = door_with_a_sign_in(s, {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam"),
        "127.0.0.3": machine("127.0.0.3", 8, "alex@example.com", "Alex\n|x"),
        "127.0.0.8": machine("127.0.0.8", 8, "alex@example.com", "A phone"),
        "127.0.0.4": machine("127.0.0.4", 7, "me@example.com", Tags=["tag:server"])})
    me, alex = "127.0.0.2", "127.0.0.3"
    own = lambda come_from, **more: Browser(port, "screen=own&name=Sam&width=1000&height=700", come_from=come_from, **more)
    main = lambda come_from: Browser(port, "screen=main", come_from=come_from)
    questions = lambda: [n for n in s.notifications() if n["summary"].startswith("Let ")]
    # Nobody in particular: told nothing, and let in nowhere.
    for nobody in ("127.0.0.4", "127.0.0.5", "127.0.0.6"):
        told = here(nobody)
        assert re.fullmatch(r"/[0-9a-f]{16}/page\.js", told.pop("page"))
        assert told == {"ok": True, "signin": True, "main": False, "you": None, "people": []}
        for way in (own, main):
            assert "cannot be told who you are" in way(nobody).reason()
    # Somebody who writes such a line themselves: it is no first line any more.
    line = json.dumps({"account": "ts:7", "login": "me@example.com", "name": "Sam", "owner": True}).encode() + b"\n"
    try:
        assert "you" not in here(alex, line)
    except ValueError:
        pass  # (it was told that this is not understood)
    # The owner is in, and may have the main screen.
    told = here(me)
    assert (told["you"]["name"], told["you"]["state"], told["you"]["admin"], told["main"]) == ("Sam", "in", True, True), told
    assert told["you"]["owner"] is True and not told["you"].get("resume")
    assert [p["name"] for p in told["people"]] == ["Main screen"], told
    assert not any(p.get("login") for p in s.cmd("people")["people"])  # (looking at the page is not coming in)
    mine = own(me).viewer()
    assert (mine.width, mine.height) == (1000, 700)
    # Somebody new: told nothing but who they are. By coming to the door they ask.
    told = here(alex)
    assert told["you"] == {"login": "alex@example.com", "state": "new", "admin": False, "owner": False,
                           "name": "Alex|x", "color": None}
    assert told["people"] == [] and told["main"] is False and not questions()
    assert "not been let in yet" in own(alex).reason()
    note = wait_for(questions, "the question")[0]
    assert "Let Alexx in?" == note["summary"] and here(alex)["you"]["state"] == "asked", note
    ask = Browser(port, "screen=ask", come_from=alex, Sec_WebSocket_Extensions="permessage-deflate")
    assert "Sec-WebSocket-Extensions" not in ask.head and ask.reason() == ""
    assert "not been let in yet" in main(alex).reason() and len(questions()) == 1
    answer(s, 1, note)
    wait_for(lambda: here(alex)["you"]["state"] == "in", "them to be let in")
    reader = here(alex)["reader"]
    assert re.fullmatch("[0-9a-f]{32}", reader) and reader == here(alex)["reader"] != here(me)["reader"]
    their = own(alex).viewer()
    names = {p["name"]: p for p in s.cmd("people")["people"]}
    assert names["Alexx"]["login"] == "alex@example.com" and names["Alexx"]["audience"], names  # (and not Sam's)
    wait_for(lambda: {"Sam", "Alexx", "Main screen"} <= {p["name"] for p in here(alex)["people"]}, "them all to be told")
    assert "alex@" not in json.dumps(here(me)["people"]) and "ts:" not in json.dumps(here(me))
    # The main screen is only for the owner; not for another admin either.
    for admin in ("off", "on"):
        s.cmd("person", names["Alexx"]["id"], "admin", admin)
        there = main(alex)
        assert there.recv(65536) == b"" and "whoever this machine belongs to" in there.why  # (not a moment of it)
        told = here(alex)
        assert (told["main"], told["you"]["admin"], told["you"]["owner"]) == (False, admin == "on", False), told
    there = main(me)
    there.viewer()
    os.kill(s.proc.pid, signal.SIGSTOP)
    try:
        time.sleep(3.5)  # (whether it is theirs still is being asked)
        os.kill(max(started_by(inside)), signal.SIGKILL)
        began = time.monotonic()
        assert "stopped" in there.reason() and there.code == 1012 and time.monotonic() - began < 5, there.why
    finally:
        os.kill(s.proc.pid, signal.SIGCONT)
    s.cmd("person", names["Alexx"]["id"], "admin", "off")
    # For as long as it is theirs. (It is somebody else's from now on; and then theirs again.)
    there = main(me)
    there.viewer()
    kim = s.cmd("person", "signed", "owner", "ts:77", "kim@example.com", "Kim")["person"]
    assert "whoever this machine belongs to" in there.reason()
    main(me).viewer()
    s.cmd("person", kim["id"], "forget")
    assert [p["name"] for p in s.cmd("people")["people"] if p["owner"]] == ["Sam"]
    # Another device of theirs, whatever it says it is called: one person, one screen.
    phone = "127.0.0.8"
    assert here(phone)["you"]["name"] == "Alexx" and here(phone)["you"]["state"] == "in"
    before = s.cmd("audiences")["audiences"]
    second = own(phone).viewer()
    now = s.cmd("audiences")["audiences"]
    assert len([p for p in s.cmd("people")["people"] if p.get("login") == "alex@example.com"]) == 1
    assert [a["id"] for a in now] == [a["id"] for a in before] and len(now) == 2, now
    s.cmd("desktop", next(c["id"] for c in s.cursors().values() if c["name"] == "Alexx"), 2)
    # Shown out: at once, with all they have, and not in again. Nobody else is.
    s.cmd("person", names["Alexx"]["id"], "enter", "off")
    assert "closed" in their.s.reason() and "closed" in second.s.reason()
    assert "not let in here" in own(phone).reason()
    assert [a["id"] for a in s.cmd("audiences")["audiences"]] == [a["id"] for a in now if a["name"] == "Sam"]
    mine.frame()  # (which is still sent)
    assert "not let in here" in own(alex).reason() and here(alex)["people"] == [] and not questions()
    # Who is gone without a word is gone, and not only once they have been silent
    # for a minute.
    s.cmd("person", names["Alexx"]["id"], "enter", "on")
    their = own(alex)
    their.viewer()
    is_here = lambda: next(p for p in s.cmd("people")["people"] if p["name"] == "Alexx")["audience"]
    assert is_here() and here(alex)["you"]["resume"]
    their.line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    their.close()
    wait_for(lambda: not is_here(), "their screen to end", timeout=8)
    assert not here(alex)["you"].get("resume")
    # Tailscale is started anew, and its interface is another one: open again there.
    def listens():
        with open("/proc/net/tcp") as file:
            return [line.split()[9] for line in file if line.split()[1:4:2] == [f"0100007F:{port:04X}", "0A"]]
    was = listens()
    with open(alive, "a") as file:
        file.write("x")
    wait_for(lambda: len(was) == len(listens()) == 1 and listens() != was, "it to listen anew")
    assert here(me)["you"]["state"] == "in"
    # A good deal at once arrives whole; and it all ends with its file.
    page = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/page.js"), timeout=10).read()
    check_page_script(page)
    os.unlink(alive)
    assert server.wait(8) == 0
    s.alive()


def test_https_at_the_door(s):
    """With a certificate the same address is there by https too, and who somebody is
    is known as before. Without one there is only http. A newer one is taken on."""
    name = "qoo.example.invalid"
    me, alex = "127.0.0.2", "127.0.0.3"
    first, second = certificate(s, name, 1), certificate(s, name, 2)
    pairs = {}
    port, here, inside, server, alive = door_with_a_sign_in(
        s, {me: machine(me, 7, "me@example.com", "Sam"), alex: machine(alex, 8, "alex@example.com", "Alex")},
        "--certificate", name, pairs=pairs)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line.strip()) for line in server.stdout], daemon=True).start()

    def secure(come_from, trusts):
        context = ssl.create_default_context(cafile=trusts)
        return context.wrap_socket(socket.create_connection(("127.0.0.1", port), 10, (come_from, 0)), server_hostname=name)

    def asks(line, path):
        with line:
            line.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}:{port}\r\n"
                         f"Origin: https://{name}:{port}\r\nConnection: close\r\n\r\n".encode())
            said = b""
            while more := line.recv(65536):
                said += more
            return said.partition(b"\r\n\r\n")[2]

    # None yet: it says so once, and http is there. Who begins with TLS is not kept waiting.
    assert "no certificate for " + name in lines.get(timeout=10)
    assert here(me)["you"]["name"] == "Sam"
    try:
        with secure(me, first[1]):
            raise AssertionError("it speaks TLS without a certificate")
    except OSError:
        pass
    pairs[name] = first[0]
    assert lines.get(timeout=10) == f"qoo-gate: https://{name}:{port}/ is 127.0.0.1:{port}"
    # Who they are is where they come from, also this way; and http is as it was.
    for host, called in ((me, "Sam"), (alex, "Alex")):
        assert json.loads(asks(secure(host, first[1]), "/api/here"))["you"]["name"] == called == here(host)["you"]["name"]
    page = asks(secure(me, first[1]), "/page.js")
    check_page_script(page)
    # A screen of their own, with pictures going down and keys going up.
    line = secure(me, first[1])
    own = Browser(port, "screen=own&name=Sam&width=1000&height=700", line=line,
                  Host=f"{name}:{port}", Origin=f"https://{name}:{port}")
    viewer = own.viewer()
    assert (viewer.width, viewer.height) == (1000, 700)
    viewer.frame()
    # The next one is for those who come from then on.
    pairs[name] = second[0]
    assert "https://" in lines.get(timeout=10)
    asks(secure(me, second[1]), "/api/here")
    viewer.frame()
    # One that is of no use changes nothing.
    pairs[name] = b"nothing"
    assert "no newer certificate" in lines.get(timeout=10)
    asks(secure(me, second[1]), "/api/here")
    # Who says nothing, and who stops in the middle of it, is let go of; nobody waits for them.
    silent = [socket.create_connection(("127.0.0.1", port), 10) for _ in range(2)]
    silent[1].sendall(b"\x16\x03")
    began = time.monotonic()
    assert here(me)["you"]["name"] == "Sam" and time.monotonic() - began < 0.9
    for one in silent:
        with one:
            one.settimeout(6)
            assert one.recv(1) == b""
    for fd in os.listdir(f"/proc/{server.pid}/fd"):
        try:
            assert "certificate" not in os.readlink(f"/proc/{server.pid}/fd/{fd}")
        except FileNotFoundError:
            pass  # a connection has just closed
    own.close()
    os.unlink(alive)
    assert server.wait(8) == 0
    s.alive()


def test_named_tabs_and_devices(s):
    """Two devices share one account's screen, including its size, until one
    leaves. A second account's viewers come and go independently."""
    first, second = "127.0.0.2", "127.0.0.3"
    port, here, door, *_ = door_with_a_sign_in(s, {
        host: machine(host, 7, "owner@example.invalid", "Owner") for host in (first, second)})

    def come(which, host=first, width=800, height=520):
        return Browser(port, f"screen=own&width={width}&height={height}&{which}", come_from=host)

    def screens():
        return {a["name"]: (a["id"], a["cursor"], a["width"], a["height"])
                for a in s.cmd("audiences")["audiences"]}

    one, two = come("new=Desk"), come("new=Reading")
    one.viewer()
    two.viewer()
    ids = {p["name"]: "as=" + p["id"] for p in here(first)["yours"]}
    desk, reading = screens()["Desk"], screens()["Reading"]
    assert desk[0] != reading[0] and desk[1] != reading[1]
    phone = come(ids["Desk"], second, 390, 740)
    other = phone.viewer()
    assert (other.width, other.height) == desk[2:]
    for _ in range(3):
        # Abandon one during setup, close another just after it has a viewer.
        early = come(ids["Reading"], second)
        late = come(ids["Desk"])
        early.close()
        late.viewer().close()
    wait_for(lambda: len(started_by(door)) == 3, "only the three viewers left")
    assert screens() == {"Desk": desk, "Reading": reading}
    one.close()
    wait_for(lambda: screens().get("Desk") == (*desk[:2], 390, 740), "the phone to set the size")
    two.close()
    wait_for(lambda: list(screens()) == ["Desk"], "the other account to leave")
    assert set(s.cursors()) == {1, desk[1]}
    phone.close()
    wait_for(lambda: not screens() and not started_by(door) and list(s.cursors()) == [1], "all to leave")
    assert {p["name"]: "as=" + p["id"] for p in here(first)["yours"]} == ids
    assert "How big" in come("new=Draft", width="bad").reason()
    assert {p["name"] for p in here(first)["yours"]} == set(ids)
    s.alive()


def test_coming_in_as_somebody_else(s):
    """The owner has several accounts, each with a screen and rights of its own,
    and comes in as one of them. Nobody else does, or is told that they are there."""
    port, here, *_ = door_with_a_sign_in(s, {
        "127.0.0.2": machine("127.0.0.2", 7, "me@example.com", "Sam"),
        "127.0.0.3": machine("127.0.0.3", 8, "alex@example.com", "Alex")})
    me, alex, nobody = "127.0.0.2", "127.0.0.3", "127.0.0.9"
    come = lambda where, more: Browser(port, "screen=own&width=1000&height=700&" + more, come_from=where)
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    yours = lambda: {one["name"]: one for one in here(me)["yours"]}
    assert here(me)["yours"] == [] and "yours" not in here(alex) and "yours" not in here(nobody)
    # A new one by its name, as it is kept. It is nobody's sign-in, and no admin.
    work = come(me, "new=%20Work%20%20one").viewer()
    assert (work.width, work.height) == (1000, 700)
    told = people()["Work one"]
    assert told["named"] and told["audience"] and not told["admin"] and not told["owner"], told
    assert (told["login"], told["entry"], told["level"]) == (None, "in", "use"), told
    assert people()["Sam"]["audience"] is None and not people()["Sam"]["named"]
    one = wait_for(lambda: yours().get("Work one"), "it to be told")
    assert one == {"id": told["account"][4:], "name": "Work one", "color": told["color"], "here": True,
                   "desktop": "Home"}, one
    # As themselves beside it, and as another: each has a screen, and what is said of one is so for that.
    mine, films = come(me, "name=x").viewer(), come(me, "new=Films").viewer()
    # The page hears which one it is, for coming back when it was new. As themselves they are none.
    for viewer, which in ((work, (one["id"], told["color"])), (mine, (None, None))):
        viewer.s.send(1, b"here 1")
        while (said := viewer.s.message())[0] != 1:
            pass
        said = json.loads(said[1])
        assert (said.get("as"), said.get("color")) == which, said
    assert len({people()[n]["audience"] for n in ("Sam", "Work one", "Films")}) == 3
    out = screen_name(s)
    assert yours()["Films"]["desktop"] == "Home"
    for name in ("Work one", "Films"):
        s.cmd("desktop", people()[name]["cursor"], 1)
    s.cmd("person", people()["Work one"]["id"], "desktop", out, 2, "all")
    s.cmd("person", people()["Work one"]["id"], "level", "nothing")
    wait_for(lambda: yours()["Work one"]["desktop"] == "Desktop 2", "it to be where it may be")
    assert yours()["Films"]["desktop"] == "Desktop 1"
    # By its number it is that one again, with the screen it has; and so by the same name.
    screens = len(s.cmd("audiences")["audiences"])
    for again in ("as=" + one["id"], "new=Work%20one"):
        come(me, again).viewer()
        assert len(s.cmd("audiences")["audiences"]) == screens and people()["Work one"]["account"] == told["account"]
    # Nobody else comes in as one, whatever they say: not somebody who is let in, nor an admin.
    their = s.cmd("person", "signed", "ts:8", "alex@example.com", "Alex")["person"]["id"]
    s.cmd("person", their, "enter", "on")
    for admin in ("off", "on"):
        s.cmd("person", their, "admin", admin)
        for way in ("as=" + one["id"], "new=Mine", "new=", "as="):
            assert "Only whoever this machine belongs to" in come(alex, way).reason(), way
        told = here(alex)
        assert "yours" not in told and one["id"] not in json.dumps(told), told
    assert "cannot be told who you are" in come(nobody, "as=" + one["id"]).reason() and "Mine" not in people()
    # What cannot be, and why. (With no name at all they do not come in as themselves instead.)
    for way, why in (("new=", "Say what you are called"), ("new=" + 40 * "x", "too long"), ("new=a%7Cb", "cannot be used"),
                     ("new=Alex", "called that already"), ("new=Sam", "called that already"), ("new=a%0Ab", "no name"),
                     ("as=", "not there any more"), ("as=ts:7", "not there any more"), ("as=" + str(their), "not there any more")):
        assert why in come(me, way).reason(), way
    assert "no such screen" in Browser(port, "screen=ours&as=" + one["id"], come_from=me).reason()
    # It is closed like any other, and removed when nobody is in as it.
    assert not s.q.cmd("person", people()["Films"]["id"], "enter", "off")["ok"]
    s.cmd("audience", people()["Films"]["audience"], "end")
    assert "closed" in films.s.reason()
    films = yours()["Films"]
    assert films["here"] is False and films["desktop"] is None, films
    s.cmd("person", people()["Films"]["id"], "forget")
    assert "not there any more" in come(me, "as=" + films["id"]).reason() and "Films" not in yours()
    # The machine is somebody else's: whoever is in as one of these is not any more.
    s.cmd("person", "signed", "owner", "ts:77", "kim@example.com", "Kim")
    assert "closed" in work.s.reason() and people()["Work one"]["audience"] is None
    mine.frame()  # (that one is still them)
    s.alive()


def test_sign_in_while_locked(s):
    """A request that could not be shown stays pending until somebody answers."""
    s.cmd("lock")
    who = s.cmd("person", "signed", "ts:18", "alex@example.com", "Alex")["person"]
    assert who["entry"] == "asked", who
    s.type(1, "pw\n")
    wait_for(lambda: not s.cmd("locked")["locked"], "unlock")
    assert not s.notifications(), s.notifications()
    assert not s.q.cmd("audience", "new", f"person={who['id']}", "screen=800x600")["ok"]
    told = qooers(s)
    assert told[f"person-{who['id']}"]["value"] == "alex@example.com" and f"in-{who['id']}" in told, told
    s.cmd("sheet", 1, "close")
    s.cmd("person", who["id"], "enter", "on")
    screen = s.cmd("audience", "new", f"person={who['id']}", "screen=800x600")["audience"]
    assert screen["person"] == who["id"]


test_sign_in_while_locked.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_a_busy_view_while_locked(s):
    """A second viewer waits for a neutral picture on the same connection."""
    busy, lines, env = refusing_monitor(s.dir)
    env["QOO_LOCK_PASSWORD"] = "pw"
    with contextlib.closing(Session(s.name + "-busy", env=env)) as q:
        alex = Own(q, "Alex", "390x780")
        first = watched(q, alex)
        q.cmd("lock")
        first.follow()
        neutral = bytes(first.seen)
        q.type(alex.cursor, "p")
        first.follow()
        assert first.seen != neutral
        open(busy, "w").close()
        start = len(lines())
        release = threading.Timer(0.6, os.unlink, args=(busy,))
        release.start()
        try:
            second = watched(q, alex)
        finally:
            release.join()
        assert "refused" in lines()[start:]
        first.follow()
        assert first.seen == second.seen == neutral
        q.type(alex.cursor, "w\n")
        assert not q.cmd("locked")["locked"]


def test_lock_feedback_at_one_view(s):
    """Only a single viewer sees that they have typed or that their attempt failed."""
    alex, kim = Own(s, "Alex", "390x780"), Own(s, "Kim", "800x480")
    viewers = {who: watched(s, who) for who in (alex, kim)}
    s.cmd("lock")

    def pixels(who):
        viewer = viewers[who]
        viewer.follow(quiet=0.24)
        return bytes(viewer.seen)

    first, other = pixels(alex), pixels(kim)
    s.type(alex.cursor, "a")
    typed = pixels(alex)
    assert typed != first
    s.type(alex.cursor, "bc")
    assert pixels(alex) == typed and pixels(kim) == other
    alex.cmd("key", "Return")
    failed = pixels(alex)
    assert failed not in (first, typed) and pixels(kim) == other
    alex.cmd("key", "Escape")
    assert pixels(alex) == first

    # Mixed edits and a submission elsewhere cannot identify a single viewer.
    s.type(alex.cursor, "a")
    s.type(kim.cursor, "b")
    assert pixels(alex) == first and pixels(kim) == other
    kim.cmd("key", "Return")
    assert pixels(alex) == first and pixels(kim) == other
    s.type(alex.cursor, "x")
    s.cmd("key", 1, "Return")
    assert pixels(alex) == first and pixels(kim) == other

    # A second device joining the same picture does not inherit the first's hint.
    s.type(alex.cursor, "x")
    assert pixels(alex) == typed
    again = watched(s, alex)
    assert bytes(again.seen) == pixels(alex) == first
    alex.cmd("key", "Return")
    assert pixels(alex) == first
    s.type(kim.cursor, "x")
    assert pixels(kim) != other
    kim.cmd("key", "BackSpace")
    assert pixels(kim) == other
    s.type(kim.cursor, "pw\n")
    assert not s.cmd("locked")["locked"]


test_lock_feedback_at_one_view.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_type_unlocks_on_an_own_screen(s):
    """What somebody types by the page is the password while the screen is locked, as it is
    from their keyboard, wherever they are: also on a desktop that is closed to them. What
    was meant for a window before is not, and the other way round."""
    locked = lambda: s.cmd("locked")["locked"]
    alex, guest = Own(s, "Alex"), s.cmd("audience", "new", "input=on", "HEADLESS-1", 2, "Guest")["audience"]
    typed = os.path.join(s.dir, "typed.txt")
    s.terminal(alex.cursor, typed)
    say = lambda who, text: s.q.cmd("type", f"audience={who}", qooctl.escape(text))
    s.cmd("lock")
    no = s.q.cmd("clip", f"audience={alex.id}")
    assert "not while the screen is locked" in no["error"], no
    assert not say(guest["id"], "pw\n")["ok"] and locked()
    assert say(alex.id, "wrong\n")["ok"]
    time.sleep(0.3)
    assert locked()
    # What comes after the password is not for the window behind the lock.
    wait_for(lambda: say(alex.id, "pw\nand more") and not locked(), "unlock")
    assert "more" not in read(typed)
    s.cmd("person", alex.who, "level", "see")
    s.cmd("lock")
    assert say(alex.id, "pw\n")["ok"]
    wait_for(lambda: not locked(), "unlock by somebody who may only look")
    s.cmd("person", alex.who, "level", "all")
    # Paused, nothing of theirs is heard.
    s.cmd("share-pause", next(x["id"] for x in s.cmd("shares")["shares"] if x["cursor"] == alex.cursor), "on")
    s.cmd("lock")
    assert "nothing they do counts" in say(alex.id, "pw\n")["error"] and locked()
    s.type(1, "pw\n")
    wait_for(lambda: not locked(), "unlock at the monitor")


test_type_unlocks_on_an_own_screen.env = {"QOO_LOCK_PASSWORD": "pw"}


def test_somebody_who_signs_in(s):
    """Who has proved who they are is that person wherever they come from and
    whatever they are called. Somebody new is asked about first; nobody gets what
    is theirs by using their name; and shown out, they are out."""
    settings = lambda: s.cmd("settings")["settings"]
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]
    person_of = lambda who: next(p for p in s.cmd("people")["people"] if p["id"] == who)
    questions = lambda: [n for n in s.notifications() if n["summary"].startswith("Let ")]
    screen = lambda who: s.q.cmd("audience", "new", f"person={who}", "screen=1200x760")
    # The owner is an admin, at once.
    owner = signed("owner", "ts:7", "me@example.com", "Sam")
    assert (owner["name"], owner["admin"], owner["entry"], owner["login"]) == ("Sam", True, "in", "me@example.com")
    assert not questions() and screen(owner["id"])["ok"]
    # Somebody new: a question, and nothing for them until it is answered.
    alex = signed("ts:8", "alex@example.com", "Sam")  # (that name is taken)
    assert (alex["name"], alex["admin"], alex["entry"]) == ("Sam 2", False, "asked"), alex
    assert not screen(alex["id"])["ok"] and "alex@example.com" in questions()[0]["body"]
    put = questions()[0]["id"]
    assert [b["text"] for b in questions()[0]["buttons"]] == ["Keep out", "Let Sam 2 in"]
    assert signed("ts:8", "alex@example.com", "Another")["id"] == alex["id"]
    assert [n["id"] for n in questions()] == [put]  # (and it is not put again so soon)
    answer(s, 1, questions()[0])
    wait_for(lambda: person_of(alex["id"])["entry"] == "in", "them to be let in")
    told = screen(alex["id"])["audience"]
    assert told["person"] == alex["id"] and not questions()
    # What is kept: who they are, with what was said of them.
    s.cmd("person", alex["id"], "level", "see")
    assert "Sam 2|see|" in str(settings()) and "|account=ts:8|login=alex@example.com" in str(settings())
    assert any(v.endswith("|account=ts:7|login=me@example.com|admin|owner") for v in settings().values()), settings()
    # By that name, but without having proved it: nothing of theirs.
    for name in ("Sam", "Sam 2"):
        no = s.q.cmd("audience", "new", "screen=1200x760", name)
        assert not no["ok"] and "signs in" in no["error"], no
    for who in (0, 999, person(s, 1)):
        assert not screen(who)["ok"]
    no = s.q.cmd("audience", "new", "screen=1200x760", f"person={owner['id']}")  # (typed as a name)
    assert not no["ok"] and "cannot be used" in no["error"], no
    # The same login, by another provider: somebody else, and it is said so.
    twin = signed("ts:88", "alex@example.com", "Sam 2")
    assert (twin["name"], twin["entry"]) == ("Sam 2 2", "asked") and "NOT the one" in questions()[0]["body"], twin
    s.q.cmd("person", twin["id"], "admin", "on")
    assert not person_of(twin["id"])["admin"]  # (not before they are let in)
    # Somebody was here by that name, who only said so: it is not taken for the same.
    kim = s.cmd("person", "new", text="Kim")["person"]["id"]
    s.cmd("person", kim, "level", "see")
    for account, name, known in (("ts:90", "Kim", True), ("ts:91", "Kimberley", False)):
        new = signed(account, f"{name}@example.org".lower(), name)
        body = next(n["body"] for n in questions() if n["summary"] == f"Let {new['name']} in?")
        assert ("only said that this is their name" in body) == known, body
        assert body.endswith("Can use every window and open apps with your files."), body
        assert person_of(kim)["level"] == "see"
        s.cmd("person", new["id"], "enter", "off")
    # Put away with the other button, it is no answer. Nor is one by somebody who
    # is no admin.
    note = questions()[0]
    time.sleep(0.6)
    s.cmd("move", 1, note["x"] + 40, note["y"] + 20)
    s.cmd("button", 1, "right")
    assert not questions() and person_of(twin["id"])["entry"] == "asked"
    s.cmd("person", twin["id"], "enter", "off")
    jan, guest = signed("ts:89", "jan@example.com", "Jan"), s.new_cursor("Guest")
    s.cmd("person", person(s, guest), "admin", "off")
    answer(s, guest, questions()[0])
    assert person_of(jan["id"])["entry"] == "asked" and questions()
    s.cmd("cursor-remove", guest)
    s.cmd("person", jan["id"], "enter", "off")
    assert not questions()
    # However many ask, nobody else is forgotten for them, nor one of them for another while
    # the question is there; a question goes with whoever is.
    before = {p["id"]: p for p in s.cmd("people")["people"] if p["known"]}
    many = [s.q.raw(f"person signed ts:{n} n{n}@example.com A name that is as long as it can b 2") for n in range(100, 172)]
    assert [r["ok"] for r in many] == [n < 64 - len(before) for n in range(72)], many
    assert all("Too many" in r["error"] for r in many if not r["ok"]), many
    many = [r["person"] for r in many if r["ok"]]
    after = {p["id"]: p for p in s.cmd("people")["people"] if p["known"]}
    assert len({p["name"] for p in many}) > 20 and len(after) == 64 and before.items() <= after.items(), (many, after)
    came = {p["account"]: p["id"] for p in many}
    assert all(came[p["account"]] == n for n, p in after.items() if n not in before), (came, after)
    for p in after.values():
        if p["id"] not in before:
            assert s.cmd("person", p["id"], "forget")["ok"]
    assert not questions(), questions()
    # Two of one name that is cut short, wherever that falls (after a word, in
    # the middle of a letter): two people all the same, and the first stays who it was.
    for n, name in enumerate(("A" * 38 + " Bee", "A" * 37 + "  Bee", "é" * 19 + " x", "é" * 20, "ab " * 13 + "c", "A" * 35 + " 2 b")):
        one, two = (signed(f"ts:{300 + 2 * n + k}", f"c{n}{k}@example.com", name) for k in (0, 1))
        assert one["id"] != two["id"] and one["name"] != two["name"], (one, two)
        assert person_of(one["id"])["account"] == one["account"] and one["name"] == one["name"].strip(), one
        assert s.cmd("person", one["id"], "forget")["ok"] and s.cmd("person", two["id"], "forget")["ok"]
    # What they could do is said as it is; and another login of theirs at once.
    for level, rights in (("nothing", "Can see no windows."),
                          ("box", "Can see grey boxes where the windows are."),
                          ("see", "Can look at every window."),
                          ("nothing+open", "Can only open apps with your files."),
                          ("use", "Can click and type in every window and open apps with your files."),
                          ("use+move", "Can use every window and open apps with your files."),
                          ("all", "Can control every window and open apps with your files.")):
        s.cmd("set", "people.level", level)
        who = signed("ts:320", "lou@example.com", "Lou")
        body = questions()[0]["body"]
        assert body == "lou@example.com\n" + rights, body
        s.cmd("set", "people.level", "box")  # (for the next person)
        rows = qooers(s)
        line = rows[f"rights-{who['id']}"]
        assert line["value"] == rights and line["visible"], line
        assert line["y"] + line["height"] <= rows[f"in-{who['id']}"]["y"]
        s.cmd("sheet", 1, "close")
        assert signed("ts:320", "lou@new.example", "Lou")["login"] == "lou@new.example"
        assert len(questions()) == 1 and "lou@new.example" in questions()[0]["body"], questions()
        assert s.cmd("person", who["id"], "forget")["ok"] and not questions()
    # Among the qooers: the one who wants to come in, and what is done with others.
    kim = signed("ts:9", "kim@example.com", "Kim")
    assert qooers(s)[f"person-{kim['id']}"]["value"] == "kim@example.com"
    click_row(s, f"out-{kim['id']}")
    assert person_of(kim["id"])["entry"] == "out" and not questions()
    assert signed("ts:9", "kim@example.com", "Kim")["entry"] == "out" and not questions()  # (and is not asked about)
    qooers(s)
    assert "not let in" in sheet_row(s, f"person-{kim['id']}")["value"]
    # Shown out: their screen goes with it, and they are no admin any more.
    s.cmd("person", alex["id"], "admin", "on")
    s.cmd("sheet", 1, "person", alex["id"])
    assert sheet_row(s, "enter")["on"]
    click_row(s, "enter")
    who = person_of(alex["id"])
    assert (who["entry"], who["admin"], who["audience"]) == ("out", False, None), who
    assert not screen(alex["id"])["ok"]
    # Whose machine it is, is an admin for good; and so is who is at the main screen, which is
    # theirs. That is so whoever else is one, and whether they are here or not.
    s.cmd("person", alex["id"], "enter", "on")
    s.cmd("person", alex["id"], "admin", "on")
    for who, whats in ((owner["id"], ("enter", "admin")), (person(s, 1), ("admin",))):
        for what in whats:
            no = s.q.cmd("person", who, what, "off")
            assert not no["ok"] and "this machine is theirs" in no["error"], no
        assert (person_of(who)["entry"], person_of(who)["admin"]) == ("in", True), person_of(who)
    assert person_of(owner["id"])["owner"] and not person_of(alex["id"])["owner"]
    assert not s.q.cmd("person", owner["id"], "forget")["ok"]
    s.cmd("sheet", 1, "person", owner["id"])
    rows = [row["id"] for row in sheet(s)["rows"]]
    assert not {"enter", "admin", "level", "forget", "only"} & set(rows), rows
    s.cmd("key", 1, "Escape")
    # The bar of the main screen says that it is the admin's, and has all qooers behind that.
    s.cmd("click", 1, *panel_item(s, "admin"))
    assert sheet(s)["kind"] == "qooers" and sheet_row(s, f"person-{alex['id']}"), sheet(s)
    s.cmd("key", 1, "Escape")
    # (It becomes somebody else's: then only they are.)
    signed("owner", "ts:9", "kim@example.com", "Kim")
    assert [p["id"] for p in s.cmd("people")["people"] if p["owner"]] == [kim["id"]], s.cmd("people")["people"]
    s.cmd("person", owner["id"], "admin", "off")
    signed("owner", "ts:7", "me@example.com", "Sam")
    assert person_of(owner["id"])["admin"] and not person_of(kim["id"])["owner"]
    # With this, somebody new comes in at once.
    qooers(s, "new")
    assert chosen_of(s, "entry-") == {"ask"}
    click_row(s, "entry-in")
    assert s.cmd("people")["new"] == "in" and signed("ts:10", "jo@example.com", "Jo")["entry"] == "in"
    # What is no login is refused; and an agent has no say in any of it.
    for wrong in ("", "ts:1", "ts|1 a@b c", "ts:1 a|b c", "ts=1 a@b x", "ts:1 a=b x", "x" * 40 + " a@b y",
                  "ts:1 " + "x" * 64 + " y", "ts:1 é@example.com z"):
        assert not s.q.raw("person signed " + wrong)["ok"], wrong
    for wrong in ("x" * 64, "é@example.com"):
        assert "login cannot be used here" in s.q.cmd("person", "signed", "ts:1", wrong, "y")["error"]
    share, agent = lend(s, "windows=all", "claude")
    assert not agent.cmd("person", "signed", "owner", "ts:66", "eve@example.com", "Eve")["ok"]
    assert not agent.cmd("person", kim["id"], "enter", "on")["ok"]
    assert "example.com" not in json.dumps(agent.cmd("people")), "their logins are none of its business"
    s.alive()


def test_told_to_stop(s):
    """A machine that is turned off, or Ctrl+C where it was started: qoo ends as it does when
    somebody asks for it in the menu. A library's thread may have been there before qoo said
    that these signals are its own, and must not be given them: all of qoo dies of that."""
    for name, number in (("term", signal.SIGTERM), ("int", signal.SIGINT)):
        home = Reopening(types.SimpleNamespace(name=name, dir=tempfile.mkdtemp(prefix="told-", dir=s.dir)))
        q = Session(f"{s.name}-{name}", env=home.env)
        try:
            q.cmd("move", 1, 400, 300)
            home.launch(q, "scribble")
            assert len(os.listdir(f"/proc/{q.proc.pid}/task")) > 1, "no other thread: this says nothing"
            q.proc.send_signal(number)
            assert q.proc.wait(timeout=5) == 0
            assert "scribble" in read(home.state)
            assert not os.path.exists(q.env.get("QOO_SOCKET") or os.path.join(q.runtime, "qoo-wayland-0.sock"))
        finally:
            q.close()


def test_a_session_that_dies(s):
    """scripts/hw.sh, when qoo is killed: who says who comes in goes too, and does not keep
    the port from the next one. Those of another session are left alone."""
    top = os.path.join(s.dir, "top")
    run = os.path.join(s.dir, "there")
    for d in (top + "/scripts", top + "/dist/bin", run):
        os.makedirs(d)
    shutil.copy(os.path.join(ROOT, "scripts", "hw.sh"), top + "/scripts/hw.sh")
    told = os.path.join(s.dir, "docker.txt")
    for name, text in (("qoo", 'WAYLAND_DISPLAY=wayland-7 sh -c "$QOO_STARTUP"\nkill -9 $$\n'),
                       ("docker", f'echo "$@" >>{told}\n'),
                       ("dbus-update-activation-environment", "exit 0\n"), ("systemctl", "exit 1\n")):
        with open(f"{top}/dist/bin/{name}", "w") as f:
            f.write("#!/bin/sh\n" + text)
        os.chmod(f"{top}/dist/bin/{name}", 0o755)
    for display in ("wayland-7", "wayland-77"):
        os.makedirs(f"{run}/qoo-gate-{display}-5902")
        open(f"{run}/qoo-gate-{display}-5902/on", "w").close()
    env = {**os.environ, "XDG_RUNTIME_DIR": run, "PATH": f"{top}/dist/bin:{os.environ['PATH']}"}
    done = subprocess.run(["sh", top + "/scripts/hw.sh", "--headless"], env=env, capture_output=True, text=True, timeout=20)
    assert done.returncode == 137, done
    assert os.listdir(run) == ["qoo-gate-wayland-77-5902"], os.listdir(run)
    assert "network rm qoo-share-wayland-7-net" in read(told), read(told)


def test_demo_screen_addresses(s):
    """Check both ends of each demo screen with stand-ins for the build and viewers."""
    top = tempfile.mkdtemp(dir=s.dir)
    os.mkdir(top + "/scripts")
    for name in ("cat", "chmod", "dirname", "grep", "head", "id", "mkdir", "python3", "seq", "tail"):
        os.symlink(shutil.which(name), top + "/" + name)

    def tool(name, body):
        path = top + "/" + name
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, 0o755)

    tool("dev", 'test "$1" = build')
    tool("sleep", ":")
    tool("tailscale", """case "$1" in
ip) echo "$ADDRESS" ;;
status) echo '{"Self":{"HostName":"here"}}' ;;
esac""")
    tool("docker", """case "$1" in
rm) exit 0 ;;
run) printf '%s\\n' "$@" > "$FAKE/args" ;;
ps) echo qoo-demo ;;
*) exit 1 ;;
esac""")
    tool("dbus-run-session", 'echo "$QOO_VIRTUAL_SCREENS" > "$FAKE/screens"')
    for name in ("wayvnc", "websockify"):
        tool(name, f'echo "$*" >> "$FAKE/{name}"')
    shutil.copy(os.path.join(ROOT, "scripts", "demo.sh"), top + "/scripts")
    inner = read(os.path.join(ROOT, "scripts", "demo-session.sh"))
    inner = inner.replace("/tmp/home", top + "/home").replace("/tmp/run", top + "/run")
    inner = inner.replace("/src/tools:", "")
    for n, address in ((1, ""), (2, "100.64.0.5")):
        fake = tempfile.mkdtemp(dir=top)
        env = {"PATH": top, "FAKE": fake, "ADDRESS": address}
        subprocess.run(["/bin/sh", top + "/scripts/demo.sh", *([] if n == 1 else ["2"])],
                       env=env, check=True, timeout=10, capture_output=True)
        args = read(fake + "/args").splitlines()
        ports = [v for k, v in zip(args, args[1:]) if k == "-p"]
        assert sorted(ports) == sorted(f"{host}:{port}:{port}" for host in ("127.0.0.1", address) if host
                                       for i in range(n) for port in (5900 + i, 6080 + i)), args
        assert f"QOO_DEMO_SCREENS={n}" in args and args[-1] == "/src/scripts/demo-session.sh"
        env.update(v.split("=", 1) for k, v in zip(args, args[1:]) if k == "-e")
        subprocess.run(["/bin/sh", "-c", inner], env=env, check=True, timeout=10, capture_output=True)
        assert read(fake + "/screens").split() == [env["QOO_HEADLESS_SIZE"]] * (n - 1)

        def calls(name):
            return sorted(line.split() for line in read(fake + "/" + name).splitlines())
        wait_for(lambda: len(calls("wayvnc")) == len(calls("websockify")) == n, "all demo viewers")
        assert sorted((a[a.index("-o") + 1], a[-1]) for a in calls("wayvnc")) == [
            (f"HEADLESS-{i + 1}", str(5900 + i)) for i in range(n)]
        assert [a[-2:] for a in calls("websockify")] == [
            [str(6080 + i), f"127.0.0.1:{5900 + i}"] for i in range(n)]


def test_share_launchers(s):
    """Early arrivals, overlapping launches and stops at known steps."""
    for program in ("app-start", "gate-ends", "share-start"):
        subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tests", program + ".py")],
                       check=True, timeout=60)
    s.alive()


def test_sharing_by_https(s):
    """A certificate is requested only if chosen. At login, the address can be
    there before the name. A stop while waiting must leave no invitation."""
    name = "qoo.example.invalid"
    pairs = {name: certificate(s, name, 1)[0]}
    at = Serving(s, pairs)
    path = at.run + "/qoo-wayland-7.sock"
    open(path, "w").close()
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": path, "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    url = f"{name}:{at.port + 180}/"
    status = json.dumps({"Self": {"DNSName": name + "."}, "CurrentTailnet": {"MagicDNSEnabled": True}})
    at.says("status", status)

    def share(*options, **env):
        return at.do("qoo-share", "--port", str(at.port), "--door", "--tailnet", *options, "HEADLESS-1", **display, **env)

    def stop():
        assert at.do("qoo-share", "stop", **display)[0]
        wait_for(lambda: at.left() == ([], [], [], []), "the gate to end")

    try:
        # A blocked hard link must leave the active log and the invitation intact.
        kept = at.run + "/qoo-last-gate.log"
        os.mkdir(kept)
        good, said = share(QOO_SECURE="0")
        assert good and at.told("said").strip() == "http://" + url, said
        assert said.count("cannot keep the gate log") == 1
        os.rmdir(kept)
        assert not any("/cert/" in line for line in at.asked.said)
        stop()
        # No log at all. Neither opening the gate nor choosing HTTPS depends on it.
        os.makedirs(f"{at.run}/qoo-gate-wayland-7-{at.port}/log")
        good, said = share("--secure")
        assert good and at.told("said").strip() == "https://" + url, said
        assert said.count("continuing without the gate log") == 1
        stop()
        # Tailscale has its address, but a name only the second time it is asked.
        session = subprocess.check_output(["stat", "-c", "%i.%.9Y", path], text=True).strip()
        open(f"{at.run}/qoo-share-wayland-7-{session}.login", "w").close()
        with open(at.top + "/tools/tailscale", "w") as f:
            f.write('#!/bin/sh\nif [ "$1" = ip ]; then cat "$FAKE/address"; '
                    'elif [ -e "$FAKE/wait" ]; then rm "$FAKE/wait"; echo "{}"; else cat "$FAKE/status"; fi\n')
        at.says("wait")
        good, said = share(QOO_SECURE="1", QOO_LOGIN_SESSION=session)
        assert good and "https://" + url in said and at.told("said").strip() == "https://" + url, said
        stop()
        assert at.told("said").strip() == "none"
        pairs.clear()
        good, said = share("--secure")
        assert good and "no certificate" in said and at.told("said").strip() == "http://" + url, said
        stop()

        pending, resume = threading.Event(), threading.Event()
        answer = at.asked.answer

        def late(request):
            if "/cert/" in request:
                pending.set()
                resume.wait(10)
            return answer(request)

        at.asked.answer = late
        result = []
        sharing = threading.Thread(target=lambda: result.append(share("--secure")))
        sharing.start()
        try:
            assert pending.wait(5)
            wait_for(lambda: at.left()[0], "the viewer")
            stop()
        finally:
            resume.set()
            sharing.join(10)
        assert result and not result[0][0] and at.told("said").strip() == "none", result
    finally:
        stop()
    s.alive()


def test_browser_door_log(s):
    """The browser door runs alone, without the host's log helper. Keep the
    call stack when opening a screen fails, but nothing from the request."""
    program = """
import asyncio, runpy, sys
door = runpy.run_path(sys.argv[1])

async def interrupted(self, web, said, visitor, asked):
    raise RuntimeError("dummy-message " + asked["name"])

door["Door"].let_in = interrupted
asyncio.run(door["run"](door["options"](["--listen", "127.0.0.1:0"])))
"""
    path = os.path.join(ROOT, "scripts", "qoo-door")
    with tempfile.TemporaryFile("w+", dir=s.dir) as log:
        server = subprocess.Popen([sys.executable, "-B", "-c", program, path], env=s.env,
                                  stdout=subprocess.PIPE, stderr=log, text=True)
        s.helpers.append(server)
        port = int(server.stdout.readline().rsplit(":", 1)[1].strip("/\n"))
        with contextlib.closing(Browser(port, "screen=own&name=dummy-name", Cookie="dummy-cookie")) as page:
            assert page.reason() == "Something went wrong here." and page.code == 1011
        server.terminate()
        assert server.wait(5) == 0
        log.seek(0)
        text = log.read()
    assert re.search(r"qoo-door:\d+ come_in\n<string>:\d+ interrupted\nRuntimeError", text), text
    assert "dummy-" not in text


def test_share_logs(s):
    """A full log retains the start and recent output even at an abrupt exit.
    The helper can fill its pipe without waiting for the door to read it."""
    program = r"""
import asyncio, io, os, runpy, sys
import qoo_log

class Short(io.BytesIO):
    def write(self, data):
        return super().write(data[:7])

def trouble():
    raise ValueError("Cookie: dummy-cookie\n/mac/pair?dummy-code\x1b")

async def exercise():
    qoo_log.start()
    with open("/dev/full", "wb", buffering=0) as full:
        qoo_log.Log(full).write("no space\n")
    short = Short()
    log = qoo_log.Log(short)
    log.write("first\n")
    short.seek(qoo_log.MOST - 21)
    short.write(b"\n")
    log.write("\nunfinished")
    log.write("-across-the-cut")
    assert short.getvalue().startswith(b"first\n")
    assert short.getvalue().endswith(b"unfinished-across-the-cut")
    assert len(short.getvalue()) < qoo_log.MOST
    print("first line")
    for i in range(1200):
        print("é" * 1000, i)
    print("recent line")
    print("too long " + "界" * 5000, end="")
    print("lost part")
    errors = runpy.run_path("qoo-door")["menu_errors"]
    with errors() as fd:
        assert not os.get_blocking(fd)
        os.write(fd, b"qoo-mac: a name\033[31m\r\x00\n")
        try:
            while True:
                os.write(fd, b"x" * 4096)
        except BlockingIOError:
            pass
    print()
    try:
        trouble()
    except Exception as error:
        asyncio.get_running_loop().call_exception_handler(
            {"exception": error, "message": "dummy-token", "request": "dummy-invitation"})
    print("last line", file=sys.stderr)
    os._exit(42)

asyncio.run(exercise())
"""
    with tempfile.TemporaryFile("w+b", dir=s.dir) as log:
        done = subprocess.run([sys.executable, "-B", "-c", program], cwd=os.path.join(ROOT, "scripts"),
                              stdout=log, stderr=subprocess.STDOUT, timeout=10)
        assert done.returncode == 42
        assert log.tell() <= 1024 * 1024
        log.seek(0)
        text = log.read().decode()
    assert text.startswith("first line\n") and text.endswith("last line\n")
    assert text.count("is left out") == 1 and "recent line" in text
    assert re.search(r"<string>:\d+ exercise\n<string>:\d+ trouble\nValueError", text) and "dummy-" not in text
    assert "qoo-mac: a name" in text and "lost part" not in text
    assert all(len(line.encode()) <= 4096 and (not line or line.isprintable()) for line in text.split("\n"))


def test_mac_choice(s):
    """Only admins see the switch. The running share is separate from the next one."""
    url = "https://desk.example:6082/"

    def row(*options):
        s.cmd("address", url, *options)
        s.cmd("sheet", 1, "settings", "qooers")
        return sheet_row(s, "macs")

    assert row()["value"] == "Needs sign-in"
    # A share script from before the switch reports only the address and sign-in.
    assert not row("signin")["enabled"]
    for state in ("missing", "failed", "fixed-on", "fixed-off"):
        assert not row("signin", "macs-" + state)["enabled"]
    assert row("signin", "macs-on")["on"]
    click_row(s, "macs")
    changed = sheet_row(s, "macs")
    assert not changed["on"] and changed["value"] == "On now · Off next time", changed
    assert "macs = off\n" in read(s.env["QOO_SETTINGS"])
    assert row("signin", "macs-off")["value"] == "Off now"
    click_row(s, "macs")
    assert sheet_row(s, "macs")["value"] == "Off now · On next time"
    saved = read(s.env["QOO_SETTINGS"])
    assert "macs = on\n" in saved and saved.count("\nmacs = ") == 1

    alex = Own(s, "Alex", "390x844")
    no_admin(s, alex.cursor)
    alex.cmd("sheet", "settings", "qooers")
    assert not any(r["id"] == "macs" for r in sheet(s, alex.cursor)["rows"])
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("sheet", "settings", "qooers")
    box = sheet_row(s, "macs", alex.cursor)
    assert box["visible"] and box["on"]
    s.cmd("person", alex.who, "admin", "off")
    saved = read(s.env["QOO_SETTINGS"])
    alex.cmd("click", *middle(box))
    assert read(s.env["QOO_SETTINGS"]) == saved and "macs = on\n" in saved


test_mac_choice.settings = "# Nothing chosen yet\n"


def test_broken_mac_choice(s):
    """An unrelated save cannot restore the legacy default after a malformed choice."""
    s.cmd("set", "mod", "alt")
    assert "macs = off\n" in read(s.env["QOO_SETTINGS"])


test_broken_mac_choice.settings = "macs\n"


def test_sharing_with_macs(s):
    """Macs have a door of their own, outside of the container. It is there when it is asked
    for, or written down, and ends with the sharing. Without qoo-mac the rest goes on."""
    name = "qoo.example.invalid"
    at = Serving(s, {name: certificate(s, name, 1)[0]})
    path = s.env.get("QOO_SOCKET") or os.path.join(s.runtime, "qoo-wayland-0.sock")
    home = at.top + "/config"
    os.makedirs(home + "/qoo")
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": path, "XDG_CONFIG_HOME": home,
               "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    at.says("status", json.dumps({"Self": {"DNSName": name + "."}, "CurrentTailnet": {"MagicDNSEnabled": True}}))
    shutil.copy(os.path.join(ROOT, "collaboration", "door", "page", "mac.html"), at.top + "/collaboration/door/page")
    for one in ("mac.js", "mac.css"):
        open(f"{at.top}/collaboration/door/page/{one}", "w").close()

    def share(*options, **env):
        good, said = at.do("qoo-share", "--port", str(at.port), "--door", "--tailnet", *options, "HEADLESS-1", **display, **env)
        assert good, said
        return said, "--macs-beside" in at.told("run")

    def asks(path, headers=""):
        with socket.create_connection(("127.0.0.1", at.port + 180), 10) as line:
            line.sendall(f"GET {path} HTTP/1.1\r\nHost: {name}\r\n{headers}\r\n".encode())
            try:
                return line.makefile("rb").read()
            except ConnectionResetError:
                return b""  # (there is nobody behind it)

    def doors():
        found = []
        for pid in filter(str.isdigit, os.listdir("/proc")):
            with contextlib.suppress(OSError):  # (one that has just ended)
                if at.top + "/scripts/qoo-door" in read(f"/proc/{pid}/cmdline"):
                    found.append(pid)
        return found

    said, told = share("--macs")
    assert "there is no qoo-mac here" in said and not told and not doors(), said
    os.makedirs(at.top + "/dist-mac/bin")
    viewer = at.top + "/dist-mac/bin/qoo-mac"
    with open(viewer, "w") as f:
        f.write("#!/bin/sh\n")
    os.chmod(viewer, 0o755)
    said, told = share()
    assert "Your Macs" not in said and not told and not doors() and asks("/mac") == b"", said
    said, told = share("--macs")
    assert f"Your Macs:   https://{name}:{at.port + 180}/mac" in said and told and len(doors()) == 1, said
    logs = [at.run + "/qoo-last-" + part + ".log" for part in ("gate", "macs")]
    for log, active in zip(logs, ("log", "macs.log")):
        assert os.stat(log).st_mode & 0o777 == 0o600
        assert os.path.samefile(log, f"{at.run}/qoo-gate-wayland-7-{at.port}/{active}")
    # (Tailscale does not know who this is. What is not for Macs goes to the other
    # door, which is in the container, and that is only said to be there.)
    for one in ("/mac", "/mac.js", "/api/macs", "/mac/v1", "/mac/pair"):
        assert b" 403 " in asks(one).split(b"\r\n")[0], one
    for one in ("/", "/mac/other", "/macs", "/page.css"):
        assert asks(one) == b"", one
    headers = ("Cookie: dummy-cookie\r\nAuthorization: Bearer dummy-token\r\n"
               "X-Pair: dummy-code\r\nX-Invitation: dummy-invitation\r\n")
    assert b" 403 " in asks("/mac/pair", headers)
    assert not asks("/dummy-path", headers)
    assert all("dummy-" not in read(log) for log in logs)
    # Shared again, the door before it ends, and the new one has the list.
    with open(home + "/qoo/share", "w") as f:
        f.write("# always\nmacs\n")
    before = doors()
    with contextlib.ExitStack() as stack:
        old = [stack.enter_context(open(log)) for log in logs]
        said, told = share()
        for previous, log in zip(old, logs):
            assert not os.path.samefile(previous.fileno(), log)
    assert told and "https://" in said
    wait_for(lambda: len(doors()) == 1 and doors() != before, "the door before to end")
    said, told = share(QOO_MACS="0")
    assert not told and "http://" in said

    # The switch can close just the Mac door, without taking HTTPS or pairings with it.
    other = home + "/qoo/settings"
    paired = home + "/qoo/macs.json"
    with open(paired, "w") as f:
        f.write("{}\n")
    for line in ("macs = off", "macs", "macs = perhaps", "macs = off\nmacs = on"):
        with open(other, "w") as f:
            f.write(line + "\n")
        said, told = share()
        assert not told and "https://" in said and "Your Macs" not in said, said
        assert at.told("qooctl.log").splitlines()[-1].endswith(" signin macs-off")
    assert share(QOO_MACS="1")[1]
    assert share("--macs", QOO_MACS="0")[1]
    assert read(paired) == "{}\n"
    os.unlink(home + "/qoo/share")
    with open(other, "w") as f:
        f.write("macs = on\n")
    assert not share(QOO_MACS="0")[1]
    assert not share(QOO_SETTINGS=other + ".absent")[1]
    said, told = share()
    assert told and "https://" in said
    assert at.told("qooctl.log").splitlines()[-1].endswith(" signin macs-on")
    # It ends as well when the next one's file is there before it has looked again.
    on = f"{at.run}/qoo-gate-wayland-7-{at.port}/on"
    open(on + ".next", "w").close()
    os.replace(on + ".next", on)
    wait_for(lambda: not doors(), "the door to see that this is another file")
    share()
    assert at.do("qoo-share", "stop", **display)[0]
    wait_for(lambda: not doors() and at.left() == ([], [], [], []), "all of it to end")
    # Both helpers start but the container fails. Their private logs survive undo.
    at.says("no-run")
    good, said = at.do("qoo-share", "--port", str(at.port), "--door", "--tailnet", "--macs",
                       "HEADLESS-1", **display)
    assert not good and "could not start the viewer" in said, said
    wait_for(lambda: not doors() and at.left() == ([], [], [], []), "failed share to be cleared")
    assert "qoo-gate: http:" in read(logs[0]) and "qoo-door:" in read(logs[1])
    s.alive()


def test_serving_a_session(s):
    """./dev host and qoo-share: whatever is missing is said while what runs goes on
    running, sign-in is off only for one who says so, and what came to nothing
    leaves nothing behind."""
    at = Serving(s)
    pid = lambda: open(at.run + "/qoo-host.pid").read().strip()
    name, net, gate = f"qoo-share-wayland-7-{at.port}", "qoo-share-wayland-7-net", f"qoo-gate-wayland-7-{at.port}"
    there = ([name], [net], [gate], ["hw.sh", "qoo-gate"])
    nothing = ([], [], [], [])
    at.do("host.sh", "stop")
    # A stale PID now belongs to another process group. It must neither keep
    # the console from starting nor be told to stop.
    os.mkdir(at.fake + "/scripts")
    open(at.fake + "/scripts/hw.sh", "w").close()

    def console():
        return subprocess.run(["bash", os.path.join(ROOT, "scripts", "qoo-at-login")],
                              env={**at.env, "QOO_REPO": at.fake}, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=5).returncode

    with subprocess.Popen(["sleep", "60"], start_new_session=True) as other:
        try:
            with open(at.run + "/qoo-host.pid", "w") as f:
                print(other.pid, file=f)
            login = console()
            good, said = at.do("host.sh", "stop")
            assert good and "not running" in said and other.poll() is None, said
            assert login == 0 and not os.path.exists(at.run + "/qoo-host.pid")
        finally:
            other.terminate()
    # Nothing of what it takes: it is said, and nothing is begun.
    at.says("no-docker")
    good, said = at.do("host.sh")
    assert not good and "Docker does not answer" in said and "Nothing was started" in said and not at.told("hw.log"), said
    os.unlink(at.fake + "/no-docker")
    for word in ("offf", "nope", "signin"):
        good, said = at.do("host.sh", QOO_HOST_SIGNIN=word)
        assert not good and word in said and not at.told("hw.log"), said
    # However one says yes, people sign in; also when it is started from inside
    # another qoo, whose socket is none of its business.
    good, said = at.do("host.sh", QOO_HOST_SIGNIN="yes")
    assert good and "NO SIGN-IN" not in said and "You are an admin" in said and at.left() == there, (said, at.left())
    assert console() == 2  # A real host still takes precedence at login.
    ran = at.told("run")
    assert f"-p 127.0.0.1:{at.port}:5900" in ran and "127.0.0.2:" not in ran and f"--network {net}" in ran, ran
    assert f"QOO_SOCKET={at.run}/qoo-wayland-7.sock" in ran and "/another/one" not in ran + at.told("qooctl.log"), ran
    # qoo is told where others can come in: by a name, if they find it by that.
    assert f" address http://127.0.0.2:{at.port + 180}/ signin macs-missing\n" in at.told("qooctl.log"), at.told("qooctl.log")
    published = len(at.told("qooctl.log"))
    # What is missing for a new one leaves the one there is alone.
    first, index = pid(), at.top + "/collaboration/door/page/index.html"

    def dead():
        """(A socket that nobody listens at any more.)"""
        with socket.socket(socket.AF_UNIX) as one:
            one.bind(at.run + "/ts")

    def otherwise(status):
        """(One that answers, and is of no use.)"""
        return lambda: os.rename(at.run + "/ts", at.run + "/away") or tailscale(at.run + "/ts", {}, status=status)
    back = lambda: os.rename(at.run + "/away", at.run + "/ts")
    script = at.top + "/collaboration/door/page/page.js"
    for what, undo, word in (
            (otherwise({}), back, "Tailscale does not answer"), (otherwise({"Self": {}}), back, "Tailscale does not answer"),
            (otherwise({"BackendState": "NeedsLogin", "Self": {"UserID": 7, "TailscaleIPs": []}}), back,
             "Tailscale is not connected"),
            (lambda: os.unlink(script), lambda: open(script, "w").close(), "not all of it: there is no "),
            (lambda: at.says("address"), lambda: at.says("address", "127.0.0.2"), "Tailscale has no address"),
            (lambda: os.rename(at.run + "/ts", at.run + "/away"), lambda: os.rename(at.run + "/away", at.run + "/ts"),
             "Tailscale does not run"),
            (lambda: os.rename(at.run + "/ts", at.run + "/away") or dead(), lambda: os.rename(at.run + "/away", at.run + "/ts"),
             "nobody could be let in: qoo-gate: Tailscale does not answer"),
            (lambda: at.says("address", "192.0.2.77"), lambda: at.says("address", "127.0.0.2"),
             "does not have the address 192.0.2.77"),
            (lambda: at.says("no-image"), lambda: os.unlink(at.fake + "/no-image"), "there is no image qoo-dev"),
            (lambda: at.says("old-image"), lambda: os.unlink(at.fake + "/old-image"), "from before this version"),
            (lambda: os.unlink(index), lambda: open(index, "w").close(), "qoo-door is not here"),
            (lambda: at.says("no-docker"), lambda: os.unlink(at.fake + "/no-docker"), "Docker")):
        what()
        good, said = at.do("host.sh")
        assert not good and word in said and "goes on as it was" in said, said
        assert pid() == first and at.left() == there, at.left()
        undo()
    # Nor does it end for ports that somebody else has: others than its own, or its own
    # after its viewer has stopped.
    for n in (0, 180):
        with socket.create_server(("127.0.0.1", at.port + 1 + n)):
            good, said = at.do("host.sh", QOO_HOST_PORT=str(at.port + 1))
        assert not good and f"port {at.port + 1 + n} of 127.0.0.1 cannot be had" in said, said
        assert "goes on as it was" in said and pid() == first and at.left() == there, (said, at.left())
    # Nor for one that it does not have itself, and the next one is to have: a VNC port on
    # the tailnet, or an address that this machine has there now.
    for address, more in (("127.0.0.2", {"QOO_HOST_SIGNIN": "off"}), ("127.0.0.3", {})):
        at.says("address", address)
        with socket.create_server((address, at.port + (0 if more else 180))):
            good, said = at.do("host.sh", **more)
        assert not good and f" of {address} cannot be had" in said and "goes on as it was" in said, said
        assert pid() == first and at.left() == there, (said, at.left())
    at.says("address", "127.0.0.2")
    at.says("stopped")
    with socket.create_server(("127.0.0.1", at.port)):
        good, said = at.do("host.sh")
    assert not good and "cannot be had" in said and pid() == first and at.left() == there, (said, at.left())
    assert " address " not in at.told("qooctl.log")[published:]
    # What it still has itself is no other program's: the gate goes on without its viewer.
    os.unlink(f"{at.fake}/containers/{name}")
    good, said = at.do("host.sh")
    assert good and pid() != first and at.left() == there, (said, at.left())
    first = pid()
    os.unlink(at.fake + "/stopped")
    # Started again, it is another one, at the same ports.
    for magic, called in ((False, "127.0.0.2"), (True, "here.tail.example")):
        at.says("status", json.dumps({"Self": {"DNSName": "here.tail.example."}, "CurrentTailnet": {"MagicDNSEnabled": magic}}))
        first = pid()
        before = len(at.told("qooctl.log"))
        good, said = at.do("host.sh")
        assert good and pid() != first and at.left() == there, (said, at.left())
        updates = at.told("qooctl.log")[before:]
        urls = [line.split(" address ")[1] for line in updates.splitlines() if " address http" in line]
        assert urls == [f"http://{called}:{at.port + 180}/ signin macs-missing"], updates
        assert "--name here.tail.example --name here " in at.told("run")
    os.unlink(at.fake + "/status")
    # A screen at another port changes nothing about that; and once it has ended, nobody can come there.
    here = f"http://here.tail.example:{at.port + 180}/\n"
    assert at.told("said") == here
    assert at.do("host.sh", "stop")[0]
    assert at.told("said") == "none\n", at.told("qooctl.log")
    wait_for(lambda: at.left() == nothing, "all of it to end")
    # Without a sign-in, that is what it says.
    good, said = at.do("host.sh", QOO_HOST_SIGNIN="off")
    assert good and "NO SIGN-IN" in said and f"-p 127.0.0.2:{at.port}:5900" in at.told("run"), said
    at.do("host.sh", "stop")
    # A port that somebody has.
    for n in (0, 180):
        with socket.create_server(("127.0.0.1", at.port + n)):
            good, said = at.do("host.sh")
        assert not good and f"port {at.port + n} of 127.0.0.1 cannot be had" in said and at.left() == nothing, (said, at.left())
    # It takes too long: then it does not come after all, with nobody to stop it.
    at.says("slow", "2.5")
    good, said = at.do("host.sh", QOO_HOST_WAIT="1")
    assert not good and "failed to start" in said and at.left() == nothing, (said, at.left())
    time.sleep(2.6)
    assert at.left() == nothing and not os.path.exists(at.run + "/up"), at.left()
    at.says("slow", "0")
    # One that says it runs, and does not answer, is not there; and one that does not
    # when it is to end is ended.
    at.says("hangs")
    began = time.monotonic()
    good, said = at.do("host.sh", QOO_HOST_WAIT="6")
    assert not good and "failed to start on this machine:" in said and at.left() == nothing, (said, at.left())
    assert time.monotonic() - began < 25  # (by the clock, and not six times as long as it takes to ask)
    os.unlink(at.fake + "/hangs")
    assert at.do("host.sh")[0]
    at.says("hangs")
    good, said = at.do("host.sh", QOO_HOST_WAIT="1")
    assert not good and "(the one that ran before is stopped):" in said and at.left() == nothing, (said, at.left())
    os.unlink(at.fake + "/hangs")
    # The viewer does not start: qoo runs, how to go on is said, the rest is gone.
    at.says("no-run")
    good, said = at.do("host.sh")
    assert not good and "nobody can come to it" in said and at.left() == ([], [], [], ["hw.sh"]), (said, at.left())
    os.unlink(at.fake + "/no-run")
    at.says("no-gate")
    good, said = at.do("host.sh")
    assert not good and "nobody can be let in any more" in said and at.left() == ([], [], [], ["hw.sh"]), (said, at.left())
    os.unlink(at.fake + "/no-gate")
    # A screen that is made to be shared, and shared again as it is, and otherwise.
    display = {"WAYLAND_DISPLAY": "wayland-7", "QOO_SOCKET": "", "PATH": f"{at.top}/dist/bin:{at.env['PATH']}"}
    share = lambda *words: at.do("qoo-share", "--port", str(at.port), *words, **display)
    removed = lambda: at.told("qooctl.log").count("output-remove HEADLESS-9")
    before = removed()
    good, said = share("--door", "--tailnet")
    assert good and "added virtual screen HEADLESS-9" in said and at.left() == there, (said, at.left())
    good, said = share("--door", "--tailnet", "HEADLESS-9")
    assert good and removed() == before and at.left() == there, (said, at.left())
    good, said = share("--door", "--tailnet", "HEADLESS-1")
    assert good and removed() == before + 1 and at.left() == there, (said, at.left())
    assert at.told("said").endswith(f":{at.port + 180}/\n")
    good, said = share("HEADLESS-1")
    assert at.told("said") == "none\n"
    assert good and removed() == before + 1 and at.left() == ([name], [net], [], ["hw.sh"]), (said, at.left())
    assert at.do("qoo-share", "stop", **display)[0] and at.left() == ([], [], [], ["hw.sh"]), at.left()
    # Its viewer has ended by itself: the screen that was made for it still goes, with the
    # last of it or for the next one. But not one of that name of a later qoo.
    ended = lambda: os.unlink(f"{at.fake}/containers/{name}")
    notes = lambda: [n for n in os.listdir(at.run) if n.endswith(".screen")]
    assert share()[0] and notes() == [name + ".screen"] and removed() == before + 1
    ended()
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 2 and not notes()
    assert share()[0]
    ended()
    assert share("HEADLESS-1")[0] and removed() == before + 3 and not notes()
    assert share()[0]
    at.says("no-run")
    good, said = share("HEADLESS-9")  # (it was there before this one, and stays)
    assert not good and removed() == before + 3 and notes() == [name + ".screen"], said
    good, said = share()
    assert not good and removed() == before + 5 and not notes(), said  # (that one, and the new one)
    os.unlink(at.fake + "/no-run")
    assert share()[0]
    # Also if it comes to nothing before there is a viewer; and if qoo does not say
    # whether it is gone.
    with socket.socket() as other:
        other.bind(("127.0.0.1", at.port))
        good, said = share("HEADLESS-9")
        assert not good and "cannot be had" in said and notes() == [name + ".screen"], said
    assert removed() == before + 5
    at.says("not-now")
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 6 and notes()
    os.unlink(at.fake + "/not-now")
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 7 and not notes()
    before += 2
    # It is not to be taken away just now: it is known until it is, whatever comes to nothing.
    screens, noted = lambda: sorted(os.listdir(at.fake + "/screens")), lambda: sorted(
        line.split()[0] for n in notes() for line in open(f"{at.run}/{n}"))
    assert share()[0] and screens() == noted() == ["HEADLESS-9"]
    at.says("stays")
    assert share()[0] and screens() == noted() == ["HEADLESS-8", "HEADLESS-9"]
    at.says("no-run")
    assert not share()[0] and screens() == noted() == ["HEADLESS-7", "HEADLESS-8", "HEADLESS-9"]
    os.unlink(at.fake + "/stays")
    assert not share("HEADLESS-8")[0] and screens() == noted() == ["HEADLESS-8"]
    os.unlink(at.fake + "/no-run")
    assert share("HEADLESS-8")[0] and screens() == noted() == ["HEADLESS-8"]
    assert at.do("qoo-share", "stop", **display)[0] and screens() == noted() == []
    before = removed() - 5
    assert share()[0]
    os.replace(at.run + "/qoo-wayland-7.sock", at.run + "/away")
    open(at.run + "/qoo-wayland-7.sock", "w").close()
    assert at.do("qoo-share", "stop", **display)[0] and removed() == before + 5 and not notes()
    assert at.do("host.sh", "stop")[0] and at.left() == nothing, at.left()
    good, said = at.do("qoo-share", "--help", WAYLAND_DISPLAY="")
    assert good and "qoo-share stop" in said and "set -e" not in said and "WAYLAND" not in said, said


def test_a_log_with_little_room(s):
    """However little it may be, what is kept has room: it is not cut again and again."""
    from run import OUT
    path = os.path.join(OUT, f"{s.name}.log")
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 90000; echo; echo that is one")
    wait_for(lambda: "that is one" in read(path), "it to be said")
    time.sleep(0.4)
    assert os.path.getsize(path) > 90000 and "is left out" not in read(path)
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 90000; echo; echo that is two")
    wait_for(lambda: "that is two" in read(path) and "is left out" in read(path), "it to be cut")
    size = os.path.getsize(path)
    time.sleep(0.5)
    assert os.path.getsize(path) >= size > 60000 and read(path).count("is left out") == 1


test_a_log_with_little_room.env = {"QOO_LOG_MOST": "1000", "QOO_LOG_MS": "100"}


def test_a_log_that_grows(s):
    """What the programs say goes into qoo's log, which is in memory. If that gets to be
    too much, there is its beginning and its end; and whoever writes there goes on."""
    from run import OUT
    path = os.path.join(OUT, f"{s.name}.log")
    said = lambda: read(path)
    s.cmd("spawn", 1, text="n=0; while sleep 0.05; do n=$((n+1)); echo tick $n.; done")
    wait_for(lambda: "tick 3." in said(), "it to say something")
    begin = said()[:200]
    s.cmd("spawn", 1, text="yes 'all is as it was' | head -c 6000000")
    wait_for(lambda: "is left out" in said() and os.path.getsize(path) < 100000, "it to be cut")
    s.cmd("spawn", 1, text="echo that is all")  # (what is said just while it is cut may be lost)
    text = wait_for(lambda: "that is all" in said() and said(), "what is said after that")
    assert text.startswith(begin) and "qoo running: WAYLAND_DISPLAY=wayland-0" in text and "\0" not in text
    assert text.count("is left out") == 1 and text.index("is left out") < text.index("that is all"), text[-300:]
    last = int(re.findall(r"tick (\d+)\.", text)[-1])
    wait_for(lambda: f"tick {last + 5}." in said(), "the other to go on")
    size = os.path.getsize(path)
    time.sleep(0.6)  # (it is not cut again for nothing)
    assert os.path.getsize(path) > size and said().count("is left out") == 1
    s.alive()


test_a_log_that_grows.env = {"QOO_LOG_MOST": "200000", "QOO_LOG_MS": "150"}


def test_who_signed_in_is_known_again(s):
    """After a restart they are who they were, by their account. A line that was
    damaged makes nobody an admin."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert [(n, people[n]["admin"], people[n]["entry"], people[n]["login"], people[n]["opens"]) for n in
            ("Sam", "Alex", "Kim", "Robin", "Jo", "Twin")] == [
        ("Sam", True, "in", "me@example.com", True), ("Alex", False, "in", "alex@example.com", True),
        ("Kim", False, "out", "kim@example.com", True), ("Robin", False, "in", None, True),
        ("Jo", False, "asked", "jo@example.com", True), ("Twin", False, "in", None, True)], people
    # (What a file from before says of them is what it said then, close and all.)
    assert set(people["Robin"]["can"]) == may("all") and set(people["Alex"]["can"]) == may("own"), people
    # Whose machine it is stays known: that is one person, who is let in and an admin.
    assert [n for n in people if people[n]["owner"]] == ["Sam"], people
    assert not s.q.cmd("person", people["Sam"]["id"], "admin", "off")["ok"]
    s.cmd("cursor-color", Own(s, "Robin").cursor, "#123456")  # (it is written anew)
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Alex|see+open|#102030|account=ts:8|login=alex@example.com" in lines and \
        "Kim|all|#102030|account=ts:9|login=kim@example.com|out" in lines, lines
    assert s.cmd("person", "signed", "ts:8", "alex@new.example", "Whoever")["person"]["name"] == "Alex"
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Alex|see+open|#102030|account=ts:8|login=alex@new.example" in lines, lines
    s.alive()


test_who_signed_in_is_known_again.settings = (
    "person.1=Sam|all|#102030|account=ts:7|login=me@example.com|admin|owner\n"
    "person.2=Alex|see|#102030|login=alex@example.com|account=ts:8|opens|owner\n"
    "person.3=Kim|all|#102030|admin|owner|account=ts:9|login=kim@example.com|out\nperson.4=Robin|all|#102030|admin|login=me@example.com\n"
    "person.5=Jo|all|#102030|asked|account=ts:10|login=jo@example.com\n"
    "person.6=Twin|all|#102030|account=ts:7|login=me@example.com|admin\n")


def test_which_windows_a_named_account_opened(s):
    """The main screen, the owner's own screen and a named one each open
    a window. The named account keeps its windows when it comes back."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]["id"]
    work = s.cmd("person", "named", "Studio")["person"]["id"]

    def join(who):
        return shared_start(s, s.cmd("audience", "new", f"person={who}", "screen=1000x700"))

    own, studio = join(owner), join(work)
    main = person(s, 1)
    assert len({main, owner, work}) == 3
    windows = {}
    for who, cursor in ((main, 1), (owner, own["cursor"]), (work, studio["cursor"])):
        windows[who] = s.spawn_window(cursor, f"foot -T Window{who} cat")["id"]
    s.cmd("audience", studio["id"], "end")
    again = join(work)
    assert person(s, again["cursor"]) == work
    assert {w["opened_by"]: w["id"] for w in s.windows().values()} == windows
    owner_cursor = own["cursor"]
    rows = qooers(s, work, owner_cursor)
    assert "theirs" in rows[f"win-{windows[work]}"]["label"]
    assert all(f"win-{windows[who]}" not in rows for who in (owner, main))
    s.cmd("person", work, "window", windows[owner], "see")
    s.cmd("person", work, "window", windows[main], "see")
    assert "you opened it" in sheet_row(s, f"title-{windows[owner]}", owner_cursor)["value"]
    assert "Main screen opened it" in sheet_row(s, f"title-{windows[main]}", owner_cursor)["value"]
    s.alive()


def test_renaming_a_named_account_with_exceptions(s):
    """A named account keeps its desktop and window settings when renamed
    before and during a visit. Clearing the name leaves it as it was."""
    s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
    work = s.cmd("person", "named", "Work")["person"]
    who, out = work["id"], screen_name(s)
    win = s.spawn_window(1, "foot -T Document cat")["id"]
    s.cmd("person", who, "desktop", out, 2, "nothing")
    s.cmd("person", who, "window", win, "box")

    def rename(name, addition):
        qooers(s, who)
        click_row(s, "rename")
        if addition:
            s.type(1, addition + "\n")
        else:
            for _ in name:
                s.cmd("key", 1, "BackSpace")
            s.cmd("key", 1, "Return")
        saved = next(p for p in s.cmd("people")["people"] if p["id"] == who)
        assert (saved["name"], saved["account"]) == (name + addition, work["account"]), saved
        settings = s.cmd("settings")["settings"]
        assert settings["desktop_access." + out] == f"|n:{name + addition}=nothing||"
        assert s.windows()[win]["access"]["people"][str(who)] == "box"
        s.cmd("sheet", 1, "close")

    rename("Work", "")
    rename("Work", " one")
    screen = s.cmd("audience", "new", f"person={who}", "screen=1000x700")["audience"]
    rename("Work one", " more")
    rename("Work one more", "")
    assert s.cursors()[screen["cursor"]]["name"] == "Work one more"
    s.cmd("audience", screen["id"], "end")
    s.cmd("person", who, "forget")
    assert "desktop_access." + out not in s.cmd("settings")["settings"]
    assert str(who) not in s.windows()[win].get("access", {}).get("people", {})
    s.alive()


def test_named_accounts_are_kept(s):
    """What was made is there after a restart, with its rights, and is nobody's to sign in to."""
    people = {p["name"]: p for p in s.cmd("people")["people"]}
    assert [(n, people[n]["named"], people[n]["entry"], people[n]["admin"], people[n]["level"]) for n in
            ("Sam", "Work", "Films")] == [("Sam", False, "in", True, "all"), ("Work", True, "in", False, "see"),
                                          ("Films", True, "in", True, "all")], people
    refused = lambda *words, **more: s.q.cmd(*words, **more).get("error", "")
    assert "usage" in refused("person", "signed", "qoo:0123456789abcdef", "me@example.com", "Me")
    assert "usage" in refused("person", "signed", "owner", "qoo:0123456789abcdef", "me@example.com", "Me")
    assert s.cmd("person", "named", text="Work")["person"]["id"] == people["Work"]["id"]
    new = s.cmd("person", "named", text="Über uns")["person"]
    assert re.fullmatch("qoo:[0-9a-f]{16}", new["account"]) and new["account"] != people["Work"]["account"], new
    for name, why in (("Sam", "called that already"), ("", "cannot be used"), ("a|b", "cannot be used"), (40 * "x", "cannot be used")):
        assert why in refused("person", "named", text=name), name
    lines = [v for k, v in s.cmd("settings")["settings"].items() if k.startswith("person.")]
    assert "Work|see+open|#102030|account=qoo:0123456789abcdef" in lines, lines
    assert [line for line in lines if line.startswith("Über uns|use+move|")][0].endswith("|account=" + new["account"]), lines
    s.cmd("person", people["Work"]["id"], "forget")
    assert not any("0123456789abcdef" in v for v in s.cmd("settings")["settings"].values())
    s.alive()


test_named_accounts_are_kept.settings = (
    "person.1=Sam|all|#102030|account=ts:7|login=me@example.com|admin|owner\n"
    "person.2=Work|see|#102030|opens|account=qoo:0123456789abcdef|out\n"
    "person.3=Films|all|#102030|account=qoo:fedcba9876543210|admin\n")


def test_named_accounts_need_an_owner(s):
    """Where nobody signs in there is nobody whose they could be."""
    told = s.q.cmd("person", "named", text="Work")
    assert not told["ok"] and "whoever this machine belongs to" in told["error"], told
    assert "new-named" not in qooers(s)
    s.alive()


def test_the_qooers_app(s):
    """Everybody is in one place, for admins: who wants to come in, who is here, and
    what each of them may do in general, on a desktop and with a window."""
    out = screen_name(s)
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    sam = signed("owner", "ts:7", "sam@example.com", "Sam")
    robin = signed("ts:8", "robin@example.com", "Robin")["id"]
    kim = signed("ts:9", "kim@example.com", "Kim")["id"]
    # It is in Apps, for one, and behind Admin in the bar of the main screen.
    s.cmd("launcher", 1, "open")
    s.type(1, "qooers\n")
    wait_for(lambda: (sheet(s) or {}).get("kind") == "qooers", "it to open from Apps")
    s.cmd("key", 1, "Escape")
    assert not sheet(s)
    s.cmd("click", 1, *panel_item(s, "admin"))
    told = ids()
    assert {f"in-{robin}", f"out-{robin}", f"in-{kim}", "invite", "lend"} <= set(told), told
    assert told[f"person-{robin}"]["value"] == "robin@example.com" and not told[f"person-{robin}"]["enabled"], told
    # Let in, and what they may do is next. Kept out, they are not asked about again.
    click_row(s, f"in-{robin}")
    assert people()["Robin"]["entry"] == "in" and sheet(s)["person"] == robin and not ids().get(f"in-{robin}")
    click_row(s, f"out-{kim}")
    assert people()["Kim"]["entry"] == "out" and "not let in" in ids()[f"person-{kim}"]["value"]
    # In general: any of six, and each stays where it is. Whoever may not even look can
    # still open apps of their own.
    assert chosen_of(s, "level-") == may("use+move")
    where = {name: (ids()[f"level-{name}"]["x"], ids()[f"level-{name}"]["y"]) for name in CAN}
    for name in ("nothing", "box", "nothing+open", "box+open", "see", "own", "see+move", "see+type", "see+close",
                 "use+close", "all"):
        switch(s, "level-", name)
        assert set(people()["Robin"]["can"]) == may(name), (name, people()["Robin"])
        assert where == {n: (ids()[f"level-{n}"]["x"], ids()[f"level-{n}"]["y"]) for n in CAN}
    # What needs to be seen goes with it, and brings it along. A box is in place of it.
    click_row(s, "level-box")
    assert chosen_of(s, "level-") == {"open", "box"}
    click_row(s, "level-see")
    assert chosen_of(s, "level-") == {"open", "see"}
    click_row(s, "level-see")
    assert chosen_of(s, "level-") == {"open"}
    click_row(s, "level-type")
    assert chosen_of(s, "level-") == {"see", "type", "open"}
    switch(s, "level-", "see")
    # On a desktop: from its picture or the word under it. Escape and a click beside the list
    # change nothing.
    chips = lambda: [(ids()[f"desk-{n}"]["label"], ids()[f"desk-{n}"]["said"]) for n in (1, 2, 3, 4)]
    why = lambda n: ids()[f"why-{n}"]["label"]
    level_on = lambda n: s.cmd("settings")["settings"].get(f"desktop_access.{out}", "").split("|")[n - 1:n]
    assert chips() == [("Look only", False)] * 4 and why(1) == "as above", chips()
    click_row(s, "desk-2")
    assert ids()["pick-undo"]["on"] and ids()["pick-undo"]["label"] == "As in general: Look only", ids()
    s.cmd("key", 1, "Escape")
    assert sheet(s) and "pick-undo" not in ids()
    click_row(s, "pic-2")
    page = sheet(s)
    s.cmd("click", 1, page["x"] + 300, page["y"] + 20)
    assert "pick-undo" not in ids() and chips()[1] == ("Look only", False)
    click_row(s, "pic-2")
    switch(s, "pick-", "use")  # (they stay, for the next one)
    s.cmd("key", 1, "Escape")
    assert "pick-see" not in ids() and chips()[1] == ("Type", True) and "=use" in level_on(2)[0], (chips(), level_on(2))
    assert (why(1), why(2)) == ("as above", "set here")
    # What is said of everybody there is what follows, once nothing is said of them.
    s.cmd("person", "everyone", "desktop", out, 2, "box")
    click_row(s, "desk-2")
    assert chosen_of(s, "pick-") == may("use") and ids()["pick-undo"]["label"] == "As for everybody else there: Grey box", ids()
    click_row(s, "pick-undo")
    wait_for(lambda: "=use" not in level_on(2)[0], "it to be taken back")
    assert chips()[1] == ("Grey box", False) and why(2) == "as for all", (chips(), why(2))
    s.cmd("person", "everyone", "desktop", out, 2, "default")
    # Off all of them but one: not off that one, too.
    for n in (1, 2, 3):
        click_row(s, f"desk-{n}")
        click_row(s, "pick-see")
        s.cmd("key", 1, "Escape")
    click_row(s, "desk-4")
    click_row(s, "pick-see")
    assert ids()["pick-see"]["on"] and ids()["pick-undo"]["on"]
    s.cmd("key", 1, "Escape")
    assert chips()[3] == ("Look only", False) and [n for n in s.notifications() if "last desktop" in n["body"]], chips()
    for n in (1, 2, 3):
        click_row(s, f"desk-{n}")
        click_row(s, "pick-undo")
    # The table has the same, for everybody at once, and what is said of whoever is not in it.
    click_row(s, "tab-table")
    told = ids()
    assert told[f"cell-{robin}-0"]["label"] == "Look only" and told[f"cell-{robin}-2"]["label"] == "Look only", told
    assert told["cell-0-0"]["enabled"] and f"row-{kim}" not in told, told
    # (An admin has one square for all of it, which says so and is not to be pressed.)
    assert [(r["label"], r["enabled"]) for i, r in told.items() if i.startswith(f"cell-{sam['id']}")] == \
        [("Everything", False)], told
    click_row(s, f"cell-{robin}-3")
    switch(s, "pick-", "all")
    s.cmd("key", 1, "Escape")
    assert ids()[f"cell-{robin}-3"]["label"] == "Everything" and ids()[f"cell-{robin}-3"]["said"]
    click_row(s, f"cell-{robin}-0")
    assert "pick-undo" not in ids()  # (in general something is always said)
    click_row(s, "pick-open")
    s.cmd("key", 1, "Escape")
    assert people()["Robin"]["opens"] and ids()[f"cell-{robin}-1"]["label"] == "Look, own apps"
    click_row(s, "cell-0-4")
    switch(s, "pick-", "see")
    s.cmd("key", 1, "Escape")
    assert ids()["cell-0-4"]["said"] and level_on(4)[0].startswith("*=see"), level_on(4)
    click_row(s, "cell-0-0")
    click_row(s, "pick-move")
    s.cmd("key", 1, "Escape")
    assert s.cmd("settings")["settings"]["people.level"] == "use" and ids()["cell-0-1"]["label"] == "Type"
    click_row(s, f"row-{robin}")  # (a name goes to their page)
    assert (sheet(s)["page"], sheet(s)["person"]) == ("people", robin)
    # An admin may do everything, so there is nothing to choose; the owner stays one.
    click_row(s, "admin")
    assert people()["Robin"]["admin"]
    assert not [i for i in ids() if i.startswith(("level-", "desk-", "pic-", "win-"))], ids()
    click_row(s, "admin")
    assert not people()["Robin"]["admin"] and "level-see" in ids()
    click_row(s, f"person-{sam['id']}") if f"person-{sam['id']}" in ids() else s.cmd("sheet", 1, "qooers", sam["id"])
    assert not {"admin", "door", "forget", "level-see"} & set(ids()), ids()
    # Shown out, and forgotten.
    click_row(s, f"person-{robin}")
    assert ids()["door"]["label"] == "Keep out"
    click_row(s, "door")
    assert people()["Robin"]["entry"] == "out" and ids()["door"]["label"] == "Let in"
    click_row(s, "forget")
    click_row(s, "confirm")
    assert "Robin" not in people() and sheet(s)["person"] != robin
    s.alive()


def test_qooers_table_explains_the_order(s):
    """The order of the settings stays in view, even on the last row."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    for n in range(24):
        s.cmd("person", "new", text=f"Desk {n}")
    for c in (1, alex.cursor):
        qooers(s, "table", c)

        def rule():
            rows = sheet(s, c)["rows"]
            assert not any("follow from the first column" in r["value"] for r in rows)
            return next(r for r in rows if "Window settings come first" in r["value"])

        text = rule()
        assert text["value"] == "Window settings come first, then desktop settings, then general ones."
        assert text["visible"] and text["height"] <= (22 if c == 1 else 40), text
        assert text["y"] + text["height"] <= sheet_row(s, "column-0", c)["y"]
        for _ in range(8):
            s.cmd("key", c, "Page_Down")
        assert sheet_row(s, "row-0", c)["visible"]
        assert rule()["visible"] and rule()["y"] == text["y"]


def test_qooers_keys_after_a_change(s):
    """Keys stay with the person just admitted or declined and with the
    desktop arrows at the ends of the permissions table."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x844")["audience"]["cursor"]

    def reach(name):
        for _ in range(30):
            if sheet(s, c)["at"] == name:
                return
            s.cmd("key", c, "Tab")
        raise AssertionError(name)

    def press_and_check(name, expected):
        reach(name)
        s.cmd("key", c, "Return")
        assert sheet(s, c)["at"] == expected and sheet_row(s, expected, c)["visible"], sheet(s, c)["at"]

    for c in (1, phone):
        for decision in ("in", "out"):
            who = s.cmd("person", "signed", f"ts:{c}-{decision}", f"{c}-{decision}@example.invalid", "Jess")["person"]
            qooers(s, cursor=c)
            press_and_check(f"{decision}-{who['id']}", f"person-{who['id']}")
    qooers(s, "table", phone)
    assert not sheet_row(s, "before", phone)["enabled"]
    press_and_check("after", "before")
    assert not sheet_row(s, "after", phone)["enabled"]
    press_and_check("before", "after")


def test_qooers_new_is_always_in_reach(s):
    """The owner can start a new account at either end of a long list."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    for n in range(40):
        s.cmd("person", "named", text=f"Studio {n}")
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    for c in (1, phone):
        first = qooers(s, cursor=c)["new-named"]
        assert first["visible"] and first["enabled"], first
        s.cmd("move", c, first["x"] + 4, sheet(s, c)["y"] + 200)
        s.cmd("scroll", c, 100)
        last = sheet_row(s, "new-named", c)
        assert last["visible"] and last["y"] == first["y"]
        for name in ("invite", "lend"):
            other = sheet_row(s, name, c)
            assert other["visible"] and other["x"] >= last["x"] + last["width"]
        click_row(s, "new-named", c)
        s.type(c, "Draft")
        assert sheet_row(s, "make-name", c)["label"] == "Draft"
        s.cmd("key", c, "Escape")
        assert sheet_row(s, "new-named", c)["visible"]


def test_qooers_find_people(s):
    """A search belongs to the list. Names being edited and the choice of a
    level have their own keys, and a short list needs no search field."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    one = s.cmd("person", "named", text="North Studio")["person"]["id"]
    two = s.cmd("person", "named", text="South Studio")["person"]["id"]
    for tab in ("people", "table"):
        assert "find" not in qooers(s, tab, phone)
    s.cmd("person", "named", text="Zoé")
    for n in range(35):
        s.cmd("person", "named", text=f"Desk {n}")
    s.cmd("audience", "new", f"person={two}", "screen=640x480")
    for c in (1, phone):
        key = lambda k: s.cmd("key", c, k)
        rows = lambda: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
        names = lambda prefix: {r["label"] for i, r in rows().items() if i.startswith(prefix)}
        qooers(s, cursor=c)
        assert "find" in rows() and rows()["find"]["visible"]
        if c == phone:
            click_row(s, "find", c)
        s.type(c, "OÉ")
        assert names("person-") == {"Zoé"}
        key("BackSpace")
        assert "North Studio" in names("person-")
        key("Escape")
        s.type(c, "TH st")
        assert names("person-") == {"North Studio", "South Studio"}
        s.type(c, "x")
        assert not names("person-") and rows()["no-match"]["visible"]
        assert "level-see" not in rows() and "door" not in rows()
        key("BackSpace")
        assert len(names("person-")) == 2
        key("Escape")
        assert len(names("person-")) >= 40
        s.type(c, "nort")
        key("Return")
        assert sheet(s, c)["person"] == one and "level-see" in rows()
        click_row(s, "rename", c)
        s.type(c, " Draft")
        assert rows()["name"]["label"] == "North Studio Draft"
        key("Escape")
        if c == phone:
            click_row(s, "back", c)
        assert names("person-") == {"North Studio"}
        click_row(s, "clear-find", c)
        click_row(s, "tab-table", c)
        click_row(s, "find", c)
        s.type(c, "outh")
        assert names("row-") == {"South Studio"}
        click_row(s, f"cell-{two}-1", c)
        s.type(c, "x")
        key("Escape")
        assert "pick-title" not in rows() and names("row-") == {"South Studio"}
        key("Escape")
        assert "row-0" in rows() and len(names("row-")) >= 40
        key("Escape")
        assert not sheet(s, c)
    s.alive()


def test_long_names_in_qooers(s):
    """The end of a name still distinguishes two accounts or desktops. The
    choice of permissions spells out which person and which desktop."""
    out = screen_name(s)
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    who = s.cmd("person", "named", text="W" * 37 + "01")["person"]["id"]
    for i in (1, 2):
        s.cmd("desktop-name", out, i, text=f"Project sketches and notes {i}")
    own = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]
    for c in (1, own["cursor"]):
        def field():
            r = sheet_row(s, "name", c)
            assert r["visible"]
            im = shot_image(s.cmd("shot", "screen", out) if c == 1 else s.cmd("shot", "audience", own["id"]))
            x, y = r["x"], r["y"]
            return im.crop((x, y, x + r["width"], y + r["height"])).tobytes()

        qooers(s, who, c)
        click_row(s, "rename", c)
        before = field()
        s.cmd("key", c, "BackSpace")
        s.type(c, "2")
        assert field() != before
        s.cmd("key", c, "Escape")
        click_row(s, "tab-table", c)
        header = sheet_row(s, "column-1", c)
        assert header["visible"] and header["height"] > 22 and header["label"].endswith("notes 1"), header
        click_row(s, f"cell-{who}-1", c)
        title = sheet_row(s, "pick-title", c)
        assert title["visible"] and title["height"] > 22 and title["label"].endswith(header["label"]), title
        switch(s, "pick-", "see", c)
        s.cmd("key", c, "Escape")
        assert sheet_row(s, f"cell-{who}-1", c)["label"] == "Look only"
    s.alive()


def test_keys_in_a_long_list_of_accounts(s):
    """Paging moves through the focused list. After editing or switching pages
    a key still works on the person one can see."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    people = [s.cmd("person", "named", text=f"Production reference and design team {i:02d}")["person"]["id"]
              for i in range(1, 41)]
    for who in people[:3]:
        s.cmd("audience", "new", f"person={who}", "screen=640x480")
    phone = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    for c in (1, phone):
        key = lambda name: s.cmd("key", c, name)
        row = lambda name: sheet_row(s, name, c)
        at = lambda: sheet(s, c)["at"]

        def reach(name):
            for _ in range(80):
                if at() == name:
                    assert row(name)["visible"]
                    return
                key("Tab")
            raise AssertionError((name, at()))

        s.cmd("sheet", c, "settings", "qooers")
        click_row(s, "qooers", c)
        first = f"person-{people[0]}"
        reach(first)
        key("Page_Down")
        assert not row(first)["visible"] and at().startswith("person-") and row(at())["visible"]
        key("Down")
        assert not row(first)["visible"] and row(at())["visible"]
        key("Page_Up")
        assert row(first)["visible"]
        who = people[-4]
        target = f"person-{who}"
        reach(target)
        key("Return")
        reach("rename")
        key("Return")
        key("Escape")
        assert at() == "rename" and row("rename")["visible"]
        if c == phone:
            key("Escape")
            assert at() == target and row(target)["visible"]
            key("Down")
            assert at() == f"person-{people[-3]}"
            key("Up")
        else:
            reach(target)
        # The same person is now in the group at the top.
        arrived = s.cmd("audience", "new", f"person={who}", "screen=640x480")["audience"]
        assert at() == target and row(target)["visible"], (c, at(), row(target))
        s.cmd("audience", arrived["id"], "end")
        click_row(s, "tab-table", c)
        key("Page_Down")
        assert at().startswith("row-") and row(at())["visible"]
        key("Down")
        assert not row(f"row-{people[0]}")["visible"]
        for _ in range(7):
            key("Page_Down")
        table = f"row-{who}"
        assert row(table)["visible"]
        click_row(s, table, c)
        click_row(s, "tab-table", c)
        assert row(table)["visible"]
        click_row(s, table, c)
        reach("forget")
        key("Return")
        assert at() == "cancel" and row("confirm")["visible"]
        key("Tab")
        assert at() == "confirm"
        key("Return")
        assert all(p["id"] != who for p in s.cmd("people")["people"])
        people.remove(who)
    s.alive()


def test_named_accounts_on_a_phone(s):
    """Coming back from the last account, or from New, keeps one's place in a long list."""
    owner = s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")["person"]
    accounts = [s.cmd("person", "named", text=f"Desk {n}")["person"] for n in range(1, 21)]
    c = s.cmd("audience", "new", f"person={owner['id']}", "screen=390x750")["audience"]["cursor"]
    last = accounts[-1]["id"]
    row = f"person-{last}"
    key = lambda name: s.cmd("key", c, name)
    assert not qooers(s, cursor=c)[row]["visible"]
    for _ in range(32):
        if sheet(s, c)["at"] == row:
            break
        key("Tab")
    assert sheet(s, c)["at"] == row and sheet_row(s, row, c)["visible"]
    key("Return")
    assert sheet(s, c)["at"] == "level-see"
    key("Down")
    key("Return")
    assert chosen_of(s, "level-", c) == may("use")
    click_row(s, "rename", c)
    s.type(c, " notes\n")
    click_row(s, "back", c)
    edited = sheet_row(s, row, c)
    assert edited["label"] == "Desk 20 notes" and edited["visible"], edited
    click_row(s, "new-named", c)
    s.type(c, "Draft")
    key("Escape")
    assert sheet_row(s, "new-named", c)["visible"]
    assert len([p for p in s.cmd("people")["people"] if p["named"]]) == 20
    # A desktop on the next page of columns, near the bottom of the table.
    click_row(s, "tab-table", c)
    for _ in range(5):
        key("Page_Down")
    for _ in range(3):
        if not sheet_row(s, "after", c)["enabled"]:
            break
        click_row(s, "after", c)
    cell = f"cell-{last}-4"
    assert sheet_row(s, cell, c)["visible"]
    click_row(s, cell, c)
    switch(s, "pick-", "see", c)
    key("Escape")
    assert sheet_row(s, cell, c)["label"] == "Look only"
    assert not sheet_row(s, f"cell-{accounts[-2]['id']}-4", c)["said"]
    s.alive()


def test_confirm_forgetting(s):
    """Only an explicit second choice removes an account or forgets a person."""
    s.cmd("person", "signed", "owner", "ts:7", "owner@example.invalid", "Owner")
    for name, kind, verb in (("Studio", "named", "Remove"), ("Robin", "new", "Forget")):
        who = s.cmd("person", kind, text=name)["person"]["id"]
        here = lambda: any(p["id"] == who for p in s.cmd("people")["people"])
        for page in ("qooers", "person"):
            for key in ("Escape", "Return"):
                s.cmd("sheet", 1, page, who)
                click_row(s, "forget")
                assert here()
                now = sheet(s)
                label = f"{verb} {name}"
                assert sheet_row(s, "confirm")["label"] == label
                if page == "qooers":
                    assert now["at"] == "cancel" and sheet_row(s, "pick-title")["label"] == label + "?"
                else:
                    assert now["rows"][now["selected"]]["id"] == "cancel" and now["title"] == label + "?"
                s.cmd("key", 1, key)
                assert here() and not any(r["id"] == "confirm" for r in (sheet(s) or {}).get("rows", []))
                if page == "person":
                    back = sheet(s)
                    assert back and back["rows"][back["selected"]]["id"] == "forget"
                    assert sheet_row(s, "forget")["visible"]
                    s.cmd("key", 1, "Escape")
                    assert not sheet(s)
        s.cmd("sheet", 1, "person", who)
        click_row(s, "forget")
        click_row(s, "confirm")
        assert not here()


def test_the_qooers_app_makes_accounts(s):
    """A new account by its name, and what it may do is next. It is renamed and removed there too."""
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    s.cmd("person", "new", text="Robin")
    qooers(s)
    # With the mouse and a name. Nothing is made of no name, nor of one that somebody has.
    click_row(s, "new-named")
    assert ids()["new-named"]["on"] and not ids()["make"]["enabled"] and "Only you" in json.dumps(sheet(s)), ids()
    s.type(1, "Robin")
    assert ids()["make-name"]["label"] == "Robin" and ids()["make"]["enabled"]
    click_row(s, "make")
    wait_for(lambda: any("called that already" in n["body"] for n in s.notifications()), "it to be said")
    assert ids()["make-name"]["label"] == "Robin" and not people()["Robin"]["named"]
    for _ in range(5):
        s.cmd("key", 1, "BackSpace")
    s.type(1, " Work ")
    click_row(s, "make")
    work = people()["Work"]
    assert work["named"] and sheet(s)["person"] == work["id"] and "make" not in ids(), ids()
    assert "Named account" in ids()["about"]["label"] and "door" not in ids() and chosen_of(s, "level-") == may("use+move"), ids()
    switch(s, "level-", "see")
    assert people()["Work"]["level"] == "see"
    # The list says what each may do; and of one that is there for some desktops only, for how many.
    short = lambda: ids()[f"person-{work['id']}"]["may"]
    assert short() == "Look only"
    click_row(s, "level-see")
    assert short() == "Nothing"
    for n, word in ((1, "1 desktop"), (3, "2 desktops")):
        s.cmd("person", work["id"], "desktop", screen_name(s), n, "all")
        wait_for(lambda: short() == word, word)
        s.cmd("person", "everyone", "desktop", screen_name(s), 4, "nothing")
    click_row(s, "level-see")
    # With the keys: then they are at what it may do.
    click_row(s, "new-named")
    s.type(1, "Films\n")
    assert (sheet(s)["person"], sheet(s)["at"]) == (people()["Films"]["id"], "level-see"), sheet(s)
    # Another thought: nothing is made by leaving, whichever way.
    for leave in (lambda: s.cmd("key", 1, "Escape"), lambda: click_row(s, f"person-{work['id']}"),
                  lambda: click_row(s, "new-named"), lambda: click_row(s, "invite"), lambda: click_row(s, "tab-table"),
                  lambda: s.cmd("sheet", 1, "qooers")):
        if "new-named" not in ids():
            qooers(s)
        click_row(s, "new-named")
        s.type(1, "Half")
        leave()
        assert sheet(s) and "make" not in ids() and "Half" not in people(), ids()
    # Another name, though it is not here. The rights are still that one's.
    qooers(s, work["id"])
    click_row(s, "rename")
    s.type(1, " one\n")
    assert people()["Work one"]["id"] == work["id"] and people()["Work one"]["level"] == "see", people()
    click_row(s, "rename")
    for _ in range(8):
        s.cmd("key", 1, "BackSpace")
    s.type(1, "Films\n")
    assert "Work one" in people() and people()["Films"]["id"] != work["id"]
    # In as that one it is among those who are here, and can be shown out, not kept out.
    told = s.cmd("audience", "new", f"person={work['id']}", "screen=1000x700")["audience"]
    wait_for(lambda: ids().get("door", {}).get("label") == "Show out", "it to be here")
    assert "forget" not in ids()
    s.cmd("sheet", 1, "person", work["id"])
    assert "enter" not in ids() and "Only the owner can come in" in json.dumps(sheet(s)), sheet(s)
    qooers(s, work["id"])
    click_row(s, "door")
    assert told["id"] not in [a["id"] for a in s.cmd("audiences")["audiences"]] and people()["Work one"]["entry"] == "in"
    assert ids()["forget"]["label"] == "Remove this account"
    click_row(s, "forget")
    click_row(s, "confirm")
    assert "Work one" not in people() and "has gone" in ids()["gone"]["label"]
    # On a phone it is a page of its own, with a way back.
    c = s.cmd("audience", "new", f"person={people()['Sam']['id']}", "screen=390x750")["audience"]["cursor"]
    qooers(s, cursor=c)
    click_row(s, "new-named", c)
    assert {"back", "make-name", "make"} <= set(ids(c)) and "new-named" not in ids(c)
    s.cmd("key", c, "Escape")
    assert "new-named" in ids(c)
    click_row(s, "new-named", c)
    s.type(c, "Phone\n")
    assert sheet(s, c)["person"] == people()["Phone"]["id"] and "level-see" in ids(c)
    s.alive()


def test_the_qooers_app_about_who_is_here(s):
    """Going to where they are, a name, a colour, their windows, the end of a loan or a
    visit; and it follows what happens while it is open."""
    out = screen_name(s)
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    alex = Own(s, "Alex")
    mine = s.terminal(1, os.path.join(s.dir, "mine"))["id"]
    s.cmd("sheet", 1, "qooers", alex.who)
    assert ids()["door"]["label"] == "Show out" and "go" not in ids()  # (they are on this desktop)
    s.cmd("desktop", alex.cursor, 3)
    wait_for(lambda: "go" in ids(), "it to follow them")
    # Their window is in it as theirs; mine once something is said of it.
    foot = s.spawn_window(alex.cursor, "foot -T Notes")["id"]
    wait_for(lambda: f"win-{foot}" in ids(), "their window")
    assert "theirs" in ids()[f"win-{foot}"]["label"] and "opened it" not in ids()[f"title-{foot}"]["value"], ids()
    assert ids()[f"title-{foot}"]["label"] == "Notes" and f"win-{mine}" not in ids()
    s.cmd("person", alex.who, "window", mine, "box")
    wait_for(lambda: ids().get(f"win-{mine}", {}).get("label") == "Grey box", "what was said of mine")
    click_row(s, f"win-{mine}")
    assert "pick-open" not in ids() and ids()["pick-box"]["on"]
    click_row(s, "pick-see")
    assert ids()[f"win-{mine}"]["label"] == "Look only"
    click_row(s, "pick-undo")
    wait_for(lambda: f"win-{mine}" not in ids(), "nothing to be said of it any more")
    # A name is typed where it is. Escape leaves it, one that is taken is refused.
    click_row(s, "rename")
    s.type(1, "x")
    s.cmd("key", 1, "Escape")
    assert ids()["name"]["label"] == "Alex" and sheet(s)
    click_row(s, "rename")
    for _ in "Alex":
        s.cmd("key", 1, "BackSpace")
    s.type(1, "Zoé\n")
    wait_for(lambda: s.cursors()[alex.cursor]["name"] == "Zoé", "the new name")
    assert ids()["name"]["label"] == "Zoé" and ids()[f"person-{alex.who}"]["label"] == "Zoé"
    was = s.cursors()[alex.cursor]["color"]
    click_row(s, "colour")
    assert s.cursors()[alex.cursor]["color"] != was
    # A desktop that is being asked about goes, and the ones after it have other numbers.
    click_row(s, "desk-2")
    assert "pick-undo" in ids()
    s.cmd("desktop-remove", out, 2)
    wait_for(lambda: "pick-undo" not in ids() and "desk-4" not in ids(), "the question to go")
    assert desktops_of(s, "current") == 1
    click_row(s, "go")
    wait_for(lambda: not sheet(s) and desktops_of(s, "current") == 2, "to be where they are")
    # On an infinite desktop, what they are in is brought into view.
    s.cmd("desktop-infinite", out, 1, "on")
    s.cmd("desktop", alex.cursor, 1)
    far = s.spawn_window(alex.cursor, "foot -T Far")["id"]
    s.cmd("desktop", 1, 1)
    s.cmd("view", 1, "pan", 6000, 0)
    s.cmd("desktop", 1, 2)
    s.cmd("focus", alex.cursor, far)
    s.cmd("sheet", 1, "qooers", alex.who)
    wait_for(lambda: "go" in ids(), "the way to them")
    gone = s.cmd("view", 1)
    click_row(s, "go")
    wait_for(lambda: desktops_of(s, "current") == 1 and s.cmd("view", 1)["view"]["x"] < 3000, "their window in view")
    s.cmd("desktop-infinite", out, 1, "off")
    # An agent is one of them: paused, sent on, ended.
    share, agent = lend(s, "helper @ Studio")
    who = person(s, share["cursor"])
    told = qooers(s, who)
    assert "admin" not in told and told["door"]["label"] == "End the loan" and "from Studio" in told["about"]["label"], told
    click_row(s, "pause")
    assert s.cursors()[share["cursor"]]["shared"]["paused"] is True and ids()["pause"]["label"] == "Go on"
    click_row(s, "pause")
    assert s.cursors()[share["cursor"]]["shared"]["paused"] is False
    # It and guests have no such app: they are told nothing by it.
    assert not agent.cmd("sheet", share["cursor"], "qooers")["ok"]
    click_row(s, "door")
    wait_for(lambda: share["cursor"] not in s.cursors() and f"person-{who}" not in ids(), "the loan to end")
    # One that only looks is offered no more than that.
    share, _ = lend(s, "watcher", how="new-view")
    told = qooers(s, person(s, share["cursor"]))
    assert [n for n in CAN if told[f"level-{n}"]["enabled"]] == ["see", "box"]
    assert "look only" in told["level-type"]["value"], told
    click_row(s, "level-box")
    assert chosen_of(s, "level-") == {"box"}
    # Shown out while their page is open: it is about somebody else then.
    s.cmd("sheet", 1, "qooers", alex.who)
    click_row(s, "door")
    wait_for(lambda: not alex.now(), "their screen to go")
    wait_for(lambda: sheet(s)["person"] != alex.who or "door" not in ids(), "the page to say so")
    s.alive()


def test_the_qooers_app_on_two_screens(s):
    """Desktop two on one screen is independent of desktop two on another.
    Unplugging the screen whose desktop is being edited dismisses the choice."""
    first = screen_name(s)
    side = s.cmd("output-add", "1280x720", "SIDE")["name"]
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    s.cmd("move", 1, 300, 300)
    s.cmd("sheet", 1, "settings", "qooers")
    click_row(s, "qooers")
    assert sheet(s)["kind"] == "qooers"
    click_row(s, f"person-{robin}")
    click_row(s, f"desk-{first}-2")
    switch(s, "pick-", "see")
    s.cmd("key", 1, "Escape")
    # Four desktops per screen. Page across to the second screen in the table.
    click_row(s, "tab-table")
    assert sheet_row(s, f"cell-{robin}-2")["label"] == "Look only"
    click_row(s, "after")
    assert side in sheet_row(s, "column-8")["label"]
    assert side in sheet_row(s, "column-6")["label"]
    click_row(s, f"cell-{robin}-6")
    switch(s, "pick-", "box")
    s.cmd("key", 1, "Escape")
    click_row(s, f"row-{robin}")
    assert sheet_row(s, f"desk-{first}-2")["label"] == "Look only"
    assert sheet_row(s, f"desk-{side}-2")["label"] == "Grey box"
    click_row(s, f"desk-{side}-2")
    assert sheet_row(s, "pick-box")["on"]
    s.cmd("output-remove", side)
    assert sheet_row(s, "desk-2")["label"] == "Look only"
    assert not any(r["id"].startswith("pick-") for r in sheet(s)["rows"])
    s.alive()


def test_the_qooers_app_pictures(s):
    """The same window appears in the picture as an app, a box, or nothing,
    according to what the person looking at that desktop may see."""
    out = screen_name(s)
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    window = s.spawn_window(1, "foot -T Notes")["id"]
    put(s, window, 240, 150)
    s.cmd("person", robin, "window", window, "see")
    qooers(s, robin)

    def picture(n):
        p = row_in_view(s, f"pic-{n}")
        s.cmd("move", 1, 5, 5)
        x, y = p["x"], p["y"]
        image = shot_image(s.cmd("shot", "screen", out))
        return image.crop((x, y, x + p["width"], y + p["height"])).tobytes()

    seen, empty = picture(1), picture(2)
    assert seen != empty
    for level in ("box", "nothing", "see"):
        click_row(s, f"win-{window}")
        switch(s, "pick-", level)
        s.cmd("key", 1, "Escape")
        now = picture(1)
        if level == "box":
            assert now not in (seen, empty)
        else:
            assert now == (empty if level == "nothing" else seen), level
    s.alive()


def test_admin_button_at_a_limited_place(s):
    """The same button opens different pages for two people at the monitor."""
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    two = s.new_cursor("Bench")
    s.cmd("person", person(s, two), "admin", "off")
    for cursor, page, words in [(1, "qooers", "all qooers"), (two, "settings", "who is here")]:
        x, y = panel_item(s, "admin")
        s.cmd("move", cursor, x, y)
        tip = wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == cursor)["text"], "Admin tip")
        s.cmd("click", cursor, x, y)
        assert sheet(s, cursor)["kind"] == page
        assert words in tip, tip
        s.cmd("key", cursor, "Escape")
        s.cmd("move", cursor, 250, 300)


def test_the_qooers_app_is_for_admins(s):
    """Others get to see who is here, and nothing of what an admin has open; and somebody
    who is no admin any more has it no longer."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("sheet", robin.cursor, "qooers")
    told = sheet(s, robin.cursor)
    assert told["kind"] == "settings" and {f"person-{alex.who}", f"person-{robin.who}"} <= {r["id"] for r in told["rows"]}, told
    assert not {"qooers", "lend"} & {r["id"] for r in told["rows"]}, told
    assert "admin" not in [i["kind"] for i in robin.cmd("panel")["items"]]
    s.cmd("sheet", robin.cursor, "close")
    # Nor is it in their picture.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("move", alex.cursor, 5, 755)
    time.sleep(0.4)
    before = robin.picture()
    s.cmd("sheet", alex.cursor, "qooers", robin.who)
    time.sleep(0.4)
    spot = (300, 100, 900, 600)
    assert robin.picture().crop(spot).tobytes() == before.crop(spot).tobytes()
    assert alex.picture().crop(spot).tobytes() != before.crop(spot).tobytes()
    # On the screen that everybody looks at, an agent sees that there is something, and no more.
    share, agent = lend(s, "windows=all", "helper")
    s.cmd("sheet", 1, "qooers", robin.who)
    page = sheet(s)
    middle = (page["x"] + 20, page["y"] + 60, page["x"] + page["width"] - 20, page["y"] + page["height"] - 20)
    seen = lambda: shot_image(agent.cmd("shot", "cursor", share["cursor"])).crop(middle)
    wait_for(lambda: len(seen().getcolors(9) or range(9)) == 1, "nothing of it to be there")
    s.cmd("sheet", 1, "qooers", "table")
    time.sleep(0.4)
    assert len(seen().getcolors(9)) == 1
    s.cmd("sheet", 1, "close")
    # It says what is so now, and goes when it is not theirs to see.
    row = next(r for r in sheet(s, alex.cursor)["rows"] if r["id"] == "level-see")
    s.cmd("person", alex.who, "admin", "off")
    if sheet(s, alex.cursor):
        alex.cmd("click", row["x"] + 20, row["y"] + 20)
    wait_for(lambda: (sheet(s, alex.cursor) or {}).get("kind") != "qooers", "it to close")
    assert next(p for p in s.cmd("people")["people"] if p["id"] == robin.who)["level"] == "use"
    s.alive()


def test_two_admins_check_the_same_box(s):
    """Both see the same Admin, May come in or Paused switch. Two people
    asking for it to change the same way must have that effect once."""
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    robin = s.cmd("person", "signed", "ts:7", "robin@example.invalid", "Robin")["person"]["id"]
    share, _ = lend(s, "helper")
    agent = person(s, share["cursor"])

    def both(menu, who, name):
        for c in (1, alex.cursor):
            s.cmd("sheet", c, menu, who)
            row_in_view(s, name, c)
        was = sheet_row(s, name, alex.cursor)
        click_row(s, name)
        latest = sheet_row(s, name, alex.cursor)
        if (was["on"], was["label"]) == (latest["on"], latest["label"]):
            click_row(s, name, alex.cursor)  # (the same request is still offered)

    def now():
        return next(p for p in s.cmd("people")["people"] if p["id"] == robin)

    wrong = []
    s.cmd("person", robin, "enter", "on")
    both("person", robin, "enter")
    if now()["entry"] != "out":
        wrong.append("enter")
    s.cmd("person", robin, "enter", "on")
    for menu in ("person", "qooers"):
        s.cmd("person", robin, "admin", "off")
        both(menu, robin, "admin")
        if not now()["admin"]:
            wrong.append((menu, "admin"))
        s.cmd("share-pause", share["id"], "off")
        both(menu, agent, "pause")
        if not s.cursors()[share["cursor"]]["shared"]["paused"]:
            wrong.append((menu, "pause"))
    assert not wrong, wrong


def test_two_admins_change_permissions(s):
    """The second click should never undo the first person's other choice.
    In particular the Everyone row may come from several people's settings."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("person", alex.who, "admin", "on")
    window = s.spawn_window(alex.cursor, "foot -T notes")["id"]
    out = screen_name(s)
    target = f"who-{robin.who}"
    wrong = []
    for menu, row in [(("person", robin.who), "level"), (("person", robin.who), "desk-2"),
                      (("desktop", out, 3), target), (("desktop", out, 4), "who-everyone"),
                      (("window", window), target), (("window", window), "who-everyone")]:
        for c in (1, alex.cursor):
            s.cmd("sheet", c, *menu)
        before = {cell["name"] for cell in row_in_view(s, row, alex.cursor)["cells"] if cell["on"]}
        press(s, row, "move")
        press(s, row, "close", alex.cursor)
        after = {cell["name"] for cell in sheet_row(s, row, alex.cursor)["cells"] if cell["on"]}
        if after != before ^ {"move", "close"}:
            wrong.append((menu[0], row, before, after))
    assert not wrong, wrong

    # A click on Reset still means Reset when the keys last chose a switch.
    for menu in (("desktop", out, 3), ("window", window)):
        s.cmd("sheet", alex.cursor, *menu)
        tail = row_in_view(s, target, alex.cursor)["tail"]
        alex.cmd("move", tail["x"] + tail["width"] // 2, tail["y"] + tail["height"] // 2)
        alex.cmd("key", "Left")
        alex.cmd("button", "left")
        assert not sheet_row(s, target, alex.cursor)["said"]


def test_two_admins_choose_the_same_permission(s):
    """Until a second Qooers page catches up, the same press should
    have the same effect. An updated page already shows the new state."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("person", alex.who, "admin", "on")
    wrong = []
    for tab, first, switch_id in [(robin.who, None, "level-move"),
                                  (robin.who, "desk-2", "pick-move"),
                                  ("new", None, "new-move"), ("new", None, "agents-move")]:
        for c in (1, alex.cursor):
            qooers(s, tab, c)
            if first:
                click_row(s, first, c)
            row_in_view(s, switch_id, c)
        was = sheet_row(s, switch_id, alex.cursor)["on"]
        click_row(s, switch_id)
        if sheet_row(s, switch_id, alex.cursor)["on"] == was:
            click_row(s, switch_id, alex.cursor)
        if sheet_row(s, switch_id, alex.cursor)["on"] == was:
            wrong.append(switch_id)
    assert not wrong, wrong


def test_two_admins_with_the_qooers_app(s):
    """What one of them has open says what the other has done, and a click in it is not
    about what was there before."""
    out = screen_name(s)
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    s.cmd("person", alex.who, "admin", "on")
    # Both are at Robin's name. One who has typed nothing changes nothing.
    for c in (1, alex.cursor):
        s.cmd("sheet", c, "qooers", robin.who)
        click_row(s, "rename", c)
    s.type(alex.cursor, "a\n")
    wait_for(lambda: s.cursors()[robin.cursor]["name"] == "Robina", "the new name")
    click_row(s, "tab-table")
    assert s.cursors()[robin.cursor]["name"] == "Robina"
    wait_for(lambda: ids().get(f"row-{robin.who}", {}).get("label") == "Robina", "the table to have it")
    # A question about a desktop stays, unless that one has another number now.
    s.cmd("sheet", 1, "qooers", robin.who)
    click_row(s, "desk-3")
    s.cmd("desktop-add", out)
    assert "pick-undo" in ids()
    s.cmd("desktop-add", out, 1)
    wait_for(lambda: "pick-undo" not in ids(), "the question to go")
    # A loan that failed, and is begun anew by somebody else, is not theirs to clear.
    adapter, log = os.path.join(s.dir, "adapter"), os.path.join(s.dir, "log")
    with open(adapter, "w") as f:
        f.write(f"""#!/bin/sh
printf 'Choose a task on x\n  1  demo/main\nTask number (Enter to cancel) '
read task; echo "$task" >> {log}
echo; echo "no such luck"; exit 1
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    click_row(s, "lend-go")
    row = wait_for(lambda: (lambda r: r if r and r["label"] == "Clear" else None)(ids().get("drop-1")), "it to have failed")
    assert ids()["loan-1"]["value"] == "no such luck" and read(log) == "1\n", ids()
    s.cmd("sheet", alex.cursor, "settings", "agents")
    click_row(s, "lend-1", alex.cursor)
    s.cmd("click", 1, row["x"] + 10, row["y"] + 10)
    click_row(s, "task-1", alex.cursor)
    time.sleep(0.3)
    assert read(log) == "1\n" and sheet_row(s, "lend-go", alex.cursor)["enabled"], read(log)
    s.cmd("sheet", alex.cursor, "close")
    # And one that is done with is cleared.
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    click_row(s, "task-1")
    click_row(s, "lend-go")
    wait_for(lambda: ids().get("drop-1", {}).get("label") == "Clear", "it to have failed again")
    click_row(s, "drop-1")
    assert "loan-1" not in ids()
    s.alive()


def test_the_qooers_app_when_people_go(s):
    """Somebody who goes while their page is open does not make room for somebody else
    there: what was about to be pressed is not done to another."""
    ids = lambda c=1: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
    people = lambda: {p["name"]: p for p in s.cmd("people")["people"]}
    signed = lambda *words: s.cmd("person", "signed", *words)["person"]["id"]
    robin = Own(s, "Robin")
    share, _ = lend(s, "helper")
    who = person(s, share["cursor"])
    # With the keys at the end of a loan that somebody else has just ended.
    s.cmd("move", 1, 5, 890)
    s.cmd("sheet", 1, "qooers", who)
    for _ in range(40):
        if sheet(s)["at"] == "door":
            break
        s.cmd("key", 1, "Tab")
    assert sheet(s)["at"] == "door"
    s.cmd("unshare", share["id"])
    wait_for(lambda: "gone" in ids(), "the page to say so")
    assert sheet(s)["person"] == 0 and "door" not in ids() and "helper has gone" in ids()["gone"]["label"], ids()
    s.cmd("key", 1, "Return")
    assert robin.now() and "gone" in ids()
    # With the keys from a name to what they may do, and back to somebody after another page.
    for _ in range(40):
        if sheet(s)["at"] == f"person-{robin.who}":
            break
        s.cmd("key", 1, "Tab")
    s.cmd("key", 1, "Return")
    assert (sheet(s)["person"], sheet(s)["at"]) == (robin.who, "level-see")
    # Two want to come in, and the first gives up: whoever is about to let them in lets in nobody.
    signed("owner", "ts:7", "sam@example.com", "Sam")
    one, two = signed("ts:8", "alex@example.com", "Alex"), signed("ts:9", "kim@example.com", "Kim")
    row = wait_for(lambda: ids().get(f"in-{one}"), "the first of them")
    x, y = row["x"] + 10, row["y"] + 10
    s.cmd("move", 1, x, y)
    s.cmd("person", one, "forget")
    wait_for(lambda: ids().get(f"in-{two}", {}).get("y") == row["y"], "the other to be in that place")
    s.cmd("button", 1, "left")
    assert people()["Kim"]["entry"] == "asked"
    time.sleep(0.6)
    s.cmd("button", 1, "left")
    assert people()["Kim"]["entry"] == "in"
    s.alive()


def test_the_table_of_qooers_keeps_its_headings(s):
    """With more names than there is room for, what each column is stays in sight."""
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    for n in range(14):
        s.cmd("person", "new", text=f"Guest {n}")
    c = alex.cursor
    for size in ("390x750", "750x330", "1000x700"):
        s.cmd("audience", alex.id, "size", size)
        s.cmd("sheet", c, "qooers", "table")
        ids = lambda: {r["id"]: r for r in sheet(s, c)["rows"] if r["id"]}
        was = ids()
        for _ in range(12):
            alex.cmd("key", "Page_Down")
        now = ids()
        page = sheet(s, c)
        assert now["column-1"]["visible"] and now["column-1"]["y"] == was["column-1"]["y"] >= page["y"] + 40, size
        assert ("after" in now) == (size != "1000x700") and now.get("after", {"visible": True})["visible"], size
        assert now["cell-0-1"]["visible"] and now["cell-0-1"]["y"] > now["column-1"]["y"] and not now[f"row-{alex.who}"]["visible"], size
        # What is out of sight under them is not pressed through them.
        s.cmd("click", c, now["column-1"]["x"] + 5, now["column-1"]["y"] + 5)
        assert "pick-title" not in ids(), size


def test_invite_escape(s):
    """Escape returns to the Invite button, also with a filter on the list."""
    for i in range(12):
        s.cmd("person", "new", text=f"Person {i}")
    phone = Own(s, "Alex", "390x844")
    s.cmd("person", phone.who, "admin", "on")
    for c in (1, phone.cursor):
        for find in ("", "Person"):
            qooers(s, cursor=c)
            if find:
                s.type(c, find)
            click_row(s, "invite", c)
            assert sheet_row(s, "step-1", c)
            s.cmd("key", c, "Escape")
            back = sheet(s, c)
            assert back and back["at"] == "invite", back
            assert sheet_row(s, "invite", c)["visible"]
            if find:
                assert sheet_row(s, "find", c)["label"] == find
                s.cmd("key", c, "Escape")
            s.cmd("key", c, "Escape")
            assert not sheet(s, c)


def test_inviting_somebody(s):
    """How somebody else comes in is said in three steps, with the address if whoever
    opened that has said so: qoo itself does not know of it."""
    ids = lambda: {r["id"]: r for r in sheet(s)["rows"] if r["id"]}
    qooers(s)
    click_row(s, "invite")
    assert {"step-1", "step-2", "step-3"} <= set(ids()) and "address" not in ids() and "copy" not in ids()
    assert "the link you use" in ids()["step-1"]["label"]
    assert "called" in ids()["step-2"]["label"]  # (nobody signs in here)
    for wrong in ("ftp://desk/", "desk:6082", "javascript:alert(1)", "http://" + "x" * 250, "http://d\u202eesk/"):
        assert not s.q.cmd("address", wrong)["ok"], wrong
    assert s.cmd("address", "http://desk.example:6082/")["address"] == "http://desk.example:6082/"
    share, agent = lend(s, "helper")
    assert not agent.cmd("address")["ok"] and not agent.cmd("address", "http://elsewhere.example/")["ok"]
    assert s.cmd("address")["address"] == "http://desk.example:6082/"
    wait_for(lambda: ids().get("address", {}).get("value") == "http://desk.example:6082/", "the address")
    click_row(s, "copy")
    assert s.cmd("clip", 1)["text"] == "http://desk.example:6082/" and "Copied" in ids()["copy"]["label"]
    s.cmd("address", "http://other.example:6082/")  # (then that is not what was copied)
    wait_for(lambda: ids()["address"]["value"] == "http://other.example:6082/" and ids()["copy"]["label"] == "Copy it", "the new one")
    # (Who has signed in once does not say that they do now: whoever opened it does.)
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    s.cmd("sheet", 1, "qooers")
    click_row(s, "invite")
    assert "called" in ids()["step-2"]["label"]
    long = "https://a-machine-with-a-long-name.tail0123456.ts.net:6082/"
    assert s.cmd("address", long, "signin")["signin"] is True
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("sheet", alex.cursor, "qooers")
    click_row(s, "invite", alex.cursor)
    row = sheet_row(s, "address", alex.cursor)
    assert row["value"] == long and row["height"] > 1.5 * ids()["address"]["height"], row
    click_row(s, "copy", alex.cursor)
    assert s.cmd("clip", alex.cursor)["text"] == long
    wait_for(lambda: "Tailscale" in ids()["step-2"]["label"], "how it is now")
    assert "Tailscale" in ids()["step-2"]["label"] and "let them in" in ids()["step-3"]["label"]
    s.cmd("set", "people.new", "in")
    wait_for(lambda: "at once" in ids()["step-3"]["label"], "that nobody is asked")
    assert s.cmd("address", "none")["address"] == ""
    wait_for(lambda: not {"address", "copy"} & set(ids()), "the link to disappear from the open invitation")
    assert "step-1" in ids()
    click_row(s, "invite")
    assert "step-1" not in ids()
    s.alive()


def test_permissions_on_a_small_screen(s):
    """A phone has the list of qooers first, and somebody's page after it. What
    they may do is chosen with a finger or with the keys, also in the menu."""
    robin = s.cmd("person", "new", text="Robin")["person"]["id"]
    alex = Own(s, "Alex", "390x750")
    s.cmd("person", alex.who, "admin", "on")
    c = alex.cursor
    of = lambda: next(p for p in s.cmd("people")["people"] if p["id"] == robin)
    level = lambda: of()["level"]
    s.cmd("sheet", c, "qooers")
    page = sheet(s, c)
    assert page["alone"] and 0 <= page["x"] and page["x"] + page["width"] <= 390 and page["y"] + page["height"] <= 750, page
    assert not [r for r in page["rows"] if r["id"].startswith("level-")]
    click_row(s, f"person-{robin}", c)
    for name in CAN:
        row = row_in_view(s, f"level-{name}", c)
        assert row["height"] >= 48 and row["width"] >= 140 and row["value"], row
    for name in ("nothing", "box", "see", "own", "use", "all"):
        switch(s, "level-", name, c)
        assert (level(), of()["opens"]) == ("see" if name == "own" else name, name in ("own", "use", "all"))
    # Back, and out: with what is on the page, or with Escape.
    click_row(s, "back", c)
    assert sheet_row(s, f"person-{robin}", c)["visible"] and "level-see" not in [r["id"] for r in sheet(s, c)["rows"]]
    click_row(s, f"person-{robin}", c)
    alex.cmd("key", "Escape")
    assert sheet_row(s, f"person-{robin}", c)["visible"]
    click_row(s, "close", c)
    wait_for(lambda: not sheet(s, c), "it to close")
    # With the keys alone.
    alex.cmd("move", 5, 745)
    s.cmd("sheet", c, "qooers")
    for _ in range(20):
        if sheet(s, c)["at"] == f"person-{robin}":
            break
        alex.cmd("key", "Tab")
    alex.cmd("key", "Return")
    assert sheet(s, c)["at"] == "level-see"
    alex.cmd("key", "Down")
    assert sheet(s, c)["at"] == "level-move" and sheet_row(s, "level-move", c)["visible"]
    alex.cmd("key", "Return")
    assert chosen_of(s, "level-", c) == may("use+close") and sheet(s, c)["at"] == "level-move"
    s.cmd("person", robin, "level", "all")
    # On a phone on its side too, and with a little more room.
    s.cmd("audience", alex.id, "size", "750x330")
    for tab in ("people", "table", "new"):
        s.cmd("sheet", c, "qooers", tab)
        page = sheet(s, c)
        assert 0 <= page["x"] and page["x"] + page["width"] <= 750 and page["y"] + page["height"] <= 330, page
        for row in page["rows"]:
            assert page["x"] <= row["x"] and row["x"] + row["width"] <= page["x"] + page["width"], row
    # Switches that need more than the screen: down to their end.
    s.cmd("sheet", c, "qooers", robin)
    click_row(s, "desk-1", c)
    page = sheet(s, c)
    alex.cmd("key", "Page_Down")
    row = sheet_row(s, "pick-box", c)
    assert row["visible"] and row["y"] + row["height"] <= page["y"] + page["height"], row
    switch(s, "pick-", "see", c)
    alex.cmd("key", "Escape")
    assert sheet_row(s, "desk-1", c)["label"] == "Look only"
    s.cmd("person", robin, "desktop", screen_name(s), 1, "default")
    s.cmd("audience", alex.id, "size", "390x750")
    s.cmd("sheet", c, "qooers", robin)
    click_row(s, "more", c)
    menu = wait_for(lambda: (lambda m: m if m and m["title"] == "Robin" else None)(sheet(s, alex.cursor)), "their menu")
    assert "cells" not in sheet_row(s, "level", alex.cursor)
    click_row(s, "level", alex.cursor)
    click_row(s, "permission-back", alex.cursor)
    assert sheet(s, alex.cursor)["title"] == "Robin" and level() == "all"
    s.cmd("sheet", alex.cursor, "settings", "qooers")  # (and that closes without a key)
    page = sheet(s, alex.cursor)
    alex.cmd("click", page["x"] + page["width"] - 40, page["y"] + 22)
    wait_for(lambda: not sheet(s, alex.cursor), "Settings to close")
    assert menu["x"] >= 0 and menu["x"] + menu["width"] <= 390 and menu["y"] + menu["height"] <= 750, menu
    assert level() == "all"
    # An unavailable choice gives its reason, even on the smallest width.
    s.cmd("audience", alex.id, "size", "320x600")
    share, watcher = lend(s, "watcher", how="new-view")
    s.cmd("sheet", alex.cursor, "person", person(s, share["cursor"]))
    click_row(s, "level", alex.cursor)
    for action in ("move", "type", "close", "open"):
        option = sheet_row(s, f"permission-{action}", alex.cursor)
        assert not option["enabled"] and "look only" in option["value"], option
    alex.cmd("move", 5, 595)
    ids = [r["id"] for r in sheet(s, alex.cursor)["rows"]]
    for _ in range(4):
        if sheet(s, alex.cursor)["selected"] == ids.index("permission-see"):
            break
        alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    alex.cmd("key", "Down")
    assert sheet(s, alex.cursor)["selected"] == 0  # (past what cannot be switched: the box, and Back)
    alex.cmd("key", "Return")
    # Demotion between opening the list and choosing prevents a change.
    s.cmd("sheet", alex.cursor, "person", robin)
    click_row(s, "level", alex.cursor)
    option = row_in_view(s, "permission-see", alex.cursor)
    s.cmd("person", alex.who, "admin", "off")
    alex.cmd("click", option["x"] + 24, option["y"] + 20)
    assert level() == "all"
    s.alive()


def test_kept_to_a_desktop_and_let_go(s):
    """What was said of somebody on one desktop is so again after they were kept
    to another for a while, and also if qoo was started anew meanwhile. That
    they were not to be on one at all is so again too."""
    out = screen_name(s)
    alex = Own(s, "Alex")
    rows = lambda: [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4)]
    said = lambda: s.cmd("settings")["settings"][f"desktop_access.{out}"]
    kept = lambda: s.cmd("settings")["settings"].get("kept")
    # (That is what there was when qoo was started: see the settings below.)
    s.cmd("sheet", 1, "person", alex.who)
    assert rows() == ["all", "nothing", "nothing", "nothing"]
    click_row(s, "all")
    assert rows() == ["all", "see", "nothing", "all"] and kept() is None
    assert said() == "|n:Alex=see|n:Alex=nothing|"
    # One that is simply closed to them is not something to be let go of here.
    assert "all" not in {r["id"] for r in sheet(s)["rows"]}
    click_row(s, "only")
    assert rows() == ["all", "nothing", "nothing", "nothing"]
    assert (kept(), said()) == (f"n:Alex={out}:1", "|n:Alex=see|n:Alex=nothing|"), (kept(), said())
    row = sheet_row(s, "only")  # (it is so, and is not to be done twice)
    assert row["label"].startswith("Kept to") and not row["enabled"], row
    s.cmd("desktop-add", out)  # (nor are they let onto a new one)
    s.cmd("sheet", 1, "person", alex.who)
    assert sheet_row(s, "desk-5")["pick"] == "nothing" and "for now" in sheet_row(s, "desk-5")["value"]
    told = qooers(s, alex.who)
    assert "kept there" in told[f"person-{alex.who}"]["value"], told
    chips = [told[f"desk-{n}"]["label"] for n in range(1, 6)]
    assert chips == ["Everything", "Kept off", "Kept off", "Kept off", "Kept off"], chips
    assert [told[f"why-{n}"]["label"] for n in (1, 2)] == ["as above", "for now"], told
    s.cmd("sheet", 1, "person", alex.who)
    pick(s, "desk-4", "use")  # (said meanwhile: so it is, at once, and after)
    assert rows() == ["all", "nothing", "nothing", "use"] and kept() == f"n:Alex={out}:1+4", kept()
    # What is said of one by its cursor does not undo what they may do there.
    s.cmd("desktop-open", out, 2, alex.cursor, "on")
    s.cmd("sheet", 1, "person", alex.who)
    assert rows() == ["all", "see", "nothing", "use"], rows()
    # With one put in before it, and one taken away, it is still the same ones.
    s.cmd("desktop-remove", out, 1)
    s.cmd("sheet", 1, "person", alex.who)
    assert kept() == f"n:Alex={out}:1+3" and rows() == ["see", "nothing", "use", "nothing"], (kept(), rows())
    s.cmd("desktop-add", out, 1)
    s.cmd("sheet", 1, "person", alex.who)
    assert kept() == f"n:Alex={out}:1+4" and rows() == ["see", "nothing", "nothing", "use"], (kept(), rows())
    click_row(s, "all")
    assert rows() == ["see", "all", "nothing", "use"] and kept() is None
    s.alive()


test_kept_to_a_desktop_and_let_go.settings = (
    "desktops.HEADLESS-1=|||\ndesktop_access.HEADLESS-1=|n:Alex=see|n:Alex=nothing|\n"
    "kept=n:Alex=HEADLESS-1:1|n:Nobody=HEADLESS-1:2|broken|n:Alex\nperson.1=Alex|all|#102030\n")


def test_kept_to_a_desktop_whatever_comes(s):
    """Kept to a desktop is off all others: also when they were not here as one
    was added, or a screen was; and let go of is let go of on all of them, also
    of a screen that is not here just then."""
    out = screen_name(s)
    other = s.cmd("output-add", "1280x720", "SIDE")["name"]
    alex = Own(s, "Alex")
    level = lambda screen, n: (s.cmd("sheet", 1, "person", alex.who), sheet_row(
        s, f"desk-{n}" if screen == out else f"desk-{screen}-{n}")["pick"])[1]
    s.cmd("person", alex.who, "desktop", other, 2, "see")
    # Only one desktop on the screen it is of: nothing is closed there yet.
    for _ in range(3):
        s.cmd("desktop-remove", out, 2)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    s.cmd("desktop-add", out)
    assert (level(out, 1), level(out, 2), level(other, 1), level(other, 2)) == \
        ("use+move", "nothing", "nothing", "nothing")
    # They go, a third screen comes, and so do they.
    s.cmd("audience", alex.id, "end")
    third = s.cmd("output-add", "800x600", "THIRD")["name"]
    alex = Own(s, "Alex")
    assert level(third, 1) == "nothing" and level(out, 2) == "nothing"
    assert alex.now()["desktop"] == 1 and s.q.cmd("desktop", alex.cursor, 2)["ok"] is False
    # Let go of while the other one is not here: so it is there too, after.
    s.cmd("output-remove", other)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    s.cmd("output-add", "1280x720", "SIDE")
    assert [level(other, n) for n in (1, 2, 3)] == ["use+move", "see", "use+move"]
    assert "all" not in {r["id"] for r in sheet(s)["rows"]}
    # The one they are kept to is taken away: they wait, and are let onto no other.
    s.cmd("person", alex.who, "desktop", other, 2, "default")
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "only")
    s.cmd("desktop-remove", out, 1)
    assert alex.now()["waiting"], alex.now()
    assert s.cmd("settings")["settings"]["kept"] == f"n:Alex={out}:0"
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert not alex.now()["waiting"], alex.now()
    s.alive()


def test_kept_by_settings_that_are_damaged(s):
    """What cannot be read of where somebody is being kept to lets them onto no
    more than what can: they wait, and are let go of like anybody else."""
    kept = {p["name"]: p["kept"] for p in s.cmd("people")["people"]}
    nowhere = {"?": []}
    assert kept == {"1": None, "Alex": nowhere, "Kim": {"HEADLESS-1": [2]}, "Robin": nowhere, "Sam": nowhere,
                    "Jo": None}, kept
    alex, kim = Own(s, "Alex"), Own(s, "Kim")
    assert alex.now()["waiting"] and not kim.now()["waiting"] and kim.now()["desktop"] == 2
    s.cmd("desktop-add", "HEADLESS-1")  # (it is written anew, and is the same when read again)
    assert "n:Alex=?:0" in s.cmd("settings")["settings"]["kept"].split("|")
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert not alex.now()["waiting"] and s.cmd("desktop", alex.cursor, 3)["ok"]
    assert "Alex" not in s.cmd("settings")["settings"]["kept"]
    s.alive()


test_kept_by_settings_that_are_damaged.settings = (
    "kept=n:Alex=HEADLESS-1|n:Kim=HEADLESS-1:1x+2+99+-3|c:2x=HEADLESS-1:1|n:Robin=|n:Sam|n:Nobody=X:1|=|\n"
    "person.1=Alex|all|#102030\nperson.2=Kim|all|#102030\nperson.3=Robin|all|#102030\n"
    "person.4=Sam|all|#102030\nperson.5=Jo|all|#102030\n")


def test_an_agent_that_is_off_a_desktop(s):
    """One that is off a desktop for good is not let onto a new one, also if it was
    being kept to another when that came. And it can be off all but the one on the
    screen it is fenced to, but not off that."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    who = person(s, lent)
    s.cmd("person", who, "desktop", out, 2, "nothing")
    s.cmd("sheet", 1, "person", who)
    click_row(s, "only")
    s.cmd("desktop-add", out)
    s.cmd("sheet", 1, "person", who)
    click_row(s, "all")
    assert [sheet_row(s, f"desk-{n}")["pick"] for n in (1, 2, 3, 4, 5)] == \
        ["all", "nothing", "all", "all", "nothing"]
    # A screen that is plugged in then: it has not got the run of that either.
    third = s.cmd("output-add", "800x600")["name"]
    closed = lambda screen: next(x for x in s.cmd("desktops")["screens"] if x["output"] == screen)["closed"]
    assert closed(third) == [[], [lent], [lent], [lent]] and closed(other) == [[]] * 4, closed(third)
    s.cmd("output-remove", third)
    # Fenced to the one screen: what is left on the other does not count, and what
    # is closed there is not its last.
    s.cmd("share-screen", share["id"], out)
    for n in (3, 4):
        s.cmd("person", who, "desktop", out, n, "nothing")
    assert s.q.cmd("person", who, "desktop", out, 1, "nothing")["ok"] is False
    for n in (1, 2, 3, 4):
        assert s.q.cmd("person", who, "desktop", other, n, "nothing")["ok"], n
    # A screen that is off is no place to be left with; one's own desktop is.
    alex = Own(s, "Alex")
    s.cmd("output", other, "off")
    for n in (2, 3, 4, 5, 1):
        assert alex.now()["output"] == out, n
        s.cmd("person", alex.who, "desktop", out, n, "nothing")
    assert alex.now()["home"] == alex.who
    s.cmd("output", other, "on")
    # Lent to the desktop that each screen shows: so it is on one that comes after.
    s.cmd("unshare", share["id"])
    s.cmd("set", "agent.desktop", text="on")
    s.cmd("share", "ask", "Bridge")
    answer(s, 1, wait_for(lambda: [n for n in s.notifications() if n["summary"].startswith("Lend a")], "it")[0])
    lent = s.cmd("share", "asked")["request"]["share"]["cursor"]
    fourth = s.cmd("output-add", "800x600")["name"]
    for screen in (other, fourth):
        assert closed(screen) == [[], [lent], [lent], [lent]], (screen, closed(screen))
    s.alive()


def test_whoever_is_known_is_not_forgotten_for_another(s):
    """With as many known by name as there can be, somebody new takes the place of
    one of whom nothing was said: not of one who is off a desktop, or kept to
    one, of a screen that is not here just now."""
    names = lambda: {p["name"] for p in s.cmd("people")["people"]}
    access = s.cmd("settings")["settings"]["desktop_access.HDMI-A-1"]
    for n in range(72):
        s.cmd("person", "new", text=f"New {n}")
    assert {"Robin", "Kim"} <= names() and len([n for n in names() if n != "1"]) == 64, names()
    settings = s.cmd("settings")["settings"]
    assert settings["desktop_access.HDMI-A-1"] == access and settings["kept"] == "n:Kim=HDMI-A-1:2"
    robin = Own(s, "Robin")
    s.cmd("output-add", "1280x720", "HDMI-A-1")
    s.cmd("sheet", 1, "person", robin.who)
    assert sheet_row(s, "desk-HDMI-A-1-1")["pick"] == "nothing"
    s.alive()


test_whoever_is_known_is_not_forgotten_for_another.settings = (
    "desktop_access.HDMI-A-1=n:Robin=nothing|||\nkept=n:Kim=HDMI-A-1:2\n"
    "person.1=Robin|all|#102030\nperson.2=Kim|all|#102030\n")


def test_kept_to_a_desktop_of_one_screen(s):
    """With two screens, whoever is kept to a desktop is off those of the other
    as well, a person like an agent; and after it on all of them again."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    s.cmd("person", alex.who, "desktop", other, 2, "nothing")
    screens = lambda who: [[row["pick"] for row in sheet(s)["rows"] if row["id"].startswith(start) and
                            row["id"].count("-") == start.count("-")]
                           for start in ("desk-", f"desk-{other}-")]
    s.cmd("sheet", 1, "person", alex.who)
    assert screens(alex) == [["use+move"] * 4, ["use+move", "nothing", "use+move", "use+move"]], screens(alex)
    click_row(s, "only")
    assert screens(alex) == [["use+move"] + ["nothing"] * 3, ["nothing"] * 4], screens(alex)
    third = s.cmd("output-add", "800x600")["name"]  # (nor on one that comes meanwhile)
    s.cmd("sheet", 1, "person", alex.who)
    assert sheet_row(s, f"desk-{third}-1")["pick"] == "nothing"
    s.cmd("output-remove", third)
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "all")
    assert screens(alex) == [["use+move"] * 4, ["use+move", "nothing", "use+move", "use+move"]], screens(alex)
    # An agent is kept to the screen for it, and no longer than that. If it was
    # lent one screen to begin with, it is still that one.
    for screen in (None, out):
        if screen:
            s.cmd("share-screen", share["id"], screen)
        s.cmd("sheet", 1, "person", person(s, lent))
        click_row(s, "only")
        assert s.cmd("shares")["shares"][-1]["screen"] == out
        assert not agent.cmd("move", lent, 1600 + 300, 300)["ok"] or s.cursors()[lent]["output"] == out
        click_row(s, "all")
        assert s.cmd("shares")["shares"][-1]["screen"] == screen, s.cmd("shares")
    s.cmd("share-screen", share["id"], "any")
    assert agent.cmd("move", lent, 1600 + 300, 300)["ok"] and s.cursors()[lent]["output"] == other
    s.alive()


def test_onto_a_desktop_of_another_screen(s):
    """The one desktop that is left to somebody is on another screen: that is
    where they are then, whether it is showing there or not. And with a screen of
    their own they can go to where somebody else is, wherever that may be."""
    out, other = screen_name(s), s.cmd("output-add", "1280x720")["name"]
    alex = Own(s, "Alex")
    share, agent = lend(s, "windows=all", "claude")
    lent = share["cursor"]
    where = lambda cursor: (s.cursors()[cursor]["output"], s.cursors()[cursor]["desktop"])
    for cursor in (alex.cursor, lent):
        for showing in (1, 2):
            assert where(cursor)[0] == out
            who = person(s, cursor)
            s.cmd("person", who, "desktop", other, 1, "use")
            s.cmd("move", 1, 1600 + 300, 300)
            s.cmd("desktop", 1, showing)
            s.cmd("person", who, "level", "nothing")
            assert where(cursor) == (other, 1), (cursor, showing, s.cursors()[cursor])
            if cursor == alex.cursor:
                told = alex.now()
                assert (told["output"], told["desktop"], told["waiting"]) == (other, 1, False), told
            # And back.
            s.cmd("person", who, "desktop", out, 3, "use")
            s.cmd("person", who, "desktop", other, 1, "nothing")
            assert where(cursor) == (out, 3), s.cursors()[cursor]
            s.cmd("person", who, "level", "all")
            for screen, desktop in ((out, 3), (other, 1)):
                s.cmd("person", who, "desktop", screen, desktop, "default")
    # In the menu of somebody at another desktop: to where they are.
    s.cmd("person", alex.who, "admin", "on")
    s.cmd("move", 1, 1600 + 300, 300)
    s.cmd("desktop", 1, 2)
    s.cmd("sheet", alex.cursor, "qooer", 1)
    click_row(s, "go", alex.cursor)
    assert where(alex.cursor) == (other, 2) and s.cmd("desktops")["screens"][0]["current"] == 1
    s.cmd("sheet", alex.cursor, "qooer", 1)
    assert "go" not in {r["id"] for r in sheet(s, alex.cursor)["rows"]}
    s.cmd("sheet", alex.cursor, "close")
    # And by a press of their name; not if they are there, or may not go. Nobody else moves.
    tip = lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)["text"]
    s.cmd("desktop", 1, 3)
    alex.cmd("move", *alex.item("cursor", 1))
    assert "Click to go there" in tip()
    alex.cmd("click", *alex.item("cursor", 1))
    assert where(alex.cursor) == (other, 3) == where(1) and "Click to go" not in tip()
    alex.cmd("click", *alex.item("cursor", 1))
    assert where(alex.cursor) == (other, 3)
    s.cmd("person", alex.who, "admin", "off")
    s.cmd("person", alex.who, "desktop", other, 2, "nothing")
    s.cmd("desktop", 1, 2)
    alex.cmd("move", 600, 400)
    if ("cursor", 1) in {(i["kind"], i["id"]) for i in s.cmd("panel", alex.cursor)["items"]}:
        alex.cmd("click", *alex.item("cursor", 1))
        assert "Click to go" not in tip()
    assert where(alex.cursor) == (other, 3) and where(1) == (other, 2)
    # An agent: to where it is, but an admin stops it with that.
    paused = lambda: next(x["paused"] for x in s.cmd("shares")["shares"] if x["cursor"] == lent)
    s.cmd("person", person(s, lent), "desktop", out, 3, "use")
    s.cmd("person", person(s, lent), "level", "nothing")
    assert where(lent) == (out, 3)
    alex.cmd("click", *alex.item("cursor", lent))
    assert where(alex.cursor) == (out, 3) and not paused()
    s.cmd("person", alex.who, "admin", "on")
    alex.cmd("click", *alex.item("desktop", 1))
    alex.cmd("click", *alex.item("cursor", lent))
    assert where(alex.cursor) == (out, 1) and paused()
    s.alive()


def test_what_somebody_is_called(s):
    """Another colour leaves a name as it is, however long; and with another
    name they may do what they might before, now and the next time, and on a
    screen that is not here just now."""
    long = "Alexandra of the third floor in the sky"  # (39: as long as can be)
    settings = lambda: s.cmd("settings")["settings"]
    out = screen_name(s)
    for name in (long, "Guest @ Design"):
        one = Own(s, name)
        s.cmd("person", one.who, "desktop", out, 2, "nothing")
        s.cmd("cursor-color", one.cursor, "#123456")
        told = next(p for p in s.cmd("people")["people"] if p["id"] == one.who)
        assert (told["name"], told["color"], s.cursors()[one.cursor]["name"]) == (name, "#123456", name), told
        assert name in {v.split("|")[0] for k, v in settings().items() if k.startswith("person.")}, settings()
        assert f"n:{name}=nothing" in settings()[f"desktop_access.{out}"]
        s.cmd("cursor-name", one.cursor, text=name[:5] + " B")
        assert f"n:{name[:5]} B=nothing" in settings()[f"desktop_access.{out}"], settings()
        assert name not in settings()[f"desktop_access.{out}"]
    robin = Own(s, "Robin")
    s.cmd("cursor-name", robin.cursor, text="Kim")
    away = settings()["desktop_access.HDMI-A-1"]
    assert away == "n:Kim=nothing,n:Robin B=use|*=see|n:Kim=use|", away
    assert settings()["kept"] == "n:Kim=HEADLESS-1:1,HDMI-A-1:2+3"
    s.cmd("audience", robin.id, "end")
    s.cmd("sheet", 1, "person", robin.who)
    click_row(s, "forget")
    click_row(s, "confirm")
    assert settings()["desktop_access.HDMI-A-1"] == "n:Robin B=use|*=see||", settings()
    assert "kept" not in settings()
    s.alive()


test_what_somebody_is_called.settings = (
    "desktop_access.HDMI-A-1=n:Robin=nothing,n:Robin B=use|*=see|n:Robin=use|\n"
    "kept=n:Robin=HEADLESS-1:1,HDMI-A-1:2+3\n"
    "person.1=Robin|all|#102030\nperson.2=Robin B|all|#102030\n")


def test_two_active_installs(s):
    """End one loan, lend there again, and quit with both installs in use."""
    adapter = os.path.join(s.dir, "adapter")
    events = adapter + ".log"
    with open(adapter, "w") as f:
        f.write(f"""#!{sys.executable}
import os, runpy, sys, time
print("Choose a task on x\\n  1  demo/main\\n  2  other/side\\nTask number (Enter to cancel) ", end="", flush=True)
task = {{"1": "demo/main", "2": "other/side"}}[input().strip()]
q = runpy.run_path({os.path.join(ROOT, "tools", "qooctl")!r})["Qoo"]()
share = q.cmd("share", "ask", task)["request"]["share"]
assert q.cmd("as", share["token"])["ok"]
assert q.cmd("bind")["ok"]
with open({events!r}, "a") as f:
    print(sys.argv[sys.argv.index("-server") + 1], task, os.getpid(), share["id"], file=f)
while q.cmd("me")["ok"]:
    time.sleep(.05)
""")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)

    def start(install, task):
        before = len(read(events).splitlines())
        s.cmd("sheet", 1, "settings", "agents")
        click_row(s, f"lend-{install}")
        click_row(s, f"task-{task}")
        click_row(s, "lend-go")
        wait_for(lambda: len(read(events).splitlines()) > before, "the new loan")
        url, chosen, pid, loan = read(events).splitlines()[-1].split()
        assert url == ("http://127.0.0.1:1", "https://studio.example")[install - 1]
        assert chosen == ("demo/main", "other/side")[task - 1]
        return int(pid), int(loan)

    running = lambda pid: os.path.exists(f"/proc/{pid}")
    loans = lambda: {item["id"] for item in s.cmd("shares")["shares"]}
    first, a = start(1, 1)
    second, b = start(2, 2)
    assert first != second and loans() == {a, b}
    s.cmd("unshare", a)
    wait_for(lambda: not running(first), "the first adapter to end")
    assert running(second) and loans() == {b}
    third, c = start(1, 2)
    assert running(second) and running(third) and loans() == {b, c}
    s.cmd("quit")
    assert s.proc.wait(timeout=5) == 0
    wait_for(lambda: not running(second) and not running(third), "both adapters to exit")


test_two_active_installs.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_two_lend_at_once(s):
    """Two admins have the page for lending open. What the one was choosing is
    not the other's; and when one of them leaves, the other's goes on."""
    adapter = os.path.join(s.dir, "adapter")
    with open(adapter, "w") as f:
        f.write(f"#!/bin/sh\necho $$ >> {s.dir}/started\n"
                "printf 'Choose a task on x\\n  1  demo/main\\nTask number (Enter to cancel) '\nread line\n")
    os.chmod(adapter, 0o755)
    s.cmd("set", "agent.command", text=adapter)
    alex = Own(s, "Alex")
    s.cmd("person", alex.who, "admin", "on")
    running = lambda: [p for p in read(os.path.join(s.dir, "started")).split() if os.path.exists(f"/proc/{p}")]
    s.cmd("desktop-name", screen_name(s), 3, "Design")
    s.cmd("sheet", 1, "settings", "agents")
    click_row(s, "lend-1")
    sheet_row(s, "task-1")
    s.cmd("sheet", alex.cursor, "settings", "agents")
    row = sheet_row(s, "lend-1", alex.cursor)
    assert not row["enabled"] and row["label"].startswith("1 is lending"), row
    click_row(s, "lend-2", alex.cursor)
    sheet_row(s, "task-1", alex.cursor)
    assert len(running()) == 2, running()
    s.cmd("sheet", alex.cursor, "close")
    wait_for(lambda: len(running()) == 1, "the other's to be put down")
    click_row(s, "task-1")
    assert sheet_row(s, "lend-go")["enabled"]
    s.cmd("sheet", 1, "close")
    wait_for(lambda: not running(), "both to be put down")
    # Asked for from a desktop, it is that one that is offered: also after the
    # other choice was looked at.
    s.cmd("sheet", 1, "desktop", screen_name(s), 3)
    click_row(s, "share")
    click_row(s, "lend-1")
    assert sheet_row(s, "lend-desktop")["pick"] == "Design"
    pick(s, "lend-desktop", "All of them")
    pick(s, "lend-desktop", "Design")
    assert sheet_row(s, "lend-desktop")["pick"] == "Design"
    click_row(s, "task-1")
    assert "on Design on " + screen_name(s) + " only" in sheet_row(s, "lend-summary")["label"]
    go = row_in_view(s, "lend-go")
    assert go["enabled"] and sheet_row(s, "lend-summary")["visible"]
    s.cmd("desktop-remove", screen_name(s), 3)
    # Even before the periodic rebuild, the old button cannot lend more widely.
    s.cmd("click", 1, go["x"] + 15, go["y"] + 15)
    wait_for(lambda: not sheet_row(s, "lend-go")["enabled"], "the choice to go away")
    assert "desktop is gone" in sheet_row(s, "lend-summary")["label"]
    assert not sheet_row(s, "lend-keep")["enabled"]
    pick(s, "lend-desktop", "All of them")
    wait_for(lambda: sheet_row(s, "lend-go")["enabled"], "the tasks once more")
    assert "all desktops" in sheet_row(s, "lend-summary")["label"]
    s.cmd("sheet", 1, "close")
    s.alive()


test_two_lend_at_once.settings = (
    "installs=2\ninstall.1=Here|http://127.0.0.1:1||\ninstall.2=Studio|https://studio.example||\n")


def test_each_gets_their_own_answer(s):
    """scripts/qoo-door has one line to qoo for everybody. Somebody goes while
    theirs is being answered: the next one does not get that answer. And one who
    has stopped reading does not hold up the watch over whether they are there."""
    door = script("qoo-door")
    door.PING, door.SILENT = 0.1, 0.5
    path = os.path.join(s.dir, "door-test.sock")

    async def slow(reader, writer):
        while line := await reader.readline():
            await asyncio.sleep(0.05)
            writer.write(json.dumps({"to": line.decode().strip()}).encode() + b"\n")

    async def run():
        server = await asyncio.start_unix_server(slow, path)
        qoo = door.Qoo()
        await qoo.open(path)
        for n in range(5):
            gone = asyncio.ensure_future(qoo.cmd("first", n))
            await asyncio.sleep(0.01 * n)
            gone.cancel()
            assert (await qoo.cmd("second", n))["to"] == f"second {n}"

        # Who left, came back and has just left again has all the time there is:
        # the end of the first time does not count.
        screen = door.Screen({"id": 7, "socket": "", "width": 800, "height": 600, "dense": 1})
        here = types.SimpleNamespace(turn=asyncio.Lock(), screens={3: screen}, qoo=qoo)
        screen.left = 2
        await door.Door.gone(here, 3, screen, 1)
        assert here.screens == {3: screen}
        await door.Door.gone(here, 3, screen, 2)
        assert not here.screens

        # (A browser that never reads: much has been sent to it already.)
        async def deaf(reader, writer):
            await asyncio.sleep(30)
        other = await asyncio.start_unix_server(deaf, path + "2")
        reader, writer = await asyncio.open_unix_connection(path + "2")
        writer.write(bytes(4 * 1024 * 1024))
        await asyncio.wait_for(door.Door.watch(door.Web(reader, writer)), 5)
        writer.transport.abort()
        other.close()
        server.close()
    asyncio.run(run())


def test_waiting_for_a_desktop(s):
    """Nothing is open to somebody with a screen of their own: they are told so,
    see nothing and nobody, and it is there again as soon as something is. That
    goes for somebody who comes in like that, too."""
    out = screen_name(s)
    s.cmd("move", 1, 800, 450)
    red = red_terminal(s, 1)
    alex = Own(s, "Alex", "1600x900")
    spot = alex.spot("foot", 80, 250)
    assert near(alex.pixel(*spot), RED)
    s.cmd("person", alex.who, "window", red, "use")  # (nor what is open to them on one that is not)
    s.cmd("person", alex.who, "level", "nothing")
    dark = alex.pixel(*spot)
    assert not near(dark, RED) and not alex.see()["windows"]
    said = lambda one: len(set(one.picture().crop((400, 380, 1200, 520)).getdata()))
    assert said(alex) > 8  # (words are there)
    assert not [i for i in alex.cmd("panel")["items"] if i["kind"] in ("desktop", "window")]
    assert s.q.cmd("click", alex.cursor, *spot)["ok"] in (True, False)
    assert s.cursors()[alex.cursor]["focus"] is None
    # Locked, it says that; and then this again.
    s.cmd("audience", alex.id, "size", "700x500")
    s.cmd("audience", alex.id, "size", "1600x900")
    assert said(alex) > 8
    robin = Own(s, "Alex")  # (the same person, who comes back)
    assert robin.id == alex.id
    for n in range(1, 5):
        s.cmd("person", "everyone", "desktop", out, n, "nothing")
    kim = Own(s, "Kim", "1600x900")
    assert said(kim) > 8 and not kim.see()["windows"]
    assert s.q.cmd("spawn", kim.cursor, text="foot")["ok"] is False
    s.cmd("person", kim.who, "desktop", out, 1, "use")
    wait_for(lambda: near(kim.pixel(*spot), RED), "it to be there for one")
    assert not near(alex.pixel(*spot), RED)
    s.cmd("person", alex.who, "desktop", out, 2, "use")
    assert alex.desktop() == 2 and kim.desktop() == 1
    assert red in s.windows()
    s.alive()


# Both are kept to a monitor. Anybody else would still have an open desktop at home.
test_waiting_for_a_desktop.settings = ("person.1=Kim|all|#123456\nperson.2=Alex|all|#654321\n"
                                       "kept=n:Kim=HEADLESS-1:1|n:Alex=HEADLESS-1:1\n")


def test_a_name_that_can_be_kept(s):
    """People are known by their name, so it is one that is kept as it is, and is
    not that of somebody else."""
    alex, robin = Own(s, "Alex"), Own(s, "Robin")
    for name in ("Al,ex", "Al=ex", "Al|ex", 'Al"ex', "x" * 40, "\u00e9" * 20, "  "):
        assert s.q.cmd("audience", "new", "screen=800x600", text=name)["ok"] is False, name
    assert Own(s, "\u00e9" * 19).told["name"] == "\u00e9" * 19
    assert "somebody else" in s.q.cmd("cursor-name", alex.cursor, text="Robin")["error"]
    s.cmd("cursor-name", alex.cursor, text="Alex=all,n:Kim=all")
    names = {p["name"] for p in s.cmd("people")["people"]}
    assert "Robin" in names and not [n for n in names if set(n) & set(",=|")], names


def test_a_sharp_screen_of_ones_own(s):
    """A phone has three points where its page counts one. Somebody's screen can be
    as sharp as that: what is on it is where it was, as big as it was, with more to
    be seen of it. It is no matter of anybody else."""
    from PIL import Image, ImageChops
    s.cmd("move", 1, 800, 450)
    text = s.spawn_window(1, "foot -T text -o cursor.blink=no -W 100x24 sh -c 'cat /src/LICENSE | head -20; sleep 100'"
                          if os.path.exists("/src/LICENSE") else "foot -T text -W 100x24 sh -c 'seq 20; sleep 100'")["id"]
    s.cmd("move", 1, 20, 880)
    alex = Own(s, "Alex", "390x750")
    assert alex.told["dense"] == 1 and alex.picture().size == (390, 750)
    alex.cmd("move", 195, 400)
    main = Image.open(s.screenshot("before")).convert("RGB")
    pictures, told = {}, {}
    for dense in (1, 2, 3):
        s.cmd("audience", alex.id, "size", f"390x750@{dense}")
        alex.dense = dense
        now = alex.now()
        assert (now["width"], now["height"], now["dense"]) == (390, 750, dense), now
        alex.cmd("click", *alex.item("windows"))
        menu = sheet(s, alex.cursor)
        told[dense] = (alex.see()["windows"], s.cmd("panel", alex.cursor)["items"], menu["rows"], menu["x"], menu["y"])
        pictures[dense] = alex.picture()
        assert pictures[dense].size == (390 * dense, 750 * dense)
        s.cmd("sheet", alex.cursor, "close")
    assert told[1] == told[2] == told[3], told
    # Made as big as the largest, there is more in the sharper one: also in the bar
    # and the menu, which are drawn for it, and it is no other picture.
    most = lambda dense: pictures[dense].resize((1170, 2250), Image.BILINEAR).convert("L")
    def edges(dense, box):  # (squared: one that is blurred is as high, but not as steep)
        part = most(dense).crop(tuple(3 * v for v in box))
        return sum(v * v * n for n, v in ImageChops.difference(part, ImageChops.offset(part, 1, 0)).getcolors(256)) / \
            (part.width * part.height)
    row = told[1][2][0]
    w = told[1][0][0]
    for box in ((250, 4, 386, 30), (row["x"] + 26, row["y"], row["x"] + 120, row["y"] + 40),
                (round(w["x"]) + 2, round(w["y"]) + 10, round(w["x"]) + 80, round(w["y"]) + 60)):
        assert edges(1, box) * 1.3 < edges(2, box) < edges(3, box), (box, [edges(d, box) for d in (1, 2, 3)])
    small = [pictures[d].resize((39, 75), Image.BOX).convert("L") for d in (1, 2, 3)]
    assert all(max(ImageChops.difference(small[0], other).getextrema()) < 40 for other in small[1:])
    alex.cmd("move", 195, 400)
    assert not ImageChops.difference(main, Image.open(s.screenshot("after")).convert("RGB")).crop((0, 0, 1300, 860)).getbbox()
    # What is open while it gets another size is as sharp as if it were opened then.
    def as_sharp(what, opens, closes):
        got = []
        for first in (1, 3):
            s.cmd("audience", alex.id, "size", f"390x750@{first}")
            opens()
            time.sleep(0.3)
            pictures[first] = alex.picture()
            s.cmd("audience", alex.id, "size", "390x750@3")
            alex.cmd("move", 195, 700)
            got.append(wait_for(lambda: alex.picture(), "it").crop((0, 102, 1170, 1950)))
            closes()
        off = ImageChops.difference(*got).point(lambda v: 255 if v > 2 else 0).getbbox()
        assert not off, (what, off)
        assert edges(1, (30, 40, 360, 300)) * 1.3 < edges(3, (30, 40, 360, 300)), what

    away = lambda: s.cmd("sheet", alex.cursor, "close")
    as_sharp("a list", lambda: alex.cmd("click", *alex.item("windows")), away)
    as_sharp("Apps", lambda: alex.cmd("click", *alex.item("apps")), lambda: alex.cmd("key", "Escape"))
    # And so is what a button of the bar says of itself.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    said = {}
    for dense in (1, 3):
        s.cmd("audience", alex.id, "size", f"1000x700@{dense}")
        alex.dense = dense
        for what in (("desktop", 2), ("zoom",)):
            alex.cmd("move", 500, 600)
            alex.cmd("move", *alex.item(*what))
            wait_for(lambda: next(t for t in s.cmd("tips")["cursors"] if t["id"] == alex.cursor)["showing"], "the tip")
            time.sleep(0.2)
            x = min(max(alex.item(*what)[0], 86), 900)
            top = 198 if what == ("desktop", 2) else 42  # (below its picture)
            part = alex.picture().resize((3000, 2100), Image.BILINEAR).convert("L").crop(
                (3 * x - 240, 3 * top, 3 * x + 240, 3 * top + 42))
            said[what, dense] = sum(v * v * n for n, v in ImageChops.difference(
                part, ImageChops.offset(part, 1, 0)).getcolors(256))
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "off")
    s.cmd("audience", alex.id, "size", "390x750@3")
    for what in (("desktop", 2), ("zoom",)):
        assert 0 < said[what, 1] * 1.3 < said[what, 3], said
    # What they point at is what is there.
    Guest.port += 1
    s.helpers.append(subprocess.Popen(
        ["wayvnc", "-R", "-S", os.path.join(s.runtime, "own.ctl"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT))
    viewer = Vnc(Guest.port)
    assert (viewer.width, viewer.height) == (1170, 2250)
    x, y = alex.spot("text", 100, 100)
    viewer.click(3 * x + 1, 3 * y + 1)
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == text, "them to be in it")
    x, y = alex.item("desktops", 1)
    viewer.click(3 * x + 1, 3 * y + 1)
    wait_for(lambda: sheet(s, alex.cursor), "the list")
    viewer.close()
    # How sharp: up to three times, and no larger than any other.
    for wrong in ("390x750@0", "390x750@4", "390x750@", "390x750@2x", "390x750x2", "390x750@-1", "4000x2000@2"):
        assert not s.q.cmd("audience", alex.id, "size", wrong)["ok"], wrong
        assert not s.q.cmd("audience", "new", "screen=" + wrong, "Robin")["ok"], wrong
    assert alex.now()["dense"] == 3
    s.alive()


def test_how_many_there_are_is_not_told(s):
    """A window that is not there for somebody makes no difference in their bar: not in how
    many are listed or counted, nor at the name of its desktop."""
    from PIL import ImageChops
    s.cmd("move", 1, 300, 300)
    app = Told(s, 1)
    phone, wide = Own(s, "Ben", "390x700"), Own(s, "Ana", "1000x700")
    for n in range(9):
        app.new(f"w{n}")
    for one in (phone, wide):
        one.cmd("move", 200, 650)

    def bar(one):
        """(Without the clock.)"""
        time.sleep(0.3)
        p = one.picture()
        return p.crop((0, 0, p.width - (150 if one is wide else 60), 36 * one.dense))

    def told(one):
        return [(i["kind"], i["id"], i["x"], i["width"]) for i in s.cmd("panel", one.cursor)["items"] if i["kind"] != "clock"]
    before = {one: (bar(one), told(one), len(one.see()["windows"])) for one in (phone, wide)}
    assert any(i[0] == "windows" for i in before[phone][1]) and any(i[0] == "windows" for i in before[wide][1]), before
    hidden, other = app.new("hidden"), app.new("elsewhere")
    s.cmd("send", other, "desktop", 2)
    for w in (hidden, other):
        s.cmd("person", "everyone", "window", w, "nothing")
    for one in (phone, wide):
        picture, items, count = before[one]
        assert told(one) == items and len(one.see()["windows"]) == count
        assert not ImageChops.difference(picture, bar(one)).getbbox(), one.told
        s.cmd("person", one.who, "window", hidden, "see")  # (and this is how it would be)
        assert len(one.see()["windows"]) == count + 1
        assert ImageChops.difference(picture, bar(one)).getbbox(), "one more is not counted"
    s.alive()


def test_fit_the_whole_window(s):
    """On a monitor or a screen of one's own, keep the whole frame below
    the bar when it fits at three quarters or more. Back restores the view."""
    alex = Own(s, "Alex", "3384x1440", home=True)
    wait_for_home_size(s, alex.who, 3384, 1440)
    window = s.spawn_window(alex.cursor, "foot -T notes -w 1150x840 sleep 1000")["id"]
    s.cmd("place", window, 128, 150)
    desk = Desk(s)
    at_desk_visit(s, desk, alex.who)
    ben = Own(s, "Ben", "1920x1080", home=True)
    s.cmd("person", ben.who, "admin", "on")
    ben.cmd("desktop", "home", alex.who)

    def check(cursor, audience, width, height):
        def picture():
            view = s.cmd("audience", audience, "see")
            frame = next(w for w in view["windows"] if w.get("title") == "notes")
            return view["zoom"], tuple(frame[k] for k in ("x", "y", "width", "height"))

        before = picture()
        s.cmd("view", cursor, "near", window)
        zoom, (x, y, w, h) = picture()
        assert abs(zoom - min(1, (height - 34) / 864)) < .001, zoom
        assert abs(2 * x + w - width) <= 2 and abs(2 * y + h - height - 34) <= 2, picture()
        assert y >= 34 and y + h <= height
        s.cmd("view", cursor, "back")
        assert picture() == before

    inside = desk.visit()
    check(inside["id"], inside["own"]["audience"], 1920, 1080)
    for width, height in ((1920, 1080), (1280, 800), (1280, 682)):
        s.cmd("audience", ben.id, "size", f"{width}x{height}")
        check(ben.cursor, ben.id, width, height)


test_fit_the_whole_window.env = {"QOO_HEADLESS_SIZE": "1920x1080"}


def test_tab_at_home(s):
    """Mod+Tab switches between two windows on the phone's Home desktop."""
    phone = Own(s, "Pip", "390x844", home=True)
    app = Told(s, phone.cursor)
    first = app.new("Notes")
    second = app.new("Mail")
    assert s.cursors()[phone.cursor]["focus"] == second
    phone.cmd("key", "alt+Tab")
    assert s.cursors()[phone.cursor]["focus"] == first
    wait_for(lambda: phone.cmd("view")["near"] == first, "Notes to fit the phone")
    phone.cmd("key", "alt+Tab")
    assert s.cursors()[phone.cursor]["focus"] == second


def test_phone_back_home(s):
    """A fitted Home window comes back with them unless they chose a different zoom or lost it."""
    phone = Own(s, "Pip", "390x844", home=True)
    near = lambda: phone.cmd("view")["near"]
    whole = phone.see()["zoom"]
    notes = Told(s, phone.cursor)
    w = notes.new("Notes")
    fitted = phone.see()["zoom"]
    assert near() == w and fitted > whole
    tap(phone, "desktops", 1)
    click_row(s, "desktop-1", phone.cursor)
    assert not near() and where(s, phone) == (None, 1)
    tap(phone, "desktops", 1)
    click_row(s, "home-1", phone.cursor)
    assert near() == w and phone.see()["zoom"] == fitted
    phone.cmd("view", "back")
    phone.cmd("desktop", 1)
    phone.cmd("desktop", "home")
    assert not near() and phone.see()["zoom"] == whole
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    phone.cmd("view", "near", w)
    phone.cmd("desktop", 1)
    phone.cmd("view", "zoom", 2)
    phone.cmd("desktop", "home")
    assert not near() and phone.see()["zoom"] == whole
    other = Told(s, phone.cursor)
    mail = other.new("Mail")
    assert near() == mail
    phone.cmd("desktop", 1)
    other.do("hide", "Mail")
    phone.cmd("desktop", "home")
    assert not near() and phone.see()["zoom"] == whole and phone.spot("Notes")


def test_a_window_as_wide_as_a_phone(s):
    """A desktop on a phone is small. One window can be brought up to its width: only
    the picture of whoever wants that is another. And back it is as it was."""
    from PIL import Image, ImageChops
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, f"foot -T letter -o cursor.blink=no -w 700x420 sh -c 'stty -echo; cat > {typed}'")["id"]
    s.cmd("move", 1, 1300, 700)
    b = s.spawn_window(1, "foot -T other -o cursor.blink=no -w 500x300 sh -c 'stty -echo; cat > /dev/null'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex, robin = Own(s, "Alex", "390x750"), Own(s, "Robin", "1000x700")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    kinds = lambda one: [i["kind"] for i in s.cmd("panel", one.cursor)["items"]]
    assert "clock" in kinds(alex) and "near" not in kinds(alex) and near() == 0
    alex.cmd("move", *alex.spot("letter", 300, 200))
    alex.cmd("click", *alex.spot("letter", 300, 200))
    wait_for(lambda: "near" in kinds(alex) and "clock" not in kinds(alex), "the button")
    time.sleep(0.5)
    before, zoom, main = alex.see(), robin.see()["zoom"], Image.open(s.screenshot("before")).convert("RGB")
    frames = {n: (w["x"], w["y"], w["width"], w["height"]) for n, w in s.windows().items()}
    assert in_picture(alex, "letter")[2] < 200
    alex.cmd("click", *alex.item("near", a))
    assert near() == a
    x, y, w, h = in_picture(alex, "letter")
    assert abs(x) <= 1 and abs(w - 390) <= 2 and y > 34 and y + h < 750, (x, y, w, h)
    assert abs((y - 34) - (750 - y - h)) <= 2, (y, h)
    assert "near" in kinds(alex)
    # What they point at is what is there; and nothing of it is seen by others.
    alex.cmd("move", *alex.spot("letter", 100, 100))
    alex.cmd("click", *alex.spot("letter", 100, 100))
    s.cmd("type", alex.cursor, text="from a phone\n")
    expect_file(typed, "from a phone\n")
    assert frames == {n: (w["x"], w["y"], w["width"], w["height"]) for n, w in s.windows().items()}
    assert robin.see()["zoom"] == zoom and s.cmd("view", robin.cursor)["near"] == 0
    alex.cmd("move", *alex.item("near", a))
    # They are where they point, for the others too.
    alex.cmd("move", *alex.spot("letter", 350, 200))
    time.sleep(0.5)
    w = next(w for w in robin.see()["windows"] if w["title"] == "letter")
    z = robin.see()["zoom"]

    x, y = round(w["x"] + 350 * z), round(w["y"] + 200 * z)
    lit = lambda x, y: max(high for _, high in robin.picture().crop((x - 10, y - 10, x + 10, y + 10)).getextrema())
    assert lit(x, y) > 120 and lit(x - 120, y) < 60, (lit(x, y), lit(x - 120, y))
    # And back, just as it was.
    alex.cmd("click", *alex.item("near", a))
    assert near() == 0 and alex.see()["windows"] == before["windows"] and alex.see()["zoom"] == before["zoom"]
    alex.cmd("move", *alex.spot("letter", 300, 200))
    s.cmd("focus", alex.cursor, a)
    time.sleep(0.5)
    off = ImageChops.difference(main, Image.open(s.screenshot("after")).convert("RGB")).crop((0, 40, 1600, 860)).getbbox()
    assert not off, off
    # From the menu of a window too, on a screen of any size; and that is the one
    # they are in then.
    robin.cmd("move", *robin.spot("letter", 100, 12))
    s.cmd("focus", robin.cursor, a)
    s.cmd("sheet", robin.cursor, "window", b)
    click_row(s, "near", robin.cursor)
    assert s.cmd("view", robin.cursor)["near"] == b == s.cursors()[robin.cursor]["focus"], (s.cmd("view", robin.cursor), s.cursors()[robin.cursor], a, b)
    x, y, w, h = in_picture(robin, "other")
    assert robin.see()["zoom"] == 1 and abs(2 * x + w - 1000) <= 2
    assert abs(2 * y + h - 734) <= 2, (x, y, w, h)
    s.cmd("sheet", robin.cursor, "window", b)
    assert next(r for r in sheet(s, robin.cursor)["rows"] if r["id"] == "near")["label"].startswith("Back")
    click_row(s, "near", robin.cursor)
    assert s.cmd("view", robin.cursor)["near"] == 0
    # Where the desktop ends, it is darker beside it; that goes with it.
    x, y = s.windows()[b]["x"], s.windows()[b]["y"]
    s.cmd("drag", 1, x + 60, y + 12, 1360, y + 12)
    s.cmd("move", 1, 40, 880)
    robin.cmd("view", "near", b)
    x, y, w, h = in_picture(robin, "other")
    end = round(x + (1600 - s.windows()[b]["x"]) * robin.see()["zoom"])
    assert 500 < end < 990, end
    s.cmd("audience", robin.id, "size", "1000x900")
    robin.cmd("move", 10, 890)
    time.sleep(0.3)
    light = [sum(robin.picture().getpixel((end + dx, 60))) for dx in (-12, 12)]
    assert light[1] < light[0] * 0.75, light
    # (For one that is at the main screen there is no such thing.)
    s.cmd("sheet", 1, "window", b)
    assert "near" not in [r["id"] for r in sheet(s, 1)["rows"]]
    assert not s.q.cmd("view", 1, "near", b)["ok"]
    s.alive()


def test_what_is_near_goes_with_them(s):
    """The picture is of the window they are in, also when that is another one; it
    does not move under their finger; and it is as before when there is none."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    whole = alex.see()["zoom"]
    wide = lambda title: abs(in_picture(alex, title)[2] - 390) <= 2 and abs(in_picture(alex, title)[0]) <= 1
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near")
    assert near() == a and wide("one")
    # Another one, that is in sight there, is tapped twice: both are at that place.
    x, y, w, h = in_picture(alex, "two")
    at = (195, round(y + h / 2))
    assert 34 < at[1] < 750, (x, y, w, h)
    was = in_picture(alex, "two")
    alex.cmd("click", *at)
    assert s.cursors()[alex.cursor]["focus"] == b and in_picture(alex, "two") == was
    time.sleep(0.15)
    assert in_picture(alex, "two") == was
    alex.cmd("click", *at)
    assert in_picture(alex, "two") == was
    wait_for(lambda: near() == b, "it to be that one")
    assert wide("two") and in_picture(alex, "two") != was
    # From the list, which is no place in the picture, and by the keys.
    s.cmd("focus", alex.cursor, a)
    wait_for(lambda: near() == a and wide("one"), "it to be the first")
    # Held: whatever happens, it stays, until they let go and a little longer.
    alex.cmd("move", *alex.spot("one", 200, 100))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "one")
    s.cmd("focus", alex.cursor, b)
    time.sleep(0.5)
    assert near() == a and in_picture(alex, "one") == was
    alex.cmd("button", "left", "up")
    time.sleep(0.2)
    assert near() == a and in_picture(alex, "one") == was
    wait_for(lambda: near() == b, "it to be the other")
    # (Pressed in the bar or a list, there is nothing that has to stay.)
    robin = Own(s, "Robin", "900x700")
    s.cmd("focus", robin.cursor, a)
    robin.cmd("view", "near", a)
    robin.cmd("click", *robin.item("window", b))
    wait_for(lambda: s.cmd("view", robin.cursor)["near"] == b, "it to be that at once", timeout=0.3)
    s.cmd("audience", robin.id, "end")
    # What a menu says is what it does, also when things have changed since.
    s.cmd("focus", alex.cursor, a)
    wait_for(lambda: near() == a, "the first again")
    alex.cmd("move", *alex.spot("two", 200, 12))
    alex.cmd("button", "right", "down")
    alex.cmd("button", "right", "up")
    label = lambda: sheet_row(s, "near", alex.cursor)["label"]
    assert near() == a and label().startswith("Fit"), label()
    wait_for(lambda: near() == b, "it to be that one")
    assert ("near", b) in items(s, alex.cursor) and label().startswith("Fit")
    click_row(s, "near", alex.cursor)
    assert near() == b
    time.sleep(0.6)
    assert near() == b
    # These smaller windows fit at their native size.
    def centred(title):
        x, _, w, _ = in_picture(alex, title)
        return alex.see()["zoom"] == 1 and abs(2 * x + w - 390) <= 2

    # One that comes from it, and goes: they are back at that.
    app = Told(s, alex.cursor)
    app.new("main")
    main = next(n for n, w in s.windows().items() if w["title"] == "main")
    s.cmd("focus", alex.cursor, main)
    wait_for(lambda: near() == main, "the new one")
    app.new("asks", "main")
    asks = next(n for n, w in s.windows().items() if w["title"] == "asks")
    s.cmd("focus", alex.cursor, asks)
    wait_for(lambda: near() == asks and centred("asks"), "the one that asks")
    # (Somebody else is in that, and there is one that nobody is in.)
    s.cmd("focus", 1, main)
    s.cmd("focus", alex.cursor, asks)
    s.cmd("move", 1, 1000, 500)
    s.spawn_window(1, "foot -T nobody -w 300x200 sh -c 'sleep 1000'")
    s.cmd("focus", 1, main)
    wait_for(lambda: near() == asks, "it to be as it was")
    app.do("hide", "asks")
    wait_for(lambda: near() == main and centred("main"), "the one it came from")
    assert s.cursors()[alex.cursor]["focus"] == main
    # Closed under their finger, and nothing moves until they let go.
    app.new("again", "main")
    again = next(n for n, w in s.windows().items() if w["title"] == "again")
    s.cmd("focus", alex.cursor, again)
    wait_for(lambda: near() == again and centred("again"), "one more")
    time.sleep(0.5)
    alex.cmd("move", *alex.spot("again", 60, 60))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "main")
    app.do("hide", "again")
    time.sleep(0.5)
    assert in_picture(alex, "main") == was and s.cursors()[alex.cursor]["focus"] == main
    alex.cmd("button", "left", "up")
    time.sleep(0.2)
    assert in_picture(alex, "main") == was
    wait_for(lambda: near() == main and centred("main"), "the one it came from")
    # Two, one after the other, and it is what both came from.
    for name, of in (("first", "main"), ("second", "first")):
        app.new(name, of)
    second = next(n for n, w in s.windows().items() if w["title"] == "second")
    s.cmd("focus", alex.cursor, second)
    wait_for(lambda: near() == second and centred("second"), "the last one")
    time.sleep(0.5)
    alex.cmd("move", *alex.spot("second", 60, 60))
    alex.cmd("button", "left", "down")
    app.do("hide", "second")
    app.do("hide", "first")
    assert s.cursors()[alex.cursor]["focus"] == main, s.cursors()[alex.cursor]
    alex.cmd("button", "left", "up")
    wait_for(lambda: near() == main and centred("main"), "what both came from")
    # What they go to while they press is the next, whichever goes away meanwhile.
    for turn in (("focus", "gone"), ("gone", "focus")):
        s.cmd("focus", 1, a)
        s.cmd("focus", alex.cursor, a)
        wait_for(lambda: near() == a and wide("one"), "the first")
        time.sleep(0.5)
        alex.cmd("move", *alex.spot("one", 60, 60))
        alex.cmd("button", "left", "down")
        for what in turn:
            s.cmd("focus", alex.cursor, b) if what == "focus" else s.cmd("minimize", a)
        alex.cmd("button", "left", "up")
        wait_for(lambda: near() == b and wide("two"), f"the one they went to: {turn}", timeout=2)
    s.cmd("focus", 1, a)
    s.cmd("focus", alex.cursor, main)
    wait_for(lambda: near() == main, "it to be that again")
    # Closed, put away, on another desktop, not theirs to use, locked: it is over.
    os.kill(s.windows()[main]["pid"], signal.SIGTERM)
    wait_for(lambda: main not in s.windows(), "it to go")
    alex.see()
    assert near() == 0 and abs(alex.see()["zoom"] - whole) < 0.001, alex.see()
    for what, back in ((("minimize", b), ("focus", 1, b)), (("send", b, "desktop", 2), ("send", b, "desktop", 1)),
                       (("person", alex.who, "window", b, "see"), ("person", alex.who, "window", b, "default")),
                       (("desktop", alex.cursor, 3), ("desktop", alex.cursor, 1))):
        s.cmd("focus", alex.cursor, b)
        alex.cmd("view", "near", b)
        assert near() == b, what
        s.cmd(*what)
        alex.see()
        assert near() == 0, what
        s.cmd(*back)
        assert near() == 0 and abs(alex.see()["zoom"] - whole) < 0.001, what
    s.alive()


def test_a_phone_is_turned_while_it_waits(s):
    """A screen gets smaller while a viewer has not yet taken what was drawn on it before:
    it goes on, and what they see in the end is what there is. (wayvnc ends by that with
    the neatvnc that Ubuntu has: docker/Dockerfile.)"""
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    app.new("one")
    alex = Own(s, "Alex", "390x500@2")
    viewer = watched(s, alex)
    [server] = [one for one in s.helpers if "wayvnc" in one.args[0]][-1:]
    for n, size in enumerate(("330x260@2", "390x500@2", "500x240@2", "320x500@2", "320x240", "390x500@2", "320x240")):
        now = alex.now()
        alex.cmd("move", now["width"] - 20 - n, now["height"] - 20)
        app.do("spot", "one", 0, 0, 300, 200, "%06x" % (0x123456 * (n + 1) & 0xffffff))
        time.sleep(0.3)
        s.cmd("audience", alex.id, "size", size)
        time.sleep(0.5)
        viewer.follow(quiet=0.5)
        assert server.poll() is None, (size, server.returncode)
        now = alex.now()
        assert (viewer.width, viewer.height) == (now["width"] * now["dense"], now["height"] * now["dense"]), size
    s.alive()


def test_two_viewers_miss_nothing(s):
    """Only what is new goes to a viewer. Two of them at one screen, one of which comes
    later and is slow, have the same picture in the end as somebody who asks for all
    of it; and so they do when the screen has had another size."""
    import random
    from PIL import Image, ImageChops
    dice = random.Random(7)
    s.cmd("move", 1, 500, 300)
    app = Told(s, 1)
    app.new("one")
    s.cmd("move", 1, 1000, 500)
    app.new("two")
    ids = {w["title"]: n for n, w in s.windows().items()}
    alex = Own(s, "Alex", "500x400")

    def same(viewer, what):
        viewer.follow(quiet=0.5)
        less = (0, 34 * alex.now()["dense"], viewer.width, viewer.height)  # (without the clock)
        seen = Image.frombytes("RGB", (viewer.width, viewer.height), bytes(viewer.seen), "raw", "BGRX")
        differs = ImageChops.difference(seen.crop(less), alex.picture().crop(less)).getbbox()
        assert not differs, (what, differs)
    for size, times in (("500x400", 60), ("390x500@2", 40)):
        s.cmd("audience", alex.id, "size", size)
        time.sleep(0.4)
        first, second = watched(s, alex), None
        for n in range(times):
            what = dice.randrange(6)
            if what < 3:
                alex.cmd("move", dice.randrange(390), dice.randrange(40, 400))
            elif what < 5:
                app.do("spot", dice.choice(["one", "two"]), dice.randrange(200), dice.randrange(150),
                       dice.randrange(1, 60), dice.randrange(1, 40), "%06x" % dice.randrange(1 << 24), "frame")
            else:
                s.cmd("focus", 1, ids[dice.choice(["one", "two"])])
            if n == times // 3:
                second = watched(s, alex)
            if n % 4 == 0:
                first.follow(quiet=0.02)
        alex.cmd("move", 5, 395)
        for viewer in (first, second):
            same(viewer, (size, viewer is first))
        app.do("plain", "one")
        app.do("plain", "two")
        # One small thing at a time: each buffer there is has missed the one before.
        for n in range(8):
            app.do("spot", "one", 20 * n, 30, 9, 9, "ffffff", "frame")
            first.follow(quiet=0.06)
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "small"))
            if size == "500x400":
                viewer.close()
    # Both go on looking while it gets smaller, larger and sharper; each time with
    # something new at the side of it that they have not been sent.
    for size in ("330x260@2", "660x520", "500x400@2", "501x401", "390x500@2"):
        w, h, dense = (int(n) for n in re.fullmatch(r"(\d+)x(\d+)@?(\d?)", size + ("" if "@" in size else "@1")).groups())
        now = alex.now()
        # (Both in one go: what is under the pointer is on neither side of the change.)
        s.q.sock.sendall(f"move {alex.cursor} {now['width'] - 20} {now['height'] - 20}\n"
                         f"audience {alex.id} size {size}\n".encode())
        assert all(json.loads(s.q.file.readline())["ok"] for _ in range(2)), size
        for viewer in (first, second):
            same(viewer, (size, viewer is first))
            assert (viewer.width, viewer.height) == (w * dense, h * dense), (size, viewer.width, viewer.height)
        alex.cmd("move", 5, 200)
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "after"))
        app.do("spot", "two", 0, 0, 300, 200, "%06x" % dice.randrange(1 << 24), "frame")
        for viewer in (first, second):
            same(viewer, (size, viewer is first, "and an app"))
    s.alive()


def test_what_they_are_in_is_what_they_see(s):
    """Whatever others put over it, and wherever their keys go next: the window they
    are in is the one that is in their picture, and under their finger."""
    s.cmd("move", 1, 700, 450)
    app = Told(s, 1)
    app.new("letter")
    a = next(n for n, w in s.windows().items() if w["title"] == "letter")
    app.do("spot", "letter", 0, 0, 300, 200, "cc2222")
    box = lambda n: [s.windows()[n][k] for k in ("x", "y", "width", "height")]
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    b = s.spawn_window(1, "foot -T over -o colors.background=20a040 -o colors-dark.background=20a040 -w 600x500 sh -c 'sleep 1000'")["id"]
    x, y, w, h = box(a)
    put(s, b, x - 100, y - 100)
    assert box(b)[2] > w + 200 and box(b)[3] > h + 200, (box(a), box(b))
    red, green = (0xcc, 0x22, 0x22), (0x20, 0xa0, 0x40)
    x_, y_ = x + w // 2, y + h // 2
    middle = lambda: s.pixel("over", x_, y_)
    assert near(middle(), green), middle()
    viewer = watched(s, alex)
    alex.cmd("move", 10, 740)
    alex.cmd("view", "near", a)
    x, y, w, h = in_picture(alex, "letter")
    at = x + w // 2, y + h // 2
    assert near(viewer.colour(*at), red, 6), viewer.colour(*at)
    app.do("env", "HOME")
    viewer.click(*at)
    wait_for(lambda: app.heard("button") == ["button letter down", "button letter up"], f"it to be pressed: {app.said()}")
    told = app.heard("at")[0].split()
    assert abs(int(told[2]) - 150) <= 3 and abs(int(told[3]) - 100) <= 16, told
    viewer.pointer(10, 740)
    s.cmd("focus", 1, b)  # (a click raises, for all)
    assert near(middle(), green), middle()
    assert near(viewer.colour(*at), red, 6), viewer.colour(*at)
    # What belongs to it lies over it all the same.
    viewer.pointer(*at)
    s.cmd("move", 1, x_, y_)
    app.new("asks", "letter")
    viewer.pointer(10, 740)
    s.cmd("move", 1, 1580, 880)
    c = next(n for n, w in s.windows().items() if w["title"] == "asks")
    app.do("spot", "asks", 0, 0, 300, 200, "2222cc")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    s.cmd("focus", 1, c)
    s.cmd("focus", 1, b)
    time.sleep(0.6)
    x, y, w, h = in_picture(alex, "asks")
    x, y = max(x, 0) + 60, max(y, 34) + 60
    assert near(viewer.colour(x, y), (0x22, 0x22, 0xcc), 6), (viewer.colour(x, y), alex.see())
    s.cmd("close", c)
    app.do("hide", "asks")
    # On an infinite desktop one that is on every desktop is on the glass, and cannot
    # be brought up: in that, they see it.
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("pin", b, "desktops")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "near", a)
    s.cmd("focus", alex.cursor, b)
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == 0, "it to be over", timeout=2)
    viewer.follow()
    below = 34 * viewer.width * 4  # (in the bar there is a clock)
    before = bytes(viewer.seen[below:])
    x, y, w, h = in_picture(alex, "over")
    assert near(viewer.colour(x + w // 2, y + h // 2), green), alex.see()
    assert bytes(viewer.seen[below:]) == before  # (it was there without being asked for)
    s.alive()


def test_near_and_the_desktop_it_is_on(s):
    """A desktop gets edges, or none any more; it is locked, and opened again; its
    screen goes: what is near stays that, as long as it is there."""
    s.cmd("move", 1, 500, 300)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 500, 650)
    b = s.spawn_window(1, "foot -T two -w 600x300 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex, robin = Own(s, "Alex", "390x750"), Own(s, "Robin", "700x600")
    near = lambda one: s.cmd("view", one.cursor)["near"]

    def wide(one, title, width):
        x, _, w, _ = in_picture(one, title)
        return abs(w - min(width, s.windows()[a]["width"])) <= 2 and abs(2 * x + w - width) <= 2

    for one in (alex, robin):
        s.cmd("focus", one.cursor, a)
        one.cmd("view", "near", a)
    assert wide(alex, "one", 390) and wide(robin, "one", 700)
    for infinite in ("on", "off", "on"):
        if infinite == "off":  # (while they press, and it was carried off besides)
            alex.cmd("button", "left", "down")
            put(s, a, 600, 500)
        s.cmd("desktop-infinite", "HEADLESS-1", 1, infinite)
        for one, w in ((alex, 390), (robin, 700)):
            assert near(one) == a and wide(one, "one", w), (infinite, one.see())
        alex.cmd("button", "left", "up") if infinite == "off" else None
    s.cmd("lock")
    assert alex.see()["windows"] == []
    s.cmd("type", 1, text="open sesame")
    s.cmd("key", 1, "Return")
    wait_for(lambda: alex.see()["windows"], "it to be open")
    assert near(alex) == a and wide(alex, "one", 390)
    # Another's hand makes the window bigger: each has it as wide as their screen,
    # but whoever is pressing, when they have let go.
    alex.cmd("move", *alex.spot("one", 100, 100))
    alex.cmd("button", "left", "down")
    was = in_picture(alex, "one")
    x, y, w, h = (s.windows()[a][k] for k in ("x", "y", "width", "height"))
    at = s.windows()[a]["content"]
    s.cmd("drag", 1, at["x"] + at["width"] + 2, at["y"] + 100, at["x"] + at["width"] + 302, at["y"] + 100)
    wait_for(lambda: s.windows()[a]["width"] > w + 200, "it to be bigger")
    assert wide(robin, "one", 700) and in_picture(alex, "one")[:2] == was[:2] and not wide(alex, "one", 390)
    alex.cmd("button", "left", "up")
    wait_for(lambda: wide(alex, "one", 390), "it to fit again")
    # One leaves with something still to come, and then the screen itself goes.
    robin.cmd("click", *robin.spot("one", 100, 100))
    s.cmd("audience", robin.id, "end")
    alex.cmd("click", *alex.spot("one", 100, 100))
    s.cmd("output-add", "1280x720")
    s.cmd("output-remove", "HEADLESS-1")
    time.sleep(0.7)
    wait_for(lambda: alex.see()["windows"], "it to be there again")
    assert (near(alex) == a) == wide(alex, "one", 390), (near(alex), alex.see())
    s.alive()


test_near_and_the_desktop_it_is_on.env = {"QOO_LOCK_PASSWORD": "open sesame"}


def test_what_is_near_is_moved_from_where_it_is(s):
    """Carried a little, it goes a little; though it is far from where they looked
    from before. And what is opened is where they will see it when they go back."""
    s.cmd("desktop-infinite", "HEADLESS-1", 1, "on")
    s.cmd("move", 1, 500, 350)
    a = s.spawn_window(1, "foot -T one -w 600x300 sh -c 'sleep 1000'")["id"]
    put(s, a, 300, 100)
    look(s, 1, "pan", 0, 2800)
    s.spawn_window(1, "foot -T low -w 600x300 sh -c 'sleep 1000'")
    look(s, 1, "pan", 0, -2800)
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "390x750")
    near = lambda: s.cmd("view", alex.cursor)["near"]
    frame = lambda w: tuple(s.windows()[w][k] for k in ("x", "y", "width", "height"))
    s.cmd("focus", alex.cursor, a)
    alex.cmd("view", "zoom", 0.5)
    base = lambda: s.cmd("view", alex.cursor)["view"]
    low = next(w for w in s.windows().values() if w["title"] == "low")
    alex.cmd("view", "pan", low["x"] + 300 - base()["x"], low["y"] + 150 - base()["y"])
    before = base()
    x, y, w, h = in_picture(alex, "one")
    assert y + h < 0, (x, y, w, h)
    alex.cmd("view", "near", a)
    assert near() == a
    x, y, w, h = frame(a)
    px, py = alex.spot("one", 300, 14)
    alex.cmd("move", px, py)
    alex.cmd("button", "left", "down")
    alex.cmd("move", px + 13, py)
    alex.cmd("button", "left", "up")
    now = frame(a)
    z = alex.see()["zoom"]
    assert abs(now[0] - x - 13 / z) <= 2 and now[1:] == (y, w, h), (x, y, now)
    time.sleep(0.5)
    px, py = alex.spot("one", 300, 14)
    alex.cmd("move", px, py)
    alex.cmd("button", "left", "down")
    alex.cmd("move", px, py - 20)
    alex.cmd("button", "left", "up")
    assert abs(y - frame(a)[1] - 20 / z) <= 2, (y, frame(a))
    time.sleep(0.5)
    # One of which the title is out of sight does not jump to where it would be.
    s.cmd("audience", alex.id, "size", "750x240")
    alex.cmd("move", 300, 200)
    alex.cmd("click", 300, 200)
    time.sleep(0.5)
    assert in_picture(alex, "one")[1] < -20, alex.see()  # (the bar is 34 high)
    y = frame(a)[1]
    alex.cmd("key", "alt", "down")
    alex.cmd("move", 300, 150)
    alex.cmd("button", "left", "down")
    alex.cmd("move", 310, 150)
    assert frame(a)[1] == y, (y, frame(a))
    alex.cmd("move", 310, 162)
    assert y < frame(a)[1] < y + 15, (y, frame(a))
    alex.cmd("move", 310, 140)
    alex.cmd("button", "left", "up")
    alex.cmd("key", "alt", "up")
    assert frame(a)[1] == y, (y, frame(a))  # (back to where it was, and no further)
    s.cmd("audience", alex.id, "size", "390x750")
    alex.cmd("move", 195, 392)
    c = s.spawn_window(alex.cursor, "foot -T new -w 300x200 sh -c 'sleep 1000'")["id"]
    wait_for(lambda: near() == c, "it to be the new one")
    x, y, w, h = frame(c)
    middle = (x + w / 2 - before["x"], y + h / 2 - before["y"])
    assert -20 <= middle[0] <= 170 and -20 <= middle[1] <= 170, (middle, before, frame(c))
    s.alive()


def test_the_way_back_when_the_phone_is_turned(s):
    """A window is brought up to somebody, and they turn their phone: the way back is in
    the same corner, and the clock is there when it is not needed any more."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T one -w 600x400 sh -c 'sleep 1000'")["id"]
    alex = Own(s, "Alex", "390x750")
    s.cmd("focus", alex.cursor, a)
    items = lambda: {i["kind"]: i for i in alex.cmd("panel")["items"]}
    alex.cmd("click", *alex.item("near", a))
    for w, h in ((390, 750), (750, 390), (1280, 720)):
        s.cmd("audience", alex.id, "size", f"{w}x{h}")
        wait_for(lambda: "near" in items() and w - 20 < items()["near"]["x"] + items()["near"]["width"] <= w,
                 f"the way back at {w}")
        assert s.cmd("view", alex.cursor)["near"] == a and "clock" not in items(), items()
        last = max((i["x"] + i["width"] for k, i in items().items() if k != "near"), default=0)
        assert last <= items()["near"]["x"], items()
    alex.cmd("click", *alex.item("near", a))
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == 0 and "clock" in items() and "near" not in items(),
             "them to be back")
    s.alive()


def test_what_does_not_fit_beside_a_keyboard(s):
    """Of a window that is higher than the screen when it is as wide, there is the
    end; or the place they pressed, which stays in sight when a keyboard comes up.
    Pressed near an edge, there is more that way."""
    s.cmd("move", 1, 800, 450)
    a = s.spawn_window(1, "foot -T tall -w 500x780 sh -c 'sleep 1000'")["id"]
    s.cmd("move", 1, 1580, 880)
    alex = Own(s, "Alex", "750x390")
    s.cmd("focus", alex.cursor, a)
    alex.cmd("move", 10, 380)
    alex.cmd("view", "near")
    x, y, w, h = in_picture(alex, "tall")
    assert abs(w - 750) <= 2 and abs(y + h - 390) <= 2 and y < -300, (x, y, w, h)
    # They point at something near the end of it: that is the end all the same.
    alex.cmd("view", "back")
    alex.cmd("move", *alex.spot("tall", 200, 700))
    alex.cmd("view", "near")
    assert in_picture(alex, "tall") == (x, y, w, h)
    # In the middle of what there is: nothing moves.
    alex.cmd("click", 300, 210)
    time.sleep(0.6)
    assert in_picture(alex, "tall") == (x, y, w, h)
    # At the top of it: that is in the middle then. And on, to the beginning.
    alex.cmd("click", 300, 60)
    assert in_picture(alex, "tall") == (x, y, w, h)
    time.sleep(0.6)
    was, y = y, in_picture(alex, "tall")[1]
    assert abs(y - was - (34 + 178 - 60)) <= 2, (was, y)
    for _ in range(6):
        alex.cmd("click", 300, 60)
        time.sleep(0.5)
    assert abs(in_picture(alex, "tall")[1] - 34) <= 1, in_picture(alex, "tall")
    # Pressed far down in that, and there is half of the room.
    alex.cmd("click", 300, 270)
    time.sleep(0.6)
    y = in_picture(alex, "tall")[1]
    s.cmd("audience", alex.id, "size", "750x240")
    now = in_picture(alex, "tall")
    assert 34 < now[1] + (270 - y) < 240 and now[1] <= y, (y, now)
    s.cmd("audience", alex.id, "size", "750x390")
    # Turned, all of it is there, or as wide.
    s.cmd("audience", alex.id, "size", "390x750")
    x, y, w, h = in_picture(alex, "tall")
    assert abs(w - 390) <= 2 and y >= 33 and y + h <= 751, (x, y, w, h)
    alex.cmd("view", "back")
    s.cmd("audience", alex.id, "size", "750x390")
    assert abs(alex.see()["zoom"] - 356 / 866) < 0.005, alex.see()["zoom"]
    # From another one near it, pressed at its top: that is what there is of it.
    c = s.spawn_window(1, "foot -T short -w 500x110 sh -c 'sleep 1000'")["id"]
    put(s, a, 300, 230)
    put(s, c, 300, 60)
    s.cmd("move", 1, 1580, 880)
    s.cmd("focus", alex.cursor, c)
    alex.cmd("view", "near", c)
    x, y, w, h = in_picture(alex, "tall")
    assert 200 < y < 380, (x, y, w, h)
    alex.cmd("click", 300, y + 8)
    wait_for(lambda: s.cmd("view", alex.cursor)["near"] == a, "it to be that")
    assert abs(in_picture(alex, "tall")[1] - 34) <= 1, in_picture(alex, "tall")
    s.cmd("close", c)
    alex.cmd("view", "back")
    # One of which there is not much too much is there as a whole.
    b = s.spawn_window(1, "foot -T low -w 600x330 sh -c 'sleep 1000'")["id"]
    alex.cmd("view", "near", b)
    x, y, w, h = in_picture(alex, "low")
    assert y >= 33 and y + h <= 391 and h > 350 and abs(x - (750 - x - w)) <= 2, (x, y, w, h)
    s.alive()


def test_a_screen_of_ones_own_by_the_door(s):
    """With a viewer, a mouse and a keyboard; stopped, locked and shown out."""
    typed = os.path.join(s.dir, "typed")
    s.cmd("move", 1, 800, 450)
    a = s.terminal(1, typed)["id"]
    alex = Own(s, "Alex", "1000x700")
    Guest.port += 1
    alex.server = subprocess.Popen(
        ["wayvnc", "-S", os.path.join(s.runtime, f"own-{Guest.port}"), "127.0.0.1", str(Guest.port)],
        env=dict(s.env, WAYLAND_DISPLAY=alex.now()["socket"]), stdout=s.log, stderr=subprocess.STDOUT)
    s.helpers.append(alex.server)
    viewer = Vnc(Guest.port)
    wait_for(lambda: s.cursors()[alex.cursor]["devices"], "their mouse and keyboard")
    title = s.windows()[a]["title"]
    viewer.click(*alex.spot(title, 100, 100))
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == a, "them to be in it")
    viewer.type("by hand\n")
    expect_file(typed, "by hand\n")
    viewer.click(*alex.item("desktop", 3))
    wait_for(lambda: alex.desktop() == 3, "them to be there")
    assert s.cmd("desktops")["screens"][0]["current"] == 1
    viewer.click(*alex.item("desktop", 1))
    wait_for(lambda: s.cursors()[alex.cursor]["focus"] == a, "them to be back in it")
    # The viewer goes. They are still there, and so is what they had.
    viewer.close()
    alex.server.kill()
    wait_for(lambda: not s.cursors()[alex.cursor]["devices"], "their mouse to be gone")
    assert s.cursors()[alex.cursor]["focus"] == a
    # Stopped from their menu, nothing they do does anything.
    share = s.cursors()[alex.cursor]["shared"]["id"]
    s.cmd("share-pause", share, "on")
    assert s.q.cmd("click", alex.cursor, *alex.item("desktop", 2))["ok"] is False or alex.desktop() == 1
    s.cmd("share-pause", share, "off")
    alex.cmd("click", *alex.item("desktop", 2))
    assert alex.desktop() == 2
    s.cmd("sheet", 1, "person", alex.who)
    click_row(s, "end")
    assert alex.cursor not in s.cursors() and alex.now() is None and a in s.windows()
    s.alive()


def test_programs_get_ordinary_signals(s):
    """However qoo itself was started (a script starts it in the background,
    which means: ignore Ctrl+C), what is started in it is not told to."""
    said = os.path.join(s.dir, "said")
    s.cmd("spawn", 1, text=f"grep -E 'Sig(Ign|Blk)' /proc/self/status > {said}.new; mv {said}.new {said}")
    wait_for(lambda: read(said), "the answer")
    assert [int(line.split()[1], 16) & 0x7fffffff for line in read(said).splitlines()] == [0, 0], read(said)


def test_defaults_give_way_to_settings(s):
    """What a start script proposes counts only where nothing was chosen."""
    def moved():
        s.cmd("key", 1, "ctrl+alt+2")
        at = desktops(s)["HEADLESS-1"][0]
        s.cmd("desktop", 1, 1)
        return at == 2
    assert moved()  # (Alt, as proposed)
    s.cmd("set", "mod", "super")
    assert not moved()
    s.cmd("set", "mod", "alt")
    assert moved()


test_defaults_give_way_to_settings.env = {"QOO_DEFAULT_MOD": "alt", "QOO_MOD": None}
test_defaults_give_way_to_settings.settings = ""


TESTS = [
    test_starts,
    test_two_cursors_two_focuses,
    test_click_does_not_steal_focus,
    test_two_cursors_one_window,
    test_close_returns_focus,
    test_new_windows_at_an_edge,
    test_move_window_with_two_cursors,
    test_vnc_viewers_get_their_own_cursor,
    test_one_vnc_server_many_viewers,
    test_each_cursor_has_its_own_clipboard, test_two_people_copy_in_one_app,
    test_primary, test_an_agents_program_and_what_is_selected, test_middle_click_in_terminals, test_middle_click_in_one_editor,
    test_copy_then_close_the_editor, test_copy_outlives_its_source, test_what_is_not_saved,
    test_not_everything_is_read_of_each_copy, test_no_extra_read_through_a_door,
    test_keep_copy_when_the_writer_exits, test_clipboard_at_restart,
    test_copy_while_the_first_never_answers,
    test_what_is_held_of_a_copy, test_a_copy_that_cannot_be_held, test_the_app_copies_later,
    test_an_agent_and_a_late_copy, test_a_terminal_copies_when_it_is_done,
    test_gtk_app,
    test_bindings_act_for_their_own_cursor,
    test_drag_icon_follows_and_is_private, test_drag_icon_over_an_agents_work,
    test_drag_icon_on_a_scaled_plane,
    test_drag_icon_in_a_private_view, test_drag_icon_for_a_guest, test_drag_icon_cursor_removed,
    test_drag_icon_on_a_background_desktop,
    test_drag_over_window_buttons, test_drag_through_the_desktop_bar, test_drag_by_desktop_keys,
    test_drag_on_a_screen_of_ones_own, test_drag_released_on_the_bar,
    test_drag_starts_over_the_bar, test_drag_over_a_covered_button, test_drag_scrolling_a_list,
    test_the_keyboard_after_a_drag, test_a_key_let_go_of_in_a_drag,
    test_drag_to_another_app, test_drag_on_other_screens, test_a_drop_and_what_opens, test_a_drop_and_either_app_gone,
    test_two_drags_when_the_screen_turns,
    test_drag_desktop_removed_under_pointer, test_drag_source_exits_over_bar,
    test_drag_text_between_editors, test_two_drags_at_once, test_drag_loses_its_source,
    test_drag_and_lock, test_drag_needs_both_apps,
    test_a_shared_pointer_moves_alone, test_screenshot_shortcuts,
    test_screenshots_in_one_second,
    test_move_a_keyboard_between_cursors,
    test_panel,
    test_launcher_belongs_to_one_cursor,
    test_title_press, test_window_controls,
    test_full_screen,
    test_full_screen_desktop,
    test_tab_at_home,
    test_arrange_then_full_screen, test_windows_in_turn, test_windows_in_turn_on_a_phone, test_fit_then_go_back, test_reopen_after_arranging,
    test_desktop_menu,
    test_snap_and_pin,
    test_settings_paging, test_desktop_directions, test_settings_page,
    test_settings_remove_keys,
    test_appearance,
    test_settings_are_read_at_start,
    test_remote_viewers_use_the_shell,
    test_taskbar_window_actions,
    test_layer_shell_clients,
    test_notifications,
    test_recent_notifications,
    test_two_notice_actions, test_recent_from_apps,
    test_recent_window_access,
    test_recent_desktop_access,
    test_banner_follows_the_apps_windows, test_banner_action_needs_permission_to_use_the_app,
    test_recent_several_windows,
    test_lock_screen,
    test_display_settings,
    test_virtual_screens_at_startup, test_keyboard_layout_switch,
    test_config_file,
    test_two_screens,
    test_desktops,
    test_qooers_stay_on_their_desktop,
    test_a_program_works_out_of_sight, test_a_desktop_paints_between_pictures,
    test_a_picture_of_a_desktop_by_itself, test_a_picture_from_a_moment_ago,
    test_a_running_app_opens_a_window_for_whoever_asked,
    test_picking_a_running_app_opens_another_window,
    test_sharing_is_written_together,
    test_reopen_screen_round_trip, test_reopen_screen_limits, test_reopen_limits_of_long_names, test_reopen_what_is_shared, test_reopen_what_is_shared_damaged, test_reopen_what_an_admin_shares, test_an_admin_shares_more_than_there, test_limits_while_a_screen_is_away, test_limits_of_a_screen_that_is_off, test_reopen_what_waited,
    test_reopen_freed_while_away, test_reopen_panned_while_away,
    test_return_to_a_panned_desktop, test_reopen_old_waiting_tile,
    test_reopen_screen_overrides, test_reopen_screen_names, test_reopen_screen_old_access,
    test_reopen_screen_usual,
    test_reopen_apps, test_reopen_by_hand, test_reopen_after_a_crash,
    test_reopen_on_an_infinite_desktop, test_reopen_on_an_infinite_desktop_of_ones_own,
    test_reopen_everything_on_an_infinite_desktop,
    test_reopen_infinite_tile, test_reopen_infinite_tile_picture, test_reopen_infinite_old_file,
    test_reopen_desktop_inserted, test_reopen_desktop_removed, test_reopen_now_infinite,
    test_reopen_now_ordinary, test_reopen_ordinary_after_pan, test_reopen_remove_beside_fullscreen,
    test_reopen_unanswered_after_insert,
    test_reopen_infinite_fullscreen, test_reopen_infinite_near,
    test_reopen_people, test_reopen_asks, test_reopen_card_follows, test_reopen_signed_in, test_reopen_setting_and_lock, test_reopen_damaged,
    test_reopen_late_activation, test_reopen_wrapped_app, test_reopen_when_the_apps_go_first,
    test_reopen_named_account, test_reopen_number_as_account_name,
    test_reopen_after_somebody_is_removed,
    test_reopen_somebody_forgotten, test_reopen_two_of_one_and_terminals,
    test_reopen_interrupted_launch, test_reopen_after_leaving, test_reopen_two_answers, test_reopen_two_owners,
    test_reopen_window_limit, test_reopen_window_limit_account, test_reopen_window_limit_damaged,
    test_reopen_window_limit_changed, test_reopen_window_limit_overlap, test_reopen_window_limit_exception, test_reopen_window_limit_mixed,
    test_reopen_window_limit_first_frame,
    test_reopen_window_limit_save_failed, test_reopen_window_limit_locked,
    test_reopen_tags, test_reopen_tags_first_closed, test_reopen_tags_own, test_reopen_tags_home, test_reopen_tags_visibility,
    test_reopen_tags_sharing, test_reopen_tags_shared_one, test_reopen_tags_kept_back, test_reopen_tags_kept_back_unread, test_reopen_tags_into_home,
    test_reopen_tags_protocol, test_reopen_tags_record, test_reopen_tags_damaged, test_reopen_tags_limit,
    test_reopen_extra_window, test_reopen_token_over_guess, test_reopen_after_forgetting,
    test_reopen_shown_out, test_reopen_desktop_closed, test_reopen_no_focus_after_leaving,
    test_reopen_closed_to_starter, test_reopen_admin_leaves, test_last_ordinary_desktop,
    test_reopen_windows_of_one_program, test_reopen_after_timeout,
    test_picking_an_app_an_agent_has_running,
    test_screens_have_their_own_desktops,
    test_virtual_screens,
    test_pointer_images,
    test_pictures,
    test_pictures_at_scale,
    test_shared_cursor,
    test_share_kept_to_one_screen,
    test_control_socket_takes_anything,
    test_typing_text, test_typed_for_where_it_began, test_a_press_on_somebody_elses_launcher,
    test_a_search_in_somebody_elses_picture,
    test_private_sheets, test_desktop_menu_widget_visibility, test_home_cards_at_the_monitor,
    test_names_in_somebody_elses_picture,
    test_only_the_desktops_in_the_list_count,
    test_nothing_is_left_held,
    test_a_share_cannot_get_round_its_limits,
    test_a_picture_stops_with_its_share,
    test_a_program_that_does_not_read_is_let_go,
    test_an_audience_sees_what_it_is_shown,
    test_an_audience_goes_its_own_way,
    test_an_audience_is_watched_live,
    test_an_audience_keeps_running,
    test_a_number_is_of_one_window_only, test_an_audience_is_told_what_it_sees,
    test_an_audience_in_the_menus,
    test_a_strict_audience_starts_afresh,
    test_a_program_at_the_door_says_anything,
    test_a_guests_keys_are_let_go_of,
    test_a_guest_pastes_what_is_theirs,
    test_a_guest_fills_no_screen,
    test_a_guests_film_does_not_keep_it_open,
    test_a_guests_screen_goes,
    test_a_guest_changes_nothing_at_the_desk,
    test_a_guest_and_a_dialog, test_a_guest_uses_what_they_may,
    test_a_guest_points_at_what_they_see,
    test_a_guest_is_stopped_at_once,
    test_a_strict_guest_is_shown_out,
    test_a_guest_is_nobody_at_the_desk,
    test_a_guest_in_the_menus,
    test_a_notification_waits_its_turn, test_a_question_has_time_to_be_read,
    test_a_question_needs_an_admin, test_a_question_without_an_admin_times_out,
    test_a_question_when_an_admin_disconnects, test_a_window_question_needs_an_admin_on_that_screen,
    test_a_notification_moved_under_a_click,
    test_a_notification_changes_one_picture,
    test_nobody_else_answers_the_question,
    test_an_agent_asks_for_a_window, test_nothing_is_allowed_by_a_question_going_away,
    test_a_window_question_among_others, test_a_window_question_times_out, test_a_window_question_ends_with_the_loan_or_lock,
    test_who_can_ask_for_a_window,
    test_apps_cannot_stop_the_desktop,
    test_qoos_own_apps_are_one_press_away, test_quit_counts_what_does_not_come_back, test_who_locks_and_who_quits,
    test_tile_selection_when_the_keyboard_opens, test_tile_on_a_phone, test_tiles_with_many_apps,
    test_launcher_runs_commands, test_shortcuts_in_apps, test_shortcuts_on_my_screen,
    test_restart_qoo, test_restart_with_windows, test_no_restart_without_a_launcher,
    test_settings_page_is_careful,
    test_resize_keeps_the_other_sides,
    test_a_log_that_grows, test_a_log_with_little_room, test_answers_and_who_they_are_for, test_a_launch_among_many, test_who_waits_at_the_door_is_not_forgotten,
    test_large_icons, test_back_where_there_is_no_room,
    test_a_click_is_for_what_was_there, test_a_picture_is_of_one_screen, test_a_launcher_comes_into_sight, test_in_front_over_the_edge, test_a_list_changes_where_nobody_sees_it,
    test_pictures_of_a_turned_screen, test_a_part_of_a_picture, test_a_bar_that_is_drawn_again,
    test_a_bar_under_a_pointer_that_rests, test_a_bar_where_another_screen_was,
    test_who_is_shown_a_pointer,
    test_overview,
    test_overview_and_screens,
    test_who_is_swiping_and_where, test_overview_scroll_by_two,
    test_a_window_halfway_across, test_a_window_opens_again_in_ones_hand,
    test_swiping,
    test_animations,
    test_desktop_preview, test_the_size_of_a_desktop_preview,
    test_infinite_desktop,
    test_infinite_desktop_zoom, test_ctrl_wheel_on_an_infinite_desktop,
    test_fit_all_in_the_bar, test_infinite_desktop_menus,
    test_infinite_desktop_has_bounds,
    test_infinite_desktop_map,
    test_infinite_desktop_and_back,
    test_infinite_desktops_are_remembered,
    test_infinite_views_finish_while_moving, test_infinite_views_renumbered,
    test_infinite_views_when_panning_stops,
    test_infinite_views_are_kept, test_infinite_views_by_person,
    test_infinite_views_with_damaged_reopen_file, test_infinite_views_at_capacity,
    test_infinite_views_left_over, test_infinite_views_damaged,
    test_infinite_desktop_full_screen_and_pins,
    test_infinite_desktop_tiles,
    test_infinite_desktop_edges,
    test_infinite_desktop_and_a_lent_cursor,
    test_infinite_desktop_in_the_overview,
    test_infinite_desktop_glides,
    test_two_people_on_an_infinite_desktop,
    test_a_screen_goes_with_things_on_it,
    test_a_window_an_agent_had_is_let_go,
    test_a_screen_goes_from_under_a_pointer,
    test_a_screen_goes_from_under_an_agent,
    test_a_desktop_is_closed_while_an_agent_types_in_it,
    test_a_picture_the_monitor_refuses, test_pictures_for_a_monitor,
    test_monitor_sleep_is_a_choice, test_waking_a_monitor, test_watching_a_sleeping_screen,
    test_an_own_screen_while_the_monitor_sleeps, test_the_only_screen_stays_on,
    test_an_agent_whose_desktop_goes,
    test_an_agents_programs_leave_the_keys_alone,
    test_an_agent_uses_only_its_own_windows,
    test_a_window_is_opened_to_an_agent,
    test_a_desktop_is_opened_to_agents,
    test_an_agent_may_use_every_window,
    test_window_permissions_stay_under_the_keys,
    test_everyone_switches_show_their_start,
    test_the_menus_open_windows_to_agents,
    test_an_agents_dialogs_are_its_own,
    test_an_agents_programs_have_a_door_of_their_own,
    test_a_person_pastes_into_an_agents_program,
    test_windowless_job_outlives_loan,
    test_an_agents_container,
    test_an_agents_container_is_ended_once,
    test_an_agents_full_screen_turns_no_screen,
    test_window_geometry_keeps_the_title_clear,
    test_closing_window_keeps_its_clip,
    test_keys_stay_out_of_another_windows_menu,
    test_an_agent_inherits_nothing_of_a_cursors,
    test_a_launch_is_good_for_a_window_it_opened, test_late_activation_of_a_maximized_window,
    test_two_wait_for_one_launch, test_asking_late_about_a_launch,
    test_what_came_of_what_an_agent_started, test_what_came_of_what_an_agent_picked, test_what_is_different_afterwards,
    test_an_apps_name_takes_no_window_from_a_person,
    test_a_new_window_is_for_who_asked_for_it,
    test_a_full_screen_window_goes_with_its_desktop,
    test_keys_to_a_panel,
    test_an_agent_is_put_out_of_a_panel,
    test_an_agent_presses_no_notification_of_a_persons,
    test_what_is_taken_back_is_left_as_it_is,
    test_a_right_is_for_where_a_person_put_it,
    test_everybody_may_do_everything,
    test_minimized_window_in_the_bar, test_panel_app_letters,
    test_panel_after_an_app_arrives,
    test_mine_after_an_app_arrives,
    test_how_much_of_a_window, test_each_thing_by_itself, test_what_somebody_shares, test_mine_is_what_somebody_has_open, test_share_with_switches, test_mine_fixed_sharing_on_a_phone, test_mine_with_many_windows, test_bring_what_fills_a_side, test_mine_lets_go_of_what_is_closed_to_them, test_mine_while_people_go, test_mine_with_a_guest_who_may_only_look, test_what_i_open_from_now_on, test_apply_over_window_exceptions, test_mine_has_live_pictures,
    test_a_dialog_is_shared_with_its_window,
    test_unreadable_desktop_permissions, test_incomplete_sharing_defaults,
    test_what_somebody_opens_is_shared_so, test_what_is_shared_that_cannot_be_read,
    test_a_window_that_is_only_to_move, test_the_overview_asks_who_may,
    test_what_is_said_is_kept_as_it_is, test_what_was_kept_is_read,
    test_a_box_is_a_box_for_their_own_windows, test_what_comes_of_a_window_they_may_use,
    test_what_is_said_of_whom,
    test_who_is_here_on_a_phone, test_somebody_who_is_no_admin,
    test_nobody_is_stuck_on_a_closed_desktop,
    test_an_admin_is_not_limited, test_what_sleeps_is_not_told, test_who_is_no_admin_is_none_the_next_time,
    test_the_main_screen_has_one_name, test_full_screen_from_an_infinite_desktop,
    test_nobody_is_left_behind_by_what_is_said_of_them,
    test_somebody_shows_themselves_out,
    test_people_after_a_missing_row, test_people_without_a_level,
    test_people_are_written_together,
    test_qooers_says_when_a_list_is_full,
    test_many_named_accounts,
    test_first_owner_at_capacity,
    test_people_are_known_by_name,
    test_removing_a_place_forgets_its_name_and_colour,
    test_cursor_removed_while_a_monitor_is_away,
    test_what_was_closed_before_is_closed,
    test_lending_is_an_admin_page,
    test_lending_says_yes_once,
    test_homes_full_and_pinned, test_homes_change_of_screen, test_homes_sleep, test_homes_twenty,
    test_homes_size_owner, test_homes_size_restart, test_homes_size_pixels,
    test_homes_size_windows, test_homes_size_page, test_homes_size_infinite,
    test_homes_notifications, test_homes_notices_from_apps,
    test_homes_archive, test_homes_slow_start, test_homes_foreign,
    test_homes_invited_people_stay, test_homes_move_offer,
    test_homes_limit_leaving, test_homes_limit_arriving,
    test_homes_limit_after_revoke, test_homes_unwatched,
    test_homes_backdrop,
    test_homes_admitted_later, test_homes_invitation_after_forget, test_homes_switches,
    test_homes_reopen_full_and_pinned, test_homes_atomic_save, test_homes_single_writer,
    test_homes_reserved_records, test_homes_widget_page,
    test_homes_first_visit, test_homes_already_known, test_homes_accounts, test_homes_lending,
    test_homes_in_the_bar, test_home_with_only_a_widget, test_others_menu_width, test_find_others, test_home_menu_names, test_homes_menu, test_homes_carry, test_homes_shared_with_somebody, test_homes_on_a_phone,
    test_home_invitation_on_a_phone, test_home_invitation_behind_welcome,
    test_window_sharing_notice, test_shared_desktop_from_qooers,
    test_desktop_invitation_follows_its_name,
    test_gestures_visiting_at_the_monitor, test_gestures_visiting_as_admin,
    test_gestures_visiting_to_use, test_gestures_visiting_to_see,
    test_visit_from_the_main_screen, test_visit_found, test_visit_two_at_the_desk, test_visit_clipboard,
    test_visit_full_screen_cursors, test_visit_notices, test_visit_panel, test_visit_asleep,
    test_visit_leaves_others_alone, test_visit_only_for_admins, test_visit_ends, test_visit_locked, test_visit_drag_icon, test_visit_drag, test_visit_other_monitor,
    test_move_just_one_window,
    test_one_window_destinations,
    test_find_the_moved_window,
    test_share_from_an_admins_home, test_share_window_default,
    test_homes_in_mine, test_homes_stay_unnamed, test_homes_left_behind, test_homes_lend_page,
    test_homes_sharing, test_homes_kept_and_customized,
    test_homes_unreadable, test_homes_unbound, test_homes_signed_again,
    test_homes_first_hint, test_homes_reopen_minimized, test_homes_reopen_visitor,
    test_own_app_banner, test_shared_home_app_banner,
    test_banner_on_a_shared_desktop, test_signin_banner, test_three_banners,
    test_notify_self, test_dismiss_after_last_window, test_card_of_an_app_that_has_closed, test_homes_later_windows, test_take_needs_the_right_to_move,
    test_visit_leaves_what_others_hold, test_homes_and_no_shared_desktop, test_unplugged_while_visiting,
    test_an_old_apps_list_locks_nothing, test_view_to_nothing, test_settings_unread,
    test_homes_slow_disk,
    test_homes_reopen_and_views, test_homes_reopen_after_leaving, test_homes_reopen_namesake,
    test_a_screen_of_ones_own,
    test_a_screen_just_larger_than_the_desktop, test_windows_on_a_screen_of_ones_own,
    test_an_infinite_desktop_on_ones_own_screen,
    test_the_percentage_on_ones_own_screen,
    test_no_key_goes_out_of_sight, test_an_infinite_desktop_becomes_ordinary_in_use,
    test_a_pin_on_another_desktop_of_ones_own, test_a_pin_is_absent_from_a_programs_background_desktop,
    test_the_screen_goes_with_a_pin_on_it, test_a_pin_on_an_infinite_screen_of_ones_own, test_desktops_go_while_somebody_is_away_or_moving,
    test_what_is_carried_in_the_overview_is_closed, test_an_infinite_desktop_when_ones_screen_turns,
    test_an_agents_clipboard, test_what_an_agent_copied, test_an_agents_copy_in_flight,
    test_clipboard_drafts_are_bounded,
    test_text_at_the_end_of_a_pipe, test_text_that_keeps_coming, test_many_pastes_in_progress,
    test_what_somebody_may_on_their_own_screen, test_why_a_click_does_nothing,
    test_no_room_for_one_more_screen,
    test_pictures_that_were_thrown_away,
    test_two_admins_check_the_same_box, test_two_admins_change_permissions, test_two_admins_choose_the_same_permission,
    test_admin_button_at_a_limited_place,
    test_sliding_a_list, test_the_qooers_app, test_the_qooers_app_about_who_is_here, test_the_qooers_app_is_for_admins, test_two_admins_with_the_qooers_app,
    test_qooers_table_explains_the_order, test_qooers_keys_after_a_change, test_qooers_new_is_always_in_reach, test_qooers_find_people,
    test_long_names_in_qooers, test_keys_in_a_long_list_of_accounts, test_named_accounts_on_a_phone,
    test_confirm_forgetting, test_the_qooers_app_makes_accounts, test_the_qooers_app_when_people_go, test_the_table_of_qooers_keeps_its_headings, test_invite_escape, test_inviting_somebody,
    test_the_qooers_app_on_two_screens, test_the_qooers_app_pictures,
    test_permissions_on_a_small_screen, test_sheets_on_a_phone, test_question_buttons_on_a_phone,
    test_who_is_at_the_other_end, test_the_gate_closes, test_https_at_the_door, test_owner_at_the_main_screen, test_signing_in_at_the_door, test_coming_in_as_somebody_else, test_text_from_outside,
    test_a_copy_starts_in_its_place,
    test_titles_are_as_sharp_as_the_screen, test_as_sharp_as_there_is_memory_for, test_only_what_is_new_is_sent, test_a_sharp_screen_too_gets_only_what_is_new, test_a_list_is_of_the_bar_it_hangs_from, test_a_list_begins_where_they_are, test_a_choice_stays_what_somebody_chose, test_two_people_in_the_overview, test_the_overview_with_somebody_elsewhere, test_a_question_there_is_no_room_for, test_a_drag_across_a_gap, test_a_drag_that_is_broken_off, test_what_is_in_a_hand_that_is_gone, test_a_question_that_moves_under_a_click, test_a_sharp_screen_of_ones_own, test_a_thin_frame_is_beside_what_is_in_it, test_a_thin_frame_at_the_edge, test_fit_the_whole_window, test_open_an_app_on_a_phone, test_phone_back_home, test_a_window_as_wide_as_a_phone, test_how_many_there_are_is_not_told, test_what_is_near_goes_with_them, test_a_dialog_stays_in_front, test_what_they_are_in_is_what_they_see, test_a_phone_is_turned_while_it_waits, test_two_viewers_miss_nothing, test_near_and_the_desktop_it_is_on, test_what_is_near_is_moved_from_where_it_is, test_carried_to_a_screen_with_edges, test_a_dialog_and_who_is_beside_it, test_the_one_they_asked_for, test_all_of_them_move, test_the_keys_go_to_what_is_in_front, test_a_free_window_they_may_use, test_in_front_where_it_is_drawn,
         test_carried_while_desktops_go, test_the_way_back_when_the_phone_is_turned, test_what_does_not_fit_beside_a_keyboard, test_near_on_an_infinite_desktop, test_copies_of_what_comes_and_goes, test_text_that_is_cut_short, test_a_pointer_that_an_app_hides, test_whose_size_it_is, test_a_line_that_is_asked_about, test_who_does_not_wait_at_the_door,
         test_the_door_when_qoo_does_not_answer, test_a_picture_that_does_not_come,
         test_who_has_gone_from_the_main_screen, test_a_screen_that_does_not_get_its_size,
         test_a_viewer_that_hangs, test_one_of_two_tabs_is_closed, test_words_by_the_door, test_door_at_restart, test_words_at_the_main_screen, test_a_door_without_the_main_screen,
    test_sign_in_while_locked, test_a_busy_view_while_locked,
    test_lock_feedback_at_one_view, test_type_unlocks_on_an_own_screen,
    test_demo_screen_addresses,
    test_told_to_stop, test_a_session_that_dies, test_share_launchers, test_sharing_by_https, test_browser_door_log, test_share_logs, test_mac_choice, test_broken_mac_choice, test_sharing_with_macs, test_serving_a_session, test_somebody_who_signs_in, test_who_signed_in_is_known_again,
    test_named_tabs_and_devices,
    test_which_windows_a_named_account_opened, test_renaming_a_named_account_with_exceptions,
    test_named_accounts_are_kept, test_named_accounts_need_an_owner,
    test_a_screen_is_fitted_one_at_a_time, test_kept_to_a_desktop_and_let_go,
    test_kept_to_a_desktop_of_one_screen, test_kept_to_a_desktop_whatever_comes,
    test_kept_by_settings_that_are_damaged, test_an_agent_that_is_off_a_desktop, test_whoever_is_known_is_not_forgotten_for_another,
    test_onto_a_desktop_of_another_screen,
    test_what_somebody_is_called,
    test_two_active_installs,
    test_two_lend_at_once,
    test_a_window_on_every_infinite_desktop,
    test_each_gets_their_own_answer,
    test_waiting_for_a_desktop,
    test_find_a_window_or_start_an_app, test_find_what_can_be_said_in_public,
    test_find_only_what_i_can_see, test_what_was_found_changes, test_find_on_an_infinite_desktop,
    test_what_is_closed_is_not_told,
    test_the_bar_says_if_there_are_apps, test_a_full_window_list, test_a_bar_with_little_room,
    test_the_bar_on_a_phone_turned_sideways, test_a_main_screen_with_little_room,
    test_a_bar_has_a_way_to_everything, test_a_list_goes_on_being_of_what_there_is,
    test_a_menu_of_a_screen_that_goes, test_what_is_picked_can_be_seen, test_a_pause_is_for_a_key_that_is_held_too, test_what_is_open_stays_when_the_screen_turns,
    test_a_name_that_can_be_kept,
    test_a_screen_of_ones_own_by_the_door,
    test_door_page_files, test_door_connection, test_door_beside_macs,
    test_one_address, test_a_smaller_picture_by_the_door, test_the_picture_for_a_main_screen_viewer,
    test_programs_get_ordinary_signals,
    test_defaults_give_way_to_settings,
]


def selected(names):
    return [test for test in TESTS if not names or any(n in test.__name__ for n in names)]


def run_one(test):
    os.makedirs(OUT, exist_ok=True)
    session = None
    try:
        session = Session(test.__name__.removeprefix("test_"),
                          env=getattr(test, "env", None),
                          dbus=getattr(test, "dbus", False),
                          config=getattr(test, "config", None),
                          settings=getattr(test, "settings", None))
        test(session)
        print(f"PASS  {test.__name__}", flush=True)
        return True
    except Exception:
        print(f"FAIL  {test.__name__}", flush=True)
        traceback.print_exc()
        return False
    finally:
        if session:
            session.close()


def main(argv):
    failed = sum(not run_one(test) for test in selected(argv[1:]))
    print(f"\n{'all tests passed' if not failed else f'{failed} test(s) failed'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
