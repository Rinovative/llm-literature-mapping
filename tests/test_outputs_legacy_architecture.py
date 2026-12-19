"""Tests of the replacement of a legacy page's architecture stages by the stages of a data document on a synthetic page.

Responsibilities:
  - Check the derived stage fields (cumulative modules, added, visible and reference choices with a fixed choice)
  - Check the rewritten detail flows, drawings, variants, masters, text replacements, overall description, engine
    patches and the position of the page script, determinism, unchanged inputs and the syntax of the embedded script
  - Check that a manual figure replaces its module's drawing in place and that the revision script reads figure
    paths only inside the data document's folder and refuses a malformed document or a path outside that folder
    with the validation error before it reads any figure
  - Check one refusal per contract branch of the document, its agreement with the page, the variant region, the
    availability rule, the figures (also the manual ones), the text replacements, the masters, the anchors, stale
    old stage ids and a page already embedded

Design principles:
  - One small page string with a minimal version of every literal and anchor of the legacy engine; assertions
    parse the embedded JSON and check the engine patches by their exact texts
  - Each refusal case changes one input, keeps the figure keys consistent and matches a token unique to its branch

This module does NOT:
  - Run the page in a browser or test the behaviour of the page script or of the patched engine
"""

import copy
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from llm_literature_mapping.outputs import outputs_legacy_architecture as module

_NODE = Path("/usr/bin/node")
_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "migration" / "revise_legacy_graph.py"
# The legacy engine's anchor texts, pinned here independently of the module's constants.
_ASSET_ANCHOR = "initArchStageControls();\nfor(const button of document.querySelectorAll('[data-map-layout]'))"
_PARTS_ANCHOR = "const architectureParts="
_ARCH_DATA = {
    "B01": {"name": "Suche", "purpose": "Nachbarn finden."},
    "B02": {"name": "Wand", "purpose": "Ab G2 eine Temperatur fuehren."},
    "B03": {"name": "Gedaechtnis", "purpose": "Verlauf je Kontakt."},
    "B04": {"name": "Material", "purpose": "Lokaler Zustand."},
    "B05": {"name": "Korrektur", "purpose": "Iterativ."},
}
_CONFIG = {
    "core": ["B01"],
    "groups": [{"title": "Alles", "ids": ["B01", "B02", "B03", "B04", "B05"]}],
    "stages": [
        {"id": "G1", "label": "Alt eins", "ids": ["B01"], "added": ["B01"], "added_choices": ["B01-0"], "visible_choices": ["B01-0"]},
        {"id": "G2", "label": "Alt zwei", "ids": ["B01", "B02"], "added": ["B02"], "added_choices": [], "visible_choices": ["B01-0"]},
    ],
    "requires": {"B02": ["B01"], "B05": ["B03"]},
    "manual_only": ["B03", "B04"],
}
_FLOWS = {"G1": [{"nodes": ["a", "b"], "edges": []}, "Alt eins"], "base": [{"nodes": [], "edges": []}, "Basis"], "G2": [{}, "Alt zwei"]}
_FLOWS["B04"] = [{"nodes": [], "edges": []}, "Material"]
_DRAWINGS = {"G1": "<svg>g1</svg>", "B04": "<svg>b04</svg>", "G2": "<svg>g2</svg>"}
_ITEMS = [[block, 0, 0, 1] for block in _ARCH_DATA]
_SECTION = {"i": 0, "x": 0, "y": 0, "w": 10, "h": 10, "items": _ITEMS, "variants": [["B01-0", 0, 0, 1], ["B01-1", 2, 0, 1]]}
_MASTERS = {"desktop": {"frame": [0, 0, 10, 10], "sections": [_SECTION], "paths": {"0-1": [[0, 0], [1, 1]]}, "underpass": [0, 0]}}
_ENGINE = (
    "const archStagePresets = [...archStageConfig.stages,{\n  id:'all', label:'Gesamtansicht',\n"
    "  description:'Alle Bausteine; das Material ab G2 einzeln.'\n}];\n"
    "function archSemanticChoiceAvailable(choice){\n  return archStageHas(choice.split('-')[0])&&(choice!=='B03-2'||archStageHas('B05'));\n}\n"
    "const archSignalsByScope={B06:'B06',B11:'B11'};\n"
    "function archDetailRow(id){return '<div>'+(functionDrawings[id]||functionDrawings.G1)+'</div>';}\n"
    "function archDetailActiveFlow(id){return id==='G1'&&!archStageChoiceHas('B01-0')?'base':id;}\n"
    "function markStage(stage){return stage.id==='all'?'Zusätzlich gegenüber G2':'Neu in '+stage.id;}\n"
    "function renderArchStageSummary(preset,matching){const all=preset.id==='all',refs=[],refsByFlow=new Map(),content={};\n"
    "  if(matching){content.innerHTML=['B06','B11'].map(id=>archDetailRow(id,[id],true)).join('');return;}\n"
    "  if(!all)return;\n"
    "  else if(all&&refs.some(ref=>ref==='B06'||ref==='B11'))for(const ref of refs.filter(r=>r==='B06'||r==='B11'))refsByFlow.set(ref,[ref]);\n}\n"
    "function updateArchStageControls(note=''){}\n"
    "function initArchStageControls(){}\n"
)
_PAGE = (
    f'<html><script type="application/json" id="archData">{json.dumps(_ARCH_DATA)}</script>\n<script>\n'
    "const archVariants={\n B01:[\n  ['Voll','Vollaufbau','P1'],\n  ['Puffer','Gepufferte [Liste','P2']\n ]\n};\n"
    'Object.assign(archVariants,{"B04":[["Fest","Fester Zustand","P3"]]});\n'
    f"{_PARTS_ANCHOR}[];\n"
    f"const archStageConfig = {json.dumps(_CONFIG)};\n"
    f"const archDetailFlows={json.dumps(_FLOWS)};\n"
    f"const functionDrawings={json.dumps(_DRAWINGS)};\n"
    'const implementation={"basis":{"B01":{"P1":"Suche\\u00e4 wie G10 beschrieben"}}};\n'
    'const moduleGuidance={"B01":["Kern"],"B05":["Optional"]};\n'
    f"const archStageMasters={json.dumps(_MASTERS)};\n"
    f"{_ENGINE}{_ASSET_ANCHOR}button.addEventListener('click',()=>{{}});\n</script></html>"
)


