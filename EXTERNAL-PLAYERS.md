# External playback

## NexStream

Set `NEXSTREAM_API_KEY` in the server process or local `.env` to the browser embed key issued for the deployment domain. Set `NIGHTFRAME_NEXSTREAM_RIGHTS_FILE` to a private manifest using the format below with `"provider": "nexstream"`. Include only approved, available editions and reference the provider authorization. If one agreement covers multiple titles, their entries can share its approval reference. Nightframe generates the embed URLs from these TMDB coordinates without additional media source registrations. Existing registrations retain their individual controls. Restart after changing the manifest.

NexStream requires the domain-locked key in the iframe URL, where viewers can inspect it. Store only the keyless URL and exclude playback response bodies and iframe URLs from logging and telemetry. The iframe sends the embedding origin for domain validation. Use provider-enforced or trusted hosting-layer territory controls for public deployments with limited territorial rights. The manifest checks Nightframe’s configured catalogue region.

The documented `progress` parameter accepts a starting position. NexStream does not document playback events for the parent page, so Nightframe cannot record new NexStream progress through this adapter. [NexStream API documentation](https://api.codespecters.com/)

Nightframe can resolve a registered external player alongside an independent native source. Vidy is disabled by default. Its public docs describe integration and contain no title-level distribution authorization or published licensing terms sufficient to approve the offered catalogue. The documentation’s demo title and ID examples demonstrate route structure. They provide no playback or rights verification for Nightframe. [Vidy Embed API reference](https://www.vidy.st/#docs)

## Supported routes

| Nightframe mapping | Vidy route |
| --- | --- |
| Exact TMDB movie | `/movie/{tmdbId}` |
| Exact TMDB episode | `/tv/{tmdbId}/{season}/{episode}` |
| AniList episode, season 0 in Nightframe | `/anime/{anilistId}/{episode}` |
| AniList film | `/anime/{anilistId}/1` |
| Cartoon | Use its exact TMDB movie or episode identity |

The adapter uses the documented `color`, `progress` and `autoplay` parameters. The frame’s native controls own in-player seeking and fullscreen. Nightframe’s episode selector and Auto next run outside the iframe so that each progress event is associated with one known title and episode. The bridge handles documented playback events. Historical data posted by the iframe is ignored. A frame load or poster leaves playback unconfirmed.

## Rights approval and activation

Before configuring a live source, obtain written permission for the exact title and edition, each territory, the intended embed domain and use, and any expiry or revocation process. Confirm the player’s final origin, same-origin routing behavior, browser support, and the operation of its controls under the restrictions below using an authorized full-length title. The current server-wide catalogue region alone cannot enforce viewer location.

An operator with verified rights can set the server process variable `NIGHTFRAME_VIDY_RIGHTS_FILE` to an operator-controlled JSON file outside the repository. Each grant identifies one exact title or episode and expires at the stated UTC time. Use a private reference to the underlying rights document. The operator remains responsible for its validity. Restart the server after editing or removing the manifest. A missing, malformed, expired, or out-of-region grant closes the source, even if a stored browser attestation still exists.

This schematic entry shows the format. Its expiry is intentionally in the past.

```json
{
  "version": 1,
  "provider": "vidy",
  "grants": [
    {
      "identifier": "tmdb-tv-9900001",
      "season": 2,
      "episode": 3,
      "regions": ["US"],
      "expires_at": "2000-01-01T00:00:00Z",
      "approval_reference": "Internal agreement reference"
    }
  ]
}
```

Use `null` for both coordinates on a film. In the protected **Media sources** admin panel, register the canonical `https://www.vidy.st` path with its exact catalogue target, rights record, streaming permission and attribution. Verify the complete approved edition in the browser before recording the existing embed attestation. Keep the native source registered independently. No rights manifest is shipped with the application.

## Browser isolation

Watch pages allow the canonical provider origin only while the configured region has a current grant. The iframe uses a sandbox without top-navigation, form, or popup permissions, delegates fullscreen and media permissions to the exact host, and sends no referrer. The frame receives no Nightframe account or session data. When playback resumes, the provider receives the one saved media position in seconds.

Incoming events must come from the actual iframe window and exact origin. The adapter rejects oversized or malformed JSON, unsupported event types, negative or excessive durations and positions, mismatched runtimes, and premature completion. Progress goes through the existing Nightframe account or guest history APIs. The browser cannot independently identify a replacement video served within the provider’s own origin. Provider approval must therefore cover that operational behavior. Unapproved origins cannot become trusted event senders. Network or startup failures show retry and an independent source when available.

All NF-006C browser verification used a controlled HTTPS-origin fixture that played authorized local media files. It exercised Nightframe’s resolver and UI against Vidy’s documented event contract. It does not attest to any live Vidy playback or licensing.
