"""Publishing a small build delta must preserve the rest of the hardware stack."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('assembly', ROOT / 'scripts/assemble-repository.py')
assembly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assembly)


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / 'base'
        self.candidates = self.root / 'candidates'
        self.base.mkdir()
        self.candidates.mkdir()
        self.rows = {}
        self.addCleanup(patch.stopall)
        patch.object(assembly, 'metadata', side_effect=lambda p: self.rows[p.name]).start()

    def rpm(self, directory, filename, name, source):
        (directory / filename).write_text(filename)
        self.rows[filename] = (name, 'aarch64', source)

    def test_incremental_snapshot_keeps_mesa_and_retires_all_old_kernel_outputs(self):
        self.rpm(self.base, 'mesa.rpm', 'mesa-aurora', 'mesa-aurora-26.3-1.src.rpm')
        self.rpm(self.base, 'kernel-old.rpm', 'kernel-aurora-core', 'kernel-aurora-7.2.10-1.src.rpm')
        self.rpm(self.base, 'obsolete-old.rpm', 'kernel-obsolete', 'kernel-aurora-7.2.10-1.src.rpm')
        self.rpm(self.candidates, 'kernel-new.rpm', 'kernel-aurora-core', 'kernel-aurora-7.2.10-2.src.rpm')
        result = assembly.assemble(self.base, self.candidates, self.root / 'result',
                                   {'mesa-aurora-26.3-1.src.rpm', 'kernel-aurora-7.2.10-2.src.rpm'})
        self.assertEqual(result, ['kernel-new.rpm', 'mesa.rpm'])

    def test_nosource_recipe_is_never_put_in_the_binary_repository(self):
        source = 'tools-1-1.nosrc.rpm'
        self.rpm(self.candidates, 'tools.rpm', 'tools', source)
        (self.candidates / source).write_bytes(b'recipe only')
        result = assembly.assemble(None, self.candidates, self.root / 'result', {source})
        self.assertEqual(result, ['tools.rpm'])
        self.assertFalse((self.root / 'result' / source).exists())

    def test_partial_first_snapshot_is_rejected_before_writing(self):
        self.rpm(self.candidates, 'power.rpm', 'upower', 'upower-1.91.4-1.src.rpm')
        output = self.root / 'result'
        with self.assertRaisesRegex(ValueError, 'Incomplete or stale snapshot'):
            assembly.assemble(None, self.candidates, output, {'upower-1.91.4-1.src.rpm', 'kernel-aurora-7.2.10-2.src.rpm'})
        self.assertFalse(output.exists())

    def test_stale_base_kernel_cannot_satisfy_the_current_recipe(self):
        self.rpm(self.base, 'kernel-old.rpm', 'kernel-aurora-core', 'kernel-aurora-7.2.10-1.src.rpm')
        self.rpm(self.candidates, 'power.rpm', 'upower', 'upower-1.91.4-1.src.rpm')
        with self.assertRaisesRegex(ValueError, 'kernel-aurora-7.2.10-2'):
            assembly.assemble(self.base, self.candidates, self.root / 'result',
                              {'upower-1.91.4-1.src.rpm', 'kernel-aurora-7.2.10-2.src.rpm'})

    def test_device_security_requires_the_daemon_and_settings_binaries(self):
        fwupd = 'fwupd-2.1.10-1.fc45.aurora2.src.rpm'
        settings = 'gnome-control-center-51.1-1.fc45.aurora6.src.rpm'
        self.rows = {
            'tests.rpm': ('fwupd-tests', 'aarch64', fwupd),
            'daemon.rpm': ('fwupd', 'aarch64', fwupd),
            'settings.rpm': ('gnome-control-center', 'aarch64', settings),
            'filesystem.rpm': ('gnome-control-center-filesystem', 'noarch', settings),
        }
        # Each source still has at least one output when a required RPM is absent.
        for missing in ('daemon.rpm', 'settings.rpm', 'filesystem.rpm'):
            name, arch, source = self.rows[missing]
            with self.subTest(missing=name):
                candidates = self.root / name
                candidates.mkdir()
                for filename in self.rows.keys() - {missing}:
                    (candidates / filename).touch()
                output = self.root / (name + '-out')
                with self.assertRaises(assembly.MissingRequiredPackage) as raised:
                    assembly.assemble(None, candidates, output, {fwupd, settings})
                self.assertEqual(raised.exception.recipe, source.rsplit('-', 2)[0])
                self.assertIn(f'{name}.{arch}', str(raised.exception))
                self.assertFalse(output.exists())
        for filename in self.rows:
            (self.candidates / filename).touch()
        result = assembly.assemble(None, self.candidates, self.root / 'result', {fwupd, settings})
        self.assertEqual(result, sorted(self.rows))

    def test_removed_recipe_is_pruned_from_the_base_snapshot(self):
        self.rpm(self.base, 'retired.rpm', 'retired-package', 'retired-package-1-1.src.rpm')
        self.rpm(self.base, 'mesa.rpm', 'mesa-aurora', 'mesa-aurora-26.3-1.src.rpm')
        self.rpm(self.candidates, 'mesa-new.rpm', 'mesa-aurora', 'mesa-aurora-26.3-2.src.rpm')
        result = assembly.assemble(self.base, self.candidates, self.root / 'result',
                                   {'mesa-aurora-26.3-2.src.rpm'})
        self.assertEqual(result, ['mesa-new.rpm'])

    def test_same_evr_with_changed_payload_is_refused(self):
        source = 'kernel-aurora-7.3.0-61.fc45.aurora.src.rpm'
        self.rpm(self.base, 'kernel-base.rpm', 'kernel-aurora-core', source)
        self.rpm(self.candidates, 'kernel-new.rpm', 'kernel-aurora-core', source)
        (self.base / 'kernel-base.rpm').write_bytes(b'old kernel payload')
        (self.candidates / 'kernel-new.rpm').write_bytes(b'changed kernel payload')
        output = self.root / 'result'
        with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'bump Release.*kernel-aurora-core\.aarch64'):
            assembly.assemble(self.base, self.candidates, output, {source})
        self.assertFalse(output.exists())

    def test_same_evr_with_identical_payload_keeps_authenticated_base(self):
        source = 'mesa-aurora-27.0-5.fc45.aurora.src.rpm'
        self.rpm(self.base, 'mesa-base.rpm', 'mesa-aurora', source)
        self.rpm(self.candidates, 'mesa-rebuilt.rpm', 'mesa-aurora', source)
        (self.base / 'mesa-base.rpm').write_bytes(b'identical payload bytes')
        (self.candidates / 'mesa-rebuilt.rpm').write_bytes(b'identical payload bytes')
        output = self.root / 'result'
        result = assembly.assemble(self.base, self.candidates, output, {source})
        self.assertEqual(result, ['mesa-base.rpm'])

    def same_evr_rebuild(self, base_recipe, candidate_recipe):
        """kwin rebuilt at the published EVR with different bytes; the source
        RPMs hold `base_recipe` and `candidate_recipe` (None: no source RPM)."""
        source = 'kwin-6.8.2-3.fc44.aurora3.src.rpm'
        srpms = self.root / 'srpms'
        srpms.mkdir()
        for directory, name, payload in ((self.base, 'kwin-base.rpm', b'published build'),
                                         (self.candidates, 'kwin-rebuilt.rpm', b'unreproducible rebuild')):
            self.rpm(directory, name, 'kwin', source)
            (directory / name).write_bytes(payload)
        if base_recipe is not None:
            (self.base / source).write_text(base_recipe)
        if candidate_recipe is not None:
            (srpms / source).write_text(candidate_recipe)
        patch.object(assembly, 'recipe_digest', side_effect=lambda p, options=(): p.read_text()).start()
        return source, srpms

    def test_same_evr_rebuild_of_the_same_recipe_keeps_the_published_rpm(self):
        source, srpms = self.same_evr_rebuild('kwin.spec v1', 'kwin.spec v1')
        output = self.root / 'result'
        result = assembly.assemble(self.base, self.candidates, output, {source}, srpms)
        self.assertEqual(result, ['kwin-base.rpm'])
        self.assertEqual((output / 'kwin-base.rpm').read_bytes(), b'published build')

    def test_same_evr_with_a_changed_recipe_is_refused(self):
        source, srpms = self.same_evr_rebuild('kwin.spec v1', 'kwin.spec v2')
        output = self.root / 'result'
        with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'bump Release.*kwin\.aarch64'):
            assembly.assemble(self.base, self.candidates, output, {source}, srpms)
        self.assertFalse(output.exists())

    def test_same_evr_without_both_source_rpms_is_refused(self):
        for base_recipe, candidate_recipe in (('kwin.spec v1', None), (None, 'kwin.spec v1')):
            with self.subTest(base=base_recipe, candidate=candidate_recipe):
                self.setUp()
                source, srpms = self.same_evr_rebuild(base_recipe, candidate_recipe)
                with self.assertRaises(assembly.UnbumpedPayloadReplacement):
                    assembly.assemble(self.base, self.candidates, self.root / 'result', {source}, srpms)
        with self.assertRaises(assembly.UnbumpedPayloadReplacement):
            assembly.assemble(self.base, self.candidates, self.root / 'result', {source})

    def test_unreadable_source_rpms_never_match(self):
        source, srpms = self.same_evr_rebuild('same text', 'same text')
        patch.object(assembly, 'recipe_digest', return_value=None).start()
        with self.assertRaises(assembly.UnbumpedPayloadReplacement):
            assembly.assemble(self.base, self.candidates, self.root / 'result', {source}, srpms)

    def test_bumped_evr_with_changed_payload_is_accepted(self):
        old_source = 'kernel-aurora-7.3.0-61.fc45.aurora.src.rpm'
        new_source = 'kernel-aurora-7.3.0-62.fc45.aurora.src.rpm'
        self.rpm(self.base, 'kernel-61.rpm', 'kernel-aurora-core', old_source)
        self.rpm(self.candidates, 'kernel-62.rpm', 'kernel-aurora-core', new_source)
        (self.base / 'kernel-61.rpm').write_bytes(b'old kernel payload')
        (self.candidates / 'kernel-62.rpm').write_bytes(b'new kernel payload')
        result = assembly.assemble(self.base, self.candidates, self.root / 'result', {new_source})
        self.assertEqual(result, ['kernel-62.rpm'])

    def test_same_evr_owner_group_flag_and_scriptlet_mutations_refused(self):
        source = 'demo-1.0-1.fc45.src.rpm'
        self.rpm(self.base, 'demo-base.rpm', 'demo', source)
        self.rpm(self.candidates, 'demo-new.rpm', 'demo', source)
        base_path = self.base / 'demo-base.rpm'
        cand_path = self.candidates / 'demo-new.rpm'
        base_manifest = (
            'F\t/usr/share/demo/item\tabc123\t33188\t\troot\troot\t0\t\n'
            'POSTIN\x1f:\x1f/bin/sh\x1e'
        )
        variants = {
            'owner': base_manifest.replace('\troot\troot\t0', '\tnobody\troot\t0'),
            'group': base_manifest.replace('\troot\troot\t0', '\troot\tnobody\t0'),
            'flags': base_manifest.replace('\troot\troot\t0', '\troot\troot\t2'),
            'postin': base_manifest.replace('POSTIN\x1f:', 'POSTIN\x1ftrue'),
        }
        for label, mutated in variants.items():
            with self.subTest(variant=label):
                output = self.root / f'result-{label}'
                with patch.object(
                    assembly.subprocess,
                    'check_output',
                    side_effect=lambda cmd, **kw: base_manifest if cmd[-1] == str(base_path) else mutated,
                ):
                    with self.assertRaisesRegex(assembly.UnbumpedPayloadReplacement, r'bump Release.*demo\.aarch64'):
                        assembly.assemble(self.base, self.candidates, output, {source})
                self.assertFalse(output.exists())


def newc(members):
    """An uncompressed newc cpio archive, as rpm2cpio writes one."""
    out = b''
    for name, body in list(members) + [('TRAILER!!!', b'')]:
        encoded = name.encode() + b'\0'
        fields = [0, 0o100644, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(encoded), 0]
        header = b'070701' + b''.join(b'%08X' % field for field in fields)
        out += header + encoded
        out += b'\0' * (-len(out) % 4) + body
        out += b'\0' * (-len(out) % 4)
    return out


class RecipeDigestTests(unittest.TestCase):
    """Two source RPMs compare by the recipe a Fedora release builds from them."""
    LISTING = 'kwin.spec\taaaa\t33188\nkwin-6.8.2.tar.xz\tbbbb\t33188\n'

    def digest(self, parsed, listing=LISTING, spec=b'Name: kwin\n'):
        def run(command, **kwargs):
            if command[0] == 'rpm':
                return listing
            if command[0] == 'rpm2cpio':
                return newc([('kwin.spec', spec), ('kwin-6.8.2.tar.xz', b'xz')])
            if command[0] == 'rpmspec':
                if parsed is None:
                    raise assembly.subprocess.CalledProcessError(1, command)
                return parsed
            raise AssertionError(command)
        with patch.object(assembly.subprocess, 'check_output', side_effect=run):
            return assembly.recipe_digest(Path('kwin.src.rpm'))

    def test_cpio_members_reads_every_file(self):
        archive = newc([('a.spec', b'spec text'), ('b.tar', b'')])
        self.assertEqual(list(assembly.cpio_members(archive)), [('a.spec', b'spec text'), ('b.tar', b'')])
        with self.assertRaises(ValueError):
            list(assembly.cpio_members(b'not cpio'))

    def test_dropped_conditionals_and_changelog_do_not_count(self):
        before = 'Name: kwin\nRelease: 3.fc44.aurora3\nBuildRequires: qt6-qtbase-private-devel\n%changelog\n* old\n'
        after = ('Name: kwin\n\n\nRelease: 3.fc44.aurora3\n\n\nBuildRequires: qt6-qtbase-private-devel\n\n'
                 '%changelog\n* Sun Dec 13 2026 - 6.8.2-4.aurora1\n- Fedora 45 rebuild\n* old\n')
        self.assertIsNotNone(self.digest(before))
        self.assertEqual(self.digest(before), self.digest(after))

    def test_a_change_the_release_builds_counts(self):
        before = 'Name: kwin\nBuildRequires: qt6-qtbase-private-devel\n%build\n%cmake\n'
        for after in ('Name: kwin\nBuildRequires: qt6-qtbase-private-devel >= 6.12\n%build\n%cmake\n',
                      'Name: kwin\nBuildRequires: qt6-qtbase-private-devel\n%build\n%cmake -DX=1\n'):
            with self.subTest(after=after):
                self.assertNotEqual(self.digest(before), self.digest(after))

    def test_a_changed_source_or_patch_counts(self):
        parsed = 'Name: kwin\n'
        self.assertNotEqual(self.digest(parsed),
                            self.digest(parsed, listing=self.LISTING.replace('bbbb', 'cccc')))

    def test_unreadable_recipes_have_no_digest(self):
        self.assertIsNone(self.digest(None))
        self.assertIsNone(self.digest('\n\n%changelog\n* only a changelog\n'))


class RequiredFirefoxTests(unittest.TestCase):
    """A snapshot carries Aurora's firefox and firefox-langpacks together, or fails."""
    SOURCE = 'firefox-160.0-1.fc44.aurora2.src.rpm'
    MESA = 'mesa-aurora-26.3-1.src.rpm'

    setUp = RepositoryTests.setUp

    def rpm(self, directory, filename, name, source, arch='aarch64'):
        (directory / filename).write_text(filename)
        self.rows[filename] = (name, arch, source)

    def assemble(self, expected=(SOURCE, MESA), base=None):
        self.rpm(self.candidates, 'mesa.rpm', 'mesa-aurora', self.MESA)
        return assembly.assemble(base, self.candidates, self.root / 'result', set(expected))

    def assert_refused(self, pattern, **kwargs):
        with self.assertRaisesRegex(ValueError, pattern) as caught:
            self.assemble(**kwargs)
        self.assertFalse((self.root / 'result').exists())
        return caught.exception

    def test_an_aurora_pair_is_published(self):
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', self.SOURCE)
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assertEqual(self.assemble(), ['firefox.rpm', 'langpacks.rpm', 'mesa.rpm'])

    def test_a_pair_reused_from_the_base_snapshot_is_published(self):
        self.rpm(self.base, 'firefox.rpm', 'firefox', self.SOURCE)
        self.rpm(self.base, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assertEqual(self.assemble(base=self.base), ['firefox.rpm', 'langpacks.rpm', 'mesa.rpm'])

    def test_omitting_either_package_fails(self):
        for present, absent in (('firefox', 'firefox-langpacks'), ('firefox-langpacks', 'firefox')):
            with self.subTest(absent=absent):
                for path in self.candidates.glob('*.rpm'):
                    path.unlink()
                self.rpm(self.candidates, 'present.rpm', present, self.SOURCE)
                error = self.assert_refused(f'Snapshot lacks {absent}.aarch64 from {self.SOURCE}')
                self.assertEqual(error.recipe, 'firefox')

    def test_omitting_both_fails_as_an_incomplete_snapshot(self):
        self.assert_refused('Incomplete or stale snapshot.*firefox-160.0-1.fc44.aurora2')

    def test_source_and_debuginfo_packages_do_not_count(self):
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.rpm(self.candidates, 'debuginfo.rpm', 'firefox-debuginfo', self.SOURCE)
        (self.candidates / self.SOURCE).write_text('source')
        self.assert_refused('Snapshot lacks firefox.aarch64')

    def test_another_architecture_does_not_count(self):
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', self.SOURCE, arch='noarch')
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assert_refused('Snapshot lacks firefox.aarch64')

    def test_a_stock_build_cannot_stand_in(self):
        stock = 'firefox-159.0.1-1.fc44.src.rpm'
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', stock)
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', self.SOURCE)
        self.assert_refused('Duplicate|Incomplete|comes from')
        # Nor as the recipe's expected source.
        for path in self.candidates.glob('*.rpm'):
            path.unlink()
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', stock)
        self.rpm(self.candidates, 'langpacks.rpm', 'firefox-langpacks', stock)
        self.assert_refused(f'firefox: {stock} is not an Aurora build', expected=(stock, self.MESA))

    def test_mismatched_versions_fail(self):
        # A fresh firefox with the previous build's langpacks left in the base.
        self.rpm(self.base, 'langpacks-old.rpm', 'firefox-langpacks', 'firefox-159.0-1.fc44.aurora1.src.rpm')
        self.rpm(self.candidates, 'firefox.rpm', 'firefox', self.SOURCE)
        self.assert_refused('Snapshot lacks firefox-langpacks.aarch64', base=self.base)

    def test_a_release_without_the_recipe_is_not_affected(self):
        self.assertEqual(self.assemble(expected=(self.MESA,)), ['mesa.rpm'])


class BaseSnapshotNameTests(unittest.TestCase):
    """testing-20261030.5's manifest lists aura-1.0.0~b1-..., but GitHub
    stored and downloads that asset as aura-1.0.0.b1-...."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.addCleanup(patch.stopall)
        patch.object(assembly, 'verify_signature').start()
        patch.object(assembly.subprocess, 'run').start()

    def snapshot(self, listed, stored):
        content = b'signed aura'
        (self.base / stored).write_bytes(content)
        (self.base / 'manifest.json').write_text(json.dumps({'signing_key': 'F' * 40, 'packages': [
            {'filename': listed, 'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content)}]}))

    def test_a_base_listing_a_tilde_name_matches_the_stored_asset(self):
        self.snapshot('aura-1.0.0~b1-1.fc44.aarch64.rpm', 'aura-1.0.0.b1-1.fc44.aarch64.rpm')
        assembly.verify_base(self.base, Path('key'), 'F' * 40)
        assembly.verify_signature.assert_called_once()

    def test_a_base_asset_under_another_name_is_still_refused(self):
        self.snapshot('aura-1.0.0~b1-1.fc44.aarch64.rpm', 'aura-1.0.0-1.fc44.aarch64.rpm')
        with self.assertRaisesRegex(ValueError, 'inventory differs'):
            assembly.verify_base(self.base, Path('key'), 'F' * 40)

    def test_signer_and_assembler_name_assets_alike(self):
        signing_spec = importlib.util.spec_from_file_location('signing', ROOT / 'scripts/sign-repository.py')
        signing = importlib.util.module_from_spec(signing_spec)
        signing_spec.loader.exec_module(signing)
        for name in ['aura-1.0.0~b1-1.fc44.aarch64.rpm', 'a+b-1-1.noarch.rpm', 'plain-1-1.noarch.rpm']:
            self.assertEqual(assembly.asset_name(name), signing.asset_name(name))


class SignatureTests(unittest.TestCase):
    def test_digest_only_success_is_not_an_authenticated_signature(self):
        with patch.object(assembly.subprocess, 'check_output', return_value='package.rpm: digests OK\n'):
            with self.assertRaisesRegex(ValueError, 'no authenticated signature'):
                assembly.verify_signature(Path('package.rpm'), Path('keydb'))

    def test_imported_key_signature_is_required_in_rpmkeys_output(self):
        output = '    Header OpenPGP V4 EdDSA/SHA512 signature, key fingerprint: abc: OK\n'
        with patch.object(assembly.subprocess, 'check_output', return_value=output):
            assembly.verify_signature(Path('package.rpm'), Path('keydb'))
