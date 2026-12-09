#!/usr/bin/env bash
# Build, tag, scan and push every CoverWise image to ONE private Docker Hub repository (run on the VM).
#
#   bash scripts/deploy/publish-images.sh --dry-run                     # build + tag + scan, push nothing
#   bash scripts/deploy/publish-images.sh --confirm-private             # ... then push
#   bash scripts/deploy/publish-images.sh --preflight --confirm-private # only the registry checks (no build/push)
#   options: --tag <tag> (default: this release's git commit)   --repo <user>/<repository> (default: DOCKERHUB_REPO)
#            --no-build   use images already built by an earlier step (CI); they are still scanned before any push
#
# Images (tag = git commit, immutable; there is no moving "latest" tag, so a rollback is always an exact commit):
#   <repo>:<service>-<commit>     auth, customer, catalog, quote, policy, payment, claims, notification,
#                                 api-gateway, document-service, rag-service, agent-service
#                                 (knowledge-seed reuses document-service; knowledge-db-init uses pgvector)
#   <repo>:frontend-<commit>      core UI       (VITE_ENABLE_AI_FEATURES=false, VITE_API_URL=/api)
#   <repo>:frontend-ai-<commit>   AI-enabled UI (VITE_ENABLE_AI_FEATURES=true,  VITE_API_URL=/api)
# The AI images are always published, so the AI profile can be switched on later with the same commit.
#
# Before pushing:
#   * scan-images.sh must pass (layers, config and build history; the secret values in .env must not appear);
#   * the repository must not be public. A private repository is invisible without a login, so create it as
#     Private in Docker Hub yourself first and pass --confirm-private (a push to a missing repository would create
#     it with your account's default visibility);
#   * none of the 14 tags may exist on Docker Hub yet: published tags are never overwritten. Each tag is looked up
#     with your login; only an explicit "no such manifest" answer counts as absent. Anything else (no login, no
#     access, a missing repository, a network error, a timeout) is inconclusive and stops the publish, so a push
#     can neither replace an image nor create a repository by accident.
# Log in yourself first (`docker login -u <user>`, paste a Read & Write access token at the prompt) and log out
# afterwards (`docker logout`). This script never reads, prints or stores credentials.
source "$(dirname "$0")/lib.sh"
require_env

DRY_RUN=0
CONFIRM_PRIVATE=0
NO_BUILD=0
PREFLIGHT=0
TAG="${IMAGE_TAG:-}"
REPO="${DOCKERHUB_REPO:-}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --confirm-private) CONFIRM_PRIVATE=1; shift ;;
    --no-build) NO_BUILD=1; shift ;;
    --preflight) PREFLIGHT=1; shift ;;
    --tag) TAG="${2:-}"; shift 2 ;;
    --repo) REPO="${2:-}"; shift 2 ;;
    *) die "unknown option: $1" ;;
  esac
done
TAG="${TAG:-$(release_sha)}"
valid_repo "$REPO" || die "set DOCKERHUB_REPO=<dockerhub-user>/<repository> or pass --repo (lower case)"
valid_tag "$TAG" || die "invalid tag: $TAG"

BACKEND=(auth-service customer-service catalog-service quote-service policy-service payment-service
  claims-service notification-service api-gateway document-service rag-service agent-service)
HUB_FILES=(-f docker-compose.yml -f scripts/deploy/docker-compose.prod.yml -f scripts/deploy/docker-compose.hub.yml)
hubc() {  # hubc <COVERWISE_AI> <FRONTEND_VARIANT> <compose args...>
  $SUDO env DOCKERHUB_REPO="$REPO" IMAGE_TAG="$TAG" COVERWISE_AI="$1" FRONTEND_VARIANT="$2" \
    docker compose -p "$PROJECT" "${HUB_FILES[@]}" --profile ai "${@:3}"
}

IMAGES=()
for svc in "${BACKEND[@]}"; do IMAGES+=("$REPO:$svc-$TAG"); done
IMAGES+=("$REPO:frontend-$TAG" "$REPO:frontend-ai-$TAG")

