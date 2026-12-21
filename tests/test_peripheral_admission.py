import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packages/aurora-firmware"
MT7932_FIRMWARE = (
    'mediatek/mt7932/IZUBA_WIFI_MT7932_patch_mcu_1_2_hdr.bin', 'mediatek/mt7932/IZUBA_W7932_2.bin',
    'mediatek/mt7932/ppr.bin', 'mediatek/mt7932/oca2.bin', 'mediatek/mt7932/wcal.bin',
    'mediatek/mt7932/config-original.bin', 'mediatek/MT7932B0_OS_TypeB_0.1.44.0_241001003711.bin',
    'mediatek/MT7932B1_OS_TypeB_0.1.133.0_260128190103.bin',
    'mediatek/MT7932_PTB_IzubaA_0.1.0.0_20251021141303.ptx', 'mediatek/j700-mt7932-btcal.bin',
    'mediatek/j700-mt7932-bdaddr.bin', 'mediatek/mt7932/policy/world-XZ.bin',
)




NEO = 'apple,j700\0apple,t8140\0'
M2 = 'apple,j413\0apple,t8112\0'


def device_tree(root, compatible, radio='pci14e4,4433', als_calibration=None, trackpad=True,
                trackpad_firmware=None):
    """A device tree in the shape of the live one: the parts the admission reads."""
    dt = root / 'dt'
    dt.mkdir(parents=True, exist_ok=True)

    def node(path, compatible, **properties):
        directory = dt / path
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'compatible').write_bytes(compatible.encode())
        for name, value in properties.items():
            (directory / name.replace('_', '-')).write_bytes(value.encode())
        return directory

    (dt / 'compatible').write_bytes(compatible.encode())
    soc = compatible.split('\0')[1].removeprefix('apple,')
    node('soc', 'simple-bus\0')
    wifi = '/soc/pcie@1cb0000000/pci@0,0/wifi@0,0'
    node(wifi.lstrip('/'), radio + '\0')
    (dt / 'aliases').mkdir(exist_ok=True)
    (dt / 'aliases/wifi0').write_bytes(wifi.encode() + b'\0')
    node('soc/aop@310c00000', f'apple,{soc}-aop\0')
    als = {} if als_calibration is None else {'firmware_name': als_calibration + '\0'}
    node('soc/aop@310c00000/als', f'apple,{soc}-aop-als\0apple,aop-als\0', **als)
    if trackpad:
        hid = node('soc/fifo@314b14000/input@8000', 'apple,dockchannel-hid\0')
        (hid / 'multi-touch').mkdir()
        if trackpad_firmware is not None:
            (hid / 'multi-touch/firmware-name').write_bytes(trackpad_firmware.encode() + b'\0')
    return dt


