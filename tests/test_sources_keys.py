"""Tests of `store-key`: the check of a key with its service, the key file and the command in a terminal.

Responsibilities:
  - Check that a taken key is kept beside the other lines, in place of an earlier one, readable by the owner alone
  - Check that a refused key, a failed request, an empty or cancelled input, a terminal that would show it and a call
    without one and without a key in the file keep the file as it is and show no part of the key
  - Check that without a terminal the key in the file is checked, and that a Zotero key without write access is refused

Design principles:
  - The services answer through fake transports; the keys are invented

This module does NOT:
  - Test the access rights of a Zotero key (test_sources_zotero)
"""

import getpass
import stat
import sys
from http.client import IncompleteRead
from pathlib import Path

import pytest
from test_sources_zotero import KEY, PDF, FakeZotero

from literature_evidence_map import cli
from literature_evidence_map.sources import sources_http as http
from literature_evidence_map.sources import sources_keys as keys

OTHER = "# keys\nOPENALEX_API_KEY=old1\nELSE=1\n"


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Stand in for a terminal in which the user pastes `KEY`."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: f" {KEY} ")
    return monkeypatch


def test_a_checked_key_stands_in_the_file_beside_the_others(terminal: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = tmp_path / ".secrets/api.env"
    server = FakeZotero()
    terminal.setitem(keys.check.__kwdefaults__ or {}, "library", server)
    terminal.setitem(keys.check.__kwdefaults__ or {}, "transport", lambda url: (200 if url.endswith(KEY) else 401, b"{}"))
    assert cli.main(["store-key", "zotero", "--env-file", str(file)]) == 0
    assert file.read_text(encoding="utf-8") == f"ZOTERO_API_KEY={KEY}\n"
    assert (stat.S_IMODE(file.stat().st_mode), stat.S_IMODE(file.parent.stat().st_mode)) == (0o600, 0o700)
    file.write_text(OTHER, encoding="utf-8")
    for service in ("zotero", "openalex", "zotero"):
        assert cli.main(["store-key", service, "--env-file", str(file)]) == 0
    assert file.read_text(encoding="utf-8") == f"# keys\nELSE=1\nOPENALEX_API_KEY={KEY}\nZOTERO_API_KEY={KEY}\n"
    printed = capsys.readouterr()
    assert "opens the personal library" in printed.out
    assert KEY not in printed.out + printed.err


@pytest.mark.parametrize("case", ["refused", "failed", "broken", "empty", "cancelled", "shown", "no-terminal"])
def test_without_a_taken_key_the_file_stays_and_the_reason_names_no_key(
    terminal: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    file = tmp_path / "api.env"
    file.write_text(OTHER, encoding="utf-8")

    def answer(url: str) -> tuple[int, bytes]:
        if case == "failed":
            raise http.SourceError(url)
        if case == "broken":
            raise IncompleteRead(PDF)
        return 403, b""

    terminal.setitem(keys.check.__kwdefaults__ or {}, "transport", answer)
    if case == "empty":
        terminal.setattr(getpass, "getpass", lambda _prompt: "")
    if case in {"cancelled", "shown"}:
        ending = KeyboardInterrupt() if case == "cancelled" else getpass.GetPassWarning("Can not control echo")
        terminal.setattr(getpass, "getpass", lambda _prompt: (_ for _ in ()).throw(ending))
    if case == "no-terminal":
        terminal.setattr(sys.stdin, "isatty", lambda: False)
        file.write_text(OTHER.replace("old1", ""), encoding="utf-8")
    before = file.read_text(encoding="utf-8")
    with pytest.raises(SystemExit) as ended:
        cli.main(["store-key", "openalex", "--env-file", str(file)])
    printed = capsys.readouterr()
    reasons = {
        "refused": "OpenAlex refuses this key",
        "failed": "could not be asked (SourceError)",
        "broken": "could not be asked (IncompleteRead)",
        "empty": "this is no key",
        "cancelled": "no key was given",
        "shown": "Can not control echo",
        "no-terminal": "no openalex key stands in",
    }
    assert (ended.value.code, reasons[case] in printed.err, KEY in printed.out + printed.err) == (1, True, False)
    assert file.read_text(encoding="utf-8") == before


def test_without_a_terminal_the_key_in_the_file_is_checked_for_writing_too(
    terminal: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "api.env"
    file.write_text(f"ZOTERO_API_KEY={KEY}\n", encoding="utf-8")
    server = FakeZotero()
    terminal.setitem(keys.check.__kwdefaults__ or {}, "library", server)
    terminal.setattr(sys.stdin, "isatty", lambda: False)
    call = ["store-key", "zotero", "--env-file", str(file)]
    assert cli.main(call) == 0
    server.access["write"] = False
    with pytest.raises(SystemExit):
        cli.main(call)
    printed = capsys.readouterr()
    assert ("the key stands in" in printed.out, "no write access" in printed.err, KEY in printed.out + printed.err) == (True, True, False)
    assert file.read_text(encoding="utf-8") == f"ZOTERO_API_KEY={KEY}\n"
