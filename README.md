# Power Darts Challenge

A self-hosted, invite-only practice log for darts routines, arranged as
24-week challenge cycles with personal-best tracking and a Bonus Games tab.

- **24-week cycles · 12 challenge routines · 4,900 points per cycle.** Phase 1
  (weeks 1–12) runs through the twelve games in order; Phase 2 (weeks 13–24)
  repeats them so you get a second run at every score. Finish a cycle and the
  next one starts the following Monday.
- **Unlimited attempts, best score counts.** Every attempt is saved; the best
  one in each week is what counts towards the cycle score. Progress also tracks
  darts actually thrown, including two-dart checkouts and Bob's 27 busts.
- **Mon–Sun calendar with a daily gate.** Save a completed attempt at the
  current week's game first. That unlocks every challenge week for the rest of
  the day; the server enforces the lock, not just the buttons.
- **Bonus Games tab.** Challenge routines are played only through the Program.
  The Bonus Games tab is free practice, starting with Bob's 27 and Cricket Count
  Up. Bonus attempts build their own PBs and history, but never change the 24-week
  Program score or satisfy the daily gate.
- **Private by design.** No open registration. The admin creates players or sends
  one-time invite links.
- **Installable PWA.** Online-only in v1: pages need a connection, but the app can
  be installed to a phone or desktop home screen.
- **Dracula Classic** palette with vaporwave accents (neon gradients, sunset
  type, perspective grid) on a Flask + SQLite stack.

Built with Flask, SQLAlchemy, Flask-Login and Flask-WTF. Server-rendered Jinja
templates, a hand-written CSS design system, and a small Alpine-free vanilla JS
score pad. No Node build step and no CDN dependencies: fonts and icons are
self-hosted.

![Power Darts Challenge home screen: week 6 of cycle 1, the current routine, program stats and recent attempts](docs/screenshot.png)

---

## Quick start (local)

Requires Python 3.11+ and `pip`.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env: set SECRET_KEY, ADMIN_EMAIL, ADMIN_PASSWORD

python -m flask --app app run --debug
```

`.env` in the project root is loaded automatically (Flask uses
`python-dotenv`), so run the command from the project directory. Variables that
are already set in the real environment take precedence over `.env`.

Open <http://127.0.0.1:5000>. The database (`data/app.db`) and the first admin
account are created automatically on startup, using the `ADMIN_*` values. The
admin is flagged `must_change_password`, so you'll be nudged to set your own
password after logging in.

### Running on a LAN or remote server

`flask run` binds `127.0.0.1` by default, so it is only reachable from the same
machine. For a quick test on a trusted LAN, bind all interfaces:

```bash
python3 -m flask --app app run --debug --host 0.0.0.0
```

Then open `http://SERVER_IP:5000` from another machine and allow TCP 5000
through the host firewall or cloud security group. Never expose the Werkzeug
debug server to the internet. For real use, run gunicorn behind a reverse proxy
(see Docker below):

```bash
python3 -m gunicorn --bind 0.0.0.0:8000 wsgi:app
```

If `SECRET_KEY` is left at its default, the app logs a warning — set a real one
before exposing it to a network:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### First steps

1. Log in with `ADMIN_EMAIL` / `ADMIN_PASSWORD`.
2. Change your password from the account chip in the header.
3. **Admin → Invites**: create a one-time link and send it to a player, or
   **Admin → Players** to create an account with a temporary password.
4. Play the current week. Its Monday–Sunday date range and the day's gate are on
   the home page. Saving that attempt opens the other challenge weeks until
   midnight; the Bonus Games tab is always open.

Starting a cycle, resetting it, and the default next-Monday date live in
**Account settings**. A reset archives the old cycle and keeps every attempt for
all-time stats.

---

## Docker

Docker is the recommended way to run this app. The `Dockerfile` bakes the
application code into the image at build time, so **every** update needs
`docker compose up -d --build` — a plain `up` just restarts the old image.

### Fresh install from Git

Requires `git`, Docker Engine, and the Compose plugin
(`docker --version` and `docker compose version` should both answer). The
repository is public, so the clone needs no credentials:

