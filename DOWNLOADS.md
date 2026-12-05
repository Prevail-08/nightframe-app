# Nightframe downloads and HD media

## Run with HD media

Run `python app.py install-open-hd` from the application directory to verify and register higher-resolution open-film releases. Use the same `--data` and `--media` options as the server. The installer uses public Blender and Wikimedia video origins. It requires network access and registers assets with dimensions it can read from their containers. The ordinary application ZIP includes the compact encodes, artwork and a small HLS package for local viewing.

For offline HD, extract the optional open-media pack into the application folder so its files land under `media/hd/`. Run `python app.py install-open-hd --local-only` to register the local variants. The pack contains separate open-license files with their original credits, including the 360p/480p/720p HLS package for Llamigos. Your own media can use a different folder organization and the protected media editor.

## Browser behavior

Open **Download** on a movie or individual episode. **Download episodes** on a series lists the season's eligible episodes. Select individual files or select a season, confirm the selection, and start the queued files one at a time. The browser attachment option opens the browser's download flow and preserves resumable requests where the browser and origin support them. The app records those requests as **Requested**. Check the browser's Downloads panel for their results.

**Save with progress** is available on browsers that support the File System Access picker. It writes bytes incrementally into the file chosen by the user. It shows progress, can cancel the transfer, and marks completion after the file is closed successfully. Leaving the source tab stops a managed transfer. The Downloads library records requests and status in the browser. Direct CDN files require this managed mode on the web. Where the picker is unavailable, local attachment variants remain available.

Signed-in accounts synchronize requests through the [account API](ACCOUNTS.md). The browser keeps its observed transfer status and files on the device that handled the download.

## Administrator workflow

1. Search for the exact title or episode in **Media sources**. Register one source for each downloadable MP4 or WebM rendition. Keep each rights grant and delivery method on its corresponding source.
2. Select **File download permitted**. Set allowed regions and expiry where applicable. The streaming and offline switches apply independently. Download-only local files can live under `media/downloads/`, where the normal streaming file route refuses direct access.
3. Choose **Local file attachment** for local media or **Direct HTTPS CDN (CORS)** for an explicitly allowed remote origin. CDN files must permit direct, credential-free CORS playback and downloading. Check the video's download rights before publishing.
4. Select **Verify source**. Downloadable sources need a verified video format and file size. Fast-start MP4 and WebM headers provide coded dimensions when present. A compatible CDN must also return a byte range and wildcard CORS. A failed CDN download check does not invalidate independently authorized streaming. HLS variants are available for playback and each offline file requires its own progressive source.

## Shared API

Use `GET /api/playback/{identifier}/downloads`. Authentication is public, as with playback. Optional `season` and `episode` must appear together and select an exact episode. Without coordinates the API lists all eligible episode groups for a title. IDs follow [Playback API](PLAYBACK-API.md). AniList uses season zero. Resolve fresh options before offering a previously saved request.

Each group has title and episode metadata and a `variants` array. A variant identifies `source_id`, `format`, `mime`, coded `width` and `height`, `size_bytes`, `expires_at`, `download_allowed`, `offline_allowed`, `audio_tracks`, `subtitles`, `filename`, `delivery` and `url`. Variants with unknown optional metadata use null. Sidecar subtitle URLs are separate attachments and the optional Bunny cue is attribution, not a full caption set.

For `delivery: "attachment"`, resolve the URL against the Nightframe origin. The revision-bound URL supports `GET`, `HEAD`, single byte ranges, `ETag` and `If-Range`. It rechecks rights, configured region, expiry, verification and the recorded file size on each request. A superseded or revoked local link returns HTTP 404. Direct CDN URLs use `delivery: "cors"` and the client downloads from the CDN without passing bytes through Python. The public open-film CDN also controls delivery after a URL has been issued.

The future Android client can call `createPlaybackClient(...).downloads` and use Android's notified background transfer machinery. Keep partial bytes and the remote validator in private storage, refresh expired URLs, verify range offsets before appending, then atomically finalize a complete file. Use expected length, progress, cancellation and device storage limits. Restrict retained playback to the recorded offline permission. Production agreements that require signed URLs, account entitlements, viewer territory enforcement, revocation, encryption or DRM need a dedicated delivery layer.
