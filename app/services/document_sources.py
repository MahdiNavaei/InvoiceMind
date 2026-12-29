from __future__ import annotations

from collections import defaultdict
import csv
import io
from pathlib import Path
import struct
import subprocess
from typing import Any


TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp"}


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
    dimensions = _image_dimensions(path)
    if dimensions is None:
        return _unavailable("image_dimensions_unsupported", languages=languages)
    width, height = dimensions
    if width <= 0 or height <= 0 or width * height > max_image_pixels:
        return _unavailable("image_pixel_limit_exceeded", width=width, height=height)
    requested_languages = [language.strip() for language in languages.split("+") if language.strip()]
    if not requested_languages:
        return _unavailable("ocr_language_configuration_empty")
    try:
        language_check = subprocess.run(
            ["tesseract", "--list-langs"],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=min(timeout_seconds, 5),
        )
    except FileNotFoundError:
        return _unavailable("tesseract_not_installed", requested_languages=requested_languages)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        return _unavailable("tesseract_languages_unavailable", error=exc.__class__.__name__)
    available_languages = {
        line.strip()
        for line in language_check.stdout.splitlines()
        if line.strip() and not line.lower().startswith("list of available languages")
    }
    selected_languages = [language for language in requested_languages if language in available_languages]
    missing_languages = [language for language in requested_languages if language not in available_languages]
    if not selected_languages:
        return _unavailable(
            "ocr_language_packs_missing",
            requested_languages=requested_languages,
            missing_languages=missing_languages,
            available_languages=sorted(available_languages),
        )
    effective_languages = "+".join(selected_languages)
    command = [
        "tesseract",
        str(path),
        "stdout",
        "-l",
        effective_languages,
        "--psm",
        "6",
        "-c",
        f"max_image_dimension={max(width, height)}",
        "tsv",
    ]
    try:
        completed = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_seconds,
        )
    except FileNotFoundError:
        return _unavailable("tesseract_not_installed", languages=languages)
    except subprocess.TimeoutExpired:
        return _unavailable("tesseract_timeout", languages=languages, timeout_seconds=timeout_seconds)
    except (OSError, subprocess.CalledProcessError) as exc:
        return _unavailable("image_ocr_failed", error=exc.__class__.__name__, languages=languages)

    grouped: dict[tuple[int, int, int], list[dict[str, Any]]] = defaultdict(list)
    confidences: list[float] = []
    try:
        rows = csv.DictReader(io.StringIO(completed.stdout), delimiter="\t")
        for row in rows:
            word = str(row.get("text") or "").strip()
            if not word or row.get("level") != "5":
                continue
            confidence = float(row.get("conf", "-1"))
            left, top = int(row["left"]), int(row["top"])
            word_width, word_height = int(row["width"]), int(row["height"])
            block = int(row["block_num"])
            paragraph = int(row["par_num"])
            line_number = int(row["line_num"])
            if confidence < 0 or word_width <= 0 or word_height <= 0:
                continue
            normalized_confidence = max(0.0, min(1.0, confidence / 100.0))
            confidences.append(normalized_confidence)
            grouped[(block, paragraph, line_number)].append(
                {
                    "text": word,
                    "confidence": round(normalized_confidence, 4),
                    "bbox": {"x": left, "y": top, "width": word_width, "height": word_height},
                }
            )
    except (KeyError, TypeError, ValueError, csv.Error):
        return _unavailable("image_ocr_output_invalid", languages=languages)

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
        "provider": "tesseract_degraded" if missing_languages else "tesseract",
        "confidence": round(confidence, 4),
        "details": {
            "source_kind": "image_ocr",
            "languages": effective_languages,
            "requested_languages": requested_languages,
            "missing_languages": missing_languages,
            "degraded": bool(missing_languages),
            "page_count": 1,
            "pages": [page],
        },
    }


def _image_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with path.open("rb") as image_file:
            header = image_file.read(32)
    except OSError:
        return None

    if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
        return struct.unpack(">II", header[16:24])
    if header.startswith(b"BM") and len(header) >= 26:
        width, height = struct.unpack("<ii", header[18:26])
        return abs(width), abs(height)
    if header.startswith(b"\xff\xd8"):
        try:
            with path.open("rb") as image_file:
                image_file.read(2)
                while True:
                    byte = image_file.read(1)
                    if not byte:
                        return None
                    if byte != b"\xff":
                        continue
                    marker_byte = image_file.read(1)
                    while marker_byte == b"\xff":
                        marker_byte = image_file.read(1)
                    if marker_byte in {b"\xd8", b"\xd9"} or marker_byte < b"\xc0":
                        continue
                    size_bytes = image_file.read(2)
                    if len(size_bytes) != 2:
                        return None
                    segment_size = struct.unpack(">H", size_bytes)[0]
                    if marker_byte in {
                        b"\xc0", b"\xc1", b"\xc2", b"\xc3", b"\xc5", b"\xc6",
                        b"\xc7", b"\xc9", b"\xca", b"\xcb", b"\xcd", b"\xce", b"\xcf",
                    }:
                        frame = image_file.read(5)
                        if len(frame) != 5:
                            return None
                        height, width = struct.unpack(">HH", frame[1:5])
                        return width, height
                    image_file.seek(segment_size - 2, 1)
        except (OSError, struct.error):
            return None
    return None


def _unavailable(reason: str, **details: Any) -> dict[str, Any]:
    return {
        "text": "",
        "provider": "unavailable",
        "confidence": 0.0,
        "details": {"reason": reason, **details},
    }
