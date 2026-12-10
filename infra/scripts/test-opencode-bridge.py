"""Regression checks for the checkout boundary and handoff guardrails."""

from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "opencode_bridge", Path(__file__).with_name("opencode-bridge.py")
)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


class SessionTests(unittest.TestCase):
    def test_literal_search_and_checkout_scope(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE session_v2 (id, title, parent_id, directory, time_updated);
                CREATE TABLE session_message (session_id, type, seq, data);
            """)
            db.executemany(
                "INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?)",
                [
                    ("ses_A", "Sonar_100%", None, str(bridge.REPO), 1),
                    ("ses_B", "SonarX100Y", None, str(bridge.REPO), 2),
                    ("ses_C", "Sonar_100%", None, "/other", 3),
                    ("ses_D", "Child", "ses_A", str(bridge.REPO), 4),
                ],
            )
            args = SimpleNamespace(title="_100%", parent=None, limit=10)
            self.assertEqual([row["id"] for row in bridge.list_sessions(db, args, bridge.REPO)], ["ses_A"])
            self.assertEqual([row["id"] for row in bridge.list_sessions(db, args, Path("/other"))], ["ses_C"])
            with self.assertRaisesRegex(ValueError, "not found"):
                bridge.project_session(db, "ses_C", bridge.REPO)
            messages = [
                ("assistant", [{"type": "text", "text": "PR #1311 merged as abcdef0"}]),
                ("assistant", [{"type": "tool", "text": "PR #9999"}]),
                ("user", [{"type": "text", "text": "PR #9998"}]),
            ]
            db.executemany(
                "INSERT INTO session_message VALUES ('ses_A', ?, ?, ?)",
                [(role, seq, json.dumps({"content": body})) for seq, (role, body) in enumerate(messages)],
            )
            evidence = bridge.session_evidence(db, SimpleNamespace(session="ses_A", limit=10), bridge.REPO)
            self.assertEqual(evidence["children_in_checkout"], 1)
            self.assertEqual([ref["value"] for ref in evidence["reported_references"]], ["1311", "abcdef0"])


class HandoffTests(unittest.TestCase):
    def test_clean_linked_worktree_required(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo, linked = root / "repo", root / "linked"
            subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
            bridge.git(
                repo, "-c", "user.name=Bridge Test", "-c", "user.email=bridge@example.test",
                "-c", "commit.gpgsign=false", "commit", "-qm", "Seed repository", "--allow-empty",
            )
            bridge.git(repo, "worktree", "add", "-qb", "test-handoff", str(linked))
            with patch.object(bridge, "REPO", repo):
                args = SimpleNamespace(worktree=linked, task="Run the tests")
                result = bridge.prepare_handoff(args)
                self.assertEqual(result["base_commit"], bridge.git(repo, "rev-parse", "HEAD"))
                self.assertIn("Run the tests", result["prompt"])
                with self.assertRaisesRegex(ValueError, "linked worktree"):
                    bridge.prepare_handoff(SimpleNamespace(worktree=repo, task=args.task))
                (linked / "untracked").touch()
                with self.assertRaisesRegex(ValueError, "must be clean"):
                    bridge.prepare_handoff(args)
                (linked / "staged").write_text("staged\n")
                bridge.git(linked, "add", "staged")
                review = bridge.review_handoff(
                    SimpleNamespace(worktree=linked, base=result["base_commit"])
                )
                self.assertEqual(review["changed_tracked_files"], ["A\tstaged"])
                self.assertEqual(review["untracked_files"], ["untracked"])
                with self.assertRaisesRegex(ValueError, "commit hash"):
                    bridge.review_handoff(SimpleNamespace(worktree=linked, base="HEAD"))


if __name__ == "__main__":
    unittest.main()
