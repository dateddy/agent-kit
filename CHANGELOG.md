# Changelog

Notable changes to agent-kit, newest first. Versions follow semver 0.x (`VERSION`); the section before 0.3 predates versioning.
Links point at the section that documents the feature ([README.md](README.md) or [docs/reference.md](docs/reference.md)).

## 0.8.0

The kit was attacked on purpose, by its own new procedure: suspected holes were reproduced, kept as tests, and closed. Commits on a task branch are free; whatever changes `main` is your decision.

**Added**
- Skill `attack` (`/attack`): try to break finished work, keep every hole as a failing test, fix the cause, go again ([attack](docs/reference.md#attack)). `AGENTS.md` asks for a short form of it before a task is reported as done.
- `/auto`: the reviewer now tries to break the branch and reproduces what it finds. The test of a finding is written before the fix; a second `wv review` shows only the fixes.
- `vf` fails when a test that a finished step names under `Tests:` does not exist.
- `wt new <branch>` and `wt done <branch>` (`worktree.py`): a folder and a branch per task that has the guard hooks, and a clean-up after the merge that refuses to lose anything ([worktrees](docs/reference.md#worktrees)).
- `vf --since <commit>`, config `fs.ask_write`, approval form `merge:<branch>`.
- `AGENTS.md` and `CLAUDE.md` for work on the kit itself, and `tools/check.py`, which runs all of its checks at the same time.

**Changed**
- Merging into a protected branch asks, also with `--no-ff` (it used to pass); approve it in advance with `merge:main`. The other ways to move such a branch ask too: cherry-pick, revert, rebase, reset, `branch -f`, `update-ref`, `fetch . x:main`, `gh pr merge`. `git.protected_commit: "allow"` switches these questions off.
- Subagents may commit on a task branch. While several share the tree they have to name their files.
- `git worktree remove` asks when files that git ignores, such as data or `.env`, are only in that worktree. Git deletes them without a word.
- The agent asks before it changes the guards' own files and settings, or writes in `.git/`.
- The committed notes are scanned for secrets; before, `notes/` was left out.
- `pl check` blocks `Files: .` and paths outside the repository.

**Fixed**
- `vf` forgot a weakened test as soon as it was committed, and the push never saw one. Test changes in earlier commits of the branch are now listed, and `wv done` judges what subagents committed. Tests renamed so that they never run, moved test files, `SkipTest`, `importorskip`, `--deselect` and `.only` count too. A user's `diff.noprefix` or a `-diff` attribute hid everything.
- The secret scan missed `OPENAI_API_KEY = "…"`, keys in JSON, encrypted private keys, GitHub fine-grained, GitLab, Stripe and npm tokens, every file with a non-ASCII name, everything under `diff.noprefix`, and a large file that was deleted after `git add`.
- Guard: commands behind `timeout`, `nice`, `xargs`, a line continuation, a here-string, `echo … | bash` or a git alias were not judged. `rm -rf .git`, `find -delete`, `git checkout <changed file>`, `cat .en*` and `git show HEAD:.env` passed. So did `vf; git commit`, which commits whatever the verdict is.
- Guard: `vf || true` and `vf; echo done` passed, so a failed check looked like success. They are blocked now, in PowerShell too; `vf || echo FAIL` and `vf; echo "exit $?"` pass.
- Guard: `git switch @{-1}` was not recognised as a switch back, and after `git switch -` or `git checkout <branch>` the branch was looked up in the directory the guard ran in, not in the repository of the command, so a commit on `main` could pass.
- Guard: `git switch feat/x && git switch - && git commit` on `main` passed, because `-` was looked up in the history from before the command.
- An option such as `push:main - no` under the header `Approvals` recorded an approval.
- `./a.py` and `a.py` counted as two files, so two subagents could get the same one. A plan changed during a wave kept the old steps running.
- A crash of the guard let the command through; now it asks. A config with a BOM or a block of the wrong type no longer switches settings off or stops `nt` and the git hooks.
- `rmap --zone` did not see `from src.x import y` when `src/` is a package itself, so `vf --affected` left out the tests of the importers and could pass on a change that breaks them.
- `rmap`, `run` and `nt` print paths with forward slashes on Windows: Git Bash drops the backslashes of a pasted path. Two `run`s in the same second no longer write one log.
- An upgrade refreshes a `CLAUDE.md` nobody edited, and says so when an edited one lacks the new commands.
- `/auto`: fixes made after the second review were never reviewed. They now get one confirming review, whose findings go into the report and not into new steps; `wv finish` names the commits no review has seen ([auto runs](docs/reference.md#auto-runs)).
- `AGENTS.md` told the agent to wait for your yes on every exit 2, the skill `auto` did not. `AGENTS.md` now names the one exception: `wv done --tests-ok` in an auto run, when the step's Contract asked for the test change before the subagent started. The report lists every changed test; before, it stopped at 10 without a word.
- `wv next`, `wv done` and the task note name the step that is really next, instead of always `wv review`.
- `wv finish` names an approval for a merge or a push that you gave in this session, instead of always saying that you have to ask for it.
- `wv show` works before `pl apply`. After `wv finish` the task note no longer sends the next session back to the review.
- `ruff check .` in a project no longer reports (and with `--fix` rewrites) the files of the kit: 119 findings in a small project.
- `pl check` WARNs when the branch starts from another one that is not merged, and gives the `Base:` line. Before, `/auto` found that out after the first wave, and `wv done` sent the work back to a subagent that had done nothing wrong.
- Branches whose names differ only by accents, such as `feat/tìm` and `feat/tím`, shared one note and one plan. A name with letters outside ASCII now gets a short hash in its file names ([keeping-notes](docs/reference.md#keeping-notes)); ASCII names keep their files.
- Text with line breaks could forge an entry in `decisions.md` or tick a step. `nt` writes LF on Windows.

**Migration:** run `install.py` with your usual flags and restart Claude Code. Two things may stop you that did not before: a plan whose `Tests:` name tests nobody wrote, and a commit with a key in `notes/`. If a branch with an accented name is open, its note and plan are not found under the new file name: `nt task --goal "…"` on the branch prints the new name; move the content of the old `.md` there and rename the old `.plan.md` to match. Check whose content it is first, since two branches may have written to the same file.

## 0.7.0

One request for a large task, one round of questions, then the work runs by itself: [auto runs](docs/reference.md#auto-runs). The guards and the Stop hook interrupt much less, and the main session carries much less text.

**Added**
- `/auto <large task>` (skill `auto`) and three subagents, `ak-planner`, `ak-implementer` and `ak-reviewer`, in `.claude/agents/`. The installer keeps a subagent you edited (WARN; `--force` replaces it).
- `scripts/wave.py` (`wv`): runs the steps of a plan in waves. Independent steps go at the same time, dependent ones in order; each wave is checked, committed one commit per step, and ticked. After three failed checks of a wave the user is asked.
- Plan fields `Needs:`, `Agent:`, `Commit:` (per step), `Assumptions:` and `Approvals:` (head). Plans without them work as before.
- Approvals in advance: accepting a plan with `Approvals: push:main`, or picking an option under the question header `Approvals`, lets the guards pass that action for this session.
- `guard.py stats` and `.agentkit/logs/guard.jsonl`: what the guards asked and blocked.
- `--guards` sets `bashOutputMaxChars` (12000) and `autoCompactWindow` (200000) in the Claude Code settings file when neither you nor the project has set them.
- Config: `waves.max_parallel`, `waves.check`, `guards.subagent_ask`.

**Changed**
- Guard: it follows shell variables, `$TEMP`, `$(mktemp)`, `for` loops and heredocs instead of asking about each. Writing Claude Code's own plans and memory passes. Replaying 2,533 commands of a real project: 218 -> 42 questions, 37 -> 12 blocks; every command that newly passes was looked at.
- Guard: `vf | tail`, `| tee` and `| cat` at the end of a line pass, because the verdict is the last line. `vf | head`, `vf | grep` and `vf | tail && git commit` are still blocked.
- Guard: a question raised inside a subagent is refused and listed at the end of the run instead of stopping it (`guards.subagent_ask: "ask"` for the old way).
- Stop hook: silent while subagents work and when nothing changed since its last PASS; it blocks once per finding; it accepts the files of every step of the plan, not only up to the active one. `vf` on the command line is as strict as before.
- `pl apply` keeps the tick of a step whose text did not change, also when its number did.
- The scope check no longer reports Python caches or the kit's own files in `.claude/`.
- `guard.py` is installed without `--guards` too: `plan.py`, `verify.py` and `wave.py` use it. Without `--guards` no hook calls it.
- `--user` skips the `auto` skill, which needs a project install.

**Migration:** run `install.py` with your usual flags and restart Claude Code. The rules in `AGENTS.md` are regenerated above the marker; `CLAUDE.md` is yours, so copy the `/auto` line from `templates/CLAUDE.md` if you want it.

## 0.6.0

Five skills become two. What a script or hook enforces no longer has a skill repeating it; plan mode replaces the planning skill. Always-loaded text (skill descriptions + `AGENTS.md`): about 1450 -> 1420 tokens. The bigger saving is per task: the bodies of `writing-plans` and `verifying-changes` (about 1400 tokens) are no longer loaded.

**Removed**
- `writing-plans` (skill and `decision-tree.md`) and the `/task` command. The rules for asking and planning are in `AGENTS.md`; plan mode is the interface; `plan.py` moved to `scripts/`.
- `verifying-changes` and its engine. `vf` is now `scripts/verify.py`, the engine the `Stop` hook and `pre-push` already use.
- `economizing-context` (skill only). `run.py` and `repomap.py` moved to `scripts/`; the rules were already in `AGENTS.md`.
- `dbg.py`, the bug journal, and the `debug` config block. The root cause goes in the fix commit's body (`Cause: …`). `notes/debug.jsonl` is left as it is.
- `plan-step.sh` and `plan.py field` (`verify.py` imports the parser). `pl check` no longer reads the `## 1.` / Do / Done format or `Mode:`, and no longer limits the length of a step.

**Added**
- `plan-hook.sh` (`--guards`, Claude Code): `pl check` runs on the plan before the user is asked to accept it, and the accepted plan is saved for `pl apply`. A plan without steps needs a `Lite: <reason>` line.
- `pl apply` refuses a protected branch when it takes the saved plan.
- Guard: a recursive delete inside the repo asks first when the directory holds files git cannot bring back (an ignored `data/`, uncommitted work). Follows `guards.destructive`.
- `verify.py` gained what only the old `vf` had: the `unittest` fallback when pytest is missing or broken, `NOTHING VERIFIED (exit 2)` when no lint, typecheck or test command ran (CLI only; hooks and `pre-push` do not block on it), and the `(affected only)` tag.

**Changed**
- `verify.py`: under `auto`, "pytest collected no tests" is a SKIP (it was a FAIL), and a missing `pytest-cov` runs the tests without coverage (it was a FAIL). `verify.tests: true` keeps both strict.
- `README.md` is an installation guide now; the details moved to `docs/reference.md`.
- `vf` used to run ruff only when the project configured it; it now runs ruff whenever it is installed, including `ruff format --check`. Set `verify.lint` and `verify.format` to `false` in a project that does not use ruff.
- `pl check` looks for `TODO` and placeholders in the plan's fields only, not in the prose around them.
- `pl check` no longer blocks a file that an earlier step marks `(new)`, a file the branch itself deleted (so `pl apply` can run again), a generic such as `Map<string, number>`, or a step whose code block has a `# comment` line.
- `vf`: a passing verdict names the stages that should have run but could not, e.g. `VERDICT: PASS (exit 0) - NOT CHECKED: diff-cover (reason above; tell the user)`. Exit codes are unchanged. Before, a missing tool showed only in the stage's own row, and not at all for `format` and `typecheck`.
- `vf`: in a repository without Python files the ruff stage is a SKIP, not a PASS, so it no longer hides `NOTHING VERIFIED`.
- The `.gitignore` rules for what `vf` writes (`.coverage`, `.agentkit/coverage.xml`, `.agentkit/scripts/__pycache__/`) are added by every install, not only with `--guards`.
- `plan.py`, `verify.py`, `run.py`, `repomap.py` and `akcore.py` are installed to `.agentkit/scripts/` by every install, not only with `--guards`. Commit that folder.

**Fixed** (found by running three tasks in a fresh repo and upgrading a clone of a real project on Windows)
- `diff-cover`: a changed Python file that no test imports is missing from the coverage report, so it passed unseen. It now counts as uncovered. New files that are not committed yet are measured too.
- `vf` found ruff, pytest and diff-cover only on `PATH`; it now also looks where `pip install --user` puts them. A user's own `--cov=…` in `pytest_args` is no longer overridden, and `--detect` recognises `python -m pytest`.
- Guards ran for the Bash tool only, so the same command through the PowerShell tool was not checked. The hook now matches both; `install.py --guards` updates the matcher of an existing install.
- Guard: `cd <other repo> && git commit` was judged by the branch of the first repository. Reading `core.hooksPath` is no longer blocked.
- Scope: a plan can name its `Base:` branch; without it, a FAIL on a stacked branch says what to add.
- `ruff-fix.sh` deleted an import whose use came with the next edit, and sorted imports as third-party while the project module did not exist yet.
- `ruff-fix.sh` did nothing, without a word, in a project whose `verify.lint` is its own ruff command (`uv run ruff check .`); with `ruff_cmd` set it now runs. It no longer formats when `verify.format` is `false`.
- `diff-cover` names a module no test imports on a passing row too: tested lines elsewhere in a big branch can keep the total above `fail_under`.
- `nt`: plan files were listed as task notes, and `nt sync` closed a branch that had no commit yet.
- Installer: without symlinks (Windows) the copies in `.claude/skills/` were never updated, so Claude Code kept loading the old skills. An untouched copy is refreshed; an edited one is kept with a WARN (exit 2).
- Installer: a NOTE when `CLAUDE.md` still tells the agent to use a command or skill that is gone.
- Installer: a removed skill installed from a commit between two releases was reported as modified.
- Test suites no longer pick up a git repository above their temp folder.

**Migration (0.5.0 -> 0.6.0)**: run `install.py` again with the flags you used before, then commit `.agentkit/scripts`.
- A running task goes on: its plan, task note and decisions stay where they are. A plan still in the old `## 1.` format must be rewritten as `### Step 1:`.
- Removed skills, `/task` and `plan-step.sh` are deleted when unmodified; an edited copy is kept with a WARN. Rules of your own that call `dbg` get a WARN; `pl`, `vf`, `run` and `rmap` keep working.

## 0.5.0

The kit gets smaller. Two optional skills and the git skill are gone, grilling moves inside `writing-plans`, `debugging-systematically` becomes core, and `notes/knowledge.md` is new. The verify engine is unchanged (next release). Skill descriptions that are always loaded: 888 -> 469 tokens (`validate_skills.py` prints both); `README.md` 857 -> 480 lines.

**Removed**
- `crafting-prompts` and `tracking-experiments` (skills, short names `pk` and `ex`, the `prompts` and `experiments` config blocks, their README sections and tests). Your own `experiments/` and `prompts/` data is never touched.
- `managing-git`. The git workflow is the `commit-commands@claude-plugins-official` plugin (`/commit`, `/commit-push-pr`, `/clean_gone`). `gitkit.py` keeps only `scan --staged` (pre-commit) and `lint-msg` (commit-msg), now at `scripts/gitkit.py` and installed to `.agentkit/scripts/gitkit.py`. `diff`, `branch-name`, `preflight` and the `git.branch_pattern`, `git.branch_types`, `git.diff_ignore` keys are gone; `git.protected_branches` and `git.protected_commit` stay (the guards read them).
- `grilling-designs` and the `/grill` command: the interview is now part of the `writing-plans` Frame and always runs.
- The `--with` flag (exits 1, "removed in 0.5.0") and the `<!--if:skill-->` conditionals in `AGENTS.md` and `CLAUDE.md`.
- `Mode:` in plan steps is no longer required; `pl check` only WARNs "Mode is ignored".

**Added**
- `writing-plans` Frame: loads context in proportion to the task, sorts unclear points (look up / assume / must ask), a small branch for every task, an architecture branch for listed areas (`reference/decision-tree.md`), rounds of at most 5 questions, `nt decide` at once. Lite path: stop only for must-ask points; assumptions go in the commit body under `Assumptions:` (`lint-msg` accepts the block). `SKILL.md` is 38 lines.
- `plan.py field NAME [--cumulative] [--step N]`: the parser behind `scripts/plan-step.sh`, which is now a wrapper (no `jq`). Output, stderr and exit codes match the 0.4.0 script on 140 compared cases (selftest PF1).
- `notes/knowledge.md` (created by the installer, header only): repo and environment facts, one line each; `nt brief` prints them and WARNs above `notes.max_knowledge_facts` (20); `AGENTS.md` says when to add a line.
- Guard: `git branch -D` is allowed when every operand is a local branch whose upstream `git branch -vv` shows as gone (never a protected branch, never `-r`, not under `guards.destructive=block`).
- Installer: enables the plugin in the settings file next to the hooks (`enabledPlugins`; `--team` for the shared file) and prints `claude plugin install commit-commands@claude-plugins-official --scope project`. `--team` no longer requires `--guards`.
- `tools/gen_shipped_hashes.py` and `tools/shipped_hashes.json` (what the installer compares removed skills against); `validate_skills.py` prints the description-token total now and at `v0.4.0`.
- `debugging-systematically` is core (AGENTS.md rule 6 is unconditional). `dbg.py` is unchanged.

**Migration (0.4.0 -> 0.5.0)**: pull the kit and run `install.py` again; add `--git-hooks` if you use the git hooks.
- Removed skills and `grill.md` are deleted when every file matches a shipped version (CRLF-insensitive). An edited copy, or one whose short name (`ex`, `pk`, `gk`) or skill name your own rules in `AGENTS.md` still use, is kept with a WARN and the installer exits 2.
- Git hooks: a 0.4.0 hook calls `.agentkit/skills/managing-git/scripts/gitkit.py`. `install.py --git-hooks` rewrites the kit's block to `.agentkit/scripts/gitkit.py` in place (one block, your lines kept). Until then the removed skill leaves a small shim at the old path, so the hook fails every commit with "run install.py again" instead of skipping the check, and the installer WARNs. A hook whose `gitkit.py` is missing fails the same way. If you switch to a branch that predates `.agentkit/scripts/gitkit.py`, run `--git-hooks` again or `--uninstall-git-hooks`.
- `notes/knowledge.md` is created if missing. `--with …` in scripts or bench `meta.json` files must be dropped. `scan` no longer skips `experiments/runs.jsonl` and `prompts/runs/`.
- Plans keep working; a `Mode:` line now WARNs. A downstream `AGENTS.md` that still says `ex run` in its project section keeps working: the experiments skill stays until you remove it.

## v0.4.0

Behaviour change, hence `VERSION` 0.4.0: the guards block and ask in more places. A repo that relied on the old behaviour can set `guards.destructive` and `fs.outside_repo_write` to `allow`, or `fs.deny_read` to `[]` ([rules](docs/reference.md#guard-rules)).

**Added (guards)**
- `guard.py bash` rules: **BLOCK** `--no-verify` and `commit -n`, `git -c core.hooksPath=…`, `git config … core.hooksPath`, force push (`-f`, `--force`, `--force-with-lease`, `--force-if-includes`, `+refspec`) to a protected branch, and `verify.py`/`vf`/`verify.sh` piped (`|`, `|&`) into another command. **Ask** (`guards.destructive`: ask | block | allow) on `reset --hard|--merge|--keep`, `branch -D`, `clean -f`, `stash drop|clear`, `checkout -- <path>`, `restore` without `--staged`, `push --delete`, `filter-branch`, `filter-repo`, `update-ref -d`, `reflog expire`, `gc --prune=now` and a force push to an unprotected branch.
- Writes outside the repo: `guard.py edit` / `scripts/guard-fs.sh` (new `PreToolUse` hook for `Edit|Write|MultiEdit|NotebookEdit`) and the same check in `guard.py bash` for `rm`, `rmdir`, `mv`, `cp`, `ln`, `touch`, `mkdir`, `chmod`, `chown`, `truncate`, `tee`, `dd of=`, `install`, `sed -i`, `perl -i` and the redirects `>`, `>>`, `2>`, `&>`. Paths are resolved (`~`, `$HOME`, `..`, symlinks even for new files, drive letters, `/c/…`, the hook's `cwd`, literal `cd`); a worktree of the same repo counts as the repo. Settings: `fs.outside_repo_write`, `fs.allow_write`. An unresolved variable in the target of `rm`/`mv`/`truncate`/`dd`/`sed -i`/`perl -i`/`>` asks.
- `fs.deny_read` / `fs.allow_read`: a Bash word that names a protected file (`cat ~/.ssh/id_rsa`) is blocked; `install.py --guards` adds matching `Read(...)` rules to `permissions.deny` (merged, idempotent). Claude Code applies a Read deny rule to Grep and Glob best effort; see the README for the syntax limits.
- `AGENTKIT_HEADLESS=1`: every ask becomes a block.
- `guard.py`: `lex()` with operator and redirect kinds (`2>&1` is no longer split on `&`), `seg_ops()`.
- `scripts/py.sh`: the single interpreter finder; `guard-git.sh`, `guard-fs.sh` and the git hooks written by `install.py` use it, so the hooks no longer pick the Microsoft Store `python3` stub.
- `tools/fp_sweep.py`: runs every shell command of the README, templates and skills through the guard (CI step; must report BLOCK=0), and `--perf`.
- Tests: `test_guard_py.py` tables for every rule and for path resolution, selftest G7, wrapper and hook-block tests.

**Changed (guards)**
- `test_guard_git.sh`: two expectations moved from ask to BLOCK (`git push origin +main` and `git push --force origin main` from a feature branch).
- `install.py --guards` copies `py.sh` and `guard-fs.sh`; re-running it on an older install adds the new hook once. `templates/AGENTS.md` says the destructive-command rule is enforced and asks for the absolute path before a write outside the repo.
- `scripts/pre-push`: the unused local-ref field is read into `_` (the SC2034 `disable` is gone).

**Added**
- A `lint` CI job (Ubuntu): `shellcheck --severity=warning` on `scripts/*.sh`, `scripts/pre-push` and `scripts/tests/*.sh`, and `ruff check tools skills`. The workflow now declares `permissions: contents: read`.
- `ruff.toml`: rules `E`, `F`, `W`, line length 180 (the longest existing line is 179). Compact style (`E702`, `E741`, `E731`) is ignored on purpose; `ruff format` is not used here (FAILURES.md 2026-11-07).
- `CHANGELOG.md`: the changelog moved out of the README.
- `scripts/guard.py` (Python standard library, 3.9+): the logic of `guard-git.sh` ported one to one (quote-aware tokenizer, `bash -c`/`eval` up to three levels, `git -C`, switch/checkout tracking, merge/commit/push rules, `.agentkit.json` reading with the same defaults). Entry point `guard.py bash [COMMAND...]`; without arguments it reads the Claude Code hook JSON from stdin. `scripts/tests/test_guard_py.py` (unittest) covers it and runs in CI on every OS and Python version.

**Changed**
- `guard-git.sh` is now a thin wrapper that runs `guard.py`; same name, so hooks installed by `install.py --guards` and `templates/claude-hooks.json` keep working. Behaviour is unchanged: same exit codes, same messages, stdout carries only the "ask" JSON. The wrapper looks for `python3`, `python`, then `py -3` with `command -v` and skips the Microsoft Store `python3` stub (`*/WindowsApps/*`). With no python it fails like a missing `jq` did: stderr message, exit 2 in hook mode, 1 in argument mode.
- `guard-git.sh` no longer needs `jq`. **`jq` is still required by the installer**: `verify.sh`, `pre-push` and `plan-step.sh` (and `lib.sh`, which they source) read `.agentkit.json` with it, so `install.py --guards` keeps refusing to run without it. The guards now also need Python 3.9+.
- `install.py --guards` copies `guard.py` to `.agentkit/scripts/`; the existing `.agentkit/scripts/** text eol=lf` rule in `.gitattributes` covers it. The lint job also runs `ruff check scripts`.
- Lint findings fixed in selftest, `exp.py` and `gitkit.py` (unused import and variable, duplicate imports, four scenario functions that shadowed others); intentional `shellcheck` findings carry a `disable` with a reason.
- The unversioned "v3" changelog is now the historical section "pre-0.3 (internal v3)".

## v0.3.2

**Fixed**
- `verify.sh --hook` no longer loops the Stop hook while the agent waits for the user. It reads `stop_hook_active` from the hook input and never exits 2 when it is true (summary still printed, exit 0). A plan that is saved but not applied (no task note) is `SKIP` in hook mode instead of `FAIL`; the plain CLI and `--push` are unchanged ([hook mode](docs/reference.md#verify-hook-mode), FAILURES.md 2026-11-07).

## v0.3.1

**Added**
- `verify.sh --stages <list>` and `--push`; `guards.hook_stages` (Stop hook) and `guards.push_stages` (`pre-push`) pick which stages each caller runs, e.g. lint + scope on every turn, tests + diff-cover before a push. Unknown names fail.
- `install.py --guards` checks that bash finds `jq` before writing anything, and exits 1 with install hints if not. `jq` is documented as a prerequisite in [Install](README.md#1-requirements).

**Fixed**
- The installer writes `.agentkit/scripts/** text eol=lf` to `.gitattributes`: with `core.autocrlf=true` git checked the scripts out with CRLF and bash failed on them.
- `ruff-fix.sh` no longer formats `.py` files outside the repository it is installed in (it reformatted another project's file with ruff defaults).

## v0.3.0

The kit's first versioned release (`VERSION`); it follows the unversioned "v3" below.

**Added**
- `scripts/` guards: `guard-git.sh`, `verify.sh`, `pre-push`, `plan-step.sh`, `ruff-fix.sh`, `lib.sh`, and `test-kit.sh` with bash tests ([Guards](docs/reference.md#guards)).
- `install.py --guards [--team]` (scripts, Claude Code hooks merge, `pre-push` block, `merge.ff` prompt); `--uninstall-git-hooks` also removes the `pre-push` block.
- `FAILURES.md` and the failure-log rule in `AGENTS.md`; the installer creates a header-only `FAILURES.md` in your repo.
- `guards` section in `.agentkit.example.json`; `templates/claude-hooks.json`.
- managing-git: mandatory pre-merge history check (`git log --first-parent --merges -5 <target> --oneline`).

**Changed**
- Plan steps are `### Step N:` with `Mode`, `Files`, `Contract`, `Tests`, `Out of scope` (and optional `Verify`). `plan.py` reads both formats; `pl check` WARNs on the old one (exit 2), so scripts that expected exit 0 for an old-format plan need the new format.

## pre-0.3 (internal v3)

**Fixed (Windows field test)** — most of this landed in the v2 branch and is covered by the selftest:
- Every script switches stdout/stderr to UTF-8 (`errors="replace"`); `validate_skills.py` fails a script that does not. Child processes are decoded as UTF-8 and given `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8`.
- `verify.py` finds `tests/`, `test/` or root `test_*.py` without any config file, probes `python -m pytest --version`, falls back to `unittest discover`, and prints verdicts with their exit code (`PASS (exit 0)`, `NOTHING VERIFIED (exit 2)`, …).
- `gk scan` and `gk diff` ignore kit-managed paths; the false "mixed categories" WARN is gone with `suggest`.
- Clarifying questions: one thing each, a recommended default, at most 3.

**Changed (breaking)** — re-run `install.py` on each project to migrate:
- `starting-tasks` is merged into `writing-plans` (Frame phase and lite path). The installer removes the old skill and rewrites `.claude/commands/task.md`.
- `gitkit.py suggest`, `snapshot` and `stashes` are removed; use `git status -sb`, `git log --oneline -5`, `git stash list`.
- The default install is the five core skills; `tracking-experiments`, `crafting-prompts`, `grilling-designs` and `debugging-systematically` need `--with experiments,prompts,grill,debug`. A re-run keeps optional skills that are already installed.
- `AGENTS.md` is generated from the installed skills.

**Added**
- `install.py --git-hooks` / `--uninstall-git-hooks` (see [Git hooks](docs/reference.md#git-hooks)); `lint-msg` accepts `fixup!`, `squash!`, `amend!` and ignores the `git commit -v` scissors section.
- `tools/selftest.py` (35 scenarios, `--cp1252`) and GitHub Actions CI on 3 OSes × Python 3.9 / 3.13.
- `tools/bench/` benchmark harness with a fake `claude` for tests ([Benchmark](docs/reference.md#benchmark)).
