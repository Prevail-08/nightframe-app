# Nightframe

Nightframe is a streaming catalogue and media player for films, television, anime and cartoons. It brings provider discovery, a curated **Watch Now** library, and browser playback into one responsive interface. Signed-in viewers can save a watchlist and pick up a title or episode on another device.

[Free HTTPS demo](FREE-DEMO.md) · [Persistent deployment](DEPLOYMENT.md) · [Portfolio media and rights](PORTFOLIO-MEDIA.md) · [Accounts and synchronization](ACCOUNTS.md)

[Content Acquisition workflow](CONTENT-ACQUISITION.md) · [Provider research](CONTENT-PROVIDERS.md)

[External playback and rights approval](EXTERNAL-PLAYERS.md)

## Features

- Browse and search TMDB, AniList and TVmaze metadata alongside a local catalogue. Upcoming releases and official trailers have distinct listings.
- Watch complete, verified films and episodes from **Watch Now**, with runtime labels that distinguish shorts, features and archival episodes. The player supports seeking, episode navigation, subtitles, and actual rendition selection when available.
- Download media with explicit download permission. Viewers can choose verified file qualities when several exist.
- Register, sign in, build a watchlist and resume viewing across browsers. Guest viewing works with local browser storage.
- Manage titles, episodes, genres, categories, and approved media sources through a separate, authenticated administrator workspace.

## Stack and architecture

Python 3.10+ and SQLite serve the application and its API. React, TypeScript and Vite build the discovery and player interface. HTML, CSS and vanilla JavaScript power the shared shell and admin workspace. hls.js plays supported HLS sources.

The browser uses a single origin for the UI, account sessions, and APIs. The backend stores catalogue, session and library records in SQLite and verifies approved media sources. Local media supports HTTP ranges, and the browser fetches eligible external media directly from its delivery origin. In production Caddy terminates HTTPS and proxies the private Python service.

## Screenshots

[Desktop homepage](docs/screenshots/desktop.png) · [Mobile homepage](docs/screenshots/mobile.png) · [Full-length player](docs/screenshots/player.png)

With the local catalogue installed, the homepage starts with a decoded still from a playable title. Provider slides join the carousel as their feeds arrive. Incoming artwork is prepared before each transition.

## Run locally

Install Python 3.10 or newer and open a terminal in this project directory. The release ZIP includes the compiled frontend. From a Git clone, first build it with the Node.js commands below.

```sh
python app.py install-portfolio-media
python app.py create-admin librarian
python app.py serve
```

The project ZIP includes Blender's open shorts and the compiled UI. The companion `nightframe-portfolio-media.zip` adds the complete *Sita Sings the Blues* and an archival episode of *The Big Picture*. Extract both ZIPs into the same parent directory, then run `python app.py install-portfolio-media --local-only` from `nightframe` to register the bundled feature and episode. The regular install command also checks available archival sources.

