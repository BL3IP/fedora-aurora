%global debug_package %{nil}
%global commit f6913565e860631c94879f463d0f3e0a7e7da9e2
%global dkms_name nvidia-open-aurora

Name: nvidia-open-aurora-dkms
Version: 620.85.02
Release: 3%{?dist}
Summary: NVIDIA open GPU kernel modules patched for Apple Silicon (16K, user4k, non-posted BARs)
License: MIT AND GPL-2.0-only
URL: https://github.com/NVIDIA/open-gpu-kernel-modules
ExclusiveArch: aarch64
Source0: nvidia-open-aurora-dkms-%{commit}.tar.gz
Source1: dkms.conf
Patch0: 0001-apple-silicon-16k-subpage-ioremap-np.patch
Patch1: 0002-nvidia-drm-avoid-mode-config-mutex-deadlock-on-master-drop.patch
Patch2: 0002-system-page-size-16k.patch
Patch3: 0003-apple-tunnel-root-port.patch
Patch4: 0004-allow-msi-only-probe.patch
Patch5: 0005-apple-tunnel-101a.patch
BuildRequires: gcc gcc-c++ make vim-common
Requires: dkms aurora-nvidia-egpu

%description
Open-source NVIDIA GPU kernel modules (DKMS) patched for Apple Silicon Macs
with Thunderbolt/USB4 eGPUs: non-posted/non-cached PCIe BAR mappings, 16 KiB
host page-size clamping in the GPU memory manager, and CONFIG_MM_SUBPAGE
(user4k) subpage mmap support for Proton/FEX workloads.

%prep
%autosetup -p1 -n open-gpu-kernel-modules-%{commit}

%build
unset CFLAGS CXXFLAGS LDFLAGS
make -j%{_smp_build_ncpus} TARGET_ARCH=aarch64 LDFLAGS='' -C src/nvidia
make -j%{_smp_build_ncpus} TARGET_ARCH=aarch64 LDFLAGS='' -C src/nvidia-modeset

%install
dkms_dir=%{buildroot}%{_usrsrc}/%{dkms_name}-%{version}
install -dm755 "$dkms_dir"
cp -a kernel-open/. "$dkms_dir/"
rm -f "$dkms_dir/nvidia/nv-kernel.o_binary" "$dkms_dir/nvidia-modeset/nv-modeset-kernel.o_binary"
install -Dm644 src/nvidia/_out/Linux_aarch64/nv-kernel.o "$dkms_dir/nvidia/nv-kernel.o_binary"
install -Dm644 src/nvidia-modeset/_out/Linux_aarch64/nv-modeset-kernel.o "$dkms_dir/nvidia-modeset/nv-modeset-kernel.o_binary"
install -Dm644 %{SOURCE1} "$dkms_dir/dkms.conf"

%post
# Release-only updates change the patches but reuse the DKMS version.
if [ "$1" -ge 2 ]; then
  registered=$(dkms status -m %{dkms_name} -v %{version}) || exit 1
  if [ -n "$registered" ]; then
    dkms remove -m %{dkms_name} -v %{version} --all || exit 1
  fi
fi
dkms add -m %{dkms_name} -v %{version} || exit 1

# install builds missing modules. AUTOINSTALL covers kernels added later.
rc=0
for tree in /lib/modules/*; do
  [ -d "$tree" ] || continue
  kernel=${tree##*/}
  if [ ! -d "$tree/build/include" ]; then
    echo "Skipping %{dkms_name} for $kernel (missing kernel headers)" >&2
    continue
  fi
  dkms install -m %{dkms_name} -v %{version} -k "$kernel" || rc=1
done
exit "$rc"

%preun
if [ "$1" -eq 0 ]; then
  dkms remove -m %{dkms_name} -v %{version} --all >/dev/null 2>&1 || :
fi

%files
%license COPYING
%{_usrsrc}/%{dkms_name}-%{version}/

%changelog
* Wed Dec 16 2026 Ryan Murray <ryan@aurorasilicon.org> - 620.85.02-3
- Allow MSI-only PCI probe, handle 16K page attributes and recognize Apple
  tunnel root ports 106b:100f and 106b:101a.
- Refresh same-version DKMS builds for all kernels with headers on upgrade.

* Tue Dec 15 2026 DjDeveloperr <hey@djdev.me> - 620.85.02-2
- Fix 3 s nvidia-drm flip event timeout deadlock on VT switch and suspend
  prepare by replacing drm_modeset_lock_all() with DRM_MODESET_LOCK_ALL_BEGIN/END
  in nv_drm_master_drop().

* Tue Dec 08 2026 DjDeveloperr <hey@djdev.me> - 620.85.02-1
- Package opt-in nvidia-open-aurora-dkms 620.85.02 with Apple Silicon 16K,
  CONFIG_MM_SUBPAGE (user4k), and non-posted PCIe BAR patches.
