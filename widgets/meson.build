# qoo's widgets: what runs one. Built in its own image (Dockerfile), apart from qoo.
project('qoo-widgets', 'c', version: '0.1.0',
  default_options: ['c_std=gnu11', 'warning_level=2', 'buildtype=debugoptimized'])
add_project_arguments('-D_GNU_SOURCE', '-Wno-unused-parameter', '-Wno-missing-field-initializers', language: 'c')

cc = meson.get_compiler('c')
parts = get_option('parts')
qjs = declare_dependency(include_directories: include_directories(parts / 'include'),
  dependencies: [cc.find_library('qjs', dirs: parts / 'lib', static: true), cc.find_library('m'),
    cc.find_library('dl', required: false), dependency('threads')])
deps = [qjs, dependency('pangocairo'), dependency('pangoft2'), dependency('fontconfig'), dependency('libjpeg'),
  dependency('libwebp'), dependency('xkbcommon'), dependency('wayland-client')]

scanner = find_program('wayland-scanner')
protocols = dependency('wayland-protocols').get_variable('pkgdatadir')
generated = []
foreach name, xml : {
  'xdg-shell': protocols / 'stable/xdg-shell/xdg-shell.xml',
  'xdg-decoration': protocols / 'unstable/xdg-decoration/xdg-decoration-unstable-v1.xml',
  'viewporter': protocols / 'stable/viewporter/viewporter.xml',
  'fractional-scale': protocols / 'staging/fractional-scale/fractional-scale-v1.xml',
  'qoo-widget': meson.current_source_dir() / '../protocol/qoo-widget-v1.xml',
}
  generated += custom_target(name + '-h', input: files(xml), output: name + '-client.h',
    command: [scanner, 'client-header', '@INPUT@', '@OUTPUT@'])
  generated += custom_target(name + '-c', input: files(xml), output: name + '-client.c',
    command: [scanner, 'private-code', '@INPUT@', '@OUTPUT@'])
endforeach

executable('qoo-widget', files('src/main.c', 'src/window.c', 'src/scene.c', 'src/layout.c', 'src/text.c', 'src/icons.c',
  'src/image.c', 'src/paint.c', 'src/edit.c', 'src/theme.c', 'src/jsx.c', 'src/util.c', 'src/sandbox.c') + generated,
  dependencies: deps, install: true)
