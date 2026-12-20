import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'packages' / 'aurora-flatpak-gl' / 'aurora-flatpak-gl'
ID = 'org.freedesktop.Platform.GL.aurora'

# A flatpak stand-in that keeps the system installation in files: installed
# refs, remotes and the global override's environment lines.
FAKE_FLATPAK = r'''#!/bin/bash
s=$FAKE_FLATPAK_STATE
touch "$s/installed" "$s/remotes"
cmd=$1; shift
[ "${FAKE_FLATPAK_FAIL:-}" = "$cmd" ] && { echo "error: $cmd failed" >&2; exit 1; }
args=()
for a in "$@"; do case $a in -*) ;; *) args+=("$a") ;; esac; done
case $cmd in
  remotes) cat "$s/remotes" ;;
  remote-add) echo "${args[-2]}" >> "$s/remotes" ;;
  remote-modify) ;;
  remote-delete) grep -vxF "${args[0]}" "$s/remotes" > "$s/r.tmp"; mv "$s/r.tmp" "$s/remotes" ;;
  list) cat "$s/installed" ;;
  install)
    [ "${FAKE_FLATPAK_FAIL_REF:-}" = "${args[1]}" ] && { echo "error: install ${args[1]} failed" >&2; exit 1; }
    ref=${args[1]#runtime/}; grep -qxF "$ref" "$s/installed" || echo "$ref" >> "$s/installed" ;;
  uninstall) grep -vxF "${args[0]#runtime/}" "$s/installed" > "$s/i.tmp"; mv "$s/i.tmp" "$s/installed" ;;
  pin) ;;
  info) d=$s/deploy/${args[0]#runtime/}; [ -d "$d" ] || exit 1; echo "$d" ;;
  override)
    grep -qx '\[Environment\]' "$OVERRIDES" 2>/dev/null || echo '[Environment]' >> "$OVERRIDES"
    for a in "$@"; do case $a in --env=*) grep -qxF "${a#--env=}" "$OVERRIDES" || echo "${a#--env=}" >> "$OVERRIDES" ;; esac; done ;;
esac
'''


class FlatpakGlHelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.state = self.tmp / 'state'
        self.state.mkdir()
        bindir = self.tmp / 'bin'
        bindir.mkdir()
        fake = bindir / 'flatpak'
        fake.write_text(FAKE_FLATPAK)
        fake.chmod(0o755)
        self.repo = self.tmp / 'repo'
        self.overrides = self.tmp / 'global'
        self.env = dict(os.environ, PATH=f'{bindir}:{os.environ["PATH"]}', FAKE_FLATPAK_STATE=str(self.state),
                        OVERRIDES=str(self.overrides), AURORA_FLATPAK_GL_REPO=str(self.repo),
                        AURORA_FLATPAK_GL_OVERRIDES=str(self.overrides))

    def package_repo(self, *branches):
        shutil.rmtree(self.repo, ignore_errors=True)
        (self.repo / 'objects').mkdir(parents=True)
        heads = self.repo / 'refs/heads/runtime' / ID / 'aarch64'
        heads.mkdir(parents=True)
        for branch in branches:
            (heads / branch).write_text('0' * 64 + '\n')
            (self.repo / f'aurora-mesa-commit.{branch}').write_text('0' * 40 + '\n')

    def run_helper(self, action):
        return subprocess.run(['bash', str(HELPER), action], env=self.env, capture_output=True, text=True)

    def installed(self):
        path = self.state / 'installed'
        return path.read_text().split() if path.exists() else []

    def test_loader_priority_and_admin_override(self):
        self.package_repo('25.08')
        self.deploy('25.08', 'asahi_icd.aarch64.json')
        gl = '/usr/lib/aarch64-linux-gnu/GL'
        self.assertEqual(self.run_helper('enable').returncode, 0)
        lines = self.overrides.read_text().splitlines()
        self.assertIn(f'LD_LIBRARY_PATH={gl}/aurora/lib/mesa:/app/lib', lines)
        self.assertTrue(any(line.startswith(f'LIBGL_DRIVERS_PATH={gl}/aurora/lib/dri:{gl}/lib/dri')
                            for line in lines))
        self.overrides.write_text('[Environment]\nLD_LIBRARY_PATH=/custom\nLIBGL_DRIVERS_PATH=/custom/dri\n')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        lines = self.overrides.read_text().splitlines()
        for key, value in [('LD_LIBRARY_PATH', '/custom'), ('LIBGL_DRIVERS_PATH', '/custom/dri')]:
            self.assertEqual([line for line in lines if line.startswith(key + '=')], [key + '=' + value])

    def test_enable_installs_every_packaged_branch(self):
        self.package_repo('25.08', '26.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.deploy('26.08', 'aurora_icd.aarch64.json')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        self.assertEqual(self.installed(), [f'{ID}/aarch64/25.08', f'{ID}/aarch64/26.08'])
        self.assertIn('LIBGL_DRIVERS_PATH=', self.overrides.read_text())

    def test_enable_drops_a_branch_the_repository_no_longer_carries(self):
        self.package_repo('25.08', '26.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.deploy('26.08', 'aurora_icd.aarch64.json')
        self.run_helper('enable')
        self.package_repo('26.08')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        self.assertEqual(self.installed(), [f'{ID}/aarch64/26.08'])

    def deploy(self, branch, icd, *, masked=True):
        import json
        icd_dir = self.state / 'deploy' / ID / 'aarch64' / branch / 'files/vulkan/icd.d'
        shutil.rmtree(icd_dir, ignore_errors=True)
        icd_dir.mkdir(parents=True, exist_ok=True)
        lib = 'libvulkan_aurora.so' if icd == 'aurora_icd.aarch64.json' else 'libvulkan_asahi.so'
        (icd_dir / icd).write_text(json.dumps({'file_format_version': '1.0.0', 'ICD': {'library_path': lib}}))
        if icd == 'aurora_icd.aarch64.json' and masked:
            (icd_dir / 'asahi_icd.aarch64.json').write_text(
                json.dumps({'comment': 'Masked by org.freedesktop.Platform.GL.aurora'}) + '\n')

    def test_overrides_cover_both_sandbox_architectures_and_disable_cleanly(self):
        # Mesa renamed asahi_icd to aurora_icd: masked aurora_icd lists both
        # merged names so GL.default-only runtimes keep hardware Vulkan while
        # GL.aurora's shadow mask blocks GL.default's asahi_icd.
        for shipped, expected_arm in (
            ('asahi', ['asahi_icd.aarch64.json', 'lvp_icd.aarch64.json']),
            ('aurora', ['aurora_icd.aarch64.json', 'asahi_icd.aarch64.json', 'lvp_icd.aarch64.json']),
        ):
            with self.subTest(shipped=shipped):
                shutil.rmtree(self.state / 'deploy', ignore_errors=True)
                self.deploy('26.08', shipped + '_icd.aarch64.json')
                self.check_overrides(expected_arm)

    def check_overrides(self, expected_arm):
        self.package_repo('26.08')
        result = self.run_helper('enable')
        self.assertEqual(result.returncode, 0, result.stderr)
        values = dict(line.split('=', 1) for line in self.overrides.read_text().splitlines()
                      if '=' in line)
        gl = '/usr/lib/{arch}-linux-gnu/GL'
        self.assertEqual(values['VK_DRIVER_FILES'].split(':'), [
            f'{gl.format(arch="aarch64")}/vulkan/icd.d/{name}' for name in expected_arm] + [
            f'{gl.format(arch="x86_64")}/vulkan/icd.d/{name}_icd.x86_64.json'
            for name in ('aurora', 'asahi', 'lvp')])
        self.assertEqual(values['__EGL_VENDOR_LIBRARY_FILENAMES'].split(':'), [
            f'{gl.format(arch=arch)}/glvnd/egl_vendor.d/50_mesa.json'
            for arch in ('aarch64', 'x86_64')])
        self.assertEqual(values['LD_LIBRARY_PATH'], gl.format(arch='aarch64') + '/aurora/lib/mesa:/app/lib')
        self.assertEqual(values['LIBGL_DRIVERS_PATH'].split(':'), [
            gl.format(arch='aarch64') + '/aurora/lib/dri'] + [
            f'{gl.format(arch=arch)}/lib/dri' for arch in ('aarch64', 'x86_64')])
        result = self.run_helper('disable')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.overrides.exists())

    def test_a_package_without_the_repository_restores_gl_default(self):
        # An upgrade to a build without --with repo removes the older package's
        # repository; its GL.aurora (an older Mesa) must not stay active.
        self.package_repo('25.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.run_helper('enable')
        self.overrides.write_text(self.overrides.read_text() + 'MY_SETTING=1\n')
        shutil.rmtree(self.repo)
        self.assertEqual(self.run_helper('enable').returncode, 0)
        self.assertEqual(self.installed(), [])
        self.assertNotIn('aurora-gl', (self.state / 'remotes').read_text().split())
        self.assertEqual(self.overrides.read_text(), '[Environment]\nMY_SETTING=1\n')

    def test_a_failed_uninstall_is_reported(self):
        # A stale GL.aurora left running beside the new host Mesa must not be
        # reported as success, neither by enable nor by disable.
        self.package_repo('25.08', '26.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.deploy('26.08', 'aurora_icd.aarch64.json')
        self.run_helper('enable')
        self.package_repo('26.08')
        self.env['FAKE_FLATPAK_FAIL'] = 'uninstall'
        self.assertNotEqual(self.run_helper('enable').returncode, 0)
        self.assertIn(f'{ID}/aarch64/25.08', self.installed())
        self.assertNotEqual(self.run_helper('disable').returncode, 0)

    def test_disable_query_failure_changes_nothing_and_retries(self):
        # A failed query is not an empty installation: disable must stop before
        # it touches the overrides, the runtimes or the remote, and a retry works.
        self.package_repo('25.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        before = (self.overrides.read_text(), self.installed(), (self.state / 'remotes').read_text())
        for query in ('list', 'remotes'):
            with self.subTest(query=query):
                self.env['FAKE_FLATPAK_FAIL'] = query
                result = self.run_helper('disable')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f'error: {query} failed', result.stderr)
                self.assertEqual((self.overrides.read_text(), self.installed(),
                                  (self.state / 'remotes').read_text()), before)
        del self.env['FAKE_FLATPAK_FAIL']
        self.assertEqual(self.run_helper('disable').returncode, 0)
        self.assertEqual(self.installed(), [])
        self.assertNotIn('aurora-gl', (self.state / 'remotes').read_text().split())
        self.assertNotIn('LIBGL_DRIVERS_PATH=', self.overrides.read_text() if self.overrides.exists() else '')

    def test_enable_checks_installation_and_remote_before_pruning(self):
        # The new package replaces 25.08 with 26.08. Keep the working
        # deployment until we know which refs exist and have a usable remote.
        self.package_repo('25.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        self.package_repo('26.08')
        self.deploy('26.08', 'aurora_icd.aarch64.json')
        for failure in ('list', 'remotes', 'remote-modify', 'remote-add'):
            with self.subTest(failure=failure):
                (self.state / 'remotes').write_text('' if failure == 'remote-add' else 'aurora-gl\n')
                remote = (self.state / 'remotes').read_bytes()
                before = self.overrides.read_bytes()
                self.env['FAKE_FLATPAK_FAIL'] = failure
                result = self.run_helper('enable')
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'error: {failure} failed', result.stderr)
                self.assertEqual(self.installed(), [f'{ID}/aarch64/25.08'])
                self.assertEqual(self.overrides.read_bytes(), before)
                self.assertEqual((self.state / 'remotes').read_bytes(), remote)
        del self.env['FAKE_FLATPAK_FAIL']
        self.assertEqual(self.run_helper('enable').returncode, 0)
        self.assertEqual(self.installed(), [f'{ID}/aarch64/26.08'])

    def test_incomplete_repo_does_not_remove_the_installed_driver(self):
        self.package_repo('25.08')
        self.deploy('25.08', 'aurora_icd.aarch64.json')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        before = self.overrides.read_bytes()
        for damage in ('no refs', 'missing objects', 'missing stamped branch'):
            with self.subTest(damage=damage):
                self.package_repo('26.08')
                if damage == 'no refs':
                    self.package_repo()
                elif damage == 'missing objects':
                    (self.repo / 'objects').rmdir()
                else:
                    (self.repo / 'aurora-mesa-commit.25.08').write_text('0' * 40 + '\n')
                result = self.run_helper('enable')
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.installed(), [f'{ID}/aarch64/25.08'])
                self.assertEqual(self.overrides.read_bytes(), before)

    def test_a_failed_pin_is_reported(self):
        # An unpinned GL.aurora is removed by "flatpak uninstall --unused".
        self.package_repo('26.08')
        self.env['FAKE_FLATPAK_FAIL'] = 'pin'
        self.assertNotEqual(self.run_helper('enable').returncode, 0)

    def test_partial_upgrade_both_orders_yield_one_hardware_icd_across_all_layouts(self):
        import json
        gl = '/usr/lib/aarch64-linux-gnu/GL'
        x86_gl = '/usr/lib/x86_64-linux-gnu/GL'
        expected = (
            f'VK_DRIVER_FILES={gl}/vulkan/icd.d/aurora_icd.aarch64.json:'
            f'{gl}/vulkan/icd.d/asahi_icd.aarch64.json:'
            f'{gl}/vulkan/icd.d/lvp_icd.aarch64.json:'
            f'{x86_gl}/vulkan/icd.d/aurora_icd.x86_64.json:'
            f'{x86_gl}/vulkan/icd.d/asahi_icd.x86_64.json:'
            f'{x86_gl}/vulkan/icd.d/lvp_icd.x86_64.json'
        )
        gl_default = {'asahi_icd.aarch64.json': {'file_format_version': '1.0.0', 'ICD': {'library_path': 'default.so'}}}
        self.package_repo('25.08', '26.08')
        for failed_branch, updated_branch in (('25.08', '26.08'), ('26.08', '25.08')):
            with self.subTest(failed=failed_branch, updated=updated_branch):
                self.overrides.unlink(missing_ok=True)
                self.deploy(failed_branch, 'asahi_icd.aarch64.json')
                self.deploy(updated_branch, 'aurora_icd.aarch64.json', masked=True)
                (self.state / 'installed').write_text(f'{ID}/aarch64/25.08\n{ID}/aarch64/26.08\n')
                self.env['FAKE_FLATPAK_FAIL_REF'] = f'runtime/{ID}/aarch64/{failed_branch}'
                result = self.run_helper('enable')
                self.assertNotEqual(result.returncode, 0)
                vk_lines = [l for l in self.overrides.read_text().splitlines() if l.startswith('VK_DRIVER_FILES=')]
                self.assertEqual(vk_lines, [expected])
                selected = [Path(p).name for p in expected.split('=', 1)[1].split(':')
                            if p.startswith(gl + '/') and not p.endswith('lvp_icd.aarch64.json')]
                def load_branch(b):
                    d = self.state / 'deploy' / ID / 'aarch64' / b / 'files/vulkan/icd.d'
                    return {p.name: json.loads(p.read_text()) for p in d.glob('*.json')}
                def active_hw(merged):
                    return [n for n in selected if n in merged and 'ICD' in merged[n]]
                self.assertEqual(active_hw({**gl_default, **load_branch(updated_branch)}), ['aurora_icd.aarch64.json'])
                self.assertEqual(active_hw(load_branch(updated_branch)), ['aurora_icd.aarch64.json'])
                self.assertEqual(active_hw({**gl_default, **load_branch(failed_branch)}), ['asahi_icd.aarch64.json'])
                self.assertEqual(active_hw(gl_default), ['asahi_icd.aarch64.json'])
                self.env.pop('FAKE_FLATPAK_FAIL_REF')
                self.assertEqual(self.run_helper('disable').returncode, 0)
                self.assertFalse(self.overrides.exists())

    def test_partial_upgrade_unmasked_mixed_preserves_existing_override(self):
        self.package_repo('25.08', '26.08')
        self.deploy('25.08', 'asahi_icd.aarch64.json')
        self.deploy('26.08', 'asahi_icd.aarch64.json')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        before = self.overrides.read_text()
        self.deploy('26.08', 'aurora_icd.aarch64.json', masked=False)
        result = self.run_helper('enable')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.overrides.read_text(), before)

    def test_failed_location_query_preserves_existing_override(self):
        self.package_repo('25.08', '26.08')
        self.deploy('25.08', 'asahi_icd.aarch64.json')
        self.deploy('26.08', 'asahi_icd.aarch64.json')
        self.assertEqual(self.run_helper('enable').returncode, 0)
        before = self.overrides.read_text()
        self.env['FAKE_FLATPAK_FAIL'] = 'info'
        result = self.run_helper('enable')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.overrides.read_text(), before)
        # Missing manifest on one branch also refuses to guess a global selection.
        self.env.pop('FAKE_FLATPAK_FAIL')
        (self.state / 'deploy' / ID / 'aarch64' / '26.08' / 'files/vulkan/icd.d/asahi_icd.aarch64.json').unlink()
        result = self.run_helper('enable')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.overrides.read_text(), before)

    def test_zero_installed_branches_after_failed_install_writes_no_override(self):
        self.package_repo('25.08', '26.08')
        self.env['FAKE_FLATPAK_FAIL'] = 'install'
        result = self.run_helper('enable')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.overrides.exists())


if __name__ == '__main__':
    unittest.main()
