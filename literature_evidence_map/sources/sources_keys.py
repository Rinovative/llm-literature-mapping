"""The user's API keys: checked with their service and kept as `NAME=value` lines of the workspace's key file.

Responsibilities:
  - Ask the service whether it takes a key and say in one line what the key opens (`check`)
  - Put a checked key into the key file, in place of an earlier one of the same name (`save`)

Design principles:
  - A key goes only to its own service and into the key file, never into a text of this module, an error's included
  - A key its service refuses, or that could not be checked, is not kept, so a typing error shows at once
  - The other lines of the key file stay as they are; the file and a new folder are the owner's alone

This module does NOT:
  - Ask the user for a key (`cli_store_key`) or read the key file for a command (`sources_http.read_env_file`)
"""

import http.client
import re
from collections.abc import Callable
from pathlib import Path
from typing import Literal, get_args

from literature_evidence_map import common

from . import sources_fetch as fetch
from . import sources_http as http_source
from . import sources_zotero as zotero

type Service = Literal["openalex", "zotero"]
SERVICES: tuple[Service, ...] = get_args(Service.__value__)
VARIABLES: dict[Service, str] = {"openalex": http_source.KEY_VARIABLE, "zotero": zotero.KEY_VARIABLE}
_ASKED = "https://api.openalex.org/works?per-page=1&select=id&api_key="  # the smallest question with a key
_OK, _REFUSED = 200, frozenset({401, 403})


def check(
    service: Service, key: str, *, transport: Callable[[str], tuple[int, bytes]] = http_source.fetch, library: zotero.Transport = fetch.send
) -> str:
    """Return what the key opens.

    Raises
    ------
    ValueError
        If the text is no key, the service refuses it or it lacks an access, with what to change.
    http_source.SourceError
        If the service gives no answer to go by.

    """
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        msg = "this is no key: a key is one word of letters and digits"
        raise ValueError(msg)
    if service == "zotero":
        return zotero.open_library({VARIABLES[service]: key}, write=True, transport=library).name  # `zotero-find` writes
    try:
        status, _ = transport(_ASKED + key)
    except (OSError, http.client.HTTPException, http_source.SourceError) as error:
        msg = f"api.openalex.org could not be asked ({type(error).__name__}); try again later"  # the error may name the address with the key
        raise http_source.SourceError(msg) from None
    if status in _REFUSED:
        msg = "OpenAlex refuses this key: copy it again from https://openalex.org/settings/api"
        raise ValueError(msg)
    if status != _OK:
        msg = f"api.openalex.org answers HTTP {status}"
        raise http_source.SourceError(msg)
    return "OpenAlex"


def save(path: Path, service: Service, key: str) -> None:
    """Keep the key in the key file, which is made with its folder when missing; an earlier key of the service is replaced."""
    name = VARIABLES[service]
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    kept = [line for line in lines if line.partition("=")[0].strip() != name]
    common.files.replace_text(path, "".join(f"{line}\n" for line in [*kept, f"{name}={key}"]))
