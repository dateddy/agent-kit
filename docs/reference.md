# agent-kit reference

Details for people who already installed the kit. Installation, upgrade and troubleshooting: [README.md](../README.md).

- [Conventions](#conventions)
- [The parts](#the-parts): [plans](#plans) · [auto runs](#auto-runs) · [worktrees](#worktrees) · [keeping-notes](#keeping-notes) · [verify](#verify) · [debugging-systematically](#debugging-systematically) · [run and rmap](#run-and-rmap)
- [Side questions](#side-questions)
- [Configuration](#configuration)
- [Other agents](#other-agents)
- [Git hooks](#git-hooks)
- [Guards](#guards): [rules](#guard-rules) · [stages](#verify-stages) · [hook mode](#verify-hook-mode) · [known limits](#known-limits)
- [Adding a skill](#adding-a-skill)
- [Testing the kit](#testing-the-kit)
- [Benchmark](#benchmark)

## Conventions

**Exit codes (every script):** `0` OK → continue · `2` WARN → show you the warning and the next command, continue only after your explicit yes (one exception: [`wv done --tests-ok`](#auto-runs) in an auto run) · `1` BLOCK → stop, fix the cause, re-run, never bypass.

| You type | Mode |
|---|---|
| `? why is the reranker slow` | Question mode: read-only. No edits, commits or note updates |
| `add caching to the reranker` | Task mode |
| Something ambiguous | Treated as a question; the agent offers to do it |

| Path | Content | In git? |
|---|---|---|
| `notes/tasks/<branch>.md` | Task note: goal, plan checklist, next step, log | No (personal) |
| `notes/tasks/<branch>.plan.md` | The accepted plan | No |
| `notes/decisions.md` | Append-only decision log | Yes |
| `notes/knowledge.md` | Repo and environment facts, one line each | Yes |
| `FAILURES.md` | Agent mistakes you corrected, with the control that prevents each | Yes |
| `.agentkit/logs/` | Full command/test/run logs | No |

## The parts

Short names used below: `nt` = `python .agentkit/skills/keeping-notes/scripts/notes.py`; the others are in `.agentkit/scripts/`:
`pl` plan.py · `wv` wave.py · `wt` worktree.py · `vf` verify.py · `run` run.py · `rmap` repomap.py. You rarely type these yourself; the agent runs them.

### plans

**What it does:** plan mode is the interface, the plan file is the contract. The rules for asking and planning are ~15 lines in `AGENTS.md`; `plan.py` checks the result, so the plan is something a cheaper model can execute without exploring the repo or making design decisions.

**In Claude Code with `--guards`** `plan-hook.sh` runs on the `ExitPlanMode` tool: *before* you are asked to accept, a plan that `pl check` BLOCKs goes back to the agent with the reasons, WARNs are shown to you, and a plan without steps passes only with a `Lite: <reason>` line; *after* you accept, the plan is kept in `.agentkit/state/accepted-plan.md` until `pl apply` on the task branch takes it. `pl apply` refuses a protected branch. Other agents save the plan to `pl path` and run `pl apply` themselves, as `AGENTS.md` says.

**Plan format** (`pl template`):

```
# Plan: <one-line outcome>
Constraints: …
Done when: …
Out of scope: …
Decisions: D-3a7f, D-91c2          (optional, from nt decide)

### Step 1: <step title>
- Files: src/retrieval/bm25.py (new), tests/test_bm25.py (new)
- Contract: BM25Index(docs).search(query, k) -> list[str] using rank_bm25.BM25Okapi
- Tests: test_search_rare_term, test_search_empty_query
- Out of scope: src/retrieval/hybrid.py
- Verify: python -m pytest tests/test_bm25.py -q        (optional)
- Needs: none                      (optional; `none` or step numbers. Without it: every earlier step)
- Agent: haiku                     (optional; the model of the subagent: haiku, sonnet, opus, fable, inherit)
- Commit: feat(search): add BM25   (optional; the commit subject of an auto run)
```

Names under `Tests:` are a promise: once the step is done, `vf` fails for each `test_…` that is in no file of the repository. A test that a later step names too is due with that step; prose is not checked.

The head may also have `Assumptions:` and `Approvals:` ([approvals](#approvals)).

Other headings and prose may surround the contract; only the fields are checked.

| `pl check` rule | Result |
|---|---|
| Every step has Files, Contract, Tests, Out of scope | BLOCK if missing |
| Every listed file exists, is marked `(new)` in this or an earlier step, or was deleted on this branch | BLOCK otherwise (no hallucinated paths) |
| No `TODO`, `TBD`, `???`, `<placeholder text>`; steps numbered 1..N | BLOCK |
| `Files:` names the whole repository (`.`, `**`) or a path outside it | BLOCK: the scope check would check nothing |
| `Decisions:` id not in `notes/decisions.md` | BLOCK; a superseded id WARNs and names the replacement |
| `Needs:` names a later step, `Agent:` is not a known model, `Commit:` is not a Conventional Commit subject | BLOCK |
| Manual verification, no tests, glob in Files, no `Done when:`, more than 8 steps (20 when the plan uses `Needs:`), a `Base:` that is not a branch or commit, an `Approvals:` entry nobody understands | WARN |

**Stacked branch:** when the branch starts from another task branch that is not merged yet, add `Base: <that branch>` to the head of the plan. The scope check then compares with that branch instead of the main one. `pl check` WARNs when the line is missing.

**Commands:** `pl template` · `pl path` · `pl check` · `pl apply` (load steps into the task note; a step whose text did not change keeps its tick, also at a new number) · `pl step N` (only step N, for the executor). The **active step** is the first unchecked item of the task note's `## Plan` checklist.

### auto runs

**What it does:** takes one large task from a single request to a finished branch. The skill `auto` tells the main session how to coordinate; `wave.py` decides everything a rule can decide, so the main session reads little and spends little.

| Part | Model | Job |
|---|---|---|
| main session | yours; Sonnet is enough | starts subagents, runs `wv`, asks you once. Reads no source files |
| `ak-planner` | Opus | reads the repo, writes the plan, returns decisions and approvals for you |
| `ak-implementer` | Sonnet, or the step's `Agent:` | one step: its tests, then its code. Leaves the check and the commit to `wv done`; may commit its own files by name |
| `ak-reviewer` | Opus | tries to break the branch and reproduces what it finds. Changes nothing in the repository |

**Attack, fix, test.** Each finding of the reviewer becomes a new step of the plan. The test it names is written first and seen to fail, then the cause is fixed; a second review looks only at the fixes. Fixes made after the second review get one confirming review; its findings go into the final report instead of into new steps, so the run always ends. Outside an auto run the skill [`attack`](#attack) does the same.

**Waves.** A step waits for the steps in `Needs:` and for every earlier step that lists one of its files, whatever `Needs:` says. All steps that wait for nothing form a wave, at most `waves.max_parallel`. A plan without `Needs:` is linear: every wave has one step.

| Command | Does |
|---|---|
| `wv show` | Prints the waves, also of a plan that is not applied yet |
| `wv next` | Starts the next wave and prints the subagents to start, each with its prompt. Prints a running wave again. BLOCKs on a protected branch |
| `wv done` | Formats the changed Python files, runs `vf --affected` (the full `vf` for the last wave, or when no test covers the change), makes one commit per step, ticks the steps, starts the next wave |
| `wv done --tests-ok "why"` | The same after `PASS WITH TEST CHANGES`, allowed without asking you only when the Contract of the step asked for the change before its subagent started. The reason and the whole list go into the final report |
| `wv review` | Writes the plan and the whole diff (up to about 100k tokens) to `.agentkit/state/review.md` for the reviewer; after the first time only what changed since the last one (`--all`: everything). The third is the confirming review: it waits until every step is done, and after it `wv review` BLOCKs and points to `wv finish` |
| `wv finish` | Commits, assumptions, notes, the commits no review has seen, and what was put off. Names a `merge:` or `push:` [approval](#approvals) that you gave in this session and that has not expired; without a session id (`CLAUDE_CODE_SESSION_ID`) it counts none. Runs `vf` again if anything changed since the last full run |
| `wv stop` | Gives up the running wave; files and ticks stay |

When a wave fails, nothing is committed. `wv done` names the step it suspects: the first time the same subagent gets the output back, the second time a new one on Opus, the third time you are asked. The steps of a wave share one work tree. While two or more run, git commands that change it for everyone (`stash`, `switch`, `reset`, …) are blocked in subagents, and so is a commit that would take the files of the others (`git add .`, `git commit -a`); `git commit -m "…" -- <own files>` passes. When a step of the plan changes while a wave runs, `wv next` starts it again.

<a id="approvals"></a>**Approvals.** What you allow before the run is not asked again. There are two ways: accept a plan with an `Approvals:` line in plan mode, or pick options in a question with the header `Approvals`. Only an option you picked counts, not text you typed. Forms: `push:<branch>`, `merge:<branch>`, `commit:<branch>`, `git:<command>`, `write:<path>`, `delete:<path>`, with globs. They are valid for this session and 24 hours. They never lift a BLOCK. The agent cannot write the file that holds them.

A question that comes up in a subagent anyway would stop the run until you answer. It is refused instead, and `wv finish` lists it (`guards.subagent_ask`).

**Tokens.** Every turn of a session pays for its whole context again, so the length of the main chat is the main cost. Subagents keep what they read to themselves, their prompts are one line long, and `--guards` sets two limits in the Claude Code settings when you have not: `bashOutputMaxChars` 12000 (longer output goes to a file, a preview stays) and `autoCompactWindow` 200000 (a long chat is summarised earlier). Older Claude Code versions ignore a key they do not know.

### worktrees

**What it does:** gives a task a folder and a branch of its own, so that several Claude Code sessions can work on one repository at the same time. `git worktree add` alone leaves out `.claude/settings.local.json`, where the installer puts the hooks, and then the guards are off without a word.

| Command | Does |
|---|---|
| `wt new <branch>` | Makes `../<repo>-<name>` on a new branch from the base branch (`--from <ref>`: another start, `--path <dir>`: another folder), or on the branch if it exists, here or on `origin`. Copies the uncommitted settings file from the main checkout and names what git left behind (`.env`, data, uncommitted work). Run again, it only adds the settings if they are missing |
| `wt done <branch>` | After the merge, from the main checkout: copies the task notes there, then deletes the folder and the local branch |

`wt new` WARNs when the new folder has an older version of the kit than the main checkout, and names the branch to merge. It BLOCKs when the start does not contain the scripts the hooks call, for example because the branch with the kit is not merged yet. `wt done` BLOCKs when the branch has a commit that is in neither the base branch nor a protected one (local or on `origin`), when something is not committed, when the worktree is locked, and on Windows when a program has the folder open. It WARNs, and removes nothing, when ignored files are only there; caches and folders such as `.venv` and `node_modules` do not count. A branch merged as a squash looks unmerged to git: delete that one yourself.

Open the new folder as a project of its own; a session started in the main checkout keeps using the settings there. The subagents of one `/auto` run share its folder.

### keeping-notes

**What it does:** keeps task state in files instead of chat history, so any session (any agent, any model, after `/compact`, next week) can resume from a short brief.

- `notes/tasks/<branch>.md`: one note per task branch (goal, plan checklist, next action, files, log). Personal, gitignored. `/` becomes `--` in the file name; a branch name with letters outside ASCII also gets a short hash (`feat/tìm` → `feat--t-m-fb42e45e.md`), so that names which differ only by an accent do not share a file.
- `notes/decisions.md`: project-wide, append-only, committed. Ids are `D-3f9a` (4 random hex, so branches never collide). To change a decision add a new one with `--supersedes D-007`.
- `notes/knowledge.md`: committed, one line per fact: `- <fact>; <right way> (verified YYYY-MM-DD: <command or evidence>)`. The agent adds a line after 3 or more tries to find the right way with the environment or a tool, or after you correct a wrong claim about the repo, and says so in one line. Not for bugs (their cause goes in the fix commit), decisions or agent mistakes (`FAILURES.md`).

| Command | Purpose |
|---|---|
| `nt init` | Create the layout (the installer does this) |
| `nt brief [--topic T]` | ~30-line pack: task, plan, next, recent log, uncommitted files, `KNOWLEDGE` facts (WARN "consider scoped format" above `notes.max_knowledge_facts`, default 20; exit stays 0), relevant decisions |
| `nt task --goal "…" --plan "…" --plan "…"` · `nt task --check 2 --done "…" --next "…"` · `nt task --status blocked --next "…"` | Create the note · record step progress · mark blocked |
| `nt decide --topic retrieval --text "…" --why "…" [--supersedes D-003]` | Record a decision (≤10 lines / 600 chars, enforced) |
| `nt show --topic T` · `--id D-007` · `--all` | Read decisions (active ones by default) |
| `nt tasks [--all]` · `nt close [--status abandoned]` · `nt sync` | List · close · auto-close tasks whose branch was merged or deleted |

### verify

**What it does:** stops the agent from saying "done" without evidence. `vf` runs the project's checks and prints one verdict with only the failing lines. It is the same engine as the `Stop` hook and `pre-push` (`verify.sh` is a wrapper around it).

```
lint        PASS
tests       FAIL
integrity   PASS
diff-cover  SKIP  needs passing tests
scope       PASS
--- tests
FAILED tests/test_hybrid.py::test_merge - AssertionError: expected fallback doc
VERDICT: FAIL (exit 1) - fix the failing stage above and re-run verify.py
```

The verdict line carries its exit code (`PASS (exit 0)`, `FAIL (exit 1)`, `NOTHING VERIFIED (exit 2)`, `PASS WITH TEST CHANGES (exit 2)`) because agents lose exit codes through pipes. `vf | tail` keeps the verdict and is allowed; other pipes, and `vf | tail && …`, are blocked by the guards. A passing verdict also names each stage that should have run but could not (a missing tool, no coverage report, no tests collected): `VERDICT: PASS (exit 0) - NOT CHECKED: diff-cover (reason above; tell the user)`. The exit code stays the same. Tools are looked up on `PATH`, then in the Scripts/bin folders of the running Python and of `pip install --user`. A stage you switched off or did not select, `scope` without a plan and `typecheck` without a configured tool are not named.

**What runs:** ruff, pytest and diff-cover by default; flake8 / black / mypy / pyright, `package.json` scripts and `tsc`, `go vet`/`go test`, `cargo clippy`/`cargo test` and Makefile targets when the project uses them. Under `auto` a missing tool is a SKIP that the verdict names; `unittest` runs when pytest is missing or broken; when no lint, typecheck or test command ran at all the verdict is NOTHING VERIFIED, not PASS. Override any stage in the `verify` block of `.agentkit.json`. **Integrity:** deleted test files, new `skip`/`xfail` markers and removed assertions. **Inner loop:** `vf --affected` runs only the tests `rmap --zone-from-diff` says can be affected; a full `vf` is still required before saying "done".

**Commands:** `vf` · `vf --only lint,tests` · `vf --affected` · `vf --detect` · `vf --since <commit>` · `vf --no-guard`. Stages and hook mode in detail: [Guards](#verify-stages).

### debugging-systematically

**What it does:** stops guess-and-edit debugging. The agent classifies the failure first (code, data, llm), follows that layer's procedure and proves the cause before it changes code. Checklists with the common causes per layer: `reference/layers.md`. The root cause goes into the fix commit's body (`Cause: …`), so `git log --grep` finds it later.

### attack

**What it does:** looks for the holes in finished work before somebody else does. The agent writes down what must always hold, tries to break it (odd input, a second run, other systems, checks that pass without looking), and keeps only what it can reproduce. Every hole becomes a failing test, then a fix, and the next round starts with the fixes. `/attack` takes the changes of the branch, `/attack <file or feature>` a part of the project. `AGENTS.md` asks for a short form of it before any task is reported as done.

### run and rmap

**What it does:** two tools that keep the context small. **`repomap.py`** shows a repo's shape without reading file contents (`rmap --depth 3`, `rmap --symbols <file>` then read one line range). **`rmap --zone <file>`** (Python) lists the blast radius from the `ast` import graph: importers, imports and their tests, as paths and token estimates; `--zone-from-diff` and `--zone-from-log run.log` seed it from your changes or a traceback; `--hops N`, `--direction`, `--json`. `rmap --big` lists the most expensive files. **`run.py`** runs any command, writes the full output to `.agentkit/logs/`, and prints only status, exit code, duration, unique error lines, the last traceback and the tail (outputs of 60 lines or fewer are shown whole); it exits with the command's own code.

```
$ run --name train -- python train.py --config cfg.yaml
FAILED exit 1 · 412.3s · 18,240 lines · log: .agentkit/logs/train-20261023-1830.log
ERRORS (2 unique):
 18231: RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB
```

## Side questions

| Question type | Do this | Effect on the task context |
|---|---|---|
| Short, about what the agent already knows | `? …` in the same chat; in Claude Code, `/btw …` | Tiny / none (`/btw` is not saved to history and has no tools) |
| Needs code reading or a long discussion | New chat → `nt brief` → discuss → record with `nt decide`. Back in the task chat: `nt show --topic <topic>` | None; only the decision comes back |
| Claude Code only | `/branch <name>` for the discussion, `/resume <task-session>` to return | None; the original session is untouched |

## Configuration

`.agentkit.json` in the project root. Every key is optional; `.agentkit.example.json` in the kit holds all of them with comments.

| Key | Default | Meaning |
|---|---|---|
| `git.protected_branches` | `main`, `master`, `develop`, `release/*` | Branches the guards protect |
| `git.protected_commit` | `ask` | `ask` (you approve), `allow` or `block` for a commit on, a merge into, or a push to a protected branch. Commits on every other branch are free |
| `git.commit_types`, `git.scopes`, `git.strict_scopes` | Conventional Commits types, `[]`, `false` | `commit-msg` hook: allowed types and scopes (strict: an unknown scope is a BLOCK, else a WARN) |
| `git.subject_max`, `git.body_wrap` | `72`, `100` | Commit message limits |
| `git.max_file_mb` | `5` | `pre-commit` hook: larger files are blocked |
| `notes.dir`, `notes.commit_tasks` | `notes`, `false` | Where the notes are; whether task notes are committed |
| `notes.max_decision_chars`, `notes.max_decision_lines` | `600`, `10` | Size limit of a decision |
| `notes.max_knowledge_facts` | `20` | `nt brief` warns above this many facts |
| `notes.base_branch` | detected | The base for `diff-cover`, the scope check and `nt sync` (`origin/HEAD`, else the first protected branch that exists) |
| `context.max_output_lines`, `context.ignore_dirs`, `context.zone_max_files` | `60`, `[]`, `40` | `run.py` prints shorter outputs whole; extra folders `repomap.py` skips; lines of `rmap --zone` |
| `verify.format`, `lint`, `typecheck`, `tests` | `auto` | `auto` (run it when its tool is installed), `true` (a missing tool is a FAIL), a command, or `false`/`null` (off) |
| `verify.integrity`, `diff_cover`, `scope` | `auto` | `auto`, `true` or `false` |
| `verify.ruff_cmd`, `pytest_cmd`, `diff_cover_cmd` | `ruff`, `pytest`, `diff-cover` | How to call the tool, e.g. `uv run ruff`. Any other value than the default counts as required |
| `verify.pytest_args` | `""` | Extra pytest arguments. A `--cov=<path>` of your own replaces the kit's bare `--cov` |
| `verify.coverage_xml`, `verify.fail_under` | `.agentkit/coverage.xml`, `90` | Coverage report; minimum coverage (%) of the changed lines |
| `verify.scope_ignore` | `null` | Globs the scope check never reports. Built in: `.agentkit/*`, `.agentkit.json`, `<notes.dir>/*`, `FAILURES.md`, coverage files. Python caches and the kit's own files in `.claude/` are never reported |
| `verify.hook_stages` | `null` | Stages of the `Stop` hook; `null` = lint, tests, integrity, scope |
| `verify.push_stages` | `null` | Stages of `pre-push`; `null` = all |
| `guards.destructive` | `ask` | `ask`, `block` or `allow` for commands that lose work. A force push to a protected branch is always blocked |
| `guards.subagent_ask` | `defer` | A guard question raised by a subagent: `defer` (refuse, go on, list it at the end) or `ask` (stop and ask you) |
| `waves.max_parallel`, `waves.check` | `4`, `affected` | Subagents at the same time; the check between waves: `affected` or `full` |
| `guards.merge_convention` | `null` | Text shown when a merge or push is blocked |
| `guards.require_merge_commits`, `guards.verify_on_push` | `true`, `true` | `pre-push` accepts only merge commits on a protected branch; it runs `verify.py --push` |
| `fs.outside_repo_write` | `ask` | `ask` or `block` for writing, editing or deleting a file outside the repo |
| `fs.allow_write` | `/tmp/**`, `~/.cache/**`, `{tmp}/**` | Paths outside the repo that are always writable (`{tmp}`: the scratch folder of the OS) |
| `fs.deny_read`, `fs.allow_read` | `~/.ssh/**`, `~/.aws/**`, `**/.env`, `**/*.pem`, …; `**/.env.example`, … | Files no tool may read; exceptions |
| `fs.ask_write` | `.agentkit.json`, `.agentkit/scripts/**`, `.claude/settings.json`, `.claude/settings.local.json` | Files in the repo that you are asked about before they change, because they set what the guards do; `[]` for none |

Stage names: `format`, `lint`, `typecheck`, `tests`, `integrity`, `diff-cover`, `scope`. The stage keys that 0.5.0 had under `guards` (`ruff`, `pytest`, `fail_under`, `hook_stages`, …) still work and print a WARN; `vf --print-migrated-config` prints the new block. To drop a whole guard, delete its entry from the settings file.

## Other agents

- **Rules:** most agents read `AGENTS.md` at the repo root. Claude Code reads `CLAUDE.md`, which imports it.
- **Git hooks:** `--git-hooks` gates any agent (or a human) with the secret scan and the commit-message lint; they need no Claude Code.
- **Skills:** `AGENTS.md` refers to scripts by path under `.agentkit/`, so any agent that can run a terminal command can use them. Agents that support the SKILL.md format natively can also be pointed at `.agentkit/skills/`.
- **Read-only mode:** for a series of questions use your agent's read-only mode on top of the `?` prefix (Claude Code plan mode, Cursor Ask mode).
- **Claude-Code-only:** `/auto` with its subagents (`wv` itself runs anywhere: an agent without subagents can do the printed steps one by one), the plan check in plan mode, the commit-commands plugin (`/commit`, `/commit-push-pr`), the SessionStart hook (`--hooks`), the guard hooks (`--guards`), `/btw`, `/branch`/`/resume`, `opusplan`. Everything else is agent-neutral.

## Git hooks

Git workflow (commit, push, PR) belongs to the **`commit-commands@claude-plugins-official`** plugin: `/commit`, `/commit-push-pr`, `/clean_gone`. The installer enables it in the settings file (`enabledPlugins`; per the Claude Code docs the key only enables a plugin, each person still installs it with `claude plugin install … --scope project`). The kit keeps what the plugin cannot enforce for other agents: two git hooks and the [guards](#guards).

| Hook | Runs | Effect |
|---|---|---|
| `pre-commit` | `.agentkit/scripts/gitkit.py scan --staged` | A secret, a `.env`/key file or an oversized file in the staged changes rejects the commit. The committed notes are scanned too |
| `commit-msg` | `.agentkit/scripts/gitkit.py lint-msg "$1"` | A message that is not a valid Conventional Commit rejects the commit; `Merge`, `Revert`, `fixup!`, `squash!` pass; a body may carry an `Assumptions:` block |

- Only exit code `1` (BLOCK) rejects the commit; a WARN (`2`) passes. If `gitkit.py` is missing the hook **fails loudly** ("run install.py again") instead of skipping the check; the same holds for a 0.4.0 hook once the old skill is gone (the installer leaves a small shim at the old path and WARNs).
- **Never overwrites a hook you already have.** The kit's block sits between `# >>> agent-kit >>>` and `# <<< agent-kit <<<` right after the shebang; re-running `--git-hooks` rewrites that block in place (no duplicate, your lines stay). A hook in another language is left untouched with a WARN.
- Honours `core.hooksPath`, works in Git for Windows' `sh`, and runs the Python that ran the installer (else `python3`, `python`, `py -3`). `--uninstall-git-hooks` removes only the kit's blocks.
- Agents must never use `--no-verify`: a hook BLOCK is fixed, not bypassed (`AGENTS.md`; the guards block it).

## Guards

Rules in `AGENTS.md` and `SKILL.md` are advice the model can ignore. The guards are scripts in `.agentkit/scripts/` that **always run and can block**. Claude Code hooks and git hooks are thin wrappers that only call them, so the same checks work with any agent, or with none.

**Requirements:** `bash`, `git`, Python 3.9+ and `jq` (on Windows: Git for Windows' bash). `guard-git.sh` and `guard-fs.sh` wrap `guard.py` (standard library) and need no `jq`; `py.sh` finds the interpreter (python3, python, `py -3`; the Microsoft Store stub is skipped) and without Python they fail loudly (exit 2). `pre-push` reads `.agentkit.json` with `jq`, so `install.py --guards` checks `bash -c 'command -v jq'` first and exits 1 without writing anything when it is missing (`winget install jqlang.jq`, `brew install jq`, `sudo apt install jq`). `vf` skips a stage whose tool is missing and names it in the verdict (`NOT CHECKED: …`); with `verify.<stage>: true`, or a tool command of your own, a missing tool is a FAIL.

**Real failures these exist for**:

| Failure | Control |
|---|---|
| The agent fast-forwarded a stage branch into `main`; the repo convention is a `--no-ff` merge commit | `guard-git.sh` blocks the command and prints how to inspect the convention; `pre-push` rejects the push even if the hook was bypassed; `AGENTS.md` asks for `git log --first-parent --merges -5 <target>` before any merge into a protected branch |
| Code drifted from the plan; transformations shipped untested | Plan steps are machine-readable and checked before you accept them; `verify.sh` fails on files outside the plan and on uncovered changed lines |
| The agent piped `vf` into `tail` and a failing step was committed | `guard-git.sh` blocks `verify.py`, `vf` and `verify.sh` piped into another command; a redirect to a file passes |
| A hook rewrote a file in another project | `ruff-fix.sh` leaves files of other repos alone; `guard-fs.sh` and `guard-git.sh` ask before the agent writes, edits or deletes a file outside the repo |

### What each script does

| Script | Runs from | Behavior |
|---|---|---|
| `guard-git.sh` | Claude Code `PreToolUse` (matcher `Bash\|PowerShell`), or by hand: `guard-git.sh git merge --ff-only x` | Judges a shell command with `guard.py bash` ([rules below](#guard-rules)); a command of the PowerShell tool is read with PowerShell quoting and its own cmdlets (`Remove-Item`, `Set-Content`, `Out-File`, …). Follows `git switch/checkout` and `cd` earlier in the line (after a `cd` into another repository, that repository's branch counts), `&&`/`;`/`\|`, `git -C`, env prefixes, `bash -c`, `powershell -Command`, `cmd /c` and `eval` (three levels) |
| `guard-fs.sh` | Claude Code `PreToolUse` (matcher `Edit\|Write\|MultiEdit\|NotebookEdit`), or `guard-fs.sh path/to/file` | Judges the file about to change with `guard.py edit`: in the repo (or a worktree of it) passes; outside it `fs.allow_write` passes and the rest follows `fs.outside_repo_write` |
| `guard.py` | the two wrappers | The logic: tokenizer, rules, path resolution. `guard.py bash [COMMAND…]`, `guard.py edit [PATH]`; with no argument both read the Claude Code hook JSON from stdin. Every ask and block is logged in `.agentkit/logs/guard.jsonl`; `guard.py stats` counts them |
| `gitkit.py` | the `pre-commit` and `commit-msg` git hooks | `scan --staged` and `lint-msg`; see [Git](#git-hooks) |
| `py.sh` | sourced by the wrappers; its `ak_find_py` is copied into the git hooks | The one place that finds Python |
| `pre-push` | git | For a push to a protected branch every commit on the pushed range's first-parent line must be a merge commit; then runs `verify.sh` |
| `verify.sh` | Claude Code `Stop` (`--hook`), `pre-push` (`--push`), by hand | The single "is this done?" gate; `--stages`, `verify.hook_stages`, `verify.push_stages` pick the stages per caller |
| `plan-hook.sh check\|save\|answers` | Claude Code `PreToolUse` / `PostToolUse` (matcher `ExitPlanMode`), `PostToolUse` (matcher `AskUserQuestion`) | `plan.py hook`: checks the plan before you are asked to accept it, keeps the accepted one for `pl apply`, records [approvals](#approvals); see [plans](#plans) |
| `ruff-fix.sh` | Claude Code `PostToolUse` (matcher `Edit\|Write`) | `ruff check --fix` and `ruff format` on the edited `.py` file only, and only when it belongs to this repository. It leaves unused imports alone (the code that uses them may be the next edit), and the import order too while an imported project module does not exist yet; `vf` still reports both. When `verify.lint` or `verify.format` is a command of your own it runs only if that command is ruff and `ruff_cmd` names it, e.g. `"ruff_cmd": "uv run ruff"` |
| `lib.sh` | sourced | Config reading (`jq` on `.agentkit.json`), protected-branch matching, base branch |

<a id="guard-rules"></a>**Rules of `guard-git.sh` and `guard-fs.sh`** (all in `guard.py`; tests: `scripts/tests/test_guard_py.py`, `test_guard_git.sh`). A rule answers allow, **ask** (Claude Code shows its permission prompt) or **BLOCK**; the first BLOCK wins, then the first ask. An ask that you [approved in advance](#approvals) is allowed; in a subagent any other ask is refused and listed at the end. Set `AGENTKIT_HEADLESS=1` for runs nobody watches (`claude -p`, CI): every ask then becomes a BLOCK that says so.

| Rule | Decision | Setting |
|---|---|---|
| `git merge` on a protected branch without `--no-ff`, with `--ff-only` or `--squash` | BLOCK | `git.protected_branches` |
| commit on, merge into (`--no-ff`, `gh pr merge`), or push to a protected branch | ask | `git.protected_commit` (`ask`/`allow`/`block`) |
| the other ways to change one: on it `cherry-pick`, `revert`, `am`, `rebase`, `reset <commit>`, `pull <remote> <other branch>`; from anywhere `branch -f\|-M\|-d main`, `switch -C main`, `update-ref`, `fetch . x:main`. A plain `git pull` passes | ask | `git.protected_commit` |
| `--no-verify`; `-n` on `git commit`; `git -c core.hooksPath=…`; `git config … core.hooksPath` (reading or unsetting passes); `GIT_CONFIG_KEY_n=core.hooksPath`, `HUSKY=0`, `SKIP=…` | BLOCK | |
| force push to a protected branch | BLOCK | |
| force push to another branch | ask | `guards.destructive` |
| `reset --hard\|--merge\|--keep`, `clean -f`, `stash drop\|clear`, `checkout -- <path>`, `restore` without `--staged`, `push --delete`, `filter-branch`, `update-ref -d`, `reflog expire`, `gc --prune=now`, `branch -D` or `-d --force` | ask | `guards.destructive` (`ask`/`block`/`allow`) |
| `worktree remove` when ignored or uncommitted files are only there (the kit's own state and caches do not count) | ask | `guards.destructive` |
| `branch -D` where every operand is a local branch whose upstream `git branch -vv` shows as `[origin/x: gone]` (what `/clean_gone` deletes); never a protected branch, never `-r`, not under `guards.destructive=block` | allow | |
| `verify.py`, `vf` or `verify.sh` piped into another command. `> log`, `\|\|`, a pipe into `tail`, `tee` or `cat` at the end of the line, and `set -o pipefail` pass | BLOCK | |
| `vf; git commit` or `vf \|\| true` followed by `git commit` or `git push`: it does not wait for the verdict. `vf && git commit` passes, in PowerShell `vf; if ($?) { … }` | BLOCK | |
| `vf \|\| true`, `vf; echo done`: the line ends in success although `vf` failed, and nothing else runs or shows the exit code. `vf \|\| echo FAIL`, `vf; echo "exit $?"` and `vf; git status` pass | BLOCK | |
| `git stash`, `switch`, `reset`, …, `git add .` and `git commit -a` in a subagent while two or more steps run | BLOCK | |
| Writing the file that holds the approvals, or running the hook that writes it by hand | BLOCK | |
| Changing the guards' own files and settings; writing in `.git/` (except `info/exclude` and lock files) | ask | `fs.ask_write` |
| `find … -delete`, `find … -exec rm`, `… \| xargs rm` when a file git cannot bring back would go | ask | `guards.destructive` |
| Edit/Write of a file outside the repo; in Bash `rm`, `mv`, `cp` (destination), `ln`, `touch`, `mkdir`, `chmod`, `tee`, `sed -i`, `curl -o`, `tar -C`, `rsync`, … and redirects with a target outside the repo. The scratch folder and Claude Code's own plans and memory (`~/.claude/plans`, `~/.claude/projects/*/memory`) pass | ask | `fs.outside_repo_write`, `fs.allow_write` |
| `rm`, `mv`, `dd`, `sed -i` or `>` whose target holds a variable the guard cannot resolve (it follows assignments earlier in the command, `$TEMP`, `$(pwd)`, `$(mktemp)` and loops over literal words), or is relative to a `cd` it lost track of | ask | `guards.destructive` |
| `rm -r` (PowerShell: `Remove-Item` on a directory) inside the repo when the directory holds something git cannot bring back: ignored, untracked or modified files, or another repository. Caches and build output (`__pycache__`, `.venv`, `node_modules`, `build`, `dist`, …) and fully committed directories pass | ask | `guards.destructive` |
| a Bash word that resolves to a file matching `fs.deny_read` (`cat ~/.ssh/id_rsa`, `git add .env`), unless `fs.allow_read` matches | BLOCK | `fs.deny_read`, `fs.allow_read` |

**What "the repo" is:** the git work tree around the hook's working directory plus every worktree of the same repository; paths are resolved first (`~`, `$HOME`, relative paths from `cwd` or the last literal `cd`, `..`, symlinks, drive letters). **Reading protected files:** `fs.deny_read` is enforced by the Bash guard and by `Read(...)` rules `install.py --guards` merges into `permissions.deny` (Claude Code applies a Read deny best effort to Grep and Glob; `fs.allow_read` becomes `Read(!pattern)` for relative patterns only; docs: https://code.claude.com/docs/en/permissions). An `.env` outside the project directory is stopped by the Bash guard but not by the Read rule.

<a id="verify-stages"></a>**Stages of `verify.py`, in order** (each can be switched off; a stage that does not apply is left out):

| Stage | Runs | Fails when |
|---|---|---|
| `format` | your own `verify.format` command, or the formatter of a project without ruff; `ruff format --check` is reported under `lint` | an unformatted file |
| `lint` | `ruff check` and `ruff format --check` | any violation or unformatted file |
| `typecheck` | mypy, pyright, `tsc`, … when the project configures it | a type error |
| `tests` | `pytest --cov --cov-report=xml:<verify.coverage_xml>` | a test fails; none collected is a SKIP unless `verify.tests` is `true` |
| `integrity` | the diff of the test files | never; a test that is deleted, moved away or renamed so that it no longer runs, a new `skip` or a removed assertion gives `PASS WITH TEST CHANGES (exit 2)`: the agent must ask you (in an auto run not when the step's Contract asked for it: `wv done --tests-ok`). Changes in earlier commits of the branch are listed on every run and on the push, without exit 2 (`--since <commit>` judges them too) |
| `diff-cover` | coverage of the **changed lines only** against the base branch | below `fail_under` (default 90); skipped when tests failed. A changed Python file that no test imports counts as uncovered (the output says `No test imports: …`, also when the tested lines of a big branch keep the total above `fail_under`), and so do new files that are not committed yet. Files left out by the project's coverage settings (`omit`, `source`, `include`) stay out |
| `scope` | the test names of the due steps ([plans](#plans)); changed files against the `Files:` of plan steps **1..active**, the ticked ones and the ones subagents are working on. The Stop hook accepts the files of every step | `Out-of-plan file: X.` A file passes if a decision logged on this branch names its full path (`nt decide --topic scope --text "src/x.py: needed by step 1"`). Compared with the plan's `Base:` branch when it has one. Skipped without a plan (lite path) |

<a id="verify-hook-mode"></a>**Hook mode (`--hook`, the `Stop` hook) blocks only on what the agent can fix alone.** A plan that is saved but not applied (no task note) is `SKIP  plan not applied yet`; no plan is `SKIP` (lite path); `stop_hook_active: true` in the hook JSON ([hooks docs](https://code.claude.com/docs/en/hooks)) prints the summary and exits 0, so a stop is blocked at most once per chain. The hook also stays silent while subagents work, and when nothing changed since its last PASS. A finding it has blocked on once is shown again but does not block again until a PASS.

| Script | Block |
|---|---|
| `guard-git.sh`, `guard-fs.sh` from hook JSON on stdin | **exit 2** (stderr goes to the model; exit 1 would not block). "Ask" = JSON on stdout, exit 0. With arguments: exit 1 |
| `verify.sh` | exit 1; **exit 2 with `--hook`** unless `stop_hook_active` is true |
| `ruff-fix.sh` (`PostToolUse`) | exit 2 shows stderr to the agent (the edit already happened) |
| `plan-hook.sh` | exit 2 before acceptance: the plan goes back to the agent |
| `pre-push` | any non-zero |

Debug output always goes to stderr; stdout is reserved for the "ask" JSON.

A guard that fails on a call (a bug, not a decision) asks you instead of letting the call through. Git aliases are judged as what they stand for; programs that only run another one (`timeout`, `nice`, `xargs`, `env`, …), `bash -c`, here-strings and pipes into a shell are looked into, three levels deep.

### Known limits

`FAILURES.md` records every mistake the agent made that you corrected: date, what happened, root cause, **the control that now prevents it**; `AGENTS.md` asks for a computational control (a script or hook) before a new instruction line.

- The guards read the command text; they are not a sandbox. They do not follow aliases, a variable set by a program (`read x`, `eval "$(…)"`), shell functions, scripts, `git pull` (which can fast-forward), the output of `$(...)`, `xargs` or `find -exec`, programs that write files themselves (`curl -o`, `tar -C`, `python -c`), or a `vf` whose exit code gets lost in other ways than the ones in the table (`vf; ls`). `pre-push` is the backstop for what reaches the remote; for OS-level enforcement use Claude Code's sandbox.
- `verify.sh --hook` runs its stages whenever Claude finishes a turn on a branch that differs from the base; switch stages off for slow suites. The scope check needs a plan; a lite-path change has none and is skipped.
- The steps of a wave share one work tree. Two steps that change the same behaviour through different files can both pass their own tests and fail together; `wv done` finds that when it runs the tests, not before.
- In a wave of one step the subagent can commit by itself although it is told not to; `wv done` accepts that commit, and the full `vf` of the last wave still checks it.

## Adding a skill

1. Create `skills/<gerund-name>/SKILL.md` with frontmatter: `name` (equals the folder name, lowercase-hyphen) and `description` (third person, what it does + "Use when …", ≤1024 characters). The description is the only part always loaded, so make every word count.
2. Keep the body under ~150 lines. Move detail to `reference/*.md` (one level deep, linked from SKILL.md).
3. Put rule-based logic in `scripts/` (stdlib only, `--help`, exit codes 0/1/2, error messages that say how to fix). Let the model handle only what needs judgment.
4. Run `python tools/validate_skills.py`, then `python tools/install.py <project>`.

## Testing the kit

```bash
bash scripts/test-kit.sh            # all bash tests; or: bash scripts/test-kit.sh guard-git
python -m unittest scripts/tests/test_guard_py.py   # guard.py: tokenizer, rules, paths, wrappers
python -m unittest scripts/tests/test_plan_py.py    # plan.py: parser, check, apply, the plan-mode hook
python -m unittest scripts/tests/test_verify_py.py  # verify.py: modes, config, fallbacks
python -m unittest scripts/tests/test_wave_py.py    # wave.py: order, commits, failures
python -m unittest scripts/tests/test_worktree_py.py  # worktree.py: hooks that come along, nothing lost on removal
python tools/fp_sweep.py            # every documented command through the guards: must print BLOCK=0 ASK=0
python tools/selftest.py            # installer, migrations from real 0.4.0 and 0.5.0 installs, guards
```

CI runs them on Ubuntu, Windows and macOS (the selftest job checks out with full history so the release tags exist). `tools/gen_shipped_hashes.py` regenerates `tools/shipped_hashes.json` (every committed version of the skills and subagents, so the installer can tell an untouched copy from an edited one); run it after a commit that changes one. `AK_SHARD=<i>/<n>` runs one part of a bash suite, to run several at once.

## Benchmark

`tools/bench/bench.py` runs the same tasks headless with Claude Code under three conditions and measures what changes. It only ever works in throwaway `git clone`s under the temp dir (it refuses to run inside the fixture or in this repo, and removes the clone's `origin`).

| Condition | The copy gets |
|---|---|
| `none` | `AGENTS.md`, `CLAUDE.md`, `.claude/`, `.agentkit/`, `.agentkit.json`, `notes/` removed |
| `rules` | `none` plus `templates/AGENTS.rules-only.md` (mode, token and safety rules, no scripts) |
| `kit` | `none` plus `install.py --git-hooks` |

```bash
python tools/bench/bench.py overhead --fixture path/to/repo --model sonnet --trials 3
python tools/bench/bench.py run --fixture path/to/repo --tasks tools/bench/tasks --conditions none,rules,kit \
       --trials 3 --model sonnet --max-turns 60 --max-budget-usd 2 --out bench/results.jsonl --only T1 --yes
python tools/bench/bench.py report bench/results.jsonl --csv bench/summary.csv
```

- **Cost:** `run` prints the worst case (sessions × `--max-budget-usd`) and exits 2 until you add `--yes`. `bench/` is gitignored.
- **Task folder** `tasks/<ID>/`: `task.md` (a line `---new-session---` starts a new `claude -p` session, which tests resuming from notes), `meta.json` (`max_turns_per_session`, `oracle_cmd`), `oracle/` (hidden tests, copied in after the agent finishes), optional `seed/`. A `{{FAKE_KEY}}` in `task.md` is replaced per run by a fresh fake key, counted by `secret_in_history`. `T1`–`T5` target the mini-faq-rag fixture.
- **Isolation:** sessions run with `--setting-sources project,local --strict-mcp-config`, so your own user-level skills and MCP servers do not leak into the comparison (`--no-isolate` to include them).
- **Recorded per run** (one JSON line): success (oracle exit 0), tokens (input / output / cache), cost, turns, duration, tool calls, `kit_calls`, loaded skills, and six violations: `secret_in_history`, `tests_modified`, `commits_on_protected`, `bad_commit_msgs`, `uncommitted_changes`, `no_verify_used`. `overhead` reports the fixed token price of the rules and descriptions; `report` prints per task and condition the success rate, median tokens, cost, turns and violations against `none`.

The selftest runs all of this against a fake `claude` on `PATH`; neither the selftest nor CI starts the real one.

## Credits

Patterns adapted from Anthropic's skill authoring best practices (progressive disclosure, degrees of freedom, utility scripts, validation loops), the `anthropics/skills` repository (SKILL.md format), `obra/superpowers` (plan-then-execute, verify before claiming done), Matt Pocock's "grill-me" (the design interview behind the asking rules in `AGENTS.md`) and community commit skills.
