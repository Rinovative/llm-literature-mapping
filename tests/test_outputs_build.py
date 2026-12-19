"""Tests of `build`: the page, the workbook, the deck and the `.bib` written as new dated files under the project lock.

Responsibilities:
  - Check that a build writes the three outputs and the `.bib` as `<name>_<YYYY-MM-DD_HHMM>.<kind>` into `outputs/`
    (created when missing) and the check report as `reports/build-<YYYY-MM-DD_HHMM>.md`, the page with the PDF base
    `../pdfs/`, from one load of the project, holding the project lock from the load to every publication and
    publishing through the project's slot
  - Check that a build of a project listing no output still writes the `.bib`, without the excluded works, and its
    section in the report, and that an existing `.bib` of the same minute refuses the build before anything is
    published
  - Check that the build passes each builder its theme, dark unless the project lists the output light (each output
    listed in turn), and the deck the real path of the project's slide template of the deck's theme, and that a slide
    template whose real path leaves the project refuses the build
  - Check that a second build in the same minute refuses and leaves the first files and report unchanged, and that a lock
    another process holds refuses the build before anything is written
  - Check the architecture extension end to end: a project with one embeds it in the page's payload with its current
    work keys, its figures and its lane diagram; a project without has no payload member; a broken work reference
    refuses the build with its field before anything is written

Design principles:
  - The project is the two-work project of test_outputs_xlsx listing all three outputs; the mount table is the test's,
    so the local file system check does not depend on the machine
  - The architecture is test_project_architecture's test-owned one

This module does NOT:
  - Test the content of the outputs or of the report (their own tests)
"""

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pytest
import test_project_architecture as architecture
from test_common_locks import held
from test_outputs_xlsx import ALPHA, BETA, SETTINGS, _write_project

from llm_literature_mapping.common import common_files
from llm_literature_mapping.common import common_locks as locks
from llm_literature_mapping.outputs import outputs_build as build
from llm_literature_mapping.project import project_schema as schema
from llm_literature_mapping.project import project_store as store

NOW = dt.datetime(2026, 12, 19, 14, 5, 59, tzinfo=dt.UTC)
NAMES = ["demo_2026-12-19_1405.html", "demo_2026-12-19_1405.xlsx", "demo_2026-12-19_1405.pptx", "demo_2026-12-19_1405.bib"]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return the project folder listing all three outputs, on a local file system by the test's mount table."""
    folder = _write_project(tmp_path / "project")
    store.write_record(folder / "project.yaml", schema.ProjectSettings.model_validate({**SETTINGS, "outputs": ["pptx", "html", "xlsx"]}))
    mounts = tmp_path / "mounts"
    mounts.write_text("rootfs / ext4 rw 0 0\n", encoding="utf-8")
    monkeypatch.setattr(locks, "MOUNTS", mounts)
    return folder


def _build(folder: Path) -> build.BuildResult:
    return build.build_outputs(folder, folder.parent / "cache", now=NOW, date=NOW.date())


def _payload(page: Path) -> dict[str, Any]:
    """Return the JSON payload a built page embeds."""
    text = page.read_text(encoding="utf-8")
    start = text.index('id="graph-data">') + len('id="graph-data">')
    return json.loads(text[start : text.index("</script>", start)])


def _probe(folder: Path) -> None:
    """Fail unless another holder of the project lock is refused right now."""
    with pytest.raises(locks.LockError, match="is held"), locks.hold_project(folder, "a probe"):
        pass


