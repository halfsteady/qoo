project('qoo', 'c',
  version: '0.6.0',
  default_options: ['c_std=c11', 'warning_level=2', 'buildtype=debugoptimized'],
)

add_project_arguments(
  '-DWLR_USE_UNSTABLE',
  '-D_POSIX_C_SOURCE=200809L',
  '-D_GNU_SOURCE',
  '-Wno-unused-parameter',
  '-Wno-missing-field-initializers',
  '-DQOO_VERSION="' + meson.project_version() + '"',
  language: 'c',
)

wlroots = dependency('wlroots-0.19')
wayland_server = dependency('wayland-server')
xkbcommon = dependency('xkbcommon')
pangocairo = dependency('pangocairo')
glib = dependency('glib-2.0')
libinput = dependency('libinput')
libdrm = dependency('libdrm')
pixman = dependency('pixman-1')
png = dependency('libpng')
threads = dependency('threads')
m = meson.get_compiler('c').find_library('m')

# Optional: the notification service needs sd-bus; unlocking with the login
# password needs PAM. Without them those two features are left out.
sdbus = dependency('libsystemd', required: false)
pam = meson.get_compiler('c').find_library('pam', required: false,
  has_headers: ['security/pam_appl.h'])
if sdbus.found()
  add_project_arguments('-DHAVE_SDBUS', language: 'c')
endif
if pam.found()
  add_project_arguments('-DHAVE_PAM', language: 'c')
endif
# Optional: a JPEG picture as the background (PNG always works).
jpeg = dependency('libjpeg', required: false)
if jpeg.found()
  add_project_arguments('-DHAVE_JPEG', language: 'c')
endif

# wlroots headers include generated protocol headers; generate the ones we use.
wl_protocols = dependency('wayland-protocols')
wl_protocol_dir = wl_protocols.get_variable('pkgdatadir')
scanner = find_program('wayland-scanner')

protocol_xmls = {
  'xdg-shell': wl_protocol_dir / 'stable/xdg-shell/xdg-shell.xml',
  'xdg-toplevel-tag-v1': wl_protocol_dir / 'staging/xdg-toplevel-tag/xdg-toplevel-tag-v1.xml',
  'cursor-shape-v1': wl_protocol_dir / 'staging/cursor-shape/cursor-shape-v1.xml',
  'ext-image-copy-capture-v1': wl_protocol_dir / 'staging/ext-image-copy-capture/ext-image-copy-capture-v1.xml',
  'ext-image-capture-source-v1': wl_protocol_dir / 'staging/ext-image-capture-source/ext-image-capture-source-v1.xml',
  'ext-foreign-toplevel-list-v1': wl_protocol_dir / 'staging/ext-foreign-toplevel-list/ext-foreign-toplevel-list-v1.xml',
  'wlr-layer-shell-unstable-v1': 'protocol/wlr-layer-shell-unstable-v1.xml',
  'wlr-output-management-unstable-v1': 'protocol/wlr-output-management-unstable-v1.xml',
  'virtual-keyboard-unstable-v1': 'protocol/virtual-keyboard-unstable-v1.xml',
  'qoo-widget-v1': 'protocol/qoo-widget-v1.xml',
  'qoo-hands-v1': 'protocol/qoo-hands-v1.xml',
}

protocol_headers = []
foreach name, xml : protocol_xmls
  protocol_headers += custom_target(
    name + '-protocol-h',
    input: xml,
    output: name + '-protocol.h',
    command: [scanner, 'server-header', '@INPUT@', '@OUTPUT@'],
  )
endforeach

# (This one qoo speaks itself, see src/vkbd.c.)
vkbd_protocol_c = custom_target('virtual-keyboard-unstable-v1-protocol-c',
  input: 'protocol/virtual-keyboard-unstable-v1.xml',
  output: 'virtual-keyboard-unstable-v1-protocol.c',
  command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'],
)

# Both widgets and tags refer to xdg_toplevel.
window_protocol_c = []
foreach name : ['qoo-widget-v1', 'xdg-toplevel-tag-v1', 'xdg-shell']
  window_protocol_c += custom_target(name + '-protocol-c',
    input: protocol_xmls[name],
    output: name + '-protocol.c',
    command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'],
  )
