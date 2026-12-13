"""Source provenance is read from real Git, not a hand-rolled index parser."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support_env import b2_probe


class ProvenanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="b2-git-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self._git("init")
        self._git("config", "user.email", "probe@example.invalid")
        self._git("config", "user.name", "Probe")
        self._git("config", "commit.gpgsign", "false")
        (self.root / "tracked.txt").write_text("one", encoding="utf-8")
        self._git("add", "tracked.txt")
        self._git("commit", "-m", "init")
        (self.root / "infra" / "scripts" / "probes").mkdir(parents=True)

    def _git(self, *args: str) -> str:
        completed = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return completed.stdout.strip()

    def test_undecodable_git_output_is_unknown_not_a_crash(self):
        def runner(*args, **kwargs):
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

        import b2_provenance

        with self.assertRaises(b2_provenance._GitError):
            b2_provenance._run_git(self.root, ["status"], git_binary="git", runner=runner)

    def test_clean_worktree(self):
        identity = b2_probe.source_identity(self.root)
        self.assertEqual(identity["commit"], self._git("rev-parse", "HEAD"))
        self.assertFalse(identity["dirty"])
        self.assertIsNone(identity["dirty_path_digest"])
        self.assertEqual(identity["dirty_basis"], "git_worktree_clean")

    def test_staged_change_only_is_dirty(self):
        (self.root / "tracked.txt").write_text("two", encoding="utf-8")
        self._git("add", "tracked.txt")
        # Worktree now matches the index; only the staged set proves the change.
        identity = b2_probe.source_identity(self.root)
        self.assertTrue(identity["dirty"])
        self.assertEqual(len(identity["dirty_path_digest"]), 64)

    def test_unstaged_change_is_dirty(self):
        (self.root / "tracked.txt").write_text("two", encoding="utf-8")
        self.assertTrue(b2_probe.source_identity(self.root)["dirty"])

    def test_added_file_is_dirty(self):
        (self.root / "added.txt").write_text("new", encoding="utf-8")
        self._git("add", "added.txt")
        self.assertTrue(b2_probe.source_identity(self.root)["dirty"])

    def test_deleted_file_is_dirty(self):
        self._git("rm", "tracked.txt")
        self.assertTrue(b2_probe.source_identity(self.root)["dirty"])

    def test_mode_change_is_dirty(self):
        self._git("update-index", "--chmod=+x", "tracked.txt")
        self.assertTrue(b2_probe.source_identity(self.root)["dirty"])

    def test_symlinked_file_is_dirty(self):
        os.symlink("target", self.root / "link")
        self._git("add", "link")
        self.assertTrue(b2_probe.source_identity(self.root)["dirty"])

    def test_symlinked_repository_path_is_readable(self):
        link_root = Path(tempfile.mkdtemp(prefix="b2-gitlink-"))
        self.addCleanup(shutil.rmtree, link_root, ignore_errors=True)
        link = link_root / "repo"
        os.symlink(self.root, link)
        identity = b2_probe.source_identity(link)
        self.assertEqual(identity["commit"], self._git("rev-parse", "HEAD"))
        self.assertFalse(identity["dirty"])

    def test_untracked_file_under_probe_paths_is_dirty(self):
        (self.root / "infra" / "scripts" / "probes" / "scratch.py").write_text("x", encoding="utf-8")
        self.assertTrue(b2_probe.source_identity(self.root)["dirty"])

    def test_untracked_file_outside_probe_paths_is_ignored(self):
        (self.root / "notes.txt").write_text("x", encoding="utf-8")
        self.assertFalse(b2_probe.source_identity(self.root)["dirty"])

    def test_unavailable_git_binary_is_unknown_not_clean(self):
        identity = b2_probe.source_identity(self.root, git_binary=str(self.root / "no-such-git"))
        self.assertIsNone(identity["commit"])
        self.assertIsNone(identity["dirty"])
        self.assertTrue(identity["dirty_basis"].startswith("unknown"))

    def test_digest_covers_the_path_set_not_the_contents(self):
        (self.root / "tracked.txt").write_text("two", encoding="utf-8")
        first = b2_probe.source_identity(self.root)["dirty_path_digest"]
        (self.root / "tracked.txt").write_text("completely different bytes", encoding="utf-8")
        second = b2_probe.source_identity(self.root)["dirty_path_digest"]
        # The same changed path with different bytes shares the digest: the value
        # is a path-set digest and is labelled as one, never a content digest.
        self.assertEqual(first, second)

    def test_only_read_only_git_commands_are_used(self):
        seen: list[list[str]] = []

        def recording_runner(argv, **kwargs):
            seen.append(list(argv))
            return subprocess.run(argv, **kwargs)

        b2_probe.source_identity(self.root, runner=recording_runner)
        verbs = {tuple(argv[3:4]) for argv in seen}
        self.assertTrue(verbs)
        allowed = {("rev-parse",), ("diff",), ("ls-files",)}
        self.assertTrue(verbs <= allowed, verbs)


if __name__ == "__main__":
    unittest.main()