def _stage(stage_id: str, added: list[str], groups: list[dict[str, Any]], fixed: list[str]) -> dict[str, Any]:
    texts = {key: f"{stage_id} {key}" for key in ("label", "question", "important_when", "description", "copy")}
    return {
        "id": stage_id,
        **texts,
        "added": added,
        "choice_groups": groups,
        "fixed_choices": fixed,
        "figure": f"{stage_id}.svg",
        "source_slides": [1],
    }


_CHOICES = ("B01-0", "B01-1", "B03-0", "B03-1", "B03-2")  # every visible or reference choice of the document
_DOCUMENT: dict[str, Any] = {
    "schema": "legacy-architecture-1",
    "note": "synthetic",
    "manual_only": ["B04"],
    "variants": {"B03": [["Ohne", "Kein Gedaechtnis", ""], ["Korn", "Je Korn", "P4"], ["Kontakt", "Je Kontakt", "P5"]]},
    "stages": [
        _stage("S1", ["B01", "B02"], [{"title": "Suche", "options": ["B01-0", "B01-1"], "reference": "B01-0"}], []),
        _stage("S2", ["B03", "B05"], [{"title": "Gedaechtnis", "options": ["B03-0", "B03-1", "B03-2", "B05"], "reference": "B03-1"}], []),
        _stage("S3", [], [], ["B01-1"]),
    ],
    "text_replacements": [["Ab G2 eine Temperatur", "Ab S2 eine Temperatur"]],
    "all_description": "Alle Bausteine ab S1; das Material einzeln.",
    "masters": {
        "desktop": _MASTERS["desktop"] | {"frame": [0, 0, 20, 20], "sections": [_SECTION | {"variants": [[choice, 1, 1, 2] for choice in _CHOICES]}]}
    },
    "lanes": [],
    "state_module": "B01",
    "state_inputs": [],
}
_FIGURE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5"/></svg>'
_FIGURES = {"S1": _FIGURE, "S2": _FIGURE, "S3": _FIGURE}


