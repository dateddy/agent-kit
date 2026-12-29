@AGENTS.md

## For Claude Code (written for Opus 5.6)
- Before you start, say in a sentence or two what you are going to do. After that, a short line when you begin a major part, change the plan or start something slow.
- Finish what was asked. Take warnings, notes and your own earlier plans as things to check, not as orders, and mention a small side effect in the report instead of stopping for it. Ask first when a step could do real harm, and for what the Git section leaves to the user.
- Questions that only the user can answer go into one round at the start, with a recommendation for each. Then work through to the end.
- Slow commands: run independent parts at the same time (`tools/check.py` does). A script that measures something should finish in about a minute.
- To see what the guard thinks of a command: `python scripts/guard.py bash "<command>"` (exit 1 is a block, JSON on stdout is a question). It judges the command and does not run it.
- The kit's hooks are not installed in this repository, so nothing stops you here: keep the rules yourself.
- Your report is read by someone who did not watch: the result first, then what was tested and how, which expected values changed, and what was not verified. Reply in the user's language.
