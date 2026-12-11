#!/usr/bin/env bash
# One-command deploy: builds the Lambda bundle and React app, deploys the CDK stack, seeds creators.
# Prerequisites: AWS CLI configured (aws sts get-caller-identity works), Node 18+, Python 3.12, aws-cdk CLI.
set -euo pipefail
cd "$(dirname "$0")"
export AWS_REGION="${AWS_REGION:-eu-west-2}"

command -v aws >/dev/null || { echo "AWS CLI not found"; exit 1; }
command -v cdk >/dev/null || { echo "CDK CLI not found: npm install -g aws-cdk"; exit 1; }
command -v npm >/dev/null || { echo "npm not found"; exit 1; }
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
echo "==> Deploying to account $ACCOUNT, region $AWS_REGION"

echo "==> Python dependencies"
python3 -m pip install -q -r backend/requirements.txt -r infra/requirements.txt

echo "==> Lambda bundle"
rm -rf build/lambda && mkdir -p build/lambda
cp backend/api/handler.py backend/engine/brand_rules.py build/lambda/

echo "==> Frontend build"
(cd frontend && npm install --no-audit --no-fund && npm run build)

echo "==> CDK bootstrap (safe to repeat)"
cdk bootstrap "aws://$ACCOUNT/$AWS_REGION" >/dev/null

echo "==> CDK deploy"
(cd infra && AWS_REGION="$AWS_REGION" cdk deploy --app "python3 app.py" --require-approval never --outputs-file ../cdk-outputs.json)

echo "==> Seeding creators"
python3 -m backend.api.seed --region "$AWS_REGION" --outputs cdk-outputs.json

echo "==> Done"
python3 -c "import json; print('APP URL:', json.load(open('cdk-outputs.json'))['CreatorVerseStack']['AppUrl'])"
