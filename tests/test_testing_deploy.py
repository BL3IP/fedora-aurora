"""Run the Testing deployment decision and compare authenticated primary metadata."""

import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PUBLISH = (ROOT / '.github/workflows/publish.yml').read_text()
DEPLOY = (ROOT / '.github/workflows/deploy-snapshot.yml').read_text()


class DeploymentMode(unittest.TestCase):
    def mode(self, setting, deploy='auto', dry_run='false'):
        step = PUBLISH.split('      - id: mode\n')[1].split('      - id: resolve\n')[0]
        script = textwrap.dedent(step.split('        run: |\n')[1])
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'output'
            env = dict(os.environ, AUTO_DEPLOY=setting, DRY_RUN=dry_run, DEPLOY=deploy,
                       GITHUB_REF='refs/heads/main', GITHUB_OUTPUT=str(output))
            subprocess.run(['bash', '-ec', script], env=env, check=True)
            return dict(line.split('=', 1) for line in output.read_text().splitlines())['deploy']

    def test_auto_is_opt_in(self):
        for value in ('', 'false', 'unknown'):
            self.assertEqual(self.mode(value), 'false')
        self.assertEqual(self.mode('true'), 'true')
        self.assertEqual(self.mode('allowlist'), 'allowlist')

    def test_explicit_choice_and_dry_run_take_priority(self):
        self.assertEqual(self.mode('allowlist', 'yes'), 'true')
        self.assertEqual(self.mode('allowlist', 'no'), 'false')
        for setting in ('allowlist', 'true'):
            for deploy in ('auto', 'yes'):
                self.assertEqual(self.mode(setting, deploy, 'true'), 'false')

    def test_disabled_auto_deploy_warns_with_the_exact_manual_dispatch(self):
        script = PUBLISH.split('      - name: Publish the immutable Fedora')[1].split('        run: |\n')[1]
        script = textwrap.dedent(script.split('\n  deploy:')[0])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'scripts').mkdir()
            publish = root / 'scripts/gh-release-paced'
            publish.write_text('#!/bin/sh\nexit 0\n')
            publish.chmod(0o755)
            for deploy, request in (('false', 'auto'), ('false', 'no'), ('true', 'auto'), ('allowlist', 'auto')):
                summary = root / f'{deploy}-{request}'
                env = dict(os.environ, GITHUB_WORKSPACE=directory, GITHUB_STEP_SUMMARY=str(summary),
                           GITHUB_REPOSITORY='test/repo', RELEASE_TAG='testing-f45-20261219.8',
                           FEDORA_RELEASE='45', DEPLOY=deploy, REQUEST=request)
                result = subprocess.run(['bash', '-ec', script], cwd=root, env=env,
                                        check=True, capture_output=True, text=True)
                warning = deploy == 'false' and request == 'auto'
                self.assertEqual('::warning::' in result.stdout, warning)
                self.assertEqual('-f fedora-release=45 -f release-tag=testing-f45-20261219.8'
                                 in summary.read_text(), warning)

    def test_guard_is_passed_only_to_testing_deploy(self):
        job = PUBLISH.split('\n  deploy:\n')[1]
        self.assertIn("|| needs.plan.outputs.deploy == 'allowlist'", job)
        self.assertIn("limit-packages: ${{ needs.plan.outputs.deploy == 'allowlist' }}", job)
        self.assertIn('channel: testing', job)
        self.assertNotIn('limit-packages:', DEPLOY.split('  workflow_call:')[0])
        self.assertIn('LIMIT_PACKAGES: ${{ inputs.limit-packages }}', DEPLOY)
        self.assertIn('PACKAGES: ${{ vars.AUTO_DEPLOY_TESTING_PACKAGES }}', DEPLOY)
        self.assertIn('flags+=(--auto-deploy-packages="$PACKAGES")', DEPLOY)


