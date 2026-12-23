# Development

For developers of the tool. Users start with [README.md](../README.md). [AGENTS.md](../AGENTS.md) holds the boundaries and invariants for agents working on the code; the contracts of the project folders, commands, data model and outputs are in [REFERENCE.md](../plugins/literature-evidence-map/skills/literature-evidence-map/REFERENCE.md), beside the skill. On the OST ICE cluster, see [ice.md](ice.md).

## Checkout

Install the command from a checkout with Python 3.12 and uv:

```bash
uv tool install .
literature-evidence-map --help
```

If the shell does not find the command, run `uv tool update-shell` once and open a new shell.

## Releases

A release is a Git tag `v<version>` whose version equals `version` in `pyproject.toml` and in `plugins/literature-evidence-map/.claude-plugin/plugin.json`; the skill names the same version, and the agent installs the command from that tag. `tests/test_cli_release.py` checks that these version strings and the install commands agree; that the tag exists on the released commit is the job of step 4.

Release steps, in this order:

1. Set the same version in `pyproject.toml`, `plugins/literature-evidence-map/.claude-plugin/plugin.json`, `zotero-plugin/manifest.json`, the skill's version sentence and the two install commands (`SKILL.md`, `sites/ice.md`), then build the Zotero plugin (below).
2. Bring `uv.lock` to the newest allowed dependency versions with `uv lock --upgrade` (on ICE: [ice.md](ice.md)), set each lower bound in `pyproject.toml` to the version now in `uv.lock`, re-lock and run the full test suite.
3. Commit on the default branch and tag the commit `v<version>`.
4. Push the branch and the tag in one atomic push, so the skill never names a missing tag: `git push --atomic origin <default branch> v<version>`.

The dependency rule: each lower bound in `pyproject.toml` is the version a release was tested with, each upper bound the next major version; a bound is raised only with a full test run.

## Map layout

The page's map layout is the same for every literature project, needs no manual work and is a deterministic build step: the same data give the same layout (sorted input, fixed seed). Cluster centres come from the quotient graph of the topic clusters, then a stress layout runs inside each cluster, followed by overlap removal of node and label boxes. A non-work node of a cluster with sub-themes belongs to the sub-theme for which its summed link weights to the cluster's works are largest (a guiding question or method group counts the links of the nodes below it); its runner-up becomes a second sub-theme when its summed weight is at least two thirds of the first one's, and a work takes as second sub-theme the first sub-theme of its own cluster among its further clusters. A cluster whose nodes form two or more groups (its sub-themes, one group per pair of sub-themes for the nodes shared by both and, when some nodes have none, the remaining nodes as one group) is laid out nested: each group gets its own frame, placed like the clusters at the top level, where the coupling pulls a pair group toward the groups of both its sub-themes. The published regions are rounded outlines around the node boxes: the convex hull of the boxes of a cluster's nodes (or of the nodes naming a sub-theme), its corners rounded by the region's margin (40 for a cluster, 12 for a sub-theme); ellipses remain only as the layout's internal frames, which keep the clusters and groups apart. The guarantee is the box containment: a sub-theme's outline encloses the box of every node that names it, so a shared node lies where its two outlines overlap, a cluster's outline holds its sub-theme outlines by construction, and whole groups are moved out of the outlines they do not name until no node box comes within the sub-theme margin of a sub-theme outline its node does not name (with one more unit of clearance, so the rounding of the embedded geometry cannot bring a box back in). When these moves find no arrangement within a fixed number of passes, the build does not stop: that cluster alone is laid out again with every node in its first sub-theme only, so its sub-theme outlines share no nodes (a sub-theme that nodes name only as their second then has no outline), and `build` prints one line naming the cluster. Edge-type weights pull strongly related nodes together, and edges between clusters are bundled through ports where the line between the outline centroids leaves each outline. Positions, paths, cluster captions and sub-regions of the topic-cluster overview are computed at build time and embedded; the radial view and the compact neighbour view are laid out in the browser, the latter with the same closed-form bundling, and below a map width of 740 px the browser places the overview's cluster captions. The code is `literature_evidence_map/layout/`; its quality metrics (node and label overlaps, labels over other nodes, edge crossings, cluster separation, determinism hash) are tested in `tests/test_layout_*.py` on two anonymised example graphs in `tests/fixtures/layout/`, the separation and overlap of sub-theme outlines on a synthetic graph in `tests/test_layout_result.py`, the outlines themselves in `tests/test_layout_outline.py`.

## Demo

The README's pictures and its demo link come from one demo project: twelve open-access arXiv papers on diffusion models (keys and arXiv ids in `docs/404.html`), kept by the author outside the repository with its PDFs. `docs/demo/` holds the knowledge graph, deck and workbook of its latest build under fixed names (`diffusion.html`, `.pptx`, `.xlsx`); they are the only built outputs in Git. The deck and workbook were added once with `git add -f`, so `.gitignore` still ignores every other such file, and the CI history check exempts exactly their two paths. GitHub Pages serves `docs/` from the default branch (`.nojekyll` turns off Jekyll). The PDFs are not published, because most of the papers' licences do not allow redistribution: the page links each PDF where the project files it, and Pages answers such a link with `docs/404.html`, which shows that place and links the paper on arXiv. After rebuilding the demo, copy the three outputs under the same names, update the map in `docs/404.html` when works or PDF names change, take the README pictures again with `python scripts/demo_site.py pictures`, and check every PDF link with `python scripts/demo_site.py check` (with `--live` after the push, on the published site).

## Zotero plugin

The Zotero plugin that searches for PDFs by itself has its source in `zotero-plugin/`. After a change there or a new version, `python scripts/zotero_plugin.py` builds `docs/zotero/literature-evidence-map.xpi` and `updates.json`, which GitHub Pages serves and from which an installed plugin updates itself; a test fails when they do not match the source. For a new major version of Zotero, try the plugin there, then raise `strict_max_version` in the manifest.

## Internal tools

`scripts/recall_test.py` and the recall code (`literature_evidence_map/sources/sources_recall.py`) are the author's internal recall test of the search; they are not needed to use the tool.
