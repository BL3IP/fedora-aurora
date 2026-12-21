"""channel-site.py served: a deployment counts as live only once the public site serves it."""
import contextlib
import hashlib
import importlib.util
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
spec = importlib.util.spec_from_file_location('channel_site', ROOT / 'scripts/channel-site.py')
site_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site_module)

URL = 'https://aurorasilicon.org/fedora-aurora'


def repodata(root, rel, name):
    """A channel's signed metadata at root/rel: repomd.xml listing one primary file."""
    primary = f'<metadata>{name}</metadata>'.encode()
    digest = hashlib.sha256(primary).hexdigest()
    directory = root / rel / 'repodata'
    directory.mkdir(parents=True)
    (directory / f'{digest}-primary.xml.zst').write_bytes(primary)
    (directory / 'repomd.xml').write_text(
        '<?xml version="1.0"?>\n<repomd xmlns="http://linux.duke.edu/metadata/repo">'
        f'<revision>{name}</revision><data type="primary"><checksum type="sha256">{digest}</checksum>'
        f'<location href="repodata/{digest}-primary.xml.zst"/></data></repomd>\n')
    (directory / 'repomd.xml.asc').write_text(f'signature of {name}\n')


class Served(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix='aurora-served-'))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        for rel in ('44/testing/aarch64', '45/testing/aarch64'):
            repodata(self.work / 'old', rel, 'old')
            repodata(self.work / 'new', rel, 'new')
        self.deployed = self.work / 'deployed'
        for path in (self.work / 'new').rglob('repomd.xml*'):
            target = self.deployed / path.relative_to(self.work / 'new')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)

    def public(self, flips_after, stale_files_after_flip=0):
        """A public site whose cache serves the old snapshot for flips_after repomd.xml reads."""
        reads = {'repomd': 0, 'files': 0}

        def fetch(url, bust=False):
            self.assertTrue(url.startswith(URL + '/'), url)
            rel = url[len(URL) + 1:]
            if rel.endswith('repodata/repomd.xml'):
                reads['repomd'] += 1
            new = reads['repomd'] > flips_after
            if not rel.endswith(('repomd.xml', 'repomd.xml.asc')):
                reads['files'] += 1
                new = new and reads['files'] > stale_files_after_flip
            path = (self.work / ('new' if new else 'old')) / rel
            return path.read_bytes() if path.exists() else None
        return fetch

    def wait(self, fetch, wait=600):
        clock = {'now': 0.0}

        def sleep(seconds):
            clock['now'] += seconds
        with contextlib.redirect_stderr(io.StringIO()):
            result = site_module.served(self.deployed, URL, wait=wait, interval=30, fetch=fetch,
                                        sleep=sleep, clock=lambda: clock['now'])
        return result, clock['now']

    def test_live_only_once_every_channel_is_served(self):
        result, waited = self.wait(self.public(flips_after=3))
        self.assertEqual(sorted(result), ['44/testing/aarch64', '45/testing/aarch64'])
        self.assertEqual(result['45/testing/aarch64'], hashlib.sha256(
            (self.deployed / '45/testing/aarch64/repodata/repomd.xml').read_bytes()).hexdigest())
        self.assertGreater(waited, 0)

    def test_new_repomd_with_stale_listed_files_is_not_live(self):
        _, waited = self.wait(self.public(flips_after=0, stale_files_after_flip=1))
        self.assertEqual(waited, 30)

    def test_a_site_that_never_serves_the_deployment_fails(self):
        with self.assertRaises(SystemExit) as raised:
            self.wait(self.public(flips_after=10 ** 6), wait=120)
        self.assertIn('does not serve this deployment yet', str(raised.exception))

    def test_an_empty_deployment_is_refused(self):
        with self.assertRaises(SystemExit):
            site_module.served(self.work / 'nothing', URL, wait=0)



class KeepPrevious(unittest.TestCase):
    """A cache may serve the old index after a deployment; what it lists must still be there."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix='aurora-previous-'))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        for name in ('old', 'new'):
            repodata(self.work, name, name)
        self.old, self.new = self.work / 'old', self.work / 'new'

    def test_the_old_index_still_finds_its_files_and_the_new_metadata_is_unchanged(self):
        before = {path.name: path.read_bytes() for path in (self.new / 'repodata').iterdir()}
        kept = site_module.keep_previous_metadata(self.old, self.new)
        listed = [path for path in (self.old / 'repodata').iterdir() if 'primary' in path.name]
        self.assertEqual(kept, [f'repodata/{path.name}' for path in listed])
        after = {path.name: path.read_bytes() for path in (self.new / 'repodata').iterdir()}
        self.assertEqual(after, {**before, listed[0].name: listed[0].read_bytes()})

    def test_the_same_snapshot_adds_nothing(self):
        shutil.copytree(self.old, self.work / 'same')
        self.assertEqual(site_module.keep_previous_metadata(self.old, self.work / 'same'), [])

    def test_changed_or_oddly_named_files_are_refused(self):
        primary = next(path for path in (self.old / 'repodata').iterdir() if 'primary' in path.name)
        content = primary.read_bytes()
        primary.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'does not match'):
            site_module.keep_previous_metadata(self.old, self.new)
        primary.write_bytes(content)
        index = self.old / 'repodata/repomd.xml'
        index.write_text(index.read_text().replace(f'repodata/{primary.name}', 'repodata/repomd.xml.asc'))
        with self.assertRaisesRegex(ValueError, 'not named by its checksum'):
            site_module.keep_previous_metadata(self.old, self.new)


if __name__ == '__main__':
    unittest.main()
