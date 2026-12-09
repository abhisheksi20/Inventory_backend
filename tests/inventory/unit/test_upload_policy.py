from services.inventory.domain.errors import DomainError
from services.inventory.domain.uploads import next_attempt
from services.inventory.infrastructure.media.local_store import validate_image_bytes

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def test_validate_image_accepts_png_and_rejects_empty_or_gif() -> None:
    assert validate_image_bytes(PNG) == "image/png"
    try:
        validate_image_bytes(b"")
    except DomainError as exc:
        assert exc.message == "image is required"
    else:
        raise AssertionError("empty image was accepted")
    try:
        validate_image_bytes(b"GIF89a")
    except DomainError as exc:
        assert "JPEG" in exc.message
    else:
        raise AssertionError("gif was accepted")


def test_validation_failure_is_not_retried() -> None:
    action, delay, message = next_attempt(0, DomainError("image must be JPEG, PNG, or WebP"))
    assert action == "fail"
    assert delay is None
    assert message == "image must be JPEG, PNG, or WebP"


def test_transient_failure_backs_off_then_stops() -> None:
    assert next_attempt(0, RuntimeError("database down"))[1] == 5_000
    assert next_attempt(1, RuntimeError("database down"))[1] == 30_000
    assert next_attempt(2, RuntimeError("database down"))[1] == 120_000
    assert next_attempt(3, RuntimeError("database down"))[1] == 120_000
    action, delay, message = next_attempt(4, RuntimeError("database down"))
    assert action == "fail"
    assert delay is None
    assert message == "image processing failed"
