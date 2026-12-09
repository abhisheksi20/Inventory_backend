from pathlib import Path

import pytest

from services.inventory.domain.errors import DomainError
from services.inventory.infrastructure.media.local_store import LocalMediaStore


def test_media_store_rejects_a_path_outside_the_root(tmp_path: Path) -> None:
    store = LocalMediaStore(tmp_path)
    with pytest.raises(DomainError, match="path"):
        store.open("../secret.txt")
