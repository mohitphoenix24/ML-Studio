#!/usr/bin/env bash
# One-command backend deploy:  ./scripts/deploy.sh
#   build image -> push to ECR with a unique tag -> new task definition revision -> update ECS service -> wait -> verify
# First-ever deploy (service doesn't exist yet): ./scripts/deploy.sh --image-only   (see terraform/README steps in DEPLOY_ALB.md)
# Never deletes infrastructure; only pushes an image and registers/rolls a task definition revision.
set -euo pipefail

REGION="${AWS_REGION:-ap-south-1}"
PROJECT="${PROJECT:-xgb-api}"
CLUSTER="${CLUSTER:-${PROJECT}-cluster}"
SERVICE="${SERVICE:-${PROJECT}-service}"
TAG="${IMAGE_TAG:-$(date -u +%Y%m%d-%H%M%S)}"        # unique, sortable, immutable in ECR
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

die() { echo "ERROR: $*" >&2; exit 1; }
[[ "$TAG" =~ ^[A-Za-z0-9._-]+$ && "$TAG" != "latest" ]] || die "IMAGE_TAG must be a unique, non-'latest' tag"
command -v docker >/dev/null || die "docker not found"
command -v aws >/dev/null || die "aws cli not found"

ACCOUNT="$(aws sts get-caller-identity --query Account --output text)" || die "AWS credentials not working"
REPO_URL="${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/${PROJECT}"
IMAGE="${REPO_URL}:${TAG}"
echo "==> account ${ACCOUNT}  region ${REGION}  image ${IMAGE}"

aws ecr describe-repositories --repository-names "$PROJECT" --region "$REGION" >/dev/null 2>&1 \
  || die "ECR repo '$PROJECT' not found - run terraform apply -target=aws_ecr_repository.api first"
if aws ecr describe-images --repository-name "$PROJECT" --image-ids imageTag="$TAG" --region "$REGION" >/dev/null 2>&1; then
  die "tag $TAG already exists in ECR (tags are immutable) - pick another IMAGE_TAG"
fi

echo "==> 1/6 ECR login"
aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com" >/dev/null

echo "==> 2/6 build (linux/amd64, matches the Fargate task definition)"
docker build --platform linux/amd64 -t "$IMAGE" "$ROOT"

echo "==> 3/6 push"
docker push "$IMAGE"

if [[ "${1:-}" == "--image-only" ]]; then
  echo "==> pushed. Use this tag for the first terraform apply:  -var image_tag=${TAG}"
  exit 0
fi

echo "==> 4/6 new task definition revision"
CURRENT_TD="$(aws ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" --region "$REGION" \
  --query 'services[0].taskDefinition' --output text)"
[[ "$CURRENT_TD" == arn:* ]] || die "service $SERVICE not found in cluster $CLUSTER"
TD_FILE="$(mktemp)"; trap 'rm -f "$TD_FILE"' EXIT   # a real file works on AWS CLI v1 and v2 (v2 rejects file:///dev/stdin)
aws ecs describe-task-definition --task-definition "$CURRENT_TD" --region "$REGION" --query taskDefinition --output json \
  | NEW_IMAGE="$IMAGE" python3 -I -c '
import json, os, sys
td = json.load(sys.stdin)
for k in ("taskDefinitionArn","revision","status","requiresAttributes","compatibilities","registeredAt","registeredBy"):
    td.pop(k, None)
td["containerDefinitions"][0]["image"] = os.environ["NEW_IMAGE"]
print(json.dumps(td))' > "$TD_FILE"
NEW_TD="$(aws ecs register-task-definition --region "$REGION" --cli-input-json "file://${TD_FILE}" --query taskDefinition.taskDefinitionArn --output text)"
echo "    registered ${NEW_TD}"

echo "==> 5/6 update service (stop-before-start: expect ~1-2 min of downtime)"
aws ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --task-definition "$NEW_TD" --region "$REGION" >/dev/null

echo "==> 6/6 waiting for the deployment to stabilise (up to ~10 min)"
if aws ecs wait services-stable --cluster "$CLUSTER" --services "$SERVICE" --region "$REGION"; then
  STATE="$(aws ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" --region "$REGION" \
    --query 'services[0].deployments[?status==`PRIMARY`]|[0].[rolloutState,runningCount,desiredCount,taskDefinition]' --output text)"
  echo "    primary deployment: ${STATE}"
  if [[ "$STATE" == COMPLETED* && "$STATE" == *"${NEW_TD}"* ]]; then
    echo "SUCCESS: ${IMAGE} is live (deployment COMPLETED)."
    exit 0
  fi
  echo "FAILED: service is stable but NOT on the new task definition (circuit breaker likely rolled back)." >&2
else
  echo "FAILED: service did not stabilise in time." >&2
fi
echo "--- recent service events:" >&2
aws ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" --region "$REGION" --query 'services[0].events[:6].message' --output text >&2 || true
echo "--- logs: aws logs filter-log-events --log-group-name /ecs/${PROJECT} --region ${REGION} --query 'events[].message' --output text  (or CloudWatch console)" >&2
exit 1