class PeripheralAdmissionTests(unittest.TestCase):
    def admit(self, root, compatible, bluetooth=False, **tree):
        dt = root / 'dt'
        if not dt.exists():
            device_tree(root, compatible, **tree)
        modprobe = root / 'modprobe'
        modprobe.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "$AURORA_TEST_CALLS"\n')
        modprobe.chmod(0o755)
        calls = root / 'module-calls'
        calls.unlink(missing_ok=True)
        env = dict(
            os.environ,
            AURORA_DT_ROOT=str(dt),
            AURORA_FIRMWARE_ROOT=str(root / 'firmware'),
            AURORA_MODPROBE=str(modprobe),
            AURORA_TEST_CALLS=str(calls),
            AURORA_ADMIT_BLUETOOTH='1' if bluetooth else '0',
        )
        script = PACKAGE / 'aurora-peripheral-firmware.sh'
        result = subprocess.run(['bash', str(script)], check=True, env=env, capture_output=True)
        return calls.read_text().splitlines(), result.stderr

    @staticmethod
    def firmware(root, *names):
        for name in names:
            path = root / 'firmware' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixture')

    def neo(self, root):
        device_tree(root, NEO, radio='pci14c3,7932', als_calibration='apple/j700-aop-als-cal.bin',
                    trackpad_firmware='apple/tpmtfw-j700.bin')

    def test_neo_keyboard_probe_follows_firmware_admission(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.neo(root)
            self.firmware(root, 'apple/tpmtfw-j700.bin')
            calls, stderr = self.admit(root, NEO)
            self.assertEqual(calls, ['dockchannel-hid'])
            self.assertNotIn(b'trackpad firmware', stderr)
            self.assertIn(b'ALS calibration apple/j700-aop-als-cal.bin missing', stderr)

            (root / 'firmware/apple/tpmtfw-j700.bin').unlink()
            calls, stderr = self.admit(root, NEO)
            self.assertIn(b'trackpad firmware apple/tpmtfw-j700.bin missing', stderr)
            self.assertEqual(calls, ['dockchannel-hid'])

    def test_neo_admits_aop_and_radio_once_their_firmware_is_in_place(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.neo(root)
            self.firmware(root, 'apple/tpmtfw-j700.bin', 'apple/j700-aop-als-cal.bin', *MT7932_FIRMWARE)
            calls, stderr = self.admit(root, NEO)
            self.assertEqual(calls, ['dockchannel-hid', 'aop', 'mt7932-fullmac'], stderr)
            calls, stderr = self.admit(root, NEO, bluetooth=True)
            self.assertEqual(calls, ['dockchannel-hid', 'aop', 'mt7932-fullmac', 'mt7932_bt_pcie'], stderr)

            (root / 'firmware' / MT7932_FIRMWARE[0]).unlink()
            calls, stderr = self.admit(root, NEO)
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertIn(b'required firmware is missing: ' + MT7932_FIRMWARE[0].encode(), stderr)

    def test_neo_admits_27_2_and_stable_bt_firmware_names(self):
        base = [
            f for f in MT7932_FIRMWARE
            if not f.startswith(('mediatek/MT7932B0_', 'mediatek/MT7932B1_', 'mediatek/MT7932_PTB_'))
        ]
        # 27.2 (26B123) versioned B1 name alongside B0 and PTX.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.neo(root)
            self.firmware(
                root, 'apple/tpmtfw-j700.bin', 'apple/j700-aop-als-cal.bin', *base,
                'mediatek/MT7932B0_OS_TypeB_0.1.44.0_241001003711.bin',
                'mediatek/MT7932B1_OS_TypeB_2.0.177.0_260706180356.bin',
                'mediatek/MT7932_PTB_IzubaA_0.1.0.0_20251021141303.ptx',
            )
            calls, stderr = self.admit(root, NEO, bluetooth=True)
            self.assertEqual(calls, ['dockchannel-hid', 'aop', 'mt7932-fullmac', 'mt7932_bt_pcie'], stderr)

            (root / 'firmware/mediatek/MT7932B1_OS_TypeB_2.0.177.0_260706180356.bin').unlink()
            calls, stderr = self.admit(root, NEO, bluetooth=True)
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertIn(b'required firmware is missing: mediatek/mt7932/bt-b1.bin', stderr)

        # Stable unversioned Bluetooth aliases accepted by mt7932_bt_pcie.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.neo(root)
            self.firmware(
                root, 'apple/tpmtfw-j700.bin', 'apple/j700-aop-als-cal.bin', *base,
                'mediatek/mt7932/bt-b0.bin', 'mediatek/mt7932/bt-b1.bin', 'mediatek/mt7932/bt-ptb.ptx',
            )
            calls, stderr = self.admit(root, NEO, bluetooth=True)
            self.assertEqual(calls, ['dockchannel-hid', 'aop', 'mt7932-fullmac', 'mt7932_bt_pcie'], stderr)

    def test_neo_without_als_calibration_gets_aop_after_root_extraction(self):
        # The speakers, headphone jack and microphone need aop too, so a
        # missing light sensor file holds it back in the initramfs only.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.neo(root)
            self.firmware(root, 'apple/tpmtfw-j700.bin')
            calls, stderr = self.admit(root, NEO)
            self.assertNotIn('aop', calls)
            self.assertIn(b'AOP probe deferred', stderr)
            calls, stderr = self.admit(root, NEO, bluetooth=True)
            self.assertIn('aop', calls)
            self.assertIn(b'ALS calibration apple/j700-aop-als-cal.bin missing; the ambient light sensor stays off', stderr)

    def test_selection_follows_the_device_tree_not_the_board(self):
        # The same board name with a Broadcom radio and an ALS that names no
        # calibration file: aop loads and the MT7932 drivers stay out.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls, stderr = self.admit(root, NEO)
            self.assertEqual(calls, ['dockchannel-hid', 'aop'], stderr)
        # An MT7932 behind wifi0 on another board is admitted as on the Neo.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.firmware(root, 'apple/tpmtfw-j413.bin', *MT7932_FIRMWARE)
            calls, stderr = self.admit(root, M2, radio='pci14c3,7932', trackpad_firmware='apple/tpmtfw-j413.bin')
            self.assertEqual(calls, ['dockchannel-hid', 'aop', 'mt7932-fullmac'], stderr)

    def test_other_macs_keep_their_keyboard_driver(self):
        # M2 and later MacBooks use the same driver; desktops only load it.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.firmware(root, 'apple/tpmtfw-j413.bin')
            calls, stderr = self.admit(root, M2, trackpad_firmware='apple/tpmtfw-j413.bin')
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertNotIn(b'trackpad firmware', stderr)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls, stderr = self.admit(root, M2, trackpad_firmware='apple/tpmtfw-j413.bin')
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertIn(b'trackpad firmware apple/tpmtfw-j413.bin missing', stderr)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls, stderr = self.admit(root, 'apple,j274\0apple,t8103\0', trackpad=False)
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertNotIn(b'trackpad firmware', stderr)

    def test_trackpad_firmware_is_the_one_its_node_names(self):
        # The multi-touch node's firmware-name decides the file, not the board.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.firmware(root, 'apple/tpmtfw-j700.bin')
            calls, stderr = self.admit(root, NEO, trackpad_firmware='apple/tpmtfw-j413.bin')
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertIn(b'trackpad firmware apple/tpmtfw-j413.bin missing', stderr)
            self.assertNotIn(b'tpmtfw-j700', stderr)

            vendor = root / 'firmware/vendor/apple/tpmtfw-j413.bin'
            vendor.parent.mkdir(parents=True)
            vendor.write_bytes(b'fixture')
            calls, stderr = self.admit(root, NEO)
            self.assertNotIn(b'trackpad firmware', stderr)
        # Without the property the driver sends no firmware: nothing to check,
        # even with no trackpad file for the board.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            calls, stderr = self.admit(root, M2)
            self.assertEqual(calls, ['dockchannel-hid', 'aop'])
            self.assertNotIn(b'trackpad firmware', stderr)

    def test_keyboard_driver_autoload_waits_for_admission(self):
        blacklist = (PACKAGE / "aurora-firmware-order.conf").read_text().splitlines()
        self.assertIn("blacklist dockchannel-hid", blacklist)
        setup = (PACKAGE / "module-setup.sh").read_text()
        self.assertRegex(setup, r"(?m)^installkernel\(\) \{ instmods .*\bdockchannel-hid\b")
        # aurora-firmware unpacks the target Mac's firmware in its pre-udev 10 hook.
        self.assertIn("depends() { echo aurora-firmware; }", setup)
        self.assertIn('inst_hook pre-udev 20 "$moddir/admit-peripherals.sh"', setup)


# dracut's getarg, info and warn, as the hooks see them.
DRACUT_STUBS = r"""
getarg() {
    found=1
    for word in $AURORA_TEST_CMDLINE; do
        case $word in "$1"*) value=${word#"$1"}; found=0 ;; esac
    done
    [ "$found" = 0 ] && printf '%s\n' "$value"
    return "$found"
}
info() { echo "$@" >&2; }
warn() { echo "$@" >&2; }
"""


class VendorFirmwareHandoffTests(unittest.TestCase):
    """The initrd's pre-udev hooks, ending with Asahi's firmware loader."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "initrd"
        (self.root / "proc/device-tree/chosen").mkdir(parents=True)
        (self.root / "proc/device-tree/chosen/asahi,efi-system-partition").write_bytes(b"uuid\0")
        (self.root / "sys/bus/platform/drivers/nvme-apple/a.nvme/nvme/nvme0/nvme0n1").mkdir(parents=True)
        functions = self.root / "usr/share/aurora-vendor-firmware/functions.sh"
        functions.parent.mkdir(parents=True)
        # The ESP below stands in for the mounted one. Like the real
        # mount_sys_esp on a quiet boot, it mounts and then returns 1: its
        # last command is info, whose test fails when it stays quiet.
        functions.write_text('mount_sys_esp() {\n'
                             '    mkdir -p "$1"\n'
                             '    [ -e "$AURORA_INITRD_ROOT/esp-fails" ] ||\n'
                             '        echo "/dev/nvme0n1p1 $1 vfat rw 0 0" >> "$AURORA_INITRD_ROOT/proc/mounts"\n'
                             '    return 1\n'
                             '}\n')
        (self.root / "proc/mounts").write_text("")
        self.bin = Path(directory.name) / "bin"
        self.bin.mkdir()
        for tool in ("modprobe", "umount", "sleep"):
            (self.bin / tool).write_text("#!/bin/sh\n")
            (self.bin / tool).chmod(0o755)
        self.esp = self.root / "run/.system-efi"
        self.archive = self.esp / "vendorfw/firmware.cpio"
        self.archive.parent.mkdir(parents=True)
        self.make_archive({"vendorfw/apple/tpmtfw-j700.bin": b"trackpad"})
        self.digest = "sha256:" + hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def make_archive(self, files):
        with tempfile.TemporaryDirectory() as temporary:
            names = []
            for name, data in files.items():
                path = Path(temporary) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                # Directories first, as in the installer's archive.
                parents = [str(parent) for parent in reversed(Path(name).parents) if str(parent) != "."]
                names += [parent for parent in parents if parent not in names] + [name]
            with self.archive.open("wb") as archive:
                subprocess.run(["cpio", "--quiet", "-o", "-H", "newc"], cwd=temporary, check=True,
                               input="\n".join(names).encode(), stdout=archive)

    def boot(self, cmdline):
        setup = (PACKAGE / "module-setup.sh").read_text()
        hooks = sorted((int(priority), name) for priority, name in
                       re.findall(r'inst_hook pre-udev (\d+) "\$moddir/([^"]+)"', setup))
        stderr = b""
        for priority, name in hooks:
            if priority >= 10:
                break
            env = dict(os.environ, AURORA_INITRD_ROOT=str(self.root), AURORA_TEST_CMDLINE=cmdline,
                       PATH=f"{self.bin}:{os.environ['PATH']}")
            # Hooks share dracut's shell, and its root variable.
            script = DRACUT_STUBS + 'root=block:/dev/root; . "$0"; [ "$root" = block:/dev/root ]'
            result = subprocess.run(["sh", "-c", script, str(PACKAGE / name)],
                                    check=True, env=env, capture_output=True)
            stderr += result.stderr
        # Asahi's pre-udev 10 loader: firmware already in /vendorfw was
        # loaded by the boot loader; otherwise unpack the ESP's archive.
        if not (self.root / "vendorfw").exists():
            with self.archive.open("rb") as archive:
                subprocess.run(["cpio", "--quiet", "-i"], cwd=self.root, check=True, stdin=archive)
        return stderr

    def firmware(self):
        vendorfw = self.root / "vendorfw"
        return sorted(str(path.relative_to(vendorfw)) for path in vendorfw.rglob("*") if path.is_file())

    def test_signed_boot_unpacks_the_archive_it_binds(self):
        (self.root / "vendorfw").mkdir()
        (self.root / "vendorfw/stale.bin").write_bytes(b"not from this boot")
        stderr = self.boot(f"quiet aurora.vendorfw={self.digest} lockdown=integrity")
        self.assertNotIn(b"<3>", stderr)
        self.assertEqual(self.firmware(), ["apple/tpmtfw-j700.bin"])
        self.assertEqual((self.root / "vendorfw/apple/tpmtfw-j700.bin").read_bytes(), b"trackpad")
        self.assertFalse((self.root / "run/.aurora-vendorfw.cpio").exists())

    def test_signed_boot_takes_either_esp_property_name(self):
        # LEGACY-ASAHI(2027-02-28): aura before the rename writes only asahi,efi-system-partition
        # (setUp); aurora,efi-system-partition alone works too; neither loads nothing.
        chosen = self.root / "proc/device-tree/chosen"
        (chosen / "asahi,efi-system-partition").unlink()
        stderr = self.boot(f"quiet aurora.vendorfw={self.digest}")
        self.assertIn(b"no aurora,efi-system-partition", stderr)
        self.assertEqual(self.firmware(), [])
        (chosen / "aurora,efi-system-partition").write_bytes(b"uuid\0")
        self.boot(f"quiet aurora.vendorfw={self.digest}")
        self.assertEqual(self.firmware(), ["apple/tpmtfw-j700.bin"])

    def test_signed_boot_refuses_a_changed_archive(self):
        self.make_archive({"vendorfw/apple/tpmtfw-j700.bin": b"changed", "etc/initrd-release": b"changed"})
        stderr = self.boot(f"aurora.vendorfw={self.digest}")
        self.assertIn(b"<3>Aurora: the vendor firmware on the ESP does not match the digest", stderr)
        self.assertEqual(self.firmware(), [])
        self.assertFalse((self.root / "etc/initrd-release").exists())

    def test_signed_boot_that_cannot_mount_the_esp_refuses_it(self):
        (self.root / "esp-fails").write_text("")
        stderr = self.boot(f"quiet aurora.vendorfw={self.digest}")
        self.assertIn(b"Aurora: cannot mount the system ESP", stderr)
        self.assertEqual(self.firmware(), [])

    def test_signed_boot_without_a_trusted_archive_refuses_it(self):
        for value in ["none", "", self.digest.upper(), self.digest[:-1], "sha512:" + self.digest[7:]]:
            with self.subTest(value=value):
                (self.root / "vendorfw").mkdir(exist_ok=True)
                stderr = self.boot(f"aurora.vendorfw={value}")
                self.assertIn(b"<3>Aurora: this signed boot trusts no vendor firmware archive", stderr)
                self.assertEqual(self.firmware(), [])

    def test_unsigned_boot_keeps_the_asahi_loader(self):
        stderr = self.boot("quiet rhgb")
        self.assertEqual(stderr, b"")
        self.assertEqual(self.firmware(), ["apple/tpmtfw-j700.bin"])

    def test_hook_carries_its_tools(self):
        setup = (PACKAGE / "module-setup.sh").read_text()
        tools = re.search(r"inst_multiple (.*)", setup).group(1).split()
        for tool in ["cp", "rm", "mkdir", "cpio", "sha256sum", "seq", "sleep", "umount", "modprobe"]:
            self.assertIn(tool, tools)
        spec = (PACKAGE / "aurora-firmware.spec").read_text()
        self.assertIn("verify-vendor-firmware.sh", spec)

    def test_hook_sources_the_functions_the_initramfs_carries(self):
        # J473 row at 72172a47: the hook sourced /usr/share/asahi-scripts,
        # a rootfs-only link the initramfs lacks, so every signed boot
        # failed to mount the ESP. The aurora-firmware module copies
        # /usr/share/aurora-vendor-firmware directly.
        hook = (PACKAGE / "verify-vendor-firmware.sh").read_text()
        self.assertNotIn("/usr/share/asahi-scripts/", hook)
        self.assertIn('. "$root/usr/share/aurora-vendor-firmware/functions.sh"', hook)
        vendor = (PACKAGE.parent / "aurora-vendor-firmware/aurora-vendor-firmware.spec").read_text()
        self.assertIn("%{buildroot}%{_datadir}/aurora-vendor-firmware/functions.sh", vendor)
        setup = (PACKAGE.parent / "aurora-vendor-firmware/99aurora-firmware-module-setup.sh").read_text()
        self.assertIn('aurorafwdir="/usr/share/aurora-vendor-firmware"', setup)
        loader = (PACKAGE.parent / "aurora-vendor-firmware/load-aurora-firmware.sh").read_text()
        self.assertIn(". /usr/share/aurora-vendor-firmware/functions.sh", loader)
        self.assertNotIn(":: Asahi", loader)
        installer = (PACKAGE.parent / "aurora-vendor-firmware/install-aurora-firmware.sh").read_text()
        self.assertNotIn(":: Asahi", installer)

    def test_vendor_functions_esp_uuid_prefers_aurora_and_skips_degenerate(self):
        functions = PACKAGE.parent / "aurora-vendor-firmware/functions.sh"
        good = "5a1e0001-0000-4000-8000-00000000e5b0"
        other = "6b2f0002-0000-4000-8000-00000000e5b1"
        cases = (
            ("aurora only", good.encode() + b"\0", None, good),
            ("asahi only", None, good.encode() + b"\0", good),
            ("both valid aurora wins", good.encode() + b"\0", other.encode() + b"\0", good),
            ("empty aurora falls back", b"", good.encode() + b"\0", good),
            ("nul aurora falls back", b"\0", good.encode() + b"\0", good),
            ("leading nul aurora falls back", b"\0" + other.encode(), good.encode() + b"\0", good),
            ("whitespace aurora falls back", b"  \t\n\0", good.encode() + b"\0", good),
            ("malformed aurora falls back", b"not-a-uuid\0", good.encode() + b"\0", good),
        )
        for name, aurora_val, asahi_val, expected in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                chosen = root / "proc/device-tree/chosen"
                chosen.mkdir(parents=True)
                if aurora_val is not None:
                    (chosen / "aurora,efi-system-partition").write_bytes(aurora_val)
                if asahi_val is not None:
                    (chosen / "asahi,efi-system-partition").write_bytes(asahi_val)
                res = subprocess.run(
                    ["sh", "-c", f'. "{functions}" && aurora_chosen_esp_uuid'],
                    env=dict(os.environ, AURORA_INITRD_ROOT=str(root)),
                    capture_output=True, text=True,
                )
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(res.stdout.strip(), expected)


if __name__ == "__main__":
    unittest.main()
