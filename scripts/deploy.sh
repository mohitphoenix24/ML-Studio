#!/usr/bin/env bash
# One-command backend deploy:  ./scripts/deploy.sh
#   build image -> push to ECR with a unique tag -> point the Lambda function at it -> wait -> health-check the public URL
#   (and automatically put the previous image back if the new one does not come up healthy)
# First-ever deploy (function doesn't exist yet): ./scripts/deploy.sh --image-only   (then terraform apply -var image_tag=<printed tag>)
# Never deletes infrastructure; only pushes an image and updates the function's code.
set -euo pipefail

REGION="${AWS_REGION:-ap-south-1}"
PROJECT="${PROJECT:-xgb-api}"
FUNCTION="${FUNCTION:-${PROJECT}}"
TAG="${IMAGE_TAG:-$(date -u +%Y%m%d-%H%M%S)}"        # unique, sortable, immutable in ECR
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }
[[ "$TAG" =~ ^[A-Za-z0-9._-]+$ && "$TAG" != "latest" ]] || die "IMAGE_TAG must be a unique, non-'latest' tag"
command -v docker >/dev/null || die "docker not found"
command -v aws >/dev/null || die "aws cli not found"
command -v curl >/dev/null || die "curl not found"

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)" || die "AWS credentials not working"
REGISTRY="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com"
IMAGE="${REGISTRY}/${PROJECT}:${TAG}"
echo "==> account ${ACCOUNT}  region ${REGION}  image ${IMAGE}"

aws ecr describe-repositories --repository-names "$PROJECT" --region "$REGION" >/dev/null 2>&1 \
  || die "ECR repo '$PROJECT' not found - run terraform apply -target=aws_ecr_repository.api first"
if aws ecr describe-images --repository-name "$PROJECT" --image-ids imageTag="$TAG" --region "$REGION" >/dev/null 2>&1; then
  die "tag $TAG already exists in ECR (tags are immutable) - pick another IMAGE_TAG"
fi

echo "==> 1/5 ECR login"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null

# --provenance=false / --sbom=false: Lambda rejects the extra attestation manifest buildx can add to an image.
echo "==> 2/5 build (linux/amd64, matches the function's architecture)"
docker build --platform linux/amd64 --provenance=false --sbom=false -t "$IMAGE" "$ROOT" \
  || docker build --platform linux/amd64 -t "$IMAGE" "$ROOT"   # older Docker without those flags

echo "==> 3/5 push"
docker push "$IMAGE"

if [[ "${1:-}" == "--image-only" ]]; then
  echo "==> pushed. Use this tag for the first terraform apply:  -var image_tag=${TAG}"
  exit 0
fi

PREVIOUS="$(aws lambda get-function --function-name "$FUNCTION" --region "$REGION" --query 'Code.ImageUri' --output text)" \
  || die "function $FUNCTION not found (first deploy? run with --image-only, then terraform apply)"
URL="$(aws lambda get-function-url-config --function-name "$FUNCTION" --region "$REGION" --query FunctionUrl --output text)"
URL="${URL%/}"

# Point the function at an image and wait until Lambda has finished updating it.
set_image() {
  aws lambda update-function-code --function-name "$FUNCTION" --image-uri "$1" --region "$REGION" >/dev/null
  aws lambda wait function-updated-v2 --function-name "$FUNCTION" --region "$REGION" 2>/dev/null \
    || aws lambda wait function-updated --function-name "$FUNCTION" --region "$REGION"
}

# Healthy = /api/health says ok. The first request may include a cold start (models loading), so allow retries.
healthy() {
  local i
  for i in 1 2 3 4 5 6; do
    if curl -fsS -m 40 "${URL}/api/health" | grep -q '"status":"ok"'; then return 0; fi
    sleep 5
  done
  return 1
}

echo "==> 4/5 update function (previous: ${PREVIOUS})"
set_image "$IMAGE"

echo "==> 5/5 health check ${URL}/api/health"
if healthy; then
  echo "SUCCESS: ${IMAGE} is live."
  exit 0
fi

echo "FAILED: the new image did not become healthy. Rolling back to ${PREVIOUS}" >&2
set_image "$PREVIOUS"
echo "--- recent logs: aws logs tail /aws/lambda/${FUNCTION} --region ${REGION} --since 15m" >&2
healthy && echo "rolled back; previous image is serving again." >&2 || echo "WARNING: previous image also failing, check the logs." >&2
exit 1
