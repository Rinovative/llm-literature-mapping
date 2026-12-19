"""Tests of the recovery script: the refusal outside a Slurm job step, its force flag and the lock's removal when Slurm stops the job.

Responsibilities:
  - Check that the script exits with status 2 and writes nothing without `SLURMD_NODENAME`, and that it parses its
    arguments first: outside a Slurm job step `--help` exits with status 0 and a missing argument with argparse's
    error (status 2), not with the placement refusal
  - Check that the recovery is forced only under `--force`
  - Check that SIGTERM while the engine runs ends the script with status 143, removes the per-PDF lock and leaves the
    cache entry unchanged

Design principles:
  - The PDF has two blank pages, built with pypdfium2 in the test; the engine is substituted through
    `evidence_ocr._engine` in a child process that runs the script, so the signal reaches a real process

This module does NOT:
  - Check the outcomes of the recovery itself (test_evidence_text owns them) or run the real OCR engine
"""

import os
import runpy
import signal
import subprocess
import sys
import time
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from llm_literature_mapping.evidence import evidence_text as text

SCRIPT = Path(__file__).resolve().parents[1] / "ice" / "recover_texts.py"

# Runs the script with the arguments argv[2:] under an engine that marks the file argv[1] and then never returns
_SCRIPT_UNDER_BLOCKING_ENGINE = """
import runpy, sys, time
from pathlib import Path
from llm_literature_mapping.evidence import evidence_ocr
started = Path(sys.argv[1])
def build(threads):
    def recognise(image):
        started.touch()
        while True:
            time.sleep(0.01)
    return recognise
evidence_ocr._engine = build
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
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


def test_the_script_refuses_outside_a_slurm_job_step(blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setenv("SLURM_JOB_ID", "1")
    monkeypatch.delenv("SLURMD_NODENAME", raising=False)  # an salloc shell on the login node
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--cache", str(cache), str(blank_pdf)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 2
    assert list(cache.iterdir()) == []


@pytest.mark.parametrize("force", [False, True])
def test_the_script_passes_force_only_for_its_flag(
    blank_pdf: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, force: bool
) -> None:
    seen: list[bool] = []
    monkeypatch.setattr(text, "recover_page_texts", lambda _pdf, _cache, *, threads, force: seen.append(force) or f"done {threads > 0}")
    monkeypatch.setattr(signal, "signal", lambda *_arguments: None)  # the runner keeps its own handlers
    monkeypatch.setenv("SLURM_JOB_ID", "1")
    monkeypatch.setenv("SLURMD_NODENAME", "test-node")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--cache", str(tmp_path), *(["--force"] if force else []), str(blank_pdf)])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert (stopped.value.code, seen, capsys.readouterr().out) == (0, [force], f"{blank_pdf}: done True\n")


@pytest.mark.parametrize(("argv", "code", "shown"), [(["--help"], 0, "usage: recover_texts.py"), ([], 2, "the following arguments are required")])
def test_the_script_parses_its_arguments_before_the_placement_check(
    argv: list[str], code: int, shown: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SLURM_JOB_ID", raising=False)
    monkeypatch.delenv("SLURMD_NODENAME", raising=False)  # outside Slurm
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *argv])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    captured = capsys.readouterr()
    assert stopped.value.code == code
    assert shown in captured.out + captured.err
    assert "inside a Slurm job step on a compute node" not in captured.err


def test_sigterm_removes_the_lock_and_leaves_the_entry(blank_pdf: Path, tmp_path: Path) -> None:
    cache, started = tmp_path / "cache", tmp_path / "started"
    cache.mkdir()
    entry = cache / f"{text.load_page_texts(blank_pdf, cache).sha256}.json"
    before = entry.read_bytes()
    env = {**os.environ, "SLURM_JOB_ID": "1", "SLURMD_NODENAME": "test-node"}
    argv = [sys.executable, "-c", _SCRIPT_UNDER_BLOCKING_ENGINE, str(started), str(SCRIPT), "--cache", str(cache), str(blank_pdf)]
    child = subprocess.Popen(argv, cwd=SCRIPT.parents[1], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # noqa: S603 - the test's own interpreter and code
    try:
        deadline = time.monotonic() + 60
        while not started.exists():  # the script holds the lock and waits in the engine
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
