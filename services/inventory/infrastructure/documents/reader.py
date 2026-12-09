from __future__ import annotations

from io import BytesIO

from services.inventory.domain.document_capture import MAX_DOCUMENT_BYTES
from services.inventory.domain.errors import DomainError
from services.inventory.infrastructure.media.local_store import detect_image_type


def read_document(data: bytes) -> str:
    if not data:
        raise DomainError("document is required")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise DomainError("document must be at most 5 MB")
    if data.startswith(b"%PDF"):
        return _pdf_text(data)
    detect_image_type(data)
    return _image_text(data)


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages[:3]]
    except PdfReadError as exc:
        raise DomainError("document could not be read") from exc
    text = "\n".join(pages).strip()
    if len(text) < 15:
        raise DomainError("this PDF has no selectable text. Upload a photo of the page")
    return text


_engine = None


def _ocr_engine():
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _engine = RapidOCR()
    return _engine


def _image_text(data: bytes) -> str:
    try:
        engine = _ocr_engine()
    except ImportError as exc:
        raise DomainError("photo reading is unavailable") from exc

    try:
        import numpy as np
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise DomainError("photo reading is unavailable") from exc

    try:
        image = Image.open(BytesIO(data)).convert("RGB")
        result, _elapsed = engine(np.array(image))
    except (UnidentifiedImageError, OSError) as exc:
        raise DomainError("the photo could not be read") from exc
    except Exception as exc:
        raise DomainError("the photo could not be read") from exc
    lines = [item[1] for item in result or [] if len(item) > 1 and isinstance(item[1], str)]
    text = "\n".join(lines).strip()
    if not text:
        raise DomainError("no product lines could be read")
    return text
