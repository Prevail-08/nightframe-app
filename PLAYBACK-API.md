# Nightframe playback API

The Python service resolves full-length sources for the web player and future native clients. The TypeScript types and the transport-independent client are in `shared/catalog.ts` and `shared/api.ts`.

## Resolve playback

Use `GET /api/playback/{identifier}`. No login is required for public playback. Use the same Nightframe base URL for the API and relative media paths.

| Identifier | Meaning |
| --- | --- |
| `tmdb-movie-10378` | TMDB movie 10378 |
| `tmdb-tv-<id>` | TMDB television title |
| `tvmaze-<id>` | TVmaze title |
| `anilist-<id>` | AniList anime |
| `local-<id>` or a positive integer | Nightframe local catalogue title |

For an episode supply both `season` and `episode` using catalogue numbers. For example, `GET /api/playback/tmdb-tv-123?season=2&episode=3&protocols=hls,progressive` looks for that exact episode. AniList uses `season=0` plus the original episode number. TMDB and TVmaze retain their provider season numbers, including specials when they have an explicit episode number. The resolver never substitutes another episode. A validated title with no registered sources returns `unavailable` without contacting a provider.

Send a comma-separated `protocols` list to filter by player capability. Supported values are `progressive` (MP4 and WebM), `hls` and `embed`. A client can retry with `exclude=<source_id>` or request a compatible source explicitly with `source=<source_id>`. The resolver returns compatible source labels in `sources` when multiple managed renditions are available. It prefers HD when present, then adaptive HLS among assets in the same resolution tier. `GET /api/playback/{identifier}/watch` provides a watch-page snapshot for explicitly registered titles. Use the separate catalogue endpoints when displaying the full episode guide.

A successful HLS response has this shape. Source IDs vary by installation.

```json
{
  "identifier": "tmdb-movie-10378",
  "season": null,
  "episode": null,
  "region": "US",
  "status": "ready",
  "alternatives": 1,
  "source": {
    "id": 4,
    "label": "Full film · Adaptive HLS",
    "protocol": "hls",
    "format": "hls",
    "url": "/media/open/bunny-hls/master.m3u8",
    "mime": "application/vnd.apple.mpegurl",
    "width": null,
    "height": null,
    "size_bytes": null,
    "variants": [
      {"width": 256, "height": 144, "bandwidth": 236500},
      {"width": 320, "height": 180, "bandwidth": 346500}
    ],
    "audio_tracks": [
      {"name": "Original stereo", "language": null},
      {"name": "Mono downmix", "language": null}
    ],
    "subtitle_tracks": [{"language": "en", "url": "/media/open/bunny-intro.en.vtt"}],
    "provider_episode_id": null,
    "expires_at": null,
    "download_allowed": true,
    "offline_allowed": true,
    "attribution": "Big Buck Bunny © Blender Foundation. Nightframe playback encode.",
    "license_url": "https://creativecommons.org/licenses/by/3.0/"
  }
}
```

`width` and `height` are the declared coded dimensions for a single file. A progressive file's verified `size_bytes` comes from the file or origin's byte-range response. Adaptive variants come from the master playlist and use bits per second. HLS total size can be unknown. For in-manifest subtitle renditions, read the manifest in the player. `subtitle_tracks` lists WebVTT sidecars. Manifest audio track labels come from the media groups. A future native client should use the tracks actually exposed by its player.

Unavailable results have HTTP 200, `source: null` and a status of `temporary`, `missing`, `expired`, `restricted`, `unsupported`, `pending`, `invalid` or `unavailable`. HTTP 400 covers malformed IDs, query parameters or incomplete episode coordinates. The resolver returns no private authorization records or API credentials. Responses use `Cache-Control: no-store`.

## Verification and rights

Administrator operations use the existing authenticated session cookie and same-origin action header. They include catalogue search, target and episode selection, creation, editing, verification, disabling and deletion. Verification checks media format and WebVTT signatures. For HLS it parses bounded playlists and samples the initial resources. Publication also requires the administrator's rights record and streaming permission. Verification status and timestamps persist in SQLite. Test the complete asset end to end before publication.

`NIGHTFRAME_MEDIA_ORIGINS` is a comma-separated list of administrator-trusted HTTPS origins. Credentials, query strings, redirects and private destination addresses are rejected by the verification path. Remote verification pins the public address for TLS and limits the number and size of reads. Remote media bytes go directly from the approved host to the browser. An HLS package must be finite and unencrypted, with relative paths. YouTube and Vimeo embeds require browser attestation. A rights-gated, managed embed can also declare an `external_player` identifier. Clients must use the adapter registered for that identifier. See [external players](EXTERNAL-PLAYERS.md).

Region checks use the server's configured `NIGHTFRAME_REGION`. Treat them as catalogue rights filters. Enforce viewer-level entitlements, regional access and short-lived signed delivery at a production CDN or licensed provider for restricted content. Local `/media/` is a loopback development file server with byte ranges. A resolver expiry removes a source from resolution and does not revoke previously issued storage URLs.

`download_allowed` and `offline_allowed` record separate rights. Use the [separate download lookup](DOWNLOADS.md) for eligible files, download delivery, and its device contract. Signed delivery, protected offline playback and DRM belong to a future integration. HLS and progressive cover the approved starter assets.

The React Native client can pass a base URL and transport to `createPlaybackClient`, then route HLS and MP4 to its native media player. Show WebM or embeds only when the device and applicable provider terms support them. Use the player’s reported runtime, buffering and track selection events for user controls. Public playback and administrator operations retain separate authentication requirements.