To reproduce the separately reviewed archive catalogue, run `python app.py install-reviewed-catalogue`. Its source-controlled manifest includes exact film and episode editions and runs fresh media checks before publication. The `--allow-noncommercial` flag adds editions limited to an eligible noncommercial deployment. See [territories, rights, and installation](CONTENT-ACQUISITION.md#install-the-reviewed-catalogue).

On Windows, use `py -3` in place of `python` if your Python installation uses the launcher. Set a password of 12–128 characters at the prompt. The public catalog is at [127.0.0.1:8000](http://127.0.0.1:8000/) and the admin workspace is at [/admin](http://127.0.0.1:8000/admin). Stop the server with Ctrl+C.

### Build the frontend

For frontend development use Node.js 20.19+ or 22.12+ with npm. From the directory containing `app.py`:

```sh
npm ci --prefix web
npm run check --prefix web
npm run build --prefix web
```

Python serves the generated build under `/ui/`, including the lazily loaded HLS player. During development run `npm run watch --prefix web` in a separate terminal and refresh the Python preview after a build. Provider environment variables stay in the Python server. See the [free Render demo](FREE-DEMO.md) for a temporary portfolio link or [Deployment](DEPLOYMENT.md) for persistent hosting, [Playback API](PLAYBACK-API.md) for playback, and [Downloads and HD media](DOWNLOADS.md) for delivery details.

### Enable TMDB

From the directory containing `app.py`, copy `.env.example` to `.env`. On Windows, use `Copy-Item .env.example .env`. On macOS or Linux, use `cp .env.example .env`. Open the new file in a local editor and paste your TMDB **API Read Access Token** immediately after `TMDB_READ_TOKEN=`, with no `Bearer` prefix. If you have only the v3 API key, use `TMDB_API_KEY=` and leave `TMDB_READ_TOKEN` blank. Set `NIGHTFRAME_REGION` to a two-letter country code for the upcoming movie query and TV schedule. It defaults to `US`.

Save the file and restart `python app.py serve`. Open `/?kind=movie&mode=trending` and check that the list loads. Process environment variables take precedence over the local file. Keep `.env` private. The example, browser code, error responses and distributable archive contain no credentials. AniList and TVmaze use their public APIs and need no keys.

### Discovery and playback

Use **Movies**, **Series**, **Anime**, and **Cartoons** to browse provider lists. **Content** also offers an **Animated movies** filter. The available sorts and genre filters depend on the provider and list. Search defaults to TMDB movies and TV, with a separate Anime option for AniList and matching local entries below. **Schedule** shows a country's TV listings or a day's AniList entries. Anime schedule dates use UTC and timestamps display in the viewer's timezone.

Provider records use namespaced IDs. Japanese-language animation in TMDB browse results is routed to the separate AniList discovery surface using TMDB language and animation metadata. This is a classification heuristic, and it does not establish an identity match. TVmaze and TMDB TV records can be linked by an exact external ID. Similar names alone never trigger a merge. The existing local catalog is independently curated.

Release status, trailers, full-length streams, and downloads are independent. **Play** is offered when a local file or a verified authorized source is available. TMDB, AniList and TVmaze supply metadata and artwork. Map an approved video to the exact title or episode from **Media sources** in the admin area to enable full-length playback. Upcoming titles can offer **Watch trailer** when the provider lists one.

The web player saves position, duration, episode identity, completion and last-watched time after playback starts. A signed-in account synchronizes this library across devices. Continue watching includes in-progress local and mapped provider titles. The player supports seeking, 10-second skips, WebVTT, speed, mute and fullscreen. HLS uses the actual manifest renditions, with Auto and manual quality controls when several variants are available. Single-file sources play at their encoded quality. Hosted embeds use the provider's player and manage progress independently.

For a fresh database without demo titles, run `python app.py --empty create-admin librarian` as the first command. This still creates the default categories and genres. The initialization option only affects new databases. Use `python app.py --data path/to/data serve --port 8080` for a separate data directory or port. Set the same `--data` option when creating accounts for that instance.

## Manage the catalog

1. Sign in at `/admin`. Choose **Add title** or **Edit**.
2. Enter the metadata and select any genres. For episodic categories, add the season and episode numbers and names. Add a direct video now, or save the metadata first and use **Media sources** to register verified playback.
3. Add a poster URL or local file path. A title with no poster uses a default background. Use the category and genre panels to add, rename, or remove entries. Move titles before deleting their category. Deleting a genre removes its assignments.
4. Open the public catalog to check the result. Deleting a title also removes its episode records. Media files can be reused and are managed manually.

### Media sources

1. Open **Media sources** in `/admin`. Search the selected catalogue, choose the exact title ID and select its episode, if applicable.
2. Enter an authorized MP4, WebM, HLS manifest or approved embed. Provide a rights record, optional public attribution, and any regional limits or expiry. Add WebVTT tracks as `language | path` and video dimensions when known. Streaming, downloading and offline viewing have separate switches.
3. Save and select **Verify source**. Verification inspects the source, records the date and reports errors. Verify again after editing or changing a file at the same URL. Embeds require an administrator to confirm actual browser playback.
4. Preview from the catalogue’s **Play** button. The watch page offers **Use another source** when the resolver has another compatible verified source.

Place local files under `media/` and enter forward-slash paths such as `features/my-movie.mp4`. The browser plays remote assets directly. Enter HTTPS URLs on an explicitly configured origin in `NIGHTFRAME_MEDIA_ORIGINS`. For HLS use finite, unencrypted VOD playlists whose resources use relative paths within the same package. Remote HLS and captions need browser CORS access, and progressive assets should support byte ranges. See [Playback API](PLAYBACK-API.md) for eligibility, embedding and production delivery limits.

Use `--media path/to/folder` before `serve` to designate another media folder. Copy `media/films` and `media/open` to retain all of the bundled films and their artwork. Existing installations with the legacy samples also use `media/demo`. These files and the compiled frontend are in the release archive. The Git checkout omits the large binary media and requires a frontend build.

## Project layout

```text
app.py              CLI entry point
backend/
  server.py         HTTP routes, API, static files and video ranges
  discovery.py      Read-only discovery routes and cross-provider resolution
  providers.py      TMDB, AniList and TVmaze adapters with normalized title/episode models
  provider_http.py  Server-side configuration, timeouts, caching and rate-limit backoff
  admin.py          Authentication and protected catalog operations
  catalog.py        Queries and input validation
  media_sources.py  Exact title and episode mappings, selection and admin operations
  media_probe.py    Bounded verification of approved media
  media_starters.py Installer for the bundled open-film sources
  migrations/       Versioned SQLite migrations
  storage.py        Database initialization and password hashing
  schema.sql        Tables and foreign keys
  demo.py           Open-film catalog seed data
frontend/           Public HTML, CSS and vanilla JavaScript
web/                Type-checked React homepage, title details, player and Vite build
shared/             Framework-independent TypeScript API models and design tokens
admin/              Admin HTML, CSS and vanilla JavaScript
tests/              Provider mapping, validation and HTTP error tests
media/films/        Blender Studio artwork and bundled Big Buck Bunny MP4
media/open/         Full open films, two Caminandes episodes and adaptive HLS
media/demo/         Assets for the original starter catalog
instance/           SQLite database, created on first run
```

## Design choices

A standard-library HTTP server and SQLite make this a single-process, loopback-only application for local use. The database stores one category and any number of genres per title. Categories control whether titles support episodes, and episodes are ordered by season and number. Posters and videos use URLs or filesystem references, so there is no upload, transcoding, or remote proxy.

The frontend calls the same-origin JSON API. Read endpoints are `GET /api/catalog?q=&category=&genre=` and `GET /api/titles/{id}`. Filter values are category and genre IDs. Protected endpoints are under `/api/admin/` and validate JSON fields server-side. Administrator passwords use salted scrypt hashes. The database holds hashed, expiring session tokens, and browser mutations use a same-origin request header with an HttpOnly, SameSite cookie. The site is designed for local HTTP. Internet hosting would require a production server and HTTPS configuration.

Provider calls use HTTPS and allowlisted upstream hosts. Each provider has a bounded in-memory cache, request coalescing under a provider lock, and a cooldown on upstream limits or failures. SQLite stores source records plus minimal display fields for explicitly mapped titles and episodes. Discovery results are cached in memory. The process binds to loopback. A public deployment will need a production HTTP layer and HTTPS.

Run the backend checks from the project directory with `python -m unittest discover -s tests -v` and frontend type checks with `npm run check --prefix web`. To back up a local instance, stop the server and copy `instance/catalog.sqlite3` and your media folder.

## Data providers

- TMDB requires attribution for noncommercial use and a commercial arrangement where applicable. The app credits TMDB on `/credits` using the approved logo and notice. [TMDB FAQ](https://developer.themoviedb.org/docs/faq) · [TMDB rate limits](https://developer.themoviedb.org/docs/rate-limiting)
- AniList is queried on demand for public metadata. The app uses a short-lived process cache with no bulk collection or persistent provider mirror. [AniList terms](https://docs.anilist.co/guide/terms-of-use) · [AniList rate limits](https://docs.anilist.co/guide/rate-limiting)
- TVmaze public data is attributed with its CC BY-SA license. The schedule is scoped to the configured country's TV listings. [TVmaze API, rate limits and licensing](https://www.tvmaze.com/api)

## Open film credits

The archive includes eight works with their original credits intact. The films use H.264/AAC playback encodes. Big Buck Bunny additionally has a compact adaptive HLS package and an optional English attribution cue for demonstrating WebVTT. The artwork is credited to the relevant open movie projects. The Caminandes poster is cropped from Llamigos. Gran Dillama is distributed under CC BY-SA 3.0. HD delivery uses the original publishers or a separate optional media pack.

- [Big Buck Bunny project](https://studio.blender.org/projects/big-buck-bunny/) and [original download](https://download.blender.org/peach/bigbuckbunny_movies/BigBuckBunny_320x180.mp4.zip). © 2008 Blender Foundation. [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)
- Elephants Dream © 2006 Blender Foundation and Netherlands Media Art Institute. [Open project release](https://orange.blender.org/press/), [CC BY 2.5](https://creativecommons.org/licenses/by/2.5/)
- Sintel © 2010 Blender Foundation. [Open project release](https://durian.blender.org/about/), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)
- Tears of Steel © 2012 Blender Foundation. [Open project release](https://mango.blender.org/about/), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)
- Caminandes: Gran Dillama © 2013 Blender Institute. [Source and license record](https://commons.wikimedia.org/wiki/File:Caminandes,_Gran_Dillama_-_Blender_Foundation.webm), [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)
- Caminandes: Llamigos © 2016 Blender Institute. [Creator’s release](https://www.youtube.com/watch?v=SkVqJ1SGeL0), [CC BY 3.0 license record](https://commons.wikimedia.org/wiki/File:Caminandes_3_-_Llamigos_-_Blender_Animated_Short.webm)
- Caminandes: Llama Drama © 2013 Pablo Vázquez, Beorn Leonard and Francesco Siddi. [Creator and license record](https://commons.wikimedia.org/wiki/File:Caminandes-_Llama_Drama_-_Short_Movie.ogv), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)
- Spring © 2019 Blender Foundation. [Open release](https://studio.blender.org/projects/spring/pages/about/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

