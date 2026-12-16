import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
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


class DkmsPostTests(unittest.TestCase):
    def run_post(self, count, *, registered=False, fail='', headers=True):
        pkg = ROOT / 'packages/nvidia-open-aurora-dkms'
        spec = (pkg / f'{pkg.name}.spec').read_text()
        post = spec.split('%post\n', 1)[1].split('%preun\n', 1)[0]
        name = re.search(r'^%global dkms_name (\S+)', spec, re.M)[1]
        version = re.search(r'^Version:\s+(\S+)', spec, re.M)[1]
        conf = (pkg / 'dkms.conf').read_text()
        self.assertIn(f'PACKAGE_NAME="{name}"', conf)
        self.assertIn(f'PACKAGE_VERSION="{version}"', conf)
        post = post.replace('%{dkms_name}', name).replace('%{version}', version)
        with TemporaryDirectory() as tmp:
            if headers:
                for kernel in ('first', 'second'):
                    (Path(tmp) / kernel / 'build/include').mkdir(parents=True)
            (Path(tmp) / 'no-headers').mkdir()
            post = post.replace('/lib/modules/', '"$trees"/')
            stub = """
dkms() {
    echo "$*" >> calls
    [ "$1" != "$fail" ] || return 1
    if [ "$1" = status ] && [ "$registered" = yes ]; then
        echo registered
    fi
}
"""
            result = subprocess.run(
                ['/bin/sh', '-c', stub + post, 'post', str(count)], cwd=tmp,
                env={'trees': tmp, 'registered': 'yes' if registered else 'no', 'fail': fail},
                capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                self.assertIn('no-headers', result.stderr)
            calls = (Path(tmp) / 'calls').read_text().splitlines()
            args = f' -m {name} -v {version}'
            self.assertTrue(all(args in call for call in calls))
            return result.returncode, [call.replace(args, '') for call in calls]

    def test_release_upgrade_replaces_existing_builds(self):
        self.assertEqual(self.run_post(2, registered=True), (0, [
            'status', 'remove --all', 'add', 'install -k first', 'install -k second']))

    def test_register_without_prior_builds(self):
        installs = ['add', 'install -k first', 'install -k second']
        self.assertEqual(self.run_post(1), (0, installs))
        self.assertEqual(self.run_post(2), (0, ['status', *installs]))

    def test_no_headers_leaves_module_registered(self):
        self.assertEqual(self.run_post(1, headers=False), (0, ['add']))

    def test_upgrade_reports_errors(self):
        for fail in ('status', 'remove', 'add', 'install'):
            with self.subTest(fail=fail):
                rc, calls = self.run_post(2, registered=True, fail=fail)
                self.assertNotEqual(rc, 0)
                if fail == 'install':
                    self.assertEqual(calls[-1], 'install -k second')
                else:
                    self.assertEqual(calls[-1].split()[0], fail)


if __name__ == '__main__':
    unittest.main()