class TestingPackages(unittest.TestCase):
    def repository(self, directory, rows):
        data = directory / 'repodata'
        data.mkdir(parents=True)
        primary = '<metadata xmlns="http://linux.duke.edu/metadata/common">'
        for name, version, contents in rows:
            digest = hashlib.sha256(contents.encode()).hexdigest()
            primary += (f'<package><name>{name}</name><arch>aarch64</arch>'
                        f'<version epoch="0" ver="{version}" rel="1"/>'
                        f'<checksum type="sha256">{digest}</checksum></package>')
        payload = (primary + '</metadata>').encode()
        (data / 'primary.xml').write_bytes(payload)
        (data / 'repomd.xml').write_text(
            '<repomd xmlns="http://linux.duke.edu/metadata/repo"><data type="primary">'
            f'<checksum type="sha256">{hashlib.sha256(payload).hexdigest()}</checksum>'
            '<location href="repodata/primary.xml"/></data></repomd>')

    def compare(self, old, new, allowed='camera'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.repository(root / 'old', old)
            self.repository(root / 'new', new)
            return subprocess.run([sys.executable, ROOT / 'scripts/check-feed-versions.py',
                                   '--old', root / 'old', '--new', root / 'new',
                                   '--auto-deploy-packages', allowed], check=False, capture_output=True, text=True)

    def test_missing_live_feed_blocks_automatic_deployment_before_recording(self):
        spec = importlib.util.spec_from_file_location('site', ROOT / 'scripts/channel-site.py')
        site = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(site)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            argv = ['channel-site.py', '--repository', 'test/repo', 'assemble', '--channel', 'testing',
                    '--tag', 'testing-20261219.1', '--site', str(root / 'site'), '--work', str(root / 'work'),
                    '--state-out', str(root / 'state'), '--auto-deploy-packages=camera']
            with (patch.object(sys, 'argv', argv),
                  patch.object(site.lib, 'load_channels', return_value={'channels': {}}),
                  patch.object(site, 'keyring', return_value=(root, 'fingerprint')),
                  patch.object(site, 'fetch_snapshot', return_value='verified'),
                  patch.object(site, 'live_repository', return_value=None),
                  self.assertRaisesRegex(SystemExit, 'requires a live Testing repository')):
                site.main()
            self.assertFalse((root / 'state').exists())

    def test_allowed_updates_keep_unchanged_packages(self):
        kernel = ('kernel-core', '1', 'old')
        result = self.compare([kernel, ('camera', '1', 'v1')],
                              [kernel, ('camera', '2', 'v2'), ('camera-tools', '1', 'tools')],
                              'camera camera-tools')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unlisted_add_remove_update_and_same_version_replacement_require_review(self):
        kernel = ('kernel-core', '1', 'old')
        for before, after in (([], [kernel]), ([kernel], []), ([kernel], [('kernel-core', '2', 'new')]),
                              ([kernel], [('kernel-core', '1', 'rebuilt')])):
            with self.subTest(before=before, after=after):
                result = self.compare([('camera', '1', 'v1'), *before], [('camera', '2', 'v2'), *after])
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('kernel-core', result.stderr)

    def test_empty_list_and_wildcards_never_authorize_an_update(self):
        for allowed in ('', '  ', '*', 'cam*', 'camera-tools'):
            with self.subTest(allowed=allowed):
                result = self.compare([('camera', '1', 'v1')], [('camera', '2', 'v2')], allowed)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('camera', result.stderr)

    def test_older_parallel_kernel_cannot_disappear_unnoticed(self):
        kernel = ('kernel-core', '2', 'latest')
        result = self.compare([kernel, ('kernel-core', '1', 'prior')], [kernel])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('kernel-core', result.stderr)

    def test_empty_inventory_requires_review(self):
        result = self.compare([], [('camera', '2', 'v2')])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Empty RPM inventory', result.stderr)

    def test_allowed_package_still_cannot_downgrade(self):
        result = self.compare([('camera', '2', 'v2')], [('camera', '1', 'v1')])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DOWNGRADE', result.stderr)


if __name__ == '__main__':
    unittest.main()
