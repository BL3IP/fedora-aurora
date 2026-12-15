"""Subset validation workflows must skip unrelated sources.json pin updates."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SubsetAffectedTests(unittest.TestCase):
    def run_helper(self, packages, paths, *, changed_sources=None, touch_files=(),
                   event_name="pull_request", before_override=None, remove_sources=()):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            shutil.copyfile(ROOT / "scripts/ci-subset-affected.py", root / "scripts/ci-subset-affected.py")
            sources = {
                "mesa-aurora": {"commit": "old"},
                "libfprint": {"commit": "old"},
                "aurora-xart": {"commit": "old"},
                "upower-aurora": {"commit": "old"},
            }
            (root / "sources.json").write_text(json.dumps(sources))

            def git(*args):
                return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

            git("init", "-q")
            git("add", ".")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "base")
            base = git("rev-parse", "HEAD")

            if changed_sources:
                sources.update(changed_sources)
            for key in remove_sources:
                sources.pop(key, None)
            (root / "sources.json").write_text(json.dumps(sources))
            for rel in touch_files:
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("# changed\n")

            git("add", ".")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "--allow-empty", "-qm", "head")
            head = git("rev-parse", "HEAD")

            before = base if before_override is None else before_override
            event = root / "event.json"
            event.write_text(json.dumps({"before": before, "pull_request": {"base": {"sha": before}}}))
            env = {
                **os.environ,
                "GITHUB_EVENT_NAME": event_name,
                "GITHUB_EVENT_PATH": str(event),
                "GITHUB_SHA": head,
            }
            cmd = ["python3", str(root / "scripts/ci-subset-affected.py")]
            for pkg in packages:
                cmd += ["--package", pkg]
            for pat in paths:
                cmd += ["--path", pat]
            out = subprocess.check_output(cmd, env=env, text=True, stderr=subprocess.DEVNULL).strip()
            return out

    def test_unrelated_sources_key_skips_pr_and_push(self):
        for event in ("pull_request", "push"):
            with self.subTest(event=event):
                self.assertEqual(
                    self.run_helper(["libfprint", "aurora-xart"], ["scripts/build-rpm"],
                                    changed_sources={"mesa-aurora": {"commit": "new"}},
                                    event_name=event),
                    "run=false",
                )

    def test_affected_sources_key_runs(self):
        self.assertEqual(
            self.run_helper(["libfprint", "aurora-xart"], ["scripts/build-rpm"],
                            changed_sources={"mesa-aurora": {"commit": "new"}, "libfprint": {"commit": "new"}}),
            "run=true",
        )

    def test_added_or_removed_affected_sources_key_runs(self):
        self.assertEqual(
            self.run_helper(["aurora-sep"], [], changed_sources={"aurora-sep": {"commit": "new"}}),
            "run=true",
        )
        self.assertEqual(
            self.run_helper(["upower-aurora"], [], remove_sources=("upower-aurora",)),
            "run=true",
        )

    def test_direct_package_file_runs(self):
        self.assertEqual(
            self.run_helper(["libfprint", "aurora-sep"], ["scripts/build-rpm"],
                            touch_files=("packages/libfprint/libfprint.spec",)),
            "run=true",
        )

    def test_explicit_script_or_workflow_path_runs(self):
        self.assertEqual(
            self.run_helper(["upower-aurora"], ["scripts/test-upower-upgrade", ".github/workflows/upower-fedora45.yml"],
                            touch_files=("scripts/test-upower-upgrade",)),
            "run=true",
        )

    def test_workflow_call_and_dispatch_always_run(self):
        for event in ("workflow_call", "workflow_dispatch"):
            with self.subTest(event=event):
                self.assertEqual(
                    self.run_helper(["upower-aurora"], [],
                                    changed_sources={"mesa-aurora": {"commit": "new"}},
                                    event_name=event),
                    "run=true",
                )

    def test_missing_or_zero_before_sha_fails_open(self):
        for before in ("", "0" * 40, "f" * 40):
            with self.subTest(before=before):
                self.assertEqual(
                    self.run_helper(["libfprint"], [],
                                    changed_sources={"mesa-aurora": {"commit": "new"}},
                                    event_name="push", before_override=before),
                    "run=true",
                )

    def test_workflows_cover_their_own_path_filters(self):
        for wf_name in ("touchid-fedora45.yml", "upower-fedora45.yml"):
            text = (ROOT / ".github/workflows" / wf_name).read_text()
            with self.subTest(workflow=wf_name):
                self.assertIn("scripts/ci-subset-affected.py", text)
                pkgs = set(re.findall(r"--package\s+([A-Za-z0-9_.-]+)", text))
                paths = set(re.findall(r"--path\s+([A-Za-z0-9_./-]+)", text))
                self.assertIn(f".github/workflows/{wf_name}", paths)
                self.assertIn("scripts/ci-subset-affected.py", paths)
                # Every package listed in the workflow path filter must be passed as --package.
                for pkg in re.findall(r"packages/([A-Za-z0-9_.-]+)/\*\*", text):
                    self.assertIn(pkg, pkgs)
                # Every script listed in the workflow path filter must be passed as --path.
                for script in re.findall(r"scripts/[A-Za-z0-9_.-]+", text.split("jobs:")[0]):
                    self.assertIn(script, paths)