```bash
git clone https://github.com/JJarratt/power-darts-challenge.git
cd power-darts-challenge

cp .env.example .env
# edit .env before starting (see below)

mkdir -p data
sudo chown -R 10001:10001 data

docker compose up -d --build
```

Edit `.env` to set at least:

```dotenv
SECRET_KEY=<long random string; generate with:
  python3 -c "import secrets; print(secrets.token_urlsafe(48))">
ADMIN_EMAIL=you@example.com
ADMIN_PASSWORD=<a real password; only used on first run to seed the admin>
ADMIN_USERNAME=admin
SESSION_COOKIE_SECURE=0
```

Keep `SESSION_COOKIE_SECURE=0` for plain HTTP on localhost/a LAN; set it to
`1` when served over HTTPS (see *Reverse proxy and HTTPS* below).
`.env` and `data/` are gitignored — never commit them.

The container runs as uid 10001, which is why `data` must be handed over with
`chown` above. If you skip this, the container restarts in a loop with
`attempt to write a readonly database`. The app listens on
<http://localhost:8000> and stores its SQLite database in `./data/app.db` on
the host (mounted into the container at `/app/data`).

Verify and log in:

```bash
docker compose ps                    # web should show "healthy" after ~15-30s
docker compose logs -f               # first run logs the seeded-admin warning
curl -fsS http://localhost:8000/healthz
```

Open <http://localhost:8000> and log in with the `ADMIN_*` credentials. You
will be forced to change the password on first login; then create players or
send invites from **Admin**.

**Carrying over an existing install instead:** copy your old `.env` and
`data/app.db*` into the new directory before `docker compose up`, then run
the `chown` above. History, accounts, and sessions carry over unchanged.

### Updating an existing install

```bash
cd power-darts-challenge
git pull --ff-only
docker compose up -d --build
curl -fsS http://localhost:8000/healthz && echo OK
```

`--build` is mandatory: the image contains the code from build time, so
without it a `git pull` changes nothing that is running. Schema changes are
additive and applied automatically on container startup, so the restart
*is* the migration.

Optional safety snapshot before updating (stopping first avoids copying a
half-written WAL):

```bash
docker compose stop web
cp -a data data-backup-$(date +%F)
docker compose up -d --build
```

The `data-backup-*` directory is never mounted by Compose (only `./data`
is), so it is safe to keep next to the checkout.

**Rollback** if an update misbehaves: check out the previous code, rebuild,
repeat the health check — additive DB columns are simply ignored by older
code, so no data surgery is needed:

```bash
git switch --detach v1.0.0    # or any earlier commit
docker compose up -d --build
curl -fsS http://localhost:8000/healthz && echo OK
# back to current: git switch main && docker compose up -d --build
```

### Reverse proxy and HTTPS

Install the PWA and use secure cookies over HTTPS. Terminate TLS at Caddy, nginx
or Traefik and proxy to the container/app port. Then set:

```dotenv
SESSION_COOKIE_SECURE=1
```

A minimal Caddyfile:

