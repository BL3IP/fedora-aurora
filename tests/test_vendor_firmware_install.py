"""Exercise the dracut cleanup hook without mounting anything on the host."""

from pathlib import Path
import subprocess
import tempfile
import unittest


HOOK = (Path(__file__).resolve().parents[1] /
        'packages/aurora-vendor-firmware/install-aurora-firmware.sh')


class VendorFirmwareInstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'sysroot/lib/firmware/vendor'
        self.target.mkdir(parents=True)
        source = self.root / 'vendorfw'
        source.mkdir()
        (source / 'device.bin').write_bytes(b'fixture')
        (source / '.vendorfw.manifest').write_text('device.bin\n')

    def handoff(self, mount_status):
        hook = self.root / 'cleanup.sh'
        hook.write_text(HOOK.read_text().replace('/sysroot/', './sysroot/')
                        .replace('/vendorfw/', './vendorfw/'))
        return subprocess.run(['sh', '-c', '''
            getarg() { :; }
            info() { :; }
            warn() { echo "$*" >&2; }
            mount() { return "$status"; }
            status=$1
            . ./cleanup.sh
        ''', 'sh', str(mount_status)], cwd=self.root, capture_output=True, text=True)

    def test_failed_mount_leaves_the_underlying_root_untouched(self):
        (self.target / 'device.bin').write_bytes(b'original')
        result = self.handoff(32)
        self.assertEqual((self.target / 'device.bin').read_bytes(), b'original')
        self.assertFalse((self.target / '.vendorfw.manifest').exists())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('tmpfs', result.stderr)

    def test_success_copies_firmware_and_manifest(self):
        result = self.handoff(0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.target / 'device.bin').read_bytes(), b'fixture')
        self.assertEqual((self.target / '.vendorfw.manifest').read_text(), 'device.bin\n')
