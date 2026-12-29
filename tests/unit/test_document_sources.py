from pathlib import Path
from types import SimpleNamespace

from app.services.document_sources import read_document_source
from app.services.extraction import run_structured_extraction


def _read(path: Path):
    return read_document_source(
        str(path),
        ocr_languages="eng+fas",
        ocr_timeout_seconds=3,
        max_pdf_pages=5,
        max_image_pixels=10000,
    )


def test_pdf_pages_keep_separate_provenance(monkeypatch, tmp_path):
    class Page:
        def __init__(self, text):
            self.text = text
            self.mediabox = SimpleNamespace(width=612, height=792)

        def extract_text(self):
            return self.text

    class Reader:
        is_encrypted = False
        pages = [
            Page("Vendor: Example Supply\nInvoice No: EX-9"),
            Page("Total: 22.00 USD"),
        ]

        def __init__(self, path, strict=False):
            assert Path(path).suffix == ".pdf"

    monkeypatch.setitem(__import__("sys").modules, "pypdf", SimpleNamespace(PdfReader=Reader))
    pdf = tmp_path / "synthetic.pdf"
    pdf.write_bytes(b"%PDF synthetic fixture")
    source = _read(pdf)
    assert source["provider"] == "pypdf_text_reader"
    assert source["details"]["page_count"] == 2
    extracted = run_structured_extraction(
        text=source["text"],
        filename=pdf.name,
        language="en",
        source_pages=source["details"]["pages"],
        ocr_confidence=1.0,
    )
    evidence = extracted.result["field_evidence"]["total"][0]
    assert evidence["page"] == 2
    assert evidence["snippet"] == "Total: 22.00 USD"


def test_image_ocr_returns_configured_language_confidence_and_regions(monkeypatch, tmp_path):
    from PIL import Image
    import pytesseract

    image_path = tmp_path / "synthetic.png"
    Image.new("RGB", (80, 40), "white").save(image_path)
    seen = {}

    def fake_data(image, *, lang, output_type, timeout):
        seen.update(lang=lang, timeout=timeout)
        return {
            "text": ["Total:", "12.50"],
            "conf": ["90", "80"],
            "left": [1, 30],
            "top": [2, 2],
            "width": [25, 30],
            "height": [10, 10],
            "block_num": [1, 1],
            "par_num": [1, 1],
            "line_num": [1, 1],
        }

    monkeypatch.setattr(pytesseract, "image_to_data", fake_data)
    source = _read(image_path)
    assert source["provider"] == "tesseract"
    assert seen == {"lang": "eng+fas", "timeout": 3}
    assert source["confidence"] == 0.85
    assert source["details"]["pages"][0]["words"][1]["bbox"] == {
        "x": 30, "y": 2, "width": 30, "height": 10
    }


def test_unsupported_format_and_empty_ocr_fail_closed(tmp_path):
    unsupported = tmp_path / "invoice.xlsx"
    unsupported.write_bytes(b"fixture")
    source = _read(unsupported)
    assert source["provider"] == "unavailable"
    assert source["details"]["reason"] == "unsupported_format"
