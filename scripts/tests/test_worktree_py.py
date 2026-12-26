"""Tests for scripts/worktree.py: a worktree gets the hooks, and cleaning up never loses work. Stdlib unittest.

Run: python -m unittest scripts/tests/test_worktree_py.py -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.realpath(tempfile.gettempdir()))
SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import guard  # noqa: E402

HOOK = 'bash "$CLAUDE_PROJECT_DIR/.agentkit/scripts/guard-git.sh"'
SETTINGS = json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": HOOK}]}]}})
KIT_FILES = ("akcore.py", "guard.py", "worktree.py", "guard-git.sh", "lib.sh", "py.sh")


def git(cwd, *args, ok=True):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if ok and p.returncode:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout.strip()


class WorktreeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ak wt-")))  # a space in the path, as in many user folders
        self.addCleanup(self.remove)
        self.repo = self.tmp / "app"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        for k, v in (("user.name", "tester"), ("user.email", "t@example.com"), ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
            git(self.repo, "config", k, v)
        self.put("a.txt", "one\n")
        self.put(".gitignore", "__pycache__/\n/notes/tasks/\n/data/\n.env\n")
        for name in KIT_FILES:
            self.put(f".agentkit/scripts/{name}", (SCRIPTS / name).read_text(encoding="utf-8"))
        self.commit("chore: start")
        self.put(".claude/settings.local.json", SETTINGS)
        (self.repo / ".git" / "info").mkdir(exist_ok=True)
        with open(self.repo / ".git" / "info" / "exclude", "a", encoding="utf-8") as f:
            f.write(".claude/settings.local.json\n")
        self.tree = self.tmp / "app-search"

    def remove(self):
        def onerr(fn, path, _exc):
            os.chmod(path, 0o700)
            fn(path)

        shutil.rmtree(self.tmp, onerror=onerr)

    def put(self, name, text, root=None):
        p = (root or self.repo) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))

    def commit(self, subject, root=None):
        git(root or self.repo, "add", "-A")
        git(root or self.repo, "commit", "-q", "-m", subject)

    def wt(self, *args, want=0, cwd=None, script=None):
        p = subprocess.run([sys.executable, str(script or SCRIPTS / "worktree.py"), *args], cwd=cwd or self.repo, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, want, p.stdout)
        self.assertNotIn("Traceback", p.stdout)
        return p.stdout

    def branches(self):
        return git(self.repo, "branch", "--format=%(refname:short)").split()

    def work(self, merge=True):
        """A worktree with one commit, merged into main."""
        self.wt("new", "feat/search")
        self.put("b.txt", "two\n", self.tree)
        self.commit("feat: add b", self.tree)
        if merge:
            git(self.repo, "merge", "-q", "--no-ff", "feat/search", "-m", "Merge branch 'feat/search'")


class NewTests(WorktreeCase):
    def test_new_makes_the_branch_and_brings_the_hooks(self):
        out = self.wt("new", "feat/search")
        self.assertEqual(git(self.tree, "branch", "--show-current"), "feat/search")
        self.assertEqual((self.tree / ".claude/settings.local.json").read_text(encoding="utf-8"), SETTINGS)
        self.assertEqual(git(self.tree, "status", "--porcelain"), "")
        self.assertIn(self.tree.as_posix(), out)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main", "the main checkout stays where it is")

    def test_the_guard_works_in_the_new_worktree(self):
        self.wt("new", "feat/search")
        p = subprocess.run([sys.executable, str(self.tree / ".agentkit/scripts/guard.py"), "bash", f'git -C "{self.repo.as_posix()}" merge --no-ff feat/search'],
                           cwd=self.tree, capture_output=True, text=True, encoding="utf-8")
        self.assertIn('"ask"', p.stdout)

    def test_new_starts_from_the_base_branch_not_from_the_current_one(self):
        git(self.repo, "switch", "-q", "-c", "feat/other")
        self.put("other.txt", "x\n")
        self.commit("feat: other")
        self.wt("new", "feat/search")
        self.assertFalse((self.tree / "other.txt").exists())
        self.wt("new", "feat/stacked", "--from", "feat/other")
        self.assertTrue((self.tmp / "app-stacked" / "other.txt").exists())

    def test_a_base_without_the_kit_is_refused_because_the_hooks_would_do_nothing(self):
        git(self.repo, "switch", "-q", "-c", "chore/kit")
        start = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "rm", "-rq", ".agentkit")
        git(self.repo, "commit", "-q", "-m", "chore: no kit")
        git(self.repo, "switch", "-q", "chore/kit")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), start)
        out = self.wt("new", "feat/search", want=1)
        self.assertIn("guard-git.sh", out)
        self.assertIn("--from chore/kit", out)
        self.assertFalse(self.tree.exists())
        self.assertNotIn("feat/search", self.branches())
        self.wt("new", "feat/search", "--from", "chore/kit")

    def upgrade(self):
        """main has the kit; a newer one is on a branch that is not merged yet."""
        git(self.repo, "switch", "-q", "-c", "chore/kit-upgrade")
        self.put(".agentkit/scripts/guard.py", "# newer\n")
        self.commit("chore: upgrade the kit")

    def test_a_base_with_an_older_kit_gets_a_warning(self):
        self.upgrade()
        out = self.wt("new", "feat/search", want=2)
        self.assertIn("older version of the kit", out)
        self.assertIn("chore/kit-upgrade", out)
        self.wt("new", "feat/search", want=2)
        self.wt("new", "feat/on-top", "--from", "chore/kit-upgrade")

    def test_a_base_with_a_newer_kit_gets_none(self):
        self.upgrade()
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "chore/kit-upgrade", "-m", "Merge branch 'chore/kit-upgrade'")
        git(self.repo, "switch", "-q", "-c", "feat/old-task", "main~1")
        self.wt("new", "feat/search")

    def test_an_upgrade_that_is_not_committed_gets_a_warning(self):
        self.put(".agentkit/scripts/guard.py", (SCRIPTS / "guard.py").read_text(encoding="utf-8") + "# newer\n")
        self.assertIn("not committed", self.wt("new", "feat/search", want=2))

    def test_team_settings_that_are_not_committed_are_refused(self):
        (self.repo / ".claude/settings.local.json").unlink()
        self.put(".claude/settings.json", SETTINGS)
        self.assertIn("settings.json", self.wt("new", "feat/search", want=1))
        self.commit("chore: team hooks")
        self.wt("new", "feat/search")

    def test_without_hooks_it_says_so(self):
        (self.repo / ".claude/settings.local.json").unlink()
        self.assertIn("no guard hooks", self.wt("new", "feat/search"))

    def test_letters_of_other_languages_stay_in_the_folder_name(self):
        self.wt("new", "feat/tìm-kiếm")
        self.assertTrue((self.tmp / "app-tìm-kiếm" / "a.txt").exists())
        self.wt("done", "feat/tìm-kiếm")
        self.assertFalse((self.tmp / "app-tìm-kiếm").exists())

    def test_a_second_run_changes_nothing_and_shows_the_way(self):
        self.wt("new", "feat/search")
        self.put("wip.txt", "x\n", self.tree)
        self.assertIn(self.tree.as_posix(), self.wt("new", "feat/search"))
        self.assertTrue((self.tree / "wip.txt").exists())

    def test_a_second_run_brings_hooks_that_are_missing(self):
        git(self.repo, "worktree", "add", "-q", str(self.tree), "-b", "feat/search")
        self.wt("new", "feat/search")
        self.assertTrue((self.tree / ".claude/settings.local.json").exists())

    def test_settings_changed_in_the_worktree_are_kept(self):
        self.wt("new", "feat/search")
        self.put(".claude/settings.local.json", "{}", self.tree)
        self.assertIn("WARN", self.wt("new", "feat/search", want=2))
        self.assertEqual((self.tree / ".claude/settings.local.json").read_text(encoding="utf-8"), "{}")

    def test_an_existing_branch_is_taken_and_one_of_the_remote_too(self):
        git(self.repo, "branch", "feat/search")
        self.wt("new", "feat/search")
        remote = self.tmp / "remote.git"
        git(self.tmp, "clone", "-q", "--bare", str(self.repo), str(remote))
        git(self.repo, "remote", "add", "origin", str(remote))
        git(remote, "branch", "feat/theirs", "main")
        git(self.repo, "fetch", "-q", "origin")
        self.wt("new", "feat/theirs")
        self.assertEqual(git(self.tmp / "app-theirs", "rev-parse", "--abbrev-ref", "@{u}"), "origin/feat/theirs")

    def test_a_base_on_the_remote_does_not_become_the_upstream(self):
        remote = self.tmp / "remote.git"
        git(self.tmp, "clone", "-q", "--bare", str(self.repo), str(remote))
        git(self.repo, "remote", "add", "origin", str(remote))
        git(self.repo, "fetch", "-q", "origin")
        self.wt("new", "feat/search", "--from", "origin/main")
        self.assertEqual(git(self.tree, "rev-parse", "--abbrev-ref", "@{u}", ok=False), "", "a plain git push would go to main")

    def test_wrong_names_and_places_are_refused_with_a_way_out(self):
        for args, word in ((("main",), "protected"), (("a b",), "branch name"), (("feat/x", "--from", "nope"), "nope"),
                           (("feat/x", "--path", "inside"), "--path")):
            with self.subTest(args=args):
                self.assertIn(word, self.wt("new", *args, want=1))
        self.tree.mkdir()
        (self.tree / "mine.txt").write_text("x")
        self.assertIn("--path", self.wt("new", "feat/search", want=1))
        self.assertTrue((self.tree / "mine.txt").exists())
        self.assertNotIn("feat/search", self.branches())
        self.wt("new", "feat/search", "--path", str(self.tmp / "else where"))

    def test_the_current_branch_of_the_main_checkout_is_refused(self):
        git(self.repo, "switch", "-q", "-c", "feat/search")
        self.assertIn("main checkout", self.wt("new", "feat/search", want=1))

    def test_from_inside_a_worktree_the_hooks_come_from_the_main_checkout(self):
        self.wt("new", "feat/search")
        self.wt("new", "fix/bug", cwd=self.tree)
        self.assertTrue((self.tmp / "app-bug" / ".claude/settings.local.json").exists())

    def test_what_stays_behind_is_named(self):
        self.put("data/big.bin", "x")
        self.put("wip.txt", "x")
        out = self.wt("new", "feat/search")
        self.assertIn("data/", out)
        self.assertIn("wip.txt", out)
        self.assertNotIn("settings.local.json (", out)

    def test_git_hooks_that_stay_behind_are_reported(self):
        self.put(".husky/_/pre-commit", "#!/bin/sh\n")
        self.put(".husky/_/.gitignore", "*\n")
        git(self.repo, "config", "core.hooksPath", ".husky/_")
        self.assertIn("pre-commit", self.wt("new", "feat/search", want=2))

    def test_a_bare_repository_with_worktrees_only(self):
        bare = self.tmp / "hub.git"
        git(self.tmp, "clone", "-q", "--bare", str(self.repo), str(bare))
        git(bare, "worktree", "add", "-q", str(self.tmp / "hub"), "main")
        self.put(".claude/settings.local.json", SETTINGS, self.tmp / "hub")
        self.wt("new", "feat/search", cwd=self.tmp / "hub")
        self.assertTrue((self.tmp / "hub-search/.claude/settings.local.json").exists())
        self.wt("done", "feat/search", cwd=self.tmp / "hub")
        self.assertFalse((self.tmp / "hub-search").exists())

    def test_settings_do_not_become_an_untracked_file(self):
        (self.repo / ".git/info/exclude").write_text("")
        self.wt("new", "feat/search")
        self.assertEqual(git(self.tree, "status", "--porcelain"), "")


class DoneTests(WorktreeCase):
    def test_done_removes_worktree_and_branch_after_the_merge(self):
        self.work()
        self.wt("done", "feat/search")
        self.assertFalse(self.tree.exists())
        self.assertEqual(self.branches(), ["main"])
        self.assertTrue((self.repo / "b.txt").exists())

    def test_done_works_while_the_main_checkout_is_on_another_branch(self):
        self.work()
        git(self.repo, "switch", "-q", "-c", "feat/next", "main~1")
        self.wt("done", "feat/search")
        self.assertNotIn("feat/search", self.branches())

    def test_a_branch_that_is_not_merged_stays(self):
        self.work(merge=False)
        self.assertIn("not merged", self.wt("done", "feat/search", want=1))
        self.assertTrue(self.tree.exists())

    def test_a_commit_after_the_merge_counts(self):
        self.work()
        self.put("c.txt", "three\n", self.tree)
        self.commit("feat: more", self.tree)
        self.assertIn("not merged", self.wt("done", "feat/search", want=1))
        self.assertTrue((self.tree / "c.txt").exists())

    def test_a_merge_on_the_remote_counts(self):
        self.work(merge=False)
        git(self.repo, "update-ref", "refs/remotes/origin/main", "feat/search")
        self.wt("done", "feat/search")
        self.assertFalse(self.tree.exists())

    def test_a_merge_into_another_protected_branch_counts(self):
        """origin/HEAD can name a task branch: the remote was cloned from a folder that was on it."""
        git(self.repo, "update-ref", "refs/remotes/origin/chore/x", "main")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/chore/x")
        self.work()
        self.assertIn("merged into main", self.wt("done", "feat/search"))

    def test_uncommitted_work_stays(self):
        self.work()
        git(self.repo, "config", "status.showUntrackedFiles", "no")
        self.put("wip.txt", "x\n", self.tree)
        self.assertIn("wip.txt", self.wt("done", "feat/search", want=1))
        self.assertTrue((self.tree / "wip.txt").exists())

    def test_ignored_files_that_nobody_can_make_again_stay(self):
        self.work()
        self.put("data/model.bin", "weights", self.tree)
        self.put("__pycache__/x.pyc", "x", self.tree)
        out = self.wt("done", "feat/search", want=2)
        self.assertIn("data/", out)
        self.assertNotIn("__pycache__", out)
        self.assertTrue((self.tree / "data/model.bin").exists())
        self.assertIn("feat/search", self.branches())
        shutil.rmtree(self.tree / "data")
        self.wt("done", "feat/search")

    def test_the_task_notes_come_home(self):
        self.work()
        self.put("notes/tasks/feat--search.md", "note\n", self.tree)
        self.put("notes/tasks/feat--search.plan.md", "plan\n", self.tree)
        self.put("notes/tasks/feat--search.md", "older\n")
        self.wt("done", "feat/search")
        tasks = self.repo / "notes/tasks"
        self.assertEqual((tasks / "feat--search.md").read_text(), "note\n")
        self.assertEqual((tasks / "feat--search.md.old").read_text(), "older\n")
        self.assertEqual((tasks / "feat--search.plan.md").read_text(), "plan\n")

    def test_not_from_inside_the_worktree(self):
        self.work()
        self.assertIn("app", self.wt("done", "feat/search", want=1, cwd=self.tree))
        self.assertTrue(self.tree.exists())

    def test_the_main_checkout_and_protected_branches_are_refused(self):
        self.wt("done", "main", want=1)
        git(self.repo, "switch", "-q", "-c", "feat/here")
        self.assertIn("main checkout", self.wt("done", "feat/here", want=1))
        self.assertIn("feat/here", self.branches())

    def test_an_unknown_branch_lists_the_worktrees(self):
        self.wt("new", "feat/search")
        self.assertIn("feat/search", self.wt("done", "feat/serach", want=1))

    def test_a_merged_branch_whose_worktree_is_gone_already(self):
        self.work()
        git(self.repo, "worktree", "remove", str(self.tree))
        self.wt("done", "feat/search")
        self.assertNotIn("feat/search", self.branches())

    def test_a_folder_deleted_by_hand(self):
        self.work()
        shutil.rmtree(self.tree, onerror=lambda fn, p, _e: (os.chmod(p, 0o700), fn(p)))
        self.assertIn("git worktree prune", self.wt("done", "feat/search", want=1))
        self.assertIn("git worktree prune", self.wt("new", "feat/search", want=1))

    def test_a_locked_worktree_stays(self):
        self.work()
        git(self.repo, "worktree", "lock", str(self.tree))
        self.assertIn("unlock", self.wt("done", "feat/search", want=1))
        self.assertTrue((self.tree / "b.txt").exists())

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to delete a folder that is in use")
    def test_a_folder_in_use_is_left_whole(self):
        self.work()
        p = subprocess.Popen([sys.executable, "-c", "input()"], cwd=self.tree, stdin=subprocess.PIPE)
        try:
            self.assertIn("in use", self.wt("done", "feat/search", want=1))
            self.assertTrue((self.tree / "b.txt").exists())
            self.assertIn("feat/search", self.branches())
        finally:
            p.communicate(b"\n")
        self.wt("done", "feat/search")


class GuardTests(WorktreeCase):
    """`git worktree remove` deletes ignored files without a word: the guard asks when there are some worth keeping."""

    def kind(self, command):
        p = subprocess.run([sys.executable, str(SCRIPTS / "guard.py"), "bash", command], cwd=self.repo, capture_output=True, text=True, encoding="utf-8")
        return "ask" if '"ask"' in p.stdout else "block" if p.returncode == 1 else "allow"

    def test_remove_asks_only_when_something_would_be_lost(self):
        self.work()
        self.put("notes/tasks/feat--search.md", "note\n", self.tree)
        self.put(".agentkit/state/.gitignore", "*\n", self.tree)
        self.put(".agentkit/state/run.json", "{}", self.tree)
        self.assertEqual(self.kind("git worktree remove ../app-search"), "allow")
        self.put("data/model.bin", "weights", self.tree)
        self.assertEqual(self.kind("git worktree remove ../app-search"), "ask")
        shutil.rmtree(self.tree / "data")
        self.put("new.txt", "never added", self.tree)
        self.assertEqual(self.kind("git worktree remove --force ../app-search"), "ask")

    def test_the_kit_s_own_files_are_no_loss(self):
        self.wt("new", "feat/search")
        self.assertEqual(guard.worktree_losses(str(self.tree)), [])


if __name__ == "__main__":
    unittest.main()
