"""v4l-utils recipe wiring for the libcecutil unrecognized logical-address flags fix."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / 'packages' / 'v4l-utils'


class V4lUtilsRecipeTests(unittest.TestCase):
    def test_distgit_pin_and_lookaside_sources_are_valid(self):
        pin = json.loads((PKG / 'distgit.json').read_text(encoding='utf-8'))
        self.assertEqual(pin['repository'], 'https://src.fedoraproject.org/rpms/v4l-utils.git')
        self.assertRegex(pin['commit'], r'^[0-9a-f]{40}$')
        sources = (PKG / 'sources').read_text(encoding='utf-8')
        self.assertRegex(sources, r'(?m)^SHA512 \(v4l-utils-1\.32\.0\.tar\.xz\) = [0-9a-f]{128}$')

    def test_spec_declares_aurora_release_and_cec_flags_patch(self):
        spec = (PKG / 'v4l-utils.spec').read_text(encoding='utf-8')
        self.assertRegex(spec, r'(?m)^Version:\s+1\.32\.0$')
        self.assertRegex(spec, r'(?m)^Release:\s+4%\{\?dist\}\.aurora\d+$')
        self.assertRegex(spec, r'(?m)^Patch0:\s+sbin-location\.diff$')
        self.assertRegex(
            spec,
            r'(?m)^Patch1:\s+0001-cec-ignore-unrecognized-logical-address-flags\.patch$',
        )
        self.assertIn('%autosetup -p1', spec)
        self.assertTrue((PKG / 'sbin-location.diff').is_file())
        patch_text = (PKG / '0001-cec-ignore-unrecognized-logical-address-flags.patch').read_text(
            encoding='utf-8'
        )
        self.assertIn('utils/libcecutil/cec-info.cpp', patch_text)
        self.assertIn('if (s.length() == 1)', patch_text)
        self.assertIn('return "";', patch_text)
        self.assertIn('%{_unitdir}/systemd-udevd.service.d/50-rc_keymap.conf', spec)


if __name__ == '__main__':
    unittest.main()
