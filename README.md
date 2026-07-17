# Gas & Oil Pakistan — Retail Network Intelligence

Fuel retail network platform: GIS map, tank management, dynamic fuel products,
inventory ledger, Automatic Tank Gauging (ATG), audit trail and executive analytics.

- **Backend** — FastAPI + SQLAlchemy + PostgreSQL, JWT auth, role-based access
- **Frontend** — Leaflet + vanilla JS/CSS (no build step), responsive down to mobile
- **Data** — 1,256 real retail outlets, 19 depots, ~3,900 tanks seeded on first boot

---

## ⚠️ Read this before you show anyone tank numbers

The `ATG_SIMULATOR` flag ships **enabled** so the platform is demonstrable out of the box.
While it is on, **every tank level, water reading, temperature and density is synthetic**.
The UI shows an amber `ATG SIMULATED` badge in the header whenever this is the case.

**Do not make dispatch or procurement decisions from simulated readings.**

To go live:

1. Set `ATG_SIMULATOR=false`.
2. Point your ATG / SCADA controllers at `POST /api/atg/ingest`:

```json
{ "readings": [
  { "tank_id": 42, "volume": 18450.0, "water_mm": 3.2,
    "temperature_c": 31.4, "density": 0.834 }
]}
```

The badge flips to a green `ATG LIVE`, and every gauge, KPI and alert in the
system is driven by your real hardware. No other change is required.

---

## Quick start

### Docker (recommended)

```bash
cp backend/.env.example backend/.env     # edit SECRET_KEY and ADMIN_PASSWORD
docker compose up --build
```

Open <http://localhost:8000>. API docs at <http://localhost:8000/docs>.

### Local (no Docker)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # DATABASE_URL=sqlite:///./gop.db works out of the box
uvicorn app.main:app --reload
```

First boot creates the schema, seeds the network and creates the admin user
from `ADMIN_EMAIL` / `ADMIN_PASSWORD`. Sign in with those.

---

## Can't log in?

The admin account comes from `ADMIN_EMAIL` / `ADMIN_PASSWORD` in **`backend/.env`**
(that file must sit in `backend/`, not the project root). `.env` is authoritative:
change the password there and restart, and the account is updated automatically.

If you're still locked out, recover without deleting the database:

```bash
python -m app.cli reset-password --email admin@gop.pk --password NewPass@123
python -m app.cli list-users        # see who exists
```

## Python version

Use **Python 3.11 / 3.12 / 3.13**. On Python 3.14 some packages have no prebuilt
wheels yet and pip will try to compile them from source (which needs Rust and a
C++ toolchain). If `psycopg` fails to install and you only need local dev, use:

```bash
pip install -r requirements-dev.txt      # SQLite only, no PostgreSQL driver
```

## Roles

| Role | Can do |
|---|---|
| **viewer** | Read the map, dashboards, tanks, analytics |
| **manager** | + Create/edit products, tanks, transactions; reassign tanks; ingest ATG |
| **admin** | + Manage users, delete tanks, **override the empty-tank rule** |

A manager can be scoped to one site via `site_id`; leave it null for network-wide access.

---

## Business rules enforced by the API

- **Tank reassignment requires an empty tank.** A non-empty tank returns `409`.
  Only an **admin** may override, and the residual litres + override flag are
  written to `tank_assignments` and the audit log. This is a contamination control —
  don't loosen it without a real operational reason.
- **A product cannot be deleted** while it has transaction history or is assigned
  to a tank (`409`). Disable it instead.
- **Every** product change, tank change and stock movement writes an audit entry.

---

## Fuel products are data, not code

Nothing about Petrol/Diesel/HOBC is hardcoded. The three seeded products are ordinary
rows — rename, recolour, reprice, disable, delete or add unlimited products at runtime
through the UI or `/api/products`. No code change is ever needed for a new fuel type.

---

## Key endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/login` | Get a JWT |
| `GET  /api/sites/map` | Lightweight marker payload (supports `?product_id=`) |
| `GET  /api/sites/{id}/dashboard` | Everything the site drawer needs, one round trip |
| `POST /api/tanks/{id}/reassign` | Change a tank's product (empty-tank rule) |
| `POST /api/atg/ingest` | **Real gauge feed lands here** |
| `GET  /api/analytics/overview` | Network KPIs |
| `GET  /api/analytics/by-product` | One KPI card per fuel product |
| `GET  /api/analytics/alerts` | Tanks at/below critical level |
| `GET  /api/audit` | Audit trail |

Full interactive docs: `/docs`.

---

## Production checklist

- [ ] `SECRET_KEY` — long and random (`openssl rand -hex 32`)
- [ ] `ADMIN_PASSWORD` — changed from the default
- [ ] `ATG_SIMULATOR=false` and a real gauge feed wired to `/api/atg/ingest`
- [ ] `CORS_ORIGINS` — your actual domain, not `*`
- [ ] PostgreSQL (not SQLite), with backups
- [ ] HTTPS in front (nginx / Caddy / your platform's TLS)
- [ ] Consider Alembic for migrations — the app currently uses `create_all`,
      which creates tables but does not migrate schema changes.

## Performance

Aggregation runs in SQL, not Python, and the map endpoint returns only marker
fields. Measured on the seeded network (1,275 sites / 3,893 tanks):

| Endpoint | Time |
|---|---|
| `/api/sites/map` | ~42 ms |
| `/api/sites/{id}/dashboard` | ~17 ms |
| `/api/analytics/overview` | ~19 ms |

The frontend bulk-adds markers into a clustered layer with `chunkedLoading`, so the
map stays smooth as the network grows.
