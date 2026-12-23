"""Build the Zotero plugin and its update file from `zotero-plugin/` into `docs/zotero/`, where GitHub Pages serves them.

Responsibilities:
  - Pack the manifest and the code into `literature-evidence-map.xpi`
  - Write `updates.json`, which a Zotero with the plugin reads to find a newer version: version, link, hash and the
    Zotero versions, all from the manifest and the packed file

Design principles:
  - The same source gives the same bytes on every machine: fixed dates, order and rights, and no compression, whose
    result would depend on the zlib version

This module does NOT:
  - Choose the plugin's version, which is the tool's (tests/test_zotero_plugin.py compares them), or publish anything

Notes:
  Usage (from the checkout, after a change in `zotero-plugin/`):
    python scripts/zotero_plugin.py

"""

import hashlib
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE, OUT = ROOT / "zotero-plugin", ROOT / "docs" / "zotero"
XPI, UPDATES = "literature-evidence-map.xpi", "updates.json"


def build() -> dict[str, bytes]:
    """Return the two published files by name."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name in ("manifest.json", "bootstrap.js"):
            entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            entry.create_system, entry.external_attr = 3, 0o644 << 16  # Unix, on every platform
            archive.writestr(entry, (SOURCE / name).read_bytes())
    manifest = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))
    zotero = manifest["applications"]["zotero"]
    update = {
        "version": manifest["version"],
        "update_link": zotero["update_url"].removesuffix(UPDATES) + XPI,
        "update_hash": f"sha256:{hashlib.sha256(packed.getvalue()).hexdigest()}",
        "applications": {"zotero": {key: zotero[key] for key in ("strict_min_version", "strict_max_version")}},
    }
    updates = json.dumps({"addons": {zotero["id"]: {"updates": [update]}}}, indent=2) + "\n"
    return {XPI: packed.getvalue(), UPDATES: updates.encode()}


def main() -> None:
    """Write both files and name them."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, content in build().items():
        (OUT / name).write_bytes(content)
        print(f"{OUT / name}: {len(content)} bytes")


if __name__ == "__main__":
    main()
