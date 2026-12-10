#!/usr/bin/env python3
"""Read project-scoped OpenCode v2 history and prepare explicit worktree handoffs."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import textwrap

REPO = Path(__file__).resolve().parents[2]
DEFAULT_DB = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "opencode/opencode.db"
SESSION_ID = re.compile(r"ses_[A-Za-z0-9]+")
REFERENCES = re.compile(r"(?i)\bPR\s*#\s*(\d+)\b|\b(?:merged as|commit)\s+`?([0-9a-f]{7,40})\b")


def bounded_limit(value):
    limit = int(value)
    if not 1 <= limit <= 100:
        raise argparse.ArgumentTypeError("limit must be between 1 and 100")
    return limit


def project_session(db, session_id, directory):
    row = db.execute(
        "SELECT id, title, parent_id, time_updated FROM session_v2 WHERE id = ? AND directory = ?",
        (session_id, str(directory)),
    ).fetchone()
    if row is None:
        raise ValueError("session not found in this checkout")
    return dict(row)


def list_sessions(db, args, directory):
    if args.parent:
        project_session(db, args.parent, directory)
    rows = db.execute(
        """
        SELECT id, title, parent_id, time_updated FROM session_v2
        WHERE directory = ? AND parent_id IS ? AND instr(lower(title), lower(?)) > 0
        ORDER BY time_updated DESC, id LIMIT ?
        """,
        (str(directory), args.parent, args.title, args.limit),
    )
    return [dict(row) for row in rows]


def session_evidence(db, args, directory):
    session = project_session(db, args.session, directory)
    child_count = db.execute(
        "SELECT count(*) FROM session_v2 WHERE directory = ? AND parent_id = ?",
        (str(directory), args.session),
    ).fetchone()[0]
    rows = db.execute(
        """
        SELECT seq, data FROM session_message
        WHERE session_id = ? AND type = 'assistant'
        ORDER BY seq DESC LIMIT ?
        """,
        (args.session, args.limit),
    )
    references = []
    seen = set()
    for row in rows:
        for part in json.loads(row["data"]).get("content", []):
            if part.get("type") != "text":
                continue
            for match in REFERENCES.finditer(part.get("text", "")):
                kind, value = ("pr", match[1]) if match[1] else ("commit", match[2].lower())
                if (kind, value) in seen:
                    continue
                seen.add((kind, value))
                references.append({"kind": kind, "value": value, "sequence": row["seq"]})
    return {"session": session, "children_in_checkout": child_count, "reported_references": references}


def git(directory, *args):
    return subprocess.check_output(["git", "-C", str(directory), *args], text=True).strip()


def linked_worktree(path):
    worktree = path.resolve()
    common = Path(git(REPO, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    target_common = Path(git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    root = Path(git(worktree, "rev-parse", "--show-toplevel")).resolve()
    entries = git(REPO, "worktree", "list", "--porcelain", "-z").split("\0")
    primary = Path(entries[0].removeprefix("worktree ")).resolve()
    if target_common != common or root != worktree or worktree in (REPO, primary):
        raise ValueError("select a linked worktree for this repo")
    return worktree


def prepare_handoff(args):
    worktree = linked_worktree(args.worktree)
    branch = git(worktree, "branch", "--show-current")
    if not branch or branch in ("main", "master") or git(worktree, "status", "--porcelain"):
        raise ValueError("worktree must be clean and on a separate branch")
    task = args.task.strip()
    if not task or len(task) > 8000:
        raise ValueError("provide a task between 1 and 8,000 characters")
    prompt = textwrap.dedent("""\
        Complete the one task below in the specified worktree. Follow AGENTS.md.
        Check that the worktree and starting commit match this handoff before editing.
        Run the task's acceptance checks and report changed files, test results, and blockers.
        Leave changes for independent review. Do not push, publish, or merge.
        """)
    base_commit = git(worktree, "rev-parse", "HEAD")
    return {
        "worktree": str(worktree),
        "branch": branch,
        "base_commit": base_commit,
        "prompt": prompt + f"\nWorktree: {worktree}\nStarting commit: {base_commit}\n\nTask:\n{task}",
    }


def review_handoff(args):
    worktree = linked_worktree(args.worktree)
    if not re.fullmatch(r"[0-9a-fA-F]{7,64}", args.base):
        raise ValueError("base must be the commit hash from the handoff")
    base = git(worktree, "rev-parse", "--verify", f"{args.base}^{{commit}}")
    head = git(worktree, "rev-parse", "HEAD")
    if subprocess.run(
        ["git", "-C", str(worktree), "merge-base", "--is-ancestor", base, head], check=False
    ).returncode != 0:
        raise ValueError("handoff base is not an ancestor of this worktree's HEAD")
    return {
        "worktree": str(worktree),
        "base_commit": base,
        "head": head,
        "changed_tracked_files": git(worktree, "diff", "--name-status", "--find-renames", base, "--").splitlines(),
        "untracked_files": git(worktree, "ls-files", "--others", "--exclude-standard").splitlines(),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=DEFAULT_DB)
    parser.add_argument("--session-worktree", type=Path, help="read sessions from a linked worktree")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="list root sessions or a parent's direct children")
    listing.add_argument("--title", default="")
    listing.add_argument("--parent")
    listing.add_argument("--limit", type=bounded_limit, default=20)
    evidence = commands.add_parser("evidence", help="extract reported PR and commit references")
    evidence.add_argument("session")
    evidence.add_argument("--limit", type=bounded_limit, default=100)
    handoff = commands.add_parser("handoff", help="prepare one task for an existing linked worktree")
    handoff.add_argument("--worktree", type=Path, required=True)
    handoff.add_argument("--task", required=True)
    handoff.add_argument("--open", action="store_true", help="open a fresh interactive OpenCode session")
    review = commands.add_parser("review", help="inspect what changed since a handoff")
    review.add_argument("--worktree", type=Path, required=True)
    review.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "handoff":
            result = prepare_handoff(args)
            if args.open:
                if not sys.stdin.isatty() or not sys.stdout.isatty():
                    raise ValueError("--open requires an interactive terminal")
                subprocess.run(
                    ["opencode", "--prompt", result["prompt"]],
                    cwd=result["worktree"],
                    check=True,
                )
                return
        elif args.command == "review":
            result = review_handoff(args)
        else:
            session = getattr(args, "session", None) or getattr(args, "parent", None)
            if session is not None and not SESSION_ID.fullmatch(session):
                raise ValueError("invalid OpenCode session ID")
            directory = linked_worktree(args.session_worktree) if args.session_worktree else REPO
            with closing(sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                read = list_sessions if args.command == "list" else session_evidence
                result = read(db, args, directory)
    except sqlite3.Error:
        parser.exit(1, "Cannot read OpenCode v2 history. Check the database path and schema version.\n")
    except (ValueError, subprocess.CalledProcessError, OSError, TypeError, AttributeError) as exc:
        parser.exit(1, f"OpenCode bridge: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
