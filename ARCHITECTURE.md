# Architecture

## Runtime

- Flask WSGI application; Jinja templates plus vanilla JS/CSS. No Node build,
  client framework or CDN assets.
- Docker entrypoint: `flask migrate` creates the baseline schema, then Gunicorn
  runs with 2 workers and 4 threads. SQLite attempts WAL with a 30-second busy
  timeout (falling back when the filesystem does not support WAL). The database
  is intended for one host with local disk; do not run replicas against the same
  file while `migrate` executes.
- `create_app()` validates configuration, applies SQLite pragmas, binds the
  extensions, registers blueprints/guards/CLI/errors, and verifies the schema
  or seeds the first admin.

## Core invariants

- **Server-authoritative scoring.** `app/games.py` validates and rescores every
  attempt; browser arithmetic is preview only.
- **Attempts are immutable.** There is no edit endpoint. Corrections are delete
  and re-enter.
- **Program order is snapshotted per cycle.** `ChallengeCycle.program_sequence`
  prevents later registry changes from moving a player's past/future weeks.
- **Calendar mutations are transactional.** Page GETs commit lazy rollover in
  `_cycle_for_request()`; `POST /api/sessions` commits the rollover before
  validation so rejected saves cannot roll the calendar back.
- **One lock implementation.** `cycles.challenge_week_states()` drives routes,
  the save API and templates. Do not reimplement phase/gate/skip/missed rules.
- **Two date conventions.** Timestamps are naive UTC (`models.utcnow`); player
  "today" and `played_at` use the player's timezone (`models.user_today`).
- **Session identity is not the row ID.** Flask-Login uses `User.session_token`;
  password changes/resets rotate it to revoke other sessions.

## Data model

```text
User 1 ── * ChallengeCycle 1 ── * PlaySession
User 1 ── * DartSet 1 ── * PlaySession (nullable)
User 1 ── * Invite (created_by)
LoginAttempt (standalone throttle table)
```

Non-obvious fields:

- `ChallengeCycle.program_started_at` freezes week 1 after the first challenge
  save; before that, week 1 slides to the current Monday.
- `ChallengeCycle.week_dates` stores per-week Monday overrides after a resume;
  `skipped_weeks` records locked zero-score weeks.
- `PlaySession.visits` is the normalised raw input used by specialised stats
  (Double Trouble targets/checkout, Bob's 27 checkout %, Cricket MPR).
  General pages read projected `points`, `secondary`, `darts_thrown` instead.
- `PlaySession.dart_set_name` is a save-time snapshot; deleting a set keeps
  history, renaming updates existing snapshots.
- `User.outchart_routes` maps score strings to route indices; index 0 is the
  default and is stored only when non-default.

## Request and data paths

- **Main page GET:** ensure/commit the active cycle → load projected attempt
  facts → build snapshot/week state/chart data → render. `build_snapshot()`
  indexes facts by game, cycle and cycle+game once per request.
- **Score save:** validate JSON → ensure cycle → reject edits → resolve mode,
  week and game from the cycle snapshot → apply week locks → `validate_attempt`
  → compare previous PB → resolve owned dart set → for challenge saves, skip
  trailing missed weeks → insert and commit.
- **Outchart:** `outchart.chart()` loads and validates `outchart.json` once per
  process. Route preferences are user JSON and are range/type-checked before
  use.

## Frontend contract

- `Game.config()` emits camelCase JSON consumed by `app/static/js/play.js`.
  Renaming keys requires updating both sides.
- Templates rely on Jinja autoescaping. CSP forbids inline scripts and inline
  event handlers; behaviour belongs in the static JS files.
- Themes are registry entries in `app/themes.py` plus matching
  `[data-theme="<slug>"]` token blocks in `app/static/css/app.css`.
- The service worker is network-first for pages/static assets with an offline
  shell. It never intercepts `/api/` and does not cache score data.

## Schema and operations

- There is no versioned migration framework. `flask migrate` calls
  `create_all()` for a fresh baseline; web startup fails if declared tables or
  columns are missing. Older/pre-baseline databases require a fresh start.
- Admin CSV export is an inspection/archive artifact, not a restore mechanism.

## Change hotspots

| Change | Coordinates |
|--------|-------------|
| Game/scoring | `app/games.py`, `tests/test_games.py`, score-pad config, README program table |
| Calendar/locks | `app/cycles.py`, route/API/template consumers, lock tests |
| Statistics | `app/stats.py`, snapshot/route/template wiring, stats tests/benchmark |
| Theme | `app/themes.py`, CSS token block, theme tests |
| Schema | `app/models.py`, startup verification tests, deployment notes |

See [README.md](README.md) for setup, [SECURITY.md](SECURITY.md) for the threat
model, and [AGENTS.md](AGENTS.md) for agent working conventions.
