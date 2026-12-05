# Nightframe Mobile and Deployment Foundation

## Shared code

The same Python API owns provider credentials, title normalization, availability, and schedules for every client. `shared/catalog.ts` defines title, episode, availability, and paging contracts. `shared/api.ts` accepts a backend base URL and a transport implementation, so a React Native client can consume the same read routes. `shared/tokens.json` defines platform-neutral color, type, space, and radius values. Web navigation and React components use browser-specific markup. A native client will have its own screens, navigation, touch targets, and Android accessibility semantics.

Use filled play marks only for playback. Use simple line controls for navigation and secondary actions, with text or accessible names on every interactive icon. Use the gold accent for focus, selection, and branding. Define the same availability states on both platforms. Metadata can be present alongside a trailer, full stream, authorized download, or any valid subset. Only the backend or licensed media service will grant playback and download access.

## Android first

Build the mobile app with React Native and TypeScript. Start with Home, Search, Title, Library, Schedule, and Playback as native screens. Test the API client on the Android emulator and physical Android hardware using a staging HTTPS endpoint. Cover low bandwidth, loss of connectivity, background and foreground, rotation, assistive technology, and recoverable playback errors. Verify iOS layout, system playback, and lifecycle behavior later.

Use Android Media3 through a maintained native integration for adaptive playback, audio focus, captions, and picture-in-picture where supported. Evaluate AVPlayer for iOS. The [Playback API](PLAYBACK-API.md) supplies the shared resolution contract, exact episode identifiers, supported protocols, tracks and rights. A restricted catalogue needs explicit viewing entitlements and short-lived asset URLs from authorized origins. Downloads will need an entitlement, a native background download service, storage limits, expiry and revocation rules, and a rights check before offline playback. Store offline state in the device sandbox. Use platform-appropriate DRM and secure license storage when the content agreement requires them.

## Accounts and API access

Keep provider tokens on the backend. The public account service now has a distinct model from administrator credentials. Browser sessions use HttpOnly cookies. The native client can use the documented opaque bearer-token flow and private device credential storage. The authenticated library API synchronizes watchlists, progress, history, preferences and download requests. Signed media entitlements and an audited production sign-in flow with short-lived credential refresh are future deployment work. [Accounts and native API](ACCOUNTS.md)

## Before public deployment

- Run the application behind a production HTTP stack with enforced HTTPS, trusted proxy configuration, request limits, and health monitoring. Keep the admin surface restricted by role and protect state-changing requests with origin checks and CSRF controls.
- Enforce session rotation, revocation, expiry, secure cookie attributes, login throttles, and per-client abuse limits. Define a separate policy for public metadata, media delivery, account, and administrator endpoints.
- Supply environment variables from the deployment secret store. Restrict outbound provider requests, keep tokens out of telemetry, and document credential rotation.
- Use backups, tested recovery, migrations, and a database deployment sized for expected concurrency. Keep SQLite for a single-instance workload only where its storage and locking guarantees fit.
- Decide on same-origin web routing and HTTPS native access. Set a narrow allowlist if browser cross-origin access is needed. Contract-test discovery responses and keep provider failures isolated.
- Serve licensed media through a dedicated origin or CDN that supports byte ranges and adaptive formats. Add entitlement and audit checks before enabling downloads.

References for the proposed native stack include [React Native environment setup](https://reactnative.dev/docs/set-up-your-environment) and [Android Media3](https://developer.android.com/media/media3).

