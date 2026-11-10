---
name: handoff
description: Update docs/PROJECT_STATUS.md and docs/HANDOFF.md at the end of a session or milestone so another model can resume.
disable-model-invocation: true
---

1. Run `git branch --show-current`, `git rev-parse HEAD`, `git status --short`.
2. Review what this session did (conversation + diff). Don't re-read the whole repo.
3. Update `docs/HANDOFF.md`: objective, completed work, in-progress, known issues **with exact error messages**, files modified, branch/commit, uncommitted changes, tests run with results (and those not run), immediate next steps.
4. Update `docs/PROJECT_STATUS.md`: keep **[V]** verified (only with command output from this session) separate from **[A]** assumptions; update blockers and priorities. Tick/adjust `docs/BACKLOG.md` and add to `docs/DECISIONS.md` if a decision was made.
5. Never include secrets/tokens. Don't commit. Finish by stating the single exact next action.
Keep it concise; replace stale content rather than appending history.