def test_a_build_writes_the_dated_outputs_under_the_lock_through_the_slot(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    load, write = store.load_project, common_files.write_new_bytes
    loads: list[Path] = []
    slots: list[Path | None] = []

    def loading(path: Path) -> store.Project:
        _probe(project)
        loads.append(path)
        return load(path)

    def writing(path: Path, data: bytes, *, temporary: Path | None = None) -> None:
        _probe(project)
        slots.append(temporary)
        write(path, data, temporary=temporary)

    monkeypatch.setattr(build.store, "load_project", loading)
    monkeypatch.setattr(common_files, "write_new_bytes", writing)
    result = _build(project)
    outputs = project.resolve() / "outputs"
    assert loads == [project.resolve()]  # one load, the report's counts included
    assert result.files == tuple(outputs / name for name in NAMES)
    assert slots == [project.resolve() / locks.SLOT] * 5  # the three outputs, the .bib and the report
    assert sorted(path.name for path in outputs.iterdir()) == sorted(NAMES)
    assert result.report == project.resolve() / "reports" / "build-2026-12-19_1405.md"
    assert result.report.read_text(encoding="utf-8").startswith("# Build check report 2026-12-19_1405\n")
    assert "../pdfs/" in result.files[0].read_text(encoding="utf-8")
    assert "architecture" not in _payload(result.files[0])  # no extension, no tab
    assert None not in (result.page, result.xlsx, result.slides)


def test_a_project_with_an_architecture_embeds_it_with_its_current_work_keys(project: Path) -> None:
    architecture.write(project, [ALPHA, BETA])
    embedded = _payload(_build(project).files[0])["architecture"]
    assert embedded["modules"]["M2"]["works"] == [ALPHA, BETA]
    assert embedded["variants"]["M2"][1] == ["B", "Variante B", [BETA]]
    assert embedded["basis"] == {"M1": {ALPHA: "Vorlage des Kerns."}}
    assert embedded["figures"] == {"S1": architecture.FIGURE, "S2": architecture.FIGURE}
    assert embedded["lanes"]["svg"] == architecture.LANES
    assert "figure" not in embedded["stages"][0]  # the figure travels inline, not as a path


def test_a_broken_work_reference_refuses_the_build_with_its_field_before_anything_is_written(project: Path) -> None:
    architecture.write(project, [ALPHA, "2099_Nobody_Missing"])
    with pytest.raises(ValueError, match=r"architecture\.json: modules\.M2\.works: '2099_Nobody_Missing' is not a work key"):
        _build(project)
    assert not (project / "outputs").exists()
    assert not (project / "reports").exists()


@pytest.mark.parametrize("light", ["html", "xlsx", "pptx"])
def test_each_output_is_built_dark_unless_listed_light_the_deck_on_its_themes_template(
    project: Path, monkeypatch: pytest.MonkeyPatch, light: str
) -> None:
    templates = {theme: f"templates/{theme}.pptx" for theme in ("dark", "light")}
    (project / "templates").mkdir()
    for name in templates.values():
        (project / name).write_bytes(b"")  # never opened: the deck is stubbed below
    settings = store.load_project(project).settings
    store.write_record(project / "project.yaml", settings.model_copy(update={"light_outputs": [light], "slide_templates": templates}))
    seen: dict[str, object] = {}
    page, workbook = build.graph_page.render_page, build.xlsx.build_xlsx

    def rendering(*args: Any, dark: bool, **kwargs: Any) -> Any:  # noqa: ANN401 - the builders' own types
        seen["html"] = dark
        return page(*args, dark=dark, **kwargs)

    def workbooking(*args: Any, dark: bool) -> Any:  # noqa: ANN401
        seen["xlsx"] = dark
        return workbook(*args, dark=dark)

    def decking(*_: Any, dark: bool, template: Path | None, **__: Any) -> Any:  # noqa: ANN401
        seen["pptx"] = (dark, template)
        return b"deck", None

    monkeypatch.setattr(build.graph_page, "render_page", rendering)
    monkeypatch.setattr(build.xlsx, "build_xlsx", workbooking)
    monkeypatch.setattr(build.slides, "build_slides", decking)
    _build(project)
    deck = "light" if light == "pptx" else "dark"
    assert seen == {"html": light != "html", "xlsx": light != "xlsx", "pptx": (light != "pptx", project.resolve() / templates[deck])}


def test_a_slide_template_whose_real_path_leaves_the_project_refuses_the_build(project: Path) -> None:
    outside = project.parent / "brand.pptx"
    outside.write_bytes(b"")  # a file, so only where it lies refuses it
    (project / "templates").mkdir()
    (project / "templates" / "brand.pptx").symlink_to(outside)
    settings = store.load_project(project).settings
    themed = {"outputs": ["pptx"], "slide_templates": {"dark": "templates/brand.pptx"}}
    store.write_record(project / "project.yaml", settings.model_copy(update=themed))
    with pytest.raises(ValueError, match=r"slide template 'templates/brand\.pptx' is no file inside the project"):
        _build(project)


def test_a_second_build_in_the_same_minute_refuses_and_keeps_the_first_files(project: Path) -> None:
    result = _build(project)
    first = {path: path.read_bytes() for path in (*result.files, result.report)}
    with pytest.raises(FileExistsError, match="exists"):
        _build(project)
    kept = [*(project.resolve() / "outputs").iterdir(), *(project.resolve() / "reports").iterdir()]
    assert {path: path.read_bytes() for path in kept} == first


def test_every_build_writes_the_bib_without_the_excluded_works(project: Path) -> None:
    settings = store.load_project(project).settings
    store.write_record(project / "project.yaml", settings.model_copy(update={"outputs": [], "exclusions": [BETA]}))
    result = _build(project)
    assert result.files == (project.resolve() / "outputs" / NAMES[3],)
    text = result.files[0].read_text(encoding="utf-8")
    assert f"@misc{{{ALPHA}," in text
    assert BETA not in text
    assert f"## BibTeX\n- publication data: from the database, not checked against the PDF\n- without publication data (1): {ALPHA}\n" in (
        result.report.read_text(encoding="utf-8")
    )


def test_an_existing_bib_of_the_same_minute_refuses_before_anything_is_published(project: Path) -> None:
    (project / "outputs").mkdir()
    (project / "outputs" / NAMES[3]).write_bytes(b"earlier")
    with pytest.raises(FileExistsError, match="exists"):
        _build(project)
    assert [path.name for path in (project / "outputs").iterdir()] == [NAMES[3]]
    assert not (project / "reports").exists()


def test_a_lock_another_process_holds_refuses_the_build(project: Path) -> None:
    with held(project / locks.PROJECT_LOCK), pytest.raises(locks.LockError, match="is held"):
        _build(project)
    assert not (project / "outputs").exists()
