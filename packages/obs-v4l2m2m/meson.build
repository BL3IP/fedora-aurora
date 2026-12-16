project('obs-v4l2m2m', 'c',
  version: '0.1.0',
  license: 'GPL-2.0-or-later',
  default_options: ['c_std=gnu11', 'warning_level=2'])

libobs_dep = dependency('libobs')
libavcodec_dep = dependency('libavcodec')
libavutil_dep = dependency('libavutil')

shared_module('obs-v4l2m2m',
  'obs-v4l2m2m.c',
  name_prefix: '',
  dependencies: [libobs_dep, libavcodec_dep, libavutil_dep],
  install: true,
  install_dir: join_paths(get_option('libdir'), 'obs-plugins'))
