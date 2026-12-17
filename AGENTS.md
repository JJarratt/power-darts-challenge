# AGENTS.md

Guidance for AI coding agents working in this repository.

## Read first

- [ARCHITECTURE.md](ARCHITECTURE.md) for structure, invariants and change hotspots.
- [SECURITY.md](SECURITY.md) before touching auth, sessions, headers, exports or deployment config.
- [README.md](README.md) for setup and user-facing behaviour.

Inspect nearby tests before changing behaviour; several suites are deliberately
characterisation/contract tests.

## Commands

```bash
python -m pytest -q                 # unit/integration suite
python -m pytest smoke -q           # Playwright browser suite
python scripts/benchmark_stats.py --sizes 1000,10000,50000
git diff --check
```

Browser tests require the extras and Chromium:

```bash
pip install -r requirements-browser.txt
python -m playwright install chromium
```

## Workflow

- `main` is protected: work on a branch, open a PR, and wait for pytest
  (3.11-3.13), Docker boot and browser checks. Do not force-push `main`.
- Keep PRs focused. Do not mix refactors, feature changes and unrelated cleanup.
- Do not commit `.env`, `data/`, caches, or local artifacts such as `review/`.
- Do not make comment-only or documentation-only churn unless explicitly asked.
  Keep the codebase lean; add comments only for non-obvious invariants.
- Update README for user-facing behaviour, ARCHITECTURE for structural changes,
  and SECURITY for security-relevant changes. Avoid duplicating the same content.

## Guardrails

Follow the invariants in ARCHITECTURE and the controls in SECURITY. In addition:

- Tests are contracts. Add focused coverage; do not weaken or delete tests to
  make a change pass. Update characterisation tests only with a clear
  behavioural reason.
- Schema changes need an explicit compatibility/deployment plan; there is no
  migration framework and startup verification fails on missing columns.
- Benchmark stats/query changes with `scripts/benchmark_stats.py`.
- UI changes need behavioural Playwright coverage, not only source-string checks.
- New configuration must be documented in `.env.example` and, when
  security-relevant, SECURITY.

## Definition of done

- Full unit suite passes; browser smoke passes for UI/security changes.
- `git diff --check` is clean and no unrelated files are included.
- User-facing, architectural or security docs are updated where behaviour changed.
- PR description states what changed, why, and how it was validated.
