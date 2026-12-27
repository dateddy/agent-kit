"""Tests for scripts/verify.py (the verify engine) and scripts/akcore.py. Stdlib unittest.

Run: python -m unittest scripts/tests/test_verify_py.py -v
The tools are bash stubs on PATH (ruff, pytest, diff-cover): they log their arguments to $STUB_LOG and take their
exit codes from STUB_RUFF_RC / STUB_PYTEST_RC / STUB_DC_RC. The old bash tests (test_verify.sh) stay the behaviour
reference; these cover what is new: the python modes, the unified config and the deprecated keys.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

# the scratch directory may lie inside a repository (a stray ~/.git): git must not look above it
os.environ["GIT_CEILING_DIRECTORIES"] = os.path.dirname(os.path.realpath(tempfile.gettempdir()))
SCRIPTS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS))
import akcore  # noqa: E402

VERIFY = SCRIPTS / "verify.py"
STUBS = {
    "ruff": 'echo "ruff $*" >>"$STUB_LOG"\n[ "${STUB_RUFF_RC:-0}" -ne 0 ] && echo "ruff: E501 line too long (stub)"\nexit "${STUB_RUFF_RC:-0}"\n',
    "pytest": 'echo "pytest $*" >>"$STUB_LOG"\nfor a in "$@"; do case $a in --cov-report=xml:*) mkdir -p "$(dirname "${a#--cov-report=xml:}")"; '
              'echo "<coverage/>" >"${a#--cov-report=xml:}" ;; esac; done\n[ "${STUB_PYTEST_RC:-0}" -ne 0 ] && echo "1 failed (stub)"\nexit "${STUB_PYTEST_RC:-0}"\n',
    "diff-cover": 'echo "diff-cover $*" >>"$STUB_LOG"\n[ "${STUB_DC_RC:-0}" -ne 0 ] && echo "Failure. Coverage is 50% (stub)"\nexit "${STUB_DC_RC:-0}"\n',
}
HAVE_BASH = akcore.find_bash() is not None or not akcore.IS_NT


def warn_line(n):
    return f"WARN {n} deprecated keys in .agentkit.json (guards.* → verify.*); run: vf --print-migrated-config"


WARN_FIXTURE = warn_line(14)  # guards: ruff ruff_cmd pytest pytest_cmd pytest_args coverage_xml diff_cover diff_cover_cmd
#                               fail_under scope scope_ignore hook_stages push_stages (13) + verify.test


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


@unittest.skipUnless(HAVE_BASH, "needs bash for the tool stubs")
class VerifyCase(unittest.TestCase):
    python = sys.executable  # the interpreter that runs verify.py

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ak-verify-py-"))
        cls.bin = cls.tmp / "bin"
        cls.bin.mkdir()
        for name, body in STUBS.items():
            p = cls.bin / name
            p.write_bytes(("#!/usr/bin/env bash\n" + body).encode("utf-8"))  # LF; write_text(newline=) needs Python 3.10
            p.chmod(0o755)
        # without the stub on PATH pytest is missing, also when the interpreter running these tests has the package
        cls.nomod = cls.tmp / "nomod"
        cls.nomod.mkdir()
        (cls.nomod / "pytest.py").write_text("raise ImportError('hidden by the tests')\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        def onerr(fn, path, _exc):
            os.chmod(path, 0o700)
            fn(path)

        shutil.rmtree(cls.tmp, onerror=onerr)

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="repo-", dir=self.tmp))
        git(self.repo, "init", "-q", "-b", "main")
        for k, v in (("user.name", "tester"), ("user.email", "t@example.com"), ("commit.gpgsign", "false"),
                     ("core.autocrlf", "false")):  # git() sees the developer's global config, run_v does not
            git(self.repo, "config", k, v)
        self.commit("README.md", "hello")
        self.log = self.tmp / f"{self.repo.name}.log"
        self.log.write_text("", encoding="utf-8")

    def commit(self, path, text="x\n"):
        p = self.repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
        git(self.repo, "add", "--", path)
        git(self.repo, "commit", "-q", "-m", f"feat: {path}")

    def branch(self, name="feat/y"):
        git(self.repo, "switch", "-q", "-c", name)

    def cfg(self, data):
        (self.repo / ".agentkit.json").write_text(json.dumps(data), encoding="utf-8")

    def run_v(self, *args, stdin="", env=None, cwd=None):
        e = {**os.environ, "PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "STUB_LOG": str(self.log),
             "PYTHONNOUSERSITE": "1",  # and no ruff / pytest / diff-cover from `pip install --user` either
             "PYTHONPATH": str(self.nomod), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, **(env or {})}
        p = subprocess.run([str(self.python), str(VERIFY), *args], cwd=cwd or self.repo, input=stdin, capture_output=True,
                           text=True, env=e, encoding="utf-8")
        return p.returncode, p.stdout, p.stderr

    def calls(self):
        return self.log.read_text(encoding="utf-8")


class ModeTests(VerifyCase):
    def failing_lint(self):
        self.branch()
        self.commit("src/a.py")
        return {"STUB_RUFF_RC": "1"}

    def test_modes_cli_hook_push_exit_codes(self):
        env = self.failing_lint()
        rc, out, err = self.run_v(env=env)
        self.assertEqual((rc, out), (1, ""), err)
        self.assertIn("VERDICT: FAIL (exit 1)", err)
        self.assertIn("lint        FAIL", err)
        rc, out, err = self.run_v("--hook", stdin="{}", env=env)
        self.assertEqual((rc, out), (2, ""), err)
        self.assertIn("VERDICT: FAIL (exit 2)", err)
        rc, out, err = self.run_v("--push", env=env)
        self.assertEqual((rc, out), (1, ""), err)

    def test_all_pass_is_exit_0_in_every_mode(self):
        self.branch()
        self.commit("src/a.py")
        for args in ((), ("--push",), ("--hook",)):
            rc, out, err = self.run_v(*args, stdin="{}")
            self.assertEqual((rc, out), (0, ""), f"{args}: {err}")
            self.assertIn("VERDICT: PASS (exit 0)", err)

    def test_stop_hook_active_never_blocks(self):
        env = self.failing_lint()
        rc, _, err = self.run_v("--hook", stdin='{"stop_hook_active": false}', env=env)
        self.assertEqual(rc, 2, err)
        rc, out, err = self.run_v("--hook", stdin='{"stop_hook_active" : true}', env=env)
        self.assertEqual((rc, out), (0, ""), err)
        self.assertIn("stop_hook_active", err)
        self.assertIn("lint        FAIL", err)

    def test_hook_lints_only_the_changed_python_files(self):
        self.branch()
        self.commit("src/a.py")
        self.commit("docs/readme.md")
        self.run_v("--hook", stdin="{}")
        self.assertIn("ruff check --quiet --output-format concise --force-exclude", self.calls())
        self.assertIn("src/a.py", self.calls())
        self.assertNotIn("docs/readme.md", self.calls())

    def test_hook_with_nothing_changed_is_silent_and_runs_nothing(self):
        rc, out, err = self.run_v("--hook", stdin="{}")
        self.assertEqual((rc, out, err), (0, "", ""))
        self.assertEqual(self.calls(), "")

    def test_usage_error_exits_1_never_2(self):
        rc, _, err = self.run_v("--bogus")
        self.assertEqual(rc, 1, err)

    def test_stages_alias_only_and_test_name(self):
        self.branch()
        self.commit("src/a.py")
        rc, _, err = self.run_v("--only", "lint,test")
        self.assertEqual(rc, 0, err)
        self.assertIn("pytest --cov", self.calls())
        self.assertIn("diff-cover  SKIP  not selected (--stages)", err)

    def test_not_a_repo(self):
        plain = Path(tempfile.mkdtemp(dir=self.tmp))
        rc, _, err = self.run_v(cwd=plain)
        self.assertEqual(rc, 1)
        self.assertIn("not inside a git repository", err)
        self.assertEqual(self.run_v("--hook", stdin="{}", cwd=plain)[0], 0)


class EditModeTests(VerifyCase):
    def edit(self, path):
        return self.run_v("--edit", stdin=json.dumps({"tool_input": {"file_path": str(path)}}))

    def test_edit_mode_in_repo_only(self):
        (self.repo / "m.py").write_text("x=1\n", encoding="utf-8")
        rc, out, err = self.edit(self.repo / "m.py")
        self.assertEqual((rc, out), (0, ""), err)
        lines = self.calls().strip().splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith("ruff check --fix --quiet --force-exclude") and lines[0].endswith("m.py"))
        self.assertTrue(lines[1].startswith("ruff format --quiet --force-exclude") and lines[1].endswith("m.py"))
        self.log.write_text("", encoding="utf-8")
        other = Path(tempfile.mkdtemp(dir=self.tmp))
        git(other, "init", "-q")
        (other / "theirs.py").write_text("x=1\n", encoding="utf-8")
        loose = self.tmp / "loose.py"
        loose.write_text("x=1\n", encoding="utf-8")
        for f in (other / "theirs.py", loose, self.repo / "missing.py", self.repo / "README.md"):
            self.assertEqual(self.edit(f)[0], 0)
        self.assertEqual(self.calls(), "")

    def test_edit_reports_leftovers_and_missing_tool(self):
        (self.repo / "m.py").write_text("x=1\n", encoding="utf-8")
        payload = json.dumps({"tool_input": {"file_path": str(self.repo / "m.py")}})
        rc, _, err = self.run_v("--edit", stdin=payload, env={"STUB_RUFF_RC": "1"})
        self.assertEqual(rc, 2)
        self.assertIn("ruff left problems in", err)
        self.cfg({"guards": {"ruff_cmd": "no-such-ruff"}})
        rc, _, err = self.run_v("--edit", stdin=payload)
        self.assertEqual(rc, 2)
        self.assertIn("no-such-ruff not found", err)
        self.cfg({"verify": {"lint": False, "format": False}})
        self.assertEqual(self.run_v("--edit", stdin=payload)[0], 0)

    def test_edit_never_formats_a_file_under_the_kits_own_config(self):
        """The kit's style is not ruff's (ruff.toml says never run ruff format): with the kit's current .agentkit.json the
        edit hook must neither call ruff nor change the file, however unformatted it is."""
        kit_cfg = (SCRIPTS.parent / ".agentkit.json").read_text(encoding="utf-8")
        (self.repo / ".agentkit.json").write_text(kit_cfg, encoding="utf-8")
        ugly = "import   os,sys" + chr(10) + "x = {  'a':1 }" + chr(10)
        for rel in ("m.py", "scripts/s.py", "tools/t.py"):
            f = self.repo / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(ugly.encode("utf-8"))
            rc, out, err = self.edit(f)
            self.assertEqual((rc, out, err), (0, "", ""), rel)
            self.assertEqual(f.read_text(encoding="utf-8"), ugly, f"{rel} was rewritten")
        self.assertEqual(self.calls(), "", "ruff was called")

    def test_edit_follows_the_lint_and_format_settings(self):
        (self.repo / "m.py").write_text("x=1\n", encoding="utf-8")
        (self.bin / "my-ruff").write_bytes((self.bin / "ruff").read_bytes())
        (self.bin / "my-ruff").chmod(0o755)
        own, mine = {"lint": "uv run ruff check .", "format": "uv run ruff format --check ."}, {"ruff_cmd": "my-ruff"}
        for cfg, want in (({**own, **mine}, ["ruff check", "ruff format"]),   # ruff_cmd names the ruff of these commands
                          (own, []), ({**own, "ruff_cmd": "ruff"}, []),       # the value every 0.5.0 example had: says nothing
                          ({"lint": "flake8", **mine}, []), ({**own, "format": False, **mine}, ["ruff check"]),
                          ({"format": False}, ["ruff check"]), ({"lint": False}, ["ruff format"])):
            with self.subTest(cfg=cfg):
                self.cfg({"verify": cfg})
                self.log.write_text("", encoding="utf-8")
                rc, _, err = self.edit(self.repo / "m.py")
                self.assertEqual(rc, 0, err)
                self.assertEqual([" ".join(x.split()[:2]) for x in self.calls().splitlines()], want)

    def test_edit_leaves_unused_and_unplaced_imports_to_vf(self):
        def later(text):
            (self.repo / "test_m.py").write_text(text, encoding="utf-8")
            self.log.write_text("", encoding="utf-8")
            self.assertEqual(self.edit(self.repo / "test_m.py")[0], 0)
            return self.calls().split("--extend-unfixable ")[1].split()[0]

        self.commit("src/__init__.py", "")
        self.commit("src/there.py", "x = 1\n")
        for text, want in (("import os\n", "F401"), ("from src.there import x\n", "F401"), ("import src.there\n", "F401"),
                           ("from . import x\n", "F401"), ("from there import x\n", "F401"),  # src/ is a source root for ruff
                           ("from src.not_yet import x\n", "F401,I001"), ("import surely_not_installed_xyz\n", "F401,I001"),
                           ("def broken(:\n", "F401,I001")):
            with self.subTest(text=text):
                self.assertEqual(later(text), want)

    def test_edit_reports_only_what_it_does_not_leave_to_vf(self):
        stub = self.bin / "ruff-left"
        stub.write_bytes(b'#!/usr/bin/env bash\n[ "$1" = check ] || exit 0\nprintf "%b" "$STUB_LEFT"\n[ -z "$STUB_LEFT" ]\n')
        stub.chmod(0o755)
        self.cfg({"verify": {"ruff_cmd": "ruff-left"}})
        (self.repo / "m.py").write_text("import os\n", encoding="utf-8")
        payload = json.dumps({"tool_input": {"file_path": str(self.repo / "m.py")}})
        rc, _, err = self.run_v("--edit", stdin=payload, env={"STUB_LEFT": "m.py:1:8: F401 `os` imported but unused\\n"})
        self.assertEqual((rc, err), (0, ""))
        rc, _, err = self.run_v("--edit", stdin=payload, env={"STUB_LEFT": "m.py:1:8: F401 `os` unused\\nm.py:3:1: E501 too long\\n"})
        self.assertEqual(rc, 2)
        self.assertIn("E501", err)
        self.assertNotIn("F401", err)

    def test_edit_without_file_is_a_noop(self):
        self.assertEqual(self.run_v("--edit", stdin='{"tool_input":{}}')[0], 0)
        self.assertEqual(self.run_v("--edit", stdin="not json")[0], 0)


class AutoToolTests(VerifyCase):
    """"auto" (the default) runs a stage when its tool exists and SKIPs it when not; true or an explicit tool key means
    required (FAIL when missing); false / null switch it off. Applies to every stage, diff-cover included."""

    @classmethod
    def setUpClass(cls):
        """verify also looks for the tools next to its interpreter, where `pip install ruff` puts them: use an empty venv."""
        super().setUpClass()
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(cls.tmp / "venv")], check=True, capture_output=True)
        cls.python = cls.tmp / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def path_with(self, *tools):
        """A PATH holding only python, git, bash and the named stubs: no other ruff / pytest / diff-cover can be found."""
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        for t in tools:
            shutil.copy(self.bin / t, d / t)
        dirs = [d, self.python.parent, Path(shutil.which("git")).parent]
        if akcore.find_bash():
            dirs.append(Path(akcore.find_bash()).parent)
        return os.pathsep.join(str(x) for x in dict.fromkeys(dirs))

    def changed(self):
        self.branch()
        self.commit("src/a.py")

    def test_repo_without_diff_cover_passes_with_a_skip(self):
        self.changed()
        rc, out, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual((rc, out), (0, ""), err)
        self.assertRegex(err, r"diff-cover  SKIP  diff-cover not found \(auto")
        self.assertIn("VERDICT: PASS (exit 0)", err)
        self.assertIn("pytest --cov", self.calls())

    def verdict(self, err):
        lines = [x for x in err.splitlines() if x.startswith("VERDICT:")]
        self.assertEqual(len(lines), 1, err)
        return lines[0]

    def test_the_verdict_names_a_stage_that_could_not_run(self):
        self.changed()
        rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual(rc, 0, err)
        self.assertRegex(self.verdict(err), r"^VERDICT: PASS \(exit 0\) - NOT CHECKED: diff-cover \(")
        rc, _, err = self.run_v(env={"STUB_PYTEST_RC": "5"})  # no tests collected
        self.assertEqual(rc, 0, err)
        self.assertRegex(self.verdict(err), r"NOT CHECKED: tests\b")
        rc, _, err = self.run_v("--push", env={"PATH": self.path_with("pytest")})
        self.assertEqual(rc, 0, err)
        self.assertIn("NOT CHECKED: lint, diff-cover (", self.verdict(err))

    def test_the_verdict_does_not_name_a_stage_skipped_by_design(self):
        self.changed()
        rc, _, err = self.run_v()  # scope: no plan; typecheck: none configured; format: checked with lint
        self.assertRegex(err, r"scope\s+SKIP")
        self.assertEqual((rc, self.verdict(err)), (0, "VERDICT: PASS (exit 0)"))
        rc, _, err = self.run_v("--stages", "lint")
        self.assertEqual((rc, self.verdict(err)), (0, "VERDICT: PASS (exit 0)"))
        self.cfg({"verify": {"diff_cover": False}})  # switched off: the user's choice
        rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual((rc, self.verdict(err)), (0, "VERDICT: PASS (exit 0)"))

    def test_a_quiet_stage_that_could_not_run_gets_its_row(self):
        self.changed()
        rc, _, err = self.run_v("--stages", "format", env={"PATH": self.path_with()})
        self.assertEqual(rc, 0, err)
        self.assertRegex(err, r"format\s+SKIP\s+ruff not found")
        self.assertIn("NOT CHECKED: format (", self.verdict(err))

    def test_the_test_changes_verdict_also_names_the_stage(self):
        self.branch()
        self.commit("tests/test_a.py", "def test_a():\n    assert 1\n")
        (self.repo / "tests" / "test_a.py").unlink()
        rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual(rc, 2, err)
        self.assertRegex(self.verdict(err), r"^VERDICT: PASS WITH TEST CHANGES \(exit 2\) - .*NOT CHECKED: diff-cover \(")

    def test_nothing_verified_never_blocks_a_hook_or_a_push(self):
        self.changed()
        for mode in ("--hook", "--push"):
            rc, _, err = self.run_v(mode, env={"PATH": self.path_with()})
            self.assertEqual(rc, 0, err)
        self.cfg({"verify": {"lint": False, "tests": False}})  # switched off on purpose: the user's choice
        rc, _, err = self.run_v(env={"PATH": self.path_with()})
        self.assertEqual(rc, 0, err)

    def test_ruff_on_a_repo_without_python_is_a_skip_not_a_pass(self):
        self.branch()
        self.commit("app.js")
        self.commit(".agentkit/scripts/plan.py")  # the kit's own scripts are not the project's python
        self.commit(".claude/skills/x/scripts/x.py")
        path = self.path_with("ruff")
        rc, _, err = self.run_v(env={"PATH": path})
        self.assertEqual(rc, 2, err)
        self.assertIn("lint        SKIP  no python files", err)
        self.assertIn("VERDICT: NOTHING VERIFIED (exit 2)", err)
        self.assertNotIn("ruff", self.calls())
        for mode in ("--hook", "--push"):
            self.assertEqual(self.run_v(mode, stdin="{}", env={"PATH": path})[0], 0, mode)
        (self.repo / "tool.py").write_text("x = 1\n", encoding="utf-8")  # untracked counts
        rc, _, err = self.run_v(env={"PATH": path})
        self.assertEqual(rc, 0, err)
        self.assertIn("lint        PASS", err)

    def unittest_repo(self, value=1):
        self.branch()
        self.commit("tests/test_x.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n"
                                       f"        self.assertEqual({value}, 1)\n")

    def test_unittest_repo_without_pytest_still_runs_its_tests(self):
        for value, want, word in ((1, 0, "PASS"), (2, 1, "FAIL")):
            with self.subTest(value=value):
                self.setUp()
                self.unittest_repo(value)
                rc, _, err = self.run_v(env={"PATH": self.path_with()})
                self.assertEqual(rc, want, err)
                self.assertRegex(err, rf"tests\s+{word}")
                self.assertIn("pytest not found - ran unittest", err)

    def test_a_broken_pytest_falls_back_to_unittest(self):
        self.unittest_repo()
        path = self.path_with("pytest")
        stub = Path(path.split(os.pathsep)[0]) / "pytest"
        stub.write_text("#!/usr/bin/env bash\necho 'Traceback (most recent call last):'\necho \"ImportError: No module named 'x'\"\nexit 1\n",
                        encoding="utf-8")
        rc, _, err = self.run_v(env={"PATH": path})
        self.assertEqual(rc, 0, err)
        self.assertIn("pytest not runnable: ImportError", err)
        self.cfg({"verify": {"tests": True}})  # asked for: a broken pytest is a failure
        rc, _, err = self.run_v(env={"PATH": path})
        self.assertEqual(rc, 1, err)

    def test_no_tests_collected_is_a_skip_under_auto_only(self):
        self.changed()
        rc, _, err = self.run_v(env={"STUB_PYTEST_RC": "5"})
        self.assertRegex(err, r"tests\s+SKIP\s+pytest collected no tests")
        self.assertEqual(rc, 0, err)  # ruff ran
        self.cfg({"verify": {"tests": True}})
        rc, _, err = self.run_v(env={"STUB_PYTEST_RC": "5"})
        self.assertEqual(rc, 1, err)

    def test_true_makes_a_missing_tool_a_failure(self):
        self.changed()
        self.cfg({"verify": {"diff_cover": True}})
        rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual(rc, 1, err)
        self.assertIn("diff-cover  FAIL", err)
        self.assertIn("diff-cover not found: install it, or set verify.diff_cover to false", err)

    def test_every_missing_tool_is_a_skip_under_auto(self):
        self.changed()
        rc, _, err = self.run_v(env={"PATH": self.path_with()})
        self.assertEqual(rc, 2, err)
        self.assertIn("VERDICT: NOTHING VERIFIED (exit 2)", err)
        for stage in ("lint", "tests", "diff-cover"):
            self.assertRegex(err, stage + r"\s+SKIP\s+\S+ not found \(auto")

    def test_an_explicit_tool_key_is_required(self):
        self.changed()
        for cfg, stage in (({"verify": {"ruff_cmd": "no-such-ruff"}}, "lint"), ({"verify": {"pytest_cmd": "no-such-pytest"}}, "tests"),
                           ({"guards": {"diff_cover_cmd": "no-such-dc"}}, "diff-cover")):
            self.cfg(cfg)
            rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
            self.assertEqual(rc, 1, err)
            self.assertRegex(err, stage + r"\s+FAIL")

    def test_missing_coverage_report_skips_under_auto_and_fails_when_required(self):
        self.changed()
        self.cfg({"verify": {"tests": False}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 0, err)
        self.assertRegex(err, r"diff-cover  SKIP  no coverage report")
        self.cfg({"verify": {"tests": False, "diff_cover": True}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 1, err)
        self.assertIn("is missing: diff-cover needs the coverage report", err)

    def test_false_and_null_switch_a_stage_off(self):
        self.changed()
        self.cfg({"verify": {"diff_cover": False, "lint": None}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 0, err)
        self.assertIn("diff-cover  SKIP  disabled: verify.diff_cover=false", err)
        self.assertIn("lint        SKIP  disabled: verify.lint=null", err)

    def test_a_config_copied_unchanged_from_the_0_5_0_example_passes_without_diff_cover(self):
        """The 0.5.0 example shipped diff_cover: true, ruff_cmd, pytest_cmd and diff_cover_cmd. Those are the kit's defaults,
        not the user's choice: with no diff-cover installed the run passes and diff-cover is a SKIP."""
        self.changed()
        shutil.copy(SCRIPTS / "tests" / "fixtures" / "agentkit.example.0.5.0.json", self.repo / ".agentkit.json")
        raw = json.loads((self.repo / ".agentkit.json").read_text(encoding="utf-8"))["guards"]
        self.assertEqual((raw["diff_cover"], raw["diff_cover_cmd"], raw["ruff_cmd"], raw["pytest_cmd"]),
                         (True, "diff-cover", "ruff", "pytest"), "the fixture is not the 0.5.0 example")
        rc, out, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual((rc, out), (0, ""), err)
        self.assertRegex(err, r"diff-cover  SKIP  diff-cover not found \(auto")
        self.assertIn("VERDICT: PASS (exit 0)", err)
        self.assertIn("pytest --cov", self.calls())
        warns = [line for line in err.splitlines() if line.startswith("WARN")]
        self.assertEqual(warns, [WARN_FIXTURE], "one WARN line for all 14 deprecated keys of the 0.5.0 example")
        rc, _, err = self.run_v(env={"PATH": self.path_with()})
        self.assertEqual(rc, 2, err)
        self.assertIn("VERDICT: NOTHING VERIFIED (exit 2)", err)
        for stage in ("lint", "tests", "diff-cover"):
            self.assertRegex(err, stage + r"\s+SKIP\s+\S+ not found \(auto")

    def test_the_new_example_is_all_auto_and_names_no_tool_command(self):
        example = json.loads((SCRIPTS.parent / ".agentkit.example.json").read_text(encoding="utf-8"))
        block = example["verify"]
        for stage in ("format", "lint", "typecheck", "tests", "integrity", "diff_cover", "scope"):
            self.assertEqual(block[stage], "auto", stage)
        self.assertFalse([k for k in block if k.endswith("_cmd") and not k.startswith("_")], "*_cmd keys belong in comments")
        self.assertNotIn("diff-cover", [v for k, v in block.items() if not k.startswith("_") and isinstance(v, str)])
        self.changed()
        shutil.copy(SCRIPTS.parent / ".agentkit.example.json", self.repo / ".agentkit.json")
        rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual(rc, 0, err)
        self.assertNotIn("WARN", err)
        self.assertRegex(err, r"diff-cover  SKIP  diff-cover not found \(auto")

    def test_a_tool_command_equal_to_the_shipped_default_is_not_explicit(self):
        self.changed()
        self.cfg({"verify": {"diff_cover_cmd": "diff-cover", "ruff_cmd": "ruff", "pytest_cmd": "pytest"}})
        rc, _, err = self.run_v(env={"PATH": self.path_with()})
        self.assertEqual(rc, 2, err)
        self.assertIn("VERDICT: NOTHING VERIFIED (exit 2)", err)
        self.cfg({"verify": {"diff_cover_cmd": "diff-cover --some-wrapper"}})
        rc, _, err = self.run_v(env={"PATH": self.path_with("ruff", "pytest")})
        self.assertEqual(rc, 1, err)
        self.assertRegex(err, r"diff-cover\s+FAIL")

    def test_a_legacy_switch_of_true_reads_as_auto_but_the_new_key_true_is_required(self):
        self.changed()
        env = {"PATH": self.path_with("ruff", "pytest")}
        self.cfg({"guards": {"diff_cover": True, "ruff": True, "pytest": True, "scope": True}})
        rc, _, err = self.run_v(env=env)
        self.assertEqual(rc, 0, err)
        self.cfg({"verify": {"diff_cover": True}, "guards": {"diff_cover": True}})
        rc, _, err = self.run_v(env=env)
        self.assertEqual(rc, 1, err)
        self.assertRegex(err, r"diff-cover\s+FAIL")

    def test_edit_without_ruff_is_silent_under_auto_and_loud_when_required(self):
        (self.repo / "m.py").write_text("x=1\n", encoding="utf-8")
        payload = json.dumps({"tool_input": {"file_path": str(self.repo / "m.py")}})
        env = {"PATH": self.path_with()}
        self.assertEqual(self.run_v("--edit", stdin=payload, env=env)[0], 0)
        self.cfg({"verify": {"lint": True}})
        rc, _, err = self.run_v("--edit", stdin=payload, env=env)
        self.assertEqual(rc, 2)
        self.assertIn("ruff not found", err)


