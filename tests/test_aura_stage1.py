import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class AuraStage1Tests(unittest.TestCase):
    def test_canonical_stage1_release_is_vendored_and_verified(self):
        release = json.loads((ROOT / 'sources.json').read_text())['aura']['extra_sources']['aura-stage1-release']
        self.assertEqual(release['release_tag'], 'v1.0.0b21')
        self.assertEqual(release['archive_file'], 'aura-1.0.0b21-stage1.zip')
        self.assertEqual(release['sha256'], '061176f2985d3253ee1c4bd580d99a23840e18553e18ed865667f37293b31930')

        spec = (ROOT / 'packages/aura/aura.spec').read_text()
        self.assertIn(f"Source2: {release['archive_file']}\n", spec)
        self.assertIn('python3 -m zipfile -e %{SOURCE2} ../stage1-release\n', spec)
        self.assertIn('sha256sum -c -', spec)
        for member, name, macro in (
            ('aura.bin', 'aura-raw.bin', 'stage1_raw_sha256'),
            ('aura.macho', 'aura.macho', 'stage1_macho_sha256'),
            ('aura-boot.macho', 'aura-boot.macho', 'stage1_boot_macho_sha256'),
        ):
            expected = release['files'][name]
            self.assertEqual(expected['member'], member)
            with self.subTest(name=name):
                self.assertIn(f'%global {macro} {expected["sha256"]}\n', spec)
                self.assertIn(f'cp ../stage1-release/{member} ../aurora-stage1/{name}\n', spec)
                self.assertNotIn(f'cp build/{member} ../aurora-stage1/{name}\n', spec)
                self.assertIn(f'%{{{macro}}}  %{{buildroot}}%{{_datadir}}/aura/stage1/{name}', spec)

    def test_canonical_stage2_release_is_vendored_and_verified(self):
        pin = json.loads((ROOT / 'sources.json').read_text())['aura']
        release = pin['extra_sources']['aura-stage2-release']
        # The Stage 2 release and the source pin name one commit, so a pin bump
        # without a matching release fails here.
        self.assertEqual(release['commit'], pin['commit'])
        self.assertEqual(release['source_url'], 'https://github.com/aurora-silicon/aura/releases/download/'
                         f"{release['release_tag']}/{release['archive_file']}")
        self.assertEqual(release['files']['aura.bin']['member'], 'aura.bin')
        spec = (ROOT / 'packages/aura/aura.spec').read_text()
        self.assertIn(f"%global commit {pin['commit']}\n", spec)
        self.assertIn(f"Source3: {release['archive_file']}\n", spec)
        self.assertIn(f"%global stage2_sha256 {release['files']['aura.bin']['sha256']}\n", spec)
        self.assertIn('python3 -m zipfile -e %{SOURCE3} ../stage2-release\n', spec)
        install = spec.split('%install\n', 1)[1].split('%files\n', 1)[0]
        self.assertIn('install -Dm644 ../stage2-release/aura.bin %{buildroot}/usr/lib/aurora-boot/aura.bin\n', install)
        self.assertIn('%{stage2_sha256}  %{buildroot}/usr/lib/aurora-boot/aura.bin\n', install)
        self.assertNotIn('build/aura.bin %{buildroot}/usr/lib/aurora-boot', spec)

    def test_stage1_hash_check_rejects_mismatch_and_accepts_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage1_dir = Path(tmp) / 'usr/share/aura/stage1'
            stage1_dir.mkdir(parents=True)
            manifest_lines = []
            for name, payload in (('aura-raw.bin', b'raw'), ('aura.macho', b'macho'), ('aura-boot.macho', b'boot')):
                p = stage1_dir / name
                p.write_bytes(payload)
                manifest_lines.append(f'{hashlib.sha256(payload).hexdigest()}  {p}\n')
            manifest = ''.join(manifest_lines)
            ok = subprocess.run(['sha256sum', '-c', '-'], input=manifest, text=True, capture_output=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            (stage1_dir / 'aura-raw.bin').write_bytes(b'rebuilt-mismatch')
            bad = subprocess.run(['sha256sum', '-c', '-'], input=manifest, text=True, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)


if __name__ == '__main__':
    unittest.main()
