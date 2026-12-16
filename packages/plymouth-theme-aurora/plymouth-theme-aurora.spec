Name: plymouth-theme-aurora
Version: 1
Release: 13%{?dist}
Summary: Aurora boot splash: the bootloader's logo, kept in place, with the distribution's branding
# The spinner and watermark images come from the distribution's spinner theme
# (ImageDir); this package adds the script, aura's logos, and native 1x/2x
# password prompt assets.
License: MIT
URL: https://github.com/aurora-silicon/fedora-aurora
BuildArch: noarch
# Renderer removal must detach the script plugin before its keyboard is freed.
# Both Fedora carries provide this after fixing the core and script plugin.
Requires: plymouth(script-keyboard-lifetime) >= 1
Requires: plymouth-plugin-script
Requires: plymouth-plugin-label
Requires: plymouth-theme-spinner
Requires: font(cantarell)
Requires(post): plymouth-scripts
Requires(postun): plymouth-scripts

Source100: aurora.plymouth
Source101: aurora.script
# Byte-identical to aura's data/aurora_128.png and data/aurora_256.png, the logos
# aura draws on other displays and on Retina panels.
Source102: aurora-logo-128.png
Source103: aurora-logo-256.png
Source104: aurora-plymouth
Source105: aurora-plymouth.conf
Source106: module-setup.sh
Source107: prepare.sh
Source108: test_geometry.py
Source109: aurora-entry-1x.png
Source110: aurora-entry-2x.png
Source111: aurora-lock-1x.png
Source112: aurora-lock-2x.png
Source113: aurora-bullet-1x.png
Source114: aurora-bullet-2x.png
BuildRequires: python3
BuildRequires: systemd-rpm-macros
Requires: coreutils
Requires: dracut
Requires(posttrans): grubby

%description
The Aurora boot splash. aura (the bootloader) draws the Aurora logo centred on a
black screen and U-Boot leaves it there; this theme draws the same image, at the
same size and place on every panel, so the logo stays still from power-on until
the login screen. The spinner sits below it and the distribution's own branding
(the spinner theme's watermark, Fedora's on Fedora) at the bottom. Disk
passwords are asked on the same screen. Press Esc to see the boot messages.

%prep

%build

%install
d=%{buildroot}%{_datadir}/plymouth/themes/aurora
install -Dm644 %{SOURCE100} $d/aurora.plymouth
install -Dm644 %{SOURCE101} $d/aurora.script
install -Dm644 %{SOURCE102} $d/aurora-logo-128.png
install -Dm644 %{SOURCE103} $d/aurora-logo-256.png
install -Dm644 %{SOURCE109} $d/aurora-entry-1x.png
install -Dm644 %{SOURCE110} $d/aurora-entry-2x.png
install -Dm644 %{SOURCE111} $d/aurora-lock-1x.png
install -Dm644 %{SOURCE112} $d/aurora-lock-2x.png
install -Dm644 %{SOURCE113} $d/aurora-bullet-1x.png
install -Dm644 %{SOURCE114} $d/aurora-bullet-2x.png
install -Dm755 %{SOURCE104} %{buildroot}%{_libexecdir}/aurora-plymouth
install -Dm644 %{SOURCE105} %{buildroot}%{_unitdir}/plymouth-start.service.d/aurora-plymouth.conf
install -Dm755 %{SOURCE106} %{buildroot}%{_prefix}/lib/dracut/modules.d/96aurora-plymouth/module-setup.sh
install -Dm755 %{SOURCE107} %{buildroot}%{_prefix}/lib/dracut/modules.d/96aurora-plymouth/prepare.sh

%check
python3 %{SOURCE108} %{_sourcedir}

%post
conf=%{_sysconfdir}/plymouth/plymouthd.conf
# Make Aurora the splash while the current one is a stock Fedora default (none
# chosen, or bgrt, spinner or charge, which Fedora's own scriptlets set), on new
# images and on installs updated from before this theme. Any other theme is the
# owner's choice and stays.
case "$(%{_bindir}/plymouth-set-default-theme 2>/dev/null)" in
  ''|bgrt|spinner|charge)
    %{_bindir}/plymouth-set-default-theme aurora || : ;;
esac
# The theme draws in device pixels, so the logo matches aura's to the pixel;
# Plymouth's own 2x scale on Retina panels would double it. An owner's own
# DeviceScale wins.
if [ "$(%{_bindir}/plymouth-set-default-theme 2>/dev/null)" = aurora ] &&
   ! grep -qs '^[[:space:]]*DeviceScale[[:space:]]*=' $conf; then
  sed -i '/^[[:space:]]*\[Daemon\][[:space:]]*$/a # Set by plymouth-theme-aurora, which draws in device pixels\nDeviceScale=1' $conf || :
