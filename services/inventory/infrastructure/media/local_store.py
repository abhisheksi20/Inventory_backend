from __future__ import annotations

from pathlib import Path
from typing import Protocol
from uuid import UUID

from services.inventory.domain.errors import DomainError

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGES = 5


class ImageStore(Protocol):
    def save(self, tenant_id: UUID, media_id: UUID, data: bytes) -> tuple[str, str]:
        """Store image bytes and return the stored name and content type."""

    def delete(self, stored_name: str) -> None:
        """Remove a stored image."""

    def open(self, stored_name: str) -> Path:
        """Return a local file path for a stored image."""

    def delivery_url(self, stored_name: str) -> str | None:
        """Return a remote URL when the image is not stored locally."""

_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def validate_image_bytes(data: bytes) -> str:
    if not data:
        raise DomainError("image is required")
    if len(data) > MAX_IMAGE_BYTES:
        raise DomainError("image must be at most 5 MB")
    return detect_image_type(data)


def detect_image_type(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise DomainError("image must be JPEG, PNG, or WebP")


class LocalMediaStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def save(self, tenant_id: UUID, media_id: UUID, data: bytes) -> tuple[str, str]:
        if len(data) > MAX_IMAGE_BYTES:
            raise DomainError("image must be at most 5 MB")
        content_type = detect_image_type(data)
        relative = f"{tenant_id}/{media_id}{_TYPES[content_type]}"
        path = self._resolve(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return relative, content_type

    def save_incoming(self, tenant_id: UUID, job_id: UUID, data: bytes) -> str:
        relative = f"incoming/{tenant_id}/{job_id}"
        path = self._resolve(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return relative

    def delivery_url(self, stored_name: str) -> str | None:
        del stored_name
        return None

    def open(self, stored_name: str) -> Path:
        path = self._resolve(stored_name)
        if not path.is_file():
            raise DomainError("media was not found")
        return path

    def delete(self, stored_name: str) -> None:
        path = self._resolve(stored_name)
        if path.is_file():
            path.unlink()

    def _resolve(self, stored_name: str) -> Path:
        if not stored_name or ".." in Path(stored_name).parts:
            raise DomainError("media path is invalid")
        path = (self.root / stored_name).resolve()
        if not path.is_relative_to(self.root):
            raise DomainError("media path is invalid")
        return path
