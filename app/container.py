"""Composition root: the one place that picks concrete implementations from the settings."""

import logging

from app.core.clock import Clock
from app.core.config import Settings
from app.integrations.captcha import CaptchaVerifier, DisabledCaptcha, TurnstileVerifier
from app.integrations.cloudflare import CachedCloudflare, CloudflareAnalyticsClient
from app.integrations.google_oauth import GoogleOAuthClient
from app.integrations.identity import GoogleIdTokenVerifier
from app.integrations.storage import FileStorage
from app.integrations.storage.local import LocalFileStorage
from app.integrations.storage.s3 import S3FileStorage
from app.repositories.base import Database
from app.service.documents import DocumentImporter
from app.service.files.validators import (
    MB,
    AudioValidator,
    DocumentValidator,
    ImageValidator,
    ValidatorRegistry,
)
from app.service.registry import Dependencies, ServiceContainer
from app.service.text import HtmlSanitizer, SlugGenerator

logger = logging.getLogger("app.container")


def build_storage(settings: Settings) -> FileStorage | None:
    if settings.storage_backend == "local":
        return LocalFileStorage(settings.storage_local_dir)
    if not (
        settings.storage_endpoint_url
        and settings.storage_access_key
        and settings.storage_secret_key
    ):
        logger.warning("file store not configured: uploads answer 503")
        return None
    return S3FileStorage(
        endpoint_url=settings.storage_endpoint_url,
        access_key=settings.storage_access_key.get_secret_value(),
        secret_key=settings.storage_secret_key.get_secret_value(),
        bucket=settings.storage_bucket,
        region=settings.storage_region,
    )


def build_captcha(settings: Settings) -> CaptchaVerifier:
    if settings.turnstile_secret_key is None:
        logger.warning("TURNSTILE_SECRET_KEY is not set: the contact form is not captcha-checked")
        return DisabledCaptcha()
    return TurnstileVerifier(settings.turnstile_secret_key.get_secret_value())


def build_oauth(settings: Settings) -> GoogleOAuthClient:
    secret = settings.google_client_secret
    client = GoogleOAuthClient(
        settings.google_client_id, secret.get_secret_value() if secret else None
    )
    if not client.configured:
        logger.warning("GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET not set: Google sign-in is off")
    return client


def build_cloudflare(settings: Settings) -> CachedCloudflare | None:
    token = settings.cloudflare_api_token
    # An empty or blank CLOUDFLARE_API_TOKEN line is no token: the dashboard then says how to turn
    # it on instead of showing Cloudflare refusing an empty key.
    if token is None or not token.get_secret_value().strip() or not settings.cloudflare_account_id:
        return None
    client = CloudflareAnalyticsClient(
        token.get_secret_value(),
        settings.cloudflare_account_id,
        settings.cloudflare_web_analytics_site_tag,
    )
    return CachedCloudflare(client)


def build_container(settings: Settings, *, storage: FileStorage | None = None) -> ServiceContainer:
    clock = Clock()
    sanitizer = HtmlSanitizer(settings.storage_public_base_url)
    client_ids = [settings.google_client_id] if settings.google_client_id else []
    deps = Dependencies(
        settings=settings,
        database=Database(settings.database_url),
        clock=clock,
        storage=storage if storage is not None else build_storage(settings),
        validators=ValidatorRegistry(
            [
                ImageValidator(settings.image_max_mb * MB),
                AudioValidator(settings.audio_max_mb * MB),
                DocumentValidator(settings.document_max_mb * MB),
            ]
        ),
        identity=GoogleIdTokenVerifier(client_ids),
        oauth=build_oauth(settings),
        captcha=build_captcha(settings),
        slugs=SlugGenerator(),
        sanitizer=sanitizer,
        importer=DocumentImporter(sanitizer),
        cloudflare=build_cloudflare(settings),
    )
    return ServiceContainer(deps)