class ConfigTests(VerifyCase):
    def test_legacy_keys_warn_and_apply(self):
        self.branch()
        self.commit("src/a.py")
        self.cfg({"guards": {"ruff": False, "pytest_cmd": "pytest -p no:cacheprovider", "fail_under": 70}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 0, err)
        self.assertEqual([x for x in err.splitlines() if x.startswith("WARN")], [warn_line(3)])
        self.assertIn("lint        SKIP  disabled: guards.ruff=false", err)
        self.assertIn("pytest -p no:cacheprovider --cov", self.calls())
        self.assertIn("--fail-under=70", self.calls())
        self.assertNotIn("ruff", self.calls())

    def test_new_keys_win_over_legacy(self):
        self.branch()
        self.commit("src/a.py")
        self.cfg({"verify": {"lint": False, "fail_under": 55}, "guards": {"ruff": True, "fail_under": 70}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 0, err)
        self.assertIn("lint        SKIP  disabled: verify.lint=false", err)
        self.assertIn("--fail-under=55", self.calls())

    def test_old_verify_test_key_maps_to_tests(self):
        self.branch()
        self.commit("src/a.py")
        self.cfg({"verify": {"test": "false", "diff_cover": False}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 0, err)
        self.assertEqual([x for x in err.splitlines() if x.startswith("WARN")], [warn_line(1)])
        self.assertIn("tests       SKIP  disabled: verify.tests=false", err)

    def test_custom_command_runs_verbatim(self):
        self.branch()
        self.commit("src/a.py")
        self.cfg({"verify": {"lint": f'"{sys.executable}" -c "import sys; print(\'bad\'); sys.exit(1)"'}})
        rc, _, err = self.run_v("--stages", "lint")
        self.assertEqual(rc, 1)
        self.assertIn("lint        FAIL", err)
        self.assertIn("bad", err)

    def test_null_gate_is_disabled_as_in_the_0_5_0_skill(self):
        self.branch()
        self.commit("src/a.py")
        self.cfg({"verify": {"format": None, "typecheck": None, "test": None}})
        rc, out, err = self.run_v("--detect")
        rows = {line.split()[0]: line for line in out.splitlines()}
        self.assertIn("disabled: verify.format=null", rows["format"])
        self.assertIn("disabled: verify.tests=null", rows["tests"])
        rc, _, err = self.run_v("--stages", "lint,format,tests,scope")
        self.assertEqual(rc, 0, err)
        self.assertIn("ruff check", self.calls())
        self.assertNotIn("ruff format", self.calls(), "a null format also keeps `ruff format --check` out of lint")
        self.assertNotIn("pytest", self.calls())

    def test_detect_lists_commands(self):
        (self.repo / "package.json").write_text(json.dumps({"scripts": {"lint": "eslint .", "test": "jest"}}), encoding="utf-8")
        rc, out, _ = self.run_v("--detect")
        self.assertEqual(rc, 0)
        rows = {line.split()[0]: line for line in out.splitlines()}
        self.assertIn("npm run lint", rows["lint"])
        self.assertIn("npm run test", rows["tests"])
        self.assertIn("package.json script 'lint'", rows["lint"])
        self.assertIn("diff-cover", rows["diff-cover"])
        self.assertEqual(set(rows), set(__import__("verify").ALL_STAGES))

    def test_unknown_stage_in_config_blocks_a_hook(self):
        self.branch()
        self.commit("src/a.py")
        self.cfg({"verify": {"hook_stages": "lint, typo"}})
        rc, _, err = self.run_v("--hook", stdin="{}")
        self.assertEqual(rc, 2)
        self.assertIn("unknown stage 'typo' in verify.hook_stages", err)


PLAN = ("# Plan: demo\nConstraints: none\nDone when: x\nOut of scope: y\n\n### Step 1: Parse\n- Mode: solo\n"
        "- Files: src/a.py\n- Contract: c\n- Tests: t\n- Out of scope: o\n")


class StopHookTests(VerifyCase):
    """The Stop hook must not cost a turn when it has nothing new to say."""

    def setUp(self):
        super().setUp()
        self.commit(".gitignore", ".agentkit/\n")
        self.branch()
        self.commit("src/a.py")
        self.bad = {"STUB_RUFF_RC": "1"}

    def hook(self, env=None, **data):
        return self.run_v("--hook", stdin=json.dumps(data), env=env)

    def test_waits_while_subagents_work(self):
        for kind in ("subagent", "workflow", "teammate"):
            self.assertEqual(self.hook(self.bad, background_tasks=[{"id": "1", "type": kind}]), (0, "", ""), kind)
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.hook(self.bad, background_tasks=[{"id": "1", "type": "shell"}])[0], 2, "a dev server is no reason to wait")

    def test_an_older_claude_code_is_told_by_the_wave_file(self):
        state = self.repo / ".agentkit/state/run.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"branch": "feat/y", "running": [1], "updated": time.time()}), encoding="utf-8")
        self.assertEqual(self.hook(self.bad), (0, "", ""))
        self.assertEqual(self.hook(self.bad, background_tasks=[])[0], 2, "the list says that nothing runs any more")

    def test_a_finding_blocks_once_until_a_pass(self):
        self.assertEqual(self.hook(self.bad)[0], 2)
        rc, _, err = self.hook(self.bad)
        self.assertEqual(rc, 0)
        self.assertIn("reported at an earlier stop", err)
        self.commit("src/b.py")
        self.assertEqual(self.hook()[0], 0)
        self.assertEqual(self.hook(self.bad)[0], 0, "same tree as the last pass: not run again")
        self.commit("src/c.py")
        self.assertEqual(self.hook(self.bad)[0], 2, "a pass in between makes it news again")

    def test_nothing_changed_since_the_last_pass(self):
        self.assertIn("VERDICT: PASS", self.hook()[2])
        n = self.calls()
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertEqual(self.calls(), n, "no tool ran")
        (self.repo / "src/a.py").write_text("y = 22\n", encoding="utf-8")
        self.assertIn("VERDICT: PASS", self.hook()[2])


class ScopeTests(VerifyCase):
    def plan(self, crlf):
        self.branch("feat/x")
        notes = self.repo / "notes" / "tasks"
        notes.mkdir(parents=True)
        (notes / "feat--x.plan.md").write_bytes(PLAN.encode("utf-8"))
        note = "# Task: demo\n- branch: feat/x\n\n## Plan\n- [ ] 1. Parse\n\n## Next\nx\n"
        (notes / "feat--x.md").write_bytes((note.replace("\n", "\r\n") if crlf else note).encode("utf-8"))

    def test_scope_reads_a_crlf_task_note(self):
        """nt writes CRLF notes on Windows; plan.py used to find no checklist in them and the scope stage failed."""
        self.plan(crlf=True)
        self.commit("src/a.py")
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 0, err)
        self.assertIn("scope       PASS", err)
        self.commit("src/other.py")
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 1)
        self.assertIn("Out-of-plan file: src/other.py. Log the reason in the decision log or revert.", err)


    def test_caches_and_what_the_installer_wrote_are_no_part_of_the_task(self):
        self.plan(crlf=False)
        self.commit("src/a.py")
        for f in ("src/__pycache__/a.cpython-313.pyc", "__pycache__/b.pyc", ".claude/agents/ak-planner.md", ".agentkit/skills/auto/SKILL.md",
                  ".claude/skills/auto/SKILL.md"):
            (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / f).write_text("x", encoding="utf-8")
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 0, err)
        self.commit(".claude/agents/mine.md")
        self.assertIn("Out-of-plan file: .claude/agents/mine.md", self.run_v("--stages", "scope")[2])

    def test_steps_that_run_at_the_same_time_are_in_scope(self):
        self.plan(crlf=False)
        plan = self.repo / "notes/tasks/feat--x.plan.md"
        more = "".join(f"\n### Step {n}: S{n}\n- Files: src/s{n}.py (new)\n- Contract: c\n- Tests: t\n- Out of scope: o\n" for n in (2, 3))
        plan.write_text(PLAN + more, encoding="utf-8")
        note = self.repo / "notes/tasks/feat--x.md"
        note.write_text(note.read_text(encoding="utf-8").replace("- [ ] 1. Parse", "- [ ] 1. Parse\n- [ ] 2. S2\n- [ ] 3. S3"), encoding="utf-8")
        self.commit("src/s3.py")
        self.assertEqual(self.run_v("--stages", "scope")[0], 1, "step 1 is due, not step 3")
        self.assertEqual(self.run_v("--hook", "--stages", "scope", stdin="{}")[0], 0, "the Stop hook accepts every file of the plan")
        state = self.repo / ".agentkit/state/run.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"running": [1, 3], "updated": time.time()}), encoding="utf-8")
        self.assertEqual(self.run_v("--stages", "scope")[0], 0, "step 3 is running")
        state.unlink()
        note.write_text(note.read_text(encoding="utf-8").replace("- [ ] 3.", "- [x] 3."), encoding="utf-8")
        self.assertEqual(self.run_v("--stages", "scope")[0], 0, "step 3 is done")

    def stacked(self, base=""):
        """feat/child on top of the unmerged feat/parent; the child's plan lists only its own file."""
        self.commit(".gitignore", "/notes/tasks/\n")
        self.branch("feat/parent")
        self.commit("src/p.py")
        self.branch("feat/child")
        self.commit("src/a.py")
        tasks = self.repo / "notes" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "feat--child.plan.md").write_text(PLAN.replace("Constraints: none\n", "Constraints: none\n" + base), encoding="utf-8")
        (tasks / "feat--child.md").write_text("# Task: x\n\n## Plan\n- [ ] 1. Parse\n", encoding="utf-8")

    def test_a_stacked_branch_is_told_about_base(self):
        self.stacked()
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 1, err)
        self.assertIn("Out-of-plan file: src/p.py", err)
        self.assertIn("add the line `Base: feat/parent` under `# Plan:` in notes/tasks/feat--child.plan.md", err)

    def test_base_line_compares_with_the_parent(self):
        self.stacked("Base: `feat/parent`\n")
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 0, err)
        self.assertIn("compared with feat/parent", err)
        self.commit("src/other.py")  # the child's own out-of-plan file is still found
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 1, err)
        self.assertIn("Out-of-plan file: src/other.py", err)
        self.assertNotIn("src/p.py", err)

    def test_base_line_is_dropped_once_the_parent_is_merged_or_gone(self):
        self.stacked("Base: feat/parent\n")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "feat/parent")
        self.commit("src/later.py")
        git(self.repo, "switch", "-q", "feat/child")
        git(self.repo, "merge", "-q", "-m", "sync", "main")
        for _ in range(2):  # with the merged parent, then without it
            rc, _, err = self.run_v("--stages", "scope")
            self.assertEqual(rc, 0, err)
            subprocess.run(["git", "branch", "-D", "feat/parent"], cwd=self.repo, capture_output=True)

    def test_an_ordinary_out_of_plan_file_gets_no_base_hint(self):
        self.stacked("Base: feat/typo\n")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "feat/parent")
        git(self.repo, "switch", "-q", "feat/child")
        (self.repo / "loose.py").write_text("x = 1\n", encoding="utf-8")
        rc, _, err = self.run_v("--stages", "scope")
        self.assertEqual(rc, 1, err)
        self.assertIn("Out-of-plan file: loose.py", err)
        self.assertNotIn("Base:", err)