fi
# The splash runs from the initramfs, which holds its own copy of the theme
# and of plymouthd.conf: rebuild it whenever Aurora is the splash, on an
# update too, or the boot keeps showing the previous theme files.
if [ "$(%{_bindir}/plymouth-set-default-theme 2>/dev/null)" = aurora ]; then
  mkdir -p %{_localstatedir}/lib/rpm-state
  touch %{_localstatedir}/lib/rpm-state/plymouth-theme-aurora-initrd
fi

%posttrans
# aura names a debug UART as the device tree's stdout-path only on a debug
# boot (aura-debug, aura-console or chosen.aura,serial-console=1), so a normal
# boot has no serial console and Plymouth keeps its graphical view without
# plymouth.ignore-serial-consoles. Earlier releases added that argument to
# every boot entry; take it out once, so a later owner's choice stays.
# The boot loader that started this system decides, not a package: the
# argument goes only when the running device tree names no serial console
# (no stdout-path, or one that is the display). That says nothing about the
# aura version: U-Boot points stdout-path at the framebuffer whenever it
# finds a keyboard. While a serial console is named (a debug boot, a
# debugusb tether) the argument stays and a later update tries again.
removed=%{_localstatedir}/lib/aurora/plymouth-serial-arg-removed
cmdline=%{_sysconfdir}/kernel/cmdline
dt=/sys/firmware/devicetree/base
carries() { grep -qE '(^|[[:space:]"])plymouth\.ignore-serial-consoles([[:space:]"]|$)'; }
# True unless the running device tree shows that no serial port is the
# console: no stdout-path, or one that names the framebuffer, as U-Boot's
# does. stdout-path is a node path or an alias, then optional ":options".
serial_stdout() {
  [ -d $dt/chosen ] || return 0
  stdout=$dt/chosen/stdout-path
  [ -e $stdout ] || stdout=$dt/chosen/linux,stdout-path
  [ -e $stdout ] || return 1
  node=$(tr -d '\0' < $stdout | sed 's/:.*//')
  [ -n "$node" ] || return 1
  case $node in
    /*) ;;
    *) [ -e "$dt/aliases/$node" ] || return 0
       node=$(tr -d '\0' < "$dt/aliases/$node") ;;
  esac
  # U-Boot writes /chosen/framebuffer for the node framebuffer@<address>.
  for node in "$dt$node" "$dt$node"@*; do
    [ -e "$node/compatible" ] || continue
    ! tr '\0' '\n' < "$node/compatible" | grep -qx simple-framebuffer
    return
  done
  return 0
}
# The marker is written only after a successful read of every boot entry
# shows the argument gone from them and from /etc/kernel/cmdline. A failed
# read or update leaves it unwritten, so a later update tries again.
if [ ! -e $removed ] && entries=$(%{_sbindir}/grubby --info=ALL 2>/dev/null); then
  present() {
    { [ -f $cmdline ] && carries < $cmdline; } ||
      echo "$entries" | grep -E '^args=' | carries
  }
  if present && ! serial_stdout; then
    %{_sbindir}/grubby --update-kernel=ALL --remove-args=plymouth.ignore-serial-consoles || :
    entries=$(%{_sbindir}/grubby --info=ALL 2>/dev/null) ||
      entries='args="plymouth.ignore-serial-consoles"'
  fi
  if ! present; then
    mkdir -p "$(dirname $removed)" && touch $removed || :
  fi
fi
# Rebuild the initramfs once per transaction when asked above, on a running
# system; an image build makes its own initramfs afterwards.
flag=%{_localstatedir}/lib/rpm-state/plymouth-theme-aurora-initrd
if [ -e $flag ]; then
  rm -f $flag
  # Rebuild only the initramfs images that exist. A kernel whose boot files
  # kernel-install has not written yet gets its initramfs, with this theme,
  # when it does; "dracut --regenerate-all" would guess a location for it
  # (/boot/efi/<machine-id>/<version>) and fail. A failed rebuild leaves the
  # previous initramfs in place and must not fail the update: say so.
  if [ -d /run/systemd/system ]; then
    failed=
    for modules in /usr/lib/modules/*/; do
      kver=$(basename "$modules")
      image=/boot/initramfs-$kver.img
      [ -f "$image" ] || continue
      [ -e "${modules}modules.dep" ] || [ -e "${modules}modules.dep.bin" ] || continue
      dracut -f "$image" "$kver" || failed="$failed $kver"
    done
    if [ -n "$failed" ]; then
      echo "plymouth-theme-aurora: could not rebuild the initramfs of kernel(s)$failed; they show the previous splash until \"sudo dracut -f --kver <version>\" succeeds" >&2
    fi
  fi
fi

%postun
if [ $1 -eq 0 ]; then
  conf=%{_sysconfdir}/plymouth/plymouthd.conf
  sed -i '/^# Set by plymouth-theme-aurora, which draws in device pixels$/{N;/\nDeviceScale=1$/d}' $conf 2>/dev/null || :
  if [ "$(%{_bindir}/plymouth-set-default-theme 2>/dev/null)" = aurora ]; then
    %{_bindir}/plymouth-set-default-theme --reset || :
  fi
fi

%files
%dir %{_datadir}/plymouth/themes/aurora
%{_datadir}/plymouth/themes/aurora/aurora.plymouth
%{_datadir}/plymouth/themes/aurora/aurora.script
%{_datadir}/plymouth/themes/aurora/aurora-logo-128.png
%{_datadir}/plymouth/themes/aurora/aurora-logo-256.png
%{_datadir}/plymouth/themes/aurora/aurora-entry-1x.png
%{_datadir}/plymouth/themes/aurora/aurora-entry-2x.png
%{_datadir}/plymouth/themes/aurora/aurora-lock-1x.png
%{_datadir}/plymouth/themes/aurora/aurora-lock-2x.png
%{_datadir}/plymouth/themes/aurora/aurora-bullet-1x.png
%{_datadir}/plymouth/themes/aurora/aurora-bullet-2x.png

%{_libexecdir}/aurora-plymouth
%{_unitdir}/plymouth-start.service.d/aurora-plymouth.conf
%{_prefix}/lib/dracut/modules.d/96aurora-plymouth

%changelog
* Mon Dec 07 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-13
- Rebuild only the initramfs images that exist in /boot, never fail the
  update over a rebuild: "dracut -f --regenerate-all" also built images for
  kernels kernel-install had not finished, at /boot/efi/<machine-id>, failed,
  and failed the package transaction.

* Sun Dec 06 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-12
- Ship native 1x and 2x Aurora password prompt assets (entry field, lock icon,
  and passphrase bullet) instead of upscaling the stock spinner theme assets.

* Sat Dec 05 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-11
- Stop adding plymouth.ignore-serial-consoles: aura (1.0.0b5 and later)
  keeps a debug UART out of stdout-path on normal boots, so there is no
  serial console for Plymouth to give way to. The argument is removed once
  from installed boot entries and /etc/kernel/cmdline, and only when the
  running device tree names no serial console as stdout-path; while it
  names one (a debug boot, a debugusb tether) the argument stays and a
  later update tries again.

* Mon Nov 30 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-10
- Clear password bullets when Plymouth returns to the normal splash.

* Fri Nov 20 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-9
- Report a failed initramfs rebuild instead of discarding its output and
  status.

* Tue Nov 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-8
- Add plymouth.ignore-serial-consoles to boot entries that lack it even when
  /etc/kernel/cmdline already has it.

* Tue Nov 10 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-7
- Rebuild the initramfs on updates as well: it holds its own copy of the
  theme and plymouthd.conf, so an updated system kept booting the previous
  splash (an older theme drew the logo twice aura's size on Retina panels).

* Tue Nov 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-6
- Add plymouth.ignore-serial-consoles to installed systems that boot with
  rhgb: the Neo's DockChannel console made Plymouth show its text view, so
  the splash and the graphical disk passphrase entry never appeared.

* Tue Nov 03 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-5
- Switch to the Aurora splash on update when the current theme is a stock
  default (bgrt, spinner or charge) and rebuild the initramfs; an owner's
  other theme stays.

* Mon Nov 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-4
- Keep the logo at aura's physical position when notch rows are hidden.
- Read the live device tree before Plymouth starts on each boot.
- Share the crash fix that removes caps-lock polling from the theme.

* Mon Nov 02 2026 Ryan Murray <ryan@aurorasilicon.org> - 1-3
- Require Plymouth's renderer keyboard lifetime fix for safe splash hide.
- Avoid keyboard access in the theme.

* Sun Nov 01 2026 Aurora Silicon <hey@djdev.me> - 1-2
- Draw the logo at aura's size and place on every panel: 256 px on Retina
  panels and 128 px elsewhere, in device pixels. Plymouth's 2x scale had
  doubled it on the 14 and 16 inch MacBook Pros.
- Show the distribution's own branding at the bottom, from the spinner
  theme's watermark, as the stock splash does.
- Use the script plugin; the spinner and password entry still come from the
  spinner theme.

* Sun Nov 01 2026 Aurora Silicon <hey@djdev.me> - 1-1
- Initial package: the aura logo, centred, with the spinner below it.
