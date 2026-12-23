"""Tests of the page-text reader, its sha256-keyed cache and the recovery of an unusable text layer by repair or OCR.

Responsibilities:
  - Check page order and text of a small PDF with a text layer, and a PDF without one
  - Check the cache round trip, the refusal of a cache file not bound to the PDF, the extractor and its own pages
    (substituted pages, another extractor or one without a version, another PDF, the first cache format, another shape),
    an intact text layer of another version and a recovery of another format counted as none (extracted again and
    replaced, refused by the read-only load, recovered again, also when written before the lock), a recovery by other
    package versions served and kept, as one that finished during that extraction, the missing cache folder and a cache
    folder inside a project folder (also through a symbolic link), refused by load and recovery before any file is read
    or written
  - Check the usable-text rule at its boundaries: a text layer with just over `GARBLED_SHARE` long tokens is garbled,
    one at the share is not, a blank one is unusable and an OCR entry is never garbled
  - Check the separator-font repair: the exact repaired page of separators that each come right after a hidden NUL and
    of a character above the Basic Multilingual Plane before one, only the letters of the separator font changed, a
    page without one equal to its text range, and near misses refused (two letters, 19 letters, an uppercase letter,
    one NUL short, as many NULs each right after its letter, each in a garbled layer, so the signature alone refuses
    it; one font; genuine letters: a variable `g` in 20 lines without NULs), and a garbled page refused whose second
    font meets the signature with such variables, each right after a hidden NUL, but does not lower its share of long
    tokens
  - Check the repair branches of the recovery: a garbled layer repaired without OCR (and served), a usable one never,
    also where a font meets the signature (a variable `g` in 20 lines, each right after a hidden NUL), so a forced
    recovery recognises it and keeps its OCR entry, a PDF garbled by four separated pages whose fifth page holds those
    variables recognised whole and its OCR entry kept under `force`, a forced OCR entry replaced by its repaired layer,
    and a repaired entry never recovered again
  - Check the recovery per branch: recovered (and served afterwards), a garbled text layer without separator font
    recovered by OCR and its OCR entry of long tokens then left alone, has_text, a usable text layer forced once and
    its OCR entry then unchanged, nothing_recognised, another page count, a publication whose folder sync fails after
    its rename (repair and OCR: the new entry is served and a rerun gives has_text),
    a held lock (one with undecodable content included), a failing engine, two processes on one PDF, a recovery that
    finished before the lock was taken, a PDF changed before the lock was taken, and a blank OCR entry (refused)
  - Check that a SIGTERM or SIGINT while the lock is created or removed still removes it and then ends with exit status
    128 plus its number, the previous handlers restored; that a SIGTERM noted while the lock is removed after an engine
    error ends chained from that error, its traceback on stderr once; that the exit of a SIGINT handled while an engine
    error propagates ends chained from a failed removal, both errors on stderr once; and that a publication that failed
    under SIGINT keeps its exit through a removal that notes a SIGTERM, each failure on stderr once, also when the
    removal fails

Design principles:
  - The PDFs are hand-written, minimal and built in the test, so no binary fixture is versioned; a separator font is
    Courier (/F2) printing code 0 and one letter after each Helvetica (/F1) word, as the font `F15` of the Elsevier
    PDFs does: PDFium extracts code 0 as a NUL without text index (a /ToUnicode value <00000067> would give that NUL a
    text index); /F1 names code 1 `u1D465`, one character above the Basic Multilingual Plane that the text range loses
    as it loses the mathematical letters of those PDFs (a /ToUnicode value <D835DC65> gives two characters it keeps);
    the letters join five words into one token longer than `GARBLED_TOKEN` per line, so the text layer is garbled as
    theirs is; /F3 (Times) prints the variables of a second font beside such words
  - Tampered cache files start from the file the code published, so each case changes exactly one property
  - The OCR engine is substituted through `evidence_ocr._engine`; only the page-count case replaces
    `recognize_pages`, because rendering fixes the page count the engine sees, and the cases before the lock replace
    `evidence_text.load_page_texts`, the first load of the recovery
  - Every recovery case checks that the cache folder holds nothing but the entry afterwards (no lock, no temporary file),
    the lock only where its removal fails
  - Signals are raised in the process by fakes of the engine, `os.open`, `os.replace` and `Path.unlink` under handlers
    the test installs (those of the recovery script, SystemExit(128 + signal)), so a signal no deferral notes ends the
    test, never the test runner

This module does NOT:
  - Verify quotes (test_evidence_quotes owns that) or run the real OCR engine (test_evidence_ocr owns that)
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from importlib import metadata
from pathlib import Path
from typing import Any, NoReturn

import pytest

from literature_evidence_map.common import common_locks as locks
from literature_evidence_map.common import common_paths as paths
from literature_evidence_map.evidence import evidence_ocr as ocr
from literature_evidence_map.evidence import evidence_text as text

RECOGNISED = "Recovered text"
OLDER_LAYER = "text-range/1 pypdfium2/4.0.1"
OLDER_REPAIRED = "text-range/1 space-font/0 pypdfium2/4.0.1"
OLDER_OCR = "ocr/0 rapidocr/3.0.0 onnxruntime/1.0.0 pypdfium2/4.0.1"
_Recognise = Callable[[Any], list[tuple[tuple[float, float, float, float], str]]]
_SIGNALS = (signal.SIGTERM, signal.SIGINT)

# Recovers the PDF argv[1] into the cache argv[2] with an engine that marks argv[3] and waits for the file argv[4]
_BLOCKING_RECOVERY = """
import sys, time
from pathlib import Path
from literature_evidence_map.common import common_locks as locks
from literature_evidence_map.evidence import evidence_ocr, evidence_text
pdf, cache, started, gate = map(Path, sys.argv[1:5])
def build(threads):
    def recognise(image):
        started.touch()
        while not gate.exists():
            time.sleep(0.01)
        return [((0.0, 0.0, 10.0, 10.0), "Recovered text")]
    return recognise
