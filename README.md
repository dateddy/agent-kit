# agent-kit

Rules, scripts and hooks for working on a repo with a coding agent. You give it one large task (`/auto`); it plans, asks you once, lets subagents do the steps in parallel or in order, and checks every result. Guards stop dangerous commands. Full support for Claude Code; other agents get `AGENTS.md`, the scripts and the git hooks.

- [1. Requirements](#1-requirements)
- [2. Install](#2-install)
- [3. Check the installation](#3-check-the-installation)
- [4. Configure](#4-configure)
- [5. Use](#5-use)
- [6. Upgrade](#6-upgrade)
- [7. Uninstall](#7-uninstall)
- [8. Troubleshooting](#8-troubleshooting)

Every rule, command and setting: [docs/reference.md](docs/reference.md). Changes per version: [CHANGELOG.md](CHANGELOG.md).

## 1. Requirements

| Tool | Needed for |
|---|---|
| Python 3.9+ and git | everything |
| `bash` and `jq` | `--guards` (recommended). On Windows use the bash of [Git for Windows](https://git-scm.com/download/win) |
| `ruff`, `pytest`, `pytest-cov`, `diff-cover` | the checks of `vf` in a Python project; one that is missing is skipped and named in the verdict |

| System | Install jq |
|---|---|
| Windows | `winget install jqlang.jq` |
| macOS | `brew install jq` |
| Debian, Ubuntu | `sudo apt install jq` |

Bash must be able to find it. If this prints nothing on Windows, open a new terminal, or copy `jq.exe` into `~/bin`:

```bash
bash -c 'command -v jq'
```

The Python tools, if your project does not have them yet:

```bash
pip install ruff pytest pytest-cov diff-cover
```

## 2. Install

**Step 1.** Clone the kit next to your project (once per machine):

```bash
git clone https://github.com/dateddy/agent-kit.git
```

**Step 2.** Install it into your project, on a branch of its own. Use `python3` where `python` is not Python 3:

```bash
cd your-project
git switch -c chore/agent-kit
python ../agent-kit/tools/install.py . --guards --git-hooks
```

The installer never overwrites your own files. It asks one question, whether to set `merge.ff=false` in this clone; `N` is fine.

**Step 3.** Claude Code only, once per person: install the plugin behind `/commit` and `/commit-push-pr`:

```bash
claude plugin install commit-commands@claude-plugins-official --scope project
```

**Step 4.** Commit what was installed:

```bash
git add -A
git commit -m "chore: add agent-kit"
```

**Step 5.** Restart Claude Code in the project so that it loads the hooks.

### Options

| Flag | Effect |
|---|---|
| *(none)* | Scripts, the four skills, the subagents of `/auto`, `AGENTS.md`, `CLAUDE.md`, `.agentkit.json`, `notes/` |
| `--guards` | Also the guards: Claude Code hooks that check commands, file writes, plans and finished work, and a `pre-push` git hook. Sets two token limits in the same settings file, if you have not set them |
| `--git-hooks` | Also `pre-commit` (secrets, large files) and `commit-msg` (Conventional Commits). They work with every agent and with none |
| `--team` | Write the Claude Code settings to `.claude/settings.json`, which you commit, instead of your own `.claude/settings.local.json` |
| `--hooks` | Also print the task summary (`nt brief`) at the start of every Claude Code session |
| `--force` | Replace a skill in `.claude/skills/` or a subagent in `.claude/agents/` that you edited |
| `--user` | Only the skills, into `~/.claude/skills`, for all projects |
| `--uninstall-git-hooks` | Remove the kit's git hooks, `pre-push` included |

**For a team:** use `--guards --git-hooks --team`. Git hooks are not part of a commit, so each person runs the installer once in their clone.

### What is added to your project

| Path | Content | Commit it? |
|---|---|---|
| `.agentkit/scripts/`, `.agentkit/skills/` | The kit itself. Do not edit; an upgrade replaces it | Yes |
| `.claude/skills/` | Links to the skills (copies on Windows) | Yes |
| `.claude/agents/ak-*.md` | The subagents of `/auto`: planner, implementer, reviewer. Change `model:` here to use another one | Yes |
| `.claude/settings.local.json` | Hooks, token limits and plugin setting; `settings.json` with `--team` | No; yes with `--team` |
| `AGENTS.md`, `CLAUDE.md` | The rules the agent reads. Write your own below the `Project-specific rules` marker of `AGENTS.md` | Yes |
| `.agentkit.json` | Configuration | Yes |
| `notes/decisions.md`, `notes/knowledge.md`, `FAILURES.md` | Decisions, facts about the repo, corrected mistakes | Yes |
| `notes/tasks/` | Your task notes and plans | No (ignored) |

## 3. Check the installation

```bash
python .agentkit/scripts/verify.py --detect
python .agentkit/scripts/verify.py
bash .agentkit/scripts/guard-git.sh git push --force origin main
```

1. `--detect` lists the command of each check. If one is wrong, set it in [step 4](#4-configure).
2. The full run ends with a line such as `VERDICT: PASS (exit 0)`. `NOT CHECKED: tests` means that check could not run; the reason is above the line.
3. The last command only asks the guard for its opinion, nothing is pushed. It must print `BLOCK: force push to protected branch 'main'`.

## 4. Configure

Settings are in `.agentkit.json`. Every key is optional, and the defaults suit a Python project with ruff and pytest. The common changes:

**The project uses `uv`** (or poetry, or another runner):

```json
{
  "verify": {
    "ruff_cmd": "uv run ruff",
    "pytest_cmd": "uv run pytest",
    "diff_cover_cmd": "uv run diff-cover"
  }
}
```

**No tests yet, or another linter:**

```json
{
  "verify": {
    "tests": false,
    "diff_cover": false,
    "format": false,
    "lint": "flake8 src"
  }
}
```

**The test suite is slow.** Run it before a push, not each time the agent stops:

```json
{
  "verify": {
    "hook_stages": ["lint", "integrity", "scope"],
    "push_stages": ["tests", "diff-cover"]
  }
}
```

| Key | Default | Meaning |
|---|---|---|
| `git.protected_branches` | `main`, `master`, `develop`, `release/*` | Merges need `--no-ff`; the agent asks before it merges, commits or pushes there. On every other branch it commits freely |
| `git.scopes`, `git.strict_scopes` | `[]`, `false` | Allowed scopes of commit messages |
| `verify.fail_under` | `90` | Minimum test coverage (%) of the changed lines |
| `guards.destructive` | `ask` | `ask`, `block` or `allow` for commands that lose work |
| `waves.max_parallel` | `4` | How many subagents of `/auto` work at the same time |
| `fs.allow_write` | temp folders | Folders outside the repo the agent may write to |
| `notes.base_branch` | detected | The branch that work is compared with |

All keys: [reference](docs/reference.md#configuration).

## 5. Use

### A large task: `/auto`

```
/auto Add full-text search to the notes API: index, endpoint, CLI command, docs. Done when `notes search foo` works.
```

1. A planner (Opus) reads the repo and writes a plan with steps that need no further questions.
2. You are asked **once**, at the start: decisions only you can make, and permissions the task needs (such as a push to `main`). If there is nothing to ask, it goes on.
3. Subagents do the steps. Independent steps run at the same time, dependent ones in order. After each wave the scripts run the checks and make one commit per step.
4. A reviewer tries to break the finished branch. Each hole it can show becomes a test that fails first, then a fix.
5. You get a short report: what works, the `VERDICT`, what was put off for you to decide. Nothing is merged or pushed unless you allowed it.

The main session only coordinates, so `/model sonnet` is enough for it. Start a large task in a fresh session (`/clear`): the shorter the main chat, the cheaper every turn. After an interruption type `continue`.

### Several tasks at the same time

Give each task a folder and a branch of its own, with one Claude Code window per folder:

```bash
python .agentkit/scripts/worktree.py new feat/search
```

1. The command makes `../your-project-search` with the hooks in it, and prints how to open it. Do not use `git worktree add` by itself: the guards would be off there.
2. Work there as usual, for example with `/auto`.
3. Merge when you are satisfied, then clean up from the main folder. It refuses as long as anything would be lost:

```bash
python .agentkit/scripts/worktree.py done feat/search
```

Files git ignores (`.env`, data, `.venv`) are not in the new folder; copy or create what the task needs. For a single task an ordinary branch is enough.

### Step by step, with you in between

1. Switch to plan mode (`Shift+Tab`) and describe the task: what you want, what must not change, and when it is done.
2. Read the plan and accept it. A plan with missing fields or wrong paths goes back to the agent before you see it.
3. The agent creates a branch and works step by step: tests, code, `vf`, commit.
4. It is done when it quotes `VERDICT: PASS (exit 0)`. Review the diff and merge with `git merge --no-ff`.

- `/attack` makes the agent look for the holes in what it built, or in a part you name: `/attack src/auth`. What breaks becomes a test and a fix.
- Start a message with `?` for a question: the agent reads and answers, and changes nothing.
- In a new chat type `continue`: the agent picks the task up from its notes.
- `python .agentkit/scripts/guard.py stats` lists what the guards asked and blocked so far. A question that keeps coming back can be answered in `.agentkit.json`, for example with `fs.allow_write`.
- When Claude Code shows a permission prompt from a guard, the command could lose work or leaves the repo. Approve it only if you asked for it.

## 6. Upgrade

```bash
cd agent-kit
git pull
cd ../your-project
git switch -c chore/agent-kit-upgrade
python ../agent-kit/tools/install.py . --guards --git-hooks
```

Use the flags of the first installation, then commit. Your notes, settings and own rules stay. Restart Claude Code afterwards: it loads hooks and subagents only at the start.

| The installer prints | Do this |
|---|---|
| `WARN keep …: modified since it was shipped` | You edited this file, so it was left alone. Keep it, or delete it if you no longer need it |
| `WARN keep …: your project rules … still use it` | Your part of `AGENTS.md` names a skill the kit no longer ships. Nothing to do while you use it |
| `WARN keep .claude/agents/…: it differs …` | You edited this subagent, so it was left alone. `--force` replaces it |
| `NOTE CLAUDE.md still mentions …` | Remove the old command from `CLAUDE.md`; compare with `templates/CLAUDE.md` of the kit |

- Exit code 2 means there was a `WARN`; the installation itself is complete.
- `vf` prints a WARN about deprecated keys: `python .agentkit/scripts/verify.py --print-migrated-config` shows the new `verify` block to paste.
- A task branch with a plan is open while you upgrade: merge the upgrade branch into it and add the line `Base: chore/agent-kit-upgrade` under `# Plan:` in `notes/tasks/<branch>.plan.md`. Otherwise the scope check reports the upgraded files.

## 7. Uninstall

```bash
python ../agent-kit/tools/install.py . --uninstall-git-hooks
```

Then delete the `hooks` entries that call `.agentkit/scripts/` from `.claude/settings.local.json` (`settings.json` with `--team`), and after that the folder `.agentkit/`, `.claude/agents/ak-*.md`, `.claude/skills/attack`, `.claude/skills/auto`, `.claude/skills/keeping-notes`, `.claude/skills/debugging-systematically` and `.agentkit.json`. In this order: a hook whose script is gone fails on every command. `AGENTS.md`, `CLAUDE.md`, `FAILURES.md` and `notes/` are yours to keep or delete.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `BLOCK: jq not found` during the installation | Install jq ([step 1](#1-requirements)), open a new terminal, run the installer again. Nothing was installed |
| The guards do nothing in Claude Code | Restart Claude Code. Check that `.claude/settings.local.json` has a `hooks` block; without it, run the installer with `--guards` |
| The guards do nothing in a worktree | `python .agentkit/scripts/worktree.py new <branch>` adds the missing settings file; then restart Claude Code there |
| `VERDICT: PASS … NOT CHECKED: diff-cover` | Install the missing tool, or set its command in `.agentkit.json`. Tools from `pip install --user` are found even when they are not on `PATH` |
| `VERDICT: NOTHING VERIFIED` | No check could run. `verify.py --detect` shows why; set `verify.tests` and `verify.lint` |
| `No test imports: src/x.py` | No test touches this file, so its lines count as uncovered. Add a test |
| `Out-of-plan file: …` | The change is not in the plan. Add the file to the plan, or log the reason with the command printed below the list |
| `/auto` or `ak-planner` is not found | Restart Claude Code; check that `.claude/skills/auto` and `.claude/agents/ak-planner.md` exist |
| `BLOCK (not approved in advance)` | A subagent wanted something only you may allow. It was refused and is listed at the end of the run |
| Command output is cut to a short preview | `bashOutputMaxChars` in `.claude/settings.local.json`; the full text is in the file the preview names. Raise the number if you like |
| Plan mode keeps sending the plan back | The message lists what is missing. For a small change ask for a `Lite: <reason>` line |
| A commit is rejected | Read the `BLOCK:` or `ERROR:` line, fix the cause and commit again. Do not use `--no-verify` |
| A commit fails with `run install.py again` | Run the installer with `--git-hooks` |
| `/commit` is not found | Install the plugin ([step 3 of the installation](#2-install)) |
| Windows: `.claude/skills` holds copies, not links | Normal without developer mode. Run the installer again after each update of the kit |

Working on the kit itself, its tests and the benchmark: [reference](docs/reference.md#testing-the-kit).
