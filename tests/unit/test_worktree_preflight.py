"""Repository preflight, including detached, offline and wrong-repository checkouts."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import check_worktree


SCRIPT = Path(check_worktree.__file__).resolve()


class WorktreePreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-b", "master")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "-c", "commit.gpgSign=false", "commit", "--allow-empty", "-m", "fixture")
        self.git("remote", "add", "origin", "git@github.com:adgo07/EquipEffi.git")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def run_check(self, *args, default=""):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.repo,
            env={**os.environ, "CHECKOUT_DEFAULT_BRANCH": default},
            capture_output=True, text=True,
        )

    def test_offline_detached_pr_checkout_without_local_default(self):
        self.git("checkout", "--detach")
        self.git("branch", "-D", "master")
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        result = self.run_check("--checkout", default="master")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("branch=(detached)", result.stdout)
        self.assertIn("master=(no local branch)", result.stdout)

    def test_wrong_origin_fails_before_fetch_and_redacts_credentials(self):
        with patch.object(check_worktree, "git", side_effect=[
            "repo", "https://user:secret@github.com/fork/EquipEffi.git",
        ]) as git:
            with self.assertRaisesRegex(RuntimeError, "origin must identify") as caught:
                check_worktree.preflight()
        self.assertEqual(git.call_count, 2)
        self.assertNotIn("secret", str(caught.exception))

    def test_default_branch_mismatch_is_blocked(self):
        result = self.run_check("--checkout", default="main")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("expected origin default branch master", result.stderr)

    def test_offline_local_branch_and_dirty_state(self):
        (self.repo / "modified").touch()
        result = self.run_check("--checkout")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("default_branch_synced=True", result.stdout)
        self.assertIn("worktree=modified", result.stdout)

    def test_origin_formats_and_lookalikes(self):
        for url in ("https://github.com/adgo07/EquipEffi", "ssh://git@github.com/adgo07/EquipEffi.git"):
            self.assertTrue(check_worktree.canonical_origin(url))
        for url in ("https://github.com@other.example/adgo07/EquipEffi",
                    "https://other.example/adgo07/EquipEffi", "file:///adgo07/EquipEffi"):
            self.assertFalse(check_worktree.canonical_origin(url))
