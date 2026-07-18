from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENVIRONMENT: str = "development"  # set to "production" to enforce hardening
    DATABASE_URL: str = "sqlite:///./gop.db"
    SECRET_KEY: str = "dev-only-change-me"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30           # short-lived access token
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7              # refresh/session lifetime
    IDLE_TIMEOUT_MINUTES: int = 60                  # session dies after inactivity
    CORS_ORIGINS: str = "*"

    # ---- rate limiting (in-memory; per-process) ----
    LOGIN_RATE_MAX: int = 6                          # attempts per window per IP+email
    LOGIN_RATE_WINDOW_SECONDS: int = 300
    MUTATION_RATE_MAX: int = 120                     # write requests per window per IP
    MUTATION_RATE_WINDOW_SECONDS: int = 60
    # HSTS header (only meaningful behind TLS); off by default for local http
    ENABLE_HSTS: bool = False

    ADMIN_EMAIL: str = "admin@gop.pk"
    ADMIN_PASSWORD: str = "Admin@12345"

    # DEV/DEMO ONLY. Real deployments push gauge data to /api/atg/ingest.
    ATG_SIMULATOR: bool = True
    # Writing ~3,900 readings every 15s floods the DB and slows everything.
    # Tick every 5 minutes and only refresh a rotating sample of tanks per tick,
    # so every tank still updates regularly but write volume drops ~99%.
    ATG_TICK_SECONDS: int = 300
    ATG_SAMPLE_PER_TICK: int = 400
    # Bound tank_readings so analytics stay fast: keep the newest N readings per
    # tank (enough for the history chart); prune every PRUNE_EVERY_TICKS ticks.
    READING_RETENTION_PER_TANK: int = 150
    PRUNE_EVERY_TICKS: int = 12

    # ---- uploads (depot images) ----
    # Stored OUTSIDE the app package. Relative paths resolve against backend/.
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_MB: int = 5

    # ---- route planning ----
    # Real road routing via OSRM (keyless). The public demo server is rate
    # limited and NOT for production — point this at your own OSRM instance.
    # If unreachable, routing degrades to straight-line and says so.
    OSRM_BASE_URL: str = "https://router.project-osrm.org"
    # Optional: enables the Google Directions provider (not implemented yet).
    GOOGLE_MAPS_API_KEY: str = ""
    ROUTE_AVG_SPEED_KMH: float = 50.0  # only used for the straight-line fallback ETA

    # Known insecure placeholder secrets that must never run in production.
    _DEFAULT_SECRETS = {"dev-only-change-me", "change-me-to-a-long-random-string", "", "secret", "changeme"}

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() in ("production", "prod")

    @property
    def secret_is_default(self) -> bool:
        return self.SECRET_KEY.strip() in self._DEFAULT_SECRETS

    @property
    def cors_list(self) -> list[str]:
        if self.CORS_ORIGINS.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def upload_path(self):
        from pathlib import Path
        p = Path(self.UPLOAD_DIR)
        if not p.is_absolute():
            p = Path(__file__).resolve().parents[1] / p  # backend/<UPLOAD_DIR>
        return p


settings = Settings()