endforeach

# (And who does what in the windows of a program that passes it on, see src/hands.c.)
hands_protocol_c = custom_target('qoo-hands-v1-protocol-c',
  input: 'protocol/qoo-hands-v1.xml',
  output: 'qoo-hands-v1-protocol.c',
  command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'],
)

# (And this, for the screens of their own that people have, see src/capture.c.)
capture_protocol_c = []
foreach name : ['ext-image-capture-source-v1', 'ext-foreign-toplevel-list-v1']
  capture_protocol_c += custom_target(name + '-protocol-c',
    input: protocol_xmls[name],
    output: name + '-protocol.c',
    command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'],
  )
endforeach

# The release history, for the About page.
changelog_h = custom_target('changelog-h',
  input: 'CHANGELOG.md',
  output: 'changelog.h',
  command: [find_program('python3'), files('tools/changelog.py'),
    '@INPUT@', '@OUTPUT@'],
)

executable('qoo',
  [
    'src/main.c',
    'src/output.c',
    'src/screens.c',
    'src/sleep.c',
    'src/overview.c',
    'src/plane.c',
    'src/switcher.c',
    'src/cseat.c',
    'src/drag.c',
    'src/cursor.c',
    'src/hwcursor.c',
    'src/input.c',
    'src/devices.c',
    'src/keys.c',
    'src/layouts.c',
    'src/mice.c',
    'src/mackeys.c',
    'src/toplevel.c',
    'src/frame.c',
    'src/shade.c',
    'src/ring.c',
    'src/clipboard.c',
    'src/cliplink.c',
    'src/joining.c',
    'src/buffers.c',
    'src/paint.c',
    'src/draw.c',
    'src/text.c',
    'src/terminal.c',
    'src/often.c',
    'src/power.c',
    'src/sound.c',
    'src/pulse.c',
    'src/media.c',
    'src/level.c',
    'src/svg.c',
    'src/ipc.c',
    'src/anim.c',
    'src/apps.c',
    'src/autostart.c',
    'src/audience.c',
    'src/capture.c',
    'src/guest.c',
    'src/own.c',
    'src/home.c',
    'src/homestore.c',
    'src/launcher.c',
    'src/field.c',
    'src/typing.c',
    'src/site.c',
    'src/panel.c',
    'src/mine.c',
    'src/qooers.c',
    'src/sheet.c',
    'src/sheetact.c',
    'src/sheetdraw.c',
    'src/settings.c',
    'src/inputs.c',
    'src/trying.c',
    'src/lend.c',
    'src/menus.c',
    'src/grant.c',
    'src/launched.c',
    'src/back.c',
    'src/exit.c',
    'src/exitnote.c',
    'src/reopen.c',
    'src/running.c',
    'src/sizes.c',
    'src/hang.c',
    'src/handoff.c',
    'src/match.c',
    'src/log.c',
    'src/stats.c',
    'src/after.c',
    'src/pointer.c',
    'src/shot.c',
    'src/wallpaper.c',
    'src/layer.c',
    'src/lock.c',
    'src/notify.c',
    'src/config.c',
    'src/desktop.c',
    'src/door.c',
    'src/access.c',
    'src/people.c',
    'src/pick.c',
    'src/portal.c',
    'src/signin.c',
    'src/showout.c',
    'src/foreign.c',
    'src/hands.c',
    'src/view.c',
    'src/visit.c',
    'src/vkbd.c',
    'src/widget.c',
    protocol_headers,
    vkbd_protocol_c,
    window_protocol_c,
    hands_protocol_c,
    capture_protocol_c,
    changelog_h,
  ],
  dependencies: [wlroots, wayland_server, xkbcommon, pangocairo, glib, libinput, libdrm, pixman, png, threads, m, sdbus, pam, jpeg],
  install: true,
)

install_data('tools/qooctl', install_dir: get_option('bindir'), install_mode: 'rwxr-xr-x')
