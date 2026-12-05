# Free public portfolio demo

Use the included Render Blueprint to create a temporary HTTPS site on an `onrender.com` address. A purchased domain is unnecessary. The demo boots with the complete *Sita Sings the Blues* and *The Big Picture: Special Forces*. The Docker build fetches those exact authorized files and checks their SHA-256 digests. Startup installs both locally, so playback, downloads, catalogue artwork and the opening hero can work independently of the metadata APIs.

**Temporary data.** Free Render web services have no persistent disk. Accounts, watchlists, viewing progress and any other database edits reset when the instance sleeps, restarts or redeploys. The demo shows that warning on the site. It starts a fresh SQLite database and keeps the media in the image. The [persistent VPS deployment](DEPLOYMENT.md) retains those records on its existing SQLite volume. [Render free-tier documentation](https://render.com/docs/free)

## Deploy from GitHub

1. Create an empty GitHub repository and push the Nightframe project root containing `render.yaml` and `Dockerfile.render`. A checkout is enough. The media ZIP and private database stay outside Git.

   ```sh
   git remote add origin https://github.com/YOUR-USERNAME/nightframe.git
   git push -u origin HEAD:main
   ```

2. Open the [Render Dashboard](https://dashboard.render.com/). Choose **New → Blueprint**, connect the GitHub repository, and use its `main` branch and root `render.yaml`. Confirm the web service plan is **Free** and apply the Blueprint. Render builds `Dockerfile.render`, checks `/healthz`, and provides an HTTPS address. If you create a Web Service manually, choose **Docker**, set the Dockerfile path to `./Dockerfile.render`, choose **Free**, and set the health check path to `/healthz`. [Render Blueprints](https://render.com/docs/infrastructure-as-code), [Docker on Render](https://render.com/docs/docker)
3. Optionally add your TMDB API Read Access Token as the `TMDB_READ_TOKEN` environment variable in the Render dashboard and redeploy. The browser never receives that value. Local search and Watch Now work without credentials. TMDB movie and series discovery require a valid token. AniList and TVmaze use their public APIs. Use a demo account with an address you can discard. Email verification and password recovery are disabled on this profile.
4. When the service shows **Live**, use its generated HTTPS address. Check `/healthz`, open **Watch Now**, and verify a title starts and seeks. Register a disposable viewer from the public site to check sign-in. The service comes up without an administrator account.

## Hosting limits and alternatives

- **Render Free** sleeps after 15 idle minutes and can take about a minute to wake. The workspace receives 750 free instance hours per month. Build minutes and outbound bandwidth are shared workspace allowances. Media is sent with HTTP range support and large transfers count toward bandwidth. Render may suspend a free service for unusually high service-initiated traffic, including heavy external API use. Leave payment details unset if you want exceeded allowances to suspend rather than incur charges. Initial image builds require connectivity to the Internet Archive and standard package registries. [Render free-tier documentation](https://render.com/docs/free)
- **Koyeb Free** can run a small web container and sleeps after one idle hour. Its free instance cannot attach a volume, so it has the same SQLite persistence constraint. [Koyeb free instances](https://www.koyeb.com/docs/reference/instances#free-instances)
- **Vercel** can serve the compiled frontend. Its function runtime uses temporary writable scratch space, so preserving the existing Python service and SQLite would require a separate persistent backend. Free Render Postgres expires after 30 days and would require an application database migration. [Vercel function runtimes](https://vercel.com/docs/functions/runtimes#file-system-support), [Render free databases](https://render.com/docs/free#free-postgres)

For a portfolio submission, share the generated HTTPS address with the [project README](README.md) and demo recording. Open the URL before a live review so any startup delay happens before the presentation.
