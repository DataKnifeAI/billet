#!/usr/bin/env python3
"""Tests for semantic versioning and the release artifact build."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEXT_VERSION = ROOT / "scripts" / "next_version.py"
BUILD_RELEASE = ROOT / "scripts" / "build_release.sh"


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "billet-test",
        "GIT_AUTHOR_EMAIL": "billet-test@example.invalid",
        "GIT_COMMITTER_NAME": "billet-test",
        "GIT_COMMITTER_EMAIL": "billet-test@example.invalid",
    }
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=env
    )


class NextVersionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        git(self.repo, "init", "-q", "-b", "main")

    def tearDown(self):
        self._tmp.cleanup()

    def commit(self, message: str):
        (self.repo / "file.txt").write_text(message)
        git(self.repo, "add", "file.txt")
        git(self.repo, "commit", "-q", "-m", message)

    def tag(self, name: str):
        git(self.repo, "tag", name)

    def run_next(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(NEXT_VERSION), "--cwd", str(self.repo)],
            capture_output=True, text=True, check=False,
        )

    def test_first_release_from_feature_is_minor(self):
        self.commit("chore: initial import")
        self.assertEqual(self.run_next().returncode, 3)
        self.commit("feat: tiered model table")
        r = self.run_next()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), "0.1.0")

    def test_patch_minor_major_after_tag(self):
        self.commit("feat: init")
        self.tag("v0.1.0")
        self.commit("docs: README")
        self.assertEqual(self.run_next().returncode, 3)
        self.commit("fix: stop orphaned children")
        self.assertEqual(self.run_next().stdout.strip(), "0.1.1")
        self.tag("v0.1.1")
        self.commit("feat(router): tiers")
        self.assertEqual(self.run_next().stdout.strip(), "0.2.0")
        self.tag("v0.2.0")
        self.commit("perf: faster load")
        self.assertEqual(self.run_next().stdout.strip(), "0.2.1")
        self.tag("v0.2.1")
        self.commit("feat!: drop legacy flags")
        self.assertEqual(self.run_next().stdout.strip(), "1.0.0")

    def test_breaking_footer_is_major(self):
        self.commit("feat: init")
        self.tag("v1.2.3")
        self.commit("fix: change default\n\nBREAKING CHANGE: port moved")
        self.assertEqual(self.run_next().stdout.strip(), "2.0.0")

    def test_highest_bump_wins(self):
        self.commit("feat: init")
        self.tag("v1.0.0")
        self.commit("fix: one")
        self.commit("feat: two")
        self.assertEqual(self.run_next().stdout.strip(), "1.1.0")

    def test_breaking_is_never_downgraded_by_feat(self):
        self.commit("feat: init")
        self.tag("v1.0.0")
        self.commit("feat!: breaking first")
        self.commit("feat: minor later")
        self.assertEqual(self.run_next().stdout.strip(), "2.0.0")

    def test_bump_for_is_order_independent(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("billet_next_version", NEXT_VERSION)
        mod = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(mod)
        self.assertEqual(mod.bump_for(["feat: x", "feat!: y"]), "major")
        self.assertEqual(mod.bump_for(["feat!: y", "feat: x"]), "major")
        self.assertEqual(mod.bump_for(["fix: a", "feat: b"]), "minor")
        self.assertEqual(mod.bump_for(["feat: b", "fix: a"]), "minor")

    def test_non_semver_nearest_tag_falls_back_to_reachable_semver(self):
        self.commit("feat: init")
        self.tag("v1.0.0")
        self.commit("fix: rc cleanup")
        self.tag("v1.0.0-rc1")  # nearest tag, not strict SemVer
        self.commit("fix: after rc")
        self.assertEqual(self.run_next().stdout.strip(), "1.0.1")

    def test_newest_tag_by_history_not_highest_semver(self):
        self.commit("feat: init")
        self.tag("v2.0.0")  # older commit carries a higher semver
        self.commit("fix: a")
        self.commit("chore: tag the newer commit")
        self.tag("v1.3.0")  # newer commit carries a lower semver
        self.commit("fix: after newer tag")
        self.assertEqual(self.run_next().stdout.strip(), "1.3.1")

    def test_non_conventional_commits_do_not_release(self):
        self.commit("feat: init")
        self.tag("v1.0.0")
        self.commit("just some message")
        self.assertEqual(self.run_next().returncode, 3)


class BuildReleaseTests(unittest.TestCase):
    def run_build(self, *args: str, env_extra: dict | None = None):
        env = {**os.environ, **(env_extra or {})}
        return subprocess.run(
            ["bash", str(BUILD_RELEASE), *args],
            cwd=ROOT, capture_output=True, text=True, check=False, env=env,
        )

    def test_rejects_non_semver_version(self):
        with tempfile.TemporaryDirectory() as td:
            r = self.run_build("1.0", env_extra={"BILLET_DIST": td})
            self.assertEqual(r.returncode, 2)
            self.assertIn("SemVer", r.stderr)

    def test_builds_tarball_and_checksum(self):
        with tempfile.TemporaryDirectory() as td:
            r = self.run_build("v1.2.3", env_extra={"BILLET_DIST": td})
            self.assertEqual(r.returncode, 0, r.stderr)
            tar_path = Path(td) / "billet-1.2.3.tar.gz"
            self.assertTrue(tar_path.is_file())

            sums = (Path(td) / "SHA256SUMS").read_text().strip()
            digest = hashlib.sha256(tar_path.read_bytes()).hexdigest()
            self.assertEqual(sums, f"{digest}  billet-1.2.3.tar.gz")

            with tarfile.open(tar_path) as tf:
                names = set(tf.getnames())
                self.assertIn("billet-1.2.3/bin/billet", names)
                self.assertIn("billet-1.2.3/lib/models.py", names)
                self.assertIn("billet-1.2.3/models.json", names)
                self.assertIn("billet-1.2.3/install.sh", names)
                self.assertNotIn("billet-1.2.3/scripts", names)
                version = tf.extractfile("billet-1.2.3/VERSION").read().decode()
                self.assertEqual(version.strip(), "v1.2.3")


if __name__ == "__main__":
    unittest.main()
