%global commit 50a08c741eb22a7cc155b65d0c06b017fa70e506
Name: libva-v4l2-request-avd
Version: 1.3.r11
Release: 8%{?dist}.aurora
Summary: VA-API driver for the AVD V4L2 Request decoder and AVE V4L2 M2M encoder
License: GPL-3.0-or-later
URL: https://github.com/aurora-silicon/libva-v4l2_request
Source0: https://codeload.github.com/aurora-silicon/libva-v4l2_request/tar.gz/%{commit}#/%{name}-%{commit}.tar.gz
Source1: 60-aurora-vaapi.conf
Source2: aurora-vaapi.sh
ExclusiveArch: aarch64
BuildRequires: gcc meson ninja-build pkgconf-pkg-config python3 libtsan
BuildRequires: kernel-headers >= 6.5
BuildRequires: pkgconfig(libva) pkgconfig(libdrm)
# Fedora's libva-v4l2-request ships the same v4l2_request_drv_video.so driver,
# so the two cannot be installed together. This package replaces it.
Provides: libva-v4l2-request = %{version}-%{release}
Provides: libva-v4l2-request%{?_isa} = %{version}-%{release}
Obsoletes: libva-v4l2-request < %{version}-%{release}
Conflicts: libva-v4l2-request

%description
VA-API decode and encode driver for stateless V4L2 Request API decoders (AVD)
and stateful V4L2 M2M encoders (AVE), pinned to the AVD fixes branch of
Aurora's fork, aurora-silicon/libva-v4l2_request. The package installs the
explicit v4l2_request driver, an automatic render-node alias, and
GST_VA_ALL_DRIVERS=1 environment drop-ins so GStreamer's gst-plugin-va
accepts non-Intel/AMD/NVIDIA VA-API drivers; it does not install firmware,
browser preferences, LIBVA_DRIVER_NAME overrides, or sandbox exceptions.

%prep
%autosetup -n libva-v4l2_request-%{commit} -p1

%build
%meson -Ddriverdir=%{_libdir}/dri -Dstrip=false \
  -Dcodec_h264=enabled -Dcodec_hevc=enabled \
  -Dcodec_vp9=enabled -Dcodec_av1=enabled
%meson_build

%check
%meson_test --print-errorlogs --num-processes 4

%install
%meson_install
ln -s v4l2_request_drv_video.so \
  %{buildroot}%{_libdir}/dri/asahi_drv_video.so
# Aurora kernels name the AGX render node driver "aurora" (drm/asahi) or
# "aurora-agx" (drm/aurora).
ln -s v4l2_request_drv_video.so \
  %{buildroot}%{_libdir}/dri/aurora_drv_video.so
ln -s v4l2_request_drv_video.so \
  %{buildroot}%{_libdir}/dri/aurora-agx_drv_video.so
install -Dm644 %{SOURCE1} %{buildroot}%{_prefix}/lib/environment.d/60-aurora-vaapi.conf
install -Dm644 %{SOURCE2} %{buildroot}%{_sysconfdir}/profile.d/aurora-vaapi.sh

%files
%license COPYING
%doc README.md docs/SUPPORT.md
%{_libdir}/dri/v4l2_request_drv_video.so
%{_libdir}/dri/asahi_drv_video.so
%{_libdir}/dri/aurora_drv_video.so
%{_libdir}/dri/aurora-agx_drv_video.so
%{_prefix}/lib/environment.d/60-aurora-vaapi.conf
%config(noreplace) %{_sysconfdir}/profile.d/aurora-vaapi.sh

%changelog
* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3.r11-8
- Refresh AV1 film grain handling, multi-plane encoding and bitrate updates.

* Tue Dec 15 2026 Dj <dj@aurorasilicon.org> - 1.3.r11-7
- Install aurora-agx_drv_video.so alias so libva auto-discovers AVD VA-API on
  drm/aurora kernels (driver name "aurora-agx") without LIBVA_DRIVER_NAME.

* Sun Dec 13 2026 AxxzyWasTaken <axxzytte@gmail.com> - 1.3.r11-6
- Ship GST_VA_ALL_DRIVERS=1 environment.d and profile.d drop-ins so GStreamer's
  gst-plugin-va accepts the v4l2_request VA-API driver out of the box.
* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3.r11-5
- Refresh libva-v4l2-request-avd pin to aurora-silicon/libva-v4l2_request 961df5dfeb.

* Wed Dec 09 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3.r11-4.aurora
- Pin aurora-silicon/libva-v4l2_request avd-fixes bdb86cb5: lands
  VAEntrypointEncSlice H.264/HEVC V4L2 M2M hardware encode, H.264 High 10
  for libavcodec clients, P010 10-bit surfaces, Chrome/multi-tile AV1,
  Interchange AX03/AX12 separate-layer export, and offline test portability
  fixes (libva-v4l2_request#6, #7, #8, #9, #10). Drops carried Patch0.

* Sun Dec 06 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3.r11-3.aurora
- Build from aurora-silicon/libva-v4l2_request avd-fixes 4781759f instead of
  omacom 4f60c51f: the fork adds the AV1 10-bit sequence probe for backing
  size (aurora-silicon/libva-v4l2_request#5). alarm-aurora#568.

* Mon Nov 23 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.3.r11-2.aurora
- Replace Fedora's libva-v4l2-request (Provides, Obsoletes, Conflicts): both
  packages own the v4l2_request_drv_video.so driver, so installing it
  beside this package failed on a file conflict.

* Sat Nov 07 2026 Ryan Murray <81541646+RyanTheTide@users.noreply.github.com> - 1.3.r11-1.aurora
- Package the hardware-qualified AVD VA-API driver system-wide.
- Select it automatically for the AGX render node through relative aliases
  for both render-node driver names (asahi, aurora).
