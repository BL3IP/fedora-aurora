"""aurora-platform's NetworkManager dispatcher override for iscsi-initiator-utils."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / 'packages/aurora-platform'
SCRIPT = PLATFORM / '04-iscsi'


class IscsiDispatcherTests(unittest.TestCase):
    def run_script(self, action, active):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        log = tmp / 'calls'
        stub = tmp / 'systemctl'
        # is-active answers like systemctl; every call is recorded.
        stub.write_text(
            '#!/bin/sh\n'
            f'echo "$*" >> {log}\n'
            f'if [ "$2" = is-active ]; then exit {0 if active else 3}; fi\n'
            'exit 0\n'
        )
        stub.chmod(0o755)
        script = tmp / '04-iscsi'
        script.write_text(SCRIPT.read_text().replace('/usr/bin/systemctl', str(stub)))
        result = subprocess.run(['sh', str(script), 'wlan0', action], text=True,
                                capture_output=True, env=dict(os.environ))
        self.assertEqual(result.returncode, 0, result.stderr)
        return log.read_text().splitlines() if log.exists() else []

    def test_inactive_iscsi_queues_no_job(self):
        # A reload job for the inactive unit would wait for network-online.target
        # and hold remote-fs.target (and the login screen) until then.
        for action in ('up', 'vpn-up'):
            self.assertEqual(self.run_script(action, active=False),
                             ['-q is-active iscsi.service'])

    def test_active_iscsi_is_reloaded_without_blocking(self):
        for action in ('up', 'vpn-up'):
            self.assertEqual(self.run_script(action, active=True),
                             ['-q is-active iscsi.service',
                              '--no-block reload iscsi.service'])

    def test_other_actions_do_nothing(self):
        for action in ('down', 'pre-up', 'dhcp4-change', 'connectivity-change'):
            self.assertEqual(self.run_script(action, active=True), [])

    def test_packaging_overrides_the_usr_lib_script(self):
        spec = (PLATFORM / 'aurora-platform.spec').read_text()
        self.assertRegex(spec, r'(?m)^Source\d+: 04-iscsi$')
        # Same name in /etc takes precedence over /usr/lib/NetworkManager/dispatcher.d.
        self.assertIn('install -Dpm0755 %{SOURCE167} '
                      '%{buildroot}%{_sysconfdir}/NetworkManager/dispatcher.d/04-iscsi', spec)
        core = spec.split('%files core', 1)[1].split('\n%files', 1)[0]
        self.assertIn('%config(noreplace) %{_sysconfdir}/NetworkManager/dispatcher.d/04-iscsi', core)
        self.assertTrue(SCRIPT.read_text().startswith('#!/usr/bin/sh\n'))


if __name__ == '__main__':
    unittest.main()
