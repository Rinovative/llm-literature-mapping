"""Tests of the page-text reader, its sha256-keyed cache and the recovery of a blank text layer by OCR.

Responsibilities:
  - Check page order and text of a small PDF with a text layer, and a PDF without one
  - Check the cache round trip, the refusal of a cache file not bound to the PDF, the extractor and its own pages
    (substituted pages, another extractor, an older OCR extractor, another PDF, the first cache format, another shape)
    and the missing cache folder
  - Check the usable-text rule at its boundaries: a text layer with just over `GARBLED_SHARE` long tokens is garbled,
    one at the share is not, a blank one is unusable and an OCR entry is never garbled
  - Check the recovery per branch: recovered (and served afterwards), a garbled text layer recovered and its OCR entry of
    long tokens then left alone, has_text, nothing_recognised, another page count,
    a held lock (one with undecodable content included), a failing engine, two processes on one PDF, a recovery that
    finished before the lock was taken, a PDF changed before the lock was taken, and a blank OCR entry (refused)
  - Check that a SIGTERM or SIGINT while the lock is created or removed still removes it and then ends with exit status
    128 plus its number, the previous handlers restored; that a SIGTERM noted while the lock is removed after an engine
    error ends chained from that error, its traceback on stderr once; that the exit of a SIGINT handled while an engine
    error propagates ends chained from a failed removal, both errors on stderr once; and that a publication that failed
    under SIGINT keeps its exit through a removal that notes a SIGTERM, each failure on stderr once, also when the
    removal fails

Design principles:
  - The PDFs are hand-written, minimal and built once per session in the test, so no binary fixture is versioned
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

from src.common import common_locks as locks
from src.evidence import evidence_ocr as ocr
from src.evidence import evidence_text as text

RECOGNISED = "Recovered text"
_Recognise = Callable[[Any], list[tuple[tuple[float, float, float, float], str]]]
_SIGNALS = (signal.SIGTERM, signal.SIGINT)

# Recovers the PDF argv[1] into the cache argv[2] with an engine that marks argv[3] and waits for the file argv[4]
_BLOCKING_RECOVERY = """
import sys, time
from pathlib import Path
from src.common import common_locks as locks
from src.evidence import evidence_ocr, evidence_text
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
        lambda record: {**record, "extractor": "ocr/0 rapidocr/3.10.1 onnxruntime/1.32.0 pypdfium2/5.15.2"},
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
        "older-ocr-extractor",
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


def test_missing_cache_folder_is_refused(two_page_pdf: Path, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        text.load_page_texts(two_page_pdf, tmp_path / "absent")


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
    pdf.write_bytes(_pdf(["SantiagogGarridogNunezgandgOthers", "SecondgPagegOfgTheggarbledgLayer"]))  # spaces read as "g"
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
