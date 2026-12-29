#!/usr/bin/env python3
"""check - every check of the kit, at the same time, with one short result. What CI does step by step.

  check.py                 everything: ruff, unit tests, shell tests, selftest, false-positive sweep, skills, shipped hashes
  check.py guard wave      only the parts whose name contains one of the words (names: check.py --list)
  check.py --list          the names of the parts
  check.py --jobs N        how many run at once (default: 3/4 of the CPUs, 6 at most)

Prints a line per failed part with the end of its output, then the total. Exit: 0 all passed, 1 something failed.
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "scripts"))
import akcore as ak  # noqa: E402

GROUP = 4       # test methods per process: small enough to share the work out, large enough to pay for the start of Python
TAIL = 40       # lines of a failed part
PY = sys.executable
SHARDS = 4      # of a shell test file (helpers.sh reads AK_SHARD)


def parts() -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = [("ruff", ["ruff", "check", "."]), ("skills", [PY, "tools/validate_skills.py"]),
                                       ("fp_sweep", [PY, "tools/fp_sweep.py"])]
    for f in sorted((KIT / "scripts" / "tests").glob("test_*.py")):
        module = f"scripts.tests.{f.stem}"
        for node in ast.parse(f.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef):
                tests = [m.name for m in node.body if isinstance(m, ast.FunctionDef) and m.name.startswith("test")]
                for i in range(0, len(tests), GROUP):
                    out.append((f"{f.stem}.{node.name}.{i // GROUP + 1}", [PY, "-m", "unittest", *(f"{module}.{node.name}.{t}" for t in tests[i:i + GROUP])]))
    bash = ak.find_bash()
    if bash and shutil.which("jq"):
        for f in sorted((KIT / "scripts" / "tests").glob("test_*.sh")):  # each runs one of SHARDS parts of its cases: the slow ones first
            out[:0] = [(f"{f.stem}.{i + 1}", ["env", f"AK_SHARD={i}/{SHARDS}", bash, f.relative_to(KIT).as_posix()]) for i in range(SHARDS)]
    else:
        print("note: the shell tests are left out (they need bash and jq)")
    ids = re.findall(r'^@scenario\("([^"]+)"', (KIT / "tools" / "selftest.py").read_text(encoding="utf-8"), re.M)
    return out + [(f"selftest.{i}", [PY, "tools/selftest.py", "-k", i]) for i in dict.fromkeys(ids)]


def run(part: tuple[str, list[str]]) -> tuple[str, int, str, float]:
    name, argv = part
    start = time.time()
    env = dict(ak.CHILD_ENV)
    if argv[0] == "env":
        key, _, value = argv[1].partition("=")
        env[key], argv = value, argv[2:]
    p = subprocess.run(argv, cwd=KIT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    return name, p.returncode, p.stdout.decode("utf-8", "replace"), time.time() - start


def main() -> int:
    ak.utf8_stdio()
    ap = argparse.ArgumentParser(prog="check", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("words", nargs="*")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--jobs", type=int, default=min(6, max(1, (os.cpu_count() or 2) * 3 // 4)))
    a = ap.parse_args()
    todo = [p for p in parts() if not a.words or any(w in p[0] for w in a.words)]
    if a.list or not todo:
        print("\n".join(name for name, _ in todo) or f"no part matches {a.words}")
        return 0 if todo else 1
    before = subprocess.run(["git", "status", "--porcelain"], cwd=KIT, capture_output=True, text=True).stdout
    start, failed, slow, tests = time.time(), [], [], 0
    with ThreadPoolExecutor(max(1, a.jobs)) as pool:
        for name, rc, out, took in pool.map(run, todo):
            m = re.search(r"^Ran (\d+) tests?", out, re.M)
            tests += int(m[1]) if m else 0
            slow.append((took, name))
            if rc:
                failed.append(name)
                print(f"--- FAIL {name} (exit {rc})", *out.rstrip().splitlines()[-TAIL:], sep="\n")
    after = subprocess.run(["git", "status", "--porcelain"], cwd=KIT, capture_output=True, text=True).stdout
    if after != before:  # a test that writes into the repository would be committed with the next change
        failed.append("clean tree")
        print("--- FAIL clean tree: the checks changed files of the repository", after, sep="\n")
    print(f"{'FAIL' if failed else 'PASS'}: {len(todo)} parts ({tests} unit tests), {len(failed)} failed, {time.time() - start:.0f} s; "
          f"slowest: {', '.join(f'{n} {t:.0f} s' for t, n in sorted(slow, reverse=True)[:3])}")
    if failed:
        print("failed: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
