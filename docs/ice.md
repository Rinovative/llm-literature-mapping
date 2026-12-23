# literature-evidence-map on the OST ICE cluster

`ice/` and the skill's `sites/ice.md` serve the team at OST that works on its ICE cluster (login node `sricehpc01`, Slurm); everyone else can skip them.

## Environment

The checkout `repo/` has the sibling folders `../storage` for durable files and `../runtime` for the Python environment, caches, logs and API keys. The Python 3.12 environment `../runtime/venvs/native` is built from `pyproject.toml` and `uv.lock` by `ice/provision_native.sh`. It requires the folder `../runtime` to exist already and uv 0.11.7, either as `../runtime/bin/uv` or as the ICE installation `/zfspool/software/uv/uv`, which the script copies there on first use. It runs only inside a Slurm job on a compute node, from a batch script or as an srun step (2 CPUs and 4 GB suffice); the script refuses to run outside a Slurm job and in an `salloc` shell on the login node.

```bash
ice/provision_native.sh
```

After a change of the dependencies in `pyproject.toml`, add `--lock` to re-resolve `uv.lock` first. For a release, add `--upgrade` to bring `uv.lock` to the newest versions the bounds in `pyproject.toml` allow (see [development.md](development.md)).

## Where commands run

The project commands (`init`, `status`, `collect`, `import`, `search`, `candidates`, `fetch`, `texts`, `store`, `cite-links`, `build`, `bib-refresh`, `bib-subset`, `missing`, `store-key`, `zotero-find`, `install-vocabulary`) run on the login node: the writers hold the project lock, which does not exclude a writer on a compute node, since compute nodes see the folders over NFS, a file system the writers and `init` refuse. Heavy steps (OCR, environment provisioning) and the test suites run in Slurm. The rules for users of the installed command are in `plugins/literature-evidence-map/skills/literature-evidence-map/sites/ice.md`.

## OCR

Text recovery runs as a short blocking job step:

```bash
srun -p standard -c 4 --mem 8G --time 01:00:00 literature-evidence-map recover-texts --cache <workspace>/.cache/pages PDF ...
```

From a checkout, run `../runtime/venvs/native/bin/python -m literature_evidence_map recover-texts ...` in the same way.

## Browser tests

The browser tests use playwright 1.49.1 (development dependency) with its Chromium build. Install it once inside a Slurm job with `PLAYWRIGHT_BROWSERS_PATH` pointing to `../runtime/playwright` (as an absolute path) and `../runtime/venvs/native/bin/python -m playwright install chromium`, and set the same variable in every job that runs the browser tests. Without the variable, the browser tests use `../runtime/playwright` when that folder exists, otherwise playwright's default browser folder.
