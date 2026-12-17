# Learning log

What I learned in each phase, in my own words, with links.

<!-- Copy this block per entry.
## YYYY-MM-DD: Phase N: <topic>
- **Concept:**
- **Compared to what I know:**
- **Gotcha:**
- **Docs:**
-->

## 2026-12-17: Phase 0: project scaffold

### uv
- **Concept:** One tool that installs Python, creates the virtualenv and resolves dependencies into `uv.lock`, so every machine and CI get identical package versions.
- **Compared to what I know:** like deploying a fixed, versioned Informatica repository export instead of "whatever is on the dev box".
- **Gotcha:** CI runs `uv sync --locked`, which fails if `pyproject.toml` changed without re-locking. Run `uv lock` and commit `uv.lock`.
- **Docs:** https://docs.astral.sh/uv/

### pre-commit
- **Concept:** Git hooks that run linters on staged files before a commit is created.
- **Compared to what I know:** like a code-review checklist enforced automatically before a PL/SQL package is promoted.
- **Docs:** https://pre-commit.com/

### gitleaks
- **Concept:** Scans staged changes for patterns that look like credentials (AWS keys, private keys, tokens) and blocks the commit.
- **Docs:** https://github.com/gitleaks/gitleaks
