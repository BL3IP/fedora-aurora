import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NvidiaEgpuSpecTests(unittest.TestCase):
    def test_sources_pins_match_specs(self):
        pins = json.loads((ROOT / 'sources.json').read_text())
        for name in ('nvidia-open-aurora-dkms', 'aurora-nvidia-egpu', 'aurora-nvidia-egpu-upload-shadow'):
            spec = (ROOT / 'packages' / name / f'{name}.spec').read_text()
            with self.subTest(package=name):
                self.assertIn(pins[name]['commit'], spec)
                self.assertRegex(spec, rf"(?m)^Version:\s+{re.escape(pins[name]['version'])}$")

    def test_egpu_packages_are_opt_in(self):
        platform_spec = (ROOT / 'packages/aurora-platform/aurora-platform.spec').read_text()
        self.assertNotIn('aurora-nvidia-egpu', platform_spec)
        self.assertNotIn('nvidia-open-aurora-dkms', platform_spec)
        self.assertNotIn('aurora-nvidia-egpu-upload-shadow', platform_spec)

    def test_egpu_runtime_spec_gates_on_nvidia_userspace(self):
        spec = (ROOT / 'packages/aurora-nvidia-egpu/aurora-nvidia-egpu.spec').read_text()
        self.assertIn('Suggests: xorg-x11-drv-nvidia-libs', spec)
        self.assertIn('/usr/share/vulkan/icd.d/nvidia_icd.json', spec)
        self.assertIn('/etc/vulkan/icd.d/nvidia_icd.json', spec)

    def test_dkms_conf_and_apple_silicon_patch_present(self):
        pkg = ROOT / 'packages/nvidia-open-aurora-dkms'
        dkms = (pkg / 'dkms.conf').read_text()
        self.assertIn('PACKAGE_NAME="nvidia-open-aurora"', dkms)
        self.assertIn('TARGET_ARCH=aarch64', dkms)
        patch = (pkg / '0001-apple-silicon-16k-subpage-ioremap-np.patch').read_text()
        self.assertIn('ioremap_np', patch)
        self.assertIn('remap_pfn_range_offset', patch)
        self.assertIn('RM_PAGE_SIZE', patch)
        patch2 = (pkg / '0002-nvidia-drm-avoid-mode-config-mutex-deadlock-on-master-drop.patch').read_text()
        self.assertIn('DRM_MODESET_LOCK_ALL_BEGIN', patch2)
        self.assertIn('DRM_MODESET_LOCK_ALL_END', patch2)
        self.assertIn('cp_event_pending', patch2)


if __name__ == '__main__':
    unittest.main()
