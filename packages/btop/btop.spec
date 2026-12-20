%undefine _hardened_build

# AMD GPU support needs rocm-smi, but it is not available on all architectures.
%if %{defined rhel}
%ifarch x86_64
%bcond_without amdgpu
%endif
%else
%ifarch x86_64 aarch64 ppc64le riscv64
%bcond_without amdgpu
%endif
%endif

Name:           btop
Version:        1.4.8
Release:        1%{?dist}.aurora
Summary:        Modern and colorful command line resource monitor that shows usage and stats

# The entire source code is ASL 2.0 except:
# ISC:
#  - src/openbsd/internal.h
#  - src/openbsd/sysctlbyname.cpp
#  - src/openbsd/sysctlbyname.h
# MIT:
#  - include/fmt/
#  - src/linux/intel_gpu_top/
# Public Domain
#  - include/widechar_width.hpp
License:        Apache-2.0 AND ISC AND MIT AND LicenseRef-Fedora-Public-Domain
URL:            https://github.com/aristocratos/btop
Source:         %{url}/archive/v%{version}/%{name}-%{version}.tar.gz
# Apple Silicon support, the same series alarm-aurora's btop carries
# (packages/btop): the Omarchy ARM64 GPU guard and AGX collector
# (omacom/omarchy-pkgs 8048e57e), then Aurora DRM accounting, the ANE,
# AGX telemetry and the unified memory (DRAM) bandwidth meter.
Patch1:         0001-linux-aarch64-gpu-support-intel-guard.patch
Patch2:         0002-linux-agx-gpu-collector.patch
Patch3:         0003-linux-aurora-drm-bandwidth.patch
Patch4:         0004-linux-apple-ane.patch
Patch5:         0005-linux-agx-telemetry.patch
Patch6:         0006-linux-dram-bandwidth-steady.patch
Patch7:         0007-linux-dram-bandwidth-meter.patch
Patch8:         0008-linux-dram-bandwidth-rated.patch
Patch9:         0009-linux-dram-perf-pmu.patch

BuildRequires:  desktop-file-utils
BuildRequires:  gcc-c++
BuildRequires:  make
BuildRequires:  lowdown
# %%check builds the upstream and Aurora unit tests with CMake.
BuildRequires:  cmake
BuildRequires:  gtest-devel

# AMD GPU support
%if %{with amdgpu}
BuildRequires:  rocm-smi-devel
Recommends: rocm-smi
%endif

Requires:       hicolor-icon-theme

# Include file from https://gitlab.freedesktop.org/drm/igt-gpu-tools
# Snapshot from 0f02dc176959e6296866b1bafd3982e277a5e44b
Provides:       bundled(igt-gpu-tools) = 1.28^20240731git0f02dc17-1
# Bundling was chosen for widecharwidth as it is not versioned upstream
# and doesn't appear to be a widely-used lib.
Provides:       bundled(widecharwidth)

%description
Resource monitor that shows usage and stats for processor,
memory, disks, network and processes.

C++ version and continuation of bashtop and bpytop.

This build adds Apple Silicon support: the AGX GPU, the Apple Neural
Engine and unified memory (DRAM) bandwidth.

%prep
%autosetup -p1


%build
# to build debuginfo
export CXXFLAGS="${CXXFLAGS} -g"
%make_build


%install
%make_install PREFIX=%{_prefix}
rm -fv %{buildroot}%{_datadir}/btop/README.md
desktop-file-validate %{buildroot}%{_datadir}/applications/btop.desktop


%check
%cmake -DBTOP_GPU=ON -DBUILD_TESTING=ON
%cmake_build --target btop_test aurora_test ane_test
%ctest


%files
%license LICENSE
%doc README.md CHANGELOG.md
%{_bindir}/%{name}
%{_datadir}/applications/btop.desktop
%{_datadir}/btop
%{_datadir}/icons/hicolor/*/apps/btop.*
%{_mandir}/man1/%{name}.1.*


%changelog
* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 1.4.8-1.aurora
- Update to 1.4.8 and carry alarm-aurora's Apple Silicon series: AGX GPU,
  Apple Neural Engine, Aurora DRM accounting and DRAM bandwidth
  (aurora-silicon/fedora-aurora#960).

* Wed Jul 15 2026 Fedora Release Engineering <releng@fedoraproject.org> - 1.4.7-2
- Rebuilt for https://fedoraproject.org/wiki/Fedora_45_Mass_Rebuild

* Sun May 31 2026 Jonathan Wright <jonathan@almalinux.org> - 1.4.7-1
- update to 1.4.7 rhbz#2464521
