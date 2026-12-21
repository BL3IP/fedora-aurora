%global commit 16766a1fcda88c2c4d97c142f5379a317069de98
%global installer_commit 6b6126d4a91da6ceb02a99e99c8666d8372cefc7
# Only these helpers run in macOS Recovery, where /usr/bin/sh is absent.
%global __brp_mangle_shebangs_exclude_from ^%{_prefix}/lib/aurora/aurora-(stage1-enrol|auth-pty)[.]sh$

Name: aurora-stub-tools
Version: 0.1.0
Release: 3%{?dist}
Summary: Aurora Silicon APFS and boot-stub upgrade tools
License: MIT OR GPL-2.0-only
URL: https://github.com/aurora-silicon/apfs
Source0: aurora-stub-tools-%{commit}.tar.gz
Source1: aurora-installer-%{installer_commit}.tar.gz
ExclusiveArch: aarch64
BuildRequires: rust >= 1.90
BuildRequires: cargo make python3 systemd-rpm-macros
BuildRequires: openssl >= 3.5
Requires: openssl >= 3.5
Requires: aurora-bless aurora-nvram bash coreutils curl e2fsprogs python3 systemd util-linux util-linux-core zstd
Recommends: cryptsetup
Provides: aurora-stub = %{version}-%{release}
Provides: apfuse = %{version}-%{release}
Provides: aurora-upgrade = %{version}-%{release}

%description
Command-line tools for inspecting APFS containers (apfuse) and staging or
verifying Aurora Linux macOS boot stub upgrades from Linux (aurora-stub,
aurora-upgrade, aurora-esp-check, and Recovery enrollment helpers).

%prep
%autosetup -n apfs-%{commit}
tar -xzf %{SOURCE1}

%build
cargo build --locked --release -p aurora-stub -p apfuse-cli

%check
cargo test --locked -p apfuse-cli
make -C aurora-installer-%{installer_commit}/tools/upgrade check
# Check after Fedora's buildroot processing, including brp-mangle-shebangs.
for helper in aurora-stage1-enrol.sh aurora-auth-pty.sh; do
    cmp "aurora-installer-%{installer_commit}/tools/upgrade/$helper" "%{buildroot}%{_prefix}/lib/aurora/$helper"
done

%install
mkdir -p %{buildroot}
# Testing is the beta channel: install-beta ships the 11 pinned Stage 1
# metadata keys and /etc/aurora/channel (beta). A stable package must not.
make -C crates/aurora-stub install-beta DESTDIR=%{buildroot}
install -Dm0755 target/release/apfuse %{buildroot}%{_bindir}/apfuse
install -Dm0644 /dev/stdin %{buildroot}/usr/lib/systemd/system-preset/85-aurora-upgrade.preset <<'EOF'
enable aurora-stub-finish.service
EOF
make -C aurora-installer-%{installer_commit}/tools/upgrade install DESTDIR=%{buildroot} PREFIX=/usr
install -Dm0644 \
  LICENSES/MIT.txt \
  LICENSES/GPL-2.0.txt \
  LICENSES/BSD-3-Clause-lzfse.txt \
  LICENSES/Unicode-3.0.txt \
  -t %{buildroot}%{_licensedir}/%{name}
install -Dm0644 aurora-installer-%{installer_commit}/tools/upgrade/README.md %{buildroot}%{_docdir}/%{name}/README.aurora-upgrade.md
install -Dm0644 docs/upgrade-stub.md %{buildroot}%{_docdir}/%{name}/upgrade-stub.md

%post
%systemd_post aurora-stub-finish.service

%preun
%systemd_preun aurora-stub-finish.service

%postun
%systemd_postun aurora-stub-finish.service

%files
%{_bindir}/aurora-stub
%{_bindir}/apfuse
%{_bindir}/aurora-upgrade
%{_bindir}/aurora_owner.py
%{_bindir}/aurora-esp-check
%{_prefix}/lib/aurora/aurora-stage1-enrol.sh
%{_prefix}/lib/aurora/aurora-auth-pty.sh
%{_prefix}/lib/systemd/system/aurora-stub-finish.service
/usr/lib/systemd/system-preset/85-aurora-upgrade.preset
%config(noreplace) %{_sysconfdir}/aurora/channel
%{_datadir}/aurora-stub
%doc %{_docdir}/%{name}/README.aurora-upgrade.md
%doc %{_docdir}/%{name}/upgrade-stub.md
%license %{_licensedir}/%{name}/MIT.txt
%license %{_licensedir}/%{name}/GPL-2.0.txt
%license %{_licensedir}/%{name}/BSD-3-Clause-lzfse.txt
%license %{_licensedir}/%{name}/Unicode-3.0.txt

%changelog
* Mon Dec 21 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-3
- aurora-stub: say when an upgrade needs root or a newer macOS, grow upgraded
  stubs to 6 GB and confirm an unknown running release (apfs 16766a1f).
- aurora-upgrade: recheck external power and both partition tables before
  writing, and keep the recovery steps on screen after a failure
  (aurora-installer 6b6126d4).

* Sat Dec 19 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-2
- Update aurora-stub and apfuse to aurora-silicon/apfs f7444325 (apfs#189,
  apfs#190): bind Stage 2 version/hash pairs with deferrable upgrade offers
  and support native macOS Aurora Installer boot.macho stubs in upgrade-aura,
  inspect, disarm, verify, and finalize.

* Fri Dec 18 2026 Ryan Murray <ryan@aurorasilicon.org> - 0.1.0-1
- Package aurora-stub and apfuse from aurora-silicon/apfs ceffd9e0 alongside
  aurora-upgrade, aurora_owner.py, aurora-esp-check, and Recovery shell helpers
  from aurora-silicon/aurora-installer ae7008f0, with beta Stage 1 metadata
  keys, /etc/aurora/channel (beta), and 85-aurora-upgrade.preset enabling
  aurora-stub-finish.service on install.
