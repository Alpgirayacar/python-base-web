"""Application settings, read only from environment variables (docs/security.md, Secrets)."""

from typing import Literal

from pydantic import Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "test", "production"]
MIN_SECRET_LENGTH = 32


class ConfigurationError(RuntimeError):
    """Raised at startup when required settings are missing or invalid.

    The message names the settings, never their values.
    """


class Settings(BaseSettings):
    # env_ignore_empty: `NAME=` in .env or `${NAME:-}` in compose counts as not set. Otherwise an
    # empty TURNSTILE_SECRET_KEY would be an empty secret and switch the captcha on without one.
    model_config = SettingsConfigDict(extra="ignore", frozen=True, env_ignore_empty=True)

    app_name: str = "atakerarthouse"
    environment: Environment = "local"
    database_url: str
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # --- sessions and forms (docs/security.md, AuthN) ---
    # Signs the CSRF tokens and the short-lived sign-in flow cookie. At least 32 random characters:
    # scripts/set_env.py --security.
    session_secret: SecretStr
    # Where browsers reach the application; the Google redirect URI is built from it.
    public_base_url: str = "http://127.0.0.1:8000"
    # Absolute lifetime and idle timeout of an admin session.
    session_hours: int = Field(default=12, ge=1, le=24)
    session_idle_minutes: int = Field(default=120, ge=5, le=720)
    # Off only for local plain-http work; production refuses it.
    secure_cookies: bool = True

    # --- Google sign-in (OIDC authorization code + PKCE) ---
    google_client_id: str = ""
    google_client_secret: SecretStr | None = None
    # Local only: a button on the login page signs in as a super admin without Google.
    auth_dev_login: bool = False
    # The first super admins (comma-separated), added at start-up only while there is no user.
    initial_superadmins: str = ""
    # Requests per minute per client address on the sign-in endpoints.
    auth_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)

    # --- file store ---
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_dir: str = "/data/files"
    # Where browsers read stored files; file url = this + "/" + key.
    storage_public_base_url: str = "http://127.0.0.1:8000/media"
    storage_endpoint_url: str | None = None
    storage_access_key: SecretStr | None = None
    storage_secret_key: SecretStr | None = None
    storage_bucket: str = "atakerarthouse"
    storage_region: str = "auto"
    image_max_mb: int = Field(default=5, ge=1, le=50)
    audio_max_mb: int = Field(default=100, ge=1, le=2000)
    document_max_mb: int = Field(default=20, ge=1, le=200)

    # --- public site ---
    # Contact form captcha (Cloudflare Turnstile). Unset: not checked (a warning is logged).
    turnstile_site_key: str = ""
    turnstile_secret_key: SecretStr | None = None
    # Keys the visitor hash (article views, daily visits): no IP is ever stored.
    view_salt: SecretStr
    # The public path prefix of an article, also used for the redirect written on a slug change.
    article_path_prefix: str = "/articles"
    # Messages per minute per client address on the contact form.
    contact_rate_limit_per_minute: int = Field(default=5, ge=1, le=1000)

    # --- visitor numbers: Cloudflare Web Analytics (spec 0002) ---
    # The site does not count visits itself; the admin dashboard and the kept daily history ask
    # Cloudflare (token: Account Analytics Read). All three or nothing; without them the dashboard
    # says how to turn it on and the history task does not run.
    cloudflare_api_token: SecretStr | None = None
    cloudflare_account_id: str = ""
    cloudflare_web_analytics_site_tag: str = ""
    # Cloudflare's "automatic setup" puts the Web Analytics beacon into every page it proxies; true
    # lets that one script (and its reports) through the CSP of the public pages. False: the CSP
    # blocks it and Cloudflare counts nothing.
    cloudflare_web_analytics_beacon: bool = False

    @model_validator(mode="after")
    def _check(self) -> Settings:
        for name in ("session_secret", "view_salt"):
            value: SecretStr = getattr(self, name)
            if len(value.get_secret_value()) < MIN_SECRET_LENGTH:
                raise ValueError(f"{name} is too short")
        if self.environment == "production" and (self.auth_dev_login or not self.secure_cookies):
            raise ValueError("auth_dev_login must be off and secure_cookies on in production")
        if not self.article_path_prefix.startswith("/") or self.article_path_prefix == "/":
            raise ValueError("article_path_prefix must be a path like /articles")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def dev_login_enabled(self) -> bool:
        return self.auth_dev_login and not self.is_production

    @property
    def initial_superadmin_list(self) -> list[str]:
        return [
            part.strip().lower() for part in self.initial_superadmins.split(",") if part.strip()
        ]


def load_settings() -> Settings:
    """Build settings from the environment or fail with the names of the bad settings."""
    try:
        return Settings()
    except ValidationError as exc:
        names = sorted(
            {str(error["loc"][0]).upper() if error["loc"] else "SETTINGS" for error in exc.errors()}
        )
        # `from None` drops the original exception, whose text may contain the values.
        raise ConfigurationError("Missing or invalid settings: " + ", ".join(names)) from None