def _embed(page: str = _PAGE, document: dict[str, Any] | None = None, figures: dict[str, str] | None = None) -> str:
    return module.embed_architecture(page, _DOCUMENT if document is None else document, _FIGURES if figures is None else figures)


def _json_after(text: str, prefix: str, terminator: str = ";") -> Any:  # noqa: ANN401
    start = text.index(prefix) + len(prefix)
    value, end = json.JSONDecoder().raw_decode(text, start)
    assert text.startswith(terminator, end)
    return value


def _changed(path: tuple[Any, ...], value: object) -> dict[str, Any]:
    """Return a copy of the document with the value at the key path replaced (a missing last key is added)."""
    document = copy.deepcopy(_DOCUMENT)
    target = document
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return document


def _group(stage: int, group: dict[str, Any]) -> dict[str, Any]:
    return _changed(("stages", stage, "choice_groups"), [group])


def _section(**changes: object) -> dict[str, Any]:
    """Return a copy of the document whose master section has the changed fields."""
    return _changed(("masters", "desktop", "sections", 0), _DOCUMENT["masters"]["desktop"]["sections"][0] | changes)


def _without_variants() -> dict[str, Any]:
    """Return a copy of the document without variants, B03 options and masters, which the page's own masters cover."""
    document = _group(1, {"title": "Korrektur", "options": ["B05"], "reference": "B05"}) | {"variants": {}}
    del document["masters"]
    return document


def test_derived_stage_fields() -> None:
    config = _json_after(_embed(), "const archStageConfig = ")
    s1, s2, s3 = config["stages"]
    assert [s1["ids"], s2["ids"], s3["ids"]] == [["B01", "B02"], ["B01", "B02", "B03", "B05"], ["B01", "B02", "B03", "B05"]]
    assert s2["added_choices"] == ["B03-0", "B03-1", "B03-2"]  # the module-id option B05 is not a choice
    assert s2["visible_choices"] == ["B01-0", "B01-1", "B03-0", "B03-1", "B03-2"]
    assert s3["visible_choices"] == ["B01-1", "B03-0", "B03-1", "B03-2"]  # the fixed choice replaces B01's set
    assert [s1["reference_choices"], s2["reference_choices"], s3["reference_choices"]] == [["B01-0"], ["B01-0", "B03-1"], ["B01-1", "B03-1"]]
    assert set(s1) == {
        "id",
        "label",
        "ids",
        "added",
        "added_choices",
        "visible_choices",
        "reference_choices",
        "description",
        "question",
        "important_when",
    }
    assert config["manual_only"] == ["B04"]
    assert config["core"] == _CONFIG["core"]
    assert list(config) == list(_CONFIG)


def test_detail_flows_and_drawings_replace_the_old_stages() -> None:
    output = _embed()
    flows = _json_after(output, "const archDetailFlows=")
    assert list(flows) == ["base", "B04", "S1", "S2", "S3"]
    assert flows["S2"] == [{"nodes": [], "edges": []}, "S2 copy"]
    drawings = _json_after(output, "const functionDrawings=")
    assert list(drawings) == ["B04", "S1", "S2", "S3"]
    assert drawings["S1"].startswith('<svg class="archFigure" xmlns=')


def test_document_variants_are_assigned_before_the_parts() -> None:
    output = _embed()
    inserted = output[output.rindex("Object.assign(archVariants,") :]  # the page's own assignment comes first
    assigned = _json_after(inserted, "Object.assign(archVariants,", ");\n" + _PARTS_ANCHOR)
    assert assigned == _DOCUMENT["variants"]
    assert _embed(document=_without_variants()).count("Object.assign(archVariants,") == 1  # only the page's own


def test_masters_are_replaced_only_when_given() -> None:
    assert _json_after(_embed(), "const archStageMasters=") == _DOCUMENT["masters"]
    assert _json_after(_embed(document=_without_variants()), "const archStageMasters=") == _MASTERS