```caddyfile
darts.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Caddy obtains and renews certificates automatically. For nginx, forward
`Host`, `X-Forwarded-For` and `X-Forwarded-Proto`; the app does not trust proxy
headers by default, so the login throttle sees the proxy address unless you add
`ProxyFix` yourself. That is intentional for a single-household server.

---

## The program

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

Every attempt is 20 visits of three darts unless the game definition says
otherwise. The full rules for each routine are shown on its week page and on
**Rules & scoring** (`/about`).

### Cycles and the daily gate

- A **cycle** is one 24-week run. Week 1 starts on a Monday and each week runs
  Monday to Sunday.
- Weeks 1–12 are **Phase 1**; weeks 13–24 are **Phase 2**.
- The first completed challenge attempt saved **today** must be the current
  week's game. After that, all challenge weeks are playable for the rest of the
  day. Editing an old attempt never changes its original date or cycle.
- After week 24 the next cycle starts automatically on the following Monday.
- A manual reset archives the active cycle and schedules a new Monday start. It
  keeps the old cycle's weeks, PBs and attempts in History and all-time stats.

### Bonus games

The **Bonus Games** tab is free practice outside the program. Challenge routines
are played only through their week, so the daily gate cannot be bypassed. Bonus
attempts appear in History, build their own per-game and per-variant PBs, and
never count towards the 24-week Program score.

**Bob's 27** is a doubles routine: 21 rounds from D1 to D20 and the bull,
starting on 27. Each hit adds the target's value; a round with no hits subtracts
it. The inner bull scores 50; the outer bull counts as a miss. Classic ends at
zero or below and saves the partial attempt. Negative plays all 21 rounds and may
finish below zero. Classic and Negative have separate PBs.

**Cricket Count Up** is 7 rounds of three darts, one target per round: 20 down to
15, then the bull. Scoring is in marks: a single is 1 mark, a double 2 and a treble
3; the outer bull (B) is 1 mark and the inner bull (D) is 2. Darts outside the
target score no marks and carry no penalty. The score pad shows one row at a time
(D · target · T, or D · B for the bull) and advances when you press Enter; anything
left unfilled counts as a miss. A perfect game is 60 marks.

Scores are **always recomputed on the server** from the raw visit inputs; the
live score pad is only a preview. The scoring engine lives in `app/games.py`, has
no Flask or database imports, and is covered by registry-wide contract tests and
golden score tests.

### Dart sets

Dart-set tracking is optional and entirely player-owned. In **Account settings**
add sets such as `Target 22g` or `Bunting 18G`, mark one as the default, and then
turn on **Show dart sets on the score pad**. The switch stays disabled until at
least one set exists. Once on, the play screen shows a **Dart set** dropdown next
to **Save attempt**, and History and Progress gain a set filter (including
**No set** for older attempts). Attempts keep their own copy of the set name, so
renaming or deleting a set never rewrites history.

### Themes

Each account has its own theme, chosen in **Account settings → Appearance**
and applied on every device that user signs in on (the sign-in page itself
always uses Dracula). **Dracula** (the default) is the classic dark violet
palette; **MVGreen** is a darker charcoal theme built around MVG greens
(`#00E640` / `#00B83F`) and acid lime (`#B7F500`); **Traditional** is a light
theme on warm ivory and parchment with dartboard green (`#24583B`), traditional
red (`#A83232`) and brass (`#B38A45`), with `color-scheme: light` so native
controls match. The browser chrome colour, PWA manifest colours and the whole
interface follow the selected theme; anonymous pages and the offline page use
Dracula unless you are signed in.

Themes are token blocks: `app/themes.py` registers each theme, and
`app/static/css/app.css` defines its colours as RGB-channel tokens under
`[data-theme="<slug>"]`. Adding a theme means one registry entry and one
token block — no template changes.

---

## Data and backups

- Default database: `data/app.db` (SQLite, WAL mode).
- Override with `DATABASE_URL` (SQLite is the supported target).
- Back up by stopping the app and copying `data/app.db`, or use
  `sqlite3 data/app.db ".backup 'backup.db'"` while running.
- Deleting a player removes their cycles and attempts (database cascade).
- This schema introduced `challenge_cycles`, session modes/variants, JSON visit
  data and per-player dart sets. New tables are created automatically, and the
  two added columns (`users.dart_sets_enabled`, `play_sessions.dart_set_*`) are
  applied additively on startup. A fresh database is still the cleanest option
  when upgrading from a much older copy.
- There is no CSV export by design; the Progress and History pages are the
  reporting surfaces, including cycle history, darts thrown and all-time bonus
  stats.

---

## PWA notes

- `GET /manifest.webmanifest` and `GET /sw.js` are served with the right MIME
  types and `Service-Worker-Allowed: /`.
- The service worker precaches the shell (CSS, JS, fonts, icons, offline page) and
  uses network-first navigation, so **scores always need a connection**. A styled
  offline page catches navigation failures.
- The dartboard mark is the single app icon everywhere, including the iOS
  home-screen icon and maskable Android icon.
- On phones the header collapses to a single compact row and slides away as you
  scroll down, reappearing on the way up. Larger screens keep the full navigation
  plus a fullscreen toggle.
- Installation requires HTTPS (or `localhost`). Chrome/Edge show an in-app
  *Install app* button when the browser offers the prompt; iOS uses
  *Share → Add to Home Screen*.
- If you added the app to your home screen from an older build, remove it and
  add it again after rebuilding — iOS caches home-screen icons. The touch-icon
  URLs are versioned (`?v=2`) so Safari fetches the current dartboard.

