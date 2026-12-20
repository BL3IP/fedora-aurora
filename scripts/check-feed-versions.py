#!/usr/bin/env python3
"""Refuse a package set that would move any RPM to an older version.

Each side is a directory of binary RPMs (read with `rpm -qp`) or a DNF
repository directory containing repodata/repomd.xml (read without rpm). EVRs
compare with RPM's rules per (name, arch), so dnf would never see the new set
as a downgrade. Removed packages are reported without failing.
"""
import argparse
import gzip
import hashlib
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import updatelib as lib  # noqa: E402

REPO = '{http://linux.duke.edu/metadata/repo}'
COMMON = '{http://linux.duke.edu/metadata/common}'


def decompress(data):
    if data[:2] == b'\x1f\x8b':
        return gzip.decompress(data)
    if data[:4] == b'\x28\xb5\x2f\xfd':
        return subprocess.run(['zstd', '-dc'], input=data, capture_output=True, check=True).stdout
    if data[:6] == b'\xfd7zXZ\x00':
        import lzma
        return lzma.decompress(data)
    return data


def primary_packages(directory):
    repomd = ET.parse(directory / 'repodata/repomd.xml').getroot()
    primary = next(data for data in repomd.findall(f'{REPO}data') if data.get('type') == 'primary')
    location = primary.find(f'{REPO}location').get('href')
    expected = primary.find(f'{REPO}checksum').text
    path = directory / location
    if lib.sha256_file(path) != expected:
        raise ValueError(f'{path}: checksum does not match repomd.xml')
    return ET.fromstring(decompress(path.read_bytes())).findall(f'{COMMON}package')


def package_digests(directory):
    # Compare all signed RPMs, including older parallel-installable kernels
    # and same-version replacements that a highest-EVR comparison misses.
    result = set()
    for package in primary_packages(Path(directory)):
        name = package.findtext(f'{COMMON}name')
        digest = package.find(f'{COMMON}checksum')
        if not name or digest is None or digest.get('type') != 'sha256' or not digest.text:
            raise ValueError('Incomplete RPM identity in primary metadata')
        result.add((name, digest.text))
    if not result:
        raise ValueError('Empty RPM inventory')
    return result


def repository_versions(directory):
    versions = {}
    for package in primary_packages(directory):
        name = package.find(f'{COMMON}name').text
        arch = package.find(f'{COMMON}arch').text
        if arch == 'src':
            continue
        version = package.find(f'{COMMON}version')
        evr = (version.get('epoch') or '0', version.get('ver'), version.get('rel'))
        key = f'{name}.{arch}'
        if key not in versions or lib.rpm_evr_compare(evr, versions[key]) > 0:
            versions[key] = evr
    return versions


def rpm_versions(directory):
    versions = {}
    for path in sorted(directory.glob('*.rpm')):
        if path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        row = subprocess.check_output(['rpm', '-qp', '--qf', '%{NAME}\t%{ARCH}\t%{EPOCHNUM}\t%{VERSION}\t%{RELEASE}',
                                       str(path)], text=True).split('\t')
        key = f'{row[0]}.{row[1]}'
        evr = (row[2], row[3], row[4])
        if key not in versions or lib.rpm_evr_compare(evr, versions[key]) > 0:
            versions[key] = evr
    return versions


def versions(source):
    source = Path(source)
    return repository_versions(source) if (source / 'repodata/repomd.xml').exists() else rpm_versions(source)


def label(evr):
    epoch, version, release = evr
    return f'{epoch + ":" if epoch not in ("", "0") else ""}{version}-{release}'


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


