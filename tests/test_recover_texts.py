"""Tests of the `recover-texts` command: its force flag, its thread bound and the lock's removal when Slurm stops the job.

Responsibilities:
  - Check that the recovery is forced only under `--force`
  - Check that it runs with the cores the process may use, but with at most `MAX_THREADS` threads
  - Check that SIGTERM while the engine runs ends the command with status 143, removes the per-PDF lock and leaves the
    cache entry unchanged

Design principles:
  - The PDF has two blank pages, built with pypdfium2 in the test; the engine is substituted through
    `evidence_ocr._engine` in a child process that runs the command line, so the signal reaches a real process

This module does NOT:
  - Check the outcomes of the recovery itself (test_evidence_text owns them) or run the real OCR engine
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from literature_evidence_map import cli
from literature_evidence_map.evidence import evidence_text as text

CHECKOUT = Path(__file__).resolve().parents[1]

# Runs the command line with the arguments argv[2:] under an engine that marks the file argv[1] and then never returns
_COMMAND_UNDER_BLOCKING_ENGINE = """
import sys, time
from pathlib import Path
from literature_evidence_map import cli
from literature_evidence_map.evidence import evidence_ocr
started = Path(sys.argv[1])
def build(threads):
    def recognise(image):
        started.touch()
        while True:
            time.sleep(0.01)
    return recognise
evidence_ocr._engine = build
raise SystemExit(cli.main(sys.argv[2:]))
"""


@pytest.fixture
def blank_pdf(tmp_path: Path) -> Path:
    document = pdfium.PdfDocument.new()
    try:
        for _ in range(2):
            document.new_page(300, 300).close()
        path = tmp_path / "blank.pdf"
        document.save(path)
    finally:
        document.close()
    return path


@pytest.mark.parametrize("force", [False, True])
def test_the_command_passes_force_only_for_its_flag(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, force: bool
) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(text, "recover_page_texts", lambda _pdf, _cache, *, threads, force: seen.append(force) or f"done {threads > 0}")
    monkeypatch.setattr(signal, "signal", lambda *_arguments: None)  # the runner keeps its own handlers
    code = cli.main(["recover-texts", "--cache", str(tmp_path), *(["--force"] if force else []), str(blank_pdf)])
    assert (code, seen, capsys.readouterr().out) == (0, [force], f"{blank_pdf}: done True\n")


@pytest.mark.parametrize(
    ("cores", "expected"),
    [(2, 2), (4, 4), (64, 4)],
    ids=["fewer-cores", "the-bound", "more-cores"],
)
def test_the_recovery_uses_the_cores_the_process_may_use_but_at_most_the_bound(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cores: int, expected: int
) -> None:
    seen: list[int] = []
    monkeypatch.setattr(text, "recover_page_texts", lambda _pdf, _cache, *, threads, force: seen.append(threads) or str(force))
    monkeypatch.setattr(signal, "signal", lambda *_arguments: None)
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(cores)))
    assert cli.main(["recover-texts", "--cache", str(tmp_path), str(blank_pdf)]) == 0
    assert seen == [expected]


def test_sigterm_removes_the_lock_and_leaves_the_entry(blank_pdf: Path, tmp_path: Path) -> None:
    cache, started = tmp_path / "cache", tmp_path / "started"
    cache.mkdir()
    entry = cache / f"{text.load_page_texts(blank_pdf, cache).sha256}.json"
    before = entry.read_bytes()
    argv = [sys.executable, "-c", _COMMAND_UNDER_BLOCKING_ENGINE, str(started), "recover-texts", "--cache", str(cache), str(blank_pdf)]
    child = subprocess.Popen(argv, cwd=CHECKOUT, env=os.environ, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # noqa: S603 - the test's own interpreter and code
    try:
        deadline = time.monotonic() + 60
        while not started.exists():  # the command holds the lock and waits in the engine
            assert child.poll() is None, child.communicate()
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert entry.with_suffix(".lock").exists()
        child.send_signal(signal.SIGTERM)
        _, err = child.communicate(timeout=60)
    finally:
        child.kill()
    assert child.returncode == 128 + signal.SIGTERM, err
    assert [path.name for path in cache.iterdir()] == [entry.name]
    assert entry.read_bytes() == before
