#!/usr/bin/env bash
# Security scan of local Docker images before they are pushed (or after they are pulled).
#
#   bash scripts/deploy/scan-images.sh [--env-file .env] <image> [<image> ...]
#   SCAN_VERBOSE=1 bash scripts/deploy/scan-images.sh ...   # also list the reviewed, known dependency findings
#
# Each image is exported with `docker save` and checked by scan_image.py: every layer on its own (files deleted
# by a later layer still ship in the image), the image config (Env, Labels, User) and the build history
# (ENV/ARG values, RUN build arguments). With --env-file, the exact values of the secrets in that file must not
# appear anywhere in the image. Exits non-zero if any image has a finding; secret values are never printed.
source "$(dirname "$0")/lib.sh"

ENV_ARGS=()
if [[ "${1:-}" == "--env-file" ]]; then
  [[ -f "${2:-}" ]] || die "env file not found: ${2:-}"
  ENV_ARGS=(--env-file "$2")
  shift 2
fi
(( $# )) || die "usage: $0 [--env-file .env] <image> [<image> ...]"
command -v python3 >/dev/null || die "python3 is required (preinstalled on Ubuntu)"
VERBOSE_ARGS=()
[[ "${SCAN_VERBOSE:-0}" == "1" ]] && VERBOSE_ARGS=(--verbose)

WORK="$(mktemp -d "${TMPDIR:-/tmp}/coverwise-scan.XXXXXX")"
trap 'rm -rf -- "$WORK"' EXIT
chmod 700 "$WORK"

failed=0
for image in "$@"; do
  if ! D image inspect "$image" >/dev/null 2>&1; then
    echo "[FAIL] $image: not found locally"
    failed=1
    continue
  fi
  D save "$image" > "$WORK/image.tar"
  python3 scripts/deploy/scan_image.py "$WORK/image.tar" --name "$image" "${ENV_ARGS[@]}" "${VERBOSE_ARGS[@]}" || failed=1
  rm -f -- "$WORK/image.tar"
done

if (( failed )); then
  echo "Image scan FAILED: fix the findings above before pushing." >&2
  exit 1
fi
echo "Image scan passed for $# image(s)."
