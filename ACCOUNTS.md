# Nightframe accounts and synchronization

The public website and its account API use the existing Python service and SQLite database. Public-user credentials, sessions and rate limits have their own tables. The administrator login stays at `/admin` with its existing, separate credentials and cookie. Browsing, authorized playback and downloads remain open to guests.

## Local setup

Start the existing preview with `python app.py serve`. Use **Sign in** in the header or watching sidebar. Existing browser watchlists and progress remain available as guest data. Registration and sign-in offer an explicit import when that browser has guest activity. Import adds missing account entries, preserves existing account progress and watchlist removals, and leaves the browser's guest data intact.

Run the server with the same `--data` directory to share accounts and libraries between browser sessions. The development server binds to loopback. An independent browser profile on that computer is sufficient to test account sync. A phone on another network needs a production HTTPS origin.

### Email

Account email uses process environment variables. The default `NIGHTFRAME_MAIL_MODE=disabled` supports registration and sign-in and reports that email delivery is disabled. A recovery link is available for a verified address when email is enabled.

For development, start an isolated instance with the outbox mode. PowerShell:

```powershell
$env:NIGHTFRAME_MAIL_MODE = 'outbox'
python app.py --data ./account-dev serve --port 8031
```

Open the latest corresponding `.eml` in `account-dev/account-outbox/` and use its private link on that same origin. These files are local test messages. Keep them private, outside static media, and exclude the outbox and instance from releases and shared backups. The recovery page identifies this mode.

For real delivery, set `NIGHTFRAME_MAIL_MODE=smtp`, `NIGHTFRAME_SMTP_HOST`, `NIGHTFRAME_SMTP_FROM`, and optionally `NIGHTFRAME_SMTP_PORT`, `NIGHTFRAME_SMTP_USER` and `NIGHTFRAME_SMTP_PASSWORD`. The defaults use STARTTLS on port 587. Use `NIGHTFRAME_SMTP_TLS=implicit` for implicit TLS, usually port 465. Configure a trusted `NIGHTFRAME_PUBLIC_ORIGIN` such as `https://nightframe.example` during deployment. Mail is submitted through a bounded background queue. A generic request acknowledgement does not confirm SMTP acceptance or inbox delivery. Delivery failures are logged without addresses, tokens or credentials. Store SMTP credentials in the deployment's secret manager.

Verification links last 24 hours. Recovery links last 30 minutes, work once, and replace earlier links for that purpose. Password changes rotate the current session and revoke the other sessions. Recovery revokes all sessions. Email links carry their secret in the URL fragment, which browsers omit from HTTP access logs.

## Shared API

All endpoints are under `/api/account/`. Browser credential requests use JSON, a same-origin `X-Nightframe-Account: 1` header on mutations, and the HttpOnly `nightframe_user` cookie. The web client echoes its current profile's non-secret device key so a stale tab cannot write into a newly signed-in account. The authenticated session determines ownership. Native clients can take a bearer token from `native/session` and pass it through the shared TypeScript client.

| Method and route | Purpose |
| --- | --- |
| GET `config`, GET `session` | Mail mode and current profile or a null profile. |
| POST `register`, POST `login`, POST `logout` | Establish or revoke a web session. Register accepts `email`, `display_name`, `password`. Login accepts `email` and `password`. Logout accepts an empty object. |
| POST `native/session` | Return an opaque bearer token and expiry to an authenticated native client. Login fields match the web route. The bearer token also works for logout. |
| GET/PUT `profile`, PUT `settings`, GET/PUT `preferences` | Read and change the profile or preferences. Settings atomically updates `display_name` and `preferences`. |
| POST `verify-email`, POST `verify` | Request verification for the signed-in user, or submit a single-use `token`. |
| POST `recover`, POST `reset` | Request recovery with `email` or submit `token` and a new `password`. |
| POST `password`, POST `delete` | Confirm the current `password` and supply `new_password` to change it, or confirm the password to delete the account and server records. |
| GET `library`, GET/PUT `watchlist` | Load the library snapshot or set a title's `identifier` and `saved` state. Repeated writes of the same state preserve one entry. |
| GET/PUT `progress`, GET `history`, GET/PUT `continue` | Read progress, history or unfinished titles, record a viewing update, or change the `hidden` flag for an exact title or episode. |
| GET/POST `downloads` | Read account requests or submit `request_id` (UUID), `source_id`, and `subtitle` (an authorized track index or null). |
| POST `merge` | Import a list of normalized `watchlist` identifiers and `progress` records with timestamps. |

Identifiers use `local-123`, `tmdb-movie-123`, `tmdb-tv-123`, `anilist-123` or `tvmaze-123`. A film is `season: null, episode: null`. Episodes use exact season and episode numbers, with season zero for AniList. Playback writes include `position` and `duration` in seconds, `completed`, the last observed `revision` (zero initially), and a UUID `event_id`. A revision conflict returns HTTP 409 and the current entry. A retry can reuse the same event ID. Never replay an obsolete viewing position against a newer revision automatically.

The web client refreshes on navigation, focus and every 20 seconds while visible. Playback reports about every 15 seconds and on pause, seek, completion and best-effort page exit. Failed requests retry while the page remains open. Multiple devices can pick up the same episode without an older revision replacing a newer write. Watching to the end marks a title completed. The latest completed or hidden title leaves Continue watching, and the history retains it. Removing an item hides that entry and keeps its playback position. Watching another episode can create a new Continue watching entry. The snapshots contain the newest 300 progress rows and 100 download requests.

Account download records describe requests, with no file location or completion state. Browser handoffs remain **Requested**. App-managed completion and cancellation are stored in the browser journal for that account and device. A synced request from elsewhere identifies the device boundary. Existing guest download journals remain on that browser. Deleting your account deletes the server's library and clears this browser's account download journal. Saved files are managed by the device.

Account preferences cover auto-next, subtitle language, audio language, quality and catalogue country. Language matching uses tracks the current source exposes. Quality uses the available rendition closest to the chosen preference, preferring the best rendition at or below it when available. Region changes catalogue lookups, including schedules and provider listings. Media rights continue to use the separate resolver configuration. Volume, mute, playback speed, interface layout and file state remain device-local.

## Security and deployment

Accounts use individually salted scrypt hashes, hashed random session and action tokens, fixed session expiry, SQLite foreign keys, same-origin mutation checks, and local database-backed rate limits for registration, login and account actions. Web sessions last 14 days. Native tokens last 7 days and require a new sign-in after expiry. The site does not send passwords or tokens to catalogue providers. Django provides a mature alternative if Nightframe later moves to that framework. Keeping isolated account modules in the current server avoids a backend migration for this milestone. [Django authentication](https://docs.djangoproject.com/en/5.2/topics/auth/), [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [OWASP sessions](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html), [OWASP recovery](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html)

Before public hosting, use a production HTTP server and HTTPS, enforce the configured public origin and Secure cookies, add HSTS and ingress limits, verify trusted client addressing and protect the SQLite file and backups. The development server remains loopback-only and does not trust proxy headers. Move rate limiting to shared storage and consider an audited identity provider or framework for distributed service, abuse protection, MFA and short-lived credential refresh. SMTP needs a verified sender and working delivery monitoring.

For future React Native clients, use `createAccountClient` in `shared/api.ts` with the HTTPS origin and a token callback. Keep the opaque token in Android Keystore-backed storage or iOS Keychain. Test logout, password rotation and expiry as you integrate it. On 409, reconcile against the returned revision. For actual file delivery use the [download API](DOWNLOADS.md). The native OS still owns background transfers and access to local files.
