#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
RULES_DIR="${SEMGREP_RULES_DIR:-${REPO_ROOT}/.cache/semgrep-rules}"
RULES_REPO="https://github.com/frappe/semgrep-rules.git"

if [ "$#" -gt 0 ] && { [ "$1" = "-h" ] || [ "$1" = "--help" ]; }; then
  printf 'Użycie: %s [ścieżka...] [opcje semgrep]\n' "$(basename -- "$0")"
  printf 'Uruchamia lokalnie reguły Semgrep (frappe/semgrep-rules + r/python.lang.correctness).\n'
  printf 'Przykład: %s education/api\n' "$(basename -- "$0")"
  exit 0
fi

if ! command -v semgrep >/dev/null 2>&1; then
  printf 'Błąd: semgrep nie jest zainstalowany. Uruchom: pip install semgrep\n' >&2
  exit 1
fi

if [ -d "${RULES_DIR}/.git" ]; then
  git -C "${RULES_DIR}" fetch --depth 1 origin
  git -C "${RULES_DIR}" reset --hard FETCH_HEAD
else
  mkdir -p "$(dirname -- "${RULES_DIR}")"
  git clone --depth 1 "${RULES_REPO}" "${RULES_DIR}"
fi

cd "${REPO_ROOT}"
exec semgrep scan \
  --config "${RULES_DIR}/rules" \
  --config r/python.lang.correctness \
  --error \
  --exclude node_modules \
  --exclude .ruff_cache \
  --exclude .cache \
  "$@"
