#!/usr/bin/env bash
# Lint + unit tests on Linux (GitHub Actions, or any Linux/macOS shell): the same suites as scripts/lint.ps1 and
# scripts/test.ps1 on Windows, plus the contract tests that need no running stack.
#
#   python -m pip install -r requirements-dev.txt     # once
#   bash scripts/ci/unit-tests.sh                     # SKIP_FRONTEND=1 to leave out ESLint/Vitest/vite build
#
# Every suite runs even if an earlier one fails; the exit code is non-zero if any failed.
set -uo pipefail
cd "$(dirname "$0")/../.."
ROOT="$PWD"
PY="${PYTHON:-python}"
export PYTHONPATH="$ROOT/services/common"

SERVICE_DIRS=(services/auth-service services/customer-service services/catalog-service services/quote-service
  services/policy-service services/payment-service services/claims-service services/notification-service
  services/document-service services/rag-service api-gateway)
OFFLINE_CONTRACT=(tests/contract/test_compose.py tests/contract/test_image_scan.py
  tests/contract/test_ci_workflow.py tests/contract/test_publish_images.py)

failed=()
run() {  # run <name> <dir> <command...>
  local name="$1" dir="$2"
  shift 2
  echo "::group::$name"
  if (cd "$dir" && "$@"); then
    echo "::endgroup::"
  else
    echo "::endgroup::"
    echo "::error::$name failed"
    failed+=("$name")
  fi
}

run "ruff" "$ROOT" "$PY" -m ruff check services api-gateway tests
run "pytest services/common" "$ROOT/services/common" "$PY" -m pytest -q -p no:cacheprovider
for dir in "${SERVICE_DIRS[@]}"; do
  run "pytest $(basename "$dir")" "$ROOT/$dir" "$PY" -m pytest -q -p no:cacheprovider
done
run "contract tests (offline)" "$ROOT" "$PY" -m pytest -q -p no:cacheprovider "${OFFLINE_CONTRACT[@]}"

if [[ "${SKIP_FRONTEND:-0}" != "1" ]]; then
  run "npm ci" "$ROOT/frontend" npm ci --no-audit --no-fund
  run "eslint" "$ROOT/frontend" npm run lint --silent
  run "vitest" "$ROOT/frontend" npm test --silent
  run "vite build" "$ROOT/frontend" npm run build --silent
fi

if (( ${#failed[@]} )); then
  echo "FAILED: ${failed[*]}" >&2
  exit 1
fi
echo "All lint and unit test suites passed."
