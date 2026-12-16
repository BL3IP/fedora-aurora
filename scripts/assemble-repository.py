#!/usr/bin/env python3
"""Merge a native build delta with an authenticated, complete RPM snapshot."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fedoralib

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


RPM_CONTENT_QUERY = (
    '[F\t%{FILENAMES}\t%{FILEDIGESTS}\t%{FILEMODES}\t%{FILELINKTOS}'
    '\t%{FILEUSERNAME}\t%{FILEGROUPNAME}\t%{FILEFLAGS}\t%{FILECAPS}'
    '\t%{FILEVERIFYFLAGS}\t%{FILELANGS}\n]'
    '[REQ\t%{REQUIRENAME}\t%{REQUIREFLAGS}\t%{REQUIREVERSION}\n]'
    '[PROV\t%{PROVIDENAME}\t%{PROVIDEFLAGS}\t%{PROVIDEVERSION}\n]'
    '[CONF\t%{CONFLICTNAME}\t%{CONFLICTFLAGS}\t%{CONFLICTVERSION}\n]'
    '[OBS\t%{OBSOLETENAME}\t%{OBSOLETEFLAGS}\t%{OBSOLETEVERSION}\n]'
    '[REC\t%{RECOMMENDNAME}\t%{RECOMMENDFLAGS}\t%{RECOMMENDVERSION}\n]'
    '[SUG\t%{SUGGESTNAME}\t%{SUGGESTFLAGS}\t%{SUGGESTVERSION}\n]'
    '[SUP\t%{SUPPLEMENTNAME}\t%{SUPPLEMENTFLAGS}\t%{SUPPLEMENTVERSION}\n]'
    '[ENH\t%{ENHANCENAME}\t%{ENHANCEFLAGS}\t%{ENHANCEVERSION}\n]'
    '[ORD\t%{ORDERNAME}\t%{ORDERFLAGS}\t%{ORDERVERSION}\n]'
    '[TRIGS\t%{TRIGGERSCRIPTS}\x1e]'
    '[TRIGP\t%{TRIGGERSCRIPTPROG}\x1e]'
    '[TRIGF\t%{TRIGGERSCRIPTFLAGS}\x1e]'
    '[TRIGI\t%{TRIGGERINDEX}\x1e]'
    '[TRIGM\t%{TRIGGERNAME}\t%{TRIGGERFLAGS}\t%{TRIGGERVERSION}\n]'
    '[FTRIGS\t%{FILETRIGGERSCRIPTS}\x1e]'
    '[FTRIGP\t%{FILETRIGGERSCRIPTPROG}\x1e]'
    '[FTRIGF\t%{FILETRIGGERSCRIPTFLAGS}\x1e]'
    '[FTRIGPR\t%{FILETRIGGERPRIORITIES}\x1e]'
    '[FTRIGI\t%{FILETRIGGERINDEX}\x1e]'
    '[FTRIGM\t%{FILETRIGGERNAME}\t%{FILETRIGGERFLAGS}\t%{FILETRIGGERVERSION}\n]'
    '[TFTRIGS\t%{TRANSFILETRIGGERSCRIPTS}\x1e]'
    '[TFTRIGP\t%{TRANSFILETRIGGERSCRIPTPROG}\x1e]'
    '[TFTRIGF\t%{TRANSFILETRIGGERSCRIPTFLAGS}\x1e]'
    '[TFTRIGPR\t%{TRANSFILETRIGGERPRIORITIES}\x1e]'
    '[TFTRIGI\t%{TRANSFILETRIGGERINDEX}\x1e]'
    '[TFTRIGM\t%{TRANSFILETRIGGERNAME}\t%{TRANSFILETRIGGERFLAGS}\t%{TRANSFILETRIGGERVERSION}\n]'
    'PREIN\x1f%|PREIN?{%{PREIN}}:{}|\x1f%|PREINPROG?{%{PREINPROG}}:{}|\x1f%|PREINFLAGS?{%{PREINFLAGS}}:{}|\x1e'
    'POSTIN\x1f%|POSTIN?{%{POSTIN}}:{}|\x1f%|POSTINPROG?{%{POSTINPROG}}:{}|\x1f%|POSTINFLAGS?{%{POSTINFLAGS}}:{}|\x1e'
    'PREUN\x1f%|PREUN?{%{PREUN}}:{}|\x1f%|PREUNPROG?{%{PREUNPROG}}:{}|\x1f%|PREUNFLAGS?{%{PREUNFLAGS}}:{}|\x1e'
    'POSTUN\x1f%|POSTUN?{%{POSTUN}}:{}|\x1f%|POSTUNPROG?{%{POSTUNPROG}}:{}|\x1f%|POSTUNFLAGS?{%{POSTUNFLAGS}}:{}|\x1e'
    'PRETRANS\x1f%|PRETRANS?{%{PRETRANS}}:{}|\x1f%|PRETRANSPROG?{%{PRETRANSPROG}}:{}|\x1f%|PRETRANSFLAGS?{%{PRETRANSFLAGS}}:{}|\x1e'
    'POSTTRANS\x1f%|POSTTRANS?{%{POSTTRANS}}:{}|\x1f%|POSTTRANSPROG?{%{POSTTRANSPROG}}:{}|\x1f%|POSTTRANSFLAGS?{%{POSTTRANSFLAGS}}:{}|\x1e'
    'PREUNTRANS\x1f%|PREUNTRANS?{%{PREUNTRANS}}:{}|\x1f%|PREUNTRANSPROG?{%{PREUNTRANSPROG}}:{}|\x1f%|PREUNTRANSFLAGS?{%{PREUNTRANSFLAGS}}:{}|\x1e'
    'POSTUNTRANS\x1f%|POSTUNTRANS?{%{POSTUNTRANS}}:{}|\x1f%|POSTUNTRANSPROG?{%{POSTUNTRANSPROG}}:{}|\x1f%|POSTUNTRANSFLAGS?{%{POSTUNTRANSFLAGS}}:{}|\x1e'
    'VERIFYSCRIPT\x1f%|VERIFYSCRIPT?{%{VERIFYSCRIPT}}:{}|\x1f%|VERIFYSCRIPTPROG?{%{VERIFYSCRIPTPROG}}:{}|\x1f%|VERIFYSCRIPTFLAGS?{%{VERIFYSCRIPTFLAGS}}:{}|\x1e'
)


def payload_digest(path):
    """SHA-256 of an RPM's signature-independent install-affecting manifest.

    Covers installed files (path, digest, mode, symlink target, owner, group,
    file flags, capabilities), dependencies/provides/conflicts/obsoletes/weak
    deps, triggers, and install/uninstall/transaction scriptlets. Independent
    of GPG signature headers and build-time metadata, so comparing an unsigned
    candidate RPM against a signed base RPM at the same EVR catches real
    payload or metadata changes without false positives on identical rebuilds.
    """
    try:
        rows = subprocess.check_output(
            ['rpm', '-qp', '--qf', RPM_CONTENT_QUERY, str(path)],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return digest(path)
    if not rows:
        return digest(path)
    return hashlib.sha256(rows.encode('utf-8')).hexdigest()


def asset_name(filename):
    """The name GitHub stored a release asset under: other characters
    become '.'. A snapshot signed before sign-repository.py used these
    names lists aura-1.0.0~b1-... while its asset is aura-1.0.0.b1-...."""
    return re.sub(r'[^A-Za-z0-9._-]', '.', filename)


def metadata(path):
    row = subprocess.check_output(['rpm', '-qp', '--qf', '%{NAME}\t%{ARCH}\t%{SOURCERPM}\n', str(path)],
                                  text=True).strip().split('\t')
    if len(row) != 3 or row[1] not in ('aarch64', 'noarch') or not row[2].endswith(('.src.rpm', '.nosrc.rpm')):
        raise ValueError(f'Unsupported binary RPM: {path.name}')
    return tuple(row)


def expected_sources(fedora=44):
    specs = [fedoralib.recipe_files(ROOT, name, fedora)[name + ".spec"] for name in fedoralib.package_names(ROOT)]
    options = [] if fedora == 44 else ["--define", "fedora 45", "--define", "dist .fc45"]
    return {subprocess.check_output([
        'rpmspec', '--srpm', '-q', '--qf', '%{NAME}-%{VERSION}-%{RELEASE}.%|NOSOURCE?{no}:{}|src.rpm', *options, str(spec),
    ], text=True).strip() for spec in specs}


def verify_signature(path, database):
    output = subprocess.check_output([
        'rpmkeys', '--dbpath', str(database), '--checksig', '--verbose', str(path),
    ], text=True)
    if not any(re.search(r'\bsignature\b.*:\s*OK\s*$', line, re.I) for line in output.splitlines()):
        raise ValueError(f'Base RPM has no authenticated signature: {path.name}')


def verify_base(directory, key, fingerprint):
    manifest = json.loads((directory / 'manifest.json').read_text())
    if manifest.get('signing_key') != fingerprint:
        raise ValueError('The base snapshot names another signing key')
    entries = manifest['packages']
    names = {asset_name(row['filename']) for row in entries}
    if len(names) != len(entries) or names != {path.name for path in directory.glob('*.rpm') if not path.name.endswith(('.src.rpm', '.nosrc.rpm'))}:
        raise ValueError('The base RPM inventory differs from its manifest')
    with tempfile.TemporaryDirectory(prefix='aurora-base-rpm-keys-') as temporary:
        subprocess.run(['rpmkeys', '--dbpath', temporary, '--import', str(key)], check=True)
        for entry in entries:
            path = directory / asset_name(entry['filename'])
            if path.is_symlink() or path.parent != directory or path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']:
                raise ValueError(f'Base package checksum mismatch: {path.name}')
            verify_signature(path, temporary)


class IncompleteSnapshot(ValueError):
    def __init__(self, missing, unexpected):
        super().__init__(f'Incomplete or stale snapshot; missing={sorted(missing)}, unexpected={sorted(unexpected)}')
        self.missing = missing


# Binary packages a snapshot must carry together from Aurora's own build of
# their source recipe. Repository priority keeps a system on Aurora's build
# only while it is published; without it dnf moves to Fedora's stock package
# and silently drops what Aurora patches in (Firefox: the V4L2 request video
# decoder). Images without a browser are not affected: this only checks what
# the repository serves.
REQUIRED_TOGETHER = {
    'firefox': (('firefox', 'aarch64'), ('firefox-langpacks', 'aarch64')),
    'ffmpeg': (('libavcodec-free', 'aarch64'), ('libavcodec-freeworld', 'aarch64')),
    # DNF can skip Aurora Settings if only fwupd subpackages are present.
    'fwupd': (('fwupd', 'aarch64'),),
    'gnome-control-center': (('gnome-control-center', 'aarch64'),
                             ('gnome-control-center-filesystem', 'noarch')),
}


class MissingRequiredPackage(ValueError):
    def __init__(self, recipe, message):
        super().__init__(message)
        self.recipe = recipe


class UnbumpedPayloadReplacement(ValueError):
    """A candidate RPM changed installed payload at the same EVR as the live base snapshot."""

    def __init__(self, conflicts):
        lines = [
            f'{name}.{arch} ({source}): payload {old_digest[:12]} -> {new_digest[:12]}'
            for name, arch, source, old_digest, new_digest in conflicts
        ]
        super().__init__(
            'Candidate RPM payload changed without bumping EVR '
            '(bump Release in the spec so dnf upgrades existing installs): '
            + '; '.join(lines)
        )
        self.conflicts = conflicts


def check_required(selected, expected):
    """Each REQUIRED_TOGETHER set is present, built from the expected Aurora source."""
    for recipe, packages in REQUIRED_TOGETHER.items():
        sources = [s for s in expected if s.rsplit('-', 2)[0] == recipe]
        if not sources:
            continue  # The recipe is not part of this release's distribution.
        source = sources[0]
        if '.aurora' not in source.rsplit('-', 1)[1]:
            raise MissingRequiredPackage(recipe, f'{recipe}: {source} is not an Aurora build')
        for name, arch in packages:
            found = selected.get((name, arch))
            if found is None:
                raise MissingRequiredPackage(recipe, f'Snapshot lacks {name}.{arch} from {source}')
            if found[1] != source:
                raise MissingRequiredPackage(recipe, f'{name}.{arch} comes from {found[1]}, not {source}')


def assemble(base, candidates, output, expected):
    fresh = {}
    for path in sorted(candidates.glob('*.rpm')):
        if path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        if path.is_symlink():
            raise ValueError('RPM input is a symlink')
        name, arch, source = metadata(path)
        if (name, arch) in fresh:
            raise ValueError(f'Duplicate candidate package: {name}.{arch}')
        fresh[name, arch] = (path, source)
    if not fresh:
        raise ValueError('No candidate RPMs')
    rebuilt = {source.rsplit('-', 2)[0] for _, source in fresh.values()}
    base_items = {}
    selected = {}
    for path in sorted(base.glob('*.rpm')) if base else []:
        if path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        name, arch, source = metadata(path)
        if (name, arch) in base_items:
            raise ValueError(f'Duplicate base package: {name}.{arch}')
        base_items[name, arch] = (path, source)
        # A base snapshot can outlive a recipe that was intentionally removed
        # from the distribution.  Do not carry that retired source forward;
        # the current recipe set is the repository contract.
        if source not in expected:
            continue
        if source.rsplit('-', 2)[0] not in rebuilt:
            selected[name, arch] = (path, source)
    conflicts = []
    chosen_fresh = {}
    for key, (fresh_path, fresh_source) in sorted(fresh.items()):
        base_entry = base_items.get(key)
        if base_entry is not None and base_entry[1] == fresh_source:
            base_digest = payload_digest(base_entry[0])
            fresh_digest = payload_digest(fresh_path)
            if fresh_digest != base_digest:
                conflicts.append((key[0], key[1], fresh_source, base_digest, fresh_digest))
            else:
                # Identical payload at the same EVR: keep the already-authenticated base RPM.
                chosen_fresh[key] = base_entry
                continue
        chosen_fresh[key] = (fresh_path, fresh_source)
    if conflicts:
        raise UnbumpedPayloadReplacement(conflicts)
    selected.update(chosen_fresh)
    actual = {source for _, source in selected.values()}
    if actual != expected:
        raise IncompleteSnapshot(expected - actual, actual - expected)
    check_required(selected, expected)
    output.mkdir()
    for path, _ in selected.values():
        shutil.copyfile(path, output / path.name)
    return sorted(path.name for path, _ in selected.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fedora-release', type=int, choices=fedoralib.RELEASES, default=44)
    parser.add_argument('--base', type=Path)
    parser.add_argument('--candidates', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--missing-output', type=Path,
                        help='on an incomplete set, write the package names that need a native build')
    args = parser.parse_args()
    if args.base:
        manifest = json.loads((args.base / "manifest.json").read_text())
        if manifest.get("fedora", 44) != args.fedora_release:
            parser.error("Base snapshot belongs to another Fedora release")
        verify_base(args.base, ROOT / 'keys/RPM-GPG-KEY-aurora', (ROOT / 'keys/fingerprint.txt').read_text().strip())
    try:
        names = assemble(args.base, args.candidates, args.output, expected_sources(args.fedora_release))
    except IncompleteSnapshot as error:
        if args.missing_output:
            args.missing_output.write_text(' '.join(sorted(n.rsplit('-', 2)[0] for n in error.missing)) + '\n')
        raise
    except MissingRequiredPackage as error:
        if args.missing_output:
            args.missing_output.write_text(error.recipe + '\n')
        raise
    print(f'Assembled {len(names)} RPMs covering every current source recipe')


if __name__ == '__main__':
    main()
