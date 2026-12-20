"""Exercise the actual display-manager pre-start command without touching /etc."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


PACKAGE = Path(__file__).resolve().parents[1] / 'packages/aurora-remix-scripts'
DROPIN = PACKAGE / 'aurora-display-manager-setup.conf'
HELPER = '/usr/libexec/aurora/complete-plasma-setup'


class PlasmaSetupStartTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.complete = self.root / 'var/lib/aurora/firstboot/complete'
        self.complete.parent.mkdir(parents=True)
        self.logins = [self.root / 'etc' / name / '99-plasma-setup.conf'
                       for name in ('plasmalogin.conf.d', 'sddm.conf.d')]
        for login in self.logins:
            login.parent.mkdir(parents=True)
        # Propagate a distinctive failure when the real helper would run.
        self.helper = self.root / 'helper'
        self.helper.write_text('#!/bin/sh\nexit 42\n')
        self.helper.chmod(0o755)

    def start(self):
        command = DROPIN.read_text().replace('\\\n', ' ').split('ExecStartPre=', 1)[1]
        command = command.replace('/etc/', 'etc/').replace('/var/', 'var/')
        command = command.replace(HELPER, './helper')
        return subprocess.run(shlex.split(command), cwd=self.root).returncode

    def test_no_helper_on_normal_boot_or_before_owner_setup(self):
        self.complete.touch()
        self.assertEqual(self.start(), 0)
        self.complete.unlink()
        self.logins[0].touch()
        self.assertEqual(self.start(), 0)

    def test_each_login_requires_cleanup_and_propagates_failure(self):
        self.complete.touch()
        for login in self.logins:
            with self.subTest(login=login):
                login.touch()
                self.assertEqual(self.start(), 42)
                login.unlink()
                self.assertEqual(self.start(), 0)

    @unittest.skipUnless(shutil.which('systemd-analyze'), 'requires systemd-analyze')
    def test_dropin_only_adds_a_pre_start_command(self):
        # Never put conditions on display-manager itself or introduce a
        # Plymouth dependency shared by GDM and Plasma Login.
        lines = DROPIN.read_text().replace('\\\n', ' ').splitlines()
        directives = [line.split('=', 1)[0] for line in lines if line and not line.startswith('#')]
        self.assertEqual(directives, ['[Service]', 'ExecStartPre'])
        dropins = self.root / 'display-manager.service.d'
        dropins.mkdir()
        shutil.copyfile(DROPIN, dropins / 'aurora-plasma-setup.conf')
        for name in ('sysinit', 'basic', 'shutdown'):
            (self.root / f'{name}.target').write_text('[Unit]\nDefaultDependencies=no\n')
        for name in ('aurora-gpu-ready', 'plymouth-quit-wait', 'aurora-firstboot'):
            (self.root / f'{name}.service').write_text('[Service]\nExecStart=/usr/bin/true\n')
        unit = self.root / 'display-manager.service'
        unit.write_text('[Unit]\nWants=aurora-gpu-ready.service plymouth-quit-wait.service aurora-firstboot.service\n'
                        'After=aurora-gpu-ready.service plymouth-quit-wait.service aurora-firstboot.service\n'
                        '[Service]\nExecStart=/usr/bin/true\n')
        result = subprocess.run(['systemd-analyze', 'verify', '--generators=no', str(unit)],
                                env=dict(os.environ, SYSTEMD_UNIT_PATH=str(self.root)),
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('ordering cycle', result.stderr.lower())
