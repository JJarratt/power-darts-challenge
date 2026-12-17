# Security

## Assumptions

- Self-hosted, invite-only application. The operator controls the host,
  environment, reverse proxy and database file.
- Admins are highly trusted: they can create/reset/delete users, change admin
  flags and export all player data.
- Players are untrusted relative to each other. The application enforces
  per-user data isolation; it is not designed as a hardened public multi-tenant
  service.
- TLS is terminated upstream. The app does not provide HTTPS itself.

## Configuration

| Setting | Requirement |
|---------|-------------|
| `SECRET_KEY` | At least 32 random characters, not a known placeholder. Startup fails outside tests otherwise. Rotating it invalidates existing sessions. |
| `ADMIN_PASSWORD` | Used only while the users table is empty; must be at least 8 characters and not a placeholder. The seeded admin must change it. |
| `SESSION_COOKIE_SECURE` | Set to `1` behind HTTPS. Leave `0` only for local HTTP development. |
| `TRUST_PROXY_HEADERS` | Enable only when a trusted proxy is the sole route to the backend and overwrites `X-Forwarded-For`, `X-Forwarded-Proto` and `Host`. Otherwise clients can spoof these values and bypass login throttling or poison redirects. |
| `TRUSTED_HOSTS` | Set to the public hostname(s) in production to reject host-header attacks. |
| `MAX_CONTENT_LENGTH` | Request body cap; defaults to 1,000,000 bytes and must be a positive integer. |

There is no runtime `.env` loader. Docker Compose supplies `.env`; for CLI or
non-Docker processes, export variables into the shell first.

## Authentication and sessions

- Passwords are stored as Werkzeug hashes, never plaintext. Web forms require
  at least 8 characters; the trusted `create-admin` CLI accepts the operator's
  input directly.
- Login failures are throttled in the database: 12 failures per 5 minutes for
  each client-address + normalised-email key. The counter is shared across
  workers. Correct `REMOTE_ADDR` is required; behind a proxy, configure
  `TRUST_PROXY_HEADERS` only as described above.
- Login errors are generic. Successful login clears that key's throttle rows.
- Flask-Login identity is `User.session_token`, not the integer primary key.
  Password changes and admin resets rotate the token, revoking other sessions;
  a user changing their own password keeps the current browser logged in.
- Accounts created or reset by an admin must change the temporary password
  before other pages or API calls work. API requests receive JSON `403`.
- Invitations are one-time bearer links with a configurable 1-90 day expiry.
  Acceptance claims the token with an atomic conditional update. A targeted
  invite's email is taken from the invite, not the submitted form. Generated
  invite URLs use the public scheme/host only when trusted proxy headers are
  enabled as described above; keep the backend private in that configuration.
- The default Flask session cookie is signed, not encrypted. Do not store
  long-lived secrets in session/flash data. The admin reset flow flashes a
  short-lived temporary password once; the player must rotate it.

## Authorization

- Browser routes use `@login_required`; admin routes additionally use
  `admin_required`, which returns `403` for non-admins.
- Cycles, attempts and dart sets are checked for ownership. Foreign IDs return
  `404` rather than revealing whether the row exists.
- Admins can manage every account and export the core database tables. They
  cannot delete their own account or change their own admin flag.
- Deleting a user cascades to cycles, attempts and dart sets.

## Input and scoring integrity

- The server recomputes every score from raw visits. Client arithmetic is never
  trusted.
- Challenge mode derives the game and week from the cycle's snapshotted
  program; a client cannot substitute another game or backdate an attempt.
- Inputs are strictly validated: integer choices/dart values, allowed variants,
  visit counts, dart counts and ownership of dart-set IDs.
- Saved attempts cannot be edited through the API. Deletes require ownership.
- Outchart route preferences are untrusted JSON and are type/range-checked
  before use.

## Web defenses

- Flask-WTF CSRF protection is global. Forms include a hidden token; JSON API
  callers send `X-CSRFToken` from the page meta tag. State-changing routes are
  POST-only.
- Jinja autoescaping is enabled; templates do not use `|safe`.
- CSP allows same-origin scripts only (`script-src 'self'`), blocks inline
  event handlers, and restricts frames, forms and connections to the same
  origin. Inline styles are allowed because templates use style attributes.
- Responses include `X-Content-Type-Options: nosniff`,
  `X-Frame-Options: SAMEORIGIN` and `Referrer-Policy: same-origin`. HSTS is
  emitted only when secure cookies are enabled.
- Authenticated and account/admin/login/invite responses use
  `Cache-Control: no-store`.
- Post-login `next` targets must be internal relative paths; external,
  backslash, control-character and encoded `//` targets are rejected.

## Data, export and deployment

- The admin CSV export excludes password hashes, session tokens, invite tokens
  and login-throttle rows. It still contains email addresses and complete play
  history; treat the archive and backups as sensitive.
- CSV string cells beginning with `=`, `+`, `-` or `@` are prefixed to reduce
  spreadsheet formula-injection risk.
- There is no application-level encryption at rest. Protect `data/app.db`,
  WAL files, backups, `.env` and logs with filesystem permissions and disk
  encryption as appropriate.
- Invite tokens appear in URLs and may be captured by reverse-proxy/access logs
  or browser history. They are one-time and expire, but logs should still be
  protected.
- The Docker image runs as a non-root user (uid 10001). Compose publishes port
  8000 on all host interfaces by default. Restrict it with a firewall or
  private network, or bind to `127.0.0.1:8000:8000` when only a same-host
  reverse proxy should reach the backend.
- The service worker caches static assets and an offline page only; it does not
  intercept `/api/` or cache scores.
- `/healthz` is public and reports only database availability. Debug mode must
  not be used in production.
- Python dependencies use version ranges and weekly Dependabot updates; they are
  not hash-pinned. Review dependency updates as part of operations.

## Known limitations

- No MFA, audit log, email verification or authenticated-action rate limiting.
- No encrypted backups or built-in backup scheduler.
- Password policy is length-based; there is no breach/complexity checking.
- SQLite favours a single host; it is not a high-availability database.
- Account recovery depends on an administrator reset or a new invite.

If the deployment threat model requires stronger controls, add them at the
reverse proxy/identity layer or extend the application with explicit tests and
documentation.
