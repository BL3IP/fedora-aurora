#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise the SEP package hook with synthetic sysfs and a stub systemctl."""
import pathlib
import subprocess
import tempfile
import unittest


PACKAGE = pathlib.Path(__file__).resolve().parents[1] / 'packages/aurora-sep'


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.systemd = root / 'systemd'
        self.diag = root / 'devices/fake.sep/diag/os_identity'
        spec = (PACKAGE / 'aurora-sep.spec').read_text()
        script = spec.split('\n%posttrans\n', 1)[1].split('\n%', 1)[0]
        self.script = script.replace('/run/systemd/system', str(self.systemd))
        self.script = self.script.replace('/sys/bus/platform/devices/', str(root / 'devices') + '/')

    def check_calls(self, expected, fail=''):
        stub = 'systemctl() { echo "$*"; [ "$1" != "$FAIL" ]; }\n'
        for action in ('1', '2'):
            with self.subTest(action=action, fail=fail):
                proc = subprocess.run(['sh', '-c', stub + self.script, 'posttrans', action],
                                      env={'FAIL': fail}, capture_output=True, text=True)
                self.assertEqual(proc.returncode, int(bool(fail)), proc.stderr)
                self.assertEqual(proc.stdout.splitlines(), expected)

    def test_offline_and_no_driver(self):
        self.systemd.mkdir()
        self.check_calls([])
        self.systemd.rmdir()
        self.diag.parent.mkdir(parents=True)
        self.diag.touch()
        self.check_calls([])

    def test_refresh_before_reboot_without_existing_mirror(self):
        self.systemd.mkdir()
        self.diag.parent.mkdir(parents=True)
        self.diag.touch()
        expected = ['daemon-reload', 'start aurora-sep-identity-mirror.service']
        self.check_calls(expected)
        self.check_calls(expected[:1], 'daemon-reload')
        self.check_calls(expected, 'start')
