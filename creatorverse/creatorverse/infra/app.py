#!/usr/bin/env python3
"""CDK stack: CloudFront -> (S3 static site | API Gateway -> Lambda), DynamoDB tables.

No authentication (prototype). The public URL is open to anyone who has it.
"""
import os
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import (CfnOutput, Duration, Fn, RemovalPolicy, Stack)
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_deployment as s3deploy
from constructs import Construct

ROOT = Path(__file__).resolve().parent.parent


class CreatorVerseStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        creators = ddb.Table(
            self, "Creators",
            partition_key=ddb.Attribute(name="creator_id", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )
        assets = ddb.Table(
            self, "Assets",
            partition_key=ddb.Attribute(name="asset_id", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        api_fn = _lambda.Function(
            self, "ApiFunction",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=_lambda.Code.from_asset(str(ROOT / "build" / "lambda")),
            memory_size=512,
            timeout=Duration.seconds(15),
            environment={"CREATORS_TABLE": creators.table_name, "ASSETS_TABLE": assets.table_name},
        )
        creators.grant_read_data(api_fn)
        assets.grant_read_write_data(api_fn)

        http_api = apigw.HttpApi(self, "Api", api_name="creatorverse-api")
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
            sources=[s3deploy.Source.asset(str(ROOT / "frontend" / "dist"))],
            destination_bucket=site,
            distribution=distribution,
            distribution_paths=["/*"],
        )

        CfnOutput(self, "AppUrl", value=f"https://{distribution.distribution_domain_name}")
        CfnOutput(self, "CreatorsTableName", value=creators.table_name)
        CfnOutput(self, "AssetsTableName", value=assets.table_name)


app = cdk.App()
CreatorVerseStack(
    app, "CreatorVerseStack",
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("AWS_REGION", "eu-west-2"),
    ),
)
app.synth()
