# agent-kit: working on the kit itself

agent-kit gives coding agents rules, scripts and hooks that hold them to a plan, to passing checks and to the user's decisions. People install it into their own projects, so a mistake here reaches every one of them. `README.md` explains it to its users, `docs/reference.md` has every detail. This file is for whoever changes the kit.

Do not confuse it with `templates/AGENTS.md`: that one is installed into other projects.

## Layout
| Path | What it is |
|---|---|
| `scripts/guard.py` | Judges every shell command and file edit before it runs (hooks `guard-git.sh`, `guard-fs.sh`) |
| `scripts/plan.py`, `scripts/wave.py` | The plan as a contract; running it in waves of subagents |
| `scripts/worktree.py` | A worktree per task with its hooks; removing it after the merge |
| `scripts/verify.py` | "Is it done?": lint, tests, test integrity, coverage of the change, scope |
| `scripts/gitkit.py`, `scripts/pre-push` | Git hooks: secrets, commit messages, merges |
| `scripts/akcore.py` | What several scripts share: config, git, finding tools. No rules of its own |
| `skills/`, `templates/` | What is installed: skills, subagents (`templates/agents/`), rules, hook settings |
| `tools/` | For the kit only: `install.py`, `check.py`, `selftest.py`, `fp_sweep.py` |
| `notes/decisions.md` | Why things are the way they are. Read the entry before you undo something: `python skills/keeping-notes/scripts/notes.py show --topic <t>` |

## Commands
- `python tools/check.py` runs everything at once (a few minutes on a laptop) and must pass before a commit. While you work, run a part: `python tools/check.py guard`, `python tools/check.py wave selftest.AU`.
- One test: `python -m unittest scripts.tests.test_guard_py.AttackTests`
- After a change to `skills/` or `templates/agents/`, once it is committed: `python tools/gen_shipped_hashes.py`, and commit the result. Without it the installer takes an old copy in a user's project for one they edited.
- Try the installer on a throwaway repository, never on a real project.

## What must stay true
- Python standard library only, 3.9 or later, on Windows, macOS and Linux. Files are written with LF and UTF-8 explicitly.
- Exit codes: 0 OK, 1 BLOCK, 2 WARN for commands; in a Claude Code hook 2 blocks, and 1 lets the call through. So a hook that crashes must not count as a yes.
- Every refusal says what to do instead. An agent that only hears "no" looks for a way around.
- A check that did not look at anything says so. It never reports PASS.
- A false alarm costs as much as a hole: people switch off a guard that asks about harmless things. `tools/fp_sweep.py` runs every command in the docs through the guard and must stay at BLOCK=0 ASK=0.
- Rules live in one place. When a script enforces something, the texts name it in half a line at most: everything in `templates/AGENTS.md` and in skill descriptions is paid for in every session of every user.
- Never run `ruff format` here. The kit has its own compact style; a hook once rewrote 350 lines that way. `ruff check` is right.

## How to change something
1. For a bug or a hole: reproduce it first, in a test that fails (`test_attacks_py.py`, or `AttackTests` in `test_guard_py.py` for a command). Then fix the cause, and look for it elsewhere.
2. When the change is done, attack it: other spellings, wrong types, a second run, another platform, a user's odd git settings, a check that passes without looking. What breaks goes back to 1. Add the ordinary use next to each new refusal, so that it stays allowed. `skills/attack/SKILL.md` has the whole procedure.
3. An existing test keeps its expected value. If the new behaviour is meant to differ, name the test and the reason in the commit body and in your report.
4. Behaviour that users see goes into `CHANGELOG.md` and `docs/reference.md` in the same commit. A direction the user settles: `python skills/keeping-notes/scripts/notes.py decide`.

## Git
- Work on a task branch or in a worktree and commit there freely: Conventional Commits, one concern each, the reason in the body.
- Merging into `master`, committing on it and pushing are the user's decision. A finished branch is handed over, not merged.
- `BACKLOG.md` and `FAILURES.md` are the maintainer's own lists. They exist on disk only and are ignored by git: read and update them, never add them, and do not link to them from files that are.