class UncoveredFileTests(VerifyCase):
    """A changed module that no test imports is missing from the coverage report; diff-cover must still count it."""

    EXTRA = ".agentkit/logs/coverage-not-imported.xml"

    def setUp(self):
        super().setUp()
        report = '<coverage><packages><package><classes><class filename=\\"tests/test_x.py\\"/></classes></package></packages></coverage>'
        (self.bin / "pytest").write_bytes(("#!/usr/bin/env bash\n" + STUBS["pytest"].replace("<coverage/>", report)).encode("utf-8"))

    def lines_for(self, *files, config=None, args=()):
        self.branch()
        for path, text in files:
            self.commit(path, text)
        for path, text in (config or {}).items():
            (self.repo / path).write_text(text, encoding="utf-8")
        rc, _, err = self.run_v(*args)
        self.assertEqual(rc, 0, err)
        if self.EXTRA not in self.calls():
            return None
        root = ET.parse(self.repo / self.EXTRA).getroot()
        return {c.get("filename"): [int(x.get("number")) for x in c.iter("line")] for c in root.iter("class")}

    def test_statements_of_a_module_nobody_imports(self):
        text = '"""Doc."""\n\nimport os\n\n\ndef f(a):\n    """Doc."""\n    if a:\n        return os.name\n    return 2\n\n\n' \
               'if __name__ == "__main__":  # pragma: no cover\n    f(1)\n'
        self.assertEqual(self.lines_for(("src/new.py", text)), {"src/new.py": [3, 6, 8, 9, 10]})

    def test_a_pass_still_names_the_module_nobody_imports(self):
        self.branch()
        self.commit("src/new.py", "x = 1\n")
        rc, _, err = self.run_v()   # the stub diff-cover passes, as the real one does when the rest of a big diff is covered
        self.assertEqual(rc, 0, err)
        self.assertRegex(err, r"(?m)^diff-cover +PASS +no test imports src/new\.py$")

    def test_files_that_need_no_coverage_are_left_out(self):
        self.assertIsNone(self.lines_for(("tests/test_a.py", "x = 1\n"), ("conftest.py", "x = 1\n"), ("src/__init__.py", ""),
                                         (".agentkit/scripts/k.py", "x = 1\n"), ("doc.md", "x"), ("bad.py", "def (:\n")))

    def test_the_coverage_config_of_the_project_wins(self):
        for name, text in ((".coveragerc", "[run]\nsource = src\n"), ("setup.cfg", "[coverage:run]\nsource =\n    src\n"),
                           ("pyproject.toml", '[tool.coverage.run]\nbranch = true\nsource = ["src"]\n\n[tool.x]\ny = 1\n'),
                           ("pyproject.toml", '[tool.coverage.report]\nomit = [\n  "tools/*",\n]\n'),
                           (".coveragerc", "[run]\nomit =\n    # one-off scripts\n    */tools/*\n")):
            with self.subTest(name=name, text=text):
                self.setUp()
                self.assertIsNone(self.lines_for(("tools/a.py", "x = 1\n"), config={name: text}))
        self.setUp()
        got = self.lines_for(("tools/a.py", "x = 1\n"), ("src/b.py", "x = 1\n"), config={".coveragerc": "[run]\nomit = tools\n"})
        self.assertEqual(list(got), ["src/b.py"])

    def test_a_cov_path_in_pytest_args_stands_alone(self):
        self.cfg({"verify": {"pytest_args": "--cov=src -q"}})
        self.assertIsNone(self.lines_for(("tools/a.py", "x = 1\n")))
        self.assertIn("pytest --cov-report=xml:.agentkit/coverage.xml --cov=src -q", self.calls())

    def test_untracked_files_count_before_the_commit_but_not_in_a_push(self):
        self.branch()
        self.commit("src/a.py")
        (self.repo / "src" / "new.py").write_text("x = 1\n", encoding="utf-8")
        self.assertEqual(self.run_v()[0], 0)
        self.assertIn("--include-untracked", self.calls())
        self.assertIn("src/new.py", (self.repo / self.EXTRA).read_text(encoding="utf-8"))
        self.log.write_text("", encoding="utf-8")
        self.assertEqual(self.run_v("--push")[0], 0)
        self.assertNotIn("--include-untracked", self.calls())
        self.assertNotIn("src/new.py", (self.repo / self.EXTRA).read_text(encoding="utf-8"))

    def test_an_old_diff_cover_without_the_untracked_flag_still_runs(self):
        self.branch()
        (self.repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        old = self.bin / "old-dc"
        old.write_bytes(b'#!/usr/bin/env bash\nfor a in "$@"; do [ "$a" = --include-untracked ] && '
                        b'{ echo "diff-cover: error: unrecognized arguments: --include-untracked"; exit 2; }; done\nexit 0\n')
        old.chmod(0o755)
        self.cfg({"verify": {"diff_cover_cmd": "old-dc"}})
        rc, _, err = self.run_v()
        self.assertEqual(rc, 0, err)
        self.assertIn("cannot see untracked files", err)


REAL = all(importlib.util.find_spec(m) for m in ("pytest", "pytest_cov", "diff_cover")) and akcore.resolve_exe("ruff")


@unittest.skipUnless(REAL, "needs ruff, pytest, pytest-cov and diff-cover")
class RealToolTests(VerifyCase):
    """The same with the real tools, which pip may have put outside PATH: the stubs cannot show how the tools behave."""

    def env(self):
        dirs = [Path(sys.executable).parent, Path(shutil.which("git")).parent, Path(akcore.resolve_exe("ruff")).parent]
        return {**os.environ, "PATH": os.pathsep.join(map(str, dirs)), "GIT_CONFIG_GLOBAL": os.devnull}

    def run_real(self, *args, stdin=""):
        p = subprocess.run([sys.executable, str(VERIFY), *args], cwd=self.repo, input=stdin, capture_output=True, text=True,
                           env=self.env(), encoding="utf-8")
        return p.returncode, p.stderr

    def write(self, path, text):
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_bytes(text.encode("utf-8"))

    def test_a_module_without_tests_fails_before_and_after_the_commit(self):
        self.commit(".gitignore", "__pycache__/\n.coverage\n.agentkit/\n")
        self.commit("conftest.py", "")
        self.commit("src/__init__.py", "")
        self.commit("src/a.py", "def f():\n    return 1\n")
        self.commit("tests/test_a.py", "from src.a import f\n\n\ndef test_f():\n    assert f() == 1\n")
        self.branch()
        self.write("src/b.py", "def g(x):\n    if x:\n        return 1\n    return 2\n")
        for _ in range(2):  # untracked, then committed
            rc, err = self.run_real()
            self.assertEqual(rc, 1, err)
            self.assertIn("diff-cover  FAIL", err)
            self.assertIn("No test imports: src/b.py", err)
            git(self.repo, "add", "-A")
            git(self.repo, "commit", "-q", "--allow-empty", "-m", "feat: b")
        self.write("tests/test_b.py", "from src.b import g\n\n\ndef test_g():\n    assert [g(1), g(0)] == [1, 2]\n")
        rc, err = self.run_real()
        self.assertEqual(rc, 0, err)
        self.assertIn("diff-cover  PASS", err)

    def test_a_test_written_before_its_module_keeps_its_imports(self):
        self.commit("src/__init__.py", "")
        text = "import pytest\n\nfrom src.b import g\n\n\ndef test_g():\n    with pytest.raises(ValueError):\n        g()\n"
        self.write("ruff.toml", 'lint.extend-select = ["I"]\n')
        self.write("tests/test_b.py", text)
        payload = json.dumps({"tool_input": {"file_path": str(self.repo / "tests/test_b.py")}})
        self.assertEqual(self.run_real("--edit", stdin=payload), (0, ""))
        self.assertEqual((self.repo / "tests/test_b.py").read_text(encoding="utf-8"), text)
        self.write("src/b.py", "def g():\n    raise ValueError\n")
        rc, err = self.run_real("--stages", "lint")
        self.assertEqual(rc, 0, err)

    def test_an_import_added_before_its_use_stays_and_vf_still_reports_it(self):
        self.write("m.py", "import os\n")
        payload = json.dumps({"tool_input": {"file_path": str(self.repo / "m.py")}})
        self.assertEqual(self.run_real("--edit", stdin=payload), (0, ""))
        self.assertEqual((self.repo / "m.py").read_text(encoding="utf-8"), "import os\n")
        rc, err = self.run_real("--stages", "lint")
        self.assertEqual(rc, 1, err)
        self.assertIn("F401", err)

    def test_detect_finds_tools_that_are_not_on_path(self):
        p = subprocess.run([sys.executable, str(VERIFY), "--detect"], cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
                           env=self.env())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("not installed", p.stdout)


class IntegrityTests(VerifyCase):
    def test_integrity_cli_exit_2_on_a_deleted_test(self):
        self.branch()
        self.commit("tests/test_a.py", "def test_a():\n    assert 1\n")
        (self.repo / "tests" / "test_a.py").unlink()
        rc, out, err = self.run_v("--stages", "integrity")
        self.assertEqual((rc, out), (2, ""), err)
        self.assertIn("test file DELETED: tests/test_a.py", err)
        self.assertIn("VERDICT: PASS WITH TEST CHANGES (exit 2)", err)

    def test_integrity_in_hook_blocks_and_in_push_only_reports(self):
        self.branch()
        self.commit("tests/test_a.py", "def test_a():\n    assert 1\n")
        (self.repo / "tests" / "test_a.py").unlink()
        self.assertEqual(self.run_v("--hook", "--stages", "integrity", stdin="{}")[0], 2)
        rc, _, err = self.run_v("--push", "--stages", "integrity")
        self.assertEqual(rc, 0, err)
        self.assertIn("test file DELETED", err)


class MigrateTests(VerifyCase):
    """`verify.py --print-migrated-config` prints the verify block that means what the current config means."""

    CUSTOM = {"guards": {"ruff": False, "pytest_cmd": "uv run pytest", "fail_under": 70, "hook_stages": ["lint", "scope"],
                         "diff_cover": True, "coverage_xml": ".agentkit/coverage.xml", "scope_ignore": None},
              "verify": {"test": "make t", "typecheck": None}}

    def migrated(self):
        rc, out, err = self.run_v("--print-migrated-config")
        self.assertEqual((rc, err), (0, ""), err)
        return json.loads(out)

    def test_the_0_5_0_example_migrates_to_all_auto(self):
        shutil.copy(SCRIPTS / "tests" / "fixtures" / "agentkit.example.0.5.0.json", self.repo / ".agentkit.json")
        self.assertEqual(self.migrated(), {"verify": {"format": "auto", "lint": "auto", "typecheck": "auto", "tests": "auto",
                                                      "diff_cover": "auto", "scope": "auto"}})

    def test_a_customised_config_keeps_every_choice_and_drops_the_defaults(self):
        self.cfg(self.CUSTOM)
        self.assertEqual(self.migrated(), {"verify": {"typecheck": None, "tests": "make t", "lint": False, "format": False,
                                                      "diff_cover": "auto", "pytest_cmd": "uv run pytest", "fail_under": 70,
                                                      "hook_stages": ["lint", "scope"]}})

    def test_a_config_without_deprecated_keys_prints_itself(self):
        self.cfg({"verify": {"lint": "ruff check .", "diff_cover": False, "fail_under": 80}})
        self.assertEqual(self.migrated(), {"verify": {"lint": "ruff check .", "diff_cover": False, "fail_under": 80}})
        (self.repo / ".agentkit.json").unlink()
        self.assertEqual(self.migrated(), {"verify": {}})

    def test_it_writes_nothing(self):
        self.cfg(self.CUSTOM)
        before = (self.repo / ".agentkit.json").read_bytes()
        status = git(self.repo, "status", "--porcelain")
        self.migrated()
        self.assertEqual((self.repo / ".agentkit.json").read_bytes(), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), status)
        self.assertEqual(sorted(p.name for p in self.repo.iterdir() if p.name != ".git"), [".agentkit.json", "README.md"])

    def test_the_migrated_config_runs_the_same_commands(self):
        self.cfg(self.CUSTOM)

        def rows():
            rc, out, err = self.run_v("--detect")
            self.assertEqual(rc, 0, err)
            return [tuple(line.split()[:1]) + (line[11:51].strip(),) for line in out.splitlines()], err

        old_rows, old_err = rows()
        self.assertRegex(old_err, r"WARN \d+ deprecated keys")
        migrated = self.migrated()
        self.cfg(migrated)
        new_rows, new_err = rows()
        self.assertEqual(new_rows, old_rows)
        self.assertNotIn("WARN", new_err, "the migrated block has no deprecated keys")


