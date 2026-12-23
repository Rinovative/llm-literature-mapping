# literature-evidence-map on ICE

Site rules for agents working on the code on the OST ICE cluster (login node `sricehpc01`, Slurm, Apptainer). They add to the repository's `AGENTS.md`; nothing here applies elsewhere.

- Provisioning, where commands run and the OCR step are described in `docs/ice.md`; the rules for users of the installed command are in `plugins/literature-evidence-map/skills/literature-evidence-map/sites/ice.md`. Never modify `../storage` outside a command and never read `../runtime/secrets`.
- `../runtime/venvs/native` is built only inside a Slurm job by `ice/provision_native.sh`; never change it on the login node. Run the repository utilities with its interpreter, never with `uv run`, which would build a second environment in the checkout.
- The project commands run on the login node; those that write into a project hold its lock (`status` only reads). OCR (`recover-texts`), the browser tests (with `PLAYWRIGHT_BROWSERS_PATH` set), the other test suites and every other substantial computation run in Slurm; small, short steps (seconds of CPU on a few files) may run on the login node.
- Cheap checks on the login node: `../runtime/venvs/native/bin/python -m ruff check <paths>` and one focused unit-test file; the full suite runs in Slurm.
- Caches (page texts, API answers) live under `../runtime/cache/`, outside every project folder; the commands refuse a cache inside a project.
