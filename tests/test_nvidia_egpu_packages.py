import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NvidiaEgpuSpecTests(unittest.TestCase):
    def test_sources_pins_match_specs(self):
        pins = json.loads((ROOT / 'sources.json').read_text())
        for name in ('nvidia-open-aurora-dkms', 'aurora-nvidia-egpu'):
            spec = (ROOT / 'packages' / name / f'{name}.spec').read_text()
            with self.subTest(package=name):
                self.assertIn(pins[name]['commit'], spec)
                self.assertRegex(spec, rf"(?m)^Version:\s+{re.escape(pins[name]['version'])}$")

    def test_egpu_packages_are_opt_in(self):
        platform_spec = (ROOT / 'packages/aurora-platform/aurora-platform.spec').read_text()
        self.assertNotIn('aurora-nvidia-egpu', platform_spec)
        self.assertNotIn('nvidia-open-aurora-dkms', platform_spec)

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

    def test_dkms_applies_the_tunnel_patches_in_order(self):
        pkg = ROOT / 'packages/nvidia-open-aurora-dkms'
        spec = (pkg / f'{pkg.name}.spec').read_text()
        self.assertIn('%autosetup -p1', spec)
        patches = re.findall(r'^Patch(\d+):\s+(\S+)$', spec, re.M)
        self.assertEqual([int(n) for n, _ in patches], list(range(len(patches))))
        paths = [pkg / name for _, name in patches]
        self.assertEqual(paths, sorted(pkg.glob('*.patch')))
        additions = '\n'.join(line[1:] for path in paths
                              for line in path.read_text().splitlines()
                              if line.startswith('+') and not line.startswith('+++'))
        self.assertIn('case RM_PAGE_SIZE_16K:', additions)
        self.assertIn('pci_dev->msi_cap && pci_msi_enabled()', additions)
        self.assertIn('nv_treat_missing_irq_as_error(pci_dev)', additions)
        self.assertIn('PDB_PROP_CL_DISABLE_IOMAP_WC, NV_TRUE', additions)
        # Both the setup table and the ARM allowlist need each tunnel ID.
        for port in ('100F', '101A'):
            entry = rf'PCI_VENDOR_ID_APPLE,\s+0x{port},\s+CS_APPLE_PCIE_TUNNEL_ROOT_PORT'
            self.assertEqual(len(re.findall(entry, additions)), 2, port)


if __name__ == '__main__':
    unittest.main()
