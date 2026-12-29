"""Tests for scripts/wave.py: which steps go together, what is committed, and what happens when a wave fails. Stdlib unittest.

Run: python -m unittest scripts/tests/test_wave_py.py -v
The project's test command is a small script (check.py): it fails while a file named FAIL exists and prints that file.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

os.environ["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.realpath(tempfile.gettempdir()))
SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import plan as pl  # noqa: E402

CHECK = "import pathlib, sys\np = pathlib.Path('FAIL')\nprint(p.read_text() if p.exists() else 'ok')\nsys.exit(p.exists())\n"
CONFIG = {"notes": {"base_branch": "main"},
          "verify": {"tests": "python check.py", "lint": False, "format": False, "typecheck": False, "diff_cover": False}}


def step(n, files, needs=None, **more):
    lines = [f"### Step {n}: Make part {n}", f"- Files: {files}", f"- Contract: part {n}", f"- Tests: check.py covers part {n}", "- Out of scope: the rest"]
    if needs is not None:
        lines.append(f"- Needs: {needs}")
    return "\n".join([*lines, *(f"- {k}: {v}" for k, v in more.items())]) + "\n"


def plan(*steps):
    return "# Plan: demo\nDone when: check.py passes\n\n" + "\n".join(steps)


# 1 and 2 are independent, 3 joins them
DIAMOND = plan(step(1, "a.txt (new)", "none", Agent="haiku"), step(2, "b.txt (new)", "none", Commit="fix(b): add part two"),
               step(3, "c.txt (new)", "1, 2"))


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if p.returncode:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout


class ShowTests(unittest.TestCase):
    """`wv show` before `pl apply`: the planner looks at its waves before anybody has accepted the plan."""

    def run_wave(self, *args, plan_text=None):
        with tempfile.TemporaryDirectory(prefix="ak-show-") as tmp:
            git(tmp, "init", "-q", "-b", "feat/demo")
            if plan_text:
                tasks = Path(tmp, "notes", "tasks")
                tasks.mkdir(parents=True)
                (tasks / "feat--demo.plan.md").write_text(plan_text, encoding="utf-8")
            p = subprocess.run([sys.executable, str(SCRIPTS / "wave.py"), *args], cwd=tmp, capture_output=True, text=True, encoding="utf-8")
            return p.returncode, p.stdout, Path(tmp, ".agentkit").exists()

    def test_show_reads_a_plan_that_is_not_applied(self):
        rc, out, wrote = self.run_wave("show", plan_text=DIAMOND)
        self.assertEqual(rc, 0, out)
        self.assertIn("not applied", out)
        self.assertFalse(wrote)

    def test_next_says_that_only_the_apply_is_missing(self):
        rc, out, _ = self.run_wave("next", plan_text=DIAMOND)
        self.assertEqual(rc, 1, out)
        self.assertIn("pl apply", out)
        self.assertNotIn("Write it", out)
        self.assertIn("Write it", self.run_wave("next")[1])


class NeedsTests(unittest.TestCase):
    """plan.needs(): the order is taken from Needs: and from shared files."""

    def needs(self, *steps):
        return pl.needs(pl.parse(plan(*steps))["steps"])

    def test_without_needs_the_plan_is_linear(self):
        self.assertEqual(self.needs(step(1, "a"), step(2, "b"), step(3, "c")), {1: set(), 2: {1}, 3: {1, 2}})

    def test_needs_none_makes_steps_independent(self):
        self.assertEqual(self.needs(step(1, "a", "none"), step(2, "b", "none"), step(3, "c", "2")), {1: set(), 2: set(), 3: {2}})

    def test_a_shared_file_orders_two_steps_whatever_the_plan_says(self):
        self.assertEqual(self.needs(step(1, "a, src/x.py", "none"), step(2, "src/x.py", "none"))[2], {1})
        self.assertEqual(self.needs(step(1, "src/", "none"), step(2, "src/x.py", "none"))[2], {1}, "a directory and a file in it")
        self.assertEqual(self.needs(step(1, "src/x.py", "none"), step(2, "src/*.py", "none"))[2], {1}, "a glob")


class WaveCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ak-wave-"))

    @classmethod
    def tearDownClass(cls):
        def onerr(fn, path, _exc):
            os.chmod(path, 0o700)
            fn(path)

        shutil.rmtree(cls.tmp, onerror=onerr)

    def start(self, text=DIAMOND, cfg=None, branch="feat/demo"):
        self.repo = Path(tempfile.mkdtemp(prefix="repo-", dir=self.tmp))
        git(self.repo, "init", "-q", "-b", "main")
        for k, v in (("user.name", "tester"), ("user.email", "t@example.com"), ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
            git(self.repo, "config", k, v)
        self.put("check.py", CHECK)
        self.put("old.txt", "old\n")
        self.put(".gitignore", "FAIL\n__pycache__/\n.agentkit/\nnotes/tasks/\n")
        self.put(".agentkit.json", json.dumps({**CONFIG, **(cfg or {})}))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "chore: start")
        if branch:
            git(self.repo, "switch", "-q", "-c", branch)
            self.apply(text)

    def apply(self, text):
        f = self.repo / "notes" / "tasks" / "feat--demo.plan.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        rc, out = self.run_s("plan.py", "apply")
        self.assertNotEqual(rc, 1, out)
        return out

    def put(self, path, text="x\n"):
        p = self.repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))

    session = ""  # the id Claude Code gives its commands; never the one of the session that runs these tests

    def run_s(self, name, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "CLAUDE_CODE_SESSION_ID": self.session}
        p = subprocess.run([sys.executable, str(SCRIPTS / name), *args], cwd=self.repo, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", env=env)
        return p.returncode, p.stdout + p.stderr

    def wv(self, *args, rc=0):
        got, out = self.run_s("wave.py", *args)
        self.assertEqual(got, rc, f"wave.py {args}: {out}")
        return out

    def log(self):
        return [x for x in git(self.repo, "log", "--reverse", "--format=%s", "main..HEAD").splitlines() if x]

    def running(self):
        return json.loads((self.repo / ".agentkit/state/run.json").read_text(encoding="utf-8")).get("running")

    def note(self):
        return (self.repo / "notes/tasks/feat--demo.md").read_text(encoding="utf-8")

    def do_steps(self, last):
        """Plan the steps 1..last (step n makes f<n>.txt) and do the last one; the earlier ones are done already."""
        self.apply(plan(*(step(n, f"f{n}.txt (new)") for n in range(1, last + 1))))
        self.wv("next")
        self.put(f"f{last}.txt")
        return self.wv("done")


class FlowTests(WaveCase):
    def test_the_whole_run_parallel_then_linear(self):
        self.start()
        self.assertIn("3 steps in 2 waves", self.wv("show"))
        out = self.wv("next", "--trailer", "Co-Authored-By: A <a@example.com>")
        self.assertIn("2 subagents at the same time", out)
        self.assertIn("ak-implementer · model haiku", out)
        self.assertRegex(out, r"plan\.py step 2`")
        self.assertNotIn("Step 3", out)
        self.assertEqual(self.running(), [1, 2])
        self.assertIn("WAVE 1", self.wv("next"), "asking again prints the same wave")
        self.put("a.txt")
        self.put("b.txt")
        out = self.wv("done")
        self.assertIn("WAVE 2 · 1 subagent ·", out)
        self.assertEqual(self.log(), ["feat: make part 1", "fix(b): add part two"], "one commit per step, Commit: is used as written")
        self.assertEqual(git(self.repo, "show", "--format=", "--name-only", "HEAD").split(), ["b.txt"])
        self.put("c.txt")
        self.assertIn("full vf passed", self.wv("done"))
        self.assertIn("Co-Authored-By: A", git(self.repo, "log", "-1", "--format=%b"), "the trailer lasts for the whole run")
        self.assertEqual(self.running(), [])
        self.assertIn("3 files", self.wv("review"))
        review = (self.repo / ".agentkit/state/review.md").read_text(encoding="utf-8")
        self.assertIn("### Step 3", review)
        self.assertIn("+++ b/c.txt", review)
        out = self.wv("finish")
        self.assertIn("DONE demo", out)
        self.assertFalse((self.repo / ".agentkit/state/run.json").exists())

    def test_linear_plan_runs_one_step_at_a_time(self):
        self.start(plan(step(1, "a.txt (new)"), step(2, "b.txt (new)"), step(3, "c.txt (new)")))
        self.assertIn("3 steps in 3 waves", self.wv("show"))
        self.wv("next")
        self.assertEqual(self.running(), [1])

    def test_max_parallel(self):
        self.start(plan(*(step(i, f"f{i}.txt (new)", "none") for i in range(1, 6))), cfg={"waves": {"max_parallel": 2}})
        self.assertIn("5 steps in 3 waves", self.wv("show"))

    def test_affected_tests_between_waves_and_a_full_run_when_there_are_none(self):
        cfg = {"verify": {**CONFIG["verify"], "tests": f'"{Path(sys.executable).as_posix()}" -m unittest discover -s tests -t .'}}
        self.start(plan(step(1, "m.py (new), tests/__init__.py (new), tests/test_m.py (new)"), step(2, "b.txt (new)"), step(3, "c.txt (new)")), cfg=cfg)
        self.wv("next")
        self.put("m.py", "X = 1\n")
        self.put("tests/__init__.py", "")
        self.put("tests/test_m.py", "import unittest\n\nimport m\n\n\nclass T(unittest.TestCase):\n    def test_m(self):\n        self.assertEqual(m.X, 1)\n")
        self.assertIn("vf PASS (affected tests)", self.wv("done"))
        self.put("b.txt")
        self.assertIn("vf PASS ·", self.wv("done"), "no test covers b.txt: everything ran")

    def test_deleted_file_and_work_the_subagent_committed_itself(self):
        self.start(plan(step(1, "old.txt", "none"), step(2, "b.txt (new)", "none")))
        self.wv("next")
        (self.repo / "old.txt").unlink()
        self.put("b.txt")
        git(self.repo, "add", "b.txt")
        git(self.repo, "commit", "-q", "-m", "feat: by the subagent")
        self.wv("done")
        self.assertEqual(self.log(), ["feat: by the subagent", "feat: make part 1"])
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_a_decision_is_committed_with_the_wave(self):
        self.start(plan(step(1, "a.txt (new)")))
        self.wv("next")
        self.put("a.txt")
        self.put("extra.txt")
        self.assertIn("Out-of-plan file: extra.txt", self.wv("done", rc=1))
        self.run_s("../skills/keeping-notes/scripts/notes.py", "decide", "--topic", "scope", "--text", "extra.txt: needed by a.txt")
        self.wv("done")
        self.assertEqual(sorted(git(self.repo, "show", "--format=", "--name-only", "HEAD").split()), ["a.txt", "extra.txt", "notes/decisions.md"])

    def test_a_new_step_after_the_review_keeps_the_finished_ones(self):
        self.start(plan(step(1, "a.txt (new)")))
        self.wv("next")
        self.put("a.txt")
        self.wv("done")
        self.assertIn("already done: step 1", self.apply(plan(step(1, "a.txt (new)"), step(2, "b.txt (new)"))))
        self.assertIn("step 2 is not done", self.wv("finish", rc=1))
        self.assertIn("Step 2", self.wv("next"))
        self.assertEqual(self.running(), [2])


class FailureTests(WaveCase):
    def test_the_failing_step_is_named_and_three_failures_stop_the_run(self):
        self.start()
        self.wv("next")
        self.put("a.txt")
        self.put("b.txt")
        self.put("FAIL", "AssertionError in b.txt line 3\n")
        out = self.wv("done", rc=1)
        self.assertIn("AssertionError", out)
        self.assertIn("Looks like step 2.", out)
        self.assertIn("SendMessage", out)
        self.assertEqual((self.log(), self.running()), ([], [1, 2]), "nothing is committed, the wave goes on")
        self.assertIn("model opus", self.wv("done", rc=1))
        self.assertIn("tell the user", self.wv("done", rc=1))
        (self.repo / "FAIL").unlink()
        self.wv("done")
        self.assertEqual(len(self.log()), 2)

    def test_files_of_an_unmerged_parent_are_the_plan_s_fault_not_a_subagent_s(self):
        self.start(branch=None)
        git(self.repo, "switch", "-q", "-c", "chore/parent")
        self.put("parent.txt")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "chore: parent")
        git(self.repo, "switch", "-q", "-c", "feat/demo")
        path = self.repo / "notes/tasks/feat--demo.plan.md"
        self.put("notes/tasks/feat--demo.plan.md", DIAMOND)
        rc, out = self.run_s("plan.py", "check")
        self.assertEqual(rc, 2, out)
        self.assertIn("`Base: chore/parent`", out)
        self.run_s("plan.py", "apply")
        self.wv("next")
        self.put("a.txt")
        self.put("b.txt")
        for _ in range(3):  # it never counts as a failed try of the subagents
            out = self.wv("done", rc=1)
            self.assertIn("No subagent did this", out)
            self.assertNotIn("Looks like", out)
        path.write_text(DIAMOND.replace("Done when:", "Base: chore/parent\nDone when:"), encoding="utf-8")
        rc, out = self.run_s("plan.py", "apply")
        self.assertEqual(rc, 0, out)
        self.wv("done")
        self.assertEqual(len(self.log()), 3, "the parent's commit and one per step")

    def test_a_step_that_changed_nothing_is_not_done(self):
        self.start()
        self.wv("next")
        self.put("a.txt")
        self.assertIn("step 2 changed none of its files", self.wv("done", rc=1))
        self.assertEqual(self.log(), [])

    def test_weakened_tests_need_a_reason_that_reaches_the_report(self):
        self.start(branch=None)
        self.put("tests/test_x.py", "def test_x():\n    assert 1 == 1\n    assert 2 == 2\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "test: x")
        git(self.repo, "switch", "-q", "-c", "feat/demo")
        self.apply(plan(step(1, "tests/test_x.py")))
        self.wv("next")
        self.put("tests/test_x.py", "def test_x():\n    assert 1 == 1\n")
        self.assertIn("nothing is committed", self.wv("done", rc=2))
        self.assertEqual(self.log(), [])
        self.wv("done", "--tests-ok", "the plan drops the second case")
        self.assertRegex(self.run_s("wave.py", "finish")[1], r"TELL THE USER: tests changed \(the plan drops the second case\)|vf does not pass now")

    def test_a_rejected_commit_can_be_repeated(self):
        self.start()
        self.wv("next")
        self.put("a.txt")
        self.put("b.txt")
        hook = self.repo / ".git/hooks/pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b"#!/bin/sh\necho 'secret found'\nexit 1\n")
        hook.chmod(0o755)
        self.assertIn("secret found", self.wv("done", rc=1))
        self.assertEqual(self.running(), [1, 2])
        hook.unlink()
        self.wv("done")
        self.assertEqual(len(self.log()), 2)

    def test_what_blocks_a_run(self):
        self.start(branch=None)
        self.assertIn("protected branch", self.wv("next", rc=1))
        git(self.repo, "switch", "-q", "-c", "feat/demo")
        self.assertIn("no applied plan", self.wv("next", rc=1))
        self.apply(DIAMOND)
        self.assertIn("no wave is running", self.wv("done", rc=1))
        self.wv("next")
        self.assertIn("stopped: step 1, 2", self.wv("stop"))
        self.assertEqual(self.running(), [])

    def test_finish_lists_what_was_put_off(self):
        self.start(plan(step(1, "a.txt (new)")))
        self.wv("next")
        self.put("a.txt")
        self.wv("done")
        entry = {"at": 9999999999, "what": "git push origin main", "grant": "push:main"}
        self.put(".agentkit/state/deferred.jsonl", json.dumps(entry) + "\n")
        out = self.wv("finish")
        self.assertIn("PUT OFF", out)
        self.assertIn("git push origin main [push:main]", out)
        note = (self.repo / "notes/tasks/feat--demo.md").read_text(encoding="utf-8")
        self.assertNotIn("wv review", note, "a new session would review the branch again")
        self.assertIn("the user decides about the merge", note)


class WaveAttackTests(WaveCase):
    def test_a_test_weakened_in_a_commit_of_the_subagent(self):
        self.start(plan(step(1, "tests/test_x.py (new)", "none"), step(2, "tests/test_x.py", "1")))
        self.wv("next")
        self.put("tests/test_x.py", "def test_x():\n    assert 1\n")
        self.wv("done")
        self.put("tests/test_x.py", "def test_x():\n    pass\n")
        git(self.repo, "commit", "-q", "-m", "test: tidy up", "--", "tests/test_x.py")
        self.assertIn("assertion REMOVED", self.wv("done", rc=2))
        self.wv("done", "--tests-ok", "the contract says so")
        self.assertIn("the contract says so", self.wv("finish"))

    def test_a_plan_that_changes_under_the_wave(self):
        two = plan(step(1, "a.txt (new)", "none"), step(2, "b.txt (new)", "none"))
        self.start(two)
        self.assertIn("2 subagents", self.wv("next"))
        self.apply(plan(step(1, "a.txt (new)", "none"), step(2, "c.txt (new)", "1")))
        out = self.wv("next")
        self.assertIn("Step 1", out)
        self.assertNotIn("Step 2 of the plan", out)

    def test_a_setting_of_the_wrong_type(self):
        self.start(cfg={"waves": {"max_parallel": "many"}})
        self.assertIn("2 waves", self.wv("show"))

    def test_a_second_review_shows_the_fixes_only(self):
        self.start(plan(step(1, "a.txt (new)", "none")))
        self.wv("next")
        self.put("a.txt")
        self.wv("done")
        self.assertIn("add them to the plan file", self.wv("review"))
        self.assertIn("Nothing changed since the last review", self.wv("review"))
        self.apply(plan(step(1, "a.txt (new)", "none"), step(2, "fix.txt (new)", "1")))
        self.wv("next")
        self.put("fix.txt")
        self.wv("done")
        out = self.wv("review")
        self.assertIn("1 files", out)
        self.assertIn("the last one", out)
        text = (self.repo / ".agentkit/state/review.md").read_text(encoding="utf-8")
        self.assertIn("+++ b/fix.txt", text)
        self.assertNotIn("+++ b/a.txt", text)
        self.assertIn("2 files", self.wv("review", "--all"))

    def test_the_review_file_has_an_end(self):
        self.start(plan(step(1, "big/", "none")).replace("big/", "big/ (new)"))
        self.wv("next")
        for i in range(14):
            self.put(f"big/{i:02}.txt", f"line {i}\n" * 5000)
        self.wv("done")
        self.wv("review")
        text = (self.repo / ".agentkit/state/review.md").read_text(encoding="utf-8")
        self.assertLess(len(text), 470_000)
        self.assertIn("big/13.txt: not shown, the diff is too long; run: git diff", text)


class ReviewRoundTests(WaveCase):
    """Two reviews, then one confirming pass over the last fixes; after it the run always ends."""

    def start_reviewed(self, rounds):
        """A run in which `rounds` reviews were done, each on one new step."""
        self.start(plan(step(1, "f1.txt (new)")))
        for n in range(1, rounds + 1):
            self.do_steps(n)
            self.wv("review")

    def review_file(self):
        return (self.repo / ".agentkit/state/review.md").read_text(encoding="utf-8")

    def test_the_fixes_after_the_last_review_get_one_confirming_review(self):
        self.start_reviewed(2)
        self.do_steps(3)
        out = self.wv("review")
        self.assertIn("1 files", out)
        self.assertIn("confirming", out)
        self.assertIn("final report", out)
        self.assertNotIn("add them to the plan file", out)
        self.assertIn("+++ b/f3.txt", self.review_file())
        self.assertNotIn("+++ b/f2.txt", self.review_file())
        for args in ((), ("--all",)):
            out = self.wv("review", *args, rc=1)
            self.assertIn("wv finish", out)
            self.assertNotIn("Spawn", out)
        self.assertNotIn("no review has seen", self.wv("finish"))

    def test_no_confirming_review_when_nothing_changed(self):
        self.start_reviewed(2)
        out = self.wv("review")
        self.assertIn("Nothing changed since the last review", out)
        self.assertNotIn("Spawn", out)
        self.assertNotIn("no review has seen", self.wv("finish"))

    def test_the_confirming_review_waits_for_the_last_fix(self):
        self.start_reviewed(2)
        self.do_steps(3)
        self.apply(plan(*(step(n, f"f{n}.txt (new)") for n in range(1, 5))))
        self.assertIn("step 4 is not done", self.wv("review", rc=1))
        self.do_steps(4)
        self.assertIn("2 files", self.wv("review"))

    def test_commits_after_the_confirming_review_are_named_not_reviewed(self):
        self.start_reviewed(2)
        self.do_steps(3)
        self.wv("review")
        self.assertIn("Next: wv finish", self.do_steps(4))
        self.assertIn("wv finish", self.wv("review", rc=1))
        self.assertRegex(self.wv("finish"), r"TELL THE USER: 1 commit\(s\) no review has seen: \w+ feat: make part 4\n")

    def test_finish_says_that_there_was_no_review(self):
        self.start(plan(step(1, "f1.txt (new)")))
        self.do_steps(1)
        self.assertRegex(self.wv("finish"), r"TELL THE USER: no review .*1 commit\(s\) no review has seen")

    def test_a_rewritten_history_counts_as_not_reviewed(self):
        self.start_reviewed(2)
        git(self.repo, "commit", "-q", "--amend", "-m", "feat: another text")
        self.assertRegex(self.wv("finish"), r"TELL THE USER: .*rewritten.*2 commit\(s\) no review has seen")

    def test_commits_of_the_base_branch_are_not_the_run_s(self):
        self.start_reviewed(1)
        git(self.repo, "switch", "-q", "main")
        self.put("other.txt")
        git(self.repo, "add", "other.txt")
        git(self.repo, "commit", "-q", "-m", "feat: of somebody else")
        git(self.repo, "switch", "-q", "feat/demo")
        git(self.repo, "merge", "-q", "--no-ff", "main", "-m", "chore: merge main")
        out = self.wv("finish")
        self.assertRegex(out, r"1 commit\(s\) no review has seen: \w+ chore: merge main\n")

    def test_the_next_step_that_is_printed_is_the_one_that_works(self):
        self.start(plan(step(1, "f1.txt (new)")))
        self.assertIn("Next: wv review", self.do_steps(1))
        self.assertIn("Next: wv review", self.wv("next"))
        self.wv("review")
        self.assertIn("Next: wv finish", self.wv("next"), "the review has seen everything")
        self.assertIn("Next: wv review", self.do_steps(2))
        self.wv("review")
        self.assertIn("Next: wv review (the confirming one", self.do_steps(3))
        self.assertIn("wv review (the confirming one", self.note())
        self.wv("review")
        self.assertIn("Next: wv finish", self.wv("next"))
        self.assertIn("Next: wv finish", self.do_steps(4))
        self.assertIn("wv finish", self.note())
        self.assertNotIn("wv review", self.note())

    def test_every_weakened_test_is_in_the_report(self):
        self.start(branch=None)
        self.put("tests/test_x.py", "".join(f"def test_{i:02}():\n    assert {i}\n\n\n" for i in range(1, 31)))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "test: x")
        git(self.repo, "switch", "-q", "-c", "feat/demo")
        self.apply(plan(step(1, "tests/test_x.py")))
        self.wv("next")
        self.put("tests/test_x.py", "def test_new():\n    assert 1\n")
        out = self.wv("done", rc=2)
        self.wv("done", "--tests-ok", "the contract replaces them")
        report = self.wv("finish")
        for i in range(1, 31):
            self.assertIn(f"test_{i:02}", out)
            self.assertIn(f"test_{i:02}", report)


class FinishGrantTests(WaveCase):
    """What `wv finish` says about merge and push: only an approval of this very session that has not expired counts."""

    ASK = "Merge or push only when the user asks for it."

    def finish(self, *entries, session="s1"):
        self.session = session
        self.start(plan(step(1, "f1.txt (new)")))
        self.do_steps(1)
        if entries:
            self.put(".agentkit/state/approvals.json", json.dumps(list(entries)))
        return self.wv("finish")

    @staticmethod
    def entry(grant, session="s1", hours=0.0):
        return {"grant": grant, "session": session, "at": int(time.time() - hours * 3600)}

    def test_a_valid_approval_is_named(self):
        out = self.finish(self.entry("merge:main"), self.entry("push:main", "s2"), self.entry("write:../out/**"))
        self.assertNotIn(self.ASK, out)
        self.assertRegex(out, r"merge:main.*may be done now")
        self.assertNotIn("push:main", out)
        self.assertNotIn("write:", out)

    def test_expired_foreign_or_nameless_approvals_do_not_count(self):
        no_session = {k: v for k, v in self.entry("merge:main").items() if k != "session"}
        for what, e in (("expired", self.entry("merge:main", hours=25)), ("another session", self.entry("merge:main", "s2")),
                        ("no session", no_session), ("empty session", self.entry("merge:main", "")),
                        ("another kind", self.entry("write:../out/**")), ("no time", {**self.entry("merge:main"), "at": "soon"})):
            with self.subTest(what):
                out = self.finish(e)
                self.assertIn(self.ASK, out)
                self.assertNotIn("may be done now", out)
        self.assertIn(self.ASK, self.finish())

    def test_without_a_session_id_nothing_is_guessed(self):
        out = self.finish(self.entry("merge:main"), self.entry("push:main", ""), session="")
        self.assertIn(self.ASK, out)
        self.assertNotIn("may be done now", out)
        self.assertIn("session id", out)
        self.assertNotIn("session id", self.finish(session=""), "nothing was approved, so there is nothing to explain")


if __name__ == "__main__":
    unittest.main()
