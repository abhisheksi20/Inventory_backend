from __future__ import annotations

import hashlib
import time
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

import httpx

from services.inventory.core.config import Settings
from services.inventory.domain.errors import DomainError
from services.inventory.infrastructure.media.local_store import (
    LocalMediaStore,
    validate_image_bytes,
)

_PREFIX = "cloudinary:"


def sign_upload(params: dict[str, str], api_secret: str) -> str:
    payload = "&".join(f"{key}={params[key]}" for key in sorted(params))
    return hashlib.sha1(f"{payload}{api_secret}".encode()).hexdigest()


def cloudinary_credentials(settings: Settings) -> tuple[str, str, str] | None:
    parsed = urlparse(settings.cloudinary_url) if settings.cloudinary_url else None
    api_key = settings.cloudinary_api_key or (parsed.username if parsed else "")
    api_secret = settings.cloudinary_api_secret or (parsed.password if parsed else "")
    cloud_name = parsed.hostname if parsed and parsed.hostname else ""
    if not api_key or not api_secret or not cloud_name:
        return None
    return api_key, api_secret, cloud_name


class CloudinaryMediaStore:
    def __init__(
        self,
        api_key: str,
        api_secret: str,
        cloud_name: str,
        folder: str,
        local: LocalMediaStore | None = None,
    ) -> None:
        self._api_key = api_key
        self._api_secret = api_secret
        self._cloud_name = cloud_name
        self._folder = folder.strip() or "vyapaar"
        self._local = local

    def save(self, tenant_id: UUID, media_id: UUID, data: bytes) -> tuple[str, str]:
        content_type = validate_image_bytes(data)
        public_id = f"{self._folder}/{tenant_id}/{media_id}"
        body = self._post(
            "image/upload",
            {"public_id": public_id, "timestamp": str(int(time.time()))},
            files={"file": ("image", data, content_type)},
        )
        stored = body.get("public_id")
        if not isinstance(stored, str) or not stored:
            raise DomainError("image upload failed")
        return f"{_PREFIX}{stored}", content_type

    def delete(self, stored_name: str) -> None:
        public_id = _public_id(stored_name)
        if public_id is None:
            if self._local is not None:
                self._local.delete(stored_name)
            return
        try:
            self._post(
                "image/destroy",
                {"public_id": public_id, "timestamp": str(int(time.time()))},
                files=None,
            )
        except DomainError:
            return

    def open(self, stored_name: str) -> Path:
        if _public_id(stored_name) is not None or self._local is None:
            raise DomainError("media is hosted remotely")
        return self._local.open(stored_name)

    def delivery_url(self, stored_name: str) -> str | None:
        public_id = _public_id(stored_name)
        if public_id is None:
            return None
        return f"https://res.cloudinary.com/{self._cloud_name}/image/upload/{public_id}"

    def _post(
        self,
        action: str,
        params: dict[str, str],
        files: dict[str, tuple[str, bytes, str]] | None,
    ) -> dict:
        payload = {
            **params,
            "api_key": self._api_key,
            "signature": sign_upload(params, self._api_secret),
        }
        try:
            response = httpx.post(
                f"https://api.cloudinary.com/v1_1/{self._cloud_name}/{action}",
                data=payload,
                files=files,
                timeout=30,
            )
        except httpx.HTTPError as exc:
            raise DomainError("image upload failed") from exc
        if response.status_code >= 400:
            raise DomainError(_error_message(response))
        body = response.json()
        if not isinstance(body, dict):
            raise DomainError("image upload failed")
        return body


def _public_id(stored_name: str) -> str | None:
    if not stored_name.startswith(_PREFIX):
        return None
    return stored_name.removeprefix(_PREFIX)


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return "image upload failed"
    error = body.get("error") if isinstance(body, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    if isinstance(message, str) and message:
        return message
    return "image upload failed"
