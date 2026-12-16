# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'packages/aurora-flatpak-gl'
spec = importlib.util.spec_from_file_location('user_gl', PACKAGE / 'user-gl.py')
gl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gl)


class UserDefaults(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.system = root / 'system'
        self.user = root / 'global'
        self.state = root / '.aurora-gl-defaults'
        self.system.write_text(
            '[Context]\nfilesystems=host;\n[Environment]\nUNRELATED=1\n'
            f'LD_LIBRARY_PATH={gl.PRIORITY}\n'
            f'LIBGL_DRIVERS_PATH={gl.GL}/aurora/lib/dri:{gl.GL}/lib/dri\n'
            f'__EGL_VENDOR_LIBRARY_FILENAMES={gl.GL}/glvnd/egl_vendor.d/50_mesa.json\n'
            f'VK_DRIVER_FILES={gl.GL}/vulkan/icd.d/aurora_icd.aarch64.json\n')

    def override(self, args, check):
        self.assertTrue(check)
        self.assertEqual(args[:3], ['flatpak', 'override', '--user'])
        with self.user.open('a') as stream:
            stream.write('[Environment]\n')
            for opt in args[3:]:
                self.assertTrue(opt.startswith('--env='))
                stream.write(opt[6:] + '\n')

    def start(self):
        with patch.object(gl.subprocess, 'run', side_effect=self.override):
            gl.sync(self.user, self.state, self.system)

    def test_mirror_only_graphics_and_clean_stale_session(self):
        self.start()
        self.start()
        self.assertEqual(set(gl.environment(self.user.read_text())), set(gl.KEYS))
        self.assertEqual(len(self.user.read_text().splitlines()), 5)
        self.system.unlink()
        self.start()
        self.assertFalse(self.user.exists())
        self.assertFalse(self.state.exists())

    def test_local_settings_unsets_and_edits_survive(self):
        original = ('[Context]\nunset-environment=VK_DRIVER_FILES;\n'
                    '[Environment]\nLD_LIBRARY_PATH=/app/custom\nOTHER=keep\n')
        self.user.write_text(original)
        self.start()
        self.assertEqual(set(gl.environment(self.state_as_environment())),
                         {'LIBGL_DRIVERS_PATH', '__EGL_VENDOR_LIBRARY_FILENAMES'})
        self.user.write_text(self.user.read_text().replace(gl.GL + '/aurora/lib/dri', '/edited'))
        gl.sync(self.user, self.state, None)
        self.assertTrue(self.user.read_text().startswith(original))
        self.assertIn('LIBGL_DRIVERS_PATH=/edited:', self.user.read_text())
        self.assertNotIn('__EGL_VENDOR_LIBRARY_FILENAMES=', self.user.read_text())

    def state_as_environment(self):
        return '[Environment]\n' + self.state.read_text()

    def test_disabled_custom_or_symlinked_configuration(self):
        self.user.symlink_to(self.system)
        self.start()
        self.assertFalse(self.state.exists())
        self.user.unlink()
        self.system.write_text('[Environment]\nLD_LIBRARY_PATH=/custom\n')
        self.start()
        self.assertFalse(self.user.exists())

    def preun(self, remaining, *, bus=True, systemctl=True):
        root = self.user.parent
        script = (PACKAGE / 'aurora-flatpak-gl.spec').read_text().split('\n%preun\n')[1].split('\n%files')[0]
        script = script.replace('%{_libexecdir}/aurora-flatpak-gl/', './')

        def command(name, body):
            path = root / name
            path.write_text('#!/bin/sh\n' + body)
            path.chmod(0o755)

        # An isolated PATH keeps the scriptlet away from the host's user managers.
        (root / 'sed').symlink_to(shutil.which('sed'))
        (root / 'user-gl.py').symlink_to(PACKAGE / 'user-gl.py')
        command('aurora-flatpak-gl', 'echo "$*" >> calls\n')
        command('userdbctl', """case "$*" in
    'user --disposition=regular 1000'|'user --disposition=regular 1001') exit 0 ;;
    *) exit 1 ;;
esac
""")
        if systemctl:
            command('systemctl', f"""echo "$*" >> calls
if [ "$1" = list-units ]; then
    [ "$BUS" = yes ] || exit 1
    for uid in 0 987 1001 1000; do
        echo "user@$uid.service loaded active running User Manager for UID $uid"
    done
    exit 0
fi
# The first desktop manager went away. The second still has ExecStop.
[ "$3" = 1000@ ] || exit 1
exec "{sys.executable}" -c '
from pathlib import Path
from runpy import run_path
run_path("user-gl.py")["sync"](Path("global"), Path(".aurora-gl-defaults"), None)'
""")
        result = subprocess.run(['/bin/sh', '-c', script, 'preun', str(remaining)], cwd=root,
                                env={'PATH': str(root), 'BUS': 'yes' if bus else 'no'},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        calls = root / 'calls'
        return calls.read_text().splitlines() if calls.exists() else []

    def test_logged_in_erase_stops_only_desktop_units_before_disable(self):
        self.user.write_text('[Environment]\nVK_DRIVER_FILES=/custom.json\nOTHER=keep\n')
        self.start()
        self.assertEqual(set(gl.environment(self.state_as_environment())), set(gl.KEYS) - {'VK_DRIVER_FILES'})
        self.assertEqual(self.preun(0), [
            'list-units --state=active --plain --no-legend --no-pager user@*.service',
            '--user -M 1001@ --no-ask-password stop aurora-flatpak-gl-user.service',
            '--user -M 1000@ --no-ask-password stop aurora-flatpak-gl-user.service',
            'disable',
        ])
        # After unlink and manager reexec, logout can no longer run ExecStop.
        self.assertFalse(self.state.exists())
        self.assertEqual(gl.environment(self.user.read_text()), {'VK_DRIVER_FILES': '/custom.json'})
        self.assertIn('OTHER=keep\n', self.user.read_text())

    def test_erase_removes_all_four_defaults_without_waiting_for_logout(self):
        unit = (PACKAGE / 'aurora-flatpak-gl-user.service').read_text()
        self.assertIn('ExecStop=/usr/bin/python3 %t/aurora-flatpak-gl/user-gl.py stop', unit.splitlines())
        self.start()
        self.assertEqual(set(gl.environment(self.user.read_text())), set(gl.KEYS))
        self.preun(0)
        self.assertFalse(self.user.exists())
        self.assertFalse(self.state.exists())

    def test_upgrade_leaves_session_and_overrides_alone(self):
        self.start()
        before = self.user.read_bytes(), self.state.read_bytes()
        self.assertEqual(self.preun(1), [])
        self.assertEqual((self.user.read_bytes(), self.state.read_bytes()), before)

    def test_erase_without_systemd(self):
        self.assertEqual(self.preun(0, systemctl=False), ['disable'])

    def test_erase_without_bus(self):
        self.assertEqual(self.preun(0, bus=False)[-1], 'disable')
