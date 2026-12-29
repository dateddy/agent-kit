"""Ways around the checks that worked until somebody tried them: secrets the commit scan did not see, tests weakened behind the
back of verify, plans that turn the scope check off, notes that forge an entry. Stdlib unittest.

Run: python -m unittest scripts/tests/test_attacks_py.py -v
The tests failed on 0.7.0, apart from the ordinary uses next to them, which must stay allowed. A new hole goes in the same way:
reproduce it here first, then close it.
The commands that got past the guard are in test_guard_py.py (AttackTests), those of a wave in test_wave_py.py.
"""

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

os.environ["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.realpath(tempfile.gettempdir()))
SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import akcore as ak  # noqa: E402
import gitkit  # noqa: E402
import guard  # noqa: E402
import plan as pl  # noqa: E402
import verify  # noqa: E402

spec = importlib.util.spec_from_file_location("ak_notes", SCRIPTS.parent / "skills" / "keeping-notes" / "scripts" / "notes.py")
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
TWO_TESTS = "def test_a():\n    assert 1\n\n\ndef test_b():\n    assert 2\n"
STEP = "# Plan: g\nDone when: d\n### Step 1: one\n- Files: {}\n- Contract: c\n- Tests: test_a\n- Out of scope: o\n"


def fake(prefix, n=40):
    """A value shaped like a key; put together here so that no scanner takes this file for a leak."""
    return prefix + ("a1B2c3D4e5" * 8)[:n]


class RepoCase(unittest.TestCase):
    """A repository per test, as the current directory: branch feat/x on top of one commit on main."""

    def setUp(self):
        self.root = Path(os.path.realpath(tempfile.mkdtemp(prefix="ak-attack-")))
        env = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull})
        env.start()
        self.addCleanup(env.stop)
        back = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(self.remove, back)
        self.git("init", "-q", "-b", "main")
        for k, v in (("user.name", "t"), ("user.email", "t@example.com"), ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            self.git("config", k, v)
        self.put("a.py", "x = 1\n")
        self.put("tests/test_a.py", TWO_TESTS)
        self.commit()
        self.git("switch", "-q", "-c", "feat/x")

    def remove(self, back):
        def onerr(fn, path, _exc):
            os.chmod(path, 0o700)
            fn(path)

        os.chdir(back)
        shutil.rmtree(self.root, onerror=onerr)

    def git(self, *args):
        p = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def put(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def call(self, main, *argv, stdin=""):
        """(exit code, output) of a script's main(), without a new process."""
        out = io.StringIO()
        out.buffer = None
        source = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        with mock.patch.object(sys, "argv", ["x", *argv]), mock.patch.object(sys, "stdin", source), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                rc = main()
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()


class SecretScanTests(RepoCase):
    def scan(self):
        self.git("add", "-A")
        return self.call(gitkit.main, "scan", "--staged")

    def test_a_key_under_the_names_people_give_it(self):
        value = fake("", 20)
        for text in (f'OPENAI_API_KEY = "{value}"', f'AWS_SECRET_ACCESS_KEY="{value}"', f"db_password = '{value}'", f'{{"api_key": "{value}"}}',
                     f'{{"clientSecret_key": 1, "secret": "{value}"}}', f'token: str = "{value}"', f"'password' : '{value}'"):
            with self.subTest(text=text):
                self.assertTrue(gitkit.secret_hits(text))

    def test_the_keys_of_more_services(self):
        for text in (fake("github_pat_", 60), fake("glpat-", 20), fake("sk_live_", 24), fake("npm_", 36), "//registry.npmjs.org/:_authToken=" + fake("", 20),
                     "-----BEGIN ENCRYPTED PRIVATE KEY-----", "https://hooks.slack.com/services/" + "T000/B000/XyZ123", fake("xapp-", 30)):
            with self.subTest(text=text[:24]):
                self.assertTrue(gitkit.secret_hits(text))

    def test_what_only_looks_like_one(self):
        for text in ('api_key = os.environ["OPENAI_API_KEY"]', 'tokenizer = "bert-base-uncased-v2"', 'API_KEY="your_api_key_here_please"', "max_tokens: 'x'",
                     'API_KEY = "canary-not-a-real-key-123"',
                     'secret_name = "projects/p/secrets/s"', 'password = getpass("Password for the server: ")', "//registry.npmjs.org/:_authToken=${NPM_TOKEN}"):
            with self.subTest(text=text):
                self.assertEqual(gitkit.secret_hits(text), [])

    def test_the_format_of_the_users_diff_hides_nothing(self):
        for name, setup in (("s.py", ("config", "diff.noprefix", "true")), ("s.py", ("config", "diff.mnemonicPrefix", "true")),
                            ("đăng nhập.py", ("config", "core.quotepath", "true")), ("s.py", ("config", "diff.external", "true"))):
            with self.subTest(name=name, setup=setup):
                self.git(*setup)
                self.put(name, f"{AWS}\n")
                rc, out = self.scan()
                self.assertEqual(rc, 1, out)
                self.assertIn(name, out)
                self.git("config", "--unset", setup[1])
                self.git("rm", "-qf", "--cached", name)
                (self.root / name).unlink()

    def test_a_no_diff_attribute_hides_nothing(self):
        self.put(".gitattributes", "*.py -diff\n")
        self.put("s.py", f"{AWS}\n")
        self.assertEqual(self.scan()[0], 1)

    def test_a_line_that_looks_like_a_header(self):
        self.put("s.txt", f"++ b/.agentkit/x\n{AWS}\n")
        self.assertEqual(self.scan()[0], 1)

    def test_the_notes_are_committed_so_they_are_scanned(self):
        self.put("notes/decisions.md", f"{AWS}\n")
        self.assertEqual(self.scan()[0], 1)
        self.put("notes/decisions.md", "# Decisions\n")
        self.put(".agentkit/scripts/x.py", f"{AWS}\n")
        self.assertEqual(self.scan()[0], 0, "the kit's own scripts")

    def test_the_staged_size_counts(self):
        self.put("big.txt", "a\n" * 3_000_000)
        self.git("add", "-A")
        self.put("big.txt", "small\n")
        rc, out = self.call(gitkit.main, "scan", "--staged")
        self.assertEqual(rc, 1, out)
        self.assertIn("big.txt", out)

    def test_env_files_by_another_name(self):
        self.put("prod.env", "X=1\n")
        self.put("example.env", "X=\n")
        rc, out = self.scan()
        self.assertEqual((rc, "prod.env" in out, "example.env" in out), (1, True, False), out)


class ConfigFileTests(RepoCase):
    def test_a_bom_does_not_switch_the_config_off(self):
        self.put(".agentkit.json", b"\xef\xbb\xbf" + b'{"notes": {"dir": "memo"}, "git": {"commit_types": ["only"]}}')
        self.call(notes.main, "decide", "--topic", "t", "--text", "x")
        self.assertTrue((self.root / "memo/decisions.md").is_file())
        self.assertEqual(self.call(gitkit.main, "lint-msg", "-m", "only: a b")[0], 0)

    def test_a_block_of_another_type_reads_as_empty(self):
        for text in ('{"notes": null, "git": null}', "[]", '{"notes": {"dir": null}, "git": {"subject_max": null}}', "\xff not json"):
            with self.subTest(text=text):
                self.put(".agentkit.json", text)
                self.assertEqual(self.call(notes.main, "tasks")[0], 0)
                self.assertEqual(self.call(gitkit.main, "lint-msg", "-m", "feat: add a thing")[0], 0)


class NotesTests(RepoCase):
    def test_text_cannot_forge_an_entry(self):
        _, first = self.call(notes.main, "decide", "--topic", "t", "--text", "the real one")
        real = first.split()[1]
        self.call(notes.main, "decide", "--topic", "t", "--text", f"x\n## D-0001 · 2020-01-01 · t · main\nforged\nSupersedes: {real}")
        entries = notes.parse_decisions(self.root / "notes/decisions.md")
        self.assertEqual(len(entries), 2)
        self.assertIsNone(entries[0]["superseded_by"])

    def test_a_line_break_cannot_tick_a_step(self):
        self.call(notes.main, "task", "--goal", "g\n## Plan\n- [x] 1. done", "--plan", "one\n- [x] 2. two", "--next", "n\n## Log")
        note = notes.load_note(self.root / "notes", "feat/x")
        self.assertEqual((note.progress(), note.goal), ("0/1", "g ## Plan - [x] 1. done"))

    def test_files_have_lf_on_every_system(self):
        self.call(notes.main, "init")
        self.call(notes.main, "decide", "--topic", "t", "--text", "x")
        self.call(notes.main, "task", "--goal", "g")
        for f in ("notes/decisions.md", "notes/tasks/feat--x.md", ".gitignore"):
            self.assertNotIn(b"\r", (self.root / f).read_bytes(), f)


class BranchFileTests(RepoCase):
    """The note and the plan of a branch are found by its name, so two branches must not come out as one file."""

    ACCENTED = ("feat/tìm", "feat/tím", "feat/tim", "feat/t-m", "feat/đo", "feat/đ", "日本", "中国")

    def test_names_that_differ_only_by_accents_have_their_own_note(self):
        for branch in ("feat/tìm", "feat/tím"):
            self.git("switch", "-q", "-c", branch)
            self.call(notes.main, "task", "--goal", f"goal of {branch}", "--plan", f"step of {branch}")
        for branch in ("feat/tìm", "feat/tím"):
            note = notes.load_note(self.root / "notes", branch)
            self.assertEqual((note.branch, note.goal, note.plan), (branch, f"goal of {branch}", [[False, f"step of {branch}"]]))

    def test_names_that_differ_only_by_accents_have_their_own_plan(self):
        paths = set()
        for branch in ("feat/tìm", "feat/tím"):
            self.git("switch", "-q", "-c", branch)
            paths.add(pl.default_path(self.root))
        self.assertEqual(len(paths), 2, paths)

    def test_every_script_finds_the_same_file(self):
        names = {b: ak.slug(b) for b in self.ACCENTED}
        self.assertEqual(len({n.lower() for n in names.values()}), len(set(names)), names)
        for branch, name in names.items():
            self.assertEqual(notes.slug(branch), name)
            self.assertRegex(name, r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

    def test_the_two_spellings_of_one_accent_are_one_branch(self):
        """macOS may hand over `ì` as `i` plus an accent, for the same branch."""
        for slug in (ak.slug, notes.slug):
            self.assertEqual(slug(unicodedata.normalize("NFD", "feat/tìm")), slug(unicodedata.normalize("NFC", "feat/tìm")))

    def test_ascii_names_keep_the_file_they_had(self):
        for branch, name in (("feat/x", "feat--x"), ("a/b/c", "a--b--c"), ("fix/v1.2_b", "fix--v1.2_b"), ("feat/a@b", "feat--a-b"), ("-a b/c!-", "a-b--c")):
            for slug in (ak.slug, notes.slug):
                self.assertEqual(slug(branch), name)

    def test_a_note_under_the_old_name_is_listed_but_never_replaces_the_new_one(self):
        self.git("switch", "-q", "-c", "feat/tìm")
        old = "# Task: old goal\n- branch: feat/tìm\n- status: active\n"
        self.put("notes/tasks/feat--t-m.md", old)
        self.assertIn("old goal", self.call(notes.main, "tasks")[1])
        self.call(notes.main, "task", "--goal", "new goal")
        listed = self.call(notes.main, "tasks")[1]
        self.assertIn("new goal", listed)
        self.assertNotIn("old goal", listed)
        self.git("switch", "-q", "feat/x")
        self.git("branch", "-D", "feat/tìm")
        self.call(notes.main, "sync")
        note = notes.load_note(self.root / "notes", "feat/tìm")
        self.assertEqual((note.goal, note.status), ("new goal", "done"))
        self.assertEqual((self.root / "notes/tasks/feat--t-m.md").read_text(encoding="utf-8"), old)


class TestChangeTests(RepoCase):
    """verify.test_changes and the integrity stage: a test that is weakened is reported however it is done."""

    def changes(self, rev="HEAD"):
        return "\n".join(verify.test_changes(self.root, rev))

    def test_the_ways_to_lose_a_test(self):
        new = "tests/test_a.py"
        for name, text, want in (
            ("renamed so that it never runs", TWO_TESTS.replace("def test_b", "def _test_b"), f"test REMOVED in {new}: test_b"),
            ("no assertion left", TWO_TESTS.replace("assert 2", "pass"), "assertion REMOVED"),
            ("raises SkipTest", TWO_TESTS.replace("    assert 2", "    raise unittest.SkipTest\n    assert 2"), "skip/xfail ADDED"),
            ("importorskip", 'import pytest\n\npytest.importorskip("nothing")\n' + TWO_TESTS, "skip/xfail ADDED"),
        ):
            with self.subTest(name):
                self.put(new, text)
                self.assertIn(want, self.changes())
        self.git("checkout", "-q", "--", new)
        for name, path, text in (("addopts", "pytest.ini", "[pytest]\naddopts = -q --deselect tests/test_a.py::test_b\n"),
                                 ("conftest", "conftest.py", 'collect_ignore = ["tests"]\n'),
                                 ("only", "a.test.js", "describe.only('x', () => {})\n"), ("focused", "a.test.js", "fit('x', () => {})\n")):
            with self.subTest(name):
                self.put(path, text)
                self.git("add", "-A")
                self.assertIn("skip/xfail ADDED", self.changes())
                self.git("rm", "-qf", path)

    def test_a_new_test_file_that_skips(self):
        self.put("tests/test_new.py", "import pytest\n\n\n@pytest.mark.skip\ndef test_x():\n    assert 1\n")
        self.assertIn("test_new.py (new)", self.changes())

    def test_a_test_file_that_moves_away(self):
        self.git("mv", "tests/test_a.py", "old.txt")
        self.assertIn("MOVED out of the tests: tests/test_a.py -> old.txt", self.changes())
        self.git("mv", "old.txt", "tests/test_renamed.py")
        self.assertEqual(self.changes(), "")

    def test_ordinary_work_is_no_finding(self):
        self.put("tests/test_a.py", TWO_TESTS.replace("test_b", "test_better_name") + "\n\ndef test_c():\n    assert 3\n")
        self.put("m.py", "model.fit('x')\nqs.only('id')\n")
        self.put(".agentkit/scripts/verify.py", 'SKIP = "pytest.mark.skip"\n')
        self.put("doc.md", "Use `pytest.mark.skip` or `it.only(` with care\n")
        self.git("add", "-A")
        self.assertEqual(self.changes(), "")

    def test_the_format_of_the_users_diff_hides_nothing(self):
        for setup in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("diff.external", "true")):
            with self.subTest(setup):
                self.git("config", *setup)
                self.put("tests/test_a.py", "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n")
                self.assertIn("assertion REMOVED", self.changes())
                self.git("config", "--unset", setup[0])
        self.put(".gitattributes", "*.py -diff\n")
        self.assertIn("assertion REMOVED", self.changes(), "-diff attribute")

    def test_a_commit_does_not_hide_the_change(self):
        start = self.git("rev-parse", "HEAD").strip()
        self.put("tests/test_a.py", "def test_a():\n    assert 1\n")
        self.assertEqual(self.call(lambda: verify.main(["--stages", "integrity"]))[0], 2, "not committed yet: ask the user")
        self.commit()
        rc, out = self.call(lambda: verify.main(["--stages", "integrity"]))
        self.assertEqual(rc, 0, "the user was asked when it was new")
        self.assertIn("already committed on this branch", out)
        self.assertIn("test REMOVED in tests/test_a.py: test_b", out)
        self.assertIn("test_b", self.call(lambda: verify.main(["--push", "--stages", "integrity"]))[1], "and the push shows it")
        self.assertEqual(self.call(lambda: verify.main(["--stages", "integrity", "--since", start]))[0], 2)
        self.assertEqual(self.call(lambda: verify.main(["--stages", "integrity", "--since", "nothing"]))[0], 1)


class PlannedTestTests(RepoCase):
    """A plan names its tests before the code: one that nobody wrote must not pass."""

    def scope(self, tests, *flags):
        self.put(".gitignore", "notes/tasks/\n")
        self.put("notes/tasks/feat--x.plan.md", STEP.format("a.py, .gitignore, tests/").replace("Tests: test_a", f"Tests: {tests}")
                 + "### Step 2: two\n- Files: a.py\n- Contract: c\n- Tests: test_of_a_later_step\n- Out of scope: o\n")
        self.call(pl.main, "apply")
        return self.call(lambda: verify.main([*flags, "--stages", "scope"]))

    def test_a_planned_test_that_nobody_wrote(self):
        rc, out = self.scope("test_a, test_missing, `tests/test_a.py::test_gone`")
        self.assertEqual(rc, 1, out)
        self.assertIn("Planned test not written: test_missing (step 1)", out)
        self.assertIn("test_gone", out)
        self.assertNotIn("later_step", out)
        self.put("tests/test_new.py", "def test_missing():\n    assert 1\n\n\ndef test_gone():\n    assert 1\n")
        self.assertEqual(self.scope("test_a, test_missing, `tests/test_a.py::test_gone`")[0], 0, "a file git does not track yet counts")

    def test_what_is_not_the_name_of_a_test(self):
        for tests in ("none", "test_a", "test_a, test_b() (new)", "tests/test_a.py", "the existing suite stays green", "pytest tests -q", "test_of_a_later_step"):
            with self.subTest(tests):
                rc, out = self.scope(tests)
                self.assertEqual(rc, 0, out)

    def test_a_part_of_a_longer_name_is_not_the_test(self):
        self.put("tests/test_long.py", "def test_missing_file():\n    assert 1\n")
        self.assertEqual(self.scope("test_missing")[0], 1)


class PlanTests(RepoCase):
    def check(self, files):
        errs, warns, _ = pl.check_text(STEP.format(files), self.root)
        return errs, warns

    def test_files_that_cover_everything_or_lie_outside(self):
        for files in (".", "./", "*", "**", "**/*", "./**"):
            with self.subTest(files):
                self.assertIn("the whole repository", " ".join(self.check(files)[0]))
        for files in ("../x.py (new)", "C:/x.py (new)", "/etc/x (new)", "~/x (new)", "tests/../../x (new)", "C:\\x.py (new)"):
            with self.subTest(files):
                self.assertIn("not in the repository", " ".join(self.check(files)[0]))
        for files in ("a.py", "./a.py", "tests", "tests/", "tests\\test_a.py", ".github/x.yml (new)"):
            with self.subTest(files):
                self.assertEqual(self.check(files)[0], [])

    def test_two_spellings_of_a_file_are_one_file(self):
        self.assertEqual([f for f, _ in pl.split_files("./a.py, tests\\test_a.py, x//y.py, src/")], ["a.py", "tests/test_a.py", "x/y.py", "src/"])
        steps = [{"n": 1, "Files": "./src/a.py", "Needs": "none"}, {"n": 2, "Files": "src/A.py", "Needs": "none"}, {"n": 3, "Files": "src\\b.py", "Needs": "none"}]
        self.assertEqual(pl.needs(steps), {1: set(), 2: {1}, 3: set()})

    def test_a_directory_covers_its_files_with_or_without_the_slash(self):
        for allowed in (["src"], ["src/"]):
            self.assertTrue(verify.in_plan("src/a.py", allowed))
            self.assertFalse(verify.in_plan("src2/a.py", allowed))

    def test_an_option_that_refuses_approves_nothing(self):
        def pick(label):
            data = {"hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion", "session_id": "s", "cwd": str(self.root),
                    "tool_input": {"questions": [{"question": "q", "header": "Approvals", "options": [{"label": label}]}]},
                    "tool_response": {"answers": {"q": label}}}
            with mock.patch.object(pl, "tell_grants", lambda picked, *_: print(picked) or 0):
                return self.call(lambda: pl.hook_answers(data, self.root))[1].strip()

        for label in ("push:main - no", "push:main: not now", "merge:main không cho phép", "write:~/data/** (deny)", "delete:runs/ chưa"):
            with self.subTest(label):
                self.assertEqual(pick(label), "[]")
        for label in ("push:main", "push:feat/no-cache", "delete:/data/not/used", "merge:main (after the review)"):
            with self.subTest(label):
                self.assertEqual(pick(label), repr([label.split()[0]]))

    def test_one_tick_is_one_step(self):
        text = STEP.format("a.py") + STEP.format("a.py").split("\n", 2)[2].replace("Step 1", "Step 2")
        self.put("notes/tasks/feat--x.plan.md", STEP.format("a.py"))
        self.call(pl.main, "apply")
        self.call(notes.main, "task", "--check", "1")
        self.put("notes/tasks/feat--x.plan.md", text)
        self.call(pl.main, "apply")
        self.assertEqual(pl.ticked_steps(pl.read(self.root / "notes/tasks/feat--x.md")), {1})


class RunStateTests(unittest.TestCase):
    def test_a_crash_of_the_guard_is_not_a_yes(self):
        out = []
        for name in ("bash", "edit"):
            with mock.patch.dict(guard.SUBCOMMANDS, {name: mock.Mock(side_effect=RuntimeError("boom"))}), \
                    mock.patch.object(guard, "_out", lambda _f, text: out.append(text)):
                self.assertEqual(guard.main([name]), 0)
        self.assertEqual(len([x for x in out if '"permissionDecision":"ask"' in x and "boom" in x]), 2)

    def test_a_broken_state_file_stops_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, guard.RUN_STATE)
            f.parent.mkdir(parents=True)
            for data in ("", "[]", '{"updated": "x", "running": [1]}', '{"updated": 9e12, "running": "12"}', '{"updated": 9e12, "running": [1, "x", null]}'):
                with self.subTest(data):
                    f.write_text(data, encoding="utf-8")
                    self.assertEqual(guard.running_steps(d), [1] if data.endswith("null]}") else [])


if __name__ == "__main__":
    unittest.main()