def test_text_replacements_overall_description_and_engine_patches() -> None:
    output = _embed()
    assert _json_after(output, '<script type="application/json" id="archData">', "</script>")["B02"]["purpose"] == "Ab S2 eine Temperatur fuehren."
    assert "\n  description:'Alle Bausteine ab S1; das Material einzeln.'\n}];" in output
    assert "functionDrawings[id]||functionDrawings.S1)" in output
    assert "function archDetailActiveFlow(id){return id;}" in output  # no legacy base fallback
    assert "'Zusätzlich gegenüber S3'" in output
    assert "const archSignalsByScope=Object.fromEntries(archStageConfig.manual_only.map(id=>[id,id]));" in output
    assert "content.innerHTML=archStageConfig.manual_only.map(id=>archDetailRow(id,[id],true)).join('');" in output
    assert (
        "else if(all&&refs.some(ref=>archStageConfig.manual_only.includes(ref)))"
        "for(const ref of refs.filter(r=>archStageConfig.manual_only.includes(r)))refsByFlow.set(ref,[ref]);"
    ) in output
    assert "functionDrawings.G1" not in output
    assert "gegenüber G2" not in output
    assert "ab G2" not in output
    assert "'B06'" not in output


def test_manual_figure_replaces_the_modules_drawing() -> None:
    manual = _FIGURE.replace('width="5"', 'width="7"')
    output = _embed(document=_changed(("manual_figures",), {"B04": "B04.svg"}), figures=_FIGURES | {"B04": manual})
    drawings = _json_after(output, "const functionDrawings=")
    assert list(drawings) == ["B04", "S1", "S2", "S3"]  # replaced in place, no new key
    assert drawings["B04"] == manual.replace("<svg ", '<svg class="archFigure" ', 1)
    assert drawings["S1"] == _json_after(_embed(), "const functionDrawings=")["S1"]
    assert _json_after(output, "const archDetailFlows=") == _json_after(_embed(), "const archDetailFlows=")


def _script() -> ModuleType:
    """Load the revision script as a module."""
    spec = importlib.util.spec_from_file_location("revise_legacy_graph", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_scripts_figure_paths_stay_inside_the_documents_folder(tmp_path: Path) -> None:
    script = _script()
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "S1.svg").write_text("s1", encoding="utf-8")
    (folder / "B04.svg").write_text("b04", encoding="utf-8")
    (tmp_path / "outside.svg").write_text("outside", encoding="utf-8")
    document = {"stages": [{"id": "S1", "figure": "S1.svg"}], "manual_figures": {"B04": "B04.svg"}}
    assert script._figures(document, folder) == {"S1": "s1", "B04": "b04"}
    assert script._figures({"stages": document["stages"]}, folder) == {"S1": "s1"}  # no manual figures
    for manual in ("../outside.svg", str(tmp_path / "outside.svg")):
        with pytest.raises(ValueError, match=r"figure 'B04': path .* is not a relative path inside the folder"):
            script._figures(document | {"manual_figures": {"B04": manual}}, folder)


@pytest.mark.parametrize(
    ("manual", "token"),
    [
        pytest.param(None, "manual_figures must be an object of manual-only module id to figure path string", id="not-an-object"),
        pytest.param({"B04": 7}, "manual_figures must be an object of manual-only module id to figure path string", id="path-not-a-string"),
        pytest.param({"B05": "B05.svg"}, r"manual_figures \['B05'\] are not in manual_only", id="not-manual-only"),
        pytest.param({"B04": "../B04.svg"}, r"figure 'B04': path '\.\./B04\.svg' is not a relative path inside the folder", id="outside-the-folder"),
    ],
)
def test_script_refuses_a_malformed_document_before_it_reads_a_figure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, manual: object, token: str
) -> None:
    (tmp_path / "architecture.json").write_text(json.dumps(_changed(("manual_figures",), manual)), encoding="utf-8")
    (tmp_path / "graph.json").write_text("{}", encoding="utf-8")
    names = {"--page": "page.html", "--layout-input": "graph.json", "--architecture": "architecture.json", "--output": "out.html"}
    monkeypatch.setattr(sys, "argv", ["revise_legacy_graph.py", *(part for flag, name in names.items() for part in (flag, str(tmp_path / name)))])
    # No figure file exists, so a figure read before the refusal would raise FileNotFoundError instead.
    with pytest.raises(ValueError, match=token):
        _script().main()


