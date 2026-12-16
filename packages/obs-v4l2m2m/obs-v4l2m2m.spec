Name: obs-v4l2m2m
Version: 0.1.0
Release: 1%{?dist}
Summary: V4L2 M2M hardware H.264 and HEVC video encoder plugin for OBS Studio
License: GPL-2.0-or-later
URL: https://github.com/aurora-silicon/fedora-aurora
Source0: obs-v4l2m2m.c
Source1: annexb.h
Source2: meson.build
Source3: README.md
Source4: COPYING
Source5: test_annexb.c
Source6: params.h

ExclusiveArch: aarch64

BuildRequires: gcc
BuildRequires: meson >= 0.56.0
BuildRequires: ninja-build
BuildRequires: pkgconfig(libobs)
BuildRequires: pkgconfig(libavcodec)
BuildRequires: pkgconfig(libavutil)
BuildRequires: simde-devel
BuildRequires: hedley-devel

Requires: obs-studio-libs%{?_isa}
Supplements: obs-studio%{?_isa}

%description
OBS Studio video encoder plugin exposing hardware H.264 (h264_v4l2m2m) and
HEVC (hevc_v4l2m2m) encoding through Linux V4L2 stateful memory-to-memory
devices via FFmpeg. Encoders are registered dynamically at startup only when
both a V4L2 M2M NV12->H.264/HEVC device and the matching FFmpeg codec are
available.

%prep
%setup -c -T
cp %{SOURCE0} %{SOURCE1} %{SOURCE2} %{SOURCE3} %{SOURCE4} %{SOURCE5} %{SOURCE6} .

%build
%meson
%meson_build

%check
%{__cc} %{optflags} -Wall -Wextra -Werror test_annexb.c -o test_annexb
./test_annexb

%install
%meson_install

%files
%license COPYING
%doc README.md
%{_libdir}/obs-plugins/obs-v4l2m2m.so

%changelog
* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-1
- Initial obs-v4l2m2m plugin exposing V4L2 M2M hardware H.264 and HEVC
  encoders to OBS Studio.
