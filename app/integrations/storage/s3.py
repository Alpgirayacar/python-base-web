"""S3-compatible FileStorage: SeaweedFS in development, Cloudflare R2 (or any S3) live.

The only module that imports boto3 (FD-3). Path-style addressing works for both. Errors are
reported by type only, so no key, address or credential reaches a log or a response.
"""

from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.integrations.storage.base import FileStorage, StorageError, safe_download_name

TIMEOUT_SECONDS = 10
# Keys are random and never reused, so a stored file never changes: browsers may keep it.
CACHE_CONTROL = "public, max-age=31536000, immutable"


class S3FileStorage(FileStorage):
    def __init__(
        self,
        *,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        region: str = "auto",
    ) -> None:
        self._bucket = bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=Config(
                s3={"addressing_style": "path"},
                connect_timeout=TIMEOUT_SECONDS,
                read_timeout=TIMEOUT_SECONDS,
                retries={"max_attempts": 2},
            ),
        )

    def put(
        self, key: str, data: bytes, content_type: str, download_name: str | None = None
    ) -> None:
        extra: dict[str, Any] = {"ContentType": content_type, "CacheControl": CACHE_CONTROL}
        if download_name:
            extra["ContentDisposition"] = (
                f'attachment; filename="{safe_download_name(download_name)}"'
            )
        try:
            self._client.put_object(Bucket=self._bucket, Key=key, Body=data, **extra)
        except ClientError as exc:
            if _code(exc) != "NoSuchBucket":
                raise StorageError(f"upload failed: {_code(exc)}") from None
            # A fresh local store (SeaweedFS) has no bucket yet; a live bucket is made beforehand.
            self._create_bucket()
            self._retry_put(key, data, extra)
        except BotoCoreError as exc:
            raise StorageError(f"upload failed: {type(exc).__name__}") from None

    def delete(self, key: str) -> None:
        try:
            self._client.delete_object(Bucket=self._bucket, Key=key)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"delete failed: {_reason(exc)}") from None

    def get(self, key: str) -> bytes:
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=key)
            return bytes(response["Body"].read())
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"read failed: {_reason(exc)}") from None

    def _retry_put(self, key: str, data: bytes, extra: dict[str, Any]) -> None:
        try:
            self._client.put_object(Bucket=self._bucket, Key=key, Body=data, **extra)
        except (ClientError, BotoCoreError) as exc:
            raise StorageError(f"upload failed: {_reason(exc)}") from None

    def _create_bucket(self) -> None:
        try:
            self._client.create_bucket(Bucket=self._bucket)
        except (ClientError, BotoCoreError) as exc:
            if not (isinstance(exc, ClientError) and _code(exc) == "BucketAlreadyOwnedByYou"):
                raise StorageError(f"bucket create failed: {_reason(exc)}") from None


def _code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", "unknown"))


def _reason(exc: Exception) -> str:
    return _code(exc) if isinstance(exc, ClientError) else type(exc).__name__
