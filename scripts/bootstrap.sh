#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PARENT_DIR="$(cd "${REPO_DIR}/.." && pwd)"
PACKAGE_NAME="$(basename "${REPO_DIR}")"

HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8090}"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required but was not found on PATH." >&2
  exit 1
fi

cd "${PARENT_DIR}"

VENV_DIR="${REPO_DIR}/.venv"
if [[ ! -d "${VENV_DIR}" ]]; then
  python3 -m venv "${VENV_DIR}"
fi

# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"

python3 -m pip install --upgrade pip
python3 -m pip install -r "${REPO_DIR}/requirements.txt"

echo "Starting API at http://${HOST}:${PORT}/"
exec python3 -m uvicorn "${PACKAGE_NAME}.app:app" \
  --reload \
  --reload-dir "${REPO_DIR}" \
  --host "${HOST}" \
  --port "${PORT}"