def test_page_script_precedes_the_stage_picker() -> None:
    output = _embed()
    marker = "const archDocBaseSummary=renderArchStageSummary;"
    assert output.count(marker) == 1
    assert output.index("function initArchStageControls(){}") < output.index(marker) < output.index(_ASSET_ANCHOR)


def test_embedding_is_deterministic_and_leaves_inputs_unchanged() -> None:
    document, figures = copy.deepcopy(_DOCUMENT), dict(_FIGURES)
    assert _embed(document=document, figures=figures) == _embed()
    assert document == _DOCUMENT
    assert figures == _FIGURES


@pytest.mark.skipif(not _NODE.exists(), reason=f"{_NODE} is not installed")
def test_embedded_script_is_syntactically_valid(tmp_path: Path) -> None:
    script = re.search(r"<script>(.*)</script>", _embed(), flags=re.DOTALL)
    assert script is not None
    source = tmp_path / "page.js"
    source.write_text(script.group(1), encoding="utf-8")
    subprocess.run([str(_NODE), "--check", str(source)], check=True, capture_output=True, text=True)  # noqa: S603


_LOOKALIKE = {"title": "Gedaechtnis", "options": ["B03-0", "B03-1", "B03-2", "B05-0"], "reference": "B03-1"}  # B05 has no variants
_REPLACEMENT = _DOCUMENT["text_replacements"][0]  # kept next to a refused replacement, so no old stage id stays


