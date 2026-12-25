# Architecture

Flux Studio is a small web app with one job: take a prompt, call fal's queue API,
save the result on the machine running it. No framework, no build step, no
dependencies. Python 3.8+ standard library and plain HTML/CSS/JS.

## Layout

```
run.py                 entry point: reads config, starts the server, opens the browser
backend/
  config.py            environment -> Config object, validation with Arabic messages
  errors.py            AppError + every user-facing message (Egyptian Arabic)
  catalog.py           models, sizes, prices, request bodies, input validation
  fal.py               fal queue client (submit / status / result / download)
  worker.py            background job runner: submit, poll queue, save files
  store.py             job + quote persistence under data/
  auth.py              password login, signed session cookie, logout, throttling
  http_types.py        Request / Response objects
  app.py               dispatch(): routing, handlers, security headers
  server.py            ThreadingHTTPServer adapter (local use)
  wsgi.py              WSGI adapter (hosted use)
frontend/
  login.html login.js  login screen
  index.html app.js    the two tabs
  app.css              one stylesheet, light + dark, RTL
tests/
  stub_fal.py          fake fal queue API
  test_all.py          66 end-to-end checks
data/                  created at runtime, git-ignored
```

## Request flow

```
browser -> server.py (or wsgi.py) -> app.dispatch(ctx, request) -> Response
                                          |
                                          +-- auth gate (signed cookie)
                                          +-- route table
                                          +-- handler -> store / worker / fal
```

`dispatch` never touches a socket. That is what lets the same code serve a
laptop (`server.py`), a WSGI host (`wsgi.py`), and the tests (called directly),
with no branching inside the handlers.

## Routes

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/login` | public | login page |
| POST | `/api/login` | public | password -> session cookie |
| POST | `/api/logout` | yes | revoke session, clear cookie |
| GET | `/` | yes | app shell |
| GET | `/api/state` | yes | catalog, prices, key flags, recent jobs |
| POST | `/api/images` | yes | start an image job |
| POST | `/api/video/quote` | yes | price a video run (5 min, single use) |
| POST | `/api/video` | yes | start a video job, needs `confirmed: true` + quote id |
| GET | `/api/jobs` | yes | gallery feed |
| GET | `/api/jobs/<id>` | yes | one job, for progress polling |
| POST | `/api/jobs/<id>/cancel` | yes | cancel a running job |
| GET | `/media/<job>/<n>` | yes | inline file (Range supported) |
| GET | `/download/<job>/<n>` | yes | same file as an attachment |
| POST | `/api/open-folder` | yes | open the output folder (local dev only) |
| GET | `/api/health` | public | liveness |

Anything else is 404. `/app.css`, `/login.js` and `/favicon.svg` are public so the
login page can render; `/app.js` and the app shell need a session.

## Security model

- **Secrets stay server-side.** `FAL_KEY` and `FAL_KEY_VIDEO` are read from the
  environment into `Config`. The frontend only ever receives booleans
  (`keys.image`, `keys.video`). No key is in the repo, in git history, in the
  bundle, or in any API response.
- **One password.** `APP_PASSWORD` compared with `hmac.compare_digest`.
- **Session cookie.** `fs_session` = `v1.<base64 payload>.<HMAC-SHA256>`; the
  payload holds a random id, an expiry, and a short hash of the password. Flags:
  `HttpOnly`, `SameSite=Strict`, `Path=/`, plus `Secure` when `COOKIE_SECURE`
  or `APP_ENV=production`.
- **Logout is real.** The session id is written to `data/revoked_sessions.json`,
  so a copied cookie stops working. Changing `APP_PASSWORD` changes the password
  hash inside every token, which invalidates all sessions at once.
- **Throttling.** Five wrong passwords from one address locks that address for
  30s, doubling up to 15 minutes. Success resets it.
- **CSRF.** `SameSite=Strict` on the cookie, plus an `Origin`/`Host` match on
  every state-changing request.
- **Headers.** `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  a restrictive CSP (`default-src 'self'`, no inline script or style), and HSTS
  when cookies are secure.
- **Uploads.** JSON bodies are capped at 256 KB; anything larger is rejected
  before it is read into memory.
- **Media paths.** Files are resolved through the job record, never from the URL,
  so `../` traversal cannot reach anything else.

## Job lifecycle

```
submitting -> queued (queue_position) -> running -> downloading -> done
                                                   \-> error
                                                   \-> canceled
```

`worker.Runner` runs one thread per job (max 3 at a time), polls fal's status URL
every 1.5s, and writes progress into the job record after every change, so the
browser can poll `/api/jobs/<id>` for queue position and elapsed time. Results are
downloaded to `data/output/<date>/<HHMMSS>-<model>-<id>-<n>.<ext>` and the job
record keeps a relative path plus metadata. The gallery is built from those
records, which is why it survives a restart.

Timeouts: 7 minutes for images, 25 for video.

## The video confirm gate

Costly runs need an explicit confirmation that cannot be bypassed from the
client. It is enforced in two steps, on the server:

1. `POST /api/video/quote` validates the parameters, prices them, and stores a
   quote: a random id, a SHA-256 fingerprint of the exact validated parameters,
   an expiry (5 minutes), and a `used` flag. The price shown in the dialog comes
   from this response, not from the browser.
2. `POST /api/video` requires `confirmed: true` (a real boolean), a quote id, and
   the same parameters. The server recomputes the fingerprint and refuses with a
   specific Arabic error when the quote is missing, expired, already used, or
   belongs to different parameters.

So editing the price in the browser, replaying a request, or skipping the dialog
gets a 409 and nothing reaches fal. `MAX_VIDEO_COST_USD` is checked at both
steps.

## Prices

`catalog.py` is the single source of truth:

- images: `rate_per_mp * (width * height / 1_000_000)`, from fal's per-megapixel
  price and its documented `image_size` presets;
- video: `usd_per_second(resolution, audio) * duration_seconds`, from fal's
  published per-second rates.

Rounding is half-up to six decimals, so totals are reproducible and testable. The
numbers are list prices read from fal's pages (see `PRICING_SOURCES`); fal bills
per megapixel/per second, so the UI labels them as estimates.

## Configuration

Everything comes from the environment; `.env` is only a laptop convenience and
never wins over a real environment variable. `config.load()` validates at
startup and raises `ConfigError` with an Arabic message that names the variable
and the fix. `run.py` prints that message and stops.

## Deployment

The app is a normal HTTP process, so nothing needs rewriting:

```
# any container or VPS
APP_ENV=production APP_PASSWORD=... FAL_KEY=... PORT=8000 python run.py

# a WSGI host
gunicorn backend.wsgi:application
```

Behind a proxy set `TRUST_PROXY=1` so login throttling sees the real client
address, and keep `COOKIE_SECURE=1` (implied by `APP_ENV=production`) so the
session cookie only travels over HTTPS. `data/` should be a persistent volume;
`/api/open-folder` is disabled in production.

## Adding a model

1. Add an entry to `IMAGE_MODELS` or `VIDEO_MODELS` in `catalog.py` with its fal
   id, label, and price.
2. If its input schema differs, adjust `image_body` / `video_body`.
3. Add a case to `tests/test_all.py` asserting the exact request body.

Nothing else changes: the frontend renders whatever the catalog returns.

## Tests

`python tests/test_all.py -v` starts `stub_fal.py` (a stand-in for
`queue.fal.run` that records every request body and can simulate 401/403/429/422/503),
then exercises the app three ways: by calling `dispatch` directly, over real HTTP
with a cookie jar, and by restarting the store to check persistence. No fal
account and no credits are involved.