class CommonDirTests(VerifyCase):
    def test_git_common_dir_is_the_same_in_every_worktree(self):
        main = akcore.git_common_dir(self.repo)
        self.assertEqual(Path(os.path.realpath(main)), Path(os.path.realpath(self.repo / ".git")))
        wt = self.tmp / (self.repo.name + "-wt")
        git(self.repo, "worktree", "add", "-q", "-b", "other", str(wt))
        self.assertEqual(Path(os.path.realpath(akcore.git_common_dir(wt))), Path(os.path.realpath(main)))
        self.assertIsNone(akcore.git_common_dir(self.tmp))


class AkcoreTests(unittest.TestCase):
    def test_slug_matches_notes_py(self):
        self.assertEqual(akcore.slug("feat/x"), "feat--x")
        self.assertEqual(akcore.slug("-a b/c!-"), "a-b--c")

    def test_as_list_accepts_arrays_and_separated_strings(self):
        self.assertEqual(akcore.as_list(["a", "b"]), ["a", "b"])
        self.assertEqual(akcore.as_list("lint, scope\ntests"), ["lint", "scope", "tests"])
        self.assertEqual(akcore.as_list(None), [])

    def test_is_off(self):
        self.assertTrue(all(akcore.is_off(v) for v in (False, "false", "0", 0, "No", "off")))
        self.assertFalse(any(akcore.is_off(v) for v in (True, "auto", "x")))


if __name__ == "__main__":
    unittest.main()
