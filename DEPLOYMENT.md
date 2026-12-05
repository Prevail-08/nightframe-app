# Deploy Nightframe over HTTPS

For a temporary public portfolio site on a free subdomain, see the [Render demo](FREE-DEMO.md). That deployment resets its SQLite data when it sleeps or restarts. The VPS setup below keeps the persistent database volume.

Run one Nightframe application container and one Caddy container on a small Linux VPS with Docker Engine and the Compose plugin. A basic DigitalOcean Droplet or a comparable VPS is sufficient for a portfolio deployment where the browser streams large files from an authorized CDN. Match the plan's transfer allowance to expected traffic if serving video locally. [DigitalOcean Droplets](https://www.digitalocean.com/pricing/droplets)

Caddy handles automatic public TLS, the HTTP-to-HTTPS redirect, and the same-origin reverse proxy. App and administrator sessions have Secure, HttpOnly cookies. The Python listener is private to Compose, and its production mode checks the configured hostname and a proxy secret before serving a request. Caddy replaces client-supplied proxy authentication and client IP headers. This setup assumes direct connections to Caddy. Keep the DNS record DNS-only if using a provider with optional proxying. [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https)

## First deployment

1. Provision a Linux VPS with [Docker Engine and the Compose plugin](https://docs.docker.com/engine/install/). Point an A record for your public hostname at the VPS and allow inbound TCP 80 and 443 at the provider firewall. Restrict SSH to your administration address where practical. Publish an AAAA record only when the VPS accepts inbound IPv6.
2. Create an empty GitHub repository. From the Nightframe source directory, add its URL as your Git remote and push the current branch. The release excludes media binaries, credentials, and private databases.

   ```sh
   git remote add origin https://github.com/YOUR-USERNAME/nightframe.git
   git push -u origin HEAD:main
   ```

3. On the VPS, clone and configure the application.

   ```sh
   git clone https://github.com/YOUR-USERNAME/nightframe.git
   cd nightframe
   mkdir -p media
   umask 077
   cp .env.production.example .env.production
   openssl rand -hex 32
   nano .env.production
   ```

   Put the random string in `NIGHTFRAME_PROXY_TOKEN`. Set `NIGHTFRAME_DOMAIN` to the hostname and `NIGHTFRAME_PUBLIC_ORIGIN` to `https://` followed by the same hostname. Add a TMDB read token for full discovery. AniList and TVmaze need no application key. `NIGHTFRAME_REGION` affects catalogue listings and configured media eligibility. It serves as a site-wide setting.

4. Build, install the available archival titles, and create an administrator. Review [media rights and delivery](PORTFOLIO-MEDIA.md) first. For a reproducible first deployment, copy `nightframe/media/portfolio` from `nightframe-portfolio-media.zip` and `nightframe/media/open` from `nightframe.zip` into the VPS project's `media/` directory. Add `--local-only` to the install command to register the bundled feature and archival episode without using the archival CDN. If deploying with the open-film media from the project ZIP, run the second command below to register the bundled short films and Caminandes episodes, too.

   ```sh
   docker compose --env-file .env.production build --pull app
   docker compose --env-file .env.production run --rm --no-deps app \
     python app.py --data /data --media /app/media --empty install-portfolio-media
   docker compose --env-file .env.production run --rm --no-deps app \
     python app.py --data /data --media /app/media --empty install-open-hd --local-only
   docker compose --env-file .env.production run --rm --no-deps app \
     python app.py --data /data --empty create-admin librarian
   docker compose --env-file .env.production up -d
   ```

5. Confirm readiness and public routing, then run one playback and account smoke check from outside the server.

   ```sh
   docker compose --env-file .env.production ps
   curl -fsS https://nightframe.example.com/healthz
   curl -I http://nightframe.example.com/
   ```

   Expect `{"status": "ready"}` and an HTTPS redirect. Open the homepage, watch and seek one film from **Watch Now**, then sign up and verify the watchlist from a second browser. Open `/admin` to test your new administrator. The container health check verifies the compiled entry point and the initialized database without querying media hosts or metadata APIs.

## Persistence and updates

SQLite uses WAL on the named database volume. It contains administrator accounts, public user accounts, the catalogue, watchlists, and viewing progress. Keep a single app instance for this release. The Caddy volumes retain TLS state. Regular updates preserve all three volumes.

```sh
git pull --ff-only
docker compose --env-file .env.production up -d --build
docker compose --env-file .env.production ps
```

Take a consistent backup using SQLite's backup API. Store the output in private, encrypted storage.

```sh
umask 077
docker compose --env-file .env.production exec -T app python -c 'import sqlite3; src=sqlite3.connect("/data/catalog.sqlite3"); dst=sqlite3.connect("/tmp/nightframe-backup.sqlite3"); src.backup(dst); dst.close(); src.close()'
docker compose --env-file .env.production cp app:/tmp/nightframe-backup.sqlite3 ./nightframe-backup.sqlite3
docker compose --env-file .env.production exec -T app rm /tmp/nightframe-backup.sqlite3
```

To restore, stop both services, copy the validated backup to the database volume using a one-off app container, and remove any old WAL/SHM files from that same database while the services are stopped. Take a separate backup of the current database before replacing it. Restart both services and verify `/healthz`. Remove the named volumes only for an intentional reset.

## Credentials and media operations

- Keep `.env.production`, SMTP credentials, administrative passwords, and SQLite backups private. A fresh deployment creates no default administrator.
- Registration, sign-in, watchlists, and playback progress work with mail disabled. Configure the SMTP settings in `.env.production` to offer verification and password reset. Production mode rejects the developer email outbox.
- Approved external video URLs are resolved through the existing media resolver and played directly in the browser. Use a direct HTTPS CDN with byte ranges, correct video types, and CORS for authorized CDN downloads. Local files in the read-only `media/` mount support ranges and attachment downloads. Keep this option for a small catalogue or move larger files to your own authorized delivery origin.
- App request logs omit URLs in production. Internal errors return a generic status and message. Use `docker compose --env-file .env.production logs --tail 100 app caddy` to diagnose startup and upstream failures.

## Vercel and managed hosting

The compiled React assets can be served by Vercel. The current Python server and writable SQLite volume need a separate persistent service on that architecture. Vercel Functions provide temporary writable scratch space and are a poor fit for this existing server. A separate frontend introduces an extra proxy and cookie configuration for the same-origin API. Compose keeps deployment and session behavior aligned with local development. Render is another option if you select a paid web service with a persistent disk and adapt the entry point to that service's ingress. [Vercel Functions filesystem](https://vercel.com/docs/functions/runtimes#file-system-support), [Render persistent disks](https://render.com/docs/disks)