evidence_ocr._engine = build
try:
    print(evidence_text.recover_page_texts(pdf, cache, threads=1))
except locks.LockError:
    print("LockError")
"""


def _pdf(page_texts: list[str | None]) -> bytes:
    """Build a PDF with one page per entry; None gives an empty page, a string a Helvetica line."""
    return _pdf_of([b"" if content is None else f"BT /F1 12 Tf 20 150 Td ({content}) Tj ET".encode() for content in page_texts])


def _separated(words: list[str], separators: str = "g") -> bytes:
    """Return a content stream of the words in /F1, five to a line, each followed in /F2 by code 0 and the next letter of `separators`."""
    operators = ["BT 20 280 Td 10 TL"]
    for number, word in enumerate(words):
        operators.append(f"/F1 8 Tf ({word}) Tj /F2 8 Tf (\\000{separators[number % len(separators)]}) Tj")
        if number % 5 == 4:
            operators.append("T*")
    return " ".join([*operators, "ET"]).encode()


def _pdf_of(streams: list[bytes]) -> bytes:
    """Build a PDF with one page per content stream and the fonts /F1 (Helvetica, code 1 named u1D465), /F2 (Courier) and /F3 (Times)."""
    count = len(streams)
    kids = " ".join(f"{3 + i} 0 R" for i in range(count))
    helvetica = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding << /Type /Encoding /Differences [1 /u1D465] >> >>"
    courier = "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>"
    times = "<< /Type /Font /Subtype /Type1 /BaseFont /Times-Roman >>"
    font = f"<< /Font << /F1 {helvetica} /F2 {courier} /F3 {times} >> >>"
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode()]
    objects.extend(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents {3 + count + i} 0 R /Resources {font} >>".encode() for i in range(count)
    )
    objects.extend(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream" for stream in streams)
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
        lambda record: {**record, "extractor": "text-range/1 otherpdf/5.15.2"},
        lambda record: {**record, "extractor": "text-range/1 pypdfium2"},
        lambda record: {**record, "extractor": OLDER_LAYER, "pages": ["Text of another PDF", "on two pages"]},
        lambda record: {**record, "extractor": OLDER_LAYER, "sha256": "0" * 64},
        lambda record: {**record, "sha256": "0" * 64},
        lambda record: {"sha256": record["sha256"], "pages": record["pages"]},
        lambda record: {**record, "pages": "x"},
        lambda record: {**record, "pages": [1]},
        lambda record: [record["sha256"]],
    ],
    ids=[
        "other-pages",
        "no-pages",
        "other-extractor",
        "no-version",
        "older-with-other-pages",
        "older-of-another-pdf",
        "other-pdf",
        "first-format",
        "pages-not-a-list",
        "page-not-a-string",
        "not-an-object",
    ],
)
def test_tampered_cache_file_is_refused(two_page_pdf: Path, tmp_path: Path, tamper: Callable[[dict[str, Any]], object]) -> None:
    cache_file = tmp_path / f"{text.load_page_texts(two_page_pdf, tmp_path).sha256}.json"
    cache_file.write_text(json.dumps(tamper(json.loads(cache_file.read_text(encoding="utf-8")))), encoding="utf-8")
    with pytest.raises(ValueError, match="cache file"):
        text.load_page_texts(two_page_pdf, tmp_path)


def _older(entry: Path, extractor: str) -> bytes:
    """Rewrite an entry as the extractor of another version published it, its own page texts included, and return its bytes."""
    pages = ["Text an earlier version read", ""]
    record = {**json.loads(entry.read_bytes()), "extractor": extractor, "pages": pages, "pages_sha256": text._pages_sha256(pages)}
    entry.write_text(json.dumps(record), encoding="utf-8")
    return entry.read_bytes()


@pytest.mark.parametrize("extractor", [OLDER_LAYER, OLDER_REPAIRED, OLDER_OCR], ids=["text-layer", "repaired", "ocr"])
def test_an_intact_entry_of_another_version_counts_as_no_entry(two_page_pdf: Path, tmp_path: Path, extractor: str) -> None:
    entry, current = _entry(two_page_pdf, tmp_path)
    older = _older(entry, extractor)
    with pytest.raises(FileNotFoundError, match="no cached page texts"):
        text.load_page_texts(two_page_pdf, tmp_path, extract=False)
    assert entry.read_bytes() == older  # a read-only load writes nothing
    assert text.load_page_texts(two_page_pdf, tmp_path) == text.read_page_texts(two_page_pdf)
    assert entry.read_bytes() == current
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


@pytest.mark.parametrize(
    "extractor",
    ["text-range/1 space-font/1 pypdfium2/4.0.1", "ocr/1 rapidocr/3.0.0 onnxruntime/1.0.0 pypdfium2/4.0.1"],
    ids=["repaired", "ocr"],
)
def test_a_recovery_by_other_package_versions_is_served_and_kept(two_page_pdf: Path, tmp_path: Path, extractor: str) -> None:
    entry, _ = _entry(two_page_pdf, tmp_path)
    older = _older(entry, extractor)
    served = text.load_page_texts(two_page_pdf, tmp_path)
    assert (served.extractor, served.pages[0]) == (extractor, "Text an earlier version read")
    assert text.recover_page_texts(two_page_pdf, tmp_path, threads=1) == "has_text"
    assert entry.read_bytes() == older


def test_a_recovery_that_finished_during_the_extraction_of_an_older_entry_is_served(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(blank_pdf, tmp_path)
    _older(entry, OLDER_LAYER)
    extract = text._extract

    def extract_beside_a_recovery(data: bytes, sha256: str) -> text.PageTexts:
        monkeypatch.setattr(text, "_extract", extract)
        assert text.recover_page_texts(blank_pdf, tmp_path, threads=1) == "recovered"
        return extract(data, sha256)

    monkeypatch.setattr(text, "_extract", extract_beside_a_recovery)
    assert text.load_page_texts(blank_pdf, tmp_path).extractor == ocr.EXTRACTOR  # not the blank text layer this load extracted
    assert json.loads(entry.read_bytes())["extractor"] == ocr.EXTRACTOR


def test_missing_cache_folder_is_refused(two_page_pdf: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        text.load_page_texts(two_page_pdf, tmp_path / "absent")


def test_a_cache_folder_inside_a_project_folder_is_refused_before_anything_is_read_or_written(two_page_pdf: Path, tmp_path: Path) -> None:
    project, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    (project / "cache").mkdir(parents=True)
    (project / paths.RECORDS).mkdir()
    (project / paths.PROJECT_FILE).write_text("name: demo\n", encoding="utf-8")
    elsewhere.symlink_to(project / "cache", target_is_directory=True)  # resolved first: a link from outside leads in
    for cache in (project / "cache", elsewhere):
        with pytest.raises(locks.LockError, match="lies inside the project folder"):
            text.load_page_texts(two_page_pdf, cache)
        with pytest.raises(locks.LockError, match="lies inside the project folder"):
            text.recover_page_texts(two_page_pdf, cache, threads=1)
    assert list((project / "cache").iterdir()) == []


# ---------------------------------------------------------------- recovery by OCR
@pytest.fixture(scope="session")
def blank_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("pdf") / "blank.pdf"
    path.write_bytes(_pdf([None, None]))
    return path


def _substitute(monkeypatch: pytest.MonkeyPatch, recognise: _Recognise) -> list[int]:
    """Replace the OCR engine by `recognise`; return the thread counts the engine is built with."""
    built: list[int] = []

    def build(threads: int) -> _Recognise:
        built.append(threads)
        return recognise

    monkeypatch.setattr(ocr, "_engine", build)
    return built


def _reads_recognised(_image: object) -> list[tuple[tuple[float, float, float, float], str]]:
    return [((0.0, 0.0, 10.0, 10.0), RECOGNISED)]


def _entry(pdf: Path, cache: Path) -> tuple[Path, bytes]:
    """Publish the text-layer entry of the PDF and return its path and bytes."""
    entry = cache / f"{text.load_page_texts(pdf, cache).sha256}.json"
    return entry, entry.read_bytes()


def _stop(signum: int, _frame: object) -> NoReturn:
    raise SystemExit(128 + signum)


@pytest.fixture
def stopping_handlers() -> Iterator[None]:
    """Install `_stop` for SIGTERM and SIGINT during the test, as the recovery script does, and restore the runner's afterwards."""
    previous = {number: signal.signal(number, _stop) for number in _SIGNALS}
    yield
    for number, handler in previous.items():
        signal.signal(number, handler)


