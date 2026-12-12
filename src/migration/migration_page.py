"""Reader of a legacy graph page: its embedded dataset and two script constants as plain JSON objects.

Responsibilities:
  - Parse the one `<script id="dataset" type="application/json">` element of a page as a JSON object
  - Parse the object literals of the script constants `clusterAtlas` (required) and `paperWebAccess` (optional)
  - Locate these three objects in the page text (`locate_payloads`), so a writer replaces exactly the spans the reader reads

Design principles:
  - Lossless and dumb: the objects are returned as parsed, without field semantics or renaming
  - Script elements are found by their parsed attributes; constants are searched only in the bodies of
    executable scripts, so JSON data can never shadow a declaration
  - One discovery: `read_legacy_page` returns the values `locate_payloads` finds, so reader and writer select the same spans
  - Fail closed: a missing or repeated dataset element, a missing or repeated `clusterAtlas`, a repeated
    `paperWebAccess`, any literal that is not a JSON object and content after a literal other than `;` or a
    line end raise ValueError naming the page

This module does NOT:
  - Map the legacy fields into the data model, run the page's script or read other script constants
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

_DATA_TYPE = "application/json"  # type of the dataset element
# Script types a browser executes: no or an empty type, `module` or a JavaScript MIME type (HTML standard).
_EXECUTABLE = re.compile(r"|module|(?:application|text)/(?:x-)?(?:ecma|java)script|text/(?:javascript1\.[0-5]|jscript|livescript)")
_LITERAL_END = re.compile(r"[ \t]*(?:[;\r\n]|\Z)")  # what may follow the object literal of a constant


@dataclass(frozen=True, slots=True)
class LegacyPage:
    """Parsed content of a legacy graph page.

    Attributes
    ----------
    dataset : Mapping[str, Any]
        JSON object of the embedded dataset element.
    cluster_atlas : Mapping[str, Any]
        Object literal of the `clusterAtlas` constant.
    web_access : Mapping[str, Any] | None
        Object literal of the `paperWebAccess` constant, None when the page has no such constant.

    """

    dataset: Mapping[str, Any]
    cluster_atlas: Mapping[str, Any]
    web_access: Mapping[str, Any] | None


@dataclass(frozen=True, slots=True)
class PayloadSpan:
    """A JSON object of the page with its place: `text[start:end]` is its JSON text."""

    start: int
    end: int
    value: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PayloadSpans:
    """The places of the dataset body and of the `clusterAtlas` and `paperWebAccess` literals; None for an absent constant."""

    dataset: PayloadSpan
    cluster_atlas: PayloadSpan
    web_access: PayloadSpan | None


class _Scripts(HTMLParser):
    """Collect the attributes, the body and the body's offset in the page of every closed script element."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self._lines = [0, *(match.end() for match in re.finditer("\n", text))]  # offset of each line start, as getpos() counts lines
        self.elements: list[tuple[dict[str, str | None], str, int]] = []
        self._open: tuple[dict[str, str | None], list[str], int] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Open a script element; of a repeated attribute the first counts, as in a browser."""
        if tag == "script":
            line, column = self.getpos()  # the start of the tag; its body follows the raw tag text
            self._open = (dict(reversed(attrs)), [], self._lines[line - 1] + column + len(self.get_starttag_text() or ""))

    def handle_data(self, data: str) -> None:
        """Collect the body of the open script element."""
        if self._open is not None:
            self._open[1].append(data)

    def handle_endtag(self, tag: str) -> None:
        """Close the open script element."""
        if tag == "script" and self._open is not None:
            self.elements.append((self._open[0], "".join(self._open[1]), self._open[2]))
            self._open = None


def _script_type(attributes: Mapping[str, str | None]) -> str:
    """Return the type of a script element as a browser compares it (stripped, lower-case, empty when absent)."""
    return (attributes.get("type") or "").strip().lower()


def _json_object(text: str, start: int, path: Path, what: str) -> tuple[dict[str, Any], int]:
    """Decode the JSON object that starts at `start` and return it with its end, or raise ValueError naming the page."""
    try:
        value, end = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as error:
        msg = f"{path}: {what} is not valid JSON ({error.msg} at position {error.pos})"
        raise ValueError(msg) from error
    if not isinstance(value, dict):
        msg = f"{path}: {what} is not a JSON object"
        raise ValueError(msg)  # noqa: TRY004 - the page content violates its contract, not a Python type
    return value, end


def _constant(scripts: Sequence[tuple[str, int]], name: str, path: Path) -> PayloadSpan | None:
    """Return the object literal of the one `const <name>` declaration in the executable scripts, None when there is none."""
    found = [(body, offset, match.end()) for body, offset in scripts for match in re.finditer(rf"\bconst\s+{name}\s*=\s*", body)]
    if not found:
        return None
    if len(found) > 1:
        msg = f"{path}: constant {name} is declared {len(found)} times"
        raise ValueError(msg)
    body, offset, start = found[0]
    if not body.startswith("{", start):
        msg = f"{path}: constant {name} is not a JSON object literal"
        raise ValueError(msg)
    value, end = _json_object(body, start, path, f"constant {name}")
    if _LITERAL_END.match(body, end) is None:
        msg = f"{path}: constant {name} has content after its object literal"
        raise ValueError(msg)
    return PayloadSpan(offset + start, offset + end, value)


def locate_payloads(text: str, path: Path) -> PayloadSpans:
    """Find and parse the dataset body and the `clusterAtlas` and `paperWebAccess` literals of a page text.

    Parameters
    ----------
    text : str
        Text of the page.
    path : Path
        The page's file, named in every error.

    Returns
    -------
    PayloadSpans
        Each object with its offsets in the text.

    Raises
    ------
    ValueError
        As `read_legacy_page`.

    """
    parser = _Scripts(text)
    parser.feed(text)
    parser.close()
    for _, body, offset in parser.elements:
        if text[offset : offset + len(body)] != body:  # the offsets of the parser must name the body it delivered
            msg = f"{path}: a script body at offset {offset} cannot be located in the page text"
            raise ValueError(msg)
    elements = parser.elements
    datasets = [
        (body, offset) for attributes, body, offset in elements if attributes.get("id") == "dataset" and _script_type(attributes) == _DATA_TYPE
    ]
    if len(datasets) != 1:
        msg = f"{path}: expected one dataset script element, found {len(datasets)}"
        raise ValueError(msg)
    body, offset = datasets[0]
    stripped = body.strip()
    dataset, end = _json_object(stripped, 0, path, "dataset")
    if end != len(stripped):
        msg = f"{path}: dataset has content after its JSON object"
        raise ValueError(msg)
    start = offset + len(body) - len(body.lstrip())
    scripts = [(body, offset) for attributes, body, offset in elements if _EXECUTABLE.fullmatch(_script_type(attributes))]
    cluster_atlas = _constant(scripts, "clusterAtlas", path)
    if cluster_atlas is None:
        msg = f"{path}: constant clusterAtlas is missing"
        raise ValueError(msg)
    return PayloadSpans(PayloadSpan(start, start + end, dataset), cluster_atlas, _constant(scripts, "paperWebAccess", path))


def read_legacy_page(path: Path) -> LegacyPage:
    """Read the dataset and the cluster and web-access constants of a legacy graph page.

    Parameters
    ----------
    path : Path
        HTML file of the page.

    Returns
    -------
    LegacyPage
        The parsed objects.

    Raises
    ------
    ValueError
        If the page has no or several dataset elements, the dataset is not a JSON object, `clusterAtlas` is
        missing, a constant is declared several times, is not a JSON object literal or is followed by more
        than `;` or a line end.

    """
    spans = locate_payloads(path.read_text(encoding="utf-8"), path)
    return LegacyPage(spans.dataset.value, spans.cluster_atlas.value, spans.web_access.value if spans.web_access else None)
