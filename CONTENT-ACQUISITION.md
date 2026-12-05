# Content Acquisition

Nightframe separates discovery, rights review, media inspection, and publication. A search result never creates a public playback mapping. An administrator can work through the queue in **Admin → Content Acquisition**. The public catalogue continues to use the existing playback and download APIs.

Create a local administrator with `python app.py create-admin YOUR_USERNAME` and open `/admin`. The command prompts for a password. Use the same `--data` directory as the server when running against a custom database. Set `NIGHTFRAME_YOUTUBE_API_KEY` in the server process environment to enable YouTube Data API search.

## Discover and review

1. Search an archive or enter its exact item ID. A lookup can return an existing candidate. Provider and source IDs, rights claims, description, dates, available formats, and reported runtimes are retained as provenance. Unknown metadata stays empty.
2. Compare the archive edition and its visual and audio contents with the rights evidence. A title-level public-domain determination may leave a new score, colorization, translation, artwork, or restoration protected. Record the publisher's conditions, attribution, territorial clearance, licence URL, and expiry. Public-domain findings require explicit territories and independent evidence. Record noncommercial and no-derivatives restrictions when applicable. For share-alike works, review whether distributing an adaptation would trigger the licence's terms. The workflow offers the reviewed media as-is.
3. Choose a new local entry or select a verified existing ID. TMDB, AniList, TVmaze and IMDb identifiers can inform a match. The resolver validates exact season and episode coordinates against the target catalogue. Text, year, runtime, and creator signals help review uncertain matches. Confirm even a seemingly exact match against evidence before publishing. For an episodic work, enter its series title and episode title separately. Add a missing local episode to its existing series in **Manage catalog** before mapping it in Content Acquisition.
4. Save the review, verify the source, then open its preview. Start playback and test a midpoint seek. The browser records the observed runtime and encoded display dimensions. An approved official embed uses human confirmation in the official player because the host controls cross-origin playback. Confirm that the work is complete and that the uploader has authority to offer the embed. Downloads and offline access are unavailable for official embeds.
5. Publish a verified candidate individually or queue independently tested candidates for a batch. Every item is rechecked against its stored revision, source, rights expiry, and duplicates. A failed item leaves the other verified approvals intact. Source publication is transactional. **Reject candidate** records a reason. **Withdraw source** disables its public mappings and preserves the audit history.

## Providers and media delivery

| Provider | Discovery and provenance |
| --- | --- |
| Internet Archive | Advanced Search and Item Metadata APIs. File metadata may include runtime, dimensions, audio, subtitles, and byte size. Uploader licence statements are claims. Delivery host must be independently reviewed and explicitly allowlisted if its exact HTTPS origin is absent. |
| Wikimedia Commons | MediaWiki search and TimedMediaHandler VideoInfo. Original assets and supported progressive transcodes use the formats and dimensions reported by the service. Nightframe still measures the selected rendition and reviews its file-specific rights. |
| Library of Congress | JSON/YAML API in JSON mode for National Screening Room search and Library item lookup. A narrow cache of inspected official National Film Registry public-domain editions supports exact lookups when the catalogue API is blocked or rate-limited. Cached items are labeled and their asset URLs still go through the live media verifier. |
| YouTube | Data API v3 search and exact video details use optional `NIGHTFRAME_YOUTUBE_API_KEY`. Exact lookup can use public oEmbed metadata without a key. The privacy-enhanced official player handles authorized embedding. No manifest extraction, download, or offline access is implemented. |

