"""Tests of the OCR page texts: the engine's thread bounds, the reading order and one run of the real engine.

Responsibilities:
  - Check that `_engine` builds RapidOCR with the given intra-op threads and one inter-op thread, sets OpenCV's threads
    and turns the engine's boxes and texts into lines (and an empty result into none)
  - Check `_ordered` on synthetic boxes: a spanning title, two columns, a spanning line between two column bands
  - Recognise a printed sentence on a one-page PDF without text layer with the real engine

Design principles:
  - The thread test substitutes the `rapidocr` and `cv2` modules, so it loads no model
  - The real-engine PDF is built in the test: an OpenCV-drawn sentence embedded as an uncompressed grey image, no
    text layer and no binary fixture

This module does NOT:
  - Check the cache, the lock or the replacement of a text layer (test_evidence_text owns that)
"""

import sys
import types
from typing import Any

import cv2
import numpy as np
import pytest

from src.evidence import evidence_ocr as ocr

SENTENCE = "Molecular dynamics of liquid argon"


def test_the_engine_bounds_its_threads_and_returns_boxed_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, Any]] = []
    opencv_threads: list[int] = []

    class FakeRapidOCR:
        def __init__(self, params: dict[str, Any]) -> None:
            built.append(params)

        def __call__(self, image: str) -> types.SimpleNamespace:
            if image == "blank":
                return types.SimpleNamespace(boxes=None, txts=None)
            return types.SimpleNamespace(boxes=[[[1, 2], [9, 2], [9, 8], [1, 8]]], txts=("a line",))

    rapidocr = types.ModuleType("rapidocr")
    rapidocr.RapidOCR = FakeRapidOCR  # type: ignore[attr-defined]
    opencv = types.ModuleType("cv2")
    opencv.setNumThreads = opencv_threads.append  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rapidocr", rapidocr)
    monkeypatch.setitem(sys.modules, "cv2", opencv)
    recognise = ocr._engine(3)
    assert built == [{"EngineConfig.onnxruntime.intra_op_num_threads": 3, "EngineConfig.onnxruntime.inter_op_num_threads": 1}]
    assert opencv_threads == [3]
    assert recognise("page") == [((1.0, 2.0, 9.0, 8.0), "a line")]
    assert recognise("blank") == []


def test_reading_order_keeps_columns_apart_between_spanning_lines() -> None:
    lines = [  # engine order, scrambled; width 100, centre 50
        ((55.0, 10.0, 95.0, 15.0), "R1"),
        ((5.0, 10.0, 45.0, 15.0), "L1"),
        ((10.0, 30.0, 90.0, 35.0), "Middle"),
        ((55.0, 40.0, 95.0, 45.0), "R3"),
        ((10.0, 0.0, 90.0, 5.0), "Title"),
        ((5.0, 20.0, 50.0, 25.0), "L2"),  # ends on the centre: left
        ((55.0, 20.0, 95.0, 25.0), "R2"),
        ((5.0, 40.0, 45.0, 45.0), "L3"),
    ]
    assert ocr._ordered(lines, 100) == ["Title", "L1", "L2", "R1", "R2", "Middle", "L3", "R3"]


def _image_pdf(pixels: np.ndarray) -> bytes:
    """Build a one-page PDF whose page is the grey image, drawn at 300 dpi, without any text."""
    height, width = pixels.shape
    page_width, page_height = width * 72 / 300, height * 72 / 300
    content = f"q {page_width} 0 0 {page_height} 0 0 cm /Im1 Do Q".encode()
    raw = pixels.tobytes()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_width} {page_height}] /Contents 4 0 R "
        "/Resources << /XObject << /Im1 5 0 R >> >> >>".encode(),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 /Length %d >>\nstream\n"
        % (width, height, len(raw))
        + raw
        + b"\nendstream",
    ]
    body = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += b"%d 0 obj\n" % number + obj + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    body += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return body + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def test_the_real_engine_reads_a_printed_sentence() -> None:
    pixels = np.full((200, 1600), 255, dtype=np.uint8)
    cv2.putText(pixels, SENTENCE, (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, 0, 3, cv2.LINE_AA)
    pages = ocr.recognize_pages(_image_pdf(pixels), threads=1)
    assert len(pages) == 1
    recognised = " ".join(pages[0].lower().split())
    assert all(word in recognised for word in SENTENCE.lower().split()), pages
