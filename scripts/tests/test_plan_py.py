"""Tests for scripts/plan.py: the parser, `check`, `apply` and the ExitPlanMode hook. Stdlib unittest.

Run: python -m unittest scripts/tests/test_plan_py.py -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# the scratch directory may lie inside a repository (a stray ~/.git): git must not look above it
os.environ["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.realpath(tempfile.gettempdir()))
SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import plan as pl  # noqa: E402

PLAN = SCRIPTS / "plan.py"
GOOD = """# Plan: demo
Constraints: stdlib only
Done when: tests pass
Out of scope: the web UI

## Context
Prose around the contract is ignored, even with a TODO in it.

### Step 1: Parse input
- Files: src/a.py, `tests/test_a.py` (new)
- Contract: parse(s) -> int
  invariant: result is positive
- Tests: test_parse_ok, test_parse_zero
- Out of scope: src/b.py
- Verify: pytest tests/test_a.py

### Step 2: Write output
- Files: src/b.py (mới), src/a.py
- Contract: write(n) -> None
- Tests: test_write
- Out of scope: src/a.py signatures

## Notes
Files: ignored.py
"""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


class ParserTests(unittest.TestCase):
    def test_fields_continuation_lines_and_other_headings(self):
        p = pl.parse(GOOD)
        self.assertEqual((p["goal"], p["head"]["Done when"]), ("demo", "tests pass"))
        self.assertEqual([s["title"] for s in p["steps"]], ["Parse input", "Write output"])
        self.assertEqual(p["steps"][0]["Contract"], "parse(s) -> int\ninvariant: result is positive")
        self.assertEqual(p["steps"][1]["Files"], "src/b.py (mới), src/a.py", "a later heading ends the step")

    def test_crlf_and_a_repeated_field(self):
        p = pl.parse("# Plan: x\r\n### Step 1: t\r\n- Contract: one\r\n- Contract: two\r\n  more\r\n")
        self.assertEqual(p["steps"][0]["Contract"], "two\nmore")

    def test_a_code_block_belongs_to_its_field(self):
        code = "```python\n# returns ids\ndef f():\n    return 1\n\n### not a heading\n- Tests: not_a_field\n```"
        for sep in ("\n", " "):  # the block starts on its own line, or on the line of the field
            p = pl.parse(f"# Plan: x\nOut of scope: the UI\n### Step 1: t\n- Contract:{sep}{code}\n- Tests: test_a\n- Out of scope: src/b.py\n")
            s = p["steps"][0]
            self.assertEqual((s["Tests"], s["Out of scope"], p["head"]["Out of scope"]), ("test_a", "src/b.py", "the UI"))
            self.assertEqual(s["Contract"], code, "indentation and blank lines are kept")

    def test_a_code_block_that_is_not_closed_does_not_swallow_the_next_step(self):
        p = pl.parse("### Step 1: a\n- Contract: x\n```python\nf()\n- Tests: t1\n### Step 2: b\n- Contract:\n```\ng()\n```\n- Tests: t2\n")
        self.assertEqual([s.get("Tests") for s in p["steps"]], ["t1", "t2"])

    def test_a_plan_wrapped_in_a_code_block_is_still_read(self):
        self.assertEqual([s["title"] for s in pl.parse(f"```markdown\n{GOOD}```\n")["steps"]], ["Parse input", "Write output"])

    def test_placeholders_are_not_generics(self):
        for bad in ("<step title>", "test_<case name>", "f(<some args>)", "TODO", "???"):
            self.assertTrue(pl.PLACEHOLDER.search(bad), bad)
        for ok in ("Map<string, number>", "f(): Promise<Map<string, number>>", "Array<string | null>", "List<int>"):
            self.assertFalse(pl.PLACEHOLDER.search(ok), ok)

    def test_split_files(self):
        self.assertEqual(pl.split_files("src/a.py, `b.py` (new)\nc.py (NEW), d.py (mới)"),
                         [("src/a.py", False), ("b.py", True), ("c.py", True), ("d.py", True)])

    def test_active_step_is_the_first_unchecked_item_of_the_plan_section(self):
        note = "# Task\n\n## Plan\n- [{}] 1. a\n- [{}] 2. b\n\n## Log\n- [ ] 9. not a plan item\n"
        for marks, want in ((" ", " "), 1), (("x", " "), 2), (("x", "x"), 2):
            self.assertEqual(pl.active_step(note.format(*marks).replace("\n", "\r\n")), want)
        self.assertEqual(pl.active_step("# Task\n"), 0)

    def test_lite_line_needs_a_reason(self):
        for ok in ("Lite: one-line typo fix", "**Lite:** typo", "- Lite: sửa một dòng", "text\n\n**Lite**: typo\nmore"):
            self.assertTrue(pl.LITE.search(ok), ok)
        for bad in ("Lite:", "Lite: <why>", "Lite:\nnext line", "This is lite", "SQLite: storage", "Use Lite: mode"):
            self.assertFalse(pl.LITE.search(bad), bad)


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="ak-plan-py-"))
        git(self.repo, "init", "-q", "-b", "main")
        for k, v in (("user.name", "tester"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            git(self.repo, "config", k, v)
        self.write("src/a.py", "x = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "chore: init")

    def tearDown(self):
        def onerr(fn, path, _exc):
            os.chmod(path, 0o700)
            fn(path)

        shutil.rmtree(self.repo, onerror=onerr)

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
        return p

    def run_pl(self, *args, stdin=""):
        p = subprocess.run([sys.executable, str(PLAN), *args], cwd=self.repo, input=stdin, capture_output=True, text=True, encoding="utf-8")
        return p.returncode, p.stdout, p.stderr

    def hook(self, event, plan, **extra):
        data = {"hook_event_name": event, "tool_name": "ExitPlanMode", "cwd": str(self.repo), "tool_input": {"plan": plan}, **extra}
        return self.run_pl("hook", stdin=json.dumps(data))


class CheckTests(RepoCase):
    def check(self, text):
        self.write("p.md", text)
        rc, out, _ = self.run_pl("check", "p.md")
        return rc, out

    def test_good_plan(self):
        rc, out = self.check(GOOD)
        self.assertEqual((rc, "OK: 2 step(s)" in out), (0, True), out)

    def test_blocks(self):
        for old, new, want in (
            ("src/a.py, `tests", "src/nope.py, `tests", "step 1: 'src/nope.py' does not exist"),
            ("- Contract: write(n) -> None\n", "", "step 2: missing 'Contract:'"),
            ("- Tests: test_write\n", "- Tests:\n", "step 2: missing 'Tests:'"),
            ("write(n) -> None", "TODO", "step 2 Contract: unresolved placeholder: TODO"),
            ("Parse input", "<step title>", "step 1 title: unresolved placeholder"),
            ("### Step 2:", "### Step 3:", "numbering must be 1..N"),
            ("# Plan: demo\n", "", "missing '# Plan: <goal>' header"),
            ("Out of scope: the web UI", "Decisions: D-beef", "decision D-beef not found in notes/decisions.md"),
        ):
            with self.subTest(want=want):
                rc, out = self.check(GOOD.replace(old, new, 1))
                self.assertEqual(rc, 1, out)
                self.assertIn(want, out)

    def test_a_file_created_by_an_earlier_step_exists_for_the_later_ones(self):
        rc, out = self.check(GOOD.replace("src/b.py (mới), src/a.py", "tests/test_a.py, src/a.py"))
        self.assertEqual(rc, 0, out)
        rc, out = self.check(GOOD.replace("src/a.py, `tests", "src/b.py, `tests"))  # step 2 creates it, step 1 comes before
        self.assertEqual(rc, 1, out)
        self.assertIn("step 1: 'src/b.py' does not exist", out)

    def test_a_file_the_branch_deleted_passes_but_one_deleted_before_it_blocks(self):
        self.write("src/ancient.py", "x = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "feat: ancient")
        git(self.repo, "rm", "-q", "src/ancient.py")
        git(self.repo, "commit", "-q", "-m", "refactor: drop ancient")
        git(self.repo, "switch", "-q", "-c", "feat/x")
        self.write("notes/tasks/feat--x.plan.md", GOOD)
        self.assertEqual(self.run_pl("apply")[0], 0)
        git(self.repo, "rm", "-q", "src/a.py")
        rc, out, _ = self.run_pl("apply")
        self.assertEqual(rc, 0, f"deleted, not committed: {out}")
        git(self.repo, "commit", "-q", "-m", "refactor: drop a")
        rc, out, _ = self.run_pl("apply")
        self.assertEqual(rc, 0, f"deleted in a commit of the branch: {out}")
        rc, out = self.check(GOOD.replace("src/a.py, `tests", "src/ancient.py, `tests"))
        self.assertEqual(rc, 1, out)
        self.assertIn("'src/ancient.py' does not exist", out)

    def test_warns(self):
        for old, new, want in (
            ("Tests: test_write", "Tests: none", "step 2: no tests"),
            ("Done when: tests pass\n", "", "no 'Done when:'"),
            ("Verify: pytest tests/test_a.py", "Verify: check by hand", "manual verification"),
            ("src/b.py (mới)", "src/*.py", "glob 'src/*.py'"),
        ):
            with self.subTest(want=want):
                rc, out = self.check(GOOD.replace(old, new, 1))
                self.assertEqual(rc, 2, out)
                self.assertIn(want, out)

    def test_template_has_the_format_but_does_not_pass(self):
        rc, out, _ = self.run_pl("template", "--goal", "g", "--steps", "2")
        self.assertEqual(rc, 0)
        self.assertEqual(len(pl.parse(out)["steps"]), 2)
        self.assertEqual(self.check(out)[0], 1)


class HookTests(RepoCase):
    def test_pre_passes_a_good_plan_silently(self):
        self.assertEqual(self.hook("PreToolUse", GOOD), (0, "", ""))

    def test_pre_sends_a_broken_plan_back(self):
        rc, out, err = self.hook("PreToolUse", GOOD.replace("src/a.py, `tests", "src/nope.py, `tests"))
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("'src/nope.py' does not exist", err)

    def test_pre_shows_warnings_to_the_user_and_passes(self):
        rc, out, _ = self.hook("PreToolUse", GOOD.replace("Tests: test_write", "Tests: none"))
        self.assertEqual(rc, 0)
        self.assertIn("step 2: no tests", json.loads(out)["systemMessage"])

    def test_pre_free_form_plan_needs_a_lite_line(self):
        rc, _, err = self.hook("PreToolUse", "1. edit a.py\n2. done")
        self.assertEqual(rc, 2)
        self.assertIn("Lite:", err)
        self.assertIn("### Step 1:", err, "the format is shown")
        self.assertEqual(self.hook("PreToolUse", "Fix the typo in a.py.\n\nLite: one word")[0], 0)

    def test_pre_reads_the_plan_file_when_the_text_is_missing(self):
        f = self.write("plan-elsewhere.md", "no steps")
        self.assertEqual(self.hook("PreToolUse", "", tool_input={"planFilePath": str(f)})[0], 2)

    def test_other_tools_bad_json_and_other_folders_are_left_alone(self):
        self.assertEqual(self.hook("PreToolUse", "x", tool_name="Bash")[0], 0)
        self.assertEqual(self.run_pl("hook", stdin="{ nope")[0], 0)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.hook("PreToolUse", "x", cwd=d)[0], 0, "not a git repository")

    def test_accept_then_apply_on_the_task_branch(self):
        rc, out, _ = self.hook("PostToolUse", "ignored", tool_response={"plan": GOOD, "filePath": "x"})
        self.assertEqual(rc, 0)
        self.assertIn("pl apply", json.loads(out)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(git(self.repo, "status", "--porcelain"), "", "the saved plan is not shown to git")
        rc, out, _ = self.run_pl("apply")
        self.assertEqual(rc, 1)
        self.assertIn("'main' is a protected branch", out)
        git(self.repo, "switch", "-q", "-c", "feat/x")
        rc, out, _ = self.run_pl("apply")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.repo / "notes/tasks/feat--x.plan.md").read_text(encoding="utf-8"), GOOD)
        self.assertFalse((self.repo / pl.ACCEPTED).exists(), "taken once")
        self.assertIn("- [ ] 2. Write output", (self.repo / "notes/tasks/feat--x.md").read_text(encoding="utf-8"))
        self.assertEqual(self.run_pl("apply")[0], 0, "a second apply uses the branch's plan")

    def test_apply_keeps_a_branch_plan_newer_than_the_accepted_one(self):
        self.hook("PostToolUse", GOOD)
        git(self.repo, "switch", "-q", "-c", "feat/x")
        mine = self.write("notes/tasks/feat--x.plan.md", GOOD.replace("demo", "mine"))
        old = mine.stat().st_mtime - 100
        os.utime(self.repo / pl.ACCEPTED, (old, old))
        self.assertEqual(self.run_pl("apply")[0], 0)
        self.assertIn("# Plan: mine", mine.read_text(encoding="utf-8"))

    def test_the_hook_json_is_utf8_whatever_the_console_encoding(self):
        plan = GOOD.replace("demo", "Thêm tìm kiếm").replace("Parse input", "Đọc dữ liệu")
        for event in ("PreToolUse", "PostToolUse"):
            data = {"hook_event_name": event, "tool_name": "ExitPlanMode", "cwd": str(self.repo), "tool_input": {"plan": plan}}
            p = subprocess.run([sys.executable, str(PLAN), "hook"], cwd=self.repo, capture_output=True,
                               input=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                               env={**os.environ, "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252:replace"})
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        self.assertEqual((self.repo / pl.ACCEPTED).read_text(encoding="utf-8"), plan)

    def test_a_blocked_accepted_plan_stays_for_the_fix(self):
        self.hook("PostToolUse", GOOD.replace("src/a.py, `tests", "src/nope.py, `tests"))
        git(self.repo, "switch", "-q", "-c", "feat/x")
        rc, out, _ = self.run_pl("apply")
        self.assertEqual(rc, 1)
        self.assertIn(".agentkit/state/accepted-plan.md", out)
        self.assertTrue((self.repo / pl.ACCEPTED).exists())

    def test_an_accepted_lite_plan_drops_an_older_accepted_plan(self):
        self.hook("PostToolUse", GOOD)
        self.assertEqual(self.hook("PostToolUse", "Lite: typo"), (0, "", ""))
        self.assertFalse((self.repo / pl.ACCEPTED).exists())


WAVES = """# Plan: waves
Done when: tests pass
Approvals: push:main, write:~/data/**

### Step 1: One
- Files: a.py (new)
- Contract: a
- Tests: test_a
- Out of scope: b
- Needs: none
- Agent: haiku
- Commit: feat(a): add a

### Step 2: Two
- Files: b.py (new)
- Contract: b
- Tests: test_b
- Out of scope: a
- Needs: 1
"""


class WaveFieldTests(RepoCase):
    """The optional fields a plan for subagents has: Needs, Agent, Commit and the head's Approvals."""

    def check(self, text):
        self.write("p.md", text)
        rc, out, _ = self.run_pl("check", "p.md")
        return rc, out

    def test_good(self):
        self.assertEqual(self.check(WAVES)[0], 0)
        self.assertEqual(self.check(WAVES.replace("Approvals: push:main, write:~/data/**", "Approvals: none"))[0], 0)

    def test_blocks(self):
        for old, new, say in (("Needs: 1", "Needs: 2", "numbers of earlier steps"), ("Needs: 1", "Needs: 3", "numbers of earlier steps"),
                              ("Needs: 1", "Needs: the first", "numbers of earlier steps"), ("Agent: haiku", "Agent: gpt", "must be one of"),
                              ("Commit: feat(a): add a", "Commit: added a", "Conventional Commit")):
            rc, out = self.check(WAVES.replace(old, new))
            self.assertEqual(rc, 1, new)
            self.assertIn(say, out)

    def test_an_approval_nobody_understands_is_a_warning(self):
        rc, out = self.check(WAVES.replace("push:main", "pushing to main"))
        self.assertEqual(rc, 2, out)
        self.assertIn("'pushing to main' is not understood", out)

    def test_step_prints_the_new_fields_only_when_they_are_there(self):
        self.write("p.md", WAVES)
        self.assertIn("Agent: haiku", self.run_pl("step", "1", "p.md")[1])
        self.assertNotIn("Agent:", self.run_pl("step", "2", "p.md")[1])


class KeptTickTests(RepoCase):
    def setUp(self):
        super().setUp()
        git(self.repo, "switch", "-q", "-c", "feat/x")

    def ticks(self, text):
        self.write("notes/tasks/feat--x.plan.md", text)
        rc, out, err = self.run_pl("apply")
        self.assertEqual(rc, 0, out + err)
        return pl.ticked_steps((self.repo / "notes/tasks/feat--x.md").read_text(encoding="utf-8"))

    def tick(self, n):
        notes = SCRIPTS.parent / "skills/keeping-notes/scripts/notes.py"
        subprocess.run([sys.executable, str(notes), "task", "--check", str(n)], cwd=self.repo, check=True, capture_output=True)

    def test_an_unchanged_step_keeps_its_tick_also_at_a_new_number(self):
        self.assertEqual(self.ticks(WAVES), set())
        self.tick(1)
        self.assertEqual(self.ticks(WAVES), {1})
        self.assertEqual(self.ticks(WAVES.replace("Contract: b", "Contract: b2")), {1}, "only step 2 changed")
        first = "### Step 1: Zero\n- Files: z.py (new)\n- Contract: z\n- Tests: test_z\n- Out of scope: a\n\n"
        moved = WAVES.replace("Step 2: Two", "Step 3: Two").replace("Needs: 1", "Needs: 2").replace("### Step 1: One", first + "### Step 2: One")
        self.assertEqual(self.ticks(moved), {2})
        self.assertEqual(self.ticks(moved.replace("Contract: a", "Contract: other")), set(), "a changed step has to be done again")


class ApprovalHookTests(RepoCase):
    def answers(self, answer, header="Approvals", labels=("push:main", "write:~/data/**")):
        q = {"question": "What may the run do?", "header": header, "multiSelect": True, "options": [{"label": x, "description": "d"} for x in labels]}
        data = {"hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion", "session_id": "s1", "cwd": str(self.repo),
                "tool_input": {"questions": [q]}, "tool_response": {"questions": [q], "answers": {"What may the run do?": answer}}}
        rc, out, _ = self.run_pl("hook", stdin=json.dumps(data))
        self.assertEqual(rc, 0)
        f = self.repo / ".agentkit/state/approvals.json"
        got = [e["grant"] for e in json.loads(f.read_text(encoding="utf-8"))] if f.exists() else []
        self.assertEqual(bool(got), "approved" in out)
        return got

    def test_picked_options_are_recorded(self):
        self.assertEqual(self.answers("push:main, write:~/data/**"), ["push:main", "write:~/data/**"])

    def test_only_the_picked_one(self):
        self.assertEqual(self.answers("push:main"), ["push:main"])

    def test_free_text_and_other_questions_approve_nothing(self):
        self.assertEqual(self.answers("not push:main please"), [])
        self.assertEqual(self.answers("push:main", header="Storage"), [])
        self.assertEqual(self.answers("push:other"), [], "a label that was not offered")

    def test_accepting_a_plan_records_its_approvals(self):
        rc, out, _ = self.hook("PostToolUse", WAVES)
        self.assertIn("Approved by the user: push:main, write:~/data/**", out)
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
