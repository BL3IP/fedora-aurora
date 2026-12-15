%global commit ae5bbbdc7c3c86bc92d655b4e4c73509e176c911

Name: aurora-nvidia-egpu-upload-shadow
Version: 0.1.14
Release: 1%{?dist}
Summary: Opt-in Vulkan upload-shadow ICD shim for Thunderbolt/USB4 NVIDIA eGPUs
License: MIT
URL: https://github.com/aurora-silicon/aurora-platform
Source0: aurora-nvidia-egpu-upload-shadow-%{commit}.tar.gz
ExclusiveArch: aarch64
BuildRequires: gcc make python3 vulkan-headers
Requires: aurora-nvidia-egpu

%description
Opt-in Vulkan ICD upload-shadow shim (libvk_egpu_upload_shadow.so) for discrete
NVIDIA eGPUs attached over Thunderbolt/USB4 on Apple Silicon Macs. Promotes
eligible HOST_VISIBLE upload heaps into DEVICE_LOCAL VRAM with userfaultfd
write-protection tracking, NEON 64-byte diffing, and an async copy-engine DMA
staging ring.

The ICD manifest is installed outside Vulkan's automatic discovery directories;
select it per application via VK_DRIVER_FILES=/usr/share/aurora-egpu-upload-shadow/nvidia_egpu_shadow_icd.json.

%prep
%autosetup -n aurora-platform-%{commit}

%build
%make_build -C egpu/upload-shadow PREFIX=%{_prefix} LIBDIR=%{_libdir}

%check
python3 -m unittest tests.test_egpu_upload_shadow

%install
make install-egpu-upload-shadow DESTDIR=%{buildroot} PREFIX=%{_prefix} LIBDIR=%{_libdir}

%files
%license LICENSE
%{_libdir}/libvk_egpu_upload_shadow.so
%{_datadir}/aurora-egpu-upload-shadow/nvidia_egpu_shadow_icd.json
%{_datadir}/doc/aurora-egpu-upload-shadow/README.md

%changelog
* Mon Dec 14 2026 DjDeveloperr <hey@djdev.me> - 0.1.14-1
- Package opt-in aurora-nvidia-egpu-upload-shadow from aurora-platform ae5bbbdc7c (#78/#79/#80).
