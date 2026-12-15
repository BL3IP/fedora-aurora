#!/usr/bin/env python3
"""Decide whether a subset validation workflow is affected by a PR or push.

GitHub's workflow path filter matches sources.json as a whole, so a pin update
for any unrelated package triggers subset workflows (Touch ID, UPower) on
ubuntu-24.04-arm. This helper applies the same sources.json key diff as
scripts/ci-plan.py so those workflows run only when one of their packages,
build/test scripts, or workflow files actually changed.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def git_output(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.PIPE)


def resolve_before(root, event_name, event, sha):
    if event_name == "pull_request":
        # GITHUB_SHA is GitHub's test merge of the PR head into the base;
        # its first parent is the exact base commit of the merge preview.
        try:
            return git_output(root, "rev-parse", f"{sha}^1").strip()
        except subprocess.CalledProcessError:
            return event.get("pull_request", {}).get("base", {}).get("sha", "")
    return event.get("before", "")


def matches_path(changed_path, patterns):
    for pat in patterns:
        if pat.endswith("/"):
            if changed_path.startswith(pat):
                return True
        elif changed_path == pat:
            return True
    return False


def is_affected(root, event_name, event, sha, packages, paths):
    if event_name not in ("pull_request", "push"):
        return True, f"event {event_name!r} always runs"
    before = resolve_before(root, event_name, event, sha)
    if not before or not before.strip("0"):
        return True, "no base SHA (fail-open)"
    try:
        changed_files = git_output(root, "diff", "--name-only", before, sha).splitlines()
    except subprocess.CalledProcessError as err:
        return True, f"git diff failed ({err.returncode}); fail-open"

    pkg_set = set(packages)
    pkg_prefixes = tuple(f"packages/{p}/" for p in packages)
    for rel in changed_files:
        if not rel or rel == "sources.json":
            continue
        if rel.startswith(pkg_prefixes) or matches_path(rel, paths):
            return True, f"matched path {rel}"

    if "sources.json" in changed_files:
        try:
            prev_raw = git_output(root, "show", f"{before}:sources.json")
            prev = json.loads(prev_raw)
            curr = json.loads((root / "sources.json").read_text())
        except (subprocess.CalledProcessError, OSError, ValueError) as err:
            return True, f"could not diff sources.json ({err}); fail-open"
        changed_keys = {k for k in prev.keys() | curr.keys() if prev.get(k) != curr.get(k)}
        hit = sorted(changed_keys & pkg_set)
        if hit:
            return True, f"affected sources.json keys: {hit}"
        return False, f"unrelated sources.json keys only: {sorted(changed_keys)}"

    return False, "no matching paths changed"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", action="append", default=[], dest="packages",
                        help="Package name (matches packages/<name>/ and sources.json key)")
    parser.add_argument("--path", action="append", default=[], dest="paths",
                        help="Exact file path or trailing-slash directory prefix")
    args = parser.parse_args(argv)

    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    sha = os.environ.get("GITHUB_SHA", "HEAD")
    event = json.loads(Path(event_path).read_text()) if event_path and Path(event_path).is_file() else {}

    run, reason = is_affected(ROOT, event_name, event, sha, args.packages, args.paths)
    print(f"ci-subset-affected: run={str(run).lower()} ({reason})", file=sys.stderr)
    print("run=" + ("true" if run else "false"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