def rpm_payload_digest(path):
    """SHA-256 of an RPM's signature-independent install-affecting manifest.

    Covers installed files (path, digest, mode, symlink target, owner, group,
    file flags, capabilities), dependencies/provides/conflicts/obsoletes/weak
    deps, triggers, and install/uninstall/transaction scriptlets.
    """
    try:
        rows = subprocess.check_output(
            ['rpm', '-qp', '--qf', RPM_CONTENT_QUERY, str(path)],
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return lib.sha256_file(path)
    if not rows:
        return lib.sha256_file(path)
    return hashlib.sha256(rows.encode('utf-8')).hexdigest()


def rpm_paths_by_key(directory):
    paths = {}
    for path in sorted(directory.glob('*.rpm')):
        if path.name.endswith(('.src.rpm', '.nosrc.rpm')):
            continue
        row = subprocess.check_output(['rpm', '-qp', '--qf', '%{NAME}\t%{ARCH}\t%{EPOCHNUM}\t%{VERSION}\t%{RELEASE}',
                                       str(path)], text=True).split('\t')
        key = f'{row[0]}.{row[1]}'
        evr = (row[2], row[3], row[4])
        if key not in paths or lib.rpm_evr_compare(evr, paths[key][0]) > 0:
            paths[key] = (evr, path)
    return paths


def same_version_payload_drift(old_dir, new_dir):
    """Find (key, evr, old_digest, new_digest) where EVR is unchanged but RPM payload differs."""
    old_dir, new_dir = Path(old_dir), Path(new_dir)
    if (old_dir / 'repodata/repomd.xml').exists() or (new_dir / 'repodata/repomd.xml').exists():
        return []
    old_map, new_map = rpm_paths_by_key(old_dir), rpm_paths_by_key(new_dir)
    drift = []
    for key in sorted(old_map.keys() & new_map.keys()):
        old_evr, old_path = old_map[key]
        new_evr, new_path = new_map[key]
        if old_evr != new_evr:
            continue
        old_pd, new_pd = rpm_payload_digest(old_path), rpm_payload_digest(new_path)
        if old_pd != new_pd:
            drift.append((key, old_evr, old_pd, new_pd))
    return drift


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old', required=True)
    parser.add_argument('--new', required=True)
    parser.add_argument('--allow-downgrade', action='store_true')
    parser.add_argument('--auto-deploy-packages', help='space-separated binary RPM names allowed to change')
    parser.add_argument('--changes-output', type=Path,
                        help='write the number of changed, added and removed packages here')
    args = parser.parse_args()
    old, new = versions(args.old), versions(args.new)
    downgraded, removed, added = lib.regressions(old, new, lib.rpm_evr_compare)
    changed = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
    for key in changed:
        print(f'{key}: {label(old[key])} -> {label(new[key])}')
    for key in added:
        print(f'{key}: new at {label(new[key])}')
    for key in removed:
        print(f'{key}: removed (was {label(old[key])})')
    if args.changes_output:
        args.changes_output.write_text(f'{len(changed) + len(added) + len(removed)}\n')
    if downgraded:
        for key, before, after in downgraded:
            print(f'DOWNGRADE {key}: {label(before)} -> {label(after)}', file=sys.stderr)
        if not args.allow_downgrade:
            raise SystemExit('The candidate would downgrade installed packages; see above.')
    if args.auto_deploy_packages is not None:
        allowed = set(args.auto_deploy_packages.split())
        difference = package_digests(args.old) ^ package_digests(args.new)
        held = sorted({name for name, _ in difference} - allowed)
        if held or not allowed:
            raise SystemExit('Manual Testing deployment required: ' + (', '.join(held) or 'empty allowlist'))
    drift = same_version_payload_drift(args.old, args.new)
    if drift:
        for key, evr, before_pd, after_pd in drift:
            print(
                f'SAME-VERSION PAYLOAD DRIFT {key} at {label(evr)}: '
                f'{before_pd[:12]} -> {after_pd[:12]} (bump Release so dnf upgrades existing installs)',
                file=sys.stderr,
            )
        raise SystemExit('Candidate RPM payload changed without bumping EVR; see above.')
    print(f'{len(changed)} changed, {len(added)} added, {len(removed)} removed, {len(downgraded)} downgraded')


if __name__ == '__main__':
    main()
