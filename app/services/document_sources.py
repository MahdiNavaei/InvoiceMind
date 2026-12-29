from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any


TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def read_document_source(
    file_path: str,
    *,
    ocr_languages: str,
    ocr_timeout_seconds: int,
    max_pdf_pages: int,
    max_image_pixels: int,
) -> dict[str, Any]:
    path = Path(file_path)
    if not path.is_file():
        return _unavailable("input_missing")
    suffix = path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return _read_plain_text(path)
    if suffix == ".pdf":
        return _read_text_pdf(path, max_pdf_pages=max_pdf_pages)
    if suffix in IMAGE_SUFFIXES:
        return _read_image(
            path,
            languages=ocr_languages,
            timeout_seconds=ocr_timeout_seconds,
            max_image_pixels=max_image_pixels,
        )
    return _unavailable("unsupported_format", suffix=suffix)


def _read_plain_text(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return _unavailable("text_read_failed")
    if not text:
        return _unavailable("empty_text")
    page = {"page": 1, "text": text, "width": None, "height": None, "words": []}
    return {
        "text": text,
        "provider": "plain_text_reader",
        "confidence": 1.0,
        "details": {"source_kind": "text", "page_count": 1, "pages": [page]},
    }


def _read_text_pdf(path: Path, *, max_pdf_pages: int) -> dict[str, Any]:
    try:
        from pypdf import PdfReader
    except ImportError:
        return _unavailable("pdf_reader_not_installed")
    try:
        reader = PdfReader(str(path), strict=False)
        if reader.is_encrypted:
            return _unavailable("encrypted_pdf_unsupported")
        page_count = len(reader.pages)
        if page_count == 0:
            return _unavailable("pdf_has_no_pages")
        if page_count > max_pdf_pages:
            return _unavailable("pdf_page_limit_exceeded", page_count=page_count, page_limit=max_pdf_pages)

        pages: list[dict[str, Any]] = []
        for index, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if not page_text:
                return _unavailable(
                    "pdf_page_has_no_text_layer",
                    page=index,
                    page_count=page_count,
                )
            pages.append(
                {
                    "page": index,
                    "text": page_text,
                    "width": float(page.mediabox.width),
                    "height": float(page.mediabox.height),
                    "words": [],
                }
            )
    except Exception as exc:  # noqa: BLE001
        return _unavailable("pdf_parse_failed", error=exc.__class__.__name__)

    return {
        "text": "\n\n".join(page["text"] for page in pages),
        "provider": "pypdf_text_reader",
        "confidence": 1.0,
        "details": {"source_kind": "text_pdf", "page_count": len(pages), "pages": pages},
    }


def _read_image(
    path: Path,
    *,
    languages: str,
    timeout_seconds: int,
    max_image_pixels: int,
) -> dict[str, Any]:
    try:
        from PIL import Image
        import pytesseract
    except ImportError as exc:
        return _unavailable("image_ocr_dependency_missing", dependency=exc.name)

    try:
        with Image.open(path) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > max_image_pixels:
                return _unavailable("image_pixel_limit_exceeded", width=width, height=height)
            rgb = image.convert("RGB")
            data = pytesseract.image_to_data(
                rgb,
                lang=languages,
                output_type=pytesseract.Output.DICT,
                timeout=timeout_seconds,
            )
    except Exception as exc:  # noqa: BLE001
        return _unavailable(
            "tesseract_timeout" if "timeout" in exc.__class__.__name__.lower() else "image_ocr_failed",
            error=exc.__class__.__name__,
            languages=languages,
        )

    grouped: dict[tuple[int, int, int], list[dict[str, Any]]] = defaultdict(list)
    confidences: list[float] = []
    text_values = data.get("text", [])
    for i, raw_text in enumerate(text_values):
        word = str(raw_text or "").strip()
        if not word:
            continue
        try:
            confidence = float(data.get("conf", [])[i])
            left = int(data.get("left", [])[i])
            top = int(data.get("top", [])[i])
            word_width = int(data.get("width", [])[i])
            word_height = int(data.get("height", [])[i])
            block = int(data.get("block_num", [])[i])
            paragraph = int(data.get("par_num", [])[i])
            line_number = int(data.get("line_num", [])[i])
        except (IndexError, TypeError, ValueError):
            continue
        if confidence < 0 or word_width <= 0 or word_height <= 0:
            continue
        confidences.append(max(0.0, min(1.0, confidence / 100.0)))
        grouped[(block, paragraph, line_number)].append(
            {
                "text": word,
                "confidence": round(max(0.0, min(1.0, confidence / 100.0)), 4),
                "bbox": {"x": left, "y": top, "width": word_width, "height": word_height},
            }
        )

    lines: list[str] = []
    words: list[dict[str, Any]] = []
    for key in sorted(grouped):
        line_words = grouped[key]
        line = " ".join(word["text"] for word in line_words)
        line_start = sum(len(previous) + 1 for previous in lines)
        cursor = line_start
        for word in line_words:
            word["start"] = cursor
            word["end"] = cursor + len(word["text"])
            cursor = word["end"] + 1
            words.append(word)
        lines.append(line)

    text = "\n".join(lines).strip()
    if not text:
        return _unavailable("image_ocr_returned_no_text", languages=languages)
    page = {"page": 1, "text": text, "width": width, "height": height, "words": words}
    confidence = sum(confidences) / len(confidences) if confidences else 0.0
    return {
        "text": text,
        "provider": "tesseract",
        "confidence": round(confidence, 4),
        "details": {
            "source_kind": "image_ocr",
            "languages": languages,
            "page_count": 1,
            "pages": [page],
        },
    }


def _unavailable(reason: str, **details: Any) -> dict[str, Any]:
    return {
        "text": "",
        "provider": "unavailable",
        "confidence": 0.0,
        "details": {"reason": reason, **details},
    }
