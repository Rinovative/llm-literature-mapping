# llm-literature-mapping on the OST ICE cluster

Site rules for the installed command `llm-literature-mapping` on ICE (login node `sricehpc01`, Slurm). They add to `SKILL.md`; nothing here applies elsewhere.

- The login node `sricehpc01` is shared: keep what runs there light and short.
- Login node only, never through Slurm: the project commands `init`, `status`, `import`, `search`, `fetch`, `store`, `build`, `bib-refresh`, `bib-subset` and `install-vocabulary`. The writers hold the project lock (`flock`), which does not exclude a writer on a compute node, since compute nodes see the folders over NFS, a file system the writers and `init` refuse; home on ICE is the login node's local file system, where the lock works.
- Slurm only, never on the login node: the text recovery `recover-texts` (OCR) and the installation of the tool. Run them as a short blocking job step:
  - `srun -p standard -c 4 --mem 8G --time 01:00:00 llm-literature-mapping recover-texts --cache <workspace>/.cache/pages PDF ...` (the page-text folder must exist already)
  - `srun -p standard -c 2 --mem 4G --time 00:15:00 uv tool install --force git+https://github.com/Rinovative/llm-literature-mapping@v0.1.2`
- Right after that installation job, the first call of `llm-literature-mapping` on the login node can fail once with `bad interpreter: Text file busy` (exit status 126), probably because the job wrote the command's start script over NFS a moment before. Wait a few seconds and run the call again; mention it to the user only when the second call fails too.
- `uv` is on the `PATH` or at `/zfspool/software/uv/uv`.
- Before every Slurm job tell the user what runs and with which resources. Use the partition `standard`, never `rsm` or `rsm_long`, and no GPU.
- Nothing else that is computationally heavy runs on the login node.
