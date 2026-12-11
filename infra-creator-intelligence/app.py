#!/usr/bin/env python3
"""CDK stack: CloudFront -> (S3 static site | API Gateway -> Lambda).

Hosts the Creator Intelligence frontend + backend on AWS. Same
CloudFront/S3/API-Gateway/Lambda shape as creatorverse's own infra stack -
no DynamoDB here, since this backend has no persistent state (the creator
dataset + campaign-brief PDFs are read-only files bundled into the Lambda
package, re-read on each request).

No authentication (prototype, matches the rest of this workshop's stacks).
"""
import os
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import CfnOutput, Duration, Fn, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_deployment as s3deploy
from constructs import Construct

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent

# Matches app/agents/campaign_analyst.py's hardcoded model/region - the
# Lambda's execution role needs bedrock:InvokeModel on exactly these.
BEDROCK_REGION = "us-west-2"
BEDROCK_MODEL_ID = "anthropic.claude-haiku-4-5-20251001-v1:0"


class CreatorIntelligenceStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        api_fn = _lambda.Function(
            self, "ApiFunction",
            runtime=_lambda.Runtime.PYTHON_3_12,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_handler.handler",
            code=_lambda.Code.from_asset(str(ROOT / "build" / "lambda")),
            memory_size=1024,
            timeout=Duration.seconds(60),
        )
        api_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=[
                    f"arn:aws:bedrock:*::foundation-model/{BEDROCK_MODEL_ID}",
                    f"arn:aws:bedrock:{BEDROCK_REGION}:{self.account}:inference-profile/*",
                ],
            )
        )

        http_api = apigw.HttpApi(self, "Api", api_name="creator-intelligence-api")
        http_api.add_routes(
            path="/api/{proxy+}",
            methods=[apigw.HttpMethod.ANY],
            integration=integrations.HttpLambdaIntegration("ApiIntegration", api_fn),
        )
        api_host = Fn.select(2, Fn.split("/", http_api.api_endpoint))

        site = s3.Bucket(
            self, "SiteBucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        distribution = cloudfront.Distribution(
            self, "Cdn",
            default_root_object="index.html",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(site),
                viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
            ),
            additional_behaviors={
                "/api/*": cloudfront.BehaviorOptions(
                    origin=origins.HttpOrigin(api_host, protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY),
                    viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
                    allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                    origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
                ),
            },
        )

        s3deploy.BucketDeployment(
            self, "DeploySite",
            sources=[s3deploy.Source.asset(str(REPO_ROOT / "creator-intelligence-ui" / "dist"))],
            destination_bucket=site,
            distribution=distribution,
            distribution_paths=["/*"],
        )

        CfnOutput(self, "AppUrl", value=f"https://{distribution.distribution_domain_name}")
        CfnOutput(self, "ApiEndpoint", value=http_api.api_endpoint)


app = cdk.App()
CreatorIntelligenceStack(
    app, "CreatorIntelligenceStack",
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("AWS_REGION", BEDROCK_REGION),
    ),
)
app.synth()
