# qoo-mac (alpha): windows of Mac apps as windows in qoo. A project of its
# own: qoo is built and works without it. See ../README.md.
project('qoo-mac', 'c',
  version: '0.1.0-alpha',
  default_options: ['c_std=c11', 'warning_level=2', 'buildtype=debugoptimized'],
)

add_project_arguments(
  '-D_GNU_SOURCE',
  '-Wno-unused-parameter',
  '-Wno-missing-field-initializers',
  '-DQOO_VERSION="' + meson.project_version() + '"',
  language: 'c',
)

m = meson.get_compiler('c').find_library('m')
protocols = dependency('wayland-protocols').get_variable('pkgdatadir')
scanner = find_program('wayland-scanner')

generated = []
foreach name, xml : {
  'xdg-shell': 'stable/xdg-shell/xdg-shell.xml',
  'xdg-toplevel-tag-v1': 'staging/xdg-toplevel-tag/xdg-toplevel-tag-v1.xml',
  'presentation-time': 'stable/presentation-time/presentation-time.xml',
  'viewporter': 'stable/viewporter/viewporter.xml',
  'fractional-scale-v1': 'staging/fractional-scale/fractional-scale-v1.xml',
  'tablet-v2': 'stable/tablet/tablet-v2.xml', # (cursor-shape mentions it)
  'cursor-shape-v1': 'staging/cursor-shape/cursor-shape-v1.xml',
  'xdg-activation-v1': 'staging/xdg-activation/xdg-activation-v1.xml',
  'single-pixel-buffer-v1': 'staging/single-pixel-buffer/single-pixel-buffer-v1.xml',
  'qoo-hands-v1': meson.current_source_dir() / '../../protocol/qoo-hands-v1.xml',
}
  generated += custom_target(name + '-client-h',
    input: protocols / xml, output: name + '-client.h',
    command: [scanner, 'client-header', '@INPUT@', '@OUTPUT@'])
  generated += custom_target(name + '-client-c',
    input: protocols / xml, output: name + '-client.c',
    command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'])
endforeach

executable('qoo-mac',
  ['main.c', 'reach.c', 'app.c', 'input.c', 'window.c', 'video.c', 'keys.c', 'link.c',
    'wire.c', 'clip.c', 'caret.c', 'shape.c', 'order.c', 'door.c', 'launcher.c', 'say.c',
    'handoff.c', generated],
  dependencies: [
    dependency('wayland-client'),
    dependency('wayland-server'), # (its event loop)
    dependency('xkbcommon'),
    dependency('libavcodec'),
    dependency('libavutil'),
    dependency('libswscale'),
    dependency('threads'),
    m,
  ],
  install: true,
)

test('wire', executable('wire-test', ['wire-test.c', 'wire.c'], dependencies: [m]))
test('keys', executable('keys-test', ['keys-test.c', 'keys.c'],
  dependencies: [dependency('xkbcommon')]))
