"""Tests of the page-text reader and its sha256-keyed cache.

Responsibilities:
  - Check page order and text of a small PDF with a text layer, and a PDF without one
  - Check the cache round trip, the refusal of a cache file not bound to the PDF, the extractor and its own pages
    (substituted pages, another extractor, another PDF, the first cache format, another shape) and the missing cache folder

Design principles:
  - The PDFs are hand-written, minimal and built once per session in the test, so no binary fixture is versioned
  - Tampered cache files start from the file the code published, so each case changes exactly one property

This module does NOT:
  - Verify quotes (test_evidence_quotes owns that)
"""

import json
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any, NoReturn

import pytest

from src.evidence import evidence_text as text


def _pdf(page_texts: list[str | None]) -> bytes:
    """Build a PDF with one page per entry; None gives an empty page, a string a Helvetica line."""
    count = len(page_texts)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    font = "<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects.extend(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents {3 + count + i} 0 R /Resources {font} >>".encode() for i in range(count)
    )
    for content in page_texts:
        stream = b"" if content is None else f"BT /F1 12 Tf 20 150 Td ({content}) Tj ET".encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def _no_extraction(*_args: object) -> NoReturn:
    pytest.fail("the PDF was extracted again instead of serving the cache file")


@pytest.fixture(scope="session")
def two_page_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("pdf") / "two.pdf"
    path.write_bytes(_pdf(["First page text", "Second page text"]))
    return path


def test_pages_are_read_in_order(two_page_pdf: Path) -> None:
    texts = text.read_page_texts(two_page_pdf)
    assert [page.strip() for page in texts.pages] == ["First page text", "Second page text"]
    assert len(texts.sha256) == 64


def test_pdf_without_text_layer_has_a_page_without_letters(tmp_path: Path) -> None:
    path = tmp_path / "empty.pdf"
    path.write_bytes(_pdf([None]))
    texts = text.read_page_texts(path)
    assert len(texts.pages) == 1
    assert not any(char.isalnum() for char in texts.pages[0])


def test_cache_round_trip_serves_the_published_file(two_page_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = text.load_page_texts(two_page_pdf, tmp_path)
    record = json.loads((tmp_path / f"{first.sha256}.json").read_text(encoding="utf-8"))
    assert set(record) == {"sha256", "extractor", "pages_sha256", "pages"}
    assert (record["sha256"], record["pages"]) == (first.sha256, list(first.pages))
    assert (record["extractor"], record["pages_sha256"]) == (first.extractor, first.pages_sha256)  # the binding of a check
    assert metadata.version("pypdfium2") in record["extractor"]
    monkeypatch.setattr(text, "_extract", _no_extraction)
    assert text.load_page_texts(two_page_pdf, tmp_path) == first


@pytest.mark.parametrize(
    "tamper",
    [
        lambda record: {**record, "pages": ["Text of another PDF", "on two pages"]},
        lambda record: {**record, "pages": []},
        lambda record: {**record, "extractor": "an older extractor"},
        lambda record: {**record, "sha256": "0" * 64},
        lambda record: {"sha256": record["sha256"], "pages": record["pages"]},
        lambda record: {**record, "pages": "x"},
        lambda record: {**record, "pages": [1]},
        lambda record: [record["sha256"]],
    ],
    ids=["other-pages", "no-pages", "other-extractor", "other-pdf", "first-format", "pages-not-a-list", "page-not-a-string", "not-an-object"],
)
def test_tampered_cache_file_is_refused(two_page_pdf: Path, tmp_path: Path, tamper: Callable[[dict[str, Any]], object]) -> None:
    cache_file = tmp_path / f"{text.load_page_texts(two_page_pdf, tmp_path).sha256}.json"
    cache_file.write_text(json.dumps(tamper(json.loads(cache_file.read_text(encoding="utf-8")))), encoding="utf-8")
    with pytest.raises(ValueError, match="cache file"):
        text.load_page_texts(two_page_pdf, tmp_path)


def test_missing_cache_folder_is_refused(two_page_pdf: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        text.load_page_texts(two_page_pdf, tmp_path / "absent")