@pytest.mark.parametrize(
    ("call", "token"),
    [
        pytest.param(lambda: _embed(document=_changed(("extra",), 1)), r"unknown top-level keys \['extra'\]", id="top-level-key"),
        pytest.param(lambda: _embed(document=_changed(("note",), 1)), "note must be a string", id="note"),
        pytest.param(lambda: _embed(document=_changed(("stages", 0, "delta"), "x")), r"unknown \['delta'\]", id="stage-key"),
        pytest.param(
            lambda: _embed(document=_changed(("stages", 1, "id"), "all"), figures={"S1": _FIGURE, "all": _FIGURE, "S3": _FIGURE}),
            "is a reserved stage id",
            id="stage-id-reserved",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("stages", 1, "id"), "B04"), figures={"S1": _FIGURE, "B04": _FIGURE, "S3": _FIGURE}),
            "collide with old stage ids or flow or drawing keys",
            id="stage-id-collides",
        ),
        pytest.param(lambda: _embed(document=_changed(("stages", 0, "added"), ["B01", "B02", "B09"])), "unknown module 'B09'", id="unknown-module"),
        pytest.param(lambda: _embed(document=_changed(("manual_only",), [])), r"coverage gap: .* \['B04'\]", id="coverage-gap"),
        pytest.param(lambda: _embed(document=_changed(("manual_only",), ["B04", "B05"])), "added more than once", id="added-twice"),
        pytest.param(
            lambda: _embed(_PAGE.replace('"core": ["B01"]', '"core": ["B01", "B03"]')), r"lacks the core modules \['B03'\]", id="core-missing"
        ),
        pytest.param(
            lambda: _embed(document=_changed(("stages", 0, "added"), ["B01", "B02", "B05"])), r"requires gap: 'B05' needs \['B03'\]", id="requires"
        ),
        pytest.param(
            lambda: _embed(document=_group(0, {"title": "Suche", "options": ["B01-0", "B01-2"], "reference": "B01-0"})),
            "option 'B01-2' is not admissible",
            id="option-out-of-range",
        ),
        pytest.param(
            lambda: _embed(document=_group(0, {"title": "Suche", "options": ["B01-0", "B03-0"], "reference": "B01-0"})),
            "option 'B03-0' is not admissible",
            id="option-module-absent",
        ),
        pytest.param(
            lambda: _embed(document=_group(1, {"title": "Gedaechtnis", "options": ["B03-0", "B03-1", "B03-2", "B01-1"], "reference": "B03-1"})),
            "option 'B01-1' is offered again",
            id="option-offered-again",
        ),
        pytest.param(
            lambda: _embed(document=_group(0, {"title": "Suche", "options": ["B01-0"], "reference": "B01-1"})),
            "reference 'B01-1' is not among the options",
            id="reference",
        ),
        pytest.param(
            lambda: _embed(document=_group(1, {"title": "Korrektur", "options": ["B05"], "reference": "B05"})),
            "'B03' has variants but no visible variant",
            id="variant-not-visible",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("stages", 0, "fixed_choices"), ["B03-0"])),
            "fixed choice 'B03-0' is not a variant id",
            id="fixed-choice",
        ),
        pytest.param(
            lambda: _embed(document=_group(0, {"title": "Suche", "options": ["B01-0"], "reference": "B01-0"})),
            "fixed choice 'B01-1' is neither visible before this stage nor among its options",
            id="fixed-choice-not-visible",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("variants", "B04"), [["a", "b", "c"]])), "already has variants in the page", id="variants-in-page"
        ),
        pytest.param(
            lambda: _embed(_PAGE.replace(" B01:[\n", " // B05:[['x','y','z']]\n B01:[\n"), _group(1, _LOOKALIKE)),
            "option 'B05-0' is not admissible",
            id="variant-key-in-comment",
        ),
        pytest.param(
            lambda: _embed(_PAGE.replace("'Vollaufbau'", "'Vollaufbau B05:[[1]]'"), _group(1, _LOOKALIKE)),
            "option 'B05-0' is not admissible",
            id="variant-key-in-string",
        ),
        pytest.param(lambda: _embed(_PAGE.replace("'Vollaufbau'", "`Vollaufbau`")), "template literal", id="variant-backtick"),
        pytest.param(
            lambda: _embed(_PAGE.replace('"B02": ["B01"]', '"B02": null')),
            r"archStageConfig\.requires\['B02'\] must be a list of strings",
            id="config-requires",
        ),
        pytest.param(lambda: _embed(_PAGE.replace('"id": "G2"', '"id": "G1"')), "archStageConfig stage ids must be unique", id="config-stage-ids"),
        pytest.param(
            lambda: _embed(_PAGE.replace("archStageHas('B05')", "archStageHas('B04')")),
            "stage 'S2': choice 'B03-2' needs module 'B04'",
            id="availability-gate",
        ),
        pytest.param(lambda: _embed(_PAGE.replace("[0])&&(choice", "[0])||(choice")), "is not the known availability rule", id="availability-shape"),
        pytest.param(
            lambda: _embed(_PAGE.replace('"B04": [{"nodes"', '"B4": [{"nodes"')),
            r"manual_only modules \['B04'\] have no archDetailFlows entry",
            id="manual-flow",
        ),
        pytest.param(lambda: _embed(figures={"S1": _FIGURE, "S2": _FIGURE}), r"figure keys \['S1', 'S2'\] must equal", id="figure-keys"),
        pytest.param(
            lambda: _embed(document=_changed(("manual_figures",), {"B04": "B04.svg"})),
            r"figure keys .* must equal the stage ids and manual",
            id="manual-figure-missing",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("manual_figures",), {"B05": "B05.svg"}), figures=_FIGURES | {"B05": _FIGURE}),
            r"manual_figures \['B05'\] are not in manual_only",
            id="manual-figure-not-manual",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("manual_figures",), {"B04": 7}), figures=_FIGURES | {"B04": _FIGURE}),
            "manual_figures must be an object of manual-only module id to figure path string",
            id="manual-figure-path",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("manual_figures",), {"B04": "B04.svg"}), figures=_FIGURES | {"B04": "<g/>"}),
            r"figures\['B04'\] must begin with its root <svg>",
            id="manual-figure-svg",
        ),
        pytest.param(
            lambda: _embed(figures=_FIGURES | {"S1": "<!-- <svg> -->" + _FIGURE}), "must begin with its root <svg> start tag", id="figure-start"
        ),
        pytest.param(
            lambda: _embed(figures=_FIGURES | {"S1": _FIGURE.replace("<svg ", '<svg class="x" ')}),
            "must not have a class attribute",
            id="figure-class",
        ),
        pytest.param(
            lambda: _embed(figures=_FIGURES | {"S2": _FIGURE.replace("<rect", "<!--><img src=x onerror=alert(1)>--><rect")}),
            "contains a comment, CDATA section",
            id="figure-comment",
        ),
        pytest.param(
            lambda: _embed(
                figures=_FIGURES
                | {"S2": _FIGURE.replace("<rect", '<foreignObject><iframe xmlns="http://www.w3.org/1999/xhtml" srcdoc="x"/></foreignObject><rect')}
            ),
            "element <foreignobject> is not in the SVG allowlist",
            id="figure-element",
        ),
        pytest.param(
            lambda: _embed(figures=_FIGURES | {"S3": _FIGURE.replace("<rect", '<use href="https://example.org/a.svg#b"/><rect')}),
            "has the href 'https://example.org/a.svg#b'",
            id="figure-href",
        ),
        pytest.param(
            lambda: _embed(figures=_FIGURES | {"S3": _FIGURE.replace("<rect", '<rect onclick="alert(1)"')}),
            "event-handler attribute on <rect>",
            id="figure-on-attribute",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("text_replacements",), [["nicht im Text", "x"]])),
            "replacement in the input page 'nicht im Text': expected exactly one match, found 0",
            id="replacement-not-found",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("text_replacements",), [["Ab G2 eine Temperatur", "Ab 'S2'"]])),
            "holds a control or forbidden character",
            id="replacement-forbidden",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("text_replacements",), [_REPLACEMENT, ["basis", "Basis"]])),
            "text replacement 'basis' lies outside",
            id="replacement-in-key",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("text_replacements",), [_REPLACEMENT, ["Neu in", "Neu ab"]])),
            "text replacement 'Neu in' lies outside",
            id="replacement-in-code",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("text_replacements",), [_REPLACEMENT, ["u00e4 wie", "u003c wie"]])),
            "text replacement 'u00e4 wie' lies outside",
            id="replacement-in-escape",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("text_replacements",), [_REPLACEMENT, ["Temperatur fuehren", "Temperatur fuehrt"]])),
            "overlap in the input page",
            id="replacement-overlap",
        ),
        pytest.param(
            lambda: _embed(_PAGE.replace("  description:'", "  hint:'")), "must hold exactly one description", id="overall-description-anchor"
        ),
        pytest.param(
            lambda: _embed(document=_changed(("all_description",), "Alles ab G2")),
            "stale stage id 'G2' in all_description",
            id="overall-description-stale",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("masters", "desktop", "sections"), [])),
            "sections must be a list as long as the page master's",
            id="masters-sections",
        ),
        pytest.param(
            lambda: _embed(document=_changed(("masters", "desktop", "frame"), None)), r"masters\['desktop'\]: frame must be 4", id="masters-frame"
        ),
        pytest.param(lambda: _embed(document=_section(x="3")), r"sections\[0\]: x, y, w and h must be numbers", id="masters-coordinate"),
        pytest.param(lambda: _embed(document=_section(i=1)), "and i equal to its index", id="masters-index"),
        pytest.param(
            lambda: _embed(document=_section(items=[slot for slot in _ITEMS if slot[0] != "B05"])),
            r"masters\['desktop'\] lacks slots for \['B05'\]",
            id="masters-module-slot",
        ),
        pytest.param(
            lambda: _embed(document=_section(variants=[[choice, 1, 1, 2] for choice in _CHOICES if choice != "B03-2"])),
            r"masters\['desktop'\] lacks slots for \['B03-2'\]",
            id="masters-variant-slot",
        ),
        pytest.param(lambda: _embed(_PAGE.replace(_ASSET_ANCHOR, "")), r"stage-picker anchor .* found 0", id="anchor-missing"),
        pytest.param(
            lambda: _embed(_PAGE.replace("function markStage", "function markAll(){return 'Zusätzlich gegenüber G2';}\nfunction markStage")),
            r"engine anchor .* found 2",
            id="anchor-twice",
        ),
        pytest.param(lambda: _embed(_PAGE.replace('"label": "Alt eins"', '"label": NaN')), "is not strict JSON", id="literal-not-strict"),
        pytest.param(lambda: _embed(document=_changed(("text_replacements",), [])), r"stale stage id 'G2' in archData\.B02\.purpose", id="stale"),
        pytest.param(lambda: _embed(_embed()), "already embedded", id="embedded-twice"),
    ],
)
def test_contract_violations_are_refused(call: Callable[[], str], token: str) -> None:
    with pytest.raises(ValueError, match=token):
        call()
