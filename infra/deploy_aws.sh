#!/usr/bin/env bash
# Deploy Copperleaf to AWS in one go. Run from the repository root:
#     bash infra/deploy_aws.sh v1          (v1 = image version tag; use a new tag for each deploy)
# Needs: AWS CLI v2 (logged in), Terraform >= 1.6, Docker (running), jq.  Windows: run inside WSL or Git Bash.
set -euo pipefail

TAG="${1:-}"
TF_DIR="infra/terraform/aws"
die()  { echo -e "\nERROR: $*" >&2; exit 1; }
step() { echo -e "\n==> $*"; }
trap 'echo -e "\nDeployment stopped at line $LINENO. Fix the error above and run the script again (it is safe to re-run)." >&2' ERR

[ -n "$TAG" ] || die "Give an image tag, e.g.: bash infra/deploy_aws.sh v1"
[ -f "docker-compose.yml" ] || die "Run this from the repository root (the folder with docker-compose.yml)."
for tool in aws terraform docker jq; do
  command -v "$tool" >/dev/null 2>&1 || die "'$tool' is not installed. See README.md > Deploy to AWS > Prerequisites."
done
docker info >/dev/null 2>&1 || die "Docker is not running. Start Docker Desktop and try again."
aws sts get-caller-identity >/dev/null 2>&1 || die "AWS CLI is not logged in. Run 'aws configure' (or 'aws sso login') first."
[ -f "$TF_DIR/terraform.tfvars" ] || die "Create $TF_DIR/terraform.tfvars first (copy terraform.tfvars.example and edit it)."

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=$(grep -E '^\s*region' "$TF_DIR/terraform.tfvars" | sed -E 's/.*"(.*)".*/\1/' || true)
REGION=${REGION:-us-east-1}
export AWS_REGION="$REGION"
echo "AWS account $ACCOUNT, region $REGION, image tag $TAG"

step "1/7 Terraform init + image repository"
terraform -chdir="$TF_DIR" init -input=false >/dev/null
terraform -chdir="$TF_DIR" apply -input=false -auto-approve -target=aws_ecr_repository.backend -var "backend_image_tag=$TAG"
ECR=$(terraform -chdir="$TF_DIR" output -raw ecr_repository_url 2>/dev/null || terraform -chdir="$TF_DIR" state show aws_ecr_repository.backend | awk -F'"' '/repository_url/{print $2}')

step "2/7 Build and push the backend image (linux/amd64)"
aws ecr get-login-password | docker login --username AWS --password-stdin "${ECR%%/*}" >/dev/null
if aws ecr describe-images --repository-name "${ECR##*/}" --image-ids imageTag="$TAG" >/dev/null 2>&1; then
  echo "Image $TAG already exists in ECR (tags are immutable); skipping build. Use a new tag to deploy new code."
else
  docker build --platform linux/amd64 -f backend/Dockerfile -t "$ECR:$TAG" .
  docker push "$ECR:$TAG"
fi

step "3/7 Create or update all infrastructure (10-20 minutes the first time: the database is the slow part)"
terraform -chdir="$TF_DIR" apply -input=false -auto-approve -var "backend_image_tag=$TAG"

CLUSTER=$(terraform -chdir="$TF_DIR" output -raw ecs_cluster)
SUBNETS=$(terraform -chdir="$TF_DIR" output -json app_subnets | jq -r 'join(",")')
SG=$(terraform -chdir="$TF_DIR" output -raw app_security_group)
BUCKET=$(terraform -chdir="$TF_DIR" output -raw web_bucket)
DIST=$(terraform -chdir="$TF_DIR" output -raw cloudfront_distribution_id)
SECRET=$(terraform -chdir="$TF_DIR" output -raw admin_password_secret)
URL=$(terraform -chdir="$TF_DIR" output -raw app_url)
TASKDEF=$(aws ecs describe-services --cluster "$CLUSTER" --services backend --query 'services[0].taskDefinition' --output text)

step "4/7 Wait for the backend service to be healthy"
aws ecs wait services-stable --cluster "$CLUSTER" --services backend \
  || die "Backend tasks did not become healthy. Check logs: aws logs tail /ecs/$CLUSTER/backend --since 15m"

step "5/7 Load the data (only the first time; skipped if already loaded)"
NET="awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}"
TASK=$(aws ecs run-task --cluster "$CLUSTER" --launch-type FARGATE --task-definition "$TASKDEF" \
  --network-configuration "$NET" \
  --overrides '{"containerOverrides":[{"name":"backend","command":["python","-m","scripts.load_data","--data-dir","/app/data","--schema","/app/db/schema.sql","--if-empty"]}]}' \
  --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster "$CLUSTER" --tasks "$TASK"
CODE=$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" --query 'tasks[0].containers[0].exitCode' --output text)
[ "$CODE" = "0" ] || die "Data load failed (exit code $CODE). Logs: aws logs tail /ecs/$CLUSTER/backend --since 30m"
echo "Data load finished."

step "6/7 Publish the frontend"
aws s3 sync frontend "s3://$BUCKET" --delete --exclude "Dockerfile" --exclude "nginx.conf" >/dev/null
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" >/dev/null
echo "Frontend uploaded; CloudFront cache cleared."

step "7/7 Check the deployment"
for i in $(seq 1 20); do
  STATUS=$(curl -s -o /dev/null -w "%{http_code}" "$URL/health/ready" || true)
  [ "$STATUS" = "200" ] && break
  echo "  waiting for $URL/health/ready (HTTP $STATUS)..."; sleep 15
done
[ "$STATUS" = "200" ] || die "The app is not answering yet at $URL (CloudFront can take up to 15 minutes the first time). Try again shortly: curl $URL/health/ready"

cat <<DONE

Deployed: $URL
Admin email: (admin_email in terraform.tfvars)
Admin password: aws secretsmanager get-secret-value --secret-id $SECRET --query SecretString --output text | jq -r .ADMIN_PASSWORD
Optional Claude key: aws secretsmanager put-secret-value --secret-id ${SECRET%/app}/anthropic-api-key --secret-string "YOUR_KEY"
                     then: aws ecs update-service --cluster $CLUSTER --service backend --force-new-deployment
Remember: this costs money while it runs. Remove it with: bash infra/destroy_aws.sh
DONE
