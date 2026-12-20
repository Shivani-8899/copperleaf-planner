#!/usr/bin/env bash
# Remove everything the deploy created (stops all AWS charges for this project). Run from the repository root.
set -euo pipefail
TF_DIR="infra/terraform/aws"
read -r -p "This deletes the Copperleaf database, data, images and website in AWS. Type 'delete' to continue: " ok
[ "$ok" = "delete" ] || { echo "Cancelled."; exit 0; }
BUCKET=$(terraform -chdir="$TF_DIR" output -raw web_bucket 2>/dev/null || true)
if [ -n "$BUCKET" ]; then
  echo "Emptying s3://$BUCKET (all versions)..."
  aws s3api list-object-versions --bucket "$BUCKET" --output json \
    | jq -c '{Objects: ([.Versions[]?, .DeleteMarkers[]?] | map({Key, VersionId})), Quiet: true}' \
    | { read -r batch; [ "$(echo "$batch" | jq '.Objects | length')" = "0" ] || aws s3api delete-objects --bucket "$BUCKET" --delete "$batch" >/dev/null; }
fi
ECR=$(terraform -chdir="$TF_DIR" output -raw ecr_repository_url 2>/dev/null || true)
if [ -n "$ECR" ]; then
  IDS=$(aws ecr list-images --repository-name "${ECR##*/}" --query 'imageIds[*]' --output json)
  [ "$IDS" = "[]" ] || aws ecr batch-delete-image --repository-name "${ECR##*/}" --image-ids "$IDS" >/dev/null
fi
echo "Turning off database deletion protection..."
terraform -chdir="$TF_DIR" apply -input=false -auto-approve -var "db_deletion_protection=false" -target=aws_db_instance.primary
terraform -chdir="$TF_DIR" destroy -input=false -auto-approve -var "db_deletion_protection=false"
echo "All Copperleaf AWS resources were removed. A final database snapshot was kept (delete it in the RDS console if not needed)."
