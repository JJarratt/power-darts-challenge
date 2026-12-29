# Power Darts Challenge

A self-hosted practice log for the home board: twelve routines over twenty-four
weeks, a daily nudge to actually throw them, and bonus games for the days you
just want to score.

[![tests](https://github.com/JJarratt/power-darts-challenge/actions/workflows/tests.yml/badge.svg)](https://github.com/JJarratt/power-darts-challenge/actions/workflows/tests.yml)
[![licence: AGPL-3.0](https://img.shields.io/badge/licence-AGPL--3.0-2ea44f.svg)](LICENSE)

![The challenge home screen in Green Machine](docs/images/home-mvgreen.png)

## What it is

- **A 24-week program.** Twelve routines, two phases, and the best attempt in
  each week counts. Each twelve-routine phase offers 4,900 points; the full
  24-week cycle offers 9,800.
- **A daily gate.** Save a completed attempt at the current week's game first;
  the server then unlocks every challenge game in the current phase until
  midnight. Phase 2 stays locked until it begins by date, then Phase 1 locks.
- **Bonus games.** Bob's 27, Cricket Count Up and Bullseye Count Up, with their own PBs and
  history, outside the program.
- **Outchart.** Every checkout from 170 down to 2, with your preferred
  route per score — tap a score to cycle its alternatives.
- **Dart sets and progress.** Track sets down to the gram, filter by set, and
  watch darts thrown, PBs and streaks build up.
- **Yours to host.** Invite-only, Flask + SQLite, installable PWA, and three
  themes. No Node build step and no CDN assets.

## Project documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — structure, invariants and change hotspots.
- [SECURITY.md](SECURITY.md) — threat model, safeguards and operational caveats.
- [AGENTS.md](AGENTS.md) — working conventions for AI coding agents.

## The program

![The Double Trouble play screen in Blue Steeltip](docs/images/play-steeltip.png)

Each week gives you one routine. Throw as often as you like: every attempt is
saved, the best one counts, and the week page shows your PB alongside it.

| # | Routine | Per attempt | Results |
|---|---------|-------------|----------------|
| 1 | Double Trouble | 300 | doubles |
| 2 | Sweet 16 | 300 | outs |
| 3 | Tops and Tens | 300 | outs |
| 4 | Two-Dart Combinations | 300 | outs |
| 5 | Around The Compass | 500 | outs |
| 6 | Tons Up | 400 | outs |
| 7 | Route 64 | 400 | outs |
| 8 | Eighty-Threw | 400 | outs |
| 9 | Shanghai Nights | 400 | outs |
| 10 | Switch Hitter | 500 | trebles |
| 11 | Bully Bully | 500 | bullseyes |
| 12 | Trebles For Show | 600 | trebles |

Every attempt is 20 visits of three darts unless the routine says otherwise.
The full rules are on each week page and on **Rules & scoring**.

Weeks run Monday to Sunday. Weeks 1–12 are Phase 1; weeks 13–24 repeat the same
routines. After week 24 the next cycle starts on the following Monday. A manual
reset archives the old cycle and keeps every attempt for all-time stats.

Week 1 waits for your first saved challenge attempt: until then its start date
slides to each new Monday (bonus games don't count). After that the calendar is
fixed. If a whole calendar week passes without a saved challenge attempt, Home
asks you to either skip the missed weeks — they score 0 and stay locked — or
pause the calendar and resume from the earliest missed week. Saving an attempt
after a gap automatically skips that gap so later attempts keep their dates.

## Bonus games

![The Bonus Games page in Purple Dracula](docs/images/bonus-dracula.png)

The **Bonus Games** tab is free practice. Challenge routines only count through
their week, so the daily gate can't be bypassed; bonus attempts build their own
PBs and history and never touch the Program score.

**Bob's 27** is a doubles routine: 21 rounds from D1 to D20 and the bull,
starting on 27. Each hit adds the target's value, and a round with no hits
subtracts it. Classic ends at zero or below; Negative plays all 21 rounds and
can finish in the red.

**Cricket Count Up** is 7 rounds of three darts at 20, 19, 18, 17, 16, 15 and
the bull. Singles, doubles and trebles score 1, 2 and 3 marks, with 1 for the
outer bull and 2 for the inner; a perfect game is 60 marks. Your all-time marks
per round is shown as MPR on the Bonus Games card and play pad.

**Bullseye Count Up** is three darts at the bull, round after round. The outer
bull scores 25 and the inner 50, and any scoring dart keeps you going; the first
round where all three miss ends the attempt. There's no upper limit, so the only
way to finish is to bust.

![Cricket Count Up in Purple Dracula](docs/images/cricket-dracula.png)

Scores are always recomputed on the server from the raw darts, so the live pad
is only a preview. The scoring engine is pure Python, with no Flask or database
imports, and every game is covered by contract and golden-score tests.

## Outchart

![The Outchart page in Purple Dracula](docs/images/outchart-dracula.png)

Every checkout from 170 down to 2, with your preferred route per score. Tap a
score with alternatives to cycle its route; a dot marks a custom choice. Bogey
numbers are omitted instead of shown as dead rows, and preferences are saved per
account.

<img src="docs/images/outchart-mobile-mvgreen.png" alt="The Outchart on mobile in Green Machine" width="320">

The mobile layout keeps the band pills full-bleed and sticky while the route
rows stay easy to tap.

## Progress

![The Progress page in Blue Steeltip](docs/images/progress-steeltip.png)

Cycle and all-time PBs, darts thrown, streaks, a per-set breakdown and a score
chart for every routine. History adds filters for game, week, mode and dart
set. These pages are the reporting surface; admins can download an offline CSV
archive of the core database tables from **Admin → Overview**.

## Themes

![Purple Dracula, Green Machine and Blue Steeltip, left to right](docs/images/themes.png)

Every account picks its own theme in **Account settings → Appearance**, and it
follows you across devices. **Purple Dracula** is the default dark violet;
**Green Machine** is a charcoal theme built on greens and acid lime; **Blue
Steeltip** is the light one, in navy and steel blue. The browser chrome and
installed PWA colours follow too. Anonymous pages use Purple Dracula.

Themes are token blocks: one registry entry in `app/themes.py` and one
`[data-theme]` block in `app/static/css/app.css`.

## Run it

Docker is the recommended way to run it. You'll need `git`, Docker Engine and
the Compose plugin.

```bash
git clone https://github.com/JJarratt/power-darts-challenge.git
cd power-darts-challenge

cp .env.example .env
# edit .env before starting

mkdir -p data
sudo chown -R 10001:10001 data

docker compose up -d --build
```

Generate a secret, then edit `.env`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

```dotenv
SECRET_KEY=<paste the generated value>
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=<a real password; only used on first run>
ADMIN_USERNAME=admin
SESSION_COOKIE_SECURE=0
```

Keep `SESSION_COOKIE_SECURE=0` for plain HTTP; set it to `1` behind HTTPS.
Compose publishes port 8000 on all host interfaces so the app is reachable at
`http://<host>:8000`, including private/Tailscale addresses. Restrict it with
your host firewall or private network, or change the mapping to
`127.0.0.1:8000:8000` when only a same-host reverse proxy should reach it.
`.env` and `data/` are gitignored, so they never leave your machine.

The container runs as uid 10001, which is why `data` needs the `chown` above.
If you skip it, the container restarts with `attempt to write a readonly
database`. The database lives at `./data/app.db` on the host.

```bash
docker compose ps                    # "healthy" after ~15-30s
docker compose logs -f               # first run logs the seeded admin
curl -fsS http://localhost:8000/healthz
```

Open <http://localhost:8000>, log in with the `ADMIN_*` credentials, and change
the password when asked. Then create players or send one-time invites from
**Admin**.

On a phone or desktop, install it from the browser's install prompt, or
**Share → Add to Home Screen** on iOS. Scores need a connection; if a
home-screen icon looks stale after an update, remove and re-add it.

Moving from another install? Copy the `.env` and `data/app.db*` into the new
checkout before `docker compose up`, then run the `chown` again. Database copies
must have been created by a build with the current schema baseline; older
databases need a fresh start rather than an in-place upgrade.

### Updating

```bash
git pull --ff-only
docker compose up -d --build
curl -fsS http://localhost:8000/healthz && echo OK
```

`--build` matters: the image contains the code from build time, so without it a
pull changes nothing that is running. The container entrypoint runs
`flask migrate` once before Gunicorn starts to create the current schema on a
fresh database; don't start multiple web replicas against the same database
file while it runs.

### HTTPS

Terminate TLS at Caddy, nginx or Traefik and set `SESSION_COOKIE_SECURE=1`. A
minimal Caddyfile:

```caddyfile
darts.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Caddy handles certificates automatically. With Caddy, nginx or Traefik, make
sure the proxy overwrites `Host`, `X-Forwarded-For` and
`X-Forwarded-Proto`, and that direct access to port 8000 is blocked or bound to
localhost/private networking. Only then set `TRUST_PROXY_HEADERS=1` and keep
`SESSION_COOKIE_SECURE=1`. Without proxy trust, generated invite links may use
the backend’s plain-HTTP scheme instead of the public HTTPS URL.

## Data and backups

- The database is `data/app.db` (SQLite, WAL mode); `DATABASE_URL` overrides it.
- Back up by stopping the container and copying `data/`, or run
  `sqlite3 data/app.db ".backup 'backup.db'"` while it's live.
- Admins can also download a ZIP of per-table CSVs from **Admin → Overview**.
  It excludes password hashes, session tokens, invite links and login-throttle
  data, and is intended for inspection/archival rather than database restore.
- Deleting a player removes their cycles and attempts (database cascade).
- The current schema is the minimum supported baseline. `flask migrate`
  creates missing tables on a fresh database, but older/pre-baseline copies are
  not upgraded in place — start those with a fresh database and recreate users
  and invites.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest
```

For commands run outside Docker, export `.env` into your shell first (Docker
Compose loads it automatically):

```bash
set -a
. ./.env
set +a
```

GitHub Actions runs the same suite on every push and pull request, then builds
the Docker image and checks it boots.

For the browser smoke tests (login, saving an attempt, Bullseye rounds,
CSP-safe delete), install the browser extras and Chromium once, then run them
explicitly:

```bash
pip install -r requirements-browser.txt
python -m playwright install chromium
python -m pytest smoke
```

Statistics preparation can be benchmarked against a throwaway database:

```bash
python scripts/benchmark_stats.py --sizes 1000,10000,50000
```

```
app/
  __init__.py      app factory, CLI, error handlers, security headers
  config.py        environment-driven configuration
  models.py        User, ChallengeCycle, PlaySession, Invite, DartSet
  games.py         game registry, program sequence, scoring engine
  cycles.py        Monday weeks, active cycle, rollover, daily gate, reset
  stats.py         cycle, all-time and bonus aggregations
  charts.py        tiny server-side SVG chart geometry
  auth.py          login, invites, passwords, account settings
  admin.py         players and invites
  api.py           JSON score submission
  routes.py        pages, manifest, service worker, health
  templates/       Jinja views
  static/          CSS, JS, fonts, icons, service worker
tests/             pytest suite
```

### Adding a game

Games are data, not routes. Add a `Game(...)` definition in `app/games.py` and
register it in `GAMES` or `BONUS_GAMES`. Challenge games join the program
automatically because `PROGRAM_SEQUENCE` is derived from `GAMES` (cycles
snapshot that sequence, so past weeks never move).

A definition declares its visits, darts, entry style (`count` or `darts`), choices or dart options, per-visit points, starting score, variants,
maximum, secondary stat and an optional pad layout. The generic play pad, save
API, History, Bonus Games card, Progress chart and PB logic pick it up
automatically.

### CLI helpers

```bash
flask --app app migrate
flask --app app create-admin you@example.com --username you
flask --app app seed-admin
```

`create-admin` prompts for the password without echoing it. Use the hidden
`--password` option only in trusted automation; a positional password would be
visible in shell history and process lists.

## Licence

Power Darts Challenge is free software: you can redistribute it and/or modify it
under the terms of the **GNU Affero General Public License**, either version 3 of
the License or (at your option) any later version.

See [LICENSE](LICENSE) for the full text.