def test_a_blank_text_layer_is_recovered_atomically(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(blank_pdf, tmp_path)
    assert text.recover_page_texts(blank_pdf, tmp_path, threads=3) == "recovered"
    record = json.loads(entry.read_text(encoding="utf-8"))
    assert set(record) == {"sha256", "extractor", "pages_sha256", "pages"}
    assert (record["extractor"], record["pages"]) == (ocr.EXTRACTOR, [RECOGNISED, RECOGNISED])
    assert record["pages_sha256"] == text._pages_sha256(record["pages"])
    assert built == [3]
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


def test_an_older_ocr_entry_is_recovered_again_without_a_manual_step(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(blank_pdf, tmp_path)
    _older(entry, OLDER_OCR)
    assert text.recover_page_texts(blank_pdf, tmp_path, threads=1) == "recovered"
    assert (json.loads(entry.read_bytes())["pages"], built) == ([RECOGNISED, RECOGNISED], [1])
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


def test_an_entry_another_version_wrote_before_the_lock_is_recovered(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _substitute(monkeypatch, _reads_recognised)
    blank = text.load_page_texts(blank_pdf, tmp_path)  # what the first load of this recovery saw
    entry = tmp_path / f"{blank.sha256}.json"
    _older(entry, OLDER_LAYER)
    monkeypatch.setattr(text, "load_page_texts", lambda _pdf, _cache: blank)
    assert text.recover_page_texts(blank_pdf, tmp_path, threads=1) == "recovered"
    assert json.loads(entry.read_bytes())["extractor"] == ocr.EXTRACTOR


def test_a_recovered_entry_is_served(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _substitute(monkeypatch, _reads_recognised)
    text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    monkeypatch.setattr(text, "_extract", _no_extraction)
    served = text.load_page_texts(blank_pdf, tmp_path)
    assert (served.extractor, served.pages) == (ocr.EXTRACTOR, (RECOGNISED, RECOGNISED))
    assert served.pages_sha256 == text._pages_sha256(served.pages)


def test_a_text_layer_with_text_is_left_alone(two_page_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built = _substitute(monkeypatch, _reads_recognised)
    entry, before = _entry(two_page_pdf, tmp_path)
    assert text.recover_page_texts(two_page_pdf, tmp_path, threads=1) == "has_text"
    assert (entry.read_bytes(), built) == (before, [])
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


def test_a_forced_recovery_recognises_a_usable_text_layer_once(two_page_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built = _substitute(monkeypatch, _reads_recognised)  # a title block with broken glyphs reads as a usable text layer
    entry, _ = _entry(two_page_pdf, tmp_path)
    assert text.recover_page_texts(two_page_pdf, tmp_path, threads=1, force=True) == "recovered"
    assert json.loads(entry.read_text(encoding="utf-8"))["pages"] == [RECOGNISED, RECOGNISED]
    recovered = entry.read_bytes()
    assert text.recover_page_texts(two_page_pdf, tmp_path, threads=1, force=True) == "has_text"  # no separator font: never recognised again
    assert (entry.read_bytes(), built) == (recovered, [1])


def _layer(pages: tuple[str, ...], extractor: str = text.TEXT_LAYER) -> text.PageTexts:
    return text.PageTexts("0" * 64, pages, extractor, text._pages_sha256(pages))


def test_a_text_layer_is_usable_unless_blank_or_garbled_and_an_ocr_entry_never_garbled() -> None:
    long, limit = "x" * (text.GARBLED_TOKEN + 1), "y" * text.GARBLED_TOKEN  # a token of exactly the limit is not long
    above = (" ".join([long] * 21), " ".join([limit] * 79))  # 21 % of the tokens over both pages
    at = (" ".join([long] * 20), " ".join([limit] * 80))  # 20 %
    assert text.usable_pages(_layer(above)) == ()
    assert text.usable_pages(_layer(at)) == at
    assert text.usable_pages(_layer((" ", "\n"))) == ()
    assert text.usable_pages(_layer(above, ocr.EXTRACTOR)) == above


def test_a_garbled_text_layer_is_recovered_and_its_ocr_entry_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / "garbled.pdf"
    pdf.write_bytes(_pdf(["MargaretgGordongNovakgandgOthers", "SecondgPagegOfgTheggarbledgLayer"]))  # a "g" of the text font: no repair
    cache = tmp_path / "cache"
    cache.mkdir()
    entry, _ = _entry(pdf, cache)
    long = "z" * (text.GARBLED_TOKEN + 5)
    built = _substitute(monkeypatch, lambda _image: [((0.0, 0.0, 10.0, 10.0), long)])
    assert text.recover_page_texts(pdf, cache, threads=1) == "recovered"
    record = json.loads(entry.read_text(encoding="utf-8"))
    assert (record["extractor"], record["pages"]) == (ocr.EXTRACTOR, [long, long])
    assert [path.name for path in cache.iterdir()] == [entry.name]
    assert text.recover_page_texts(pdf, cache, threads=1) == "has_text"  # an OCR entry of long tokens is never garbled
    assert built == [1]


WORDS = [  # 25 words, real "g" among them
    *["Accelerating", "diffusion", "sampling", "simulations", "with", "a", "guided", "denoising", "image", "generator", "for"],
    *["complex", "high", "energy", "style", "transfer", "by", "Margaret", "Gordon", "Novak", "Ingrid", "Fisher", "and"],
    *["Peter", "Harding"],
]
MATH = "x\\001"  # an x and code 1, which /F1 reads as U+1D465: a character above the Basic Multilingual Plane, lost in the range
VARIABLES = b" ".join([b"BT 20 280 Td 10 TL", *[b"/F2 8 Tf (g) Tj /F1 8 Tf ( = 0.5) Tj T*"] * 20, b"ET"])  # a genuine variable g
PAIRED_VARIABLES = VARIABLES.replace(b"(g)", b"(\\000g)")  # a hidden NUL right before each genuine g: the separator signature


def _cached(tmp_path: Path, streams: list[bytes]) -> tuple[Path, Path]:
    """Write a PDF of the content streams and an empty cache folder; return both."""
    pdf, cache = tmp_path / "separated.pdf", tmp_path / "cache"
    pdf.write_bytes(_pdf_of(streams))
    cache.mkdir()
    return pdf, cache


def test_a_separator_font_is_repaired_and_a_page_without_one_reads_as_the_text_layer() -> None:
    words = [*WORDS[:3], MATH, *WORDS[3:]]  # U+1D465 stands before a separator, and each separator comes with a hidden NUL
    plain = b"BT /F1 12 Tf 20 150 Td (A plain page) Tj /F2 12 Tf (gg) Tj ET"  # two "g" of a second font: no separator font
    data = _pdf_of([_separated(words), plain])
    layer, repaired = text._extract(data, "0" * 64), text._repaired(data, "0" * 64)
    assert repaired is not None
    assert repaired.extractor == text.REPAIRED_LAYER
    lines = ["".join(f"{word} " for word in words[start : start + 5]) for start in range(0, len(words), 5)]
    assert repaired.pages[0] == "\r\n".join(lines).replace(MATH, "x")  # each separator a space; U+1D465 lost as in the range
    changed = [(old, new) for old, new in zip(layer.pages[0], repaired.pages[0], strict=True) if old != new]
    assert changed == [("g", " ")] * len(words)  # only the separator letters change, the "g" of the text font stay
    assert repaired.pages[1] == layer.pages[1]  # parity with the text range


def test_a_page_whose_characters_do_not_rebuild_its_text_range_is_not_repaired(monkeypatch: pytest.MonkeyPatch) -> None:
    data, unicode = _pdf_of([_separated(WORDS)]), text.pdfium_c.FPDFText_GetUnicode
    monkeypatch.setattr(text.pdfium_c, "FPDFText_GetUnicode", lambda handle, index: ord("x") if index == 0 else unicode(handle, index))
    assert text._repaired(data, "0" * 64) is None  # the repair would change more than separator letters: OCR instead


@pytest.mark.parametrize(
    "stream",
    [
        _separated(WORDS, "gh"),
        _separated(WORDS[:19]),
        _separated(WORDS, "G"),
        b"BT /F1 12 Tf 20 150 Td (Plain) Tj ET",
        _separated(WORDS).replace(b"(\\000g)", b"(g)", 1),
        VARIABLES,
        _separated(WORDS).replace(b"(\\000g)", b"(g\\000)"),  # as many hidden NULs as letters, each right after its letter
    ],
    ids=["two-letters", "nineteen", "uppercase", "one-font", "one-nul-short", "genuine-letters", "nuls-after"],
)
def test_a_near_miss_is_no_separator_font(stream: bytes) -> None:
    assert text._repaired(_pdf_of([stream]), "0" * 64) is None


def test_a_garbled_layer_with_a_separator_font_is_repaired_without_ocr(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf, cache = _cached(tmp_path, [_separated(WORDS)])
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(pdf, cache)
    assert text.usable_pages(text.load_page_texts(pdf, cache)) == ()  # each line one token: garbled
    assert text.recover_page_texts(pdf, cache, threads=1) == "repaired"
    monkeypatch.setattr(text, "_extract", _no_extraction)
    served = text.load_page_texts(pdf, cache)  # the validator accepts the repaired entry
    assert (served.extractor, served.pages[0].split(), built) == (text.REPAIRED_LAYER, WORDS, [])
    assert text.usable_pages(served) == served.pages
    assert [path.name for path in cache.iterdir()] == [entry.name]


def test_a_usable_layer_is_never_repaired_also_where_a_font_meets_the_separator_signature(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf, cache = _cached(tmp_path, [PAIRED_VARIABLES])
    built = _substitute(monkeypatch, _reads_recognised)
    entry, before = _entry(pdf, cache)
    assert json.loads(before)["pages"][0].split() == ["g", "=", "0.5"] * 20  # a usable text layer
    assert text._repaired(pdf.read_bytes(), "0" * 64) is None  # its repair would print 20 lines of "  = 0.5"
    assert text.recover_page_texts(pdf, cache, threads=1, force=True) == "recovered"  # forced: OCR, as before the repair existed
    recovered = entry.read_bytes()
    assert json.loads(recovered)["extractor"] == ocr.EXTRACTOR
    assert text.recover_page_texts(pdf, cache, threads=1, force=True) == "has_text"  # nor is its OCR entry replaced by the repair
    assert (entry.read_bytes(), built) == (recovered, [1])
    assert [path.name for path in cache.iterdir()] == [entry.name]


def test_a_garbled_pdf_goes_to_ocr_whole_where_a_page_of_genuine_letters_meets_the_signature(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf, cache = _cached(tmp_path, [*[_separated(WORDS)] * 4, PAIRED_VARIABLES])  # 20 of 80 tokens long: garbled as a whole
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(pdf, cache)
    assert text._repaired(pdf.read_bytes(), "0" * 64) is None  # its repair would print 20 lines of "  = 0.5" on page 5
    assert text.recover_page_texts(pdf, cache, threads=1) == "recovered"  # no page repaired, all recognised
    recovered = entry.read_bytes()
    assert json.loads(recovered)["pages"] == [RECOGNISED] * 5
    assert text.recover_page_texts(pdf, cache, threads=1, force=True) == "has_text"  # nor is its OCR entry replaced by the repair
    assert (entry.read_bytes(), built) == (recovered, [1])
    assert [path.name for path in cache.iterdir()] == [entry.name]


def test_a_page_is_not_repaired_where_a_second_font_meeting_the_signature_does_not_lower_its_share_of_long_tokens() -> None:
    words = _separated(WORDS * 4) + b" "  # 20 lines of one long token each, then 20 lines of "g = 0.5" beside them: 20 of 80 tokens long
    plain, paired = (stream.replace(b"/F2", b"/F3").replace(b"BT 20 280", b"BT 250 280") for stream in (VARIABLES, PAIRED_VARIABLES))
    assert text._repaired(_pdf_of([words + plain]), "0" * 64) is not None  # /F2 alone lowers the page's share from 1/4 to 0
    assert text._repaired(_pdf_of([words + paired]), "0" * 64) is None  # /F3 meets the signature too, and alone raises it to 1/3


def test_a_forced_recovery_replaces_an_ocr_entry_by_its_repaired_layer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf, cache = _cached(tmp_path, [_separated(WORDS)])
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(pdf, cache)
    record = {**json.loads(entry.read_bytes()), "extractor": ocr.EXTRACTOR, "pages": [RECOGNISED], "pages_sha256": text._pages_sha256([RECOGNISED])}
    entry.write_text(json.dumps(record), encoding="utf-8")  # an OCR entry published before the repair existed
    before = entry.read_bytes()
    assert text.recover_page_texts(pdf, cache, threads=1) == "has_text"
    assert entry.read_bytes() == before
    assert text.recover_page_texts(pdf, cache, threads=1, force=True) == "repaired"
    served = text.load_page_texts(pdf, cache)
    assert (served.extractor, served.pages[0].split(), built) == (text.REPAIRED_LAYER, WORDS, [])
    assert [path.name for path in cache.iterdir()] == [entry.name]


@pytest.mark.parametrize("force", [False, True])
def test_a_repaired_entry_is_never_recovered_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, force: bool) -> None:
    pdf, cache = _cached(tmp_path, [_separated(WORDS)])
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(pdf, cache)
    assert text.recover_page_texts(pdf, cache, threads=1) == "repaired"
    before = entry.read_bytes()
    assert text.recover_page_texts(pdf, cache, threads=1, force=force) == "has_text"
    assert (entry.read_bytes(), built) == (before, [])
    assert [path.name for path in cache.iterdir()] == [entry.name]


def test_nothing_recognised_leaves_the_entry(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _substitute(monkeypatch, lambda _image: [])
    entry, before = _entry(blank_pdf, tmp_path)
    assert text.recover_page_texts(blank_pdf, tmp_path, threads=1) == "nothing_recognised"
    assert entry.read_bytes() == before
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


def test_another_page_count_is_refused(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ocr, "recognize_pages", lambda _data, _threads: (RECOGNISED,))
    entry, before = _entry(blank_pdf, tmp_path)
    with pytest.raises(ValueError, match="returned 1 pages"):
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert entry.read_bytes() == before
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


@pytest.mark.parametrize(("stream", "extractor"), [(_separated(WORDS), text.REPAIRED_LAYER), (b"", ocr.EXTRACTOR)], ids=["repair", "ocr"])
def test_a_publication_failing_after_its_rename_has_published_the_new_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stream: bytes, extractor: str
) -> None:
    pdf, cache = _cached(tmp_path, [stream])
    _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(pdf, cache)

    def failing_sync(_folder: Path) -> NoReturn:
        msg = "sync failed"
        raise OSError(msg)

    monkeypatch.setattr(text.files, "sync_folder", failing_sync)  # the folder sync after the rename, the commit point
    with pytest.raises(OSError, match="sync failed"):
        text.recover_page_texts(pdf, cache, threads=1)
    published = entry.read_bytes()
    assert text.load_page_texts(pdf, cache).extractor == extractor  # the new entry is served
    assert text.recover_page_texts(pdf, cache, threads=1) == "has_text"
    assert entry.read_bytes() == published
    assert [path.name for path in cache.iterdir()] == [entry.name]


@pytest.mark.parametrize(
    ("holder", "shown"),
    [(b"other-host pid 7 since 2026-12-14T00:00:00+00:00\n", "other-host pid 7"), (b"\xff\xfe", "")],
    ids=["holder-line", "undecodable"],
)
def test_a_held_lock_refuses_and_stays(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, holder: bytes, shown: str) -> None:
    built = _substitute(monkeypatch, _reads_recognised)
    entry, before = _entry(blank_pdf, tmp_path)
    lock = entry.with_suffix(".lock")
    lock.write_bytes(holder)
    with pytest.raises(locks.LockError, match=re.escape(f"{lock} is held: {shown}")):
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert lock.read_bytes() == holder
    assert (entry.read_bytes(), built) == (before, [])


def test_a_failing_engine_propagates_and_removes_the_lock(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(_image: object) -> NoReturn:
        msg = "engine failed"
        raise RuntimeError(msg)

    _substitute(monkeypatch, fail)
    entry, before = _entry(blank_pdf, tmp_path)
    with pytest.raises(RuntimeError, match="engine failed"):
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert entry.read_bytes() == before
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


def test_two_processes_on_one_pdf_recover_once(blank_pdf: Path, tmp_path: Path) -> None:
    cache, started, gate = tmp_path / "cache", tmp_path / "started", tmp_path / "gate"
    cache.mkdir()
    argv = [sys.executable, "-c", _BLOCKING_RECOVERY, str(blank_pdf), str(cache), str(started), str(gate)]
    repo = Path(__file__).resolve().parents[1]
    first = subprocess.Popen(argv, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # noqa: S603 - the test's own interpreter and code
    try:
        deadline = time.monotonic() + 60
        while not started.exists():  # the first process holds the lock and waits in the engine
            assert first.poll() is None, first.communicate()
            assert time.monotonic() < deadline
            time.sleep(0.01)
        second = subprocess.run(argv, cwd=repo, capture_output=True, text=True, check=False, timeout=60)  # noqa: S603 - as above
        gate.touch()
        out, err = first.communicate(timeout=60)
    finally:
        first.kill()
    assert (second.stdout.strip(), out.strip()) == ("LockError", "recovered"), (second.stderr, err)
    served = text.load_page_texts(blank_pdf, cache)
    assert (served.extractor, served.pages) == (ocr.EXTRACTOR, (RECOGNISED, RECOGNISED))
    assert [path.suffix for path in cache.iterdir()] == [".json"]


def test_a_recovery_that_finished_before_the_lock_is_left_alone(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    blank = text.load_page_texts(blank_pdf, tmp_path)  # what the first load of this recovery saw
    _substitute(monkeypatch, _reads_recognised)
    text.recover_page_texts(blank_pdf, tmp_path, threads=1)  # another recovery published its OCR entry before the lock
    entry = tmp_path / f"{blank.sha256}.json"
    before = entry.read_bytes()
    built = _substitute(monkeypatch, _reads_recognised)
    monkeypatch.setattr(text, "load_page_texts", lambda _pdf, _cache: blank)
    assert text.recover_page_texts(blank_pdf, tmp_path, threads=1) == "has_text"
    assert (entry.read_bytes(), built) == (before, [])
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


def test_a_pdf_changed_before_the_lock_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf, cache = tmp_path / "blank.pdf", tmp_path / "cache"
    pdf.write_bytes(_pdf([None, None]))
    cache.mkdir()
    built = _substitute(monkeypatch, _reads_recognised)
    entry, before = _entry(pdf, cache)
    load = text.load_page_texts

    def load_then_change(path: Path, cache_dir: Path) -> text.PageTexts:
        served = load(path, cache_dir)
        path.write_bytes(_pdf([None]))  # replaced after its entry was read, before the lock is taken
        return served

    monkeypatch.setattr(text, "load_page_texts", load_then_change)
    with pytest.raises(ValueError, match="changed after its cache entry"):
        text.recover_page_texts(pdf, cache, threads=1)
    assert (entry.read_bytes(), built) == (before, [])
    assert [path.name for path in cache.iterdir()] == [entry.name]


def test_a_blank_ocr_entry_is_refused_and_kept(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built = _substitute(monkeypatch, _reads_recognised)
    entry, _ = _entry(blank_pdf, tmp_path)
    blank = [" ", "\n"]  # whitespace only: a recovery never publishes such an OCR entry
    record = {**json.loads(entry.read_bytes()), "extractor": ocr.EXTRACTOR, "pages": blank, "pages_sha256": text._pages_sha256(blank)}
    entry.write_text(json.dumps(record), encoding="utf-8")
    before = entry.read_bytes()
    with pytest.raises(ValueError, match=re.escape(f"cache file {entry}")):
        text.load_page_texts(blank_pdf, tmp_path)
    with pytest.raises(ValueError, match=re.escape(f"cache file {entry}")):
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert (entry.read_bytes(), built) == (before, [])
    assert [path.name for path in tmp_path.iterdir()] == [entry.name]


@pytest.mark.usefixtures("stopping_handlers")
@pytest.mark.parametrize(("signum", "step"), [(signal.SIGTERM, "creation"), (signal.SIGINT, "removal")], ids=["sigterm-creation", "sigint-removal"])
def test_a_signal_while_the_lock_is_created_or_removed_still_removes_it(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, signum: signal.Signals, step: str
) -> None:
    _substitute(monkeypatch, lambda _image: [])
    entry, before = _entry(blank_pdf, tmp_path)
    lock, handlers = entry.with_suffix(".lock"), [signal.getsignal(number) for number in _SIGNALS]
    create, remove = os.open, Path.unlink

    def creating(path: Path, flags: int, mode: int = 0o777) -> int:
        descriptor = create(path, flags, mode)
        if path == lock:
            signal.raise_signal(signum)  # the lock exists, its holder line is not written yet
        return descriptor

    def removing(path: Path, *, missing_ok: bool = False) -> None:
        if path == lock:
            signal.raise_signal(signum)  # the lock still exists
        remove(path, missing_ok=missing_ok)

    if step == "creation":
        monkeypatch.setattr(os, "open", creating)
    else:
        monkeypatch.setattr(Path, "unlink", removing)
    with pytest.raises(SystemExit) as stopped:
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert stopped.value.code == 128 + signum
    assert (entry.read_bytes(), [path.name for path in tmp_path.iterdir()]) == (before, [entry.name])
    assert [signal.getsignal(number) for number in _SIGNALS] == handlers


@pytest.mark.usefixtures("stopping_handlers")
def test_a_sigterm_while_the_lock_is_removed_after_an_engine_error_ends_chained_from_it_on_stderr_once(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    failure = RuntimeError("engine failed")

    def fail(_image: object) -> NoReturn:
        raise failure

    _substitute(monkeypatch, fail)
    entry, before = _entry(blank_pdf, tmp_path)
    lock, handlers, remove = entry.with_suffix(".lock"), [signal.getsignal(number) for number in _SIGNALS], Path.unlink

    def removing(path: Path, *, missing_ok: bool = False) -> None:
        if path == lock:
            signal.raise_signal(signal.SIGTERM)  # noted by the removal's deferral while the engine error propagates
        remove(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", removing)
    with pytest.raises(SystemExit) as stopped:
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert (stopped.value.code, stopped.value.__cause__) == (128 + signal.SIGTERM, failure)
    assert capsys.readouterr().err.count("RuntimeError: engine failed") == 1
    assert (entry.read_bytes(), [path.name for path in tmp_path.iterdir()]) == (before, [entry.name])
    assert [signal.getsignal(number) for number in _SIGNALS] == handlers


@pytest.mark.usefixtures("stopping_handlers")
def test_a_sigint_exit_carrying_an_engine_error_through_a_failed_lock_removal_writes_both_errors_on_stderr_once(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    failure, removed = RuntimeError("engine failed"), OSError("removal failed")

    def fail(_image: object) -> NoReturn:
        try:
            raise failure
        finally:  # while the engine error propagates: the handler's exit, without a cause, carries it as its context, unwritten
            signal.raise_signal(signal.SIGINT)

    _substitute(monkeypatch, fail)
    entry, before = _entry(blank_pdf, tmp_path)
    lock, handlers, remove = entry.with_suffix(".lock"), [signal.getsignal(number) for number in _SIGNALS], Path.unlink

    def removing(path: Path, *, missing_ok: bool = False) -> None:
        if path == lock:
            raise removed
        remove(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", removing)
    with pytest.raises(SystemExit) as stopped:
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert (stopped.value.code, stopped.value.__cause__) == (128 + signal.SIGINT, removed)
    stderr = capsys.readouterr().err
    assert (stderr.count("RuntimeError: engine failed"), stderr.count("OSError: removal failed")) == (1, 1)
    assert (entry.read_bytes(), {path.name for path in tmp_path.iterdir()}) == (before, {entry.name, lock.name})  # the failed removal left it
    assert [signal.getsignal(number) for number in _SIGNALS] == handlers


@pytest.mark.usefixtures("stopping_handlers")
@pytest.mark.parametrize("removal", ["succeeds", "fails"])
def test_a_publication_that_failed_under_sigint_keeps_its_exit_through_the_lock_removal_each_failure_on_stderr_once(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], removal: str
) -> None:
    _substitute(monkeypatch, _reads_recognised)
    entry, before = _entry(blank_pdf, tmp_path)
    lock, handlers, remove = entry.with_suffix(".lock"), [signal.getsignal(number) for number in _SIGNALS], Path.unlink
    published, removed = OSError("publication failed"), OSError("removal failed")

    def publishing(_source: str, _target: Path) -> NoReturn:
        signal.raise_signal(signal.SIGINT)  # noted by the publication, which ends with 130 chained from its failure
        raise published

    def removing(path: Path, *, missing_ok: bool = False) -> None:
        if path == lock:
            signal.raise_signal(signal.SIGTERM)  # a later signal, noted by the removal's deferral
            if removal == "fails":
                raise removed
        remove(path, missing_ok=missing_ok)

    monkeypatch.setattr(os, "replace", publishing)
    monkeypatch.setattr(Path, "unlink", removing)
    with pytest.raises(SystemExit) as stopped:
        text.recover_page_texts(blank_pdf, tmp_path, threads=1)
    assert (stopped.value.code, stopped.value.__cause__) == (128 + signal.SIGINT, removed if removal == "fails" else published)
    stderr = capsys.readouterr().err
    assert (stderr.count("OSError: publication failed"), stderr.count("OSError: removal failed")) == (1, int(removal == "fails"))
    kept = {entry.name, lock.name} if removal == "fails" else {entry.name}  # a failed removal leaves the lock
    assert (entry.read_bytes(), {path.name for path in tmp_path.iterdir()}) == (before, kept)
    assert [signal.getsignal(number) for number in _SIGNALS] == handlers
