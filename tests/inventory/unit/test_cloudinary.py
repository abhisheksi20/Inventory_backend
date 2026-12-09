import hashlib
from pathlib import Path

from services.inventory.infrastructure.media.cloudinary import CloudinaryMediaStore, sign_upload
from services.inventory.infrastructure.media.local_store import LocalMediaStore


def test_signature_sorts_parameters() -> None:
    digest = sign_upload({"timestamp": "1", "public_id": "a/b"}, "secret")
    expected = hashlib.sha1(b"public_id=a/b&timestamp=1secret").hexdigest()
    assert digest == expected


def test_delivery_url_uses_the_stored_public_id() -> None:
    store = CloudinaryMediaStore("key", "secret", "cloud", "vyapaar")
    url = store.delivery_url("cloudinary:vyapaar/tenant/image")
    assert url == "https://res.cloudinary.com/cloud/image/upload/vyapaar/tenant/image"
    assert store.delivery_url("tenant/local.jpg") is None


def test_older_local_files_still_open(tmp_path: Path) -> None:
    local = LocalMediaStore(tmp_path)
    relative = "tenant/old.png"
    path = tmp_path / relative
    path.parent.mkdir()
    path.write_bytes(b"png")
    store = CloudinaryMediaStore("key", "secret", "cloud", "vyapaar", local)
    assert store.open(relative) == path.resolve()
