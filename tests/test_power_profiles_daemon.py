import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PowerProfilesDaemonTest(unittest.TestCase):
    def test_f44_and_f45_specs_carry_platform_profile_class_patch(self):
        patch_name = '0001-platform-profile-use-the-class-interface-without-acpi.patch'
        patch = ROOT / 'packages/power-profiles-daemon' / patch_name
        self.assertTrue(patch.is_file())
        self.assertIn('/sys/class/platform-profile', patch.read_text())

        two_profiles = '0002-platform-profile-allow-low-power-without-performance.patch'
        self.assertTrue((patch.parent / two_profiles).is_file())

        f44 = (ROOT / 'packages/power-profiles-daemon/power-profiles-daemon.spec').read_text()
        f45 = (ROOT / 'packages/power-profiles-daemon/f45/power-profiles-daemon.spec').read_text()

        self.assertIn('Release:        3%{?dist}.aurora3', f44)
        self.assertIn('Release:        4%{?dist}.aurora3', f45)
        for text in (f44, f45):
            self.assertIn('Version:        0.30', text)
            self.assertIn(f'Patch0:         {patch_name}', text)
            self.assertIn(f'Patch1:         {two_profiles}', text)
            self.assertIn('%meson_test', text)
            self.assertIn('Provides:       ppd-service', text)
            self.assertIn('Conflicts:      ppd-service', text)

    def test_service_home_drop_in(self):
        package = ROOT / 'packages/power-profiles-daemon'
        name = '50-aurora-service-home.conf'
        settings = [line for line in (package / name).read_text().splitlines()
                    if line and not line.startswith('#')]
        self.assertEqual(settings, ['[Service]', 'Environment=HOME=/'])

        target = '%{_unitdir}/%{name}.service.d/' + name
        for directory in (package, package / 'f45'):
            with self.subTest(directory=directory):
                spec = (directory / 'power-profiles-daemon.spec').read_text()
                self.assertIn('Source1:        ' + name, spec)
                self.assertIn('%{SOURCE1} %{buildroot}' + target, spec)
                self.assertIn(target, spec.split('%files\n', 1)[1].splitlines())

    def test_sources_and_vendor_policy_include_power_profiles_daemon(self):
        root_sources = json.loads((ROOT / 'sources.json').read_text())
        f45_sources = json.loads((ROOT / 'packages/power-profiles-daemon/f45/sources.json').read_text())
        self.assertIn('power-profiles-daemon', root_sources)
        self.assertEqual(root_sources['power-profiles-daemon'], f45_sources['power-profiles-daemon'])
        self.assertEqual(root_sources['power-profiles-daemon']['version'], '0.30')

        conf = (ROOT / 'packages/aurora-repos/aurora-vendors-unvendored.conf').read_text()
        self.assertIn("{ filter = 'source_name', value = 'power-profiles-daemon' }", conf)


if __name__ == '__main__':
    unittest.main()
