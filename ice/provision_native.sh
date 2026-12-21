#!/usr/bin/env bash
# Create or update the locked native environment ../runtime/venvs/native inside a Slurm job on a
# compute node (batch script or srun step).
# Usage: ice/provision_native.sh [--lock | --upgrade]
#   --lock     re-resolve uv.lock from pyproject.toml first (initial setup and every dependency change)
#   --upgrade  re-resolve uv.lock with every package on its newest allowed version (before a release)
set -euo pipefail

# slurmd sets SLURMD_NODENAME for batch scripts and srun steps; an salloc shell on the login node lacks it.
[[ "${SLURM_JOB_ID:-}" =~ ^[0-9]+$ && -n "${SLURMD_NODENAME:-}" ]] || {
  printf 'Provisioning must run on a compute node inside a Slurm job (batch script or srun step).\n' >&2
  exit 2
}
relock=check
case "$#:${1:-}" in
  0:) ;;
  1:--lock) relock=lock ;;
  1:--upgrade) relock=upgrade ;;
  *)
    printf 'usage: provision_native.sh [--lock | --upgrade]\n' >&2
    exit 2
    ;;
esac
repository_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
runtime_root="$(realpath -e -- "${repository_root}/../runtime")"
# Inherited uv settings (for example UV_PROJECT or UV_NO_GROUP) must not redirect provisioning.
for variable in $(compgen -e); do
  if [[ "${variable}" == UV_* ]]; then unset -v "${variable}"; fi
done
export UV_PROJECT_ENVIRONMENT="${runtime_root}/venvs/native"
/usr/bin/python3.12 -I -c 'import sys, venv, ssl; assert sys.version_info[:2] == (3, 12)'
uv_executable="${runtime_root}/bin/uv"
if [[ ! -e "${uv_executable}" ]]; then
  [[ "$(/zfspool/software/uv/uv --version | cut -d ' ' -f 2)" == 0.11.7 ]]
  install -D /zfspool/software/uv/uv "${uv_executable}"
fi
[[ "$("${uv_executable}" --version | cut -d ' ' -f 2)" == 0.11.7 ]]
export UV_CACHE_DIR="${runtime_root}/uv/cache"
export UV_PYTHON_DOWNLOADS=never
export UV_LINK_MODE=copy
export PYTHONNOUSERSITE=1
unset PYTHONHOME PYTHONPATH VIRTUAL_ENV
cd -- "${repository_root}"
if [[ "${relock}" == lock ]]; then
  "${uv_executable}" lock --python /usr/bin/python3.12
elif [[ "${relock}" == upgrade ]]; then
  "${uv_executable}" lock --upgrade --python /usr/bin/python3.12
else
  # Refuse a stale or missing lock before uv sync can replace an existing environment.
  "${uv_executable}" lock --check --python /usr/bin/python3.12
fi
# uv sync is exact: it also removes packages the lock no longer lists from an existing environment.
"${uv_executable}" sync --locked --group dev --python /usr/bin/python3.12
"${uv_executable}" pip check --python "${UV_PROJECT_ENVIRONMENT}/bin/python"
