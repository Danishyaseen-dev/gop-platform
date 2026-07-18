# Deploying Gas & Oil Pakistan (GO)

The app is one container: FastAPI serves the API **and** the frontend, SQLite
needs no external services, and startup migrates + seeds itself. Any host that
runs a Dockerfile can run it.

## Option 1 — Render (recommended free demo, ~5 minutes)

1. Push this folder to a GitHub repo.
2. On [render.com](https://render.com): **New + → Blueprint**, pick the repo —
   it reads `render.yaml` automatically.
3. In the dashboard set `ADMIN_PASSWORD` (the blueprint deliberately doesn't
   store it in git). `SECRET_KEY` is auto-generated.
4. Deploy. Sign in at `https://<name>.onrender.com` with your admin email/password.

**Free-plan reality:** the service sleeps after ~15 min idle (first request
takes ~30–60 s to wake), and the disk is **ephemeral** — the SQLite DB and
uploaded images reset on every deploy/restart. The app reseeds itself so the
demo always comes back working, but manual readings/uploads are not durable.
For persistence: attach a paid disk mounted at `/data`, or create a free
Postgres instance (Render/Neon/Supabase) and set `DATABASE_URL` to it.

## Option 2 — Hugging Face Spaces (free, good for showing people)

1. Create a **Docker** Space, upload this folder (or link the repo).
2. In Space settings → Variables: `ENVIRONMENT=production`, `ADMIN_EMAIL`,
   `ADMIN_PASSWORD`, and a secret `SECRET_KEY`.
3. Spaces inject `PORT` automatically; the Dockerfile honours it.

Same ephemeral-disk caveat as Render. Sleeps after ~48 h idle.

## Option 3 — Oracle Cloud "Always Free" VM (free forever, real persistence)

The only genuinely free option where data survives restarts (needs a credit
card for signup but is not charged). On an Always-Free ARM VM:

```bash
sudo docker build -t go-platform -f backend/Dockerfile .
sudo docker run -d --name go-platform --restart unless-stopped \
  -p 80:8000 -v go-platform-data:/data \
  -e ENVIRONMENT=production \
  -e SECRET_KEY="$(openssl rand -base64 48)" \
  -e ADMIN_EMAIL=admin@gop.pk -e ADMIN_PASSWORD='YourStrongPassword!' \
  go-platform
```

The named volume `go-platform-data` keeps the DB and uploads across restarts and
upgrades. Put Caddy or an Oracle load balancer in front for HTTPS, then set
`ENABLE_HSTS=true`.

## Not suitable

- **Vercel / Netlify / Cloudflare Pages** — serverless; this app needs a
  long-running process (background simulator, SQLite writes, uploads).
- **PythonAnywhere free** — no ASGI support.

## Environment variables that matter in production

| Variable | Set to |
|---|---|
| `ENVIRONMENT` | `production` (the app **refuses to boot** with a default `SECRET_KEY`) |
| `SECRET_KEY` | long random string (`python -c "import secrets;print(secrets.token_urlsafe(48))"`) |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | first-boot admin login |
| `ENABLE_HSTS` | `true` once behind HTTPS |
| `ATG_SIMULATOR` | `true` for demo data; `false` when real gauges feed `/api/atg/ingest` |
| `DATABASE_URL` | defaults to SQLite at `/data/gop.db` in the container; set a Postgres URL to use managed Postgres |
| `OSRM_BASE_URL` | defaults to the public OSRM demo (rate-limited); point at your own OSRM for production routing |