Official sources: [Internet Archive developer resources](https://archive.org/developers/), [MediaWiki VideoInfo](https://www.mediawiki.org/wiki/Extension:TimedMediaHandler#API), [Library of Congress API](https://www.loc.gov/apis/), [National Screening Room](https://www.loc.gov/collections/national-screening-room/), [LOC public-domain Registry selections](https://www.loc.gov/free-to-use/public-domain-films-from-the-national-film-registry/), [YouTube player parameters](https://developers.google.com/youtube/player_parameters), [YouTube Data API](https://developers.google.com/youtube/v3/docs/videos/list).

The pipeline performs bounded range requests against a safe origin and pins connections to checked public IP addresses. Allowed escapes cover spaces and parentheses in catalogue filenames. Encoded path separators, dot segments, redirects, URL credentials, query tokens and private DNS results remain disallowed. MP4 and WebM verification checks signatures, encoded dimensions, identified codec and runtime, with a bounded MP4 metadata read when the file starts with its media payload. It checks a nonzero byte range to support seeking. Reviewed WebVTT files must use the approved host and pass the caption check. HLS reuses finite manifest and resource validation, with actual runtime and dimensions confirmed by the browser. Downloads additionally require the stored permission and either matching local bytes or verified credential-free CDN CORS. A temporary fetch failure or missing CORS keeps the download unavailable.

## Maintenance

Run these from the project root, with the same `--data` and `--media` directories used by the server. Metadata requests use a cache, serialized per-provider traffic, a minimum interval between uncached calls, and provider rate-limit backoff. A search hydrates at most eight items.

```sh
python app.py acquire discover --provider commons --query "Within Our Gates"
python app.py acquire lookup --provider loc --query mbrs00047382
python app.py acquire recheck
python app.py acquire recheck --include-existing
```

Scheduled or manual runs stage discovery results for review. Recheck processes a bounded batch in oldest-check order. It records failed probes, disables missing or changed editions, and handles expired licences and explicit provider removal. Temporary provider failures receive an audit entry and remain eligible for another check. Existing sources can be included without modifying their rights records. Playback-source changes need a new review of the replacement. A rights dispute or policy change can require immediate manual withdrawal even when the file still responds.

## Install the reviewed catalogue

The source-controlled [catalogue manifest](backend/reviewed_catalogue.json) contains public edition metadata, exact media addresses, title and episode coordinates, rights evidence, attribution, territories, expiry when applicable, and dated playback observations. It excludes user and administrator data. Use it to reproduce NF-006 and NF-006B independently of a SQLite backup.

```sh
# Use the same data directory and configured region as the deployed server.
python app.py --data ./instance install-reviewed-catalogue

# A separate local installation for a genuinely noncommercial review.
python app.py --data ./review-instance --empty install-reviewed-catalogue --allow-noncommercial
python app.py --data ./review-instance --empty serve --port 8016
```

The default skips editions carrying noncommercial licences. Each new installation also skips editions outside the configured catalogue region. For an eligible edition, the installer repeats the current origin, codec, size, runtime, byte-range and download checks through the existing resolver, compares the result to the reviewed rendition, and sends eligible entries through batch approval. It reuses exact series coordinates and leaves existing catalogue data in place. A file or rights check may fail independently of other editions. Inspect the command's result for unavailable sources and rerun after a temporary outage. Already published entries are idempotent. Rejected or withdrawn local candidates stay closed.

The latest manifest includes contemporary independent film, nonfiction, authored animation, independent anime, and archival series. Catalogue thumbnails are representative stills from the reviewed editions. Public-domain decisions are limited to the listed territories. Each source exposes only the permissions that survived technical verification. Use the normal provider recheck workflow as part of operation after installation.

## Territorial and Nigerian requirements

`NIGHTFRAME_REGION` is a server-wide catalogue and resolver setting. Account region preferences affect external discovery listings. Neither value authenticates a viewer's location. For permanent distribution, use country decisions from a trusted ingress, enforce them on playback resolution and download authorization, and use an authorized CDN that also enforces the restriction for every playlist and segment. Reject unknown locations for restricted titles. Direct public archive URLs remain public at their origin. A U.S. public-domain finding does not establish clearance for Nigeria or elsewhere.

Nigeria's Copyright Act 2022 section 11 identifies exclusive rights for audiovisual works, including reproduction, communication to the public, and on-demand access, subject to the Act's exceptions. The NFVCB publishes film classification requirements and an Online Exhibition Licence for streaming services. Before a permanent launch serving Nigerian audiences, confirm the operator's applicable licence category, title-by-title classification, rights evidence, display obligations, and any exceptions with the Board and Nigerian counsel. Portfolio use alone does not establish an exception. [Nigerian Copyright Act, section 11](https://www.copyright.gov.ng/CopyrightAct/CopyrightAct2023FinalPublication1.pdf#page=10), [NFVCB classification and licensing](https://nfvcb.gov.ng/)

## Mobile readiness

Existing shared clients receive the same MIME type, source permissions, subtitles and quality information. Prefer AVC/AAC MP4 or finite HLS where the distributor authorizes those renditions. Test VP8, VP9 and AV1 by device and browser because hardware and platform support differ. Use the official host player for embeds and respect its progress, background playback and offline limitations. No native app changes are required by this release.