---

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The same suite runs on GitHub Actions for every push and pull request
(`.github/workflows/tests.yml`).

The suite covers:

- all twelve challenge routines and their maxima (`4,900` total, `9,800` across
  24 weeks);
- the week → game mapping (week 13 is Double Trouble again) and phases;
- scoring samples, bonus darts, Cricket Count Up rounds, secondary stats, and
  Bob's 27 classic/negative;
- darts-thrown counts for standard, dart-entry, two-dart checkout and Bob's 27
  attempts;
- registry contract checks for every configured game;
- auth, invite acceptance/reuse, admin access control, API validation;
- the Mon–Sun calendar, cycle rollover, manual reset and archival;
- the daily gate, bonus play, edit/delete flows and server-side recomputation;
- legacy casual rows stay out of PBs and all-time stats.

Layout:

```
app/
  __init__.py      app factory, CLI, error handlers, security headers
  config.py        environment-driven configuration
  extensions.py    db / login manager / CSRF
  models.py        User, ChallengeCycle, PlaySession, Invite, DartSet
  games.py         game registry, program sequence, scoring engine
  cycles.py         Monday weeks, active cycle, rollover, daily gate, reset
  stats.py         cycle, all-time and bonus aggregations
  charts.py        tiny server-side SVG chart geometry (negative scores too)
  forms.py         WTForms (lightweight email check, no extra deps)
  auth.py          login, logout, invites, password and cycle reset
  admin.py         players and invite management
  api.py           JSON score submission for challenge and bonus play
  routes.py        page routes, manifest, service worker, health
  templates/       Jinja views (Dracula/vaporwave UI)
  static/          CSS, JS, fonts, icons, service worker, manifest
tests/             pytest suite
```

### Adding a game

Games are data, not new routes. Add a `Game(...)` definition in `app/games.py`
(and a `Variant` or `Metric` if it needs them), then register it in `GAMES` or
`BONUS_GAMES`. A challenge game also needs its slug in `PROGRAM_SEQUENCE`; cycles
snapshot that list, so editing the sequence never rewrites past cycles.

Challenge games are played only through their week. Any game in `BONUS_GAMES`
automatically appears on the Bonus Games page with its own PBs, history and
Progress chart.

A definition declares its structure: `visits`, `darts_per_visit`, `entry`
(`count`, `finish` or `darts`), choices or dart options, per-visit points,
starting score, score unit, variants, maximum, secondary label and an optional
pad layout (`pad="cricket"` draws the single D / target / T row). The generic
play pad, save API, History filters, Bonus Games card, Progress chart and PB logic
pick it up automatically. Only invent a new scoring strategy when the arithmetic
is genuinely different from the standard, Bob's 27 and Cricket engines.

The API always recomputes the result from raw visits. Keep new games inside the
same contract: complete attempts produce a deterministic points/secondary pair,
and any early-finish variant reports a completion reason.

### CLI helpers

```bash
flask --app app init-db
flask --app app create-admin you@example.com 'a-strong-password' --username you
flask --app app seed-admin
```

---

## Security notes

- Invite-only: no registration route. Invite tokens are random, single-use and
  expire; used/expired links return `410`.
- Passwords are hashed with Werkzeug's **scrypt** (no native build dependencies).
  Set a long password; the admin can reset accounts to a temporary password.
- CSRF protection on all forms and the JSON API (`X-CSRFToken` header).
- Login throttling: 12 failed attempts per IP per five minutes, in-process.
- Session cookies are `HttpOnly` and `SameSite=Lax`; set `SESSION_COOKIE_SECURE=1`
  behind HTTPS. Session protection is `basic` so changing user-agent strings
  (common in desktop wrappers) cannot log you out.
- CSP, `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy` headers
  are set on every response. Inline styles are allowed for the design system;
  scripts are external and same-origin only.
- `SECRET_KEY` must be set in production. The default is deliberately obvious.

---

## Licence

Power Darts Challenge is free software: you can redistribute it and/or modify it
under the terms of the **GNU Affero General Public License** as published by the
Free Software Foundation, either version 3 of the License, or (at your option)
any later version.

See [LICENSE](LICENSE) for the full text.
