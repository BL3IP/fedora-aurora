%global commit 3ef4cd0df1703c17966f24f92a19431f85c492e9

Name: aurora-cec
Version: 0.1.13
Release: 4%{?dist}
Summary: HDMI-CEC TV power, input switch, and volume control for the built-in HDMI port
License: MIT
URL: https://github.com/aurora-silicon/aurora-platform
Source0: aurora-cec-%{commit}.tar.gz
BuildArch: noarch
BuildRequires: make python3 systemd-rpm-macros
Requires: bash coreutils gawk grep systemd v4l-utils

%description
Turns the TV on and switches to the Mac's input at boot, resume, and hotplug,
and puts the TV in standby on sleep unless another device is the active source,
over the built-in HDMI port's apple-dcp CEC adapter (CONFIG_DRM_APPLE_CEC).
Also grants the local seat uaccess on the built-in adapter and provides the
aurora-cec interactive CLI for TV power, input switch, and volume control.
Macs without an HDMI port, kernels without the adapter, and USB CEC dongles
are left untouched.

%prep
%autosetup -p1 -n aurora-platform-%{commit}

%build

%check
python3 -m unittest tests.test_cec

%install
make install-cec DESTDIR=%{buildroot} PREFIX=%{_prefix}
install -Dm644 /dev/stdin %{buildroot}%{_presetdir}/90-aurora-cec.preset <<'EOF'
enable aurora-cec-sleep.service
EOF

%post
%systemd_post aurora-cec-sleep.service

%preun
%systemd_preun aurora-cec-sleep.service

%postun
%systemd_postun aurora-cec-sleep.service

%files
%license LICENSE
%{_bindir}/aurora-cec
%{_unitdir}/aurora-cec@.service
%{_unitdir}/aurora-cec-sleep.service
%{_udevrulesdir}/70-aurora-cec.rules
%{_presetdir}/90-aurora-cec.preset
%{_datadir}/doc/aurora-cec/

%changelog
* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-4
- Refresh the aurora-platform source to 3ef4cd0df170. The CEC files are unchanged.

* Wed Dec 16 2026 Aurora Silicon <hey@djdev.me> - 0.1.13-3
- Follow aurora-firstboot to aurora-platform 0d7bb188f881.

* Sun Dec 13 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-2
- Refresh aurora-cec pin to aurora-silicon/aurora-platform f7123d2206. Drop 0001-cec-mixed-adapters.patch (merged upstream in aurora-platform#64).

* Tue Dec 08 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.13-1
- Package aurora-cec from aurora-platform 3d59ce93 (aurora-platform#32):
  HDMI-CEC TV power, input switch, and volume control on built-in HDMI ports.