check_not_public() {
  say "Checking that $REPO is not public"
  local code
  code="$(curl -sS -m 30 -o /dev/null -w '%{http_code}' "https://hub.docker.com/v2/repositories/$REPO/" 2>/dev/null || true)"
  case "$code" in
    200) die "$REPO is PUBLIC on Docker Hub (anyone could pull the images): make it private first; nothing was pushed" ;;
    404) (( CONFIRM_PRIVATE )) || die "$REPO is private or does not exist yet. Create it as Private in Docker Hub, then re-run with --confirm-private" ;;
    *) die "could not check the repository visibility (HTTP ${code:-none}); nothing was pushed" ;;
  esac
}

remote_tag_state() {  # exists | absent | unknown  (uses the docker login; never guesses)
  local err rc=0
  err="$($SUDO timeout "${REGISTRY_TIMEOUT:-60}" docker manifest inspect "$1" 2>&1 >/dev/null)" || rc=$?
  if (( rc == 0 )); then echo exists; return; fi
  case "$err" in
    *"no such manifest"*|*"manifest unknown"*) echo absent ;;
    *) echo unknown ;;
  esac
}

check_tags_unpublished() {
  say "Checking that none of the ${#IMAGES[@]} tags exist on Docker Hub (published tags are never overwritten)"
  local image state existing=() unknown=()
  for image in "${IMAGES[@]}"; do
    state="$(remote_tag_state "$image")"
    case "$state" in
      absent) ;;
      exists) existing+=("$image") ;;
      *) unknown+=("$image") ;;
    esac
  done
  if (( ${#unknown[@]} )); then
    printf '  could not verify: %s\n' "${unknown[@]}" >&2
    die "registry check inconclusive (logged in? repository exists, is private and yours? network?); nothing was pushed"
  fi
  if (( ${#existing[@]} )); then
    printf '  already published: %s\n' "${existing[@]}" >&2
    die "tag(s) for $TAG already exist on Docker Hub and are never overwritten; nothing was pushed"
  fi
  echo "  all ${#IMAGES[@]} tags are new"
}

if (( PREFLIGHT )); then
  check_not_public
  check_tags_unpublished
  echo "Preflight passed: nothing was built or pushed."
  exit 0
fi

if (( NO_BUILD )); then
  say "Using the ${#IMAGES[@]} images already built for $REPO, tag suffix -$TAG (--no-build)"
else
  say "Building ${#IMAGES[@]} images for $REPO, tag suffix -$TAG"
  hubc false "" build --pull "${BACKEND[@]}"
  say "Frontend, core UI"
  hubc false "" build --pull frontend
  say "Frontend, AI-enabled UI"
  hubc true "-ai" build frontend
fi
for image in "${IMAGES[@]}"; do
  D image inspect "$image" >/dev/null 2>&1 || die "expected image was not built: $image"
done

say "Security scan: layers, config and build history"
bash scripts/deploy/scan-images.sh --env-file .env "${IMAGES[@]}" || die "image scan failed: nothing was pushed"

say "Images ready"
D image ls --format '{{.Repository}}:{{.Tag}}  {{.Size}}' "$REPO" | grep -- "-$TAG" || true
if (( DRY_RUN )); then
  echo "Dry run: nothing was pushed."
  exit 0
fi

check_not_public
check_tags_unpublished

say "Pushing (you must be logged in: docker login -u <user>)"
for image in "${IMAGES[@]}"; do
  D push --quiet "$image" >/dev/null || die "push failed for $image (logged in? repository private and yours?)"
  echo "  pushed $image"
done

say "Published digests"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"   # the job summary page when run by GitHub Actions
printf '### Published to %s (tag suffix -%s)\n\n' "$REPO" "$TAG" >> "$SUMMARY"
for image in "${IMAGES[@]}"; do
  digest="$(D image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$image" | grep "^$REPO@" | head -n1 || true)"
  echo "  $image  ${digest#"$REPO"@}"
  printf -- '- `%s` `%s`\n' "$image" "${digest#"$REPO"@}" >> "$SUMMARY"
done
echo
echo "Done. Deploy them with:  IMAGE_SOURCE=hub IMAGE_TAG=$TAG DOCKERHUB_REPO=$REPO bash scripts/deploy/deploy.sh"
echo "Then log out unless you need to pull again:  docker logout"
