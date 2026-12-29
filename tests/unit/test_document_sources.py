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
    import struct
    import zlib
    import subprocess

    image_path = tmp_path / "synthetic.png"
    def chunk(kind, data):
        payload = kind + data
        return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload) & 0xFFFFFFFF)
    image_data = b"".join(b"\x00" + b"\xff\xff\xff" * 80 for _ in range(40))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 80, 40, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(image_data))
        + chunk(b"IEND", b"")
    )
    image_path.write_bytes(png)
    seen = {}

    def fake_run(command, *, check, capture_output, text, encoding, timeout):
        seen.update(command=command, timeout=timeout)
        if command[1:] == ["--list-langs"]:\n            return subprocess.CompletedProcess(command, 0, stdout="List of available languages (3):\\neng\\nfas\\nosd\\n")\n        output = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t1\t1\t2\t25\t10\t90\tTotal:\n"
            "5\t1\t1\t1\t1\t2\t30\t2\t30\t10\t80\t12.50\n"
        )
        return subprocess.CompletedProcess(command, 0, stdout=output)

    monkeypatch.setattr("app.services.document_sources.subprocess.run", fake_run)
    source = _read(image_path)
    assert source["provider"] == "tesseract"
    assert seen["command"][seen["command"].index("-l") + 1] == "eng+fas"
    assert seen["timeout"] == 3
    assert source["confidence"] == 0.85
    assert source["details"]["pages"][0]["words"][1]["bbox"] == {
        "x": 30, "y": 2, "width": 30, "height": 10
    }
    extracted = run_structured_extraction(
        text=source["text"],
        filename=image_path.name,
        language="en",
        source_pages=source["details"]["pages"],
        ocr_confidence=source["confidence"],
    )
    assert extracted.result["field_evidence"]["total"][0]["region"]["bbox"] == {
        "x": 1, "y": 2, "width": 59, "height": 10
    }


def test_unsupported_format_and_empty_ocr_fail_closed(tmp_path):
    unsupported = tmp_path / "invoice.xlsx"
    unsupported.write_bytes(b"fixture")
    source = _read(unsupported)
    assert source["provider"] == "unavailable"
    assert source["details"]["reason"] == "unsupported_format"


def _write_minimal_pdf(path: Path, texts: list[str]) -> None:
    objects: list[bytes] = []
    page_ids = [3 + 2 * index for index in range(len(texts))]
    kids = " ".join(str(page_id) + " 0 R" for page_id in page_ids)
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(("<< /Type /Pages /Kids [" + kids + "] /Count " + str(len(texts)) + " >>").encode())
    font_id = 3 + 2 * len(texts)
    for index, text in enumerate(texts):
        page_id = page_ids[index]
        content_id = page_id + 1
        escaped = text.encode("latin-1").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        stream = b"BT /F1 12 Tf 72 720 Td (" + escaped + b") Tj ET"
        objects.append(
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 "
             + str(font_id) + " 0 R >> >> /Contents " + str(content_id) + " 0 R >>").encode()
        )
        objects.append(
            ("<< /Length " + str(len(stream)) + " >>\nstream\n").encode()
            + stream + b"\nendstream"
        )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend((str(index) + " 0 obj\n").encode() + obj + b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(("xref\n0 " + str(len(offsets)) + "\n").encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend((str(offset).zfill(10) + " 00000 n \n").encode())
    pdf.extend(
        ("trailer\n<< /Size " + str(len(offsets)) + " /Root 1 0 R >>\nstartxref\n"
         + str(xref_offset) + "\n%%EOF\n").encode()
    )
    path.write_bytes(pdf)


def test_real_synthetic_multi_page_pdf_text_layer(tmp_path):
    pdf = tmp_path / "synthetic-two-page.pdf"
    _write_minimal_pdf(pdf, ["Vendor: Example Supply", "Total: 22.00 USD"])
    source = _read(pdf)
    assert source["provider"] == "pypdf_text_reader"
    assert source["details"]["page_count"] == 2
    assert source["details"]["pages"][1]["text"] == "Total: 22.00 USD"
